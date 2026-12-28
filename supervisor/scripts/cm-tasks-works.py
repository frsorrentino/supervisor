# Parte di cm-tasks.py, eseguita nel suo spazio dei nomi come cm-tasks-closing.py: tutti i lavori di una sessione, per area,
# con la fila e i file di ognuno (`supervisor task works`, op works dell'app).
#
# 27/12/2026 (supervisor-lavori-per-aree-27-12, contratto 1.184; il maintainer dal telefono: «Unire tutto»). L'app aveva i
# lavori in tre posti: i compiti in corso, i fatti del giorno e i file consegnati, senza un filo fra loro.
#
# L'area non sta nello schema del contratto, che e' copiato byte per byte in fable-director: `task add` la legge da
# task.area e la tiene in works_meta, col posto in fila. Metterla o spostare un compito non e' un suo passo: updated_at e
# steps non cambiano, se no un compito fermo sembrerebbe mosso.
#
# Il legame fra un file e il suo lavoro si calcola a ogni lettura dai passi del registro (start, pause, carte, prove,
# chiusure, riaperture), cosi' vale anche per le consegne di prima; in works_files stanno solo le correzioni.
import contextlib
import unicodedata

WORKS_SQL = """
CREATE TABLE IF NOT EXISTS works_meta (task TEXT PRIMARY KEY, area TEXT, pos INTEGER);
CREATE TABLE IF NOT EXISTS works_areas (session TEXT, name TEXT, pos INTEGER, PRIMARY KEY (session, name));
CREATE TABLE IF NOT EXISTS works_past (id TEXT PRIMARY KEY, session TEXT, area TEXT, short TEXT, at INTEGER);
CREATE TABLE IF NOT EXISTS works_files (delivery TEXT PRIMARY KEY, work TEXT, src TEXT, at INTEGER);
"""
WORKS_DOC = """
  supervisor task works SESSIONE [--json]       27/12 (1.184): tutti i lavori di una sessione, per area: fatti, in corso, in fila, in
                                                attesa, coi loro file. Lo stesso oggetto dell'op works
  supervisor task works --all [--json]          28/12 (1.188): i lavori aperti e quelli chiusi oggi di ogni sessione, con la copertina e quanti
                                                fatti ieri. Lo stesso oggetto dell'op works_all
  supervisor task area ID [ID...] NOME          l'area dei compiti nella loro sessione, anche chiusi (1-24 caratteri, al piu' otto per
                                                sessione); --none la toglie («Altro»). Alla nascita: task.area nel contratto di add
  supervisor task areas SESSIONE [--order "A|B|C"] [--rename VECCHIA NUOVA] [--json]
  supervisor task place ID --first | --last | --before ID2 | --after ID2   il posto nella fila della sessione
  supervisor task work-file CONSEGNA [CONSEGNA...] --work ID|none|auto      di chi e' un file; auto = come lo dicono i passi
  supervisor task works-import FILE|-           i lavori di prima del registro, con aree, fila e file; ripetibile
"""
WORKS_VERBS = ("works", "area", "areas", "place", "work-file", "works-import")
AREA_LEN, AREAS_MAX = 24, 8
AREAS_FROM = 6              # sotto i sei lavori un elenco semplice
PAST_SHORT_MAX = 60
WAITS_TEXT_MAX = 200
FILE_GRACE_S = 600          # una consegna subito dopo la chiusura, o dopo la domanda alla persona, e' ancora di quel lavoro
WORKS_CHAT_DAYS = 7         # fin dove torna indietro la chat (cm-relay-cmds.CHAIN_DAYS)
_FOREVER = float("inf")


def area_key(name):
    s = unicodedata.normalize("NFKD", " ".join(str(name or "").split())).casefold()
    return "".join(c for c in s if not unicodedata.combining(c))


def _is_other(name):
    return area_key(name) in ("altro", "other")


def area_clean(value):
    """(nome su una riga | None per «Altro», errore | None)."""
    if not isinstance(value, str) or not 1 <= len(" ".join(value.split())) <= AREA_LEN:
        return None, f"$.task.area: 1-{AREA_LEN} characters on one line, got {len(' '.join(value.split())) if isinstance(value, str) else type(value).__name__}"
    name = " ".join(value.split())
    return (None if _is_other(name) else name), None


def area_lift(contract):
    """(contratto senza task.area, area o None, errori): l'area non e' dello schema condiviso."""
    t = contract.get("task") if isinstance(contract, dict) else None
    if not isinstance(t, dict) or "area" not in t:
        return contract, None, []
    rest = dict(contract, task={k: v for k, v in t.items() if k != "area"})
    if t["area"] is None:
        return rest, None, []
    name, err = area_clean(t["area"])
    return rest, name, [err] if err else []


