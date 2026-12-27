#!/usr/bin/env python3
"""supervisor dates: tutto quello che ha una data, dalla piu' vicina (27/12/2026, supervisor-date-27-12).

DA1 le tre fonti con le stesse chiavi, in ordine: ricontrollo di una pausa, accesso, suggerimento con due scadenze
DA2 `who`: la pausa che aspetta la persona, l'accesso e il suggerimento sono suoi, le altre pause delle sessioni
DA3 fuori: ieri, una pausa ripresa, un compito chiuso, un suggerimento scaduto; quella di oggi gia' passata resta
DA4 `suggest add --due`: obbligatoria con --kind deadline, una data sbagliata si rifiuta; `suggest due` la scrive su una voce
    gia' in coda, `--none` la toglie, un id che non c'e' si rifiuta
DA5 senza niente: [] e una riga; un'opzione che non c'e' esce con 2
"""
import datetime as dt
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
state = tmp / "state"
state.mkdir()
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(state), "workspace": {"root": str(tmp)}, "default_account": "p", "accounts": {"p": {"config_dir": str(tmp / ".claude")}}}))
os.environ.update(CC_SUPERVISOR_CONFIG=str(cfg), CM_HOME=str(tmp), HOME=str(tmp), CM_SUGGESTIONS=str(tmp / "suggestions.json"))
SUP = str(T.SCRIPTS / "supervisor")


def sup(*a):
    r = subprocess.run([SUP, *a], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def dates():
    rc, out, err = sup("dates", "--json")
    try:
        return json.loads(out)
    except ValueError:
        return [{"at": 0, "err": err[:200]}]


none = sup("dates", "--json"), sup("dates"), sup("dates", "--nonesiste")
T.check("DA5 with nothing: [] and one line; an option that is not there exits 2", none[0][:2] == (0, "[]") and none[1][:2] == (0, "nessuna data") and none[2][0] == 2, str(none))

day = lambda n, h=0, m=0: int(dt.datetime.combine(dt.date.today() + dt.timedelta(days=n), dt.time(h, m)).timestamp())  # noqa: E731
sp = importlib.util.spec_from_file_location("cm_tasks_da", T.SCRIPTS / "cm-tasks.py")
TK = importlib.util.module_from_spec(sp)
sp.loader.exec_module(TK)
con = TK.connect()


def pause(tid, recheck, waits="external", st="approved", resumed=None, short=None):
    c = {"schema_version": 1, "task": {"id": tid, "title": f"titolo di {tid}", "short": short}}
    con.execute("INSERT INTO tasks (id, project, session, title, state, contract, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)", (tid, str(tmp), "alfa", f"titolo di {tid}", st, json.dumps(c), 1, 1))
    con.execute("INSERT INTO pauses (task, at, by_, reason, waits, recheck, resumed_at) VALUES (?,?,?,?,?,?,?)", (tid, 1, "master", "aspetta", waits, recheck, resumed))


pause("alfa-chiavi-01-01", day(3, 9), short="Chiavi vecchie")
pause("alfa-cliente-01-01", day(1), waits="person")
pause("alfa-ieri-01-01", day(-1, 12)); pause("alfa-ripresa-01-01", day(2), resumed=5); pause("alfa-chiusa-01-01", day(2), st="done")
pause("alfa-stamattina-01-01", day(0, 0, 1))
con.commit()
(state / "login-expiry.json").write_text(json.dumps({"at": 1, "accounts": {"p": {"label": "personale", "logged_in": True, "expires_at": day(2, 7, 22)}, "q": {"label": "altro", "logged_in": True, "expires_at": None}}}))
iso = lambda t, f="%Y-%m-%d": time.strftime(f, time.localtime(t))  # noqa: E731
add = ("suggest", "add", "--kind", "deadline", "--text", "Tassa e casella", "--prompt", "x", "--ttl", "5d")
no, bad = sup(*add, "--key", "k0"), sup(*add, "--key", "k0", "--due", "31/12")
rc, sid, err = sup(*add, "--key", "k1", "--due", f"{iso(day(4))},{iso(day(9, 9, 30), '%Y-%m-%dT%H:%M')}")
got = dates()
want = [("alfa-stamattina-01-01", day(0, 0, 1), False, "sessions", "task"), ("alfa-cliente-01-01", day(1), True, "me", "task"), ("p", day(2, 7, 22), False, "me", "login"),
        ("alfa-chiavi-01-01", day(3, 9), False, "sessions", "task"), (sid, day(4), True, "me", "suggestion"), (sid, day(9, 9, 30), False, "me", "suggestion")]
rows = [(x.get("id"), x.get("at"), x.get("all_day"), x.get("who"), x.get("source")) for x in got]
T.check("DA1 the three sources in one list, the nearest first, each with the same keys; a suggestion with two deadlines is there twice",
        [r[:2] for r in rows] == [w[:2] for w in want] and all(set(x) == {"at", "all_day", "text", "who", "source", "id"} for x in got)
        and [x["text"] for x in got][2:5] == ["scade l'accesso «personale»", "Chiavi vecchie", "Tassa e casella"], str(got))
T.check("DA2 who and the whole days: the person's pause, the login and the suggestion are hers, the other pauses the sessions'", rows == want, str(rows))
sg = json.loads((tmp / "suggestions.json").read_text())
sg["items"].append({"id": "s-vecchia", "kind": "deadline", "key": "k9", "text": "andata", "prompt": "x", "at": 1, "expires_at": 2, "due": [day(5)]})
sg["items"].append({"id": "s-coda", "kind": "deadline", "key": "k8", "text": "gia' in coda", "prompt": "x", "at": 1, "expires_at": day(30)})
(tmp / "suggestions.json").write_text(json.dumps(sg))
ids = {x["id"] for x in dates()}
T.check("DA3 out: yesterday, a pause resumed, a closed task, a suggestion that expired; today's stays though its time is past",
        ids == {w[0] for w in want}, str(ids))
d1 = sup("suggest", "due", "s-coda", iso(day(6))); one = [x for x in dates() if x["id"] == "s-coda"]
d2 = sup("suggest", "due", "s-coda", "--none"); two = [x for x in dates() if x["id"] == "s-coda"]
d3, d4 = sup("suggest", "due", "s-nessuna", iso(day(6))), sup("suggest", "due", "s-coda", "domani")
T.check("DA4 --due: a deadline needs it and a wrong date is refused; `suggest due` writes it on one already queued, --none takes it away, an unknown id is refused",
        no[0] != 0 and "needs its date" in no[2] and bad[0] != 0 and rc == 0 and d1[0] == 0 and [x["at"] for x in one] == [day(6)] and d2[0] == 0 and two == []
        and d3[0] != 0 and d4[0] != 0, str((no, bad, d1, one, d2, two, d3, d4)))
T.finish()
