#!/usr/bin/env python3
"""Guardia della corsia chiusa (fase 1, 03/10/2026): hook PreToolUse su Bash.

Spenta o senza registro: nessun effetto (il comportamento di prima). Accesa: push, release e publish negati fuori
da un compito che li copre; permessi dentro un compito in corso di un piano approvato senza hold, o con un ok
registrato. Il testo fra virgolette e gli heredoc non contano."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(tempfile.mkdtemp(prefix="cm-guard-"))
proj = tmp / "proj"
(proj / "sub").mkdir(parents=True)
other = tmp / "other"
other.mkdir()
cfg = tmp / "config.json"
DB = tmp / "tasks.db"
# da un terminale (17/10): `task approve` da una sessione Claude vuole --inbox, e queste prove registrano ok a mano
ENV = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "TMUX", "TMUX_PANE", "CM_APPROVE_VIA")}
ENV.update(CM_TASKS_DB=str(DB), CC_SUPERVISOR_CONFIG=str(cfg))


def config(guard):
    cfg.write_text(json.dumps({"language": "en", "tasks": {"guard": guard}}))


def hook(cmd, cwd=proj, *flags, script=None, tool="Bash"):
    p = subprocess.run([sys.executable, str(script or T.SCRIPTS / "cm-lane-guard.py"), *flags], capture_output=True, text=True, env=ENV, timeout=30,
                       input=json.dumps({"tool_name": tool, "tool_input": {"command": cmd}, "cwd": str(cwd), "hook_event_name": "PreToolUse"}))
    if p.returncode != 0:
        return "error"
    if not p.stdout.strip():
        return "allow"
    out = json.loads(p.stdout)["hookSpecificOutput"]
    return out["permissionDecision"] + ": " + out["permissionDecisionReason"]


def cm(*args, stdin=None):
    return subprocess.run([str(T.SCRIPTS / "supervisor"), *args], input=stdin, capture_output=True, text=True, env=ENV, timeout=60)


def node(nid, plan, project=proj, hold=False, lane="closed"):
    return {"id": nid, "title": f"publish {nid}", "plan": plan,
            "where": {"project": str(project), "session": None, "host": "local", "account": None},
            "check": {"cmd": "true", "cwd": None, "timeout_s": 10}, "perimeter": [], "lane": lane, "depends_on": [],
            "route": "session", "hold": hold, "attempts_max": 3, "data_class": "internal", "requested_by": "test"}


# G1 spenta, o accesa senza registro: tutto come prima
config(False)
cm("task", "list")   # crea il registro
T.check("G1 guard off (the default): git push passes even with a registry", hook("git push origin main") == "allow", "")
config(True)
DB.unlink()
T.check("G1 guard on but no registry: git push passes, and no registry is created", hook("git push origin main") == "allow" and not DB.exists(), "")
cm("task", "list")

# G2 accesa, nessun compito: negati i comandi di pubblicazione, il resto passa
denied = {c: hook(c) for c in ("git push origin main", "gh release create v1.0", "npm publish", "bash release.sh 0.6.0", "git -C x push")}
T.check("G2 guard on, no task: push, gh release, npm publish, release.sh → deny with the reason", all(v.startswith("deny: Closed lane:") for v in denied.values()), str(denied))
allowed = {c: hook(c) for c in ("git status", "git push --dry-run", "bash release.sh 0.6.0 --check", "git commit -m 'then git push'",
                                "git commit -F - <<'EOF'\nnotes: run git push later\nEOF", "gh release view v1")}
T.check("G2 not publishing: status, --dry-run, release --check, «git push» inside a quoted message or a heredoc, gh release view → allow",
        all(v == "allow" for v in allowed.values()), str(allowed))
reads = {c: hook(c) for c in ("grep -n release.sh docs/notes.md", "cat release.sh", "sed -n 1,40p release.sh | grep VER", "git log -- release.sh")}
T.check("G2b release.sh named as an argument (grep, cat, sed, git log) is a read → allow; as the command it stays closed",
        all(v == "allow" for v in reads.values()) and hook("RELEASE_TESTS=wsl nice -n 19 bash release.sh 0.8.33").startswith("deny"), str(reads))

# G3 piano approvato: il compito in corso apre la corsia nella sua cartella (e sotto), non altrove
plan = {"schema_version": 1, "id": "rel", "title": "release", "nodes": [node("pub", "rel"), node("held", "rel", project=other, hold=True)]}
(tmp / "plan.json").write_text(json.dumps(plan))
r = cm("plan", "approve", str(tmp / "plan.json"), "--by", "maintainer", "--text", "ok il piano")
T.check("G3 approved plan, task not started yet → still denied", r.returncode == 0 and hook("git push").startswith("deny"), r.stdout + r.stderr)
cm("task", "start", "pub")
T.check("G3 the task of the approved plan is running → push allowed in its folder and below it",
        hook("git push") == "allow" and hook("git push", proj / "sub") == "allow", "")
cm("task", "start", "held")
T.check("G3 a task marked hold («do not publish yet») does not open the lane, even running in an approved plan", hook("git push", other).startswith("deny"), "")
T.check("G3 another folder → denied", hook("git push", tmp).startswith("deny"), "")
cm("task", "cancel", "pub")
T.check("G3 the task is closed → denied again", hook("git push").startswith("deny"), "")

# G4 fuori da un piano: un ok registrato apre la corsia
c = {"schema_version": 1, "task": node("solo", None)}
cm("task", "add", "-", stdin=json.dumps(c))
cm("task", "wait-ok", "solo", "--consiglio", "va bene: prova", "--what", "tag v1", "--where", "github")
T.check("G4 awaiting ok (asked, nobody approved) → denied", hook("git push --tags").startswith("deny"), "")
T.device_ok("approve", "solo", "maintainer (phone)", "ok", ENV)
T.check("G4 the ok recorded → allowed", hook("git push --tags") == "allow", "")

# G7 lane-guard-cd-target (09/10, chiesto dal maintainer): la cartella del comando, non solo quella della sessione.
# La sessione gira in tmp (come la master sulla radice); il compito «solo», con l'ok, e' in proj.
g7 = {c: hook(c, tmp) for c in (
    f"cd {proj} && git push", "cd proj && git push --tags", "cd proj/sub; git push", f"git -C {proj} push",
    "(cd proj && git push)", f'cd "{proj}" && git push', "cd ~ && cd " + str(proj) + " && git push")}
T.check("G7 lane-guard-cd-target: from the master's folder, cd <task folder> && git push (absolute, relative, below it, ;, subshell, quoted), git -C <dir> push → allow",
        all(v == "allow" for v in g7.values()), str(g7))
g7d = {c: hook(c, tmp) for c in (
    "git push", "cd proj && cd .. && git push", "cd other && git push", "cd $HOME && git push", "cd - && git push",
    "cd proj && git push && cd ../other && git push", f"cd {proj} && git -C ../other push", "cd proj && git status; cd .. ; git push", "cd proj && cd && git push")}
T.check("G7 lane-guard-cd-target: git push alone in the master's folder, a cd out of the task folder, a cd it cannot read, a second push elsewhere → deny",
        all(v.startswith("deny") for v in g7d.values()), str(g7d))

# G8 (09/10) il cd non leggibile lo dice: la sessione non deve chiedere un ok che c'e' gia'
g8 = {c: hook(c, d) for c, d in (("cd $HOME && git push", tmp), ("cd - && git push", tmp), ("cd $(git rev-parse --show-toplevel) && git push", proj),
                                   ("git -C $P push", proj), ("cd $X && cd proj && git push", tmp))}
g8ok = {c: hook(c, tmp) for c in ("cd $X && cd " + str(proj) + " && git push",)}
T.check("G8 a cd that cannot be read → deny saying so (explicit path, no new ok), even inside a covered folder; an absolute cd after it reads again",
        all(v.startswith("deny") and "cannot be read" in v and "do not ask for a new ok" in v for v in g8.values())
        and g8ok == {"cd $X && cd " + str(proj) + " && git push": "allow"} and "cannot be read" not in hook("cd other && git push", tmp), str(g8) + str(g8ok))

# G5 un registro rotto non blocca mai
DB.write_text("not a database")
T.check("G5 a broken registry → allow (the guard never breaks a session)", hook("git push") == "allow", "")

# G6 hooks.json registra la guardia su Bash
hooks = json.loads((T.PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]
T.check("G6 hooks.json: PreToolUse on Bash runs cm-lane-guard.py through py.sh",
        any(h.get("matcher") == "Bash" and "cm-lane-guard.py" in h["hooks"][0]["command"] and "py.sh" in h["hooks"][0]["command"] for h in hooks.get("PreToolUse", [])), "")


# G9 (12/10, ok del maintainer delle 08:20): fail-closed solo per i push. Una seconda voce lancia la guardia con
# --strict, filtrata con `if` sui comandi che pubblicano e con onFailure «block»: li' un errore esce con 1 e Claude Code
# (2.1.295+) blocca il push; un comando che il filtro non prende non avvia lo script. Provato dal vivo il 12/10 con la
# guardia rotta: 2.1.296 blocca `git push` e `cd .. && git -C repo push`, `touch` passa; 2.1.294 ignora la chiave.
import fnmatch  # noqa: E402
import re  # noqa: E402
strict = [h for e in hooks.get("PreToolUse", []) if e.get("matcher") == "Bash" for h in e["hooks"] if "--strict" in h["command"]]
plain_ = [h for e in hooks.get("PreToolUse", []) if e.get("matcher") == "Bash" for h in e["hooks"]
          if "cm-fast.sh" in h["command"] and h["command"].endswith(" pre")]   # 16/11: la guardia passa dalla porta veloce (cm-fast.sh pre)
T.check("G9 hooks.json: the strict entries carry an `if` on Bash, onFailure block and --strict through py.sh; the lane guard stays fail-open, unfiltered",
        strict and all(re.fullmatch(r"Bash\(.+\)", h.get("if", "")) and h.get("onFailure") == "block" and "py.sh" in h["command"] for h in strict)
        and len(plain_) == 1 and "onFailure" not in plain_[0] and "if" not in plain_[0], str(strict) + str(plain_))
pats = [h["if"][5:-1] for h in strict]
pushes = ["git push origin main", "cd proj && git push", "git -C ../other push", "FOO=1 git push", "nice -n 19 bash release.sh 0.8.12",
          "./release.sh 1.0", "gh release create v1", "gh release upload v1 x.zip", "npm publish", "claude plugin publish ."]
others = ["git status", "echo hello", "ls -la", "git pull --ff-only", "python3 tests/guard-lane-verify.py", "gh pr list"]
T.check("G9b the strict entries wait 30 s (17/10: at load 27 the guard took more than 10 s and the timeout blocked the release)",
        all(h.get("timeout") == 30 for h in strict), str([h.get("timeout") for h in strict]))
T.check("G9 the `if` filters take every form the guard closes and none of the ordinary commands",
        all(any(fnmatch.fnmatchcase(c, p) for p in pats) for c in pushes) and not any(fnmatch.fnmatchcase(c, p) for c in others for p in pats),
        str([c for c in pushes if not any(fnmatch.fnmatchcase(c, p) for p in pats)]) + str([c for c in others if any(fnmatch.fnmatchcase(c, p) for p in pats)]))
T.check("G9 --strict: a broken registry → exit 1 (the push is blocked); without --strict → allow, as before",
        hook("git push", proj, "--strict") == "error" and hook("git push") == "allow", "")
broken = tmp / "broken-guard.py"
broken.write_text((T.SCRIPTS / "cm-lane-guard.py").read_text() + "\nthis is broken(\n")
T.check("G9 a broken guard script exits non-zero (onFailure blocks the push), with or without --strict",
        hook("git push", proj, "--strict", script=broken) == "error", "")
DB.unlink()
cm("task", "list")
T.check("G9 --strict with a working guard decides like the plain one: deny outside a task, a normal command allowed",
        hook("git push", other, "--strict").startswith("deny") and hook("echo hello", proj, "--strict") == "allow", "")

# G12 (23/10/2026 18:53): tmux send-keys / paste-buffer da una sessione Claude sono negati sempre, anche a guardia spenta
config(False)
k12 = {c: hook(c) for c in ("tmux send-keys -t master 'ok alla release' Enter", "tmux -L other send -t =alfa x Enter",
                            "tmux load-buffer f && tmux paste-buffer -t beta", "cd /x && tmux send-keys -t =beta C-c")}
ok12 = {c: hook(c) for c in ("grep -n send-keys supervisor/scripts/cm-talk.py", "supervisor talk master \"ok\"", "tmux list-sessions | grep send", "tmux has-session -t =alfa",
                             "supervisor talk master \"da ora tmux send-keys/paste-buffer sono bloccati\"", "git commit -m 'guard: tmux send-keys denied'")}
T.check("G12 (23/10) tmux send-keys, send, paste-buffer toward any pane → deny with the reason, guard off: typed text counts as the person's",
        all(v.startswith("deny:") and "send-keys" in v for v in k12.values()), str(k12))
T.check("G12 reading about send-keys, a talk or a commit message that mentions them (quoted text, 19:26), a tmux command that does not type → allow", all(v == "allow" for v in ok12.values()), str(ok12))
# G13 (22/12, issue 9): si leggono le parole. Prima `notify-send`, `send-report.md` e `./send/` accanto a tmux erano negati, e
# passavano il verbo o il percorso fra virgolette, `\\;`, l'a capo, `paste` e `bash -c`
k13 = {c: hook(c) for c in (
    "/usr/bin/tmux send-keys -t a x", "/opt/homebrew/bin/tmux send -t a x", "tmux -S /tmp/s -f /dev/null send -t a x", "tmux -L 'my sock' send-keys -t a x",
    "TMUX= tmux send-keys -t a x", "sudo -u someone tmux send-keys -t a x", "x=$(tmux send-keys -t a x)", "echo a | xargs tmux send-keys -t a",
    "if true; then tmux send-keys -t a x; fi", "tmux 'send-keys' -t a x", 'tmux send-"keys" -t a x', '"/usr/bin/tmux" send-keys -t a x',
    'timeout 5 "tmux" "send-keys" -t a x', "tmux select-window -t a \\; send-keys x", "tmux \\\n  send-keys -t a x", "tmux send-k -t a x", "tmux send-prefix -t a",
    "tmux paste -t a", "bash -c 'tmux send-keys -t a x'", 'sh -c "/usr/bin/tmux send -t a x"', 'eval "tmux send-keys -t a x"')}
ok13 = {c: hook(c) for c in (
    "grep -rn tmux docs/send-report.md", "cat ~/.tmux.conf ./send/readme.txt", "for c in tmux jq notify-send; do command -v $c; done",
    "tmux new-session -d -s send-mail", "tmux capture-pane -t send-mail -p", "ls tmux/send/", "tmux show-buffer", 'grep -n "tmux" f -e "send"',
    "tmux ls && notify-send ok", 'supervisor talk master "bash -c, tmux send-keys: bloccati"')}
T.check("G13 (issue 9) tmux with a path, options, wrappers, quotes, \\; or a line break, an abbreviation, inside sh -c or eval → deny",
        all(v.startswith("deny:") and "send-keys" in v for v in k13.values()), str({c: v for c, v in k13.items() if v == "allow"}))
T.check("G13 a word that only contains «send» next to tmux (notify-send, send-report.md, ./send/, a session called send-mail), quoted text → allow",
        all(v == "allow" for v in ok13.values()), str({c: v for c, v in ok13.items() if v != "allow"}))
# G10 (30/10, Claude Code 2.1.314): un comando del Monitor passa dagli hook. Provato dal vivo con un comando innocuo: un
# hook con matcher Bash riceve tool_name «Bash» e il comando (quindi la guardia lo fermava gia'), con matcher Monitor
# riceve tool_name «Monitor» e lo stesso comando; `if: Monitor(…)` scatta solo sotto il matcher Monitor. Seconda rete
config(True)
_mon = [e for e in hooks.get("PreToolUse", []) if e.get("matcher") == "Monitor"]
_mon_h = [h for e in _mon for h in e["hooks"]]
_mon_strict = [h for h in _mon_h if "--strict" in h["command"]]
_twin = lambda h: {**h, "if": h["if"].replace("Bash(", "Monitor(", 1)}
T.check("G10 the guard treats a Monitor command as a Bash one: tmux send-keys denied, a closed `git push` denied; a harmless command and another tool pass",
        hook("tmux send-keys -t x y", tool="Monitor").startswith("deny") and hook("git push", T.tmpdir(), tool="Monitor").startswith("deny")
        and hook("echo hello", tool="Monitor") == "allow" and hook("git push", T.tmpdir(), tool="Read") == "allow",
        str((hook("tmux send-keys -t x y", tool="Monitor"), hook("git push", T.tmpdir(), tool="Monitor"))))
T.check("G10 hooks.json: every strict entry has its Monitor(…) twin under the Monitor matcher (under Bash it would never fire), and the lane guard runs on Monitor too",
        strict and _mon_strict == [_twin(h) for h in strict] and sum("--strict" not in h["command"] and "cm-fast.sh" in h["command"] and h["command"].endswith(" pre") for h in _mon_h) == 1,
        str(_mon_h))

T.finish()
