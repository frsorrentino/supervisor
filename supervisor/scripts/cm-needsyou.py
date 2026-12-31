#!/usr/bin/env python3
"""supervisor needs-you — la sessione dice che le serve la persona (14/10/2026, contratto 1.68; 23/10, contratto 1.80).

  supervisor needs-you "<cosa serve>" [--until "<comando>"] [--expires 2h]
                                          questa sessione e' ferma per te: login, un codice, un tasto, un file
  supervisor needs-you "<cosa>" --now [--expires 2m]
                                          scade in un minuto o due (impronta, passkey, codice, tasto): suona sempre
  supervisor needs-you "<cosa>" --task ID  la richiesta va sulla sessione del compito (24/10, contratto 1.84)
  supervisor needs-you "<cosa>" --session NOME [--from CHI]
                                          da fuori da una sessione: la richiesta va sulla sessione NOME (13/11)
  supervisor needs-you --clear            non serve piu' (lo fa anche il prompt dopo, da solo)
  supervisor needs-you list               le richieste aperte, di ogni sessione (anche ls, show, status)

Per una cosa che solo la persona puo' fare. La sessione passa a «ferma per te» con il motivo: il relay la mette in
cima a «Serve te» su telefono e orologio, con un avviso e i promemoria, e la master la vede nella sua casella e in una
riga a ogni prompt. Il file e' <state_dir>/needs-you/<session_id>.json; l'hook UserPromptSubmit della sessione lo
toglie al prompt dopo.

Come si chiude da sola (23/10/2026, la segnalazione delle 18:39: «le richieste in attesa appaiano solo quando ci sono
davvero e scompaiano quando non ci sono piu'»): con `--until "<comando>"` il relay prova il comando a ogni push (al
massimo una volta al minuto, 10 s di tempo, nella cartella di chi ha chiesto) e quando esce 0 toglie la voce e avvisa
la sessione in casella; con `--expires 2h` (s, m, h, d; senza: 24 h) la voce scade da sola, con un avviso alla
sessione. Dall'app il tasto «Fatto» (op attention_done) la chiude e avvisa la sessione.

Urgente (22/12/2026, contratto 1.180: alle 17:31 una richiesta di impronta e' durata due minuti e la persona, al PC nella
chat giusta, non l'ha vista): con `--now` la voce porta `urgent`, in sessions, in attention, nell'evento e nella sua
sveglia, e l'evento non e' mai quieto, neanche con la persona al PC (at_pc).

Legata a un compito (24/10/2026, contratto 1.84: la master chiede il codice di accoppiamento per un compito di
win:ads-widget, ed e' win:ads-widget che deve passare in «Aspettano te»): con `--task ID` la voce va sulla sessione del
compito (la sessione del registro, o `where.session` del contratto), con `task` e `from` (chi l'ha chiesta). Se il
compito non ha una sessione viva resta su chi chiede, come prima, sempre con `task`.

Da fuori da una sessione (13/11/2026, supervisor-sportello-rc-13-11: lo sportello, che e' `claude remote-control` e non
una sessione, quando non riesce a registrarsi): con `--session NOME` la voce va sulla sessione NOME, con `from` = il
valore di `--from`. Se NOME non e' viva il testo va nella sua casella, e lo legge quando torna.
"""
import importlib.util
import json
import os
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_EXPIRES_S = 86400
DURATION_RE = re.compile(r"^(\d+)([smhd])$")
UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def _load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cm = _load("cm-config")
CFG = cm.load(warn=False)
M = lambda k, **kw: cm.msg(CFG, k, **kw)  # noqa: E731


def parse_duration(text):
    """«2h», «30m», «1d», «90s» → secondi; None se non si legge."""
    m = DURATION_RE.match(str(text or "").strip())
    return int(m.group(1)) * UNITS[m.group(2)] if m else None


