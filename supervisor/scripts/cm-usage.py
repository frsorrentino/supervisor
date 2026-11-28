#!/usr/bin/env python3
"""La quota di un account letta dal server, come la mostra claude.ai (28/11/2026, supervisor-quota-dal-server-28-11).

PERCHE': `rate_limits` della statusline e' il numero dell'ultima risposta del modello a una sessione. Dopo un
azzeramento manuale dei limiti la settimana e' rimasta all'89% in `supervisor quota` e nell'app, con un file fresco di
un minuto, mentre claude.ai e il server dicevano 5% (le cinque ore invece tornavano: 34 e 34).

SOLO SE ACCESO: `quota.server` e' spento di base, e lo accende `supervisor quota server on`. Spento, supervisor non apre
`.credentials.json` (lo dice il README) e tutto va come prima: i file della statusline.

ACCESO, per ogni account: si apre `<config_dir>/.credentials.json`, se ne leggono solo claudeAiOauth.accessToken ed
expiresAt, e il token va SOLO a GET https://api.anthropic.com/api/oauth/usage (anthropic-beta: oauth-2025-04-20): una
chiamata che non consuma token del modello e non avvia sessioni. Il token non si salva, non si stampa e non si rinnova:
il token d'accesso dura 8 ore dall'ultimo rinnovo, che fa Claude Code; scaduto (o rifiutato, 401) la lettura torna alla
statusline e lo dice. Rinnovarlo col refresh token vorrebbe dire riscrivere le credenziali di Claude Code, e una gara col
rinnovo di una sessione puo' scollegare l'account: deciso di no. Nessun redirect: il token non segue un 3xx altrove.

L'ENDPOINT NON E' DOCUMENTATO: la risposta si legge in due forme, five_hour/seven_day {utilization, resets_at} e
limits [{kind: session|weekly_all, percent, resets_at}]; una voce che manca in una si prende dall'altra. Senza nessuna
delle due percentuali, un corpo che non e' JSON, un HTTP diverso da 200 o il server che non risponde: la statusline,
col motivo (unexpected, http_<codice>, unreachable). Un 429 aspetta Retry-After (5 minuti senza).

LA CACHE (<state_dir>/quota-server.json, per cartella di configurazione): l'ultima lettura buona (at, data: le quattro
voci della statusline) e l'ultimo errore dopo di essa. Una lettura piu' giovane di TTL_S si riusa: al piu' una chiamata
ogni 3 minuti per account, chiunque chieda. Chiama il server solo chi passa fetch_ok (cm-quota: `supervisor quota`, il
relay, la notte); la guardia, gli avvisi e l'avviso al lancio leggono la cache. Il relay ricalcola la quota ogni 5
minuti: dopo un azzeramento il numero nuovo arriva entro TTL_S + 300 s + una spinta, sotto i 10 minuti. Una lettura del
server vale piu' della statusline fino a FRESH_S; oltre, torna la statusline.

Prove: CM_USAGE_URL al posto dell'indirizzo, accettato solo verso 127.0.0.1 o localhost (un server finto): il token non
puo' andare altrove che ad Anthropic.

Uso: cm-usage.py read CONFIG_DIR... [--cache FILE] [--no-fetch]   (JSON {config_dir: lettura}: le prove e gli host)
"""
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

URL = "https://api.anthropic.com/api/oauth/usage"
BETA = "oauth-2025-04-20"
CACHE_NAME = "quota-server.json"
TTL_S = 180            # una lettura piu' giovane si riusa
FRESH_S = 900          # fin qui la lettura del server vale piu' della statusline
TIMEOUT_S = 6
EXPIRY_MARGIN_S = 60   # un token che scade entro un minuto e' gia' scaduto
RETRY_429_S = 300
LOCAL_REASONS = ("no_credentials", "unreadable", "no_token", "expired")   # senza rete: si riprova a ogni lettura


