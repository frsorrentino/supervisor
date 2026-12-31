#!/usr/bin/env python3
"""supervisor chat-files — le copie dei file mandati in chat (31/12/2026, supervisor-copia-file-chat-30-12).

  supervisor chat-files                quante copie, quanto spazio, fino a quando
  supervisor chat-files rm FILE        toglie la copia di un file (il percorso com'era quando e' stato mandato)
  supervisor chat-files clear --yes    le toglie tutte

Un file mandato con SendUserFile si apre anche se poi l'originale e' stato spostato o cancellato. La copia nasce nel gancio
PreToolUse del solo SendUserFile (`keep`, il JSON del gancio su stdin): prima dell'invio, quindi prima di qualunque comando che
viene dopo, anche nello stesso messaggio. Gli altri strumenti non lo avviano.

- L'originale, finche' c'e', vince sempre: la copia si apre solo se manca (cm-relay-cmds.file_open, i Risultati, le anteprime).
- Restano sulla macchina della sessione, leggibili solo dall'utente: blobs/<sha256> (stesso contenuto, una copia) e
  refs/<sha1 del percorso>.json (quale contenuto aveva quel percorso l'ultima volta che e' stato mandato).
- Escono dopo chat_files.days, o le piu' vecchie oltre chat_files.max_gb. Le cartelle di chat_files.exclude non ne hanno mai.
"""
import hashlib
import importlib.util
import json
import os
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_") + "_cf", HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cm = _load("cm-config")
CFG = cm.load(warn=False)
M = lambda k, **kw: cm.msg(CFG, k, **kw)  # noqa: E731

# la cartella di sempre: un altro PC la cerca li' (cm-adapters.kept_file), senza conoscere la configurazione di questo
DEFAULT_DIR = "~/.local/share/cc-supervisor/chat-files"
FREE_MIN = 2 * 1024 ** 3   # con meno disco libero di cosi' niente copie
ORPHAN_S = 3600            # una copia senza percorso, o a meta': un gancio interrotto


def conf():
    return dict({"enabled": True, "dir": "", "days": 90, "max_gb": 3, "exclude": []}, **(CFG.get("chat_files") or {}))


def base():
    return Path(cm.expand(conf()["dir"] or DEFAULT_DIR))


def ref_of(path):
    return base() / "refs" / (hashlib.sha1(str(path).encode("utf-8", "surrogatepass")).hexdigest() + ".json")


def excluded(path):
    """Il percorso, o quello vero dietro un collegamento, sta in una cartella senza copie."""
    seen = {os.path.normpath(str(path)), os.path.realpath(str(path))}
    for d in conf()["exclude"] or []:
        d = cm.expand(str(d))
        for top in {os.path.normpath(d), os.path.realpath(d)}:
            if any(p == top or p.startswith(top.rstrip(os.sep) + os.sep) for p in seen):
                return True
    return False


def _read(ref):
    try:
        r = json.loads(ref.read_text(encoding="utf-8"))
        return r if isinstance(r, dict) and r.get("path") and len(str(r.get("sha256"))) == 64 else None
    except (OSError, ValueError):
        return None


