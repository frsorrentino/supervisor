#!/usr/bin/env python3
"""Verifica cm-guard.py con file quota finti, ledger finto, registro peer finto, Telegram finto,
dispatcher finto (talk/night) e orologio finto (CM_GUARD_NOW).

GU1 sotto soglia: nessun avviso, stato vuoto
GU2 sopra soglia: UN avviso Telegram per finestra (account, %, ora del reset); un secondo giro non lo ripete
GU3 al reset: le sessioni vive dell'account con un turno fallito dopo l'avviso ricevono «riprendi» via talk,
    le altre no; la coda notturna non vuota fa partire night run --send; un giro dopo non ripete
GU4 install (riga cron ogni 5 min), status, uninstall
"""
import hashlib
import json
import os
import re
E_EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u23E9-\u23FA\uFE0F]")   # 22/10: niente emoji negli avvisi
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
home = tmp / "home"
tg = home / ".claude" / "channels" / "telegram"
tg.mkdir(parents=True)
(tg / ".env").write_text("TELEGRAM_BOT_TOKEN=123:ABC\n")
(tg / "access.json").write_text(json.dumps({"allowFrom": ["1001"]}))
(home / ".claude-pixel").mkdir()
state = tmp / "state"
state.mkdir()
qdir = tmp / "quota"
qdir.mkdir()
CALLS = {"sendMessage": []}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        params = {k: v[0] for k, v in parse_qs(self.rfile.read(n).decode()).items()}
        CALLS.setdefault(self.path.rsplit("/", 1)[-1], []).append(params)
        out = json.dumps({"ok": True, "result": {}}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(out))); self.end_headers()
        self.wfile.write(out)


srv = HTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
argslog = tmp / "cm-args.log"
fake_cm = tmp / "supervisor"
autoclose_log = tmp / "auto-close.log"
tidy_log = tmp / "tidy.log"
silence_log = tmp / "silence.log"   # 23/11/2026: `task silenzio-check` con tidy, in un registro a parte
resettle_log = tmp / "resettle.log"   # 27/11/2026: `task resettle --log`, staccato, con tidy, in un registro a parte
login_log, login_file = tmp / "login.log", tmp / "login-due.json"
unproven_file = tmp / "unproven.json"   # 1.118: `task unproven --json` risponde con questo file   # 1.117: `task login-check` ogni ora, ogni 10 minuti con una voce   # 1.113: `task tidy` ogni 10 minuti, anche lui a parte
# 16/10/2026: `task auto-close` (una volta l'ora) in un registro a parte: le altre prove contano le riprese
stall_file = tmp / "stalled.json"   # 22/10/2026: `task stall-check --json` risponde con questo file, se c'e'
fake_cm.write_text(f'#!/bin/sh\nif [ "$1 $2" = "task auto-close" ]; then echo "$*" >> "{autoclose_log}"; exit 0; fi\n'
                   f'if [ "$1 $2" = "monitor stale-check" ]; then echo "$*" >> "{tmp / "monitor.log"}"; echo "prezzi: Fermo dal 9/12"; exit 0; fi\n'
                   f'if [ "$1 $2" = "task remeasure" ]; then echo "$*" >> "{tmp / "remeasure.log"}"; exit 0; fi\n'
                   f'if [ "$1 $2" = "task tidy" ]; then echo "$*" >> "{tidy_log}"; exit 0; fi\n'
                   f'if [ "$1 $2" = "task silenzio-check" ]; then echo "$*" >> "{silence_log}"; exit 0; fi\n'
                   f'if [ "$1 $2" = "task resettle" ]; then echo "$*" >> "{resettle_log}"; exit 0; fi\n'
                   f'if [ "$1 $2" = "task unproven" ]; then if [ -f "{unproven_file}" ]; then cat "{unproven_file}"; else echo "[]"; fi; exit 0; fi\n'
                   f'if [ "$1 $2" = "task login-check" ]; then echo "$*" >> "{login_log}"; if [ -f "{login_file}" ]; then cat "{login_file}"; else echo "[]"; fi; exit 0; fi\n'
                   f'if [ "$1 $2" = "task stall-check" ]; then if [ -f "{stall_file}" ]; then cat "{stall_file}"; else echo "[]"; fi; exit 0; fi\n'
                   f'printf \'%s\\n\' "$*" >> "{argslog}"\n')
