#!/usr/bin/env python3
"""Chiusure piu' rapide dall'app (02/12/2026, sup-chiusure-rapide-02-12; contratto 1.170).

Il maintainer alle 17:49: un tasto di chiusura rapida «che invii immediatamente il segnale di chiusura al terminale»; alle 17:50:
«In generale dobbiamo abbreviare i tempi di chiusura, possibilmente anche in quella col salvataggio».

CR1 una sessione su win con «Salva e chiudi»: si chiude alla fine del turno di salvataggio (la voce turn_duration dopo la
    richiesta, nella copia del transcript), non alla scadenza; il record non dice «salvataggio scaduto»
CR2 il guardiano delle chiusure porta qui il transcript della sessione su win, rilegge l'host e la chiude, senza aspettare
    il sondatore; una richiesta vecchia di ore gia' risposta non vale come fine del turno
CR3 una sessione di qui si chiude appena il ledger ha lo stop del turno di salvataggio, anche se lo stato pubblicato la dice
    ancora al lavoro (prima close_tick partiva solo dopo la push); un prompt dall'app arrivato dopo lo stop la tiene aperta
CR4 il demone avvia il guardiano; senza chiusure armate il guardiano non chiama niente
CR5 niente turno del modello quando non c'e' niente da salvare: nessun prompt nella conversazione, l'ultimo turno finito
    registrando un passaggio di consegne, l'ultimo turno gia' risposta a una richiesta di chiusura; con lavoro dopo il
    passaggio di consegne la richiesta parte come prima; lo stesso per `supervisor close` dal PC
CR6 when immediate: Esc al turno in corso, il sottofondo fermato, chiusa subito senza passaggio di consegne, anche al
    lavoro; su win con --force; non viva: resta col motivo; close_preview dice i modi; un modo sconosciuto li elenca
CR7 la push dopo una chiusura parte senza l'attesa di debounce (origine close)
CR8 `relay closes`: le chiusure dall'app fase per fase (comando, richiesta, turno, attesa, pubblicazione), dal ledger e da
    relay.log; il ledger della chiusura porta i suoi tempi
CR9 il tetto del passaggio di consegne viene da close.save_timeout_s (lo stesso di `supervisor close`), 180 s senza
CR10 contratto 1.170 in details/relay.md, le fixture del contratto (…0842 con modes, …1700, …1701: quello che il codice
     risponde, in inglese) e i messaggi it/en
CR11 una chiusura di prima della 1.170 com'e' davvero nel ledger (il watch-cmd di close ha name e session_id vuoti): le
     fasi si ritrovano dal testo della risposta, che comincia col nome della sessione
"""
import datetime
import importlib.util
import io
import json
import os
import re
import sys
import time
import traceback
from contextlib import redirect_stdout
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
  hosts) echo "letto" ;;
