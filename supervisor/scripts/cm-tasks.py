#!/usr/bin/env python3
"""supervisor task — il registro dei compiti (fase 1, 03/10/2026).

  supervisor task defect-of ID ID_CORRETTO   defect_of: ID corregge un difetto di ID_CORRETTO (come task add --defect-of)
  supervisor task pagella                    per modello e tipo di lavoro, quanti «fatto» hanno poi avuto un difetto, anche per
                                                effort; bug, bugfix e fix contano come fix (correzioni); JSON
  supervisor task add FILE|- [--topic T]     un contratto {schema_version, task}: validato, con i vincoli
                                                pertinenti allegati (stesso progetto, stesso argomento)
  supervisor task list [--state S] [--plan P] [--json]
  supervisor task show ID [--json]
  supervisor task start ID [--session NOME]  in corso (la guardia della corsia chiusa lo cerca)
  supervisor task result ID FILE|-           l'esito che la sessione manda indietro (non e' accettazione):
                                                {"task": ID, "attempt": N, "outcome": "green|red", "reason": "…",
                                                 "proof": {"kind": "check|commit|link", "value": "…"}, "at": EPOCH}
  supervisor task check ID [--json]           riesegue il controllo senza cambiare niente: exit 0 verde, 1 rosso
  supervisor task released ID [--repo OWNER/REPO] [--json]   27/11: la release che porta il compito, per i controlli:
                                                l'id nelle note di tutte le release (gh api a pagine, nessun limite),
                                                il tag della piu' vecchia; exit 0 trovata, 1 no, 2 gh che non risponde.
                                                Al posto di `gh release list --limit N`, cieco dopo N uscite
  supervisor task done ID [--constraint T]   riesegue il controllo: verde = fatto; rosso = un tentativo in
                                                piu', e al terzo «fallito». Exit 0 verde, 1 rosso
  supervisor task wait-ok ID --what W --where D --consiglio T [--consigliata si|no] [--options "A|B" --consigliata N] [--untested T] [--undo si|no|in-parte] [--undo-how T] [--also ID2,ID3] [--files a.png,b.pdf]
  supervisor task wait-ok ID --what W --desc T --option "A|pro e contro|a.png,b.png" --option "B|…" --consiglio T --consigliata N [--where D]   (1.137: la scheda di scelta)
                                                --consiglio T (1.149, obbligatorio): cosa consigli e perche', in una riga (al piu' 200
                                                caratteri). Carta di ok: consigli di approvare; --consigliata no = consigli di non
                                                approvare. Carta di scelta: --consigliata N (o l'etichetta) dice quale opzione; vale
                                                anche «(consigliata)» in fondo a una sola etichetta. Una carta senza consiglio e' rifiutata
  supervisor task advise ID --consiglio T [--option N|--consigliata X]   (1.149: il consiglio su una carta gia' aperta, o lo cambia)
  supervisor task redo ID --by B --reason T       (1.137: «nessuna, rifare»: il giro resta scartato col motivo, la sessione lo sa)
  supervisor task withdraw ID --by B [--reason R]  1.129: la persona chiude la carta senza ok; la richiesta esce
                                                «superata», il compito torna a running (o assigned), sessione e master lo sanno
                                                attende ok; --also (1.99): i compiti a parte previsti dal piano, elencati nella
                                                carta; l'ok della carta arriva a loro citandola, e una regola permanente non la
                                                approva mai; 1.99 (ok informato): --untested cosa non e' provato, --undo se si
                                                torna indietro, --undo-how come; senza, la card dice «non dichiarato»; (corsia chiusa fuori da un piano
                                                approvato); --options (1.81, 23/10): il compito chiede una scelta, da
                                                2 a 4 etichette di 1-24 caratteri: l'app mostra un tasto per opzione e
                                                l'ok arriva con --choice; una regola permanente non sceglie mai
  supervisor task ok [ID…] --by B (--inbox MSG | --pin P) [--choice C] [--prove 72-80,85] [--ko MOTIVO] [--text NOTA]
                                                04/11: la risposta della persona scritta in chat, una volta sola per tutti i
                                                punti (Approva, scelte, Prova, Tutto va / Non va, Tocca a te, orologio): approva
                                                la carta (con --choice se la chiede), segna ok le prove in vigore scritte prima
                                                del messaggio (o quelle di --prove), chiude la pausa per la persona; con tutto
                                                ok il controllo gira (task settle). --ko: la prova (anche gia' ok) o la pausa
                                                non va. Lo stesso controllo della casella di approve; la sessione e la master lo
                                                sanno. Esce senza scrivere se il messaggio puo' valere per voci diverse
  supervisor task approve ID --by B --inbox MSG [--text NOTA] [--what W] [--where D] [--choice C]
                                                da una sessione Claude l'ok a nome di una persona passa cosi': la
                                                sessione che ha ricevuto l'ok (casella sua: supervisor inbox NOME --all)
                                                lo registra per qualunque compito, anche di un'altra sessione (23/10
                                                18:53: «se io scrivo un ok è sempre valido»); vale un messaggio
                                                dell'ultima ora scritto nel suo terminale (origin terminal, dalla
                                                trascrizione) o arrivato dal relay; mai cron o session; un record ancora
                                                unverified si aspetta fino a 15 s, poi «try again» (la sessione riprova).
                                                Una sessione su un altro host non chiama questa CLI: il suo ok lo registra
                                                il giro degli host («Ok della persona: …») o la master citando la sua
                                                casella, solo con un messaggio del relay (01/12)
  supervisor task approve ID --by B --pin P [--text NOTA] [--what W] [--where D] [--choice C]
                                                facoltativo (23/10 17:14): con il PIN della persona (supervisor pin set)
                                                l'ok vale anche da una shell; il PIN non si scrive da nessun'altra parte
  supervisor task unproven [--json]           1.118: i compiti aperti il cui commit e' uscito (pre-release delle ultime 24 ore, web
                                                di oggi) senza una prova registrata; la guardia avvisa la loro sessione
  supervisor task login-check [--json]        1.117: rilegge `claude auth status` di ogni account (loginExpiresAt); gli
                                                account che scadono entro 7 giorni vanno in Tocca a te (voce login, sulla
                                                master); la guardia lo lancia ogni ora, ogni 10 minuti con una voce aperta
  supervisor task tidy [--dry-run] [--json] | --archive | --today   1.113: le voci superate escono da sole da Tocca a te
                                                («superata», mai «confermata»): 1 prova di una build che una pre-release piu'
                                                nuova dello stesso progetto contiene: dal 1.122 passa alla nuova, la pausa resta
                                                («portata avanti»); il compito si chiude superato solo con una sua prova ok sulla
                                                nuova; 2 pausa o richiesta di un compito chiuso;
                                                3 richiesta doppia sullo stesso compito (resta la piu' recente); 4 prova senza
                                                passi da 7 giorni, compito non in corso: in archivio. Le attese di un'azione
                                                della persona non scadono mai da sole
  supervisor task wait-ok ID … --silenzio [3d|48h|AAAA-MM-GG]   1.159 (23/11, silenzio assenso): senza risposta entro la
                                                scadenza (3 giorni senza valore) il compito si chiude da solo, ma solo col suo
                                                controllo verde: motivo «silenzio assenso», mai un ok della persona. Anche
                                                `task prova … --silenzio`. Mai per una scelta fra opzioni ne' per release, push,
                                                deploy, merge, pagamenti, invii a clienti. Per 14 giorni `task add` di un bug sullo
                                                stesso progetto propone --defect-of
  supervisor task silenzio ID [3d|48h|AAAA-MM-GG|off]   mette o toglie la scadenza su cio' che il compito aspetta adesso
                                                (la carta di ok, altrimenti le prove da fare): il tasto dell'app (op silence)
  supervisor task silenzio-check [--json]      chiude le scadute (la guardia, con tidy); rosso = resta aperto, detto una volta
  supervisor task silenzi [--hours 24] [--json]  le chiusure per silenzio assenso (e i rossi) delle ultime ore
  supervisor task auto-close [--hours 6] [--json]   chiude i compiti avviati, non in pausa, aperti da piu' di 6 ore col controllo verde;
                                                se l'esito chiede la prova della persona, solo con una prova ok o la sua conferma
  supervisor task cancel ID
  supervisor task reopen ID --reason R [--by B] [--json]   un compito chiuso per errore (done, failed, cancelled,
                                                superseded) torna aperto: running se e' stato lavorato, altrimenti assigned;
                                                la chiusura esce dalla pagella, un passo col motivo, la sessione lo sa;
                                                le prove ok di prima superate: si richiude da solo con una prova nuova
                                                ok o una conferma nuova della persona
  supervisor task board [--json] [--timeline [--since 6h]]   stati ed esiti dal codice; con --timeline la cronologia
  supervisor task constraint add (--project P | --topic T) TESTO
  supervisor task constraint list [--project P] [--topic T]

Impegni (22/10/2026: un compito nato da un ok resta visibile finche' il suo esito non e' verde):
  supervisor task impegni [--json] [--stalled] [--brief]   gli approvati non compiuti (e chi aspetta un ok), con eta',
                                                ultimo passo, prossimo passo, chi aspetta chi, pausa; --brief per l'hook
  supervisor task step ID "testo" [--next "prossimo passo"] [--by B]   un passo fatto (e il prossimo)
  supervisor task pause ID --reason R [--by B] [--waits person|external|standby] [--recheck 2d|ISO] [--since EPOCH|ISO]
                       [--cause C] [--undo si|no|in-parte] [--undo-how T] [--al-pc|--da-qui]
                       [--prova [--release TAG] [--web VERSIONE]]
                                                1.107: --prova = la persona deve provare qualcosa (con --waits person):
                                                il tag della pre-release e la versione web, se ci sono; l'app la mostra
                                                fra le prove e la chiude con «Tutto va» o «Non va»
                                                con --waits person il motivo dice in parole cosa si chiede alla persona, mai solo «aspetta l'ok»: la card lo mostra
                                                1.99: --cause la stessa causa per piu' compiti (senza, vale il testo della
                                                pausa); --al-pc / --da-qui dove si puo' fare (senza, dalle parole del motivo)
                                                «salvo altre priorita'», visibile, mai in allarme; --waits person = la pausa
  supervisor task resume ID                     aspetta l'utente (waits.on = person), --since = l'inizio vero (contratto 1.77)
                                                --waits external = aspetta fuori (un ticket, un cliente) fino a --recheck,
                                                poi `suggest fill` lo ripropone (1.88); --waits standby = messo da parte
                                                dalla persona: fuori da «Per te» e dalle decisioni, torna con resume (1.163)
  supervisor task standby [ID [--reason R] [--by B] [--off]] [--json]
                                                senza ID i compiti in stand by; con ID lo mette in stand by, --off lo toglie
  supervisor task closed [AAAA-MM-GG] [--json]  i compiti chiusi quel giorno (oggi) con la prova (release, commit, file o
                                                controllo) e i sei giorni prima con un conteggio; exit 3 senza registro
  supervisor task amend ID [--check CMD] [--timeout S] [--outcome TESTO] [--kind K] [--proof P] [--importance alta|media|bassa]
                                                corregge il contratto di un compito aperto (validato di nuovo)
  supervisor task importance [ID | --cwd DIR] [--json]   05/11: quanto pesa il compito (alta, media, bassa),
                                                dichiarata o dedotta; con --cwd quello attivo della cartella piu'
                                                vicina. Lo stesso nel file ~/.claude/supervisor/task-importance.json
  supervisor task short ID "testo" [--by B]     il titolo breve (task.short, 1-28 caratteri, una riga nell'app: contratto
                                                1.79); senza, impegni e closed ne ricavano uno dal titolo (parole intere)
  supervisor task confirm ID --by B (--inbox MSG | --pin P)   la conferma della persona (come task ok); `task
  supervisor task confirmed ID                  confirmed ID` esce 0 se c'e': un controllo valido per un esito install
  supervisor task standing add --by B --inbox MSG --project DIR --kind K
                                                (23/10 20:00, «Quando ci sono aggiornamenti di supervisor, effettuali
                                                direttamente»): un ok permanente della persona per i compiti di DIR
                                                con outcome.kind K; cita un messaggio della persona nella casella di
                                                chi chiama (origin terminal o relay, senza limite d'ora); al wait-ok
                                                il compito coperto si approva da solo citando messaggio e regola
  supervisor task standing list [--json] | remove N   le regole permanenti; la revoca (resta nel registro)
  supervisor task stall-check [--json]          gli impegni fermi da piu' di tasks.stall_hours non ancora avvisati
                                                (task-alerts.json accanto al registro); lo chiama guard run

Fase A del programma del 01/11 (contratto 1.99):
  supervisor task prova ID --build TAG --dove SCHERMATA --fai T --atteso T [--by B] [--files a.png,b.pdf]
                                SCHERMATA con «Portami lì» nell'app: queue, box-aspetta, box-lavoro, box-esiti, lavori, launch, night, search, settings, homeorder, usage, home;
                                le altre si scrivono ma non portano li'. Dal web si puo' dare ok anche a una build Android
                                (il device resta nel registro): una prova che vale solo sul telefono lo dice in --fai
                                                una prova per la persona, scritta da chi fa la release: mai credenziali ne' URL
                                                privati. Una build nuova ritira le prove di prima del compito; stessa build,
                                                dove e fai sostituisce. L'esito nasce solo da un tocco sul dispositivo (op prova)
  supervisor task prove [--json]                le prove da fare per build, quelle che non vanno, e i compiti con tutte le prove
                                                ok e il controllo rosso
  supervisor task settle ID                     tutte le prove ok: riesegue il controllo, verde chiude; rosso resta aperto, lo
                                                dice a sessione e master e non conta tentativi. Altrimenti exit 3, non cambia niente
  supervisor task resettle [--log] [--json]     i compiti con tutte le prove ok e il controllo rosso lo rieseguono, al piu'
                                                ogni 10 minuti ciascuno: verde chiude come settle, rosso non conta tentativi e
                                                non avvisa (la guardia lo lancia ogni 10 minuti; --log scrive in guard.log)
  supervisor task decisioni [--json]            cio' che aspetta la persona per causa: pause, ok, needs-you; le fattibili da qui
                                                prima, poi le piu' pesanti (peso = quanti compiti sblocca)
  supervisor task cause ID [ID...] --cause C [--note FRASE] [--by B]
                                                unisce pause con la stessa causa scritta in parole diverse e dice cosa sbloccano
  supervisor task add FILE|- --defect-of ID     il compito corregge un difetto di ID: il precedente sulle card dell'ok
  supervisor task add FILE|- --follows ID      05/11: il seguito di ID (task.follows): eredita l'ok della persona di ID se
                                                quello e' approvato o chiuso verde («approvato dal seguito di ID»), anche
                                                oltre i 60 minuti; mai una scelta; anche al wait-ok del seguito

Il contratto e' schemas/task-contract.v1.json, condiviso con fable-director (copiato, mai importato). Il
registro e' SQLite in ~/.config/cc-supervisor/tasks.db (CM_TASKS_DB per i test). Nessun «fatto» a giudizio:
solo il controllo rieseguito e verde. Senza registro nessun altro comando di supervisor cambia.
Esito atteso (task.outcome, facoltativo): le parole dell'ok e un kind; il controllo deve toccarlo (OUTCOME_MARKERS),
altrimenti add e done lo rifiutano: un compito non si chiude su un passo intermedio.
"""
import fnmatch
import hashlib
import importlib.util
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCHEMA_PATH = HERE.parent / "schemas" / "task-contract.v1.json"
# 1.115 (04/11/2026): superseded = chiuso perche' una pre-release piu' nuova, provata e chiusa, porta il suo lavoro; mai
# «fatto»: pagella, statistiche e conferme contano solo done
STATES = ("proposed", "assigned", "running", "awaiting_ok", "approved", "done", "failed", "cancelled", "superseded")
OPEN_STATES = ("proposed", "assigned", "running", "awaiting_ok", "approved")
# 1.116 (04/11/2026, la master): una dipendenza e' soddisfatta da done e da superseded (il lavoro e' uscito in una pre-release
# provata e chiusa); pagella e statistiche restano solo su done
DEPS_MET = ("done", "superseded")
PROOF_TAIL = 12
# 22/10/2026 (P1, dalla giornata persa sull'APK del Gantt): per ogni kind di esito, i segni che il controllo deve
# contenere per toccare l'ultimo passo e non uno intermedio; custom non ne ha e vuole `proof`
OUTCOME_MARKERS = {
    # 27/11/2026 (supervisor-check-release-15-27-11): `supervisor task released ID` cerca in tutte le release
    "release": ("gh release", "git tag", "tags/", "releases/", "version", "ls-remote", "api.github.com", "task released"),
    "push": ("origin/", "ls-remote", "@{u}", "merge-base", "rev-list"),
    "merge": ("merge-base", "is-ancestor", "origin/"),
    "install": ("dumpsys", "lastupdatetime", "pm list", "pm path", "versioncode", "task confirmed"),
    "deploy": ("curl", "http://", "https://", "firebase", "wget", "ssh "),
    "custom": (),
}
STALL_HOURS = 2
STEP_RANK = {"state": 0, "approval": 1, "result": 2, "amend": 3, "step": 3, "pause": 4, "commit": 5}
SHORT_MAX = 28   # contratto 1.79: il titolo breve, una riga nell'app


def short_of(task):
    """task.short, o un ripiego dal titolo: parole intere fino a SHORT_MAX, mai «…» (cm-core.short_title)."""
    s = " ".join(str(task.get("short") or "").split())
    return s[:SHORT_MAX] if s else _load("cm-core").short_title(task.get("title") or "", SHORT_MAX)


# ------------------------------------------------------------------ schema
def schema():
    return json.loads(SCHEMA_PATH.read_text())


_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}


def _is(v, t):
    if t == "integer":
        return isinstance(v, int) and not isinstance(v, bool)
    if t == "number":
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    return isinstance(v, _TYPES[t])


def validate(value, node=None, root=None, path="$"):
    """Gli errori (lista di stringhe) di `value` rispetto allo schema: solo le parole chiave che lo schema usa
    (type, const, enum, required, properties, additionalProperties false, items, min/maxLength, minimum,
    maximum, minItems, pattern, $ref locale). Nessuna dipendenza: il plugin gira con python3 nudo."""
    root = root or schema()
    node = root if node is None else node
    if "$ref" in node:
        node = root["$defs"][node["$ref"].rsplit("/", 1)[-1]]
    errs = []
    t = node.get("type")
    if t is not None:
        ts = t if isinstance(t, list) else [t]
        if not any(_is(value, x) for x in ts):
            return [f"{path}: expected {'|'.join(ts)}"]
    if "const" in node and value != node["const"]:
        errs.append(f"{path}: must be {node['const']!r}")
    if "enum" in node and value not in node["enum"]:
        errs.append(f"{path}: one of {', '.join(map(str, node['enum']))}")
    if isinstance(value, str):
        if len(value) < node.get("minLength", 0) or len(value) > node.get("maxLength", 10 ** 9):
            # 03/11 (observe supervisor-857757be): con i limiti, perche' chi scrive sappia di quanto accorciare
            mx = node.get("maxLength")
            errs.append(f"{path}: length out of range ({len(value)}, allowed {node.get('minLength', 0)}-{mx})" if mx is not None
                        else f"{path}: length out of range ({len(value)}, at least {node.get('minLength', 0)})")
        if "pattern" in node and not re.search(node["pattern"], value):
            errs.append(f"{path}: does not match {node['pattern']}")
    if _is(value, "number"):
        if "minimum" in node and value < node["minimum"] or "maximum" in node and value > node["maximum"]:
            errs.append(f"{path}: out of range")
    if isinstance(value, list):
        if len(value) < node.get("minItems", 0):
            errs.append(f"{path}: at least {node['minItems']} item(s)")
        for i, x in enumerate(value):
            errs += validate(x, node.get("items") or {}, root, f"{path}[{i}]")
    if isinstance(value, dict):
        props = node.get("properties") or {}
        for k in node.get("required") or []:
            if k not in value:
                errs.append(f"{path}.{k}: required")
        for k, v in value.items():
            if k in props:
                errs += validate(v, props[k], root, f"{path}.{k}")
            elif node.get("additionalProperties") is False:
                errs.append(f"{path}.{k}: not allowed")
    return errs


def check_syntax_errors(task):
    """31/10: il controllo gira con /bin/sh (shell=True). Provato a mano in bash passava, anche con <(...), e cadeva solo
    a `task done` con «Syntax error»: lo si dice all'ingresso. Solo la sintassi, niente viene eseguito."""
    cmd = str((task.get("check") or {}).get("cmd") or "")
    try:
        p = subprocess.run(["/bin/sh", "-n", "-c", cmd], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return []
    if p.returncode == 0:
        return []
    why = (p.stderr.strip().splitlines() or ["syntax error"])[-1]
    return [f"$.task.check.cmd: the check runs with /bin/sh, which refuses it ({why}); for bash syntax wrap it in bash -c '…'"]


def outcome_errors(task):
    """P1 (22/10): il controllo deve toccare l'esito atteso. [] senza outcome (il compito vale come prima)."""
    oc = task.get("outcome")
    if not oc:
        return []
    kind = oc.get("kind")
    if kind == "custom":
        return [] if str(oc.get("proof") or "").strip() else ["$.task.outcome.proof: required with kind custom"]
    marks = OUTCOME_MARKERS.get(kind) or ()
    cmd = str((task.get("check") or {}).get("cmd") or "").lower()
    if any(m in cmd for m in marks):
        return []
    return [f"$.task.check.cmd: does not touch the outcome (kind {kind}): expected one of " + ", ".join(marks)]


# ------------------------------------------------------------------ registro
def db_path():
    p = os.environ.get("CM_TASKS_DB")
    if p:
        return Path(p)
    c = (os.environ.get("CC_SUPERVISOR_CONFIG") or os.environ.get("TEAM_SUPERVISOR_CONFIG") or os.environ.get("CLAUDE_MASTER_CONFIG"))
    base = Path(c).parent if c else Path.home() / ".config" / "cc-supervisor"
    return base / "tasks.db"


SQL = """
CREATE TABLE IF NOT EXISTS plans (id TEXT PRIMARY KEY, title TEXT, file TEXT, approved_by TEXT, approved_at INTEGER,
    approved_text TEXT, created_at INTEGER);
CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, plan TEXT, project TEXT, session TEXT, title TEXT, lane TEXT,
    state TEXT, contract TEXT, created_at INTEGER, updated_at INTEGER);
CREATE TABLE IF NOT EXISTS results (n INTEGER PRIMARY KEY, task TEXT, attempt INTEGER, outcome TEXT, reason TEXT,
    proof TEXT, perimeter TEXT, at INTEGER, accepted INTEGER);
CREATE TABLE IF NOT EXISTS approvals (n INTEGER PRIMARY KEY, task TEXT, plan TEXT, by_ TEXT, at INTEGER, text TEXT,
    what TEXT, where_ TEXT, options TEXT, choice TEXT);
CREATE TABLE IF NOT EXISTS constraints (n INTEGER PRIMARY KEY, project TEXT, topic TEXT, text TEXT, source TEXT,
    at INTEGER);
CREATE TABLE IF NOT EXISTS steps (n INTEGER PRIMARY KEY, task TEXT, at INTEGER, by_ TEXT, kind TEXT, text TEXT, next TEXT);
CREATE TABLE IF NOT EXISTS pauses (n INTEGER PRIMARY KEY, task TEXT, at INTEGER, by_ TEXT, reason TEXT, resumed_at INTEGER);
CREATE TABLE IF NOT EXISTS standing (n INTEGER PRIMARY KEY, project TEXT, kind TEXT, by_ TEXT, text TEXT, inbox_id TEXT,
    created_at INTEGER, revoked_at INTEGER);
CREATE TABLE IF NOT EXISTS prove (n INTEGER PRIMARY KEY, task TEXT, build TEXT, dove TEXT, fai TEXT, atteso TEXT, at INTEGER, by_ TEXT,
    result TEXT, result_at INTEGER, result_by TEXT, result_text TEXT, superseded_at INTEGER);
CREATE TABLE IF NOT EXISTS defects (task TEXT PRIMARY KEY, defect_of TEXT, at INTEGER);
CREATE TABLE IF NOT EXISTS closures (task TEXT PRIMARY KEY, at INTEGER, model TEXT, effort TEXT, kind TEXT);
CREATE TABLE IF NOT EXISTS tidy (n INTEGER PRIMARY KEY, at INTEGER, task TEXT, kind TEXT, rule INTEGER, text TEXT, build TEXT);
CREATE TABLE IF NOT EXISTS silences (n INTEGER PRIMARY KEY, task TEXT, project TEXT, kind TEXT, ref INTEGER, until INTEGER, at INTEGER,
    outcome TEXT, reason TEXT);
CREATE TABLE IF NOT EXISTS decision_snooze (key TEXT PRIMARY KEY, at INTEGER, by_ TEXT, until INTEGER, refs TEXT, reason TEXT);
CREATE TABLE IF NOT EXISTS cause_notes (key TEXT PRIMARY KEY, note TEXT, at INTEGER, by_ TEXT);
CREATE TABLE IF NOT EXISTS reopens (n INTEGER PRIMARY KEY, task TEXT, at INTEGER, by_ TEXT, was TEXT, why TEXT, approval_n INTEGER);
"""


def connect(create=True):
    p = db_path()
    if not create and not p.exists():
        return None
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(p), timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SQL + WORKS_SQL + REMEASURE_SQL)
    cols = {r[1] for r in con.execute("PRAGMA table_info(pauses)")}   # 1.77 (22/10): una pausa che aspetta la persona, dall'inizio vero
    if "waits" not in cols:
        con.execute("ALTER TABLE pauses ADD COLUMN waits TEXT")
        con.execute("ALTER TABLE pauses ADD COLUMN since INTEGER")
        con.commit()
    if "recheck" not in cols:   # 1.88 (27/10): un'attesa esterna e quando ricontrollarla
        con.execute("ALTER TABLE pauses ADD COLUMN recheck INTEGER")
        con.commit()
    if "cause" not in cols:   # 1.99 (01/11): la causa comune, se si torna indietro, dove si puo' fare
        for c in ("cause", "undo", "undo_how", "at_pc"):
            con.execute(f"ALTER TABLE pauses ADD COLUMN {c} TEXT")
        con.commit()
    if "prova" not in cols:   # 1.107 (03/11): la pausa aspetta una prova della persona: {release, web} in JSON
        con.execute("ALTER TABLE pauses ADD COLUMN prova TEXT")
        con.commit()
    cols = {r[1] for r in con.execute("PRAGMA table_info(approvals)")}   # 1.81 (23/10): le opzioni di una scelta e quella presa
    if "options" not in cols:
        con.execute("ALTER TABLE approvals ADD COLUMN options TEXT")
        con.execute("ALTER TABLE approvals ADD COLUMN choice TEXT")
        con.commit()
    if "untested" not in cols:   # 1.99 (01/11, ok informato)
        for c in ("untested", "undo", "undo_how"):
            con.execute(f"ALTER TABLE approvals ADD COLUMN {c} TEXT")
        con.commit()
    if "also" not in cols:   # 1.99 (01/11, compito dal piano)
        con.execute("ALTER TABLE approvals ADD COLUMN also TEXT")
        con.commit()
    if "files" not in cols:   # 1.137 (12/11): i file da guardare per decidere
        con.execute("ALTER TABLE approvals ADD COLUMN files TEXT")
        con.commit()
    if "detail" not in cols:   # 1.137: la scheda di scelta (descrizione, opzioni con riga e file) e come si e' chiuso il giro
        for c in ("detail", "closed_by", "closed_kind", "closed_reason"):
            con.execute(f"ALTER TABLE approvals ADD COLUMN {c} TEXT")
        con.execute("ALTER TABLE approvals ADD COLUMN closed_at INTEGER")
        con.commit()
    if "advice" not in cols:   # 1.149 (16/11): il consiglio della sessione sulla carta, {text, option, approve}
        con.execute("ALTER TABLE approvals ADD COLUMN advice TEXT")
        con.commit()
    if "silence_until" not in cols:   # 1.159 (23/11): silenzio assenso, la scadenza della carta
        con.execute("ALTER TABLE approvals ADD COLUMN silence_until INTEGER")
        con.commit()
    if "urgent" not in cols:   # 1.193 (28/12): la scheda urgente, {reason, meanwhile, at}
        con.execute("ALTER TABLE approvals ADD COLUMN urgent TEXT")
        con.commit()
    if "silence_until" not in {r[1] for r in con.execute("PRAGMA table_info(prove)")}:   # 1.159: e quella di una prova
        con.execute("ALTER TABLE prove ADD COLUMN silence_until INTEGER")
        con.commit()
    if "files" not in {r[1] for r in con.execute("PRAGMA table_info(prove)")}:   # 1.137: e quelli di una prova
        con.execute("ALTER TABLE prove ADD COLUMN files TEXT")
        con.commit()
    if "root" not in {r[1] for r in con.execute("PRAGMA table_info(prove)")}:   # 26/12: la prima riga della stessa prova (prova_root)
        con.execute("ALTER TABLE prove ADD COLUMN root INTEGER")
        con.commit()
    if "build" not in {r[1] for r in con.execute("PRAGMA table_info(tidy)")}:   # 1.115 (04/11): la pre-release della regola 1
        con.execute("ALTER TABLE tidy ADD COLUMN build TEXT")
        for r in con.execute("SELECT n, text FROM tidy WHERE rule=1").fetchall():   # le righe di prima: dal testo, it o en
            m = _TIDY_NEWER_RE.search(r["text"] or "")
            if m:
                con.execute("UPDATE tidy SET build=? WHERE n=?", (m.group(1), r["n"]))
        con.commit()
    return con


def now():
    """L'ora, in secondi. Con CM_TODAY (YYYY-MM-DD, solo nei test) tenuta dentro quel giorno, come cm-avvisi.within_today: un
    test che ha fissato il giorno e poi chiude un compito (task done) dopo la mezzanotte trova la chiusura nel suo giorno, e il
    recap di CM_TODAY la conta (24/11/2026, supervisor-test-chiusi-24-11)."""
    t = int(time.time())
    d = os.environ.get("CM_TODAY")
    if not d:
        return t
    import datetime as dt
    d = dt.date.fromisoformat(d)
    a = int(time.mktime(d.timetuple()))
    return min(max(t, a), int(time.mktime((d + dt.timedelta(days=1)).timetuple())) - 1)


def get_task(con, tid):
    r = con.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
    if not r:
        sys.exit(f"task: no task {tid}")
    return r


# 26/12/2026 (supervisor-scelta-con-immagini-26-12): il compito minimo sotto una scelta di `supervisor scelta`. Nasce e
# finisce con la scheda, non e' lavoro: fuori dai chiusi, dai conti e dall'importanza della cartella
QUICK_TYPE = "scelta-rapida"
NOT_QUICK_SQL = f"contract NOT LIKE '%\"type\": \"{QUICK_TYPE}\"%'"


def is_quick(row):
    return json.loads(row["contract"])["task"].get("type") == QUICK_TYPE


def request_files(con, tid):
    """I file della scheda aperta del compito, di tutti i suoi giri: la persona li ha davanti tutti."""
    return [f for g in (card_of(con, tid) or {}).get("rounds") or [] for f in g["files"] or []]


