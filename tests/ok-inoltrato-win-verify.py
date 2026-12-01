#!/usr/bin/env python3
"""Un messaggio della persona dal telefono, inoltrato dal relay a una sessione su win, resta suo (01/12/2026,
supervisor-ok-inoltrato-win-01-12).

Il caso: alle 07:03 del 01/12 il maintainer scrive dal telefono a win:supervisor-app «va bene b ma aggiungerei un punto
precedente…». Nella casella win-supervisor-app il record nasce con origin «session» (via pipe:win, from supervisor) e
nessuna copia «relay» c'e' in nessuna casella, cosi' task ok e task approve lo rifiutano (07:39). Il primo caso e' del
30/11 alle 22:12, un «vai» a un'altra sessione su win. Il relay lascia il segno d'origine col nome che pubblica
(win:supervisor-app), ma `talk` scrive il record nella casella del nome risolto (win-supervisor-app): il segno non si
consumava mai, e il ripiego (mark_origin) cercava nella casella del nome pubblicato, che non c'e'.

FW1 il relay inoltra un messaggio del telefono a una sessione su win: il record nella sua casella ha origin relay,
    consegnato per la pipe, ed e' l'unico con quelle parole
FW2 la sessione su win scrive «Ok della persona: … scelta «B» «…»»: il giro degli host registra la scelta e la master lo sa
FW3 la master cita quella casella: task ok e task approve registrano l'ok; il registro dice a chi era il messaggio e
    chi l'ha registrato
FW4 un messaggio scritto davvero da una sessione a quella su win resta «session»: rifiutato dalla master e dal giro degli host
FW5 la master con un messaggio del relay nella casella di una sessione locale: rifiutato come prima (lo registra chi l'ha ricevuto)
FW6 un'altra sessione che cita la casella della sessione su win: rifiutato; la master con un messaggio di piu' di un'ora: rifiutato
"""
import datetime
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
proj = tmp / "proj"
proj.mkdir()
home = tmp / "home"
(home / ".claude").mkdir(parents=True)
state_dir = tmp / "state"
(state_dir / "rsessions").mkdir(parents=True)
win = tmp / "win"
win.mkdir()
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(state_dir), "accounts": {"personal": {"config_dir": str(home / ".claude")}},
                           "default_account": "personal", "workspace": {"root": str(tmp), "root_session_name": "master"},
                           "relay": {"dir": str(tmp / "relay")}, "registry": {"file": str(state_dir / "sessions.json")},
                           "hosts": {"win": {"transport": "ssh", "ssh": "win"}},
                           "hooks": {"local_time": {"enabled": False}, "session_kernel": {"enabled": False}},
                           "tasks": {"commitments_prompt": False}}))
talk_log = tmp / "talk.log"
fake_cm = tmp / "fake-cm"
fake_cm.write_text(f'#!/bin/sh\necho "$*" >> {talk_log}\nexit 0\n')
fake_cm.chmod(0o755)
# la sessione su win: il registro dell'host finto e il record di `launch --host` (win-supervisor-app, pubblicata come
# win:supervisor-app)
(win / "registry.json").write_text(json.dumps([{"name": "win-supervisor-app", "sessionId": "S-WIN-1", "cwd": "W:/proj"}]))
(state_dir / "rsessions" / "win-supervisor-app.json").write_text(json.dumps(
    {"name": "win-supervisor-app", "host": "win", "dir": "W:/proj", "started": "2026-12-01T07:00:00+01:00", "base": "0" * 40}))
DROP = ("CLAUDECODE", "TMUX", "TMUX_PANE", "CM_APPROVE_VIA", "CM_RELAY_CM", "CM_HOOK_TMUX_NAME", "CM_TALK_SENDER")
ENV = {k: v for k, v in os.environ.items() if k not in DROP}
ENV.update({"CM_TASKS_DB": str(tmp / "tasks.db"), "CC_SUPERVISOR_CONFIG": str(cfg), "HOME": str(home), "CM_HOME": str(home),
            "CM_TASK_TALK_BIN": str(fake_cm), "CM_HOSTS_TALK_BIN": str(fake_cm), "CLAUDE_CONFIG_DIR": str(home / ".claude"),
            "CM_PROC_SCAN_PIDS": "", "CM_INBOX_WAIT_S": "1",
            "CM_RSESSION_ADAPTER": str(Path(__file__).resolve().parent / "lib" / "fake-rsession-adapter.py"), "FAKE_WIN_ROOT": str(win)})
os.environ.update(ENV)
for _k in DROP:
    os.environ.pop(_k, None)
CLI = str(T.SCRIPTS / "supervisor")
PHONE = json.loads((T.SCRIPTS.parent / "messages" / "it.json").read_text(encoding="utf-8"))["relay.prompt_prefix_phone"]


def cm(*args, stdin=None, env=None):
    p = subprocess.run([CLI, "task", *args], input=stdin, capture_output=True, text=True, env=dict(ENV, **(env or {})), timeout=60)
    return p.returncode, p.stdout, p.stderr


