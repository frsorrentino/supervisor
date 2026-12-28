#!/usr/bin/env python3
"""supervisor root — un comando di root chiesto da una sessione e approvato dal telefono (07/12/2026, contratto 1.173).

  supervisor root "<comando>" --motivo "<perche'>" [--wait S]
                          chiede il comando al servizio approva-root, apre la scheda «root» nell'app e aspetta
                          l'esito (al massimo S secondi, 540 senza --wait): stampa l'uscita ed esce col codice del
                          comando; senza esito in tempo esce 75 e l'esito arriva alla sessione con un messaggio
  supervisor root --cancel                ritira la richiesta aperta di questa sessione
  supervisor root --esito ID              ristampa l'uscita di una richiesta finita
  supervisor root                         (senza argomenti) la cartella del plugin, come prima

Chi fa cosa (protocollo v1 di approva-root, fuori da questo repository):
- il servizio approva-root gira come root su /run/approva-root/socket (`root.socket` nella config). Tiene la copia del
  comando, sceglie la sfida, verifica la firma con la chiave pubblica del telefono, esegue, scrive il suo registro.
  Decide anche se il comando e' «consueto» (altrimenti l'app chiede una seconda conferma) e il limite di una richiesta
  per sessione;
- supervisor divide la stringa come la shell (shlex, mai una shell), apre la richiesta, la tiene in
  <state_dir>/root/<id>.json con i campi della risposta cosi' come sono, la pubblica in /state.root, inoltra la
  firma dell'app senza toccarla (op del relay root_approva), segue l'esito e lo riporta alla sessione;
- l'app calcola da se' il valore da firmare dal comando che mostra e firma con una chiave che non lascia il telefono.
supervisor e il relay non conoscono chiavi e non decidono niente: possono solo inoltrare, ritardare o buttare.

Il protocollo del socket: una connessione, una riga JSON chiusa da \\n (al massimo 64 KiB), una riga di risposta
{"v":1,"ok":true,...} o {"v":1,"ok":false,"errore":<codice>,"messaggio":<testo>}.
"""
import importlib.util
import json
import os
import re
import shlex
import socket
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
WAIT_S = 540              # sotto i 10 minuti del tetto di un comando Bash di Claude Code
SOCKET = "/run/approva-root/socket"
CMD_MAX_BYTES = 2000      # protocollo §3
ARGV_MAX = 64
REASON_MAX = 300
FIRMA_MAX = 4096          # protocollo §3: la firma serializzata
LINE_MAX = 65536          # protocollo §2: una riga
ESITO_WAIT_S = 55         # protocollo §3: long poll di esito
FOLLOW_MAX_S = 2400       # il tetto del servizio e' 30 minuti; poi l'esito resta interrogabile un'ora
DONE_KEEP_S = 3600        # una richiesta chiusa resta nella scheda un'ora, per vederne l'esito (chiesto dall'app)
CODA_MAX = 2000           # la coda di stdout e stderr nella scheda di un comando finito
FILE_KEEP_S = 86400       # il file di una richiesta chiusa resta un giorno, per `--esito`
TAIL_MAX = 1500           # la coda dell'uscita nel messaggio alla sessione
ID_RE = re.compile(r"^[0-9a-f]{32}$")
REG_ID_RE = re.compile(r"^[0-9a-f]{32}$")
SESSION_BAD = re.compile(r"[^A-Za-z0-9._:-]")
CLOSED = ("finita", "scaduta", "annullata", "rifiutata", "firma_non_valida", "sconosciuta")
STATE_KEYS = ("id", "sessione", "motivo", "comando", "comando_testo", "sfida", "creata", "scade", "consueto", "fuori_elenco", "avviso", "stato")
REPLY_KEYS = ("id", "sfida", "comando", "comando_testo", "comando_sha256", "da_firmare", "creata", "scade", "consueto", "fuori_elenco", "avviso")
REG_FIELDS = ("tipo", "spki", "credential_id", "firma", "attestazione")   # protocollo §8, oltre a reg_id


