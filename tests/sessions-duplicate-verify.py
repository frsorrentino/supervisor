#!/usr/bin/env python3
"""Contromisure ai doppioni di sessione (08/12/2026, supervisor-doppioni-08-12).

L'utente alle 16:43 dal telefono: «possiamo predisporre contromisura per apertura master doppione? ed eventuale tasto
di chiusura doppione in elenco sessioni se dovesse capitare con master o altra sessione?». Il caso: dopo il riavvio
dello Yoga «master» (staccata, 16:35:35) e «master-2» (aperta col wrapper della shell, `claude -c`, 16:36:45) hanno
ripreso la stessa conversazione; la master ha chiuso la prima e rinominato in tmux la seconda in «master», ma il nome
peer restava «master-2», e `task approve --inbox` rifiutava gli ok arrivati nella casella di «master-2».

SD1  sessions: i doppioni. Stessa conversazione: resta quella col nome giusto (la cartella lo dice), poi quella
     attaccata, poi la prima aperta; l'altra ha duplicate_of. «X-N» nella stessa cartella di una «X» viva e' un
     doppione di X; in un'altra cartella no; le sessioni di un altro host si confrontano fra loro. `sessions --json`
     porta duplicate_of (null per le altre)
SD2  holder: chi tiene gia' la conversazione che un avvio aprirebbe. --resume ID → la sessione viva con quell'id;
     --continue → quella con l'ultima conversazione della cartella; la radice → la master viva, comunque; niente → "";
     mai una voce del registro la cui sessione tmux non c'e' piu' (parcheggiata, operator-verify P4)
SD3  launch: --resume di una conversazione gia' aperta, --continue sulla stessa, la radice con la master viva → nessuna
     «-2», exit 0, dice dove e' aperta; una conversazione diversa nella stessa cartella apre ancora «alfa-2», che
     `sessions --json` segna come doppione di alfa
SD4  il wrapper della shell: `claude -c` nella radice con la master viva si attacca alla master, nessuna «master-2»
SD5  op del relay close_duplicate (arg: nome): fuori da OPS, accettata sempre, offerta in /state.ops solo con un doppione; chiude («Chiudi subito») il doppione staccato; rifiuta quella
     attaccata, quella col nome giusto, una che non e' un doppione e una che non c'e'
SD6  task approve --inbox: un ok nella casella del nome peer della sessione che chiama («master-2», il processo claude
     antenato si chiama cosi' nel registro di Claude Code) vale, solo in tmux; quello della casella di un'altra sessione no
"""
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
home = tmp / "home"
ws = home / "ws"
for d in (".claude/sessions", ".claude-pixel/sessions", "ws/alfa", "ws/beta"):
    (home / d).mkdir(parents=True)
state, rdir = tmp / "state", tmp / "relay"
for d in (state, rdir):
    d.mkdir()
cfg = tmp / "config.json"
argslog = tmp / "args.log"
FAKE = T.ROOT / "tests" / "lib" / "fake-claude.sh"
cfg.write_text(json.dumps({
    "language": "it", "state_dir": str(state), "default_account": "personale",
    "workspace": {"root": str(ws), "root_session_name": "master"},
    "accounts": {"personale": {"config_dir": str(home / ".claude"), "shape": "circle"},
                 "lavoro": {"config_dir": str(home / ".claude-pixel"), "tmux_prefix": "pix-", "shape": "square"}},
    "session": {"dialog_patterns": ["trust (this|the) folder"], "startup_timeout_s": 20, "death_check_s": 1},
    "sessions": {"max_sessions": 50},
    "terminal": {"backend": "none"},
    "registry": {"file": str(tmp / "registry.json")},
    "tabs": {"color_registry": str(tmp / "colors")},
    "relay": {"enabled": False, "dir": str(rdir), "duplicate_prompt_s": 0},
}))
fake_cm = tmp / "supervisor"
fake_cm.write_text("#!/bin/sh\ncase \"$1\" in sessions) echo '[]' ;; registry) echo '{\"sessioni\": []}' ;; *) exit 1 ;; esac\n")
fake_cm.chmod(0o755)
for k in ("TMUX", "TMUX_PANE", "CLAUDECODE", "CM_HOOK_TMUX_NAME"):
    os.environ.pop(k, None)
os.environ.update({"HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg), "CM_RELAY_CM": str(fake_cm),
                   "CM_PROC_SCAN_PIDS": "", "CM_RELAY_NO_PUSH": "1", "LANG": "it_IT.UTF-8"})
IT = json.loads((T.ROOT / "supervisor/messages/it.json").read_text(encoding="utf-8"))