def usage_url():
    u = os.environ.get("CM_USAGE_URL") or ""
    if re.match(r"^http://(127\.0\.0\.1|localhost)(:\d+)?/", u):
        return u
    return URL


def token_of(config_dir, now=None):
    """(token, None) o (None, motivo). L'unico punto che apre .credentials.json: solo accessToken ed expiresAt (ms)."""
    now = time.time() if now is None else now
    f = Path(config_dir) / ".credentials.json"
    try:
        o = json.loads(f.read_text(encoding="utf-8"))
        o = o.get("claudeAiOauth") if isinstance(o, dict) else None
    except FileNotFoundError:
        return None, "no_credentials"
    except (OSError, ValueError):
        return None, "unreadable"
    tok = o.get("accessToken") if isinstance(o, dict) else None
    if not isinstance(tok, str) or not tok.strip():
        return None, "no_token"
    exp = o.get("expiresAt")
    if isinstance(exp, (int, float)) and not isinstance(exp, bool) and exp / 1000 <= now + EXPIRY_MARGIN_S:
        return None, "expired"
    return tok.strip(), None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):   # noqa: D102 — un 3xx resta un errore http_3xx
        return None


def _retry_after(v):
    try:
        s = int(float(str(v).strip()))
        return s if 0 < s <= 86400 else None
    except (TypeError, ValueError):
        return None


def fetch(token, timeout=TIMEOUT_S):
    """(corpo, None, None) o (None, motivo, riprova_fra_s)."""
    req = urllib.request.Request(usage_url(), headers={
        "Authorization": "Bearer " + token, "anthropic-beta": BETA, "Accept": "application/json",
        "User-Agent": "supervisor-quota"})
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=timeout) as r:
            raw = r.read(1 << 20)
    except urllib.error.HTTPError as e:
        ra = _retry_after(e.headers.get("Retry-After") if e.headers else None)
        return None, f"http_{e.code}", (ra or RETRY_429_S) if e.code == 429 else ra
    except (urllib.error.URLError, OSError, ValueError):   # rete, DNS, tempo scaduto (socket.timeout e' un OSError)
        return None, "unreachable", None
    try:
        return json.loads(raw.decode("utf-8")), None, None
    except (UnicodeDecodeError, ValueError):
        return None, "unexpected", None


def _num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
        return None
    return float(v)


def _epoch(v):
    """resets_at in ISO 8601 (anche con Z e decimali di qualunque lunghezza), in secondi o in millisecondi; None se non
    si legge."""
    if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
        v = v / 1000 if v > 1e11 else v
        return int(v) if v > 1e9 else None
    if not isinstance(v, str) or not v.strip():
        return None
    s = v.strip().replace("Z", "+00:00")
    s = re.sub(r"(\.\d+)", lambda m: (m.group(1) + "000000")[:7], s, count=1)   # Python < 3.11 vuole 6 cifre
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    return round(d.timestamp()) if d.tzinfo else None


def parse(body):
    """Le quattro voci della statusline (five_hour_used_pct, five_hour_resets_at, weekly_used_pct, weekly_resets_at)
    dal corpo della risposta, o None quando non c'e' ne' la percentuale delle 5 ore ne' quella della settimana."""
    if not isinstance(body, dict):
        return None
    limits = [x for x in body.get("limits") if isinstance(x, dict)] if isinstance(body.get("limits"), list) else []
    out = {}
    for key, kind, pk, rk in (("five_hour", "session", "five_hour_used_pct", "five_hour_resets_at"),
                              ("seven_day", "weekly_all", "weekly_used_pct", "weekly_resets_at")):
        o = body.get(key) if isinstance(body.get(key), dict) else {}
        pct, rst = _num(o.get("utilization")), _epoch(o.get("resets_at"))
        alt = next((x for x in limits if x.get("kind") == kind), {})
        if pct is None:
            pct = _num(alt.get("percent"))
        if rst is None:
            rst = _epoch(alt.get("resets_at"))
        out[pk], out[rk] = pct, rst
    if out["five_hour_used_pct"] is None and out["weekly_used_pct"] is None:
        return None
    return out