def parse_args(argv):
    """(parole del motivo, until, expires_s, task, errore). 17/10/2026: un'opzione sconosciuta e' un errore, non un motivo."""
    words, until, expires, task, i = [], None, None, None, 0
    while i < len(argv):
        a = argv[i]
        if a in ("--until", "--expires", "--task"):
            if i + 1 >= len(argv):
                return words, until, expires, task, M("needs_you.option_needs_value", opt=a)
            if a == "--until":
                until = argv[i + 1].strip()
            elif a == "--task":
                task = argv[i + 1].strip()
            else:
                expires = parse_duration(argv[i + 1])
                if expires is None:
                    return words, until, expires, task, M("needs_you.bad_expires", value=argv[i + 1])
            i += 2
            continue
        if a.startswith("-") and a != "--clear":
            return words, until, expires, task, M("needs_you.unknown_option", opt=a)
        words.append(a)
        i += 1
    return words, until, expires, task, None


def own_row():
    """La riga di `sessions` di chi chiama: la sessione tmux del riquadro (TMUX_PANE), come `talk` per il mittente."""
    sessions = _load("cm-sessions")
    pane = os.environ.get("TMUX_PANE", "")
    name = (sessions.tmux("display-message", "-p", "-t", pane, "#{session_name}") or "").strip() if pane else ""
    if not name:
        return None
    return next((r for r in sessions.collect(read_screen=False) if (r.get("tmux") or r.get("name")) == name and r.get("session_id")), None)


def task_session(tid):
    """La sessione di un compito del registro (la colonna session, altrimenti where.session del contratto), o None;
    False se il compito non c'e'."""
    try:
        tasks = _load("cm-tasks")
        con = tasks.connect(create=False)
    except Exception:   # noqa: BLE001 — registro rotto: come un compito sconosciuto
        return False
    if con is None:
        return False
    r = con.execute("SELECT session, contract FROM tasks WHERE id=?", (tid,)).fetchone()
    if not r:
        return False
    try:
        where = json.loads(r["contract"])["task"].get("where") or {}
    except (ValueError, KeyError, TypeError):
        where = {}
    return r["session"] or where.get("session") or None


def session_row(name):
    """La riga viva (con session_id) di una sessione per nome tmux, nome o nome corto («win:x» e «win-x» valgono uguale)."""
    sessions = _load("cm-sessions")
    want = {name, name.replace(":", "-")}
    for r in sessions.collect(read_screen=False):
        if r.get("session_id") and r.get("status") != "dead" and ({r.get("tmux"), r.get("name"), str(r.get("tmux") or "").replace(":", "-")} & want):
            return r
    return None


def pop_option(argv, opt):
    """(valore di `opt` o None, argv senza l'opzione, errore): le opzioni di `--session`, fuori da parse_args."""
    if opt not in argv:
        return None, argv, None
    i = argv.index(opt)
    if i + 1 >= len(argv) or not argv[i + 1].strip() or argv[i + 1].startswith("--"):
        return None, argv, M("needs_you.option_needs_value", opt=opt)
    return argv[i + 1].strip(), argv[:i] + argv[i + 2:], None


def for_session(name, reason, until=None, expires_s=None, from_=None, urgent=False):
    """La richiesta di chi non e' una sessione, sulla sessione `name`; se non e' viva, nella sua casella."""
    row = session_row(name)
    if row:
        return mark(row, reason, until=until, expires_s=expires_s, cwd=os.getcwd(), from_=from_, urgent=urgent)
    try:
        _load("cm-inbox").put(name, M("needs_you.to_master", name=from_ or "supervisor", reason=reason), from_ or "supervisor", sender_kind="system")   # 1.179
    except Exception as e:   # noqa: BLE001
        print(f"{M('needs_you.no_session_named', name=name)} ({e})", file=sys.stderr)
        return 3
    print(M("needs_you.session_away", name=name, reason=reason))
    return 0


def start_path(name):
    safe = "".join(c if c.isalnum() or c in "-_." else "-" for c in str(name))
    return Path(cm.expand(CFG["state_dir"])) / "needs-you" / f"start-{safe}.json"


