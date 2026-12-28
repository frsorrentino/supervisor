#!/usr/bin/env python3
"""supervisor monitor — i Monitoraggi: valori raccolti da script, senza modello, in un formato unico (contratto 1.132,
09/11/2026, supervisor-monitoraggi-09-11; l'aggiornamento a richiesta: contratto 1.133, 10/11, supervisor-monitor-aggiorna-10-11).

  supervisor monitor add ID --title T --form F [--unit U] [--series a,b] [--source S] [--every 1h] [--max N] [--example]
                            [--refresh "CMD" [--refresh-timeout S] [--refresh-min-interval S]]
  supervisor monitor set ID --refresh "CMD" [--refresh-timeout S] [--refresh-min-interval S] | --no-refresh
  supervisor monitor refresh ID [--wait]
  supervisor monitor set ID --late 3d           (la fonte arriva in ritardo di suo: tolleranza prima di dirlo fermo; 0 la toglie)
  supervisor monitor alert ID (--below N | --above N | --new-min | --new-max) [--series S]
  supervisor monitor alert ID --clear
  supervisor monitor point ID [--series S] VALORE [--ts EPOCA|AAAA-MM-GG[THH:MM]] [--url URL]
  supervisor monitor set ID --link [S=]URL [--link S2=URL2 …]   (il link fisso di una serie; «S=» lo toglie)
  supervisor monitor verdict ID "frase"
  supervisor monitor list [--json]
  supervisor monitor show ID [--json]
  supervisor monitor line ID
  supervisor monitor remove ID

Ogni monitoraggio e' una cartella sotto la configurazione di supervisor (monitors/<id>/, CM_MONITORS per i test):
def.json (id, titolo, unita', forma, serie, soglie, fonte, frequenza, esempio, frase) e points.jsonl, una riga per
valore {ts, series, value}. Nessuna chiamata a un modello: la frase la scrive chi raccoglie, con `verdict`.

Le forme, un catalogo chiuso (dalla skill dataviz, references/choosing-a-form.md); una scala per grafico, mai due assi:
  tile      un valore con la variazione e una sparkline
  line      una serie nel tempo
  multiples piu' serie, un grafico piccolo per serie, con gli stessi giorni
  bars      conteggi per giorno (i valori dello stesso giorno si sommano)
  meter     un valore contro un limite (--max)
  table     righe: l'ultimo valore di ogni serie
  status    si'/no, con i giorni (1 o 0, si'/no, ok/ko)

Le soglie (alert): --below/--above N sull'ultimo valore, --new-min/--new-max quando l'ultimo valore e' sotto (o sopra)
tutti i precedenti della serie, in senso stretto: un valore fermo non scatta; --series S le lega a una serie, senza
vale per ognuna. Quando scattano, una sola voce in «Bacheca» (state.suggestions, kind monitor, key monitor:<id>) col link al monitoraggio; esce quando il valore
rientra. `line` stampa una riga breve col link, per i cron che oggi mandano report lunghi su Telegram.
Il link: <relay.web_app_url>/#/monitor/<id>.

Il link della cosa monitorata (1.138, 12/11/2026, supervisor-monitor-link-12-11: il maintainer vedeva «Yoga 9i a 1.799 €
da Unieuro» senza poter aprire la pagina): un punto puo' portare --url (l'offerta migliore cambia negozio da una lettura
all'altra), una serie un link fisso (--link S=URL in add/set). La scheda da' per ogni serie `url`, l'ultimo del punto o
quello fisso; ogni soglia scattata (hits) quello del punto che l'ha fatta scattare; la voce in «Bacheca» lo stesso.
Solo http e https.

L'aggiornamento a richiesta (1.133): def.json puo' dichiarare `refresh` {cmd, timeout_s (180), min_interval_s (60)}, e
si scrive solo da questa CLI (`add`/`set --refresh`): l'app manda l'id, mai il testo di un comando. `refresh ID` lo
esegue con `nice -n 19 sh -c CMD` nella home, con SUPERVISOR_MONITOR_ID nell'ambiente: senza --wait in sottofondo, con
--wait aspetta. Un blocco per monitoraggio (refresh.lock, flock tenuto da chi esegue: una seconda richiesta risponde
«già in corso», uscita 3), un tempo massimo (allo scadere tutto il gruppo del comando e' ucciso, rc 124), un
intervallo minimo dalla fine dell'ultimo giro (uscita 4). Lo stato sta in refresh.json {state: idle|running|ok|error,
started, ended, rc, message}; `running` senza nessuno che tiene il blocco = giro interrotto, letto come errore. Ogni
giro scrive una riga `monitor-refresh` nel registro (ledger.jsonl). Il comando scrive i valori con `monitor point`.

La testata con piu' serie e l'ultimo giro (1.147, 15/11/2026, supervisor-monitor-testata-15-11): valore e variazione
della scheda sono della serie peggiore rispetto alla soglia (`value_series` ne dice il nome), le soglie scattate
vengono dalla peggiore, e la voce in «Bacheca» la nomina. «Ultimo giro» segue l'ultima scrittura dei punti, anche
quella di un cron che non passa da `monitor refresh` (refresh.external).

Fermo (1.190, 28/12/2026, supervisor-monitor-fermi-28-12: un monitoraggio senza valori da 19 giorni diceva ancora «Settimana
in crescita»): con `every` noto, un monitoraggio e' fermo quando dall'ultimo valore e' passato piu' del doppio di `every`,
almeno un'ora, piu' `late`. Le ore a PC spento o sospeso non contano: le segna la guardia (`stale-check`, a ogni giro).
Da fermo la scheda ha `stale` e `stale_since`, stato watch, la frase di qui al posto di quella di chi raccoglie, niente
variazione ne' soglie. La guardia prova una volta il comando di aggiornamento; se i valori non tornano apre UNA voce in
«Bacheca» (key monitor-stale:<id>), che esce da sola quando tornano.
"""
import datetime as dt
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WEB_APP_URL = "https://supervisor.francescosorrentino.com"   # come cm-relay.WEB_APP_URL
URL_RE = re.compile(r"https?://[^\s\x00-\x1f\x7f]{1,2000}", re.I)   # 1.138: solo http e https, una riga
URL_MAX = 2000
FORMS = ("tile", "line", "multiples", "bars", "meter", "table", "status")
ALERTS = ("below", "above", "new_min", "new_max")
ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
SERIES_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._+-]{0,39}")
TITLE_MAX = 60
VERDICT_MAX = 200
UNIT_MAX = 12
SOURCE_MAX = 120
POINTS_MAX = 60          # punti per serie nel contratto
DELTA_DAYS = 7           # la variazione: contro il valore di 7 giorni prima (o il primo, se la storia e' piu' corta)
SUGGEST_TTL_S = 7 * 24 * 3600
REFRESH_TIMEOUT_S = 180       # 1.133: tempo massimo di un giro, se def.json non lo dice
REFRESH_MIN_INTERVAL_S = 60   # e l'intervallo minimo dalla fine del giro prima
REFRESH_TIMEOUT_MAX = 3600
REFRESH_INTERVAL_MAX = 86400
REFRESH_CMD_MAX = 1000
REFRESH_MESSAGE_MAX = 200
STALE_MIN_S = 3600            # 1.190: mai fermo prima di un'ora
OFF_GAP_S = 900               # un buco piu' lungo fra due giri della guardia: il PC era spento o sospeso
OFF_KEEP_S = 120 * 86400
EVERY_S = {"m": 60, "min": 60, "h": 3600, "d": 86400, "g": 86400, "w": 7 * 86400}
REFRESH_STATES = ("idle", "running", "ok", "error")
CURRENCY = ("€", "$", "£", "EUR", "USD")
YES = ("1", "si", "sì", "yes", "true", "ok", "y")
NO = ("0", "no", "false", "ko", "n")


