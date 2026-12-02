#!/usr/bin/env python3
"""File originali dal relay al telefono (02/12/2026, sup-file-originali-02-12; contratto 1.171).

Il maintainer alle 19:06: «L'app deve accettare i file originali. Se sono troppo grandi, puoi proporre di ridurli, ma non puoi
ridurli all'insaputa dell'utente o senza che lo voglia lui». Fino alla 1.170 il relay, senza pezzi, riduceva in silenzio
un'immagine che non stava nella busta (_fit_image, da 2048 fino a 640 px).

FO1 a pezzi un'immagine oltre la busta arriva originale: byte per byte (sha256), col suo tipo e il suo nome, senza fitted
FO2 senza pezzi (un'app vecchia) un'immagine oltre la busta non si riduce piu' in silenzio: «too large: <byte> max <byte>»,
    niente scritto
FO3 a pezzi oltre FILE_PARTS_MAX: «too large: <byte> max <byte>», niente scritto
FO4 fit: true su un'immagine oltre il tetto: JPEG col lato lungo di 2048 px, la rotazione EXIF applicata, a pezzi; il meta
    porta fitted {w, h, from_bytes} e il nome .jpg; «file ready (image/jpeg, <byte> bytes, reduced from <byte> bytes)»
FO5 fit: true su un file che sta gia' nel tetto: l'originale, senza fitted
FO6 fit: true su cio' che non si riduce (un PDF, un'immagine animata, un file oltre FIT_SOURCE_MAX): «cannot reduce: …»,
    niente scritto
FO7 fit senza pezzi: ridotta alla busta, il doc porta fitted
FO8 un file su un altro host: con fit si copia fino a FIT_SOURCE_MAX e si riduce; senza, il tetto della copia resta
    FILE_PARTS_MAX
FO9 il rifiuto «too large» di un'immagine che il relay sa ridurre porta `fit: true`; quello di un PDF, o di un'immagine
    oltre FIT_SOURCE_MAX, no; /state non cambia (il tetto degli 8 KB)
FO10 contratto 1.171 in details/relay.md, le fixture (cmd-result-sample …1710 e …1711, file-parts-fitted.json) e i
     messaggi in it e en
"""
import base64
import hashlib
import importlib.util
import json
import os
import re
import sys
import time
import traceback
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402
from PIL import Image  # noqa: E402

tmp = Path(T.tmpdir())
home = tmp / "home"
ws = home / "ws"
proj = ws / "personali" / "field"
(proj / "docs").mkdir(parents=True)
(home / ".claude").mkdir(parents=True)
state = tmp / "state"
state.mkdir()
rdir = tmp / "relay"
rdir.mkdir()
cfg = tmp / "config.json"
cfg.write_text(json.dumps({
    "language": "it", "state_dir": str(state), "default_account": "personale",
    "workspace": {"root": str(ws), "root_session_name": "master", "project_dirs": ["personali"]},
    "accounts": {"personale": {"config_dir": str(home / ".claude")}},
    "relay": {"enabled": False, "dir": str(rdir), "duplicate_prompt_s": 0},
}))
fake_cm = tmp / "supervisor"
fake_cm.write_text("#!/bin/sh\nexit 0\n")
fake_cm.chmod(0o755)
for k in ("TMUX", "TMUX_PANE", "CLAUDECODE"):
    os.environ.pop(k, None)
