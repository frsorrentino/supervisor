#!/usr/bin/env python3
"""Un Prossimo col nome di un compito che ha gia' la sua scheda (01/01/2027, supervisor-prossimi-id-compito-01-01): «! Approva #compito»
apriva in «Per te» una seconda voce accanto alla scheda. Registro, relay e casa provvisori; compiti inventati; dal giro intero,
build_state e poi attese_view.

PC1 il nome di un compito con la scheda aperta (ok, scelta, prova, pausa) vale come «#w…»: una voce sola, `wid`, il testo senza nome
PC2 la scheda chiusa dopo la fine del turno (ok, scelta, chiusa senza ok, prova, pausa, «Non ora», stand by, compito annullato): via il
    tasto, e la richiesta non ricompare
PC3 la scheda chiusa prima del turno: la richiesta e' nuova e resta; con una scheda nuova si lega a quella
PC4 restano com'erano: un compito senza scheda, un nome che non e' un compito, un numero, due nomi nello stesso Prossimo
PC5 le altre richieste dello stesso turno restano: un secondo «!», l'elenco «Da te»; gia' chiuse con «Fatto» non tornano
PC6 registro delle schede chiuse che non si legge: la richiesta resta; niente chiavi interne nello stato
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
for d in (home / ".claude", tmp / "relay", tmp / "run"):
    d.mkdir(parents=True)
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(tmp / "state"), "accounts": {"p": {"config_dir": str(home / ".claude")}}, "default_account": "p",
                           "workspace": {"root": str(tmp), "root_session_name": "tst-capo"}, "relay": {"dir": str(tmp / "relay"), "web_app_url": "https://app.example.test/"}}))
fake = tmp / "fake-cm"
fake.write_text("#!/bin/sh\nexit 0\n")
fake.chmod(0o755)
ENV = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "TMUX", "TMUX_PANE", "CM_APPROVE_VIA")}
ENV.update({"CM_TASKS_DB": str(tmp / "t.db"), "CC_SUPERVISOR_CONFIG": str(cfg), "HOME": str(home), "CM_HOME": str(home), "CM_TASK_TALK_BIN": str(fake), "CM_RELAY_NO_PUSH": "1",
            "CM_RELAY_CM": str(T.SCRIPTS / "supervisor"), "CM_TALK_CM": str(fake), "TMUX_TMPDIR": str(tmp / "run"), "CM_TMUX_ARGS": "-L prossimi-compito-verify", "XDG_RUNTIME_DIR": str(tmp / "run")})
os.environ.clear()
os.environ.update(ENV)
CLI = str(T.SCRIPTS / "supervisor")


def cli(*a, **k):
    r = subprocess.run([CLI, *a], capture_output=True, text=True, env=ENV, **k)
    assert r.returncode == 0, (a, r.stdout, r.stderr)
    return r.stdout


def compito(nome, scheda=None):
    cli("task", "add", "-", input=json.dumps({"schema_version": 1, "task": {
        "id": nome, "title": "t " + nome, "plan": "p", "where": {"project": str(tmp), "session": "alfa", "host": "local", "account": None},
        "check": {"cmd": "true", "cwd": str(tmp), "timeout_s": 30}, "perimeter": ["x"], "lane": "open", "depends_on": [], "route": "session", "hold": False,
        "attempts_max": 3, "data_class": "internal", "requested_by": "prova", "outcome": {"expected": "x", "kind": "custom", "proof": "x"}}}))
    cli("task", "start", nome)
    if scheda:
        apri(nome, scheda)
    return nome


def apri(nome, scheda):
    if scheda == "ok":
        cli("task", "wait-ok", nome, "--consiglio", "va bene: prova", "--what", "pubblico la 1.0?", "--where", "web")
    elif scheda == "scelta":
        cli("task", "wait-ok", nome, "--options", "blu|rosso", "--consiglio", "il blu: prova", "--consigliata", "blu", "--what", "quale colore?", "--where", "web")
    elif scheda == "prova":
        cli("task", "prova", nome, "--build", "v1", "--dove", "home", "--fai", "tocca", "--atteso", "si apre")
    elif scheda == "pausa":
        cli("task", "pause", nome, "--reason", "serve la targhetta del contatore", "--waits", "person", "--undo", "si")


sp = importlib.util.spec_from_file_location("cm_relay_pc", T.SCRIPTS / "cm-relay.py")
RL = importlib.util.module_from_spec(sp)
sp.loader.exec_module(RL)
TK = RL._load("cm-tasks")


def reg(fn, *a, **k):
    con = TK.connect()
    try:
        return fn(con, *a, **k)
    finally:
        con.commit()
        con.close()


def giro(prossimi, fra=-10, testa="Ho finito.", fatto=0):
    """(voci che chiamano la persona, sessione, attention) col turno finito `fra` secondi da adesso."""
    RL._MEMO.clear()
    now = int(time.time())
    ts = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now + fra))
    testo = testa + "\nEsito: la scheda è aperta\nTipo: aspetta\nProssimi: " + prossimi
    riga = {"tmux": "alfa", "name": "alfa", "session_id": "sid-alfa", "status": "idle", "cwd": str(tmp)}
    full = RL.S.build_state({"host": "prova", "rows": [riga], "ledger": [{"event": e, "session_id": "sid-alfa", "ts": ts, "tail": testo} for e in ("prompt", "stop")],
                             "attention": [], "attention_dismissed": {"alfa": now + fatto} if fatto else {}, "approvals": RL.approvals_list()}, now, fit=False)
    att = [a for a in RL.attese_view(full, now, [riga], write=False) or [] if a["kind"] != "raccolta"]
    s = full["sessions"][0]
    assert not [k for k in s if k.startswith("_")], list(s)
    return att, s, full.get("attention") or []


def passi(s):
    return [(x["text"], x.get("wid")) for x in s.get("next_steps") or []]


def sola(att, nome):
    """Le voci di chat (la richiesta doppia) e quelle del compito."""
    return [a["title"] for a in att if a["kind"] == "prossimi"], [a["id"] for a in att if a.get("task") == nome]


def check(name, fn):
    try:
        ok, info = fn()
    except Exception:   # noqa: BLE001
        import traceback
        ok, info = False, " ".join(traceback.format_exc().strip().splitlines()[-4:])
    T.check(name, bool(ok), str(info)[:900])


def pc1():
    out = []
    for k in ("ok", "scelta", "prova", "pausa"):
        nome = compito(f"vetrina-{k}-01-01", k)
        for scritto in (f"! Approva #{nome} · rilancia i test", f"! Approva `#{nome}` · rilancia i test"):
            att, s, n = giro(scritto)
            chat, mie = sola(att, nome)
            out.append((k, not chat and len(mie) == 1 and passi(s) == [("Approva", mie[0]), ("rilancia i test", None)] and s["next_steps"][0]["blocking"] is True
                        and not s.get("turn_blocking") and "turn_blocking" not in [x["kind"] for x in n], chat, mie, passi(s)))
    return all(o[1] for o in out), [o for o in out if not o[1]]


check("PC1 the name of a task with an open card (ok, choice, test, pause) counts as «#w…»: one item, `wid`, the text without the name", pc1)


def pc2():
    out = []

    def dopo(nome, chiudi):
        t = f"! Approva #{nome} · rilancia i test"
        prima = passi(giro(t)[1])
        chiudi(nome)
        att, s, n = giro(t)
        chat, mie = sola(att, nome)
        out.append((nome, bool(prima[0][1]) and not chat and not mie and passi(s) == [("rilancia i test", None)] and not s.get("turn_blocking"), prima, chat, mie, passi(s)))

    dopo("vetrina-ok-01-01", lambda t: reg(TK.approve, t, "maintainer", "ok (prova)"))
    dopo("vetrina-scelta-01-01", lambda t: reg(TK.approve, t, "maintainer", "blu", choice="blu"))
    dopo("vetrina-prova-01-01", lambda t: reg(lambda c: c.execute("UPDATE prove SET result='ok', result_at=? WHERE task=?", (int(time.time()), t))))
    dopo("vetrina-pausa-01-01", lambda t: cli("task", "resume", t))
    dopo(compito("insegna-chiusa-01-01", "ok"), lambda t: reg(TK.withdraw, t, "maintainer", "no"))
    key = lambda t: next(g["key"] for g in reg(TK.decisions)["groups"] if t in g["refs"])  # noqa: E731
    dopo(compito("insegna-non-ora-01-01", "ok"), lambda t: reg(TK.decision_snooze, key(t), [t], "maintainer", 24))
    dopo(compito("insegna-standby-01-01", "pausa"), lambda t: reg(TK.standby_set, t, True, "maintainer"))
    dopo(compito("insegna-lasciata-01-01", "ok"), lambda t: reg(TK.decision_drop, t, "maintainer", "non serve"))
    return all(o[1] for o in out) and len(out) == 8, [o for o in out if not o[1]]


check("PC2 the card closed after the end of the turn, in any way: its button goes and the request does not come back", pc2)


def pc3():
    nome = compito("insegna-di-nuovo-01-01", "ok")
    reg(TK.approve, nome, "maintainer", "ok (prova)")
    t = f"! Approva #{nome}"
    att, s, n = giro(t, fra=5)
    vera = sola(att, nome)
    apri(nome, "ok")
    att2, s2, _ = giro(t, fra=5)
    chat, mie = sola(att2, nome)
    return vera == ([f"Approva #{nome}"], []) and "turn_blocking" in [x["kind"] for x in n] and not chat and len(mie) == 1 and passi(s2) == [("Approva", mie[0])], (vera, passi(s), chat, mie, passi(s2))


check("PC3 a card closed before the turn: the request is a new one and stays; with a new card it is bound to that", pc3)


def pc4():
    a, b = compito("bozza-senza-scheda-01-01"), compito("bozza-con-scheda-01-01", "ok")
    out = []
    for t in (f"Approva #{a}", "Scegli il colore #arancio", "Unisco la PR #42?", f"Approva #{a} e #{b}", f"Approva la nota#{b}"):
        att, s, n = giro("! " + t)
        out.append((t, sola(att, a)[0] == [t] and passi(s) == [(t, None)] and s["turn_blocking"]["text"] == t, sola(att, a), passi(s)))
    return all(o[1] for o in out), [o for o in out if not o[1]]


check("PC4 a task without a card, a name that is not a task, a number, two names in one step: the request stays as it was", pc4)


def pc5():
    nome = "bozza-con-scheda-01-01"
    att, s, n = giro(f"! Approva #{nome} · ! Scegli il colore")
    due = (sola(att, nome)[0], [x["title"] for x in n if x["kind"] == "turn_blocking"], s["turn_blocking"]["text"])
    att, s, n = giro(f"! Approva #{nome}", testa="Ho finito.\nDa te:\n1. Cambia la password del pannello\n2. Altro")
    da_te = (sola(att, nome)[0], [x["title"] for x in n if x["kind"] == "turn_blocking"], s["turn_blocking"]["text"])
    att, s, n = giro(f"! Approva #{nome} · ! Scegli il colore", fatto=1)
    fatto = (sola(att, nome)[0], s.get("turn_blocking"))
    att, s, n = giro(f"Approva #{nome} · altro")
    senza = passi(s)[0][1] is not None and not s.get("turn_blocking")
    return (due == (["Scegli il colore"], ["Scegli il colore"], "Scegli il colore") and da_te == (["Cambia la password del pannello"], ["Cambia la password del pannello"], "Cambia la password del pannello")
            and fatto == ([], None) and senza), (due, da_te, fatto, senza)


check("PC5 the other requests of the same turn stay: a second «!», the «Da te» list; the ones closed with «Done» do not come back", pc5)


def pc6():
    # un turno di dieci minuti fa: la scheda si e' chiusa in PC2, e su una macchina lenta erano gia' passati piu' di 10 secondi
    nome = "insegna-chiusa-01-01"
    AT = RL.attese_mod()
    real = AT.cards_closed

    def rotto(_names):
        raise OSError("disco")

    AT.cards_closed = rotto
    try:
        att, s, n = giro(f"! Approva #{nome}", fra=-600)
    finally:
        AT.cards_closed = real
    return sola(att, nome)[0] == [f"Approva #{nome}"] and not giro(f"! Approva #{nome}", fra=-600)[1].get("turn_blocking"), (sola(att, nome), passi(s))


check("PC6 closed cards that cannot be read: better twice than a question gone", pc6)
T.rm(tmp)
T.finish()
