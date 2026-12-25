#!/usr/bin/env python3
"""supervisor sessions — quali sessioni Claude girano, di quale account, dove.

Serve perche' due account sono due inquilini separati su claude.ai: l'app mostra
le sessioni di quello con cui sei loggato e le altre spariscono dall'elenco pur
essendo vive sulla macchina. Qui si vedono tutte.

Fonte primaria (dal 09/09/2026, E1/F1): il registro ufficiale
`<config_dir>/sessions/<pid>.json` di OGNI account in configurazione — stato
(`busy`/`idle`/`shell`), riquadro tmux esatto, nome, link Remote Control, socket
dei peer. Due account possono condividere la cartella (symlink): si legge una
volta sola (realpath) e l'account si deduce dall'ambiente del processo (T12).

Riconciliazione con /proc (T11, T62): il registro invecchia — dopo un riavvio
restano i file dei pid morti, e un pid puo' essere riusato — quindi una voce
vale solo se `/proc/<pid>` esiste E `procStart` coincide con il campo 22 di
`/proc/<pid>/stat`. I processi claude NON registrati (versioni vecchie, `-p`
bare, server tmux morto) si aggiungono dalla scansione di /proc come faceva
sessioni.sh, con stato `?`.

VISTA: `aperta`/`STACCATA` da `tmux list-sessions` (T9: display-message risolve
session_attached rispetto al client corrente e da uno script risponde 0).
«aspetta una risposta»: prima il flag scritto dall'hook PermissionRequest
(fase 4, E2), poi la lettura dello schermo con DUE indizi (T13): elenco numerato
E «to select|to navigate|Tab to amend». Nome nudo in capture-pane (T1/T54).

CANALE: `(questa)` se il pid e' un antenato di questo processo; `nativo` se la
voce sta nel registro che il MIO account legge (stessa cartella, anche via
symlink: E1); `talk` altrimenti. E' la regola di precedenza della skill, fatta
dai dati e non a intuito.

VERSIONE (22/09/2026): quella che il processo ESEGUE, dal nome del binario in
`/proc/<pid>/exe` (`~/.local/share/claude/versions/2.1.280`); se non si legge,
quella del registro, scritta all'avvio. Un `*` marca le sessioni piu' vecchie
della versione su disco (dove punta `claude` nel PATH): `claude update` e
`claude --version` guardano il disco, e il 22/09 dicevano 2.1.280 mentre le
quattro sessioni vive giravano sulla 2.1.278.

MODELLO RIPIEGATO (22/09/2026): da Opus 5.5 un messaggio segnalato dalle
salvaguardie (bio, cyber) sposta la sessione su un modello piu' vecchio senza
fermarla. `fallback` = {from, to, category, at} finche' la sessione e' ancora
sul modello di ripiego, letto dalla trascrizione (cm-core.model_fallback, stessa
definizione di fable-director); nella tabella, la nota dice come tornare.

ORFANI (28/10/2026): un claude con un nome che discende dal server tmux ma da nessun suo pannello non e' una
sessione viva: fuori dall'elenco e dal JSON, una nota nella tabella. `--reap-orphans` li chiude (HUP, TERM, KILL):
subito con --now, altrimenti passati sessions.orphan_grace_s dalla prima vista; --name NOME solo quello.

Uso: cm-sessions.py [--json] [--watch [SECONDI]] [--no-screen]
       cm-sessions.py --reap-orphans [--now] [--name NOME]
"""
import glob
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("cm_config", HERE / "cm-config.py")
cm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cm)

CFG = cm.load(warn=False)
TMUX = ["tmux"] + (os.environ.get("CM_TMUX_ARGS", "").split()
                   or (["-L", CFG["tmux"]["socket"]] if CFG["tmux"].get("socket") else []))
CLAUDE_CMD = re.compile(r"(^|/)claude( |$)")
# Claude Code 2.1.295 (08/10/2026): each --bg session's terminal lives in a helper «claude bg-pty-host …», and the
# background manager is «claude daemon …»; neither is a session (the session itself is listed from the registry)
CLAUDE_HELPER = re.compile(r"(^|/)claude (.* )?--bg-pty-host( |$)|(^|/)claude daemon( |$)")
CODEX_CMD = re.compile(r"(^|/)codex( |$)")   # S09: prova, solo con experimental.codex
VERSION = re.compile(r"\d+(?:\.\d+)+")


