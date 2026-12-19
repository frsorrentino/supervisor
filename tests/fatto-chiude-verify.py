#!/usr/bin/env python3
"""Il tasto «Fatto» dell'app (op attention_done) chiude sempre quello che fa risultare in attesa una sessione adesso
(19/12/2026, supervisor-fatto-chiude-19-12: dal telefono il «Ti aspetta» di tema-plasma non si chiudeva, due volte
«needs_you tema-plasma: nothing to close» nei relay-errors del 18/12, alle 16:29 con la richiesta ancora sul disco).

FC1 needs_you di una sessione che ha cambiato session_id (/clear, ripresa): il registro ha ancora la riga vecchia, morta,
    prima di quella viva; la richiesta sta nel file della viva → «Fatto» la chiude (prima: «nothing to close»)
FC2 la sessione e' in attesa di risposta a un prompt dal polso (awaiting.json): «Fatto» la toglie, e lo stato non la
    mostra piu' awaiting; risposta positiva anche se non c'era altro da chiudere
FC3 turn_blocking chiuso con il since di una carta vecchia, mentre il turno vivo e' piu' recente: la voce non torna
    (si segna chiusa fino ad adesso, non fino al since mostrato); un turno dopo il «Fatto» la riapre
FC4 un nome che non e' una sessione resta «nothing to close», come nella fixture del contratto 1.80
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
ws = home / "ws"
for d in (".claude/sessions", "ws/personali/tema"):
    (home / d).mkdir(parents=True)
state = tmp / "state"
(state / "needs-you").mkdir(parents=True)
rdir = tmp / "relay"
rdir.mkdir()
cfg = tmp / "config.json"
cfg.write_text(json.dumps({
    "language": "en", "state_dir": str(state), "default_account": "personale",
    "workspace": {"root": str(ws), "root_session_name": "master"},
    "accounts": {"personale": {"config_dir": str(home / ".claude")}},
    "relay": {"enabled": True, "dir": str(rdir), "host": "test"},
    "terminal": {"backend": "none"},
    "registry": {"file": str(tmp / "registry.json"), "good_file": str(tmp / "good.json")},
    "hooks": {"local_time": {"enabled": False}, "session_kernel": {"enabled": False}},
}))
alive = tmp / "alive.json"
fake_cm = tmp / "supervisor"
fake_cm.write_text(f"""#!/bin/sh
case "$1" in
  sessions) cat "{alive}" ;;
  registry) echo '{{"sessioni": []}}' ;;
  quota) echo '{{}}' ;;
  *) echo '[]' ;;
esac
""")
fake_cm.chmod(0o755)
CWD = str(ws / "personali" / "tema")


def row(sid, status="idle"):
    return {"pid": 10, "name": "tema", "tmux": "tema", "cwd": CWD, "status": status, "waiting": False, "session_id": sid,
            "account": "personale", "link": "", "attached": False, "started_at": 1789200000000}


BASE = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "TMUX", "TMUX_PANE", "CM_HOOK_TMUX_NAME", "CLAUDE_CONFIG_DIR")}
BASE.update({"HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg), "CM_PROC_SCAN_PIDS": "", "CM_RELAY_CM": str(fake_cm)})


def done(kind, ref, since=None):
    cmd = {"kind": kind, "ref": ref, "by": "test", "device": "phone"}
    if since is not None:
        cmd["since"] = since
    code = ("import importlib.util,json,sys\n"
            f"spec=importlib.util.spec_from_file_location('rl',{str(T.SCRIPTS / 'cm-relay.py')!r})\n"
            "m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
            f"print(json.dumps(m.attention_done(json.loads({json.dumps(json.dumps(cmd))}), {ref!r})))\n")
    a = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=BASE, timeout=120)
    try:
        return json.loads(a.stdout.strip().splitlines()[-1]), a
    except (ValueError, IndexError):
        return None, a


def push():
    p = subprocess.run([sys.executable, str(T.SCRIPTS / "cm-relay.py"), "push", "--dry-run"], capture_output=True, text=True, env=BASE, timeout=120)
    try:
        st = json.loads(p.stdout)
    except ValueError:
        return {}, p
    return next((s for s in st.get("sessions") or [] if s.get("name") == "tema"), {}), p


def ledger(*rows):
    with (state / "ledger.jsonl").open("a") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def stop(sid, at, text):
    return {"ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(at)), "event": "stop", "session_id": sid, "cwd": CWD,
            "account": "personale", "pid": 10, "last": text, "tail": text, "esito": text.splitlines()[0]}


# FC1: la riga morta del session_id vecchio viene prima della viva
alive.write_text(json.dumps([row("S-OLD", "dead"), row("S-NEW")]))
ny = state / "needs-you" / "S-NEW.json"
ny.write_text(json.dumps({"reason": "attacca lo Yoga all'alimentatore", "at": int(time.time()) - 60, "name": "tema"}))
m, p = push()
seen = (m.get("needs_you") or {}).get("reason")
r, a = done("needs_you", "tema")
T.check("FC1 needs_you of a session whose session_id changed (a dead row first): «Fatto» closes it",
        seen and r and r[0] is True and not ny.exists(), f"seen {seen!r} result {r} {a.stderr[-300:]}")

# FC2: in attesa di risposta a un prompt dal polso, niente altro da chiudere
alive.write_text(json.dumps([row("S-NEW")]))
(rdir / "awaiting.json").write_text(json.dumps({"tema": int(time.time()) - 30}))
m0, _ = push()
r, a = done("needs_you", "tema")
m1, p = push()
aw = json.loads((rdir / "awaiting.json").read_text() or "{}")
T.check("FC2 awaiting a reply to a wrist prompt: «Fatto» answers ok, takes the session out of awaiting.json, the state no longer says awaiting",
        m0.get("state") == "awaiting" and r and r[0] is True and "tema" not in aw and m1.get("state") != "awaiting",
        f"before {m0.get('state')} result {r} awaiting {aw} after {m1.get('state')} {a.stderr[-300:]}{p.stderr[-200:]}")

# FC3: la carta mostrata e' di un turno vecchio, il turno vivo e' piu' recente (senza il «Fatto» di FC2, che copre gia' adesso)
(rdir / "attention-dismissed.json").unlink(missing_ok=True)
now = int(time.time())
ledger(stop("S-NEW", now - 600, "Esito: prima carta\nProssimi: ! Collega l'alimentatore"),
       stop("S-NEW", now - 20, "Esito: seconda carta\nProssimi: ! Collega l'alimentatore adesso"))
m0, _ = push()
r, a = done("turn_blocking", "tema", since=now - 600)
m1, p = push()
ledger(stop("S-NEW", int(time.time()) + 2, "Esito: terza carta\nProssimi: ! Un'altra cosa per te"))
m2, _ = push()
T.check("FC3 turn_blocking closed with the since of an older card: the live turn's card does not come back; a later turn opens a new one",
        m0.get("turn_blocking") and r and r[0] is True and not m1.get("turn_blocking") and (m2.get("turn_blocking") or {}).get("text") == "Un'altra cosa per te",
        f"before {m0.get('turn_blocking')} result {r} after {m1.get('turn_blocking')} later {m2.get('turn_blocking')} {a.stderr[-300:]}{p.stderr[-200:]}")

# FC4: un nome che non e' una sessione
r, a = done("needs_you", "nobody")
T.check("FC4 a name that is no session stays «needs_you nobody: nothing to close» (contract 1.80 fixture)",
        r and r[0] is False and r[1] == "needs_you nobody: nothing to close", f"{r} {a.stderr[-300:]}")
T.finish()