def _load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cm = _load("cm-config")
CFG = cm.load(warn=False)
M = lambda k, **kw: cm.msg(CFG, k, **kw)  # noqa: E731
LANG = "en" if str(CFG.get("language") or "it").startswith("en") else "it"


class Bad(Exception):
    """Un errore per chi scrive il comando: il messaggio e' gia' tradotto."""


# ------------------------------------------------------------------ archivio
def root():
    p = os.environ.get("CM_MONITORS")
    if p:
        return Path(p)
    c = (os.environ.get("CC_SUPERVISOR_CONFIG") or os.environ.get("TEAM_SUPERVISOR_CONFIG") or os.environ.get("CLAUDE_MASTER_CONFIG"))
    return (Path(c).parent if c else Path.home() / ".config" / "cc-supervisor") / "monitors"


def _dir(mid):
    return root() / mid


def check_id(mid):
    if not ID_RE.fullmatch(str(mid or "")):
        raise Bad(M("monitor.bad_id", id=str(mid)[:40]))
    return mid


def read_def(mid):
    try:
        d = json.loads((_dir(mid) / "def.json").read_text())
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and d.get("id") == mid else None


def need(mid):
    d = read_def(check_id(mid))
    if d is None:
        raise Bad(M("monitor.unknown", id=mid))
    return d


def write_def(d):
    p = _dir(d["id"])
    p.mkdir(parents=True, exist_ok=True)
    tmp = p / "def.json.tmp"
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n")
    os.replace(tmp, p / "def.json")


def read_points(mid):
    out = []
    try:
        with open(_dir(mid) / "points.jsonl") as f:
            for line in f:
                try:
                    r = json.loads(line)
                    out.append({"ts": int(r["ts"]), "series": str(r.get("series") or ""), "value": float(r["value"]),
                                **({"url": r["url"]} if isinstance(r.get("url"), str) and URL_RE.fullmatch(r["url"]) else {})})
                except (ValueError, KeyError, TypeError):
                    continue
    except OSError:
        pass
    return sorted(out, key=lambda r: r["ts"])


def ids():
    try:
        return sorted(p.name for p in root().iterdir() if p.is_dir() and ID_RE.fullmatch(p.name) and (p / "def.json").is_file())
    except OSError:
        return []


# ------------------------------------------------------------------ fermo (1.190)
def _clock():
    return int(float(os.environ.get("CM_MONITOR_NOW") or time.time()))


def seconds_of(text):
    """«8h», «1d», «30m», «ogni 2h» in secondi; None se non si capisce."""
    m = re.fullmatch(r"(?:ogni |every )?(\d{1,5}) ?(m|min|h|d|g|w)", str(text or "").strip().lower())
    return int(m.group(1)) * EVERY_S[m.group(2)] or None if m else None


def _read_json(p):
    try:
        x = json.loads(Path(p).read_text())
        return x if isinstance(x, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(p, x):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(x, ensure_ascii=False) + "\n")
    os.replace(tmp, p)


def _awake_file():
    return root() / "acceso.json"   # {last, off: [[da, a], …]}: scritto dalla guardia


def _gap_s():
    try:
        return max(OFF_GAP_S, 3 * 60 * int((CFG.get("guard") or {}).get("cron_minutes") or 5))
    except (TypeError, ValueError):
        return OFF_GAP_S


def beat(now):
    """Un giro della guardia: se dal precedente e' passato troppo tempo, in mezzo il PC era spento o sospeso."""
    a = _read_json(_awake_file())
    last, off = a.get("last"), [x for x in a.get("off") or [] if x[1] > now - OFF_KEEP_S]
    if isinstance(last, int) and now - last > _gap_s():
        off.append([last, now])
    _write_json(_awake_file(), {"last": now, "off": off})


def off_seconds(t0, now):
    """I secondi a PC spento o sospeso fra t0 e now. Senza un giro recente della guardia vale spento anche la coda: appena
    riaperto il PC niente e' fermo prima che chi raccoglie abbia potuto girare."""
    a = _read_json(_awake_file())
    off = list(a.get("off") or [])
    if isinstance(a.get("last"), int) and now - a["last"] > _gap_s():
        off.append([a["last"], now])
    return sum(max(0, min(b, now) - max(x, t0)) for x, b in off)


def stale_since(d, pts, now=None):
    """L'ora dell'ultimo valore se il monitoraggio e' fermo, altrimenti None."""
    every = seconds_of(d.get("every"))
    if not every or d.get("example") or not pts:
        return None
    now = _clock() if now is None else now
    at = max(p["ts"] for p in pts)
    limit = max(2 * every, STALE_MIN_S) + (seconds_of(d.get("late")) or 0)
    return at if now - at > limit and now - at - off_seconds(at, now) > limit else None


