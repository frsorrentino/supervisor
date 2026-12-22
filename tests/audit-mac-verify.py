#!/usr/bin/env python3
"""I punti solo-macOS della issue 9 (22/12/2026), con comandi finti su Linux; AM5 e AM6 su un Mac usano quelli veri.

AM1 (punto 5) doctor: cartella dei progetti sotto Desktop e verifica di cron mai fatta, o senza risposta → WARN col comando;
    verifica riuscita, cartella fuori da quelle protette o niente macOS → nessun WARN
AM2 (punto 6) un account ristretto ha /opt/homebrew/bin nel PATH su macOS, non altrove
AM3 (punto 7) nessuno script di shell usa sintassi di bash 4: mapfile, readarray, declare -A, ${x,,}, ${x^^}
AM4 (punto 8) cm-remote.sh su un Mac: RAM libera con la pagina di 16384 byte e con quella di 4096; il carico con la virgola
    decimale della lingua non perde i decimali
AM5 (punto 9) il contatore di `share selftest sessioni` vede un processo claude nella cartella, e non quello di un'altra
AM6 (punto 10) folder_map e ambito visibile con le maiuscole diverse da quelle del disco
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

REAL_MAC = sys.platform == "darwin"
tmp = Path(os.path.realpath(T.tmpdir()))
home = tmp / "home"
root = home / "Desktop" / "progetti"
root.mkdir(parents=True)
rdir = tmp / "relay"
rdir.mkdir()
cfgf = tmp / "config.json"
cfgf.write_text(json.dumps({"language": "en", "state_dir": str(tmp / "state"), "workspace": {"root": str(root)},
                            "accounts": {"p": {"config_dir": str(home / ".claude")}, "q": {"config_dir": str(home / ".claude-q")}},
                            "default_account": "p", "relay": {"dir": str(rdir)}}))
os.environ.update({"HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfgf)})
for k in ("CM_FAKE_MACOS", "CM_PROC_PLATFORM"):
    os.environ.pop(k, None)


def load(name):
    sp = importlib.util.spec_from_file_location(name.replace("-", "_") + "_am", T.SCRIPTS / f"{name}.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


CC = load("cm-config")
cfg = CC.load(warn=False)


def cron_rows(probe, where=root, mac="1"):
    f = rdir / "cron-probe.json"
    f.unlink(missing_ok=True)
    if probe is not None:
        f.write_text(json.dumps(probe))
    os.environ["CM_FAKE_MACOS"] = mac
    try:
        c = dict(cfg, workspace=dict(cfg["workspace"], root=str(where)))
        return [(r[0], r[1], r[3]) for r in CC.relay_push_rows(c) if "cron_disk" in r[1]]
    finally:
        os.environ.pop("CM_FAKE_MACOS")


warn = [("WARN", "doctor.cron_disk_access_unchecked", "doctor.fix_cron_disk_access_unchecked")]
got = [cron_rows(None), cron_rows({"ok": None, "folder": "Desktop"}), cron_rows({"ok": True, "folder": "Desktop"}), cron_rows(None, tmp)]
T.check("AM1 doctor on macOS: check of cron never made, or without an answer → WARN with the command; made, or a folder that is not protected → none",
        got[0] == warn and got[1] == warn and [r[0] for r in got[2]] == ["PASS"] and got[3] == [] and (REAL_MAC or cron_rows(None, mac="0") == []), str(got))

G = load("cm-guest")
G.share_root, G.profile_dir, G.ensure_profile_state, G.settings = (lambda *a: root), (lambda c: tmp / "prof"), (lambda p: None), (lambda *a: {})
real_load = G._load
G._load = lambda n: type("X", (), {"ensure": staticmethod(lambda *a: None)}) if n == "cm-trust" else real_load(n)
paths = {}
for plat in ("darwin", "linux"):
    os.environ["CM_PROC_PLATFORM"] = plat
    paths[plat] = G.argv(cfg, str(root))[0]["PATH"].split(":")
os.environ.pop("CM_PROC_PLATFORM")
T.check("AM2 restricted account: Homebrew's folder of Apple Silicon in PATH on macOS, not elsewhere; no empty entry",
        "/opt/homebrew/bin" in paths["darwin"] and "/opt/homebrew/bin" not in paths["linux"] and all(paths["darwin"] + paths["linux"])
        and {"/usr/local/bin", "/usr/bin", "/bin"} <= set(paths["linux"]) & set(paths["darwin"]), str(paths))

bad = []
for f in [*T.SCRIPTS.glob("*.sh"), *(T.PLUGIN / "remote").glob("*.sh")]:
    for n, line in enumerate(f.read_text().splitlines(), 1):
        code = re.sub(r"(^|\s)#.*", "", line)
        if re.search(r"\b(mapfile|readarray)\b|\b(declare|local|typeset) -A\b|\$\{\w+(\[[^]]*\])?(,,|\^\^)", code):
            bad.append(f"{f.name}:{n} {line.strip()[:100]}")
T.check("AM3 no script uses the syntax of bash 4 (macOS and cron have 3.2)", not bad, "\n".join(bad))

# AM4: le due funzioni vere di cm-remote.sh, con vm_stat e sysctl finti e senza /proc
src = (T.PLUGIN / "remote" / "cm-remote.sh").read_text()
fn = "\n".join(re.search(rf"^{n}\(\) .*?^}}$", src, re.S | re.M).group(0) for n in ("ram_kb", "load_pct"))
fn = fn.replace("/proc/meminfo", "/non-c-e/meminfo").replace("/proc/loadavg", "/non-c-e/loadavg")
awkn = re.search(r"^awkn\(\).*$", src, re.M).group(0)
fb = tmp / "macbin"
fb.mkdir()
(fb / "sysctl").write_text('#!/bin/sh\ncase "$*" in *memsize*) echo 8589934592 ;; *loadavg*) [ "$LC_ALL" = C ] && echo "{ 5.25 4.00 3.00 }" || echo "{ 5,25 4,00 3,00 }" ;; esac\n')
(fb / "vm_stat").write_text('#!/bin/sh\nprintf "Mach Virtual Memory Statistics: (page size of $PG bytes)\\nPages free:              10000.\\nPages active:           900000.\\nPages inactive:         100000.\\nPages speculative:        5000.\\nPages purgeable:          7000.\\n"\n')
for f in fb.iterdir():
    f.chmod(0o755)


def remote(call, page):
    return subprocess.run(["sh", "-c", f"{awkn}\nthreads() {{ echo 8; }}\n{fn}\n{call}"], capture_output=True, text=True,
                          env={"PATH": f"{fb}:/usr/bin:/bin:/usr/sbin", "PG": str(page), "LC_NUMERIC": "it_IT.UTF-8"}).stdout.strip()


r4 = [remote("ram_kb", 16384), remote("ram_kb", 4096), remote("load_pct", 16384)]
T.check("AM4 a Mac as a host: free RAM with pages of 16384 and of 4096 bytes; the load keeps its decimals whatever the language",
        r4 == [f"8388608 {115000 * 16}", f"8388608 {115000 * 4}", "65"], str(r4))

# AM5: un eseguibile chiamato claude, nella cartella e in un'altra
SH = load("cm-share")
exe = tmp / "bin" / "claude"
exe.parent.mkdir()
if REAL_MAC:
    shutil.copy("/bin/sleep", exe)
other = tmp / "altra"
other.mkdir()
if not REAL_MAC:   # il ramo macOS con ps e lsof finti: 4242 nella cartella, 4343 suo figlio, 4444 altrove
    pf = tmp / "psbin"
    pf.mkdir()
    (pf / "ps").write_text('''#!/bin/sh
case "$*" in *"-axww -o pid=,command="*) printf ' 4242 /x/claude --a\\n 4343 /x/claude -p b\\n 4444 /x/claude\\n 4545 vim claude.md\\n'; exit 0 ;; esac
for a in "$@"; do [ "$prev" = "-p" ] && pid="$a"; prev="$a"; done
case "$*" in *ppid=*) [ "$pid" = 4343 ] && echo 4242 || echo 1 ;; *command=*) [ "$pid" = 4545 ] && echo "vim claude.md" || echo "/x/claude --a" ;; esac
''')
    (pf / "lsof").write_text(f'#!/bin/sh\ncase "$*" in *"-p 4444"*) d={other} ;; *) d={root} ;; esac\nprintf "p1\\nfcwd\\nn$d\\n"\n')
    for f in pf.iterdir():
        f.chmod(0o755)
    path0 = os.environ["PATH"]
    os.environ.update(PATH=f"{pf}:{path0}", CM_PROC_PLATFORM="darwin")
    try:
        n_mac = SH.Sampler(str(root)).count()
    except OSError as e:
        n_mac = repr(e)
    # Linux: count() non deve nemmeno provare /proc quando la piattaforma e' macOS
    os.environ["PATH"] = path0
    os.environ.pop("CM_PROC_PLATFORM")
    T.check("AM5 the counter with macOS's ps and lsof: one independent claude in the folder; its child, one elsewhere and «vim claude.md» do not count", n_mac == 1, str(n_mac))
# su Linux un python col nome «claude»: lo sleep di uutils e' un binario solo e non accetta un altro nome
cmd = {"args": [str(exe), "30"]} if REAL_MAC else {"args": [str(exe), "-c", "import time; time.sleep(30)"], "executable": sys.executable}
ps = [subprocess.Popen(cwd=str(d), **cmd) for d in (root, other)]
time.sleep(0.4)
try:
    n = SH.Sampler(str(root)).count()
except OSError as e:
    n = repr(e)
for p in ps:
    p.kill()
    p.wait()
T.check("AM5 the counter with the real tools of this machine: one claude in the folder, the other folder's one does not count", n == 1, str(n))

# AM6: su un Mac il disco vero; su Linux F_GETPATH finto (un disco che non distingue le maiuscole non c'e')
lav = home / "Lavoro"
(lav / "progetto").mkdir(parents=True)
if not REAL_MAC:
    os.environ["CM_FAKE_MACOS"] = "1"
    (home / "lavoro" / "progetto").mkdir(parents=True)
    CC._getpath = lambda fd: os.readlink(f"/proc/self/fd/{fd}").replace(f"{home}/lavoro", str(lav))
c6 = dict(cfg, folder_map=[{"path": str(lav), "account": "q"}], workspace=dict(cfg["workspace"], root=str(lav)))
low = str(home / "lavoro" / "progetto")
acc = [CC.account_for(c6, p) for p in (low, low + "/non-ancora", str(lav), str(home / "altro"))]
seen = [CC._in_dirs(p, None, CC.scope_dirs(c6)) for p in (low, str(home / "altro"))]
os.environ.pop("CM_FAKE_MACOS", None)
CC._CWD_MEMO.clear()
lin = CC.account_for(c6, low) if not REAL_MAC else ("p", False)
T.check("AM6 folder_map with other capitals than the disk's: the folder's account, for one that does not exist yet too, and in the visible scope; on Linux two folders stay two",
        acc == [("q", True), ("q", True), ("q", True), ("p", False)] and seen == [True, False] and lin == ("p", False), f"{acc} {seen} {lin}")
shutil.rmtree(tmp, ignore_errors=True)
T.finish()
