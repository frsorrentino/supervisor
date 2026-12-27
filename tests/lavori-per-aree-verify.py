#!/usr/bin/env python3
"""I lavori di una sessione per area, la fila, i file di ogni lavoro e il passato recuperato (contratto 1.184, 27/12/2026,
supervisor-lavori-per-aree-27-12). Nomi inventati.

LA1 stati: done, now, queued, waiting, failed ricavati dal registro; un compito «running» che aspetta la persona (carta, prova,
    pausa) o un fatto esterno e' waiting; annullati, superati e scelte rapide fuori
LA2 area: nel contratto di `task add`, da comando, anche su un compito chiuso; maiuscole e accenti non ne fanno una nuova; la
    nona e' rifiutata con l'elenco; `task add` senza area passa e le stampa; rinomina e ordine; «Altro» in fondo
LA3 sotto i sei lavori, o senza nessuna area, l'elenco e' semplice
LA4 fila: posti 1..n senza buchi attraverso le aree; chi parte esce e gli altri salgono; un nuovo in fondo; primo, ultimo,
    prima, dopo; chi parte e torna in fila tiene il posto
LA5 file: al lavoro iniziato per ultimo; subito dopo la chiusura al lavoro appena chiuso; dopo la domanda alla persona al
    lavoro che l'ha fatta; senza lavoro a nessuno; mai a un annullato; correzione da comando
LA6 recupero: due volte lo stesso file da' lo stesso; fuori da «Fatto», pagella e tabella dei compiti; un errore non scrive niente
LA7 op works: lo stesso oggetto; oltre il tetto escono i fatti piu' vecchi, i conti restano; senza nome ok false; ospite solo
    le sue sessioni; una sessione chiusa, col nome breve o su un altro host
LA8 works_rev cambia quando cambia la risposta e solo allora; assente senza lavori ne' file
LA9 op results: senza arg come prima; per sessione, a pagine senza buchi ne' doppioni; una consegna dal suo id
LA10 transcript n:at=<ora>: la voce di quel momento, come around; prima della conversazione ok false
LA12 la fixture works-sample.json ha la forma della risposta vera, nei tre casi: con le aree, sotto i sei, senza lavori
LA11 il registro di prima si apre, e le letture non cambiano ora ne' passi dei compiti
"""
import importlib.util
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
state, rdir, ws = tmp / "s", tmp / "r", tmp / "ws"
PROJ = tmp / "c" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(ws / "orto"))
for d in (state, rdir, ws / "orto", PROJ):
    d.mkdir(parents=True)
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(state), "default_account": "personal", "workspace": {"root": str(ws)},
                           "accounts": {"personal": {"config_dir": str(tmp / "c")}, "studio": {"config_dir": str(tmp / "c2"), "tmux_prefix": "stu-"}},
                           "relay": {"enabled": True, "dir": str(rdir)}, "registry": {"file": str(tmp / "reg.json"), "good_file": str(tmp / "good.json")}}))
DB = tmp / "tasks.db"
os.environ.update({"CC_SUPERVISOR_CONFIG": str(cfg), "HOME": str(tmp), "CM_HOME": str(tmp), "CM_TASKS_DB": str(DB), "CM_RELAY_NO_PUSH": "1",
                   "CM_PROC_SCAN_PIDS": "", "CM_TMUX_ARGS": f"-L cm-lavori-{os.getpid()}"})
os.environ.pop("CM_TODAY", None)


