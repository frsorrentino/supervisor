#!/usr/bin/env python3
"""Le osservazioni dal Mac di un collega, issue #6, #7 e #8 di frsorrentino/supervisor (21/12/2026).

MB1 (#6, #7) il wrapper che Claude Code mette attorno al demone fsmonitor del suo repo ombra («/bin/sh -c 'exec 3<&0; "$@" &
    watcher=$!; …' sh git … fsmonitor--daemon run») non e' un lavoro in sottofondo: la sessione ferma e' chiudibile; una
    shell degli strumenti con un comando che gira resta sottofondo
MB2 (#6) «Salva e chiudi» su una sessione col sottofondo vero: save_wait ha una scadenza, e alla scadenza la chiusura
    non riuscita arriva all'app (close_failed col perche'), invece di «sta salvando» per 24 ore
MA1 (#8) il riassunto che non riesce dice perche' nel registro: il result dell'errore di claude -p («Not logged in …»),
    non il solo «claude -p»
MA2 (#8) su macOS il giro dei riassunti non parte dal demone del relay (nato da cron, senza il Portachiavi) ma dall'hook
    Stop di una sessione, con lo stesso timbro; altrove resta al relay
MD  (#7) con una push ogni 60-70 s e uno stato che non cambia, fra due pubblicazioni passano meno di STALE_S (180 s)
ME  (#7) le date nel log di cm-restart.sh si scrivono anche col date BSD di macOS, che non conosce -Is
MG  (#8) il relay web non scrive un traceback per un browser che chiude la connessione; gli altri errori si' come prima
"""
import contextlib
import datetime
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
home = tmp / "home"
ws = home / "ws"
alfa = ws / "personali" / "alfa"
alfa.mkdir(parents=True)
(home / ".claude").mkdir(parents=True)
state = tmp / "state"
state.mkdir()
rdir = tmp / "relay"
rdir.mkdir()
cfg = tmp / "config.json"
cfg.write_text(json.dumps({
    "language": "it", "state_dir": str(state), "default_account": "personale",
    "workspace": {"root": str(ws), "root_session_name": "master", "project_dirs": ["personali"]},
    "accounts": {"personale": {"config_dir": str(home / ".claude")}},
    "relay": {"enabled": False, "dir": str(rdir), "duplicate_prompt_s": 0},
    "hooks": {"local_time": {"enabled": False}, "session_kernel": {"enabled": False}},
}))
calls, alive = tmp / "calls.log", tmp / "alive.json"
fake_cm = tmp / "supervisor"
fake_cm.write_text(f"""#!/bin/sh
printf '%s\\n' "$*" >> "{calls}"
case "$1" in
  sessions) cat "{alive}" ;;
  registry) echo '{{"sessioni": []}}' ;;
  close) echo "chiusa: $2" ;;
  talk) echo "consegnato" ;;
  interrupt) echo "fermata" ;;
esac
""")
fake_cm.chmod(0o755)
fake_claude = tmp / "claude"
fake_claude.write_text("#!/bin/sh\n"
                       "echo '{\"type\":\"result\",\"subtype\":\"success\",\"is_error\":true,\"result\":\"Not logged in · Please run /login\"}'\n"
                       "exit 1\n")
fake_claude.chmod(0o755)
for k in ("TMUX", "TMUX_PANE", "CLAUDECODE", "CM_FAKE_MACOS"):
    os.environ.pop(k, None)
os.environ.update({"HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg), "CM_RELAY_CM": str(fake_cm),
                   "CM_CLOSESAVE_CM": str(fake_cm), "CM_CLAUDE_BIN": str(fake_claude)})
IT = json.loads((T.ROOT / "supervisor/messages/it.json").read_text())


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_") + "_cmv", T.SCRIPTS / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


RL = load("cm-relay")
RL.push_async = lambda *a, **k: None
RL.git_dirty = lambda cwd: (0, [])


def row(status="idle"):
    return {"pid": 5, "name": "alfa", "tmux": "alfa", "cwd": str(alfa), "status": status, "waiting": False,
            "session_id": "S-A", "account": "personale", "attached": False, "started_at": 1789200000000}


WRAPPER = ["/bin/sh", "-c", 'exec 3<&0; "$@" & watcher=$!; (read -r _ <&3; kill 0) & stopper=$!; wait $watcher; kill $stopper',
           "sh", "/opt/homebrew/bin/git", "-c", "core.fsmonitor=", "fsmonitor--daemon", "run"]
TOOL = ["/bin/zsh", "-c", "source /Users/x/.claude/shell-snapshots/snapshot-zsh-1.sh && eval 'sleep 600'"]
PROCS = {}
RL._children = lambda pid: [(k, Path(v[0]).name) for k, v in PROCS.items()] if pid == 5 else []
RL._cmdline = lambda pid: list(PROCS.get(pid) or [])
RL.statusline_cmds = lambda cwd=None: set()


def log():
    return calls.read_text().splitlines() if calls.exists() else []


def reset():
    calls.write_text("")
    RL.close_armed_path().unlink(missing_ok=True)
    RL.close_failed_path().unlink(missing_ok=True)
    (state / "ledger.jsonl").unlink(missing_ok=True)


# ------------------------------------------------------------------ MB1
alive.write_text(json.dumps([row()]))
PROCS.clear(); PROCS.update({101: WRAPPER})
only_wrapper = RL.background_pids(row())
chk1, _ = RL.close_check("alfa", [row()])
PROCS[102] = TOOL
both = RL.background_pids(row())
T.check("MB1 the fsmonitor wrapper of Claude Code is no background job: the idle session is closable; a tool shell running a command still is one",
        only_wrapper == [] and chk1.get("closable") is True and both == [102], f"{only_wrapper} {chk1} {both}")

