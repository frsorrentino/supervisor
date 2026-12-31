#!/usr/bin/env python3
"""Il relay non tiene in memoria una conversazione intera (31/12/2026, supervisor-relay-memoria-29-12).

Misurato il 29/12 sullo Yoga: picco 2,8 GB. La ricerca, all'avvio, leggeva ogni conversazione in un colpo solo e poi la divideva in
righe: il doppio del file, e la piu' grande era di 1,3 GB. Qui una conversazione finta da 300 MB (righe con immagini, come
quelle vere) e altre dieci piccole, ognuna in un processo a parte che dice il suo picco.

RM1 un giro completo del relay (stato e chat di dieci sessioni, su un bus finto), l'indicizzazione della ricerca, la pagina della
    chat dal fondo e dall'inizio, un file chiesto, la cronologia e il conto dei token: il picco resta sotto 400 MB
RM2 le voci sono quelle di prima: stessa lettura del file intero, da un punto a meta', fino a un limite, con una riga a meta'
RM3 la fine dell'ultima riga intera: anche con una riga piu' lunga del pezzo che si legge, e senza nessun a capo
RM4 la pillola delle modifiche, i deploy e i token di oggi: letti a pezzi, mentre il file cresce, danno lo stesso conto di una lettura sola
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

BIG_MB, CAP_MB = 300, 400


def load(name, scripts=T.SCRIPTS):
    sp = importlib.util.spec_from_file_location(name.replace("-", "_") + "_rm", Path(scripts) / f"{name}.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def peak_mb():
    """Il picco vero del processo (VmHWM); fuori da Linux quello di getrusage."""
    try:
        return next(int(x.split()[1]) for x in open("/proc/self/status") if x.startswith("VmHWM")) // 1024
    except (OSError, StopIteration):
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // (1024 if sys.platform != "darwin" else 1024 * 1024)


def child(tmp):
    """Il giro: dentro un processo suo, cosi' il picco e' del relay e non della prova."""
    RL = load("cm-relay", os.environ.get("RM_SCRIPTS") or T.SCRIPTS)
    big = next((tmp / "home" / ".claude" / "projects").glob("*/S-0.jsonl"))
    db = {}

    def bus(method, path, obj=None, query=None, timeout=20):
        if method == "PATCH":
            db.setdefault(path, {}).update(obj)
        elif method == "PUT":
            db[path] = obj
        return db.get(path) if method == "GET" else None
    RL.rtdb = bus
    RL.log = lambda *a, **k: None
    RL.C.save_key(str(tmp / "relay"), bytes(range(32)))
    rows = [{"name": f"campo-{i}", "tmux": f"campo-{i}", "session_id": f"S-{i}", "status": "idle", "account": "p", "cwd": str(tmp / "home" / "ws" / "campo"), "kind": "tmux"} for i in range(11)]
    RL.core.transcript_of = lambda r: str(big.with_name(f"{r['session_id']}.jsonl")) if r and r.get("session_id") else None
    RL._json_cmd = lambda *a, **k: rows if a and a[0] == "sessions" else None
    steps = {"start": peak_mb()}

    def step(name, fn):
        got = fn()
        steps[name] = peak_mb()
        return got
    step("search", RL.search_warm)
    step("state", lambda: RL.push_tails(rows, {"sessions": [{"name": r["name"], "id": r["session_id"], "state": "idle"} for r in rows]}, time.time()))
    step("pill", lambda: RL.pill_from_passages(rows[0]))
    step("deploy", lambda: RL.transcript_deploys(str(big), 0, {}))
    toks = step("tokens", lambda: RL.usage_today(rows, time.time()))
    ok1, page = step("chat", lambda: RL.transcript_page("campo-0", "campo-0", "30"))
    first = json.loads(big.open("rb").readline())["uuid"]
    ok2, page2 = step("chat from the start", lambda: RL.transcript_page("campo-0", "campo-0", f"30:around={first}.0"))
    lines = step("timeline", lambda: RL._load_tl().transcript_events(str(big), 0))
    file_ = step("file", lambda: RL.file_open({"id": "c1", "op": "file"}, "campo-0", "campo-0", str(tmp / "non-elencato.png")))
    print(json.dumps({"steps": steps, "chat": [ok1, len(json.loads(page)["entries"]) if ok1 else page], "start": [ok2, page2[:200]], "file": file_[0], "tokens": sum(x["tokens"] for x in toks), "timeline": len(lines),
                      "tails": len(db.get("tail") or {})}))


if len(sys.argv) > 2 and sys.argv[1] == "--child":
    child(Path(sys.argv[2]))
    sys.exit(0)

tmp = Path(T.tmpdir())
home = tmp / "home"
CWD = str(home / "ws" / "campo")
pr = home / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", CWD)
pr.mkdir(parents=True)
(home / "ws" / "campo").mkdir(parents=True)
(tmp / "relay").mkdir()
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(tmp / "state"), "workspace": {"root": str(home / "ws")}, "accounts": {"p": {"config_dir": str(home / ".claude")}},
                           "default_account": "p", "relay": {"enabled": True, "dir": str(tmp / "relay"), "firebase_url": "https://finto-default-rtdb.example"}}))
for v in ("TMUX", "TMUX_PANE", "CLAUDECODE"):
    os.environ.pop(v, None)
os.environ.update({"CC_SUPERVISOR_CONFIG": str(cfg), "HOME": str(home), "CM_HOME": str(home), "CM_RELAY_NO_PUSH": "1"})
stamp = lambda i: time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - 5000 + i))  # noqa: E731


def rows_of(k, image=b""):
    """Un turno: la persona, un file scritto, il suo risultato (con un'immagine), un deploy, il testo di Claude."""
    img = image.decode()
    u = f"{k:06d}"
    return [{"type": "user", "uuid": f"u{u}", "timestamp": stamp(k), "cwd": CWD, "message": {"role": "user", "content": f"Aggiungi la voce {k}, perché serve"}},
            {"type": "assistant", "uuid": f"w{u}", "timestamp": stamp(k), "cwd": CWD, "message": {"id": f"m{u}", "usage": {"input_tokens": 5, "output_tokens": 7}, "content": [
                {"type": "tool_use", "id": f"tw{u}", "name": "Edit", "input": {"file_path": f"{CWD}/a{k % 7}.txt", "old_string": "x", "new_string": "y"}},
                {"type": "tool_use", "id": f"td{u}", "name": "Bash", "input": {"command": "firebase deploy --only hosting"}}]}},
            {"type": "user", "uuid": f"r{u}", "timestamp": stamp(k), "cwd": CWD, "message": {"content": [{"type": "tool_result", "tool_use_id": f"tw{u}", "content": [{"type": "text", "text": "ok"}, {"type": "image", "source": {"data": img}}]}]},
             "toolUseResult": {"filePath": f"{CWD}/a{k % 7}.txt", "structuredPatch": [{"oldStart": 1, "oldLines": 1, "newStart": 1, "newLines": 1, "lines": ["-x", "+y"]}]}},
            {"type": "user", "uuid": f"e{u}", "timestamp": stamp(k), "cwd": CWD, "message": {"content": [{"type": "tool_result", "tool_use_id": f"td{u}", "content": "Deploy complete!\nHosting URL: https://campo.example"}]}},
            {"type": "assistant", "uuid": f"a{u}", "timestamp": stamp(k), "cwd": CWD, "message": {"id": f"n{u}", "content": [{"type": "text", "text": f"Voce {k} aggiunta."}]}}]


line = lambda r: json.dumps(r, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"  # noqa: E731
blob = b"A" * (1024 * 1024)
with open(pr / "S-0.jsonl", "wb") as f:
    k = 0
    while f.tell() < BIG_MB * 1024 * 1024:
        f.writelines(line(r) for r in rows_of(k, blob))
        k += 1
for i in range(1, 11):
    (pr / f"S-{i}.jsonl").write_bytes(b"".join(line(r) for j in range(20) for r in rows_of(j)))

# ------------------------------------------------------------------ RM1
r = subprocess.run([sys.executable, "-W", "ignore", __file__, "--child", str(tmp)], capture_output=True, text=True, timeout=600)
try:
    got = json.loads(r.stdout.strip().splitlines()[-1])
except (ValueError, IndexError):
    got = {}
T.check(f"RM1 the whole round works: chat of eleven sessions, a page from the end and one from the start of a {BIG_MB} MB conversation",
        got.get("chat") == [True, 30] and got.get("start", [False])[0] is True and "Aggiungi la voce 0" in got["start"][1] and got.get("tails") == 11 and got.get("timeline", 0) >= BIG_MB - 5, f"{got} {r.stderr[-1500:]}")
T.check(f"RM1 and its peak stays under {CAP_MB} MB", 0 < max(got.get("steps", {"": 10 ** 6}).values()) < CAP_MB, str(got.get("steps")))

# ------------------------------------------------------------------ RM2-RM4
RL = load("cm-relay")
core = RL.core
small = tmp / "small.jsonl"
body = b"".join(line(x) for j in range(12) for x in rows_of(j, b"B" * 300))
half = line(rows_of(99)[0])[:-20]
small.write_bytes(body + half)


def whole(path, offset=0, limit=None):
    """Le righe come si leggevano prima: il file in un colpo solo."""
    data = Path(path).read_bytes()[offset:limit]
    out = data.split(b"\n")
    return out[1:] if offset else out


cuts = [(0, None), (0, len(body)), (1, None), (len(body) // 2, None), (len(body) // 3, 2 * len(body) // 3), (len(body) - 1, len(body)), (len(body), None), (0, 10), (500, 400)]
T.check("RM2 the lines are the ones of a read of the whole file, for every start and limit", all([x for x in core.lines_of(small, a, b) if x] == [x for x in whole(small, a, b) if x] for a, b in cuts),
        str([(a, b, len(list(core.lines_of(small, a, b))), len(whole(small, a, b))) for a, b in cuts]))
e = core.transcript_entries(small)
T.check("RM2 the chat of a file with a half line at the end; a folder or a missing file: nothing", len(e) == 48 and e[0]["text"] == "Aggiungi la voce 0, perché serve" and e[-1]["text"] == "Voce 11 aggiunta."
        and core.transcript_entries(tmp) == [] == core.transcript_entries(tmp / "manca"), f"{len(e)} {e[-1:]}")
long_ = tmp / "long.txt"
long_.write_bytes(b"uno\n" + b"x" * (3 * 1024 * 1024))
T.check("RM3 the end of the last whole line: with a longer half line after it, after a start, with no newline at all",
        [core.line_end(long_, 0, long_.stat().st_size), core.line_end(long_, 4, long_.stat().st_size), core.line_end(small, 0, small.stat().st_size), core.line_end(small, 0, 5)] == [4, 4, len(body), 0], "")
RL.core.transcript_of = lambda r: str(small)
grow, memo, scan, seen = len(body), None, {}, []
for n in (len(body) // 4, len(body) // 4 + 37, len(body) // 2, len(body)):
    small.write_bytes(body[:n])
    pill, memo = RL.pill_from_passages({}, memo)
    seen = RL.transcript_deploys(str(small), 0, scan)
one, _ = RL.pill_from_passages({})
T.check("RM4 the pill and the deploys read while the file grows: the same count as one read", one == {"files": 7, "added": 12, "removed": 12} and pill["files"] == 7 and memo["end"] == len(body)
        and len(seen) == 12 == len(RL.transcript_deploys(str(small), 0, {})) and scan["offset"] == len(body), f"{one} {pill} {len(seen)} {scan.get('offset')}")

for p in pr.glob("*.jsonl"):
    p.unlink()
now, day = time.time(), pr / "S-T.jsonl"
turns = [line(dict(x, timestamp=time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(now)))) for j in range(12) for x in rows_of(j)]
tot, _ = [], (tmp / "relay" / "usage-today.json").unlink(missing_ok=True)
for n in (13, 14, 60):
    day.write_bytes(b"".join(turns[:n]) + turns[n % 60][:25])   # l'ultima riga e' a meta'
    c = tmp / "relay" / "usage-today.json"
    if c.exists():
        c.write_text(json.dumps(dict(json.loads(c.read_text()), at=0)))
    tot.append(sum(x["tokens"] for x in RL.usage_today([], now)))
T.check("RM4 the tokens of today read while the file grows, with a half line at the end: every message once", tot == [36, 36, 144], str(tot))

T.rm(str(tmp))
T.finish()
