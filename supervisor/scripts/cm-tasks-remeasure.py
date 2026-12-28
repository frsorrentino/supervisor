# Parte di cm-tasks.py, eseguita nel suo spazio dei nomi: `supervisor task remeasure`.
#
# 28/12/2026 (supervisor-rimisura-28-12). Un lavoro si chiude su un controllo verde, ma certi risultati si vedono dopo: il
# ritmo di un consumo il giorno dopo, gli errori dopo una settimana. Finora il promemoria viveva in una sessione, e si perdeva
# se la sessione ripartiva. Ora chi chiude lascia un controllo con una data. Il comando gira subito una volta («prima»); alla
# data lo rifa' la guardia (`remeasure --run`, nel giro dei 10 minuti): uscita 0 = ha tenuto, altro = non ha tenuto, e
# l'ultima riga stampata e' il valore. Il lavoro non si riapre mai da solo. Il comando si scrive solo da questa CLI: nessuna op
# del relay lo porta, e i dati dei Lavori hanno il risultato, mai il comando.

import shlex

REMEASURE_SQL = """
CREATE TABLE IF NOT EXISTS remeasures (n INTEGER PRIMARY KEY, task TEXT, at INTEGER, label TEXT, cmd TEXT, cwd TEXT, timeout_s INTEGER,
    before_ TEXT, before_rc INTEGER, state TEXT, value TEXT, rc INTEGER, measured_at INTEGER, created_at INTEGER);
"""
REMEASURE_DOC = """
  supervisor task remeasure ID --at QUANDO[,QUANDO] [--cmd CMD] [--label T] [--timeout S]
                                                28/12: un controllo con una data. QUANDO: 1d, 12h, 30m, AAAA-MM-GG[THH:MM] o HH:MM.
                                                Senza --cmd il controllo del lavoro; con --cmd gira in questa cartella. Gira subito
                                                una volta («prima»), poi alla data lo rifa' la guardia: ha tenuto (exit 0), non ha
                                                tenuto, o non misurato. Avvisa la sessione e la master solo se non ha tenuto o non
                                                e' riuscito a misurare; il lavoro non si riapre da solo. Uno script che non riesce
                                                a misurare (manca la rete, la fonte non risponde) esce con 124: vale «non misurato»
  supervisor task done ID --remeasure 1d,7d     lo stesso, chiudendo
  supervisor task remeasure --list [ID] [--json]   task, at, label, state (waiting, held, broken, unmeasured), before, value, measured_at
  supervisor task remeasure ID --cancel         toglie quelle che aspettano
"""
REMEASURE_DATES_MAX = 10
REMEASURE_AHEAD_S = 366 * 86400
REMEASURE_TIMEOUT_S, REMEASURE_TIMEOUT_MAX = 300, 3600
REMEASURE_LABEL_MAX = 80
REMEASURE_VALUE_MAX = 200
REMEASURE_LATE_S = 3600      # oltre, il risultato dice il ritardo (il PC era spento)


def parse_whens(raw, t=None):
    """Le date di --at in epoche, in ordine e senza doppioni; esce col motivo."""
    import datetime as dt
    t, out = int(t or now()), set()
    for w in str(raw or "").split(","):
        w = w.strip()
        m = re.fullmatch(r"(\d{1,4})([mhd])", w)
        try:
            if m:
                at = t + int(m.group(1)) * {"m": 60, "h": 3600, "d": 86400}[m.group(2)]
            elif re.fullmatch(r"\d\d:\d\d", w):   # la prossima volta che sono le HH:MM
                d = dt.datetime.fromtimestamp(t).replace(hour=int(w[:2]), minute=int(w[3:]), second=0, microsecond=0)
                at = int((d if d.timestamp() > t else d + dt.timedelta(days=1)).timestamp())
            elif re.fullmatch(r"\d{4}-\d\d-\d\d([T ]\d\d:\d\d)?", w):
                at = int(dt.datetime.fromisoformat(w).timestamp())
            else:
                raise ValueError(w)
        except ValueError:
            sys.exit(M("tasks.remeasure_bad_at", value=w[:40]))
        if not t < at <= t + REMEASURE_AHEAD_S:
            sys.exit(M("tasks.remeasure_past", value=w[:40]))
        out.add(at)
    if len(out) > REMEASURE_DATES_MAX:
        sys.exit(M("tasks.remeasure_many", n=REMEASURE_DATES_MAX))
    return sorted(out)


