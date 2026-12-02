#!/usr/bin/env python3
"""sup-scheda-aperta-in-sessione-02-12 (02/12/2026, the maintainer from the app at 12:22: «Il suggerimento del modulo nuovo è
superato. Era stato già approvato in chat, ma continua ad apparire. Dobbiamo fare in modo che non succeda.»): a session with
an open card sees it at every message of the person and after /clear, with the card's id, what it asks, the options, the
advised one, the message's inbox id and the exact `task ok` command. The case: a choice card on a session of the second
account (pix-…); /clear at 11:23; at 11:46 the person wrote the ok from the app, which reaches a session of here through its
socket, as a peer message; nothing named the card in the new conversation, the session worked on the choice without `task ok`
and the card stayed in the app.

hook   SA1 SessionStart (clear, startup, resume, compact) of a session with a choice card: one line with the card's id, the
           task, what it asks, the options, the advised one and the command with --choice, the message's id still to fill
       SA2 a message typed in the session: the same line with this message's inbox id; the command, as written, with the
           chosen option, records the choice and closes the card; the next start names it no more
       SA3 an ok card: «richiesta di ok», the advice, the command without --choice
       SA4 the task written with the short name (no account prefix: the session was not live at `task add`) while the
           session runs as pix-…: named all the same; with a live session of that short name, the card stays hers
relay  SA5 a message from the app to a session of here: the text carries the block [cards]…[/cards] with the lines and the
           id of the message itself (the record `talk` writes, origin relay); the command, run by the session, records it
       SA6 a message from the app to a session on win: the block says how to write «Ok della persona: … scelta «X» «…»», with
           no command of the CLI, which is not there
       SA7 the person's words stay theirs: the app's chat (cm-core), the registry's quote and the hosts round do not take the
           block for words of the person
       SA8 no copies and no noise: the hook on a message that already carries the block adds no card line; another session's
           card is not named; with no card the relay's text is the same as before and the hook prints no card line; a
           message from the app to the master carries only its own cards, not the other sessions' (those stay in the
           line the hook prints at the messages typed there)
       SA9 the new messages in it and en
"""
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
proj = tmp / "proj"
proj.mkdir()
home = tmp / "home"
(home / ".claude").mkdir(parents=True)
(home / ".claude-pix").mkdir(parents=True)
state_dir = tmp / "state"
state_dir.mkdir()
(tmp / "relay").mkdir()
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(state_dir),
                           "accounts": {"personal": {"config_dir": str(home / ".claude")},
                                        "pix": {"config_dir": str(home / ".claude-pix"), "tmux_prefix": "pix-"}},
                           "default_account": "personal", "workspace": {"root": str(tmp), "root_session_name": "master"},
                           "relay": {"enabled": False, "dir": str(tmp / "relay")}, "registry": {"file": str(state_dir / "sessions.json")},
                           "hooks": {"local_time": {"enabled": False}, "session_kernel": {"enabled": False}},
                           "tasks": {"commitments_prompt": False}}))
talk_log = tmp / "talk.log"
fake_cm = tmp / "fake-cm"
fake_cm.write_text(f'#!/bin/sh\necho "$*" >> {talk_log}\nexit 0\n')
fake_cm.chmod(0o755)
TMUX = T.PrivateTmux()
ENV = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "TMUX", "TMUX_PANE", "CM_APPROVE_VIA", "CM_RELAY_CM", "CM_HOOK_TMUX_NAME")}
ENV.update({"CM_TASKS_DB": str(tmp / "tasks.db"), "CC_SUPERVISOR_CONFIG": str(cfg), "HOME": str(home), "CM_HOME": str(home),
            "CM_TASK_TALK_BIN": str(fake_cm), "CLAUDE_CONFIG_DIR": str(home / ".claude"), "CM_PROC_SCAN_PIDS": "", "CM_INBOX_WAIT_S": "3"},
           **TMUX.env)
os.environ.update(ENV)
for _k in ("CLAUDECODE", "CM_APPROVE_VIA", "TMUX_PANE"):
    os.environ.pop(_k, None)
CLI = str(T.SCRIPTS / "supervisor")
IT = json.loads((T.PLUGIN / "messages" / "it.json").read_text())
EN = json.loads((T.PLUGIN / "messages" / "en.json").read_text())


