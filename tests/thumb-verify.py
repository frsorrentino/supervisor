#!/usr/bin/env python3
"""Le anteprime delle consegne di Verifica (11/11/2026, supervisor-anteprime-documenti-11-11, contratto 1.136).

TH1 testo (md): le prime righe, al piu' TEXT_LINES e TEXT_MAX caratteri, kind text
TH2 PDF: la prima pagina in JPEG largo 480 px, sotto 30 KB (con pdftoppm); senza, kind none why no_tool
TH3 docx: soffice verso PDF e poi pdftoppm (con soffice); senza, none no_tool
TH4 PNG: rimpicciolito con PIL in JPEG
TH5 cache: la seconda richiesta non rifa' niente; un file cambiato si rifa'
TH6 un file sparito → none missing; una consegna di un altro computer → none remote; un tipo senza anteprima → none type
TH7 op thumb del relay: l'id di una consegna da' l'anteprima; un id sconosciuto e' un errore; con l'etag avuto → unchanged
TH8 lo scan dei risultati prepara le anteprime che mancano, al piu' tre per giro
TH10 un filmato (27/12, supervisor-miniature-filmati-27-12): un fotogramma non nero con le misure delle altre, anche se a un
     terzo della durata e' nero; tutto nero resta un'immagine; senza ffmpeg none no_tool
TH11 una bozza HTML: l'immagine della stessa consegna; senza, la piu' vicina della stessa sessione entro due minuti; senza, type
TH12 la cache: un «type» tenuto da prima della 0.8.285 si rifa'; la bozza si rifa' quando arriva la sua immagine
TH13 lo scan prepara anche i filmati non visti; un'immagine animata non da' il primo fotogramma nero
TH14 un'immagine molto alta: la parte alta, larga 480; quella stretta tenuta da prima si rifa', una volta sola
TH15 il file sparisce: l'anteprima gia' fatta (immagine, testo, bozza rimasta senza immagine) si restituisce e non si riscrive,
     ne' alla richiesta ne' nello scan; senza niente in cache resta none missing
TH16 lo scan prepara anche una consegna recente gia' vista, non una vista e vecchia
TH17 un'immagine che a 480 non sta in 30 KB scende di qualita' e poi di larghezza; una fatta a 240 dalla versione di prima si rifa' se
     il file c'e', resta se e' sparito
TH18 la copertina (27/12, supervisor-miniatura-grande-27-12): larga e alta al piu' 1080, la parte alta, mai ingrandita, sotto 60 KB,
     con size «cover»; PDF e filmati anche senza PIL, in JPEG
TH19 l'op con «<id>:cover»: la copertina e la piccola non si toccano, ognuna con la sua cache; id sconosciuto rifiutato; lo scan non
     ne prepara; file sparito: resta quella fatta, altrimenti none missing
TH9 gli esempi di cmd-result-sample …1360 (image), …1361 (text), …1362 (none), …1363 (id sconosciuto) hanno i campi del codice
"""
import base64
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
home = tmp / "home"
(home / ".claude").mkdir(parents=True)
rd = tmp / "relay"
rd.mkdir()
cfg = tmp / "c.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(tmp / "s"), "workspace": {"root": str(home)},
                           "accounts": {"p": {"config_dir": str(home / ".claude")}}, "default_account": "p", "relay": {"dir": str(rd)}}))
os.environ.update({"CC_SUPERVISOR_CONFIG": str(cfg), "HOME": str(home), "CM_HOME": str(home), "CM_RELAY_NO_PUSH": "1"})


