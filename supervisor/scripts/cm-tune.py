#!/usr/bin/env python3
"""supervisor model / effort — cambiare modello o effort di un'altra sessione, SOLO per quella sessione.

  supervisor model  <nome> <modello>   uno degli id di tune.models (per esempio claude-sonnet-5-5)
  supervisor effort <nome> <livello>   uno di tune.efforts (low, medium, high, xhigh, max)

Scritti come comando («/model sonnet», «/effort medium») i due cambi salvano anche il DEFAULT per le sessioni
nuove: Claude Code riscrive ~/.claude/settings.json sostituendo il file (provato il 16/09/2026 alle 11:30, l'inode
cambia), quindi nessun lock e nessun ripristino avrebbero protetto le altre sessioni. Aperti SENZA argomento, i due
selettori offrono invece «s to use this session only»: il cambio vale per quella sessione e settings.json resta
identico (provato nello stesso giro: «Set model to Sonnet 5 for this session only», «Set effort level to low (this
session only)»). Qui si guida il selettore e si preme `s`, mai Invio.

Il modello si cerca per ETICHETTA nel selettore (tune.models[].pick), non per posizione: l'ordine delle voci puo'
cambiare fra versioni e account. L'effort e' un cursore orizzontale: si porta in fondo a sinistra e poi avanti di
quanti gradini serve. Nel selettore del modello le frecce laterali cambiano l'effort, quindi li' solo Su e Giu'.

Si agisce solo su una sessione ferma al prompt: niente spinner di lavoro, nessun dialogo aperto, niente testo
scritto dall'utente sulla riga del prompt (il suggerimento grigio di Claude Code non conta: SGR 2). Il risultato vale
solo se nel riquadro compare la conferma «this session only»; altrimenti Esc e un errore.

  supervisor permissions <nome> <modalita'>   default, acceptEdits, plan, auto, bypassPermissions (contratto 1.69)

La modalita' dei permessi non ha un selettore: si cambia con Shift+Tab, che fa girare le modalita' nel piè di pagina
sotto il prompt. Dal vivo il 15/10/2026 su Claude Code 2.1.300, con una sessione partita con
--dangerously-skip-permissions: manual → accept edits → plan → bypass permissions → auto → manual. Il piè si ridisegna
anche 5 s dopo il tasto, e due tasti ravvicinati si perdevano: si preme una volta, si aspetta che il piè cambi e solo
allora si preme di nuovo. Vale anche con la sessione al lavoro e con testo scritto nel prompt (Shift+Tab non lo
tocca); non con un dialogo aperto. Al massimo un giro: se la modalita' non c'e', la sessione torna a quella di partenza.

Dalla 2.1.301, verso un modello con la finestra piu' piccola una conversazione troppo lunga viene prima riassunta dal
modello di prima, con lo spinner «Compacting conversation»: la conferma arriva solo dopo. Finche' lo schermo mostra il
riassunto non si preme Esc, che lo interromperebbe, e si aspetta fino a tune.compact_timeout_s; scaduto quel tempo,
uscita 4 e niente Esc: il cambio resta in corso.

Dalla 2.1.309-310 (24/10/2026, dal telefono: «il cambio modello non sembra applicarsi», su una sessione ferma al
limite di Fable), in una conversazione che ha gia' dei turni «s» non cambia subito: apre un secondo dialogo, «Switch
model? … This conversation is cached for the current model» con «1. Yes, switch to <modello>» e «2. No, go back».
Lo strumento aspettava la conferma, non arrivava, e l'Esc finale chiudeva tutto con «Kept model as …». Ora, se il
dialogo compare, si preme «1» (mai Invio) e si aspetta la conferma di sempre; se poi la conferma non arriva, «2» e
Esc. In una conversazione senza turni il dialogo non c'e' e non cambia niente.

Uscite: 0 fatto; 1 sessione assente; 2 valore o uso non validi; 3 sessione non ferma al prompt (per i permessi: un
dialogo aperto); 4 selettore, conferma o piè non arrivati, riassunto del cambio ancora in corso, o modalita' fuori dal
giro; 5 sessione su un altro host (solo permessi). La prima riga dell'output e' il testo per chi chiama (il relay la
gira al polso).
"""
import importlib.util
import os
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cm = _load("cm-config")
sessions = _load("cm-sessions")
CFG = cm.load(warn=False)
M = lambda k, **kw: cm.msg(CFG, k, **kw)  # noqa: E731
T = CFG.get("tune") or {}
WAIT_S = float(T.get("timeout_s") or 8)
COMPACT_WAIT_S = float(T.get("compact_timeout_s") or 300)
COMPACTING = "Compacting conversation"   # lo spinner del riassunto (Claude Code 2.1.301), anche prima di un cambio di modello
SWITCH_WAIT_S = float(T.get("switch_timeout_s") or 30)   # dopo «1» nel dialogo «Switch model?»: hook e ridisegno
EFFORT_ASK = "Change effort level?"   # 24/12/2026, 2.1.353-357: lo stesso dialogo dopo «s» in /effort
SWITCH_ASK, SWITCH_YES = "Switch model?", "Yes, switch to"   # 2.1.309-310: il dialogo dopo «s» in una conversazione in cache
ORDER =["low", "medium", "high", "xhigh", "max", "ultracode"]   # le posizioni del cursore, da sinistra
# Claude Code 2.1.283 (dal vivo il 26/09/2026): la lista di /model scorre — sette voci a schermo su undici, «↑ n.» sulla
# prima riga visibile e «↓ n.» sull'ultima quando ce ne sono altre, «… +4 models» in coda; sulla riga del cursore la
# freccia lascia il posto a «❯». Giu' oltre l'ultima voce torna alla prima.
# 16/11/2026 (supervisor-modello-win-16-11): la descrizione dopo l'etichetta (gruppo 4) e il segno del modello attuale
# anche nella forma della console di Windows («√» invece di «✔»; il cursore e' «>», gia' accettato)
PICK_ROW = re.compile(r"^\s*[↑↓]?\s*(❯|>)?\s*[↑↓]?\s*(\d+)\.\s+(.+?)(?:\s+[✔√])?(?:\s{2,}(.*))?$")
DIM = re.compile(r"\x1b\[[0-9;]*m")
# 10/10 (dal telefono: effort di una sessione su win → «sessione assente»): una sessione su un altro host si guida con
# la sua console (adattatore, su Windows cm-console.ps1), una chiamata per lettura o per gruppo di tasti. Li' il
# prompt e il cursore sono «>», e il suggerimento grigio non si distingue dal testo scritto: non si controlla.
REMOTE = {}   # nome come lo chiama il relay → (adattatore, nome di la')
# 05/11/2026 (supervisor-modello-stato-05-11, la persona: «se si cambia modello durante un turno, l'operazione riesca»):
# un cambio a sessione occupata non si rifiuta piu': resta in attesa qui, lo stato lo da' gia' come scelto (annotato in
# tune.file) e supervisor lo applica a fine turno (Stop hook; per win il giro di `hosts poll`), prima del prompt dopo
PENDING_WAIT_S = 180


