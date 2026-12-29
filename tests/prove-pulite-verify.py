#!/usr/bin/env python3
"""Le prove tolgono le loro cartelle e chiudono i loro processi (29/12/2026, supervisor-prove-in-memoria-28-12).

Il 28/12 in /tmp c'erano 1283 cartelle delle prove, 2,1 GB, e sullo Yoga /tmp sta in memoria: la swap si e' riempita. Un relay e
due server tmux di prova erano ancora accesi dopo venti ore. La pulizia sta in un punto solo, tests/lib/cm_test.py: qui una prova
finta gira davvero, in un processo suo, e si contano cartelle e processi prima e dopo.

PP1 finita bene, con un controllo rosso, caduta con un'eccezione: zero cartelle, zero processi, e il codice d'uscita di prima
PP2 interrotta con SIGTERM, SIGINT, SIGHUP: lo stesso, e il processo risulta fermato da quel segnale
PP3 uccisa con SIGKILL: resta tutto; il giro dopo non lo tocca se ha meno di un'ora, poi toglie cartella e processi
PP4 una prova che gira da piu' di un'ora non perde la sua cartella
PP5 un figlio nato con fork che esce non toglie la cartella a chi lo ha creato
PP6 le cartelle stanno sul disco e non in memoria; una prova lanciata da un'altra sta dentro la sua
PP7 ogni prova importa cm_test prima di creare una cartella
PP8 un programma Python che cade apposta in una prova: il rapporto di Apport (Ubuntu) resta nella cartella del giro, niente di
    nuovo in /var/crash, che apre un avviso sullo schermo (supervisor-prove-apport-29-12); saltata dove Apport non c'e'
"""
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
fake = tmp / "finta.py"
fake.write_text(f'''
import os, subprocess, sys, tempfile, time
sys.path.insert(0, {str(T.ROOT / "tests/lib")!r})
import cm_test as T
a, b = T.tmpdir(), tempfile.mkdtemp(prefix="cm-tasks-")
subprocess.run([sys.executable, "-c", "import tempfile; tempfile.mkdtemp(prefix='nipote-')"], check=True)
os.mkdir(a + "/chiusa"); open(a + "/chiusa/x", "w").close(); os.chmod(a + "/chiusa", 0)
p = subprocess.Popen(["sleep", "300"], start_new_session=True)
q = subprocess.Popen(["sleep", "300"], start_new_session=True, env={{"PATH": os.environ["PATH"], "HOME": a}})
how = sys.argv[1]
if how == "fork" and os.fork() == 0:
    sys.exit(0)
if how == "fork":
    os.wait(); T.check("c'e' ancora", os.path.isdir(a)); T.finish()
print(p.pid, q.pid, flush=True)
if how == "cade":
    raise RuntimeError("caduta")
if how == "aspetta":
    time.sleep(120)
T.check("ok", how != "rosso")
T.finish()
''')
base = tmp / "base"
base.mkdir()
ENV = {k: v for k, v in os.environ.items() if k not in ("CM_TEST_RUN", "TMPDIR")}
ENV["CM_TEST_TMP"] = str(base)