# ------------------------------------------------------------------ formato dei numeri
def fmt_num(v):
    a = abs(v)
    dec = 0 if a >= 100 or a == int(a) else 1 if a >= 10 else 2
    s = f"{a:,.{dec}f}"
    if dec:
        s = s.rstrip("0").rstrip(".")
    if LANG == "it":
        s = s.replace(",", "\x00").replace(".", ",").replace("\x00", ".")
    return ("−" if v < 0 else "") + s


def fmt_val(v, unit):
    n = fmt_num(v)
    if not unit:
        return n
    return n + unit if unit == "%" else f"{n} {unit}"


def signed(v, unit=""):
    s = fmt_val(v, unit)
    return s if v < 0 else "+" + s


def day_text(ts):
    d = dt.datetime.fromtimestamp(ts)
    return f"{d.day}/{d.month}"


def since_text(ts):
    d = dt.datetime.fromtimestamp(ts).day
    if LANG == "it":   # l'elisione: dall'1, dall'8, dall'11
        return ("dall'" if d in (1, 8, 11) else "dal ") + day_text(ts)
    return "since " + day_text(ts)


# ------------------------------------------------------------------ la scheda per l'app
def link(mid):
    base = str((CFG.get("relay") or {}).get("web_app_url", WEB_APP_URL) or "").rstrip("/")
    return f"{base}/#/monitor/{mid}" if base and mid else None


def _by_series(d, pts):
    names = list(d.get("series") or [])
    for p in pts:
        if p["series"] not in names:
            names.append(p["series"])
    return [(n, [p for p in pts if p["series"] == n]) for n in names if any(p["series"] == n for p in pts)] or \
           [(n, []) for n in (d.get("series") or [""])]


def _per_day(pts, how):
    """bars: la somma di ogni giorno; status: l'ultimo valore di ogni giorno. [(ts del giorno a mezzanotte, v)]."""
    days = {}
    for p in pts:
        t = dt.datetime.fromtimestamp(p["ts"])
        k = int(dt.datetime(t.year, t.month, t.day).timestamp())
        days[k] = days.get(k, 0) + p["value"] if how == "sum" else p["value"]
    return sorted(days.items())


def reduce(points, n=POINTS_MAX):
    """Al massimo n punti: il tempo diviso in n intervalli uguali, di ognuno l'ultimo valore. [[ts, v]]."""
    if len(points) <= n:
        return [[t, v] for t, v in points]
    t0, t1 = points[0][0], points[-1][0]
    step = (t1 - t0) / n or 1
    out = {}
    for t, v in points:
        out[min(n - 1, int((t - t0) / step))] = [t, v]
    return [out[k] for k in sorted(out)]


def _url_of(d, name, url_by):
    """1.138: il link della serie: l'ultimo punto che ne ha uno, altrimenti quello fisso; None."""
    return url_by.get(name) or ((d.get("links") or {}).get(name or "") if isinstance(d.get("links"), dict) else None) or None


def _margin(a, last):
    """Di quanto l'ultimo valore passa la soglia, in frazione della soglia (134% contro 80% = 0,675); negativo se non la
    passa; None per le soglie senza numero (new_min, new_max)."""
    if a.get("kind") not in ("below", "above") or a.get("value") is None:
        return None
    m = last - a["value"] if a["kind"] == "above" else a["value"] - last
    return m / abs(a["value"]) if a["value"] else m


def _head(d, series, hits):
    """La serie della testata (15/11/2026, supervisor-monitor-testata-15-11: firebase-consumo diceva «da guardare: 0,1%»,
    la prima serie, mentre la soglia dell'80% la passava un'altra, al 134%): con una soglia scattata la serie che la
    passa di piu'; senza, quella piu' vicina a una soglia col numero; senza soglie col numero la prima che ha valori."""
    first = next((x for x in series if x[1]), series[0] if series else ("", []))
    if hits:
        return next((x for x in series if (x[0] or None) == hits[0]["series"]), first)
    best = None
    for a in d.get("alerts") or []:
        for name, pts in series:
            if a.get("series") not in (None, "", name) or not pts:
                continue
            m = _margin(a, pts[-1][1])
            if m is not None and (best is None or m > best[0]):
                best = (m, (name, pts))
    return best[1] if best else first


def _hits(d, series, url_by=None):
    """Le soglie che scattano adesso: [{kind, value, series, text, url}], la serie peggiore rispetto alla soglia per
    prima (15/11/2026). Con piu' serie il testo dice sempre di quale serie si parla, anche per una soglia senza serie."""
    out = []
    url_by = url_by or {}
    many = sum(1 for _, pts in series if pts) > 1
    for a in d.get("alerts") or []:
        for name, pts in series:
            if a.get("series") not in (None, "", name) or not pts:
                continue
            last = pts[-1][1]
            prev = [v for _, v in pts[:-1]]
            hit = (a["kind"] == "below" and last < a["value"]) or (a["kind"] == "above" and last > a["value"]) or \
                  (a["kind"] == "new_min" and prev and last < min(prev)) or (a["kind"] == "new_max" and prev and last > max(prev))
            if hit:
                h = dict(alert_view(a, d.get("unit") or ""), series=name or None, url=_url_of(d, name, url_by))
                if many and name and not a.get("series"):
                    h["text"] += f" · {name}"
                out.append((_margin(a, last) or 0, h))
    return [h for _, h in sorted(out, key=lambda x: -x[0])]   # sorted e' stabile: a pari margine l'ordine delle soglie


def alert_view(a, unit):
    t = M(f"monitor.alert_{a['kind']}", v=fmt_val(a["value"], unit) if a.get("value") is not None else "")
    return {"kind": a["kind"], "value": a.get("value"), "series": a.get("series") or None,
            "text": t + (f" · {a['series']}" if a.get("series") else "")}


def _delta(pts, unit):
    """(testo, percentuale, da quando) della variazione dell'ultimo valore; (None, None, None) con un solo punto."""
    if len(pts) < 2:
        return None, None, None
    t_last, v_last = pts[-1]
    ref = next(((t, v) for t, v in reversed(pts[:-1]) if t <= t_last - DELTA_DAYS * 86400), pts[0])
    diff = v_last - ref[1]
    pct = round(diff / ref[1] * 100, 1) if ref[1] else None
    if unit in CURRENCY and pct is not None:
        d = ("+" if pct >= 0 else "") + fmt_val(pct, "%")
    else:
        d = signed(diff, unit if len(unit) <= 3 else "")   # «−1 in 7 giorni», non «−1 utenti in 7 giorni»
    span = (t_last - ref[0]) / 86400
    if span >= DELTA_DAYS - 0.5:
        text = M("monitor.delta_days", d=d, n=round(span))
    else:
        text = f"{d} {since_text(ref[0])}"
    return text, pct, ref[0]


