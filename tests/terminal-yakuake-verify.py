#!/usr/bin/env python3
"""Il backend «yakuake» (11/12/2026, supervisor-yakuake-11-12): launch, restart e attach aprono la sessione in una scheda
nuova di Yakuake, via D-Bus, col nome della sessione; non invadente; mai Konsole al suo posto.

Un qdbus6 finto nel PATH tiene lo stato di un Yakuake finto (schede, scheda attiva) e registra ogni chiamata; uno
`yakuake` finto «si avvia» (o resta muto); un `konsole` finto registra se qualcuno lo chiama.

Y1 Yakuake acceso: addSession, raiseSession della scheda di prima, setTabTitle col titolo di `supervisor color` (pallino
   colorato e nome, come Konsole lo mostrava), runCommandInTerminal con
   « exec <dispatcher> attach NOME ephemeral»; mai toggleWindowState (chiuso resta chiuso); rc 0
Y2 senza ephemeral: il comando finisce con «attach NOME»; un nome con caratteri da shell arriva quotato
Y3 Yakuake spento: si avvia, si aspetta il suo nome su D-Bus, si usa la sua prima scheda (niente addSession), rc 0
Y4 Yakuake avviato ma muto su D-Bus: rc 3 «non risponde», Konsole mai chiamata
Y5 Yakuake non installato: rc 3 «richiede yakuake», Konsole mai chiamata
Y6 qdbus6 e qdbus assenti: rc 3 «richiede qdbus6»
Y7 headless: salto silenzioso, nessuna chiamata D-Bus
Y8 dry run: la riga col comando, nessuna chiamata
Y9 close-tab: il solo client tmux in una scheda di Yakuake (processo antenato «yakuake») riceve SIGHUP, la scheda si
   chiude, la sessione effimera finisce: rc 0 «Yakuake, la scheda di <tty>»; col backend yakuake e un client in kitty:
   rc 3, niente chiuso
Y12 (22/12) una scheda che aspetta di essere vista: `pending` la riconosce, un secondo `open` non ne crea un'altra; tolta la
    scheda, o con un altro processo Yakuake, se ne crea una nuova
Y13 la sessione e' gia' attaccata (anche da due client): nessuna scheda
Y14 launch con la scheda che aspetta: un solo addSession, niente attesa piena, «scheda pronta in Yakuake», mai «NON APERTA»
Y11 con tabs.title false: il nome nudo nel titolo
Y10 le chiavi nuove in it.json e en.json; doctor non dice «sconosciuto»: BACKEND_BIN conosce yakuake
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
home = tmp / "home"
(home / ".claude").mkdir(parents=True)
state_dir = tmp / "state"
state_dir.mkdir()
DISPATCH = str(T.PLUGIN / "scripts" / "supervisor")
PY = os.path.realpath(sys.executable)

# PATH minimo: solo gli strumenti che lo script usa, nessun terminale e nessun qdbus vero
minibin = tmp / "minibin"
minibin.mkdir()
for tool in ("bash", "env", "python3", "readlink", "dirname", "sed", "awk", "sort", "cut", "printf", "setsid", "tmux",
             "timeout", "seq", "sleep", "id", "cat", "tr", "head", "grep", "date", "mkdir", "basename"):
    # il tmux vero: in una sessione di Claude il primo del PATH e' la guardia, che cercherebbe il suo in questo PATH minimo
    real = shutil.which(tool, path=os.pathsep.join(d for d in os.environ["PATH"].split(os.pathsep) if Path(d).name != "tmux-guard"))
    if real:
        os.symlink(real, minibin / tool)

FAKE_QDBUS = f'''#!{PY}
import json, os, sys
st_path, log = os.environ["YK_STATE"], os.environ["YK_LOG"]
with open(log, "a") as f:
    f.write("qdbus " + json.dumps(sys.argv[1:]) + "\\n")
st = json.load(open(st_path))
if sys.argv[-1:] == ["org.kde.yakuake"] and "GetConnectionUnixProcessID" in " ".join(sys.argv):
    print(st.get("pid", 4242)); sys.exit(0)
if not st.get("running"):
    print("Service 'org.kde.yakuake' does not exist.", file=sys.stderr); sys.exit(2)
a = sys.argv[1:]
if a[:1] != ["org.kde.yakuake"] or len(a) < 3:
    sys.exit(1)
path, meth, args = a[1], a[2], a[3:]
out = None
if meth == "activeSessionId": out = st["active"]
elif meth == "addSession":
    sid = st["next"]; st["next"] += 1; st["sessions"].append(sid); st["active"] = sid; out = sid
elif meth == "sessionIdList": out = ",".join(map(str, st["sessions"]))
elif meth == "raiseSession": st["active"] = int(args[0])
elif meth == "terminalIdsForSessionId": out = int(args[0]) + 100
elif meth == "setTabTitle": st.setdefault("titles", {{}})[args[0]] = args[1]
elif meth == "runCommandInTerminal": st.setdefault("commands", {{}})[args[0]] = args[1]
elif meth == "toggleWindowState": st["shown"] = not st.get("shown")
json.dump(st, open(st_path, "w"))
if out is not None: print(out)
'''
FAKE_YAKUAKE = f'''#!{PY}
import json, os, sys
with open(os.environ["YK_LOG"], "a") as f:
    f.write("yakuake started\\n")
if os.environ.get("YK_MUTE") != "1":
    json.dump({{"running": True, "sessions": [0], "active": 0, "next": 1}}, open(os.environ["YK_STATE"], "w"))
'''
FAKE_KONSOLE = '#!/bin/sh\necho "konsole $*" >> "$YK_LOG"\n'


def fakebin(name, qdbus=True, yakuake=True):
    d = tmp / f"bin-{name}"
    d.mkdir()
    files = {"konsole": FAKE_KONSOLE}
    if qdbus:
        files["qdbus6"] = FAKE_QDBUS
    if yakuake:
        files["yakuake"] = FAKE_YAKUAKE
    for n, body in files.items():
        (d / n).write_text(body)
        (d / n).chmod(0o755)
    return d


def run(case, *args, running=True, qdbus=True, yakuake=True, display="wayland-0", extra=None, tabs=None):
    cfg = tmp / f"config-{case}.json"
    cfg.write_text(json.dumps({"language": "it", "state_dir": str(state_dir),
                               "accounts": {"default": {"config_dir": str(home / ".claude")}},
                               "terminal": {"backend": "yakuake"}, "tabs": dict({"color_registry": str(tmp / f"{case}.colors")},
                                                                                 **(tabs or {}))}))
    st, log = tmp / f"{case}.state", tmp / f"{case}.log"
    st.write_text(json.dumps({"running": True, "sessions": [0, 3, 5], "active": 3, "next": 6} if running else {"running": False}))
    log.write_text("")
    env = {"PATH": f"{fakebin(case, qdbus, yakuake)}:{minibin}", "HOME": str(home), "CM_HOME": str(home),
           "CC_SUPERVISOR_CONFIG": str(cfg), "YK_STATE": str(st), "YK_LOG": str(log), "CM_TERMINAL_YAKUAKE_WAIT_S": "2",
           "XDG_RUNTIME_DIR": str(tmp / "no-runtime")}
    if display:
        env["WAYLAND_DISPLAY"] = display
    env.update(extra or {})
    r = subprocess.run([str(T.SCRIPTS / "cm-terminal.sh"), "open"] + list(args), capture_output=True, text=True, env=env,
                       timeout=60)
    calls = [json.loads(ln[6:]) for ln in log.read_text().splitlines() if ln.startswith("qdbus ")]
    return r, calls, json.loads(st.read_text()), log.read_text()


def methods(calls):
    return [c[2] if len(c) > 2 else "?" for c in calls if c[:1] != ["org.freedesktop.DBus"]]


r, calls, st, log = run("y1", "alfa", "ephemeral")
seq = methods(calls)
T.check("Y1 Yakuake running: addSession, raiseSession of the tab before, setTabTitle, runCommandInTerminal; rc 0",
        r.returncode == 0 and seq == ["activeSessionId", "addSession", "raiseSession", "terminalIdsForSessionId", "setTabTitle",
                                      "runCommandInTerminal"]
        and calls[2][3:] == ["3"] and calls[3][3:] == ["6"] and list(st["titles"]) == ["6"]
        and st["titles"]["6"].endswith(" alfa") and not st["titles"]["6"][0].isascii()
        and st["commands"] == {"106": f" exec {DISPATCH} attach alfa ephemeral"} and st["active"] == 3,
        f"rc {r.returncode} {seq} {st} {r.stderr}")
T.check("Y1 never toggleWindowState, never Konsole", "toggleWindowState" not in seq and "konsole" not in log and not st.get("shown"),
        log)

r, calls, st, log = run("y2", "beta")
r2, calls2, st2, _ = run("y2b", "be ta;x")
T.check("Y2 without ephemeral the command ends with «attach NOME»; a name with shell characters arrives quoted",
        r.returncode == 0 and st["commands"] == {"106": f" exec {DISPATCH} attach beta"}
        and st2["commands"] == {"106": f" exec {DISPATCH} attach be\\ ta\\;x"} and st2["titles"]["6"].endswith(" be ta;x"),
        f"{st} {st2} {r.stderr} {r2.stderr}")

r, calls, st, log = run("y3", "gamma", "ephemeral", running=False)
seq = methods([c for c in calls])
T.check("Y3 Yakuake off: started, waited for on D-Bus, its first tab used (no addSession); rc 0",
        r.returncode == 0 and "yakuake started" in log and "addSession" not in seq and "raiseSession" not in seq
        and st["titles"]["0"].endswith(" gamma") and st["commands"] == {"100": f" exec {DISPATCH} attach gamma ephemeral"}
        and "konsole" not in log, f"rc {r.returncode} {seq} {st} {log} {r.stderr}")

r, calls, st, log = run("y11", "iota", tabs={"title": False})
T.check("Y11 tabs.title false: the bare name in the tab", r.returncode == 0 and st["titles"] == {"6": "iota"}, f"{st} {r.stderr}")

# Y12-Y14: lo stesso Yakuake finto per piu' chiamate (run() ne fa uno nuovo ogni volta)
with T.PrivateTmux() as tm:
    WS = tmp / "ws"
    (WS / "lancio").mkdir(parents=True)
    (home / ".claude" / "sessions").mkdir(exist_ok=True)
    kcfg = tmp / "config-y12.json"
    kcfg.write_text(json.dumps({"language": "it", "state_dir": str(tmp / "state12"), "workspace": {"root": str(WS)},
                                "accounts": {"default": {"config_dir": str(home / ".claude")}},
                                "terminal": {"backend": "yakuake"}, "registry": {"file": str(tmp / "reg12.json")},
                                "session": {"startup_timeout_s": 20, "death_check_s": 1, "link_wait_s": 1, "remote_control": False},
                                "tabs": {"color_registry": str(tmp / "y12.colors")}}))
    kst, klog = tmp / "y12.state", tmp / "y12.log"
    fresh = {"running": True, "sessions": [0], "active": 0, "next": 1}
    kst.write_text(json.dumps(fresh))
    klog.write_text("")
    kenv = {"PATH": f"{fakebin('y12')}:{os.environ['PATH']}", "HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(kcfg),
            "YK_STATE": str(kst), "YK_LOG": str(klog), "XDG_RUNTIME_DIR": str(tmp / "no-runtime"), "WAYLAND_DISPLAY": "wayland-0",
            "CM_TMUX_ARGS": tm.env["CM_TMUX_ARGS"], "TERM": "xterm-256color", "LANG": os.environ.get("LANG", "C.UTF-8"),
            "CM_CLAUDE_BIN": str(T.ROOT / "tests" / "lib" / "fake-claude.sh"), "FAKE_CLAUDE_SCENARIO": "plain"}

    def term(*a):
        return subprocess.run([str(T.SCRIPTS / "cm-terminal.sh"), *a], capture_output=True, text=True, env=kenv, timeout=60).returncode

    def tabs():
        return json.loads(kst.read_text())["sessions"]

    def edit(**kw):
        kst.write_text(json.dumps(dict(json.loads(kst.read_text()), **kw)))

    before = term("pending", "kappa")
    rcs = [term("open", "kappa", "ephemeral"), term("pending", "kappa"), term("open", "kappa", "ephemeral")]
    two = tabs()
    other = (term("pending", "lambda"), term("open", "lambda"), tabs())
    edit(sessions=[0, 2])
    closed = (term("pending", "kappa"), term("open", "kappa"), tabs())
    edit(pid=5555)
    newproc = (term("pending", "kappa"), term("open", "kappa"), tabs())
    T.check("Y12 a tab waiting to be seen: pending says so, a second open adds none; another session gets its own; tab gone or Yakuake restarted → a new one",
            before != 0 and rcs == [0, 0, 0] and two == [0, 1] and other[0] != 0 and other[1:] == (0, [0, 1, 2])
            and closed[0] != 0 and closed[1:] == (0, [0, 2, 3]) and newproc[0] != 0 and newproc[1:] == (0, [0, 2, 3, 4]),
            f"{before} {rcs} {two} {other} {closed} {newproc}")

    import pty
    tm("new-session", "-d", "-s", "mu", "sleep 600", env=kenv)   # il server nasce con la HOME del test
    held = []
    for _ in range(2):
        m, s = pty.openpty()
        held.append((m, s, subprocess.Popen(["tmux", *tm.env["CM_TMUX_ARGS"].split(), "attach", "-t", "=mu"], stdin=s, stdout=s, stderr=s,
                                            start_new_session=True, env=dict(kenv))))
    T.wait_until(lambda: tm("display-message", "-p", "-t", "mu", "#{session_attached}").stdout.strip() == "2", timeout=10)
    n0 = tabs()
    rc = term("open", "mu", "ephemeral")
    T.check("Y13 a session with two clients already attached: no tab", rc == 0 and tabs() == n0, f"rc {rc} {n0} {tabs()}")
    for m, s, p in held:
        p.kill()

    kst.write_text(json.dumps(fresh))
    import time
    t0 = time.time()
    r = subprocess.run([str(T.SCRIPTS / "cm-launch.sh"), str(WS / "lancio"), "--window"], capture_output=True, text=True, env=kenv, timeout=100)
    took = time.time() - t0
    T.check("Y14 launch with a tab that waits to be seen: one tab, «scheda pronta in Yakuake», not «NON APERTA», without the full wait",
            r.returncode == 0 and tabs() == [0, 1] and "scheda pronta in Yakuake" in r.stdout and "NON APERTA" not in r.stdout and took < 40,
            f"rc {r.returncode} {took:.0f}s {tabs()} {r.stdout} {r.stderr}")

r, calls, st, log = run("y4", "delta", running=False, extra={"YK_MUTE": "1"})
T.check("Y4 Yakuake started but mute on D-Bus: rc 3 «non risponde», Konsole never called",
        r.returncode == 3 and "Yakuake non risponde su D-Bus" in r.stderr and "yakuake started" in log and "konsole" not in log,
        f"rc {r.returncode} {r.stderr!r} {log}")

r, calls, st, log = run("y5", "eps", running=False, yakuake=False)
T.check("Y5 Yakuake not installed: rc 3 «richiede yakuake», Konsole never called",
        r.returncode == 3 and "richiede yakuake" in r.stderr and "konsole" not in log, f"rc {r.returncode} {r.stderr!r} {log}")

r, calls, st, log = run("y6", "zeta", qdbus=False)
T.check("Y6 neither qdbus6 nor qdbus: rc 3 «richiede qdbus6», Konsole never called",
        r.returncode == 3 and "richiede qdbus6" in r.stderr and "konsole" not in log, f"rc {r.returncode} {r.stderr!r} {log}")

r, calls, st, log = run("y7", "eta", display=None)
T.check("Y7 headless: silent skip, no D-Bus call", r.returncode == 0 and "headless" not in r.stderr and calls == []
        and "commands" not in st, f"rc {r.returncode} {calls} {r.stdout!r} {r.stderr!r}")

r, calls, st, log = run("y8", "theta", "ephemeral", extra={"CM_TERMINAL_DRY_RUN": "1"})
T.check("Y8 dry run: the line with the command, no call",
        r.returncode == 0 and r.stdout.strip() == f"yakuake tab theta: exec {DISPATCH} attach theta ephemeral" and calls == [],
        f"{r.stdout!r} {calls}")

# Y9: la chiusura. Yakuake finto = python3 chiamato `yakuake` (il nome del processo e' quello del collegamento) che fa
# girare `supervisor attach` su uno pty, come Konsole in chiusura-konsole-verify.py
FAKE_TERM = tmp / "fake-term.py"
FAKE_TERM.write_text(r'''import os, pty, select, subprocess, sys, time
log, scripts, name, mode = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]
m, s = pty.openpty()
env = dict(os.environ); env.pop("TMUX", None); env.setdefault("TERM", "xterm-256color")
p = subprocess.Popen([f"{scripts}/cm-attach.sh", name] + mode, stdin=s, stdout=s, stderr=s, start_new_session=True, env=env)
os.close(s)
while p.poll() is None:
    if select.select([m], [], [], 0.3)[0]:
        try:
            os.read(m, 65536)
        except OSError:
            time.sleep(0.2)
with open(log, "a") as f:
    f.write(f"tab closed {name} rc={p.returncode}\n")
''')
termbin = tmp / "termbin"
termbin.mkdir()
for term in ("yakuake", "kitty"):
    (termbin / term).symlink_to(PY)
ccfg = {}
for be in ("yakuake", "kitty"):
    ccfg[be] = tmp / f"close-{be}.json"
    ccfg[be].write_text(json.dumps({"language": "it", "state_dir": str(state_dir), "default_account": "personale",
                                    "accounts": {"personale": {"config_dir": str(home / ".claude")}},
                                    "terminal": {"backend": be}, "tile": {"chrome_bridge_cli": str(tmp / "no-bridge.py")},
                                    "hooks": {"local_time": {"enabled": False}, "session_kernel": {"enabled": False}}}))
for k in ("TMUX", "TMUX_PANE", "CLAUDECODE", "KITTY_WINDOW_ID", "KONSOLE_VERSION"):
    os.environ.pop(k, None)
res = {}
with T.PrivateTmux() as tm:
    base = dict(os.environ, HOME=str(home), CM_HOME=str(home), CC_SUPERVISOR_CONFIG=str(ccfg["yakuake"]),
                CM_TMUX_ARGS=tm.env["CM_TMUX_ARGS"], CM_PROC_SCAN_PIDS="")
    tm("new-session", "-d", "-s", "master", "sleep 600", env=base)
    tlog = tmp / "tabs.log"
    tlog.write_text("")

    def clients(name):
        return [ln.split(" ", 1)[0] for ln in tm("list-clients", "-F", "#{client_tty} #{client_session}").stdout.splitlines()
                if ln.endswith(" " + name)]

    def session(name, term):
        tm("new-session", "-d", "-s", name, "sleep 600", env=base)
        p = subprocess.Popen([str(termbin / term), str(FAKE_TERM), str(tlog), str(T.SCRIPTS), name, "ephemeral"], env=base,
                             start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        T.wait_until(lambda: len(clients(name)) == 1, timeout=15)
        return p

    def close_tab(name, backend="yakuake", dry=True):
        p = subprocess.run([sys.executable, str(T.SCRIPTS / "cm-tile.py"), "close-tab", name] + (["--dry-run"] if dry else []),
                           capture_output=True, text=True, env=dict(base, CC_SUPERVISOR_CONFIG=str(ccfg[backend])), timeout=60)
        return p.returncode, (p.stdout + p.stderr).strip()

    def alive(name):
        return tm("has-session", "-t", f"={name}").returncode == 0

    yk = session("beta", "yakuake")
    tty = (clients("beta") or ["?"])[0]
    res["dry"] = close_tab("beta") + (clients("beta"), tty)
    res["kitty_backend"] = close_tab("beta", "kitty")
    res["real"] = close_tab("beta", dry=False)
    res["tab"] = T.wait_until(lambda: yk.poll() is not None, timeout=10)
    res["gone"] = T.wait_until(lambda: not alive("beta"), timeout=10)
    res["master"] = alive("master")
    kit = session("delta", "kitty")
    res["other"] = close_tab("delta") + (len(clients("delta")),)
    kit.kill()

rc, out, cl, tty = res["dry"]
rck, outk = res["kitty_backend"]
T.check("Y9 dry run, backend yakuake: rc 0 «Yakuake, la scheda di <tty>», nothing closed; also from a kitty backend",
        rc == 0 and out == f"Yakuake, la scheda di {tty}" and cl == [tty] and rck == 0 and outk == out, f"{res['dry']} {res['kitty_backend']}")
rc, out = res["real"]
T.check("Y9 the real closing: SIGHUP, the tab closes, the ephemeral session ends, the master lives",
        rc == 0 and out.startswith("Yakuake, la scheda di /dev/") and res["tab"] and res["gone"] and res["master"]
        and "tab closed beta" in tlog.read_text(), f"{res} {tlog.read_text()!r}")
rc, out, n = res["other"]
T.check("Y9 backend yakuake, client in kitty: rc 3, nothing closed",
        rc == 3 and "ma non in una scheda di Konsole o di Yakuake" in out and n == 1, f"{res['other']}")

IT = json.loads((T.ROOT / "supervisor/messages/it.json").read_text(encoding="utf-8"))
EN = json.loads((T.ROOT / "supervisor/messages/en.json").read_text(encoding="utf-8"))
src = (T.SCRIPTS / "cm-config.py").read_text()
T.check("Y10 new keys in it.json and en.json; BACKEND_BIN knows yakuake; backend_unknown lists it",
        all(k in IT and k in EN for k in ("terminal.yakuake_no_dbus", "doctor.fix_yakuake_qdbus", "tile.close_tab_yakuake"))
        and '"yakuake": "yakuake"' in src and "yakuake" in IT["terminal.backend_unknown"] and "yakuake" in EN["terminal.backend_unknown"])

T.rm(str(tmp))
T.finish()