def pending_path(name):
    return Path(cm.expand(CFG["state_dir"])) / "tune-pending" / (re.sub(r"[^A-Za-z0-9._-]", "_", name) + ".json")


def pending_of(name):
    import json
    try:
        d = json.loads(pending_path(name).read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_pending(name, _replace=False, **kv):
    """Un cambio in attesa, unito a quelli gia' li'; _replace scrive solo questi (cio' che resta dopo un'applicazione)."""
    import json
    d = {} if _replace else pending_of(name)
    d.update(kv)
    d["at"] = time.time()
    f = pending_path(name)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f"{f.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(d))
    os.replace(tmp, f)


def _pending_log(text):
    try:
        f = pending_path("x").parent / "apply.log"
        with open(f, "a") as fh:
            fh.write(time.strftime("%Y-%m-%dT%H:%M:%S ") + text + "\n")
    except OSError:
        pass


def spawn_apply(name):
    """Stacca l'esecutore che applica il cambio in attesa appena la casella e' libera (un lock evita i doppi)."""
    import subprocess
    lock = pending_path(name).with_suffix(".lock")
    try:
        if lock.exists() and time.time() - lock.stat().st_mtime < PENDING_WAIT_S * 3 + 120:
            return False
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_text(str(time.time()))
    except OSError:
        return False
    if os.environ.get("CM_TUNE_SPAWN"):   # i test: si scrive, niente processo
        with open(os.environ["CM_TUNE_SPAWN"], "a") as f:
            f.write(name + "\n")
        return True
    subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "apply-pending", name],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return True