def card(mid, d=None, pts=None):
    """La scheda di un monitoraggio per l'app (op monitor e monitors)."""
    d = d or need(mid)
    pts = read_points(mid) if pts is None else pts
    unit, form = d.get("unit") or "", d["form"]
    raw, url_by = [], {}
    for name, ps in _by_series(d, pts):
        lu = next((p["url"] for p in reversed(ps) if p.get("url")), None)   # 1.138: il link dell'ultimo punto che ne ha uno
        if lu:
            url_by[name] = lu
        if form == "bars":
            seq = _per_day(ps, "sum")
        elif form == "status":
            seq = _per_day(ps, "last")
        else:
            seq = [(p["ts"], p["value"]) for p in ps]
        raw.append((name, seq))
    since = stale_since(d, pts)
    hits = [] if since else _hits(d, raw, url_by)   # 1.190: una soglia su un valore vecchio non dice niente
    main = _head(d, raw, hits)
    last = main[1][-1] if main[1] else None
    c = {"id": mid, "title": d["title"], "form": form, "unit": unit or None, "status": "watch" if hits or since else "ok", "stale": bool(since), "stale_since": since,
         "verdict": d.get("verdict") or None, "verdict_at": d.get("verdict_at"),
         "value": None, "delta": None, "delta_pct": None, "delta_since": None,
         "at": max((p["ts"] for p in pts), default=None), "source": d.get("source") or None, "every": d.get("every") or None,
         "example": bool(d.get("example")), "alerts": [alert_view(a, unit) for a in d.get("alerts") or []], "hits": hits,
         "series": [], "link": link(mid), "url": None,
         # 1.147: di quale serie sono value e delta, quando la scheda ne ha piu' d'una con valori (altrimenti null)
         "value_series": (main[0] or None) if sum(1 for _, seq in raw if seq) > 1 else None}
    c["refresh"] = refresh_view(mid, d)   # 1.133: mai il comando, solo lo stato dell'ultimo giro
    c["refreshable"] = c["refresh"] is not None
    if form == "status":
        if last:
            c["value"] = M("monitor.yes") if last[1] else M("monitor.no")
            same = 0
            for _, v in reversed(main[1]):
                if bool(v) != bool(last[1]):
                    break
                same += 1
            c["delta"] = M("monitor.days_in_state", n=same)
    elif last:
        c["value"] = fmt_val(last[1], unit)
        c["delta"], c["delta_pct"], c["delta_since"] = _delta(main[1], unit)
    if form == "meter":
        c["max"] = d.get("max")
        c["limit"] = fmt_val(d["max"], unit) if d.get("max") is not None else None
        c["pct"] = round(last[1] / d["max"] * 100, 1) if last and d.get("max") else None
    for name, seq in raw:
        vals = [v for _, v in seq]
        c["series"].append({"name": name or None, "points": reduce(seq), "n": len(seq),
                            "last": vals[-1] if vals else None, "last_text": fmt_val(vals[-1], unit) if vals else None,
                            "min": min(vals) if vals else None, "max": max(vals) if vals else None, "url": _url_of(d, name, url_by)})
    # 1.138: il link della scheda, quello della soglia scattata, altrimenti quello della serie principale
    c["url"] = next((h["url"] for h in hits if h.get("url")), None) or _url_of(d, main[0], url_by)
    if since:   # il valore resta, ma la frase dice di quando e'; la variazione no
        c["delta"], c["delta_pct"], c["delta_since"], c["verdict_at"] = None, None, None, None
        c["verdict"] = M("monitor.stale", since=since_text(since), value=" ".join(x for x in (c["value_series"], c["value"]) if x))
    if form == "table":
        c["rows"] = [{"name": s["name"], "value": s["last"], "text": s["last_text"], "url": s["url"]} for s in c["series"]]
    return c


def cards():
    out = []
    for mid in ids():
        try:
            out.append(card(mid))
        except Bad:
            continue
    return out


def summary():
    """1.132: il riassunto per /state — {n, watch, at}; None senza monitoraggi."""
    cs = cards()
    if not cs:
        return None
    return {"n": len(cs), "watch": sum(c["status"] == "watch" for c in cs), "at": max((c["at"] or 0 for c in cs), default=0) or None}


def line_of(c):
    body = c["verdict"] or " ".join(x for x in (c.get("value_series"), c["value"], f"({c['delta']})" if c["delta"] else None) if x) or M("monitor.no_value")
    return f"{c['title']}: {body}" + (f" {c['link']}" if c["link"] else "")


# ------------------------------------------------------------------ l'aggiornamento a richiesta (1.133)
def refresh_of(d):
    """Il comando di aggiornamento dichiarato: {cmd, timeout_s, min_interval_s} coi default, o None."""
    r = (d or {}).get("refresh")
    if not isinstance(r, dict) or not str(r.get("cmd") or "").strip():
        return None

    def n(k, default, top):
        try:
            return min(top, max(0, int(r.get(k)))) if r.get(k) is not None else default
        except (TypeError, ValueError):
            return default
    return {"cmd": str(r["cmd"]), "timeout_s": n("timeout_s", REFRESH_TIMEOUT_S, REFRESH_TIMEOUT_MAX) or REFRESH_TIMEOUT_S,
            "min_interval_s": n("min_interval_s", REFRESH_MIN_INTERVAL_S, REFRESH_INTERVAL_MAX)}


def read_refresh(mid):
    try:
        st = json.loads((_dir(mid) / "refresh.json").read_text())
    except (OSError, ValueError):
        return {}
    return st if isinstance(st, dict) else {}


def write_refresh(mid, st):
    tmp = _dir(mid) / "refresh.json.tmp"
    tmp.write_text(json.dumps(st, ensure_ascii=False) + "\n")
    os.replace(tmp, _dir(mid) / "refresh.json")


