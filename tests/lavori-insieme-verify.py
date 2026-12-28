#!/usr/bin/env python3
"""I lavori di tutte le sessioni in una risposta sola (contratto 1.188, 28/12/2026, supervisor-lavori-insieme-28-12). Nomi inventati.

LI1 `task works --all --json`: le sessioni con un lavoro aperto o chiuso oggi, e di ognuna solo quelli, uguali a quelli della
    vista singola; ieri; niente di vecchio, niente senza sessione, una sessione una volta sola; `name` come nello stato
LI2 copertina: l'ultimo lavoro finito che ha un'immagine da mostrare, anche di giorni prima; mai un documento ne' un file
    sparito senza anteprima
LI3 «in verifica»: `checking` mentre gira il controllo vero, via quando finisce; il segno di un processo morto non vale
LI4 «stanotte»: `night add --task`, o l'unico compito aperto nominato nella voce; due nomi non dicono quale
LI5 rev: ferma se non cambia niente, diversa quando cambia la risposta, uguale nella op e nello stato; cambia a mezzanotte
LI6 op works_all: lo stesso oggetto, offerta dopo works, una lettura; oltre il tetto perde i testi della fila; mai a un ospite
LI7 la fixture ha la forma della risposta vera
"""
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
state, rdir, ws = tmp / "s", tmp / "r", tmp / "ws"
for d in (state, rdir, ws / "orto"):
    d.mkdir(parents=True)
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(state), "default_account": "personal", "workspace": {"root": str(ws)},
                           "accounts": {"personal": {"config_dir": str(tmp / "c")}, "studio": {"config_dir": str(tmp / "c2"), "tmux_prefix": "stu-"}},
                           "night": {"queue_file": str(tmp / "night.jsonl"), "done_file": str(tmp / "night-done.jsonl")},
                           "relay": {"enabled": True, "dir": str(rdir)}, "registry": {"file": str(tmp / "reg.json"), "good_file": str(tmp / "good.json")}}))
DB = tmp / "tasks.db"
os.environ.update({"CC_SUPERVISOR_CONFIG": str(cfg), "HOME": str(tmp), "CM_HOME": str(tmp), "CM_TASKS_DB": str(DB), "CM_RELAY_NO_PUSH": "1",
                   "CM_PROC_SCAN_PIDS": "", "CM_TMUX_ARGS": f"-L cm-insieme-{os.getpid()}"})
os.environ.pop("CM_TODAY", None)


