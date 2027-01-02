#!/usr/bin/env python3
"""supervisor-cartella-sparita-02-01 (02/01/2027): la cartella di una sessione cancellata mentre la sessione e' aperta.

Claude Code da quel momento passa agli hook cwd «/»: la sessione risultava fuori dall'ambito, l'hook non chiedeva la push e la sua
riga del registro il relay la scartava; sul telefono restavano l'esito e le richieste di prima, e nessuno lo diceva.

CS1 cartella cancellata, cwd «/»: la push parte e il relay vede lo Stop con il suo esito, sotto la cartella di partenza; anche quando
    la cartella e' stata rimessa ma il processo e' ancora su «/»; anche senza la voce in sessions/ (dalla trascrizione)
CS2 partita fuori dall'ambito: privata come prima, con la cartella cancellata o no, e la sua trascrizione non si apre; una sessione
    che nessuno conosce, con cwd «/», resta privata
CS3 la cartella c'e' ancora: niente cambia (una sottocartella resta quella del payload; una cartella fuori dall'ambito resta privata)
CS4 l'avviso al telefono una volta sola, con il nome della sessione e la cartella; mai per una privata, mai alla chiusura; di nuovo se
    la cartella torna e sparisce un'altra volta; di notte senza suono
Cartelle finte in una cartella provvisoria: mai una vera.
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir()).resolve()
home, root, state, rd = tmp / "home", tmp / "ws", tmp / "state", tmp / "relay"
conf = home / ".claude"
for d in (root, state, rd, conf / "sessions"):
    d.mkdir(parents=True)
(rd / "serve.pid").write_text(str(os.getpid()))   # un demone «vivo»: la richiesta di push e' un file, nessuna push vera
cfg = tmp / "config.json"
BASE = {"language": "it", "state_dir": str(state), "accounts": {"personale": {"config_dir": str(conf)}}, "default_account": "personale",
        "workspace": {"root": str(root), "root_session_name": "capo"}, "terminal": {"backend": "none"}, "registry": {"file": str(tmp / "registry.json")},
        "relay": {"enabled": True, "dir": str(rd)}, "tasks": {"quiet_hours": []}}
cfg.write_text(json.dumps(BASE))
ENV = {"PATH": os.environ["PATH"], "HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg), "CM_PROC_SCAN_PIDS": "",
       "CM_TASKS_DB": str(tmp / "t.db"), "CM_RELAY_NO_PUSH": "1"}
os.environ.update({k: v for k, v in ENV.items() if k != "PATH"})
os.environ.pop("CLAUDE_CONFIG_DIR", None)
REQ = rd / "push-req" / "hook"


def sessione(sid, cartella, registro=True):
    """Una sessione aperta in `cartella`: la sua voce in sessions/ e la sua trascrizione, come le scrive Claude Code."""
    Path(cartella).mkdir(parents=True, exist_ok=True)
    if registro:
        (conf / "sessions" / f"{sid}.json").write_text(json.dumps({"pid": 1, "sessionId": sid, "cwd": str(cartella), "kind": "interactive"}))
    d = conf / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(cartella))
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{sid}.jsonl").write_text(json.dumps({"type": "user", "cwd": str(cartella), "sessionId": sid, "message": {"role": "user", "content": "x"}}) + "\n")
    return str(d / f"{sid}.jsonl")


def hook(ev, sid, cwd, tr="", **k):
    """(push chiesta?, la cartella della riga scritta nel registro)."""
    REQ.unlink(missing_ok=True)
    r = subprocess.run([sys.executable, str(T.SCRIPTS / "cm-hook.py"), ev], capture_output=True, text=True, timeout=60, env=dict(ENV, CM_HOOK_TMUX_NAME=sid),
                       input=json.dumps({"session_id": sid, "cwd": str(cwd), "transcript_path": tr, "hook_event_name": ev, **k}))
    assert r.returncode == 0, r.stderr
    rows = [json.loads(x) for x in (state / "ledger.jsonl").read_text().splitlines()] if (state / "ledger.jsonl").exists() else []
    return REQ.exists(), ([x["cwd"] for x in rows if x.get("session_id") == sid] or [None])[-1]


def stop(sid, cwd, tr="", testo="Esito: fatto"):
    return hook("Stop", sid, cwd, tr, last_assistant_message=testo)


def avvisi(n, attesa=8.0):
    """Gli avvisi arrivati al telefono (l'hook li manda da un processo staccato): aspetta di averne n."""
    f, fine = rd / "local" / "events.json", time.time() + attesa
    while True:
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            d = {}
        out = [e for e in d.values() if str(e.get("ref") or "").startswith("folder:")]
        if len(out) >= n or time.time() > fine:
            return out
        time.sleep(0.1)


_s = importlib.util.spec_from_file_location("cm_core_cs", T.SCRIPTS / "cm-core.py")
core = importlib.util.module_from_spec(_s)
_s.loader.exec_module(core)


def visti(sid):
    """Gli esiti di quella sessione che arrivano al relay: il registro comune letto come fa lui."""
    return [x.get("esito") for x in core.ledger_rows() if x.get("session_id") == sid and x.get("event") == "stop"]


# CS1
atlas = root / "atlas"
tr1 = sessione("s-atlas", atlas)
prima = stop("s-atlas", atlas, tr1, "Esito: prima")
atlas.rmdir()
dopo = stop("s-atlas", "/", tr1, "Esito: cartella persa\nProssimi: ! Rimetti la cartella")
T.check("CS1 the folder is deleted and the hook gets cwd «/»: the push is asked, the row has the starting folder", prima == dopo == (True, str(atlas)), str((prima, dopo)))
T.check("CS1 the relay reads that outcome from the common ledger", visti("s-atlas") == ["Esito: prima", "Esito: cartella persa"], str(visti("s-atlas")))
atlas.mkdir()
T.check("CS1 the folder is put back, the process is still on «/»: still its folder", stop("s-atlas", "/", tr1) == (True, str(atlas)), "")
orbit = root / "orbit"
tr1b = sessione("s-orbit", orbit, registro=False)
orbit.rmdir()
T.check("CS1 without the entry in sessions/, from the transcript", stop("s-orbit", "/", tr1b) == (True, str(orbit)), "")

# CS2
segreta = tmp / "private-zone" / "secret"
tr2 = sessione("s-segreta", segreta)
p_prima = stop("s-segreta", segreta, tr2)[0]
segreta.rmdir()
p_dopo = stop("s-segreta", "/", tr2)[0]
(conf / "sessions" / "s-segreta.json").unlink()
p_senza = stop("s-segreta", "/", tr2)[0]
T.check("CS2 started outside the scope: private before, with the folder deleted, and without the entry in sessions/; the relay reads nothing of it",
        (p_prima, p_dopo, p_senza) == (False, False, False) and visti("s-segreta") == [], str((p_prima, p_dopo, p_senza, visti("s-segreta"))))
_h = importlib.util.spec_from_file_location("cm_hook_cs", T.SCRIPTS / "cm-hook.py")
HK = importlib.util.module_from_spec(_h)
_h.loader.exec_module(HK)
aperti = []
sys.addaudithook(lambda e, a: aperti.append(str(a[0])) if e == "open" else None)
pay = [{"session_id": s, "cwd": "/", "transcript_path": t} for s, t in (("s-segreta", tr2), ("s-orbit", tr1b))]
getattr(HK, "own_cwd", lambda _p: None)(pay[0])
getattr(HK, "own_cwd", lambda _p: None)(pay[1])
T.check("CS2 the transcript of the private one is not opened (the one in the scope is)", tr2 not in aperti and tr1b in aperti and pay[0]["cwd"] == "/", str(aperti[-6:]))
sciolta = stop("s-ignota", "/")
T.check("CS2 a session nobody knows, on «/», stays private", sciolta == (False, "/") and visti("s-ignota") == [], str(sciolta))

# CS3
sub = atlas / "docs"
sub.mkdir()
fuori = tmp / "private-zone" / "altro"
fuori.mkdir(parents=True)
T.check("CS3 the folder is there: a subfolder stays the payload's, a folder outside the scope stays private",
        stop("s-atlas", sub, tr1) == (True, str(sub)) and stop("s-atlas", fuori, tr1) == (False, str(fuori)), "")

# CS4
a4 = avvisi(2)
T.check("CS4 one notice for each session whose folder is gone, with its name and folder; none for the private one",
        sorted(e["ref"] for e in a4) == ["folder:s-atlas", "folder:s-orbit"] and all(e["kind"] == "reminder" and not e.get("quiet") for e in a4)
        and any("s-atlas" in e["title"] and "non esiste più" in e["title"] and "atlas" in e["body"] for e in a4), json.dumps(a4, ensure_ascii=False))
stop("s-orbit", "/", tr1b)
hook("UserPromptSubmit", "s-orbit", "/", tr1b, prompt="ciao")
lira = root / "lira"
tr4 = sessione("s-lira", lira)
lira.rmdir()
hook("SessionEnd", "s-lira", "/", tr4, reason="other")
time.sleep(1.5)
T.check("CS4 not again at the next turn, and not when the session is closing", len(avvisi(3, 1.5)) == 2, str(avvisi(0)))
sub.rmdir()
atlas.rmdir()
stop("s-atlas", "/", tr1)
T.check("CS4 the folder came back and is gone again: a new notice", [e["ref"] for e in avvisi(3)].count("folder:s-atlas") == 2, str(avvisi(0)))
ora = time.localtime().tm_hour
cfg.write_text(json.dumps(dict(BASE, tasks={"quiet_hours": [ora, (ora + 2) % 24]})))
stop("s-lira", "/", tr4)
T.check("CS4 in the quiet hours it makes no sound", [e.get("quiet") for e in avvisi(4) if e["ref"] == "folder:s-lira"] == [True], str(avvisi(0)))

T.finish()