# ------------------------------------------------------------------ una sessione e i suoi nomi
def _works_sessions(con, session):
    """(i nomi con cui il registro conosce la sessione, i nomi chiesti e quelli): il nome nell'app e quello tmux, anche il
    nome breve di una sessione chiusa."""
    names = _names(session) or set()
    if con is None or not names:
        return set(), names
    known = {r[0] for r in con.execute("SELECT DISTINCT session FROM tasks WHERE session IS NOT NULL UNION SELECT session FROM works_past "
                                       "UNION SELECT session FROM works_areas").fetchall()}
    live = []
    hit = {s for s in known if session_matches(s, names, live)}
    if not hit:
        pfx = [a.get("tmux_prefix") for a in ((_cfg()[1] or {}).get("accounts") or {}).values() if a.get("tmux_prefix")]
        hit = {p + n for p in pfx for n in names if p + n in known}
    return hit, names | hit


def _qs(xs):
    return ",".join("?" * len(xs))


def _is_work(row):
    return row["state"] not in ("cancelled", "superseded") and not is_quick(row)


def _histories(con, rows, sess):
    """{compito: i suoi intervalli} da un giro solo sulle tabelle: starts, closed [(da, a)], pauses, asks (carte e prove)."""
    h = {r["id"]: {"starts": [], "closed": [], "pauses": [], "asks": [], "greens": []} for r in rows}
    sub = f"(SELECT id FROM tasks WHERE session IN ({_qs(sess)}))"
    for r in con.execute(f"SELECT task, at FROM steps WHERE kind='start' AND task IN {sub} ORDER BY at", sess):
        h[r["task"]]["starts"].append(int(r["at"]))
    for r in con.execute(f"SELECT task, at, resumed_at, waits, reason, recheck FROM pauses WHERE task IN {sub} ORDER BY n", sess):
        h[r["task"]]["pauses"].append(dict(r, at=int(r["at"]), end=int(r["resumed_at"]) if r["resumed_at"] is not None else _FOREVER))
    for r in con.execute(f"SELECT task, at, fai, result_at, superseded_at FROM prove WHERE task IN {sub} ORDER BY n", sess):
        ends = [int(x) for x in (r["result_at"], r["superseded_at"]) if x is not None]
        h[r["task"]]["asks"].append({"at": int(r["at"]), "end": min(ends) if ends else _FOREVER, "text": r["fai"], "kind": "prova"})
    for r in con.execute(f"SELECT task, at, by_, what, closed_at FROM approvals WHERE task IN {sub} ORDER BY n", sess):
        asks = h[r["task"]]["asks"]
        for a in asks:   # una risposta, o una richiesta nuova, chiude la carta di prima
            if a["kind"] == "card" and a["end"] == _FOREVER and r["what"] != "confirmed":
                a["end"] = int(r["at"])
        if r["by_"] is None:
            asks.append({"at": int(r["at"]), "end": int(r["closed_at"]) if r["closed_at"] is not None else _FOREVER, "text": r["what"], "kind": "card"})
    for r in con.execute(f"SELECT task, at FROM results WHERE accepted=1 AND task IN {sub} ORDER BY n", sess):
        h[r["task"]]["greens"].append(int(r["at"]))
    reopened = {}
    for r in con.execute(f"SELECT task, at, was FROM reopens WHERE task IN {sub} AND was IN ('done','failed','cancelled','superseded') ORDER BY n", sess):
        reopened.setdefault(r["task"], []).append(int(r["at"]))
    for r in rows:
        x = h[r["id"]]
        for at in reopened.get(r["id"], []):
            x["closed"].append((max([g for g in x["greens"] if g <= at], default=at), at))
        if r["state"] in ("done", "failed", "cancelled", "superseded"):
            x["closed"].append((_closed_at(r, x), _FOREVER))
    return h


def _closed_at(row, h):
    """L'ora di chiusura, come in `task closed`: l'ultimo esito accettato, altrimenti l'ultimo cambio di stato."""
    if row["state"] in ("done", "failed") and h["greens"]:
        return h["greens"][-1]
    return int(row["updated_at"] or row["created_at"] or 0)


def _at_time(h, t):
    """Com'era il compito all'ora t: (stato, da quando). now | closed | asked (aspetta la persona) | parked (in fila o
    aspetta un fatto) | None (non ancora iniziato)."""
    s = max((x for x in h["starts"] if x <= t), default=None)
    if s is None:
        return None, None
    c = next((a for a, b in h["closed"] if a <= t < b), None)
    if c is not None:
        return "closed", c
    p = next((p for p in reversed(h["pauses"]) if p["at"] <= t < p["end"]), None)
    if p is not None and p["waits"] != "person":
        return "parked", p["at"]
    asks = [a["at"] for a in h["asks"] if a["at"] <= t < a["end"]] + ([p["at"]] if p is not None else [])
    if asks:
        return "asked", max(asks)
    return "now", max([s] + [int(p["end"]) for p in h["pauses"] if p["end"] <= t])


def _work_at(hist, t):
    """Il compito a cui va una consegna mandata all'ora t, o None: quello iniziato per ultimo; senza, quello chiuso (o
    fermato dalla domanda alla persona) da meno di FILE_GRACE_S. Mai uno a caso."""
    run, over = [], []
    for tid, h in hist.items():
        st, since = _at_time(h, t)
        if st == "now":
            run.append((since, tid))
        elif st in ("closed", "asked") and t - since <= FILE_GRACE_S:
            over.append((since, tid))
    return max(run)[1] if run else (max(over)[1] if over else None)


