#!/usr/bin/env python3
"""Il dialogo a conferma di Claude Code, con le opzioni senza numero e «Enter to confirm» (09/12/2026,
supervisor-dialogo-conferma-09-12).

Alle 09:27 `supervisor launch` di una sessione (--resume) l'ha lasciata ferma su «Make auto mode your default permission
mode?» («❯ Yes, set auto mode as my default permission mode» / «No, keep don't ask» / «Enter to confirm · Esc to
decline»). `answer --show` diceva «nessuna domanda»: cercava «Enter to select» e le opzioni numerate; la sessione non
risultava ferma su una domanda e l'app non mostrava niente. E' un'impostazione dei permessi: decide la persona, mai
supervisor da solo.

AC1  cm-sessions.confirm_dialog sulla schermata vera (tests/fixtures/auto-mode-dialog-2.1.339.txt): la domanda col suo
     testo, due opzioni numerate 1 e 2 nell'ordine dello schermo, il cursore sulla prima; None per un prompt qualunque e
     per un dialogo numerato; l'avviso «Resume this conversation?» da' le sue due opzioni, senza la riga di spiegazione
AC2  la sessione risulta ferma su una domanda (waits_on_screen), quindi la scheda nell'app
AC3  `answer --show` su un claude finto col dialogo: la domanda e «❯ 1. Yes, …», «2. No, keep don't ask»
AC4  `answer NOME 2`: Giu' e Invio, la scelta arriva al dialogo («No, keep don't ask»)
AC5  launch su una sessione che si ferma sul dialogo: lo dice (nota con `supervisor answer NOME --show`), exit 0, e non
     sceglie niente: il dialogo resta aperto, nessun tasto arrivato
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
for d in (".claude/sessions", "ws/alfa"):
    (home / d).mkdir(parents=True)
cfg = tmp / "config.json"
keys = tmp / "keys.log"
FAKE = T.ROOT / "tests" / "lib" / "fake-claude.sh"
REAL = (T.ROOT / "tests" / "fixtures" / "auto-mode-dialog-2.1.339.txt").read_text(encoding="utf-8")
cfg.write_text(json.dumps({
    "language": "it", "state_dir": str(tmp / "state"), "workspace": {"root": str(home / "ws")},
    "accounts": {"personale": {"config_dir": str(home / ".claude")}},
    "session": {"dialog_patterns": ["trust (this|the) folder"], "startup_timeout_s": 20, "death_check_s": 1},
    "sessions": {"max_sessions": 50}, "terminal": {"backend": "none"},
    "registry": {"file": str(tmp / "registry.json")}, "tabs": {"color_registry": str(tmp / "colors")},
    "relay": {"enabled": False}}))
os.environ.update({"HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg), "CM_PROC_SCAN_PIDS": ""})
for k in ("TMUX", "TMUX_PANE"):
    os.environ.pop(k, None)


def check(name, fn):
    try:
        ok, info = fn()
    except Exception:   # noqa: BLE001 — sul codice di prima una funzione che manca e' un rosso
        import traceback
        ok, info = False, traceback.format_exc().strip().splitlines()[-1]
    T.check(name, bool(ok), str(info)[:700])


spec = importlib.util.spec_from_file_location("cm_sessions_ac", T.SCRIPTS / "cm-sessions.py")
CS = importlib.util.module_from_spec(spec)
spec.loader.exec_module(CS)

RESUME = """ Resume this conversation?

 This conversation has been inactive for 3h 12m and is 412k tokens long. Resuming it will use about
 38% of your 5-hour usage limit.

 ❯ Resume
   Start a new conversation
      Claude can look this one up if you refer to it later

 Enter to confirm · Esc to resume
