#!/usr/bin/env python3
"""Un filmato che arriva a una sessione porta le parole col minuto e i fotogrammi giusti (28/12/2026, supervisor-filmati-parole-28-12).

Prima la sessione riceveva solo il percorso: i fotogrammi doveva estrarli da sola e la voce non la ascoltava nessuno. Ora, per
ogni filmato dal telefono e dal web (cm-relay-cmds: share_file, share_multi) e dal PC (`supervisor report`), accanto al filmato
nascono <nome>-parole.txt e <nome>-momenti.png: per ogni frase uno o due fotogrammi, ritagliati dove si muove di piu'. Senza voce,
i momenti in cui cambia qualcosa.

- Le parole: Whisper in locale con cm-film-words.py, solo se film.python e film.model ci sono. Mai due modelli insieme: un lucchetto,
  e se gira uno dei processi di film.busy (la dettatura, un altro modello) le parole saltano; prima si guarda la memoria libera.
- I fotogrammi: solo ffmpeg. Il conto di che cosa si muove lo fa lui, su una griglia di GRID x GRID caselle.
- Tutto in film.max_s secondi (20): oltre, o se qualcosa fallisce, il filmato arriva come prima e il messaggio lo dice. Senza ffmpeg
  arriva come prima.

Uso: cm-film.py FILE [--json]                    prova: parole e momenti, scritti accanto al file
     cm-film.py deliver NOME FILE [--cwd DIR]    per `supervisor report`: copia il filmato nella casella della sessione e stampa il suo
                                                 percorso, poi le righe del messaggio
"""
import contextlib
import fcntl
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_") + "_fm", HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cm = _load("cm-config")
CFG = cm.load(warn=False)
M = lambda k, **kw: cm.msg(CFG, k, **kw)  # noqa: E731

EXTS = ("mp4", "m4v", "mov", "webm", "mkv", "3gp", "avi")
GRID = 40            # caselle per lato
CELL_ON = 5          # una casella si muove se ne cambia piu' o meno il 2% (media su 255)
FPS, FRAMES_MAX = 8, 1200
APART_S = 0.9        # due momenti della stessa frase
MOMENTS_MAX = 12     # riquadri del foglio
QUIET_MAX = 8        # senza voce
TILE = 640
TEXT_MAX = 3000      # parole nel messaggio; il resto nel file
WORDS_MAX, WORD_LEN = 400, 600


class Late(Exception):
    pass


def conf():
    return dict({"python": "", "model": "", "device": "NPU", "cache_dir": "", "busy": [], "min_free_mb": 5000, "max_s": 20}, **(CFG.get("film") or {}))


def is_film(name=None, mime=None):
    return str(mime or "").lower().startswith("video/") or str(name or "").rsplit(".", 1)[-1].lower() in EXTS and "." in str(name or "")


def hm(s):
    return f"{int(s) // 60}:{int(s) % 60:02d}"


def _run(cmd, end, data=None):
    """Un programma entro `end`; l'uscita, o l'eccezione. Allo scadere si ferma lui e i suoi figli."""
    left = end - time.monotonic()
    if left <= 0:
        raise Late
    p = subprocess.Popen(["nice", "-n", "5", *cmd], stdin=subprocess.PIPE if data is not None else subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, start_new_session=True)
    try:
        out, err = p.communicate(data, timeout=left)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(OSError):
            os.killpg(p.pid, 9)
        p.communicate()
        raise Late from None
    if p.returncode:
        raise RuntimeError((err.decode("utf-8", "replace").strip().splitlines() or [f"exit {p.returncode}"])[-1][:200])
    return out


