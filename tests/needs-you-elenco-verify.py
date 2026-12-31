#!/usr/bin/env python3
"""`supervisor needs-you list` elenca, non apre una richiesta (31/12/2026, supervisor-needs-you-elenco-28-12).

Il 14/12 e il 28/12 una sessione ha scritto `needs-you list` per vedere le richieste aperte, e alla persona e' arrivata una
richiesta col testo «list».

NE1 list, ls, show, status, anche maiuscole: le richieste aperte dalla piu' vecchia, senza le scadute, exit 0; non ne apre nessuna
NE2 senza richieste lo dice
NE3 una di quelle parole con altro intorno, o un testo corto, e' ancora un testo per la persona
"""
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
d = tmp / "state" / "needs-you"
d.mkdir(parents=True)
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(tmp / "state"), "workspace": {"root": str(home)}, "accounts": {"p": {"config_dir": str(home / ".claude")}},
                           "default_account": "p", "relay": {"enabled": False, "dir": str(tmp / "relay")}}))
tm = T.PrivateTmux().__enter__()
ENV = {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE")}
ENV.update(tm.env, HOME=str(home), CM_HOME=str(home), CC_SUPERVISOR_CONFIG=str(cfg))
now = int(time.time())


def ny(*a):
    r = subprocess.run([str(T.SCRIPTS / "supervisor"), "needs-you", *a], capture_output=True, text=True, env=ENV, timeout=60)
    return r.returncode, r.stdout, r.stderr


rc, out, err = ny("list")
T.check("NE2 no request open: it says so, exit 0", rc == 0 and "nessuna richiesta aperta" in out and not list(d.iterdir()), f"{rc} {out} {err}")
for sid, name, reason, at, exp in (("b", "beta", "Il codice dal telefono", now - 60, now + 600), ("a", "alfa", "L'accesso al server", now - 600, now + 600), ("c", "gamma", "Vecchia", now - 9000, now - 10)):
    (d / f"{sid}.json").write_text(json.dumps({"name": name, "reason": reason, "at": at, "expires_at": exp}))
before = {p.name: p.read_text() for p in d.iterdir()}
got = {w: ny(w) for w in ("list", "ls", "show", "status", "LIST")}
T.check("NE1 list, ls, show, status: the open requests, oldest first, not the expired one", all(r[0] == 0 and [x.split("  ")[1] for x in r[1].splitlines()] ==
        ["alfa: L'accesso al server", "beta: Il codice dal telefono"] for r in got.values()), str(got))
T.check("NE1 and none is opened or changed", {p.name: p.read_text() for p in d.iterdir()} == before)
texts = [ny("list", "of", "the", "keys"), ny("status della VPN"), ny("codice")]
T.check("NE3 with other words, or another short text, it is a text for the person: outside a session it says there is none, as before",
        all(r[0] == 3 and not r[1] for r in texts), str(texts))
tm.__exit__(None, None, None)
T.finish()