def _measured(rc, tail):
    """(stato, valore): l'ultima riga stampata, o l'uscita se non ha stampato niente. Un comando che non parte (126, 127, uno script
    che python non trova) o scade (124) non ha misurato niente."""
    lines = [" ".join(x.split()) for x in (tail or "").splitlines() if x.strip()]
    value = (lines[-1] if lines else f"exit {rc}")[:REMEASURE_VALUE_MAX]
    off = rc in (124, 126, 127) or (rc == 2 and re.match(r"\S*python\S*: can't open file", value))
    return "held" if rc == 0 else "unmeasured" if off else "broken", value


def _measure(cmd, cwd, timeout_s):
    # non run_check: un lavoro chiuso non torna «in verifica» mentre lo si rimisura
    if not os.path.isdir(cwd):
        return 127, f"{cwd}: no such folder"
    return _run_check({"check": {"cmd": "nice -n 19 sh -c " + shlex.quote(cmd), "cwd": cwd, "timeout_s": timeout_s}})


def remeasure_add(con, tid, whens, cmd=None, cwd=None, label=None, timeout_s=None, before=None):
    """Scrive una riga per data. `before`: (rc, coda) appena presi, per non rifare il controllo di `task done`. Torna le righe."""
    chk = _contract_task(get_task(con, tid)).get("check") or {}
    own = cmd is None
    if own:
        cmd, cwd = chk.get("cmd"), chk.get("cwd") or _contract_task(get_task(con, tid))["where"]["project"]
        if not cmd:
            sys.exit(M("tasks.remeasure_no_check", task=tid))
    timeout_s = timeout_s or (int(chk.get("timeout_s") or 0) if own else 0) or REMEASURE_TIMEOUT_S
    rc, tail = before or _measure(cmd, cwd, timeout_s)
    state, value = _measured(rc, tail)
    if state == "unmeasured":   # un comando sbagliato si scopre adesso, non fra una settimana
        sys.exit(M("tasks.remeasure_cannot", why=value))
    t = now()
    for at in whens:
        con.execute("DELETE FROM remeasures WHERE task=? AND at=? AND cmd=? AND state='waiting'", (tid, at, cmd))
        con.execute("INSERT INTO remeasures (task, at, label, cmd, cwd, timeout_s, before_, before_rc, state, created_at) VALUES (?,?,?,?,?,?,?,?,'waiting',?)",
                    (tid, at, label, cmd, str(cwd), timeout_s, value, rc, t))
    con.commit()
    return value, rc


def _remeasure_row(r):
    return {"task": r["task"], "at": int(r["at"]), "label": r["label"], "state": r["state"], "before": r["before_"], "value": r["value"], "measured_at": r["measured_at"]}


def remeasures(con, tid=None):
    rows = con.execute("SELECT * FROM remeasures" + (" WHERE task=?" if tid else "") + " ORDER BY at, n", (tid,) if tid else ()).fetchall()
    return [_remeasure_row(r) for r in rows]


def remeasures_by_task(con, ids):
    """{lavoro: le sue rimisure} per i dati dei Lavori: mai il comando."""
    out, want = {}, set(ids)
    for x in remeasures(con) if con is not None and want else []:
        if x["task"] in want:
            out.setdefault(x["task"], []).append({k: v for k, v in x.items() if k != "task"})
    return out


def _recap_day(t):
    """Il recap esce alle recap.cron_time: quello misurato dopo va nel recap di domani."""
    g = time.localtime(t)
    late = time.strftime("%H:%M", g) >= str((_cfg()[1].get("recap") or {}).get("cron_time") or "20:00")
    return time.strftime("%Y-%m-%d", time.localtime(time.mktime((g.tm_year, g.tm_mon, g.tm_mday + late, 12, 0, 0, 0, 0, -1))))