def _lock(mid):
    """Il blocco del monitoraggio: il file aperto se e' libero (ora lo tiene chi chiama), None se un giro lo tiene."""
    f = open(_dir(mid) / "refresh.lock", "a")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def refresh_view(mid, d):
    """Lo stato dell'ultimo giro per la scheda; None se il monitoraggio non dichiara un comando."""
    r = refresh_of(d)
    if not r:
        return None
    st = read_refresh(mid)
    state = st.get("state") if st.get("state") in REFRESH_STATES else "idle"
    v = {"state": state, "started": st.get("started"), "ended": st.get("ended"), "rc": st.get("rc"),
         "message": st.get("message") or None, "retry_at": None, "timeout_s": r["timeout_s"]}
    if state == "running":
        f = _lock(mid)
        if f is not None:   # nessuno tiene il blocco: chi eseguiva e' morto senza scrivere l'esito
            f.close()
            v.update(state="error", message=M("monitor.refresh_interrupted"))
    if v["state"] != "running" and isinstance(v["ended"], int) and r["min_interval_s"]:
        v["retry_at"] = v["ended"] + r["min_interval_s"]
    # 15/11/2026 (supervisor-monitor-testata-15-11): i valori arrivano anche da fuori (un cron che scrive i punti senza
    # `monitor refresh`), e «ultimo giro» restava alla data dell'ultimo giro chiesto. Se points.jsonl e' stato scritto
    # dopo la fine di quel giro, l'ultimo giro e' quello: riuscito, all'ora dell'ultima scrittura, external true.
    # retry_at resta quello del giro chiesto: l'intervallo minimo vale per il comando.
    try:
        wrote = int((_dir(mid) / "points.jsonl").stat().st_mtime)
    except OSError:
        wrote = None
    if v["state"] != "running" and wrote and wrote > int(v["ended"] or v["started"] or 0):
        v.update(state="ok", started=None, ended=wrote, rc=None, message=None, external=True)
    return v


def _last_line(out):
    lines = [" ".join(x.split()) for x in (out or "").splitlines() if x.strip()]
    return lines[-1][:REFRESH_MESSAGE_MAX] if lines else None


def _points_print(mid):
    try:
        return hashlib.sha1((_dir(mid) / "points.jsonl").read_bytes()).hexdigest()
    except OSError:
        return None


def _run_refresh(mid, r, lock, started):
    """Esegue il comando tenendo il blocco, scrive l'esito e la riga di registro. Ritorna lo stato scritto."""
    rc, out, timed = None, "", False
    before = _points_print(mid)
    try:
        p = subprocess.Popen(["nice", "-n", "19", "sh", "-c", r["cmd"]], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, errors="replace", cwd=str(Path.home()),
                             env=dict(os.environ, SUPERVISOR_MONITOR_ID=mid), start_new_session=True)
        try:
            out, _ = p.communicate(timeout=r["timeout_s"])
            rc = p.returncode
        except subprocess.TimeoutExpired:
            timed = True
            try:
                os.killpg(p.pid, signal.SIGKILL)   # tutto il gruppo: sh e i figli che ha lanciato
            except OSError:
                pass
            try:
                out, _ = p.communicate(timeout=5)
            except subprocess.TimeoutExpired:   # un nipote uscito dal gruppo tiene aperta la pipe: non lo si aspetta
                out = ""
            rc = 124
        message = M("monitor.refresh_timeout", n=r["timeout_s"]) if timed else _last_line(out)
    except OSError as e:
        rc, message = 127, " ".join(str(e).split())[:REFRESH_MESSAGE_MAX]
    # 1.190: uscito con 0 senza scrivere niente. Il 09/12 lo script leggeva None e il giro diceva «aggiornato»
    nothing = rc == 0 and _points_print(mid) == before
    if nothing:
        message = (M("monitor.refresh_nothing") + (f" — {message}" if message else ""))[:REFRESH_MESSAGE_MAX]
    st = {"state": "ok" if rc == 0 else "error", "started": started, "ended": int(time.time()), "rc": rc, "message": message}
    if nothing:
        st["nothing"] = True
    try:
        write_refresh(mid, st)
    finally:
        lock.close()
    try:
        # 20/11 (supervisor-monitor-verify-fragile-16-11): solo per i test, la riga arriva in ritardo come a macchina carica
        # (lo stato «ok» e' gia' scritto: chi legge il registro deve aspettarla)
        if os.environ.get("CM_TEST_REGISTRY_DELAY_S"):
            time.sleep(float(os.environ["CM_TEST_REGISTRY_DELAY_S"]))
        _load("cm-suggest").ledger_write([{"event": "monitor-refresh", "monitor": mid, "ok": rc == 0, "rc": rc,
                                           "seconds": st["ended"] - started, "text": message or ""}])
    except Exception:   # noqa: BLE001 — il registro e' un'informazione in piu'
        pass
    return st


def start_refresh(mid, wait=False):
    """Chiede un giro: ("started", stato) partito in sottofondo, ("done", stato) finito (wait), ("running", stato) uno e'
    gia' in corso, ("soon", secondi) troppo presto. Bad se il monitoraggio non dichiara un comando. Il blocco lo prende
    chi chiede e passa al figlio staccato col descrittore: fra la richiesta e l'avvio non c'e' un istante scoperto."""
    d = need(mid)
    r = refresh_of(d)
    if not r:
        raise Bad(M("monitor.refresh_none", id=mid))
    lock = _lock(mid)
    if lock is None:
        return "running", read_refresh(mid)
    now = int(time.time())
    old = read_refresh(mid)
    if old.get("state") in ("ok", "error") and isinstance(old.get("ended"), int) and now < old["ended"] + r["min_interval_s"]:
        lock.close()
        return "soon", old["ended"] + r["min_interval_s"] - now
    st = {"state": "running", "started": now, "ended": None, "rc": None, "message": None}
    write_refresh(mid, st)
    if wait:
        return "done", _run_refresh(mid, r, lock, now)
    try:
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "refresh", mid, "--run-fd", str(lock.fileno())],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, pass_fds=[lock.fileno()])
    finally:
        lock.close()   # il blocco resta al figlio: e' della descrizione del file aperto, non di questo descrittore
    return "started", st


