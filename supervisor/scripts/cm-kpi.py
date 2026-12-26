#!/usr/bin/env python3
"""supervisor kpi — i numeri per le viste KPI dell'app (contratto 1.96, 29/10/2026).

Proposte del 25/10 (mockup in supervisor-app, docs/proposte/2026-10-25-kpi/), approvate dal maintainer alle 21:47 per
dopo il rinnovo della quota del 29/10. Un blocco per proposta, tutto da file locali, senza modello:

  kpi_tasks           (8)  i compiti aperti: quanti, quanti aspettano la persona, fermi, chiusi oggi; per compito eta',
                           tentativi del controllo spesi (risultati rossi) su attempts_max, chi aspetta
  kpi_checks_week     (9)  i controlli dei compiti degli ultimi 7 giorni, verdi e rossi per giorno
  kpi_turns_today     (10) per sessione viva, i turni di oggi: inizio, fine, esito, token (input, scrittura in cache,
                           output) e letture dalla cache, dall'usage della trascrizione
  kpi_health          (12) la latenza dalla push alla lettura sul dispositivo (ultima ora), le sessioni di questo PC
                           sul tetto sessions.max_sessions, carico e memoria degli altri host
  kpi_suggestions_7d  (13) come sono finiti i suggerimenti degli ultimi 7 giorni
  kpi_waits           (17) chi aspetta la persona adesso e da quando; la mediana dei minuti d'attesa per giorno

fd_runs (contratto 1.178, 15/12/2026, la tile Token Budget della home affectUI) sta fuori da collect, con un'op sua:
gli ultimi 30 budget chiusi di fable-director (eventi task_close della sua telemetria, letta in sola lettura).

Le attese si registrano da oggi (record_waits, a ogni push): inizio e fine di ogni domanda, permesso o needs-you per
sessione in <relay>/waits.jsonl; la timeline le mostra. Niente ricostruzione del passato. Il limite per modello
(proposta 3) non c'e': la statusline di Claude Code passa solo five_hour e seven_day.

Uso: cm-kpi.py [--json]
"""
import importlib.util
import json
import math
import re
import os
import shutil
import sqlite3
import statistics
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cm = _load("cm-config")
CFG = cm.load(warn=False)
TASKS_MAX = 12
TURNS_MAX = 30
WAIT_KINDS = ("question", "permission", "needs_you")
OPEN = ("approved", "assigned", "running", "paused", "awaiting_ok")


def day_start(now, days_back=0):
    d = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days_back)
    return int(d.timestamp())


def _json(p, default):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return default


def _jsonl(p):
    out = []
    try:
        for line in Path(p).read_text().splitlines():
            try:
                x = json.loads(line)
            except ValueError:
                continue
            if isinstance(x, dict):
                out.append(x)
    except OSError:
        pass
    return out


# ------------------------------------------------------------------ 8, 9: il registro dei compiti
def kpi_tasks(now, con, commitments):
    """{open, waiting_you, stalled, closed_today, tasks: [{task, short, state, age_s, attempts, attempts_max, stalled, who}]}"""
    red = {r[0]: r[1] for r in con.execute("SELECT task, COUNT(*) FROM results WHERE outcome != 'green' GROUP BY task")}
    mx = {}
    for tid, contract in con.execute("SELECT id, contract FROM tasks"):
        try:
            mx[tid] = int(((json.loads(contract or "{}").get("task") or {}).get("attempts_max")) or 3)
        except (ValueError, TypeError, AttributeError):
            mx[tid] = 3
    closed = con.execute("SELECT COUNT(*) FROM tasks WHERE state = 'done' AND updated_at >= ? AND contract NOT LIKE '%\"type\": \"scelta-rapida\"%'", (day_start(now),)).fetchone()[0]
    rows = [c for c in commitments if c.get("state") in OPEN or c.get("approved") is False]
    waiting = [c for c in rows if (c.get("waits") or {}).get("on") == "person" or c.get("approved") is False]
    tasks = [{"task": c["task"], "short": c.get("short") or c.get("title") or c["task"], "state": c.get("state"),
              "age_s": int(c.get("age_s") or 0), "attempts": int(red.get(c["task"], 0)), "attempts_max": mx.get(c["task"], 3),
              "stalled": bool(c.get("stalled")), "who": (c.get("waits") or {}).get("who")} for c in rows[:TASKS_MAX]]
    return {"open": len(rows), "waiting_you": len(waiting), "stalled": sum(1 for c in rows if c.get("stalled")),
            "closed_today": int(closed), "tasks": tasks}