# ------------------------------------------------------------------ aree
def _areas_of(con, sess, used):
    """[(chiave, nome)] delle aree della sessione, nell'ordine: quelle messe in ordine, poi le altre come sono nate; solo quelle
    con almeno un lavoro (`used`: i nomi scritti sui lavori), al piu' AREAS_MAX."""
    listed = [r["name"] for r in con.execute(f"SELECT name FROM works_areas WHERE session IN ({_qs(sess)}) ORDER BY pos, name", sess)] if sess else []
    keys, out = {area_key(a) for a in used if a}, {}
    for name in listed + [a for a in used if a]:
        if area_key(name) in keys and not _is_other(name):
            out.setdefault(area_key(name), name)
    return list(out.items())[:AREAS_MAX]


def _used_areas(con, sess, skip=()):
    """I nomi d'area scritti sui lavori della sessione, dal piu' vecchio, senza quelli dei lavori `skip`."""
    if not sess:
        return []
    out = [(r["id"], m["area"]) for r, m in ((r, r) for r in con.execute(
        f"SELECT t.*, m.area AS area FROM tasks t JOIN works_meta m ON m.task=t.id WHERE m.area IS NOT NULL AND t.session IN ({_qs(sess)}) ORDER BY t.created_at, t.rowid", sess).fetchall()) if _is_work(r)]
    out += [(r["id"], r["area"]) for r in con.execute(f"SELECT id, area FROM works_past WHERE area IS NOT NULL AND session IN ({_qs(sess)}) ORDER BY at, id", sess)]
    return [a for tid, a in out if tid not in skip]


def area_check(con, session, name, skip=()):
    """(il nome dell'area come la sessione la scrive gia', errore | None). Un'area nuova oltre l'ottava e' rifiutata."""
    if name is None or not session:
        return name, None
    sess = sorted(_works_sessions(con, session)[0])
    have = dict(_areas_of(con, sess, _used_areas(con, sess, skip)))
    if area_key(name) in have:
        return have[area_key(name)], None
    if len(have) >= AREAS_MAX:
        return None, f"area «{name}»: {session} already has {AREAS_MAX} areas: {', '.join(have.values())}"
    return name, None


def _meta(con, tid, **k):
    con.execute("INSERT OR IGNORE INTO works_meta (task) VALUES (?)", (tid,))
    for c, v in k.items():
        con.execute(f"UPDATE works_meta SET {c}=? WHERE task=?", (v, tid))


def area_of(con, tid):
    r = con.execute("SELECT area FROM works_meta WHERE task=?", (tid,)).fetchone()
    return r["area"] if r else None


def area_hint(con, tid):
    """La riga di `task add` per un compito senza area in una sessione che ne ha, o None."""
    row = get_task(con, tid)
    if not row["session"] or is_quick(row) or area_of(con, tid):
        return None
    sess = sorted(_works_sessions(con, row["session"])[0])
    have = [n for _, n in _areas_of(con, sess, _used_areas(con, sess))]
    return M("tasks.area_hint", task=tid, areas=" · ".join(have)) if have else None


def _work_row(con, wid):
    """(sessione, e' un lavoro recuperato) di un compito o di un lavoro del passato; esce se non c'e'."""
    r = con.execute("SELECT session FROM works_past WHERE id=?", (wid,)).fetchone()
    if r:
        return r["session"], True
    return get_task(con, wid)["session"], False


def area_set(con, ids, name):
    """L'area di uno o piu' lavori (None = «Altro»). Un errore, o None."""
    where = [(i, *_work_row(con, i)) for i in ids]
    for sess in sorted({s or "" for _, s, _ in where}):
        if name is not None and not sess:
            return "area: the task has no session"
        name, err = area_check(con, sess, name, skip=ids)
        if err:
            return err
    for i, _, past in where:
        if past:
            con.execute("UPDATE works_past SET area=? WHERE id=?", (name, i))
        else:
            _meta(con, i, area=name)
    con.commit()
    return None


def _areas_write(con, session, sess, names):
    con.execute(f"DELETE FROM works_areas WHERE session IN ({_qs(sess)})", sess)
    con.executemany("INSERT INTO works_areas (session, name, pos) VALUES (?,?,?)", [(session, n, i) for i, n in enumerate(names)])


def areas_order(con, session, order):
    """Le aree nominate per prime, in quest'ordine; le altre dopo, com'erano. Un errore, o None."""
    sess = sorted(_works_sessions(con, session)[0])
    have = dict(_areas_of(con, sess, _used_areas(con, sess)))
    keys = list(dict.fromkeys(area_key(x) for x in order if area_key(x)))
    bad = [k for k in keys if k not in have]
    if bad or not keys:
        return f"no area «{', '.join(bad)}» in {session}: {', '.join(have.values()) or '-'}"
    _areas_write(con, sess[0], sess, [have[k] for k in keys] + [n for k, n in have.items() if k not in keys])
    con.commit()
    return None


