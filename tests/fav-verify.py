#!/usr/bin/env python3
"""I preferiti (12/12/2026, supervisor-preferiti-12-12): cartelle e gruppi nella config, `supervisor fav add/remove/list`,
op `fav_add`/`fav_remove` del relay e `favorites` nello stato (contratto 1.176).

Richiesta del maintainer dal telefono, 11/12 21:40-21:48, design approvato il 12/12 alle 07:37: una sezione «Preferiti» in
coda a «Sessioni» nell'app; un gruppo (la cartella madre) si apre con le sue sottocartelle dalla piu' recente.

F1 add → list --json con la voce completa; remove → vuota; la config conserva le altre chiavi e i permessi 0600
F2 lo stesso percorso scritto in quattro modi → una voce sola; add --group di una voce gia' presente la fa gruppo
F3 fuori dal workspace (altrove, con «..», con un link che esce) o cartella inesistente → exit 2, config invariata;
   remove di un non preferito → exit 3
F4 figli di un gruppo dalla piu' recente (la cartella o un suo file diretto), senza nascoste, _archivio, file sciolti
F5 una cartella sparita dal disco → missing true, children []
F6 open/session dalle righe vive (una dead non conta), anche sui figli
F7 op fav_add/fav_remove del relay: cambiano la config; arg vuoto o non stringa, fuori workspace, group non booleano → ko
F8 push --dry-run: ops ha fav_add, fav_remove subito dopo le op di sempre (qui le ultime); favorites uguale a `fav list --json`; senza preferiti il campo
   manca; la fixture favorites-sample.json ha le chiavi del contratto
F9 un gruppo con piu' di 60 sottocartelle → le 60 piu' recenti
F10 project_new con madre un gruppo dei preferiti (fuori da project_parents) → chiede conferma col percorso, come per le
    madri di sempre; con una cartella qualunque → rifiutato come prima
"""
import importlib.util
import json
import os
import stat
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
home, state, rdir = tmp / "home", tmp / "state", tmp / "relay"
ws = tmp / "ws"
for d in (home / ".claude", state, rdir, ws / "personali"):
    d.mkdir(parents=True)
outside = tmp / "fuori"
outside.mkdir()
cfg = tmp / "config.json"
BASE = {"language": "it", "state_dir": str(state), "default_account": "personale", "workspace": {"root": str(ws)},
        "accounts": {"personale": {"config_dir": str(home / ".claude")}}, "relay": {"enabled": False, "dir": str(rdir)},
        "root": {"socket": str(tmp / "assente.sock")}, "sessions": {"max_sessions": 7}}


def reset_cfg(extra=None):
    cfg.write_text(json.dumps(dict(BASE, **(extra or {})), indent=2))
    os.chmod(cfg, 0o600)


reset_cfg()
fake_cm = tmp / "supervisor"
fake_cm.write_text("#!/bin/sh\ncase \"$1\" in sessions) echo '[]' ;; registry) echo '{\"sessioni\": []}' ;; quota) echo '{}' ;; *) echo '[]' ;; esac\n")
fake_cm.chmod(0o755)
for k in ("TMUX", "TMUX_PANE", "CLAUDECODE"):
    os.environ.pop(k, None)
ENV = {"HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg), "CM_RELAY_CM": str(fake_cm),
       "CM_PROC_SCAN_PIDS": "", "CM_RELAY_NO_PUSH": "1", "LANG": "it_IT.UTF-8"}
os.environ.update(ENV)
CLI = str(T.PLUGIN / "scripts" / "supervisor")


def fav(*args):
    r = subprocess.run([CLI, "fav", *args], capture_output=True, text=True, env=dict(os.environ, **ENV), timeout=60)
    return r.returncode, (r.stdout + r.stderr).strip(), r.stdout


def lst():
    rc, out, so = fav("list", "--json")
    try:
        return json.loads(so)
    except ValueError:
        return {"_err": out[-300:], "rc": rc}


def raw():
    return json.loads(cfg.read_text())


def check(name, fn):
    try:
        ok, info = fn()
    except Exception:   # noqa: BLE001 — sul codice di prima un comando che manca e' un rosso, non un traceback
        import traceback
        ok, info = False, traceback.format_exc().strip().splitlines()[-1]
    T.check(name, bool(ok), str(info)[:700])


