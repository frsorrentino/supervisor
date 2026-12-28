#!/usr/bin/env python3
"""Un filmato arriva alla sessione con le parole col minuto e i fotogrammi dei momenti giusti (28/12/2026,
supervisor-filmati-parole-28-12, contratto 1.194). Prima arrivava solo il percorso.

I filmati qui sono finti: uno sfondo con un riquadro bianco che salta in un punto e a un secondo noti. Il modello delle parole e'
un programma finto che risponde come cm-film-words.py: quello vero gira solo dove c'e'. Senza ffmpeg si prova solo che il filmato
arriva come prima.

FP1 senza voce: i momenti in cui cambia qualcosa, ritagliati li'; il foglio e' un PNG accanto al filmato; il messaggio lo dice
FP2 con la voce: le frasi col minuto, per ogni frase uno o due riquadri dentro il suo tempo, le parole in un file accanto, e
    «puo' sbagliare»; una frase mentre e' tutto fermo ha lo schermo intero; un filmato girato resta dritto
FP3 senza modello, col modello occupato (un altro programma, un'altra trascrizione), con poca memoria, col modello che cade: solo i
    fotogrammi, e il motivo; il modello non parte
FP4 oltre il tempo, o un file rotto: il filmato arriva come prima e il messaggio lo dice; il programma lento viene fermato
FP5 dal telefono, uno solo: il filmato, le parole e il foglio nella casella della sessione, un messaggio solo
FP6 film_words: le parole prima di mandare; il report con lo stesso id non scarica di nuovo; con `words` valgono quelle rilette;
    alla fine non resta niente; un file che non e' un filmato e' rifiutato; un filmato mai mandato si toglie da solo
FP7 piu' allegati insieme: il tempo e' uno per tutti; un file normale resta com'era
FP8 supervisor report dal PC: il filmato nella casella col suo nome, mai fra le immagini come .png; verso un altro host i tre file
    sono la' e il messaggio ha i percorsi di la'
FP9 senza ffmpeg il messaggio e' quello di prima
FP10 il silenzio non carica il modello (cm-film-words.py, dove c'e' numpy)
"""
import importlib.util
import json
import os
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
home, ws = tmp / "home", tmp / "home" / "ws"
proj = ws / "personali" / "atlas-shop"
winroot = tmp / "win"
for d in (home / ".claude" / "sessions", proj, winroot, tmp / "state", tmp / "relay", tmp / "model"):
    d.mkdir(parents=True, exist_ok=True)
fake = tmp / "fake-python"
fake.write_text("#!/bin/sh\necho \"$@\" >> " + str(tmp / "ran.log") + "\ncat > /dev/null\n[ -f " + str(tmp / "slow") + " ] && { echo $$ > " + str(tmp / "slow.pid") + "; sleep 60; }\n"
                "[ -f " + str(tmp / "broken") + " ] && { echo boom >&2; exit 3; }\ncat " + str(tmp / "words.json") + "\n")
fake.chmod(0o755)
SAID = [{"from": 0.2, "to": 1.6, "text": "Qui è tutto fermo."}, {"from": 2.2, "to": 4.0, "text": "Il riquadro salta."}]
(tmp / "words.json").write_text(json.dumps({"voice": True, "words": SAID}))
cfg = tmp / "config.json"
FILM = {"python": str(fake), "model": str(tmp / "model"), "device": "CPU", "min_free_mb": 1}
cfg.write_text(json.dumps({
    "language": "it", "state_dir": str(tmp / "state"), "workspace": {"root": str(ws), "root_session_name": "master", "project_dirs": ["personali"]},
    "accounts": {"personale": {"config_dir": str(home / ".claude")}}, "default_account": "personale", "registry": {"file": str(tmp / "registry.json")},
    "terminal": {"backend": "none"}, "relay": {"enabled": False, "dir": str(tmp / "relay")}, "film": FILM,
    "hosts": {"win": {"kind": "windows-native", "transport": {"ssh": "win"}, "confirmed_at": "2026-10-01T23:50:00+02:00", "roles": ["compute", "sessions"],
                      "trust": {"level": "work", "accounts": ["personale"], "secrets": False, "clients": False},
                      "sessions": {"root": "W:/cm", "allow": ["personali/*"], "deny": [], "start_timeout_s": 4}}}}))
