#!/usr/bin/env python3
"""cm-thumb — l'anteprima di una consegna di «Verifica», fatta dal relay (11/11/2026, supervisor-anteprime-documenti-11-11:
nell'app i documenti mostravano solo l'icona generica; scaricare il file intero sul telefono per l'anteprima peserebbe su
Firebase).

Una per consegna (l'id dell'indice dei risultati, cm-results), creata una volta e tenuta in <relay.dir>/thumbs/<id>.json;
si rifa' solo se il file sul disco cambia (dimensione o data); se il file sparisce resta quella che c'e'. Forme:
  image  {kind, mime: image/jpeg, data (base64), width, height}  JPEG largo al piu' WIDTH px, sotto MAX_BYTES
         PDF: la prima pagina con pdftoppm; documenti d'ufficio: soffice --headless verso PDF, poi pdftoppm;
         immagini: rimpicciolite con PIL; su macOS, se mancano gli altri, qlmanage -t
         filmati (27/12, supervisor-miniature-filmati-27-12): un fotogramma a un terzo della durata, o il primo non nero
         fra altri punti, con ffmpeg; bozze HTML: l'immagine che le accompagna (cm-results.image_beside)
  text   {kind, text}  le prime righe (al piu' TEXT_LINES righe e TEXT_MAX caratteri) di txt, md, csv, json, log
  none   {kind, why}  niente strumento adatto, file sparito, consegna di un altro computer, tipo senza anteprima
Sempre con id, path, at (quando e' stata fatta). Solo file dell'indice dei risultati: mai un percorso scelto da fuori.
Gli strumenti girano con nice, un tempo massimo ciascuno e in una cartella temporanea che poi si toglie.

La copertina (27/12/2026, supervisor-miniatura-grande-27-12): thumb(x, cover=True), con size "cover" in piu'. Larga e alta al
piu' COVER px, la parte alta, mai ingrandita, sotto COVER_BYTES, WebP con PIL e altrimenti JPEG. Solo su richiesta e in una
cartella sua, <relay.dir>/covers: l'anteprima piccola non si tocca.

Uso: cm-thumb.py ID [--cover] [--json]   (la CLI per le prove; il relay chiama thumb())
"""
import base64
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WIDTH = 480                   # 27/12: due per riga sul telefono sono quasi 490 pixel, a 240 si vedevano sfocate
NARROWER = (WIDTH, 400, 320, 240)   # quando a WIDTH non sta in MAX_BYTES nemmeno alla qualita' piu' bassa
MAX_BYTES = 30 * 1024
COVER = 1080
COVER_NARROWER = (COVER, 900, 720, 540)
COVER_BYTES = 60 * 1024
TEXT_LINES = 20
TEXT_MAX = 1200
TOOL_TIMEOUT_S = 60
PDF_EXT = {"pdf"}
OFFICE_EXT = {"doc", "docx", "odt", "rtf", "xls", "xlsx", "ods", "ppt", "pptx", "odp"}
TEXT_EXT = {"txt", "md", "csv", "json", "log", "tsv", "yaml", "yml"}
IMAGE_EXT = {"png", "jpg", "jpeg", "webp", "gif", "bmp"}
VIDEO_EXT = {"mp4", "webm", "mov", "m4v", "mkv"}
HTML_EXT = {"html", "htm"}
FRAME_AT = (1 / 3, 1 / 2, 2 / 3, 1 / 6, 5 / 6, 0)   # dove cercare un fotogramma non nero, in frazioni della durata
DARK_LUMA, LIT_SHARE = 40, 0.02                     # nero: meno del 2% dei punti sopra questa luminosita' (0-255)


def _load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cm = _load("cm-config")
CFG = cm.load(warn=False)


def cache_dir(cover=False):
    d = Path(cm.expand((CFG.get("relay") or {}).get("dir") or "~/.cc-supervisor/relay")) / ("covers" if cover else "thumbs")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _ext(path):
    name = os.path.basename(str(path))
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def _tool(name):
    for c in (shutil.which(name), f"/usr/bin/{name}", f"/usr/local/bin/{name}", f"/opt/homebrew/bin/{name}",
              "/Applications/LibreOffice.app/Contents/MacOS/soffice" if name == "soffice" else ""):
        if c and os.access(c, os.X_OK):
            return c
    return None


def _run(cmd, cwd=None):
    try:
        return subprocess.run(["nice", "-n", "19"] + cmd, capture_output=True, timeout=TOOL_TIMEOUT_S, cwd=cwd,
                              stdin=subprocess.DEVNULL).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _have_pil():
    try:
        import PIL.Image  # noqa: F401
    except ImportError:
        return False
    return True


