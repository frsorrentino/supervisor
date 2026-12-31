#!/usr/bin/env python3
"""Sul PC un link esterno toccato nella finestra dell'app si apre nel browser predefinito della persona (09/12/2026,
supervisor-link-pc-09-12).

L'utente alle 10:44: «avevamo detto che i link da supervisor non devono aprire con account chrome supervisor, ma con
account mio». Sullo Yoga l'app gira con --app nel profilo Chrome «Supervisor», senza account, e Chrome apre i link nel
profilo della finestra. xdg-open apre invece il browser predefinito, cioe' il profilo della persona. Strada scelta: l'op
del relay open_url, solo dai dispositivi che sono finestre dell'app su questo PC (relay.pc_devices, gli uid), solo
http/https, l'indirizzo passato intatto come unico argomento del comando (relay.open_url_cmd, xdg-open), mai una shell.

LP1  open_url da un dispositivo del PC con un indirizzo https: il comando riceve esattamente [opener, indirizzo], ok
LP2  l'indirizzo arriva intatto: query, frammento, %-codifiche, caratteri non ASCII, un «'» e un «;»
LP3  rifiutati senza eseguire niente: javascript:, file:, data:, ftp:, mailto:, un indirizzo senza host, con spazi o a
     capo, con caratteri di controllo, oltre 2048 caratteri, vuoto, con credenziali (user@host)
LP4  rifiutato da un dispositivo che non e' del PC, o senza uid; senza relay.pc_devices nessuno lo puo' usare
LP5  /state: pc_devices (gli uid) e open_url in coda alle ops solo con relay.pc_devices; senza, ne' l'una ne' l'altra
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
home, state, rdir = tmp / "home", tmp / "state", tmp / "relay"
for d in (home / ".claude", state, rdir):
    d.mkdir(parents=True)
argv_log = tmp / "opener.log"
opener = tmp / "fake-opener"
opener.write_text("#!/usr/bin/env python3\nimport json, sys\nopen(sys.argv[0] + '.log', 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n")
opener.chmod(0o755)
argv_log = Path(str(opener) + ".log")
PC, PHONE = "NKpcUid0000000000000000000a1", "VqphoneUid00000000000000000b2"
cfg = tmp / "config.json"


def write_cfg(pc=True):
    relay = {"enabled": False, "dir": str(rdir), "open_url_cmd": str(opener)}
    if pc:
        relay["pc_devices"] = [PC]
    cfg.write_text(json.dumps({"language": "it", "state_dir": str(state), "default_account": "personale", "workspace": {"root": str(tmp)},
                               "accounts": {"personale": {"config_dir": str(home / ".claude")}}, "relay": relay,
                               "root": {"socket": str(tmp / "assente.sock")}}))


write_cfg()
fake_cm = tmp / "supervisor"
fake_cm.write_text("#!/bin/sh\ncase \"$1\" in sessions) echo '[]' ;; registry) echo '{\"sessioni\": []}' ;; quota) echo '{}' ;; *) echo '[]' ;; esac\n")
fake_cm.chmod(0o755)
for k in ("TMUX", "TMUX_PANE", "CLAUDECODE"):
    os.environ.pop(k, None)
ENV = {"HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg), "CM_RELAY_CM": str(fake_cm),
       "CM_PROC_SCAN_PIDS": "", "CM_RELAY_NO_PUSH": "1", "LANG": "it_IT.UTF-8"}
os.environ.update(ENV)


def load():
    spec = importlib.util.spec_from_file_location(f"cm_relay_lp{time.time_ns()}", T.SCRIPTS / "cm-relay.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.push_async = lambda *a, **k: None
    return m


def check(name, fn):
    try:
        ok, info = fn()
    except Exception:   # noqa: BLE001 — sul codice di prima un'op che manca e' un rosso, non un traceback
        import traceback
        ok, info = False, traceback.format_exc().strip().splitlines()[-1]
    T.check(name, bool(ok), str(info)[:700])


RL = load()


def opened():
    time.sleep(0.4)   # il comando parte staccato
    return [json.loads(x) for x in argv_log.read_text().splitlines()] if argv_log.exists() else []


def send(url, uid=PC):
    argv_log.unlink(missing_ok=True)
    cmd = {"id": f"c-{time.time_ns()}", "op": "open_url", "session": None, "arg": url, "by": "web", "device": "web"}
    if uid is not None:
        cmd["uid"] = uid
    return RL.run_cmd(cmd), opened()


def lp1():
    r, got = send("https://preventivi.example.com/p/2026-118")
    return r.get("ok") is True and got == [["https://preventivi.example.com/p/2026-118"]], (r, got)


check("LP1 open_url from a device of this PC with an https address: the opener gets exactly that address, ok", lp1)


def lp2():
    u = "https://example.com/a/b?c=1&d=%20e;f='g'#frag-è"
    r, got = send(u)
    r2, got2 = send("http://localhost:8080/x")
    return r.get("ok") is True and got == [[u]] and r2.get("ok") is True and got2 == [["http://localhost:8080/x"]], (r, got, r2, got2)


check("LP2 the address arrives intact as one argument: query, fragment, %-escapes, non-ASCII, «'» and «;»; http too", lp2)


def lp3():
    bad = ["javascript:alert(1)", "file:///etc/passwd", "data:text/html,x", "ftp://example.com/x", "mailto:a@example.com",
           "https:///nohost", "https://exa mple.com/", "https://example.com/\nx", "https://example.com/\x07", "https://example.com/" + "a" * 2100,
           "", "  ", "https://user:pw@example.com/", "--help", "-https://example.com"]
    res = [send(u) for u in bad]
    return all(r.get("ok") is False and not got for r, got in res), [(u[:30], r.get("ok"), got) for u, (r, got) in zip(bad, res) if r.get("ok") is not False or got]


check("LP3 refused without running anything: javascript:, file:, data:, ftp:, mailto:, no host, spaces or newlines, control "
      "characters, over 2048, empty, credentials in the address, a leading dash", lp3)


def lp4():
    global RL
    r1, g1 = send("https://example.com/", uid=PHONE)
    r2, g2 = send("https://example.com/", uid=None)
    write_cfg(pc=False)
    RL = load()
    r3, g3 = send("https://example.com/", uid=PC)
    write_cfg(pc=True)
    RL = load()
    return all(r.get("ok") is False for r in (r1, r2, r3)) and not (g1 or g2 or g3), (r1, r2, r3)


check("LP4 refused from a device that is not of this PC or without uid; with no relay.pc_devices nobody can use it", lp4)


def push_state():
    r = subprocess.run([sys.executable, str(T.SCRIPTS / "cm-relay.py"), "push", "--dry-run"], capture_output=True, text=True,
                       env=dict(os.environ, **ENV), timeout=120)
    return json.loads(r.stdout) if r.stdout.strip().startswith("{") else {"_err": r.stderr[-400:]}


def lp5():
    on = push_state()
    write_cfg(pc=False)
    off = push_state()
    write_cfg(pc=True)
    ok = (on.get("pc_devices") == [PC] and (on.get("ops") or [])[-2:] == ["open_url", "show_path"]
          and "pc_devices" not in off and "open_url" not in (off.get("ops") or []) and off.get("ops"))
    return ok, (on.get("pc_devices"), (on.get("ops") or [])[-3:], off.get("pc_devices"), (off.get("ops") or [])[-3:], on.get("_err"), off.get("_err"))


check("LP5 /state: pc_devices (the uids) and open_url at the end of the ops only with relay.pc_devices; without, neither", lp5)

T.rm(str(tmp))
T.finish()
