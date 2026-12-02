#!/usr/bin/env python3
"""cm-closesave — prima di chiudere una sessione, il suo passaggio di consegne (19/11/2026, supervisor-chiudi-salva-19-11;
l'utente alle 15:10: «se chiudo da supervisor la sessione prima di exit dovrebbe controllare se occorre salvare stato,
eseguire e poi chiudere»; alle 15:16 i due tasti dell'app, «Salva e chiudi» e «Chiudi senza salvare»).

  cm-closesave.py save NOME [--deadline S]   chiede alla sessione il passaggio di consegne se serve, aspetta la fine
                                             del suo turno (al piu' S secondi, default close.save_timeout_s = 180) e
                                             stampa {handoff, file, reason}; `supervisor close` poi chiude
  cm-closesave.py settle NOME [--wait S]     lo stato della sessione (idle, busy, waiting, ?), aspettando al piu' S
                                             secondi (close.settle_s = 30) che smetta di lavorare
Una sessione che non e' Claude (nessun session_id nel registro: un processo qualsiasi in tmux) non ha niente da salvare.
La sessione decide da se': scrive il passaggio di consegne, o risponde «niente da salvare».

I pezzi qui li usa anche il relay (op close con save, chiusure armate): il testo della richiesta, il passaggio di
consegne scritto dopo un momento, il record della chiusura in <state_dir>/closed/<tmux>.json (quello che lo stato
pubblica in sessions[].closed) e lo stato «sta salvando» in <state_dir>/closing/<tmux>.json per una chiusura dal PC.
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cm = _load("cm-config")
CFG = cm.load(warn=False)
M = lambda k, **kw: cm.msg(CFG, k, **kw)  # noqa: E731
STATE = Path(cm.expand(CFG["state_dir"]))
EXPIRED = "save_expired"   # closed.reason: il tempo del salvataggio e' scaduto e la sessione e' stata chiusa lo stesso


def timeout_s():
    return float(os.environ.get("CM_CLOSE_SAVE_TIMEOUT_S") or (CFG.get("close") or {}).get("save_timeout_s") or 180)


def prompt():
    return M("close.save_prompt")


def _safe(tm):
    return re.sub(r"[^A-Za-z0-9_.:-]", "_", tm)


# 02/12/2026 (sup-chiusure-rapide-02-12; il maintainer alle 17:50: «dobbiamo abbreviare i tempi di chiusura, possibilmente anche
# in quella col salvataggio»): la trascrizione dice da sola quando un turno e' finito (la voce system turn_duration che Claude
# Code scrive dopo gli hook di Stop) e se c'e' qualcosa di nuovo da salvare. Una sessione su win non ha hook: li' e' l'unico
# segno della fine del turno di salvataggio, e il relay chiudeva solo alla scadenza.
TAIL = 512 * 1024
ASK_SLACK_S = 120   # l'ora della richiesta nella copia viene dall'orologio dell'altro host


def entries(path, tail=TAIL):
    """Le voci della coda della trascrizione `path` (al piu' `tail` byte), e se la coda e' il file intero."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - tail))
            raw = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return [], False
    out = []
    for ln in raw[1:] if size > tail else raw:   # la prima riga di una coda tagliata e' a meta'
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        if isinstance(d, dict):
            out.append(d)
    return out, size <= tail


def entry_text(e):
    c = (e.get("message") or {}).get("content")
    if isinstance(c, str):
        return c
    return "\n".join(str(x.get("text") or "") for x in c or [] if isinstance(x, dict) and x.get("type") == "text")


def turn_starter(e):
    """Una voce che apre un turno: un prompt della persona o dell'app, o il messaggio di un'altra sessione (cosi' arriva una
    richiesta del relay per il socket: isMeta, dentro <cross-session-message>). Non un tool_result, non le altre voci meta."""
    if e.get("type") != "user" or e.get("isSidechain"):
        return False
    c = (e.get("message") or {}).get("content")
    if isinstance(c, list) and any(isinstance(x, dict) and x.get("type") == "tool_result" for x in c):
        return False
    t = entry_text(e)
    return bool(t.strip()) and (not e.get("isMeta") or "<cross-session-message" in t)


def turn_end(e):
    return e.get("type") == "system" and e.get("subtype") == "turn_duration"


def epoch_of(e):
    return _epoch(e.get("timestamp"))


def close_markers():
    """L'inizio delle due richieste di chiusura (Salva e chiudi, Chiudi comunque), nella lingua della configurazione."""
    return [x for x in (M("close.save_prompt")[:60], M("relay.close_force_handoff")[:60]) if x.strip()]


def asked_turn_end(path, since):
    """L'epoch della fine del turno che risponde alla richiesta di chiusura, o None: l'ultima voce con la richiesta, non piu'
    vecchia di `since` (oltre ASK_SLACK_S di scarto), poi una turn_duration senza un altro prompt in mezzo."""
    es, _ = entries(path)
    marks = close_markers()
    i = next((k for k in range(len(es) - 1, -1, -1) if es[k].get("type") == "user" and any(m in entry_text(es[k]) for m in marks)), None)
    if i is None or epoch_of(es[i]) < float(since) - ASK_SLACK_S:
        return None
    for e in es[i + 1:]:
        if turn_starter(e):
            return None
        if turn_end(e):
            return epoch_of(e) or time.time()
    return None


def nothing_to_save(row):
    """Il passaggio di consegne non serve, e la sessione si chiude senza il turno del modello: → {why, file} o None.
    Solo per una sessione di qui ferma, e solo nei casi certi:
      empty     la conversazione (tutta nella coda letta) non ha nessun prompt;
      handoff   l'ultimo turno e' finito registrando un passaggio di consegne (`handoff --written`, l'ultimo strumento del
                turno), e il file c'e': file = quel passaggio;
      answered  l'ultimo turno ha gia' risposto a una richiesta di chiusura.
    Senza trascrizione si chiede come prima: un account letto male non deve far saltare un salvataggio."""
    if not row or not row.get("session_id") or (row.get("host") and row.get("host") != "local"):
        return None
    try:
        path = _load("cm-core").transcript_of(row)
    except Exception:   # noqa: BLE001 — nel dubbio si chiede
        return None
    if not path:
        return None
    es, whole = entries(path)
    starts = [k for k, e in enumerate(es) if turn_starter(e)]
    if not starts:
        return {"why": "empty", "file": None} if whole else None
    s = starts[-1]
    if any(m in entry_text(es[s]) for m in close_markers()) and any(turn_end(e) for e in es[s + 1:]):
        return {"why": "answered", "file": None}
    ho = _load("cm-handoff")
    last = None
    for e in es[s + 1:]:
        if e.get("isSidechain") or e.get("type") != "assistant":
            continue
        for x in (e.get("message") or {}).get("content") or []:
            if isinstance(x, dict) and x.get("type") == "tool_use":
                last = x
    if not last or last.get("name") != "Bash":
        return None
    m = ho.WRITTEN_RE.search(str((last.get("input") or {}).get("command") or ""))
    if not m:
        return None
    p = Path(os.path.expanduser(next(g for g in m.groups() if g)))
    try:
        ok = p.is_file() and p.stat().st_size > 0 and p.stat().st_mtime >= epoch_of(es[s]) - 5
    except OSError:
        ok = False
    return {"why": "handoff", "file": str(p)} if ok else None


def handoff_since(cwd, since):
    """Il passaggio di consegne scritto per `cwd` da `since` in poi (il puntatore di `supervisor handoff --written`, e
    anche quello di fable-director, che passa da li'), o None."""
    if not cwd:
        return None
    try:
        ho = _load("cm-handoff")
        p = ho.pointer(cwd)
        d = json.loads(p.read_text())
    except (OSError, ValueError, AttributeError):
        return None
    if float(d.get("at") or 0) + 1 >= float(since) and d.get("path") and Path(d["path"]).is_file():
        return d["path"]
    return None


def closing_path(tm):
    return STATE / "closing" / f"{_safe(tm)}.json"


def set_closing(tm, mode, at, deadline):
    p = closing_path(tm)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"tmux": tm, "mode": mode, "at": int(at), "deadline": int(deadline) if deadline else None}))