# ------------------------------------------------------------------ «Bacheca»
def sync(mid, c=None):
    """La voce in «Bacheca» di un monitoraggio: una sola, aperta finche' una soglia e' superata, tolta quando il
    valore rientra o il monitoraggio non c'e' piu'. Rispetta «Mai» e una voce gia' accettata (non torna finche' regge)."""
    SG = _load("cm-suggest")
    now = int(time.time())
    key = f"monitor:{mid}"
    d = SG.load()
    before = json.dumps(d, sort_keys=True)
    rows = []
    old = next((x for x in d["items"] if x.get("key") == key), None)
    if c is None or not c["hits"]:
        if old:
            d["items"].remove(old)
            SG.close(d, old, "resolved", now, rows)
        d["accepted_live"].pop(key, None)
    elif key not in d["never"] and key not in d["accepted_live"]:
        reason = "; ".join(h["text"] for h in c["hits"])
        # 15/11: con piu' serie il valore e' quello della serie peggiore, col suo nome; una frase di chi raccoglie che
        # non la nomina la porta in coda
        name = c.get("value_series")
        value = " ".join(x for x in (name, c["value"]) if x)
        text = c["verdict"] or f"{c['title']}: {reason}" + (f" ({c['value']})" if c["value"] else "")
        if c["verdict"] and name and name not in c["verdict"]:
            text = f"{c['verdict']} · {value}"
        text = text[:SG.TEXT_MAX]
        prompt = M("monitor.suggest_prompt", title=c["title"], reason=reason, value=value or "-", id=mid, link=c["link"] or "-")
        SG.upsert(d, now, "monitor", key, text, prompt[:SG.PROMPT_MAX], SUGGEST_TTL_S, source="script")
        x = next(x for x in d["items"] if x.get("key") == key)
        if c["link"]:
            x["link"] = c["link"]
        u = next((h["url"] for h in c["hits"] if h.get("url")), None)   # 1.138: la pagina della cosa monitorata
        if u:
            x["url"] = u
        else:
            x.pop("url", None)
        x["monitor"] = mid
    if not (c and c.get("stale")):   # 1.190: i valori sono tornati, la voce «fermo» esce
        x = next((x for x in d["items"] if x.get("key") == stale_key(mid)), None)
        if x:
            d["items"].remove(x)
            SG.close(d, x, "resolved", now, rows)
        d["accepted_live"].pop(stale_key(mid), None)
        (_dir(mid) / "stale.json").unlink(missing_ok=True)
    if json.dumps(d, sort_keys=True) != before:
        SG.save(d, now)
    SG.ledger_write(rows)


def stale_key(mid):
    return f"monitor-stale:{mid}"


def stale_note(mid, d, c):
    """La voce in «Bacheca» di un monitoraggio fermo: una per fermata (stale.json lo ricorda)."""
    SG = _load("cm-suggest")
    now, s, key = int(time.time()), SG.load(), stale_key(mid)
    if key in s["never"] or key in s["accepted_live"]:
        return
    text = f"{c['title']}: {c['verdict']}"[:SG.TEXT_MAX]
    v = refresh_view(mid, d)
    tried = M("monitor.stale_tried", message=v["message"] or f"rc {v['rc']}") if v else M("monitor.stale_no_refresh")
    prompt = M("monitor.stale_prompt", title=c["title"], verdict=c["verdict"], every=d.get("every"), tried=tried, id=mid, link=c["link"] or "-")
    SG.upsert(s, now, "monitor", key, text, prompt[:SG.PROMPT_MAX], SUGGEST_TTL_S, source="script")
    x = next(x for x in s["items"] if x.get("key") == key)
    if c["link"]:
        x["link"] = c["link"]
    x["monitor"] = mid
    SG.save(s, now)


def stale_check():
    """Il giro della guardia: segna che il PC e' acceso; di ogni monitoraggio fermo prova una volta l'aggiornamento, e al
    giro dopo, se i valori non sono tornati, avvisa. Ritorna le righe per il registro della guardia."""
    now, out = _clock(), []
    beat(now)
    for mid in ids():
        try:
            d = need(mid)
            v = refresh_view(mid, d)   # prima della scheda: un giro che finisce in mezzo ha gia' scritto i valori
            c = card(mid, d)
            f = _dir(mid) / "stale.json"
            st = _read_json(f)
            if not c["stale"]:
                if st:
                    sync(mid, c)
                    out.append(f"{mid}: i valori sono tornati")
                continue
            if not st:
                sync(mid, c)   # la voce di una soglia sul valore vecchio esce
                st = {"since": c["stale_since"], "seen": now}
                _write_json(f, st)
            if st.get("noticed") or (v and v["state"] == "running"):
                continue
            if v and not st.get("tried"):
                _write_json(f, dict(st, tried=now))
                if start_refresh(mid)[0] in ("started", "running"):
                    out.append(f"{mid}: fermo, provo l'aggiornamento")
                    continue
            stale_note(mid, d, c)
            _write_json(f, dict(st, tried=st.get("tried") or now, noticed=now))
            out.append(f"{mid}: {c['verdict']}")
        except (Bad, OSError) as e:
            out.append(f"{mid}: {e}")
    return out


# ------------------------------------------------------------------ comandi
def _num(s, what):
    try:
        v = float(str(s).replace(",", ".") if str(s).count(",") == 1 and "." not in str(s) else str(s))
    except ValueError:
        raise Bad(M("monitor.bad_number", what=what, value=str(s)[:40]))
    if v != v or v in (float("inf"), float("-inf")):
        raise Bad(M("monitor.bad_number", what=what, value=str(s)[:40]))
    return v


def _opt(argv, name):
    if name in argv:
        i = argv.index(name)
        if i + 1 >= len(argv):
            raise Bad(M("monitor.missing_value", opt=name))
        v = argv[i + 1]
        del argv[i:i + 2]
        return v
    return None


def _flag(argv, name):
    if name in argv:
        argv.remove(name)
        return True
    return False


def _ts(s):
    if s is None:
        return int(time.time())
    if re.fullmatch(r"\d{9,11}", s):
        return int(s)
    try:
        return int(dt.datetime.fromisoformat(s).timestamp())
    except ValueError:
        raise Bad(M("monitor.bad_ts", value=s[:40]))


