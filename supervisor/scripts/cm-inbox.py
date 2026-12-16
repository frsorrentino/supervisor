#!/usr/bin/env python3
"""supervisor inbox — la casella persistente dei messaggi fra sessioni (23/09/2026).

Design: docs/plans/2026-09-23-approvazioni-casella-registro-design.md, sezione 2. Il 23/09 questa sessione si e'
chiusa due volte mentre altre le rispondevano, e le risposte sono andate perse: `talk` consegnava solo a una sessione
viva. Ora ogni messaggio si scrive su disco PRIMA di consegnarlo; quello che non arriva resta `pending` e lo consegna
la destinataria stessa: allo Stop di un turno (se era viva ma occupata) o al SessionStart (se era chiusa).

  supervisor inbox [NOME] [--all] [--json]   i messaggi (in attesa; --all anche consegnati e scaduti); un messaggio
                                         dal relay mostra il testo della persona, senza il prefisso; --json: la
                                         lista intera, con said (il testo della persona) e device (13/12/2026)
  supervisor inbox status ID          lo stato di un messaggio (anche: supervisor talk --status ID)
  supervisor inbox cancel ID          annulla un messaggio ancora in attesa (stato cancelled, il file resta);
                                         uno gia' consegnato o scaduto non si tocca (01/10/2026, dall'app: un /exit
                                         rimasto in casella per una sessione chiusa prima di riceverlo)

File: <state_dir>/inbox/<nome-tmux>/<id>.json — {id, to, to_cwd, from, text, created, expires, status, delivered_at, via, origin}.
`origin`: «relay» per i messaggi del relay (dal telefono, dall'orologio, dalla web), «terminal» per i messaggi che la
persona scrive nella sessione (li salva l'hook UserPromptSubmit, 22/10/2026: un ok scritto in una sessione vale come
gli altri), «cron» per i prompt del cron della sessione stessa e «unverified» per un prompt che la trascrizione non
attribuisce ancora (23/10/2026: li salva lo stesso hook; Claude Code scrive la riga `user` della trascrizione dopo gli
hook, quindi ogni prompt nasce «unverified» e si risolve dopo, da quella riga: `resolve`, al prompt o allo Stop
seguente, nell'elenco e dentro `task approve --inbox`; mai buono per un ok finche' resta tale), «session» per tutti gli altri.
Ritenzione (23/10/2026, «ok 7 giorno per supervisor»): i record restano 7 giorni, quelli dell'hook (terminal, cron,
unverified) un giorno; pota l'hook, una volta l'ora, al prompt della sessione (`prune`).
Identita' della destinataria: il nome tmux (resta uguale nei riavvii) e, se nota, la cartella: una sessione nuova con
lo stesso nome in un'altra cartella non riceve la posta della vecchia.
"""
import datetime
import hashlib
import importlib.util
import json
import os
import re
import secrets
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("cm_config", HERE / "cm-config.py")
cm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cm)
CFG = cm.load(warn=False)
STATE = Path(cm.expand(CFG["state_dir"]))
EXPIRES_S = float((CFG.get("inbox") or {}).get("expires_h") or 48) * 3600
KEEP_S = 7 * 86400   # 23/10/2026: ritenzione della casella, ogni origine (i prompt della persona un giorno: cm-hook.py)
SHOW_MAX, SHOW_BYTES = 5, 4096


def M(key, **kw):
    return cm.msg(CFG, key, **kw)


def box(to):
    return STATE / "inbox" / re.sub(r"[^A-Za-z0-9_.-]", "_", to)


