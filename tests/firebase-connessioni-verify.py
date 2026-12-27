#!/usr/bin/env python3
"""Le connessioni a Firebase si riusano (27/12/2026, supervisor-firebase-sotto-10gb-27-12).

Una connessione nuova per chiamata faceva scendere da Firebase circa 5 KB di certificati ogni volta: 100-145 MB al giorno su
10 GB al mese. Un server HTTP vero, locale, conta le connessioni che riceve.

FC1 venti chiamate di fila, letture e scritture: una connessione sola, risposte giuste (col codice di prima: venti)
FC2 il server ha chiuso la connessione ferma: la chiamata riesce lo stesso, su una nuova
FC3 un errore HTTP resta HTTPError col suo codice e il suo corpo, e non rompe la chiamata dopo; senza rete resta URLError
FC4 una connessione ferma da piu' di HTTP_IDLE_S non si riusa
FC5 chiamate insieme da piu' thread: ognuna riceve la sua risposta, e le connessioni tenute non passano il tetto
FC6 dietro un proxy resta la strada di prima (urlopen)
"""
import importlib.util
import json
import os
import sys
import threading
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(tmp / "state"), "workspace": {"root": str(tmp)},
                           "accounts": {"p": {"config_dir": str(tmp / ".claude")}}, "relay": {"enabled": True, "dir": str(tmp / "relay")}}))
os.environ.update(CC_SUPERVISOR_CONFIG=str(cfg), CM_HOME=str(tmp))
for k in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
    os.environ.pop(k, None)
sp = importlib.util.spec_from_file_location("cm_relay", T.SCRIPTS / "cm-relay.py")
RL = importlib.util.module_from_spec(sp)
sp.loader.exec_module(RL)

conns, seen, socks, drop = [], [], [], {"after": False}


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self):
        super().setup()
        conns.append(self.client_address)
        socks.append(self.connection)

    def log_message(self, *a):
        pass

    def _go(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        path = self.path.split("?")[0]
        seen.append((self.command, path, body))
        code = 401 if path == "/no.json" else 200
        out = json.dumps({"path": path, "body": body}).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)
        if drop["after"]:   # chiude senza dirlo, come Firebase con una connessione ferma
            drop["after"] = False
            self.close_connection = True

    do_GET = do_PUT = do_PATCH = do_DELETE = _go


srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
srv.daemon_threads = True
threading.Thread(target=srv.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{srv.server_port}"
RL.token, RL.base_url, RL.guest_path = (lambda: "t"), (lambda: url), (lambda p: p)

got = [RL.rtdb("PUT", f"a/{i}", {"n": i}) if i % 2 else RL.rtdb("GET", f"a/{i}") for i in range(20)]
T.check("FC1 twenty calls in a row use one connection, each with its own answer",
        len(conns) == 1 and [g["path"] for g in got] == [f"/a/{i}.json" for i in range(20)] and json.loads(got[3]["body"]) == {"n": 3}, f"connessioni {len(conns)}")

n = len(conns)
drop["after"] = True
RL.rtdb("GET", "b/1")
T.wait_until(lambda: False, 0.4)
r = RL.rtdb("PUT", "b/2", {"x": 1})
T.check("FC2 a connection the server closed while idle: the call goes through on a new one", r["path"] == "/b/2.json" and len(conns) == n + 1
        and sum(1 for s in seen if s[1] == "/b/2.json") == 1, f"connessioni {len(conns) - n}")

n = len(conns)
try:
    RL.rtdb("GET", "no"); err = None
except urllib.error.HTTPError as e:
    err = (e.code, json.loads(e.read())["path"])
after = RL.rtdb("GET", "c/1")
base, RL.base_url = RL.base_url, (lambda: "http://127.0.0.1:1")
try:
    RL.rtdb("GET", "x"); net = None
except urllib.error.HTTPError:
    net = "HTTPError"
except urllib.error.URLError:
    net = "URLError"
RL.base_url = base
T.check("FC3 an HTTP error keeps its code and body and does not spoil the next call; no network is still URLError",
        err == (401, "/no.json") and after["path"] == "/c/1.json" and len(conns) == n and net == "URLError", str((err, after, net)))

idle = getattr(RL, "HTTP_IDLE_S", None)
RL.HTTP_IDLE_S = -1
RL.rtdb("GET", "d/1")
RL.HTTP_IDLE_S = idle
T.check("FC4 a connection idle for longer than HTTP_IDLE_S is not used again", idle and len(conns) == n + 1, f"{idle} {len(conns) - n}")

bad = []


def many(t):
    for i in range(25):
        g = RL.rtdb("PUT", f"t{t}/{i}", {"t": t, "i": i})
        if g["path"] != f"/t{t}/{i}.json" or json.loads(g["body"]) != {"t": t, "i": i}:
            bad.append((t, i, g))


n = len(conns)
ts = [threading.Thread(target=many, args=(t,)) for t in range(10)]
[t.start() for t in ts]
[t.join() for t in ts]
T.check("FC5 calls from ten threads at once: each gets its own answer, few connections, no more than HTTP_POOL_MAX kept",
        not bad and len(conns) - n < 125 and len(getattr(RL, "_HTTP_POOL", [0] * 99)) <= getattr(RL, "HTTP_POOL_MAX", 0), f"{bad[:2]} connessioni {len(conns) - n}")

used = []


class _R:
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self): return b'"proxy"'


uo, RL.urllib.request.urlopen = RL.urllib.request.urlopen, lambda *a, **k: (used.append(1), _R())[1]
os.environ["http_proxy"] = "http://127.0.0.1:9"
os.environ["no_proxy"] = ""
try:
    p = RL.rtdb("GET", "e/1")
finally:
    RL.urllib.request.urlopen = uo
    os.environ.pop("http_proxy"); os.environ.pop("no_proxy")
T.check("FC6 behind a proxy the call goes through urlopen, as before", p == "proxy" and used == [1], str((p, used)))
srv.shutdown()
T.finish()
