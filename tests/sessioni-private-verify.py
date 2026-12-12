#!/usr/bin/env python3
"""Sessioni private: il loro testo non esce dal PC (12/12/2026, supervisor-sessioni-locali-recap-12-12).

Il 12/12 la master ha verificato che una sessione col modello sul PC (profilo «locale», ANTHROPIC_BASE_URL su
127.0.0.1) si collega solo a quel modello; ma le sue risposte uscivano: l'hook le scrive nel registro e il recap le
manda a un modello Claude (claude -p) e su Telegram. Il maintainer alle 15:10 ha approvato di toglierle.

Una sessione e' privata se il suo profilo ha `private: true` (cm-launch.sh mette CM_PRIVATE_SESSION=1 nel suo ambiente)
o se ANTHROPIC_BASE_URL sta su un indirizzo di loopback.

SP1 l'hook segna private le righe del registro (testo tenuto: il telefono lo legge cifrato) e lascia il segno su disco
SP2 il recap col riassunto del modello (claude finto): il testo marcato delle due private non arriva al modello; restano
    «sessione locale, N turni» e i turni contati; la sessione pubblica come prima
SP3 needs-you da una sessione privata: la casella della master non riceve il motivo
SP4 il recap delle 20 su Telegram: una voce in attesa di una sessione privata senza il suo testo
SP5 il riassunto di fine sessione (claude -p) salta una sessione privata
SP6 la sintesi di una domanda (claude -p) non parte da una sessione privata
SP7 cm-launch.sh con un profilo private: true mette CM_PRIVATE_SESSION=1 nell'ambiente della sessione
SP8 il ripiego del relay su Telegram (bus giu' o nessun dispositivo che legge): gli eventi di una privata senza testo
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
home = tmp / "home"
state = tmp / "state"
ws = home / "ws"
dirs = {k: ws / "personali" / k for k in ("loc-a", "loc-b", "cloud-c")}
for d in [home / ".claude", state, *dirs.values()]:
    d.mkdir(parents=True, exist_ok=True)
fake = tmp / "fake-claude.sh"
args_log = tmp / "claude-args.log"
fake.write_text('#!/bin/sh\nprintf "%%s\\n" "$*" >> "%s"\necho \'{"cloud-c": {"fatto": "Riassunto pubblico", "prossimo": ""}}\'\n' % args_log)
fake.chmod(0o755)
cfg = tmp / "config.json"
cfg.write_text(json.dumps({
    "language": "it", "state_dir": str(state), "default_account": "personale",
    "workspace": {"root": str(ws), "root_session_name": "master"},
    "accounts": {"personale": {"config_dir": str(home / ".claude")}},
    "profiles": {"locale": {"model": "qwen-locale", "private": True, "env": {"ANTHROPIC_BASE_URL": "http://127.0.0.1:9931"}}},
    "session": {"claude_args": [], "remote_control": False, "window_by_default": False},
    "relay": {"enabled": False}, "sessions": {"max_sessions": 9},
    "recap": {"summary": "model", "min_turns": 1},
    "hooks": {"ask_notify": {"synth_model": "haiku"}}}))
BASE = {"PATH": os.environ["PATH"], "HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg),
        "CM_DIARY_FAKE_PROC": "1", "CM_CLAUDE_BIN": str(fake), "LANG": "it_IT.UTF-8"}
MARK = {"loc-a": "MARCA-PRIVATA-ALFA", "loc-b": "MARCA-PRIVATA-BETA", "cloud-c": "testo pubblico gamma"}
PRIV_ENV = {"loc-a": {"CM_PRIVATE_SESSION": "1"}, "loc-b": {"ANTHROPIC_BASE_URL": "http://127.0.0.1:9931"}, "cloud-c": {}}
SID = {"loc-a": "SA", "loc-b": "SB", "cloud-c": "SC"}


def hook(name, ev, extra=None):
    p = {"session_id": SID[name], "cwd": str(dirs[name]), "hook_event_name": ev, **(extra or {})}
    env = dict(BASE, CM_HOOK_TMUX_NAME=name, **PRIV_ENV[name])
    return subprocess.run([sys.executable, str(T.SCRIPTS / "cm-hook.py"), ev], input=json.dumps(p), capture_output=True, text=True, env=env, timeout=60)


for n in MARK:
    hook(n, "SessionStart", {"source": "startup"})
    hook(n, "Stop", {"last_assistant_message": f"Ho finito. Esito: {MARK[n]} completato."})
rows = [json.loads(l) for l in (state / "ledger.jsonl").read_text().splitlines()] if (state / "ledger.jsonl").exists() else []
stops = {r["session_id"]: r for r in rows if r.get("event") == "stop"}
marks = {p.stem for p in (state / "private-sessions").glob("*.json")} if (state / "private-sessions").is_dir() else set()
T.check("SP1 the hook marks the rows of the two private sessions (profile key, model on loopback), keeps their text for the phone, and leaves the mark on disk; the public one untouched",
        stops.get("SA", {}).get("private") is True and stops.get("SB", {}).get("private") is True and "private" not in stops.get("SC", {})
        and MARK["loc-a"] in stops["SA"].get("last", "") and marks == {"SA", "SB"},
        json.dumps({k: {x: v.get(x) for x in ("private", "last")} for k, v in stops.items()}, ensure_ascii=False)[:500] + str(marks))

day = (stops.get("SC") or {}).get("ts", "")[:10]   # il giorno delle righe scritte dall'hook, non l'orologio del test (DM1)
r = subprocess.run([sys.executable, str(T.SCRIPTS / "cm-recap.py"), "--date", day], capture_output=True, text=True, env=BASE, timeout=120)
sent = args_log.read_text() if args_log.exists() else ""
T.check("SP2 the recap with the model's summary: the marked text of the private sessions never reaches the model; the public one does",
        sent and MARK["loc-a"] not in sent and MARK["loc-b"] not in sent and MARK["cloud-c"] in sent, sent[-600:] + r.stderr[-300:])
T.check("SP2 in the recap the private sessions are «sessione locale, 1 turni», their text nowhere; the public one with its summary",
        r.stdout.count("sessione locale, 1 turni") == 2 and MARK["loc-a"] not in r.stdout and MARK["loc-b"] not in r.stdout
        and "Riassunto pubblico" in r.stdout, r.stdout[-800:])

ny = ("import importlib.util as u, sys; s = u.spec_from_file_location('ny', sys.argv[1]); m = u.module_from_spec(s); "
      "s.loader.exec_module(m); m.mark({'session_id': 'SA', 'tmux': 'loc-a'}, sys.argv[2], quiet=True)")
subprocess.run([sys.executable, "-c", ny, str(T.SCRIPTS / "cm-needsyou.py"), "MARCA-NEEDS-YOU il codice"],
               env=dict(BASE, CM_PRIVATE_SESSION="1"), capture_output=True, text=True, timeout=60)
master = [json.loads(p.read_text()) for p in (state / "inbox" / "master").glob("*.json")] if (state / "inbox" / "master").is_dir() else []
nyf = json.loads((state / "needs-you" / "SA.json").read_text()) if (state / "needs-you" / "SA.json").exists() else {}
T.check("SP3 needs-you from a private session: the master's inbox gets no reason (only that the person is needed); the file for the phone keeps it",
        master and all("MARCA-NEEDS-YOU" not in m.get("text", "") for m in master) and "loc-a" in master[-1].get("text", "")
        and nyf.get("reason") == "MARCA-NEEDS-YOU il codice" and nyf.get("private") is True, json.dumps(master, ensure_ascii=False)[:400])

av = ("import importlib.util as u, sys; s = u.spec_from_file_location('av', sys.argv[1]); m = u.module_from_spec(s); s.loader.exec_module(m); "
      "m.waiting = lambda: [{'session': 'loc-a', 'title': 'MARCA-ATTESA domanda privata', 'kind': 'question'}, "
      "{'session': 'cloud-c', 'title': 'domanda pubblica', 'kind': 'question'}]; "
      "m.closed_on = lambda d: []; m.night_queue = lambda: []; m.night_done = lambda d: []; m.extras = lambda d: {}; print(m.evening_text())")
ra = subprocess.run([sys.executable, "-c", av, str(T.SCRIPTS / "cm-avvisi.py")], env=BASE, capture_output=True, text=True, timeout=60)
T.check("SP4 the 20:00 recap on Telegram: a waiting item of a private session without its text, the public one with it",
        "MARCA-ATTESA" not in ra.stdout and "domanda pubblica" in ra.stdout and "sessione locale" in ra.stdout, ra.stdout[-500:] + ra.stderr[-300:])

ri = ("import importlib.util as u, sys, json; s = u.spec_from_file_location('ri', sys.argv[1]); m = u.module_from_spec(s); s.loader.exec_module(m); "
      "rows = [json.loads(l) for l in open(sys.argv[2])]; S = m.sessions_from(rows); print(json.dumps({k: m.eligible(v, live=set())[1] for k, v in S.items()}))")
rr = subprocess.run([sys.executable, "-c", ri, str(T.SCRIPTS / "cm-riassunto.py"), str(state / "ledger.jsonl")], env=BASE, capture_output=True, text=True, timeout=60)
try:
    why = json.loads(rr.stdout.strip().splitlines()[-1])
except (ValueError, IndexError):
    why = {}
T.check("SP5 the end-of-session summary (claude -p) skips a private session", why.get("SA") == "private" and why.get("SB") == "private" and why.get("SC") != "private",
        rr.stdout[-300:] + rr.stderr[-300:])

n_before = len(args_log.read_text().splitlines()) if args_log.exists() else 0
an = ("import importlib.util as u, sys, types; s = u.spec_from_file_location('an', sys.argv[1]); m = u.module_from_spec(s); s.loader.exec_module(m); "
      "ui = types.SimpleNamespace(question_gist=lambda q, mx: ''); print(repr(m.synth_question(sys.argv[2], ui)))")
q = "MARCA-DOMANDA " + "parola " * 40
ra1 = subprocess.run([sys.executable, "-c", an, str(T.SCRIPTS / "cm-answer.py"), q], env=dict(BASE, CM_PRIVATE_SESSION="1"), capture_output=True, text=True, timeout=60)
n_priv = len(args_log.read_text().splitlines()) if args_log.exists() else 0
ra2 = subprocess.run([sys.executable, "-c", an, str(T.SCRIPTS / "cm-answer.py"), q], env=BASE, capture_output=True, text=True, timeout=60)
n_pub = len(args_log.read_text().splitlines()) if args_log.exists() else 0
T.check("SP6 the synthesis of a long question (claude -p) does not start from a private session; from a public one it does",
        n_priv == n_before and n_pub == n_priv + 1 and "MARCA-DOMANDA" in args_log.read_text().splitlines()[-1], f"{n_before} {n_priv} {n_pub} {ra1.stderr[-200:]} {ra2.stderr[-200:]}")

tg = ("import importlib.util as u, sys, json; s = u.spec_from_file_location('rl', sys.argv[1]); m = u.module_from_spec(s); s.loader.exec_module(m); "
      "print(json.dumps([m.tg_body({'session': 'loc-a', 'body': 'MARCA-EVENTO-PRIVATO'}), m.tg_body({'session': 'cloud-c', 'body': 'evento pubblico'})]))")
rt = subprocess.run([sys.executable, "-c", tg, str(T.SCRIPTS / "cm-relay.py")], env=BASE, capture_output=True, text=True, timeout=60)
try:
    tgb = json.loads(rt.stdout.strip().splitlines()[-1])
except (ValueError, IndexError):
    tgb = []
T.check("SP8 the relay's Telegram fallback (bus down or no device reading): an event of a private session without its text, a public one with it",
        len(tgb) == 2 and "MARCA" not in tgb[0] and "sessione locale" in tgb[0] and tgb[1] == "evento pubblico", rt.stdout[-300:] + rt.stderr[-300:])

FAKE = T.ROOT / "tests" / "lib" / "fake-claude.sh"
alog = tmp / "launch.log"
with T.PrivateTmux() as tm:
    env7 = dict(BASE, CM_TMUX_ARGS=tm.env["CM_TMUX_ARGS"], CM_CLAUDE_BIN=str(FAKE), FAKE_CLAUDE_ARGS_LOG=str(alog),
                FAKE_CLAUDE_ECHO_ENV="CM_PRIVATE_SESSION,ANTHROPIC_BASE_URL", CM_LAUNCH_NO_TTY="1", CM_PROC_SCAN_PIDS="")
    r7 = subprocess.run([str(T.SCRIPTS / "cm-launch.sh"), str(dirs["loc-a"]), "--profile", "locale", "--no-window", "--force"],
                        capture_output=True, text=True, env=env7, timeout=120)
    for _ in range(50):
        if alog.is_file() and alog.read_text().strip():
            break
        time.sleep(0.1)
line7 = alog.read_text().strip().splitlines()[-1] if alog.is_file() and alog.read_text().strip() else ""
T.check("SP7 cm-launch.sh with a profile private: true puts CM_PRIVATE_SESSION=1 in the session's environment",
        r7.returncode == 0 and "ENV CM_PRIVATE_SESSION=1" in line7 and "--model qwen-locale" in line7, f"rc {r7.returncode} {r7.stderr[-300:]} | {line7}")
T.finish()
