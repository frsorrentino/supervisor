#!/usr/bin/env python3
"""The person's notes between this PC and their devices (31/12/2026, supervisor-note-canale-31-12, contract 1.198): ops `notes`,
`note_put`, `note_delete`, only with `relay.notes_dir`. Contract 1.199 (supervisor-note-date-31-12): a note can have a date.

The folder: one Markdown file per note, `<title>-<id>.md`, with a header (id, creata, modificata, scritta_su, colore,
etichette, da, and for a date quando, fine, ripeti, importo, fatto; an unknown line stays as it is); images in `allegati/<id>/`; a deleted note goes to `.cestino/`. Other programs
write in the same folder at any time: an editor, the notes window of the desktop.

- No text is ever lost. `rev` is the fingerprint of what the note says (text, colour, labels, link, date), not of the file. A change
  that starts from an older `rev` becomes a second note. The new file takes the place of the old one with an exchange in one
  step, and what comes out is read again: if someone wrote in that moment, that becomes the second note.
- The same command sent twice gives the same answer and writes once (`puts` in the index).
- The index, <relay.dir>/notes.json, has ids, fingerprints and numbers. A title, a text or a file name (made from the title) never
  goes in the index, in a log or in an error.
- An id is eight hex digits, or the command is refused: no path comes from a device.
"""
import contextlib
import ctypes
import datetime
import fcntl
import hashlib
import json
import mimetypes
import os
import re
import secrets
import time
import unicodedata

ID = re.compile(r"[0-9a-f]{8}")
WORD = re.compile(r"[a-z0-9][a-z0-9-]{0,23}")
TEXT_MAX = 200_000   # characters
LABELS_MAX, LABEL_MAX, LINK_MAX = 20, 40, 2048
PUTS_MAX, GONE_MAX = 1000, 2000
ATTACH_MAX = 5
IMAGES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif", "image/heic": ".heic"}
HEADER = {"id": "id", "creata": "created", "modificata": "modified", "scritta_su": "written_on", "colore": "color",
          "etichette": "labels", "da": "from", "quando": "when", "fine": "end", "ripeti": "repeat", "importo": "amount", "fatto": "done"}
LISTS = ("labels", "done")
DATED = ("when", "end", "repeat", "amount", "done")   # 1.199: all optional, to the devices as they are written in the file
DONE_MAX = 4000
DAY = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
REPEAT = re.compile(r"ogni (?:giorno|settimana|mese|anno|(?:[2-9]|[1-9][0-9]{1,2}) (?:giorni|settimane|mesi|anni))")
AMOUNT = re.compile(r"[0-9]{1,9}(?:,[0-9]{2})? €")
ONE_NOTE = "google"   # the event of a calendar: it stays in the file, never goes to a device, and only one note has it
HEAD_LINE = re.compile(r"([A-Za-z_][\w-]*):(?:\s+(.*))?")
_SEEN = {}   # file name -> (its stat, id, rev, attachments): in memory only


class Refused(Exception):
    """`key` is a message without anything of the note; `retry`: the same command may work later."""

    def __init__(self, key, retry=False, **kw):
        super().__init__(key)
        self.key, self.retry, self.kw = key, retry, kw


def now_iso():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def rev_of(n):
    dated = {k: n[k] for k in DATED if n.get(k)}   # without them the rev is the one of 1.198: the devices have changes in their queue that start from it
    said = [n["text"], n["color"], n["labels"], n["from"]] + ([dated] if dated else [])
    return hashlib.sha256(json.dumps(said, ensure_ascii=False).encode("utf-8", "surrogatepass")).hexdigest()[:12]


