#!/usr/bin/env python3
"""Verifica `supervisor root`: un comando di root chiesto da una sessione e approvato dal telefono (contratto 1.173).

La firma non la fa supervisor. Il servizio approva-root (di root, fuori da questo repository, protocollo v1) tiene la
copia del comando e la chiave pubblica del telefono; supervisor apre la richiesta sul socket del servizio, la pubblica
nello stato del relay (state.root), inoltra la firma dell'app senza toccarla e riporta l'esito alla sessione. Qui il
servizio e' finto: un socket unix che risponde una riga JSON per connessione, come quello vero.

RT1  parse_args: il comando (anche in piu' parole), --motivo obbligatorio e senza caratteri di controllo o di formato, --wait in secondi, --cancel, --esito ID;
     un'opzione sconosciuta, un --wait che non e' un numero, un motivo vuoto, un'opzione senza valore → errore
RT2  split_command: la stringa divisa come la shell (shlex), mai eseguita; vuoto, virgolette aperte, NUL o a capo,
     oltre 2000 byte o 64 parole, una variabile d'ambiente in testa → rifiutato prima del servizio
RT3  open_request: sul socket {"v":1,"op":"richiedi",comando,motivo,sessione} e nient'altro; state/root/<id>.json con i
     campi della risposta (mai ricostruiti), stato in_attesa, push-req toccato; il rifiuto del servizio (occupata) con le
     sue parole; il servizio spento; una risposta malformata → nessun file
RT4  approve (op root_approva): una firma che non e' un oggetto o supera 4 KiB → rifiutata senza chiamare il servizio;
     un id che non aspetta → rifiutato; altrimenti {"v":1,"op":"firma",id,firma} con la firma identica byte per byte,
     stato in_esecuzione e il seguito avviato; una seconda firma → non aspetta piu'; firma_non_valida dal servizio → la
     richiesta chiusa con quello stato e la sessione avvisata
RT4b gia_usata dal servizio: esito con attendi_s 0 e lo stato vero (in esecuzione → seguita, finita → chiusa con
     l'uscita, annullata/rifiutata/firma_non_valida → chiusa con quello stato)
RT5  follow: esito con attendi_s 55 finche' non finisce; exit, durata, stdout e stderr nel file; la sessione riceve
     l'esito con la coda dell'uscita, ma non se il suo `supervisor root` lo sta ancora aspettando; una richiesta in
     esecuzione senza seguito vivo (relay ripartito) ne riceve uno
RT6  refuse (op root_rifiuta): annulla con perche «rifiutata», la richiesta rifiutata e la sessione avvisata; col
     servizio spento la richiesta e' rifiutata lo stesso (scadra' da sola di la')
RT7  pending/for_state: in attesa, in esecuzione e chiuse da meno di un'ora; una in attesa oltre la scadenza diventa
     scaduta e la sessione lo sa; chiuse da piu' di un giorno → file cancellato; nella scheda firmata, iniziata, e a
     comando finito exit, durata_s, coda (2000 battute) e troncato; mai session_id, uscita intera, da_firmare
RT8  le op di registrazione (root_reg_info, root_registra, root_reg_stato) passano i campi di §8 intatti, nient'altro
RT9  build_state: state.root come la fixture root-sample.json, con il nome della sessione dello stato; assente senza
     richieste; fit_state non le tocca mai
RT10 events_between: una scheda nuova → root_request (mai quiet), una richiesta chiusa → root_esito; niente se uguale
RT11 main: stampa la scheda, aspetta l'esito, stampa l'uscita ed esce col codice del comando; senza esito in --wait →
     75 e l'esito arrivera' alla sessione; --cancel ritira la richiesta; --esito ID ristampa l'uscita; fuori da tmux → 3
RT12 il CLI: `supervisor root` senza argomenti stampa ancora la cartella del plugin; con argomenti va a cm-root.py
RT14 (supervisor-root-dispositivo-28-12) root_device: il dispositivo dell'ultima firma accettata o dell'ultima registrazione
     confermata; mai da un rifiuto, da «gia' approvata» o da gia_usata; null se tolto, sconosciuto, senza chiave, senza servizio
RT13 il relay: le cinque op in ROOT_OPS, fuori da OPS, accettate sempre e offerte in /state.ops solo se il socket
     del servizio c'e'; le due letture della registrazione sono passive
"""
import contextlib
import importlib.util
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
state = tmp / "state"
rd = tmp / "relay"
rd.mkdir(parents=True)
sockdir = Path(tempfile.mkdtemp(prefix="rt-"))   # un socket unix vuole un percorso corto (108 byte)
SOCK = sockdir / "socket"
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(state), "workspace": {"root": str(tmp / "ws")},
                           "accounts": {"personale": {"config_dir": str(tmp / ".claude")}}, "terminal": {"backend": "none"},
                           "relay": {"enabled": True, "dir": str(rd)}, "root": {"socket": str(SOCK)}}))
os.environ["CC_SUPERVISOR_CONFIG"] = str(cfg)
os.environ["CM_HOME"] = str(tmp)


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


RT = _load("cm_root", T.SCRIPTS / "cm-root.py")
S = _load("cm_relay_state", T.SCRIPTS / "cm-relay-state.py")
NOW = int(time.time())
RID = "9f2c4e6a8b0d1f3a5c7e9b1d3f5a7c9e"
RID2 = "0a1b2c3d4e5f60718293a4b5c6d7e8f9"


