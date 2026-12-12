#!/usr/bin/env python3
"""Un profilo col trattino nel nome (12/12/2026, supervisor-profilo-trattino-12-12).

Il 12/12 alle 14:25 la master ha aggiunto un profilo «cattura-a» e l'ha lanciato con --profile: la sessione e' partita col
modello e l'account di default, senza avviso. flatten_sh esportava le variabili per chiave di una mappa
(CM_PROFILES_<NOME>_MODEL, _ARGS, _ENV_…) solo se TUTTE le chiavi erano identificatori: un nome col trattino spegneva tutti
i profili, mentre CM_PROFILES_KEYS li elencava ancora; cm-launch.sh passava il controllo del nome e lanciava senza profilo.

PT1 la causa: con i profili «locale» e «prova-x» le variabili per chiave di tutti e due ci sono, coi nomi che cm-launch.sh
    cerca (il trattino diventa _)
PT2 il lancio a secco (claude finto) con --profile prova-x e con --profile locale: modello, argomenti ed env di ognuno
PT3 un profilo richiesto che non si puo' applicare (nome senza variabili possibili) ferma il lancio con un errore, mai un
    lancio coi valori di default
PT4 lo stesso salto nelle altre mappe lette per chiave: un account col trattino non spegne gli altri account
"""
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
proj = ws / "personali" / "misure"
for d in (home / ".claude", home / ".claude-altro", proj):
    d.mkdir(parents=True, exist_ok=True)
cfg = tmp / "config.json"
CFG = {"language": "it", "state_dir": str(home / ".claude"), "default_account": "personale",
       "workspace": {"root": str(ws)},
       "accounts": {"personale": {"config_dir": str(home / ".claude")},
                    "conto-due": {"config_dir": str(home / ".claude-altro"), "tmux_prefix": "due-"}},
       "profiles": {"locale": {"model": "modello-locale", "args": ["--strict-mcp-config"], "env": {"ANTHROPIC_BASE_URL": "http://127.0.0.1:8080"}},
                    "prova-x": {"model": "modello-prova", "args": ["--verbose"], "env": {"ANTHROPIC_BASE_URL": "http://127.0.0.1:9090"}},
                    "prova.y": {"model": "modello-punto"}},
       "session": {"claude_args": [], "remote_control": False, "window_by_default": False},
       "relay": {"enabled": False}, "sessions": {"max_sessions": 9}}
cfg.write_text(json.dumps(CFG, indent=2))
for k in ("TMUX", "TMUX_PANE", "CLAUDECODE"):
    os.environ.pop(k, None)
for k in [k for k in os.environ if k.startswith(("CM_", "MSG_"))]:   # never the variables of the real config around the test
    os.environ.pop(k)
os.environ.update({"HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg), "CM_PROC_SCAN_PIDS": ""})

sh = subprocess.run([sys.executable, str(T.SCRIPTS / "cm-config.py"), "--sh"], capture_output=True, text=True, timeout=60).stdout
exports = dict(line[7:].split("=", 1) for line in sh.splitlines() if line.startswith("export ") and "=" in line)
T.check("PT1 the cause: with the profiles «locale» and «prova-x» both have their per-key variables, named as cm-launch.sh looks for them",
        "CM_PROFILES_LOCALE_MODEL" in exports and "CM_PROFILES_PROVA_X_MODEL" in exports
        and "CM_PROFILES_PROVA_X_ENV_ANTHROPIC_BASE_URL" in exports and "CM_PROFILES_LOCALE_ARGS" in exports,
        str(sorted(k for k in exports if k.startswith("CM_PROFILES")))[:600])

FAKE = T.ROOT / "tests" / "lib" / "fake-claude.sh"


def launch(tm, profile, log):
    env = dict(os.environ, CM_TMUX_ARGS=tm.env["CM_TMUX_ARGS"], CM_CLAUDE_BIN=str(FAKE), FAKE_CLAUDE_ARGS_LOG=str(log),
               FAKE_CLAUDE_ECHO_ENV="ANTHROPIC_BASE_URL", CM_LAUNCH_NO_TTY="1")
    r = subprocess.run([str(T.SCRIPTS / "cm-launch.sh"), str(proj), "--profile", profile, "--no-window", "--force"],
                       capture_output=True, text=True, env=env, timeout=120)
    for _ in range(50):
        if log.is_file() and log.read_text().strip():
            break
        time.sleep(0.1)
    line = log.read_text().strip().splitlines()[-1] if log.is_file() and log.read_text().strip() else ""
    return r, line


with T.PrivateTmux() as tm:
    rx, lx = launch(tm, "prova-x", tmp / "x.log")
    tm("kill-server")
with T.PrivateTmux() as tm:
    rl, ll = launch(tm, "locale", tmp / "l.log")
    tm("kill-server")
with T.PrivateTmux() as tm:
    ry, ly = launch(tm, "prova.y", tmp / "y.log")
    names_y = tm("list-sessions", "-F", "#{session_name}").stdout.split()
T.check("PT2 a dry launch with --profile prova-x: its model, arguments and env",
        rx.returncode == 0 and "--model modello-prova" in lx and "--verbose" in lx and "ENV ANTHROPIC_BASE_URL=http://127.0.0.1:9090" in lx,
        f"rc {rx.returncode} {rx.stderr[-300:]} | {lx}")
T.check("PT2 and with --profile locale, next to a dashed one: its model, arguments and env",
        rl.returncode == 0 and "--model modello-locale" in ll and "--strict-mcp-config" in ll and "ENV ANTHROPIC_BASE_URL=http://127.0.0.1:8080" in ll,
        f"rc {rl.returncode} {rl.stderr[-300:]} | {ll}")
T.check("PT3 a profile asked for that cannot be applied stops the launch with an error, nothing launched with the defaults",
        ry.returncode == 2 and not ly and not names_y and "prova.y" in ry.stderr, f"rc {ry.returncode} {ry.stderr[-300:]} | {ly} | {names_y}")

T.check("PT4 the same skip in the other maps read per key: a dashed account does not switch the other accounts off",
        "CM_ACCOUNTS_PERSONALE_CONFIG_DIR" in exports and "CM_ACCOUNTS_CONTO_DUE_TMUX_PREFIX" in exports,
        str(sorted(k for k in exports if k.startswith("CM_ACCOUNTS")))[:400])
T.finish()