fake_cm.chmod(0o755)
cron = tmp / "crontab"
cron.write_text("")
fake_crontab = tmp / "crontab.sh"
fake_crontab.write_text('#!/bin/sh\nif [ "$1" = "-l" ]; then cat "%s"; else cat > "%s.tmp" && mv "%s.tmp" "%s"; fi\n' % (cron, cron, cron, cron))
fake_crontab.chmod(0o755)
cfg = tmp / "config.json"
cfg.write_text(json.dumps({
    "language": "it", "state_dir": str(state),
    "workspace": {"sessions_scope": "all"},   # 12/11: le righe finte hanno cwd /x e /y, fuori da ogni root
    "accounts": {"personale": {"config_dir": str(home / ".claude")}, "professionale": {"config_dir": str(home / ".claude-pixel"), "tmux_prefix": "pix-"}},
    "default_account": "personale",
    "quota": {"source": str(qdir)},
    "bot": {"api_base": f"http://127.0.0.1:{srv.server_port}", "token_file": str(tg / ".env"), "access_file": str(tg / "access.json")},
    "guard": {"warn_pct": 95, "cron_minutes": 5},
    "relay": {"dir": str(tmp / "relay")},
    "night": {"queue_file": str(state / "night-queue.jsonl")},
}))


def qfile(config_dir):
    return qdir / f"quota-{hashlib.sha256(str(config_dir).encode()).hexdigest()[:8]}.json"


NOW = 1_800_000_000
RESET = NOW + 3600


def write_quota(pct_personal, pct_pro=10.0):
    qfile(home / ".claude").write_text(json.dumps({"five_hour_used_pct": pct_personal, "five_hour_resets_at": RESET, "weekly_used_pct": 40.0, "weekly_resets_at": RESET + 86400}))
    qfile(home / ".claude-pixel").write_text(json.dumps({"five_hour_used_pct": pct_pro, "five_hour_resets_at": RESET, "weekly_used_pct": 5.0, "weekly_resets_at": RESET + 86400}))


def guard(*args, now=NOW):
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg),
           "CM_CRONTAB_CMD": str(fake_crontab), "CM_GUARD_CM": str(fake_cm), "CM_GUARD_NOW": str(now), "CM_GUARD_FAKE_PROC": "1"}
    return subprocess.run([sys.executable, str(T.SCRIPTS / "cm-guard.py"), *args], capture_output=True, text=True, env=env, timeout=60)


# GU1
write_quota(60.0)
r = guard("run")
T.check("GU1 below the threshold: no message, no state", r.returncode == 0 and not CALLS["sendMessage"] and not (state / "guard.json").exists(), r.stdout + r.stderr)

T.check("GU1 supervisor-monitor-fermi-28-12: every pass runs «monitor stale-check» and writes its lines in guard.log",
        (tmp / "monitor.log").read_text().splitlines() == ["monitor stale-check"] and "monitor prezzi: Fermo dal 9/12" in (state / "guard.log").read_text(), "")

T.check("GU1 supervisor-rimisura-28-12: the round of the 10 minutes starts «task remeasure --run»",
        T.wait_until(lambda: (tmp / "remeasure.log").exists() and (tmp / "remeasure.log").read_text().splitlines() == ["task remeasure --run --log"], 10), "")

# GU2
write_quota(97.0)
r = guard("run")
T.check("GU2 above the threshold: one Telegram warning with account, % and reset time", r.returncode == 0 and len(CALLS["sendMessage"]) == 1 and "personale" in CALLS["sendMessage"][0]["text"] and "97%" in CALLS["sendMessage"][0]["text"] and "si azzera" in CALLS["sendMessage"][0]["text"].lower(), r.stdout + r.stderr + str(CALLS))
r = guard("run", now=NOW + 600)
T.check("GU2 a second pass in the same window does not repeat it", len(CALLS["sendMessage"]) == 1, str(CALLS))
# GU2b (16/09, Telegram a senso unico): con l'orologio che riceve, la quota gliela dicono gli eventi del relay
rdirg = tmp / "relay"; rdirg.mkdir(parents=True, exist_ok=True)
(rdirg / "devices.json").write_text(json.dumps({"uid-watch": True}))
(rdirg / "last-state.json").write_text(json.dumps({"pushed_at": time.time()}))
(state / "guard.json").unlink(missing_ok=True)
n_before = len(CALLS["sendMessage"])
r = guard("run")
T.check("GU2b the watch is receiving → the quota warning does not go to Telegram (the app has the event)", r.returncode == 0 and len(CALLS["sendMessage"]) == n_before, r.stdout + r.stderr + str(CALLS["sendMessage"][n_before:]))
(rdirg / "devices.json").unlink()

