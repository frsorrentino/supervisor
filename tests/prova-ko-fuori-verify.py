#!/usr/bin/env python3
"""Una prova segnata «Non va» esce da Per te e non offre piu' «Va» (28/11/2026, supervisor-prova-ko-fuori-per-te-28-11,
contratto 1.168).

Alle 22:45 la prova 1484 di un compito e' stata segnata «Non va» dal telefono. Alle 22:53 era ancora in Bacheca › Per
te col suo «Va» (la voce «nonva», «Ora va»); la persona l'ha toccato per provare il tasto, il registro l'ha presa per ok
e il compito si e' chiuso. Una prova con l'ultimo esito ko aspetta la sessione, non la persona. Registro temporaneo.

PK1 attese: prima del «Non va» la carta «prova» col suo «Va»; dopo (`task ok --ko`, cioe' prove_mark ko, e «Non va» dal
    telefono) nessuna voce per quei compiti, nessuna «nonva»
PK2 i conti di Ti aspetta (tocca, dalle attese) non le contano piu'
PK3 op prove: ko vuoto (nessuna riga con «Ora va»), quelle prove non sono fra le cose da fare; il conto della home
    prove.ko e' 0
PK4 un «Va» dal telefono sulla prova ko: rifiutato col motivo, la prova resta ko, nessuna conferma, il compito aperto
PK5 «Tutte ok» con dentro una prova ko: rifiutato, niente scritto (l'altra resta da fare)
PK6 la prova nuova della sessione (un'altra build) torna in Per te come carta «prova» col suo «Va», nei conti, e il suo
    «Va» conferma
PK7 la master la vede ancora: `task prove` (KO …) e prove_list.ko
PK8 il contratto: details/relay.md ha la 1.168; attese-rd-sample.json senza «nonva»; cmd-result-sample.json con l'op
    prove a ko vuoto e il rifiuto
"""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
home = tmp / "home"
(home / ".claude").mkdir(parents=True)
root = tmp / "ws"
proj = root / "proj"
proj.mkdir(parents=True)
(tmp / "r").mkdir()
cfg = tmp / "c.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(tmp / "s"), "accounts": {"personal": {"config_dir": str(home / ".claude")}}, "default_account": "personal",
                           "workspace": {"root": str(root), "root_session_name": "master", "project_dirs": ["."]}, "relay": {"dir": str(tmp / "r")}}))
DB = tmp / "t.db"
fake = tmp / "fake-cm"
fake.write_text("#!/bin/sh\nexit 0\n")
fake.chmod(0o755)
ENV = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "TMUX", "TMUX_PANE", "CLAUDE_CONFIG_DIR", "CM_APPROVE_VIA")}
ENV.update({"HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg), "CM_TASKS_DB": str(DB), "CM_RELAY_CM": str(fake),
            "CM_TASK_TALK_BIN": str(fake)})
os.environ.update(ENV)
IT = json.loads((T.SCRIPTS.parent / "messages" / "it.json").read_text(encoding="utf-8"))
PHONE = {"device": "phone", "by": "maintainer"}


def cm(*args):
    r = subprocess.run([sys.executable, str(T.SCRIPTS / "cm-tasks.py"), *args], capture_output=True, text=True, env=ENV, timeout=120)
    return r.returncode, r.stdout, r.stderr


def add(tid, short, n=1):
    c = {"schema_version": 1, "task": {
        "id": tid, "title": f"compito {tid}", "short": short, "type": "feature", "plan": None,
        "where": {"project": str(proj), "session": "s-app", "host": "local", "account": None},
        "outcome": {"expected": "Il tasto si vede dopo l'animazione.", "kind": "custom", "proof": "commit, build, prova"},
        "check": {"cmd": "true", "cwd": None, "timeout_s": 30}, "perimeter": ["src/**"], "lane": "open",
        "depends_on": [], "route": "session", "hold": False, "attempts_max": 3, "data_class": "internal", "requested_by": "test"}}
    r = subprocess.run([sys.executable, str(T.SCRIPTS / "cm-tasks.py"), "add", "-"], input=json.dumps(c), capture_output=True, text=True, env=ENV, timeout=120)
    assert r.returncode == 0, r.stderr
    cm("start", tid)
    for i in range(n):
        cm("prova", tid, "--build", "b1", "--dove", f"schermata {i}", "--fai", "aspetta la fine dell'animazione", "--atteso", "il tasto si vede")