def dated_ok(k, v):
    """A device can write this value: a real day, `2027-01-14T15:00`, a week `2027-W02` (only `when`), a repetition, euros."""
    if k == "done":
        return isinstance(v, list) and len(v) <= DONE_MAX and all(isinstance(x, str) and re.fullmatch(DAY, x) and _is_time(x) for x in v)
    if not isinstance(v, str):
        return False
    if k in ("repeat", "amount"):
        return bool((REPEAT if k == "repeat" else AMOUNT).fullmatch(v))
    return bool(re.fullmatch(DAY + r"(?:T(?:[01][0-9]|2[0-3]):[0-5][0-9])?" + (r"|[0-9]{4}-W[0-9]{2}" if k == "when" else ""), v)) and _is_time(v)


def _is_time(v):
    try:
        datetime.date.fromisocalendar(int(v[:4]), int(v[6:]), 1) if "W" in v else datetime.datetime.fromisoformat(v)
    except ValueError:
        return False
    return True


# ------------------------------------------------------------------ the file

def _value(raw):
    raw = (raw or "").strip()
    if len(raw) > 1 and raw[0] == raw[-1] == '"':
        try:
            return str(json.loads(raw))
        except ValueError:
            pass
    return raw[1:-1].replace("''", "'") if len(raw) > 1 and raw[0] == raw[-1] == "'" else raw


def _labels(raw):
    raw = (raw or "").strip()
    raw = raw[1:-1] if raw.startswith("[") and raw.endswith("]") else raw
    return [v for v in (_value(m) for m in re.findall(r'\s*("(?:[^"\\]|\\.)*"|\'(?:[^\']|\'\')*\'|[^,]+)', raw)) if v]


def _plain(v):
    """A header value as it is, or in quotes when a reader could take it for something else."""
    return v if re.fullmatch(r"[^\s\[\]{},:#&*!|>'\"%@`-][^\[\]{},#\"'\x00-\x1f]*", v) and v == v.strip() and ": " not in v else json.dumps(v, ensure_ascii=False)


def parse(raw):
    """The note in the bytes of a file: the fields, `text`, `head` (the lines of the header) and `locked`: too long or not
    UTF-8, so a device can read its beginning and never write over it."""
    locked = False
    try:
        s = raw.decode("utf-8")
    except UnicodeDecodeError:
        s, locked = raw.decode("utf-8", "replace"), True
    s = s[1:] if s.startswith("\ufeff") else s
    n = {"id": None, "created": None, "modified": None, "written_on": None, "color": None, "labels": [], "from": None,
         "when": None, "end": None, "repeat": None, "amount": None, "done": []}
    head, text, lines = [], s, s.split("\n")
    if lines[0].rstrip() == "---":
        end = next((i for i, ln in enumerate(lines[1:200], 1) if ln.rstrip() == "---"), None)
        body = [ln.rstrip("\r") for ln in lines[1:end]] if end else []
        if end and any(HEAD_LINE.fullmatch(ln) for ln in body) and all(not ln.strip() or ln[0] in " -#" or HEAD_LINE.fullmatch(ln) for ln in body):
            head, text = body, "\n".join(lines[end + 1:])
    k = None
    for ln in head:
        m = HEAD_LINE.fullmatch(ln)
        if not m:
            if k in LISTS and ln.strip().startswith("- "):   # one label per line
                n[k].append(_value(ln.strip()[2:]))
            continue
        k = HEADER.get(m.group(1))
        if k:
            n[k] = _labels(m.group(2)) if k in LISTS else _value(m.group(2)) or None
    n["text"] = text.rstrip("\r\n")
    if len(n["text"]) > TEXT_MAX:
        locked = True
    n.update(head=head, locked=locked)
    return n


def build(n):
    """The bytes of the file: the known fields first, then the lines of the old header we do not know, then the text."""
    out = ["---"]
    for name, k in HEADER.items():
        v = n.get(k)
        if v:
            out.append(f"{name}: " + ("[" + ", ".join(_plain(x) for x in v) + "]" if k in LISTS else v if k in ("id", "created", "modified") else _plain(v)))
    return ("\n".join(out + _kept(n) + ["---", n["text"]]) + "\n").encode("utf-8")


