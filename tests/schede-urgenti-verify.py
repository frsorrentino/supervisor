#!/usr/bin/env python3
"""Una scheda puo' essere urgente, per tre soli motivi, e il suo promemoria non smette (28/12/2026, supervisor-schede-urgenti-28-12,
contratto 1.193). Due falle aperte hanno aspettato 42 e 47 ore: dopo 3 ore una scheda taceva per sempre.

SU1 task wait-ok --urgente falla|fermo|scadenza --intanto T: un altro motivo, la riga che manca, oltre 90 caratteri, o la riga
    senza motivo sono rifiutati e non aprono nessuna scheda; il rifiuto del motivo nomina i tre
SU2 task urgente: si mette, si cambia (l'ora resta) e si toglie su una scheda aperta; senza scheda aperta no; una scheda
    riscritta senza il segno lo dice
SU3 stato e attese: urgency {reason, meanwhile, at} sulla voce card di attention e su quella di attese; sulle altre il
    campo manca; una urgente di un compito in pausa c'e' lo stesso; le parole del testo non bastano; il taglio
    dello stato la tiene
SU4 l'orologio finto per due giorni, un giro ogni 5 minuti: dopo 1 ora, poi ogni 3, notte muta, uno solo al mattino; la scheda
    normale accanto suona due volte come prima; con la risposta smette
SU5 una scheda gia' vecchia: segnata adesso suona fra un'ora; tolto il segno non suona piu'
SU6 l'evento e la sveglia: urgent, mai quiet, la riga nel testo; un promemoria normale non ha urgent
SU7 il riepilogo della sera e l'avviso del mattino: le urgenti per prime, con la riga
SU8 la regola che ogni sessione riceve all'avvio (it, en) dice i tre motivi, sotto il tetto; il contratto e' in details/relay.md
"""
import copy
import datetime as dt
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
home = tmp / "home"
(home / ".claude").mkdir(parents=True)
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(tmp / "state"), "accounts": {"p": {"config_dir": str(home / ".claude")}}, "default_account": "p",
                           "workspace": {"root": str(tmp), "root_session_name": "tst-capo"},
                           "relay": {"dir": str(tmp / "relay"), "web_app_url": "https://app.example.test/"}}))
(tmp / "relay").mkdir()
talklog = tmp / "talk.log"
fake = tmp / "fake-cm"
fake.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> {talklog}\nexit 0\n")
fake.chmod(0o755)
fake_relay = tmp / "fake-relay-cm"   # il relay usa la CLI vera; i talk restano qui
fake_relay.write_text(f"#!/bin/sh\nif [ \"$1\" = talk ]; then printf '%s\\n' \"$*\" >> {talklog}; exit 0; fi\nexec {T.SCRIPTS / 'supervisor'} \"$@\"\n")
fake_relay.chmod(0o755)
ENV = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "TMUX", "TMUX_PANE", "CM_APPROVE_VIA")}
(tmp / "run").mkdir()
ENV.update({"CM_TASKS_DB": str(tmp / "t.db"), "CC_SUPERVISOR_CONFIG": str(cfg), "HOME": str(home), "CM_HOME": str(home), "CM_TASK_TALK_BIN": str(fake),
            "CM_RELAY_NO_PUSH": "1", "CM_RELAY_CM": str(fake_relay), "CM_TALK_CM": str(fake), "TMUX_TMPDIR": str(tmp / "run"),
            "CM_TMUX_ARGS": "-L schede-urgenti-verify", "XDG_RUNTIME_DIR": str(tmp / "run")})
os.environ.clear()
os.environ.update(ENV)
CLI = str(T.SCRIPTS / "supervisor")


def cm(*a, stdin=None):
    return subprocess.run([CLI, *a], input=stdin, capture_output=True, text=True, env=ENV, timeout=120)


def add(tid, session):
    c = {"schema_version": 1, "task": {"id": tid, "title": f"t {tid}", "short": f"breve {tid}", "plan": "p",
                                       "where": {"project": str(tmp), "session": session, "host": "local", "account": None},
                                       "check": {"cmd": "true", "cwd": str(tmp), "timeout_s": 30}, "perimeter": ["x"], "lane": "open", "depends_on": [],
                                       "route": "session", "hold": False, "attempts_max": 3, "data_class": "internal", "requested_by": "test",
                                       "outcome": {"expected": "x", "kind": "custom", "proof": "x"}}}
    r = cm("task", "add", "-", stdin=json.dumps(c))
    assert r.returncode == 0, r.stdout + r.stderr
    cm("task", "start", tid)


