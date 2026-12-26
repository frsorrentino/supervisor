#!/usr/bin/env python3
"""Contratto 1.106 (02/11/2026, compito supervisor-risultati-02-11): i risultati consegnati dalle sessioni (SendUserFile)
per «Da guardare» dell'app. IX indice persistente (scansione incrementale, consegne fallite fuori, sopravvive alla
chiusura), GR stesso lavoro e versioni, ST /state.results, SN result_seen, NO result_note (alla sessione come prompt dal
telefono, in casella se e' chiusa), FI op file sui file dell'indice, VW op results, FX fixture."""
import importlib.util
import json
import os
import re
import time
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
home = tmp / "home"
conf = home / ".claude"
ws = tmp / "ws"
film = ws / "film"
site = ws / "sito"
for d in (conf / "projects", film / "out", site, tmp / "r"):
    d.mkdir(parents=True, exist_ok=True)
bin_ = tmp / "bin"
bin_.mkdir()
(bin_ / "ffprobe").write_text("#!/bin/sh\necho 40.0\n")   # la durata di ogni video: 40 s
(bin_ / "ffprobe").chmod(0o755)
cfg = tmp / "c.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(tmp / "s"), "default_account": "personal",
                           "accounts": {"personal": {"config_dir": str(conf), "tmux_prefix": "cm-"}},
                           "workspace": {"root": str(ws), "root_session_name": "master", "project_dirs": ["."]}, "relay": {"dir": str(tmp / "r")}}))
ENV = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "TMUX", "TMUX_PANE", "CLAUDE_CONFIG_DIR")}
ENV.update({"HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg), "CM_TASKS_DB": str(tmp / "t.db"),
            "PATH": f"{bin_}:{os.environ.get('PATH', '')}", "LANG": "it_IT.UTF-8"})
os.environ.clear()
os.environ.update(ENV)


def load(n):
    sp = importlib.util.spec_from_file_location(n.replace("-", "_"), T.SCRIPTS / f"{n}.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


RS = load("cm-results")
RL = load("cm-relay")
S = load("cm-relay-state")
RL._RS[0] = RS
now = time.time()


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(t))


def slug(p):
    return re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(p))


def tr_path(cwd, sid):
    d = conf / "projects" / slug(cwd)
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{sid}.jsonl"


def send(tid, t, cwd, files, caption=None, side=False):
    inp = {"files": files, "status": "normal"}
    if caption is not None:
        inp["caption"] = caption
    return {"type": "assistant", "timestamp": iso(t), "cwd": str(cwd), "isSidechain": side,
            "message": {"content": [{"type": "text", "text": "ecco"}, {"type": "tool_use", "id": tid, "name": "SendUserFile", "input": inp}]}}


