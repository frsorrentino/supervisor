#!/usr/bin/env python3
"""Un percorso scritto in chat si apre nel gestore di file col file selezionato (31/12/2026, supervisor-apri-percorso-31-12,
contratto 1.197, op show_path). Un `gdbus` e un `xdg-open` finti in PATH scrivono gli argomenti e l'ambiente che ricevono.

SP1 un file con spazi, accenti, apostrofo, virgola, %, #: ShowItems con l'indirizzo file:// che torna a quel percorso; un
    collegamento rotto e' un file che c'e'; ~/ e' la casa
SP2 una cartella: ShowFolders
SP3 un file sparito: si apre la sua cartella e la risposta lo dice; senza nemmeno la cartella non parte niente, e non e' un guasto
SP4 «:42» e «:42:7» in fondo si tolgono, ma non se il file con quel nome esiste
SP5 rifiutati senza eseguire niente: relativo, ~altro/, file://, vuoto, caratteri di controllo, troppo lungo, non un testo
SP6 rifiutato da un dispositivo che non e' del PC o senza uid: la stessa risposta per un file che c'e' e per uno che non c'e'
SP6b dall'API locale (il pannello di Plasma, senza uid) si'; un `_local` scritto da chi manda sul bus no
SP7 senza FileManager1 xdg-open riceve la cartella, mai il file; senza nessuno dei due l'esito e' un errore
SP8 il bus del desktop si trova anche se il relay non ce l'ha nell'ambiente (partito da cron)
SP9 un gestore di file lento: niente seconda finestra
SP10 macOS e WSL: gli argomenti di open e di explorer.exe
SP11 il percorso non e' ne' nel log ne' nel registro
SP12 contratto 1.197 in details/relay.md, e il campione
"""
import importlib.util
import json
import os
import socket
import sys
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
home, rdir, bins, calls, rt = tmp / "home", tmp / "relay", tmp / "bin", tmp / "calls.log", tmp / "rt"
for d in (home / ".claude", rdir, bins, rt, tmp / "state"):
    d.mkdir(parents=True)
PC, PHONE = "NKpcUid0000000000000000000a1", "VqphoneUid00000000000000000b2"
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(tmp / "state"), "default_account": "p", "workspace": {"root": str(tmp)},
                           "accounts": {"p": {"config_dir": str(home / ".claude")}},
                           "relay": {"enabled": False, "dir": str(rdir), "pc_devices": [PC]}, "root": {"socket": str(tmp / "assente.sock")}}))


def fake(name, body="sys.exit(0)"):
    f = bins / name
    f.write_text(f"#!{sys.executable}\nimport json, os, sys, time\n"
                 f"open({str(calls)!r}, 'a').write(json.dumps([{name!r}, sys.argv[1:], os.environ.get('DBUS_SESSION_BUS_ADDRESS')]) + '\\n')\n{body}\n")
    f.chmod(0o755)


fake("gdbus")
fake("xdg-open")
for k in ("TMUX", "TMUX_PANE", "CLAUDECODE", "DBUS_SESSION_BUS_ADDRESS"):
    os.environ.pop(k, None)
os.environ.update({"HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg), "CM_RELAY_NO_PUSH": "1", "CM_PROC_SCAN_PIDS": "",
                   "XDG_RUNTIME_DIR": str(rt), "PATH": str(bins)})
bus = socket.socket(socket.AF_UNIX)
bus.bind(str(rt / "bus"))