def starting(name, question, cwd=None):
    """19/11/2026 (supervisor-avvio-domanda-19-11, regola n3): un avvio senza mani (launch, servizio d'avvio, «Riapri»)
    fermo su una domanda per la persona (la fiducia della cartella, l'accesso). La sessione non ha ancora un session_id:
    la richiesta va in needs-you/start-<nome>.json, col testo della domanda. La chiude il SessionStart della sessione,
    il relay quando la vede partita, o «Fatto» dall'app."""
    f = start_path(name)
    f.parent.mkdir(parents=True, exist_ok=True)
    now = int(time.time())
    q = " ".join(str(question or "").split())[:160]
    rec = {"reason": M("needs_you.start_reason", name=name, question=q), "question": q, "at": now, "name": name, "session": name,
           "source": "start", "cwd": str(cwd or ""), "expires_at": now + DEFAULT_EXPIRES_S}
    f.write_text(json.dumps(rec, ensure_ascii=False))
    R = CFG.get("relay") or {}
    if R.get("enabled"):
        try:
            rd = Path(cm.expand(R.get("dir") or "~/.cc-supervisor/relay")) / "push-req"
            rd.mkdir(parents=True, exist_ok=True)
            (rd / "hook").touch()
        except OSError:
            pass
    print(rec["reason"])
    return 0


def wake_relay():
    """Chiede al demone del relay una push subito (push-req), se il relay e' acceso."""
    R = CFG.get("relay") or {}
    if not R.get("enabled"):
        return
    try:
        rd = Path(cm.expand(R.get("dir") or "~/.cc-supervisor/relay")) / "push-req"
        rd.mkdir(parents=True, exist_ok=True)
        (rd / "hook").touch()
    except OSError:
        pass


LIST_WORDS = ("list", "ls", "show", "status")


def listing():
    """Le richieste aperte. 31/12/2026 (supervisor-needs-you-elenco-28-12): due volte `needs-you list` ha aperto una richiesta alla
    persona col testo «list»."""
    now, rows = time.time(), []
    for f in (Path(cm.expand(CFG["state_dir"])) / "needs-you").glob("*.json"):
        try:
            r = json.loads(f.read_text())
            if float(r.get("expires_at") or now + 1) > now:
                rows.append((float(r.get("at") or 0), r))
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    for at, r in sorted(rows, key=lambda x: x[0]):
        print(M("needs_you.list_row", at=time.strftime("%d/%m %H:%M", time.localtime(at)), name=r.get("name") or "?", reason=r.get("reason") or "")
              + (f" · {r['task']}" if r.get("task") else ""))
    if not rows:
        print(M("needs_you.list_none"))
    return 0


def main(argv):
    if len(argv) == 1 and argv[0].strip().lower() in LIST_WORDS:   # una parola sola: con altro intorno e' un testo per la persona
        return listing()
    if argv[:1] == ["--starting"]:
        if len(argv) < 3 or not argv[1].strip():
            print(M("needs_you.usage"), file=sys.stderr)
            return 2
        cwd_, rest, _ = pop_option(argv[2:], "--cwd")
        return starting(argv[1].strip(), " ".join(rest), cwd_)
    urgent = "--now" in argv
    session, argv, err = pop_option([a for a in argv if a != "--now"], "--session")
    from_, argv, err2 = pop_option(argv, "--from")
    words, until, expires, task, err3 = parse_args(argv)
    err = err or err2 or err3
    if err:
        print(err, file=sys.stderr)
        print(M("needs_you.usage"), file=sys.stderr)
        return 2
    if session:
        reason = " ".join(" ".join(words).split())[:200]
        if not reason or reason == "--clear":
            print(M("needs_you.usage"), file=sys.stderr)
            return 2
        return for_session(session, reason, until=until, expires_s=expires, from_=from_, urgent=urgent)
    row = own_row()
    if not row:
        print(M("needs_you.no_session"), file=sys.stderr)
        return 3
    if words and words[0] == "--clear":
        f = Path(cm.expand(CFG["state_dir"])) / "needs-you" / f"{row['session_id']}.json"
        if f.exists():
            f.unlink(missing_ok=True)
            wake_relay()   # 22/12: chiusa, la richiesta restava sull'app fino al battito dopo (42 s, visto da supervisor-app)
        print(M("needs_you.cleared"))
        return 0
    reason = " ".join(" ".join(words).split())[:200]
    if not reason:
        print(M("needs_you.usage"), file=sys.stderr)
        return 2
    if task:
        sess = task_session(task)
        if sess is False:
            print(M("needs_you.no_task", task=task), file=sys.stderr)
            return 2
        target = session_row(sess) if sess else None
        asker = row.get("tmux") or row.get("name")
        if target and (target.get("tmux") or target.get("name")) != asker:
            return mark(target, reason, until=until, expires_s=expires, cwd=os.getcwd(), task=task, from_=asker, urgent=urgent)
        return mark(row, reason, until=until, expires_s=expires, cwd=os.getcwd(), task=task, urgent=urgent)
    return mark(row, reason, until=until, expires_s=expires, cwd=os.getcwd(), urgent=urgent)