def cmd_add(argv):
    mid = check_id(argv.pop(0) if argv else "")
    title, form, unit = _opt(argv, "--title"), _opt(argv, "--form"), _opt(argv, "--unit")
    series, source, every, mx = _opt(argv, "--series"), _opt(argv, "--source"), _opt(argv, "--every"), _opt(argv, "--max")
    late = _opt(argv, "--late")
    example = _flag(argv, "--example")
    real = _flag(argv, "--real")
    refresh, r_timeout, r_interval = _opt(argv, "--refresh"), _opt(argv, "--refresh-timeout"), _opt(argv, "--refresh-min-interval")
    no_refresh = _flag(argv, "--no-refresh")
    links = []
    while "--link" in argv:   # 1.138: --link [S=]URL, piu' volte; «S=» toglie il link della serie
        links.append(_opt(argv, "--link"))
    if argv:
        raise Bad(M("monitor.unknown_option", opt=argv[0]))
    d = read_def(mid)
    new = d is None
    if new and (not title or not form):
        raise Bad(M("monitor.add_needs"))
    d = d or {"id": mid, "created": int(time.time()), "alerts": [], "series": []}
    if form is not None:
        if form not in FORMS:
            raise Bad(M("monitor.bad_form", form=form[:20], forms=", ".join(FORMS)))
        d["form"] = form
    if title is not None:
        d["title"] = title.strip()[:TITLE_MAX]
    if unit is not None:
        d["unit"] = unit.strip()[:UNIT_MAX]
    if series is not None:
        names = [s.strip() for s in series.split(",") if s.strip()]
        bad = [s for s in names if not SERIES_RE.fullmatch(s)]
        if bad:
            raise Bad(M("monitor.bad_series", series=bad[0][:40]))
        d["series"] = names
    if source is not None:
        d["source"] = source.strip()[:SOURCE_MAX]
    if every is not None:
        d["every"] = every.strip()[:20]
    if late is not None:   # 1.190
        if late.strip() in ("0", ""):
            d.pop("late", None)
        elif not seconds_of(late):
            raise Bad(M("monitor.bad_late", value=late[:20]))
        else:
            d["late"] = late.strip()
    if mx is not None:
        d["max"] = _num(mx, "--max")
    if example or real:
        d["example"] = example
    if no_refresh:
        if refresh is not None or r_timeout is not None or r_interval is not None:
            raise Bad(M("monitor.refresh_either"))
        d.pop("refresh", None)
    elif refresh is not None or r_timeout is not None or r_interval is not None:
        r = dict(d.get("refresh") or {}) if isinstance(d.get("refresh"), dict) else {}
        if refresh is not None:
            if not refresh.strip() or len(refresh) > REFRESH_CMD_MAX or "\n" in refresh or "\x00" in refresh:
                raise Bad(M("monitor.refresh_bad_cmd", max=REFRESH_CMD_MAX))
            r["cmd"] = refresh.strip()
        if not str(r.get("cmd") or "").strip():
            raise Bad(M("monitor.refresh_needs_cmd"))
        for opt, key, raw, low, top in (("--refresh-timeout", "timeout_s", r_timeout, 1, REFRESH_TIMEOUT_MAX),
                                        ("--refresh-min-interval", "min_interval_s", r_interval, 0, REFRESH_INTERVAL_MAX)):
            if raw is not None:
                if not re.fullmatch(r"\d{1,6}", raw) or not low <= int(raw) <= top:
                    raise Bad(M("monitor.refresh_bad_seconds", opt=opt, min=low, max=top))
                r[key] = int(raw)
        r.setdefault("timeout_s", REFRESH_TIMEOUT_S)
        r.setdefault("min_interval_s", REFRESH_MIN_INTERVAL_S)
        d["refresh"] = r
    for raw in links:
        name, url = ("", raw) if URL_RE.fullmatch(raw.strip()) else (raw.split("=", 1) + [""])[:2]
        name, url = name.strip(), url.strip()
        if name and not SERIES_RE.fullmatch(name):
            raise Bad(M("monitor.bad_series", series=name[:40]))
        if name and d.get("series") and name not in d["series"]:
            raise Bad(M("monitor.unknown_series", series=name[:40], id=mid, known=", ".join(d["series"])))
        lk = dict(d.get("links") or {}) if isinstance(d.get("links"), dict) else {}
        if not url:
            lk.pop(name, None)
        elif not URL_RE.fullmatch(url):
            raise Bad(M("monitor.bad_url", url=url[:80]))
        else:
            lk[name] = url
        d["links"] = lk
    if d["form"] == "meter" and d.get("max") is None:
        raise Bad(M("monitor.meter_needs_max"))
    write_def(d)
    print(M("monitor.added" if new else "monitor.updated", id=mid, form=d["form"], link=link(mid) or "-"))
    sync(mid, card(mid, d))
    return 0


def cmd_alert(argv):
    d = need(argv.pop(0) if argv else "")
    if _flag(argv, "--clear"):
        d["alerts"] = []
    else:
        series = _opt(argv, "--series")
        below, above = _opt(argv, "--below"), _opt(argv, "--above")
        nmin, nmax = _flag(argv, "--new-min"), _flag(argv, "--new-max")
        if argv:
            raise Bad(M("monitor.unknown_option", opt=argv[0]))
        if sum(x is not None and x is not False for x in (below, above, nmin or None, nmax or None)) != 1:
            raise Bad(M("monitor.alert_one"))
        if series is not None and d.get("series") and series not in d["series"]:
            raise Bad(M("monitor.unknown_series", series=series[:40], id=d["id"], known=", ".join(d["series"])))
        kind = "below" if below is not None else "above" if above is not None else "new_min" if nmin else "new_max"
        a = {"kind": kind, "value": _num(below if below is not None else above, f"--{kind}") if kind in ("below", "above") else None,
             "series": series or None}
        d["alerts"] = [x for x in d.get("alerts") or [] if (x["kind"], x.get("series")) != (kind, a["series"])] + [a]
    write_def(d)
    c = card(d["id"], d)
    print(M("monitor.alerts", id=d["id"], alerts="; ".join(a["text"] for a in c["alerts"]) or M("monitor.none")))
    sync(d["id"], c)
    return 0


