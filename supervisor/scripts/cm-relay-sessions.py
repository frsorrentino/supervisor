# Part of cm-relay.py: the master's suggestions, today's usage, closing sessions from the app, kill and stop, the waits and the cards.
# Not a module of its own: cm-relay.py executes this file in its own namespace, at this point of its body, so the
# names here share globals with cm-relay.py (the tests patch them there). A comment, not a docstring: a docstring
# here would become cm-relay.py's __doc__. Split out on 24/11/2026 so that no file of the plugin is over the
# 256 KiB the plugin directory reads (supervisor-relay-256kb-24-11); the code is unchanged.

# ------------------------------------------------------------------ 1.84 (24/10): suggerimenti, quota di oggi, chiusure
def suggestions_list(now):
    """1.84: i suggerimenti della master (cm-suggest.py) per /state.suggestions; [] se non ce ne sono."""
    try:
        return _load("cm-suggest").for_state(int(now))
    except Exception:   # noqa: BLE001 — un extra: mai bloccare la push
        return []


def suggestions_7d_of(now):
    """1.164 (27/11/2026, supervisor-suggest-accettati-27-11): gli esiti dei suggerimenti degli ultimi 7 giorni per
    /state.suggestions_7d, gli stessi numeri di kpi_suggestions_7d dell'op kpi (cm-kpi). Il manutentore alle 21:18: «la
    percentuale non si aggiorna in tempo reale»; i numeri stavano solo nell'op kpi, che l'app rilegge al piu' ogni 5 minuti. In ogni
    push, la percentuale della home cambia alla push che segue un Accetta o una scelta, su ogni dispositivo. None se la
    storia non si legge: allora la chiave resta fuori."""
    try:
        return _kpi().kpi_suggestions_7d(int(now), (_load("cm-suggest").load() or {}).get("history"))
    except Exception:   # noqa: BLE001 — un extra: mai bloccare la push
        return None


def suggestion_act(cmd, arg):
    """1.84 (24/10, scheda «Suggerimenti della master»): `arg` = l'id, `action` accept | later | never. accept manda il
    prompt della voce alla master come un prompt dall'app, con l'etichetta «dai suggerimenti», e toglie la voce; later
    la nasconde fino al giro dopo della master; never non la ripropone piu'. 1.88 (27/10): choose con `choice`, una
    delle `options` della voce, manda il prompt con la scelta ({choice} nel prompt, o «Scelta: …» in fondo) e toglie la
    voce; discuss manda «Parliamone, senza farlo: <testo>» e la voce resta. 1.172 (02/12/2026): una voce heads_up (la nota
    «✦ Heads up» di una sessione) va a quella sessione, non alla master: accept col rimedio, discuss con la nota."""
    action, choice = str(cmd.get("action") or "").strip(), cmd.get("choice")
    code, hit = _load("cm-suggest").act(str(arg or "").strip(), action, choice=None if choice is None else str(choice))
    if code == "bad_action":
        return False, M("relay.cmd_suggestion_bad_action", action=action or "?")
    if code == "gone":   # 1.87 (27/10): tolto con suggest clear o scaduto mentre la scheda era sul telefono
        return True, M("relay.cmd_suggestion_gone")
    if code == "bad_choice":
        return False, M("relay.cmd_suggestion_bad_choice", choice=str(choice or ""))
    if code == "needs_choice":
        return False, M("relay.cmd_suggestion_needs_choice", options=", ".join(map(str, hit.get("options") or [])))
    row = {"id": hit["id"], "key": hit.get("key"), "kind": hit.get("kind"), "source": hit.get("source") or "master", "action": code, "by": cmd.get("by")}
    if code == "chosen":
        row["choice"] = choice
    ledger_write("suggestion", **row)
    if code == "hidden":
        return True, M("relay.cmd_suggestion_later")
    if code == "never":
        return True, M("relay.cmd_suggestion_never")
    prompt = str(hit.get("prompt") or "")
    note = str(hit.get("tmux") or "") if hit.get("kind") == "heads_up" else ""   # 1.172: la sessione della nota
    if code == "chosen":
        prompt = prompt.replace("{choice}", str(choice)) if "{choice}" in prompt else prompt + " " + M("relay.suggestion_choice", choice=choice)
    elif code == "discussed":
        prompt = (M("suggest.heads_up_discuss", note=str(hit.get("text") or "")) if note
                  else M("relay.suggestion_discuss") + " " + str(hit.get("text") or ""))
    master = str((CFG.get("workspace") or {}).get("root_session_name") or "master")
    to = note or master
    rc, out = relay_talk(to, prefix_for(cmd, to) + " " + M("relay.suggestion_label") + " " + prompt, "--no-wait")
    if rc != 0:
        # 26/11/2026 (supervisor-issue4-osservazioni-26-11): accettato con la master chiusa, talk rispondeva «sessione master inesistente»
        # e il suggerimento era gia' tolto: perso (#4). Torna nella lista, e il messaggio dice di riaprire la master
        if code in ("accepted", "chosen"):
            _load("cm-suggest").restore(hit)
        if not note and not is_live(master):
            return False, M("relay.cmd_suggestion_master_closed", name=master)
        return False, (out.splitlines() or ["talk failed"])[0]
    name = str(hit.get("session") or note)
    if saved_in_inbox(out):
        return True, M("relay.cmd_suggestion_inbox_to", name=name) if note else M("relay.cmd_suggestion_inbox")
    aw = read_json(rdir() / "awaiting.json", {}); aw[to] = int(time.time()); write_json(rdir() / "awaiting.json", aw)
    if note:
        return True, M("relay.cmd_suggestion_discussed_to" if code == "discussed" else "relay.cmd_suggestion_sent_to", name=name)
    return True, M({"chosen": "relay.cmd_suggestion_chosen", "discussed": "relay.cmd_suggestion_discussed"}.get(code, "relay.cmd_suggestion_sent"))


USAGE_CACHE_S = 180


def _midnight(now):
    t = time.localtime(now)
    return int(time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1)))