def load(name, tag):
    sp = importlib.util.spec_from_file_location(tag, T.SCRIPTS / f"{name}.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


TH = load("cm-thumb", "cm_thumb_t")
docs = tmp / "docs"
docs.mkdir()

# un PDF di una pagina, scritto a mano (niente strumenti per crearlo)
PDF = (b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
       b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>endobj\n"
       b"4 0 obj<</Length 44>>stream\nBT /F1 36 Tf 72 700 Td (Preventivo) Tj ET\nendstream endobj\n"
       b"5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj\n"
       b"trailer<</Root 1 0 R>>\n%%EOF\n")
pdf = docs / "PREV-2026-034.pdf"
pdf.write_bytes(PDF)
md = docs / "nota.md"
md.write_text("\n".join(f"riga {i} " + "x" * 80 for i in range(1, 40)))
docx = docs / "determina.docx"
with zipfile.ZipFile(docx, "w") as z:
    z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
               '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
               '<Default Extension="xml" ContentType="application/xml"/>'
               '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
    z.writestr("_rels/.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
               '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
    z.writestr("word/document.xml", '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
               '<w:body><w:p><w:r><w:t>Determina di affidamento</w:t></w:r></w:p></w:body></w:document>')
png = docs / "home.png"
try:
    from PIL import Image
    Image.new("RGB", (1200, 800), (30, 120, 200)).save(png)
    HAVE_PIL = True
except ImportError:
    HAVE_PIL = False
HAVE_PDFTOPPM, HAVE_SOFFICE = bool(TH._tool("pdftoppm")), bool(TH._tool("soffice") or TH._tool("libreoffice"))


def item(rid, path, **kw):
    return dict({"id": rid, "path": str(path), "host": "local", "kind": "document", "at": int(time.time())}, **kw)


def img_ok(t):
    if t.get("kind") != "image":
        return False
    data = base64.b64decode(t["data"])
    return data[:2] == b"\xff\xd8" and len(data) <= TH.MAX_BYTES and t.get("width") and t["width"] <= TH.WIDTH and t.get("mime") == "image/jpeg"


# TH1
t1 = TH.thumb(item("aaaa000000000001", md))
T.check("TH1 text: the first lines, at most TEXT_LINES and TEXT_MAX characters, kind text",
        t1["kind"] == "text" and t1["text"].startswith("riga 1 ") and len(t1["text"]) <= TH.TEXT_MAX and t1["text"].count("\n") < TH.TEXT_LINES
        and set(t1) == {"id", "path", "at", "kind", "text"}, json.dumps(t1)[:200])
# TH2
t2 = TH.thumb(item("aaaa000000000002", pdf))
T.check(f"TH2 PDF: the first page as a JPEG 480 px wide and under 30 KB (pdftoppm {'present' if HAVE_PDFTOPPM else 'missing: none no_tool'})",
        (img_ok(t2) and t2["width"] == 480) if HAVE_PDFTOPPM else (t2["kind"] == "none" and t2["why"] == "no_tool"), json.dumps({k: v for k, v in t2.items() if k != "data"}))
# TH3
t3 = TH.thumb(item("aaaa000000000003", docx))
T.check(f"TH3 docx: soffice to PDF, then the first page (soffice {'present' if HAVE_SOFFICE else 'missing: none no_tool'})",
        img_ok(t3) if (HAVE_SOFFICE and HAVE_PDFTOPPM) else (t3["kind"] == "none" and t3["why"] == "no_tool"), json.dumps({k: v for k, v in t3.items() if k != "data"}))
# TH4
if HAVE_PIL:
    t4 = TH.thumb(item("aaaa000000000004", png, kind="image"))
    T.check("TH4 PNG: made smaller with PIL, a JPEG under 30 KB, 480 px wide keeping the ratio", img_ok(t4) and t4["width"] == 480 and t4["height"] == 320,
            json.dumps({k: v for k, v in t4.items() if k != "data"}))
# TH5
cf = rd / "thumbs" / "aaaa000000000001.json"
m0 = cf.stat().st_mtime_ns
time.sleep(0.05)
t5 = TH.thumb(item("aaaa000000000001", md))
same = cf.stat().st_mtime_ns == m0
time.sleep(1.1)
md.write_text("nuova prima riga\nseconda")
t5b = TH.thumb(item("aaaa000000000001", md))
T.check("TH5 cache: the second request makes nothing again; a changed file is made again",
        same and t5 == t1 and t5b["text"] == "nuova prima riga\nseconda", f"{same} {t5b.get('text')}")
# TH6
t6a = TH.thumb(item("aaaa000000000006", docs / "sparito.pdf"))
t6b = TH.thumb(item("aaaa000000000007", pdf, host="win"))
(docs / "x.bin").write_bytes(b"\0" * 10)
t6c = TH.thumb(item("aaaa000000000008", docs / "x.bin"))
T.check("TH6 a missing file → none missing; another computer's delivery → none remote; a type with no preview → none type",
        (t6a["kind"], t6a["why"], t6b["kind"], t6b["why"], t6c["kind"], t6c["why"]) == ("none", "missing", "none", "remote", "none", "type"), f"{t6a} {t6b} {t6c}")

# TH7 — op thumb del relay, con un indice dei risultati vero
RS = load("cm-results", "cm_results_t")
idx = {"v": 1, "created": time.time(), "scan_at": time.time(), "items": {}}
for rid, path, kind in (("bbbb000000000001", md, "document"), ("bbbb000000000002", pdf, "document")):
    idx["items"][rid] = {"id": rid, "sid": "s", "tool_id": rid, "session": "preventivi", "host": "local", "project": "p", "key": rid, "title": "t",
                         "title_key": "t", "kind": kind, "mime": None, "path": str(path), "size": os.path.getsize(path), "mtime": None,
                         "at": int(time.time()), "duration_s": None, "version": 1, "changed": None, "caption": None, "files": [], "seen_at": None, "notes": []}
(rd / "results.json").write_text(json.dumps(idx))
RL = load("cm-relay", "cm_relay_thumb")
RL.CFG["language"] = "en"   # i testi del contratto sono in inglese
r_ok = RL.run_cmd({"id": "c1", "op": "thumb", "arg": "bbbb000000000001", "device": "web", "by": "x"})
r_un = RL.run_cmd({"id": "c2", "op": "thumb", "arg": "bbbb000000000001", "device": "web", "by": "x", "etag": r_ok.get("etag")})
r_no = RL.run_cmd({"id": "c3", "op": "thumb", "arg": "ffff000000000000", "device": "web", "by": "x"})
T.check("TH7 op thumb: a delivery's id gives its preview with etag; the same etag back → unchanged; an unknown id is an error; a slow read",
        r_ok["ok"] and json.loads(r_ok["text"])["kind"] == "text" and r_ok.get("etag") and r_un.get("unchanged") is True and r_un["text"] == ""
        and r_no["ok"] is False and "thumb" in RL.PASSIVE_OPS and "thumb" in RL.SLOW_READ_OPS and "thumb" in RL.OPS, f"{r_ok} {r_un} {r_no}")

# TH8 — lo scan prepara
shutil.rmtree(rd / "thumbs")
many = [item(f"cccc00000000000{i}", md) for i in range(5)]
n8 = TH.prepare(many)
made = sorted(p.stem for p in (rd / "thumbs").glob("*.json"))
n8b = TH.prepare(many)
T.check("TH8 the results scan prepares the missing previews, at most three per round; the next round the rest",
        n8 == 3 and len(made) == 3 and n8b == 2 and len(list((rd / "thumbs").glob("*.json"))) == 5, f"{n8} {made} {n8b}")

# TH10-TH13 — filmati e bozze HTML (supervisor-miniature-filmati-27-12)
FF = TH._tool("ffmpeg")
film, dark = docs / "giro.mp4", docs / "buio.mp4"
if FF:
    for out, black in ((film, "lt(t,1.2)"), (dark, "gte(t,0)")):   # tre secondi: a un terzo (1,0 s) e' nero, a meta' no
        subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=1280x720:d=3:r=10", "-vf",
                        f"drawbox=c=black:t=fill:enable='{black}'", "-c:v", "mpeg4", str(out)], stdin=subprocess.DEVNULL, timeout=60)