def request_seen(row, files, kind):
    """La persona ha risposto a una richiesta: le consegne con le stesse immagini risultano viste (26/12/2026, le stesse
    immagini in Per te e in Risultati, ognuna col suo «Visto»). Senza file dichiarati l'app mostra quelli del messaggio
    che ha posto la domanda: li cerca un processo a parte, solo se c'e' una consegna non vista. Mai un errore da qui."""
    try:
        RS = _load("cm-results")
        if files:
            RS.seen_paths([f["path"] for f in files])
        elif RS.unseen_by_session():
            sess = row["session"] or (_contract_task(row).get("where") or {}).get("session") or ""
            subprocess.Popen([sys.executable, str(HERE / "cm-results.py"), "answered", kind, row["id"], sess, str(now())],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except Exception:   # noqa: BLE001 — un segno di visto in meno, mai una risposta persa
        pass


def set_state(con, tid, state):
    con.execute("UPDATE tasks SET state=?, updated_at=? WHERE id=?", (state, now(), tid))


def constraints_for(con, project, topic):
    rows = con.execute("SELECT text FROM constraints WHERE (project IS NOT NULL AND project=?) OR (topic IS NOT NULL AND topic=?) "
                       "ORDER BY n", (project, topic or "")).fetchall()
    return [r["text"] for r in rows]


def _live_tmux():
    try:
        r = subprocess.run(["tmux"] + os.environ.get("CM_TMUX_ARGS", "").split() + ["list-sessions", "-F", "#{session_name}"],
                           capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return set()
    return set(r.stdout.split()) if r.returncode == 0 else set()


def tmux_session(name):
    """Il nome tmux di una sessione scritta col nome breve. `supervisor sessions` mostra il nome senza il prefisso
    dell'account («bottega-esempio-it» per «pix-bottega-esempio-it»): il 02/11 una sessione l'ha
    copiato nel contratto, e talk, casella e ok la cercavano con un nome che non c'e' (talk: «is not running»). Si
    corregge solo se il nome non e' una sessione viva e una sola viva e' prefisso+nome; altrimenti resta com'e'."""
    if not name:
        return name
    live = _live_tmux()
    if name in live:
        return name
    pfx = [a.get("tmux_prefix") for a in ((_cfg()[1] or {}).get("accounts") or {}).values() if a.get("tmux_prefix")]
    hits = [p + name for p in pfx if not name.startswith(p) and p + name in live]
    return hits[0] if len(hits) == 1 else name


def _names(session):
    """Un nome di sessione, o piu' nomi della stessa (il nome nell'app e quello tmux), come insieme; None resta None (tutte)."""
    if session is None:
        return None
    return {session} if isinstance(session, str) else {n for n in session if n}


def session_matches(stored, names, live=None):
    """Il compito, scritto per la sessione `stored`, e' di una di queste? 02/12/2026 (sup-scheda-aperta-in-sessione-02-12): anche
    col nome breve senza il prefisso dell'account («cliente-com» per «pix-cliente-com»), quando nessuna sessione viva
    ha quel nome breve. `task add` lo corregge solo se la sessione e' viva in quel momento (tmux_session): un compito scritto
    prima del lancio restava senza la sua sessione, e la sessione senza le sue schede. `live` e' una lista vuota da passare
    fra le chiamate di una stessa lettura: le sessioni vive si chiedono a tmux una volta sola, e solo se serve."""
    if not stored or not names:
        return False
    if stored in names:
        return True
    pfx = [a.get("tmux_prefix") for a in ((_cfg()[1] or {}).get("accounts") or {}).values() if a.get("tmux_prefix")]
    if not any(n.startswith(p) and n[len(p):] == stored for n in names for p in pfx):
        return False
    live = [] if live is None else live
    if not live:
        live.append(_live_tmux())
    return stored not in live[0]


def add(con, contract, topic=None):
    """(id, errori). Il contratto entra solo se valido; i vincoli pertinenti si aggiungono a task.constraints."""
    contract, area, errs = area_lift(contract)   # 1.184: l'area sta fuori dallo schema condiviso
    errs = validate(contract) + errs
    if not errs:
        errs = outcome_errors(contract["task"])   # P1: un controllo che non tocca l'esito non entra
    if not errs:
        errs = check_syntax_errors(contract["task"])
    if errs:
        return None, errs
    t = contract["task"]
    t["where"]["session"] = tmux_session(t["where"]["session"])
    if con.execute("SELECT 1 FROM tasks WHERE id=?", (t["id"],)).fetchone():
        return None, [f"$.task.id: {t['id']} already in the registry"]
    area, err = area_check(con, t["where"]["session"], area)
    if err:
        return None, [f"$.task.area: {err}"]
    have = list(t.get("constraints") or [])
    t["constraints"] = have + [c for c in constraints_for(con, t["where"]["project"], topic) if c not in have]
    if not t["constraints"]:
        t.pop("constraints")
    state = "assigned" if t["where"]["session"] else "proposed"
    con.execute("INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?,?,?)",
                (t["id"], t["plan"], t["where"]["project"], t["where"]["session"], t["title"], t["lane"], state,
                 json.dumps(contract, ensure_ascii=False), now(), now()))
    if area:
        _meta(con, t["id"], area=area)
    con.commit()
    return t["id"], []


def attempts(con, tid):
    return con.execute("SELECT COUNT(*) FROM results WHERE task=? AND accepted IS NOT NULL", (tid,)).fetchone()[0]


def check_env():
    """L'ambiente del controllo: quello di chi lo lancia, con ~/.local/bin e /usr/local/bin nel PATH. Dal cron, dal
    demone del relay e dagli hook il PATH e' /usr/bin:/bin e `supervisor`, `claude`, `gh` non si trovano: un controllo
    giusto usciva 127 e il compito restava rosso (02/11, aggirato col percorso intero; stessa regola di cm-lib.sh, T81)."""
    env = dict(os.environ)
    have = env.get("PATH", "").split(":")
    add = [d for d in (os.path.expanduser("~/.local/bin"), "/usr/local/bin") if d not in have]
    env["PATH"] = ":".join(add + [d for d in have if d])
    return env


def run_check(task):
    """(rc, coda dell'uscita): il controllo del contratto, nella sua cartella e col suo timeout."""
    with check_mark(task):   # 1.188: finche' gira, il lavoro e' «in verifica»
        return _run_check(task)


def _run_check(task):
    chk = task["check"]
    cwd = chk.get("cwd") or task["where"]["project"]
    # 06/11/2026 (supervisor-settle-in-fila-06-11): il controllo in un gruppo di processi suo, e allo scadere si ferma il
    # gruppo intero. subprocess.run(shell=True, timeout) uccideva solo la shell: un `git fetch` figlio appeso teneva aperta
    # la pipe e il controllo non tornava mai (08:57, otto compiti senza esito dopo un ok in blocco)
    try:
        p = subprocess.Popen(chk["cmd"], shell=True, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             env=check_env(), start_new_session=True)
    except OSError as e:
        return 127, str(e)
    try:
        so, se = p.communicate(timeout=chk["timeout_s"])
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, 9)
        except OSError:
            pass
        try:
            p.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            pass   # un figlio uscito dal gruppo con la pipe aperta: non si aspetta oltre
        return 124, f"timeout after {chk['timeout_s']} s"
    out = (so + se).rstrip().splitlines()
    return p.returncode, "\n".join(out[-PROOF_TAIL:])


def plain_runtime(rt):
    """Dal vivo, 02/11: `model` e' {id, label}, `effort` una stringa o a sua volta un oggetto; nel registro vanno gli id."""
    def one(v):
        v = v.get("id") if isinstance(v, dict) else v
        return str(v) if v else None
    return one(rt.get("model")), one(rt.get("effort"))


def closing_runtime(session):
    """(modello, effort) della sessione del compito, dalla sua trascrizione; (None, None) se non si sa: mai dedotto."""
    if not session:
        return None, None
    try:
        out = subprocess.run([str(Path(__file__).resolve().parent / "supervisor"), "sessions", "--json"], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL).stdout
        row = next((r for r in json.loads(out) if r.get("name") == session or r.get("tmux") == session), None)
        if not row:
            return None, None
        rt = _load("cm-core").session_runtime(row) or {}
        return plain_runtime(rt)
    except Exception:   # noqa: BLE001 — un extra: mai far fallire la chiusura
        return None, None


PAGELLA_MIN = 10   # sotto i 10 casi niente numeri
# 28/11/2026 (supervisor-pagella-effort-28-11, la persona: «Unisci bug, bugfix e correzioni»): lo stesso lavoro con tre
# etichette, al conto «fix» (l'app la chiama «correzioni»); nel registro i tipi restano come sono stati scritti
PAGELLA_KIND = {"bug": "fix", "bugfix": "fix"}
EFFORT_ORDER = ("low", "medium", "high", "xhigh", "max")


def _pagella_cell(n, defects):
    ok = n >= PAGELLA_MIN
    return {"n": n, "enough": ok, "defects": defects if ok else None, "rate": round(defects / n, 3) if ok else None}


def _effort_rank(e):
    return (e is None, EFFORT_ORDER.index(e) if e in EFFORT_ORDER else len(EFFORT_ORDER), e or "")


def pagella(con):
    """1.103: per modello e tipo di lavoro, quanti «fatto» hanno poi avuto un difetto (un legame defect_of vero). Sotto i 10
    casi `defects` e `rate` sono null. `advice`: solo con una differenza vera sullo stesso tipo, due proporzioni a z >= 1.96.
    1.167: bug e bugfix contano come fix; `by_effort`, per riga, [{effort, n, enough, defects, rate}] nell'ordine di
    EFFORT_ORDER, poi gli altri nomi, poi null (effort non noto), con la stessa soglia dei 10 casi."""
    cells = {}
    for r in con.execute("SELECT c.task, c.model, c.kind, c.effort FROM closures c JOIN tasks t ON t.id=c.task WHERE t.state='done' AND c.model IS NOT NULL"):
        kind = r["kind"] or "?"
        x = cells.setdefault((r["model"], PAGELLA_KIND.get(kind, kind)), {"n": 0, "defects": 0, "efforts": {}, "by": {}})
        bad = 1 if con.execute("SELECT 1 FROM defects WHERE defect_of=?", (r["task"],)).fetchone() else 0
        x["n"] += 1
        x["defects"] += bad
        if r["effort"]:
            x["efforts"][r["effort"]] = x["efforts"].get(r["effort"], 0) + 1
        e = x["by"].setdefault(r["effort"] or None, [0, 0])
        e[0] += 1
        e[1] += bad
    rows = []
    for (model, kind), x in sorted(cells.items(), key=lambda kv: (-kv[1]["n"], kv[0])):
        rows.append(dict({"model": model, "kind": kind}, **_pagella_cell(x["n"], x["defects"]), efforts=x["efforts"],
                         by_effort=[dict({"effort": e}, **_pagella_cell(*x["by"][e])) for e in sorted(x["by"], key=_effort_rank)]))
    advice = []
    enough = [r for r in rows if r["enough"]]
    for a in enough:
        for b in enough:
            if a["kind"] != b["kind"] or a["rate"] >= b["rate"]:
                continue
            p = (a["defects"] + b["defects"]) / (a["n"] + b["n"])
            se = (p * (1 - p) * (1 / a["n"] + 1 / b["n"])) ** 0.5
            if se and (b["rate"] - a["rate"]) / se >= 1.96:
                advice.append({"kind": a["kind"], "better": a["model"], "worse": b["model"], "rate_better": a["rate"], "rate_worse": b["rate"]})
    first = con.execute("SELECT MIN(at) a FROM closures").fetchone()["a"]
    unknown = con.execute("SELECT COUNT(*) c FROM closures WHERE model IS NULL").fetchone()["c"]
    return {"since": first, "min": PAGELLA_MIN, "rows": rows, "advice": advice, "unknown_model": unknown}


def done(con, tid, constraint=None, checked=None):
    """Accettazione dal codice: riesegue il controllo (`checked` = il suo esito appena preso, per non rifarlo). (verde, result)."""
    row = get_task(con, tid)
    if row["state"] not in OPEN_STATES:
        sys.exit(f"task {tid}: already {row['state']}")
    task = json.loads(row["contract"])["task"]
    oe = outcome_errors(task)
    if oe:   # P1: entrato prima della regola o cambiato: niente done su un passo intermedio (task amend lo corregge)
        print("\n".join(oe), file=sys.stderr)
        sys.exit(3)
    rc, tail = checked or run_check(task)
    n = attempts(con, tid) + 1
    green = rc == 0
    card = open_card(con, tid) if green else None   # prima di set_state: dopo il compito non e' piu' awaiting_ok
    # 06/11/2026 (supervisor-settle-in-fila-06-11): modello ed effort prima di scrivere. Letti dopo l'INSERT, la scrittura
    # restava aperta per tutto `sessions --json` (fino a 20 s) e gli altri settle dell'ok in blocco morivano su «database
    # is locked» senza esito
    model, effort = closing_runtime(row["session"]) if green else (None, None)
    last = (tail.splitlines() or [""])[-1][:300]
    res = {"task": tid, "attempt": min(n, 3), "outcome": "green" if green else "red",
           "reason": "check green" if green else f"check exit {rc}: {last or 'no output'}",
           "proof": {"kind": "check", "value": f"$ {task['check']['cmd']}\n{tail}\n(exit {rc})", "rc": rc}, "at": now()}
    con.execute("INSERT INTO results (task, attempt, outcome, reason, proof, perimeter, at, accepted) VALUES (?,?,?,?,?,?,?,1)",
                (tid, res["attempt"], res["outcome"], res["reason"], json.dumps(res["proof"], ensure_ascii=False), None, res["at"]))
    if green:
        set_state(con, tid, "done")   # 1.103: la pagella parte da qui (closures), all'indietro solo dove il legame e' certo
        con.execute("INSERT OR REPLACE INTO closures (task, at, model, effort, kind) VALUES (?,?,?,?,?)", (tid, res["at"], model, effort, task.get("type")))
        if card is not None:
            # 24/11/2026 (supervisor-autoclose-carta-24-11): `task done` a mano su un compito con la carta aperta. Prima la carta restava orfana
            # (closed_at nullo, fuori dalla coda e da `task decisioni`): ora si chiude col motivo, il registro lo dice e chi
            # ha chiuso lo legge. auto-close non arriva qui: salta i compiti con una carta aperta
            kind = M("tasks.done_card_choice") if card["options"] else M("tasks.done_card_ok")
            why = M("tasks.done_card_closed", kind=kind)
            con.execute("UPDATE approvals SET closed_at=?, closed_by=?, closed_kind='closed', closed_reason=? WHERE n=?",
                        (res["at"], "task done", why, card["n"]))
            con.execute("INSERT INTO steps (task, at, by_, kind, text, next) VALUES (?,?,NULL,'step',?,NULL)", (tid, res["at"], why[:500]))
            res["card_closed"] = card["n"]
            print(M("tasks.done_card_warn", task=tid, kind=kind, n=card["n"], what=card["what"] or ""), file=sys.stderr)
    elif n >= task["attempts_max"]:
        set_state(con, tid, "failed")
    if constraint or (not green and n >= task["attempts_max"]):
        con.execute("INSERT INTO constraints (project, topic, text, source, at) VALUES (?,?,?,?,?)",
                    (task["where"]["project"], None, constraint or f"{task['title']}: {res['reason']}", tid, now()))
    con.commit()
    return green, res


def record_result(con, tid, result):
    """L'esito mandato dalla sessione: registrato, mai accettazione (accepted NULL); lo stato non cambia."""
    get_task(con, tid)
    errs = validate(result, {"$ref": "#/$defs/result"})
    if errs:
        return errs
    if result["task"] != tid:
        return [f"$.task: {result['task']} is not {tid}"]
    con.execute("INSERT INTO results (task, attempt, outcome, reason, proof, perimeter, at, accepted) VALUES (?,?,?,?,?,?,?,NULL)",
                (tid, result["attempt"], result["outcome"], result["reason"], json.dumps(result["proof"], ensure_ascii=False),
                 json.dumps(result.get("perimeter")) if result.get("perimeter") else None, result["at"]))
    con.commit()
    return []


OPTIONS_MAX, OPTION_LEN = 4, 24   # 1.81 (23/10): le opzioni di una scelta, un tasto ciascuna nell'app


def parse_options(s):
    """1.81 (23/10/2026, supervisor-app «scelte con tasti»): «A|B» → ["A", "B"]: da 2 a 4 etichette distinte di 1-24
    caratteri, senza «|» ne' a capo. L'app mostra un tasto per etichetta al posto di «Approva»."""
    opts = [" ".join(o.split()) for o in str(s or "").split("|")]
    if not 2 <= len(opts) <= OPTIONS_MAX or any(not o or len(o) > OPTION_LEN for o in opts) or len(set(opts)) != len(opts):
        sys.exit(f"task wait-ok --options: 2 to {OPTIONS_MAX} distinct labels of 1-{OPTION_LEN} characters separated by «|», e.g. \"Strada A|Strada B\"")
    return opts


def parse_option_cards(raws, project):
    """1.137 (12/11, la scheda di scelta approvata dal maintainer alle 15:10): --option «Etichetta|riga di pro e contro|a.png,b.png»,
    da 2 a OPTIONS_MAX. Torna (etichette, [{label, description, files}]); la riga e i file sono facoltativi."""
    labels, cards = [], []
    for raw in raws:
        parts = str(raw).split("|")
        if len(parts) > 3:
            sys.exit("task wait-ok --option: «label|one line of pros and cons|file1,file2» (the line and the files are optional)")
        label = " ".join(parts[0].split())
        line = " ".join(parts[1].split()) if len(parts) > 1 else ""
        if len(line) > INFO_MAX:
            sys.exit(f"task wait-ok --option {label}: the line over {INFO_MAX} characters")
        files = parse_files(parts[2], project, "wait-ok --option") if len(parts) > 2 and parts[2].strip() else None
        labels.append(label)
        cards.append({"label": label, "description": line or None, "files": files})
    parse_options("|".join(labels))   # stesse regole di --options: 2-4 etichette distinte di 1-24 caratteri
    return labels, cards


DESC_MAX = 1500
ARCHIVE_DAYS = 180
ADVICE_MAX = 200   # 1.149: il consiglio e' una riga
REC_MARK = re.compile(r"\s*\((?:recommended|consigliat[ao])\)\s*$", re.I)   # come cm-relay-state.RECOMMENDED
ADVICE_HOW = ('--consiglio "what you advise and why, in one line" — on an ok card you advise to approve (--consigliata no: you advise '
              'not to); on a choice card add --consigliata N, the number or the label of the option you advise')
ADVICE_YES, ADVICE_NO = ("si", "sì", "yes", "y", "ok", "approva", "approve"), ("no", "n", "non-approvare", "reject")


def parse_advice(text, pick, opts, verb="wait-ok"):
    """1.149 (16/11/2026, supervisor-consiglio-carte-16-11; la persona alle 10:24 e alle 10:29: «vorrei che aggiungessi ad ogni
    decisione da prendere in ti aspetta il tuo suggerimento con consigliato» e «una breve motivazione del consiglio»). Il
    consiglio di chi chiede, {text, option, approve}: `text` la motivazione in una riga; per una scelta `option` e'
    l'etichetta consigliata (da --consigliata N o etichetta, altrimenti l'unica etichetta con «(consigliata)»); per un ok
    `approve` e' true, o false con --consigliata no. Esce col motivo e con come scriverlo: una carta senza consiglio non nasce."""
    t = " ".join(str(text or "").split())
    if not t:
        sys.exit(f"task {verb}: every card carries your advice. Add {ADVICE_HOW}")
    if len(t) > ADVICE_MAX:
        sys.exit(f"task {verb} --consiglio: at most {ADVICE_MAX} characters, one line (it has {len(t)})")
    p = " ".join(str(pick).split()) if pick is not None else None
    if opts:
        marked = [o for o in opts if REC_MARK.search(o)]
        if p is None:
            if len(marked) != 1:
                sys.exit(f"task {verb}: a choice card says which option you advise. Add --consigliata N (1-{len(opts)}) or the option's label")
            label = marked[0]
        elif p.isdigit() and 1 <= int(p) <= len(opts):
            label = opts[int(p) - 1]
        else:
            label = next((o for o in opts if o == p or REC_MARK.sub("", o) == p), None)
            if label is None:
                sys.exit(f"task {verb} --consigliata: «{p[:40]}» is not one of the options: a number 1-{len(opts)} or one of {' | '.join(opts)}")
        return {"text": t, "option": label, "approve": None}
    if p is None or p.lower() in ADVICE_YES:
        return {"text": t, "option": None, "approve": True}
    if p.lower() in ADVICE_NO:
        return {"text": t, "option": None, "approve": False}
    sys.exit(f"task {verb} --consigliata: on an ok card it is si or no (you advise to approve, or not to), not «{p[:40]}»")


def advice_of(raw):
    """Il consiglio salvato in una richiesta, o None (le carte nate prima della 1.149)."""
    try:
        a = json.loads(raw) if raw else None
    except ValueError:
        return None
    return a if isinstance(a, dict) and a.get("text") else None


def open_card(con, tid):
    """24/11/2026 (supervisor-autoclose-carta-24-11): la carta (richiesta di ok o di scelta) che aspetta ancora la persona, o None: il compito
    in awaiting_ok e la sua ultima richiesta senza risposta ne' chiusura, lo stato «open» di rounds_of. Il 24/11 alle 16:57
    auto-close ha chiuso app-indicatore-attivita-24-11 con la scelta 1899 ancora aperta: il controllo guardava solo i
    mockup, e la carta e' sparita da `task decisioni` e dagli impegni."""
    st = con.execute("SELECT state FROM tasks WHERE id=?", (tid,)).fetchone()
    if not st or st["state"] != "awaiting_ok":
        return None
    r = con.execute("SELECT * FROM approvals WHERE task=? AND by_ IS NULL ORDER BY n DESC LIMIT 1", (tid,)).fetchone()
    if not r or r["closed_kind"]:
        return None
    ans = con.execute("SELECT 1 FROM approvals WHERE task=? AND by_ IS NOT NULL AND n>? AND COALESCE(what, '') != 'confirmed' LIMIT 1",
                      (tid, r["n"])).fetchone()
    return None if ans else r


def rounds_of(con, tid):
    """1.137: ogni richiesta del compito (una riga di approvals con by_ NULL) e' un giro, con com'e' finito: open (aspetta),
    chosen/approved (l'ok che la segue), redo/closed (closed_kind, «nessuna, rifare» o «Chiudi senza ok»), replaced (un
    wait-ok nuovo senza risposta), closed (il compito e' andato avanti senza risposta). Dal piu' vecchio."""
    rows = con.execute("SELECT * FROM approvals WHERE task=? ORDER BY n", (tid,)).fetchall()
    st = con.execute("SELECT state FROM tasks WHERE id=?", (tid,)).fetchone()
    reqs = [r for r in rows if r["by_"] is None]
    out = []
    try:
        S_ = _load("cm-relay-state")
    except Exception:   # noqa: BLE001
        S_ = None
    for i, r in enumerate(reqs):
        nxt = reqs[i + 1]["n"] if i + 1 < len(reqs) else None
        ans = next((x for x in rows if x["by_"] is not None and x["n"] > r["n"] and (nxt is None or x["n"] < nxt) and (x["what"] or "") != "confirmed"), None)
        g = {"n": r["n"], "wid": S_.wid_approval(tid, r["at"]) if S_ else None, "at": int(r["at"]), "what": r["what"], "where": r["where_"],
             "options": json.loads(r["options"]) if r["options"] else None, "detail": json.loads(r["detail"]) if r["detail"] else None,
             "files": files_of(r["files"]), "untested": r["untested"], "undo": r["undo"], "undo_how": r["undo_how"],
             "advice": advice_of(r["advice"]), "state": None, "reason": None, "by": None, "answered_at": None, "choice": None}
        if r["closed_kind"]:
            g.update(state="redo" if r["closed_kind"] == "redo" else "silence" if r["closed_kind"] == "silence" else "closed",
                     reason=r["closed_reason"], by=r["closed_by"], answered_at=r["closed_at"])
        elif ans is not None:
            g.update(state="chosen" if ans["choice"] else "approved", by=ans["by_"], answered_at=int(ans["at"]), choice=ans["choice"])
        elif nxt is not None:
            g["state"] = "replaced"
        else:
            g["state"] = "open" if st and st["state"] == "awaiting_ok" else "closed"
        out.append(g)
    return out


def card_of(con, tid, wid=None):
    """1.137: la scheda del compito che contiene il giro `wid` (senza: l'ultima). Una scheda raccoglie i giri fino a quello
    con la scelta o l'ok; il giro dopo apre una scheda nuova. {card_id, rounds} o None."""
    cards, cur = [], []
    for g in rounds_of(con, tid):
        cur.append(g)
        if g["state"] in ("chosen", "approved"):
            cards.append(cur)
            cur = []
    if cur:
        cards.append(cur)
    hit = next((c for c in cards if any(g["wid"] == wid for g in c)), None) if wid else (cards[-1] if cards else None)
    return {"card_id": hit[0]["wid"], "rounds": hit} if hit else None


def find_round(con, wid):
    """1.137 (l'archivio): il compito del giro con questo id, fra le richieste degli ultimi ARCHIVE_DAYS giorni; None."""
    try:
        S_ = _load("cm-relay-state")
    except Exception:   # noqa: BLE001
        return None
    for r in con.execute("SELECT task, at FROM approvals WHERE by_ IS NULL AND at>=? ORDER BY n DESC", (now() - ARCHIVE_DAYS * 86400,)):
        if S_.wid_approval(r["task"], r["at"]) == wid:
            return r["task"]
    return None


def request_options(con, tid):
    """Le opzioni dell'ultima richiesta di ok del compito (wait-ok --options), o None."""
    a = con.execute("SELECT options FROM approvals WHERE task=? AND by_ IS NULL ORDER BY n DESC LIMIT 1", (tid,)).fetchone()
    return json.loads(a["options"]) if a and a["options"] else None


def parse_also(con, tid, s):
    """wait-ok --also: «ID2,ID3», compiti che esistono gia' e sono aperti; esce con il motivo. Dichiararli non scrive nessun ok."""
    ids = list(dict.fromkeys(x.strip() for x in str(s).split(",") if x.strip()))
    if not ids:
        sys.exit("task wait-ok --also: the ids of the tasks, separated by commas")
    for x in ids:
        if x == tid:
            sys.exit(f"task wait-ok --also: {x} is the task itself")
        if get_task(con, x)["state"] not in OPEN_STATES:
            sys.exit(f"task wait-ok --also: {x} is closed")
    return ids


def request_also(con, tid):
    """I compiti dichiarati nell'ultima carta del compito, con l'ora della carta: ([id], at)."""
    a = con.execute("SELECT also, at FROM approvals WHERE task=? AND by_ IS NULL ORDER BY n DESC LIMIT 1", (tid,)).fetchone()
    return (json.loads(a["also"]), a["at"]) if a and a["also"] else ([], None)


def also_view(con, ids, mask):
    """1.182 (24/12/2026): i compiti di --also come li mostra la carta, [{task, short, title}]: un id non dice che cosa si approva."""
    out = []
    for x in ids:
        r = con.execute("SELECT * FROM tasks WHERE id=?", (x,)).fetchone()
        out.append({"task": x, "short": short_of(_contract_task(r)) if r else None, "title": mask(r["title"] or "") if r else None})
    return out


def also_approve(con, parent, ids, by, text):
    """L'ok della carta ai compiti che dichiarava: cita il padre. Niente catena (un figlio non passa l'ok ai suoi), niente
    scelta al posto della persona, e un compito chiuso o gia' approvato resta com'e'."""
    for x in ids:
        r = con.execute("SELECT plan, state, session FROM tasks WHERE id=?", (x,)).fetchone()
        if not r or r["state"] not in OPEN_STATES or request_options(con, x) \
                or con.execute("SELECT 1 FROM approvals WHERE task=? AND by_ IS NOT NULL AND (what IS NULL OR what<>'confirmed')", (x,)).fetchone():
            continue
        con.execute("INSERT INTO approvals (task, plan, by_, at, text) VALUES (?,?,?,?,?)", (x, r["plan"], by, now(), f"ok of {parent}, whose card lists this task: {text}"[:900]))
        if r["state"] == "awaiting_ok":
            set_state(con, x, "approved")
        if r["session"]:
            _talk(r["session"], M("tasks.also_ok", task=x, parent=parent))


def approve(con, tid, by, text, what=None, where=None, choice=None, ok_at=None, inherit=True, person=True):
    """`ok_at` = quando la persona ha scritto l'ok, se non adesso (--inbox): il collegamento vale solo se la carta era gia' li'.
    `inherit` False: l'ok vale per il padre solo (un'app che non ha mostrato l'elenco). `person` False: un ok permanente o
    ereditato, nessuno ha guardato la scheda."""
    row = get_task(con, tid)
    files = request_files(con, tid) if person and row["state"] == "awaiting_ok" else None
    also, card_at = request_also(con, tid)
    also = also if also and inherit and row["state"] == "awaiting_ok" and (ok_at is None or card_at <= ok_at) else []
    opts = request_options(con, tid)   # 1.81: un compito che chiede una scelta si approva con una delle sue opzioni
    if opts and choice not in opts:
        sys.exit(f"task approve {tid}: " + (f"choice {choice} not among {', '.join(opts)}" if choice else f"choose one of {', '.join(opts)} (--choice)"))
    if choice and not opts:
        sys.exit(f"task approve {tid}: no options to choose from")
    con.execute("INSERT INTO approvals (task, plan, by_, at, text, what, where_, choice) VALUES (?,?,?,?,?,?,?,?)",
                (tid, row["plan"], by, now(), text, what, where, choice))
    if row["state"] == "awaiting_ok":
        # una scelta rapida finisce qui, nella stessa scrittura: «approved» aprirebbe i push della sua cartella (lane_covered)
        set_state(con, tid, "done" if is_quick(row) else "approved")
    also_approve(con, tid, also, by, text)
    con.commit()
    if files is not None:
        request_seen(row, files, "choice" if opts else "ok")


def withdraw(con, tid, by, reason="", kind="closed", tell=True, person=False):
    """1.129 (06/11/2026, supervisor-approval-close-06-11; il maintainer alle 15:06: le carte di scelta devono potersi sempre
    chiudere e non restare bloccate): la persona chiude la carta di un compito in awaiting_ok senza approvarlo. La
    richiesta esce come «superata» (una riga in tidy, un passo nel registro, mai una riga in approvals: by_ li' vale
    come ok), il compito torna a running se ha una sessione, altrimenti ad assigned, e la sessione e la master lo
    sanno. Un compito che non aspetta piu' (gia' approvato, chiuso) resta com'e': closed False. {task, closed, state}
    `tell` False: lo dice chi chiama. `person`: ha risposto la persona, le immagini della scheda risultano viste. Una
    scelta rapida chiusa e' annullata; scartata, aspetta il giro nuovo della sua sessione, senza avviso alla master."""
    row = get_task(con, tid)
    if row["state"] != "awaiting_ok":
        return {"task": tid, "closed": False, "state": row["state"]}
    back = "running" if row["session"] or (_contract_task(row).get("where") or {}).get("session") else "assigned"
    quick = is_quick(row)
    if quick:
        back = "assigned" if kind == "redo" else "cancelled"
    files, asked = (request_files(con, tid), "choice" if request_options(con, tid) else "ok") if person else (None, None)
    t = now()
    # 1.137 (12/11): il giro resta segnato con come si e' chiuso (closed, o redo: «nessuna, rifare» col motivo)
    con.execute("UPDATE approvals SET closed_at=?, closed_by=?, closed_kind=?, closed_reason=? WHERE n=(SELECT MAX(n) FROM approvals WHERE task=? AND by_ IS NULL)",
                (t, by, kind, reason or None, tid))
    if kind == "redo":
        text = M("tasks.redo", by=by, reason=reason)
        con.execute("INSERT INTO tidy (at, task, kind, rule, text, build) VALUES (?,?,?,?,?,NULL)", (t, tid, "approval", 0, text[:500]))
        con.execute("INSERT INTO steps (task, at, by_, kind, text, next) VALUES (?,?,?,'step',?,NULL)", (tid, t, by, text[:500]))
        set_state(con, tid, back)
        con.commit()
        if person:
            request_seen(row, files, asked)
        if tell and quick:
            _talk(row["session"], M("choice.redo_tell_remote" if is_remote_session(row["session"]) else "choice.redo_tell", question=row["title"], reason=reason, task=tid))
        elif tell:
            _tell(row, M("tasks.redo_tell", task=tid, by=by, when=time.strftime("%H:%M"), reason=reason))
        return {"task": tid, "closed": True, "state": back}
    text = M("tasks.withdrawn", by=by, reason=f": {reason}" if reason else "")
    con.execute("INSERT INTO tidy (at, task, kind, rule, text, build) VALUES (?,?,?,?,?,NULL)", (t, tid, "approval", 0, text[:500]))
    con.execute("INSERT INTO steps (task, at, by_, kind, text, next) VALUES (?,?,?,'step',?,NULL)", (tid, t, by, text[:500]))
    set_state(con, tid, back)
    con.commit()
    if person:
        request_seen(row, files, asked)
    if tell and quick:
        _talk(row["session"], M("choice.closed_tell", question=row["title"], reason=f": {reason}" if reason else ""))
    elif tell:
        _tell(row, M("tasks.withdrawn_tell", task=tid, by=by, when=time.strftime("%H:%M"), reason=f" ({reason})" if reason else ""))
    return {"task": tid, "closed": True, "state": back}


def confirm(con, tid, by, text):
    """P1 (22/10): la conferma della persona («lo vedo sul telefono»); `task confirmed ID` la legge: e' un controllo valido per
    un esito install. Lo stato non cambia."""
    con.execute("INSERT INTO approvals (task, plan, by_, at, text, what, where_) VALUES (?,?,?,?,?,'confirmed',NULL)",
                (tid, get_task(con, tid)["plan"], by, now(), text))
    con.commit()


INBOX_MAX_AGE_S = 3600
INBOX_WAIT_S = float(os.environ.get("CM_INBOX_WAIT_S") or 15)   # 23/10 18:53: attesa della riga della trascrizione
AUTO_CLOSE_H = 6


def _caller_session():
    """Il nome tmux della sessione che chiama (TMUX_PANE), o ''. Fuori da tmux, il nome di una sessione `launch --bg`
    di cui questo processo discende (_bg_caller)."""
    pane = os.environ.get("TMUX_PANE")
    if not pane:
        return _bg_caller()
    try:
        r = subprocess.run(["tmux"] + os.environ.get("CM_TMUX_ARGS", "").split() + ["display-message", "-p", "-t", pane, "#{session_name}"],
                           capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""



def _own_peer_names():
    """08/12/2026 (supervisor-doppioni-08-12): i nomi che il registro di Claude Code da' ai processi claude antenati di chi
    chiama. Una sessione rinominata in tmux (la master chiude il doppione «master» e rinomina «master-2» in «master») tiene
    il nome peer di prima fino al prossimo avvio, e gli ok della persona arrivano nella casella di quel nome: e' la sua.
    Come _bg_caller, conta solo un antenato: una shell o un'altra sessione non discendono da lui."""
    try:
        S = _load("cm-sessions")
        return {str(d.get("name")) for d in S.registry_entries() if d.get("name") and S.is_ancestor(d["pid"])}
    except Exception:   # noqa: BLE001 — senza registro leggibile nessun nome in piu'
        return set()


def _bg_caller():
    """26/11/2026 (supervisor-ok-sessioni-bg-26-11; l'ok del maintainer delle 19:25 in una sessione --bg, inbox eca3b8, rifiutato):
    una sessione di `launch --bg` (claude --bg -n NOME) non sta in tmux, TMUX_PANE e' vuoto e l'ok arrivato nella sua
    casella non si registrava mai. Il nome e' quello che il registro di Claude Code da' al processo claude con
    "kind": "bg", e conta solo se quel processo e' un antenato di chi chiama: una shell o un'altra sessione non
    discendono da lui, e una variabile d'ambiente non basta a fingerlo. Nessun nome dedotto (nameSource «derived»,
    tolto da registry_entries), nessuna sessione interattiva fuori da tmux: il buco resta chiuso come prima."""
    try:
        S = _load("cm-sessions")
        for d in S.registry_entries():
            name = str(d.get("name") or "")
            if d.get("kind") == "bg" and name and S.is_ancestor(d["pid"]):
                return name
    except Exception:   # noqa: BLE001 — senza registro leggibile resta «questa shell», come prima
        pass
    return ""

def _load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def inbox_approval_text(by, rec_id, note=None, task_session=None):
    """L'ok a nome della persona registrato da una sessione Claude cita un messaggio della persona arrivato nella
    casella della sessione stessa nell'ultima ora; il testo dell'ok e' copiato da li', non riscritto. Storia: 16/10
    (the maintainer from the phone, «Sì, tutte e due») solo la master con un messaggio del relay; 22/10 anche la
    sessione del compito, con un messaggio scritto nel suo terminale (origin «terminal», lo salva l'hook) o dal relay;
    23/10 11:10 «terminal» anche per la master; 23/10 17:14 il PIN al posto di «terminal»; 23/10 18:53 (the maintainer
    from the phone: «se io scrivo un ok è sempre valido») la regola di oggi: QUALUNQUE sessione registra un ok che ha
    ricevuto (casella sua: `to` = chi chiama), per QUALUNQUE compito, anche di un'altra sessione; valgono «terminal»
    (risolto dalla trascrizione: Claude Code la scrive dopo gli hook, quindi un record ancora «unverified» si aspetta
    fino a INBOX_WAIT_S) e «relay»; mai «cron», mai «session» (il testo di un'altra sessione), mai un record che la
    trascrizione attribuisce a un'altra sessione. Il buco del `tmux send-keys` lo chiude la guardia PreToolUse
    (cm-lane-guard.py). Torna il testo o esce con il motivo; «try again» e' per la sessione, che riprova: alla persona
    non arriva mai un errore sul suo ok."""
    caller = _caller_session()
    ib = _load("cm-inbox")
    rec = ib.load(rec_id)
    if not rec:
        sys.exit(f"task approve --inbox: no message {rec_id} in the inbox")
    to = rec.get("to")
    if caller and os.environ.get("TMUX_PANE") and to != caller and to in _own_peer_names():
        # 08/12/2026 (supervisor-doppioni-08-12): la casella del nome peer di una sessione tmux rinominata, la sua. Solo in
        # tmux: una sessione interattiva fuori da tmux resta senza nome (26/11, BG3)
        caller = to
    if to != caller:
        # 01/12/2026 (supervisor-ok-inoltrato-win-01-12; il maintainer dal telefono a win:supervisor-app alle 07:03, rifiutato
        # alle 07:39): una sessione su un altro host non chiama questa CLI. Il suo ok lo registra il giro degli host
        # (cm-hosts.register_ok), oppure la master citando la sua casella: solo un messaggio del relay, cioe' della persona
        # dal suo dispositivo, mai il testo di un'altra sessione. La casella di una sessione di qui resta solo sua
        if not (caller and caller == root_session() and _remote_box(rec)):
            sys.exit(f"task approve --inbox: message {rec_id} is for {to}, not for {caller or 'this shell'}: only the session that received an ok records it")
        if rec.get("origin") != "relay":
            sys.exit(f"task approve --inbox: message {rec_id} did not come from the person (origin {rec.get('origin') or '?'}): "
                     f"for a session on another host the master records only a message of the relay, the person's own from their device")
    deadline = time.time() + INBOX_WAIT_S
    while rec.get("origin") == "unverified":
        # 23/10 16:22: Claude Code scrive la riga `user` della trascrizione dopo gli hook; di solito al momento
        # dell'uso c'e' gia', altrimenti si aspetta un po' (18:53: mai un errore alla persona)
        rec = ib.resolve(rec)
        if rec is None:
            sys.exit(f"task approve --inbox: message {rec_id} did not come from the person (origin peer): the transcript shows it as another session's or the system's")
        if rec.get("origin") != "unverified" or time.time() >= deadline:
            break
        time.sleep(1)
    origin = str(rec.get("origin") or "?")
    if origin not in ("relay", "terminal"):
        why = {"cron": "a prompt of the session's own cron is not the person",
               "launch": "the first prompt of `supervisor launch --prompt` was written by whoever launched the session (the master, restart), not by the person",
               "unverified": f"the transcript does not show the prompt yet (waited {INBOX_WAIT_S:g} s): try again in a few seconds; if it keeps failing the record has no transcript (an older hook wrote it): ask the person to write the ok again"}.get(
            origin, "an ok comes from the person (the terminal or their device), never from another session's text")
        sys.exit(f"task approve --inbox: message {rec_id} did not come from the person (origin {origin}): {why}")
    age = time.time() - float(rec.get("created") or 0)
    if age > INBOX_MAX_AGE_S:
        sys.exit(f"task approve --inbox: message {rec_id} is {int(age // 60)} minutes old (at most {INBOX_MAX_AGE_S // 60})")
    quote = _user_words(rec.get("text"))
    when = time.strftime("%d/%m %H:%M", time.localtime(float(rec["created"])))
    return (f"{by}, {when}: «{quote}» (inbox {rec_id}, origin {origin}, to {to}" + (f", recorded by {caller}" if to != caller else "") + ")"
            + (f" — {note}" if note else ""))


def _remote_box(rec):
    """01/12/2026 (supervisor-ok-inoltrato-win-01-12): il record sta nella casella di una sessione su un altro host. Il nome
    e' di una sessione remota (win:nome, o registrata da `launch --host`), oppure `talk` l'ha consegnato per la pipe di
    un host (via «pipe:<host>»: lo scrive solo cm-rsession)."""
    return is_remote_session(rec.get("to")) or str(rec.get("via") or "").startswith("pipe:")


def _user_words(text, cap=400):
    """05/11/2026 (supervisor-ok-testo-relay-05-11): le parole della persona di un messaggio della casella. Quello arrivato
    dal relay porta davanti il contenitore («Dall'utente via telefono. Rispondi nella tua finestra…»): si toglie come fa
    la chat (cm-core._origin_of), cosi' il registro, prova di chi ha approvato cosa, cita la persona e non il relay."""
    t = str(text or "")
    try:
        t = _load("cm-core")._origin_of(t)[0]
    except Exception:   # noqa: BLE001 — senza cm-core il testo com'e'
        pass
    return " ".join(t.split())[:cap]


def is_remote_session(name):
    """Una sessione su un altro host (win:nome, o un nome registrato da launch --host): li' `task show` non c'e'."""
    if not name:
        return False
    if ":" in name:
        return True
    try:
        return bool(_load("cm-rsession").resolve(name))
    except Exception:   # noqa: BLE001
        return False


def card_for(row):
    """05/11: la carta del compito per una sessione di win, che il registro non lo legge: titolo, esito atteso, piano."""
    t = _contract_task(row)
    return M("tasks.card_remote", task=row["id"], title=" ".join(str(t.get("title") or "").split())[:200],
             expected=" ".join(str((t.get("outcome") or {}).get("expected") or "-").split())[:300],
             plan=" ".join(str(t.get("plan") or row["plan"] or "-").split())[:900])


def pin_approval_text(by, pin, note=None):
    """23/10/2026 17:14 (the maintainer from the web: «ok PIN fisso», after «serve soluzione sicura»): the ok typed as
    «ok 1234» in any terminal or chat; the proof is the PIN (cm-pin.py: hash on disk, five wrong in fifteen minutes lock
    it), not the terminal, so any session records it, a plain shell too. The PIN never reaches the registry, the ledger
    or an error message. Returns (holder, text) or exits with the reason."""
    caller = _caller_session()
    ok, what = _load("cm-pin").verify(pin, caller or "a shell")
    if not ok:
        sys.exit(f"task approve --pin: {what}")
    if by and by != what:
        sys.exit(f"task approve --pin: the PIN belongs to {what}, not to {by}")
    when = time.strftime("%d/%m %H:%M")
    return what, f"{what}, {when}: PIN (via {caller or 'a terminal'})" + (f" — {note}" if note else "")


def standing_text(by, rec_id):
    """23/10/2026 20:00 (the maintainer from the phone at 19:58: «Quando ci sono aggiornamenti di supervisor, effettuali
    direttamente»): un ok permanente cita un messaggio della persona come un ok normale (la casella di chi chiama,
    origine terminal o relay, risolta dalla trascrizione), ma la sua eta' non conta: il messaggio stesso e' l'ok."""
    caller = _caller_session()
    ib = _load("cm-inbox")
    rec = ib.load(rec_id)
    if not rec:
        sys.exit(f"task standing add: no message {rec_id} in the inbox")
    if rec.get("to") != caller:
        sys.exit(f"task standing add: message {rec_id} is for {rec.get('to')}, not for {caller or 'this shell'}: only the session that received it records it")
    if rec.get("origin") == "unverified":
        rec = ib.resolve(rec)
        if rec is None:
            sys.exit(f"task standing add: message {rec_id} did not come from the person (origin peer)")
    origin = str(rec.get("origin") or "?")
    if origin not in ("relay", "terminal"):
        sys.exit(f"task standing add: message {rec_id} did not come from the person (origin {origin}): a standing ok is the person's own message, never a cron prompt or another session's text")
    quote = _user_words(rec.get("text"))
    when = time.strftime("%d/%m %H:%M", time.localtime(float(rec["created"])))
    return f"{by}, {when}: «{quote}» (inbox {rec_id}, origin {origin}, to {caller})"


def standing_match(con, row):
    """La regola permanente che copre il compito: la cartella della regola e' quella del compito o la contiene, e il
    kind e' quello dell'esito (outcome.kind). None se nessuna."""
    task = json.loads(row["contract"])["task"]
    kind = str((task.get("outcome") or {}).get("kind") or "")
    if not kind:
        return None
    proj = os.path.realpath(row["project"] or (task.get("where") or {}).get("project") or "")
    for r in con.execute("SELECT * FROM standing WHERE revoked_at IS NULL ORDER BY n").fetchall():
        rp = os.path.realpath(r["project"])
        if r["kind"] == kind and (proj == rp or proj.startswith(rp.rstrip("/") + "/")):
            return r
    return None


def standing_apply(con, tid):
    """Al wait-ok: se una regola copre il compito, l'approvazione nasce subito, a nome della persona, citando il
    messaggio e la regola. Torna la regola o None."""
    if request_options(con, tid) or request_also(con, tid)[0]:   # 1.81: una scelta la fa la persona, mai una regola; 1.99: anche una carta con altri compiti
        return None
    r = standing_match(con, get_task(con, tid))
    if r is None:
        return None
    approve(con, tid, r["by_"], f"{r['text']} — standing ok n{r['n']} for {r['kind']} in {r['project']}", person=False)
    return r


def follows_apply(con, tid):
    """05/11/2026 (supervisor-ok-seguito-05-11): un compito registrato come seguito di un altro (task.follows) eredita l'ok
    della persona del compito d'origine, se quello e' approvato o chiuso verde: la persona non ridice un ok gia' dato e il
    limite dei 60 minuti resta per gli ok nuovi. Mai una scelta (una carta con opzioni la fa la persona), mai se il
    seguito ha gia' un ok. Torna l'id d'origine o None."""
    row = get_task(con, tid)
    orig = (_contract_task(row).get("follows") or "").strip()
    if not orig or request_options(con, tid):
        return None
    if con.execute("SELECT 1 FROM approvals WHERE task=? AND by_ IS NOT NULL AND (what IS NULL OR what<>'confirmed') LIMIT 1", (tid,)).fetchone():
        return None
    o = con.execute("SELECT state FROM tasks WHERE id=?", (orig,)).fetchone()
    appr = con.execute("SELECT by_, at, text FROM approvals WHERE task=? AND by_ IS NOT NULL AND (what IS NULL OR what<>'confirmed') "
                       "ORDER BY n DESC LIMIT 1", (orig,)).fetchone()
    # approvato (aperto con un ok della persona, non fermo su una carta nuova) o chiuso verde; fallito, cancellato o
    # superato non passano niente
    if o is None or appr is None or o["state"] not in ("assigned", "approved", "running", "done"):
        return None
    approve(con, tid, appr["by_"], M("tasks.follows_ok", orig=orig, when=time.strftime("%d/%m %H:%M", time.localtime(int(appr["at"]))),
                                     text=str(appr["text"] or "")[:400]), person=False)
    return orig


def ever_worked(con, tid):
    """Una traccia di lavoro: in corso adesso, un `task start`, un passo o una prova scritti, un esito mandato dalla sessione."""
    if get_task(con, tid)["state"] == "running":
        return True
    return bool(con.execute("SELECT 1 FROM steps WHERE task=? AND kind IN ('start', 'step', 'prova') UNION ALL "
                            "SELECT 1 FROM results WHERE task=? LIMIT 1", (tid, tid)).fetchone())


TIDY_STALE_S = 7 * 86400
_TIDY_NEWER_RE = re.compile(r"pre-release (\S+) (?:contiene|contains) ")
TIDY_ARCHIVE_MAX = 30


def _git(project, *a):
    return subprocess.run(["git", "-C", str(project), *a], capture_output=True, text=True, timeout=20)


def newer_build(project, tag, cache):
    """1.113: un tag dello stesso progetto piu' nuovo di `tag` che lo contiene (la pre-release nuova porta il commit della
    vecchia), o None. Senza repo, senza il tag o con git che non risponde: None, cioe' niente si chiude."""
    key = (str(project), tag)
    if key in cache:
        return cache[key]
    res = None
    try:
        tk = ("tags", str(project))
        if tk not in cache:
            out = _git(project, "for-each-ref", "--sort=-creatordate", "--format=%(refname:short)\t%(creatordate:unix)", "refs/tags").stdout
            cache[tk] = [(t, int(ts)) for t, ts in (x.split("\t") for x in out.splitlines() if "\t" in x)]
        when = dict(cache[tk])
        if tag in when:
            for t, ts in cache[tk]:   # dal piu' nuovo
                if ts <= when[tag]:
                    break
                if _git(project, "merge-base", "--is-ancestor", tag, t).returncode == 0:
                    res = t
                    break
    except (OSError, subprocess.SubprocessError, ValueError):
        res = None
    cache[key] = res
    return res


# 13/11/2026 (supervisor-prove-riporto-13-11): i nomi d'uso delle build. Le pre-release Android di un'app hanno il tag
# `auto-…-<sha>` e il titolo «0.2.N · ramo · sha»; le sessioni scrivono pero' anche «0.2.2032», «app-0.2.2134 (a9cb6d47)», e la
# web «web-0.2.1930» o «web-0.2.2132 (a72884fc)». N e' il numero di commit (`rev-list --count`, come vite.config.ts della web e
# la build Android). Senza risolverli la regola 1 non li riportava mai: 30 prove su 41 ferme su build vecchie.
_BUILD_NAME_RE = re.compile(r"^(?:(web|app)-)?\d+\.\d+\.(\d+)(?:\s*\(([0-9a-f]{7,40})\))?$")
_VER_RE = re.compile(r"(?<![\w.])\d+\.\d+\.\d+(?![\w]|\.\d)")


def _tags_of(project, cache):
    """[(tag, unix, sha)] dal piu' nuovo; il commit di un tag annotato e' quello che porta."""
    tk = ("tags", str(project))
    if tk not in cache:
        out = _git(project, "for-each-ref", "--sort=-creatordate", "--format=%(refname:short)\t%(creatordate:unix)", "refs/tags").stdout
        cache[tk] = [(t, int(ts)) for t, ts in (x.split("\t") for x in out.splitlines() if "\t" in x)]
    return cache[tk]


def _sha(project, ref, cache):
    k = ("sha", str(project), ref)
    if k not in cache:
        r = _git(project, "rev-parse", "--verify", "-q", ref + "^{commit}")
        cache[k] = r.stdout.strip() if r.returncode == 0 else None
    return cache[k]


def _count(project, sha, cache):
    k = ("count", str(project), sha)
    if k not in cache:
        r = _git(project, "rev-list", "--count", sha)
        cache[k] = int(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip().isdigit() else None
    return cache[k]


def _commit_of_count(project, n, cache):
    """Il commit con `n` antenati (se stesso compreso) sulla linea principale del tag piu' nuovo, di HEAD o di origin/HEAD:
    lungo i primi genitori il conto cresce, quindi una ricerca binaria. None se nessuna linea ce l'ha."""
    for ref in [t for t, _ in _tags_of(project, cache)[:1]] + ["HEAD", "origin/HEAD"]:
        k = ("fp", str(project), ref)
        if k not in cache:
            r = _git(project, "rev-list", "--first-parent", ref)
            cache[k] = list(reversed(r.stdout.split())) if r.returncode == 0 else []
        line, lo, hi = cache[k], 0, len(cache[k]) - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            c = _count(project, line[mid], cache)
            if c is None:
                break
            if c == n:
                return line[mid]
            lo, hi = (mid + 1, hi) if c < n else (lo, mid - 1)
    return None


def _count_scheme(project, cache):
    k = ("scheme", str(project))
    if k not in cache:
        cache[k] = False
        for t, _ in _tags_of(project, cache)[:5]:
            h = re.search(r"-([0-9a-f]{7,40})$", t)
            if h and (_sha(project, t, cache) or "").startswith(h.group(1)):
                cache[k] = True
                break
    return cache[k]


def build_commit(project, name, cache):
    """(superficie, sha) di una build: un tag del progetto e' una pre-release Android («app»); «[app-|web-]X.Y.N [(sha)]» il
    commit dello sha, o quello con N commit. None se il nome non si risolve (niente si sposta)."""
    k = ("build", str(project), name)
    if k in cache:
        return cache[k]
    res = None
    try:
        if name in dict(_tags_of(project, cache)):
            sha = _sha(project, name, cache)
            res = ("app", sha) if sha else None
        else:
            m = _BUILD_NAME_RE.match(name.strip())
            # un «X.Y.N» nudo e' un numero di commit solo in un progetto che numera cosi': uno dei suoi tag recenti finisce
            # con lo sha del commit che porta (auto-…-dc88527b). Altrove «0.8.158» e' una versione, non il commit 158
            if m and not m.group(1) and not m.group(3) and not _count_scheme(project, cache):
                m = None
            if m:
                sha = _sha(project, m.group(3), cache) if m.group(3) else _commit_of_count(project, int(m.group(2)), cache)
                res = ("web" if m.group(1) == "web" else "app", sha) if sha else None
    except (OSError, subprocess.SubprocessError, ValueError):
        res = None
    cache[k] = res
    return res


def _web_name(project, sha, cache):
    n = _count(project, sha, cache)
    return f"web-0.2.{n} ({sha[:8]})" if n else None


def normalize_build(project, name, cache=None):
    """Il nome con cui si salva una prova: la pre-release Android col suo tag (stesso commit), la web come «web-0.2.N (sha)».
    Un nome che non si risolve resta com'e'."""
    cache = {} if cache is None else cache
    if not project or not Path(str(project)).is_dir():
        return name
    bc = build_commit(project, name, cache)
    if not bc:
        return name
    surface, sha = bc
    if surface == "web":
        return _web_name(project, sha, cache) or name
    for t, _ in _tags_of(project, cache):
        if _sha(project, t, cache) == sha:
            return t
    return name


def carried_build(project, name, cache, webs=()):
    """La build su cui portare una prova scritta per `name`, o None: per l'Android la pre-release piu' nuova che ne contiene
    il commit (anche lo stesso commit con un altro nome); per la web la piu' nuova tra `webs` (le web nominate dalle prove del
    progetto) che lo contiene. Mai la build stessa."""
    bc = build_commit(project, name, cache)
    if not bc:
        return None
    surface, sha = bc
    if surface == "app":
        for t, _ in _tags_of(project, cache):
            ts = _sha(project, t, cache)
            if ts and (ts == sha or _git(project, "merge-base", "--is-ancestor", sha, ts).returncode == 0):
                return t if t != name else None
        return None
    best = None
    for w in webs:
        wb = build_commit(project, w, cache)
        if not wb or wb[0] != "web":
            continue
        if wb[1] == sha or _git(project, "merge-base", "--is-ancestor", sha, wb[1]).returncode == 0:
            if best is None or (_count(project, wb[1], cache) or 0) > (_count(project, best, cache) or 0):
                best = wb[1]
    new = _web_name(project, best, cache) if best else None
    return new if new and new != name else None


# 13/11/2026 (supervisor-prove-riporto-testo-13-11): come le prove nominano la versione del loro canale («app 0.2.2143», «app
# Android 0.2.2134», «Installa la 0.2.2147», «web 0.2.2138»); l'altro canale («Web gia' alla 0.2.2050» in una prova dell'app)
# resta com'e'
_V = r"\d+\.\d+\.\d+(?![\w]|\.\d)"
_CHAN_PREFIX = {"app": r"\b(?:[Aa]pp(?: Android)?(?: alla| la)? |[Ii]nstalla la )",
                # 13/11 (supervisor-prove-canale-parentesi-13-11): anche «web (già alla 0.2.N)», con la parentesi
                "web": r"\b[Ww]eb(?: \(?gi(?:à|a'))?(?: alla| la)? "}


def _retext(text, old, new, old_ver, new_ver, channel=None):
    """Il testo di una prova riportata: il nome vecchio diventa il nuovo (parola intera, come _carry_pause: «a» non tocca
    «apre»), e la versione vecchia («0.2.2032») la nuova; un nome che e' solo una versione cambia solo come versione.
    13/11: con `channel` («app» o «web», in un progetto che numera le build coi commit) ogni versione che il testo da' al
    canale della prova diventa la nuova, anche se e' rimasta indietro di piu' riporti; quella data all'altro canale resta."""
    pat = re.compile(r"(?<![A-Za-z0-9._-])" + re.escape(old) + r"(?![A-Za-z0-9_-]|\.[A-Za-z0-9])")
    if old != old_ver and pat.search(text):
        text = pat.sub(new, text)
    other = re.compile("(?:" + _CHAN_PREFIX["web" if channel == "app" else "app"] + r")$") if channel in _CHAN_PREFIX else None
    if old_ver and new_ver and old_ver != new_ver:
        text = re.sub(r"(?<![\w.])" + re.escape(old_ver) + r"(?![\w]|\.\d)",
                      lambda m: m.group(0) if other and other.search(text[max(0, m.start() - 30):m.start()]) else new_ver, text)
    if channel in _CHAN_PREFIX and new_ver:
        text = re.sub("(" + _CHAN_PREFIX[channel] + ")" + _V, lambda m: m.group(1) + new_ver, text)
    return text


def _ver_of(project, name, cache):
    bc = build_commit(project, name, cache)
    n = _count(project, bc[1], cache) if bc else None
    return f"0.2.{n}" if n else None


def _last_activity(con, tid, row):
    vals = [row["created_at"] or 0]
    for q in ("SELECT MAX(at) FROM steps WHERE task=?", "SELECT MAX(at) FROM prove WHERE task=?", "SELECT MAX(at) FROM pauses WHERE task=?"):
        v = con.execute(q, (tid,)).fetchone()[0]
        if v:
            vals.append(v)
    return max(vals)


def tidy(con, now_=None, dry=False):
    """1.113 (03/11/2026, «le decisioni superate devono andare da sole: semplificare, non dare compiti in piu'»): le voci di
    Tocca a te che non chiedono piu' niente escono da sole. La chiusura si chiama «superata»: chiude la pausa o ritira la
    prova, lascia un passo e una riga in `tidy`; MAI una conferma della persona (pagella e controlli restano veri). Un
    compito si chiude solo come superato (1.115), quando la pre-release che porta il suo lavoro e' chiusa verde. Una pausa che aspetta un'azione della persona senza una prova non scade mai. Torna le chiusure.
    1.122 (05/11/2026, supervisor-supera-prove-05-11: le prove #102-#106 sparite da Prova): la regola 1 non toglie piu' una
    prova da fare, la porta sulla pre-release nuova che contiene la sua. La pausa resta aperta, col motivo e la prova che
    nominano la nuova; la riga del banco si ritira e ne nasce una uguale (stesso compito, dove, fai, atteso) sulla build nuova."""
    now_ = int(now_ or now())
    out, cache = [], {}

    def log(tid, kind, rule, text, build=None):
        out.append({"task": tid, "kind": kind, "rule": rule, "text": text, "at": now_})
        if not dry:
            con.execute("INSERT INTO tidy (at, task, kind, rule, text, build) VALUES (?,?,?,?,?,?)", (now_, tid, kind, rule, text[:500], build))

    def close_pause(tid, rule, text, build=None):
        log(tid, "pause", rule, text, build)
        if not dry:
            con.execute("UPDATE pauses SET resumed_at=? WHERE task=? AND resumed_at IS NULL", (now_, tid))
            con.execute("INSERT INTO steps (task, at, by_, kind, text, next) VALUES (?,?,'supervisor','step',?,NULL)", (tid, now_, text[:500]))

    rows = {r["id"]: r for r in con.execute("SELECT * FROM tasks").fetchall()}
    # 2: pause rimaste aperte su compiti chiusi
    for p in con.execute("SELECT DISTINCT task FROM pauses WHERE resumed_at IS NULL").fetchall():
        r = rows.get(p["task"])
        if r is not None and r["state"] not in OPEN_STATES:
            close_pause(p["task"], 2, M("tasks.tidy_closed", state=r["state"]))
    # 1 e 4: le pause di prova dei compiti aperti
    for tid, r in rows.items():
        if r["state"] not in OPEN_STATES:
            continue
        pz = con.execute("SELECT * FROM pauses WHERE task=? AND resumed_at IS NULL ORDER BY n DESC LIMIT 1", (tid,)).fetchone()
        if not pz or pz["waits"] != "person":
            continue
        pv = prova_of(pz, r["project"])
        if not pv:
            continue   # un'attesa che non e' una prova (login, casella, una scelta) non scade mai da sola
        nb = newer_build(r["project"], pv["release"], cache) if pv.get("release") and r["project"] else None
        if nb:
            text = M("tasks.tidy_newer", old=pv["release"], new=nb)
            log(tid, "pause", 1, text, nb)
            if not dry:
                _carry_pause(con, pz, pv, nb)
                con.execute("INSERT INTO steps (task, at, by_, kind, text, next) VALUES (?,?,'supervisor','step',?,NULL)", (tid, now_, text[:500]))
        elif r["state"] != "running" and now_ - _last_activity(con, tid, r) >= TIDY_STALE_S:
            close_pause(tid, 4, M("tasks.tidy_stale", days=TIDY_STALE_S // 86400))
    # 1 e 4: le prove del banco ancora da fare. Le web che il registro conosce, per progetto: la piu' nuova che contiene
    # quella di una prova e' dove la prova si porta (la web pubblicata non dice altrove la sua versione)
    webs = {}
    for w in con.execute("SELECT DISTINCT t.project, p.build FROM prove p JOIN tasks t ON t.id=p.task WHERE p.build LIKE 'web-%'").fetchall():
        webs.setdefault(w["project"], []).append(w["build"])
    for pr in con.execute("SELECT * FROM prove WHERE superseded_at IS NULL AND result IS NULL").fetchall():
        r = rows.get(pr["task"])
        if r is None:
            continue
        nb_ = None
        if r["state"] not in OPEN_STATES:
            rule, text = 2, M("tasks.tidy_closed", state=r["state"])
        else:
            nb = newer_build(r["project"], pr["build"], cache) if r["project"] else None
            if not nb and r["project"] and Path(str(r["project"])).is_dir():   # 13/11: i nomi d'uso, non solo i tag
                nb = carried_build(r["project"], pr["build"], cache, webs.get(r["project"], ()))
            nb_ = nb
            if nb:
                rule, text = 1, M("tasks.tidy_newer_web" if nb.startswith("web-") else "tasks.tidy_newer", old=pr["build"], new=nb)
            elif r["state"] != "running" and now_ - _last_activity(con, pr["task"], r) >= TIDY_STALE_S:
                rule, text = 4, M("tasks.tidy_stale", days=TIDY_STALE_S // 86400)
            else:
                # 13/11 (supervisor-prove-riporto-testo-13-11): una prova gia' sulla build piu' nuova, col testo rimasto a
                # una versione di prima del suo canale (riportata quando il dove non si aggiornava): il testo si allinea
                if not dry and r["project"] and Path(str(r["project"])).is_dir() and _count_scheme(r["project"], cache):
                    bc, nv = build_commit(r["project"], pr["build"], cache), _ver_of(r["project"], pr["build"], cache)
                    if bc and nv:
                        txt = [_retext(pr[k], pr["build"], pr["build"], None, nv, bc[0]) for k in ("dove", "fai", "atteso")]
                        if txt != [pr["dove"], pr["fai"], pr["atteso"]]:
                            con.execute("UPDATE prove SET dove=?, fai=?, atteso=? WHERE n=?", (txt[0][:80], txt[1], txt[2], pr["n"]))
                continue
        log(pr["task"], "prova", rule, text, nb_)
        if not dry:
            con.execute("UPDATE prove SET superseded_at=? WHERE n=?", (now_, pr["n"]))
            if nb_:
                # la stessa prova sulla build nuova: l'ora resta quella di quando la persona l'ha vista la prima volta; il
                # testo che nomina la build o la versione vecchia nomina la nuova (13/11)
                isdir = Path(str(r["project"])).is_dir()
                ov, nv = (_ver_of(r["project"], pr["build"], cache), _ver_of(r["project"], nb_, cache)) if isdir else (None, None)
                # 13/11 (supervisor-prove-riporto-testo-13-11): anche il dove, e le versioni date al canale della prova
                bc = build_commit(r["project"], nb_, cache) if isdir and _count_scheme(r["project"], cache) else None
                dove_, fai_, atteso_ = (_retext(pr[k], pr["build"], nb_, ov, nv, bc[0] if bc else None) for k in ("dove", "fai", "atteso"))
                dove_ = dove_[:80]
                if not con.execute("SELECT 1 FROM prove WHERE task=? AND build=? AND dove=? AND fai=? AND superseded_at IS NULL",
                                   (pr["task"], nb_, dove_, fai_)).fetchone():
                    con.execute("INSERT INTO prove (task, build, dove, fai, atteso, at, by_, files, root) VALUES (?,?,?,?,?,?,?,?,?)",
                                (pr["task"], nb_, dove_, fai_, atteso_, pr["at"], pr["by_"], pr["files"], prova_root(pr)))
    # 1, il seguito (1.115, 04/11; 1.122, 05/11): un compito superato dalla regola 1 si chiude come superato (mai done) solo
    # quando la pre-release che lo supera ha una sua prova ok, mai perche' si e' chiuso un altro compito del progetto
    if not dry:
        con.commit()
    for tid, tag in superseded_ready(con, cache):
        text = M("tasks.tidy_task", new=tag)
        log(tid, "task", 1, text, tag)
        if not dry:
            con.execute("INSERT INTO steps (task, at, by_, kind, text, next) VALUES (?,?,'supervisor','step',?,NULL)", (tid, now_, text[:500]))
            set_state(con, tid, "superseded")
            rows[tid] = con.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
    # 2 e 3: le richieste di needs-you (file della sessione): di un compito chiuso; doppie sullo stesso compito
    cm_, cfg = _cfg()
    d = Path(cm_.expand(cfg["state_dir"])) / "needs-you" if cm_ else None
    recs = []
    for f in sorted(d.glob("*.json")) if d is not None and d.is_dir() else []:
        try:
            rec = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict) and rec.get("task"):
            recs.append((f, rec))
    newest = {}
    for f, rec in recs:
        r = rows.get(rec["task"])
        if r is not None and r["state"] not in OPEN_STATES:
            log(rec["task"], "needs_you", 2, M("tasks.tidy_closed", state=r["state"]))
            if not dry:
                f.unlink(missing_ok=True)
            continue
        newest.setdefault(rec["task"], []).append((float(rec.get("at") or 0), f, rec))
    for tid, lst in newest.items():
        lst.sort(key=lambda x: -x[0])
        for _, f, rec in lst[1:]:
            log(tid, "needs_you", 3, M("tasks.tidy_double"))
            if not dry:
                f.unlink(missing_ok=True)
    if not dry:
        con.commit()
    return out


def _carry_pause(con, pz, pv, new):
    """1.122: la pausa di prova `pz` resta aperta e passa alla pre-release `new`: la prova scritta nomina `new` (la web resta),
    e il motivo pure: il tag vecchio nel testo diventa il nuovo; se il testo non lo nomina, gli si aggiunge la nuova."""
    old, reason = pv["release"], pz["reason"] or ""
    pat = re.compile(r"(?<![A-Za-z0-9._-])" + re.escape(old) + r"(?![A-Za-z0-9_-]|\.[A-Za-z0-9])")
    reason = pat.sub(new, reason) if pat.search(reason) else M("tasks.tidy_carry_reason", reason=reason, new=new)
    con.execute("UPDATE pauses SET reason=?, prova=? WHERE n=?", (reason[:300], json.dumps({"release": new, "web": pv.get("web")}), pz["n"]))


def _superseding(con, tid):
    """L'ultima riga della regola 1 di un compito: (at, tag che lo supera), o None."""
    r = con.execute("SELECT at, build FROM tidy WHERE task=? AND rule=1 AND build IS NOT NULL ORDER BY at DESC, n DESC LIMIT 1", (tid,)).fetchone()
    return (r["at"], r["build"]) if r else None


def superseded_ready(con, cache=None):
    """1.115, 1.122: [(compito, tag)] dei compiti aperti da chiudere come superati. Un compito entra se la regola 1 l'ha
    portato sul tag (l'ultima sua riga), la pre-release `tag` ha una sua prova ok e niente lo tiene aperto: nessuna pausa
    aperta, nessuna prova da fare, nessuna pausa nuova, nessun passo della sessione dopo. Un altro compito chiuso verde sullo
    stesso tag non basta: le sue prove dicono del suo lavoro, non di questo."""
    out = []
    for r in con.execute("SELECT * FROM tasks WHERE state IN (%s)" % ",".join("?" * len(OPEN_STATES)), OPEN_STATES).fetchall():
        tid, sup = r["id"], _superseding(con, r["id"])
        if not sup or not r["project"]:
            continue
        at, tag = sup
        if con.execute("SELECT 1 FROM pauses WHERE task=? AND (resumed_at IS NULL OR at>?) UNION ALL "
                       "SELECT 1 FROM steps WHERE task=? AND at>? AND by_!='supervisor' LIMIT 1", (tid, at, tid, at)).fetchone() or prove_pending(con, tid):
            continue
        if con.execute("SELECT 1 FROM prove WHERE task=? AND build=? AND result='ok' AND superseded_at IS NULL", (tid, tag)).fetchone():
            out.append((tid, tag))
    return out


UNPROVEN_TAG_S = 24 * 3600
UNPROVEN_LOG_DAYS = 14
# 26/11/2026 (supervisor-standby-26-11): i tag che non sono un'uscita da provare (le edizioni per la directory) e la cartella
# che non cambia cio' che si prova (solo documenti); tasks.unproven_ignore_tags cambia i tag
UNPROVEN_IGNORE_TAGS = ["directory-*"]
UNPROVEN_DOCS_DIR = "docs/"


def _published_deploys(project):
    """Le uscite web di oggi del progetto: [at] dei `firebase deploy` che il relay ha visto (published-today.json)."""
    cm_, cfg = _cfg()
    if not cm_:
        return []
    try:
        d = json.loads((Path(cm_.expand((cfg.get("relay") or {}).get("dir") or "~/.cc-supervisor/relay")) / "published-today.json").read_text())
        root = cm_.expand((cfg.get("workspace") or {}).get("root") or "~")
        rel = os.path.relpath(str(project), root)
    except (OSError, ValueError, TypeError):
        return []
    return sorted(int(x["at"]) for x in d.get("items") or [] if isinstance(x, dict) and x.get("kind") == "deploy" and x.get("project") in (rel, str(project)) and x.get("at"))


def _unproven_ignore_tags():
    g = tasks_cfg().get("unproven_ignore_tags", UNPROVEN_IGNORE_TAGS)
    return [str(x) for x in g] if isinstance(g, list) else list(UNPROVEN_IGNORE_TAGS)


_OUTSIDE_DOCS = {}


def _outside_docs(project, h):
    """Il commit cambia almeno un file fuori da docs/ (un merge: rispetto al primo genitore)."""
    k = (str(project), h)
    if k not in _OUTSIDE_DOCS:
        r = _git(project, "diff-tree", "-r", "--root", "-m", "--first-parent", "--no-commit-id", "--name-only", h)
        files = [f for f in r.stdout.splitlines() if f.strip()]
        _OUTSIDE_DOCS[k] = r.returncode != 0 or any(not f.startswith(UNPROVEN_DOCS_DIR) for f in files)
    return _OUTSIDE_DOCS[k]


def unproven(con, now_=None):
    """1.118 (04/11/2026, la mattina con cinque pre-release e «Prova» vuota: la sessione aveva scritto la prova solo nei
    passi): i compiti aperti con un commit (l'id nel messaggio) uscito per la prima volta in una pre-release delle ultime
    24 ore (il primo tag che lo contiene; si dice il piu' nuovo) o, senza un tag, in una web di oggi (un deploy visto dal
    relay, il commit fra il deploy prima e questo, sul ramo di HEAD), ma senza una prova in vigore, senza una pausa aperta (di prova o d'altro: non in corso) e non gia' superati dalla
    regola 1.
    26/11/2026 (supervisor-standby-26-11): i tag di tasks.unproven_ignore_tags (default directory-*) non contano, e si contano solo
    i commit che cambiano qualcosa fuori da docs/.
    [{task, session, project, commit, kind: release|web, build, at}], una voce per compito: l'uscita piu' recente."""
    now_ = int(now_ or now())
    rows = con.execute("SELECT * FROM tasks WHERE state IN (%s) AND project IS NOT NULL" % ",".join("?" * len(OPEN_STATES)), OPEN_STATES).fetchall()
    by_proj = {}
    for r in rows:
        if _live_prove(con, r["id"]) or _superseding(con, r["id"]):
            continue
        if con.execute("SELECT 1 FROM pauses WHERE task=? AND resumed_at IS NULL", (r["id"],)).fetchone():
            continue   # in pausa (una prova, una scelta, un login): non e' in corso, la pausa dice gia' cosa aspetta
        by_proj.setdefault(r["project"], []).append(r)
    out = []
    for project, rs in by_proj.items():
        try:
            log = _git(project, "log", "--all", f"--since={UNPROVEN_LOG_DAYS}.days", "--format=%H%x09%ct%x09%s")
            if log.returncode != 0:
                continue
            commits = [(h, int(ct), subj) for h, ct, subj in (ln.split("\t", 2) for ln in log.stdout.splitlines() if ln.count("\t") >= 2)]
            tag_at = {t: int(ts) for t, ts in (x.split("\t") for x in _git(project, "for-each-ref", "--format=%(refname:short)\t%(creatordate:unix)", "refs/tags").stdout.splitlines() if "\t" in x)}
            ignore = _unproven_ignore_tags()
            tag_at = {t: at for t, at in tag_at.items() if not any(fnmatch.fnmatchcase(t, g) for g in ignore)}
        except (OSError, subprocess.SubprocessError, ValueError):
            continue
        deploys = _published_deploys(project)
        contains = {}
        for r in rs:
            mine = [(h, ct) for h, ct, subj in commits if re.search(r"(?<![\w-])" + re.escape(r["id"]) + r"(?![\w-])", subj)
                    and _outside_docs(project, h)]   # si contano solo i commit che cambiano qualcosa fuori da docs/
            if not mine:
                continue
            hit = None
            for h, ct in mine:   # una pre-release: il primo tag che contiene il commit e' delle ultime 24 ore; si dice il piu' nuovo
                if h not in contains:
                    contains[h] = [t for t in _git(project, "tag", "--contains", h).stdout.split() if t in tag_at]
                ts = [tag_at[t] for t in contains[h]]
                if ts and now_ - min(ts) <= UNPROVEN_TAG_S:
                    t = max(contains[h], key=lambda x: tag_at[x])
                    if not hit or tag_at[t] > hit["at"]:
                        hit = {"kind": "release", "build": t, "at": tag_at[t], "commit": h[:8]}
            for i, at in enumerate(deploys if not hit else []):   # una web, senza un tag: un commit nuovo in quel deploy
                prev = deploys[i - 1] if i else at - UNPROVEN_TAG_S
                h = next((h for h, ct in mine if prev < ct <= at and _git(project, "merge-base", "--is-ancestor", h, "HEAD").returncode == 0), None)
                if h:
                    hit = {"kind": "web", "build": None, "at": at, "commit": h[:8]}
            if hit:
                out.append({"task": r["id"], "session": r["session"], "project": project, **hit})
    return sorted(out, key=lambda x: (-x["at"], x["task"]))


def tidy_rows(con, since=0, rule=None, limit=None):
    """Le chiusure di `tidy` da `since`, dalla piu' recente: {task, short, kind, rule, text, at}."""
    q = "SELECT * FROM tidy WHERE at>=?" + (" AND rule=?" if rule else "") + " ORDER BY at DESC, n DESC" + (f" LIMIT {int(limit)}" if limit else "")
    out = []
    for x in con.execute(q, (since, rule) if rule else (since,)).fetchall():
        r = con.execute("SELECT * FROM tasks WHERE id=?", (x["task"],)).fetchone()
        out.append({"task": x["task"], "short": short_of(_contract_task(r)) if r else None, "kind": x["kind"], "rule": x["rule"], "text": x["text"], "at": x["at"]})
    return out


SILENCE_DEFAULT_S = 3 * 86400   # 1.159: --silenzio senza valore
SILENCE_REOPEN_S = 14 * 86400   # per 14 giorni un difetto sullo stesso progetto si propone collegato
SILENCE_FORBIDDEN_KINDS = ("release", "deploy", "push", "merge", "install", "payment", "send")
SILENCE_FORBIDDEN_RE = re.compile(
    r"\b(release|rilasci\w*|pre-?release|push\w*|deploy\w*|merg\w*|publish\w*|pubblic\w*|pagament\w*|payment\w*|pay\b|"
    r"fattur\w*|bonific\w*|invoice\w*|(invi\w*|mand\w*|spedi\w*|send\w*|mail\w*)\b[^.;]{0,30}\bclient\w*)", re.I)


def _dmhm(epoch):
    return time.strftime("%d/%m %H:%M", time.localtime(int(epoch)))


def parse_silence(args, verb):
    """1.159 (23/11/2026, supervisor-silenzio-assenso-23-11): --silenzio [DURATA|DATA], tolto da args. DURATA come 3d,
    48h, 90m; DATA come 2026-11-26 o 2026-11-26T18:00 (ora locale). Senza valore SILENCE_DEFAULT_S. L'epoca della
    scadenza, o None senza l'opzione."""
    flag = next((f for f in ("--silenzio", "--silence") if f in args), None)
    if flag is None:
        return None
    i = args.index(flag)
    raw = args[i + 1] if i + 1 < len(args) and re.fullmatch(r"\d+[dhm]|\d{4}-\d\d-\d\d(?:[T ]\d\d:\d\d)?", args[i + 1]) else None
    del args[i:i + (2 if raw else 1)]
    t = now()
    if raw is None:
        return t + SILENCE_DEFAULT_S
    m = re.fullmatch(r"(\d+)([dhm])", raw)
    if m:
        secs = int(m.group(1)) * {"d": 86400, "h": 3600, "m": 60}[m.group(2)]
    else:
        try:
            secs = int(time.mktime(time.strptime(raw.replace(" ", "T"), "%Y-%m-%dT%H:%M" if len(raw) > 10 else "%Y-%m-%d"))) - t
        except ValueError:
            secs = 0
    if secs < 3600 or secs > 60 * 86400:
        sys.exit(M("tasks.silence_bad", verb=verb, raw=raw))
    return t + secs


def silence_forbidden(task, what="", where=""):
    """Perche' il silenzio non vale per questo compito, o None. Mai per cio' che esce o costa: release, push, deploy, merge,
    pagamenti, invii a clienti (dal tipo di esito o dalle parole di titolo, esito atteso, cosa e dove)."""
    kind = str((task.get("outcome") or {}).get("kind") or "")
    if kind in SILENCE_FORBIDDEN_KINDS:
        return kind
    text = " ".join(str(x or "") for x in (task.get("title"), (task.get("outcome") or {}).get("expected"), what, where))
    m = SILENCE_FORBIDDEN_RE.search(text)
    return m.group(0).strip() if m else None


def _silence_recorded(con, kind, ref):
    return con.execute("SELECT outcome FROM silences WHERE kind=? AND ref=?", (kind, ref)).fetchone()


def silence_due(con, now_=None):
    """1.159: le carte e le prove col silenzio scaduto. Il compito si chiude solo col suo controllo verde: done, il giro della
    carta chiuso come «silenzio assenso» (mai un ok della persona: nessuna riga di approvals con by_), una riga in
    silences, la sessione e la master lo sanno. Rosso: resta aperto, si dice una volta. Una carta di scelta non scade.
    Le prove: quando ogni prova in vigore del compito e' ok o ha il silenzio scaduto. Torna [{task, kind, outcome, reason}]."""
    t = int(now_ or now())
    out = []
    for a in con.execute("SELECT a.*, t.state AS task_state FROM approvals a JOIN tasks t ON t.id=a.task WHERE a.by_ IS NULL AND a.closed_kind IS NULL "
                         "AND a.options IS NULL AND a.silence_until IS NOT NULL AND a.silence_until<=? ORDER BY a.n", (t,)).fetchall():
        if a["task_state"] != "awaiting_ok" or _silence_recorded(con, "ok", a["n"]):
            continue
        if con.execute("SELECT 1 FROM approvals WHERE task=? AND n>?", (a["task"], a["n"])).fetchone():
            continue   # c'e' gia' una risposta o una richiesta piu' nuova
        out.append(_silence_close(con, a["task"], "ok", a["n"], a["silence_until"], t))
    tids = [r["task"] for r in con.execute("SELECT DISTINCT p.task FROM prove p JOIN tasks t ON t.id=p.task WHERE p.superseded_at IS NULL "
                                           "AND p.result IS NULL AND p.silence_until IS NOT NULL AND p.silence_until<=? AND t.state IN (%s)"
                                           % ",".join("?" * len(OPEN_STATES)), (t, *OPEN_STATES)).fetchall()]
    for tid in tids:
        live = _live_prove(con, tid)
        due = [r for r in live if r["result"] is None]
        if any(r["result"] not in (None, "ok") for r in live) or any(not r["silence_until"] or r["silence_until"] > t for r in due):
            continue   # una prova che non va, o una ancora senza scadenza o non scaduta: decide la persona
        ref = max(r["n"] for r in due)
        if _silence_recorded(con, "prova", ref):
            continue
        out.append(_silence_close(con, tid, "prova", ref, max(r["silence_until"] for r in due), t))
    return out


def _silence_close(con, tid, kind, ref, until, t):
    row = get_task(con, tid)
    task = _contract_task(row)
    oe = outcome_errors(task)
    rc, tail = (2, "; ".join(oe)) if oe else run_check(task)
    reason = M("tasks.silence_reason", until=_dmhm(until))
    if rc == 0:
        if kind == "ok":
            con.execute("UPDATE approvals SET closed_kind='silence', closed_by=?, closed_reason=?, closed_at=? WHERE n=?",
                        (M("tasks.silence_by"), reason, t, ref))
        con.execute("INSERT INTO steps (task, at, by_, kind, text, next) VALUES (?,?,NULL,'silence',?,NULL)", (tid, t, reason[:500]))
        con.execute("INSERT INTO silences (task, project, kind, ref, until, at, outcome, reason) VALUES (?,?,?,?,?,?,?,?)",
                    (tid, row["project"], kind, ref, until, t, "done", reason))
        con.commit()
        done(con, tid, checked=(rc, tail))
        _tell(row, M("tasks.silence_done", task=tid, until=_dmhm(until)))
        return {"task": tid, "kind": kind, "outcome": "done", "reason": reason}
    why = (tail.splitlines() or [""])[-1][:300] or f"exit {rc}"
    con.execute("INSERT INTO silences (task, project, kind, ref, until, at, outcome, reason) VALUES (?,?,?,?,?,?,?,?)",
                (tid, row["project"], kind, ref, until, t, "red", why))
    con.execute("INSERT INTO steps (task, at, by_, kind, text, next) VALUES (?,?,NULL,'silence-red',?,NULL)", (tid, t, M("tasks.silence_red_step", until=_dmhm(until), why=why)[:500]))
    con.commit()
    _tell(row, M("tasks.silence_red", task=tid, until=_dmhm(until), why=why))
    return {"task": tid, "kind": kind, "outcome": "red", "reason": why}


def silence_set(con, tid, until):
    """1.159: mette (until) o toglie (None) il silenzio assenso su cio' che il compito aspetta adesso: la carta di ok aperta,
    altrimenti le sue prove ancora da fare. Le stesse regole di --silenzio. {task, on, silence_until, text} o {error}."""
    row = get_task(con, tid)
    if row["state"] not in OPEN_STATES:
        return {"error": f"task {tid}: already {row['state']}"}
    a = con.execute("SELECT * FROM approvals WHERE task=? AND by_ IS NULL AND closed_kind IS NULL ORDER BY n DESC LIMIT 1", (tid,)).fetchone()
    if row["state"] != "awaiting_ok" or (a and con.execute("SELECT 1 FROM approvals WHERE task=? AND n>?", (tid, a["n"])).fetchone()):
        a = None
    prove = [r for r in _live_prove(con, tid) if r["result"] is None]
    if not a and not prove:
        return {"error": M("tasks.silence_nothing", task=tid)}
    if until:
        if a and a["options"]:
            return {"error": M("tasks.silence_no_choice")}
        why = silence_forbidden(_contract_task(row), a["what"] if a else " ".join(r["fai"] for r in prove), a["where_"] if a else "")
        if why:
            return {"error": M("tasks.silence_forbidden", task=tid, why=why)}
    if a:
        con.execute("UPDATE approvals SET silence_until=? WHERE n=?", (until, a["n"]))
    else:
        con.executemany("UPDATE prove SET silence_until=? WHERE n=?", [(until, r["n"]) for r in prove])
    con.execute("UPDATE tasks SET updated_at=? WHERE id=?", (now(), tid))
    con.commit()
    text = M("tasks.silence_set", task=tid, until=_dmhm(until)) if until else M("tasks.silence_off", task=tid)
    return {"task": tid, "on": "ok" if a else "prova", "silence_until": until, "text": text}


def silences_since(con, since):
    """Le chiusure (e i rossi) per silenzio assenso dall'epoca `since`, dal piu' vecchio: per il recap del mattino."""
    rows = con.execute("SELECT s.*, t.title, t.contract FROM silences s LEFT JOIN tasks t ON t.id=s.task WHERE s.at>=? ORDER BY s.at, s.n", (since,)).fetchall()
    return [{"task": r["task"], "short": short_of(json.loads(r["contract"])["task"]) if r["contract"] else r["task"], "project": r["project"],
             "kind": r["kind"], "until": r["until"], "at": r["at"], "outcome": r["outcome"], "reason": r["reason"]} for r in rows]


def silence_defect_hint(con, project, ttype, t=None):
    """Un compito chiuso per silenzio assenso negli ultimi SILENCE_REOPEN_S sullo stesso progetto, a cui un difetto nuovo
    si puo' collegare (task add --defect-of): l'id del piu' recente, o None. Solo per un compito di tipo bug."""
    if ttype != "bug":
        return None
    r = con.execute("SELECT task FROM silences WHERE outcome='done' AND project=? AND at>=? ORDER BY at DESC, n DESC LIMIT 1",
                    (project, int(t or now()) - SILENCE_REOPEN_S)).fetchone()
    return r["task"] if r else None


def auto_close(con, hours=AUTO_CLOSE_H):
    """16/10/2026: i compiti aperti da piu' di `hours` ore, avviati e non in pausa, col controllo verde si chiudono da soli (lo stesso `done`:
    il controllo rieseguito, mai un giudizio). Un controllo rosso qui non conta come tentativo: resta com'era.
    Torna [(id, verde)] dei compiti controllati."""
    cutoff = now() - int(hours * 3600)
    out = []
    for r in con.execute("SELECT id, contract FROM tasks WHERE state IN (%s) AND created_at <= ? ORDER BY created_at"
                         % ",".join("?" * len(OPEN_STATES)), (*OPEN_STATES, cutoff)).fetchall():
        task = json.loads(r["contract"])["task"]
        if outcome_errors(task):   # P1: un controllo che non tocca l'esito non chiude niente da solo
            continue
        if prove_pending(con, r["id"]):   # 1.99: una prova da fare tiene aperto il compito: la persona deve ancora vederla
            continue
        # 28/11/2026 (supervisor-autoclose-prova-28-11): alle 03:41 tre compiti col controllo verde, nessuna prova e un esito
        # che chiedeva la prova della persona sono stati chiusi qui (uno in pausa --waits external): aspettano una prova
        # ok in vigore o la conferma della persona, anche in quella pausa. E un compito riaperto (supervisor-reopen-prove-28-11)
        # aspetta una prova nuova o una conferma nuova anche se l'esito non chiede la prova: chi l'ha riaperto ha detto di no
        if (needs_person_test(task) or reopen_last(con, r["id"])) and not person_test_ok(con, r["id"]):
            continue
        if open_card(con, r["id"]):   # 24/11/2026 (supervisor-autoclose-carta-24-11): e cosi' una carta di ok o di scelta senza risposta
            continue
        # 02/11 (chiusi alle 03:38 tre compiti approvati a lavoro non fatto): un controllo verde non dice che il lavoro c'e'.
        # Una pausa ferma il compito; un ok della persona non e' lavoro. `task done` a mano resta com'era.
        # Una pausa --waits external resta chiudibile: e' il controllo a dire che l'evento e' arrivato.
        if con.execute("SELECT 1 FROM pauses WHERE task=? AND resumed_at IS NULL AND COALESCE(waits, '') != 'external'", (r["id"],)).fetchone() or not ever_worked(con, r["id"]):
            continue
        rc, _ = run_check(task)
        if rc == 0:
            done(con, r["id"])
        out.append((r["id"], rc == 0))
    return out


# ------------------------------------------------------------------ impegni (22/10/2026, P2 e P3)
_CFG = []


def _cfg():
    if not _CFG:
        try:
            cm = _load("cm-config")
            _CFG.append((cm, cm.load(warn=False)))
        except Exception:   # noqa: BLE001 — senza config: inglese e default
            _CFG.append((None, {}))
    return _CFG[0]


def M(key, **kw):
    cm, cfg = _cfg()
    return cm.msg(cfg, key, **kw) if cm else key


def tasks_cfg():
    return (_cfg()[1].get("tasks") or {})


def stall_seconds():
    try:
        return float(tasks_cfg().get("stall_hours", STALL_HOURS)) * 3600
    except (TypeError, ValueError):
        return STALL_HOURS * 3600


def alerts_path():
    p = os.environ.get("CM_TASKS_ALERTS")
    return Path(p) if p else db_path().with_name("task-alerts.json")


def _plan_approved(con, plan):
    if not plan:
        return None
    r = con.execute("SELECT approved_by, approved_at FROM plans WHERE id=? AND approved_at IS NOT NULL", (plan,)).fetchone()
    return (r["approved_by"], r["approved_at"]) if r else None


def commitments(con, now_=None, git=True, stall_s=None, person=None):
    """P2: gli impegni — i compiti aperti con un ok registrato (approvals.by_) o un piano approvato, piu' quelli in
    awaiting_ok (approved false: la sessione aspetta la persona). Per ognuno eta' dall'ok, ultimo passo (stato, ok,
    esito, task step, pausa, amend: solo il registro — 22/10 00:43: un commit del progetto contava come passo di OGNI
    compito di quella cartella, e la vista dell'hook non coincideva con quella del CLI; `git` resta per compatibilita' e
    non fa niente), fermo da, prossimo passo (il --next dell'ultimo passo o dallo stato), chi aspetta chi, esito atteso,
    ultimo controllo noto, pausa, fermo (approvato, non in pausa, fermo da almeno stall_s). Fermi prima, poi dal piu' fermo."""
    now_ = int(now_ or now())
    stall_s = stall_seconds() if stall_s is None else stall_s
    person = person or M("tasks.person")
    out = []
    q = "SELECT * FROM tasks WHERE state IN (%s) ORDER BY created_at, id" % ",".join("?" * len(OPEN_STATES))
    for r in con.execute(q, OPEN_STATES).fetchall():
        task = json.loads(r["contract"])["task"]
        appr = con.execute("SELECT by_, at, what FROM approvals WHERE task=? AND by_ IS NOT NULL AND (what IS NULL OR what<>'confirmed') "
                           "ORDER BY n DESC LIMIT 1", (r["id"],)).fetchone()
        plan = _plan_approved(con, r["plan"])
        approved = bool(appr or plan)
        if not approved and r["state"] != "awaiting_ok":
            continue
        req = con.execute("SELECT what, where_, at FROM approvals WHERE task=? AND by_ IS NULL ORDER BY n DESC LIMIT 1", (r["id"],)).fetchone()
        approved_at = appr["at"] if appr else (plan[1] if plan else None)
        approved_by = appr["by_"] if appr else (plan[0] if plan else None)
        steps = [{"at": int(r["updated_at"] or r["created_at"] or 0), "kind": "state", "text": r["state"]}]
        if appr:
            steps.append({"at": int(appr["at"]), "kind": "approval", "text": appr["what"] or appr["by_"]})
        res = con.execute("SELECT outcome, reason, at FROM results WHERE task=? ORDER BY n DESC LIMIT 1", (r["id"],)).fetchone()
        if res:
            steps.append({"at": int(res["at"]), "kind": "result", "text": f"{res['outcome']}: {res['reason']}"})
        st = con.execute("SELECT at, kind, text, next FROM steps WHERE task=? ORDER BY n DESC LIMIT 1", (r["id"],)).fetchone()
        if st:
            steps.append({"at": int(st["at"]), "kind": st["kind"] or "step", "text": st["text"]})
        pz = con.execute("SELECT at, by_, reason, waits, since, recheck FROM pauses WHERE task=? AND resumed_at IS NULL ORDER BY n DESC LIMIT 1", (r["id"],)).fetchone()
        if pz:
            steps.append({"at": int(pz["at"]), "kind": "pause", "text": pz["reason"]})
        last = max(steps, key=lambda s: (s["at"], STEP_RANK.get(s["kind"], 3)))
        session = r["session"] or task["where"].get("session") or "master"
        if r["state"] == "awaiting_ok":
            waits = {"who": session, "on": "person"}
            nxt = M("tasks.next_ok", person=person, what=(req["what"] if req and req["what"] else "")).rstrip(": ")
        else:
            waits = {"who": "person", "on": session}
            nxt = M(f"tasks.next_{r['state']}", session=session, task=r["id"])
        if st and st["next"]:
            nxt = st["next"]
        if pz and pz["waits"] == "person":   # 1.77: in pausa per qualcosa che solo la persona puo' fare → «Per te» nell'app
            waits = {"who": session, "on": "person"}
        # 13/11/2026 (supervisor-fermi-prove-13-11): una prova da fare (nessun esito, non superata) aspetta la persona,
        # come in `task prove`: non e' fermo e non tocca alla sessione, e il prossimo passo dice quale prova
        pv = con.execute("SELECT n, build FROM prove WHERE task=? AND result IS NULL AND superseded_at IS NULL ORDER BY n", (r["id"],)).fetchall()
        if pv:
            waits = {"who": session, "on": "person"}
            nxt = M("tasks.next_prova", n=", ".join(str(x["n"]) for x in pv), build=pv[-1]["build"])
        idle = max(0, now_ - last["at"])
        out.append({"task": r["id"], "title": r["title"], "short": short_of(task), "project": r["project"], "session": r["session"], "state": r["state"],
                    "lane": r["lane"], "plan": r["plan"], "approved": approved, "approved_at": approved_at, "approved_by": approved_by,
                    "age_s": max(0, now_ - int(approved_at or r["created_at"] or now_)), "last_step": last, "idle_s": idle,
                    "next": nxt, "waits": waits,
                    "expected": (task.get("outcome") or {}).get("expected"), "outcome_kind": (task.get("outcome") or {}).get("kind"),
                    "check": {"outcome": res["outcome"], "at": int(res["at"])} if res else None,
                    "paused": {"reason": pz["reason"], "at": int(pz["since"] or pz["at"]), "by": pz["by_"], "waits": pz["waits"],
                               "recheck": pz["recheck"]} if pz else None,   # 1.88: waits person | external | null; 1.163 standby
                    "stalled": bool(approved and not pz and not pv and idle >= stall_s)})
    # 04/11/2026 (supervisor-impegni-fermi-sessione-04-11): la stessa regola di stall-check (0.8.115): un compito di una
    # sessione che da meno di stall_s ha fatto un passo o un esito su un compito qualsiasi, o un commit nelle cartelle
    # dei suoi compiti, non e' fermo: e' in coda dietro una sessione al lavoro. Home, hook della master e `task impegni`
    act, cache = {}, {}
    for x in out:
        if x["stalled"] and x["session"]:
            if x["session"] not in act:
                projects = [r["project"] for r in con.execute("SELECT project FROM tasks WHERE session=? AND state IN (%s)"
                                                              % ",".join("?" * len(OPEN_STATES)), (x["session"], *OPEN_STATES)).fetchall()]
                act[x["session"]] = session_activity(con, x["session"], projects, cache)
            if now_ - act[x["session"]] < stall_s:
                x["stalled"] = False
    out.sort(key=lambda x: (not x["stalled"], -x["idle_s"], x["task"]))
    return out


# ------------------------------------------------------------------ fase A del 01/11/2026 (contratto 1.99)
UNDO_VALUES = {"si": "si", "sì": "si", "yes": "si", "no": "no", "in-parte": "in-parte", "partly": "in-parte"}
INFO_MAX = 300
CAUSE_MAX = 120
SNOOZE_DEFAULT_H = 24
# Dove si puo' fare, se la sessione non l'ha detto: un accesso, un'impronta o un pannello vogliono il PC
AT_PC_RE = re.compile(r"\b(login|log in|accedi|accesso|accessi|password|credenzial\w*|impronta|fingerprint|pannello|panel|al pc|sul pc|at the pc|on the pc)\b", re.I)


def parse_undo(args, verb):
    """(undo, undo_how) da --undo e --undo-how; esce con il motivo su un valore sconosciuto o su un come senza un se."""
    undo, how = _opt(args, "--undo"), _opt(args, "--undo-how")
    if undo is not None and str(undo).strip().lower() not in UNDO_VALUES:
        sys.exit(f"task {verb}: --undo takes si, no or in-parte")
    if how is not None and undo is None:
        sys.exit(f"task {verb}: --undo-how goes with --undo")
    if how is not None and len(how) > INFO_MAX:
        sys.exit(f"task {verb}: --undo-how over {INFO_MAX} characters")
    return (UNDO_VALUES[str(undo).strip().lower()] if undo is not None else None), (" ".join(how.split()) if how else None)


def silence_ok(task, approval=None, prove=None):
    """1.160 (23/11/2026): se il silenzio assenso si puo' mettere su questa carta (approval, la riga aperta) o su queste
    prove, con le stesse regole di silence_set e di --silenzio: mai per una scelta fra opzioni, mai per cio' che esce o
    costa. L'app mostra «Dai per risolto se tace» solo quando e' vero, senza una regola sua."""
    if approval is not None:
        if approval["options"]:
            return False
        return not silence_forbidden(task, approval["what"] or "", approval["where_"] or "")
    return not silence_forbidden(task, " ".join(str(r["fai"] or "") for r in prove or []), "")


def _contract_task(row):
    return json.loads(row["contract"])["task"]


def _live_prove(con, tid):
    """Le prove in vigore di un compito: quelle non ritirate da una build nuova."""
    return con.execute("SELECT * FROM prove WHERE task=? AND superseded_at IS NULL ORDER BY n", (tid,)).fetchall()


def prove_pending(con, tid):
    """Le prove in vigore che non sono ok."""
    return [r for r in _live_prove(con, tid) if r["result"] != "ok"]


FILES_MAX = 12


def parse_files(raw, project=None, verb="wait-ok"):
    """1.137 (12/11/2026, supervisor-attesa-allegati-12-11, il maintainer: «il link alle sezioni per la verifica e la scelta non
    aiutano se questa sezione non contiene anche le immagini per poter scegliere»): --files «a.png,b.png» → [{path, name,
    mime, size, kind}]. Un percorso relativo vale dalla cartella del compito, poi dalla cartella corrente; ogni file deve
    esistere. kind: image | document | other. Esce con il motivo."""
    import mimetypes
    out, seen = [], set()
    for x in [x.strip() for x in str(raw or "").split(",") if x.strip()]:
        p = os.path.expanduser(x)
        if not os.path.isabs(p):
            cand = [os.path.join(project, p)] if project else []
            p = next((c for c in cand if os.path.isfile(c)), os.path.abspath(p))
        p = os.path.realpath(p)
        if not os.path.isfile(p):
            sys.exit(f"task {verb} --files: {x} is not a file")
        if p in seen:
            continue
        seen.add(p)
        mime = mimetypes.guess_type(p)[0] or "application/octet-stream"
        kind = "image" if mime.startswith("image/") else "document" if (mime.startswith("text/") or mime in DOC_MIMES or p.rsplit(".", 1)[-1].lower() in DOC_EXTS) else "other"
        out.append({"path": p, "name": os.path.basename(p), "mime": mime, "size": os.path.getsize(p), "kind": kind})
    if not out:
        sys.exit(f"task {verb} --files: the paths of the files, separated by commas")
    if len(out) > FILES_MAX:
        sys.exit(f"task {verb} --files: at most {FILES_MAX} files")
    return out


DOC_MIMES = ("application/pdf", "application/json")
DOC_EXTS = ("pdf", "md", "html", "htm", "txt", "csv", "doc", "docx", "odt", "rtf", "xls", "xlsx", "ods", "ppt", "pptx", "odp", "svg")


def files_of(raw):
    """La colonna files (JSON) come lista; None se vuota o illeggibile."""
    try:
        v = json.loads(raw) if raw else None
    except ValueError:
        return None
    return v if isinstance(v, list) and v else None


def open_files(con):
    """1.137: i percorsi dei file delle richieste aperte (ok e scelte in attesa, prove da fare di compiti aperti): la lettura
    `file` del relay serve questi e nessun altro fuori dalle trascrizioni."""
    out = set()
    for r in con.execute("SELECT a.files FROM approvals a JOIN tasks t ON t.id=a.task WHERE a.by_ IS NULL AND t.state='awaiting_ok' AND a.files IS NOT NULL"):
        out |= {f.get("path") for f in files_of(r["files"]) or [] if isinstance(f, dict)}
    q = "SELECT p.files FROM prove p JOIN tasks t ON t.id=p.task WHERE p.superseded_at IS NULL AND p.result IS NULL AND p.files IS NOT NULL AND t.state IN (%s)" % ",".join("?" * len(OPEN_STATES))
    for r in con.execute(q, OPEN_STATES):
        out |= {f.get("path") for f in files_of(r["files"]) or [] if isinstance(f, dict)}
    return {p for p in out if p}


def archived_files(con, now_=None):
    """1.142 (12/11/2026, supervisor-file-scheda-chiusa-12-11: una scelta gia' fatta si apriva senza le immagini): i
    percorsi dichiarati dalle richieste e dalle prove degli ultimi ARCHIVE_DAYS giorni, anche risposte o chiuse, la
    stessa finestra in cui `attesa` con archive le ritrova. {path: at della richiesta piu' recente che lo dichiara}."""
    since = int(now_ or now()) - ARCHIVE_DAYS * 86400
    out = {}
    for tbl in ("approvals", "prove"):
        for r in con.execute(f"SELECT files, at FROM {tbl} WHERE files IS NOT NULL"):
            for f in files_of(r["files"]) or []:
                p = f.get("path") if isinstance(f, dict) else None
                if p:
                    out[p] = max(out.get(p, 0), int(r["at"] or 0))
    return {p: at for p, at in out.items()}, since


def build_channels(project, name, cache=None):
    """13/11/2026 (supervisor-prove-canali-13-11): i canali di una build, dal nome: «web» (web-0.2.N …), «app» (la
    pre-release Android: auto-…, app-…, un tag del progetto che non e' una versione, un «0.2.N» nudo dove i tag finiscono con
    lo sha), «tag» (vX.Y.Z, o X.Y.Z nudo altrove). Un nome con piu' parti («web-0.2.2132 · app-0.2.2129») ha piu' canali; uno
    che non si riconosce nessuno (set vuoto)."""
    cache = {} if cache is None else cache
    out = set()
    for part in re.split(r"\s*[·,+&]\s*|\s+e\s+|\s+and\s+", str(name or "").strip()):
        part = part.strip()
        if not part:
            continue
        low = part.lower()
        if low.startswith("web-") or low.startswith("web "):
            out.add("web")
        elif low.startswith("auto-") or low.startswith("app-") or low.startswith("app "):
            out.add("app")
        elif re.fullmatch(r"v\d+\.\d+\.\d+(?:[-+.][\w.-]+)?", low):
            out.add("tag")
        elif re.fullmatch(r"\d+\.\d+\.\d+", low):
            ok = bool(project) and Path(str(project)).is_dir()
            out.add("app" if ok and _count_scheme(project, cache) else "tag")
        elif project and Path(str(project)).is_dir() and part in dict(_tags_of(project, cache)):
            out.add("app")
    return out


def prova_root(r):
    """26/12/2026 (supervisor-prova-nuova-build-26-12): il numero con cui la prova e' nata. Una build nuova le da' una riga nuova;
    da questo numero viene l'id della sua voce, che cosi' resta lo stesso (link, avvisi, voci gia' dette alla master)."""
    return r["root"] or r["n"]


SAME_PROVA_S = 3600   # le prove di un compito si registrano una dopo l'altra: la prima ritira anche le altre della build di prima


def _same_prova(con, tid, build, dove, fai, t):
    """La riga di cui questa e' la stessa prova su un'altra build: stesso dove e stesso fai, versioni e nomi di build a parte,
    senza esito, in vigore o ritirata da poco. None per una prova diversa, e dopo un esito («Non va»: la persona la rifa')."""
    def plain(b, *xs):
        return [re.sub(r"(?<![\w.])v?\d+\.\d+\.\d+(?![\w]|\.\d)", "§", str(x or "").replace(b, "§")).casefold() for x in xs]
    want = plain(build, dove, fai)
    for r in con.execute("SELECT * FROM prove WHERE task=? ORDER BY n DESC", (tid,)):
        if plain(r["build"], r["dove"], r["fai"]) == want:
            return r if r["result"] is None and t - (r["superseded_at"] or t) <= SAME_PROVA_S else None
    return None


def prova_keys(con, tid):
    """Le prove da fare del compito, una chiave ciascuna che non cambia con la build: chi le ha gia' dette le riconosce."""
    S_ = _load("cm-relay-state")
    return [S_.wid("prova", tid, prova_root(r)) for r in _live_prove(con, tid) if r["result"] is None]


def prova_task_of(con, i):
    """Il compito della voce di prova con questo id, anche di una riga ritirata da una build nuova; None se non e' di nessuna."""
    S_ = _load("cm-relay-state")
    return next((r["task"] for r in con.execute("SELECT task, n FROM prove ORDER BY n DESC") if S_.wid("prova", r["task"], r["n"]) == i), None)


def prova_add(con, tid, build, dove, fai, atteso, by=None, files=None):
    """Una prova per la persona. Per versione: una build nuova ritira quelle di prima del compito sullo stesso canale (un ok
    su una build vecchia non dice niente della nuova); stessa build, dove e fai sostituisce. 13/11: la web e la pre-release
    Android sono canali diversi e una non ritira l'altra (la prova n. 685 dell'app aveva ritirato la n. 673 della web); un
    nome di cui non si sa il canale ritira e si fa ritirare come prima. Nessun esito: quello nasce solo da prove_mark."""
    row = get_task(con, tid)
    if row["state"] not in OPEN_STATES:
        sys.exit(f"task {tid}: already {row['state']}")
    build, dove, fai, atteso = (" ".join(str(x).split()) for x in (build, dove, fai, atteso))
    build = normalize_build(row["project"], build)   # 13/11: «app-0.2.2135 (dc88527b)» → il tag della pre-release
    if not (1 <= len(build) <= 80 and 1 <= len(dove) <= 80 and 1 <= len(fai) <= INFO_MAX and 1 <= len(atteso) <= INFO_MAX):
        sys.exit(f"task prova: --build and --dove 1-80 characters, --fai and --atteso 1-{INFO_MAX}")
    t = now()
    same = _same_prova(con, tid, build, dove, fai, t)   # 26/12: la stessa prova tiene la sua voce e la sua ora, come in tidy
    cache, ch = {}, None
    for r in con.execute("SELECT n, build, dove, fai FROM prove WHERE task=? AND superseded_at IS NULL", (tid,)).fetchall():
        if r["build"] == build:
            gone = r["dove"] == dove and r["fai"] == fai
        else:
            ch = build_channels(row["project"], build, cache) if ch is None else ch
            old_ch = build_channels(row["project"], r["build"], cache)
            gone = not ch or not old_ch or bool(ch & old_ch)
        if gone:
            con.execute("UPDATE prove SET superseded_at=? WHERE n=?", (t, r["n"]))
    cur = con.execute("INSERT INTO prove (task, build, dove, fai, atteso, at, by_, files, root) VALUES (?,?,?,?,?,?,?,?,?)",
                      (tid, build, dove, fai, atteso, same["at"] if same else t, by, json.dumps(files, ensure_ascii=False) if files else None,
                       prova_root(same) if same else None))
    con.execute("INSERT INTO steps (task, at, by_, kind, text, next) VALUES (?,?,?,?,?,NULL)", (tid, t, by, "prova", f"{build} · {dove}: {fai}"[:500]))
    con.execute("UPDATE tasks SET updated_at=? WHERE id=?", (t, tid))
    con.commit()
    return cur.lastrowid


def prova_info(con, n):
    """La prova `n` se si puo' ancora toccare: in vigore, di un compito aperto. Altrimenti None."""
    r = con.execute("SELECT p.*, t.state AS task_state FROM prove p JOIN tasks t ON t.id=p.task WHERE p.n=? AND p.superseded_at IS NULL", (n,)).fetchone()
    return r if r and r["task_state"] in OPEN_STATES else None


def prove_mark(con, ids, result, by, where, text=None, origin="relay"):
    """L'esito di una o piu' prove. La chiamano il relay, per un tocco su un dispositivo (op prova), e dal 04/11 `task ok
    --inbox|--pin` (answer), con lo stesso controllo dell'ok di una carta: nessun'altra strada dalla CLI. Tutto o niente. Quando tutte le prove in vigore di un compito
    sono ok, registra la conferma della persona: e' quella che `task confirmed` legge. Torna {error} o {complete: [compiti]}."""
    rows = []
    for n in ids:
        r = prova_info(con, n)
        if r is None or (result == "ok" and r["result"] == "ok"):
            return {"error": n}
        rows.append(r)
    t = now()
    for r in rows:
        if result == "ko" and r["result"] == "ok":
            # 28/11/2026 (supervisor-ko-su-prova-ok-28-11): un «non va» dopo l'ok. L'ok resta nella storia (un passo dice chi e
            # quando) e, come per una riapertura, le conferme scritte prima non contano piu' (una riga di reopens): settle,
            # resettle e auto-close aspettano una prova nuova ok o una conferma nuova della persona
            was_at = time.strftime("%d/%m %H:%M", time.localtime(r["result_at"] or t))
            con.execute("INSERT INTO steps (task, at, by_, kind, text, next) VALUES (?,?,?,'step',?,NULL)",
                        (r["task"], t, by, M("tasks.prova_ok_ko", n=r["n"], was_by=r["result_by"] or "?", was_at=was_at, why=" ".join(str(text or "").split()))[:500]))
            con.execute("INSERT INTO reopens (task, at, by_, was, why, approval_n) VALUES (?,?,?,'prova-ok',?,(SELECT COALESCE(MAX(n), 0) FROM approvals))",
                        (r["task"], t, by, text))
        con.execute("UPDATE prove SET result=?, result_at=?, result_by=?, result_text=? WHERE n=?", (result, t, by, text, r["n"]))
    complete = []
    if result == "ok":
        for tid in sorted({r["task"] for r in rows}):
            if not prove_pending(con, tid):
                nums = ", ".join(str(x["n"]) for x in _live_prove(con, tid))
                con.execute("INSERT INTO approvals (task, plan, by_, at, text, what, where_) VALUES (?,?,?,?,?,'confirmed',NULL)",
                            (tid, get_task(con, tid)["plan"], by, t, f"{by}, {time.strftime('%d/%m %H:%M', time.localtime(t))}: prove {nums} ok ({where}) (origin {origin})"))
                complete.append(tid)
    con.commit()
    for tid in sorted({r["task"] for r in rows}):
        request_seen(get_task(con, tid), [f for r in rows if r["task"] == tid for f in files_of(r["files"]) or []], "prova")
    return {"complete": complete}


def prova_retire(con, n, by, where, reason=None):
    """1.140 (12/11/2026, supervisor-prova-ritirata-12-11; il maintainer: una prova «segnalata» in Verifica non si poteva
    chiudere): «Non serve piu'». Una prova in vigore di un compito aperto, senza esito o segnalata, esce come superata e
    mai confermata (result «ritirata», superseded_at): non e' piu' fra le prove da fare ne' fra quelle che non vanno, un
    passo lo dice col motivo, il compito resta aperto. Nessuna conferma: le altre prove restano com'erano. {task} o
    {error: n}."""
    r = prova_info(con, n)
    if r is None or r["result"] == "ok":
        return {"error": n}
    t = now()
    reason = " ".join(str(reason or "").split())[:INFO_MAX] or None
    con.execute("UPDATE prove SET result='ritirata', result_at=?, result_by=?, result_text=?, superseded_at=? WHERE n=?", (t, by, reason, t, n))
    text = M("tasks.prova_retired", n=n, by=by, where=where, reason=f": {reason}" if reason else "")
    con.execute("INSERT INTO steps (task, at, by_, kind, text, next) VALUES (?,?,?,'step',?,NULL)", (r["task"], t, by, text[:500]))
    con.execute("UPDATE tasks SET updated_at=? WHERE id=?", (t, r["task"]))
    con.commit()
    request_seen(get_task(con, r["task"]), files_of(r["files"]), "prova")
    return {"task": r["task"], "left": len(prove_pending(con, r["task"]))}


def root_session():
    return str((_cfg()[1].get("workspace") or {}).get("root_session_name") or "master")


def _cm_bin():
    """Il supervisor per gli avvisi staccati, o None. 04/11/2026 17:38: una suite con un registro temporaneo (CM_TASKS_DB) e
    senza CM_TASK_TALK_BIN mandava «card approved … go on» alla master vera (socket e caselle reali): con un registro di
    prova nessun avviso esce senza un supervisor finto dichiarato."""
    fake = os.environ.get("CM_TASK_TALK_BIN")
    if fake:
        return fake
    return None if os.environ.get("CM_TASKS_DB") else str(HERE / "supervisor")


def _talk(name, text, cwd=""):
    """Un avviso staccato: chi chiude o non chiude un compito non aspetta nessuno. Sessione chiusa: resta in casella.
    `cwd` (12/12/2026, supervisor-via-sessione-chiusa-12-12): la cartella del compito, cosi' anche una sessione mai
    aperta, che il registro non conosce, lo trova nella casella quando parte (talk --inbox-cwd)."""
    exe = _cm_bin()
    if exe is None:
        return
    try:
        subprocess.Popen([exe, "talk", name, text, "--no-wait", *(["--inbox-cwd", cwd] if cwd else [])],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


def _tell(row, text):
    """La sessione del compito e la master."""
    where = _contract_task(row).get("where") or {}
    sess = row["session"] or where.get("session")
    for name in dict.fromkeys(x for x in (sess, root_session()) if x):
        _talk(name, text, str(where.get("project") or "") if name == sess else "")


def settle(con, tid):
    """Dopo l'ultima prova ok: il controllo decide. Verde: chiude con done. Rosso: resta aperto, lo dice, nessun tentativo
    speso (la persona ha fatto la sua parte: non e' un fallimento della sessione) e la pausa per la persona si chiude, il
    prossimo passo e' della sessione. (exit, testo)."""
    row = get_task(con, tid)
    live = _live_prove(con, tid)
    if row["state"] not in OPEN_STATES:
        return 3, f"task settle {tid}: already {row['state']}"
    # 1.107: una pausa di prova chiusa con «Tutto va» (decisione provato) non ha righe di prova: vale la conferma della persona
    confirmed = person_confirmed(con, tid)   # 28/11 (supervisor-reopen-prove-28-11): scritta dopo l'ultima riapertura
    if (live and any(r["result"] != "ok" for r in live)) or (not live and not confirmed):
        return 3, f"task settle {tid}: not every test is ok"
    task = _contract_task(row)
    oe = outcome_errors(task)
    rc, tail = (2, "; ".join(oe)) if oe else run_check(task)
    if rc == 0:
        done(con, tid, checked=(rc, tail))
        _tell(row, M("tasks.prove_closed", task=tid))
        return 0, f"{tid}: green — every test ok, check green"
    why = (tail.splitlines() or [""])[-1][:300] or f"exit {rc}"
    t = now()
    con.execute("UPDATE pauses SET resumed_at=? WHERE task=? AND resumed_at IS NULL", (t, tid))
    con.execute("INSERT INTO steps (task, at, by_, kind, text, next) VALUES (?,?,NULL,'prova-red',?,?)", (tid, t, why, M("tasks.prove_red_next")))
    con.execute("UPDATE tasks SET updated_at=? WHERE id=?", (t, tid))
    con.commit()
    _tell(row, M("tasks.prove_red", task=tid, why=why))
    return 1, f"{tid}: red — every test ok, check exit {rc}: {why}; the task stays open"


# 27/11/2026 (supervisor-rossi-ricontrollo-27-11): `task resettle`, i rossi con tutte le prove ok ricontrollati dalla
# guardia. In un file suo: cm-tasks.py e' vicino al tetto di 256 KiB dei file del plugin
_PART_RESETTLE = HERE / "cm-tasks-resettle.py"
exec(compile(_PART_RESETTLE.read_text(encoding="utf-8"), str(_PART_RESETTLE), "exec"))
# 28/11/2026 (supervisor-autoclose-prova-28-11): la prova della persona prima di una chiusura da sola, e `task reopen`
_PART_CLOSING = HERE / "cm-tasks-closing.py"
exec(compile(_PART_CLOSING.read_text(encoding="utf-8"), str(_PART_CLOSING), "exec"))
# 27/12/2026 (supervisor-lavori-per-aree-27-12): i lavori di una sessione per area, la fila, i file (contratto 1.184)
_PART_WORKS = HERE / "cm-tasks-works.py"
exec(compile(_PART_WORKS.read_text(encoding="utf-8"), str(_PART_WORKS), "exec"))
# 28/12/2026 (supervisor-rimisura-28-12): un controllo con una data su un lavoro chiuso (contratto 1.191)
_PART_REMEASURE = HERE / "cm-tasks-remeasure.py"
exec(compile(_PART_REMEASURE.read_text(encoding="utf-8"), str(_PART_REMEASURE), "exec"))
# 28/12/2026 (supervisor-schede-urgenti-28-12): la scheda urgente (contratto 1.193)
_PART_URGENT = HERE / "cm-tasks-urgent.py"
exec(compile(_PART_URGENT.read_text(encoding="utf-8"), str(_PART_URGENT), "exec"))


PROVE_RANGE_RE = re.compile(r"#?(\d{1,12})(?:-#?(\d{1,12}))?")
PROVE_RANGE_MAX = 200


def parse_prove(s):
    """«72-80,85» o «#72,#73» → [72, …, 80, 85]; esce con il motivo su un valore sbagliato."""
    out = []
    for part in str(s or "").replace(" ", "").split(","):
        m = PROVE_RANGE_RE.fullmatch(part)
        if not m:
            sys.exit(f"task ok: --prove takes numbers and ranges, as 72-80,85 (not {part!r})")
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        if b < a or b - a >= PROVE_RANGE_MAX:
            sys.exit(f"task ok: --prove range {part} is backwards or over {PROVE_RANGE_MAX}")
        out += range(a, b + 1)
    return list(dict.fromkeys(out))


def _person_pause(con, tid):
    pz = con.execute("SELECT * FROM pauses WHERE task=? AND resumed_at IS NULL ORDER BY n DESC LIMIT 1", (tid,)).fetchone()
    return pz if pz and pz["waits"] == "person" else None


def answer_plan(con, tids, ok_at=None, choice=None, prove_ids=None, ko=None):
    """04/11/2026 17:23 (the maintainer from the phone: «se approvo da sessione o da sezioni come prova decidi etc deve essere
    equivalente, non posso approvare in un punto e doverlo rifare altrove»): cosa vale una risposta della persona scritta in
    chat, per ogni voce che aspetta lei, prima di scrivere niente. Le voci sono quelle che l'app mostra: la carta di un ok
    (Approva, o una scelta), le prove in vigore (Prova), la pausa per la persona (Decidi, Tutto va / Non va). Un ok non
    allarga: valgono i compiti nominati, le prove nominate o, senza --prove, solo quelle scritte prima del messaggio (una
    prova nata dopo non e' stata vista). Esce con il motivo quando la risposta puo' valere per voci con effetti diversi:
    la sessione lo chiede alla persona. Torna [{task, row, card, prove, newer, pause, prova_pause}]."""
    prove_ids = list(prove_ids or [])
    by_task = {}
    for n in prove_ids:
        r = prova_info(con, n)
        if r is None:
            sys.exit(f"task ok: test {n} is not open (retired by a new build, or its task is closed)")
        by_task.setdefault(r["task"], []).append(r)
    tids = list(dict.fromkeys(list(tids) + sorted(by_task)))
    if not tids:
        sys.exit("task ok: name the task (ID) or the tests (--prove 72-80)")
    plan = []
    for tid in tids:
        row = get_task(con, tid)
        if row["state"] not in OPEN_STATES:
            sys.exit(f"task ok {tid}: already {row['state']}: nothing waits for an answer")
        card = row["state"] == "awaiting_ok"
        pending = prove_pending(con, tid)
        if tid in by_task:
            # 28/11/2026 (supervisor-ko-su-prova-ok-28-11): un «non va» vale anche su una prova gia' ok (alle 15:48 `task ok
            # --ko` sulla 1461 rispondeva «no test and no pause waits»); un ok su una prova gia' ok resta da saltare
            prove = [r for r in by_task[tid] if ko is not None or r["result"] != "ok"]
            newer = []
        else:
            prove = [r for r in pending if ok_at is None or r["at"] <= ok_at]
            newer = [r for r in pending if ok_at is not None and r["at"] > ok_at]
        pz = _person_pause(con, tid)
        if ko is not None and not prove and not pz and tid not in by_task:   # 28/11: niente da fare, le prove ok in vigore
            prove = [r for r in _live_prove(con, tid) if r["result"] == "ok"]
        if ko is not None and card:
            sys.exit(f"task ok {tid}: --ko is the answer to a test or a pause, not to a card: a «no» to the card is the session's to act on (it tells the person and changes or cancels the task)")
        opts = request_options(con, tid) if card else []
        if opts and choice is None:
            sys.exit(f"task ok {tid}: the card asks for a choice ({', '.join(opts)}): --choice, or ask the person which one")
        if opts and choice not in opts:
            sys.exit(f"task ok {tid}: choice {choice} not among {', '.join(opts)}")
        plan.append({"task": tid, "row": row, "card": card, "options": opts, "prove": prove, "newer": newer, "pause": pz,
                     "prova_pause": bool(pz and prova_of(pz, row["project"]))})
    if choice is not None and not any(x["options"] for x in plan):
        sys.exit("task ok: --choice given, but no card among these tasks asks for a choice")
    if choice is not None and sum(1 for x in plan if x["options"]) > 1:
        sys.exit("task ok: --choice for more than one card: one choice answers one question; answer them one at a time")
    if ko is not None:
        if not any(x["prove"] or x["pause"] for x in plan):
            sys.exit("task ok --ko: no test and no pause waits for the person on these tasks")
        if sum(len(x["prove"]) for x in plan) > 1 and not prove_ids:
            sys.exit("task ok --ko: more than one test is open; name the one that does not work (--prove N): the others are not «no»")
    return plan


def awaiting_person(con, session=None):
    """Le voci che aspettano una risposta della persona, per l'hook del prompt: [(task, che cosa)]. `session` None = tutte
    (la master), altrimenti quelle della sessione (un nome o i suoi nomi, session_matches). La stessa lettura dell'app: carta,
    prove in vigore, pausa per la persona."""
    out, names, live = [], _names(session), []
    for row in con.execute("SELECT * FROM tasks WHERE state IN (%s) ORDER BY updated_at DESC" % ",".join("?" * len(OPEN_STATES)), OPEN_STATES).fetchall():
        sess = row["session"] or (_contract_task(row).get("where") or {}).get("session")
        if names is not None and not session_matches(sess, names, live):
            continue
        tid = row["id"]
        if row["state"] == "awaiting_ok":
            opts = request_options(con, tid)
            out.append((tid, ("choice " + "|".join(opts)) if opts else "ok"))
            continue
        pend = prove_pending(con, tid)
        if pend:
            out.append((tid, "prove " + ",".join(str(r["n"]) for r in pend)))
            continue
        pz = _person_pause(con, tid)
        if pz:
            out.append((tid, "pause: " + " ".join(str(pz["reason"]).split())[:60]))
    return out


# 02/12/2026 (sup-scheda-aperta-in-sessione-02-12; il maintainer dall'app alle 12:22: «Il suggerimento del modulo nuovo è
# superato. Era stato già approvato in chat, ma continua ad apparire»). Una sessione del secondo account aveva una scheda di
# scelta aperta; alle 11:23 /clear, alle 11:46 l'ok della persona dall'app. Il messaggio dell'app arriva a una sessione di qui
# per il suo socket, come messaggio di un'altra sessione, e li' l'hook del prompt non aggiunge niente: nella conversazione nuova
# la scheda non c'era, l'ok non e' stato registrato e la scheda e' rimasta nell'app. Ora una riga per scheda aperta: l'hook a
# ogni messaggio scritto nella sessione e all'avvio (anche dopo /clear), il relay dentro il messaggio dell'app, fra
# CARDS_TAG e CARDS_END; chi legge le parole della persona (la chat dell'app, il registro, il giro degli host) toglie il blocco.
CARDS_TAG, CARDS_END = "[cards]", "[/cards]"
CARD_WHAT_MAX, CARD_WHAT_SHORT, CARDS_MAX = 140, 60, 6


def has_cards_block(text):
    """Il testo finisce col blocco delle schede del relay (un messaggio dell'app)."""
    t = str(text or "").rstrip()
    return t.endswith(CARDS_END) and f"\n{CARDS_TAG}\n" in t


def open_cards(con, session=None):
    """Le schede aperte (ok o scelta) che aspettano la persona, delle sessioni `session` (un nome o i suoi nomi; None: tutte),
    la piu' recente prima: [{task, session, card, what, options, advice}]. Una scheda e' quella dell'app: il compito in
    awaiting_ok e la sua ultima richiesta senza risposta ne' chiusura (open_card), con il card_id che l'app mostra."""
    names, live, out = _names(session), [], []
    for row in con.execute("SELECT * FROM tasks WHERE state='awaiting_ok' ORDER BY updated_at DESC").fetchall():
        sess = row["session"] or (_contract_task(row).get("where") or {}).get("session")
        if names is not None and not session_matches(sess, names, live):
            continue
        r = open_card(con, row["id"])
        if r is None:
            continue
        c = card_of(con, row["id"])
        out.append({"task": row["id"], "session": sess, "card": (c or {}).get("card_id") or "", "what": r["what"],
                    "options": json.loads(r["options"]) if r["options"] else None, "advice": advice_of(r["advice"])})
    return out


def card_lines(cards, inbox=None, remote=False, short=False, session=""):
    """Una riga per scheda: id, compito, che cosa chiede, opzioni e consigliata, e come registrare la risposta della persona.
    Con `inbox` il comando `task ok` esatto che cita quel messaggio; senza (all'avvio, dopo /clear) lo stesso comando con il
    posto per l'id del messaggio; `remote` (una sessione su un altro host, dove la CLI non c'e') la riga «Ok della persona: …»
    che registra il giro degli host. `short`: che cosa chiede, piu' corto (il tetto del contesto del prompt). Al massimo
    CARDS_MAX schede, poi quante altre."""
    out, cap = [], (CARD_WHAT_SHORT if short else CARD_WHAT_MAX)
    for c in cards[:CARDS_MAX]:
        what = " ".join(str(c.get("what") or "").split())
        what = what if len(what) <= cap else what[:cap - 1].rstrip() + "…"
        adv = c.get("advice") or {}
        if c.get("options"):
            head = M("tasks.card_line_choice", card=c["card"], task=c["task"], what=what, options=" | ".join(f"«{o}»" for o in c["options"]),
                     rec=adv.get("option") or M("tasks.card_rec_none"))
        else:
            rec = M("tasks.card_rec_none") if not adv else M("tasks.card_rec_no" if adv.get("approve") is False else "tasks.card_rec_yes")
            head = M("tasks.card_line_ok", card=c["card"], task=c["task"], what=what, rec=rec)
        if remote:
            how = M("tasks.card_how_remote_choice" if c.get("options") else "tasks.card_how_remote_ok", task=c["task"])
        else:
            cmd = M("tasks.card_cmd", task=c["task"], inbox=inbox or M("tasks.card_inbox_later"),
                    choice=M("tasks.card_choice_arg") if c.get("options") else "")
            how = M("tasks.card_how_inbox", cmd=cmd) if inbox else M("tasks.card_how_later", cmd=cmd, name=session or "<sessione>")
        out.append(head + " " + how)
    if len(cards) > CARDS_MAX:
        out.append(M("tasks.cards_more", n=len(cards) - CARDS_MAX))
    return out


def person_lines(con, names, master=False, inbox=None, remote=False, reasons=True, short=False, session=""):
    """Cio' che aspetta la persona, per una sessione: una riga per scheda aperta della sessione (card_lines); poi, con il
    messaggio (`inbox`), la riga del 04/11 con le altre voci — prove e pause, alla master quelle di ogni sessione — e il comando
    unico. [] se non c'e' niente. L'hook la stampa a ogni messaggio della persona e all'avvio; il relay la mette nel messaggio
    dell'app. A una sessione su un altro host solo le schede: le prove si segnano con la CLI, che li' non c'e'."""
    names = _names(names) or set()
    cards = open_cards(con, names)
    lines = card_lines(cards, inbox=inbox, remote=remote, short=short, session=session)
    if remote or not inbox:
        return lines
    seen = {c["task"] for c in cards}
    items = [x for x in awaiting_person(con, None if master else names) if x[0] not in seen]
    if items:
        shown = "; ".join((f"{t} ({w})" if reasons else t) for t, w in items[:CARDS_MAX]) + (f"; +{len(items) - CARDS_MAX}" if len(items) > CARDS_MAX else "")
        lines.append(M("hook.answers_pending", items=shown, id=inbox))
    return lines


def cards_block(lines):
    """Il blocco che il relay aggiunge al messaggio dell'app: una riga vuota, CARDS_TAG, chi parla, le righe, CARDS_END."""
    return "\n\n" + "\n".join([CARDS_TAG, M("tasks.cards_head")] + list(lines) + [CARDS_END]) if lines else ""


def _answer_spawn(*args):
    """`supervisor task settle` staccato, come il relay: il controllo dura fino a minuti."""
    exe = _cm_bin()
    if exe is None:
        return
    try:
        subprocess.Popen([exe, "task", *args],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


def clear_needs_you_of(tid):
    """Le richieste di `needs-you --task tid`: la risposta c'e', «Tocca a te» non la mostra piu'."""
    cm_, cfg = _cfg()
    if not cm_:
        return
    d = Path(cm_.expand(cfg["state_dir"])) / "needs-you"
    for f in sorted(d.glob("*.json")) if d.is_dir() else []:
        try:
            if json.loads(f.read_text()).get("task") == tid:
                f.unlink()
        except (OSError, ValueError, AttributeError):
            continue


def answer(con, tids, by, text, ok_at=None, choice=None, prove_ids=None, ko=None, origin="chat", caller=None):
    """La risposta della persona scritta in chat, registrata una volta sola dove la leggono tutti (il registro): la carta
    approvata (con la scelta), le prove segnate ok o non va, la pausa chiusa (Tutto va / Non va), «Tocca a te» spento. Con
    tutte le prove ok o una pausa di prova chiusa ok, il controllo gira in un processo suo (task settle), come dall'app. La
    sessione del compito e la master, se non sono chi registra, lo sanno con un messaggio: non lo richiedono. Torna le righe
    da stampare."""
    plan = answer_plan(con, tids, ok_at, choice, prove_ids, ko)
    where = M("tasks.answer_where", origin=origin)
    lines = []
    for x in plan:
        tid, row, did = x["task"], x["row"], []
        settle_it = False
        if x["card"]:
            approve(con, tid, by, text, choice=choice if x["options"] else None, ok_at=ok_at)
            did.append(M("tasks.answer_did_choice", choice=choice) if x["options"] else M("tasks.answer_did_ok"))
        if x["prove"]:
            nums = [r["n"] for r in x["prove"]]
            res = prove_mark(con, nums, "ko" if ko is not None else "ok", by, where, (ko if ko is not None else text)[:2000], origin=origin)
            if res.get("error") is not None:
                sys.exit(f"task ok {tid}: test {res['error']} changed under the answer: nothing recorded for it")
            did.append(M("tasks.answer_did_ko" if ko is not None else "tasks.answer_did_prove", nums=", ".join(map(str, nums)), text=ko or ""))
            settle_it = settle_it or tid in res.get("complete", [])
        if x["pause"] and not (ko is not None and x["prove"]):
            works = ko is None
            decision_tested(con, tid, by, (text if works else f"{text} — {M('tasks.answer_not_working')}: {ko}")[:500], works)
            did.append(M("tasks.answer_did_pause" if works else "tasks.answer_did_pause_ko", text=ko or ""))
            settle_it = settle_it or (works and x["prova_pause"] and not prove_pending(con, tid))
        if not did:   # nessuna voce aperta: la conferma della persona (task confirm), quella che `task confirmed` legge
            confirm(con, tid, by, text)
            did.append(M("tasks.answer_did_confirm"))
        if x["newer"]:
            did.append(M("tasks.answer_newer", nums=", ".join(str(r["n"]) for r in x["newer"])))
        clear_needs_you_of(tid)
        if settle_it:
            _answer_spawn("settle", tid)
            did.append(M("tasks.answer_settle"))
        summary = "; ".join(did)
        sess = row["session"] or (_contract_task(row).get("where") or {}).get("session")
        quote = " ".join(text.split())[:200]
        for name in dict.fromkeys(n for n in (sess, None if is_quick(row) else root_session()) if n and n != caller):
            _talk(name, M("tasks.answer_told", person=M("tasks.person"), task=tid, did=summary, quote=quote, where=where)
                  + ("\n\n" + card_for(row) if is_remote_session(name) else ""))
        lines.append(f"{tid}: {summary}")
    return lines


def prove_list(con, now_=None):
    """{at, n, builds, groups, ko, red}: le prove da fare per build, dalla build piu' recente; quelle che non vanno; i compiti con
    tutte le prove ok ancora aperti (reason null = il controllo sta girando; text la frase per la persona, 1.165)."""
    out, ko, red, roots = {}, [], [], {}
    q = "SELECT * FROM tasks WHERE state IN (%s) AND id IN (SELECT task FROM prove WHERE superseded_at IS NULL) ORDER BY created_at, id" % ",".join("?" * len(OPEN_STATES))
    for row in con.execute(q, OPEN_STATES).fetchall():
        task = _contract_task(row)
        short = short_of(task)
        sess = row["session"] or (task.get("where") or {}).get("session")   # 16/11 (riall-1): anche su ko e red
        live = _live_prove(con, row["id"])
        for r in live:
            base = {"id": r["n"], "task": row["id"], "short": short, "build": r["build"], "dove": r["dove"], "fai": r["fai"], "atteso": r["atteso"]}
            if files_of(r["files"]):   # 1.137: i file da guardare, solo se ci sono
                base["files"] = files_of(r["files"])
            if r["silence_until"]:   # 1.159: silenzio assenso, la scadenza
                base["silence_until"] = int(r["silence_until"])
            base["silence_ok"] = silence_ok(task, prove=[r])   # 1.160: la stessa regola del registro
            if r["result"] == "ko":
                ko.append(dict(base, text=r["result_text"], at=r["result_at"], session=sess))
            elif r["result"] is None:
                roots[r["n"]] = prova_root(r)
                g = out.setdefault(r["build"], {"build": r["build"], "n": 0, "at": 0, "tasks": [], "prove": []})
                g["n"] += 1
                g["at"] = max(g["at"], r["at"])
                if row["id"] not in g["tasks"]:
                    g["tasks"].append(row["id"])
                g["prove"].append(dict(base, title=row["title"], session=sess, project=row["project"], at=r["at"]))
        if live and all(r["result"] == "ok" for r in live):
            st = con.execute("SELECT text, at FROM steps WHERE task=? AND kind='prova-red' AND at>=? ORDER BY n DESC LIMIT 1", (row["id"], max(r["result_at"] for r in live))).fetchone()
            # 28/11 (supervisor-verifiche-rosse-frasi-28-11): reason l'uscita (per la master e per resettle), text la frase
            red.append({"task": row["id"], "short": short, "reason": st["text"] if st else None, "text": red_text(task, st["text"] if st else None),
                        "at": st["at"] if st else None, "session": sess})
    groups = sorted(out.values(), key=lambda g: (-g["at"], g["build"]))
    try:   # 1.130: una scheda «Ti aspetta» per compito, come in `supervisor attese`
        S_ = _load("cm-relay-state")
        first = {}
        for x in (x for g in groups for x in g["prove"]):
            first[x["task"]] = min(first.get(x["task"], roots[x["id"]]), roots[x["id"]])
        for x in (x for g in groups for x in g["prove"]):
            x["wid"] = S_.wid("prova", x["task"], first[x["task"]])
    except Exception:   # noqa: BLE001 — senza id la voce resta com'era
        pass
    return {"at": int(now_ or now()), "n": sum(g["n"] for g in groups), "builds": len(groups), "groups": groups, "ko": ko, "red": red}


def prova_one(con, n):
    """1.134 (10/11, supervisor-prova-numero-10-11): una prova per numero, anche confermata, ritirata o di un compito
    chiuso — {id, task, short, title, session, project, build, dove, fai, atteso, state, text, at}; None se il numero non
    esiste. state: todo (nessun esito), ok, ko (text = le parole di chi ha detto «Non va»), red (confermata, ma il
    controllo del compito e' rosso: text = il motivo). at: l'ora dell'esito, o di quando e' stata scritta se e' da fare."""
    r = con.execute("SELECT * FROM prove WHERE n=?", (n,)).fetchone()
    if r is None:
        return None
    row = con.execute("SELECT * FROM tasks WHERE id=?", (r["task"],)).fetchone()
    task = _contract_task(row) if row else {}
    state = r["result"] if r["result"] in ("ok", "ko") else "retired" if r["result"] == "ritirata" else "todo"   # 1.140: retired
    text, at = (r["result_text"] or None) if state in ("ko", "retired") else None, r["result_at"] or r["at"]
    if state == "ok" and r["superseded_at"] is None and row and row["state"] in OPEN_STATES:
        live = _live_prove(con, r["task"])
        if all(x["result"] == "ok" for x in live):   # come `red` di prove_list: tutte ok, compito aperto, controllo rosso
            st = con.execute("SELECT text, at FROM steps WHERE task=? AND kind='prova-red' AND at>=? ORDER BY n DESC LIMIT 1",
                             (r["task"], max(x["result_at"] for x in live))).fetchone()
            if st:
                state, text, at = "red", red_text(task, st["text"]), st["at"]   # 28/11: la frase, mai l'uscita del controllo
    return {"id": r["n"], "task": r["task"], "short": short_of(task) if row else None, "title": row["title"] if row else None,
            "session": (row["session"] or (task.get("where") or {}).get("session")) if row else None,
            "project": row["project"] if row else None, "build": r["build"], "dove": r["dove"], "fai": r["fai"],
            "atteso": r["atteso"], "state": state, "text": text, "at": at, "files": files_of(r["files"])}   # 1.137: files o null


def precedent_of(con, tid):
    """Il precedente di una card: solo un difetto vero collegato (--defect-of), citato per nome; mai una somiglianza."""
    r = con.execute("SELECT defect_of FROM defects WHERE task=?", (tid,)).fetchone()
    other, rel = (r["defect_of"], "fixes") if r else (None, None)
    if not other:
        r = con.execute("SELECT task FROM defects WHERE defect_of=? ORDER BY at DESC, task LIMIT 1", (tid,)).fetchone()
        other, rel = (r["task"], "defect") if r else (None, None)
    row = con.execute("SELECT * FROM tasks WHERE id=?", (other,)).fetchone() if other else None
    return {"task": other, "short": short_of(_contract_task(row)), "relation": rel} if row else None


def _decision_key(prefix, text):
    return hashlib.sha1(f"{prefix}:{' '.join(str(text).casefold().split())}".encode()).hexdigest()[:12]


def _at_pc(at_pc, text):
    """«pc» o «here»: quello che la sessione ha dichiarato, altrimenti dalle parole."""
    return at_pc if at_pc in ("pc", "here") else ("pc" if AT_PC_RE.search(str(text or "")) else "here")


def _needs_you_open(now_):
    """Le richieste di `supervisor needs-you` non scadute. La loro vita (--until, chiusura) resta del relay."""
    cm_, cfg = _cfg()
    if not cm_:
        return []
    d = Path(cm_.expand(cfg["state_dir"])) / "needs-you"
    out = []
    for f in sorted(d.glob("*.json")) if d.is_dir() else []:
        try:
            rec = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict) and rec.get("reason") and not (rec.get("expires_at") and now_ >= float(rec["expires_at"])):
            out.append(rec)
    return out


PLAN_START = 300
ASK_OK = re.compile(r"(?i)\b(ok|okay|approv\w+|conferm\w+|via libera)\b")
ASK_CHOICE = re.compile(r"(?i)\b(scelt\w+|scegli\w*|choice|choose|quale|which)\b")


def explain(con_task, raw_title, mask):
    """1.104 (la persona, 02/11 08:04: «non ricordo cosa era stato proposto»): {title, plan_start} dalla maschera, senza modello."""
    plan = " ".join(str(con_task.get("plan") or "").split())
    if len(plan) > PLAN_START:
        cut = plan[:PLAN_START]
        plan = cut[:cut.rfind(" ")] if " " in cut else cut
    return {"title": mask(raw_title or ""), "plan_start": mask(plan) or None}


def asks_of(where, text):
    """Cosa aspetta la voce: pc (un'azione al PC), choice, ok, altrimenti other. Dalle sue parole, come «al PC»."""
    if where == "pc":
        return "pc"
    t = str(text or "")
    return "choice" if ASK_CHOICE.search(t) else "ok" if ASK_OK.search(t) else "other"


def _wids(items):
    """1.130 (07/11, supervisor-attese-link-07-11): `wid`, l'id della scheda «Ti aspetta» di ogni voce di decisions,
    calcolato come in cm-attese (cm-relay-state.wid)."""
    try:
        S_ = _load("cm-relay-state")
    except Exception:   # noqa: BLE001 — senza id le voci restano com'erano
        return
    for x in items:
        k = x.get("kind")
        i = (S_.wid_approval(x.get("task"), x.get("since")) if k == "ok" else S_.wid("pausa", x.get("task"), x.get("since")) if k == "pause"
             else S_.wid("needs_you", int(x.get("since") or 0)) if k == "needs_you" else S_.wid("login", x.get("account"), x.get("expires_at")) if k == "login" else None)
        if i:
            x["wid"] = i


def decisions(con, now_=None, snoozed=False):
    """Cinque minuti: cio' che aspetta la persona, per causa. Una voce per pausa con waits person, per ok da dare, per
    needs-you. La chiave del gruppo e' --cause, altrimenti il testo; un ok fa gruppo da solo. Peso = i compiti che sblocca:
    i suoi e chi ne dipende. Un compito con una prova da fare sta in «Da provare», non qui. `snoozed`: anche i «Non ora»."""
    now_ = int(now_ or now())
    rows = {r["id"]: r for r in con.execute("SELECT * FROM tasks WHERE state IN (%s)" % ",".join("?" * len(OPEN_STATES)), OPEN_STATES).fetchall()}
    contracts = {k: _contract_task(r) for k, r in rows.items()}
    try:
        mask = _load("cm-relay-state").redact_preview
    except Exception:   # noqa: BLE001 — senza maschera il piano non esce
        mask = lambda _x: ""  # noqa: E731
    deps = {}
    for k, t in contracts.items():
        for d in t.get("depends_on") or []:
            deps.setdefault(d.get("task"), set()).add(k)
    items = []
    seq = {}   # 04/12/2026 (sup-suite-yoga-04-12): l'ordine in cui le richieste sono nate (n delle righe)
    for tid, r in rows.items():
        t = contracts[tid]
        base = {"task": tid, "short": short_of(t), **explain(t, r["title"], mask), "session": r["session"] or (t.get("where") or {}).get("session"), "project": r["project"]}
        if r["state"] == "awaiting_ok":
            a = con.execute("SELECT * FROM approvals WHERE task=? AND by_ IS NULL ORDER BY n DESC LIMIT 1", (tid,)).fetchone()
            if a:
                seq[tid] = a["n"]
            items.append((("o", tid), None, dict(base, kind="ok", asks="choice" if a and a["options"] else "ok", what=a["what"] if a else None, where_to=a["where_"] if a else None,
                                                 options=json.loads(a["options"]) if a and a["options"] else None, since=int(a["at"]) if a else int(r["updated_at"]),
                                                 where="here", untested=a["untested"] if a else None, undo=a["undo"] if a else None, undo_how=a["undo_how"] if a else None,
                                                 precedent=precedent_of(con, tid), also=also_view(con, json.loads(a["also"]), mask) if a and a["also"] else None, needs_you=None,
                                                 files=files_of(a["files"]) if a else None, advice=advice_of(a["advice"]) if a else None, urgency=urgent_of(a["urgent"]) if a else None,
                                                 silence_until=int(a["silence_until"]) if a and a["silence_until"] else None,
                                                 silence_ok=silence_ok(t, approval=a) if a else False)))
            continue
        pz = con.execute("SELECT * FROM pauses WHERE task=? AND resumed_at IS NULL ORDER BY n DESC LIMIT 1", (tid,)).fetchone()
        if pz and pz["waits"] == "person" and not prove_pending(con, tid):
            seq[tid] = pz["n"]
            key = ("c", pz["cause"]) if pz["cause"] else ("t", pz["reason"])
            items.append((key, pz["cause"], dict(base, kind="pause", prova=prova_of(pz, r["project"]), asks=asks_of(_at_pc(pz["at_pc"], pz["reason"]), pz["reason"]), reason=pz["reason"], since=int(pz["since"] or pz["at"]), where=_at_pc(pz["at_pc"], pz["reason"]),
                                                 undo=pz["undo"], undo_how=pz["undo_how"], needs_you=None)))
    by_task = {it[2]["task"]: it[2] for it in items}
    for rec in _needs_you_open(now_):
        tid, reason = rec.get("task"), " ".join(str(rec["reason"]).split())
        if tid in by_task:
            by_task[tid]["needs_you"] = reason
            continue
        known = rows.get(tid)
        items.append((("n", f"{rec.get('name')} {reason}"), None, {"kind": "needs_you", **(explain(contracts[tid], known["title"], mask) if known else {"title": None, "plan_start": None}),
                                                                  "asks": asks_of(_at_pc(None, reason), reason), "task": tid if tid in rows else None, "session": rec.get("name"), "reason": reason,
                                                                  "since": int(rec.get("at") or now_), "where": _at_pc(None, reason)}))
    # 1.117: un login che scade entro 7 giorni; lo rifa' la master (la persona detta il codice), sparisce alla lettura dopo
    master = str((_cfg()[1].get("workspace") or {}).get("root_session_name") or "master")
    LG = _load("cm-login")
    for x in LG.due(now_):
        reason = LG.text(x)
        items.append((("l", f"login {x['account']}"), None, {"kind": "login", "title": None, "plan_start": None, "asks": "other", "task": None, "session": master,
                                                            "reason": reason, "account": x["account"], "label": x["label"], "expires_at": x["expires_at"],
                                                            "since": max(0, (x["expires_at"] or now_) - LG.WARN_S) if not x["expired"] else (x["expires_at"] or now_), "where": "here"}))
    groups = {}
    for key, cause, it in items:
        k = _decision_key(*key)
        g = groups.setdefault(k, {"key": k, "title": cause or it.get("reason") or it.get("what") or it.get("title"), "cause": cause, "items": []})
        g["items"].append(it)
    marks = {r["key"]: r for r in con.execute("SELECT * FROM decision_snooze WHERE until>?", (now_,)).fetchall()}
    notes = {r["key"]: r["note"] for r in con.execute("SELECT key, note FROM cause_notes").fetchall()}
    out, hidden = [], 0
    for k, g in groups.items():
        unblocks, todo = set(), [i["task"] for i in g["items"] if i.get("task")]
        while todo:
            x = todo.pop()
            if x not in unblocks:
                unblocks.add(x)
                todo += [d for d in deps.get(x, ()) if d in rows]
        g["unblocks"] = sorted(unblocks)
        g["weight"] = max(1, len(unblocks))
        g["where"] = "pc" if any(i["where"] == "pc" for i in g["items"]) else "here"
        g["since"] = min(i["since"] for i in g["items"])
        g["note"] = notes.get(k)
        g["refs"] = sorted(i.get("task") or (f"login:{i['account']}" if i["kind"] == "login" else f"needs:{i['session']}") for i in g["items"])
        m = marks.get(k)
        if m and set(g["refs"]) <= set(json.loads(m["refs"])):   # un compito nuovo nel gruppo lo riporta su
            hidden += 1
            if not snoozed:
                continue
        out.append(g)
    # 04/12/2026 (sup-suite-yoga-04-12): a parita' di peso e d'ora (al secondo) nell'ordine in cui le richieste sono nate,
    # non in quello della chiave, che e' un hash: su una macchina veloce piu' richieste nascono nello stesso secondo
    born = lambda g: min((seq[x] for x in g["refs"] if x in seq), default=float("inf"))  # noqa: E731
    out.sort(key=lambda g: (g["where"] != "here", -g["weight"], g["since"], born(g), g["key"]))
    _wids(it for g in out for it in g["items"])
    return {"at": now_, "n": len(out), "here": sum(1 for g in out if g["where"] == "here"), "tasks": len({t for g in out for t in g["unblocks"]}), "snoozed": hidden, "groups": out}


PROVA_VAL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}")
# le pause scritte prima della 1.107 dicono la prova a parole: «… la prova dell'utente sul telefono, pre-release
# slot-subito-2026-11-01; web 0.2.1663 …». Se ne ricava il campo solo con la parola «prova» e un tag o una versione
_PROVA_WORD_RE = re.compile(r"\bprov[aeio]", re.I)
_PROVA_REL_RE = re.compile(r"\bpre-?release\s+((?=[A-Za-z0-9._-]*\d)[A-Za-z0-9][A-Za-z0-9._-]*[A-Za-z0-9])", re.I)   # un tag ha una cifra: «la pre-release che le contiene» no
_PROVA_WEB_RE = re.compile(r"\b(?:web|PWA)\s+v?(\d+\.\d+\.\d+)\b", re.I)


def prova_of(pz, project):
    """1.107: {project, release, web} della prova che la pausa aspetta, o None. Prima il campo scritto con --prova, poi,
    per le pause scritte prima, le parole del motivo."""
    raw = pz["prova"] if "prova" in pz.keys() else None
    if raw:
        try:
            d = json.loads(raw)
            return {"project": project, "release": d.get("release"), "web": d.get("web")}
        except ValueError:
            pass
    reason = pz["reason"] or ""
    if not _PROVA_WORD_RE.search(reason):
        return None
    rel, web = _PROVA_REL_RE.search(reason), _PROVA_WEB_RE.search(reason)
    if not rel and not web:
        return None
    return {"project": project, "release": rel.group(1) if rel else None, "web": web.group(1) if web else None}


def standby_set(con, tid, on, by=None, reason=None):
    """26/11/2026 (supervisor-standby-26-11, contratto 1.163): lo stand by che la persona mette o toglie (the maintainer dal telefono, «film e albo sono
    in stand by»). Una pausa con waits standby: fuori da «Per te» e dalle decisioni (non e' una pausa per la persona),
    non ferma, non fra le prove mancanti; prende il posto della pausa aperta. on False chiude solo uno stand by.
    True fatto, False non era in stand by, None il compito non c'e' o non e' aperto."""
    row = con.execute("SELECT state FROM tasks WHERE id=?", (tid,)).fetchone()
    if row is None or row["state"] not in OPEN_STATES:
        return None
    pz = con.execute("SELECT waits FROM pauses WHERE task=? AND resumed_at IS NULL ORDER BY n DESC LIMIT 1", (tid,)).fetchone()
    if not on and not (pz and pz["waits"] == "standby"):
        return False
    t = now()
    con.execute("UPDATE pauses SET resumed_at=? WHERE task=? AND resumed_at IS NULL", (t, tid))
    if on:
        con.execute("INSERT INTO pauses (task, at, by_, reason, resumed_at, waits) VALUES (?,?,?,?,NULL,'standby')", (tid, t, by, (reason or "stand by")[:300]))
    con.execute("UPDATE tasks SET updated_at=? WHERE id=?", (t, tid))
    con.commit()
    return True


def standby_list(con):
    """I compiti aperti in stand by, dal piu' vecchio: [{task, short, session, since, by, reason}]."""
    q = ("SELECT t.*, p.at AS p_at, p.by_ AS p_by, p.reason AS p_reason FROM tasks t JOIN pauses p ON p.task=t.id AND p.resumed_at IS NULL "
         "AND p.waits='standby' WHERE t.state IN (%s) ORDER BY p.at, t.id" % ",".join("?" * len(OPEN_STATES)))
    return [{"task": r["id"], "short": short_of(_contract_task(r)), "session": r["session"], "since": int(r["p_at"]), "by": r["p_by"], "reason": r["p_reason"]}
            for r in con.execute(q, OPEN_STATES).fetchall()]


def decision_tested(con, tid, by, text, works):
    """1.107, dal relay: «Tutto va» (works) registra la conferma della persona (quella che `task confirmed` legge) e chiude la
    pausa; «Non va» chiude la pausa e lascia il motivo nei passi: il compito torna alla sua sessione."""
    t = now()
    if works:
        con.execute("INSERT INTO approvals (task, plan, by_, at, text, what, where_) VALUES (?,?,?,?,?,'confirmed',NULL)",
                    (tid, get_task(con, tid)["plan"], by, t, text))
    con.execute("UPDATE pauses SET resumed_at=? WHERE task=? AND resumed_at IS NULL", (t, tid))
    con.execute("INSERT INTO steps (task, at, by_, kind, text, next) VALUES (?,?,?,'step',?,NULL)", (tid, t, by, text[:500]))
    con.execute("UPDATE tasks SET updated_at=? WHERE id=?", (t, tid))
    con.commit()
    request_seen(get_task(con, tid), None, "pausa")


def decision_snooze(con, key, refs, by, hours, reason=None):
    """«Non ora», dal relay: il gruppo sparisce per `hours` ore, finche' non ci entra un compito nuovo."""
    t = now()
    con.execute("INSERT OR REPLACE INTO decision_snooze (key, at, by_, until, refs, reason) VALUES (?,?,?,?,?,?)",
                (key, t, by, t + int(hours * 3600), json.dumps(refs, ensure_ascii=False), reason))
    con.commit()


def decision_drop(con, tid, by, text):
    """«Lascia perdere», dal relay: il compito cancellato, la pausa chiusa, la ragione nel registro."""
    t = now()
    con.execute("UPDATE pauses SET resumed_at=? WHERE task=? AND resumed_at IS NULL", (t, tid))
    con.execute("INSERT INTO steps (task, at, by_, kind, text, next) VALUES (?,?,?,'dropped',?,NULL)", (tid, t, by, text[:500]))
    set_state(con, tid, "cancelled")
    con.commit()


def cause_set(con, ids, cause, note=None, by=None):
    """La master unisce pause con la stessa causa scritta in parole diverse e dice cosa sbloccano; il motivo resta."""
    cause = " ".join(str(cause).split())
    if not 1 <= len(cause) <= CAUSE_MAX:
        sys.exit(f"task cause: --cause 1-{CAUSE_MAX} characters")
    for tid in ids:
        get_task(con, tid)
        if not con.execute("SELECT 1 FROM pauses WHERE task=? AND resumed_at IS NULL", (tid,)).fetchone():
            sys.exit(f"task cause: {tid} has no open pause")
    for tid in ids:
        con.execute("UPDATE pauses SET cause=? WHERE task=? AND resumed_at IS NULL", (cause, tid))
    if note:
        con.execute("INSERT OR REPLACE INTO cause_notes (key, note, at, by_) VALUES (?,?,?,?)", (_decision_key("c", cause), " ".join(note.split())[:INFO_MAX], now(), by))
    con.commit()


def render_decisions(d):
    if not d["groups"]:
        return M("tasks.decisions_none", snoozed=d["snoozed"])
    lines = [M("tasks.decisions_header", n=d["n"], tasks=d["tasks"], here=d["here"], snoozed=d["snoozed"])]
    for g in d["groups"]:
        lines.append(M("tasks.decisions_line", where=M(f"tasks.where_{g['where']}"), weight=g["weight"], title=str(g["title"])[:120],
                       tasks=", ".join(i.get("task") or str(i.get("session")) for i in g["items"])))
        if g["note"]:
            lines.append("  " + g["note"])
    return "\n".join(lines)


def render_prove(p):
    if not (p["groups"] or p["ko"] or p["red"]):
        return M("tasks.prove_none")
    lines = []
    for g in p["groups"]:
        lines.append(f"{g['build']} ({g['n']}):")
        lines += [f"  #{x['id']} {x['task']} · {x['dove']}: {x['fai']} → {x['atteso']}" for x in g["prove"]]
    lines += [f"KO #{x['id']} {x['task']}: {x['text']}" for x in p["ko"]]
    lines += [f"RED {x['task']}: {x['reason'] or '…'}" for x in p["red"]]
    return "\n".join(lines)


# ------------------------------------------------------------------ chiusi per giorno (contratto 1.77, 22/10/2026)
_REMOTES = {}


def repo_url(project):
    """https://github.com/<owner>/<repo> del remoto origin del progetto, o None (cache per cartella, nessun fetch)."""
    if project in _REMOTES:
        return _REMOTES[project]
    url = None
    try:
        p = subprocess.run(["git", "-C", project, "remote", "get-url", "origin"], capture_output=True, text=True, timeout=5)
        m = re.search(r"github\.com[:/]([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", p.stdout.strip()) if p.returncode == 0 else None
        url = f"https://github.com/{m.group(1)}/{m.group(2)}" if m else None
    except (OSError, subprocess.SubprocessError):
        url = None
    _REMOTES[project] = url
    return url


_TAG_RE = re.compile(r"(?:git tag (?:-l|--list)\s+|gh release (?:view|create)\s+|tags/)[\"']?([A-Za-z0-9][\w.-]*)")   # anche impegni-2026-10-22-b
_HASH_RE = re.compile(r"(?<![\w/])([0-9a-f]{7,40})(?![\w/])")
_FILE_RE = re.compile(r"(?<![\w/])((?:docs|details)/[\w./-]+\.md)\b")
_VER_RE = re.compile(r"(?<![\w.])v?(\d+\.\d+(?:\.\d+)*)(?![\w.]*\d)")


def proof_of(task, result):
    """La prova del risultato, una sola, in quest'ordine (richiesta dell'app, 22/10): la release o il tag se il controllo
    ne cita uno; il commit se il controllo o l'esito ne citano uno; il file se l'esito cita un resoconto; altrimenti la
    prima riga del controllo. {kind, value, url}."""
    cmd = str((task.get("check") or {}).get("cmd") or "")
    texts = [cmd, str((task.get("outcome") or {}).get("expected") or ""), str((result or {}).get("reason") or ""), str(((result or {}).get("proof") or {}).get("value") or "")]
    repo = repo_url(task["where"]["project"])
    m = _TAG_RE.search(cmd)
    tag = m.group(1) if m else None
    if tag and not any(c.isdigit() for c in tag):
        # 24/10 (dall'app: «release v» col link a releases/tag/v): `gh release view "v$V"` da' solo «v», la versione sta
        # in una variabile. Si cerca nell'esito atteso o nel motivo del risultato; senza, si passa al commit o al controllo
        v = next((x.group(1) for t in texts[1:3] for x in [_VER_RE.search(t)] if x), None)
        tag = (tag + v if tag == "v" else v) if v else None
    if tag:
        return {"kind": "release", "value": tag, "url": f"{repo}/releases/tag/{tag}" if repo else None}
    for t in texts:
        m = _HASH_RE.search(t)
        if m and not m.group(1).isdigit():
            return {"kind": "commit", "value": m.group(1)[:7], "url": f"{repo}/commit/{m.group(1)}" if repo else None}
    for t in texts[1:]:
        m = _FILE_RE.search(t)
        if m:
            return {"kind": "file", "value": m.group(1), "url": None}
    return {"kind": "check", "value": cmd.splitlines()[0][:300] if cmd else "", "url": None}


def closed(con, day=None, now_=None):
    """{date, rows, days, more}: i compiti chiusi nel giorno `day` (ISO, oggi se None) — done verde, cancellati, falliti, superati (1.115, outcome superseded) —
    dal piu' recente, con la prova; `days` = fino a sei giorni prima con almeno un chiuso, con il conteggio."""
    import datetime as dt
    now_ = int(now_ or now())
    d0 = dt.date.fromisoformat(day) if day else dt.date.fromtimestamp(now_)
    # 16/11/2026 (supervisor-hook-lenti-16-11): visto al 369% di CPU sul Chromebook. Per ogni compito chiuso di sempre
    # leggeva il contratto e ne calcolava la prova, che chiede a git il remoto della cartella (un processo per progetto).
    # Dei giorni prima serve solo il conteggio: una lettura sola per l'ora di chiusura, e la prova solo per il giorno chiesto
    counts, mine = {}, []
    for r in con.execute("SELECT t.id, t.state, t.updated_at, t.created_at, (SELECT at FROM results x WHERE x.task = t.id AND x.accepted = 1 "
                         "ORDER BY x.n DESC LIMIT 1) AS res_at FROM tasks t WHERE t.state IN ('done','failed','cancelled','superseded') AND t." + NOT_QUICK_SQL).fetchall():
        at = int(r["res_at"]) if r["res_at"] is not None and r["state"] not in ("cancelled", "superseded") else int(r["updated_at"] or r["created_at"] or 0)
        day_ = dt.date.fromtimestamp(at)
        counts[day_] = counts.get(day_, 0) + 1
        if day_ == d0:
            mine.append((r["id"], at))
    rows = []
    for tid, at in mine:
        r = con.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
        res = con.execute("SELECT outcome, reason, proof, at FROM results WHERE task=? AND accepted=1 ORDER BY n DESC LIMIT 1", (tid,)).fetchone()
        task = json.loads(r["contract"])["task"]
        result = {"reason": res["reason"], "proof": json.loads(res["proof"])} if res else None
        rows.append({"task": r["id"], "title": r["title"], "short": short_of(task), "project": r["project"], "session": r["session"], "at": at,
                     "outcome": "green" if r["state"] == "done" else r["state"], "proof": proof_of(task, result)})
        sil = con.execute("SELECT kind, until FROM silences WHERE task=? AND outcome='done' ORDER BY n DESC LIMIT 1", (tid,)).fetchone()
        if sil and r["state"] == "done":   # 1.159: chiuso per silenzio assenso, non da un ok
            rows[-1]["silence"] = {"kind": sil["kind"], "until": int(sil["until"])}
    rows.sort(key=lambda x: -x["at"])
    days = [{"date": d.isoformat(), "n": k} for d, k in sorted(counts.items(), reverse=True) if d < d0][:6]
    return {"date": d0.isoformat(), "rows": rows, "days": days, "more": False}


def duration(s):
    s = max(0, int(s))
    if s < 3600:
        return M("tasks.dur_min", n=s // 60)
    if s < 48 * 3600:
        return M("tasks.dur_hm", h=s // 3600, m=(s % 3600) // 60)
    return M("tasks.dur_dh", d=s // 86400, h=(s % 86400) // 3600)


def _hm(epoch):
    return time.strftime("%d/%m %H:%M", time.localtime(int(epoch))) if epoch else "?"


def render_commitments(items, brief=False, max_lines=None, person=None):
    """Il testo: «Impegni (N, K fermi):» e una riga per voce; --brief taglia a max_lines voci (tasks.commitments_max_lines)."""
    person = person or M("tasks.person")
    if not items:
        return M("tasks.none")
    k = sum(1 for x in items if x["stalled"])
    head = M("tasks.header", n=len(items), stalled=M("tasks.stalled_one" if k == 1 else "tasks.stalled_many", count=k))   # 12/11: «1 fermo»
    lines = []
    for x in items:
        # 22/10 00:35 (la master): «aspetta: l'utente → master» non si capiva; a chi tocca il prossimo passo, e basta
        turn = M("tasks.turn_person", person=person) if x["waits"]["on"] == "person" else M("tasks.turn_session", session=x["waits"]["on"])
        key_ = "tasks.line" if x["approved"] else "tasks.line_unapproved"
        line = M(key_, task=x["task"], session=x["session"] or "master", state=x["state"], when=_hm(x["approved_at"] or (x["last_step"] or {}).get("at")),
                 age=duration(x["age_s"]), idle=duration(x["idle_s"]), next=x["next"], turn=turn)
        if x["paused"]:
            line += M("tasks.pause_tag", reason=x["paused"]["reason"][:80])
        if x["expected"]:
            line += M("tasks.outcome_tag", expected=x["expected"])
        lines.append(line)
    if brief:
        n = max_lines if max_lines is not None else int(tasks_cfg().get("commitments_max_lines", 8) or 8)
        if len(lines) > n:
            lines = lines[:n] + [M("tasks.more", n=len(lines) - n)]
    return "\n".join([head] + lines)


def render_commitments_index(items, person=None, max_ids=3, ids=True, mine_ids=True):
    """19/11/2026 (supervisor-contesto-compatto-19-11; idea 2 da claude-mem): l'indice corto degli impegni per il contesto
    della master — il conto, gli id di quelli che aspettano la persona (sempre tutti), i primi id degli altri e il comando
    per i dettagli. ids=False: solo i conti e il comando (quando il contesto del prompt e' gia' pieno)."""
    if not items:
        return ""
    k = sum(1 for x in items if x["stalled"])
    mine = [x["task"] for x in items if x["waits"]["on"] == "person"]
    rest = [x["task"] for x in items if x["waits"]["on"] != "person"]
    stalled = M("tasks.stalled_one" if k == 1 else "tasks.stalled_many", count=k)
    if not ids:
        return M("tasks.index_counts", n=len(items), stalled=stalled, mine=len(mine))
    # mine_ids False: gli id di chi aspetta la persona sono gia' nella riga delle risposte dello stesso prompt
    part_mine = (M("tasks.index_mine", ids=", ".join(mine)) if mine_ids else M("tasks.index_mine_n", n=len(mine))) if mine else ""
    shown = ", ".join(rest[:max_ids]) + (f" +{len(rest) - max_ids}" if len(rest) > max_ids else "")
    part_rest = M("tasks.index_rest", n=len(rest), ids=shown) if rest else ""
    return M("tasks.index", n=len(items), stalled=stalled, mine=part_mine, rest=part_rest)


def signature(items):
    """Cio' che conta come «cambiato» per l'hook della master (22/10 00:35: il blocco intero entrava a ogni messaggio in
    arrivo, sei volte in un turno): id, stato, fermo, pausa, prossimo passo e l'ora dell'ultimo passo; mai le durate."""
    return [[x["task"], x["state"], x["stalled"], (x["paused"] or {}).get("reason"), x["next"], (x["last_step"] or {}).get("at")] for x in items]


def session_activity(con, session, projects, cache=None):
    """04/11/2026 (supervisor-fermi-per-sessione-04-11): l'ultima volta che la sessione ha lavorato, su qualunque compito:
    un passo o un esito nel registro, o un commit in una delle cartelle dei suoi compiti (tutti i rami). 0 se mai."""
    cache = {} if cache is None else cache
    at = 0
    for q in ("SELECT MAX(s.at) FROM steps s JOIN tasks t ON t.id=s.task WHERE t.session=?",
              "SELECT MAX(r.at) FROM results r JOIN tasks t ON t.id=r.task WHERE t.session=?"):
        at = max(at, con.execute(q, (session,)).fetchone()[0] or 0)
    for p in sorted({str(p) for p in projects if p}):
        if p not in cache:
            try:
                out = subprocess.run(["git", "-C", p, "log", "-1", "--all", "--format=%ct"], capture_output=True, text=True, timeout=20).stdout.strip()
                cache[p] = int(out) if out.isdigit() else 0
            except (OSError, subprocess.SubprocessError):
                cache[p] = 0
        at = max(at, cache[p])
    return int(at)


def stall_check(con, now_=None):
    """P3: gli impegni fermi non ancora avvisati (task-alerts.json). 04/11/2026: il fermo si misura sulla sessione. Una
    sessione che da meno di stall_hours ha fatto un passo o un esito su un compito qualsiasi, o un commit nelle cartelle
    dei suoi compiti, lavora: i suoi compiti in coda non scattano (00:30: cinque avvisi per compiti in coda dietro
    supervisor-app, che intanto faceva commit). Altrimenti UNA voce per sessione: il compito fermo da piu' tempo, con
    `tasks` (tutti i fermi della sessione) e `idle_s` della sessione. Senza sessione: una voce per compito. L'avviso
    torna quando la sessione (o il compito) fa un passo nuovo e poi si ferma di nuovo."""
    now_ = int(now_ or now())
    stall_s = stall_seconds()
    items = [x for x in commitments(con, now_=now_) if x["stalled"]]
    groups, cache = {}, {}
    for x in items:
        groups.setdefault(("s", x["session"]) if x["session"] else ("t", x["task"]), []).append(x)
    out, keys = [], {}
    for (kind, name), xs in groups.items():
        last = max(int(x["last_step"]["at"]) for x in xs)
        if kind == "s":
            projects = [r["project"] for r in con.execute("SELECT project FROM tasks WHERE session=? AND state IN (%s)"
                                                          % ",".join("?" * len(OPEN_STATES)), (name, *OPEN_STATES)).fetchall()]
            last = max(last, session_activity(con, name, projects, cache))
            if now_ - last < stall_s:
                continue   # la sessione lavora: la coda dietro di lei non e' ferma
        head = dict(xs[0], tasks=[x["task"] for x in xs], idle_s=max(0, now_ - last))
        key = f"session:{name}" if kind == "s" else name
        keys[key] = last
        out.append((key, last, head))
    p = alerts_path()
    try:
        sent = json.loads(p.read_text())
    except (OSError, ValueError):
        sent = {}
    new = [h for key, last, h in out if sent.get(key) != last]
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(keys))
    except OSError:
        pass
    return new


def amend(con, tid, check=None, timeout_s=None, expected=None, kind=None, proof=None, by=None, importance=None):
    """Corregge il contratto di un compito aperto; validato di nuovo (schema e regola dell'esito). [] o gli errori."""
    row = get_task(con, tid)
    if row["state"] not in OPEN_STATES:
        sys.exit(f"task {tid}: already {row['state']}")
    contract = json.loads(row["contract"])
    t = contract["task"]
    changes = []
    if check:
        t["check"]["cmd"] = check
        changes.append(f"check: {check}")
    if timeout_s is not None:
        t["check"]["timeout_s"] = timeout_s
        changes.append(f"timeout_s: {timeout_s}")
    if expected is not None or kind is not None or proof is not None:
        o = dict(t.get("outcome") or {})
        if expected is not None:
            o["expected"] = expected
        if kind is not None:
            o["kind"] = kind
        if proof is not None:
            o["proof"] = proof
        t["outcome"] = o
        changes.append(f"outcome ({o.get('kind')}): {o.get('expected')}")
    if importance is not None:   # 05/11/2026: l'importanza dichiarata (schema: alta, media, bassa)
        t["importance"] = importance
        changes.append(f"importance: {importance}")
    if not changes:
        sys.exit("usage: task amend ID [--check CMD] [--timeout S] [--outcome TEXT] [--kind K] [--proof P] [--importance alta|media|bassa]")
    errs = validate(contract) or outcome_errors(t) or check_syntax_errors(t)
    if errs:
        return errs
    con.execute("UPDATE tasks SET contract=?, updated_at=? WHERE id=?", (json.dumps(contract, ensure_ascii=False), now(), tid))
    con.execute("INSERT INTO steps (task, at, by_, kind, text, next) VALUES (?,?,?,?,?,NULL)", (tid, now(), by, "amend", "; ".join(changes)))
    con.commit()
    return []


def set_short(con, tid, text, by=None):
    """Il titolo breve di un compito aperto (contratto 1.79): 1-SHORT_MAX caratteri su una riga; [] o gli errori."""
    row = get_task(con, tid)
    if row["state"] not in OPEN_STATES:
        sys.exit(f"task {tid}: already {row['state']}")
    short = " ".join(str(text or "").split())
    if not 1 <= len(short) <= SHORT_MAX:
        return [f"$.task.short: 1-{SHORT_MAX} characters on one line, got {len(short)}"]
    contract = json.loads(row["contract"])
    contract["task"]["short"] = short
    errs = validate(contract)
    if errs:
        return errs
    con.execute("UPDATE tasks SET contract=?, updated_at=? WHERE id=?", (json.dumps(contract, ensure_ascii=False), now(), tid))
    con.execute("INSERT INTO steps (task, at, by_, kind, text, next) VALUES (?,?,?,?,?,NULL)", (tid, now(), by, "amend", f"short: {short}"))
    con.commit()
    return []


def board(con):
    rows = [dict(r) for r in con.execute("SELECT id, plan, project, session, title, lane, state, updated_at FROM tasks ORDER BY updated_at DESC")]
    counts = {s: 0 for s in STATES}
    for r in rows:
        counts[r["state"]] = counts.get(r["state"], 0) + 1
    last = {}
    for r in con.execute("SELECT task, outcome, reason, attempt, at FROM results ORDER BY n"):
        last[r["task"]] = {"outcome": r["outcome"], "reason": r["reason"], "attempt": r["attempt"], "at": r["at"]}
    for r in rows:
        r["last"] = last.get(r["id"])
    plans = {}
    for r in rows:
        if r["plan"]:
            p = plans.setdefault(r["plan"], {s: 0 for s in STATES})
            p[r["state"]] += 1
    return {"counts": counts, "plans": plans,
            "awaiting_ok": [r for r in rows if r["state"] == "awaiting_ok"],
            "running": [r for r in rows if r["state"] == "running"],
            "failed": [r for r in rows if r["state"] == "failed"],
            "tasks": rows}


# ------------------------------------------------------------------ CLI
def _read(src):
    try:
        return json.loads(sys.stdin.read() if src == "-" else Path(src).read_text())
    except (OSError, ValueError) as e:
        sys.exit(f"task: cannot read {src}: {e}")


def _opt(args, name, default=None):
    if name in args:
        i = args.index(name)
        if i + 1 >= len(args):
            sys.exit(f"task: {name} needs a value")
        v = args[i + 1]
        del args[i:i + 2]
        return v
    return default


def _flag(args, name):
    if name in args:
        args.remove(name)
        return True
    return False


def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__.strip() + "\n\nLavori per area:" + WORKS_DOC.rstrip() + "\n\nRimisure:" + REMEASURE_DOC.rstrip() + "\n\nSchede urgenti:" + URGENT_DOC.rstrip())
        return 0
    verb, args = argv[0], list(argv[1:])
    as_json = _flag(args, "--json")
    if verb == "released":   # 27/11/2026 (supervisor-check-release-15-27-11): niente registro, solo le release del repository
        return _load("cm-released").main(args, as_json)
    if verb == "closed" and not db_path().exists():   # 1.77: l'app chiede «senza registro: ok false», senza crearne uno
        print("no task registry", file=sys.stderr)
        return 3
    con = connect()
    if verb in WORKS_VERBS:
        return works_cli(con, verb, args, as_json)
    if verb == "remeasure":
        return remeasure_cli(con, args, as_json)
    if verb == "pagella":
        print(json.dumps(pagella(con), ensure_ascii=False))
        return 0
    if verb == "unproven":
        res = unproven(con)
        print(json.dumps(res, ensure_ascii=False) if as_json else "\n".join(f"{x['task']}: {x['kind']} {x['build'] or ''} {x['commit']}" for x in res))
        return 0
    if verb == "login-check":
        LG = _load("cm-login")
        LG.refresh()
        due = LG.due()
        print(json.dumps(due, ensure_ascii=False) if as_json else "\n".join(LG.text(x) for x in due))
        return 0
    if verb == "defect-of":   # 1.103: il legame a posteriori, solo se certo
        if len(args) != 2:
            sys.exit("usage: task defect-of ID ID_CORRETTO")
        get_task(con, args[0])
        get_task(con, args[1])
        con.execute("INSERT OR REPLACE INTO defects (task, defect_of, at) VALUES (?,?,?)", (args[0], args[1], now()))
        con.commit()
        return 0
    if verb == "add":
        topic, defect_of, follows = _opt(args, "--topic"), _opt(args, "--defect-of"), _opt(args, "--follows")
        if len(args) != 1:
            sys.exit("usage: task add FILE|- [--topic T] [--defect-of ID] [--follows ID]")
        if defect_of:
            get_task(con, defect_of)   # 1.99: il difetto di un compito che c'e'
        contract = _read(args[0])
        if follows:   # 05/11: il seguito di un compito; nel contratto e' task.follows
            get_task(con, follows)
            if isinstance(contract, dict) and isinstance(contract.get("task"), dict):
                contract["task"]["follows"] = follows
        elif isinstance(contract, dict) and isinstance(contract.get("task"), dict) and contract["task"].get("follows"):
            get_task(con, contract["task"]["follows"])
        tid, errs = add(con, contract, topic)
        if errs:
            print("\n".join(errs), file=sys.stderr)
            return 2
        if defect_of:
            con.execute("INSERT OR REPLACE INTO defects (task, defect_of, at) VALUES (?,?,?)", (tid, defect_of, now()))
            con.commit()
        print(tid)
        if not defect_of:   # 1.159: un difetto sullo stesso progetto di un compito chiuso per silenzio assenso da poco
            row_ = get_task(con, tid)
            old = silence_defect_hint(con, row_["project"], _contract_task(row_).get("type"))
            if old:
                print(M("tasks.silence_defect_hint", task=tid, old=old))
        hint = area_hint(con, tid)
        if hint:
            print(hint)
        orig = follows_apply(con, tid)
        if orig:
            print(f"{tid}: approved as a follow-up of {orig}")
        return 0
    if verb == "list":
        st, plan = _opt(args, "--state"), _opt(args, "--plan")
        q, p = "SELECT id, plan, state, lane, title, project FROM tasks WHERE 1=1", []
        if st:
            q += " AND state=?"; p.append(st)
        if plan:
            q += " AND plan=?"; p.append(plan)
        rows = [dict(r) for r in con.execute(q + " ORDER BY created_at, id", p)]
        if as_json:
            # contratto 1.37 (05/10): la richiesta di ok (wait-ok: cosa esce e dove) per «Da approvare» nell'app
            for r in rows:
                a = con.execute("SELECT what, where_, at, options, advice, silence_until FROM approvals WHERE task=? AND by_ IS NULL ORDER BY n DESC LIMIT 1", (r["id"],)).fetchone()
                r["request"] = {"what": a["what"], "where": a["where_"], "at": a["at"]} if a else None
                if a:   # 1.160: se il silenzio assenso si puo' mettere su questa carta
                    try:
                        r["request"]["silence_ok"] = silence_ok(json.loads(con.execute("SELECT contract FROM tasks WHERE id=?", (r["id"],)).fetchone()["contract"])["task"], approval=a)
                    except (ValueError, KeyError, TypeError):
                        r["request"]["silence_ok"] = False
                if a and a["silence_until"]:   # 1.159: silenzio assenso, la scadenza
                    r["request"]["silence_until"] = int(a["silence_until"])
                if a and advice_of(a["advice"]):   # 1.149: il consiglio di chi chiede
                    r["request"]["advice"] = advice_of(a["advice"])
                if a and a["options"]:   # 1.81: le opzioni di una scelta
                    r["request"]["options"] = json.loads(a["options"])
                if a:   # 1.99: ok informato, solo quando ci sono
                    b = con.execute("SELECT untested, undo, undo_how FROM approvals WHERE task=? AND by_ IS NULL ORDER BY n DESC LIMIT 1", (r["id"],)).fetchone()
                    r["request"].update({k: b[k] for k in ("untested", "undo", "undo_how") if b[k]})
                    also = request_also(con, r["id"])[0]
                    if also:
                        r["request"]["also"] = [{"task": x, "short": short_of(_contract_task(get_task(con, x)))} for x in also]
                    pre = precedent_of(con, r["id"])
                    if pre:
                        r["request"]["precedent"] = pre
        print(json.dumps(rows, ensure_ascii=False) if as_json else "\n".join(f"{r['id']}  {r['state']:<11} {r['lane']:<6} {r['title']}" for r in rows))
        return 0
    if verb == "show":
        row = get_task(con, args[0])
        out = dict(row)
        out["contract"] = json.loads(row["contract"])
        out["results"] = [dict(r, proof=json.loads(r["proof"])) for r in con.execute("SELECT * FROM results WHERE task=? ORDER BY n", (args[0],))]
        out["approvals"] = [dict(r, options=json.loads(r["options"]) if r["options"] else None) for r in con.execute("SELECT * FROM approvals WHERE task=? ORDER BY n", (args[0],))]
        out["steps"] = [dict(r) for r in con.execute("SELECT * FROM steps WHERE task=? ORDER BY n", (args[0],))]
        out["pauses"] = [dict(r) for r in con.execute("SELECT * FROM pauses WHERE task=? ORDER BY n", (args[0],))]
        out["prove"] = [dict(r) for r in con.execute("SELECT * FROM prove WHERE task=? ORDER BY n", (args[0],))]
        d = con.execute("SELECT defect_of FROM defects WHERE task=?", (args[0],)).fetchone()
        out["defect_of"] = d["defect_of"] if d else None
        out["area"] = area_of(con, args[0])
        print(json.dumps(out, ensure_ascii=False, indent=None if as_json else 2))
        return 0
    if verb == "impegni":
        stalled_only, brief = _flag(args, "--stalled"), _flag(args, "--brief")
        items = commitments(con)
        if stalled_only:
            items = [x for x in items if x["stalled"]]
        print(json.dumps(items, ensure_ascii=False) if as_json else render_commitments(items, brief=brief))
        return 0
    if verb == "prova":
        build, dove, fai, atteso, by = _opt(args, "--build"), _opt(args, "--dove"), _opt(args, "--fai"), _opt(args, "--atteso"), _opt(args, "--by")
        files = _opt(args, "--files")
        silence = parse_silence(args, "prova")   # 1.159
        if len(args) != 1 or not (build and dove and fai and atteso):
            sys.exit("usage: task prova ID --build TAG --dove SCHERMATA --fai T --atteso T [--by B] [--files a.png,b.pdf] [--silenzio [3d]]\n"
                     "SCHERMATA con «Portami lì» nell'app: queue, box-aspetta, box-lavoro, box-esiti, lavori, launch, night, search, settings, homeorder, usage, home; una prova che vale solo sul telefono lo dice in --fai")
        files = parse_files(files, get_task(con, args[0])["project"], "prova") if files is not None else None
        if silence:
            why = silence_forbidden(_contract_task(get_task(con, args[0])), fai, dove)
            if why:
                sys.exit(M("tasks.silence_forbidden", task=args[0], why=why))
        n = prova_add(con, args[0], build, dove, fai, atteso, by, files)
        if silence:
            con.execute("UPDATE prove SET silence_until=? WHERE n=?", (silence, n))
            con.commit()
        print(n)
        if silence:
            print(M("tasks.silence_set", task=args[0], until=_dmhm(silence)))
        return 0
    if verb == "prova-ritira":   # 1.140: «Non serve piu'» dal terminale
        by, reason = _opt(args, "--by"), _opt(args, "--reason")
        if len(args) != 1 or not args[0].isdigit() or not by:
            sys.exit("usage: task prova-ritira N --by B [--reason T]")
        res = prova_retire(con, int(args[0]), by, "terminal", reason)
        if res.get("error") is not None:
            sys.exit(f"task prova-ritira: test {args[0]} is not in force (gone, already confirmed, or its task is closed)")
        print(f"test {args[0]} retired ({res['task']}, {res['left']} left to do)")
        return 0
    if verb == "prove":
        p = prove_list(con)
        print(json.dumps(p, ensure_ascii=False) if as_json else render_prove(p))
        return 0
    if verb == "settle":
        if len(args) != 1:
            sys.exit("usage: task settle ID")
        # 06/11/2026 (supervisor-settle-in-fila-06-11): dopo un ok in blocco arrivano decine di settle insieme, uno per
        # compito; uno alla volta, cosi' i controlli sullo stesso repository non si pestano (25 git fetch verso GitHub)
        import fcntl
        lockf = open(str(db_path()) + ".settle.lock", "a")
        fcntl.flock(lockf, fcntl.LOCK_EX)
        rc, text = settle(con, args[0])
        print(text, file=sys.stderr if rc == 3 else sys.stdout)
        return rc
    if verb == "resettle":   # 27/11/2026 (supervisor-rossi-ricontrollo-27-11)
        import fcntl
        run_lock = open(str(db_path()) + ".resettle.lock", "a")
        try:   # un giro alla volta: quello di prima puo' essere ancora dentro un controllo lungo
            fcntl.flock(run_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("task resettle: another round is running", file=sys.stderr)
            return 0
        out = resettle(con)
        text = render_resettle(out)
        if as_json:
            print(json.dumps(out, ensure_ascii=False))
        elif text:
            print(text)
        if text and "--log" in args:
            _resettle_log(text)
        return 0
    if verb == "decisioni":
        d = decisions(con)
        print(json.dumps(d, ensure_ascii=False) if as_json else render_decisions(d))
        return 0
    if verb == "cause":
        cause, note, by = _opt(args, "--cause"), _opt(args, "--note"), _opt(args, "--by")
        if not args or not cause:
            sys.exit('usage: task cause ID [ID...] --cause C [--note "frase"] [--by B]')
        cause_set(con, args, cause, note, by)
        return 0
    if verb == "stall-check":
        new = stall_check(con)
        print(json.dumps(new, ensure_ascii=False) if as_json else (render_commitments(new) if new else ""))
        return 0
    if verb == "step":
        nxt, by = _opt(args, "--next"), _opt(args, "--by")
        if len(args) < 2:
            sys.exit('usage: task step ID "text" [--next "next step"] [--by B]')
        get_task(con, args[0])
        con.execute("INSERT INTO steps (task, at, by_, kind, text, next) VALUES (?,?,?,?,?,?)",
                    (args[0], now(), by, "step", " ".join(args[1:])[:500], (nxt or "")[:300] or None))
        con.execute("UPDATE tasks SET updated_at=? WHERE id=?", (now(), args[0]))
        con.commit()
        return 0
    if verb == "pause":
        reason, by, waits, since = _opt(args, "--reason"), _opt(args, "--by"), _opt(args, "--waits"), _opt(args, "--since")
        recheck, cause = _opt(args, "--recheck"), _opt(args, "--cause")
        undo, undo_how = parse_undo(args, "pause")
        at_pc = "pc" if _flag(args, "--al-pc") else ("here" if _flag(args, "--da-qui") else None)
        is_prova, release, web = _flag(args, "--prova"), _opt(args, "--release"), _opt(args, "--web")
        if not args or not reason:
            sys.exit("usage: task pause ID --reason R [--by B] [--waits person|external|standby] [--recheck 2d|ISO] [--since EPOCH|ISO] [--cause C] [--undo si|no|in-parte] [--undo-how T] [--al-pc|--da-qui] [--prova [--release TAG] [--web VERSION]]")
        if (release or web) and not is_prova:
            sys.exit("task pause: --release and --web go with --prova")
        if is_prova and waits not in ("person", "user"):
            sys.exit("task pause: --prova goes with --waits person (the person tests)")
        for v, what in ((release, "--release"), (web, "--web")):
            if v is not None and not PROVA_VAL_RE.fullmatch(v):
                sys.exit(f"task pause: {what} is one word (letters, digits, . _ -), at most 80 characters")
        prova_json = json.dumps({"release": release, "web": web}) if is_prova else None
        cause = " ".join(cause.split()) if cause else None
        if cause and len(cause) > CAUSE_MAX:
            sys.exit(f"task pause: --cause over {CAUSE_MAX} characters")
        if waits not in (None, "person", "user", "external", "standby"):
            sys.exit("task pause: --waits takes person, external or standby")
        if recheck is not None and waits != "external":
            sys.exit("task pause: --recheck goes with --waits external")
        since_at = recheck_at = None
        if since:
            try:
                since_at = int(since) if since.isdigit() else int(__import__("datetime").datetime.fromisoformat(since).timestamp())
            except ValueError:
                sys.exit("task pause: --since wants an epoch or an ISO time (2026-10-18T09:00)")
        if recheck:
            m = re.match(r"^(\d+)([mhd])$", recheck.strip())
            try:
                recheck_at = (now() + int(m.group(1)) * {"m": 60, "h": 3600, "d": 86400}[m.group(2)] if m
                              else int(__import__("datetime").datetime.fromisoformat(recheck).timestamp()))
            except ValueError:
                sys.exit("task pause: --recheck wants a duration (30m, 6h, 2d) or an ISO time (2026-11-02T09:00)")
        row = get_task(con, args[0])
        if row["state"] not in OPEN_STATES:
            sys.exit(f"task {args[0]}: already {row['state']}")
        con.execute("UPDATE pauses SET resumed_at=? WHERE task=? AND resumed_at IS NULL", (now(), args[0]))
        con.execute("INSERT INTO pauses (task, at, by_, reason, resumed_at, waits, since, recheck, cause, undo, undo_how, at_pc, prova) VALUES (?,?,?,?,NULL,?,?,?,?,?,?,?,?)",
                    (args[0], now(), by, reason[:300], waits if waits in ("external", "standby") else ("person" if waits else None), since_at, recheck_at, cause, undo, undo_how, at_pc, prova_json))
        con.commit()
        return 0
    if verb == "closed":
        day = args[0] if args and not args[0].startswith("-") else None
        if day:
            try:
                __import__("datetime").date.fromisoformat(day)
            except ValueError:
                sys.exit("usage: task closed [AAAA-MM-GG] [--json]")
        out = closed(con, day)
        if as_json:
            print(json.dumps(out, ensure_ascii=False))
        else:
            print(f"{out['date']}: {len(out['rows'])}")
            for x in out["rows"]:
                print(f"- {x['task']} · {x['outcome']} · {time.strftime('%H:%M', time.localtime(x['at']))} · {x['proof']['kind']}: {x['proof']['value'][:80]}")
            for d in out["days"]:
                print(f"  {d['date']}: {d['n']}")
        return 0
    if verb == "standby":
        tid = args[0] if args and not args[0].startswith("-") else None
        if tid is None:
            out = standby_list(con)
            print(json.dumps(out, ensure_ascii=False) if as_json else "\n".join(f"{x['task']} · {time.strftime('%d/%m %H:%M', time.localtime(x['since']))} · {x['reason']}" for x in out))
            return 0
        off, reason, by = _flag(args, "--off"), _opt(args, "--reason"), _opt(args, "--by")
        set_ = standby_set(con, tid, not off, by, reason or M("tasks.standby_reason", person=M("tasks.person"), device="CLI"))
        if set_ is None:
            sys.exit(f"task standby {tid}: not an open task")
        if not set_:
            sys.exit(f"task standby {tid}: not in stand by")
        return 0
    if verb == "resume":
        get_task(con, args[0])
        con.execute("UPDATE pauses SET resumed_at=? WHERE task=? AND resumed_at IS NULL", (now(), args[0]))
        con.execute("UPDATE tasks SET updated_at=? WHERE id=?", (now(), args[0]))
        con.commit()
        return 0
    if verb == "importance":
        tid, cwd = (args[0] if args and not args[0].startswith("-") else None), _opt(args, "--cwd")
        if tid:
            r = get_task(con, tid)
            res = {**importance_of(con, r), "task": tid}
        else:
            res = importance_for_cwd(con, cwd or os.getcwd())
        if res is None:
            res = {"importance": None, "task": None, "source": None, "why": None}
        print(json.dumps(res, ensure_ascii=False) if as_json else (f"{res['task']}: {res['importance']} ({res['source']}: {res['why']})" if res["task"] else "-"))
        return 0
    if verb == "amend":
        check, to = _opt(args, "--check"), _opt(args, "--timeout")
        imp = _opt(args, "--importance")
        expected, kind, proof, by = _opt(args, "--outcome"), _opt(args, "--kind"), _opt(args, "--proof"), _opt(args, "--by")
        if not args:
            sys.exit("usage: task amend ID [--check CMD] [--timeout S] [--outcome TEXT] [--kind K] [--proof P] [--importance alta|media|bassa]")
        try:
            to = int(to) if to is not None else None
        except ValueError:
            sys.exit("task amend: --timeout wants seconds")
        errs = amend(con, args[0], check, to, expected, kind, proof, by, imp)
        if errs:
            print("\n".join(errs), file=sys.stderr)
            return 2
        return 0
    if verb == "short":
        by = _opt(args, "--by")
        if len(args) != 2:
            sys.exit('usage: task short ID "testo" [--by B]')
        errs = set_short(con, args[0], args[1], by)
        if errs:
            print("\n".join(errs), file=sys.stderr)
            return 2
        return 0
    if verb == "confirmed":
        get_task(con, args[0])
        hit = person_confirmed(con, args[0])   # 28/11: dopo l'ultima riapertura
        hit = hit and not prove_pending(con, args[0])   # 1.99: una prova da fare: la conferma di prima non copre questa build
        print(M("tasks.confirmed_yes" if hit else "tasks.confirmed_no", task=args[0]))
        return 0 if hit else 1
    if verb == "start":
        sess = _opt(args, "--session")
        row = get_task(con, args[0])
        if row["state"] not in OPEN_STATES:
            sys.exit(f"task {args[0]}: already {row['state']}")
        if sess:
            con.execute("UPDATE tasks SET session=? WHERE id=?", (sess, args[0]))
            if sess != row["session"]:
                place(con, args[0], "last")   # il posto era nella fila dell'altra sessione
        # 11/11 (supervisor-carta-scelta-sparita-11-11): una scelta o un ok chiesti con wait-ok restano aperti finche' la
        # persona risponde o qualcuno li ritira, anche se la sessione intanto lavora al compito: start su awaiting_ok non
        # cambia lo stato (lo faceva running, e la carta spariva dall'app e da `task ok --choice`)
        req = con.execute("SELECT options FROM approvals WHERE task=? AND by_ IS NULL ORDER BY n DESC LIMIT 1", (args[0],)).fetchone() \
            if row["state"] == "awaiting_ok" else None
        if req is None:
            set_state(con, args[0], "running")
        # 02/11: lo stato cambia dopo (wait-ok, approve): che sia partito deve restare scritto
        con.execute("INSERT INTO steps (task, at, by_, kind, text, next) VALUES (?,?,?,?,?,NULL)", (args[0], now(), sess, "start", "started"))
        con.commit()
        if req is not None:
            print(M("tasks.start_keeps_card", task=args[0], what=M("tasks.card_choice" if req["options"] else "tasks.card_ok")))
        return 0
    if verb == "result":
        # 03/11 (observe supervisor-6753df0c e altre 4): la forma del JSON con ogni errore, anche con stdin vuoto; prima
        # una sessione l'ha indovinata un campo per volta in cinque tentativi
        if len(args) != 2:
            sys.exit("usage: task result ID FILE|-\n" + M("tasks.result_shape"))
        try:
            data = _read(args[1])
        except SystemExit as e:
            print(f"{e}\n{M('tasks.result_shape')}", file=sys.stderr)
            return 1
        errs = record_result(con, args[0], data)
        if errs:
            print("\n".join(errs + [M("tasks.result_shape")]), file=sys.stderr)
            return 2
        return 0
    if verb == "check":
        # 14/10 (spunti della valutazione di Kaya): il controllo rieseguito SENZA cambiare stato ne' contare tentativi,
        # per dire al telefono verde o rosso quando la sessione si ferma. Solo `done` accetta.
        task = json.loads(get_task(con, args[0])["contract"])["task"]
        rc, tail = run_check(task)
        res = {"task": args[0], "green": rc == 0, "rc": rc, "tail": tail, "title": task.get("title") or ""}
        print(json.dumps(res, ensure_ascii=False) if as_json else f"{args[0]}: {'green' if rc == 0 else 'red'} (exit {rc})")
        return 0 if rc == 0 else 1
    if verb == "done":
        constraint, again = _opt(args, "--constraint"), _opt(args, "--remeasure")
        whens = parse_whens(again) if again is not None else []   # prima di chiudere: una data sbagliata non chiude niente
        green, res = done(con, args[0], constraint)
        print(json.dumps(res, ensure_ascii=False) if as_json else f"{args[0]}: {res['outcome']} — {res['reason']}")
        if green and whens:
            before, rc = remeasure_add(con, args[0], whens, before=(0, res["proof"]["value"].splitlines()[-2]))
            print(remeasure_said(args[0], whens, before, rc), file=sys.stderr if as_json else sys.stdout)
        return 0 if green else 1
    if verb in ("withdraw", "ritira"):   # 1.129: la carta chiusa dalla persona senza ok
        by, reason = _opt(args, "--by"), _opt(args, "--reason") or ""
        if not args or not by:
            sys.exit("usage: task withdraw ID --by B [--reason R]")
        res = withdraw(con, args[0], by, " ".join(reason.split())[:300])
        print(json.dumps(res, ensure_ascii=False) if as_json else f"{args[0]}: " + (f"card closed, back to {res['state']}" if res["closed"] else f"not waiting for an ok ({res['state']}), nothing to close"))
        return 0
    if verb == "wait-ok":
        what, where, options = _opt(args, "--what"), _opt(args, "--where"), _opt(args, "--options")
        untested, also, files = _opt(args, "--untested"), _opt(args, "--also"), _opt(args, "--files")
        desc, option_raws = _opt(args, "--desc"), []
        while "--option" in args:
            option_raws.append(_opt(args, "--option"))
        adv_text = _opt(args, "--consiglio") if "--consiglio" in args else _opt(args, "--advice")
        adv_pick = _opt(args, "--consigliata") if "--consigliata" in args else _opt(args, "--recommended")
        undo, undo_how = parse_undo(args, "wait-ok")
        urgency = pop_urgent(args)   # 1.193
        silence = parse_silence(args, "wait-ok")   # 1.159: prima di leggere l'ID (--silenzio senza valore)
        if silence and (option_raws or options is not None):
            sys.exit(M("tasks.silence_no_choice"))
        if option_raws and options is not None:
            sys.exit("task wait-ok: --options or --option, not both")
        if desc is not None and len(" ".join(desc.split())) > DESC_MAX:
            sys.exit(f"task wait-ok --desc: at most {DESC_MAX} characters")
        if option_raws or desc is not None:
            where = where or "-"   # 1.137: una scheda di scelta non pubblica niente: dove e' facoltativo
        if not what or not where or not args:
            sys.exit("usage: task wait-ok ID --what W --where D --consiglio T [--consigliata si|no] [--options \"A|B\" --consigliata N] [--untested T] [--undo si|no|in-parte] [--undo-how T] [--also ID2,ID3] [--files a.png,b.pdf]\n"
                     "       task wait-ok ID --what W --desc \"what to decide and why\" --option \"A|pros and cons|a.png\" --option \"B|…|b.png\" --consiglio T --consigliata N [--where D]   (a choice card)")
        if files is not None:
            files = parse_files(files, get_task(con, args[0])["project"], "wait-ok")
        detail = None
        if option_raws or desc is not None:
            labels, cards = parse_option_cards(option_raws, get_task(con, args[0])["project"]) if option_raws else (None, None)
            options = "|".join(labels) if labels else options
            detail = {"description": " ".join(desc.split()) if desc else None, "options": cards}
            every = (files or []) + [f for c in cards or [] for f in c["files"] or []]
            files = list({f["path"]: f for f in every}.values()) or None
        also = parse_also(con, args[0], also) if also is not None else None
        if untested is not None and len(untested) > INFO_MAX:
            sys.exit(f"task wait-ok: --untested over {INFO_MAX} characters")
        untested = " ".join(untested.split()) if untested else None
        opts = parse_options(options) if options is not None else None   # 1.81: il compito chiede una scelta
        get_task(con, args[0])
        advice = parse_advice(adv_text, adv_pick, opts)   # 1.149: dopo le opzioni (i loro errori prima), prima di scrivere
        if silence:
            why = silence_forbidden(_contract_task(get_task(con, args[0])), what, where)
            if why:
                sys.exit(M("tasks.silence_forbidden", task=args[0], why=why))
        cur = con.execute("INSERT INTO approvals (task, plan, by_, at, text, what, where_, options, untested, undo, undo_how, also, files, detail, advice, silence_until) VALUES (?,?,NULL,?,NULL,?,?,?,?,?,?,?,?,?,?,?)",
                    (args[0], None, now(), what, where, json.dumps(opts, ensure_ascii=False) if opts else None, untested, undo, undo_how, json.dumps(also) if also else None,
                     json.dumps(files, ensure_ascii=False) if files else None, json.dumps(detail, ensure_ascii=False) if detail else None,
                     json.dumps(advice, ensure_ascii=False), silence))   # la richiesta: by NULL finche' nessuno approva
        if silence:
            print(M("tasks.silence_set", task=args[0], until=_dmhm(silence)))
        urgent_new(con, args[0], cur.lastrowid, urgency)
        set_state(con, args[0], "awaiting_ok")
        con.commit()
        r = standing_apply(con, args[0])   # 23/10 20:00: un ok permanente della persona copre il compito?
        if r is not None:
            print(f"{args[0]}: approved by standing ok n{r['n']} ({r['by_']}, {r['kind']} in {r['project']})")
        else:
            orig = follows_apply(con, args[0])   # 05/11: il seguito di un compito approvato
            if orig:
                print(f"{args[0]}: approved as a follow-up of {orig}")
        return 0
    if verb == "advise":   # 1.149: il consiglio su una carta gia' aperta (nata prima della regola), o un consiglio che cambia
        adv_text = _opt(args, "--consiglio") if "--consiglio" in args else _opt(args, "--advice")
        adv_pick = next((_opt(args, f) for f in ("--option", "--consigliata", "--recommended") if f in args), None)
        if len(args) != 1:
            sys.exit("usage: task advise ID --consiglio T [--option N|--consigliata X]   (the advice on the open card of the task)")
        row = get_task(con, args[0])
        a = con.execute("SELECT n, options, advice FROM approvals WHERE task=? AND by_ IS NULL AND closed_kind IS NULL ORDER BY n DESC LIMIT 1", (args[0],)).fetchone()
        if row["state"] != "awaiting_ok" or a is None:
            sys.exit(f"task advise: {args[0]} has no open card ({row['state']}): the advice goes with task wait-ok")
        advice = parse_advice(adv_text, adv_pick, json.loads(a["options"]) if a["options"] else None, "advise")
        con.execute("UPDATE approvals SET advice=? WHERE n=?", (json.dumps(advice, ensure_ascii=False), a["n"]))
        con.execute("UPDATE tasks SET updated_at=? WHERE id=?", (now(), args[0]))
        con.commit()
        print(f"{args[0]}: advice " + ("changed" if advice_of(a["advice"]) else "added") + " — "
              + (f"{advice['option']}: " if advice["option"] else ("" if advice["approve"] else "not to approve: ")) + advice["text"])
        return 0
    if verb in ("urgente", "urgent"):   # 1.193
        return urgent_cli(con, args)
    if verb == "redo":   # 1.137: «nessuna, rifare» dal terminale, come approval_redo dal telefono
        by, reason = _opt(args, "--by"), _opt(args, "--reason")
        reason = " ".join(str(reason or "").split())[:INFO_MAX]
        if len(args) != 1 or not by or not reason:
            sys.exit("usage: task redo ID --by B --reason T")
        res = withdraw(con, args[0], by, reason, kind="redo", person=True)
        print(f"{args[0]}: " + ("redo, back to " + res["state"] if res["closed"] else "not waiting (" + res["state"] + ")"))
        return 0
    if verb == "standing":
        sub = args[0] if args else "list"
        if sub == "add":
            by, rec_id, project, kind = _opt(args, "--by"), _opt(args, "--inbox"), _opt(args, "--project"), _opt(args, "--kind")
            if not (by and rec_id and project and kind):
                sys.exit("usage: task standing add --by B --inbox MSG --project DIR --kind K   (K = outcome.kind: release, deploy, install…)")
            text = standing_text(by, rec_id)
            cur = con.execute("INSERT INTO standing (project, kind, by_, text, inbox_id, created_at, revoked_at) VALUES (?,?,?,?,?,?,NULL)",
                              (os.path.realpath(os.path.expanduser(project)), kind, by, text, rec_id, now()))
            con.commit()
            print(f"standing ok n{cur.lastrowid}: {kind} in {project} — {text}")
            return 0
        if sub == "remove":
            if len(args) != 2 or not args[1].isdigit():
                sys.exit("usage: task standing remove N")
            n = con.execute("UPDATE standing SET revoked_at=? WHERE n=? AND revoked_at IS NULL", (now(), int(args[1]))).rowcount
            con.commit()
            if not n:
                sys.exit(f"task standing remove: no standing ok n{args[1]}")
            print(f"standing ok n{args[1]} revoked")
            return 0
        if sub == "list":
            rows = con.execute("SELECT * FROM standing WHERE revoked_at IS NULL ORDER BY n").fetchall()
            if as_json:
                print(json.dumps([dict(r) for r in rows], ensure_ascii=False))
                return 0
            if not rows:
                print("no standing ok")
                return 0
            for r in rows:
                print(f"n{r['n']}  {r['kind']:<8} {r['project']}  {r['text']}")
            return 0
        sys.exit("usage: task standing add --by B --inbox MSG --project DIR --kind K | list [--json] | remove N")
    if verb in ("approve", "confirm", "ok"):
        by, text, rec_id, pin, choice = _opt(args, "--by"), _opt(args, "--text"), _opt(args, "--inbox"), _opt(args, "--pin"), _opt(args, "--choice")
        prove_arg, ko = _opt(args, "--prove"), _opt(args, "--ko")
        if verb == "ok" and (by or pin) and (args or prove_arg):
            prove_ids = parse_prove(prove_arg) if prove_arg is not None else None
            if ko is not None and not " ".join(ko.split()):
                sys.exit("task ok: --ko takes what does not work, in words")
            answer_plan(con, args, None, choice, prove_ids, ko)   # prima di leggere la casella: un errore di forma non aspetta 15 s
            ok_at = None
            if pin:
                by, text = pin_approval_text(by, pin, text)
            elif rec_id:
                text = inbox_approval_text(by, rec_id, text)
                ok_at = float(_load("cm-inbox").load(rec_id)["created"])
            else:
                sys.exit("task ok: an answer of the person needs --inbox MSG (their message from the last hour in this session's inbox) or --pin P; a device's answer arrives through the relay")
            for line in answer(con, args, by, text, ok_at, choice, prove_ids, " ".join(ko.split()) if ko is not None else None,
                               origin="pin" if pin else "chat", caller=_caller_session() or None):
                print(line)
            return 0
        if not (by or pin) or not args:
            sys.exit(f"usage: task {verb} ID --by B (--inbox MSG [--text NOTE] | --pin P [--text NOTE])" + (" [--what W] [--where D] [--choice C]" if verb == "approve" else "")
                     + (" [--choice C] [--prove 72-80] [--ko TEXT]   (or: task ok --prove 72-80 --by B --inbox MSG)" if verb == "ok" else ""))
        ok_at = None
        row = get_task(con, args[0])
        if pin:
            by, text = pin_approval_text(by, pin, text)   # 23/10 17:14: la prova e' il PIN, da qualunque sessione o shell
        elif rec_id:
            text = inbox_approval_text(by, rec_id, text, row["session"] or json.loads(row["contract"])["task"]["where"].get("session"))
            ok_at = float(_load("cm-inbox").load(rec_id)["created"])   # 1.99: la carta deve essere nata prima del messaggio
        else:
            # 01/11 (ok_variabile): prima bastava una variabile d'ambiente, o togliere CLAUDECODE, e una sessione
            # scriveva un ok a nome della persona. Da riga di comando ora non c'e' un --text che basti, da nessuna shell. Il tocco su un
            # dispositivo passa dal processo del relay, senza questa CLI
            sys.exit(f"task {verb}: an ok needs --inbox MSG (a message of the person from the last hour in this session's inbox) or --pin P; a device's ok arrives through the relay")
        if verb == "confirm":   # 04/11: come `task ok`: con prove in vigore la conferma le segna, altrimenti restava rossa
            for line in answer(con, [args[0]], by, text, ok_at, origin="pin" if pin else "chat", caller=_caller_session() or None):
                print(line)
            return 0
        approve(con, args[0], by, text, _opt(args, "--what"), _opt(args, "--where"), choice, ok_at=ok_at)
        caller = _caller_session() or None   # 04/11: come Approva nell'app, la sessione del compito e la master lo sanno
        sess = row["session"] or (_contract_task(row).get("where") or {}).get("session")
        did = M("tasks.answer_did_choice", choice=choice) if choice else M("tasks.answer_did_ok")
        for name in dict.fromkeys(n for n in (sess, root_session()) if n and n != caller):
            _talk(name, M("tasks.answer_told", person=M("tasks.person"), task=args[0], did=did, quote=" ".join(text.split())[:200], where=M("tasks.answer_where", origin="pin" if pin else "chat"))
                  + ("\n\n" + card_for(row) if is_remote_session(name) else ""))
        return 0
    if verb == "tidy":
        if _flag(args, "--archive"):
            res = tidy_rows(con, 0, 4, TIDY_ARCHIVE_MAX)
        elif _flag(args, "--today"):
            t = time.localtime()
            res = tidy_rows(con, int(time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))))
        else:
            res = tidy(con, dry=_flag(args, "--dry-run"))
        print(json.dumps(res, ensure_ascii=False) if as_json else "\n".join(f"{x['task']}: {x['kind']} — regola {x['rule']}: {x['text']}" for x in res))
        return 0
    if verb in ("silenzio", "silence"):   # 1.159: il tasto «Dai per risolto se tace» (op silence) e il terminale
        if not args:
            sys.exit("usage: task silenzio ID [3d|48h|AAAA-MM-GG|off]")
        tid = args.pop(0)
        off = bool(args) and args[0] == "off"
        until = None if off else parse_silence(["--silenzio", *args[:1]], "silenzio")
        res = silence_set(con, tid, until)
        if res.get("error"):
            sys.exit(res["error"])
        print(json.dumps(res, ensure_ascii=False) if as_json else res["text"])
        return 0
    if verb in ("silenzio-check", "silence-check"):   # 1.159: la guardia lo lancia con tidy
        res = silence_due(con)
        print(json.dumps(res, ensure_ascii=False) if as_json else "\n".join(f"{x['task']}: {x['outcome']} — {x['reason']}" for x in res))
        return 0
    if verb in ("silenzi", "silences"):   # 1.159: le chiusure per silenzio assenso (il recap del mattino)
        hours = float(_opt(args, "--hours", 24))
        res = silences_since(con, now() - int(hours * 3600))
        print(json.dumps(res, ensure_ascii=False) if as_json else "\n".join(f"{x['task']}: {x['outcome']} — {x['reason']}" for x in res))
        return 0
    if verb == "auto-close":
        hours = float(_opt(args, "--hours", AUTO_CLOSE_H))
        res = auto_close(con, hours)
        print(json.dumps([{"task": t, "green": g} for t, g in res]) if as_json else "\n".join(f"{t}: {'done' if g else 'red, left open'}" for t, g in res))
        return 0
    if verb == "cancel":
        get_task(con, args[0])
        set_state(con, args[0], "cancelled")
        con.commit()
        return 0
    if verb == "reopen":   # 28/11/2026 (supervisor-autoclose-prova-28-11): un compito chiuso per errore torna aperto
        why, by = _opt(args, "--reason"), _opt(args, "--by") or M("tasks.person")
        ids = [a for a in args if not a.startswith("-")]   # _opt toglie le opzioni e i loro valori
        if len(ids) != 1 or not why:
            sys.exit('usage: task reopen ID --reason "perche\'" [--by B] [--json]')
        rc, text, state, gone = reopen(con, ids[0], by, " ".join(why.split()))
        if as_json:
            print(json.dumps({"task": ids[0], "reopened": rc == 0, "state": state, "prove_superseded": gone}, ensure_ascii=False))
        else:
            print(text, file=sys.stderr if rc else sys.stdout)
        return rc
    if verb == "board":
        b = board(con)
        since = _opt(args, "--since", "6h")
        if _flag(args, "--timeline"):
            # fase 2 (03/10): sotto i conteggi, la cronologia delle sessioni (prompt, test, commit, esiti, compiti)
            spec = importlib.util.spec_from_file_location("cm_timeline", HERE / "cm-timeline.py")
            tl_mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(tl_mod)
            b["timeline"] = tl_mod.timeline(tl_mod.parse_since(since))
        if as_json:
            print(json.dumps(b, ensure_ascii=False))
            return 0
        print("  ".join(f"{s} {n}" for s, n in b["counts"].items() if n) or "no tasks")
        for key in ("awaiting_ok", "running", "failed"):
            for r in b[key]:
                last = r["last"]
                print(f"{key:<11} {r['id']}  {r['title']}" + (f"  [{last['outcome']} #{last['attempt']}: {last['reason']}]" if last else ""))
        if "timeline" in b:
            print("\n" + tl_mod.render(b["timeline"]))
        return 0
    if verb == "constraint":
        sub = args.pop(0) if args else ""
        project, topic = _opt(args, "--project"), _opt(args, "--topic")
        if sub == "add":
            if not args or not (project or topic):
                sys.exit("usage: task constraint add (--project P | --topic T) TEXT")
            con.execute("INSERT INTO constraints (project, topic, text, source, at) VALUES (?,?,?,?,?)",
                        (project, topic, " ".join(args), None, now()))
            con.commit()
            return 0
        if sub == "list":
            rows = [dict(r) for r in con.execute("SELECT * FROM constraints ORDER BY n")
                    if (not project or r["project"] == project) and (not topic or r["topic"] == topic)]
            print(json.dumps(rows, ensure_ascii=False) if as_json else "\n".join(f"{r['project'] or '#' + str(r['topic'])}: {r['text']}" for r in rows))
            return 0
        sys.exit("usage: task constraint add|list")
    sys.exit(f"task: unknown verb {verb}")


# ------------------------------------------------------------------ importanza (05/11/2026, supervisor-importanza-compito-05-11)
IMPORTANCE = ("alta", "media", "bassa")
IMPORTANCE_LOW_TYPES = ("chore", "verify", "test", "tests", "test-fix")
HIGH_STAKES_DEFAULT = ("clienti", "enti")
# i verbi che non cambiano il registro: dopo di loro il file dell'importanza non si riscrive
IMPORTANCE_READ_ONLY = ("show", "list", "impegni", "importance", "closed", "board", "check", "confirmed", "pagella", "unproven",
                        "login-check", "prove", "decisioni", "stall-check", "silenzi", "silences", "works", "area", "areas", "place", "work-file", "works-import", "help", "-h", "--help")


def importance_path():
    """Il file che fable-director (advice.py, nella statusline) legge invece di lanciare un processo: ~/.claude/supervisor/
    task-importance.json, fisso nella home (CM_IMPORTANCE_FILE per i test)."""
    p = os.environ.get("CM_IMPORTANCE_FILE")
    return Path(p) if p else Path.home() / ".claude" / "supervisor" / "task-importance.json"


def high_stakes_dirs():
    """Le cartelle ad alta posta (tasks.high_stakes_dirs, relative alla radice dei progetti o assolute): un compito li' e'
    alto. Senza config: clienti, enti."""
    cm_, cfg = _cfg()
    lst = (cfg.get("tasks") or {}).get("high_stakes_dirs")
    lst = list(HIGH_STAKES_DEFAULT) if lst is None else [str(x) for x in lst if str(x).strip()]
    root = os.path.expanduser(str((cfg.get("workspace") or {}).get("root") or "~/Desktop/workspaces"))
    if cm_:
        root = cm_.expand(root)
    return [os.path.normpath(x if os.path.isabs(os.path.expanduser(x)) else os.path.join(root, x)) for x in (os.path.expanduser(y) for y in lst)]


def _under(path, base):
    path, base = os.path.normpath(str(path)), os.path.normpath(str(base))
    return path == base or path.startswith(base.rstrip(os.sep) + os.sep)


def importance_of(con, row):
    """{importance, source, why} di un compito: quella dichiarata nel contratto (task.importance) o, senza, dedotta dai
    fatti del registro, mai dal testo e senza modello: alta con un ok che ha undo no, con un esito deploy (scrive in
    produzione), in una cartella ad alta posta (clienti, enti, tasks.high_stakes_dirs); bassa per i tipi chore e prova;
    media altrimenti."""
    t = json.loads(row["contract"])["task"]
    if t.get("importance") in IMPORTANCE:
        return {"importance": t["importance"], "source": "declared", "why": M("tasks.imp_declared")}
    if con.execute("SELECT 1 FROM approvals WHERE task=? AND undo='no' LIMIT 1", (row["id"],)).fetchone():
        return {"importance": "alta", "source": "inferred", "why": M("tasks.imp_undo_no")}
    if (t.get("outcome") or {}).get("kind") == "deploy":
        return {"importance": "alta", "source": "inferred", "why": M("tasks.imp_deploy")}
    hs = next((d for d in high_stakes_dirs() if row["project"] and _under(row["project"], d)), None)
    if hs:
        return {"importance": "alta", "source": "inferred", "why": M("tasks.imp_dir", dir=os.path.basename(hs))}
    if str(t.get("type") or "") in IMPORTANCE_LOW_TYPES:
        return {"importance": "bassa", "source": "inferred", "why": M("tasks.imp_low", type=t.get("type"))}
    return {"importance": "media", "source": "inferred", "why": M("tasks.imp_medium")}


def active_by_dir(con):
    """{cartella: voce} col compito attivo di ogni cartella dei compiti aperti: prima uno in corso (running), poi quello
    con l'ultimo passo piu' recente. La voce: {importance, task, source, why, state running|open, last_step_at}."""
    best = {}
    for r in con.execute("SELECT * FROM tasks WHERE state IN (%s) AND project IS NOT NULL AND %s" % (",".join("?" * len(OPEN_STATES)), NOT_QUICK_SQL), OPEN_STATES).fetchall():
        last = max(int(r["updated_at"] or 0), int(r["created_at"] or 0),
                   int(con.execute("SELECT MAX(at) FROM steps WHERE task=?", (r["id"],)).fetchone()[0] or 0))
        key = (r["state"] == "running", last, r["id"])
        d = os.path.normpath(r["project"])
        if d not in best or key > best[d][0]:
            best[d] = (key, r, last)
    out = {}
    for d, (_, r, last) in sorted(best.items()):
        out[d.replace(os.sep, "/")] = {**importance_of(con, r), "task": r["id"], "state": "running" if r["state"] == "running" else "open",
                                      "last_step_at": last}
    return out


def importance_for_cwd(con, cwd):
    """La voce della cartella piu' vicina fra cwd e quelle sopra, o None."""
    dirs = active_by_dir(con)
    p = os.path.normpath(os.path.abspath(os.path.expanduser(str(cwd))))
    while True:
        hit = dirs.get(p.replace(os.sep, "/"))
        if hit:
            return hit
        up = os.path.dirname(p)
        if up == p:
            return None
        p = up


def write_importance(con):
    """Riscrive il file dell'importanza (tmp + rename); un errore di scrittura non ferma il comando."""
    f = importance_path()
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_name(f"{f.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"version": 1, "updated_at": now(), "dirs": active_by_dir(con)}, ensure_ascii=False))
        os.replace(tmp, f)
    except OSError:
        pass


def cli(argv):
    """main, poi, per un verbo che puo' aver cambiato il registro, il file dell'importanza."""
    try:
        return main(argv)
    finally:
        if argv and argv[0] not in IMPORTANCE_READ_ONLY and db_path().exists():
            try:
                c = connect(create=False)
                if c is not None:
                    write_importance(c)
                    c.close()
            except sqlite3.Error:
                pass



# ------------------------------------------------------------------ la corsia: le letture della guardia
def lane_covered(con, cwd):
    """Per cm-lane-guard (spostata qui il 26/11/2026, supervisor-directory-hook-credenziali-26-11): (coperto, motivo). Il compito copre la
    cartella se il comando gira dentro la sua."""
    real = os.path.realpath(cwd)
    for r in con.execute("SELECT t.id, t.plan, t.state, t.project, t.contract, p.approved_at FROM tasks t "
                         "LEFT JOIN plans p ON p.id = t.plan WHERE t.state IN ('running', 'approved')"):
        proj = os.path.realpath(r["project"])
        if real != proj and not real.startswith(proj.rstrip("/") + "/"):
            continue
        task = json.loads(r["contract"])["task"]
        if r["plan"] and r["approved_at"] and not task.get("hold"):
            return True, f"task {r['id']} of approved plan {r['plan']}"
        if con.execute("SELECT 1 FROM approvals WHERE task=? AND by_ IS NOT NULL", (r["id"],)).fetchone():
            return True, f"task {r['id']} approved"
    return False, ""


def lane_waiting_start(con, cwd):
    """22/11/2026 (supervisor-guardia-ok-start-22-11, nota supervisor-d5ee4048): l'id di un compito di questa cartella
    che ha gia' l'ok registrato ma non e' ancora partito (assigned, o proposed dopo task approve), o None. Il push resta
    negato, ma il rifiuto dice di lanciare `supervisor task start ID` invece di «non c'è un ok registrato»: il 22/11 una
    sessione con l'ok in mano ha letto che l'ok mancava."""
    real = os.path.realpath(cwd)
    for r in con.execute("SELECT t.id, t.project FROM tasks t WHERE t.state IN ('assigned', 'proposed') ORDER BY t.id"):
        proj = os.path.realpath(r["project"])
        if real != proj and not real.startswith(proj.rstrip("/") + "/"):
            continue
        if con.execute("SELECT 1 FROM approvals WHERE task=? AND by_ IS NOT NULL", (r["id"],)).fetchone():
            return r["id"]
    return None


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
