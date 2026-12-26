#!/usr/bin/env python3
"""Il dispositivo «pc»: i comandi del pannello sul desktop, dall'API locale (26/12/2026, supervisor-etichetta-pc-26-12,
contratto 1.183). Registro temporaneo, talk finto, il relay caricato come modulo.

PC1 il prefisso di un comando con device «pc» e' «Dall'utente via PC», in it e in en, con le stesse istruzioni degli altri
    dispositivi, anche per una sessione su un altro host
PC2 chat, linea del tempo e casella: il messaggio e' della persona, senza prefisso, con origine «panel»; «pc» resta quello
    scritto al terminale (senza prefisso)
PC3 un ok con device «pc» finisce nel registro come «dal PC», da «pc»
PC4 `prova`, `decisione` e gli altri tocchi accettano «pc»; un dispositivo sconosciuto no, come prima
PC5 l'API locale: device «pc» senza `by` → «pc»; senza device tutto resta «web»; un `by` scritto resta
PC6 il contatore della master conta il pannello a parte dalla web app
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
(home / ".claude").mkdir(parents=True)
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(tmp / "state"), "accounts": {"p": {"config_dir": str(home / ".claude")}},
                           "default_account": "p", "workspace": {"root": str(tmp), "root_session_name": "master"}, "relay": {"dir": str(tmp / "relay")}}))
(tmp / "relay").mkdir()
talklog = tmp / "talk.log"
fake = tmp / "fake-cm"
fake.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> {talklog}\nexit 0\n")
fake.chmod(0o755)
ENV = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "TMUX", "TMUX_PANE", "CM_APPROVE_VIA")}
ENV.update({"CM_TASKS_DB": str(tmp / "t.db"), "CC_SUPERVISOR_CONFIG": str(cfg), "HOME": str(home), "CM_HOME": str(home), "CM_TASK_TALK_BIN": str(fake),
            "CM_RELAY_NO_PUSH": "1"})
os.environ.clear()
os.environ.update(ENV)
CLI = str(T.SCRIPTS / "supervisor")


def cm(*a, stdin=None):
    return subprocess.run([CLI, "task", *a], input=stdin, capture_output=True, text=True, env=ENV, timeout=120)


def add(tid, session):
    c = {"schema_version": 1, "task": {"id": tid, "title": f"t {tid}", "plan": "p", "where": {"project": str(tmp), "session": session, "host": "local", "account": None},
                                       "check": {"cmd": "true", "cwd": str(tmp), "timeout_s": 30}, "perimeter": ["x"], "lane": "open", "depends_on": [],
                                       "route": "session", "hold": False, "attempts_max": 3, "data_class": "internal", "requested_by": "test",
                                       "outcome": {"expected": "x", "kind": "custom", "proof": "x"}}}
    assert cm("add", "-", stdin=json.dumps(c)).returncode == 0
    if session:
        cm("start", tid)


sp = importlib.util.spec_from_file_location("cm_relay_pc", T.SCRIPTS / "cm-relay.py")
RL = importlib.util.module_from_spec(sp)
sp.loader.exec_module(RL)
TK, CORE = RL._load("cm-tasks"), RL._load("cm-core")
# l'ok del relay avvisa con run_cm("talk", …), che CM_TASK_TALK_BIN non copre: senza questo il test scriveva alla master vera
SENT = []
_run = RL.run_cm
RL.run_cm = lambda *a, **k: (SENT.append(a), (0, "consegnato"))[1] if a and a[0] == "talk" else _run(*a, **k)


def script(name):
    s = importlib.util.spec_from_file_location(name.replace("-", "_") + "_pc", T.SCRIPTS / f"{name}.py")
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


MSG = {lang: json.loads((T.SCRIPTS.parent / "messages" / f"{lang}.json").read_text(encoding="utf-8")) for lang in ("it", "en")}
TAIL = {lang: m["relay.prompt_prefix_web"].split(". ", 1)[1] for lang, m in MSG.items()}
want = {"it": "Dall'utente via PC. " + TAIL["it"], "en": "From the user via the PC. " + TAIL["en"]}

# PC1
here, there = RL.prefix_for({"device": "pc"}), RL.prefix_for({"device": "pc"}, "win:app")
T.check("PC1 device «pc» → «Dall'utente via PC», the same instructions as the web app, in both languages",
        here == want["it"] and all(MSG[x].get("relay.prompt_prefix_pc") == want[x] for x in want), here)
T.check("PC1 a session on another host gets its own hand-over sentence",
        there == want["it"].replace(MSG["it"]["relay.prompt_handoff"], MSG["it"]["relay.prompt_handoff_remote"]) and there != here, there)
T.check("PC1 the other devices and no device are as before", [RL.prefix_for(c).split(".")[0] for c in ({"device": "web"}, {"device": "phone"}, {"device": "tv"}, {})]
        == ["Dall'utente via web app", "Dall'utente via telefono", "Dall'utente via app", "Dall'utente via app"], "")

# PC2
got = [CORE._origin_of(p + " rifai il totale") for p in (here, there, want["en"])]
T.check("PC2 the prefix is taken off and the origin is «panel»; a message with no prefix stays «pc»",
        got == [("rifai il totale", "panel")] * 3 and CORE._origin_of("rifai il totale") == ("rifai il totale", "pc"), str(got))
peer = lambda uid, body: json.dumps({"type": "user", "uuid": uid, "timestamp": "2026-12-26T20:00:00.000Z", "isMeta": True, "isSidechain": False,  # noqa: E731
                                     "origin": {"kind": "peer", "from": "uds:", "msg_id": "m" + uid, "name": "supervisor", "body": body},
                                     "message": {"role": "user", "content": "x"}})
tx = tmp / "S-PC.jsonl"
tx.write_text(peer("u1", here + " rifai il totale") + "\n" + peer("u2", "parla un'altra sessione") + "\n")
evs = [(e["text"], e["ref"]) for e in script("cm-timeline").transcript_events(str(tx), 0) if e["kind"] == "prompt"]
T.check("PC2 the timeline shows it as the person's prompt, with where it came from; another session's message is not one", evs == [("rifai il totale", "panel")], str(evs))
T.check("PC2 the inbox list shows the person's words", script("cm-inbox").said_of(here + " rifai il totale") == ("rifai il totale", "panel"), "")

# PC3
add("pc-ok", "alfa")
add("web-ok", "alfa")
for t in ("pc-ok", "web-ok"):
    cm("wait-ok", t, "--consiglio", "va bene: prova", "--what", "pubblico?", "--where", "web")
api = RL.LocalApi()
r_pc = api.cmd({"op": "approve", "arg": "pc-ok", "text": "ok", "device": "pc"})
r_web = api.cmd({"op": "approve", "arg": "web-ok", "text": "ok"})
con = TK.connect()
rows = {t: [dict(r) for r in con.execute("SELECT * FROM approvals WHERE task=?", (t,))] for t in ("pc-ok", "web-ok")}
con.close()
said = {t: json.dumps(v, ensure_ascii=False) for t, v in rows.items()}
T.check("PC3 the ok from the panel is in the registry as «ok (dal PC)», by «pc»", r_pc["ok"] and "ok (dal PC)" in said["pc-ok"] and '"pc"' in said["pc-ok"], str(r_pc) + said["pc-ok"])
T.check("PC3 with no device it is «dalla web app», by «web», as before", r_web["ok"] and "ok (dalla web app)" in said["web-ok"] and '"web"' in said["web-ok"], str(r_web) + said["web-ok"])

told = lambda: {(a[1], t) for a in SENT for t in ("pc-ok", "web-ok") if t in a[2]}  # noqa: E731
every = {(who, t) for who in ("alfa", "master") for t in ("pc-ok", "web-ok")}
T.check("PC3 the session and the master are told of each ok, once, through the fake talk", T.wait_until(lambda: told() == every, 30) and len(SENT) == 4, str(SENT)[:600])

# PC4
T.check("PC4 a touch from the panel counts; an unknown device, or none, is still refused",
        RL._touch_refused({"device": "pc"}, "prova") is None and RL._touch_refused({"device": "web"}, "prova") is None
        and all(RL._touch_refused(c, "prova") for c in ({"device": "tv"}, {})), "")

# PC5
seen = []
RL.run_cmd = lambda c: seen.append((c.get("by"), c.get("device"))) or {"ok": True}
for c in ({"device": "pc"}, {}, {"device": "pc", "by": "mensola"}, {"by": "x"}):
    api.cmd(dict(c, op="prompt"))
T.check("PC5 the local API: «pc» signs as «pc», nothing said stays «web», a name given stays", seen == [("pc", "pc"), ("web", "web"), ("mensola", "pc"), ("x", "web")], str(seen))

# PC6
MU = script("cm-master-usage")
row = {"turnOrigin": "peer"}
wrapped = lambda d: f'<cross-session-message from="uds:/x" from-name="supervisor">\n{RL.prefix_for({"device": d})} stato?\n</cross-session-message>'  # noqa: E731
names = [MU.classify(row, wrapped(d), []) for d in ("pc", "web", "phone")]
T.check("PC6 the count of what costs the master keeps the panel apart from the web app",
        names == [("richiesta", "pannello PC"), ("richiesta", "web app"), ("richiesta", "telefono")], str(names))

T.rm(tmp)
T.finish()
