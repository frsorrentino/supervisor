#!/usr/bin/env python3
"""Le domande dei server MCP sul telefono (24/10/2026, contratto 1.83; proposta docs/ricerche del 24/10, sezione 1).

Un server MCP che chiede un dato a meta' di uno strumento (elicitation) fa partire l'hook `Elicitation` di Claude Code;
cm-hook.py lo passa qui. Senza telefono accoppiato, con la funzione spenta (`hooks.elicitation.enabled`) o con una
domanda che il telefono non sa mostrare, l'hook non stampa niente e la domanda compare nel terminale, come prima.
Altrimenti:

- la domanda va in <state_dir>/elicit/<id>.json, il relay la pubblica in /state.elicitations e manda l'avviso;
- i campi vengono dallo schema: un `enum` (o `oneOf` con `const`) diventa un tasto per valore, un booleano Si'/No,
  testo e numeri un campo da scrivere; un tipo che non conosciamo → la domanda resta al terminale;
- l'hook aspetta <id>.answer.json fino a `hooks.elicitation.wait_s` (120 s); la risposta la scrive solo il relay,
  dall'op `elicit` di un dispositivo accoppiato (origine «relay»), dopo averla controllata contro i campi;
- senza risposta in tempo l'hook non stampa niente e la domanda compare nel terminale. Mai una risposta da soli: nessuna
  regola permanente, nessun default riempito qui.

01/01/2027 (supervisor-domanda-mcp-resta-01-01, contratto 1.200): nel terminale il dialogo resta aperto anche per ore, e
copre i permessi che arrivano dopo. Quindi la domanda non si toglie piu' allo scadere dell'attesa: passa a `where` =
«terminal» e resta in /state finche' il dialogo c'e'. Da li' la risposta del telefono non puo' piu' passare dall'hook: il
relay compila il modulo sullo schermo della sessione (`fill`), rileggendo ogni campo prima di confermare. La scheda va via
con la risposta (ElicitationResult), con la fine della sessione, o quando sullo schermo e' tornata la casella del prompt
(`settle`: un server che annulla non fa partire nessun hook). Senza tmux non c'e' uno schermo: la domanda si toglie come prima.

Modo URL (un login nel browser): la scheda mostra il link; l'hook non aspetta e lascia il dialogo.
"""
import json
import os
import re
import secrets
import sys
import time
from pathlib import Path

WAIT_S = 120
WAIT_MAX_S = 140
TERMINAL_MAX_S = 24 * 3600   # una domanda rimasta nel terminale: oltre, la scheda va via comunque
HANDOVER_S = 10   # allo scadere dell'attesa l'hook passa la domanda al terminale: in quel momento non e' scaduta
ANSWERED_S = 60   # una risposta scritta dal relay aspetta ElicitationResult, che toglie quella e non un'altra
SETTLE_GRACE_S = 5   # il dialogo si disegna un attimo dopo la fine dell'hook
POLL_S = 0.5
MAX_FIELDS = 8
MAX_OPTIONS = 12
TEXT_MAX = 2000
ACTIONS = ("accept", "decline", "cancel")
FORMATS = ("email", "uri", "date", "date-time")


def _short(x, n):
    return " ".join(str(x or "").split())[:n]


