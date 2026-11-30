#!/usr/bin/env python3
"""«Salva e chiudi» dall'app chiude anche su macOS una sessione con la finestra aperta, e una chiusura armata non riuscita
arriva all'app col motivo (30/11/2026, issue #5 di frsorrentino/supervisor; task sup-issue-5-4-30-11, contratto 1.169).

Dal Mac di un collega (0.8.231, Terminale di macOS): `supervisor close` di una sessione attaccata passava a `cm-tile.py
close-tab`, che usciva 5 appena il terminale non era ChromeOS, e il messaggio diceva «non trovo con certezza la sua scheda
(rc 5)»; close_tick scriveva il fallimento solo in relay.log e l'app restava su «si sta chiudendo». Ora sul Terminale di
macOS la scheda si trova per tty (il client tmux della sessione, `tty of tab` da AppleScript) e si chiude la sua finestra
quando la scheda e' sola li'; ogni altro esito dice perche'; lo stato porta sessions[].close_failed {at, reason}.

CM1 la catena vera sul Terminale di macOS (osascript finto): una sessione lanciata con la finestra, `supervisor close`
    → la lista delle schede, la chiusura della finestra di quel tty, la sessione finita, «chiusa: beta»
CM2 la scheda divide la finestra con un'altra: niente chiusura, il motivo, la sessione viva
CM3 nessuna scheda con quel tty, o il Terminale spento: «non trovo con certezza la sua scheda», niente chiusura
CM4 osascript rifiuta (permesso negato) o non risponde: il motivo, niente chiusura
CM5 la finestra cambia fra la lista e la chiusura: lo script di chiusura ricontrolla e non chiude
CM6 a secco (--dry-run): «chiuderei: beta (la sua scheda «Terminale, la finestra di <tty>»)», nessuna chiusura
CM7 un terminale di cui supervisor non sa chiudere le schede (gnome): il motivo, non «rc 5»
CM8 gli script AppleScript: non accendono il Terminale spento, la chiusura ricontrolla una sola scheda e il tty
CM9 il relay: una «Salva e chiudi» la cui chiusura non riesce → sessions[].close_failed {at, reason} (la frase di close
    senza prefisso), mai insieme a closing; una chiusura chiesta di nuovo lo toglie; dopo un'ora non c'e' piu'; solo quella
CM10 la fixture close-failed-sample.json (per l'app) e' quello che il relay scrive; details/relay.md ha la 1.169; le chiavi
    nuove in it.json e en.json
"""
import datetime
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
home = tmp / "home"
ws = home / "ws"
alfa = ws / "personali" / "alfa"
beta = ws / "personali" / "beta"
alfa.mkdir(parents=True)
beta.mkdir(parents=True)
(home / ".claude" / "sessions").mkdir(parents=True)
state = tmp / "state"
state.mkdir()
rdir = tmp / "relay"
rdir.mkdir()
bindir = tmp / "bin"
bindir.mkdir()
osa_log = tmp / "osa.log"
term = tmp / "terminal.json"

# Il Terminale di macOS finto: osascript con lo script dopo -e e gli argomenti del suo `run`. La lista stampa
# «id<TAB>schede della finestra<TAB>tty» per ogni scheda; la chiusura ricontrolla come lo script vero e, chiusa la finestra,
# il client tmux di quel tty se ne va (detach-client), come quando si chiude una finestra vera.
fake_osa = bindir / "osascript"
fake_osa.write_text(r'''#!/usr/bin/env python3
import json, os, subprocess, sys, time
a = sys.argv[1:]
i = a.index("-e") if "-e" in a else -1
script = a[i + 1] if i >= 0 else ""
rest = a[i + 2:] if i >= 0 else []
kind = "close" if "close w" in script else ("list" if "tty of k" in script else "other")
with open(os.environ["FAKE_OSA_LOG"], "a") as f:
    f.write(json.dumps({"kind": kind, "args": rest, "script": script}) + "\n")
if os.environ.get("FAKE_OSA_HANG"):
    time.sleep(30)
if os.environ.get("FAKE_OSA_FAIL"):
    sys.stderr.write("37:52: execution error: Not authorized to send Apple events to Terminal. (-1743)\n")
    sys.exit(1)
p = os.environ["FAKE_TERM"]
t = json.load(open(p))
if kind == "list":
    if t.get("running", True):
        for w in t.get("windows", []):
            for k in w["tabs"]:
                print(f"{w['id']}\t{len(w['tabs'])}\t{k}")
    sys.exit(0)
if kind == "close":
    wid, tty = int(rest[0]), rest[1]
    if os.environ.get("FAKE_OSA_SHARED_AT_CLOSE"):
        for w in t.get("windows", []):
            if w["id"] == wid:
                w["tabs"].append("/dev/ttys099")
    w = next((w for w in t.get("windows", []) if w["id"] == wid), None)
    if not t.get("running", True) or w is None:
        print("gone")
    elif len(w["tabs"]) != 1:
        print("shared")
    elif w["tabs"][0] != tty:
        print("gone")
    else:
        t["windows"].remove(w)
        json.dump(t, open(p, "w"))
        subprocess.run(["tmux"] + os.environ.get("CM_TMUX_ARGS", "").split() + ["detach-client", "-t", tty], capture_output=True)
        print("ok")
    sys.exit(0)
print("")
''')
fake_osa.chmod(0o755)


