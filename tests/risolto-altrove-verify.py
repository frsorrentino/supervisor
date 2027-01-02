#!/usr/bin/env python3
"""Una voce chiusa altrove non è più un avviso nel browser (02/01/2027, supervisor-risolto-altrove-02-01, contratto 1.202).
Bus finto, nessuna rete; la cifratura la prova web-push-verify.

RA1 la chiusura di una carta: nessuna push ai browser; la sveglia FCM con ref e wid e l'evento su /events ci sono ancora
RA2 la push dopo porta `closed` con ref, wid e at; senza chiusure il campo non c'è
RA3 quali: le ultime 24 ore, al massimo 20, dalla più recente, una per ref
RA4 una sessione con una voce chiusa e una nuova aperta (stesso ref): si toglie l'avviso vecchio, mai quello aperto, anche se la
    chiusura e l'apertura sono dello stesso giro
RA5 entro PLAIN_MAX: prima escono le chiusure più vecchie, poi si accorcia il testo; eventi illeggibili: la push parte lo stesso
RA6 l'esempio del contratto dice la stessa regola; details/relay.md
"""
import importlib.util
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
home, rd = tmp / "home", tmp / "relay"
(home / ".claude").mkdir(parents=True)
rd.mkdir()
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(tmp / "state"), "workspace": {"root": str(home)}, "accounts": {"p": {"config_dir": str(home / ".claude")}},
                           "default_account": "p", "relay": {"enabled": True, "dir": str(rd), "firebase_url": "https://finto-default-rtdb.example"}}))
for v in ("TMUX", "TMUX_PANE", "CLAUDECODE"):
    os.environ.pop(v, None)
os.environ.update({"CC_SUPERVISOR_CONFIG": str(cfg), "HOME": str(home), "CM_HOME": str(home), "CM_RELAY_NO_PUSH": "1"})
sp = importlib.util.spec_from_file_location("cm_relay_ra", T.SCRIPTS / "cm-relay.py")
RL = importlib.util.module_from_spec(sp)
sp.loader.exec_module(RL)
WP = RL.webpush_mod()

WEB, FCM, BUS, LOG = [], [], [], []
RL.C.save_key(str(rd), bytes(range(32)))
RL.log, RL.sa_project = LOG.append, lambda: "finto"
RL.rtdb = lambda method, path, obj=None, query=None, timeout=20: BUS.append((method, path, obj))
RL.fcm_send = lambda data, topic=None: FCM.append(data) or True
RL.webpush_subs = lambda now=None: {"pc": {"endpoint": "https://fcm.googleapis.com/fcm/send/x", "p256dh": "x", "auth": "x"}}
WP.encrypt = lambda plain, *a, **k: plain
WP.post = lambda endpoint, body, headers, context=None: WEB.append(json.loads(body)) or 201


def settle():
    for t in RL.threading.enumerate():
        if t.name == "web-push":
            t.join(30)


def giro(attention, now):
    """Un giro del relay con quelle voci aperte: lo stato sul disco e i promemoria, come in _push."""
    full = {"attention": attention, "sessions": []}
    RL.write_json(rd / "last-state.json", {"full": full, "seq": int(RL.read_json(rd / "last-state.json", {}).get("seq") or 0)})
    RL.attention_reminders(full, now)
    settle()


def emit(kind, ref=None, session=None, at=None, **extra):
    RL.emit(kind, session or "atlas", "un testo", ref=ref, session=session, now=at, extra=extra)
    settle()


def shown(push, notes):
    """La regola del contratto, come la fa il service worker: restano le notifiche {ref, wid, tag} che `closed` non toglie."""
    return [n["tag"] for n in notes if not any((n.get("ref") == c.get("ref") or (c.get("wid") and n.get("wid") == c["wid"])) and int(n["tag"].split("_")[0]) < c["at"] for c in push.get("closed") or [])]


now = int(time.time())
card = {"kind": "card", "ref": "w111", "wid": "w111", "title": "Pubblico?", "since": now - 60}

# ------------------------------------------------------------------ RA1, RA2
emit("question", ref="q-0", session="atlas")
T.check("RA2 nothing closed: no field", len(WEB) == 1 and "closed" not in WEB[0], str(WEB))
WEB.clear(), FCM.clear(), BUS.clear()
giro([card], now)
giro([], now + 20)
T.check("RA1 a closed card sends nothing to a browser", WEB == [], str(WEB))
T.check("RA1 phone and watch still get it: FCM with ref and wid, and the event on the bus", [(f["kind"], f.get("ref"), f.get("wid"), f.get("quiet")) for f in FCM] == [("attention_closed", "w111", "w111", "1")]
        and [b[1] for b in BUS if b[0] == "PATCH"] == ["events"], f"{FCM} {BUS}")
emit("question", ref="q-1", session="atlas")
c = (WEB[0].get("closed") if WEB else None) or []
T.check("RA2 the push after says which one to remove", len(WEB) == 1 and WEB[0]["ref"] == "q-1" and [(x["ref"], x["wid"]) for x in c] == [("w111", "w111")] and abs(c[0]["at"] - time.time()) < 60, str(WEB))