def clear_closing(tm):
    closing_path(tm).unlink(missing_ok=True)


def closing_all(now=None):
    """{tmux: {mode, at, deadline}} delle chiusure dal PC in corso; una piu' vecchia di un'ora va via."""
    now = now or time.time()
    out = {}
    d = STATE / "closing"
    for f in d.glob("*.json") if d.is_dir() else []:
        try:
            r = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if now - float(r.get("at") or 0) > 3600:
            f.unlink(missing_ok=True)
            continue
        out[r.get("tmux") or f.stem] = {"mode": r.get("mode"), "at": r.get("at"), "deadline": r.get("deadline")}
    return out


def write_closed(row, handoff_file, reason=None, by=None, extra=None):
    """Il record della chiusura (closed_dir del relay): lo stato lo pubblica come sessions[].closed della gone."""
    tm = row.get("tmux") or row.get("name") or ""
    rec = dict(extra or {}, name=row.get("name") or tm, tmux=tm, cwd=row.get("cwd") or "", account=row.get("account") or "",
               session_id=row.get("session_id") or (extra or {}).get("session_id") or None, closed_at=int(time.time()), by=by or None,
               handoff=bool(handoff_file), handoff_file=handoff_file or None, reason=reason or None)
    d = STATE / "closed"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{_safe(tm)}.json").write_text(json.dumps(rec, ensure_ascii=False))
    return rec