def field_of(key, prop, required):
    """Un campo del contratto da una proprieta' dello schema, None se il telefono non sa mostrarla."""
    if not isinstance(prop, dict):
        return None
    f = {"key": str(key)[:64], "title": _short(prop.get("title") or key, 80), "required": bool(required)}
    if prop.get("description"):
        f["description"] = _short(prop["description"], 300)
    t = prop.get("type")
    opts = None
    if isinstance(prop.get("oneOf"), list):   # enum con titoli: [{const, title}]
        if not all(isinstance(o, dict) and isinstance(o.get("const"), str) for o in prop["oneOf"]):
            return None
        opts = [{"value": o["const"], "label": _short(o.get("title") or o["const"], 40)} for o in prop["oneOf"]]
    elif isinstance(prop.get("enum"), list):
        vals = prop["enum"]
        if not all(isinstance(v, str) for v in vals):
            return None
        names = prop.get("enumNames") if isinstance(prop.get("enumNames"), list) and len(prop["enumNames"]) == len(vals) else vals
        opts = [{"value": v, "label": _short(n, 40)} for v, n in zip(vals, names)]
    if opts is not None:
        if not 1 <= len(opts) <= MAX_OPTIONS or (t not in (None, "string")):
            return None
        f["kind"], f["options"] = "choice", opts
        if isinstance(prop.get("default"), str) and any(o["value"] == prop["default"] for o in opts):
            f["default"] = prop["default"]
        return f
    if t == "boolean":
        f["kind"] = "boolean"
        if isinstance(prop.get("default"), bool):
            f["default"] = prop["default"]
        return f
    if t in ("number", "integer"):
        f["kind"] = t
        for src, dst in (("minimum", "min"), ("maximum", "max")):
            v = prop.get(src)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                f[dst] = v
        d = prop.get("default")
        if isinstance(d, (int, float)) and not isinstance(d, bool):
            f["default"] = d
        return f
    if t == "string":
        f["kind"] = "text"
        for src, dst in (("minLength", "min_length"), ("maxLength", "max_length")):
            v = prop.get(src)
            if isinstance(v, int) and not isinstance(v, bool) and v >= 0:
                f[dst] = v
        if prop.get("format") in FORMATS:
            f["format"] = prop["format"]
        if isinstance(prop.get("default"), str):
            f["default"] = prop["default"][:TEXT_MAX]
        return f
    return None


def fields_of(schema):
    """I campi del contratto dallo schema `requested_schema`; None se anche un solo campo non si puo' mostrare
    (la domanda resta tutta al terminale: mai una risposta a meta')."""
    if not isinstance(schema, dict) or schema.get("type", "object") != "object":
        return None
    props = schema.get("properties") or {}
    if not isinstance(props, dict) or not props or len(props) > MAX_FIELDS:
        return None
    req = set(schema.get("required") or []) if isinstance(schema.get("required"), list) else set()
    out = []
    for k, p in props.items():
        f = field_of(k, p, k in req)
        if f is None:
            return None
        out.append(f)
    return out


def check_content(fields, content):
    """(contenuto pulito, None) o (None, (chiave del messaggio, argomenti)): i valori del telefono contro i campi."""
    if not isinstance(content, dict):
        content = {}
    known = {f["key"] for f in fields}
    extra = sorted(k for k in content if k not in known)
    if extra:
        return None, ("elicit_unknown_field", {"key": extra[0]})
    out = {}
    for f in fields:
        k, v = f["key"], content.get(f["key"])
        if v is None or v == "":
            if f["required"]:
                return None, ("elicit_required", {"key": k})
            continue
        kind = f["kind"]
        if kind == "choice":
            vals = [o["value"] for o in f["options"]]
            if v not in vals:
                return None, ("elicit_bad_choice", {"key": k, "options": ", ".join(o["label"] for o in f["options"])})
        elif kind == "boolean":
            if not isinstance(v, bool):
                return None, ("elicit_bad_boolean", {"key": k})
        elif kind in ("number", "integer"):
            try:
                n = float(v) if not isinstance(v, bool) else None
            except (TypeError, ValueError):
                n = None
            if n is None or n != n or n in (float("inf"), float("-inf")):
                return None, ("elicit_bad_number", {"key": k})
            if kind == "integer":
                if n != int(n):
                    return None, ("elicit_bad_integer", {"key": k})
                n = int(n)
            elif n == int(n) and isinstance(v, int):
                n = int(n)
            if ("min" in f and n < f["min"]) or ("max" in f and n > f["max"]):
                return None, ("elicit_out_of_range", {"key": k, "min": f.get("min", "-"), "max": f.get("max", "-")})
            v = n
        else:
            if not isinstance(v, str):
                return None, ("elicit_bad_text", {"key": k})
            v = v[:TEXT_MAX]
            if len(v) < f.get("min_length", 0) or len(v) > f.get("max_length", TEXT_MAX):
                return None, ("elicit_bad_length", {"key": k, "min": f.get("min_length", 0), "max": f.get("max_length", TEXT_MAX)})
        out[k] = v
    return out, None


