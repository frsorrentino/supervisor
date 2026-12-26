#!/usr/bin/env python3
"""Una prova gia' annunciata non torna come voce nuova quando cambia solo la build (26/12/2026, supervisor-prova-nuova-build-26-12).

Il 26/12 le stesse tre prove dell'app sono arrivate alla master come «Nuove voci per te» alle 14:09 e alle 15:11, con link
diversi. A ogni pre-release `tidy` porta la prova sulla build nuova con una riga nuova del registro, e l'id della voce
veniva dal numero della riga: la voce di prima si chiudeva e ne nasceva un'altra. Registro, relay e config temporanei.

NB1 tidy porta la prova sulla build nuova: stesso id della voce, stesso link, la build e il numero nuovi (e la firma delle
    voci cambia, cosi' l'app li rilegge); la master non la ridice
NB2 la sessione registra di nuovo la stessa prova con la build nuova (la versione cambia anche nel testo): come sopra, con
    due prove dello stesso compito registrate una dopo l'altra
NB3 una prova davvero diversa si annuncia: su un'altra build, e accanto a una gia' detta; una confermata fra due no
NB4 dopo «Non va» la prova registrata di nuovo e' nuova: la persona deve rifarla
NB5 il telefono: ne' attention_closed ne' un promemoria in piu' per la stessa prova con la build nuova; per una diversa si'
NB6 il link di una riga di prima (un'altra build, anche nata prima di questa versione) apre la scheda di adesso, con
    replaced_from; a prove finite non apre niente, e un id inventato nemmeno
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
home, repo = tmp / "home", tmp / "app"
for d in (home / ".claude", repo, tmp / "relay", tmp / "state", tmp / "run"):
    d.mkdir(parents=True)
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(tmp / "state"), "accounts": {"p": {"config_dir": str(home / ".claude")}}, "default_account": "p",
                           "workspace": {"root": str(tmp), "root_session_name": "tst-capo"}, "tasks": {"quiet_hours": []},
                           "relay": {"dir": str(tmp / "relay"), "web_app_url": "https://app.example.test/"}}))
fake = tmp / "fake-cm"
fake.write_text(f"#!/bin/sh\nif [ \"$1\" = talk ]; then exit 0; fi\nexec {T.SCRIPTS / 'supervisor'} \"$@\"\n")
fake.chmod(0o755)
ENV = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "TMUX", "TMUX_PANE", "CLAUDE_CONFIG_DIR", "CM_APPROVE_VIA")}
ENV.update({"CM_TASKS_DB": str(tmp / "t.db"), "CC_SUPERVISOR_CONFIG": str(cfg), "HOME": str(home), "CM_HOME": str(home), "CM_TASK_TALK_BIN": str(fake),
            "CM_RELAY_NO_PUSH": "1", "CM_RELAY_CM": str(fake), "TMUX_TMPDIR": str(tmp / "run"), "CM_TMUX_ARGS": "-L prova-build", "XDG_RUNTIME_DIR": str(tmp / "run"),
            "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"})
os.environ.clear()
os.environ.update(ENV)


def load(n):
    sp = importlib.util.spec_from_file_location(n.replace("-", "_") + "_nb", T.SCRIPTS / f"{n}.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


TK, AT, RL, HK = load("cm-tasks"), load("cm-attese"), load("cm-relay"), load("cm-hook")
HK.is_master = lambda: True
N = [0]


def build():
    """Una pre-release nuova dell'app: un commit e il suo tag, piu' recente di quelli di prima."""
    N[0] += 1
    when = f"{int(time.time()) - 9000 + N[0] * 60} +0000"
    g = lambda *a: subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.test", *a], check=True, capture_output=True, text=True,  # noqa: E731
                                  env=dict(ENV, GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)).stdout.strip()
    if N[0] == 1:
        g("init", "-q", "-b", "main")
    g("commit", "-q", "--allow-empty", "-m", f"c{N[0]}")
    tag = f"auto-2026-12-26-{1000 + N[0]}-{g('rev-parse', '--short=8', 'HEAD')}"
    g("tag", tag)
    return tag


def db(fn):
    con = TK.connect()
    try:
        return fn(con)
    finally:
        con.close()


def add(tid):
    t = {"id": tid, "title": f"t {tid}", "short": f"breve {tid}", "plan": "p", "where": {"project": str(repo), "session": "alfa", "host": "local", "account": None},
         "check": {"cmd": "true", "cwd": str(repo), "timeout_s": 30}, "perimeter": ["x"], "lane": "open", "depends_on": [], "route": "session", "hold": False,
         "attempts_max": 3, "data_class": "internal", "requested_by": "test", "outcome": {"expected": "x", "kind": "custom", "proof": "x"}}
    r = subprocess.run([str(T.SCRIPTS / "supervisor"), "task", "add", "-"], input=json.dumps({"schema_version": 1, "task": t}), capture_output=True, text=True, env=ENV, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr


def prova(tid, tag, fai, dove="home"):
    return db(lambda con: TK.prova_add(con, tid, tag, dove, fai, "si vede"))


def tidy():
    return db(lambda con: TK.tidy(con))


def cards(tid):
    return [a for a in AT.collect(state={}) if a["kind"] == "prova" and a["task"] == tid]


CLOCK = [int(time.time())]


def turn(after=60):
    """Un giro del relay `after` secondi dopo, e il prompt della master che lo segue: (la riga delle voci nuove, gli eventi)."""
    CLOCK[0] += after
    events = []
    RL.emit = lambda kind, *a, **k: events.append((kind, k.get("ref") or (a[2] if len(a) > 2 else None)))
    full = {"sessions": [], "attention": []}
    RL.attese_view(full, CLOCK[0], [], write=False)
    RL.attention_reminders(full, CLOCK[0])
    (tmp / "relay" / "last-state.json").write_text(json.dumps({"full": full}))
    return HK.waiting_for_you(CLOCK[0]), events


def attesa(i, **kw):
    r = RL.execute(dict({"op": "attesa", "arg": i, "device": "phone", "by": "telefono", "session": None}, **kw))
    return r[0], (json.loads(r[1]) if r[0] else r[1])


# ------------------------------------------------------------------ NB1
b1 = build()
add("nb-uno")
n1 = prova("nb-uno", b1, "Aggiorna alla 0.2.1 e tocca la stella")
a1 = cards("nb-uno")[0]
said1, _ = turn()
b2 = build()
tidy()
c2 = cards("nb-uno")
said2, ev2 = turn()
T.check("NB1 the first time the master hears of the test, with its link", "alfa" in said1 and a1["link"] in said1, said1)
T.check("NB1 carried to a new build by tidy: one item, the same id and link, the new build and number", len(c2) == 1 and (c2[0]["id"], c2[0]["link"]) == (a1["id"], a1["link"])
        and c2[0]["build"] == b2 and c2[0]["answer"]["arg"] != str(n1), str((a1, c2)))
T.check("NB1 the master does not hear of it again", said2 == "", said2)
T.check("NB1 the signature of the items changes with the build: the app reads the new number again", RL.S.attese_rev([a1]) != RL.S.attese_rev(c2), RL.S.attese_rev(c2))
b3 = build()
tidy()
T.check("NB1 the same at the build after", cards("nb-uno")[0]["id"] == a1["id"] and cards("nb-uno")[0]["build"] == b3 and turn()[0] == "", str(cards("nb-uno")))

# ------------------------------------------------------------------ NB2
add("nb-due")
prova("nb-due", b3, "Aggiorna l'app alla 0.2.3 e apri la chat")
prova("nb-due", b3, "Con la 0.2.3 apri le impostazioni", "settings")
d1 = cards("nb-due")[0]
turn()
b4 = build()
prova("nb-due", b4, "Aggiorna l'app alla 0.2.4 e apri la chat")
prova("nb-due", b4, "Con la 0.2.4 apri le impostazioni", "settings")
d2 = cards("nb-due")
said, ev = turn()
T.check("NB2 the session registers its two tests again on the new build: the same item, not said again", len(d2) == 1 and d2[0]["id"] == d1["id"] and d2[0]["at"] == d1["at"]
        and len(d2[0]["tests"]) == 2 and d2[0]["build"] == b4 and said == "", str((d1, d2, said)))

# ------------------------------------------------------------------ NB3
prova("nb-due", b4, "Tieni premuto un messaggio e copialo", "queue")
said3, _ = turn()
T.check("NB3 a different test next to those already said is new", "alfa" in said3 and turn()[0] == "", said3)
b5 = build()
first = db(lambda con: [r["n"] for r in TK._live_prove(con, "nb-due")][0])
db(lambda con: TK.prove_mark(con, [first], "ok", "Ada", "app"))
T.check("NB3 one of the tests confirmed: the ones left were already said", turn()[0] == "" and len(cards("nb-due")[0]["tests"]) == 2, str(cards("nb-due")))
prova("nb-due", b5, "Gira il telefono in orizzontale")
d3 = cards("nb-due")
said3b, ev3 = turn()
T.check("NB3 a different test on a new build is a new item, said once", len(d3) == 1 and d3[0]["id"] != d1["id"] and "alfa" in said3b and turn()[0] == "", str((d3, said3b)))

# ------------------------------------------------------------------ NB4
add("nb-ko")
k = prova("nb-ko", b5, "Con la 0.2.5 manda un audio")
k1 = cards("nb-ko")[0]
turn()
db(lambda con: TK.prove_mark(con, [k], "ko", "Ada", "app", "non parte"))
turn()
b6 = build()
prova("nb-ko", b6, "Con la 0.2.6 manda un audio")
k2 = cards("nb-ko")
said4, _ = turn()
T.check("NB4 after «Non va» the same test on the fixed build is new: the person has to do it again", len(k2) == 1 and k2[0]["id"] != k1["id"] and k2[0]["link"] in said4, str((k2, said4)))

# ------------------------------------------------------------------ NB5
add("nb-tel")
prova("nb-tel", b6, "Con la 0.2.6 blocca lo schermo")
t1 = cards("nb-tel")[0]["id"]
turn()
_, ring1 = turn(3700)
b7 = build()
prova("nb-tel", b7, "Con la 0.2.7 blocca lo schermo")
_, e1 = turn()
b8 = build()
tidy()
_, e2 = turn(3700)
mine = [x for x in e1 + e2 if x[1] == t1]
T.check("NB5 the phone rang once at one hour; the new builds neither close the item nor ring for it again", ("attention_reminder", t1) in ring1 and mine == []
        and cards("nb-tel")[0]["id"] == t1, str((ring1, e1, e2)))
prova("nb-tel", b8, "Con la 0.2.8 spegni il telefono")
b9 = build()
prova("nb-tel", b9, "Con la 0.2.9 riaccendi il telefono")
_, e3 = turn()
T.check("NB5 a different test in its place closes the one before", ("attention_closed", t1) in e3, str(e3))

# ------------------------------------------------------------------ NB6
S = RL.S
rows = db(lambda con: [r["n"] for r in con.execute("SELECT n FROM prove WHERE task='nb-uno' ORDER BY n")])
now_id = cards("nb-uno")[0]["id"]
db(lambda con: (con.execute("UPDATE prove SET root=NULL WHERE task='nb-uno'"), con.commit()))   # righe nate prima di questa versione
new_id = cards("nb-uno")[0]["id"]
old_ids = [S.wid("prova", "nb-uno", n) for n in rows]
got = [attesa(i) for i in old_ids if i != new_id]
T.check("NB6 the link of any row before opens the item of now, and says which one it replaced", len(got) >= 2 and new_id != now_id
        and all(ok and a["id"] == new_id and a["actions"] and a.get("replaced_from") in old_ids for ok, a in got), str(got)[:900])
r = subprocess.run([sys.executable, str(T.SCRIPTS / "cm-attese.py"), "show", old_ids[0], "--json"], capture_output=True, text=True, env=ENV, timeout=60)
T.check("NB6 `supervisor attese show` with an old id too", r.returncode == 0 and json.loads(r.stdout)["id"] == new_id, r.stdout[:300] + r.stderr[:300])
db(lambda con: TK.prove_mark(con, [x["n"] for x in TK.prove_pending(con, "nb-uno")], "ok", "Ada", "app"))
T.check("NB6 with the tests done an old link opens nothing, and neither does an invented one", attesa(old_ids[0])[0] is False and attesa(new_id)[0] is False and attesa("w0123456789")[0] is False,
        str((attesa(old_ids[0]), attesa(new_id))))

T.rm(tmp)
T.finish()
