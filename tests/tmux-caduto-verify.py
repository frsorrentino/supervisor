#!/usr/bin/env python3
"""Il tmux delle sessioni spento da una prova, e le sessioni che tornano (27/12/2026, supervisor-tmux-caduto-27-12). Solo server
tmux di prova (-L): nessun comando di questo file lascia a tmux la scelta del server.

TG1 l'incidente: uno script Python cambia TMUX_TMPDIR e lancia «tmux kill-server» con TMUX ancora impostata. Senza la guardia il
    server cade; con la guardia davanti nel PATH il comando e' rifiutato e il server resta
TG2 le altre forme: forma breve, -L e -S su quel server, kill-server dopo un «;» di tmux, da uno script bash
TG3 passa tutto il resto: un altro server di prova, il testo «kill-server» come argomento, fuori da una sessione Claude, due
    guardie nel PATH (due versioni del plugin)
TG4 il SessionStart scrive la guardia in CLAUDE_ENV_FILE, una volta sola, e un comando che lo legge trova quella
TG5 la guardia sul testo: tmux col percorso intero e pkill/killall di tmux; un server di prova e un testo che ne parla passano
TC1 il server cade con tre sessioni: `check` le riapre con la loro conversazione e il loro sforzo, la master per ultima, chi era a
    meta' turno col prompt di ripresa, e lo dice con un evento `reminder` e alla master
TC2 una sessione chiusa apposta prima della caduta resta chiusa
TC3 una seconda caduta entro un'ora: non si riapre, si dice, e `restore` le propone anche dopo che una e' tornata
TC4 un riavvio del PC (boot diverso, o avvio dopo l'ultima volta che il server e' stato visto) non e' una caduta
TC5 una sessione che si chiude da sola, col server vivo, non e' una caduta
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

tmp = Path(T.tmpdir())
GUARD = T.SCRIPTS.parent / "tmux-guard"
BASE = {k: v for k, v in os.environ.items() if k in ("PATH", "LANG", "LC_ALL", "TERM", "USER", "LOGNAME")}
BASE["PATH"] = ":".join(d for d in BASE["PATH"].split(":") if not d.rstrip("/").endswith("tmux-guard"))
BASE["HOME"] = str(tmp / "home")
(tmp / "altro").mkdir()

# ------------------------------------------------------------------ TG: la guardia
prova = tmp / "prova.py"
prova.write_text(f"import os, subprocess, sys\nos.environ['TMUX_TMPDIR'] = {str(tmp / 'altro')!r}\n"
                 "r = subprocess.run(['tmux', 'kill-server'], capture_output=True, text=True)\nprint(r.stderr, end='')\nsys.exit(r.returncode)\n")
with T.PrivateTmux(f"cm-guard-a-{os.getpid()}") as a, T.PrivateTmux(f"cm-guard-b-{os.getpid()}") as b:
    def up(s):
        return s("has-session", "-t", "=x").returncode == 0

    def start(s):
        if not up(s):
            s("new-session", "-d", "-s", "x", "sleep 600")
        return s("display-message", "-p", "#{socket_path}").stdout.strip(), s("display-message", "-p", "#{pid}").stdout.strip()

    def run(argv, sock, pid, guard=True, claude=True, **extra):
        e = dict(BASE, TMUX=f"{sock},{pid},0", CC_SUPERVISOR_OWN_TMUX=sock, CC_SUPERVISOR_DEFAULT_TMUX=str(tmp / "nessuno"))
        if guard:
            e["PATH"] = f"{GUARD}:{e['PATH']}"
        if claude:
            e["CLAUDECODE"] = "1"
        e.update(extra)
        return subprocess.run(argv, capture_output=True, text=True, env=e, timeout=30)

    sock, pid = start(a)
    assert a.socket in sock, sock   # mai il server vero
    r = run([sys.executable, str(prova)], sock, pid, guard=False)
    T.check("TG1 the accident: TMUX_TMPDIR changed, TMUX still set, «tmux kill-server» from Python closes the server of the sessions", not T.wait_until(lambda: up(a), 1), r.stdout)
    sock, pid = start(a)
    r = run([sys.executable, str(prova)], sock, pid)
    T.check("TG1 with the guard first on PATH the same script is refused, says why and how to test, and the server stays",
            r.returncode == 1 and up(a) and "kill-server refused" in r.stdout and "env -u TMUX" in r.stdout, r.stdout + r.stderr)

    sh = tmp / "prova.sh"
    sh.write_text("#!/bin/bash\nexport TMUX_TMPDIR=/nonexistent\ntmux kill-server\n")
    forms = {"short": ["tmux", "kill-ser"], "-L": ["tmux", "-L", a.socket, "kill-server"], "-Lname": ["tmux", f"-L{a.socket}", "kill-server"],
             "-S": ["tmux", "-S", sock, "kill-server"], "after ;": ["tmux", "list-sessions", ";", "kill-server"],
             "after x;": ["tmux", "display-message", "-p", "ciao;", "kill-server"], "bash": ["bash", str(sh)]}
    bad = {k: (r.returncode, r.stderr[:80]) for k, v in forms.items() for r in [run(v, sock, pid)] if r.returncode != 1 or "refused" not in r.stderr or not up(a)}
    T.check("TG2 every other form that would hit that server is refused: short name, -L, -S, after a tmux «;», from a bash script", not bad and up(a), str(bad))
    r = run(["tmux", "-S", sock, "kill-server"], "/nonexistent/s", "1", CC_SUPERVISOR_DEFAULT_TMUX=sock, CC_SUPERVISOR_OWN_TMUX="")
    T.check("TG2 the person's default server is kept also from a session that is not in it", r.returncode == 1 and up(a), r.stderr)

    start(b)
    r1 = run(["tmux", "-L", b.socket, "kill-server"], sock, pid)
    T.check("TG3 another test server is killed as always", r1.returncode == 0 and not T.wait_until(lambda: up(b), 1) and up(a), r1.stderr)
    r2 = run(["tmux", "set-buffer", "kill-server"], sock, pid)
    r3 = run(["tmux", "show-buffer"], sock, pid)
    T.check("TG3 the words as an argument pass, and so does every other command", r2.returncode == 0 and r3.stdout == "kill-server" and up(a), str((r2, r3)))
    two = tmp / "v2" / "tmux-guard"
    two.mkdir(parents=True)
    (two / "tmux").write_bytes((GUARD / "tmux").read_bytes())
    (two / "tmux").chmod(0o755)
    r4 = run(["tmux", "display-message", "-p", "ok"], sock, pid, PATH=f"{two}:{GUARD}:{BASE['PATH']}")
    r5 = run(["tmux", "kill-server"], sock, pid, PATH=f"{two}:{GUARD}:{BASE['PATH']}")
    T.check("TG3 the guards of two versions of the plugin on PATH do not call each other", r4.stdout == "ok\n" and r5.returncode == 1 and up(a), str((r4, r5)))
    lnk = tmp / "lnk"
    lnk.mkdir()
    (lnk / "tmux").symlink_to(GUARD / "tmux")
    try:
        r7 = subprocess.run(["timeout", "5", "tmux", "display-message", "-p", "ok"], capture_output=True, text=True, timeout=20,
                            env=dict(BASE, TMUX=f"{sock},{pid},0", CLAUDECODE="1", PATH=f"{lnk}:{GUARD}:{BASE['PATH']}"))
        T.check("TG3 a link to the guard elsewhere on PATH (ln -s of what «command -v tmux» says) does not call itself for ever", r7.stdout == "ok\n", f"{r7.returncode} {r7.stderr[:200]}")
    finally:
        (lnk / "tmux").unlink()
    r6 = run(["tmux", "kill-server"], sock, pid, claude=False)
    T.check("TG3 outside a Claude session (the person's own shell) nothing is refused", r6.returncode == 0 and not T.wait_until(lambda: up(a), 1), r6.stderr)

    # TG4
    sock, pid = start(a)
    envf = tmp / "env.sh"
    cfg0 = tmp / "c0.json"
    cfg0.write_text(json.dumps({"language": "it", "state_dir": str(tmp / "s0"), "workspace": {"root": str(tmp)}, "accounts": {"p": {"config_dir": str(tmp / "home/.claude")}}}))
    he = dict(BASE, CC_SUPERVISOR_CONFIG=str(cfg0), CM_HOME=str(tmp / "home"), CLAUDE_ENV_FILE=str(envf), TMUX=f"{sock},{pid},0", CM_TMUX_ARGS=f"-L {a.socket}")
    for src in ("startup", "compact"):
        subprocess.run([sys.executable, str(T.SCRIPTS / "cm-hook.py"), "SessionStart"], input=json.dumps({"session_id": "s", "cwd": str(tmp), "source": src}),
                       capture_output=True, text=True, env=he, timeout=60)
    body = envf.read_text() if envf.exists() else ""
    r = run(["bash", "-c", f". {envf}; command -v tmux; {sys.executable} {prova}"], sock, pid, guard=False, CC_SUPERVISOR_OWN_TMUX="")
    T.check("TG4 SessionStart writes the guard and the session's own socket in CLAUDE_ENV_FILE, once; a command that reads it has the guard, and its Python script too",
            body.count("export PATH=") == 1 and f"CC_SUPERVISOR_OWN_TMUX={sock}" in body and r.stdout.startswith(str(GUARD / "tmux")) and "refused" in r.stdout and up(a), body + r.stdout + r.stderr)

lg = importlib.util.module_from_spec(importlib.util.spec_from_file_location("lg", T.SCRIPTS / "cm-lane-guard.py"))
lg.__spec__.loader.exec_module(lg)
why = lambda c: lg.decide({"tool_input": {"command": c}, "cwd": str(tmp)})  # noqa: E731
no = ["/usr/bin/tmux kill-server", "cd /x && /usr/bin/tmux kill-serv", "pkill tmux", "pkill -9 -f tmux 2>/dev/null; true", "sudo killall tmux", "sleep 1; /bin/pkill tmux"]
yes = ["/usr/bin/tmux -L prova kill-server", "tmux -L prova kill-server", "pkill -f 'tmux -L prova'", "echo 'pkill tmux'", "git commit -m 'fix: pkill tmux and /usr/bin/tmux kill-server'",
       "pgrep tmux", "/usr/bin/tmux list-sessions", "cat docs/tmux kill-server.md", "supervisor talk x \"/usr/bin/tmux kill-server\" --no-wait"]
wrong = [c for c in no if why(c) != lg.KILL_REASON] + [c for c in yes if why(c) is not None]
T.check("TG5 the guard on the text: tmux with its whole path and pkill/killall of tmux are refused; a test server and a text that talks of it pass", not wrong, str(wrong))

# ------------------------------------------------------------------ TC: la caduta
home = tmp / "home"
NAMES = ("alfa", "beta", "master")
for d in (".claude/sessions", ".claude/projects") + tuple(f"ws/{n}" for n in NAMES + ("chiusa",)):
    (home / d).mkdir(parents=True, exist_ok=True)
state, relay = tmp / "state", tmp / "relay"
state.mkdir(), relay.mkdir()
FAKE = T.ROOT / "tests" / "lib" / "fake-claude.sh"
cfg = tmp / "config.json"
cfg.write_text(json.dumps({
    "language": "it", "state_dir": str(state), "workspace": {"root": str(home / "ws"), "root_session_name": "master"}, "sessions": {"max_sessions": 50},
    "accounts": {"personale": {"config_dir": str(home / ".claude")}}, "session": {"startup_timeout_s": 20, "death_check_s": 1},
    "registry": {"file": str(tmp / "reg.json"), "good_file": str(tmp / "good.json")}, "restore": {"last": "master"}, "terminal": {"backend": "none"},
    "tabs": {"color_registry": str(tmp / "colors")}, "relay": {"enabled": True, "dir": str(relay)}, "tasks": {"quiet_hours": [0, 24]},
    "profiles": {"basso": {"effort": "high"}}, "folder_profiles": [{"path": str(home / "ws" / "alfa"), "profile": "basso"}]}))
argslog, talklog, fakecm = tmp / "args.log", tmp / "talk.log", tmp / "fake-cm"
fakecm.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> {talklog}\n")
fakecm.chmod(0o755)
talklog.write_text("")
crash, alive = state / "tmux-crash.json", state / "tmux-alive.json"
read = lambda p: json.loads(p.read_text()) if p.exists() else {}  # noqa: E731

with T.PrivateTmux(f"cm-caduto-{os.getpid()}") as tm:
    ENV = dict(BASE, CM_HOME=str(home), CC_SUPERVISOR_CONFIG=str(cfg), CM_TMUX_ARGS=tm.env["CM_TMUX_ARGS"], CM_CLAUDE_BIN=str(FAKE), CM_PROC_SCAN_PIDS="",
               FAKE_CLAUDE_ARGS_LOG=str(argslog), CM_GUARD_CM=str(fakecm), CM_CRASH_SETTLE_S="0", CM_RELAY_NO_PUSH="1")

    def sc(name, *args):
        argv = [sys.executable] if name.endswith(".py") else []
        return subprocess.run(argv + [str(T.SCRIPTS / name), *args], capture_output=True, text=True, env=ENV, timeout=240)

    def live():
        return sorted(tm("list-sessions", "-F", "#{session_name}").stdout.split())

    def open_(name):
        cwd = home / "ws" if name == "master" else home / "ws" / name
        subprocess.run(["tmux", "-L", tm.socket, "new-session", "-d", "-s", name, "-c", str(cwd), str(FAKE), "-n", name], env=ENV, check=True)

    def sids():
        return {r["name"]: r["sessionId"] for f in (home / ".claude/sessions").glob("*.json") for r in [json.loads(f.read_text())]}

    def transcripts(efforts):
        got = sids()
        for n, eff in efforts.items():
            cwd = home / "ws" if n == "master" else home / "ws" / n
            d = home / ".claude/projects" / re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(cwd))
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{got[n]}.jsonl").write_text(json.dumps({"type": "assistant", "timestamp": "2026-12-27T03:00:00.000Z", "effort": eff,
                                                           "message": {"role": "assistant", "model": "claude-opus-5-6", "content": [], "usage": {"input_tokens": 1, "output_tokens": 1}}}) + "\n")
        return got

    def ledger(*rows):
        at = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time()))   # un'ora sola per tutte le righe
        with open(state / "ledger.jsonl", "a") as f:
            for sid, ev in rows:
                f.write(json.dumps({"ts": at, "event": ev, "session_id": sid, "reason": "other"}) + "\n")

    def fall():
        tm("kill-server")
        T.wait_until(lambda: not live(), 10)
        time.sleep(0.5)

    def events():
        return [e for e in read(relay / "local" / "events.json").values() if str(e.get("ref") or "").startswith("crash:")]

    for n in NAMES + ("chiusa",):
        open_(n)
    T.wait_until(lambda: len(sids()) == 4, 15)
    old = transcripts({"alfa": "max", "beta": "medium", "master": "xhigh", "chiusa": "low"})
    sc("cm-registry.sh")
    T.check("TC1 the registry remembers which tmux server holds the sessions", sorted(read(alive).get("sessions") or {}) == sorted(NAMES + ("chiusa",)) and read(alive)["server"]["pid"], str(read(alive)))
    sc("cm-close.sh", "chiusa", "--subito")
    ledger((old["alfa"], "prompt"), (old["beta"], "prompt"), (old["beta"], "stop"), (old["master"], "stop"))
    sc("cm-registry.sh")
    fall()
    ledger(*[(old[n], "end") for n in NAMES])
    argslog.write_text("")
    r = sc("cm-crash.py", "check")
    runs = argslog.read_text().splitlines()
    by = {n: next((x for x in runs if f"-n {n}" in x), "") for n in NAMES}
    T.check("TC1 all three are back by themselves, each in its own conversation", live() == sorted(NAMES) and all(f"--resume {old[n]}" in by[n] for n in NAMES), str(live()) + "\n".join(runs) + r.stderr)
    T.check("TC1 each with the effort it had, not the one of its folder's profile", all(f"--effort {e}" in by[n] for n, e in (("alfa", "max"), ("beta", "medium"), ("master", "xhigh"))) and "--effort high" not in by["alfa"], "\n".join(runs))
    T.check("TC1 the one stopped halfway through a turn restarts with a prompt, the idle ones do not; the master is last",
            "si è chiuso con tutte le sessioni" in by["alfa"] and all("Prompt automatico" not in by[n] for n in ("beta", "master")) and "-n master" in runs[-1], "\n".join(runs))
    ev, talks = events(), talklog.read_text().splitlines()
    T.check("TC1 the app is told with a `reminder` event whose title says it all, silent at night; the master with a talk",
            len(ev) == 1 and ev[0]["kind"] == "reminder" and re.fullmatch(r"Sessioni cadute alle \d\d:\d\d, riaperte: 3 su 3", ev[0]["title"]) and ev[0].get("quiet") is True
            and len(talks) == 1 and talks[0].startswith("talk master Sessioni cadute"), str(ev) + str(talks))
    T.check("TC2 the session closed on purpose before stays closed", "chiusa" not in live() and not any("chiusa" in x for x in runs), str(live()))
    sc("cm-crash.py", "check")
    T.check("TC1 the next round has nothing left to do", not crash.exists() and len(events()) == 1 and len(argslog.read_text().splitlines()) == 3, crash.read_text() if crash.exists() else "")

    # TC3
    T.wait_until(lambda: set(NAMES) <= set(sids()), 15)
    new = transcripts({"alfa": "max", "beta": "medium", "master": "xhigh"})
    sc("cm-registry.sh")
    fall()
    sc("cm-crash.py", "check")
    ev = events()
    T.check("TC3 a second fall within the hour is not reopened, and it is said", live() == [] and len(ev) == 2 and any("di nuovo" in e["title"] for e in ev), str(live()) + str([e["title"] for e in ev]))
    open_("master"); T.wait_until(lambda: "master" in live() and len(sids()) >= 1, 10); time.sleep(1)
    sc("cm-registry.sh")
    r = sc("cm-restore.sh", "--dry-run")
    lines = {x.split()[0]: x for x in r.stdout.splitlines() if x.strip()}
    T.check("TC3 `restore` still proposes the others after one is back (27/12 at 08:54 it did not), with their conversation and effort",
            all(n in lines and "caduta" in lines[n] and f"resume {new[n][:8]}" in lines[n] for n in ("alfa", "beta")) and lines["alfa"].endswith("max") and "(2)" in r.stdout, r.stdout + r.stderr)
    sc("cm-registry.sh", "--closed", "beta")
    r = sc("cm-restore.sh", "--dry-run")
    T.check("TC3 one closed on purpose leaves the list", "alfa" in r.stdout and "beta" not in r.stdout, r.stdout)

    # TC4
    crash.unlink(missing_ok=True)
    (state / "tmux-crash-last").unlink(missing_ok=True)
    for what, change in (("another boot", {"boot": "un-altro-avvio"}), ("a boot after the server was last seen", {"seen": 1000.0})):
        for n in ("alfa",):
            if n not in live():
                open_(n)
        T.wait_until(lambda: {"alfa"} <= set(sids()), 10); time.sleep(0.5)
        sc("cm-registry.sh")
        d = read(alive)
        fall()
        alive.write_text(json.dumps(dict(d, **change)))
        sc("cm-crash.py", "check")
        T.check(f"TC4 a restart of the PC is not a fall ({what})", d.get("sessions") and not crash.exists() and live() == [], str(d)[:300])

    # TC5
    for n in ("alfa", "beta"):
        open_(n)
    T.wait_until(lambda: {"alfa", "beta"} <= set(sids()), 10); time.sleep(0.5)
    sc("cm-registry.sh")
    tm("kill-session", "-t", "=beta"); time.sleep(0.5)
    sc("cm-crash.py", "check")
    T.check("TC5 a session that goes away by itself, the server still there, is not a fall", not crash.exists() and live() == ["alfa"], str(live()))

T.rm(tmp)
T.finish()