# GU3: registro peer vivo (due sessioni personali, una professionale), ledger con un turno fallito solo per alfa
(home / ".claude" / "sessions").mkdir(parents=True)
for i, (name, sid) in enumerate([("alfa", "S-A"), ("beta", "S-B"), ("pix-gamma", "S-G")]):
    (home / ".claude" / "sessions" / f"{1000 + i}.json").write_text(json.dumps({"pid": 1000 + i, "sessionId": sid, "name": name, "status": "idle"}))
import datetime as dt
t_fail = dt.datetime.fromtimestamp(NOW + 900).isoformat(timespec="seconds")
(state / "ledger.jsonl").write_text(json.dumps({"ts": t_fail, "event": "stop-failure", "session_id": "S-A", "cwd": "/x", "account": "personale", "pid": 1000, "error": "rate limit"}) + "\n"
                                    + json.dumps({"ts": t_fail, "event": "stop-failure", "session_id": "S-G", "cwd": "/y", "account": "professionale", "pid": 1002, "error": "rate limit"}) + "\n")
(state / "night-queue.jsonl").write_text(json.dumps({"id": "n1", "dir": "/x", "prompt": "p", "account": "personale"}) + "\n")
r = guard("run", now=NOW + 1800)
T.check("GU3 before the reset: nothing resumed", not argslog.exists(), r.stdout + r.stderr)
write_quota(3.0)   # dopo il reset la quota riparte
r = guard("run", now=RESET + 60)
args = argslog.read_text().splitlines() if argslog.exists() else []
T.check("GU3 at the reset: talk «riprendi» only to the personal session that failed (alfa), not beta, not pix-gamma", r.returncode == 0 and any(a.startswith("talk alfa ") and "--no-wait" in a for a in args) and not any(a.startswith("talk beta") or a.startswith("talk pix-gamma") for a in args), r.stdout + r.stderr + str(args))
T.check("GU3 night queue not empty → night run --send", any(a.startswith("night run --send") for a in args), str(args))
# 17/11 (supervisor-avvisi-telegram-17-11): la ripresa va all'app (evento quota), non piu' su Telegram
T.check("GU3 the resume goes to the app only (its quota event), no Telegram line", len(CALLS["sendMessage"]) == 1 and "solo app: " in (state / "guard.log").read_text(), str(CALLS["sendMessage"][-1:]))
n_args = len(args)
r = guard("run", now=RESET + 400)
T.check("GU3 a later pass repeats nothing", len(argslog.read_text().splitlines()) == n_args and len(CALLS["sendMessage"]) == 1, r.stdout + r.stderr)

# GU5 (1.67, 14/10): il reset settimanale — personale al 20% a 6 ore dal reset (quota da usare); professionale all'80%
# dopo 2 giorni su 7 (a questo ritmo finisce prima del reset). Un avviso ciascuno, una volta per finestra
(state / "guard.json").unlink(missing_ok=True)
(state / "ledger.jsonl").write_text("")
qfile(home / ".claude").write_text(json.dumps({"weekly_used_pct": 20.0, "weekly_resets_at": NOW + 6 * 3600}))
qfile(home / ".claude-pixel").write_text(json.dumps({"weekly_used_pct": 80.0, "weekly_resets_at": NOW + 5 * 86400}))
n5 = len(CALLS["sendMessage"])
glog = state / "guard.log"
g0 = len(glog.read_text().splitlines()) if glog.exists() else 0
r = guard("run")
msgs5 = [x for x in glog.read_text().splitlines()[g0:] if x.split(" ", 1)[-1].startswith("solo app: ")]
r2 = guard("run", now=NOW + 600)
msgs5b = [x for x in glog.read_text().splitlines()[g0:] if x.split(" ", 1)[-1].startswith("solo app: ")]
# 17/11 (supervisor-avvisi-telegram-17-11): le settimane vanno all'app (evento week_unused / week_pace), non su Telegram
T.check("GU5 weekly reset: «80 % still unused» for personale, «at this pace the week runs out» for professionale, to the app only; a second pass repeats neither",
        r.returncode == 0 and len(msgs5) == 2 and any("personale" in m and "80 %" in m for m in msgs5) and any("professionale" in m and "ritmo" in m for m in msgs5)
        and len(msgs5b) == 2 and len(CALLS["sendMessage"]) == n5, r.stdout + r.stderr + str(msgs5))

