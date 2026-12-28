#!/usr/bin/env python3
"""cm-guest — le sessioni limitate quando scrive l'ospite (12/12/2026, supervisor-ospite-sessioni-12-12).

Design dell'accesso limitato con QR, approvato dal maintainer il 12/12 alle 07:37 (§3-4): una sessione di una cartella
condivisa gira nel profilo ristretto quando scrive l'ospite, con la stessa conversazione ripulita delle righe aggiunte
all'avvio, e torna completa quando riscrive il maintainer. Mai due processi sulla stessa conversazione.

Il profilo e' la config_dir dell'account con `restricted: true` (di solito `ospiti`, ~/.claude-ospiti). L'involucro:
  claude --restricted --strict-mcp-config --settings <recinto> --tools <elenco> --add-dir <cartella condivisa>
         --permission-mode acceptEdits --system-prompt-snapshot off
con CLAUDE_CONFIG_DIR del profilo, CLAUDE_CODE_TMPDIR=<profilo>/tmp e nel PATH il venv del profilo (python-docx).

Perche' il recinto e' fatto cosi' (misurato il 12/12 con Claude Code 2.1.346):
- --restricted confina i file tool alla cartella di lavoro e ad --add-dir;
- la sandbox di Bash di default qui non parte: il profilo AppArmor bwrap-userns-restrict di Ubuntu vieta all'helper
  seccomp di Claude Code il namespace utente annidato («apply-seccomp: write /proc/self/setgroups»).
  network.allowAllUnixSockets salta l'helper e bwrap (>= 0.8) toglie i namespace utente da se'; i socket del PC si
  nascondono con denyRead su /run/user/<uid> e /tmp, e la rete della sandbox resta chiusa (nessun dominio ammesso);
- con la tmp di default (/tmp/claude-<uid>) la Bash dell'ospite vedrebbe le tmp delle sessioni del maintainer:
  CLAUDE_CODE_TMPDIR la sposta nel profilo, dove la sandbox lascia vedere solo quella (non le credenziali).

  cm-guest.py argv FOLDER [--resume ID] [--root R] [--name N] [--nul]   ambiente e argomenti dell'involucro
  cm-guest.py swap FOLDER ID --to limited|full [--root R] [--model M] [--json]   scambia completa e limitata
  cm-guest.py clean FILE                                              la copia ripulita, su stdout (per vedere)
Uscite: 0 ok, 2 cartella fuori da ogni condivisione o argomenti sbagliati, 3 sessione al lavoro (busy), 4 altro errore.
"""
import fcntl
import importlib.util
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = "Read,Write,Edit,Glob,Grep,Bash,WebFetch,WebSearch,Skill"
# 28/12/2026 (supervisor-ospite-permessi-28-12): quello che l'ospite usa senza domande. --restricted non legge le regole
# salvate con «don't ask again» (cartella e utente), quindi ogni pagina e ogni ricerca chiedeva di nuovo, al maintainer.
# WebFetch nudo: WebFetch(domain:*) aprirebbe la rete anche ai comandi. Bash puo' starci perche' il limite e' la
# sandbox, che i comandi non possono lasciare (allowUnsandboxedCommands false), non la domanda
ALLOW = ("WebSearch", "WebFetch", "Bash")
# le pagine della rete di casa e di Tailscale; localhost, i nomi senza punto e gli IPv6 li rifiuta gia' WebFetch
PRIVATE_HOSTS = ("127.*.*.*", "10.*.*.*", "192.168.*.*", "169.254.*.*", "0.*.*.*",
                 *(f"172.{n}.*.*" for n in range(16, 32)), *(f"100.{n}.*.*" for n in range(64, 128)),
                 "*.local", "*.lan", "*.home", "*.internal", "*.home.arpa", "*.localhost", "*.ts.net")
REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>\s*", re.S)
# righe senza uuid che la copia dell'ospite tiene: il riassunto vecchio stile e il titolo
KEEP_NO_UUID = ("summary", "custom-title")
BUSY = ("busy", "waiting")


