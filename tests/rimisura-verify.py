#!/usr/bin/env python3
"""Un controllo con una data su un lavoro chiuso (28/12/2026, supervisor-rimisura-28-12, contratto 1.191). Registro, cartelle e
supervisor finti; nomi inventati. La data arriva riscrivendo `at` nel registro.

RM1 --at: durate, date, HH:MM, piu' date; sbagliate, passate o oltre un anno rifiutate senza scrivere
RM2 il comando gira subito: il valore e' l'ultima riga; senza --cmd il controllo del lavoro nella sua cartella, con --cmd questa
RM3 un comando che non parte, scade o uno script che non c'e': rifiutato subito, niente scritto; uno rosso si', e lo dice
RM4 alla data: ha tenuto → una riga nel lavoro e nel recap, nessun avviso; prima della data niente
RM5 non ha tenuto → un avviso solo alla sessione e uno alla master, coi due valori; il lavoro resta chiuso
RM6 non misurato (non parte, scade) non e' «non ha tenuto», e avvisa
RM7 PC spento: alla prima occasione, col ritardo; due date passate dello stesso comando: un giro e un avviso
RM8 task done --remeasure: scritto solo se verde, senza rifare il controllo; una data sbagliata non chiude
RM9 --cancel toglie quelle che aspettano; --list per lavoro
RM10 i dati dei Lavori hanno `remeasure`, mai il comando, e works_rev cambia; il relay non ha nessuna op che lo scrive
"""
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
ws = tmp / "ws"
(ws / "orto").mkdir(parents=True)
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(tmp / "state"), "default_account": "p", "workspace": {"root": str(ws), "root_session_name": "capo"},
                           "accounts": {"p": {"config_dir": str(tmp / "c")}}, "relay": {"dir": str(tmp / "relay")},
                           "registry": {"file": str(tmp / "reg.json"), "good_file": str(tmp / "good.json")}}))
(tmp / "state").mkdir()
DB, calls = tmp / "tasks.db", tmp / "calls.log"
fake = tmp / "fake-cm"
fake.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> {calls}\n")
fake.chmod(0o755)
ENV = {"PATH": os.environ["PATH"], "HOME": str(tmp), "CM_HOME": str(tmp), "CC_SUPERVISOR_CONFIG": str(cfg), "CM_TASKS_DB": str(DB), "CM_TASK_TALK_BIN": str(fake),
       "CM_RELAY_NO_PUSH": "1", "CM_PROC_SCAN_PIDS": "", "CM_TMUX_ARGS": f"-L cm-rimisura-{os.getpid()}", "LANG": "C.UTF-8"}


def task(*a, stdin=None, cwd=None):
    r = subprocess.run([sys.executable, str(T.SCRIPTS / "cm-tasks.py"), *a], capture_output=True, text=True, input=stdin, timeout=60, env=ENV, cwd=cwd or str(tmp))
    return r.returncode, r.stdout, r.stderr


def add(tid, cmd="echo 'attrezzi 3'"):
    r = task("add", "-", stdin=json.dumps({"schema_version": 1, "task": {
        "id": tid, "title": f"Titolo {tid}", "short": tid[:28], "plan": None, "type": "feature", "where": {"project": str(ws / "orto"), "session": "orto", "host": "local", "account": None},
        "check": {"cmd": cmd, "cwd": str(ws), "timeout_s": 30}, "perimeter": [], "lane": "open", "depends_on": [], "route": "session", "hold": False, "attempts_max": 3,
        "data_class": "internal", "requested_by": "prova", "outcome": {"expected": f"esito {tid}", "kind": "custom", "proof": "prova"}}}))
    if r[0] != 0:
        raise SystemExit(f"add {tid}: {r}")


def sql(q, *a):
    c = sqlite3.connect(DB)
    with c:
        out = c.execute(q, a).fetchall()
    c.close()
    return out


def rows(tid=None):
    return json.loads(task("remeasure", "--list", *([tid] if tid else []), "--json")[1])


def due(tid, ago=60):
    sql("UPDATE remeasures SET at=? WHERE task=? AND state='waiting'", int(time.time()) - ago, tid)


def said(want=0):
    """Le chiamate al supervisor finto: gli avvisi partono staccati."""
    f = lambda: calls.read_text().splitlines() if calls.exists() else []  # noqa: E731
    T.wait_until(lambda: len(f()) >= want, 10)
    time.sleep(0.3)
    out = f()
    calls.unlink(missing_ok=True)
    return out


def run_due():
    return task("remeasure", "--run", "--log")


def steps(tid):
    return [r[0] for r in sql("SELECT text FROM steps WHERE task=? AND kind='remeasure' ORDER BY n", tid)]


