#!/usr/bin/env python3
"""La quota letta dal server, come la mostra claude.ai (28/11/2026, supervisor-quota-dal-server-28-11).

Dopo un azzeramento manuale dei limiti la settimana restava all'89% in `supervisor quota` e nell'app, con un file
della statusline fresco, mentre claude.ai e il server dicevano 5%. Un server finto in locale (CM_USAGE_URL) fa la
parte di api.anthropic.com/api/oauth/usage.

QS1 quota.server acceso: il numero viene dal server (5%, non l'89% della statusline), fonte server, col reset del
    server; una richiesta GET col token dell'account e anthropic-beta; in tabella 5%
QS2 token scaduto: nessuna richiesta col suo token, il numero della statusline, server_errore expired, e la tabella lo
    dice accanto al numero, con la nota
QS3 un account senza file della statusline (senza sessioni) ha la quota dal server
QS4 una lettura piu' giovane di TTL_S si riusa senza richieste; piu' vecchia si rifa' e il numero nuovo arriva; TTL_S
    + i 300 s del relay + una spinta stanno sotto i 10 minuti
QS5 l'endpoint risponde in modo diverso: solo `limits` si legge; HTTP 500, 401, un corpo che non e' JSON, un JSON
    senza percentuali, percentuali in stringa: la statusline col motivo; un 429 aspetta Retry-After; un 302 non si
    segue e il token non arriva altrove
QS6 un errore dopo una lettura buona ancora fresca (<= FRESH_S): resta il numero del server
QS7 un altro host: la lettura del server dal suo aiutante vale piu' di un file della statusline piu' fresco; una voce
    d'errore non conta; usage_round chiede il verbo usage solo acceso e al piu' ogni USAGE_EVERY_S, e un errore lascia
    le voci di prima
QS8 spento (di base): nessuna richiesta anche con credenziali valide, e --json senza i campi nuovi: come prima
QS9 `supervisor quota server on|off`: scrive solo quota.server (il resto e i permessi del file com'erano), dice in una
    riga cosa vuol dire; senza argomento lo stato; argomento sbagliato 2; config illeggibile 1 e file intatto
QS10 la guardia, l'avviso al lancio e gli avvisi del mattino leggono la lettura del server dalla cache, senza
    richieste; spento, la statusline come prima
QS11 il token non compare nella cache, nel JSON ne' nella tabella
QS12 l'aiutante di Windows: verbo usage a parte (status non legge credenziali), TLS 1.2, nessun redirect, il token
    solo nell'intestazione verso api.anthropic.com
"""
import hashlib
import http.server
import importlib.util
import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = T.tmpdir()
home = Path(tmp) / "home"
src = Path(tmp) / "quota"
src.mkdir()
UNO, DUE = home / ".claude", home / ".claude-b"
for d in (UNO, DUE):
    d.mkdir(parents=True)
STATE = home / ".local" / "state" / "cc-supervisor"
CACHE = STATE / "quota-server.json"
now = time.time()
R5, R7 = int(now // 60 * 60) + 3 * 3600, int(now // 60 * 60) + 4 * 86400
TOK_UNO, TOK_DUE = "sk-ant-oat01-uno-segreto", "sk-ant-oat01-due-segreto"


def creds(d, tok, exp_s):
    (d / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {
        "accessToken": tok, "refreshToken": "sk-ant-ort01-mai", "expiresAt": int((time.time() + exp_s) * 1000),
        "scopes": ["user:inference", "user:profile"], "subscriptionType": "max"}}))


creds(UNO, TOK_UNO, 4 * 3600)
creds(DUE, TOK_DUE, -3600)


def qfile(d):
    return src / f"quota-{hashlib.sha256(str(d).encode()).hexdigest()[:8]}.json"


def statusline(d, h5, w7):
    qfile(d).write_text(json.dumps({"five_hour_used_pct": h5, "five_hour_resets_at": R5, "weekly_used_pct": w7, "weekly_resets_at": R7}))


statusline(UNO, 34, 89)
statusline(DUE, 10, 40)
BASE = {"language": "it", "accounts": {"uno": {"config_dir": str(UNO)}, "due": {"config_dir": str(DUE), "tmux_prefix": "due-"}},
        "quota": {"source": str(src), "warn_pct": 85}, "workspace": {"sessions_scope": "all"}}
