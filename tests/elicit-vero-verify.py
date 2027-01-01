#!/usr/bin/env python3
"""Le domande dei server MCP rimaste nel terminale, con la vera Claude Code (01/01/2027, supervisor-domanda-mcp-resta-01-01): una domanda di
chrome-bridge era sparita dal telefono dopo 120 s, restava aperta nel terminale e copriva un permesso; la sessione era ferma.

La Claude Code e' quella vera; l'API (tests/lib/fake_api.py) e il server MCP (tests/lib/fake_mcp.py) sono finti, gli hook sono quelli del plugin:
niente rete, niente quota, HOME e tmux privati. Se un aggiornamento cambia il dialogo, questo test diventa rosso.

EV1 nessuno risponde entro l'attesa dell'hook → la scheda resta, `where` terminal; la risposta del telefono compila il modulo (scelta, si'/no,
    numero, testo) e il server riceve quei valori; la scheda va via
EV2 «Rifiuta» → il server riceve decline
EV3 il server annulla la domanda → la scheda va via da sola
EV4 la domanda copre un permesso: lo stato dice quale domanda; data la risposta, il permesso torna leggibile e il comando non e' partito da solo
EV5 un valore che il dialogo non accetta → rifiutato con il motivo, al server niente, la domanda resta; poi quello giusto passa
EV6 finestra di 44 colonne, titoli ed etichette tagliati, valori iniziali da cambiare e da svuotare
EV7 due domande in fila: quella sotto non riceve la risposta dell'altra, e la risposta toglie una scheda sola
"""
import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

CLAUDE = next((c for c in (shutil.which("claude"), str(Path.home() / ".local/bin/claude"))
               if c and os.path.exists(c) and not os.path.realpath(c).startswith("/mnt/")), None)   # come dialogo-vero-verify
if not CLAUDE:
    print("SKIP elicit-vero: nessuna Claude Code nativa qui, nessun dialogo vero provato")
    sys.exit(0)
KEY = "chiave-finta-per-il-server-locale-" + "0" * 20
tmp = Path(T.tmpdir())
sock = f"cm-test-{os.getpid()}"
rd, st = tmp / "r", tmp / "s"
rd.mkdir()
(rd / "serve.pid").write_text(str(os.getpid()))   # un demone «vivo»: le push restano richieste in push-req
(rd / "devices.json").write_text(json.dumps({"uid-1": {"name": "Pixel 8"}}))
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(st), "accounts": {"personal": {"config_dir": str(tmp / "c")}}, "default_account": "personal", "terminal": {"backend": "none"},
                           "registry": {"file": str(tmp / "registry.json")}, "workspace": {"root": str(tmp)}, "relay": {"enabled": True, "dir": str(rd)},
                           "hooks": {"elicitation": {"enabled": True, "wait_s": 10}}}))
HOOK_ENV = {"CC_SUPERVISOR_CONFIG": str(cfg), "CM_TMUX_ARGS": f"-L {sock}", "CM_HOME": str(tmp), "CM_PROC_SCAN_PIDS": ""}
os.environ.update(HOOK_ENV, HOME=str(tmp))
os.environ.pop("TMUX", None)
os.environ.pop("TMUX_PANE", None)
spec = importlib.util.spec_from_file_location("cm_relay", T.SCRIPTS / "cm-relay.py")
RL = importlib.util.module_from_spec(spec)
spec.loader.exec_module(RL)
EL = RL.elicit_mod()
procs = []

REPORT = {"mode": "form", "message": "deposito recorded 1 error of its own tools. Send it?\nBelow is the exact text.\nriga tre\nriga quattro\nriga cinque\nriga sei",
          "requestedSchema": {"type": "object", "required": ["choice"], "properties": {"choice": {"type": "string", "title": "Send the anonymized report?", "enum": ["Send", "Always anonymous", "Not now"]}}}}