def ledger(event, **kw):
    """Il registro delle attivita' (sezione 3): una riga nel diario, solo la prima riga del testo."""
    try:
        STATE.mkdir(parents=True, exist_ok=True)
        row = {"ts": datetime.datetime.now().isoformat(timespec="seconds"), "event": event, **kw}
        with open(STATE / "ledger.jsonl", "a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass


def first_line(text, n=200):
    return (str(text or "").strip().splitlines() or [""])[0][:n]


CLAIM_TTL_S = 120


def claims_dir():
    return STATE / "inbox-claims"


def _text_key(text):
    return hashlib.sha256(str(text).encode("utf-8", "surrogateescape")).hexdigest()[:16] if text is not None else "*"


REC_ID = re.compile(r"[0-9a-f]{6}")


def new_id(to):
    """02/12/2026 (sup-scheda-aperta-in-sessione-02-12): un id libero nella casella di `to`, per chi deve scriverlo nel messaggio
    prima che il record nasca (il relay, nel comando `task ok --inbox` delle righe delle schede): lo passa a claim_origin."""
    while True:
        rid = secrets.token_hex(3)
        if not (box(to) / f"{rid}.json").exists() and not _path_of(rid):   # 04/12: libero in tutte le caselle, come put
            return rid


def claim_origin(to, text, origin="relay", rec_id=None):
    """88c86e (16/10): il relay segnava «relay» DOPO il suo `talk` (mark_origin), e chi leggeva il record nel frattempo
    (la master, appena consegnato) vedeva «session». Ora il relay lascia un segno PRIMA di `talk`: put() lo consuma e
    scrive l'origine giusta gia' alla creazione. `text` None = il prossimo messaggio per `to` (la segnalazione, il cui
    testo lo compone cm-report.sh). La CLI non ha un'opzione per farlo: lo fa solo il processo del relay.
    `rec_id` (02/12/2026, sup-scheda-aperta-in-sessione-02-12): l'id che il record deve avere (new_id), gia' scritto nel
    messaggio stesso."""
    d = claims_dir()
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{secrets.token_hex(6)}.json"
    with open(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        json.dump({"to": to, "key": _text_key(text), "origin": origin, "at": time.time(), **({"id": rec_id} if rec_id else {})}, f)
    return p


def _take_claim(to, text, aliases=(), full=False):
    """L'origine del segno che corrisponde a questo messaggio (il piu' vecchio, ancora valido), consumato; o None.
    `aliases` (01/12/2026, supervisor-ok-inoltrato-win-01-12): gli altri nomi della stessa destinataria. Il relay lascia
    il segno col nome che pubblica (win:supervisor-app), `talk` verso un host scrive nella casella del nome risolto
    (win-supervisor-app): senza l'altro nome il segno restava li' e un ok della persona dal telefono nasceva «session».
    02/12/2026: prima un segno con l'id del record (claim_origin rec_id), poi il piu' vecchio; `full` torna il segno intero."""
    now, key, best, names = time.time(), _text_key(text), None, {to, *aliases}
    rank = lambda c: (0 if c.get("id") else 1, float(c.get("at") or 0))  # noqa: E731
    for p in sorted(claims_dir().glob("*.json")) if claims_dir().is_dir() else []:
        try:
            c = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if now - float(c.get("at") or 0) > CLAIM_TTL_S:
            p.unlink(missing_ok=True)
            continue
        if c.get("to") in names and c.get("key") in (key, "*") and (best is None or rank(c) < rank(best[1])):
            best = (p, c)
    if best is None:
        return None
    try:
        best[0].unlink()   # consumato una volta sola: due put concorrenti non lo prendono entrambi
    except OSError:
        return None
    return best[1] if full else best[1].get("origin")


def put(to, text, sender, to_cwd="", origin="session", quiet=False, transcript=None, aliases=(), sender_kind=None, extra=None):
    """quiet (22/10): nessuna riga «talk» nel diario — i messaggi della persona salvati dall'hook non sono un talk.
    transcript (23/10): la trascrizione della sessione, per risolvere l'origine dopo (`resolve`).
    aliases (01/12): gli altri nomi con cui il segno d'origine puo' chiamare `to` (_take_claim).
    02/12/2026: il segno puo' portare l'id del record (claim_origin rec_id), se e' ancora libero in questa casella.
    16/12/2026 (contratto 1.179, Handoff): sender_kind «session» | «system» (talk da un processo senza sessione tmux, che si
    firma col nome di ripiego); extra, altri campi del record (to_sid dei messaggi SendMessage scritti dall'hook)."""
    rid = None
    if origin == "session":
        try:
            c = _take_claim(to, text, aliases, full=True)
        except OSError:
            c = None
        if c:
            origin, rid = c.get("origin") or origin, c.get("id")
    text = mask_pin(text)
    d = box(to)
    d.mkdir(parents=True, exist_ok=True)
    now = time.time()
    if not (isinstance(rid, str) and REC_ID.fullmatch(rid)) or (d / f"{rid}.json").exists():
        rid = secrets.token_hex(3)
    while _path_of(rid):   # 04/12: un id libero in tutte le caselle, non solo in questa (vedi _path_of)
        rid = secrets.token_hex(3)
    rec = {"id": rid, "to": to, "to_cwd": os.path.realpath(to_cwd) if to_cwd else "", "from": sender,
           "text": text, "created": now, "expires": now + EXPIRES_S, "status": "pending", "delivered_at": None, "via": None,
           # 0319ab (14/10): «relay» solo per cio' che consegna il relay (talk_as dentro il suo processo), mai dalla CLI
           "origin": origin}
    if transcript:
        rec["transcript"] = str(transcript)
    if sender_kind:
        rec["sender_kind"] = sender_kind
    for k, v in (extra or {}).items():
        rec.setdefault(k, v)
    p = d / f"{rec['id']}.json"
    with open(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        json.dump(rec, f, ensure_ascii=False)
    if not quiet:
        ledger("talk", sender=sender, to=to, id=rec["id"], text=first_line(text))
    return rec


def prune(to, ages=None, default_s=None):
    """Potatura della casella. 22/10: un file per prompt della persona, mai per sempre; 23/10 (il maintainer dalla web
    alle 13:20, «ok 7 giorno per supervisor»): ritenzione di 7 giorni per tutto il resto, i record del relay e delle
    altre sessioni e quelli vecchi senza origine (la casella della master: 1500 file, 950 senza origine). `ages`:
    origine → secondi; le altre origini durano `default_s` (KEEP_S). Legge solo i file con mtime oltre la soglia piu'
    corta (23/10: la lettura di tutta la casella a ogni prompt faceva scadere l'hook)."""
    ages = dict(ages or {})
    default_s = KEEP_S if default_s is None else default_s
    now = time.time()
    cut = now - min([default_s] + list(ages.values()))
    for p in box(to).glob("*.json"):
        try:
            if p.stat().st_mtime >= cut:
                continue
            rec = json.loads(p.read_text())
            if not isinstance(rec, dict):
                continue
            if float(rec.get("created") or 0) < now - ages.get(rec.get("origin"), default_s):
                p.unlink()
        except (OSError, ValueError):
            continue


PIN_MASK_RE = re.compile(r"\b(ok|pin)(\s+)\d{4,8}\b", re.IGNORECASE)


def mask_pin(text):
    """23/10/2026 17:14 (ok con PIN fisso): «ok 1234» diventa «ok ••••» in ogni record della casella; la trascrizione di
    Claude Code resta com'e' (limite dichiarato del PIN fisso)."""
    # 19/11 (supervisor-privato-19-11): anche il testo fra <private> e </private>, prima di ogni scrittura della casella
    return PIN_MASK_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}••••", cm.private_strip(str(text or "")))


TRANSCRIPT_TAILS = (262144, 4194304, 67108864)   # la coda della trascrizione: prima poca, poi di piu' (la master supera i 30 MB)
RESOLVE_WINDOW_S = 180   # la riga user del prompt e il record dell'hook distano secondi, mai minuti
RESOLVE_RECENT_S = 86400


def _iso_epoch(ts):
    try:
        return datetime.datetime.strptime(str(ts)[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=datetime.timezone.utc).timestamp()
    except ValueError:
        return None


def find_prompt_line(path, text, created, window_s=RESOLVE_WINDOW_S):
    """La riga `user` della trascrizione che porta il prompt `text` entro `window_s` da `created` (quella con l'ora piu'
    vicina); None se non c'e'. Niente tool_result ne' sidechain. Legge code via via piu' lunghe, mai tutto il file."""
    mine = " ".join(mask_pin(text).split())   # il record e' mascherato, la trascrizione no
    if not mine:
        return None
    best = None
    for size in TRANSCRIPT_TAILS:
        try:
            with open(path, "rb") as f:
                f.seek(0, 2)
                total = f.tell()
                f.seek(max(0, total - size))
                tail = f.read()
        except OSError:
            return None
        for line in tail.split(b"\n"):
            if b'"user"' not in line:
                continue
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if not isinstance(r, dict) or r.get("type") != "user" or r.get("isSidechain"):
                continue
            c = (r.get("message") or {}).get("content")
            if isinstance(c, list):
                parts = [x for x in c if isinstance(x, dict)]
                if parts and all(x.get("type") == "tool_result" for x in parts):
                    continue
                got = " ".join(str(x.get("text") or "") for x in parts if x.get("type") == "text")
            else:
                got = str(c or "")
            if " ".join(mask_pin(got).split()) != mine:
                continue
            at = _iso_epoch(r.get("timestamp"))
            gap = abs(at - float(created)) if at is not None else window_s
            if gap <= window_s and (best is None or gap < best[0]):
                best = (gap, r)
        if best or total <= size:
            break
    return best[1] if best else None


def resolve(rec):
    """L'origine di un record «unverified» dell'hook, dalla riga `user` della trascrizione (23/10/2026, 16:22, la
    regressione della 0.8.46: Claude Code 2.1.308 scrive quella riga DOPO gli hook, mai prima; al momento dell'hook
    non c'e'). human → «terminal»; scheduled (il cron della sessione) → «cron»; peer, task_notification e il resto (un'altra
    sessione, il sistema) → il record va via e torna None. Senza riga, o senza `transcript`, resta com'e'. Il file
    viene riscritto; torna il record."""
    if not isinstance(rec, dict) or rec.get("origin") != "unverified" or not rec.get("transcript"):
        return rec
    row = find_prompt_line(rec["transcript"], rec.get("text") or "", float(rec.get("created") or 0))
    if row is None:
        return rec
    kind = str(row.get("turnOrigin") or ("" if row.get("isMeta") else "human"))
    p = _path_of(rec.get("id") or "", rec.get("to"))
    if kind == "human":
        rec["origin"] = "terminal"
    elif kind == "scheduled" or row.get("scheduledTaskId"):
        rec["origin"], rec["from"] = "cron", "cron"
    else:
        if p:
            p.unlink(missing_ok=True)
        return None
    if p:
        try:
            p.write_text(json.dumps(rec, ensure_ascii=False))
        except OSError:
            pass
    return rec


RECOVER_TAIL = 1048576   # i prompt in coda da recuperare stanno nella coda della trascrizione
RECOVER_SINCE_S = 1800


def _line_text(r):
    """Il testo di una riga `user` della trascrizione, o None se non e' un prompt (tool_result, sidechain, meta)."""
    if not isinstance(r, dict) or r.get("type") != "user" or r.get("isSidechain") or r.get("isMeta"):
        return None
    c = (r.get("message") or {}).get("content")
    if isinstance(c, list):
        parts = [x for x in c if isinstance(x, dict)]
        if not parts or all(x.get("type") == "tool_result" for x in parts):
            return None
        return " ".join(str(x.get("text") or "") for x in parts if x.get("type") == "text")
    return str(c or "")


def recover_prompts(to, transcript, cwd="", skip=(), since_s=RECOVER_SINCE_S, now=None, skip_sha=""):
    """19/11/2026 (supervisor-prompt-in-coda-19-11, D10): un prompt scritto mentre la sessione lavora va in coda, e quando
    parte Claude Code puo' annullare l'hook UserPromptSubmit (`hook_cancelled`): il caso vero e' l'ok di una scelta alla
    master il 19/11 alle 09:38, mai arrivato in casella, e `task ok --inbox` lo rifiutava. Le righe `user` umane della
    trascrizione degli ultimi `since_s` secondi senza un record con lo stesso testo nella casella (di qualunque origine:
    un prompt del relay o di talk ha gia' il suo) entrano ora, con l'origine della trascrizione: solo «human», quindi
    «terminal»; mai session ne' cron. `skip`: prefissi che non sono prompt della persona. Torna i record nuovi."""
    now = now or time.time()
    try:
        with open(transcript, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - RECOVER_TAIL))
            tail = f.read()
    except (OSError, TypeError):
        return []
    lines = []
    for raw in tail.split(b"\n"):
        if b'"user"' not in raw:
            continue
        try:
            r = json.loads(raw)
        except ValueError:
            continue
        text = _line_text(r)
        at = _iso_epoch(r.get("timestamp")) if text else None
        if not text or not text.strip() or at is None or now - at > since_s:
            continue
        if str(r.get("turnOrigin") or "human") != "human" or text.lstrip().startswith(tuple(skip)):
            continue
        if skip_sha and hashlib.sha256(text.strip().encode()).hexdigest()[:16] == skip_sha:
            continue   # il primo prompt di `launch --prompt`: lo ha scritto chi ha lanciato, non la persona
        lines.append((at, text.strip()))
    if not lines:
        return []
    d = box(to)
    known = set()
    for p in d.glob("*.json") if d.is_dir() else []:
        try:
            if now - p.stat().st_mtime > since_s + RESOLVE_WINDOW_S:
                continue
            known.add(" ".join(str(json.loads(p.read_text()).get("text") or "").split()))
        except (OSError, ValueError, AttributeError):
            continue
    out = []
    for at, text in lines:
        key = " ".join(mask_pin(text).split())
        if key in known:
            continue
        known.add(key)
        rec = put(to, text[:4000], "terminal", cwd, origin="terminal", quiet=True, transcript=transcript)
        rec.update(created=at, status="delivered", delivered_at=at, via="terminal", recovered=True)
        try:
            (d / f"{rec['id']}.json").write_text(json.dumps(rec, ensure_ascii=False))
        except OSError:
            pass
        out.append(rec)
    return out


def resolve_box(to, max_age_s=RESOLVE_RECENT_S):
    """Risolve i record «unverified» recenti della casella (stat prima: si leggono solo i file giovani). Torna quanti
    hanno cambiato origine o sono andati via."""
    cut = time.time() - max_age_s
    n = 0
    for p in box(to).glob("*.json"):
        try:
            if p.stat().st_mtime < cut:
                continue
            rec = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict) and rec.get("origin") == "unverified" and rec.get("transcript"):
            out = resolve(rec)
            if out is None or out.get("origin") != "unverified":
                n += 1
    return n


def mark_origin(to, text, since, origin):
    """0319ab (14/10): il relay consegna con `supervisor talk`, che scrive sempre origin «session»; subito dopo il relay
    marca come suo il record appena scritto: stesso destinatario e testo, creato da `since` in poi. Torna l'id o None.
    La CLI non ha un modo per scrivere un'origine diversa. `text` None (21:43, la segnalazione: il testo lo compone
    cm-report.sh) = il record piu' recente da `since` in poi, chiunque l'abbia scritto."""
    best = None
    for r in messages(to, include_all=True):
        if (text is None or r.get("text") == text) and float(r.get("created") or 0) >= since - 1 and (best is None or r["created"] > best["created"]):
            best = r
    if best is None:
        return None
    p = _path_of(best["id"], best.get("to"))
    if not p:
        return None
    try:
        rec = json.loads(p.read_text())
        rec["origin"] = origin
        tmp = p.with_name(p.name + ".tmp")
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump(rec, f, ensure_ascii=False)
        os.replace(tmp, p)
    except (OSError, ValueError, TypeError):
        return None
    return best["id"]


def _path_of(rec_id, to=None):
    """04/12/2026 (sup-observe-smistamento-03-12, nota de1d72c4): un id e' di 6 cifre esadecimali e prima era unico solo
    nella sua casella; qui si prendeva il primo file con quell'id fra tutte, cosi' `cancel` e la consegna potevano segnare
    il messaggio di un'altra sessione e il proprio restava pending, riconsegnato a ogni turno. Ora `put` da' un id libero
    in tutte le caselle; per quelli di prima vale la casella del destinatario, se nota, poi la copia ancora in attesa."""
    if to:
        p = box(to) / f"{rec_id}.json"
        if p.exists():
            return p
    ps = sorted((STATE / "inbox").glob(f"*/{rec_id}.json"))
    if len(ps) > 1:
        for p in ps:
            try:
                if json.loads(p.read_text()).get("status") == "pending":
                    return p
            except (OSError, ValueError):
                continue
    return ps[0] if ps else None


def load(rec_id, to=None):
    p = _path_of(rec_id, to)
    try:
        return json.loads(p.read_text()) if p else None
    except (OSError, ValueError):
        return None


def mark(rec_id, status, via=None, to=None):
    p = _path_of(rec_id, to)
    if not p:
        return None
    try:
        rec = json.loads(p.read_text())
    except (OSError, ValueError):
        return None
    if rec.get("status") == status:
        return rec
    rec["status"] = status
    if status == "delivered":
        rec["delivered_at"], rec["via"] = time.time(), via
        ledger("delivered", to=rec["to"], id=rec_id, sender=rec.get("from"), via=via)
    # 31/10: un file temporaneo per scrittore. Con /clear dal telefono il hook SessionStart e `talk` segnano lo stesso
    # record insieme; con un nome solo, chi arrivava secondo cadeva con FileNotFoundError a consegna gia' avvenuta
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=p.stem + ".", suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(rec, ensure_ascii=False))
    os.replace(tmp, p)
    return rec


