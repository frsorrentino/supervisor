#!/usr/bin/env python3
"""Le funzioni PURE di cm-relay (fase 1 dell'app polso, design 12/09/2026 §1): da sorgenti gia' raccolte a
`/state` nella forma del contratto v1 (claude-master-watch/contract/state-*.json, copiato in
tests/fixtures/relay/), il diff fra due stati → `/events`, il tier di una domanda, il limite di 8 KB.
Niente I/O qui: cm-relay.py raccoglie e scrive, questo modulo costruisce. Testato in tests/relay-verify.py (R2, R3).

`src` (dict) per build_state:
  host, root (radice dei workspace), prefixes (prefissi tmux degli account), high_words
  rows: le sessioni (vive da `sessions --json` + sparite dalla fotografia): name, tmux, account, cwd, status
        (busy|idle|waiting|dead), waiting, session_id, link, attached, started_at (ms), visto_ts
  ledger: le righe del ledger (event, session_id, ts iso, last/tail/esito/watch)
  questions: {tmux: {kind, tool, text, options[etichette], asked_at}}
  quota: {account: {cinque_ore_pct, settimana_pct, reset_settimanale, vecchia}}
  projects: [{path, name, account}] · night: {queued, running, items} · recap: {date, items[{project, done, next}]}
  follow: nomi seguiti · awaiting: nomi in attesa di risposta a un prompt dal watch

Tempi di una sessione in `/state` (chiesto dall'app il 13/09/2026, qui perche' non si reinterpreti):
  `since`        la NASCITA della sessione (startedAt del registro) mentre lavora o e' ferma; l'istante della
                 domanda se aspetta; l'ultimo avvistamento se e' sparita. Non cambia a ogni cambio di stato.
  `turn_started` l'ultimo prompt (o ripresa), valorizzato SOLO mentre lo stato e' busy o awaiting: a turno
                 finito torna null.
  `outcome.at`   l'ultimo Stop: e' questo il movimento di una sessione ferma, e si aggiorna a ogni fine turno
                 perche' l'hook scrive una riga nel ledger ogni volta.
  Chi vuole «l'ultimo movimento» usa max(since, turn_started, outcome.at): non serve un campo in piu'.
  next: {tmux: «→ prossimo» dal recap del progetto} · tools: {tmux: tool in corso}
"""
import datetime as _dt
import hashlib
import json
import os
import re

V = 1
ORDER = {"waiting": 0, "busy": 1, "awaiting": 1, "idle": 2, "gone": 3}
SHORT_MAX = 200   # 1.6: la riga «Watch:»/«Esito:» intera (a 60 il polso mostrava mezza frase; chiesto dall'app il 14/09)
WHAT_MAX, BODY_MAX = 200, 600   # 1.101: la riga e il corpo di un dialogo di permesso
KEEP_GONE = 3     # fit_state: le sessioni finite piu' recenti che restano quando lo stato non entra
PUBLISHED_MAX = 30   # 1.75: le pubblicazioni di oggi in /state; fit_state le scende a PUBLISHED_FIT, poi a 5
PUBLISHED_FIT = 10
COMMITMENTS_MAX = 30   # 1.76: gli impegni in /state; fit_state li scende a COMMITMENTS_FIT, poi a 5
COMMITMENTS_FIT = 10
SUGGESTIONS_MAX = 12   # 1.84: i suggerimenti in /state (l'app ne mostra 3); 1.88 (27/10): la coda, 12, fit_state a 6
SUGGESTIONS_FIT = 6
SUGGESTION_FIELDS = ("id", "kind", "key", "text", "at", "expires_at", "rank", "source", "options")   # 1.88: mai il prompt
SUGGESTIONS_7D_KEYS = ("accepted", "discussed", "later", "never", "expired")   # 1.164: le chiavi di kpi_suggestions_7d
USAGE_MAX = 12   # 1.84: le righe di usage_today; fit_state le scende a USAGE_FIT
USAGE_FIT = 5
SYSTEM_ADVICE_MAX = 5   # 1.90: i consigli di system; fit_state li scende a SYSTEM_ADVICE_FIT e toglie i consumatori
SYSTEM_ADVICE_FIT = 2
DIRTY_MAX = 20   # 1.84: i file non committati in closed.dirty (il totale in dirty_n)
SUBAGENT_ITEMS = 3   # 1.158: le voci di subagents nello stato (l'elenco lungo con l'op subagents)
PUBLISHED_AT_BYTES = len(',"published_at":1789210801.123')   # il campo che _push aggiunge dopo fit_state
RECAP_CUT = 80    # 1.7 fit_state: `done` e `next` del recap accorciati a fine parola invece di sparire per primi
HIGH_WORDS = ["rm -rf", "git push", "deploy", "DROP", "ssh", "sudo", "--force", "git reset --hard"]
LOW_TOOLS = {"Read", "Grep", "Glob", "WebFetch", "WebSearch", "LS", "TodoWrite"}
STATE_ICON = {"waiting": "❓", "busy": "▶", "awaiting": "▶", "idle": "✓", "gone": "✗"}
# contratto 1.1 (l'utente via master 12/09 16:27): il badge dell'orologio = forma dall'account, colore = quello della scheda
# del Terminale (cm-color), a prescindere dalla forma o dal cuore dell'emoji
COLORS = {"🟠": "#F5A623", "🟧": "#F5A623", "🧡": "#F5A623", "🟡": "#F4D03F", "🟨": "#F4D03F", "💛": "#F4D03F",
          "🔴": "#E74C3C", "🟥": "#E74C3C", "❤️": "#E74C3C", "❤": "#E74C3C", "🟢": "#2ECC71", "🟩": "#2ECC71", "💚": "#2ECC71",
          "🔵": "#3B82F6", "🟦": "#3B82F6", "💙": "#3B82F6", "🟣": "#9B59B6", "🟪": "#9B59B6", "💜": "#9B59B6",
          "⚪": "#BDC3C7", "⬜": "#BDC3C7", "🤍": "#BDC3C7", "🟤": "#8D6E63", "🟫": "#8D6E63", "🤎": "#8D6E63"}


def color_of(icon, colors=None):
    """«#RRGGBB» dell'emoji del badge (mappa fissa, o relay.colors), None se ignota o assente."""
    ic = str(icon or "").strip()
    return (colors or {}).get(ic) or COLORS.get(ic) or COLORS.get(ic.rstrip("\ufe0f")) or None


def epoch(ts):
    try:
        return int(_dt.datetime.fromisoformat(str(ts)[:19]).timestamp())
    except ValueError:
        return 0


SHARE_MAX_BYTES = 10000000   # 1.19: la busta cifrata di /share/<id> (lunghezza di `enc`), un file per comando; 07/10: da 1,5
# a 10 MB (sotto i 10.485.760 di una stringa RTDB), cioe' un file di circa 5,6 MB (due base64: enc ~ 16/9 del file)
SHARE_PARTS_MAX = 50 * 1024 * 1024   # 1.48: un file dal dispositivo a pezzi (/share/<id>/parts e meta)
SHARE_MULTI = 5   # 1.50: gli id di /share che un report solo puo' portare in `arg`, separati da virgola
FILE_ENC_MAX = 1500000   # 1.24: la busta di /file/<id> in un solo {v, enc}, verso telefono e orologio: resta 1,5 MB
EVENT_BODY_MAX = 4000   # 1.18: il testo di recap, night_report e quota (ripresa) negli eventi


def cut_lines(text, cap):
    """Il testo intero se ci sta; altrimenti le righe intere che stanno entro cap caratteri, senza «…». Una prima
    riga piu' lunga di cap si taglia a fine parola."""
    t = str(text or "").strip("\n")
    if len(t) <= cap:
        return t
    out = ""
    for line in t.split("\n"):
        nxt = line if not out else out + "\n" + line
        if len(nxt) > cap:
            break
        out = nxt
    return out or cut_words(t.split("\n", 1)[0], cap)


NIGHT_PROMPT_MAX = 160   # 1.17: il prompt di un lavoro della notte nello stato (intero nel file della coda)


def cut_words(text, cap):
    """Il testo su una riga, tagliato a fine parola entro cap caratteri, senza «…»; una parola sola piu' lunga si
    taglia a cap."""
    t = " ".join(str(text or "").split())
    if len(t) <= cap:
        return t
    head = t[:cap + 1]
    sp = head.rfind(" ")
    return (head[:sp] if sp > 0 else t[:cap]).rstrip()


def night_items(rows):
    """1.17: la coda di stanotte nell'ordine di esecuzione: {id, dir, name, prompt, added, started}. `added` e
    `started` in epoch (started null finche' il lavoro non parte). Il campo c'e' sempre, anche vuoto: all'app dice
    che il relay sa modificare la coda."""
    out = []
    for r in rows or []:
        d = str(r.get("dir") or "")
        out.append({"id": str(r.get("id") or ""), "dir": d, "name": str(r.get("name") or "") or d.rstrip("/").rsplit("/", 1)[-1],
                    "prompt": cut_words(r.get("prompt"), NIGHT_PROMPT_MAX),
                    "added": r["added"] if isinstance(r.get("added"), int) else (epoch(r.get("added")) or None),
                    "started": r["started"] if isinstance(r.get("started"), int) and r["started"] else None})
    return out


def strip_markdown(text):
    t = str(text or "")
    t = re.sub(r"`{1,3}", "", t)
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", t)
    t = re.sub(r"(?<!\w)[*_](.+?)[*_](?!\w)", r"\1", t)
    t = re.sub(r"^\s*#+\s*", "", t)
    return t.strip()


# 1.56 (14/10, dagli spunti della valutazione di Kaya): niente segreti sulla schermata di blocco. Le notifiche di
# telefono e orologio usano `preview`; il testo intero resta nei campi di sempre, cifrato, e l'app lo mostra aperta.
_SECRET_RES = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)", re.S),
    re.compile(r"(?i)\b(bearer|basic|token)\s+[A-Za-z0-9._~+/=-]{8,}"),   # intestazioni Authorization
    # chiave=valore e chiave: valore (variabili d'ambiente, JSON, URL), e le opzioni con lo spazio (--password x)
    re.compile(r"(?i)((?:[A-Za-z0-9_.-]*(?:pass(?:word|wd)?|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|credential)s?[A-Za-z0-9_-]*)"
               r"[\"']?\s*[=:]\s*[\"']?|--?(?:pass(?:word|wd)?|secret|token|api[_-]?key|key|auth)\s+[\"']?)([^\s\"',;&|]{3,}[^\s\"',;&|.:!?)])"),   # il punto di fine frase resta
    re.compile(r"(?<=://)[^/\s:@]+:[^/\s@]+(?=@)"),   # utente:password@ in un URL
    re.compile(r"\b(?:sk|pk|rk)-[A-Za-z0-9_-]{16,}|\bgh[pousr]_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}|\bxox[abprs]-[A-Za-z0-9-]{10,}"
               r"|\bAKIA[0-9A-Z]{16}\b|\bAIza[0-9A-Za-z_-]{30,}|\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}"),
    re.compile(r"\b[A-Fa-f0-9]{32,}\b|\b[A-Za-z0-9+/_-]{40,}={0,2}"),   # stringhe lunghe da chiave (hex, base64)
]
MASK = "•••"


def redact_preview(text):
    """Il testo con token, chiavi e password sostituiti da •••: per le anteprime delle notifiche, mai per il testo
    che l'app mostra aperta. Di proposito largo: un falso positivo nasconde una parola nell'anteprima, un falso
    negativo mette un segreto sulla schermata di blocco."""
    t = str(text or "")
    if not t:
        return t
    t = _SECRET_RES[0].sub(MASK, t)
    t = _SECRET_RES[1].sub(lambda m: m.group(1) + " " + MASK, t)
    t = _SECRET_RES[2].sub(lambda m: m.group(1) + MASK, t)
    for r in _SECRET_RES[3:]:
        t = r.sub(MASK, t)
    return t


def preview_of(title, body):
    """1.56: {"preview": {title, body}} di un evento senza segreti, per la notifica; {} se non c'e' niente da nascondere
    (l'app usa title e body: niente byte doppi nello stato)."""
    p = {"title": redact_preview(title), "body": redact_preview(body)}
    return {"preview": p} if (p["title"], p["body"]) != (title, body) else {}


def one_line(text):
    return " ".join(str(text or "").split())