def _load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cm = _load("cm-config")


def M(key, **kw):
    return cm.msg(cm.load(warn=False), key, **kw)


def real(p):
    return os.path.realpath(os.path.expanduser(str(p)))


def slug(folder):
    """Il nome della cartella delle trascrizioni: OGNI carattere non alfanumerico diventa un trattino (come cm-launch)."""
    return re.sub(r"[^A-Za-z0-9]", "-", real(folder))


def transcript(config_dir, folder, conv_id):
    return Path(cm.expand(str(config_dir))) / "projects" / slug(folder) / f"{conv_id}.jsonl"


def read_jsonl(p):
    out = []
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        return []
    return out


def write_jsonl(p, entries):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        for e in entries:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    os.replace(tmp, p)


# --- pulizia e riunione ----------------------------------------------------------------------------------------------

def _strip_user(e):
    """Il turno dell'utente senza i blocchi <system-reminder> (contesto iniettato); None se non resta niente."""
    msg = dict(e.get("message") or {})
    content = msg.get("content")
    if isinstance(content, str):
        text = REMINDER.sub("", content)
        if not text.strip():
            return None
        msg["content"] = text
    elif isinstance(content, list):
        blocks = []
        for b in content:
            if isinstance(b, dict) and b.get("type") == "text":
                text = REMINDER.sub("", b.get("text") or "")
                if text.strip():
                    blocks.append(dict(b, text=text))
            else:
                blocks.append(b)
        if not blocks:
            return None
        msg["content"] = blocks
    return dict(e, message=msg)


def _keep(e):
    """La riga ripulita da tenere, o None."""
    t = e.get("type")
    if not e.get("uuid"):
        return e if t in KEEP_NO_UUID else None
    if t == "assistant":
        return e
    if t == "user":
        if e.get("isMeta"):
            return None
        return _strip_user(e)
    if t == "system":
        return e if e.get("subtype") == "compact_boundary" else None
    return None   # attachment (hook, istruzioni, contesto, prompt registrato, delta di MCP e skill) e tutto il resto


def _relink(entries, dropped_parent):
    """parentUuid (e logicalParentUuid) al piu' vicino antenato tenuto. dropped_parent: uuid tolto → il suo genitore."""
    def up(u):
        seen = set()
        while u in dropped_parent and u not in seen:
            seen.add(u)
            u = dropped_parent[u]
        return u
    out = []
    for e in entries:
        if e.get("uuid"):
            e = dict(e)
            for k in ("parentUuid", "logicalParentUuid"):
                if e.get(k) in dropped_parent:
                    e[k] = up(e[k])
        out.append(e)
    return out


def clean(entries):
    """La copia che apre l'ospite: i turni della conversazione, senza le righe aggiunte all'avvio e dagli hook."""
    kept, dropped = [], {}
    for e in entries:
        k = _keep(e)
        if k is None:
            if e.get("uuid"):
                dropped[e["uuid"]] = e.get("parentUuid")
            continue
        kept.append(k)
    return _relink(kept, dropped)


def merge_back(full, guest):
    """La trascrizione completa piu' le righe nuove della copia dell'ospite. Il suo prompt registrato (prompt_snapshot)
    non torna: la ripresa del maintainer userebbe il prompt ristretto. Righe senza uuid (modo dei permessi, titolo,
    ultimo prompt) dell'ospite non tornano, tranne l'ultima last-prompt: Claude Code riprende dalla sua leafUuid, e senza
    quella la completa ripartiva dalla foglia di prima, su un ramo senza i turni dell'ospite (13/12/2026)."""
    have = {e.get("uuid") for e in full if e.get("uuid")}
    new, dropped, leaf = [], {}, None
    for e in guest:
        u = e.get("uuid")
        if not u:
            if e.get("type") == "last-prompt" and e.get("leafUuid"):
                leaf = e
            continue
        if u in have:
            continue
        if e.get("type") == "attachment" and (e.get("attachment") or {}).get("type") == "prompt_snapshot":
            dropped[u] = e.get("parentUuid")
            continue
        new.append(e)
    out = _relink(new, dropped)
    if out and leaf:
        u, seen = leaf["leafUuid"], set()
        while u in dropped and u not in seen:   # una foglia sul prompt registrato, tolto: sale al genitore tenuto
            seen.add(u)
            u = dropped[u]
        if u in {e.get("uuid") for e in out}:
            out.append(dict(leaf, leafUuid=u))
    return list(full) + out