class FakeService:
    """approva-root finto: una connessione, una riga JSON, una riga di risposta (§2). `replies` per op, in coda."""

    def __init__(self, path):
        self.path, self.got, self.replies = path, [], {}
        self.srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.srv.bind(str(path))
        self.srv.listen(8)
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        while True:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            with c:
                buf = b""
                while not buf.endswith(b"\n"):
                    b = c.recv(65536)
                    if not b:
                        break
                    buf += b
                try:
                    msg = json.loads(buf.decode())
                except ValueError:
                    msg = {"raw": buf.decode(errors="replace")}
                self.got.append(msg)
                q = self.replies.get(msg.get("op")) or [{"v": 1, "ok": False, "errore": "richiesta_non_valida", "messaggio": "op?"}]
                r = q.pop(0) if len(q) > 1 else q[0]
                c.sendall((r if isinstance(r, str) else json.dumps(r)).encode() + b"\n")

    def last(self):
        return self.got[-1] if self.got else None


SVC = FakeService(SOCK)
REPLY = {"v": 1, "ok": True, "id": RID, "sfida": "ysvR7-BPMLu3eGIDjz4Ah8NrAMAkNWZIktcLQD2BVnY",
         "comando": ["/usr/bin/apt", "install", "-y", "plasma-workspace-x"], "comando_testo": "/usr/bin/apt install -y plasma-workspace-x",
         "comando_sha256": "c2hhMjU2", "da_firmare": "ZGE", "creata": NOW, "scade": NOW + 600,
         "consueto": True, "fuori_elenco": None, "avviso": "sorgenti apt non Ubuntu attive: tailscale"}
ROW = {"tmux": "tema-plasma", "name": "tema-plasma", "session_id": "sid-tp"}
SENT = []   # i messaggi alla sessione: (nome, testo)
SPAWNED = []
RT.send_to_session = lambda name, text: SENT.append((name, text))
RT.spawn_follow = lambda rid: SPAWNED.append(rid)
RDIR = state / "root"


def rec(rid):
    f = RDIR / f"{rid}.json"
    return json.loads(f.read_text()) if f.exists() else None


# RT1
p = RT.parse_args(["apt", "install", "-y", "plasma-workspace-x", "--motivo", "applet delle notifiche", "--wait", "30"])
T.check("RT1 parse_args: the command from its words, --motivo, --wait in seconds",
        p == {"command": "apt install -y plasma-workspace-x", "reason": "applet delle notifiche", "wait_s": 30, "cancel": False, "esito": None, "follow": None, "error": None}, str(p))
p1 = RT.parse_args(["systemctl restart cups", "--reason", "stampante"])
T.check("RT1 parse_args: one quoted command, --reason as --motivo, the default wait",
        p1["command"] == "systemctl restart cups" and p1["reason"] == "stampante" and p1["wait_s"] == RT.WAIT_S and p1["error"] is None, str(p1))
errs = [RT.parse_args(a)["error"] for a in (["apt install x"], ["apt install x", "--motivo", "  "], ["x", "--motivo", "y", "--force"],
                                            ["x", "--motivo", "y", "--wait", "presto"], ["x", "--motivo"])]
T.check("RT1 parse_args refuses: no --motivo, an empty reason, an unknown option, a --wait that is not a number, an option with no value",
        errs == ["root.no_reason", "root.no_reason", "root.unknown_option", "root.bad_wait", "root.option_needs_value"], str(errs))
p1c = RT.parse_args(["apt install x", "--motivo", "riga uno\nriga\tdue \x1b[31mrosso\x1b[0m \u202eal contrario\u202c\u200b fine\x7f"])
T.check("RT1 parse_args: the reason's control and format characters (Cc, Cf: newline, tab, ESC, bidi, zero width) become spaces, the service refuses them",
        p1c["reason"] == "riga uno riga due [31mrosso [0m al contrario fine" and p1c["error"] is None, repr(p1c["reason"]))
T.check("RT1 parse_args: --cancel alone, --esito ID", RT.parse_args(["--cancel"])["cancel"] is True and RT.parse_args(["--cancel"])["error"] is None
        and RT.parse_args(["--esito", RID])["esito"] == RID and RT.parse_args(["--esito", RID])["error"] is None, "")

# RT2
T.check("RT2 split_command: as the shell splits it, quotes kept together, never run",
        RT.split_command("apt install -y 'plasma workspace' \"x y\"") == (["apt", "install", "-y", "plasma workspace", "x y"], None), str(RT.split_command("apt install -y 'plasma workspace' \"x y\"")))
bad2 = [RT.split_command(c)[1] for c in ("", "   ", "apt install 'x", "ls\x00rm", "apt install 'a\nb'", "x" * 2001, " ".join(["a"] * 65), "DEBUG=1 apt install x")]
T.check("RT2 split_command refuses: empty, open quote, NUL, a newline, over 2000 bytes, over 64 words, an environment variable first",
        bad2 == ["root.empty", "root.empty", "root.bad_quoting", "root.bad_char", "root.bad_char", "root.too_long", "root.too_long", "root.env_var"], str(bad2))

# RT3
SVC.replies["richiedi"] = [REPLY]
ok3, key3, kw3 = RT.open_request(state, ["apt", "install", "-y", "plasma-workspace-x"], "applet", ROW, RT.service_call, NOW)
w3 = rec(RID) or {}
T.check("RT3 open_request: only {v, op richiedi, comando, motivo, sessione} on the socket",
        SVC.last() == {"v": 1, "op": "richiedi", "comando": ["apt", "install", "-y", "plasma-workspace-x"], "motivo": "applet", "sessione": "tema-plasma"}, str(SVC.last()))
T.check("RT3 the request file carries the service's fields as they came, the session, stato in_attesa; push-req touched",
        ok3 and key3 == "root.asked" and kw3.get("id") == RID
        and all(w3.get(k) == REPLY[k] for k in ("id", "sfida", "comando", "comando_testo", "creata", "scade", "consueto", "fuori_elenco", "avviso", "da_firmare"))
        and w3.get("sessione") == "tema-plasma" and w3.get("session_id") == "sid-tp" and w3.get("motivo") == "applet" and w3.get("stato") == "in_attesa"
        and (rd / "push-req" / "hook").exists(), str((ok3, key3, w3)))