def kpi_checks_week(now, con):
    """[{date, green, red}] per i 7 giorni fino a oggi, dal piu' vecchio: ogni controllo rieseguito di un compito."""
    first = day_start(now, 6)
    days = [{"date": datetime.fromtimestamp(day_start(now, 6 - i)).strftime("%Y-%m-%d"), "green": 0, "red": 0} for i in range(7)]
    idx = {d["date"]: d for d in days}
    for outcome, at in con.execute("SELECT outcome, at FROM results WHERE at >= ?", (first,)):
        d = idx.get(datetime.fromtimestamp(int(at)).strftime("%Y-%m-%d"))
        if d is not None:
            d["green" if outcome == "green" else "red"] += 1
    return days


# ------------------------------------------------------------------ 13: suggerimenti
def kpi_suggestions_7d(now, history):
    """{accepted, discussed, later, never, expired} sugli esiti dei 7 giorni (accepted comprende chosen)."""
    out = {"accepted": 0, "discussed": 0, "later": 0, "never": 0, "expired": 0}
    key = {"accepted": "accepted", "chosen": "accepted", "discussed": "discussed", "hidden": "later", "never": "never", "expired": "expired"}
    for h in history or []:
        k = key.get(str(h.get("action") or ""))
        if k and float(h.get("at") or 0) >= now - 7 * 86400:
            out[k] += 1
    return out


# ------------------------------------------------------------------ 17: attese
def waits_now(state):
    """{(sessione, tipo): da quando} dallo stato intero: la domanda aperta, il permesso (stato waiting senza domanda), il
    needs-you."""
    out = {}
    for s in (state or {}).get("sessions") or []:
        name = s.get("name")
        if not name:
            continue
        if s.get("question"):
            out[(name, "question")] = int(s["question"].get("asked_at") or s.get("since") or 0)
        elif s.get("state") == "waiting":
            out[(name, "permission")] = int(s.get("since") or 0)
        if s.get("needs_you"):
            out[(name, "needs_you")] = int(s["needs_you"].get("at") or 0)
    return out


def waits_paths(rdir):
    return Path(rdir) / "waits.jsonl", Path(rdir) / "waits-open.json"


def record_waits(state, now, rdir):
    """A ogni push: inizio e fine di ogni attesa in waits.jsonl ({event: start|end, session, kind, at, since}). Le attese
    gia' aperte stanno in waits-open.json; la prima volta si aprono quelle in corso, mai il passato."""
    log_p, open_p = waits_paths(rdir)
    cur = waits_now(state)
    if open_p.exists():
        prev = {(x["session"], x["kind"]): int(x["since"]) for x in _json(open_p, []) if isinstance(x, dict)}
    else:   # il file delle aperte e' sparito: si ricavano dal log, mai un secondo inizio della stessa attesa
        prev = {}
        for r in _jsonl(log_p):
            k = (r.get("session"), r.get("kind"))
            if r.get("event") == "start":
                prev[k] = int(r.get("since") or r.get("at") or 0)
            elif r.get("event") == "end":
                prev.pop(k, None)
    rows = []
    for (s, k), since in sorted(cur.items()):
        if (s, k) not in prev:
            rows.append({"event": "start", "session": s, "kind": k, "at": int(since or now), "since": int(since or now)})
    for (s, k), since in sorted(prev.items()):
        if (s, k) not in cur:
            rows.append({"event": "end", "session": s, "kind": k, "at": int(now), "since": since})
    if rows:
        with open(log_p, "a") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    if rows or not open_p.exists():
        open_p.write_text(json.dumps([{"session": s, "kind": k, "since": v} for (s, k), v in sorted(cur.items())]))
    return rows


