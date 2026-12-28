#!/usr/bin/env python3
"""Sessioni limitate quando scrive l'ospite (12/12/2026, supervisor-ospite-sessioni-12-12).

Design approvato dal maintainer il 12/12 alle 07:37 (accesso limitato con QR, §3-4): quando l'ospite scrive in una sessione
della sua cartella, quella gira nel profilo ristretto `~/.claude-ospiti` (--restricted, sandbox di Bash sulla cartella,
niente MCP ne' connettori), con la stessa conversazione ripulita delle righe aggiunte all'avvio; quando riscrive il
maintainer torna completa. Mai due processi sulla stessa conversazione.

G1 clean: via hook, istruzioni, contesto, prompt registrato, delta MCP, <system-reminder>, righe isMeta e di sistema;
   restano i turni, nell'ordine, con la catena parentUuid ricucita
G2 clean: tool_use e tool_result restano in coppia
G3 clean: compact_boundary e il riassunto della compattazione restano
G4 merge_back: solo le righe nuove dell'ospite, senza il suo prompt registrato; senza trascrizione completa la ricrea
G5 settings e argv: recinto sulla cartella condivisa, involucro ristretto; fuori da ogni condivisione → exit 2
G6 swap con operazioni finte: chiudi → aspetta → copia → lancia; busy → niente; mai un lancio col vecchio pid vivo
G7 cm-launch.sh con l'account ristretto: l'involucro, senza claude_args ne' remote control, nome osp-<cartella>
G8 argv segna fidata nel profilo anche la radice della condivisione (--add-dir), non solo la cartella di lavoro: il 13/12
   la prova sui dispositivi si e' fermata sulla domanda di Claude Code «Adding a new directory… trust?», senza nessuno
   davanti allo schermo; una radice fuori da workspace.root resta alla persona, come in cm-trust
G9 merge_back porta in fondo la riga last-prompt dell'ospite: Claude Code riprende dalla sua leafUuid, e senza quella la
   completa ripartiva dalla foglia di prima, senza i turni dell'ospite (prova del 13/12: «Nessun documento Word in
   questa conversazione»); una foglia su una riga tolta (il prompt registrato) sale al genitore tenuto
"""
import importlib.util
import json
import os
import subprocess
import sys
import zipfile  # noqa: F401 — usato dall'autoprova, qui solo per l'import
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
home, state = tmp / "home", tmp / "state"
ws = home / "Desktop" / "workspaces"
root = ws / "personali" / "pratiche"
pratica = root / "accordo-01"
for d in (home / ".claude", home / ".claude-ospiti", state, pratica):
    d.mkdir(parents=True)
cfg = tmp / "config.json"
CFG = {"language": "it", "state_dir": str(state), "default_account": "personale", "workspace": {"root": str(ws)},
       "accounts": {"personale": {"config_dir": str(home / ".claude")},
                    "ospiti": {"config_dir": str(home / ".claude-ospiti"), "tmux_prefix": "osp-", "restricted": True,
                               "remote_control": False, "label": "ospiti"}},
       "session": {"claude_args": ["--dangerously-skip-permissions"], "remote_control": True, "window_by_default": False},
       "relay": {"enabled": False}, "sessions": {"max_sessions": 9}}
cfg.write_text(json.dumps(CFG, indent=2))
os.chmod(cfg, 0o600)
for k in ("TMUX", "TMUX_PANE", "CLAUDECODE"):
    os.environ.pop(k, None)
os.environ.update({"HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg), "CM_PROC_SCAN_PIDS": "",
                   "LANG": "it_IT.UTF-8"})

spec = importlib.util.spec_from_file_location("cm_guest", T.SCRIPTS / "cm-guest.py")
G = importlib.util.module_from_spec(spec)
spec.loader.exec_module(G)

SID = "11111111-2222-3333-4444-555555555555"


def E(uuid, parent, type_, **kw):
    d = {"parentUuid": parent, "isSidechain": False, "type": type_, "uuid": uuid, "sessionId": SID,
         "timestamp": f"2026-12-12T08:00:{len(uuid):02d}Z", "cwd": str(pratica)}
    d.update(kw)
    return d