# GU6 (14/10): cambio automatico di account al limite, solo per gli account elencati, con isteresi e attesa
_cfg6 = json.loads(cfg.read_text())
cfg.write_text(json.dumps(dict(_cfg6, auto_switch={"accounts": ["personale"], "at_pct": 90, "back_pct": 75, "min_s": 1800})))
(state / "guard.json").unlink(missing_ok=True)
qfile(home / ".claude").write_text(json.dumps({"five_hour_used_pct": 95.0, "five_hour_resets_at": NOW + 3600}))
qfile(home / ".claude-pixel").write_text(json.dumps({"five_hour_used_pct": 96.0, "five_hour_resets_at": NOW + 3600}))
guard("run")
both6 = guard("switch-for", "personale").stdout.strip()
qfile(home / ".claude-pixel").write_text(json.dumps({"five_hour_used_pct": 30.0, "five_hour_resets_at": NOW + 3600}))
on6, pro6 = guard("switch-for", "personale").stdout.strip(), guard("switch-for", "professionale").stdout.strip()
qfile(home / ".claude").write_text(json.dumps({"five_hour_used_pct": 60.0, "five_hour_resets_at": NOW + 3600}))
guard("run", now=NOW + 600)
still6 = guard("switch-for", "personale").stdout.strip()
guard("run", now=NOW + 2000)
off6 = guard("switch-for", "personale").stdout.strip()
cfg.write_text(json.dumps(_cfg6))
T.check("GU6 auto_switch: personale at 95% → new sessions on professionale (not while professionale is past the threshold too); professionale (not listed) stays itself; under 75% only after min_s it goes back",
        both6 == "personale" and on6 == "professionale" and pro6 == "professionale" and still6 == "professionale" and off6 == "personale", str((both6, on6, pro6, still6, off6)))

# GU4
r = guard("install")
T.check("GU4 install: cron every 5 minutes", r.returncode == 0 and "*/5 * * * *" in cron.read_text() and "guard run" in cron.read_text(), r.stdout + cron.read_text())
r = guard("status")
T.check("GU4 status: cron yes, one line per account with % and reset", "yes" in r.stdout and "personale" in r.stdout and "professionale" in r.stdout, r.stdout + r.stderr)
r = guard("uninstall")
T.check("GU4 uninstall", r.returncode == 0 and "guard" not in cron.read_text(), r.stdout + cron.read_text())

# GU-AC (16/10/2026) once an hour `task auto-close`: compiti verdi aperti da piu' di 6 ore
n0 = len(autoclose_log.read_text().splitlines()) if autoclose_log.exists() else 0
(state / "auto-close.stamp").unlink(missing_ok=True)
guard("run", now=NOW + 7200)
guard("run", now=NOW + 7200 + 1800)
n1 = len(autoclose_log.read_text().splitlines()) if autoclose_log.exists() else 0
guard("run", now=NOW + 7200 + 3601)
n2 = len(autoclose_log.read_text().splitlines()) if autoclose_log.exists() else 0
T.check("GU-AC guard run calls `task auto-close` once an hour: the first pass, not 30 minutes later, again after an hour",
        n1 - n0 == 1 and n2 - n1 == 1, f"{n0} {n1} {n2}")