else:
    film.write_bytes(b"x")
    dark.write_bytes(b"x")


def light(t):
    """La luminosita' media (0-255) di un'anteprima; -1 se non e' un'immagine o manca PIL."""
    if t.get("kind") != "image" or not HAVE_PIL:
        return -1
    px = list(Image.open(io.BytesIO(base64.b64decode(t["data"]))).convert("L").tobytes())
    return sum(px) / len(px)


t10, t10d = TH.make(item("dddd000000000001", film, kind="video", duration_s=3.0)), TH.make(item("dddd000000000002", dark, kind="video", duration_s=3.0))
tool = TH._tool
TH._tool = lambda n: None if n == "ffmpeg" else tool(n)
t10n = TH.make(item("dddd000000000001", film, kind="video"))
TH._tool = tool
T.check(f"TH10 a video: a frame that is not black, 480 px wide and under 30 KB, though at a third it is black; all black is still an image; without ffmpeg none no_tool (ffmpeg {'present' if FF else 'missing'})",
        (t10n["kind"], t10n.get("why")) == ("none", "no_tool")
        and ((img_ok(t10) and (t10["width"], t10["height"]) == (480, 270) and (light(t10) > 60 or not HAVE_PIL) and img_ok(t10d)) if FF else t10.get("why") == "no_tool"),
        f"{light(t10)} {[{k: v for k, v in x.items() if k != 'data'} for x in (t10, t10d, t10n)]}")