def req(tid):
    con = sqlite3.connect(tmp / "t.db")
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute("SELECT * FROM approvals WHERE task=? ORDER BY n", (tid,))]
    finally:
        con.close()


def ask(tid, *more, what="la correzione"):
    return cm("task", "wait-ok", tid, "--consiglio", "approva: si puo' annullare", "--what", what, "--where", "il sito", *more)


LINE = "Chiunque può leggere il database, senza login"
add("su-vecchia", "beta")
ask("su-vecchia", what="URGENTE: falla aperta, sito fermo, scade oggi")   # le parole non fanno l'urgenza
time.sleep(1.1)
add("su-falla", "alfa")
bad = [ask("su-falla", "--urgente", "importante", "--intanto", LINE), ask("su-falla", "--urgente", "falla"), ask("su-falla", "--intanto", LINE),
       ask("su-falla", "--urgente", "falla", "--intanto", "x" * 91), ask("su-falla", "--urgente", "falla", "--intanto", "  ")]
none = req("su-falla")
good = ask("su-falla", "--urgente", "falla", "--intanto", LINE)
u0 = json.loads(req("su-falla")[-1]["urgent"] or "null")
T.check("SU1 another reason, no line, a line with no reason, a line over 90 characters or empty: refused, and no card opens; the refusal of the reason names the three",
        all(r.returncode != 0 for r in bad) and none == [] and all(w in bad[0].stderr for w in ("falla", "fermo", "scadenza", "importante")) and "91" in bad[3].stderr
        and "--intanto" in bad[1].stderr, str([(r.returncode, r.stderr[-160:]) for r in bad]) + str(none))
T.check("SU1 with one of the three and its line the card is urgent, with when it was marked",
        good.returncode == 0 and u0 and {k: u0[k] for k in ("reason", "meanwhile")} == {"reason": "falla", "meanwhile": LINE} and abs(u0["at"] - time.time()) < 60
        and cm("task", "wait-ok", "su-falla", "--consiglio", "si", "--what", "x", "--where", "y", "--urgent", "fermo", "--meanwhile", "z" * 90).returncode == 0, f"{good.stderr} {u0}")

lost = ask("su-falla")
after = req("su-falla")[-1]["urgent"]
put = cm("task", "urgente", "su-falla", "scadenza", "--intanto", "Oggi scade il termine")
u1 = json.loads(req("su-falla")[-1]["urgent"] or "null")
time.sleep(1.1)
chg = cm("task", "urgente", "su-falla", "falla", "--intanto", LINE)
u2 = json.loads(req("su-falla")[-1]["urgent"] or "null")
refused = [cm("task", "urgente", "su-falla", "boh", "--intanto", "x"), cm("task", "urgente", "su-falla", "falla"), cm("task", "urgente", "su-falla")]
kept = json.loads(req("su-falla")[-1]["urgent"] or "null")
off = cm("task", "urgente", "su-falla", "--togli")
gone = req("su-falla")[-1]["urgent"]
add("su-senza", "alfa")
nocard = cm("task", "urgente", "su-senza", "falla", "--intanto", "x")
T.check("SU2 a card written again without the mark is normal, and the command says so",
        lost.returncode == 0 and after is None and "task urgente su-falla" in lost.stdout, lost.stdout + lost.stderr)
T.check("SU2 task urgente on an open card: it puts the mark, changes it and keeps when it was put, takes it away; the same refusals; no open card, no mark",
        put.returncode == chg.returncode == off.returncode == 0 and u1["reason"] == "scadenza" and u2 == {"reason": "falla", "meanwhile": LINE, "at": u1["at"]}
        and all(r.returncode != 0 for r in refused) and kept == u2 and gone is None and nocard.returncode != 0 and "su-senza" in nocard.stderr,
        str((put.stderr, u1, u2, [r.stderr[-120:] for r in refused], gone, nocard.stderr)))

cm("task", "urgente", "su-falla", "falla", "--intanto", LINE)
add("su-pausa", "beta")
ask("su-pausa", "--urgente", "fermo", "--intanto", "Il negozio non vende")
cm("task", "pause", "su-pausa", "--reason", "aspetta il cliente", "--waits", "external", "--recheck", "2d")
add("su-pausa-normale", "beta")
ask("su-pausa-normale")
cm("task", "pause", "su-pausa-normale", "--reason", "aspetta il cliente", "--waits", "external", "--recheck", "2d")
NOW = int(time.time())
ROWS = [{"name": n, "tmux": n, "status": "idle", "session_id": f"s-{n}"} for n in ("alfa", "beta")]