def config(path, backend):
    path.write_text(json.dumps({
        "language": "it", "state_dir": str(state), "default_account": "personale",
        "workspace": {"root": str(ws), "root_session_name": "master", "project_dirs": ["personali"]},
        "accounts": {"personale": {"config_dir": str(home / ".claude")}},
        "relay": {"enabled": False, "dir": str(rdir), "duplicate_prompt_s": 0},
        "session": {"dialog_patterns": [], "claude_args": ["--dangerously-skip-permissions"], "startup_timeout_s": 25, "death_check_s": 1},
        "terminal": {"backend": backend, "attach_wait_s": 2, "attach_retry_wait_s": 1},
        "registry": {"file": str(tmp / "registry.json")},
        "tabs": {"color_registry": str(tmp / "colors")},
        "sessions": {"max_sessions": 50},
        "tile": {"chrome_bridge_cli": str(tmp / "no-bridge.py")},   # nessun chrome-bridge: sul Mac non serve
    }))
    return path


cfg_fake = config(tmp / "config-fake.json", "fake")
cfg_mac = config(tmp / "config-mac.json", "macos-terminal")
cfg_gnome = config(tmp / "config-gnome.json", "gnome")

calls, alive, close_rc = tmp / "calls.log", tmp / "alive.json", tmp / "close-rc"
REASON = ("supervisor close: «alfa» è aperta in una finestra, ma da qui non posso chiudere la sua scheda (la sua scheda divide la "
          "finestra con altre 1, e il Terminale chiude solo finestre intere): non la chiudo. Chiudi a mano la sua scheda del Terminale.")
fake_cm = tmp / "supervisor"
fake_cm.write_text(f"""#!/bin/sh
printf '%s\\n' "$*" >> "{calls}"
case "$1" in
  sessions) cat "{alive}" ;;
  registry) echo '{{"sessioni": []}}' ;;
  close) if [ -s "{close_rc}" ]; then echo "{REASON}" >&2; exit 4; fi
         echo "  chiusa: $2" ;;
  talk) echo "consegnato" ;;
  interrupt) echo "fermata" ;;
esac
""")
fake_cm.chmod(0o755)
for k in ("TMUX", "TMUX_PANE", "CLAUDECODE"):
    os.environ.pop(k, None)
os.environ.update({"HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg_fake), "CM_RELAY_CM": str(fake_cm),
                   "CM_CLOSESAVE_CM": str(fake_cm), "CM_PROC_SCAN_PIDS": ""})
IT = json.loads((T.ROOT / "supervisor/messages/it.json").read_text(encoding="utf-8"))
EN = json.loads((T.ROOT / "supervisor/messages/en.json").read_text(encoding="utf-8"))


def osa_calls():
    return [json.loads(x) for x in osa_log.read_text().splitlines() if x.strip()] if osa_log.exists() else []


def terminal(windows, running=True):
    term.write_text(json.dumps({"running": running, "windows": windows}))
    osa_log.write_text("")