ENV = {"PATH": os.environ["PATH"], "HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg), "CLAUDE_CONFIG_DIR": str(home / ".claude"),
       "CM_RSESSION_ADAPTER": str(T.ROOT / "tests" / "lib" / "fake-rsession-adapter.py"), "FAKE_WIN_ROOT": str(winroot), "CM_PROC_SCAN_PIDS": "",
       "CM_LAUNCH_NO_TTY": "1", "CM_RELAY_NO_PUSH": "1"}
os.environ.clear()
os.environ.update(ENV)


def load(name):
    sp = importlib.util.spec_from_file_location(name.replace("-", "_") + "_fp", T.SCRIPTS / f"{name}.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


RL = load("cm-relay")
FM = RL.film_mod()
RL._load = (lambda real: lambda n: FM if n == "cm-film" else real(n))(RL._load)
HAS = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
SENT, DOWN, DROPPED = [], [], []
SHARED = {}


def rtdb(method, path, doc=None, params=None, **k):
    if method == "DELETE":
        DROPPED.append(path)
        return None
    if path.startswith("share/") and path.endswith("/meta"):
        return None
    if path.startswith("share/"):
        DOWN.append(path)
        return SHARED.get(path[6:])
    return {}


RL.rtdb = rtdb
RL.key = lambda *a, **k: b"k" * 32
RL.C.decrypt = lambda doc, k: doc["plain"]
RL.mark_done_now = lambda: None
RL.person_cards = lambda *a, **k: ("", None)
RL.talk_with_cards = lambda tm, msg, rid, *a: SENT.append(msg) or (0, "ok")
RL._json_cmd = lambda *a: [{"name": "atlas-shop", "tmux": "atlas-shop", "cwd": str(proj), "host": None}]
INBOX = proj / ".claude-master-inbox"


def upload(sid, name, mime, data):
    import base64
    SHARED[sid] = {"enc": "x", "plain": {"mime": mime, "name": name, "data": base64.b64encode(data).decode()}}


def send(**cmd):
    n = len(SENT)
    ok = RL.share_report(dict({"op": "report", "device": "phone", "by": "phone"}, **cmd), "atlas-shop", "atlas-shop")
    return ok, SENT[n:]


def inbox():
    return sorted(p.name.split("-", 2)[2] for p in INBOX.glob("2*")) if INBOX.is_dir() else []


def empty():
    shutil.rmtree(INBOX, ignore_errors=True)
    (tmp / "ran.log").unlink(missing_ok=True)


def png(p):
    b = Path(p).read_bytes()
    return struct.unpack(">II", b[16:24]) if b[:8] == b"\x89PNG\r\n\x1a\n" else None


T.check("FP1 a video is known by its type or by its name; an image and a document are not",
        FM.is_film("a.webm") and FM.is_film("x", "video/mp4") and FM.is_film("A.MOV") and not FM.is_film("a.png", "image/png") and not FM.is_film("mp4") and not FM.is_film("a.pdf", "application/pdf"), "")

if HAS:
    # lo sfondo grigio, un riquadro bianco che a 3 s salta da sinistra in alto a destra in basso; 6 s, 640x360
    VF = "drawbox=x=40:y=30:w=70:h=70:color=white:t=fill:enable='lt(t,3)',drawbox=x=520:y=260:w=70:h=70:color=white:t=fill:enable='gte(t,3)'"
    def film(name, *more, audio=True, vf=VF):
        f = tmp / name
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=gray:s=640x360:r=30:d=6", *(["-f", "lavfi", "-i", "sine=440:d=6"] if audio else []),
                        "-vf", vf, *more, "-shortest", str(f)], check=True)
        return f
    mute, loud = film("muto.mkv", audio=False), film("voce.mkv")
    ran = lambda: (tmp / "ran.log").read_text().count("\n") if (tmp / "ran.log").is_file() else 0  # noqa: E731

    def prep(f, **conf):
        FM.CFG["film"] = dict(FILM, **conf)
        r = FM.prepare(f)
        got = {}
        rows = FM.lines(r, lambda n, b: got.update({n: b}) or tmp / n, f.stem)
        FM.CFG["film"] = dict(FILM)
        return r, rows, got

    r1, rows1, got1 = prep(mute)
    m1 = r1["moments"]
    near = lambda m: 3 <= m["t"] < 3.4  # noqa: E731
    inside = lambda m, x, y: m["box"][0] <= x <= m["box"][0] + m["box"][2] and m["box"][1] <= y <= m["box"][1] + m["box"][2]  # noqa: E731
    T.check("FP1 no voice: the moment right after something changes, cropped there; the model is not called; the message says there is no voice",
            r1["ok"] and r1["voice"] is False and len(m1) == 1 and near(m1[0]) and (inside(m1[0], 75 / 640, 65 / 360) or inside(m1[0], 555 / 640, 295 / 360))
            and m1[0]["box"][2] < 0.7 and ran() == 0 and "non c'è voce" in rows1[0] and "0:03" in rows1[-1], f"{ {k: v for k, v in r1.items() if k != 'sheet'} } {rows1}")
    (tmp / "s.png").write_bytes(r1["sheet"])
    T.check("FP1 the sheet is a PNG, one tile with the shape of the video", set(got1) == {"muto-momenti.png"} and png(tmp / "s.png") == (640, 360), f"{list(got1)} {png(tmp / 's.png')}")

    r2, rows2, got2 = prep(loud)
    by = {}
    for m in r2["moments"]:
        by.setdefault(m["word"], []).append(m)
    T.check("FP2 with voice: each sentence has one or two moments within its time; the one that sees the jump is cropped on it, the one with nothing moving has the whole screen",
            r2["ok"] and r2["voice"] and r2["words"] == SAID and set(by) == {0, 1} and all(1 <= len(v) <= 2 for v in by.values()) and near(by[1][0])
            and by[0][0]["box"] == [0.0, 0.0, 1.0] and all(SAID[i]["from"] - .2 <= m["t"] <= SAID[i]["to"] + .2 for i, v in by.items() for m in v), str(r2["moments"]))
    T.check("FP2 the message: the sentences with their time and their tiles, that the transcription is automatic and can be wrong, the sheet; the words in a file too",
            "può sbagliare" in rows2[0] and rows2[1] == "0:00 Qui è tutto fermo. [1]" and rows2[2] == "0:02 Il riquadro salta. [2]" and "voce-momenti.png" in rows2[3]
            and "1 = 0:00, 2 = 0:0" in rows2[3] and got2["voce-parole.txt"].decode().splitlines() == rows2[1:3], str(rows2))
    turned = tmp / "girato.mp4"
    try:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(film("dritto.mp4", "-pix_fmt", "yuv420p", audio=False)), "-c", "copy", str(tmp / "copia.mp4")], check=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-display_rotation", "90", "-i", str(tmp / "copia.mp4"), "-c", "copy", str(turned)], check=True)
        r9 = prep(turned)[0]
        (tmp / "t.png").write_bytes(r9["sheet"] or b"")
        T.check("FP2 a video turned by the phone: the tiles are upright", r9["ok"] and png(tmp / "t.png") == (360, 640), str(png(tmp / "t.png")))
    except subprocess.CalledProcessError as e:
        print(f"  --  FP2 turned video skipped: this ffmpeg cannot write it ({e})")
    many = [{"from": i * .1, "to": i * .1 + .1, "text": "parola " * 20} for i in range(60)]
    (tmp / "words.json").write_text(json.dumps({"voice": True, "words": many}))
    r2b, rows2b, _ = prep(loud)
    (tmp / "words.json").write_text(json.dumps({"voice": True, "words": SAID}))
    T.check("FP2 many sentences: at most 12 tiles, the message within its cap and the rest named in the file",
            r2b["ok"] and len(r2b["moments"]) == FM.MOMENTS_MAX and sum(map(len, rows2b)) < FM.TEXT_MAX + 900 and "altre" in rows2b[-2] and "voce-parole.txt" in rows2b[-2], str(rows2b[-2:]))

    n0 = ran()
    dummy = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "modello-di-prova-fp"])
    time.sleep(.3)
    lock = open(tmp / "state" / "film.lock", "w")
    cases = {"no_model": prep(loud, model=""), "no_model2": prep(loud, python=str(tmp / "manca")), "busy": prep(loud, busy=["modello-di-prova-fp"]), "memory": prep(loud, min_free_mb=10 ** 9)}
    dummy.kill()
    dummy.wait()
    FM.fcntl.flock(lock, FM.fcntl.LOCK_EX)
    cases["busy2"] = prep(loud, busy=["modello-di-prova-fp"])
    lock.close()
    n1 = ran()
    (tmp / "broken").touch()
    cases["failed"] = prep(loud)
    (tmp / "broken").unlink()
    T.check("FP3 no model, a model already in use by another program or by another transcription, little memory: the model does not start; it breaks: the frames are there all the same, with the reason",
            n1 == n0 and all(r["ok"] and r["words"] == [] and r["words_why"] == k.rstrip("2") and r["moments"] and r["sheet"] and "non è trascritta" in rows[0] and len(rows) == 2
                             for k, (r, rows, _) in cases.items()), str({k: (r["ok"], r["words_why"], rows[:1]) for k, (r, rows, _) in cases.items()}))

    (tmp / "slow").touch()
    t0 = time.time()
    r4, rows4, got4 = prep(loud, max_s=2)
    took = time.time() - t0
    (tmp / "slow").unlink()
    pid = int((tmp / "slow.pid").read_text())
    alive = Path(f"/proc/{pid}/stat").is_file() and Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    bad = tmp / "rotto.mp4"
    bad.write_bytes(b"non un filmato" * 50)
    r4b, rows4b, got4b = prep(bad)
    T.check("FP4 over the time, or a broken file: nothing prepared, the message says so in one line, and the slow program is stopped",
            not r4["ok"] and r4["why"] == "late" and took < 6 and not alive and got4 == {} and len(rows4) == 1 and "2 secondi" in rows4[0]
            and not r4b["ok"] and r4b["why"] == "failed" and got4b == {} and len(rows4b) == 1, f"{took} {alive} {rows4} {rows4b}")

    empty()
    upload("s1", "prova uno.mkv", "video/x-matroska", loud.read_bytes())
    ok5, msg5 = send(arg="s1", text="Guarda il riquadro")
    files5 = inbox()
    T.check("FP5 from the phone: the video, the words and the sheet in the session's inbox, one message with the words, the paths and the text",
            ok5[0] and files5 == ["prova uno-momenti.png", "prova uno-parole.txt", "prova uno.mkv"] and len(msg5) == 1 and "Il riquadro salta. [2]" in msg5[0]
            and all(str(p) in msg5[0] for p in INBOX.glob("2*") if p.suffix != ".txt") and msg5[0].endswith("Guarda il riquadro") and "share/s1" in DROPPED, f"{ok5} {files5} {msg5}")

    empty()
    DOWN.clear()
    upload("s2", "clip.mkv", "video/x-matroska", loud.read_bytes())
    w = RL.execute({"op": "film_words", "arg": "s2", "device": "phone", "by": "phone"})
    d6 = json.loads(w[1])
    n6, down6, drop6 = ran(), len(DOWN), "share/s2" in DROPPED
    again = RL.execute({"op": "film_words", "arg": "s2", "device": "phone", "by": "phone"})
    ok6, msg6 = send(arg="s2", text="", words=[{"from": 2.2, "to": 4.0, "text": "Il riquadro bianco salta."}, {"from": "x"}, 7])
    T.check("FP6 film_words: the words before sending, nothing sent, the video still there; the report with the same id does not download it nor transcribe it again",
            w[0] and {k: d6[k] for k in ("id", "voice", "words", "why")} == {"id": "s2", "voice": True, "words": SAID, "why": None} and d6["duration"] == 6.0
            and not drop6 and again[1] == w[1] and down6 == len(DOWN) == 1 and n6 == ran() == 1, f"{w} {DOWN} {ran()}")
    T.check("FP6 the words read again by the person are the ones that arrive, and the message says so; then nothing is left",
            ok6[0] and "rilette" in msg6[0] and "Il riquadro bianco salta. [1" in msg6[0] and "può sbagliare" not in msg6[0] and "tutto fermo" not in msg6[0]
            and not list((tmp / "relay" / "film").glob("*")) and "share/s2" in DROPPED, f"{ok6} {msg6}")
    upload("s3", "nota.pdf", "application/pdf", b"%PDF-1.4 x")
    upload("s4", "clip.mkv", "video/x-matroska", loud.read_bytes())
    no = RL.execute({"op": "film_words", "arg": "s3", "device": "phone", "by": "phone"})
    RL.execute({"op": "film_words", "arg": "s4", "device": "phone", "by": "phone"})
    kept = len(list((tmp / "relay" / "film").glob("s4.*")))
    RL.prune_share(time.time() + 60)
    kept2 = len(list((tmp / "relay" / "film").glob("s4.*")))
    RL.prune_share(time.time() + RL.FILM_KEEP_S + 60)
    T.check("FP6 a file that is not a video is refused; a video never sent goes away by itself after half an hour",
            not no[0] and "non è un filmato" in no[1] and kept == kept2 == 2 and not list((tmp / "relay" / "film").glob("*")), f"{no} {kept} {kept2}")

    empty()
    (tmp / "slow").touch()
    RL.CFG["film"] = FM.CFG["film"] = dict(FILM, max_s=3)
    for s in ("a", "b"):
        upload(s, f"{s}.mkv", "video/x-matroska", loud.read_bytes())
    t0 = time.time()
    ok7, msg7 = send(arg="a,b,s3", text="tre file")
    took7 = time.time() - t0
    (tmp / "slow").unlink()
    FM.CFG["film"] = dict(FILM)
    empty_after = inbox()
    T.check("FP7 more attachments: one time for all of them, every file arrives, a plain file as before, one message",
            ok7[0] and took7 < 8 and len(msg7) == 1 and msg7[0].count("Il filmato è intero") == 2 and empty_after == ["a.mkv", "b.mkv", "nota.pdf"], f"{took7} {msg7} {empty_after}")

    empty()
    (winroot / "registry.json").write_text(json.dumps([{"name": "bluey", "sessionId": "sid-bluey", "cwd": "W:\\cm-sessions\\personali\\bluey", "status": "idle", "pid": 4242,
                                                        "startedAt": int(time.time() * 1000), "bridgeSessionId": "session_FAKE"}]))
    subprocess.run([sys.executable, str(T.SCRIPTS / "cm-hosts.py"), "poll", "win", "--force"], capture_output=True, text=True, env=ENV, timeout=120)
    rp = lambda *a: subprocess.run([str(T.SCRIPTS / "cm-report.sh"), *a], capture_output=True, text=True, env=ENV, timeout=180)  # noqa: E731
    r8 = rp(str(proj), str(loud), "Guarda qui", "--no-launch")
    T.check("FP8 supervisor report with a video: in the session's inbox with its name, its words and its sheet; never a .png among the images",
            r8.returncode == 0 and inbox() == ["voce-momenti.png", "voce-parole.txt", "voce.mkv"] and not (proj / "docs").exists() and "voce.mkv" in r8.stdout, f"{r8.returncode} {r8.stdout} {r8.stderr[-300:]} {inbox()}")
    r8w = rp(str(proj), str(loud), "Guarda qui", "--session", "win:bluey")
    there = sorted(p.name.split("-", 2)[2] for p in winroot.rglob(".claude-master-inbox/2*"))
    log = (winroot / "calls.jsonl").read_text() if (winroot / "calls.jsonl").is_file() else ""
    T.check("FP8 to a session on another host: the three files are there, and the message has the paths of there and the words",
            r8w.returncode == 0 and there == ["voce-momenti.png", "voce-parole.txt", "voce.mkv"] and "Il riquadro salta. [2]" in log and "W:" in log and str(INBOX) not in log and "Guarda qui" in log,
            f"{r8w.returncode} {r8w.stdout} {r8w.stderr[-400:]} {there} {log[-600:]}")