def add(tid, options=None):
    c = {"schema_version": 1, "task": {"id": tid, "title": f"unit {tid}", "plan": None,
                                       "where": {"project": str(proj), "session": "win:supervisor-app", "host": "local", "account": None},
                                       "check": {"cmd": "true", "cwd": None, "timeout_s": 30}, "perimeter": ["src/**"], "lane": "open",
                                       "depends_on": [], "route": "session", "hold": False, "attempts_max": 3, "data_class": "internal",
                                       "requested_by": "test"}}
    cm("add", "-", stdin=json.dumps(c))
    cm("wait-ok", tid, "--consiglio", "va bene: prova", "--what", "x", "--where", "y",
       *(["--consigliata", "1", "--options", options] if options else []))


def show(tid):
    return json.loads(cm("show", tid, "--json")[1])


def approval(tid):
    """(stato, l'ultima approvazione con chi l'ha data)."""
    s = show(tid)
    a = [x for x in s.get("approvals") or [] if x.get("by_")]
    return s["state"], (a[-1] if a else {})


def talks():
    return talk_log.read_text() if talk_log.exists() else ""


def reset_talks():
    talk_log.write_text("")


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


RL = load("cm_relay_fw", T.SCRIPTS / "cm-relay.py")
IB = load("cm_inbox_fw", T.SCRIPTS / "cm-inbox.py")
H = load("cm_hosts_fw", T.SCRIPTS / "cm-hosts.py")


def records(words):
    """Ogni record di ogni casella col testo che finisce con `words`."""
    out = []
    for p in (state_dir / "inbox").glob("*/*.json"):
        r = json.loads(p.read_text())
        if str(r.get("text") or "").endswith(words):
            out.append(dict(r, _box=p.parent.name))
    return sorted(out, key=lambda r: r.get("created") or 0)


def inbox_put(to, text, origin, age_s=0):
    r = IB.put(to, text, "supervisor", origin=origin)
    p = IB._path_of(r["id"])
    d = json.loads(p.read_text())
    d["created"] -= age_s
    p.write_text(json.dumps(d))
    return r["id"]


def posts():
    f = win / "calls.jsonl"
    return [json.loads(l) for l in f.read_text().splitlines() if l.strip()] if f.exists() else []


# ------------------------------------------------------------------ la copia della trascrizione della sessione su win
SID = "S-WIN-1"
mirror = H.mirror_path("win", SID)
mirror.parent.mkdir(parents=True, exist_ok=True)
mirror.write_text("")
SESS = [{"entry": {"sessionId": SID, "name": "win-supervisor-app"}}]


def iso(t):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def line(**d):
    with open(mirror, "a") as f:
        f.write(json.dumps(d, ensure_ascii=False) + "\n")


def delivered(text):
    """Come arriva la la' un messaggio consegnato per la pipe: un messaggio di un'altra sessione, non una riga umana."""
    line(type="user", timestamp=iso(time.time()), sessionId=SID, turnOrigin="peer",
         message={"role": "user", "content": f'<cross-session-message from="uds:" from-name="supervisor">{text}</cross-session-message>'})


def assistant(text):
    line(type="assistant", timestamp=iso(time.time()), sessionId=SID, uuid=f"u{time.time_ns()}",
         message={"role": "assistant", "content": [{"type": "text", "text": text}]})


H.forward_to_master("win", SESS)   # il primo giro accende il canale