def wait_rows(rows):
    """Le righe di waits.jsonl con un'attesa sola per (sessione, tipo, since): il primo inizio e la fine solo se e' l'ultima
    riga del gruppo. 29/10: una push che per un giro non vede la domanda scrive una fine, la successiva un nuovo inizio
    con lo stesso since; e' la stessa attesa, mai due nella timeline o nella mediana."""
    last = {}
    for i, r in enumerate(rows):
        last[(r.get("session"), r.get("kind"), int(r.get("since") or r.get("at") or 0))] = i
    seen, out = set(), []
    for i, r in enumerate(rows):
        k = (r.get("session"), r.get("kind"), int(r.get("since") or r.get("at") or 0))
        if r.get("event") == "start" and k not in seen:
            seen.add(k)
            out.append(r)
        elif r.get("event") == "end" and last[k] == i:
            out.append(r)
    return out


def kpi_waits(state, now, rdir):
    """{now: [{session, kind, since}], week: [{date, median_min, n}]} — la settimana dalle attese chiuse (da oggi in poi)."""
    cur = [{"session": s, "kind": k, "since": v} for (s, k), v in sorted(waits_now(state).items(), key=lambda x: x[1])]
    first = day_start(now, 6)
    days = {datetime.fromtimestamp(day_start(now, 6 - i)).strftime("%Y-%m-%d"): [] for i in range(7)}
    for r in wait_rows(_jsonl(waits_paths(rdir)[0])):
        if r.get("event") == "end" and int(r.get("at") or 0) >= first:
            d = datetime.fromtimestamp(int(r["at"])).strftime("%Y-%m-%d")
            if d in days:
                days[d].append(max(0, int(r["at"]) - int(r.get("since") or r["at"])) / 60)
    week = [{"date": d, "median_min": round(statistics.median(v), 1) if v else None, "n": len(v)} for d, v in days.items()]
    return {"now": cur, "week": week}


# ------------------------------------------------------------------ 10: turni di oggi
def _is_prompt(x):
    if x.get("type") != "user" or x.get("isMeta") or x.get("isSidechain") or x.get("toolUseResult") is not None:
        return False
    c = (x.get("message") or {}).get("content")
    if isinstance(c, str):
        return bool(c.strip()) and not c.lstrip().startswith("<")
    if isinstance(c, list):
        return any(isinstance(b, dict) and b.get("type") == "text" and str(b.get("text") or "").strip() for b in c) \
            and not any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c)
    return False


def _ts(x):
    try:
        return int(datetime.fromisoformat(str(x.get("timestamp")).replace("Z", "+00:00")).timestamp())
    except (ValueError, TypeError):
        return None


TEXT_MAX = 120     # 19/11 (supervisor-relay-k-19-11): la riga dell'esito nella K, a parola intera e senza «…»
RESULTS_MAX = 20
MD_LINK = re.compile(r"\[([^\]\n]{1,120})\]\((https?://[^\s)]+)\)")
BARE_URL = re.compile(r"https?://[^\s<>()\"'`\]\[]+")
RELEASE_URL = re.compile(r"/releases/tag/")
IMAGE_EXT = {"png", "jpg", "jpeg", "gif", "webp", "svg", "avif", "bmp"}


def cut_words(text, n=TEXT_MAX):
    """Il testo su una riga, entro n caratteri a parola intera, senza «…» (l'app sfuma la fine) e senza punteggiatura appesa."""
    t = " ".join(str(text or "").split())
    if len(t) <= n:
        return t
    c = t[:n + 1]
    c = c[:c.rfind(" ")] if " " in c else t[:n]
    return c.rstrip(" ,;:·-(")


def _plain(line):
    """Una riga di markdown leggibile: i link coi loro testi, senza **, __, ` e i segni di inizio riga."""
    line = MD_LINK.sub(lambda m: m.group(1), line)
    line = re.sub(r"[*_`]{1,3}", "", line)
    return line.strip().lstrip("#>-• ").strip()


