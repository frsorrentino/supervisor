"""Part of cm-relay.py: the commands the phone may run (the allow-list of OPS) and their execution.
Not a module of its own: cm-relay.py executes this file in its own namespace, at this point of its body,
so the names here share globals with cm-relay.py (the tests patch them there). Split out on 25/10/2026 to keep
every script under the 256 KiB the plugin directory reads; the code is unchanged."""

# ------------------------------------------------------------------ esecuzione dei comandi (allow-list)
def names_map():
    """nome nel contratto → nome tmux (dalla push piu' recente)."""
    return (read_json(rdir() / "last-state.json", {}).get("names") or {})


def tmux_of(session):
    return names_map().get(str(session or ""), str(session or ""))


def checkpoint(cwd):
    if not cwd or not os.path.isdir(os.path.join(cwd, ".git")):
        return None
    try:
        r = subprocess.run(["git", "-C", cwd, "stash", "create"], capture_output=True, text=True, timeout=30)
        return r.stdout.strip() or subprocess.run(["git", "-C", cwd, "rev-parse", "HEAD"], capture_output=True, text=True, timeout=30).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def turn_status(ledger, sid):
    """busy se l'ultimo evento di turno della sessione e' un prompt (o ripresa), idle se e' uno stop o non c'e'."""
    ev = [x.get("event") for x in ledger if sid and x.get("session_id") == sid and x.get("event") in ("prompt", "start", "queue-pop", "stop")]
    return "busy" if ev and ev[-1] != "stop" else "idle"


def last_sessions():
    last = read_json(rdir() / "last-state.json", {})
    return {s["name"]: s for s in (last.get("full") or last.get("state") or {}).get("sessions", [])}