def _dir(state_dir):
    return Path(state_dir) / "elicit"


def _write(path, obj):
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False))
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def _read(path):
    try:
        d = json.loads(path.read_text())
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def paired(relay_cfg):
    """Il telefono c'e': relay acceso e almeno un dispositivo in devices.json."""
    if not (relay_cfg or {}).get("enabled"):
        return False
    d = Path(os.path.expanduser(str(relay_cfg.get("dir") or "~/.cc-supervisor/relay")))
    devs = _read(d / "devices.json")
    return bool(devs)


def to_terminal(path, r, now):
    """La domanda passa al terminale e resta nello stato. Solo se il file c'e' ancora: puo' averla chiusa la fine della sessione."""
    if not path.exists():
        return
    r.update(where="terminal", terminal_at=round(now, 3), expires_at=int(r["asked_at"] + TERMINAL_MAX_S))
    _write(path, r)


def request_of(p, session, now, wait_s):
    """La domanda per /state, o None se resta al terminale (schema che il telefono non sa mostrare, modo ignoto)."""
    mode = p.get("mode") or "form"
    r = {"id": "e-" + secrets.token_hex(6), "session": session, "session_id": str(p.get("session_id") or ""),
         "server": _short(p.get("mcp_server_name") or "?", 80), "message": str(p.get("message") or "")[:1000],
         "mode": mode, "asked_at": int(now), "expires_at": int(now + wait_s)}
    if os.environ.get("TMUX_PANE"):
        r["pane"] = os.environ["TMUX_PANE"]   # il riquadro resta quello anche se la sessione cambia nome
    if p.get("elicitation_id"):
        r["elicitation_id"] = str(p["elicitation_id"])[:200]
    if mode == "url":
        url = str(p.get("url") or "")
        if not url.startswith(("https://", "http://")):
            return None
        r["url"] = url[:2000]
        return r
    if mode != "form":
        return None
    fields = fields_of(p.get("requested_schema"))
    if fields is None:
        return None
    r["fields"] = fields
    r["schema"] = p.get("requested_schema")   # titoli ed etichette interi, per ritrovarli sullo schermo; resta sul PC
    return r


def hook(p, state_dir, cfg_hook, relay_cfg, session, push, now=None, sleep=time.sleep, clock=time.time):
    """L'hook Elicitation: (testo da stampare o "", esito per il ledger). `push` chiede una push al relay."""
    if not (cfg_hook or {}).get("enabled", True):
        return "", "off"
    if not paired(relay_cfg):
        return "", "unpaired"
    wait_s = max(10, min(int((cfg_hook or {}).get("wait_s") or WAIT_S), WAIT_MAX_S))   # l'hook ha 150 s in hooks.json
    now = clock() if now is None else now
    r = request_of(p, session, now, wait_s)
    if r is None:
        return "", "terminal"
    d = _dir(state_dir)
    d.mkdir(parents=True, exist_ok=True)
    req, ans = d / f"{r['id']}.json", d / f"{r['id']}.answer.json"
    _write(req, r)
    push()
    if r["mode"] == "url":   # il link sul telefono; il dialogo e' gia' nel terminale
        if r.get("pane"):
            to_terminal(req, r, now)
        return "", "url"
    out, outcome = "", "timeout"
    try:
        while True:
            late = clock() >= r["expires_at"]   # letto prima della risposta: una arrivata all'ultimo vale ancora
            a = _read(ans) if ans.exists() else None
            if a and a.get("origin") == "relay" and a.get("id") == r["id"] and a.get("action") in ACTIONS:
                if a["action"] == "accept":
                    content, err = check_content(r["fields"], a.get("content"))
                    if err is None:
                        out = json.dumps({"hookSpecificOutput": {"hookEventName": "Elicitation", "action": "accept", "content": content}}, ensure_ascii=False)
                        outcome = "accept"
                else:
                    out = json.dumps({"hookSpecificOutput": {"hookEventName": "Elicitation", "action": a["action"]}})
                    outcome = a["action"]
                break
            if late:
                break
            sleep(POLL_S)
    finally:
        if outcome == "timeout" and r.get("pane"):
            to_terminal(req, r, clock())
        else:
            req.unlink(missing_ok=True)
        ans.unlink(missing_ok=True)
        push()
    return out, outcome


