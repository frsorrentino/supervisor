#!/usr/bin/env python3
"""Gli scambi fra sessioni per la vista «Handoff» dell'app (contratto 1.179, 16/12/2026, chiesto da supervisor-app).

Fonte: la casella di supervisor. I `talk` ci sono gia' (origine session); dalla 1.179 l'hook UserPromptSubmit ci scrive
anche i messaggi SendMessage che la sessione riceve (<cross-session-message>), con origine «peer», il mittente dal
from-name e l'id della sessione che li riceve. Esito: il primo stop della destinataria dopo la consegna, dal registro.

HF1 un <cross-session-message> diventa un record «peer» nella casella di chi lo riceve: mittente, testo interno,
    consegnato, via send, cartella e session_id della destinataria
HF2 due messaggi nello stesso prompt: due record
HF3 un messaggio gia' in casella come `talk` (stesso testo, recente) non si registra due volte
HF4 talk fuori da una sessione tmux (demone, cron) si firma col nome di ripiego e marca sender_kind system
HF5 items: dal piu' recente, talk e send, file citati, esito {line, type, at} del primo stop dopo la consegna (per
    session_id se c'e', altrimenti per cartella), null senza; esclusi i messaggi automatici (anche i vecchi firmati
    col nome di ripiego), quelli del telefono, quelli di oltre 7 giorni; al massimo 30
HF6 counts: quanti scambi per sessione nella finestra
HF7 la fixture handoffs-sample.json e' quello che op da' su questa casella, at a parte
HF8 /state: sessions[].handoffs_n dal conteggio, assente con zero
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
home = tmp / "home"
(home / ".claude").mkdir(parents=True)
state, rdir, ws = tmp / "state", tmp / "relay", tmp / "ws"
for d in (state, rdir):
    d.mkdir()
proj = ws / "personale" / "alfa"
mproj = ws / "master"
for d in (proj, mproj):
    d.mkdir(parents=True)
cfg = tmp / "config.json"
cfg.write_text(json.dumps({
    "language": "it", "state_dir": str(state), "default_account": "personale", "workspace": {"root": str(ws)},
    "accounts": {"personale": {"config_dir": str(home / ".claude")}}, "talk": {"from_name": "supervisor"},
    "relay": {"enabled": False, "dir": str(rdir)}}))
ENV = dict(os.environ, CC_SUPERVISOR_CONFIG=str(cfg), HOME=str(home), CM_HOME=str(home), CM_PROC_SCAN_PIDS="")
for k in ("CM_FIRST_PROMPT_BY", "CM_FIRST_PROMPT_SHA", "TMUX_PANE", "TMUX"):
    ENV.pop(k, None)
os.environ.update({"CC_SUPERVISOR_CONFIG": str(cfg), "HOME": str(home), "CM_HOME": str(home)})
os.environ.pop("TMUX_PANE", None)
SID = "aaaa1111-0000-4000-8000-0000000000a1"
BOX = state / "inbox" / "alfa"


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), T.SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def prompt(text):
    return subprocess.run([sys.executable, str(T.SCRIPTS / "cm-hook.py"), "UserPromptSubmit"],
                          input=json.dumps({"session_id": SID, "cwd": str(proj), "prompt": text, "transcript_path": ""}),
                          capture_output=True, text=True, env=dict(ENV, CM_HOOK_TMUX_NAME="alfa"), cwd=str(proj), timeout=60)


def peers():
    out = []
    for p in BOX.glob("*.json") if BOX.is_dir() else []:
        r = json.loads(p.read_text())
        if r.get("origin") == "peer":
            out.append(r)
    return sorted(out, key=lambda r: r["created"])


def csm(name, body):
    return f'<cross-session-message from="uds:/run/user/1000/cc-socks/1.sock" from-name="{name}" from-mode="bypass">\n{body}\n</cross-session-message>'


# ------------------------------------------------------------------ HF1-HF3 l'hook
r1 = prompt(csm("beta", "Ho pubblicato la 0.8.244, prova tu."))
p1 = peers()
T.check("HF1 a <cross-session-message> becomes a «peer» record in the receiver's box: sender from from-name, inner text, delivered, via send, the receiver's folder and session id",
        r1.returncode == 0 and len(p1) == 1
        and {k: p1[0].get(k) for k in ("to", "from", "text", "status", "via", "to_cwd", "to_sid")}
        == {"to": "alfa", "from": "beta", "text": "Ho pubblicato la 0.8.244, prova tu.", "status": "delivered", "via": "send",
            "to_cwd": os.path.realpath(proj), "to_sid": SID}, f"{r1.returncode} {r1.stderr[-300:]} {p1}")
r2 = prompt(csm("gamma", "Primo.") + "\n" + csm("delta", "Secondo."))
p2 = peers()
T.check("HF2 two messages in one prompt: two records, each with its sender",
        r2.returncode == 0 and [(r["from"], r["text"]) for r in p2[1:]] == [("gamma", "Primo."), ("delta", "Secondo.")], str(p2))
IB = load("cm-inbox")
talk = IB.put("alfa", "Rifai la prova del compito X.", "master", str(proj))
IB.mark(talk["id"], "delivered", "socket")
r3 = prompt(csm("master", "Rifai la prova del compito X."))
T.check("HF3 a message already in the box as a `talk` (same text, recent) is not recorded twice",
        r3.returncode == 0 and len(peers()) == 3, str(peers()))

# ------------------------------------------------------------------ HF4 talk fuori da tmux
TK = load("cm-talk")
T.check("HF4 talk outside a tmux session signs with the fallback name and marks sender_kind system; put keeps sender_kind",
        TK.sender() == ("supervisor", "system")
        and IB.put("alfa", "x", "supervisor", str(proj), sender_kind="system").get("sender_kind") == "system", str(TK.sender()))

# ------------------------------------------------------------------ HF5-HF7 l'elenco
for d in (state / "inbox").iterdir():
    for f in d.glob("*.json"):
        f.unlink()
NOW = 1797400000
D = 86400


def rec(rid, to, sender, text, created, origin="session", to_cwd=proj, **kw):
    r = {"id": rid, "to": to, "to_cwd": str(to_cwd), "from": sender, "text": text, "created": created, "expires": created + 2 * D,
         "status": "delivered", "delivered_at": created + 1, "via": "socket", "origin": origin}
    r.update(kw)
    (state / "inbox" / to).mkdir(parents=True, exist_ok=True)
    (state / "inbox" / to / f"{rid}.json").write_text(json.dumps(r))


rec("a00001", "alfa", "master", "Correggi la relazione in /home/u/ws/alfa/relazione.docx e mandami il PDF.", NOW - 3600)
rec("a00002", "master", "alfa", "Fatto: il PDF è in ~/ws/alfa/out/relazione.pdf, guarda pagina 3.", NOW - 1800, origin="peer",
    to_cwd=mproj, via="send", to_sid="mmmm")
rec("a00003", "alfa", "supervisor", "alfa: fatto alle 10:00 — «x» si è verificata (il comando è uscito 0). Riprendi.", NOW - 900)   # vecchio automatico
rec("a00004", "alfa", "supervisor", "Prova ritirata.", NOW - 800, sender_kind="system")
rec("a00005", "alfa", "relay", "Dall'utente via telefono. ciao", NOW - 700, origin="relay")
rec("a00006", "alfa", "master", "Vecchio.", NOW - 8 * D)
rec("a00007", "alfa", "master", "In attesa.", NOW - 600, status="pending", delivered_at=None)
rec("a00008", "alfa", "supervisor", "Dalla sessione supervisor.", NOW - 500, sender_kind="session")
rec("a00009", "master", "alfa", "alfa aspetta l'utente: il login.", NOW - 400, to_cwd=mproj, via="silent")   # vecchia copia di un needs-you
rec("a00010", "master", "alfa", "alfa aspetta l'utente: il codice.", NOW - 300, to_cwd=mproj, via="silent", sender_kind="system")
rec("a00011", "alfa", "pin", "PIN cambiato.", NOW - 200)
rec("a00012", "alfa", "supervisor offload", "Il lavoro su win e' finito.", NOW - 100)


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t))


LEDGER = [
    {"ts": iso(NOW - 3700), "event": "stop", "session_id": "s-alfa", "cwd": str(proj), "esito": "Esito: prima", "tail": "Esito: prima\nTipo: fatto"},
    {"ts": iso(NOW - 3000), "event": "stop", "session_id": "s-alfa", "cwd": str(proj),
     "esito": "Esito: relazione corretta, PDF in out/", "tail": "Ho corretto.\n\nEsito: relazione corretta, PDF in out/\nTipo: fatto\nWatch: PDF pronto"},
    {"ts": iso(NOW - 2900), "event": "stop", "session_id": "s-alfa", "cwd": str(proj), "esito": "Esito: dopo", "tail": "Esito: dopo\nTipo: risposta"},
    {"ts": iso(NOW - 1000), "event": "stop", "session_id": "altro", "cwd": str(mproj), "esito": "Esito: un'altra sessione nella cartella", "tail": "Esito: x\nTipo: fatto"},
]
HO = load("cm-handoffs")
it = HO.items("alfa", now=NOW, ledger=LEDGER)
T.check("HF5 items: newest first; talk and send; automatic ones (flagged; old ones signed with the fallback name, pin or offload, or the silent copies of a needs-you), the phone's and those over 7 days left out",
        [x["id"] for x in it] == ["a00008", "a00007", "a00002", "a00001"], json.dumps(it)[:600])
by = {x["id"]: x for x in it}
T.check("HF5 a talk delivered: every field; outcome = the receiver's first stop after delivery (Esito line, type key, at); files cited",
        by["a00001"] == {"id": "a00001", "from": "master", "to": "alfa", "at": NOW - 3600, "via": "talk", "status": "delivered",
                         "text": "Correggi la relazione in /home/u/ws/alfa/relazione.docx e mandami il PDF.",
                         "files": [{"name": "relazione.docx", "path": "/home/u/ws/alfa/relazione.docx"}],
                         "outcome": {"line": "relazione corretta, PDF in out/", "type": "done", "at": NOW - 3000}}, json.dumps(by["a00001"]))
T.check("HF5 a send: via send, ~ path kept as written; the receiver's stop is matched by session id, not by another session in its folder → null",
        by["a00002"]["via"] == "send" and by["a00002"]["outcome"] is None
        and by["a00002"]["files"] == [{"name": "relazione.pdf", "path": "~/ws/alfa/out/relazione.pdf"}], json.dumps(by["a00002"]))
T.check("HF5 a pending message: status pending, outcome null",
        by["a00007"]["status"] == "pending" and by["a00007"]["outcome"] is None, json.dumps(by["a00007"]))
for i in range(40):
    rec(f"b{i:05d}", "alfa", "master", f"m{i}", NOW - 100 + i)
T.check("HF5 at most 30 items", len(HO.items("alfa", now=NOW, ledger=LEDGER)) == 30, "")
for i in range(40):
    (state / "inbox" / "alfa" / f"b{i:05d}.json").unlink()
T.check("HF6 counts: handoffs per session in the window, automatic ones left out",
        HO.counts(now=NOW) == {"alfa": 4, "master": 3, "supervisor": 1}, str(HO.counts(now=NOW)))
for f in ("a00007", "a00008"):
    (state / "inbox" / "alfa" / f"{f}.json").unlink()
op = HO.op("alfa", now=NOW, ledger=LEDGER)
fx = json.loads((T.ROOT / "tests" / "fixtures" / "relay" / "handoffs-sample.json").read_text())
T.check("HF7 the fixture handoffs-sample.json is what op gives on this box, at aside (master → alfa with a file and its outcome, alfa → master without)",
        list(op) == ["at", "session", "items"] and {k: v for k, v in op.items() if k != "at"} == {k: v for k, v in fx.items() if k != "at"}, json.dumps(op))

S = load("cm-relay-state")
_row = {"session_id": "s-alfa", "tmux": "alfa", "name": "alfa", "account": "personale", "status": "idle", "cwd": str(proj)}
T.check("HF8 /state: sessions[].handoffs_n from the count; absent with zero or no count",
        S.build_session(_row, {"handoffs_n": {"alfa": 4}}).get("handoffs_n") == 4
        and "handoffs_n" not in S.build_session(_row, {"handoffs_n": {"alfa": 0}}) and "handoffs_n" not in S.build_session(_row, {}), "")

T.rm(str(tmp))
T.finish()