def cm(*args, stdin=None, env=None):
    p = subprocess.run([CLI, "task", *args], input=stdin, capture_output=True, text=True, env=dict(ENV, **(env or {})), timeout=60)
    return p.returncode, p.stdout, p.stderr


def add(tid, session):
    c = {"schema_version": 1, "task": {"id": tid, "title": f"unit {tid}", "plan": None,
                                       "where": {"project": str(proj), "session": session, "host": "local", "account": None},
                                       "check": {"cmd": "true", "cwd": None, "timeout_s": 30}, "perimeter": ["src/**"], "lane": "open",
                                       "depends_on": [], "route": "session", "hold": False, "attempts_max": 3, "data_class": "internal",
                                       "requested_by": "test"}}
    return cm("add", "-", stdin=json.dumps(c))


OPTS = ("Modulo nuovo", "Correggere il vecchio", "Funzione condivisa")


def choice_card(tid, what="Quale modulo usare per le statistiche del sito"):
    return cm("wait-ok", tid, "--what", what, "--where", "-", "--options", "|".join(OPTS),
              "--consiglio", "il modulo nuovo si prova da solo", "--consigliata", "1")


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


TK = load("cm_tasks_sa", T.SCRIPTS / "cm-tasks.py")
IB = load("cm_inbox_sa", T.SCRIPTS / "cm-inbox.py")
CORE = load("cm_core_sa", T.SCRIPTS / "cm-core.py")


def card_id(tid):
    con = TK.connect()
    try:
        c = TK.card_of(con, tid)
        return c["card_id"] if c else None
    finally:
        con.close()


def is_open(tid):
    con = TK.connect()
    try:
        return TK.open_card(con, tid) is not None
    finally:
        con.close()


def chosen(tid):
    return [a.get("choice") for a in json.loads(cm("show", tid, "--json")[1])["approvals"] if a.get("by_") and (a.get("what") or "") != "confirmed"]


def hook(ev, name, extra=None):
    p = dict({"session_id": f"sid-{name}", "cwd": str(proj)}, **(extra or {}))
    r = subprocess.run([sys.executable, str(T.SCRIPTS / "cm-hook.py"), ev], input=json.dumps(p), capture_output=True, text=True,
                       env=dict(ENV, CM_HOOK_TMUX_NAME=name), timeout=60)
    return r.stdout


def line_of(out, cid):
    return next((ln for ln in out.splitlines() if cid and cid in ln), "")


def command_in(ln, by="maintainer", choice=None):
    """Il comando fra apici inversi della riga, con il nome e l'opzione al posto dei segnaposto: la sessione fa cosi'."""
    m = re.search(r"`(supervisor task ok [^`]+)`", ln)
    if not m:
        return None
    cmd = m.group(1).replace("<nome>", by)
    if choice is not None:
        cmd = cmd.replace('"<opzione>"', f'"{choice}"')
    return shlex.split(cmd)


def transcript_line(path, text):
    now = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
    with open(path, "a") as f:
        f.write(json.dumps({"parentUuid": "p", "isSidechain": False, "type": "user", "message": {"role": "user", "content": text},
                            "timestamp": now, "uuid": "u", "promptSource": "typed", "turnOrigin": "human"}, ensure_ascii=False) + "\n")


# ------------------------------------------------------------------ i compiti, prima delle sessioni (come il 02/12: il
# compito della sessione pix-x scritto col nome breve, «x», quando la sessione non era ancora viva)
for tid, sess in (("stat", "sess"), ("okc", "sess"), ("mod", "sess"), ("pixc", "x"), ("yc", "y"), ("other", "altra"), ("winc", "win:x")):
    add(tid, sess)
for tid in ("stat", "mod", "pixc", "yc", "other", "winc"):
    choice_card(tid)
cm("wait-ok", "okc", "--what", "Pubblicare la pagina dei prezzi", "--where", "https://example.test/prezzi", "--consiglio", "è pronta e provata")
_con = TK.connect()
T.check("setup: the tasks are in the registry with the sessions as written, pixc with the short name x",
        {t: TK.get_task(_con, t)["session"] for t in ("stat", "pixc", "yc", "winc")} == {"stat": "sess", "pixc": "x", "yc": "y", "winc": "win:x"}
        and all(is_open(t) for t in ("stat", "okc", "mod", "pixc", "yc", "other", "winc")), "")