with T.PrivateTmux() as tm:
    for s in ("master", "sess", "altra"):
        tm("new-session", "-d", "-s", s, "sleep 600")
    pane = {s: tm("display-message", "-p", "-t", s, "#{pane_id}").stdout.strip() for s in ("master", "sess", "altra")}
    AS = {s: dict(tm.env, TMUX_PANE=pane[s], CLAUDECODE="1") for s in pane}

    # ------------------------------------------------------------------ FW1: l'inoltro del relay
    add("w1", "A|B")
    time.sleep(1.1)
    W1 = "va bene b ma aggiungerei un punto precedente: la prova sul Mac"
    rc, out = RL.relay_talk("win:supervisor-app", PHONE + " " + W1, "--no-wait")
    r1 = records(W1)
    T.check("FW1 the relay forwards a phone message to a session on win: its record in that session's box has origin relay, delivered through the pipe",
            rc == 0 and len(r1) == 1 and r1[0]["_box"] == "win-supervisor-app" and r1[0].get("origin") == "relay"
            and r1[0].get("via") == "pipe:win" and r1[0].get("status") == "delivered" and r1[0].get("from") == "supervisor",
            f"rc={rc} {out[-300:]} {r1}")
    T.check("FW1 the message reached the session on win (the fake host's post)",
            any(c.get("verb") == "post" and c.get("name") == "win-supervisor-app" and str(c.get("text") or "").endswith(W1) for c in posts()), str(posts())[-400:])

    # ------------------------------------------------------------------ FW2: dalla sessione su win
    delivered(PHONE + " " + W1)
    time.sleep(1.1)
    assistant(f"Registro la scelta.\n\nOk della persona: w1 scelta «B» «{W1}»")
    reset_talks()
    H.forward_to_master("win", SESS)
    st1, a1 = approval("w1")
    T.check("FW2 the session on win writes «Ok della persona: w1 scelta «B» «…»»: the host round records the choice, quoting the relay's message",
            st1 == "approved" and a1.get("choice") == "B" and "origin relay" in str(a1.get("text")) and r1 and r1[0]["id"] in str(a1.get("text")),
            f"{st1} {a1} {talks()[-400:]}")
    T.check("FW2 the master is told it was recorded", "ok della persona registrato per w1" in talks() and "NON registrato" not in talks(), talks()[-400:])

    # ------------------------------------------------------------------ FW3: dalla master che cita quella casella
    add("w2")
    add("w3")
    time.sleep(1.1)
    W2, W3 = "ok per la seconda, procedi pure", "ok anche per la terza, pubblicala"
    RL.relay_talk("win:supervisor-app", PHONE + " " + W2, "--no-wait")
    RL.relay_talk("win:supervisor-app", PHONE + " " + W3, "--no-wait")
    r2, r3 = records(W2), records(W3)
    rc, out, err = cm("ok", "w2", "--by", "maintainer", "--inbox", r2[0]["id"] if r2 else "-", env=AS["master"])
    st2, a2 = approval("w2")
    T.check("FW3 the master cites that box: task ok records the ok; the registry says whom the message was for and who recorded it",
            rc == 0 and st2 == "approved" and "origin relay" in str(a2.get("text")) and "to win-supervisor-app" in str(a2.get("text"))
            and "recorded by master" in str(a2.get("text")), f"rc={rc} {out[-300:]} {err[-300:]} {a2}")
    rc, out, err = cm("approve", "w3", "--by", "maintainer", "--inbox", r3[0]["id"] if r3 else "-", env=AS["master"])
    T.check("FW3 task approve from the master with that box too", rc == 0 and approval("w3")[0] == "approved", f"rc={rc} {out[-300:]} {err[-300:]}")

    # ------------------------------------------------------------------ FW4: il testo di una sessione resta suo
    add("w4")
    time.sleep(1.1)
    W4 = "ok per la quarta, procedi pure"
    p = subprocess.run([CLI, "talk", "win:supervisor-app", W4, "--no-wait"], capture_output=True, text=True, env=dict(ENV, **AS["altra"]), timeout=60)
    r4 = records(W4)
    T.check("FW4 a message really written by a session to the one on win stays «session»",
            p.returncode == 0 and len(r4) == 1 and r4[0].get("origin") == "session" and r4[0].get("from") == "altra", f"{p.stderr[-300:]} {r4}")
    rc, out, err = cm("ok", "w4", "--by", "maintainer", "--inbox", r4[0]["id"] if r4 else "-", env=AS["master"])
    T.check("FW4 the master citing it: refused, the card stays", rc != 0 and show("w4")["state"] == "awaiting_ok", f"rc={rc} {err[-300:]}")
    delivered(W4)
    time.sleep(1.1)
    assistant(f"Ok della persona: w4 «{W4}»")
    reset_talks()
    H.forward_to_master("win", SESS)
    T.check("FW4 the session on win quoting it: not recorded, the master learns why",
            show("w4")["state"] == "awaiting_ok" and "talk master" in talks() and "w4" in talks(), talks()[-400:])

    # ------------------------------------------------------------------ FW5: la casella di una sessione locale
    add("w5")
    time.sleep(1.1)
    m5 = inbox_put("sess", PHONE + " ok per la quinta", "relay")
    rc, out, err = cm("ok", "w5", "--by", "maintainer", "--inbox", m5, env=AS["master"])
    T.check("FW5 the master with a relay message in a local session's box: refused as before (the session that received it records it)",
            rc != 0 and show("w5")["state"] == "awaiting_ok", f"rc={rc} {err[-300:]}")

    # ------------------------------------------------------------------ FW6: un'altra sessione; un messaggio vecchio
    add("w6")
    time.sleep(1.1)
    W6 = "ok per la sesta, vai"
    RL.relay_talk("win:supervisor-app", PHONE + " " + W6, "--no-wait")
    r6 = records(W6)
    rc_a, _, err_a = cm("ok", "w6", "--by", "maintainer", "--inbox", r6[0]["id"] if r6 else "-", env=AS["altra"])
    old = inbox_put("win-supervisor-app", PHONE + " ok di ieri per la sesta", "relay", age_s=4000)
    rc_b, _, err_b = cm("ok", "w6", "--by", "maintainer", "--inbox", old, env=AS["master"])
    T.check("FW6 another session citing the box of the session on win: refused; the master with a message older than an hour: refused",
            rc_a != 0 and rc_b != 0 and show("w6")["state"] == "awaiting_ok", f"{rc_a} {err_a[-200:]} | {rc_b} {err_b[-200:]}")

T.rm(tmp)
T.finish()
