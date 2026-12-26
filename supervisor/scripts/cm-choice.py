#!/usr/bin/env python3
"""supervisor scelta — una sessione, anche senza un compito, chiede alla persona di scegliere (26/12/2026,
supervisor-scelta-con-immagini-26-12).

  supervisor scelta "<domanda>" --option "A|pro e contro|a.png" --option "B|pro e contro|b.png"
                    --consigliata N --consiglio "perche', in una riga" [--files tutte.png] [--desc "…"] [--di ID]
                                 apre la scheda di scelta: la domanda, da 2 a 4 opzioni (etichetta di 1-24 caratteri, la riga
                                 e i file sono facoltativi), la consigliata e le immagini. --files: le immagini di tutte le
                                 opzioni insieme (un foglio con A, B e C). --di ID: un giro nuovo della stessa scheda, dopo
                                 «Nessuna, rifare»; la stessa domanda ancora aperta si sostituisce da sola
  supervisor scelta --ritira [ID]   non serve piu': chiude la scelta aperta di questa sessione

Il 25 e il 26/12 una sessione ha mandato un'immagine con «scegli A o B»: nell'app l'immagine c'era due volte, col solo
tasto «Visto», e i tasti della scelta non esistevano. `task wait-ok --option` vuole l'id di un compito e quella sessione
non ne aveva; `needs-you` non ha opzioni.

La scheda e' quella di `task wait-ok` (kind choice in `attese`), nella stessa forma: app, orologio e chat la conoscono gia'.
Sotto c'e' un compito minimo del registro (type scelta-rapida) che nasce e finisce con lei: la risposta lo chiude, non passa
mai per «approvato» (una scelta fra due icone non apre un push) e non conta fra i lavori fatti. La risposta dall'app arriva
alla sessione come un messaggio della persona; quella scritta in chat si registra con `task ok`, come per ogni scheda.
Da una sessione su un altro host (win), dove questa CLI non c'e' (26/12/2026, supervisor-scelta-win-26-12): la sessione scrive
nella risposta un blocco, il giro degli host lo legge entro un paio di minuti, copia qui i file e apre la stessa scheda:

  Scelta per l'utente: <domanda>
  - A | pro e contro | D:\\cartella\\a.png
  - B | pro e contro | D:\\cartella\\b.png
  Consigliata: B | perche', in una riga
  File: D:\\cartella\\tutte.png          (facoltativa: le immagini di tutte le opzioni insieme)

Chi ha un compito nel registro usa `task wait-ok ID … --option`: la scelta resta legata al lavoro.
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WHAT_MAX = 300
STALE_S = 86400   # un giro scartato («Nessuna, rifare») e mai rifatto si annulla dopo un giorno, alla scelta dopo


def _load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


TK = _load("cm-tasks")
M = TK.M


def contract(tid, question, name, project):
    """Il contratto minimo: lo stesso schema degli altri compiti, col controllo che dice se la persona ha scelto."""
    return {"schema_version": 1, "task": {
        "id": tid, "title": question[:200], "type": TK.QUICK_TYPE, "plan": None,
        "where": {"project": project, "session": name, "host": "local", "account": None},
        "check": {"cmd": f"supervisor task show {tid} --json | grep -q '\"choice\": \"'", "cwd": None, "timeout_s": 30},
        "perimeter": [], "lane": "open", "depends_on": [], "route": "session", "hold": False, "attempts_max": 1,
        "data_class": "internal", "requested_by": name}}


def mine(con, name):
    """Le scelte rapide aperte di questa sessione, dalla piu' recente."""
    rows = con.execute("SELECT * FROM tasks WHERE session=? AND state IN (%s) ORDER BY created_at DESC, rowid DESC" % ",".join("?" * len(TK.OPEN_STATES)),
                       (name, *TK.OPEN_STATES)).fetchall()
    return [r for r in rows if TK.is_quick(r)]


def new_id(con, name):
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", name)[:40]
    base = f"scelta-{safe}-{time.strftime('%d-%m-%H%M%S')}"
    tid, n = base, 2
    while con.execute("SELECT 1 FROM tasks WHERE id=?", (tid,)).fetchone():
        tid, n = f"{base}-{n}", n + 1
    return tid


def drop(con, tid):
    con.execute("DELETE FROM tasks WHERE id=?", (tid,))
    con.commit()


def ask(con, name, project, question, passed, same=None):
    """Apre la scheda (o un giro nuovo di `same`). (id, id della scheda) o esce col motivo, senza lasciare niente nel registro."""
    rows = mine(con, name)
    if same:
        if same not in [r["id"] for r in rows]:
            sys.exit(M("choice.not_mine", task=same))
        tid = same
    else:
        tid = next((r["id"] for r in rows if (TK.open_card(con, r["id"]) or {"what": None})["what"] == question), None)
    born = tid is None
    if born:
        tid = new_id(con, name)
        _, errs = TK.add(con, contract(tid, question, name, project))
        if errs:
            sys.exit("supervisor scelta: " + "; ".join(errs))
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            TK.main(["wait-ok", tid, "--what", question, *passed])   # un punto solo per le regole di opzioni, consiglio e file
    except SystemExit as e:
        if born:
            drop(con, tid)
        sys.exit(re.sub(r"\btask wait-ok\b", "supervisor scelta", str(e.code or "")))
    for r in rows:
        if r["id"] != tid and r["state"] != "awaiting_ok" and TK.now() - int(r["updated_at"] or 0) > STALE_S:
            TK.set_state(con, r["id"], "cancelled")
    con.commit()
    return tid, (TK.card_of(con, tid) or {}).get("card_id")