now = int(time.time())
page, lone = docs / "tele.html", docs / "sola.html"
page.write_text("<p>tele</p>")
lone.write_text("<p>sola</p>")
idx = {"v": 1, "created": now, "scan_at": now, "items": {}}


def deliver(rid, path, sid, at, files=()):
    idx["items"][rid] = item(rid, path, sid=sid, at=at, kind="mockup", files=[{"path": str(p)} for p in files], seen_at=None)
    (rd / "results.json").write_text(json.dumps(idx))
    return idx["items"][rid]


if HAVE_PIL:
    tall, wide = docs / "tele.png", docs / "altra.png"
    Image.new("RGB", (600, 1200), (200, 60, 60)).save(tall)
    Image.new("RGB", (1200, 300), (60, 200, 60)).save(wide)
    a = deliver("eeee000000000001", page, "s1", now, files=[docs / "stile.css", wide, tall])
    b = deliver("eeee000000000002", page, "s2", now)
    c = deliver("eeee000000000003", lone, "s3", now)
    old = rd / "thumbs" / "eeee000000000002.json"
    old.write_text(json.dumps({"id": b["id"], "path": str(page), "at": 1, "kind": "none", "why": "type", "sig": TH._sig(page)}))
    before = TH.thumb(b)
    deliver("eeee000000000004", wide, "s2", now - 90)
    deliver("eeee000000000005", tall, "s2", now + 2)
    deliver("eeee000000000006", wide, "s3", now + 600)   # dopo dieci minuti: un'altra cosa
    deliver("eeee000000000007", wide, "s9", now)         # un'altra sessione
    ta, tb, tc = TH.thumb(a), TH.thumb(b), TH.thumb(c)
    T.check("TH11 an HTML draft: the first image of the same delivery, else the nearest of the same session within two minutes, else type",
            img_ok(ta) and (ta["width"], ta["height"]) == (480, 120) and img_ok(tb) and (tb["width"], tb["height"]) == (480, 960)
            and tb["path"] == str(page) and (tc["kind"], tc.get("why")) == ("none", "type"), str([{k: v for k, v in x.items() if k != "data"} for x in (ta, tb, tc)]))
    old = rd / "thumbs" / "dddd000000000001.json"
    old.write_text(json.dumps({"id": "dddd000000000001", "path": str(film), "at": 1, "kind": "none", "why": "type", "sig": TH._sig(film)}))
    t12 = TH.thumb(item("dddd000000000001", film, kind="video", duration_s=3.0))
    T.check("TH12 the cache: a video kept as «type» by an older version is made again, and a draft when its image arrives",
            before.get("why") == "type" and tb["kind"] == "image" and (t12["kind"] == "image" if FF else t12.get("why") == "no_tool"), f"{before} {t12.get('kind')} {t12.get('why')}")
    anim = docs / "entrata.gif"
    fr = [Image.new("RGB", (300, 200), (n * 40, n * 40, n * 40)) for n in range(6)]
    fr[0].save(anim, save_all=True, append_images=fr[1:], duration=100)
    t13 = TH.make(item("dddd000000000009", anim, kind="image"))
    idx["items"] = {"dddd000000000003": item("dddd000000000003", film, sid="s1", kind="video", duration_s=3.0, seen_at=None, files=[], key="k", version=1)}
    (rd / "results.json").write_text(json.dumps(idx))
    RS.scan(live=[])
    T.check("TH13 the scan prepares the videos not seen yet; an animated image gives a frame at a third, not the first black one",
            (rd / "thumbs" / "dddd000000000003.json").exists() and light(t13) > 60, f"{light(t13)}")