else:
    print("  --  no ffmpeg here: FP1-FP8 skipped")

empty()
upload("s9", "clip.mkv", "video/x-matroska", b"\x1aE\xdf\xa3" * 100)
which = shutil.which
FM.shutil.which = lambda *a, **k: None
ok9, msg9 = send(arg="s9", text="Guarda")
FM.shutil.which = which
T.check("FP9 without ffmpeg the message is the one of before: the file, its path, the text", ok9[0] and inbox() == ["clip.mkv"] and len(msg9) == 1 and msg9[0].count("\n") == 2
        and "ti ho mandato il file clip.mkv" in msg9[0] and msg9[0].endswith("\n\nGuarda"), f"{ok9} {msg9}")
try:
    import numpy  # noqa: F401
    quiet = subprocess.run([sys.executable, str(T.SCRIPTS / "cm-film-words.py"), "/nessun-modello", "CPU", "", "it"], input=b"\0" * 64000 * 4, capture_output=True, timeout=60)
    T.check("FP10 on silence the words program answers no voice without loading the model", quiet.returncode == 0 and json.loads(quiet.stdout) == {"voice": False, "words": []}, str(quiet))
except ImportError:
    print("  --  no numpy here: FP10 skipped")
rel = (T.ROOT / "details" / "relay.md").read_text()
FX = json.loads((T.ROOT / "tests" / "fixtures" / "relay" / "film-words-sample.json").read_text())
T.check("FP11 the contract is in details/relay.md; the fixture has the fields of the real answer; film_words is offered and has its own lane",
        "Contract 1.194" in rel and set(FX["result"]) == {"id", "duration", "voice", "words", "why"} and set(FX["result"]["words"][0]) == {"from", "to", "text"} == set(FX["report"]["words"][0])
        and (not HAS or set(d6) == set(FX["result"])) and "film_words" in RL.PASSIVE_OPS and "film_words" in RL.FILE_OPS and "film_words" in RL.ARG_KEYED_OPS, "")
T.rm(tmp)
T.finish()