def _cli():
    return os.environ.get("CM_CLOSESAVE_CM") or str(HERE / "supervisor")


def _row(name):
    try:
        out = subprocess.run([_cli(), "sessions", "--json", "--no-screen"], capture_output=True, text=True, timeout=60).stdout
        rows = json.loads(out) if out.strip().startswith("[") else []
    except (OSError, ValueError, subprocess.SubprocessError):
        rows = []
    return next((r for r in rows if (r.get("tmux") or r.get("name")) == name), None)


def _stopped_since(sid, since):
    core = _load("cm-core")
    return any(x.get("event") == "stop" and x.get("session_id") == sid and _epoch(x.get("ts")) >= since for x in core.ledger_rows())


def _epoch(ts):
    import datetime
    try:
        return datetime.datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def save(name, deadline_s=None, remote=False):
    """Il salvataggio prima di `close`. → {handoff, file, reason}. Locale: la sessione deve essere ferma (aspetta che lo
    diventi entro il tempo), poi il prompt, poi la fine del suo turno. Remota (win): il prompt con talk e l'attesa della
    risposta, nello stesso tempo."""
    deadline_s = timeout_s() if deadline_s is None else float(deadline_s)
    t0 = time.time()
    end = t0 + deadline_s
    if remote:
        set_closing(name, "save", t0, end)
        r = subprocess.run([_cli(), "talk", name, prompt(), "--wait", str(int(deadline_s))], capture_output=True, text=True,
                           timeout=deadline_s + 60)
        set_closing(name, "exit", t0, end)
        return {"handoff": False, "file": None, "reason": None if r.returncode == 0 else EXPIRED, "answer": r.stdout.strip()[-400:]}
    row = _row(name)
    if not row or not row.get("session_id"):
        return {"handoff": False, "file": None, "reason": None, "skipped": "not_claude"}
    set_closing(name, "save", t0, end)
    while (row.get("status") != "idle" or row.get("waiting")) and time.time() < end:
        time.sleep(2)
        row = _row(name) or row
    if time.time() >= end:
        set_closing(name, "exit", t0, end)
        return {"handoff": False, "file": None, "reason": EXPIRED, "row": row}
    skip = nothing_to_save(row)   # 02/12 (sup-chiusure-rapide-02-12): niente da salvare, niente turno del modello
    if skip:
        set_closing(name, "exit", t0, end)
        return {"handoff": bool(skip["file"]), "file": skip["file"], "reason": None, "row": row, "nothing": skip["why"]}
    asked = time.time()
    subprocess.run([_cli(), "talk", name, prompt(), "--no-wait"], capture_output=True, text=True, timeout=120)
    while time.time() < end and not _stopped_since(row["session_id"], asked):
        time.sleep(2)
    done = _stopped_since(row["session_id"], asked)
    f = handoff_since(row.get("cwd"), asked)
    set_closing(name, "exit", t0, end)
    return {"handoff": bool(f), "file": f, "reason": None if done else EXPIRED, "row": row}