# --- profilo, recinto, involucro --------------------------------------------------------------------------------------

def guest_account(cfg):
    for name, a in (cfg.get("accounts") or {}).items():
        if isinstance(a, dict) and a.get("restricted") is True:
            return name
    return None


def profile_dir(cfg):
    name = guest_account(cfg)
    d = (cfg.get("accounts") or {}).get(name, {}).get("config_dir") if name else None
    return Path(cm.expand(d or "~/.claude-ospiti"))


def full_account(cfg, folder):
    acc = cm.account_for(cfg, folder) or cfg.get("default_account")
    if acc == guest_account(cfg) or acc not in (cfg.get("accounts") or {}):
        acc = cfg.get("default_account")
    return acc


def shares(cfg):
    p = Path(cm.expand(cfg.get("state_dir") or "~/.claude")) / "shares.json"
    try:
        data = json.loads(p.read_text())
    except (OSError, ValueError):
        return []
    items = data.get("shares") if isinstance(data, dict) else data
    return [s for s in items or [] if isinstance(s, dict) and isinstance(s.get("folder"), str)]


def _within(root, p):
    try:
        return os.path.commonpath([root, p]) == root
    except ValueError:
        return False


def share_root(cfg, folder, root=None):
    """La cartella condivisa che contiene `folder` (reale), o None: dall'argomento, o da <state_dir>/shares.json."""
    f = real(folder)
    if root:
        r = real(root)
        return Path(r) if _within(r, f) else None
    for s in shares(cfg):
        r = real(s["folder"])
        if _within(r, f):
            return Path(r)
    return None


def settings(cfg, root, profile):
    """Il file di --settings: niente connettori di claude.ai, letture fuori bloccate, Bash nella sandbox sulla cartella."""
    home = str(cm.home())
    profile = Path(profile)
    deny = ["Read(~/.claude/**)", "Read(~/.config/**)", "Read(~/.ssh/**)", "Read(~/.gnupg/**)",
            f"Read({profile}/.credentials.json)", f"Read({profile}/projects/**)"]
    for a in (cfg.get("accounts") or {}).values():
        d = real(cm.expand((a or {}).get("config_dir") or ""))
        if d and d != real(profile) and d != real(Path(home) / ".claude"):
            deny.append(f"Read({d}/**)")
    deny += [f"WebFetch(domain:{h})" for h in PRIVATE_HOSTS]
    return {
        "disableClaudeAiConnectors": True,
        "permissions": {"blockReadsOutsideWorkingDirectories": True, "allow": list(ALLOW), "deny": deny},
        "sandbox": {
            "enabled": True, "failIfUnavailable": True, "autoAllowBashIfSandboxed": True,
            "allowUnsandboxedCommands": False,
            # strictAllowlist (vale da --settings): un host chiesto da un comando e' rifiutato, senza domanda
            "network": {"allowAllUnixSockets": True, "strictAllowlist": True},
            "filesystem": {"denyRead": [home, f"/run/user/{os.getuid()}", "/tmp"],
                           "allowRead": [str(root), str(profile / "tools")],
                           "allowWrite": [str(root)]},
        },
    }


def ensure_profile_state(prof):
    """Il primo avvio interattivo del profilo chiederebbe l'onboarding (tema, benvenuto), e cm-launch lo lascerebbe alla
    persona: la sessione dell'ospite resterebbe ferma li'. Si segna fatto nel .claude.json del profilo, se manca."""
    p = Path(prof) / ".claude.json"
    try:
        data = json.loads(p.read_text()) if p.is_file() else {}
    except (OSError, ValueError):
        return
    if not isinstance(data, dict) or data.get("hasCompletedOnboarding") is True:
        return
    data["hasCompletedOnboarding"] = True
    tmp = p.with_name(p.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(data, indent=2) + "\n")
    os.replace(tmp, p)