SVC.replies["richiedi"] = [{"v": 1, "ok": False, "errore": "occupata", "messaggio": "tema-plasma ha gia' una richiesta in attesa"}]
r3b = RT.open_request(state, ["apt", "install", "x"], "y", ROW, RT.service_call, NOW)
T.check("RT3 the service refuses (occupata) → refused with its words and its code, no new file",
        r3b[0] is False and r3b[1] == "root.service_refused" and r3b[2].get("error") == "tema-plasma ha gia' una richiesta in attesa" and r3b[2].get("code") == "occupata"
        and len(list(RDIR.glob("*.json"))) == 1, str(r3b))
r3c = RT.open_request(state, ["apt", "install", "x"], "y", ROW, lambda m, **k: RT.service_call(m, path=str(sockdir / "nessuno")), NOW)
T.check("RT3 no socket (the service not installed yet) → «not installed», code non_installato, no file", r3c[0] is False and r3c[1] == "root.not_installed" and r3c[2].get("code") == "non_installato", str(r3c))
_lst = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
_lst.bind(str(sockdir / "muto"))
_lst.listen(1)   # accetta e non risponde mai
r3d = RT.open_request(state, ["apt", "install", "x"], "y", ROW, lambda m, **k: RT.service_call(m, path=str(sockdir / "muto"), timeout=1), NOW)
_lst.close()
T.check("RT3 a service that does not answer → «does not answer» with the reason, code non_risponde, no file",
        r3d[0] is False and r3d[1] == "root.service_down" and r3d[2].get("code") == "non_risponde" and r3d[2].get("error") and len(list(RDIR.glob("*.json"))) == 1, str(r3d))
bad3 = []
for r in (dict(REPLY, id="../x"), {k: v for k, v in REPLY.items() if k != "sfida"}, dict(REPLY, scade="domani"), dict(REPLY, comando="apt install"), "[1]", "non json"):
    SVC.replies["richiedi"] = [r]
    bad3.append(RT.open_request(state, ["apt", "install", "x"], "y", dict(ROW, tmux="altra", session_id="sid-x"), RT.service_call, NOW)[1])
T.check("RT3 a reply with a bad id, no sfida, a non-numeric scade, comando not a list, not an object, not JSON → refused, no file",
        bad3 == ["root.bad_reply"] * 6 and len(list(RDIR.glob("*.json"))) == 1, str(bad3))

# RT4
FIRMA = {"tipo": "keystore", "key_id": "a2V5", "firma": "MEUCIQ" + "A" * 60}
calls4 = len(SVC.got)
bad4 = [RT.relay_op("root_approva", {"firma": "testo"}, RID, state, NOW)[1], RT.relay_op("root_approva", {"firma": {"x": "a" * 5000}}, RID, state, NOW)[1],
        RT.relay_op("root_approva", {"firma": FIRMA}, RID2, state, NOW)[1], RT.relay_op("root_approva", {"firma": FIRMA}, "../etc", state, NOW)[1]]
T.check("RT4 root_approva refuses a signature that is not an object, one over 4 KiB, an id with no request, a bad id — the service never called",
        bad4 == ["root.bad_firma", "root.bad_firma", "root.not_waiting", "root.not_waiting"] and len(SVC.got) == calls4, str(bad4))
SVC.replies["firma"] = [{"v": 1, "ok": True, "id": RID, "stato": "in_esecuzione"}]
r4 = RT.relay_op("root_approva", {"firma": FIRMA}, RID, state, NOW + 10)
T.check("RT4 root_approva: {v, op firma, id, firma} with the signature identical, stato in_esecuzione, the follower started",
        r4[0] is True and r4[1] == "root.approved" and SVC.last() == {"v": 1, "op": "firma", "id": RID, "firma": FIRMA}
        and json.dumps(SVC.last()["firma"], sort_keys=True) == json.dumps(FIRMA, sort_keys=True)
        and rec(RID)["stato"] == "in_esecuzione" and rec(RID)["firmata"] == NOW + 10 and rec(RID)["iniziata"] >= NOW and SPAWNED == [RID], str((r4, SVC.last(), SPAWNED)))
# 27/12/2026 (supervisor-observe-27-12): era «not waiting any more»; una firma rimandata dopo una risposta persa e' gia' approvata
T.check("RT4 a second signature → already approved, the service not called", RT.relay_op("root_approva", {"firma": FIRMA}, RID, state, NOW + 11)[1] == "root.already_approved" and SVC.last()["op"] == "firma" and len([m for m in SVC.got if m.get("op") == "firma"]) == 1, "")
(RDIR / f"{RID2}.json").write_text(json.dumps(dict(w3, id=RID2, sessione="atlas", session_id="sid-a")))
SVC.replies["firma"] = [{"v": 1, "ok": False, "errore": "firma_non_valida", "messaggio": "la firma non torna con la chiave registrata"}]
r4c = RT.relay_op("root_approva", {"firma": FIRMA}, RID2, state, NOW + 20)
T.check("RT4 firma_non_valida from the service → refused with its words and its code (codice), the request closed with that state, its session told",
        r4c[0] is False and r4c[1] == "root.service_refused" and "la firma non torna" in r4c[2].get("error", "") and r4c[3] == {"codice": "firma_non_valida"} and rec(RID2)["stato"] == "firma_non_valida"
        and SENT and SENT[-1][0] == "atlas" and RID2[:8] in SENT[-1][1] and "firma_non_valida" in SENT[-1][1], str((r4c, rec(RID2), SENT)))

