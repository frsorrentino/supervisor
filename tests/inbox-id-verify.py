#!/usr/bin/env python3
"""Gli id della casella unici in tutte le caselle (sup-observe-smistamento-03-12, nota de1d72c4 del 19/11, 04/12/2026).

Una sessione ha scritto a mano: un messaggio resta pending, `supervisor inbox cancel ID` risponde annullato e `inbox
status` da' cancelled, ma l'elenco lo mostra ancora pending e lo Stop lo riconsegna a ogni turno. Un id e' di 6 cifre
esadecimali ed era unico solo nella casella del destinatario, mentre load, mark e cancel prendevano il primo file con
quell'id fra tutte le caselle: con due copie si segnava il messaggio di un'altra sessione.

IU1 put da' un id libero in tutte le caselle, non solo in quella del destinatario
IU2 new_id (l'id riservato dal relay per le righe delle schede) e' libero in tutte le caselle
IU3 con due copie dello stesso id gia' su disco, la consegna segna la copia della casella che consegna: niente riconsegna
IU4 cancel con due copie annulla quella ancora in attesa, ed esce dall'elenco del suo destinatario
"""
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
state = tmp / "state"
state.mkdir()
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(state), "default_account": "personale",
                           "accounts": {"personale": {"config_dir": str(home / ".claude")}},
                           "hooks": {"local_time": {"enabled": False}, "session_kernel": {"enabled": False}}}))
ENV = {"PATH": os.environ["PATH"], "HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg),
       "CLAUDE_CONFIG_DIR": str(home / ".claude"), "CM_PROC_SCAN_PIDS": ""}
NOW = 1789300000


def py(code):
    pre = ("import importlib.util,sys,json;s=importlib.util.spec_from_file_location('i',sys.argv[1]);I=importlib.util.module_from_spec(s);"
           "s.loader.exec_module(I);")
    return subprocess.run([sys.executable, "-c", pre + code, str(T.SCRIPTS / "cm-inbox.py")], capture_output=True, text=True, env=ENV, timeout=30)


def put_raw(to, rid, status, text):
    d = state / "inbox" / to
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{rid}.json").write_text(json.dumps({"id": rid, "to": to, "to_cwd": "", "from": "master", "text": text, "created": NOW,
                                               "expires": NOW + 10 ** 9, "status": status, "delivered_at": None, "via": None,
                                               "origin": "session"}))


def status(to, rid):
    return json.loads((state / "inbox" / to / f"{rid}.json").read_text()).get("status")


put_raw("alfa", "abc123", "delivered", "per alfa")
fake = "I.secrets.token_hex=lambda n,it=iter(['abc123','abc123','def456','abc123','fed321']):next(it);"
r = py(fake + "print(I.put('gamma','ciao gamma','master')['id'])")
T.check("IU1 put gives an id free in every box: abc123 is taken in alfa's box, so gamma's message gets another one",
        r.stdout.strip() == "def456", r.stdout + r.stderr[-300:])
r = py("I.secrets.token_hex=lambda n,it=iter(['abc123','def456','fed321']):next(it);print(I.new_id('delta'))")
T.check("IU2 new_id (the id the relay reserves for the cards' lines) is free in every box too",
        r.stdout.strip().splitlines()[-1:] == ["fed321"], r.stdout + r.stderr[-300:])

for box in ("a1", "a2", "a3"):
    put_raw(box, "bbb222", "pending", f"per {box}")
put_raw("zeta", "bbb222", "pending", "per zeta")
b1 = py("print(I.deliver_block('zeta','','stop'))").stdout
b2 = py("print(I.deliver_block('zeta','','stop'))").stdout.strip()
T.check("IU3 with the same id already in other boxes, delivering zeta's message marks zeta's copy: delivered once, not again at the next turn",
        "per zeta" in b1 and not b2 and status("zeta", "bbb222") == "delivered" and all(status(b, "bbb222") == "pending" for b in ("a1", "a2", "a3")),
        f"b1={b1[-120:]!r} b2={b2[-120:]!r} " + str({b: status(b, 'bbb222') for b in ('a1', 'a2', 'a3', 'zeta')}))

for box in ("c1", "c2", "c3"):
    put_raw(box, "ccc333", "delivered", f"per {box}")
put_raw("eta", "ccc333", "pending", "per eta")
c = subprocess.run([sys.executable, str(T.SCRIPTS / "cm-inbox.py"), "cancel", "ccc333"], capture_output=True, text=True, env=ENV, timeout=30)
left = py("print(json.dumps([m['id'] for m in I.messages('eta')]))").stdout.strip()
T.check("IU4 cancel with copies of the id in other boxes cancels the one still pending, and it leaves eta's list",
        c.returncode == 0 and status("eta", "ccc333") == "cancelled" and left == "[]", f"rc={c.returncode} {c.stdout}{c.stderr[-200:]} left={left}")
T.finish()