def mod():
    spec = importlib.util.spec_from_file_location(f"cm_fav_{time.time_ns()}", T.SCRIPTS / "cm-fav.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


proj = ws / "personali" / "sito"
proj.mkdir()
P = os.path.realpath(proj)


def f1():
    reset_cfg()
    rc, out, _ = fav("add", str(proj))
    got = lst()
    after_add = raw()
    rc2, out2, _ = fav("remove", str(proj))
    empty = lst()
    r = raw()
    mode = stat.S_IMODE(os.stat(cfg).st_mode)
    want = [{"path": P, "name": "sito", "group": False, "open": False, "session": None, "missing": False, "children": []}]
    return (rc == 0 and got == want and after_add.get("favorites") == [{"path": P, "group": False}] and rc2 == 0 and empty == []
            and r.get("sessions") == {"max_sessions": 7} and r.get("workspace") == BASE["workspace"] and mode == 0o600), (rc, out, got, rc2, out2, empty, r, oct(mode))


check("F1 add → list --json with the whole entry; remove → empty; the other keys and mode 0600 stay", f1)


def f2():
    reset_cfg()
    forms = [str(proj), str(proj) + "/", str(proj / "x" / ".."), str(proj)]
    (proj / "x").mkdir(exist_ok=True)
    rcs = [fav("add", f)[0] for f in forms]
    one = raw().get("favorites")
    rc, _, _ = fav("add", str(proj), "--group")
    grp = raw().get("favorites")
    return rcs == [0, 0, 0, 0] and one == [{"path": P, "group": False}] and rc == 0 and grp == [{"path": P, "group": True}], (rcs, one, grp)


check("F2 the same path written four ways → one entry; add --group of an entry already there makes it a group", f2)


def f3():
    reset_cfg({"favorites": [{"path": P, "group": False}]})
    before = cfg.read_text()
    link = ws / "personali" / "link-fuori"
    if not link.exists():
        link.symlink_to(outside)
    rcs = [fav("add", p)[0] for p in (str(outside), str(ws / ".." / "fuori"), str(link), str(ws / "personali" / "non-esiste"))]
    rc_rm, out_rm, _ = fav("remove", str(ws / "personali"))
    return rcs == [2, 2, 2, 2] and cfg.read_text() == before and rc_rm == 3, (rcs, rc_rm, out_rm)


check("F3 outside the workspace (elsewhere, with «..», through a link) or a missing folder → exit 2, config unchanged; "
      "remove of a non-favourite → exit 3", f3)

grp = ws / "personali" / "gruppo-esempio"
for n in ("a", "b", "c", ".nascosta", "_archivio"):
    (grp / n).mkdir(parents=True, exist_ok=True)
(grp / "sciolto.txt").write_text("x")
(grp / "b" / "atto.docx").write_text("x")
now = time.time()
os.utime(grp / "a", (now - 9000, now - 9000))
os.utime(grp / "c", (now - 3000, now - 3000))
os.utime(grp / "b", (now - 20000, now - 20000))
os.utime(grp / "b" / "atto.docx", (now - 10, now - 10))   # b e' la piu' recente per un suo file
G = os.path.realpath(grp)


def f4():
    reset_cfg()
    rc, out, _ = fav("add", str(grp), "--group")
    v = lst()
    ch = (v[0] if v and isinstance(v, list) else {}).get("children")
    names = [c.get("name") for c in ch or []]
    keys_ok = all(set(c) == {"path", "name", "open", "session"} for c in ch or [])
    return rc == 0 and names == ["b", "c", "a"] and keys_ok and ch[0]["path"] == os.path.join(G, "b") and v[0]["group"] is True, (rc, out, v)


check("F4 a group's children from the most recent (the folder or one of its files), no hidden ones, _archivio, loose files", f4)


def f5():
    gone = ws / "personali" / "sparita"
    gone.mkdir(exist_ok=True)
    reset_cfg()
    fav("add", str(gone), "--group")
    gp = os.path.realpath(gone)
    gone.rmdir()
    v = lst()
    e = next((x for x in v if x.get("path") == gp), {}) if isinstance(v, list) else {}
    return e.get("missing") is True and e.get("children") == [] and e.get("name") == "sparita", v


check("F5 a folder gone from the disk → missing true, children []", f5)


def f6():
    reset_cfg({"favorites": [{"path": P, "group": False}, {"path": G, "group": True}]})
    m = mod()
    rows = [{"tmux": "sito-old", "cwd": P, "status": "dead"},
            {"tmux": "sito", "cwd": str(proj) + "/", "status": "idle", "attached": False},
            {"tmux": "c-pratica", "cwd": os.path.join(G, "c"), "status": "busy"}]
    v = m.view(m.cm.load(warn=False), rows)
    s, g = v[0], v[1]
    ch = {c["name"]: c for c in g["children"]}
    return (s["open"] is True and s["session"] == "sito" and g["open"] is False and g["session"] is None
            and ch["c"]["open"] is True and ch["c"]["session"] == "c-pratica" and ch["a"]["open"] is False and ch["a"]["session"] is None), v


check("F6 open/session from the live rows (a dead one does not count), on the children too", f6)


def f9():
    big = ws / "personali" / "tanti"
    for i in range(65):
        d = big / f"p{i:02d}"
        d.mkdir(parents=True, exist_ok=True)
        os.utime(d, (now - 1000 * (65 - i), now - 1000 * (65 - i)))   # p64 la piu' recente
    reset_cfg({"favorites": [{"path": os.path.realpath(big), "group": True}]})
    v = lst()
    ch = v[0]["children"] if isinstance(v, list) and v else []
    return len(ch) == 60 and ch[0]["name"] == "p64" and ch[-1]["name"] == "p05", [c["name"] for c in ch][:3]


check("F9 a group with more than 60 subfolders → the 60 most recent", f9)


# --- relay
def load_relay():
    spec = importlib.util.spec_from_file_location(f"cm_relay_fav{time.time_ns()}", T.SCRIPTS / "cm-relay.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.push_async = lambda *a, **k: None
    return m


def send(RL, op, arg, **kw):
    return RL.run_cmd(dict({"id": f"c-{time.time_ns()}", "op": op, "session": None, "arg": arg, "by": "web", "device": "web"}, **kw))


def f7():
    reset_cfg()
    RL = load_relay()
    r1 = send(RL, "fav_add", P, group=True)
    c1 = raw().get("favorites")
    r2 = send(RL, "fav_remove", P)
    c2 = raw().get("favorites")
    before = cfg.read_text()
    bad = [send(RL, "fav_add", ""), send(RL, "fav_add", 42), send(RL, "fav_add", str(outside)), send(RL, "fav_add", P, group="si"),
           send(RL, "fav_remove", "")]
    return (r1.get("ok") is True and c1 == [{"path": P, "group": True}] and r2.get("ok") is True and c2 == []
            and all(b.get("ok") is False for b in bad) and cfg.read_text() == before), (r1, c1, r2, c2, [b.get("ok") for b in bad])


check("F7 relay ops fav_add/fav_remove change the config; empty or non-string arg, outside, non-boolean group → ko", f7)


def push_state():
    r = subprocess.run([sys.executable, str(T.SCRIPTS / "cm-relay.py"), "push", "--dry-run"], capture_output=True, text=True,
                       env=dict(os.environ, **ENV), timeout=120)
    return json.loads(r.stdout) if r.stdout.strip().startswith("{") else {"_err": r.stderr[-400:]}


def f8():
    reset_cfg({"favorites": [{"path": P, "group": False}, {"path": G, "group": True}]})
    on = push_state()
    cli = lst()
    reset_cfg()
    off = push_state()
    fx = json.loads((T.ROOT / "tests/fixtures/relay/favorites-sample.json").read_text())
    favs = fx.get("favorites") or []
    fx_ok = (bool(favs) and all(set(f) == {"path", "name", "group", "open", "session", "missing", "children"} for f in favs)
             and any(f["group"] and f["children"] and all(set(c) == {"path", "name", "open", "session"} for c in f["children"]) for f in favs)
             and "fav_add" in (fx.get("ops") or []))
    # 1.177 (12/12): dopo fav_add e fav_remove vengono le op delle condivisioni con gli ospiti; 1.178 (15/12): poi fd_runs; 1.179 (16/12): poi handoffs; 1.184 (27/12): poi works; 1.188 (28/12): poi works_all; 1.194: poi film_words
    tail = ["fav_add", "fav_remove", "share_create", "shares", "share_set", "share_revoke", "fd_runs", "handoffs", "works", "works_all", "film_words"]
    return ((on.get("ops") or [])[-11:] == tail and on.get("favorites") == cli and len(cli) == 2
            and "favorites" not in off and (off.get("ops") or [])[-11:] == tail and fx_ok), (
        (on.get("ops") or [])[-11:], on.get("favorites"), cli, "favorites" in off, on.get("_err"), fx_ok)


check("F8 push --dry-run: ops end with fav_add, fav_remove and the share ops; favorites equal to `fav list --json`; absent without "
      "favourites; the fixture has the contract's keys", f8)



def f10():
    reset_cfg({"favorites": [{"path": G, "group": True}, {"path": P, "group": False}]})
    RL = load_relay()
    ok = send(RL, "project_new", G, text="nuova-pratica")
    not_group = send(RL, "project_new", P, text="nuova-pratica")
    return (ok.get("ok") is False and os.path.join(G, "nuova-pratica") in (ok.get("text") or "") and not (grp / "nuova-pratica").exists()
            and not_group.get("ok") is False and os.path.join(P, "nuova-pratica") not in (not_group.get("text") or "")), (ok, not_group)


check("F10 project_new with a favourite group as parent (not in project_parents) asks to confirm with the path; any other "
      "folder is refused as before", f10)

T.rm(str(tmp))
T.finish()