# RT4b: gia_usata non vuol dire annullata (approva-root, 07/12): il servizio lo da' anche a una richiesta gia' in
# esecuzione o finita (la prima firma e' passata, la risposta si e' persa). Si chiede esito con attendi_s 0
RID3, RID4, RID5 = "3" * 32, "4" * 32, "5" * 32
for _r in (RID3, RID4, RID5):
    (RDIR / f"{_r}.json").write_text(json.dumps(dict(w3, id=_r, sessione="atlas", session_id="sid-a", stato="in_attesa")))
SVC.replies["firma"] = [{"v": 1, "ok": False, "errore": "gia_usata", "messaggio": "gia' firmata"}]
SPAWNED.clear()
SENT.clear()
SVC.replies["esito"] = [{"v": 1, "ok": True, "id": RID3, "stato": "in_esecuzione"}]
r4d = RT.relay_op("root_approva", {"firma": FIRMA}, RID3, state, NOW + 40)
T.check("RT4b gia_usata on a request already running → esito {attendi_s 0}, the request in_esecuzione and followed, ok",
        r4d[0] is True and SVC.last() == {"v": 1, "op": "esito", "id": RID3, "attendi_s": 0} and rec(RID3)["stato"] == "in_esecuzione" and SPAWNED == [RID3] and SENT == [], str((r4d, SVC.last(), rec(RID3))))
SVC.replies["esito"] = [{"v": 1, "ok": True, "id": RID4, "stato": "finita", "exit": 0, "durata_s": 5, "stdout": "fatto\n", "stderr": "", "troncato": False}]
r4e = RT.relay_op("root_approva", {"firma": FIRMA}, RID4, state, NOW + 41)
T.check("RT4b gia_usata on a request already finished → closed finita with its output, the session told, ok",
        r4e[0] is True and rec(RID4)["stato"] == "finita" and rec(RID4)["exit"] == 0 and rec(RID4)["stdout"] == "fatto\n" and [s[0] for s in SENT] == ["atlas"], str((r4e, rec(RID4))))
SVC.replies["esito"] = [{"v": 1, "ok": True, "id": RID5, "stato": "annullata"}]
r4f = RT.relay_op("root_approva", {"firma": FIRMA}, RID5, state, NOW + 42)
T.check("RT4b gia_usata on a request the service cancelled → closed annullata, refused with codice gia_usata",
        r4f[0] is False and r4f[3] == {"codice": "gia_usata"} and rec(RID5)["stato"] == "annullata", str((r4f, rec(RID5))))
for _r in (RID3, RID4, RID5):
    (RDIR / f"{_r}.json").unlink()

# RT5
SENT.clear()
SVC.replies["esito"] = [{"v": 1, "ok": True, "id": RID, "stato": "in_esecuzione"},
                        {"v": 1, "ok": True, "id": RID, "stato": "finita", "exit": 0, "durata_s": 42, "stdout": "Lettura...\n" + "riga\n" * 400 + "Configurazione di plasma-workspace-x\n",
                         "stderr": "", "troncato": False}]
RT.follow(state, RID, sleep=lambda s: None)
w5 = rec(RID)
e5 = [m for m in SVC.got if m.get("op") == "esito"]
T.check("RT5 follow: esito {v, op, id, attendi_s 55} until it ends; exit, durata, stdout, stderr in the file",
        e5[-2:] == [{"v": 1, "op": "esito", "id": RID, "attendi_s": 55}] * 2 and w5["stato"] == "finita" and w5["exit"] == 0 and w5["durata_s"] == 42
        and w5["stdout"].endswith("plasma-workspace-x\n") and w5.get("chiusa"), str(w5)[:300])
T.check("RT5 the session gets the outcome: the id, exit 0, the tail of the output (not all of it), how to read the rest",
        len(SENT) == 1 and SENT[0][0] == "tema-plasma" and RID[:8] in SENT[0][1] and "exit 0" in SENT[0][1] and "Configurazione di plasma-workspace-x" in SENT[0][1]
        and len(SENT[0][1]) < 2600 and f"supervisor root --esito {RID}" in SENT[0][1], str(SENT)[:400])
w5b = dict(w5, stato="in_esecuzione")
w5b.pop("chiusa")
(RDIR / f"{RID}.json").write_text(json.dumps(w5b))
(RDIR / f"{RID}.attesa").write_text(str(os.getpid()))   # il `supervisor root` della sessione aspetta ancora
SENT.clear()
SVC.replies["esito"] = [{"v": 1, "ok": True, "id": RID, "stato": "finita", "exit": 2, "durata_s": 3, "stdout": "", "stderr": "E: pacchetto non trovato", "troncato": False}]
RT.follow(state, RID, sleep=lambda s: None)
T.check("RT5 while its `supervisor root` is still waiting, the session is not sent the outcome twice", rec(RID)["exit"] == 2 and SENT == [], str(SENT))
(RDIR / f"{RID}.attesa").unlink()
SPAWNED.clear()
_run5 = [dict(rec(RID), stato="in_esecuzione"), dict(rec(RID), id=RID2, stato="in_esecuzione"), dict(rec(RID), id="f" * 32, stato="in_attesa")]
(RDIR / f"{RID2}.segue").write_text(str(os.getpid()))   # il seguito di RID2 e' vivo
RT.ensure_followers(state, _run5)
(RDIR / f"{RID2}.segue").unlink()
T.check("RT5 ensure_followers: a running request with no live follower (relay or PC restarted) gets one; not one with a live follower, not a waiting one",
        SPAWNED == [RID], str(SPAWNED))

# RT6
(RDIR / f"{RID2}.json").write_text(json.dumps(dict(w3, id=RID2, sessione="atlas", session_id="sid-a", stato="in_attesa")))
SVC.replies["annulla"] = [{"v": 1, "ok": True, "id": RID2, "stato": "annullata"}]
SENT.clear()
r6 = RT.relay_op("root_rifiuta", {}, RID2, state, NOW + 30)
T.check("RT6 root_rifiuta: annulla {v, op, id, perche rifiutata}, the request rifiutata, its session told",
        r6[0] is True and r6[1] == "root.refused" and SVC.last() == {"v": 1, "op": "annulla", "id": RID2, "perche": "rifiutata"}
        and rec(RID2)["stato"] == "rifiutata" and SENT and SENT[0][0] == "atlas" and "rifiutata" in SENT[0][1], str((r6, SVC.last(), SENT)))
