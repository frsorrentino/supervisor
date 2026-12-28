#!/usr/bin/env python3
"""supervisor fav — i preferiti (12/12/2026, supervisor-preferiti-12-12; contratto 1.176).

Il maintainer dal telefono, 11/12 21:40-21:48, design approvato il 12/12 alle 07:37: le sessioni che apre spesso in una
sezione «Preferiti» in coda a «Sessioni» dell'app; una cartella madre (le pratiche di un cliente) come gruppo, che si
apre con le sue sottocartelle dalla piu' recente.

  supervisor fav add PATH [--group]   aggiunge (idempotente; --group su una voce gia' presente la fa gruppo)
  supervisor fav remove PATH          toglie
  supervisor fav list [--json]        elenca; --json stampa lo stesso oggetto che il relay mette in /state.favorites

Config: `favorites` = [{"path": "<assoluto>", "group": true|false}], nell'ordine d'aggiunta; si scrive solo quella chiave
del file utente, il resto com'e'. Il percorso conta reale (realpath): dentro `workspace.root` o rifiutato (exit 2), cosi'
un link che porta fuori resta fuori. Uscite: 0 ok, 1 config illeggibile, 2 fuori workspace o cartella inesistente,
3 (remove) non fra i preferiti.
"""
import importlib.util
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
# un gruppo pubblica al piu' tante sottocartelle (un gruppo vero ne ha 49): lo stato e' gia' sopra state_max_kb e
# fit_state non taglia favorites (un taglio li' scatterebbe sempre, come per feedback)
FAV_CHILDREN_MAX = 60


def _load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cm = _load("cm-config")


def M(key, **kw):
    return cm.msg(cm.load(warn=False), key, **kw)


def norm(path):
    return os.path.realpath(os.path.expanduser(str(path)))


def inside(cfg, path):
    root = norm(cm.expand(cfg["workspace"].get("root") or "~"))
    p = norm(path)
    try:
        return os.path.commonpath([root, p]) == root
    except ValueError:
        return False


def entries(cfg):
    out = []
    for e in cfg.get("favorites") or []:
        if isinstance(e, dict) and isinstance(e.get("path"), str) and e["path"].strip():
            out.append({"path": e["path"], "group": e.get("group") is True})
    return out


def _write(favs):
    """Solo `favorites` nel file utente, in un passo (tmp + replace), coi permessi del file. (ok, errore)."""
    target = cm.config_path()
    try:
        raw = json.loads(target.read_text()) if target.is_file() else {}
    except (OSError, ValueError) as e:
        return False, str(e)[:120]
    if not isinstance(raw, dict):
        return False, "not an object"
    raw["favorites"] = favs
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
        return False, str(e)[:120]
    return True, ""


def add(path, group=False):
    cfg = cm.load(warn=False)
    p = norm(path)
    if not inside(cfg, p):
        return 2, M("fav.outside", path=p, root=cm.expand(cfg["workspace"].get("root") or "~"))
    if not os.path.isdir(p):
        return 2, M("fav.no_dir", path=p)
    favs = entries(cfg)
    hit = next((e for e in favs if norm(e["path"]) == p), None)
    if hit and (hit["group"] or not group):
        return 0, M("fav.already", path=p)
    if hit:
        hit["group"] = True
    else:
        favs.append({"path": p, "group": bool(group)})
    ok, err = _write(favs)
    if not ok:
        return 1, M("fav.config_bad", error=err)
    return 0, M("fav.added_group" if group else "fav.added", path=p)


def remove(path):
    cfg = cm.load(warn=False)
    p = norm(path)
    favs = entries(cfg)
    keep = [e for e in favs if norm(e["path"]) != p]
    if len(keep) == len(favs):
        return 3, M("fav.not_found", path=p)
    ok, err = _write(keep)
    if not ok:
        return 1, M("fav.config_bad", error=err)
    return 0, M("fav.removed", path=p)


def _recent(d):
    """La recenza di una sottocartella: la cartella o il piu' recente dei suoi elementi diretti."""
    try:
        t = os.stat(d).st_mtime
        with os.scandir(d) as it:
            for x in it:
                try:
                    t = max(t, x.stat(follow_symlinks=False).st_mtime)
                except OSError:
                    pass
        return t
    except OSError:
        return 0.0


def _children(cfg, p, limit=FAV_CHILDREN_MAX):
    skip = set(cfg["workspace"].get("excluded_dirs") or []) | {"_archivio"}
    try:
        subs = [x for x in os.scandir(p) if x.is_dir(follow_symlinks=True) and not x.name.startswith(".") and x.name not in skip]
    except OSError:
        return []
    subs.sort(key=lambda x: (-_recent(x.path), x.name))
    return [{"path": os.path.join(p, x.name), "name": x.name, "open": False, "session": None} for x in subs[:limit]]


def scan(cfg):
    out = []
    for e in entries(cfg):
        p = e["path"]
        missing = not os.path.isdir(p)
        out.append({"path": p, "name": os.path.basename(p.rstrip("/")) or p, "group": e["group"], "open": False, "session": None,
                    "missing": missing, "children": _children(cfg, p) if e["group"] and not missing else []})
    return out


def mark_open(view, rows):
    by = {}
    for r in rows or []:
        if not isinstance(r, dict) or r.get("status") == "dead" or not r.get("cwd"):
            continue
        name = r.get("tmux") or r.get("name")
        if not name:
            continue
        k = norm(r["cwd"])
        if k not in by or (r.get("attached") and not by[k][1]):
            by[k] = (name, bool(r.get("attached")))
    for x in view:
        for y in [x] + list(x.get("children") or []):
            hit = by.get(norm(y["path"]))
            y["open"], y["session"] = (True, hit[0]) if hit else (False, None)
    return view


def view(cfg, rows):
    return mark_open(scan(cfg), rows)


def _rows():
    try:
        sess = _load("cm-sessions")
        return sess.collect(False)
    except Exception:   # noqa: BLE001 — senza righe nessuna voce e' aperta, l'elenco resta
        return []


def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(M("fav.usage"))
        return 0 if argv else 2
    sub, rest = argv[0], argv[1:]
    if sub in ("add", "aggiungi"):
        paths = [a for a in rest if not a.startswith("--")]
        if len(paths) != 1:
            print(M("fav.usage"), file=sys.stderr)
            return 2
        rc, text = add(paths[0], group="--group" in rest or "--gruppo" in rest)
    elif sub in ("remove", "rm", "togli"):
        if len(rest) != 1:
            print(M("fav.usage"), file=sys.stderr)
            return 2
        rc, text = remove(rest[0])
    elif sub in ("list", "ls", "elenco"):
        v = view(cm.load(warn=False), _rows())
        if "--json" in rest:
            print(json.dumps(v, ensure_ascii=False))
            return 0
        if not v:
            print(M("fav.list_empty"))
        for x in v:
            mark = "✗" if x["missing"] else ("●" if x["open"] else "★")
            extra = f" ({M('fav.list_children', n=len(x['children']))})" if x["group"] else ""
            sess = f" · {x['session']}" if x["session"] else ""
            print(f"{mark} {x['name']}{extra}{sess} — {x['path']}")
        return 0
    else:
        print(M("fav.usage"), file=sys.stderr)
        return 2
    print(text, file=sys.stdout if rc == 0 else sys.stderr)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
