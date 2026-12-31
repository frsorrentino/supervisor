#!/usr/bin/env python3
"""Show a file of this PC in its file manager (31/12/2026, supervisor-apri-percorso-31-12, contract 1.197, op `show_path`).

A path written in the chat becomes a link in the app's window on the PC. The folder opens with the file selected; the file
itself is never opened and never run.

- Linux: org.freedesktop.FileManager1 (Dolphin, Nautilus, Nemo…), ShowItems for a file and ShowFolders for a folder. Without
  it, `xdg-open` on the folder. macOS: `open -R`. WSL: Windows Explorer.
- The path goes in a `file://` address with every special character encoded, or as one argument: never through a shell.
- Nothing here writes the path in a log: the caller gets only the outcome.
"""
import os
import re
import shutil
import subprocess
import sys
import unicodedata
import urllib.parse

PATH_MAX = 4096
CALL_S = 10   # the call waits for the file manager to start
LINE = re.compile(r"(?::\d+){1,2}$")
FM = "org.freedesktop.FileManager1"


def system():
    if sys.platform == "darwin":
        return "mac"
    return "wsl" if "microsoft" in os.uname().release.lower() else "linux"


def clean(arg):
    """The absolute path asked for, or None: relative, `~someone`, control characters, too long."""
    p = arg.strip() if isinstance(arg, str) else ""
    if p == "~" or p.startswith("~/"):
        p = os.path.expanduser("~") + p[1:]
    if not p.startswith("/") or len(p) > PATH_MAX or any(unicodedata.category(c) in ("Cc", "Cs") for c in p):
        return None
    return "/" + os.path.normpath(p).lstrip("/")


def locate(path):
    """(what is shown, its path): `file`, `folder`, `parent` (the file is gone, its folder is there) or `none`.
    «name:42» and «name:42:7» are the file «name», unless a file with the whole name exists."""
    try:
        if not os.path.lexists(path) and LINE.search(path):
            path = LINE.sub("", path)
        if os.path.isdir(path):
            return "folder", path
        if os.path.lexists(path):
            return "file", path
        parent = os.path.dirname(path)
        return ("parent", parent) if parent != "/" and os.path.isdir(parent) else ("none", None)
    except (OSError, ValueError):
        return "none", None


def bus_env(env):
    """The session bus of the desktop: a relay started by cron or at boot does not have it in its environment."""
    env = dict(env)
    rt = env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    if not env.get("DBUS_SESSION_BUS_ADDRESS") and os.path.exists(os.path.join(rt, "bus")):
        env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={rt}/bus"
    return env


def _call(argv, env):
    """True: done. None: no answer in time, the file manager may still be opening. False: it did not work."""
    try:
        return subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              env=env, timeout=CALL_S).returncode == 0
    except subprocess.TimeoutExpired:
        return None
    except OSError:
        return False


def _start(argv, env):
    try:
        subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, env=env)
        return True
    except OSError:
        return False


def _explorer(folder, path, env):
    exe = shutil.which("explorer.exe", path=env.get("PATH")) or "/mnt/c/Windows/explorer.exe"
    try:
        win = subprocess.run(["wslpath", "-w", path], capture_output=True, text=True, env=env, timeout=CALL_S).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return False
    if not win:
        return False
    if not folder and " " in win:   # Explorer does not read «/select,» inside quotes: the folder, without the selection
        return _explorer(True, os.path.dirname(path), env)
    return _start([exe, win if folder else f"/select,{win}"], env)   # its exit code is 1 also when it works


def reveal(what, path, env):
    """Opens the file manager on `path`. False if nothing could be started."""
    folder, where = what != "file", system()
    if where == "mac":   # a folder with an extension may be an app: selected, never opened
        return bool(_call(["open", "-R", path] if not folder or os.path.splitext(path)[1] else ["open", "-a", "Finder", path], env))
    if where == "wsl":
        return _explorer(folder, path, env)
    env = bus_env(env)
    uri = "file://" + urllib.parse.quote(os.fsencode(path), safe="/")
    done = _call(["gdbus", "call", "--session", "--timeout", str(CALL_S * 3), "--dest", FM, "--object-path", "/org/freedesktop/FileManager1",
                  "--method", f"{FM}.{'ShowFolders' if folder else 'ShowItems'}", f"['{uri}']", ""], env)
    if done is not False:
        return True
    return _start(["xdg-open", path if folder else os.path.dirname(path)], env)


def show(arg, env):
    """(outcome, shown): outcome `bad`, `gone`, `failed`, `folder_only` or `done`; shown as in `locate`."""
    path = clean(arg)
    if path is None:
        return "bad", None
    what, target = locate(path)
    if what == "none":
        return "gone", what
    if not reveal(what, target, env):
        return "failed", None
    return ("folder_only" if what == "parent" else "done"), what
