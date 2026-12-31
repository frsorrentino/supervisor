#!/usr/bin/env python3
"""Le note della persona fra il PC e i suoi dispositivi (31/12/2026, supervisor-note-canale-31-12, contratto 1.198). Note inventate, in
una cartella provvisoria; Firebase finto.

NC1  senza relay.notes_dir: le tre op rifiutate e non offerte, niente nello stato; con la chiave offerte, e lo stato ha solo {cursor, count}
NC2  andata e ritorno: il file e' Markdown con l'intestazione della specifica; accenti, righe vuote e «---» nel testo tornano uguali
NC3  un'intestazione scritta da un altro programma: campi sconosciuti conservati, etichette una per riga, valori fra virgolette
NC4  due modifiche insieme: tutte e due, la seconda «Caldaia (dal Pixel)»; una nota senza titolo ne riceve uno, senza perdere righe
NC5  chi scrive nello stesso istante in cui il relay sostituisce il file: il suo testo resta; anche dove lo scambio non c'e'
NC6  la risposta persa: lo stesso comando ripetuto da' la stessa risposta, anche dopo altre modifiche, una cancellazione o la perdita
     dell'indice subito dopo la scrittura
NC7  modificata sul telefono e cancellata sul PC: il testo torna, non si perde
NC8  la lettura: a pagine, solo il cambiato, i cancellati; indice perso o cursore di un altro = tutto da capo, con full
NC9  la cartella che non c'e' piu' (disco non montato) non e' una cartella di note cancellate, e non se ne crea una vuota
NC10 file fatti a mano: senza intestazione, due con lo stesso id, non UTF-8, un collegamento a un file fuori
NC11 rifiutati senza scrivere: id, campi e testi sbagliati; un errore del disco non dice il nome del file
NC12 immagini: a pezzi da /share, lette con file «note:<id>/<nome>», mai un file fuori; nomi uguali; la seconda nota ha le sue
NC13 cancellare: nel cestino con le immagini, mai se intanto e' cambiata
NC14 un ospite (accesso limitato) non vede le note: ne' op, ne' conteggio, ne' file, nemmeno se la cartella sta dentro la sua
NC15 titoli e testi mai fuori dalla cartella: stato, indice, log, registro, osservazioni
NC16 contratto 1.198 in details/relay.md, e il campione
"""
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

URL, _, STORE = T.fake_rtdb()
tmp = Path(T.tmpdir())
home, rdir, box = tmp / "home", tmp / "relay", tmp / "Note"
for d in (home / ".claude", rdir, tmp / "ws" / "atlas"):
    d.mkdir(parents=True)
from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
SA = tmp / "sa.json"
SA.write_text(json.dumps({"type": "service_account", "project_id": "fake-project", "client_email": "relay@fake-project.example", "token_uri": URL + "/token",
                          "private_key": rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
                              serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()}))
cfg = tmp / "config.json"


def write_cfg(notes=True):
    relay = {"enabled": True, "firebase_url": URL, "service_account": str(SA), "token_url": URL + "/token", "fcm_url": URL, "dir": str(rdir)}
    cfg.write_text(json.dumps({"language": "it", "state_dir": str(tmp / "state"), "default_account": "p", "workspace": {"root": str(tmp / "ws")},
                               "accounts": {"p": {"config_dir": str(home / ".claude")}}, "root": {"socket": str(tmp / "assente.sock")},
                               "relay": dict(relay, **({"notes_dir": str(box)} if notes else {}))}))


write_cfg(notes=False)
for k in ("TMUX", "TMUX_PANE", "CLAUDECODE"):
    os.environ.pop(k, None)