def tmux(*args):
    try:
        r = subprocess.run(TMUX + list(args), capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


# 11/11 (supervisor-macos-11-11): i processi da cm-proc, con un ramo Linux (/proc) e uno macOS (ps, lsof): su un Mac
# nessuna sessione risultava viva
_pspec = importlib.util.spec_from_file_location("cm_proc", Path(__file__).resolve().parent / "cm-proc.py")
P = importlib.util.module_from_spec(_pspec)
_pspec.loader.exec_module(P)


def proc_start(pid):
    """Un segno dell'avvio del processo (Linux: campo 22 di /proc/<pid>/stat, come procStart). Distingue un pid riusato."""
    return P.start_token(pid)


def proc_environ(pid):
    return P.environ(pid)


def proc_cmdline(pid):
    return P.cmdline(pid)


def is_tmux(pid, cmd):
    """Il server o un client tmux: primo argomento o comm che comincia con «tmux». Il server porta nella sua riga di
    comando quella della prima sessione (`tmux new-session … /claude …`) e CLAUDE_CMD da solo lo prendeva per un
    Claude fuori registro (14/09/2026: «(fuori registro)» col pid del server)."""
    comm = P.comm(pid)
    return os.path.basename(cmd.split(" ", 1)[0]).startswith("tmux") or comm.startswith("tmux")


def codex_state(cwd):
    """S09 (prova): busy/idle di una sessione Codex CLI dal suo rollout (~/.codex/sessions/AAAA/MM/GG/rollout-*.jsonl,
    il primo evento e' session_meta con la cartella): l'ultimo fra task_started e task_complete. Senza rollout (nessun
    prompt ancora) e' idle. Le domande in attesa non stanno nel rollout: «waiting» qui non si sa."""
    root = Path(os.environ.get("CODEX_HOME") or (cm.home() / ".codex")) / "sessions"
    files = sorted(glob.glob(str(root / "*" / "*" / "*" / "rollout-*.jsonl")), key=os.path.getmtime, reverse=True)[:40]
    for f in files:
        try:
            lines = Path(f).read_text(errors="replace").splitlines()
            meta = json.loads(lines[0]).get("payload") or {}
        except (OSError, ValueError, IndexError):
            continue
        if os.path.realpath(meta.get("cwd") or "") != os.path.realpath(cwd or ""):
            continue
        for line in reversed(lines):
            if '"task_complete"' in line:
                return "idle"
            if '"task_started"' in line:
                return "busy"
        return "idle"
    return "idle"


def version_of(path):
    """«2.1.280» se il file (risolti i link) si chiama come una versione, altrimenti ""."""
    name = os.path.basename(os.path.realpath(path).removesuffix(" (deleted)")) if path else ""
    return name if VERSION.fullmatch(name) else ""


def proc_version(pid, registered=""):
    """La versione che il processo esegue (il suo eseguibile); se non si legge, quella del registro."""
    exe = P.exe(pid)
    return version_of(exe) or (registered if isinstance(registered, str) and VERSION.fullmatch(registered) else "")


def disk_version():
    """La versione che una sessione nuova avrebbe: dove punta `claude` nel PATH (CM_CLAUDE_BIN nei test)."""
    return version_of(os.environ.get("CM_CLAUDE_BIN") or shutil.which("claude") or "")


def older(v, than):
    return bool(v and than) and tuple(map(int, v.split("."))) < tuple(map(int, than.split(".")))


def proc_cwd(pid):
    return P.cwd(pid)


def proc_ppid(pid):
    return P.ppid(pid)


def is_ancestor(pid):
    """Il pid e' un antenato di questo processo? (la sessione da cui si guarda)"""
    cur = os.getpid()
    for _ in range(64):
        if cur == pid:
            return True
        cur = proc_ppid(cur)
        if not cur or cur <= 1:
            return False
    return False


def accounts_by_dir():
    return {os.path.realpath(cm.expand(a["config_dir"])): name for name, a in CFG["accounts"].items()}


def my_config_dir():
    return os.path.realpath(os.environ.get("CLAUDE_CONFIG_DIR") or cm.expand("~/.claude"))


def account_of_pid(pid, hint):
    conf = proc_environ(pid).get("CLAUDE_CONFIG_DIR")
    by_dir = accounts_by_dir()
    if conf:
        return by_dir.get(os.path.realpath(conf), os.path.basename(conf))
    return by_dir.get(os.path.realpath(cm.expand("~/.claude")), hint or CFG["default_account"])


def registry_dirs():
    """(realpath della cartella sessions, nome account) per ogni account; condivise una volta sola."""
    seen = {}
    for name, a in CFG["accounts"].items():
        d = os.path.join(cm.expand(a["config_dir"]), "sessions")
        rp = os.path.realpath(d)
        if not os.path.isdir(rp):
            continue
        if rp in seen:
            seen[rp] = None          # condivisa: l'account non si deduce dalla cartella
        else:
            seen[rp] = name
    return seen


def registry_entries():
    out = []
    for rp, hint in registry_dirs().items():
        for f in sorted(glob.glob(os.path.join(rp, "*.json"))):
            try:
                d = json.load(open(f))
            except (OSError, ValueError):
                continue
            pid = d.get("pid")
            if not isinstance(pid, int):
                continue
            # T62: file stantio (pid morto) o pid riusato (procStart diverso)
            ps = proc_start(pid)
            if ps is None or not alive(pid):
                continue
            # il confronto con procStart dove si puo' (same_start). Su macOS, con un segno di un'altra forma, basta che sia
            # vivo (un controllo sul nome «claude» scartava sessioni vere, che possono comparire col nome della versione, es. «2.1.322»)
            if not P.same_start(d.get("procStart"), ps):
                continue
            # 19/11/2026 (prova vera, supervisor-master-prova-vera-19-11): Claude Code 2.1.328 da' un nome da se' alle
            # sessioni senza nome («prova-39», nameSource «derived»). Non e' un nome scelto: valgono il nome tmux e, nella
            # radice, quello della master (tmux new -s lavoro compariva come «prova-39»; la master fuori da tmux non
            # prendeva il nome «master»)
            if d.get("nameSource") == "derived":
                d["name"] = ""
            d["_registry"] = rp
            d["_hint"] = hint
            out.append(d)
    return out


def tmux_panes():
    """{pane_pid: session_name} — per i processi fuori registro e per il ripiego."""
    return tmux_server()[1]


def tmux_server():
    """(pid del server tmux, {pane_pid: session_name}); (None, {}) senza server."""
    server, out = None, {}
    for line in (tmux("list-panes", "-a", "-F", "#{pid} #{session_name} #{pane_pid}") or "").splitlines():
        srv, _, rest = line.partition(" ")
        s, _, p = rest.rpartition(" ")
        if p.strip().isdigit() and srv.isdigit():
            server = int(srv)
            out[int(p)] = s
    return server, out


def ancestors(pid):
    """Il pid e i suoi antenati, fino a init."""
    out = []
    while pid and pid > 1 and len(out) < 64:
        out.append(pid)
        pid = proc_ppid(pid)
    return out


def alive(pid):
    """Vivo = il processo c'e' e non e' uno zombie (stessa regola di `vivo` in cm-restart.sh)."""
    return P.alive(pid)


NAME_ARG = re.compile(r"(?:^| )(?:-n|--name|--remote-control) (\S+)")


def orphans(server=None, panes=None):
    """I claude rimasti senza il loro tmux (28/10/2026, dal vivo): il claude della master partito alle 11:58 (PID 13277,
    `--remote-control master -n master -c`) era ancora figlio del server tmux ma in nessun pannello, dopo che il tmux
    «master» era stato rifatto alle 12:42. Vivo e occupato per 52 minuti, col suo Remote Control «master» ancora
    registrato: l'app mostrava due master, una che non rispondeva; SIGTERM ignorato.
    Orfano = un claude con un nome (registro, -n o --remote-control) che discende dal NOSTRO server tmux senza stare in
    nessuno dei suoi pannelli. Un pannello vivo e' sempre un antenato del suo claude (anche del figlio in cui claude si
    rilancia); un claude fuori da tmux (terminale, --bg) non discende dal server; mai la sessione da cui si guarda.
    [{pid, name, proc_start}]"""
    if server is None:
        server, panes = tmux_server()
    if not server:
        return []
    cands = [(d["pid"], d.get("name") or "") for d in registry_entries()]
    scan = os.environ.get("CM_PROC_SCAN_PIDS")
    cmds = P.cmdlines() if scan is None else {}   # 11/11: in blocco (macOS: un ps solo)
    for pid in ([int(x) for x in scan.split() if x.isdigit()] if scan is not None else list(cmds)):
        cmd = cmds[pid] if pid in cmds else proc_cmdline(pid)
        if CLAUDE_CMD.search(cmd) and not CLAUDE_HELPER.search(cmd) and not is_tmux(pid, cmd):
            cands.append((pid, ""))
    out, seen = [], set()
    for pid, name in cands:
        if pid in seen or not alive(pid) or is_ancestor(pid):
            continue
        seen.add(pid)
        m = NAME_ARG.search(proc_cmdline(pid))
        name = name or (m.group(1) if m else "")
        chain = ancestors(pid)
        # un claude senza nome in un popup o in un run-shell di tmux non e' una sessione: non si tocca
        if not name or server not in chain or any(p in panes for p in chain):
            continue
        out.append({"pid": pid, "name": name, "proc_start": proc_start(pid)})
    return out


def close_orphan(o, wait):
    """HUP, poi TERM, poi KILL, ognuno con la sua attesa; si ferma appena il processo muore. Il pid si ricontrolla con
    procStart prima di ogni segnale (un pid riusato non si tocca). True = chiuso; False anche quando il segno non e' quello
    fin dall'inizio (22/12/2026, issue 9: rispondeva «chiuso» senza aver fatto niente)."""
    import signal
    sent = False
    for sig, w in ((signal.SIGHUP, wait), (signal.SIGTERM, wait), (signal.SIGKILL, max(wait, 5))):
        if not alive(o["pid"]):
            return True
        if proc_start(o["pid"]) != o["proc_start"]:
            return sent or not alive(o["pid"])
        try:
            os.kill(o["pid"], sig)
            sent = True
        except OSError:
            return True
        end = time.time() + w
        while time.time() < end and alive(o["pid"]):
            time.sleep(0.2)
    return not alive(o["pid"])


def reap_orphans(now=False, name=None):
    """Chiude gli orfani. Senza --now si segnano alla prima vista (state_dir/orphans.json) e si chiudono passati
    sessions.orphan_grace_s; --now (l'hook session-closed, launch di un nome) li chiude subito; --name solo quello."""
    sc = CFG.get("sessions") or {}
    grace, wait = sc.get("orphan_grace_s", 120), sc.get("orphan_wait_s", 3)
    sd = Path(cm.expand(CFG.get("state_dir") or "~/.local/state/cc-supervisor"))
    path = sd / "orphans.json"
    try:
        marks = json.loads(path.read_text())
    except (OSError, ValueError):
        marks = {}
    found = orphans()
    t = time.time()
    keep = {}
    for o in found:
        key = f"{o['pid']}:{o['proc_start']}"
        first = marks.get(key, t)
        if name and o["name"] != name:
            keep[key] = first
            continue
        if now or t - first >= grace:
            ok = close_orphan(o, wait)
            msg = cm.msg(CFG, "sessions.orphan_closed" if ok else "sessions.orphan_not_closed", name=o["name"], pid=o["pid"])
            print(msg)
            try:
                sd.mkdir(parents=True, exist_ok=True)
                with open(sd / "orphans.log", "a") as f:
                    f.write(time.strftime("%Y-%m-%dT%H:%M:%S ") + msg + "\n")
            except OSError:
                pass
            if not ok:
                keep[key] = first
        else:
            keep[key] = first
            print(cm.msg(CFG, "sessions.orphan_marked", name=o["name"], pid=o["pid"], s=round(grace - (t - first))))
    try:
        sd.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(keep))
    except OSError:
        pass
    return 0


