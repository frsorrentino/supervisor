#!/usr/bin/env python3
"""Un file mandato in chat si apre anche se l'originale non c'e' piu' (31/12/2026, supervisor-copia-file-chat-30-12).

Il maintainer, 30/12 alle 22:04: «Tieni una copia dei file in chat». In sei settimane 293 file su 1.245 erano spariti, quasi tutti
da una cartella temporanea; quella sera un file mandato e, nello stesso messaggio, la sua cartella tolta. Il gancio gira qui come
lo lancia Claude Code: il comando di hooks.json, il JSON su stdin.

CC1 il gancio sta in PreToolUse solo per SendUserFile, prima dell'invio: gli altri strumenti non lo avviano; non dice mai niente ed
    esce 0, anche con un input rotto o un file che non c'e'
CC2 mandato e cancellato subito dopo, il nome con spazi e accenti, il percorso relativo: l'op file lo da' identico byte per byte,
    col suo tipo, a pezzi e dalla web locale; la conversazione ne tiene la dimensione
CC3 finche' l'originale c'e' si apre l'originale, anche se nel frattempo e' cambiato
CC4 lo stesso contenuto due volte: una copia; le copie e le cartelle le legge solo l'utente
CC5 oltre il tetto di spazio esce la piu' vecchia, oltre i giorni la scaduta; un file piu' grande del tetto non entra e non svuota
CC6 una cartella esclusa: nessuna copia, anche da un collegamento; esclusa dopo, la copia non si apre piu' ed esce al primo invio
CC7 mancano tutti e due: il messaggio di sempre
CC8 un percorso che la conversazione non elenca non si apre, copia o no
CC9 i Risultati: la consegna non risulta sostituita, e l'anteprima si fa dalla copia
CC10 un file su un altro PC: si chiede la' la copia, e arriva quella
CC11 chat-files: il conto, rm di uno, clear; spente, nessuna copia
CC12 nessun residuo a meta' nella cartella delle copie; README e details/configuration.md
"""
import json
import os
import shutil
import subprocess
import sys
import time
import importlib.util
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
home = tmp / "home"
proj = home / "ws" / "personali" / "field"
proj.mkdir(parents=True)
secret = home / "ws" / "personali" / "riservata"
secret.mkdir()
(home / ".claude").mkdir()
rd = tmp / "relay"
rd.mkdir()
cfg = tmp / "config.json"
CONF = {"language": "it", "state_dir": str(tmp / "state"), "workspace": {"root": str(home / "ws"), "project_dirs": ["personali"]},
        "accounts": {"p": {"config_dir": str(home / ".claude")}}, "default_account": "p", "relay": {"enabled": False, "dir": str(rd)},
        "chat_files": {"exclude": [str(secret)]}}


def config(**kw):
    CONF["chat_files"].update(kw)
    cfg.write_text(json.dumps(CONF))


config()
for v in ("TMUX", "TMUX_PANE", "CLAUDECODE"):
    os.environ.pop(v, None)
os.environ.update({"CC_SUPERVISOR_CONFIG": str(cfg), "HOME": str(home), "CM_HOME": str(home), "CM_RELAY_NO_PUSH": "1", "CLAUDE_PLUGIN_ROOT": str(T.PLUGIN),
                   "XDG_CACHE_HOME": str(tmp / "cache")})
store = home / ".local/share/cc-supervisor/chat-files"