def _load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cm = _load("cm-config")
CFG = cm.load(warn=False)
CFG.setdefault("root", {})
M = lambda k, **kw: cm.msg(CFG, k, **kw)  # noqa: E731


# ------------------------------------------------------------------ argomenti
def parse_args(argv):
    """{command, reason, wait_s, cancel, esito, follow, error}: error e' la chiave del messaggio, o None."""
    out = {"command": "", "reason": "", "wait_s": WAIT_S, "cancel": False, "esito": None, "follow": None, "error": None}
    words, reason, i = [], None, 0
    while i < len(argv):
        a = argv[i]
        if a in ("--motivo", "--reason", "--wait", "--esito", "--segui"):
            if i + 1 >= len(argv):
                out["error"] = "root.option_needs_value"
                return out
            v = argv[i + 1]
            if a in ("--motivo", "--reason"):
                reason = v
            elif a == "--wait":
                if not v.isdigit():
                    out["error"] = "root.bad_wait"
                    return out
                out["wait_s"] = int(v)
            elif a == "--esito":
                out["esito"] = v.strip()
            else:
                out["follow"] = v.strip()
            i += 2
            continue
        if a == "--cancel":
            out["cancel"] = True
            i += 1
            continue
        if a.startswith("--"):
            out["error"] = "root.unknown_option"
            return out
        words.append(a)
        i += 1
    out["command"] = " ".join(words)
    out["reason"] = clean_reason(reason)
    if not (out["cancel"] or out["esito"] or out["follow"]) and not out["reason"]:
        out["error"] = "root.no_reason"
    return out


def clean_reason(text):
    """Il motivo su una riga: i caratteri di controllo e di formato Unicode (Cc, Cf, Cs: a capo, tab, ESC, bidi, spazi
    a larghezza zero) diventano spazi, perche' il servizio li rifiuta (protocollo §3, 08/12). Il comando invece non si
    ripulisce mai: un comando con quei caratteri lo rifiuta il servizio, e la scheda mostra solo quello che gira."""
    t = "".join(" " if unicodedata.category(c) in ("Cc", "Cf", "Cs") else c for c in str(text or ""))
    return " ".join(t.split())[:REASON_MAX]


def split_command(text):
    """(argv, None) o (None, chiave del messaggio): la stringa divisa come la divide la shell, senza mai eseguirla."""
    if not str(text or "").strip():
        return None, "root.empty"
    if "\x00" in text or "\n" in text or "\r" in text:
        return None, "root.bad_char"
    try:
        argv = shlex.split(text)
    except ValueError:
        return None, "root.bad_quoting"
    if not argv:
        return None, "root.empty"
    if len(argv) > ARGV_MAX or len("\x00".join(argv).encode("utf-8")) > CMD_MAX_BYTES:
        return None, "root.too_long"
    if "=" in argv[0]:
        return None, "root.env_var"
    return argv, None


# ------------------------------------------------------------------ socket del servizio
class BadReply(ValueError):
    """La risposta del servizio non e' una riga JSON con un oggetto."""


class TooBig(ValueError):
    """La richiesta supera la riga di 64 KiB del protocollo."""


def socket_path():
    return str(CFG["root"].get("socket") or SOCKET)