MIXED = {"mode": "form", "message": "Which environment?", "requestedSchema": {"type": "object", "required": ["env", "confirm"], "properties": {
    "env": {"type": "string", "title": "Environment", "enum": ["staging", "prod"], "enumNames": ["Staging", "Production"]},
    "confirm": {"type": "boolean", "title": "Confirm", "default": False}, "count": {"type": "integer", "minimum": 1, "maximum": 5}, "note": {"type": "string", "description": "Why"}}}}
MAIL = {"mode": "form", "message": "Where to?", "requestedSchema": {"type": "object", "required": ["mail"], "properties": {"mail": {"type": "string", "format": "email"}}}}
LONG = {"mode": "form", "message": "Una domanda con dei valori iniziali che sulla finestra stretta non ci sta su una riga", "requestedSchema": {"type": "object", "properties": {
    "a": {"type": "string", "title": "Un titolo davvero molto lungo che non sta di sicuro su una riga", "default": "pippo pluto"},
    "b": {"type": "string", "title": "Nota", "default": "da togliere"},
    "c": {"type": "string", "title": "Scelta", "enum": ["Una etichetta lunga che non sta sulla riga stretta", "Due", "Tre", "Quattro"], "default": "Tre"},
    "d": {"type": "boolean", "title": "Davvero", "default": True}}}}
BASH = {"name": "Bash", "input": {"command": "touch prova-uno && rm -f niente-*", "description": "Crea il file di prova"}}