# ------------------------------------------------------------------ RA3
closed = lambda ref, at, wid=None: {"kind": "attention_closed", "ref": ref, "wid": wid, "ts": at, "key": f"{at}_1"}  # noqa: E731
many = [closed(f"w{i}", now - i * 60, f"w{i}") for i in range(30)] + [closed("old", now - 86401), closed("edge", now - 86000), closed("w3", now - 9000, "wx"), closed(None, now), {"kind": "question", "ref": "q9", "ts": now}]
got = getattr(WP, "closed_items", lambda *a: [])(many, {}, now)
T.check("RA3 the newest 20, one per ref, with its last moment", [x["ref"] for x in got] == [f"w{i}" for i in range(20)] and {"ref": "w3", "wid": "w3", "at": now - 180} in got, str(got)[:300])
got = getattr(WP, "closed_items", lambda *a: [])(many[30:], {}, now)
T.check("RA3 only the last 24 hours; no wid, no key", got == [{"ref": "w3", "wid": "wx", "at": now - 9000}, {"ref": "edge", "at": now - 86000}], str(got))

# ------------------------------------------------------------------ RA4
RL.write_json(RL.local_dir() / "events.json", {})
(rd / "reminders.json").unlink(missing_ok=True)
one = {"kind": "turn_blocking", "ref": "atlas", "session": "atlas", "title": "a", "since": now - 7200}
two = {"kind": "needs_you", "ref": "atlas", "session": "atlas", "title": "b", "since": now - 5}
giro([one], now - 7200)
WEB.clear()
giro([two], now)   # nello stesso giro la prima si chiude e si apre la seconda, che ha suonato prima della chiusura
emit("question", ref="q-2", session="borea")
notes = [{"tag": f"{now - 7190}_1", "ref": "atlas"}, {"tag": f"{now - 5}_2", "ref": "atlas"}]
T.check("RA4 same ref, closed and opened in one round: the old notice goes, the open one stays", len(WEB) == 1 and shown(WEB[0], notes) == [notes[1]["tag"]], str(WEB))
giro([], now + 10)
WEB.clear()
emit("turn_blocking", ref="atlas", session="atlas", at=int(time.time()) + 100)
mine = {"tag": WEB[0]["key"], "ref": "atlas"} if WEB else {}
T.check("RA4 both closed, a third one rings: the two go, never the one of this push", len(WEB) == 1 and shown(WEB[0], [*notes, mine]) == [mine["tag"]], str(WEB))

WEB.clear()
RL.write_json(rd / "last-state.json", {"seq": 50, "full": {"attention": [dict(two, since=now - 300), dict(one, since=now - 7200), dict(two, kind="turn_failed", since=now - 900)]}})
emit("question", ref="q-3", session="borea")
at = [x["at"] for x in (WEB[0].get("closed") if WEB else None) or [] if x["ref"] == "atlas"]
T.check("RA4 more than one open with that ref: the oldest one counts", at == [now - 7200], str(WEB))

# ------------------------------------------------------------------ RA5
lst = [{"ref": f"w{i:010d}", "wid": f"w{i:010d}", "at": now - i} for i in range(20)]
try:
    full_, small = WP.payload({"kind": "question", "title": "è" * 900, "body": "€" * 4000, "key": "k"}, lst), WP.payload({"kind": "question", "title": "a", "body": "b", "key": "k"}, lst)
except TypeError as ex:
    full_ = small = b"{}"
    LOG.append(str(ex))
f = json.loads(full_)
T.check("RA5 within the limit: the oldest closures go first, the text stays whole", len(full_) <= WP.PLAIN_MAX and f.get("body") == "€" * 600 and 0 < len(f.get("closed") or []) < 20 and f["closed"] == lst[:len(f["closed"])]
        and json.loads(small).get("closed") == lst, str(f)[-300:])
(RL.local_dir() / "events.json").write_text("{rotto")
WEB.clear()
RL.web_push([{"kind": "question", "ref": "q-3", "session": "atlas", "title": "t", "body": "b", "key": "k"}], wait=True)
T.check("RA5 events that cannot be read: the push leaves without the field", len(WEB) == 1 and "closed" not in WEB[0], f"{WEB} {LOG[-2:]}")

# ------------------------------------------------------------------ RA6
fx = json.loads((T.ROOT / "tests/fixtures/relay/web-push-closed.json").read_text())
before = [dict(n["data"], tag=n["tag"]) for n in fx["shown_before"]]
T.check("RA6 the example of the contract follows the rule", shown(fx["push"], before) == [n["tag"] for n in fx["shown_before"] if not n["closes"]] and json.loads(WP.payload(fx["push"], fx["push"]["closed"]) if WP.payload.__code__.co_argcount > 1 else b"{}") == fx["push"], str(shown(fx["push"], before)))
doc = (T.ROOT / "details/relay.md").read_text(encoding="utf-8")
T.check("RA6 contract 1.202", "Contract 1.202" in doc and "web-push-closed.json" in doc)

T.rm(str(tmp))
T.finish()
