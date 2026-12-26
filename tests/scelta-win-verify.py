#!/usr/bin/env python3
"""Una sessione su un altro host apre la scheda di scelta con un blocco nella risposta (26/12/2026, supervisor-scelta-win-26-12).
Registro, copia della trascrizione e file dell'host in una cartella temporanea; il trasporto e il talk sono finti.

SW1 il blocco apre una voce `choice` della sessione «win:grafica» con domanda, opzioni, consigliata e le immagini copiate qui
SW2 una volta sola: il giro dopo, e un giro che rilegge tutto, non ne aprono un'altra; il blocco in un recinto di codice, quello di prima
    che il canale si accendesse e quello scritto dalla persona non contano
SW3 la risposta segna vista la consegna col percorso dell'altro host; torna alla sessione «win:grafica»
SW4 dopo «Nessuna, rifare» il blocco nuovo e' il giro nuovo della stessa scheda, e la nota non nomina la CLI
SW5 un file che manca, una sola opzione, senza consigliata: il motivo torna alla sessione, niente nel registro; l'host che non
    risponde si riprova al giro dopo
SW6 il prefisso dei messaggi dell'app alle sessioni remote dice come; il testo di prima si riconosce ancora; il blocco della
    documentazione si legge
"""
import importlib.util
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
home, ws = tmp / "home", tmp / "ws"
for d in (home / ".claude" / "projects", ws / "grafica", tmp / "relay", tmp / "state", tmp / "run"):
    d.mkdir(parents=True)
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(tmp / "state"), "accounts": {"p": {"config_dir": str(home / ".claude")}}, "default_account": "p",
                           "workspace": {"root": str(ws), "root_session_name": "tst-capo"}, "relay": {"dir": str(tmp / "relay"), "web_app_url": "https://app.example.test"},
                           "hosts": {"win": {"transport": "ssh", "ssh": "win"}}}))
talklog = tmp / "talk.log"
talklog.touch()
fake = tmp / "fake-cm"
fake.write_text(f"#!/bin/sh\nif [ \"$1\" = talk ]; then printf '%s\\0' \"$@\" >> {talklog}; printf '\\n--\\n' >> {talklog}; exit 0; fi\nexec {T.SCRIPTS / 'supervisor'} \"$@\"\n")
fake.chmod(0o755)
ENV = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "TMUX", "TMUX_PANE", "CLAUDE_CONFIG_DIR", "CM_PRIVATE_SESSION", "ANTHROPIC_BASE_URL")}
ENV.update({"CM_TASKS_DB": str(tmp / "t.db"), "CC_SUPERVISOR_CONFIG": str(cfg), "HOME": str(home), "CM_HOME": str(home), "CM_TASK_TALK_BIN": str(fake), "CM_HOSTS_TALK_BIN": str(fake),
            "CM_RELAY_NO_PUSH": "1", "CM_RELAY_CM": str(fake), "TMUX_TMPDIR": str(tmp / "run"), "CM_TMUX_ARGS": "-L scelta-win", "XDG_RUNTIME_DIR": str(tmp / "run"),
            "CM_IMPORTANCE_FILE": str(tmp / "importance.json"), "LANG": "it_IT.UTF-8"})
os.environ.clear()
os.environ.update(ENV)