def load(name, tag="_sd"):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_") + tag, T.SCRIPTS / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def check(name, fn):
    """Un controllo che non si ferma: sul codice di prima una funzione che manca e' un rosso, non un traceback."""
    try:
        ok, info = fn()
    except BaseException:   # noqa: BLE001 — anche SystemExit
        import traceback
        ok, info = False, traceback.format_exc().strip().splitlines()[-1]
    T.check(name, bool(ok), str(info)[:700])


def row(key, cwd, sid="", attached=False, started=0, host=None, account="personale", status="idle"):
    r = {"name": key, "tmux": key, "cwd": str(cwd), "session_id": sid, "attached": attached, "started_at": started,
         "account": account, "status": status}
    if host:
        r.update(host=host, tmux="")
    return r


CS = load("cm-sessions")


# ------------------------------------------------------------------ SD1
def sd1():
    today = [row("master", ws, "f9e350db", attached=False, started=1), row("master-2", ws, "f9e350db", attached=True, started=2),
             row("beta", ws / "beta", "b1")]
    d1 = CS.duplicates(today)
    wrong = [row("alfa-2", ws / "alfa", "a1", attached=True, started=5), row("alfa-3", ws / "alfa", "a1", started=3)]
    d2 = CS.duplicates(wrong)
    first = [row("alfa-2", ws / "alfa", "a1", started=5), row("alfa-3", ws / "alfa", "a1", started=3)]
    d3 = CS.duplicates(first)
    folder = [row("alfa", ws / "alfa", "a1"), row("alfa-2", ws / "alfa", "a2"), row("beta-2", ws / "alfa", "b2"),
              row("pix-alfa", ws / "alfa", "p1", account="lavoro"), row("pix-alfa-2", ws / "alfa", "", account="lavoro")]
    d4 = CS.duplicates(folder)
    other = [row("beta", ws / "beta", "b1"), row("beta-2", ws / "alfa", "b9")]
    d5 = CS.duplicates(other)
    hosts = [row("win:alfa", "D:\\cm\\alfa", "w1", host="win"), row("win:alfa-2", "D:\\cm\\alfa", "w1", host="win", started=9),
             row("alfa", ws / "alfa", "w1")]
    d6 = CS.duplicates(hosts)
    dead = CS.duplicates([row("alfa", ws / "alfa", "a1"), row("alfa-2", ws / "alfa", "a1", status="dead")])
    ok = (d1 == {"master-2": "master"} and d2 == {"alfa-3": "alfa-2"} and d3 == {"alfa-2": "alfa-3"}
          and d4 == {"alfa-2": "alfa", "pix-alfa-2": "pix-alfa"} and d5 == {} and d6 == {"win:alfa-2": "win:alfa"} and dead == {})
    return ok, (d1, d2, d3, d4, d5, d6, dead)


check("SD1 duplicates: the same conversation keeps the right name (from the folder), then the attached one, then the "
      "first opened; «X-N» in the folder of a live «X»; never across folders, hosts or with a dead row", sd1)


# ------------------------------------------------------------------ SD2
def sd2():
    proj = home / ".claude" / "projects" / CS.re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(ws / "alfa"))
    proj.mkdir(parents=True, exist_ok=True)
    (proj / "a0.jsonl").write_text("{}\n")
    time.sleep(0.05)
    (proj / "a1.jsonl").write_text("{}\n")
    live = [row("alfa", ws / "alfa", "a1"), row("master", ws, "m1"), row("beta", ws / "beta", "b1"), dict(row("gamma", ws / "gamma", "g1"), attached=None)]
    CS.collect = lambda read_screen=True: [dict(r) for r in live]
    got = [CS.holder(str(ws / "alfa"), resume="a1"), CS.holder(str(ws / "alfa"), cont=True, account="personale"),
           CS.holder(str(ws)), CS.holder(str(ws), cont=True), CS.holder(str(ws / "alfa"), resume="a0"),
           CS.holder(str(ws / "beta"), cont=True), CS.holder(str(ws / "alfa")), CS.holder(str(ws / "gamma"), resume="g1")]
    return got == ["alfa", "alfa", "master", "master", "", "", "", ""], got


check("SD2 holder: --resume of a live conversation → that session; --continue → the session with the folder's latest "
      "conversation; the root → the live master; otherwise nothing, nor a registry entry whose tmux session is gone (parked)", sd2)