def start(tm, name, ask, cols=100, rows=40, cancel=0, prompt="", wait_for=""):
    d = tmp / name
    (d / "home/.claude").mkdir(parents=True)
    (d / "work").mkdir()
    port = d / "port"
    procs.append(subprocess.Popen([sys.executable, str(T.ROOT / "tests/lib/fake_api.py"), str(port), json.dumps(BASH), str(d / "results")],
                                  env={**os.environ, **({"FAKE_API_WAIT_FOR": wait_for} if wait_for else {})}))
    T.wait_until(lambda: port.exists() and port.read_text(), 10)
    conf = json.dumps({"hasCompletedOnboarding": True, "theme": "dark", "numStartups": 5, "customApiKeyResponses": {"approved": [KEY[-20:]], "rejected": []},
                       "projects": {str(d / "work"): {"hasTrustDialogAccepted": True, "hasCompletedProjectOnboarding": True}}})
    (d / "home/.claude/.claude.json").write_text(conf)
    (d / "home/.claude.json").write_text(conf)
    hook = " ".join(f"{k}={shlex.quote(v)}" for k, v in HOOK_ENV.items()) + f" {shlex.quote(sys.executable)} {shlex.quote(str(T.SCRIPTS / 'cm-hook.py'))} "
    (d / "home/.claude/settings.json").write_text(json.dumps({"hooks": {e: [{"hooks": [{"type": "command", "command": hook + e, "timeout": 150}]}] for e in ("Elicitation", "ElicitationResult")}}))
    (d / "mcp.json").write_text(json.dumps({"mcpServers": {"deposito": {"command": sys.executable, "args": [str(T.ROOT / "tests/lib/fake_mcp.py"), str(d / "risposte"), json.dumps(ask), str(cancel)]}}}))
    env = [f"PATH={os.environ['PATH']}", "TERM=xterm-256color", "LANG=C.UTF-8", f"HOME={d / 'home'}", f"CLAUDE_CONFIG_DIR={d / 'home/.claude'}", f"ANTHROPIC_BASE_URL=http://127.0.0.1:{port.read_text()}",
           f"ANTHROPIC_API_KEY={KEY}", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1", "DISABLE_AUTOUPDATER=1"]
    cmd = 'exec env -i TMUX_PANE="$TMUX_PANE" ' + " ".join(map(shlex.quote, [*env, CLAUDE, "--permission-mode", "default", "--mcp-config", str(d / "mcp.json"), "--strict-mcp-config", *([prompt] if prompt else [])]))
    subprocess.run(["tmux", "-L", tm.socket, "new-session", "-d", "-s", name, "-x", str(cols), "-y", str(rows), "-c", str(d / "work"), "sh", "-c", cmd], check=True)


def screen(name):
    return RL.pane_screen(name) or ""


def cards(name):
    return [r for r in EL.pending(st, int(time.time())) if r["session"] == name]


def nel_terminale(name, n=1):
    """La scheda e' passata al terminale e il dialogo e' disegnato."""
    return T.wait_until(lambda: len([r for r in cards(name) if r.get("where") == "terminal"]) == n and EL.dialog(screen(name)), 60)


def tocca(name, action, content=None, card=None):
    c = card or (cards(name) or [{"id": "e-0"}])[0]
    return RL.elicit_answer({"action": action, "content": content, "by": "phone-pixel8", "device": "phone"}, c["id"])


def risposte(name):
    p = tmp / name / "risposte"
    return [json.loads(x)["result"] for x in p.read_text().splitlines()] if p.exists() else []


version = subprocess.run([CLAUDE, "--version"], capture_output=True, text=True).stdout.strip()
print(f"Claude Code {version}")
try:
    with T.PrivateTmux(sock) as tm:
        aperta = tmp / "domanda-aperta"
        start(tm, "misto", [MIXED])
        start(tm, "rifiuta", [REPORT])
        start(tm, "annulla", [REPORT], cancel=25)
        start(tm, "coperto", [REPORT], prompt="ciao", wait_for=str(aperta))
        start(tm, "posta", [MAIL])
        start(tm, "stretto", [LONG], cols=44, rows=22)
        start(tm, "due", [REPORT, MIXED])

        ok = nel_terminale("misto")
        c = (cards("misto") or [{}])[0]
        pub = [e for e in RL.elicitations_list([{"tmux": "misto", "name": "misto", "session_id": c.get("session_id"), "status": "idle"}], time.time()) if e["id"] == c.get("id")]
        T.check(f"EV1 {version}: nobody answers within the hook's wait → the card stays, where terminal, 24 h, text and fields, nothing private",
                ok and len(pub) == 1 and pub[0]["where"] == "terminal" and pub[0]["expires_at"] - pub[0]["asked_at"] == 86400 and pub[0]["message"] == "Which environment?"
                and len(pub[0]["fields"]) == 4 and not {"session_id", "pane", "schema", "terminal_at"} & set(pub[0]), str(pub) + screen("misto"))
        a = tocca("misto", "accept", {"env": "prod", "confirm": True, "count": 3, "note": "prova: uno, due"})
        T.check("EV1 the phone's answer fills the form in the terminal: the server gets exactly those values",
                a[0] and T.wait_until(lambda: risposte("misto"), 10) and risposte("misto") == [{"action": "accept", "content": {"env": "prod", "confirm": True, "count": 3, "note": "prova: uno, due"}}], str((a, risposte("misto"))) + screen("misto"))
        T.check("EV1 the card is gone, the prompt is back", not cards("misto") and T.wait_until(lambda: EL.prompt_box(screen("misto")), 10), str(cards("misto")) + screen("misto"))

        nel_terminale("rifiuta")
        a = tocca("rifiuta", "decline")
        T.check("EV2 decline → the server gets decline, the card is gone", a[0] and T.wait_until(lambda: risposte("rifiuta") == [{"action": "decline"}], 10) and not cards("rifiuta"), str((a, risposte("rifiuta"))) + screen("rifiuta"))

        ok = nel_terminale("coperto")
        aperta.write_text("")
        T.wait_until(lambda: (tmp / "coperto/home/.claude/projects").exists() and "touch prova-uno" in "".join(p.read_text() for p in (tmp / "coperto/home/.claude/projects").rglob("*.jsonl")), 20)
        time.sleep(2)

        def permesso():
            now = time.time()
            text, opts = RL.question_of("coperto", "Bash")
            q = {"tool": "Bash", "text": text or "Bash", "options": opts, "asked_at": int(now) - 60, **RL.permission_body("coperto", "Bash", BASH["input"])}
            RL.permission_state("coperto", q, None, now)
            return q
        q = permesso()
        c = (cards("coperto") or [{}])[0]
        T.check("EV4 a permission under the question: the state says which question covers it, with its card's id; no «not recognized»",
                ok and q.get("covered_by") == {"server": "deposito", "id": c.get("id")} and q.get("unreadable") is True and "deposito recorded 1 error" in q["text"] and q["what"].startswith("Crea il file di prova: touch")
                and not (st / "dialogo-non-riconosciuto.txt").exists(), str(q) + screen("coperto"))
        a = tocca("coperto", "accept", {"choice": "Not now"})
        T.wait_until(lambda: "Do you want to proceed?" in screen("coperto"), 15)
        q = permesso()
        T.check("EV4 after the answer the permission can be read and answered; its command has not run by itself",
                a[0] and risposte("coperto") == [{"action": "accept", "content": {"choice": "Not now"}}] and "covered_by" not in q and "unreadable" not in q and q["options"][:1] == ["Yes"] and not (tmp / "coperto/work/prova-uno").exists(),
                str((a, q, risposte("coperto"))) + screen("coperto"))

        nel_terminale("posta")
        a = tocca("posta", "accept", {"mail": "ciao"})
        T.check("EV5 a value the dialog refuses → refused with its reason, nothing to the server, the card stays", not a[0] and "valid email" in a[1] and not risposte("posta") and len(cards("posta")) == 1, str(a) + screen("posta"))
        a = tocca("posta", "accept", {"mail": "prova@example.com"})
        T.check("EV5 then the right one goes through", a[0] and T.wait_until(lambda: risposte("posta") == [{"action": "accept", "content": {"mail": "prova@example.com"}}], 10), str((a, risposte("posta"))) + screen("posta"))

        nel_terminale("stretto")
        lungo = "parola numero uno e poi molte altre parole per vedere come va a capo"
        a = tocca("stretto", "accept", {"a": lungo, "c": "Una etichetta lunga che non sta sulla riga stretta", "d": False})
        T.check("EV6 44 columns, cut titles and labels: a default replaced, one emptied, a choice two entries up, a yes turned into no",
                a[0] and T.wait_until(lambda: risposte("stretto"), 10) and risposte("stretto") == [{"action": "accept", "content": {"a": lungo, "b": "", "c": "Una etichetta lunga che non sta sulla riga stretta", "d": False}}], str((a, risposte("stretto"))) + screen("stretto"))

        nel_terminale("due", 2)
        davanti = next((r for r in cards("due") if EL.is_it(EL.dialog(screen("due")), r)), {"id": "e-0"})
        dietro = next((r for r in cards("due") if r["id"] != davanti["id"]), {"id": "e-0"})
        a = tocca("due", "decline", card=dietro)
        b = tocca("due", "decline", card=davanti)
        T.check("EV7 two questions in a row: the one below is refused with the reason, the answer to the one on top removes only its card",
                not a[0] and "another question" in a[1] and b[0] and T.wait_until(lambda: len(risposte("due")) == 1, 10) and not T.wait_until(lambda: [r["id"] for r in cards("due")] != [dietro["id"]], 3), str((a, b, risposte("due"), cards("due"))) + screen("due"))
        b = tocca("due", "decline", card=dietro)
        T.check("EV7 then the other one", b[0] and T.wait_until(lambda: len(risposte("due")) == 2, 10) and not cards("due"), str((b, risposte("due"), cards("due"))) + screen("due"))

        T.wait_until(lambda: EL.prompt_box(screen("annulla")), 40)
        prima = len(cards("annulla"))
        time.sleep(EL.SETTLE_GRACE_S + 1)
        uno = (RL.settle_elicit(), len(cards("annulla")))
        due = (RL.settle_elicit(), len(cards("annulla")))
        T.check("EV3 the server takes its question back (no hook says it) → the card goes by itself, at the second reading without the dialog", prima == 1 and uno == (0, 1) and due == (1, 0) and risposte("annulla") == [], str((prima, uno, due, risposte("annulla"))) + screen("annulla"))
finally:
    for p in procs:
        p.kill()
T.rm(tmp)
T.finish()