def area_rename(con, session, old, new):
    """Un'area intera cambia nome, tenendo il suo posto; se il nome nuovo c'e' gia', le due si uniscono. Un errore, o None."""
    name, err = area_clean(new)
    if err or name is None:
        return err or f"«{new}» is the group of the works without an area"
    sess = sorted(_works_sessions(con, session)[0])
    used = _used_areas(con, sess)
    have = _areas_of(con, sess, used)
    k0, k1 = area_key(old), area_key(name)
    if k0 not in dict(have):
        return f"no area «{old}» in {session}: {', '.join(n for _, n in have) or '-'}"
    for w in {a for a in used if area_key(a) in (k0, k1)}:
        con.execute(f"UPDATE works_meta SET area=? WHERE area=? AND task IN (SELECT id FROM tasks WHERE session IN ({_qs(sess)}))", (name, w, *sess))
        con.execute(f"UPDATE works_past SET area=? WHERE area=? AND session IN ({_qs(sess)})", (name, w, *sess))
    _areas_write(con, sess[0], sess, list(dict.fromkeys(name if k in (k0, k1) else n for k, n in have)))
    con.commit()
    return None


# ------------------------------------------------------------------ fila
def _open_order(con, sess):
    """Gli id dei lavori aperti della sessione nell'ordine della fila: chi ha un posto, poi gli altri per nascita. Dentro ci sono
    anche quelli in corso e in attesa: se tornano in fila il posto e' il loro."""
    if not sess:
        return []
    rows = con.execute(f"SELECT t.*, m.pos AS pos FROM tasks t LEFT JOIN works_meta m ON m.task=t.id WHERE t.session IN ({_qs(sess)}) AND t.state IN ({_qs(OPEN_STATES)}) "
                       "ORDER BY m.pos IS NULL, m.pos, t.created_at, t.rowid", (*sess, *OPEN_STATES)).fetchall()
    return [r["id"] for r in rows if _is_work(r)]


def place(con, tid, where, other=None):
    """Sposta un lavoro aperto nella fila della sua sessione: first, last, before o after `other`. Un errore, o None."""
    row = get_task(con, tid)
    order = _open_order(con, sorted(_works_sessions(con, row["session"])[0])) if row["session"] else []
    for x in (tid, other) if other else (tid,):
        if x not in order:
            return f"{x}: not an open task of {row['session'] or 'a session'}"
    if other == tid:
        return f"{tid}: next to itself"
    order.remove(tid)
    order.insert({"first": 0, "last": len(order)}.get(where) if other is None else order.index(other) + (where == "after"), tid)
    for i, x in enumerate(order):
        _meta(con, x, pos=i)
    con.commit()
    return None


# ------------------------------------------------------------------ lettura
def _deliveries_index():
    RS = _load("cm-results")
    return RS, RS.index_items()


def session_deliveries(con, session, items):
    """Gli id delle consegne di una sessione: le sue, piu' quelle di altre legate a mano a un suo lavoro."""
    sess, names = _works_sessions(con, session)
    own = {k for k, x in items.items() if x.get("tmux") in names}
    if con is None or not sess:
        return own
    s = sorted(sess)
    return own | {r["delivery"] for r in con.execute(f"SELECT delivery FROM works_files WHERE work IN (SELECT id FROM tasks WHERE session IN ({_qs(s)}) UNION "
                                                    f"SELECT id FROM works_past WHERE session IN ({_qs(s)}))", (*s, *s)) if r["delivery"] in items}


def _one_line(text, cap):
    s = " ".join(str(text or "").split())
    return s if len(s) <= cap else s[:cap].rsplit(" ", 1)[0]


_CORE = []


def _short(task):
    """short_of, col modulo del ripiego caricato una volta sola: qui i compiti sono centinaia."""
    if task.get("short"):
        return short_of(task)
    if not _CORE:
        _CORE.append(_load("cm-core"))
    return _CORE[0].short_title(task.get("title") or "", SHORT_MAX)


def _state_of(row, h, t):
    """(stato, since, waits, chat_at) di un compito che non e' chiuso, all'ora t."""
    who = row["session"]
    pz = next((p for p in reversed(h["pauses"]) if p["end"] == _FOREVER), None)
    card = next((a for a in reversed(h["asks"]) if a["kind"] == "card" and a["end"] == _FOREVER), None)
    tests = [a for a in h["asks"] if a["kind"] == "prova" and a["end"] == _FOREVER]
    ask = (card or {"at": int(row["updated_at"] or 0), "text": ""}) if row["state"] == "awaiting_ok" else (tests[-1] if tests else None)
    if ask is None and pz is not None and pz["waits"] == "person":
        ask = {"at": pz["at"], "text": pz["reason"]}
    if ask is not None:
        return "waiting", None, {"on": "person", "who": who, "until": None, "text": _one_line(ask["text"], WAITS_TEXT_MAX)}, ask["at"]
    if pz is not None and pz["waits"] == "external":
        return "waiting", None, {"on": "external", "who": who, "until": int(pz["recheck"]) if pz["recheck"] else None,
                                 "text": _one_line(pz["reason"], WAITS_TEXT_MAX)}, pz["at"]
    if pz is None and (row["state"] == "running" or (row["state"] == "approved" and h["starts"])):
        st, since = _at_time(h, t)
        since = since if st == "now" else int(row["updated_at"] or row["created_at"])
        return "now", since, None, since
    return "queued", None, None, None