def _requests(state_dir):
    """[(percorso, domanda)] dei file leggibili, senza le risposte."""
    d = _dir(state_dir)
    got = [(f, _read(f)) for f in sorted(d.glob("e-*.json")) if not f.name.endswith(".answer.json")] if d.is_dir() else []
    return [(f, r) for f, r in got if r]


def clear_session(state_dir, session_id):
    """La sessione e' finita: via tutte le sue schede."""
    hit = [f for f, r in _requests(state_dir) if r.get("session_id") == session_id]
    for f in hit:
        f.unlink(missing_ok=True)
    return len(hit)


def resolved(state_dir, session_id, server, mode=None, content=None):
    """ElicitationResult: una domanda ha avuto risposta al terminale → via quella sola. L'evento dice il server e i valori, non
    quale domanda: e' quella a cui ha appena risposto il relay, altrimenti, con piu' domande aperte dello stesso server, la prima
    arrivata al terminale che ha quei campi. Quelle ancora nelle mani dell'hook non c'entrano: nel terminale non ci sono."""
    hit = [(f, r) for f, r in _requests(state_dir) if r.get("session_id") == session_id and (r.get("where") == "terminal" or r.get("mode") == "url")
           and (not server or r.get("server") == _short(server, 80)) and (not mode or r.get("mode") == mode)]
    if isinstance(content, dict) and content:
        hit = [(f, r) for f, r in hit if set(content) <= {x["key"] for x in r.get("fields") or []}] or hit
    if not hit:
        return 0
    min(hit, key=lambda x: (not (x[1].get("answered") or x[0].with_name(x[0].stem + ".answer.json").exists()), x[1].get("terminal_at") or 0, x[1].get("asked_at") or 0))[0].unlink(missing_ok=True)
    return 1


# ---- il dialogo sullo schermo (Claude Code 2.1.358, dal vivo il 01/01/2027: tests/fixtures/mcp-dialogs.txt)
DIALOG_HEAD = re.compile(r"^\s*MCP server [“\"](.+?)[”\"] (requests your input|wants to open a URL)\s*$")
BUTTONS = re.compile(r"^\s*(❯)?\s*Accept\s+(❯)?\s*Decline\s*$")
CHOICE_ROW = re.compile(r"^\s+❯ [◯◉] (.*\S)\s*$")
EMPTY = ("not set", "Type something…", "")


def _letters(x):
    return re.sub(r"[^\w]+", "", str(x or ""))


def _same(shown, full):
    """Il testo sullo schermo, magari tagliato con «…», e' l'inizio di quello vero."""
    a, b = _letters(shown), _letters(full)
    return b.startswith(a) if a else not b


def dialog(text):
    """La domanda di un server MCP aperta sullo schermo, o None: {server, message (la prima riga), mode, at}. `at` = dove sta il
    cursore: accept, decline o field; su un campo anche `row` (titolo e valore come si leggono), `value`, `open` (l'elenco delle
    voci e' aperto), `option` (la voce sotto il cursore) e `hint` (la riga sotto il campo). Un testo che cita queste parole non
    basta: sopra c'e' la riga «─», sotto i tasti e «esc to cancel», e niente casella del prompt."""
    lines = [l.rstrip() for l in str(text or "").splitlines() if l.strip()]
    i = next((k for k in range(len(lines) - 1, 0, -1) if DIALOG_HEAD.match(lines[k]) and lines[k - 1].strip().startswith("──")), None)
    if i is None:
        return None
    body = lines[i + 1:]
    b = next((k for k in range(len(body) - 1, -1, -1) if BUTTONS.match(body[k])), None)
    if b is None or "esc to cancel" not in " ".join(" ".join(body[b + 1:]).split()) or prompt_box(text):
        return None
    m, hit = DIALOG_HEAD.match(lines[i]), BUTTONS.match(body[b])
    d = {"server": m.group(1), "message": body[0].strip() if b else "", "mode": "url" if "URL" in m.group(2) else "form"}
    if hit.group(1) or hit.group(2):
        return dict(d, at="accept" if hit.group(1) else "decline")
    c = next((k for k in range(b - 1, -1, -1) if body[k].startswith("  ❯ ")), None)
    if c is None:
        return dict(d, at="?")
    row, rest = body[c][4:], body[c + 1:b]
    if row.startswith("  "):   # finestra stretta: il titolo sulle sue righe, il valore sotto
        title = [row.strip()]
        while rest and not title[-1].endswith(":"):
            title.append(rest.pop(0).strip())
        row = " ".join(title) + " " + (rest.pop(0).strip() if rest else "")
    d.update(at="field", row=row.strip(), hint=rest[0].strip() if rest else "")
    d["open"] = bool(re.search(r":\s*▾$", d["row"]))
    d["option"] = next((o.group(1) for o in map(CHOICE_ROW.match, rest) if o), None) if d["open"] else None
    return d