# ------------------------------------------------------------------ CM1-CM8: la catena vera con un client tmux attaccato
FAKE = T.ROOT / "tests" / "lib" / "fake-claude.sh"
res = {}
with T.PrivateTmux() as tm:
    base = dict(os.environ, WAYLAND_DISPLAY="fake-0", CM_TMUX_ARGS=tm.env["CM_TMUX_ARGS"], CM_CLAUDE_BIN=str(FAKE),
                FAKE_CLAUDE_SCENARIO="plain", CM_TERMINAL_FAKE_LOG=str(tmp / "fake-terminal.log"), CM_TERMINAL_FAKE_ATTACH="1",
                FAKE_OSA_LOG=str(osa_log), FAKE_TERM=str(term), CM_OSA_TIMEOUT_S="2")
    base.pop("CM_RELAY_CM", None)
    tm("new-session", "-d", "-s", "master", "sleep 600", env=base)
    r = subprocess.run([str(T.SCRIPTS / "cm-launch.sh"), str(beta)], capture_output=True, text=True, env=base, timeout=120)
    sess = []
    for _ in range(60):
        out = subprocess.run([str(T.SCRIPTS / "supervisor"), "sessions", "--json"], capture_output=True, text=True, env=base, timeout=60).stdout
        sess = [x for x in json.loads(out or "[]") if x.get("tmux") == "beta"]
        if sess and sess[0].get("attached") and sess[0].get("status") == "idle":
            break
        time.sleep(0.5)
    ready = bool(sess and sess[0].get("attached") and sess[0].get("status") == "idle")
    tty = next((ln.split(" ", 1)[0] for ln in tm("list-clients", "-F", "#{client_tty} #{client_session}").stdout.splitlines()
                if ln.endswith(" beta")), "")
    mac = dict(base, CC_SUPERVISOR_CONFIG=str(cfg_mac), PATH=f"{bindir}:{os.environ['PATH']}")

    def close(*extra, env=None, **kv):
        p = subprocess.run([str(T.SCRIPTS / "supervisor"), "close", "beta", "--subito", *extra], capture_output=True, text=True,
                           env=dict(env or mac, **kv), timeout=120)
        return p.returncode, (p.stdout + p.stderr).strip(), osa_calls()

    def alive_beta():
        return tm("has-session", "-t", "=beta").returncode == 0

    res["ready"] = (ready, tty, r.returncode, r.stderr[-300:])
    terminal([{"id": 11, "tabs": [tty]}])
    res["CM6"] = close("--dry-run")
    terminal([{"id": 11, "tabs": ["/dev/ttys004", tty]}])
    res["CM2"] = close() + (alive_beta(),)
    terminal([{"id": 11, "tabs": ["/dev/ttys004"]}])
    res["CM3"] = close() + (alive_beta(),)
    terminal([{"id": 11, "tabs": [tty]}], running=False)
    res["CM3b"] = close() + (alive_beta(),)
    terminal([{"id": 11, "tabs": [tty]}])
    res["CM4"] = close(FAKE_OSA_FAIL="1") + (alive_beta(),)
    terminal([{"id": 11, "tabs": [tty]}])
    t0 = time.time()
    res["CM4b"] = close(FAKE_OSA_HANG="1") + (alive_beta(), time.time() - t0)
    terminal([{"id": 11, "tabs": [tty]}])
    res["CM5"] = close(FAKE_OSA_SHARED_AT_CLOSE="1") + (alive_beta(),)
    osa_log.write_text("")
    res["CM7"] = close(env=dict(base, CC_SUPERVISOR_CONFIG=str(cfg_gnome))) + (alive_beta(),)
    terminal([{"id": 12, "tabs": ["/dev/ttys004"]}, {"id": 11, "tabs": [tty]}])
    res["CM1"] = close()
    res["CM1_gone"] = T.wait_until(lambda: not alive_beta(), timeout=10)

ready, tty, lrc, lerr = res["ready"]
T.check("CM0 the setup: a session launched with its window, a tmux client attached on its tty", ready and tty.startswith("/dev/"),
        f"launch rc {lrc} {lerr} | {res['ready']}")

rc1, out1, osa1 = res["CM1"]
cl1 = [c for c in osa1 if c["kind"] == "close"]
T.check("CM1 the real chain on macOS's Terminal: `supervisor close` lists the tabs, closes the window of that tty "
        "(the window alone, id 11), the session ends; «chiusa: beta»",
        rc1 == 0 and out1.endswith("chiusa: beta") and [c["kind"] for c in osa1] == ["list", "close"] and len(cl1) == 1
        and cl1[0]["args"] == ["11", tty] and res["CM1_gone"], f"rc {rc1} {out1!r} {[(c['kind'], c['args']) for c in osa1]} gone {res['CM1_gone']}")

rc2, out2, osa2, alive2 = res["CM2"]
T.check("CM2 its tab shares the window with another: nothing closed, the reason («divide la finestra con altre 1»), the session alive",
        rc2 == 4 and "da qui non posso chiudere la sua scheda (la sua scheda divide la finestra con altre 1" in out2 and "rc 5" not in out2
        and not [c for c in osa2 if c["kind"] == "close"] and alive2, f"rc {rc2} {out2!r} {[c['kind'] for c in osa2]} {alive2}")