cfg_on, cfg_off = Path(tmp) / "on.json", Path(tmp) / "off.json"
cfg_on.write_text(json.dumps(dict(BASE, quota=dict(BASE["quota"], server=True))))
cfg_off.write_text(json.dumps(BASE))


def iso(t):
    return datetime.fromtimestamp(t + 0.151062, timezone.utc).isoformat()


def legacy(h5, w7):
    return {"five_hour": {"utilization": h5, "resets_at": iso(R5), "limit_dollars": None},
            "seven_day": {"utilization": w7, "resets_at": iso(R7), "limit_dollars": None},
            "seven_day_opus": None, "extra_usage": {"is_enabled": False},
            "limits": [{"kind": "session", "percent": h5, "resets_at": iso(R5)}, {"kind": "weekly_all", "percent": w7, "resets_at": iso(R7)}]}


class Fake:
    def __init__(self):
        self.reqs, self.reply = [], (200, {}, b"{}")
        me = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                me.reqs.append({"path": self.path, "auth": self.headers.get("Authorization"), "beta": self.headers.get("anthropic-beta")})
                code, hdrs, body = me.reply
                self.send_response(code)
                for k, v in hdrs.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/api/oauth/usage"

    def answer(self, body, code=200, headers=None):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.reply = (code, dict({"Content-Type": "application/json"}, **(headers or {})), raw)


fake, other = Fake(), Fake()
fake.answer(legacy(34.0, 5.0))