def att(uuid, parent, kind, **kw):
    return E(uuid, parent, "attachment", attachment=dict({"type": kind}, **kw))


FULL = [
    {"type": "permission-mode", "permissionMode": "bypassPermissions", "sessionId": SID},
    {"type": "session-owner", "accountUuid": "acc-1", "sessionId": SID},
    att("a1", None, "hook_success", hookName="SessionStart:startup", stdout="RECAP RECENTE (docs/recap.md): cliente-x"),
    att("a2", "a1", "hook_additional_context", content=["SUPERVISOR (sessioni parallele…", "Impegni: cliente-y"]),
    att("a3", "a2", "instructions", files=[{"path": "~/.claude/CLAUDE.md", "content": "# Istruzioni globali utente\n…"}]),
    att("a4", "a3", "session_context", context={"userEmail": "persona@example.com"}),
    att("a5", "a4", "prompt_snapshot", systemPrompt=["Contents of ~/.claude/CLAUDE.md"]),
    att("a6", "a5", "mcp_instructions_delta", addedNames=["chrome-bridge"]),
    E("u1", "a6", "user", message={"role": "user", "content": "<system-reminder>\nRECAP RECENTE: cliente-x\n</system-reminder>\nLa parola segreta è ZAFFERANO."}),
    E("u1m", "u1", "user", isMeta=True, message={"role": "user", "content": [{"type": "text", "text": "Base directory for this skill: caveman"}]}),
    E("s1", "u1m", "system", subtype="stop_hook_summary", content="hook"),
    E("r1", "s1", "assistant", message={"role": "assistant", "content": [{"type": "text", "text": "Ricevuto."}]}),
    E("r2", "r1", "assistant", message={"role": "assistant", "content": [{"type": "tool_use", "id": "toolu_A", "name": "Read", "input": {"file_path": "nota.txt"}}]}),
    att("a7", "r2", "hook_success", hookName="PostToolUse", stdout="Impegni: cliente-z"),
    E("u2", "a7", "user", message={"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_A", "content": "nota"}]}),
    E("r3", "u2", "assistant", message={"role": "assistant", "content": [{"type": "text", "text": "Letto."}]}),
    {"type": "last-prompt", "leafUuid": "r3", "sessionId": SID},
    {"type": "custom-title", "customTitle": "accordo-01", "sessionId": SID},
]
MARKERS = ("RECAP RECENTE", "Impegni:", "Istruzioni globali utente", "persona@example.com", "SUPERVISOR (sessioni",
           "chrome-bridge", "Base directory for this skill")

c = G.clean(FULL)
dump = json.dumps(c, ensure_ascii=False)
uuids = [e.get("uuid") for e in c if e.get("uuid")]
kept = set(uuids)
T.check("G1 clean: no hook, instructions, session context, recorded prompt, MCP delta, <system-reminder>, isMeta or system "
        "line; the turns stay in order and every parentUuid is None or a kept uuid",
        not any(m in dump for m in MARKERS) and not any(e.get("type") == "attachment" for e in c)
        and uuids == ["u1", "r1", "r2", "u2", "r3"] and "ZAFFERANO" in dump
        and all(e.get("parentUuid") in (None, *kept) for e in c if e.get("uuid"))
        and [e.get("parentUuid") for e in c if e.get("uuid")] == [None, "u1", "r1", "r2", "u2"]
        and any(e.get("type") == "custom-title" for e in c) and not any(e.get("type") in ("last-prompt", "permission-mode", "session-owner") for e in c),
        f"{uuids} {[e.get('parentUuid') for e in c if e.get('uuid')]} {[m for m in MARKERS if m in dump]}")
uses = {b.get("id") for e in c if e.get("type") == "assistant" for b in e["message"]["content"] if b.get("type") == "tool_use"}
results = {b.get("tool_use_id") for e in c if e.get("type") == "user" and isinstance(e["message"]["content"], list)
           for b in e["message"]["content"] if b.get("type") == "tool_result"}