def apply_pending(name, wait_s=PENDING_WAIT_S):
    """L'esecutore: aspetta la casella vuota, poi il modello e l'effort in attesa, coi comandi di sempre. Un cambio
    riuscito o rifiutato per un motivo vero (valore, selettore) esce dall'attesa; uno ancora occupato resta."""
    import subprocess
    lock = pending_path(name).with_suffix(".lock")
    try:
        end = time.time() + wait_s
        while time.time() < end:
            d = pending_of(name)
            if not d:
                return 0
            ok, why = prompt_ready(name)
            if ok:
                break
            if why == "dialog":
                _pending_log(f"{name}: a dialog is open, the change waits")
                return 3
            time.sleep(2)
        else:
            _pending_log(f"{name}: never idle in {wait_s} s, the change waits")
            return 3
        rc_all = 0
        for what in ("model", "effort"):
            value = d.get(what)
            if not value:
                continue
            r = subprocess.run([sys.executable, str(Path(__file__).resolve()), what, name, str(value)], capture_output=True, text=True,
                               env={**os.environ, "CM_TUNE_APPLYING": "1"}, timeout=COMPACT_WAIT_S + 120)
            _pending_log(f"{name}: {what} {value} → rc {r.returncode} {(r.stdout or '').strip().splitlines()[:1]}")
            if r.returncode == 3:   # tornata occupata: resta in attesa per il fine turno dopo
                return 3
            cur = pending_of(name)
            cur.pop(what, None)
            if [k for k in cur if k != "at"]:
                save_pending(name, _replace=True, **{k: v for k, v in cur.items() if k != "at"})
            else:
                pending_path(name).unlink(missing_ok=True)
            rc_all = rc_all or r.returncode
        return rc_all
    finally:
        lock.unlink(missing_ok=True)


def _queue_if_busy(name, why, **change):
    """Una sessione occupata (non un dialogo, non testo scritto): il cambio resta in attesa e lo stato lo da' gia'."""
    if why != "busy" or os.environ.get("CM_TUNE_APPLYING"):
        return False
    save_pending(name, **{k: (v["id"] if isinstance(v, dict) else v) for k, v in change.items()})
    remember(name, **change)
    return True
GLYPHS = ("❯",)
KEYMAP = {"Escape": "Esc", "Enter": "Enter", "Up": "Up", "Down": "Down", "Left": "Left", "Right": "Right"}


def tmux(*args):
    import subprocess
    return subprocess.run(sessions.TMUX + list(args), capture_output=True, text=True)


def screen(name, escapes=False):
    if name in REMOTE:
        a, n = REMOTE[name]
        return a.session_console(n)["screen"]
    return tmux("capture-pane", "-p", "-J", *(["-e"] if escapes else []), "-t", name).stdout


def keys(name, *k, pause=0.12):
    if name in REMOTE:
        a, n = REMOTE[name]
        a.session_console(n, [KEYMAP.get(x) or "text:" + x for x in k])
        return
    for x in k:
        tmux("send-keys", "-t", name, x)
        time.sleep(pause)


def flat(scr):
    """Il testo del riquadro su una riga sola, spazi compressi. In un riquadro stretto (una sessione lanciata senza
    finestra ne ha circa 34 colonne) Claude Code va a capo da se' dentro le frasi: «s to use this session only»
    arrivava spezzato su due righe e la conferma non si trovava (provato dal vivo il 16/09 alle 11:50). `-J` unisce
    solo gli a capo di tmux, non questi: le frasi si cercano qui."""
    return " ".join(str(scr or "").split())


def below_prompt(scr):
    """Il testo appiattito SOTTO l'ultima riga che comincia con «❯». Un dialogo aperto sta li' (le sue voci col
    cursore e poi il piè «… session only»); un selettore gia' chiuso sta sopra il prompt nuovo. Dopo un
    ridimensionamento tmux riallinea le righe vecchie e il piè di un selettore chiuso ricompariva sopra il prompt:
    cercarlo in tutto lo schermo faceva credere aperto un dialogo che non c'era (visto nei test il 16/09)."""
    lines = str(scr or "").splitlines()
    last = max((i for i, l in enumerate(lines) if l.lstrip().startswith(GLYPHS)), default=-1)
    return flat("\n".join(lines[last + 1:] if last >= 0 else lines)) if last >= 0 else flat(scr)


def wait_for(name, pred, timeout=None):
    """Il riquadro appena `pred` e' vero sul testo appiattito; "" allo scadere."""
    end = time.time() + (timeout or WAIT_S)
    while time.time() < end:
        scr = screen(name)
        if pred(flat(scr)):
            return scr
        time.sleep(0.25)
    return ""


def models():
    return [m for m in (T.get("models") or []) if m.get("id") and m.get("pick")]


def picks(m):
    """Le etichette del selettore che valgono per un modello: `pick` stringa o lista. Le etichette cambiano con la
    versione di Claude Code («Opus (1M context)», «Fable», «Sonnet» fino alla 2.1.280; «Opus 5.5», «Fable 5.1»,
    «Sonnet 5» dalla 2.1.283): una lista regge entrambe."""
    p = m.get("pick")
    return [p] if isinstance(p, str) else [x for x in (p or []) if isinstance(x, str)]


def efforts():
    return [e for e in (T.get("efforts") or []) if e in ORDER]