def withdraw(con, name, tid=None):
    rows = [r for r in mine(con, name) if tid in (None, r["id"])]
    if not rows:
        print(M("choice.none"), file=sys.stderr)
        return 1
    if tid is None and len(rows) > 1:
        print(M("choice.which", ids=", ".join(r["id"] for r in rows)), file=sys.stderr)
        return 2
    if rows[0]["state"] == "awaiting_ok":
        TK.withdraw(con, rows[0]["id"], name, tell=False)
    else:
        TK.set_state(con, rows[0]["id"], "cancelled")
        con.commit()
    print(M("choice.withdrawn", task=rows[0]["id"]))
    return 0


# ------------------------------------------------------------------ da una sessione su un altro host
BLOCK_MARK = re.compile(r"^\W{0,4}(?:Scelta per l['’]utente|Choice for the user)\W{0,4}:\W{0,3}\s*(?P<q>[^\s<].*)$", re.I)
BLOCK_OPT = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+(?P<o>.+)$")
BLOCK_REC = re.compile(r"^\W{0,4}(?:Consigliata|Recommended)\W{0,4}:\W{0,3}\s*(?P<pick>[^|]+?)\s*\|\s*(?P<why>.+)$", re.I)
BLOCK_FILES = re.compile(r"^\W{0,4}(?:File|Files)\W{0,4}:\W{0,3}\s*(?P<f>.+)$", re.I)
HOST_FILE_MAX = 20 * 1024 * 1024


def _paths(raw):
    return [p for p in (x.strip().strip("`\"'") for x in str(raw or "").split(",")) if p]


def blocks(text):
    """I blocchi «Scelta per l'utente:» di un testo, fuori dai recinti di codice (li' e' un esempio):
    [(riga, {question, options: [(etichetta, riga, [file])], pick, why, files})]. Un blocco finisce alla prima riga che non
    e' sua; le righe vuote non lo chiudono."""
    out, cur, fence = [], None, False
    for j, line in enumerate(str(text or "").splitlines()):
        if line.lstrip().startswith("```"):
            fence, cur = not fence, None
            continue
        if fence or not line.strip():
            continue
        m = BLOCK_MARK.match(line)
        if m:
            cur = {"question": " ".join(m["q"].strip("*_ ").split()), "options": [], "pick": None, "why": None, "files": []}
            out.append((j, cur))
            continue
        if cur is None:
            continue
        rec, fl, opt = BLOCK_REC.match(line), BLOCK_FILES.match(line), BLOCK_OPT.match(line)
        if rec:
            cur["pick"], cur["why"] = rec["pick"].strip("*_ «»"), rec["why"].strip()
        elif fl:
            cur["files"] += _paths(fl["f"])
        elif opt:
            p = [x.strip() for x in opt["o"].split("|", 2)] + ["", ""]
            cur["options"].append((p[0].strip("*_` "), p[1], _paths(p[2])))
        else:
            cur = None
    return out


def _cards_dir():
    cm_, cfg = TK._cfg()
    return Path(cm_.expand(cfg["state_dir"])) / "hosts" / "cards"


def _fetch(H, host, cwd, key, paths):
    """{percorso di la': copia di qui}. Le copie restano quanto la scheda in archivio, con sources.json che dice da dove
    vengono: la consegna in Risultati ha il percorso di la' (cm-results.seen_paths). Un file che manca: SystemExit."""
    base = _cards_dir()
    for old in base.iterdir() if base.is_dir() else []:
        if time.time() - old.stat().st_mtime > TK.ARCHIVE_DAYS * 86400:
            shutil.rmtree(old, ignore_errors=True)
    d, got = base / hashlib.sha1(key.encode()).hexdigest()[:12], {}
    sources = {}
    for p in dict.fromkeys(paths):
        full = p if re.match(r"^([A-Za-z]:[\\/]|[\\/~])", p) else f"{cwd}\\{p}" if "\\" in cwd else f"{cwd}/{p}"
        copy, size = H.fetch_file(host, full, HOST_FILE_MAX)
        if copy is None:
            raise SystemExit(M("choice.host_file", path=p, why=M("choice.host_big" if size > 0 else "choice.host_missing")))
        d.mkdir(parents=True, exist_ok=True)
        got[p] = str(d / f"{len(got) + 1}-{str(Path(copy).name).split('-', 1)[-1]}")
        shutil.copyfile(copy, got[p])
        os.chmod(got[p], 0o600)
        sources[os.path.realpath(got[p])] = full
    if sources:
        (d / "sources.json").write_text(json.dumps(sources, ensure_ascii=False), encoding="utf-8")
    return got