def prompt_box(text):
    """La casella del prompt e' sullo schermo: nessun dialogo aperto. Una riga «❯» subito sotto una riga «─», non una voce numerata."""
    lines = str(text or "").splitlines()
    return any(re.match(r"^❯(\s|$)", l) and not re.match(r"^❯\s*\d+\.", l) and lines[k].strip().startswith("──") for k, l in enumerate(lines[1:]))


def is_it(d, r):
    """Il dialogo sullo schermo e' la domanda `r`."""
    first = next((l for l in str(r.get("message") or "").splitlines() if l.strip()), "")
    return bool(d) and d["mode"] == (r.get("mode") or "form") and _same(d["server"], r.get("server")) and _same(d["message"], first)


def value_of(d, title):
    """Il valore scritto nella riga del campo `title`, None se la riga non e' di quel campo."""
    for k, ch in enumerate(d["row"]):
        if ch == ":" and _letters(d["row"][:k]) and _same(d["row"][:k].rstrip("*"), title) and (_letters(d["row"][:k]) == _letters(title) or d["row"][:k].rstrip("*").endswith("…")):
            return d["row"][k + 1:].strip().lstrip("▸▾").strip()
    return None


class Stuck(Exception):
    """Lo schermo non ha fatto quello che doveva: ci si ferma, senza confermare niente."""


def _full(schema, key):
    """(titolo intero, [etichette intere]) di un campo dallo schema del server."""
    p = ((schema or {}).get("properties") or {}).get(key) or {}
    if isinstance(p.get("oneOf"), list):
        labels = [str(o.get("title") or o.get("const")) for o in p["oneOf"]]
    else:
        vals = p.get("enum") or []
        labels = p["enumNames"] if isinstance(p.get("enumNames"), list) and len(p["enumNames"]) == len(vals) else vals
    return str(p.get("title") or key), [str(x) for x in labels]