def service_call(msg, path=None, timeout=10):
    """Una richiesta al servizio: una riga JSON, una riga di risposta (dict). OSError/ValueError se non si parla."""
    data = json.dumps(msg, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
    if len(data) > LINE_MAX:
        raise TooBig("richiesta oltre 64 KiB")
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(path or socket_path())
        s.sendall(data)
        buf = b""
        while not buf.endswith(b"\n"):
            b = s.recv(65536)
            if not b:
                break
            buf += b
            if len(buf) > LINE_MAX:
                raise BadReply("risposta oltre 64 KiB")
    finally:
        s.close()
    try:
        reply = json.loads(buf.decode("utf-8"))
    except ValueError as e:
        raise BadReply(str(e)) from None
    if not isinstance(reply, dict):
        raise BadReply("risposta non e' un oggetto")
    return reply


def offered(path=None):
    """Le op root_* si offrono solo dove il servizio c'e' (il socket esiste)."""
    try:
        return Path(path or socket_path()).is_socket()
    except OSError:
        return False


def _ask(call, msg, **kw):
    """(reply, None) o (None, (chiave, argomenti)): il servizio spento, un rifiuto con le sue parole, una risposta rotta."""
    try:
        r = call(msg, **kw)
    except BadReply:
        return None, ("root.bad_reply", {"code": "risposta_non_valida"})
    except TooBig:
        return None, ("root.too_big", {"code": "troppo_grande"})
    except (FileNotFoundError, ConnectionRefusedError):
        return None, ("root.not_installed", {"code": "non_installato"})
    except (OSError, ValueError) as e:
        return None, ("root.service_down", {"error": str(e)[:200], "code": "non_risponde"})
    if not isinstance(r, dict):
        return None, ("root.bad_reply", {"code": "risposta_non_valida"})
    if r.get("ok") is not True:
        code = str(r.get("errore") or "?")[:60]
        return None, ("root.service_refused", {"error": str(r.get("messaggio") or code)[:300], "code": code})
    return r, None


# ------------------------------------------------------------------ file delle richieste
def _dir(state_dir):
    return Path(state_dir) / "root"


def _write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False))
    os.replace(tmp, path)


def _read(path):
    try:
        r = json.loads(Path(path).read_text())
        return r if isinstance(r, dict) else None
    except (OSError, ValueError):
        return None


def read_request(state_dir, rid):
    rid = str(rid or "").strip()
    return _read(_dir(state_dir) / f"{rid}.json") if ID_RE.match(rid) else None


# 28/12/2026 (1.189, supervisor-root-dispositivo-28-12): il servizio tiene una chiave sola e non dice di chi e'. Chi la tiene
# si sa da due prove: una firma che il servizio ha accettato, o una registrazione confermata nel terminale di root. Qui
# resta l'uid del dispositivo che l'ha mandata, {uid, since, reg}: serve all'app per mostrare la scheda dove si puo'
# firmare. Non decide niente: la firma la controlla sempre il servizio
REG_KEEP_S = 1800   # una registrazione dura 10 minuti; oltre questi non si chiede piu' com'e' finita


def _device_file(state_dir):
    return _dir(state_dir) / "dispositivo.json"


def device_set(state_dir, uid, now):
    """Il dispositivo che tiene la chiave. Senza uid (l'API locale del PC) non si sa chi e': resta sconosciuto."""
    uid = uid if isinstance(uid, str) and uid else None
    d = _read(_device_file(state_dir)) or {}
    if d.get("uid") == uid:
        return
    _write(_device_file(state_dir), dict(d, uid=uid, since=int(now)))
    push()


def reg_started(state_dir, reg_id, uid, now):
    """root_registra accettata: la chiave c'e' solo dopo il «si» nel terminale di root (reg_outcome)."""
    d = _read(_device_file(state_dir)) or {}
    d["reg"] = {"id": reg_id, "uid": uid if isinstance(uid, str) else None, "at": int(now)}
    _write(_device_file(state_dir), d)


def reg_outcome(state_dir, reg_id, stato, now):
    """L'esito di una registrazione cominciata da qui: confermata → la chiave e' di chi l'ha mandata; rifiutata o
    scaduta → resta quello di prima."""
    d = _read(_device_file(state_dir)) or {}
    reg = d.get("reg") or {}
    if reg.get("id") != reg_id or stato not in ("confermata", "rifiutata", "scaduta"):
        return
    d.pop("reg")
    _write(_device_file(state_dir), d)
    if stato == "confermata":
        device_set(state_dir, reg.get("uid"), now)