def messages(to, include_all=False):
    out = []
    for p in sorted(box(to).glob("*.json"), key=lambda x: x.stat().st_mtime):
        try:
            rec = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if rec.get("status") == "pending" and rec.get("expires", 0) < time.time():
            rec = mark(rec["id"], "expired", to=rec.get("to")) or rec
        if include_all or rec.get("status") == "pending":
            out.append(rec)
    return sorted(out, key=lambda r: r.get("created", 0))


def pending_for(to, cwd=""):
    """I messaggi in attesa per questa sessione: stesso nome tmux e, se il messaggio conosce la cartella, stessa
    cartella (o una sua sottocartella)."""
    if not to:
        return []
    real = os.path.realpath(cwd) if cwd else ""
    out = []
    for r in messages(to):
        want = r.get("to_cwd") or ""
        if want and real and not (real == want or real.startswith(want + os.sep)):
            continue
        out.append(r)
    return out


def when(ts):
    return time.strftime("%d/%m %H:%M", time.localtime(float(ts or 0)))


def deliver_block(to, cwd, via):
    """Il testo da mettere nel contesto della destinataria, e i messaggi segnati consegnati. Al massimo SHOW_MAX
    messaggi o SHOW_BYTES: gli altri restano in attesa e il testo dice come leggerli."""
    recs = pending_for(to, cwd)
    if not recs:
        return ""
    lines, size, shown = [M("inbox.header", n=len(recs))], 0, 0
    for r in recs:
        piece = M("inbox.item", sender=r.get("from") or "?", when=when(r.get("created")), id=r["id"]) + "\n" + str(r.get("text") or "")
        if shown >= SHOW_MAX or (shown and size + len(piece.encode()) > SHOW_BYTES):
            break
        lines.append(piece)
        size += len(piece.encode())
        shown += 1
        mark(r["id"], "delivered", via, to=r.get("to"))
    if shown < len(recs):
        lines.append(M("inbox.more", n=len(recs) - shown, name=to))
    return "\n\n".join(lines)