# ------------------------------------------------------------------ in verifica e stanotte (1.188, 28/12/2026)
def _checks_dir():
    cm_, cfg = _cfg()
    return Path(cm_.expand(cfg["state_dir"])) / "task-checks" if cm_ else None


@contextlib.contextmanager
def check_mark(task):
    """Finche' il controllo di un compito gira c'e' un file vuoto <compito>.<pid>.<scadenza> in <state_dir>/task-checks: l'inizio e'
    la sua data. Non nel registro: due scritture a controllo farebbero rileggere tutto a chi lo guarda. Mai un errore da qui."""
    p = None
    try:
        d = _checks_dir()
        if d is not None and task.get("id"):
            d.mkdir(parents=True, exist_ok=True)
            p = d / f"{task['id']}.{os.getpid()}.{int(time.time()) + int(task['check']['timeout_s']) + 30}"
            p.touch()
    except (OSError, KeyError, TypeError, ValueError):
        p = None
    try:
        yield
    finally:
        try:
            if p is not None:
                p.unlink()
        except OSError:
            pass


def checks_running():
    """{compito: da quando gira il suo controllo}. Un segno rimasto da un processo morto non vale e si toglie."""
    out, d = {}, _checks_dir()
    try:
        found = list(os.scandir(d)) if d is not None else []
    except OSError:
        return out
    for e in found:
        try:
            tid, pid, until = e.name.rsplit(".", 2)
            alive = time.time() <= int(until)
            try:
                os.kill(int(pid), 0)
            except PermissionError:
                pass
            except OSError:
                alive = False
            if not alive:
                os.unlink(e.path)
                continue
            at = int(e.stat().st_mtime)
            out[tid] = min(at, out.get(tid, at))
        except (OSError, ValueError):
            continue
    return out


def night_tasks(con):
    """I compiti nella coda della notte: quello detto con `night add --task`, altrimenti l'unico compito aperto nominato nel testo
    della voce. Una voce che ne nomina due non dice quale: nessuno."""
    cm_, cfg = _cfg()
    try:
        rows = [json.loads(x) for x in Path(cm_.expand(cfg["night"]["queue_file"])).read_text().splitlines() if x.strip()]
    except (AttributeError, KeyError, OSError, ValueError):
        return set()
    if not rows or con is None:
        return set()
    ids, out = {r["id"] for r in con.execute(f"SELECT id FROM tasks WHERE state IN ({_qs(OPEN_STATES)})", OPEN_STATES)}, set()
    for r in rows:
        named = {str(r["task"])} if r.get("task") else {w.strip(".-") for w in re.findall(r"[A-Za-z0-9._-]+", str(r.get("prompt") or ""))}
        if len(named & ids) == 1:
            out |= named & ids
    return out


def works_signs(con):
    return checks_running(), night_tasks(con)


def works(con, session, max_bytes=None, name=None, now_=None, index=None, signs=None):
    """La risposta dell'op works per una sessione (un nome o i suoi nomi): vedi details/relay.md, 1.184. `max_bytes`: oltre
    escono i fatti piu' vecchi. Senza registro (con None) restano i file. `index`: quello di _deliveries_index, gia' letto;
    `signs`: quello di works_signs."""
    t = int(now_ or now())
    sess, _ = _works_sessions(con, session)
    s = sorted(sess)
    RS, items = index or _deliveries_index()
    checking, night = signs or works_signs(con)
    rows = con.execute(f"SELECT * FROM tasks WHERE session IN ({_qs(s)}) ORDER BY created_at, rowid", s).fetchall() if s else []
    hist, again = (_histories(con, rows, s), remeasures_by_task(con, [r["id"] for r in rows])) if rows else ({}, {})
    area = {r["task"]: r["area"] for r in con.execute(f"SELECT task, area FROM works_meta WHERE task IN (SELECT id FROM tasks WHERE session IN ({_qs(s)}))", s)} if s else {}
    out = []
    for r in rows:
        if not _is_work(r):
            continue
        task, h = _contract_task(r), hist[r["id"]]
        w = {"id": r["id"], "area": area.get(r["id"]), "short": _short(task), "text": (task.get("outcome") or {}).get("expected"),
             "state": r["state"], "place": None, "at": None, "since": None, "waits": None, "chat_at": None, "files": []}
        if r["state"] in ("done", "failed"):
            w["at"] = w["chat_at"] = _closed_at(r, h)
        else:
            w["state"], w["since"], w["waits"], w["chat_at"] = _state_of(r, h, t)
            w.update({"checking": checking[r["id"]]} if r["id"] in checking else {}, **({"night": True} if r["id"] in night else {}))   # 1.188
        if r["id"] in again:   # 1.191
            w["remeasure"] = again[r["id"]]
        if w["chat_at"] is not None and t - w["chat_at"] > WORKS_CHAT_DAYS * 86400:
            w["chat_at"] = None
        out.append(w)
    for r in con.execute(f"SELECT * FROM works_past WHERE session IN ({_qs(s)})", s).fetchall() if s else []:
        out.append({"id": r["id"], "area": r["area"], "short": r["short"], "text": None, "state": "done", "place": None, "at": int(r["at"]),
                    "since": None, "waits": None, "chat_at": None, "files": []})

    order = {tid: i for i, tid in enumerate(_open_order(con, s))} if s else {}
    rank = {"done": 0, "now": 1, "queued": 2, "waiting": 3, "failed": 4}
    out.sort(key=lambda w: (rank[w["state"]], (w["at"] or w["since"] or 0) if w["state"] in ("done", "failed", "now") else order.get(w["id"], 0), w["id"]))
    for i, w in enumerate((w for w in out if w["state"] == "queued"), 1):
        w["place"] = i

    # i file: la correzione a mano, altrimenti i passi del registro
    mine, by_id = session_deliveries(con, session, items), {w["id"]: w for w in out}
    fixed = {r["delivery"]: r["work"] for r in con.execute("SELECT delivery, work FROM works_files")} if con is not None else {}
    unseen = RS.unseen_ids(items)
    for k in sorted(mine, key=lambda k: (items[k]["at"], k)):
        x = items[k]
        w = by_id.get(fixed[k] if k in fixed else _work_at(hist, x["at"]))
        if w is not None:
            w["files"].append({"id": k, "kind": x["kind"], "duration_s": x.get("duration_s"), "seen": k not in unseen})

    states = ("done", "now", "queued", "waiting", "failed")
    areas = _areas_of(con, s, _used_areas(con, s)) if s and len(out) >= AREAS_FROM else []
    names, other = dict(areas), M("tasks.area_other")
    for w in out:
        w["area"] = names.get(area_key(w["area"]), other) if areas else None
    groups = [n for _, n in areas] + ([other] if areas and any(w["area"] == other for w in out) else [])
    res = {"at": t, "session": name or (session if isinstance(session, str) else (s or [None])[0]),
           "counts": {k: sum(w["state"] == k for w in out) for k in states},
           "areas": [{"name": a, **{k: sum(w["area"] == a and w["state"] == k for w in out) for k in states}} for a in groups],
           "works": out, "files_total": len(mine), "more": False}
    if max_bytes:
        def size(v):
            return len(json.dumps(v, ensure_ascii=False).encode())
        over, cut = size(res) - max_bytes, 0
        while over > 0 and cut < len(out) and out[cut]["state"] == "done":
            over -= size(out[cut]) + 2
            cut += 1
        if cut:
            res["works"], res["more"] = out[cut:], True
    return res