def remeasure_run(con, now_=None):
    """Il giro della guardia: le rimisure arrivate alla data, anche quelle passate a PC spento. Lo stesso comando dello stesso lavoro
    con piu' date gia' passate gira una volta sola e avvisa una volta. Se il giro muore a meta', la riga aspetta ancora."""
    t = int(now_ or now())
    groups, out = {}, []
    for r in con.execute("SELECT * FROM remeasures WHERE state='waiting' AND at<=? ORDER BY at, n", (t,)).fetchall():
        groups.setdefault((r["task"], r["cmd"], r["cwd"]), []).append(r)
    for (tid, cmd, cwd), rows in groups.items():
        rc, tail = _measure(cmd, cwd, int(rows[-1]["timeout_s"]))
        state, value = _measured(rc, tail)
        at = max(t, now()) if now_ is None else t
        n = sum(con.execute("UPDATE remeasures SET state=?, value=?, rc=?, measured_at=? WHERE n=? AND state='waiting'", (state, value, rc, at, r["n"])).rowcount for r in rows)
        if not n:   # tolte con --cancel mentre girava
            con.commit()
            continue
        last = rows[-1]
        late = at - int(last["at"])
        text = M("tasks.remeasure_" + state, name=last["label"] or tid, before=last["before_"], when=_hm(last["created_at"]), value=value)
        if late > REMEASURE_LATE_S:
            text += " " + M("tasks.remeasure_late", h=round(late / 3600))
        con.execute("INSERT INTO steps (task, at, by_, kind, text, next) VALUES (?,?,NULL,'remeasure',?,NULL)", (tid, at, text[:500]))
        con.commit()
        if state == "held":
            exe = _cm_bin()
            if exe is not None:
                try:
                    subprocess.run([exe, "recap", "add", "--kind", "remeasure", f"{tid}: {text}" if last["label"] else text, "--date", _recap_day(at)],
                                   stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
                except (OSError, subprocess.SubprocessError):
                    pass
        else:
            row = con.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
            if row is not None:
                _tell(row, f"{tid}: {text} " + M("tasks.remeasure_do", task=tid))
        out.append({"task": tid, "state": state, "text": text})
    return out


def remeasure_cli(con, args, as_json):
    if _flag(args, "--run"):   # interno, della guardia
        import fcntl
        lock = open(str(db_path()) + ".remeasure.lock", "a")
        try:   # un giro alla volta: quello di prima puo' essere ancora dentro una misura lunga
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return 0
        lines = [f"{x['task']}: {x['state']} — {x['text']}" for x in remeasure_run(con)]
        if lines and "--log" in args:
            _resettle_log("\n".join(lines), "remeasure")
        if lines:
            print("\n".join(lines))
        return 0
    if _flag(args, "--list"):
        rows = remeasures(con, args[0] if args else None)
        if as_json:
            print(json.dumps(rows, ensure_ascii=False))
        else:
            for x in rows:
                got = f"{_hm(x['measured_at'])}: {x['value']}" if x["measured_at"] else ""
                print(f"{x['state']:<11} {_hm(x['at'])}  {x['task']}" + (f" · {x['label']}" if x["label"] else "") + f"  [{x['before']}]" + (f" → {got}" if got else ""))
        return 0
    if _flag(args, "--cancel"):
        if len(args) != 1:
            sys.exit("usage: task remeasure ID --cancel")
        get_task(con, args[0])
        n = con.execute("DELETE FROM remeasures WHERE task=? AND state='waiting'", (args[0],)).rowcount
        con.commit()
        print(M("tasks.remeasure_cancelled", task=args[0], n=n))
        return 0
    at, cmd, label, to = _opt(args, "--at"), _opt(args, "--cmd"), _opt(args, "--label"), _opt(args, "--timeout")
    if len(args) != 1 or not at:
        sys.exit("usage:" + REMEASURE_DOC.rstrip())
    if to is not None and not (to.isdigit() and 1 <= int(to) <= REMEASURE_TIMEOUT_MAX):
        sys.exit(f"task remeasure: --timeout wants seconds, 1-{REMEASURE_TIMEOUT_MAX}")
    if cmd is not None and not cmd.strip():
        sys.exit("task remeasure: --cmd is empty")
    label = " ".join(label.split())[:REMEASURE_LABEL_MAX] if label else None
    get_task(con, args[0])
    whens = parse_whens(at)
    before, rc = remeasure_add(con, args[0], whens, cmd, os.getcwd() if cmd is not None else None, label or None, int(to) if to else None)
    print(remeasure_said(args[0], whens, before, rc))
    return 0


def remeasure_said(tid, whens, before, rc):
    return M("tasks.remeasure_set", task=tid, when=", ".join(_hm(x) for x in whens), before=before) + ("" if rc == 0 else " " + M("tasks.remeasure_red_now", rc=rc))