def _load(p):
    try:
        d = json.loads(Path(p).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(p, db):
    p = Path(p)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(f"{p.name}.{os.getpid()}.tmp")
        tmp.write_bytes(json.dumps(db, sort_keys=True).encode("utf-8"))
        os.replace(tmp, p)
    except OSError:
        pass


def _due(e, now):
    if now < float(e.get("retry_at") or 0):
        return False
    if e.get("error") in LOCAL_REASONS and float(e.get("error_at") or 0) >= float(e.get("at") or 0):
        return True   # un token rinnovato da una sessione si usa subito: controllarlo costa la lettura di un file
    return now - max(float(e.get("at") or 0), float(e.get("error_at") or 0)) >= TTL_S


def read(config_dir, cache_path, now=None, fetch_ok=True):
    """La lettura del server per un account: {at, data} dell'ultima lettura buona (anche vecchia: chi legge guarda
    l'eta' con fresh()), piu' error ed error_at quando l'ultimo tentativo dopo di essa e' andato male. Rifatta quando e'
    il momento (_due) e fetch_ok; altrimenti quella della cache."""
    now = time.time() if now is None else now
    db = _load(cache_path)
    key = str(config_dir)
    e = dict(db.get(key)) if isinstance(db.get(key), dict) else {}
    if not fetch_ok or not _due(e, now):
        return e
    tok, why = token_of(config_dir, now)
    retry, data = None, None
    if tok:
        body, why, retry = fetch(tok)
        if why is None:
            data = parse(body)
            why = None if data is not None else "unexpected"
    if why is None:
        e = {"at": now, "data": data}
    else:
        e.update(error=why, error_at=now)
        e.pop("retry_at", None)
        if retry:
            e["retry_at"] = now + retry
    db[key] = e
    _save(cache_path, db)
    return e


def fresh(e, now=None):
    now = time.time() if now is None else now
    return isinstance((e or {}).get("data"), dict) and now - float(e.get("at") or 0) <= FRESH_S


def error_of(e, now=None):
    """Il motivo per cui la lettura del server non vale adesso, o None quando vale: l'errore dell'ultimo tentativo,
    «stale» per una lettura buona ma vecchia, «never» quando non c'e' stato nessun tentativo."""
    if fresh(e, now):
        return None
    return (e or {}).get("error") or ("stale" if (e or {}).get("data") else "never")


def data_for(config_dir, statusline_file, state_dir, enabled, now=None, fetch_ok=False):
    """Il dizionario della statusline per un account: quello del server se `enabled` (quota.server) e la lettura e'
    fresca, altrimenti il file della statusline (la riserva). None se non c'e' nessuno dei due. Per chi legge la quota
    senza mostrarla (la guardia, gli avvisi, l'avviso al lancio): di base senza chiamate (fetch_ok=False)."""
    now = time.time() if now is None else now
    if enabled:
        e = read(config_dir, Path(state_dir) / CACHE_NAME, now, fetch_ok)
        if fresh(e, now):
            return dict(e["data"], _fonte="server", _at=e["at"])
    try:
        d = json.loads(Path(statusline_file).read_text())
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def main(argv):
    if len(argv) < 2 or argv[0] != "read":
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    args = argv[1:]
    cache = None
    if "--cache" in args:
        i = args.index("--cache")
        cache = args[i + 1] if i + 1 < len(args) else None
        args = args[:i] + args[i + 2:]
    fetch_ok = "--no-fetch" not in args
    dirs = [a for a in args if a != "--no-fetch"]
    cache = cache or str(Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "cc-supervisor" / CACHE_NAME)
    print(json.dumps({d: read(d, cache, fetch_ok=fetch_ok) for d in dirs}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