# 08/10 (dal telefono, Stop → «nothing to stop»): da Claude Code 2.1.294 la riga di stato del turno non dice piu'
# «esc to interrupt» («● Slithering… (1m 9s · ↓ 2.7k tokens)»): conta anche lo spinner, glifo + «…» + «(Ns ·» o «tokens)»
BUSY = re.compile(r"(?im)esc to interrupt|^\s*[^\w\s]\s+\w[^\n]*…\s*\([^)\n]*(?:\b\d+[smh]\b|tokens)")


def prompt_ready(name):
    """(True, "") se la sessione e' ferma al prompt vuoto; altrimenti (False, motivo)."""
    plain = flat(screen(name))
    if BUSY.search(plain) or BUSY.search(screen(name)):   # plain e' su una riga: lo spinner si cerca riga per riga
        return False, "busy"
    tail = below_prompt(screen(name))
    if re.search(r"(?i)enter to select|to use this session only|to adjust|esc to cancel", tail):   # 22/12: minuscolo dalla 2.1.355
        return False, "dialog"
    if name in REMOTE:
        return (True, "") if any(l.lstrip().startswith(GLYPHS) for l in screen(name).splitlines()) else (False, "no_prompt")
    colored = screen(name, escapes=True).splitlines()
    rows = [l for l in colored if DIM.sub("", l).lstrip().startswith("❯")]
    if not rows:
        return False, "no_prompt"
    last = rows[-1]
    after = last.split("❯", 1)[1] if "❯" in last else ""
    # il testo grigio (SGR 2) dopo ❯ e' un suggerimento di Claude Code, non testo dell'utente
    typed = re.sub(r"\x1b\[2m.*?(\x1b\[(?:0|22)?m|$)", "", after)
    if DIM.sub("", typed).strip():
        return False, "typed"
    return True, ""


def remember(name, **fields):
    """Annota il cambio riuscito per session_id in tune.file: la trascrizione lo riporta solo al turno dopo, e lo
    stato del polso deve dire subito il valore nuovo (chiesto dall'app il 16/09 alle 11:33). cm-core lo usa finche'
    la sessione non scrive un turno piu' recente dell'annotazione; da li' vince di nuovo la trascrizione."""
    import json, os, tempfile
    try:
        rows = sessions.collect(read_screen=False) + (_load("cm-hosts").remote_session_rows() if name in REMOTE else [])
        row = next((r for r in rows if (r.get("tmux") or r.get("name")) == name), None)
    except Exception:   # noqa: BLE001 — l'annotazione e' un aiuto per lo stato, il cambio e' gia' avvenuto
        row = None
    sid = (row or {}).get("session_id")
    if not sid:
        return
    p = Path(cm.expand(T.get("file") or "")) if T.get("file") else None
    if not p:
        return
    try:
        data = json.loads(p.read_text()) if p.is_file() else {}
    except (OSError, ValueError):
        data = {}
    entry = data.get(sid) or {}
    entry.update(fields)
    entry["at"] = time.time()
    data[sid] = entry
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent))
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    os.replace(tmp, p)


def picker_rows(scr):
    """[(n, etichetta, cursore, modello)] delle SOLE voci del selettore: le righe dopo l'ultimo «Select model». Sopra c'e'
    la conversazione, e un elenco numerato scritto da Claude («4. Sonnet …») non deve diventare una voce.
    `modello` e' l'inizio della descrizione, fino al primo «·»: dalla 2.1.323 le voci sono per famiglia («2. Opus») e
    il modello sta li' («Opus 5.5 · Best for everyday…»), letto dal vivo su win il 16/11 (supervisor-modello-win-16-11)."""
    lines = scr.splitlines()
    start = max((i for i, l in enumerate(lines) if "Select model" in l), default=-1)
    if start < 0:
        return []
    return [(int(m.group(2)), m.group(3).strip(), bool(m.group(1)), (m.group(4) or "").split(" · ")[0].strip())
            for m in map(PICK_ROW.match, lines[start + 1:]) if m]


def row_is(choice, label, model):
    """La voce del selettore vale per il modello scelto: per l'etichetta (fino alla 2.1.32x) o per il modello che la sua
    descrizione nomina («Opus» con «Opus 5.5 · …»: l'alias della famiglia, oggi quel modello)."""
    p = picks(choice)
    return label in p or bool(model) and model in p


def excerpt(scr, n=220):
    """Cosa c'e' in fondo allo schermo, su una riga: il riquadro sotto l'ultimo bordo «▔▔▔» (un selettore, un dialogo),
    altrimenti le righe sotto il prompt. Per dire, quando un cambio non va a segno, che cosa la sessione mostrava."""
    lines = str(scr or "").splitlines()
    top = max((i for i, l in enumerate(lines) if "▔▔▔▔" in l), default=-1)
    text = flat("\n".join(lines[top + 1:])) if top >= 0 else below_prompt(scr)
    return text[:n] + ("…" if len(text) > n else "")