def _sign(d):
    return hashlib.sha1(json.dumps(d, sort_keys=True).encode()).hexdigest()[:8]


# ------------------------------------------------------------------ tutte le sessioni insieme (1.188, 28/12/2026)
# supervisor-lavori-insieme-28-12: la pagina «Lavori» della home. Una risposta sola invece di una `works` per sessione.
PICTURE_KINDS = ("image", "mockup", "video")


def _picture(works_, items, TH):
    """La copertina: il file dell'ultimo lavoro finito che ha un'immagine da mostrare, dal piu' recente; None se non c'e'.
    Un'anteprima gia' fatta decide; senza, basta che il file ci sia: la si fa quando viene chiesta."""
    for w in sorted((w for w in works_ if w["state"] == "done" and w["files"]), key=lambda w: -w["at"]):
        for f in reversed(w["files"]):
            if f["kind"] in PICTURE_KINDS and TH.has_picture(items[f["id"]]):
                return {"id": f["id"], "kind": f["kind"]}
    return None


def works_all(con, max_bytes=None, now_=None):
    """La risposta dell'op works_all: vedi details/relay.md, 1.188. Di ogni sessione con un lavoro aperto o chiuso oggi, quei
    lavori come li da' `works`. `max_bytes`: oltre, i lavori in fila perdono `text`, dal fondo della fila."""
    t = int(now_ or now())
    g = time.localtime(t)
    today, before = (int(time.mktime((g.tm_year, g.tm_mon, g.tm_mday - n, 0, 0, 0, 0, 0, -1))) for n in (0, 1))
    pfx = [a.get("tmux_prefix") for a in ((_cfg()[1] or {}).get("accounts") or {}).values() if a.get("tmux_prefix")]
    names = [] if con is None else [r[0] for r in con.execute(
        f"SELECT DISTINCT session FROM tasks WHERE COALESCE(session, '')<>'' AND (state IN ({_qs(OPEN_STATES)}) OR updated_at>=? OR id IN (SELECT task FROM results WHERE accepted=1 AND at>=?)) "
        "UNION SELECT session FROM works_past WHERE COALESCE(session, '')<>'' AND at>=?", (*OPEN_STATES, before, before, before))]
    both = {n: [n, tmux_session(n)] for n in names}
    known = {n: _works_sessions(con, both[n])[0] for n in names}
    index, signs, TH, out, yesterday = _deliveries_index(), works_signs(con), _load("cm-thumb"), [], 0
    for n in sorted(names):
        if any(known[n] < known[m] for m in names):   # il nome breve di una sessione che c'e' gia' col suo nome intero
            continue
        d = works(con, both[n], name=n, now_=t, index=index, signs=signs)["works"]
        yesterday += sum(w["state"] == "done" and before <= w["at"] < today for w in d)
        mine = [w for w in d if w["state"] not in ("done", "failed") or w["at"] >= today]
        if mine:
            cover = _picture(d, index[1], TH)
            short = next((n[len(p):] for p in pfx if n.startswith(p)), n)
            out.append({"session": n, "name": short, "works": mine, **({"cover": cover} if cover else {})})
    res = {"at": t, "rev": _sign([yesterday, out]), "yesterday": yesterday, "sessions": out, "more": False}
    if max_bytes:
        over = len(json.dumps(res, ensure_ascii=False).encode()) - max_bytes
        for w in sorted((w for s in out for w in s["works"] if w["state"] == "queued" and w["text"]), key=lambda w: -w["place"]):
            if over <= 0:
                break
            over -= len(json.dumps(w["text"], ensure_ascii=False).encode()) - 4
            w["text"], res["more"] = None, True
    return res


