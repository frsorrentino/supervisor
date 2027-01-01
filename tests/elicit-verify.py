#!/usr/bin/env python3
"""Verifica le domande dei server MCP sul telefono (cm-elicit.py e l'hook Elicitation di cm-hook.py, contratto 1.83).

E1  fields_of: enum → choice (un tasto per valore, oneOf/enumNames per le etichette), boolean, number/integer con
    min/max, string → text (lunghezze, format); un tipo ignoto, un enum non di stringhe, troppi campi → None
E2  check_content: valori validi puliti (numeri da stringa, interi), required mancante, valore fuori dalle opzioni,
    fuori intervallo, campo sconosciuto → errore con la chiave del messaggio
E3  answer(): solo una domanda aperta in modo form; azione ignota, link, gia' risposta, scaduta → rifiutata; il file
    di risposta porta origine «relay»; pending() cancella le scadute; clear_session() toglie quelle della sessione
E4  cm-hook.py Elicitation: senza telefono accoppiato o spenta → niente in uscita, nessun file (dialogo al
    terminale); con telefono → la domanda in state/elicit, la risposta del relay → hookSpecificOutput accept con i
    valori; decline → decline; una risposta senza origine «relay» non vale; senza risposta in wait_s → niente in
    uscita e la domanda sparisce; modo URL → esce subito, la scheda resta fino alla scadenza; schema ignoto → terminale
E5  cm-hook.py ElicitationResult toglie la scheda della sessione; hooks.json registra i due eventi (timeout 150 e 5)
01/01/2027 (supervisor-domanda-mcp-resta-01-01, contratto 1.200; col Claude vero: elicit-vero-verify):
E6  senza risposta in tempo, in una sessione tmux, la domanda resta: where «terminal», 24 ore; nell'istante dello scadere non si perde; la
    fine della sessione la toglie
E7  dialog(): i dialoghi veri di tests/fixtures/mcp-dialogs.txt; un testo che li cita, la casella del prompt → None; la domanda giusta
E8  una risposta al terminale toglie una scheda sola, quella giusta
E9  settle(): la scheda va via alla seconda lettura con la casella del prompt, o senza riquadro; con un permesso davanti resta
E10 la risposta del telefono a una domanda nel terminale: passa da `write`, mai due insieme, un rifiuto la lascia aperta
01/01/2027 (supervisor-avviso-domanda-chiusa-01-01, contratto 1.201):
E11 una domanda che esce da state.elicitations, in ogni modo di chiudersi, manda una volta un attention_closed quieto (attention_kind
    «elicitation», ref = il suo id); mai un promemoria, neanche dopo ore; le voci di state.attention come prima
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

_spec = importlib.util.spec_from_file_location("cm_elicit", T.SCRIPTS / "cm-elicit.py")
EL = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(EL)

SCHEMA = {"type": "object", "required": ["env", "confirm"], "properties": {
    "env": {"type": "string", "title": "Environment", "enum": ["staging", "prod"], "enumNames": ["Staging", "Production"]},
    "confirm": {"type": "boolean", "title": "Confirm", "default": False},
    "count": {"type": "integer", "minimum": 1, "maximum": 5},
    "note": {"type": "string", "maxLength": 10, "description": "Why"},
    "region": {"type": "string", "oneOf": [{"const": "eu", "title": "Europe"}, {"const": "us", "title": "United States"}]},
    "ratio": {"type": "number"},
    "mail": {"type": "string", "format": "email"}}}

# E1
F = EL.fields_of(SCHEMA)
T.check("E1 fields_of: enum → choice with labels from enumNames, boolean with default, integer with min/max, text with max_length, oneOf → choice, number, text with format",
        F == [{"key": "env", "title": "Environment", "required": True, "kind": "choice", "options": [{"value": "staging", "label": "Staging"}, {"value": "prod", "label": "Production"}]},
              {"key": "confirm", "title": "Confirm", "required": True, "kind": "boolean", "default": False},
              {"key": "count", "title": "count", "required": False, "kind": "integer", "min": 1, "max": 5},
              {"key": "note", "title": "note", "required": False, "description": "Why", "kind": "text", "max_length": 10},
              {"key": "region", "title": "region", "required": False, "kind": "choice", "options": [{"value": "eu", "label": "Europe"}, {"value": "us", "label": "United States"}]},
              {"key": "ratio", "title": "ratio", "required": False, "kind": "number"},
              {"key": "mail", "title": "mail", "required": False, "kind": "text", "format": "email"}], json.dumps(F))
T.check("E1 fields_of → None for an unknown type, a non-string enum, an array, more than 8 fields, no properties, not an object",
        EL.fields_of({"type": "object", "properties": {"x": {"type": "object"}}}) is None
        and EL.fields_of({"type": "object", "properties": {"x": {"type": "integer", "enum": [1, 2]}}}) is None
        and EL.fields_of({"type": "object", "properties": {"x": {"type": "array", "items": {"enum": ["a"]}}}}) is None
        and EL.fields_of({"type": "object", "properties": {f"k{i}": {"type": "string"} for i in range(9)}}) is None
        and EL.fields_of({"type": "object", "properties": {}}) is None and EL.fields_of(["x"]) is None, "")

# E2
ok2, err2 = EL.check_content(F, {"env": "prod", "confirm": True, "count": "3", "note": "go", "ratio": "0.5"})
T.check("E2 check_content: valid values kept, integer from a string, number from a string, absent optional fields left out",
        err2 is None and ok2 == {"env": "prod", "confirm": True, "count": 3, "note": "go", "ratio": 0.5}, str((ok2, err2)))
cases = [({"confirm": True}, "elicit_required"), ({"env": "dev", "confirm": True}, "elicit_bad_choice"), ({"env": "prod", "confirm": "yes"}, "elicit_bad_boolean"),
         ({"env": "prod", "confirm": True, "count": 9}, "elicit_out_of_range"), ({"env": "prod", "confirm": True, "count": 2.5}, "elicit_bad_integer"),
         ({"env": "prod", "confirm": True, "note": "x" * 11}, "elicit_bad_length"), ({"env": "prod", "confirm": True, "other": 1}, "elicit_unknown_field"),
         ({"env": "prod", "confirm": True, "ratio": "abc"}, "elicit_bad_number")]
got2 = [(EL.check_content(F, c)[1] or ("ok",))[0] for c, _ in cases]
T.check("E2 check_content refuses: required missing, choice not among the options, boolean as text, out of range, a fraction for an integer, too long, an unknown field, not a number",
        got2 == [k for _, k in cases], str(got2))

# E3
tmp = Path(T.tmpdir())
st = tmp / "state"
now = 1789210000
req = {"id": "e-abc123", "session": "atlas-shop", "session_id": "sid-a", "server": "tracker", "message": "Pick", "mode": "form",
       "asked_at": now, "expires_at": now + 120, "fields": F}
(st / "elicit").mkdir(parents=True)
(st / "elicit" / "e-abc123.json").write_text(json.dumps(req))
(st / "elicit" / "e-url001.json").write_text(json.dumps(dict(req, id="e-url001", mode="url", url="https://auth.example.com", fields=None)))
(st / "elicit" / "e-old001.json").write_text(json.dumps(dict(req, id="e-old001", expires_at=now - 1)))
r3 = [EL.answer(st, "e-abc123", "maybe", {}, "phone-pixel8", "phone", now)[1],
      EL.answer(st, "e-url001", "accept", {}, "phone-pixel8", "phone", now)[1],
      EL.answer(st, "e-old001", "decline", {}, "phone-pixel8", "phone", now)[1],
      EL.answer(st, "../x", "decline", {}, "phone-pixel8", "phone", now)[1],
      EL.answer(st, "e-abc123", "accept", {"confirm": True}, "phone-pixel8", "phone", now)[1]]
T.check("E3 answer refuses: an unknown action, a link, an expired question, a bad id, a missing required value — nothing written",
        r3 == ["elicit_bad_action", "elicit_is_link", "elicit_not_waiting", "elicit_not_waiting", "elicit_required"] and not (st / "elicit" / "e-abc123.answer.json").exists(), str(r3))
a3 = EL.answer(st, "e-abc123", "accept", {"env": "prod", "confirm": True}, "phone-pixel8", "phone", now)
w3 = json.loads((st / "elicit" / "e-abc123.answer.json").read_text())
T.check("E3 answer accept → (True, elicit_accepted), the answer file with origin relay, the clean content, by and device; a second answer → already",
        a3 == (True, "elicit_accepted", {"id": "e-abc123", "server": "tracker"}) and w3 == {"id": "e-abc123", "origin": "relay", "action": "accept", "content": {"env": "prod", "confirm": True}, "by": "phone-pixel8", "device": "phone", "at": now}
        and EL.answer(st, "e-abc123", "decline", {}, "x", "phone", now)[1] == "elicit_already", str((a3, w3)))
p3 = EL.pending(st, now)
T.check("E3 pending lists the open questions and deletes the expired one; for_state keeps no session_id",
        [x["id"] for x in p3] == ["e-abc123", "e-url001"] and not (st / "elicit" / "e-old001.json").exists()
        and EL.for_state(p3[1], "atlas-shop") == {"id": "e-url001", "session": "atlas-shop", "server": "tracker", "message": "Pick", "mode": "url", "asked_at": now, "expires_at": now + 120, "url": "https://auth.example.com"}
        and "session_id" not in EL.for_state(p3[0], "atlas-shop"), str(p3))
T.check("E3 clear_session removes that session's questions only", EL.clear_session(st, "sid-a") == 2 and EL.pending(st, now) == [], "")

# E4: cm-hook.py dal vivo, con una config di prova
home = tmp / "home"
(home / ".claude").mkdir(parents=True)
rd = tmp / "relay"
rd.mkdir()
(rd / "serve.pid").write_text(str(os.getpid()))   # un demone «vivo»: relay_push tocca solo push-req, nessuna push vera
state = tmp / "hstate"
cfg = tmp / "config.json"
base = {"language": "it", "state_dir": str(state), "workspace": {"root": str(home / "ws")},
        "accounts": {"personale": {"config_dir": str(home / ".claude")}}, "terminal": {"backend": "none"},
        "registry": {"file": str(tmp / "registry.json")}, "relay": {"enabled": True, "dir": str(rd)},
        "hooks": {"elicitation": {"enabled": True, "wait_s": 12}}}
cfg.write_text(json.dumps(base))


def env():
    return {"PATH": os.environ["PATH"], "HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg), "CM_PROC_SCAN_PIDS": ""}


PAY = {"session_id": "sid-h", "cwd": str(home / "ws" / "atlas"), "hook_event_name": "Elicitation", "mcp_server_name": "tracker", "message": "Which environment?",
       "mode": "form", "requested_schema": {"type": "object", "required": ["env"], "properties": {"env": {"type": "string", "enum": ["staging", "prod"]}, "ok": {"type": "boolean"}}}}


def hook(event, payload):
    return subprocess.run([sys.executable, str(T.SCRIPTS / "cm-hook.py"), event], input=json.dumps(payload), capture_output=True, text=True, env=env(), timeout=60)


def hook_bg(payload):
    p = subprocess.Popen([sys.executable, str(T.SCRIPTS / "cm-hook.py"), "Elicitation"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env())
    p.stdin.write(json.dumps(payload))
    p.stdin.close()
    p.stdin = None   # communicate() non deve richiuderlo
    return p


def open_requests():
    d = state / "elicit"
    return [json.loads(f.read_text()) for f in sorted(d.glob("e-*.json")) if not f.name.endswith(".answer.json")] if d.is_dir() else []


t0 = time.time()
r = hook("Elicitation", PAY)
T.check("E4 no paired device → exit 0, no output, no question written (the dialog stays in the terminal), at once",
        r.returncode == 0 and r.stdout == "" and open_requests() == [] and time.time() - t0 < 5, r.stdout + r.stderr)
(rd / "devices.json").write_text(json.dumps({"uid-1": {"name": "Pixel 8"}}))
cfg.write_text(json.dumps(dict(base, hooks={"elicitation": {"enabled": False}})))
r = hook("Elicitation", PAY)
T.check("E4 paired but hooks.elicitation.enabled false → no output, nothing written", r.returncode == 0 and r.stdout == "" and open_requests() == [], r.stdout + r.stderr)
cfg.write_text(json.dumps(base))
r = hook("Elicitation", dict(PAY, requested_schema={"type": "object", "properties": {"tags": {"type": "array"}}}))
T.check("E4 a schema the phone cannot show → no output, nothing written", r.returncode == 0 and r.stdout == "" and open_requests() == [], r.stdout + r.stderr)

p = hook_bg(PAY)
T.wait_until(lambda: open_requests(), 10)
q = (open_requests() or [{}])[0]
T.check("E4 paired → the question in state/elicit: server, message, fields from the schema, expires after wait_s; push-req touched",
        q.get("server") == "tracker" and q.get("message") == "Which environment?" and [f["kind"] for f in q.get("fields") or []] == ["choice", "boolean"]
        and q.get("expires_at", 0) - q.get("asked_at", 0) == 12 and (rd / "push-req" / "hook").exists(), str(q))
ok4 = EL.answer(state, q.get("id"), "accept", {"env": "prod"}, "phone-pixel8", "phone", int(time.time()))
out, errt = p.communicate(timeout=20)
T.check("E4 the relay's answer → hookSpecificOutput accept with the values; the question and the answer file are gone",
        ok4[0] and p.returncode == 0 and json.loads(out or "{}") == {"hookSpecificOutput": {"hookEventName": "Elicitation", "action": "accept", "content": {"env": "prod"}}}
        and open_requests() == [] and not list((state / "elicit").glob("*.answer.json")), out + errt)
led = [json.loads(x) for x in (state / "ledger.jsonl").read_text().splitlines()]
T.check("E4 the ledger records each elicitation with server, mode and outcome (unpaired, off, terminal, accept)",
        [x.get("outcome") for x in led if x["event"] == "elicitation"] == ["unpaired", "off", "terminal", "accept"] and led[-1].get("server") == "tracker", str(led[-2:]))

p = hook_bg(PAY)
T.wait_until(lambda: open_requests(), 10)
q = (open_requests() or [{}])[0]
EL.answer(state, q.get("id"), "decline", None, "phone-pixel8", "phone", int(time.time()))
out, errt = p.communicate(timeout=20)
T.check("E4 decline from the phone → hookSpecificOutput decline", json.loads(out or "{}") == {"hookSpecificOutput": {"hookEventName": "Elicitation", "action": "decline"}}, out + errt)

cfg.write_text(json.dumps(dict(base, hooks={"elicitation": {"enabled": True, "wait_s": 10}})))
p = hook_bg(PAY)
T.wait_until(lambda: open_requests(), 10)
q = (open_requests() or [{}])[0]
(state / "elicit" / f"{q.get('id')}.answer.json").write_text(json.dumps({"id": q.get("id"), "action": "accept", "content": {"env": "prod"}}))   # scritta da fuori, senza origine
t0 = time.time()
out, errt = p.communicate(timeout=30)
T.check("E4 an answer file without origin relay is ignored; no answer within wait_s → no output (the terminal dialog), the question gone",
        p.returncode == 0 and out == "" and open_requests() == [] and 5 < time.time() - t0 < 15, f"{out}{errt} {time.time() - t0:.1f}s")

t0 = time.time()
r = hook("Elicitation", dict(PAY, mode="url", url="https://auth.example.com/login", message="Log in", requested_schema=None))
T.check("E4 url mode → exits at once with no output (the dialog stays), the card with the link stays for the phone",
        r.returncode == 0 and r.stdout == "" and time.time() - t0 < 5 and [(x["mode"], x["url"]) for x in open_requests()] == [("url", "https://auth.example.com/login")], r.stdout + r.stderr)

# E5
r = hook("ElicitationResult", {"session_id": "sid-h", "mcp_server_name": "tracker", "action": "accept", "mode": "url"})
T.check("E5 ElicitationResult removes the session's card", r.returncode == 0 and open_requests() == [], r.stdout + r.stderr)
hj = json.loads((T.PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]
T.check("E5 hooks.json: Elicitation (all servers, timeout 150 > wait 140 max) and ElicitationResult (timeout 5) run cm-hook.py",
        [(e.get("matcher"), e["hooks"][0]["timeout"], e["hooks"][0]["command"].split()[-1]) for e in hj["Elicitation"]] == [(None, 150, "Elicitation")]
        and [(e.get("matcher"), e["hooks"][0]["timeout"], e["hooks"][0]["command"].split()[-1]) for e in hj["ElicitationResult"]] == [(None, 5, "ElicitationResult")]
        and EL.WAIT_MAX_S < 150, str(hj.get("Elicitation")))

# E6
p = subprocess.Popen([sys.executable, str(T.SCRIPTS / "cm-hook.py"), "Elicitation"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                     env=dict(env(), TMUX_PANE="%987654", CM_TMUX_ARGS=f"-L elicit-verify-{os.getpid()}"))
p.stdin.write(json.dumps(PAY))
p.stdin.close()
p.stdin = None
visti = []
while p.poll() is None:   # come il relay, che legge lo stato di continuo, anche nell'istante dello scadere
    visti.append(len(EL.pending(state, time.time())))
    time.sleep(0.05)
out, errt = p.communicate()
q6 = (EL.pending(state, int(time.time())) or [{}])[0]
T.check("E6 nobody answers in time, the session has a terminal → no output and the question stays: where terminal, 24 h from the question, never missing in between",
        out == "" and q6.get("where") == "terminal" and q6["expires_at"] - q6["asked_at"] == 86400 and 0 not in visti[visti.index(1):], f"{out}{errt}{q6} {visti[-15:]}")
s6 = EL.for_state(q6, "atlas")
T.check("E6 in /state: where, text and fields; pane, schema and session_id stay on the PC", s6.get("where") == "terminal" and [f["key"] for f in s6["fields"]] == ["env", "ok"] and not {"pane", "schema", "session_id", "terminal_at"} & set(s6), str(s6))
hook("SessionEnd", {"session_id": "sid-other", "reason": "other"})
n6 = len(open_requests())
hook("SessionEnd", {"session_id": "sid-h", "reason": "other"})
T.check("E6 the end of its session removes it, the end of another does not", n6 == 1 and open_requests() == [], str((n6, open_requests())))

# E7
SCR = {x.split("\n", 1)[0]: x.split("\n", 1)[1] for x in (T.ROOT / "tests/fixtures/mcp-dialogs.txt").read_text().split("=== ")[1:]}
_d = getattr(EL, "dialog", lambda _t: None)
D7 = {k: _d(v) or {} for k, v in SCR.items()}
T.check("E7 the real dialogs: server, first line, mode, where the cursor is, the value, the open list and its entry",
        [D7["coperto"].get(k) for k in ("server", "message", "mode", "at", "open")] == ["deposito", "deposito recorded 1 error of its own tools. Send it?", "form", "field", False]
        and EL.value_of(D7["coperto"], "Send the anonymized report?") == "not set" and D7["aperto"]["open"] is True and D7["aperto"]["option"] == "Send"
        and EL.value_of(D7["misto"], "Environment") == "not set" and EL.value_of(D7["misto"], "Confirm") is None
        and D7["stretto"]["server"] == "depo…" and EL.value_of(D7["stretto"], "Scelta") == "Una etichetta lunga che non …" and [D7["link"].get(k) for k in ("mode", "at")] == ["url", "accept"], str(D7))
cita = SCR["coperto"] + SCR["casella"]
T.check("E7 no dialog: the prompt box, a conversation that quotes one above the prompt, a permission", D7["casella"] == {} and _d(cita) is None and _d((T.ROOT / "tests/fixtures/permission-dialog-real.txt").read_text()) is None, "")
R7 = {"id": "e-7", "server": "deposito", "mode": "form", "message": "deposito recorded 1 error of its own tools. Send it?\nNothing leaves"}
T.check("E7 it is this question: same server, first line and mode; another one is not", EL.is_it(D7["coperto"], R7) and not EL.is_it(D7["misto"], R7) and not EL.is_it(D7["coperto"], dict(R7, server="altro"))
        and not EL.is_it(D7["coperto"], dict(R7, mode="url")) and not EL.is_it(None, R7), "")

# E8
s8 = tmp / "s8"
(s8 / "elicit").mkdir(parents=True)


def metti(eid, **k):
    r = {"id": eid, "session": "atlas", "session_id": "sid-8", "server": "tracker", "message": eid, "mode": "form", "asked_at": now, "expires_at": now + 86400, "where": "terminal", "terminal_at": now + 120, "pane": "%1",
         "fields": [{"key": "env", "title": "env", "required": True, "kind": "text"}], **k}
    (s8 / "elicit" / f"{eid}.json").write_text(json.dumps({a: b for a, b in r.items() if b is not None}))


def ids():
    return [x["id"] for x in EL.pending(s8, now + 130)]


metti("e-a")
metti("e-b", terminal_at=now + 121)
metti("e-c", server="other")
metti("e-d", where=None, terminal_at=None, expires_at=now + 200)
metti("e-e", terminal_at=now + 125, fields=[{"key": "mail", "title": "mail", "required": True, "kind": "text"}])
passi = [(EL.resolved(s8, "sid-8", "tracker", "form", {"mail": "x"}), ids()), (EL.resolved(s8, "sid-8", "tracker", "form"), ids()), (EL.resolved(s8, "sid-x", "tracker", "form"), ids())]
T.check("E8 an answer in the terminal removes one card: the one with those fields, otherwise the first that got there; not another server's, not one the hook still holds",
        passi == [(1, ["e-a", "e-b", "e-c", "e-d"]), (1, ["e-b", "e-c", "e-d"]), (0, ["e-b", "e-c", "e-d"])], str(passi))

# E10
metti("e-f", terminal_at=now + 300)
dentro = []


def scrivi(r, action, clean):
    dentro.append((r["id"], action, clean, EL.answer(s8, "e-f", "decline", None, "x", "phone", now + 130, write=scrivi)[1]))
    return dentro_esito


dentro_esito = (False, "elicit_terminal_failed", {"id": "e-f", "why": "env"})
a10 = EL.answer(s8, "e-f", "accept", {"env": "prod"}, "x", "phone", now + 130, write=scrivi)
T.check("E10 a question in the terminal: the values go to `write`, a second answer meanwhile is refused; not taken → the question stays and can be answered again",
        a10 == dentro_esito and dentro == [("e-f", "accept", {"env": "prod"}, "elicit_already")] and "e-f" in ids() and not list((s8 / "elicit").glob("*.answer.json")), str((a10, dentro, ids())))
T.check("E10 a missing required value never reaches the terminal", EL.answer(s8, "e-f", "accept", {}, "x", "phone", now + 130, write=scrivi)[1] == "elicit_required" and len(dentro) == 1, str(dentro))
dentro_esito = (True, "elicit_accepted", {"id": "e-f", "server": "tracker"})
a10 = EL.answer(s8, "e-f", "accept", {"env": "prod"}, "x", "phone", now + 130, write=scrivi)
dopo = ids()
n10 = EL.resolved(s8, "sid-8", "tracker", "form")
T.check("E10 taken → the card goes at once; the hook's event that follows closes that one, not the question that got there before",
        a10[0] and "e-f" not in dopo and "e-b" in dopo and n10 == 1 and ids() == dopo, str((a10, dopo, n10, ids())))

# E9
permesso = (T.ROOT / "tests/fixtures/permission-dialog-real.txt").read_text()
giri = []
for quale in (SCR["coperto"], permesso, "", SCR["casella"], permesso, SCR["casella"], SCR["casella"]):
    giri.append((EL.settle(s8, lambda _p, x=quale: x, now + 130), "e-b" in ids()))
T.check("E9 the dialog, a permission in front, an unreadable screen: it stays; the prompt box once: it stays; twice in a row: it goes; the one the hook holds is not touched",
        giri == [(0, True)] * 6 + [(2, False)] and ids() == ["e-d"], str((giri, ids())))
metti("e-g", terminal_at=now + 127)
fresco = [EL.settle(s8, lambda _p: None, now + 130) for _ in range(3)]
T.check("E9 just arrived in the terminal: not judged yet; later, with its pane gone, it goes", fresco == [0, 0, 0] and [EL.settle(s8, lambda _p: None, now + 140) for _ in range(2)] == [0, 1] and "e-g" not in ids(), str((fresco, ids())))

# E11
os.environ.update(CC_SUPERVISOR_CONFIG=str(cfg), CM_HOME=str(home), CM_RELAY_NO_PUSH="1")
_spec = importlib.util.spec_from_file_location("cm_relay_e11", T.SCRIPTS / "cm-relay.py")
RL = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(RL)
s8 = tmp / "s11"   # metti() scrive qui
(s8 / "elicit").mkdir(parents=True)
RL.CFG["state_dir"] = str(s8)
(tmp / "r11").mkdir()
usciti = []
RL.rdir, RL.emit = (lambda: tmp / "r11"), (lambda kind, title, body, **kw: usciti.append((kind, kw.get("ref"), kw.get("extra") or {})))
g0 = int(time.mktime((2027, 1, 1, 9, 0, 0, 0, 0, -1)))   # di giorno: di notte i promemoria tacciono comunque
RIGHE = [{"name": n, "tmux": n, "session_id": f"sid-{n}", "status": "idle"} for n in ("atlas", "orbit", "ledger")]
CARTA = {"kind": "needs_you", "session": "atlas", "ref": "atlas", "title": "il codice", "since": g0}


def giro(t, righe=RIGHE, carte=(CARTA,)):
    """Un giro del relay sulle domande vere della cartella: gli eventi usciti in questo giro."""
    usciti.clear()
    RL.attention_reminders({"attention": list(carte), "elicitations": RL.elicitations_list(righe, t)}, t)
    return list(usciti)


def chiusa(*eid):
    return [("attention_closed", e, {"attention_kind": "elicitation", "wid": None, "quiet": True}) for e in eid]


base11 = dict(asked_at=g0, expires_at=g0 + 86400, terminal_at=g0 + 120)
metti("e-tel", session_id="sid-atlas", **base11)
metti("e-term", session_id="sid-atlas", server="altro", **base11)
metti("e-ritirata", session_id="sid-orbit", session="orbit", server="terzo", **base11)
metti("e-fine", session_id="sid-ledger", session="ledger", pane="%2", **base11)
metti("e-morta", session_id="sid-orbit", session="orbit", pane="%9", server="quarto", **base11)
metti("e-scaduta", session_id="sid-atlas", mode="url", url="https://auth.example.com", fields=None, terminal_at=None, pane=None, asked_at=g0, expires_at=g0 + 20000)
aperte = [giro(g0 + d) for d in (5, 700, 1900, 3700, 11000)]
T.check("E11 open for hours: no event for a question, no reminder; the attention item keeps its two",
        [x for g in aperte for x in g if x[1] != "atlas"] == [] and [x[0] for g in aperte for x in g] == ["attention_reminder"] * 2 and len(RL.elicitations_list(RIGHE, g0 + 11000)) == 6, str(aperte))
t = g0 + 11010
EL.answer(s8, "e-tel", "accept", {"env": "prod"}, "x", "phone", t, write=lambda r, a, c: (True, "elicit_accepted", {"id": r["id"], "server": "tracker"}))
dal_tel = giro(t)
EL.resolved(s8, "sid-atlas", "tracker", "form", {"env": "prod"})
dal_tel2 = giro(t + 1)
EL.resolved(s8, "sid-atlas", "altro", "form", {"env": "prod"})
dal_term = giro(t + 2)
T.check("E11 answered from a device, then in the terminal: one quiet attention_closed each, kind elicitation, ref its id; nothing more when the hook's event follows",
        (dal_tel, dal_tel2, dal_term) == (chiusa("e-tel"), [], chiusa("e-term")), str((dal_tel, dal_tel2, dal_term)))
for _ in range(2):
    EL.settle(s8, lambda p: SCR["casella"] if p == "%1" else permesso, t + 3)
ritirata = giro(t + 4)
T.check("E11 taken back by the server", ritirata == chiusa("e-ritirata"), str(ritirata))
EL.clear_session(s8, "sid-ledger")
fine = giro(t + 5)
T.check("E11 the session ended", fine == chiusa("e-fine"), str(fine))
morta = giro(t + 7, [r for r in RIGHE if r["name"] != "orbit"])
T.check("E11 its session is gone without the end hook", morta == chiusa("e-morta"), str(morta))
scaduta = giro(g0 + 20001)
T.check("E11 expired; then nothing, and the attention item closes as before",
        scaduta == chiusa("e-scaduta") and giro(g0 + 20002) == [] and [(x[0], x[1], x[2]["attention_kind"]) for x in giro(g0 + 20003, carte=())] == [("attention_closed", "atlas", "needs_you")], str(scaduta))

T.finish()