def device(state_dir, now):
    """{uid, since} di chi tiene la chiave, o None. Una registrazione in sospeso si chiede al servizio: l'app puo' essersi
    chiusa prima del «si», e il dispositivo nuovo vedrebbe «approva sull'altro»."""
    if not offered():
        return None
    d = _read(_device_file(state_dir)) or {}
    reg = d.get("reg") or {}
    if reg:
        r, err = _ask(service_call, {"v": 1, "op": "registrazione-stato", "reg_id": reg.get("id")}, timeout=2)
        old = now - int(reg.get("at") or 0) > REG_KEEP_S or (err and err[0] == "root.service_refused")
        reg_outcome(state_dir, reg.get("id"), r.get("stato") if r else "scaduta" if old else None, now)
        d = _read(_device_file(state_dir)) or {}
    return {"uid": d["uid"], "since": d.get("since")} if d.get("uid") else None


def push():
    R = CFG.get("relay") or {}
    if R.get("enabled"):
        try:
            rd = Path(cm.expand(R.get("dir") or "~/.cc-supervisor/relay")) / "push-req"
            rd.mkdir(parents=True, exist_ok=True)
            (rd / "hook").touch()
        except OSError:
            pass


def _reply_ok(r):
    return (ID_RE.match(str(r.get("id") or "")) and isinstance(r.get("sfida"), str) and r["sfida"]
            and isinstance(r.get("comando"), list) and r["comando"] and all(isinstance(x, str) for x in r["comando"])
            and isinstance(r.get("comando_testo"), str)
            and all(isinstance(r.get(k), int) and not isinstance(r.get(k), bool) for k in ("creata", "scade")))


def open_request(state_dir, argv, reason, row, call, now):
    """(ok, chiave, argomenti): la richiesta al servizio e il suo file. La sessione si dichiara col suo nome tmux."""
    name = str(row.get("tmux") or row.get("name") or "?")
    sess = SESSION_BAD.sub("-", name)[:64] or "-"
    r, err = _ask(call, {"v": 1, "op": "richiedi", "comando": list(argv), "motivo": reason, "sessione": sess})
    if err:
        if err[1].get("code") == "non_registrato":   # la chiave e' stata tolta (approva-root togli-chiave)
            device_set(state_dir, None, now)
        return False, err[0], err[1]
    if not _reply_ok(r):
        return False, "root.bad_reply", {"code": "risposta_non_valida"}
    rec = {k: r.get(k) for k in REPLY_KEYS}
    rec.update(sessione=name, session_id=row.get("session_id"), motivo=reason, stato="in_attesa", chiesta=int(now))
    _write(_dir(state_dir) / f"{rec['id']}.json", rec)
    push()
    return True, "root.asked", {"id": rec["id"], "short": rec["id"][:8]}