os.environ.update({"HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg), "CM_RELAY_CM": str(fake_cm)})
IT = json.loads((T.ROOT / "supervisor/messages/it.json").read_text(encoding="utf-8"))
EN = json.loads((T.ROOT / "supervisor/messages/en.json").read_text(encoding="utf-8"))

spec = importlib.util.spec_from_file_location("cm_relay_fo", T.SCRIPTS / "cm-relay.py")
RL = importlib.util.module_from_spec(spec)
spec.loader.exec_module(RL)
C = RL.C
K = bytes(range(32))
RL.key = lambda: K
STORE = {}


def fake_rtdb(method, path, obj=None, query=None, timeout=20):
    if method == "PUT":
        STORE[path] = obj
    return None


RL.rtdb = fake_rtdb
TR = tmp / "S-F.jsonl"
TR.write_text("{}\n")
LISTED = set()
ROW = {"pid": 5, "name": "field", "tmux": "field", "cwd": str(proj), "status": "idle", "waiting": False, "session_id": "S-F",
       "account": "personale", "attached": False}
ROWS = [ROW]
RL._json_cmd = lambda *a, **k: ROWS if a and a[0] == "sessions" else None
RL.core.transcript_of = lambda row: str(TR) if row else None
RL.core.transcript_entries = lambda tr, start=0: [{"files": [{"path": p} for p in sorted(LISTED)]}]
PARTS_MAX = RL.FILE_PARTS_MAX
N = [0]


def attempt(fn):
    """(valore, errore): sul codice di prima le cose nuove mancano, e il test deve dirlo, non fermarsi."""
    try:
        return fn(), ""
    except Exception:   # noqa: BLE001
        return None, traceback.format_exc(limit=3)[-600:]


EXTRA = {}


def send(path, **kw):
    """file_open come lo chiama execute per l'op file; (ok, testo, id del comando). I campi in piu' della risposta
    (res[2], che il relay unisce al risultato) in EXTRA[id]."""
    N[0] += 1
    cid = f"6f1c2d3e-1710-4000-8000-{N[0]:012d}"
    STORE.clear()
    LISTED.add(str(path))
    got, err = attempt(lambda: RL.file_open(dict({"id": cid, "op": "file", "session": "field", "arg": str(path)}, **kw), "field", "field", str(path)))
    ok, text = (got[0], got[1]) if got else (None, err)
    EXTRA[cid] = got[2] if got and len(got) > 2 and isinstance(got[2], dict) else {}
    return ok, text, cid


def parts_of(cid):
    """(meta in chiaro, byte ricomposti) di /file/<cid> a pezzi; ({}, b"") se non c'e'."""
    meta = STORE.get(f"file/{cid}/meta")
    if not meta:
        return {}, b""
    plain = C.decrypt(meta, K)
    return plain, b"".join(C.decrypt_raw(STORE[f"file/{cid}/parts/{i}"], K) for i in range(int(plain.get("n") or 0)))


def written(cid):
    return any(k == f"file/{cid}" or k.startswith(f"file/{cid}/") for k in STORE)


# le immagini di prova
noise = Image.frombytes("RGB", (1000, 1000), os.urandom(1000 * 1000 * 3))   # il rumore non si comprime: ~3 MB in PNG
png = proj / "docs" / "survey.png"
noise.save(png, "PNG")
PNG_BYTES = png.read_bytes()
smooth = Image.linear_gradient("L").resize((2600, 1800)).convert("RGB")   # verticale nell'EXIF: i pixel stanno di lato
ex = Image.Exif()
ex[0x0112] = 6
jpg = proj / "docs" / "site-photo.jpeg"
smooth.save(jpg, "JPEG", quality=100, exif=ex)
JPG_BYTES = jpg.read_bytes()
RE_FITTED = re.compile(r"^file ready \(image/jpeg, (\d+) bytes, reduced from (\d+) bytes\)$")

# ------------------------------------------------------------------ FO1
ok1, t1, c1 = send(png, parts=True)
m1, d1 = parts_of(c1)
T.check("FO1 parts true: an image over the envelope comes as it is, byte for byte (sha256), with its type and name, no fitted",
        len(PNG_BYTES) > 1_500_000 and ok1 is True and d1 == PNG_BYTES and m1.get("sha256") == hashlib.sha256(PNG_BYTES).hexdigest()
        and m1.get("mime") == "image/png" and m1.get("name") == "survey.png" and "fitted" not in m1
        and t1 == f"file ready (image/png, {len(PNG_BYTES)} bytes)", f"{len(PNG_BYTES)} {ok1} {t1} {dict(m1, sha256='…')}")

# ------------------------------------------------------------------ FO2
ok2, t2, c2 = send(png)
T.check("FO2 no parts (an old app): an image over the envelope is no longer reduced silently: «too large: <bytes> max <bytes>», nothing written",
        ok2 is False and t2 == f"too large: {len(PNG_BYTES)} max {RL.FILE_ONE_MAX}" and not written(c2), f"{ok2} {t2} {list(STORE)[:3]}")

# ------------------------------------------------------------------ FO3
RL.FILE_PARTS_MAX = len(JPG_BYTES) - 1
ok3, t3, c3 = send(jpg, parts=True)
T.check("FO3 parts true over FILE_PARTS_MAX: «too large: <bytes> max <bytes>», nothing written",
        ok3 is False and t3 == f"too large: {len(JPG_BYTES)} max {len(JPG_BYTES) - 1}" and not written(c3), f"{ok3} {t3}")

# ------------------------------------------------------------------ FO4
ok4, t4, c4 = send(jpg, parts=True, fit=True)
m4, d4 = parts_of(c4)
im4 = attempt(lambda: Image.open(BytesIO(d4)))[0]
mt4 = RE_FITTED.match(str(t4))
T.check("FO4 fit true over the cap: a JPEG with its longest side at 2048 px and the EXIF rotation applied (upright), in parts",
        ok4 is True and im4 is not None and im4.format == "JPEG" and max(im4.size) == 2048 and im4.size[1] > im4.size[0]
        and m4.get("mime") == "image/jpeg" and m4.get("sha256") == hashlib.sha256(d4).hexdigest() and len(d4) <= RL.FILE_PARTS_MAX,
        f"{ok4} {t4} {im4 and im4.size} {dict(m4, sha256='…')}")
T.check("FO4 the meta carries fitted {w, h, from_bytes} and the name ends in .jpg; the answer says «reduced from <bytes> bytes»",
        im4 is not None and m4.get("fitted") == {"w": im4.size[0], "h": im4.size[1], "from_bytes": len(JPG_BYTES)} and m4.get("name") == "site-photo.jpg"
        and bool(mt4) and int(mt4.group(1)) == len(d4) and int(mt4.group(2)) == len(JPG_BYTES), f"{m4.get('fitted')} {m4.get('name')} {t4}")
RL.FILE_PARTS_MAX = PARTS_MAX

# ------------------------------------------------------------------ FO5
ok5, t5, c5 = send(png, parts=True, fit=True)
m5, d5 = parts_of(c5)
T.check("FO5 fit true on a file that already fits the cap: the original, no fitted",
        ok5 is True and d5 == PNG_BYTES and "fitted" not in m5 and m5.get("mime") == "image/png" and t5 == f"file ready (image/png, {len(PNG_BYTES)} bytes)",
        f"{ok5} {t5}")

# ------------------------------------------------------------------ FO6
pdf = proj / "docs" / "minutes.pdf"
pdf.write_bytes(b"%PDF-1.4\n" + os.urandom(150_000))
gif = proj / "docs" / "spinner.gif"
frames = [Image.new("P", (64, 64), i) for i in (1, 2)]
frames[0].save(gif, "GIF", save_all=True, append_images=frames[1:], duration=100, loop=0)
bmp = proj / "docs" / "scan.bmp"
smooth.resize((700, 600)).save(bmp, "BMP")   # ~1,2 MB
RL.FILE_PARTS_MAX = 50
src_max = getattr(RL, "FIT_SOURCE_MAX", None)
RL.FIT_SOURCE_MAX = 1_000_000
r6 = [send(p, parts=True, fit=True) for p in (pdf, gif, bmp)]
RL.FILE_PARTS_MAX = PARTS_MAX
if src_max is None:
    del RL.FIT_SOURCE_MAX
else:
    RL.FIT_SOURCE_MAX = src_max
T.check("FO6 fit true on what cannot be reduced (a PDF, an animated GIF, a file over FIT_SOURCE_MAX): «cannot reduce: …», nothing written",
        all(ok is False and str(t).startswith("cannot reduce: ") and not written(c) for ok, t, c in r6), str([(ok, t) for ok, t, c in r6]))
T.check("FO6 the reason says which: not an image, an animated image, too large to read (with the bytes and the max)",
        len({t for _, t, _ in r6}) == 3 and str(r6[2][1]).endswith(f"{bmp.stat().st_size} max 1000000"), str([t for _, t, _ in r6]))

# ------------------------------------------------------------------ FO7
ok7, t7, c7 = send(png, fit=True)
doc7 = STORE.get(f"file/{c7}") or {}
blob7 = attempt(lambda: C.decrypt(doc7, K))[0] or {}
im7 = attempt(lambda: Image.open(BytesIO(base64.b64decode(blob7.get("data") or ""))))[0]
mt7 = RE_FITTED.match(str(t7))
T.check("FO7 fit without parts (an old client): reduced to fit the one envelope, and the doc carries fitted",
        ok7 is True and set(doc7) == {"v", "enc"} and len(doc7.get("enc") or "") <= 1_500_000 and blob7.get("mime") == "image/jpeg"
        and im7 is not None and blob7.get("fitted") == {"w": im7.size[0], "h": im7.size[1], "from_bytes": len(PNG_BYTES)}
        and bool(mt7) and int(mt7.group(2)) == len(PNG_BYTES), f"{ok7} {t7} {blob7.get('fitted')} {len(doc7.get('enc') or '')}")

# ------------------------------------------------------------------ FO8
CAPS = []


class FakeHosts:
    @staticmethod
    def fetch_file(host, path, cap):
        CAPS.append(cap)
        size = jpg.stat().st_size
        return (jpg, size) if size <= cap else (None, size)


orig_load = RL._load
RL._load = lambda name, *a, **k: FakeHosts if name == "cm-hosts" else orig_load(name, *a, **k)
ROWS[:] = [dict(ROW, host="win", name="win:field", tmux="win:field")]
RL.FILE_PARTS_MAX = len(JPG_BYTES) - 1
N[0] += 1
cid8 = f"6f1c2d3e-1710-4000-8000-{N[0]:012d}"
STORE.clear()
LISTED.add(r"D:\work\field\docs\site-photo.jpeg")
g8, e8 = attempt(lambda: RL.file_open({"id": cid8, "op": "file", "session": "win:field", "arg": r"D:\work\field\docs\site-photo.jpeg", "parts": True, "fit": True},
                                      "win:field", "win:field", r"D:\work\field\docs\site-photo.jpeg"))
m8, d8 = parts_of(cid8)
N[0] += 1
g8b, e8b = attempt(lambda: RL.file_open({"id": f"6f1c2d3e-1710-4000-8000-{N[0]:012d}", "op": "file", "session": "win:field", "arg": r"D:\work\field\docs\site-photo.jpeg", "parts": True},
                                        "win:field", "win:field", r"D:\work\field\docs\site-photo.jpeg"))
RL.FILE_PARTS_MAX = PARTS_MAX
RL._load = orig_load
ROWS[:] = [ROW]
T.check("FO8 a file on another host: with fit it is copied up to FIT_SOURCE_MAX and reduced; without, the copy's cap stays FILE_PARTS_MAX",
        CAPS == [getattr(RL, "FIT_SOURCE_MAX", -1), len(JPG_BYTES) - 1] and g8 and g8[0] is True and m8.get("fitted", {}).get("from_bytes") == len(JPG_BYTES)
        and g8b and g8b[0] is False and g8b[1] == f"too large: {len(JPG_BYTES)} max {len(JPG_BYTES) - 1}", f"{CAPS} {g8} {e8} {g8b} {e8b}")

# ------------------------------------------------------------------ FO9
RL.FILE_PARTS_MAX = 50
src9 = getattr(RL, "FIT_SOURCE_MAX", None)
r9 = [send(p, parts=True) for p in (jpg, png, pdf)]
r9b = send(png)   # senza pezzi, oltre la busta
RL.FIT_SOURCE_MAX = 1_000_000
r9c = send(png, parts=True)   # un'immagine oltre FIT_SOURCE_MAX: ridurla non si potrebbe
RL.FILE_PARTS_MAX = PARTS_MAX
if src9 is None:
    del RL.FIT_SOURCE_MAX
else:
    RL.FIT_SOURCE_MAX = src9
ex9 = [EXTRA.get(c) for _, _, c in r9 + [r9b, r9c]]
T.check("FO9 a refused image the relay can reduce (JPEG, PNG; in parts or not) says so in the answer, fit: true; a PDF's refusal and an image over FIT_SOURCE_MAX do not",
        all(ok is False and str(t).startswith("too large: ") for ok, t, _ in r9 + [r9b, r9c]) and ex9 == [{"fit": True}, {"fit": True}, {}, {"fit": True}, {}], str(ex9))
st9, err9 = attempt(lambda: RL.S.build_state({"rows": []}, int(time.time()), fit=False))
T.check("FO9 /state gets nothing new: every byte of its 8 KB cap counts", st9 is not None and "file" not in st9, f"{sorted(st9 or {})[:40]} {err9}")

# ------------------------------------------------------------------ FO10
md = (T.ROOT / "details" / "relay.md").read_text(encoding="utf-8")
part = md.split("Contract 1.171", 1)[-1] if "Contract 1.171" in md else ""
T.check("FO10 contract 1.171 in details/relay.md: originals in parts, no silent reduction, fit with fitted, cannot reduce, fit: true in the refusal",
        all(s in part for s in ("`fit`", "`fitted`", "cannot reduce", "`fit: true`", "too large", "8 KB")), "")
FX = json.loads((T.ROOT / "tests" / "fixtures" / "relay" / "cmd-result-sample.json").read_text(encoding="utf-8"))
fxr, fxc = {r["id"]: r for r in FX["result"]}, {c["id"]: c for c in FX["cmd"]}
i0, i1 = "6f1c2d3e-1710-4000-8000-000000001710", "6f1c2d3e-1711-4000-8000-000000001711"
c10, r10, c11, r11 = fxc.get(i0) or {}, fxr.get(i0) or {}, fxc.get(i1) or {}, fxr.get(i1) or {}
mm10 = re.match(r"^too large: (\d+) max 26214400$", str(r10.get("text")))
mm11 = RE_FITTED.match(str(r11.get("text")))
T.check("FO10 cmd-result-sample …1710: file of an image in parts over the cap, refused «too large: <bytes> max 26214400» with fit: true; …1711: the same with fit, «file ready (image/jpeg, …, reduced from <the same bytes>)»",
        c10.get("op") == "file" and c10.get("parts") is True and "fit" not in c10 and r10.get("ok") is False and bool(mm10) and r10.get("fit") is True
        and c11.get("op") == "file" and c11.get("parts") is True and c11.get("fit") is True and c11.get("arg") == c10.get("arg")
        and r11.get("ok") is True and bool(mm11) and mm10 and mm11 and mm11.group(2) == mm10.group(1), f"{r10} {r11}")
fpf = T.ROOT / "tests" / "fixtures" / "relay" / "file-parts-fitted.json"
FP = json.loads(fpf.read_text(encoding="utf-8")) if fpf.exists() else {}


def fp_ok():
    k = bytes.fromhex(FP["key"])
    raw = base64.b64decode(FP["file_b64"])
    im = Image.open(BytesIO(raw))
    mp = FP["meta_plain"]
    return (C.decrypt(FP["meta"], k) == mp and b"".join(C.decrypt_raw(x, k) for x in FP["parts"]) == raw and hashlib.sha256(raw).hexdigest() == mp["sha256"]
            and mp["n"] == len(FP["parts"]) and mp["size"] == len(raw) and mp["mime"] == "image/jpeg" and im.format == "JPEG"
            and mp["fitted"]["w"] == im.size[0] and mp["fitted"]["h"] == im.size[1] and mp["fitted"]["from_bytes"] > mp["size"] and set(mp["fitted"]) == {"w", "h", "from_bytes"})


fp10, efp = attempt(fp_ok)
T.check("FO10 fixture file-parts-fitted.json: meta opens with the test key to its plain with fitted {w, h, from_bytes}, the parts join to the JPEG (sha256)", fp10 is True, efp)
keys = ("relay.cmd_file_ready_fitted", "relay.cmd_file_cannot_reduce")
T.check("FO10 the new messages in it and en, the file ones the same in both (the app reads them)",
        all(k in IT and k in EN and IT[k] == EN[k] for k in keys) and IT.get("relay.cmd_file_too_large") == EN.get("relay.cmd_file_too_large"),
        str([k for k in keys if k not in IT or k not in EN]))

T.finish()
