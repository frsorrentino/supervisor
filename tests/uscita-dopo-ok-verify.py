#!/usr/bin/env python3
"""Dopo un ok che pubblica, lo stato dice a che punto e' ogni uscita (27/12/2026, supervisor-uscita-dopo-ok-27-12, contratto
1.185, scelta del maintainer delle 19:20). Un repository vero in una cartella di prova, un gh finto che conta le chiamate.

UO1 la voce nasce con l'ok: «wait», nessuna uscita, nessuna chiamata a gh prima del push; un ok senza scheda, una scheda che
    non esce da nessuna parte e un ok non ancora dato non fanno voci; due ore senza push e la voce esce
UO2 dopo il push una tappa per workflow, «sito» e «telefono», gli altri col loro nome; gh una volta al minuto
UO3 una fallita: «ko», senza fine, col passo che l'ha fermata (chiesto una volta sola); resta per giorni; non contano le run prima dell'ok ne' quelle di una pull request
UO4 il secondo tentativo riparte sulla stessa voce e tiene l'uscita gia' riuscita; finite tutte, dieci minuti e via, poi niente gh
UO5 il commit di un altro lavoro, spinto dopo, non riapre una voce finita bene
UO6 la release: il tag che contiene il commit, anche leggero; con sito e telefono non e' una terza uscita
UO7 lo stato: `exits` c'e' solo quando qualcosa esce; una run che finisce cambia l'impronta del battito
UO8 la fixture ha i quattro casi con le stesse chiavi, e details/relay.md ha la 1.185
"""
import datetime as dt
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
(home / ".claude" / "sessions").mkdir(parents=True)
ws = home / "ws"
proj = ws / "personali" / "alfa"
proj.mkdir(parents=True)
ghlog, ghout, gh = tmp / "gh-calls.log", tmp / "gh-out.json", tmp / "gh"
gh.write_text(f'#!/bin/sh\necho "$*" >> "{ghlog}"\ncase "$2" in view) cat "{tmp}/jobs.json" ;; *) cat "{ghout}" ;; esac\n')
(tmp / "jobs.json").write_text(json.dumps({"jobs": [{"name": "lint", "conclusion": "success", "steps": []}, {"name": "build", "conclusion": "failure", "steps": [
    {"name": "Checkout", "conclusion": "success"}, {"name": "Unit tests", "conclusion": "failure"}, {"name": "Upload", "conclusion": "skipped"}]}]}))
gh.chmod(0o755)
ghout.write_text("[]")
cfg = tmp / "config.json"
cfg.write_text(json.dumps({
    "language": "it", "state_dir": str(tmp / "state"), "default_account": "personale",
    "workspace": {"root": str(ws), "root_session_name": "master"},
    "accounts": {"personale": {"config_dir": str(home / ".claude")}},
    "relay": {"enabled": False, "dir": str(tmp / "relay"), "gh_bin": str(gh)},
    "registry": {"file": str(tmp / "registry.json")}, "tabs": {"color_registry": str(tmp / "colors")},
}))
for k in ("TMUX", "TMUX_PANE", "CLAUDECODE"):
    os.environ.pop(k, None)