class wide:
    """Allarga il riquadro per il tempo del cambio, se nessuno lo sta guardando, e poi lo rimette com'era.

    Una sessione lanciata senza finestra ha un riquadro di 34 colonne: li' il selettore di /model diventa una lista
    che scorre, le etichette si troncano («Opus (1M c… ✔») e la riga «s to use this session only» resta sotto il
    bordo — dal vivo il 16/09 alle 11:55, e nessuna lettura del testo puo' trovare cio' che non e' a schermo. Con un
    client collegato (una scheda del terminale aperta) il riquadro non si tocca mai: e' la finestra di qualcuno."""

    MIN_COLS = 100

    def __init__(self, name):
        self.name, self.old = name, None

    def __enter__(self):
        if self.name in REMOTE:
            return self   # la console di la' ha la sua misura: non e' un riquadro tmux
        r = tmux("display-message", "-p", "-t", self.name, "#{session_attached} #{window_width} #{window_height}")
        try:
            attached, w, h = (int(x) for x in r.stdout.split())
        except ValueError:
            return self
        if attached == 0 and w < self.MIN_COLS:
            self.old = (w, h)
            tmux("resize-window", "-t", self.name, "-x", "160", "-y", str(max(h, 50)))
            time.sleep(0.8)   # Claude Code ridisegna alla nuova misura
        return self

    def __exit__(self, *exc):
        if self.old:
            tmux("resize-window", "-t", self.name, "-x", str(self.old[0]), "-y", str(self.old[1]))
        return False


def open_picker(name, command, marker):
    if name in REMOTE:
        a, n = REMOTE[name]
        a.session_console(n, ["text:" + command, "wait:200", "Enter"])
    else:
        tmux("send-keys", "-t", name, "-l", command)
        time.sleep(0.2)
        tmux("send-keys", "-t", name, "Enter")
    end = time.time() + WAIT_S
    while time.time() < end:
        scr = screen(name)
        if marker in below_prompt(scr):
            return scr
        time.sleep(0.25)
    return ""


def cancel(name, marker=None):
    """Esc sul selettore. 17/10/2026 (sotto carico): il selettore di /effort arrivava DOPO l'attesa, l'Esc partiva prima
    e il selettore restava aperto. Con `marker` si guarda lo schermo fino a WAIT_S: ogni volta che il selettore c'e'
    ancora (o arriva solo ora) un altro Esc, e si smette dopo 2 s senza; mai un Esc a selettore chiuso (due Esc al
    prompt aprono il riavvolgimento)."""
    keys(name, "Escape", pause=0.3)
    if not marker:
        return
    end, quiet, sent = time.time() + WAIT_S, time.time(), 1
    while time.time() < end and time.time() - quiet < 2:
        if marker in below_prompt(screen(name)):
            if sent >= 4:
                return
            keys(name, "Escape", pause=0.3)
            sent += 1
            quiet = time.time()
        time.sleep(0.25)


def switch_dialog(scr, ask=SWITCH_ASK):
    """True se in fondo allo schermo c'e' il dialogo «Switch model?» (2.1.309-310; `ask` EFFORT_ASK per l'effort): il riquadro sotto l'ultimo bordo
    «▔▔▔». Solo li': la conversazione sopra puo' contenere le stesse parole."""
    lines = str(scr or "").splitlines()
    top = max((i for i, l in enumerate(lines) if "▔▔▔▔" in l), default=-1)
    block = flat("\n".join(lines[top + 1:])) if top >= 0 else flat("\n".join(lines[-12:]))
    return ask in block and SWITCH_YES in block


def picker_open(scr):
    """True se in fondo allo schermo c'e' ancora il selettore di /model o il dialogo «Switch model?»."""
    lines = str(scr or "").splitlines()
    top = max((i for i, l in enumerate(lines) if "▔▔▔▔" in l), default=-1)
    block = flat("\n".join(lines[top + 1:])) if top >= 0 else ""
    return "Select model" in block or switch_dialog(scr) or "to use this session only" in below_prompt(scr)