def load(name):
    sp = importlib.util.spec_from_file_location(name.replace("-", "_") + "_su", T.SCRIPTS / f"{name}.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


RL = load("cm-relay")
full = {"sessions": [{"name": n, "state": "idle"} for n in ("alfa", "beta")]}
items = RL.attese_view(full, NOW, ROWS) or []
att = {x["task"]: x for x in full.get("attention") or [] if x.get("kind") == "card"}
at_ = {a["task"]: a for a in items if a.get("task")}
want = json.loads(req("su-falla")[-1]["urgent"])
T.check("SU3 urgency {reason, meanwhile, at} on the card in attention and on its item in attese; on the other cards it is absent, whatever their words",
        att["su-falla"].get("urgency") == want == at_["su-falla"]["urgency"] and "urgency" not in att["su-vecchia"] and "urgency" not in at_["su-vecchia"], json.dumps([att, {k: v.get("urgency") for k, v in at_.items()}])[:900])
T.check("SU3 the urgent card of a paused task is in attention; the normal one of a paused task is not",
        "su-pausa" in att and "su-pausa-normale" not in att, str(sorted(att)))
fat = dict(RL.S.build_state({"rows": [], "prefixes": (), "ledger": [], "questions": {}}, NOW, fit=False), attention=full["attention"], notes=["n" * 100] * 200)
cut = RL.S.fit_state(copy.deepcopy(fat), 8)
cutc = {x["task"]: x for x in cut.get("attention") or [] if x.get("kind") == "card"}
T.check("SU3 a state over its cap loses the title of the cards, never the urgency", cutc["su-falla"]["title"] == "" and cutc["su-falla"].get("urgency") == want, str(cutc))

# SU4: due giorni, un giro ogni 5 minuti. Quiete [23, 7), il default
lt = time.localtime(NOW)


def at(day, hh, mm=0):
    return int(time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + day, hh, mm, 0, 0, 0, -1)))


def hm(t):
    x = time.localtime(t)
    return f"{(dt.date(*x[:3]) - dt.date(*time.localtime(at(0, 12))[:3])).days} {x.tm_hour:02d}:{x.tm_min:02d}"


clock = [0]
got = []
real_emit = RL.emit
RL.emit = lambda kind, title, body, **k: got.append((clock[0], kind, k.get("ref"), title, body, k.get("extra") or {}))


def run(cards, start, end, name):
    d = tmp / name
    d.mkdir(exist_ok=True)
    RL.rdir = lambda: d
    n = len(got)
    for t in range(start, end + 1, 300):
        clock[0] = t
        RL.attention_reminders({"attention": cards(t)}, t)
    return got[n:]


born = at(0, 19, 30)
urg = dict(att["su-falla"], since=born, urgency=dict(want, at=born))
nor = dict(att["su-vecchia"], since=at(0, 9))
answered = at(2, 12)
ev = run(lambda t: [x for x in (urg if born <= t < answered else None, nor if t >= at(0, 9) else None) if x], at(0, 8), at(2, 20), "r4")
rings = [hm(e[0]) for e in ev if e[1] == "attention_reminder" and e[2] == urg["ref"]]
nrings = [hm(e[0]) for e in ev if e[1] == "attention_reminder" and e[2] == nor["ref"]]
closed = [hm(e[0]) for e in ev if e[1] == "attention_closed"]
T.check("SU4 two days of a false clock: the urgent card of 19:30 rings after 1 hour, once in the morning and every 3 hours by day, never in the quiet hours, until the answer at 12:00",
        rings == ["0 20:30", "1 07:00", "1 10:00", "1 13:00", "1 16:00", "1 19:00", "1 22:00", "2 07:00", "2 10:00"] and closed == ["2 12:00"], f"{rings} {closed}")
T.check("SU4 the normal card next to it rings twice, after 1 and 3 hours, as before", nrings == ["0 10:00", "0 12:00"], str(nrings))

old = dict(att["su-falla"], since=at(0, 2))
old.pop("urgency")
mark, unmark = at(0, 14), at(0, 19)
ev5 = run(lambda t: [dict(old, urgency=dict(want, at=mark)) if mark <= t < unmark else old], at(0, 13), at(1, 22), "r5")
T.check("SU5 a card already old, marked at 14:00: it rings at 15:00 and 18:00; the mark taken away at 19:00, never again",
        [hm(e[0]) for e in ev5] == ["0 15:00", "0 18:00"], str([(hm(e[0]), e[1]) for e in ev5]))