def fill(term, r, action, content, sleep=time.sleep):
    """La risposta della persona scritta nel dialogo aperto: (ok, chiave del messaggio, argomenti). `term` ha screen() e
    keys([tasti]), che torna lo schermo dopo. Prima di «Accept» ogni campo si rilegge: con qualunque sorpresa ci si ferma e il
    dialogo resta aperto."""
    eid = {"id": r["id"]}
    scr = term.screen()
    d = dialog(scr)
    if not is_it(d, r):
        return False, "elicit_not_waiting" if prompt_box(scr) else "elicit_behind", eid

    def press(*keys):
        x = dialog(term.keys(list(keys)))
        if not is_it(x, r):
            raise Stuck("")
        return x

    def put(d, f, want):
        title, labels = _full(r.get("schema"), f["key"])
        v = value_of(d, title) if d["at"] == "field" else None
        if v is None:
            raise Stuck(title)
        kind = f["kind"]
        if kind in ("choice", "boolean") and want is None:
            return d if v in EMPTY else check(press("BSpace"), title, lambda x: x in EMPTY)
        if kind == "boolean":
            goal = "Yes" if want else "No"
            for _ in range(2):
                if v == goal:
                    return d
                d = press("Space")
                v = value_of(d, title)
            return check(d, title, lambda x: x == goal)
        if kind == "choice":
            target = [o["value"] for o in f["options"]].index(want)

            def place(x):
                hits = [i for i, l in enumerate(labels) if l == x] or [i for i, l in enumerate(labels) if _same(x, l)]
                if len(hits) != 1:
                    raise Stuck(title)
                return hits[0]
            d = press("Right")
            at = place(d.get("option")) if d["open"] else place(None)
            if at != target:
                d = press(*["Down" if target > at else "Up"] * abs(target - at))
            if not d["open"] or place(d["option"]) != target:
                raise Stuck(title)
            return check(press("Space"), title, lambda x: _same(x, labels[target]))
        text = "" if want is None else " ".join(str(want).split())   # un a capo confermerebbe a meta'
        if v not in EMPTY:
            d = check(press("End", "C-u"), title, lambda x: x in EMPTY)
        if not text:   # un testo iniziale del server non si puo' togliere, neanche a mano: il dialogo manda «»
            return d
        # un testo piu' lungo della riga si vede solo in coda
        return check(press("text:" + text), title, lambda x: x not in EMPTY and (_same(x, text) or _letters(text).endswith(_letters(x))))

    def check(d, title, ok):
        v = value_of(d, title) if d["at"] == "field" and not d["open"] else None
        if v is None or not ok(v):
            raise Stuck(title)
        return d

    fields = r.get("fields") or []
    try:
        if d.get("open"):   # qualcuno al terminale ha lasciato l'elenco aperto
            d = press("Left")
        if action == "cancel":
            last = "Escape"
        else:
            for _ in range(len(fields) + 2):
                if d["at"] == "decline":
                    break
                d = press("Down")
            if d["at"] != "decline":
                raise Stuck("")
            last = "Enter"
            if action == "accept":
                for f in fields:
                    d = put(press("Down"), f, (content or {}).get(f["key"]))
                d = press("Down")
                if d["at"] != "accept":
                    raise Stuck("")
    except Stuck as e:
        return False, "elicit_terminal_failed", dict(eid, why=str(e) or r.get("server") or "?")
    scr = term.keys([last])
    for _ in range(10):
        d = dialog(scr)
        if not is_it(d, r):
            return True, {"accept": "elicit_accepted", "decline": "elicit_declined", "cancel": "elicit_cancelled"}[action], dict(eid, server=r.get("server") or "?")
        if d["at"] == "field" and d["hint"] and action == "accept":   # il modulo torna sul campo che non va, e sotto dice perche'
            break
        sleep(0.5)
        scr = term.screen()
    return False, "elicit_terminal_failed", dict(eid, why=(d.get("hint") or "").strip() or r.get("server") or "?")


_BOX = {}   # file → quando si e' vista la casella del prompt la prima volta


def settle(state_dir, screen_of, now):
    """Le domande del terminale il cui dialogo non c'e' piu' si tolgono; quante. `screen_of(riquadro)` = lo schermo, None se il
    riquadro non c'e' piu'. Due letture di fila con la casella del prompt: fra un dialogo e il successivo puo' comparire un
    attimo. Uno schermo senza casella (un permesso davanti, la trascrizione, /model) non prova niente, e la domanda resta."""
    n, seen = 0, set()
    for f, r in _requests(state_dir):
        if r.get("where") != "terminal" or r.get("answered") or now - (r.get("terminal_at") or 0) < SETTLE_GRACE_S:
            continue
        scr = screen_of(r.get("pane") or r.get("session"))
        if scr is not None and not prompt_box(scr):
            continue
        seen.add(f.name)
        if f.name in _BOX:
            f.unlink(missing_ok=True)
            n += 1
        else:
            _BOX[f.name] = now
    for k in set(_BOX) - seen:
        del _BOX[k]
    return n