(RDIR / f"{RID2}.json").write_text(json.dumps(dict(w3, id=RID2, sessione="atlas", session_id="sid-a", stato="in_attesa")))
RT.CFG["root"]["socket"] = str(sockdir / "nessuno")
r6b = RT.relay_op("root_rifiuta", {}, RID2, state, NOW + 30)
RT.CFG["root"]["socket"] = str(SOCK)
T.check("RT6 the service down → rifiutata here all the same", r6b[0] is True and rec(RID2)["stato"] == "rifiutata", str(r6b))

# RT7
for f in RDIR.glob("*"):
    f.unlink()
base7 = {k: REPLY[k] for k in ("comando", "comando_testo", "sfida", "consueto", "fuori_elenco", "avviso")}
recs7 = {"a1": dict(base7, stato="in_attesa", creata=NOW - 100, scade=NOW + 500),
         "a2": dict(base7, stato="in_esecuzione", creata=NOW - 200, scade=NOW + 400),
         "a3": dict(base7, stato="finita", exit=0, durata_s=4, stdout="x", stderr="", creata=NOW - 300, scade=NOW + 300, chiusa=NOW - 60),
         "a4": dict(base7, stato="in_attesa", creata=NOW - 700, scade=NOW - 100),
         "a5": dict(base7, stato="rifiutata", creata=NOW - 5000, scade=NOW - 4400, chiusa=NOW - 4000),
         "a6": dict(base7, stato="finita", exit=1, creata=NOW - 90000, scade=NOW - 89400, chiusa=NOW - 89000)}
for i, (k, r) in enumerate(recs7.items()):
    rid = f"{i:032x}"
    (RDIR / f"{rid}.json").write_text(json.dumps(dict(r, id=rid, sessione=k, session_id="sid-" + k, motivo="m")))
SENT.clear()
p7 = RT.pending(state, NOW)
ids7 = {r["sessione"]: r["stato"] for r in p7}
T.check("RT7 pending: waiting, running and closed under an hour ago, oldest first; past scade a waiting one becomes scaduta and its session is told; one closed a day ago is deleted",
        [r["sessione"] for r in p7] == ["a4", "a3", "a2", "a1"] and ids7 == {"a1": "in_attesa", "a2": "in_esecuzione", "a3": "finita", "a4": "scaduta"}
        and [s[0] for s in SENT] == ["a4"] and "scaduta" in SENT[0][1] and not (RDIR / f"{5:032x}.json").exists() and (RDIR / f"{4:032x}.json").exists(), str((ids7, SENT)))
fs7 = RT.for_state(next(r for r in p7 if r["sessione"] == "a3"), "a3")
T.check("RT7 for_state: the protocol's fields of §9 plus stato (and exit, durata_s once finita); never session_id, stdout, stderr, da_firmare",
        set(fs7) == {"id", "sessione", "motivo", "comando", "comando_testo", "sfida", "creata", "scade", "consueto", "fuori_elenco", "avviso", "stato", "exit", "durata_s", "coda", "troncato"}
        and set(RT.for_state(next(r for r in p7 if r["sessione"] == "a1"), "a1")) == set(fs7) - {"exit", "durata_s", "coda", "troncato"}, str(fs7))
T.check("RT7 for_state: firmata and iniziata once signed; coda the last 2000 characters of stdout and stderr, troncato when cut here or by the service",
        RT.for_state(dict(recs7["a2"], id="x", firmata=NOW - 150, iniziata=NOW - 149), "a2").get("firmata") == NOW - 150
        and RT.coda_of({"stdout": "a\n", "stderr": "b\n"}) == ("a\n--- stderr ---\nb\n", False) and RT.coda_of({"stdout": "x" * 2500})[0] == "x" * 2000
        and RT.coda_of({"stdout": "x" * 2500})[1] is True and RT.coda_of({"stdout": "y", "troncato": True}) == ("y", True), "")

# RT8
SVC.replies["registrazione-info"] = [{"v": 1, "ok": True, "reg_id": "ab" * 16, "nonce": "bm9uY2U", "rp_id": "x", "scade": NOW + 600}]
r8a = RT.relay_op("root_reg_info", {"extra": 1}, None, state, NOW)
T.check("RT8 root_reg_info: {v, op registrazione-info} and the service's reply as data under risposta",
        r8a[0] is True and SVC.last() == {"v": 1, "op": "registrazione-info"} and r8a[3] == {"risposta": {"reg_id": "ab" * 16, "nonce": "bm9uY2U", "rp_id": "x", "scade": NOW + 600}}, str(r8a))
REG = {"tipo": "keystore", "spki": "TUZrd0V3", "credential_id": None, "firma": FIRMA, "attestazione": ["Y2VydDE", "Y2VydDI"]}
SVC.replies["registra"] = [{"v": 1, "ok": True, "stato": "da_confermare", "impronta": "ab12 cd34 ef56 7890"}]
r8b = RT.relay_op("root_registra", dict(REG, id="cmd-1", by="phone", device="phone", issued=1, op="root_registra"), "ab" * 16, state, NOW)
T.check("RT8 root_registra: {v, op registra, reg_id, tipo, spki, credential_id, firma, attestazione} intact, none of the command's own fields",
        r8b[0] is True and SVC.last() == dict(REG, v=1, op="registra", reg_id="ab" * 16) and r8b[3] == {"risposta": {"stato": "da_confermare", "impronta": "ab12 cd34 ef56 7890"}}, str((r8b, SVC.last())))