def outcome_text(text):
    """La riga «Esito:» del messaggio (senza «Esito:»), altrimenti la prima riga di testo; a parola intera entro TEXT_MAX."""
    rows = [l.strip() for l in str(text or "").splitlines() if l.strip() and not l.strip().startswith("```")]
    for l in reversed(rows):
        p = _plain(l)
        m = re.match(r"(?i)^(esito|outcome)\s*:\s*(.+)$", p)
        if m:
            return cut_words(m.group(2))
    return cut_words(_plain(rows[0])) if rows else ""


def _app_hosts():
    hosts = set()
    for k in ("web_app_url", "public_url"):
        u = str((CFG.get("relay") or {}).get(k) or "")
        m = re.match(r"https?://([^/]+)", u)
        if m:
            hosts.add(m.group(1).lower())
    return hosts


def links_of(text, at, entry, app_hosts):
    """I link del testo finale di un turno: kind release (/releases/tag/) o link; mai quelli all'app stessa."""
    out, seen = [], set()
    labels = {m.group(2): m.group(1) for m in MD_LINK.finditer(text or "")}
    for u in BARE_URL.findall(text or ""):
        u = u.rstrip(".,;:!?»")
        host = (re.match(r"https?://([^/]+)", u) or [None, ""])[1].lower()
        if u in seen or host in app_hosts:
            continue
        seen.add(u)
        rel = bool(RELEASE_URL.search(u))
        label = labels.get(u) or (u.rstrip("/").rsplit("/", 1)[-1] if rel else host)
        out.append({"kind": "release" if rel else "link", "label": cut_words(label, 80), "url": u, "at": at, "entry": entry})
    return out


def turns_of(path, since, status=None, results=None):
    """I turni di una trascrizione da `since`: [{start, end, outcome, tokens, cache_read, text, entry}]. outcome ok, fail (un
    errore dell'API nel turno), question (l'ultimo turno di una sessione che aspetta) o running (l'ultimo, sessione al
    lavoro). 19/11 (supervisor-relay-k-19-11): text e entry dal messaggio finale del turno (la voce della chat dell'app,
    «<uuid>.<blocco>»); con `results` (una lista) ci aggiunge i risultati: i file di SendUserFile e i link del testo finale."""
    turns, cur, seen_ids = [], None, set()
    hosts = _app_hosts() if results is not None else set()
    last = {}

    def close_turn():
        if cur is not None and last.get("text") is not None:
            cur["text"] = outcome_text(last["text"])
            cur["entry"] = last["entry"]
            if results is not None:
                results.extend(links_of(last["text"], last["at"], last["entry"], hosts))
        last.clear()
    try:
        fh = open(path, errors="replace")
    except OSError:
        return []
    with fh:
        for line in fh:
            if '"timestamp"' not in line:
                continue
            try:
                x = json.loads(line)
            except ValueError:
                continue
            at = _ts(x)
            if at is None or at < since:
                continue
            if _is_prompt(x):
                close_turn()
                cur = {"start": at, "end": at, "outcome": "ok", "tokens": 0, "cache_read": 0}
                turns.append(cur)
                continue
            if cur is None or x.get("type") != "assistant" or x.get("isSidechain"):
                continue
            cur["end"] = at
            m = x.get("message") or {}
            if x.get("isApiErrorMessage") or m.get("model") == "<synthetic>":
                cur["outcome"] = "fail"
            uid = str(x.get("uuid") or "")
            content = m.get("content")
            for i, b in enumerate(content if isinstance(content, list) else []):
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text" and str(b.get("text") or "").strip():
                    last.update(text=b["text"], entry=f"{uid}.{i}", at=at)
                elif results is not None and b.get("type") == "tool_use" and b.get("name") == "SendUserFile":
                    inp = b.get("input") if isinstance(b.get("input"), dict) else {}
                    ps = inp.get("files") or inp.get("file_paths") or [inp.get("file_path") or inp.get("path") or ""]
                    for p in ps if isinstance(ps, list) else []:
                        if not isinstance(p, str) or not p.strip():
                            continue
                        full = os.path.normpath(p if os.path.isabs(p) or not x.get("cwd") else os.path.join(x["cwd"], p))
                        ext = full.rsplit(".", 1)[-1].lower() if "." in os.path.basename(full) else ""
                        results.append({"kind": "image" if ext in IMAGE_EXT else "file", "label": os.path.basename(full), "path": full,
                                        "at": at, "entry": f"{uid}.{i}"})
            mid = m.get("id")
            u = m.get("usage") or {}
            if u and mid not in seen_ids:
                seen_ids.add(mid)
                cur["tokens"] += int(u.get("input_tokens") or 0) + int(u.get("cache_creation_input_tokens") or 0) + int(u.get("output_tokens") or 0)
                cur["cache_read"] += int(u.get("cache_read_input_tokens") or 0)
    close_turn()
    if turns and status in ("busy", "waiting"):
        turns[-1]["outcome"] = "running" if status == "busy" else "question"
    return turns[-TURNS_MAX:]


