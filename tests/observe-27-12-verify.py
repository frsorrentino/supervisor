#!/usr/bin/env python3
"""I tre difetti veri fra le note di claude-observe dal 24/12 (27/12/2026, supervisor-observe-27-12).

OB1 talk: le opzioni valgono anche prima del testo (nota 042cb542: `talk NOME --no-wait TESTO` usciva 2 con tutto il testo
    nell'errore); senza testo e' l'uso, non un messaggio «--no-wait»; il testo che comincia con «--» resta testo; verso un
    altro host gli argomenti arrivano nell'ordine di sempre
OB2 root: la stessa approvazione rimandata (nota c63077fc: rete caduta prima della risposta, l'app l'ha mandata altre due
    volte) → «gia' approvata», senza chiamare il servizio; una richiesta mai approvata resta «non aspetta piu'»
OB3 permesso chiuso da Claude Code allo scadere (nota a59b23e9: la domanda restava sul telefono fino al comando dopo): il
    segno va via appena la trascrizione ha il risultato di quel comando, e parte la push; col dialogo ancora aperto, col
    risultato di un altro comando o di uno uguale ma di prima, resta
OB4 il demone lo guarda da se', senza aspettare un hook
"""
import importlib.util
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
state = tmp / "s"
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(state), "accounts": {"personal": {"config_dir": str(tmp / "c")}}, "default_account": "personal",
                           "workspace": {"root": str(tmp)}, "relay": {"enabled": True, "dir": str(tmp / "r")}, "registry": {"file": str(tmp / "reg.json"), "good_file": str(tmp / "good.json")}}))
(tmp / "r").mkdir()
state.mkdir()
os.environ.update({"CC_SUPERVISOR_CONFIG": str(cfg), "HOME": str(tmp), "CM_HOME": str(tmp), "CM_RELAY_NO_PUSH": "1", "CM_PROC_SCAN_PIDS": "",
                   "CM_TMUX_ARGS": f"-L cm-observe-{os.getpid()}"})