def render_works_all(d):
    lines = [M("tasks.works_yesterday", n=d["yesterday"])]
    for s in d["sessions"]:
        n = {k: sum(w["state"] == k for w in s["works"]) for k in ("done", "now", "queued", "waiting", "failed")}
        lines.append(f"  {s['session']:<34} " + " · ".join(f"{k} {v}" for k, v in n.items() if v))
    return "\n".join(lines)


def works_rev(con, session, index=None, signs=None):
    """Il segno di sessions[].works_rev: cambia quando cambia la risposta; None senza lavori ne' file."""
    d = works(con, session, index=index, signs=signs)
    if not d["works"] and not d["files_total"]:
        return None
    return _sign({k: v for k, v in d.items() if k not in ("at", "session")})


def render_works(d):
    c = d["counts"]
    lines = [f"{d['session']}: " + " · ".join(f"{k} {n}" for k, n in c.items() if n) + f" · files {d['files_total']}"]
    for a in [x["name"] for x in d["areas"]] or [None]:
        if a:
            lines.append(f"\n{a}")
        for w in d["works"]:
            if w["area"] == a:
                when = _hm(w["at"] or w["since"]) if w["at"] or w["since"] else (f"{w['place']}°" if w["place"] else (w["waits"] or {}).get("on") or "")
                lines.append(f"  {w['state']:<7} {when:<11} {w['short']}  [{w['id']}]" + (f"  {len(w['files'])} file" if w["files"] else ""))
    return "\n".join(lines)


# ------------------------------------------------------------------ file e passato
def work_file(con, ids, work):
    """`work`: un lavoro, None (nessuno) o "auto" (quello che dicono i passi). Un errore, o None."""
    _, items = _deliveries_index()
    bad = [i for i in ids if i not in items]
    if bad:
        return f"no delivery {', '.join(bad)} in the index"
    if work not in (None, "auto"):
        _work_row(con, work)
    for i in ids:
        con.execute("DELETE FROM works_files WHERE delivery=?", (i,))
        if work != "auto":
            con.execute("INSERT INTO works_files (delivery, work, src, at) VALUES (?,?,'command',?)", (i, work, now()))
    con.commit()
    return None