def kpi_turns_today(sessions, now):
    """[{session, turns, results}] per le sessioni [(nome, trascrizione, stato)] con almeno un turno oggi. 19/11
    (supervisor-relay-k-19-11): results, dal piu' recente e al massimo RESULTS_MAX: i file mandati con SendUserFile (image,
    file) e i link del testo finale di ogni turno (link, release), mai quelli all'app stessa."""
    since = day_start(now)
    out = []
    for name, path, status in sessions:
        res = []
        t = turns_of(path, since, status, res) if path else []
        if t:
            res.sort(key=lambda r: (r.get("at") or 0, r.get("entry") or ""), reverse=True)
            out.append({"session": name, "turns": t, "results": res[:RESULTS_MAX]})
    return out


# ------------------------------------------------------------------ 12: salute
def latency_path(rdir):
    return Path(rdir) / "kpi-latency.jsonl"


def record_latency(rdir, at, seconds):
    """Un campione: un dispositivo ha letto `seconds` dopo la push. Si tengono le ultime 2 ore."""
    if not (0 <= seconds < 600):
        return
    p = latency_path(rdir)
    rows = [r for r in _jsonl(p) if float(r.get("at") or 0) >= at - 7200] + [{"at": round(at, 1), "s": round(seconds, 2)}]
    p.write_text("".join(json.dumps(r) + "\n" for r in rows))


COMMANDS_MAX_S = 3600
COMMANDS_FILE_MAX = 512 * 1024


def commands_path(rdir):
    return Path(rdir) / "kpi-commands.jsonl"


def record_command(rdir, at, seconds):
    """1.109 (03/11): un comando del telefono o della web app, da `issued` (l'orologio del dispositivo) all'esito scritto.
    Un po' sotto zero e' lo scarto fra gli orologi e vale 0; oltre un'ora no (un comando rimasto in /cmd da ieri). Una riga
    in coda; oltre 512 KB il file si riscrive con gli ultimi due giorni."""
    if not (-5 < seconds < COMMANDS_MAX_S):
        return
    p = commands_path(rdir)
    try:
        if p.stat().st_size > COMMANDS_FILE_MAX:
            rows = [r for r in _jsonl(p) if float(r.get("at") or 0) >= at - 2 * 86400]
            p.write_text("".join(json.dumps(r) + "\n" for r in rows))
    except OSError:
        pass
    with open(p, "a") as f:
        f.write(json.dumps({"at": round(at, 1), "s": round(max(0.0, seconds), 2)}) + "\n")


def _p95(v):
    """Il valore sotto cui sta il 95% dei campioni, al rango piu' vicino (mai interpolato)."""
    return sorted(v)[max(0, math.ceil(0.95 * len(v)) - 1)]


def _midnight(now):
    t = time.localtime(now)
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))


HOST_BUSY_CPU = 0.25   # 1.110: sopra questa CPU (frazione, come hosts_status.cpu) l'host lavora