if HAVE_PIL:
    longp = docs / "proposta.png"
    im = Image.new("RGB", (600, 9000), (20, 20, 20))
    im.paste((240, 240, 240), (0, 0, 600, 1200))   # chiara solo la parte alta
    im.save(longp)
    keep = rd / "thumbs" / "dddd000000000010.json"
    keep.write_text(json.dumps({"id": "dddd000000000010", "path": str(longp), "at": 1, "kind": "image", "mime": "image/jpeg", "data": "", "width": 21, "height": 480, "sig": TH._sig(longp)}))
    t14 = TH.thumb(item("dddd000000000010", longp, kind="image"))
    m14 = keep.stat().st_mtime_ns
    TH.thumb(item("dddd000000000010", longp, kind="image"))
    T.check("TH14 a very tall image: its top, 480 px wide; the thin one kept by an older version is made again, once",
            img_ok(t14) and (t14["width"], t14["height"]) == (480, 960) and light(t14) > 220 and keep.stat().st_mtime_ns == m14, f"{t14.get('width')}x{t14.get('height')} {light(t14)}")

note = docs / "appunti.md"
note.write_text("prima riga")
gone, kept = [item("ffff000000000001", note)], {}
if HAVE_PIL:
    shot, side, draft = docs / "scatto.png", docs / "bozza.png", docs / "bozza.html"
    for p in (shot, side):
        Image.new("RGB", (400, 300), (90, 90, 200)).save(p)
    draft.write_text("<p>bozza</p>")
    idx["items"] = {}
    gone += [item("ffff000000000002", shot, kind="image"), deliver("ffff000000000003", draft, "s5", now)]
    deliver("ffff000000000004", side, "s5", now + 1)
for x in gone:
    TH.thumb(x)
    kept[x["id"]] = (rd / "thumbs" / f"{x['id']}.json").read_bytes()
for p in [note] + ([shot, side] if HAVE_PIL else []):
    p.unlink()
after = [TH.thumb(x) for x in gone]
TH.prepare(gone)
T.check("TH15 the file is gone: the preview already made is given and not written over, by a request or by the scan; with nothing kept, none missing",
        [a["kind"] for a in after] == ["text", "image", "image"][:len(gone)] and all("sig" not in a for a in after)
        and all((rd / "thumbs" / f"{k}.json").read_bytes() == v for k, v in kept.items())
        and TH.thumb(item("ffff000000000009", note)).get("why") == "missing", str([(a["kind"], a.get("why")) for a in after]))
note.write_text("di nuovo")
idx["items"] = {k: item(k, note, sid="s", at=at, seen_at=at + 5, files=[], key=k, version=1) for k, at in (("abcd000000000001", now - 60), ("abcd000000000002", now - 3 * 86400))}
(rd / "results.json").write_text(json.dumps(idx))
RS.scan(live=[])
T.check("TH16 the scan prepares a recent delivery already seen, not an old one", [(rd / "thumbs" / f"{k}.json").exists() for k in idx["items"]] == [True, False], "")

