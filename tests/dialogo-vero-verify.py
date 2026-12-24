#!/usr/bin/env python3
"""I dialoghi della vera Claude Code installata qui, letti e risposti da `supervisor answer` (22/12/2026,
supervisor-permesso-footer-22-12: la 2.1.355 ha cambiato il piè di pagina e i permessi dall'app non avevano più tasti).

La Claude Code è quella vera, l'API è finta (tests/lib/fake_api.py): niente rete, niente quota, HOME e tmux privati. Se il prossimo
aggiornamento cambia il formato, questo test diventa rosso. Senza una Claude Code nativa sulla macchina lo dice e non prova niente.

DV1 permesso Bash: opzioni lette, --body leggibile col comando; «1» → il comando gira davvero
DV2 permesso su un pannello di 44 colonne (piè di pagina a capo o tagliato): opzioni lette, l'ultima («No») → il comando non gira
DV3 domanda: intestazione, testo, opzioni con spiegazione, «+ Type something else»; «2» → Claude riceve quella etichetta
DV4 domanda con --text → Claude riceve il testo
DV5 il selettore di /model non è una domanda: answer non preme niente
DV6 /effort in una conversazione grande e in cache: Claude Code chiede «Change effort level?» (24/12/2026, supervisor-schede-ok-24-12:
    il 22/12 dalla web app «conferma non arrivata»); cm-tune risponde sì e l'effort cambia, solo per questa sessione
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

# in WSL il primo `claude` del PATH può essere quello di Windows: HOME, configurazione e server finti non gli arrivano, e partirebbe con
# l'account vero di quel PC (22/12, durante la release 0.8.270). Vale solo un programma di questo sistema
CLAUDE = next((c for c in (shutil.which("claude"), str(Path.home() / ".local/bin/claude"))
               if c and os.path.exists(c) and not os.path.realpath(c).startswith("/mnt/")), None)
if not CLAUDE:
    print("SKIP dialogo-vero: nessuna Claude Code nativa qui, nessun dialogo vero provato")
    sys.exit(0)
KEY = "chiave-finta-per-il-server-locale-" + "0" * 20
tmp = Path(T.tmpdir())
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(tmp / "s"), "accounts": {"personal": {"config_dir": str(tmp / "c")}},
                           "default_account": "personal", "workspace": {"root": str(tmp)}, "relay": {"dir": str(tmp / "r")}}))
procs = []


def start(tm, name, tool, cols=100, prompt="ciao", extra=(), cached=None):
    d = tmp / name
    (d / "home/.claude").mkdir(parents=True)
    (d / "work").mkdir()
    port = d / "port"
    procs.append(subprocess.Popen([sys.executable, str(T.ROOT / "tests/lib/fake_api.py"), str(port), json.dumps(tool), str(d / "results"), *([str(cached)] if cached else [])]))
    end = time.time() + 10
    while time.time() < end and not (port.exists() and port.read_text()):
        time.sleep(0.1)
    conf = json.dumps({"hasCompletedOnboarding": True, "theme": "dark", "numStartups": 5, "customApiKeyResponses": {"approved": [KEY[-20:]], "rejected": []},
                       "projects": {str(d / "work"): {"hasTrustDialogAccepted": True, "hasCompletedProjectOnboarding": True}}})
    (d / "home/.claude/.claude.json").write_text(conf)
    (d / "home/.claude.json").write_text(conf)
    subprocess.run(["tmux", "-L", tm.socket, "new-session", "-d", "-s", name, "-x", str(cols), "-y", "40", "-c", str(d / "work"), "env", "-i",
                    f"PATH={os.environ['PATH']}", "TERM=xterm-256color", "LANG=C.UTF-8", f"HOME={d / 'home'}", f"CLAUDE_CONFIG_DIR={d / 'home/.claude'}",
                    f"ANTHROPIC_BASE_URL=http://127.0.0.1:{port.read_text()}", f"ANTHROPIC_API_KEY={KEY}", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1",
                    "DISABLE_AUTOUPDATER=1", CLAUDE, "--permission-mode", "default", *extra, prompt], check=True)


def answer(tm, *a):
    env = {**os.environ, "CC_SUPERVISOR_CONFIG": str(cfg), "CM_TMUX_ARGS": f"-L {tm.socket}", "HOME": str(tmp)}
    env.pop("TMUX", None)
    return subprocess.run([sys.executable, str(T.SCRIPTS / "cm-answer.py"), *a], capture_output=True, text=True, env=env, timeout=60)


def tune(tm, *a):
    env = {**os.environ, "CC_SUPERVISOR_CONFIG": str(cfg), "CM_TMUX_ARGS": f"-L {tm.socket}", "HOME": str(tmp)}
    env.pop("TMUX", None)
    return subprocess.run([sys.executable, str(T.SCRIPTS / "cm-tune.py"), *a], capture_output=True, text=True, env=env, timeout=90)


def screen(tm, name):
    return subprocess.run(["tmux", "-L", tm.socket, "capture-pane", "-p", "-t", name], capture_output=True, text=True).stdout


def wait(f, s=40):
    end = time.time() + s
    while time.time() < end:
        if f():
            return True
        time.sleep(0.4)
    return False


def show(tm, name):
    r = [None]

    def ready():
        r[0] = answer(tm, name, "--show")
        return r[0].returncode == 0
    wait(ready)
    return r[0]


def results(name):
    p = tmp / name / "results"
    return p.read_text() if p.exists() else ""


ASK = {"name": "AskUserQuestion", "input": {"questions": [{"question": "Quale colore preferisci?", "header": "Colore", "multiSelect": False,
       "options": [{"label": "Rosso", "description": "caldo"}, {"label": "Blu", "description": "freddo"}]}]}}
version = subprocess.run([CLAUDE, "--version"], capture_output=True, text=True).stdout.strip()
print(f"Claude Code {version}")
try:
    with T.PrivateTmux() as tm:
        bash = {"name": "Bash", "input": {"command": "touch prova-uno && rm -f niente-*", "description": "Crea il file di prova"}}
        start(tm, "permesso", bash)
        start(tm, "stretto", bash, cols=44)
        start(tm, "domanda", ASK)
        start(tm, "testo", ASK)
        start(tm, "modello", bash, prompt="/model")
        start(tm, "effort", {"name": "Bash", "input": {"command": "pwd", "description": "Cartella"}}, extra=("--model", "claude-opus-4-8", "--effort", "high"), cached=432000)
        r = show(tm, "permesso")
        b = json.loads(answer(tm, "permesso", "--body").stdout or "{}")
        T.check(f"DV1 {version}: the Bash permission dialog is read, first option Yes, last No, command and description in the body",
                r.returncode == 0 and "❯ 1. Yes" in r.stdout and r.stdout.rstrip().endswith("No") and b.get("readable") is True
                and b.get("command") == bash["input"]["command"] and b.get("description") == "Crea il file di prova", r.stdout + str(b) + screen(tm, "permesso"))
        a = answer(tm, "permesso", "1")
        T.check("DV1 answer 1 → the command really runs", a.returncode == 0 and wait(lambda: (tmp / "permesso/work/prova-uno").exists(), 15), a.stdout + a.stderr + screen(tm, "permesso"))
        r = show(tm, "stretto")
        last = [l for l in r.stdout.splitlines() if l.strip()[:1].isdigit() or "❯" in l][-1:] or [""]
        n = last[0].replace("❯", "").strip().split(".")[0]
        T.check("DV2 a 44-column pane: options read, the last is No", r.returncode == 0 and last[0].rstrip().endswith(". No"), r.stdout + screen(tm, "stretto"))
        a = answer(tm, "stretto", n or "9")
        T.check("DV2 answering No → the dialog closes and the command does not run", a.returncode == 0 and wait(lambda: answer(tm, "stretto", "--show").returncode == 1, 15)
                and not (tmp / "stretto/work/prova-uno").exists(), a.stdout + a.stderr + screen(tm, "stretto"))
        r = show(tm, "domanda")
        T.check("DV3 a question: header, text, two options, the fixed free-text entry apart", r.returncode == 0 and "Colore: Quale colore preferisci?" in r.stdout
                and "❯ 1. Rosso" in r.stdout and "2. Blu" in r.stdout and "+ Type something" in r.stdout and "3." not in r.stdout, r.stdout + screen(tm, "domanda"))
        a = answer(tm, "domanda", "2")
        T.check("DV3 answer 2 → Claude receives «Blu»", a.returncode == 0 and wait(lambda: "Blu" in results("domanda"), 15), a.stdout + a.stderr + results("domanda") + screen(tm, "domanda"))
        show(tm, "testo")
        a = answer(tm, "testo", "--text", "verde acqua")
        T.check("DV4 --text → Claude receives the text", a.returncode == 0 and wait(lambda: "verde acqua" in results("testo"), 15), a.stdout + a.stderr + results("testo") + screen(tm, "testo"))
        wait(lambda: "Select model" in screen(tm, "modello"))
        before = screen(tm, "modello")
        a = answer(tm, "modello", "2")
        T.check("DV5 the /model picker is not a question: refused, nothing pressed", "Select model" in before and a.returncode == 1 and screen(tm, "modello") == before, a.stdout + before)
        wait(lambda: "done" in screen(tm, "effort") or "● ok" in screen(tm, "effort"))
        time.sleep(1)
        a = tune(tm, "effort", "effort", "max")
        scr = screen(tm, "effort")
        T.check("DV6 /effort on a large cached conversation: the «Change effort level?» dialog is answered, the effort changes for this session only",
                a.returncode == 0 and "Set effort level to max (this session only)" in scr and "Change effort level?" not in scr, a.stdout + a.stderr + scr)
finally:
    for p in procs:
        p.kill()
T.finish()