# ------------------------------------------------------------------ SD3, SD4 (tmux privato, claude finto)
def env(**extra):
    e = {"PATH": os.environ["PATH"], "HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg),
         "CM_TMUX_ARGS": tm.env["CM_TMUX_ARGS"], "CM_CLAUDE_BIN": str(FAKE), "CM_PROC_SCAN_PIDS": "",
         "FAKE_CLAUDE_ARGS_LOG": str(argslog), "LANG": "it_IT.UTF-8"}
    e.update(extra)
    return e


def run(script, *args):
    exe = [sys.executable, str(T.SCRIPTS / script)] if script.endswith(".py") else [str(T.SCRIPTS / script)]
    return subprocess.run(exe + list(args), capture_output=True, text=True, env=env(), timeout=120)


def names():
    return sorted(x for x in tm("list-sessions", "-F", "#{session_name}").stdout.split() if x not in ("seed", "runner"))


def live_session(name, cwd, sid):
    """Una sessione viva come la vede supervisor: un riquadro tmux e la voce del registro di Claude Code del suo processo."""
    tm("new-session", "-d", "-s", name, "-c", str(cwd), "bash", "--norc")
    pid = int(tm("list-panes", "-t", f"={name}", "-F", "#{pane_pid}").stdout.split()[0])
    (home / ".claude" / "sessions" / f"{pid}.json").write_text(json.dumps({
        "pid": pid, "sessionId": sid, "cwd": str(cwd), "startedAt": int(time.time() * 1000), "kind": "interactive",
        "tmux": f"{name}:0.0", "name": name, "status": "idle", "version": "2.1.339"}))
    return pid


def n_launches():
    return len(argslog.read_text().splitlines()) if argslog.exists() else 0


with T.PrivateTmux() as tm:
    subprocess.run(["tmux", "-L", tm.socket, "new-session", "-d", "-s", "seed", "bash", "--norc"], env=env(), check=True)
    live_session("alfa", ws / "alfa", "a1")
    live_session("master", ws, "m1")
    n0 = n_launches()
    r1 = run("cm-launch.sh", str(ws / "alfa"), "--resume", "a1", "--no-window")
    r2 = run("cm-launch.sh", str(ws / "alfa"), "--continue", "--no-window")
    r3 = run("cm-launch.sh", str(ws), "--continue", "--no-window")
    r3b = run("cm-launch.sh", str(ws), "--no-window")
    T.check("SD3 launch of a conversation already open (--resume, --continue) or of the root with the master alive: no «-2», "
            "exit 0, it says where the conversation is open",
            [r.returncode for r in (r1, r2, r3, r3b)] == [0, 0, 0, 0] and names() == ["alfa", "master"] and n_launches() == n0
            and "alfa" in r1.stdout and "master" in r3.stdout and "master" in r3b.stdout,
            f"{[r.returncode for r in (r1, r2, r3, r3b)]} {names()} {r1.stdout[-300:]} {r1.stderr[-300:]} {r3b.stdout[-200:]}")
    r4 = run("cm-launch.sh", str(ws / "alfa"), "--resume", "a0", "--no-window")
    rows4 = json.loads(run("cm-sessions.py", "--json", "--no-screen").stdout or "[]")
    dup4 = {(x.get("tmux") or x.get("name")): x.get("duplicate_of", "missing") for x in rows4}
    T.check("SD3 another conversation of the same folder still opens «alfa-2»; `sessions --json` marks it as a duplicate of "
            "alfa (duplicate_of), the others null",
            r4.returncode == 0 and names() == ["alfa", "alfa-2", "master"]
            and dup4.get("alfa-2") == "alfa" and dup4.get("alfa") is None and dup4.get("master") is None, f"{r4.returncode} {names()} {dup4} {r4.stderr[-300:]}")
    tab4 = run("cm-sessions.py", "--no-screen").stdout
    T.check("SD3 the table of `supervisor sessions` says it too: «doppione di alfa» on alfa-2's line only",
            any("alfa-2" in ln and "doppione di alfa" in ln for ln in tab4.splitlines()) and tab4.count("doppione di") == 1, tab4[-600:])
    tm("kill-session", "-t", "=alfa-2")

    # SD4: il wrapper della shell (serve un tty per l'attach: dentro un runner)
    c4 = json.loads(cfg.read_text())
    c4["shell"] = {"wrappers": {"claude": "personale"}}
    cfg.write_text(json.dumps(c4))
    SH = T.PLUGIN / "shell" / "supervisor.sh"
    n4 = n_launches()
    runner = (f"env -u TMUX PATH='{os.environ['PATH']}' HOME='{home}' CM_HOME='{home}' CC_SUPERVISOR_CONFIG='{cfg}' CM_TMUX_ARGS='{tm.env['CM_TMUX_ARGS']}' "
              f"CM_CLAUDE_BIN='{FAKE}' FAKE_CLAUDE_ARGS_LOG='{argslog}' CM_PROC_SCAN_PIDS='' bash -c 'source \"{SH}\"; cd \"{ws}\"; claude -c'; sleep 6")
    tm("new-session", "-d", "-s", "runner", "-x", "100", "-y", "24", runner)

    def attached_master():
        out = tm("list-sessions", "-F", "#{session_name} #{session_attached}").stdout.split("\n")
        return "master 1" in out
    ok4 = T.wait_until(attached_master, timeout=15)
    time.sleep(1)
    T.check("SD4 the shell wrapper, `claude -c` in the root with the master alive: it attaches to the master, no «master-2»",
            ok4 and names() == ["alfa", "master"] and n_launches() == n4,
            f"{ok4} {names()} " + tm("capture-pane", "-p", "-t", "runner").stdout[-300:])
    tm("kill-session", "-t", "=runner")


