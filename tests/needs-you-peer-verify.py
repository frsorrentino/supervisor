#!/usr/bin/env python3
"""Un messaggio di un'altra sessione non toglie il needs-you della sessione che lo riceve; lo toglie solo un prompt della
persona (08/12/2026, supervisor-needs-you-peer-08-12).

Il 08/12 alle 00:56:10 approva-root apre il needs-you dell'installazione; alle 00:57:07 le arriva un messaggio di
supervisor come prompt, e l'hook UserPromptSubmit cancella il file: la carta per la persona sparisce e il compito risulta
fermo. Il criterio d'origine e' quello di record_person_prompt: non e' la persona un testo che comincia come un messaggio
di un'altra sessione, una notifica o un comando, il primo prompt di `launch --prompt`, un prompt uguale a un record
recente della casella scritto da altri (talk); il telefono (record «relay») e' la persona.

NP1  un <cross-session-message> non toglie il needs-you
NP2  una <task-notification> non lo toglie
NP3  un prompt uguale a un record recente di `talk` (origine session) non lo toglie
NP4  il primo prompt di `launch --prompt` (impronta nell'ambiente) non lo toglie
NP5  un prompt uguale a un record del relay (il telefono) lo toglie
NP6  un prompt scritto dalla persona al terminale lo toglie; quello di un blocco resta (16/11)
"""
import hashlib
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
(home / ".claude").mkdir(parents=True)
state, rdir, ws = tmp / "state", tmp / "relay", tmp / "ws"
for d in (state, rdir):
    d.mkdir()
proj = ws / "personale" / "alfa"
proj.mkdir(parents=True)
cfg = tmp / "config.json"
cfg.write_text(json.dumps({
    "language": "it", "state_dir": str(state), "default_account": "personale", "workspace": {"root": str(ws)},
    "accounts": {"personale": {"config_dir": str(home / ".claude")}},
    "relay": {"enabled": False, "dir": str(rdir)}}))
ENV = dict(os.environ, CC_SUPERVISOR_CONFIG=str(cfg), HOME=str(home), CM_HOME=str(home), CM_PROC_SCAN_PIDS="")
for k in ("CM_FIRST_PROMPT_BY", "CM_FIRST_PROMPT_SHA"):
    ENV.pop(k, None)
NY = state / "needs-you"
NY.mkdir(parents=True, exist_ok=True)
BOX = state / "inbox" / "alfa"
BOX.mkdir(parents=True, exist_ok=True)
SID = "cccc3333-0000-4000-8000-0000000000c3"
NOW = time.time()


def open_ny(source=None):
    rec = {"reason": "installa il servizio con sudo", "at": int(time.time()), "name": "alfa", "expires_at": int(time.time()) + 86400}
    if source:
        rec["source"] = source
    (NY / f"{SID}.json").write_text(json.dumps(rec))


def prompt(text, **env):
    r = subprocess.run([sys.executable, str(T.SCRIPTS / "cm-hook.py"), "UserPromptSubmit"],
                       input=json.dumps({"session_id": SID, "cwd": str(proj), "prompt": text, "transcript_path": ""}),
                       capture_output=True, text=True, env=dict(ENV, CM_HOOK_TMUX_NAME="alfa", **env), cwd=str(proj), timeout=60)
    return r


def record(rid, text, origin):
    (BOX / f"{rid}.json").write_text(json.dumps({"id": rid, "to": "alfa", "to_cwd": "", "from": "beta", "text": text, "created": time.time(),
                                                 "expires": time.time() + 86400, "status": "delivered", "delivered_at": time.time(),
                                                 "via": "tmux", "origin": origin}))


def kept():
    return (NY / f"{SID}.json").exists()


# NP1
open_ny()
r1 = prompt('<cross-session-message from="uds:/run/user/1000/cc-socks/1.sock" from-name="beta">\nHo pubblicato la 0.8.244.\n</cross-session-message>')
T.check("NP1 a <cross-session-message> from another session does not remove the needs-you", r1.returncode == 0 and kept(), f"{r1.returncode} {r1.stderr[-300:]}")

# NP2
open_ny()
r2 = prompt("<task-notification>\n<task-id>abc</task-id>\n<status>completed</status>\n</task-notification>")
T.check("NP2 a <task-notification> does not remove it", r2.returncode == 0 and kept(), r2.stderr[-300:])

# NP3
open_ny()
TALK = "Dalla master: il compito e' in pausa finche' la persona non installa il servizio."
record("aa0001", TALK, "session")
r3 = prompt(TALK)
T.check("NP3 a prompt equal to a recent `talk` record (origin session) does not remove it", r3.returncode == 0 and kept(), r3.stderr[-300:])

# NP4
open_ny()
LAUNCH = "Compito alfa-prova: leggi il piano e comincia."
r4 = prompt(LAUNCH, CM_FIRST_PROMPT_BY="master", CM_FIRST_PROMPT_SHA=hashlib.sha256(LAUNCH.encode()).hexdigest()[:16])
T.check("NP4 the first prompt of `launch --prompt` (written by whoever launched) does not remove it", r4.returncode == 0 and kept(), r4.stderr[-300:])

# NP5
open_ny()
PHONE = "fatto, installato dal telefono"
record("aa0002", PHONE, "relay")
r5 = prompt(PHONE)
T.check("NP5 a prompt equal to a relay record (the person, from the phone) removes it", r5.returncode == 0 and not kept(), r5.stderr[-300:])

# NP6
open_ny()
r6 = prompt("ho installato, vai avanti")
gone6 = not kept()
open_ny("block")
r6b = prompt("riprova")
T.check("NP6 a prompt the person types at the terminal removes it; a block's needs-you stays (16/11)",
        r6.returncode == 0 and gone6 and r6b.returncode == 0 and kept(), f"{gone6} {r6b.stderr[-300:]}")

T.rm(str(tmp))
T.finish()