def load(name, tag):
    sp = importlib.util.spec_from_file_location(f"{name.replace('-', '_')}_{tag}", T.SCRIPTS / f"{name}.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


HOOKS = json.loads((T.PLUGIN / "hooks/hooks.json").read_text())["hooks"]
MINE = [(ev, x.get("matcher"), h["command"]) for ev, xs in HOOKS.items() for x in xs for h in x["hooks"] if "cm-chat-files" in h["command"]]


def send(*files, tool="SendUserFile", raw=None):
    """Il gancio, come lo lancia Claude Code prima dell'invio."""
    data = raw if raw is not None else json.dumps({"hook_event_name": "PreToolUse", "tool_name": tool, "session_id": "S-F", "cwd": str(proj),
                                                   "tool_input": {"files": [str(f) for f in files], "caption": "x"}})
    return subprocess.run(["sh", "-c", MINE[0][2] if MINE else "exit 9"], input=data, capture_output=True, text=True, timeout=60)


def blobs():
    return sorted(p.name for p in (store / "blobs").glob("*"))


# ------------------------------------------------------------------ CC1
T.check("CC1 one hook, PreToolUse, matcher SendUserFile only", [x[:2] for x in MINE] == [("PreToolUse", "SendUserFile")], str(MINE))
bad = [send(raw="{rotto"), send(proj / "mai-esistito.png"), send(raw=json.dumps({"tool_name": "SendUserFile", "tool_input": {"files": [None, 3, ""]}}))]
T.check("CC1 broken input or a file that is not there: exit 0, not a word, nothing kept", all((r.returncode, r.stdout, r.stderr) == (0, "", "") for r in bad) and not blobs(),
        str([(r.returncode, r.stdout, r.stderr[-200:]) for r in bad]))

# ------------------------------------------------------------------ il relay
RL = load("cm-relay", "cc")
K = bytes(range(32))
RL.key = lambda: K
DB = {}
RL.rtdb = lambda method, path, obj=None, query=None, timeout=20: DB.__setitem__(path, obj) if method == "PUT" else None
RL.log = lambda *_a, **_k: None
TR = tmp / "S-F.jsonl"
ROW = {"name": "field", "tmux": "field", "cwd": str(proj), "status": "idle", "session_id": "S-F", "account": "p"}
RL._json_cmd = lambda *a, **k: [ROW] if a and a[0] == "sessions" else None
RL.core.transcript_of = lambda row: str(TR) if row else None
N = [0]


def said(*files):
    """La conversazione vera: una riga con la chiamata a SendUserFile."""
    with open(TR, "a", encoding="utf-8") as f:
        N[0] += 1
        f.write(json.dumps({"type": "assistant", "uuid": f"u{N[0]}", "cwd": str(proj), "timestamp": "2026-12-31T03:00:00.000Z", "message": {"id": f"m{N[0]}", "content": [
            {"type": "tool_use", "id": f"t{N[0]}", "name": "SendUserFile", "input": {"files": [str(x) for x in files], "caption": "Bozza"}}]}}, ensure_ascii=False) + "\n")


def ask(path, **kw):
    N[0] += 1
    cid = f"c{N[0]}"
    got = RL.file_open(dict({"id": cid, "op": "file", "session": "field", "arg": str(path), "parts": True}, **kw), "field", "field", str(path))
    meta = DB.get(f"file/{cid}/meta")
    if kw.get("_local"):
        p = rd / "local" / "file" / f"{cid}.json"
        d = json.loads(p.read_text()) if p.is_file() else {}
        return got, d, Path(d["path"]).read_bytes() if d else b""
    if not meta:
        return got, {}, b""
    m = RL.C.decrypt(meta, K)
    return got, m, b"".join(RL.C.decrypt_raw(DB[f"file/{cid}/parts/{i}"], K) for i in range(m["n"]))


# ------------------------------------------------------------------ CC2
box = proj / "temporanea"
box.mkdir()
shot = box / "Perché così è «più» bello.png"
DATA = b"\x89PNG\r\n" + os.urandom(1_500_000)
shot.write_bytes(DATA)
rel = shot.relative_to(proj)
r = send(rel)
said(rel)
shutil.rmtree(box)
for kw in ({}, {"_local": True}):
    got, m, b = ask(shot, **kw)
    T.check(f"CC2 sent and deleted at once, a name with spaces and accents, {'the local web' if kw else 'the phone'}: byte for byte, with its type",
            r.returncode == 0 and got[0] is True and b == DATA and m.get("mime") == "image/png" and m.get("name") == shot.name, f"{r.stderr[-200:]} {got} {m}")
f2 = [x for e in RL.core.transcript_entries(str(TR), 0) for x in e.get("files") or []]
T.check("CC2 the chat entry keeps the size", [(x["path"], x["size"]) for x in f2] == [(str(shot), len(DATA))], str(f2))

# ------------------------------------------------------------------ CC3
doc = proj / "nota.txt"
doc.write_text("prima")
send(doc)
said(doc)
doc.write_text("dopo, cambiata")
T.check("CC3 while the original is there, the original opens, changed or not", ask(doc)[2] == b"dopo, cambiata")
doc.unlink()
T.check("CC3 gone, the copy of what was sent opens", ask(doc)[2] == b"prima")

# ------------------------------------------------------------------ CC4
n4 = len(blobs())
one, two = proj / "a.bin", proj / "b.bin"
one.write_bytes(b"uguale" * 1000)
two.write_bytes(b"uguale" * 1000)
send(one, two)
send(one)
T.check("CC4 the same content sent three times under two names: one copy", len(blobs()) == n4 + 1, f"{n4} {blobs()}")
modes = {oct(p.stat().st_mode & 0o777) for p in [store, *store.iterdir()]}, {oct(p.stat().st_mode & 0o777) for p in store.glob("*/*")}
T.check("CC4 only the user reads folders and copies", modes == ({"0o700"}, {"0o600"}), str(modes))

# ------------------------------------------------------------------ CC5
CF = load("cm-chat-files", "cc")
MB = 1024 ** 2
subprocess.run([str(T.SCRIPTS / "supervisor"), "chat-files", "clear", "--yes"], capture_output=True, timeout=60)
config(max_gb=2.5 / 1024)
now = time.time()
big = [proj / f"grande-{i}.bin" for i in range(3)]
for i, p in enumerate(big[:2]):
    p.write_bytes(os.urandom(MB))
    send(p)
    ref = CF.ref_of(p)
    ref.write_text(json.dumps(dict(json.loads(ref.read_text()), at=int(now) - 100 + i)))
big[2].write_bytes(os.urandom(MB))
send(big[2])
here = [bool(CF.kept(p)) for p in big]
T.check("CC5 over the space cap the oldest leaves, its bytes too", here == [False, True, True] and len(blobs()) == 2, f"{here} {blobs()}")
huge = proj / "enorme.bin"
huge.write_bytes(os.urandom(3 * MB))
send(huge)
T.check("CC5 a file larger than the cap does not enter and does not push the others out", not CF.kept(huge) and len(blobs()) == 2, str(blobs()))
ref = CF.ref_of(big[1])
ref.write_text(json.dumps(dict(json.loads(ref.read_text()), at=int(now) - 91 * 86400)))
send(big[2])
T.check("CC5 over 90 days a copy leaves", not CF.kept(big[1]) and CF.kept(big[2]) and len(blobs()) == 1, str(blobs()))
config(max_gb=3)

# ------------------------------------------------------------------ CC6
ref_scan = secret / "referto.pdf"
ref_scan.write_bytes(b"%PDF riservato")
link = proj / "collegamento.pdf"
link.symlink_to(ref_scan)
n6 = blobs()
send(ref_scan, link, "../riservata/referto.pdf")
T.check("CC6 an excluded folder: no copy, by its path, by a link, by a relative path", blobs() == n6 and not any("referto" in p.read_text() or "collegamento" in p.read_text() for p in (store / "refs").glob("*")), str(blobs()))
later = proj / "dopo" / "x.txt"
later.parent.mkdir()
later.write_text("esclusa dopo")
send(later)
said(later)
had = bool(CF.kept(later))
later.unlink()
config(exclude=[str(secret), str(later.parent)])
CF2 = load("cm-chat-files", "cc6")
gone = CF2.kept(later)
send(big[2])
T.check("CC6 a folder excluded later: its copy no longer opens, and leaves at the next file sent", had and gone is None and not CF2.ref_of(later).exists() and len(blobs()) == len(n6), f"{had} {gone} {blobs()}")

# ------------------------------------------------------------------ CC7-CC8
lost = proj / "perso.png"
said(lost)
got = ask(lost)[0]
T.check("CC7 neither the original nor a copy: the message of always", got[0] is False and got[1] == RL.M("relay.cmd_file_gone", name="perso.png"), str(got))
quiet = proj / "mai-detto.txt"
quiet.write_text("x")
send(quiet)
quiet.unlink()
got = ask(quiet)[0]
T.check("CC8 a path the conversation does not list does not open, copy or not", bool(CF2.kept(quiet)) and got[0] is False and got[1] == RL.M("relay.cmd_file_not_listed"), str(got))

# ------------------------------------------------------------------ CC9
from PIL import Image  # noqa: E402
pic = proj / "disegno.png"
Image.linear_gradient("L").resize((900, 600)).convert("RGB").save(pic)
send(pic)
size, mtime = pic.stat().st_size, int(pic.stat().st_mtime)
pic.unlink()
RS, TH = load("cm-results", "cc"), load("cm-thumb", "cc")
item = {"id": "abc123", "path": str(pic), "size": size, "mtime": mtime, "host": "local", "kind": "image", "at": int(now)}
T.check("CC9 Results: the delivery is not «replaced» with its copy, it is without", RS._replaced(item) is False and RS._replaced(dict(item, path=str(lost))) is True)
th = TH.thumb(item)
T.check("CC9 the preview is made from the copy", (th or {}).get("kind") == "image" and TH.has_picture(item), str(th)[:200])
page = proj / "pagina.txt"
page.write_text("prima riga\nseconda")
send(page)
page.unlink()
tx = TH.make({"id": "abc124", "path": str(page), "host": "local"})
T.check("CC9 a text too", tx.get("kind") == "text" and "prima riga" in tx.get("text", ""), str(tx))

# ------------------------------------------------------------------ CC10
HO, AD = load("cm-hosts", "cc"), load("cm-adapters", "cc")
win = r"D:\work\field\così.png"
asked = []


class Win(AD.WindowsNative):
    def __init__(self):
        pass

    def ps_json(self, script, timeout=120):
        asked.append(script)
        return {"path": r"C:\Users\u\.local\share\cc-supervisor\chat-files\blobs\ab", "size": 5} if "chat-files" in script else {"size": -1}

    def file_get(self, path, local):
        asked.append(path)
        Path(local).write_bytes(b"copia")


HO.adapter = lambda host: Win()
got = HO.fetch_file("win", win, 1000)
T.check("CC10 on another PC: its copy is asked there with the same name of the path, and it is the one that comes",
        got[0] and Path(got[0]).read_bytes() == b"copia" and got[1] == 5 and CF.ref_of(win).name in asked[1] and asked[-1].endswith("blobs\\ab") and Path(got[0]).name.endswith(".png"), f"{got} {asked[-1]}")
T.check("CC10 the folder looked at there is the default one of here", "/".join(CF.DEFAULT_DIR.split("/")[1:]).replace("/", "\\") in asked[1], asked[1][:300])


# ------------------------------------------------------------------ CC11
def cli(*a):
    return subprocess.run([str(T.SCRIPTS / "supervisor"), "chat-files", *a], capture_output=True, text=True, timeout=60)


same = proj / "gemello.txt"
same.write_text("prima riga\nseconda")
send(same)
n11 = len(blobs())
r1, r2, r3 = cli(), cli("rm", str(page)), cli("rm", str(page))
T.check("CC11 the count; rm of one file keeps the bytes when another path has them, and says it; again: no copy, exit 1",
        r1.returncode == 0 and str(store) in r1.stdout and r2.returncode == 0 and str(same) in r2.stdout and len(blobs()) == n11 and r3.returncode == 1, f"{r1.stdout} {r2.stdout} {r3}")
r4 = cli("rm", str(same))
T.check("CC11 rm of the last one takes the bytes too", r4.returncode == 0 and len(blobs()) == n11 - 1, str(blobs()))
r5, r6 = cli("clear"), cli("clear", "--yes")
T.check("CC11 clear asks for --yes, then nothing is left", r5.returncode == 2 and r6.returncode == 0 and not list(store.glob("*/*")), f"{r5} {r6}")
config(enabled=False)
send(big[2])
T.check("CC11 off: no copy", not blobs())
config(enabled=True)

# ------------------------------------------------------------------ CC12
send(big[2])
(store / "blobs" / "interrotto.1.tmp").write_bytes(b"x")
(store / "refs" / "interrotto.json.1.tmp").write_bytes(b"x")
send(one)
young = (store / "blobs" / "interrotto.1.tmp").exists()
for p in store.glob("*/*.tmp"):
    os.utime(p, (now - 7200, now - 7200))
send(one)
T.check("CC12 what an interrupted hook left goes away after an hour, not before", young and not list(store.glob("*/*.tmp")) and len(blobs()) == 2, str(list(store.glob("*/*"))))
docs = (T.ROOT / "README.md").read_text(encoding="utf-8"), (T.ROOT / "details/configuration.md").read_text(encoding="utf-8")
T.check("CC12 the README says that a deleted file stays in the copy, and how to remove it; the configuration has the keys",
        "supervisor chat-files rm" in docs[0] and all(f"`{k}`" in docs[1] for k in ("days", "max_gb", "exclude")) and "chat-files" in docs[1])
T.rm(str(tmp))
T.finish()