# SU6
FCM, BUS = [], []
RL.emit = real_emit
r6 = tmp / "r6"
r6.mkdir()
RL.rdir = lambda: r6
RL.local_only = lambda: False
RL.key = lambda *a_, **k: b"k" * 32
RL.C.encrypt = lambda doc, k, z=False: doc
RL.rtdb = lambda method, path, doc=None, params=None, **k: BUS.append(doc)
RL.fcm_send = lambda data, topic=None: FCM.append(data) or True
RL.local_events_add = lambda *a_, **k: None
for t in (at(0, 13), at(0, 14)):
    RL.attention_reminders({"attention": [dict(att["su-falla"], since=at(0, 13), urgency=dict(want, at=at(0, 13))), dict(att["su-vecchia"], since=at(0, 13))]}, t)
evs = {e["ref"]: e for b in BUS for e in b.values()}
fcm = {f["ref"]: f for f in FCM}
eu, en_ = evs[att["su-falla"]["ref"]], evs[att["su-vecchia"]["ref"]]
fu, fn = fcm[att["su-falla"]["ref"]], fcm[att["su-vecchia"]["ref"]]
T.check("SU6 the event: urgent, its urgency, the line as text, no quiet; the wake-up urgent «1»; a normal reminder has none of them",
        eu["urgent"] is True and eu["urgency"]["reason"] == "falla" and eu["body"] == LINE and "quiet" not in eu and fu["urgent"] == "1" and "quiet" not in fu
        and "1 h" in eu["title"] and not {"urgent", "urgency"} & set(en_) and "urgent" not in fn and en_["body"] == "", f"{eu} {fu} {en_} {fn}")
FX = json.loads((T.ROOT / "tests" / "fixtures" / "relay" / "schede-urgenti-sample.json").read_text())
shape = lambda d: {k: shape(v) if isinstance(v, dict) else type(v).__name__ for k, v in d.items()}  # noqa: E731
real = {"attention": att["su-falla"], "attese_urgency": at_["su-falla"]["urgency"], "event": eu, "fcm": {k: v for k, v in fu.items() if k not in ("etag", "published_at")}}
T.check("SU6 the fixture has the fields and the types the code writes", shape({k: FX[k] for k in real}) == shape(real) and FX["event"]["urgency"] == FX["attese_urgency"] == FX["attention"]["urgency"],
        json.dumps(real, ensure_ascii=False))

# SU7
AV = load("cm-avvisi")
AV.night_queue = lambda: []
AV.quota_lines = lambda *a_, **k: (["quota: 10 %"], 0)
AV.monitor_cards = lambda: []
AV.firebase_line = lambda *a_, **k: (None, False)
AV.server_items = lambda: (None, None, 0)
eve = AV.evening_text()
rows7 = [x for x in eve.splitlines() if x.startswith("• ")]
mor = AV.morning_text()
T.check("SU7 the evening recap: the urgent ones on top, newer or not, with the word and the line; the normal ones after, without",
        len(rows7) >= 3 and all("URGENTE" in x for x in rows7[:2]) and LINE in "".join(rows7[:2]) and "Il negozio non vende" in "".join(rows7[:2])
        and not any("URGENTE</b>" in x for x in rows7[2:]), eve)
T.check("SU7 the morning notice: the urgent ones before every other section, each with its line",
        mor.split("\n\n")[1].startswith("<b>URGENTI</b>") and LINE in mor.split("\n\n")[1] and "su-vecchia" not in mor and "QUOTE" in mor.split("\n\n")[2], mor)
for tid in ("su-falla", "su-pausa"):
    cm("task", "urgente", tid, "--togli")
T.check("SU7 with none urgent the two notices are as before", "URGENT" not in AV.morning_text() and "URGENTE</b>" not in AV.evening_text(), AV.morning_text())

ker = [(T.PLUGIN / f"kernel_{x}.md").read_text() for x in ("it", "en")]
T.check("SU8 the rule every session gets at startup names the three reasons, in both languages, under the cap; the contract is in details/relay.md",
        all("`--urgente falla|fermo|scadenza --intanto T`" in k.split("\n12.")[1].split("\n13.")[0] and len(k) <= 3900 for k in ker)
        and "Contract 1.193" in (T.ROOT / "details" / "relay.md").read_text(), str([len(k) for k in ker]))
T.rm(tmp)
T.finish()