def load(n):
    sp = importlib.util.spec_from_file_location(n.replace("-", "_"), T.SCRIPTS / f"{n}.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


# ------------------------------------------------------------------ OB1
TK = load("cm-talk")
put, remote = [], []


class Box:
    @staticmethod
    def known_session(name):
        return True, str(tmp)

    @staticmethod
    def put(name, text, who, cwd, sender_kind=None):
        put.append((name, text))
        return {"id": "abc123"}


class Remote:
    @staticmethod
    def resolve(name):
        return name.startswith("pc:")

    @staticmethod
    def cmd_talk(argv):
        remote.append(argv)
        return 0


real_load = TK._load
TK.inbox, TK.find = (lambda: Box), (lambda name: None)
TK._load = lambda n: Remote if n == "cm-rsession" else real_load(n)


def talk(*argv):
    put.clear(), remote.clear()
    try:
        rc = TK.cmd_talk(list(argv))
    except SystemExit as e:
        rc = e.code
    return rc, list(put), list(remote)


TEXT = "NOMI A POSTO: commit pronto, il push aspetta"
got = {a: talk("atlas", *a) for a in (("--no-wait", TEXT), ("--wait", "30", "--no-wait", TEXT), ("--no-wait", TEXT, "--quiet", "2"), (TEXT, "--no-wait"))}
T.check("OB1 options before the text, on both sides of it, and after it: the text arrives whole", all(v[0] == 0 and v[1] == [("atlas", TEXT)] for v in got.values()), str(got))
r = talk("atlas", "--no-wait")
T.check("OB1 an option and no text is a usage error, not a message that says «--no-wait»", r[0] == 2 and r[1] == [], str(r))
r, r2 = talk("atlas", "--resume non funziona, guarda"), talk("atlas", TEXT, "--boh")
T.check("OB1 a text that starts with «--» is still the text; an unknown option after the text is still refused", r[:2] == (0, [("atlas", "--resume non funziona, guarda")]) and r2[0] == 2 and not r2[1], str((r, r2)))
r = talk("pc:atlas", "--wait", "5", TEXT)
T.check("OB1 to another host: name, text, options in the order that side reads", r[2] == [["pc:atlas", TEXT, "--wait", "5"]], str(r))

# ------------------------------------------------------------------ OB2
RT = load("cm-root")
calls = []
RT.service_call = lambda m, **k: calls.append(m) or {"v": 1, "ok": True}
RT.push = RT.spawn_follow = lambda *a: None
FIRMA, NOW = {"tipo": "keystore", "key_id": "a2V5", "firma": "MEUCIQ"}, int(time.time())
(state / "root").mkdir()


def request(n, **k):
    rid = str(n) * 32
    (state / "root" / f"{rid}.json").write_text(json.dumps({"id": rid, "sessione": "atlas", "creata": NOW - 60, "scade": NOW + 600, **k}))
    return RT.relay_op("root_approva", {"firma": FIRMA}, rid, str(state), NOW)


done, running = request(1, stato="finita", firmata=NOW - 30, exit=0, scade=NOW - 5), request(2, stato="in_esecuzione", firmata=NOW - 30)
T.check("OB2 the same approval sent again, the command finished or still running: «già approvata», ok, the service not called",
        done[0] is True and running[0] is True and "già approvata" in RT.M(done[1], **done[2]) and calls == [], str((done, running, calls)))
closed = [request(3, stato="annullata"), request(4, stato="in_attesa", scade=NOW - 1), request(5, stato="rifiutata"), request(6, stato="firma_non_valida")]
T.check("OB2 a request cancelled, expired, refused or with a bad signature was never approved: still «non aspetta più»", all(x[0] is False and x[1] == "root.not_waiting" for x in closed) and calls == [], str(closed))

# ------------------------------------------------------------------ OB3
HK, RL = load("cm-hook"), load("cm-relay")
tr = tmp / "transcript.jsonl"
CMD = "set -e; rm -rf \"$PROVA/uno\"\n" + "echo ok; " * 60   # piu' lungo dei 300 caratteri che il segno tiene
ISO = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")  # noqa: E731
asked = time.time() - 125
use = lambda i, cmd, t: {"type": "assistant", "timestamp": ISO(t), "message": {"content": [{"type": "tool_use", "id": i, "name": "Bash", "input": {"command": cmd}}]}}  # noqa: E731
res = lambda i, t: {"type": "user", "timestamp": ISO(t), "message": {"content": [{"type": "tool_result", "tool_use_id": i, "content": "Permission for this command was denied by a built-in Claude Code safety check"}]}}  # noqa: E731
flag = state / "waiting" / "sid"
pushes = []
RL.push_request = lambda origin="?": pushes.append(origin)


def world(*rows):
    flag.parent.mkdir(exist_ok=True)
    flag.write_text(json.dumps(HK.waiting_summary({"tool_name": "Bash", "tool_input": {"command": CMD}, "transcript_path": str(tr)})))
    os.utime(flag, (asked, asked))
    tr.write_text("".join(json.dumps(x) + "\n" for x in rows))
    pushes.clear()
    settle = getattr(RL, "settle_waiting", None)
    n = settle() if settle else None
    return n, flag.exists(), list(pushes)


before = [use("t0", CMD, asked - 60), res("t0", asked - 50), use("t1", CMD, asked - 0.2)]
T.check("OB3 the dialog is open (an equal command finished before it): the question stays, no push", world(*before) == (0, True, []), str(world(*before)))
other = before + [use("t2", "ls", asked + 1), res("t2", asked + 2)]
T.check("OB3 the result of another command does not close it", world(*other) == (0, True, []), str(world(*other)))
late = before + [res("t1", asked + 120)]
got = world(*late)
T.check("OB3 Claude Code blocked the request after its 2 minutes: the question goes away and the app is told", got[0] == 1 and got[1] is False and len(got[2]) == 1, str(got))
flag.write_text(json.dumps({"tool": "Bash", "input": {"command": CMD}}))
T.check("OB3 a flag of an earlier version, with no transcript, is left alone", getattr(RL, "settle_waiting", lambda: None)() == 0 and flag.exists(), "")

# OB4: il ciclo vero del demone, senza nessun hook
world(*before)
seen = []
RL.push = lambda **k: seen.append(k)
for n in ("riassunti_tick", "cerca_tick", "_trim"):
    setattr(RL, n, lambda *a: None)
w = next(c for c in vars(RL).values() if isinstance(c, type) and hasattr(c, "pending") and hasattr(c, "run"))()
w.start()
time.sleep(1)
open_ = flag.exists()
with open(tr, "a") as f:
    f.write(json.dumps(res("t1", time.time())) + "\n")
gone = T.wait_until(lambda: not flag.exists(), 6)
w.stop.set()
w.join(5)
T.check("OB4 the daemon sees it by itself within a few seconds of the result, no hook needed", open_ and gone and not flag.exists(), str((open_, gone)))

T.rm(tmp)
T.finish()