def model_confirmed(scr, choice):
    """L'esito del cambio letto per POSIZIONE, non contando: selettore e dialogo chiusi, l'ultima «Set model to … for
    this session only» a schermo nomina il modello scelto e dopo di lei non c'e' «Kept model as». 24/10/2026 dal vivo
    (2.1.310): dopo il dialogo Claude Code ridisegna e spinge righe nella cronologia; contare le conferme prima e dopo
    dava esiti sbagliati in tutti e due i versi (un cambio riuscito dato per fallito, il modello di prima stampato)."""
    if picker_open(scr):
        return None
    text = flat(scr)
    found = list(re.finditer(r"Set model to (.+?) for this session only", text))
    if not found:
        return None
    last = found[-1]
    if text.rfind("Kept model as") > last.start() or not any(last.group(1).startswith(p) for p in picks(choice)):
        return None
    return last.group(1)


def wait_model(name, choice, timeout=None):
    """La conferma del cambio (model_confirmed). Se compare il dialogo «Switch model?» (2.1.309-310) si preme «1» una
    volta, mai Invio, e si aspetta fino a SWITCH_WAIT_S: Claude Code esegue gli hook PreModelSwitch e ridisegna. None
    allo scadere, o subito se parte il riassunto (lo gestisce chi chiama, con `timeout`)."""
    end, pressed, t1 = time.time() + (timeout or WAIT_S), False, time.time()
    time.sleep(0.5)   # il selettore si chiude: prima di allora lo schermo mostra ancora la conferma del cambio precedente
    while time.time() < end:
        scr = screen(name)
        got = model_confirmed(scr, choice)
        if got:
            if os.environ.get("CM_TUNE_DEBUG"):
                print(f"[debug] conferma dopo {time.time() - t1:.1f} s" + (" (dialogo)" if pressed else ""), file=sys.stderr)
            return got
        if COMPACTING in flat(scr) and not timeout:
            return None
        if switch_dialog(scr) and not pressed:
            keys(name, "1", pause=0.3)
            pressed = True
            end = time.time() + max(timeout or WAIT_S, SWITCH_WAIT_S)
        time.sleep(0.25)
    return None


def _set_model(name, wanted):
    choice = next((m for m in models() if wanted in (m["id"], m.get("label")) or wanted in picks(m)), None)
    if not choice:
        print(M("tune.bad_model", model=wanted, choices=", ".join(m["id"] for m in models())))
        return 2
    ok, why = prompt_ready(name)
    if not ok and _queue_if_busy(name, why, model={"id": choice["id"], "label": choice.get("label")}):
        print(M("tune.model_pending", name=name, model=choice.get("label") or choice["id"]))
        return 0
    if not ok:
        print(M(f"tune.not_ready_{why}", name=name))
        return 3
    scr = open_picker(name, "/model", "to use this session only")
    if not scr:
        cancel(name, "to use this session only")
        print(M("tune.no_picker", name=name, what="/model"))
        return 4
    # verso la voce: di un salto quando e' a schermo, altrimenti una riga alla volta (la lista scorre e in fondo torna
    # in cima: un numero di riga gia' visto sotto il cursore vuol dire che la voce non c'e' in tutta la lista)
    seen, on, scr = set(), None, ""
    for _ in range(40):
        scr = screen(name)
        rows = picker_rows(scr)
        cur = next(((n, label, model) for n, label, c, model in rows if c), None)
        if not cur or cur[0] in seen:
            break
        if row_is(choice, cur[1], cur[2]):
            on = cur[2] if cur[2] in picks(choice) else cur[1]
            break
        seen.add(cur[0])
        target = next((n for n, label, _, model in rows if row_is(choice, label, model)), 0)
        keys(name, *((["Down" if target > cur[0] else "Up"] * abs(target - cur[0])) if target else ["Down"]))
        time.sleep(0.3)
    if not on:
        seen_rows = "; ".join(f"{n}. {label}" + (f" ({model})" if model and model != label else "") for n, label, _, model in picker_rows(scr))
        cancel(name, "to use this session only")
        print(M("tune.no_option", name=name, label=picks(choice)[0]))
        if seen_rows:
            print(M("tune.rows_were", rows=seen_rows))
        return 4
    keys(name, "s", pause=0.3)
    line = wait_model(name, choice)
    if not line and COMPACTING in flat(screen(name)):
        # il modello nuovo ha la finestra piu' piccola: la conversazione si riassume prima del cambio, ed Esc la fermerebbe
        line = wait_model(name, choice, timeout=COMPACT_WAIT_S)
        if not line and COMPACTING in flat(screen(name)):
            print(M("tune.compacting", name=name))
            return 4
    if not line:
        scr = screen(name)
        what = excerpt(scr)   # 16/11: cosa mostrava la sessione, prima di chiudere: un dialogo che supervisor non conosce
        if switch_dialog(scr):   # il dialogo «Switch model?» ancora aperto: «2. No, go back», poi Esc sul selettore
            keys(name, "2", pause=0.5)
        cancel(name, "to use this session only")
        print(M("tune.no_confirm", name=name))
        if what:
            print(M("tune.screen_was", screen=what))
        return 4
    line = line.strip()
    remember(name, model={"id": choice["id"], "label": choice.get("label") or line})
    print(M("tune.model_set", name=name, model=line))
    return 0