def env(cfg):
    return {"PATH": os.environ["PATH"], "HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg), "CM_USAGE_URL": fake.url}


def quota(cfg=cfg_on, *args):
    return subprocess.run([sys.executable, str(T.SCRIPTS / "cm-quota.py"), *args], capture_output=True, text=True, env=env(cfg), timeout=60)


def qjson(cfg=cfg_on):
    r = quota(cfg, "--json", "--no-screen")
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {"_err": (r.stdout + r.stderr)[-400:]}


def age_cache(d, by):
    """La lettura in cache di `d` piu' vecchia di `by` secondi (il tempo che passa, senza aspettarlo)."""
    db = json.loads(CACHE.read_text())
    e = db[str(d)]
    for k in ("at", "error_at", "retry_at"):
        if isinstance(e.get(k), (int, float)):
            e[k] -= by
    CACHE.write_text(json.dumps(db))


def load_usage():
    p = T.SCRIPTS / "cm-usage.py"
    if not p.is_file():
        return None
    spec = importlib.util.spec_from_file_location("cm_usage", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


U = load_usage()

# ------------------------------------------------------------------ QS1-QS3
d = qjson()
u1, d2 = d.get("uno") or {}, d.get("due") or {}
T.check("QS1 server on: the week comes from the server (5%, not the statusline's 89%), source server, the server's reset",
        u1.get("settimana_pct") == 5.0 and u1.get("cinque_ore_pct") == 34.0 and u1.get("fonte") == "server"
        and u1.get("reset_settimanale") == R7 and u1.get("reset_cinque_ore") == R5 and u1.get("stato") == "ok", json.dumps(u1)[:400])
mine = [x for x in fake.reqs if x["auth"] == f"Bearer {TOK_UNO}"]
T.check("QS1 one GET to /api/oauth/usage with the account's token and anthropic-beta: oauth-2025-04-20",
        len(mine) == 1 and mine[0]["path"] == "/api/oauth/usage" and mine[0]["beta"] == "oauth-2025-04-20", json.dumps(fake.reqs))
T.check("QS2 expired token: no request with it, the statusline's number, server_errore expired",
        not [x for x in fake.reqs if TOK_DUE in str(x["auth"])] and d2.get("settimana_pct") == 40 and d2.get("fonte") == "statusline"
        and d2.get("server_errore") == "expired", json.dumps(d2)[:400])
r = quota()
row = next((x for x in r.stdout.splitlines() if x.startswith("uno ")), "")
row2 = next((x for x in r.stdout.splitlines() if x.startswith("due ")), "")
T.check("QS1 the table: 5% for the week", "5%" in row and "89%" not in row, r.stdout + r.stderr)
T.check("QS2 the table says it next to the number, with the note", "(statusline: token scaduto)" in row2 and "8 ore" in r.stdout, r.stdout)
qfile(UNO).unlink()
age_cache(UNO, 10 ** 4) if CACHE.is_file() and str(UNO) in json.loads(CACHE.read_text()) else None
d = qjson()
T.check("QS3 an account with no statusline file (no session) gets its quota from the server",
        (d.get("uno") or {}).get("stato") == "ok" and (d.get("uno") or {}).get("settimana_pct") == 5.0, json.dumps(d.get("uno"))[:300])
statusline(UNO, 34, 89)

# ------------------------------------------------------------------ QS4 la cache
n0 = len(fake.reqs)
d = qjson()
T.check("QS4 a reading younger than TTL_S is reused: no request", len(fake.reqs) == n0 and (d.get("uno") or {}).get("settimana_pct") == 5.0,
        f"{len(fake.reqs) - n0} requests")
fake.answer(legacy(2.0, 0.0))
if CACHE.is_file():
    age_cache(UNO, (U.TTL_S if U else 180) + 1)
d = qjson()
T.check("QS4 older than TTL_S: read again, the new number arrives (a reset shows up)",
        len(fake.reqs) == n0 + 1 and (d.get("uno") or {}).get("settimana_pct") == 0.0 and (d.get("uno") or {}).get("cinque_ore_pct") == 2.0,
        json.dumps(d.get("uno"))[:300])
relay = (T.SCRIPTS / "cm-relay.py").read_text(encoding="utf-8")
T.check("QS4 TTL_S + the relay's 300 s + one push stay under 10 minutes",
        U is not None and U.TTL_S + 300 + 60 < 600 and 'ttl=300, min_age=120, deps=_quota_files()' in relay, str(U and U.TTL_S))


# ------------------------------------------------------------------ QS5 risposte diverse
def again(body, code=200, headers=None, by=None):
    fake.answer(body, code, headers)
    if CACHE.is_file():
        age_cache(UNO, by if by is not None else (U.FRESH_S if U else 900) + 1)
    return qjson().get("uno") or {}


q = again({"limits": [{"kind": "session", "percent": 12, "resets_at": iso(R5)}, {"kind": "weekly_all", "percent": 7, "resets_at": iso(R7)},
                      {"kind": "weekly_scoped", "percent": 0, "resets_at": iso(R7)}]})
T.check("QS5 only `limits` (no five_hour/seven_day): read from it", q.get("fonte") == "server" and q.get("cinque_ore_pct") == 12.0
        and q.get("settimana_pct") == 7.0 and q.get("reset_settimanale") == R7, json.dumps(q)[:300])
for label, body, code, why in (("HTTP 500", {"error": "x"}, 500, "http_500"), ("HTTP 401", {"type": "error"}, 401, "http_401"),
                               ("a body that is not JSON", b"<html>busy</html>", 200, "unexpected"),
                               ("JSON with no percentage", {"five_hour": None, "seven_day": None, "limits": []}, 200, "unexpected"),
                               ("percentages as strings", {"five_hour": {"utilization": "34"}, "seven_day": {"utilization": "5"}}, 200, "unexpected")):
    q = again(body, code)
    T.check(f"QS5 {label}: the statusline's number, with the reason {why}",
            q.get("fonte") == "statusline" and q.get("settimana_pct") == 89 and q.get("server_errore") == why, json.dumps(q)[:300])
q = again({"type": "error"}, 429, {"Retry-After": "600"})
n1 = len(fake.reqs)
if CACHE.is_file():
    age_cache(UNO, (U.TTL_S if U else 180) + 1)
q2 = qjson().get("uno") or {}
T.check("QS5 a 429 waits for Retry-After: no request before it, the statusline meanwhile",
        q.get("server_errore") == "http_429" and len(fake.reqs) == n1 and q2.get("server_errore") == "http_429" and q2.get("settimana_pct") == 89,
        f"{json.dumps(q2)[:200]} {len(fake.reqs) - n1}")
if CACHE.is_file():
    age_cache(UNO, 700)
other.answer(legacy(1.0, 1.0))
q = again(b"", 302, {"Location": other.url})
T.check("QS5 a 302 is not followed: the token never reaches the other address", q.get("server_errore") == "http_302" and not other.reqs,
        f"{json.dumps(q)[:200]} {other.reqs}")

# ------------------------------------------------------------------ QS6
q = again(legacy(30.0, 6.0))
q = again({"error": "x"}, 500, by=(U.TTL_S if U else 180) + 1)
T.check("QS6 an error after a good reading still fresh: the server's number stays", q.get("fonte") == "server" and q.get("settimana_pct") == 6.0,
        json.dumps(q)[:300])

# ------------------------------------------------------------------ QS7 un altro host
snap = STATE / "hosts" / "box.json"
snap.parent.mkdir(parents=True, exist_ok=True)
cfg_h = Path(tmp) / "hosts.json"
cfg_h.write_text(json.dumps(dict(json.loads(cfg_on.read_text()), hosts={"box": {"kind": "windows-native", "transport": {"ssh": "box"}, "measured": {"home": "/rh"}}})))
qh = hashlib.sha256("/rh\\.claude".encode()).hexdigest()[:8]   # il nome del file su un host Windows (cm-hosts.quota_hash)
creds(UNO, TOK_UNO, -60)   # qui il token e' scaduto: il numero del server puo' venire solo dall'host


def box(items, file_w7=89.0, file_age=10):
    snap.write_text(json.dumps({"name": "box", "read_at": time.time(), "status": {"sessions": [], "quota": [
        {"file": f"quota-{qh}.json", "mtime": time.time() - file_age, "data": {"weekly_used_pct": file_w7, "weekly_resets_at": R7}}]},
        "usage": {"read_at": time.time(), "items": items}}))
    if CACHE.is_file() and str(UNO) in json.loads(CACHE.read_text()):
        age_cache(UNO, 10 ** 4)
    return qjson(cfg_h).get("uno") or {}


q = box([{"config_dir": ".claude", "at": time.time() - 60, "body": legacy(20.0, 5.0)}])
T.check("QS7 another host: its server reading beats a fresher statusline file (there or here)",
        q.get("fonte") == "server" and q.get("provenienza") == "box" and q.get("settimana_pct") == 5.0 and q.get("cinque_ore_pct") == 20.0, json.dumps(q)[:300])
q = box([{"config_dir": ".claude", "at": time.time() - 60, "error": "expired"}])
T.check("QS7 an error item from the host does not count: the statusline", q.get("fonte") == "statusline" and q.get("settimana_pct") == 89.0,
        json.dumps(q)[:300])
q = box([{"config_dir": ".claude", "at": time.time() - 2000, "body": legacy(20.0, 5.0)}])
T.check("QS7 an old server reading from the host (> FRESH_S) does not beat the statusline", q.get("fonte") == "statusline", json.dumps(q)[:300])
creds(UNO, TOK_UNO, 4 * 3600)
ROUND = r'''
import importlib.util, json, sys, time
spec = importlib.util.spec_from_file_location("cm_hosts", sys.argv[1]); hm = importlib.util.module_from_spec(spec); spec.loader.exec_module(hm)
class A:
    def __init__(self, fail=False): self.calls, self.fail = [], fail
    def call(self, verb, *a, **k):
        self.calls.append(verb)
        if self.fail: raise hm.ad.HostError("remote", "unknown verb usage")
        return {"ok": True, "usage": [{"config_dir": ".claude", "at": 1, "body": {}}]}
out = {}
a = A(); s = {}; hm.usage_round("box", a, {}, s); out["first"] = [a.calls, s.get("usage", {}).get("items")]
a2 = A(); s2 = {}; hm.usage_round("box", a2, s, s2); out["soon"] = [a2.calls, bool(s2.get("usage"))]
old = {"usage": dict(s.get("usage") or {"items": []}, read_at=time.time() - hm.USAGE_EVERY_S - 1)}
a3 = A(fail=True); s3 = {}; hm.usage_round("box", a3, old, s3); out["fail"] = [a3.calls, s3.get("usage", {}).get("items"), s3.get("usage", {}).get("error")]
a4 = A(); s4 = {}; hm.usage_round("local", a4, {}, s4); out["local"] = [a4.calls, "usage" in s4]
print(json.dumps(out))
'''


def round_with(cfg):
    r = subprocess.run([sys.executable, "-c", ROUND, str(T.SCRIPTS / "cm-hosts.py")], capture_output=True, text=True, env=env(cfg), timeout=60)
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"_err": (r.stdout + r.stderr)[-300:]}


o = round_with(cfg_on)
T.check("QS7 usage_round: asks the host's helper for `usage` when on, keeps the items",
        o.get("first") == [["usage"], [{"config_dir": ".claude", "at": 1, "body": {}}]], json.dumps(o)[:300])
T.check("QS7 usage_round: not again before USAGE_EVERY_S (the earlier reading is kept); never for local",
        o.get("soon") == [[], True] and o.get("local") == [[], False], json.dumps(o)[:300])
T.check("QS7 usage_round: an old helper without the verb keeps the earlier items and says why",
        o.get("fail") == [["usage"], [{"config_dir": ".claude", "at": 1, "body": {}}], "remote"], json.dumps(o)[:300])
o = round_with(cfg_off)
T.check("QS7 usage_round with quota.server off: no call, no usage", o.get("first") == [[], None], json.dumps(o)[:300])

# ------------------------------------------------------------------ QS8 spento
n0 = len(fake.reqs)
fake.answer(legacy(1.0, 1.0))
d = qjson(cfg_off)
T.check("QS8 off (the default): no request even with valid credentials, the statusline's number, no new fields",
        len(fake.reqs) == n0 and (d.get("uno") or {}).get("settimana_pct") == 89 and "fonte" not in (d.get("uno") or {})
        and "server_errore" not in (d.get("uno") or {}), json.dumps(d.get("uno"))[:300])
r = quota(cfg_off)
T.check("QS8 off: the table as before, no statusline marks or note", "(statusline:" not in r.stdout and "8 ore" not in r.stdout and "89%" in r.stdout,
        r.stdout)
T.check("QS8 the default is off", U is not None and '"server": False' in (T.SCRIPTS / "cm-config.py").read_text(encoding="utf-8"))

# ------------------------------------------------------------------ QS9 server on|off
cfg_w = Path(tmp) / "w.json"
cfg_w.write_text(json.dumps(dict(BASE, bot={"enabled": False}), indent=1))
os.chmod(cfg_w, 0o640)
r = quota(cfg_w, "server", "on")
w = json.loads(cfg_w.read_text())
T.check("QS9 `server on` writes only quota.server, the rest and the file's mode as they were",
        r.returncode == 0 and w["quota"] == dict(BASE["quota"], server=True) and w["bot"] == {"enabled": False} and w["accounts"] == BASE["accounts"]
        and (os.stat(cfg_w).st_mode & 0o777) == 0o640, r.stdout + r.stderr)
line = r.stdout.strip()
T.check("QS9 `server on` says in one line what it means: the access token goes only to api.anthropic.com, not stored, not renewed",
        len(line.splitlines()) == 1 and "api.anthropic.com" in line and "token d'accesso" in line and "non lo salva" in line and "non lo rinnova" in line, line)
r = quota(cfg_w, "server")
T.check("QS9 `server` alone says it is on", r.returncode == 0 and "server off" in r.stdout, r.stdout + r.stderr)
r = quota(cfg_w, "server", "off")
T.check("QS9 `server off`: quota.server false, said", r.returncode == 0 and json.loads(cfg_w.read_text())["quota"]["server"] is False and "spenta" in r.stdout,
        r.stdout + r.stderr)
r = quota(cfg_w, "server", "forse")
T.check("QS9 a wrong argument: exit 2", r.returncode == 2, r.stdout + r.stderr)
bad = Path(tmp) / "bad.json"
bad.write_text('{"quota": {"server": fal')
before = bad.read_bytes()
r = subprocess.run([sys.executable, str(T.SCRIPTS / "cm-quota.py"), "server", "on"], capture_output=True, text=True,
                   env=dict(env(cfg_on), CC_SUPERVISOR_CONFIG=str(bad)), timeout=60)
T.check("QS9 a config that does not parse: exit 1, the file untouched", r.returncode == 1 and bad.read_bytes() == before, r.stdout + r.stderr)

# ------------------------------------------------------------------ QS10 chi legge senza mostrare
fake.answer(legacy(34.0, 5.0))
if CACHE.is_file():
    age_cache(UNO, 10 ** 4)
qjson()   # il relay: la lettura del server nella cache
n0 = len(fake.reqs)
READERS = r'''
import importlib.util, json, sys, time
def load(n):
    spec = importlib.util.spec_from_file_location(n.replace("-", "_"), sys.argv[1] + "/" + n + ".py"); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m
g = load("cm-guard"); a = load("cm-avvisi")
print(json.dumps({"top": g.top_pct("uno"), "week": list(g.week_of("uno")), "of": list(g.quota_of("uno")), "lines": a.quota_lines(time.time())[0]}))
'''


def readers(cfg):
    r = subprocess.run([sys.executable, "-c", READERS, str(T.SCRIPTS)], capture_output=True, text=True, env=env(cfg), timeout=60)
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"_err": (r.stdout + r.stderr)[-300:]}