SVC.replies["registrazione-stato"] = [{"v": 1, "ok": False, "errore": "registrazione_chiusa", "messaggio": "nessuna finestra"}]
r8c = RT.relay_op("root_reg_stato", {}, "ab" * 16, state, NOW)
T.check("RT8 root_reg_stato: {v, op registrazione-stato, reg_id}; a refusal → its words, its code in the result's codice",
        r8c[0] is False and SVC.last() == {"v": 1, "op": "registrazione-stato", "reg_id": "ab" * 16} and r8c[2].get("code") == "registrazione_chiusa" and r8c[3] == {"codice": "registrazione_chiusa"}, str(r8c))

# RT9
FIX = json.loads((T.FIXTURES / "relay" / "root-sample.json").read_text()) if (T.FIXTURES / "relay" / "root-sample.json").exists() else {}
SRC = {"rows": [{"tmux": "tema-plasma", "name": "tema-plasma", "status": "idle", "cwd": str(tmp / "ws" / "tema-plasma"), "session_id": "sid-tp", "account": "personale"}],
       "root": str(tmp / "ws"), "prefixes": (), "root_requests": FIX.get("root") or [], "root_device": FIX.get("root_device")}
st9 = S.build_state(SRC, NOW)
T.check("RT9 build_state publishes state.root as the fixture", bool(FIX.get("root")) and st9.get("root") == FIX.get("root"), str(st9.get("root")))
T.check("RT9 no requests → no root field", "root" not in S.build_state(dict(SRC, root_requests=[]), NOW), "")
_fit9 = S.fit_state(S.build_state(SRC, NOW), 1).get("root") or []
T.check("RT9 fit_state never drops a request nor cuts its command: under a tight cap only the coda goes (first to 300 characters, then away, troncato true)",
        [(x["id"], x["comando"], x["comando_testo"]) for x in _fit9] == [(x["id"], x["comando"], x["comando_testo"]) for x in FIX["root"]]
        and all("coda" not in x and x["troncato"] is True for x in _fit9 if x["stato"] == "finita"), str(_fit9)[:300])
_big9 = json.loads(json.dumps(SRC))
_big9["root_requests"][0]["coda"] = "z" * 2000
_st9 = S.build_state(_big9, NOW)
_cap9 = (S.size_of(_st9) - 1700 + S.PUBLISHED_AT_BYTES) / 1024
_mid9 = S.fit_state(_st9, _cap9).get("root") or []
T.check("RT9 with a little room the coda stays, cut to its last 300 characters", _mid9 and _mid9[0].get("coda") == "z" * 300 and _mid9[0]["troncato"] is True, str(_mid9[:1])[:200])

# RT10
prev10 = {k: v for k, v in st9.items() if k != "root"}
for s in st9.get("sessions") or []:
    s["at_pc"] = True
ev10 = [e for e in S.events_between(prev10, st9, NOW)[0] if e["kind"].startswith("root_")]
fx10 = FIX.get("events") or []
strip = lambda e: {k: v for k, v in e.items() if k not in ("key", "ts")}  # noqa: E731
T.check("RT10 a new waiting card → root_request (title the session, body the whole command, ref the id), never quiet; none for one already closed; as the fixture",
        [strip(e) for e in ev10] == [strip(e) for e in fx10 if e["kind"] == "root_request"] and len(ev10) == 2 and all("quiet" not in e for e in ev10), str(ev10))
st10 = S.build_state(dict(SRC, root_requests=FIX["root_after"]), NOW + 60)
for s in st10.get("sessions") or []:
    s["at_pc"] = True
ev10b = [e for e in S.events_between(st9, st10, NOW + 60)[0] if e["kind"].startswith("root_")]
T.check("RT10 a request that closes → root_esito with its stato (rifiutata), none for the one that only started running, as the fixture; nothing when the state is the same",
        [strip(e) for e in ev10b] == [strip(e) for e in fx10 if e["kind"] == "root_esito"] and len(ev10b) == 1
        and [e for e in S.events_between(st10, st10, NOW)[0] if e["kind"].startswith("root_")] == [], str(ev10b))
st10c = json.loads(json.dumps(st10))
st10c["root"][1] = dict(st10c["root"][1], stato="finita", exit=0, durata_s=42, coda="ok")
_e10c = [e for e in S.events_between(st10, st10c, NOW + 90)[0] if e["kind"] == "root_esito"]
T.check("RT10 a command that finishes → root_esito «finita · exit 0»", [e["body"] for e in _e10c] == ["finita · exit 0"], str(_e10c))
T.check("RT10 the fixture's results: the op answers as the relay gives them (ok, text, risposta for the registration, codice for a refusal)",
        [r["ok"] for r in FIX.get("results") or []] == [True, True, True, True, True, False, False] and FIX["results"][5].get("codice") == "scaduta"
        and FIX["results"][6].get("codice") == "non_installato" and FIX["results"][3]["risposta"]["impronta"] == "ab12 cd34 ef56 7890", "")

# RT11
for f in RDIR.glob("*"):
    f.unlink()
RT.own_row = lambda: dict(ROW)
SENT.clear()
SVC.replies["richiedi"] = [dict(REPLY, creata=int(time.time()), scade=int(time.time()) + 600)]


def finish_later():
    time.sleep(1.0)
    w = rec(RID)
    w.update(stato="finita", exit=3, durata_s=1, stdout="Lettura elenco dei pacchetti...\nFatto\n", stderr="W: avviso\n", chiusa=int(time.time()))
    RT._write(RDIR / f"{RID}.json", w)