def known_session(name):
    """(nota?, cartella): una sessione che il registro conosce, anche se ora e' chiusa."""
    for key in ("good_file", "file"):
        try:
            d = json.loads(Path(cm.expand(CFG["registry"][key])).read_text())
        except (OSError, ValueError, KeyError):
            continue
        for s in d.get("sessioni") or []:
            if s.get("nome") == name:
                return True, s.get("cartella") or ""
    return False, ""


_CORE = None


def said_of(text):
    """(il testo della persona, da dove arriva) di un messaggio: senza il prefisso del relay, che ripete le stesse istruzioni
    a ogni messaggio dal telefono e copriva i 100 caratteri della riga (13/12/2026). «pc» per i messaggi senza prefisso."""
    global _CORE
    if _CORE is None:
        spec = importlib.util.spec_from_file_location("cm_core", HERE / "cm-core.py")
        _CORE = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_CORE)
    return _CORE._origin_of(text)


def main(argv):
    if argv and argv[0] == "status":
        rec = load(argv[1]) if len(argv) > 1 else None
        if not rec:
            print(M("inbox.unknown", id=argv[1] if len(argv) > 1 else ""), file=sys.stderr)
            return 1
        print(M("inbox.status", id=rec["id"], to=rec["to"], status=rec["status"],
                when=when(rec.get("delivered_at") or rec.get("created")), via=rec.get("via") or "-"))
        return 0
    if argv and argv[0] == "cancel":
        rec = load(argv[1]) if len(argv) > 1 else None
        if not rec:
            print(M("inbox.unknown", id=argv[1] if len(argv) > 1 else ""), file=sys.stderr)
            return 1
        if rec.get("status") != "pending":
            print(M("inbox.not_pending", id=rec["id"], to=rec["to"], status=rec["status"]), file=sys.stderr)
            return 1
        mark(rec["id"], "cancelled", to=rec.get("to"))
        ledger("cancelled", to=rec["to"], id=rec["id"], sender=rec.get("from"))
        print(M("inbox.cancelled", id=rec["id"], to=rec["to"]))
        return 0
    # 13/12/2026 (supervisor-observe-13-12, note eef04972 e 7363c34e): un'opzione sconosciuta (--json prima che ci fosse)
    # usciva in testo come se niente fosse, e lo script che la leggeva come JSON cadeva
    bad = [a for a in argv if a.startswith("-") and a not in ("--all", "--json")]
    if bad:
        print(M("inbox.bad_option", opt=bad[0]), file=sys.stderr)
        return 2
    include_all, as_json = "--all" in argv, "--json" in argv
    names = [a for a in argv if not a.startswith("--")] or sorted(p.name for p in (STATE / "inbox").glob("*") if p.is_dir())
    rows = []
    for n in names:
        try:
            resolve_box(n)   # 23/10: i record dell'hook ancora «unverified», se la trascrizione ormai li mostra
        except OSError:
            pass
        for r in messages(n, include_all):
            said, device = said_of(r.get("text") or "")
            rows.append(dict(r, said=said, device=device))
            if not as_json:
                print(f"{r['id']}  {r['status']:<9} {when(r.get('created'))}  {r.get('from') or '?'} → {n}: {first_line(said, 100)}")
    if as_json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
    elif not rows:
        print(M("inbox.none"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