def _leased_hosts():
    """1.110: gli host con un lavoro pesante in corso (prenotazioni non in coda di <state_dir>/heavy/leases.json)."""
    try:
        p = Path(cm.expand(CFG["state_dir"])) / "heavy" / "leases.json"
        return {x.get("host") for x in (json.loads(p.read_text()).get("leases") or []) if not x.get("queued")}
    except (OSError, ValueError, KeyError, AttributeError):
        return set()


def local_disk():
    """1.110: il disco di questo computer (quello della radice delle sessioni), in byte; None se non si legge."""
    try:
        u = shutil.disk_usage(cm.expand((CFG.get("workspace") or {}).get("root") or "~"))
        return {"free": int(u.free), "total": int(u.total)}
    except OSError:
        return None


def kpi_health(state, rows, now, rdir):
    """{latency: {p50_s, p95_s, max_s, n}, commands: {p50_s, p95_s, n} | None, sessions_here, sessions_max, hosts: [...]}"""
    lat = [float(r["s"]) for r in _jsonl(latency_path(rdir)) if float(r.get("at") or 0) >= now - 3600 and "s" in r]
    here = sum(1 for r in rows or [] if (not r.get("host") or r.get("host") == "local") and r.get("status") in ("busy", "idle", "waiting"))
    hosts = []
    leased = _leased_hosts()
    busy_cpu = float((CFG.get("system") or {}).get("host_busy_cpu") or HOST_BUSY_CPU)
    for h in (state or {}).get("hosts_status") or []:
        pct = lambda used, tot: round(100 * float(used) / float(tot)) if used is not None and tot else None  # noqa: E731
        free, dtot = h.get("disk_free"), h.get("disk_total")
        # 1.110 (03/11, «perche' mostrare win se non e' in uso?»): l'host lavora se ha un lavoro pesante in corso, una
        # sessione al lavoro o la CPU sopra soglia; giu' non lavora. working_why dice quali, nell'ordine
        why = []
        if h.get("up"):
            if h.get("name") in leased:
                why.append("job")
            if any(r.get("host") == h.get("name") and r.get("status") == "busy" for r in rows or []):
                why.append("session")
            if isinstance(h.get("cpu"), (int, float)) and h["cpu"] >= busy_cpu:
                why.append("cpu")
        hosts.append({"name": h.get("name"), "up": bool(h.get("up")), "cpu": h.get("cpu"), "ram_pct": pct(h.get("ram_used"), h.get("ram_total")),
                      "disk_pct": pct(dtot - free, dtot) if free is not None and dtot else None, "working": bool(why), "working_why": why})
    # 1.108 (03/11): p95_s, al rango piu' vicino (il valore sotto cui sta il 95% dei campioni, mai interpolato)
    p95 = _p95(lat) if lat else None
    day = _midnight(now)
    cmds = [float(r["s"]) for r in _jsonl(commands_path(rdir)) if float(r.get("at") or 0) >= day and "s" in r]
    return {"latency": {"p50_s": round(statistics.median(lat), 2) if lat else None, "p95_s": round(p95, 2) if lat else None,
                        "max_s": round(max(lat), 2) if lat else None, "n": len(lat)},
            # 1.109: i comandi di oggi (giornata locale), da issued all'esito scritto; null senza comandi
            "commands": {"p50_s": round(statistics.median(cmds), 2), "p95_s": round(_p95(cmds), 2), "n": len(cmds)} if cmds else None,
            "local_disk": local_disk(),   # 1.110: il disco del Chromebook, libero e totale in byte
            "sessions_here": here, "sessions_max": int((CFG.get("sessions") or {}).get("max_sessions", 5)), "hosts": hosts}


FD_GATE = {"warn": 2, "block": 3}   # lo Stop hook di fable-director: richiamo a 2x la stima, blocco a 3x
FD_RUNS_MAX = 30


def _iso_epoch(v):
    try:
        return int(datetime.fromisoformat(str(v).replace("Z", "+00:00")).astimezone(timezone.utc).timestamp())
    except (TypeError, ValueError):
        return None