def usage_today(rows, now):
    """1.84 (24/10, B5): [{session, account, tokens, share}] — i token di oggi (dalla mezzanotte locale) di ogni
    sessione, letti dalle trascrizioni di ogni account (anche le sessioni chiuse oggi, la master e i loro subagenti), e
    la loro quota sul totale dell'account (0..1). Conta input, output e cache come li scrive l'API (usage di ogni
    messaggio, un messaggio una volta sola). Incrementale: rdir()/usage-today.json tiene per ogni file dove si era
    arrivati, e il conto si rifà al piu' ogni USAGE_CACHE_S; dal giorno dopo si riparte. Non e' esatto al token: le
    sessioni su un altro host non ci sono."""
    now = int(now)
    day0 = _midnight(now)
    cpath = rdir() / "usage-today.json"
    cache = read_json(cpath, {}) or {}
    if cache.get("day") != day0:
        cache = {"day": day0, "files": {}}
    if now - int(cache.get("at") or 0) >= USAGE_CACHE_S or not cache.get("out"):
        since = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(day0))
        files = cache["files"]
        for acc, a in (CFG.get("accounts") or {}).items():
            base = Path(cm.expand(a.get("config_dir") or "~/.claude")) / "projects"
            try:
                found = [p for p in base.glob("*/*.jsonl")] + [p for p in base.glob("*/*/subagents/*.jsonl")]
            except OSError:
                continue
            for p in found:
                if not cm.transcript_in_scope(CFG, p):   # 12/11 (supervisor-ambito-sessioni-12-11): solo l'ambito
                    continue
                try:
                    st = p.stat()
                except OSError:
                    continue
                if st.st_mtime < day0:
                    continue
                k = str(p)
                f = files.get(k) or {"acc": acc, "off": 0, "tokens": 0, "last": "", "cwd": "",
                                     "sid": p.parent.parent.name if p.parent.name == "subagents" else p.stem}
                if st.st_size < f["off"]:
                    f.update(off=0, tokens=0, last="")
                if st.st_size > f["off"]:
                    try:
                        end = core.line_end(p, f["off"], st.st_size)
                        lines = core.lines_of(p, max(0, f["off"] - 1), end) if end > f["off"] and os.access(p, os.R_OK) else ()
                    except OSError:
                        continue
                    for line in lines:   # 31/12: una riga alla volta, mai la conversazione intera in memoria
                        if not f["cwd"] and b'"cwd"' in line:
                            try:
                                f["cwd"] = str(json.loads(line).get("cwd") or "")
                            except ValueError:
                                pass
                        if b'"usage"' not in line:
                            continue
                        try:
                            d = json.loads(line)
                        except ValueError:
                            continue
                        if str(d.get("timestamp") or "") < since:
                            continue
                        msg = d.get("message") or {}
                        u = msg.get("usage") if isinstance(msg, dict) else None
                        if not isinstance(u, dict):
                            continue
                        mid = str(msg.get("id") or d.get("requestId") or "")
                        if mid and mid == f["last"]:
                            continue   # lo stesso messaggio scritto a pezzi: un blocco per riga, lo stesso usage
                        f["last"] = mid
                        f["tokens"] += sum(int(u.get(x) or 0) for x in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
                    f["off"] = end
                files[k] = f
        by_sid = {r.get("session_id"): S.short_name(r.get("name") or r.get("tmux") or "", prefixes()) for r in rows or [] if r.get("session_id")}
        tot, per = {}, {}
        for f in files.values():
            if not f.get("tokens"):
                continue
            name = by_sid.get(f["sid"]) or (os.path.basename(f["cwd"].rstrip("/")) if f.get("cwd") else "") or f["sid"][:8]
            per[(name, f["acc"])] = per.get((name, f["acc"]), 0) + f["tokens"]
            tot[f["acc"]] = tot.get(f["acc"], 0) + f["tokens"]
        cache["out"] = [{"session": n, "account": acc, "tokens": t, "share": round(t / tot[acc], 3) if tot.get(acc) else 0}
                        for (n, acc), t in sorted(per.items(), key=lambda kv: (-kv[1], kv[0]))]
        cache["at"] = now
        write_json(cpath, cache)
    return list(cache.get("out") or [])


CLOSED_KEEP_S = 7 * 86400   # 1.84: per quanto resta il salvataggio di una sessione chiusa dall'app
BG_SHELLS = ("bash", "sh", "zsh", "dash", "fish")


def closed_dir():
    return Path(cm.expand(CFG["state_dir"])) / "closed"


def closed_file(tm):
    return closed_dir() / f"{re.sub(r'[^A-Za-z0-9_.:-]', '_', tm)}.json"


def closed_saved(now=None):
    """1.84: {tmux: salvataggio} delle sessioni chiuse dall'app (op close, /exit) negli ultimi CLOSED_KEEP_S; i piu'
    vecchi vanno via."""
    now = float(now or time.time())
    out = {}
    d = closed_dir()
    if not d.is_dir():
        return out
    for f in d.glob("*.json"):
        rec = read_json(f, None)
        if not isinstance(rec, dict) or now - float(rec.get("closed_at") or 0) > CLOSED_KEEP_S:
            f.unlink(missing_ok=True)
            continue
        if rec.get("tmux"):
            out[rec["tmux"]] = rec
    return out


def git_dirty(cwd):
    """(dirty_n, i primi DIRTY_MAX percorsi) da `git status --porcelain`, senza il riepilogo di supervisor (core.git_changes);
    (None, None) fuori da git o se git non risponde."""
    rows = core.git_changes(cwd) if cwd and os.path.isdir(cwd) else None
    if rows is None:
        return None, None
    paths = [ln[3:].strip() for ln in rows if len(ln) > 3]
    return len(paths), paths[:S.DIRTY_MAX]


def _children(pid):
    """I processi figli di pid: [(pid, nome del comando)]; [] se non si leggono (Linux e macOS: cm-proc)."""
    return _cm_proc().children(pid)


def _cmdline(pid):
    """Gli argomenti del processo pid; [] se non si leggono."""
    return _cm_proc().argv(pid)


def statusline_cmds(cwd=None):
    """28/10: i comandi della barra di stato (statusLine.command) nelle impostazioni degli account e del progetto."""
    files = [Path(cm.expand(a.get("config_dir") or "")) / "settings.json" for a in (CFG.get("accounts") or {}).values() if a.get("config_dir")]
    if cwd:
        files += [Path(cwd) / ".claude" / "settings.json", Path(cwd) / ".claude" / "settings.local.json"]
    out = set()
    for f in files:
        sl = (read_json(f, {}) or {}).get("statusLine") if f.is_file() else None
        if isinstance(sl, dict) and isinstance(sl.get("command"), str) and sl["command"].strip():
            out.add(sl["command"].strip())
    return out


def background_of(row):
    """1.84: la sessione ha un lavoro in sottofondo — un Bash in background o un processo figlio di una shell: fra i
    figli del processo claude una shell (i server MCP sono node o python, non shell). 23/11: anche per le sessioni su
    win, dalle shell figlie che porta lo stato dell'host (remote_background_pids).
    28/10: la barra di stato non conta — Claude Code la lancia ogni pochi secondi come «/bin/sh -c <statusLine.command>»,
    e la chiusura falliva a caso."""
    return bool(background_pids(row))


# 23/11 (supervisor-chiusura-remota-23-11): su win le shell degli strumenti di Claude Code si riconoscono dalla riga di
# comando — il Bash parte con «bash.exe -c "source …/shell-snapshots/snapshot-bash-…"», il PowerShell con «cmd.exe /d /s
# /c "chcp 65001 & powershell … $env:CLAUDE_CODE_SHELL_LAUNCHER_SCRIPT"». Le altre shell figlie non sono sottofondo: la
# barra di stato («bash.exe -c "<statusLine.command>"», ogni pochi secondi) e i server MCP («cmd.exe /d /s /c "npx …"»).
# Visti il 23/11 su Claude Code 2.1.329 per Windows.
WIN_TOOL_SHELL = ("/shell-snapshots/", "CLAUDE_CODE_SHELL_LAUNCHER_SCRIPT")


def remote_background_pids(row):
    """I pid del sottofondo di una sessione di un altro host, dalle shell figlie che porta lo stato dell'host (`shells`
    della riga, cm-remote.ps1); [] con l'aiutante di prima."""
    out = []
    for c in row.get("shells") or []:
        cmd = str(c.get("cmd") or "").replace("\\", "/")
        try:
            k = int(c.get("pid") or 0)
        except (TypeError, ValueError):
            continue
        if k > 0 and any(m in cmd for m in WIN_TOOL_SHELL):
            out.append(k)
    return out


def kill_background(row, pids):
    """«Chiudi comunque»: ferma i lavori in sottofondo. Qui SIGTERM; su un altro host (04/11 ne restava fuori)
    `taskkill /T /F`, l'albero intero (la release in wsl.exe sotto il bash.exe), e solo se quel pid e' ancora figlio
    del processo claude della sessione: il pid viene da uno stato di fino a un minuto prima."""
    if not pids:
        return
    host = row.get("host")
    if not host or host == "local":
        for k in pids:
            try:
                os.kill(k, signal.SIGTERM)
            except OSError:
                pass
        return
    parent = int(row.get("pid") or 0)
    script = ("foreach ($k in @(%s)) { $p = Get-CimInstance Win32_Process -Filter \"ProcessId=$k\" -ErrorAction SilentlyContinue; "
              "if ($p -and [int]$p.ParentProcessId -eq %d) { cmd /c \"taskkill /T /F /PID $k >nul 2>&1\" } }"
              % (",".join(str(int(k)) for k in pids), parent))
    try:
        rc, _, err = _hosts_mod().adapter(host).exec(script, timeout=60)
        if rc != 0:
            log(f"sottofondo di {row.get('name')} su {host} non fermato: rc {rc} {S.one_line(err or '')[:160]}")
    except Exception as e:   # noqa: BLE001 — host spento o trasporto caduto: la chiusura armata va avanti lo stesso
        log(f"sottofondo di {row.get('name')} su {host} non fermato: {S.one_line(str(e))[:160]}")


def background_pids(row):
    """I pid delle shell figlie del processo claude che sono lavoro in sottofondo (vedi background_of); [] se non ce ne
    sono. 04/11: «Chiudi comunque» le ferma. 23/11: su un altro host da `shells` (remote_background_pids)."""
    pid = row.get("pid")
    if row.get("host") and row.get("host") != "local":
        return remote_background_pids(row)
    if not pid:
        return []
    shells = [k for k, name in _children(pid) if name in BG_SHELLS]
    if not shells:
        return []
    sls = statusline_cmds(row.get("cwd"))
    out = []
    for k in shells:
        argv = _cmdline(k)
        if " ".join(argv[2:]).strip() in sls or cc_helper(argv):
            continue
        out.append(k)
    return out


# 21/12/2026 (issue #6 e #7, dal Mac di un collega: «Salva e chiudi» non chiudeva mai). In una cartella git Claude Code
# lancia il demone fsmonitor del suo repo ombra (bash-edit-diff) sotto una shell che lo ferma quando si chiude lo stdin di
# claude: «/bin/sh -c 'exec 3<&0; "$@" & watcher=$!; (read -r _ <&3; kill 0) & …' sh git … fsmonitor--daemon run», viva
# quanto la sessione. Contata come sottofondo, la sessione non era mai chiudibile. Si escludono solo questi aiutanti
# riconosciuti: una shell qualunque resta sottofondo (un lavoro vero non si chiude per sbaglio).
CC_HELPER_MARKS = ("exec 3<&0; \"$@\" & watcher=$!", "fsmonitor--daemon")


def cc_helper(argv):
    """Se la shell (i suoi argomenti) e' un aiutante interno di Claude Code e non un lavoro in sottofondo."""
    line = " ".join(str(a) for a in argv or ())
    return any(m in line for m in CC_HELPER_MARKS)


def close_check(name, rows, allow_attached=False, fresh_awaiting=None):
    """1.84: {name, closable, blocked_by, save} per una sessione (nome dello stato). blocked_by: busy, question,
    background, gone (non e' viva) o null. save: {outcome, next, session_id, dirty_n, dirty}, solo per una
    chiudibile.
    20/11/2026 (supervisor-chiudi-attaccate-20-11; il maintainer alle 16:46: «perché la sessione non si chiude?»): una sessione
    aperta al PC non blocca piu' la chiusura. Come `supervisor close` dal 07/10, se e' ferma si chiude chiudendo la sua
    scheda; al lavoro, con una domanda o col sottofondo resta come le altre (after, force). Dalla 1.84 «attached» la
    bloccava in ogni modo e dal telefono nessuna sessione con la finestra aperta si poteva chiudere. allow_attached resta
    per chi lo passa (/exit), senza effetto.
    02/12/2026 (sup-chiusure-rapide-02-12): `fresh_awaiting` (l'insieme di awaiting() calcolato adesso) al posto dello stato
    dell'ultima push, che dopo lo stop del turno dice ancora «al lavoro» finche' la push dopo non lo rifa'."""
    tm = tmux_of(name)
    row = next((r for r in rows if (r.get("tmux") or r.get("name")) == tm), None)
    if not row:
        return {"name": name, "closable": False, "blocked_by": "gone", "save": None}, None
    info = last_sessions().get(name) or {}
    state = info.get("state") if fresh_awaiting is None else ("awaiting" if tm in fresh_awaiting else None)
    if row.get("waiting") or row.get("status") == "waiting":
        why = "question"
    elif row.get("status") == "busy" or state in ("busy", "awaiting"):
        why = "busy"
    elif background_of(row):
        why = "background"
    else:
        why = None
    out = {"name": name, "closable": why is None, "blocked_by": why}
    if why is None:
        n, dirty = git_dirty(row.get("cwd")) if not row.get("host") or row.get("host") == "local" else (None, None)
        # next: il primo seguito dell'ultimo esito (next_steps), altrimenti il prossimo del recap — 24/10: quello del
        # recap poteva essere di giorni prima
        steps = [x.get("text") for x in info.get("next_steps") or [] if x.get("text")]
        out["save"] = {"outcome": ((info.get("outcome") or {}).get("short")) or None, "next": (steps[0] if steps else info.get("next")) or None,
                       "session_id": row.get("session_id") or None, "dirty_n": n, "dirty": dirty}
    else:
        out["save"] = None
    return out, row


def close_duplicate(cmd, arg):
    """1.174 (08/12/2026, supervisor-doppioni-08-12; l'utente: «eventuale tasto di chiusura doppione in elenco sessioni»): op
    close_duplicate, arg il nome. Chiude subito (come «Chiudi subito», senza passaggio di consegne: la conversazione resta
    nell'originale) una sessione che `sessions` segna come doppione, rifacendo il controllo adesso. Mai quella attaccata
    (si chiude dalla sua finestra), mai quella col nome giusto per la sua cartella."""
    name = S.one_line(str(arg or "")).strip()
    if not name:
        return False, M("relay.cmd_dup_none")
    rows = _json_cmd("sessions", "--json") or []
    tm = tmux_of(name)
    row = next((r for r in rows if (r.get("tmux") or r.get("name")) == tm and r.get("status") != "dead"), None)
    if row is None:
        return False, M("relay.cmd_dup_gone", name=name)
    mod = sessions_mod()
    original = mod.duplicates(rows).get(tm)
    if not original:
        return False, M("relay.cmd_dup_not", name=name)
    if mod.expected_name(row) == tm:
        return False, M("relay.cmd_dup_right_name", name=name)
    if row.get("attached"):
        return False, M("relay.cmd_dup_attached", name=name)
    chk, _ = close_check(name, rows)
    why = close_now(name, row, chk, cmd.get("by"))
    if why:
        return False, M("relay.cmd_dup_kept", name=name, why=why)
    push_async("close")
    return True, M("relay.cmd_dup_closed", name=name, original=S.short_name(original, prefixes()))


def close_names(arg, session):
    names = [S.one_line(x).strip() for x in str(arg or session or "").split(",")]
    return [x for x in dict.fromkeys(names) if x][:20]


def close_preview(cmd, arg, session=""):
    """1.84 (24/10, B4): op close_preview, solo lettura — per ogni sessione di `arg` («nome1,nome2») cosa verra'
    salvato e cosa impedisce la chiusura. Il testo e' il JSON {sessions: [...]}."""
    names = close_names(arg, session)
    if not names:
        return False, M("relay.cmd_close_none")
    rows = _json_cmd("sessions", "--json") or []
    # 02/12 (sup-chiusure-rapide-02-12): `modes`, i `when` di op close che questo relay accetta (immediate dalla 1.170)
    return True, json.dumps({"sessions": [close_check(n, rows)[0] for n in names], "modes": list(CLOSE_WHEN)}, ensure_ascii=False)


def save_closed(chk, row, by):
    """Il salvataggio di una sessione prima di chiuderla: <state_dir>/closed/<tmux>.json."""
    tm = row.get("tmux") or row.get("name")
    rec = dict(chk["save"] or {}, name=chk["name"], tmux=tm, cwd=row.get("cwd") or "", account=row.get("account") or "",
               closed_at=int(time.time()), by=by or None)
    write_json(closed_file(tm), rec)
    return rec


CLOSE_WHEN = ("now", "after", "force", "immediate")   # 02/12: immediate = «Chiudi subito»
CLOSE_FORCE_S = 180   # «Chiudi comunque»: il tempo massimo del passaggio di consegne, poi si chiude lo stesso
CLOSE_ARMED_MAX_S = 24 * 3600   # una chiusura armata che non scatta in un giorno si lascia cadere
CLOSE_NOW_WAIT_S = 2   # 02/12: «Chiudi subito»: al piu' 2 s perche' il turno compaia a schermo, poi Esc (interrupt aspetta 5 s che si fermi)
_CLOSE_LOCK = threading.Lock()


def close_force_s():
    """02/12/2026 (sup-chiusure-rapide-02-12): il tempo massimo del passaggio di consegne prima di chiudere, close.save_timeout_s
    della configurazione (la stessa chiave di `supervisor close` dal PC); senza, CLOSE_FORCE_S. Mai sotto i 30 s."""
    try:
        v = float((CFG.get("close") or {}).get("save_timeout_s") or 0)
    except (TypeError, ValueError):
        v = 0.0
    return int(v) if v >= 30 else CLOSE_FORCE_S


def close_armed_path():
    return rdir() / "close-armed.json"


def close_armed():
    """04/11 (supervisor-chiudi-esito-04-11): le chiusure armate dall'app, {tmux: {name, mode, at, by, deadline,
    session_id}}. mode after = appena la sessione si ferma; force = dopo il passaggio di consegne o alla scadenza."""
    d = read_json(close_armed_path(), {})
    return d if isinstance(d, dict) else {}


CLOSE_FAILED_S = 3600   # 1.169: per quanto lo stato dice che una chiusura armata non e' riuscita


def close_failed_path():
    return rdir() / "close-failed.json"


def close_failed(now=None):
    """1.169 (30/11/2026, issue #5 dal Mac di un collega: «Salva e chiudi» non chiudeva una sessione con la finestra aperta e
    all'app non arrivava niente, close_tick lo scriveva solo in relay.log): le chiusure armate non riuscite dell'ultima ora,
    {tmux: {name, at, reason}}. Escono con una chiusura nuova di quella sessione o dopo CLOSE_FAILED_S."""
    now = float(now or time.time())
    d = read_json(close_failed_path(), {})
    return {k: v for k, v in (d.items() if isinstance(d, dict) else ()) if isinstance(v, dict) and now - float(v.get("at") or 0) < CLOSE_FAILED_S}


def close_failed_set(tm, n, why, now):
    """La frase di `supervisor close` senza il suo prefisso, in una riga."""
    d = close_failed(now)
    reason = S.one_line(re.sub(r"^\s*supervisor close:\s*", "", str(why or "")))[:240].strip()
    d[tm] = {"name": n, "at": int(now), "reason": reason or None}
    write_json(close_failed_path(), d)


def close_failed_clear(tm):
    d = read_json(close_failed_path(), {})
    if isinstance(d, dict) and tm in d:
        d.pop(tm)
        write_json(close_failed_path(), d)


def close_failed_of(rows, now=None):
    """1.169: {nome dello stato: {at, reason}} per state.sessions[].close_failed, solo per le sessioni vive e non di nuovo in
    chiusura (allora vale `closing`)."""
    name = lambda r: S.short_name(r.get("name") or r.get("tmux") or "", prefixes())  # noqa: E731 — come closing_of
    by_tm = {(r.get("tmux") or r.get("name")): name(r) for r in rows or []}
    armed = close_armed()
    return {by_tm[tm]: {"at": f.get("at"), "reason": f.get("reason")} for tm, f in close_failed(now).items() if tm in by_tm and tm not in armed}


def close_one(n, row, chk, by, armed=None, handoff=None, timing=None):
    """Chiude una sessione chiudibile: salva lo stato, `supervisor close`, una riga nel ledger. → None, o il motivo.
    19/11 (1.155): `handoff` = {file, reason} del salvataggio prima della chiusura; senza, closed.handoff false.
    02/12 (sup-chiusure-rapide-02-12): `timing` va nella riga del ledger (cmd_at, asked_at, ended_at, late, nothing: le fasi
    per `relay closes`); armed immediate su un altro host chiude con --force, anche al lavoro."""
    rec = save_closed(chk, row, by)
    rec.update(handoff=bool((handoff or {}).get("file")), handoff_file=(handoff or {}).get("file") or None, reason=(handoff or {}).get("reason") or None)
    write_json(closed_file(rec["tmux"]), rec)
    if armed == "immediate" and row.get("host") and row.get("host") != "local":
        rc, out = run_cm("close", row.get("tmux") or row.get("name"), "--subito", "--force")
    else:
        # 19/11: il salvataggio lo fa il relay prima. 01/01/2027 (supervisor-observe-01-01, nota e9638e33): «Chiudi subito» vale anche
        # con una domanda a video e la finestra aperta, che `supervisor close` da solo rifiuta
        rc, out = run_cm("close", row.get("tmux") or row.get("name"), "--subito", *(["--question"] if armed == "immediate" else []))
    if rc != 0:
        closed_file(rec["tmux"]).unlink(missing_ok=True)
        return (out.strip().splitlines() or ["close failed"])[0].strip()
    ledger_write("closed-from-app", session=rec["tmux"], session_id=rec.get("session_id") or "", by=by, dirty_n=rec.get("dirty_n"),
                 **({"armed": armed} if armed else {}), handoff=rec["handoff"], **(timing or {}))
    close_failed_clear(rec["tmux"])
    return None


def close_now(n, row, chk, by, now=None):
    """02/12/2026 (sup-chiusure-rapide-02-12; il maintainer alle 17:49: «un tasto di chiusura rapida che invii immediatamente il
    segnale di chiusura al terminale»): «Chiudi subito». Esc al turno in corso (interrupt), il sottofondo fermato, una
    chiusura armata della stessa sessione tolta, poi `supervisor close` subito: niente passaggio di consegne. Una domanda
    aperta non ha bisogno di Esc (interrupt non lo manda a un dialogo): la chiusura la chiude con la sessione; su un altro
    host --force chiude anche al lavoro o su una domanda. Una sessione con la finestra aperta si chiude dalla sua scheda
    solo se ferma: dopo l'Esc si riprova una volta, 2 s dopo. → None, o il motivo."""
    tm = row.get("tmux") or row.get("name")
    with _CLOSE_LOCK:
        d = close_armed()
        if d.pop(tm, None) is not None:
            write_json(close_armed_path(), d)
        if chk["blocked_by"] == "busy":
            run_cm("interrupt", tm, "--wait", str(CLOSE_NOW_WAIT_S))
        kill_background(row, background_pids(row))
        chk = dict(chk, closable=True, blocked_by=None, save=chk.get("save") or {"outcome": None, "next": None,
                   "session_id": row.get("session_id") or None, "dirty_n": None, "dirty": None})
        timing = {"cmd_at": int(now or time.time())}
        why = close_one(n, row, chk, by, armed="immediate", timing=timing)
        if why and row.get("attached"):
            time.sleep(2)
            why = close_one(n, row, chk, by, armed="immediate", timing=timing)
        return why


def close_force_start(n, row, chk, by):
    """«Chiudi comunque»: ferma il turno (o la domanda) e i lavori in sottofondo, chiede un breve passaggio di consegne e
    arma la chiusura: scatta a fine di quel turno, o comunque dopo CLOSE_FORCE_S."""
    tm = row.get("tmux") or row.get("name")
    if chk["blocked_by"] in ("busy", "question"):
        run_cm("interrupt", tm, "--wait", "10")
    kill_background(row, background_pids(row))
    rc, _ = relay_talk(tm, M("relay.close_force_handoff"), "--no-wait")
    return rc == 0


def close_save_start(n, row):
    """1.155: «Salva e chiudi» su una sessione ferma: la richiesta del passaggio di consegne (cm-closesave.prompt)."""
    rc, _ = relay_talk(row.get("tmux") or row.get("name"), _load("cm-closesave").prompt(), "--no-wait")
    return rc == 0


def close_arm(n, row, mode, by, now):
    tm = row.get("tmux") or row.get("name")
    with _CLOSE_LOCK:
        d = close_armed()
        d[tm] = {"name": n, "mode": mode, "at": int(now), "by": by or None, "session_id": row.get("session_id") or "",
                 "deadline": int(now) + close_force_s() if mode in ("force", "save", "save_wait") else None}
        if row.get("host") and row.get("host") != "local":   # 02/12: per il guardiano, che copia il transcript di quell'host
            d[tm].update(host=row["host"], remote=row.get("remote_name") or str(row.get("name") or "").split(":", 1)[-1])
        write_json(close_armed_path(), d)
        close_failed_clear(tm)


def close_sessions(cmd, arg, session=""):
    """1.84 (24/10, B4 e ogni chiusura dall'app): op close — chiude solo le sessioni chiudibili, rifacendo i controlli
    adesso; prima di chiuderne una ne salva lo stato (esito, prossimo passo, file non committati, session_id, ora).
    Risponde con chi e' chiusa e chi no, col motivo. ok se almeno una e' chiusa.
    1.120 (04/11, supervisor-chiudi-esito-04-11, il maintainer: «l'invio a vuoto di chiudi quando la sessione è senza finestra»):
    `when` — now (o assente) come prima; after = una sessione occupata (al lavoro, con una domanda, con un lavoro in
    sottofondo) si chiude appena si ferma; force = «Chiudi comunque», confermato nell'app: ferma il turno e il sottofondo,
    chiede un breve passaggio di consegne e chiude a fine turno o dopo CLOSE_FORCE_S. ok anche se e' armata; il testo
    dice sempre l'esito, sessione per sessione."""
    when = str(cmd.get("when") or "now")
    if when not in CLOSE_WHEN:
        return False, M("relay.cmd_close_bad_when", when=S.one_line(when)[:20])
    # 1.155 (19/11, supervisor-chiudi-salva-19-11; l'utente alle 15:16: «Salva e chiudi» e «Chiudi senza salvare»): save
    # true = prima il passaggio di consegne (la sessione lo scrive se serve), poi la chiusura a fine di quel turno o alla
    # scadenza; una sessione occupata lo riceve appena si ferma. false o assente: come prima, closed.handoff false
    # 02/12 (sup-chiusure-rapide-02-12): when immediate = «Chiudi subito», senza passaggio di consegne: save non conta
    save = cmd.get("save") is True and when != "immediate"
    names = close_names(arg, session)
    if not names:
        return False, M("relay.cmd_close_none")
    rows = _json_cmd("sessions", "--json") or []
    done, armed, kept, notes, now = [], [], [], [], time.time()
    for n in names:
        chk, row = close_check(n, rows)
        if row is not None:   # 1.169: una chiusura chiesta di nuovo toglie l'esito di quella non riuscita
            close_failed_clear(row.get("tmux") or row.get("name"))
        if when == "immediate":
            if row is None or chk["blocked_by"] == "gone":
                kept.append(M("relay.cmd_close_kept", name=n, why=M("relay.close_why_gone")))
                continue
            why = close_now(n, row, chk, cmd.get("by"), now)
            if why:
                kept.append(M("relay.cmd_close_kept", name=n, why=why))
            else:
                done.append(n)
                notes.append(M("relay.cmd_close_now", name=n))
            continue
        if save and chk["blocked_by"] not in ("gone", "attached") and row is not None and row.get("session_id"):
            # 02/12: niente da salvare (nessun prompt, l'ultimo turno ha registrato un passaggio di consegne o ha gia' risposto
            # a una richiesta di chiusura) → si chiude adesso, senza il turno del modello
            skip = _load("cm-closesave").nothing_to_save(row) if chk["closable"] else None
            if skip:
                why = close_one(n, row, chk, cmd.get("by"), armed="save", handoff={"file": skip["file"], "reason": None},
                                timing={"cmd_at": int(now), "nothing": skip["why"]})
                if why:
                    kept.append(M("relay.cmd_close_kept", name=n, why=why))
                else:
                    done.append(n)
                    notes.append(M("relay.cmd_close_handoff_there", name=n, file=skip["file"]) if skip["file"] else M("relay.cmd_close_nothing", name=n))
                continue
            if chk["closable"] and not close_save_start(n, row):
                kept.append(M("relay.cmd_close_kept", name=n, why=M("relay.close_why_force_failed")))
                continue
            close_arm(n, row, "save" if chk["closable"] else "save_wait", cmd.get("by"), now)
            armed.append(M("relay.cmd_close_saving", name=n, s=close_force_s()))
            continue
        if chk["closable"]:
            why = close_one(n, row, chk, cmd.get("by"))
            (kept.append(M("relay.cmd_close_kept", name=n, why=why)) if why else done.append(n))
            continue
        if when == "now" or chk["blocked_by"] in ("gone", "attached"):
            kept.append(M("relay.cmd_close_kept", name=n, why=M(f"relay.close_why_{chk['blocked_by']}")))
            continue
        if when == "force" and not close_force_start(n, row, chk, cmd.get("by")):
            kept.append(M("relay.cmd_close_kept", name=n, why=M("relay.close_why_force_failed")))
            continue
        close_arm(n, row, when, cmd.get("by"), now)
        armed.append(M("relay.cmd_close_armed" if when == "after" else "relay.cmd_close_forcing", name=n, s=close_force_s()))
    if done or armed:
        push_async("close" if done else "cmd")   # 02/12: una sessione chiusa arriva all'app senza l'attesa della push
    lines = ([M("relay.cmd_close_done", names=", ".join(done))] if done else []) + notes + armed + kept
    return bool(done or armed), "\n".join(lines)


def turn_end_at(a, row, ledger):
    """L'epoch della fine del turno di salvataggio di una chiusura armata (save, force), o None. Una sessione di qui: il primo
    `stop` del ledger dopo l'armo. 02/12/2026 (sup-chiusure-rapide-02-12): una di un altro host non ha hook, quindi niente stop
    nel ledger, e si chiudeva solo alla scadenza (una sessione su win il 02/12: «niente da salvare» in 6 s, chiusa dopo 180):
    dalla copia del suo transcript, la turn_duration dopo la richiesta."""
    at = float(a.get("at") or 0)
    if row.get("host") and row.get("host") != "local":
        path = core.transcript_of(row)
        return _load("cm-closesave").asked_turn_end(path, at) if path else None
    if not a.get("session_id"):
        return None
    stops = [S.epoch(x.get("ts") or "") for x in ledger if x.get("event") == "stop" and x.get("session_id") == a["session_id"]]
    stops = [t for t in stops if t >= at]
    return min(stops) if stops else None


def close_timing(a, ended_at=None, late=False):
    """Le fasi di una chiusura armata per la riga del ledger (`relay closes`): quando e' arrivato il comando, quando e'
    partita la richiesta del passaggio di consegne, quando e' finito il turno, se e' scaduta."""
    out = {"cmd_at": int(a.get("cmd_at") or a.get("at") or 0) or None}
    if a.get("mode") in ("save", "force"):
        out.update(asked_at=int(a.get("at") or 0) or None, ended_at=int(ended_at) if ended_at else None, late=bool(late and not ended_at))
    return out


def close_tick(now=None, fresh=False):
    """1.120: le chiusure armate — dopo ogni push del demone (almeno una al minuto). after: si chiude appena close_check la
    trova chiudibile. force: a fine del turno del passaggio di consegne (un `stop` nel ledger dopo l'armo), o alla
    scadenza anche occupata (prima Esc). Una sessione che non c'e' piu', o armata da piu' di un giorno, esce.
    02/12 (sup-chiusure-rapide-02-12): `fresh` (dal guardiano, close_watch_tick) = senza aspettare la push: l'attesa di una
    risposta dall'app si ricalcola adesso, non si prende dallo stato pubblicato (che dice «al lavoro» fino alla push)."""
    if not _CLOSE_LOCK.acquire(blocking=False):
        return
    try:
        armed = close_armed()
        if not armed:
            return
        now = now or time.time()
        rows = _json_cmd("sessions", "--json") or []
        ledger = core.ledger_rows() if fresh else None
        aw = awaiting(ledger, rows) if fresh else None
        changed = False
        for tm, a in list(armed.items()):
            n = a.get("name") or tm
            chk, row = close_check(n, rows, fresh_awaiting=aw)
            if row is None or chk["blocked_by"] == "gone" or now - float(a.get("at") or 0) > CLOSE_ARMED_MAX_S:
                armed.pop(tm); changed = True
                continue
            go = chk["closable"]
            ended_at, late = None, False
            if a.get("mode") == "save_wait":   # 1.155: occupata quando si e' chiesto di salvare; adesso e' ferma
                if go and close_save_start(n, row):
                    armed[tm] = dict(a, mode="save", at=int(now), deadline=int(now) + close_force_s(), cmd_at=a.get("cmd_at") or a.get("at"))
                    changed = True
                elif not go and a.get("deadline") and now >= float(a["deadline"]):
                    # 21/12/2026 (issue #6): senza scadenza un save_wait restava «sta salvando» per 24 ore, mentre l'app
                    # prometteva «al piu' 180 s». Scaduto e ancora occupata: non si chiude, e l'app riceve il perche'
                    why = M("relay.close_save_wait_expired", name=n, s=close_force_s(), why=M(f"relay.close_why_{chk['blocked_by']}"))
                    if chk["blocked_by"] == "background":
                        bg = background_pids(row)
                        if bg:
                            why += " (" + S.one_line(" ".join(_cmdline(bg[0])))[:120] + ")"
                    log(f"chiusura armata di {n} non riuscita: {why[:160]}")
                    close_failed_set(tm, n, why, now)
                    armed.pop(tm); changed = True
                continue
            if a.get("mode") in ("force", "save"):
                if ledger is None:
                    ledger = core.ledger_rows()
                ended_at = turn_end_at(a, row, ledger)
                ended = ended_at is not None
                late = now >= float(a.get("deadline") or 0)
                if late and not go and chk["blocked_by"] in ("busy", "question", "background"):
                    run_cm("interrupt", tm, "--wait", "10")
                    kill_background(row, background_pids(row))
                    chk = dict(chk, closable=True, blocked_by=None, save=chk.get("save") or {"outcome": None, "next": None,
                               "session_id": row.get("session_id") or None, "dirty_n": None, "dirty": None})
                    go = chk["blocked_by"] is None
                go = go and (ended or late)
            if not go:
                continue
            hand = None
            if a.get("mode") == "save":   # 1.155: il passaggio di consegne scritto dopo la richiesta; scaduto: lo si dice
                f = _load("cm-closesave").handoff_since(row.get("cwd"), float(a.get("at") or 0))
                hand = {"file": f, "reason": None if ended_at else M("close.reason_expired")}
                armed[tm] = dict(a, mode="exit"); write_json(close_armed_path(), armed); push_async("close")   # «Chiudo»
            why = close_one(n, row, chk, a.get("by"), armed=a.get("mode"), handoff=hand, timing=close_timing(a, ended_at, late))
            if why:
                log(f"chiusura armata di {n} non riuscita: {why[:160]}")
                close_failed_set(tm, n, why, now)   # 1.169: l'esito arriva all'app (sessions[].close_failed), non solo nel log
            armed.pop(tm); changed = True
        if changed:
            write_json(close_armed_path(), armed)
            push_async("close")
    finally:
        _CLOSE_LOCK.release()


# 02/12/2026 (sup-chiusure-rapide-02-12; il maintainer alle 17:50: «dobbiamo abbreviare i tempi di chiusura, possibilmente anche in
# quella col salvataggio»). close_tick girava solo dopo una push: lo stop del turno di salvataggio chiedeva una push (2 s di
# debounce, poi 2-15 s di raccolta) e solo dopo la chiusura partiva. Il guardiano guarda le chiusure armate ogni secondo, e
# chiama close_tick appena una ha di che chiudersi: lo stop nel ledger, la fine del turno nel transcript di una sessione di un
# altro host (copiato qui ogni CLOSE_REMOTE_SYNC_S), la scadenza. Senza chiusure armate non fa niente.
CLOSE_WATCH_S = 1.0
CLOSE_REMOTE_SYNC_S = 3
CLOSE_RETRY_S, CLOSE_RETRY_MAX_S = 2.0, 30.0   # una sessione non ancora chiudibile si riprova a 2, 4, 8 … 30 s
_CLOSE_SYNCED, _CLOSE_TRIED = {}, {}


def _close_retry_due(tm, at, now):
    """Se close_tick va chiamato adesso per `tm`: subito la prima volta, poi a intervalli che raddoppiano. Un armo nuovo
    (la richiesta di salvataggio partita dopo un save_wait) riparte da capo."""
    was, last, gap = _CLOSE_TRIED.get(tm, (None, 0.0, 0.0))
    if was != at:
        last, gap = 0.0, 0.0
    if now - last < gap:
        return False
    _CLOSE_TRIED[tm] = (at, now, min(CLOSE_RETRY_MAX_S, gap * 2 if gap else CLOSE_RETRY_S))
    return True


def close_watch_tick(now=None):
    """Un giro del guardiano: True se ha chiamato close_tick. Per una sessione di un altro host copia il transcript (un ssh
    ogni CLOSE_REMOTE_SYNC_S, solo mentre aspetta il turno di salvataggio) e, finito il turno, rilegge l'host: close_check
    vede lo stato di adesso, non quello del sondatore di 30 s prima."""
    if not close_armed_path().is_file():
        return False
    armed = close_armed()
    for k in [k for k in _CLOSE_TRIED if k not in armed] + [k for k in _CLOSE_SYNCED if k not in armed]:
        _CLOSE_TRIED.pop(k, None); _CLOSE_SYNCED.pop(k, None)
    if not armed:
        return False
    now = now or time.time()
    due, ledger = False, None
    for tm, a in armed.items():
        at = float(a.get("at") or 0)
        if a.get("deadline") and now >= float(a["deadline"]):
            due = _close_retry_due(tm, at, now) or due
            continue
        if a.get("host"):
            if a.get("mode") not in ("save", "force") or now - _CLOSE_SYNCED.get(tm, 0.0) < CLOSE_REMOTE_SYNC_S:
                continue
            _CLOSE_SYNCED[tm] = now
            try:
                path = _hosts_mod().sync_transcript(a["host"], a.get("remote") or tm.split(":", 1)[-1], a.get("session_id") or "")
            except Exception as e:   # noqa: BLE001 — host spento o trasporto caduto: resta la scadenza
                log(f"guardiano delle chiusure: transcript di {a.get('name') or tm} non copiato: {S.one_line(str(e))[:160]}")
                continue
            if path and _load("cm-closesave").asked_turn_end(str(path), at) is not None and _close_retry_due(tm, at, now):
                run_cm("hosts", "poll", a["host"], "--force")
                due = True
            continue
        if not a.get("session_id"):
            continue
        if ledger is None:
            ledger = core.ledger_rows()
        if any(x.get("event") == "stop" and x.get("session_id") == a["session_id"] and S.epoch(x.get("ts") or "") >= at for x in ledger):
            due = _close_retry_due(tm, at, now) or due
    if due:
        close_tick(now, fresh=True)
    return due


class CloseWatcher(threading.Thread):
    """Il guardiano delle chiusure armate nel demone del relay, accanto a PushWorker."""

    def __init__(self):
        super().__init__(name="relay-close", daemon=True)
        self.stop = threading.Event()

    def run(self):
        while not self.stop.wait(CLOSE_WATCH_S):
            try:
                close_watch_tick()
            except Exception as e:   # noqa: BLE001 — il guardiano non deve morire: resta close_tick dopo ogni push
                log(f"guardiano delle chiusure FAILED: {str(e)[:200]}")


def closing_of(rows):
    """1.120: {nome dello stato: {mode, at, deadline}} delle chiusure armate, per state.sessions[].closing."""
    name = lambda r: S.short_name(r.get("name") or r.get("tmux") or "", prefixes())  # noqa: E731 — come build_session
    by_tm = {(r.get("tmux") or r.get("name")): name(r) for r in rows or []}
    out = {by_tm.get(tm, a.get("name") or tm): {"mode": "save" if a.get("mode") == "save_wait" else a.get("mode"), "at": a.get("at"),
                                                 "deadline": a.get("deadline")}
           for tm, a in close_armed().items()}
    try:   # 1.155: `supervisor close` dal PC, mentre salva e mentre chiude
        for tm, c in _load("cm-closesave").closing_all().items():
            out.setdefault(by_tm.get(tm, tm), c)
    except Exception:   # noqa: BLE001 — un'informazione in piu': mai far cadere la push
        pass
    return out


def sys_kill(cmd, arg):
    """1.90 (28/10): op sys_kill {arg: "pid:procStart"} — il pulsante «Chiudi» di un consiglio di `system`. Rifa' la misura
    adesso e chiude solo un processo che e' ancora fra i consigli con questa azione (un orfano, uno schema ammesso senza
    padre): mai un pid scritto a mano, mai uno riusato. HUP, TERM, KILL come gli orfani di cm-sessions."""
    arg = str(arg or "").strip()
    st = system_status(_json_cmd("sessions", "--json", "--no-screen") or [], {}, fresh=True)
    adv = next((a for a in (st or {}).get("advice") or [] if (a.get("action") or {}).get("op") == "sys_kill" and a["action"].get("arg") == arg), None)
    if not adv:
        return False, M("relay.cmd_sys_kill_gone", arg=arg or "-")
    pid, _, start = arg.partition(":")
    ok = _load("cm-sessions").close_orphan({"pid": int(pid), "proc_start": start}, float((CFG.get("sessions") or {}).get("orphan_wait_s", 3)))
    ledger_write("sys-kill", pid=int(pid), kind=adv["kind"], text=adv["text"], by=cmd.get("by"), ok=ok)
    push_async()
    return ok, M("relay.cmd_sys_kill_done" if ok else "relay.cmd_sys_kill_failed", pid=pid)


def sys_unit_stop(cmd, arg):
    """1.91 (28/10): op sys_unit_stop {arg: "unita1,unita2"} — «Ferma il ciclo»: le unita' systemd --user che lasciano
    processi bloccati sul ponte grafico. Rifa' la misura e ferma (`systemctl --user stop --no-block`) solo se le stesse
    unita' sono ancora nel consiglio stuck_loop, e solo quelle dell'elenco ammesso (system.stuck_units). Mai un riavvio di
    Linux: quello resta un testo."""
    arg = ",".join(u.strip() for u in str(arg or "").split(",") if u.strip())
    st = system_status(_json_cmd("sessions", "--json", "--no-screen") or [], {}, fresh=True)
    adv = next((a for a in (st or {}).get("advice") or [] if (a.get("action") or {}).get("op") == "sys_unit_stop" and a["action"].get("arg") == arg), None)
    if not adv:
        return False, M("relay.cmd_sys_unit_stop_gone", arg=arg or "-")
    units = arg.split(",")
    ok = SY.stop_units(units)
    ledger_write("sys-unit-stop", units=units, by=cmd.get("by"), ok=ok)
    push_async()
    return ok, M("relay.cmd_sys_unit_stop_done" if ok else "relay.cmd_sys_unit_stop_failed", units=", ".join(units))


def plugins_op(op, arg):
    """1.95 (29/10): plugins (lettura: l'elenco intero), plugin_check (controlla subito i marketplace, la risposta arriva
    con la push dopo), plugin_update {arg: "account:id"}, plugin_update_all {arg: account}. Mai -y (cm-plugins)."""
    arg = str(arg or "").strip()
    if op == "plugins":
        return True, json.dumps(_plugins().collect(), ensure_ascii=False)
    if op == "plugin_check":
        plugins_check_spawn(force=True)
        return True, M("relay.cmd_plugins_checking")
    if op == "plugin_update":
        acc, _, pid = arg.partition(":")
        ok, text = _plugins().update(acc, pid)
    else:
        ok, text = _plugins().update_all(arg)
    plugins_summary(fresh=True)
    push_async()
    return ok, text


def state_alias(rows=None):
    """04/11 (supervisor-approva-sessione-win-04-11, il maintainer: «perché la sua richiesta di approvazione non appare qui?»):
    {nome del registro → nome della sessione viva in state.sessions[].name}. Un compito dice la sua sessione col nome di
    quando e' nato («supervisor-app»), ma la sessione viva puo' chiamarsi «win:supervisor-app» (su win) o «pix-x» (nello
    stato «x»): l'app abbina gli ok alla scheda per nome e non li mostrava. Dalle righe vive dell'ultima push: il nome
    esatto di una sessione viva resta suo; un alias (tmux, nome corto, nome dopo «host:», remote_name) vale se e' di una
    sola sessione. 16/11 (supervisor-riall-1-dati-16-11): `rows`, le righe della push in corso; senza, quelle dell'ultima."""
    if rows is None:
        with _LIVE_LOCK:
            rows = list(_LIVE["rows"] or [])
    rows = [r for r in rows if r.get("status") != "dead"]
    name = lambda r: S.short_name(r.get("name") or r.get("tmux") or "", prefixes())  # noqa: E731 — come build_session
    exact = {name(r) for r in rows}
    alias = {}
    for r in rows:
        n = name(r)
        keys = {r.get("tmux") or "", r.get("name") or "", str(r.get("name") or "").split(":", 1)[-1], r.get("remote_name") or ""}
        keys |= {S.short_name(k, prefixes()) for k in list(keys)}
        for k in keys - {"", n}:
            alias.setdefault(k, set()).add(n)
    return {k: next(iter(v)) for k, v in alias.items() if len(v) == 1 and k not in exact}


ATTESE_CLOSED_S, ATTESE_CLOSED_MAX = 600, 10   # 1.151: quanto resta un id chiuso in state.attese.closed, e quanti
_ATTESE = {"mod": None, "reg": None}


def attese_mod():
    """cm-attese caricato una volta: la push lo usa a ogni giro."""
    if _ATTESE["mod"] is None:
        _ATTESE["mod"] = _load("cm-attese")
    return _ATTESE["mod"]


def bind_cards(full, reg):
    """01/01/2027 (supervisor-prossimi-id-compito-01-01: una scheda due volte in «Per te»): «! Approva #compito» si lega alla scheda
    del compito, come «#w…». Una scheda chiusa dopo la fine del turno conta ancora (il suo Prossimo lo toglie link_steps):
    se no, dopo l'ok, la richiesta tornava fino al turno dopo. Chiusa prima, o mai esistita: la richiesta e' vera e resta."""
    cards = {}
    for a in reg:
        if a.get("type") == "carta" and a.get("task"):
            cards.setdefault(a["task"], a["id"])
    names = {t for s in full.get("sessions") or [] for t in map(S.step_task, s.get("next_steps") or []) if t} - set(cards)
    try:
        closed = attese_mod().cards_closed(sorted(names)) if names else {}
    except Exception as e:   # noqa: BLE001 — meglio una voce doppia che una domanda sparita
        log(f"attese: schede chiuse non lette ({type(e).__name__})")
        closed = {}
    S.bind_steps(full, lambda t, at: cards.get(t) or (S.wid("chiusa", t) if closed.get(t, -1) >= at else None))


def attese_view(full, now, rows=None, write=True):
    """16/11/2026 (supervisor-riall-1-dati-16-11, contratto 1.151: la direzione A dell'analisi di supervisor-app, scelta
    dal manutentore): le attese sono la fonte unica di ogni voce per te, e si contano qui, sullo stato intero appena
    costruito. Da qui state.attese {rev, n, closed}, state.tocca e sessions[].tocca: il numero sono le righe. Una voce
    che c'era alla push di prima e ora non c'e' (chiusa da un dispositivo, al PC, dalla sessione o da sola) sta in closed
    per ATTESE_CLOSED_S, cosi' ogni dispositivo la toglie subito. Un registro che non si legge non chiude niente: valgono
    le sue voci dell'ultima lettura buona (senza una lettura buona, niente). La lista va in attese.json: l'op attese la
    rida' uguale."""
    AT = attese_mod()
    sd = Path(cm.expand(CFG["state_dir"]))
    try:
        reg = _memo("attese_registry", lambda: AT.registry_items(int(now)), ttl=60,
                    deps=[tasks_version, str(sd / "needs-you"), str(sd / "login-expiry.json")])
        _ATTESE["reg"] = copy.deepcopy(reg)
    except Exception as e:   # noqa: BLE001 — sqlite occupato, un registro rotto: le voci dell'ultima lettura buona
        log(f"attese: registro non letto ({e})")
        if _ATTESE["reg"] is None:
            return None
        reg = copy.deepcopy(_ATTESE["reg"])
    bind_cards(full, reg)
    items = AT.collect(int(now), state=full, alias=state_alias(rows), registry=reg)
    try:
        held = _memo("attese_held", AT.held_tasks, ttl=60, deps=[tasks_version])
    except Exception as e:   # noqa: BLE001 — senza pause lette nessuna carta e' tenuta fuori
        log(f"attese: pause non lette ({e})")
        held = set()
    card_attention(full, items, held, now)
    rev = S.attese_rev(items)
    ids = [a["id"] for a in items]
    cur = set(ids)
    p = rdir() / "attese-state.json"
    prev = read_json(p, {}) or {}
    closed = [c for c in (prev.get("closed") or []) if isinstance(c, dict) and c.get("id") not in cur and now - float(c.get("at") or 0) < ATTESE_CLOSED_S]
    had = {c["id"] for c in closed}
    closed = (closed + [{"id": i, "at": int(now)} for i in prev.get("ids") or [] if i not in cur and i not in had])[-ATTESE_CLOSED_MAX:]
    if write and (prev.get("rev") != rev or prev.get("closed") != closed or prev.get("ids") != ids or not (rdir() / "attese.json").exists()):
        write_json(p, {"rev": rev, "ids": ids, "closed": closed, "at": int(now)})
        write_json(rdir() / "attese.json", {"at": int(now), "rev": rev, "items": items})
    S.link_steps(full.get("sessions"), cur)   # 1.152: via i Prossimi delle voci chiuse
    tot, by = S.tocca_of(items)
    full["attese"] = {"rev": rev, "n": len(items), "closed": closed}
    full["tocca"] = dict(tot, today=(full.get("tocca") or {}).get("today") or {"n": 0, "items": []})
    for s in full.get("sessions") or []:
        c, old = by.get(s.get("name")) or {}, s.get("tocca") or {}
        tc = {"prove": c.get("prove", 0), "decidi": c.get("decidi", 0), "rispondi": c.get("rispondi", 0),
              "guarda": int(old.get("guarda") or 0), "segui": int(old.get("segui") or 0)}   # guarda e segui: le loro fonti
        if any(tc.values()):
            s["tocca"] = tc
        else:
            s.pop("tocca", None)
    return items


CARD_TITLE_MAX = 80   # 1.160: il titolo di una voce «card» di attention (l'intero sta nella voce di attese)


def card_attention(full, items, held, now):
    """1.160 (23/11/2026, supervisor-promemoria-carte-23-11: una carta di app-silenzio-assenso-23-11 e' rimasta aperta
    cinque ore senza un promemoria, perche' «Serve te» aveva solo domande, turni falliti, quote e compiti rossi). Le carte
    di ok, di scelta e di prova di un compito non in pausa entrano in state.attention come kind «card» {session, ref = wid
    = l'id dell'attesa, task, card_kind ok|choice|prova, title, since, closes answer}, e la loro voce di attese ha
    blocking: true. Si chiudono quando la carta ha risposta, da qualsiasi via: la voce di attese esce, e con lei questa."""
    cards = AT_blocking(items, held)
    att = [x for x in full.get("attention") or [] if x.get("kind") != "card"]
    for a in cards:
        a["blocking"] = True
        att.append({"kind": "card", "session": a.get("session"), "ref": a["id"], "wid": a["id"], "task": a["task"], "card_kind": a["kind"],
                    "title": (a.get("title") or "")[:CARD_TITLE_MAX], "since": int(a.get("at") or now), "closes": "answer",
                    **({"urgency": a["urgency"]} if a.get("urgency") else {})})   # 1.193: perche' e' urgente, che cosa succede intanto
    if att:
        full["attention"] = sorted(att, key=lambda x: (int(x.get("since") or 0), x.get("session") or ""))
    else:
        full.pop("attention", None)


def AT_blocking(items, held):
    return attese_mod().blocking_cards(items, held)


def commitments_list():
    """1.76 (22/10, P2): gli impegni del registro (`task impegni --json`: approvati non compiuti, e chi aspetta un ok)
    per /state.commitments, con `project` relativo come sessions[].project; fermi prima, al massimo COMMITMENTS_MAX."""
    root = cm.expand(CFG["workspace"]["root"])
    out, alias = [], state_alias()
    for x in _memo("impegni", lambda: _json_cmd("task", "impegni", "--json") or [], deps=[tasks_version]):
        if not isinstance(x, dict) or not x.get("task"):
            continue
        y = dict(x)
        y["project"] = S.project_of(x.get("project") or "", root)
        y["title"] = S.one_line(str(x.get("title") or ""))[:200]
        y["short"] = short_title(x.get("short") or y["title"])   # 1.79: one line in the app, never «…»
        if y.get("session"):   # 1.119: il nome della sessione viva, come state.sessions[].name
            y["session"] = alias.get(y["session"], S.short_name(str(y["session"]), prefixes()))
        out.append(y)
    return out[:S.COMMITMENTS_MAX]


# ------------------------------------------------------------------ 1.162 (26/11/2026): le tappe della prova
# supervisor-relay-tappe-26-11, chiesto da win-supervisor-app per i passi della prova nell'app (app-animazioni-otto-26-11):
# per ogni sessione con un compito in verifica, sessions[].steps = {task, items: [{key, label, state, at}]}, o null.
# Le tappe sono quelle che outcome.proof del contratto nomina, nel suo ordine: test, ci, prerelease, proof. Le fonti:
# - test: l'ultimo esito del compito (task result): green ok, red ko;
# - ci: le run di GitHub del commit del compito (l'id nel messaggio), con gh nella cartella del progetto; in corso = run,
#   tutte riuscite = ok, una fallita = ko. Il Chromebook resta leggero: gh solo per i compiti in verifica, solo con un
#   commit, al piu' una volta ogni STEPS_CI_TTL_S per commit; senza gh, o gh non autenticato (il Mac di un collega), la
#   tappa resta todo e il log non dice niente;
# - prerelease: un tag che contiene il commit (come task unproven);
# - proof: le prove del compito (task prova): una aperta = run, tutte ok = ok, una ko = ko.
# In verifica = un compito aperto (non proposed) di quella sessione con almeno una tappa non todo; di piu' compiti vale
# quello toccato per ultimo. Se nessuna tappa e' in corso o fallita, la prima ancora da fare e' quella in corso (run).
STEP_KEYS = (("test", re.compile(r"\btest", re.I)), ("ci", re.compile(r"\bci\b", re.I)),
             ("prerelease", re.compile(r"pre-?release|\brelease\b|\bbeta\b", re.I)),
             ("proof", re.compile(r"\bprova\b|\bproof\b|\bprove\b", re.I)))
STEP_LABELS = {"test": "Test", "ci": "CI", "prerelease": "Pre-release", "proof": "Prova"}
STEPS_CI_TTL_S = 60
STEPS_OPEN = ("assigned", "running", "awaiting_ok", "approved")
_STEPS_CI = {}


def step_keys(proof):
    """Le tappe che il testo di outcome.proof nomina, nell'ordine in cui le nomina."""
    hits = [(m.start(), k) for k, rx in STEP_KEYS for m in [rx.search(str(proof or ""))] if m]
    return [k for _, k in sorted(hits)]


def _steps_git(project, *a):
    try:
        p = subprocess.run(["git", "-C", str(project), *a], capture_output=True, text=True, timeout=20)
        return p.stdout if p.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def task_commit(project, tid):
    """(hash, epoch) dell'ultimo commit che nomina il compito nel messaggio, o None."""
    if not project or not os.path.isdir(str(project)):
        return None
    for ln in _steps_git(project, "log", "--all", "-n", "20", "-F", f"--grep={tid}", "--format=%H%x09%ct%x09%s").splitlines():
        h, _, rest = ln.partition("\t")
        ct, _, subj = rest.partition("\t")
        if re.search(r"(?<![\w-])" + re.escape(tid) + r"(?![\w-])", subj):
            return h, int(ct or 0)
    return None


def _utc_epoch(ts):
    """«2026-11-26T10:00:00Z» di GitHub → epoch s (0 se non si legge)."""
    try:
        return int(dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp())
    except ValueError:
        return 0


def ci_state(project, commit, now=None):
    """(state, at) della CI di GitHub per il commit: run, ok, ko, o todo (nessuna run, gh che manca o non risponde).

    26/11/2026 (supervisor-tappe-ci-successiva-26-11): vale l'ultimo commit con run del ramo che contiene quello del compito,
    non solo quello del compito. Caso vero: app-animazioni-passi-26-11, commit 136c0229, la sua run fallita per un golden
    mancante, preso nel commit dopo (98ed9c23, verde): la riga diceva ancora CI ✕. Una sola chiamata a gh (le run recenti
    del repository, con headSha); fra i commit che hanno run, quelli che contengono il commit del compito (lui compreso,
    git merge-base --is-ancestor); del piu' recente: una run in corso = run, una fallita = ko, tutte riuscite = ok."""
    now = time.time() if now is None else now
    hit = _STEPS_CI.get(commit)
    if hit and now - hit[0] < STEPS_CI_TTL_S:
        return hit[1]
    got = ("todo", None)
    gh = shutil.which(str((CFG.get("relay") or {}).get("gh_bin") or "gh"))
    if gh:
        try:
            p = subprocess.run([gh, "run", "list", "--limit", "50", "--json", "status,conclusion,updatedAt,createdAt,headSha"],
                               cwd=str(project), capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
            runs = json.loads(p.stdout) if p.returncode == 0 and p.stdout.strip().startswith("[") else []
        except (OSError, subprocess.SubprocessError, ValueError):
            runs = []
        heads = {}
        for r in runs if isinstance(runs, list) else []:
            h = str(r.get("headSha") or "")
            if h:
                heads.setdefault(h, []).append(r)

        def contains(h):
            if h.startswith(commit) or commit.startswith(h):
                return True
            try:
                return subprocess.run(["git", "-C", str(project), "merge-base", "--is-ancestor", commit, h], capture_output=True,
                                      timeout=10).returncode == 0
            except (OSError, subprocess.SubprocessError):
                return False
        mine = [(max(_utc_epoch(r.get("createdAt") or r.get("updatedAt")) for r in rs), h, rs) for h, rs in heads.items() if contains(h)]
        if mine:
            _, _, rs = max(mine)
            at = max((_utc_epoch(r.get("updatedAt")) for r in rs), default=0) or None
            if any(r.get("status") != "completed" for r in rs):
                got = ("run", at)
            elif any(r.get("conclusion") not in ("success", "skipped", "neutral") for r in rs):
                got = ("ko", at)
            else:
                got = ("ok", at)
    _STEPS_CI[commit] = (now, got)
    return got


def task_steps(tk, con, r, now=None):
    """{task, items} di un compito, o None se non e' in verifica (nessuna tappa nominata, o tutte ancora da fare)."""
    try:
        contract = json.loads(r["contract"] or "{}")
    except ValueError:
        contract = {}
    task = contract.get("task") if isinstance(contract.get("task"), dict) else contract
    keys = step_keys(((task or {}).get("outcome") or {}).get("proof"))
    if not keys:
        return None
    tid, project = r["id"], r["project"]
    st = {}
    res = con.execute("SELECT outcome, at FROM results WHERE task=? ORDER BY n DESC LIMIT 1", (tid,)).fetchone()
    st["test"] = ({"green": "ok", "red": "ko"}.get(res["outcome"], "todo"), res["at"]) if res else ("todo", None)
    commit = task_commit(project, tid) if ("ci" in keys or "prerelease" in keys) else None
    st["ci"] = ci_state(project, commit[0]) if commit and "ci" in keys else ("todo", None)
    st["prerelease"] = ("todo", None)
    if commit and "prerelease" in keys:
        tags = [x.split("\t") for x in _steps_git(project, "for-each-ref", "--contains", commit[0], "--format=%(refname:short)\t%(creatordate:unix)",
                                                   "refs/tags").splitlines() if "\t" in x]
        if tags:
            st["prerelease"] = ("ok", min(int(ts or 0) for _, ts in tags) or None)
    pv = con.execute("SELECT result, at, result_at FROM prove WHERE task=? AND superseded_at IS NULL", (tid,)).fetchall()
    if pv:
        at = max((p["result_at"] or p["at"] or 0) for p in pv) or None
        if any(p["result"] == "ko" for p in pv):
            st["proof"] = ("ko", at)
        elif all(p["result"] == "ok" for p in pv):
            st["proof"] = ("ok", at)
        else:
            st["proof"] = ("run", at)
    else:
        st["proof"] = ("todo", None)
    items = [{"key": k, "label": STEP_LABELS[k], "state": st[k][0], "at": int(st[k][1]) if st[k][1] else None} for k in keys]
    if all(i["state"] == "todo" for i in items):
        return None
    if not any(i["state"] in ("run", "ko") for i in items):
        nxt = next((i for i in items if i["state"] == "todo"), None)
        if nxt:
            nxt["state"] = "run"
            nxt["at"] = max((i["at"] or 0 for i in items), default=0) or None   # da quando la tappa prima e' finita
    return {"task": tid, "items": items}


def steps_summary():
    """1.162: {nome della sessione in state.sessions[].name: {task, items}} delle sessioni con un compito in verifica."""
    def read():
        def all_(tk, con):
            out = {}
            rows = con.execute("SELECT * FROM tasks WHERE state IN (%s) AND session IS NOT NULL ORDER BY updated_at DESC"
                               % ",".join("?" * len(STEPS_OPEN)), STEPS_OPEN).fetchall()
            for r in rows:
                if r["session"] in out:
                    continue   # di piu' compiti della stessa sessione vale quello toccato per ultimo
                got = task_steps(tk, con, r)
                if got:
                    out[r["session"]] = got
            return out
        try:
            return _tasks_read(all_) or {}
        except Exception:   # noqa: BLE001 — un extra: mai bloccare la push
            return {}
    raw = _memo("steps_summary", read, ttl=STEPS_CI_TTL_S, deps=[tasks_version])
    alias = state_alias()
    return {alias.get(str(s), S.short_name(str(s), prefixes())): v for s, v in raw.items()}


# ------------------------------------------------------------------ 1.185: le uscite dopo un ok (27/12/2026,
# supervisor-uscita-dopo-ok-27-12, scelta del maintainer delle 19:20). Dopo un ok che pubblica, una voce per scheda dice a
# che punto e' ogni uscita: le run dei workflow di GitHub e la release (un tag che contiene il commit del compito).
EXIT_LOOK_S = 86400        # un ok piu' vecchio non apre piu' una voce; una rossa resta fino a EXIT_RED_S
EXIT_RED_S = 7 * 86400
EXIT_WAIT_S = 7200         # niente ancora spinto: la voce aspetta due ore, poi esce
EXIT_KEEP_S = 600          # finita bene, resta dieci minuti
EXIT_MAX = 6
EXIT_EVENTS = ("push", "release", "workflow_dispatch", "workflow_run")
EXIT_NAMES = {"Deploy web": "relay.exit_web", "Build Android APKs": "relay.exit_phone"}   # gli altri: il nome del workflow
_EXIT_RUNS = {}            # cartella del progetto → (letto alle, [run])


def exits_over_path():
    """Gli ok la cui uscita e' finita, {compito: ora dell'ok}: per loro niente git ne' gh, anche dopo un riavvio."""
    return rdir() / "exits-over.json"


def exit_commits(project, tid):
    """Gli hash dei commit che nominano il compito, anche nel corpo del messaggio: un repository con una storia pubblica
    a parte ne ha due per lo stesso lavoro."""
    out = []
    for ln in _steps_git(project, "log", "--all", "-n", "20", "-F", f"--grep={tid}", "--format=%H%x09%B%x00").split("\0"):
        h, _, body = ln.strip().partition("\t")
        if h and re.search(r"(?<![\w-])" + re.escape(tid) + r"(?![\w-])", body):
            out.append(h)
    return out


def exit_runs(project, now):
    """Le ultime run del repository, una chiamata a gh al piu' ogni STEPS_CI_TTL_S per progetto; None se gh non risponde."""
    hit = _EXIT_RUNS.get(project)
    if hit and now - hit[0] < STEPS_CI_TTL_S:
        return hit[1]
    runs, gh = None, shutil.which(str((CFG.get("relay") or {}).get("gh_bin") or "gh"))
    if gh:
        try:
            p = subprocess.run([gh, "run", "list", "--limit", "50", "--json", "workflowName,event,status,conclusion,createdAt,updatedAt,headSha,url"],
                               cwd=str(project), capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
            got = json.loads(p.stdout) if p.returncode == 0 else None
            runs = got if isinstance(got, list) else None
        except (OSError, subprocess.SubprocessError, ValueError):
            runs = None
    if runs is None and hit:
        runs = hit[1]   # una lettura fallita non cancella quello che si sapeva
    _EXIT_RUNS[project] = (now, runs)
    return runs


_EXIT_WHY = {}             # (pagina della run, ora della fine) → il passo fallito


def exit_why(project, url, at):
    """Il nome del primo passo fallito di una run («Unit tests»), chiesto a gh una volta per ogni fine; None se non si sa."""
    m = re.search(r"/actions/runs/(\d+)", str(url or ""))
    gh = shutil.which(str((CFG.get("relay") or {}).get("gh_bin") or "gh"))
    if not m or not gh:
        return None
    if (url, at) not in _EXIT_WHY:
        try:
            p = subprocess.run([gh, "run", "view", m.group(1), "--json", "jobs"], cwd=str(project), capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
            jobs = json.loads(p.stdout)["jobs"] if p.returncode == 0 else None
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
            jobs = None
        if jobs is None:
            return None   # non letto: si riprova al giro dopo
        bad = [j for j in jobs if j.get("conclusion") not in ("success", "skipped", "neutral")]
        names = [s.get("name") for j in bad for s in j.get("steps") or [] if s.get("conclusion") == "failure"] + [j.get("name") for j in bad]
        _EXIT_WHY[(url, at)] = next((" ".join(str(n).split())[:60] for n in names if n), None)
    return _EXIT_WHY[(url, at)]


def exit_steps(runs, tags, ok_at, contains):
    """[{name, state: run|ok|ko, at, url}] e l'ora della fine (None finche' qualcosa corre o e' rosso).

    Le run nate dopo l'ok, dalla piu' vecchia: di ogni workflow vale l'ultima, cosi' un secondo tentativo riparte sulla
    stessa voce. Finite tutte bene, un commit dopo e' un altro lavoro: si aggiunge solo cio' che nasce dallo stesso commit
    entro EXIT_KEEP_S (un workflow che parte dal primo) e la release."""
    items, end, last = {}, None, None
    todo = [(_utc_epoch(r.get("createdAt")), "run", r) for r in runs or [] if isinstance(r, dict) and r.get("event") in EXIT_EVENTS]
    todo += [(int(t["at"]), "tag", t) for t in tags]
    for at, kind, r in sorted(todo, key=lambda x: x[0]):
        if at < ok_at:
            continue
        head = None if kind == "tag" else str(r.get("headSha") or "")
        if end is not None and at > end and (at > end + EXIT_KEEP_S or (kind == "run" and head != last)):
            break
        if kind == "tag" and any(n in EXIT_NAMES for n in items):
            continue   # sito e telefono sono gia' le uscite: la pre-release che ne nasce non e' una terza
        if kind == "tag":
            items["release"] = {"name": M("relay.exit_release", tag=r["tag"]), "state": "ok", "at": at, "url": r["url"]}
        elif contains(head):
            name = str(r.get("workflowName") or "?")
            done = r.get("status") == "completed"
            good = r.get("conclusion") in ("success", "skipped", "neutral")
            items[name] = {"name": M(EXIT_NAMES[name]) if name in EXIT_NAMES else name[:40], "state": "run" if not done else "ok" if good else "ko",
                           "at": (_utc_epoch(r.get("updatedAt")) if done else at) or at, "url": r.get("url") or None}
            last = head
        end = max(i["at"] for i in items.values()) if items and all(i["state"] == "ok" for i in items.values()) else None
    return list(items.values()), end


def exit_entry(row, now, over):
    """La voce di un ok, o None. `row`: task, session, project, state, title, contract, ok_at; `over` si riempie qui."""
    project, tid, ok_at = str(row["project"] or ""), row["task"], int(row["ok_at"])
    if over.get(tid) == ok_at or not project or not os.path.isdir(project):
        return None
    items, end = [], None
    commits = exit_commits(project, tid)
    # prima del push nessuna chiamata a gh: il commit non sta ancora su un ramo remoto
    if any(_steps_git(project, "branch", "-r", "--contains", c, "--format=%(refname)").strip() for c in commits):
        seen = {}

        def contains(h):
            if h not in seen:
                seen[h] = h in commits
                for c in () if seen[h] else commits:
                    try:
                        if subprocess.run(["git", "-C", project, "merge-base", "--is-ancestor", c, h], capture_output=True, timeout=10).returncode == 0:
                            seen[h] = True
                            break
                    except (OSError, subprocess.SubprocessError):
                        pass
            return seen[h]
        web, tags = None, {}
        refs = os.path.join(_steps_git(project, "rev-parse", "--path-format=absolute", "--git-common-dir").strip(), "refs", "tags")
        for c in commits:
            for ln in _steps_git(project, "for-each-ref", "--contains", c, "--format=%(refname:short)%09%(creatordate:unix)", "refs/tags").splitlines():
                tag, _, at = ln.partition("\t")
                # un tag leggero (`gh release create`) porta la data del commit: vale l'ora in cui e' comparso qui
                try:
                    seen_at = int(os.stat(os.path.join(refs, tag)).st_mtime)
                except OSError:   # nei packed-refs: e' li' da tempo
                    seen_at = 0
                at = max(int(at) if at.isdigit() else 0, seen_at)
                if at >= ok_at:
                    tags[tag] = at
        if tags:   # la prima release che lo contiene
            web = _web_of(_steps_git(project, "remote", "get-url", "origin").strip())
            tag = min(tags, key=lambda t: (tags[t], t))
            tags = [{"tag": tag, "at": tags[tag], "url": f"{web}/releases/tag/{tag}" if web else None}]
        items, end = exit_steps(exit_runs(project, now), tags or [], ok_at, contains)
        for i in items:
            why = exit_why(project, i["url"], i["at"]) if i["state"] == "ko" else None
            if why:
                i["why"] = why
    states = {i["state"] for i in items}
    red = "ko" in states and "run" not in states
    if end is not None and now - end > EXIT_KEEP_S:
        over[tid] = ok_at
        return None
    if not items and now - ok_at <= EXIT_LOOK_S and (now - ok_at > EXIT_WAIT_S or row["state"] not in STEPS_OPEN):
        return None   # non spinto: se arriva un push entro il giorno la voce torna
    if not red and now - ok_at > EXIT_LOOK_S:
        over[tid] = ok_at
        return None
    state = "wait" if not items else "ko" if red else "run" if "run" in states else "ok"
    try:
        task = json.loads(row["contract"] or "{}")
        task = task.get("task") if isinstance(task.get("task"), dict) else task
    except (ValueError, AttributeError):
        task = {}
    return {"task": tid, "short": _load("cm-tasks").short_of({"short": task.get("short"), "title": row["title"]}), "session": row["session"], "ok_at": ok_at, "state": state, "end": end, "items": items}


def exits_summary(now=None):
    """1.185: le uscite in corso, dall'ok piu' recente. Un ok che pubblica e' quello di una scheda che dice dove esce
    (`wait-ok --where`). Con nessun ok del genere negli ultimi giorni e' una lettura del registro e basta."""
    def read():
        at = time.time() if now is None else now

        def rows(tk, con):
            out = {}
            for a in con.execute("SELECT a.task, a.by_, a.at, a.where_, a.what, t.session, t.project, t.state, t.title, t.contract FROM approvals a "
                                 "JOIN tasks t ON t.id=a.task WHERE a.task IN (SELECT task FROM approvals WHERE at>=?) ORDER BY a.n", (int(at) - EXIT_RED_S,)):
                if a["what"] and not a["by_"]:   # la scheda; una nuova domanda toglie la voce dell'ok di prima
                    out[a["task"]] = {"card": str(a["where_"] or "").strip() not in ("", "-"), "ok": None}
                elif a["by_"] and (out.get(a["task"]) or {}).get("card") and not out[a["task"]]["ok"]:
                    out[a["task"]]["ok"] = dict(a, ok_at=a["at"])
            return [x["ok"] for x in out.values() if x["ok"]]
        try:
            over = read_json(exits_over_path(), {}) or {}
            old = dict(over)
            got = [e for e in (exit_entry(r, at, over) for r in _tasks_read(rows) or []) if e]
            if over != old:
                write_json(exits_over_path(), {k: v for k, v in over.items() if v >= at - EXIT_RED_S})
        except Exception as e:   # noqa: BLE001 — un extra: mai bloccare la push
            log(f"exits: non calcolate ({str(e)[:120]})")
            return []
        return sorted(got, key=lambda e: (-e["ok_at"], e["task"]))[:EXIT_MAX]
    raw = _memo("exits_summary", read, ttl=STEPS_CI_TTL_S, deps=[tasks_version])
    alias = state_alias()
    return [dict(e, session=alias.get(str(e["session"]), S.short_name(str(e["session"] or ""), prefixes())) or None) for e in raw]