rc3, out3, osa3, alive3 = res["CM3"]
rc3b, out3b, osa3b, alive3b = res["CM3b"]
T.check("CM3 no tab with that tty, or Terminal not running: «non trovo con certezza la sua scheda (nessuna scheda certa …)», nothing closed",
        rc3 == 4 and "non trovo con certezza la sua scheda (nessuna scheda certa per beta (0 candidate))" in out3 and alive3
        and rc3b == 4 and "nessuna scheda certa per beta (0 candidate)" in out3b and alive3b
        and not [c for c in osa3 + osa3b if c["kind"] == "close"], f"{rc3} {out3!r} | {rc3b} {out3b!r}")

rc4, out4, osa4, alive4 = res["CM4"]
rc4b, out4b, osa4b, alive4b, dt4b = res["CM4b"]
T.check("CM4 osascript refuses (permission denied) or does not answer: the reason, nothing closed, never hung",
        rc4 == 4 and "da qui non posso chiudere la sua scheda (osascript: 37:52: execution error: Not authorized to send Apple events to Terminal. (-1743))" in out4
        and alive4 and rc4b == 4 and "osascript: nessuna risposta in 2 s" in out4b and alive4b and dt4b < 30
        and not [c for c in osa4 + osa4b if c["kind"] == "close"], f"{rc4} {out4!r} | {rc4b} {out4b!r} {dt4b:.1f}s")

rc5, out5, osa5, alive5 = res["CM5"]
T.check("CM5 the window changes between the list and the closing: the closing script checks again and does not close",
        rc5 == 4 and "divide la finestra" in out5 and [c["kind"] for c in osa5] == ["list", "close"] and alive5, f"{rc5} {out5!r} {alive5}")

rc6, out6, osa6 = res["CM6"]
T.check("CM6 dry run: «chiuderei: beta (la sua scheda «Terminale, la finestra di <tty>»)», nothing closed",
        rc6 == 0 and out6 == f"chiuderei: beta (la sua scheda «Terminale, la finestra di {tty}»)" and [c["kind"] for c in osa6] == ["list"],
        f"{rc6} {out6!r} {[c['kind'] for c in osa6]}")

rc7, out7, osa7, alive7 = res["CM7"]
T.check("CM7 a terminal whose tabs supervisor cannot close (gnome): the reason, not «rc 5»; osascript never called",
        rc7 == 4 and "da qui non posso chiudere la sua scheda (con il terminale «gnome» supervisor non sa chiudere una scheda)" in out7
        and "rc 5" not in out7 and not osa7 and alive7, f"{rc7} {out7!r}")

scripts = {c["kind"]: c["script"] for c in osa1}
ls, cs = scripts.get("list", ""), scripts.get("close", "")
T.check("CM8 the AppleScripts: neither starts a Terminal that is not running; the closing checks again one tab and the tty; "
        "tabs and newlines built outside the tell (inside it `tab` is Terminal's class)",
        'if application "Terminal" is not running then return ""' in ls and ls.index("is not running") < ls.index('tell application "Terminal"')
        and ls.index("character id 9") < ls.index('tell application "Terminal"') and "tty of k" in ls
        and 'if application "Terminal" is not running then return "gone"' in cs and "(count of tabs of w) is not 1" in cs
        and "(tty of tab 1 of w) is not t" in cs and cs.index("is not running") < cs.index('tell application "Terminal"'),
        f"{ls[:200]!r} | {cs[:200]!r}")


# ------------------------------------------------------------------ CM9: il relay
def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_") + "_cm", T.SCRIPTS / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


RL = load("cm-relay")
RL.push_async = lambda *a, **k: None
RL.git_dirty = lambda cwd: (0, [])


def row(name="alfa", cwd=None):
    return {"pid": 5, "name": name, "tmux": name, "cwd": str(cwd or alfa), "status": "idle", "waiting": False,
            "session_id": "S-" + name, "account": "personale", "attached": True, "started_at": 1789200000000}


def stop_event(t, sid="S-alfa"):
    with open(state / "ledger.jsonl", "a") as f:
        f.write(json.dumps({"ts": datetime.datetime.fromtimestamp(t).isoformat(timespec="seconds"), "event": "stop", "session_id": sid,
                            "cwd": str(alfa)}) + "\n")


def failed_of(rows, now=None):
    f = getattr(RL, "close_failed_of", None)
    return f(rows, now) if f else {}