T.check("G2 clean: tool_use and tool_result stay paired", uses == results == {"toolu_A"}, f"{uses} {results}")

COMPACT = FULL[:-2] + [
    att("a8", "r3", "hook_additional_context", content=["Impegni: cliente-w"]),
    E("cb", None, "system", subtype="compact_boundary", logicalParentUuid="a8", content="Conversation compacted"),
    E("cs", "cb", "user", isCompactSummary=True, message={"role": "user", "content": "Riassunto: la parola è ZAFFERANO."}),
    att("a9", "cs", "hook_success", stdout="RECAP RECENTE"),
    E("r4", "a9", "assistant", message={"role": "assistant", "content": [{"type": "text", "text": "Ripreso."}]}),
]
c3 = G.clean(COMPACT)
u3 = [e.get("uuid") for e in c3 if e.get("uuid")]
cb = next((e for e in c3 if e.get("uuid") == "cb"), {})
T.check("G3 clean: compact_boundary and the compaction summary stay, the chain is stitched over the removed lines",
        u3[-3:] == ["cb", "cs", "r4"] and next(e for e in c3 if e.get("uuid") == "r4")["parentUuid"] == "cs"
        and cb.get("logicalParentUuid") in (None, *set(u3)) and "Impegni:" not in json.dumps(c3, ensure_ascii=False),
        f"{u3} {cb}")

guest_new = [
    att("g0", "r3", "prompt_snapshot", systemPrompt=["restricted"]),
    E("g1", "g0", "user", message={"role": "user", "content": "Qual è la parola?"}),
    E("g2", "g1", "assistant", message={"role": "assistant", "content": [{"type": "text", "text": "ZAFFERANO"}]}),
    {"type": "permission-mode", "permissionMode": "acceptEdits", "sessionId": SID},
]
m = G.merge_back(FULL, c + guest_new)
added = m[len(FULL):]
m0 = G.merge_back([], c + guest_new)
T.check("G4 merge_back: only the guest's new lines, without its recorded prompt or uuid-less lines; with no full transcript "
        "it rebuilds the conversation from the guest's uuid lines",
        m[:len(FULL)] == FULL and [e.get("uuid") for e in added] == ["g1", "g2"] and added[0]["parentUuid"] == "r3"
        and [e.get("uuid") for e in m0] == ["u1", "r1", "r2", "u2", "r3", "g1", "g2"],
        f"{[e.get('uuid') for e in added]} {[e.get('uuid') for e in m0]}")

# --- G5 recinto e involucro ------------------------------------------------------------------------------------------
conf = json.loads(cfg.read_text())
prof = home / ".claude-ospiti"
s5 = G.settings(conf, root, prof)
sb = s5.get("sandbox") or {}
fs = sb.get("filesystem") or {}
ok_set = (s5.get("disableClaudeAiConnectors") is True
          and (s5.get("permissions") or {}).get("blockReadsOutsideWorkingDirectories") is True
          and "Read(~/.claude/**)" in s5["permissions"]["deny"] and f"Read({prof}/.credentials.json)" in s5["permissions"]["deny"]
          and sb.get("enabled") is True and sb.get("failIfUnavailable") is True and sb.get("autoAllowBashIfSandboxed") is True
          and sb.get("allowUnsandboxedCommands") is False and (sb.get("network") or {}).get("allowAllUnixSockets") is True
          and fs.get("denyRead") == [str(home), f"/run/user/{os.getuid()}", "/tmp"]
          and fs.get("allowRead") == [str(root), str(prof / "tools")] and fs.get("allowWrite") == [str(root)])