if HAVE_PIL:
    noise = docs / "rumore.png"
    Image.frombytes("RGB", (480, 480), os.urandom(480 * 480 * 3)).save(noise)
    t17 = TH.make(item("abcd000000000011", noise, kind="image"))
    for k, p in (("abcd000000000012", png), ("abcd000000000013", docs / "mai-esistita.png")):
        (rd / "thumbs" / f"{k}.json").write_text(json.dumps({"id": k, "path": str(p), "at": 1, "kind": "image", "mime": "image/jpeg", "data": "QQ==", "width": 240, "height": 160, "sig": TH._sig(p) or "9:9"}))
    w17 = [TH.thumb(item(k, p, kind="image"))["width"] for k, p in (("abcd000000000012", png), ("abcd000000000013", docs / "mai-esistita.png"))]
    T.check("TH17 an image too heavy at 480 goes down in quality, then in width; one made at 240 by an older version is made again only if its file is there",
            img_ok(t17) and 240 <= t17["width"] < 480 and w17 == [480, 240], f"{t17.get('width')} {w17}")

# TH18-TH19 — la copertina (supervisor-miniatura-grande-27-12)
def cover_ok(t, w, h, mime=None):
    data = base64.b64decode(t.get("data") or "")
    webp = data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return (t.get("kind"), t.get("size"), t.get("width"), t.get("height")) == ("image", "cover", w, h) and 0 < len(data) <= 60 * 1024 \
        and t["mime"] == ("image/webp" if webp else "image/jpeg") and (mime is None or t["mime"] == mime)


brief = lambda x: {k: v for k, v in x.items() if k != "data"}  # noqa: E731
if HAVE_PIL:
    from PIL import features
    best = "image/webp" if features.check("webp") else "image/jpeg"
    big, small, tele = docs / "grande.png", docs / "piccola.png", docs / "telefono.png"
    Image.new("RGB", (2160, 1200), (60, 90, 200)).save(big)
    Image.new("RGB", (300, 200), (60, 90, 200)).save(small)
    im = Image.new("RGB", (540, 2400), (10, 10, 10))
    im.paste((250, 250, 250), (0, 0, 540, 1080))
    im.save(tele)
    grain = docs / "grana.png"
    Image.frombytes("RGB", (1080, 1080), os.urandom(1080 * 1080 * 3)).save(grain)
    c18 = [TH.make(item(f"abcd00000000002{n}", p, kind="image"), cover=True) for n, p in enumerate((big, small, tele, grain))]
    T.check("TH18 the cover of an image: at most 1080 by 1080, its top, never enlarged, under 60 KB; a heavy one goes down in quality, then in width",
            cover_ok(c18[0], 1080, 600, best) and cover_ok(c18[1], 300, 200, best) and cover_ok(c18[2], 540, 1080, best) and light(c18[2]) > 240
            and c18[3]["width"] < 1080 and cover_ok(c18[3], c18[3]["width"], c18[3]["height"], best), str([brief(x) for x in c18]))
pil, got18 = TH._have_pil, []
for has in (pil, lambda: False):
    TH._have_pil = has
    got18.append((TH.make(item("abcd000000000025", pdf), cover=True), TH.make(item("abcd000000000026", film, kind="video", duration_s=3.0), cover=True)))
TH._have_pil = pil
T.check("TH18 the cover of a PDF (the top of the page) and of a video (the same frame), with PIL and without it, as a JPEG",
        all((cover_ok(p, 1080, 1080) if HAVE_PDFTOPPM else p.get("why") == "no_tool") and (cover_ok(v, 1080, 608) if FF else v.get("why") == "no_tool") for p, v in got18)
        and all(x.get("mime") in (None, "image/jpeg") for x in got18[1]), str([[brief(x) for x in y] for y in got18]))