def settle_s():
    return float(os.environ.get("CM_CLOSE_SETTLE_S") or (CFG.get("close") or {}).get("settle_s") or 30)


def state_of(name):
    """Lo stato per cm-close.sh, con lo schermo (una domanda a video e' «waiting» solo leggendolo): idle, busy, waiting, ?."""
    try:
        out = subprocess.run([_cli(), "sessions", "--json"], capture_output=True, text=True, timeout=60).stdout
        rows = json.loads(out) if out.strip().startswith("[") else []
    except (OSError, ValueError, subprocess.SubprocessError):
        rows = []
    r = next((r for r in rows if (r.get("tmux") or r.get("name")) == name), None)
    if not r:
        return "?"
    return "waiting" if r.get("waiting") else (r.get("status") or "?")


def settle(name, wait_s=None):
    """24/11/2026 (supervisor-close-autoclear-24-11): dopo il salvataggio la sessione puo' essere ancora al lavoro per un momento
    (lo Stop hook del turno del passaggio di consegne, un prompt arrivato in quel mentre): si aspetta che si fermi, al
    piu' wait_s (close.settle_s, 30 s), prima di decidere. Solo busy si aspetta: una domanda aperta non si risolve da sola."""
    wait_s = settle_s() if wait_s is None else float(wait_s)
    end = time.time() + wait_s
    st = state_of(name)
    while st == "busy" and time.time() < end:
        time.sleep(1)
        st = state_of(name)
    return st


def main(argv):
    if argv[:1] == ["save"] and len(argv) >= 2:
        dl = None
        if "--deadline" in argv:
            dl = float(argv[argv.index("--deadline") + 1])
        res = save(argv[1], dl, remote="--remote" in argv)
        row = res.pop("row", None) or {"tmux": argv[1], "name": argv[1]}
        if not res.get("skipped"):
            write_closed(row, res.get("file"), M("close.reason_expired") if res.get("reason") else None, by="pc")
        if "--line" in argv:   # per cm-close.sh: la riga da dire, gia' nella lingua della configurazione
            if not res.get("skipped"):
                key = "close.saved_handoff" if res.get("handoff") else ("close.save_expired" if res.get("reason") else "close.saved_nothing")
                print(M(key, name=argv[1], file=res.get("file") or "", s=int(timeout_s())))
        else:
            print(json.dumps(res, ensure_ascii=False))
        return 0
    if argv[:1] == ["settle"] and len(argv) >= 2:   # per cm-close.sh: lo stato, aspettata la fine del lavoro
        print(settle(argv[1], argv[argv.index("--wait") + 1] if "--wait" in argv else None))
        return 0
    if argv[:1] == ["clear"] and len(argv) == 2:
        clear_closing(argv[1])
        return 0
    if argv[:1] == ["drop"] and len(argv) == 2:   # la chiusura non e' riuscita: niente record, niente «sta chiudendo»
        clear_closing(argv[1])
        (STATE / "closed" / f"{_safe(argv[1])}.json").unlink(missing_ok=True)
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
