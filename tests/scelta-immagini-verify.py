#!/usr/bin/env python3
"""Una scelta con immagini si fa dalla scheda, anche se la sessione non ha compiti (26/12/2026,
supervisor-scelta-con-immagini-26-12). Registro, relay, indice dei risultati, trascrizioni e tmux in una cartella temporanea.

SI1 `supervisor scelta` da una sessione tmux senza compiti: una voce `choice` in attese con la domanda, tutte le opzioni con riga
    e immagini, la consigliata, i tasti; la stessa domanda di nuovo non ne apre una seconda
SI2 la risposta dal telefono arriva alla sessione come parole della persona (prefisso, origine relay), la master non riceve
    niente; la voce sparisce; il compito e' chiuso e non apre un push nella cartella (un compito vero approvato si'); fuori
    da chiusi del giorno, kpi, impegni
SI3 alla risposta le consegne con le stesse immagini risultano viste, anche quella letta dallo scan dopo; resta da vedere
    quella con un'immagine che la scheda non mostrava e quella mandata dopo la risposta
SI4 «Visto» su un risultato non chiude la richiesta
SI5 «Nessuna, rifare» porta il motivo, il giro nuovo (--di) sta nella stessa scheda; «Chiudi senza ok» annulla
SI6 la risposta scritta in chat (task ok) chiude la scelta, segna viste le immagini, non avvisa la master
SI7 anche ok, prova va e prova non va segnano viste le loro immagini; un ok permanente no; senza file dichiarati valgono
    quelli del messaggio che ha posto la domanda
SI8 errori: fuori da una sessione, una sola opzione, senza consiglio, un file che non esiste, sessione privata: un motivo e
    niente nel registro; --ritira
SI9 la regola 13 del kernel (it, en) nomina il comando; aiuto e documentazione
"""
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
home, ws, proj, rdir = tmp / "home", tmp / "ws", tmp / "ws" / "grafica", tmp / "relay"
for d in (home / ".claude" / "projects", proj, rdir, tmp / "run", tmp / "state"):
    d.mkdir(parents=True)
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(tmp / "state"), "accounts": {"p": {"config_dir": str(home / ".claude")}}, "default_account": "p",
                           "workspace": {"root": str(ws), "root_session_name": "tst-capo", "project_dirs": ["."]},
                           "relay": {"dir": str(rdir), "web_app_url": "https://app.example.test"}}))
talklog = tmp / "talk.log"
talklog.touch()
fake = tmp / "fake-cm"
fake.write_text(f"#!/bin/sh\nif [ \"$1\" = talk ]; then printf '%s\\0' \"$@\" >> {talklog}; printf '\\n--\\n' >> {talklog}; exit 0; fi\nexec {T.SCRIPTS / 'supervisor'} \"$@\"\n")
fake.chmod(0o755)
ENV = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "TMUX", "TMUX_PANE", "CM_APPROVE_VIA", "CLAUDE_CONFIG_DIR", "CM_PRIVATE_SESSION", "ANTHROPIC_BASE_URL")}
ENV.update({"CM_TASKS_DB": str(tmp / "t.db"), "CC_SUPERVISOR_CONFIG": str(cfg), "HOME": str(home), "CM_HOME": str(home), "CM_TASK_TALK_BIN": str(fake),
            "CM_RELAY_NO_PUSH": "1", "CM_RELAY_CM": str(fake), "CM_TALK_CM": str(fake), "TMUX_TMPDIR": str(tmp / "run"), "CM_TMUX_ARGS": "-L scelta-verify",
            "XDG_RUNTIME_DIR": str(tmp / "run"), "CM_IMPORTANCE_FILE": str(tmp / "importance.json"), "LANG": "it_IT.UTF-8"})
os.environ.clear()
os.environ.update(ENV)
CLI = str(T.SCRIPTS / "supervisor")