def result(tid, t, err=False):
    return {"type": "user", "timestamp": iso(t), "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "is_error": err, "content": "x"}]}}


def put(path, rows, append=False):
    with open(path, "a" if append else "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    t = max(time.mktime(time.strptime(r["timestamp"][:19], "%Y-%m-%dT%H:%M:%S")) - time.timezone for r in rows) + 1
    os.utime(path, (t, t))   # l'ora finta dello scan: una trascrizione chiusa si guarda se toccata dall'ultimo giro


mp4 = film / "out" / "bozza-leggera.mp4"
mp4.write_bytes(b"\0" * 1000)
png, html = film / "out" / "home.png", film / "out" / "home.html"
png.write_bytes(b"\x89PNG" + b"\0" * 50)
html.write_text("<html></html>")
pdf = site / "griglia.pdf"
pdf.write_bytes(b"%PDF" + b"\0" * 20)
SID_F, SID_S = "aaaaaaaa-1111-2222-3333-444444444444", "bbbbbbbb-1111-2222-3333-444444444444"
TF, TS = tr_path(film, SID_F), tr_path(site, SID_S)
put(TF, [
    send("toolu_v7aaaaaaaaaaaa", now - 3000, film, [str(mp4)], "Film, versione 7: la prima con la musica"),
    result("toolu_v7aaaaaaaaaaaa", now - 2999),
    send("toolu_failaaaaaaaaaa", now - 2900, film, [str(film / "out" / "rotto.mp4")], "Film, versione 99"),
    result("toolu_failaaaaaaaaaa", now - 2899, err=True),
    send("toolu_sideaaaaaaaaaa", now - 2800, film, [str(png)], "da un subagente", side=True),
    {"type": "assistant", "timestamp": iso(now - 2700), "cwd": str(film), "message": {"content": [
        {"type": "tool_use", "id": "toolu_writeaaaaaaaaa", "name": "Write", "input": {"file_path": str(png), "content": "x"}}]}},
    send("toolu_mockaaaaaaaaaa", now - 2600, film, [str(png), str(html)], "Home ridotta: di giorno, con Altro aperto"),
    send("toolu_v8aaaaaaaaaaaa", now - 2000, film, ["out/bozza-leggera.mp4"], "Film, versione 8: come la 7, senza la linea ambra a 36,7 s. Guarda questa."),
])
put(TS, [send("toolu_pdfaaaaaaaaaaa", now - 1500, site, [str(pdf)], "Griglia art. 18: foglio di calcolo e PDF")])
LIVE = [{"tmux": "cm-film", "name": "cm-film", "cwd": str(film), "session_id": SID_F, "account": "personal", "status": "idle"}]

# ------------------------------------------------------------------ IX indice
n = RS.scan(LIVE, now)
idx = json.loads((tmp / "r" / "results.json").read_text())
items = idx["items"]
T.check("results IX1 every SendUserFile delivery of the live and the closed transcripts is indexed: a failed send, a subagent's and a Write are not",
        n == 4 and sorted(x["path"].rsplit("/", 1)[-1] for x in items.values()) == ["bozza-leggera.mp4", "bozza-leggera.mp4", "griglia.pdf", "home.png"],
        json.dumps([(x["path"], x["caption"]) for x in items.values()], ensure_ascii=False))
by = {x["caption"].split(":")[0]: x for x in items.values()}
v7, v8, mock, grid = by["Film, versione 7"], by["Film, versione 8"], by["Home ridotta"], by["Griglia art. 18"]
T.check("results IX2 a relative path becomes the session's absolute path (the same string the transcript op lists), with mime and size",
        v8["path"] == str(film / "out" / "bozza-leggera.mp4") and v8["mime"] == "video/mp4" and v8["size"] == 1000, json.dumps(v8)[:300])
T.check("results IX3 the live session's short name and tmux; a closed transcript takes its folder's name",
        (v8["session"], v8["tmux"], grid["session"]) == ("film", "cm-film", "sito"), str((v8["session"], v8["tmux"], grid["session"])))
again = RS.scan(LIVE, now + 40)
put(TF, [send("toolu_v9aaaaaaaaaaaa", now + 50, film, [str(mp4)], "Film, versione 9")], append=True)
half = json.dumps(send("toolu_halfaaaaaaaaaa", now + 51, film, [str(mp4)], "Film, versione 10"), ensure_ascii=False) + "\n"
with open(TF, "a") as f:
    f.write(half[:40])   # una riga a meta': la sessione la sta ancora scrivendo
n9 = RS.scan(LIVE, now + 80)
T.check("results IX4 incremental: a second scan finds nothing, the next one only the new complete line (a half-written line waits)",
        again == 0 and n9 == 1 and len(json.loads((tmp / "r" / "results.json").read_text())["items"]) == 5, f"{again} {n9}")
with open(TF, "a") as f:
    f.write(half[40:])
T.check("results IX4b the line finished later is read whole", RS.scan(LIVE, now + 100) == 1, "")
d = json.loads((tmp / "r" / "results.json").read_text())
d["files"] = {}
(tmp / "r" / "results.json").write_text(json.dumps(d))
T.check("results IX5 reading a transcript again from the start never duplicates a delivery", RS.scan(LIVE, now + 120) == 0, "")

# ------------------------------------------------------------------ GR stesso lavoro, versioni
g = RS.view()["groups"]
fg = next(x for x in g if x["title"] == "Film")
T.check("results GR1 «versione N» in the caption: same work by title, version from the caption, versions the highest",
        [i["version"] for i in fg["items"]] == [10, 9, 8, 7] and fg["versions"] == 10 and all(i["versions"] == 10 for i in fg["items"]), json.dumps(fg)[:400])
it8 = next(i for i in fg["items"] if i["version"] == 8)
T.check("results GR2 changed = the session's sentence after «versione N», only from N > 1",
        it8["changed"] == "come la 7, senza la linea ambra a 36,7 s. Guarda questa." and next(i for i in fg["items"] if i["version"] == 7)["changed"] == "la prima con la musica"
        and RS.caption_parts("Film, versione 1: la prima", "x")[1] == 1, str(it8["changed"]))
put(TF, [send("toolu_mock2aaaaaaaaa", now + 200, film, [str(png), str(html)], "Home con le categorie in alto")], append=True)
RS.scan(LIVE, now + 240)
hg = next(x for x in RS.view()["groups"] if x["title"] == "Home ridotta")
T.check("results GR3 no «versione»: the same file sent again is the next version of the same work, the work's title kept",
        [i["version"] for i in hg["items"]] == [2, 1] and hg["items"][0]["caption"] == "Home con le categorie in alto", json.dumps(hg)[:400])
T.check("results GR4 kind: a video, a mockup (an image with its html page: the image first, the page in files), a document",
        (fg["kind"], hg["kind"], grid["kind"]) == ("video", "mockup", "document") and hg["items"][0]["mime"] == "image/png"
        and [f["path"] for f in hg["items"][0]["files"]] == [str(html)], json.dumps(hg["items"][0])[:300])
T.check("results GR5 a video's duration (ffprobe), null for the rest; a title never cut at «art. 18»",
        it8["duration_s"] == 40.0 and hg["items"][0]["duration_s"] is None and grid["title"] == "Griglia art. 18", str((it8["duration_s"], grid["title"])))

# ------------------------------------------------------------------ ST /state.results
st = RS.summary()
KEYS = ["id", "session", "title", "kind", "mime", "path", "size", "at", "duration_s", "version", "versions", "changed", "seen_at"]
T.check("results ST1 /state.results = {n_unseen, items}: only the latest version of each unseen work, newest first, with the contract's keys",
        list(st) == ["n_unseen", "items"] and st["n_unseen"] == 3 and [(x["title"], x["version"]) for x in st["items"]] == [("Home ridotta", 2), ("Film", 10), ("Griglia art. 18", 1)]
        and all(list(x) == KEYS for x in st["items"]), json.dumps(st, ensure_ascii=False)[:500])
for i in range(12):
    p = site / f"pagina-{i}.pdf"
    p.write_bytes(b"%PDF")
    put(TS, [send(f"toolu_many{i:02d}aaaaaaaa", now + 300 + i, site, [str(p)], f"Pagina {i}")], append=True)
RS.scan(LIVE, now + 400)
st = RS.summary()
T.check("results ST2 at most 10 items, n_unseen counts them all", len(st["items"]) == 10 and st["n_unseen"] == 15, str(st["n_unseen"]))
bs = S.build_state({"results": st}, int(now), fit=False)
big = S.build_state({"results": st, "projects": [{"path": f"/p/{i}", "name": f"progetto-{i:03d}-" + "x" * 60, "account": "a", "last_used": i} for i in range(200)]}, int(now))
T.check("results ST3 build_state carries it as given, fit_state never cuts it; absent with an empty index",
        bs.get("results") == st and big.get("results") == st and "results" not in S.build_state({}, int(now), fit=False), "")

# ------------------------------------------------------------------ SN result_seen
RL.push_async = lambda *a, **k: None
RL._json_cmd = lambda *a, **k: []
ok, t = RL.execute({"id": "c1", "op": "result_seen", "arg": v8["id"], "device": "phone"})[:2]
fg = next(x for x in RS.view()["groups"] if x["title"] == "Film")
seen_v = {i["version"]: i["seen_at"] for i in fg["items"]}
T.check("results SN1 seen on version 8 counts for 7 too, not for 9 and 10: the work stays in /state with its version 10",
        ok and seen_v[8] and seen_v[7] and seen_v[9] is None and seen_v[10] is None and fg["unseen"] is True and RS.summary()["n_unseen"] == 15, t + str(seen_v))
ok, t = RL.execute({"id": "c2", "op": "result_seen", "arg": fg["items"][0]["id"], "device": "phone"})[:2]
T.check("results SN2 seen on the latest version: the work leaves /state.results, n_unseen down by one",
        ok and RS.summary()["n_unseen"] == 14 and next(x for x in RS.view()["groups"] if x["title"] == "Film")["unseen"] is False, t)
ok, t = RL.execute({"id": "c3", "op": "result_seen", "arg": "nope", "device": "phone"})[:2]
T.check("results SN3 an unknown id is refused", not ok, t)
TF.unlink()
T.check("results SN4 the index outlives the transcript: deliveries, seen and versions stay when the session's file is gone",
        RS.scan([], now + 500) == 0 and next(x for x in RS.view()["groups"] if x["title"] == "Film")["versions"] == 10
        and RS.summary()["n_unseen"] == 14, "")

# ------------------------------------------------------------------ NO result_note
TALKS = []
RL.relay_talk = lambda name, text, *o: (TALKS.append((name, text, o)), (0, "consegnato"))[1]
ok, t = RL.execute({"id": "c4", "op": "result_note", "arg": v8["id"], "text": "la linea c'è ancora", "pos_s": 36.7, "device": "phone"})[:2]
name, text, opts = TALKS[-1] if TALKS else ("", "", ())
T.check("results NO1 the note reaches the session through the relay's talk (origin relay), with the phone's prefix, title, version of versions, the second and the file",
        ok and name == "cm-film" and text.startswith(RL.prefix_for({"device": "phone"}, "cm-film"))
        and f"«Film», versione 8 di 10 a 36,7 s ({mp4}): la linea c'è ancora" in text and "--no-wait" in opts, text)
notes = next(i for i in next(x for x in RS.view()["groups"] if x["title"] == "Film")["items"] if i["version"] == 8)["notes"]
T.check("results NO2 saved in the result's notes {at, text, pos_s}", len(notes) == 1 and list(notes[0]) == ["at", "text", "pos_s"]
        and notes[0]["text"] == "la linea c'è ancora" and notes[0]["pos_s"] == 36.7, str(notes))
RL.relay_talk = lambda name, text, *o: (TALKS.append((name, text, o)), (0, "salvato nella casella: supervisor talk --status ab12"))[1]
ok, t = RL.execute({"id": "c5", "op": "result_note", "arg": grid["id"], "text": "manca la colonna", "device": "phone"})[:2]
T.check("results NO3 a closed session: the note stays in its inbox, the answer says so, saved without a second",
        ok and "casella" in t and TALKS[-1][0] == "sito" and " a " not in TALKS[-1][1].split("(")[0].split("versione")[1]
        and RS.get(grid["id"])[0]["notes"][-1]["pos_s"] is None, t + " | " + TALKS[-1][1])
nt = len(TALKS)
bad = [RL.execute({"id": "c6", "op": "result_note", "arg": v8["id"], "text": "  ", "device": "phone"})[:2],
       RL.execute({"id": "c7", "op": "result_note", "arg": v8["id"], "text": "x", "pos_s": 41.5, "device": "phone"})[:2],
       RL.execute({"id": "c8", "op": "result_note", "arg": v8["id"], "text": "x", "pos_s": True, "device": "phone"})[:2],
       RL.execute({"id": "c9", "op": "result_note", "arg": "nope", "text": "x", "device": "phone"})[:2],
       RL.execute({"id": "ca", "op": "result_note", "arg": v8["id"], "text": "x" * 2001, "device": "phone"})[:2]]
T.check("results NO4 refused, nothing sent: empty text, a second past the video's end, a boolean second, an unknown id, over 2000 characters",
        all(not ok for ok, _ in bad) and len(TALKS) == nt, str(bad))
RL.relay_talk = lambda name, text, *o: (1, "talk failed: no such session")
ok, t = RL.execute({"id": "cb", "op": "result_note", "arg": v8["id"], "text": "non parte", "device": "phone"})[:2]
T.check("results NO5 talk fails: refused and not saved", not ok and all(n["text"] != "non parte" for n in RS.get(v8["id"])[0]["notes"]), t)

# ------------------------------------------------------------------ FI op file
ok, t = RL.execute({"id": "fileA", "op": "file", "session": "film", "arg": str(mp4), "_local": True})[:2]
loc = tmp / "r" / "local" / "file" / "fileA.json"
T.check("results FI1 op file serves a result's file from the index with the session closed (its transcript gone)",
        ok and loc.exists() and json.loads(loc.read_text())["path"] == str(mp4), t)
ok, t = RL.execute({"id": "fileB", "op": "file", "session": "film", "arg": str(html), "_local": True})[:2]
T.check("results FI2 the other files of a delivery too (the mockup's page)", ok, t)
other = film / "out" / "segreto.txt"
other.write_text("x")
ok, t = RL.execute({"id": "fileC", "op": "file", "session": "film", "arg": str(other), "_local": True})[:2]
T.check("results FI3 a path outside the index and the transcripts stays refused", not ok and not (tmp / "r" / "local" / "file" / "fileC.json").exists(), t)

# ------------------------------------------------------------------ VW op results
ok, t = RL.execute({"id": "v1", "op": "results"})[:2]
v = json.loads(t) if ok else {}
fg = next((x for x in v.get("groups", []) if x["title"] == "Film"), {})
T.check("results VW1 op results: {groups, n_unseen, more}; a group {title, project, session, kind, at, versions, unseen, items}, newest work first",
        ok and list(v) == ["groups", "n_unseen", "more"] and list(fg) == ["title", "project", "session", "kind", "at", "versions", "unseen", "items"]
        and fg["project"] == "film" and v["groups"][0]["at"] >= v["groups"][-1]["at"] and "results" in RL.PASSIVE_OPS, t[:300])
T.check("results VW2 every version with its notes, files and replaced; the state's keys first",
        list(fg["items"][0])[:13] == KEYS and list(fg["items"][0])[13:] == ["caption", "files", "notes", "replaced"]
        and next(i for i in fg["items"] if i["version"] == 8)["notes"][0]["pos_s"] == 36.7, json.dumps(fg["items"][0])[:300])
mp4.write_bytes(b"\0" * 2000)   # la sessione ha riscritto lo stesso file per la versione dopo
fg = next(x for x in RS.view()["groups"] if x["title"] == "Film")
T.check("results VW3 replaced: the file on disk is no longer the delivered one", all(i["replaced"] is True for i in fg["items"])
        and next(x for x in RS.view()["groups"] if x["title"] == "Griglia art. 18")["items"][0]["replaced"] is False, "")
# 26/12/2026 (supervisor-results-non-visti-26-12, chiesto da supervisor-app): un non visto vecchio usciva dal taglio e, oltre i
# dieci di /state, non si raggiungeva da nessuna parte, mentre n_unseen lo contava
_read, IDX = RS._read, RS._read()


def many(n_seen, n_unseen):
    """n_unseen lavori non visti, tutti piu' vecchi degli n_seen gia' visti."""
    base = next(iter(IDX["items"].values()))
    return {"items": {f"m{k}": dict(base, id=f"m{k}", key=f"k{k}", title=f"M{k}", version=1, notes=[], files=[], at=1000 + k,
                                    seen_at=None if k < n_unseen else 5000) for k in range(n_seen + n_unseen)}}


def cut(n_seen, n_unseen, size):
    RS._read = lambda: many(n_seen, n_unseen)
    try:
        v = RS.view(max_bytes=size)
    finally:
        RS._read = _read
    return v, [int(g["title"][1:]) for g in v["groups"]], len(json.dumps(v, ensure_ascii=False).encode())


v5, k5, b5 = cut(60, 15, 15000)
T.check("results VW5 over the page the works already seen leave first, from the oldest: every unseen one stays, older as it is; still newest first",
        v5["more"] is True and v5["n_unseen"] == 15 and set(range(15)) <= set(k5) and 15 < len(k5) < 75 and b5 <= 15000
        and k5 == sorted(k5, reverse=True) and [k for k in k5 if k >= 15] == list(range(74, 74 - (len(k5) - 15), -1)), str((k5, b5)))
v6, k6, b6 = cut(5, 60, 15000)
T.check("results VW6 the unseen ones alone over the page: no seen work left, the oldest unseen leave",
        v6["more"] is True and v6["n_unseen"] == 60 and k6 and k6 == list(range(59, 59 - len(k6), -1)) and b6 <= 15000, str((k6, b6)))
small = RS.view(max_bytes=1500)
T.check("results VW4 over the page the oldest works leave first, more = true", small["more"] is True and small["groups"]
        and small["groups"][0]["at"] == RS.view()["groups"][0]["at"] and len(json.dumps(small).encode()) <= 1500, str(len(small["groups"])))

# ------------------------------------------------------------------ IX nascita dell'indice
(tmp / "r" / "results.json").unlink()
T3 = tr_path(site, "cccccccc-1111-2222-3333-444444444444")
put(T3, [send("toolu_oldaaaaaaaaaaa", now - 30 * 3600, site, [str(pdf)], "Ieri"), send("toolu_veryoldaaaaaa", now - 60 * 3600, site, [str(pdf)], "Tre giorni fa"),
         send("toolu_newaaaaaaaaaaa", now - 600, site, [str(pdf)], "Adesso")])
RS.scan([], now)
caps = {x["caption"]: x["seen_at"] for x in json.loads((tmp / "r" / "results.json").read_text())["items"].values()}
T.check("results IX6 a new index looks back 48 hours; what came more than a day before its birth is born seen",
        "Tre giorni fa" not in caps and caps.get("Ieri") and caps.get("Adesso") is None, str(caps))

# ------------------------------------------------------------------ FX fixture
F = {f: json.loads((T.ROOT / f"tests/fixtures/relay/{f}.json").read_text()) for f in ("state-1-question", "state-2-idle", "state-3-stale")}
fr = F["state-3-stale"].get("results") or {}
T.check("results FX1 state-3 carries results with the code's keys, and every state's ops have the three result ops, last before max_sessions_set (1.145)",
        list(fr) == ["n_unseen", "items"] and fr["items"] and all(list(x) == KEYS for x in fr["items"])
        and all(x["ops"][-7:-4] == ["results", "result_seen", "result_note"] for x in F.values()), json.dumps(fr)[:300])
cs = json.loads((T.ROOT / "tests/fixtures/relay/cmd-result-sample.json").read_text())
ops = {c["op"] for c in cs["cmd"]}
view_res = [json.loads(r["text"]) for r in cs["result"] if r["text"].startswith('{"groups"')]
T.check("results FX2 cmd-result-sample has the three ops and a results page with the code's keys",
        {"results", "result_seen", "result_note"} <= ops and view_res and list(view_res[0]) == ["groups", "n_unseen", "more"]
        and list(view_res[0]["groups"][0]) == list(fg) and list(view_res[0]["groups"][0]["items"][0]) == list(fg["items"][0]), "")

# ------------------------------------------------------------------ FB visto da feedback, versione nuova dopo una correzione
# (supervisor-verifica-feedback-10-11, 10/11/2026)
(tmp / "r" / "results.json").unlink()
legale, altro = ws / "legale", ws / "altro"
for d in (legale, altro):
    d.mkdir()
b = now + 5000
PHONE_PREFIX = json.loads((T.SCRIPTS.parent / "messages" / "it.json").read_text())["relay.prompt_prefix_phone"]


def doc(folder, name):
    f = folder / name
    f.write_text("testo " + name)
    return str(f)


def human(t, text, uid):
    return {"type": "user", "uuid": uid, "timestamp": iso(t), "origin": {"kind": "human"}, "message": {"role": "user", "content": text}}


def peer(t, body, uid):
    return {"type": "user", "uuid": uid, "timestamp": iso(t), "origin": {"kind": "peer", "body": body, "msg_id": uid},
            "message": {"role": "user", "content": f'<cross-session-message from="uds:/x" from-name="master">\n{body}\n</cross-session-message>'}}


def idx():
    return json.loads((tmp / "r" / "results.json").read_text())


def by_tool(tid):
    return next((x for x in idx()["items"].values() if x["tool_id"] == tid), {})


SID_L, SID_L2, SID_A, SID_R, SID_N = (f"{c * 8}-9999-2222-3333-444444444444" for c in "defgh")
TL_, TA, TR, TN = tr_path(legale, SID_L), tr_path(altro, SID_A), tr_path(altro / "..", SID_R), None
pec = doc(legale, "PEC-DIFENSORE-2026-11-05_solo-testo.txt")
pec2 = doc(legale, "PEC-DIFENSORE-2026-11-05_sintetica.txt")
nota = doc(legale, "nota-spese.txt")
put(TL_, [
    human(b - 1000, "prepara la pec per il difensore", "u-l0"),
    send("toolu_fbpec1aaaaaaaa", b - 900, legale, [pec], "PEC al difensore, solo testo"),
    send("toolu_fbnotaaaaaaaaa", b - 890, legale, [nota], "Nota spese"),
    human(b - 800, "troppo lunga, fammela sintetica", "u-l1"),
    send("toolu_fbpec2aaaaaaaa", b - 700, legale, [pec2], "Ecco la sintetica"),
])
a1, a2 = doc(altro, "relazione.txt"), doc(altro, "relazione_sintetica.txt")
put(TA, [
    human(b - 950, "scrivi la relazione", "u-a0"),
    send("toolu_fbrel1aaaaaaaa", b - 900, altro, [a1], "Relazione"),
    peer(b - 850, "Dalla master: come procede? rispondi quando puoi", "u-a1"),
    {"type": "user", "uuid": "u-a2", "timestamp": iso(b - 840), "isMeta": True, "message": {"role": "user", "content": "<system-reminder>ricorda il piano</system-reminder>"}},
    {"type": "user", "uuid": "u-a3", "timestamp": iso(b - 830), "origin": {"kind": "task_notification"},
     "message": {"role": "user", "content": "<task-notification><status>completed</status></task-notification>"}},
    send("toolu_fbrel2aaaaaaaa", b - 700, altro, [a2], "Relazione sintetica"),
])
RS.scan([], b)
x1, xn, x2, r1, r2 = (by_tool(t) for t in ("toolu_fbpec1aaaaaaaa", "toolu_fbnotaaaaaaaaa", "toolu_fbpec2aaaaaaaa", "toolu_fbrel1aaaaaaaa", "toolu_fbrel2aaaaaaaa"))
T.check("results FB1 a delivery followed by the person's message in that session is seen: seen_at = the message's time, seen_by feedback; "
        "the message before the delivery does not count",
        x1.get("seen_at") == int(b - 800) and x1.get("seen_by") == "feedback" and x1.get("feedback_at") == int(b - 800)
        and xn.get("seen_by") == "feedback" and x2.get("seen_at") is None and "seen_by" not in x2, f"{x1.get('seen_at')} {x1.get('seen_by')} {x2.get('seen_at')}")
T.check("results FB2 a message from another session, a reminder and a task notification are not the person: the delivery stays unseen",
        r1.get("seen_at") is None and r2.get("seen_at") is None and "feedback_at" not in r1, f"{r1.get('seen_at')} {r1.get('feedback_at')}")
T.check("results FB3 the new delivery after the correction takes the place of the first one although the file name differs "
        "(…_solo-testo.txt → …_sintetica.txt): same group, version 2, the work's title",
        x2.get("key") == x1.get("key") and x2.get("version") == 2 and x1.get("version") == 1 and x2.get("title") == x1.get("title")
        and xn.get("key") != x1.get("key"), f"{x1.get('key')} | {x2.get('key')} v{x2.get('version')} {x2.get('title')}")
T.check("results FB3 without the person's message in between the two files stay two works (relazione.txt, relazione_sintetica.txt)",
        r1.get("key") != r2.get("key") and r2.get("version") == 1, f"{r1.get('key')} | {r2.get('key')}")
st_fb = RS.summary()
mine = [i for i in st_fb["items"] if i["session"] in ("legale", "altro")]
T.check("results FB4 /state: only the last version of the corrected work (versions 2) and the two not commented; the keys of an item unchanged",
        sorted((i["path"].split("/")[-1], i["versions"]) for i in mine) == [("PEC-DIFENSORE-2026-11-05_sintetica.txt", 2), ("relazione.txt", 1), ("relazione_sintetica.txt", 1)]
        and all(list(i) == KEYS for i in mine), str([(i["path"].split("/")[-1], i["versions"]) for i in mine]))

# il messaggio arriva dopo, in byte nuovi; dal telefono (relay); e la sessione continuata in una trascrizione nuova
put(TA, [peer(b + 10, PHONE_PREFIX + " va bene la relazione, grazie", "u-a4")], append=True)
RS.scan([], b + 40)
r1b, r2b = by_tool("toolu_fbrel1aaaaaaaa"), by_tool("toolu_fbrel2aaaaaaaa")
T.check("results FB5 a message read in a later scan, sent from the phone through the relay, marks both deliveries of the session",
        r1b.get("seen_by") == "feedback" and r2b.get("seen_by") == "feedback" and r2b.get("seen_at") == int(b + 10), f"{r1b.get('seen_by')} {r2b.get('seen_at')}")
put(tr_path(legale, SID_L2), [dict(human(b + 50, "ok la sintetica, mandala", "u-l2"), cwd=str(legale))])   # cwd: come le righe vere
RS.scan([], b + 80)
x2b = by_tool("toolu_fbpec2aaaaaaaa")
T.check("results FB6 the session went on in a new transcript (after /clear): the person's message there marks the delivery of the one before",
        x2b.get("seen_by") == "feedback" and x2b.get("seen_at") == int(b + 50) and not [i for i in RS.summary()["items"] if i["session"] in ("legale", "altro")],
        f"{x2b.get('seen_by')} {x2b.get('seen_at')}")

# il tocco resta distinto, e un numero a due cifre o un nome diverso non legano
v40, v30, v2n = doc(altro, "taglio-40.txt"), doc(altro, "taglio-30.txt"), doc(altro, "taglio-30-2.txt")
put(TA, [send("toolu_fbt40aaaaaaaaa", b + 90, altro, [v40], "Taglio a 40"), human(b + 92, "prova a 30", "u-a5"),
         send("toolu_fbt30aaaaaaaaa", b + 94, altro, [v30], "Taglio a 30"), human(b + 96, "stringi ancora", "u-a6"),
         send("toolu_fbt32aaaaaaaaa", b + 98, altro, [v2n], "Taglio a 30, più stretto")], append=True)
RS.scan([], b + 120)
t40, t30, t32 = (by_tool(t) for t in ("toolu_fbt40aaaaaaaaa", "toolu_fbt30aaaaaaaaa", "toolu_fbt32aaaaaaaaa"))
ok_touch = RS.seen(t32["id"], b + 130)
T.check("results FB7 taglio-40 and taglio-30 are two works (a two-digit number is not a version); taglio-30-2 after a correction is version 2 of taglio-30; "
        "a touch is seen_by touch",
        t40.get("key") != t30.get("key") and t32.get("key") == t30.get("key") and t32.get("version") == 2 and ok_touch
        and by_tool("toolu_fbt32aaaaaaaaa").get("seen_by") == "touch" and by_tool("toolu_fbt30aaaaaaaaa").get("seen_by") == "feedback",
        f"{t40.get('key')} | {t30.get('key')} | {t32.get('key')} v{t32.get('version')} {by_tool('toolu_fbt32aaaaaaaaa').get('seen_by')}")
T.check("results FB7 the root of a name drops version suffixes only",
        RS._root("a/PEC_DIFENSORE_sintetica.txt") == RS._root("PEC_DIFENSORE.txt") == RS._root("PEC_DIFENSORE_2026-11-10_corretta_v2.docx")
        and RS._root("taglio-40.mp4") != RS._root("taglio-30.mp4") and RS._root("relazione (1).pdf") == RS._root("relazione-2.pdf"), RS._root("taglio-40.mp4"))

# un indice scritto con le regole di prima viene ripassato una volta
old = idx()
old.pop("rules", None)
for v in old["items"].values():
    for k in ("seen_by", "feedback_at"):
        v.pop(k, None)
    if v["session"] in ("legale", "altro"):
        v["seen_at"] = None
o2 = next(v for v in old["items"].values() if v["tool_id"] == "toolu_fbpec2aaaaaaaa")
o2.update(key=f"legale|{pec2}", version=1, title="Ecco la sintetica", title_key="ecco la sintetica")
(tmp / "r" / "results.json").write_text(json.dumps(old))
n_before = RS.summary()["n_unseen"]
RS.scan([], b + 160)
m1, m2, mr = by_tool("toolu_fbpec1aaaaaaaa"), by_tool("toolu_fbpec2aaaaaaaa"), by_tool("toolu_fbrel1aaaaaaaa")
n_after = RS.summary()["n_unseen"]
T.check("results FB8 an index of the old rules is gone over once, with no new byte to read: the commented deliveries are seen by feedback, "
        "the corrected file joins its work as version 2, rules is written",
        idx().get("rules") == RS.RULES and m1.get("seen_by") == "feedback" and m1.get("seen_at") == int(b - 800) and m2.get("key") == m1.get("key")
        and m2.get("version") == 2 and m2.get("title") == m1.get("title") and m2.get("seen_by") == "feedback" and mr.get("seen_by") == "feedback"
        and n_after < n_before, f"{idx().get('rules')} {m1.get('seen_by')} {m2.get('key')} v{m2.get('version')} {n_before}→{n_after}")
ix = idx()
ix["items"][m1["id"]]["seen_at"] = None
(tmp / "r" / "results.json").write_text(json.dumps(ix))
RS.scan([], b + 200)
T.check("results FB8 once only: with rules written the next scan does not read the whole transcripts again",
        by_tool("toolu_fbpec1aaaaaaaa").get("seen_at") is None, str(by_tool("toolu_fbpec1aaaaaaaa").get("seen_at")))

# FB8b (04/12/2026, sup-suite-yoga-04-12): la stessa ripassata con la cartella che elenca prima la trascrizione piu'
# recente, come ext4 sullo Yoga: il commento fra le due consegne vale lo stesso. Prima il messaggio di dopo /clear,
# elencato per primo, prendeva il posto del commento e la correzione restava un lavoro a se'.
import pathlib  # noqa: E402
old = idx()
old.pop("rules", None)
for v in old["items"].values():
    for k in ("seen_by", "feedback_at"):
        v.pop(k, None)
    if v["session"] in ("legale", "altro"):
        v["seen_at"] = None
o2 = next(v for v in old["items"].values() if v["tool_id"] == "toolu_fbpec2aaaaaaaa")
o2.update(key=f"legale|{pec2}", version=1, title="Ecco la sintetica", title_key="ecco la sintetica")
(tmp / "r" / "results.json").write_text(json.dumps(old))
glob0 = pathlib.Path.glob
pathlib.Path.glob = lambda self, pat, *a, **kw: (sorted(glob0(self, pat, *a, **kw), key=lambda f: -f.stat().st_mtime)
                                                 if pat == "*.jsonl" else glob0(self, pat, *a, **kw))
try:
    RS.scan([], b + 240)
finally:
    pathlib.Path.glob = glob0
m1, m2 = by_tool("toolu_fbpec1aaaaaaaa"), by_tool("toolu_fbpec2aaaaaaaa")
T.check("results FB8b newest transcript listed first: the comment between the deliveries still counts, the correction is version 2",
        m1.get("feedback_at") == int(b - 800) and m2.get("key") == m1.get("key") and m2.get("version") == 2,
        f"feedback_at-b={(m1.get('feedback_at') or b) - int(b)} {m2.get('key')} v{m2.get('version')}")
T.finish()