o = readers(cfg_on)
T.check("QS10 the guard reads the server's reading from the cache (top 34, week 5, not 89)",
        o.get("top") == 34.0 and o.get("week") == [5.0, R7] and (o.get("of") or [None])[0] == 34.0, json.dumps(o)[:300])
T.check("QS10 the morning notices say the server's week", any("uno" in x and "5%" in x for x in o.get("lines") or []), json.dumps(o)[:300])


def warn(cfg):
    return subprocess.run([sys.executable, str(T.SCRIPTS / "cm-sessions.py"), "--quota-warn", "uno"], capture_output=True, text=True, env=env(cfg), timeout=60)


r_on, r_off = warn(cfg_on), warn(cfg_off)
T.check("QS10 the launch warning: none with the server's 5%, the statusline's 89% still warns when off",
        "89" not in r_on.stdout and r_on.returncode == 0 and "89" in r_off.stdout, r_on.stdout + r_on.stderr + " | " + r_off.stdout)
T.check("QS10 those readers make no request", len(fake.reqs) == n0, f"{len(fake.reqs) - n0}")
o = readers(cfg_off)
T.check("QS10 off: the guard reads the statusline as before", o.get("top") == 89.0, json.dumps(o)[:300])
if CACHE.is_file():
    age_cache(UNO, (U.FRESH_S if U else 900) + 1)
