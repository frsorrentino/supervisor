#!/usr/bin/env python3
"""Il riepilogo che supervisor scrive da se' ogni sera in un progetto (recap.project_log, docs/recap.md) non e' lavoro da salvare
(01/01/2027, supervisor-recap-non-conta-01-01). Prima un progetto chiuso e pulito tornava «chiusa con 1 file non committati» il
giorno dopo. Repository finti, nomi finti.

RN1 il solo riepilogo, modificato o nuovo: niente conto e niente elenco, ne' alla chiusura (git_dirty) ne' nel suggerimento (dirty_now)
RN2 in una docs/ tutta nuova git scrive «?? docs/»: pulito col solo riepilogo; con un altro file nuovo la cartella conta
RN3 gli altri file come prima, anche fuori dalla cartella del progetto e un recap.md altrove
RN4 un progetto in una sottocartella del repository: il suo riepilogo no, quello di un altro progetto si'
RN5 project_log vuoto: tutto conta; un altro percorso: conta docs/recap.md e non quello; caratteri speciali alla lettera; una cartella
    o un percorso fuori dal repository non nascondono niente
RN6 la voce «file fuori da git» di cm-suggest: col solo riepilogo non c'e'
RN7 fuori da git o in una cartella che manca: come prima, non si sa
RN8 cm-recap scrive davvero il file che qui non si conta, e non lo committa
"""
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
home = tmp / "home"
(home / ".claude").mkdir(parents=True)
state = tmp / "state"
state.mkdir()
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(state), "default_account": "personale",
                           "workspace": {"root": str(tmp), "project_dirs": ["."]},
                           "accounts": {"personale": {"config_dir": str(home / ".claude")}},
                           "relay": {"enabled": False, "dir": str(tmp / "relay")}, "registry": {"file": str(tmp / "registry.json")}}))
for k in ("TMUX", "TMUX_PANE", "CLAUDECODE"):
    os.environ.pop(k, None)
os.environ.update({"HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg), "CM_RELAY_NO_PUSH": "1", "CM_PROC_SCAN_PIDS": "",
                   "GIT_CONFIG_GLOBAL": "/dev/null"})


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_") + "_rn", T.SCRIPTS / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def with_log(value):
    """I due moduli con quel project_log nella configurazione (None: il default)."""
    c = json.loads(cfg.read_text())
    c.pop("recap", None)
    if value is not None:
        c["recap"] = {"project_log": value}
    cfg.write_text(json.dumps(c))
    return load("cm-relay"), load("cm-suggest")


def git(d, *a):
    return subprocess.run(["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *a], check=True, capture_output=True, text=True).stdout


def put(d, *files, text="dopo\n"):
    for f in files:
        (d / f).parent.mkdir(parents=True, exist_ok=True)
        (d / f).write_text(text)


def repo(name, *tracked):
    d = tmp / name
    d.mkdir()
    git(d, "init", "-q")
    put(d, *tracked, text="prima\n")
    git(d, "add", "-A")
    git(d, "commit", "-qm", "prova", "--allow-empty")
    return d


def seen(mods, d):
    rl, sg = mods
    n, paths = rl.git_dirty(str(d))
    return n, paths, sg.dirty_now(str(d))


DEF = with_log(None)
a = repo("uno", "docs/recap.md", "src/x.py")
put(a, "docs/recap.md")
b = repo("due", "docs/guida.md")
put(b, "docs/recap.md")
got = [seen(DEF, a), seen(DEF, b)]
T.check("RN1 only the recap written by supervisor, changed or new: nothing counted, nothing listed", got == [(0, [], 0)] * 2, str(got))

c = repo("tre", "x.py")
put(c, "docs/recap.md")
one = seen(DEF, c)
put(c, "docs/piano.md")
two = seen(DEF, c)
T.check("RN2 a docs/ that is all new («?? docs/»): clean with the recap alone; with another new file it counts",
        one == (0, [], 0) and two[0] == 1 and two[2] == 1 and two[1][0].startswith("docs/"), f"{one} {two}")

d = repo("quattro", "docs/recap.md", "src/x.py", "note/recap.md", "app/y.py")
put(d, "docs/recap.md", "src/x.py", "note/recap.md", "nuovo.txt")
r3, r3b = seen(DEF, d), seen(DEF, d / "app")
T.check("RN3 the other files as before, also outside the folder of the project, and a recap.md somewhere else",
        r3[0] == 3 == r3[2] and sorted(r3[1]) == ["note/recap.md", "nuovo.txt", "src/x.py"] and r3b[0] == 4 == r3b[2], f"{r3} {r3b}")

e = repo("cinque", "app/docs/recap.md", "app/x.py", "altra/docs/recap.md")
put(e, "app/docs/recap.md")
r4 = seen(DEF, e / "app")
put(e, "altra/docs/recap.md")
r4b = seen(DEF, e / "app")
T.check("RN4 a project in a subfolder of the repository: its own recap does not count, the one of another project does",
        r4 == (0, [], 0) and r4b == (1, ["altra/docs/recap.md"], 1), f"{r4} {r4b}")

off = seen(with_log(""), a)
other = with_log("diario/log [1]*.md")
f = repo("sei", "docs/recap.md", "diario/log [1]*.md", "diario/log 1x.md")
put(f, "docs/recap.md", "diario/log [1]*.md", "diario/log 1x.md")
r5 = seen(other, f)
folder, out_, dot = seen(with_log("docs"), a), seen(with_log(str(home / "recap.md")), a), seen(with_log("."), a)
up = seen(with_log("../recap-fuori.md"), a)
T.check("RN5 project_log empty: everything counts; another path: that one does not, docs/recap.md does, its characters are literal; a folder or a path outside the repository hides nothing",
        off == (1, ["docs/recap.md"], 1) and r5[0] == 2 == r5[2] and not any("[1]" in x for x in r5[1]) and folder[0] == out_[0] == dot[0] == up[0] == 1
        and folder[2] == out_[2] == dot[2] == up[2] == 1, f"{off} {r5} {folder} {out_} {dot} {up}")

SG = with_log(None)[1]
NOW = int(time.time())
ses = lambda p: {"name": "uno", "state": "gone", "project": str(p), "closed": {"at": NOW - 3600, "session_id": "S1", "dirty_n": 1, "dirty": ["docs/recap.md"]}}  # noqa: E731
none6, some6 = SG.unsaved_item(ses(a), NOW), SG.unsaved_item(ses(d), NOW)
T.check("RN6 the suggestion about files outside git: none with the recap alone, also when the closing had counted it; with other files it is there",
        none6 is None and some6 is not None and "3" in some6[2], f"{none6} {some6}")

(tmp / "sciolta").mkdir()
T.check("RN7 outside git, or a folder that is not there: unknown, as before",
        seen(DEF, tmp / "sciolta") == (None, None, None) and seen(DEF, tmp / "manca") == (None, None, None), str(seen(DEF, tmp / "sciolta")))

import datetime  # noqa: E402
g = repo("sette", "x.py")
RC = load("cm-recap")
grp = {"cwd": str(g), "project": "sette"}
n8, rel8 = RC.write_project_log([grp], {id(grp): ("Una frase", "")}, datetime.date(2027, 1, 1))
raw8 = git(g, "status", "--porcelain").strip()
T.check("RN8 the file cm-recap writes is the one that does not count, and supervisor does not commit it",
        n8 == 1 and rel8 == "docs/recap.md" and raw8 == "?? docs/" and seen(with_log(None), g) == (0, [], 0) and git(g, "log", "--oneline").count("\n") == 1, f"{n8} {rel8} {raw8}")
T.finish()