th = threading.Thread(target=finish_later)
th.start()
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc11 = RT.main(["apt install -y plasma-workspace-x", "--motivo", "applet", "--wait", "10"])
th.join()
o11 = buf.getvalue()
T.check("RT11 main prints the card (the resolved command, the notice), waits, prints stdout and stderr and exits with the command's code; no message to the session",
        rc11 == 3 and "/usr/bin/apt install -y plasma-workspace-x" in o11 and "tailscale" in o11 and "Fatto" in o11 and "W: avviso" in o11 and SENT == []
        and not (RDIR / f"{RID}.attesa").exists(), repr((rc11, o11)))
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc11e = RT.main(["--esito", RID])
T.check("RT11 --esito ID prints the stored output again", rc11e == 3 and "Fatto" in buf.getvalue(), repr((rc11e, buf.getvalue())))
for f in RDIR.glob("*"):
    f.unlink()
SVC.replies["richiedi"] = [dict(REPLY, id=RID2, creata=int(time.time()), scade=int(time.time()) + 600)]
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc11b = RT.main(["apt install x", "--motivo", "applet", "--wait", "1"])
T.check("RT11 no outcome within --wait → exit 75, says the outcome will reach this session, the request stays open",
        rc11b == 75 and RID2[:8] in buf.getvalue() and rec(RID2)["stato"] == "in_attesa" and not (RDIR / f"{RID2}.attesa").exists(), repr((rc11b, buf.getvalue())))
SVC.replies["annulla"] = [{"v": 1, "ok": True, "id": RID2, "stato": "annullata"}]
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc11c = RT.main(["--cancel"])
T.check("RT11 --cancel: annulla with perche ritirata, the request annullata", rc11c == 0 and SVC.last() == {"v": 1, "op": "annulla", "id": RID2, "perche": "ritirata"}
        and rec(RID2)["stato"] == "annullata", repr((rc11c, buf.getvalue(), SVC.last())))
RT.own_row = lambda: None
buf = io.StringIO()
with contextlib.redirect_stderr(buf):
    rc11d = RT.main(["apt install foo", "--motivo", "applet"])
T.check("RT11 outside a tmux session → exit 3 with the reason", rc11d == 3 and buf.getvalue().strip(), repr((rc11d, buf.getvalue())))

# RT12
cli = T.PLUGIN / "scripts" / "supervisor"
e12 = dict(os.environ, CC_SUPERVISOR_CONFIG=str(cfg), TMUX_PANE="")
o12 = subprocess.run(["bash", str(cli), "root"], capture_output=True, text=True, env=e12, timeout=30)
o12b = subprocess.run(["bash", str(cli), "root", "apt install foo"], capture_output=True, text=True, env=e12, timeout=30)
T.check("RT12 `supervisor root` alone still prints the plugin folder; with a command it goes to cm-root.py (no --motivo → usage, exit 2)",
        o12.returncode == 0 and o12.stdout.strip() == str(T.PLUGIN) and o12b.returncode == 2 and "--motivo" in o12b.stderr, repr((o12.stdout, o12b.returncode, o12b.stderr)))

# RT13
import ast  # noqa: E402
import re  # noqa: E402
src = (T.SCRIPTS / "cm-relay.py").read_text()
OPS = list(ast.literal_eval(re.search(r"^OPS = (\(.*?\))$", src, re.M).group(1)))
ROOT_OPS = list(ast.literal_eval(re.search(r"^ROOT_OPS = (\(.*?\))$", src, re.M).group(1)))
PASSIVE = ast.literal_eval(re.search(r"^PASSIVE_OPS = (\(.*?\))", src, re.M).group(1))
T.check("RT13 the five ops in their own list, outside OPS (so /state.ops does not change where the service is not there); the two registration reads are passive",
        ROOT_OPS == ["root_approva", "root_rifiuta", "root_reg_info", "root_registra", "root_reg_stato"] and not set(ROOT_OPS) & set(OPS)
        and {o for o in ROOT_OPS if o in PASSIVE} == {"root_reg_info", "root_reg_stato"}, str((ROOT_OPS, OPS[-3:])))
T.check("RT13 offered only when the service's socket is there", RT.offered(str(SOCK)) is True and RT.offered(str(sockdir / "nessuno")) is False, "")
_cmds = (T.SCRIPTS / "cm-relay-cmds.py").read_text()
T.check("RT13 the relay accepts them (allow-list) and runs them through cm-root",
        "op not in OPS and op not in ROOT_OPS" in _cmds and "if op in ROOT_OPS:" in _cmds and "+ (list(ROOT_OPS) if root_mod().offered() else [])" in src, "")

# RT14 — supervisor-root-dispositivo-28-12. Dispositivi inventati; l'uid arriva col comando, il nome dagli abbinati
sd14 = tmp / "state14"
A, B = "uid-telefono", "uid-finestra"
os.environ["HOME"] = str(tmp)
RL = _load("cm_relay", T.SCRIPTS / "cm-relay.py")
RL.CFG["state_dir"] = str(sd14)
RL.root_mod().spawn_follow = lambda rid: None


def paired(*uids):
    names = {A: ("Pixel di prova", "phone"), B: ("Chrome su Linux", "web")}
    RL.devices_path().write_text(json.dumps({u: {"name": names[u][0], "kind": names[u][1], "paired_at": i} for i, u in enumerate(uids)}))


def ask14(rid, at):
    SVC.replies["richiedi"] = [dict(REPLY, id=rid, creata=at, scade=at + 600)]
    RT.open_request(sd14, ["apt", "install", "x"], "y", ROW, RT.service_call, at)


def sign14(rid, uid, at, reply):
    SVC.replies["firma"] = [reply]
    return RT.relay_op("root_approva", dict({"firma": FIRMA}, **({"uid": uid} if uid else {})), rid, sd14, at)