p5, hosts = s5["permissions"], {x[16:-1] for x in s5["permissions"]["deny"] if x.startswith("WebFetch(domain:")}
T.check("G5 supervisor-ospite-permessi-28-12: searches, pages and commands without questions; the network of the commands stays closed (no WebFetch(domain:…) in allow, no domain allowed, a host refused and not asked)",
        p5.get("allow") == ["WebSearch", "WebFetch", "Bash"] and sb["network"] == {"allowAllUnixSockets": True, "strictAllowlist": True} and "excludedCommands" not in sb, str(p5.get("allow")) + str(sb.get("network")))
T.check("G5 the pages of the home network and of Tailscale are refused",
        {"127.*.*.*", "10.*.*.*", "192.168.*.*", "169.254.*.*", "172.16.*.*", "172.31.*.*", "100.64.*.*", "100.127.*.*", "*.local", "*.lan", "*.ts.net"} <= hosts
        and not {"172.15.*.*", "172.32.*.*", "100.63.*.*", "100.128.*.*"} & hosts, str(sorted(hosts))[:300])
r5 = subprocess.run([sys.executable, str(T.SCRIPTS / "cm-guest.py"), "argv", str(pratica), "--root", str(root), "--resume", SID],
                    capture_output=True, text=True, timeout=30)
try:
    a5 = json.loads(r5.stdout)
except ValueError:
    a5 = {"env": {}, "args": []}
args5, env5 = a5["args"], a5["env"]
sfile = Path(args5[args5.index("--settings") + 1]) if "--settings" in args5 else Path("/nope")
r5b = subprocess.run([sys.executable, str(T.SCRIPTS / "cm-guest.py"), "argv", str(ws / "personali")], capture_output=True, text=True, timeout=30)
(state / "shares.json").write_text(json.dumps({"shares": [{"name": "ospite", "folder": str(root)}]}))
r5c = subprocess.run([sys.executable, str(T.SCRIPTS / "cm-guest.py"), "argv", str(pratica)], capture_output=True, text=True, timeout=30)
T.check("G5 settings: no claude.ai connectors, reads outside blocked, Bash in the sandbox on the shared folder (allowAllUnixSockets, "
        "home, /run/user and /tmp hidden); argv: the restricted wrapper with the profile's env and the settings file written; "
        "outside every share and without --root → exit 2; a share in shares.json is enough",
        ok_set and r5.returncode == 0 and args5[:2] == ["--restricted", "--strict-mcp-config"]
        and args5[args5.index("--tools") + 1] == G.TOOLS and args5[args5.index("--add-dir") + 1] == str(root)
        and args5[args5.index("--permission-mode") + 1] == "acceptEdits" and args5[args5.index("--resume") + 1] == SID
        and "--system-prompt-snapshot" in args5 and "--dangerously-skip-permissions" not in args5
        and env5.get("CLAUDE_CONFIG_DIR") == str(prof) and env5.get("CLAUDE_CODE_TMPDIR") == str(prof / "tmp")
        and env5.get("PATH", "").startswith(str(prof / "tools" / "venv" / "bin") + ":")
        and json.loads(sfile.read_text()) == s5 and (sfile.stat().st_mode & 0o777) == 0o600
        and r5b.returncode == 2 and r5c.returncode == 0,
        f"set {ok_set} rc {r5.returncode} {r5.stderr[-200:]} | {args5} | {env5} | rc_out {r5b.returncode} | rc_share {r5c.returncode}")


# --- G6 scambio con operazioni finte ---------------------------------------------------------------------------------
class FakeOps:
    def __init__(self, row, die_after=2):
        self.row, self.log, self.alive_calls, self.die_after, self.dead = row, [], 0, die_after, False

    def holder(self, conv_id):
        self.log.append("holder")
        return self.row

    def close(self, row):
        self.log.append("close " + row["tmux"])

    def alive(self, pid):
        self.alive_calls += 1
        if self.alive_calls > self.die_after:
            self.dead = True
        return not self.dead

    def kill(self, pid, sig=None):
        self.log.append("kill")
        self.dead = True

    def launch(self, folder, conv_id, account):
        self.log.append(f"launch {account} pid_alive={not self.dead}")
        self.row = {"tmux": "osp-accordo-01" if account == "ospiti" else "accordo-01", "account": account, "status": "idle", "pid": 999}
        return 0, ""

    def sleep(self, s):
        self.log.append("sleep")


