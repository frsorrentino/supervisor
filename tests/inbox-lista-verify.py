#!/usr/bin/env python3
"""L'elenco della casella mostra quello che la persona ha scritto (supervisor-observe-13-12, note eef04972 e 7363c34e).

Il 12/12 la master cercava l'id del messaggio con l'ok del maintainer per `task ok --inbox`: `supervisor inbox master --all |
grep 'togliere le sessioni locali'` non trovava niente, perche' ogni messaggio dal telefono si apre con il prefisso del
relay («Dall'utente via telefono. Rispondi nella tua finestra…») e la riga dell'elenco ne mostrava solo i primi 100
caratteri: tutte le righe uguali, il testo della persona tagliato via. L'11/12 un'altra sessione ha provato `inbox
--all --json`: l'opzione non esisteva, l'elenco usciva in testo e il json.load dello script cadeva.

IL1 la riga di un messaggio dal telefono mostra il testo della persona, senza il prefisso del relay: grep trova l'id
IL2 --json: una lista con il testo intero, quello della persona (said) e da dove arriva (device)
IL3 un'opzione sconosciuta esce 2 con l'uso su stderr, niente su stdout
IL4 la riga di un messaggio fra sessioni resta com'era
"""
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
home = tmp / "home"
(home / ".claude").mkdir(parents=True)
state = tmp / "state"
state.mkdir()
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(state), "default_account": "personale",
                           "accounts": {"personale": {"config_dir": str(home / ".claude")}},
                           "hooks": {"local_time": {"enabled": False}, "session_kernel": {"enabled": False}}}))
ENV = {"PATH": os.environ["PATH"], "HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg),
       "CLAUDE_CONFIG_DIR": str(home / ".claude"), "CM_PROC_SCAN_PIDS": ""}
NOW = 1789300000
PREFIX = json.loads((T.SCRIPTS.parent / "messages" / "it.json").read_text())["relay.prompt_prefix_phone"]
SAID = "propongo di togliere le sessioni locali dal riassunto e da Telegram: ok"


def put_raw(to, rid, text, origin, sender):
    d = state / "inbox" / to
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{rid}.json").write_text(json.dumps({"id": rid, "to": to, "to_cwd": "", "from": sender, "text": text, "created": NOW,
                                               "expires": NOW + 10 ** 9, "status": "delivered", "delivered_at": NOW + 5,
                                               "via": "socket", "origin": origin}))


def inbox(*args):
    return subprocess.run([sys.executable, str(T.SCRIPTS / "cm-inbox.py"), *args], capture_output=True, text=True, env=ENV, timeout=30)


put_raw("master", "d2c790", PREFIX + " " + SAID, "relay", "supervisor")
put_raw("master", "a1b2c3", "Compito pronto: guarda la release 0.8.257", "session", "supervisor")

r = inbox("master", "--all")
line = next((x for x in r.stdout.splitlines() if x.startswith("d2c790")), "")
T.check("IL1 a phone message's line shows what the person wrote, not the relay's prefix: grep finds its id",
        "togliere le sessioni locali" in line and "Rispondi nella tua finestra" not in line, r.stdout + r.stderr[-300:])

r = inbox("master", "--all", "--json")
try:
    rows = json.loads(r.stdout)
except ValueError:
    rows = None
row = next((x for x in rows or [] if x.get("id") == "d2c790"), {})
T.check("IL2 --json: a list with the whole text, the person's words (said) and where they came from (device)",
        isinstance(rows, list) and len(rows) == 2 and row.get("text") == PREFIX + " " + SAID and row.get("said") == SAID
        and row.get("device") == "phone" and row.get("status") == "delivered", r.stdout[-400:] + r.stderr[-300:])

r = inbox("master", "--all", "--jsn")
T.check("IL3 an unknown option exits 2 with the usage on stderr, nothing on stdout",
        r.returncode == 2 and not r.stdout.strip() and "--jsn" in r.stderr, f"rc={r.returncode} out={r.stdout[:200]} err={r.stderr[-300:]}")

r = inbox("master", "--all")
line = next((x for x in r.stdout.splitlines() if x.startswith("a1b2c3")), "")
T.check("IL4 a message between sessions keeps its line: sender, recipient and text",
        "supervisor → master: Compito pronto: guarda la release 0.8.257" in line, r.stdout)

T.finish()
