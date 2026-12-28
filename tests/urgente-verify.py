#!/usr/bin/env python3
"""`supervisor needs-you --now` (contratto 1.180, 22/12/2026, chiesto per app-richiesta-in-vista-22-12): una richiesta che
scade in un minuto o due non e' mai silenziosa. Alle 17:31 una richiesta di impronta e' durata 2 min 20 s e la persona, al PC
nella chat giusta, non l'ha vista: l'evento di una sessione usata al PC e' quieto.

UR1 il comando: --now scrive urgent nel file, con le altre opzioni e in ogni posizione, e non entra nel motivo; senza, niente
UR2 stato: urgent in sessions[].needs_you e nella voce di attention; senza --now il campo manca
UR3 evento: con la persona al PC (at_pc) quello urgente ha urgent e non quiet; uno normale resta quieto; gli altri eventi della
    stessa sessione restano quieti; la sveglia FCM porta urgent «1» e niente quiet
UR4 la fixture e' quello che scrive il codice; il kernel (it, en) dice --now; il contratto e' in details/relay.md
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
home = tmp / "home"
(home / ".claude").mkdir(parents=True)
state, rdir = tmp / "state", tmp / "relay"
state.mkdir()
rdir.mkdir()
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(state), "default_account": "personal", "workspace": {"root": str(tmp)},
                           "accounts": {"personal": {"config_dir": str(home / ".claude")}},
                           "relay": {"enabled": True, "dir": str(rdir), "firebase_url": "http://127.0.0.1:9", "service_account": str(tmp / "sa.json")}}))
os.environ.update(CC_SUPERVISOR_CONFIG=str(cfg), HOME=str(home), CM_HOME=str(home), CM_PROC_SCAN_PIDS="")


def load(name):
    sp = importlib.util.spec_from_file_location(name.replace("-", "_") + "_ur", T.SCRIPTS / f"{name}.py")
    m = importlib.util.module_from_spec(sp)
    sys.modules[sp.name] = m
    sp.loader.exec_module(m)
    return m


NY = load("cm-needsyou")
FX = json.loads((T.ROOT / "tests" / "fixtures" / "relay" / "needs-you-urgent-sample.json").read_text())
ROW = {"name": "atlas-shop", "tmux": "atlas-shop", "status": "idle", "session_id": "S-A", "account": "personal"}
NY.own_row = lambda: ROW
NY.session_row = lambda name: ROW
F = state / "needs-you" / "S-A.json"


def ask(*argv):
    F.unlink(missing_ok=True)
    rc = NY.main(list(argv))
    return rc, json.loads(F.read_text()) if F.exists() else {}


WHAT = FX["session_needs_you"]["reason"]
a = [ask(WHAT, "--now"), ask("--now", WHAT, "--until", "test -f x", "--expires", "2m"), ask(WHAT, "--session", "atlas-shop", "--from", "desk", "--now")]
rc0, plain = ask(WHAT)
T.check("UR1 needs-you --now, before or after the text and with the other options: urgent in the file, never in the reason; without it no field",
        all(rc == 0 and r.get("urgent") is True and r.get("reason") == WHAT for rc, r in a) and a[1][1].get("until") == "test -f x"
        and a[1][1]["expires_at"] - a[1][1]["at"] == 120 and rc0 == 0 and plain.get("reason") == WHAT and "urgent" not in plain, f"{a} {plain}")

REQ = rdir / "push-req" / "hook"
REQ.unlink(missing_ok=True)
rc1, gone = NY.main(["--clear"]), not F.exists()
woke = REQ.exists()
REQ.unlink(missing_ok=True)
rc2 = NY.main(["--clear"])
T.check("UR5 needs-you --clear asks the relay for a push at once, like the opening; with nothing open it does not", rc1 == rc2 == 0 and gone and woke and not REQ.exists(), f"{rc1} {gone} {woke}")

RL = load("cm-relay")
S = RL.S
NOW = 1789210800
rec = dict(a[1][1], at=1789210700, expires_at=1789210820)
rec.pop("until")
ROW_PC = dict(ROW, attached=True, pc_activity=NOW - 20)
OUT = {"event": "stop", "session_id": "S-A", "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - 5)), "tail": "Esito: provato."}


def st(ny, led=()):
    return S.build_state({"rows": [ROW_PC], "prefixes": (), "ledger": list(led), "questions": {}, "needs_you": {"atlas-shop": ny} if ny else {}}, NOW, fit=False)


s0, su, sn = st(None), st(rec, [OUT]), st({k: v for k, v in rec.items() if k != "urgent"}, [OUT])
u, n = su["sessions"][0], sn["sessions"][0]
au, an = su["attention"][0], sn["attention"][0]
T.check("UR2 the state: urgent on the session's needs_you and on its attention item; absent on a plain request",
        u["needs_you"].get("urgent") is True and au.get("urgent") is True and "urgent" not in n["needs_you"] and "urgent" not in an and u.get("at_pc") is True, f"{u['needs_you']} {au} {an}")

evu, _ = S.events_between(s0, su, 1789210701)
evn, _ = S.events_between(s0, sn, 1789210701)
eu, en_ = [next(e for e in x if e["kind"] == "needs_you") for x in (evu, evn)]
rest = [e for e in evu if e["kind"] != "needs_you"]
FCM = []
DB = {}
RL.fcm_send = lambda data, topic=None: FCM.append({k: str(v) for k, v in data.items() if v is not None}) or True
RL.key = lambda *a_, **k: b"k" * 32
RL.C.encrypt = lambda doc, k, z=False: {"v": 1, "enc": json.dumps(doc)}
RL.rtdb = lambda method, path, doc=None, params=None, **k: DB.update({path: doc})
RL.log = lambda *a_, **k: None
RL.collect_sources = lambda now: {"rows": [], "prefixes": (), "state_max_kb": 8}
RL.S.build_state = lambda src, now, fit=False: dict(su, ts=now)
RL.S.fit_state = lambda s, kb: s
RL.S.events_between = lambda old, new, now, seq, warn_pct=95: ([eu, en_], seq + 2)
for name in ("note_tail_paths", "push_tails", "attention_reminders", "unseen_notice", "fallback_clear", "prune_events", "prune_share", "prune_local", "guest_push"):
    setattr(RL, name, lambda *a_, **k: None)
m = {}
RL._push(False, time.time(), m)
if m.get("post"):
    m["post"]()
fu, fn = (FCM + [{}, {}])[:2]
T.check("UR3 with the person at the PC: the urgent event has urgent and no quiet, a plain one stays quiet, the session's other events too",
        eu.get("urgent") is True and "quiet" not in eu and en_.get("quiet") is True and "urgent" not in en_ and rest and all(e.get("quiet") is True and "urgent" not in e for e in rest),
        f"{eu} {en_} {rest}")
T.check("UR3 its wake-up: urgent «1» and no quiet; the plain one quiet «1» and no urgent",
        fu.get("urgent") == "1" and "quiet" not in fu and fn.get("quiet") == "1" and "urgent" not in fn, str(FCM))

want_a = dict(FX["attention"], wid=au.get("wid"))
T.check("UR4 the fixture is what the code writes: the session's field, the attention item, the event, the wake-up",
        u["needs_you"] == FX["session_needs_you"] and au == want_a and FX["attention"]["wid"] == au.get("wid") and eu == FX["event"]
        and {k: v for k, v in fu.items() if k not in ("etag", "published_at")} == FX["fcm"], f"{u['needs_you']} | {au} | {eu} | {fu}")
ker = [(T.PLUGIN / f"kernel_{x}.md").read_text() for x in ("it", "en")]
T.check("UR4 the rule every session gets at startup names --now, in both languages, under the cap; the contract block is there",
        all("`--now`" in k.split("\n11.")[1].split("\n12.")[0] and len(k) <= 3900 for k in ker)
        and "Contract 1.180" in (T.ROOT / "details" / "relay.md").read_text(), str([len(k) for k in ker]))
T.rm(tmp)
T.finish()