def _write(ref, r):
    tmp = ref.with_name(f"{ref.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(r, f, ensure_ascii=False)
    os.replace(tmp, ref)


def keep(path, now=None):
    """Copia `path`, o rinfresca la copia che c'e'. True se dopo c'e' una copia di quello che il file e' adesso."""
    now = now or time.time()
    c = conf()
    if not c["enabled"] or not os.path.isfile(path) or excluded(path):
        return False
    st = os.stat(path)
    d, ref = base(), ref_of(path)
    if st.st_size > float(c["max_gb"]) * 1024 ** 3:
        return False
    for x in (d, d / "blobs", d / "refs"):
        x.mkdir(parents=True, exist_ok=True, mode=0o700)
    old = _read(ref)
    if old and old.get("size") == st.st_size and old.get("mtime_ns") == st.st_mtime_ns and (d / "blobs" / old["sha256"]).is_file():
        _write(ref, dict(old, at=int(now)))
        return True
    if shutil.disk_usage(d).free < FREE_MIN + st.st_size:
        return False
    tmp, h = d / "blobs" / f"{ref.stem}.{os.getpid()}.tmp", hashlib.sha256()
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(fd, "wb") as out, open(path, "rb") as f:
            while chunk := f.read(1024 * 1024):
                h.update(chunk)
                out.write(chunk)
        size = os.path.getsize(tmp)
        os.replace(tmp, d / "blobs" / h.hexdigest())   # lo stesso contenuto finisce sullo stesso nome
    finally:
        tmp.unlink(missing_ok=True)
    _write(ref, {"path": str(path), "sha256": h.hexdigest(), "size": size, "mtime_ns": st.st_mtime_ns, "at": int(now)})
    return True


def kept(path):
    """(la copia, i suoi byte) di un percorso, o None. Chi chiama guarda prima se c'e' l'originale."""
    r = _read(ref_of(path)) if path else None
    if not r or r["path"] != str(path) or excluded(path):
        return None
    b = base() / "blobs" / r["sha256"]
    return (b, r["size"]) if b.is_file() else None


def prune(now=None):
    """Fuori le copie scadute, quelle di una cartella esclusa dopo, e le piu' vecchie finche' il totale sta nel tetto."""
    now = now or time.time()
    c, d = conf(), base()
    try:
        had = {p.name for p in (d / "blobs").iterdir()}
        refs = [(p, _read(p)) for p in (d / "refs").iterdir()]
    except OSError:
        return
    live, used = [], set()
    for p, r in refs:
        if r is None:
            if p.suffix == ".json" or now - p.stat().st_mtime > ORPHAN_S:
                p.unlink(missing_ok=True)
        elif now - r.get("at", 0) > float(c["days"]) * 86400 or excluded(r["path"]):
            used.add(r["sha256"])
            p.unlink(missing_ok=True)
        else:
            live.append((r["at"], p, r))
    live.sort(key=lambda x: -x[0])   # dalla piu' recente: chi non ci sta piu' esce
    room, inside = float(c["max_gb"]) * 1024 ** 3, set()
    for _, p, r in live:
        used.add(r["sha256"])
        if r["sha256"] in inside:
            continue
        room -= r["size"]
        if room < 0:
            p.unlink(missing_ok=True)
        else:
            inside.add(r["sha256"])
    for name in had - inside:
        b = d / "blobs" / name
        try:
            # una copia senza percorso puo' essere di un gancio che sta scrivendo adesso: si aspetta un'ora
            if name in used or now - b.stat().st_mtime > ORPHAN_S:
                b.unlink()
        except OSError:
            pass


def hook():
    """PreToolUse di SendUserFile. Mai un errore e mai una parola: l'invio parte comunque."""
    try:
        d = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
        if d.get("tool_name") != "SendUserFile" or not conf()["enabled"]:
            return
        # gli stessi percorsi che la conversazione elenca: e' con quelli che il telefono chiede il file
        for f in _load("cm-core")._files_of("SendUserFile", d.get("tool_input"), d.get("cwd") or ""):
            try:
                keep(f["path"])
            except OSError:
                pass
        prune()
    except Exception:   # noqa: BLE001
        pass


def stats():
    refs = [r for r in map(_read, (base() / "refs").glob("*.json")) if r]
    return refs, sum({r["sha256"]: r["size"] for r in refs}.values())


def main(argv):
    if argv == ["keep"]:
        hook()
        return 0
    if not argv:
        refs, size = stats()
        c = conf()
        print(M("chat_files.stats" if c["enabled"] else "chat_files.off", n=len(refs), mb=round(size / 1024 ** 2, 1), dir=base(), days=c["days"], gb=c["max_gb"]))
        return 0
    if argv[0] == "rm" and len(argv) == 2:
        path = argv[1] if ref_of(argv[1]).is_file() else os.path.abspath(cm.expand(argv[1]))
        r = _read(ref_of(path))
        if not r:
            print(M("chat_files.none", path=path), file=sys.stderr)
            return 1
        ref_of(path).unlink()
        others = [x["path"] for x in stats()[0] if x["sha256"] == r["sha256"]]
        if not others:
            (base() / "blobs" / r["sha256"]).unlink(missing_ok=True)
        print(M("chat_files.removed", path=path) + (" " + M("chat_files.same", paths=", ".join(others)) if others else ""))
        return 0
    if argv == ["clear", "--yes"]:
        n = len(stats()[0])
        for sub in ("refs", "blobs"):
            for p in (base() / sub).glob("*"):
                p.unlink(missing_ok=True)
        print(M("chat_files.cleared", n=n))
        return 0
    print(M("chat_files.usage"), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