def start(how):
    p = subprocess.Popen([sys.executable, str(fake), how], env=ENV, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    return p, [int(x) for x in p.stdout.readline().split()]


def dirs():
    return sorted(x.name for x in base.iterdir())


def alive(pids):
    return [x for x in pids if T.proc_alive(x) and not T.proc_zombie(x)]


# ------------------------------------------------------------------ PP1
for how, rc in (("bene", 0), ("rosso", 1), ("cade", 1)):
    p, kids = start(how)
    p.wait(30)
    T.check(f"PP1 «{how}»: no folder and no process left, exit {rc}", len(kids) == 2 and not dirs() and not alive(kids) and p.returncode == rc, f"{dirs()} {alive(kids)} {p.returncode}")

# ------------------------------------------------------------------ PP2
for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
    p, kids = start("aspetta")
    before = len(dirs()), len(alive(kids))
    p.send_signal(sig)
    p.wait(30)
    T.check(f"PP2 {sig.name}: one folder and two processes before, none after, and the process ended by that signal",
            before == (1, 2) and not dirs() and not alive(kids) and p.returncode == -sig, f"{before} {dirs()} {alive(kids)} {p.returncode}")

# ------------------------------------------------------------------ PP3
p, kids = start("aspetta")
p.kill()
p.wait(30)
left = dirs()
start("bene")[0].wait(30)
T.check("PP3 SIGKILL: the folder stays, and the next run does not touch it when it is younger than an hour", len(left) == 1 and dirs() == left and len(alive(kids)) == 2, f"{left} {dirs()} {alive(kids)}")
old = time.time() - 2 * 3600
os.utime(base / left[0], (old, old))
start("bene")[0].wait(30)
T.check("PP3 older than an hour: the next run closes its processes and removes it", not dirs() and not alive(kids), f"{dirs()} {alive(kids)}")

# ------------------------------------------------------------------ PP4
p, kids = start("aspetta")
mine = dirs()
os.utime(base / mine[0], (old, old))
start("bene")[0].wait(30)
T.check("PP4 a test at work for more than an hour keeps its folder and its processes", dirs() == mine and len(alive(kids)) == 2, f"{dirs()} {alive(kids)}")
p.terminate()
p.wait(30)

# ------------------------------------------------------------------ PP5
r = subprocess.run([sys.executable, str(fake), "fork"], env=ENV, capture_output=True, text=True, timeout=60)
T.check("PP5 a forked child that exits does not remove the folder of its parent", r.returncode == 0 and not dirs(), r.stdout + r.stderr[-300:])

# ------------------------------------------------------------------ PP6
if not T.macos():
    dev = os.stat("/var/tmp").st_dev
    kinds = {ln.split(" - ")[1].split()[0] for ln in Path("/proc/self/mountinfo").read_text().splitlines() if ln.split()[2] == f"{os.major(dev)}:{os.minor(dev)}"}
    T.check("PP6 the default folder of the tests is not in memory", kinds and "tmpfs" not in kinds, str(kinds))
src = "import sys; sys.path.insert(0, sys.argv[1]); import cm_test as T; print(T.RUN)"
inner = subprocess.run([sys.executable, "-c", src, str(T.ROOT / "tests/lib")], capture_output=True, text=True, timeout=30).stdout.strip()
T.check("PP6 a test started by another one is inside its folder", inner.startswith(T.RUN + "/") and not os.path.exists(inner), inner)

# ------------------------------------------------------------------ PP7
late = []
for f in sorted((T.ROOT / "tests").glob("*-verify.py")):
    lines = f.read_text(encoding="utf-8").splitlines()
    imp = next((i for i, x in enumerate(lines) if re.match(r"(import cm_test|from cm_test)", x)), None)
    made = next((i for i, x in enumerate(lines) if re.search(r"\b(mkdtemp|mkstemp|TemporaryDirectory|NamedTemporaryFile)\(", x)), None)
    if imp is None or (made is not None and made < imp):
        late.append(f.name)
T.check("PP7 every test imports cm_test before it makes a folder", not late, str(late))

# ------------------------------------------------------------------ PP8
hook = subprocess.run([sys.executable, "-c", "import sys, apport_python_hook as h; print(h.enabled() and sys.excepthook is not sys.__excepthook__)"],
                      capture_output=True, text=True).stdout.strip() == "True"
if hook and T.RUN.startswith("/var/"):
    crash = Path("/var/crash")
    seen = {x.name for x in crash.glob("*.crash")}
    boom = tmp / "cade-apposta.py"
    boom.write_text("raise RuntimeError('apposta')\n")
    r = subprocess.run([sys.executable, str(boom)], capture_output=True, text=True, timeout=60)
    here = [x.name for x in Path(T.RUN).glob("*cade-apposta.py.*.crash")]
    new = [x.name for x in crash.glob("*.crash") if x.name not in seen and "cade-apposta" in x.name]
    T.check("PP8 a program that crashes on purpose: its Apport report is in the folder of the run, nothing new in /var/crash",
            r.returncode == 1 and len(here) == 1 and not new, f"{here} {new} {r.stderr[-200:]}")
else:
    print("  --  PP8 skipped: no Apport here, or it would not look at this folder")
T.finish()