def _from_image(src, cover=False):
    """(bytes, w, h, mime): un JPEG largo al piu' WIDTH, sotto MAX_BYTES; una copertina in WebP se PIL lo sa fare. None senza PIL."""
    try:
        from PIL import Image, features
    except ImportError:
        return None
    try:
        im = Image.open(src)
        if getattr(im, "n_frames", 1) > 1:   # animata: a un terzo come i filmati, la prima e' spesso vuota
            im.seek(im.n_frames // 3)
        im.load()
    except Exception:   # noqa: BLE001 — un'immagine che non si apre non ha anteprima
        return None
    if im.mode not in ("RGB", "L"):
        bg = Image.new("RGB", im.size, (255, 255, 255))
        try:
            bg.paste(im, mask=im.convert("RGBA").split()[-1])
        except Exception:   # noqa: BLE001
            bg = im.convert("RGB")
        im = bg
    # una pagina lunghissima si stringerebbe a 15 px di larghezza: la parte alta, due volte la larghezza o COVER px finiti
    top = round(im.size[0] * COVER / min(im.size[0], COVER)) if cover else im.size[0] * 2
    if im.size[1] > top:
        im = im.crop((0, 0, im.size[0], top))
    webp = cover and features.check("webp")
    for width in COVER_NARROWER if cover else NARROWER:
        im.thumbnail((width, COVER if cover else width * 2))
        for q in (72, 60, 45, 30) if cover else (75, 60, 45, 30):
            buf = io.BytesIO()
            if webp:
                im.save(buf, "WEBP", quality=q)
            else:
                im.save(buf, "JPEG", quality=q, optimize=True)
            if buf.tell() <= (COVER_BYTES if cover else MAX_BYTES):
                return buf.getvalue(), im.size[0], im.size[1], "image/webp" if webp else "image/jpeg"
    return None


def _jpeg_size(data):
    """(w, h) dall'intestazione di un JPEG, senza PIL."""
    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF:
            return None, None
        marker, length = data[i + 1], int.from_bytes(data[i + 2:i + 4], "big")
        if marker in (0xC0, 0xC1, 0xC2):
            return int.from_bytes(data[i + 7:i + 9], "big"), int.from_bytes(data[i + 5:i + 7], "big")
        i += 2 + length
    return None, None


def _pdf_first_page(pdf, tmp, cover=False):
    """La prima pagina di un PDF in JPEG con pdftoppm. (bytes, w, h, mime) o None."""
    exe = _tool("pdftoppm")
    if not exe:
        return None
    out = os.path.join(tmp, "page")
    if cover and _have_pil():   # una resa sola, senza perdita; peso e formato li decide _from_image
        ok = _run([exe, "-f", "1", "-l", "1", "-png", "-scale-to-x", str(COVER), "-scale-to-y", "-1", "-x", "0", "-y", "0", "-W", str(COVER), "-H", str(COVER), str(pdf), out])
        got = sorted(Path(tmp).glob("page*.png"))
        return _from_image(got[0], cover) if ok and got else None
    for width, q in [(w, q) for w in (COVER_NARROWER if cover else NARROWER) for q in (70, 50, 35)]:
        # larga `width`, e di una pagina molto alta solo la parte alta (-H taglia, non aggiunge bordi)
        if not _run([exe, "-f", "1", "-l", "1", "-jpeg", "-jpegopt", f"quality={q}", "-scale-to-x", str(width), "-scale-to-y", "-1",
                     "-x", "0", "-y", "0", "-W", str(width), "-H", str(width if cover else width * 2), str(pdf), out]):
            return None
        got = sorted(Path(tmp).glob("page*.jpg"))
        if not got:
            return None
        data = got[0].read_bytes()
        got[0].unlink()
        if len(data) <= (COVER_BYTES if cover else MAX_BYTES):
            return (data, *_jpeg_size(data), "image/jpeg")
    return None


def _office_to_pdf(src, tmp):
    exe = _tool("soffice") or _tool("libreoffice")
    if not exe:
        return None
    # un profilo suo: soffice con un'altra istanza aperta (l'utente) non convertirebbe niente
    prof = Path(tmp) / "lo-profile"
    if not _run([exe, f"-env:UserInstallation=file://{prof}", "--headless", "--convert-to", "pdf", "--outdir", tmp, str(src)]):
        return None
    got = [p for p in Path(tmp).glob("*.pdf")]
    return got[0] if got else None


def _quicklook(src, tmp, cover=False):
    """macOS: l'anteprima di Quick Look (qlmanage -t), poi in JPEG con PIL."""
    exe = _tool("qlmanage")
    if not exe or not _run([exe, "-t", "-s", str((COVER if cover else WIDTH) * 2), "-o", tmp, str(src)]):
        return None
    got = sorted(Path(tmp).glob("*.png"))
    return _from_image(got[0], cover) if got else None


def _lit(exe, jpg, tmp):
    """Quanta parte del fotogramma non e' nera (0-1), dalla copia grigia 32x32 fatta da ffmpeg: PIL non serve."""
    raw = os.path.join(tmp, "gray.raw")
    if not _run([exe, "-v", "error", "-y", "-i", jpg, "-vf", "scale=32:32,format=gray", "-f", "rawvideo", raw]):
        return 0.0
    px = Path(raw).read_bytes()
    return sum(v > DARK_LUMA for v in px) / len(px) if px else 0.0


def _video_frame(src, seconds, tmp, cover=False):
    """Un fotogramma in JPEG: a un terzo, o il primo non nero degli altri punti; tutti neri, il piu' chiaro. (bytes, w, h, mime) o None."""
    exe = _tool("ffmpeg")
    if not exe:
        return None
    probe = _tool("ffprobe")
    if probe:   # la durata del file di adesso: quella dell'indice e' di quando e' stato consegnato
        try:
            p = subprocess.run([probe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(src)],
                               capture_output=True, text=True, timeout=TOOL_TIMEOUT_S, stdin=subprocess.DEVNULL)
            seconds = float(p.stdout.split()[0])
        except (OSError, ValueError, IndexError, subprocess.SubprocessError):
            pass
    out = os.path.join(tmp, "frame.jpg")
    widths = COVER_NARROWER if cover else NARROWER

    def grab(at, q, width=WIDTH, out=out):
        if os.path.exists(out):
            os.unlink(out)
        size = f"scale='min({width},iw)':-2,crop=iw:'min({COVER},ih)':0:0" if cover else f"scale='min({width},iw)':'min({width * 2},ih)':force_original_aspect_ratio=decrease"
        ok = _run([exe, "-v", "error", "-y", "-ss", f"{at:.3f}", "-i", str(src), "-frames:v", "1", "-an", "-vf", size, "-q:v", str(q), out])
        return ok and os.path.exists(out) and os.path.getsize(out) > 0

    best = None
    for at in sorted({f * float(seconds or 0) for f in FRAME_AT}, key=[f * float(seconds or 0) for f in FRAME_AT].index):
        if not grab(at, 4):
            continue
        lit = _lit(exe, out, tmp)
        if best is None or lit > best[0]:
            best = (lit, at)
        if lit >= LIT_SHARE:
            break
    if cover and best and _have_pil():
        png = os.path.join(tmp, "frame.png")
        return _from_image(png, cover) if grab(best[1], 1, COVER, png) else None
    for width, q in [(w, q) for w in widths for q in (4, 8, 14, 24)] if best else ():
        if grab(best[1], q, width) and os.path.getsize(out) <= (COVER_BYTES if cover else MAX_BYTES):
            data = Path(out).read_bytes()
            return (data, *_jpeg_size(data), "image/jpeg")
    return None


def _text_head(src):
    try:
        with open(src, "r", errors="replace") as f:
            lines = []
            for _ in range(TEXT_LINES):
                line = f.readline()
                if not line:
                    break
                lines.append(line.rstrip("\n"))
    except OSError:
        return None
    text = "\n".join(lines)
    return text[:TEXT_MAX]


_CF = None


def _src(path):
    """Il file da leggere: l'originale, o la sua copia se non c'e' piu' (cm-chat-files.py, 31/12). None se mancano tutti e due."""
    global _CF
    if os.path.isfile(path or ""):
        return path
    _CF = _CF or _load("cm-chat-files")
    copy = _CF.kept(path)
    return str(copy[0]) if copy else None


def _sig(path):
    try:
        st = os.stat(_src(path) or path)
        return f"{st.st_size}:{int(st.st_mtime)}"
    except OSError:
        return None


def _beside(item):
    """Per una bozza HTML l'immagine che l'accompagna (cm-results.image_beside), altrimenti None."""
    return _load("cm-results").image_beside(item) if _ext(item.get("path") or "") in HTML_EXT else None


def _item_sig(item, beside, cover=False):
    """La firma della cache. Tranne che per i testi porta la larghezza: quelle fatte piu' strette, e i «type» dei filmati di prima,
    si rifanno se il file c'e' ancora. Una bozza si rifa' quando arriva la sua immagine (un secondo dopo, in una consegna a parte)."""
    path = item.get("path") or ""
    sig = _sig(path)
    if not sig or _ext(path) in TEXT_EXT:
        return sig
    return f"{sig}:{COVER if cover else WIDTH}" + (f":{beside}:{_sig(beside)}" if beside else "")


def make(item, beside=None, cover=False):
    """L'anteprima di una consegna (una voce dell'indice dei risultati). Non legge ne' scrive la cache."""
    rid, path = item.get("id"), item.get("path") or ""
    base = {"id": rid, "path": path, "at": int(time.time()), **({"size": "cover"} if cover else {})}
    if item.get("host") not in (None, "", "local"):
        return dict(base, kind="none", why="remote")
    src = _src(path)
    if not src:
        return dict(base, kind="none", why="missing")
    ext, name = _ext(path), os.path.basename(path)
    if ext in TEXT_EXT:
        text = _text_head(src)
        return dict(base, kind="text", text=text) if text is not None else dict(base, kind="none", why="unreadable")
    tmp = tempfile.mkdtemp(prefix="cm-thumb-")
    try:
        got = None
        if src != path:   # la copia non ha il nome: ai programmi che guardano l'estensione si da' un collegamento che ce l'ha
            os.mkdir(os.path.join(tmp, "copia"))
            path = os.path.join(tmp, "copia", name)
            os.symlink(src, path)
        if ext in IMAGE_EXT:
            got = _from_image(path, cover)
        elif ext in PDF_EXT:
            got = _pdf_first_page(path, tmp, cover)
        elif ext in OFFICE_EXT:
            pdf = _office_to_pdf(path, tmp)
            got = _pdf_first_page(pdf, tmp, cover) if pdf else None
        elif ext in VIDEO_EXT:
            got = _video_frame(path, item.get("duration_s"), tmp, cover)
        elif beside:
            got = _from_image(_src(beside) or beside, cover)
        if got is None and sys.platform == "darwin" and (ext in IMAGE_EXT | PDF_EXT | OFFICE_EXT):
            got = _quicklook(path, tmp, cover)
        if got is None:
            kind_known = ext in IMAGE_EXT | PDF_EXT | OFFICE_EXT | VIDEO_EXT or beside
            return dict(base, kind="none", why="no_tool" if kind_known else "type")
        data, w, h, mime = got
        return dict(base, kind="image", mime=mime, data=base64.b64encode(data).decode(), width=w, height=h)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def thumb(item, make_missing=True, cover=False):
    """L'anteprima dalla cache, rifatta se il file e' cambiato, tenuta se il file non c'e' piu'; con make_missing False, None se non c'e' ancora."""
    rid = str(item.get("id") or "")
    if not rid or not rid.replace("-", "").isalnum():
        return None
    p = cache_dir(cover) / f"{rid}.json"
    beside = _beside(item)
    sig = _item_sig(item, beside, cover)
    try:
        cached = json.loads(p.read_text())
        # il file (o l'immagine della bozza) non c'e' piu': l'anteprima gia' fatta e' tutto quello che resta, non si tocca
        gone = not os.path.isfile(item.get("path") or "") or (_ext(item.get("path") or "") in HTML_EXT and not beside)
        if gone and cached.get("kind") in ("image", "text"):
            cached.pop("sig", None)
            return cached
        if cached.get("sig") == sig:
            cached.pop("sig", None)
            return cached
    except (OSError, ValueError):
        pass
    if not make_missing:
        return None
    t = make(item, beside, cover)
    try:
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(t, sig=sig), ensure_ascii=False))
        os.replace(tmp, p)
    except OSError:
        pass
    return t