# RM1
add("date")
t0 = int(time.time())
r1 = task("remeasure", "date", "--at", "1d,12h,30m,1d")
got = [x["at"] - t0 for x in rows("date")]
T.check("RM1 supervisor-rimisura-28-12: --at with several times, in order, one row each, no doubles", r1[0] == 0 and [round(x / 60) for x in got] == [30, 720, 1440], str((r1, got)))
task("remeasure", "date", "--cancel")
tomorrow = time.strftime("%Y-%m-%d", time.localtime(t0 + 86400))
hm = time.strftime("%H:%M", time.localtime(t0 + 7200))
task("remeasure", "date", "--at", f"{tomorrow}T09:30,{hm}")
back = sorted(time.strftime("%H:%M", time.localtime(x["at"])) for x in rows("date"))
T.check("RM1 a day with its hour, and HH:MM is the next one", back == sorted(["09:30", hm]) and all(t0 < x["at"] < t0 + 3 * 86400 for x in rows("date")), str(back))
bad = [task("remeasure", "date", "--at", w)[0] for w in ("presto", "2020-01-01", "400d", "25:70", "", "1d,mai")]
T.check("RM1 a time that cannot be read, in the past or over a year away: refused, nothing written", all(bad) and len(rows("date")) == 2, str(bad))

# RM2
add("subito", cmd="pwd; echo; echo '  attrezzi   3 '")
r2 = task("remeasure", "subito", "--at", "1d")
T.check("RM2 no --cmd: the task's own check, run at once; the value is the last line printed", r2[0] == 0 and "attrezzi 3" in r2[1] and [(x["state"], x["before"], x["value"], x["measured_at"]) for x in rows("subito")]
        == [("waiting", "attrezzi 3", None, None)], str(r2) + str(rows("subito")))
task("remeasure", "subito", "--at", "2d", "--cmd", "pwd", "--label", "dove gira", cwd=str(ws / "orto"))
T.check("RM2 --cmd runs in the folder where it is written, and has its label", (rows("subito")[1]["before"], rows("subito")[1]["label"]) == (str(ws / "orto"), "dove gira"), str(rows("subito")))
T.check("RM2 the fields of --list --json", set(rows("subito")[0]) == {"task", "at", "label", "state", "before", "value", "measured_at"}, "")

# RM3
add("storto")
r3 = [task("remeasure", "storto", "--at", "1d", "--cmd", c, "--timeout", "1") for c in ("comando-che-non-esiste", "sleep 5", f"{sys.executable} {tmp}/manca.py")]
T.check("RM3 a command that does not start, times out, or a script that is not there: refused at once, nothing written", all(r[0] for r in r3) and rows("storto") == [], str(r3))
r3b = task("remeasure", "storto", "--at", "1d", "--cmd", "echo 400 MB; exit 1")
T.check("RM3 one that is red now is written, and it says so", r3b[0] == 0 and "esce con 1" in r3b[1] and rows("storto")[0]["before"] == "400 MB", str(r3b))

# RM4
val = tmp / "valore"
val.write_text("echo 300 MB; exit 0")
add("tiene", cmd=f"sh {val}")
task("done", "tiene")
task("remeasure", "tiene", "--at", "1d")
early = run_due()
T.check("RM4 before its time nothing runs", early[1] == "" and rows("tiene")[0]["state"] == "waiting" and said() == [], str(early))
val.write_text("echo 280 MB; exit 0")
due("tiene")
run_due()
x4, c4 = rows("tiene")[0], said(1)
T.check("RM4 it held: the value of now beside the one of before", (x4["state"], x4["before"], x4["value"]) == ("held", "300 MB", "280 MB") and abs(x4["measured_at"] - time.time()) < 20, str(x4))
T.check("RM4 a line in the task and one in the recap, no message to anybody", len(steps("tiene")) == 1 and "ha tenuto" in steps("tiene")[0] and "300 MB" in steps("tiene")[0]
        and len(c4) == 1 and c4[0].startswith("recap add --kind remeasure tiene: ha tenuto") and re.search(r"--date \d{4}-\d\d-\d\d$", c4[0]), str(steps("tiene")) + str(c4))
T.check("RM4 the guard's log has the line", "remeasure: tiene: held" in (tmp / "state" / "guard.log").read_text(), "")
run_due()
T.check("RM4 it is not measured twice", said() == [] and len(steps("tiene")) == 1, "")

# RM5
add("cede", cmd=f"sh {val}")
task("done", "cede")
task("remeasure", "cede", "--at", "1d")
val.write_text("echo 610 MB; exit 1")
due("cede")
run_due()
x5, c5 = rows("cede")[0], said(2)
T.check("RM5 it did not hold: one message to its session and one to the master, with both values", x5["state"] == "broken" and sorted(c.split(" ")[1] for c in c5) == ["capo", "orto"]
        and all(c.startswith("talk ") and "non ha tenuto" in c and "280 MB" in c and "610 MB" in c for c in c5), str(x5) + str(c5))