def load(name):
    sp = importlib.util.spec_from_file_location(name.replace("-", "_") + "_pk", T.SCRIPTS / f"{name}.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


add("pk_cli", "Tasto dopo l'animazione")
add("pk_tel", "Tasto sul telefono")
add("pk_two", "Due schermate", n=2)
TK = load("cm-tasks")
A = load("cm-attese")
RL = load("cm-relay")
con = TK.connect()
nums = {}
for r in con.execute("SELECT task, n FROM prove ORDER BY n"):
    nums.setdefault(r["task"], []).append(r["n"])
MINE = ("pk_cli", "pk_tel", "pk_two")
STATE = {"sessions": [{"name": "s-app", "state": "idle"}], "attention": []}


def attese():
    return [a for a in A.collect(state=STATE) if a.get("task") in MINE]


def labels(a):
    return [(x.get("cmd") or {}).get("result") for x in a.get("actions") or [] if (x.get("cmd") or {}).get("op") == "prova"]


before = attese()
T.check("PK1 before: each task has its «prova» card with «Va»",
        sorted(a["task"] for a in before if a["kind"] == "prova") == sorted(MINE) and all("ok" in labels(a) for a in before if a["kind"] == "prova"),
        json.dumps(before, ensure_ascii=False)[:500])
tocca0 = RL.S.tocca_of(A.collect(state=STATE))[0]

# il «Non va»: dalla master (`task ok --ko`, che arriva a prove_mark) e dal telefono (op prova result ko)
TK.prove_mark(con, [nums["pk_cli"][0]], "ko", "maintainer", "chat", "il tasto non compare")
ok_t, txt_t = RL.prova_op(dict(PHONE, result="ko", text="il tasto resta grigio"), str(nums["pk_tel"][0]))
TK.prove_mark(con, [nums["pk_two"][0]], "ko", "maintainer", "chat", "la prima schermata no")
after = attese()
gone = [a for a in after if a["task"] in ("pk_cli", "pk_tel")]
T.check("PK1 after «Non va» (task ok --ko and from the phone): no item for those tasks, no «nonva» anywhere",
        ok_t is True and not gone and not [a for a in A.collect(state=STATE) if a.get("kind") == "nonva"], f"{ok_t} {txt_t} " + json.dumps(gone, ensure_ascii=False)[:500])
two = [a for a in after if a["task"] == "pk_two"]
T.check("PK1 a task with one test ko and one to do: only the one to do, as a «prova» card",
        len(two) == 1 and two[0]["kind"] == "prova" and [t["id"] for t in two[0].get("tests") or []] == [nums["pk_two"][1]], json.dumps(two, ensure_ascii=False)[:400])
tocca1 = RL.S.tocca_of(A.collect(state=STATE))[0]
T.check("PK2 the Ti aspetta counts (tocca, from attese) no longer count them",
        tocca0["prove"] - tocca1["prove"] == 2 and tocca1["prove"] == 1, f"{tocca0} {tocca1}")

okp, tp = RL.execute({"id": "p", "op": "prove"})[:2]
page = json.loads(tp) if okp else {}
todo = [x["id"] for g in page.get("groups") or [] for x in g["prove"]]
summ = RL.decisions_summary().get("prove") or {}
T.check("PK3 op prove: ko is empty (no row with «Ora va»), those tests are not among the ones to do; the home's prove.ko is 0",
        okp and page.get("ko") == [] and nums["pk_cli"][0] not in todo and nums["pk_tel"][0] not in todo and nums["pk_two"][1] in todo
        and summ.get("ko") == 0 and summ.get("n") == 1, tp[:500] + " " + json.dumps(summ))

ok4, txt4 = RL.prova_op(dict(PHONE, result="ok"), str(nums["pk_tel"][0]))
st4 = TK.prova_one(con, nums["pk_tel"][0])
T.check("PK4 «Va» from the phone on the ko test: refused with the reason, the test stays ko, no confirmation, the task open",
        ok4 is False and txt4 == IT["relay.cmd_prova_is_ko"].format(n=nums["pk_tel"][0]) and st4["state"] == "ko" and cm("confirmed", "pk_tel")[0] == 1
        and TK.get_task(con, "pk_tel")["state"] in TK.OPEN_STATES, f"{ok4} {txt4} {st4}")
ok5, txt5 = RL.prova_op(dict(PHONE, result="ok"), f"{nums['pk_two'][0]},{nums['pk_two'][1]}")
T.check("PK5 «Tutte ok» with a ko test in it: refused, nothing written (the other one is still to do)",
        ok5 is False and TK.prova_one(con, nums["pk_two"][1])["state"] == "todo" and TK.prova_one(con, nums["pk_two"][0])["state"] == "ko"
        and cm("confirmed", "pk_two")[0] == 1, f"{ok5} {txt5}")

cm("prova", "pk_tel", "--build", "b2", "--dove", "schermata 0", "--fai", "aspetta la fine dell'animazione", "--atteso", "il tasto si vede")
new = [n for (n,) in con.execute("SELECT n FROM prove WHERE task='pk_tel' AND superseded_at IS NULL AND result IS NULL")]
back = [a for a in attese() if a["task"] == "pk_tel"]
tocca2 = RL.S.tocca_of(A.collect(state=STATE))[0]
T.check("PK6 the session's new test (another build) is back in Per te as a «prova» card with «Va», and counted",
        len(new) == 1 and len(back) == 1 and back[0]["kind"] == "prova" and "ok" in labels(back[0]) and tocca2["prove"] == tocca1["prove"] + 1,
        json.dumps(back, ensure_ascii=False)[:400] + f" {tocca2}")
ok6, txt6 = RL.prova_op(dict(PHONE, result="ok"), str(new[0]) if new else "0")
T.check("PK6 its «Va» confirms", ok6 is True and cm("confirmed", "pk_tel")[0] == 0, txt6)

rc7, out7, _ = cm("prove")
pl = TK.prove_list(con)
T.check("PK7 the master still sees them: `task prove` (KO …) and prove_list.ko",
        rc7 == 0 and f"KO #{nums['pk_cli'][0]} pk_cli: il tasto non compare" in out7 and {x["id"] for x in pl["ko"]} >= {nums["pk_cli"][0], nums["pk_two"][0]},
        out7[-500:])

raw = (T.ROOT / "details" / "relay.md").read_text(encoding="utf-8")
c168 = raw.split("Contract 1.168", 1)[1].split("\nContract 1.", 1)[0] if "Contract 1.168" in raw else ""
fx = json.loads((T.ROOT / "tests" / "fixtures" / "relay" / "attese-rd-sample.json").read_text(encoding="utf-8"))
cr = json.loads((T.ROOT / "tests" / "fixtures" / "relay" / "cmd-result-sample.json").read_text(encoding="utf-8"))
pv = next((json.loads(r["text"]) for c, r in zip(cr["cmd"], cr["result"]) if c.get("op") == "prove" and r.get("ok") and str(r.get("text", "")).startswith("{")), {})
refused = [r for c, r in zip(cr["cmd"], cr["result"]) if c.get("op") == "prova" and c.get("result") == "ok" and r.get("ok") is False and "«Not working»" in r.get("text", "")]
T.check("PK8 the contract: details/relay.md has 1.168 (nonva, op prove, prove.ko, op prova); the fixtures: no «nonva», op prove with ko [], the refusal",
        all(x in c168 for x in ("`nonva`", "op `prove`", "`prove.ko`", "op `prova`")) and not [a for a in fx["attese"]["items"] if a["kind"] == "nonva"]
        and pv.get("ko") == [] and len(refused) == 1, c168[:300])

con.close()
T.rm(tmp)
T.finish()