def argv(cfg, folder, resume=None, root=None, name=None):
    """(env, args) dell'involucro; None se la cartella non sta in una condivisione. Scrive il file del recinto."""
    r = share_root(cfg, folder, root)
    if r is None:
        return None
    prof = profile_dir(cfg)
    (prof / "tmp").mkdir(parents=True, exist_ok=True)
    ensure_profile_state(prof)
    # 13/12/2026: Claude Code chiede la fiducia anche per la cartella data con --add-dir («Adding a new directory…»), e
    # la sessione dell'ospite non ha nessuno davanti allo schermo; cm-launch segna solo la cartella di lavoro. Stessa
    # regola di cm-trust: solo sotto workspace.root
    _load("cm-trust").ensure(str(r), str(prof))
    sfile = prof / "settings" / f"{slug(r)}.json"
    sfile.parent.mkdir(parents=True, exist_ok=True)
    tmp = sfile.with_name(sfile.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(settings(cfg, r, prof), indent=2) + "\n")
    os.replace(tmp, sfile)
    # 22/12/2026 (issue 9): su un Mac Apple Silicon tmux e gli altri strumenti di Homebrew stanno in /opt/homebrew/bin
    brew = "/opt/homebrew/bin:" if _load("cm-proc").mac() else ""
    env = {"CLAUDE_CONFIG_DIR": str(prof), "CLAUDE_CODE_TMPDIR": str(prof / "tmp"),
           "PATH": f"{prof / 'tools' / 'venv' / 'bin'}:{brew}/usr/local/bin:/usr/bin:/bin"}
    args = ["--restricted", "--strict-mcp-config", "--settings", str(sfile), "--tools", TOOLS, "--add-dir", str(r),
            "--permission-mode", "acceptEdits", "--system-prompt-snapshot", "off"]
    if resume:
        args += ["--resume", resume]
    if name:
        args += ["-n", name]
    return env, args


# --- scambio ----------------------------------------------------------------------------------------------------------

class Ops:
    """Le operazioni esterne dello scambio; i test le sostituiscono."""

    def holder(self, conv_id):
        cs = _load("cm-sessions")
        live = [r for r in cs.collect(read_screen=False)
                if r.get("session_id") == conv_id and r.get("status") != "dead" and not r.get("host")]
        return live[0] if live else None

    def close(self, row):
        cs = _load("cm-sessions")
        if row.get("tmux"):
            subprocess.run(cs.TMUX + ["kill-session", "-t", "=" + row["tmux"]], capture_output=True, timeout=10)
        elif row.get("pid"):
            self.kill(row["pid"], signal.SIGTERM)

    def alive(self, pid):
        return _load("cm-proc").alive(pid)

    def kill(self, pid, sig=signal.SIGKILL):
        try:
            os.kill(int(pid), sig)
        except (OSError, ValueError, TypeError):
            pass

    def __init__(self, root=None, model=None):
        self.root, self.model = root, model

    def launch(self, folder, conv_id, account):
        # la cartella condivisa data a mano (l'autoprova) arriva a `cm-guest.py argv` di cm-launch come CM_GUEST_ROOT
        env = dict(os.environ, CM_LAUNCH_NO_TTY="1", **({"CM_GUEST_ROOT": str(self.root)} if self.root else {}))
        r = subprocess.run([str(HERE / "cm-launch.sh"), str(folder), "--resume", conv_id, "--account", account,
                            "--no-window", "--force"] + (["--model", self.model] if self.model else []),
                           capture_output=True, text=True, timeout=120, env=env)
        return r.returncode, (r.stdout + r.stderr)[-600:]

    def sleep(self, s):
        time.sleep(s)