def _kept(n, without=()):
    """The lines of the old header that are not one of our fields, nor one of `without`."""
    out, skipping = [], False
    for ln in n.get("head") or []:
        m = HEAD_LINE.fullmatch(ln)
        skipping = m.group(1) in HEADER or m.group(1) in without if m else skipping   # the lines under a field go with it
        if not skipping:
            out.append(ln)
    return out


def file_name(text, nid):
    first = next((ln for ln in text.split("\n") if ln.strip()), "")
    s = unicodedata.normalize("NFKD", first).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s)[:40].strip("-")
    return f"{s or 'nota'}-{nid}.md"


def _exchange(a, b):
    """The two files change places in one step (Linux renameat2, macOS renamex_np). False where it is not possible."""
    try:
        lib = ctypes.CDLL(None, use_errno=True)
        a, b = os.fsencode(a), os.fsencode(b)
        if hasattr(lib, "renameat2"):
            return lib.renameat2(-100, a, -100, b, 2) == 0
        return lib.renamex_np(a, b, 2) == 0 if hasattr(lib, "renamex_np") else False
    except (OSError, AttributeError, ValueError):
        return False


# ------------------------------------------------------------------ the folder and its index

class Notes:
    def __init__(self, folder, relay_dir):
        self.dir, self.index, self.lock = os.path.realpath(folder), os.path.join(relay_dir, "notes.json"), os.path.join(relay_dir, "notes.lock")

    @contextlib.contextmanager
    def open(self):
        os.makedirs(os.path.dirname(self.lock), exist_ok=True)
        with open(self.lock, "w") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            self.ix = self._load()
            before = "" if self.new else json.dumps(self.ix, sort_keys=True)   # a new index is kept at once: its epoch is in the cursor
            self.scan()
            try:
                yield self.ix
            finally:
                if json.dumps(self.ix, sort_keys=True) != before:
                    tmp = f"{self.index}.{os.getpid()}.tmp"
                    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
                        json.dump(self.ix, f)
                    os.replace(tmp, self.index)

    def _load(self):
        self.new = False
        where = hashlib.sha256(self.dir.encode("utf-8", "surrogateescape")).hexdigest()[:12]
        try:
            with open(self.index) as f:
                d = json.load(f)
            if d["dir"] == where and ID.fullmatch(d["epoch"]) and isinstance(d["notes"], dict) and isinstance(d["puts"], dict):
                return d
        except (OSError, ValueError, KeyError, TypeError):
            pass
        self.new = True
        return {"dir": where, "epoch": secrets.token_hex(4), "seq": 0, "floor": 0, "notes": {}, "puts": {}}

    def _attached(self, nid):
        d, out = os.path.join(self.dir, "allegati", nid), []
        try:
            for e in os.scandir(d):
                if e.is_file(follow_symlinks=False) and not e.name.startswith("."):
                    out.append({"name": e.name, "size": e.stat().st_size, "mime": mimetypes.guess_type(e.name)[0] or "application/octet-stream"})
        except OSError:
            pass
        return sorted(out, key=lambda f: f["name"])

    def read(self, name):
        with open(os.path.join(self.dir, name), "rb") as f:
            return parse(f.read())

    def scan(self):
        """What is in the folder now, in `self.files` ({id: name}); what changed takes the next numbers of `seq`."""
        self.files, notes, unread = {}, self.ix["notes"], False
        try:
            names = sorted(e.name for e in os.scandir(self.dir) if e.name.endswith(".md") and not e.name.startswith(".") and e.is_file(follow_symlinks=False))
        except FileNotFoundError:
            if any(not x.get("gone") for x in notes.values()):
                raise Refused("notes.no_folder", retry=True) from None   # a disk not mounted is not a folder of deleted notes
            names = []
        except OSError:
            raise Refused("notes.no_folder", retry=True) from None
        rows = []
        for name in names:
            try:
                st = os.stat(os.path.join(self.dir, name))
                sig = (st.st_mtime_ns, st.st_size, st.st_ino, self.dir)
                hit = _SEEN.get(name)
                if not hit or hit[0] != sig:
                    n = self.read(name)
                    hit = _SEEN[name] = (sig, n["id"] if ID.fullmatch(n["id"] or "") else None, rev_of(n), st.st_mtime)
                rows.append((name, hit))
            except OSError:
                unread = True
        # two files with one id (a copy made by hand): it stays with the one that has it in the name; the other, as a file without a
        # header, has an id made from its name, always the same
        rows.sort(key=lambda r: (r[1][1] or "") not in r[0] or not r[1][1])
        revs = {}
        for name, (_, nid, rev, at) in rows:
            if not nid or nid in self.files:
                nid = hashlib.sha256(name.encode("utf-8", "surrogateescape")).hexdigest()[:8]
            if nid not in self.files:
                self.files[nid], revs[nid] = name, (rev, at)
        for name in [n for n, h in _SEEN.items() if h[0][3] == self.dir and n not in names]:
            del _SEEN[name]
        for nid, (rev, at) in sorted(revs.items(), key=lambda r: r[1][1]):
            sig = hashlib.sha256(json.dumps(self._attached(nid)).encode()).hexdigest()[:12]
            old = notes.get(nid)
            if not old or old.get("gone") or old["rev"] != rev or old["files"] != sig:
                notes[nid] = {"rev": rev, "files": sig, "seq": self._next()}
        for nid in [i for i in notes if i not in self.files and not notes[i].get("gone")] if not unread else []:
            notes[nid] = {"rev": notes[nid]["rev"], "files": "", "seq": self._next(), "gone": True}
        gone = sorted((x["seq"], i) for i, x in notes.items() if x.get("gone"))
        for seq, nid in gone[:-GONE_MAX]:   # who has not asked for so long reads everything again
            self.ix["floor"] = max(self.ix["floor"], seq)
            del notes[nid]

    def _next(self):
        self.ix["seq"] += 1
        return self.ix["seq"]

    def cursor(self, seq=None):
        return f"{self.ix['epoch']}.{self.ix['seq'] if seq is None else seq}"

    def summary(self):
        return {"cursor": self.cursor(), "count": len(self.files)}

    # -------------------------------------------------------------- the three ops

    def changes(self, cursor, max_bytes):
        m = re.fullmatch(r"([0-9a-f]{8})\.(\d{1,15})", str(cursor or ""))
        full = not m or m.group(1) != self.ix["epoch"] or not self.ix["floor"] <= int(m.group(2)) <= self.ix["seq"]
        since = 0 if full else int(m.group(2))
        out, size, last, more = [], 0, since, False
        for seq, nid in sorted((x["seq"], i) for i, x in self.ix["notes"].items() if x["seq"] > since):
            x = self.ix["notes"][nid]
            if x.get("gone"):
                row = None if full else {"id": nid, "rev": x["rev"], "deleted": True}
            else:
                try:
                    n = self.read(self.files[nid])
                except OSError:
                    raise Refused("notes.busy", retry=True) from None   # it changed in this moment
                row = {"id": nid, "rev": rev_of(n), "created": n["created"] or n["modified"] or self._mtime(nid), "modified": n["modified"] or self._mtime(nid),
                       "written_on": n["written_on"], "color": n["color"], "labels": n["labels"], "from": n["from"], "files": self._attached(nid),
                       **{k: n[k] for k in DATED if n[k]}, "deleted": False, **({"locked": True} if n["locked"] else {}), "text": n["text"][:TEXT_MAX]}
            if row:
                b = len(json.dumps(row, ensure_ascii=False).encode("utf-8", "replace")) + 2
                if out and size + b > max_bytes:
                    more = True
                    break
                out.append(row)
                size += b
            last = seq
        return {"cursor": self.cursor(last if more else None), "more": more, "full": full, "notes": out}

    def _mtime(self, nid):
        try:
            return datetime.datetime.fromtimestamp(os.path.getmtime(os.path.join(self.dir, self.files[nid]))).astimezone().isoformat(timespec="seconds")
        except OSError:
            return now_iso()

    def put(self, d, fetch, copy_title):
        """`fetch(share id)` → (mime, name, bytes) of an image; `copy_title(device)` → the words after the title of a second note."""
        q = self._asked(d)
        dig = hashlib.sha256(json.dumps(q, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        done = self.ix["puts"].get(dig)
        if done:   # the answer got lost and the device sends it again
            return {"id": done[0], "rev": done[1], **({"conflict": True} if done[2] else {})}
        nid, name, conflict = q["id"], self.files.get(q["id"]), False
        old = self.read(name) if name else None
        # a value written by hand in the file («quando: domani») comes back as it went: it does not stop a change of the text
        if any(q[k] and not dated_ok(k, q[k]) and not (old and q[k] == old[k]) for k in DATED if k in q["given"]):
            raise Refused("notes.bad_field")
        images = [fetch(s) for s in q["attach"]]
        os.makedirs(self.dir, mode=0o700, exist_ok=True)
        new = dict(old or {"head": [], "created": None}, id=nid, text=q["text"], written_on=q["written_on"] or (old or {}).get("written_on"),
                   modified=q["modified"] or now_iso())
        new["created"] = new["created"] or q["created"] or new["modified"]
        for k in ("color", "labels", "from", *DATED):
            if k in q["given"] or not old:
                new[k] = q.get(k)
        if old and (old["locked"] or rev_of(old) not in (q["base"], rev_of(new))):
            conflict = True
        elif not old:
            self._images(new, images)
            self._create(new)
        elif rev_of(old) != rev_of(new) or images:
            self._images(new, images)
            taken = self._replace(name, new, rev_of(old))
            if taken is None:
                conflict = True
            elif taken:   # someone wrote while the two changed places: theirs is the second note
                self._second(taken, nid, dig + "taken", copy_title, [])
        if conflict:
            new = self._second(dict(new, head=[], created=q["modified"] or now_iso()), nid, dig, copy_title, images)
        self.scan()
        self.ix["puts"][dig] = [new["id"], rev_of(new), conflict, int(time.time())]
        for k in sorted(self.ix["puts"], key=lambda k: self.ix["puts"][k][3])[:-PUTS_MAX]:
            del self.ix["puts"][k]
        return {"id": new["id"], "rev": rev_of(new), **({"conflict": True} if conflict else {})}

    def delete(self, d):
        nid, base = d.get("id"), d.get("base")
        if not isinstance(nid, str) or not ID.fullmatch(nid) or not (base is None or isinstance(base, str)):
            raise Refused("notes.bad_id")
        name = self.files.get(nid)
        if not name:
            return {"id": nid, "deleted": True}
        rev = rev_of(self.read(name))
        if rev != base:
            return {"id": nid, "rev": rev, "conflict": True}
        bin_, src = os.path.join(self.dir, ".cestino"), os.path.join(self.dir, name)
        os.makedirs(os.path.join(bin_, "allegati"), mode=0o700, exist_ok=True)
        dst = self._free(os.path.join(bin_, name))
        os.rename(src, dst)
        with open(dst, "rb") as f:
            now = rev_of(parse(f.read()))
        if now != base and not os.path.lexists(src):   # someone wrote in this moment
            os.rename(dst, src)
            self.scan()
            return {"id": nid, "rev": now, "conflict": True}
        os.utime(dst)   # the bin counts the days from here
        att = os.path.join(self.dir, "allegati", nid)
        if os.path.isdir(att) and not os.path.islink(att):
            os.rename(att, self._free(os.path.join(bin_, "allegati", nid)))
        self.scan()
        return {"id": nid, "deleted": True}

    # -------------------------------------------------------------- pieces of put

    def _asked(self, d):
        nid, base, text = d.get("id"), d.get("base"), d.get("text")
        if not isinstance(nid, str) or not ID.fullmatch(nid) or not (base is None or isinstance(base, str)):
            raise Refused("notes.bad_id")
        if not isinstance(text, str) or "\x00" in text or any(0xD800 <= ord(c) < 0xE000 for c in text):
            raise Refused("notes.bad_text")
        if len(text) > TEXT_MAX:
            raise Refused("notes.too_long", max=TEXT_MAX)
        text = text.rstrip("\r\n")
        if not text.strip() and base is None and not d.get("attach"):
            raise Refused("notes.empty")

        def line(v, cap):
            if not isinstance(v, str) or len(v) > cap or any(unicodedata.category(c) in ("Cc", "Cs", "Zl", "Zp") for c in v):
                raise Refused("notes.bad_field")
            return v.strip() or None

        labels, attach = d.get("labels") or [], d.get("attach") or []
        if not isinstance(labels, list) or len(labels) > LABELS_MAX or not isinstance(attach, list) or len(attach) > ATTACH_MAX or not all(isinstance(a, str) for a in attach):
            raise Refused("notes.bad_field")
        out = {"id": nid, "base": base, "text": text, "attach": attach, "labels": [x for x in (line(v, LABEL_MAX) for v in labels) if x],
               "color": line(d.get("color") or "", 24), "from": line(d.get("from") or "", LINK_MAX), "written_on": line(d.get("written_on") or "", 24),
               "given": sorted(k for k in ("color", "labels", "from", *DATED) if k in d)}
        for k in DATED:   # only the ones that came: a command without dates keeps the digest it had in 1.198, in `puts`
            if k in d:
                if d[k] is not None and not (isinstance(d[k], list) if k == "done" else isinstance(d[k], str) and d[k]):
                    raise Refused("notes.bad_field")
                out[k] = d[k] or None
        if any(out[k] and not WORD.fullmatch(out[k]) for k in ("color", "written_on")):
            raise Refused("notes.bad_field")
        for k in ("created", "modified"):
            v = out[k] = line(d.get(k) or "", 40)
            try:
                if v and datetime.datetime.fromisoformat(v.replace("Z", "+00:00")).tzinfo is None:
                    raise ValueError
            except ValueError:
                raise Refused("notes.bad_field") from None
        return out

    def _free(self, path):
        root, ext = os.path.splitext(path)
        i = 1
        while os.path.lexists(path):
            i += 1
            path = f"{root}-{i}{ext}"
        return path

    def _tmp(self, raw, like=None):
        tmp = os.path.join(self.dir, f".nota-{secrets.token_hex(6)}.tmp")
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            if like:
                os.fchmod(f.fileno(), os.stat(like).st_mode & 0o777)
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        return tmp

    def _create(self, n):
        tmp, path = self._tmp(build(n)), self._free(os.path.join(self.dir, file_name(n["text"], n["id"])))
        try:
            os.link(tmp, path)   # never over a file that appears now
            os.unlink(tmp)
        except FileExistsError:
            os.unlink(tmp)
            raise Refused("notes.busy", retry=True) from None
        except OSError:   # a file system without links
            os.rename(tmp, path)

    def _replace(self, name, n, rev, kept=None):
        """False: done. None: the file has changed and nothing was written. A note: what was there, changed in that moment.
        `kept`: the lines we do not know that the file has now, when they are not the ones of `n`."""
        path = os.path.join(self.dir, name)
        tmp = self._tmp(build(n), like=path)
        try:
            if rev_of(self.read(name)) != rev:
                return None
            if not _exchange(tmp, path):
                os.replace(tmp, path)
                return False
            with open(tmp, "rb") as f:
                was = parse(f.read())
            if rev_of(was) != rev:
                return was
            # in that moment only a line we do not know was written (the event of the calendar): it stays
            if _kept(was) != (_kept(n) if kept is None else kept):
                return self._replace(name, dict(n, head=was["head"]), rev_of(n), _kept(n))
            return False
        except FileNotFoundError:
            return None   # deleted in this moment: the second note keeps the text
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(tmp)

    def _second(self, n, source, dig, copy_title, images):
        """A note beside `source`, with its own id (made from the command: the same command makes the same one) and its own images."""
        n = dict(n, head=_kept(n, without=(ONE_NOTE,)))
        h = hashlib.sha256(dig.encode()).hexdigest()
        ids = [h[i:i + 8] for i in range(0, 64, 8)]
        nid = next((i for i in ids if i in self.files and rev_of(self.read(self.files[i])) == rev_of(self._named(n, source, i, copy_title))), None)
        again = nid is not None
        nid = nid or next(i for i in ids if i not in self.files and i not in self.ix["notes"])
        out = self._named(n, source, nid, copy_title)
        for name in {m for m in re.findall(rf"allegati/{nid}/([^\s()<>\"/]+)", out["text"])}:
            real = next((x["name"] for x in self._attached(source) if x["name"] == name or _url(x["name"]) == name), None)
            if real:
                with open(os.path.join(self.dir, "allegati", source, real), "rb") as f:
                    self._image(nid, real, f.read())
        self._images(out, images)
        if not again:
            self._create(out)
        return out

    def _named(self, n, source, nid, copy_title):
        words, lines = copy_title(n.get("written_on")), n["text"].split("\n")
        i = next((i for i, ln in enumerate(lines) if ln.strip()), None)
        if i is not None and lines[i].startswith("# "):
            lines[i] = f"{lines[i].rstrip()} ({words})"
        else:
            lines = [f"# {words[:1].upper()}{words[1:]}", ""] + lines
        return dict(n, id=nid, text="\n".join(lines).replace(f"allegati/{source}/", f"allegati/{nid}/"))

    def _image(self, nid, name, data):
        d = os.path.join(self.dir, "allegati", nid)
        os.makedirs(d, mode=0o700, exist_ok=True)
        if os.path.realpath(d) != d:
            raise Refused("notes.no_folder")
        path = os.path.join(d, name)
        while os.path.lexists(path):
            if os.path.isfile(path) and not os.path.islink(path) and os.path.getsize(path) == len(data) and open(path, "rb").read() == data:
                return os.path.basename(path)
            path = self._free(path)
        tmp = os.path.join(d, f".{secrets.token_hex(6)}.tmp")
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(data)
        os.rename(tmp, path)
        return os.path.basename(path)

    def _images(self, n, images):
        """The images of the command in the note's folder; a name already taken by another image changes, in the text too."""
        for mime, name, data in images:
            if mime not in IMAGES:
                raise Refused("notes.bad_image")
            name = re.sub(r"[^\w.-]+", "-", unicodedata.normalize("NFC", name or "")).strip(".-") or "immagine"
            if (mimetypes.guess_type(name)[0] or "") != mime:
                name = os.path.splitext(name)[0] + IMAGES[mime]
            real = self._image(n["id"], name[-100:].lstrip(".-"), data)
            if real != name:
                n["text"] = n["text"].replace(f"allegati/{n['id']}/{name}", f"allegati/{n['id']}/{real}")
            if f"allegati/{n['id']}/{real}" not in n["text"]:
                n["text"] = f"{n['text']}\n\n![](allegati/{n['id']}/{real})".lstrip("\n")

    def attachment(self, nid, name):
        """The path of an image of a note, or None."""
        if not ID.fullmatch(nid) or name not in [f["name"] for f in self._attached(nid)]:
            return None
        path = os.path.join(self.dir, "allegati", nid, name)
        return path if os.path.realpath(path) == path else None


def _url(name):
    import urllib.parse
    return urllib.parse.quote(name)
