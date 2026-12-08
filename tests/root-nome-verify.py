#!/usr/bin/env python3
"""La scheda di una richiesta di root porta il nome della sessione dell'elenco, non quello di una sessione chiusa con la
stessa conversazione (08/12/2026, supervisor-root-nome-08-12).

Alle 20:18 la richiesta `supervisor root` della master («master» in tmux e in `sessions --json`) e' arrivata nello stato
con root[].sessione «master-2»: il relay aggiunge alle righe vive le sessioni chiuse del registro (status dead), fra cui
il doppione «master-2» delle 16:36 con lo stesso session_id, e la mappa session_id → nome prendeva l'ultima riga.

RN1  una riga viva e una chiusa con lo stesso session_id: la scheda dice il nome della viva («master»)
RN2  due righe vive con lo stesso session_id (un doppione aperto): quella col nome tmux della richiesta
RN3  la sessione rinominata in tmux dopo la richiesta: la riga viva con quel session_id, col suo nome di adesso
RN4  nessuna riga viva: il nome scritto nella richiesta, mai quello di una riga chiusa
"""
import importlib.util
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
home, state, rdir = tmp / "home", tmp / "state", tmp / "relay"
for d in (home / ".claude", state, rdir):
    d.mkdir(parents=True)
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(state), "default_account": "personale", "workspace": {"root": str(tmp)},
                           "accounts": {"personale": {"config_dir": str(home / ".claude")}},
                           "relay": {"enabled": False, "dir": str(rdir)}, "root": {"socket": str(tmp / "assente.sock")}}))
fake_cm = tmp / "supervisor"
fake_cm.write_text("#!/bin/sh\necho '[]'\n")
fake_cm.chmod(0o755)
for k in ("TMUX", "TMUX_PANE", "CLAUDECODE"):
    os.environ.pop(k, None)
os.environ.update({"HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg), "CM_RELAY_CM": str(fake_cm),
                   "CM_PROC_SCAN_PIDS": "", "CM_RELAY_NO_PUSH": "1"})
spec = importlib.util.spec_from_file_location("cm_relay_rn", T.SCRIPTS / "cm-relay.py")
RL = importlib.util.module_from_spec(spec)
spec.loader.exec_module(RL)

NOW = int(time.time())
SID = "f9e350db-3d5b-4a98-8c7d-0f0f300bb525"
REQ = {"id": "8531e2f90c598bd8c558a95158fd3492", "sessione": "master", "session_id": SID, "motivo": "font della console",
       "comando": ["/usr/bin/apt", "install", "-y", "fonts-noto"], "comando_testo": "/usr/bin/apt install -y fonts-noto",
       "sfida": "x", "creata": NOW, "scade": NOW + 600, "consueto": True, "fuori_elenco": None, "avviso": None, "stato": "in_attesa"}
rt = RL.root_mod()
rt.ensure_followers = lambda *a, **k: None


def card(rows, req=REQ):
    rt.pending = lambda sd, now: [dict(req)]
    return [x["sessione"] for x in RL.root_requests_list(rows, NOW)]


def live(name, tmux=None, sid=SID, **kw):
    return dict({"name": name, "tmux": tmux or name, "status": "idle", "session_id": sid, "attached": True}, **kw)


def dead(name, sid=SID):
    return {"name": name, "tmux": name, "status": "dead", "session_id": sid, "attached": False}


r1 = card([live("master"), dead("master-2")])
T.check("RN1 a live row and a closed one with the same session_id: the card says the live one's name («master»), not the closed duplicate's", r1 == ["master"], str(r1))
r2 = card([live("master"), live("master-2", attached=False)])
T.check("RN2 two live rows with the same session_id (an open duplicate): the one with the request's tmux name", r2 == ["master"], str(r2))
r3 = card([live("regia"), dead("master-2")])
T.check("RN3 the session renamed in tmux after the request: the live row with that session_id, by its name of now", r3 == ["regia"], str(r3))
r4 = card([dead("master-2"), live("beta", sid="other")])
T.check("RN4 no live row with it: the name written in the request, never a closed row's", r4 == ["master"], str(r4))

T.rm(str(tmp))
T.finish()