os.environ.update({"HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg), "CM_RELAY_NO_PUSH": "1", "CM_PROC_SCAN_PIDS": ""})


def load(name):
    sp = importlib.util.spec_from_file_location(name.replace("-", "_") + f"_{time.time_ns()}", T.SCRIPTS / f"{name}.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def relay():
    m = load("cm-relay")
    m.push_async = lambda *a, **k: None
    m._json_cmd = lambda *a, **k: []
    m._observe = lambda: type("O", (), {"record_external": staticmethod(lambda *a: OBS.append(a))})
    return m


OBS, N = [], [0]
C = load("cm-relay-crypto")
KEY = C.new_key()
C.save_key(rdir, KEY)
RL = relay()


def do(op, arg=None, **kw):
    N[0] += 1
    RL._RATE.clear()
    r = RL.run_cmd({"id": f"n{N[0]}", "op": op, "session": None, "arg": json.dumps(arg) if isinstance(arg, dict) else arg, "by": "app", "uid": "pixel", **kw})
    try:
        d = json.loads(r["text"])
    except ValueError:
        d = {}
    return r, d if isinstance(d, dict) else {}


def note(nid="7f3a9c21", base=None, text="# Caldaia\n\nFa rumore.\n\n- [ ] Chiamare", **kw):
    return {"id": nid, "base": base, "text": text, "color": None, "labels": [], "from": None, "created": "2026-12-31T18:14:05+01:00",
            "modified": "2026-12-31T18:20:41+01:00", "written_on": "pixel", **kw}


def fresh():
    shutil.rmtree(box, ignore_errors=True)
    (rdir / "notes.json").unlink(missing_ok=True)


def files():
    return sorted(p for p in box.glob("*.md"))


def texts():
    return "\n".join(p.read_text(errors="replace") for p in files())


def leftovers():
    return [p.name for p in box.iterdir() if p.name.endswith(".tmp")] if box.is_dir() else []


def check(name, fn):
    try:
        ok, info = fn()
    except Exception:   # noqa: BLE001
        import traceback
        ok, info = False, " ".join(traceback.format_exc().strip().splitlines()[-3:])
    T.check(name, bool(ok), str(info)[:900])


def nc1():
    global RL
    off = [do(op, a)[0] for op, a in (("notes", None), ("note_put", note()), ("note_delete", {"id": "7f3a9c21", "base": None}))]
    ops, summ, born = RL.offered_ops(), RL.notes_summary(), box.exists()
    write_cfg()
    RL = relay()
    empty = do("notes")[1]
    st0 = RL.notes_summary()
    still = RL.notes_summary() == st0 and empty["cursor"] == st0["cursor"]   # la cartella vuota: lo stato non cambia da solo
    do("note_put", note())
    st = RL.S.build_state({"rows": [], "notes": RL.notes_summary()}, int(time.time()), fit=False)
    st_off = RL.S.build_state({"rows": [], "notes": None}, int(time.time()), fit=False)
    return (not any(r["ok"] for r in off) and not {"notes", "note_put", "note_delete"} & set(ops) and summ is None and not born
            and still and {"notes", "note_put", "note_delete"} <= set(RL.offered_ops()) and empty["notes"] == [] and st0["count"] == 0
            and st["notes"]["count"] == 1 and set(st["notes"]) == {"cursor", "count"} and st["notes"]["cursor"] != st0["cursor"] and "notes" not in st_off
            and RL.notes_summary() == st["notes"]), (off, st0, st.get("notes"))


check("NC1 without relay.notes_dir the three ops are refused, not offered and nothing is in the state; with it they are, and the state has only cursor and count", nc1)


def nc2():
    fresh()
    t = "# Caldaia è «rotta»\n\n---\nid: finto\n---\n\n\n  rientro\n- [x] fatto 🔧"
    r, a = do("note_put", note(text=t + "\n\n", color="verde", labels=["casa", "da fare, presto"], **{"from": "file:///home/utente/preventivo.pdf"}))
    raw = files()[0].read_text()
    g = do("notes")[1]["notes"][0]
    return (files()[0].name == "caldaia-e-rotta-7f3a9c21.md" and raw == '---\nid: 7f3a9c21\ncreata: 2026-12-31T18:14:05+01:00\nmodificata: 2026-12-31T18:20:41+01:00\n'
            'scritta_su: pixel\ncolore: verde\netichette: [casa, "da fare, presto"]\nda: file:///home/utente/preventivo.pdf\n---\n' + t + "\n"
            and g == {"id": "7f3a9c21", "rev": a["rev"], "created": "2026-12-31T18:14:05+01:00", "modified": "2026-12-31T18:20:41+01:00", "written_on": "pixel",
                      "color": "verde", "labels": ["casa", "da fare, presto"], "from": "file:///home/utente/preventivo.pdf", "files": [], "deleted": False, "text": t}
            and files()[0].stat().st_mode & 0o77 == 0), (files()[0].name, raw, g)


check("NC2 there and back: the file has the header of the format; accents, empty lines and «---» in the text come back the same", nc2)


def nc3():
    fresh()
    box.mkdir()
    f = box / "spesa-0a0b0c0d.md"
    f.write_text("---\nid: 0a0b0c0d\ncreata: 2026-12-30T09:00:00+01:00\nmodificata: 2026-12-30T09:00:00+01:00\nscritta_su: yoga\nfissata: true\netichette:\n"
                 "  - casa\n  - 'l''orto'\ncolore: \"giallo\"\nvista:\n  zoom: 2\n---\n# Spesa\npane\n")
    g = do("notes")[1]["notes"][0]
    r, a = do("note_put", {"id": "0a0b0c0d", "base": g["rev"], "text": g["text"] + "\nlatte", "modified": "2026-12-31T10:00:00+01:00", "written_on": "pixel"})
    raw = f.read_text()
    g2 = do("notes")[1]["notes"][0]
    return (g["labels"] == ["casa", "l'orto"] and g["color"] == "giallo" and g["text"] == "# Spesa\npane" and a["id"] == "0a0b0c0d" and "conflict" not in a
            and "fissata: true\n" in raw and "vista:\n  zoom: 2\n" in raw and "creata: 2026-12-30T09:00:00+01:00\n" in raw and raw.count("etichette") == 1
            and g2["labels"] == g["labels"] and g2["color"] == "giallo" and g2["text"].endswith("pane\nlatte") and len(files()) == 1), (g, a, raw)


check("NC3 a header written by another program: unknown fields kept, one label per line, quotes; a field the device does not send stays", nc3)


def nc4():
    fresh()
    a = do("note_put", note())[1]
    b = do("note_put", note(base=a["rev"], text="# Caldaia\n\nGaranzia"))[1]
    r, c = do("note_put", note(base=a["rev"], text="# Caldaia\n\nDal telefono"))
    same = do("note_put", note(base=a["rev"], text="# Caldaia\n\nGaranzia", modified="2026-12-31T19:00:00+01:00"))[1]
    p = do("note_put", note("11112222", text="senza titolo\nriga"))[1]
    do("note_put", note("11112222", base=p["rev"], text="cambiata"))
    q = do("note_put", note("11112222", base=p["rev"], text="riga uno\nriga due", written_on="yoga"))[1]
    got = {n["id"]: n["text"] for n in do("notes")[1]["notes"]}
    return (r["ok"] and c["conflict"] is True and c["id"] != "7f3a9c21" and got["7f3a9c21"] == "# Caldaia\n\nGaranzia" and got[c["id"]] == "# Caldaia (dal Pixel)\n\nDal telefono"
            and same == b and got[q["id"]] == "# Copia da Yoga\n\nriga uno\nriga due" and got["11112222"] == "cambiata" and len(got) == 4 and not leftovers()), (c, same, b, got)


check("NC4 two changes together: both stay, the second «Caldaia (dal Pixel)»; the same words on both sides are not a conflict; a note without a title gets one", nc4)


def nc5():
    out = []
    mod = RL._NOTES[0]
    real = mod._exchange
    for how in ("scambio", "senza scambio"):
        fresh()
        a = do("note_put", note())[1]
        f = files()[0]
        seen = []

        def racing(x, y):
            if not seen:   # un altro programma scrive proprio adesso
                seen.append(1)
                g = f.with_suffix(".altro")
                g.write_text(f.read_text().replace("Fa rumore.", "Scritto da Kate").replace("pixel", "yoga"))
                os.replace(g, f)
            return real(x, y)

        if how == "scambio":
            mod._exchange = racing
        else:   # la rilettura subito prima
            mod._exchange = lambda x, y: False
            tmp_ = mod.Notes._tmp

            def slow(self, raw, like=None):
                t = tmp_(self, raw, like)
                if like and not seen:
                    seen.append(1)
                    f.write_text(f.read_text().replace("Fa rumore.", "Scritto da Kate"))
                return t
            mod.Notes._tmp = slow
        try:
            r, b = do("note_put", note(base=a["rev"], text="# Caldaia\n\nDal telefono"))
        finally:
            mod._exchange = real
            if how != "scambio":
                mod.Notes._tmp = tmp_
        out.append((r["ok"], "Scritto da Kate" in texts(), "Dal telefono" in texts(), len(files()), leftovers(), bool(seen)))
    works = sys.platform != "linux" or real(*(str(x) for x in files()[:2]))
    return all(o[:4] == (True, True, True, 2) and not o[4] and o[5] for o in out) and works, (out, works)


check("NC5 a program that writes at the very moment the relay replaces the file does not lose its text, with the exchange and without", nc5)


def nc6():
    fresh()
    p1 = note()
    a = do("note_put", p1)[1]
    p2 = note(base=a["rev"], text="# Caldaia\n\ndue")
    b = do("note_put", p2)[1]
    p3 = note(base=a["rev"], text="# Caldaia\n\ntre")
    c = do("note_put", p3)[1]
    d = do("note_put", note(base=b["rev"], text="# Caldaia\n\nquattro"))[1]
    n0 = len(files())
    again = [do("note_put", p)[1] for p in (p1, p2, p3)]
    n1 = len(files())
    # la corrente va via fra la scrittura e l'indice: il comando ripetuto trova il file gia' fatto
    ix = json.loads((rdir / "notes.json").read_text())
    p5 = note(base=d["rev"], text="# Caldaia\n\ncinque")
    e = do("note_put", p5)[1]
    p6 = note(base=a["rev"], text="# Caldaia\n\nsei")
    f = do("note_put", p6)[1]
    (rdir / "notes.json").write_text(json.dumps(ix))
    n2 = len(files())
    e2, f2 = do("note_put", p5)[1], do("note_put", p6)[1]
    n3 = len(files())
    do("note_delete", {"id": f["id"], "base": f["rev"]})
    f3 = do("note_put", p6)[1]
    return (again == [a, b, c] and n0 == n1 == 2 and e2 == e and f2 == f and n2 == n3 == 3 and f3 == f and len(files()) == 2), (again, [a, b, c], n0, n1, n2, n3, e, e2, f, f2, f3)


check("NC6 the answer got lost: the same command again gives the same answer and writes nothing, after other changes, a deletion or a crash before the index", nc6)


def nc7():
    fresh()
    a = do("note_put", note())[1]
    do("notes")
    files()[0].unlink()
    r, b = do("note_put", note(base=a["rev"], text="# Caldaia\n\nancora mia"))
    return r["ok"] and b["id"] == "7f3a9c21" and "ancora mia" in texts() and len(files()) == 1, (r, b)


check("NC7 changed on the phone and deleted on the PC: the text comes back", nc7)


def nc8():
    fresh()
    for i in range(12):
        do("note_put", note(f"{i:08x}", text=f"# Nota {i}\n" + "è" * 8000))
    cur, seen, pages, flags = None, [], 0, []
    while True:
        r, d = do("notes", cur)
        flags.append(d["full"])
        seen += [n["id"] for n in d["notes"]]
        cur, pages = d["cursor"], pages + 1
        if not d["more"] or pages > 20:
            break
    none = do("notes", cur)[1]
    p = next(x for x in files() if "00000003" in x.name)
    p.write_text(p.read_text() + "da Kate\n")
    next(x for x in files() if "00000005" in x.name).unlink()
    ch = do("notes", cur)[1]
    big = note("aaaa0001", text="x" * 150000)
    do("note_put", big)
    one = do("notes", ch["cursor"])[1]
    (rdir / "notes.json").unlink()
    lost = do("notes", one["cursor"])[1]
    odd = [do("notes", c)[1].get("full") for c in ("boh", "00000000.3", lost["cursor"].split(".")[0] + ".999999")]
    return (sorted(seen) == [f"{i:08x}" for i in range(12)] and pages > 1 and flags[0] is True and none["notes"] == [] and none["full"] is False
            and [(n["id"], n["deleted"]) for n in ch["notes"]] == [("00000003", False), ("00000005", True)] and "text" not in ch["notes"][1]
            and [len(n["text"]) for n in one["notes"]] == [150000] and lost["full"] is True and odd == [True] * 3), (pages, flags, none, ch["notes"][1:], lost["full"], odd)


check("NC8 reading: in pages, only what changed, the deleted ones; a lost index or a cursor from elsewhere starts again from everything, and says so", nc8)


def nc9():
    fresh()
    a = do("note_put", note())[1]
    cur = do("notes")[1]["cursor"]
    box.rename(tmp / "smontato")
    r1, r2, st = do("notes", cur)[0], do("note_put", note("99990000"))[0], RL.notes_summary()
    born = box.exists()
    (tmp / "smontato").rename(box)
    d = do("notes", cur)[1]
    return (not r1["ok"] and r1["retry"] is True and not r2["ok"] and r2["retry"] is True and st is None and not born and d["notes"] == [] and d["full"] is False), (r1, r2, st, born, d)


check("NC9 a folder that is not there any more (a disk not mounted) is not a folder of deleted notes, and an empty one is not made in its place", nc9)


def nc10():
    fresh()
    box.mkdir()
    (box / "a mano.md").write_text("# A mano\nsenza intestazione\n")
    (box / "vera-12341234.md").write_text("---\nid: 12341234\n---\nvera\n")
    (box / "Copia di vera.md").write_text("---\nid: 12341234\n---\ncopia\n")
    (box / "vecchia.md").write_bytes("---\nid: abcdabcd\n---\nperch\xe9".encode("latin-1"))
    fuori = tmp / "fuori.md"
    fuori.write_text("segreto di fuori")
    (box / "link.md").symlink_to(fuori)
    (box / "appunto.txt").write_text("non e' una nota")
    got = {n["text"]: n for n in do("notes")[1]["notes"]}
    again = {n["text"]: n["id"] for n in do("notes")[1]["notes"]}
    hand = got["# A mano\nsenza intestazione"]
    do("note_put", {"id": hand["id"], "base": hand["rev"], "text": hand["text"] + "\npiù una riga"})
    old = got["perch\ufffd"]
    c = do("note_put", {"id": "abcdabcd", "base": old["rev"], "text": "riscritta"})[1]
    return (len(got) == 4 and got["vera"]["id"] == "12341234" and got["copia"]["id"] != "12341234" and again == {t: n["id"] for t, n in got.items()}
            and re.fullmatch(r"[0-9a-f]{8}", hand["id"]) and hand["created"] and f"id: {hand['id']}\n" in (box / "a mano.md").read_text() and "più una riga" in (box / "a mano.md").read_text()
            and old["locked"] is True and c["conflict"] is True and (box / "vecchia.md").read_bytes().endswith(b"perch\xe9") and fuori.read_text() == "segreto di fuori"), (got, c)


check("NC10 files made by hand: no header, two with one id, not UTF-8 (never written over), a link to a file outside (never read)", nc10)


def nc11():
    fresh()
    do("note_put", note())
    before = {str(p): p.read_bytes() for p in tmp.rglob("*") if p.is_file() and (box in p.parents or p.suffix == ".md")}
    bad = [note(i) for i in ("../../fuori", "/tmp/fuori", "7f3a9c2", "7F3A9C21", "7f3a9c21\n", "", None, 12345678, ["7f3a9c21"])]
    bad += [note("aaaa0002", **k) for k in ({"text": None}, {"text": "a\x00b"}, {"text": "\ud800"}, {"text": "x" * 200001}, {"text": " \n"}, {"color": "ro\nsso"}, {"color": "Rosso!"},
                                            {"labels": "casa"}, {"labels": ["a\nid: x"]}, {"labels": ["x"] * 21}, {"from": "x\ny"}, {"from": "x" * 3000}, {"created": "ieri"},
                                            {"modified": "2026-12-31T10:00:00"}, {"written_on": "a b"}, {"base": 3}, {"attach": ["non-c-e"]}, {"attach": "x"})]
    res = [do("note_put", b)[0] for b in bad] + [do("note_put", a)[0] for a in ("[]", "{", None, "3")] + [do("note_delete", {"id": "../x", "base": None})[0]]
    after = {str(p): p.read_bytes() for p in tmp.rglob("*") if p.is_file() and (box in p.parents or p.suffix == ".md")}
    os.chmod(box, 0o500)
    try:
        r = do("note_put", note("aaaa0003", text="# Zibibbo\n"))[0]
    finally:
        os.chmod(box, 0o700)
    ro = os.geteuid() == 0 or (not r["ok"] and r["retry"] is True and "ibibbo" not in json.dumps(r))
    return not any(x["ok"] for x in res) and before == after and ro, ([i for i, x in enumerate(res) if x["ok"]], r)


check("NC11 refused without writing: wrong ids, fields and texts; an error of the disk does not say the name of the file", nc11)


def share(sid, data, mime, name, parts=True):
    k = KEY
    cut = [data[i:i + 1000] for i in range(0, len(data), 1000)]
    STORE.setdefault("share", {})[sid] = {
        "meta": C.encrypt({"n": len(cut), "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "mime": mime, "name": name}, k),
        "parts": {str(i): C.encrypt_raw(c, k) for i, c in enumerate(cut)}}


def nc12():
    fresh()
    png, png2 = b"\x89PNG" + os.urandom(2500), b"\x89PNG" + os.urandom(900)
    share("s1", png, "image/png", "targhetta caldaia.png")
    p = note(text="# Caldaia\n\n![](allegati/7f3a9c21/targhetta-caldaia.png)", attach=["s1"])
    r, a = do("note_put", p)
    gone = "s1" not in (STORE.get("share") or {})
    again = do("note_put", p)[1]
    f = do("notes")[1]["notes"][0]["files"]
    fr = do("file", "note:7f3a9c21/targhetta-caldaia.png", parts=True)[0]
    node = STORE["file"][fr["id"]]
    data = b"".join(C.decrypt_raw(node["parts"][k] if isinstance(node["parts"], dict) else node["parts"][int(k)], KEY) for k in ("0",))
    share("s2", png2, "image/png", "targhetta caldaia.png")   # lo stesso nome, un'altra immagine
    b = do("note_put", dict(p, base=a["rev"], text=p["text"] + "\ndue", attach=["s2"]))[1]
    t = do("notes")[1]["notes"][0]["text"]
    c = do("note_put", dict(p, base=a["rev"], text=p["text"] + "\naltra", attach=[]))[1]   # la seconda nota: l'immagine e' sua
    own = box / "allegati" / c["id"] / "targhetta-caldaia.png"
    (box / "allegati" / "7f3a9c21" / "esce.png").symlink_to("/etc/hostname")
    bad = [do("file", x)[0]["ok"] for x in ("note:7f3a9c21/../../caldaia-7f3a9c21.md", "note:7f3a9c21/esce.png", "note:../x", "note:7f3a9c21/", "note:7f3a9c21/niente.png")]
    share("s3", b"<svg onload=x>", "image/svg+xml", "x.svg")
    svg = do("note_put", note("aaaa0004", attach=["s3"]))[0]
    return (r["ok"] and gone and again == a and f == [{"name": "targhetta-caldaia.png", "size": len(png), "mime": "image/png"}] and fr["ok"] and data == png
            and sorted(x.name for x in (box / "allegati" / "7f3a9c21").iterdir() if not x.is_symlink()) == ["targhetta-caldaia-2.png", "targhetta-caldaia.png"]
            and "targhetta-caldaia-2.png" in t and b["id"] == "7f3a9c21" and c["conflict"] is True and own.read_bytes() == png
            and f"allegati/{c['id']}/targhetta-caldaia.png" in (box / next(x.name for x in files() if c["id"] in x.name)).read_text()
            and not any(bad) and not svg["ok"] and not (box / "allegati" / "aaaa0004").exists()), (r, gone, f, fr, t, c, bad, svg)


check("NC12 images: in parts from /share, read with file «note:<id>/<name>», never a file outside; a second note has its own", nc12)


def nc13():
    fresh()
    a = do("note_put", note())[1]
    (box / "allegati" / "7f3a9c21").mkdir(parents=True)
    (box / "allegati" / "7f3a9c21" / "x.png").write_bytes(b"png")
    f = files()[0]
    os.utime(f, (1, 1))
    f.write_text(f.read_text() + "da Kate\n")
    no = do("note_delete", {"id": "7f3a9c21", "base": a["rev"]})
    none = do("note_delete", {"id": "7f3a9c21", "base": None})[1]
    rev = do("notes")[1]["notes"][0]["rev"]
    t0 = time.time()
    yes, d = do("note_delete", {"id": "7f3a9c21", "base": rev})
    twice = do("note_delete", {"id": "7f3a9c21", "base": rev})[1]
    bin_ = box / ".cestino"
    return (no[0]["ok"] and no[1] == {"id": "7f3a9c21", "rev": rev, "conflict": True} and none["conflict"] is True and yes["ok"] and d == twice == {"id": "7f3a9c21", "deleted": True}
            and not files() and "da Kate" in (bin_ / f.name).read_text() and (bin_ / f.name).stat().st_mtime >= t0 - 2 and (bin_ / "allegati" / "7f3a9c21" / "x.png").exists()
            and not (box / "allegati" / "7f3a9c21").exists()), (no, none, yes, twice)


check("NC13 deleting moves the note and its images to the bin, never when it has changed meanwhile", nc13)


def nc14():
    global RL
    fresh()
    do("note_put", note(text="# Zibibbo\n\nsegreta"))
    (box / "allegati" / "7f3a9c21").mkdir(parents=True)
    (box / "allegati" / "7f3a9c21" / "x.png").write_bytes(b"png")
    full = RL.S.build_state({"rows": [], "notes": RL.notes_summary(), "ops": RL.offered_ops()}, int(time.time()), fit=False)
    sh = {"name": "ospite", "gid": "g1", "folder": str(tmp), "devices": {"u": {}}, "settings": {}}   # la cartella dell'ospite contiene quella delle note
    st = RL.guest_state(sh, full, [])
    RL._json_cmd = lambda *a, **k: [{"name": "atlas", "tmux": "atlas", "cwd": str(tmp / "ws" / "atlas"), "account": "p", "session_id": "S"}]
    res = [RL.guest_execute(sh, {"op": op, "session": s, "arg": a}) for op, s, a in (
        ("notes", None, None), ("note_put", None, json.dumps(note("aaaa0005"))), ("note_delete", None, json.dumps({"id": "7f3a9c21", "base": None})), ("notes", "atlas", None),
        ("file", "atlas", "note:7f3a9c21/x.png"), ("file", "atlas", str(files()[0])), ("file", "atlas", str(box / "allegati" / "7f3a9c21" / "x.png")), ("launch", None, str(box)))]
    RL._json_cmd = lambda *a, **k: []
    return ("notes" in full and "notes" not in st and not {"notes", "note_put", "note_delete"} & set(st["ops"]) and "count" not in json.dumps(st)
            and not any(r[0] for r in res) and "ibibbo" not in json.dumps([st, res]) and len(files()) == 1), (list(st), res)


check("NC14 a guest (limited access) never sees the notes: no op, no count, no file, also with the notes inside their folder", nc14)


def nc15():
    fresh()
    OBS.clear()
    a = do("note_put", note(text="# Zibibbo\n\nzibibbo e uva", labels=["zibibbo"]))[1]
    do("note_put", note(base="000000000000", text="# Zibibbo\n\naltro"))
    do("notes")
    do("note_put", note("zibibbo"))
    do("file", "note:7f3a9c21/zibibbo.png")
    do("note_delete", {"id": "7f3a9c21", "base": a["rev"]})
    RL.log_flush()
    out = [p for p in tmp.rglob("*") if p.is_file() and box not in p.parents]
    leaks = [str(p.relative_to(tmp)) for p in out if "ibibbo" in p.read_text(errors="replace")]
    logged = [p.name for p in out if "note_put" in p.read_text(errors="replace")]
    return not leaks and len(logged) >= 2 and "ibibbo" not in json.dumps(OBS), (leaks, logged, OBS)


check("NC15 no title and no text outside the folder: index, log, ledger, observations", nc15)


def nc16():
    doc = (T.SCRIPTS.parent.parent / "details" / "relay.md").read_text()
    s = json.loads((Path(__file__).parent / "fixtures" / "relay" / "notes-sample.json").read_text())
    fresh()
    live = {"put": set(do("note_put", note())[1]), "read": set(do("notes")[1]), "row": set(do("notes")[1]["notes"][0])}
    read = json.loads(s["results"][0]["text"])
    return ("Contract 1.198" in doc and all(f"`{o}`" in doc for o in ("notes", "note_put", "note_delete")) and set(s["state"]["notes"]) == {"cursor", "count"}
            and list(RL.NOTES_OPS) == s["state"]["ops_notes"] and set(read) == live["read"] and set(read["notes"][0]) == live["row"]
            and set(json.loads(s["results"][1]["text"])) == live["put"]), (live, read)


check("NC16 contract 1.198 in details/relay.md, and the sample has the shape of the real answers", nc16)

T.rm(str(tmp))
T.finish()