# 22/11/2026 (supervisor-effort-telefono-22-11): il 19/11 alle 20:04 /effort dal telefono ha risposto
# «/effort non si è aperto». Causa: il piè del selettore di /effort e' cambiato. Claude Code fino alla 2.1.26x scriveva
# «s for this session only»; la 2.1.330 (letto nel suo binario) usa per /effort lo stesso piè del selettore del modello,
# «←/→ to adjust · s to use this session only · Enter to save · Esc to cancel», e cm-tune aspettava solo la frase vecchia:
# il selettore era aperto, ma dopo l'attesa partiva l'Esc e il rifiuto. Ora vale la parte comune, «this session only»
# (sotto il prompt, come prima). E quando il piè offre «Enter to use this session only» senza il tasto s (la variante
# della 2.1.330 in cui Invio non salva il default) si preme Invio: e' l'unico tasto che cambia solo questa sessione.
# La conferma «Set effort level to …» puo' arrivare con le maiuscole del nome («xHigh»): si confronta senza.
EFFORT_MARK = "this session only"


def effort_session_key(scr):
    foot = below_prompt(scr).lower()
    if "enter to use this session only" in foot and "s to use this session only" not in foot and "s for this session only" not in foot:
        return "Enter"
    return "s"


def wait_effort(name, pattern, before):
    """La conferma di /effort: l'ultima corrispondenza di `pattern` quando ce n'e' una in piu' di `before` (una rimasta a schermo da un
    cambio precedente non vale per questo). 24/12/2026 (supervisor-schede-ok-24-12): in una conversazione grande e in cache Claude
    Code chiede prima «Change effort level?»; nessuno rispondeva, e dopo 10 s l'Esc annullava il cambio («conferma non arrivata»,
    22/12 dalla web app). La persona l'effort l'ha gia' scelto: si preme «1» una volta, mai Invio, come per «Switch model?»."""
    end, pressed = time.time() + WAIT_S, False
    while time.time() < end:
        scr = screen(name)
        found = re.findall(pattern, flat(scr))
        if len(found) > before:
            return found[-1]
        if not pressed and switch_dialog(scr, EFFORT_ASK):
            keys(name, "1", pause=0.3)
            pressed, end = True, time.time() + max(WAIT_S, SWITCH_WAIT_S)
        time.sleep(0.25)
    return None


def _set_effort(name, level):
    if level not in efforts():
        print(M("tune.bad_effort", effort=level, choices=", ".join(efforts())))
        return 2
    ok, why = prompt_ready(name)
    if not ok and _queue_if_busy(name, why, effort=level):
        print(M("tune.effort_pending", name=name, effort=level))
        return 0
    if not ok:
        print(M(f"tune.not_ready_{why}", name=name))
        return 3
    scr = open_picker(name, "/effort", EFFORT_MARK)
    if not scr:
        cancel(name, EFFORT_MARK)
        print(M("tune.no_picker", name=name, what="/effort"))
        return 4
    # il cursore parte dal livello attuale: prima tutto a sinistra (low), poi avanti fino al livello voluto
    keys(name, *(["Left"] * len(ORDER)), *(["Right"] * ORDER.index(level)))
    pat = r"Set effort level to (\w+) \(this session only\)"
    before = len(re.findall(pat, flat(screen(name))))
    keys(name, effort_session_key(scr), pause=0.3)
    got = wait_effort(name, pat, before)
    if not got:
        what = excerpt(screen(name))   # cosa mostrava la sessione prima di chiudere, come per il modello
        cancel(name, EFFORT_MARK)
        print(M("tune.no_confirm", name=name))
        if what:
            print(M("tune.screen_was", screen=what))
        return 4
    if got.lower() != level:
        print(M("tune.effort_other", name=name, got=got, effort=level))
        return 4
    remember(name, effort=level)
    print(M("tune.effort_set", name=name, effort=level))
    return 0


# 1.69: il piè di pagina di Claude Code 2.1.300 per ogni modalita'; «? for shortcuts» e' il piè delle versioni che per
# default non scrivono niente. L'ordine conta: «manual mode on» e «? for shortcuts» per ultimi.
MODES = ("default", "acceptEdits", "plan", "auto", "bypassPermissions")
FOOTER = ((r"plan mode on", "plan"), (r"accept edits on", "acceptEdits"), (r"bypass permissions on", "bypassPermissions"),
          (r"auto mode on", "auto"), (r"don't ask mode on", "dontAsk"), (r"manual mode on", "default"), (r"\? for shortcuts", "default"))