def mark(row, reason, until=None, expires_s=None, cwd=None, task=None, from_=None, source=None, quiet=False, urgent=False):
    """La sessione della riga e' ferma per la persona: il file, la casella della master e la push. Anche da fuori
    (21/10/2026: cm-resume-quota.py, per una sessione senza finestra ferma sull'avviso di ripresa). 23/10: `until`
    (il comando che dice «fatto», lo prova il relay), `expires_s` (senza: un giorno), `cwd` (dove provarlo). 24/10:
    `task` (il compito a cui e' legata) e `from_` (la sessione che l'ha chiesta, quando non e' questa). 16/11
    (supervisor-blocco-permanente-16-11): `source` «block» per un blocco letto dalla trascrizione (il login): il prompt
    dopo non la toglie, la toglie un turno riuscito; `quiet` niente righe sullo stdout (da un hook o dal sondatore). 22/12:
    `urgent` (--now) una cosa che scade in un minuto o due."""
    d = Path(cm.expand(CFG["state_dir"])) / "needs-you"
    f = d / f"{row['session_id']}.json"
    d.mkdir(parents=True, exist_ok=True)
    name = row.get("tmux") or row.get("name")
    now = int(time.time())
    rec = {"reason": reason, "at": now, "name": name, "expires_at": now + int(expires_s or DEFAULT_EXPIRES_S)}
    # 12/12/2026 (supervisor-sessioni-locali-recap-12-12): da una sessione privata il motivo resta al telefono (relay
    # cifrato), alla master (un modello cloud) arriva solo che serve la persona
    private = cm.session_private() or str(row.get("session_id") or "") in cm.private_sessions(CFG)["ids"]
    if private:
        rec["private"] = True
    if until:
        rec["until"] = str(until)[:500]
        rec["cwd"] = str(cwd or "")
    if task:
        rec["task"] = str(task)[:120]
    if from_:
        rec["from"] = str(from_)[:120]
    if urgent:
        rec["urgent"] = True
    if source:
        rec["source"] = str(source)[:40]
    f.write_text(json.dumps(rec, ensure_ascii=False))
    # la master lo sa in silenzio: un record gia' consegnato nella sua casella, e la riga del suo hook a ogni prompt
    master = str((CFG.get("workspace") or {}).get("root_session_name") or "master")
    if name != master:
        try:
            inbox = _load("cm-inbox")
            rec_m = inbox.put(master, M("needs_you.to_master_private", name=name) if private else M("needs_you.to_master", name=name, reason=reason), name,
                              sender_kind="system")   # 1.179: una copia automatica, non uno scambio
            inbox.mark(rec_m["id"], "delivered", "silent")
        except Exception:   # noqa: BLE001
            pass
    # la push subito, come l'hook: con il demone vivo basta toccare la richiesta
    R = CFG.get("relay") or {}
    if R.get("enabled"):
        try:
            rd = Path(cm.expand(R.get("dir") or "~/.cc-supervisor/relay")) / "push-req"
            rd.mkdir(parents=True, exist_ok=True)
            (rd / "hook").touch()
        except OSError:
            pass
    if quiet:
        return 0
    print(M("needs_you.saved", name=name, reason=reason) + (" " + M("needs_you.saved_for", task=task, by=from_) if from_ and task else ""))
    if until:
        print(M("needs_you.saved_until", cmd=rec["until"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