"""
NUMBERED = " ☐ Via\nProcedo?\n❯ 1. Sì\n  2. No\nEnter to select · ↑/↓ to navigate · Esc to cancel\n"


def ac1():
    d = CS.confirm_dialog(REAL)
    q, opts = d if d else ("", [])
    rq = CS.confirm_dialog(RESUME)
    ok = (q.startswith("Make auto mode your default permission mode?") and "Auto mode lets Claude handle permission prompts" in q
          and opts == [(1, "Yes, set auto mode as my default permission mode", True), (2, "No, keep don't ask", False)]
          and CS.confirm_dialog("❯ ciao\n? for shortcuts\n") is None and CS.confirm_dialog(NUMBERED) is None
          and rq is not None and rq[1] == [(1, "Resume", True), (2, "Start a new conversation", False)])
    return ok, (d, rq)


check("AC1 confirm_dialog on the real screen: the question with its text, options 1 and 2 in screen order, the cursor on "
      "the first; None for a plain prompt or a numbered dialog; «Resume this conversation?» gives its two options", ac1)
check("AC2 the session counts as stopped on a question (waits_on_screen): the app gets its card",
      lambda: (CS.waits_on_screen("", screen=REAL) and not CS.waits_on_screen("", screen="❯ ciao\n? for shortcuts\n"), ""))


def env(tm, **extra):
    e = {"PATH": os.environ["PATH"], "HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg),
         "CM_TMUX_ARGS": tm.env["CM_TMUX_ARGS"], "CM_CLAUDE_BIN": str(FAKE), "CM_PROC_SCAN_PIDS": "",
         "FAKE_CLAUDE_KEYS_LOG": str(keys), "FAKE_CLAUDE_RQ_DELAY": "0",
         # le sessioni tmux prendono l'ambiente del server: lo scenario di launch passa da un file (assente = plain)
         "FAKE_CLAUDE_SCENARIO_FILE": str(tmp / "scen")}
    e.update(extra)
    return e


def run(tm, script, *args):
    exe = [sys.executable, str(T.SCRIPTS / script)] if script.endswith(".py") else [str(T.SCRIPTS / script)]
    return subprocess.run(exe + list(args), capture_output=True, text=True, env=env(tm), timeout=120)


def logged():
    return keys.read_text().splitlines() if keys.exists() else []


with T.PrivateTmux() as tm:
    subprocess.run(["tmux", "-L", tm.socket, "new-session", "-d", "-s", "seed", "bash", "--norc"], env=env(tm), check=True)
    tm("new-session", "-d", "-s", "beta", "-x", "120", "-y", "40", "env", "FAKE_CLAUDE_SCENARIO=auto-mode", "FAKE_CLAUDE_REGISTER=0", str(FAKE))
    T.wait_until(lambda: "Enter to confirm" in tm("capture-pane", "-p", "-t", "beta").stdout, timeout=10)
    r3 = run(tm, "cm-answer.py", "beta", "--show")
    T.check("AC3 answer --show: the question and «❯ 1. Yes, …», «2. No, keep don't ask»",
            r3.returncode == 0 and "Make auto mode your default permission mode?" in r3.stdout
            and "❯ 1. Yes, set auto mode as my default permission mode" in r3.stdout and "2. No, keep don't ask" in r3.stdout, r3.stdout + r3.stderr)
    r4 = run(tm, "cm-answer.py", "beta", "2")
    T.wait_until(lambda: bool(logged()), timeout=5)
    T.check("AC4 answer beta 2: Down and Enter, the dialog gets «No, keep don't ask»",
            r4.returncode == 0 and logged() == ["auto-mode: No, keep don't ask"], f"{r4.returncode} {r4.stdout} {r4.stderr} {logged()}")

    # AC5: launch, la sessione si ferma sul dialogo dopo la registrazione
    keys.unlink(missing_ok=True)
    (tmp / "scen").write_text("auto-mode")
    r5 = subprocess.run([str(T.SCRIPTS / "cm-launch.sh"), str(home / "ws" / "alfa"), "--no-window"], capture_output=True, text=True,
                        env=env(tm), timeout=120)
    time.sleep(1)
    scr5 = tm("capture-pane", "-p", "-t", "alfa").stdout
    T.check("AC5 launch on a session that stops on the dialog: it says so (with `supervisor answer alfa --show`), exit 0, and "
            "chooses nothing: the dialog is still open, no key reached it",
            r5.returncode == 0 and "supervisor answer alfa --show" in r5.stdout and "Make auto mode" in r5.stdout
            and "Enter to confirm" in scr5 and logged() == [], f"{r5.returncode} {r5.stdout[-600:]} {r5.stderr[-300:]} {logged()} {scr5[-200:]}")

T.rm(str(tmp))
T.finish()