def load(name):
    sp = importlib.util.spec_from_file_location(name.replace("-", "_") + "_sp", T.SCRIPTS / f"{name}.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


RL = load("cm-relay")
RL.push_async = lambda *a, **k: None
OBS = []
RL._observe = lambda: type("O", (), {"record_external": staticmethod(lambda *a: OBS.append(a))})
SP = load("cm-showpath")
SP.system = lambda: "linux"
RL._SP.append(SP)


def send(path, uid=PC, wait=0.0):
    calls.unlink(missing_ok=True)
    RL._RATE.clear()   # lo stesso comando ripetuto subito riceverebbe l'esito di prima, senza eseguire
    cmd = {"id": f"c-{time.time_ns()}", "op": "show_path", "session": None, "arg": path, "by": "web", "device": "web"}
    if uid is not None:
        cmd["uid"] = uid
    r = RL.run_cmd(cmd)
    time.sleep(wait)
    return r, [json.loads(x) for x in calls.read_text().splitlines()] if calls.exists() else []


def target(got):
    """(metodo, percorso) della sola chiamata a gdbus: l'indirizzo si rilegge come farebbe il gestore di file."""
    if len(got) != 1 or got[0][0] != "gdbus":
        return None
    a = got[0][1]
    uri = a[-2]
    if not (uri.startswith("['file:///") and uri.endswith("']") and a[-1] == "") or any(c in uri[2:-2] for c in " '\",#[]") or not uri.isascii():
        return ("indirizzo", uri)
    return a[a.index("--method") + 1].rsplit(".", 1)[1], urllib.parse.unquote(uri[2 + len("file://"):-2])


def check(name, fn):
    try:
        ok, info = fn()
    except Exception:   # noqa: BLE001 — sul codice di prima l'op manca: un rosso, non un traceback
        import traceback
        ok, info = False, traceback.format_exc().strip().splitlines()[-1]
    T.check(name, bool(ok), str(info)[:900])


docs = home / "Già pronti"
docs.mkdir()
odd = docs / "l'offerta, 100% #1 [bozza] è.pdf"
odd.write_text("x")
link = docs / "rotto"
link.symlink_to(tmp / "niente")


def sp1():
    r, got = send(str(odd))
    r2, got2 = send("~/Già pronti/" + odd.name)
    r3, got3 = send(str(link))
    want = ("ShowItems", str(odd))
    return (r["ok"] and r["shown"] == "file" and target(got) == want and target(got2) == want
            and r3["ok"] and target(got3) == ("ShowItems", str(link))), (r, got, r2, got2, got3)


check("SP1 a file with spaces, accents, quotes, commas, % and #: ShowItems with an encoded address of exactly that path; ~/ too", sp1)


def sp2():
    r, got = send(str(docs))
    r2, got2 = send(str(docs) + "/")
    return r["ok"] and r["shown"] == "folder" and target(got) == target(got2) == ("ShowFolders", str(docs)), (r, got, got2)


check("SP2 a folder: ShowFolders", sp2)


def sp3():
    r, got = send(str(docs / "sparito.png"))
    r2, got2 = send(str(docs / "via" / "sparito.png"))
    r3, got3 = send("/sparito-dalla-radice")
    return (r["ok"] and r["shown"] == "parent" and r["text"] == "Non c'è più: ho aperto la cartella" and target(got) == ("ShowFolders", str(docs))
            and not r2["ok"] and r2["shown"] == "none" and r2["text"] == "Non c'è più" and not got2
            and not r3["ok"] and not got3 and not OBS), (r, got, r2, got2, r3, got3, OBS)


check("SP3 a file that is gone: its folder opens and the answer says so; without the folder nothing runs, and it is not a fault", sp3)


def sp4():
    f, whole = docs / "nota.py", docs / "verbale:42"
    f.write_text("x")
    whole.write_text("x")
    out = [target(send(str(f) + s)[1]) for s in (":42", ":42:7")] + [target(send(str(whole))[1])]
    return out == [("ShowItems", str(f))] * 2 + [("ShowItems", str(whole))], out


check("SP4 «:42» and «:42:7» at the end are dropped, unless a file with that name exists", sp4)


def sp5():
    bad = ["nota.py", "./nota.py", "../x", "~root/x", f"file://{odd}", "", "  ", "/tmp/a\nb", "/tmp/a\x00b", "/tmp/\x1b[31m", "/" + "a" * 5000,
           "--help", None, 7, ["/tmp"], "/tmp/\ud800"]
    res = [send(b) for b in bad]
    return all(r["ok"] is False and "shown" not in r and not got for r, got in res), [(repr(b)[:30], r, got) for b, (r, got) in zip(bad, res) if r["ok"] or got]


check("SP5 refused without running anything: relative, ~someone/, file://, empty, control characters, too long, not a text", sp5)


def sp6():
    res = [send(p, uid=u) for u in (PHONE, None) for p in (str(odd), "/non/esiste")]
    return len({(r["ok"], r["text"], "shown" in r) for r, _ in res}) == 1 and res[0][0]["ok"] is False and not any(g for _, g in res), res


check("SP6 refused from a device that is not of this PC or without uid: the same answer whether the file exists or not", sp6)


def sp6b():
    calls.unlink(missing_ok=True)
    r = RL.LocalApi().cmd({"op": "show_path", "arg": str(odd), "by": "web"})
    got = [json.loads(x) for x in calls.read_text().splitlines()]
    calls.unlink()
    RL._RATE.clear()
    k, put = os.urandom(32), {}
    RL.key = lambda: k
    RL.rtdb = lambda m, p, body=None, *a, **kw: put.update({p: body}) if m == "PUT" else None
    RL.handle_cmd("dalbus1", RL.C.encrypt({"op": "show_path", "arg": str(odd), "by": "web", "uid": PHONE, "_local": True}, k), [])
    bus_res = RL.C.decrypt(put["result/dalbus1"], k)
    return (r["ok"] and r["shown"] == "file" and target(got) == ("ShowItems", str(odd))
            and bus_res["ok"] is False and "shown" not in bus_res and not calls.exists()), (r, got, bus_res)


check("SP6b from the local API (the Plasma panel, no uid) it works; a `_local` written by who sends on the bus does not count", sp6b)


def sp7():
    fake("gdbus", "sys.exit(1)")
    r, got = send(str(odd), wait=0.5)
    r2, got2 = send(str(docs), wait=0.5)
    (bins / "xdg-open").unlink()
    (bins / "gdbus").unlink()
    r3, _ = send(str(odd))
    fake("gdbus")
    fake("xdg-open")
    x = [g[1] for g in got if g[0] == "xdg-open"], [g[1] for g in got2 if g[0] == "xdg-open"]
    return r["ok"] and r2["ok"] and x == ([[str(docs)]], [[str(docs)]]) and r3["ok"] is False and str(docs) not in r3["text"], (r, got, got2, r3)


check("SP7 without FileManager1 xdg-open gets the folder, never the file; with neither, an error", sp7)


def sp8():
    _, got = send(str(odd))
    os.environ["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/altro"
    _, got2 = send(str(odd))
    del os.environ["DBUS_SESSION_BUS_ADDRESS"]
    return got[0][2] == f"unix:path={rt}/bus" and got2[0][2] == "unix:path=/altro", (got, got2)


check("SP8 the desktop's bus is found when the relay does not have it in its environment; the one it has is kept", sp8)


def sp9():
    fake("gdbus", "time.sleep(20)")
    SP.CALL_S = 1
    r, got = send(str(odd), wait=0.5)
    SP.CALL_S = 10
    fake("gdbus")
    return r["ok"] and [g[0] for g in got] == ["gdbus"], (r, got)


check("SP9 a slow file manager does not open a second window", sp9)


def sp10():
    fake("open")
    fake("explorer.exe", "sys.exit(1)")
    app = home / "Prova.app"
    app.mkdir()
    plain = home / "nota.txt"
    plain.write_text("x")
    (bins / "wslpath").write_text(f"#!{sys.executable}\nimport sys\nprint('W:' + sys.argv[2].replace('/', chr(92)))\n")
    (bins / "wslpath").chmod(0o755)
    out = {}
    for name in ("mac", "wsl"):
        SP.system = lambda n=name: n
        out[name] = [[g[1] for g in send(str(p), wait=0.5)[1]] for p in (odd, docs, app, plain)]
    SP.system = lambda: "linux"
    w = lambda p: "W:" + str(p).replace("/", "\\")   # noqa: E731
    want = {"mac": [[["-R", str(odd)]], [["-a", "Finder", str(docs)]], [["-R", str(app)]], [["-R", str(plain)]]],
            "wsl": [[[w(docs)]], [[w(docs)]], [[w(app)]], [["/select," + w(plain)]]]}
    return out == want, out


check("SP10 macOS: open -R (an app is selected, never started); WSL: explorer.exe /select, or the folder when the path has spaces", sp10)


def sp11():
    RL.log_flush()
    texts = {str(p): p.read_text(errors="replace") for p in tmp.rglob("*") if p.is_file() and not p.is_symlink() and bins not in p.parents and p not in (calls, cfg)}
    logged = [p for p, t in texts.items() if "show_path" in t]
    leaks = [p for p, t in texts.items() if "offerta" in t or "Già pronti" in t or "Gi\\u00e0 pronti" in t]
    return len(logged) >= 2 and not leaks, (logged, leaks)


check("SP11 the log and the ledger have the outcome and never the path", sp11)


def sp12():
    doc = (T.SCRIPTS.parent.parent / "details" / "relay.md").read_text()
    s = json.loads((Path(__file__).parent / "fixtures" / "relay" / "show-path-sample.json").read_text())
    shown = [r.get("shown") for r in s["results"]]
    return ("Contract 1.197" in doc and "`show_path`" in doc and list(RL.PC_OPS) == s["state"]["ops_tail"]
            and shown == ["file", "folder", "parent", "none", None, None]
            and [r["text"] for r in s["results"]] == [RL.M(f"relay.cmd_show_path_{k}") for k in ("done", "done", "folder_only", "gone", "bad", "not_pc")]), s["results"]


check("SP12 contract 1.197 in details/relay.md, and the sample says what the relay answers", sp12)

bus.close()
T.rm(str(tmp))
T.finish()