def tmux_client_activity():
    """1.62 (14/10): {sessione tmux: epoch dell'ultimo tasto premuto in un client attaccato a quella sessione}. La
    sessione attaccata ma lasciata li' non conta: serve un tasto recente (client_activity)."""
    out = {}
    for line in (tmux("list-clients", "-F", "#{client_session} #{client_activity}") or "").splitlines():
        s, _, t = line.rpartition(" ")
        if s and t.strip().isdigit():
            out[s] = max(out.get(s, 0), int(t))
    return out


def tmux_attached():
    out = {}
    for line in (tmux("list-sessions", "-F", "#{session_name} #{session_attached}") or "").splitlines():
        s, _, n = line.rpartition(" ")
        out[s] = n.strip().isdigit() and int(n) > 0
    return out


WAIT_LIST = re.compile(r"^[[:space:]]*[0-9]+\.[[:space:]]".replace("[[:space:]]", r"\s"), re.M)
WAIT_HINT = re.compile(r"(?i)to select|to navigate|tab to amend")


# Modalita' a bassa priorita' (`/low-priority`, Claude Code 2.1.282): stato solo in memoria della sessione, niente
# nel registro peer, nel JSON della statusline o nel transcript. L'unica traccia leggibile da fuori e' lo schermo:
# la riga di stato «Lower priority until …» e il banner «Working at lower priority · waiting for capacity»
# (testi di default del flag tengu_toasty_breeze; «Continuing now at lower priority» e' la conferma del comando).
LOWPRI_RE = re.compile(r"Lower priority until|Working at lower priority|Continuing now at lower priority|Lower-priority mode is (back on|on)")
# l'offerta (contratto 1.16): al muro del limite Claude Code stampa la riga «/low-priority to continue now at lower
# priority · uses your weekly limit» o la voce di menu «Continue now at lower priority» (testi del flag, default)
LOWPRI_OFFER_RE = re.compile(r"/low-priority to continue now at lower priority|Continue now at lower priority")


def screen_of(tmux_name, lines=20):
    """Le ultime `lines` righe SCRITTE del riquadro (le vuote in coda, schermo non pieno, non contano).
    Nome nudo: capture-pane non accetta `=` (T54). Stringa vuota senza riquadro o senza tmux."""
    if not tmux_name:
        return ""
    screen = tmux("capture-pane", "-p", "-t", tmux_name)
    if not screen:
        return ""
    return "\n".join(screen.rstrip("\n").splitlines()[-lines:])


CONFIRM_FOOT = "Enter to confirm"
_CONFIRM_OPT = re.compile(r"^(\s*)(❯|>)?(\s*)(\S.*?)\s*$")


def confirm_dialog(text):
    """09/12/2026 (supervisor-dialogo-conferma-09-12): un dialogo a conferma di Claude Code, con le opzioni senza numero e
    «Enter to confirm» in fondo («Make auto mode your default permission mode?», 2.1.339; «Resume this conversation?»,
    2.1.304). (domanda, [(n, etichetta, corrente)]) con n contato dall'alto come i tasti, o None. Le opzioni sono il blocco di
    righe sopra il pie' di pagina con il cursore «❯» su una di loro, alla stessa colonna dell'etichetta; una riga rientrata di
    piu' e' la spiegazione dell'opzione sopra, non un'opzione. Un dialogo numerato resta di cm-answer (OPTION)."""
    lines = str(text or "").rstrip("\n").splitlines()
    foot = next((i for i in range(len(lines) - 1, -1, -1) if CONFIRM_FOOT.lower() in lines[i].lower()), None)
    if foot is None:
        return None
    j = foot - 1
    while j >= 0 and not lines[j].strip():
        j -= 1
    block = []
    while j >= 0 and lines[j].strip():
        block.insert(0, lines[j])
        j -= 1
    cur = [_CONFIRM_OPT.match(l) for l in block]
    marked = [m for m in cur if m and m.group(2)]
    if len(marked) != 1 or any(m and re.match(r"\d+\.\s", m.group(4)) for m in cur):
        return None
    col = len(marked[0].group(1)) + 1 + len(marked[0].group(3))   # la colonna dell'etichetta
    opts = []
    for m in cur:
        if not m:
            continue
        at = len(m.group(1)) + (1 + len(m.group(3)) if m.group(2) else 0)
        if m.group(2) or at == col:
            opts.append((len(opts) + 1, m.group(4).strip(), bool(m.group(2))))
        elif at < col:
            return None
    if not 2 <= len(opts) <= 9:
        return None
    q = []
    while j >= 0:
        x = lines[j].strip().strip("│").strip()
        if x.startswith(("─", "╌")):
            break
        if x:
            q.insert(0, x)
        j -= 1
    return " ".join(q), opts


