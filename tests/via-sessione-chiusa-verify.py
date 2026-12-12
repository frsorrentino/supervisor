#!/usr/bin/env python3
"""Il via a una sessione chiusa o mai aperta (12/12/2026, supervisor-via-sessione-chiusa-12-12).

Il 12/12 alle 09:40 il maintainer ha approvato dal telefono un compito la cui sessione quel giorno non era mai stata aperta.
wake_after_approve ha lanciato `talk <sessione> … --no-wait` staccato, con uscita ed esiti buttati, e alla master e'
arrivato «ha ricevuto il via». Ma `talk` mette nella casella solo i messaggi per una sessione che il registro conosce: un
nome assente esce 3 («non trovata», contro i refusi) e il via e' sparito. Il compito e' rimasto fermo due ore.

VS1 la causa: `talk` verso un nome che il registro non conosce esce 3 e non salva niente nella casella
VS2 «Approva» dall'app per un compito la cui sessione non e' mai stata aperta: il via resta nella casella della sessione,
    con la cartella del compito (la sessione lo riceve quando parte)
VS3 la riga alla master dice il vero: sessione chiusa, il via nella casella, da aprire; mai «ha ricevuto il via»
VS4 l'esito di talk letto: consegnato, salvato nella casella, non partito
VS5 gli avvisi dei compiti da riga di comando (task ok, done…) a una sessione mai aperta restano nella casella
"""
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
home = tmp / "home"
state = home / ".claude"
proj = tmp / "ws" / "clienti" / "negozio"
for d in (state, proj, tmp / "relay", tmp / "tmux"):
    d.mkdir(parents=True, exist_ok=True)
reg = state / "sessions.json"
good = state / "sessions-good.json"
for p in (reg, good):   # la master e' nota (chiusa), la sessione del compito no
    p.write_text(json.dumps({"salvato": "2026-12-12T09:00:00+0100",
                             "sessioni": [{"nome": "master", "cartella": str(tmp / "ws"), "account": "personal"}]}))
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(state), "default_account": "personal",
                           "accounts": {"personal": {"config_dir": str(home / ".claude")}},
                           "workspace": {"root": str(tmp / "ws"), "root_session_name": "master"},
                           "registry": {"file": str(reg), "good_file": str(good)},
                           "relay": {"dir": str(tmp / "relay")}}))
os.environ.update({"HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg), "TMUX_TMPDIR": str(tmp / "tmux"),
                   "CM_TASKS_DB": str(tmp / "t.db")})
for k in ("TMUX", "TMUX_PANE", "CLAUDECODE", "CM_RELAY_CM", "CM_TASK_TALK_BIN"):
    os.environ.pop(k, None)
CM = str(T.SCRIPTS / "supervisor")


def box(name):
    d = state / "inbox" / name
    return [json.loads(p.read_text()) for p in sorted(d.glob("*.json"))] if d.is_dir() else []


def load(n):
    sp = importlib.util.spec_from_file_location(n.replace("-", "_") + "_v", T.SCRIPTS / f"{n}.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


# VS1
r = subprocess.run([CM, "talk", "pix-mai-aperta", "un messaggio", "--no-wait"], capture_output=True, text=True, timeout=60)
T.check("VS1 the cause: talk to a name the registry does not know exits 3 and saves nothing in the inbox (a typo stays an error)",
        r.returncode == 3 and box("pix-mai-aperta") == [], f"rc={r.returncode} {r.stderr[:200]}")

# VS2, VS3
RL = load("cm-relay")
RL.CM_BIN = CM
RL.clear_needs_you = lambda s: None
TID = "negozio-sqli-10-12"
info = {"session": "pix-negozio", "plan": "Correggere le query", "approvals": [{"what": "Correggere in produzione le query", "by_": "Pixel"}],
        "contract": {"task": {"id": TID, "title": "Query sicure", "where": {"project": str(proj), "session": "pix-negozio", "host": "local"}}}}
RL._json_cmd = lambda *a, **k: info if a[:2] == ("task", "show") else None
RL.wake_after_approve(TID, "ok")
T.wait_until(lambda: box("pix-negozio") and box("master"), 30)
got = box("pix-negozio")
T.check("VS2 «Approva» for a task whose session was never opened: the go stays in that session's inbox, with the task's folder",
        len(got) == 1 and TID in got[0].get("text", "") and os.path.realpath(got[0].get("to_cwd") or got[0].get("cwd") or "") == os.path.realpath(proj),
        json.dumps(got, ensure_ascii=False)[:400])
m = box("master")
mtext = m[-1].get("text", "") if m else ""
IT = json.loads((T.ROOT / "supervisor/messages/it.json").read_text())
T.check("VS3 the master's line tells the truth: the session is closed, the go is in its inbox, to be opened; never «ha ricevuto il via»",
        m and "ha ricevuto il via" not in mtext and "casella" in mtext and "pix-negozio" in mtext and TID in mtext, mtext[:300])

# VS4
saved = IT["talk.saved"].format(name="x", id="ab12")
T.check("VS4 the outcome of talk is read: delivered, saved in the inbox, not sent",
        RL.wake_outcome(0, "consegnato") == "delivered" and RL.wake_outcome(0, saved) == "inbox"
        and RL.wake_outcome(3, "non trovata") == "failed", "")

# VS5
TK = load("cm-tasks")
TK._cm_bin = lambda: CM
row = {"session": "pix-altra", "contract": json.dumps({"task": {"id": "t5", "where": {"project": str(proj), "session": "pix-altra"}}})}
TK.root_session = lambda: "master"
TK._tell(row, "avviso del compito t5")
T.wait_until(lambda: box("pix-altra"), 30)
g5 = box("pix-altra")
T.check("VS5 a task notice from the command line to a session never opened stays in its inbox",
        len(g5) == 1 and "t5" in g5[0].get("text", ""), json.dumps(g5, ensure_ascii=False)[:300])
T.finish()