def has_picture(item):
    """C'e' un'immagine da mostrare? L'anteprima gia' fatta decide; senza, il file e' qui ed e' un'immagine, un filmato o una
    bozza con la sua immagine. Non ne fa nessuna."""
    t = thumb(item, make_missing=False)
    if t is not None:
        return t.get("kind") == "image"
    path = item.get("path") or ""
    return item.get("host") in (None, "", "local") and bool(_src(path)) and (_ext(path) in IMAGE_EXT | VIDEO_EXT or bool(_beside(item)))


def prepare(items, limit=3):
    """Lo scan dei risultati prepara le anteprime che mancano, al piu' `limit` per giro (dalla consegna piu' recente)."""
    done = 0
    for x in sorted(items, key=lambda v: -(v.get("at") or 0)):
        if done >= limit:
            break
        if thumb(x, make_missing=False) is None:
            thumb(x)
            done += 1
    return done


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    RS = _load("cm-results")
    x, _ = RS.get(argv[0])
    if not x:
        print(f"cm-thumb: no result {argv[0][:40]}", file=sys.stderr)
        return 1
    t = thumb(x, cover="--cover" in argv)
    if "--json" in argv:
        print(json.dumps(t, ensure_ascii=False))
    else:
        print(t["kind"], t.get("why") or "", f"{len(t.get('data') or '')} base64" if t.get("data") else (t.get("text") or "")[:120])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