def probe(path, end):
    """{duration, w, h, audio}: i lati come si vedono (un filmato del telefono e' girato)."""
    d = json.loads(_run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height:stream_side_data=rotation:format=duration", "-of", "json", str(path)], end))
    v = next((s for s in d.get("streams") or [] if s.get("codec_type") == "video"), None)
    if not v or not v.get("width"):
        raise RuntimeError("no video stream")
    w, h = int(v["width"]), int(v["height"])
    if any(int(float(x.get("rotation") or 0)) % 180 for x in v.get("side_data_list") or []):
        w, h = h, w
    try:
        dur = float((d.get("format") or {}).get("duration") or 0)
    except ValueError:
        dur = 0.0
    return {"duration": round(dur, 1), "w": w, "h": h, "audio": any(s.get("codec_type") == "audio" for s in d.get("streams") or [])}


# ------------------------------------------------------------------ le parole
def busy_with(names):
    """Il primo dei processi di film.busy che gira (un pezzo della riga di comando), o None."""
    for d in Path("/proc").glob("[0-9]*") if names else ():
        try:
            line = (d / "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
        except OSError:
            continue
        hit = next((n for n in names if n in line), None)
        if hit and int(d.name) != os.getpid():
            return hit
    return None


def free_mb():
    try:
        return next(int(x.split()[1]) // 1024 for x in Path("/proc/meminfo").read_text().splitlines() if x.startswith("MemAvailable"))
    except (OSError, StopIteration):
        return None


def words_of(path, end):
    """(parole, voce, perche'): perche' = None, o no_model, busy, memory, failed. Voce None se non si sa."""
    c = conf()
    py, model = cm.expand(c["python"]) if c["python"] else "", cm.expand(c["model"]) if c["model"] else ""
    if not (py and model and os.access(py, os.X_OK) and os.path.exists(model)):
        return [], None, "no_model"
    cache = cm.expand(c["cache_dir"]) if c["cache_dir"] else ""
    lock = open(Path(cm.expand(CFG["state_dir"])) / "film.lock", "w")
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return [], None, "busy"
        if busy_with(c["busy"]):
            return [], None, "busy"
        free = free_mb()
        if free is not None and free < int(c["min_free_mb"]):
            return [], None, "memory"
        pcm = _run(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"], end)
        out = _run([py, str(HERE / "cm-film-words.py"), model, str(c["device"]), cache, str(CFG.get("language") or "en")[:2]], end, pcm)
        d = json.loads(out.decode("utf-8").strip().splitlines()[-1])
        return clean_words(d.get("words")), bool(d.get("voice")), None
    except Late:
        raise
    except Exception as e:   # noqa: BLE001 — senza parole restano i fotogrammi
        print(f"film: words: {e}", file=sys.stderr)
        return [], None, "failed"
    finally:
        lock.close()


def clean_words(raw):
    """[{from, to, text}] in ordine, dai numeri e dai testi che ci sono; cio' che non e' una frase cade."""
    out = []
    for w in raw if isinstance(raw, list) else []:
        try:
            a, t = max(0.0, float(w["from"])), " ".join(str(w["text"]).split())[:WORD_LEN]
            b = max(a, float(w.get("to") if w.get("to") is not None else a))
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if t:
            out.append({"from": round(a, 1), "to": round(b, 1), "text": t})
    return sorted(out, key=lambda w: w["from"])[:WORDS_MAX]


# ------------------------------------------------------------------ i momenti
def motion(path, dur, end):
    """(fps, [griglia per fotogramma]): quanto e' cambiata ogni casella dal fotogramma prima. Il primo fotogramma non ha un prima."""
    fps = min(FPS, max(0.5, FRAMES_MAX / dur)) if dur else FPS
    vf = (f"fps={fps:g},scale=960:960:force_original_aspect_ratio=decrease,format=gray,tblend=all_mode=difference,"
          f"lut=c0='if(gt(val,10),255,0)',scale={GRID}:{GRID}:flags=area,format=gray")
    raw = _run(["ffmpeg", "-v", "error", "-i", str(path), "-an", "-vf", vf, "-f", "rawvideo", "-"], end)
    n = GRID * GRID
    table = bytes(int(i >= CELL_ON) for i in range(256))
    return fps, [raw[i:i + n].translate(table) for i in range(0, len(raw) - n + 1, n)]


def blob(g):
    """La macchia piu' grande che si muove: (caselle, x0, y0, x1, y1) in frazioni, o None."""
    seen, best = set(), []
    for i, on in enumerate(g):
        if not on or i in seen:
            continue
        todo, part = [i], []
        seen.add(i)
        while todo:
            j = todo.pop()
            part.append(j)
            y, x = divmod(j, GRID)
            for yy in range(max(0, y - 1), min(GRID, y + 2)):
                for xx in range(max(0, x - 1), min(GRID, x + 2)):
                    k = yy * GRID + xx
                    if g[k] and k not in seen:
                        seen.add(k)
                        todo.append(k)
        if len(part) > len(best):
            best = part
    if not best:
        return None
    ys, xs = [j // GRID for j in best], [j % GRID for j in best]
    return len(best), min(xs) / GRID, min(ys) / GRID, (max(xs) + 1) / GRID, (max(ys) + 1) / GRID


def frame_box(b):
    """Il ritaglio intorno alla macchia, con la forma del filmato: (x, y, lato) in frazioni."""
    if b is None:
        return 0.0, 0.0, 1.0
    f = min(1.0, max((b[3] - b[1]) * 1.5, (b[4] - b[2]) * 1.5, 0.35))
    cx, cy = (b[1] + b[3]) / 2, (b[2] + b[4]) / 2
    return min(max(0.0, cx - f / 2), 1 - f), min(max(0.0, cy - f / 2), 1 - f), f


def pick(grids, fps, a, b, n):
    """Fino a n momenti fra a e b secondi, dove si muove la macchia piu' grande, lontani almeno APART_S: [(caselle, t, macchia)]."""
    i, j = max(1, int(a * fps)), min(len(grids), int(b * fps) + 1)
    cand = sorted(((grids[k].count(1), k) for k in range(i, j) if grids[k].count(1)), key=lambda z: (-z[0], z[1]))[:60]
    got = []
    for size, k, bl in sorted(((bl[0], k, bl) for _, k in cand for bl in [blob(grids[k])]), key=lambda z: (-z[0], z[1])):
        if all(abs(k - g[1]) >= APART_S * fps for g in got):
            got.append((size, k, bl))
        if len(got) == n:
            break
    # la griglia k dice che cosa e' cambiato fra i fotogrammi k e k+1: si mostra il secondo, a cambiamento avvenuto
    return [(size, (k + 1.5) / fps, bl) for size, k, bl in got]


def moments_of(grids, fps, dur, words):
    """[{t, word, box}] in ordine di tempo; word = la frase (da 0), None senza voce."""
    out = []
    per = 2 if len(words) <= MOMENTS_MAX // 2 else 1
    for i, w in enumerate(words):
        got = pick(grids, fps, w["from"], w["to"], per)
        # una frase mentre non si muove niente: lo schermo intero, a meta' della frase
        out += [(size, t, i, bl) for size, t, bl in got] or [(0, min((w["from"] + w["to"]) / 2, max(0.0, dur - 0.2)), i, None)]
    if not words:
        out = [(size, t, None, bl) for size, t, bl in pick(grids, fps, 0, dur or len(grids) / fps, QUIET_MAX)] or [(0, dur / 2, None, None)]
    out = sorted(sorted(out, key=lambda z: -z[0])[:MOMENTS_MAX], key=lambda z: z[1])
    last = max(0.0, dur - 0.1) if dur else 1e9
    return [{"t": round(min(t, last), 2), "word": i, "box": [round(v, 3) for v in frame_box(bl)]} for _, t, i, bl in out]


def sheet(path, info, moments, dest, end):
    """Il foglio: i riquadri da sinistra a destra, riga per riga, ognuno col suo minuto (se ffmpeg sa scrivere)."""
    k = TILE / max(info["w"], info["h"])
    tw, th = max(2, round(info["w"] * k / 2) * 2), max(2, round(info["h"] * k / 2) * 2)
    cols = min(len(moments), 2 if len(moments) <= 4 else 3)
    rows = -(-len(moments) // cols)
    src = [x for m in moments for x in ("-ss", f"{m['t']:.2f}", "-i", str(path))]

    def graph(label):
        g = []
        for i, m in enumerate(moments):
            x, y, f = m["box"]
            text = hm(m["t"]).replace(":", r"\\:")
            g.append(f"[{i}:v:0]trim=end_frame=1,crop=iw*{f}:ih*{f}:iw*{x}:ih*{y},scale={tw}:{th},setsar=1,format=rgb24"
                     + (f",drawtext=text={text}:x=12:y=10:fontsize=30:fontcolor=white:box=1:boxcolor=black@0.7:boxborderw=8" if label else "") + f"[t{i}]")
        g.append("".join(f"[t{i}]" for i in range(len(moments))) + f"concat=n={len(moments)}:v=1:a=0,tile={cols}x{rows}:padding=8:color=0x3c3c3c[o]")
        return ";".join(g)
    for label in (True, False):
        try:
            _run(["ffmpeg", "-v", "error", "-y", *src, "-filter_complex", graph(label), "-map", "[o]", "-frames:v", "1", str(dest)], end)
            return
        except RuntimeError:
            if not label:
                raise


# ------------------------------------------------------------------ tutto insieme
def prepare(path, known=None, frames=True, max_s=None):
    """{ok, why, duration, voice, words, words_why, read, moments, sheet, took}. `known` = {words, voice, words_why, read}, le parole
    gia' lette prima di mandare (read: le ha rilette la persona): non si trascrive di nuovo. sheet = i byte del PNG, o None. ok
    False: il filmato va mandato come prima; why late, failed o no_ffmpeg."""
    t0 = time.monotonic()
    end = t0 + float(conf()["max_s"] if max_s is None else max_s)
    out = {"ok": False, "why": None, "duration": None, "voice": None, "words": [], "words_why": None, "read": False, "moments": [], "sheet": None}
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        return dict(out, why="no_ffmpeg", took=0.0)
    box = {}

    def side(name, fn):
        try:
            box[name] = fn()
        except Exception as e:   # noqa: BLE001 — lo rilancia chi aspetta
            box[name] = e
    try:
        info = probe(path, end)
        out["duration"] = info["duration"]
        th = threading.Thread(target=side, args=("motion", lambda: motion(path, info["duration"], end)), daemon=True) if frames else None
        if th:
            th.start()
        if known is not None:
            out.update(words=clean_words(known.get("words")), voice=known.get("voice"), words_why=known.get("words_why"), read=bool(known.get("read")))
        elif info["audio"]:
            out["words"], out["voice"], out["words_why"] = words_of(path, end)
        else:
            out["voice"] = False
        if th:
            th.join()
            if isinstance(box["motion"], Exception):
                raise box["motion"]
            fps, grids = box["motion"]
            out["moments"] = moments_of(grids, fps, info["duration"], out["words"])
            with tempfile.TemporaryDirectory(prefix="film-") as d:
                f = Path(d) / "m.png"
                sheet(path, info, out["moments"], f, end)
                out["sheet"] = f.read_bytes()
        out["ok"] = True
    except Late:
        out.update(ok=False, why="late")
    except Exception as e:   # noqa: BLE001 — il filmato arriva comunque
        print(f"film: {e}", file=sys.stderr)
        out.update(ok=False, why="failed")
    return dict(out, took=round(time.monotonic() - t0, 1))


def lines(r, save, stem):
    """Le righe del messaggio per un filmato preparato. save(nome, byte) scrive accanto al filmato e torna il percorso."""
    if not r["ok"]:
        return [] if r["why"] == "no_ffmpeg" else [M("film.not_ready_" + r["why"], s=int(conf()["max_s"]))]
    out = []
    try:
        at = {}
        for n, m in enumerate(r["moments"], 1):
            at.setdefault(m["word"], []).append(n)
        sp = save(f"{stem}-momenti.png", r["sheet"]) if r["sheet"] else None
        if r["words"]:
            rows = [f"{hm(w['from'])} {w['text']}" + (f" [{', '.join(map(str, at[i]))}]" if i in at else "") for i, w in enumerate(r["words"])]
            wp = save(f"{stem}-parole.txt", ("\n".join(rows) + "\n").encode("utf-8"))
            n = size = 0
            while n < len(rows) and size + len(rows[n]) < TEXT_MAX:
                size += len(rows[n]) + 1
                n += 1
            out += [M("film.words_read" if r["read"] else "film.words_auto")] + rows[:n]
            if n < len(rows):
                out.append(M("film.words_more", n=len(rows) - n, path=str(wp)))
        elif r["voice"] is False:
            out.append(M("film.no_voice"))
        elif r["words_why"]:
            out.append(M("film.words_" + r["words_why"]))
        elif not r["read"]:   # la persona le ha tolte tutte: niente da dire
            out.append(M("film.words_none"))
        if sp:
            out.append(M("film.sheet_words" if r["words"] else "film.sheet_quiet", path=str(sp), at=", ".join(f"{n} = {hm(m['t'])}" for n, m in enumerate(r["moments"], 1))))
    except Exception as e:   # noqa: BLE001 — accanto al filmato non si scrive (host, disco)
        print(f"film: {e}", file=sys.stderr)
        return [M("film.not_ready_failed")]
    return out


def main(argv):
    if argv and argv[0] == "deliver":
        return deliver(argv[1:])
    if not argv or argv[0].startswith("-") or not os.path.isfile(argv[0]):
        print("usage: cm-film.py FILE [--json]", file=sys.stderr)
        return 2
    p = Path(argv[0])
    r = prepare(p)

    def save(name, data):
        (p.parent / name).write_bytes(data)
        return p.parent / name
    text = lines(r, save, p.stem)
    print(json.dumps(dict(r, sheet=bool(r["sheet"])), ensure_ascii=False) if "--json" in argv else "\n".join(text + [f"({r['took']} s)"]))
    return 0 if r["ok"] else 1


def deliver(argv):
    """Il filmato di `supervisor report`: nella casella della sessione (.claude-master-inbox, mai in un commit), qui o sul suo host,
    con parole e momenti accanto. Stampa il percorso e le righe del messaggio. Exit 0; 3 se il filmato non si e' potuto scrivere."""
    cwd = argv[argv.index("--cwd") + 1] if "--cwd" in argv else None
    name, src = argv[0], Path(argv[1])
    with contextlib.redirect_stdout(sys.stderr):
        RL, RH = _load("cm-relay"), _load("cm-report-host")
        resolved = _load("cm-rsession").resolve(name)
        row = {"cwd": cwd}
        if resolved:
            hosts = _load("cm-hosts")
            row = RH.row_of(hosts.remote_session_rows(), name, resolved)
            if not row:
                with contextlib.suppress(Exception):
                    hosts.poll_one(resolved[0], force=True)
                row = RH.row_of(hosts.remote_session_rows(), name, resolved)
        place = RL.Place(row) if row else None
        if not place or not place.ok():
            print(RL.M("report.host_no_session", name=name), file=sys.stderr)
            return 3
        try:
            mime = "video/" + src.suffix.lstrip(".").lower()
            dest, out = RL.film_save(place, RL.clean_name(src.name, mime) or f"filmato{src.suffix}", mime, src.read_bytes())
        except Exception as e:   # noqa: BLE001 — l'host non risponde, il disco e' pieno
            print(RL.M("report.host_not_saved", name=name, error=str(e)[:200]), file=sys.stderr)
            return 3
    print("\n".join([str(dest), *out]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