os.environ.update({"HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg), "CM_PROC_SCAN_PIDS": "", "CM_RELAY_NO_PUSH": "1",
                   "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})
(tmp / "relay").mkdir()


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_") + "_uo", T.SCRIPTS / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def git(*a, **env):
    return subprocess.run(["git", "-C", str(proj), *a], capture_output=True, text=True, check=True, env=dict(os.environ, **env)).stdout.strip()


def commit(msg, at):
    (proj / "f.txt").write_text(msg)
    git("add", "-A")
    git("commit", "-qm", msg, GIT_COMMITTER_DATE=f"{at} +0000", GIT_AUTHOR_DATE=f"{at} +0000")
    return git("rev-parse", "HEAD")


subprocess.run(["git", "init", "-q", "--bare", str(tmp / "origin.git")], check=True)
git("init", "-q", "-b", "main")
git("remote", "add", "origin", "https://github.com/esempio/alfa.git")
git("remote", "set-url", "--push", "origin", str(tmp / "origin.git"))
OK = int(time.time()) - 40 * 86400   # l'ora dell'ok: lontana, cosi' nessuna data di oggi entra per caso
iso = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731


def run(wf, sha, start, end=None, good=True, event="push", n=1):
    return {"workflowName": wf, "event": event, "status": "completed" if end else "in_progress", "conclusion": ("success" if good else "failure") if end else "",
            "createdAt": iso(OK + start), "updatedAt": iso(OK + (end or start)), "headSha": sha, "url": f"https://github.com/esempio/alfa/actions/runs/{n}"}


TK = load("cm-tasks")
con = TK.connect()


def task(tid, state="approved", short=None):
    c = {"schema_version": 1, "task": {"id": tid, "title": f"titolo di {tid}", "short": short, "outcome": {"expected": "x", "kind": "custom", "proof": "foto"}}}
    con.execute("INSERT INTO tasks (id, project, session, title, state, contract, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                (tid, str(proj), "alfa", f"titolo di {tid}", state, json.dumps(c), OK - 900, OK))


def card(tid, at, where="GitHub: il web in un minuto"):
    con.execute("INSERT INTO approvals (task, at, what, where_) VALUES (?,?,?,?)", (tid, at, "Pubblico?", where))


def ok(tid, at):
    con.execute("INSERT INTO approvals (task, by_, at, text) VALUES (?,?,?,?)", (tid, "Telefono", at, "ok"))


A = "alfa-lavori-01-01"
task(A, short="Lavori")
card(A, OK - 300); ok(A, OK)
task("alfa-senza-scheda-01-01"); ok("alfa-senza-scheda-01-01", OK)
task("alfa-scelta-01-01"); card("alfa-scelta-01-01", OK - 300, "-"); ok("alfa-scelta-01-01", OK)
task("alfa-aspetta-01-01", "awaiting_ok"); card("alfa-aspetta-01-01", OK - 300)
con.commit()

RL = load("cm-relay")
RL.MEMO_ON = False
summary = getattr(RL, "exits_summary", lambda now=None: [])


def at(sec, runs=None):
    if runs is not None:
        ghout.write_text(json.dumps(runs))
        getattr(RL, "_EXIT_RUNS", {}).clear()
    return summary(OK + sec)


calls = lambda: len(ghlog.read_text().splitlines()) if ghlog.exists() else 0  # noqa: E731
short = lambda e: (e["state"], {i["name"]: i["state"] for i in e["items"]})  # noqa: E731

s1 = commit(f"feat: i lavori ({A})", OK - 1000)
a, b = at(5), at(7201)
T.check("UO1 the entry is born with the ok: waiting, no exit yet, gh not called before the push; no entry for an ok with no card, a card that goes nowhere, an ok not given; two hours with no push and it leaves",
        [(e["task"], e["short"], e["session"], e["ok_at"], e["state"], e["end"], e["items"]) for e in a] == [(A, "Lavori", "alfa", OK, "wait", None, [])] and b == [] and calls() == 0,
        f"{a} {b} gh {calls()}")

git("push", "-q", "origin", "main")
e = at(70, [run("Deploy web", s1, 60, n=1), run("Build Android APKs", s1, 60, n=2), run("Controlli", s1, 61, 65, n=3)])
n0 = calls()
at(100); n1 = calls()
at(131); n2 = calls()
T.check("UO2 after the push one step for each workflow, website and phone with their names, the others with their own; gh once a minute",
        len(e) == 1 and short(e[0]) == ("run", {"sito": "run", "telefono": "run", "Controlli": "ok"}) and e[0]["items"][0]["url"].endswith("/runs/1")
        and e[0]["items"][0]["at"] == OK + 60 and (n0, n1, n2) == (1, 1, 2), f"{e} {n0} {n1} {n2}")

R1 = [run("Deploy web", s1, 60, 170, n=1), run("Build Android APKs", s1, 60, 700, good=False, n=2)]
old = [run("Deploy web", s1, -500, -400, good=False, n=8), run("Dalla PR", s1, 80, 90, good=False, event="pull_request", n=9)]
e, late = at(710, R1 + old), at(3 * 86400, R1 + old)
views = [l for l in ghlog.read_text().splitlines() if " view " in l]
T.check("UO3 one failed: red, with no end, and still there days later; runs before the ok and those of a pull request do not count",
        [short(x) for x in e + late] == [("ko", {"sito": "ok", "telefono": "ko"})] * 2 and e[0]["end"] is None and e[0]["items"][1]["at"] == OK + 700, f"{e} {late}")
T.check("UO3 the failed one says which step stopped it, asked once for that run", [x["items"][1].get("why") for x in e + late] == ["Unit tests"] * 2
        and "why" not in e[0]["items"][0] and views == ["run view 2 --json jobs"], str(views))

s2 = commit("fix: lo stato resta pulito", OK + 1000)
R2 = R1 + [run("Build Android APKs", s2, 1100, n=4)]
again = at(1110, R2)
R3 = R1 + [run("Build Android APKs", s2, 1100, 1900, n=4)]
good, last, gone = at(1910, R3), at(1900 + 599), at(1900 + 601)
n3 = calls()
after = at(1900 + 700, R3)
T.check("UO4 the second attempt goes on in the same entry and keeps the exit already done; all done: ten minutes, then it leaves, and gh is not called for it any more",
        [short(x) for x in again] == [("run", {"sito": "ok", "telefono": "run"})] and [short(x) for x in good + last] == [("ok", {"sito": "ok", "telefono": "ok"})] * 2
        and good[0]["end"] == OK + 1900 and good[0]["ok_at"] == OK and gone == after == [] and calls() == n3, f"{again} {good} {last} {gone} {after}")

B = "alfa-altro-01-01"
task(B); card(B, OK + 1950); ok(B, OK + 1960); con.commit()
s3 = commit(f"feat: altro ({B})", OK + 1965)
git("push", "-q", "origin", "main")
(tmp / "relay" / "exits-over.json").unlink(missing_ok=True)
two = at(2000, R3 + [run("Deploy web", s3, 1980, n=5)])
T.check("UO5 the commit of another work, pushed after, does not reopen an entry that ended well",
        {x["task"]: short(x) for x in two} == {A: ("ok", {"sito": "ok", "telefono": "ok"}), B: ("run", {"sito": "run"})} and [x["task"] for x in two] == [B, A], str(two))

C = "alfa-release-01-01"
now = int(time.time())
task(C); card(C, now - 300); ok(C, now - 200); con.commit()
s4 = commit(f"feat: la versione ({C})", now - 1000)
git("push", "-q", "origin", "main")
git("tag", "v1.2.0")   # leggero: porta la data del commit, prima dell'ok
ghout.write_text("[]"); getattr(RL, "_EXIT_RUNS", {}).clear()
rel = [x for x in summary(now + 5) if x["task"] == C]
ghout.write_text(json.dumps([dict(run("Deploy web", s4, 0), createdAt=iso(now - 150), updatedAt=iso(now - 100), status="completed", conclusion="success")]))
getattr(RL, "_EXIT_RUNS", {}).clear()
web = [x for x in summary(now + 5) if x["task"] == C]
T.check("UO6 the release: the tag that contains the commit, a light one too, with its page; next to website and phone it is not a third exit",
        [short(x) for x in rel] == [("ok", {"release v1.2.0": "ok"})] and rel[0]["items"][0]["url"] == "https://github.com/esempio/alfa/releases/tag/v1.2.0"
        and [short(x) for x in web] == [("ok", {"sito": "ok"})], f"{rel} {web}")

src = {"rows": [], "prefixes": [], "projects": [], "ledger": []}
try:
    with_, without = RL.S.build_state(dict(src, exits=web), now, fit=False), RL.S.build_state(dict(src, exits=[]), now, fit=False)
except KeyError as x:
    with_, without = {"err": str(x)}, {"exits": 1}
runs = [dict(run("Deploy web", s4, 0), createdAt=iso(now - 150), updatedAt=iso(now - 150))]
real = getattr(RL, "exits_summary", None)
RL.exits_summary = lambda now_=None: real(now + 5) if real else []
prints = []
for done in (False, True):
    ghout.write_text(json.dumps([dict(runs[0], status="completed" if done else "in_progress", conclusion="success" if done else "")]))
    getattr(RL, "_EXIT_RUNS", {}).clear()
    prints += [RL.sources_print(), RL.sources_print()]
T.check("UO7 the state has `exits` only while something goes out; a run that ends changes the print of the beat, the same runs do not",
        with_.get("exits") == web and "exits" not in without and prints[0] == prints[1] != prints[2] == prints[3], f"{with_.get('exits')} {without.get('exits')} {[p[-30:] for p in prints]}")

fx = T.ROOT / "tests" / "fixtures" / "relay" / "exits-sample.json"
fix = json.loads(fx.read_text()) if fx.is_file() else {}
keys = set(web[0]) if web else {"-"}
doc = (T.ROOT / "details" / "relay.md").read_text()
T.check("UO8 the fixture has the four cases with the same keys, and the contract is written",
        set(fix) == {"wait", "run", "ko", "ok"} and all(set(v[0]) == keys and v[0]["state"] == k and all(set(i) - {"why"} == {"name", "state", "at", "url"} and ("why" not in i or i["state"] == "ko") for i in v[0]["items"]) for k, v in fix.items())
        and "Contract 1.185" in doc and "`state.exits`" in doc, str(set(fix)))
T.finish()