def waits_on_screen(tmux_name, screen=None):
    """T13: due indizi insieme."""
    tail = screen_of(tmux_name) if screen is None else screen
    # 21/10/2026 (Claude Code 2.1.304): l'avviso sul costo della ripresa; al ritorno su una sessione ferma le opzioni
    # non hanno numero, e il pie' di pagina («Enter to confirm») non e' quello delle domande
    if tail and "Resume this conversation?" in tail and "5-hour usage" in tail:
        return True
    # 09/12 (supervisor-dialogo-conferma-09-12): il dialogo a conferma, opzioni senza numero
    return bool(tail and ((WAIT_LIST.search(tail) and WAIT_HINT.search(tail)) or confirm_dialog(tail)))


_ESC = re.compile(r"\x1b\[([0-9;:]*)([A-Za-z])")
# 08/10 (dal telefono, Stop → «nothing to stop»): da Claude Code 2.1.294 la riga di stato del turno non dice piu'
# «esc to interrupt» («● Slithering… (1m 9s · ↓ 2.7k tokens)»): conta anche lo spinner, glifo + «…» + «(Ns ·» o «tokens)»
WORKING = re.compile(r"(?im)esc to interrupt|^\s*[^\w\s]\s+\w[^\n]*…\s*\([^)\n]*(?:\b\d+[smh]\b|tokens)")   # turno in corso: nessun suggerimento da offrire
_OPTION_LINE = re.compile(r"^\s*\d+\.\s")
_PLACEHOLDER = re.compile(r'^Try ".*"$')


def _dim_after(params, dim):
    """Lo stato «attenuato» dopo una sequenza SGR: 2 accende, 22 e 0 (o vuota) spengono; i colori 38/48 con i loro
    argomenti (5;n o 2;r;g;b) si saltano, cosi' il 2 di un colore RGB non e' preso per l'attenuato."""
    ps = [p for p in params.replace(":", ";").split(";")]
    i = 0
    while i < len(ps):
        p = ps[i]
        if p in ("38", "48", "58"):
            i += 3 if (i + 1 < len(ps) and ps[i + 1] == "5") else 5 if (i + 1 < len(ps) and ps[i + 1] == "2") else 1
            continue
        if p in ("", "0", "22"):
            dim = False
        elif p == "2":
            dim = True
        i += 1
    return dim


# 08/12/2026 (sup-heads-up-2337-07-12): dalla 2.1.337 la riga e' «  Heads up · …», senza «✦»: il simbolo e' facoltativo e
# puo' essere uno qualsiasi (\W*, come i bordi del riquadro); l'ancora resta la riga dei tasti
HEADS_UP_RE = re.compile(r"^\W*Heads up\s*·\s*(.*)$")
HEADS_UP_KEYS_RE = re.compile(r"^\W*1:\s.*\b0:\s*Dismiss\s*$")
HEADS_UP_TAIL, HEADS_UP_LINES, HEADS_UP_MAX = 25, 10, 300


def heads_up_of(screen):
    """1.99 (heads_up): la nota «✦ Heads up · testo» di Claude Code, anche su piu' righe fino alla riga dei tasti («1: Learn
    more   2: Knew this already   0: Dismiss»), solo in fondo al pannello. Non e' nella trascrizione e non e' documentata: un
    formato diverso da' None, mai un errore. Il testo e' solo un dato: non si esegue, e arriva al modello della sessione
    solo quando la persona preme Accetta o Parliamone sulla sua voce heads_up (1.172), fra virgolette come dato."""
    lines = str(screen or "").rstrip("\n").splitlines()[-HEADS_UP_TAIL:]
    for i in range(len(lines) - 1, -1, -1):
        m = HEADS_UP_RE.match(lines[i])
        if not m:
            continue
        parts = [m.group(1)]
        for ln in lines[i + 1:i + 1 + HEADS_UP_LINES]:
            if HEADS_UP_KEYS_RE.match(ln):
                text = " ".join(" ".join(parts).split())
                return text[:HEADS_UP_MAX] or None
            parts.append(ln.strip(" │|"))
        return None
    return None


def heads_up_on_screen(tmux_name, screen):
    """Il pannello si rilegge con -J (righe a capo unite) solo se la nota c'e': un'altra cattura a ogni giro costerebbe. Nessun tasto."""
    if "Heads up" not in str(screen or ""):
        return None
    return heads_up_of(tmux("capture-pane", "-p", "-J", "-t", tmux_name))


def suggestion_on_screen(tmux_name, colored=None):
    """1.23 (30/09): il prompt suggerito che Claude Code scrive in grigio (SGR 2) dopo «❯» a casella vuota, o None.
    Mai il testo digitato: basta un carattere non attenuato dopo «❯» e non c'e' suggerimento. None anche a turno in
    corso, su un dialogo (le righe «❯ 1. …» sono opzioni) e per il segnaposto «Try "…"» delle sessioni nuove."""
    if colored is None:
        colored = tmux("capture-pane", "-p", "-e", "-t", tmux_name) if tmux_name else ""
    lines = (colored or "").rstrip("\n").splitlines()[-15:]
    plain = [_ESC.sub("", l) for l in lines]
    if any(WORKING.search(l) for l in plain):
        return None
    idx = next((i for i in range(len(plain) - 1, -1, -1) if plain[i].lstrip().startswith("❯")), None)
    if idx is None or _OPTION_LINE.match(plain[idx].lstrip()[1:]):
        return None
    line = lines[idx]
    pos, dim, seen, out = line.index("❯") + 1, False, False, []
    # lo stato SGR prima di «❯» vale anche dopo: si ricostruisce dall'inizio della riga
    for m in _ESC.finditer(line[:pos]):
        if m.group(2) == "m":
            dim = _dim_after(m.group(1), dim)
    i = pos
    while i < len(line):
        m = _ESC.match(line, i)
        if m:
            if m.group(2) == "m":
                dim = _dim_after(m.group(1), dim)
            i = m.end()
            continue
        ch = line[i]
        if dim:
            out.append(ch)
        elif not ch.isspace():
            return None   # testo digitato dall'utente
        elif out:
            out.append(" ")
        i += 1
    text = " ".join("".join(out).replace("\u00a0", " ").split())
    return text if text and not _PLACEHOLDER.match(text) else None