full_p = G.transcript(home / ".claude", pratica, SID)
guest_p = G.transcript(prof, pratica, SID)
G.write_jsonl(full_p, FULL)
ops = FakeOps({"tmux": "accordo-01", "account": "personale", "status": "idle", "pid": 4242})
res = G.swap(conf, pratica, SID, "limited", ops=ops)
copy_ok = guest_p.is_file() and G.read_jsonl(guest_p) == G.clean(FULL)
order = [x for x in ops.log if x != "sleep" and x != "holder"]
ops_b = FakeOps({"tmux": "accordo-01", "account": "personale", "status": "busy", "pid": 4242})
res_b = G.swap(conf, pratica, SID, "limited", ops=ops_b)
G.write_jsonl(guest_p, G.read_jsonl(guest_p) + guest_new)
ops_f = FakeOps({"tmux": "osp-accordo-01", "account": "ospiti", "status": "idle", "pid": 5151}, die_after=99)
res_f = G.swap(conf, pratica, SID, "full", ops=ops_f)
back = [e.get("uuid") for e in G.read_jsonl(full_p)][-2:]
T.check("G6 swap with fake ops: close → wait for the old pid → cleaned copy → launch, never a launch with the old pid alive; busy "
        "→ neither close nor launch; back to full: the old pid killed after the wait, the guest's turns merged into the full "
        "transcript before the launch",
        res.get("ok") and res.get("account") == "ospiti" and order == ["close accordo-01", "launch ospiti pid_alive=False"]
        and copy_ok and res_b == {"ok": False, "reason": "busy", "name": "accordo-01", "account": "personale"}
        and ops_b.log == ["holder"] and res_f.get("ok") and res_f.get("account") == "personale"
        and [x for x in ops_f.log if x not in ("sleep", "holder")] == ["close osp-accordo-01", "kill", "launch personale pid_alive=False"]
        and back == ["g1", "g2"],
        f"{res} {ops.log} copy {copy_ok} | {res_b} {ops_b.log} | {res_f} {ops_f.log} {back}")

# --- G7 cm-launch.sh con l'account ristretto ---------------------------------------------------------------------------
FAKE = T.ROOT / "tests" / "lib" / "fake-claude.sh"
alog = tmp / "args.log"
with T.PrivateTmux() as tm:
    env7 = dict(os.environ, CM_TMUX_ARGS=tm.env["CM_TMUX_ARGS"], CM_CLAUDE_BIN=str(FAKE), FAKE_CLAUDE_ARGS_LOG=str(alog),
                FAKE_CLAUDE_ECHO_ENV="CLAUDE_CONFIG_DIR,CLAUDE_CODE_TMPDIR", CM_LAUNCH_NO_TTY="1")
    r7 = subprocess.run([str(T.SCRIPTS / "cm-launch.sh"), str(pratica), "--account", "ospiti", "--no-window", "--force"],
                        capture_output=True, text=True, env=env7, timeout=120)
    import time as _t
    for _ in range(50):
        if alog.is_file() and alog.read_text().strip():
            break
        _t.sleep(0.1)
    names7 = tm("list-sessions", "-F", "#{session_name}").stdout.split()
    line7 = alog.read_text().strip().splitlines()[-1] if alog.is_file() and alog.read_text().strip() else ""
    (state / "shares.json").unlink()
    r7b = subprocess.run([str(T.SCRIPTS / "cm-launch.sh"), str(ws / "personali"), "--account", "ospiti", "--no-window", "--force"],
                         capture_output=True, text=True, env=env7, timeout=120)