_con.close()
CID = {t: card_id(t) for t in ("stat", "okc", "mod", "pixc", "yc", "other", "winc")}

with TMUX as tm:
    for s in ("sess", "pix-x", "y", "pix-y", "altra", "vuota", "master"):
        tm("new-session", "-d", "-s", s, "sleep 600")
    pane = {s: tm("display-message", "-p", "-t", s, "#{pane_id}").stdout.strip() for s in ("sess", "pix-x", "y", "pix-y")}
    AS = {s: dict(TMUX.env, TMUX_PANE=pane[s], CLAUDECODE="1") for s in pane}

    # ------------------------------------------------------------------ SA1: all'avvio, anche dopo /clear
    for src in ("clear", "startup", "resume", "compact"):
        out = hook("SessionStart", "sess", {"source": src})
        ln = line_of(out, CID["stat"])
        T.check(f"SA1 SessionStart ({src}) of a session with a choice card: one line with the card's id, the task, what it asks, the options, the advised one and the command with --choice",
                ln and "stat" in ln and "Quale modulo usare per le statistiche del sito" in ln and all(f"«{o}»" in ln for o in OPTS)
                and "consigliata: «Modulo nuovo»" in ln and "`supervisor task ok stat --by <nome> --inbox <" in ln and '--choice "<opzione>"' in ln, out)
    T.check("SA1 the other cards of the session too, each on its line; another session's card is not named (SA8)",
            line_of(out, CID["okc"]) and line_of(out, CID["mod"]) and CID["other"] not in out and CID["winc"] not in out and CID["pixc"] not in out, out)

    # ------------------------------------------------------------------ SA3: la carta di ok
    ln = line_of(out, CID["okc"])
    T.check("SA3 an ok card: «richiesta di ok», what it asks, the advice to approve, the command without --choice",
            "richiesta di ok" in ln and "Pubblicare la pagina dei prezzi" in ln and "approvare" in ln
            and "`supervisor task ok okc --by <nome> --inbox <" in ln and "--choice" not in ln, ln)

    # ------------------------------------------------------------------ SA4: il nome breve senza il prefisso dell'account
    out = hook("SessionStart", "pix-x", {"source": "clear"})
    T.check("SA4 the task written with the short name x (the session was not live at task add), the session runs as pix-x: its card is named after /clear",
            CID["pixc"] in out and "pixc" in line_of(out, CID["pixc"]), out)
    rid_px = IB.put("pix-x", "Dall'utente via telefono. ok la prima", "supervisor", origin="relay")["id"]
    out = hook("UserPromptSubmit", "pix-x", {"prompt": "Dall'utente via telefono. ok la prima"})
    T.check("SA4 and at a message of the person, with that message's id", f"--inbox {rid_px}" in line_of(out, CID["pixc"]), out)
    out_py, out_y = hook("SessionStart", "pix-y", {"source": "clear"}), hook("SessionStart", "y", {"source": "clear"})
    T.check("SA4 a live session with the short name keeps its card: y names it, pix-y does not", CID["yc"] in out_y and CID["yc"] not in out_py, out_y + out_py)

    # ------------------------------------------------------------------ SA2: un messaggio scritto nella sessione
    tr = tmp / "sid-sess.jsonl"
    tr.write_text("")
    typed = "va bene, correggiamo il vecchio"
    out = hook("UserPromptSubmit", "sess", {"prompt": typed, "transcript_path": str(tr)})
    transcript_line(tr, typed)   # Claude Code la scrive dopo gli hook
    _recs = [json.loads(p.read_text()) for p in (state_dir / "inbox" / "sess").glob("*.json")]
    _rid = next((r["id"] for r in _recs if r.get("text") == typed), "?")
    ln = line_of(out, CID["stat"])
    T.check("SA2 a message typed in the session: the card's line with what, the options, the advised one and this message's inbox id in the command",
            ln and "Quale modulo usare" in ln and all(f"«{o}»" in ln for o in OPTS) and "consigliata: «Modulo nuovo»" in ln
            and f"`supervisor task ok stat --by <nome> --inbox {_rid} --choice \"<opzione>\"`" in ln, out)
    argv = command_in(ln, choice="Correggere il vecchio")
    rc, o2, e2 = (cm(*argv[2:], env=AS["sess"]) if argv else (None, "", "no command in the line"))
    T.check("SA2 the command as written, with the chosen option, records the choice and closes the card",
            rc == 0 and chosen("stat") == ["Correggere il vecchio"] and not is_open("stat"), f"{argv} rc={rc} {o2} {e2}")
    out = hook("SessionStart", "sess", {"source": "clear"})
    T.check("SA2 the next start names the decided card no more; the open ones stay", CID["stat"] not in out and line_of(out, CID["mod"]), out)

    # ------------------------------------------------------------------ il relay: un messaggio dell'app
    RL = load("cm_relay_sa", T.SCRIPTS / "cm-relay.py")
    TALKED = []

    def fake_run_cm(*args, timeout=None, env=None):
        """`talk` come la CLI: il record nella casella (che consuma il segno del relay), poi la consegna."""
        if args and args[0] == "talk":
            rec = IB.put(args[1], args[2], "supervisor", "")
            IB.mark(rec["id"], "delivered", "socket")
            TALKED.append((args[1], args[2], rec["id"]))
            return 0, "sent"
        return 0, ""
    RL.run_cm = fake_run_cm
    RL.is_live = lambda tm_: True
    RL._json_cmd = lambda *a, **k: []
    PREFIX = IT["relay.prompt_prefix_phone"]

    # ------------------------------------------------------------------ SA5: a una sessione di qui
    words = "ok la proposta, vai col modulo nuovo"
    ok5, msg5 = RL.execute({"op": "prompt", "session": "sess", "arg": words, "device": "phone", "by": "maintainer"})
    name5, text5, rid5 = TALKED[-1] if TALKED else ("", "", "")
    rec5 = IB.load(rid5) or {}
    ln = line_of(text5, CID["mod"])
    T.check("SA5 a message from the app to a session of here: the text carries the block [cards]…[/cards] after the person's words",
            ok5 and name5 == "sess" and text5.startswith(PREFIX + " " + words) and "\n\n[cards]\n" in text5 and text5.rstrip().endswith("[/cards]"), text5)
    T.check("SA5 the block names each open card of the session with the id of this very message (the record talk wrote, origin relay)",
            ln and all(f"«{o}»" in ln for o in OPTS) and f"`supervisor task ok mod --by <nome> --inbox {rid5} --choice \"<opzione>\"`" in ln
            and line_of(text5, CID["okc"]) and CID["stat"] not in text5 and rec5.get("origin") == "relay" and rec5.get("to") == "sess", f"{text5}\n{rec5}")
    argv = command_in(ln, choice="Modulo nuovo")
    rc, o5, e5 = (cm(*argv[2:], env=AS["sess"]) if argv else (None, "", "no command in the block"))
    T.check("SA5 the command of the block, run by the session, records the person's choice",
            rc == 0 and chosen("mod") == ["Modulo nuovo"] and not is_open("mod"), f"{argv} rc={rc} {o5} {e5}")

    # ------------------------------------------------------------------ SA6: a una sessione su win
    words6 = "per winc va bene il modulo nuovo"
    ok6, _m6 = RL.execute({"op": "prompt", "session": "win:x", "arg": words6, "device": "phone", "by": "maintainer"})
    name6, text6, rid6 = TALKED[-1] if TALKED else ("", "", "")
    ln = line_of(text6, CID["winc"])
    T.check("SA6 a message from the app to a session on win: the block names its card and says how to write the line «Ok della persona: … scelta «X» «…»»; no CLI command there",
            ok6 and name6 == "win:x" and "\n\n[cards]\n" in text6 and ln and all(f"«{o}»" in ln for o in OPTS) and "consigliata: «Modulo nuovo»" in ln
            and "Ok della persona: winc scelta «<opzione>» «<le sue parole esatte>»" in ln and "supervisor task ok" not in text6, text6)

    # ------------------------------------------------------------------ SA7: le parole della persona restano sue
    block = "\n\n[cards]\nSchede aperte.\nScheda wabc di winc, scelta: x. Opzioni: «Modulo nuovo» | «Funzione condivisa»; consigliata: «Modulo nuovo».\n[/cards]"
    T.check("SA7 the app's chat (cm-core) shows the person's words without the block, origin phone",
            CORE._origin_of(PREFIX + " " + words + block) == (words, "phone") and (not text5 or CORE._origin_of(text5) == (words, "phone")), str(CORE._origin_of(PREFIX + " " + words + block)))
    T.check("SA7 the registry's quote is the person's words, not the block", TK._user_words(PREFIX + " " + words + block) == words, TK._user_words(PREFIX + " " + words + block))
    HS = load("cm_hosts_sa", T.SCRIPTS / "cm-hosts.py")
    IB.put("win:x", PREFIX + " " + words6 + block, "supervisor", origin="relay")
    bad = HS.register_ok("win", ["win:x"], None, "winc", "Funzione condivisa", "Funzione condivisa")
    T.check("SA7 the hosts round does not take words found only in the block for the person's (an option's label)", bad[0] is False and is_open("winc"), str(bad))
    good = HS.register_ok("win", ["win:x"], None, "winc", "Modulo nuovo", words6)
    T.check("SA7 the person's words register the choice, as before", good[0] is True and chosen("winc") == ["Modulo nuovo"], str(good))

    # ------------------------------------------------------------------ SA8: niente copie, niente rumore
    out = hook("UserPromptSubmit", "sess", {"prompt": text5})
    T.check("SA8 the hook on a message that already carries the block adds no card line (no second copy)", CID["okc"] not in out, out)
    n_before = len(TALKED)
    ok8, _m8 = RL.execute({"op": "prompt", "session": "vuota", "arg": "come va?", "device": "phone", "by": "maintainer"})
    T.check("SA8 a session with no card: the relay's text is the same as before, no block",
            ok8 and len(TALKED) == n_before + 1 and TALKED[-1][1] == PREFIX + " come va?", str(TALKED[-1:]))
    ok8m, _m8m = RL.execute({"op": "prompt", "session": "master", "arg": "a che punto siamo?", "device": "phone", "by": "maintainer"})
    T.check("SA8 a message from the app to the master, with other sessions' cards open: only its own would go in the block, so none here",
            ok8m and TALKED[-1][0] == "master" and TALKED[-1][1] == PREFIX + " a che punto siamo?" and is_open("other"), str(TALKED[-1:]))
    IB.put("vuota", "Dall'utente via telefono. ciao", "supervisor", origin="relay")
    out = hook("UserPromptSubmit", "vuota", {"prompt": "Dall'utente via telefono. ciao"})
    out_s = hook("SessionStart", "vuota", {"source": "clear"})
    T.check("SA8 a session with no card: no card line from the hook, at a message or at the start", "Scheda " not in out and "Scheda " not in out_s, out + out_s)

# ------------------------------------------------------------------ SA9: i messaggi
KEYS = ("tasks.cards_head", "tasks.card_line_choice", "tasks.card_line_ok", "tasks.card_rec_yes", "tasks.card_rec_no", "tasks.card_rec_none",
        "tasks.card_choice_arg", "tasks.card_cmd", "tasks.card_inbox_later", "tasks.card_how_inbox", "tasks.card_how_later",
        "tasks.card_how_remote_choice", "tasks.card_how_remote_ok", "tasks.cards_more")
T.check("SA9 the new messages are in it and en", all(k in IT and k in EN and IT[k].strip() and EN[k].strip() for k in KEYS),
        str([k for k in KEYS if k not in IT or k not in EN]))
_prose = {k: re.sub(r"`[^`]*`|--\w+|<[^>]*>|\{\w+\}|supervisor task ok", "", IT.get(k, "")) for k in KEYS}   # i comandi e i segnaposto restano come sono
T.check("SA9 the Italian ones speak Italian", not any(re.search(r"\b(the|card|choice|when|record|message)\b", v) for v in _prose.values()),
        str([v for v in _prose.values() if re.search(r"\b(the|card|choice|when|record|message)\b", v)]))

T.finish()