def _local_project(cwd):
    """La cartella di qui con lo stesso nome di quella di la', altrimenti la radice: serve solo a dire di che progetto e'."""
    cm_, cfg = TK._cfg()
    root, name = Path(cm_.expand(cfg["workspace"]["root"])), re.split(r"[\\/]", str(cwd or "").rstrip("\\/"))[-1]
    hits = [p for p in [root / name, *sorted(root.glob(f"*/{name}"))] if name and p.is_dir()] if re.fullmatch(r"[\w. -]+", name) else []
    return str(hits[0] if hits else root)


def open_block(H, host, name, cwd, key, b):
    """Apre la scheda di un blocco. Dopo «Nessuna, rifare» il blocco nuovo della sessione e' il giro nuovo della stessa scheda."""
    if len(b["options"]) < 2 or not b["why"]:
        raise SystemExit(M("choice.host_shape"))
    if len(b["question"]) > WHAT_MAX:
        raise SystemExit(M("choice.too_long", max=WHAT_MAX, n=len(b["question"])))
    got = _fetch(H, host, cwd, key, [p for o in b["options"] for p in o[2]] + b["files"])
    passed = [x for label, line, fs in b["options"] for x in ("--option", f"{label}|{line}|{','.join(got[p] for p in fs)}")]
    passed += ["--files", ",".join(got[p] for p in b["files"])] if b["files"] else []
    con = TK.connect()
    try:
        redo = next((r["id"] for r in mine(con, name) if r["state"] == "assigned"), None)
        return ask(con, name, _local_project(cwd), b["question"], [*passed, "--consigliata", b["pick"], "--consiglio", b["why"]], redo)[0]
    finally:
        con.close()


def from_host(H, host, name, cwd, path, offset, since, sent):
    """I blocchi scritti dalla sessione `name` («win:x») dopo `since`, dal byte `offset` della copia della sua trascrizione, ognuno
    una volta (`sent`). Un blocco sbagliato torna alla sessione col motivo. False se l'host non risponde: si riprova."""
    with open(path, "rb") as f:
        f.seek(offset)
        buf = f.read()
    opened = False
    for raw in buf[:buf.rfind(b"\n") + 1].splitlines():
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        content = (d.get("message") or {}).get("content")
        if d.get("type") != "assistant" or d.get("isSidechain") or H._epoch(d.get("timestamp")) < since or not isinstance(content, list):
            continue
        for i, part in enumerate(content):
            for j, b in blocks(part.get("text")) if isinstance(part, dict) and part.get("type") == "text" else []:
                key = f"scelta:{d.get('uuid') or ''}:{i}:{j}"
                if key in sent:
                    continue
                try:
                    open_block(H, host, name, cwd, key, b)
                    opened = True
                except SystemExit as e:
                    if H._talk(name, M("choice.host_refused", question=b["question"][:120], why=str(e.code))) not in (0, 5):
                        return False
                except H.ad.HostError:
                    return False
                sent.append(key)
    if opened:
        _load("cm-needsyou").wake_relay()
    return True


def main(argv):
    args = list(argv)
    off = next((x for x in ("--ritira", "--withdraw") if x in args), None)
    if off:
        args.remove(off)
    same = None if off else TK._opt(args, "--di") if "--di" in args else TK._opt(args, "--card")
    passed, n_opts, i = [], 0, 0
    question = []
    while i < len(args):
        a = args[i]
        if a in ("--option", "--files", "--desc", "--consiglio", "--advice", "--consigliata", "--recommended") and not off:
            if i + 1 >= len(args):
                sys.exit(f"supervisor scelta: {a} needs a value")
            passed += [a, args[i + 1]]
            n_opts += a == "--option"
            i += 2
            continue
        if a.startswith("--"):
            sys.exit(M("choice.unknown", opt=a) + "\n" + M("choice.usage"))
        question.append(a)
        i += 1
    if off and len(question) > 1:
        sys.exit(M("choice.usage"))
    text = " ".join(" ".join(question).split())
    if not off and (not text or n_opts < 2):
        sys.exit(M("choice.usage"))
    if not off and len(text) > WHAT_MAX:
        sys.exit(M("choice.too_long", max=WHAT_MAX, n=len(text)))
    name = TK._caller_session()
    if not name:
        print(M("choice.no_session"), file=sys.stderr)
        return 3
    NY = _load("cm-needsyou")
    con = TK.connect()
    try:
        if off:
            rc = withdraw(con, name, question[0] if question else None)
            NY.wake_relay()
            return rc
        row = NY.own_row() or {}
        # una sessione privata: il registro lo legge anche la master (un modello cloud), la domanda non ci va
        if NY.cm.session_private() or str(row.get("session_id") or "-") in NY.cm.private_sessions(NY.CFG)["ids"]:
            print(M("choice.private"), file=sys.stderr)
            return 3
        tid, card = ask(con, name, str(row.get("cwd") or os.getcwd()), text, passed, same)
    finally:
        con.close()
    NY.wake_relay()
    print(M("choice.opened", task=tid, card=card or "-", link=_load("cm-attese").link(card) or "-"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