esac
""")
fake_cm.chmod(0o755)
for k in ("TMUX", "TMUX_PANE", "CLAUDECODE"):
    os.environ.pop(k, None)
os.environ.update({"HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg), "CM_RELAY_CM": str(fake_cm),
                   "CM_CLOSESAVE_CM": str(fake_cm)})
IT = json.loads((T.ROOT / "supervisor/messages/it.json").read_text())
EN = json.loads((T.ROOT / "supervisor/messages/en.json").read_text())


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_") + "_cr", T.SCRIPTS / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


RL = load("cm-relay")
PUSHES = []
RL.push_async = lambda origin="cmd", *a, **k: PUSHES.append(origin)
RL.git_dirty = lambda cwd: (0, [])
HO = load("cm-handoff")


def attempt(fn):
    """(valore, errore): sul codice di prima le funzioni nuove mancano, e il test deve dirlo, non fermarsi."""
    try:
        return fn(), ""
    except Exception:   # noqa: BLE001
        return None, traceback.format_exc(limit=3)[-600:]


def row(status="idle", waiting=False, sid="S-A"):
    return {"pid": 5, "name": "alfa", "tmux": "alfa", "cwd": str(alfa), "status": status, "waiting": waiting,
            "session_id": sid, "account": "personale", "attached": False, "started_at": 1789200000000}


COPY = state / "hosts" / "transcripts" / "win-S-W.jsonl"


def wrow(status="idle"):
    return {"pid": 77, "name": "win:app", "tmux": "", "host": "win", "remote_name": "app", "cwd": "D:/w/app", "status": status,
            "waiting": False, "session_id": "S-W", "account": "personale", "attached": None, "transcript": str(COPY)}


def iso(t):
    return datetime.datetime.fromtimestamp(t).isoformat(timespec="seconds")   # come il ledger vero: ora locale


def z(t):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def ledger(event, t=None, **kw):
    with open(state / "ledger.jsonl", "a") as f:
        f.write(json.dumps(dict({"ts": iso(t or time.time()), "event": event}, **kw)) + "\n")


def e_user(text, t, meta=False):
    d = {"type": "user", "message": {"role": "user", "content": text}, "timestamp": z(t), "uuid": f"u{t}"}
    if meta:
        d["isMeta"] = True
    return d


def e_text(text, t):
    return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}], "stop_reason": "end_turn"},
            "timestamp": z(t), "uuid": f"a{t}"}


def e_bash(cmd, t, tid):
    return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "tool_use", "id": tid, "name": "Bash", "input": {"command": cmd}}],
                                             "stop_reason": "tool_use"}, "timestamp": z(t), "uuid": f"b{t}"}


def e_result(tid, t):
    return {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tid, "content": "ok"}]},
            "timestamp": z(t), "uuid": f"r{t}"}


def e_end(t, ms=4000):
    return {"type": "system", "subtype": "turn_duration", "durationMs": ms, "timestamp": z(t), "uuid": f"d{t}"}


def cross(text):
    return f'Another Claude session sent a message:\n<cross-session-message from="uds:" from-name="supervisor" from-mode="bypass">\n{text}\n</cross-session-message>'


def write_jsonl(p, entries, append=False):
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a" if append else "w") as f:
        for e in entries:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")


def local_transcript(sid="S-A"):
    slug = re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(str(alfa)))
    return home / ".claude" / "projects" / slug / f"{sid}.jsonl"


def log():
    return calls.read_text().splitlines() if calls.exists() else []


def reset():
    calls.write_text("")
    PUSHES.clear()
    for d in ("closed", "closing"):
        for f in (state / d).glob("*.json") if (state / d).is_dir() else []:
            f.unlink()
    RL.close_armed_path().unlink(missing_ok=True)
    (state / "ledger.jsonl").unlink(missing_ok=True)
    (rdir / "last-state.json").unlink(missing_ok=True)
    (rdir / "awaiting.json").unlink(missing_ok=True)
    HO.pointer(str(alfa)).unlink(missing_ok=True)
    COPY.unlink(missing_ok=True)
    local_transcript().unlink(missing_ok=True)
    for k in ("_CLOSE_SYNCED", "_CLOSE_TRIED"):
        if isinstance(getattr(RL, k, None), dict):
            getattr(RL, k).clear()


def closed_rec(name="alfa"):
    p = state / "closed" / f"{re.sub(r'[^A-Za-z0-9_.:-]', '_', name)}.json"
    return json.loads(p.read_text()) if p.exists() else {}


SAVE = IT["close.save_prompt"]
FORCE = IT["relay.close_force_handoff"]


# ------------------------------------------------------------------ CR1
reset()
alive.write_text(json.dumps([wrow()]))
old = time.time() - 3600
write_jsonl(COPY, [e_user("lavora", old), e_text("Fatto.", old + 20), e_end(old + 21)])
ok1, t1 = RL.execute({"op": "close", "arg": "win:app", "save": True, "by": "phone"})[:2]
a1 = dict(RL.close_armed().get("win:app") or {})
now1 = time.time()
write_jsonl(COPY, [e_user(cross(SAVE), now1 + 1, meta=True), e_text("niente da salvare", now1 + 5), e_end(now1 + 6, 6193)], append=True)
_, err1 = attempt(lambda: RL.close_tick(now1 + 10))
rec1 = closed_rec("win:app")
T.check("CR1 a session on win with «Salva e chiudi» closes at the end of the saving turn (turn_duration after the request in its copy), not at the deadline",
        ok1 and a1.get("mode") == "save" and any(c.startswith("talk win:app ") for c in log()) and "close win:app --subito" in log(),
        f"{t1} {a1} {log()} {err1}")
T.check("CR1 its record is not «salvataggio scaduto»: the session answered in time", rec1 and not rec1.get("reason"), str(rec1))

# ------------------------------------------------------------------ CR2


class FakeHosts:
    def __init__(self):
        self.synced, self.reply = [], []

    def sync_transcript(self, host, session, sid=""):
        self.synced.append((host, session, sid))
        if self.reply:
            write_jsonl(COPY, self.reply, append=True)
            self.reply = []
        return COPY

    def mirror_path(self, host, sid):
        return COPY


reset()
FH = FakeHosts()
RL._hosts_mod = lambda: FH
alive.write_text(json.dumps([wrow()]))
t2 = time.time() - 7200   # una richiesta di chiusura di due ore fa, gia' risposta: non vale per questa
write_jsonl(COPY, [e_user(cross(SAVE), t2, meta=True), e_text("niente da salvare", t2 + 4), e_end(t2 + 5),
                   e_user("lavora ancora", t2 + 60), e_text("Fatto.", t2 + 90), e_end(t2 + 91)])
RL.execute({"op": "close", "arg": "win:app", "save": True, "by": "phone"})
calls.write_text("")
_, err2a = attempt(lambda: RL.close_watch_tick(time.time() + 1))
early = [c for c in log() if c.startswith("close ")]
now2 = time.time()
FH.reply = [e_user(cross(SAVE), now2, meta=True), e_text("niente da salvare", now2 + 3), e_end(now2 + 4)]
_, err2 = attempt(lambda: RL.close_watch_tick(time.time() + RL.CLOSE_REMOTE_SYNC_S + 2))
T.check("CR2 an old closing request already answered does not count as the end of this turn", not early and not err2a, f"{early} {err2a}")
T.check("CR2 the close watcher copies the transcript of the session on win, reads the host again and closes it, without waiting for the poller",
        ("win", "app", "S-W") in FH.synced and "hosts poll win --force" in log() and "close win:app --subito" in log(),
        f"{FH.synced} {log()} {err2}")

# ------------------------------------------------------------------ CR3
reset()
alive.write_text(json.dumps([row()]))
RL.execute({"op": "close", "arg": "alfa", "save": True, "by": "phone"})
a3 = dict(RL.close_armed().get("alfa") or {})
(rdir / "last-state.json").write_text(json.dumps({"state": {"sessions": [{"name": "alfa", "state": "busy"}]}}))
f3 = alfa / "docs" / "handoff-2026-12-02.md"
f3.parent.mkdir(exist_ok=True)
f3.write_text("# Passaggio di consegne\n")
HO.pointer(str(alfa)).parent.mkdir(parents=True, exist_ok=True)
HO.pointer(str(alfa)).write_text(json.dumps({"path": str(f3), "at": int(time.time()) + 1, "cwd": str(alfa)}))
ledger("stop", time.time() + 2, session_id="S-A", cwd=str(alfa))
calls.write_text("")
_, err3 = attempt(lambda: RL.close_watch_tick(time.time() + 3))
rec3 = closed_rec()
T.check("CR3 a session of here closes as soon as the ledger has the stop of the saving turn, though the published state still says busy",
        a3.get("mode") == "save" and "close alfa --subito" in log() and rec3.get("handoff") is True and rec3.get("handoff_file") == str(f3),
        f"{a3} {log()} {rec3} {err3}")
reset()
alive.write_text(json.dumps([row()]))
RL.execute({"op": "close", "arg": "alfa", "save": True, "by": "phone"})
ledger("stop", time.time() + 2, session_id="S-A", cwd=str(alfa))
(rdir / "awaiting.json").write_text(json.dumps({"alfa": int(time.time()) + 3}))   # un prompt dall'app dopo lo stop
calls.write_text("")
_, err3b = attempt(lambda: RL.close_watch_tick(time.time() + 4))
T.check("CR3 a prompt from the app that came after the stop keeps it open (fresh check, not the published state)",
        not err3b and not any(c.startswith("close ") for c in log()) and "alfa" in RL.close_armed(), f"{log()} {err3b}")

# ------------------------------------------------------------------ CR4
reset()
calls.write_text("")
_, err4 = attempt(lambda: RL.close_watch_tick())
src = T.relay_src()
T.check("CR4 the relay's daemon starts the close watcher next to the push worker", "class CloseWatcher" in src and "CloseWatcher().start()" in src, "")
T.check("CR4 with nothing armed the watcher calls nothing", not err4 and log() == [], f"{log()} {err4}")

# ------------------------------------------------------------------ CR5
reset()
alive.write_text(json.dumps([row()]))
write_jsonl(local_transcript(), [{"type": "system", "subtype": "init", "timestamp": z(time.time() - 60)}])
ok5a, t5a = RL.execute({"op": "close", "arg": "alfa", "save": True, "by": "phone"})[:2]
rec5a = closed_rec()
T.check("CR5 no prompt in the conversation: closed at once, no request; closed without handoff and with no reason",
        ok5a and "close alfa --subito" in log() and not any(c.startswith("talk ") for c in log()) and rec5a and rec5a.get("handoff") is False
        and not rec5a.get("reason"), f"{t5a} {log()} {rec5a}")
reset()
alive.write_text(json.dumps([row()]))
f5 = alfa / "docs" / "handoff-2026-12-02-1700.md"
f5.parent.mkdir(exist_ok=True)
t5 = time.time() - 300
f5.write_text("# Passaggio di consegne\n")
os.utime(f5, (t5 + 30, t5 + 30))
turn_b = [e_user("chiudi il lavoro e scrivi il passaggio di consegne", t5), e_bash("git commit -m x", t5 + 10, "t1"), e_result("t1", t5 + 11),
          e_bash(f"supervisor handoff --written {f5}", t5 + 30, "t2"), e_result("t2", t5 + 31), e_text("Fatto: passaggio scritto.", t5 + 35), e_end(t5 + 36)]
write_jsonl(local_transcript(), turn_b)
ok5b, t5b = RL.execute({"op": "close", "arg": "alfa", "save": True, "by": "phone"})[:2]
rec5b = closed_rec()
T.check("CR5 the last turn ended registering a handoff: closed at once, no request; the record has the handoff and its file",
        ok5b and "close alfa --subito" in log() and not any(c.startswith("talk ") for c in log()) and rec5b.get("handoff") is True
        and rec5b.get("handoff_file") == str(f5), f"{t5b} {log()} {rec5b}")
reset()
alive.write_text(json.dumps([row()]))
t5c = time.time() - 120
write_jsonl(local_transcript(), [e_user("lavora", t5c - 600), e_text("Fatto.", t5c - 500), e_end(t5c - 499),
                                  e_user(cross(SAVE), t5c, meta=True), e_text("niente da salvare", t5c + 4), e_end(t5c + 5)])
ok5c, _ = RL.execute({"op": "close", "arg": "alfa", "save": True, "by": "phone"})[:2]
T.check("CR5 the last turn already answered a closing request: closed at once, no new request",
        ok5c and "close alfa --subito" in log() and not any(c.startswith("talk ") for c in log()), str(log()))
reset()
alive.write_text(json.dumps([row()]))
f5.write_text("# Passaggio di consegne\n")
write_jsonl(local_transcript(), turn_b + [e_user("ancora una cosa", t5 + 100), e_text("Fatto anche questo.", t5 + 130), e_end(t5 + 131)])
RL.execute({"op": "close", "arg": "alfa", "save": True, "by": "phone"})
T.check("CR5 work after the handoff: the request goes as before and the closing is armed «save»",
        any(c.startswith("talk alfa ") for c in log()) and (RL.close_armed().get("alfa") or {}).get("mode") == "save"
        and not any(c.startswith("close ") for c in log()), str(log()))
reset()
alive.write_text(json.dumps([row()]))
f5.write_text("# Passaggio di consegne\n")
os.utime(f5, (t5 + 30, t5 + 30))
write_jsonl(local_transcript(), turn_b)
import subprocess  # noqa: E402
r5 = subprocess.run([sys.executable, str(T.SCRIPTS / "cm-closesave.py"), "save", "alfa", "--line"], capture_output=True, text=True,
                    env=dict(os.environ, CM_CLOSE_SAVE_TIMEOUT_S="20"), timeout=60)
T.check("CR5 `supervisor close` from the PC on the same session asks nothing and says the handoff is there",
        r5.returncode == 0 and not any(c.startswith("talk ") for c in log()) and str(f5) in r5.stdout, r5.stdout + r5.stderr + str(log()))

# ------------------------------------------------------------------ CR6
reset()
alive.write_text(json.dumps([row("busy")]))
ok6, t6 = RL.execute({"op": "close", "arg": "alfa", "when": "immediate", "by": "phone"})[:2]
rec6 = closed_rec()
led6 = [json.loads(x) for x in (state / "ledger.jsonl").read_text().splitlines()] if (state / "ledger.jsonl").exists() else []
T.check("CR6 when immediate on a working session: Esc to the turn, then closed at once with --subito, no request, no handoff",
        ok6 and any(c.startswith("interrupt alfa") for c in log()) and "close alfa --subito --question" in log() and not any(c.startswith("talk ") for c in log())
        and rec6 and not rec6.get("handoff"), f"{t6} {log()} {rec6}")
T.check("CR6 the ledger says the closing was immediate", any(x.get("event") == "closed-from-app" and x.get("armed") == "immediate" for x in led6), str(led6))
reset()
alive.write_text(json.dumps([row("idle", waiting=True)]))
ok6b, _ = RL.execute({"op": "close", "arg": "alfa", "when": "immediate", "by": "phone"})[:2]
T.check("CR6 on a session waiting on a question: closed at once (no Esc: interrupt does not send it to a dialog, the closing ends it)",
        ok6b and not any(c.startswith("interrupt ") for c in log()) and "close alfa --subito --question" in log(), str(log()))
reset()
alive.write_text(json.dumps([wrow("busy")]))
ok6c, _ = RL.execute({"op": "close", "arg": "win:app", "when": "immediate", "by": "phone"})[:2]
T.check("CR6 a session on win at work: closed with --force", ok6c and "close win:app --subito --force" in log(), str(log()))
reset()
alive.write_text(json.dumps([]))
ok6d, t6d = RL.execute({"op": "close", "arg": "alfa", "when": "immediate", "by": "phone"})[:2]
T.check("CR6 a session that is not running stays, with its reason", not ok6d and "alfa" in t6d and not any(c.startswith("close ") for c in log()), t6d)
ok6e, t6e = RL.execute({"op": "close", "arg": "alfa", "when": "dopo", "by": "phone"})[:2]
alive.write_text(json.dumps([row()]))
okp, tp = RL.execute({"op": "close_preview", "arg": "alfa"})[:2]
modes = (json.loads(tp) if okp else {}).get("modes")
T.check("CR6 an unknown mode lists the valid ones, immediate among them; close_preview says the modes this relay takes",
        not ok6e and "immediate" in t6e and modes == ["now", "after", "force", "immediate"], f"{t6e} {tp}")

# ------------------------------------------------------------------ CR7
reset()
alive.write_text(json.dumps([row()]))
RL.execute({"op": "close", "arg": "alfa", "save": False, "by": "phone"})
now7 = time.time()
w7, err7 = attempt(lambda: (RL.push_wait(now7, now7 - 0.5, now7 - 0.5, {"close"}, 2.0), RL.push_wait(now7, now7 - 0.5, now7 - 0.5, {"cmd"}, 2.0)))
T.check("CR7 after a closing the push is asked with origin close, and the worker does not wait the debounce for it (it does for others)",
        "close" in PUSHES and w7 == (False, True), f"{PUSHES} {w7} {err7}")

# ------------------------------------------------------------------ CR8
reset()
base = time.time() - 4000
for line in [
    {"ts": iso(base), "event": "watch-cmd", "op": "close", "name": "alfa", "by": "phone", "ok": True, "text": "alfa: scrive il passaggio di consegne se serve", "session_id": "S-A"},
    {"ts": iso(base + 2), "event": "prompt", "session_id": "S-A", "cwd": str(alfa)},
    {"ts": iso(base + 40), "event": "stop", "session_id": "S-A", "cwd": str(alfa)},
    {"ts": iso(base + 52), "event": "closed-from-app", "session": "alfa", "session_id": "S-A", "by": "phone", "armed": "save"},
    {"ts": iso(base + 1000), "event": "watch-cmd", "op": "close", "name": "win:app", "by": "phone", "ok": True, "text": "win:app: scrive il passaggio di consegne se serve", "session_id": "S-W"},
    {"ts": iso(base + 1184), "event": "closed-from-app", "session": "win:app", "session_id": "S-W", "by": "phone", "armed": "save"},
]:
    with open(state / "ledger.jsonl", "a") as f:
        f.write(json.dumps(line) + "\n")
RL.log_path().parent.mkdir(parents=True, exist_ok=True)
RL.log_path().write_text(f"{RL._stamp(base + 58)} push: 3 sessioni, 1 eventi · origine close · attesa 0,1 s · lock 0,0 s · raccolta 4,0 s · pubblicazione 0,8 s"
                         f" · contorno 0,2 s · ts→put 4,1 s · cpu 1,0+0,5 s\n")
buf = io.StringIO()
with redirect_stdout(buf):
    rc8, err8 = attempt(lambda: RL.main(["closes", "--days", "1", "--json"]))
try:
    rep8 = json.loads(buf.getvalue() or "[]")
except ValueError:
    rep8 = []
a8 = next((x for x in rep8 if x.get("session") == "alfa"), {})
w8 = next((x for x in rep8 if x.get("session") == "win:app"), {})
T.check("CR8 `relay closes --json`: a closing of here phase by phase — command→request 2 s, turn 38 s, wait 12 s, total 52 s, published 6 s later",
        rc8 == 0 and a8.get("mode") == "save" and (a8.get("asked_s"), a8.get("turn_s"), a8.get("wait_s"), a8.get("total_s"), a8.get("push_s")) == (2, 38, 12, 52, 6),
        f"{buf.getvalue()[:400]} {err8}")
T.check("CR8 a closing on win before this release: no turn in the ledger, the total says 184 s", w8.get("total_s") == 184 and w8.get("turn_s") is None, str(w8))
buf2 = io.StringIO()
with redirect_stdout(buf2):
    attempt(lambda: RL.main(["closes", "--days", "1"]))
T.check("CR8 the text report has one line per closing and the medians by mode", "alfa" in buf2.getvalue() and "mediana" in buf2.getvalue(), buf2.getvalue()[:400])
# CR11 (02/12 sera, le misure del Chromebook: 17 chiusure di prima tutte senza fasi): la riga watch-cmd vera di un close ha
# name e session_id vuoti, perche' la sessione sta in `arg`, non in `session`; la si ritrova dal testo della risposta, che
# comincia col nome; «alfa-due» non e' «alfa»
reset()
base = time.time() - 3000
for line in [
    {"ts": iso(base), "event": "watch-cmd", "session_id": "", "cwd": "", "account": "", "pid": 7, "op": "close", "name": "", "by": "phone-pixel8", "ok": True,
     "text": "alfa: scrive il passaggio di consegne se serve, poi si chiude (al più 180 s)"},
    {"ts": iso(base + 2), "event": "prompt", "session_id": "S-A", "cwd": str(alfa)},
    {"ts": iso(base + 10), "event": "watch-cmd", "session_id": "", "cwd": "", "account": "", "pid": 7, "op": "close", "name": "", "by": "phone-pixel8", "ok": True,
     "text": "alfa-due: scrive il passaggio di consegne se serve, poi si chiude (al più 180 s)"},
    {"ts": iso(base + 30), "event": "stop", "session_id": "S-A", "cwd": str(alfa)},
    {"ts": iso(base + 41), "event": "closed-from-app", "session": "alfa", "session_id": "S-A", "by": "phone-pixel8", "armed": "save"},
    {"ts": iso(base + 500), "event": "watch-cmd", "session_id": "", "cwd": "", "account": "", "pid": 7, "op": "close", "name": "", "by": "phone-pixel8", "ok": True,
     "text": "win:app: scrive il passaggio di consegne se serve, poi si chiude (al più 180 s)"},
    {"ts": iso(base + 684), "event": "closed-from-app", "session": "win:app", "session_id": "S-W", "by": "phone-pixel8", "armed": "save"},
]:
    with open(state / "ledger.jsonl", "a") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")
buf11 = io.StringIO()
with redirect_stdout(buf11):
    rc11, err11 = attempt(lambda: RL.main(["closes", "--days", "1", "--json"]))
try:
    rep11 = json.loads(buf11.getvalue() or "[]")
except ValueError:
    rep11 = []
a11 = next((x for x in rep11 if x.get("session") == "alfa"), {})
w11 = next((x for x in rep11 if x.get("session") == "win:app"), {})
T.check("CR11 a closing from before 1.170 as the ledger really has it (watch-cmd of close with name and session_id empty, the session in the answer's text): its phases — 2 s, turn 28 s, wait 11 s, total 41 s; «alfa-due» is not «alfa»; on win the total",
        rc11 == 0 and (a11.get("asked_s"), a11.get("turn_s"), a11.get("wait_s"), a11.get("total_s")) == (2, 28, 11, 41) and w11.get("total_s") == 184,
        f"{a11} {w11} {err11}")
reset()
alive.write_text(json.dumps([row()]))
RL.execute({"op": "close", "arg": "alfa", "save": True, "by": "phone"})
ledger("stop", time.time() + 2, session_id="S-A", cwd=str(alfa))
attempt(lambda: RL.close_tick(time.time() + 3))
led8 = [json.loads(x) for x in (state / "ledger.jsonl").read_text().splitlines()]
c8 = next((x for x in led8 if x.get("event") == "closed-from-app"), {})
T.check("CR8 the closing's ledger row carries its times: command, request, end of the turn, whether late",
        c8.get("cmd_at") and c8.get("asked_at") and c8.get("ended_at") and c8.get("late") is False, str(c8))

# ------------------------------------------------------------------ CR9
reset()
alive.write_text(json.dumps([row()]))
RL.CFG["close"] = {"save_timeout_s": 90}
ok9, t9 = RL.execute({"op": "close", "arg": "alfa", "save": True, "by": "phone"})[:2]
a9 = RL.close_armed().get("alfa") or {}
RL.CFG.pop("close", None)
reset()
alive.write_text(json.dumps([row()]))
RL.execute({"op": "close", "arg": "alfa", "save": True, "by": "phone"})
a9b = RL.close_armed().get("alfa") or {}
T.check("CR9 the handoff's longest time comes from close.save_timeout_s (90 here), said in the answer; 180 s without the key",
        a9.get("deadline") and a9["deadline"] - a9["at"] == 90 and "90" in t9 and a9b.get("deadline") and a9b["deadline"] - a9b["at"] == 180, f"{a9} {t9} {a9b}")

# ------------------------------------------------------------------ CR10
md = (T.ROOT / "details" / "relay.md").read_text(encoding="utf-8")
part = md.split("Contract 1.170", 1)[-1] if "Contract 1.170" in md else ""
T.check("CR10 contract 1.170 in details/relay.md: when immediate, close_preview modes, the end of turn on win, the ledger times",
        "`immediate`" in part and "`modes`" in part and "turn_duration" in part, "")
FX = json.loads((T.ROOT / "tests" / "fixtures" / "relay" / "cmd-result-sample.json").read_text(encoding="utf-8"))
fxr, fxc = {r["id"]: r for r in FX["result"]}, {c["id"]: c for c in FX["cmd"]}
reset()
RL.CFG["language"] = "en"
alive.write_text(json.dumps([dict(row("busy"), name="atlas-shop", tmux="atlas-shop")]))
ids10 = ("6f1c2d3e-1700-4000-8000-000000001700", "6f1c2d3e-1701-4000-8000-000000001701")
got10, err10 = attempt(lambda: [list(RL.execute(fxc[i])[:2]) for i in ids10])
RL.CFG["language"] = "it"
prev10 = json.loads(fxr["6f1c2d3e-0842-4000-8000-000000000842"]["text"])
T.check("CR10 the contract's samples (cmd-result-sample …1700 closed at once, …1701 not running) are what the code answers, in English; …0842 close_preview has modes",
        got10 == [[fxr[i]["ok"], fxr[i]["text"]] for i in ids10] and prev10.get("modes") == ["now", "after", "force", "immediate"],
        f"{got10} {err10}")
keys = ("relay.cmd_close_now", "relay.cmd_close_nothing", "relay.cmd_close_handoff_there")
T.check("CR10 the new messages in it and en, and the unknown-mode one lists immediate",
        all(k in IT and k in EN for k in keys) and "immediate" in IT["relay.cmd_close_bad_when"] and "immediate" in EN["relay.cmd_close_bad_when"],
        str([k for k in keys if k not in IT or k not in EN]))

T.finish()