rid14 = lambda n: f"{n:032x}"  # noqa: E731
OK14 = {"v": 1, "ok": True, "stato": "in_esecuzione"}
NO14 = lambda c: {"v": 1, "ok": False, "errore": c, "messaggio": c}  # noqa: E731
paired(A, B)
T.check("RT14 nothing known yet → null", RL.root_device(NOW) is None, str(RL.root_device(NOW)))
ask14(rid14(1), NOW)
bad14 = sign14(rid14(1), B, NOW + 1, NO14("firma_non_valida"))
T.check("RT14 a refused signature proves nothing → still null", bad14[0] is False and RL.root_device(NOW + 1) is None, str(bad14))
ask14(rid14(2), NOW)
ok14 = sign14(rid14(2), A, NOW + 2, OK14)
D14 = {"id": A, "name": "Pixel di prova", "kind": "phone", "since": NOW + 2}
T.check("RT14 supervisor-root-dispositivo-28-12: an accepted signature → the device that sent it, with its name and kind", ok14[0] is True and RL.root_device(NOW + 3) == D14, str(RL.root_device(NOW + 3)))
again14 = sign14(rid14(2), B, NOW + 4, OK14)
T.check("RT14 «already approved» answers ok to another device but does not make it the holder", again14[:2] == (True, "root.already_approved") and RL.root_device(NOW + 4) == D14, str(again14))
ask14(rid14(3), NOW)
SVC.replies["esito"] = [OK14]
used14 = sign14(rid14(3), B, NOW + 5, NO14("gia_usata"))
T.check("RT14 gia_usata answers ok to another device but does not make it the holder", used14[0] is True and RL.root_device(NOW + 5) == D14, str(used14))
ask14(rid14(4), NOW)
sign14(rid14(4), A, NOW + 6, OK14)
T.check("RT14 the same device signs again → since does not move", RL.root_device(NOW + 6) == D14, str(RL.root_device(NOW + 6)))

SVC.replies.update({"registra": [{"v": 1, "ok": True, "stato": "da_confermare", "impronta": "ab12"}], "registrazione-stato": [{"v": 1, "ok": True, "stato": "da_confermare"}]})
REG14 = {"tipo": "webauthn", "spki": "x", "credential_id": "c", "firma": {}, "attestazione": None, "uid": B}
RT.relay_op("root_registra", REG14, "cd" * 16, sd14, NOW + 10)
T.check("RT14 the uid of the command never reaches the service", "uid" not in SVC.last(), str(SVC.last()))
RT.relay_op("root_reg_stato", {"uid": B}, "cd" * 16, sd14, NOW + 11)
wait14 = RL.root_device(NOW + 11)
ask14(rid14(5), NOW)
sign14(rid14(5), A, NOW + 12, OK14)
SVC.replies["registrazione-stato"] = [{"v": 1, "ok": True, "stato": "confermata"}]
RT.relay_op("root_reg_stato", {"uid": A}, "cd" * 16, sd14, NOW + 13)
T.check("RT14 a new registration: the old device until it is confirmed, then the one that registered, whoever asks", wait14 == D14
        and RL.root_device(NOW + 13) == {"id": B, "name": "Chrome su Linux", "kind": "web", "since": NOW + 13}, f"{wait14} {RL.root_device(NOW + 13)}")
RT.relay_op("root_registra", dict(REG14, uid=A), "ef" * 16, sd14, NOW + 20)
T.check("RT14 the app closed before the confirmation → the relay asks the service by itself", (RL.root_device(NOW + 21) or {}).get("id") == A, str(RL.root_device(NOW + 21)))
RT.relay_op("root_registra", REG14, "ab" * 16, sd14, NOW + 30)
SVC.replies["registrazione-stato"] = [{"v": 1, "ok": True, "stato": "rifiutata"}]
n14 = RL.root_device(NOW + 31)
calls14 = len(SVC.got)
T.check("RT14 a registration refused in the terminal → the holder of before, and the service is not asked again", (n14 or {}).get("id") == A
        and (RL.root_device(NOW + 32) or {}).get("id") == A and len(SVC.got) == calls14, str(n14))

paired(B)
T.check("RT14 the device is no longer paired → null", RL.root_device(NOW + 40) is None, str(RL.root_device(NOW + 40)))
paired(A, B)
back14 = RL.root_device(NOW + 41)
SVC.replies["richiedi"] = [NO14("non_registrato")]
RT.open_request(sd14, ["apt", "install", "x"], "y", ROW, RT.service_call, NOW + 42)
T.check("RT14 the key removed at the PC (non_registrato) → null", back14 and RL.root_device(NOW + 43) is None, str(back14))
ask14(rid14(6), NOW)
sign14(rid14(6), A, NOW + 44, OK14)
known14 = RL.root_device(NOW + 45)
ask14(rid14(7), NOW)
sign14(rid14(7), None, NOW + 46, OK14)
T.check("RT14 a signature accepted without a uid → null, not the device of before", known14 and RL.root_device(NOW + 47) is None, str(RL.root_device(NOW + 47)))
ask14(rid14(8), NOW)
sign14(rid14(8), A, NOW + 48, OK14)
on14 = RL.root_device(NOW + 49)
RL.root_mod().CFG["root"]["socket"] = str(sockdir / "nessuno")
T.check("RT14 the service is not there → null", on14 and RL.root_device(NOW + 50) is None, str(RL.root_device(NOW + 50)))

st14 = S.build_state(dict(SRC, root_device=None), NOW)
ev14 = [e for e in S.events_between(prev10, st14, NOW)[0] if e["kind"] == "root_request"]
T.check("RT14 the state has root_device also when null, and keeps it under any cap; the event has it only when known",
        "root_device" in st14 and st14["root_device"] is None and S.fit_state(S.build_state(SRC, NOW), 1)["root_device"] == FIX["root_device"]
        and len(ev14) == 2 and all("root_device" not in e for e in ev14) and all(e["root_device"] == {"id": A, "name": "Pixel di prova"} for e in ev10), str(ev14)[:200])

SVC.srv.close()
T.finish()