# ------------------------------------------------------------------ SD5
RL = load("cm-relay")
RL.push_async = lambda *a, **k: None
CLOSED = []


def sd5():
    rows5 = [row("master", ws, "f9", started=1), row("master-2", ws, "f9", attached=True, started=2),
             row("alfa", ws / "alfa", "a1"), row("alfa-2", ws / "alfa", "a1", started=9), row("beta", ws / "beta", "b1")]
    RL._json_cmd = lambda *a, **k: [dict(r) for r in rows5] if a[:1] == ("sessions",) else None
    RL.close_now = lambda n, row_, chk, by, now=None: CLOSED.append((n, row_.get("tmux"), by)) or None
    run_ = lambda arg: RL.run_cmd({"id": f"c-{arg}", "op": "close_duplicate", "session": None, "arg": arg, "by": "phone", "device": "phone"})
    ok_, att, right, notdup, gone = run_("alfa-2"), run_("master-2"), run_("alfa"), run_("beta"), run_("gamma")
    ok = ("close_duplicate" in RL.DUP_OPS and "close_duplicate" not in RL.OPS and ok_.get("ok") is True and CLOSED == [("alfa-2", "alfa-2", "phone")]
          and all(x.get("ok") is False for x in (att, right, notdup, gone)) and "alfa" in str(ok_.get("text")))
    return ok, (ok_, att, right, notdup, gone, CLOSED)


def sd5b():
    on, off = RL.offered_ops(True), RL.offered_ops(False)
    return on[-1] == "close_duplicate" and "close_duplicate" not in off and on[:-1] == off, (on[-3:], off[-3:])


check("SD5 /state.ops offers close_duplicate, last, only when a session is a duplicate; otherwise the ops do not change", sd5b)
check("SD5 op close_duplicate: outside OPS, always accepted; closes the detached duplicate at once; refuses the attached one, the one "
      "with the right name, one that is not a duplicate and one that is not there", sd5)


# ------------------------------------------------------------------ SD6
def sd6():
    TK = load("cm-tasks")
    IB = load("cm-inbox")
    TK._caller_session = lambda: "master"
    os.environ["TMUX_PANE"] = "%0"   # una sessione tmux (rinominata): fuori da tmux nessun nome (ok-sessioni-bg BG3)
    me = os.getpid()
    (home / ".claude" / "sessions" / f"{me}.json").write_text(json.dumps({
        "pid": me, "sessionId": "f9", "cwd": str(ws), "startedAt": int(time.time() * 1000), "kind": "interactive",
        "name": "master-2", "status": "idle"}))
    mine = IB.put("master-2", "ok, procedi", "relay", str(ws), origin="relay", quiet=True)
    other = IB.put("beta", "ok anche qui", "relay", str(ws / "beta"), origin="relay", quiet=True)
    got = TK.inbox_approval_text("supervisor", mine["id"])
    try:
        TK.inbox_approval_text("supervisor", other["id"])
        refused = False
    except SystemExit as e:
        refused = "only the session that received an ok" in str(e)
    os.environ.pop("TMUX_PANE", None)
    TK._caller_session = lambda: ""
    try:
        TK.inbox_approval_text("supervisor", mine["id"])
        outside = False
    except SystemExit:
        outside = True
    return "ok, procedi" in str(got) and refused and outside, (got, refused, outside)


check("SD6 task approve --inbox: an ok in the box of the caller's peer name («master-2», the ancestor claude process in "
      "Claude Code's registry) counts; one in another session's box does not", sd6)

T.rm(str(tmp))
T.finish()