def cmd_point(argv):
    d = need(argv.pop(0) if argv else "")
    series, ts, url = _opt(argv, "--series"), _ts(_opt(argv, "--ts")), _opt(argv, "--url")
    if len(argv) != 1:
        raise Bad(M("monitor.point_usage"))
    if url is not None and not URL_RE.fullmatch(url.strip()):
        raise Bad(M("monitor.bad_url", url=url[:80]))
    raw = argv[0]
    if d["form"] == "status":
        low = raw.strip().lower()
        if low not in YES + NO:
            raise Bad(M("monitor.bad_status", value=raw[:40]))
        value = 1.0 if low in YES else 0.0
    else:
        value = _num(raw, "VALORE")
    names = d.get("series") or []
    if series is None:
        if len(names) > 1 or (d["form"] in ("multiples", "table") and names):
            raise Bad(M("monitor.series_needed", id=d["id"], known=", ".join(names)))
        series = names[0] if names else ""
    elif names and series not in names and d["form"] != "table":
        raise Bad(M("monitor.unknown_series", series=series[:40], id=d["id"], known=", ".join(names)))
    elif not SERIES_RE.fullmatch(series):
        raise Bad(M("monitor.bad_series", series=series[:40]))
    p = _dir(d["id"])
    with open(p / "points.jsonl", "a") as f:
        f.write(json.dumps(dict({"ts": ts, "series": series, "value": value}, **({"url": url.strip()} if url else {}))) + "\n")
    c = card(d["id"], d)
    sync(d["id"], c)
    print(line_of(c))
    return 0


def cmd_verdict(argv):
    d = need(argv.pop(0) if argv else "")
    if len(argv) != 1:
        raise Bad(M("monitor.verdict_usage"))
    d["verdict"] = " ".join(argv[0].split())[:VERDICT_MAX] or None
    d["verdict_at"] = int(time.time())
    write_def(d)
    c = card(d["id"], d)
    sync(d["id"], c)
    print(line_of(c))
    return 0


def cmd_list(argv):
    cs = cards()
    if "--json" in argv:
        print(json.dumps({"at": int(time.time()), "items": cs}, ensure_ascii=False))
        return 0
    if not cs:
        print(M("monitor.empty"))
        return 0
    for c in cs:
        mark = "!" if c["status"] == "watch" else " "
        print(f"{mark} {c['id']:<24} {c['form']:<9} {(c['value'] or '-'):>12}  {c['verdict'] or c['delta'] or ''}")
    return 0


def cmd_show(argv):
    c = card(check_id(argv[0] if argv else ""))
    if "--json" in argv:
        print(json.dumps(c, ensure_ascii=False))
        return 0
    print(f"{c['title']} ({c['id']}, {c['form']}{', ' + M('monitor.example') if c['example'] else ''})")
    print(f"  {M('monitor.status_' + c['status'])}: {c['value_series'] + ' ' if c.get('value_series') else ''}{c['value'] or '-'}{'  ' + c['delta'] if c['delta'] else ''}")
    if c["verdict"]:
        print(f"  {c['verdict']}")
    for s in c["series"]:
        print(f"  {s['name'] or '-'}: {s['n']} {M('monitor.points')}, {M('monitor.last')} {s['last_text'] or '-'}")
    for a in c["alerts"]:
        print(f"  {M('monitor.alert')}: {a['text']}{'  ←' if any(h['kind'] == a['kind'] and h['series'] == a['series'] for h in c['hits']) else ''}")
    r = refresh_of(read_def(c["id"]))
    if r:   # il comando si vede solo qui, su questa macchina: nella scheda dell'app non entra
        v = c["refresh"]
        when = dt.datetime.fromtimestamp(v["ended"] or v["started"]).strftime("%d/%m %H:%M") if (v["ended"] or v["started"]) else "-"
        print(f"  {M('monitor.refresh_label')}: {r['cmd']}  ({r['timeout_s']} s, {M('monitor.refresh_every')} {r['min_interval_s']} s)")
        print(f"  {M('monitor.refresh_last')}: {M('monitor.refresh_state_' + v['state'])} {when}{' · ' + v['message'] if v['message'] else ''}"
              f"{' · ' + M('monitor.refresh_external') if v.get('external') else ''}")
    if c["link"]:
        print(f"  {c['link']}")
    return 0


def cmd_set(argv):
    """`set ID --refresh CMD | --no-refresh`: come add su un monitoraggio che c'e' gia'; mai uno nuovo."""
    need(argv[0] if argv else "")
    return cmd_add(argv)


def cmd_refresh(argv):
    mid = check_id(argv.pop(0) if argv else "")
    wait, fd = _flag(argv, "--wait"), _opt(argv, "--run-fd")
    if argv:
        raise Bad(M("monitor.unknown_option", opt=argv[0]))
    if fd is not None:   # interno: il figlio staccato di start_refresh, col blocco ereditato
        r = refresh_of(need(mid))
        st = read_refresh(mid)
        try:
            lock = os.fdopen(int(fd), "a")
        except (ValueError, OSError):
            raise Bad(M("monitor.unknown_option", opt="--run-fd"))
        if not r or st.get("state") != "running":
            lock.close()
            raise Bad(M("monitor.unknown_option", opt="--run-fd"))
        return 0 if _run_refresh(mid, r, lock, st.get("started") or int(time.time()))["rc"] == 0 else 1
    what, info = start_refresh(mid, wait=wait)
    if what == "running":
        print(M("monitor.refresh_running", id=mid))
        return 3
    if what == "soon":
        print(M("monitor.refresh_soon", id=mid, n=info))
        return 4
    if what == "started":
        print(M("monitor.refresh_started", id=mid))
        return 0
    ok = info["rc"] == 0
    if ok and info.get("nothing"):
        print(f"{mid}: {info['message']}")
        return 0
    print(M("monitor.refresh_done" if ok else "monitor.refresh_failed", id=mid, rc=info["rc"], message=info["message"] or "-"),
          file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


def cmd_stale_check(argv):
    """Interno, della guardia (`guard run`)."""
    for line in stale_check():
        print(line)
    return 0


def cmd_line(argv):
    print(line_of(card(check_id(argv[0] if argv else ""))))
    return 0


def cmd_remove(argv):
    d = need(argv[0] if argv else "")
    shutil.rmtree(_dir(d["id"]))
    sync(d["id"], None)
    print(M("monitor.removed", id=d["id"]))
    return 0


def main(argv):
    fn = {"add": cmd_add, "alert": cmd_alert, "point": cmd_point, "verdict": cmd_verdict, "list": cmd_list,
          "show": cmd_show, "line": cmd_line, "remove": cmd_remove, "set": cmd_set, "refresh": cmd_refresh,
          "stale-check": cmd_stale_check}.get(argv[0] if argv else "")
    if not fn:
        print(__doc__)
        return 2
    try:
        return fn(list(argv[1:]))
    except Bad as e:
        print(f"supervisor monitor: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