def last_message(row, cap=LAST_MAX):
    """L'ultimo messaggio dell'assistente di una sessione, dal transcript, INTERO fino a `cap` caratteri (oltre,
    si taglia a fine frase: all'ascolto conta l'inizio). Testo grezzo, markdown compreso: chi legge ripulisce.
    «» se non c'e' transcript o nessun messaggio. Il registro tiene solo 600 caratteri della coda, quindi per il
    testo intero la sorgente e' il transcript (contratto 1.4, per il tasto ▶ del polso, 14/09)."""
    path = core.transcript_of(row)
    if not path:
        return ""
    try:
        size = os.path.getsize(path)
    except OSError:
        return ""
    texts = []
    # gli ultimi 512 KB bastano per un turno lungo; se non c'e' nulla si rilegge tutto il file
    for window in (512 * 1024, size):
        events, _ = core.transcript_events(path, max(0, size - window))
        texts = [e[1] for e in events if e[0] == "text" and str(e[1]).strip()]
        if texts or window >= size:
            break
    if not texts:
        return ""
    text = str(texts[-1]).strip()
    if len(text) <= cap:
        return text
    cut = text[:cap]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "), cut.rfind(".\n"))
    return (cut[:end + 1] if end > cap // 2 else cut).rstrip()


SHARE_TTL_S = 600    # 1.19: un /share/<id> che nessun comando ha letto sparisce dopo 10 minuti
# 22/11/2026 (supervisor-segnalazione-lunga-22-11): era 4000, e il 19/11 alle 16:11 una segnalazione dal telefono e' stata
# rifiutata («text too long: at most 4000 characters»). Il testo arriva alla sessione intero: cm-talk lo scrive nel
# pannello a pezzi (TMUX_CHUNK), oltre il tetto di un comando tmux. 20000 resta un argomento comodo per ssh e argv.
REPORT_TEXT_MAX = 20000
IMAGE_EXT = {"image/jpeg": "jpg", "image/png": "png"}


def share_report(cmd, tm, session):
    """1.19 (29/09): «Condividi» dal telefono — testo e/o un'immagine verso una sessione viva, con `supervisor report
    <cartella> <file|-> <testo> --session <tmux>`. L'immagine sta cifrata in /share/<arg> ({mime, data base64}) e si
    cancella sempre, riuscito o no. 1.50: `arg` puo' portare fino a S.SHARE_MULTI id separati da virgola — un solo
    messaggio alla sessione (share_multi); ogni /share/<id> si cancella comunque."""
    arg = str(cmd.get("arg") or "").strip()
    sids = [x.strip() for x in arg.split(",")] if "," in arg else ([arg] if arg else [])
    origin = report_origin(cmd)
    if origin and len(str(cmd.get("text") or "").strip()) + len(origin) + 1 <= REPORT_TEXT_MAX:
        cmd = dict(cmd, text=(str(cmd.get("text") or "").strip() + "\n" + origin).strip())
    try:
        if len(sids) > 1:
            return share_multi(cmd, tm, session, sids)
        return _share_report(cmd, tm, session, arg)
    finally:
        try:
            mark_done_now()   # 17/10: segnato prima di cancellare /share (dopo un riavvio, niente report doppio)
        except OSError:
            pass
        for sid in sids:
            share_drop(cmd, sid)


REPORT_APPS = {"android": "Android", "web": "web", "wear": "Wear OS"}


def report_origin(cmd):
    """1.141 (12/11/2026, supervisor-segnalazione-origine-12-11, chiesto da win:supervisor-app): la riga «Da: app Android
    1.2.3 · schermata Verifica» quando l'app manda `app`, `app_version`, `screen`; "" se non manda niente (come prima)."""
    app = REPORT_APPS.get(str(cmd.get("app") or "").strip().lower())
    ver = S.one_line(str(cmd.get("app_version") or ""))[:40] if isinstance(cmd.get("app_version"), str) else ""
    scr = S.one_line(str(cmd.get("screen") or ""))[:60] if isinstance(cmd.get("screen"), str) else ""
    parts = ([M("relay.report_origin_app", app=app) + (f" {ver}" if ver else "")] if app else ([ver] if ver else [])) + \
            ([M("relay.report_origin_screen", screen=scr)] if scr else [])
    return M("relay.report_origin", what=" · ".join(parts)) if parts else ""


def share_drop(cmd, sid):
    """/share/<sid> (o l'allegato della web locale) si cancella dopo l'uso, riuscito o no."""
    if re.fullmatch(r"[A-Za-z0-9_-]{1,80}", sid or ""):
        for f in film_dir().glob(f"{sid}.*"):
            f.unlink(missing_ok=True)
    if sid and cmd.get("_local"):
        if re.fullmatch(r"[A-Za-z0-9_-]{1,80}", sid):
            for ext in (".bin", ".json"):
                (local_dir("share") / f"{sid}{ext}").unlink(missing_ok=True)
    elif sid and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", sid):
        try:
            rtdb("DELETE", f"share/{sid}")
        except (urllib.error.URLError, OSError, ValueError):
            pass
        seen = read_json(rdir() / "share-seen.json", {})
        if seen.pop(sid, None) is not None:
            write_json(rdir() / "share-seen.json", seen)


def share_fetch(cmd, sid):
    """L'allegato /share/<sid> (o quello della web locale): (True, (mime, ext, bytes, meta)) — ext solo per le
    immagini di IMAGE_EXT —, o (False, ragione) come nel report di sempre. 01/01/2027 (supervisor-observe-01-01, nota 90776dbf): un
    file arrivato con 0 byte lo dice, prima era «missing or unreadable» come un tipo sbagliato o un nodo che manca."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", sid):
        return False, M("relay.cmd_report_no_image")
    blob, empty = None, False
    if (kept := film_kept(sid)):   # 1.194: un filmato gia' preso da film_words non si scarica due volte
        return True, (kept[0]["mime"], None, kept[1].read_bytes(), {"name": kept[0].get("name")})
    if cmd.get("_local"):
        # 1.35: l'allegato della web app locale, posato in chiaro da POST /api/share/<id>
        blob = read_json(local_dir("share") / f"{sid}.json", None)
        mime = str((blob or {}).get("mime") or "").strip().lower()
        ext = IMAGE_EXT.get(mime)
        try:
            data = (local_dir("share") / f"{sid}.bin").read_bytes() if blob and (ext or MIME_RE.fullmatch(mime)) else b""
            empty = bool(blob and (ext or MIME_RE.fullmatch(mime)) and not data)
        except OSError:
            data = b""
    elif isinstance(meta_doc := rtdb("GET", f"share/{sid}/meta"), dict):
        # 1.48: a pezzi, come /file della 1.34 al contrario
        ok_p, got = share_parts(sid, meta_doc)
        if not ok_p:
            return False, got
        blob, data = got
        mime = str(blob.get("mime") or "").strip().lower()
        ext = IMAGE_EXT.get(mime)
        empty = bool((ext or MIME_RE.fullmatch(mime)) and not data)
        if not (ext or MIME_RE.fullmatch(mime)):
            data = b""
    else:
        doc = rtdb("GET", f"share/{sid}")
        if isinstance(doc, dict) and len(str(doc.get("enc") or "")) > S.SHARE_MAX_BYTES:
            return False, M("relay.cmd_report_too_big", max=S.SHARE_MAX_BYTES)
        try:
            blob = C.decrypt(doc, key()) if isinstance(doc, dict) else None
            mime = str((blob or {}).get("mime") or "").strip().lower()
            ext = IMAGE_EXT.get(mime)
            data = base64.b64decode(str(blob["data"]), validate=True) if ext or MIME_RE.fullmatch(mime) else b""
            empty = bool((ext or MIME_RE.fullmatch(mime)) and not data)
        except (ValueError, KeyError, TypeError, binascii.Error):
            ext, data, mime = None, b"", ""
    if empty:
        return False, M("relay.cmd_report_empty_file")
    if not data:
        return False, M("relay.cmd_report_no_image" if ext or not mime or mime.startswith("image/") else "relay.cmd_report_no_file")
    return True, (mime, ext, data, blob or {})


def _share_report(cmd, tm, session, sid):
    text = str(cmd.get("text") or "").strip()
    if not text and not sid:
        return False, M("relay.cmd_report_empty")
    if len(text) > REPORT_TEXT_MAX:
        return False, M("relay.cmd_report_long", max=REPORT_TEXT_MAX)
    row = next((r for r in (_json_cmd("sessions", "--json", "--no-screen") or []) if (r.get("tmux") or r.get("name")) == tm), None)
    if row and row.get("host") not in (None, "", "local"):
        return share_multi(cmd, tm, session, [sid] if sid else [], row)   # 10/10: una sessione su un altro host
    if not row or not row.get("cwd") or not os.path.isdir(row["cwd"]):
        return False, M("relay.cmd_report_no_session", name=session or "?")
    img = None
    if sid:
        ok_f, got = share_fetch(cmd, sid)
        if not ok_f:
            return False, got
        mime, ext, data, blob = got
        if not ext:
            return share_file(cmd, tm, session, row, mime, data, blob.get("name"), text, sid)
        tmpd = rdir() / "share-tmp"
        tmpd.mkdir(parents=True, exist_ok=True)
        img = tmpd / f"{sid}.{ext}"
        img.write_bytes(data)
    t0 = time.time()
    claim = _claim(tm, None)
    try:
        rc, out = run_cm("report", row["cwd"], str(img) if img else "-", text or M("relay.report_image_only"), "--session", tm)
    finally:
        if img:
            img.unlink(missing_ok=True)
        if claim:
            claim.unlink(missing_ok=True)
    if rc != 0:
        return False, fail_line(out, "report failed")
    try:   # 0319ab (21:43): anche la segnalazione e' un messaggio del relay; il testo lo scrive cm-report.sh
        _load("cm-inbox").mark_origin(tm, None, t0, "relay")
    except Exception:   # noqa: BLE001 — il messaggio e' partito: l'origine e' un'informazione in piu'
        pass
    saved = next((l.split(":", 1)[1].strip() for l in out.splitlines() if l.strip().startswith(("image:", "immagine:"))), "")
    if saved:
        return True, M("relay.cmd_report_sent_image", name=session, file=os.path.relpath(saved, row["cwd"]))
    return True, M("relay.cmd_report_sent", name=session)


SHARE_PARTS_N = 50   # 1.48: /share/<id>/parts/<0..49>, as the RTDB rules


def share_parts(sid, meta_doc):
    """1.48 (09/10, asked by the app for files up to 50 MB from the phone): (True, (meta, bytes)) from /share/<sid>/meta,
    {v, enc} of {n, size, sha256, mime, name}, and /share/<sid>/parts/0..n-1, {v, enc} of the raw bytes
    (`C.encrypt_raw`; the app cuts FILE_PART_BYTES, at most SHARE_PARTS_N parts as the RTDB rules). Over S.SHARE_PARTS_MAX → «too large: <size> max <max>»
    before reading a part; a part missing or unreadable, n out of 1..SHARE_PARTS_N, more or fewer bytes than size, or
    another sha256 → «bad parts». The node goes away in share_report either way."""
    bad = (False, M("relay.cmd_report_bad_parts"))
    k_ = key()
    try:
        meta = C.decrypt(meta_doc, k_)
        n, size, sha = int(meta["n"]), int(meta["size"]), str(meta["sha256"])
    except (ValueError, KeyError, TypeError):
        return bad
    if size > S.SHARE_PARTS_MAX:
        return False, M("relay.cmd_file_too_large", size=size, max=S.SHARE_PARTS_MAX)
    if size < 0 or not 1 <= n <= SHARE_PARTS_N:
        return bad
    buf = bytearray()
    for i in range(n):
        try:
            buf += C.decrypt_raw(rtdb("GET", f"share/{sid}/parts/{i}"), k_)
        except (ValueError, TypeError):
            return bad
        if len(buf) > size:
            return bad
    if len(buf) != size or hashlib.sha256(buf).hexdigest() != sha:
        return bad
    return True, (meta, bytes(buf))


MIME_RE = re.compile(r"[a-z0-9][a-z0-9.+-]{0,63}/[a-z0-9][a-z0-9.+-]{0,126}")
SHARE_NAME_MAX = 120
SHARE_INBOX = ".claude-master-inbox"


def clean_name(name, mime):
    """1.28: il nome che arriva dal telefono, ripulito: solo l'ultimo pezzo del percorso, lettere, cifre e « ._-()+,@=»,
    spazi uniti, niente punto iniziale; None se ne resta niente o supera 120 caratteri. Senza nome: «file» con
    l'estensione del tipo."""
    if name is None or str(name).strip() == "":
        return "file" + (mimetypes.guess_extension(mime) or ".bin")
    n = str(name).replace("\\", "/").rsplit("/", 1)[-1]
    n = "".join(ch for ch in n if ch.isalnum() or ch in " ._-()+,@=")
    n = " ".join(n.split()).lstrip(". ")
    return n if n and len(n) <= SHARE_NAME_MAX else None


def _human_size(n):
    return f"{n} B" if n < 1024 else f"{n / 1024:.0f} KB" if n < 1024 * 1024 else f"{n / 1024 / 1024:.1f} MB"


class Place:
    """Dove vanno gli allegati di una sessione: la sua cartella qui, o (10/10, dal telefono: «le sessioni win non
    ricevono allegati?») quella sull'host, scritta con l'adattatore (file_put, file_size) come i file della 0.8.9."""

    def __init__(self, row):
        self.cwd = str(row.get("cwd") or "")
        self.host = row.get("host") if row.get("host") not in (None, "", "local") else None
        self.a = _load("cm-hosts").adapter(self.host) if self.host else None
        self.sep = "\\" if self.host and core.WIN_ABS.match(self.cwd) else "/"
        self.cwd = self.cwd.replace("/", self.sep) if self.sep == "\\" else self.cwd

    def ok(self):
        return bool(self.cwd) and (hasattr(self.a, "file_put") if self.host else os.path.isdir(self.cwd))

    def join(self, *parts):
        return self.sep.join([self.cwd.rstrip("\\/")] + [str(x).replace("/", self.sep) for x in parts])

    def exists(self, path):
        return self.a.file_size(path) >= 0 if self.host else os.path.exists(path)

    def write(self, path, data, mode):
        if not self.host:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_bytes(data)
            os.chmod(path, mode)
            return
        tmpd = rdir() / "share-tmp"
        tmpd.mkdir(parents=True, exist_ok=True)
        tmp = tmpd / f"put-{os.getpid()}-{time.time_ns()}"
        try:
            tmp.write_bytes(data)
            self.a.file_put(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)

    def rel(self, path):
        return path[len(self.cwd.rstrip("\\/")) + 1:] if self.host else os.path.relpath(path, self.cwd)


def inbox_save(place, clean, data):
    """I byte di un file dal telefono in <cartella>/.claude-master-inbox/ (con un .gitignore «*»), solo per chi li ha."""
    ign = place.join(SHARE_INBOX, ".gitignore")
    if not place.exists(ign):
        place.write(ign, b"*\n", 0o644)
    stamp, n = time.strftime('%Y%m%d-%H%M%S'), 1
    dest = place.join(SHARE_INBOX, f"{stamp}-{clean}")
    while place.exists(dest):   # 1.50: due file con lo stesso nome nello stesso secondo
        n += 1
        dest = place.join(SHARE_INBOX, f"{stamp}-{n}-{clean}")
    place.write(dest, data, 0o600)
    return dest


def report_image_save(place, text, ext, data):
    """1.50: un'immagine archiviata come fa `supervisor report`: <cartella>/<report.subdir>/<data>-<slug>[-n].<ext>, 644."""
    slug = re.sub(r"[^a-z0-9àèéìòù]+", "-", text.lower())[:40].strip("-") or "report"
    sub = str((CFG.get("report") or {}).get("subdir") or "docs/reports")
    day, n = time.strftime("%Y-%m-%d"), 1
    dest = place.join(sub, f"{day}-{slug}.{ext}")
    while place.exists(dest):
        n += 1
        dest = place.join(sub, f"{day}-{slug}-{n}.{ext}")
    place.write(dest, data, 0o644)
    return dest


# ------------------------------------------------------------------ 1.194 (28/12/2026, supervisor-filmati-parole-28-12): i filmati
# Un filmato arriva alla sessione con le parole col minuto e i fotogrammi dei momenti giusti (cm-film.py), accanto al file.
# L'op film_words le da' prima di mandare: la persona le rilegge, le corregge e le rimanda nel report (`words`).
FILM_KEEP_S = 1800


def film_mod():
    return _load("cm-film")


def film_dir():
    d = rdir() / "film"
    d.mkdir(parents=True, exist_ok=True)
    return d


def film_kept(sid):
    """(cio' che film_words ha letto, il filmato) di /share/<sid>, o None."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", sid or ""):
        return None
    doc, f = read_json(film_dir() / f"{sid}.json", None), film_dir() / f"{sid}.bin"
    return (doc, f) if isinstance(doc, dict) and doc.get("mime") and f.is_file() else None


def film_words_op(cmd, sid):
    """1.194: op film_words, `arg` = l'id di /share: le parole di un filmato caricato e non ancora mandato. Il filmato resta: lo manda
    poi `report` con lo stesso id. {id, duration, voice, words: [{from, to, text}], why}; why null, o no_model, busy, memory, failed
    (le parole non ci sono), late, no_ffmpeg (il filmato si manda come prima)."""
    sid = str(sid or "").strip()
    kept = film_kept(sid)
    if not kept:
        ok_f, got = share_fetch(cmd, sid)
        if not ok_f:
            return False, got
        mime, ext, data, blob = got
        if ext or not film_mod().is_film(blob.get("name"), mime):
            return False, M("relay.cmd_film_not_film")
        f = film_dir() / f"{sid}.bin"
        f.write_bytes(data)
        os.chmod(f, 0o600)
        r = film_mod().prepare(f, frames=False)
        doc = {"mime": mime, "name": blob.get("name"), "duration": r["duration"], "voice": r["voice"], "words": r["words"], "words_why": r["words_why"] or r["why"]}
        write_json(film_dir() / f"{sid}.json", doc)
        kept = (doc, f)
    d = kept[0]
    return True, json.dumps({"id": sid, "duration": d["duration"], "voice": d["voice"], "words": d["words"], "why": d["words_why"]}, ensure_ascii=False)


def film_known(cmd, sid, one=True):
    """Le parole gia' lette di questo filmato: quelle rilette dalla persona (`words` del report, con un solo filmato), quelle di
    film_words, o None."""
    if one and isinstance(cmd.get("words"), list):
        return {"words": cmd["words"], "voice": None, "read": True}
    kept = film_kept(sid)
    if not kept or kept[0].get("words_why") in ("late", "failed", "busy", "memory"):   # si riprova: adesso puo' riuscire
        return None
    return dict(kept[0], read=False)


def film_save(place, clean, mime, data, known=None, max_s=None):
    """(percorso, righe del messaggio): il filmato nella casella della sessione, e accanto parole e momenti. Il filmato prima di
    tutto: se la preparazione fallisce arriva come ogni file."""
    dest = inbox_save(place, clean, data)
    rows = [M("relay.share_file", name=clean, mime=mime, size=_human_size(len(data)), path=str(dest))]
    tmp = None
    try:
        FM, src = film_mod(), Path(dest) if not place.host else None
        if src is None:
            tmpd = rdir() / "share-tmp"
            tmpd.mkdir(parents=True, exist_ok=True)
            src = tmp = tmpd / f"film-{os.getpid()}-{time.time_ns()}{os.path.splitext(clean)[1]}"
            tmp.write_bytes(data)
        folder, base = str(dest)[:-len(os.path.basename(str(dest).replace("\\", "/")))], os.path.basename(str(dest).replace("\\", "/"))

        def save(name, blob):
            place.write(folder + name, blob, 0o600)
            return folder + name
        rows += FM.lines(FM.prepare(src, known=known, max_s=max_s), save, os.path.splitext(base)[0])
    except Exception as e:   # noqa: BLE001 — il filmato c'e': il messaggio parte
        log(f"film: {e}")
        rows.append(M("film.not_ready_failed"))
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)
    return dest, rows


def share_multi(cmd, tm, session, sids, row=None):
    """1.50 (10/10, chiesto dall'app: «due allegati insieme vengono mostrati ancora su 2 post»): un report con 2..5
    allegati. Si leggono tutti prima di salvare qualcosa: uno mancante o rotto rifiuta il report intero con la sua
    ragione. Poi le immagini come `report`, gli altri file nella casella come share_file, e alla sessione UN messaggio:
    il testo e i percorsi, nell'ordine. 10/10: la stessa strada per ogni report verso una sessione su un altro host
    (anche 0 o 1 allegato), con i file scritti la' (Place)."""
    text = str(cmd.get("text") or "").strip()
    if len(sids) > S.SHARE_MULTI:
        return False, M("relay.cmd_report_too_many", max=S.SHARE_MULTI)
    if not text and not sids:
        return False, M("relay.cmd_report_empty")
    if len(text) > REPORT_TEXT_MAX:
        return False, M("relay.cmd_report_long", max=REPORT_TEXT_MAX)
    row = row or next((r for r in (_json_cmd("sessions", "--json", "--no-screen") or []) if (r.get("tmux") or r.get("name")) == tm), None)
    place = Place(row) if row else None
    if not place or not place.ok():
        return False, M("relay.cmd_report_no_session", name=session or "?")
    got = []
    for sid in sids:
        ok_f, g = share_fetch(cmd, sid)
        if not ok_f:
            return False, g
        mime, ext, data, blob = g
        clean = None if ext else clean_name(blob.get("name"), mime)
        if not ext and not clean:
            return False, M("relay.cmd_report_bad_name")
        got.append((mime, ext, data, clean))
    lines, shown = [], []
    films = [i for i, (mime, ext, _d, clean) in enumerate(got) if not ext and film_mod().is_film(clean, mime)]
    film_end = time.monotonic() + float(film_mod().conf()["max_s"]) if films else 0   # il tempo e' uno per tutto il messaggio
    try:
        for i, (mime, ext, data, clean) in enumerate(got):
            if ext:
                dest = report_image_save(place, text, ext, data)
                lines.append(M("report.prompt_image", path=str(dest)))
                shown.append(place.rel(dest))
            elif i in films:   # 1.194
                lines += film_save(place, clean, mime, data, film_known(cmd, sids[i], len(films) == 1), max(0, film_end - time.monotonic()))[1]
                shown.append(clean)
            else:
                dest = inbox_save(place, clean, data)
                lines.append(M("relay.share_file", name=clean, mime=mime, size=_human_size(len(data)), path=str(dest)))
                shown.append(clean)
    except Exception as e:   # noqa: BLE001 — host irraggiungibile, scp fallito
        return False, M("relay.cmd_report_not_saved", error=str(e)[:200])
    msg = M("report.prompt", date=time.strftime("%d/%m/%Y"), text=text or M("relay.report_image_only"))
    block, rid = person_cards(session, tm)   # 02/12 (sup-scheda-aperta-in-sessione-02-12): anche qui scrive la persona
    rc, out = talk_with_cards(tm, prefix_for(cmd, tm) + " " + msg + ("\n" + "\n".join(lines) if lines else "") + block, rid, "--no-wait")
    if rc != 0:
        return False, fail_line(out, "talk failed")
    if saved_in_inbox(out):
        return False, M("relay.cmd_inbox_only", name=session)
    if not got:
        return True, M("relay.cmd_report_sent", name=session)
    if all(ext for _, ext, _, _ in got):
        if len(got) == 1:
            return True, M("relay.cmd_report_sent_image", name=session, file=shown[0])
        return True, M("relay.cmd_report_sent_images", name=session, files=", ".join(shown))
    return True, M("relay.cmd_report_sent_file", name=session, file=", ".join(shown))


def share_file(cmd, tm, session, row, mime, data, name, text, sid=""):
    """1.28 (03/10, chiesto dalla sessione dell'app, approvato dal maintainer): un file di qualunque formato dal
    telefono. I byte vanno nella cartella della sessione, in .claude-master-inbox/ (con un .gitignore «*»: mai in un
    commit), e la sessione riceve, con il prefisso del dispositivo, «ti ho mandato il file …: <percorso>» e il testo.
    Il file non si esegue: la sessione lo legge. Le immagini restano su `report` come prima."""
    clean = clean_name(name, mime)
    if not clean:
        return False, M("relay.cmd_report_bad_name")
    if film_mod().is_film(clean, mime):   # 1.194: con parole e momenti
        msg = "\n".join(film_save(Place(row), clean, mime, data, film_known(cmd, sid))[1])
    else:
        dest = inbox_save(Place(row), clean, data)
        msg = M("relay.share_file", name=clean, mime=mime, size=_human_size(len(data)), path=str(dest))
    block, rid = person_cards(session, tm)   # 02/12 (sup-scheda-aperta-in-sessione-02-12): anche qui scrive la persona
    rc, out = talk_with_cards(tm, prefix_for(cmd, tm) + " " + msg + ("\n\n" + text if text else "") + block, rid, "--no-wait")
    if rc != 0:
        return False, fail_line(out, "talk failed")
    if saved_in_inbox(out):
        return False, M("relay.cmd_inbox_only", name=session)
    return True, M("relay.cmd_report_sent_file", name=session, file=clean)


def prune_share(now, node="share"):
    """Via i /share/<id> che nessun comando ha letto entro SHARE_TTL_S: le chiavi sono uuid senza istante, quindi si
    ricorda quando il relay li ha visti la prima volta (share-seen.json). 1.24: lo stesso per /file/<id> che il
    dispositivo non ha letto (e quindi non ha cancellato). 1.194: e i filmati letti da film_words e mai mandati."""
    for f in film_dir().glob("*") if node == "share" else ():
        try:
            if now - f.stat().st_mtime > FILM_KEEP_S:
                f.unlink()
        except OSError:   # gia' tolto da chi l'ha mandato
            pass
    try:
        keys = rtdb("GET", node, None, {"shallow": "true"}) or {}
    except (urllib.error.URLError, OSError, ValueError):
        return
    seen_p = rdir() / f"{node}-seen.json"
    seen = {k: v for k, v in read_json(seen_p, {}).items() if k in keys}
    for k in keys:
        seen.setdefault(k, now)
    old = [k for k, t in seen.items() if now - float(t) > SHARE_TTL_S]
    for k in old:
        try:
            rtdb("DELETE", f"{node}/{k}")
            seen.pop(k, None)
        except (urllib.error.URLError, OSError, ValueError):
            pass
    write_json(seen_p, seen)


FIT_SOURCE_MAX = 100 * 1024 * 1024   # 1.171: il file piu' grande che il relay legge per ridurlo, su richiesta (`fit`)
FIT_PIXELS_MAX = 64 * 1000 * 1000    # 1.171: oltre, un'immagine che non e' JPEG non si decodifica: la memoria del relay
FIT_STEPS = ((2048, 85), (1600, 80), (1280, 75), (1024, 70), (800, 65), (640, 60))   # lato lungo e qualita' del JPEG
FIT_MIMES = ("image/jpeg", "image/png", "image/webp", "image/bmp", "image/x-ms-bmp", "image/tiff", "image/gif")   # 1.171: quelle che PIL legge


def fit_image(data, fits):
    """1.171 (02/12/2026, sup-file-originali-02-12): un'immagine che PIL apre, ridotta a JPEG col lato lungo da 2048 px in
    giu' finche' `fits(jpeg)` e' vero; solo quando il comando lo chiede, mai in silenzio (fino alla 1.170 _fit_image lo
    faceva da sola per la busta). La rotazione EXIF va nei pixel (01/11: il JPEG nuovo non porta l'EXIF), la trasparenza
    su bianco; un JPEG grande si decodifica gia' ridotto (draft), un'altra immagine fino a FIT_PIXELS_MAX. Un'immagine di
    piu' fotogrammi non si riduce (se ne perderebbero), salvo l'MPO dei telefoni, un JPEG con la sua mappa di profondita'.
    (jpeg, (w, h)), o (None, il perche' per l'app)."""
    from io import BytesIO
    try:
        from PIL import Image, ImageOps
    except ImportError:
        return None, M("relay.fit_why_not_image")
    try:
        im = Image.open(BytesIO(data))
        fmt = im.format
        if getattr(im, "is_animated", False) and fmt != "MPO":
            return None, M("relay.fit_why_frames")
        w0, h0 = im.size
        if fmt in ("JPEG", "MPO"):
            k = min(1.0, FIT_STEPS[0][0] / max(w0, h0, 1))
            im.draft("RGB", (max(1, round(w0 * k)), max(1, round(h0 * k))))
        elif w0 * h0 > FIT_PIXELS_MAX:
            return None, M("relay.fit_why_pixels")
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
            rgba = im.convert("RGBA")
            im = Image.new("RGB", rgba.size, (255, 255, 255))
            im.paste(rgba, mask=rgba.getchannel("A"))
        else:
            im = im.convert("RGB")
    except Image.DecompressionBombError:
        return None, M("relay.fit_why_pixels")
    except Exception:   # noqa: BLE001 — non e' un'immagine che PIL sa leggere, o e' troncata
        return None, M("relay.fit_why_not_image")
    for edge, q in FIT_STEPS:
        im2 = im
        if edge < max(im.size):
            im2 = im.copy()
            im2.thumbnail((edge, edge))
        buf = BytesIO()
        im2.save(buf, "JPEG", quality=q, optimize=True)
        if fits(buf.getvalue()):
            return buf.getvalue(), im2.size
    return None, M("relay.fit_why_never_fits", px=FIT_STEPS[-1][0])


WEBP_MIN = 8 * 1024
WEBP_SIDE_MAX = 16383


def webp_exact(data):
    """1.195: una PNG in WebP senza perdita, gli stessi punti (riletta e confrontata), o None se non si puo' o non pesa meno: piu'
    fotogrammi, 16 bit, oltre i lati di WebP, PIL che manca. Le PNG di un giorno pesano cosi' il 62%."""
    from io import BytesIO
    if len(data) < WEBP_MIN:
        return None
    try:
        from PIL import Image
        im = Image.open(BytesIO(data))
        if im.format != "PNG" or getattr(im, "is_animated", False) or im.mode not in ("1", "L", "LA", "P", "RGB", "RGBA") or max(im.size) > WEBP_SIDE_MAX \
                or im.size[0] * im.size[1] > FIT_PIXELS_MAX:
            return None
        meta = {k: im.info[k] for k in ("icc_profile", "exif") if im.info.get(k)}
        mode = "RGBA" if im.mode in ("LA", "RGBA") or "transparency" in im.info else "RGB"
        im = im.convert(mode)
        buf = BytesIO()
        im.save(buf, "WEBP", lossless=True, exact=True, quality=60, method=3, **meta)
        out = buf.getvalue()
        if len(out) >= len(data) or Image.open(BytesIO(out)).convert(mode).tobytes() != im.tobytes():
            return None
        return out
    except Exception:   # noqa: BLE001 — PIL che manca o non la sa leggere: va la PNG
        return None


def _too_large(size, cap, mime):
    """1.34: «too large: <byte> max <byte>», uguale in tutte le lingue (l'app ne legge le cifre). 1.171: il rifiuto di
    un'immagine che il relay sa ridurre porta `fit: true`, cosi' l'app propone la riduzione solo a un relay che la fa, e
    solo per un file che la riduzione puo' leggere; in /state niente, per il tetto degli 8 KB."""
    text = M("relay.cmd_file_too_large", size=size, max=cap)
    return (False, text, {"fit": True}) if mime in FIT_MIMES and size <= FIT_SOURCE_MAX else (False, text)


def _envelope(mime, data, k_, fitted=None, original=None):
    """1.24: il doc di /file/<id> in un solo {v, enc}: in chiaro {mime, data base64}, e dalla 1.171 `fitted` quando il
    relay l'ha ridotta su richiesta; dalla 1.195 `original` quando e' la stessa immagine in WebP."""
    return C.encrypt(dict({"mime": mime, "data": base64.b64encode(data).decode()}, **({"fitted": fitted} if fitted else {}),
                          **({"original": original} if original else {})), k_)


FILE_PART_BYTES = 1024 * 1024        # 1.34: un pezzo, prima della cifratura (in /file circa 1,4 MB di base64)
FILE_PARTS_MAX = 25 * 1024 * 1024    # 1.34: il tetto di un file a pezzi
FILE_ONE_MAX = S.FILE_ENC_MAX * 9 // 16 - 100   # il file piu' grande che sta in un solo {v, enc} (due base64)


def file_parts(data, mime, name, k_, part=FILE_PART_BYTES, extra=None):
    """1.34: (meta, [pezzi]) — meta = {v, enc} di {n, size, sha256, mime, name} (1.171: piu' `extra`, cioe' `fitted` di
    un'immagine ridotta su richiesta); ogni pezzo = {v, enc} dei suoi byte grezzi (`C.encrypt_raw`)."""
    import hashlib
    chunks = [data[i:i + part] for i in range(0, len(data), part)] or [b""]
    meta = {"n": len(chunks), "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "mime": mime, "name": name}
    meta.update(extra or {})
    return C.encrypt(meta, k_), [C.encrypt_raw(c, k_) for c in chunks]


def file_open(cmd, session, tm, arg):
    """1.24 (02/10, chiesto dalla sessione dell'app, approvato dal maintainer alle 09:10): aprire dal telefono un file
    che compare nella conversazione. arg = il `path` esatto di transcript.entries[].files[]; si serve SOLO un percorso
    che compare nei `files` del transcript di quella sessione. Il file va in /file/<id del comando>, busta {v, enc}
    come /share, in chiaro {mime, data base64}; oltre S.FILE_ENC_MAX di `enc` si rifiuta (1.171: un'immagine si
    riduce solo se il comando lo chiede, `fit`). Il dispositivo lo cancella dopo averlo letto; il relay quelli non
    letti dopo SHARE_TTL_S (10 minuti)."""
    path = str(arg or "").strip()
    note = note_file(path) if path.startswith("note:") else None   # 1.198: l'immagine di una nota, senza sessione
    row = next((r for r in (_json_cmd("sessions", "--json", "--no-screen") or []) if (r.get("tmux") or r.get("name")) == tm), None) if not note else None
    tr = core.transcript_of(row) if row else None
    listed, host = False, (row or {}).get("host")
    if note:
        path, listed, host = note, True, "local"
    if row and tr:
        size = os.path.getsize(tr)
        for window in TRANSCRIPT_WINDOWS:
            start = 0 if window is None or window >= size else size - window
            listed = any(fr.get("path") == path for e in core.transcript_entries(tr, start) for fr in (e.get("files") or []))
            if listed or not start:
                break
    if path and not listed:
        # 1.106: il file di un risultato dell'indice (cm-results), anche a sessione chiusa: gli stessi percorsi che una
        # trascrizione ha elencato, mai uno nuovo
        try:
            hit = results_mod().find_path(path)
        except Exception:   # noqa: BLE001 — indice illeggibile: come se non ci fosse
            hit = None
        if hit:
            listed, host = True, hit.get("host")
    if path and not listed:
        # 1.137 (12/11, supervisor-attesa-allegati-12-11): un file da guardare di una richiesta aperta (wait-ok --files,
        # task prova --files), anche senza sessione: solo i percorsi che la richiesta ha dichiarato
        expired = False
        try:
            if path in _tasks_read(lambda tk, con: tk.open_files(con)):
                listed, host = True, "local"
            else:
                # 1.142 (12/11, supervisor-file-scheda-chiusa-12-11): anche a scelta fatta, finche' la scheda sta in
                # archivio (la stessa finestra di attesa con archive); oltre, scaduto. Solo i percorsi dichiarati
                got, since = _tasks_read(lambda tk, con: tk.archived_files(con)) or ({}, 0)
                if path in got:
                    listed, host, expired = got[path] >= since, "local", got[path] < since
        except Exception:   # noqa: BLE001 — registro illeggibile: come se non ci fosse
            pass
        if expired:
            return False, M("relay.cmd_file_expired", days=_load("cm-tasks").ARCHIVE_DAYS)
    if not listed and not session:
        return False, M("relay.cmd_file_not_declared")   # 12/11: senza sessione non manca una sessione, il file non e' dichiarato
    if not listed and (not row or not tr):
        return False, M("relay.cmd_file_no_session", name=session or "?")
    if not path or not listed:
        return False, M("relay.cmd_file_not_listed")
    src, name = path, re.split(r"[\\/]", path)[-1]
    # 1.171 (02/12/2026, sup-file-originali-02-12): il file va com'e'; ridotto solo se il comando lo chiede (`fit`), e solo
    # un'immagine. Fino alla 1.170, senza pezzi, un'immagine oltre la busta diventava un JPEG piu' piccolo senza dirlo
    parts, fit = cmd.get("parts") is True, cmd.get("fit") is True
    import mimetypes
    mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
    if host and host != "local":
        # 10/10: il file sta sull'host della sessione (D:\… su win): misurato la' contro il tetto, poi copiato qui; da li'
        # la strada di sempre, e la web locale riceve il percorso della copia. Con fit il tetto della copia e' quello della
        # riduzione: un'immagine oltre FILE_PARTS_MAX si riduce qui
        cap = FIT_SOURCE_MAX if fit else FILE_PARTS_MAX
        try:
            got, size = _load("cm-hosts").fetch_file(host, path, cap)
        except Exception:   # noqa: BLE001 — host irraggiungibile, scp fallito: per il telefono e' illeggibile
            got, size = None, -1
        if got is None:
            if size > cap:
                if fit:
                    return False, M("relay.cmd_file_cannot_reduce", why=M("relay.fit_why_too_large", size=size, max=cap))
                return _too_large(size, cap, mime)
            return False, M("relay.cmd_file_unreadable")
        src = str(got)
    elif not os.path.exists(src):
        copy = core.kept_file(path)   # 31/12: l'originale non c'e' piu', la copia presa all'invio si'
        src = str(copy[0]) if copy else src
    try:
        size = os.path.getsize(src)
    except FileNotFoundError:
        # 26/11/2026 (supervisor-issue4-osservazioni-26-11): la conversazione lo nomina ma non c'e' piu' (spostato, cancellato, una
        # cartella temporanea): uno stato normale, non «illeggibile» (#4: «missing or unreadable» ×63)
        return False, M("relay.cmd_file_gone", name=name)
    except OSError:
        return False, M("relay.cmd_file_unreadable")
    cid = str(cmd.get("id") or "")
    if cmd.get("_local"):
        # 1.35: la web app locale lo prende intero da GET /api/file/<id>, senza tetto ne' pezzi: qui solo il rimando, senza
        # leggerlo (1.171: un file di qualche giga non passa piu' dalla memoria del relay)
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", cid) or not os.path.isfile(src) or not os.access(src, os.R_OK):
            return False, M("relay.cmd_file_unreadable")
        write_json(local_dir("file") / f"{cid}.json", {"path": src, "mime": mime, "name": name})
        return True, M("relay.cmd_file_ready", mime=mime, size=size)
    # oltre il tetto il rifiuto arriva senza leggere il file; senza pezzi il tetto vero e' la busta cifrata, misurata dopo
    if fit and size > FIT_SOURCE_MAX and not (parts and size <= FILE_PARTS_MAX):
        return False, M("relay.cmd_file_cannot_reduce", why=M("relay.fit_why_too_large", size=size, max=FIT_SOURCE_MAX))
    if not fit and size > (FILE_PARTS_MAX if parts else FILE_ONE_MAX + 4096):
        return _too_large(size, FILE_PARTS_MAX if parts else FILE_ONE_MAX, mime)
    try:
        data = Path(src).read_bytes()
    except FileNotFoundError:
        return False, M("relay.cmd_file_gone", name=name)
    except OSError:
        return False, M("relay.cmd_file_unreadable")
    k_, fitted, original = key(), None, None
    if cmd.get("webp") is True and mime == "image/png" and (exact := webp_exact(data)):   # 1.195: stessi punti, meno byte
        original, data, mime = {"mime": mime, "size": len(data)}, exact, "image/webp"
    if parts:
        # 1.34: a pezzi, fino a FILE_PARTS_MAX; senza `parts` (un'app vecchia) una busta sola
        if len(data) > FILE_PARTS_MAX:
            if not fit:
                return _too_large(len(data), FILE_PARTS_MAX, mime)
            small, how = fit_image(data, lambda j: len(j) <= FILE_PARTS_MAX)
            if small is None:
                return False, M("relay.cmd_file_cannot_reduce", why=how)
            fitted = {"w": how[0], "h": how[1], "from_bytes": len(data)}
            data, mime, name = small, "image/jpeg", os.path.splitext(name)[0] + ".jpg"
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", cid):
            return False, M("relay.cmd_file_unreadable")
        meta, chunks = file_parts(data, mime, name, k_, extra=dict({"fitted": fitted} if fitted else {}, **({"original": original} if original else {})))
        for i, part in enumerate(chunks):
            rtdb("PUT", f"file/{cid}/parts/{i}", part, {"print": "silent"})
        rtdb("PUT", f"file/{cid}/meta", meta, {"print": "silent"})   # per ultimo: con meta i pezzi ci sono gia' tutti
    else:
        doc = _envelope(mime, data, k_, original=original)
        if len(str(doc.get("enc") or "")) > S.FILE_ENC_MAX:
            if not fit:
                return _too_large(len(data), FILE_ONE_MAX, mime)
            probe = {"w": 99999, "h": 99999, "from_bytes": len(data)}   # la busta con fitted, per misurarla prima
            small, how = fit_image(data, lambda j: len(str(_envelope("image/jpeg", j, k_, probe).get("enc") or "")) <= S.FILE_ENC_MAX)
            if small is None:
                return False, M("relay.cmd_file_cannot_reduce", why=how)
            fitted = {"w": how[0], "h": how[1], "from_bytes": len(data)}
            data, mime = small, "image/jpeg"
            doc = _envelope(mime, data, k_, fitted)
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", cid):
            return False, M("relay.cmd_file_unreadable")
        rtdb("PUT", f"file/{cid}", doc, {"print": "silent"})
    if fitted:
        return True, M("relay.cmd_file_ready_fitted", mime=mime, size=len(data), from_size=fitted["from_bytes"])
    return True, M("relay.cmd_file_ready", mime=mime, size=len(data))


_NOTES = []   # cm-notes, caricato alla prima nota


def notes_box():
    if not _NOTES:
        _NOTES.append(_load("cm-notes"))
    return _NOTES[0].Notes(cm.expand(str(R["notes_dir"])), str(rdir()))


def notes_summary():
    """1.198: state.notes, {cursor, count}; None senza relay.notes_dir o con la cartella che non si legge."""
    if not R.get("notes_dir"):
        return None
    try:
        box = notes_box()
        with box.open():
            return box.summary()
    except Exception as e:   # noqa: BLE001 — uno stato senza note, mai uno stato in meno; il nome di un file e' un titolo: solo il tipo
        log(f"note: non lette ({type(e).__name__})")
        return None


def note_file(ref):
    """1.198: «note:<id>/<nome>» → il percorso dell'immagine di quella nota, o None."""
    nid, _, name = ref[len("note:"):].partition("/")
    return notes_box().attachment(nid, name) if R.get("notes_dir") and name else None


def notes_op(cmd, op, arg):
    """1.198 (31/12/2026, supervisor-note-canale-31-12): notes (arg = il cursore dell'ultima volta o null), note_put e note_delete
    (arg = un JSON in una stringa). Nessun testo di qui porta un titolo: finisce nel log e nel registro. `retry` = lo stesso
    comando puo' riuscire piu' tardi; senza, rimandarlo uguale non serve."""
    box = notes_box()
    refused = _NOTES[0].Refused

    def fetch(sid):
        ok, got = share_fetch(cmd, sid)
        if not ok:
            raise refused("notes.no_image")
        return got[0], str((got[3] or {}).get("name") or ""), got[2]

    def copy_title(device):
        return M("notes.copy_pixel") if device == "pixel" else M("notes.copy_from", device=(device or "?").capitalize())

    try:
        d = json.loads(arg) if op != "notes" and isinstance(arg, str) else {}
        if op != "notes" and not isinstance(d, dict):
            raise ValueError
        with box.open():
            res = box.changes(arg, TRANSCRIPT_MAX_BYTES) if op == "notes" else box.put(d, fetch, copy_title) if op == "note_put" else box.delete(d)
    except refused as e:
        return False, M(e.key, **e.kw), ({"retry": True} if e.retry else {})
    except ValueError:
        return False, M("notes.bad_json")
    except Exception as e:   # noqa: BLE001 — il testo di un errore del disco ha il nome del file
        log(f"{op}: {type(e).__name__}")
        return False, M("notes.failed"), {"retry": True}
    if op == "note_put":
        for sid in d.get("attach") or []:
            share_drop(cmd, sid)
    return True, json.dumps(res, ensure_ascii=False)


RESULT_NOTE_MAX = 2000


def result_seen(arg):
    """1.106: «Visto» su un risultato; vale anche per le versioni prima. La push dopo lo toglie da /state.results."""
    rid = str(arg or "").strip()
    if not results_mod().seen(rid):
        return False, M("relay.result_unknown", id=rid or "?")
    push_async()
    return True, M("relay.result_seen")


_THUMB = [None]


def favicon_get(arg):
    """1.153 (18/11/2026, supervisor-favicon-siti-18-11): op favicon, una lettura. arg = l'impronta di `sessions[].favicon`;
    {hash, domain, mime, data (base64), width, height, at}. L'app la chiede una volta per impronta e la tiene."""
    x = _load("cm-favicon").by_hash(arg)
    if not x or not x.get("data"):
        return False, M("relay.favicon_unknown", hash=str(arg or "?")[:40])
    return True, json.dumps({k: x.get(k) for k in ("hash", "domain", "mime", "data", "width", "height", "at")}, ensure_ascii=False)


def results_op(arg):
    """op results. Senza arg i lavori di tutte le sessioni (1.106). 1.184: «session=<nome>» solo quelli di una sessione, il seguito
    con «&before=<next>»; «id=<id>» una consegna sola."""
    a = str(arg or "").strip()
    if not a:
        return True, json.dumps(results_mod().view(TRANSCRIPT_MAX_BYTES), ensure_ascii=False)
    items = results_mod().index_items()
    if a.startswith("id="):
        if a[3:] not in items:
            return False, M("relay.result_unknown", id=a[3:][:40] or "?")
        return True, json.dumps(results_mod().view(TRANSCRIPT_MAX_BYTES, only={a[3:]}), ensure_ascii=False)
    m = re.fullmatch(r"session=(.+?)(?:&before=(\d{1,12}))?", a)
    if not m:
        return False, M("relay.cmd_results_bad_arg", arg=S.one_line(a)[:80])
    names = [m.group(1), tmux_of(m.group(1))]
    tk = _load("cm-tasks")
    con = tk.connect(create=False)
    try:
        only = tk.session_deliveries(con, names, items)
    finally:
        if con is not None:
            con.close()
    return True, json.dumps(results_mod().view(TRANSCRIPT_MAX_BYTES, only=only, before=int(m.group(2)) if m.group(2) else None), ensure_ascii=False)


def result_thumb(arg):
    """1.136 (11/11, supervisor-anteprime-documenti-11-11): op thumb, una lettura. arg = l'id di una consegna di Verifica;
    l'anteprima creata una volta dal relay (cm-thumb): {id, path, at, kind: image|text|none, …}. Con l'etag della risposta
    l'app la chiede una volta sola (unchanged). Solo consegne dell'indice. 1.187: «<id>:cover» = la copertina, size "cover"."""
    rid = str(arg or "").strip()
    cover = rid.endswith(":cover")
    rid = rid[:-len(":cover")] if cover else rid
    x, _ = results_mod().get(rid)
    if not x:
        return False, M("relay.result_unknown", id=rid[:40] or "?")
    if _THUMB[0] is None:
        _THUMB[0] = _load("cm-thumb")
    return True, json.dumps(_THUMB[0].thumb(x, cover=cover), ensure_ascii=False)


def _pos_text(pos_s):
    v = f"{pos_s:.1f}".rstrip("0").rstrip(".")
    return v.replace(".", ",") if str(CFG.get("language") or "it").lower().startswith("it") else v


def result_note(cmd, arg):
    """1.106: una nota sul risultato `arg`, `text` e `pos_s` facoltativo (il secondo del video). Arriva alla sessione come
    gli altri prompt dal telefono (prefisso del dispositivo, origin relay), con il titolo, la versione, il secondo e il
    file; a sessione chiusa resta nella sua casella. Si salva nelle `notes` del risultato solo se `talk` l'ha presa."""
    rid = str(arg or "").strip()
    x, versions = results_mod().get(rid)
    if not x:
        return False, M("relay.result_unknown", id=rid or "?")
    text = str(cmd.get("text") or "").strip()
    if not text:
        return False, M("relay.cmd_empty_text")
    if len(text) > RESULT_NOTE_MAX:
        return False, M("relay.result_note_long", max=RESULT_NOTE_MAX)
    pos = cmd.get("pos_s")
    if pos is not None:
        if isinstance(pos, bool) or not isinstance(pos, (int, float)) or pos < 0 \
                or (x.get("duration_s") is not None and pos > float(x["duration_s"]) + 1):
            return False, M("relay.result_bad_pos")
        pos = round(float(pos), 1)
    tm = x.get("tmux") or x.get("session")
    at = M("relay.result_note_at", s=_pos_text(pos)) if pos is not None else ""
    msg = M("relay.result_note_prompt", title=x["title"], version=x["version"], versions=versions, at=at, path=x["path"], text=text)
    block, nid = person_cards(x.get("session") or tm, tm)   # 02/12 (sup-scheda-aperta-in-sessione-02-12): anche qui scrive la persona
    rc, out = talk_with_cards(tm, prefix_for(cmd, tm) + " " + msg + block, nid, "--no-wait")
    if rc != 0:
        return False, fail_line(out, "talk failed")
    results_mod().add_note(rid, text, pos)
    return True, M("relay.result_note_inbox" if saved_in_inbox(out) else "relay.result_note_sent", name=x["session"])


SLASH_RE = re.compile(r"[a-z][a-z0-9-]{0,40}")
SLASH_TEXT_MAX = 2000
SLASH_NO_PANEL = ("compact", "clear", "exit")   # non aprono pannelli: niente attesa ne' Esc
SLASH_PANEL_MAX = 3500


def slash_allowed():
    return [str(x).strip().lstrip("/").lower() for x in (R.get("slash_commands") or []) if str(x).strip()]


def slash_send(cmd, session, tm, arg):
    """1.25 (02/10, chiesto dalla sessione dell'app, approvato dal maintainer alle 11:12): un comando slash dal
    telefono. arg = il comando senza «/», text = gli argomenti (o null). Solo i comandi di relay.slash_commands. Va
    DIGITATO nel pannello (talk --via tmux), senza prefisso: dal socket arriverebbe come messaggio di un'altra sessione e
    Claude Code non lo eseguirebbe. Una sessione al lavoro o ferma su un dialogo rifiuta: il testo finirebbe in coda o
    risponderebbe al dialogo. /exit si digita come gli altri: `close` rifiuta una sessione attaccata, dal telefono
    deve valere come la persona al terminale."""
    name = str(arg or "").strip().lstrip("/").lower()
    if not SLASH_RE.fullmatch(name) or name not in slash_allowed():
        return False, M("relay.cmd_slash_not_allowed", cmd=name or "?")
    row = next((r for r in (_json_cmd("sessions", "--json", "--no-screen") or []) if (r.get("tmux") or r.get("name")) == tm), None)
    if name == "exit" and row and row.get("host") and row.get("host") != "local":
        # 05/11 (supervisor-chiudi-win-05-11): una sessione su un altro host non ha tmux qui; il tasto Chiudi rispondeva
        # «no session» prima di arrivare a close, che `supervisor close` da terminale invece chiude
        return close_sessions(cmd, session, session)
    if not row or not row.get("tmux"):
        return False, M("relay.cmd_slash_no_session", name=session or "?")
    if name == "exit" and not row.get("attached"):
        # 1.120 (04/11, supervisor-chiudi-esito-04-11): una sessione senza finestra non ha nessuno al terminale — /exit
        # passa da `close` (supervisor close), con i suoi controlli, il salvataggio e l'esito; mai digitato nel riquadro
        return close_sessions(cmd, session, session)
    if row.get("status") in ("busy", "waiting") or row.get("waiting"):
        return False, M("relay.cmd_slash_busy", name=session)
    text = " ".join(str(cmd.get("text") or "").split())[:SLASH_TEXT_MAX]
    saved = None
    if name == "exit":
        # 1.84 (24/10): /exit dall'app fa la strada di close — i controlli (anche il lavoro in sottofondo), lo stato
        # salvato, poi la chiusura; se il comando non parte il salvataggio va via
        chk, _ = close_check(session, [row], allow_attached=True)
        if not chk["closable"]:
            return False, M("relay.cmd_close_kept", name=session, why=M(f"relay.close_why_{chk['blocked_by']}"))
        saved = save_closed(chk, row, cmd.get("by"))
    rc, out = relay_talk(row["tmux"], f"/{name} {text}".rstrip(), "--via", "tmux", "--no-wait")
    if saved and rc != 0:
        closed_file(saved["tmux"]).unlink(missing_ok=True)
    if rc == 4:
        return False, M("relay.cmd_slash_typed", name=session)
    if rc != 0:
        return False, fail_line(out, "slash failed")
    sent = M("relay.cmd_slash_sent", cmd=name, name=session)
    if name in SLASH_NO_PANEL:
        return True, sent
    # 02/10 (dal telefono): /cost, /usage, /status… aprono un pannello sopra la casella che resta aperto finche' qualcuno
    # preme Esc. `panel` lo legge, lo chiude con un Esc e il testo arriva al telefono nel risultato
    prc, pout = run_cm("panel", row["tmux"], "--wait", "6")
    if prc in (0, 4) and pout.strip():
        return True, sent + "\n\n" + pout.strip()[:SLASH_PANEL_MAX] + ("\n\n" + M("relay.cmd_slash_panel_open") if prc == 4 else "")
    return True, sent


def night_report_dir():
    return Path(cm.expand("~/.team-supervisor/night-report"))


def night_report_latest():
    """1.44 (08/10): {date, generated_at} dell'ultimo rapporto della notte, per night.report nello stato; None se non
    ce n'e' uno."""
    try:
        files = sorted(p for p in night_report_dir().glob("????-??-??.json"))
    except OSError:
        return None
    for p in reversed(files):
        rep_ = read_json(p, None)
        if isinstance(rep_, dict) and rep_.get("date"):
            return {"date": str(rep_["date"]), "generated_at": rep_.get("generated_at")}
    return None


def night_report(arg):
    """1.44 (chiesto dall'app per la pagina «Notte», approvata dal maintainer il 07/10 alle 21:50): il rapporto della notte
    (schema team-supervisor/night-report v1) cosi' com'e' su disco. arg = «AAAA-MM-GG», o null per l'ultimo."""
    day = str(arg or "").strip()
    if day:
        p = night_report_dir() / f"{day}.json"
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) or not p.is_file():
            return False, f"no night report for {day}"
    else:
        files = sorted(night_report_dir().glob("????-??-??.json")) if night_report_dir().is_dir() else []
        if not files:
            return False, "no night report yet"
        p = files[-1]
    try:
        return True, p.read_text().strip()
    except OSError:
        return False, f"no night report for {day or p.stem}"


NIGHTS_MAX = 60


def nights_list():
    """1.74 (21/10, pagina «Notte» dell'app: prima l'ultima notte, sotto le precedenti): {nights: [{date, title,
    generated_at, v}]} dei rapporti su disco, il piu' recente per primo, al piu' NIGHTS_MAX. title e' quello del
    rapporto (v2, «9 progetti: 7 fatti, 2 in parte»), null per i v1. Nessun rapporto: nights vuoto, ok."""
    try:
        files = sorted(night_report_dir().glob("????-??-??.json"), reverse=True)
    except OSError:
        files = []
    out = []
    for p in files[:NIGHTS_MAX]:
        rep_ = read_json(p, None)
        if isinstance(rep_, dict) and rep_.get("date"):
            out.append({"date": str(rep_["date"]), "title": rep_.get("title"), "generated_at": rep_.get("generated_at"), "v": rep_.get("v")})
    return True, json.dumps({"nights": out}, ensure_ascii=False)


DONE_MAX_BYTES = 60 * 1024   # 1.77: le righe di `done` oltre questo si tagliano dal fondo (more: true)


def done_list(arg):
    """1.77 (22/10, blocco «Fatto» della pagina Lavori, mockup approvato dal maintainer alle 12:43): i compiti chiusi nel
    giorno `arg` (ISO, null = oggi) con la prova (release, commit, file o controllo) e fino a sei giorni prima con un
    conteggio, da `task closed --json`; project relativo come sessions[].project; senza registro ok false."""
    day = str(arg or "").strip()
    if day and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        return False, M("relay.cmd_done_bad_date", arg=day)
    rc, out = run_cm("task", "closed", *([day] if day else []), "--json")
    if rc == 3:
        return False, M("relay.cmd_done_no_registry")
    if rc != 0 or not out.strip().startswith("{"):
        return False, (out.splitlines() or ["task closed failed"])[-1]
    d = json.loads(out)
    root = cm.expand(CFG["workspace"]["root"])
    rows = []
    for x in d.get("rows") or []:
        y = dict(x)
        y["project"] = S.project_of(x.get("project") or "", root)
        y["title"] = S.one_line(str(x.get("title") or ""))[:200]
        y["short"] = short_title(x.get("short") or y["title"])   # 1.79
        rows.append(y)
    res = {"date": d.get("date"), "rows": rows, "days": list(d.get("days") or []), "more": False}
    while rows and len(json.dumps(res, ensure_ascii=False).encode()) > DONE_MAX_BYTES:
        rows.pop()
        res["more"] = True
    return True, json.dumps(res, ensure_ascii=False)


AGENDA_FIELDS = ("state", "scope", "blocks", "title", "ref", "detail", "until", "short")   # 1.79: column 8, optional
AGENDA_CLOSED = ("fatto", "scartato")
AGENDA_ACTIONS = {"done": "fatto", "snooze": "sospeso", "remove": "scartato", "pass": None}
AGENDA_BACKUPS = 30
AGENDA_LOCK_S = 5


def agenda_owner():
    """1.47: the name the agenda gives its owner in the column «blocks» (relay.agenda_owner, «owner» when unset):
    Passa writes it or «claude»."""
    return str((CFG.get("relay") or {}).get("agenda_owner") or "owner").strip() or "owner"


def agenda_path():
    f = (CFG.get("relay") or {}).get("agenda_file") or ""
    p = Path(cm.expand(f)) if f else None
    return p if p and p.is_file() else None


def agenda_is_row(line):
    return bool(line.strip()) and not line.lstrip().startswith("#")


def agenda_keys(lines):
    """1.47: the key of each row, chosen here — the first 12 hex of the sha1 of the line as written, «-2», «-3»… on a
    repeated line. It stays the same while the line does, whatever happens to the others; a changed line has a new
    key, so a write with the old one fails and the app reloads."""
    seen, keys = {}, {}
    for i, line in enumerate(lines):
        if not agenda_is_row(line):
            continue
        h = hashlib.sha1(line.rstrip("\r\n").encode("utf-8")).hexdigest()[:12]
        seen[h] = seen.get(h, 0) + 1
        keys[i] = h if seen[h] == 1 else f"{h}-{seen[h]}"
    return keys


def agenda_row(line, key):
    """A TSV line as the op shows it: «chiuso» reads as «fatto»; detail with its «\n» turned into line breaks, or null;
    until only as AAAA-MM-GG, or null. 1.79: `short`, column 8 when written (the master writes it), else derived from
    the title (whole words, at most 28). Columns past the eighth are not read."""
    cells = [c.strip() for c in line.rstrip("\r\n").split("\t")]
    cells += [""] * (len(AGENDA_FIELDS) - len(cells))
    got = dict(zip(AGENDA_FIELDS, cells[:len(AGENDA_FIELDS)]))
    row = {}
    for k in AGENDA_FIELDS[:-1]:   # `short` right after `title`, as in commitments and done
        row[k] = got[k]
        if k == "title":
            row["short"] = short_title(got["short"] or got["title"])
    if row["state"] == "chiuso":
        row["state"] = "fatto"
    row["detail"] = row["detail"].replace("\\n", "\n") or None
    row["until"] = row["until"] if re.fullmatch(r"\d{4}-\d{2}-\d{2}", row["until"]) else None
    return dict(key=key, **row)


def agenda_list():
    """1.46 (08/10, asked by the app for its Recap, approved by the maintainer at 20:41): the decisions and work of
    relay.agenda_file, a TSV; lines starting with «#» and blank lines are comments. A read on request like `projects`,
    never in /state. text = JSON {rows, more, owner}, in file order. 1.47 (09/10, «Azioni» on the Recap cards, approved
    by the maintainer): columns 6 and 7, detail and until, the state «scartato», each row's key for `agenda_set`, and
    `owner`, the «blocks» value that means the owner (relay.agenda_owner). Past
    TRANSCRIPT_MAX_BYTES the closed rows (fatto, scartato) go first, from the end, then the others; more = true."""
    p = agenda_path()
    if not p:
        return False, "no agenda file"
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    keys = agenda_keys(lines)
    rows = [agenda_row(lines[i], keys[i]) for i in sorted(keys)]
    more = False
    while rows and len(json.dumps({"rows": rows, "more": True, "owner": agenda_owner()}, ensure_ascii=False).encode()) > TRANSCRIPT_MAX_BYTES:
        closed = [i for i, r in enumerate(rows) if r["state"] in AGENDA_CLOSED]
        rows.pop(closed[-1] if closed else -1)
        more = True
    return True, json.dumps({"rows": rows, "more": more, "owner": agenda_owner()}, ensure_ascii=False)


def agenda_set(cmd, arg):
    """1.47 (09/10, approved by the maintainer): the Recap's Fatto, Rimanda, Rimuovi and Passa on one row of the agenda.
    arg = the row's key from `agenda`; `action`: done (state fatto), snooze (sospeso, with `until` AAAA-MM-GG in
    column 7), remove (scartato: kept in the file, the app hides it) or pass (`blocks`: claude, or the `owner` of
    `agenda`, in column 3).
    One writer at a time (relay dir agenda.lock); before each write a copy in relay dir agenda-backup/, the last
    AGENDA_BACKUPS kept; only that line changes — order, comments, blank lines and line ends stay as they are, and the
    file is replaced in one step. A key no longer in the file → «agenda row changed»: the app reloads.
    text = JSON {row} with the row as `agenda` now shows it, new key included."""
    key = str(arg or "").strip()
    action = str(cmd.get("action") or "")
    if action not in AGENDA_ACTIONS:
        return False, f"bad agenda action: {action or '?'}"
    until = str(cmd.get("until") or "").strip()
    blocks = str(cmd.get("blocks") or "").strip()
    if action == "snooze":
        try:
            ok_date = bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", until)) and bool(time.strptime(until, "%Y-%m-%d"))
        except ValueError:
            ok_date = False
        if not ok_date:
            return False, f"bad until date: {until or '?'}"
    if action == "pass" and blocks not in ("claude", agenda_owner()):
        return False, f"bad blocks: {blocks or '?'}"
    p = agenda_path()
    if not p:
        return False, "no agenda file"
    lock = open(str(rdir() / "agenda.lock"), "w")
    try:
        t_end = time.time() + AGENDA_LOCK_S
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.time() > t_end:
                    return False, "agenda busy"
                time.sleep(0.1)
        raw = p.read_bytes()
        text = raw.decode("utf-8")
        lines = text.splitlines(keepends=True)
        keys = agenda_keys(lines)
        at = next((i for i, k in keys.items() if k == key), None)
        if at is None:
            return False, "agenda row changed"
        body = lines[at].rstrip("\r\n")
        end = lines[at][len(body):]
        cells = body.split("\t")
        if action == "pass":
            cells += [""] * (3 - len(cells))
            cells[2] = blocks
        else:
            cells[0] = AGENDA_ACTIONS[action]
            if action == "snooze":
                cells += [""] * (7 - len(cells))
                cells[6] = until
        lines[at] = "\t".join(cells) + end
        bdir = rdir() / "agenda-backup"
        bdir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        n = 0
        while (bdir / f"agenda-{stamp}-{n:02d}.tsv").exists():   # names sort as written: the oldest go first
            n += 1
        (bdir / f"agenda-{stamp}-{n:02d}.tsv").write_bytes(raw)
        for old in sorted(bdir.glob("agenda-*.tsv"))[:-AGENDA_BACKUPS]:
            old.unlink(missing_ok=True)
        if p.read_bytes() != raw:   # a hand edit between the read and now: never overwrite it
            return False, "agenda row changed"
        tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
        tmp.write_text("".join(lines), encoding="utf-8")
        shutil.copymode(p, tmp)
        os.replace(tmp, p)
        new_lines = "".join(lines).splitlines()
        return True, json.dumps({"row": agenda_row(new_lines[at], agenda_keys(new_lines)[at])}, ensure_ascii=False)
    finally:
        try:
            fcntl.flock(lock, fcntl.LOCK_UN)
        finally:
            lock.close()


STUDIO_DAYS = 60       # 1.73: le scadenze della pagina Studio e del blocco [studio], da oggi
STUDIO_OUTCOMES = 3    # 1.73: gli esiti per cartella di pratica


def studio_calendar():
    """cm-calendar con la sezione `calendar` di questa config (i test la cambiano su CFG)."""
    cal = _load("cm-calendar")
    cal.C = CFG.get("calendar") or cal.C
    return cal


def studio_cases(cal):
    """Le pratiche di calendar.cases nell'ordine del file: [{id, name, project, dir}] (dir espansa)."""
    root = cm.expand(CFG["workspace"]["root"])
    out = []
    for cid, v in (cal.C.get("cases") or {}).items():
        d = cm.expand(cal.case_dir(v)) if cal.case_dir(v) else ""
        out.append({"id": str(cid), "name": cal.case_name(v), "project": S.project_of(d, root), "dir": d})
    return out


def studio_outcomes(dirs, now):
    """Gli ultimi STUDIO_OUTCOMES esiti («Esito:» a fine turno, come la timeline) delle sessioni di ogni cartella, vive o
    chiuse, degli ultimi STUDIO_DAYS giorni: [{project, session, at, short}], cartella per cartella, il piu' nuovo prima.
    Si leggono solo le trascrizioni della cartella (projects/<cartella con «-»>), dalla piu' recente: una trascrizione
    toccata prima del terzo esito trovato non ne ha di piu' nuovi, e li' ci si ferma."""
    tl = _load("cm-timeline")
    since = int(now - STUDIO_DAYS * 86400)
    live = {}
    for r in _json_cmd("sessions", "--json", "--no-screen") or []:
        t = core.transcript_of(r)
        if t:
            live[os.path.realpath(t)] = S.short_name(r.get("name") or r.get("tmux") or "", prefixes())
    root = cm.expand(CFG["workspace"]["root"])
    out = []
    for d in dirs:
        here = os.path.realpath(d)
        files = []
        for acc in (CFG.get("accounts") or {}).values():
            for enc in {re.sub(r"[^A-Za-z0-9]", "-", x) for x in (d.rstrip("/"), here)}:   # Claude Code: ogni altro segno → «-»
                for f in (Path(cm.expand(acc.get("config_dir") or "~/.claude")) / "projects" / enc).glob("*.jsonl"):
                    if not cm.transcript_in_scope(CFG, f):   # 12/11 (supervisor-ambito-sessioni-12-11): solo l'ambito
                        continue
                    try:
                        files.append((f.stat().st_mtime, os.path.realpath(str(f))))
                    except OSError:
                        continue
        found = []
        for mtime, f in sorted(set(files), reverse=True):
            if mtime < since or (len(found) >= STUDIO_OUTCOMES and mtime < found[STUDIO_OUTCOMES - 1]["at"]):
                break
            try:
                with open(f, "rb") as h:
                    m = re.search(rb'"cwd":\s*("(?:[^"\\]|\\.)*")', h.read(65536))
                cwd = json.loads(m.group(1)) if m else ""
                if os.path.realpath(cwd) != here:
                    continue   # un'altra cartella con lo stesso nome codificato («a/b» e «a-b»)
                ev = tl.transcript_events(f, since)
            except (OSError, ValueError):
                continue
            name = live.get(f) or os.path.basename(here)
            found += [{"project": S.project_of(here, root), "session": name, "at": e["at"], "short": e["text"]}
                      for e in ev if e["kind"] == "outcome"]
            found.sort(key=lambda e: -e["at"])
        out += found[:STUDIO_OUTCOMES]
    return out


def studio_page():
    """1.73 (18/10, pagina Studio dell'app, piano approvato dal maintainer): a richiesta come `agenda`, mai in /state.
    text = JSON {cases, deadlines, outcomes, error}: cases = calendar.cases nell'ordine del file {id, name, project};
    deadlines = le scadenze dei prossimi STUDIO_DAYS giorni {uid, summary, date, days_left, due, case}, la piu'
    vicina prima, anche senza pratica (case «»); outcomes = gli ultimi esiti di ogni cartella delle pratiche, una
    volta per cartella; error = il testo di cm-calendar se il feed non risponde (scadenze dalla copia in cache o
    nessuna). Calendario spento: ok lo stesso, pratiche ed esiti, nessuna scadenza, error «calendar off» (addendum
    dell'app del 18/10: la pagina mostra le pratiche anche senza calendario). Gli uid si possono ripetere (eventi
    ricorrenti): la chiave e' uid + date, mai si toglie un doppione per uid."""
    cal = studio_calendar()
    text, err = cal.fetch() if cal.url() else ("", "calendar off")
    cases = studio_cases(cal)
    deadlines = cal.upcoming(cal.parse(text), STUDIO_DAYS) if text else []
    dirs = list(dict.fromkeys(c["dir"] for c in cases if c["dir"]))
    now = float(os.environ.get("CM_RELAY_NOW") or time.time())
    page = {"cases": [{k: c[k] for k in ("id", "name", "project")} for c in cases], "deadlines": deadlines,
            "outcomes": studio_outcomes(dirs, now), "error": err}
    return True, json.dumps(page, ensure_ascii=False)


def studio_block():
    """1.73: il contesto di un prompt con scope «studio», messo prima del testo: le pratiche con la cartella, le
    scadenze dei prossimi STUDIO_DAYS giorni e la regola di calendar.studio_rule, fra [studio] e [/studio]."""
    cal = studio_calendar()
    cases = studio_cases(cal)
    names = {c["id"]: c["name"] for c in cases}
    lines = ["[studio]", M("relay.studio_cases")]
    lines += [f"- {c['name']} → {cm.contract(c['dir']) if c['dir'] else '?'}" for c in cases]
    if not cal.url():
        lines.append(M("relay.studio_deadlines_off"))
    else:
        text, err = cal.fetch()
        items = cal.upcoming(cal.parse(text), STUDIO_DAYS) if text else []
        lines.append(M("relay.studio_deadlines", n=STUDIO_DAYS) + (f" ({err})" if err else ""))
        for e in items:
            who = names.get(e["case"]) or e["case"]
            lines.append(f"- {e['date'][8:10]}/{e['date'][5:7]} {e['summary'] or '?'}" + (f" · {who}" if who else ""))
        if not items:
            lines.append("- " + M("relay.studio_none"))
    rule = " ".join(str(cal.C.get("studio_rule") or "").split())
    if rule:
        lines.append(M("relay.studio_rule", rule=rule))
    return "\n".join(lines + ["[/studio]"])


def with_scope(cmd, text):
    """1.73: `scope` del prompt: «studio» → il blocco [studio]…[/studio], una riga vuota, il testo. Uno scope
    sconosciuto, o assente, lascia il testo com'e'; il blocco non deve mai far perdere il prompt."""
    if cmd.get("scope") != "studio":
        return text
    try:
        return studio_block() + "\n\n" + text
    except Exception as e:   # noqa: BLE001 — config o calendario rotti: il prompt parte senza contesto
        log(f"studio: blocco non costruito ({type(e).__name__}): prompt senza scope")
        return text


def person_cards(session, tm):
    """02/12/2026 (sup-scheda-aperta-in-sessione-02-12): il blocco delle schede aperte della sessione da mettere in fondo al
    messaggio dell'app (cm-tasks.cards_block), e l'id che avra' il record del messaggio nella casella, gia' scritto nel comando
    `task ok --inbox` delle righe. Il messaggio dell'app arriva a una sessione di qui per il suo socket, come messaggio di
    un'altra sessione, e li' l'hook del prompt non aggiunge niente: il 02/12, dopo /clear, la sessione non sapeva della scheda
    e l'ok della persona non e' stato registrato. A una sessione su un altro host la riga «Ok della persona: …» (niente id: il
    giro degli host cerca il messaggio dalle parole). ("", None) senza schede; un errore non fa mai perdere il messaggio."""
    try:
        tk = _load("cm-tasks")
        con = tk.connect(create=False)
        if con is None:
            return "", None
        try:
            remote = tk.is_remote_session(tm)
            rid = None if remote else _load("cm-inbox").new_id(tm)
            # anche alla master solo le sue: l'elenco di tutte le sessioni resta quello dell'hook ai messaggi scritti li'
            lines = tk.person_lines(con, {session, tm}, inbox=rid, remote=remote, session=tm)
        finally:
            con.close()
        return (tk.cards_block(lines), rid) if lines else ("", None)
    except Exception as e:   # noqa: BLE001 — il messaggio parte senza il blocco
        log(f"schede: blocco non costruito ({type(e).__name__}): messaggio senza")
        return "", None


def talk_with_cards(tm, text, rid, *opts):
    """relay_talk con il segno che da' al record l'id `rid` scritto nel blocco delle schede (cm-inbox.claim_origin): put()
    lo preferisce al segno senza id di relay_talk. Se `talk` non l'ha consumato (non ha scritto il record), si toglie."""
    pre = None
    if rid:
        try:
            pre = _load("cm-inbox").claim_origin(tm, text, "relay", rec_id=rid)
        except Exception:   # noqa: BLE001 — senza segno il record ha un altro id: il comando lo dice («no message»)
            pre = None
    try:
        return relay_talk(tm, text, *opts)
    finally:
        if pre:
            pre.unlink(missing_ok=True)


def projects_list():
    """1.26 (02/10, chiesto dalla sessione dell'app, approvato dal maintainer alle 17:15): l'elenco completo dei progetti
    per «Lancia». /state li taglia a 10 e poi a 5 per stare negli 8 KB; qui ci sono tutti, di tutti gli account, con i
    campi di state.projects, dal piu' recente (last_used; i null in fondo) e poi per nome. text = JSON {projects, more};
    oltre TRANSCRIPT_MAX_BYTES si tolgono i meno recenti e more = true."""
    rows = [{"name": p.get("name", ""), "path": p.get("path", ""), "account": p.get("account", ""),
             "last_used": p.get("last_used") if isinstance(p.get("last_used"), int) else None} for p in inventory()]
    rows.sort(key=lambda p: (p["last_used"] is None, -(p["last_used"] or 0), p["name"]))
    more = False
    while rows and len(json.dumps({"projects": rows, "more": True}, ensure_ascii=False).encode()) > TRANSCRIPT_MAX_BYTES:
        rows.pop()
        more = True
    return True, json.dumps({"projects": rows, "more": more}, ensure_ascii=False)


SEARCH_MAX_HITS = 50
SEARCH_MAX_S = 10
SEARCH_DAYS = 7
SEARCH_SNIPPET = 160
_SEARCH_CACHE = {}   # path -> {size, mtime, end, cwd, entries: [(id, role, at, testo a una riga, testo piegato)]}
_SEARCH_LOCK = threading.Lock()   # la cache la toccano la ricerca e l'indicizzazione in background
_WARM = {"thread": None}


def _fold(t):
    """Il testo per il confronto: minuscole e niente accenti («Perché» -> «perche»)."""
    if t.isascii():
        return t.lower()
    return "".join(ch for ch in unicodedata.normalize("NFD", t) if not unicodedata.combining(ch)).casefold()


def _fold_map(t):
    """Come _fold, carattere per carattere: (piegato, indice nel testo originale di ogni carattere piegato)."""
    out, idx = [], []
    for i, ch in enumerate(t):
        f = _fold(ch)
        out.append(f)
        idx.extend([i] * len(f))
    return "".join(out), idx


def _search_file(path):
    """Le voci user e assistant di una trascrizione, dalla cache. Un file cresciuto si legge solo nella parte nuova,
    fino all'ultimo a capo (una riga a meta' si rilegge la volta dopo); uno cambiato in altro modo da capo."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    c = _SEARCH_CACHE.get(path)
    if c and c["size"] == st.st_size and c["mtime"] == st.st_mtime:
        return c
    if not c or st.st_size < c["end"]:
        c = {"end": 0, "entries": [], "cwd": None}
    with open(path, "rb") as f:
        f.seek(max(c["end"], st.st_size - 65536))
        tail = f.read(st.st_size - f.tell())
        nl = tail.rfind(b"\n")
        end = st.st_size - len(tail) + nl + 1 if nl >= 0 else c["end"]
        if c["cwd"] is None:
            f.seek(0)
            m = re.search(rb'"cwd":\s*("(?:[^"\\]|\\.)*")', f.read(65536))
            c["cwd"] = json.loads(m.group(1)) if m else ""
    if end > c["end"]:
        # offset un byte prima: transcript_entries scarta la prima riga (puo' essere a meta'), qui e' vuota
        for e in core.transcript_entries(path, max(0, c["end"] - 1), limit=end, text_max=10 ** 9, chat_only=True):
            t = re.sub(r"\s*\n\s*", " ", e["text"]).strip()
            if t:
                c["entries"].append((e["id"], e["role"], e["at"], t, _fold(t)))
    c.update(size=st.st_size, mtime=st.st_mtime, end=end)
    _SEARCH_CACHE[path] = c
    return c


def _snippet(text, folded_q):
    """(snippet, [inizio, fine]) intorno alla prima occorrenza: fino a SEARCH_SNIPPET caratteri, senza «…»."""
    folded, idx = _fold_map(text)
    i = folded.find(folded_q)
    if i < 0:   # piegato a pezzi non coincide col piegato intero (rarissimo): l'inizio del testo
        return text[:SEARCH_SNIPPET], [0, 0]
    a, b = idx[i], idx[i + len(folded_q) - 1] + 1
    if b - a >= SEARCH_SNIPPET:
        return text[a:a + SEARCH_SNIPPET], [0, SEARCH_SNIPPET]
    lo = max(0, min(a - (SEARCH_SNIPPET - (b - a)) // 2, len(text) - SEARCH_SNIPPET))
    return text[lo:lo + SEARCH_SNIPPET], [a - lo, b - lo]


def search_files(now=None):
    """(vive {trascrizione: riga}, insieme dei file, ordine dal piu' recente): le trascrizioni delle sessioni vive e
    quelle toccate negli ultimi SEARCH_DAYS giorni, dei due account."""
    now = now or time.time()
    live = {}
    for r in (_json_cmd("sessions", "--json", "--no-screen") or []):
        p = core.transcript_of(r)
        if p:
            live[os.path.realpath(p)] = r
    files = set(live)
    for acc in (CFG.get("accounts") or {}).values():
        for f in (Path(cm.expand(acc.get("config_dir") or "~/.claude")) / "projects").glob("*/*.jsonl"):
            if not cm.transcript_in_scope(CFG, f):   # 12/11 (supervisor-ambito-sessioni-12-11): solo l'ambito
                continue
            try:
                if now - f.stat().st_mtime <= SEARCH_DAYS * 86400:
                    files.add(os.path.realpath(str(f)))
            except OSError:
                pass
    order = sorted(files, key=lambda p: (os.path.getmtime(p) if os.path.exists(p) else 0), reverse=True)
    return live, files, order


def _trim():
    """Rende al sistema la memoria della lettura (le trascrizioni intere passano in memoria un file alla volta): senza,
    il relay restava a ~150 MB dopo l'indicizzazione invece dei ~40 della sola cache (misurato il 04/10)."""
    import gc
    gc.collect()
    try:
        import ctypes
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass   # non glibc (macOS, Windows): resta com'e'


def search_warm():
    """04/10 (dall'utente: dopo un riavvio del relay la ricerca rispondeva «nessun risultato» senza aver letto tutto):
    riempie la cache della ricerca leggendo tutte le trascrizioni, dalla piu' recente, un file alla volta col lock
    preso solo per quel file (una ricerca puo' passare in mezzo). La lanciano l'avvio di `serve` e una ricerca che si
    ferma ai 10 s."""
    t0, n = time.monotonic(), 0
    try:
        _, _, order = search_files()
        for p in order:
            with _SEARCH_LOCK:
                if _search_file(p):
                    n += 1
        _trim()
        log(f"search: cache pronta, {n} trascrizioni in {time.monotonic() - t0:.0f} s")
    except Exception as e:   # noqa: BLE001 — un aiuto in piu': mai far cadere il relay
        log(f"search: indicizzazione interrotta ({e})")


def search_warm_async():
    """Un solo giro di indicizzazione alla volta, in un thread che non trattiene l'uscita del processo."""
    th = _WARM["thread"]
    if th is not None and th.is_alive():
        return False
    _WARM["thread"] = threading.Thread(target=search_warm, name="search-warm", daemon=True)
    _WARM["thread"].start()
    return True


def search(arg):
    """1.27 (03/10, chiesto dalla sessione dell'app, approvato dal maintainer alle 16:57): cerca un testo nelle
    conversazioni di tutte le sessioni dei due account — le vive e le chiuse con la trascrizione degli ultimi 7 giorni;
    solo le voci user e assistant di `transcript` (niente strumenti, niente subagenti, user senza il prefisso del
    relay); maiuscole e accenti non contano. text = JSON {hits, more}: al massimo 50 hit e 60 KB, dal piu' recente;
    oltre, o dopo 10 s, quello trovato e more = true. La cache si riempie in background dall'avvio del relay (circa
    30 s per ~1 GB a settimana); una ricerca che arriva prima puo' fermarsi ai 10 s con more = true, e la cache finisce
    di riempirsi da sola."""
    q = " ".join(str(arg or "").split())
    if not q or len(q) > 200:
        return False, M("relay.cmd_search_bad_query")
    fq = _fold(q)
    t0 = time.monotonic()
    live, files, order = search_files()
    earlier = search_chains(live)
    hits, more = [], False
    for p in order:
        if len(hits) >= SEARCH_MAX_HITS and os.path.getmtime(p) < (hits[SEARCH_MAX_HITS - 1]["at"] or 0):
            more = True   # i file dopo sono tutti piu' vecchi dei 50 gia' trovati
            break
        if time.monotonic() - t0 > SEARCH_MAX_S:
            more = True
            search_warm_async()   # la cache finisce di riempirsi da sola: la ricerca dopo trova tutto
            break
        with _SEARCH_LOCK:
            c = _search_file(p)
        if not c:
            continue
        row = live.get(p) or earlier.get(p)
        cwd = (row or {}).get("cwd") or c["cwd"] or ""
        name = S.short_name(row.get("name") or row.get("tmux") or "", prefixes()) if row else (os.path.basename(cwd.rstrip("/")) or Path(p).parent.name)
        for eid, role, at, text, folded in c["entries"]:
            if fq in folded:
                snip, span = _snippet(text, fq)
                hits.append({"session": name, "live": bool(row), "project": cwd, "entry": eid, "role": role, "at": at,
                             "snippet": snip, "match": span, "sid": Path(p).stem})
        hits.sort(key=lambda h: (h["at"] is None, -(h["at"] or 0)))
    with _SEARCH_LOCK:
        for p in list(_SEARCH_CACHE):
            if p not in files:
                del _SEARCH_CACHE[p]
    if len(hits) > SEARCH_MAX_HITS:
        hits, more = hits[:SEARCH_MAX_HITS], True
    while hits and len(json.dumps({"hits": hits, "more": True}, ensure_ascii=False).encode()) > TRANSCRIPT_MAX_BYTES:
        hits.pop()
        more = True
    return True, json.dumps({"hits": hits, "more": more}, ensure_ascii=False)


def search_chains(live):
    """1.127: {trascrizione: riga viva} delle conversazioni di prima (catena 1.126) delle sessioni vive: un risultato in
    una di loro porta il nome della sessione, e op transcript «around» lo trova seguendo la catena."""
    out = {}
    for r in live.values():
        for c in chain_of(r, r.get("tmux") or ""):
            out.setdefault(os.path.realpath(c["path"]), r)
    return out


HOME_ORDER_MAX = 16
HOME_ORDER_KEY_MAX = 32


def home_order_valid(v):
    """Una lista di chiavi diverse, stringhe non vuote: il relay non ne controlla l'elenco (l'app ignora le sconosciute e
    accoda quelle mancanti), cosi' una sezione nuova non chiede una release."""
    return (isinstance(v, list) and len(v) <= HOME_ORDER_MAX and len(set(map(str, v))) == len(v)
            and all(isinstance(x, str) and 0 < len(x) <= HOME_ORDER_KEY_MAX for x in v))


def home_order_read():
    """1.97: l'ordine unico delle sezioni della home, o None (il predefinito dell'app)."""
    v = read_json(rdir() / "home-order.json", None)
    return list(v) if v and home_order_valid(v) else None


def home_order_op(arg):
    """1.97 (30/10, «Ok, falla così»): arg = array JSON in stringa delle chiavi; vuoto, assente o [] torna al predefinito."""
    a = str(arg or "").strip()
    try:
        v = json.loads(a) if a else []
    except ValueError:
        v = None
    if not home_order_valid(v):
        return False, M("relay.cmd_home_order_bad_arg", max=HOME_ORDER_MAX, key_max=HOME_ORDER_KEY_MAX)
    if not v:
        (rdir() / "home-order.json").unlink(missing_ok=True)
        return True, M("relay.cmd_home_order_cleared")
    write_json(rdir() / "home-order.json", v)
    return True, M("relay.cmd_home_order_saved")


MAX_SESSIONS_MIN, MAX_SESSIONS_MAX = 1, 20


def max_sessions_op(arg):
    """1.145 (13/11/2026, supervisor-max-sessioni-app-13-11): il massimo delle sessioni dall'app. arg = un intero fra
    MAX_SESSIONS_MIN e MAX_SESSIONS_MAX (stringa o numero). Scrive SOLO sessions.max_sessions nella config utente in uso
    (il resto del file com'e', in un passo solo); una config che non si legge non si tocca. Vale subito: la config del
    demone e dei moduli che tiene caricati (i consigli di cm-system, kpi_health.sessions_max) si rilegge qui, e il tetto
    dei lanci legge il file a ogni lancio. text = JSON {max_sessions}."""
    global CFG, R, _SYS_LAST
    a = "" if arg is None or isinstance(arg, bool) else str(arg).strip()
    if not re.fullmatch(r"\d{1,3}", a) or not MAX_SESSIONS_MIN <= int(a) <= MAX_SESSIONS_MAX:
        return False, M("relay.cmd_max_sessions_bad_arg", min=MAX_SESSIONS_MIN, max=MAX_SESSIONS_MAX)
    n = int(a)
    target = cm.config_path()
    try:
        raw = json.loads(target.read_text()) if target.is_file() else {}
    except (OSError, ValueError) as e:
        return False, M("relay.cmd_max_sessions_config", error=str(e)[:120])
    if not isinstance(raw, dict):
        return False, M("relay.cmd_max_sessions_config", error="not an object")
    raw["sessions"] = dict(raw.get("sessions") if isinstance(raw.get("sessions"), dict) else {}, max_sessions=n)
    try:
        mode = (target.stat().st_mode & 0o777) if target.is_file() else 0o600
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(raw, ensure_ascii=False, indent=2) + "\n")
        os.chmod(tmp, mode)
        os.replace(tmp, target)
    except OSError as e:
        return False, M("relay.cmd_max_sessions_config", error=str(e)[:120])
    CFG = cm.load(warn=False)
    R = CFG["relay"]
    for mod in (SY, KPI):   # i moduli che il demone tiene caricati hanno la loro copia della config
        if mod is not None and hasattr(mod, "CFG"):
            mod.CFG = CFG
    _SYS_LAST = (0.0, None)   # i consigli si rifanno alla prossima push, col massimo nuovo
    log(f"max_sessions_set: sessions.max_sessions = {n} in {target}")
    return True, json.dumps({"max_sessions": n})


TIMELINE_MAX_S = 7 * 86400


def timeline_page(session, arg):
    """1.29 (03/10, fase 2 approvata dal maintainer alle 18:32): la cronologia di cosa hanno fatto le sessioni per il
    riepilogo del telefono, da `supervisor timeline`: per sessione prompt, test, commit, esiti e compiti in ordine di
    tempo. session = un nome di sessions[].name o null per tutte; project come state.sessions[].project; arg = «6h», «90m», «2d» (al massimo 7 giorni) o un
    epoch s da cui partire; null = 6h. text = JSON {since, sessions, more}; oltre 60 KB si tolgono gli eventi piu'
    vecchi della sessione piu' lunga e more = true."""
    a = str(arg or "6h").strip()
    now = float(os.environ.get("CM_RELAY_NOW") or time.time())   # CM_RELAY_NOW: solo per i test, con dati di prova datati
    m = re.fullmatch(r"(\d{1,4})([mhd])", a)
    if m:
        secs = int(m.group(1)) * {"m": 60, "h": 3600, "d": 86400}[m.group(2)]
    elif re.fullmatch(r"\d{9,11}", a):
        secs = now - int(a)
    else:
        return False, M("relay.cmd_timeline_bad_arg", arg=a)
    if secs <= 0 or secs > TIMELINE_MAX_S:
        return False, M("relay.cmd_timeline_bad_arg", arg=a)
    tl = _load("cm-timeline").timeline(secs, str(session) if session else None, now=now,
                                       live=live_rows())
    root = cm.expand(CFG["workspace"]["root"])
    for r in tl["sessions"]:
        r["project"] = S.project_of(r["project"], root)   # come state.sessions[].project: relativo alla radice
    more = False
    while tl["sessions"] and len(json.dumps(dict(tl, more=True), ensure_ascii=False).encode()) > TRANSCRIPT_MAX_BYTES:
        big = max(tl["sessions"], key=lambda r: len(r["events"]))
        big["events"].pop(0)
        if not big["events"]:
            tl["sessions"].remove(big)
        more = True
    return True, json.dumps(dict(tl, more=more), ensure_ascii=False)


TRANSCRIPT_MAX_N = 200
TRANSCRIPT_MAX_BYTES = 60000   # 1.22: il JSON di una pagina in /result; oltre si toglie dalla parte vecchia e more=true
TRANSCRIPT_WINDOWS = (2 * 1024 * 1024, 16 * 1024 * 1024, None)   # si legge dalla coda, e si allarga solo se serve


LIVE_ROWS_TTL_S = 120   # 29/10: anche ogni push le rinnova (collect_sources); prima 10 s, una CLI a ogni lettura della web app
_LIVE = {"at": 0.0, "rows": None}
# 29/10 (note di claude-observe, «win:workspace-61 is not running» ×22): le righe viste nelle righe vive, per nome,
# anche dopo che la sessione si chiude — una di win o un nome «-2» non stanno nel registro, e la chat aperta sul
# telefono le chiede ancora. In processo, al piu' SEEN_MAX nomi (i piu' vecchi escono)
_SEEN = {}
SEEN_MAX = 300


def live_set(rows):
    """Le righe vive nuove (sotto _LIVE_LOCK): in _LIVE per LIVE_ROWS_TTL_S e, per nome, in _SEEN."""
    _LIVE.update(at=time.time(), rows=rows)
    for r in rows or []:
        k = r.get("tmux") or r.get("name")
        if k:
            _SEEN.pop(k, None)
            _SEEN[k] = dict(r)
    while len(_SEEN) > SEEN_MAX:
        _SEEN.pop(next(iter(_SEEN)))
_LIVE_LOCK = threading.Lock()


def live_rows():
    """29/10: le righe vive per le letture dell'app (timeline, kpi): quelle dell'ultima push se hanno meno di
    LIVE_ROWS_TTL_S, altrimenti `sessions --json --no-screen` (e restano per le letture dopo). Una copia."""
    with _LIVE_LOCK:
        rows = _LIVE["rows"] if _LIVE["rows"] is not None and time.time() - _LIVE["at"] < LIVE_ROWS_TTL_S else None
    if rows is None:
        rows = _json_cmd("sessions", "--json", "--no-screen")
        if rows is not None:
            with _LIVE_LOCK:
                live_set(rows)
    return copy.deepcopy(rows or [])


def live_row(tm):
    """16/10 (relay al 50% di CPU): la riga viva di una sessione per le letture che il telefono e la web app ripetono
    (transcript, diff, changes, file). Le righe di `sessions --json --no-screen` restano in processo LIVE_ROWS_TTL_S;
    un nome che non c'e' (sessione appena lanciata) le rilegge subito. Una copia, o None.
    04/11 (supervisor-chat-vuota-04-11): un nome corto come lo mostra l'app («x» per la tmux «pix-x», quando la mappa
    dei nomi dell'ultima push non lo traduce) trova la sua riga se e' una sola; il nome esatto vince sempre."""
    def pick(rows):
        exact = next((r for r in rows or [] if (r.get("tmux") or r.get("name")) == tm), None)
        if exact is not None:
            return exact
        short = [r for r in rows or [] if S.short_name(r.get("tmux") or r.get("name") or "", prefixes()) == tm]
        return short[0] if len(short) == 1 else None
    with _LIVE_LOCK:
        rows = _LIVE["rows"] if _LIVE["rows"] is not None and time.time() - _LIVE["at"] < LIVE_ROWS_TTL_S else None
    hit = pick(rows)
    if hit is None:
        rows = _json_cmd("sessions", "--json", "--no-screen")
        if rows is not None:
            with _LIVE_LOCK:
                live_set(rows)
        hit = pick(rows)
    return dict(hit) if hit else None


SID_RE = re.compile(r"[A-Za-z0-9-]{1,80}")


def transcript_by_sid(sid):
    """1.82 (24/10, «Nel riepilogo della notte, ogni scheda deve essere cliccabile e portarmi alla sessione che ha
    lavorato»): la trascrizione di una conversazione anche chiusa, dal suo id — in projects/ di ogni account, poi
    nelle copie locali delle sessioni sugli altri host. None se non c'e'."""
    if not SID_RE.fullmatch(sid or ""):
        return None
    dirs = [Path(cm.expand(a.get("config_dir") or "~/.claude")) / "projects" for a in (CFG.get("accounts") or {}).values()] or [Path(cm.expand("~/.claude")) / "projects"]
    for d in dirs:
        hit = next(iter(sorted(d.glob(f"*/{sid}.jsonl"))), None) if d.is_dir() else None
        if hit:
            return str(hit) if cm.transcript_in_scope(CFG, hit) else None   # 12/11 (supervisor-ambito-sessioni-12-11): solo l'ambito
    mirror = Path(cm.expand(CFG["state_dir"])) / "hosts" / "transcripts"
    hit = next(iter(sorted(mirror.glob(f"*/{sid}.jsonl"))), None) if mirror.is_dir() else None
    return str(hit) if hit and cm.transcript_in_scope(CFG, hit) else None


# ------------------------------------------------------------------ 1.126 (05/11/2026, supervisor-catena-trascrizioni-05-11)
# Dopo un /clear (anche quello automatico dopo un handoff), un riavvio o una ripresa la sessione scrive in una trascrizione
# nuova, e la chat del telefono perdeva le risposte di prima. La chat segue la catena delle conversazioni della stessa
# sessione (fino a CHAIN_DAYS), con una voce «separator» per ogni passaggio: il motivo e l'ora dal PC.
CHAIN_DAYS = 7
CHAIN_MAX = 12
LEDGER_TAIL = 16 * 1024 * 1024
_CHAIN_CACHE = {}


def _ledger_rows():
    """Le righe start/end della coda del ledger (cache finche' il file non cambia)."""
    f = Path(cm.expand(CFG["state_dir"])) / "ledger.jsonl"
    try:
        st = f.stat()
    except OSError:
        return []
    key = (st.st_mtime, st.st_size)
    if _CHAIN_CACHE.get("key") == key:
        return _CHAIN_CACHE["rows"]
    rows = []
    try:
        with open(f, "rb") as fh:
            fh.seek(max(0, st.st_size - LEDGER_TAIL))
            raw = fh.read().decode("utf-8", "replace").splitlines()
    except OSError:
        raw = []
    in_scope = cm.scope_filter(CFG)   # 17/11: le cartelle ammesse una volta per il ciclo
    for ln in raw:
        if '"event": "start"' not in ln and '"event": "end"' not in ln:
            continue
        try:
            r = json.loads(ln)
            r["_at"] = __import__("datetime").datetime.fromisoformat(r.get("ts") or "").timestamp()
        except (ValueError, TypeError):
            continue
        if not in_scope(r.get("cwd") or "", r.get("host")):   # 12/11: fuori dall'ambito
            continue
        rows.append(r)
    _CHAIN_CACHE.update(key=key, rows=rows)
    return rows


def _separator(newer_sid, start):
    """La voce fra due conversazioni: reason clear|startup|resume|restart, memory none|handoff|all, alla partenza della nuova."""
    reason = "restart" if start.get("restart") else (start.get("source") or "startup")
    if reason == "resume" or start.get("restart") == "resume":
        memory = "all"
    else:
        memory = "handoff" if start.get("handoff") else "none"
    at = int(start.get("_at") or 0)
    hm = time.strftime("%H:%M", time.localtime(at))
    return {"id": f"sep-{newer_sid[:12]}-{at}", "role": "separator", "reason": reason, "at": at, "memory": memory,
            "handoff": start.get("handoff") or None, "text": M(f"relay.chat_sep_{memory}", what=M(f"relay.chat_reason_{reason}"), time=hm)}


def conversation_chain(sid, cwd="", tm="", now_=None):
    """[{sid, path, sep}] delle conversazioni prima di `sid` nella stessa sessione, dalla piu' recente; sep e' la voce
    che apre la conversazione dopo di lei. Il legame: prev_sid nella riga start (dal 05/11), altrimenti, per un /clear,
    la riga end con reason clear della stessa tmux (o cartella) pochi secondi prima. Fino a CHAIN_DAYS e CHAIN_MAX."""
    now_ = now_ or time.time()
    rows = _ledger_rows()
    out, seen, cur = [], {sid}, sid
    for _ in range(CHAIN_MAX):
        st = next((r for r in rows if r.get("event") == "start" and r.get("session_id") == cur and r.get("source") != "compact"), None)
        if not st:
            break
        prev = st.get("prev_sid")
        if not prev and st.get("source") == "clear":
            cand = [r for r in rows if r.get("event") == "end" and r.get("reason") == "clear" and 0 <= st["_at"] - r["_at"] <= 30
                    and r.get("session_id") not in seen
                    and ((r.get("tmux") == st.get("tmux")) if (r.get("tmux") and st.get("tmux")) else (r.get("cwd") == st.get("cwd")))]
            prev = cand[-1]["session_id"] if cand else None
        if not prev or prev in seen or now_ - st["_at"] > CHAIN_DAYS * 86400:
            break
        path = transcript_by_sid(prev)
        if not path:
            break
        out.append({"sid": prev, "path": path, "sep": _separator(cur, st)})
        seen.add(prev)
        cur = prev
    return out


COMPACT_RE = re.compile(rb'"subtype"\s*:\s*"compact_boundary"')


def _with_compacts(path, start, entries):
    """Le voci di un file con una «separator» leggera (reason compact, memory summary) a ogni compattazione."""
    seps = []
    try:
        with open(path, "rb") as f:
            f.seek(start)
            for ln in f:
                if not COMPACT_RE.search(ln):
                    continue
                try:
                    d = json.loads(ln)
                except ValueError:
                    continue
                at = int(core._turn_epoch(d.get("timestamp")))
                hm = time.strftime("%H:%M", time.localtime(at))
                seps.append({"id": f"sep-{str(d.get('uuid') or at)[:36]}", "role": "separator", "reason": "compact", "at": at,
                             "memory": "summary", "handoff": None, "text": M("relay.chat_sep_summary", what=M("relay.chat_reason_compact"), time=hm)})
    except OSError:
        return entries
    if not seps:
        return entries
    out = list(entries)
    for sep in seps:
        i = next((k for k, e in enumerate(out) if int(e.get("at") or 0) > sep["at"]), len(out))
        out.insert(i, sep)
    return out


def transcript_page(session, tm, arg, sid=None):
    """1.22 (30/09): la chat di una sessione per il telefono. arg «n» = le ultime n voci; «n:before=<id>» = le n
    prima di quella voce; «n:after=<id>» = le prime n dopo (il telefono lo ripete a scheda aperta, e costa poco:
    basta la coda del file). text = JSON {entries, more}. 1.82: con `sid` (session null) la conversazione di quell'id,
    anche chiusa, in sola lettura. 1.127: «n:around=<id>» = n voci attorno a quella (il risultato di una ricerca), con
    anchor, more (c'e' altro prima) e more_after (c'e' altro dopo). 1.184: «n:at=<epoch>» = lo stesso, attorno alla prima
    voce da quell'ora in poi («Apri in chat» su un lavoro)."""
    m = re.fullmatch(r"\s*(\d{1,4})\s*(?::\s*(before|after|around|at)=([A-Za-z0-9._-]{1,80}))?\s*", str(arg or "50"))
    if not m or not int(m.group(1)) or (m.group(2) == "at" and not re.fullmatch(r"\d{1,12}", m.group(3))):
        return False, M("relay.cmd_transcript_bad_arg", arg=str(arg or ""))
    n, mode, ref = min(int(m.group(1)), TRANSCRIPT_MAX_N), m.group(2), m.group(3)
    if sid is not None:
        path = transcript_by_sid(sid)
        if not path:
            return False, M("relay.cmd_transcript_no_sid", sid=S.one_line(str(sid))[:80] or "?")
        return transcript_read(path, n, mode, ref)
    row = live_row(tm)
    if not row:
        # 28/10 (note di claude-observe, «X is not running» su decine di sessioni): la chat di una sessione chiusa,
        # chiesta per nome, si legge dal registro in sola lettura come quella per id (1.82)
        row = session_row(tm)
        if not row:
            # 29/10: una sessione appena chiusa fuori registro (di win, un nome «-2»): la riga vista prima
            with _LIVE_LOCK:
                row = dict(_SEEN[tm]) if tm in _SEEN else None
        path = core.transcript_of(row) if row else None
        if not path:
            return False, M("relay.cmd_interrupt_gone", name=session)
        return transcript_read(path, n, mode, ref, lambda: chain_of(row, tm))
    if row.get("host") and row.get("host") != "local":
        # 09/10: la chat di una sessione su un altro host: prima i byte nuovi del suo transcript, nella copia locale
        try:
            got = _load("cm-hosts").sync_transcript(row["host"], row.get("remote_name") or str(row.get("name") or "").split(":", 1)[-1], row.get("session_id") or "")
            if got:
                row["transcript"] = str(got)
        except Exception:   # noqa: BLE001 — host irraggiungibile: si mostra la copia che c'e'
            pass
    path = core.transcript_of(row)
    if not path and row.get("session_id") and not (row.get("host") and row.get("host") != "local"):
        # 04/11 (supervisor-chat-vuota-04-11): il file per id, in projects/ di ogni account, se quello della riga manca
        path = transcript_by_sid(str(row["session_id"]))
    if not path:
        # 04/11 (supervisor-chat-vuota-04-11, il maintainer: «dopo la ricarica della PWA … restano solo quelli dell'utente»): fino
        # a ieri una pagina vuota con ok (28/10, «sessione appena partita»), che l'app prende per la conversazione intera
        # e mette al posto delle voci che ha. Ora un rifiuto col motivo: l'app tiene quello che ha e riprova
        return False, M("relay.cmd_transcript_missing", name=session)
    return transcript_read(path, n, mode, ref, lambda: chain_of(row, tm))   # la catena solo se serve: legge il ledger intero


def chain_of(row, tm):
    """La catena di una sessione di qui (le sessioni degli altri host non hanno ledger qui: nessuna)."""
    if not row or not row.get("session_id") or (row.get("host") and row.get("host") != "local"):
        return []
    try:
        return conversation_chain(str(row["session_id"]), row.get("cwd") or "", row.get("tmux") or tm or "")
    except Exception:   # noqa: BLE001 — la catena e' un di piu': la conversazione di adesso c'e' comunque
        return []


# 16/11/2026 (supervisor-hook-lenti-16-11). Misurato sul Chromebook: il demone al 27% di CPU di media (62% in un thread),
# e nel log 29 «transcript master · 200:after=<id>» in dieci minuti, uno ogni 20 s, dalla chat aperta nella web app su
# una trascrizione di 37,9 MB. Ogni lettura analizzava almeno 2 MB di JSON e leggeva il ledger intero per la catena; con
# una voce che la finestra non contiene si allargava fino al file intero, e alle conversazioni di prima, a ogni giro.
TRANSCRIPT_CACHE_S = 120      # una pagina gia' calcolata vale finche' il file non cambia, e al piu' due minuti
TRANSCRIPT_CACHE_N = 120
AFTER_WINDOW_MAX = 16 * 1024 * 1024   # «after» non legge mai il file intero: oltre, le ultime voci con reset
_TR_LOCK = threading.Lock()
_TR_CACHE = {}    # (path, n, mode, ref) → (dimensione, mtime_ns, quando, risposta)
_TR_MISS = {}     # (path, ref) → quando: una voce cercata e non trovata non compare dopo (gli id sono casuali)


def transcript_read(path, n, mode, ref, chain=None):
    """La pagina di voci di una trascrizione (vedi transcript_page), dalla cache se il file e' quello di prima: la
    chat aperta ripete «after=<ultima voce>» ogni pochi secondi, e a sessione ferma la risposta e' la stessa. `chain`
    puo' essere una funzione: la catena delle conversazioni si calcola solo se la pagina arriva all'inizio del file."""
    try:
        st = os.stat(path)
    except OSError:
        return _transcript_read(path, n, mode, ref, chain)
    key, now_ = (str(path), n, mode, ref), time.time()
    with _TR_LOCK:
        hit = _TR_CACHE.get(key)
    if hit and hit[0] == st.st_size and hit[1] == st.st_mtime_ns and now_ - hit[2] < TRANSCRIPT_CACHE_S:
        return hit[3]
    res = _transcript_read(path, n, mode, ref, chain)
    with _TR_LOCK:
        if len(_TR_CACHE) >= TRANSCRIPT_CACHE_N:
            for k in sorted(_TR_CACHE, key=lambda k: _TR_CACHE[k][2])[:TRANSCRIPT_CACHE_N // 2]:
                _TR_CACHE.pop(k, None)
        _TR_CACHE[key] = (st.st_size, st.st_mtime_ns, now_, res)
    return res


def _transcript_read(path, n, mode, ref, chain=None):
    """La pagina di voci di una trascrizione (vedi transcript_page). 1.126: `chain` = le conversazioni di prima della
    stessa sessione (conversation_chain): quando la pagina arriva all'inizio del file, o la voce chiesta non c'e', si
    legge anche la precedente, con la sua voce «separator» in mezzo."""
    size = os.path.getsize(path)
    t_at = int(ref) if mode == "at" else None

    def entry_at(es):
        """1.184: la prima voce da t_at in poi, o l'ultima; None se la conversazione letta fin qui comincia dopo."""
        es = [e for e in es if e.get("at") and e.get("role") != "separator"]
        if not es or es[0]["at"] > t_at:
            return None
        return next((e["id"] for e in es if e["at"] >= t_at), es[-1]["id"])
    with _TR_LOCK:
        missed = mode == "after" and bool(ref) and (str(path), ref) in _TR_MISS
    for window in TRANSCRIPT_WINDOWS:
        start = 0 if window is None or window >= size else size - window
        entries = core.transcript_entries(path, start, diff_cap=(DF.ENTRY_LINES, DF.ENTRY_BYTES))
        ids = [e["id"] for e in entries]
        if t_at is not None:
            ref = entry_at(entries)
            mode = "around" if ref else "at"
            if not ref and start:
                continue
        if ref and ref not in ids and start:
            # 16/11: «after» su una voce che non c'e' non allarga fino al file intero (ne' oltre la prima finestra, se
            # si sa gia' che manca): la risposta e' comunque le ultime voci con reset
            if mode == "after" and (missed or (window is not None and window >= AFTER_WINDOW_MAX)):
                break
            continue   # la voce e' piu' indietro: si allarga la finestra
        if not ref and len(entries) < n and start:
            continue
        # 13/11 (supervisor-before-finestra-13-11): la voce c'e' ma fra le prime della finestra, e prima di lei il file
        # continua: si allarga anche qui, o «before» la' dava una pagina corta, vuota se era la prima, con more true
        if ref and start and ((mode == "before" and ids.index(ref) < n) or (mode == "around" and ids.index(ref) < (n - 1) // 2)):
            continue
        break
    entries = _with_compacts(path, start, entries)
    ids = [e["id"] for e in entries]
    # la catena solo quando serve (legge il ledger intero): la pagina e' arrivata all'inizio del file. E non per una voce
    # di «after» che si sa gia' mancare: le conversazioni di prima sono state lette una volta, non c'era
    older = [] if start or missed else list((chain() if callable(chain) else chain) or [])
    # 1.126: la conversazione di prima entra quando serve: la voce chiesta e' la' (la chat aperta dopo un /clear), o la
    # pagina dal fondo (o prima di una voce) arriva all'inizio di questo file
    while older:
        need = (ref and ref not in ids) or (not ref and (len(entries) < n or mode == "at")) or \
               (mode == "before" and ref in ids and ids.index(ref) - n < 0) or \
               (mode == "around" and ref in ids and ids.index(ref) - (n - 1) // 2 < 0)
        if not need:
            break
        prev = older.pop(0)
        try:
            pe = _with_compacts(prev["path"], 0, core.transcript_entries(prev["path"], 0, diff_cap=(DF.ENTRY_LINES, DF.ENTRY_BYTES)))
        except OSError:
            older = []
            break
        entries = pe + [prev["sep"]] + entries
        ids = [e["id"] for e in entries]
        if mode == "at" and entry_at(entries):
            mode, ref = "around", entry_at(entries)
    reset = False
    if mode == "at":
        return False, M("relay.cmd_transcript_unknown", id=time.strftime("%d/%m %H:%M", time.localtime(t_at)))
    if ref and ref not in ids:
        if mode != "after":
            return False, M("relay.cmd_transcript_unknown", id=ref)
        with _TR_LOCK:   # 16/11: la prossima volta niente finestre larghe ne' conversazioni di prima per questa voce
            if len(_TR_MISS) >= 500:
                _TR_MISS.clear()
            _TR_MISS[(str(path), ref)] = time.time()
        # 1.93 (28/10, «no entry … in the transcript» ×525 nelle note di claude-observe): la chat aperta chiede le voci
        # dopo l'ultima che ha; dopo un riavvio o un /clear quella voce non c'e' piu' e ogni giro falliva. Le ultime n
        # voci con reset true: l'app sostituisce la lista
        mode, ref, reset = None, None, True
    more_after = None
    if mode == "after":
        i = ids.index(ref) + 1
        page, more = entries[i:i + n], len(entries) > i + n
    elif mode == "around":
        # 1.127 (06/11, il maintainer: «la ricerca avrebbe dovuto riportarmi a quel punto del transcript della chat»):
        # meta' prima, la voce, il resto dopo; vicino a un capo la pagina si sposta dall'altra parte
        k = ids.index(ref)
        lo = max(0, k - (n - 1) // 2)
        hi = min(len(entries), lo + n)
        lo = max(0, hi - n)
        page = entries[lo:hi]
        more, more_after = lo > 0 or bool(start) or bool(older), hi < len(entries)
    else:
        end = ids.index(ref) if mode == "before" else len(entries)
        page = entries[max(0, end - n):end]
        more = end - n > 0 or bool(start) or bool(older)
    page = [dict(e, diff=DF.redact_diff(e["diff"])) if e.get("diff") else e for e in page]   # 1.72: solo le voci che escono
    def body(pg):
        b = {"entries": pg, "more": bool(more)}
        if mode == "around":
            b.update(more_after=bool(more_after), anchor=ref)
        return b
    while page and len(json.dumps(body(page), ensure_ascii=False).encode()) > TRANSCRIPT_MAX_BYTES:
        if mode == "after":
            page = page[:-1]
        elif mode == "around":
            # si toglie dal capo piu' lontano dalla voce, che resta sempre
            k = next(i for i, e in enumerate(page) if e["id"] == ref)
            if len(page) == 1:
                break
            if k < len(page) - 1 - k:
                page, more_after = page[:-1], True
            else:
                page, more = page[1:], True
            continue
        else:
            page = page[1:]
        more = True
    return True, json.dumps({**body(page), **({"reset": True} if reset else {})}, ensure_ascii=False)


def session_row(tm):
    """1.72: la riga di una sessione, viva da `sessions --json` o chiusa dal registro: la vista «Modifiche» funziona
    anche a sessione chiusa, perche' la cartella c'e' ancora. None se non si trova."""
    row = live_row(tm)
    if row:
        return row
    s_ = next((x for x in (_json_cmd("registry", "--good", expect="{") or {}).get("sessioni", []) if x.get("nome") == tm), None)
    if not s_:
        return None
    return {"tmux": tm, "name": tm, "status": "dead", "cwd": s_.get("cartella") or "", "account": s_.get("account") or "",
            "session_id": s_.get("session_id") or ""}


def diff_op(session, tm, arg):
    """1.72 (15/10, il diff dal telefono): «Mostra tutto» sotto un passaggio. arg = l'id della voce di `transcript`;
    text = il suo `diff` intero, fino a DF.FULL_LINES righe e DF.RESULT_BYTES byte, mascherato."""
    ref = str(arg or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", ref):
        return False, M("relay.cmd_diff_bad_arg", arg=ref)
    row = session_row(tm)
    if not row:
        return False, M("relay.cmd_file_no_session", name=session or "?")
    path = core.transcript_of(row)
    if not path:
        return False, M("relay.cmd_transcript_none", name=session)
    size, hit = os.path.getsize(path), None
    for window in TRANSCRIPT_WINDOWS:
        start = 0 if window is None or window >= size else size - window
        hit = next((e for e in core.transcript_entries(path, start, diff_cap=(DF.FULL_LINES, DF.RESULT_BYTES)) if e["id"] == ref), None)
        if hit or not start:
            break
    if not hit:
        return False, M("relay.cmd_transcript_unknown", id=ref)
    if not hit.get("diff"):
        return False, M("relay.cmd_diff_none", id=ref)
    return True, json.dumps(DF.redact_diff(hit["diff"]), ensure_ascii=False)


def silence_op(cmd, arg):
    """1.159 (23/11/2026, supervisor-silenzio-assenso-23-11): «Dai per risolto se tace». arg = l'id del compito, text = la
    scadenza (3d, 48h, AAAA-MM-GG; vuoto = 3 giorni) o «off» per toglierla. La mette sulla carta di ok aperta del compito,
    altrimenti sulle sue prove da fare (`supervisor task silenzio`). Le regole del registro: mai per una scelta ne' per
    release, push, deploy, merge, pagamenti, invii a clienti. Non e' un ok: il compito si chiude alla scadenza solo col
    controllo verde."""
    why = _touch_refused(cmd, "silence")
    if why:
        return False, why
    tid = str(arg or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", tid):
        return False, M("relay.cmd_silence_bad_arg", arg=tid)
    text = str(cmd.get("text") or "").strip()
    if text and not re.fullmatch(r"off|\d{1,3}[dh]|\d{4}-\d\d-\d\d(?:T\d\d:\d\d)?", text):
        return False, M("relay.cmd_silence_bad_text", text=text[:40])
    rc, out = run_cm("task", "silenzio", tid, *([text] if text else []), "--json")
    if rc != 0:
        return False, fail_line(out, "silence failed")
    try:
        res = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return False, fail_line(out, "silence failed")
    return True, res["text"], {"task": tid, "silence_until": res.get("silence_until"), "on": res.get("on")}


def subagents_op(session, tm):
    """1.158 (23/11/2026, supervisor-sottoagenti-23-11): l'elenco dei sottoagenti di una sessione, come il campo
    `subagents` dello stato ma con fino a SA.OP_ITEMS voci. Per una sessione su un altro host le voci che porta lo stato
    dell'host (al piu' tre). {"subagents": null} se non ne ha lanciati."""
    row = session_row(tm)
    if not row:
        return False, M("relay.cmd_file_no_session", name=session or "?")
    SA = _load("cm-subagents")
    alive = row.get("status") != "dead"
    if row.get("host") and row.get("host") != "local":
        sub = row.get("subagents") if isinstance(row.get("subagents"), dict) else None
    else:
        d = SA.session_dir(core.transcript_of(row))
        sub = SA.summary(d, alive=alive, n_items=SA.OP_ITEMS) if d else None
    if not sub or not sub.get("n"):
        return True, json.dumps({"subagents": None})
    out = S.subagents_field(sub, alive, n_items=SA.OP_ITEMS)
    return True, json.dumps({"subagents": out}, ensure_ascii=False)


def changes_op(session, tm, arg):
    """1.72: la vista «Modifiche» di una sessione. arg null = tutta la cartella (50 file, 2000 righe), «file=<path>» = un
    file solo come lo elenca `files` (5000 righe). Con git tutto rispetto a HEAD (cm-diff.view); fuori da git, o per
    una sessione su un altro host, i passaggi di modifica della conversazione (source «transcript»)."""
    a = str(arg or "").strip()
    want = a[5:].strip() if a.startswith("file=") else None
    if a and not want:
        return False, M("relay.cmd_changes_bad_arg", arg=a)
    row = session_row(tm)
    if not row or not row.get("cwd"):
        return False, M("relay.cmd_file_no_session", name=session or "?")
    now = time.time()
    try:
        v = DF.view(row["cwd"], want, now) if not row.get("host") or row.get("host") == "local" else None
        if v is None:
            path = core.transcript_of(row)
            # 17/10/2026: solo le righe delle scritture e dei loro risultati, non tutta la chat
            diffs = core.transcript_diffs(path, (DF.FULL_LINES, DF.RESULT_BYTES)) if path else []
            v = DF.view_from_passages(diffs, row["cwd"], want, now)
    except DF.GitTimeout:
        return False, M("relay.cmd_changes_timeout")
    except DF.NotListed:
        return False, M("relay.cmd_changes_not_listed", path=want)
    return True, json.dumps(v, ensure_ascii=False)


DECISION_TEXT_MAX = 2000


def from_device(cmd):
    """1.37: da dove arriva, a parole, per il registro e per la master («dal telefono», «dalla web app»…)."""
    dev = str(cmd.get("device") or "")
    return M(f"relay.from_{dev}") if dev in DEVICE_OPS else M("relay.from_app")


def approval_close(cmd, arg):
    """1.129 (06/11/2026, supervisor-approval-close-06-11): la carta di un compito in «Da approvare» si chiude sempre.
    `task withdraw` nel processo del relay: la richiesta esce come superata, il compito torna a lavorare, sessione e
    master lo sanno. Un compito che non aspetta piu' risponde ok lo stesso (closed false): la carta non resta mai
    bloccata. Solo un id sconosciuto e' un errore."""
    tid = str(arg or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", tid):
        return False, M("relay.cmd_close_unknown", task=tid[:80] or "?")
    reason = S.one_line(str(cmd.get("text") or "").strip())[:300] if isinstance(cmd.get("text"), str) else ""
    by = str(cmd.get("by") or "app")
    tk = _load("cm-tasks")
    con = tk.connect()
    try:
        if not con.execute("SELECT 1 FROM tasks WHERE id=?", (tid,)).fetchone():
            return False, M("relay.cmd_close_unknown", task=tid)
        row = tk.get_task(con, tid)
        quick = tk.is_quick(row)
        res = tk.withdraw(con, tid, by, f"{reason} ({from_device(cmd)})" if reason else from_device(cmd), tell=not quick, person=True)
    except SystemExit as e:
        return False, fail_line(str(e), "task withdraw failed")
    finally:
        con.close()
    if quick and res["closed"]:
        quick_answer(cmd, row, M("choice.words_close", question=row["title"]) + (f" {reason}" if reason else ""), M("choice.note_closed"))
    push_async()   # la voce esce da Per te e le sue immagini da Risultati nella stessa push
    return True, json.dumps(dict(res, text=M("relay.cmd_closed" if res["closed"] else "relay.cmd_close_not_waiting", task=tid, state=res["state"])), ensure_ascii=False)


def approval_redo(cmd, arg):
    """1.137 (12/11/2026, la scheda di scelta approvata dal maintainer): «Nessuna, rifare» col motivo. Come approval_close, ma il
    giro resta scartato con il motivo (state redo) e la sessione riceve il motivo per preparare il giro nuovo; un wait-ok
    nuovo sullo stesso compito entra nella stessa scheda. Motivo obbligatorio."""
    tid = str(arg or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", tid):
        return False, M("relay.cmd_close_unknown", task=tid[:80] or "?")
    reason = S.one_line(str(cmd.get("text") or "").strip())[:300] if isinstance(cmd.get("text"), str) else ""
    if not reason:
        return False, M("relay.cmd_redo_needs_reason", task=tid)
    by = str(cmd.get("by") or "app")
    tk = _load("cm-tasks")
    con = tk.connect()
    try:
        if not con.execute("SELECT 1 FROM tasks WHERE id=?", (tid,)).fetchone():
            return False, M("relay.cmd_close_unknown", task=tid)
        row = tk.get_task(con, tid)
        quick = tk.is_quick(row)
        res = tk.withdraw(con, tid, by, f"{reason} ({from_device(cmd)})", kind="redo", tell=not quick, person=True)
    except SystemExit as e:
        return False, fail_line(str(e), "task redo failed")
    finally:
        con.close()
    if quick and res["closed"]:
        quick_answer(cmd, row, M("choice.words_redo", question=row["title"], reason=reason), M("choice.note_redo_remote" if tk.is_remote_session(row["session"]) else "choice.note_redo", task=tid))
    push_async()
    return True, json.dumps(dict(res, text=M("relay.cmd_redone" if res["closed"] else "relay.cmd_close_not_waiting", task=tid, state=res["state"])), ensure_ascii=False)


def quick_answer(cmd, row, words, note):
    """26/12/2026 (supervisor-scelta-con-immagini-26-12): la risposta a una scelta di `supervisor scelta` arriva alla sessione come
    un messaggio della persona (prefisso del dispositivo, origine «relay»), con in fondo la riga di supervisor che chat e
    registro tolgono (core._origin_of). La master lo sa solo se la sessione non l'ha ricevuto. In un thread: il bus non aspetta."""
    tk, sess = _load("cm-tasks"), row["session"]
    master = str((CFG.get("workspace") or {}).get("root_session_name") or "master")
    text = f"{prefix_for(cmd, sess)} {words}\n\n{tk.CARDS_TAG}\n{note}\n{tk.CARDS_END}"

    def run():
        try:
            rc, out = relay_talk(sess, text, "--no-wait", "--inbox-cwd", str(row["project"]))
        except (OSError, subprocess.SubprocessError) as e:
            rc, out = 1, str(e)
        outcome = wake_outcome(rc, out)
        log(f"scelta {row['id']}: risposta a {sess} → {outcome}")
        if outcome != "delivered" and sess != master:
            run_cm("talk", master, M("choice.master_" + outcome, person=M("tasks.person"), session=sess, words=words, why=S.one_line(fail_line(out, "?"))[:120]), "--no-wait")
    clear_needs_you(sess)
    th = threading.Thread(target=run, daemon=True, name="quick-answer")
    th.start()
    return th


def approve_task(cmd, arg):
    """1.37 (05/10, «Da approvare» nell'app): l'ok a un compito del registro in awaiting_ok, registrato come quello
    scritto a mano — `task approve <task> --by <chi> --text "<testo> (dal telefono)"`. Solo un compito che aspetta
    davvero un ok; arrivano solo dai dispositivi accoppiati (il bus) e dalla web app locale (il token)."""
    tid = str(arg or "").strip()
    # 1.42 (07/10, modalita' live): l'ok dato al polso vale solo con la doppia conferma; `confirmations` intero, mai un bool
    live = cmd.get("via") == "live"
    n = cmd.get("confirmations")
    if live and (isinstance(n, bool) or not isinstance(n, int) or n < 2):
        return False, M("relay.cmd_approve_live_needs_two", task=tid or "?")
    entry = next((a for a in approvals_list() if a["task"] == tid), None) if re.fullmatch(r"[A-Za-z0-9._-]{1,80}", tid) else None
    if entry is None:   # 26/11/2026 (supervisor-standby-26-11, contratto 1.163): senza carta, una pausa per la persona vale come `task ok`
        return _approve_pause(cmd, tid) or (False, M("relay.cmd_approve_not_waiting", task=tid or "?"))
    # 1.81 (23/10): un compito che chiede una scelta vuole `choice`, una delle sue `options`; senza opzioni, niente choice
    opts = entry.get("options") or []
    choice = S.one_line(str(cmd.get("choice") or "")).strip()[:24] if isinstance(cmd.get("choice"), str) else ""
    if opts and not choice:
        return False, M("relay.cmd_approve_needs_choice", task=tid, options=", ".join(opts))
    if opts and choice not in opts:
        return False, M("relay.cmd_approve_bad_choice", task=tid, choice=choice, options=", ".join(opts))
    if choice and not opts:
        return False, M("relay.cmd_approve_no_options", task=tid)
    # 1.99: l'elenco di --also che l'app ha mostrato. Diverso: la carta e' cambiata sotto il tocco. Assente (un'app vecchia,
    # che non l'ha mostrato): l'ok vale per il padre solo
    also = [x["task"] for x in entry.get("also") or []]
    seen = cmd.get("also")
    if isinstance(seen, list) and sorted(map(str, seen)) != sorted(also):
        return False, M("relay.cmd_approve_card_changed", task=tid)
    text = S.one_line(str(cmd.get("text") or "").strip())[:500] or "ok"
    where = from_device(cmd) + (", " + M("relay.approve_live") if live else "")
    # 01/11 (ok_variabile): nel processo del relay, non con la CLI: nessuna variabile da dichiarare. Limite che resta: sessioni e
    # relay girano con lo stesso utente (CHANGELOG 0.8.92)
    tk = _load("cm-tasks")
    con = tk.connect()
    try:
        row = tk.get_task(con, tid)
        tk.approve(con, tid, str(cmd.get("by") or "app"), f"{text} ({where})", choice=choice or None, inherit=isinstance(seen, list))
    except SystemExit as e:
        return False, fail_line(str(e), "task approve failed")
    finally:
        con.close()
    push_async()   # la voce esce da Per te e le sue immagini da Risultati nella stessa push
    if tk.is_quick(row):
        quick_answer(cmd, row, M("choice.words", choice=choice, question=row["title"]) + (f" {text}" if text.lower() != "ok" else ""), M("choice.note_done"))
        return True, M("relay.cmd_approved_choice", task=tid, choice=choice)
    wake_after_approve(tid, text, [] if isinstance(seen, list) else also)
    return True, M("relay.cmd_approved_choice", task=tid, choice=choice) if choice else M("relay.cmd_approved", task=tid)


def _answer_pause(con, tk, tid, cmd):
    """La risposta «ok» della persona a una pausa che la aspetta, registrata come `task ok` (la pausa chiusa con «Tutto
    va», il controllo se era una prova, la sessione e la master avvisate). (ok, testo) o (False, motivo)."""
    text = S.one_line(str(cmd.get("text") or cmd.get("reason") or "").strip())[:500] or "ok"
    try:
        tk.answer(con, [tid], str(cmd.get("by") or "app"), text, origin=from_device(cmd))
    except SystemExit as e:
        return False, fail_line(str(e), "task ok failed")
    return True, None


def _approve_pause(cmd, tid):
    """26/11/2026 (supervisor-standby-26-11, contratto 1.163): l'ok dell'app a un compito senza carta (approvals vuoto) ma in pausa per la persona.
    Prima rispondeva «non aspetta un ok» e l'ok del maintainer su supervisor-app-pulizia-nomi-29-10 non si e' mai registrato.
    None se il compito non e' cosi'."""
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", tid):
        return None
    tk = _load("cm-tasks")
    con = tk.connect(create=False)
    if con is None:
        return None
    try:
        row = con.execute("SELECT state FROM tasks WHERE id=?", (tid,)).fetchone()
        if row is None or row["state"] not in tk.OPEN_STATES or row["state"] == "awaiting_ok" or not tk._person_pause(con, tid):
            return None
        ok, why = _answer_pause(con, tk, tid, cmd)
    finally:
        con.close()
    return (True, M("relay.cmd_decisione_ok", n=1)) if ok else (False, why)


def standby_op(cmd, arg):
    """26/11/2026 (supervisor-standby-26-11, contratto 1.163), concordata con supervisor-app): «Stand by» e «Riprendi». arg = il compito, on true lo
    mette in stand by (`task standby`), on false lo toglie; reason facoltativo. Nello stato: commitments[].paused.waits
    = "standby", paused.at da quando."""
    why = _touch_refused(cmd, "standby")
    if why:
        return False, why
    tid, on = str(arg or "").strip(), cmd.get("on")
    if not isinstance(on, bool):
        return False, M("relay.cmd_standby_bad_on")
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", tid):
        return False, M("relay.cmd_standby_not_open", task=tid or "?")
    reason = S.one_line(str(cmd.get("reason") or "").strip())[:300] if isinstance(cmd.get("reason"), str) else ""
    tk = _load("cm-tasks")
    con = tk.connect(create=False)
    if con is None:
        return False, M("relay.cmd_standby_not_open", task=tid)
    try:
        done = tk.standby_set(con, tid, on, str(cmd.get("by") or "app"),
                              reason or M("tasks.standby_reason", person=M("tasks.person"), device=from_device(cmd)))
    finally:
        con.close()
    if done is None:
        return False, M("relay.cmd_standby_not_open", task=tid)
    if not done:
        return False, M("relay.cmd_standby_not_in", task=tid)
    return True, M("relay.cmd_standby_on" if on else "relay.cmd_standby_off", task=tid)


def wake_after_approve(tid, text, uncovered=()):
    """P4 (22/10/2026): «Approva» risveglia. 21/10 alle 20:38 l'ok c'era e nessuno se n'e' accorto per 46 minuti: la
    sessione aspettava la master, la master si fidava della riga «Ti aspettano». Ora la sessione responsabile (dal
    registro: tasks.session o where.session) riceve subito il via con `talk` (staccato: il bus non aspetta; chiusa →
    resta nella casella), la master lo sa se non e' lei, e il «ferma per te» della sessione (needs-you/<sid>.json) si
    spegne, cosi' «Ti aspettano» cade alla push seguente. `uncovered` (1.182): i compiti di --also a cui l'ok non e' passato,
    perche' l'app non ha detto di averne mostrato l'elenco: la sessione lo legge nel via, non dalla guardia che ferma il push."""
    info = _json_cmd("task", "show", tid, "--json", expect="{") or {}
    task = (info.get("contract") or {}).get("task") or {}
    sess = str(info.get("session") or (task.get("where") or {}).get("session") or "")
    master = str((CFG.get("workspace") or {}).get("root_session_name") or "master")
    what = next((a.get("what") for a in reversed(info.get("approvals") or []) if isinstance(a, dict) and a.get("what") and a.get("what") != "confirmed"), "") or text
    # 24/12/2026 (supervisor-schede-ok-24-12): la scelta dell'ultima risposta, non l'ultima scelta del compito: il 23/12 un si' senza
    # opzioni e' partito con «scelta: …» della scheda di tre ore prima
    choice = next((a for a in reversed(info.get("approvals") or []) if isinstance(a, dict) and a.get("by_") and a.get("what") != "confirmed"), {}).get("choice")
    if choice:   # 1.81: la scelta della persona arriva alla sessione nel messaggio di ok
        what = f"{S.one_line(str(what))[:170]}; " + M("relay.approve_choice", choice=S.one_line(str(choice))[:24])
    kw = {"person": M("tasks.person"), "task": tid, "when": time.strftime("%H:%M"), "what": S.one_line(str(what))[:200]}

    # 12/12/2026 (supervisor-via-sessione-chiusa-12-12): alle 09:40 il via a una sessione mai aperta quel giorno e' sparito
    # (talk esce 3 per un nome che il registro non conosce) e la master ha letto «ha ricevuto il via»: il compito e' rimasto
    # fermo due ore. Ora talk porta la cartella del compito (--inbox-cwd: anche un nome mai visto va nella casella), l'esito
    # si legge, e la riga alla master dice cosa e' successo. In un thread: il bus non aspetta
    proj = str((task.get("where") or {}).get("project") or "")
    root = cm.expand((CFG.get("workspace") or {}).get("root") or "")

    def talk(name, text, cwd):
        try:
            return run_cm("talk", name, text, "--no-wait", *(["--inbox-cwd", cwd] if cwd else []), timeout=180)
        except (OSError, subprocess.SubprocessError) as e:
            return 1, str(e)

    def run(wake):
        outcome, why = "delivered", ""
        if sess:
            rc, out = talk(sess, wake, proj)
            outcome, why = wake_outcome(rc, out), fail_line(out, "?")
            log(f"approve {tid}: via a {sess} → {outcome}")
        if sess != master:
            key = {"delivered": "relay.approve_master", "inbox": "relay.approve_master_inbox"}.get(outcome, "relay.approve_master_failed")
            talk(master, M(key, session=sess or "-", why=S.one_line(why)[:120], **kw), root)
    wake = ""
    if sess:
        wake = M("relay.approve_wake", **kw)
        if uncovered:
            wake += " " + M("relay.approve_uncovered", tasks=", ".join(uncovered))
        if ":" in sess or _load("cm-rsession").resolve(sess):   # 05/11: su win `task show` non c'e': la carta va col via
            wake += "\n\n" + M("tasks.card_remote", task=tid, title=S.one_line(str(task.get("title") or ""))[:200],
                                 expected=S.one_line(str((task.get("outcome") or {}).get("expected") or "-"))[:300],
                                 plan=S.one_line(str(task.get("plan") or info.get("plan") or "-"))[:900])
        clear_needs_you(sess)
    th = threading.Thread(target=run, args=(wake,), daemon=True, name="approve-wake")
    th.start()
    return th


def wake_outcome(rc, out):
    """delivered | inbox | failed: l'esito di `talk --no-wait` dalla sua uscita e dal suo testo (talk.saved rimanda a
    `talk --status <id>` in ogni lingua)."""
    if rc != 0:
        return "failed"
    return "inbox" if saved_in_inbox(out) else "delivered"


# ------------------------------------------------------------------ 1.99 (01/11, fase A): Banco prova e Cinque minuti
DEVICE_OPS = ("phone", "watch", "web", "pc")   # 1.183: pc = un pannello sul desktop, dall'API locale
PROVA_IDS_MAX = 50
PROVA_TEXT_MAX = 2000
SNOOZE_MAX_H = 168


def _spawn_cm(*args):
    """Un comando di supervisor staccato: i comandi del relay girano uno alla volta (EXEC_LOCK), e un controllo dura fino a minuti."""
    try:
        subprocess.Popen([CM_BIN, *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


def _touch_refused(cmd, op):
    """Il motivo per cui questo comando non e' un tocco della persona, o None: serve `device` (le app dalla 1.36 lo mandano) e,
    al polso in modalita' live, la doppia conferma, come per approve."""
    if str(cmd.get("device") or "") not in DEVICE_OPS:
        return M("relay.cmd_touch_no_device", op=op)
    n = cmd.get("confirmations")
    if cmd.get("via") == "live" and (isinstance(n, bool) or not isinstance(n, int) or n < 2):
        return M("relay.cmd_touch_live_needs_two", op=op)
    return None


def _tasks_read(fn):
    """Una lettura del registro, nel processo: (ok, JSON). Senza registro risponde vuoto."""
    tk = _load("cm-tasks")
    con = tk.connect(create=False)
    if con is None:
        return None
    try:
        return fn(tk, con)
    finally:
        con.close()


def conti_op(cmd, arg):
    """1.103: `arg` il mese AAAA-MM (senza: questo); `project` il cliente di cui si vuole il dettaglio. Rendiconti e pagella."""
    co = _load("cm-conti")
    root = cm.expand(CFG["workspace"]["root"])
    out = co.view(str(arg) if arg else None, str(cmd.get("project") or "") or None)
    pg = _tasks_read(lambda tk, con: tk.pagella(con))
    out["pagella"] = pg or {"since": None, "min": 10, "rows": [], "advice": [], "unknown_model": 0}
    for x in out["clienti"]:
        x["project"] = S.project_of(x["project"], root)
    if out["dettaglio"]:
        out["dettaglio"]["project"] = S.project_of(out["dettaglio"]["project"], root)
    return out


def conti_azione(cmd, arg):
    """1.103: la bozza del rendiconto la scrive la master, solo da un tocco. `arg` il mese, `project` il cliente. Non si invia mai."""
    why = _touch_refused(cmd, "conti_azione")
    if why:
        return False, why
    co = _load("cm-conti")
    ok, res = co.request_draft(str(cmd.get("project") or ""), str(arg or ""))
    if not ok:
        return False, res
    master = str((CFG.get("workspace") or {}).get("root_session_name") or "master")
    code, out = relay_talk(master, res, "--no-wait")
    return code == 0, M("conti.draft_sent") if code == 0 else str(out)[:200]


def feedback_op(cmd, op):
    """1.105: le note di observe dal telefono, solo da un tocco. `arg` il plugin. feedback_consent: `on` true/false, il
    si' dell'utente a «Sempre in forma anonima». feedback_send: senza `hash` l'anteprima, con l'hash dell'anteprima
    l'invio anonimo. feedback_text: `text`, un suggerimento scritto all'endpoint anonimo (una issue pubblica)."""
    why = _touch_refused(cmd, op)
    if why:
        return False, why
    fb = _load("cm-feedback")
    plugin = str(cmd.get("arg") or "")
    if op == "feedback_consent":
        if not isinstance(cmd.get("on"), bool):
            return False, M("feedback.bad_on")
        ok, out = fb.consent(plugin, cmd["on"])
    elif op == "feedback_send":
        ok, out = fb.send(plugin, str(cmd.get("hash") or "") or None)
    else:
        ok, out = fb.text(plugin, str(cmd.get("text") or ""))
    if ok:
        feedback_summary(fresh=True)
    return ok, out


def feedback_app(cmd):
    """1.121: il Feedback dell'app, solo da un tocco. Primo passo: `kind` (suggerimento|bug), `text`, `tech` (i dati
    tecnici, {chiave: valore}), `share` (l'id di /share con la schermata) solo con `screenshot_ok: true`, il si' della
    persona. Risponde la bozza anonimizzata e le tre scelte (JSON). Secondo passo: `hash` della bozza e `choice`
    (github|anonymous|later)."""
    why = _touch_refused(cmd, "feedback_app")
    if why:
        return False, why
    fb = _load("cm-feedback")
    if "hash" in cmd or "choice" in cmd:
        return fb.app_send(str(cmd.get("hash") or ""), str(cmd.get("choice") or ""))
    sid = str(cmd.get("share") or "").strip()
    try:
        shot = None
        if sid:
            if cmd.get("screenshot_ok") is not True:
                return False, M("feedback.app_shot_no_yes")
            ok_f, got = share_fetch(cmd, sid)
            if not ok_f:
                return False, got
            if not got[1]:
                return False, M("relay.cmd_report_no_image")
            shot = (got[1], got[2])
        return fb.app_draft(str(cmd.get("kind") or ""), cmd.get("text"), cmd.get("tech"), shot)
    finally:
        share_drop(cmd, sid)


def _allinea(sg, product, key):
    """«Allinea»: un compito nel registro per la sessione della voce, che lo sa subito. (ok, id del compito o motivo, sessione)."""
    ok, got = sg.rimasto_allinea(product, key)
    if not ok:
        return False, got, None
    session = (sg.rimasto_item(product, key) or {}).get("session") or str((CFG.get("workspace") or {}).get("root_session_name") or "master")
    relay_talk(session, M("seguiti.allinea_talk", task=got, key=key), "--no-wait")
    return True, got, session


def _riprendi(sg, product, key):
    """1.166 (28/11/2026, supervisor-seguiti-riprendi-28-11; la persona alle 16:38: «la sezione riprendi mi mostra cos'è
    rimasto indietro ma non mostra un tasto per accettare la ripresa»): col compito della voce ancora aperto, il compito
    torna alla sessione della voce, rilanciata prima se e' chiusa (`talk --reopen`: --resume della sua conversazione);
    senza compito aperto, come «Allinea». (ok, testo, {task, session})."""
    it = sg.rimasto_item(product, key)
    if not it:
        return False, M("seguiti.no_item", item=f"{product}/{key}")
    tid = it.get("task")
    row = _tasks_read(lambda tk, con: (lambda r: (r["state"] in tk.OPEN_STATES, r["session"]) if r else None)(
        con.execute("SELECT state, session FROM tasks WHERE id=?", (tid,)).fetchone())) if tid else None
    if not row or not row[0]:
        ok, got, session = _allinea(sg, product, key)
        return (True, M("seguiti.riprendi_new", name=session, task=got, key=key), {"task": got, "session": session}) if ok else (False, got)
    name = it.get("session") or row[1] or str((CFG.get("workspace") or {}).get("root_session_name") or "master")
    tm = tmux_of(name)
    live = is_live(tm)
    rc, out = relay_talk(tm, M("seguiti.riprendi_talk", task=tid, product=product, key=key, where=it.get("where") or key), "--no-wait", "--reopen")
    if rc != 0:
        return False, fail_line(out, "talk failed")
    if saved_in_inbox(out):
        return False, M("seguiti.riprendi_inbox", name=name, task=tid)
    return True, M("seguiti.riprendi_sent" if live else "seguiti.riprendi_reopened", name=name, task=tid), {"task": tid, "session": name}


def seguiti_azione(cmd):
    """1.102: «Allinea» e «Va bene così» su una voce rimasta indietro, «Togli» su un promemoria. 1.166: «Riprendi». Solo
    da un tocco."""
    why = _touch_refused(cmd, "seguiti_azione")
    if why:
        return False, why
    sg = _load("cm-seguiti")
    action, product, key = str(cmd.get("action") or ""), str(cmd.get("product") or ""), str(cmd.get("key") or "")
    if action == "ok":
        return sg.rimasto_ok(product, key)
    if action == "allinea":
        ok, got, _ = _allinea(sg, product, key)
        return ok, got
    if action == "riprendi":
        return _riprendi(sg, product, key)
    if action == "remind_remove":
        return (True, M("seguiti.remind_removed")) if sg.remind_remove(key) else (False, M("seguiti.no_item", item=key))
    return False, M("seguiti.action_bad")


def raccolta_azione(cmd):
    """1.100: start, consent {value: si|no}, first_round. Il consenso e il primo giro, che consuma quota, solo da un tocco."""
    why = _touch_refused(cmd, "prima_raccolta_azione")
    if why:
        return False, why
    rc = _load("cm-raccolta")
    action = str(cmd.get("action") or "")
    if action == "first_round":
        if not rc.mark_first_round():
            return True, M("raccolta.first_round_already")
        master = str((CFG.get("workspace") or {}).get("root_session_name") or "master")
        code, out = relay_talk(master, M("raccolta.first_round_prompt"), "--no-wait")
        return code == 0, M("raccolta.first_round_sent") if code == 0 else str(out)[:200]
    extra = []
    if action == "consent":
        # 1.139: «later» (Non ora) la ripropone fra un giorno; «si» legge le sessioni e, a raccolta finita, fa il primo giro
        if cmd.get("value") not in ("si", "no", "later"):
            return False, M("raccolta.action_bad")
        if cmd["value"] == "later":
            rc.ask_later()
            return True, M("raccolta.consent_later_ok")
        rc.set_consent(cmd["value"] == "si")
        if cmd["value"] == "si":
            extra = ["--first-round"]
    elif action != "start":
        return False, M("raccolta.action_bad")
    try:
        subprocess.Popen([CM_BIN, "prima-raccolta", "--json", *extra], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as e:
        return False, str(e)[:200]
    return True, M("raccolta.started")


ATTESA_ID_RE = re.compile(r"w[0-9a-f]{10}")


def attese_op():
    """1.130 (07/11, supervisor-attese-link-07-11): op attese, una lettura: ogni domanda che aspetta la persona (carte del
    registro e domande in chat), {at, items: [{id, type, kind, session, task, text, options, at, link, answer}]}.
    1.151 (16/11, supervisor-riall-1-dati-16-11): la lista che l'ultima push ha contato (attese.json), con la sua `rev`,
    cosi' le righe sono il numero di state.tocca; senza una push recente, le voci lette adesso."""
    d = read_json(rdir() / "attese.json", {}) or {}
    if isinstance(d.get("items"), list) and time.time() - float(d.get("at") or 0) < ATTESE_FRESH_S:
        return True, json.dumps({"at": int(d.get("at") or time.time()), "rev": d.get("rev"), "items": d["items"]}, ensure_ascii=False)
    items = attese_mod().collect(alias=state_alias())
    return True, json.dumps({"at": int(time.time()), "rev": S.attese_rev(items), "items": items}, ensure_ascii=False)


ATTESE_FRESH_S = 600   # 1.151: oltre, la lista dell'ultima push e' vecchia (il relay non spinge): si rilegge


def monitors_op(arg):
    """1.132 (09/11, supervisor-monitoraggi-09-11): op monitors, una lettura. Senza arg {at, items: [scheda]}, ogni
    monitoraggio con forma, stato, frase, valore e variazione gia' formattati, serie (al massimo 60 punti), soglie,
    fonte, link; con arg = un id (il link #/monitor/<id>) la sua scheda, errore se non c'e'. Un'op sola: l'elenco delle
    op sta in /state, dentro gli 8 KB."""
    MO = _load("cm-monitor")
    i = str(arg or "").strip()
    if not i:
        return True, json.dumps({"at": int(time.time()), "items": MO.cards()}, ensure_ascii=False)
    if not MO.ID_RE.fullmatch(i):
        return False, M("relay.cmd_monitor_bad_id", id=S.one_line(i)[:40])
    if MO.read_def(i) is None:
        return False, M("relay.cmd_monitor_gone", id=i)
    return True, json.dumps(MO.card(i), ensure_ascii=False)


def monitor_refresh_op(arg):
    """1.133 (10/11, supervisor-monitor-aggiorna-10-11): op monitor_refresh, «aggiorna adesso». arg = l'id e basta: il
    comando e' quello dichiarato in def.json da questa macchina (`monitor set ID --refresh`), ogni altro campo del Cmd
    non viene letto. Il giro parte in sottofondo; risponde la scheda (come monitors con arg) con refresh.state running,
    anche se un giro era gia' in corso. Errore: id non valido, monitoraggio sparito, senza comando, troppo presto."""
    MO = _load("cm-monitor")
    i = str(arg or "").strip()
    if not MO.ID_RE.fullmatch(i):
        return False, M("relay.cmd_monitor_bad_id", id=S.one_line(i)[:40])
    d = MO.read_def(i)
    if d is None:
        return False, M("relay.cmd_monitor_gone", id=i)
    if not MO.refresh_of(d):
        return False, M("relay.cmd_monitor_no_refresh", id=i)
    what, info = MO.start_refresh(i)
    if what == "soon":
        return False, M("relay.cmd_monitor_soon", id=i, n=info)
    return True, json.dumps(MO.card(i), ensure_ascii=False)


def attesa_op(arg, archive=False):
    """1.130: op attesa, la scheda «Ti aspetta»: arg = l'id (state.attention[].wid, approvals[].wid, il link
    #/attesa/<id>). La voce di attese con `msg`, il pezzo di trascrizione dove la domanda e' stata spiegata
    {session, session_id, id, text, at} (null se non si trova); errore se la domanda non aspetta piu'."""
    i = str(arg or "").strip()
    if not ATTESA_ID_RE.fullmatch(i):
        return False, M("relay.cmd_attesa_bad_id", id=S.one_line(i)[:40])
    AT = attese_mod()   # 17/11: quello della push, non un caricamento nuovo (cm-attese, cm-config e la config) a ogni voce
    a = AT.find(i) or AT.prova_now(i)   # 26/12: il link di una prova su una build di prima apre quella di adesso
    if a is not None:
        a["rounds"] = AT.card_rounds(a)   # 1.137: i giri di prima della stessa scheda
    else:
        # 20/11 (app-bozze-link-19-11): l'id di un giro vecchio della stessa carta (sostituito da un wait-ok nuovo, o chiuso
        # senza ok e riaperto) porta alla carta aperta, anche senza archive, con replaced_from; una carta con risposta
        # resta d'archivio (solo con archive true, come prima)
        old = AT.archived(i)
        if old is not None and old.get("actions"):   # archived torna la voce aperta quando l'ultimo giro della carta aspetta
            a = old
            a["replaced_from"] = i
        elif archive:
            a = old
    if a is None:
        # 20/11: il compito del giro, accanto a ok e text (text resta la frase), per aprire il compito o la sessione
        tid = AT.task_of_round(i)
        return (False, M("relay.cmd_attesa_gone", id=i), {"task": tid}) if tid else (False, M("relay.cmd_attesa_gone", id=i))
    a["msg"] = AT.origin(a, live_rows())
    AT.with_files(a, a["msg"])   # 1.137: i file da guardare, dichiarati o del messaggio d'origine
    return True, json.dumps(a, ensure_ascii=False)


def prove_op(arg=None):
    """1.99: op prove, una lettura: le prove da fare per build, quelle che non vanno, i compiti col controllo rosso.
    1.134 (10/11, supervisor-prova-numero-10-11): con arg = il numero di una prova (il link #/prova/<n>) risponde quella
    prova sola, anche confermata, ritirata o di un compito chiuso: {id, task, short, title, session, project, build, dove,
    fai, atteso, state: todo|ok|ko|red, text, at}; un numero che non esiste, o un arg che non e' un numero, e' un errore."""
    a = str(arg).strip() if arg is not None else ""
    if a:
        if not re.fullmatch(r"\d{1,12}", a):
            return False, M("relay.cmd_prova_bad_number", arg=S.one_line(a)[:40])
        one = _tasks_read(lambda tk, con: tk.prova_one(con, int(a)))
        if not one:
            return False, M("relay.cmd_prova_unknown", n=int(a))
        if one.get("project"):
            one["project"] = S.project_of(one["project"], cm.expand(CFG["workspace"]["root"]))   # come nell'elenco
        return True, json.dumps(one, ensure_ascii=False)
    p = _tasks_read(lambda tk, con: dict(tk.prove_list(con), archived=tk.tidy_rows(con, 0, 4, tk.TIDY_ARCHIVE_MAX)))   # 1.113: l'archivio
    root = cm.expand(CFG["workspace"]["root"])
    for x in (x for g in (p or {}).get("groups", []) for x in g["prove"]):
        x["project"] = S.project_of(x.get("project") or "", root)   # come state.sessions[].project
    for x in (p or {}).get("red", []):   # 1.165: reason e' la frase (cosa manca, si chiude da solo), mai l'uscita del controllo
        x["reason"] = x.pop("text", None)
    if p:   # 1.168 (28/11, supervisor-prova-ko-fuori-per-te-28-11): una prova «Non va» aspetta la sessione, non la persona:
        p["ko"] = []   # niente riga col suo «Ora va»; la master la vede in `task prove`
    return True, json.dumps(p or {"at": int(time.time()), "n": 0, "builds": 0, "groups": [], "ko": [], "red": [], "archived": []}, ensure_ascii=False)


def decisioni_op():
    """1.99: op decisioni, una lettura: cio' che aspetta la persona per causa, le fattibili da qui e le piu' pesanti prima."""
    d = _tasks_read(lambda tk, con: tk.decisions(con))
    root = cm.expand(CFG["workspace"]["root"])
    for x in (x for g in (d or {}).get("groups", []) for x in g["items"] if x.get("project")):
        x["project"] = S.project_of(x["project"], root)   # come state.sessions[].project
        if isinstance(x.get("prova"), dict):   # 1.107: lo stesso nome, cosi' l'app fonde le prove dello stesso progetto
            x["prova"]["project"] = x["project"]
    return True, json.dumps(d or {"at": int(time.time()), "n": 0, "here": 0, "tasks": 0, "snoozed": 0, "groups": []}, ensure_ascii=False)


def prova_op(cmd, arg):
    """1.99: l'esito di un tocco. arg = un id, o piu' id separati da virgola per «Tutte ok»: gli id che l'app ha mostrato, cosi'
    una prova scritta nel frattempo non passa senza essere vista. result ok: conferma con origine relay, e con tutte le prove
    ok il controllo gira in un processo suo (task settle). result ko: un id solo, `text` obbligatorio, va alla master."""
    why = _touch_refused(cmd, "prova")
    if why:
        return False, why
    result, a = cmd.get("result"), str(arg or "").strip()
    if result not in ("ok", "ko", "ritirata"):   # 1.140: «ritirata», «Non serve piu'»
        return False, M("relay.cmd_prova_bad_result")
    if not re.fullmatch(r"\d{1,12}(,\d{1,12})*", a) or a.count(",") >= PROVA_IDS_MAX:
        return False, M("relay.cmd_prova_bad_arg")
    ids = list(dict.fromkeys(int(x) for x in a.split(",")))
    text = str(cmd.get("text") or "").strip()[:PROVA_TEXT_MAX] if isinstance(cmd.get("text"), str) else ""
    if result == "ko" and (len(a.split(",")) != 1 or not text):
        return False, M("relay.cmd_prova_ko_needs_text")
    if result == "ritirata":
        if len(a.split(",")) != 1:
            return False, M("relay.cmd_prova_retire_one")
        tk = _load("cm-tasks")
        con = tk.connect(create=False)
        if con is None:
            return False, M("relay.cmd_prova_gone", n=a)
        try:
            row = tk.prova_info(con, ids[0])
            sess = None
            if row is not None:
                tr = tk.get_task(con, row["task"])
                sess = tr["session"] or (tk._contract_task(tr).get("where") or {}).get("session")
            res = tk.prova_retire(con, ids[0], str(cmd.get("by") or "app"), from_device(cmd), text or None)
        finally:
            con.close()
        if res.get("error") is not None:
            return False, M("relay.cmd_prova_gone", n=ids[0])
        if sess:
            _wake(sess, M("relay.prova_told_retired", person=M("tasks.person"), device=from_device(cmd), task=res["task"], n=ids[0], left=res["left"],
                          reason=f": {text}" if text else ""))
        push_async()
        return True, M("relay.cmd_prova_retired", n=ids[0], left=res["left"])
    by, where = str(cmd.get("by") or "app"), from_device(cmd)
    tk = _load("cm-tasks")
    con = tk.connect(create=False)
    if con is None:
        return False, M("relay.cmd_prova_gone", n=a)
    try:
        if result == "ko":
            r = tk.prova_info(con, ids[0])
            if r is None:
                return False, M("relay.cmd_prova_gone", n=ids[0])
            rc, out = relay_talk(str((CFG.get("workspace") or {}).get("root_session_name") or "master"),
                                 M("relay.prova_ko_to_master", device=where, task=r["task"], build=r["build"], dove=r["dove"], fai=r["fai"], atteso=r["atteso"], text=text), "--no-wait")
            if rc != 0:
                return False, fail_line(out, "talk failed")
        if result == "ok":
            # 1.168 (28/11/2026, supervisor-prova-ko-fuori-per-te-28-11): un «Va» su una prova gia' segnata «Non va» non
            # vale, tutto o niente: la prova aspetta la sessione e una prova nuova. Alle 22:53 un tocco su una riga rimasta
            # in Per te l'aveva presa per ok e il compito si era chiuso
            for n in ids:
                r = tk.prova_info(con, n)
                if r is not None and r["result"] == "ko":
                    return False, M("relay.cmd_prova_is_ko", n=n)
        owner = {}
        for n in ids:
            r = tk.prova_info(con, n)
            if r is not None:
                row = tk.get_task(con, r["task"])
                owner.setdefault(r["task"], [row["session"] or (tk._contract_task(row).get("where") or {}).get("session"), []])[1].append(n)
        res = tk.prove_mark(con, ids, result, by, where, text or None)
        if res.get("error") is not None:
            return False, M("relay.cmd_prova_gone", n=res["error"])
        touched = {tid: (sess, nums, len(tk.prove_pending(con, tid))) for tid, (sess, nums) in owner.items()}
    finally:
        con.close()
    prova_tell(touched, result, where, text)
    if result == "ko":
        return True, M("relay.cmd_prova_ko", n=ids[0])
    for tid in res["complete"]:
        _spawn_cm("task", "settle", tid)
    return True, M("relay.cmd_prova_ok", n=len(ids), closing=len(res["complete"]))


def prova_tell(touched, result, where, text):
    """04/11/2026 (supervisor-ok-ovunque-04-11): la risposta data in Prova arriva alla sessione che possiede la voce, come
    Approva e Decidi: la sessione non la richiede in chat. {task: (sessione, [n], restano)}; il «non va» va anche alla master
    (prima, solo alla master)."""
    master = str((CFG.get("workspace") or {}).get("root_session_name") or "master")
    for tid, (sess, nums, left) in touched.items():
        if not sess or sess == master and result == "ko":
            continue
        _wake(sess, M("relay.prova_told_ko" if result == "ko" else "relay.prova_told_ok", person=M("tasks.person"), device=where, task=tid,
                      nums=", ".join(map(str, nums)), left=left, text=text))


def decisione_op(cmd, arg):
    """1.99: «Non ora» e «Lascia perdere» su un gruppo di Cinque minuti. arg = la chiave; action not_now (`hours` facoltativo, 24)
    o drop (`reason` obbligatoria: i compiti del gruppo cancellati, le sessioni e la master avvisate, i needs-you tolti). Per
    ok, scelta e conferma restano approve e attention_done. La chiave si cerca di nuovo qui: si agisce su cio' che c'e' adesso.
    1.107 (03/11, per le prove della persona): provato = «Tutto va», la conferma della persona (origine relay, come un tocco su
    Approva) sui compiti in pausa del gruppo, poi il loro controllo in un processo suo; non_va (`reason` obbligatoria) = i
    compiti in pausa tornano alla loro sessione col testo. Solo le voci di tipo pausa: ok e needs-you restano dove sono."""
    why = _touch_refused(cmd, "decisione")
    if why:
        return False, why
    action, key = cmd.get("action"), str(arg or "").strip()
    if action not in ("not_now", "drop", "provato", "non_va", "ok"):   # 1.163: ok = la risposta della persona, come `task ok`
        return False, M("relay.cmd_decisione_bad_action")
    reason = S.one_line(str(cmd.get("reason") or "").strip())[:300] if isinstance(cmd.get("reason"), str) else ""
    if action in ("drop", "non_va") and not reason:
        return False, M("relay.cmd_decisione_needs_reason" if action == "drop" else "relay.cmd_decisione_non_va_needs_reason")
    tk = _load("cm-tasks")
    con = tk.connect(create=False)
    if con is None:
        return False, M("relay.cmd_decisione_gone")
    by, where = str(cmd.get("by") or "app"), from_device(cmd)
    master = str((CFG.get("workspace") or {}).get("root_session_name") or "master")
    try:
        g = next((x for x in tk.decisions(con, snoozed=True)["groups"] if x["key"] == key), None)
        if g is None:
            return False, M("relay.cmd_decisione_gone")
        if action == "not_now":
            h = cmd.get("hours")
            h = h if isinstance(h, int) and not isinstance(h, bool) and 1 <= h <= SNOOZE_MAX_H else tk.SNOOZE_DEFAULT_H
            tk.decision_snooze(con, key, g["refs"], by, h, reason or None)
            return True, M("relay.cmd_decisione_snoozed", hours=h)
        if action == "ok":
            paused = [i for i in g["items"] if i["kind"] == "pause" and i.get("task")]
            if not paused:
                return False, M("relay.cmd_decisione_no_pause")
            for i in paused:
                ok, why = _answer_pause(con, tk, i["task"], cmd)
                if not ok:
                    return False, why
            return True, M("relay.cmd_decisione_ok", n=len(paused))
        if action in ("provato", "non_va"):
            paused = [i for i in g["items"] if i["kind"] == "pause" and i.get("task")]
            if not paused:
                return False, M("relay.cmd_decisione_no_pause")
            works = action == "provato"
            person = M("tasks.person")
            for i in paused:
                text = M("relay.decisione_provato" if works else "relay.decisione_non_va", person=person, device=where, title=str(i.get("title") or i["task"])[:120], reason=reason)
                tk.decision_tested(con, i["task"], by, text, works)
                if i.get("needs_you"):
                    clear_needs_you(i["session"])
                if i.get("session"):
                    _wake(i["session"], text)
            if works:
                for i in paused:
                    _spawn_cm("task", "settle", i["task"])   # il controllo chiude il compito se e' verde, come «Tutte ok»
            return True, M("relay.cmd_decisione_provato" if works else "relay.cmd_decisione_non_va", n=len(paused))
        told = set()
        for i in g["items"]:
            sess = i.get("session")
            if i["kind"] in ("pause", "ok"):
                tk.decision_drop(con, i["task"], by, f"{reason} ({where})")
            if sess and (i["kind"] == "needs_you" or i.get("needs_you")):
                clear_needs_you(sess)
            for name in (sess, master):
                if name and name not in told:
                    told.add(name)
                    _wake(name, M("relay.decisione_dropped", person=M("tasks.person"), device=where, title=str(g["title"])[:120], reason=reason))
    finally:
        con.close()
    return True, M("relay.cmd_decisione_dropped", n=len(g["items"]))


def heads_up_seen(rows, now):
    """1.99 (heads_up): {tmux: {text, seen_at}} dalle note lette nel pannello; seen_at = la prima volta di quel testo. Una nota
    sparita dal pannello esce di qui. Le sessioni su altri host non hanno pannello leggibile da qui: restano fuori."""
    p = rdir() / "heads-up.json"
    old = read_json(p, {}) or {}
    out = {}
    for r in rows or []:
        tm, text = r.get("tmux") or r.get("name"), r.get("heads_up")
        if tm and text:
            o = old.get(tm) if isinstance(old.get(tm), dict) else {}
            out[tm] = {"text": str(text)[:300], "seen_at": o.get("seen_at") if o.get("text") == text else int(now)}
    if out != old:
        write_json(p, out)
    return out


HEADS_UP_PROBE_S = 240   # 1.172: per quanto, dopo una raccolta, il battito guarda il riquadro di una sessione appena ferma


def heads_up_suggest(rows, hu, now):
    """1.172 (02/12/2026, sup-heads-up-app-02-12): le note sui riquadri (heads_up_seen) diventano voci heads_up della coda
    dei suggerimenti (cm-suggest.heads_up_sync), col nome della sessione come in sessions[].name e `at` la prima volta che
    la nota e' stata vista (seen_at). Senza righe vive (la raccolta non ha risposto) non si tocca niente: una voce non esce
    per mancanza di dati. Mai bloccare la push."""
    if not any(r.get("status") != "dead" for r in rows or []):
        return None
    notes = []
    for r in rows:
        tm = r.get("tmux") or r.get("name")
        if tm and (hu or {}).get(tm):
            notes.append({"tmux": tm, "session": S.short_name(r.get("name") or r.get("tmux") or "?", prefixes()),
                          "text": hu[tm]["text"], "seen_at": hu[tm].get("seen_at")})
    try:
        return _load("cm-suggest").heads_up_sync(notes, int(now))
    except Exception as e:   # noqa: BLE001 — un extra: mai bloccare la push
        log(f"heads_up: voci non aggiornate ({str(e)[:120]})")
        return None


def heads_up_probe(now=None):
    """1.172: True se il riquadro di una sessione di qui, ferma da poco all'ultima raccolta, mostra una nota «Heads up»
    che la raccolta non ha ancora pubblicato (heads-up.json, col testo): il battito leggero fa allora la raccolta
    completa. La nota la scrive una richiesta a parte di Claude Code qualche secondo dopo la fine del turno, quando la
    push dello stop e' gia' partita. Una cattura per sessione appena ferma a ogni battito (due se c'e' una nota), per
    HEADS_UP_PROBE_S dopo la raccolta; nessun tasto. Le righe in memoria possono venire da `sessions --no-screen`
    (live_rows), senza heads_up: per questo il confronto e' col file. Solo nel demone, con le righe vive in memoria e
    cm-sessions caricato; altrimenti la nota arriva con la raccolta completa."""
    now = now or time.time()
    rows, mod = _LIVE.get("rows"), _SESS.get("mod")
    if not rows or mod is None or now - float(_LIVE.get("at") or 0) > HEADS_UP_PROBE_S:
        return False
    seen = read_json(rdir() / "heads-up.json", {}) or {}
    for r in rows:
        tm, age = r.get("tmux"), r.get("status_age_min")
        if (not tm or (r.get("host") and r.get("host") != "local") or r.get("status") in ("busy", "dead")
                or r.get("waiting") or age is None or age > 1):
            continue
        try:
            screen = mod.tmux("capture-pane", "-p", "-t", tm) or ""
            if "Heads up" not in screen:
                continue
            text = mod.heads_up_on_screen(tm, screen)
            if text and (seen.get(tm) or {}).get("text") != text:
                return True
        except Exception:   # noqa: BLE001 — una cattura che non riesce: il battito resta leggero
            continue
    return False


def decisions_summary():
    """1.99: i numeri per la home, {decisions, prove}. Le liste stanno nelle op: /state ha un tetto di 8 KB."""
    def read():
        def both(tk, con):
            d, p = tk.decisions(con), tk.prove_list(con)
            # 1.168: ko resta 0 (chi somma n + ko + red trova sempre un numero): una prova «Non va» aspetta la sessione
            return {"decisions": {k: d[k] for k in ("n", "here", "tasks", "snoozed")},
                    "prove": {"n": p["n"], "builds": p["builds"], "red": len(p["red"]), "ko": 0}}
        try:
            return _tasks_read(both) or {}
        except Exception:   # noqa: BLE001 — un extra: mai bloccare la push
            return {}
    return _memo("decisions_summary", read, deps=[tasks_version, str(Path(cm.expand(CFG["state_dir"])) / "needs-you"), str(Path(cm.expand(CFG["state_dir"])) / "login-expiry.json")])


def tocca_tasks():
    """1.111: dal registro, per sessione, le voci di «Da provare» (il banco delle prove e le pause con una prova, come la
    pagina dalla 1.107) e quelle di «Da decidere» senza le prove. Chiavi: il nome tmux, come le voci delle op."""
    def read():
        def both(tk, con):
            out = {}
            for g in tk.prove_list(con)["groups"]:
                for x in g["prove"]:   # 1.113: anche le voci senza sessione (chiave ""), per il conto unico di state.tocca
                    out.setdefault(x.get("session") or "", {"prove": 0, "decidi": 0})["prove"] += 1
            for g in tk.decisions(con)["groups"]:
                for i in g["items"]:
                    out.setdefault(i.get("session") or "", {"prove": 0, "decidi": 0})["prove" if i.get("prova") else "decidi"] += 1
            return out
        try:
            return _tasks_read(both) or {}
        except Exception:   # noqa: BLE001 — un extra: mai bloccare la push
            return {}
    return _memo("tocca_tasks", read, deps=[tasks_version, str(Path(cm.expand(CFG["state_dir"])) / "needs-you"), str(Path(cm.expand(CFG["state_dir"])) / "login-expiry.json")])


TOCCA_TODAY_MAX = 10


def tocca_state():
    """1.113: state.tocca, il conto unico di Tocca a te per home, menu e registro: le stesse voci di sessions[].tocca
    (prove: il banco e le pause con una prova; decidi: le altre voci di Da decidere), con quelle senza sessione; e le
    chiusure automatiche di oggi (task tidy), per la riga dell'app."""
    c = tocca_tasks()
    prove, decidi = sum(v["prove"] for v in c.values()), sum(v["decidi"] for v in c.values())
    t = time.localtime()
    mid = int(time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1)))
    try:
        today = _tasks_read(lambda tk, con: tk.tidy_rows(con, mid)) or []
    except Exception:   # noqa: BLE001 — un registro senza la tabella (vecchio): nessuna chiusura
        today = []
    return {"n": prove + decidi, "prove": prove, "decidi": decidi,
            "today": {"n": len(today), "items": [{k: x[k] for k in ("task", "short", "kind", "rule", "at")} for x in today[:TOCCA_TODAY_MAX]]}}


def tocca_summary():
    """1.111: state.sessions[].tocca, per nome di sessione come in state.sessions[].name: {prove, decidi, guarda, segui}."""
    out, alias = {}, state_alias()

    def bump(sess, k, n):
        if sess and n:   # 1.119: il nome della sessione viva («win:x» per un compito di «x»), come gli ok nella scheda
            key = alias.get(str(sess), S.short_name(str(sess), prefixes()))
            out.setdefault(key, {"prove": 0, "decidi": 0, "guarda": 0, "segui": 0})[k] += int(n)
    for sess, c in tocca_tasks().items():
        bump(sess, "prove", c["prove"])
        bump(sess, "decidi", c["decidi"])
    try:
        for sess, n in results_mod().unseen_by_session().items():
            bump(sess, "guarda", n)
    except Exception:   # noqa: BLE001
        pass
    try:
        for sess, n in _load("cm-seguiti").by_session().items():
            bump(sess, "segui", n)
    except Exception:   # noqa: BLE001
        pass
    return out


def clear_needs_you(tm):
    """Il file needs-you/<session_id>.json della sessione tmux `tm` (quello che «Ti aspettano» legge), se c'e'."""
    for r in _json_cmd("sessions", "--json", "--no-screen") or []:
        if (r.get("tmux") or r.get("name")) == tm and r.get("session_id"):
            (Path(cm.expand(CFG["state_dir"])) / "needs-you" / f"{r['session_id']}.json").unlink(missing_ok=True)


def decision_send(cmd, arg):
    """1.37: «Salva come decisione» — il testo va alla master con `talk master`, che lo scrive nella sua memoria
    (un file e una riga nell'indice) e conferma. arg = il progetto, facoltativo. Master chiusa: resta nella casella."""
    text = str(cmd.get("text") or "").strip()
    if not text:
        return False, M("relay.cmd_decision_empty")
    if len(text) > DECISION_TEXT_MAX:
        return False, M("relay.cmd_decision_long", max=DECISION_TEXT_MAX)
    project = S.one_line(str(arg or "").strip())[:200]
    msg = M("relay.decision_to_master", device=from_device(cmd), text=text,
            project=M("relay.decision_project", project=project) if project else "")
    rc, out = relay_talk("master", msg, "--no-wait")
    if rc != 0:
        return False, fail_line(out, "talk failed")
    return True, M("relay.cmd_decision_inbox" if saved_in_inbox(out) else "relay.cmd_decision_sent")


def prefix_for(cmd, tm=""):
    """1.22 (30/09): il prefisso del prompt dice da dove arriva — `device` del comando («phone» | «watch» | «web», 1.36; «pc», 1.183);
    senza, uno neutro («via app»: prima della 1.36 diceva «polso» anche per la web app). `transcript` lo riconosce,
    lo toglie e ne fa `origin`. 10/10 (una sessione su win ha letto il divieto di SendMessage come divieto di passare un
    compito alla master): il prefisso dice come passarglielo; a una sessione su un altro host (HOST:nome, dove
    supervisor non c'e') dice di scriverlo per intero nella risposta."""
    dev = str(cmd.get("device") or "")
    p = M(f"relay.prompt_prefix_{dev}") if dev in DEVICE_OPS else M("relay.prompt_prefix")
    return p.replace(M("relay.prompt_handoff"), M("relay.prompt_handoff_remote")) if ":" in str(tm or "") else p


def is_live(tm):
    """La sessione tmux c'e' adesso (sessions --json): `talk` su una chiusa salva nella casella ed esce 0."""
    return any((r.get("tmux") or r.get("name")) == tm for r in (_json_cmd("sessions", "--json", "--no-screen") or []))


def saved_in_inbox(out):
    """`talk` ha solo messo il messaggio nella casella (sessione chiusa fra il controllo e la consegna): la sua riga
    rimanda a `talk --status <id>`, in ogni lingua."""
    return "talk --status" in (out or "")


RESOLVED_KEEP_S = 300   # 1.55: per quanto una domanda risolta al PC resta nello stato


def mark_answered(session, row):
    """1.55: l'id della domanda a cui un dispositivo ha appena risposto, perche' resolved_of non la dica «risolta al
    terminale». answered.json = {id: epoch}, tenuto un giorno."""
    cur = open_question_at(session, row)
    if cur is None:
        return
    p = rdir() / "answered.json"
    now = time.time()
    done = {k: v for k, v in read_json(p, {}).items() if now - float(v or 0) < 86400}
    done[f"q-{cur}-1"] = now
    write_json(p, done)


def resolved_of(questions, rows, now):
    """1.55 (14/10, dagli spunti della valutazione di Kaya): una domanda che era nello stato e non c'e' piu', senza una
    risposta da un dispositivo, e' stata risolta al PC. Resta {id, text, at} per RESOLVED_KEEP_S sotto il nome della
    sessione, cosi' il telefono la mostra «risolta al terminale» invece di farla sparire; spiega anche un rifiuto
    relay.cmd_question_changed. Solo sessioni ancora vive. resolved.json = {nome: {id, text, at}}."""
    p = rdir() / "resolved.json"
    store = {k: v for k, v in read_json(p, {}).items() if isinstance(v, dict) and now - float(v.get("at") or 0) < RESOLVED_KEEP_S}
    answered = read_json(rdir() / "answered.json", {})
    alive = {S.short_name(r.get("name") or r.get("tmux") or "", prefixes()) for r in rows if r.get("status") != "dead"}
    current = {S.short_name(tm, prefixes()): f"q-{int(q.get('asked_at') or 0)}-1" for tm, q in questions.items()}
    for name, s_ in last_sessions().items():
        q = s_.get("question") or {}
        if not q.get("id") or name not in alive or current.get(name) == q["id"] or q["id"] in answered:
            continue
        if (store.get(name) or {}).get("id") != q["id"]:
            store[name] = {"id": q["id"], "text": str(q.get("text") or ""), "at": int(now)}
    if store != read_json(p, {}):
        write_json(p, store)
    return store


def mark_queued(tm, text):
    """0319ab (21:43): la voce appena messa in coda da un prompt programmato prende origin «relay», cosi' quando
    `queue --due` la consegna il record nella casella e' del relay. Scritta qui, nel file della coda: la CLI di queue
    non ha un'opzione per farlo."""
    row = next((r for r in (_json_cmd("sessions", "--json", "--no-screen") or []) if (r.get("tmux") or r.get("name")) == tm), None)
    if not row or not row.get("session_id"):
        return
    p = Path(cm.expand(CFG["state_dir"])) / "queue" / row["session_id"]
    try:
        items = [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
    except (OSError, ValueError):
        return
    for it in reversed(items):
        if it.get("text") == text and not it.get("origin"):
            it["origin"] = "relay"
            break
    p.write_text("".join(json.dumps(i, ensure_ascii=False) + "\n" for i in items))


DUPLICATE_PROMPT_S = 60


def duplicate_prompt(tm, text, record=False):
    """14/10 (spunti della valutazione di Kaya): lo stesso testo alla stessa sessione entro DUPLICATE_PROMPT_S (la coda
    offline del telefono, un doppio tocco) parte una volta sola. Torna i secondi dall'invio di prima, o None; con
    `record` annota l'invio (solo dopo una consegna riuscita: un tentativo fallito si puo' ripetere subito).
    recent-prompts.json = {sessione: [[epoch, sha1 del testo]]}."""
    import hashlib
    p = rdir() / "recent-prompts.json"
    now = time.time()
    h = hashlib.sha1(" ".join(text.split()).encode()).hexdigest()
    window = float(R.get("duplicate_prompt_s", DUPLICATE_PROMPT_S))
    if window <= 0:
        return None
    recent = {k: [x for x in v if now - float(x[0]) < window] for k, v in read_json(p, {}).items() if isinstance(v, list)}
    hit = next((x for x in recent.get(tm, []) if x[1] == h), None)
    if hit and not record:
        return max(1, int(now - float(hit[0])))
    if not record:
        return None
    recent.setdefault(tm, []).append([now, h])
    write_json(p, {k: v for k, v in recent.items() if v})
    return None


QUESTION_SKEW_S = 60   # 1.52: margine per l'orologio del dispositivo nel ripiego senza `question`


def open_question_at(session, row):
    """L'asked_at della domanda aperta adesso, con la regola dello stato (ultimo evento waiting del ledger, altrimenti
    l'asked_at dell'ultima push); None se non se ne conosce nessuna. Letto all'esecuzione, non dall'ultima push: una
    domanda nuova fa il suo evento waiting subito, anche se la push non e' ancora partita."""
    sid = (row or {}).get("session_id") or ""
    ledger = core.ledger_rows()
    if row and row.get("host") and row.get("host") != "local":
        ledger += core.remote_events(row)
    asked = [S.epoch(x.get("ts")) for x in ledger if sid and x.get("session_id") == sid and x.get("event") == "waiting"]
    if asked:
        return int(asked[-1])
    q = (last_sessions().get(session) or {}).get("question") or {}
    return int(q["asked_at"]) if q.get("asked_at") else None


def question_changed(cmd, session, row):
    """1.52 (14/10, chiesto dal manutentore): una risposta vale solo per la domanda per cui e' stata data.
    Un comando rimasto in coda sul telefono offline arrivava dopo e premeva il tasto sulla domanda nuova. Con `question`
    (Question.id, «q-<asked_at>-1») deve coincidere con la domanda aperta; senza (app precedente) si rifiuta se la
    domanda aperta e' stata posta dopo `issued` piu' QUESTION_SKEW_S. Il testo del rifiuto, o None se si puo' rispondere."""
    cur = open_question_at(session, row)
    if cur is None:
        return None   # nessuna domanda nota: decide cm-answer («no open question»)
    qid = str(cmd.get("question") or "")
    if qid:
        m = re.fullmatch(r"q-(\d+)-\d+", qid)
        return None if m and int(m.group(1)) == cur else M("relay.cmd_question_changed", name=session)
    try:
        issued = float(cmd.get("issued") or 0)
    except (TypeError, ValueError):
        issued = 0.0
    if issued > 1e9 and cur > issued + QUESTION_SKEW_S:
        return M("relay.cmd_question_changed", name=session)
    return None


def fav_op(cmd, op, arg):
    """1.176 (12/12/2026, supervisor-preferiti-12-12): {op: fav_add, arg: <percorso assoluto>, group: bool} e
    {op: fav_remove, arg: <percorso assoluto>}, formato concordato con supervisor-app. Le regole sono quelle di
    `supervisor fav` (cm-fav.py): dentro workspace.root, cartella che c'e', solo la chiave favorites della config."""
    if not isinstance(arg, str) or not arg.strip():
        return False, M("relay.cmd_fav_bad_arg")
    group = cmd.get("group", False)
    if op == "fav_add" and not isinstance(group, bool):
        return False, M("relay.cmd_fav_bad_arg")
    fav = _load("cm-fav")
    rc, text = fav.add(arg, group) if op == "fav_add" else fav.remove(arg)
    if rc == 0:
        log(f"{op}: {fav.norm(arg)}")
        push_async()
    return rc == 0, text


def execute(cmd):
    """(ok, testo) per un comando del contratto: {op, session, arg, by}. Allow-list fissa, tutto via la CLI."""
    op = str(cmd.get("op") or "")
    session = str(cmd.get("session") or "")
    arg = cmd.get("arg")
    if op not in OPS and op not in ROOT_OPS and op not in DUP_OPS and op not in PC_OPS and op not in FAV_OPS and op not in SHARE_OPS and op not in FD_OPS and op not in FILM_OPS and op not in HANDOFF_OPS and op not in WORKS_OPS and not (op in NOTES_OPS and R.get("notes_dir")):   # 1.184 works; 1.179 handoffs; 1.178 fd_runs; 1.173: le op di `supervisor root` stanno in una lista loro; 1.174 close_duplicate; 1.175 open_url; 1.176 fav_add, fav_remove
        return False, M("relay.cmd_not_allowed", op=op or "?")
    tm = tmux_of(session)
    info = last_sessions().get(session) or {}
    try:
        if op == "answer":
            # 1.10 (15/09): arg «n» = l'opzione n; «text:<testo>» = «Type something.» + il testo; «chat» = «Chat about this»
            a = str(arg or "").strip()
            if a == "chat":
                pick = ["--chat"]
            elif a.startswith("text:"):
                if not a[5:].strip():
                    return False, M("relay.cmd_empty_text")
                pick = ["--text", a[5:].strip()]
            elif a.isdigit() and int(a):
                pick = [a]
            else:
                return False, M("relay.cmd_bad_answer", arg=a or "?")
            row = next((r for r in (_json_cmd("sessions", "--json", "--no-screen") or []) if (r.get("tmux") or r.get("name")) == tm), None)
            changed = question_changed(cmd, session, row)
            if changed:
                return False, changed
            if row:
                checkpoint(row.get("cwd"))
            rc, out = run_cm("answer", tm, *pick)
            if rc != 0:
                if (info.get("question") or {}).get("covered_by"):   # 1.200: sopra c'è la domanda di un server MCP
                    return False, info["question"]["text"]
                if (info.get("question") or {}).get("unreadable"):   # 1.181: aspetta davvero, ma il dialogo non si riconosce
                    return False, M("relay.dialog_unreadable", name=session)
                return False, fail_line(out, "answer failed")
            mark_answered(session, row)
            clear_waiting((row or {}).get("session_id"))
            m = re.search(r"risposto\s+(\d+)\.\s+(.*?)\s{2,}", out + "  ") or re.search(r"risposto\s+(\d+)\.\s+(\S.*)$", out.splitlines()[0])
            label = m.group(2).strip() if m else ""
            return True, M("relay.cmd_answered", n=m.group(1) if m else a, label=label)
        if op == "prompt":
            text = str(arg or "").strip()
            if not text:
                return False, "empty prompt"
            if not is_live(tm) and cmd.get("reopen") is True:
                # 1.65 (14/10, dall'analisi dei concorrenti): una sessione chiusa si riapre per session_id e riceve subito il
                # prompt (`talk --reopen`); se il rilancio non riesce il messaggio resta nella sua casella
                block, rid = person_cards(session, tm)   # 02/12: le schede aperte della sessione, in fondo al messaggio
                rc, out = talk_with_cards(tm, prefix_for(cmd, tm) + " " + with_scope(cmd, text) + block, rid, "--no-wait", "--reopen")
                if rc != 0:
                    return False, fail_line(out, "talk failed")
                if saved_in_inbox(out):
                    return False, M("relay.cmd_inbox_only", name=session)
                return True, M("relay.cmd_reopened_delivered", name=session)
            if not is_live(tm):
                return False, M("relay.cmd_not_running", name=session)
            if cmd.get("at") is not None:
                # 1.63 (14/10): «manda alle HH:MM» — l'ora l'ha calcolata il dispositivo (epoch); va nella coda della sessione
                try:
                    at = float(cmd["at"])
                except (TypeError, ValueError):
                    at = 0.0
                if not time.time() - 60 <= at <= time.time() + 7 * 86400:
                    return False, M("relay.cmd_prompt_bad_at")
                voice = " " + M("relay.prompt_voice") if cmd.get("voice") is True else ""
                full_text = prefix_for(cmd, tm) + voice + " " + with_scope(cmd, text)
                rc, out = run_cm("queue", tm, full_text, "--at-epoch", str(at))
                if rc != 0:
                    return False, fail_line(out, "queue failed")
                mark_queued(tm, full_text)
                return True, M("relay.cmd_prompt_scheduled", name=session, t=time.strftime("%H:%M", time.localtime(at)))
            ago = duplicate_prompt(tm, text)
            if ago is not None:
                return False, M("relay.cmd_prompt_duplicate", name=session, s=ago)
            row = next((r for r in (_json_cmd("sessions", "--json", "--no-screen") or []) if (r.get("tmux") or r.get("name")) == tm), None)
            # 1.42: un prompt dettato in modalita' live porta le istruzioni vocali dopo il prefisso (timeline e transcript le tolgono)
            voice = " " + M("relay.prompt_voice") if cmd.get("voice") is True else ""
            block, rid = person_cards(session, tm)   # 02/12 (sup-scheda-aperta-in-sessione-02-12): le schede aperte della sessione
            rc, out = talk_with_cards(tm, prefix_for(cmd, tm) + voice + " " + with_scope(cmd, text) + block, rid, "--no-wait")
            if rc != 0:
                return False, fail_line(out, "talk failed")
            if saved_in_inbox(out):
                return False, M("relay.cmd_inbox_only", name=session)
            aw = read_json(rdir() / "awaiting.json", {}); aw[tm] = int(time.time()); write_json(rdir() / "awaiting.json", aw)
            duplicate_prompt(tm, text, record=True)
            try:   # 1.33: un'azione ricorrente mandata dal telefono sale in cima alla lista
                _load("cm-recurring").mark_used(text)
            except Exception:   # noqa: BLE001 — un extra: mai far fallire il prompt
                pass
            # 14/10 (spunti della valutazione di Kaya): l'esito dice se la sessione lo legge adesso o a fine turno
            if row and (row.get("status") in ("busy", "waiting") or row.get("waiting")):
                return True, M("relay.cmd_prompt_queued", name=session)
            return True, M("relay.cmd_delivered")
        if op == "launch":
            path = str(arg or "")
            # 1.13 (16/09, dall'utente): «Nuova sessione» dal polso con il primo messaggio, nel campo `text` del comando. Un relay
            # che non conosce `text` lo ignora e lancia senza messaggio: mai un prompt a meta'
            prompt = " ".join(str(cmd.get("text") or "").split())
            if path and os.path.realpath(path) == os.path.realpath(cm.expand(CFG["workspace"]["root"])):
                # 19/11/2026 (supervisor-master-tocco-19-11, D3): la radice e' la cartella della master, che non sta
                # nell'inventario (sono le sue sottocartelle). Lanciarla e' riaprire la master: viva → ok senza lanciare;
                # chiusa → la sua ultima conversazione, o una nuova (core.reopen), poi il primo messaggio con talk
                master = core.master_name()
                saved = closed_saved().get(master)
                ok, code, f = core.reopen(master, run_cm, saved=saved)
                if ok and saved:
                    closed_file(master).unlink(missing_ok=True)
                if code == "alive":
                    push_async()
                    return True, M("relay.cmd_reopen_alive", name=master), {"session": S.short_name(master, prefixes())}
                if not ok:
                    return False, M(f"relay.cmd_reopen_{code}", name=master, **f)
                extra = {"session": S.short_name(master, prefixes())}
                if not prompt:
                    return True, M(f"relay.cmd_reopen_{code}", name=master, **f), extra
                rc, out = relay_talk(master, prefix_for(cmd, master) + " " + prompt, "--no-wait")
                if rc != 0:
                    return False, M("relay.cmd_launch_no_prompt", name=master, account=f.get("account") or "?", line=fail_line(out, "talk failed")), extra
                aw = read_json(rdir() / "awaiting.json", {}); aw[master] = int(time.time()); write_json(rdir() / "awaiting.json", aw)
                return True, M("relay.cmd_launched_prompt", name=master, account=f.get("account") or "?"), extra
            proj = next((p for p in inventory() if os.path.realpath(p["path"]) == os.path.realpath(path)), None) if path else None
            if not proj:
                return False, M("relay.cmd_no_project", path=path or "?")
            here = os.path.realpath(proj["path"])
            rows = _json_cmd("sessions", "--json", "--no-screen") or []
            before = {r.get("tmux") or r.get("name") for r in rows}
            # 11/11 (supervisor-installazione-semplice-11-11): la master gia' viva non si raddoppia; dal 19/11 lo fa il ramo
            # della radice qui sopra (questo controllo stava dopo l'inventario, che la radice non la contiene mai)
            # 1.9.2 (15/09, decisione dell'utente): la scheda sul desktop come reopen; senza desktop, senza finestra
            rc, out = run_cm("launch", proj["path"], "--window")
            if rc != 0:
                return False, fail_line(out, "launch failed")
            # il nome vero della sessione nata (launch prende il primo libero: «orbit-docs-2»), cosi' il polso apre la
            # Scheda giusta senza indovinare; e' lo stesso nome corto di sessions[].name
            new = [r.get("tmux") or r.get("name") for r in (_json_cmd("sessions", "--json", "--no-screen") or [])
                   if (r.get("tmux") or r.get("name")) not in before and r.get("cwd") and os.path.realpath(r["cwd"]) == here]
            extra = {"session": S.short_name(new[0], prefixes())} if new else {}
            if not prompt:
                return True, M("relay.cmd_launched", name=proj["name"], account=proj["account"]), extra
            if not new:
                return False, M("relay.cmd_launch_no_prompt", name=proj["name"], account=proj["account"], line="session not found"), extra
            rc, out = relay_talk(new[0], prefix_for(cmd, new[0]) + " " + prompt, "--no-wait")
            if rc != 0:
                return False, M("relay.cmd_launch_no_prompt", name=proj["name"], account=proj["account"],
                                line=fail_line(out, "talk failed")), extra
            aw = read_json(rdir() / "awaiting.json", {}); aw[new[0]] = int(time.time()); write_json(rdir() / "awaiting.json", aw)
            return True, M("relay.cmd_launched_prompt", name=proj["name"], account=proj["account"]), extra
        if op in ("follow", "unfollow"):
            fl = set(read_json(rdir() / "follow.json", []))
            (fl.add if op == "follow" else fl.discard)(tm)
            write_json(rdir() / "follow.json", sorted(fl))
            return True, M("relay.cmd_following" if op == "follow" else "relay.cmd_unfollowed", name=session)
        if op == "resume":
            if info.get("state") == "gone":
                return False, M("relay.cmd_gone", name=session)
            if not is_live(tm):
                return False, M("relay.cmd_not_running", name=session)
            rc, out = relay_talk(tm, prefix_for(cmd, tm) + " " + str((CFG.get("guard") or {}).get("resume_prompt") or "riprendi da dove eri"), "--no-wait")
            if rc != 0:
                return False, fail_line(out, "talk failed")
            if saved_in_inbox(out):
                return False, M("relay.cmd_inbox_only", name=session)
            return True, M("relay.cmd_resumed", name=session)
        if op == "reopen":
            # 1.9 (15/09): una sessione gone rilanciata nella sua cartella (la logica e' una sola, anche per il bot)
            # 1.84 (24/10): una sessione chiusa dall'app riparte con --resume del session_id salvato, mai --continue
            saved = closed_saved().get(tm)
            ok, code, f = core.reopen(tm, run_cm, saved=saved)
            if ok and saved:
                closed_file(tm).unlink(missing_ok=True)
            if code == "alive":
                # 11/11 (supervisor-installazione-semplice-11-11): l'app la vedeva chiusa perche' il suo stato era vecchio;
                # e' viva, quindi la richiesta e' soddisfatta: ok, e una push subito, cosi' l'app la mostra aperta
                push_async()
                return True, M("relay.cmd_reopen_alive", name=session), {"session": session}
            return ok, M(f"relay.cmd_reopen_{code}", name=session, **f)
        if op in ("model", "effort"):
            # 1.12 (16/09): dal selettore della sessione, SOLO per quella sessione — mai il default delle sessioni nuove.
            # Le verifiche (ferma al prompt, valore fra le scelte, conferma nel riquadro) le fa `supervisor model|effort`;
            # il testo di un rifiuto e' la sua prima riga, breve, e il polso la mostra cosi' com'e'.
            if info.get("state") == "gone":
                return False, M("relay.cmd_gone", name=session)
            rc, out = run_cm(op, tm, str(arg or "").strip())
            text = fail_line(out, f"{op} failed")
            if rc == 0:
                push_async()   # lo stato riporta subito il valore nuovo (annotato dal comando, cm-core lo usa)
            return rc == 0, text
        if op == "permission_mode":
            # 1.69 (15/10): Shift+Tab finche' il piè di pagina mostra la modalita' chiesta; le verifiche e i rifiuti li
            # fa `supervisor permissions`, la cui prima riga e' il testo per il telefono
            if info.get("state") == "gone":
                return False, M("relay.cmd_gone", name=session)
            rc, out = run_cm("permissions", tm, str(arg or "").strip())
            text = fail_line(out, "permission change failed")
            if rc == 0:
                push_async()
            return rc == 0, text
        if op == "night_add":
            # 1.17 (29/09): un lavoro nella coda di stanotte, dalla cartella di un progetto pubblicato come launch;
            # 1.49: o nella cartella della master, arg = il suo nome
            path = str(arg or "")
            proj = night_master() if path == night_master()["name"] else None
            proj = proj or (next((p for p in inventory() if os.path.realpath(p["path"]) == os.path.realpath(path)), None) if path else None)
            if not proj:
                return False, M("relay.cmd_no_project", path=path or "?")
            prompt = str(cmd.get("text") or "").strip()
            if not prompt:
                return False, M("relay.cmd_night_empty")
            rc, out = run_cm("night", "add", proj["path"], prompt)
            if rc == 4:
                return False, M("relay.cmd_night_full", max=night_max())
            if rc != 0:
                return False, fail_line(out, "night add failed")
            m = re.search(r"\b([0-9a-f]{8})\b", out)
            job = m.group(1) if m else "?"
            return True, M("relay.cmd_night_added", id=job, name=proj["name"], account=proj["account"]), {"job": job}
        if op == "night_remove":
            job = str(arg or "").strip()
            if not job:
                return False, M("relay.cmd_night_unknown", id="?")
            rc, out = run_cm("night", "remove", job)
            if rc == 1:
                return False, M("relay.cmd_night_unknown", id=job)
            if rc == 5:
                return False, M("relay.cmd_night_started", id=job)
            if rc != 0:
                return False, fail_line(out, "night remove failed")
            return True, M("relay.cmd_night_removed", id=job)
        if op == "report":
            return share_report(cmd, tm, session)
        if op == "transcript":
            if not session and cmd.get("sid"):   # 1.82: una conversazione chiusa, dal rapporto della notte
                return transcript_page(None, None, arg, sid=str(cmd.get("sid")))
            return transcript_page(session, tm, arg)
        if op == "diff":
            return diff_op(session, tm, arg)
        if op == "changes":
            return changes_op(session, tm, arg)
        if op == "silence":   # 1.159
            return silence_op(cmd, arg)
        if op == "subagents":   # 1.158
            return subagents_op(session, tm)
        if op == "file":
            return file_open(cmd, session, tm, arg)
        if op == "slash":
            return slash_send(cmd, session, tm, arg)
        if op == "approve":
            return approve_task(cmd, arg)
        if op == "approval_close":   # 1.129
            return approval_close(cmd, arg)
        if op == "elicit":   # 1.83
            return elicit_answer(cmd, arg)
        if op in ROOT_OPS:   # 1.173
            return root_op(cmd, op, arg)
        if op == "suggestion":   # 1.84
            return suggestion_act(cmd, arg)
        if op == "close_preview":   # 1.84
            return close_preview(cmd, arg, session)
        if op == "close":   # 1.84
            return close_sessions(cmd, arg, session)
        if op == "close_duplicate":   # 1.174
            return close_duplicate(cmd, arg)
        if op == "open_url":   # 1.175
            return open_url(cmd, arg)
        if op in NOTES_OPS:   # 1.198
            return notes_op(cmd, op, arg)
        if op == "show_path":   # 1.197
            return show_path(cmd, arg)
        if op in SHARE_OPS:   # 12/12/2026: share_create, shares, share_set, share_revoke (cm-relay-guest)
            return share_op(cmd)
        if op in FAV_OPS:   # 1.176
            return fav_op(cmd, op, arg)
        if op == "sys_kill":   # 1.90
            return sys_kill(cmd, arg)
        if op == "sys_unit_stop":   # 1.91
            return sys_unit_stop(cmd, arg)
        if op in ("plugins", "plugin_check", "plugin_update", "plugin_update_all"):   # 1.95
            return plugins_op(op, arg)
        if op == "kpi":   # 1.96
            return kpi_op()
        if op == "fd_runs":   # 1.178
            return fd_runs_op()
        if op == "film_words":   # 1.194
            return film_words_op(cmd, arg)
        if op == "handoffs":   # 1.179
            return handoffs_op(tm)
        if op == "works":   # 1.184
            return works_op(str(arg or session or "").strip())
        if op == "works_all":   # 1.188
            return works_all_op()
        if op == "home_order":   # 1.97
            return home_order_op(arg)
        if op == "max_sessions_set":   # 1.145
            return max_sessions_op(arg)
        if op == "monitors":   # 1.132
            return monitors_op(arg)
        if op == "monitor_refresh":   # 1.133
            return monitor_refresh_op(arg)
        if op == "attese":   # 1.130
            return attese_op()
        if op == "attesa":   # 1.130; 1.137 archive
            return attesa_op(arg, cmd.get("archive") is True)
        if op == "approval_redo":   # 1.137
            return approval_redo(cmd, arg)
        if op == "prove":   # 1.99
            return prove_op(arg)   # 1.134: con arg, una prova sola
        if op == "prova":   # 1.99
            return prova_op(cmd, arg)
        if op == "decisioni":   # 1.99
            return decisioni_op()
        if op == "decisione":   # 1.99
            return decisione_op(cmd, arg)
        if op == "standby":   # 1.163
            return standby_op(cmd, arg)
        if op == "conti":   # 1.103
            return True, json.dumps(conti_op(cmd, arg), ensure_ascii=False)
        if op == "conti_azione":   # 1.103
            return conti_azione(cmd, arg)
        if op in ("feedback_consent", "feedback_send", "feedback_text"):   # 1.105
            return feedback_op(cmd, op)
        if op == "feedback_app":   # 1.121
            return feedback_app(cmd)
        if op == "results":   # 1.106
            return results_op(arg)
        if op == "favicon":   # 1.153
            return favicon_get(arg)
        if op == "thumb":   # 1.136
            return result_thumb(arg)
        if op == "result_seen":   # 1.106
            return result_seen(arg)
        if op == "result_note":   # 1.106
            return result_note(cmd, arg)
        if op == "seguiti":   # 1.102
            return True, json.dumps(_load("cm-seguiti").view(), ensure_ascii=False)
        if op == "seguiti_azione":   # 1.102
            return seguiti_azione(cmd)
        if op == "prima_raccolta":   # 1.100
            return True, json.dumps(_load("cm-raccolta").view(), ensure_ascii=False)
        if op == "prima_raccolta_azione":   # 1.100
            return raccolta_azione(cmd)
        if op == "attention_done":   # 1.80
            return attention_done(cmd, arg)
        if op == "decision":
            return decision_send(cmd, arg)
        if op == "projects":
            return projects_list()
        if op == "night":
            return night_report(arg)
        if op == "nights":
            return nights_list()
        if op == "done":
            return done_list(arg)
        if op == "agenda":
            return agenda_list()
        if op == "agenda_set":
            return agenda_set(cmd, arg)
        if op == "studio":
            return studio_page()
        if op == "quota_route":
            return quota_route(cmd, session, tm, arg)
        if op == "project_new":
            return project_new(cmd, arg, cmd.get("text"))
        if op == "search":
            return search(arg)
        if op == "timeline":
            return timeline_page(cmd.get("session"), arg)
        if op == "pair_add":
            return pair_add_invite()
        if op == "unpair":
            return unpair(arg)
        if op == "interrupt":
            # 1.21 (30/09): il tasto Stop — `supervisor interrupt` manda un solo Esc, e solo a turno in corso
            if info.get("state") == "gone" or not is_live(tm):
                return False, M("relay.cmd_interrupt_gone", name=session)
            # 16/10: Stop subito dopo un invio dal telefono → il turno non e' ancora partito: si aspetta che parta
            sent = float(read_json(rdir() / "awaiting.json", {}).get(tm) or 0)
            rc, out = run_cm("interrupt", tm, *(("--wait", str(INTERRUPT_WAIT_S)) if time.time() - sent < 60 else ()))
            if rc == 0:
                aw = read_json(rdir() / "awaiting.json", {})
                if aw.pop(tm, None) is not None:
                    write_json(rdir() / "awaiting.json", aw)
                push_async()   # lo stato dice subito che il turno non gira piu'
                return True, M("relay.cmd_stopped", name=session)
            if rc == 1:
                return False, M("relay.cmd_nothing_to_stop", name=session)
            if rc == 4:
                return False, M("relay.cmd_still_running", name=session)
            return False, fail_line(out, "interrupt failed")
        if op == "last":
            row = next((r for r in (_json_cmd("sessions", "--json", "--no-screen") or []) if (r.get("tmux") or r.get("name")) == tm), None)
            text = last_message(row) if row else ""
            return (bool(text), text or M("relay.cmd_no_last", name=session))
        if op == "screen":
            # --join: tmux riunisce le righe mandate a capo, cosi' il polso non riceve parole spezzate
            rc, out = run_cm("screen", tm, "--lines", "30", "--join")
            return (rc == 0), ("\n".join(out.splitlines()[-30:]) if rc == 0 else (fail_line(out, "screen failed")))
        if op == "allow_all":
            q = info.get("question") or {}
            if not q:
                return False, M("relay.cmd_no_question", name=session)
            row = next((r for r in (_json_cmd("sessions", "--json", "--no-screen") or []) if (r.get("tmux") or r.get("name")) == tm), None)
            changed = question_changed(cmd, session, row)
            if changed:
                return False, changed
            if q.get("tier") == "high":
                return False, M("relay.cmd_high")
            opt = next((o for o in q.get("options", []) if re.search(r"don.?t ask again|non chiedere|sempre|always", str(o.get("label") or ""), re.I)), None)
            if not opt:
                return False, M("relay.cmd_no_allow_all")
            rc, out = run_cm("answer", tm, str(opt["n"]))
            if rc == 0:
                mark_answered(session, row)
                clear_waiting((row or {}).get("session_id"))
            return (rc == 0), (M("relay.cmd_answered", n=opt["n"], label=opt["label"]) if rc == 0 else (fail_line(out, "answer failed")))
    except subprocess.TimeoutExpired:
        return False, "timeout"
    return False, M("relay.cmd_not_allowed", op=op)