rid = "abcd000000000030"
leaf, covers = docs / ("foglio.png" if HAVE_PIL else "foglio.md"), rd / "covers"   # senza PIL un testo: anche lui resta in cache
if HAVE_PIL:
    Image.new("RGB", (1600, 900), (60, 90, 200)).save(leaf)
else:
    leaf.write_text("prima riga")
idx["items"] = {rid: item(rid, leaf, sid="s", seen_at=None, files=[], key="k", version=1), "abcd000000000031": item("abcd000000000031", docs / "mai.pdf", sid="s", seen_at=None, files=[], key="k2", version=1)}
(rd / "results.json").write_text(json.dumps(idx))
shutil.rmtree(covers, ignore_errors=True)
RS.scan(live=[])
scanned = not covers.exists() and (rd / "thumbs" / f"{rid}.json").exists()
ask = lambda arg, **k: RL.run_cmd({"id": "c9", "op": "thumb", "arg": arg, "device": "web", "by": "x", **k})  # noqa: E731
p0, keep0 = ask(rid), (rd / "thumbs" / f"{rid}.json").read_bytes()
c0 = ask(f"{rid}:cover")
c1, bad19 = ask(f"{rid}:cover", etag=c0.get("etag")), [ask("ffff000000000000:cover"), ask(f"{rid}:huge")]
leaf.unlink()
c2, p2, none19 = ask(f"{rid}:cover"), ask(rid), json.loads(ask("abcd000000000031:cover")["text"])
j0 = json.loads(c0["text"] or "{}")
T.check("TH19 op thumb with «<id>:cover»: the same keys plus size, its own cache and etag; the small one is not touched; the scan makes none; an unknown id or another size is refused; a file that is gone keeps its cover, else none missing",
        scanned and c0["ok"] and j0.get("size") == "cover" and set(j0) - {"size"} == set(json.loads(p0["text"])) and "size" not in json.loads(p0["text"])
        and c1.get("unchanged") is True and [b["ok"] for b in bad19] == [False, False] and bad19[0]["text"] == r_no["text"]
        and p2["text"] == p0["text"] and (rd / "thumbs" / f"{rid}.json").read_bytes() == keep0 and none19.get("why") == "missing" and none19.get("size") == "cover"
        and c2["text"] == c0["text"] and (cover_ok(j0, 1080, 608) if HAVE_PIL else j0["kind"] == "text"), f"{scanned} {brief(j0)} {bad19} {none19}")

# TH9 — gli esempi del contratto
SAMPLE = json.loads((T.ROOT / "tests" / "fixtures" / "relay" / "cmd-result-sample.json").read_text())
res = {r["id"].split("-")[1]: r for r in SAMPLE["result"]}
cmds = {c["id"].split("-")[1]: c for c in SAMPLE["cmd"]}
try:
    b60, b61, b62 = (json.loads(res[k]["text"]) for k in ("1360", "1361", "1362"))
except (KeyError, ValueError):
    b60 = b61 = b62 = {}
T.check("TH9 the samples …1360 (image), …1361 (text), …1362 (none), …1363 (unknown id): op thumb, the code's fields, the etag of the text, the error as the code says it",
        [cmds.get(k, {}).get("op") for k in ("1360", "1361", "1362", "1363")] == ["thumb"] * 4
        and set(b60) == {"id", "path", "at", "kind", "mime", "data", "width", "height"} and b60.get("kind") == "image"
        and base64.b64decode(b60.get("data") or "")[:2] == b"\xff\xd8"
        and set(b61) == set(t1) and set(b62) == {"id", "path", "at", "kind", "why"} and b62.get("why") in ("no_tool", "missing", "remote", "type")
        and all(res[k]["etag"] == RL.etag_of(res[k]["text"]) for k in ("1360", "1361", "1362"))
        and res["1363"]["ok"] is False and res["1363"]["text"] == r_no["text"].replace("ffff000000000000", cmds["1363"]["arg"]),
        f"{sorted(b60)} {sorted(b62)} {res.get('1363')}")
T.rm(tmp)
T.finish()