def short_of(text, n=60):
    """≤ n caratteri senza segno di taglio: alla parola intera se possibile."""
    t = one_line(strip_markdown(text))
    if len(t) <= n:
        return t
    cut = t[:n]
    return cut[:cut.rfind(" ")].rstrip(" ,;:") if " " in cut[n // 2:] else cut


def watch_line(text):
    for l in reversed(str(text or "").splitlines()):
        m = re.match(r"^\s*\W*\s*watch\s*:\s*(.+)$", l, flags=re.I)
        if m:
            return strip_markdown(m.group(1))
    return ""


def without_watch(text):
    return "\n".join(l for l in str(text or "").splitlines() if not re.match(r"^\s*\W*\s*watch\s*:", l, flags=re.I)).strip()


def esito_line(text):
    for l in reversed(str(text or "").splitlines()):
        m = re.match(r"^\s*\W*\s*esito\s*:\s*(.+)$", l, flags=re.I)
        if m:
            return strip_markdown(m.group(1))
    return ""


# 1.98 (01/11, il maintainer: gli esiti raggruppati per categoria): la riga «Tipo:»/«Type:» che segue «Esito:» (kernel, regola 9).
# Letta qui, una volta: in due lingue, su chiavi fisse; sconosciuta o assente = None, mai un errore. Fuori dai testi.
TYPE_KEYS = {"pubblicato": "shipped", "shipped": "shipped", "fatto": "done", "done": "done", "aspetta": "waiting", "waiting": "waiting",
             "in corso": "running", "running": "running", "risposta": "answer", "answer": "answer", "problema": "problem", "problem": "problem"}
TYPE_LINE_RE = re.compile(r"^\W{0,4}(?:tipo|type)\W{0,4}:(.*)$", re.I)
OUTCOME_LINE_RE = re.compile(r"^\W{0,4}(?:esito|outcome)\W{0,4}:", re.I)
AFTER_TYPE_RE = re.compile(r"^\W{0,4}(?:prossimi|watch)\W{0,4}:", re.I)


def _type_key(value):
    v = re.sub(r"^\W+|\W+$", "", value or "")
    return TYPE_KEYS.get(" ".join(v.lower().split()))


def type_after(text):
    """La chiave del tipo nelle righe che seguono l'esito (`text` = quel che viene dopo la sua riga), o None: conta solo se
    prima ci sono righe vuote o i seguiti; un «Tipo:» lontano dall'esito non e' il suo."""
    for ln in str(text or "").split("\n"):
        m = TYPE_LINE_RE.match(ln)
        if m:
            return _type_key(m.group(1))
        if ln.strip() and not AFTER_TYPE_RE.match(ln):
            return None
    return None


def outcome_type(text):
    """Il tipo dell'ultima riga di esito del testo, o None."""
    lines = str(text or "").split("\n")
    for i in range(len(lines) - 1, -1, -1):
        if OUTCOME_LINE_RE.match(lines[i]):
            return type_after("\n".join(lines[i + 1:]))
    return None


def without_type(text):
    """Il testo senza la riga del tipo: quella subito sotto l'esito, qualunque valore abbia, o una col valore noto in
    coda al messaggio (sotto solo i seguiti). Un «Type: x» nel mezzo di una spiegazione resta."""
    text = str(text or "")
    if not re.search(r"(?i)\b(?:tipo|type)\W{0,4}:", text):
        return text
    lines, kept, cut = text.split("\n"), [], False
    for i, ln in enumerate(lines):
        m = TYPE_LINE_RE.match(ln)
        if m:
            prev = next((x for x in reversed(kept) if x.strip()), "")
            tail = all(not x.strip() or AFTER_TYPE_RE.match(x) for x in lines[i + 1:])
            if OUTCOME_LINE_RE.match(prev) or (tail and _type_key(m.group(1))):
                cut = True
                continue
        kept.append(ln)
    return "\n".join(kept).rstrip() if cut else text


def project_of(cwd, root):
    c, r = str(cwd or "").rstrip("/"), str(root or "").rstrip("/")
    if r and c.startswith(r + "/"):
        return c[len(r) + 1:]
    return c.rsplit("/", 1)[-1] if c else ""


def wid(kind, *parts):
    """1.130 (07/11, supervisor-attese-link-07-11): l'id di un'attesa, «w» e 10 cifre esadecimali dalla chiave (kind e
    le sue parti): la stessa domanda ha lo stesso id in ogni lettura. Qui perche' lo stato lo calcola senza config;
    cm-attese, l'hook e la CLI usano queste."""
    key = ":".join([str(kind)] + [str(p) for p in parts])
    return "w" + hashlib.sha1(key.encode()).hexdigest()[:10]


def wid_approval(task, at):
    """Una carta di ok o di scelta: il compito e l'ora della richiesta (wait-ok)."""
    return wid("ok", task, int(at or 0))


def wid_attention(x):
    """Una voce di attention che e' una domanda (question, needs_you, turn_blocking), o None per le altre. 16/11/2026
    (supervisor-blocco-permanente-16-11): anche una sessione ferma su un limite (quota_limit) e' un'attesa, coi suoi
    tasti, nei due posti dell'analisi di supervisor-app (la sessione e «Bacheca»)."""
    k = x.get("kind")
    if k == "quota_limit":
        return wid("limite", x.get("ref"), int(x.get("since") or 0))
    # 16/11/2026 (supervisor-riall-1-dati-16-11, contratto 1.151): le attese sono la fonte unica di ogni voce per te,
    # anche il turno fallito (Continua) e il compito rosso
    if k == "turn_failed":
        return wid("turno", x.get("ref"), int(x.get("since") or 0))
    if k == "task_red":
        return wid("rosso", x.get("ref"), int(x.get("since") or 0))
    if k == "question":
        return wid("question", x.get("ref"))
    if k == "needs_you":
        return wid("needs_you", int(x.get("since") or 0))
    if k == "turn_blocking":
        return wid("prossimi", x.get("session"), int(x.get("since") or 0))
    return None


def short_name(name, prefixes=()):
    for p in sorted((p for p in prefixes if p), key=len, reverse=True):
        if name.startswith(p):
            return name[len(p):]
    return name


def in_root(row, root):
    """La sessione gira nella radice (la cartella della master)? Solo le sessioni di questo PC."""
    cwd = row.get("cwd") or ""
    if not cwd or not root or (row.get("host") and row.get("host") != "local"):
        return False
    return cwd.rstrip("/") == str(root).rstrip("/") or os.path.realpath(cwd) == os.path.realpath(root)


def unnamed_master(row, root):
    """19/11/2026 (supervisor-master-riconosciuta-19-11, D1): una sessione di Claude Code nella radice senza nome tmux ne'
    nome (`claude` puro, da un IDE o da un terminale senza l'integrazione) e' la master, non un processo da scartare: la
    tiene il session_id del registro di Claude Code, che un `claude -p` fuori registro non ha."""
    return not (row.get("tmux") or row.get("name")) and bool(row.get("session_id")) and in_root(row, root)


def mark_master(rows, root, name):
    """19/11/2026 (supervisor-master-riconosciuta-19-11, contratto 1.154): segna con `_master` la riga della master, una
    sola. Prima quella viva col nome della master (tmux o nome); poi una viva nella radice, con qualunque nome, in tmux
    o no (prima quella in tmux, poi la piu' vecchia); infine quella chiusa col nome della master (per «Riapri»). Una
    master senza nome prende il nome della master, se nessun'altra riga lo ha. Torna la riga, o None."""
    def key(r):
        return r.get("tmux") or r.get("name") or ""
    named = [r for r in rows if key(r) == name or r.get("name") == name]
    pick = next((r for r in named if r.get("status") != "dead"), None)
    if pick is None:
        here = [r for r in rows if r.get("status") != "dead" and in_root(r, root)]
        here.sort(key=lambda r: (not r.get("tmux"), int(r.get("started_at") or 0) or 1 << 62))
        pick = here[0] if here else (named[0] if named else None)
    if pick is None:
        return None
    pick["_master"] = True
    if not key(pick) and not any(r.get("status") != "dead" for r in named):
        # 20/11 (prova vera in sup-prova): con la riga chiusa «master» della fotografia la master viva senza nome restava
        # «?» nell'app. La chiusa e' la stessa master, chiusa prima: la viva prende il nome e la chiusa esce
        pick["name"] = name
        gone = {id(r) for r in named if r is not pick and r.get("status") == "dead"}
        rows[:] = [r for r in rows if id(r) not in gone]
    return pick


def unique_names(rows, prefixes=()):
    """16/10/2026 (dal vivo il 15/10 alle 23:40: due `launch --bg` nella stessa cartella, due «pix-claude-plugins», e
    l'app in crash all'avvio sulla chiave doppia fino a mezzanotte): /state non pubblica mai due sessioni con lo stesso
    nome corto. Tiene il nome la viva prima della chiusa, poi quella in tmux, poi la piu' vecchia; le altre prendono -2,
    -3 come fa tmux, solo in `name`. `tmux` resta quello vero: un comando dal telefono raggiunge ancora una sessione in
    tmux; una --bg rinominata non si trova, e il relay lo dice."""
    def rank(ir):
        i, r = ir
        return (r.get("status") == "dead", not r.get("tmux"), int(r.get("started_at") or 0) or 1 << 62, i)
    seen = set()
    for _, r in sorted(enumerate(rows), key=rank):
        base = r.get("name") or r.get("tmux") or "?"
        nm, n = base, 2
        while short_name(nm, prefixes) in seen:
            nm, n = f"{base}-{n}", n + 1
        if nm != base:
            r["name"] = nm
        seen.add(short_name(nm, prefixes))
    return rows


def tier_of(kind, tool, text, high_words=None):
    """low | medium | high: parole pericolose nel testo → high; permessi su strumenti che scrivono e domande
    → medium; strumenti che leggono → low."""
    if kind != "permission":
        return "medium"   # una domanda o un piano: il testo puo' citare «deploy» senza essere un rm -rf
    t = str(text or "")
    for w in (high_words or HIGH_WORDS):
        if w.lower() in t.lower():
            return "high"
    if tool in LOW_TOOLS:
        return "low"
    return "medium"


def state_of(row, awaiting=()):
    if row.get("status") == "dead":
        return "gone"
    if row.get("waiting") or row.get("status") == "waiting":
        return "waiting"
    if (row.get("tmux") or row.get("name")) in awaiting:
        return "awaiting"
    if row.get("status") == "busy":
        return "busy"
    return "idle"


def order_sessions(sessions):
    return sorted(sessions, key=lambda s: (ORDER.get(s["state"], 9), s["name"]))


_BY_SID = {"ledger": None, "n": 0, "map": {}}


def _events_of(ledger, sid):
    """Le righe del ledger di una sessione. 29/10: un indice per sessione costruito una volta per lista, non una scansione
    dell'intero ledger per ogni sessione (45 sessioni x 36.000 righe a ogni push)."""
    if not sid:
        return []
    if _BY_SID["ledger"] is not ledger or _BY_SID["n"] != len(ledger):   # la stessa lista allungata si reindicizza
        m = {}
        for r in ledger:
            m.setdefault(r.get("session_id"), []).append(r)
        _BY_SID.update(ledger=ledger, n=len(ledger), map=m)
    return list(_BY_SID["map"].get(sid, ()))


NEXT_RE = re.compile(r"^\s*\W*\s*prossimi\s*:\s*(.*)$", re.I)
NEXT_MAX = 3
# 1.152 (17/11/2026, supervisor-riall-4-plugin-16-11): un Prossimo che chiude una voce porta il suo id, «! Approva #w0123456789»
NEXT_WID_RE = re.compile(r"\s*#(w[0-9a-f]{10})\b")
# 01/01/2027 (supervisor-prossimi-id-compito-01-01): o il nome del compito, «! Approva #sito-nuovo-01-01»; se ha una scheda lo dice il registro
NEXT_TASK_RE = re.compile(r"\s*`?(?<![\w/#])#([A-Za-z0-9](?:[A-Za-z0-9._-]{0,78}[A-Za-z0-9])?)(?![\w/#-])`?")


def suggestion_of(x):
    """1.88: una voce di state.suggestions — i campi del contratto, rank 5 e source master se mancano."""
    y = {k: x.get(k) for k in SUGGESTION_FIELDS if k != "options"}
    y["rank"] = x["rank"] if isinstance(x.get("rank"), int) else 5
    y["source"] = x.get("source") if x.get("source") in ("script", "master") else "master"
    if x.get("options"):
        y["options"] = list(x["options"])
    if x.get("link"):   # 1.132: solo sulle voci di un monitoraggio
        y["link"] = str(x["link"])
    if x.get("url"):   # 1.138: la pagina della cosa monitorata (la soglia scattata)
        y["url"] = str(x["url"])
    for k in ("session", "remedy"):   # 1.172: solo sulle note delle sessioni (heads_up)
        if x.get(k):
            y[k] = str(x[k])
    return y


def _count(v):
    """1.164: un conteggio dello stato, un intero da 0 in su; 0 per cio' che non e' un numero."""
    try:
        return max(0, int(float(v or 0)))
    except (TypeError, ValueError, OverflowError):
        return 0


def next_steps(text):
    """1.38 (05/10/2026): le voci dell'ultima riga «Prossimi: a · !b · c» → [{text, blocking}], al massimo tre; un «!»
    davanti segna la voce che sblocca un lavoro fermo (un ok, una scelta) e non resta nel testo da mandare."""
    for line in reversed(str(text or "").splitlines()):
        m = NEXT_RE.match(strip_markdown(line))
        if m:
            out = []
            for it in m.group(1).split("·"):
                it = it.strip().strip("`").strip()
                blocking = it.startswith("!")
                it = it.lstrip("!").strip()
                w = NEXT_WID_RE.search(it)
                if w:
                    it = (it[:w.start()] + it[w.end():]).strip()
                if it:
                    out.append(dict({"text": it, "blocking": blocking}, **({"wid": w.group(1)} if w else {})))
            return out[:NEXT_MAX]
    return []


def link_steps(sessions, open_ids):
    """1.152: i Prossimi legati a una voce (`wid`) restano solo finche' la voce e' fra le attese aperte: chiusa (o mai
    esistita) il Prossimo sparisce, e l'app non lo mostra piu' toccabile. Sullo stato intero, dopo il calcolo delle attese."""
    for s in sessions or []:
        steps = s.get("next_steps")
        if not steps:
            continue
        kept = [x for x in steps if not x.get("wid") or x["wid"] in open_ids]
        if kept:
            s["next_steps"] = kept
        else:
            s.pop("next_steps", None)


def step_task(x):
    """Il compito nominato da un Prossimo ancora senza `wid`, o None. Con due nomi nessuno: uno dei due puo' essere una domanda senza scheda."""
    names = [] if x.get("wid") else NEXT_TASK_RE.findall(x.get("text") or "")
    return names[0] if len(names) == 1 else None


def bind_steps(full, wid_of):
    """01/01/2027: un Prossimo col nome di un compito che ha una scheda vale come «#w…»: `wid`, il testo senza il nome, e
    nessun turn_blocking suo. Prima del calcolo delle attese, sullo stato intero. wid_of(compito, ora del turno) → l'id
    della scheda, o None: allora la richiesta resta com'e'."""
    for s in full.get("sessions") or []:
        mine, at, bound = s.pop("_da_te", ""), int((s.get("outcome") or {}).get("at") or 0), False
        for x in s.get("next_steps") or []:
            t = step_task(x)
            w = wid_of(t, at) if t else None
            if w:
                x.update(wid=w, text=NEXT_TASK_RE.sub("", x["text"]).strip())
                bound = True
        if not bound:
            continue
        block = next((x["text"] for x in s["next_steps"] if x.get("blocking") and not x.get("wid")), "") or mine
        s["next_steps"] = [x for x in s["next_steps"] if x["text"]]
        if not s["next_steps"]:
            s.pop("next_steps")
        old = s.get("turn_blocking")
        if not old or old["text"] == one_line(block)[:200]:
            continue
        rows = [x for x in full.get("attention") or [] if x.get("kind") == "turn_blocking" and x.get("session") == s.get("name")]
        if block:   # un'altra richiesta dello stesso turno: resta lei
            old["text"] = one_line(block)[:200]
            for x in rows:
                x["title"] = redact_preview(old["text"])
            continue
        s.pop("turn_blocking")
        full["attention"] = [x for x in full.get("attention") or [] if x not in rows]
        if not full["attention"]:
            full.pop("attention")


DA_TE_RE = re.compile(r"^\s*[*_#>\s]*da te\b", re.I)
NUM_RE = re.compile(r"^\s*\d+[.)]\s+(.*\S)")


def da_te(text):
    """1.68 (14/10): la prima voce di un elenco numerato sotto una riga «Da te» (regola globale dell'utente: quello che
    deve fare fuori dalla chat, il piu' bloccante per primo), o ""."""
    lines = str(text or "").splitlines()
    for i, line in enumerate(lines):
        if DA_TE_RE.match(line):
            for nxt in lines[i + 1:i + 8]:
                m = NUM_RE.match(strip_markdown(nxt))
                if m:
                    return m.group(1).strip()
    return ""


def _unbang(text):
    """La riga «Prossimi:» senza i «!» davanti alle voci: un'app che legge ancora `outcome.full` manda il prompt pulito."""
    return "\n".join(re.sub(r"((?:^|·|:)\s*\**\s*`?)!+", r"\1", l) if NEXT_RE.match(strip_markdown(l)) else l for l in str(text).split("\n"))


PROSSIMI_RE = re.compile(r"(?i)^\s*\W*\s*prossimi\s*:")


def turn_fields(text, esito="", watch=""):
    """1.152: {esito, tipo, watch} di un messaggio di fine turno (regole 9 e 10 del kernel): il testo della riga «Esito:»,
    la chiave del tipo (shipped, done, waiting, running, answer, problem), il testo della riga «Watch:»; null se manca."""
    return {"esito": short_of(esito_line(esito) or esito_line(text), SHORT_MAX) or None, "tipo": outcome_type(text),
            "watch": short_of(watch_line(watch) or watch_line(text), SHORT_MAX) or None}


FIELD_LINE_RE = re.compile(r"^\W{0,4}(?:esito|outcome|watch|prossimi)\W{0,4}:", re.I)


def chat_fields(text):
    """1.152: per una voce della chat, ({esito, tipo, watch, prossimi}, body) se il messaggio ha almeno una delle righe di
    fine turno, altrimenti (None, None). body = il testo senza quelle righe (e senza il Tipo), per un'app che mostra i campi."""
    text = str(text or "")
    f = turn_fields(text)
    f["prossimi"] = next_steps(text) or None
    if not any(f.values()):
        return None, None
    body = "\n".join(l for l in without_type(text).split("\n") if not FIELD_LINE_RE.match(strip_markdown(l))).strip()
    return f, body


def _outcome(events):
    stops = [r for r in events if r.get("event") == "stop"]
    if not stops:
        return None
    r = stops[-1]
    tail = without_type(r.get("tail") or r.get("last") or "")   # 1.98
    esito = str(r.get("esito") or "")
    full_src = tail if esito and esito.splitlines()[0] in tail else (esito + ("\n" if esito and tail else "") + tail)
    full = _unbang(strip_markdown(without_watch(full_src)))[:600]
    # 24/10 (supervisor-app, prova della 1.84: lo stato salvato alla chiusura diceva «Prossimi: …»): senza riga Watch ne'
    # Esito l'ultima riga del messaggio, ma mai quella dei seguiti
    body = [ln for ln in full.splitlines() if ln.strip() and not PROSSIMI_RE.match(ln)]
    short = watch_line(str(r.get("watch") or "")) or watch_line(tail) or esito_line(esito) or esito_line(tail) or (body or [""])[-1]
    out = {"short": short_of(short, SHORT_MAX), "full": full, "at": epoch(r.get("ts"))}
    # 1.152 (17/11/2026, supervisor-riall-4-plugin-16-11): le righe di fine turno come campi, solo quelle che ci sono (lo
    # stato ha un tetto di 8 KB: un campo assente = nessuna riga)
    out.update({k: v for k, v in turn_fields(r.get("tail") or r.get("last") or "", esito=esito, watch=str(r.get("watch") or "")).items() if v})
    # 1.60 (14/10, chiesto dall'app per la 1.56): l'esito e' l'ultimo messaggio della sessione e puo' contenere un segreto;
    # la notifica dell'esito usa preview {short, full}, presente solo quando c'era qualcosa da nascondere
    pv = {"short": redact_preview(out["short"]), "full": redact_preview(out["full"])}
    if (pv["short"], pv["full"]) != (out["short"], out["full"]):
        out["preview"] = pv
    return out


def _finished(events):
    """1.37 (05/10): il compito della sessione e' chiuso — l'ultimo messaggio ha la riga «Esito:» e non la riga
    «Prossimi:» (regola 10 del kernel: senza un seguito naturale niente «Prossimi:»)."""
    stops = [r for r in events if r.get("event") == "stop"]
    if not stops:
        return False
    txt = str(stops[-1].get("tail") or stops[-1].get("last") or "")
    has_outcome = bool(stops[-1].get("esito")) or bool(esito_line(txt))
    return has_outcome and not re.search(r"(?mi)^\s*\W*\s*prossimi\s*:", txt)


def _turn_started(events, before=None):
    ts = [epoch(r.get("ts")) for r in events if r.get("event") in ("prompt", "start", "queue-pop")]
    if before is not None:
        ts = [t for t in ts if t <= before]
    return ts[-1] if ts else None


RECOMMENDED = re.compile(r"\s*\((?:recommended|consigliat[ao])\)\s*$", re.I)


def option_of(i, label, descriptions):
    """1.53 (14/10, dagli spunti della valutazione di Kaya): {n, label, description?, recommended?}. La spiegazione e' la
    description dell'opzione di AskUserQuestion (assente se non c'e'); «(Recommended)» in fondo all'etichetta diventa
    recommended: true e lascia l'etichetta pulita. Campi assenti = non scritti (lo stato ha un tetto di 8 KB)."""
    label = str(label)
    desc = descriptions.get(label) or descriptions.get(label.strip())
    clean = RECOMMENDED.sub("", label)
    if not desc:
        desc = next((d for lb, d in descriptions.items() if RECOMMENDED.sub("", lb) == clean), None)
    out = {"n": i + 1, "label": clean or label}
    if desc:
        out["description"] = " ".join(str(desc).split())
    if clean != label:
        out["recommended"] = True
    return out


def w7_share(row, quota):
    """1.178: i punti della quota settimanale di questa sessione (settimana_origini.sessioni_punti di cm-quota --json),
    None quando non si sa."""
    if row.get("host") not in (None, "", "local") or not row.get("session_id"):
        return None
    o = ((quota or {}).get(row.get("account") or "") or {}).get("settimana_origini")
    if not isinstance(o, dict) or not o.get("completo") or not isinstance(o.get("sessioni_punti"), dict):
        return None
    v = o["sessioni_punti"].get(row["session_id"], 0.0)
    return round(float(v), 1) if isinstance(v, (int, float)) else None


def build_session(row, src):
    name = short_name(row.get("name") or row.get("tmux") or "?", src.get("prefixes") or ())
    tmux = row.get("tmux") or row.get("name") or ""
    st = state_of(row, src.get("awaiting") or ())
    events = _events_of(src.get("ledger") or [], row.get("session_id") or "")
    q = (src.get("questions") or {}).get(tmux) if st == "waiting" else None
    started = int(row["started_at"] / 1000) if row.get("started_at") else None
    if st == "waiting":
        asked = int((q or {}).get("asked_at") or 0) or started or 0
        since = asked
        turn = _turn_started(events, asked) if events else started
    elif st == "gone":
        since = int(row.get("visto_ts") or 0)
        turn = None
    else:
        since = started or (_turn_started(events) or 0)
        turn = _turn_started(events) if st in ("busy", "awaiting") else None
    question = None
    if q:
        options = [option_of(i, o, q.get("descriptions") or {}) for i, o in enumerate(q.get("options") or [])]
        kind = q.get("kind") or ("ask" if (q.get("tool") or "") == "AskUserQuestion" else "plan" if q.get("tool") == "ExitPlanMode" else "permission")
        question = {"id": f"q-{asked}-1", "kind": kind, "text": one_line(q.get("text") or ""), "options": options,

                    "tier": tier_of(kind, q.get("tool"), (q.get("text") or "") + " " + str(q.get("detail") or ""), src.get("high_words")),
                    "asked_at": asked}
        pv = redact_preview(question["text"])
        if pv != question["text"]:
            question["preview"] = pv   # 1.56: solo quando c'era qualcosa da nascondere
        if kind == "permission" and q.get("what"):   # 1.101: cosa si approva, sempre dalla maschera
            question["what"] = redact_preview(one_line(q["what"]))[:WHAT_MAX]
            question["body"] = redact_preview(str(q.get("body") or ""))[:BODY_MAX]
        if q.get("expires_at"):   # 1.181: Claude Code blocca da solo la richiesta a quell'ora
            question["expires_at"], question["urgent"] = int(q["expires_at"]), True
        if q.get("unreadable"):   # 1.181: il dialogo aspetta ma non si riconosce, da qui non si può rispondere
            question["unreadable"] = True
        if q.get("covered_by"):   # 1.200: {server, id?}, la domanda di un server MCP aperta sopra il permesso
            question["covered_by"] = dict(q["covered_by"])
    rt = (src.get("runtime") or {}).get(tmux) or {}
    out = {
        "id": row.get("session_id") or tmux,
        "name": name,
        "account": row.get("account") or "",
        # 1.8: personal | work — l'app non deve piu' riconoscere l'account personale dal nome «personale»
        "account_kind": (src.get("account_kinds") or {}).get(row.get("account") or "") or None,
        "project": project_of(row.get("cwd"), src.get("root")),
        "state": st,
        "since": since,
        "turn_started": turn,
        "tool": (src.get("tools") or {}).get(tmux) if st in ("busy", "awaiting") else None,
        # 1.5: l'intento del comando in corso («Run the plugin test suite»), dove `tool` dice solo «Bash cd …»
        "tool_note": (src.get("tool_notes") or {}).get(tmux) if st in ("busy", "awaiting") else None,
        "link": row.get("link") or "",
        "attached": bool(row.get("attached")),
        "followed": tmux in (src.get("follow") or ()),
        "question": question,
        "outcome": _outcome(events) if st != "waiting" or not q else None,
        "next": (src.get("next") or {}).get(tmux) or None,
        # 1.2: quando e' stato scritto quel «prossimo» (la data della riga di recap, mezzanotte locale), cosi'
        # chi legge sa se e' di oggi o di tre giorni fa e puo' ordinarlo rispetto a outcome.at
        "next_at": (src.get("next_at") or {}).get(tmux) or None,
        # 1.11: cosa sta usando la sessione — modello ({id, label}), livello di effort e percentuale di
        # contesto consumata. Null quando non si leggono in modo affidabile: mai stimati
        "model": rt.get("model") or None,
        "effort": rt.get("effort") or None,
        "context": rt.get("context") if isinstance(rt.get("context"), int) else None,
        # 1.14 (22/09/2026): la sessione e' passata da sola a un modello piu' vecchio perche' le salvaguardie hanno
        # segnalato un messaggio (Opus 5.5): {from, to, category, at} finche' resta li', altrimenti null. Si torna con
        # l'op `model` o con /model; il segno sparisce al primo turno sul modello di prima
        "fallback": _fallback(rt.get("fallback")),
        # 1.1: icona della scheda (stabile per la vita della sessione) e il suo solo colore
        "icon": (src.get("icons") or {}).get(tmux) or None,
        "color": color_of((src.get("icons") or {}).get(tmux), src.get("colors")),
        # 1.16 (25/09/2026): la modalita' a bassa priorita' («off» | «offered» | «active», letta dallo schermo tmux:
        # Claude Code la tiene solo in memoria; null senza schermo o sessione gone) e il goal nativo di /goal
        # ({text, since, met} dall'ultimo goal_status del transcript; null senza goal)
        "low_priority": row.get("low_priority") if row.get("low_priority") in ("off", "offered", "active") else None,
        # 1.23: il prompt suggerito in grigio dopo «❯», solo per una sessione ferma al prompt (null altrimenti)
        "suggestion": (str(row.get("suggestion"))[:300] or None) if st == "idle" and row.get("suggestion") else None,
        "goal": _goal(row.get("goal_status")),
        # 1.51 (13/10/2026): il comando slash dell'handoff che il tasto dell'app fa scrivere alla sessione, gia' con gli
        # argomenti: «/fable-director:handoff --here» se la sessione ha fable-director, «/supervisor:handoff --here»
        # altrimenti, null se nessuno dei due (o non si sa: sessione su un altro host). Assente = relay prima della 1.51
        "handoff": (src.get("handoffs") or {}).get(tmux) or None,
        # 1.72 (15/10/2026): la pillola della testata, {files, added, removed, at} di cm-diff.counts (le modifiche della
        # cartella rispetto all'ultimo commit; fuori da git quelli dei passaggi della conversazione, decisione 3 dell'indice),
        # o null senza modifiche, con git che non ha risposto o per una sessione su un altro host
        "changes": (src.get("changes") or {}).get(tmux) or None,
    }
    # 1.37 (05/10/2026), solo quando ci sono (lo stato sta in 8 KB: un campo vuoto per sessione pesa): `advice`, il
    # consiglio di modello ed effort di fable-director {model, effort, reason, switch_cost_tokens, at, source, when,
    # differs}; `finished` true, ferma col compito chiuso; `duplicate_of`, la sessione di cui questa e' un doppione
    # (stessa cartella, stessa conversazione: il «-2» del 05/10). Assenti = null / false
    if (src.get("advice") or {}).get(tmux):
        out["advice"] = dict(src["advice"][tmux])
    if st == "idle" and _finished(events):
        out["finished"] = True
    # 1.178 (15/12/2026, home affectUI): `w7_share`, i punti di w7 del suo account consumati da questa sessione dal
    # rinnovo, subagenti compresi (la lettura delle trascrizioni di w7_origins); 0.0 senza consumo. Assente = null: lettura
    # a meta', sessione su un altro host (le trascrizioni non sono qui), account senza w7_origins
    w = w7_share(row, src.get("quota"))
    if w is not None:
        out["w7_share"] = w
    # 1.179 (16/12/2026, la vista Handoff): `handoffs_n`, quanti scambi con le altre sessioni negli ultimi 7 giorni (talk e
    # SendMessage, mandati e ricevuti, senza gli automatici: l'op handoffs li elenca). Assente = 0
    hn = (src.get("handoffs_n") or {}).get(tmux)
    if isinstance(hn, int) and hn > 0:
        out["handoffs_n"] = hn
    # 1.184 (27/12/2026, i lavori per aree): `works_rev`, un segno che cambia quando cambia la risposta dell'op works. Assente
    # = nessun lavoro e nessun file
    if (src.get("works_rev") or {}).get(tmux):
        out["works_rev"] = src["works_rev"][tmux]
    if (src.get("duplicates") or {}).get(tmux):
        out["duplicate_of"] = src["duplicates"][tmux]
    # 1.146 (13/11/2026, supervisor-logout-bg-13-11): `bg` true per una sessione viva di `claude --bg` (assente = no): la
    # sua scheda avvisa che li' /logout scollega tutte le sessioni del PC e cancella i login MCP e i segreti dei plugin
    if row.get("bg") and st != "gone":
        out["bg"] = True
    # 1.38 (05/10/2026): le voci della riga «Prossimi:» dell'ultimo messaggio, [{text, blocking}], solo quando ci sono
    # e quando c'e' l'esito (non mentre la sessione e' ferma su una domanda)
    stops = [r for r in events if r.get("event") == "stop"]
    steps = next_steps(stops[-1].get("tail") or stops[-1].get("last") or "") if stops and out["outcome"] else []
    if steps:
        out["next_steps"] = steps
    # 1.68 (14/10, una sessione aspettava un login e risultava al lavoro): un turno che finisce con una voce
    # bloccante («Prossimi:» con «!», o un elenco «Da te») e' una domanda aperta: {text, at}, finche' la sessione e' ferma
    if st == "idle" and out["outcome"]:
        # 1.152: un «!» legato a una voce (wid) non apre un turn_blocking suo: la voce c'e' gia', con i suoi tasti
        block = next((x["text"] for x in steps if x.get("blocking") and not x.get("wid")), "") or da_te(stops[-1].get("tail") or stops[-1].get("last") or "")
        # 1.80 (23/10): «Fatto» dall'app (op attention_done) chiude la voce di questo turno; un turno nuovo la riapre
        dismissed = int(((src.get("attention_dismissed") or {}).get(tmux)) or 0)
        if block and not (dismissed and dismissed >= int(out["outcome"]["at"] or 0)):
            out["turn_blocking"] = {"text": one_line(block)[:200], "at": out["outcome"]["at"]}
            if any(step_task(x) for x in steps):   # per bind_steps, che lo toglie: se il Prossimo ha gia' la sua scheda resta questa
                out["_da_te"] = da_te(stops[-1].get("tail") or stops[-1].get("last") or "")
    # 1.68: la sessione ha detto `supervisor needs-you "<motivo>"`: {reason, at}, finche' non riceve il prompt dopo
    if (src.get("needs_you") or {}).get(tmux) and st != "gone":
        nyu = src["needs_you"][tmux]
        out["needs_you"] = {"reason": one_line(nyu.get("reason") or "")[:200], "at": int(nyu.get("at") or 0)}
        # 1.180 (22/12/2026): `needs-you --now`, una cosa che scade in un minuto o due; assente = no
        if nyu.get("urgent"):
            out["needs_you"]["urgent"] = True
        # 1.80 (23/10): come si chiude da sola — `until` (il relay prova un comando) e `expires_at`; assenti = solo il prompt dopo
        if nyu.get("until"):
            out["needs_you"]["until"] = True
        if nyu.get("expires_at"):
            out["needs_you"]["expires_at"] = int(nyu["expires_at"])
        # 1.84 (24/10): legata a un compito (`needs-you --task`): `task` e, se l'ha chiesta un'altra sessione, `from`
        if nyu.get("task"):
            out["needs_you"]["task"] = str(nyu["task"])
        if nyu.get("from"):
            out["needs_you"]["from"] = short_name(str(nyu["from"]), src.get("prefixes") or ())
    # 1.84 (24/10): una sessione chiusa dice com'era alla chiusura. Sempre {at, session_id} (l'id che «Riprendi» passa
    # a --resume; null se non si sa); dal salvataggio della chiusura dall'app (op close, /exit) anche outcome, next,
    # dirty_n e dirty (al massimo DIRTY_MAX percorsi; null fuori da git). Chiusa dal PC: solo quello che il relay sa,
    # cioe' at e session_id, mentre esito e prossimo restano in outcome e next della sessione (lo stato sta in 8 KB)
    if st == "gone":
        sv = (src.get("closed") or {}).get(tmux) or {}
        out["closed"] = {"at": int(sv.get("closed_at") or 0) or since or None, "session_id": sv.get("session_id") or row.get("session_id") or None}
        if sv:
            dirty = sv.get("dirty") if isinstance(sv.get("dirty"), list) else None
            out["closed"].update(outcome=one_line(sv.get("outcome") or "")[:200] or None, next=one_line(sv.get("next") or "")[:200] or None,
                                 dirty_n=int(sv["dirty_n"]) if isinstance(sv.get("dirty_n"), int) else None,
                                 dirty=[str(x) for x in dirty[:DIRTY_MAX]] if dirty is not None else None)
        # 1.155 (19/11, supervisor-chiudi-salva-19-11): chiusa col passaggio di consegne → handoff true e il file; `reason`
        # solo quando il salvataggio e' scaduto e la sessione e' stata chiusa lo stesso. Assenti = senza (come favicon: dieci
        # sessioni finite con due campi in piu' a testa costringevano il taglio degli 8 KB ad accorciare gli esiti)
        if sv.get("handoff") and sv.get("handoff_file"):
            out["closed"].update(handoff=True, file=str(sv["handoff_file"]))
        if sv.get("reason"):
            out["closed"]["reason"] = one_line(str(sv["reason"]))[:80]
    # 1.54 (14/10): la modalita' dei permessi (default, acceptEdits, plan, bypassPermissions...), dall'ultima riga della
    # trascrizione che la dice. 1.55: la domanda risolta al PC negli ultimi minuti, {id, text, at, by: "terminal"}.
    # Assenti = non si sa / nessuna
    if rt.get("permission_mode"):
        out["permission_mode"] = str(rt["permission_mode"])
    # 1.69 (15/10): la sessione puo' arrivare a bypassPermissions con Shift+Tab (partita con il permesso); assente = no
    if rt.get("permission_bypass"):
        out["permission_bypass"] = True
    if (src.get("resolved") or {}).get(name):
        out["resolved"] = dict(src["resolved"][name], by="terminal")
    # 1.62 (14/10, dall'analisi dei concorrenti): la sessione e' attaccata e qualcuno ha premuto un tasto nel suo
    # terminale negli ultimi AT_PC_S: chi e' al PC la vede gia', telefono e orologio non suonano. Senza il dato
    # (sessione su un altro host, tmux che non risponde) il campo manca e si suona: fail open
    act = row.get("pc_activity")
    if row.get("attached") and act and src.get("_now") and 0 <= float(src["_now"]) - float(act) <= AT_PC_S:
        out["at_pc"] = True
    # 1.153 (18/11/2026, supervisor-favicon-siti-18-11): l'impronta della favicon del sito (cartella col nome di un
    # dominio), mai l'immagine: l'app la chiede una volta con l'op favicon. Assente senza favicon (l'icona di oggi),
    # cosi' le sessioni che non sono siti non pesano sulla push
    fav = (src.get("favicons") or {}).get(tmux)
    if fav:
        out["favicon"] = str(fav)
    # 1.154 (19/11/2026, supervisor-master-riconosciuta-19-11): la master, una sola, comunque sia partita (in tmux o no,
    # con qualunque nome, nella radice); assente sulle altre. L'app la riconosce da qui, non dal nome «master»
    if row.get("_master"):
        out["master"] = True
    # 1.158 (23/11/2026, supervisor-sottoagenti-23-11): i sottoagenti che la sessione ha lanciato (Agent/Task, anche in
    # background, i fork e gli agenti dei Workflow): {n, running, at, items, workflows?}, items al piu' 3 (in corso prima,
    # poi i piu' recenti), l'elenco lungo con l'op subagents. Assente = nessuno
    sub = (src.get("subagents") or {}).get(tmux)
    if isinstance(sub, dict) and sub.get("n"):
        out["subagents"] = subagents_field(sub, st != "gone")
    return out


def subagents_field(sub, alive=True, n_items=SUBAGENT_ITEMS):
    """Il campo `subagents` di una sessione: i conti e le voci come le scrive cm-subagents; una sessione finita non ha
    sottoagenti in corso."""
    items = []
    for it in (sub.get("items") or [])[:n_items]:
        if not isinstance(it, dict):
            continue
        x = {k: it.get(k) for k in ("id", "type", "desc", "model", "bg", "depth", "started", "ended", "finished", "tokens")}
        x["desc"] = one_line(str(x.get("desc") or ""))[:80]
        if not alive and not x.get("finished"):
            x["finished"] = True
        for k in ("wf", "phase"):
            if it.get(k):
                x[k] = str(it[k])[:40]
        items.append(x)
    out = {"n": int(sub.get("n") or 0), "running": int(sub.get("running") or 0) if alive else 0, "at": sub.get("at"), "items": items}
    wfs = [{"id": str(w.get("id") or "")[:40], "n": int(w.get("n") or 0), "running": int(w.get("running") or 0) if alive else 0}
           for w in (sub.get("workflows") or []) if isinstance(w, dict)]
    if wfs:
        out["workflows"] = wfs[:n_items]
    return out


def _goal(g):
    if not isinstance(g, dict) or not str(g.get("text") or "").strip():
        return None
    since = g.get("since")
    return {"text": one_line(str(g["text"]))[:200], "since": int(since) if isinstance(since, (int, float)) and since else None,
            "met": bool(g.get("met"))}


def _int_or_none(v):
    try:
        return None if v is None else int(round(float(v)))
    except (TypeError, ValueError):
        return None


def kinds_of(accounts, default_account=""):
    """1.8: quale account e' personale e quale di lavoro (l'app lo deduceva dal nome «personale»). Vince
    `accounts.<nome>.kind` se c'e'; altrimenti l'account di default e' personal e gli altri work; uno solo e' personal."""
    names = list(accounts or {})
    out = {}
    for n in names:
        k = str((accounts[n] or {}).get("kind") or "").lower()
        out[n] = k if k in ("personal", "work") else ("personal" if len(names) == 1 or n == default_account else "work")
    return out


W7_S = 7 * 86400


def build_quota(quota, kinds=None):
    out = {}
    for acc, q in (quota or {}).items():
        q = q or {}
        out[acc] = {"h5": _int_or_none(q.get("cinque_ore_pct", q.get("five_hour_used_pct"))),
                    "w7": _int_or_none(q.get("settimana_pct", q.get("weekly_used_pct"))),
                    "reset_w7": _int_or_none(q.get("reset_settimanale", q.get("weekly_resets_at"))),
                    # 1.3: quando riparte la finestra di 5 ore (il polso mostrava il reset settimanale sotto la
                    # percentuale delle 5 ore, e sembrava sbagliato)
                    "reset_h5": _int_or_none(q.get("reset_cinque_ore", q.get("five_hour_resets_at"))),
                    "stale": bool(q.get("vecchia", q.get("stale"))),
                    # 1.8: personale o di lavoro, senza dover conoscere il nome dell'account
                    "kind": (kinds or {}).get(acc) or None}
        # 1.86 (26/10, grafici 2A e 2B di Utilizzo): la settimana dal rinnovo. w7_points = {start, steps}: start =
        # reset_w7 - 7 giorni; steps = [[ora, pct], ...], l'ora contata da start e la percentuale settimanale all'ultima
        # lettura di quell'ora, una voce solo quando la percentuale cambia (vale fino alla voce dopo). A gradini e non
        # un valore per ora: lo stato vivo sta gia' sopra il tetto, e 168 valori con i null delle ore ferme pesavano.
        # w7_origins = da dove viene w7, in punti (somma = w7): solo a lettura delle trascrizioni finita. Assenti = non
        # si sa
        pts, reset = q.get("settimana_punti"), out[acc]["reset_w7"]
        if reset and isinstance(pts, list) and pts:
            start = reset - W7_S
            hours = {}
            for x in pts:
                if isinstance(x, list) and len(x) == 2 and isinstance(x[0], (int, float)) and start <= x[0] <= reset and _int_or_none(x[1]) is not None:
                    hours[int((x[0] - start) // 3600)] = _int_or_none(x[1])
            steps = []
            for h in sorted(hours):
                if not steps or steps[-1][1] != hours[h]:
                    steps.append([h, hours[h]])
            if steps:
                out[acc]["w7_points"] = {"start": start, "steps": steps}
        o = q.get("settimana_origini")
        if isinstance(o, dict) and o.get("completo"):
            out[acc]["w7_origins"] = {"sessions": o.get("sessioni"), "automations": o.get("automazioni"), "requests": o.get("richieste")}
    return out


DEVICE_KINDS = ("phone", "watch", "tablet", "chromebook", "web")   # 1.39: web = la web app remota in un browser


def kind_of(name):
    """1.32: il tipo di un dispositivo accoppiato prima della 1.32, dal nome se lo dice («watch-pixel5» → watch,
    «Pixel Tablet» → tablet); altrimenti None e l'app mostra un'icona generica."""
    n = str(name or "").lower()
    for word, kind in (("watch", "watch"), ("tablet", "tablet"), ("chromebook", "chromebook"), ("phone", "phone")):
        if word in n:
            return kind
    return None


def _epoch(t):
    return t if isinstance(t, (int, float)) and not isinstance(t, bool) and t > 0 else 0


def build_devices(devices, seen, activity=None):
    """1.32 (04/10, chiesto dall'app, scelto dal maintainer): [{uid, name, kind, seen}], uno per dispositivo accoppiato
    (devices.json, che e' /allowed), nell'ordine di accoppiamento. kind = quello scritto dal dispositivo nel pairing
    (dalla 1.32) o dedotto dal nome, null se non si sa; seen = epoch s dell'ultima lettura (/seen), null se mai.
    1.89 (28/10): activity = device-activity.json {uid: {arrival, cmd}}; seen e' anche l'ultimo arrivo tenuto dal relay
    (vale quando /seen non ce l'ha), cmd_at l'ultimo comando con quel uid, solo se ce n'e' uno."""
    seen = seen if isinstance(seen, dict) else {}
    activity = activity if isinstance(activity, dict) else {}
    rows = [(u, d) for u, d in (devices.items() if isinstance(devices, dict) else []) if isinstance(d, dict)]
    rows.sort(key=lambda x: x[1].get("paired_at") or 0)   # stabile: a parita' l'ordine del file
    out = []
    for u, d in rows:
        k = d.get("kind") if d.get("kind") in DEVICE_KINDS else kind_of(d.get("name"))
        act = activity.get(u) if isinstance(activity.get(u), dict) else {}
        t = max(_epoch(seen.get(u)), _epoch(act.get("arrival")))
        row = {"uid": u, "name": str(d.get("name") or ""), "kind": k, "seen": int(t) if t else None}
        if _epoch(act.get("cmd")):
            row["cmd_at"] = int(act["cmd"])
        out.append(row)
    return out


AT_PC_S = 120


def canon_session(name, rows):
    """23/10/2026 23:42 (supervisor-app: «win:bluey» nello stato, «win-bluey» negli impegni): il registro, talk e la
    guardia chiamano una sessione remota col suo nome vero («win-bluey», quello di launch --host, in
    sessions[].remote_name); lo stato la mostra come «win:bluey» (10/10). Dentro lo stato vale il nome dello stato: un
    nome che combacia con remote_name di una riga viva diventa il suo name, cosi' l'app aggancia su sessions[].name."""
    if not name or not isinstance(name, str):
        return name
    for r in rows or []:
        if r.get("remote_name") == name and r.get("name"):
            return r["name"]
    return name


def build_state(src, now, fit=True):
    src = dict(src, _now=now)   # 1.62: build_session confronta l'attivita' al PC con l'ora della raccolta
    rows_ = src.get("rows") or []
    built = [build_session(r, src) for r in rows_]
    for r, x in zip(rows_, built):   # 1.99 (heads_up): solo quando c'e'
        hu = (src.get("heads_up") or {}).get(r.get("tmux") or "")
        if hu:
            x["heads_up"] = {"text": str(hu["text"])[:300], "seen_at": hu["seen_at"]}
        cl = (src.get("closing") or {}).get(x["name"])   # 1.120: una chiusura armata dall'app, solo quando c'e'
        if cl:
            x["closing"] = {"mode": cl.get("mode"), "at": cl.get("at"), "deadline": cl.get("deadline")}
        # 1.169 (30/11/2026, issue #5): una chiusura armata non riuscita, col motivo, per un'ora; mai insieme a `closing`
        cf = (src.get("close_failed") or {}).get(x["name"])
        if cf and not x.get("closing"):
            x["close_failed"] = {"at": cf.get("at"), "reason": cf.get("reason")}
        # 1.162 (26/11/2026, supervisor-relay-tappe-26-11): le tappe della prova del compito in verifica della sessione;
        # solo quando c'e' (assente = null): una chiave in piu' su ogni sessione faceva scattare il taglio a 8 KB
        sp = (src.get("steps") or {}).get(x["name"])
        if sp:
            x["steps"] = sp
        tc = (src.get("tocca") or {}).get(x["name"])   # 1.111: solo con almeno una voce
        if tc and any(tc.values()):
            x["tocca"] = {k: int(tc.get(k) or 0) for k in ("prove", "decidi", "guarda", "segui")}
    sessions = order_sessions(built)
    # 1.13: last_used = l'ultima trascrizione di quella cartella (epoch s) o null; l'ordine resta per nome
    projects = sorted(({"path": p.get("path", ""), "name": p.get("name", ""), "account": p.get("account", ""),
                        "last_used": p.get("last_used") if isinstance(p.get("last_used"), int) else None}
                       for p in (src.get("projects") or [])), key=lambda p: p["name"])
    night = src.get("night") or {}
    recap = src.get("recap") or {}
    state = {
        "v": V,
        "ts": int(now),
        "host": src.get("host") or "",
        "sessions": sessions,
        "quota": build_quota(src.get("quota"), src.get("account_kinds")),
        "projects": projects,
        "night": {"queued": int(night.get("queued") or 0), "running": night.get("running") or None,
                  "items": night_items(night.get("items")),
                  # 1.49 (09/10): night_add takes «master» (workspace.root_session_name) as well as a project
                  **({"master": True} if night.get("master") else {}),
                  # 1.44 (08/10): l'ultimo rapporto della notte, {date, generated_at}; assente senza rapporti
                  **({"report": src["night_report"]} if src.get("night_report") else {})},
        "recap": {"date": recap.get("date") or "", "items": [{"project": i.get("project", ""), "done": i.get("done", ""), "next": i.get("next", "")} for i in (recap.get("items") or [])]},
        # 1.12: modelli ed effort che il polso puo' chiedere per una sessione; null se il relay non li conosce
        # 1.113: il conto unico di Tocca a te e le chiusure automatiche di oggi; assente con un relay che non lo calcola
        **({"tocca": src["tocca_state"]} if src.get("tocca_state") else {}),
        "choices": src.get("choices") or None,
        # 1.19: il relay sa ricevere «Condividi» (op report con /share); presente = l'app accende il pulsante
        # 1.28: any = ogni formato (non solo immagini): l'app mostra «File» nel menu del «+» solo con questo relay
        # 1.48: parts = il relay ricompone /share/<id>/parts + meta, fino a max_parts_bytes; senza, il nodo unico
        # 1.50: multi = un report porta fino a tanti id in `arg` (virgola) e la sessione riceve un messaggio solo
        "share": {"max_bytes": SHARE_MAX_BYTES, "any": True, "parts": True, "max_parts_bytes": SHARE_PARTS_MAX, "multi": SHARE_MULTI},
        # 1.21: le op di /cmd che questo relay esegue; l'app accende un pulsante solo se la sua op c'e' (Stop = interrupt)
        "ops": list(src.get("ops") or []),
        # 1.25: i comandi slash che il telefono puo' dare (senza «/»); l'app li propone scrivendo «/» nel campo
        "slash": list(src.get("slash") or []),
        # 1.32: i dispositivi accoppiati, per lo schema dei collegamenti dell'app
        "devices": build_devices(src.get("devices"), src.get("seen"), src.get("activity")),
        # 1.37: i compiti del registro che aspettano un ok ({task, title, what, where, deploy, requested_at}), dal
        # piu' vecchio; l'app li approva con l'op approve
        # 1.130: `wid`, l'id della scheda «Ti aspetta» della carta (compito e ora della richiesta)
        "approvals": [dict(a, wid=wid_approval(a.get("task"), a.get("requested_at"))) for a in (src.get("approvals") or [])],
    }
    # 1.176: i preferiti ({path, name, group, open, session, missing, children}); senza preferiti il campo manca.
    # fit_state non li tocca, come feedback: lo stato e' gia' sopra il tetto e un taglio qui scatterebbe sempre
    if src.get("favorites"):
        state["favorites"] = json.loads(json.dumps(src["favorites"]))
    # 1.97: l'ordine unico delle sezioni della home; senza, il campo manca e l'app usa il suo predefinito
    if src.get("home_order"):
        state["home_order"] = list(src["home_order"])
    # 1.99: i due numeri per la home; le liste stanno nelle op prove e decisioni. Senza niente da fare il campo manca
    for k in ("decisions", "prove"):
        if src.get(k) and any(src[k].values()):
            state[k] = dict(src[k])
    # 1.100: la prima raccolta; l'elenco delle sezioni sta nell'op prima_raccolta
    if src.get("prima_raccolta"):
        state["prima_raccolta"] = dict(src["prima_raccolta"])
    # 1.105: le note di observe per plugin ({at, plugins: [{plugin, version, new, pending, security, anonymous, consent,
    # last_sent, top}], notice}); assente senza plugin con observe. fit_state non lo tocca: e' piccolo (call ≤ 60, error
    # ≤ 100, tre errori per plugin), e lo stato vero sta gia' sopra il tetto con le sessioni vive (02/11: 19 KB, progetti
    # gia' a zero), quindi un taglio qui scatterebbe sempre e il telefono non vedrebbe mai gli errori
    if src.get("feedback"):
        state["feedback"] = json.loads(json.dumps(src["feedback"]))
    if src.get("results"):   # 1.106: fit_state non lo taglia, come feedback (al piu' 10 voci)
        state["results"] = json.loads(json.dumps(src["results"]))
    # 1.102: i tre numeri della fase B; le liste stanno nell'op seguiti
    if src.get("seguiti"):
        state["seguiti"] = dict(src["seguiti"])
    # 1.33: le azioni ricorrenti della master (box «Ricorrenti»); senza lista il campo manca e l'app non mostra il box
    if src.get("recurring"):
        state["recurring"] = [dict(x) for x in src["recurring"]][:8]
    # 1.66 (14/10): «Serve te», una lista sola dalla piu' vecchia: le domande aperte, i turni falliti, le sessioni ferme
    # per la quota, i task rossi. {kind: question|turn_failed|quota_limit|task_red, session, ref, title, since}. Per una
    # domanda ref = l'id della domanda e title la sua anteprima. Assente quando non c'e' niente
    # 1.80 (23/10): ogni voce dice come si chiude (`closes`: answer, prompt, check, expires) e, se scade, quando
    # (`expires_at`); «Fatto» dall'app (op attention_done) chiude needs_you, turn_blocking, turn_failed, quota_limit, task_red
    att = [{"kind": "question", "session": s["name"], "ref": s["question"]["id"],
            "title": s["question"].get("what") or s["question"].get("preview") or s["question"]["text"][:200], "since": s["question"]["asked_at"], "closes": "answer",
            **{k: s["question"][k] for k in ("urgent", "expires_at", "unreadable", "covered_by") if s["question"].get(k)}}
           for s in sessions if s.get("question")]
    att += [dict({"kind": "needs_you", "session": s["name"], "ref": s["name"], "title": redact_preview(s["needs_you"]["reason"]), "since": s["needs_you"]["at"],
                  "closes": "check" if s["needs_you"].get("until") else "prompt"},
                 **({"expires_at": s["needs_you"]["expires_at"]} if s["needs_you"].get("expires_at") else {}),
                 **({"urgent": True} if s["needs_you"].get("urgent") else {}))
            for s in sessions if s.get("needs_you")]
    att += [{"kind": "turn_blocking", "session": s["name"], "ref": s["name"], "title": redact_preview(s["turn_blocking"]["text"]), "since": s["turn_blocking"]["at"], "closes": "prompt"}
            for s in sessions if s.get("turn_blocking") and not s.get("needs_you")]
    # 16/11 (supervisor-blocco-permanente-16-11): quota_limit si chiude quando il blocco non c'e' piu' (lo verifica il relay)
    att += [dict(x, session=canon_session(x.get("session"), src.get("rows")), closes="check" if x.get("kind") in ("task_red", "quota_limit") else "prompt")
            for x in (src.get("attention") or [])]
    # 1.130 (07/11): `wid`, l'id dell'attesa (cm-attese) per le domande — question, needs_you, turn_blocking — che
    # l'app apre come scheda «Ti aspetta» (#/attesa/<wid>); assente sulle altre voci
    for x in att:
        i = wid_attention(x)
        if i:
            x["wid"] = i
    if att:
        state["attention"] = sorted(att, key=lambda x: (int(x.get("since") or 0), x.get("session") or ""))
    # 1.83 (24/10): le domande dei server MCP che aspettano il telefono ({id, session, server, message, mode, url |
    # fields, asked_at, expires_at}), dalla piu' vecchia; l'app risponde con l'op elicit. Assente quando non ce ne sono;
    # fit_state non le tocca mai, come la domanda di una sessione
    if src.get("elicitations"):
        state["elicitations"] = [dict(e, session=canon_session(e.get("session"), src.get("rows"))) for e in src["elicitations"]]
    # 1.173 (07/12): i comandi di root chiesti con `supervisor root` (cm-root.py), dal piu' vecchio: in attesa della
    # firma del telefono, in esecuzione, chiusi da meno di 10 minuti. I campi sono quelli del servizio approva-root
    # (protocollo v1, §9: id, sessione, motivo, comando, comando_testo, sfida, creata, scade, consueto, fuori_elenco,
    # avviso) piu' stato, e exit e durata_s a comando finito; sessione col nome dello stato. Assente quando non ce ne
    # sono; fit_state non le tocca mai: la scheda mostra sempre il comando intero
    if src.get("root_requests"):
        state["root"] = [dict(e, sessione=canon_session(e.get("sessione"), src.get("rows"))) for e in src["root_requests"]]
    # 1.189 (28/12/2026, supervisor-root-dispositivo-28-12): il dispositivo che puo' firmare, {id, name, kind, since}, o null se
    # non si sa. L'app mostra la conferma solo li', sugli altri dice dove approvare. fit_state non lo tocca
    if "root_device" in src:
        state["root_device"] = src["root_device"]
    # 1.175 (09/12, supervisor-link-pc-09-12): gli uid dei dispositivi che sono finestre dell'app su questo PC (relay.pc_devices):
    # un'app che trova il suo uid qui apre i link esterni con l'op open_url, nel browser della persona. Assente senza
    if src.get("pc_devices"):
        state["pc_devices"] = [str(u) for u in src["pc_devices"]][:8]
    if src.get("vapid"):   # 1.196: la chiave con cui un browser si iscrive agli avvisi; assente = questo relay non li manda
        state["push"] = {"vapid": src["vapid"]}
    if src.get("notes"):   # 1.198: {cursor, count}, solo con relay.notes_dir; mai titoli o testi. Agli ospiti non arriva
        state["notes"] = src["notes"]
    # 1.64: le cartelle madri ammesse per un progetto nuovo dal telefono (op project_new); assente = relay precedente
    if src.get("project_parents"):
        state["project_parents"] = list(src["project_parents"])
    # 1.75 (21/10, home a tre colonne della web): lo stato dei PC remoti, uno per host di cm-hosts, e le pubblicazioni
    # di oggi (release, push, deploy) dalla piu' recente; liste vuote quando non c'e' niente, assenti con un relay vecchio
    if "hosts_status" in src:
        state["hosts_status"] = [dict(h, sessions=list(h.get("sessions") or [])) for h in (src.get("hosts_status") or [])]
    if src.get("works_all_rev"):   # 1.188: cambia quando cambia la risposta dell'op works_all; assente se non si e' potuta leggere
        state["works_all_rev"] = src["works_all_rev"]
    if src.get("exits"):   # 1.185: a che punto e' ogni uscita dopo un ok; assente quando non esce niente
        state["exits"] = [dict(e, items=[dict(i) for i in e["items"]]) for e in src["exits"]]
    if "published_today" in src:
        state["published_today"] = [dict(x) for x in (src.get("published_today") or [])][:PUBLISHED_MAX]
    # 1.76 (22/10, impegni sempre visibili, P2): gli approvati non compiuti dal registro (`task impegni --json`), fermi
    # prima; [] quando non c'e' niente, assente con un relay vecchio
    if "commitments" in src:
        cms = []
        for x in (src.get("commitments") or [])[:COMMITMENTS_MAX]:
            x = dict(x, session=canon_session(x.get("session"), src.get("rows")))   # 23/10: il nome dello stato, non quello del registro
            if isinstance(x.get("waits"), dict):
                x["waits"] = {k: canon_session(v, src.get("rows")) for k, v in x["waits"].items()}
            cms.append(x)
        state["commitments"] = cms
    # 1.84 (24/10): i suggerimenti della master ({id, kind, key, text, prompt, at, expires_at}, dal piu' recente, al
    # massimo 6) e i token di oggi per sessione ({session, account, tokens, share}, dal piu' grande); [] quando non c'e'
    # niente, assenti con un relay vecchio
    # 1.88 (27/10): la coda — per rank (0 in cima; senza, 5) e poi dalla piu' recente, al massimo 12, con rank e source
    # sempre presenti, options solo sulle scelte, mai il prompt (lo legge il relay dal file quando arriva la risposta)
    if "suggestions" in src:
        state["suggestions"] = [suggestion_of(x) for x in sorted(src.get("suggestions") or [],
                                key=lambda x: (x.get("rank") if isinstance(x.get("rank"), int) else 5, -int(x.get("at") or 0), str(x.get("id"))))][:SUGGESTIONS_MAX]
    # 1.164 (27/11/2026, supervisor-suggest-accettati-27-11): gli esiti dei 7 giorni, i numeri di kpi_suggestions_7d dell'op
    # kpi, in ogni push: la percentuale della home cambia appena si accetta. Assente con un relay vecchio o se la storia
    # dei suggerimenti non si legge; mai tolta da fit_state (sono cinque numeri)
    if isinstance(src.get("suggestions_7d"), dict):
        state["suggestions_7d"] = {k: _count(src["suggestions_7d"].get(k)) for k in SUGGESTIONS_7D_KEYS}
    if "usage_today" in src:
        state["usage_today"] = [dict(x, session=canon_session(x.get("session"), src.get("rows")))
                                for x in sorted(src.get("usage_today") or [], key=lambda x: -int(x.get("tokens") or 0))][:USAGE_MAX]
    # 1.90 (28/10): quanto pesa la macchina — {at, cores, load1, load_per_core, mem_total_mb, mem_available_mb, level,
    # load_level, mem_level, consumers: [{group, count, cpu, rss_mb}], advice: [{id, kind, level, text, action}]}, i rossi
    # prima, al massimo SYSTEM_ADVICE_MAX; action {op, arg, label} o null. Assente con un relay vecchio o se la misura fallisce
    if src.get("system"):
        sy = src["system"]
        state["system"] = dict(sy, consumers=[dict(c) for c in sy.get("consumers") or []],
                               advice=[dict(a, action=dict(a["action"]) if a.get("action") else None) for a in sy.get("advice") or []][:SYSTEM_ADVICE_MAX])
    # 1.95 (29/10): plugin e skill — {checked_at, accounts: [{account, updates: [id]}]}; l'elenco intero e' l'op plugins
    # 1.132 (09/11): i Monitoraggi — {n, watch, at}: quanti, quanti da guardare, l'ora dell'ultimo valore; le schede
    # intere sono l'op monitors (non stanno negli 8 KB). Assente senza monitoraggi o con un relay vecchio
    if src.get("monitors"):
        mo = src["monitors"]
        state["monitors"] = {"n": int(mo.get("n") or 0), "watch": int(mo.get("watch") or 0), "at": mo.get("at")}
    if src.get("plugins"):
        state["plugins"] = {"checked_at": src["plugins"].get("checked_at"),
                            "accounts": [{"account": a["account"], "updates": list(a.get("updates") or [])} for a in src["plugins"].get("accounts") or []]}
    # fit=False: lo stato intero, su cui il relay calcola gli eventi (23/09: gli eventi sullo stato tagliato davano
    # «Session closed» al polso per sessioni vive che fit_state aveva tolto per la dimensione)
    return fit_state(state, int(src.get("state_max_kb") or 8)) if fit else state


def size_of(state):
    return len(json.dumps(state, ensure_ascii=False, separators=(",", ":")).encode())


def cut_at_word(text, n):
    """≤ n caratteri, alla parola intera se possibile, a capo conservati (per `full`)."""
    t = str(text or "")
    if len(t) <= n:
        return t
    cut = t[:n]
    i = max(cut.rfind(" "), cut.rfind("\n"))
    return cut[:i].rstrip(" ,;:\n") if i > n // 2 else cut


def most_recent(projects, n):
    """1.26 (02/10): i progetti da tenere quando lo stato va tagliato: gli n usati piu' di recente (last_used, i null in
    fondo, poi il nome), restituiti nell'ordine per nome del contratto. Prima si tenevano i primi n in ordine alfabetico:
    dal vivo il 02/10, di 98 progetti al telefono ne arrivavano 5, nessuno recente."""
    ranked = sorted(projects, key=lambda p: (p.get("last_used") is None, -(p.get("last_used") or 0), p.get("name") or ""))
    keep = {id(p) for p in ranked[:n]}
    return [p for p in projects if id(p) in keep]


def keep_commitments(state, n):
    """Gli impegni che restano quando fit_state li taglia a n, nell'ordine del registro (fermi prima, poi per
    inattivita'). 24/10 (dal telefono del maintainer: due ok in Lavori invece che nella scheda della loro sessione): il taglio
    teneva i primi n, e cinque compiti in pausa o fermi da giorni spingevano fuori i due che aspettavano un ok,
    cosi' approvalsOf dell'app non trovava la loro sessione. Ora restano prima quelli con un ok in `approvals`, poi gli
    altri; i pausati cadono per primi."""
    cms = state.get("commitments") or []
    if len(cms) <= n:
        return
    asked = {a.get("task") for a in state.get("approvals") or []}
    rank = lambda i: (0 if cms[i].get("task") in asked else 2 if cms[i].get("paused") else 1, i)
    state["commitments"] = [cms[i] for i in sorted(sorted(range(len(cms)), key=rank)[:n])]


def fit_state(state, max_kb=8):
    """Sotto il tetto, togliendo in ordine: le sessioni finite piu' vecchie (restano le KEEP_GONE piu' recenti);
    i progetti oltre i primi dieci; `done` e `next` del recap a RECAP_CUT caratteri, a fine parola; `full` degli
    esiti a 300 caratteri, poi uguale a `short`; le voci del recap dal fondo, ma mai l'ultima; poi tutte le finite,
    i campi facoltativi delle sessioni e i progetti; per ultimi tool_note e il corpo delle domande. MAI una sessione viva (06/10), mai la
    domanda: se non basta, lo stato resta sopra il tetto. 1.7 (14/09, dall'app): le voci del recap cadevano per prime, e con 9 sessioni e
    10 progetti il polso non aveva mai il recap («Ascolta il recap» assente). Prima ancora `full` cadeva per
    primo: con dieci sessioni finite ogni esito era la sola riga corta. Una sessione finita che esce dallo stato
    non genera eventi (events_between ignora le gone sparite e le gone ricomparse)."""
    # 24/10 (supervisor-app: state-1 a 8203 B col suo conto): published_at lo aggiunge _push dopo il taglio, il suo
    # posto si tiene qui
    cap = max_kb * 1024 - PUBLISHED_AT_BYTES
    # 1.173: delle richieste di root si accorcia solo la coda dell'uscita (a ROOT_CODA_CUT battute, poi via, con
    # troncato vero); la richiesta e il suo comando restano sempre interi
    for cut in (ROOT_CODA_CUT, 0):
        if size_of(state) <= cap:
            break
        for x in state.get("root") or []:
            if "coda" in x and len(x["coda"]) > cut:
                x["troncato"] = True
                if cut:
                    x["coda"] = x["coda"][-cut:]
                else:
                    x.pop("coda")

    def fits():
        return size_of(state) <= cap
    if fits():
        return state
    # 1.151 (16/11, supervisor-riall-1-dati-16-11): gli id delle voci chiuse da poco cadono per primi: la firma (rev) che
    # cambia basta all'app per rileggere le attese
    if (state.get("attese") or {}).get("closed"):
        state["attese"].pop("closed", None)
        if fits():
            return state
    # 1.149 (16/11): il consiglio sulle carte (fino a 230 byte l'una) cade subito dopo: la scheda lo legge da `attese`,
    # che non ha tetto; nello stato serve solo agli elenchi
    for a in state.get("approvals") or []:
        a.pop("advice", None)
    if fits():
        return state
    # 1.160 (23/11/2026): il titolo delle voci «card» di attention cade subito dopo: la voce resta (il promemoria, il
    # conto, il wid), il titolo l'app lo legge dalla voce di attese con lo stesso wid
    for x in state.get("attention") or []:
        if x.get("kind") == "card":
            x["title"] = ""
    if fits():
        return state
    # 1.158: le voci dei sottoagenti (fino a ~600 byte a sessione) cadono subito dopo, prima delle sessioni finite e
    # di quelle delle vive: i conti n, running e at restano, l'elenco c'e' con l'op subagents
    for s in sorted(state.get("sessions") or [], key=lambda s: s.get("state") != "gone"):
        sub = s.get("subagents")
        if sub and (sub.get("items") or sub.get("workflows")):
            sub["items"] = []
            sub.pop("workflows", None)
            if fits():
                return state
    gone = sorted((s for s in state["sessions"] if s["state"] == "gone"), key=lambda s: s.get("since") or 0)
    for s in gone[:max(0, len(gone) - KEEP_GONE)]:
        state["sessions"].remove(s)
        if fits():
            return state
    # 1.90: i consigli di system oltre i primi due (i rossi stanno davanti), poi i consumatori: prima delle liste che
    # l'app mostra gia' tagliate, dopo le sessioni finite piu' vecchie
    if state.get("system"):
        state["system"]["advice"] = state["system"]["advice"][:SYSTEM_ADVICE_FIT]
        if fits():
            return state
        state["system"]["consumers"] = []
        if fits():
            return state
    if len(state.get("published_today") or []) > PUBLISHED_FIT:   # 1.75: le piu' recenti restano
        state["published_today"] = state["published_today"][:PUBLISHED_FIT]
        if fits():
            return state
    if len(state.get("commitments") or []) > COMMITMENTS_FIT:   # 1.76; 24/10: prima quelli con un ok da dare
        keep_commitments(state, COMMITMENTS_FIT)
        if fits():
            return state
    # 1.84: le righe piu' piccole di usage_today (l'app le raggruppa comunque in «altre N»), i suggerimenti oltre i tre
    # che l'app mostra, poi l'elenco dei file non committati delle sessioni chiuse (dirty_n resta)
    if len(state.get("usage_today") or []) > USAGE_FIT:
        state["usage_today"] = state["usage_today"][:USAGE_FIT]
        if fits():
            return state
    if len(state.get("suggestions") or []) > SUGGESTIONS_FIT:
        state["suggestions"] = state["suggestions"][:SUGGESTIONS_FIT]
        if fits():
            return state
    for s in state["sessions"]:
        if (s.get("closed") or {}).get("dirty"):
            s["closed"]["dirty"] = []
    if fits():
        return state
    # 1.152 (17/11, supervisor-riall-4-plugin-16-11): esito e watch dell'esito (il tipo resta, e' una parola), dopo le liste e
    # prima di progetti, recap ed esiti interi: la chat li porta nei fields di ogni messaggio
    for s in state.get("sessions") or []:
        for k in ("esito", "watch"):
            (s.get("outcome") or {}).pop(k, None)
    if fits():
        return state
    state["projects"] = most_recent(state["projects"], 10)
    if fits():
        return state
    items = state["recap"]["items"]
    for it in items:
        it["done"], it["next"] = cut_at_word(it.get("done"), RECAP_CUT), cut_at_word(it.get("next"), RECAP_CUT)
    if fits():
        return state
    for n in (300, 0):
        for s in state["sessions"]:
            o = s.get("outcome")
            if o:
                o["full"] = cut_at_word(o["full"], n) if n else o["short"]
                if o.get("preview"):   # 1.60: l'anteprima segue lo stesso taglio
                    o["preview"]["full"] = cut_at_word(o["preview"]["full"], n) if n else o["preview"]["short"]
        if fits():
            return state
    # 23/09: prima di togliere una sessione viva, i campi facoltativi delle sessioni ferme (nulli per contratto quando
    # non si sanno) e i progetti oltre i primi cinque
    for s in state["sessions"]:
        if s.get("state") not in ("busy", "awaiting", "waiting"):
            s["tool_note"], s["next"], s["next_at"] = None, None, None
    if fits():
        return state
    state["projects"] = most_recent(state["projects"], 5)
    if fits():
        return state
    if state.get("published_today"):
        state["published_today"] = state["published_today"][:5]
        if fits():
            return state
    if state.get("commitments"):
        keep_commitments(state, 5)
        if fits():
            return state
    while not fits() and len(items) > 1:
        items.pop()
    if fits():
        return state
    # 06/10/2026 (regola del maintainer delle 10:57: nessuna sessione tolta senza consenso; due sessioni
    # vive sparivano dall'elenco dell'app dopo i campi 1.37-1.39): una sessione VIVA non esce mai dallo stato. Prima
    # tutte le finite, poi i campi facoltativi delle sessioni e i progetti (l'elenco intero c'e' con l'op projects; l'ultima voce del
    # recap resta, regola 1.7); se non basta lo stato resta sopra il tetto, intero.
    for s in [x for x in state["sessions"] if x.get("state") == "gone"]:
        state["sessions"].remove(s)
        if fits():
            return state
    for s in state["sessions"]:
        s["suggestion"], s["goal"] = None, None
        s.pop("heads_up", None)
        if s.get("advice"):
            s["advice"]["reason"] = ""
        o = s.get("outcome")
        if o:
            o["full"] = o["short"]
            if o.get("preview"):
                o["preview"]["full"] = o["preview"]["short"]
    if fits():
        return state
    state["projects"] = []
    if fits():
        return state
    # 28/12/2026 (supervisor-tool-note-tetto-22-12): che cosa sta facendo una sessione al lavoro (120 caratteri) e il corpo di
    # una domanda di permesso (600, finche' e' aperta) cadono per ultimi, e solo se cosi' lo stato rientra. Con piu' sessioni
    # vive e gli impegni, che restano interi, lo stato sta sempre sopra il tetto: toglierli non serviva a niente e
    # sull'app non arrivavano mai
    kept = []
    for s in state["sessions"]:
        for d, k, empty in ((s.get("question") or {}, "body", False), (s, "tool_note", True)):
            if d.get(k):
                kept.append((d, k, d[k]))
                if empty:
                    d[k] = None
                else:
                    d.pop(k)
    if not fits():
        for d, k, v in kept:
            d[k] = v
    return state


# ------------------------------------------------------------------ eventi
def _by_name(state):
    return {s["name"]: s for s in (state or {}).get("sessions", [])}


def _hm(ts):
    return _dt.datetime.fromtimestamp(int(ts)).strftime("%H:%M") if ts else "-"


ROOT_CODA_CUT = 300   # 1.173: la coda di un comando di root finito, quando lo stato non sta nel tetto
ROOT_CLOSED = ("finita", "scaduta", "annullata", "rifiutata", "firma_non_valida", "sconosciuta")   # 1.173, come cm-root.CLOSED


def events_between(prev, cur, now, seq=1, warn_pct=95):
    """Gli eventi dal diff di due stati (forma di events-sample.json): question (domanda nuova), answered
    (domanda sparita), elicitation (1.83: domanda nuova di un server MCP), outcome (esito nuovo o cambiato), gone (sessione sparita o passata a gone), launched
    (sessione nuova non gone), quota (soglia warn_pct attraversata). Torna (eventi, prossimo seq)."""
    out = []
    pv, cv = _by_name(prev), _by_name(cur)
    ts = int(now)
    seen_sug = {x.get("id") for x in prev.get("suggestions") or []} if prev else None

    def add(kind, s, title, body, ref=None):
        nonlocal seq
        out.append({"key": f"{ts}_{seq:03d}", "kind": kind, "session": s["name"] if s else None,
                    "account": s["account"] if s else None, "ts": ts, "title": title, "body": body, "ref": ref,
                    **preview_of(title, body), **({"quiet": True} if s and s.get("at_pc") else {})})   # 1.62
        seq += 1
    # 1.102: un promemoria scattato si notifica una volta; al primo stato niente, non si sa cosa c'era prima
    if seen_sug is not None:
        for x in cur.get("suggestions") or []:
            if x.get("kind") == "reminder" and x.get("id") not in seen_sug:
                add("reminder", None, x.get("text") or "", "", x.get("id"))
    for name, s in cv.items():
        p = pv.get(name)
        if p is None and s["state"] != "gone":
            add("launched", s, f"▶ {name}", s.get("project") or "")
        pq, q = (p or {}).get("question"), s.get("question")
        # 1.181: la stessa domanda si annuncia di nuovo se il conto alla rovescia compare dopo
        if q and (not pq or pq.get("id") != q["id"] or (q.get("urgent") and not pq.get("urgent"))):
            add("question", s, name, q.get("what") or q["text"], q["id"])
            if q.get("urgent"):
                out[-1].pop("quiet", None)
                out[-1]["urgent"] = True
        if pq and not q:
            add("answered", s, name, "", pq.get("id"))
        po, o = (p or {}).get("outcome"), s.get("outcome")
        if o and p is not None and (not po or po.get("at") != o.get("at")):
            add("outcome", s, name, o["short"])
        # 1.68: «ferma per te» e la fine turno bloccante, un evento quando compaiono o cambiano
        if s.get("needs_you") and (p is None or (p.get("needs_you") or {}).get("at") != s["needs_you"]["at"]):
            add("needs_you", s, f"✋ {name}", s["needs_you"]["reason"], name)
            if s["needs_you"].get("urgent"):   # 1.180: mai quieta, neanche con la persona al PC
                out[-1].pop("quiet", None)
                out[-1]["urgent"] = True
        elif s.get("turn_blocking") and p is not None and (p.get("turn_blocking") or {}) != s["turn_blocking"]:
            add("turn_blocking", s, f"✋ {name}", s["turn_blocking"]["text"], name)
        if s["state"] == "gone" and p is not None and p["state"] != "gone":
            add("gone", s, name, "")
    for name, p in pv.items():
        if name not in cv and p["state"] != "gone":
            add("gone", p, name, "")
    # 1.83: una domanda di un server MCP nuova → l'avviso (titolo il server, testo la domanda, ref il suo id)
    old_el = {e.get("id") for e in (prev or {}).get("elicitations") or []}
    for e in (cur or {}).get("elicitations") or []:
        if e.get("id") not in old_el:
            add("elicitation", cv.get(e.get("session")), e.get("server") or "?", e.get("message") or (e.get("url") or ""), e.get("id"))
    # 1.173: una richiesta di root nuova → root_request (titolo la sessione, testo il comando intero, ref l'id), mai
    # quiet: si approva solo dal telefono, anche con la persona al PC; una richiesta che si chiude → root_esito (testo
    # lo stato, e l'exit a comando finito)
    old_root = {e.get("id"): e for e in (prev or {}).get("root") or []}
    for e in (cur or {}).get("root") or []:
        o, st, who = old_root.get(e.get("id")), e.get("stato"), e.get("sessione")
        if o is None and st == "in_attesa":
            add("root_request", cv.get(who), f"🔑 root · {who}", e.get("comando_testo") or "", e.get("id"))
            out[-1].pop("quiet", None)
            if cur.get("root_device"):   # 1.189: chi deve suonare; l'id perche' due dispositivi possono avere lo stesso nome
                out[-1]["root_device"] = {k: cur["root_device"][k] for k in ("id", "name")}
        elif o is not None and st in ROOT_CLOSED and o.get("stato") != st:
            add("root_esito", cv.get(who), f"🔑 root · {who}", st + (f" · exit {e.get('exit')}" if st == "finita" else ""), e.get("id"))
            out[-1].pop("quiet", None)
    for acc, q in (cur or {}).get("quota", {}).items():
        pq = ((prev or {}).get("quota") or {}).get(acc) or {}
        for k, label in (("h5", "5 h"), ("w7", "settimana")):
            v, pvv = q.get(k), pq.get(k)
            if v is not None and v >= warn_pct and (pvv is None or pvv < warn_pct):
                # l'ora del reset della finestra che ha passato la soglia (prima: sempre quello settimanale)
                add("quota", None, f"{v} % {acc}", f"reset {_hm(q.get('reset_h5' if k == 'h5' else 'reset_w7'))}")
                out[-1]["account"] = acc
    return out, seq


def _fallback(fb):
    if not isinstance(fb, dict) or not fb.get("to"):
        return None
    at = fb.get("at")
    return {"from": fb.get("from") or None, "to": str(fb["to"]), "category": fb.get("category") or None,
            "at": int(at) if isinstance(at, (int, float)) and at else None}


# 16/11/2026 (supervisor-modello-win-16-11): il testo di un limite d'uso di Claude Code, per dirlo in chiaro. Le forme
# viste: «You've reached your Fable limit. Run /usage-credits to continue or switch models with /model.» (fino alla
# 2.1.2xx), «You've hit your Fable limit · resets Nov 19, 3am (Europe/Rome). /model to switch models.» (2.1.323, il
# 16/11 su win), «… resets 3:10pm», «resets at 23:10». Il modello comincia con la maiuscola: «your account's rate
# limit», «your limit», «your weekly limit» non sono il limite di un modello.
LIMIT_MODEL_RE = re.compile(r"\b(?:reached|hit) your ([A-Z][\w.\-]*(?: [\w.\-]+){0,2}?) limit\b")
LIMIT_RESET_RE = re.compile(r"\bresets?\s+(?:at\s+|on\s+)?(?:([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(?:at\s+)?)?(\d{1,2})(?::(\d{2}))?"
                            r"\s*([ap]\.?m\.?)?(?:\s*\(([A-Za-z_]+(?:/[A-Za-z0-9_+\-]+){1,2})\))?", re.I)
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def limit_info(text, now=None):
    """Dal testo di un limite: {model, at, month, day, hour, minute, tz}. model None se non e' il limite di un modello
    (la quota delle 5 ore o della settimana); at (epoch) None se il testo non dice quando si rinnova; month e day solo
    se dice il giorno; hour e minute come scritti, nel fuso che il testo dice (tz), altrimenti in quello locale. Senza
    il giorno vale la prossima volta che viene quell'ora; con il giorno, quel giorno di quest'anno (dell'anno dopo se
    sarebbe passato da piu' di sei mesi: «Jan 2» letto a fine dicembre)."""
    import time as _time
    text = " ".join(str(text or "").split())
    m = LIMIT_MODEL_RE.search(text)
    info = {"model": m.group(1).strip() if m else None, "at": None, "month": None, "day": None, "hour": None, "minute": None, "tz": None}
    r = LIMIT_RESET_RE.search(text)
    if not r:
        return info
    mon = (r.group(1) or "")[:3].lower()
    h, mi, ap = int(r.group(3)), int(r.group(4) or 0), (r.group(5) or "").replace(".", "").lower()
    if ap == "pm" and h < 12:
        h += 12
    elif ap == "am" and h == 12:
        h = 0
    if h > 23 or mi > 59 or (r.group(1) and mon not in MONTHS):
        return info
    tz = None
    if r.group(6):
        try:
            from zoneinfo import ZoneInfo
            tz = ZoneInfo(r.group(6))
        except Exception:   # noqa: BLE001 — un fuso che qui non si conosce: l'ora locale
            tz = None
    now = _time.time() if now is None else float(now)
    base = _dt.datetime.fromtimestamp(now, tz) if tz else _dt.datetime.fromtimestamp(now)
    if r.group(1):
        month, day = MONTHS.index(mon) + 1, int(r.group(2))
        try:
            at = base.replace(month=month, day=day, hour=h, minute=mi, second=0, microsecond=0)
            if at.timestamp() < now - 183 * 86400:
                at = at.replace(year=at.year + 1)
        except ValueError:   # il 31/02 e simili
            return info
        info.update(month=month, day=day)
    else:
        at = base.replace(hour=h, minute=mi, second=0, microsecond=0)
        if at.timestamp() <= now:
            at += _dt.timedelta(days=1)
    info.update(at=int(at.timestamp()), hour=h, minute=mi, tz=r.group(6) if tz else None)
    return info


# 16/11/2026 (supervisor-blocco-permanente-16-11): una voce della trascrizione che e' un errore dell'API, la stessa lettura
# di apiError in remote/cm-session.js e di ApiState in remote/cm-remote.ps1. {kind, error, text, at, resets_at,
# limit_type} o None. kind: limit (il limite d'uso: di un modello, della quota, dei crediti), login (serve entrare di
# nuovo), error (il resto: un 5xx, un sovraccarico, un 429 di frequenza, che passano da soli). Dalla 2.1.323 la voce
# porta apiError «usage_limit_reached» e quotaLimits {status rejected, resetsAt, rateLimitType}; le versioni vecchie
# scrivevano il limite di un modello come messaggio <synthetic> («You've reached your Fable limit»), senza
# isApiErrorMessage.
API_LIMIT_CODE = re.compile(r"usage_limit|billing|credit", re.I)
API_LIMIT_TEXT = re.compile(r"You've (?:hit|reached) your|out of (?:extra )?usage|usage credits|usage limit", re.I)
API_LOGIN_CODE = re.compile(r"auth|oauth|login", re.I)
API_LOGIN_TEXT = re.compile(r"/login|not logged in|invalid api key|oauth token|authentication", re.I)


def api_error(d):
    if not isinstance(d, dict) or d.get("type") != "assistant":
        return None
    msg = d.get("message") if isinstance(d.get("message"), dict) else {}
    text = next((str(c["text"]) for c in (msg.get("content") or []) if isinstance(c, dict) and c.get("type") == "text" and c.get("text")), "")
    if not d.get("isApiErrorMessage") and not (msg.get("model") == "<synthetic>" and (API_LIMIT_TEXT.search(text) or API_LOGIN_TEXT.search(text))):
        return None
    code = " ".join(str(x) for x in (d.get("error"), d.get("apiError")) if x)
    q = d.get("quotaLimits") if isinstance(d.get("quotaLimits"), dict) else ((d.get("apiErrorParams") or {}).get("rate_limit_info") or {})
    q = q if isinstance(q, dict) else {}
    if API_LIMIT_CODE.search(code) or q.get("status") == "rejected" or API_LIMIT_TEXT.search(text):
        kind = "limit"
    elif API_LOGIN_CODE.search(code) or API_LOGIN_TEXT.search(text):
        kind = "login"
    else:
        kind = "error"
    resets = q.get("resetsAt")
    return {"kind": kind, "error": str(d.get("error") or d.get("apiError") or "api_error"), "text": text[:300], "at": d.get("timestamp"),
            "resets_at": int(resets) if isinstance(resets, (int, float)) and not isinstance(resets, bool) and resets > 0 else None,
            "limit_type": str(q["rateLimitType"]) if q.get("rateLimitType") else None}


def utc_epoch(ts):
    """L'istante di un timestamp della trascrizione («2026-11-16T16:44:08.054Z», UTC), None se non si legge. epoch()
    legge invece le ore locali del ledger."""
    try:
        t = _dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (t if t.tzinfo else t.replace(tzinfo=_dt.timezone.utc)).timestamp()


# 16/11/2026 (supervisor-riall-1-dati-16-11, contratto 1.151): i conti di «Tocca a te» dalle stesse voci delle attese,
# cosi' il numero sono le righe. label verify → prove, decide e choose → decidi, reply → rispondi.
TOCCA_OF_LABEL = {"verify": "prove", "decide": "decidi", "choose": "decidi", "reply": "rispondi"}


def tocca_of(items):
    """({n, prove, decidi, rispondi}, {sessione: {prove, decidi, rispondi}}) dalle attese; le voci senza sessione contano
    solo nel totale."""
    tot = {"n": 0, "prove": 0, "decidi": 0, "rispondi": 0}
    by = {}
    for a in items or []:
        k = TOCCA_OF_LABEL.get(a.get("label"), "decidi")
        tot["n"] += 1
        tot[k] += 1
        if a.get("session"):
            d = by.setdefault(a["session"], {"prove": 0, "decidi": 0, "rispondi": 0})
            d[k] += 1
    return tot, by


def attese_rev(items):
    """La firma delle attese: cambia quando entra o esce una voce, o ne cambiano il titolo o i tasti. 26/12/2026
    (supervisor-prova-nuova-build-26-12): di una prova anche i numeri, che cambiano con la build mentre l'id resta."""
    sig = [[a.get("id"), a.get("title"), [b.get("label") for b in a.get("actions") or []]] + ([(a.get("answer") or {}).get("arg")] if a.get("kind") == "prova" else [])
           for a in items or []]
    return hashlib.sha1(json.dumps(sig, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:10]
