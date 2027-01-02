#!/usr/bin/env python3
"""supervisor relay — il PC sul bus dell'app Wear OS (fase 1 del design docs/plans/2026-09-12-app-polso-design.md).

  supervisor relay push [--dry-run|--async]   costruisce /state dalle sorgenti esistenti (sessioni, ledger, domande,
                                                  quota, recap, notte, inventario), lo cifra e lo scrive su Firebase RTDB;
                                                  scrive /events (dal diff con la push precedente) e sveglia l'orologio
                                                  con FCM; --dry-run stampa il JSON in chiaro e non tocca la rete;
                                                  --async torna subito e pusha entro relay.debounce_s (piu' richieste
                                                  ravvicinate = una push)
  supervisor relay pair [--timeout S] [--text] QR per il telefono (1.15) e codice a 6 cifre per l'orologio, X25519 su
                                                  /pair/<id> e /pair/<code>, chiave in <relay.dir>/key, uid accettati in
                                                  /allowed e devices.json; --text stampa il JSON del QR invece di disegnarlo
  supervisor relay serve                       il daemon: stream SSE su /cmd, esegue (allow-list), /result, ripubblica
  supervisor relay ensure|status|install|uninstall|off
  supervisor relay setup [--project ID] [--dry-run] [--yes]   il progetto Firebase, guidato e idempotente (cm-relay-setup)
  supervisor relay stats [--since T] [--until T]   p50/p95/max delle misure del log: durata, CPU e lock delle push,
                                                  eta' dello stato, fila ed esito dei comandi (T = HH:MM di oggi o ISO)

Ogni documento sul bus e' {"v":1,"enc":…} (cm-relay-crypto); la forma di /state e' il contratto v1 dell'app
(tests/fixtures/relay/state-*.json, costruito da cm-relay-state). Niente SDK Firebase: REST + SSE con urllib, token
OAuth2 dal service account (<relay.dir>/service-account.json, 0600, mai nel repo).

Prove: CM_RELAY_CM (dispatcher da usare per sessions/registry/quota/answer/talk/launch/screen), relay.firebase_url,
relay.token_url e relay.fcm_url sul Firebase finto (tests/lib/cm_test.fake_rtdb).
Prove isolate (1.15): con CC_SUPERVISOR_CONFIG che punta a una configurazione di prova (relay.dir, service_account e
firebase_url suoi) pair, push e serve lavorano solo li' — chiave, devices.json, /allowed e crontab della configurazione
principale non si toccano (test R5c); cosi' le prove dell'app non scollegano l'orologio vero.
"""
import base64
import binascii
import fcntl
import glob
import copy
import datetime as dt
import hashlib
import http.client
import importlib.util
import io
import json
import mimetypes
import os
import re
import resource
import shlex
import shutil
import socket
import ssl
import subprocess
import sys
import signal
import threading
import time
import unicodedata
import uuid
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


def _cm_proc():
    """cm-proc: processi e misure per Linux e macOS (11/11, supervisor-macos-11-11)."""
    import importlib.util as _u
    spec = _u.spec_from_file_location("cm_proc", Path(__file__).resolve().parent / "cm-proc.py")
    mod = _u.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

HERE = Path(__file__).resolve().parent


def _load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cm = _load("cm-config")
S = _load("cm-relay-state")
short_title = _load("cm-core").short_title   # 1.79: the short title of a task or an agenda row
C = _load("cm-relay-crypto")
DF = _load("cm-diff")   # 1.72: il diff dal telefono (voci, op diff e changes, pillola)
core = _load("cm-core")   # il cuore condiviso (16/09): ledger, transcript, icona, reopen — niente Telegram
CFG = cm.load(warn=False)
M = lambda k, **kw: cm.msg(CFG, k, **kw)  # noqa: E731
R = CFG["relay"]
CM_BIN = os.environ.get("CM_RELAY_CM") or str(HERE / "supervisor")
BACKOFF = [1, 2, 5, 15, 30]
STREAM_SILENCE_S = 45   # keep-alive di Firebase ogni 30 s, piu' 15 di margine
OPS = ("answer", "prompt", "launch", "follow", "unfollow", "resume", "reopen", "screen", "allow_all", "last", "model", "effort", "night_add", "night_remove", "report", "interrupt", "transcript", "file", "slash", "projects", "search", "timeline", "pair_add", "approve", "approval_close", "approval_redo", "attese", "attesa", "monitors", "monitor_refresh", "thumb", "favicon", "attention_done", "decision", "unpair", "night", "agenda", "agenda_set", "quota_route", "project_new", "permission_mode", "changes", "diff", "studio", "nights", "done", "elicit", "suggestion", "close_preview", "close", "sys_kill", "sys_unit_stop", "plugins", "plugin_check", "plugin_update", "plugin_update_all", "kpi", "home_order", "prove", "prova", "decisioni", "decisione", "prima_raccolta", "prima_raccolta_azione", "seguiti", "seguiti_azione", "conti", "conti_azione", "feedback_consent", "feedback_send", "feedback_text", "feedback_app", "results", "result_seen", "result_note", "max_sessions_set", "subagents", "silence", "standby")
# 07/12/2026 (1.173): le op di `supervisor root`, fuori da OPS: accettate sempre, offerte in /state.ops solo dove il
# servizio approva-root c'e' (il suo socket), in coda alle altre
ROOT_OPS = ("root_approva", "root_rifiuta", "root_reg_info", "root_registra", "root_reg_stato")
# 08/12/2026 (1.174, supervisor-doppioni-08-12): close_duplicate, fuori da OPS come le op di root: accettata sempre, offerta in
# /state.ops solo quando una sessione e' un doppione (duplicate_of), in coda alle altre: senza doppioni /state.ops non cambia
DUP_OPS = ("close_duplicate",)
# 09/12/2026 (1.175, supervisor-link-pc-09-12): open_url, fuori da OPS: accettata sempre, offerta in /state.ops solo con
# relay.pc_devices (le finestre dell'app su questo PC), e solo da loro eseguita
# 31/12/2026 (1.197, supervisor-apri-percorso-31-12): show_path, alle stesse condizioni
PC_OPS = ("open_url", "show_path")
# 12/12/2026 (1.176, supervisor-preferiti-12-12): fav_add e fav_remove, fuori da OPS come le altre aggiunte: accettate e
# offerte sempre, subito dopo OPS in /state.ops (l'app mostra i preferiti solo con fav_add in ops)
FAV_OPS = ("fav_add", "fav_remove")
# 15/12/2026 (1.178, home affectUI): fd_runs, gli ultimi budget chiusi di fable-director (cm-kpi.fd_runs), fuori da OPS:
# accettata e offerta sempre, dopo le op delle condivisioni; senza fable-director risponde available false
FD_OPS = ("fd_runs",)
# 16/12/2026 (1.179, la vista Handoff): handoffs, gli scambi di una sessione con le altre (cm-handoffs), fuori da OPS come
# fd_runs: accettata e offerta sempre, subito dopo fd_runs
HANDOFF_OPS = ("handoffs",)
# 27/12/2026 (1.184, i lavori per aree): works, tutti i lavori di una sessione (cm-tasks-works), subito dopo handoffs
# 28/12/2026 (1.188, i lavori d'insieme): works_all, quelli aperti e di oggi di tutte le sessioni, subito dopo works
WORKS_OPS = ("works", "works_all")
# 28/12/2026 (1.194, i filmati): film_words, le parole di un filmato caricato e non ancora mandato, subito dopo works_all
FILM_OPS = ("film_words",)
# 31/12/2026 (1.198, supervisor-note-canale-31-12): le note della persona, solo con relay.notes_dir: senza, mai offerte e rifiutate
NOTES_OPS = ("notes", "note_put", "note_delete")
OPEN_URL_MAX = 2048
_SP = []   # cm-showpath, caricato al primo show_path
LAST_MAX = 4000   # 1.4: l'ultimo messaggio per la lettura vocale — oltre, l'ascolto non regge


class RelayError(Exception):
    pass


# ------------------------------------------------------------------ file e log
def rdir():
    p = Path(cm.expand(R.get("dir") or "~/.cc-supervisor/relay"))
    p.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(p, 0o700)
    except OSError:
        pass
    return p


def local_dir(sub=""):
    """1.35: la copia locale per l'API su 127.0.0.1 (cm-relay-web) — state.json, events.json, file/, share/."""
    p = rdir() / "local" / sub if sub else rdir() / "local"
    p.mkdir(parents=True, exist_ok=True)
    return p


def local_state_write(state):
    """Lo stato pubblicato, in chiaro, per /api/state e lo stream: scritto prima del bus, cosi' la web app locale
    resta aggiornata anche quando Firebase non risponde."""
    p = local_dir() / "state.json"
    tmp = p.with_suffix(".tmp")
    write_json(tmp, state)
    os.replace(tmp, p)


def local_events_add(events, now):
    """Gli eventi andati sul bus, anche in chiaro per /api/events; via quelli oltre relay.events_days."""
    p = local_dir() / "events.json"
    cur = read_json(p, {})
    cur.update({e["key"]: e for e in events})
    limit = now - float(R.get("events_days") or 7) * 86400
    cur = {k: e for k, e in cur.items() if float(e.get("ts") or 0) >= limit}
    tmp = p.with_suffix(".tmp")
    write_json(tmp, cur)
    os.replace(tmp, p)


def prune_local(now):
    """I file chiesti e gli allegati locali che nessuno ha usato entro SHARE_TTL_S, come /share e /file sul bus."""
    for sub in ("file", "share"):
        d = rdir() / "local" / sub
        for f in (d.iterdir() if d.is_dir() else []):
            try:
                if now - f.stat().st_mtime > SHARE_TTL_S:
                    f.unlink()
            except OSError:
                pass


def fallback_path():
    return rdir() / "fallback.json"


def fallback_mark(now):
    """Segna da quando il polso non riceve piu' (push o sveglia FCM fallite) e torna da quanti secondi dura."""
    d = read_json(fallback_path(), {})
    since = float(d.get("since") or 0)
    if not since:
        since = now
        write_json(fallback_path(), {"since": since})
    return max(0.0, now - since)


def fallback_clear():
    """Il polso riceve di nuovo: la scorta si spegne."""
    try:
        fallback_path().unlink()
    except OSError:
        pass


SEEN_SKEW_S = 60   # 1.20: /seen porta l'ora del server Firebase, gli eventi quella del PC: un minuto di tolleranza


def seen_devices():
    """1.20: {uid: epoch s} dell'ultima lettura di ogni dispositivo accoppiato (/seen/<uid>, scritto da orologio e
    telefono con l'ora del server). None se il bus non risponde."""
    try:
        raw = rtdb("GET", "seen") or {}
    except (urllib.error.URLError, OSError, ValueError, RelayError):
        return None
    devs = read_json(rdir() / "devices.json", {})
    out = {}
    for u, v in (raw.items() if isinstance(raw, dict) else []):
        if devs and u not in devs:
            continue   # un uid revocato da un pairing nuovo non conta
        if isinstance(v, (int, float)) and v > 0:
            out[u] = v / 1000 if v > 1e11 else float(v)
    return out


SEEN_CACHE_S = 60


def seen_cached(now):
    """1.32: /seen per state.devices senza una lettura del bus a ogni push: la si rifa' al massimo una volta al minuto
    (seen-cache.json); se il bus non risponde, l'ultima letta."""
    p = rdir() / "seen-cache.json"
    c = read_json(p, {})
    if now - float(c.get("at") or 0) < SEEN_CACHE_S and isinstance(c.get("seen"), dict):
        return c["seen"]
    got = seen_devices()
    if got is None:
        return c.get("seen") if isinstance(c.get("seen"), dict) else {}
    write_json(p, {"at": now, "seen": got})
    arrival_log(c.get("seen") if isinstance(c.get("seen"), dict) else {}, got)
    device_activity("arrival", got)
    return got


def device_activity_path():
    return rdir() / "device-activity.json"


def device_activity(field, times):
    """1.89 (28/10): l'ultimo segno di vita di ogni dispositivo accoppiato in device-activity.json, {uid: {arrival,
    cmd}} — field arrival (una lettura nuova di /seen) o cmd (un comando con il suo uid); times {uid: epoch s}. Fuori da
    relay.log, che ruota; un uid non accoppiato non entra, uno revocato esce."""
    devs = read_json(devices_path(), {})
    if not isinstance(devs, dict) or not devs:
        return
    p = device_activity_path()
    cur = read_json(p, {})
    cur = {u: v for u, v in (cur.items() if isinstance(cur, dict) else []) if u in devs and isinstance(v, dict)}
    changed = False
    for uid, at in times.items():
        if uid in devs and isinstance(at, (int, float)) and at > float(cur.get(uid, {}).get(field) or 0):
            cur.setdefault(uid, {})[field] = float(at)
            changed = True
    if changed:
        write_json(p, cur)


def arrival_log(old, new):
    """Fase 0 (07/10): per ogni dispositivo con una ricevuta nuova, quanto dopo l'ultima PUT di /state precedente.
    E' una stima: /seen porta l'ora del server Firebase, le PUT quella del PC."""
    pubs = sorted(x for x in read_json(rdir() / "pub-history.json", []) if isinstance(x, (int, float)))
    for uid, at in sorted(new.items()):
        if old.get(uid) == at:
            continue
        before = [x for x in pubs if x <= at + 2]
        if before and at - before[-1] < SEEN_SKEW_S * 10:
            log(f"arrivo: {uid[:6]} {_s(max(0.0, at - before[-1]))} s dopo la push")
            try:   # 1.96: un campione per la latenza di kpi_health
                _kpi().record_latency(rdir(), at, max(0.0, at - before[-1]))
            except Exception:   # noqa: BLE001
                pass