def load(n):
    sp = importlib.util.spec_from_file_location(n.replace("-", "_") + "_sw", T.SCRIPTS / f"{n}.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


H, TK, RL, RS, CH, CORE = load("cm-hosts"), load("cm-tasks"), load("cm-relay"), load("cm-results"), load("cm-choice"), load("cm-core")
AT = RL._load("cm-attese")
W = "D:\\lavoro\\grafica"
DISK = {f"{W}\\{n}": b"\x89PNG " + n.encode() for n in ("a.png", "b.png", "tutte.png", "c.png")}
DOWN = []


class Host:
    def file_size(self, p):
        if DOWN:
            raise H.ad.HostError("offline", "giu'")
        return len(DISK[p]) if p in DISK else -1

    def file_get(self, p, local):
        Path(local).write_bytes(DISK[p])


H.adapter = lambda name, first_contact=False: Host()
SID = "S-WIN-9"
mirror = H.mirror_path("win", SID)
mirror.parent.mkdir(parents=True)
SESS = [{"entry": {"sessionId": SID, "name": "win-grafica", "cwd": W}}]


def write(text, role="assistant", tool=None):
    now = time.time()
    c = [{"type": "text", "text": text}] + ([tool] if tool else [])
    with open(mirror, "a") as f:
        f.write(json.dumps({"type": role, "uuid": f"u{time.time_ns()}", "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now)) + f".{int(now % 1 * 1000):03d}Z",
                            "cwd": W, "message": {"role": role, "content": c}}, ensure_ascii=False) + "\n")


def told():
    return [(x.split("\0")[1], x.split("\0")[2]) for x in talklog.read_text().split("\n--\n") if x.strip()]


def rows():
    con = TK.connect()
    try:
        return [dict(r) for r in con.execute("SELECT * FROM tasks ORDER BY created_at, rowid")]
    finally:
        con.close()


def choices():
    return [a for a in AT.collect(state={}) if a["kind"] == "choice"]


def tap(op, task, **kw):
    n = len(told())
    r = RL.execute(dict({"op": op, "arg": task, "device": "phone", "by": "telefono", "session": None}, **kw))
    T.wait_until(lambda: len(told()) > n, 15)
    time.sleep(0.3)
    return r, told()[n:]


BLOCK = ("Ho preparato tre icone.\n\n**Scelta per l'utente:** Quale icona per la pillola?\n\n- **A** | tonda, si legge a 16 px | " + W + "\\a.png\n- B | quadrata | `b.png`\n"
         "Consigliata: B | si distingue dalle altre\nFile: " + W + "\\tutte.png\n\nEsito: tre icone pronte\nTipo: aspetta")
write(BLOCK)
H.forward_to_master("win", SESS)   # il primo giro accende il canale
old = rows()
time.sleep(1.1)
write("Il formato è questo:\n```\n" + BLOCK + "\n```\nEsito: spiegato")
write(BLOCK, role="user")
H.forward_to_master("win", SESS)
T.check("SW2 a block from before the channel, one in a code fence and one in a message to the session open nothing", old == [] and rows() == [] and told() == [], str((rows(), told())))

# ------------------------------------------------------------------ SW1, SW2
write("Ecco.", tool={"type": "tool_use", "id": "t-win", "name": "SendUserFile", "input": {"files": [W + "\\a.png", W + "\\b.png"], "caption": "Le icone"}})
write(BLOCK)
H.forward_to_master("win", SESS)
c1 = choices()
it = c1[0] if c1 else {}
names = lambda fs: [Path(f["path"]).name for f in fs or []]  # noqa: E731
T.check("SW1 the block opens a choice of win:grafica: question, options with their line and image, the advised one, the sheet with all of them",
        len(c1) == 1 and it["session"] == "win:grafica" and it["text"] == "Quale icona per la pillola?" and [(o["label"], o.get("recommended") is True) for o in it["options"]] == [("A", False), ("B", True)]
        and it["options"][0]["description"] == "tonda, si legge a 16 px" and [names(o.get("files")) for o in it["options"]] == [["1-a.png"], ["2-b.png"]]
        and "3-tutte.png" in names(it["files"]) and it["advice"]["text"] == "si distingue dalle altre" and told() == [], json.dumps(c1, ensure_ascii=False)[:1200] + str(told()))
T.check("SW1 the images are copies that stay here with the card, the same bytes", bool(it) and all(Path(f["path"]).is_file() for f in it["files"])
        and Path(it["options"][1]["files"][0]["path"]).read_bytes() == DISK[W + "\\b.png"] and rows()[0]["project"] == str(ws / "grafica"), str(it.get("files")))
H.forward_to_master("win", SESS)
fw = tmp / "state" / "hosts" / "forwarded-win.json"
d = json.loads(fw.read_text())
fw.write_text(json.dumps(dict(d, offsets={})))   # il giro rilegge tutta la copia
H.forward_to_master("win", SESS)
T.check("SW2 the rounds after, and one that reads it all again, do not open another", len(rows()) == 1, str(rows()))

# ------------------------------------------------------------------ SW3
idx = {"v": 1, "items": {"r1": {"id": "r1", "sid": SID, "tool_id": "t-win", "session": "win:grafica", "host": "win", "key": "k", "title": "Le icone", "kind": "image", "version": 1,
                                "path": W + "\\a.png", "files": [{"path": W + "\\b.png"}], "at": int(time.time()) - 5, "seen_at": None, "notes": []}}}
RS._write(idx)
tid = it.get("task", "-")
r3, m3 = tap("approve", tid, text="ok", choice="A")
T.check("SW3 the answer goes to win:grafica as the person's words", r3[0] and [n for n, _ in m3] == ["win:grafica"] and CORE._origin_of(m3[0][1]) == ("Scelgo «A». Domanda: Quale icona per la pillola?", "phone"), str((r3, m3)))
T.check("SW3 the delivery with the paths of that host is seen", RS._read()["items"]["r1"].get("seen_by") == "answer", str(RS._read()))

# ------------------------------------------------------------------ SW4
write(BLOCK.replace("per la pillola", "per il menu"))
H.forward_to_master("win", SESS)
c4 = choices()[0]
r4, m4 = tap("approval_redo", c4["task"], text="più tonde")
note = m4[0][1] if m4 else ""
write(BLOCK.replace("per la pillola", "più tonda per il menu").replace("a.png", "c.png"))
H.forward_to_master("win", SESS)
c4b = choices()
T.check("SW4 after «None, redo» the note speaks of the block, not of the CLI, and the next block is the new round of the same card",
        r4[0] and "Scelta per l'utente:" in note and "--di" not in note and len(c4b) == 1 and c4b[0]["task"] == c4["task"] and c4b[0]["card_id"] == c4["card_id"]
        and c4b[0]["text"] == "Quale icona più tonda per il menu?", str((note[-300:], c4b))[:1200])
tap("approval_close", c4["task"])

# ------------------------------------------------------------------ SW5
n, n_told = len(rows()), len(told())
write(BLOCK.replace("b.png", "manca.png"))
write(BLOCK.replace("- B | quadrata | `b.png`\n", ""))
write(BLOCK.replace("Consigliata: B | si distingue dalle altre\n", ""))
H.forward_to_master("win", SESS)
m5 = told()[n_told:]
T.check("SW5 a missing file, one option, no advice: the session gets the reason, nothing in the registry", len(rows()) == n and [x for x, _ in m5] == ["win:grafica"] * 3
        and "manca.png" in m5[0][1] and "almeno due righe" in m5[1][1] and "Consigliata" in m5[2][1], str(m5))
DOWN.append(1)
write(BLOCK.replace("per la pillola", "per la barra"))
H.forward_to_master("win", SESS)
down = (len(rows()) == n, len(told()) == n_told + 3)
DOWN.clear()
H.forward_to_master("win", SESS)
T.check("SW5 the host does not answer: nothing is lost, the next round opens it", down == (True, True) and [c["text"] for c in choices()] == ["Quale icona per la barra?"], str((down, [c["text"] for c in choices()])))

# ------------------------------------------------------------------ SW6
for lang, mark, rec in (("it", "Scelta per l'utente:", "Consigliata:"), ("en", "Choice for the user:", "Recommended:")):
    m = json.loads((T.PLUGIN / "messages" / f"{lang}.json").read_text(encoding="utf-8"))
    wrap = lambda k: m["relay.prompt_prefix_phone"].replace(m["relay.prompt_handoff"], m[k]) + " ciao"  # noqa: E731
    T.check(f"SW6 ({lang}) the app's message to a remote session says how, and both this text and the one before are taken off",
            mark in m["relay.prompt_handoff_remote"] and rec in m["relay.prompt_handoff_remote"] and mark not in m["relay.prompt_handoff_remote_ok"]
            and CORE._origin_of(wrap("relay.prompt_handoff_remote")) == ("ciao", "phone") and CORE._origin_of(wrap("relay.prompt_handoff_remote_ok")) == ("ciao", "phone"), wrap("relay.prompt_handoff_remote")[:300])
doc = (T.ROOT / "details" / "relay.md").read_text(encoding="utf-8")
b = CH.blocks(doc)
T.check("SW6 the example of details/relay.md is read as it is written", len(b) == 1 and [o[0] for o in b[0][1]["options"]] == ["A", "B"] and b[0][1]["pick"] == "B" and b[0][1]["files"] == ["D:\\lavoro\\tutte.png"], str(b))

T.rm(tmp)
T.finish()