def low_priority_on_screen(tmux_name, screen=None):
    """Contratto 1.16: «active» se lo schermo mostra la modalita' a bassa priorita' in corso, «offered» se mostra
    l'offerta al muro del limite, «off» altrimenti; None senza schermo da leggere (non si sa)."""
    tail = screen_of(tmux_name) if screen is None else screen
    if not tail:
        return None
    if LOWPRI_RE.search(tail):
        return "active"
    if LOWPRI_OFFER_RE.search(tail):
        return "offered"
    return "off"


def transcript_of(row):
    """<config_dir>/projects/<slug>/<sessionId>.jsonl — slug: ogni non alfanumerico → '-' (come cm-talk)."""
    acc = CFG["accounts"].get(row.get("account") or "") or {}
    if not row.get("session_id") or not row.get("cwd"):
        return None
    slug = re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(row["cwd"]))
    return Path(cm.expand(acc.get("config_dir", "~/.claude"))) / "projects" / slug / f"{row['session_id']}.jsonl"


def goal_of(row, tail_bytes=512 * 1024):
    """Il goal nativo (`/goal`) della sessione, letto dal transcript: Claude Code lo persiste come attachment
    {"type": "goal_status", "condition", "met", "failed", "sentinel", "iterations"} e alla ripresa lo ricostruisce
    dall'ULTIMO di questi (2.1.282). Torna {"condition", "iterations"} se l'ultimo non e' met ne' failed, altrimenti
    None. Si legge solo la coda del file: il goal e' quasi sempre recente, e i transcript pesano decine di MB."""
    path = transcript_of(row)
    if not path:
        return None
    try:
        with open(path, "rb") as f:
            f.seek(max(0, path.stat().st_size - tail_bytes))
            data = f.read()
    except OSError:
        return None
    last, since = None, None
    for line in data.split(b"\n"):
        if b'"goal_status"' not in line:
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        att = d.get("attachment") if d.get("type") == "attachment" else None
        if isinstance(att, dict) and att.get("type") == "goal_status":
            if att.get("sentinel") and not att.get("met"):
                # la sentinella «goal impostato»: la sua data e' il since del contratto 1.16
                since = _epoch_of(d.get("timestamp")) or since
            last = att
    if not last or last.get("failed"):
        return None
    cond = last.get("condition")
    if not isinstance(cond, str) or not cond.strip():
        return None
    if last.get("met") and last.get("sentinel"):
        return None   # la sentinella «goal tolto» (/goal clear): nessun goal
    return {"condition": cond.strip(), "iterations": int(last.get("iterations") or 0), "since": since, "met": bool(last.get("met"))}


def _epoch_of(ts):
    """ISO 8601 del transcript («2026-09-25T14:03:11.123Z») → epoch in secondi; None se non si legge."""
    if not isinstance(ts, str) or not ts:
        return None
    try:
        from datetime import datetime, timezone
        t = ts.replace("Z", "+00:00")
        return int(datetime.fromisoformat(t).astimezone(timezone.utc).timestamp())
    except ValueError:
        return None


def waiting_flag(session_id):
    """Flag scritto dall'hook PermissionRequest (fase 4). Assente = non si sa."""
    if not session_id:
        return None
    f = Path(cm.expand(CFG["state_dir"])) / "waiting" / session_id
    return f.is_file() or None


def etime(started_ms):
    if not started_ms:
        return "-"
    s = max(0, int(time.time() - started_ms / 1000))
    d, s = divmod(s, 86400)
    h, s = divmod(s, 3600)
    m, _ = divmod(s, 60)
    if d:
        return f"{d}d{h:02d}h"
    if h:
        return f"{h}h{m:02d}m"
    return f"{m}m"


def short_cwd(cwd):
    root = cm.expand(CFG["workspace"]["root"])
    home = str(cm.home())
    if cwd == root:
        return "ws:."
    if cwd.startswith(root + "/"):
        return "ws:" + cwd[len(root) + 1:]
    if cwd.startswith(home + "/"):
        return "~/" + cwd[len(home) + 1:]
    return cwd


ORPHANS = []   # gli orfani visti dall'ultimo collect(): fuori dall'elenco, una nota nella tabella