def tmux(*a):
    return subprocess.run(["tmux", "-L", "scelta-verify", *a], capture_output=True, text=True).stdout.strip()


tmux("new-session", "-d", "-s", "grafica", "-c", str(proj), "sleep 600")
PANE = tmux("display-message", "-p", "-t", "grafica", "#{pane_id}")


def load(n):
    sp = importlib.util.spec_from_file_location(n.replace("-", "_") + "_si", T.SCRIPTS / f"{n}.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


TK, RL, RS = load("cm-tasks"), load("cm-relay"), load("cm-results")
AT, CORE, KPI = RL._load("cm-attese"), load("cm-core"), load("cm-kpi")


def scelta(*a, pane=PANE, **env):
    e = dict(ENV, **env, **({"TMUX_PANE": pane} if pane else {}))
    p = subprocess.run([CLI, "scelta", *a], capture_output=True, text=True, env=e, cwd=proj, timeout=120)
    return p.returncode, p.stdout, p.stderr


def told():
    """I messaggi partiti: [(a chi, testo)]."""
    return [(x.split("\0")[1], x.split("\0")[2]) for x in talklog.read_text().split("\n--\n") if x.strip()]


def wait_told(n):
    T.wait_until(lambda: len(told()) >= n, 15)
    time.sleep(0.4)
    return told()


def db():
    return TK.connect()


def rows():
    con = db()
    try:
        return [dict(r) for r in con.execute("SELECT * FROM tasks ORDER BY created_at, rowid")]
    finally:
        con.close()


def item(task):
    return next((a for a in AT.collect(state={}) if a.get("task") == task), None)


def tap(op, task, **kw):
    return RL.execute(dict({"op": op, "arg": task, "device": "phone", "by": "telefono", "session": None}, **kw))


def img(name):
    p = proj / name
    p.write_bytes(b"\x89PNG\r\n\x1a\n" + name.encode())
    return str(p)


SID = "11111111-2222-3333-4444-555555555555"
trs = home / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(proj))
trs.mkdir()
TR = trs / f"{SID}.jsonl"


def deliver(tid, files, at=None):
    at = time.time() if at is None else at
    ts = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(at))
    with open(TR, "a") as f:
        f.write(json.dumps({"type": "assistant", "uuid": f"u-{tid}", "timestamp": ts, "cwd": str(proj), "message": {"content": [
            {"type": "tool_use", "id": tid, "name": "SendUserFile", "input": {"files": files, "caption": f"Consegna {tid}"}}]}}) + "\n")


def seen(tid):
    """Chi ha segnato vista la consegna: «answer», «touch»…; None = da vedere; «?» = non nell'indice."""
    x = next((v for v in (RS._read().get("items") or {}).values() if v["tool_id"] == tid), None)
    return "?" if x is None else (x.get("seen_by") if x.get("seen_at") is not None else None)


def scan():
    RS.scan(live=[])


# ------------------------------------------------------------------ SI1
a, b, c, extra = img("icona-a.png"), img("icona-b.png"), img("icona-c.png"), img("bozza.png")
html = str(proj / "icone.html")
Path(html).write_text("<p>icone</p>")
Q = "Quale icona per la pillola?"
before = rows()
r1 = scelta(Q, "--option", f"A|tonda, si legge a 16 px|{a}", "--option", f"B|quadrata|{b}", "--option", f"C|senza bordo|{c}", "--consigliata", "2", "--consiglio", "si distingue dalle altre")
tasks = rows()
tid = tasks[0]["id"] if tasks else "-"
it = item(tid) or {}
T.check("SI1 a session with no task in the registry opens a choice with one command: kind choice, question, every option with its line and its image, the advised one",
        before == [] and r1[0] == 0 and len(tasks) == 1 and it.get("kind") == "choice" and it.get("text") == Q and it.get("session") == "grafica"
        and [(o["label"], o["value"], o.get("recommended") is True) for o in it.get("options") or []] == [("A", "A", False), ("B", "B", True), ("C", "C", False)]
        and [[f["path"] for f in o.get("files") or []] for o in it["options"]] == [[a], [b], [c]] and it["options"][0].get("description") == "tonda, si legge a 16 px"
        and [(f["path"], f["kind"]) for f in it.get("files") or []] == [(a, "image"), (b, "image"), (c, "image")]
        and it["advice"]["text"] == "si distingue dalle altre", str((r1, tasks, it))[:1500])