PERM_WAIT_S = 8.0


def footer_mode(scr):
    """La modalita' dei permessi letta dal piè, sotto l'ultima riga del prompt; None se il piè non ne mostra una."""
    tail = below_prompt(scr)
    return next((mode for pat, mode in FOOTER if re.search(pat, tail)), None)


def _set_permissions(name, wanted):
    if wanted not in MODES:
        print(M("tune.bad_permission", mode=wanted))
        return 2
    scr = screen(name)
    tail = below_prompt(scr)
    if re.search(r"(?i)enter to select|to use this session only|to adjust|enter to confirm|esc to cancel", tail):
        print(M("tune.perm_dialog", name=name))
        return 3
    start = footer_mode(scr)
    if not start:
        print(M("tune.perm_unreadable", name=name))
        return 4
    cur, seen = start, [start]
    while cur != wanted:
        keys(name, "BTab", pause=0)
        end, nxt = time.time() + PERM_WAIT_S, None
        while time.time() < end:
            time.sleep(0.25)
            nxt = footer_mode(screen(name))
            if nxt and nxt != cur:
                break
        if not nxt or nxt == cur:
            print(M("tune.perm_stuck", name=name, mode=cur))
            return 4
        cur = nxt
        if cur == start:
            print(M("tune.perm_not_in_cycle", name=name, mode=wanted, start=start))
            return 4
        if cur in seen[1:] or len(seen) > 8:   # un giro che non torna al punto di partenza: fermarsi comunque
            print(M("tune.perm_stuck", name=name, mode=cur))
            return 4
        seen.append(cur)
    remember(name, permission_mode=wanted)
    print(M("tune.perm_set", name=name, mode=wanted))
    return 0


def set_model(name, wanted):
    with wide(name):
        return _set_model(name, wanted)


def set_effort(name, level):
    with wide(name):
        return _set_effort(name, level)


def bind(name):
    """Una sessione di un altro host: la sua console (adattatore), come per un cambio. False se non si raggiunge."""
    global WAIT_S, GLYPHS
    if tmux("has-session", "-t", f"={name}").returncode == 0:
        return True
    hit = _load("cm-rsession").resolve(name)
    a = _load("cm-hosts").adapter(hit[0]) if hit else None
    if not hasattr(a, "session_console"):
        return False
    REMOTE[name] = (a, hit[1])
    GLYPHS = ("❯", ">")
    WAIT_S *= 3
    return True


def main(argv):
    """22/11/2026 (supervisor-effort-telefono-22-11): un errore della console di un altro host (la sessione su win non
    gira piu', l'host non risponde) usciva come traceback, e il telefono leggeva la sua ultima riga in inglese
    («cm_adapters.HostError: remote: not running»). Ora una riga in italiano e uscita 1."""
    try:
        return _main(argv)
    except Exception as e:   # noqa: BLE001 — solo gli errori di un host (HostError ha `code`); gli altri come prima
        code = getattr(e, "code", None)
        if not isinstance(code, str) or len(argv) < 2:
            raise
        name, detail = argv[1], str(getattr(e, "detail", "") or "")
        if code == "remote" and "not running" in detail:
            print(M("tune.remote_gone", name=name))
        else:
            print(M(f"host.err_{code}", name=name, detail=detail or code))
        return 1


def _main(argv):
    if argv[:1] == ["apply-pending"] and len(argv) == 2:
        if not bind(argv[1]):
            print(M("tune.no_session", name=argv[1]))
            return 1
        return apply_pending(argv[1], PENDING_WAIT_S * (3 if argv[1] in REMOTE else 1))
    if len(argv) < 3 or argv[0] not in ("model", "effort", "permissions"):
        print(M("tune.usage"), file=sys.stderr)
        return 2
    what, name, value = argv[0], argv[1], argv[2]
    if tmux("has-session", "-t", f"={name}").returncode != 0:
        hit = _load("cm-rsession").resolve(name)
        if what == "permissions":
            # 1.69: per ora solo qui; la console di win non ha ancora un nome per Shift+Tab
            print(M("tune.perm_remote" if hit else "tune.no_session", name=name))
            return 5 if hit else 1
        a = _load("cm-hosts").adapter(hit[0]) if hit else None
        if not hasattr(a, "session_console"):
            print(M("tune.no_session", name=name))
            return 1
        global WAIT_S, GLYPHS
        REMOTE[name] = (a, hit[1])
        GLYPHS = ("❯", ">")
        WAIT_S *= 3   # una lettura della console di la' costa qualche secondo
    if what == "permissions":
        return _set_permissions(name, value)
    return set_model(name, value) if what == "model" else set_effort(name, value)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