def collect(read_screen=True):
    global ORPHANS
    server, panes = tmux_server()
    # 28/10/2026: un claude senza il suo tmux non e' una sessione viva (l'app mostrava due master): non entra nell'elenco
    ORPHANS = orphans(server, panes)
    skip = {o["pid"] for o in ORPHANS}
    attached = tmux_attached()
    mine = my_config_dir()
    my_registry = os.path.realpath(os.path.join(mine, "sessions"))
    rows = []
    seen_pids = set()
    disk = disk_version()
    seen_pids.update(skip)
    for d in registry_entries():
        pid = d["pid"]
        if pid in skip:
            continue
        seen_pids.add(pid)
        tm = (d.get("tmux") or "").split(":", 1)[0] or panes.get(pid) or panes.get(proc_ppid(pid) or -1) or ""
        row = {
            "pid": pid,
            "name": d.get("name") or "",
            "account": account_of_pid(pid, d.get("_hint")),
            "cwd": d.get("cwd") or proc_cwd(pid),
            "tmux": tm,
            "status": d.get("status") or "?",
            "session_id": d.get("sessionId") or "",
            # bridgeSessionId porta gia' il prefisso "session_" (dal vivo, 09/09/2026)
            "link": ("https://claude.ai/code/session_" + str(d["bridgeSessionId"]).removeprefix("session_")) if d.get("bridgeSessionId") else "",
            "started_at": d.get("startedAt"),
            "socket": d.get("messagingSocketPath") or "",
            "registry": d["_registry"],
            "version": proc_version(pid, d.get("version")),
            # 13/11/2026 (supervisor-logout-bg-13-11): una sessione di `claude --bg` ha "kind": "bg" nel registro (dal vivo,
            # 2.1.325). Li' /logout scollega tutte le sessioni del PC, e nessun hook lo vede: lo si dice nella scheda
            "bg": d.get("kind") == "bg",
        }
        row["attached"] = attached.get(tm) if tm else None
        # «aspetta una risposta»: prima il registro (status `waiting`, visto dal vivo il 09/09/2026
        # con un dialogo aperto), poi il flag dell'hook, infine lo schermo (T13)
        flag = waiting_flag(row["session_id"])
        screen = screen_of(tm) if read_screen else ""
        row["waiting"] = (row["status"] == "waiting") or (bool(flag) if flag is not None else (waits_on_screen(tm, screen) if read_screen else False))
        # bassa priorita' (lenta ma viva) e goal nativo: informazione, mai azione
        row["low_priority"] = low_priority_on_screen(tm, screen) if read_screen else None
        row["suggestion"] = suggestion_on_screen(tm) if read_screen and tm else None
        row["heads_up"] = heads_up_on_screen(tm, screen) if read_screen and tm else None
        a = status_age_min(row)
        row["status_age_min"] = round(a) if a is not None else None
        g = goal_of(row)
        # `goal`: il testo del goal ANCORA APERTO (per la tabella e per wait); `goal_status`: la forma del contratto
        # 1.16 per il polso, anche quando e' raggiunto ({text, since, met})
        row["goal"] = g["condition"] if g and not g["met"] else ""
        row["goal_iterations"] = g["iterations"] if g and not g["met"] else 0
        row["goal_status"] = {"text": g["condition"], "since": g["since"], "met": g["met"]} if g else None
        row["channel"] = ("(questa)" if is_ancestor(pid)
                          else "nativo" if row["registry"] == my_registry else "talk")
        rows.append(row)

    # ripiego /proc (T11): processi claude che il registro non conosce.
    # CM_PROC_SCAN_PIDS (test) limita la scansione a pid noti: i test non devono
    # vedere le sessioni vere della macchina.
    scan = os.environ.get("CM_PROC_SCAN_PIDS")
    cmds = P.cmdlines() if scan is None else {}   # 11/11: in blocco (macOS: un ps solo)
    candidates = [int(x) for x in scan.split() if x.isdigit()] if scan is not None else list(cmds)
    for pid in candidates:
        if pid in seen_pids:
            continue
        cmd = cmds[pid] if pid in cmds else proc_cmdline(pid)
        if (CFG.get("experimental") or {}).get("codex") and pid in panes and CODEX_CMD.search(cmd) and not is_tmux(pid, cmd):
            # S09 (prova): il processo del riquadro tmux e' Codex CLI (il binario vero e' un suo figlio: non si conta due
            # volte); niente registro peer, lo stato viene dal rollout
            tm, cwd = panes[pid], proc_cwd(pid)
            seen_pids.add(pid)
            rows.append({"pid": pid, "name": tm, "account": "codex", "cwd": cwd, "tmux": tm, "status": codex_state(cwd),
                         "session_id": "", "link": "", "started_at": None, "socket": "", "registry": "", "agent": "codex",
                         "attached": attached.get(tm), "waiting": False, "channel": "tmux"})
            continue
        if not CLAUDE_CMD.search(cmd) or CLAUDE_HELPER.search(cmd) or is_tmux(pid, cmd) or "shell-snapshots" in cmd or (" -c " in cmd and "pwd -P" in cmd):
            continue
        tm = panes.get(pid) or panes.get(proc_ppid(pid) or -1) or ""
        seen_pids.add(pid)
        rows.append({
            "pid": pid, "name": "", "account": account_of_pid(pid, None), "cwd": proc_cwd(pid),
            "tmux": tm, "status": "?", "session_id": "", "link": "", "started_at": None, "socket": "",
            "registry": "", "attached": attached.get(tm) if tm else None,
            "waiting": waits_on_screen(tm) if read_screen else False,
            "channel": "(questa)" if is_ancestor(pid) else "talk",
            "version": proc_version(pid),
        })
    activity = tmux_client_activity()
    for r in rows:
        r["outdated"] = older(r.get("version", ""), disk)
        r["pc_activity"] = activity.get(r.get("tmux") or "") or None   # 1.62
    core = None
    for r in rows:
        r["fallback"] = None
        if not r.get("session_id"):
            continue
        try:
            if core is None:
                spec = importlib.util.spec_from_file_location("cm_core", HERE / "cm-core.py")
                core = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(core)
            r["fallback"] = core.model_fallback(r)
        except Exception:   # noqa: BLE001 — un'informazione in piu': mai far cadere l'elenco
            pass
    # chi aspetta senza nessuno davanti va per primo: e' lavoro fermo, non in corso
    rows.sort(key=lambda r: (not (r["waiting"] and not r["attached"]), r["account"], r["tmux"] or r["name"]))
    return rows


def _key(r):
    return r.get("tmux") or r.get("name") or ""


def _real(path):
    return os.path.realpath(path) if path and not re.match(r"^[A-Za-z]:[\\/]", path) else (path or "")


def expected_name(row):
    """Il nome che launch e il wrapper della shell danno a una sessione nella sua cartella: la master nella radice, altrimenti
    il prefisso dell'account e il nome della cartella. "" per una sessione di un altro host o senza cartella."""
    cwd = row.get("cwd") or ""
    if not cwd or (row.get("host") and row.get("host") != "local"):
        return ""
    root = cm.expand(CFG["workspace"]["root"])
    if _real(cwd) == _real(root):
        return CFG["workspace"].get("root_session_name") or "master"
    chars = CFG["session"].get("name_sanitize_chars") or ""
    base = os.path.basename(_real(cwd).rstrip("/"))
    base = "".join("-" if c in chars else c for c in base)
    return ((CFG["accounts"].get(row.get("account") or "") or {}).get("tmux_prefix") or "") + base


def duplicates(rows):
    """08/12/2026 (supervisor-doppioni-08-12): {nome: nome dell'originale} delle sessioni vive che sono un doppione.
    Stessa conversazione (stesso host, stesso session_id): resta quella col nome giusto per la sua cartella, poi quella
    attaccata, poi la prima aperta; le altre sono doppioni. «X-N» nella stessa cartella di una «X» viva (stesso host) e'
    un doppione di X. Mai fra host diversi, mai con una riga morta."""
    live = [r for r in rows if r.get("status") != "dead" and _key(r)]
    out, groups = {}, {}
    for r in live:
        if r.get("session_id"):
            groups.setdefault((r.get("host") or "", r["session_id"]), []).append(r)
    for g in groups.values():
        if len(g) < 2:
            continue
        keep = min(g, key=lambda r: (_key(r) != expected_name(r), not r.get("attached"), r.get("started_at") or 0, _key(r)))
        for r in g:
            if r is not keep:
                out[_key(r)] = _key(keep)
    by_key = {_key(r): r for r in live}
    for r in live:
        m = re.fullmatch(r"(.+)-(\d+)", _key(r))
        if not m or _key(r) in out:
            continue
        b = by_key.get(m.group(1))
        if b is not None and (b.get("host") or "") == (r.get("host") or "") and _real(b.get("cwd") or "") == _real(r.get("cwd") or "") and r.get("cwd"):
            out[_key(r)] = m.group(1)
    return out


def mark_duplicates(rows):
    d = duplicates(rows)
    for r in rows:
        r["duplicate_of"] = d.get(_key(r))
    return rows


def has_reply(f):
    """True se la conversazione ha almeno una risposta di Claude: quella che /clear apre alla chiusura non ne ha."""
    try:
        with open(f, "rb") as h:
            return any(b'"type":"assistant"' in ln for ln in h)
    except OSError:
        return False