cmds = [x["cmd"] for x in it.get("actions") or []]
T.check("SI1 the buttons are the ones of every choice card: one per option, redo, close",
        [x.get("choice") for x in cmds if x["op"] == "approve"] == ["A", "B", "C"] and [x["op"] for x in cmds[3:5]] == ["approval_redo", "approval_close"], str(cmds))
T.check("SI1 the command prints the link of the card", it.get("link") and it["link"] in r1[1], r1[1])
r1b = scelta(Q, "--option", f"A|tonda|{a}", "--option", f"B|quadrata|{b}", "--option", f"C|senza bordo|{c}", "--consigliata", "2", "--consiglio", "si distingue dalle altre")
T.check("SI1 the same question asked again replaces its card: still one in attese", r1b[0] == 0 and len(rows()) == 1 and len([x for x in AT.collect(state={}) if x["kind"] == "choice"]) == 1, str((r1b, rows())))

# ------------------------------------------------------------------ SI2, SI3
now = time.time()
deliver("t-stesse", [a, b, c], now - 60)
deliver("t-html", [html, a], now - 50)
deliver("t-extra", [b, extra], now - 40)
scan()
T.check("SI3 before the answer the deliveries are to look at", [seen(x) for x in ("t-stesse", "t-html", "t-extra")] == [None] * 3, str([seen(x) for x in ("t-stesse", "t-html", "t-extra")]))
deliver("t-tardi", [c], now - 30)   # nella trascrizione, lo scan non l'ha ancora letta
con = db()
T.check("SI2 the open choice waits for the person in the commitments", [(x["task"], x["waits"]["on"]) for x in TK.commitments(con)] == [(tid, "person")], str(TK.commitments(con)))
con.close()
r2 = tap("approve", tid, text="più spessa", choice="A")
m2 = wait_told(1)
clean, origin = CORE._origin_of(m2[0][1]) if m2 else ("", "")
T.check("SI2 the answer from the phone reaches the session as the person's own words, with the choice, the question and the note; the master hears nothing",
        r2[0] and [n for n, _ in m2] == ["grafica"] and origin == "phone" and clean == f"Scelgo «A». Domanda: {Q} più spessa" and "già registrata" in m2[0][1], str((r2, m2)))
con = db()
k = KPI.kpi_tasks(int(time.time()), con, TK.commitments(con))
T.check("SI2 the choice is over with the answer: out of attese and commitments, not among the tasks closed today nor in the kpi",
        item(tid) is None and rows()[0]["state"] == "done" and TK.commitments(con) == [] and TK.closed(con)["rows"] == [] and k["closed_today"] == 0, str((rows(), TK.closed(con), k)))
T.check("SI2 it does not open a push in its folder", TK.lane_covered(con, str(proj)) == (False, ""), str(TK.lane_covered(con, str(proj))))
con.close()
T.check("SI3 the answer marks as seen the deliveries whose images were all in the card (the HTML page beside an image does not count); one more image keeps it to look at",
        [seen(x) for x in ("t-stesse", "t-html", "t-extra")] == ["answer", "answer", None], str([seen(x) for x in ("t-stesse", "t-html", "t-extra")]))
deliver("t-dopo", [a], time.time() + 5)
scan()
T.check("SI3 a delivery made before the answer and read by the scan after it is seen; the same file sent after the answer is not",
        (seen("t-tardi"), seen("t-dopo")) == ("answer", None), str((seen("t-tardi"), seen("t-dopo"))))