T.check("G7 cm-launch.sh with the restricted account: the wrapper (--restricted, the settings file, acceptEdits), no claude_args "
        "(--dangerously-skip-permissions) nor --remote-control, CLAUDE_CONFIG_DIR the profile, tmux name osp-<folder>; a folder "
        "outside every share → refused, nothing launched",
        r7.returncode == 0 and "osp-accordo-01" in names7 and "--restricted" in line7 and "--settings" in line7
        and "--permission-mode acceptEdits" in line7 and "--dangerously-skip-permissions" not in line7
        and "--remote-control" not in line7 and f"ENV CLAUDE_CONFIG_DIR={prof}" in line7
        and f"ENV CLAUDE_CODE_TMPDIR={prof / 'tmp'}" in line7 and r7b.returncode == 2 and "osp-personali" not in names7,
        f"rc {r7.returncode} {r7.stderr[-300:]} | {names7} | {line7} | rc_out {r7b.returncode} {r7b.stderr[-200:]}")

# G8 (13/12/2026): la fiducia nella radice condivisa, data con --add-dir
cj = prof / ".claude.json"
cj.unlink(missing_ok=True)
r8 = subprocess.run([sys.executable, str(T.SCRIPTS / "cm-guest.py"), "argv", str(pratica), "--root", str(root)],
                    capture_output=True, text=True, timeout=30)
try:
    proj8 = json.loads(cj.read_text()).get("projects") or {}
except (OSError, ValueError):
    proj8 = {}
fuori = tmp / "fuori" / "condivisa"
(fuori / "pratica").mkdir(parents=True)
r8b = subprocess.run([sys.executable, str(T.SCRIPTS / "cm-guest.py"), "argv", str(fuori / "pratica"), "--root", str(fuori)],
                     capture_output=True, text=True, timeout=30)
try:
    proj8b = json.loads(cj.read_text()).get("projects") or {}
except (OSError, ValueError):
    proj8b = {}
T.check("G8 argv trusts the share's root (the --add-dir) in the profile's .claude.json, onboarding marked done too; "
        "a root outside workspace.root is not trusted",
        r8.returncode == 0 and (proj8.get(str(root)) or {}).get("hasTrustDialogAccepted") is True
        and json.loads(cj.read_text()).get("hasCompletedOnboarding") is True
        and r8b.returncode == 0 and str(fuori) not in proj8b,
        f"rc {r8.returncode} {r8.stderr[-200:]} | {list(proj8)} | rc_out {r8b.returncode} | {list(proj8b)}")

# G9 (13/12/2026): la foglia da cui riprende Claude Code
full9 = FULL + [{"type": "last-prompt", "lastPrompt": "vecchio", "leafUuid": "r3", "sessionId": SID}]
guest9 = c + [
    E("g1", "r3", "user", message={"role": "user", "content": "Crea il documento"}),
    E("g2", "g1", "assistant", message={"role": "assistant", "content": [{"type": "text", "text": "fatto"}]}),
    {"type": "last-prompt", "lastPrompt": "Crea il documento", "leafUuid": "g2", "sessionId": SID},
]
m9 = G.merge_back(full9, guest9)
lp9 = [e for e in m9 if e.get("type") == "last-prompt"]
guest9b = guest9[:-1] + [att("gs", "g2", "prompt_snapshot", systemPrompt=["restricted"]),
                         {"type": "last-prompt", "lastPrompt": "Crea il documento", "leafUuid": "gs", "sessionId": SID}]
m9b = G.merge_back(full9, guest9b)
lp9b = [e for e in m9b if e.get("type") == "last-prompt"]
m9c = G.merge_back(full9, c)
T.check("G9 merge_back ends with the guest's last-prompt (its leafUuid is where Claude Code resumes); a leaf on a removed "
        "line (the recorded prompt) climbs to the kept parent; with no new guest lines the full transcript stays as it is",
        lp9[-1].get("leafUuid") == "g2" and m9[-1] is not None and m9[-1].get("type") == "last-prompt"
        and lp9b[-1].get("leafUuid") == "g2" and "gs" not in {e.get("uuid") for e in m9b} and m9c == full9,
        f"{[e.get('leafUuid') for e in lp9]} {[e.get('leafUuid') for e in lp9b]} {len(m9c)} {len(full9)}")

T.finish()