def latest_conversation(cwd, account=None, replied=False):
    """Il session_id dell'ultima conversazione della cartella (quella che `claude --continue` riprende), o "". replied
    (25/12): l'ultima con almeno una risposta."""
    acc = account or cm.account_for(CFG, cwd)[0]
    conf = (CFG["accounts"].get(acc) or {}).get("config_dir") or "~/.claude"
    d = Path(cm.expand(conf)) / "projects" / re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(cwd))
    try:
        found = sorted(d.glob("*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)
    except OSError:
        found = []
    return next((f.stem for f in found if not replied or has_reply(f)), "")


def holder(cwd, resume="", cont=False, account=None):
    """08/12/2026 (supervisor-doppioni-08-12): la sessione tmux viva che tiene gia' la conversazione che un avvio aprirebbe,
    o "". --resume ID → quella con l'id; --continue → quella con l'ultima conversazione della cartella; nella radice la
    master viva, comunque: launch, restore e il wrapper della shell ci si attaccano invece di aprire «X-2»."""
    # solo una sessione tmux che c'e' davvero (attached non None): ci si attacca a lei. Una voce del registro col nome di
    # una sessione tmux chiusa (parcheggiata, il processo ancora vivo) non tiene niente
    live = [r for r in collect(read_screen=False) if r.get("tmux") and r.get("attached") is not None and r.get("status") != "dead" and not r.get("host")]
    sid = resume or (latest_conversation(cwd, account) if cont else "")
    if sid:
        hit = sorted((r for r in live if r.get("session_id") == sid), key=lambda r: (_key(r) != expected_name(r), not r.get("attached"), _key(r)))
        if hit:
            return _key(hit[0])
    if _real(cwd) == _real(cm.expand(CFG["workspace"]["root"])):
        root = CFG["workspace"].get("root_session_name") or "master"
        if any(_key(r) == root for r in live):
            return root
    return ""


_HOSTS = None


_SUB = None


def subagent_counts(row):
    """23/11/2026 (supervisor-sottoagenti-23-11): (lanciati, in corso) dei sottoagenti della sessione, o None se non ne
    ha. Locale: la cartella accanto alla trascrizione (cm-subagents.counts); su un altro host: il campo `subagents` della
    riga, dallo stato dell'host."""
    global _SUB
    try:
        if row.get("host"):
            sa = row.get("subagents")
            return (int(sa.get("n") or 0), int(sa.get("running") or 0)) if isinstance(sa, dict) and sa.get("n") else None
        t = transcript_of(row)
        if not t:
            return None
        if _SUB is None:
            spec = importlib.util.spec_from_file_location("cm_subagents", HERE / "cm-subagents.py")
            _SUB = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(_SUB)
        n, running = _SUB.counts(str(t)[:-len(".jsonl")], alive=row.get("status") != "dead")
        return (n, running) if n else None
    except (OSError, ValueError, AttributeError):
        return None


def hosts_mod():
    global _HOSTS
    if _HOSTS is None:
        spec = importlib.util.spec_from_file_location("cm_hosts", HERE / "cm-hosts.py")
        _HOSTS = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_HOSTS)
    return _HOSTS


def remote_rows():
    """Le sessioni degli altri host (piano multi-PC 4.3), lette dagli snapshot del sondatore: mai dal trasporto, cosi'
    `sessions` resta veloce anche con un host spento. Solo per la tabella e --json: talk, next e park restano locali."""
    if not CFG.get("hosts"):
        return []
    try:
        return hosts_mod().remote_session_rows()
    except Exception:   # noqa: BLE001 — le righe remote sono in piu': mai far cadere l'elenco locale
        return []


def status_age_min(row):
    try:
        d = json.load(open(Path(row["registry"]) / f"{row['pid']}.json"))
        t = d.get("statusUpdatedAt") or d.get("updatedAt")
        return (time.time() - t / 1000) / 60 if t else None
    except (OSError, ValueError, TypeError):
        return None


def quota_warnings():
    """Account con la settimana oltre quota.warn_pct, come `quota`: dal server se quota.server e' acceso e la lettura
    nella cache e' fresca (28/11, supervisor-quota-dal-server-28-11; qui nessuna chiamata), altrimenti dai file della
    statusline."""
    import hashlib
    out = []
    src = Path(cm.expand(CFG["quota"]["source"]))
    uspec = importlib.util.spec_from_file_location("cm_usage", HERE / "cm-usage.py")
    us = importlib.util.module_from_spec(uspec)
    uspec.loader.exec_module(us)
    on, sd = bool((CFG.get("quota") or {}).get("server")), cm.expand(CFG.get("state_dir") or "~/.local/state/cc-supervisor")
    for name, a in CFG["accounts"].items():
        conf = cm.expand(a["config_dir"])
        d = us.data_for(conf, src / f"quota-{hashlib.sha256(str(conf).encode()).hexdigest()[:8]}.json", sd, on)
        if not d:
            continue
        pct = d.get("weekly_used_pct")
        if pct is not None and pct >= CFG["quota"]["warn_pct"] and (d.get("weekly_resets_at") or 0) > time.time():
            out.append((name, round(pct)))
    return out


def render(rows):
    m = lambda k, **kw: cm.msg(CFG, k, **kw)  # noqa: E731
    lines = []
    # S03 (14/09/2026): intestazione, canali e stato nella lingua della config (prima fissi in italiano). Nel JSON
    # `channel` resta «(questa)»/«nativo»/«talk»: talk, next e park lo confrontano.
    hdr = " ".join(f"{c:<{w}}" for c, w in zip(m("sessions.columns").split(), (8, 13, 22, 6, 24, 9, 9, 9, 9)))
    channel = {"(questa)": m("sessions.channel_self"), "nativo": m("sessions.channel_native"), "remoto": m("sessions.channel_remote")}
    lines.append(hdr)
    lines.append("-" * len(hdr))
    abandoned = 0
    for r in rows:
        vista = "-" if r["attached"] is None else (m("sessions.open") if r["attached"] else m("sessions.detached"))
        note = ""
        # 2.4 stallo: busy da piu' di sessions.stall_min senza cambi di stato — informazione, mai azione
        age = status_age_min(r)
        if r["status"] == "busy" and age is not None and age >= CFG["sessions"]["stall_min"]:
            note = "  <- " + m("sessions.stalled", min=round(age))
        # tetto (25/09/2026): idle da piu' di sessions.idle_hours → suggerimento di chiusura, mai chiusa da sola
        if r["status"] == "idle" and not r["waiting"] and age is not None and age >= CFG["sessions"]["idle_hours"] * 60:
            note = "  <- " + m("sessions.idle_long", hours=round(age / 60), name=r["tmux"] or r["name"])
        if r["waiting"]:
            if r["attached"]:
                note = "  <- " + m("sessions.waiting")
            else:
                note = "  <- " + m("sessions.abandoned")
                abandoned += 1
        fb = r.get("fallback")
        if fb:
            back = next((mm["id"] for mm in CFG["tune"]["models"] if mm["id"].split("[")[0] == str(fb.get("from") or "").split("[")[0]), "")
            note += "  <- " + m("sessions.fallback", to=fb["to"], was=fb.get("from") or "?",
                                why=f" {fb['category']}" if fb.get("category") else "",
                                back=f"/model · supervisor model {r['tmux'] or r['name']} {back}" if back and (r["tmux"] or r["name"]) else "/model")
        # NOME = il nome tmux, quello che answer/talk/close accettano; /rename nell'app cambia solo
        # `name` nel registro peer (provato l'11/09/2026): lo si mostra accanto, mai al posto
        shown = r["tmux"] or r["name"]
        if r["tmux"] and r["name"] and r["name"] != r["tmux"]:
            shown = f"{r['tmux']} ({r['name']})"
        # S03: uno stato solo (prima «busy» e «<- aspetta una risposta» insieme); il processo fuori registro (T11)
        # ha un'etichetta invece del nome vuoto e del «?»
        state = r["status"]
        if r.get("host"):
            if r.get("unreachable"):
                note += "  <- " + m("sessions.remote_unreachable", age=round(r["read_age_s"] / 60))
            elif r.get("read_age_s", 0) > 180:
                note += "  <- " + m("sessions.remote_age", age=round(r["read_age_s"] / 60))
        elif not r["registry"] and r.get("agent") != "codex":
            shown, state = shown or m("sessions.unregistered"), "-"
        if r["waiting"]:
            state = m("sessions.state_waiting")
        if r.get("low_priority") == "active":
            note += "  <- " + m("sessions.low_priority")
        elif r.get("low_priority") == "offered":
            note += "  <- " + m("sessions.low_priority_offered")
        if r.get("bg"):
            note += "  <- " + m("sessions.bg")
        sub = subagent_counts(r)
        if sub:
            note += "  <- " + (m("sessions.subagents_running", n=sub[0], running=sub[1]) if sub[1] else m("sessions.subagents", n=sub[0]))
        if r.get("duplicate_of"):   # 08/12 (supervisor-doppioni-08-12)
            note += "  <- " + m("sessions.duplicate", of=r["duplicate_of"], name=r["tmux"] or r["name"])
        if r.get("goal"):
            note += "  <- " + m("sessions.goal", goal=r["goal"][:60] + ("…" if len(r["goal"]) > 60 else ""), n=r.get("goal_iterations") or 0)
        lines.append(f"{r['pid']:<8} {r['account'][:13]:<13} {shown[:22]:<22} {state[:6]:<6} "
                     f"{short_cwd(r['cwd'])[:24]:<24} {vista:<9} {channel.get(r['channel'], r['channel']):<9} {etime(r['started_at']):<9} "
                     f"{(r.get('version') or '-') + ('*' if r.get('outdated') else ''):<9}{note}")
    if not rows:
        lines.append("  " + m("sessions.none"))
    if CFG.get("hosts"):
        try:
            hl = hosts_mod().host_summary_lines()
        except Exception:   # noqa: BLE001
            hl = []
        if hl:
            lines += [""] + ["  " + x for x in hl]
    if abandoned:
        lines += ["", "  " + m("sessions.abandoned_hint", n=abandoned)]
    for o in ORPHANS:
        lines += ["", "  " + m("sessions.orphan_note", name=o["name"], pid=o["pid"],
                               min=max(1, round((CFG.get("sessions") or {}).get("orphan_grace_s", 120) / 60)))]
    if any(r.get("outdated") for r in rows):
        lines += ["", "  " + m("sessions.outdated", version=disk_version())]
    if any(r.get("bg") for r in rows):
        lines += ["", "  " + m("sessions.bg_logout")]
    if tmux("list-sessions") is None:
        # 11/11 (supervisor-macos-11-11): al primo uso tmux non e' ancora partito, non e' un guasto
        lines += ["", "  " + m("sessions.tmux_dead" if any(r.get("tmux") for r in rows) else "sessions.tmux_not_started")]
    # 2.3 quota a soglia: consiglio, mai automatismo
    for acc, q in quota_warnings():
        lines += ["", "  " + m("sessions.quota_warn", account=acc, pct=q, threshold=CFG["quota"]["warn_pct"])]
    lines += ["", "  " + m("sessions.footer_native"), "  " + m("sessions.footer_talk"),
              "  " + m("sessions.footer_launch"), "  " + m("sessions.footer_attach")]
    return "\n".join(lines) + "\n"


def active_count(rows):
    """Le sessioni «al lavoro» per il tetto di launch: busy o idle (non «?» ne' gone), esclusa la master
    (workspace.root_session_name) e i processi fuori registro; Codex non conta (e' un'altra memoria)."""
    root = CFG["workspace"].get("root_session_name") or "master"
    return sum(1 for r in rows if r.get("registry") and not r.get("host") and r.get("agent") != "codex" and r["status"] in ("busy", "idle", "waiting")
               and (r["tmux"] or r["name"]) != root)


def main(argv):
    if "--count-active" in argv:   # usato da launch (tetto sessions.max_sessions): solo il numero
        print(active_count(collect(read_screen=False)))
        return 0
    if "--reap-orphans" in argv:   # relay ensure (ogni minuto), launch di un nome, l'hook session-closed di tmux
        name = argv[argv.index("--name") + 1] if "--name" in argv and argv.index("--name") + 1 < len(argv) else None
        return reap_orphans(now="--now" in argv, name=name)
    if "--quota-warn" in argv:   # usato da launch: stampa l'avviso per UN account, se serve
        acc = argv[argv.index("--quota-warn") + 1]
        for a, q in quota_warnings():
            if a == acc:
                print(cm.msg(CFG, "sessions.quota_warn", account=a, pct=q, threshold=CFG["quota"]["warn_pct"]))
        return 0
    if "--holder" in argv:   # launch e il wrapper della shell, prima di aprire (08/12, supervisor-doppioni-08-12)
        def opt(flag):
            return argv[argv.index(flag) + 1] if flag in argv and argv.index(flag) + 1 < len(argv) else ""
        name = holder(opt("--holder"), resume=opt("--resume"), cont="--continue" in argv, account=opt("--account") or None)
        if name:
            print(name)
        return 0
    read_screen = "--no-screen" not in argv
    if "--json" in argv:
        print(json.dumps(mark_duplicates(collect(read_screen) + remote_rows()), ensure_ascii=False, indent=1))
        return 0
    if "--watch" in argv:
        i = argv.index("--watch")
        every = int(argv[i + 1]) if len(argv) > i + 1 and argv[i + 1].isdigit() else 5
        try:
            while True:
                out = render(mark_duplicates(collect(read_screen) + remote_rows()))
                sys.stdout.write("\033[H\033[2J" + time.strftime("%H:%M:%S") + "\n" + out)
                sys.stdout.flush()
                time.sleep(every)
        except KeyboardInterrupt:
            return 0
    sys.stdout.write(render(mark_duplicates(collect(read_screen) + remote_rows())))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