def real(tid_, **kw):
    """Un compito vero della stessa cartella, con la sua scheda (wait-ok)."""
    con = db()
    try:
        _, errs = TK.add(con, {"schema_version": 1, "task": {"id": tid_, "title": f"lavoro {tid_}", "plan": None, "where": {"project": str(proj), "session": "grafica", "host": "local", "account": None},
                                                            "check": {"cmd": "false", "cwd": None, "timeout_s": 30}, "perimeter": ["x"], "lane": "open", "depends_on": [], "route": "session",
                                                            "hold": False, "attempts_max": 3, "data_class": "internal", "requested_by": "test", **kw}})
        assert not errs, errs
    finally:
        con.close()


def task(*args):
    p = subprocess.run([CLI, "task", *args], capture_output=True, text=True, env=ENV, timeout=60)
    assert p.returncode == 0, (args, p.stdout, p.stderr)


# il confronto: la stessa risposta a un compito vero apre il push (cosi' SI2 non passa a vuoto) e avvisa la master
real("si-vero")
task("wait-ok", "si-vero", "--what", "quale?", "--option", f"A||{a}", "--option", f"B||{b}", "--consigliata", "1", "--consiglio", "prova")
n0 = len(told())
tap("approve", "si-vero", text="ok", choice="A")
wait_told(n0 + 2)
con = db()
T.check("SI2 (contrast) the same answer to a real task does open the push and the master hears it", TK.lane_covered(con, str(proj))[0] is True and "tst-capo" in [n for n, _ in told()[n0:]], str(told()[n0:]))
TK.set_state(con, "si-vero", "cancelled")
con.commit()
con.close()

# ------------------------------------------------------------------ SI4, SI5
d1, d2 = img("sfondo-1.png"), img("sfondo-2.png")
Q2 = "Quale sfondo?"
scelta(Q2, "--option", "Chiaro", "--option", "Scuro", "--files", d1, "--consigliata", "Scuro", "--consiglio", "riposa gli occhi")
t2 = rows()[-1]["id"]
deliver("t-sfondo", [d1])
scan()
rid = next(v["id"] for v in RS._read()["items"].values() if v["tool_id"] == "t-sfondo")
r4 = RL.execute({"op": "result_seen", "arg": rid, "device": "phone", "by": "telefono", "session": None})
T.check("SI4 «Visto» on the result leaves the request open", r4[0] and seen("t-sfondo") == "touch" and (item(t2) or {}).get("kind") == "choice", str((r4, seen("t-sfondo"), item(t2))))
card = item(t2)["card_id"]
deliver("t-sfondo-b", [d1])
scan()
n0 = len(told())
r5 = tap("approval_redo", t2, text="più caldo")
m5 = wait_told(n0 + 1)[n0:]
T.check("SI5 «None, redo»: the session gets the reason as the person's words and how to open the new round; not the master; the images are seen",
        r5[0] and [n for n, _ in m5] == ["grafica"] and CORE._origin_of(m5[0][1])[0] == f"Nessuna delle proposte, rifare: più caldo. Domanda: {Q2}" and f"--di {t2}" in m5[0][1]
        and item(t2) is None and seen("t-sfondo-b") == "answer", str((r5, m5, seen("t-sfondo-b"))))
r5b = scelta("Quale sfondo, più caldo?", "--option", "Sabbia", "--option", "Terra", "--files", d2, "--consigliata", "1", "--consiglio", "caldo", "--di", t2)
i5 = item(t2) or {}
T.check("SI5 the new round is in the same card, with the round before it", r5b[0] == 0 and rows()[-1]["id"] == t2 and i5.get("card_id") == card and i5.get("text") == "Quale sfondo, più caldo?"
        and [g["state"] for g in AT.card_rounds(i5) or []][:1] == ["redo"], str((r5b, i5.get("card_id"), card, AT.card_rounds(i5) if i5 else None))[:900])