# GU-TD (03/11/2026, 1.113): `task tidy` ogni 10 minuti
t0 = len(tidy_log.read_text().splitlines()) if tidy_log.exists() else 0
(state / "tidy.stamp").unlink(missing_ok=True)
guard("run", now=NOW + 7200)
guard("run", now=NOW + 7200 + 300)
t1 = len(tidy_log.read_text().splitlines()) if tidy_log.exists() else 0
guard("run", now=NOW + 7200 + 601)
t2 = len(tidy_log.read_text().splitlines()) if tidy_log.exists() else 0
T.check("GU-TD guard run calls `task tidy` every 10 minutes: the first pass, not 5 minutes later, again after 10", t1 - t0 == 1 and t2 - t1 == 1, f"{t0} {t1} {t2}")
_sl = silence_log.read_text().splitlines() if silence_log.exists() else []
T.check("GU-TD with tidy, `task silenzio-check` (silent consent, 23/11/2026) as often", len(_sl) == len(tidy_log.read_text().splitlines()) and len(_sl) >= 2, str(len(_sl)))
# GU-RS (27/11/2026, supervisor-rossi-ricontrollo-27-11): con tidy, `task resettle --log`, staccato (si aspetta la sua riga)
_rs = lambda: resettle_log.read_text().splitlines() if resettle_log.exists() else []  # noqa: E731
_end = time.time() + 5
while len(_rs()) < len(tidy_log.read_text().splitlines()) and time.time() < _end:
    time.sleep(0.1)
T.check("GU-RS with tidy, `task resettle --log` (the tasks with every test ok and a red check run it again; 27/11/2026) as often, detached",
        len(_rs()) == len(tidy_log.read_text().splitlines()) and len(_rs()) >= 2 and set(_rs()) == {"task resettle --log"}, str(_rs()))

# GU-LC (04/11/2026, 1.117): `task login-check` ogni ora; con un login in scadenza ogni 10 minuti
_ln = lambda: len(login_log.read_text().splitlines()) if login_log.exists() else 0  # noqa: E731
l0 = _ln()
(state / "login-check.stamp").unlink(missing_ok=True)
login_file.unlink(missing_ok=True)
guard("run", now=NOW + 7200)
guard("run", now=NOW + 7200 + 601)
l1 = _ln()
guard("run", now=NOW + 7200 + 3601)
l2 = _ln()
login_file.write_text(json.dumps([{"account": "pro", "label": "Studio", "expires_at": NOW + 86400, "expired": False}]))
guard("run", now=NOW + 7200 + 7202)          # il giro dell'ora trova il login in scadenza
guard("run", now=NOW + 7200 + 7202 + 601)    # da qui ogni 10 minuti
l3 = _ln()
guard("run", now=NOW + 7200 + 7202 + 901)    # non dopo 5
l4 = _ln()
login_file.unlink()
T.check("GU-LC guard run calls `task login-check` once an hour with nothing due (not 10 minutes later), every 10 minutes while a login is due (not 5 minutes later)",
        l1 - l0 == 1 and l2 - l1 == 1 and l3 - l2 == 2 and l4 == l3, f"{l0} {l1} {l2} {l3} {l4}")

# GU-ST (22/10/2026, P3): un impegno fermo (da `task stall-check`) → talk alla master e Telegram, con prossimo passo e chi lo deve fare
stall_file.write_text(json.dumps([{"task": "gantt-apk", "idle_s": 9 * 3600, "approved_at": NOW - 9 * 3600, "next": "APK sul telefono",
                                   "waits": {"who": "person", "on": "notte-app"}},
                                  {"task": "ledger-release", "idle_s": 3 * 3600, "approved_at": NOW - 3 * 3600, "next": "l'ok a: tag v1.4",
                                   "waits": {"who": "ledger-api", "on": "person"}}]))
