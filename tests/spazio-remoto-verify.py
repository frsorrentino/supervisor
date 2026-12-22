#!/usr/bin/env python3
"""Lo spazio su disco letto da cm-remote.sh (22/12/2026, supervisor-df-appeso-22-12): un mount morto non ferma piu' `status`.

SR1 con un df che non risponde mai (come con un mount sshfs morto) `status` e `probe` rispondono, e nessun df resta indietro
SR2 i numeri sono quelli del filesystem della cartella (os.statvfs), anche per una cartella che non esiste ancora; il punto di
    mount e' quello vero
SR3 se non risponde nemmeno il filesystem della cartella (uno stat che ignora TERM): entro il limite lo spazio e' null, e lo
    stat non resta indietro
"""
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

if not os.path.exists("/proc/self/mountinfo"):
    print("skip: solo Linux")
    sys.exit(0)
tmp = Path(T.tmpdir())
home = tmp / "home"
root = home / "lavoro" / "non-ancora"
(home / "lavoro").mkdir(parents=True)
SH = str(T.PLUGIN / "remote" / "cm-remote.sh")


def fake(name, body):
    d = tmp / f"bin-{name}"
    d.mkdir()
    (d / name).write_text(f"#!/bin/sh\necho $$ >> {tmp}/{name}.pids\n{body}\n")
    (d / name).chmod(0o755)
    return d


def run(verb, bindir):
    env = dict(os.environ, HOME=str(home), PATH=f"{bindir}:{os.environ['PATH']}")
    t0 = time.time()
    p = subprocess.Popen(["sh", SH, str(root), verb], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=env, start_new_session=True)
    try:
        out, _ = p.communicate(timeout=30)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        p.communicate()
        return None, time.time() - t0
    return json.loads(out.split("@@CM-JSON@@\n", 1)[1]), time.time() - t0


def left(name):
    f = tmp / f"{name}.pids"
    return [p for p in (f.read_text().split() if f.exists() else []) if os.path.exists(f"/proc/{p}")]


df = fake("df", "exec sleep 300")
st, took = run("status", df)
pr, tookp = run("probe", df)
T.check("SR1 a df that never answers: status and probe answer all the same, no df left behind",
        bool(st) and bool(pr) and st.get("disk_free_gb") is not None and not left("df"), f"{took:.0f}s {tookp:.0f}s {str(st)[:300]} left {left('df')}")

v = os.statvfs(home)
mnt = str(home)
while not os.path.ismount(mnt):
    mnt = os.path.dirname(mnt)
want = v.f_bavail * v.f_frsize
disks = [d for d in ((st or {}).get("disks") or [(st or {}).get("disk")]) if d]
T.check("SR2 the numbers of the folder's own filesystem, for a folder not created yet too; the real mount point",
        bool(st) and abs(st["disk_free_gb"] - want / 2**30) < 1 and bool(disks) and disks[0]["path"] == mnt
        and abs(disks[0]["free_b"] - want) < 2**30 and abs(disks[0]["total_b"] - v.f_blocks * v.f_frsize) < 2**20,
        f"want {want / 2**30:.1f} {mnt} {v.f_blocks * v.f_frsize} got {str(st)[:900]}")

s3, took3 = run("status", fake("stat", "trap '' TERM\nwhile :; do sleep 1; done"))
T.check("SR3 the folder's own filesystem does not answer: null within the limit, no stat left behind",
        bool(s3) and s3.get("disk_free_gb") is None and took3 < 25 and not left("stat"), f"{took3:.0f}s {str(s3)[:300]} left {left('stat')}")
T.rm(str(tmp))
T.finish()