n0 = len(told())
r5c = tap("approval_close", t2, text="lascio com'è")
m5c = wait_told(n0 + 1)[n0:]
T.check("SI5 «Close without an ok» cancels it and the session knows, not the master", r5c[0] and rows()[-1]["state"] == "cancelled" and item(t2) is None and [n for n, _ in m5c] == ["grafica"]
        and CORE._origin_of(m5c[0][1])[0].endswith("lascio com'è"), str((r5c, rows()[-1], m5c)))

# ------------------------------------------------------------------ SI6
e1 = img("titolo.png")
deliver("t-titolo", [e1])
scan()
scelta("Quale titolo?", "--option", "Corto", "--option", "Lungo", "--files", e1, "--consigliata", "1", "--consiglio", "si legge")
t6 = rows()[-1]["id"]
n0 = len(told())
con = db()
lines = TK.answer(con, [t6], "Persona", "il corto", choice="Corto", caller="grafica")
con.close()
time.sleep(1)
T.check("SI6 the answer written in the chat closes the choice and marks the images, without a message to the master",
        lines and rows()[-1]["state"] == "done" and item(t6) is None and seen("t-titolo") == "answer" and told()[n0:] == [], str((lines, rows()[-1], seen("t-titolo"), told()[n0:])))

# ------------------------------------------------------------------ SI7
f = {k: img(f"{k}.png") for k in ("ok", "va", "nonva", "regola", "muta")}
for k in f:
    deliver(f"t-{k}", [f[k]])
scan()
for k in ("ok", "regola"):
    real(f"si-{k}", **({"outcome": {"expected": "x", "kind": "custom", "proof": "x"}} if k == "regola" else {}))
for k in ("va", "nonva"):
    real(f"si-{k}")
    task("prova", f"si-{k}", "--build", "b1", "--dove", "home", "--fai", "guarda", "--atteso", "si vede", "--files", f[k])
con = db()
num = {r["task"]: r["n"] for r in con.execute("SELECT task, n FROM prove")}
con.execute("INSERT INTO standing (project, kind, by_, text, inbox_id, created_at, revoked_at) VALUES (?,?,?,?,?,?,NULL)", (os.path.realpath(proj), "custom", "Persona", "sempre", "x", int(time.time())))
con.commit()
con.close()
task("wait-ok", "si-ok", "--what", "pubblico?", "--where", "web", "--files", f["ok"], "--consiglio", "prova")
task("wait-ok", "si-regola", "--what", "pubblico?", "--where", "web", "--files", f["regola"], "--consiglio", "prova")
res = [tap("approve", "si-ok", text="ok"), tap("prova", str(num["si-va"]), result="ok"), tap("prova", str(num["si-nonva"]), result="ko", text="storta")]
state_rule = next(r["state"] for r in rows() if r["id"] == "si-regola")
T.check("SI7 an ok, a test that works and one that does not mark their images as seen; a standing ok, that nobody looked at, does not",
        all(r[0] for r in res) and [seen(f"t-{k}") for k in ("ok", "va", "nonva")] == ["answer"] * 3 and state_rule == "approved" and seen("t-regola") is None,
        str((res, {k: seen(f"t-{k}") for k in f}, state_rule)))
with open(TR, "a") as fh:   # la domanda senza file: la scheda mostra quelli del messaggio che la pone
    ts = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
    fh.write(json.dumps({"type": "assistant", "uuid": "u-q", "timestamp": ts, "cwd": str(proj), "message": {"content": [
        {"type": "text", "text": "Ti chiedo quale."}, {"type": "tool_use", "id": "t-q", "name": "SendUserFile", "input": {"files": [f["muta"]], "caption": "Quale?"}},
        {"type": "tool_use", "id": "t-cmd", "name": "Bash", "input": {"command": "supervisor scelta \"Quale?\" --option A --option B"}}]}}) + "\n")