o = readers(cfg_on)
T.check("QS10 a cache older than FRESH_S: the guard goes back to the statusline", o.get("top") == 89.0 and len(fake.reqs) == n0, json.dumps(o)[:300])

# ------------------------------------------------------------------ QS11 il token non esce
outs = (CACHE.read_text() if CACHE.is_file() else "") + quota(cfg_on, "--json", "--no-screen").stdout + quota(cfg_on).stdout
T.check("QS11 the token is not in the cache, the JSON or the table", CACHE.is_file() and TOK_UNO not in outs and TOK_DUE not in outs and "sk-ant" not in outs)

# ------------------------------------------------------------------ QS12 l'aiutante di Windows
ps1 = (T.ROOT / "supervisor" / "remote" / "cm-remote.ps1").read_text(encoding="utf-8")
start = ps1.find("function Cmd-Usage")
body = ps1[start:ps1.find("\n}\n", start)] if start >= 0 else ""
st = ps1[ps1.find("function Cmd-Status"):ps1.find("\n}\n", ps1.find("function Cmd-Status"))]
T.check("QS12 the Windows helper: its own `usage` verb, TLS 1.2, no redirect, the token only in the header to api.anthropic.com",
        "'usage' { Cmd-Usage }" in ps1 and "Tls12" in body and "-MaximumRedirection 0" in body
        and "https://api.anthropic.com/api/oauth/usage" in body and "('Bearer ' + $tok)" in body and body.count("$tok") <= 6
        and "accessToken" not in st and ".credentials.json" not in st and all(ord(c) < 128 for c in ps1), body[:300])

fake.srv.shutdown()
other.srv.shutdown()
T.rm(tmp)
T.finish()
