#!/usr/bin/env python3
"""Gli scambi fra sessioni per la vista «Handoff» dell'app (contratto 1.179, 16/12/2026, chiesto da supervisor-app).

Fonte: la casella di supervisor (<state_dir>/inbox/<nome>/<id>.json), che tiene i record 7 giorni. Uno scambio e' un
record con origine «session» (un `talk`) o «peer» (un messaggio SendMessage ricevuto, scritto dall'hook dalla 1.179),
mai i messaggi del telefono ne' quelli automatici di supervisor: sender_kind «system», oppure, per i record scritti
prima della 1.179, firmati col nome di ripiego (talk.from_name), da «pin» o «supervisor offload», o le copie dei
needs-you alla master (consegnate «silent»). L'esito e' il primo stop della destinataria dopo la
consegna, dal registro (ledger.jsonl): per session_id quando il record lo porta (to_sid), altrimenti per cartella.

  items(nome)   gli scambi di una sessione (mandati e ricevuti), dal piu' recente, al massimo 30, ultimi 7 giorni
  counts()      {nome: quanti scambi} nella stessa finestra, per sessions[].handoffs_n
  op(nome)      la risposta dell'op handoffs: {at, session, items}

Uso: cm-handoffs.py NOME [--json]
"""
import importlib.util
import json
import os
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("cm_config", HERE / "cm-config.py")
cm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cm)
CFG = cm.load(warn=False)
WINDOW_S = 7 * 86400
MAX_ITEMS = 30
TEXT_MAX = 300
FILES_MAX = 5
ORIGINS = ("session", "peer")
# un percorso assoluto o da ~ con almeno due parti («/state.ops» del contratto no), fino a uno spazio o a una virgoletta
PATH_RE = re.compile(r"(?:(?<=^)|(?<=[\s«\"'(`\[]))((?:~/|/)[^\s«»\"'`()<>\[\],;]+)")
_S = None


def _state():
    global _S
    if _S is None:
        spec = importlib.util.spec_from_file_location("cm_relay_state", HERE / "cm-relay-state.py")
        _S = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_S)
    return _S


def fallback_name():
    return str((CFG.get("talk") or {}).get("from_name") or "supervisor")


# i mittenti automatici dei record scritti prima della 1.179 (cm-pin, cm-offload); le copie dei needs-you alla master
# sono consegnate «silent»
LEGACY_SYSTEM_SENDERS = ("pin", "supervisor offload")


def records(now=None):
    """I record della casella che sono scambi fra sessioni, nella finestra."""
    now = time.time() if now is None else now
    base = Path(cm.expand(CFG["state_dir"])) / "inbox"
    fb = fallback_name()
    out = []
    try:
        boxes = [d for d in base.iterdir() if d.is_dir()]
    except OSError:
        return out
    for d in boxes:
        for f in d.glob("*.json"):
            try:
                if f.stat().st_mtime < now - WINDOW_S - 86400:
                    continue
                r = json.loads(f.read_text())
            except (OSError, ValueError):
                continue
            if not isinstance(r, dict) or r.get("origin") not in ORIGINS or not r.get("from") or not r.get("to"):
                continue
            if float(r.get("created") or 0) < now - WINDOW_S or float(r.get("created") or 0) > now + 60:
                continue
            kind = r.get("sender_kind")
            if kind == "system" or (not kind and r.get("origin") == "session"
                                    and (r.get("from") in (fb,) + LEGACY_SYSTEM_SENDERS or r.get("via") == "silent")):
                continue
            out.append(r)
    return out


def files_of(text):
    out, seen = [], set()
    for m in PATH_RE.finditer(str(text or "")):
        path = m.group(1).rstrip(".:!?")
        parts = [x for x in path.split("/") if x and x != "~"]
        if len(parts) < 2 or path in seen:
            continue
        seen.add(path)
        out.append({"name": parts[-1], "path": path})
        if len(out) >= FILES_MAX:
            break
    return out


def stops_of(ledger, since):
    """[(epoch, session_id, cwd, riga)] degli stop dal momento `since`, in ordine di tempo."""
    S = _state()
    out = []
    for r in ledger or ():
        if r.get("event") != "stop":
            continue
        t = S.epoch(r.get("ts"))
        if t and t >= since:
            out.append((t, str(r.get("session_id") or ""), os.path.realpath(r["cwd"]) if r.get("cwd") else "", r))
    return sorted(out, key=lambda x: x[0])


def outcome_of(rec, stops):
    """{line, type, at} del primo stop della destinataria dopo la consegna, o None."""
    if rec.get("status") != "delivered":
        return None
    t0 = float(rec.get("delivered_at") or rec.get("created") or 0)
    sid, cwd = str(rec.get("to_sid") or ""), os.path.realpath(rec["to_cwd"]) if rec.get("to_cwd") else ""
    if not sid and not cwd:
        return None
    for t, s, c, r in stops:
        if t < t0 or (s != sid if sid else c != cwd):
            continue
        f = _state().turn_fields(r.get("tail") or r.get("last") or "", esito=str(r.get("esito") or ""))
        return {"line": f.get("esito"), "type": f.get("tipo"), "at": int(t)}
    return None


def item(rec, stops, prefixes=()):
    S = _state()
    return {"id": rec.get("id"), "from": S.short_name(rec["from"], prefixes), "to": S.short_name(rec["to"], prefixes),
            "at": int(float(rec.get("created") or 0)), "via": "send" if rec.get("origin") == "peer" else "talk",
            "status": rec.get("status") if rec.get("status") in ("delivered", "pending", "expired", "cancelled") else "pending",
            "text": S.one_line(rec.get("text") or "")[:TEXT_MAX], "files": files_of(rec.get("text")),
            "outcome": outcome_of(rec, stops)}


def items(name, now=None, ledger=None, prefixes=(), recs=None):
    now = time.time() if now is None else now
    mine = [r for r in (records(now) if recs is None else recs) if name in (r.get("from"), r.get("to"))]
    mine = sorted(mine, key=lambda r: -float(r.get("created") or 0))[:MAX_ITEMS]
    if not mine:
        return []
    if ledger is None:
        ledger = _core().ledger_rows()
    stops = stops_of(ledger, min(float(r.get("created") or 0) for r in mine))
    return [item(r, stops, prefixes) for r in mine]


def counts(now=None, recs=None):
    out = {}
    for r in (records(now) if recs is None else recs):
        for n in {r.get("from"), r.get("to")}:
            out[n] = out.get(n, 0) + 1
    return out


def op(name, now=None, ledger=None, prefixes=()):
    now = time.time() if now is None else now
    return {"at": int(now), "session": _state().short_name(name, prefixes), "items": items(name, now, ledger, prefixes)}


def _core():
    spec = importlib.util.spec_from_file_location("cm_core", HERE / "cm-core.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    res = op(argv[0])
    print(json.dumps(res, ensure_ascii=False, indent=1 if "--json" not in argv else None))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