def pending(state_dir, now):
    """Le domande aperte per /state, dalla piu' vecchia; quelle scadute (hook morto, link mai aperto) si cancellano."""
    d = _dir(state_dir)
    out = []
    for f in sorted(d.glob("e-*.json")) if d.is_dir() else []:
        if f.name.endswith(".answer.json") or f.name.endswith(".tmp"):
            continue
        r = _read(f)
        late = now - int((r or {}).get("expires_at") or 0)
        if r and r.get("answered"):
            late = now - r["answered"] - ANSWERED_S
        elif r and r.get("pane") and r.get("mode") != "url" and r.get("where") != "terminal":
            late -= HANDOVER_S
        if not r or late >= 0:
            f.unlink(missing_ok=True)
            (d / f"{f.stem}.answer.json").unlink(missing_ok=True)
            continue
        if not r.get("answered"):
            out.append(r)
    return sorted(out, key=lambda r: (r.get("asked_at") or 0, r.get("id") or ""))


def for_state(r, session_name):
    """La voce di /state.elicitations: niente session_id ne' elicitation_id (restano sul PC)."""
    e = {"id": r["id"], "session": session_name, "server": r.get("server") or "?", "message": r.get("message") or "",
         "mode": r.get("mode") or "form", "asked_at": int(r.get("asked_at") or 0), "expires_at": int(r.get("expires_at") or 0)}
    if r.get("where") == "terminal":   # 1.200: il dialogo e' aperto nel terminale
        e["where"] = "terminal"
    if e["mode"] == "url":
        e["url"] = r.get("url") or ""
    else:
        e["fields"] = r.get("fields") or []
    return e


def answer(state_dir, eid, action, content, by, device, now, write=None):
    """L'op `elicit` del relay: (ok, chiave del messaggio, argomenti). Scrive <id>.answer.json con origine «relay»
    solo per una domanda aperta in modo form e con valori validi; l'hook la legge e risponde al server. Con la domanda gia' nel
    terminale (1.200) la scrive li' `write(domanda, azione, valori)`, cioe' `fill`; il file di risposta tiene fuori una seconda."""
    eid = str(eid or "").strip()
    d = _dir(state_dir)
    if not (eid.startswith("e-") and eid[2:].isalnum() and len(eid) <= 40):
        return False, "elicit_not_waiting", {"id": eid or "?"}
    r = _read(d / f"{eid}.json")
    if not r or r.get("answered") or int(r.get("expires_at") or 0) <= now:
        return False, "elicit_not_waiting", {"id": eid}
    server = r.get("server") or "?"
    if r.get("mode") == "url":
        return False, "elicit_is_link", {"id": eid, "server": server}
    if action not in ACTIONS:
        return False, "elicit_bad_action", {"id": eid, "action": str(action or "?")[:20]}
    clean = None
    if action == "accept":
        clean, err = check_content(r.get("fields") or [], content)
        if err:
            return False, err[0], dict(err[1], id=eid)
    ans = d / f"{eid}.answer.json"
    if r.get("where") == "terminal" and ans.exists() and now - ans.stat().st_mtime > WAIT_S:
        ans.unlink(missing_ok=True)   # un relay fermato mentre la scriveva
    if ans.exists():
        return False, "elicit_already", {"id": eid}
    if r.get("where") == "terminal":
        if write is None:
            return False, "elicit_not_waiting", {"id": eid}
        _write(ans, {"id": eid, "at": int(now)})
        try:
            ok, key, kw = write(r, action, clean)
            if ok and (d / f"{eid}.json").exists():
                _write(d / f"{eid}.json", dict(r, answered=int(now)))
            elif key == "elicit_not_waiting":
                (d / f"{eid}.json").unlink(missing_ok=True)
            return ok, key, kw
        finally:
            ans.unlink(missing_ok=True)
    _write(ans, {"id": eid, "origin": "relay", "action": action, **({"content": clean} if clean is not None else {}),
                 "by": str(by or "app")[:80], "device": str(device or "")[:20], "at": int(now)})
    return True, {"accept": "elicit_accepted", "decline": "elicit_declined", "cancel": "elicit_cancelled"}[action], {"id": eid, "server": server}


if __name__ == "__main__":
    sys.stderr.write("cm-elicit.py: modulo di cm-hook.py e cm-relay.py, non un comando\n")
    sys.exit(2)
