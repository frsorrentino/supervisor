#!/usr/bin/env python3
"""`supervisor close` e «Chiudi» dell'app chiudono anche una sessione aperta in una scheda di Konsole (05/12/2026,
sup-konsole-chiudi-05-12).

Sullo Yoga, con la 0.8.241, Konsole apriva le sessioni come schede, ma la chiusura rifiutava: `cm-tile.py close-tab` usciva 5
(«con il terminale «konsole» supervisor non sa chiudere una scheda») per ogni terminale che non fosse ChromeOS o quello di
macOS. Konsole chiude da sola la scheda quando il suo programma esce, e chiudere una scheda manda SIGHUP al programma che ci
gira: ora close-tab manda SIGHUP al solo client tmux della sessione quando il primo terminale fra i suoi antenati e' Konsole.

Konsole finta: python3 chiamato `konsole` (il nome del processo e' quello del collegamento) che fa girare `supervisor attach`
su un pty come una scheda, e quando il client esce chiude la scheda (esce anche lui).

KC1 col backend konsole, a secco: rc 0, «Konsole, la scheda di <tty>», niente chiuso (prima: rc 5)
KC2 con un altro backend (kitty, come il relay e una master in kitty sullo Yoga) e la sessione in una scheda di Konsole: rc 0
KC3 due client attaccati alla sessione: rc 3 col motivo, niente chiuso
KC4 il client in un altro terminale (kitty), o in nessun terminale noto, col backend konsole: rc 3 «non in una scheda di
    Konsole», niente chiuso
KC5 nessun client attaccato, col backend konsole: rc 3 «nessun client tmux»
KC6 la chiusura vera: rc 0, la scheda si chiude (Konsole finta uscita), la sessione effimera finisce, l'altra resta viva
KC7 un terminale di cui supervisor non sa chiudere le schede (gnome) e la sessione non in Konsole: rc 5 come prima
KC8 le chiavi nuove in it.json e en.json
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
state = tmp / "state"
state.mkdir()
bindir = tmp / "bin"
bindir.mkdir()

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
for term in ("konsole", "kitty", "notaterm"):
    (bindir / term).symlink_to(os.path.realpath(sys.executable))


def config(backend):
    p = tmp / f"config-{backend}.json"
    p.write_text(json.dumps({"language": "it", "state_dir": str(state), "default_account": "personale",
                             "accounts": {"personale": {"config_dir": str(home / ".claude")}},
                             "terminal": {"backend": backend},
                             "tile": {"chrome_bridge_cli": str(tmp / "no-bridge.py")},
                             "hooks": {"local_time": {"enabled": False}, "session_kernel": {"enabled": False}}}))
    return p


CFG = {b: config(b) for b in ("konsole", "kitty", "gnome")}
for k in ("TMUX", "TMUX_PANE", "CLAUDECODE", "KITTY_WINDOW_ID", "KONSOLE_VERSION"):
    os.environ.pop(k, None)
IT = json.loads((T.ROOT / "supervisor/messages/it.json").read_text(encoding="utf-8"))
EN = json.loads((T.ROOT / "supervisor/messages/en.json").read_text(encoding="utf-8"))
res = {}
with T.PrivateTmux() as tm:
    base = dict(os.environ, HOME=str(home), CM_HOME=str(home), CC_SUPERVISOR_CONFIG=str(CFG["konsole"]),
                CM_TMUX_ARGS=tm.env["CM_TMUX_ARGS"], CM_PROC_SCAN_PIDS="")
    tm("new-session", "-d", "-s", "master", "sleep 600", env=base)
    log = tmp / "tabs.log"
    log.write_text("")

    def tab(term, name, mode=("ephemeral",)):
        return subprocess.Popen([str(bindir / term), str(FAKE_TERM), str(log), str(T.SCRIPTS), name, *mode], env=base,
                                start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def clients(name):
        return [ln.split(" ", 1)[0] for ln in tm("list-clients", "-F", "#{client_tty} #{client_session}").stdout.splitlines()
                if ln.endswith(" " + name)]

    def session(name, term, n=1):
        tm("new-session", "-d", "-s", name, "sleep 600", env=base)
        procs = [tab(term, name) for _ in range(n)]
        T.wait_until(lambda: len(clients(name)) == n, timeout=15)
        return procs

    def close_tab(name, backend="konsole", dry=True):
        p = subprocess.run([sys.executable, str(T.SCRIPTS / "cm-tile.py"), "close-tab", name] + (["--dry-run"] if dry else []),
                           capture_output=True, text=True, env=dict(base, CC_SUPERVISOR_CONFIG=str(CFG[backend])), timeout=60)
        return p.returncode, (p.stdout + p.stderr).strip()

    def alive(name):
        return tm("has-session", "-t", f"={name}").returncode == 0

    procs = session("beta", "konsole")
    tty = (clients("beta") or ["?"])[0]
    res["KC1"] = close_tab("beta") + (clients("beta"), tty)
    res["KC2"] = close_tab("beta", "kitty") + (clients("beta"),)
    res["KC6"] = close_tab("beta", dry=False)
    res["KC6_tab"] = T.wait_until(lambda: all(p.poll() is not None for p in procs), timeout=10)
    res["KC6_gone"] = T.wait_until(lambda: not alive("beta"), timeout=10)
    res["KC6_master"] = alive("master")
    res["KC6_log"] = log.read_text()

    two = session("gamma", "konsole", n=2)
    res["KC3"] = close_tab("gamma") + (len(clients("gamma")), alive("gamma"))
    kit = session("delta", "kitty")
    res["KC4"] = close_tab("delta") + (len(clients("delta")),)
    other = session("eps", "notaterm")
    res["KC4b"] = close_tab("eps") + (len(clients("eps")),)
    res["KC7"] = close_tab("eps", "gnome")
    tm("new-session", "-d", "-s", "zeta", "sleep 600", env=base)
    res["KC5"] = close_tab("zeta")
    for p in two + kit + other:
        p.kill()

rc, out, cl, tty = res["KC1"]
T.check("KC1 backend konsole, dry run: rc 0, «Konsole, la scheda di <tty>», nothing closed",
        rc == 0 and out == f"Konsole, la scheda di {tty}" and tty.startswith("/dev/") and cl == [tty], f"rc {rc} {out!r} {cl} {tty}")
rc, out, cl = res["KC2"]
T.check("KC2 another backend (kitty, as the relay or a master in kitty see) and the session in a Konsole tab: rc 0",
        rc == 0 and out.startswith("Konsole, la scheda di /dev/") and len(cl) == 1, f"rc {rc} {out!r} {cl}")
rc, out, n, al = res["KC3"]
T.check("KC3 two clients attached: rc 3 with the reason, nothing closed",
        rc == 3 and "2 client tmux sono attaccati a gamma" in out and n == 2 and al, f"rc {rc} {out!r} {n} {al}")
rc, out, n = res["KC4"]
rcb, outb, nb = res["KC4b"]
T.check("KC4 the client in another terminal (kitty) or in no known terminal, backend konsole: rc 3 «non in una scheda di "
        "Konsole», nothing closed",
        rc == 3 and "ma non in una scheda di Konsole" in out and n == 1 and rcb == 3 and "ma non in una scheda di Konsole" in outb
        and nb == 1, f"{rc} {out!r} {n} | {rcb} {outb!r} {nb}")
rc, out = res["KC5"]
T.check("KC5 no client attached, backend konsole: rc 3 «nessun client tmux»", rc == 3 and "nessun client tmux è attaccato a zeta" in out,
        f"rc {rc} {out!r}")
rc, out = res["KC6"]
T.check("KC6 the real closing: rc 0, the tab closes (the fake Konsole ends), the ephemeral session ends, the other one lives",
        rc == 0 and out.startswith("Konsole, la scheda di /dev/") and res["KC6_tab"] and res["KC6_gone"] and res["KC6_master"]
        and "tab closed beta" in res["KC6_log"],
        f"rc {rc} {out!r} tab {res['KC6_tab']} gone {res['KC6_gone']} master {res['KC6_master']} {res['KC6_log']!r}")
rc, out = res["KC7"]
T.check("KC7 a terminal whose tabs supervisor cannot close (gnome), the session not in Konsole: rc 5 as before",
        rc == 5 and "con il terminale «gnome» supervisor non sa chiudere una scheda" in out, f"rc {rc} {out!r}")
T.check("KC8 the new keys in it.json and en.json",
        all(k in IT and k in EN for k in ("tile.close_tab_konsole", "tile.close_tab_not_konsole")))
T.finish()