T.check("RM5 the task stays closed, and the line is in it", sql("SELECT state FROM tasks WHERE id='cede'") == [("done",)] and len(steps("cede")) == 1, "")

# RM6
add("muto")
gone = tmp / "misura.sh"
gone.write_text("#!/bin/sh\necho 5\n")
gone.chmod(0o755)
task("remeasure", "muto", "--at", "1d", "--cmd", f"exec {gone}", "--label", "la pompa")
gone.unlink()
due("muto")
run_due()
x6, c6 = rows("muto"), said(2)
add("lento")
slow = tmp / "lento.sh"
slow.write_text("echo 1")
task("remeasure", "lento", "--at", "1d", "--cmd", f"sh {slow}", "--timeout", "1")
slow.write_text("sleep 20")
due("lento")
run_due()
c6b = said(2)
T.check("RM6 a command that no longer starts, or times out: «not measured», which is not «did not hold»; it tells the same two", {x["state"] for x in x6} == {"unmeasured"} and len(c6) == 2
        and all("la pompa: non misurato" in c and "non ha tenuto" not in c for c in c6) and rows("lento")[0]["state"] == "unmeasured" and len(c6b) == 2, str(x6) + str(c6) + str(rows("lento")))

rete = tmp / "rete.sh"
rete.write_text("echo 9")
add("rete")
task("remeasure", "rete", "--at", "1d", "--cmd", f"sh {rete}")
rete.write_text("echo senza rete; exit 124")
due("rete")
run_due()
c6c = said(2)
T.check("RM6 a script that exits 124 by itself says it could not measure; the help says so", rows("rete")[0]["state"] == "unmeasured" and len(c6c) == 2 and "esce con 124" in task("help")[1], str(rows("rete")))

# RM7
runs = tmp / "giri"
add("spento", cmd=f"echo x >> {runs}; sh {val}")
val.write_text("echo ok; exit 0")
task("remeasure", "spento", "--at", "1d,7d")
runs.write_text("")
val.write_text("echo rotto; exit 1")
due("spento", ago=5 * 3600)
run_due()
c7 = said(2)
T.check("RM7 the PC was off: at the first chance, saying how late; two times of the same command already past: one run, one message each", [x["state"] for x in rows("spento")] == ["broken", "broken"]
        and runs.read_text() == "x\n" and len(c7) == 2 and all("5 ore di ritardo" in c for c in c7) and len(steps("spento")) == 1, str(c7) + runs.read_text())

# RM8
count = tmp / "conta"
add("chiude", cmd=f"echo x >> {count}; echo 12 MB")
add("rosso", cmd="echo no; exit 1")
r8bad = task("done", "chiude", "--remeasure", "presto")
st8 = sql("SELECT state FROM tasks WHERE id='chiude'")[0][0]
r8 = task("done", "chiude", "--remeasure", "1d,7d")
r8r = task("done", "rosso", "--remeasure", "1d")
T.check("RM8 a wrong time closes nothing; green: closed, one row per time, the value of the check just run, run once", r8bad[0] != 0 and st8 != "done" and r8[0] == 0
        and [x["before"] for x in rows("chiude")] == ["12 MB"] * 2 and count.read_text() == "x\n", str((r8bad, st8, r8)) + str(rows("chiude")))
T.check("RM8 red: nothing is written", r8r[0] == 1 and rows("rosso") == [], str(r8r))

# RM9
before9 = len(rows())
r9 = task("remeasure", "chiude", "--cancel")
task("remeasure", "tiene", "--cancel")
T.check("RM9 --cancel removes the ones that wait, not the ones measured, nor those of the others", r9[0] == 0 and rows("chiude") == [] and len(rows("tiene")) == 1 and len(rows()) == before9 - 2, str(r9))

# RM10
w = lambda: json.loads(task("works", "orto", "--json")[1])  # noqa: E731
rev = lambda: json.loads(task("works", "--all", "--json")[1])["rev"]  # noqa: E731
w10 = {x["id"]: x for x in w()["works"]}
rev10 = rev()
task("remeasure", "rosso", "--at", "3d", "--cmd", "echo segreto-del-comando >/dev/null; echo 9")
again10 = {x["id"]: x for x in w()["works"]}
T.check("RM10 a work has `remeasure`, without the command; absent when there is none; the rev changes", w10["tiene"]["remeasure"] == [{k: v for k, v in x4.items() if k != "task"}]
        and "remeasure" not in w10["rosso"] and again10["rosso"]["remeasure"][0]["before"] == "9" and "segreto-del-comando" not in json.dumps(again10) and rev() != rev10, str(w10["tiene"]))
src = "".join(p.read_text() for p in T.SCRIPTS.glob("cm-relay*.py"))
T.check("RM10 no op of the relay writes one", "remeasure" not in src, "")
T.rm(tmp)
T.finish()