def load(n):
    sp = importlib.util.spec_from_file_location(n.replace("-", "_"), T.SCRIPTS / f"{n}.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def task(*a, stdin=None):
    r = subprocess.run([sys.executable, str(T.SCRIPTS / "cm-tasks.py"), *a], capture_output=True, text=True, input=stdin, timeout=60)
    return r.returncode, r.stdout, r.stderr


def contract(tid, session="orto", **k):
    t = {"id": tid, "title": f"Titolo {tid}", "short": tid[:28], "plan": None, "type": k.pop("type", "feature"),
         "where": {"project": str(ws / "orto"), "session": session, "host": "local", "account": None},
         "check": {"cmd": "test -d /", "cwd": str(ws), "timeout_s": 10}, "perimeter": [], "lane": "open", "depends_on": [],
         "route": "session", "hold": False, "attempts_max": 1, "data_class": "internal", "requested_by": "prova",
         "outcome": {"expected": f"esito {tid}", "kind": "custom", "proof": "prova"}}
    return json.dumps({"schema_version": 1, "task": {**t, **k}})


def add(tid, *a, **k):
    r = task("add", "-", *a, stdin=contract(tid, **k))
    return r


def sql(q, *a):
    c = sqlite3.connect(DB)
    with c:
        out = c.execute(q, a).fetchall()
    c.close()
    return out


def works(session="orto"):
    rc, out, err = task("works", session, "--json")
    return json.loads(out) if rc == 0 else {"rc": rc, "err": err, "works": [], "areas": [], "counts": {}}


def by_id(d):
    return {w["id"]: w for w in d["works"]}


NOW = int(time.time())
H = 3600


def started(tid, at, state="running"):
    sql("UPDATE tasks SET state=?, updated_at=? WHERE id=?", state, at, tid)
    sql("INSERT INTO steps (task, at, by_, kind, text, next) VALUES (?,?,NULL,'start','started',NULL)", tid, at)


def closed(tid, at, state="done"):
    sql("UPDATE tasks SET state=?, updated_at=? WHERE id=?", state, at, tid)
    if state in ("done", "failed"):
        sql("INSERT INTO results (task, attempt, outcome, reason, proof, perimeter, at, accepted) VALUES (?,1,?,'x','{\"kind\":\"check\",\"value\":\"x\"}',NULL,?,1)",
            tid, "green" if state == "done" else "red", at)


def pause(tid, at, waits=None, until=None, reason="in fila dopo l'altro", end=None):
    sql("INSERT INTO pauses (task, at, by_, reason, resumed_at, waits, recheck) VALUES (?,?,NULL,?,?,?,?)", tid, at, reason, end, waits, until)


# ------------------------------------------------------------------ LA1
for t in ("fatto-1", "in-corso", "in-fila", "carta", "prova", "attesa", "esterna", "riposo", "fallito", "annullato", "superato", "approvato", "fermo-ok"):
    add(t)
add("scelta", type="scelta-rapida")
started("fatto-1", NOW - 20 * H); closed("fatto-1", NOW - 19 * H)
started("in-corso", NOW - 2 * H)
started("carta", NOW - 9 * H, "awaiting_ok")
sql("INSERT INTO approvals (task, at, what, where_) VALUES ('carta', ?, 'pubblicare la 2', 'negozio')", NOW - 8 * H)
started("prova", NOW - 12 * H)
sql("INSERT INTO prove (task, build, dove, fai, atteso, at) VALUES ('prova','b1','home','Apri la serra','si apre',?)", NOW - 11 * H)
started("attesa", NOW - 15 * H); pause("attesa", NOW - 14 * H, "person", reason="Serve la chiave")
pause("esterna", NOW - 3 * H, "external", NOW + 90 * H, "Dopo le feste")
started("riposo", NOW - 7 * H); pause("riposo", NOW - 6 * H, "standby")
started("fallito", NOW - 30 * H); closed("fallito", NOW - 29 * H, "failed")
closed("annullato", NOW - 5 * H, "cancelled"); closed("superato", NOW - 5 * H, "superseded")
started("approvato", NOW - 5 * H, "approved")
sql("UPDATE tasks SET state='approved' WHERE id='fermo-ok'")
closed("scelta", NOW - H)
d = works()
w = by_id(d)
st = {k: v["state"] for k, v in w.items()}
T.check("LA1 the states come from the registry: done, now, queued, waiting, failed; cancelled, superseded and quick choices are out",
        st == {"fatto-1": "done", "in-corso": "now", "approvato": "now", "in-fila": "queued", "riposo": "queued", "fermo-ok": "queued", "carta": "waiting",
               "prova": "waiting", "attesa": "waiting", "esterna": "waiting", "fallito": "failed"}, str(st) + str(d.get("err")))
T.check("LA1 waits: the person (card, test, pause) or an external fact with its date; the session is who waits; the others none",
        w and w["carta"]["waits"] == {"on": "person", "who": "orto", "until": None, "text": "pubblicare la 2"} and w["prova"]["waits"]["text"] == "Apri la serra"
        and w["attesa"]["waits"]["on"] == "person" and w["esterna"]["waits"] == {"on": "external", "who": "orto", "until": NOW + 90 * H, "text": "Dopo le feste"}
        and all(v["waits"] is None for v in w.values() if v["state"] != "waiting"), str(w.get("carta")) + str(w.get("esterna")))
T.check("LA1 at when closed, since when started, chat_at where to open the chat, text the expected outcome, place only in the queue",
        w and w["fatto-1"]["at"] == NOW - 19 * H and w["fatto-1"]["since"] is None and w["in-corso"]["since"] == NOW - 2 * H and w["in-corso"]["at"] is None
        and w["fatto-1"]["chat_at"] == NOW - 19 * H and w["in-corso"]["chat_at"] == NOW - 2 * H and w["carta"]["chat_at"] == NOW - 8 * H and w["in-fila"]["chat_at"] is None
        and w["fatto-1"]["text"] == "esito fatto-1" and all((v["place"] is not None) == (v["state"] == "queued") for v in w.values()), str(w.get("fatto-1")))
T.check("LA1 order: done, now, queue, waiting, failed; counts add up",
        [k for i, k in enumerate(x["state"] for x in d["works"]) if i == 0 or d["works"][i - 1]["state"] != k] == ["done", "now", "queued", "waiting", "failed"]
        and d["counts"] == {"done": 1, "now": 2, "queued": 3, "waiting": 4, "failed": 1}, str(d.get("counts")))
T.check("LA3 no work has an area: a plain list, area null everywhere", d["works"] and d["areas"] == [] and all(x["area"] is None for x in d["works"]), str(d["areas"]))

# ------------------------------------------------------------------ LA2
before = sql("SELECT id, updated_at, contract FROM tasks ORDER BY id")
nsteps = sql("SELECT COUNT(*) FROM steps")
r1 = task("area", "fatto-1", "Serra")
r2 = task("area", "in-corso", "in-fila", "SÈRRA ")
d = works(); w = by_id(d)
T.check("LA2 an area on a closed task too; case and accents do not make a new one; «Altro» last holds the rest",
        r1[0] == 0 and r2[0] == 0 and w and w["fatto-1"]["area"] == w["in-corso"]["area"] == w["in-fila"]["area"] == "Serra" and w["carta"]["area"] == "Altro"
        and [a["name"] for a in d["areas"]] == ["Serra", "Altro"] and d["areas"][0] == {"name": "Serra", "done": 1, "now": 1, "queued": 1, "waiting": 0, "failed": 0}, str(r1) + str(r2) + str(d["areas"]))
T.check("LA2 setting an area is not progress: the task keeps its time, its steps and its contract",
        r1[0] == 0 and sql("SELECT id, updated_at, contract FROM tasks ORDER BY id") == before and sql("SELECT COUNT(*) FROM steps") == nsteps, "")
rc, out, err = add("con-area", area="  Pozzo   nuovo ")
rn, on, en = add("senza-area")
T.check("LA2 task add takes task.area; without one, in a session that has areas, it goes in and prints them",
        rc == 0 and by_id(works()).get("con-area", {}).get("area") == "Pozzo nuovo" and rn == 0 and on.splitlines()[:1] == ["senza-area"] and "Serra" in on and "Pozzo nuovo" in on
        and "Serra" not in out, f"{rc} {err} {on}")
T.check("LA2 task show carries the area; the shared schema of the contract stays as it is",
        json.loads(task("show", "con-area", "--json")[1] or "{}").get("area") == "Pozzo nuovo"
        and "area" not in json.loads((T.PLUGIN / "schemas" / "task-contract.v1.json").read_text())["$defs"]["task"]["properties"], "")
bad = [add("lunga", area="x" * 25), add("vuota", area=" "), add("numero", area=3), task("area", "in-fila", "x" * 25), task("area", "non-esiste", "Serra")]
T.check("LA2 1-24 characters: longer, empty or not a text are refused and nothing is written",
        all(b[0] != 0 for b in bad) and "24" in bad[0][2] and not sql("SELECT 1 FROM tasks WHERE id IN ('lunga','vuota','numero')"), str(bad))
for i, t in enumerate(("carta", "prova", "attesa", "esterna", "riposo", "fallito")):
    task("area", t, f"Zona {i}")
nine = task("area", "approvato", "Nona")
nine_add = add("nono", area="Nona")
T.check("LA2 at most eight: the ninth is refused with the ones there are, from task add too; «Altro» is not counted",
        nine[0] != 0 and all(x in nine[2] for x in ("Serra", "Pozzo nuovo", "Zona 5")) and nine_add[0] == 2 and "Serra" in nine_add[2]
        and not sql("SELECT 1 FROM tasks WHERE id='nono'") and len([a for a in works()["areas"] if a["name"] != "Altro"]) == 8 and works()["areas"][-1]["name"] == "Altro", str(nine) + str(nine_add))
o1 = task("areas", "orto", "--order", "Zona 5|pozzo nuovo")
n1 = [a["name"] for a in works()["areas"]]
o2 = task("areas", "orto", "--rename", "zona 5", "Vasca")
d = works()
T.check("LA2 order and rename of a whole area", o1[0] == 0 and n1[:3] == ["Zona 5", "Pozzo nuovo", "Serra"] and o2[0] == 0
        and [a["name"] for a in d["areas"]][:2] == ["Vasca", "Pozzo nuovo"] and by_id(d)["fallito"]["area"] == "Vasca" and "Zona 5" not in str(d), str(o1) + str(o2) + str(n1))
x1 = task("areas", "orto", "--order", "Mai vista"), task("areas", "orto", "--rename", "Mai vista", "Altra")
none = task("area", "attesa", "--none")
T.check("LA2 an unknown area is refused; --none puts the work back in «Altro» and frees the place",
        all(x[0] != 0 for x in x1) and none[0] == 0 and by_id(works())["attesa"]["area"] == "Altro" and task("area", "approvato", "Nona")[0] == 0, str(x1) + str(none))

# ------------------------------------------------------------------ LA3
for i in range(5):
    add(f"poco-{i}", session="poco", area="Semi")
T.check("LA3 under six works no areas; with six they come", works("poco")["areas"] == [] and all(x["area"] is None for x in works("poco")["works"]) and len(works("poco")["works"]) == 5
        and add("poco-5", session="poco")[0] == 0 and [a["name"] for a in works("poco")["areas"]] == ["Semi", "Altro"], str(works("poco")["areas"]))

# ------------------------------------------------------------------ LA4
for i in range(1, 6):
    add(f"f{i}", session="fila", area="Uno" if i % 2 else "Due")


def queue(session="fila"):
    q = sorted((x for x in works(session)["works"] if x["state"] == "queued"), key=lambda x: x["place"])
    return [x["id"] for x in q] if [x["place"] for x in q] == list(range(1, len(q) + 1)) else ["holes"]


q0 = queue()
task("place", "f4", "--first"); q1 = queue()
task("place", "f1", "--last"); q2 = queue()
task("place", "f5", "--before", "f2"); q3 = queue()
task("place", "f4", "--after", "f3"); q4 = queue()
add("f6", session="fila"); q5 = queue()
T.check("LA4 one queue across the areas: first, last, before, after; a new one at the end",
        q0 == ["f1", "f2", "f3", "f4", "f5"] and q1 == ["f4", "f1", "f2", "f3", "f5"] and q2 == ["f4", "f2", "f3", "f5", "f1"] and q3 == ["f4", "f5", "f2", "f3", "f1"]
        and q4 == ["f5", "f2", "f3", "f4", "f1"] and q5 == ["f5", "f2", "f3", "f4", "f1", "f6"], str((q0, q1, q2, q3, q4, q5)))
task("start", "f2"); q6 = queue()
task("place", "f6", "--first"); q7 = queue()
task("pause", "f2", "--reason", "dopo"); q8 = queue()
task("done", "f3"); q9 = queue()
T.check("LA4 a started one leaves and the others go up; back in the queue it has its place again; a closed one leaves no gap",
        q6 == ["f5", "f3", "f4", "f1", "f6"] and q7 == ["f6", "f5", "f3", "f4", "f1"] and q8 == ["f6", "f5", "f2", "f3", "f4", "f1"] and q9 == ["f6", "f5", "f2", "f4", "f1"], str((q6, q7, q8, q9)))
b4 = task("place", "f3", "--first"), task("place", "f1", "--after", "in-fila"), task("place", "f1"), task("place", "f1", "--after", "f1")
T.check("LA4 a closed one, one of another session, no place or itself: refused, the queue stays", all(x[0] != 0 for x in b4) and queue() == q9, str(b4))
add("g1", session="altra"); add("g2", session="altra")
task("place", "f6", "--first"); task("start", "f6", "--session", "altra"); task("pause", "f6", "--reason", "x")
T.check("LA4 a task that moves to another session goes to the end of its queue", queue("altra") == ["g1", "g2", "f6"], str(queue("altra")))

# ------------------------------------------------------------------ LA5
DAY = NOW - 3 * 86400
for t in ("a", "b", "c", "via", "vecchio"):
    add(f"file-{t}", session="file")
started("file-vecchio", DAY - 20 * 86400)
sql("INSERT INTO prove (task, build, dove, fai, atteso, at) VALUES ('file-vecchio','b1','home','Apri','ok',?)", DAY - 19 * 86400)
started("file-a", DAY); closed("file-a", DAY + 1000)
started("file-b", DAY + 3000); started("file-c", DAY + 3500); closed("file-c", DAY + 4000)
pause("file-b", DAY + 5000, end=DAY + 8000)
sql("UPDATE tasks SET state='awaiting_ok' WHERE id='file-b'")
sql("INSERT INTO approvals (task, at, what, where_) VALUES ('file-b', ?, 'quale', '-')", DAY + 9000)
started("file-via", DAY + 20000); closed("file-via", DAY + 21000, "cancelled")


def item(rid, at, session="file", key=None, seen=True, version=1, kind="image", tmux=None, pad=0):
    return {"id": rid, "sid": "s1", "tool_id": rid, "session": session, "tmux": tmux or session, "host": "local", "project": "orto", "key": key or rid, "title": rid,
            "title_key": rid, "kind": kind, "mime": "image/png", "path": f"/x/{rid}.png", "size": 1, "mtime": 1, "at": at, "duration_s": 12.5 if kind == "video" else None,
            "version": version, "changed": None, "caption": "c" * pad, "files": [], "seen_at": at if seen else None, "notes": []}


def index(items):
    (rdir / "results.json").write_text(json.dumps({"v": 1, "items": {x["id"]: x for x in items}, "files": {}, "rules": 2, "created": 1, "scan_at": NOW + 9999}))


ITEMS = [item("prima", DAY - 5), item("a1", DAY + 500, kind="video"), item("a2", DAY + 1012), item("tardi", DAY + 1000 + 1200), item("c1", DAY + 3600), item("b1", DAY + 4100),
         item("in-pausa", DAY + 6500), item("b2", DAY + 8500), item("b3", DAY + 9008), item("dopo-domanda", DAY + 9000 + 3000), item("di-via", DAY + 20500), item("di-via2", DAY + 21005),
         item("v1", DAY + 600, key="k", seen=False), item("v2", DAY + 700, key="k", seen=False, version=2), item("altrui", DAY + 500, session="orto")]
index(ITEMS)


def files_of(session="file"):
    return {x["id"]: [f["id"] for f in x["files"]] for x in works(session)["works"] if x["files"]}


f5 = files_of()
T.check("LA5 a file goes to the last started work; just after a closing to the one just closed; just after a question to the one that asked; otherwise, or in a cancelled one, to none",
        f5 == {"file-a": ["a1", "v1", "v2", "a2"], "file-c": ["c1"], "file-b": ["b1", "b2", "b3"]}, str(f5))
d = works("file"); fa = {f["id"]: f for x in d["works"] for f in x["files"]}
T.check("LA5 id, kind, duration and seen: only the last version not seen is unseen, as n_unseen; files_total counts them all",
        fa and fa["a1"] == {"id": "a1", "kind": "video", "duration_s": 12.5, "seen": True} and fa["v2"]["seen"] is False and fa["v1"]["seen"] is True and d["files_total"] == 14, str(d.get("files_total")) + str(fa.get("v1")))
l1 = task("work-file", "tardi", "a1", "--work", "file-c"), task("work-file", "c1", "--work", "none")
f6 = files_of()
l2 = task("work-file", "tardi", "a1", "c1", "--work", "auto")
T.check("LA5 a command corrects it: to another work, to none, back to the computed one; an unknown file or work is refused",
        all(x[0] == 0 for x in l1 + (l2,)) and f6.get("file-c") == ["a1", "tardi"] and "c1" not in str(f6) and "a1" not in f6["file-a"] and files_of() == f5
        and task("work-file", "mai", "--work", "file-a")[0] != 0 and task("work-file", "a1", "--work", "mai")[0] != 0, str(l1) + str(f6))

# ------------------------------------------------------------------ LA6
rec = {"v": 1, "session": "file", "made_at": "2026-01-10T10:00:00+01:00", "areas": ["Muro", "Tetto", "Vuota"],
       "tasks": [{"id": "file-a", "area": "Tetto", "files_add": ["tardi"]}, {"id": "file-b", "area": "Muro", "files_add": []}],
       "queue": [], "past": [{"area": "Muro", "short": "Fondamenta del capanno grande", "done_at": time.strftime("%Y-%m-%d", time.localtime(DAY - 5)), "files": ["prima"]},
                             {"area": "Tetto", "short": "Grondaia", "done_at": "2026-01-03", "files": []}]}
snap = [sql(f"SELECT * FROM {t} ORDER BY 1") for t in ("tasks", "results", "closures", "steps")]
pag, day = task("pagella")[1], task("closed", "2026-01-03", "--json")[1]
rf = tmp / "rec.json"
rf.write_text(json.dumps(rec))
i1 = task("works-import", str(rf)); d1 = works("file")
i2 = task("works-import", str(rf)); d2 = works("file")
d1.pop("at", None); d2.pop("at", None)
past = [x for x in d1["works"] if x["id"].startswith("past-")]
T.check("LA6 the recovery brings areas in order, past works with title, day and files, and file corrections; an empty area does not show",
        i1[0] == 0 and [a["name"] for a in d1["areas"]] == ["Muro", "Tetto", "Altro"] and [(x["area"], x["short"], x["state"], x["text"], x["chat_at"]) for x in past]
        == [("Tetto", "Grondaia", "done", None, None), ("Muro", "Fondamenta del capanno grande", "done", None, None)] and past[1]["at"] == DAY - 5
        and time.strftime("%Y-%m-%d %H", time.localtime(past[0]["at"])) == "2026-01-03 12" and [f["id"] for f in past[1]["files"]] == ["prima"]
        and "tardi" in [f["id"] for f in by_id(d1)["file-a"]["files"]], str(i1) + str(past) + str(d1["areas"]))
T.check("LA6 twice the same file changes nothing", i2[0] == 0 and past and d1 == d2, str(i2))
T.check("LA6 the past stays out of the tasks: registry, «Done» of the day and report card as before",
        i1[0] == 0 and [sql(f"SELECT * FROM {t} ORDER BY 1") for t in ("tasks", "results", "closures", "steps")] == snap and task("pagella")[1] == pag and task("closed", "2026-01-03", "--json")[1] == day, "")
rf.write_text(json.dumps(dict(rec, past=rec["past"][:1], areas=["Muro", "Tetto"])))
i3 = task("works-import", str(rf))
T.check("LA6 a corrected file replaces the past of that session", i3[0] == 0 and len([x for x in works("file")["works"] if x["id"].startswith("past-")]) == 1, str(i3))
keep = works("file"); keep.pop("at", None)
bads = [dict(rec, tasks=[{"id": "mai", "area": "Muro", "files_add": []}]), dict(rec, tasks=[{"id": "in-corso", "area": "Muro", "files_add": []}]), dict(rec, areas=[f"A{i}" for i in range(9)]),
        dict(rec, past=[dict(rec["past"][0], area="Ignota")]), dict(rec, past=[dict(rec["past"][0], done_at="ieri")]), dict(rec, past=[rec["past"][1], rec["past"][1]]),
        dict(rec, tasks=[{"id": "file-a", "area": "Tetto", "files_add": ["prima"]}]), {"v": 2}]
rcs = []
for b in bads:
    rf.write_text(json.dumps(b))
    rcs.append(task("works-import", str(rf)))
after = works("file"); after.pop("at", None)
T.check("LA6 an error (unknown task, another session's, nine areas, unknown area, bad day, a work twice, a file in two works) says what and writes nothing",
        all(r[0] not in (0,) and r[2].strip() and "Traceback" not in r[2] for r in rcs) and after == keep, str([r[2][:80] for r in rcs]))

# ------------------------------------------------------------------ LA7
RL = load("cm-relay")
RL.write_json(rdir / "last-state.json", {"names": {"bottega": "stu-bottega"}})


def op(**c):
    return RL.execute({"session": None, "arg": None, **c})


def body(r):
    return json.loads(r[1]) if r[0] else {}


g, cli = body(op(op="works", arg="file")), works("file")
g.pop("at", None); cli.pop("at", None)
T.check("LA7 op works gives the object of the command; offered after handoffs, a passive read; without a name ok false",
        g and g == cli and op(op="works")[0] is False and "works" in RL.PASSIVE_OPS and RL.offered_ops()[RL.offered_ops().index("handoffs") + 1] == "works", str(op(op="works", arg="file"))[:200])
add("bot-1", session="stu-bottega"); add("rem-1", session="win:campo")
T.check("LA7 a closed session by its short name, one of another host, one with nothing",
        [x["id"] for x in body(op(op="works", arg="bottega")).get("works", [])] == ["bot-1"] and [x["id"] for x in body(op(op="works", arg="win:campo")).get("works", [])] == ["rem-1"]
        and body(op(op="works", arg="nessuna")).get("works") == [], str(op(op="works", arg="bottega"))[:200])
for i in range(400):
    sql("INSERT INTO tasks SELECT ?, plan, project, 'tanti', title, lane, 'done', contract, created_at, ? FROM tasks WHERE id='in-fila'", f"tanti-{i:03d}", NOW - 86400 * 2 + i)
for i in range(40):
    sql("INSERT INTO tasks SELECT ?, plan, project, 'tanti', title, lane, 'assigned', contract, created_at, ? FROM tasks WHERE id='in-fila'", f"aperto-{i:03d}", NOW)
r7 = op(op="works", arg="tanti"); b7 = body(r7)
ids7 = [x["id"] for x in b7.get("works", [])]
T.check("LA7 past the limit the oldest done leave first: more true, the counts whole, every open work there; the command has no limit",
        b7.get("more") is True and len(r7[1].encode()) <= RL.TRANSCRIPT_MAX_BYTES and b7["counts"]["done"] == 400 and sum(i.startswith("aperto") for i in ids7) == 40
        and ids7[0] > "tanti-000" and "tanti-399" in ids7 and len(works("tanti")["works"]) == 440 and works("tanti")["more"] is False, f"{len(r7[1])} {ids7[:2]}")
share = {"gid": "g1", "folder": str(ws / "orto"), "name": "Ospite", "settings": {}}
_jc = RL._json_cmd
RL._json_cmd = lambda *a, **k: [{"tmux": "file", "name": "file", "cwd": str(ws / "orto"), "status": "idle"}, {"tmux": "orto", "name": "orto", "cwd": str(tmp), "status": "idle"}] if a[:1] == ("sessions",) else _jc(*a, **k)
ga, gb, gc = (RL.guest_execute(share, {"op": "works", "arg": a}) for a in ("file", "orto", None))
gd = RL.guest_execute(share, {"op": "works", "session": "file", "arg": "orto"})
RL._json_cmd = _jc
T.check("LA7 a guest reads only the sessions of the shared folder, whatever field names them", ga[0] is True and gb[0] is False and gc[0] is False and gd[0] is False, str((ga[1][:80], gb, gc, gd[1][:80])))

# ------------------------------------------------------------------ LA8
S = load("cm-relay-state")
rows = [{"tmux": "file", "name": "file"}, {"tmux": "vuota", "name": "vuota"}, {"tmux": "orto", "name": "orto"}]


def revs():
    return getattr(RL, "works_revs", lambda r: {})(rows)


v0, v0b = revs(), revs()
T.check("LA8 works_rev per session, eight hex characters, still while nothing changes; absent with no work and no file",
        set(v0) == {"file", "orto"} and all(len(x) == 8 and int(x, 16) >= 0 for x in v0.values()) and v0 == v0b, str(v0))
seq = [v0.get("file")]
for step in (lambda: add("file-nuovo", session="file"), lambda: task("area", "file-c", "Tetto"), lambda: task("work-file", "c1", "--work", "none"),
             lambda: load("cm-results").seen("v2")):
    step()
    seq.append(revs().get("file"))
T.check("LA8 it changes with the state, the area, the files and seen, and only for that session", len(set(seq)) == 5 and revs().get("orto") == v0.get("orto"), str(seq))
_row = {"name": "file", "tmux": "file", "cwd": str(ws / "orto"), "status": "idle", "account": "personal"}
T.check("LA8 /state: sessions[].works_rev, absent without one", S.build_session(_row, {"works_rev": {"file": "0a1b2c3d"}}).get("works_rev") == "0a1b2c3d" and "works_rev" not in S.build_session(_row, {}), "")

# ------------------------------------------------------------------ LA9
base = body(op(op="results"))
one = body(op(op="results", arg="session=orto"))
T.check("LA9 results without arg as before; by session only its groups, n_unseen its own",
        set(base) == {"groups", "n_unseen", "more"} and [x["id"] for gr in one.get("groups", []) for x in gr["items"]] == ["altrui"] and one["n_unseen"] == 0 and one["more"] is False, str(one)[:200])
single, miss = body(op(op="results", arg="id=v1")), op(op="results", arg="id=mai")
T.check("LA9 one delivery by its id, same shape, with the versions of its work; an unknown one ok false; an unknown arg ok false",
        len(single.get("groups", [])) == 1 and [x["id"] for x in single["groups"][0]["items"]] == ["v1"] and single["groups"][0]["items"][0]["versions"] == 2
        and single["groups"][0]["items"][0]["path"] == "/x/v1.png" and miss[0] is False and op(op="results", arg="boh")[0] is False, str(single)[:200])
index([item(f"n{i:03d}", DAY + (i // 3) * 10, session="molti", pad=400, seen=i % 7 != 0) for i in range(240)] + [item("fuori", DAY)])
got, arg, pages = [], "session=molti", 0
while arg and pages < 20:
    r9 = op(op="results", arg=arg); p9 = body(r9); pages += 1
    got += [x["id"] for gr in p9.get("groups", []) for x in gr["items"]]
    if not r9[0] or len(r9[1].encode()) > RL.TRANSCRIPT_MAX_BYTES or bool(p9["more"]) != ("next" in p9):
        got.append("bad")
    arg = f"session=molti&before={p9['next']}" if p9.get("more") else None
T.check("LA9 page after page every delivery once, no gap at equal times", pages > 1 and sorted(got) == [f"n{i:03d}" for i in range(240)], f"{pages} {len(got)}")

# ------------------------------------------------------------------ LA10
iso = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")  # noqa: E731
tr = PROJ / "aaaa1111-0000-4000-8000-0000000000a1.jsonl"
tr.write_text("".join(json.dumps({"type": "assistant", "uuid": f"u{i}", "timestamp": iso(DAY + i * 60), "message": {"role": "assistant", "content": [{"type": "text", "text": f"voce {i}"}]}}) + "\n" for i in range(60)))


def at(t, n=5):
    return RL.transcript_read(str(tr), n, "at", str(t))


ta = body(at(DAY + 30 * 60 - 20))
T.check("LA10 transcript n:at=<epoch>: around the first entry from that time on, anchor its id; past the end the last one",
        ta.get("anchor") == "u30.0" and "u30.0" in [e["id"] for e in ta["entries"]] and len(ta["entries"]) == 5 and ta["more"] and ta["more_after"] and body(at(DAY + 10 ** 6)).get("anchor") == "u59.0", str(ta)[:200])
T.check("LA10 before the conversation ok false; the op takes the arg", at(DAY - 9999)[0] is False
        and body(op(op="transcript", arg=f"5:at={DAY + 600}", sid=tr.stem)).get("anchor") == "u10.0", str(at(DAY - 9999)) + str(op(op="transcript", arg=f"5:at={DAY + 600}", sid=tr.stem))[:200])

# ------------------------------------------------------------------ LA12
fx, real = json.loads((T.ROOT / "tests" / "fixtures" / "relay" / "works-sample.json").read_text()), works("file")
shape = lambda x: {"top": set(x), "counts": set(x["counts"]), "areas": {frozenset(a) for a in x["areas"]}, "works": {frozenset(v) for v in x["works"]},  # noqa: E731
                   "files": {frozenset(f) for v in x["works"] for f in v["files"]}}
sums = lambda x: all(x["counts"][k] == sum(v["state"] == k for v in x["works"]) and (not x["areas"] or x["counts"][k] == sum(a[k] for a in x["areas"])) for k in x["counts"])  # noqa: E731
T.check("LA12 the fixture has the shape of a real answer and its numbers add up, with areas, under six and with no works",
        shape(fx["with_areas"]) == shape(real) and sums(real) and all(sums(fx[k]) and set(fx[k]) == set(real) for k in ("with_areas", "under_six", "no_works"))
        and not fx["under_six"]["areas"] and set(fx["with_areas"]["works"][7]["waits"]) == {"on", "who", "until", "text"}, str(shape(real)))

# ------------------------------------------------------------------ LA11
old = tmp / "old.db"
c = sqlite3.connect(DB)
o = sqlite3.connect(old)
for (s,) in c.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name IN ('tasks','steps')"):
    o.execute(s)
o.executemany("INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?,?,?)", c.execute("SELECT * FROM tasks WHERE session='orto'").fetchall())
o.commit(); o.close(); c.close()
os.environ["CM_TASKS_DB"] = str(old)
was = works("orto")
os.environ["CM_TASKS_DB"] = str(tmp / "assente.db")
RL2 = load("cm-relay")
no_reg = RL2.execute({"op": "works", "session": None, "arg": "molti"})
T.check("LA11 a registry from before opens; without a registry the answer has only the files, and none is created",
        len(was["works"]) > 10 and no_reg[0] and json.loads(no_reg[1])["works"] == [] and json.loads(no_reg[1])["files_total"] == 240 and not (tmp / "assente.db").exists(), str(was.get("err")) + str(no_reg)[:200])
T.finish()