n_tg = len(CALLS.get("sendMessage", []))
r = guard("run", now=NOW + 7200 + 3700)   # 09:00 locali: giorno
args = argslog.read_text() if argslog.exists() else ""
tk = re.findall(r"^talk master .*?--no-wait$", args, re.M | re.S)   # il riepilogo ha piu' righe: un argomento solo
# 17/11 (supervisor-avvisi-telegram-17-11): alla persona l'evento task_stalled dell'app, non piu' Telegram
T.check("GU-ST two stalled commitments → ONE talk to the master «2 impegni fermi …» (no emoji, 22/10) with a line per task (tocca a notte-app / aspetta l'utente, next step), not on Telegram",
        r.returncode == 0 and len(tk) == 1 and "2 impegni fermi da più di 2 h senza passi" in tk[0] and not E_EMOJI.search(tk[0]) and "- gantt-apk (9 h): tocca a notte-app; prossimo: APK sul telefono" in tk[0]
        and "- ledger-release (3 h): aspetta l'utente; prossimo: l'ok a: tag v1.4" in tk[0] and tk[0].endswith("--no-wait")
        and len(CALLS.get("sendMessage", [])) == n_tg, r.stdout + r.stderr + str(tk))
r = guard("run", now=NOW + 17 * 3600)   # 02:00: ore quiete, solo la master
tk2 = re.findall(r"^talk master .*?--no-wait$", argslog.read_text() if argslog.exists() else "", re.M | re.S)
T.check("GU-ST in the quiet hours (23-07) the summary goes to the master only, not to the person", len(tk2) == 2 and len(CALLS.get("sendMessage", [])) == n_tg, r.stderr)
stall_file.unlink()
guard("run", now=NOW + 7200 + 3800)
T.check("GU-ST nothing new from stall-check → no talk", len(re.findall(r"^talk master ", argslog.read_text() if argslog.exists() else "", re.M)) == 2, "")

# GU-ST2 (04/11/2026, supervisor-fermi-per-sessione-04-11): una voce per sessione → una riga con i compiti in coda, il titolo
# conta i compiti
stall_file.write_text(json.dumps([{"task": "app-tablet", "session": "supervisor-app", "tasks": ["app-tablet", "app-player", "app-play"], "idle_s": 3 * 3600,
                                   "next": "parte quando finisce", "waits": {"who": "person", "on": "supervisor-app"}}]))
guard("run", now=NOW + 7200 + 4000 + 8 * 3600)
tk3 = re.findall(r"^talk master .*?--no-wait$", argslog.read_text() if argslog.exists() else "", re.M | re.S)
T.check("GU-ST2 a session item: «3 impegni fermi», one line «supervisor-app (3 h) ferma con 3 compiti: app-tablet, app-player, app-play»",
        len(tk3) == 3 and "3 impegni fermi" in tk3[-1] and "- supervisor-app (3 h) ferma con 3 compiti: app-tablet, app-player, app-play; prossimo: parte quando finisce" in tk3[-1], tk3[-1][:400] if tk3 else "")

# GU-UP (04/11/2026, 1.118): una pre-release o una web col commit di un compito senza prova → la sessione del compito, una volta
unproven_file.write_text(json.dumps([{"task": "app-menu", "session": "app", "project": "/x", "kind": "release", "build": "menu-2026-11-04", "at": NOW, "commit": "0261638e"},
                                     {"task": "app-zoom", "session": None, "project": "/x", "kind": "web", "build": None, "at": NOW, "commit": "9687a89e"}]))
_ua = lambda: argslog.read_text() if argslog.exists() else ""  # noqa: E731
u0 = _ua()
(state / "tidy.stamp").unlink(missing_ok=True)
guard("run", now=NOW + 7200 + 3 * 3600)
u1 = _ua()[len(u0):]
(state / "tidy.stamp").unlink(missing_ok=True)
guard("run", now=NOW + 7200 + 3 * 3600 + 700)
u2 = _ua()[len(u0) + len(u1):]
unproven_file.unlink()
T.check("GU-UP the session of the task is told the pre-release, the commit and the command to register the test; a task without a session goes to the master, for a web; a second pass says nothing",
        re.search(r"^talk app .*menu-2026-11-04.*0261638e.*app-menu.*supervisor task prova app-menu --build menu-2026-11-04", u1, re.M | re.S) is not None
        and re.search(r"^talk master .*0261638e|^talk master .*9687a89e.*app-zoom", u1, re.M | re.S) is not None and "talk app " not in u2 and "app-zoom" not in u2, u1[-600:] + "|" + u2[-300:])

srv.shutdown()
T.rm(tmp)
T.finish()