calls.write_text("")
close_rc.write_text("4")
alive.write_text(json.dumps([row(), row("gamma")]))
ok9, t9 = RL.execute({"op": "close", "arg": "alfa", "save": True, "by": "phone"})[:2]
stop_event(time.time() + 2)
now9 = time.time() + 5
RL.close_tick(now9)
cf9 = failed_of([row(), row("gamma")], now9)
st9 = RL.S.build_state({"rows": [row(), row("gamma")], "close_failed": cf9, "closing": RL.closing_of([row()])}, int(now9), fit=False)
s9 = {s.get("name"): s for s in st9.get("sessions") or []}
want9 = REASON[len("supervisor close: "):]
both = RL.S.build_state({"rows": [row()], "closing": {"alfa": {"mode": "save", "at": 1, "deadline": 181}},
                         "close_failed": {"alfa": {"at": 1, "reason": "x"}}}, 200, fit=False)
both_s = (both.get("sessions") or [{}])[0]
RL.execute({"op": "close", "arg": "alfa", "by": "phone"})   # chiesta di nuovo (now): l'esito vecchio va via, il nuovo e' nel testo
cleared = failed_of([row()])
RL.execute({"op": "close", "arg": "alfa", "save": True, "by": "phone"})
stop_event(time.time() + 2)
RL.close_tick(time.time() + 5)
again = failed_of([row()])
expired = failed_of([row()], time.time() + 5 + 3601)
T.check("CM9 the relay: a «Salva e chiudi» whose closing fails → sessions[].close_failed {at, reason} with the sentence of close "
        "without its prefix; never together with closing; asked again it goes; after an hour it is gone; only that session",
        ok9 is True and "close alfa --subito" in calls.read_text() and set(cf9) == {"alfa"}
        and (s9.get("alfa") or {}).get("close_failed") == {"at": int(now9), "reason": want9} and "closing" not in (s9.get("alfa") or {})
        and "close_failed" not in (s9.get("gamma") or {}) and "closing" in both_s and "close_failed" not in both_s
        and cleared == {} and set(again) == {"alfa"} and expired == {},
        f"{ok9} {t9!r} | {cf9} | {s9.get('alfa', {}).get('close_failed')} | both {sorted(both_s)} | {cleared} {again} {expired}")

# ------------------------------------------------------------------ CM10: fixture, contratto, messaggi
FIX = T.ROOT / "tests" / "fixtures" / "relay" / "close-failed-sample.json"
srow = dict(row(cwd="/home/user/ws/personali/atlas-shop"), name="atlas-shop", tmux="atlas-shop", session_id="9b7c2a10-5d41-4c3e-8f62-1d0e7a4b3c21")
sreason = ("«atlas-shop» è aperta in una finestra, ma da qui non posso chiudere la sua scheda (la sua scheda divide la finestra con altre 1, "
           "e il Terminale chiude solo finestre intere): non la chiudo. Chiudi a mano la sua scheda del Terminale.")
sample_state = RL.S.build_state({"rows": [srow], "close_failed": {"atlas-shop": {"at": 1795000000, "reason": sreason}}}, 1795000060, fit=False)
sample = {"v": sample_state.get("v"), "sessions": [s for s in sample_state.get("sessions") or [] if s.get("name") == "atlas-shop"]}
if os.environ.get("CM_WRITE_FIXTURE") == "close-failed-sample":   # per rigenerarla a mano, dopo un cambio voluto
    FIX.write_text(json.dumps(sample, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
doc = (T.ROOT / "details" / "relay.md").read_text(encoding="utf-8")
c169 = doc[doc.find("Contract 1.169"):] if "Contract 1.169" in doc else ""
NEWK = ("close.attached_cannot", "tile.close_tab_shared", "tile.close_tab_unsupported", "tile.close_tab_no_bridge", "tile.close_tab_osa",
        "tile.close_tab_osa_timeout", "tile.close_tab_mac")
T.check("CM10 the fixture close-failed-sample.json (for the app) is what the relay writes; details/relay.md has 1.169; the new keys in it and en",
        FIX.is_file() and json.loads(FIX.read_text(encoding="utf-8")) == json.loads(json.dumps(sample))
        and (sample["sessions"] or [{}])[0].get("close_failed", {}).get("reason") == sreason
        and all(w in c169 for w in ("close_failed", "reason", "closing", "macOS")) and all(k in IT and k in EN for k in NEWK)
        and not re.search(r"\b(the|cannot|window)\b", " ".join(IT[k] for k in NEWK if k in IT)),
        json.dumps(sample, ensure_ascii=False)[:600] + f" | 1.169 {bool(c169)} | {[k for k in NEWK if k not in IT or k not in EN]}")
T.rm(str(tmp))
T.finish()