# ------------------------------------------------------------------ esito alla sessione
def send_to_session(name, text):
    """L'esito alla sessione come un messaggio di `talk` (nella casella se non e' accesa)."""
    try:
        subprocess.Popen([str(HERE / "supervisor"), "talk", name, text, "--no-wait"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


def _alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError):
        return False


def waiter_alive(state_dir, rid):
    """Il `supervisor root` della sessione sta ancora aspettando questa richiesta (e stampera' lui l'esito)."""
    try:
        return _alive((_dir(state_dir) / f"{rid}.attesa").read_text().strip())
    except OSError:
        return False


def _tail(text, n):
    text = str(text or "")
    return text if len(text) <= n else "…" + text[-n:]


def outcome_text(rec):
    """Il messaggio alla sessione: id, stato, exit, la coda dell'uscita fra righe di dati, come leggere il resto."""
    head = M("root.outcome_head", short=rec["id"][:8], command=rec.get("comando_testo") or "", stato=rec.get("stato") or "?")
    if rec.get("stato") == "finita":
        head += f" · exit {rec.get('exit')}"
        out = (str(rec.get("stdout") or "") + ("\n" + str(rec.get("stderr")) if rec.get("stderr") else "")).strip()
        if out:
            head += "\n" + M("root.outcome_output") + "\n" + _tail(out, TAIL_MAX)
        head += "\n" + M("root.outcome_more", id=rec["id"])
    elif rec.get("errore"):
        head += f" — {rec['errore']}"
    return head


def close(state_dir, rec, stato, now, **extra):
    """Chiude una richiesta (uno stato finale), la scrive e avvisa la sessione se nessuno la sta aspettando."""
    rec = dict(rec, stato=stato, chiusa=int(now), **extra)
    _write(_dir(state_dir) / f"{rec['id']}.json", rec)
    push()
    if not waiter_alive(state_dir, rec["id"]):
        send_to_session(rec.get("sessione") or "master", outcome_text(rec))
    return rec


def pending(state_dir, now):
    """Le richieste della scheda, dalla piu' vecchia: in attesa, in esecuzione, chiuse da meno di DONE_KEEP_S. Una in
    attesa oltre `scade` diventa scaduta (lo dice alla sessione); il file di una chiusa da piu' di un giorno si cancella."""
    d = _dir(state_dir)
    out = []
    for f in sorted(d.glob("*.json")) if d.is_dir() else []:
        r = _read(f)
        if not r or not ID_RE.match(str(r.get("id") or "")) or f.stem != r["id"]:
            continue
        st = r.get("stato")
        if st == "in_attesa" and int(r.get("scade") or 0) <= now:
            r = close(state_dir, r, "scaduta", now)
            st = "scaduta"
        if st in CLOSED:
            age = now - int(r.get("chiusa") or 0)
            if age > FILE_KEEP_S:
                f.unlink(missing_ok=True)
                (d / f"{r['id']}.attesa").unlink(missing_ok=True)
                (d / f"{r['id']}.segue").unlink(missing_ok=True)
                continue
            if age > DONE_KEEP_S:
                continue
        out.append(r)
    return sorted(out, key=lambda r: (int(r.get("creata") or 0), r.get("id") or ""))


def coda_of(r):
    """(coda, troncato): le ultime CODA_MAX battute di stdout e stderr insieme, e se manca qualcosa (tagliato qui o
    gia' dal servizio, che tiene le ultime 16 KiB di ciascuno)."""
    out = str(r.get("stdout") or "")
    if r.get("stderr"):
        out = (out + ("\n" if out and not out.endswith("\n") else "")) + "--- stderr ---\n" + str(r["stderr"])
    cut = len(out) > CODA_MAX
    return (out[-CODA_MAX:] if cut else out), bool(cut or r.get("troncato"))


def for_state(r, session_name):
    """La voce di /state.root: i campi di §9 del protocollo cosi' come li ha dati il servizio, lo stato; dopo la firma
    firmata e iniziata (epoch); a comando finito exit, durata_s, coda (le ultime 2000 battute di stdout e stderr) e
    troncato. Mai session_id, uscita intera, da_firmare (restano sul PC)."""
    e = {k: r.get(k) for k in STATE_KEYS}
    e["sessione"] = session_name or r.get("sessione")
    for k in ("firmata", "iniziata"):
        if r.get(k):
            e[k] = r[k]
    if r.get("stato") == "finita":
        e["exit"], e["durata_s"] = r.get("exit"), r.get("durata_s")
        e["coda"], e["troncato"] = coda_of(r)
    return e


# ------------------------------------------------------------------ op del relay
def spawn_follow(rid):
    """Il seguito dell'esito, staccato dal relay: `supervisor root --segui ID`."""
    try:
        subprocess.Popen([str(HERE / "supervisor"), "root", "--segui", rid], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


def approve(state_dir, rid, firma, now, uid=None):
    """root_approva: la firma dell'app al servizio, intatta. Poi il seguito dell'esito. Accettata, la chiave e' di `uid`."""
    if not isinstance(firma, dict) or len(json.dumps(firma, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > FIRMA_MAX:
        return False, "root.bad_firma", {"max": FIRMA_MAX, "code": "firma_non_valida"}, None
    rec = read_request(state_dir, rid)
    if rec and rec.get("firmata") and rec.get("stato") in ("in_esecuzione", "finita"):
        # 27/12/2026 (supervisor-observe-27-12, nota c63077fc): la firma era passata e la risposta si era persa con la rete;
        # l'app la rimanda e «non aspetta piu'» sembrava un'approvazione non riuscita. Il servizio non si richiama
        return True, "root.already_approved", {"short": rec["id"][:8], "session": rec.get("sessione") or "?"}, None
    if not rec or rec.get("stato") != "in_attesa" or int(rec.get("scade") or 0) <= now:
        return False, "root.not_waiting", {"id": str(rid or "?")[:40], "code": "non_in_attesa"}, None
    r, err = _ask(service_call, {"v": 1, "op": "firma", "id": rec["id"], "firma": firma})
    if err:
        code = err[1].get("code")
        if code in ("firma_non_valida", "scaduta", "sconosciuta"):
            close(state_dir, rec, code, now, errore=err[1].get("error"))
        elif code == "gia_usata":
            # 07/12 (approva-root): gia_usata anche per una richiesta gia' in esecuzione o finita — la prima firma e'
            # passata e la risposta si e' persa (rete lenta, l'app che rimanda). Lo stato vero lo dice esito
            r2, err2 = _ask(service_call, {"v": 1, "op": "esito", "id": rec["id"], "attendi_s": 0})
            st = (r2 or {}).get("stato")
            if st in ("in_esecuzione", "finita"):
                rec = dict(rec, stato="in_esecuzione", firmata=int(now), iniziata=int(time.time()))
                _write(_dir(state_dir) / f"{rec['id']}.json", rec)
                push()
                if apply_esito(state_dir, rec, r2, time.time()) is None:
                    spawn_follow(rec["id"])
                return True, "root.approved", {"short": rec["id"][:8], "session": rec.get("sessione") or "?"}, None
            close(state_dir, rec, st if st in CLOSED else "annullata", now, errore=err[1].get("error"))
        return False, err[0], err[1], None
    rec = dict(rec, stato="in_esecuzione", firmata=int(now), iniziata=int(time.time()))
    _write(_dir(state_dir) / f"{rec['id']}.json", rec)
    device_set(state_dir, uid, now)   # solo qui: «gia' approvata» e gia_usata rispondono ok senza provare chi ha firmato
    push()
    spawn_follow(rec["id"])
    return True, "root.approved", {"short": rec["id"][:8], "session": rec.get("sessione") or "?"}, None


def apply_esito(state_dir, rec, r, now):
    """Una risposta di `esito` su una richiesta in esecuzione: finita → chiusa con l'uscita, un altro stato finale →
    chiusa con quello; ritorna lo stato finale, o None se il comando non e' ancora finito."""
    st = (r or {}).get("stato")
    if st == "finita":
        close(state_dir, rec, "finita", now, exit=r.get("exit"), durata_s=r.get("durata_s"), stdout=str(r.get("stdout") or ""),
              stderr=str(r.get("stderr") or ""), troncato=bool(r.get("troncato")))
        return st
    if st in CLOSED:
        close(state_dir, rec, st, now)
        return st
    return None


def refuse(state_dir, rid, now, why="rifiutata"):
    """root_rifiuta (e --cancel con «ritirata»): annulla dal servizio; la richiesta si chiude qui anche col servizio
    spento, tanto di la' scade da sola."""
    rec = read_request(state_dir, rid)
    if not rec or rec.get("stato") != "in_attesa":
        return False, "root.not_waiting", {"id": str(rid or "?")[:40], "code": "non_in_attesa"}, None
    _, err = _ask(service_call, {"v": 1, "op": "annulla", "id": rec["id"], "perche": why})
    if err and err[1].get("code") == "gia_usata":
        return False, err[0], err[1], None
    close(state_dir, rec, "rifiutata" if why == "rifiutata" else "annullata", now)
    return True, "root.refused" if why == "rifiutata" else "root.cancelled", {"short": rec["id"][:8], "session": rec.get("sessione") or "?"}, None


def _passthrough(msg):
    r, err = _ask(service_call, msg)
    if err:
        return False, err[0], err[1], None
    return True, "root.service_ok", {}, {"risposta": {k: v for k, v in r.items() if k not in ("v", "ok")}}


def relay_op(op, cmd, arg, state_dir, now):
    """(ok, chiave, argomenti, dati) per le op del relay. `arg` e' l'id della richiesta o il reg_id; i campi della
    registrazione stanno nel comando, e passano solo quelli di §8. Un rifiuto porta nei dati `codice`: il codice del
    servizio (scaduta, gia_usata, firma_non_valida, registrazione_chiusa…) o uno di qui (non_installato, non_risponde,
    non_in_attesa, risposta_non_valida…), che l'app traduce in una frase."""
    ok, key, kw, data = _relay_op(op, cmd, arg, state_dir, now)
    if not ok and kw.get("code"):
        data = dict(data or {}, codice=kw["code"])
    return ok, key, kw, data


def _relay_op(op, cmd, arg, state_dir, now):
    if op == "root_approva":
        return approve(state_dir, arg, cmd.get("firma"), now, cmd.get("uid"))
    if op == "root_rifiuta":
        return refuse(state_dir, arg, now)
    if op == "root_reg_info":
        return _passthrough({"v": 1, "op": "registrazione-info"})
    if op in ("root_registra", "root_reg_stato"):
        reg = str(arg or "").strip()
        if not REG_ID_RE.match(reg):
            return False, "root.bad_reg_id", {"code": "reg_id_non_valido"}, None
        if op == "root_reg_stato":
            res = _passthrough({"v": 1, "op": "registrazione-stato", "reg_id": reg})
            if res[0]:
                reg_outcome(state_dir, reg, res[3]["risposta"].get("stato"), now)
            return res
        msg = {"v": 1, "op": "registra", "reg_id": reg, **{k: cmd.get(k) for k in REG_FIELDS}}
        res = _passthrough(msg)
        if res[0]:
            reg_started(state_dir, reg, cmd.get("uid"), now)
        return res
    return False, "root.unknown_op", {"op": str(op)[:40], "code": "op_sconosciuta"}, None


# ------------------------------------------------------------------ seguito dell'esito
def follower_alive(state_dir, rid):
    try:
        return _alive((_dir(state_dir) / f"{rid}.segue").read_text().strip())
    except OSError:
        return False


def ensure_followers(state_dir, recs):
    """Una richiesta in esecuzione senza il suo seguito vivo (relay o PC ripartiti) ne riceve uno nuovo: l'esito resta
    interrogabile dal servizio per un'ora dopo la fine."""
    for r in recs:
        if r.get("stato") == "in_esecuzione" and not follower_alive(state_dir, r["id"]):
            spawn_follow(r["id"])


def follow(state_dir, rid, sleep=time.sleep, clock=time.time):
    """Interroga `esito` (long poll) finche' il comando non finisce, poi chiude la richiesta con l'uscita."""
    mark = _dir(state_dir) / f"{rid}.segue"
    if not ID_RE.match(str(rid or "")):
        return 2
    try:
        mark.write_text(str(os.getpid()))
        return _follow(state_dir, rid, sleep, clock)
    finally:
        mark.unlink(missing_ok=True)


def _follow(state_dir, rid, sleep, clock):
    t0 = clock()
    fails = 0
    while clock() - t0 < FOLLOW_MAX_S:
        rec = read_request(state_dir, rid)
        if not rec or rec.get("stato") != "in_esecuzione":
            return 0
        r, err = _ask(service_call, {"v": 1, "op": "esito", "id": rec["id"], "attendi_s": ESITO_WAIT_S}, timeout=ESITO_WAIT_S + 15)
        if err:
            if err[0] == "root.service_refused":
                close(state_dir, rec, "sconosciuta" if err[1].get("code") == "sconosciuta" else "annullata", clock(), errore=err[1].get("error"))
                return 1
            fails += 1
            sleep(min(30, 2 * fails))
            continue
        if apply_esito(state_dir, rec, r, clock()):
            return 0
        sleep(1)
    return 1


# ------------------------------------------------------------------ CLI
def own_row():
    """La riga di `sessions` di chi chiama: la sessione tmux del riquadro (TMUX_PANE), come needs-you."""
    return _load("cm-needsyou").own_row()


def print_outcome(rec):
    if rec.get("stato") == "finita":
        print(M("root.done", short=rec["id"][:8], exit=rec.get("exit"), durata=rec.get("durata_s")))
        if rec.get("stdout"):
            sys.stdout.write(str(rec["stdout"]) + ("" if str(rec["stdout"]).endswith("\n") else "\n"))
        if rec.get("stderr"):
            sys.stdout.write("--- stderr ---\n" + str(rec["stderr"]) + ("" if str(rec["stderr"]).endswith("\n") else "\n"))
        if rec.get("troncato"):
            print(M("root.truncated"))
        code = rec.get("exit")
        return code if isinstance(code, int) and 0 <= code < 256 else 1
    print(M("root.closed", short=rec["id"][:8], stato=rec.get("stato") or "?") + (f" — {rec['errore']}" if rec.get("errore") else ""))
    return 1


def main(argv):
    p = parse_args(argv)
    if p["error"]:
        print(M(p["error"]), file=sys.stderr)
        print(M("root.usage"), file=sys.stderr)
        return 2
    sd = cm.expand(CFG["state_dir"])
    if p["follow"]:
        return follow(sd, p["follow"])
    if p["esito"]:
        rec = read_request(sd, p["esito"])
        if not rec or rec.get("stato") not in CLOSED:
            print(M("root.no_outcome", id=p["esito"]), file=sys.stderr)
            return 2
        return print_outcome(rec)
    row = own_row()
    if not row:
        print(M("root.no_session"), file=sys.stderr)
        return 3
    now = int(time.time())
    if p["cancel"]:
        mine = [r for r in pending(sd, now) if r.get("stato") == "in_attesa" and (r.get("session_id") == row.get("session_id") or r.get("sessione") == (row.get("tmux") or row.get("name")))]
        if not mine:
            print(M("root.nothing_to_cancel"))
            return 0
        ok, key, kw, _ = refuse(sd, mine[-1]["id"], now, why="ritirata")
        print(M(key, **kw), file=sys.stdout if ok else sys.stderr)
        return 0 if ok else 4
    argv_cmd, err = split_command(p["command"])
    if err:
        print(M(err), file=sys.stderr)
        return 2
    ok, key, kw = open_request(sd, argv_cmd, p["reason"], row, service_call, now)
    if not ok:
        print(M(key, **kw), file=sys.stderr)
        return 4
    rid = kw["id"]
    rec = read_request(sd, rid)
    print(M("root.asked", short=kw["short"], command=rec["comando_testo"], scade=time.strftime("%H:%M", time.localtime(rec["scade"]))))
    if rec.get("consueto") is False:
        print("  " + M("root.second_confirm", why=rec.get("fuori_elenco") or "?"))
    if rec.get("avviso"):
        print("  " + str(rec["avviso"]))
    sys.stdout.flush()
    mark = _dir(sd) / f"{rid}.attesa"
    mark.write_text(str(os.getpid()))
    try:
        end = time.time() + p["wait_s"]
        while time.time() < end:
            rec = read_request(sd, rid) or rec
            if rec.get("stato") in CLOSED:
                break
            if rec.get("stato") == "in_attesa" and time.time() > int(rec.get("scade") or 0) + 2:
                pending(sd, int(time.time()))   # la chiude come scaduta
                continue
            time.sleep(0.5)
    finally:
        mark.unlink(missing_ok=True)
    rec = read_request(sd, rid) or rec
    if rec.get("stato") in CLOSED:
        return print_outcome(rec)
    print(M("root.later", short=rid[:8], stato=rec.get("stato") or "?"))
    return 75


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