# ------------------------------------------------------------------ MB2
reset()
PROCS.clear(); PROCS.update({101: WRAPPER, 102: TOOL})
RL.execute({"op": "close", "arg": "alfa", "save": True, "by": "phone"})
a2 = RL.close_armed().get("alfa") or {}
RL.close_tick(time.time() + RL.close_force_s() + 5)
a2b = RL.close_armed().get("alfa")
cf = (RL.close_failed() or {}).get("alfa") or {}
T.check("MB2 «Salva e chiudi» with a real background job: save_wait has a deadline, and past it the close fails to the app with the reason (close_failed), not «saving» for 24 hours",
        a2.get("mode") == "save_wait" and a2.get("deadline") and a2b is None and IT["relay.close_why_background"] in str(cf.get("reason"))
        and not any(c.startswith("close alfa") for c in log()), f"{a2} {a2b} {cf} {log()}")
PROCS.clear()

# ------------------------------------------------------------------ MA1
RS = load("cm-riassunto")
RS.digest = lambda s: ("una sessione di prova", 1)
sess = {"sid": "S-A", "cwd": str(alfa), "account": "personale", "start": time.time() - 600, "end": time.time(), "last": time.time()}
res = RS.write_one(sess)
led = [json.loads(x) for x in (state / "ledger.jsonl").read_text().splitlines()] if (state / "ledger.jsonl").is_file() else []
err = next((r.get("error") for r in led if r.get("event") == "riassunto"), None)
T.check("MA1 a summary that fails says why in the ledger: the result of claude -p's error («Not logged in …»), not just «claude -p»",
        res[0] is None and err and "Not logged in" in err, f"{res} {err}")

# ------------------------------------------------------------------ MA2
stamp = state / "riassunti" / ".scan"


def hook_stop(mac):
    stamp.unlink(missing_ok=True)
    env = {k: v for k, v in os.environ.items() if k != "CM_FAKE_MACOS"}
    if mac:
        env["CM_FAKE_MACOS"] = "1"
    payload = {"session_id": "S-A", "cwd": str(alfa), "hook_event_name": "Stop", "last_assistant_message": "Esito: prova"}
    r = subprocess.run([sys.executable, str(T.SCRIPTS / "cm-hook.py"), "Stop"], input=json.dumps(payload), capture_output=True,
                       text=True, env=env, timeout=60)
    return stamp.is_file(), r


stamp.unlink(missing_ok=True)
os.environ["CM_FAKE_MACOS"] = "1"
RL.riassunti_tick(time.time())
relay_mac = stamp.is_file()
os.environ.pop("CM_FAKE_MACOS")
RL.riassunti_tick(time.time())
relay_linux = stamp.is_file()
hook_mac, r_mac = hook_stop(True)
hook_linux, r_linux = hook_stop(False)
T.check("MA2 on macOS the summaries' round starts from a session's Stop hook, not from the relay daemon born from cron; elsewhere the relay keeps it",
        not relay_mac and relay_linux and hook_mac and not hook_linux,
        f"relay mac {relay_mac} linux {relay_linux} hook mac {hook_mac} linux {hook_linux} {r_mac.stderr[-300:]}")

# ------------------------------------------------------------------ MD
worst = 0.0
for step in (60, 65, 70):
    pub, t = 0.0, 0.0
    while t < 3600:
        t += step
        if RL._republish_due({"published_at": pub}, now=t):
            worst, pub = max(worst, t - pub), t
T.check("MD a push every 60-70 s with a state that does not change: between two publications less than STALE_S (no false «stato fermo»)",
        0 < worst < RL.STALE_S, f"worst gap {worst} s, STATE_REPUBLISH_S {RL.STATE_REPUBLISH_S}, STALE_S {RL.STALE_S}")

# ------------------------------------------------------------------ ME
bsd = tmp / "bsd-bin"
bsd.mkdir()
(bsd / "date").write_text("#!/bin/sh\n"
                          "for a in \"$@\"; do case \"$a\" in -I*) [ \"$a\" = -Is ] && { echo \"date: invalid argument 's' for -I\" >&2; exit 1; } ;; esac; done\n"
                          "exec /bin/date \"$@\"\n")
(bsd / "date").chmod(0o755)
src = (T.SCRIPTS / "cm-restart.sh").read_text()
subs = [m for m in re.findall(r"\$\((date [^)]*)\)", src) if "%s" not in m.split()[-1]]
outs = [subprocess.run(["sh", "-c", s], capture_output=True, text=True, env=dict(os.environ, PATH=f"{bsd}:/usr/bin:/bin")).stdout.strip() for s in subs]
T.check("ME the log dates of cm-restart.sh come out with macOS's BSD date too (no -Is)",
        len(subs) >= 3 and all(re.match(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", o) for o in outs), f"{subs} {outs}")

# ------------------------------------------------------------------ MG
W = load("cm-relay-web")
srv = W.Server(0, "t", None, None)


def err_text(exc):
    buf = io.StringIO()
    with contextlib.redirect_stderr(buf):
        try:
            raise exc
        except Exception:   # noqa: BLE001
            srv.handle_error(None, ("127.0.0.1", 1))
    return buf.getvalue()


reset_t, pipe_t, other_t = err_text(ConnectionResetError(54, "Connection reset by peer")), err_text(BrokenPipeError(32, "Broken pipe")), err_text(ValueError("x"))
srv.server_close()
T.check("MG the local relay web writes no traceback when a browser drops the connection (reset, broken pipe); other errors still do",
        reset_t == "" and pipe_t == "" and "ValueError" in other_t, f"{reset_t!r} {pipe_t!r} {other_t[-120:]!r}")
T.finish()