def works_import(con, rec):
    """I lavori di prima del registro di una sessione: {v: 1, session, areas, tasks: [{id, area, files_add}], queue, past: [{area,
    short, done_at, files}]}. (errori, riassunto). Tutto o niente; ripetuto da' lo stesso, corretto prende il posto di prima.
    I lavori del passato non entrano nella tabella dei compiti: «Fatto» per giorno, conti e pagella non li vedono."""
    import datetime as dt
    if not isinstance(rec, dict) or rec.get("v") != 1 or not isinstance(rec.get("session"), str) or not rec["session"].strip():
        return ["$: v 1 and a session are required"], ""
    for k in ("areas", "tasks", "queue", "past"):
        if not isinstance(rec.get(k, []), list):
            return [f"$.{k}: a list"], ""
    session, errs, areas = rec["session"], [], {}
    for a in rec.get("areas") or []:
        n, err = area_clean(a)
        if err or n is None or area_key(n) in areas:
            errs.append(f"$.areas: {a}: {err or 'reserved or twice'}")
        else:
            areas[area_key(n)] = n
    if len(areas) > AREAS_MAX:
        errs.append(f"$.areas: {len(areas)}, at most {AREAS_MAX}")
    sess = sorted(_works_sessions(con, session)[0] | {session})
    mine = {r["id"] for r in con.execute(f"SELECT id FROM tasks WHERE session IN ({_qs(sess)})", sess)}
    _, items = _deliveries_index()
    links, gone = {}, 0

    def area_in(x, at):
        if area_key(x.get("area")) not in areas:
            errs.append(f"{at}: unknown area {x.get('area')}")
        return areas.get(area_key(x.get("area")))

    def link(files, work, at):
        for f in files or []:
            if f in links and links[f] != work:
                errs.append(f"{at}: the file {f} is in two works")
            links[f] = work
    tasks, past = [], {}
    for i, x in enumerate(rec.get("tasks") or []):
        at = f"$.tasks[{i}]"
        if not isinstance(x, dict) or x.get("id") not in mine:
            errs.append(f"{at}: no task {x.get('id') if isinstance(x, dict) else x} in {session}")
            continue
        tasks.append((x["id"], area_in(x, at)))
        link(x.get("files_add"), x["id"], at)
    errs += [f"$.queue: no task {q} in {session}" for q in rec.get("queue") or [] if q not in mine]
    for i, x in enumerate(rec.get("past") or []):
        at = f"$.past[{i}]"
        short = " ".join(str(x.get("short") or "").split()) if isinstance(x, dict) else ""
        try:
            day = dt.date.fromisoformat(str(x.get("done_at")))
        except (AttributeError, ValueError):
            errs.append(f"{at}: done_at wants YYYY-MM-DD")
            continue
        if not 1 <= len(short) <= PAST_SHORT_MAX:
            errs.append(f"{at}: short 1-{PAST_SHORT_MAX} characters, got {len(short)}")
        wid = "past-" + hashlib.sha1(f"{session}|{area_key(short)}|{day}".encode()).hexdigest()[:12]
        if wid in past:
            errs.append(f"{at}: «{short}» of {day} twice")
        ats = [int(items[f]["at"]) for f in x.get("files") or [] if f in items and dt.date.fromtimestamp(items[f]["at"]) == day]
        past[wid] = (wid, session, area_in(x, at), short, max(ats) if ats else int(time.mktime((day.year, day.month, day.day, 12, 0, 0, 0, 0, -1))))
        link(x.get("files"), wid, at)
    if errs:
        return errs, ""
    gone = sum(f not in items for f in links)   # una consegna uscita dall'indice (90 giorni): il legame resta, il file no
    with con:
        _areas_write(con, session, sess, list(areas.values()))
        for tid, a in tasks:
            _meta(con, tid, area=a)
        if rec.get("queue"):
            rest = [x for x in _open_order(con, sess) if x not in rec["queue"]]
            for i, x in enumerate(list(dict.fromkeys(rec["queue"])) + rest):
                _meta(con, x, pos=i)
        con.execute(f"DELETE FROM works_past WHERE session IN ({_qs(sess)})", sess)
        con.executemany("INSERT INTO works_past (id, session, area, short, at) VALUES (?,?,?,?,?)", list(past.values()))
        con.execute("DELETE FROM works_files WHERE src=?", (f"import:{session}",))
        con.executemany("INSERT OR REPLACE INTO works_files (delivery, work, src, at) VALUES (?,?,?,?)", [(f, w, f"import:{session}", now()) for f, w in links.items()])
    return [], f"{session}: {len(areas)} areas, {len(tasks)} tasks, {len(past)} past works, {len(links)} files linked" + (f" ({gone} no longer in the index)" if gone else "")


# ------------------------------------------------------------------ comandi
def works_cli(con, verb, args, as_json):
    def usage(text):
        sys.exit(f"usage: task {verb} {text}")

    def end(err, said=None):
        if err:
            sys.exit(f"task {verb}: {err}")
        if said:
            print(said)
        return 0
    if verb == "works":
        if _flag(args, "--all"):
            if args:
                usage("--all [--json]")
            d = works_all(con)
            print(json.dumps(d, ensure_ascii=False) if as_json else render_works_all(d))
            return 0
        if len(args) != 1:
            usage("SESSION [--json] | --all [--json]")
        d = works(con, [args[0], tmux_session(args[0])], name=args[0])
        print(json.dumps(d, ensure_ascii=False) if as_json else render_works(d))
        return 0
    if verb == "area":
        none = _flag(args, "--none")
        if len(args) < (1 if none else 2):
            usage('ID [ID...] "NAME" | ID [ID...] --none')
        name, err = (None, None) if none else area_clean(args.pop())
        return end(err or area_set(con, args, name))
    if verb == "areas":
        order, ren = _opt(args, "--order"), None
        if "--rename" in args:
            i = args.index("--rename")
            ren = args[i + 1:i + 3]
            del args[i:i + 3]
        if len(args) != 1 or (ren is not None and len(ren) != 2):
            usage('SESSION [--order "A|B|C"] [--rename OLD NEW] [--json]')
        name = tmux_session(args[0])
        err = area_rename(con, name, *ren) if ren else None
        err = err or (areas_order(con, name, order.split("|")) if order is not None else None)
        if err:
            return end(err)
        sess = sorted(_works_sessions(con, name)[0])
        have = [n for _, n in _areas_of(con, sess, _used_areas(con, sess))]
        print(json.dumps(have, ensure_ascii=False) if as_json else "\n".join(have))
        return 0
    if verb == "place":
        picks = [(w, None) for w in ("first", "last") if _flag(args, f"--{w}")] + [(w, v) for w in ("before", "after") for v in [_opt(args, f"--{w}")] if v]
        if len(args) != 1 or len(picks) != 1:
            usage("ID --first | --last | --before ID2 | --after ID2")
        return end(place(con, args[0], *picks[0]))
    if verb == "work-file":
        work = _opt(args, "--work")
        if not args or not work:
            usage("DELIVERY [DELIVERY...] --work ID|none|auto")
        return end(work_file(con, args, None if work == "none" else work))
    if len(args) != 1:
        usage("FILE|-")
    errs, said = works_import(con, _read(args[0]))
    return end("\n".join(errs), said)