def unseen_notice(events, now):
    """1.20 (29/09): il ripiego su Telegram quando il bus funziona ma NESSUN dispositivo legge. Gli eventi aspettano in
    pending.json; uno e' visto se un dispositivo ha scritto /seen dopo la sua ora; se nessuno l'ha visto entro
    relay.telegram_fallback_after_s va su Telegram, una volta. Finche' nessun dispositivo scrive /seen (un'app che non
    lo conosce) resta il solo ripiego sul bus che non prende: mai un doppione per chi non sa dire di aver letto."""
    pend_p = rdir() / "pending.json"
    pend = read_json(pend_p, []) + [{"key": e["key"], "ts": e["ts"], "title": e.get("title"), "body": tg_body(e)} for e in events]
    after = float(R.get("telegram_fallback_after_s") or 0)
    seen = seen_devices()
    if seen is None:
        write_json(pend_p, pend)
        return 0
    if not seen or not after:
        pend_p.unlink(missing_ok=True)
        return 0
    last = max(seen.values())
    pend = [x for x in pend if last + SEEN_SKEW_S < float(x["ts"])]
    late = [x for x in pend if now - float(x["ts"]) >= after]
    write_json(pend_p, [x for x in pend if x not in late])
    if not late:
        return 0
    lines = [M("relay.fallback_unseen", min=int((now - last) // 60))]
    lines += [" ".join(str(x) for x in (e.get("title"), (e.get("body") or "").split("\n")[0]) if x) for e in late]
    log(f"nessun dispositivo ha letto {len(late)} eventi: ripiego su Telegram")
    try:
        return _load("cm-bot").send("\n".join(lines), watch_quiet=False)
    except Exception as ex:   # noqa: BLE001 — la scorta non deve mai far fallire una push
        log(f"fallback FAILED: {ex}")
        return 0


def tg_body(e):
    """Il testo di un evento per Telegram: quello dell'evento, o «sessione locale» per una sessione privata (12/12/2026,
    supervisor-sessioni-locali-recap-12-12: il loro testo resta al telefono, cifrato sul bus, e non va su Telegram)."""
    try:
        names = cm.private_sessions(CFG)["names"]
        names = names | {S.short_name(n, prefixes()) for n in names}
    except Exception:   # noqa: BLE001
        names = set()
    return M("relay.private_body") if e.get("session") in names else e.get("body")


def fallback_notice(events, down_s):
    """Su Telegram quello che il polso non ha ricevuto, ma solo se il guasto dura da piu' di
    relay.telegram_fallback_after_s (0 = mai): un errore di rete di un minuto si recupera da solo, e un doppione
    per ogni singhiozzo era il difetto che il ritiro del bot doveva togliere. Torna le chat raggiunte."""
    after = float(R.get("telegram_fallback_after_s") or 0)
    if not after or down_s < after or not events:
        return 0
    lines = [M("relay.fallback_notice", min=int(down_s // 60))]
    lines += [" ".join(str(x) for x in (e.get("title"), tg_body(e)) if x) for e in events]
    try:
        return _load("cm-bot").send("\n".join(lines), watch_quiet=False)
    except Exception as ex:   # noqa: BLE001 — la scorta non deve mai far fallire una push
        log(f"fallback FAILED: {ex}")
        return 0


LOG_MAX_BYTES = 5 * 1024 * 1024   # 07/10: il log arrivava a 7,7 MB; a 5 MB diventa relay.log.1 (uno solo)


def log_path():
    return Path(cm.expand(R.get("log") or "")) if R.get("log") else rdir() / "relay.log"


# 13/11/2026 (supervisor-agenda-raffica-13-11): una web che ripeteva `agenda` 175 volte al secondo portava relay.log a
# 5 MB in due minuti; resta un solo relay.log.1, e le righe FAILED di un altro guasto sparivano in pochi minuti.
# - Le righe uguali di fila si scrivono una volta: le altre si contano, e il conteggio esce quando arriva una riga
#   diversa, o ogni LOG_REPEAT_FLUSH_S finche' la ripetizione dura (e all'uscita del processo).
# - Gli errori (FAILED, → ERR, non scritto, NON mandato) vanno anche in <log>-errors-AAAA-MM-GG.log, un file per giorno
#   tenuto ERR_LOG_DAYS giorni: la rotazione di relay.log non li porta via. Li' due errori sono lo stesso se cambiano
#   solo l'id del comando, i tempi e i numeri (un push che fallisce ogni 30 s): una riga, poi il conteggio con
#   l'ultima, al piu' ogni ERR_REPEAT_FLUSH_S. Un giorno non passa ERR_LOG_DAY_MAX.
LOG_REPEAT_FLUSH_S = 60
ERR_REPEAT_FLUSH_S = 600
ERR_LOG_DAYS = 14
ERR_LOG_DAY_MAX = 2 * 1024 * 1024
ERR_LINE = re.compile(r"\bFAILED\b|→ ERR\b|non scritto|NON mandato")
_LOG_LOCK = threading.Lock()
_LOG_REP = {"line": None, "n": 0, "last": 0.0, "flushed": 0.0}
_ERR_REP = {"key": None, "n": 0, "last": 0.0, "flushed": 0.0, "line": ""}
_LOG_ATEXIT = []


def _stamp(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t))


def _log_append(p, lines, max_bytes=None, rotate=False):
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        try:
            if max_bytes and p.stat().st_size > max_bytes:
                if not rotate:
                    return
                os.replace(p, p.with_name(p.name + ".1"))
        except OSError:
            pass
        with open(p, "a") as f:
            f.write("".join(x + "\n" for x in lines))
    except OSError:
        pass


def err_log_path(now=None):
    lp = log_path()
    return lp.with_name(f"{lp.stem}-errors-{time.strftime('%Y-%m-%d', time.localtime(now or time.time()))}.log")


def err_log_prune(now):
    """Via i file degli errori piu' vecchi di ERR_LOG_DAYS giorni: si guarda quando comincia il file di un giorno nuovo."""
    lp = log_path()
    oldest = time.strftime("%Y-%m-%d", time.localtime(now - ERR_LOG_DAYS * 86400))
    for f in lp.parent.glob(f"{lp.stem}-errors-*.log"):
        m = re.fullmatch(re.escape(lp.stem) + r"-errors-(\d{4}-\d{2}-\d{2})\.log", f.name)
        if m and m.group(1) < oldest:
            try:
                f.unlink()
            except OSError:
                pass


def _err_key(line):
    line = re.sub(r"^cmd \S+:", "cmd:", line)
    line = re.sub(r" · (fila|dall'arrivo) .*$", "", line)
    return re.sub(r"\d+(?:[.,]\d+)?", "N", line)


def _err_repeat(rep):
    return f"{_stamp(rep['last'])} ↑ ripetuto altre {rep['n']} volte, l'ultimo alle {time.strftime('%H:%M:%S', time.localtime(rep['last']))}: {rep['line']}"


def _err_log(line, now):
    p = err_log_path(now)
    if not p.exists():
        err_log_prune(now)
    rep, k = _ERR_REP, _err_key(line)
    if k == rep["key"]:
        rep["n"] += 1; rep["last"] = now; rep["line"] = line
        if now - rep["flushed"] >= ERR_REPEAT_FLUSH_S:
            _log_append(p, [_err_repeat(rep)], ERR_LOG_DAY_MAX)
            rep.update(n=0, flushed=now)
        return
    out = [_err_repeat(rep)] if rep["n"] else []
    rep.update(key=k, n=0, last=now, flushed=now, line=line)
    _log_append(p, out + [f"{_stamp(now)} {line}"], ERR_LOG_DAY_MAX)


def _log_repeat(rep):
    return f"{_stamp(rep['last'])} ↑ ripetuta altre {rep['n']} volte, l'ultima alle {time.strftime('%H:%M:%S', time.localtime(rep['last']))}"


def log_flush():
    """I conteggi rimasti in sospeso, alla chiusura del processo."""
    with _LOG_LOCK:
        if _LOG_REP["n"]:
            _log_append(log_path(), [_log_repeat(_LOG_REP)], LOG_MAX_BYTES, rotate=True)
            _LOG_REP.update(n=0)
        if _ERR_REP["n"]:
            _log_append(err_log_path(_ERR_REP["last"]), [_err_repeat(_ERR_REP)], ERR_LOG_DAY_MAX)
            _ERR_REP.update(n=0)


def log(line, now=None):
    now = now or time.time()
    line = str(line)
    with _LOG_LOCK:
        if not _LOG_ATEXIT:
            import atexit
            atexit.register(log_flush); _LOG_ATEXIT.append(1)
        if ERR_LINE.search(line):
            _err_log(line, now)
        rep = _LOG_REP
        if line == rep["line"]:
            rep["n"] += 1; rep["last"] = now
            if now - rep["flushed"] >= LOG_REPEAT_FLUSH_S:
                _log_append(log_path(), [_log_repeat(rep)], LOG_MAX_BYTES, rotate=True)
                rep.update(n=0, flushed=now)
            return
        out = [_log_repeat(rep)] if rep["n"] else []
        rep.update(line=line, n=0, last=now, flushed=now)
        _log_append(log_path(), out + [f"{_stamp(now)} {line}"], LOG_MAX_BYTES, rotate=True)


def read_json(p, default):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return default


def write_json(p, obj, mode=0o600):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(obj, ensure_ascii=False))   # 29/10: json.dump su file usa l'encoder in Python puro, dumps quello in C
    os.replace(tmp, p)


def _claim(to, text):
    """88c86e (16/10): il segno d'origine lasciato prima di `talk`/`report` (cm-inbox.claim_origin); None se non riesce."""
    try:
        return _load("cm-inbox").claim_origin(to, text, "relay")
    except Exception:   # noqa: BLE001 — senza segno resta il ripiego di mark_origin
        return None


def relay_talk(name, text, *opts):
    """`supervisor talk` per un messaggio del relay, poi origin «relay» sul suo record nella casella di chi riceve
    (0319ab, 14/10): `talk` firma col nome della sessione che ha avviato il demone, e la master non distingueva un ok
    dal telefono da un messaggio di quella sessione. La CLI scrive sempre «session»."""
    t0 = time.time()
    claim = _claim(name, text)
    rc, out = run_cm("talk", name, text, *opts)
    if claim:
        claim.unlink(missing_ok=True)   # non consumato (talk non ha scritto nulla): non vale per il prossimo
    try:   # resta come ripiego: un record scritto senza il segno (talk vecchio) diventa «relay» qui
        _load("cm-inbox").mark_origin(name, text, t0, "relay")
    except Exception:   # noqa: BLE001 — il messaggio e' partito: l'origine e' un'informazione in piu'
        pass
    return rc, out


def run_cm(*args, timeout=None, env=None):
    p = subprocess.run([CM_BIN, *args], capture_output=True, text=True, timeout=int(timeout or R.get("command_timeout_s") or 120),
                       env=dict(os.environ, **env) if env else None)
    out = (p.stdout + ("\n" + p.stderr if p.stderr.strip() else "")).strip()
    return p.returncode, out


def fail_line(out, default):
    """La riga da mostrare per un comando fallito: la prima, ma di un traceback l'ultima, cioe' l'eccezione (31/10: il
    telefono leggeva solo «Traceback (most recent call last):» e nel log non restava altro)."""
    lines = [x.strip() for x in (out or "").splitlines() if x.strip()]
    if not lines:
        return default
    return lines[-1] if any(x.startswith("Traceback (most recent call last)") for x in lines) else lines[0]


# ------------------------------------------------------------------ Firebase: REST, SSE, FCM
def sa_path():
    return Path(cm.expand(R.get("service_account") or "")) if R.get("service_account") else rdir() / "service-account.json"


def sa_project():
    return str(read_json(sa_path(), {}).get("project_id") or "")


def token():
    p = sa_path()
    if not p.is_file():
        raise RelayError(M("relay.no_sa", path=str(p)))
    return C.sa_token(p, R.get("token_url") or "https://oauth2.googleapis.com/token", rdir() / "token.json")


def base_url():
    u = str(R.get("firebase_url") or "").rstrip("/")
    if not u:
        raise RelayError(M("relay.no_url"))
    return u


def local_only():
    """13/10 (chiesto dal maintainer): senza relay.firebase_url il relay serve solo la web app locale di `relay web`:
    lo stato e gli eventi restano in <relay.dir>/local, niente bus, niente FCM, niente Telegram di scorta."""
    return not str(R.get("firebase_url") or "").strip()


_SSL_CTX = []


def ssl_ctx():
    """16/10 (relay al 50% di CPU): un contesto SSL per tutto il processo. urlopen senza contesto ne crea uno a ogni
    chiamata e rilegge i certificati di sistema: ~100 ms di CPU per chiamata su questo PC."""
    if not _SSL_CTX:
        _SSL_CTX.append(ssl.create_default_context())
    return _SSL_CTX[0]


# 27/12/2026 (supervisor-firebase-sotto-10gb-27-12): le connessioni a RTDB si riusano. urlopen ne apre una per chiamata, e
# ogni apertura fa scendere da Firebase circa 5 KB di certificati (misurato: 5,6 KB la prima richiesta, 0,6 le altre): a
# 29.000 chiamate al giorno erano 100-145 MB dei 10 GB al mese del piano gratuito. L'ultima usata e' la prima ripresa.
HTTP_IDLE_S = 50   # ferma da piu' di cosi' non si riusa; con l'orologio di sistema, che conta anche la sospensione del PC
HTTP_POOL_MAX = 6
_HTTP_POOL = []   # [(scheme, netloc), connessione, ultimo uso]
_HTTP_LOCK = threading.Lock()


def _http_take(key_):
    """Una connessione gia' aperta verso key_, o None; quelle ferme da troppo si chiudono qui."""
    now, stale, found = time.time(), [], None
    with _HTTP_LOCK:
        for e in reversed(list(_HTTP_POOL)):
            if not 0 <= now - e[2] <= HTTP_IDLE_S:
                _HTTP_POOL.remove(e); stale.append(e[1])
            elif found is None and e[0] == key_:
                _HTTP_POOL.remove(e); found = e[1]
    for c in stale:
        c.close()
    return found


def _http_give(key_, conn):
    with _HTTP_LOCK:
        _HTTP_POOL.append((key_, conn, time.time()))
        old = [_HTTP_POOL.pop(0)[1] for _ in range(len(_HTTP_POOL) - HTTP_POOL_MAX)]
    for c in old:
        c.close()


def _http_clear():
    with _HTTP_LOCK:
        old = [e[1] for e in _HTTP_POOL]
        _HTTP_POOL.clear()
    for c in old:
        c.close()


def http_call(method, url, data=None, headers=None, timeout=20):
    """I byte della risposta, su una connessione riusata quando c'e'. Gli errori sono quelli di urlopen: HTTPError da 400 in
    su, URLError per la rete. Una connessione riusata che cade si ritenta una volta su una nuova: le chiamate a RTDB
    (GET, PUT, PATCH, DELETE) ripetute danno lo stesso risultato. Dietro un proxy, o con un rinvio 3xx, resta urlopen."""
    u = urllib.parse.urlsplit(url)
    key_, target = (u.scheme, u.netloc), (u.path or "/") + (f"?{u.query}" if u.query else "")

    def plain():
        req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
        with urllib.request.urlopen(req, timeout=timeout, context=ssl_ctx()) as r:
            return r.read()
    if urllib.request.getproxies().get(u.scheme) and not urllib.request.proxy_bypass(u.hostname or ""):
        return plain()
    while True:
        conn = _http_take(key_)
        reused = conn is not None
        try:
            if reused:
                conn.sock.settimeout(timeout)
            elif u.scheme == "https":
                conn = http.client.HTTPSConnection(u.netloc, timeout=timeout, context=ssl_ctx())
            else:
                conn = http.client.HTTPConnection(u.netloc, timeout=timeout)
            conn.request(method, target, body=data, headers=headers or {})
            r = conn.getresponse()
            raw = r.read()
        except (http.client.HTTPException, OSError, AttributeError) as e:   # AttributeError: sock None, chiusa dall'altro capo
            if conn is not None:
                conn.close()
            if reused:
                _http_clear()   # se una e' caduta (rete cambiata) lo sono anche le altre
                continue
            raise urllib.error.URLError(e) from e
        if r.will_close:
            conn.close()
        else:
            _http_give(key_, conn)
        if 300 <= r.status < 400:
            return plain()
        if r.status >= 400:
            raise urllib.error.HTTPError(url, r.status, r.reason, r.headers, io.BytesIO(raw))
        return raw


def rtdb(method, path, obj=None, query=None, timeout=20):
    """Una chiamata REST a RTDB: GET/PUT/PATCH/DELETE su /<path>.json?access_token=… Torna il JSON (o None)."""
    q = {"access_token": token()}
    q.update(query or {})
    path = guest_path(path)   # 12/12/2026: a guest's command writes share/, file/, result/ under g/<gid>/ (cm-relay-guest)
    url = f"{base_url()}/{path.strip('/')}.json?{urllib.parse.urlencode(q)}"
    data = json.dumps(obj, ensure_ascii=False).encode() if obj is not None or method in ("PUT", "PATCH") else None
    raw = http_call(method, url, data, {"Content-Type": "application/json"}, timeout).decode()
    return json.loads(raw) if raw else None


def key():
    gk = guest_key_now()   # 12/12/2026: inside a guest's command, the guest's key (cm-relay-guest)
    if gk:
        return gk
    k = C.load_key(rdir())
    if not k:
        raise RelayError(M("relay.no_key"))
    return k


def put_encrypted(path, obj):
    return rtdb("PUT", path, C.encrypt(obj, key()), {"print": "silent"})


def state_pub(sealed, state):
    """1.148 (15/11/2026, supervisor-push-etag-15-11): l'impronta dello stato appena pubblicato, {etag, published_at}.
    etag = i primi 16 caratteri esadecimali dello SHA-1 del campo `enc` del documento scritto in /state: chi lo ha
    scaricato lo ricalcola da quello che ha, senza decifrare."""
    return {"etag": etag_of(sealed["enc"]), "published_at": state.get("published_at")}


# 1.195 (28/12/2026, supervisor-firebase-sotto-10gb-27-12): lo stato e la chat fresca anche compressi, meno di un terzo dei byte, per
# chi li sa leggere. Firebase conta solo cio' che esce: scriverli due volte non costa. Stanno sotto /tail, che i dispositivi leggono
# gia': nessuna regola nuova nel database. Nessuna sessione puo' chiamarsi «~z»
TAIL_Z = "~z"


def state_z(state, sealed, k):
    """/tail/~z/state: lo stato compresso, e in chiaro `etag`, quello di /state (state_pub): la sveglia FCM porta quello."""
    rtdb("PUT", f"tail/{TAIL_Z}/state", dict(C.encrypt(state, k, z=True), etag=etag_of(sealed["enc"])), {"print": "silent"})


def fcm_pub(pub):
    """I due campi facoltativi di una sveglia FCM: lo stato che c'e' adesso su /state. Dalla misura del 15/11 il 99%
    dei download era /state, 35,5 KB riletti interi da 4 dispositivi a ogni sveglia di evento: con l'etag chi ha gia'
    quello stato non lo riscarica. Vuoto se non si sa (un last-state.json scritto prima della 1.148)."""
    if not isinstance(pub, dict) or not pub.get("etag"):
        return {}
    return {"etag": pub["etag"], "published_at": pub.get("published_at")}


def fcm_send(data, topic=None):
    """Un messaggio dati FCM sul topic (HTTP v1): sveglia l'orologio, che poi fa una GET di /state. `topic` (12/12/2026):
    quello di un ospite, g-<gid>; senza, relay.fcm_topic."""
    proj = sa_project()
    if not proj:
        return False
    url = f"{(R.get('fcm_url') or 'https://fcm.googleapis.com').rstrip('/')}/v1/projects/{proj}/messages:send"
    body = {"message": {"topic": str(topic or R.get("fcm_topic") or "watch"), "data": {k: str(v) for k, v in data.items() if v is not None},
                        "android": {"priority": "high"}}}
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {token()}"})
    with urllib.request.urlopen(req, timeout=20, context=ssl_ctx()) as r:
        r.read()
    return True


_WP, _WP_SUBS, WP_SUBS_S = [], {"at": 0.0, "subs": {}}, 60


def webpush_mod():
    if not _WP:
        _WP.append(_load("cm-webpush"))
    return _WP[0]


def webpush_key():
    """1.196: la chiave pubblica per state.push.vapid; None senza Firebase o senza `cryptography`."""
    try:
        return None if local_only() or not sa_project() else webpush_mod().public(rdir())
    except OSError:
        return None


def webpush_subs(now=None):
    """Le iscrizioni di /push dei soli dispositivi accoppiati, {uid: {endpoint, p256dh, auth}}; rilette al piu' ogni WP_SUBS_S."""
    now = now or time.time()
    if now - _WP_SUBS["at"] >= WP_SUBS_S:
        subs, k, devs = {}, key(), read_json(devices_path(), {})
        for uid, d in (rtdb("GET", "push") or {}).items():
            try:
                if uid in devs:
                    subs[uid] = C.decrypt(d, k)
            except Exception:   # noqa: BLE001 — scritta con la chiave di un accoppiamento di prima
                continue
        _WP_SUBS.update(at=now, subs=subs)
    return _WP_SUBS["subs"]


def web_push(events, wait=False):
    """1.196 (31/12/2026, supervisor-web-push-22-12): gli stessi eventi della sveglia FCM ai browser iscritti, con la pagina chiusa.
    In un thread: un servizio lento non ferma la push dopo (un processo breve lo aspetta prima di uscire)."""
    def go():
        try:
            full, wp = read_json(rdir() / "last-state.json", {}).get("full") or {}, webpush_mod()
            followed = {s.get("name") for s in full.get("sessions") or [] if s.get("followed")}
            if not any(wp.wanted(e, followed) for e in events):
                return
            still = {}   # 1.202: le voci aperte, con l'inizio della piu' vecchia per ref
            for x in full.get("attention") or []:
                still[str(x.get("ref"))] = min(float(x.get("since") or 0), still.get(str(x.get("ref")), float("inf")))
            closed = wp.closed_items(read_json(local_dir() / "events.json", {}).values(), still, time.time())
            for uid in wp.send(rdir(), webpush_subs(), events, followed, ssl_ctx(), log, closed):
                rtdb("DELETE", f"push/{uid}")
                _WP_SUBS["subs"].pop(uid, None)
                log(f"web push {uid[:6]}: iscrizione finita, tolta")
        except Exception as ex:   # noqa: BLE001 — un avviso in meno, mai una push in meno
            log(f"web push FAILED: {type(ex).__name__}")
    if not events or not webpush_key():
        return None
    t = threading.Thread(target=go, name="web-push")
    t.start()
    if wait:
        t.join()
    return t


# ------------------------------------------------------------------ sorgenti di /state
def prefixes():
    return [a.get("tmux_prefix") or "" for a in CFG["accounts"].values()]


_ACCOUNT_OF = {}


def account_for_path(path):
    """L'account dedotto dalla cartella come cm-launch.sh: cm-config.account_for, altrimenti il default. Ricordato per
    cartella finche' la config resta la stessa (29/10: 253 realpath a ogni push)."""
    k = (id(CFG), str(path))
    if k not in _ACCOUNT_OF:
        if len(_ACCOUNT_OF) > 4000:
            _ACCOUNT_OF.clear()
        _ACCOUNT_OF[k] = cm.account_for(CFG, path)[0]
    return _ACCOUNT_OF[k]


def inventory():
    """Le cartelle lanciabili (come la skill e il bot): <radice>/<project_dir>/* e, per «.», anche il livello sotto."""
    ws = CFG["workspace"]
    root = Path(cm.expand(ws["root"]))
    excluded = set(ws.get("excluded_dirs") or [])
    out = []
    for pd in (ws.get("project_dirs") or ["."]):
        base = root if pd in (".", "") else root / pd
        if not base.is_dir():
            continue
        for d in sorted(base.iterdir()):
            if not d.is_dir() or d.name in excluded or d.name.startswith("."):
                continue
            out.append({"path": str(d), "name": d.name, "account": account_for_path(d), "last_used": last_used_of(d, account_for_path(d))})
            if pd in (".", ""):
                for dd in sorted(d.iterdir()):
                    if dd.is_dir() and dd.name not in excluded and not dd.name.startswith("."):
                        out.append({"path": str(dd), "name": dd.name, "account": account_for_path(dd), "last_used": last_used_of(dd, account_for_path(dd))})
    return out


def last_used_of(path, account):
    """(1.13) Quando la cartella e' stata usata l'ultima volta: la trascrizione piu' recente di Claude Code per quel
    percorso, nel config dell'account (epoch s), o None. Una lettura di cartella per progetto: l'app ordina i progetti
    dal piu' recente invece che per nome."""
    acc = (CFG.get("accounts") or {}).get(account or "") or {}
    d = Path(cm.expand(acc.get("config_dir") or "~/.claude")) / "projects" / re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(str(path)))
    try:
        times = [f.stat().st_mtime for f in d.iterdir() if f.suffix == ".jsonl"]
    except OSError:
        return None
    return int(max(times)) if times else None


# 29/10 (relay al 22% di CPU propria + 18% di figli): ogni push rilanciava cinque CLI (>1 s di CPU ciascuna solo per
# partire) e rileggeva le cartelle dei progetti. Nel demone una lettura si rifa' solo se cambia un file da cui dipende o
# dopo `ttl` secondi; ogni comando dell'app che cambia qualcosa svuota tutto. Fuori dal demone (CLI, test) niente memoria.
_MEMO = {}
MEMO_ON = False


def _mtime(p):
    """(dimensione, data) di un file; del -wal di sqlite la sola dimensione: ogni lettura del registro ne cambia la data
    anche a 0 byte (29/10: la memoria dei compiti e l'impronta del battito si invalidavano da sole a ogni lettura)."""
    wal = str(p).endswith("-wal")
    try:
        st = os.stat(p)
        return (st.st_size,) if wal else (st.st_size, st.st_mtime_ns)
    except OSError:
        return (0,) if wal else None   # sqlite lo crea all'apertura e lo toglie alla chiusura: assente = vuoto


def _memo(key, fn, ttl=60, deps=(), min_age=0):
    """`min_age`: anche con un file cambiato, non prima di tanti secondi dall'ultima lettura."""
    if not MEMO_ON:
        return fn()
    now, sig = time.time(), tuple(p() if callable(p) else _mtime(p) for p in deps)
    hit = _MEMO.get(key)
    if hit and (hit[1] == sig or now - hit[0] < min_age) and now - hit[0] < ttl:
        return copy.deepcopy(hit[2])
    v = fn()
    _MEMO[key] = (now, sig, copy.deepcopy(v))
    return v


def favorites_of(rows):
    """1.176 (12/12/2026, supervisor-preferiti-12-12): la vista dei preferiti (cm-fav.py, la stessa di `fav list --json`).
    La scansione delle sottocartelle dei gruppi si tiene 60 s, o finche' non cambia la config; aperte e sessioni si
    rifanno a ogni push sulle righe vive. Un errore non ferma la push: niente campo."""
    try:
        fav = _load("cm-fav")
        return fav.mark_open(_memo("fav_scan", lambda: fav.scan(cm.load(warn=False)), ttl=60, deps=(cm.config_path(),)), rows)
    except Exception as e:   # noqa: BLE001 — un extra: mai bloccare la push
        log(f"favorites: non calcolati ({str(e)[:120]})")
        return []


def _quota_files():
    """I file che la statusline scrive per la quota (cm-quota.leggi): quota-<hash>.json in quota.source."""
    try:
        d = Path(cm.expand((CFG.get("quota") or {}).get("source") or "~/.claude/fable-director"))
        return sorted(str(e.path) for e in os.scandir(d) if e.name.startswith("quota-") and e.name.endswith(".json"))
    except OSError:
        return []


_TASKS_CONN = {"ino": None, "conn": None}
_TASKS_CONN_LOCK = threading.Lock()


def tasks_version():
    """29/10: quando il registro dei compiti e' cambiato, senza guardare le date: sqlite le cambia a ogni apertura e
    chiusura, anche di sola lettura (anche le nostre). PRAGMA data_version su una connessione di sola lettura tenuta
    aperta cambia solo quando un'altra connessione registra una scrittura. Il file sostituito riapre la connessione."""
    db = _tasks_db_files()[0]
    with _TASKS_CONN_LOCK:
        try:
            ino = os.stat(db).st_ino
            if _TASKS_CONN["ino"] != ino or _TASKS_CONN["conn"] is None:
                if _TASKS_CONN["conn"] is not None:
                    _TASKS_CONN["conn"].close()
                import sqlite3
                _TASKS_CONN.update(ino=ino, conn=sqlite3.connect(f"file:{db}?mode=ro", uri=True, check_same_thread=False, timeout=2))
            return (ino, _TASKS_CONN["conn"].execute("PRAGMA data_version").fetchone()[0])
        except Exception:   # noqa: BLE001 — senza registro o senza sqlite: le date, come prima
            _TASKS_CONN.update(ino=None, conn=None)
            return tuple(_mtime(p) for p in _tasks_db_files())


def _tasks_db_files():
    global _TASKS_DB
    if _TASKS_DB is None:   # un caricamento solo: _load riesegue il modulo a ogni chiamata
        _TASKS_DB = _load("cm-tasks").db_path()
    return [_TASKS_DB, _TASKS_DB.with_name(_TASKS_DB.name + "-wal")]


_SESS = {"key": None, "mod": None}


def sessions_rows():
    """Le righe di `sessions --json` per la push. 29/10: nel demone, con la CLI vera (non CM_RELAY_CM), cm-sessions gira
    in questo processo: niente bash e python da avviare a ogni push (~0,35 s di CPU). Il modulo si ricarica quando
    cambia il suo codice, quello che importa o la config; un errore ripiega sulla CLI."""
    if MEMO_ON and CM_BIN == str(HERE / "supervisor"):
        try:
            key = tuple(_mtime(HERE / f) for f in ("cm-sessions.py", "cm-config.py", "cm-core.py")) + (_mtime(cm.config_path()),)
            if _SESS["key"] != key:
                _SESS.update(key=key, mod=_load("cm-sessions"))
            m = _SESS["mod"]
            return json.loads(json.dumps(cm.scope_rows(CFG, m.collect(True) + m.remote_rows()), ensure_ascii=False))
        except Exception as e:   # noqa: BLE001 — la CLI resta la via sicura
            _SESS.update(key=None, mod=None)
            log(f"sessions in processo fallito ({str(e)[:120]}), uso la CLI")
    return _json_cmd("sessions", "--json")


def _json_cmd(*args, expect="["):
    try:
        rc, out = run_cm(*args)
        got = json.loads(out) if rc == 0 and out.strip().startswith(expect) else None
    except (ValueError, subprocess.TimeoutExpired):
        return None
    # 12/11 (supervisor-ambito-sessioni-12-11): il relay vede solo le sessioni dell'ambito; `supervisor sessions` dal
    # terminale continua a mostrarle tutte
    if args[:2] == ("sessions", "--json") and isinstance(got, list):
        got = cm.scope_rows(CFG, got)
    return got


def waiting_info(session_id):
    """Il file waiting/<sid> dell'hook: JSON {tool, input} (dal 0.4.0) o il solo nome del tool."""
    if not session_id:
        return {}
    p = Path(cm.expand(CFG["state_dir"])) / "waiting" / session_id
    try:
        raw = p.read_text().strip()
    except OSError:
        return {}
    try:
        d = json.loads(raw)
        return d if isinstance(d, dict) else {"tool": str(d)}
    except ValueError:
        return {"tool": raw}


def clear_waiting(session_id):
    """Via il flag dell'hook dopo una risposta andata a buon fine: l'hook lo toglie solo al prompt dopo (o allo Stop),
    e fino ad allora la sessione restava «waiting» con la domanda gia' risposta (14/09: answered e outcome partiti
    3 minuti dopo la risposta dal polso)."""
    if session_id:
        (Path(cm.expand(CFG["state_dir"])) / "waiting" / session_id).unlink(missing_ok=True)


SETTLE_EVERY_S = 2
_SETTLE_SEEN = {}   # percorso del segno → la trascrizione gia' letta (data, dimensione): si rilegge solo se cresce


def settle_waiting():
    """27/12/2026 (supervisor-observe-27-12, nota a59b23e9): Claude Code chiude da solo certe richieste di permesso dopo 2 minuti, e
    nessun hook lo dice: il segno restava fino al comando dopo e il telefono mostrava una domanda che non c'era piu'. Qui
    si toglie appena la trascrizione ha il risultato di quella chiamata, e parte la push. Quanti segni tolti."""
    n = 0
    try:
        flags = list(os.scandir(Path(cm.expand(CFG["state_dir"])) / "waiting"))
    except OSError:
        flags = []
    for e in flags:
        try:
            d = json.loads(Path(e.path).read_text())
            path = d.get("transcript") if isinstance(d, dict) else ""
            if not path:
                continue
            since, st = e.stat().st_mtime, os.stat(path)
            seen = (since, st.st_mtime_ns, st.st_size)
            if _SETTLE_SEEN.get(e.path) == seen:
                continue
            _SETTLE_SEEN[e.path] = seen
            if core.tool_settled(path, d.get("tool"), d.get("input"), since):
                Path(e.path).unlink(missing_ok=True)
                n += 1
        except (OSError, ValueError):
            continue
    for k in set(_SETTLE_SEEN) - {e.path for e in flags}:
        del _SETTLE_SEEN[k]
    if n:
        push_request("permesso-chiuso")
    return n


_ELICIT = []


def elicit_mod():
    """cm-elicit.py, uno per processo: `settle` ricorda la lettura di prima."""
    if not _ELICIT:
        _ELICIT.append(_load("cm-elicit"))
    return _ELICIT[0]


def pane_screen(target):
    """Lo schermo di un riquadro tmux, None se non c'e' piu'."""
    try:
        r = subprocess.run(_load("cm-sessions").TMUX + ["capture-pane", "-p", "-t", str(target)], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""   # non si sa: niente si toglie
    return r.stdout if r.returncode == 0 else None


def settle_elicit():
    """1.200 (01/01/2027, supervisor-domanda-mcp-resta-01-01): le domande dei server MCP rimaste nel terminale vanno via quando il
    dialogo non c'e' piu'. ElicitationResult lo dice per una risposta; un server che annulla no."""
    n = elicit_mod().settle(cm.expand(CFG["state_dir"]), pane_screen, time.time())
    if n:
        push_request("elicit-chiusa")
    return n


def question_of(name, tool):
    """(testo intero, [etichette]) dallo schermo via `answer NAME --show` (cm-answer: piè di pagina esclusi)."""
    try:
        rc, out = run_cm("answer", name, "--show")
    except subprocess.TimeoutExpired:
        return "", []
    if rc != 0:
        return "", []
    q, opts = "", []
    foot = []
    for l in out.splitlines():
        m = re.match(r"^\s*(?:❯)?\s*(\d+)\.\s+(.*\S)\s*$", l)
        f = re.match(r"^\s*\+\s+(.*\S)\s*$", l)   # 26/11: le voci fisse in coda (answer --show)
        if f:
            kind = {"type something": "type", "type something else": "type", "chat about this": "chat"}.get(f.group(1).lower().rstrip("."))
            if kind:
                foot.append(kind)
            continue
        if m:
            opts.append(m.group(2).strip())
        elif " — " in l and not q:
            q = l.split(" — ", 1)[1].strip()
            head, sep, rest = q.partition(": ")
            if sep and (tool == "AskUserQuestion" or head == "-"):
                q = rest.strip()
    # «-» e' il segnaposto di --show per un pezzo che manca: mai come testo (07/10, «-: -» sul polso)
    _FOOT[name] = foot if opts else None
    return ("" if q == "-" else q), opts


# 26/11/2026 (supervisor-issue4-osservazioni-26-11): le voci fisse lette con l'ultima domanda di ogni sessione (None: non lette dallo schermo)
_FOOT = {}
ALLOW_ALL_RE = re.compile(r"don.?t ask again|non chiedere|sempre|always", re.I)


def permission_body(name, tool, inp):
    """02/11: {what, body} di un dialogo di permesso. La riga dice cosa si approva, prima la descrizione e poi il comando:
    dal payload dell'hook, che ha il comando intero, altrimenti dallo schermo. Il corpo viene dallo schermo.
    22/12 (1.181): anche `readable`, se sullo schermo c'è un dialogo riconosciuto, ed `expires_in`, i secondi del conto alla
    rovescia; mancano tutti e due quando lo schermo non si è potuto leggere."""
    if tool == "AskUserQuestion" or tool == "ExitPlanMode":
        return {}
    try:
        rc, out = run_cm("answer", name, "--body") if name else (1, "")
        scr = json.loads(out) if rc == 0 and out.strip().startswith("{") else {}
    except (subprocess.TimeoutExpired, ValueError):
        scr = {}
    desc = str(inp.get("description") or scr.get("description") or "").strip()
    cmd = next((str(inp[k]).strip() for k in ("command", "file_path", "path", "url", "pattern", "prompt", "script") if isinstance(inp.get(k), str) and inp[k].strip()), "")
    cmd = cmd or str(scr.get("command") or "").strip()
    if scr.get("url"):   # 28/12: una pagina web, l'indirizzo e la richiesta; il payload ha solo l'indirizzo
        desc, cmd = "", str(scr["command"])
    what = ": ".join(x for x in (desc, cmd) if x)
    lines = [str(x) for x in scr.get("lines") or []] or [x for x in (desc, cmd) if x]
    if scr.get("cut"):   # un comando più alto dello schermo: dallo schermo si legge solo la coda, l'inizio lo ha il payload
        lines = [x for x in (desc, cmd, scr.get("reason")) if x]
    extra = {k: scr[k] for k in ("readable", "expires_in") if k in scr}
    return {**({"what": what, "body": "\n".join(lines)} if what else {}), **extra}


UNREADABLE_AFTER_S = 6   # il dialogo si disegna un attimo dopo l'hook: prima non si dice che non si riconosce


def permission_state(name, q, prev, now):
    """1.181 (22/12/2026, supervisor-permesso-footer-22-12). Il conto alla rovescia diventa `expires_at`, tenuto fermo fra una lettura e
    l'altra (±3 s), così lo stato non cambia ogni volta. Un permesso che aspetta con un dialogo che non si riconosce porta
    `unreadable`: l'app lo dice, invece di restare senza tasti. La prima volta lo schermo si salva (0600) e va nel ledger."""
    left, readable = q.pop("expires_in", None), q.pop("readable", None)
    same = prev if prev and prev.get("asked_at") == q["asked_at"] else {}
    if left is not None:
        at, old = int(now + left), same.get("expires_at")
        q["expires_at"] = old if old and abs(old - at) <= 3 else at
    over = elicit_mod().dialog(pane_screen(name)) if readable is False and not q["options"] else None
    if over:   # 1.200: il permesso c'e', ma nel terminale ci sta sopra la domanda di un server MCP
        mine = [r for r in elicit_mod().pending(cm.expand(CFG["state_dir"]), now) if r.get("session") == name and elicit_mod().is_it(over, r)]
        server = str(mine[0]["server"]) if mine else over["server"]
        q.update(unreadable=True, text=M("relay.dialog_covered", name=name, server=server, message=S.one_line(over["message"])[:120]),
                 covered_by={"server": server, **({"id": mine[0]["id"]} if mine else {})})
        return
    if readable is False and not q["options"] and now - q["asked_at"] >= UNREADABLE_AFTER_S:
        q["unreadable"] = True
        q["text"] = M("relay.dialog_unreadable", name=name)
        if not same.get("unreadable"):
            try:
                p = Path(cm.expand(CFG["state_dir"])) / "dialogo-non-riconosciuto.txt"
                scr = subprocess.run(_load("cm-sessions").TMUX + ["capture-pane", "-p", "-t", name], capture_output=True, text=True, timeout=10).stdout
                with open(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
                    f.write(scr)
                ledger_write("dialog-unreadable", name=name, tool=q.get("tool") or "", file=str(p))
            except (OSError, subprocess.SubprocessError):
                pass
            log(f"dialog unreadable: {name} ({q.get('tool')})")


def followed():
    return set(read_json(rdir() / "follow.json", []))


def awaiting(ledger=None, rows=None):
    """I nomi in attesa di risposta a un prompt dal polso. Una voce SCADE quando la sessione ha finito un turno
    dopo il prompt (uno stop nel ledger con ts successivo) o dopo relay.awaiting_max_s (30 min): senza questo
    una sessione restava «awaiting» per sempre, con il turno e il tool di ore prima (dal vivo, 14/09 08:22)."""
    p = rdir() / "awaiting.json"
    aw = read_json(p, {})
    if aw:
        led = ledger if ledger is not None else core.ledger_rows()
        ids = {(r.get("tmux") or r.get("name")): (r.get("session_id") or "") for r in (rows or [])}
        cap = float(R.get("awaiting_max_s") or 1800)
        now = time.time()
        keep = {}
        for name, since in aw.items():
            since = float(since or 0)
            if now - since > cap:
                continue
            sid = ids.get(name) or ""
            stops = [S.epoch(r.get("ts")) for r in led if r.get("session_id") == sid and r.get("event") == "stop"] if sid else []
            if any(t > since for t in stops):
                continue   # il turno e' finito: la risposta e' arrivata (o l'ha chiusa un altro canale)
            keep[name] = since
        if keep != aw:
            write_json(p, keep)
        aw = keep
    return set(aw)


def next_dated(cwd):
    """(«prossimo» del progetto, epoch della sua riga di recap) da docs/recap.md: la riga e' «- AAAA-MM-GG: …»,
    quindi la data c'e' sempre; senza data, None."""
    rel = str((CFG.get("recap") or {}).get("project_log") or "").strip()
    if not rel or not cwd:
        return "", None
    try:
        rows = [l for l in (Path(cwd) / rel).read_text().splitlines() if l.startswith("- ")]
    except OSError:
        return "", None
    if not rows:
        return "", None
    last = rows[-1]
    m = re.search(r"(?:prossimo|next): (.+)$", last)
    text = m.group(1).strip() if m else re.sub(r"^- \d{4}-\d{2}-\d{2}: ", "", last).strip()
    md = re.match(r"^- (\d{4})-(\d{2})-(\d{2}):", last)
    at = None
    if md:
        import datetime as _dt
        at = int(_dt.datetime(int(md.group(1)), int(md.group(2)), int(md.group(3))).timestamp())
    return text, at


def recap_today(now):
    label = time.strftime("%d_%m_%Y", time.localtime(now))
    cache = read_json(Path(cm.expand(CFG["state_dir"])) / "recap-summaries" / f"{label}.json", {})
    best = {}
    for k, v in (cache or {}).items():
        proj = str(k).split("|")[0]
        n = int(str(k).split("|")[-1]) if str(k).split("|")[-1].isdigit() else 0
        done, nxt = (v.get("fatto", ""), v.get("prossimo", "")) if isinstance(v, dict) else (str(v or ""), "")
        if done and (proj not in best or n > best[proj][0]):
            best[proj] = (n, done, nxt)
    items = [{"project": p, "done": d, "next": nx} for p, (_, d, nx) in sorted(best.items())]
    return {"date": time.strftime("%Y-%m-%d", time.localtime(now)), "items": items}


def night_max():
    return int((CFG.get("night") or {}).get("max_queued") or 8)


def night_master():
    """1.49 (09/10, asked by the app for the Recap cards, approved by the maintainer): the master's folder as a night
    target — workspace.root, named workspace.root_session_name, with the account its folder maps to. night_add takes
    that name as arg, like a project path."""
    d = os.path.realpath(cm.expand(CFG["workspace"]["root"]))
    return {"path": d, "name": CFG["workspace"].get("root_session_name") or "master", "account": account_for_path(d)}


def night_queue():
    try:
        p = Path(cm.expand(CFG["night"]["queue_file"]))
        rows = [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
    except (OSError, ValueError, KeyError):
        rows = []
    # 1.49: a job in the master's folder is named after the master, not after the folder
    mst = night_master()
    rows = [dict(r, name=mst["name"]) if os.path.realpath(str(r.get("dir") or "")) == mst["path"] else r for r in rows]
    running = next((r.get("name") or os.path.basename(r.get("dir") or "") or "job" for r in rows if r.get("started")), None)
    # 1.17: la coda intera, nell'ordine di esecuzione; il prompt ridotto (S.night_items) per stare negli 8 KB
    return {"queued": len(rows), "running": running, "items": rows, "master": True}


def tool_of(row):
    """(tool in corso, nota) dall'ultimo tool_use nella coda del transcript. La nota e' la `description` che
    Claude scrive per un comando Bash: dice l'intento dove il comando dice «cd …» (1.5). I percorsi di
    Read/Edit/Write si rendono assoluti rispetto alla cartella della sessione, cosi' chi legge sa quale progetto
    viene toccato."""
    try:
        path = core.transcript_of(row)
        if not path:
            return None, ""
        size = os.path.getsize(path)
        events, _ = core.transcript_events(path, max(0, size - 65536))
        tools = [e for e in events if e[0] == "tool"]
        if not tools:
            return None, ""
        name, inp = tools[-1][1], tools[-1][2]
        if isinstance(inp, dict):
            for k in ("file_path", "path"):
                v = str(inp.get(k) or "")
                if v and not v.startswith("/") and row.get("cwd"):
                    inp = dict(inp); inp[k] = os.path.normpath(os.path.join(row["cwd"], v))
        return core.tool_line(name, inp), core.tool_note(inp)
    except Exception:   # il transcript e' un extra: mai bloccare la push
        return None, ""


PILL_MIN_S = 60   # 1.72: la pillola di una sessione si ricalcola al piu' una volta al minuto


def pill_from_passages(row, prev=None):
    """Decisione 3 dell'indice (16/10): la pillola di una cartella fuori da git, {files, added, removed} dei passaggi di
    modifica della conversazione corrente (le righe non servono: tetto 0), o None se non ce ne sono. → (valore, ricordo).
    Revisione finale: la trascrizione cresce solo in coda, quindi si riprende da `prev` = {path, end, paths, added,
    removed} (end = il byte dopo l'ultima riga intera contata) e si leggono solo i byte nuovi; si conta a fine turno,
    quando i risultati degli strumenti sono gia' scritti."""
    path = core.transcript_of(row)
    if not path:
        return None, None
    try:
        size = os.path.getsize(path)
    except OSError:
        return None, None
    p = prev if prev and prev.get("path") == path and 0 < int(prev.get("end") or 0) <= size else {"path": path, "end": 0, "paths": [], "added": 0, "removed": 0}
    start = int(p["end"])
    end = core.line_end(path, start, size)
    paths, added, removed = set(p["paths"]), int(p["added"]), int(p["removed"])
    if end > start:
        # da start-1 (il «\n» che chiude l'ultima riga contata): transcript_entries salta il primo pezzo, qui vuoto
        for e in core.transcript_entries(path, max(0, start - 1), limit=end, diff_cap=(0, 0)):
            if e.get("diff"):
                paths.add(e["diff"]["path"])
                added += e["diff"]["added"]
                removed += e["diff"]["removed"]
    memo = {"path": path, "end": end, "paths": sorted(paths), "added": added, "removed": removed}
    return ({"files": len(paths), "added": added, "removed": removed} if paths else None), memo


def changes_pills(rows, ledger, now):
    """1.72 (15/10): sessions[].changes, la pillola «3 file · +40 −12» della testata: {files, added, removed, at} o None
    (nessuna modifica, git che non ha risposto). Solo i conteggi (cm-diff.counts: --numstat piu' i file nuovi; fuori da
    git, decisione 3 dell'indice del 16/10, quelli dei passaggi di Claude nella conversazione corrente, come la vista
    «transcript» che la pillola apre), per le sessioni vive di questa macchina: a fine turno (uno stop nel ledger dopo l'ultimo calcolo) e al piu'
    una volta ogni PILL_MIN_S per sessione; una fine turno arrivata prima del minuto si vede alla raccolta completa dopo.
    Una sessione chiusa tiene l'ultimo valore; una su un altro host e' None. Il ricordo e' in <relay.dir>/changes-pill.json,
    {tmux: {cwd, stop, checked, value}}; due sessioni nella stessa cartella fanno un calcolo solo."""
    path = rdir() / "changes-pill.json"
    cache = read_json(path, {})
    fresh, out, done = {}, {}, {}
    last_stop = {}   # 16/10: l'ultimo stop di ogni sessione in un giro solo (era un giro del ledger per riga)
    for x in ledger:
        if x.get("event") == "stop":
            sid = x.get("session_id")
            last_stop[sid] = max(last_stop.get(sid, 0), S.epoch(x.get("ts")))
    for r in rows:
        tm = r.get("tmux") or r.get("name") or ""
        cwd = str(r.get("cwd") or "")
        if not tm or not cwd or (r.get("host") and r.get("host") != "local"):
            continue
        c = cache.get(tm) or {}
        if r.get("status") != "dead":
            stop = last_stop.get(r.get("session_id"), 0)
            due = c.get("cwd") != cwd or stop > int(c.get("stop") or 0)
            if due and now - float(c.get("checked") or 0) >= PILL_MIN_S:
                tx = None
                try:
                    git_ = DF.repo_of(cwd) is not None
                    key = cwd if git_ else (cwd, tm)   # fuori da git ogni sessione ha la sua conversazione
                    if key not in done:
                        done[key], tx = (DF.counts(cwd), None) if git_ else pill_from_passages(r, c.get("tx"))
                except Exception:   # noqa: BLE001 — git che non risponde o un'uscita strana: la pillola e' un extra
                    key, tx = cwd, None
                    done[key] = None
                c = {"cwd": cwd, "stop": stop, "checked": int(now), "value": dict(done[key], at=int(now)) if done[key] else None}
                if tx:
                    c["tx"] = tx   # fuori da git: fin dove la trascrizione e' gia' contata
        if c:
            fresh[tm] = c
            out[tm] = c.get("value")
    if fresh != cache:
        write_json(path, fresh)
    return out


# ------------------------------------------------------------------ 1.75: stato dei PC remoti e pubblicazioni di oggi
_HM = []


def _hosts_mod():
    if not _HM:
        _HM.append(_load("cm-hosts"))
    return _HM[0]


GIB = 1024 ** 3


def _host_error(snap, now, stale_s):
    """Il testo in chiaro di un host giu', o "" se la lettura e' buona e fresca. Il sondatore (cron) rilegge ogni
    poll_idle_s a riposo: una lettura piu' vecchia di due giri vuol dire sondatore fermo, e l'host non si sa."""
    if not snap or not snap.get("read_at"):
        return "no reading yet"
    if snap.get("error"):
        code, detail = str(snap.get("error")), str(snap.get("detail") or "")
        if code == "unreachable":
            return "ssh: timeout" if "timeout" in detail else S.one_line(f"ssh: {detail or 'unreachable'}")[:80]
        if code == "hostkey":
            return "ssh: host key changed"
        return S.one_line(f"{code}: {detail}" if detail else code)[:80]
    age = now - float(snap["read_at"])
    if age > stale_s:
        return f"no reading for {int(age // 60)} min"
    return ""


def hosts_status(rows, now):
    """1.75 (21/10, home a tre colonne della web): una voce per host di cm-hosts diverso da local, dallo snapshot che
    il sondatore (`hosts poll`, cron) scrive al piu' ogni minuto: nessun ssh qui. {name, up, at, error, cpu, ram_used,
    ram_total, disk_free, disk_total, sessions}. cpu = load_pct/100 (su Windows il carico istantaneo dei processori,
    su POSIX il loadavg di un minuto sui thread), fra 0 e 1; ram e disco in byte; il disco e' quello della radice
    delle sessioni (D: su win), null con un aiutante di prima della 1.75. Host giu': error in chiaro, numeri null."""
    hm = _hosts_mod()
    stale = 2 * int(hm.S.get("poll_idle_s") or 600)
    out = []
    for name, h in hm.hosts().items():
        if name == "local" or not hm.confirmed(h) or h.get("kind") == "cloud":
            continue
        snap = hm.read_json(hm.snap_path(name), {}) or {}
        st = snap.get("status") or {}
        err = _host_error(snap, now, stale)
        sess = sorted({S.short_name(r.get("name") or "", prefixes()) for r in rows
                       if r.get("host") == name and r.get("status") != "dead" and r.get("name")})
        e = {"name": name, "up": not err, "at": int(snap["read_at"]) if snap.get("read_at") else None, "error": err or None,
             "cpu": None, "ram_used": None, "ram_total": None, "disk_free": None, "disk_total": None, "sessions": sess}
        if not err:
            if isinstance(st.get("load_pct"), (int, float)):
                e["cpu"] = round(min(1.0, max(0.0, st["load_pct"] / 100)), 2)
            tot = st.get("ram_total_b") or (round(st["ram_gb"] * GIB) if isinstance(st.get("ram_gb"), (int, float)) else None)
            free = st.get("ram_free_b") if st.get("ram_free_b") is not None else (round(st["ram_free_gb"] * GIB) if isinstance(st.get("ram_free_gb"), (int, float)) else None)
            if tot:
                e["ram_total"] = int(tot)
                e["ram_used"] = int(max(0, tot - free)) if free is not None else None
            d = st.get("disk") if isinstance(st.get("disk"), dict) else {}
            if d.get("total_b"):
                e["disk_free"], e["disk_total"] = int(d.get("free_b") or 0), int(d["total_b"])
        out.append(e)
    return out


PUBLISHED_MAX = 30
PUBLISHED_EVERY_S = 60   # le pubblicazioni si ricontano al piu' una volta al minuto, fuori dal percorso della push
PUBLISHED_FULL_S = 300   # 29/10: senza un ref git cambiato, al piu' ogni 5 minuti (i deploy dalle trascrizioni)
DEPLOY_CMD = re.compile(r"\bfirebase\b[^;&|\n]*\bdeploy\b")
DEPLOY_DONE = "Deploy complete!"


def _midnight(now):
    return dt.datetime.combine(dt.datetime.fromtimestamp(now).date(), dt.time()).timestamp()


def published_path():
    return rdir() / "published-today.json"


_PUB_REFS = [None]


def refs_print(dirs):
    """29/10: l'impronta dei ref di git (remoti, tag, packed-refs) dei repository di `dirs`, senza lanciare git: un push,
    un tag o un fetch cambiano la data di una di queste cartelle o file. Solo stat."""
    out, seen = [], set()
    for d in dirs:
        p = Path(d or "")
        for q in (p, *p.parents):
            g = q / ".git"
            if g.is_file():   # un worktree: i ref stanno nella cartella comune
                try:
                    gd = Path(g.read_text().split("gitdir:", 1)[1].strip())
                    g = (gd / (gd / "commondir").read_text().strip()).resolve() if (gd / "commondir").is_file() else gd
                except (OSError, IndexError):
                    break
            if g.is_dir():
                if str(g) not in seen:
                    seen.add(str(g))
                    for sub in ("refs/remotes", "refs/tags"):
                        for w, _, _ in os.walk(g / sub):
                            out.append(f"{w}:{_mtime(w)}")
                    out.append(f"{g}/packed-refs:{_mtime(g / 'packed-refs')}")
                break
    return ";".join(sorted(out))


def published_cached(now, rows=None):
    """1.75: published_today per /state, dalla copia su disco; se e' vecchia di un minuto (o di ieri) la ricalcola un
    processo staccato (`published-refresh`), uno alla volta. Una copia di ieri non vale: oggi, finche' il primo
    conteggio non c'e', la lista e' vuota. 29/10 (2,2 s di CPU a ricalcolo, uno al minuto): dopo il minuto si ricalcola
    solo se un ref git delle cartelle vive o usate oggi e' cambiato, altrimenti ogni PUBLISHED_FULL_S."""
    c = read_json(published_path(), {}) or {}
    today = c.get("day") == dt.datetime.fromtimestamp(now).strftime("%Y-%m-%d")
    items = (c.get("items") or []) if today else []
    age = now - float(c.get("at") or 0)
    refs = None
    if rows is not None and today and age >= PUBLISHED_EVERY_S:
        start = _midnight(now)
        refs = refs_print([str(r.get("cwd") or "") for r in rows if r.get("status") != "dead" and (not r.get("host") or r.get("host") == "local")]
                          + [x["path"] for x in _memo("inventory", inventory, ttl=120) if (x.get("last_used") or 0) >= start])
    # 29/10: l'impronta si salva anche al ricalcolo per scadenza, altrimenti al giro dopo sembrava sempre cambiata
    if age >= PUBLISHED_EVERY_S and (refs is None or refs != _PUB_REFS[0] or age >= PUBLISHED_FULL_S):
        lock = rdir() / "published-refresh.lock"
        try:
            fresh = lock.exists() and now - lock.stat().st_mtime < 300
            if not fresh:
                lock.touch()
                _PUB_REFS[0] = refs
                subprocess.Popen([sys.executable, str(HERE / "cm-relay.py"), "published-refresh"], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            pass
    return [dict(x) for x in items][:PUBLISHED_MAX]


def _git(repo, *args):
    try:
        p = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout if p.returncode == 0 else None


def _web_of(remote_url):
    """La pagina del repository per un remoto GitHub (ssh o https), altrimenti None: nessun link indovinato."""
    m = re.match(r"^(?:git@github\.com:|ssh://git@github\.com/|https://(?:[^@/]+@)?github\.com/)([\w.-]+/[\w.-]+?)(?:\.git)?/?$", str(remote_url or "").strip())
    return f"https://github.com/{m.group(1)}" if m else None


def git_published(repo, project, start, end):
    """I push (il reflog dei rami remoti: «update by push») e i tag della finestra (come i traguardi del rapporto della
    notte), un tag solo se il suo commit sta gia' su un ramo remoto. Un ramo spinto piu' volte conta una volta, l'ultima."""
    out = []
    webs = {}
    refs = _git(repo, "for-each-ref", "--format=%(refname)%09%(creatordate:unix)", "refs/remotes", "refs/tags") or ""
    for line in refs.splitlines():
        ref, _, t = line.partition("\t")
        if ref.startswith("refs/tags/"):
            tag = ref[len("refs/tags/"):]
            if t.isdigit() and start <= int(t) <= end and (_git(repo, "branch", "-r", "--contains", ref) or "").strip():
                remote = (_git(repo, "remote") or "origin").split()[:1] or ["origin"]
                web = webs.setdefault(remote[0], _web_of((_git(repo, "remote", "get-url", remote[0]) or "").strip()))
                out.append({"at": int(t), "kind": "release", "project": project, "text": re.sub(r"^v(?=\d)", "", tag),
                            "url": f"{web}/releases/tag/{tag}" if web else None})
            continue
        if ref.endswith("/HEAD") or not t.isdigit() or int(t) < start - 86400:
            continue
        last = 0
        for ln in (_git(repo, "reflog", "show", "--date=unix", "--format=%gd%x09%gs", ref) or "").splitlines():
            sel, _, subj = ln.partition("\t")
            m = re.search(r"\{(\d+)\}", sel)
            if m and start <= int(m.group(1)) <= end and "push" in subj:
                last = max(last, int(m.group(1)))
        if last:
            remote, _, branch = ref[len("refs/remotes/"):].partition("/")
            web = webs.setdefault(remote, _web_of((_git(repo, "remote", "get-url", remote) or "").strip()))
            out.append({"at": last, "kind": "push", "project": project, "text": f"{remote}/{branch}",
                        "url": f"{web}/tree/{branch}" if web else None})
    return out


def _deploy_text(cmd, result):
    m = re.search(r"--only[ =](\S+)", cmd)
    what = m.group(1).strip("'\"").replace(":", " ").replace(",", ", ") if m else "firebase"
    p = re.search(r"console\.firebase\.google\.com/project/([\w-]+)", result)
    if p and p.group(1) not in what:
        what = f"{what} {p.group(1)}"
    return what[:60]


def transcript_deploys(path, start, scan):
    """I `firebase deploy` lanciati da una sessione con Bash e finiti con «Deploy complete!» nel risultato: solo
    quelli, niente da indovinare (un deploy fallito, uno dentro uno script o un `npm run` non contano). `scan` e' il
    ricordo di questa trascrizione ({offset, pending, items}): si legge solo la parte nuova, fino all'ultimo a capo."""
    size = os.path.getsize(path)
    if size < int(scan.get("offset") or 0):
        scan.clear()
    off = int(scan.get("offset") or 0)
    pending, items = scan.setdefault("pending", {}), scan.setdefault("items", [])
    end = core.line_end(path, off, size)
    if end <= off:
        return items
    for raw in core.lines_of(path, max(0, off - 1), end):   # da off-1, il «\n» prima: la prima riga, saltata, e' vuota
        if not (b"deploy" in raw or (pending and b"tool_result" in raw)):
            continue
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        at = int(core._turn_epoch(d.get("timestamp")) or 0)
        content = (d.get("message") or {}).get("content")
        if at < start or d.get("isSidechain") or not isinstance(content, list):
            continue
        for b in content:
            if not isinstance(b, dict):
                continue
            if d.get("type") == "assistant" and b.get("type") == "tool_use" and b.get("name") == "Bash":
                cmd = str((b.get("input") or {}).get("command") or "")
                if DEPLOY_CMD.search(_load_tl().bare(cmd)):
                    pending[str(b.get("id"))] = [cmd, d.get("cwd") or ""]
            elif d.get("type") == "user" and b.get("type") == "tool_result" and str(b.get("tool_use_id")) in pending:
                cmd, cwd = pending.pop(str(b["tool_use_id"]))
                res = _load_tl()._result_text(b)
                if not b.get("is_error") and DEPLOY_DONE in res:
                    u = re.search(r"Hosting URL:\s*(https?://\S+)", res)
                    items.append({"at": at, "kind": "deploy", "cwd": cwd, "text": _deploy_text(cmd, res), "url": u.group(1) if u else None})
    scan["offset"] = end
    return items


_TL = []


def _load_tl():
    if not _TL:
        _TL.append(_load("cm-timeline"))
    return _TL[0]


def published_today(now=None):
    """1.75: [{at, kind: release|push|deploy, project, text, url}] dalla mezzanotte locale, la piu' recente per prima, al
    piu' PUBLISHED_MAX. Fonti, tutte con l'ora: i push e i tag di git nei repository delle sessioni vive di questa
    macchina e delle cartelle usate oggi; i deploy Firebase visti nelle trascrizioni toccate oggi (transcript_deploys).
    Le sessioni su un altro host restano fuori: i loro repository stanno la'. Il ricordo delle trascrizioni gia' lette
    e' in <relay.dir>/published-scan.json, ricominciato ogni giorno."""
    now = now or time.time()
    start = _midnight(now)
    day = dt.datetime.fromtimestamp(now).strftime("%Y-%m-%d")
    root = cm.expand(CFG["workspace"]["root"])
    live = [r for r in (_json_cmd("sessions", "--json", "--no-screen") or []) if not r.get("host") or r.get("host") == "local"]
    dirs = [str(r.get("cwd") or "") for r in live] + [p["path"] for p in inventory() if (p.get("last_used") or 0) >= start]
    repos = {}
    for d in dirs:
        if not d or d in repos.values() or not os.path.isdir(d):
            continue
        common = (_git(d, "rev-parse", "--path-format=absolute", "--git-common-dir") or "").strip()
        if common:
            top = str(Path(common).parent) if Path(common).name == ".git" else (_git(d, "rev-parse", "--show-toplevel") or d).strip()
            repos.setdefault(common, top)
    items = []
    for top in repos.values():
        items += git_published(top, S.project_of(top, root), start, now)
    scan_p = rdir() / "published-scan.json"
    scan = read_json(scan_p, {}) or {}
    if scan.get("day") != day:
        scan = {"day": day, "files": {}}
    files = scan.setdefault("files", {})
    for _, _, cwd, path in _load_tl().sessions_in(start, live=live):
        try:
            for x in transcript_deploys(path, start, files.setdefault(path, {})):
                items.append({"at": x["at"], "kind": "deploy", "project": S.project_of(x.get("cwd") or cwd, root), "text": x["text"], "url": x["url"]})
        except OSError:
            continue
    write_json(scan_p, scan)
    best = {}
    for x in items:
        k = (x["kind"], x["project"], x["text"])
        if x["at"] >= start and (k not in best or x["at"] > best[k]["at"]):
            best[k] = x
    out = sorted(best.values(), key=lambda x: (-x["at"], x["kind"], x["project"], x["text"]))[:PUBLISHED_MAX]
    return [{"at": x["at"], "kind": x["kind"], "project": x["project"], "text": x["text"], "url": x["url"]} for x in out]


def published_refresh():
    """Il processo staccato di published_cached: ricalcola e scrive la copia, poi toglie il lucchetto."""
    now = time.time()
    try:
        items = published_today(now)
        write_json(published_path(), {"day": dt.datetime.fromtimestamp(now).strftime("%Y-%m-%d"), "at": now, "items": items})
        return 0
    except Exception as e:   # noqa: BLE001 — un extra della home: mai un errore rumoroso
        log(f"published-refresh: {e}")
        old = read_json(published_path(), {}) or {}   # l'ora del tentativo: niente ricalcolo a ogni push dopo un errore
        write_json(published_path(), dict(old, at=now))
        return 1
    finally:
        (rdir() / "published-refresh.lock").unlink(missing_ok=True)


def collect_sources(now=None):
    now = now or time.time()
    # senza nome ne' tmux e' un processo claude fuori registro (un `claude -p`, il recap): non e' una sessione da polso
    # 19/11/2026 (supervisor-master-riconosciuta-19-11): tranne la master aperta con `claude` puro nella radice
    root_ = cm.expand(CFG["workspace"]["root"])
    live = [r for r in (sessions_rows() or []) if (r.get("tmux") or r.get("name")) or S.unnamed_master(r, root_)]
    with _LIVE_LOCK:   # 29/10: le letture della web app (transcript ogni ~10 s) usano le righe di questa push
        live_set(copy.deepcopy(live))
    reg = CFG.get("registry") or {}
    good = _memo("good", lambda: _json_cmd("registry", "--good", expect="{") or {}, ttl=300,
                 deps=[cm.expand(reg.get("good_file") or "~/.claude/sessions-good.json")])
    alive_names = {r.get("tmux") for r in live}
    # 30/09: una sessione chiusa con lo stesso nome corto di una viva (stessa cartella, l'altro account: «x» e
    # «pix-x») non entra — sul polso sarebbero due «x», e il nome del contratto portava alla tmux sbagliata
    alive_short = {S.short_name(r.get("tmux") or r.get("name") or "", prefixes()) for r in live}
    rows = list(live)
    for s in good.get("sessioni", []):
        if s.get("nome") and s["nome"] not in alive_names and os.path.isdir(s.get("cartella") or "") \
                and S.short_name(s["nome"], prefixes()) not in alive_short:
            rows.append({"tmux": s["nome"], "name": s["nome"], "status": "dead", "cwd": s.get("cartella", ""), "account": s.get("account", ""),
                         "waiting": False, "session_id": s.get("session_id") or "", "link": "", "attached": False,
                         "visto_ts": S.epoch(s.get("visto", "")) if s.get("visto") else 0})
    # 1.84 (24/10): una sessione chiusa dall'app esce dalla fotografia del registro (`close` → registry --closed), ma
    # resta nello stato come gone, con il suo salvataggio, per «Riprendi»
    listed = {r.get("tmux") for r in rows}
    for tm_, rec in closed_saved(now).items():
        if tm_ not in listed and os.path.isdir(rec.get("cwd") or "") and S.short_name(tm_, prefixes()) not in alive_short:
            rows.append({"tmux": tm_, "name": tm_, "status": "dead", "cwd": rec.get("cwd", ""), "account": rec.get("account", ""),
                         "waiting": False, "session_id": rec.get("session_id") or "", "link": "", "attached": False,
                         "visto_ts": int(rec.get("closed_at") or 0)})
    # 1.154 (19/11/2026, supervisor-master-riconosciuta-19-11): la master, comunque sia partita (sessions[].master)
    S.mark_master(rows, root_, core.master_name())
    # 16/10: mai due sessioni con lo stesso nome nello stato (l'app le indicizza per nome), prima delle chiavi qui sotto
    S.unique_names(rows, prefixes())
    ledger = core.ledger_rows()
    # 10/10: le sessioni su un altro host non hanno l'hook di qui: le loro righe dalla copia del transcript
    for r in rows:
        if r.get("host") and r.get("host") != "local":
            ledger += core.remote_events(r)
    aw = awaiting(ledger, rows)
    # 1.1: l'icona della scheda per ogni sessione viva (cm-color: registro stabile), per le sparite l'ultima nota
    _last = read_json(rdir() / "last-state.json", {})
    last_icons = {s_.get("name"): s_.get("icon") for s_ in (_last.get("full") or _last.get("state") or {}).get("sessions", []) if s_.get("icon")}
    # il primo avvistamento di una domanda senza evento waiting nel ledger: l'asked_at della push precedente
    last_asked = {n: (s_.get("question") or {}).get("asked_at") for n, s_ in last_sessions().items() if s_.get("question")}
    icons = {}
    questions, nexts, nexts_at, tools, notes = {}, {}, {}, {}, {}
    for r in rows:
        tm = r.get("tmux") or r.get("name") or ""
        if r.get("status") == "dead":
            ic = last_icons.get(S.short_name(r.get("name") or tm, prefixes()))
        else:
            ic = core.icon_of(tm)
        if ic:
            icons[tm] = ic
        # il flag dell'hook vale anche se `sessions --json` non l'ha ancora visto (stessa regola di cm-sessions)
        if r.get("status") != "dead" and not r.get("waiting") and waiting_info(r.get("session_id") or ""):
            r["waiting"] = True
        # 10/10: per una sessione su un altro host il recap sta nella cartella di qui da cui e' partita
        nx, nx_at = next_dated(r.get("local_dir") or r.get("cwd")) if (r.get("local_dir") or r.get("cwd")) else ("", None)
        if nx:
            nexts[tm] = nx
            if nx_at:
                nexts_at[tm] = nx_at
        if S.state_of(r) == "waiting" and r.get("host") and r.get("host") != "local":
            # 09/10: una sessione su un altro host non ha ne' schermo tmux ne' hook qui: la domanda dal suo transcript
            # (la copia che il sondatore porta qui quando la sessione si ferma)
            wi, inp = {}, {}
            pa = core.pending_ask(core.transcript_of(r))
            tool = "AskUserQuestion" if pa else ""
            text, opts = pa or ("", [])
        elif S.state_of(r) == "waiting":
            wi = waiting_info(r.get("session_id") or "")
            _FOOT.pop(tm, None)
            tool = str(wi.get("tool") or "")
            inp = wi.get("input") if isinstance(wi.get("input"), dict) else {}
            text, opts = question_of(tm, tool)
            # il dialogo si disegna un attimo dopo l'hook: si riprova, ma solo quando il payload dell'hook non
            # ha gia' la domanda (altrimenti si ripiega subito su quello e la push non aspetta nessuno)
            for _ in range(3):
                if opts or not tm or inp.get("options") or inp.get("question") or inp.get("command"):
                    break
                time.sleep(1)
                text, opts = question_of(tm, tool)
        if S.state_of(r) == "waiting":
            if not opts and inp.get("options"):
                # schermo non ancora disegnato (o sessione senza tmux): domanda e opzioni dal payload dell'hook
                text, opts = str(inp.get("question") or text or ""), [str(o) for o in inp["options"]]
            elif not text and inp.get("question"):
                text = str(inp["question"])
            if not text and not opts and not tool:
                # 14/09 (dall'app): attesa vista solo sullo schermo (waits_on_screen), senza file dell'hook e senza
                # nulla da estrarre → non e' una domanda: il polso mostrava «?» a «0 m». La sessione torna com'era
                # secondo il ledger (turno aperto = busy, altrimenti idle); mai «?» come testo.
                r["waiting"] = False
                r["status"] = turn_status(ledger, r.get("session_id") or "")
            else:
                asked = [S.epoch(x.get("ts")) for x in ledger if x.get("session_id") == r.get("session_id") and x.get("event") == "waiting"]
                first_seen = last_asked.get(S.short_name(r.get("name") or tm, prefixes()))
                detail = wi.get("input") if isinstance(wi.get("input"), (str, dict)) else ""
                questions[tm] = {"tool": tool, "text": text or f"{tool} {json.dumps(detail, ensure_ascii=False)[:200]}",
                                 "options": opts, "asked_at": asked[-1] if asked else int(first_seen or now),
                                 "detail": json.dumps(detail, ensure_ascii=False) if detail else "",
                                 # 1.53: etichetta → spiegazione, dal payload dell'hook (AskUserQuestion)
                                 "descriptions": {str(lb): str(ds) for lb, ds in zip(inp.get("options") or [], inp.get("descriptions") or []) if ds},
                                 **permission_body(tm, tool, inp)}
                # 26/11/2026 (supervisor-issue4-osservazioni-26-11): l'app offriva «Chat about this» e «Consenti sempre» anche a domande che
                # non li hanno (#4: «non ha la voce Chat about this» ×3, «no don't ask again option» ×2). allow_all:
                # un'opzione «don't ask again» c'e'; foot: le voci fisse in coda («type», «chat»), solo se lette dallo
                # schermo (senza, l'app fa come prima)
                if r.get("host") in (None, "", "local"):
                    permission_state(tm, questions[tm], (last_sessions().get(S.short_name(r.get("name") or tm, prefixes())) or {}).get("question"), now)
                questions[tm]["allow_all"] = any(ALLOW_ALL_RE.search(str(o)) for o in opts)
                if _FOOT.get(tm) is not None:
                    questions[tm]["foot"] = list(_FOOT[tm])
        if S.state_of(r) != "waiting" and (r.get("status") == "busy" or tm in aw):
            # anche le «awaiting» (prompt dal polso in corso): senza questo la card restava senza attivita'
            t, note = tool_of(r)
            if t:
                tools[tm] = t
            if note:
                notes[tm] = note
    # 1.11 (16/09): modello, effort e contesto di ogni sessione viva, letti dalla sua trascrizione
    runtime = {}
    for r in rows:
        if r.get("status") == "dead" or not r.get("session_id"):
            continue
        try:
            rt = core.session_runtime(r)
            # 1.14 (22/09): il ripiego dopo un messaggio segnalato, gia' letto da `sessions --json`
            rt["fallback"] = r.get("fallback") or None
            rt["permission_mode"] = core.permission_mode(r)   # 1.54
            rt["permission_bypass"] = core.permission_bypass(r, rt["permission_mode"])   # 1.69
            runtime[r.get("tmux") or r.get("name") or ""] = rt
        except Exception:   # noqa: BLE001 — un extra: mai bloccare la push
            pass
    inv = _memo("inventory", inventory, ttl=120)
    hu = heads_up_seen(rows, now)   # 1.99; 1.172: e le voci heads_up, prima di suggestions_list
    heads_up_suggest(rows, hu, now)
    dups = duplicates_of(rows)
    return {
        "subagents": subagents_of(rows),   # 1.158
        "handoffs_n": _memo("handoffs_n", handoffs_counts, ttl=60),   # 1.179
        "works_all_rev": _memo("works_all_rev", works_all_rev, ttl=600, deps=(*WORKS_DEPS, lambda: time.strftime("%F"))),   # 1.188
        "works_rev": _memo("works_rev", lambda: works_revs(rows), ttl=600, deps=(*WORKS_DEPS, lambda: tuple(sorted(str(r.get("tmux") or r.get("name")) for r in rows)))),   # 1.184
        "host": str(R.get("host") or socket.gethostname()),
        "root": cm.expand(CFG["workspace"]["root"]), "prefixes": prefixes(), "high_words": R.get("tier_high") or None,
        "account_kinds": S.kinds_of(CFG["accounts"], CFG.get("default_account") or ""),
        "state_max_kb": R.get("state_max_kb") or 8,
        "rows": rows, "ledger": ledger, "questions": questions,
        "quota": _memo("quota", lambda: _json_cmd("quota", "--json", expect="{") or {}, ttl=300, min_age=120, deps=_quota_files()),
        "projects": inv, "night": night_queue(), "night_report": night_report_latest(), "recap": recap_today(now), "ops": offered_ops(bool(dups)), "slash": slash_allowed(),
        "follow": followed(), "awaiting": aw, "next": nexts, "next_at": nexts_at, "tools": tools,
        "devices": read_json(devices_path(), {}), "seen": seen_cached(now), "activity": read_json(device_activity_path(), {}), "recurring": _load("cm-recurring").for_state(),
        "icons": icons, "colors": R.get("colors") or None, "tool_notes": notes, "runtime": runtime,
        "favicons": favicons_of(rows),   # 1.153
        "favorites": favorites_of(rows),   # 1.176
        "advice": advice_of(rows, now), "duplicates": dups, "approvals": approvals_list(), "pc_devices": pc_devices(), "vapid": webpush_key(), "notes": notes_summary(),   # 1.175, 1.196, 1.198
        "attention": attention_open(rows, ledger), "needs_you": needs_you_of(rows),
        "attention_dismissed": read_json(rdir() / "attention-dismissed.json", {}),   # 1.80: i turn_blocking chiusi dall'app
        "handoffs": handoffs_of(rows), "resolved": resolved_of(questions, rows, now), "project_parents": sorted({str(Path(x["path"]).parent) for x in inv}),
        "changes": changes_pills(rows, ledger, now),   # 1.72
        "hosts_status": hosts_status(rows, now), "published_today": published_cached(now, rows),   # 1.75
        "commitments": commitments_list(),   # 1.76
        "elicitations": elicitations_list(rows, now),   # 1.83
        "root_requests": root_requests_list(rows, now),   # 1.173
        "root_device": root_device(now),   # 1.189
        "suggestions": suggestions_list(now), "usage_today": usage_today(rows, now), "closed": closed_saved(now),   # 1.84
        "suggestions_7d": suggestions_7d_of(now),   # 1.164
        "closing": closing_of(rows),   # 1.120
        "close_failed": close_failed_of(rows, now),   # 1.169
        "system": system_status(rows, runtime),   # 1.90
        "plugins": plugins_summary(),   # 1.95
        "monitors": monitors_summary(),   # 1.132
        "home_order": home_order_read(),   # 1.97
        **decisions_summary(), "heads_up": hu,   # 1.99
        "prima_raccolta": raccolta_summary(),   # 1.100
        "seguiti": seguiti_summary(),   # 1.102
        "feedback": feedback_summary(),   # 1.105
        "results": results_summary(live),   # 1.106
        "tocca": tocca_summary(),   # 1.111
        "steps": steps_summary(),   # 1.162
        "exits": exits_summary(),   # 1.185
        "tocca_state": tocca_state(),   # 1.113
        # 1.12: le scelte valide per il polso, dalla config (tune.models / tune.efforts)
        "choices": {"models": [{"id": m["id"], "label": m.get("label") or m["id"]} for m in ((CFG.get("tune") or {}).get("models") or []) if m.get("id")],
                    "efforts": list((CFG.get("tune") or {}).get("efforts") or [])},
    }


# ------------------------------------------------------------------ 1.51: il comando dell'handoff per sessione
HANDOFF_FD = "/fable-director:handoff --here"
HANDOFF_SV = "/supervisor:handoff --here"


def handoffs_of(rows):
    """{tmux: comando o None}. Dalle impostazioni dell'account della sessione (enabledPlugins): fable-director
    abilitato → il suo handoff; altrimenti supervisor abilitato → il nostro; altrimenti None. Una sessione su un altro
    host: None, le sue impostazioni non si leggono da qui. Solo letture di file, una per account."""
    plugins = {}

    def enabled(account):
        if account not in plugins:
            accs = CFG.get("accounts") or {}
            acc = accs.get(account or "") or accs.get(CFG.get("default_account") or "") or {}
            p = Path(cm.expand(acc.get("config_dir") or "~/.claude")) / "settings.json"
            try:
                ep = json.loads(p.read_text()).get("enabledPlugins") or {}
            except (OSError, ValueError):
                ep = {}
            plugins[account] = {k.split("@", 1)[0] for k, v in ep.items() if v is True}
        return plugins[account]
    out = {}
    for r in rows:
        tm = r.get("tmux") or r.get("name") or ""
        if r.get("host") not in (None, "", "local"):
            out[tm] = None
            continue
        on = enabled(r.get("account") or "")
        out[tm] = HANDOFF_FD if "fable-director" in on else HANDOFF_SV if "supervisor" in on else None
    return out


# ------------------------------------------------------------------ 1.37: consiglio, doppioni, approvazioni
ADVICE_REASON_MAX = 200
DEPLOY_RE = re.compile(r"\b(prod|production|produzione|deploy|live)\b", re.I)


KPI = None


def _kpi():
    global KPI
    if KPI is None:
        KPI = _load("cm-kpi")
    return KPI


def kpi_op():
    """1.96 (29/10): op kpi, una lettura — i blocchi kpi_* dei numeri dell'app (cm-kpi.collect), dallo stato intero
    dell'ultima push, dalle sessioni vive, dal registro dei compiti e dalla storia dei suggerimenti. Non sta in /state:
    i turni di oggi da soli passano gli 8 KB."""
    now = time.time()
    full = (read_json(rdir() / "last-state.json", {}) or {}).get("full") or {}
    rows = live_rows()   # 29/10: le righe dell'ultima push, non una CLI a ogni apertura della vista
    pfx = prefixes()
    sessions = [(S.short_name(r.get("name") or r.get("tmux") or "?", pfx), core.transcript_of(r), r.get("status"))
                for r in rows if r.get("session_id") and (not r.get("host") or r.get("host") == "local")]
    con, commits = None, []
    try:
        tk = _load("cm-tasks")
        con = tk.connect(create=False)
        commits = tk.commitments(con, now) if con else []
    except Exception:   # noqa: BLE001 — il registro e' facoltativo
        con = None
    try:
        history = (_load("cm-suggest").load() or {}).get("history")
    except Exception:   # noqa: BLE001
        history = None
    try:
        return True, json.dumps(_kpi().collect(now, full, rows, sessions, rdir(), con, commits, history), ensure_ascii=False)
    finally:
        if con is not None:
            con.close()


def _handoffs():
    return _load("cm-handoffs")


def handoffs_op(tm):
    """1.179 (16/12/2026): op handoffs, una lettura — {at, session, items} di cm-handoffs.op per la sessione `tm` (il nome
    tmux): gli scambi con le altre sessioni degli ultimi 7 giorni, ciascuno con l'esito del turno che l'ha ricevuto."""
    if not tm:
        return False, M("relay.cmd_handoffs_no_session")
    return True, json.dumps(_handoffs().op(tm, ledger=core.ledger_rows(), prefixes=prefixes()), ensure_ascii=False)


def handoffs_counts():
    """1.179: {nome tmux: quanti scambi in 7 giorni} per sessions[].handoffs_n; {} se la lettura fallisce."""
    try:
        return _handoffs().counts()
    except Exception as e:   # noqa: BLE001 — un extra, mai la push persa
        log(f"handoffs: conteggio fallito ({e})")
        return {}


def works_op(session):
    """1.184 (27/12/2026, supervisor-lavori-per-aree-27-12): op works, una lettura: tutti i lavori della sessione per area, la fila e i
    file di ognuno. Anche di una sessione chiusa o di un altro host: contano il registro e l'indice delle consegne."""
    if not session:
        return False, M("relay.cmd_works_no_session")
    names = [session, tmux_of(session)]
    tk = _load("cm-tasks")
    con = tk.connect(create=False)
    try:
        return True, json.dumps(tk.works(con, names, max_bytes=TRANSCRIPT_MAX_BYTES, name=session), ensure_ascii=False)
    finally:
        if con is not None:
            con.close()


def works_revs(rows):
    """1.184: {nome tmux: works_rev} per sessions[].works_rev; {} se la lettura fallisce."""
    try:
        tk = _load("cm-tasks")
        con = tk.connect(create=False)
        try:
            out, index, signs = {}, tk._deliveries_index(), tk.works_signs(con)
            for r in rows:
                tm = r.get("tmux") or r.get("name") or ""
                rev = tk.works_rev(con, [tm, S.short_name(r.get("name") or tm, prefixes())], index, signs) if tm else None
                if rev:
                    out[tm] = rev
            return out
        finally:
            if con is not None:
                con.close()
    except Exception as e:   # noqa: BLE001 — un extra, mai la push persa
        log(f"works: segno non calcolato ({e})")
        return {}


def works_all_op():
    """1.188 (28/12/2026, supervisor-lavori-insieme-28-12): op works_all, una lettura: i lavori aperti e quelli chiusi oggi di ogni sessione."""
    tk = _load("cm-tasks")
    con = tk.connect(create=False)
    try:
        return True, json.dumps(tk.works_all(con, max_bytes=TRANSCRIPT_MAX_BYTES), ensure_ascii=False)
    finally:
        if con is not None:
            con.close()


def works_all_rev():
    """1.188: /state.works_all_rev, la `rev` della risposta; None se la lettura fallisce."""
    try:
        tk = _load("cm-tasks")
        con = tk.connect(create=False)
        try:
            return tk.works_all(con)["rev"]
        finally:
            if con is not None:
                con.close()
    except Exception as e:   # noqa: BLE001 — un extra, mai la push persa
        log(f"works_all: segno non calcolato ({e})")
        return None


def checks_sign():
    """1.188: quali controlli girano adesso (cm-tasks-works.check_mark), senza aprire il registro."""
    try:
        return tuple(sorted(os.listdir(Path(cm.expand(CFG["state_dir"])) / "task-checks")))
    except OSError:
        return ()


def results_sign():
    """L'indice delle consegne senza l'ora della scansione, che cambia ogni 30 s: quante, l'ultima, quante viste."""
    p = rdir() / "results.json"
    mt = _mtime(p)
    if _RESULTS_SIGN["mtime"] != mt:
        items = (read_json(p, {}) or {}).get("items") or {}
        _RESULTS_SIGN.update(mtime=mt, sign=(len(items), max((x.get("at") or 0 for x in items.values()), default=0),
                                             sum(x.get("seen_at") is not None for x in items.values()), hash(frozenset((k, x.get("key")) for k, x in items.items()))))
    return _RESULTS_SIGN["sign"]


_RESULTS_SIGN = {"mtime": None, "sign": None}
# da che cosa dipendono works e works_all: il registro, le consegne, i controlli che girano, la coda della notte
WORKS_DEPS = (tasks_version, results_sign, checks_sign, lambda: _mtime(Path(cm.expand(CFG["night"]["queue_file"]))))


def fd_runs_op():
    """1.178 (15/12/2026): op fd_runs, una lettura — {at, available, gate, runs} di cm-kpi.fd_runs. Non sta in /state."""
    return True, json.dumps(dict({"at": int(time.time())}, **_kpi().fd_runs()), ensure_ascii=False)


PL = None
_PL_LAST = (0.0, None)


def _plugins():
    global PL
    if PL is None:
        PL = _load("cm-plugins")
    return PL


def monitors_summary():
    """1.132 (09/11): {n, watch, at} dei Monitoraggi per /state; None senza monitoraggi o se la lettura fallisce."""
    try:
        return _load("cm-monitor").summary()
    except Exception as e:   # noqa: BLE001 — un'informazione in piu', mai la push persa
        log(f"monitors: lettura fallita ({e})")
        return None


def plugins_summary(fresh=False):
    """1.95 (29/10): il riassunto di plugin e skill per /state — quando si e' controllato e, per account, gli id con un
    aggiornamento. L'elenco intero e' l'op `plugins` (non sta negli 8 KB). Riletto al piu' ogni 5 minuti, o subito dopo
    un aggiornamento. None se la lettura fallisce."""
    global _PL_LAST
    if not fresh and _PL_LAST[1] is not None and time.time() - _PL_LAST[0] < 300:
        return _PL_LAST[1]
    try:
        sm = _plugins().summary(_plugins().collect())
    except Exception as e:   # noqa: BLE001 — un'informazione in piu', mai la push persa
        log(f"plugins: lettura fallita ({e})")
        return None
    _PL_LAST = (time.time(), sm)
    return sm


def plugins_check_due():
    """Il controllo dei marketplace e' scaduto (plugins.check_hours)? Solo la data del file: niente Python in piu'."""
    try:
        at = float(json.loads(_plugins().stamp_path().read_text()).get("at") or 0)
    except (OSError, ValueError):
        at = 0.0
    return time.time() - at >= float((CFG.get("plugins") or {}).get("check_hours", 6)) * 3600


def plugins_check_spawn(force=False):
    """`cm-plugins.py check` staccato e a bassa priorita'; poi una push."""
    sh = f"nice -n 19 {sys.executable} {HERE / 'cm-plugins.py'} check{' --force' if force else ''} >/dev/null 2>&1; " \
         f"{sys.executable} {Path(__file__).resolve()} push --async >/dev/null 2>&1"
    subprocess.Popen(["sh", "-c", sh], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


SY = None
_SYS_LAST = (0.0, None)   # (ora, blocco): una misura al minuto al massimo


def system_status(rows, runtime, fresh=False):
    """1.90 (28/10): il blocco `system` di /state — carico, memoria, consumatori raggruppati e consigli con un'azione
    (cm-system.py). Il modulo resta caricato nel demone: la CPU di un processo e' la differenza fra due push. None se la
    misura fallisce: un'informazione in piu', mai la push persa.
    1.91 (28/10): al massimo una misura ogni 55 s — dal vivo 18 raccolte in 10 minuti, 0,05-0,14 s di CPU ciascuna;
    le push ravvicinate riusano l'ultima. fresh=True (sys_kill, sys_unit_stop) misura sempre di nuovo."""
    global SY, _SYS_LAST
    if not fresh and _SYS_LAST[1] is not None and time.time() - _SYS_LAST[0] < 55:
        return _SYS_LAST[1]
    try:
        if SY is None:
            SY = _load("cm-system")
        st = SY.status(rows, {k: {"context": (v or {}).get("context")} for k, v in (runtime or {}).items()}, prefixes())
        _SYS_LAST = (time.time(), st)
        return st
    except Exception as e:   # noqa: BLE001
        log(f"system: misura fallita ({e})")
        return None


def advice_of(rows, now):
    """{tmux: advice} dalla statusline di fable-director (formato concordato il 05/10): il suo file per sessione
    <relay.advice_dir>/<session_id>.json, chiave "advice" = {model, effort, reason, switch_cost_tokens, at, source,
    when («now» | «next_task»), differs}. Vale se e' piu' recente di relay.advice_max_age_s e se modello ed effort
    sono fra le scelte del polso (tune.models, tune.efforts): un consiglio che l'op model non saprebbe applicare non
    si mostra. Senza file o senza chiave: null, mai un consiglio inventato."""
    d = Path(cm.expand(R.get("advice_dir") or "~/.claude/fable-director/sessions"))
    max_age = float(R.get("advice_max_age_s") or 21600)
    tune = CFG.get("tune") or {}
    # 07/10 (dall'app): fable-director scrive l'id base («claude-opus-5-5»), le scelte possono avere la finestra
    # («claude-opus-5-5[1m]»): si confronta l'id senza il suffisso «[…]», come Tune.sameModel nell'app
    base = lambda mid: str(mid or "").split("[")[0]  # noqa: E731
    models = {base(m.get("id")) for m in (tune.get("models") or [])}
    efforts = set(tune.get("efforts") or [])
    out = {}
    for r in rows:
        sid = str(r.get("session_id") or "")
        if r.get("status") == "dead" or not re.fullmatch(r"[A-Za-z0-9-]{1,80}", sid):
            continue
        snap = read_json(d / f"{sid}.json", None)
        a = snap.get("advice") if isinstance(snap, dict) else None
        if not isinstance(a, dict):
            continue
        try:
            at, cost = int(a.get("at") or 0), int(a.get("switch_cost_tokens") or 0)
        except (TypeError, ValueError):
            continue
        if now - at > max_age or base(a.get("model")) not in models or a.get("effort") not in efforts:
            continue
        out[r.get("tmux") or r.get("name") or ""] = {"model": a["model"], "effort": a["effort"],
                                                     "reason": S.one_line(str(a.get("reason") or ""))[:ADVICE_REASON_MAX],
                                                     "switch_cost_tokens": max(cost, 0), "at": at, "source": "fable-director",
                                                     "when": a.get("when") if a.get("when") in ("now", "next_task") else "next_task",
                                                     "differs": bool(a.get("differs"))}
    return out


def sessions_mod():
    """cm-sessions.py, quello del demone se c'e' gia' (sessions_rows), altrimenti caricato una volta."""
    if _SESS.get("mod") is None:
        _SESS.update(mod=_load("cm-sessions"))
    return _SESS["mod"]


def duplicates_of(rows):
    """{tmux: nome corto dell'originale} delle sessioni vive che sono un doppione (il «-2» del 05/10). 08/12/2026
    (supervisor-doppioni-08-12): la regola e' una sola, cm-sessions.duplicates: stessa conversazione (resta quella col
    nome giusto, poi l'attaccata, poi la prima) o «X-N» nella cartella di una «X» viva."""
    return {k: S.short_name(v, prefixes()) for k, v in sessions_mod().duplicates(rows or []).items()}


def approvals_list():
    """I compiti del registro in attesa di ok, con la richiesta di wait-ok: cosa esce e dove. deploy = la
    destinazione o la cosa nomina la produzione. 1.81 (23/10): `options`, le etichette di una scelta (wait-ok
    --options), solo quando ci sono: l'app mostra un tasto per opzione al posto di «Approva»."""
    out = []
    for t in _memo("awaiting_ok", lambda: _json_cmd("task", "list", "--state", "awaiting_ok", "--json") or [], deps=[tasks_version]):
        req = t.get("request") or {}
        what, where = str(req.get("what") or ""), str(req.get("where") or "")
        a = {"task": t.get("id"), "title": S.one_line(str(t.get("title") or ""))[:200], "what": what[:300], "where": where[:300],
             "deploy": bool(DEPLOY_RE.search(what + " " + where)), "requested_at": int(req.get("at") or 0) or None}
        opts = req.get("options")
        if isinstance(opts, list) and opts:
            a["options"] = [S.one_line(str(o))[:24] for o in opts[:4]]
        # 1.99 (ok informato): cosa non e' provato, se si torna indietro, il difetto collegato; solo quando ci sono
        a.update({k: S.one_line(str(req[k]))[:300] for k in ("untested", "undo", "undo_how") if req.get(k)})
        if isinstance(req.get("silence_until"), int):   # 1.159: silenzio assenso, la scadenza
            a["silence_until"] = req["silence_until"]
        if "silence_ok" in req:   # 1.160: la regola del registro, l'app non ne ha una sua
            a["silence_ok"] = req["silence_ok"] is True
        if isinstance(req.get("also"), list) and req["also"]:   # compito dal piano
            a["also"] = [{"task": str(x.get("task")), "short": str(x.get("short") or "")} for x in req["also"]]
        if isinstance(req.get("precedent"), dict):
            a["precedent"] = req["precedent"]
        adv = req.get("advice")   # 1.149 (16/11): il consiglio di chi chiede; solo le chiavi che dicono qualcosa (8 KB)
        if isinstance(adv, dict) and adv.get("text"):
            a["advice"] = {"text": S.one_line(str(adv["text"]))[:200]}
            if adv.get("option"):
                a["advice"]["option"] = S.one_line(str(adv["option"]))[:24]
            elif adv.get("approve") is not None:
                a["advice"]["approve"] = bool(adv["approve"])
        out.append(a)
    return sorted(out, key=lambda a: (a["requested_at"] or 0, a["task"] or ""))


def elicitations_list(rows, now):
    """1.83 (24/10): le domande aperte dei server MCP (cm-elicit.py, scritte dall'hook Elicitation), con il nome della
    sessione dello stato: dal session_id del registro, altrimenti il nome tmux scritto dall'hook. 1.200: una domanda rimasta nel
    terminale di una sessione che non c'e' piu' non si mostra."""
    el = elicit_mod()
    name = lambda r: S.short_name(r.get("name") or r.get("tmux") or "", prefixes())  # noqa: E731 — come build_session
    by_sid = {r.get("session_id"): name(r) for r in rows or [] if r.get("session_id")}
    by_tm = {r.get("tmux"): name(r) for r in rows or [] if r.get("tmux")}
    return [el.for_state(r, by_sid.get(r.get("session_id")) or by_tm.get(r.get("session")) or r.get("session") or None)
            for r in el.pending(cm.expand(CFG["state_dir"]), int(now))
            if r.get("where") != "terminal" or any(x.get("status") != "dead" and (x.get("session_id") == r.get("session_id") or x.get("tmux") == r.get("session")) for x in rows or [])]


def elicit_answer(cmd, arg):
    """1.83 (24/10): la risposta del telefono a una domanda di un server MCP — `arg` = l'id, `action` accept|decline|
    cancel, `content` i valori per chiave. Solo dai dispositivi accoppiati e dalla web app locale, come ogni op: il
    file di risposta porta origine «relay» e l'hook della sessione la passa al server. 1.200: con la domanda gia' nel
    terminale i valori si scrivono nel dialogo aperto."""
    el = elicit_mod()
    ok, key, kw = el.answer(cm.expand(CFG["state_dir"]), arg, cmd.get("action"), cmd.get("content"), cmd.get("by"), cmd.get("device"), int(time.time()),
                            write=lambda r, action, clean: el.fill(_load("cm-answer").Tmux(r.get("pane") or r.get("session")), r, action, clean))
    return ok, M("relay." + key, **kw)


_ROOT_MOD = []


def root_mod():
    """cm-root.py caricato una volta per processo: lo stato lo chiede a ogni push."""
    if not _ROOT_MOD:
        _ROOT_MOD.append(_load("cm-root"))
    return _ROOT_MOD[0]


def root_requests_list(rows, now):
    """1.173 (07/12): le richieste di `supervisor root` per /state.root (cm-root.py), con il nome della sessione dello
    stato. Rimette in piedi il seguito di una richiesta in esecuzione rimasta senza (il demone o il PC ripartiti)."""
    rt = root_mod()
    sd = cm.expand(CFG["state_dir"])
    recs = rt.pending(sd, int(now))
    rt.ensure_followers(sd, recs)
    name = lambda r: S.short_name(r.get("name") or r.get("tmux") or "", prefixes())  # noqa: E731 — come build_session
    # 08/12/2026 (supervisor-root-nome-08-12): solo le righe vive. Le sessioni chiuse del registro (status dead) possono
    # avere lo stesso session_id di una viva (il doppione «master-2» delle 16:36) e la scheda della master diceva «master-2».
    # Con piu' righe vive sulla stessa conversazione vale quella col nome tmux scritto nella richiesta
    live = [r for r in rows or [] if r.get("status") != "dead"]

    def who(rec):
        same = [r for r in live if rec.get("session_id") and r.get("session_id") == rec.get("session_id")]
        hit = (next((r for r in same if r.get("tmux") == rec.get("sessione")), None) or (same[0] if same else None)
               or next((r for r in live if r.get("tmux") and r.get("tmux") == rec.get("sessione")), None))
        return name(hit) if hit else rec.get("sessione")
    return [rt.for_state(r, who(r)) for r in recs]


def root_device(now):
    """1.189 (28/12/2026): {id, name, kind, since} del dispositivo che tiene la chiave di approva-root (cm-root.device), o
    None: non si sa, non e' piu' abbinato, il servizio non c'e'."""
    d = root_mod().device(cm.expand(CFG["state_dir"]), int(now))
    row = d and next((x for x in S.build_devices(read_json(devices_path(), {}), {}) if x["uid"] == d["uid"]), None)
    return {"id": row["uid"], "name": row["name"], "kind": row["kind"], "since": d["since"]} if row else None


def pc_devices():
    """1.175: gli uid dei dispositivi che sono finestre dell'app su questo PC (relay.pc_devices)."""
    v = R.get("pc_devices")
    return [str(u).strip() for u in v if isinstance(u, str) and u.strip()] if isinstance(v, list) else []


def _display_env():
    """L'ambiente per il browser: quello del demone, col display del desktop se gli manca (come cm_recover_display)."""
    env = dict(os.environ)
    if not (env.get("WAYLAND_DISPLAY") or env.get("DISPLAY")):
        rt = env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
        if os.path.exists(os.path.join(rt, "wayland-0")):
            env.update(XDG_RUNTIME_DIR=rt, WAYLAND_DISPLAY="wayland-0")
        if os.path.exists("/tmp/.X11-unix/X0"):
            env["DISPLAY"] = ":0"
    return env


def open_url(cmd, arg):
    """1.175 (09/12/2026, supervisor-link-pc-09-12; l'utente alle 10:44: «i link da supervisor non devono aprire con account
    chrome supervisor, ma con account mio»): op open_url, arg l'indirizzo. Sul PC l'app gira in un profilo di Chrome suo,
    e Chrome apre i link nel profilo della finestra; qui l'indirizzo va al browser predefinito della persona (xdg-open,
    relay.open_url_cmd). Solo da un dispositivo di relay.pc_devices (cmd.uid), solo http/https con un host, senza spazi,
    caratteri di controllo o credenziali, al massimo OPEN_URL_MAX: l'indirizzo e' l'unico argomento del comando, intatto,
    mai attraverso una shell. Il comando parte staccato."""
    uid = cmd.get("uid")
    if not isinstance(uid, str) or uid not in pc_devices():
        return False, M("relay.cmd_open_url_not_pc")
    url = arg if isinstance(arg, str) else ""
    try:
        u = urllib.parse.urlsplit(url)
        host, user, pw = u.hostname, u.username, u.password
    except ValueError:
        return False, M("relay.cmd_open_url_bad")
    if (not url or len(url) > OPEN_URL_MAX or any(c.isspace() or unicodedata.category(c)[0] == "C" for c in url)
            or u.scheme.lower() not in ("http", "https") or not url.lower().startswith(u.scheme.lower() + "://")
            or not host or user is not None or pw is not None):
        return False, M("relay.cmd_open_url_bad")
    line = str(R.get("open_url_cmd") or "") or ("open" if sys.platform == "darwin" else "xdg-open")
    argv = shlex.split(line) + [url]
    try:
        subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, env=_display_env())
    except OSError as e:
        return False, M("relay.cmd_open_url_failed", cmd=argv[0], err=str(e)[:120])
    log(f"open_url: {host} ({len(url)} caratteri)")
    return True, M("relay.cmd_open_url_done", host=host)


def show_path(cmd, arg):
    """1.197 (31/12/2026, supervisor-apri-percorso-31-12): op show_path, arg un percorso di questo PC: il gestore di file si apre
    col file selezionato (org.freedesktop.FileManager1, in cm-showpath). Solo da un dispositivo di relay.pc_devices o dall'API locale (il pannello di Plasma,
    senza uid; `_local` lo mette solo LocalApi, e dal bus si toglie): gli altri non devono sapere quali file esistono. Il testo dell'esito va nel log e nel registro, quindi non porta mai il percorso."""
    uid = cmd.get("uid")
    if cmd.get("_local") is not True and (not isinstance(uid, str) or uid not in pc_devices()):
        return False, M("relay.cmd_show_path_not_pc")
    if not _SP:
        _SP.append(_load("cm-showpath"))
    outcome, shown = _SP[0].show(arg, _display_env())
    return outcome in ("done", "folder_only"), M(f"relay.cmd_show_path_{outcome}"), ({"shown": shown} if shown else {})


def root_op(cmd, op, arg):
    """1.173: le op di `supervisor root` dall'app — root_approva (la firma, intatta, al servizio), root_rifiuta, e la
    registrazione del telefono (root_reg_info, root_registra, root_reg_stato) passata al servizio cosi' com'e'. Il
    relay non conosce chiavi e non decide niente: inoltra e riporta la risposta del servizio."""
    ok, key, kw, data = root_mod().relay_op(op, cmd, arg, cm.expand(CFG["state_dir"]), int(time.time()))
    return (ok, M(key, **kw), data) if data is not None else (ok, M(key, **kw))


# ------------------------------------------------------------------ 1.84 (24/10): suggerimenti, quota di oggi, chiusure
# in cm-relay-sessions.py (24/11/2026, supervisor-relay-256kb-24-11: ogni file del plugin sotto i 256 KiB della directory), eseguito qui nello stesso namespace
_PART_SESSIONS = HERE / "cm-relay-sessions.py"
exec(compile(_PART_SESSIONS.read_text(encoding="utf-8"), str(_PART_SESSIONS), "exec"))


# ------------------------------------------------------------------ push
def _cpu():
    """(CPU propria, CPU dei figli attesi) in secondi, per la riga di misura della push."""
    a, b = resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)
    return a.ru_utime + a.ru_stime, b.ru_utime + b.ru_stime


def _s(x):
    return f"{x:.1f}".replace(".", ",")


# 13/11/2026 (supervisor-push-falliti-13-11): su un Mac, dopo un riavvio, il demone avviato da cron non leggeva la
# cartella dei progetti sotto Desktop (macOS la nega ai processi di cron senza Accesso completo al disco): ogni push
# dava «[Errno 1] Operation not permitted», il worker riprovava ogni 30 s e la guardia ogni minuto, in silenzio. L'app
# e' rimasta ~20 ore sullo stato del giorno prima; `doctor` dava 0 FAIL e `relay status` «serve: VIVO».
# Le push fallite di fila si contano in <relay.dir>/push-fails.json: da quando, quante, l'ultimo errore, se questo
# processo legge la cartella dei progetti, le fallite dell'ultima ora. Alla PUSH_FAILS_TELL-esima la persona lo sa, una
# volta: un evento `relay_stale` all'app (non passa dalla raccolta, quindi parte anche cosi') e Telegram se c'e'. Alla
# prima push riuscita il conto torna a zero; l'ultimo errore resta, per `relay status`.
PUSH_FAILS_TELL = 3
TCC_FOLDERS = cm.TCC_FOLDERS


def is_macos():
    return sys.platform == "darwin" or os.environ.get("CM_FAKE_MACOS") == "1"


def projects_root():
    return os.path.realpath(cm.expand(CFG["workspace"]["root"]))


def tcc_folder(path=None):
    """Su macOS, la cartella protetta (Desktop, Documents, Downloads) sotto cui sta `path` (la cartella dei progetti), o ''."""
    return cm.tcc_folder(path or projects_root())


def root_unreadable():
    """L'errore con cui questo processo non legge la cartella dei progetti, o ''."""
    try:
        with os.scandir(projects_root()) as it:
            next(it, None)
        return ""
    except OSError as e:
        return str(e)


def push_fails_path():
    return rdir() / "push-fails.json"


def push_fails():
    d = read_json(push_fails_path(), {})
    return d if isinstance(d, dict) else {}


def push_fails_tell(d):
    """Dice all'app, una volta, che le push falliscono di fila (evento relay_stale). True se l'evento e' partito."""
    title = M("relay.push_fails_title", n=d["n"], since=_hm(d["since"]))
    body = M("relay.push_fails_body", error=d.get("error") or "?")
    if d.get("root_error") and tcc_folder():
        body += " " + M("relay.push_fails_tcc", folder=tcc_folder())
    body += " " + M("relay.push_fails_see")
    try:
        emit("relay_stale", title, body)
        return True
    except Exception as e:   # noqa: BLE001 — senza rete o senza chiave resta Telegram, e il prossimo tentativo
        log(f"push fallite: evento non mandato ({str(e)[:120]})")
        return False


def push_fails_alarm(d):
    """17/11 (supervisor-avvisi-telegram-17-11): l'allarme su Telegram, due righe col link all'app, solo per un guasto
    che dura da alarm_after_s. True se almeno una chat l'ha preso."""
    try:
        alarm = M("relay.alarm_push", n=d["n"], since=_hm(d["since"]), error=d.get("error") or "?") + "\n" + M("relay.alarm_push_do", link=app_link())
        return bool(_load("cm-bot").send(alarm, watch_quiet=False))
    except Exception as e:   # noqa: BLE001
        log(f"push fallite: avviso Telegram non mandato ({str(e)[:120]})")
        return False


def push_failed_note(e, origin, now=None):
    now = now or time.time()
    d = push_fails()
    if not d.get("n"):
        d.update(since=now, told=False, alarmed=False, n=0)
    d["n"] = int(d["n"]) + 1
    d.update(last_at=now, error=S.one_line(str(e))[:300], origin=str(origin or "?"), root_error=root_unreadable(), pid=os.getpid())
    d["recent"] = [t for t in (d.get("recent") or []) if isinstance(t, (int, float)) and now - t < 3600][-500:] + [now]
    d.pop("ok_at", None)
    write_json(push_fails_path(), d)
    if d["n"] >= PUSH_FAILS_TELL and not d.get("told"):
        d["told"] = push_fails_tell(d)
        write_json(push_fails_path(), d)
    # 17/11 (supervisor-avvisi-telegram-17-11): su Telegram solo se dura da alarm_after_s; prima si recupera da sola
    if d["n"] >= PUSH_FAILS_TELL and not d.get("alarmed") and now - float(d.get("since") or now) >= alarm_after_s():
        d["alarmed"] = push_fails_alarm(d)
        write_json(push_fails_path(), d)


def push_ok_note(now=None):
    if not push_fails_path().exists():
        return
    d = push_fails()
    if d.get("n"):
        log(f"push: ripartite dopo {d['n']} fallite di fila dalle {_hm(d.get('since') or 0)}")
        d.update(n=0, told=False, alarmed=False, ok_at=now or time.time())
        write_json(push_fails_path(), d)


def push(dry_run=False, now=None, origin="diretta", requested=None, stamp=None, light=False):
    """Una push. Il lock copre raccolta, eventi e PUT; FCM, avvisi e pulizie (m["post"]) girano dopo averlo lasciato
    (08/10, fase 1). `stamp`: la richiesta del ripiego senza demone; se dopo il lock push-request ha un timbro piu'
    nuovo, la push la fa chi l'ha scritto e questa esce senza raccogliere (None)."""
    if dry_run:
        return _push(True, now)
    try:
        st = _push_run(now, origin, requested, stamp, light)
    except Exception as e:   # noqa: BLE001 — 13/11: ogni push fallita si conta, poi l'errore torna a chi l'ha chiesta
        try:
            push_failed_note(e, origin)
        except Exception as e2:   # noqa: BLE001
            log(f"push fallite: conto non scritto ({str(e2)[:120]})")
        raise
    if st is not None:
        try:
            push_ok_note()
        except OSError:
            pass
    return st


def _push_run(now, origin, requested, stamp, light):
    # una push alla volta: due in parallelo leggono lo stesso «stato precedente» e scrivono due volte gli stessi
    # eventi (dal vivo 16:22 del 12/09: la domanda e' arrivata due volte sul bus)
    t0, cpu0 = time.time(), _cpu()
    m = {}
    lock = open(str(rdir() / "push.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        m["locked"] = time.time()
        if stamp is not None:
            try:
                if (rdir() / "push-request").read_text().strip() != stamp:
                    return None   # una richiesta piu' recente: la sua push copre anche questa
            except OSError:
                pass
        st = _light(m) if light else None
        if st is None:
            st = _push(False, now, m)
        else:
            origin = "battito"
    finally:
        try:
            fcntl.flock(lock, fcntl.LOCK_UN)
        finally:
            lock.close()
    if m.get("post"):
        m["post"]()
    # 07/10 (piano prestazioni, fase 0): una riga di misura per push, letta da `relay stats`
    end, cpu1 = time.time(), _cpu()
    wait = t0 - requested if requested else 0.0
    log(f"push: {len(st['sessions'])} sessioni, {m.get('events', 0)} eventi · origine {origin}"
        f"{' · uguale, non ripubblicato' if m.get('skipped') else ''} · attesa {_s(wait)} s"
        f" · lock {_s(m['locked'] - t0)} s · raccolta {_s(m['collected'] - m['locked'])} s"
        f" · pubblicazione {_s(m['published'] - m['collected'])} s · contorno {_s(end - m['published'])} s"
        f" · ts→put {_s(m['put_at'] - m['ts'])} s · cpu {_s(cpu1[0] - cpu0[0])}+{_s(cpu1[1] - cpu0[1])} s")
    if close_armed_path().is_file():   # 1.120: le chiusure armate dall'app, dopo ogni push (fuori dal lock delle push)
        try:
            close_tick()
        except Exception as e:   # noqa: BLE001 — una chiusura non deve far cadere la push
            log(f"chiusure armate FAILED: {str(e)[:200]}")
    return st


# 11/11 (supervisor-relay-peso-firebase-11-11: 12,3 GB scaricati in 11 giorni su 10 al mese): uno stato uguale a quello
# gia' su Firebase non si ripubblica prima di STATE_REPUBLISH_S. Ogni pubblicazione la scarica ogni dispositivo in ascolto
# (26 KB cifrati), e la web app a ogni stato rilegge anche gli ultimi 200 eventi (82 KB). Le app dicono «fermo» dopo
# 180 s senza pubblicazioni (STALE_AFTER_S). In locale (relay web) si scrive sempre: non costa.
# 21/12/2026 (issue #7, dal Mac di un collega: falso «stato fermo da 3 min»): con 150 s e una push al minuto, fra due
# pubblicazioni di uno stato uguale passavano 180-240 s, oltre STALE_S della guardia e STALE_AFTER_S delle app; la guardia
# forzava la push e mandava relay_stale. 100 s piu' un giro di push (60-70 s) restano sotto i 180.
STATE_REPUBLISH_S = 100
_STAMPS = ("ts", "published_at")


def _same_state(a, b):
    """Lo stesso stato a meno degli istanti di raccolta e pubblicazione."""
    if not isinstance(a, dict) or not isinstance(b, dict):
        return False
    return {k: v for k, v in a.items() if k not in _STAMPS} == {k: v for k, v in b.items() if k not in _STAMPS}


def _republish_due(prev_state, now=None):
    return (now or time.time()) - float((prev_state or {}).get("published_at") or 0) >= STATE_REPUBLISH_S


BEAT_FULL_IDLE_S = 300   # 08/10 (battito leggero): una raccolta completa almeno ogni 5 minuti a sessioni ferme,
BEAT_FULL_BUSY_S = 120   # ogni 2 se una lavora (la nota dello strumento in corso e il contesto cambiano senza hook)


_TASKS_DB = None
_SG = None


def sources_print():
    """L'impronta delle sorgenti dello stato che cambiano senza un hook che chieda la push: date e dimensioni di
    attese, registro delle sessioni, coda della notte, compiti, rapporti della notte, file del relay e suggerimenti
    (27/10: senza, un suggest clear restava sull'app fino alla push completa, e «Non ora» dava «unknown suggestion»;
    con gli id vivi anche uno scaduto esce subito). Il ledger no:
    cambia di continuo (ogni lettura della chat ci scrive una riga, 08/10: nessun battito leggero dal vivo), e ogni
    sua riga che cambia lo stato (start, prompt, waiting, stop, end, un comando che non e' una lettura) arriva con
    un hook o un comando che chiede gia' la push completa."""
    sd = Path(cm.expand(CFG["state_dir"]))
    reg = CFG.get("registry") or {}
    paths = [sd / "waiting", Path(cm.expand(reg.get("file") or "~/.claude/sessions.json")),
             Path(cm.expand(reg.get("good_file") or "~/.claude/sessions-good.json")),
             Path(cm.expand((CFG.get("night") or {}).get("queue_file") or "~/.claude/night-queue.jsonl")), night_report_dir(),
             rdir() / "follow.json", rdir() / "awaiting.json", rdir() / "devices.json"]
    # 11/11 (supervisor-installazione-semplice-11-11): le cartelle sessions/ degli account, dove Claude Code registra
    # ogni sessione viva: una sessione nata o finita senza che un hook abbia visto la sua voce cambia l'impronta
    paths += [Path(cm.expand(a.get("config_dir") or "~/.claude")) / "sessions" for a in (CFG.get("accounts") or {}).values()]
    global _SG
    try:   # 1.87 (27/10): i suggerimenti — il file per add, clear e i tasti, gli id vivi per quelli che scadono
        sg = _SG = _SG or _load("cm-suggest")   # 29/10: caricato una volta, non a ogni battito
        paths.append(sg.path())
        live_ids = ",".join(x["id"] for x in sg.for_state())
    except Exception:   # noqa: BLE001 — l'impronta non deve mai fermare il battito
        live_ids = "-"
    tv = tasks_version()
    out = []
    for p in paths:
        st = _mtime(p)
        out.append(f"{p.name}:" + (":".join(map(str, st)) if st else "-"))
    try:   # le attese: la cartella cambia data quando un file entra o esce, non quando cambia
        out += sorted(f"{e.name}:{e.stat().st_mtime_ns}" for e in os.scandir(sd / "waiting"))
    except OSError:
        pass
    out.append("tasks:" + str(tv))
    out.append("suggestions:" + live_ids)
    ex = exits_summary()   # 1.185: una run che finisce non passa da un hook; senza uscite in corso non aggiunge niente
    if ex:
        out.append("exits:" + etag_of(json.dumps(ex, sort_keys=True)))
    ck = checks_sign()   # 1.188: anche un controllo che parte non scrive nel registro
    if ck:
        out.append("checks:" + ",".join(ck))
    return ";".join(out)


def beat_path():
    return rdir() / "beat.json"


def _light(m):
    """08/10 (chiesto dal maintainer: 681 push del cron su 689 senza eventi, ~6,5 s di CPU ciascuna). Il battito del cron
    ripubblica lo stato gia' pronto, con il solo published_at nuovo, se le sorgenti non sono cambiate dall'ultima raccolta
    e quella raccolta e' abbastanza recente; altrimenti None e si fa la push completa. Dentro il lock della push."""
    b = read_json(beat_path(), {})
    last = read_json(rdir() / "last-state.json", {})
    state, full = last.get("state"), last.get("full")
    if not isinstance(state, dict) or not isinstance(full, dict) or not b.get("fp"):
        return None
    busy = any(s_.get("state") in ("busy", "waiting") for s_ in state.get("sessions") or [])
    if time.time() - float(b.get("full_at") or 0) > (BEAT_FULL_BUSY_S if busy else BEAT_FULL_IDLE_S) or sources_print() != b["fp"]:
        return None
    if heads_up_probe():   # 1.172: una nota arrivata dopo la fine del turno non aspetta la raccolta dei 5 minuti
        return None
    m["ts"] = float(state.get("ts") or time.time())
    m["collected"] = time.time()
    m["put_at"] = time.time()
    remote = not local_only() and _republish_due(state, m["put_at"])   # 11/11: niente ripubblicazione di uno stato uguale
    full["published_at"] = round(m["put_at"], 3)
    if remote or local_only():
        state["published_at"] = full["published_at"]
    else:
        m["skipped"] = True
    try:
        local_state_write(full)
    except OSError as ex:
        log(f"stato locale non scritto: {ex}")
    if remote:
        sealed = C.encrypt(state, key())
        rtdb("PUT", "state", sealed, {"print": "silent"})
        state_z(state, sealed, key())
        usage_add(state_pubs=1, state_bytes=len(json.dumps(sealed)))
        last["pub"] = state_pub(sealed, state)   # 1.148: l'impronta di cio' che e' su /state, per le sveglie
    elif m.get("skipped"):
        usage_add(state_skipped=1)
    m["published"] = time.time()
    m["events"] = 0
    pub_history_add(m["put_at"])
    last.update(state=state, full=full)
    write_json(rdir() / "last-state.json", last)
    return state


def _push(dry_run=False, now=None, m=None):
    m = {} if m is None else m
    now = now or time.time()
    m["ts"] = now
    fp = None if dry_run else sources_print()   # prima della raccolta: un cambiamento durante la raccolta non si perde
    src = collect_sources(now)
    # gli eventi si calcolano sullo stato INTERO; il taglio per la dimensione tocca solo cio' che si pubblica (23/09:
    # una sessione viva tolta da fit_state diventava «gone» e il polso diceva «Session closed»)
    full = S.build_state(src, now, fit=False)
    try:   # 1.151 (16/11, riall-1): le attese, fonte unica delle voci per te; state.attese e i conti dello stato da li'
        attese_view(full, now, src["rows"], write=not dry_run)
    except Exception as e:   # noqa: BLE001 — un extra: mai bloccare la push
        log(f"attese: non calcolate ({e})")
    if not dry_run:
        try:   # 1.96 (29/10): inizio e fine delle attese per la timeline e kpi_waits, da oggi in poi
            _kpi().record_waits(full, now, rdir())
        except Exception as e:   # noqa: BLE001
            log(f"kpi: attese non registrate ({e})")
    try:   # 1.177: sessions[].guest, il nome dell'ospite di una sessione di una cartella condivisa (cm-relay-guest)
        guest_mark(full, src["rows"])
    except Exception as e:   # noqa: BLE001 — un extra: mai bloccare la push
        log(f"guest mark: {e}")
    state = S.fit_state(copy.deepcopy(full), int(src.get("state_max_kb") or 8))
    names = {}
    for r in src["rows"]:   # le vive vengono prima: a parita' di nome corto vince la sessione viva
        names.setdefault(S.short_name(r.get("name") or r.get("tmux") or "?", src["prefixes"]), r.get("tmux") or r.get("name"))
    if dry_run:
        print(json.dumps(state, ensure_ascii=False, indent=1))
        return state
    last_p = rdir() / "last-state.json"
    last = read_json(last_p, {})
    events, seq = S.events_between(last.get("full") or last.get("state") or {}, full, now, int(last.get("seq") or 0) + 1,
                                   warn_pct=float((CFG.get("guard") or {}).get("warn_pct") or 95))
    # 1.43 (08/10): published_at, l'istante della pubblicazione (ts resta quello del campionamento); le app ci
    # calcolano la freschezza e, con published_at - ts, la lentezza del PC
    m["put_at"] = time.time()
    state["published_at"] = full["published_at"] = round(m["put_at"], 3)
    prev = last.get("state")
    if not events and not local_only() and _same_state(state, prev) and not _republish_due(prev, m["put_at"]):
        # 11/11: uguale a quello gia' su Firebase e pubblicato da meno di STATE_REPUBLISH_S: resta quello (col suo published_at)
        state["published_at"] = prev.get("published_at")
        m["skipped"] = True
    try:
        local_state_write(full)   # 06/10: in locale lo stato intero, senza i tagli degli 8 KB (non esce dalla macchina)
    except OSError as ex:
        log(f"stato locale non scritto: {ex}")
    k = None if local_only() else key()
    m["collected"] = time.time()
    pub = last.get("pub")   # 1.148: l'impronta dello stato su /state; uno stato non ripubblicato tiene la sua
    try:
        if k and not m.get("skipped"):
            sealed = C.encrypt(state, k)
            rtdb("PUT", "state", sealed, {"print": "silent"})
            state_z(state, sealed, k)
            usage_add(state_pubs=1, state_bytes=len(json.dumps(sealed)))
            pub = state_pub(sealed, state)
        elif k:
            usage_add(state_skipped=1)
        if events and k:
            rtdb("PATCH", "events", {e["key"]: C.encrypt(e, k) for e in events}, {"print": "silent"})
        local_events_add(events, now)   # anche senza eventi nuovi: toglie i vecchi
    except (urllib.error.URLError, OSError, ValueError) as ex:
        # il bus non prende: il polso non sta ricevendo. Si segna da quando, e se dura si passa da Telegram
        down = fallback_mark(now)
        log(f"push FAILED ({int(down)} s): {ex}")
        fallback_notice(events, down)
        raise
    m["published"] = time.time()
    m["events"] = len(events)
    pub_history_add(m["put_at"])
    write_json(last_p, dict({"state": state, "full": full, "seq": seq - 1, "pushed_at": now, "names": names}, **({"pub": pub} if pub else {})))
    write_json(beat_path(), {"fp": fp, "full_at": now})

    def post():
        # 08/10 (fase 1): fuori dal lock della push. Le pulizie una volta ogni PRUNE_EVERY_S, non a ogni push
        if prune_due(now):
            if not local_only():
                prune_events(now)
                prune_share(now)
                prune_share(now, "file")
            prune_local(now)
        try:
            note_tail_paths(src["rows"], full)   # 1.70: la API locale apre /api/tail/<id> da qui
        except Exception as ex:   # noqa: BLE001
            log(f"tail paths FAILED: {ex}")
        if local_only():
            return
        try:
            push_tails(src["rows"], full, now)
        except Exception as ex:   # noqa: BLE001 — la chat fresca e' un extra: mai far cadere la push
            log(f"tail FAILED: {ex}")
        try:
            attention_reminders(full, now)
        except Exception as ex:   # noqa: BLE001 — un promemoria in meno, mai una push in meno
            log(f"reminders FAILED: {ex}")
        try:   # 12/12/2026: lo stato filtrato di ogni ospite, col suo topic (cm-relay-guest)
            guest_push(full, src["rows"], now)
        except Exception as ex:   # noqa: BLE001
            log(f"guest push FAILED: {ex}")
        woken = True
        for e in events:
            try:
                # 1.62: «quiet» anche nella sveglia, cosi' l'app sa senza leggere l'evento che non deve suonare
                # 1.148: con l'etag e il published_at dello stato appena pubblicato, chi lo ha gia' non lo riscarica
                fcm_send({"kind": e["kind"], "session": e["session"], "ts": e["ts"], "key": e["key"], **({"quiet": "1"} if e.get("quiet") else {}),
                          **({"urgent": "1"} if e.get("urgent") else {}),   # 1.180
                          **fcm_pub(pub)})
            except (urllib.error.URLError, OSError, ValueError) as ex:
                woken = False
                log(f"fcm FAILED: {ex}")
        web_push(events)
        if events and not woken:
            # lo stato e' sul bus ma la sveglia non parte: l'orologio se ne accorge solo quando lo si guarda
            fallback_notice(events, fallback_mark(now))
        else:
            fallback_clear()
            unseen_notice(events, now)
    m["post"] = post
    return state


PRUNE_EVERY_S = 600

TAIL_N = 30                 # 1.59: le ultime voci della chat di ogni sessione viva, in /tail/<id>
TAIL_MAX_BYTES = 32000      # il JSON in chiaro di un nodo; oltre si tolgono le voci piu' vecchie (more = true)
TAIL_MIN_S = 10             # al piu' una scrittura ogni 10 s per sessione mentre lavora: il traffico resta basso
TAIL_WINDOW = 2 * 1024 * 1024


def tail_key(sid):
    """La chiave RTDB di una sessione: il suo id di sessions[] con i caratteri che RTDB non accetta cambiati in «_»."""
    return re.sub(r"[.#$\[\]/]", "_", str(sid))


def tail_body(name, sid, path, st, now):
    """Il corpo di /tail/<id> (1.59) e di GET /api/tail/<id> (1.70): {session, id, tx, at, entries, more}, le ultime
    TAIL_N voci della chat entro TAIL_MAX_BYTES. tx = dimensione e mtime della trascrizione."""
    entries = core.transcript_entries(path, max(0, st.st_size - TAIL_WINDOW), diff_cap=(DF.ENTRY_LINES, DF.ENTRY_BYTES))
    page, more = entries[-TAIL_N:], len(entries) > TAIL_N or st.st_size > TAIL_WINDOW
    page = [dict(e, diff=DF.redact_diff(e["diff"])) if e.get("diff") else e for e in page]   # 1.72: solo le voci che escono
    body = {"session": name, "id": sid, "tx": f"{st.st_size}-{st.st_mtime_ns}", "at": int(now), "entries": page, "more": bool(more)}
    while body["entries"] and len(json.dumps(body, ensure_ascii=False).encode()) > TAIL_MAX_BYTES:
        body["entries"] = body["entries"][1:]
        body["more"] = True
    return body


def note_tail_paths(rows, full):
    """1.70 (15/10, da supervisor-app: la web locale rileggeva la chat con l'op transcript, circa 6 s di PC ognuna): a
    ogni push, per ogni sessione viva con una trascrizione, {id: {session, path}} in local/tail-paths.json. La API
    locale risponde a GET /api/tail/<id> leggendo da qui, senza raccogliere le sessioni. Si riscrive solo se cambia."""
    by_tm = {r.get("tmux") or r.get("name"): r for r in rows if r.get("status") != "dead"}
    paths = {}
    for s_ in full.get("sessions") or []:
        if s_.get("state") == "gone":
            continue
        row = next((r for tm, r in by_tm.items() if r.get("session_id") == s_.get("id") or tm == s_.get("id")), None)
        path = core.transcript_of(row) if row else ""
        if path:
            paths[str(s_["id"])] = {"session": s_["name"], "path": str(path)}
    f = rdir() / "local" / "tail-paths.json"
    if read_json(f, None) != paths:
        f.parent.mkdir(parents=True, exist_ok=True)
        write_json(f, paths)


def push_tails(rows, full, now):
    """1.59 (14/10, il manutentore dal telefono: «quando cambio una chat vedo per qualche secondo il testo vecchio»): per ogni
    sessione viva le ultime TAIL_N voci della chat (lo stesso formato dell'op transcript) in /tail/<id>, cifrate come
    /state: {session, id, tx, at, entries, more}. Si riscrive solo quando la trascrizione e' cambiata (tx = dimensione
    e mtime del file) e al piu' ogni TAIL_MIN_S; una sessione ferma non costa niente. L'app apre la chat da qui e poi
    chiede le voci dopo l'ultima con `transcript n:after=<id>`, come prima. tail-seen.json = {chiave: [tx, epoch]}."""
    k = key()
    seen = read_json(rdir() / "tail-seen.json", {})
    by_tm = {r.get("tmux") or r.get("name"): r for r in rows if r.get("status") != "dead"}
    out, small, live = {}, {}, set()
    for s_ in full.get("sessions") or []:
        if s_.get("state") == "gone":
            continue
        row = next((r for tm, r in by_tm.items() if r.get("session_id") == s_.get("id") or tm == s_.get("id")), None)
        path = core.transcript_of(row) if row else ""
        if not path:
            continue
        kk = tail_key(s_["id"])
        live.add(kk)
        try:
            st = os.stat(path)
        except OSError:
            continue
        tx = f"{st.st_size}-{st.st_mtime_ns}"
        prev = seen.get(kk) or [None, 0]
        if prev[0] == tx or now - float(prev[1] or 0) < TAIL_MIN_S:
            continue
        body = tail_body(s_["name"], s_["id"], path, st, now)
        out[kk], small[kk] = C.encrypt(body, k), C.encrypt(body, k, z=True)
        seen[kk] = [tx, now]
    if out:
        rtdb("PATCH", "tail", out, {"print": "silent"})
        rtdb("PATCH", f"tail/{TAIL_Z}", small, {"print": "silent"})   # 1.195
    # le sessioni finite: via il loro nodo e il ricordo (una gone si riapre dalla trascrizione, come prima)
    gone = [x for x in seen if x not in live]
    if gone:
        rtdb("PATCH", "tail", {x: None for x in gone}, {"print": "silent"})
        rtdb("PATCH", f"tail/{TAIL_Z}", {x: None for x in gone}, {"print": "silent"})
        for x in gone:
            seen.pop(x, None)
    if out or gone:
        write_json(rdir() / "tail-seen.json", seen)


def prune_due(now):
    """Le pulizie di /events, /share, /file e della copia locale: al piu' una volta ogni PRUNE_EVERY_S (08/10, fase 1:
    prima a ogni push, con il lock in mano)."""
    p = rdir() / "prune-at"
    try:
        if now - p.stat().st_mtime < PRUNE_EVERY_S:
            return False
    except OSError:
        pass
    try:
        p.touch()
    except OSError:
        pass
    return True


PUB_HISTORY_N = 300


def pub_history_add(at):
    """Gli istanti delle ultime PUT di /state: con /seen danno l'eta' dello stato all'arrivo (fase 0, 07/10)."""
    p = rdir() / "pub-history.json"
    h = [x for x in read_json(p, []) if isinstance(x, (int, float))]
    write_json(p, (h + [round(at, 2)])[-PUB_HISTORY_N:])


def emit(kind, title, body, ref=None, account=None, now=None, session=None, extra=None):
    """1.18 (29/09): un evento che non nasce dal diff dello stato — il diario delle 20:00 (`recap`), il resoconto
    della notte (`night_report`), la ripresa della quota all'azzeramento (`quota`) — su /events con la sveglia FCM,
    come gli altri. `body` e' il testo di Telegram senza markup, tagliato a fine riga entro 4000 caratteri. Il seq
    viene da last-state.json sotto il lock delle push, cosi' la chiave non si scontra con gli eventi del diff."""
    now = int(now or time.time())
    k = None if local_only() else key()
    lock = open(str(rdir() / "push.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        last_p = rdir() / "last-state.json"
        last = read_json(last_p, {})
        seq = int(last.get("seq") or 0) + 1
        ev = {"key": f"{now}_{seq:03d}", "kind": kind, "session": session, "account": account, "ts": now,
              "title": S.one_line(title), "body": S.cut_lines(body, S.EVENT_BODY_MAX), "ref": ref}
        ev.update(S.preview_of(ev["title"], ev["body"]))   # 1.56: preview solo se c'era qualcosa da nascondere
        ev.update(extra or {})   # 1.58: i campi propri di un tipo (quota_limit: reset_at, window, other_account, actions)
        if k:
            rtdb("PATCH", "events", {ev["key"]: C.encrypt(ev, k)}, {"print": "silent"})
        local_events_add([ev], now)
        last["seq"] = seq
        write_json(last_p, last)
    finally:
        lock.close()
    try:
        if not k:
            raise OSError("local only")
        # 1.148: un evento che non nasce dal diff non cambia /state: la sveglia porta l'impronta di quello che c'e' gia'
        fcm_send({"kind": kind, "session": session, "ts": now, "key": ev["key"], **({"quiet": "1"} if ev.get("quiet") else {}),
                  **({"urgent": "1"} if ev.get("urgent") else {}),   # 1.193: una carta urgente
                  **fcm_attention(kind, ev), **fcm_pub(last.get("pub"))})
    except (urllib.error.URLError, OSError, ValueError) as ex:
        log(f"fcm FAILED ({kind}): {ex}")
    web_push([ev])
    log(f"evento {kind}: {ev['title']}")
    return ev


FCM_ATTENTION_KINDS = ("attention_reminder", "attention_closed")


def fcm_attention(kind, ev):
    """1.160 (23/11/2026): la sveglia di un promemoria e della sua chiusura porta ref e wid, cosi' il service worker della
    web (che non legge /events) toglie la notifica giusta; per gli altri eventi niente. 1.202: ai browser la chiusura non va
    piu' (cm-webpush, SILENT_KINDS); telefono e orologio tolgono la notifica in silenzio, come prima."""
    if kind not in FCM_ATTENTION_KINDS:
        return {}
    return {k: str(ev[k]) for k in ("ref", "wid") if ev.get(k)}


def prune_events(now):
    """Via gli eventi oltre relay.events_days (la chiave inizia con l'epoch)."""
    limit = now - float(R.get("events_days") or 7) * 86400
    try:
        keys = rtdb("GET", "events", None, {"shallow": "true"}) or {}
    except (urllib.error.URLError, OSError, ValueError):
        return
    old = {k: None for k in keys if str(k).split("_")[0].isdigit() and int(str(k).split("_")[0]) < limit}
    if old:
        try:
            rtdb("PATCH", "events", old, {"print": "silent"})
        except (urllib.error.URLError, OSError, ValueError):
            pass


def push_async(origin="cmd"):
    """Torna subito: scrive la richiesta con il suo istante e stacca un figlio che dorme relay.debounce_s e
    pusha solo se nel frattempo nessun'altra richiesta l'ha superato (piu' hook ravvicinati = una push).
    `origin` (hook, cron, web, cmd) finisce nella riga di misura della push."""
    push_request(origin)
    if serve_alive():
        return   # 08/10 (fase 1): la fa il worker del demone, nessun processo in fila
    stamp = f"{time.time():.6f}"
    (rdir() / "push-request").write_text(stamp)
    subprocess.Popen([sys.executable, str(HERE / "cm-relay.py"), "push", "--delayed", stamp, "--origin", origin], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def push_req_dir():
    d = rdir() / "push-req"
    d.mkdir(exist_ok=True)
    return d


def push_request(origin):
    """Una richiesta di push per il worker del demone: tocca <relay.dir>/push-req/<origine> (hook, cron, cmd, web).
    La data di modifica e' la richiesta; il cron la scrive con un `touch`, senza avviare Python."""
    try:
        (push_req_dir() / re.sub(r"[^a-z0-9_-]", "", origin.lower() or "x")[:20]).touch()
    except OSError:
        pass


PUSH_MAX_WAIT_S = 10
SELF_BEAT_ORIGIN = "beat"   # 11/11: il battito del demone stesso, come quello del cron (push leggera)
PUSH_RETRY_S = (5, 15, 30)


def push_wait(now, newest, first, since, debounce):
    """Se il worker aspetta ancora prima della push: debounce dall'ultima richiesta, mai oltre PUSH_MAX_WAIT_S dalla prima.
    02/12/2026 (sup-chiusure-rapide-02-12): una richiesta «close» (una sessione appena chiusa, o il «Chiudo» di un salvataggio)
    parte subito: l'app vede la chiusura 2 s prima."""
    if "close" in since:
        return False
    return now - newest < debounce and now - first < PUSH_MAX_WAIT_S


MALLOC_ARENA_MAX = 2
MALLOC_TRIM_THRESHOLD = 1024 * 1024
TRIM_EVERY_S = 60


def malloc_setup():
    """30/10 (relay a 1,5 GB dopo 17 ore, 1,28 GB in 33 arene di malloc da 35 MB): ogni richiesta della web app e' un
    thread con la sua arena e aspetta su EXEC_LOCK, cosi' sono tante insieme; l'op timeline legge finestre intere delle
    trascrizioni e la memoria liberata resta nell'arena, fino a 64 arene. Due bastano: i thread lavorano uno alla volta.
    Le soglie fisse perche' il primo blocco grande liberato le alzerebbe da sole (fino a 64 MB di cima tenuti per arena,
    che malloc_trim non restituisce fuori dall'arena principale)."""
    try:
        import ctypes
        libc = ctypes.CDLL("libc.so.6")
        libc.mallopt(-8, MALLOC_ARENA_MAX)   # M_ARENA_MAX
        libc.mallopt(-1, MALLOC_TRIM_THRESHOLD)   # M_TRIM_THRESHOLD
        libc.mallopt(-3, MALLOC_TRIM_THRESHOLD)   # M_MMAP_THRESHOLD
    except (OSError, AttributeError):
        pass   # non glibc (macOS, Windows): resta com'e'


class PushWorker(threading.Thread):
    """08/10 (piano prestazioni, fase 1): le push del demone, una alla volta. Una richiesta e' una data di modifica in
    push-req/; quelle arrivate durante una push diventano UNA push dopo (al piu' una in corso e una in attesa).
    Debounce relay.debounce_s dall'ultima richiesta, ma mai oltre PUSH_MAX_WAIT_S dalla prima; una push fallita si
    riprova (5, 15, 30 s) finche' passa, e intanto le richieste nuove restano in attesa, non perse."""

    def __init__(self):
        super().__init__(name="relay-push", daemon=True)
        self.stop = threading.Event()

    def pending(self, after=0.0):
        """(la richiesta piu' recente, la sua origine, le origini arrivate dopo `after`)."""
        newest, origin, since = 0.0, "", set()
        try:
            for e in os.scandir(push_req_dir()):
                t = e.stat().st_mtime
                if t > after:
                    since.add(e.name)
                if t > newest:
                    newest, origin = t, e.name
        except OSError:
            pass
        return newest, origin, since

    def run(self):
        handled, first, fails = 0.0, None, 0
        debounce = float(R.get("debounce_s") or 2)
        beat = max(5.0, float(R.get("heartbeat_s") or 60))
        trimmed = settled = time.monotonic()
        while not self.stop.wait(0.25):
            if time.monotonic() - settled >= SETTLE_EVERY_S:
                settled = time.monotonic()
                try:
                    settle_waiting()
                except Exception as e:   # noqa: BLE001 — un extra: il worker delle push non deve morire
                    log(f"settle_waiting FAILED: {str(e)[:200]}")
                try:
                    settle_elicit()
                except Exception as e:   # noqa: BLE001
                    log(f"settle_elicit FAILED: {str(e)[:200]}")
            if time.monotonic() - trimmed >= TRIM_EVERY_S:   # 30/10: la memoria liberata da push e letture torna al sistema
                _trim()
                trimmed = time.monotonic()
                riassunti_tick(time.time())   # 19/11: solo il demone, non ogni push (i test ne fanno migliaia)
                cerca_tick(time.time())   # 20/11: l'indice di `supervisor cerca`, al passo con nice
            # 11/11 (supervisor-installazione-semplice-11-11, il collega con la master «chiusa» ma aperta): senza il cron
            # il demone pubblicava solo quando un hook o un comando chiedeva; la push dell'avvio della master partiva prima
            # che la sessione fosse registrata e nessuno la rifaceva. Il demone batte da se' ogni heartbeat_s, come il cron:
            # con il cron acceso le due richieste si sommano in una
            if handled and time.time() - max(handled, self.pending(0.0)[0]) >= beat:
                push_request(SELF_BEAT_ORIGIN)
            newest, origin, since = self.pending(handled)
            if newest <= handled:
                continue
            now = time.time()
            first = first or now
            if push_wait(now, newest, first, since, debounce):
                continue
            start = time.time()
            try:
                # 08/10 (battito leggero): se nel frattempo ha chiesto solo il cron, la push prova prima a ripubblicare
                # lo stato gia' pronto
                push(origin=origin or "?", requested=min(first, newest), light=since <= {"cron", SELF_BEAT_ORIGIN})
            except Exception as e:   # noqa: BLE001 — il worker non deve morire: la richiesta resta, si riprova
                log(f"push (worker) FAILED: {str(e)[:200]}")
                self.stop.wait(PUSH_RETRY_S[min(fails, len(PUSH_RETRY_S) - 1)])
                fails += 1
                continue
            handled, first, fails = start, None, 0


def push_delayed(stamp, origin="?"):
    time.sleep(float(R.get("debounce_s") or 2))
    try:
        if (rdir() / "push-request").read_text().strip() != stamp:
            return 0   # una richiesta piu' recente pushera' lei
    except OSError:
        pass
    # il relay puo' essere stato spento durante l'attesa: chi spegne si aspetta che nessuno scriva piu'
    if not (cm.load(warn=False).get("relay") or {}).get("enabled"):
        log("push (delayed): relay spento durante l'attesa, niente scrittura")
        return 0
    if serve_alive():
        return 0   # il demone e' ripartito durante l'attesa: la richiesta e' gia' in push-req/, la fa lui
    try:
        push(origin=origin, requested=float(stamp), stamp=stamp)
    except (RelayError, urllib.error.URLError, OSError, ValueError) as e:
        log(f"push (delayed) FAILED: {e}")
        return 1
    return 0


# ------------------------------------------------------------------ pair
def devices_path():
    return rdir() / "devices.json"


def sweep_stale_pairs():
    """Toglie da /pair i codici di ieri: quelli scaduti e quelli rimasti con la sola conferma `ok`
    dopo un accoppiamento riuscito. Silenziosa: se la rete non c'e', il pairing parte lo stesso."""
    try:
        nodes = rtdb("GET", "pair")
    except (urllib.error.URLError, OSError, ValueError, RelayError):
        return
    if not isinstance(nodes, dict):
        return
    now = time.time()
    for code, node in nodes.items():
        if not isinstance(node, dict):
            continue
        exp = node.get("exp")
        stale = (isinstance(exp, (int, float)) and exp < now) or (set(node) <= {"ok"})
        if stale:
            try:
                rtdb("DELETE", f"pair/{code}")
                log(f"pair: spazzato il codice {code} (scaduto o gia' confermato)")
            except (urllib.error.URLError, OSError, ValueError, RelayError):
                pass


def firebase_app():
    """(dati dell'app Firebase, origine) per il QR, o (None, motivo): vedi cm-config.relay_firebase_app."""
    return cm.relay_firebase_app(CFG)


def qr_payload(pair_id, pub, host, exp, app, add=False):
    """Il documento del QR (contratto 1.15, tests/fixtures/relay/pair-qr.json): v, i (id del nodo /pair/<id>), c (pc_pub),
    h (host), e (exp) e f, i dati che l'app del telefono usa per entrare nel progetto Firebase: k chiave API, p id del
    progetto, a id dell'app Android, d URL del database (relay.firebase_url: il bus che il relay scrive), t topic FCM."""
    doc = {"v": 1, "i": pair_id, "c": pub, "h": host, "e": int(exp),
           "f": {"k": app["api_key"], "p": app["project_id"], "a": app["app_id"], "d": base_url(), "t": str(R.get("fcm_topic") or "watch")}}
    if add:
        doc["m"] = "add"   # 1.30: un dispositivo in piu' — la chiave del relay arriva cifrata nella conferma, non si deriva
    return doc


def qr_lines(text, margin=2):
    """Il QR di `text` come righe di testo per il terminale: mezzi blocchi (due moduli per carattere, uno sopra e uno
    sotto), margine di `margin` moduli chiari (2: le fotocamere dei telefoni lo leggono e il QR resta stretto sul
    terminale), correzione L senza rialzo automatico (R3, 25/09: col payload reale, 349 byte, la M dava versione 14
    e 73 moduli, la L da' versione 12 e 65; il contratto non fissa il livello). I moduli chiari sono blocchi pieni e quelli scuri spazi, come `qrencode -t UTF8`: su un terminale
    scuro il QR viene nero su bianco, che e' come lo legge una fotocamera. Generatore: qrcodegen (Project Nayuki,
    MIT, scripts/qrcodegen.py), nessuna dipendenza nuova."""
    Q = _load("qrcodegen")
    qr = Q.QrCode.encode_segments(Q.QrSegment.make_segments(text), Q.QrCode.Ecc.LOW, boostecl=False)
    n = qr.get_size()

    def dark(x, y):
        return 0 <= x < n and 0 <= y < n and qr.get_module(x, y)

    lines = []
    for y in range(-margin, n + margin, 2):
        row = []
        for x in range(-margin, n + margin):
            top, bottom = dark(x, y), dark(x, y + 1)
            row.append(" " if top and bottom else "\u2584" if top else "\u2580" if bottom else "\u2588")
        lines.append("".join(row))
    return lines


def pair_accept(priv, node, w, host):
    """La risposta in /pair/<node>/watch: {watch_pub, uid, name, check} e, dal telefono (1.15), `uids` (fino a 4) e
    `names` (uid → nome). Se `check` e' HMAC della chiave concordata sulla stringa del nodo (il codice, o l'id del
    QR), torna (chiave, conferma `ok`, dispositivi {uid: {name, paired_at}}); altrimenti None. Senza `uids` un
    solo dispositivo, come prima."""
    import hmac as _hmac
    try:
        k = C.shared_key(priv, str(w["watch_pub"]))
    except Exception as e:   # noqa: BLE001 — chiave pubblica malformata
        log(f"pair: watch_pub non valida ({e})"); return None
    if not _hmac.compare_digest(C.check_code(k, node), str(w.get("check") or "")):
        return None
    uid, name = str(w["uid"]), str(w.get("name") or "watch")
    uids = [str(u) for u in (w.get("uids") if isinstance(w.get("uids"), list) else []) if isinstance(u, str) and u.strip()]
    uids = list(dict.fromkeys([uid] + uids))   # il mittente sempre, senza doppioni, nell'ordine dato
    if len(uids) > 4:
        log(f"pair: {len(uids)} uid, tengo i primi 4"); uids = uids[:4]
    names = w.get("names") if isinstance(w.get("names"), dict) else {}
    now = int(time.time())
    # 1.32: il tipo lo dice il dispositivo (kind per se', kinds = uid → kind per quelli che porta con se')
    kinds = w.get("kinds") if isinstance(w.get("kinds"), dict) else {}
    devices = {}
    for u in uids:
        dk = w.get("kind") if u == uid else kinds.get(u)   # non `k`: e' la chiave concordata
        devices[u] = dict({"name": str(names.get(u) or (name if u == uid else "watch")), "paired_at": now},
                          **({"kind": dk} if dk in S.DEVICE_KINDS else {}))
    return k, {"host": host, "check": C.check_code(k, node + ":pc")}, devices


def add_ok(ok, k_pair, relay_key):
    """1.30 (04/10, chiesto dalla sessione dell'app per il tablet): la conferma di un pairing `--add` porta la chiave
    del relay che c'e' gia', cifrata (AES-GCM, la stessa busta {v, enc} di /state) con la chiave concordata del giro
    (HKDF di X25519, come `check`). In chiaro dentro la busta: {"key": "<64 cifre hex>"}."""
    return dict(ok, key=C.encrypt({"key": relay_key.hex()}, k_pair))


PAIR_MAX_DEVICES = 8   # 1.39 (05/10): erano 4; telefono, orologio, tablet e Chromebook li riempivano, e i browser restavano fuori
ADB_TIMEOUT_S = 8


def pair_link(line):
    """1.32: l'invito come link dell'app — cmwatch://pair?q=<base64url della riga di --text, senza padding>."""
    import base64 as _b64
    return "cmwatch://pair?q=" + _b64.urlsafe_b64encode(line.encode()).rstrip(b"=").decode()


WEB_APP_URL = "https://supervisor.francescosorrentino.com"


def web_pair_link(line):
    """13/10 (chiesto dal maintainer): lo stesso invito per la web app — <relay.web_app_url>/#pair=<base64url della riga
    di --text, senza padding>, che parseInvite della web app legge. relay.web_app_url = "" lo spegne."""
    import base64 as _b64
    origin = str(R.get("web_app_url", WEB_APP_URL) or "").rstrip("/")
    return origin + "/#pair=" + _b64.urlsafe_b64encode(line.encode()).rstrip(b"=").decode() if origin else ""


def open_on_android(line):
    """1.32 (04/10, zero tocchi sul Chromebook, scelto dal maintainer): se un adb vede l'Android della stessa macchina
    (ARC, relay.adb_serial = emulator-5554) apre l'invito nell'app con `am start`; l'app chiede comunque conferma.
    Timeout brevi: l'adb shell dell'ARC a volte si blocca e si sblocca solo con `adb reconnect`, che si prova una
    volta. relay.adb = il binario (default /usr/bin/adb, poi quello nel PATH: quello dell'SDK in ~/android-sdk e' di
    un'altra architettura). Torna (aperto, motivo)."""
    adb = str(R.get("adb") or "") or ("/usr/bin/adb" if os.path.exists("/usr/bin/adb") else (shutil.which("adb") or ""))
    serial = str(R.get("adb_serial") or "emulator-5554")
    pkg = str(R.get("app_package") or "")
    if not adb or not pkg:
        return False, "no adb" if not adb else "no relay.app_package"

    def run(*a, t=ADB_TIMEOUT_S):
        try:
            p = subprocess.run([adb, "-s", serial, *a], capture_output=True, text=True, timeout=t, stdin=subprocess.DEVNULL)
            return p.returncode, (p.stdout + p.stderr).strip()
        except (OSError, subprocess.TimeoutExpired) as e:
            return -1, e.__class__.__name__
    rc, out = run("get-state", t=4)
    if rc != 0 or out != "device":
        return False, f"{serial}: {out or rc}"
    cmd = ("shell", "am", "start", "-W", "-a", "android.intent.action.VIEW", "-d", f"'{pair_link(line)}'", pkg)
    for attempt in (1, 2):
        rc, out = run(*cmd)
        if rc == 0 and "Error" not in out:
            return True, serial
        if attempt == 1:
            run("reconnect", t=5)
    return False, (out.splitlines() or [str(rc)])[-1][:120]


def osc52(text):
    """1.32, ripiego: la riga negli appunti del sistema con la sequenza OSC 52, che il Terminale di ChromeOS (e quasi
    tutti i terminali) passa agli appunti condivisi con Android; in Crostini non ci sono wl-copy ne' xclip. Solo se
    l'uscita e' un terminale; dentro tmux la sequenza va incapsulata."""
    import base64 as _b64
    if not sys.stdout.isatty():
        return False
    seq = f"\033]52;c;{_b64.b64encode(text.encode()).decode()}\a"
    if os.environ.get("TMUX"):
        seq = "\033Ptmux;" + seq.replace("\033", "\033\033") + "\033\\"
    sys.stdout.write(seq)
    sys.stdout.flush()
    return True
PAIR_INVITE_TTL_S = 300


def unpair(arg):
    """1.39 (05/10, chiesto dall'app: «Scollega questo browser»): un dispositivo fuori da /allowed, da devices.json e
    da /seen. Il database lo legge solo chi e' in /allowed, quindi da quel momento non legge piu' niente; la chiave
    resta agli altri. Mai l'ultimo: senza dispositivi il relay non lo comanda piu' nessuno."""
    uid = str(arg or "").strip()
    devs = read_json(devices_path(), {})
    try:
        allowed = rtdb("GET", "allowed") or {}
    except (urllib.error.URLError, OSError, ValueError):
        allowed = {}
    known = set(devs) | set(allowed)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", uid) or uid not in known:
        return False, M("relay.cmd_unpair_unknown", uid=uid or "?")
    if len(known) <= 1:
        return False, M("relay.cmd_unpair_last")
    rtdb("DELETE", f"allowed/{uid}")
    rtdb("DELETE", f"seen/{uid}")
    rtdb("DELETE", f"push/{uid}")   # 1.196
    _WP_SUBS["at"] = 0.0
    name = str((devs.get(uid) or {}).get("name") or uid)
    devs.pop(uid, None)
    write_json(devices_path(), devs)
    log(f"unpair: {name} (uid {uid}) tolto, ne restano {len(known) - 1}")
    return True, M("relay.cmd_unpaired", name=name)


def pair_add_invite():
    """1.31 (04/10, dal telefono, chiesto dal maintainer): un dispositivo in piu' senza stare al PC. Il telefono (gia'
    accoppiato: il comando arriva cifrato con la chiave) chiede l'invito; il relay lancia da solo `relay pair --add
    --text` in un processo a parte e risponde con il QR e il codice, che il telefono mostra al tablet. Il resto e' la
    1.30: stessa stretta di mano, chiave consegnata cifrata nella conferma, /allowed come unione. Solo il relay scrive
    /allowed e consegna la chiave. text = JSON {qr, code, exp}; qr = il documento del QR (con m «add») o null senza i
    dati dell'app Firebase. Rifiuti: un pairing gia' aperto, nessuna chiave salvata, gia' PAIR_MAX_DEVICES dispositivi."""
    if not C.load_key(rdir()):
        return False, M("relay.pair_add_no_key")
    try:
        before = set(read_json(devices_path(), {})) | set(rtdb("GET", "allowed") or {})
    except (urllib.error.URLError, OSError, ValueError):
        before = set(read_json(devices_path(), {}))
    if len(before) >= PAIR_MAX_DEVICES:
        return False, M("relay.cmd_pair_add_full", max=PAIR_MAX_DEVICES)
    lock = rdir() / "pair-invite.pid"
    try:
        old = int(lock.read_text().strip())
        os.kill(old, 0)
        return False, M("relay.cmd_pair_add_busy")
    except (OSError, ValueError):
        pass
    out = rdir() / "pair-invite.out"
    with open(out, "w") as f:
        p = subprocess.Popen([sys.executable, str(HERE / "cm-relay.py"), "pair", "--add", "--text", "--timeout", str(PAIR_INVITE_TTL_S)],
                             stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
    lock.write_text(str(p.pid))
    deadline = time.time() + 20
    qr, code = None, None
    while time.time() < deadline and p.poll() is None:
        for ln in out.read_text().splitlines():
            if ln.startswith("{") and qr is None:
                try:
                    qr = json.loads(ln)
                except ValueError:
                    pass
            m = re.search(r"\b(\d{6})\b", ln) if not ln.startswith("{") else None
            if m:
                code = m.group(1)
        if code:
            break
        time.sleep(0.3)
    if not code:
        rc = p.poll()
        tail = (out.read_text().strip().splitlines() or ["?"])[-1]
        if rc is None:
            p.terminate()
        return False, M("relay.cmd_pair_add_failed", why=tail[:160])
    log(f"pair_add: invito aperto dal telefono, pid {p.pid}, codice {code}")
    exp = int(qr["e"]) if isinstance(qr, dict) and qr.get("e") else int(time.time() + PAIR_INVITE_TTL_S)
    return True, json.dumps({"qr": qr, "code": code, "exp": exp}, ensure_ascii=False)


def pair(timeout=None, text=False, add=False, web=False):
    """Codice a 6 cifre e QR sullo schermo (1.15): lo stesso {pc_pub, host, exp} in /pair/<code> (l'orologio, con il
    codice) e in /pair/<id> (il telefono, che legge il QR); il relay interroga tutti e due, vince la prima risposta
    valida in /pair/<…>/watch e l'altro nodo si cancella; scadenza e tentativi sono in comune. La chiave e'
    HKDF(X25519); `check` (HMAC della chiave sulla stringa del nodo) prova che l'altra parte ha derivato la stessa
    chiave. /allowed = {uid: true} per ogni uid accettato (il pairing nuovo revoca i vecchi, la chiave e' una sola),
    devices.json sul PC. Senza i dati dell'app Firebase il QR non compare, lo dice, e il codice funziona. `text`
    stampa il JSON del QR su una riga invece di disegnarlo. Esce 0 ok, 2 dopo relay.pair_attempts check sbagliati,
    3 allo scadere di relay.pair_ttl_s.
    1.30 `add`: un dispositivo IN PIU' (il tablet accanto a telefono e orologio). Nodi e QR portano il segno
    `mode`/`m` = «add»; la stretta di mano e il `check` sono gli stessi, ma la chiave del relay resta quella di oggi e
    arriva al dispositivo nuovo cifrata nella conferma (`add_ok`); /allowed e devices.json sono l'unione con i
    dispositivi di prima (al massimo 4: oltre, la conferma e' {"error": "full"} ed esce 4); eventi e risultati
    restano. Senza una chiave salvata non parte (esce 2): non c'e' niente a cui aggiungersi."""
    import base64 as _b64
    import secrets as _secrets
    relay_key = C.load_key(rdir()) if add else None
    if add and not relay_key:
        print(M("relay.pair_add_no_key")); return 2
    ttl = float(timeout or R.get("pair_ttl_s") or 300)
    max_attempts = int(R.get("pair_attempts") or 5)
    code = f"{_secrets.randbelow(10 ** 6):06d}"
    pair_id = _b64.urlsafe_b64encode(_secrets.token_bytes(16)).rstrip(b"=").decode()   # 22 caratteri, validi come chiave RTDB
    nodes = [code, pair_id]
    sweep_stale_pairs()
    paired = False
    priv, pub = C.pair_keys()
    exp = int(time.time() + ttl)
    host = str(R.get("host") or socket.gethostname())
    app, why = firebase_app()
    for node in nodes:
        rtdb("PUT", f"pair/{node}", dict({"pc_pub": pub, "host": host, "exp": exp}, **({"mode": "add"} if add else {})), {"print": "silent"})
    if app:
        line = json.dumps(qr_payload(pair_id, pub, host, exp, app, add), ensure_ascii=False, separators=(",", ":"))
        # 12/11 (supervisor-note-mac-iphone-12-11): la fotocamera dell'iPhone non apre un QR col JSON; --web disegna il
        # link /#pair= della web app, che la fotocamera apre in Safari
        link_qr = web_pair_link(line) if web else ""
        if web and not link_qr:
            print(M("relay.pair_web_off"))
        if text:
            print(line)
        else:
            rows = qr_lines(link_qr or line)
            try:
                cols = os.get_terminal_size().columns
            except OSError:
                cols = 0
            if cols and cols < len(rows[0]):
                print(M("relay.pair_qr_narrow", cols=cols, need=len(rows[0])))
            if web_pair_link(line):
                print(M("relay.pair_ios_home"))
            print(M("relay.pair_scan_web") if link_qr else M("relay.pair_scan"))
            print("\n".join(rows))
            if web_pair_link(line) and not link_qr:
                print(M("relay.pair_iphone_hint"))
    else:
        print(M("relay.pair_no_qr", why=M(why, path=cm.expand(R.get("google_services") or ""), package=R.get("app_package") or "")))
    if add:
        # 1.32: il codice a 6 cifre serve solo all'orologio; con --add si dice cosa fare nell'app
        print(M("relay.pair_code_add", code=code, min=max(1, int(round(ttl / 60)))))
        if app:
            opened, why_not = open_on_android(line)
            if opened:
                print(M("relay.pair_opened_android", serial=why_not))
            elif osc52(line):
                print(M("relay.pair_clipboard", why=why_not))
            log(f"pair --add: invito {'aperto su ' + why_not if opened else 'non aperto (' + why_not + ')'}")
    else:
        print(M("relay.pair_code", code=code))
    if app and web_pair_link(line):
        print(M("relay.pair_web_link", link=web_pair_link(line), min=max(1, int(round(ttl / 60)))))
    sys.stdout.flush()
    log(f"pair: codice {code}, id {pair_id}, scade {exp}" + ("" if app else f", senza QR ({why})"))
    attempts = 0
    try:
        while time.time() < exp:
            for node in nodes:
                try:
                    w = rtdb("GET", f"pair/{node}/watch")
                except (urllib.error.URLError, OSError, ValueError) as e:
                    log(f"pair: lettura fallita ({e}), riprovo"); continue
                if not (isinstance(w, dict) and w.get("watch_pub") and w.get("uid")):
                    continue
                got = pair_accept(priv, node, w, host)
                if got and add:
                    k, ok, devices = got
                    try:
                        before = set(read_json(devices_path(), {})) | set(rtdb("GET", "allowed") or {})
                    except (urllib.error.URLError, OSError, ValueError):
                        before = set(read_json(devices_path(), {}))
                    union = before | set(devices)
                    if len(union) > PAIR_MAX_DEVICES:
                        rtdb("PUT", f"pair/{node}", {"error": "full"}, {"print": "silent"})
                        print(M("relay.pair_add_full", n=len(union), max=PAIR_MAX_DEVICES))
                        log(f"pair --add: {len(union)} dispositivi, oltre {PAIR_MAX_DEVICES}: rifiutato")
                        paired = True   # la risposta {"error"} resta per il dispositivo, come la conferma
                        for other in nodes:
                            if other != node:
                                try:
                                    rtdb("DELETE", f"pair/{other}")
                                except (urllib.error.URLError, OSError, ValueError):
                                    pass
                        return 4
                    merged = dict(read_json(devices_path(), {}), **devices)
                    write_json(devices_path(), merged)
                    rtdb("PUT", "allowed", {u: True for u in union}, {"print": "silent"})
                    rtdb("PUT", f"pair/{node}", {"ok": add_ok(ok, k, relay_key)}, {"print": "silent"})
                    for other in nodes:
                        if other != node:
                            try:
                                rtdb("DELETE", f"pair/{other}")
                            except (urllib.error.URLError, OSError, ValueError):
                                pass
                    shown = ", ".join(f"{d['name']} (uid {u})" for u, d in devices.items())
                    print(M("relay.pair_ok_add", devices=shown, n=len(union)))
                    log(f"pair --add: ok su /pair/{'<code>' if node == code else '<id>'}: {shown}; {len(union)} dispositivi")
                    paired = True
                    return 0
                if got:
                    k, ok, devices = got
                    C.save_key(rdir(), k)
                    write_json(devices_path(), devices)
                    rtdb("PUT", "allowed", {u: True for u in devices}, {"print": "silent"})
                    # chiave nuova: gli eventi e i risultati cifrati con la vecchia non si aprono piu' → via
                    for stale in ("events", "result"):
                        try:
                            rtdb("DELETE", stale)
                        except (urllib.error.URLError, OSError, ValueError):
                            pass
                    rtdb("PUT", f"pair/{node}", {"ok": ok}, {"print": "silent"})
                    # La conferma deve restare leggibile finche' l'altra parte non la prende: l'orologio interroga
                    # /pair/<code>/ok una volta al secondo (FirebaseTransport.pollMs) e un solo secondo di vita
                    # bastava a farlo arrivare tardi — PC accoppiato, orologio fermo su «Code not accepted» (19/09).
                    # Quindi: si tolgono subito le chiavi del giro, cosi' sullo stesso nodo non si puo' iniziare
                    # un'altra stretta di mano (la PUT qui sopra riscrive il nodo intero: via pc_pub, watch, host,
                    # exp), resta solo `ok`, che il prossimo `pair` spazza via (vedi sweep_stale_pairs); l'altro
                    # nodo del giro (1.15) se ne va subito.
                    for other in nodes:
                        if other != node:
                            try:
                                rtdb("DELETE", f"pair/{other}")
                            except (urllib.error.URLError, OSError, ValueError):
                                pass
                    shown = ", ".join(f"{d['name']} (uid {u})" for u, d in devices.items())
                    print(M("relay.pair_ok", devices=shown, path=str(C.key_path(rdir()))))
                    raccolta_after_pair()
                    log(f"pair: ok su /pair/{'<code>' if node == code else '<id>'}: {shown}")
                    paired = True
                    return 0
                attempts += 1
                log(f"pair: check sbagliato ({attempts}/{max_attempts})")
                rtdb("DELETE", f"pair/{node}/watch")
                if attempts >= max_attempts:
                    print(M("relay.pair_failed", n=attempts)); return 2
            time.sleep(1)
        print(M("relay.pair_timeout", s=int(ttl))); return 3
    finally:
        if not paired:   # accoppiato: /pair/<nodo>/ok resta per l'altra parte, lo spazza il pair successivo
            for node in nodes:
                try:
                    rtdb("DELETE", f"pair/{node}")
                except (urllib.error.URLError, OSError, ValueError, RelayError):
                    pass


# ------------------------------------------------------------------ esecuzione dei comandi (allow-list)
# in cm-relay-cmds.py (25/10: ogni script sotto i 256 KiB della directory), eseguito qui nello stesso namespace
_CMDS = HERE / "cm-relay-cmds.py"
exec(compile(_CMDS.read_text(encoding="utf-8"), str(_CMDS), "exec"))
# 12/12/2026 (supervisor-ospite-relay-12-12): the guests — invites, their channel, GUEST_OPS — in a part of their own
_PART_GUEST = HERE / "cm-relay-guest.py"
exec(compile(_PART_GUEST.read_text(encoding="utf-8"), str(_PART_GUEST), "exec"))


# ------------------------------------------------------------------ serve (SSE su /cmd)
def serve_pid_path():
    return rdir() / "serve.pid"


def serve_status_path():
    return rdir() / "serve.json"


def serve_alive():
    try:
        pid = int(serve_pid_path().read_text().strip() or 0)
        if pid > 0:
            os.kill(pid, 0)
            return pid
    except (OSError, ValueError):
        pass
    return 0


def serve_stop():
    pid = serve_alive()
    if not pid:
        return False
    import signal
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return False
    for _ in range(30):
        time.sleep(0.1)
        if not serve_alive():
            break
    return True


def sse_lines(resp):
    """Gli eventi (event, data) di uno stream SSE, riga per riga."""
    ev, data = None, []
    for raw in resp:
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if line.startswith("event:"):
            ev = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].strip())
        elif line == "":
            if ev is not None:
                yield ev, "\n".join(data)
            ev, data = None, []


def commands_from(ev, payload):
    """{id: doc} dai `put`/`patch` sul nodo /cmd."""
    if ev not in ("put", "patch"):
        return {}
    try:
        d = json.loads(payload or "null") or {}
    except ValueError:
        return {}
    path, data = str(d.get("path") or "/"), d.get("data")
    if path in ("", "/"):
        return dict(data) if isinstance(data, dict) else {}
    cid = path.strip("/").split("/")[0]
    if ev == "put" and "/" not in path.strip("/"):
        return {cid: data}
    return {}


PASSIVE_OPS = ("transcript", "screen", "last", "file", "projects", "search", "timeline", "pair_add", "night", "agenda", "changes", "diff", "studio", "nights", "done", "close_preview", "plugins", "kpi", "prove", "decisioni", "prima_raccolta", "seguiti", "conti", "results", "attese", "attesa", "monitors", "thumb", "favicon", "subagents", "root_reg_info", "root_reg_stato", "fd_runs", "handoffs", "works", "works_all", "film_words", "notes")   # letture: non cambiano lo stato, vengono dopo i comandi dell'utente


# 03/11/2026, misura del relay dal 02/11 (p95 dell'esecuzione): done 39 s, timeline 34 s, file 13 s, plugins 9 s, kpi
# 7 s; decisioni, agenda, transcript e results sotto i 2 s. Con una corsia sola per le letture, dopo la 0.8.103 una
# timeline da 37 s ha tenuto «decisioni» 33 s in fila: le lente vanno in una corsia loro
# 17/11/2026 (supervisor-relay-fila-comandi-17-11): «attesa», la pagina di una voce, esce dalle lente: dietro kpi e
# timeline aspettava fino a 78 s (relay stats 11:15-11:35); con i moduli gia' caricati costa una lettura
SLOW_READ_OPS = ("timeline", "done", "plugins", "kpi", "search", "diff", "studio", "nights", "night", "changes", "conti", "prima_raccolta", "projects", "thumb")

# 12/11/2026 (supervisor-relay-file-corsia-12-11): `file` stava fra le lente; dal relay.log del 12/11, 12:30-13:00, 15
# anteprime della PWA con esecuzione 2,5-16,3 s ma fino a 103,4 s in fila dietro timeline, search e le altre. Fra le
# letture normali rallenterebbe la chat (transcript, decisioni sotto i 2 s): ha una corsia sua. L'app chiede i file uno
# alla volta per sessione, quindi la corsia non si intasa
FILE_OPS = ("file", "film_words")   # 1.194: la persona aspetta le parole, non dietro kpi e timeline

# 12/11/2026 (supervisor-relay-file-chiave-12-11): letture passive il cui argomento nomina una cosa diversa (un file, una
# consegna, un passaggio, una domanda, un monitoraggio, una prova): due con argomenti diversi non sono la stessa lettura.
# Prima la chiave era (op, sessione) e di 20 anteprime della stessa chat ne usciva una sola, le altre «superseded».
# transcript, screen, search, timeline restano senza argomento: la chat le ripete e vale l'ultima
ARG_KEYED_OPS = ("file", "thumb", "favicon", "diff", "changes", "attesa", "monitors", "prove", "film_words")


def in_order(cmds):
    """I comandi nell'ordine in cui il telefono o l'orologio li ha dati (`issued`, poi l'id): le chiavi di /cmd sono
    uuid casuali, e dopo una riconnessione (una all'ora per il token) il `put` iniziale li porta tutti insieme in
    ordine di chiave — un prompt poteva partire dopo la risposta che lo seguiva (30/09, dal telefono)."""
    try:
        k = key()
    except RelayError:
        return list(cmds.items())

    def clear(item):
        doc = item[1]
        try:
            c = C.decrypt(doc, k) if isinstance(doc, dict) and "enc" in doc else doc
            return c if isinstance(c, dict) else {}
        except (ValueError, TypeError, AttributeError):
            return {}
    items = [(cid, doc, clear((cid, doc))) for cid, doc in cmds.items()]
    # prima i comandi dell'utente, poi le letture; dentro ciascun gruppo nell'ordine in cui sono stati dati
    items.sort(key=lambda x: (str(x[2].get("op") or "") in PASSIVE_OPS, float(x[2].get("issued") or 0), x[0]))
    # di piu' letture uguali della stessa sessione vale l'ultima: il telefono si e' gia' scordato le altre
    # 04/11 (supervisor-relay-pagina-before-04-11): una pagina vecchia della chat (`before=`) non e' la stessa lettura delle
    # `after=` che la chat aperta chiede di continuo: ha la sua chiave, se no «Carica i messaggi precedenti» non arriva mai
    # 26/11/2026 (supervisor-relay-file-corsia-26-11): una carta con 8 PNG dichiarati (task wait-ok --files) aperta insieme sul telefono e
    # nella web: le due chiedono gli stessi file, e la lettura di un dispositivo sostituiva («superseded») quella
    # dell'altro, che dopo due tentativi restava senza immagine (ne arrivavano 6). Ogni lettura aspetta il suo esito:
    # vale l'ultima dello STESSO dispositivo (il cliente come in rate_key), mai quella di un altro
    def same(c):
        who = str(c.get("uid") or "") or f"{c.get('by') or '?'}/{c.get('device') or ''}"
        if str(c.get("op") or "") in ARG_KEYED_OPS:
            return (who, c.get("op"), c.get("session"), "arg", str(c.get("arg") or "").strip())
        return (who, c.get("op"), c.get("session"), "before" if "before=" in str(c.get("arg") or "") else "")
    newest = {}
    for cid, _, c in items:
        if str(c.get("op") or "") in PASSIVE_OPS:
            newest[same(c)] = cid
    out = []
    for cid, doc, c in items:
        if str(c.get("op") or "") in PASSIVE_OPS and newest.get(same(c)) != cid:
            superseded(cid, k)
            continue
        out.append((cid, doc))
    return out


def superseded(cid, k):
    """Una lettura rimpiazzata da una piu' recente della stessa sessione: risultato breve e /cmd pulito, cosi' nulla
    resta appeso."""
    try:
        # 1.112 (03/11, «cos'e' questo messaggio che appare spesso?»): superseded true, cosi' l'app lo chiude in silenzio
        # invece di mostrarlo come un errore; ok resta false (la lettura non e' stata fatta)
        rtdb("PUT", f"result/{cid}", C.encrypt({"id": cid, "ok": False, "text": M("relay.cmd_superseded"), "superseded": True, "at": int(time.time())}, k), {"print": "silent"})
        rtdb("DELETE", f"cmd/{cid}")
        result_written(cid)
    except (urllib.error.URLError, OSError, ValueError) as e:
        log(f"cmd {cid}: superseded non scritto ({e})")


def ledger_write(event, **fields):
    """Una riga nel registro comune (<state_dir>/ledger.jsonl), stessa forma dell'hook: cosi' il recap e le
    diagnosi vedono anche i comandi arrivati dal polso (design §5: «`by` dice chi ha risposto, il registro lo annota»)."""
    try:
        p = Path(cm.expand(CFG["state_dir"])) / "ledger.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": event, "session_id": "", "cwd": "", "account": "", "pid": os.getpid()}
        row.update(fields)
        with open(p, "a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass


# 03/11/2026 (supervisor-bug-notte-03-11, «result non scritto» ×11 nel log del 02/11): con la rete caduta alla
# scrittura dell'esito il comando era gia' in done-cmds, e alla riconnessione /cmd tornava e si cancellava senza
# esito: il telefono non lo riceveva mai, e Riprova (stesso id) finiva uguale. L'esito resta qui finche' non e' scritto.
_UNWRITTEN = {}
UNWRITTEN_MAX = 50

# 11/11 (supervisor-relay-peso-firebase-11-11): /result non lo cancellava nessuno (288.812 voci da 13-39 KB, 5,88 GB su 1
# gratuito). Ogni esito scritto dal relay esce da Firebase RESULT_TTL_S dopo, in blocchi (un PATCH con i null toglie molte
# voci in una richiesta). 6 ore e non 10 minuti (il maintainer: «niente che peggiori l'app»): un telefono che torna
# in linea dopo ore ritrova l'esito di un comando mandato prima; con ~1.000 esiti l'ora da ~14 KB restano ~85 MB. Le voci scritte
# prima di questa versione restano: la loro pulizia e' `relay results-prune`, solo su scelta del maintainer.
RESULT_TTL_S = 6 * 3600
RESULT_SWEEP_S = 60
RESULT_SWEEP_BATCH = 500
PRUNE_SETTLE_S = 120   # results-prune: solo le voci che c'erano gia' due minuti prima (l'app ha letto il suo esito)
_SWEEP_LOCK = threading.Lock()


def sweep_path():
    return rdir() / "results-written.json"


def result_written(cid, now=None):
    with _SWEEP_LOCK:
        d = read_json(sweep_path(), {})
        d[cid] = int(now or time.time())
        write_json(sweep_path(), d)


def sweep_results(now=None):
    """Toglie da Firebase gli esiti scritti piu' di RESULT_TTL_S fa. Torna quanti; quelli non tolti (rete) restano in lista."""
    now = now or time.time()
    with _SWEEP_LOCK:
        d = read_json(sweep_path(), {})
        old = sorted((t, c) for c, t in d.items() if now - float(t or 0) >= RESULT_TTL_S)
    gone = 0
    for i in range(0, len(old), RESULT_SWEEP_BATCH):
        part = [c for _, c in old[i:i + RESULT_SWEEP_BATCH]]
        try:
            rtdb("PATCH", "result", {c: None for c in part}, {"print": "silent"})
        except (urllib.error.URLError, OSError, ValueError) as e:
            log(f"esiti: pulizia fallita ({str(e)[:120]}), riprovo al giro dopo")
            break
        with _SWEEP_LOCK:
            d = read_json(sweep_path(), {})
            for c in part:
                d.pop(c, None)
            write_json(sweep_path(), d)
        gone += len(part)
    if gone:
        usage_add(time.time(), results_deleted=gone)   # il giorno vero, non quello del `now` di chi chiama
    return gone


class ResultSweeper(threading.Thread):
    def __init__(self):
        super().__init__(name="relay-result-sweep", daemon=True)
        self.stop = threading.Event()

    def run(self):
        while not self.stop.wait(RESULT_SWEEP_S):
            try:
                sweep_results()
            except Exception as e:   # noqa: BLE001 — la pulizia non deve far cadere il demone
                log(f"esiti: pulizia FAILED {str(e)[:160]}")



def usage_path():
    return rdir() / "usage-firebase.json"


def usage_add(now=None, **kw):
    """I conti del relay su Firebase, per giorno (ora locale): byte scritti in /result e /state, esiti scritti e tolti,
    pubblicazioni dello stato fatte e saltate. Sono quello che il relay scrive: i download veri li conta Cloud Monitoring."""
    day = time.strftime("%Y-%m-%d", time.localtime(now or time.time()))
    with _SWEEP_LOCK:
        d = read_json(usage_path(), {})
        row = d.setdefault(day, {})
        for k, v in kw.items():
            row[k] = row.get(k, 0) + v
        for k in sorted(d)[:-35]:
            d.pop(k, None)
        write_json(usage_path(), d)


def results_prune(rest):
    """`relay results-prune [--dry-run|--yes]`: le voci di /result che nessuno toglie piu' (scritte prima della 0.8.147:
    la chiave e' l'id del comando, senza data). Tiene quelle in lista per la pulizia normale (scritte negli ultimi
    RESULT_TTL_S). --dry-run conta voci e byte stimati (un campione) e non tocca niente; --yes cancella a blocchi."""
    if local_only():
        print(M("relay.prune_local")); return 0
    dry, yes = "--dry-run" in rest, "--yes" in rest
    if dry == yes:
        print(M("relay.prune_usage"), file=sys.stderr); return 2
    keys = list((rtdb("GET", "result", None, {"shallow": "true"}) or {}).keys())
    keep = set(read_json(sweep_path(), {}))
    old = [c for c in keys if c not in keep]
    sample = old[:: max(1, len(old) // 40)][:40]
    sizes = [len(json.dumps(rtdb("GET", f"result/{c}") or "")) for c in sample]
    avg = (sum(sizes) / len(sizes)) if sizes else 0
    print(M("relay.prune_count", n=len(old), total=len(keys), keep=len(keys) - len(old), mb=round(len(old) * avg / 1e6, 1), avg=round(avg / 1000, 1)))
    if dry:
        return 0
    # un esito appena scritto puo' essere ancora atteso dall'app: si toglie solo cio' che c'era gia' PRUNE_SETTLE_S prima
    time.sleep(float(os.environ.get("CM_PRUNE_SETTLE_S") or PRUNE_SETTLE_S))
    still = set((rtdb("GET", "result", None, {"shallow": "true"}) or {}).keys())
    keep = set(read_json(sweep_path(), {}))
    old = [c for c in old if c in still and c not in keep]
    gone = 0
    for i in range(0, len(old), RESULT_SWEEP_BATCH):
        part = old[i:i + RESULT_SWEEP_BATCH]
        rtdb("PATCH", "result", {c: None for c in part}, {"print": "silent"})
        gone += len(part)
        if gone % 20000 < RESULT_SWEEP_BATCH:
            print(M("relay.prune_progress", n=gone, total=len(old)), flush=True)
    usage_add(results_pruned=gone)
    log(f"esiti: tolte {gone} voci vecchie da /result (results-prune)")
    print(M("relay.prune_done", n=gone))
    return 0


FIREBASE_DAY_MB = 330   # 10 GB al mese del piano gratuito, diviso 30 (come doctor)


def fb_usage_today(now=None):
    """(MB scaricabili oggi stimati, la proiezione a fine giornata, la riga dei conti). Ogni esito lo scarica chi l'ha
    chiesto; ogni stato pubblicato lo scarica ogni dispositivo abbinato."""
    now = now or time.time()
    row = read_json(usage_path(), {}).get(time.strftime("%Y-%m-%d", time.localtime(now))) or {}
    devices = len(read_json(rdir() / "devices.json", {})) or 1
    mb = (row.get("result_bytes", 0) + row.get("state_bytes", 0) * devices) / 1e6
    t = time.localtime(now)
    return mb, mb * 24 / max(1.0, t.tm_hour + t.tm_min / 60), row


def usage_cmd(rest):
    """`relay usage [--json]`: la stima di oggi dai conti del relay (la fonte per il monitoraggio della master); i numeri
    veri sono in Cloud Monitoring."""
    mb, proj, row = fb_usage_today()
    print(M("relay.usage_line", mb=round(mb, 1), proj=round(proj), limit=FIREBASE_DAY_MB, results=row.get("results", 0),
            unchanged=row.get("unchanged", 0), deleted=row.get("results_deleted", 0), pubs=row.get("state_pubs", 0), skipped=row.get("state_skipped", 0)))
    if "--json" in rest:
        print(json.dumps({"mb": round(mb, 2), "proj_mb": round(proj, 1), "limit_mb": FIREBASE_DAY_MB, **row}))
    return 0


def etag_of(text):
    return hashlib.sha1(str(text).encode()).hexdigest()[:16]
_PENDING = {"cid": None, "done": None}   # il comando del bus in esecuzione, per mark_done_now


def mark_done_now():
    """17/10/2026: segna eseguito il comando del bus in corso, su disco, PRIMA delle pulizie (la cancellazione di
    /share dopo un report): un riavvio del demone in quel momento lasciava /cmd e il comando non segnato, e al ritorno
    la segnalazione partiva una seconda volta. Senza un comando del bus in corso (API locale) non fa nulla."""
    cid, done = _PENDING["cid"], _PENDING["done"]
    if not cid or done is None or cid in done:
        return
    done_add(done, cid)


_DONE_LOCK = threading.Lock()   # 03/11: le due corsie dei comandi scrivono la stessa lista e lo stesso file


def done_add(done, cid):
    with _DONE_LOCK:
        if cid not in done:
            done.append(cid)
        del done[:-500]
        write_json(rdir() / "done-cmds.json", done)


def handle_cmd(cid, doc, done, arrived=None):
    if doc is None:
        return False
    if cid in done:
        # gia' eseguito (Riprova dal polso, o la riconnessione che rimanda tutto /cmd): via senza rieseguire; un esito
        # rimasto da scrivere (la rete caduta alla scrittura) si scrive adesso, e /cmd resta finche' non e' scritto
        try:
            if cid in _UNWRITTEN:
                rtdb("PUT", f"result/{cid}", C.encrypt(_UNWRITTEN[cid], key()), {"print": "silent"})
                _UNWRITTEN.pop(cid, None)
                result_written(cid)
                log(f"cmd {cid}: result scritto al ritorno di /cmd")
            rtdb("DELETE", f"cmd/{cid}")
        except (urllib.error.URLError, OSError, ValueError):
            pass
        return False
    k = key()
    try:
        cmd = C.decrypt(doc, k) if isinstance(doc, dict) and "enc" in doc else doc
    except ValueError as e:
        log(f"cmd {cid}: non decifrabile ({e}), scartato"); cmd = None
    if not isinstance(cmd, dict):
        try:
            rtdb("DELETE", f"cmd/{cid}")
        except (urllib.error.URLError, OSError, ValueError):
            pass
        done_add(done, cid); return True
    cmd.pop("_local", None)   # solo l'API locale lo mette
    cmd.setdefault("id", cid)
    active = str(cmd.get("op") or "") not in PASSIVE_OPS
    if active:   # solo la corsia dei comandi: mark_done_now serve al report, e le letture girano accanto
        _PENDING.update(cid=cid, done=done)
    try:
        result = run_cmd(cmd, arrived)
    finally:
        if active:
            _PENDING.update(cid=None, done=None)
    t_put = time.time()
    try:
        sealed = C.encrypt(result, k, z=cmd.get("z") == 1)   # 1.195: compresso se il dispositivo dice di saperlo leggere
        rtdb("PUT", f"result/{cid}", sealed, {"print": "silent"})
        rtdb("DELETE", f"cmd/{cid}")
        result_written(cid)
        usage_add(results=1, result_bytes=len(json.dumps(sealed)), **({"unchanged": 1} if result.get("unchanged") else {}))
    except (urllib.error.URLError, OSError, ValueError) as e:
        log(f"cmd {cid}: result non scritto ({e})")
        _UNWRITTEN[cid] = result
        while len(_UNWRITTEN) > UNWRITTEN_MAX:
            _UNWRITTEN.pop(next(iter(_UNWRITTEN)))
    else:
        try:   # 1.109: il tempo di risposta visto dal dispositivo, da issued all'esito scritto, per kpi_health.commands
            issued = float(cmd.get("issued") or 0)
            if issued > 1e9:
                done_at = time.time()
                _kpi().record_command(rdir(), done_at, done_at - issued)
        except (TypeError, ValueError, OSError):
            pass
        if arrived and str(cmd.get("op") or "") not in PASSIVE_OPS:
            # fase 0 (07/10): l'attesa vera di un prompt o di una risposta, dall'arrivo sullo stream all'esito sul bus
            log(f"cmd {cid}: esito scritto · {cmd.get('op')} · dall'arrivo {_s(time.time() - arrived)} s · put {_s(time.time() - t_put)} s")
    done_add(done, cid)
    return True


class CmdLanes:
    """03/11/2026 (supervisor-relay-ingresso-web-03-11, Da decidere fermo su «in arrivo dal PC» nella PWA): lo stream di
    /cmd eseguiva i comandi nel suo thread, uno dopo l'altro, con la scrittura dell'esito su Firebase. Una timeline da
    31 s alle 12:57 ha tenuto fermi i sei comandi dietro, arrivati con issued 25-40 s; la fila segnava 0,0 s perche'
    `arrived` si prendeva solo quando l'evento veniva letto. Ora lo stream legge e smista: tre corsie, ognuna in ordine e
    un comando alla volta, i comandi dell'utente, le letture (PASSIVE_OPS) e le letture lente (SLOW_READ_OPS), cosi' una
    lettura lenta non ferma una risposta ne' «Da decidere». 12/11: una quarta per i file (FILE_OPS), le anteprime della
    chat, che dietro le lente aspettavano fino a 103 s. Quello che si accumula in una corsia si prende tutto insieme e passa da in_order:
    delle letture uguali della stessa sessione resta l'ultima."""

    def __init__(self, done, on_done=None):
        self.done, self.on_done = done, on_done
        self.cv = threading.Condition()
        self.queues = {"cmd": {}, "read": {}, "slow": {}, "file": {}}
        self.stop = False
        self.threads = [threading.Thread(target=self._run, args=(lane,), name=f"relay-{lane}", daemon=True) for lane in self.queues]
        for t in self.threads:
            t.start()

    @staticmethod
    def lane(doc):
        try:
            c = C.decrypt(doc, key()) if isinstance(doc, dict) and "enc" in doc else doc
        except (ValueError, TypeError, AttributeError, RelayError):
            c = None
        op = str(c.get("op") or "") if isinstance(c, dict) else ""
        return "cmd" if op not in PASSIVE_OPS else "file" if op in FILE_OPS else "slow" if op in SLOW_READ_OPS else "read"

    def put(self, cmds, arrived):
        """{cid: doc} dallo stream: in coda alla sua corsia, senza aspettare l'esecuzione. Un id gia' in coda (il put
        iniziale di una riconnessione) non si raddoppia."""
        with self.cv:
            for cid, doc in cmds.items():
                if doc is None:
                    continue
                q = self.queues[self.lane(doc)]
                if cid not in q:
                    q[cid] = (doc, arrived)
            self.cv.notify_all()

    def _run(self, lane):
        q = self.queues[lane]
        while True:
            with self.cv:
                while not q and not self.stop:
                    self.cv.wait()
                if self.stop:
                    return
                batch = dict(q)
                q.clear()
            for cid, doc in in_order({c: d for c, (d, _) in batch.items()}):
                try:
                    if handle_cmd(cid, doc, self.done, batch[cid][1]) and self.on_done:
                        self.on_done(cid)
                except Exception as e:   # noqa: BLE001 — /cmd resta e torna alla riconnessione, come prima
                    log(f"cmd {cid}: corsia {lane} fallita ({str(e)[:120]})")

    def close(self):
        with self.cv:
            self.stop = True
            self.cv.notify_all()


EXEC_LOCK = threading.Lock()   # 1.35: i comandi dal bus e quelli dell'API locale, uno alla volta come prima
READ_LOCK = threading.Lock()   # 03/11: le letture (PASSIVE_OPS) in una corsia loro, una alla volta, accanto ai comandi
SLOW_LOCK = threading.Lock()   # 03/11: e le letture lente (SLOW_READ_OPS) in una terza
FILE_LOCK = threading.Lock()   # 12/11: e i file (FILE_OPS) in una quarta, che non aspetta le lente


def raccolta_summary():
    """1.100: il blocco piccolo della prima raccolta. Un extra: mai bloccare la push."""
    try:
        return _load("cm-raccolta").summary()
    except Exception:   # noqa: BLE001
        return None


_FB_LAST = (0.0, None)


def feedback_summary(fresh=False):
    """1.105: le note di observe per plugin. Un processo per plugin: riletto al piu' ogni 5 minuti, o subito dopo un'op
    feedback_*. Un extra: mai bloccare la push."""
    global _FB_LAST
    if not fresh and _FB_LAST[0] and time.time() - _FB_LAST[0] < 300:
        return _FB_LAST[1]
    try:
        v = _load("cm-feedback").state()
    except Exception as e:   # noqa: BLE001
        log(f"feedback: lettura fallita ({e})")
        return _FB_LAST[1]
    _FB_LAST = (time.time(), v)
    return v


_RS = [None]


def results_mod():
    if _RS[0] is None:
        _RS[0] = _load("cm-results")
    return _RS[0]


def results_summary(live=None):
    """1.106: i risultati non visti dall'indice persistente (cm-results). Al piu' ogni SCAN_EVERY_S un processo staccato,
    a bassa priorita', legge i byte nuovi delle trascrizioni; le righe di questa push gli arrivano su stdin, cosi' non
    rilegge `sessions`. Un extra: mai bloccare la push."""
    try:
        RS = results_mod()
        if live is not None and RS.scan_due():
            lock = rdir() / "results-scan.lock"
            if not (lock.exists() and time.time() - lock.stat().st_mtime < 600):
                lock.touch()
                p = subprocess.Popen([sys.executable, str(HERE / "cm-relay.py"), "results-scan"], stdin=subprocess.PIPE,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                try:
                    p.stdin.write(json.dumps(live).encode())
                    p.stdin.close()
                except OSError:
                    pass
        return RS.summary()
    except Exception as e:   # noqa: BLE001
        log(f"results: {e}")
        return None


def results_scan():
    """Il processo staccato di results_summary: la scansione, poi via il lucchetto."""
    try:
        raw = sys.stdin.read()
        live = json.loads(raw) if raw.strip() else None
    except (OSError, ValueError):
        live = None
    try:
        os.nice(19)
    except OSError:
        pass
    try:
        results_mod().scan(live)
        return 0
    except Exception as e:   # noqa: BLE001
        log(f"results-scan: {e}")
        return 1
    finally:
        (rdir() / "results-scan.lock").unlink(missing_ok=True)


def seguiti_summary():
    """1.102: i tre numeri della fase B. Un extra: mai bloccare la push."""
    try:
        return _load("cm-seguiti").summary()
    except Exception:   # noqa: BLE001
        return None


def raccolta_after_pair():
    """1.100: al primo abbinamento parte la raccolta, se non e' mai partita: la home e' piena quando il telefono si apre."""
    if (Path(cm.expand(CFG["state_dir"])) / "prima-raccolta.json").exists():
        return
    try:
        subprocess.Popen([CM_BIN, "prima-raccolta", "--json"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as e:
        log(f"prima-raccolta dopo il pairing FAILED: {e}")


def riassunti_tick(now):
    """19/11/2026 (supervisor-riassunto-fine-19-11): il giro dei riassunti (le sessioni chiuse di colpo non mandano il
    SessionEnd), al piu' ogni riassunto.scan_every_s, in un processo a parte con nice. Mai bloccare la push."""
    R = CFG.get("riassunto") or {}
    if not R.get("enabled", True):
        return
    if is_macos():
        # 21/12/2026 (issue #8): su macOS il demone nasce da cron, fuori dalla sessione dell'utente, e claude -p non vede il
        # login di Claude Code nel Portachiavi («Not logged in», 26 riassunti su 27). Il giro lo fa l'hook Stop delle
        # sessioni (cm-hook.riassunti_scan_tick), che gira nel contesto dell'utente, con lo stesso timbro e lo stesso passo
        return
    stamp = Path(cm.expand(CFG["state_dir"])) / "riassunti" / ".scan"
    try:
        every = float(R.get("scan_every_s", 1800))
        if stamp.is_file() and now - stamp.stat().st_mtime < every:
            return
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.touch()
        subprocess.Popen(["nice", "-n", "19", sys.executable, str(HERE / "cm-riassunto.py"), "scan"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except (OSError, TypeError, ValueError) as ex:
        log(f"riassunti FAILED: {ex}")


def cerca_tick(now):
    """20/11/2026 (supervisor-cerca-lavoro-19-11): l'indice FTS5 di `supervisor cerca` resta al passo, al piu' ogni
    cerca.index_every_s, in un processo a parte con nice 19: la ricerca dopo trova gia' tutto. 20/11/2026
    (supervisor-cerca-indice-leggero-20-11): anche ionice -c3 (il disco solo quando e' libero), se c'e'; senza, si va avanti uguale."""
    C = CFG.get("cerca") or {}
    if not C.get("enabled", True):
        return
    stamp = Path(cm.expand(CFG["state_dir"])) / "cerca" / ".tick"
    try:
        if stamp.is_file() and now - stamp.stat().st_mtime < float(C.get("index_every_s", 900)):
            return
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.touch()
        io = ["ionice", "-c3"] if shutil.which("ionice") else []
        subprocess.Popen(io + ["nice", "-n", "19", sys.executable, str(HERE / "cm-cerca.py"), "--index"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except (OSError, TypeError, ValueError) as ex:
        log(f"cerca FAILED: {ex}")


_FAV = [None]
FAVICON_SPAWN_EVERY_S = 600


def _favicon_spawn(domains):
    """I siti da rinfrescare in un processo a parte, a bassa priorita': la rete non rallenta mai la push."""
    subprocess.Popen(["nice", "-n", "19", sys.executable, str(HERE / "cm-favicon.py"), "refresh", *domains],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


_SUB = [None]


def subagents_of(rows):
    """1.158 (23/11/2026, supervisor-sottoagenti-23-11): {tmux: riassunto dei sottoagenti} (cm-subagents.summary)
    delle sessioni che ne hanno lanciati. Locali: la cartella accanto alla trascrizione; su un altro host: il campo
    `subagents` della riga, dallo stato dell'host (cm-remote.ps1 status). Mai bloccare la push."""
    out = {}
    try:
        if _SUB[0] is None:
            _SUB[0] = _load("cm-subagents")
        sa = _SUB[0]
        for r in rows:
            key = r.get("tmux") or r.get("name") or ""
            if r.get("host") and r.get("host") != "local":
                if isinstance(r.get("subagents"), dict):
                    out[key] = r["subagents"]
                continue
            if not r.get("session_id"):
                continue
            d = sa.session_dir(core.transcript_of(r))
            got = sa.summary(d, alive=r.get("status") != "dead") if d else None
            if got:
                out[key] = got
    except Exception:   # noqa: BLE001 — un extra: mai bloccare la push
        pass
    return out


def favicons_of(rows):
    """1.153 (18/11/2026, supervisor-favicon-siti-18-11): {tmux: impronta} delle sessioni la cui cartella e' un dominio e
    che hanno una favicon salvata. Solo letture di file; quelle mancanti o vecchie di una settimana partono in un
    processo a parte (cm-favicon refresh), al piu' una volta ogni FAVICON_SPAWN_EVERY_S. Mai bloccare la push."""
    out = {}
    try:
        if _FAV[0] is None:
            _FAV[0] = _load("cm-favicon")
        fv = _FAV[0]
        due = []
        for r in rows:
            d = fv.domain_of(r.get("cwd"))
            if not d:
                continue
            h = fv.hash_for(d)
            if h:
                out[r.get("tmux") or r.get("name") or ""] = h
            if fv.stale(d):
                due.append(d)
        if due:
            stamp = fv.cache_dir() / ".spawned"
            try:
                recent = time.time() - stamp.stat().st_mtime < FAVICON_SPAWN_EVERY_S
            except OSError:
                recent = False
            if not recent:
                stamp.touch()
                _favicon_spawn(sorted(set(due)))
    except Exception:   # noqa: BLE001 — un extra: senza favicon l'app tiene l'icona di oggi
        pass
    return out


def offered_ops(duplicates=False):
    """13/11/2026 (supervisor-agenda-raffica-13-11): le op che lo stato offre. agenda e agenda_set solo con un
    relay.agenda_file che c'e': senza, un'app che le vedeva in `ops` chiedeva l'agenda e riceveva «no agenda file»."""
    off = () if agenda_path() else ("agenda", "agenda_set")
    # 26/11/2026 (supervisor-issue4-osservazioni-26-11): lo stesso per night senza nessun rapporto della notte su disco: il 12/11 il Mac di
    # un collega riceveva «no night report yet» 614 volte in un minuto (la raffica la ferma il limite del 13/11)
    if night_report_latest() is None:
        off = off + ("night",)
    # 1.176: fav_add e fav_remove sempre, subito dopo OPS: le op che dipendono da qualcosa restano in coda
    return ([o for o in OPS if o not in off] + list(FAV_OPS) + list(SHARE_OPS) + list(FD_OPS) + list(HANDOFF_OPS) + list(WORKS_OPS) + list(FILM_OPS) + (list(ROOT_OPS) if root_mod().offered() else [])
            + (list(NOTES_OPS) if R.get("notes_dir") else [])   # 1.198
            + (list(DUP_OPS) if duplicates else []) + (list(PC_OPS) if pc_devices() else []))   # 1.174, 1.175


# 13/11/2026 (supervisor-agenda-raffica-13-11): la web, avuto «no agenda file», richiedeva subito: 10.512 richieste in
# 60 s, il demone al 57-61% di CPU a macchina ferma. Lo stesso comando (stessa op, sessione, argomento e ogni altro
# campo) dallo stesso client, ripetuto a raffica, si limita: i primi CMD_BURST in un secondo si eseguono come sempre (due
# parti di una pagina che chiedono la stessa cosa, un doppio tocco, una richiesta rifatta dopo aver cambiato qualcosa);
# dal successivo la chiave e' «calda» e si esegue al piu' una volta ogni CMD_RATE_S, finche' non passa un secondo senza
# ripetizioni. Chi ripete mentre e' calda riceve l'esito dell'ultimo eseguito, col proprio id, senza esecuzione, registro
# ne' osservazioni; se quello e' ancora in corso lo aspetta, e solo dopo RATE_WAIT_S senza esito riceve un rifiuto breve.
# Un comando dell'utente eseguito toglie gli esiti delle letture tenuti qui: la lettura che lo segue vede cosa ha cambiato.
CMD_RATE_S = 1.0
CMD_BURST = 3
RATE_WAIT_S = 60
RATE_KEEP = 200
_RATE = {}
_RATE_LOCK = threading.Lock()


def rate_key(cmd):
    client = str(cmd.get("uid") or "") or f"{cmd.get('by') or '?'}/{cmd.get('device') or ''}"
    rest = {k: v for k, v in cmd.items() if k not in ("id", "issued", "uid", "by", "device", "at")}
    return client + " " + json.dumps(rest, sort_keys=True, ensure_ascii=False, default=str)


def rate_limited(cmd, now):
    """(None, voce) se il comando va eseguito (e da ora conta lui); (CmdResult, None) per chi lo ha ripetuto a raffica."""
    k = rate_key(cmd)
    with _RATE_LOCK:
        cur = _RATE.get(k)
        runs = [t for t in cur["runs"] if now - t < CMD_RATE_S] if cur else []
        hot = bool(cur and cur["hot"] and now - cur["seen"] < CMD_RATE_S)   # un secondo senza ripetizioni la raffredda
        if cur:
            cur["seen"] = now
        go = (not runs) if hot else len(runs) < CMD_BURST
        if go:
            if len(_RATE) > RATE_KEEP:
                for old in [x for x, v in _RATE.items() if now - v["seen"] >= CMD_RATE_S and v["ev"].is_set()]:
                    _RATE.pop(old, None)
            cur = _RATE[k] = {"runs": runs + [now], "seen": now, "hot": hot, "res": None, "ev": threading.Event(),
                              "passive": str(cmd.get("op") or "") in PASSIVE_OPS}
            return None, cur
        cur["hot"] = True
    cid = str(cmd.get("id") or "")
    log(f"cmd limitato: {cmd.get('op')} {cmd.get('session') or ''} da {cmd.get('by') or '?'}{' (locale)' if cmd.get('_local') else ''}"
        f" · ripetuto a raffica, non eseguito")
    cur["ev"].wait(RATE_WAIT_S)
    res = cur["res"]
    if res is None:
        return {"id": cid, "ok": False, "text": M("relay.cmd_rate_limited"), "at": int(time.time())}, None
    return dict(res, id=cid, at=int(time.time())), None


def rate_done(entry, res):
    with _RATE_LOCK:
        entry["res"] = res
        if res is not None and not entry["passive"]:
            for k in [x for x, v in _RATE.items() if v["passive"] and v["ev"].is_set()]:
                _RATE.pop(k, None)
    entry["ev"].set()


def run_cmd(cmd, arrived=None):
    """Esegue un Cmd (gia' in chiaro, con `id`) e ne ritorna il CmdResult: log, registro, osservazioni e push dopo
    i comandi che cambiano lo stato. Lo usano il daemon sul bus e l'API locale. `arrived` = quando e' arrivato dallo
    stream (fase 0, 07/10: la fila prima dell'esecuzione)."""
    limited, entry = rate_limited(cmd, time.time())
    if limited is not None:
        return limited
    res = None
    try:
        res = _run_cmd(cmd, arrived)
    finally:
        rate_done(entry, res)
    return res


def _run_cmd(cmd, arrived=None):
    cid = str(cmd.get("id") or "")
    t_in = time.time()
    active = str(cmd.get("op") or "") not in PASSIVE_OPS
    # 03/11: una lettura lenta (timeline 31 s) non tiene piu' fermo un comando dell'utente: due lock, due corsie. Le
    # letture giravano gia' accanto alla push (PushWorker), che legge le stesse cose
    op_ = str(cmd.get("op") or "")
    with (EXEC_LOCK if active else FILE_LOCK if op_ in FILE_OPS else SLOW_LOCK if op_ in SLOW_READ_OPS else READ_LOCK):
        t_run = time.time()
        cpu0 = time.thread_time()
        if active:
            _MEMO.clear()   # 29/10: un comando che cambia qualcosa decide sul fresco (approve legge le attese di ok)
        res = execute(cmd)
        if active:
            _MEMO.clear()   # e la push dopo di lui rilegge tutto
        cpu = time.thread_time() - cpu0   # 16/11: la CPU del comando in questo processo (non quella dei figli)
    t_done = time.time()
    try:
        issued = float(cmd.get("issued") or 0)
    except (TypeError, ValueError):
        issued = 0.0
    timing = (f" · fila {_s(t_run - (arrived or t_in))} s · esecuzione {_s(t_done - t_run)} s · cpu {_s(cpu)} s"
              + (f" · issued {_s(t_run - issued)} s (orologio del dispositivo)" if issued > 1e9 else ""))
    ok, text = res[0], res[1]
    extra = res[2] if len(res) > 2 and isinstance(res[2], dict) else {}   # 1.13: {"session": nome} dopo un launch
    by = str(cmd.get("by") or "?")
    if isinstance(cmd.get("uid"), str):   # 1.89: chi l'ha mandato, per l'ultimo segno di vita del dispositivo
        try:
            device_activity("cmd", {cmd["uid"]: t_in})
        except (OSError, ValueError):
            pass
    # 15/10: per una risposta, la domanda a cui risponde (1.52) o «senza id»: dal log si vede se l'app la manda
    asked = (f" · domanda {cmd.get('question')}" if cmd.get("question") else " · senza id domanda") if cmd.get("op") in ("answer", "allow_all") else ""
    # 04/11 (supervisor-chat-vuota-04-11): per transcript la pagina chiesta — «50» o «50:after=<id>» — perche' una pagina
    # vuota e' normale dopo un after e non lo e' alla prima lettura, e senza l'argomento il log non le distingueva
    if cmd.get("op") == "transcript":
        asked = f" · {S.one_line(str(cmd.get('arg') or ''))[:100]}"
    log(f"cmd {cid}: {cmd.get('op')} {cmd.get('session') or ''} da {by}{' (locale)' if cmd.get('_local') else ''}{asked} → {'ok' if ok else 'ERR'} {str(text)[:80] if cmd.get('op') != 'notes' or not ok else f'{len(str(text))} caratteri'}{timing}")   # 1.198: mai una nota nel log
    row = last_sessions().get(str(cmd.get("session") or "")) or {}
    # 17/10/2026: le letture (PASSIVE_OPS) non vanno nel registro: non cambiano niente, e ogni apertura della chat ne
    # scriveva una riga; un errore resta nel log e nelle osservazioni
    if str(cmd.get("op") or "") not in PASSIVE_OPS:
        ledger_write("watch-cmd", op=str(cmd.get("op") or ""), name=str(cmd.get("session") or ""), by=by, ok=bool(ok),
                     text=str(text)[:200], session_id=row.get("id") or "", account=row.get("account") or "")
    if not ok and not normal_state(text):   # osservazioni (23/09): un comando del polso fallito finisce nella casella di supervisor (claude-observe); 22/11: gli stati normali no
        try:
            obs = _observe()
            obs.record_external("relay", f"relay {cmd.get('op') or ''}", scrub_names(str(text), str(cmd.get("session") or "")),
                                str(cmd.get("session") or ""))
        except Exception:   # noqa: BLE001 — un'informazione in piu': mai far cadere il comando
            pass
    # 30/09 (dal vivo): la push sincrona dopo OGNI comando costava ~6 s, anche dopo una lettura della chat, e i prompt
    # restavano in fila dietro le letture fino a scadere sul telefono. Le letture non cambiano lo stato: niente push;
    # gli altri comandi la chiedono in background (debounce) e il daemon passa subito al comando dopo
    if str(cmd.get("op") or "") not in PASSIVE_OPS:
        try:
            push_async()
        except OSError as e:
            log(f"push dopo il comando FAILED: {e}")
    if not active and ok and not cmd.get("_local") and str(text).lstrip()[:1] in ("{", "["):
        # 1.135 (11/11, supervisor-relay-peso-firebase-11-11): ogni lettura riuscita porta `etag`, l'impronta del suo testo;
        # (solo sul bus, solo le pagine JSON: in locale non costa niente, e un testo come «file ready» non e' una pagina);
        # un Cmd che rimanda l'etag dell'ultima risposta avuta riceve, se il testo e' lo stesso, `unchanged: true` e un
        # testo vuoto: l'app tiene quello che ha. Le letture dell'app ogni 30 s sono il grosso del traffico di Firebase
        tag = etag_of(text)
        extra = dict(extra, etag=tag)
        if str(cmd.get("etag") or "") == tag:
            text, extra["unchanged"] = "", True
    return {"id": cid, "ok": bool(ok), "text": str(text), **extra, "at": int(time.time())}


# ------------------------------------------------------------------ web app e API locale (1.35)
W = None   # cm-relay-web, caricato solo quando serve


def web_cfg():
    return R.get("web") or {}


class LocalApi:
    """Quello che cm-relay-web chiede al relay: la copia locale di stato ed eventi, i comandi, file e allegati."""

    def state_stamp(self):
        try:
            st = (rdir() / "local" / "state.json").stat()
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def state(self):
        st = read_json(rdir() / "local" / "state.json", None)
        if st is None:   # appena acceso: il primo battito arriva entro un minuto, si anticipa
            try:
                push_async("web")
            except OSError:
                pass
        return st

    def events(self, since):
        evs = [e for e in read_json(rdir() / "local" / "events.json", {}).values() if float(e.get("ts") or 0) > since]
        return sorted(evs, key=lambda e: str(e.get("key") or ""), reverse=True)

    def cmd(self, cmd):
        cmd = dict(cmd)
        cmd["id"] = str(cmd.get("id") or "") or str(uuid.uuid4())
        cmd["_local"] = True
        cmd.setdefault("device", "web")   # 1.36: senza device e' la web app; 1.183: «pc» = un pannello sul desktop
        cmd.setdefault("by", "pc" if cmd["device"] == "pc" else "web")
        return run_cmd(cmd)

    _tails = {}   # id → l'ultimo corpo di /api/tail, finche' tx non cambia

    def tail(self, sid):
        """1.70: il corpo di /tail/<id> per la API locale, o None se la sessione non e' viva o non ha trascrizione."""
        hit = read_json(rdir() / "local" / "tail-paths.json", {}).get(sid)
        if not hit:
            return None
        try:
            st = os.stat(hit["path"])
        except (OSError, KeyError, TypeError):
            return None
        old = self._tails.get(sid)
        if old and old["tx"] == f"{st.st_size}-{st.st_mtime_ns}":
            return old
        body = tail_body(hit.get("session") or sid, sid, hit["path"], st, time.time())
        self._tails[sid] = body
        return body

    def file(self, fid):
        p = rdir() / "local" / "file" / f"{fid}.json"
        if not p.is_file() or time.time() - p.stat().st_mtime > SHARE_TTL_S:
            return None
        return read_json(p, None)

    def share(self, sid, blob):
        d = local_dir("share")
        (d / f"{sid}.bin").write_bytes(blob["data"])
        os.chmod(d / f"{sid}.bin", 0o600)
        write_json(d / f"{sid}.json", {"mime": blob["mime"], "name": blob.get("name"), "size": len(blob["data"])})


def web_start():
    """Dentro `relay serve`, se relay.web.enabled: la porta occupata non ferma il daemon del bus."""
    global W
    w = web_cfg()
    if not w.get("enabled"):
        return None
    W = W or _load("cm-relay-web")
    try:
        srv = W.start(int(w.get("port") or 8765), W.load_token(rdir()), cm.expand(w["dir"]) if w.get("dir") else "", LocalApi(),
                      str(R.get("web_app_url", WEB_APP_URL) or ""), rdir() / "web-cache")
    except OSError as e:
        log(f"web: porta {w.get('port')} non disponibile ({e})")
        return None
    log(f"web: http://127.0.0.1:{srv.server_address[1]}/")
    return srv


def reload_relay_cfg():
    global CFG, R
    try:
        CFG = cm.load(warn=False)
        R = CFG["relay"]
    except (OSError, ValueError, KeyError):
        pass


def web_enable_local():
    """`relay web` senza Firebase e col relay spento: relay.enabled e relay.web.enabled a true nel config in uso (il
    resto del file com'e'), e R ricaricato. Solo quando relay.firebase_url e' vuoto: un relay spento apposta resta spento."""
    global CFG, R
    target = cm.config_path()
    try:
        raw = json.loads(target.read_text()) if target.is_file() else {}
    except ValueError:
        raw = {}
    relay = raw.get("relay") if isinstance(raw.get("relay"), dict) else {}
    relay["enabled"] = True
    relay["web"] = dict(relay.get("web") if isinstance(relay.get("web"), dict) else {}, enabled=True)
    raw["relay"] = relay
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n")
    CFG = cm.load(warn=False)
    R = CFG["relay"]


def browser_opener():
    """Il programma che apre un indirizzo nel browser: CM_RELAY_OPEN (le prove), su macOS `open` (12/11, dal collega su
    Mac: «nessun programma per aprire il browser (xdg-open)»), altrove xdg-open, su ChromeOS garcon-url-handler."""
    if os.environ.get("CM_RELAY_OPEN"):
        return os.environ["CM_RELAY_OPEN"]
    if sys.platform == "darwin":
        return shutil.which("open") or ("/usr/bin/open" if os.path.exists("/usr/bin/open") else None)
    return shutil.which("xdg-open") or shutil.which("garcon-url-handler")


def web(rest):
    """`relay web [--no-open]`: l'indirizzo della web app locale col token; lo apre nel browser (xdg-open, su
    ChromeOS il Chrome vero) se il daemon la sta servendo."""
    global W
    w = web_cfg()
    if not w.get("enabled") or not R.get("enabled"):
        if R.get("enabled") or not local_only():
            if not w.get("enabled"):
                print(M("relay.web_disabled")); return 2
            print(M("relay.disabled")); return 2
        web_enable_local()   # 13/10: la prova da un minuto, senza Firebase — accende relay e web nel config
        print(M("relay.web_local_on", path=str(cm.config_path())))
        w = web_cfg()
    W = W or _load("cm-relay-web")
    port = int(w.get("port") or 8765)
    link = W.url(port, W.load_token(rdir()))
    if not serve_alive():
        ensure()
    print(link)
    if "--no-open" not in rest:
        opener = browser_opener()
        if opener:
            subprocess.Popen([opener, link], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        else:
            print(M("relay.web_no_opener"), file=sys.stderr)
    return 0


# 22/11/2026 (supervisor-note-rumore-22-11): un'op che non riesce perche' lo stato e' quello normale non e' un difetto e
# non va fra le note di errore di observe: il 22/11 erano 656 note in 220 gruppi, quasi tutte cosi' («no transcript yet
# for X» mentre la sessione parte, «X is not running», una domanda gia' risposta, «master is busy»), e i difetti veri ci
# sparivano in mezzo. Il testo all'app e il log restano com'erano. Si riconoscono dalle chiavi dei messaggi, in ogni lingua
# che il relay puo' parlare, e dal prefisso «relay <op> » che aggiunge fail_line. Le note gia' raccolte di questo tipo si
# chiudono (done, noise) una volta, al primo avvio del demone con questa versione (tidy_noise_notes).
NORMAL_STATE_KEYS = (
    "relay.cmd_attesa_gone", "relay.cmd_not_running", "relay.cmd_interrupt_gone", "relay.cmd_transcript_missing",
    "relay.cmd_transcript_none", "relay.cmd_transcript_no_sid", "relay.cmd_transcript_unknown", "relay.cmd_nothing_to_stop",
    "interrupt.nothing", "interrupt.not_running", "relay.cmd_prompt_duplicate", "relay.cmd_prova_gone",
    "relay.cmd_prova_unknown", "relay.cmd_slash_busy", "relay.cmd_reopen_alive", "relay.cmd_attention_unknown",
    "relay.cmd_night_empty",
    # 26/11/2026 (supervisor-issue4-osservazioni-26-11): la domanda cambiata dopo la risposta (niente premuto), un file che la conversazione
    # nomina ma che non c'e' piu' sul disco, un suggerimento accettato con la master chiusa (resta nella lista)
    "relay.cmd_question_changed", "relay.cmd_file_gone", "relay.cmd_suggestion_master_closed",
    "relay.cmd_show_path_gone",
)
NORMAL_STATE_LITERALS = ("empty prompt", "no night report yet")
_NORMAL_RE = []


def normal_state(text):
    if not _NORMAL_RE:
        pats = set()
        for lang in ("en", "it", str(CFG.get("language") or "en")):
            try:
                table = cm.messages(lang)
            except (OSError, ValueError):
                continue
            for k in NORMAL_STATE_KEYS:
                t = table.get(k)
                if t:
                    pats.add(re.sub(r"\\{[a-z_]+\\}", ".+?", re.escape(t)))
        pats.update(re.escape(x) for x in NORMAL_STATE_LITERALS)
        _NORMAL_RE.append(re.compile(r"(?:relay [a-z_]+ )?(?:" + "|".join(sorted(pats)) + ")", re.S))
    return bool(_NORMAL_RE[0].fullmatch(str(text or "").strip()))


# 26/11/2026 (supervisor-issue4-osservazioni-26-11): la #4, il rapporto di claude-observe dal Mac di un collega, portava nel testo pubblico i
# nomi delle sessioni, che sono domini di clienti («… not closed: it is attached to the PC», «no session …»): observe
# generalizza solo quelli fra «». Prima di registrare, il nome della sessione del comando diventa <session>, ovunque
# nel testo; le note gia' raccolte si ripuliscono una volta (scrub_note_names). Solo quel nome: quelli di tutte le
# sessioni prenderebbero anche parole del testo come «supervisor».
SESSION_MARK = "<session>"


def known_names(*extra):
    names = {str(x) for x in extra if x}
    for n in list(names):
        names.add(n.rsplit(":", 1)[-1])   # win:beta → anche beta
    return sorted((n for n in names if len(n) >= 2 and n != SESSION_MARK), key=len, reverse=True)


def scrub_names(text, *extra):
    out = str(text or "")
    for n in known_names(*extra):
        out = re.sub(r"(?<![\w.-])" + re.escape(n) + r"(?![\w-]|\.\w)", SESSION_MARK, out)
    return out


def scrub_note_names():
    """Una volta per casella: nelle note di supervisor non ancora mandate i nomi delle sessioni (quello della
    sessione del comando, nel campo project) diventano <session>. Torna quante note sono cambiate, o None se era gia' fatto."""
    flag = rdir() / "notes-names-scrubbed"
    if flag.exists():
        return None
    try:
        obs = _observe()
        if not obs.tools():
            return None
        n = 0
        with obs.Box(obs.TOOL["name"]) as box:
            for x in box.recs:
                if x.get("status") == "reported":
                    continue
                proj = str(x.get("project") or "")
                proj = "" if "/" in proj or "\\" in proj else proj   # una cartella, non un nome di sessione
                changed = False
                for d in [x] + [e for e in (x.get("examples") or []) if isinstance(e, dict)]:
                    for f in ("error", "key", "call", "error_raw"):
                        if isinstance(d.get(f), str):
                            new = scrub_names(d[f], proj)
                            if new != d[f]:
                                d[f], changed = new, True
                n += changed
        flag.write_text(f"{int(time.time())} {n}\n")
        log(f"note: nomi delle sessioni tolti da {n} note")
        return n
    except Exception as e:   # noqa: BLE001 — una pulizia: mai far cadere il demone
        log(f"note: pulizia dei nomi FAILED: {e}")
        return None


def _observe():
    spec = importlib.util.spec_from_file_location("cm_observe", HERE.parent / "observe" / "observe.py")
    obs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obs)
    return obs


def tidy_noise_notes():
    """Una volta per casella: le note del relay ancora aperte che sono stati normali diventano done con noise. Torna
    quante, o None se era gia' fatto o la casella non si apre (riprova al prossimo avvio)."""
    flag = rdir() / "notes-noise-tidied"
    if flag.exists():
        return None
    try:
        obs = _observe()
        if not obs.tools():
            return None
        n = 0
        with obs.Box(obs.TOOL["name"]) as box:
            for x in box.recs:
                if x.get("source") == "relay" and x.get("status") not in ("done", "reported") and normal_state(x.get("error")):
                    x["status"], x["noise"] = "done", "relay-normal-state"
                    n += 1
        flag.write_text(f"{int(time.time())} {n}\n")
        log(f"note: {n} stati normali del relay chiusi come rumore")
        return n
    except Exception as e:   # noqa: BLE001 — una pulizia: mai far cadere il demone
        log(f"note: pulizia del rumore FAILED: {e}")
        return None


def serve():
    if not R.get("enabled"):
        print(M("relay.disabled")); return 2
    lock = open(str(rdir() / "serve.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print(M("relay.serve_locked")); log("serve: lock preso da un altro serve, esco"); return 4
    serve_pid_path().write_text(str(os.getpid()))
    global MEMO_ON
    MEMO_ON = True   # 29/10: la memoria delle letture vale solo nel demone
    malloc_setup()   # prima dei thread
    started = time.time()
    import signal

    def _stop(*_):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, _stop); signal.signal(signal.SIGINT, _stop)
    log(f"serve: avvio pid {os.getpid()}")
    tidy_noise_notes()   # 22/11: le note di stati normali raccolte prima, chiuse una volta
    scrub_note_names()   # 26/11: i nomi delle sessioni fuori dalle note raccolte prima
    search_warm_async()   # 04/10: la prima ricerca dal telefono trova la cache gia' piena
    push_request("serve")   # all'avvio una push, poi quelle chieste da hook, cron e comandi
    worker = PushWorker()
    worker.start()
    CloseWatcher().start()   # 02/12 (sup-chiusure-rapide-02-12): le chiusure armate ogni secondo, non solo dopo una push
    if not local_only():
        ResultSweeper().start()   # 11/11: gli esiti escono da Firebase RESULT_TTL_S dopo
        GuestStream().start()     # 12/12: i comandi degli ospiti, su gcmd (cm-relay-guest)
        InvitePoller().start()    # 12/12: gli inviti aperti, ogni 2 s
    web_srv = web_start()   # 1.35: la web app e l'API locale, se relay.web.enabled
    done = list(read_json(rdir() / "done-cmds.json", []))
    lanes = None
    st_ = {"pid": os.getpid(), "started": started, "last_cmd_ts": None, "last_cmd": "", "served": 0, "reconnects": 0,
           "code": code_print()}   # 08/10: l'impronta del codice con cui gira, per `ensure`
    # subito su file: finche' lo stream regge il ciclo non torna qui, e `relay status` mostrerebbe i numeri del
    # processo precedente (visto dal vivo il 14/09: «46 riconnessioni» su un daemon appena avviato)
    try:
        serve_status_path().write_text(json.dumps(st_))
    except OSError:
        pass
    tries = 0

    def _served(cid):
        st_["last_cmd_ts"] = time.time(); st_["last_cmd"] = cid; st_["served"] += 1
        try:
            serve_status_path().write_text(json.dumps(st_))
        except OSError:
            pass
    try:
        while local_only():   # 13/10: solo la web app locale; i comandi arrivano dall'API su 127.0.0.1
            time.sleep(30)
            reload_relay_cfg()   # dopo `relay setup` il bus parte senza riavviare il daemon
        while True:
            try:
                url = f"{base_url()}/cmd.json?{urllib.parse.urlencode({'access_token': token()})}"
                req = urllib.request.Request(url, headers={"Accept": "text/event-stream", "Cache-Control": "no-cache"})
                # 03/11/2026 (supervisor-relay-stream-muto-03-11): Firebase manda un keep-alive ogni 30 s (misurato: 30,0 s
                # esatti). Il limite era serve_timeout_s 50 + 40 = 90 s di silenzio: uno stream rimasto aperto ma muto
                # (18 volte dal 02/11) teneva i comandi fuori fino a 84 s. Ora si riapre al primo keep-alive mancato
                # (piu' un margine): i comandi scritti nel frattempo arrivano col `put` iniziale della riconnessione
                with urllib.request.urlopen(req, timeout=float(R.get("stream_silence_s") or STREAM_SILENCE_S)) as resp:
                    if tries:
                        log("serve: riconnesso")
                    tries = 0
                    if lanes is None:
                        lanes = CmdLanes(done, _served)
                    for ev, payload in sse_lines(resp):
                        arrived = time.time()
                        if ev == "auth_revoked":
                            log("serve: auth_revoked, nuovo token"); (rdir() / "token.json").unlink(missing_ok=True); break
                        lanes.put(commands_from(ev, payload), arrived)   # 03/11: lo stream legge e smista, non esegue
            except urllib.error.HTTPError as e:
                if e.code == 401:
                    (rdir() / "token.json").unlink(missing_ok=True)
                delay = BACKOFF[min(tries, len(BACKOFF) - 1)]; tries += 1; st_["reconnects"] += 1
                log(f"serve: HTTP {e.code}, riconnessione fra {delay}s"); time.sleep(delay)
            except (urllib.error.URLError, OSError, ValueError, RelayError) as e:
                delay = BACKOFF[min(tries, len(BACKOFF) - 1)]; tries += 1; st_["reconnects"] += 1
                log(f"serve: rete assente ({str(e)[:80]}), riconnessione fra {delay}s"); time.sleep(delay)
            try:
                serve_status_path().write_text(json.dumps(st_))
            except OSError:
                pass
    finally:
        log("serve: stop")
        if lanes:
            lanes.close()
        worker.stop.set()
        if web_srv:
            web_srv.stop()
        try:
            serve_pid_path().unlink()
        except OSError:
            pass
        try:
            fcntl.flock(lock, fcntl.LOCK_UN)
        finally:
            lock.close()
    return 0


# 28/10: anche cm-system.py, che il demone tiene caricato (1.90) — senza, la 0.8.76 restava fuori fino al riavvio
# 24/11/2026 (supervisor-relay-256kb-24-11): anche le due parti nuove, eseguite nel namespace del relay come cm-relay-cmds.py
CODE_FILES = ("cm-relay.py", "cm-relay-cmds.py", "cm-relay-guest.py", "cm-relay-sessions.py", "cm-relay-measure.py", "cm-relay-state.py", "cm-relay-crypto.py", "cm-relay-web.py", "cm-core.py", "cm-chat-files.py", "cm-diff.py", "cm-system.py", "cm-plugins.py", "cm-kpi.py", "cm-webpush.py", "cm-showpath.py", "cm-notes.py", "cm-elicit.py")
STALE_S = 180
# 17/11/2026 (supervisor-avvisi-telegram-17-11): la guardia spinge a STALE_S, ma su Telegram va solo un guasto che dura da
# relay.alarm_after_s (15 minuti): il 17/11 fino alle 12:14 nove «stato fermo da 3 min» che la guardia risolveva da sola
ALARM_AFTER_S = 900


def alarm_after_s():
    try:
        return float(R.get("alarm_after_s", ALARM_AFTER_S))
    except (TypeError, ValueError):
        return ALARM_AFTER_S


def app_link():
    return str(R.get("web_app_url") or "").rstrip("/") or "-"


def code_print():
    """L'impronta del codice del relay su disco (dimensione e data dei file che il demone carica): se il demone vivo ne
    ha una diversa, gira con codice vecchio (08/10: 62 minuti di stato fermo, cron e hook gia' col codice nuovo)."""
    out = []
    for n in CODE_FILES:
        try:
            st = (HERE / n).stat()
            out.append(f"{n}:{st.st_size}:{st.st_mtime_ns}")
        except OSError:
            pass
    return ";".join(out)


def guard_path():
    return rdir() / "guard.json"


def _hm(t):
    return time.strftime("%H:%M", time.localtime(t))


def guard(now=None):
    """08/10 (chiesto dal maintainer dopo lo stato fermo dalle 10:47 alle 11:49): la guardia che `ensure` fa ogni minuto.
    Se l'ultimo stato pubblicato ha piu' di STALE_S, push diretta con origine «guardia»; se il lock delle push e' preso
    da piu' di STALE_S, non aspetta e lo dice. Un guasto si avvisa una volta su Telegram appena visto e, quando lo stato
    riparte, con l'evento `relay_stale` (1.45) che dice da quando, perche' e come si e' sbloccato."""
    now = now or time.time()
    g = read_json(guard_path(), {})
    last = read_json(rdir() / "last-state.json", {})
    pub = float((last.get("state") or {}).get("published_at") or last.get("pushed_at") or 0)
    if not pub:
        return
    if now - pub <= STALE_S:
        if g.get("since"):
            cause = g.get("cause") or "push"
            body = M(f"relay.stale_{cause}", since=_hm(g["since"]), at=_hm(g.get("fixed_at") or pub),
                     lock=int((now - float(g.get("lock_since") or now)) // 60)) + " " + M("relay.stale_ok")
            try:
                emit("relay_stale", M("relay.stale_title", min=max(1, int((pub - g["since"]) // 60))), body)
            except Exception as e:   # noqa: BLE001 — l'avviso in piu' non deve far cadere la guardia
                log(f"guardia: evento relay_stale non mandato ({str(e)[:120]})")
            guard_path().unlink(missing_ok=True)
        elif g and now - float(g.get("restarted_at") or 0) > 600:
            guard_path().unlink(missing_ok=True)
        return
    g.setdefault("since", pub)
    g.setdefault("cause", "push")
    lock = open(str(rdir() / "push.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        busy = False
        fcntl.flock(lock, fcntl.LOCK_UN)
    except OSError:
        busy = True
    finally:
        lock.close()
    if busy:
        g.setdefault("lock_since", now)
        if now - float(g["lock_since"]) > STALE_S:
            g["cause"] = "lock"
            log(f"guardia: stato fermo da {int(now - pub)} s, lock delle push occupato da {int(now - g['lock_since'])} s")
    else:
        g.pop("lock_since", None)
        log(f"guardia: stato fermo da {int(now - pub)} s, push diretta")
        try:
            push(origin="guardia")
            g["fixed_at"] = time.time()
        except Exception as e:   # noqa: BLE001
            log(f"push (guardia) FAILED: {str(e)[:200]}")
    if not g.get("told") and now - float(g["since"]) >= alarm_after_s():
        # due righe: cosa e dove, poi cosa fare col link all'app (17/11)
        text = M("relay.alarm_stale", min=int((now - g["since"]) // 60), since=_hm(g["since"])) + "\n" + M(
            f"relay.alarm_stale_do_{g['cause']}", lock=int((now - float(g.get("lock_since") or now)) // 60), link=app_link())
        try:
            _load("cm-bot").send(text, watch_quiet=False)
        except Exception as e:   # noqa: BLE001 — senza bot resta il log e, alla ripresa, l'evento
            log(f"guardia: avviso Telegram non mandato ({str(e)[:120]})")
        g["told"] = True
    write_json(guard_path(), g)


def ensure():
    # 1.95 (29/10): l'ultima versione di plugin e skill, al piu' ogni plugins.check_hours ore, staccato e con nice
    try:
        if plugins_check_due():
            plugins_check_spawn()
    except Exception:   # noqa: BLE001
        pass
    # 28/10/2026: ogni minuto, i claude rimasti senza il loro tmux si segnano e passati sessions.orphan_grace_s si
    # chiudono (cm-sessions.py --reap-orphans): staccato, la scaletta HUP/TERM/KILL non ferma il battito
    try:
        subprocess.Popen([sys.executable, str(Path(__file__).resolve().parent / "cm-sessions.py"), "--reap-orphans"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass
    if not R.get("enabled"):
        return 0
    pid = serve_alive()
    if pid:
        code = read_json(serve_status_path(), {}).get("code")
        if not code or code == code_print():
            print(M("relay.serve_alive", pid=pid))
            guard()
            return 0
        # il demone gira con il codice di prima: cron e hook usano gia' quello nuovo (08/10, 62 minuti di stato fermo)
        log(f"serve: riavviato, codice cambiato (pid {pid})")
        g = read_json(guard_path(), {})
        g.update(cause="code", restarted_at=time.time())
        write_json(guard_path(), g)
        serve_stop()
    lp = rdir() / "relay.log"
    with open(lp, "a") as out:
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "serve"], stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                         start_new_session=True, env=os.environ.copy())
    for _ in range(30):
        time.sleep(0.1)
        if serve_alive():
            break
    pid = serve_alive()
    print(M("relay.serve_started", pid=pid) if pid else M("relay.serve_stopped"))
    return 0 if pid else 1


def crontab_read():
    return subprocess.run([os.environ.get("CM_CRONTAB_CMD", "crontab"), "-l"], capture_output=True, text=True).stdout


def crontab_write(text):
    subprocess.run([os.environ.get("CM_CRONTAB_CMD", "crontab"), "-"], input=text, text=True, check=True)


def cron_lines():
    shim = cm.home() / ".local" / "bin" / "supervisor"
    # 08/10 (fase 1): il battito e' un `touch` della richiesta, senza avviare Python; la push la fa il demone
    req = rdir() / "push-req" / "cron"
    return [f"* * * * * {shim} relay ensure >/dev/null 2>&1", f"* * * * * mkdir -p {req.parent} && touch {req} # supervisor relay battito"]


def install():
    if not R.get("enabled"):
        print(M("relay.disabled")); return 2
    cur = crontab_read()
    lines = [l for l in cur.splitlines() if "supervisor relay" not in l]
    lines += ["# supervisor relay: l'orologio (ascolto dei comandi, battito di /state ogni minuto)"] + cron_lines()
    crontab_write("\n".join(lines) + "\n")
    print(M("relay.cron_installed", s=int(R.get("heartbeat_s") or 60)))
    cron_disk_access()
    ensure()
    return 0


# 13/11/2026 (supervisor-push-falliti-13-11): su macOS i processi avviati da cron non entrano in Desktop, Documenti e
# Download finche' /usr/sbin/cron non ha l'Accesso completo al disco. Il demone avviato a mano dal terminale legge; quello
# che cron rialza dopo un riavvio no. `relay install` lo dice e lo prova con un job di cron vero, che elenca la cartella
# dei progetti una volta: l'esito resta in <relay.dir>/cron-probe.json per `doctor`.
CRON_PROBE_WAIT_S = 75
CRON_PROBE_MARK = "supervisor cron-probe"


def cron_probe_path():
    return rdir() / "cron-probe.json"


def cron_probe(root, wait=None):
    """(True, '') se cron legge `root`, (False, errore) se no, (None, '') se il job non ha risposto entro `wait` secondi."""
    import shlex
    wait = float(os.environ.get("CM_CRON_PROBE_WAIT_S") or wait or CRON_PROBE_WAIT_S)
    out, rc = rdir() / "cron-probe.out", rdir() / "cron-probe.rc"
    for f in (out, rc):
        f.unlink(missing_ok=True)
    line = f"* * * * * /bin/ls {shlex.quote(root)} >/dev/null 2>{shlex.quote(str(out))}; echo $? >{shlex.quote(str(rc))} # {CRON_PROBE_MARK}"
    crontab_write(crontab_read().rstrip("\n") + "\n" + line + "\n")
    got = None
    try:
        end = time.time() + wait
        while time.time() < end:
            try:
                got = rc.read_text().strip() or None
            except OSError:
                got = None
            if got:
                break
            time.sleep(0.5)
    finally:
        crontab_write("\n".join(l for l in crontab_read().splitlines() if CRON_PROBE_MARK not in l) + "\n")
    if not got:
        return None, ""
    try:
        err = S.one_line(out.read_text(errors="replace"))[:200]
    except OSError:
        err = ""
    for f in (out, rc):
        f.unlink(missing_ok=True)
    return (True, "") if got == "0" else (False, err or f"ls: exit {got}")


def cron_disk_access():
    """Su macOS con la cartella dei progetti sotto una cartella protetta: avvisa e verifica. Altrove non fa nulla."""
    folder = tcc_folder()
    if not folder:
        cron_probe_path().unlink(missing_ok=True)
        return None
    root = projects_root()
    wait = int(float(os.environ.get("CM_CRON_PROBE_WAIT_S") or CRON_PROBE_WAIT_S))
    print(M("relay.cron_tcc_check", folder=folder, s=wait), flush=True)
    try:
        ok, err = cron_probe(root)
    except (OSError, subprocess.SubprocessError) as e:
        ok, err = None, str(e)
    write_json(cron_probe_path(), {"at": time.time(), "ok": ok, "error": err, "root": root, "folder": folder})
    print(M("relay.cron_tcc_ok") if ok else M("relay.cron_tcc_fail", root=root, error=err) if ok is False else M("relay.cron_tcc_unknown", s=wait), flush=True)
    return ok


def uninstall():
    if serve_stop():
        print(M("relay.serve_stopped"))
    cur = crontab_read()
    if "supervisor relay" in cur:
        lines = [l for l in cur.splitlines() if "supervisor relay" not in l]
        crontab_write("\n".join(lines) + ("\n" if lines else ""))
        print(M("relay.cron_removed"))
    return 0


def off():
    """Pausa: ferma il daemon (il cron resta; `ensure` lo rialza al prossimo minuto solo se relay.enabled)."""
    print(M("relay.serve_stopped") if serve_stop() else M("relay.serve_alive", pid=0).split("(")[0].strip())
    return 0


def status():
    pid = serve_alive()
    last = read_json(rdir() / "last-state.json", {})
    st_ = read_json(serve_status_path(), {})
    serve_s = (f"VIVO pid {pid}, comandi {st_.get('served', 0)}, riconnessioni {st_.get('reconnects', 0)}" if pid else "fermo")
    print(M("relay.status", state="abilitato" if R.get("enabled") else "spento", url=R.get("firebase_url") or "-",
            key="ok" if C.load_key(rdir()) else "assente (relay pair)", sa="ok" if sa_path().is_file() else f"assente ({sa_path()})",
            serve=serve_s, last=(time.strftime("%H:%M:%S", time.localtime(last["pushed_at"])) if last.get("pushed_at") else "-"),
            cron="yes" if "supervisor relay" in crontab_read() else "no"))
    # 13/11 (supervisor-push-falliti-13-11): «serve: VIVO» e l'ultima push non dicevano che ogni push falliva
    pf = push_fails()
    if pf.get("last_at"):
        now = time.time()
        print(M("relay.status_error", at=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(pf["last_at"])), error=pf.get("error") or "?",
                hour=len([t for t in (pf.get("recent") or []) if isinstance(t, (int, float)) and now - t < 3600]), streak=int(pf.get("n") or 0)))
    return 0


# ------------------------------------------------------------------ misure (fase 0, 07/10)
# in cm-relay-measure.py (24/11/2026, supervisor-relay-256kb-24-11: ogni file del plugin sotto i 256 KiB della directory), eseguito qui nello stesso namespace
_PART_MEASURE = HERE / "cm-relay-measure.py"
exec(compile(_PART_MEASURE.read_text(encoding="utf-8"), str(_PART_MEASURE), "exec"))


# ------------------------------------------------------------------ CLI
def main(argv):
    cmd = argv[0] if argv else ""
    rest = argv[1:]
    if cmd == "push":
        if "--dry-run" in rest:
            try:
                push(dry_run=True)
            except (subprocess.TimeoutExpired, OSError) as e:
                print(str(e), file=sys.stderr); return 1
            return 0
        if not R.get("enabled"):
            print(M("relay.disabled")); return 2
        origin = rest[rest.index("--origin") + 1] if "--origin" in rest and rest.index("--origin") + 1 < len(rest) else ""
        if "--delayed" in rest:
            return push_delayed(rest[rest.index("--delayed") + 1], origin or "?")
        if "--async" in rest:
            push_async(origin or "cron"); return 0
        try:
            st = push()
        except (RelayError, urllib.error.URLError, OSError, ValueError) as e:
            print(f"relay push: {e}", file=sys.stderr); log(f"push FAILED: {e}"); return 1
        print(M("relay.pushed", n=len(st["sessions"])))
        return 0
    if cmd == "stats":
        return stats(rest)
    if cmd == "closes":   # 02/12 (sup-chiusure-rapide-02-12): le chiusure dall'app fase per fase
        return closes(rest)
    if cmd == "published-refresh":   # 1.75: lanciato da published_cached, staccato
        return published_refresh()
    if cmd == "results-scan":   # 1.106: lanciato da results_summary, staccato
        return results_scan()
    if cmd == "turn-failed":   # 1.61: lanciato dall'hook di StopFailure, in background
        return turn_failed(rest[0], rest[1] if len(rest) > 1 else "") if rest and R.get("enabled") else 0
    if cmd == "quota-limit":   # 1.58: lanciato dall'hook di StopFailure, in background
        return quota_limit(rest[0], rest[1] if len(rest) > 1 else "", rest[2] if len(rest) > 2 else "", rest[3] if len(rest) > 3 else None) \
            if rest and R.get("enabled") else 0
    if cmd == "task-check":   # 1.57: lanciato dall'hook di Stop, in background
        return task_check(rest[0]) if rest and R.get("enabled") else 0
    if cmd == "setup":   # il progetto Firebase, guidato (R2, 24/09): la sua CLI, non cryptography ne' crontab
        return _load("cm-relay-setup").main(rest)
    if cmd == "pair" and "--revoke" in rest:
        # 24/10 (la master, per il dispositivo «Studio»): la revoca dal PC, la stessa dell'op unpair dell'app
        i = rest.index("--revoke")
        if i + 1 >= len(rest) or len(rest) != 2:
            print(M("relay.pair_usage"), file=sys.stderr); return 2
        try:
            ok, text = unpair(rest[i + 1])
        except (RelayError, urllib.error.URLError, OSError, ValueError) as e:
            print(f"relay pair --revoke: {e}", file=sys.stderr); return 1
        print(text, file=sys.stdout if ok else sys.stderr)
        return 0 if ok else 1
    if cmd == "pair":
        # 04/10 (dall'app): `pair --help` avviava un pairing vero. L'aiuto, e un argomento sconosciuto, prima di tutto
        known, i = {"--text", "--add", "--web"}, 0
        while i < len(rest):
            if rest[i] == "--timeout" and i + 1 < len(rest):
                i += 2; continue
            if rest[i] in ("-h", "--help") or rest[i] not in known:
                print(M("relay.pair_usage"), file=sys.stdout if rest[i] in ("-h", "--help") else sys.stderr)
                return 0 if rest[i] in ("-h", "--help") else 2
            i += 1
    if cmd in ("pair", "install"):
        # prima di chiedere o scrivere qualcosa: le dipendenze che finora si scoprivano solo come
        # errore (ImportError di cryptography, crontab assente). Esce 5 con il comando da lanciare.
        if not R.get("enabled"):
            print(M("relay.disabled")); return 2
        missing = cm.relay_deps_missing(cm.Machine(), os.environ.get("CM_CRONTAB_CMD", "crontab"))
        if cmd == "install" and local_only():   # 11/11: la web app locale non cifra niente: basta crontab
            missing = [d for d in missing if d != "crypto"]
        if missing:
            for dep in missing:
                print(M(f"relay.dep_{dep}_missing"), file=sys.stderr)
            return 5
    if cmd == "pair":
        tmo = float(rest[rest.index("--timeout") + 1]) if "--timeout" in rest else None
        try:
            return pair(tmo, text="--text" in rest, add="--add" in rest, web="--web" in rest)
        except (RelayError, urllib.error.URLError, OSError, ValueError) as e:
            print(f"relay pair: {e}", file=sys.stderr); return 1
    if cmd == "serve":
        return serve()
    if cmd == "web":
        return web(rest)
    if cmd == "ensure":
        rc = ensure()
        try:   # 1.63: dal cron ogni minuto, i messaggi programmati per le sessioni ferme (senza voci in coda: niente)
            qd = Path(cm.expand(CFG["state_dir"])) / "queue"
            if qd.is_dir() and any(qd.iterdir()):
                run_cm("queue", "--due", timeout=300)
        except (OSError, subprocess.TimeoutExpired):
            pass
        return rc
    if cmd == "status":
        return status()
    if cmd == "usage":   # 11/11: quanto il relay pesa su Firebase oggi (--json per il monitoraggio della master)
        return usage_cmd(rest)
    if cmd == "results-prune":   # 11/11: le voci vecchie di /result, solo su scelta del maintainer
        return results_prune(rest)
    if cmd == "install":
        return install()
    if cmd == "uninstall":
        return uninstall()
    if cmd == "off":
        return off()
    print(M("relay.usage"), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