def load(n):
    sp = importlib.util.spec_from_file_location(n.replace("-", "_"), T.SCRIPTS / f"{n}.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def run(script, *a, stdin=None):
    r = subprocess.run([sys.executable, str(T.SCRIPTS / f"{script}.py"), *a], capture_output=True, text=True, input=stdin, timeout=60)
    return r.returncode, r.stdout, r.stderr


def task(*a, stdin=None):
    return run("cm-tasks", *a, stdin=stdin)


def add(tid, session="orto", cmd="test -d /", text=None):
    r = task("add", "-", stdin=json.dumps({"schema_version": 1, "task": {
        "id": tid, "title": f"Titolo {tid}", "short": tid[:28], "plan": None, "type": "feature", "where": {"project": str(ws / "orto"), "session": session, "host": "local", "account": None},
        "check": {"cmd": cmd, "cwd": str(ws), "timeout_s": 30}, "perimeter": [], "lane": "open", "depends_on": [], "route": "session", "hold": False, "attempts_max": 3,
        "data_class": "internal", "requested_by": "prova", "outcome": {"expected": text or f"esito {tid}", "kind": "custom", "proof": "prova"}}}))
    if r[0] != 0:
        raise SystemExit(f"add {tid}: {r}")


def sql(q, *a):
    c = sqlite3.connect(DB)
    with c:
        out = c.execute(q, a).fetchall()
    c.close()
    return out


def closed(tid, at, state_="done", took=100):
    sql("INSERT INTO steps (task, at, by_, kind, text, next) VALUES (?,?,NULL,'start','started',NULL)", tid, at - took)
    sql("UPDATE tasks SET state=?, updated_at=? WHERE id=?", state_, at, tid)
    sql("INSERT INTO results (task, attempt, outcome, reason, proof, perimeter, at, accepted) VALUES (?,1,?,'x','{\"kind\":\"check\",\"value\":\"x\"}',NULL,?,1)",
        tid, "green" if state_ == "done" else "red", at)


def every():
    rc, out, err = task("works", "--all", "--json")
    return json.loads(out) if rc == 0 else {"err": err, "sessions": [], "yesterday": None, "rev": None}


def one(name):
    return json.loads(task("works", name, "--json")[1] or '{"works": []}')


def of(d, name):
    return next((s for s in d["sessions"] if s["session"] == name), {"works": []})


NOW = int(time.time())
g = time.localtime(NOW)
TODAY, YESTERDAY = (int(time.mktime((g.tm_year, g.tm_mon, g.tm_mday - n, 0, 0, 0, 0, 0, -1))) for n in (0, 1))
OLD = YESTERDAY - 5 * 86400

# ------------------------------------------------------------------ LI1
for t in ("aperto-1", "aperto-2", "corso", "oggi", "rosso", "ieri-1", "ieri-tardi", "vecchio"):
    add(t)
for t, s in (("solo-vecchio", "ferma"), ("solo-ieri", "ieri"), ("remoto", "win:campo"), ("corto", "bottega"), ("lungo", "stu-bottega"), ("vetrina-1", "stu-vetrina")):
    add(t, session=s)
closed("oggi", TODAY); closed("rosso", TODAY, "failed", took=5000); closed("ieri-1", YESTERDAY); closed("ieri-tardi", TODAY - 1); closed("vecchio", OLD)
closed("solo-vecchio", OLD); closed("solo-ieri", TODAY - 1)
task("start", "corso")
d = every()
got = {s["session"]: {w["id"] for w in s["works"]} for s in d["sessions"]}
T.check("LI1 supervisor-lavori-insieme-28-12: the sessions with a work open or closed today, and only those works; from the first second of the day; one session once, under its full name",
        got == {"orto": {"aperto-1", "aperto-2", "corso", "oggi", "rosso"}, "win:campo": {"remoto"}, "stu-bottega": {"corto", "lungo"}, "stu-vetrina": {"vetrina-1"}}
        and len(d["sessions"]) == len(got), str(got) + str(d.get("err")))
alone = {w["id"]: w for w in one("orto")["works"]}
T.check("LI1 each work is the one of the session's own view, field by field", d["sessions"] and all(w == alone[w["id"]] for w in of(d, "orto")["works"]) and len(alone) == 8, "")
T.check("LI1 yesterday: the done ones of the day before, of every session, up to its last second; a failed one of today and the old ones are not in it", d["yesterday"] == 3, str(d["yesterday"]))
T.check("LI1 name is the one of /state.sessions[].name, without the prefix of the account", {s["session"]: s.get("name") for s in d["sessions"]}
        == {"orto": "orto", "win:campo": "win:campo", "stu-bottega": "bottega", "stu-vetrina": "vetrina"}, str([s.get("name") for s in d["sessions"]]))
txt = task("works", "--all")
T.check("LI1 without --json a line for each session; --all with a session is refused", txt[0] == 0 and "ieri: 3" in txt[1] and "orto" in txt[1] and task("works", "--all", "orto")[0] != 0, str(txt))

# ------------------------------------------------------------------ LI2
pics = tmp / "pics"
pics.mkdir()
(rdir / "thumbs").mkdir(exist_ok=True)


def item(rid, at, kind="image", ext="png", there=True):
    p = pics / f"{rid}.{ext}"
    if there:
        p.write_bytes(b"x")
    return {"id": rid, "sid": "s1", "tool_id": rid, "session": "orto", "tmux": "orto", "host": "local", "project": "orto", "key": rid, "title": rid, "title_key": rid, "kind": kind,
            "mime": "image/png", "path": str(p), "size": 1, "mtime": 1, "at": at, "duration_s": None, "version": 1, "changed": None, "caption": "", "files": [], "seen_at": at, "notes": []}


def index(items):
    (rdir / "results.json").write_text(json.dumps({"v": 1, "items": {x["id"]: x for x in items}, "files": {}, "rules": 2, "created": 1, "scan_at": NOW + 9999}))


old_pic, doc, gone = item("a1", OLD - 50), item("a2", TODAY - 50, "document", "pdf"), item("a3", TODAY - 40, there=False)
index([])
c0 = of(every(), "orto").get("cover")
index([old_pic, doc, gone])
c1 = of(every(), "orto").get("cover")
index([old_pic, doc, gone, item("a4", YESTERDAY - 50, "video", "mp4")])
c2 = of(every(), "orto").get("cover")
now_pic = item("a5", int(time.time()) + 5)
index([old_pic, doc, gone, item("a4", YESTERDAY - 50, "video", "mp4"), now_pic])
c3 = of(every(), "orto").get("cover")
(load("cm-thumb").cache_dir() / "a3.json").write_text(json.dumps({"id": "a3", "kind": "image", "mime": "image/jpeg", "data": "eA==", "sig": "x"}))
c4 = of(every(), "orto").get("cover")
T.check("LI2 the cover: absent without a picture; a work of days ago; never a document nor a file that is gone; a later work wins; not the one of a work in progress",
        c0 is None and c1 == {"id": "a1", "kind": "image"} and c2 == {"id": "a4", "kind": "video"} and c3 == c2, str((c0, c1, c2, c3)))
T.check("LI2 a file that is gone with its preview kept is a cover", c4 == {"id": "a3", "kind": "image"}, str(c4))

# ------------------------------------------------------------------ LI3
add("lento", cmd="while [ ! -e via ]; do sleep 0.05; done")
task("start", "lento")
before = every()
t0 = int(time.time())
p = subprocess.Popen([sys.executable, str(T.SCRIPTS / "cm-tasks.py"), "done", "lento"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
during = {}
for _ in range(200):
    during = {w["id"]: w for w in of(every(), "orto")["works"]}.get("lento", {})
    if "checking" in during:
        break
    time.sleep(0.05)
mid, solo = every(), {w["id"]: w for w in one("orto")["works"]}
RL = load("cm-relay")
fp_on = RL.sources_print()
(ws / "via").touch()
p.wait(timeout=30)
after = {w["id"]: w for w in of(every(), "orto")["works"]}
T.check("LI3 a check that starts makes the relay read the state again, although it writes nothing in the registry", "checks:lento." in fp_on and "checks:" not in RL.sources_print(), fp_on[-200:])
T.check("LI3 checking, since when, while the real check of `task done` runs, in both views and only on that work; the rev changes",
        t0 - 1 <= during.get("checking", 0) <= time.time() and solo["lento"].get("checking") == during.get("checking") and [i for i, w in solo.items() if "checking" in w] == ["lento"]
        and mid["rev"] != before["rev"], str(during))
T.check("LI3 the check ended: the work is done and the mark is gone", after["lento"]["state"] == "done" and "checking" not in after["lento"] and not list((state / "task-checks").iterdir()), str(after["lento"]))
dead = subprocess.Popen(["true"]); dead.wait()
(state / "task-checks" / f"aperto-1.{dead.pid}.{NOW + 9999}").touch()
(state / "task-checks" / f"aperto-2.{os.getpid()}.{NOW - 5}").touch()
T.check("LI3 a mark of a dead process, or past its time, is worth nothing and goes away", not any("checking" in w for w in of(every(), "orto")["works"]) and not list((state / "task-checks").iterdir()), "")
red = task("check", "aperto-1")
T.check("LI3 `task check` as before: its result, and no mark left", red[0] == 0 and not list((state / "task-checks").iterdir()), str(red))

# ------------------------------------------------------------------ LI4
none = [w["id"] for s in every()["sessions"] for w in s["works"] if "night" in w]


def nights():
    return sorted(w["id"] for s in every()["sessions"] for w in s["works"] if w.get("night") is True)


n1 = run("cm-night", "add", str(ws / "orto"), "Rifai la siepe", "--task", "aperto-1")
q1 = nights()
run("cm-night", "add", str(ws / "orto"), "Porta avanti il compito aperto-2.")
q2 = nights()
run("cm-night", "add", str(ws / "orto"), "Dopo remoto fai vetrina-1; vecchio è già chiuso")
q3 = nights()
job = json.loads((tmp / "night.jsonl").read_text().splitlines()[0])
run("cm-night", "remove", job["id"])
T.check("LI4 night: the task of `night add --task`, or the only open one the job names; two names say nothing; off the queue, no mark; absent where it does not hold",
        none == [] and n1[0] == 0 and job.get("task") == "aperto-1" and q1 == ["aperto-1"] and q2 == ["aperto-1", "aperto-2"] and q3 == q2 and nights() == ["aperto-2"], str((n1, q1, q2, q3)))

# ------------------------------------------------------------------ LI5
r0, r1 = every(), every()
seq = [r0["rev"]]
for step in (lambda: task("place", "aperto-2", "--first"), lambda: add("nuovo", session="nuova"), lambda: task("area", "corso", "Siepe") and [add(f"altro-{i}") for i in range(3)],
             lambda: index([old_pic]), lambda: (tmp / "night.jsonl").write_text("")):
    step()
    seq.append(every()["rev"])
TK = load("cm-tasks")
con = TK.connect(create=False)
midnight = TK.works_all(con, now_=TODAY + 86400 + 60)
con.close()
T.check("LI5 rev: 8 hexadecimal characters, still while nothing changes (at apart), new when the queue, a session, an area, the files or the night change",
        r0["rev"] == r1["rev"] and len(r0["rev"]) == 8 and int(r0["rev"], 16) >= 0 and len(set(seq)) == len(seq), str(seq))
T.check("LI5 past midnight what was closed today is yesterday, and the rev is new", midnight["rev"] != seq[-1] and midnight["yesterday"] == 2
        and not any(w["state"] == "done" for s in midnight["sessions"] for w in s["works"]), str(midnight["yesterday"]))
RL = load("cm-relay")
S = load("cm-relay-state")
RL.MEMO_ON = False
src = RL.works_all_rev()
T.check("LI5 /state.works_all_rev is the rev of the answer; absent without one", src == seq[-1] and S.build_state({"works_all_rev": src}, NOW).get("works_all_rev") == src
        and "works_all_rev" not in S.build_state({}, NOW), str(src))

# ------------------------------------------------------------------ LI6
op = lambda **c: RL.execute({"session": None, "arg": None, **c})  # noqa: E731
a, b = json.loads(op(op="works_all")[1]), every()
a.pop("at"); b.pop("at")
T.check("LI6 op works_all: the object of the command, offered right after works, a passive read", a == b and a["more"] is False and "works_all" in RL.PASSIVE_OPS
        and RL.offered_ops()[RL.offered_ops().index("works") + 1] == "works_all", str(op(op="works_all"))[:200])
share = {"gid": "g1", "folder": str(ws / "orto"), "name": "Ospite", "settings": {}}
T.check("LI6 never for a guest", RL.guest_execute(share, {"op": "works_all"})[0] is False and "works_all" not in RL.GUEST_OPS, "")
for i in range(150):
    sql("INSERT INTO tasks SELECT ?, plan, project, 'tanti', title, lane, 'assigned', json_set(contract, '$.task.outcome.expected', ?), created_at, ? FROM tasks WHERE id='nuovo'",
        f"tanti-{i:03d}", "parole " * 40, NOW)
big = op(op="works_all")
bd = json.loads(big[1])
rows = of(bd, "tanti")["works"]
T.check("LI6 past the limit the works in the queue lose their text, from the end of the queue, and more is true; every work stays; the rev is the whole one's; the command has no limit",
        len(big[1].encode()) <= RL.TRANSCRIPT_MAX_BYTES and bd["more"] is True and len(rows) == 150 and rows[0]["text"] and rows[-1]["text"] is None and bd["rev"] == every()["rev"]
        and every()["more"] is False and all(w["text"] for w in of(every(), "tanti")["works"]), f"{len(big[1])} {bd['more']} {len(rows)}")
os.environ["CM_TASKS_DB"] = str(tmp / "assente.db")
no_reg = load("cm-relay").execute({"op": "works_all", "session": None, "arg": None})
os.environ["CM_TASKS_DB"] = str(DB)
T.check("LI6 without a registry an empty answer, and none is created", no_reg[0] is True and json.loads(no_reg[1])["sessions"] == [] and not (tmp / "assente.db").exists(), str(no_reg))

# ------------------------------------------------------------------ LI7
fx = json.loads((T.ROOT / "tests" / "fixtures" / "relay" / "works-all-sample.json").read_text())
fw = [w for s in fx["answer"]["sessions"] for w in s["works"]]
base = set(rows[0])
T.check("LI7 the fixture has the shape of a real answer: the same keys, a session with a cover and one without, checking and night only where they hold, the rev in the state",
        set(fx["answer"]) == set(every()) and all(set(s) - {"cover"} == {"session", "name", "works"} for s in fx["answer"]["sessions"]) and {"cover" in s for s in fx["answer"]["sessions"]} == {True, False}
        and all(set(w) - {"checking", "night"} == base for w in fw) and any("checking" in w for w in fw) and any(w.get("night") is True for w in fw)
        and fx["state"] == {"works_all_rev": fx["answer"]["rev"]}, "")
T.finish()