def swap(cfg, folder, conv_id, to, root=None, ops=None, wait_s=15.0, model=None):
    """Porta la conversazione nella versione `to` ("limited" o "full"). {"ok", "reason", "name", "account"}."""
    ops = ops or Ops(root=root, model=model)
    guest = guest_account(cfg)
    if to not in ("limited", "full") or not guest:
        return {"ok": False, "reason": "bad_args"}
    if to == "limited" and share_root(cfg, folder, root) is None:
        return {"ok": False, "reason": "not_shared"}
    target = guest if to == "limited" else full_account(cfg, folder)
    lockdir = Path(cm.expand(cfg.get("state_dir") or "~/.claude")) / "guest-swap"
    lockdir.mkdir(parents=True, exist_ok=True)
    with open(lockdir / f"{conv_id}.lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        row = ops.holder(conv_id)
        if row and row.get("account") == target:
            return {"ok": True, "reason": "already", "name": row.get("tmux") or row.get("name"), "account": target}
        if row:
            if row.get("status") in BUSY:
                return {"ok": False, "reason": "busy", "name": row.get("tmux") or row.get("name"), "account": row.get("account")}
            ops.close(row)
            pid, t = row.get("pid"), 0.0
            while pid and ops.alive(pid) and t < wait_s:
                ops.sleep(0.2)
                t += 0.2
            if pid and ops.alive(pid):
                ops.kill(pid)
                ops.sleep(1.0)
                if ops.alive(pid):
                    return {"ok": False, "reason": "still_alive", "account": row.get("account")}
        accs = cfg.get("accounts") or {}
        full_p = transcript(accs[full_account(cfg, folder)]["config_dir"], folder, conv_id)
        guest_p = transcript(profile_dir(cfg), folder, conv_id)
        full = read_jsonl(full_p)
        if guest_p.is_file():
            merged = merge_back(full, read_jsonl(guest_p))
            if len(merged) != len(full):
                write_jsonl(full_p, merged)
                full = merged
        if to == "limited":
            if not full:
                return {"ok": False, "reason": "no_conversation"}
            write_jsonl(guest_p, clean(full))
        elif not full:
            return {"ok": False, "reason": "no_conversation"}
        rc, out = ops.launch(folder, conv_id, target)
        if rc != 0:
            return {"ok": False, "reason": "launch_failed", "detail": out, "account": target}
        row = ops.holder(conv_id)
        return {"ok": True, "reason": "swapped", "name": (row or {}).get("tmux") or (row or {}).get("name"), "account": target}


# --- riga di comando --------------------------------------------------------------------------------------------------

def _opt(av, name):
    return av[av.index(name) + 1] if name in av and av.index(name) + 1 < len(av) else None


def main(av):
    cfg = cm.load(warn=False)
    if not av or av[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    cmd, rest = av[0], av[1:]
    if cmd == "argv" and rest:
        got = argv(cfg, rest[0], resume=_opt(rest, "--resume"), root=_opt(rest, "--root") or os.environ.get("CM_GUEST_ROOT"),
                   name=_opt(rest, "--name"))
        if got is None:
            print(M("guest.not_shared", path=rest[0]), file=sys.stderr)
            return 2
        env, args = got
        if "--nul" in rest:
            sys.stdout.write("\0".join([f"{k}={v}" for k, v in env.items()] + ["--"] + args) + "\0")
        else:
            print(json.dumps({"env": env, "args": args}, ensure_ascii=False))
        return 0
    if cmd == "swap" and len(rest) >= 2 and _opt(rest, "--to"):
        res = swap(cfg, rest[0], rest[1], _opt(rest, "--to"), root=_opt(rest, "--root"), model=_opt(rest, "--model"))
        if "--json" in rest:
            print(json.dumps(res, ensure_ascii=False))
        else:
            print(M(f"guest.swap_{res['reason']}", name=res.get("name") or "", account=res.get("account") or ""))
        return 0 if res["ok"] else {"busy": 3, "bad_args": 2, "not_shared": 2}.get(res["reason"], 4)
    if cmd == "clean" and rest:
        for e in clean(read_jsonl(rest[0])):
            print(json.dumps(e, ensure_ascii=False))
        return 0
    print(__doc__.strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