scan()
RS._load = lambda n, _l=RS._load: AT if n == "cm-attese" else _l(n)
AT._rows = lambda: [{"name": "grafica", "tmux": "grafica", "session_id": SID, "cwd": str(proj), "account": "p", "host": "local", "transcript": str(TR)}]
org = AT.origin({"kind": "choice", "task": "scelta-grafica-26-12-100000", "session": "grafica", "files": None, "text": None}) or {}
n7 = RS.answered_origin("choice", "scelta-grafica-26-12-100000", "grafica", int(time.time()) + 1)
T.check("SI7 a request with no declared file: the images of the message that asked it, the ones the card shows, are seen",
        [x["path"] for x in org.get("_files") or []] == [f["muta"]] and n7 >= 1 and seen("t-muta") == "answer" and seen("t-regola") is None, str((org, n7, seen("t-muta"))))

# ------------------------------------------------------------------ SI8
n = len(rows())
two = ("--option", "A", "--option", "B")
bad = {"no session": scelta("Quale?", *two, "--consigliata", "1", "--consiglio", "x", pane=None),
       "one option": scelta("Quale?", "--option", "A", "--consigliata", "1", "--consiglio", "x"),
       "no advice": scelta("Quale?", *two, "--consigliata", "1"),
       "no file": scelta("Quale?", *two, "--files", str(proj / "manca.png"), "--consigliata", "1", "--consiglio", "x"),
       "private": scelta("Quale?", *two, "--consigliata", "1", "--consiglio", "x", CM_PRIVATE_SESSION="1"),
       "not mine": scelta("Quale?", *two, "--consigliata", "1", "--consiglio", "x", "--di", "si-ok")}
T.check("SI8 no session, one option, no advice, a missing file, a private session, another task's card: an error with its reason and nothing left in the registry",
        all(r[0] != 0 and len(r[2].strip()) > 20 and "Traceback" not in r[2] for r in bad.values()) and len(rows()) == n and "supervisor scelta" in bad["no advice"][2]
        and "manca.png" in bad["no file"][2], json.dumps({k: v for k, v in bad.items()}, ensure_ascii=False)[:1500])
scelta("Da ritirare?", *two, "--consigliata", "1", "--consiglio", "x")
t8 = rows()[-1]["id"]
n0 = len(told())
r8 = scelta("--ritira")
T.check("SI8 --ritira closes the session's open choice, with no message", r8[0] == 0 and rows()[-1]["state"] == "cancelled" and item(t8) is None and told()[n0:] == [], str((r8, rows()[-1])))

# ------------------------------------------------------------------ SI9
for lang, name, others in (("it", "supervisor scelta", ("--option", "--consigliata", "--consiglio", "tutte le opzioni", "Prossimi")), ("en", "supervisor choice", ("--option", "--recommended", "--advice", "every option", "next steps"))):
    kt = (T.PLUGIN / f"kernel_{lang}.md").read_text(encoding="utf-8")
    r13 = next((x for x in kt.splitlines() if x.startswith("13. ")), "")
    T.check(f"SI9 rule 13 of the kernel ({lang}): an image that asks for a choice always opens the card, with every option; under the cap", name in r13 and all(x in r13 for x in others) and len(kt) <= 3900, f"{len(kt)} {r13}")
h = subprocess.run([CLI, "scelta", "--help"], capture_output=True, text=True, env=ENV)
T.check("SI9 help and documentation", h.returncode == 0 and "--option" in h.stdout and "supervisor scelta" in (T.ROOT / "details" / "commands.md").read_text(encoding="utf-8")
        and "supervisor scelta" in (T.ROOT / "details" / "relay.md").read_text(encoding="utf-8"), h.stdout[:200])

tmux("kill-server")
T.rm(tmp)
T.finish()