def _int_or_none(v):
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def fd_runs(limit=FD_RUNS_MAX):
    """1.178: {available, gate, runs} — gli ultimi `limit` budget chiusi di fable-director dal piu' vecchio, dalla sua
    telemetria (~/.claude/fable-director/telemetry.db, una sola per tutti gli account) aperta in sola lettura. Per run:
    id (dell'evento), at (chiusura), session, task, type, outcome, budget_out e budget_in (la stima), used_out e used_in
    (il consuntivo dello Stop hook: input freschi, senza le letture dalla cache), ratio = used_out / budget_out, cioe'
    quello che il gate confronta con gate.warn e gate.block, tokens_eq, models (dal piu' letto dalla cache). Senza
    consuntivo (budget chiuso senza lo stato dello Stop hook) used_*, ratio e tokens_eq null e models vuoto. La
    telemetria non ha un budget in eq ne' un modello per run. Senza telemetria available false."""
    db = Path.home() / ".claude" / "fable-director" / "telemetry.db"
    out = {"available": False, "gate": dict(FD_GATE), "runs": []}
    if not db.is_file():
        return out
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=2)
        try:
            rows = con.execute("SELECT id, ts, session_id, payload FROM events WHERE event = 'task_close' ORDER BY id DESC LIMIT ?",
                               (int(limit),)).fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return out
    runs = []
    for rid, ts, sid, payload in reversed(rows):
        try:
            b = json.loads(payload or "{}")
        except ValueError:
            b = {}
        b = b if isinstance(b, dict) else {}
        exp_out, act_out = _int_or_none(b.get("expected_output_tokens")), _int_or_none(b.get("actual_output_tokens"))
        crm = b.get("cache_read_by_model") if isinstance(b.get("cache_read_by_model"), dict) else {}
        runs.append({"id": rid, "at": _iso_epoch(b.get("closed_at")) or _iso_epoch(ts), "session": b.get("owner_sid") or sid or None,
                     "task": str(b.get("task") or "")[:200], "type": b.get("type") or None, "outcome": b.get("outcome") or None,
                     "budget_out": exp_out, "used_out": act_out, "budget_in": _int_or_none(b.get("expected_input_tokens")),
                     "used_in": _int_or_none(b.get("actual_input_tokens")),
                     "ratio": round(act_out / exp_out, 2) if act_out is not None and exp_out else None,
                     "tokens_eq": _int_or_none(b.get("actual_eq_tokens")),
                     "models": [m for m, _ in sorted(crm.items(), key=lambda x: -(x[1] if isinstance(x[1], (int, float)) else 0))]})
    out.update(available=True, runs=runs)
    return out


def collect(now, state, rows, sessions, rdir, con=None, commitments=None, history=None):
    """Tutti i blocchi; un blocco che non si legge vale null (mai l'op persa per una fonte)."""
    out = {"at": int(now)}
    if con is not None:
        try:
            out["kpi_tasks"] = kpi_tasks(now, con, commitments or [])
            out["kpi_checks_week"] = kpi_checks_week(now, con)
        except Exception:   # noqa: BLE001
            out["kpi_tasks"] = out["kpi_checks_week"] = None
    else:
        out["kpi_tasks"] = out["kpi_checks_week"] = None
    for k, fn in (("kpi_turns_today", lambda: kpi_turns_today(sessions, now)), ("kpi_health", lambda: kpi_health(state, rows, now, rdir)),
                  ("kpi_suggestions_7d", lambda: kpi_suggestions_7d(now, history)), ("kpi_waits", lambda: kpi_waits(state, now, rdir))):
        try:
            out[k] = fn()
        except Exception:   # noqa: BLE001
            out[k] = None
    return out


if __name__ == "__main__":
    rd = Path(cm.expand(((CFG.get("relay") or {}).get("dir")) or "~/.cc-supervisor/relay"))
    st = (_json(rd / "last-state.json", {}) or {}).get("full") or {}
    tk = _load("cm-tasks")
    c = tk.connect(create=False)
    res = collect(time.time(), st, [], [], rd, c, tk.commitments(c, time.time()) if c else [], (_load("cm-suggest").load() or {}).get("history"))
    print(json.dumps(res, ensure_ascii=False, indent=None if "--json" in sys.argv else 1))
