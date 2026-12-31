#!/usr/bin/env python3
"""Adattatori degli host di supervisor (piano docs/plans/2026-09-27-multi-pc.md, 2.1-2.2).

Un'interfaccia sola per ogni tipo di host. Il resto di supervisor (host, scheduler, offload, sondatore) usa solo
questi verbi e non sa se parla con la macchina locale, con un Linux via ssh o con un Windows nativo:

  probe(bench, webgl)   misure (1.2) in un dict
  exec(cmd, timeout)    comando breve e sincrono nella shell nativa: (rc, stdout, stderr)
  status()              snapshot: carico, RAM, disco, lavori, registro peer delle sessioni, file quota
  sync(job, build)      porta sull'host sorgente, asset mancanti e file di controllo; la cartella remota
  detach(job)           lancia il lavoro in modo che sopravviva al trasporto; id remoto
  fetch(job, paths, dest)  riporta i risultati, con lo sha256 remoto di ogni file
  cancel(job) · clean(job)

Il lavoro vero lo fa l'aiutante remoto (remote/cm-remote.sh o remote/cm-remote.ps1), versionato col plugin: stessi
verbi, stesso protocollo (una riga sentinella, poi UNA riga JSON sullo stdout). L'adattatore sceglie solo come
chiamarlo e come copiare i file.

Trasporto SSH: opzioni sempre da riga di comando, ~/.ssh/config non si tocca; known_hosts dedicato in state_dir con
StrictHostKeyChecking=yes (la chiave si fissa al primo `host add`, poi un cambio fallisce chiuso); connessione
riusata (ControlMaster) cosi' un sondaggio costa poco. Prove: CM_SSH_BIN e CM_SCP_BIN al posto di ssh e scp.
"""
import base64
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

# 24/11/2026 (supervisor-lancio-ambiente-24-11): le variabili che Claude Code mette nei suoi figli; copia di CM_CHILD_ENV in cm-lib.sh
CHILD_ENV = tuple("CLAUDECODE CLAUDE_CODE_BRIDGE_SESSION_ID CLAUDE_CODE_CHILD_NOTES_DIR CLAUDE_CODE_CHILD_SESSION CLAUDE_CODE_EFFORT_LEVEL CLAUDE_CODE_ENTRYPOINT CLAUDE_CODE_MESSAGING_SOCKET CLAUDE_CODE_MESSAGING_TOKEN CLAUDE_CODE_SESSION_ATTENDED CLAUDE_CODE_SESSION_ID CLAUDE_CODE_SSE_PORT CLAUDE_EFFORT CLAUDE_ENV_FILE CLAUDE_PID CLAUDE_PLUGIN_DATA CLAUDE_PLUGIN_ROOT CLAUDE_PROJECT_DIR".split())

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent
REMOTE = PLUGIN / "remote"
SENT = "@@CM-JSON@@"
HELPER_DIR = ".claude-master-remote"   # nella home remota
HELPER_FILES = {"posix": ["cm-remote.sh", "cm-bench.js", "cm-webgl.html"],
                "windows": ["cm-remote.ps1", "cm-bench.js", "cm-webgl.html"]}
KINDS = ("linux-tmux", "macos-tmux", "windows-native", "wsl", "cloud")
UNREACHABLE = re.compile(r"timed out|No route to host|Connection refused|Could not resolve|Network is unreachable|"
                         r"Connection closed by|Connection reset|kex_exchange_identification|Host is down", re.I)
HOSTKEY = re.compile(r"Host key verification failed|REMOTE HOST IDENTIFICATION HAS CHANGED|host key .* is not known", re.I)


class HostError(Exception):
    """Errore di un host, con un codice che i messaggi traducono: unreachable, hostkey, helper, remote, refused."""

    def __init__(self, code, detail=""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code, self.detail = code, detail


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def local_helper_shas(family):
    return {f: sha256_file(REMOTE / f) for f in HELPER_FILES[family]}


def clixml_text(err):
    """Il testo leggibile di uno stderr CLIXML di PowerShell (i blocchi <S S="Error">, con _x000D__x000A_ a capo)."""
    if "#< CLIXML" not in err:
        return err.strip()
    parts = re.findall(r'<S S="Error">(.*?)</S>', err, re.S)
    t = "".join(parts).replace("_x000D__x000A_", "\n").replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
    return t.strip()


def parse_helper(stdout):
    """Il JSON dopo la sentinella; None se manca (aiutante assente, shell rotta)."""
    if SENT not in stdout:
        return None
    tail = stdout.split(SENT, 1)[1].strip().splitlines()
    if not tail:
        return None
    try:
        return json.loads(tail[0])
    except ValueError:
        return None


# ------------------------------------------------------------------ trasporto
class SSH:
    def __init__(self, alias, state_dir, connect_timeout=4, first_contact=False):
        self.alias = alias
        self.state_dir = Path(state_dir)
        self.connect_timeout = int(connect_timeout)
        self.first_contact = first_contact
        self.ssh_bin = os.environ.get("CM_SSH_BIN") or "ssh"
        self.scp_bin = os.environ.get("CM_SCP_BIN") or "scp"

    def known_hosts(self):
        return self.state_dir / "known_hosts"

    def control_dir(self):
        """Il socket di ControlMaster deve stare sotto ~104 byte (limite dei socket Unix, macOS il piu' stretto): con
        uno state_dir lungo si ripiega su /tmp (spike del 27/09/2026: 'ControlPath too long')."""
        d = self.state_dir / "ssh"
        if len(str(d)) + 42 > 100:
            d = Path(tempfile.gettempdir()) / f"cm-ssh-{os.getuid()}"
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        return d

    def opts(self):
        self.state_dir.mkdir(parents=True, exist_ok=True)
        return ["-o", "BatchMode=yes", "-o", f"ConnectTimeout={self.connect_timeout}",
                "-o", "ControlMaster=auto", "-o", f"ControlPath={self.control_dir()}/%C", "-o", "ControlPersist=60",
                "-o", "ServerAliveInterval=2", "-o", "ServerAliveCountMax=2",
                "-o", f"UserKnownHostsFile={self.known_hosts()}", "-o", "GlobalKnownHostsFile=/dev/null",
                "-o", "StrictHostKeyChecking=" + ("accept-new" if self.first_contact else "yes"),
                "-o", "LogLevel=ERROR"]

    def _check(self, rc, err):
        if rc == 255:
            if HOSTKEY.search(err):
                raise HostError("hostkey", err.strip().splitlines()[-1] if err.strip() else "")
            if UNREACHABLE.search(err) or not err.strip():
                raise HostError("unreachable", err.strip().splitlines()[-1] if err.strip() else "")

    cmdline_max = None   # 09/11: WindowsNative mette quello di CreateProcess; oltre, sshd di Windows chiude senza dire niente

    def run(self, remote_cmd, timeout=60, input=None):
        if self.cmdline_max and len(remote_cmd) > self.cmdline_max:
            raise HostError("remote", f"comando di {len(remote_cmd)} caratteri, oltre i {self.cmdline_max} della riga di comando di Windows")
        argv = [self.ssh_bin] + self.opts() + [self.alias, remote_cmd]
        try:
            # senza input, stdin chiuso: ereditato, ssh passava al comando remoto le risposte che `host doctor`
            # aspettava dalla tastiera (O9c, visto con le suite in WSL il 13/10)
            p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, input=input,
                               stdin=subprocess.DEVNULL if input is None else None, encoding="utf-8", errors="replace")
        except subprocess.TimeoutExpired:
            raise HostError("unreachable", f"timeout {timeout}s")
        self._check(p.returncode, p.stderr)
        return p

    def put(self, local, remote, timeout=3600):
        argv = [self.scp_bin, "-q"] + self.opts() + [str(local), f"{self.alias}:{remote}"]
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        self._check(p.returncode, p.stderr)
        if p.returncode != 0:
            raise HostError("remote", f"scp put {local}: {p.stderr.strip()}")

    def get(self, remote, local, timeout=3600):
        argv = [self.scp_bin, "-q"] + self.opts() + [f"{self.alias}:{remote}", str(local)]
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        self._check(p.returncode, p.stderr)
        if p.returncode != 0:
            raise HostError("remote", f"scp get {remote}: {p.stderr.strip()}")

    def close(self):
        subprocess.run([self.ssh_bin] + self.opts() + ["-O", "exit", self.alias], capture_output=True, timeout=10)


# ------------------------------------------------------------------ adattatori
class Adapter:
    kind = ""
    family = "posix"
    remote = True
    verbs = {"probe", "exec", "status", "sync", "detach", "fetch", "cancel", "clean"}

    def __init__(self, name, host, cfg):
        self.name, self.host, self.cfg = name, host or {}, cfg
        sch = cfg.get("scheduler") or {}
        self.root = self.host.get("remote_root") or (sch.get("remote_root") or {}).get(self.family) or "~/claude-work"
        self.state_dir = Path(os.path.expanduser(cfg.get("state_dir") or "~/.local/state/cc-supervisor"))
        if os.environ.get("CM_HOME") and str(cfg.get("state_dir", "")).startswith("~"):
            self.state_dir = Path(os.environ["CM_HOME"]) / str(cfg["state_dir"])[2:]
        self.timeout = int(sch.get("ssh_connect_timeout_s", 4))

    # --- da implementare per tipo
    def helper(self, verb, *args, timeout=120):
        raise NotImplementedError

    def put(self, local, remote_abs):
        raise NotImplementedError

    def get(self, remote_abs, local):
        raise NotImplementedError

    def exec(self, cmd, timeout=30):
        raise NotImplementedError

    def install_helper(self):
        raise NotImplementedError

    # --- verbi comuni, uguali per tutti (il protocollo dell'aiutante e' lo stesso)
    def call(self, verb, *args, timeout=120):
        d = self.helper(verb, *args, timeout=timeout)
        if not d.get("ok"):
            raise HostError("remote", d.get("error") or verb)
        return d

    def helper_version(self):
        try:
            return self.helper("version", timeout=30).get("files") or {}
        except HostError as e:
            if e.code in ("unreachable", "hostkey"):
                raise
            return {}

    def helper_ok(self):
        want = local_helper_shas(self.family)
        have = self.helper_version()
        return all(have.get(f) == s for f, s in want.items()), have

    def probe(self, bench=False, webgl=False):
        args = (["--bench"] if bench else []) + (["--webgl"] if webgl else [])
        return self.call("probe", *args, timeout=240 if (bench or webgl) else 90)

    def status(self):
        # 1.75: the disk reported is the one of the sessions root (D: on win), not of the job root
        sroot = (self.host.get("sessions") or {}).get("root")
        return self.call("status", *([str(sroot)] if sroot else []), timeout=60)

    def sync(self, job, build_bundle):
        """3.2: cartella del lavoro, manifesto degli asset, solo gli sha che mancano, un bundle, estrazione.
        `build_bundle(missing_shas)` prepara il bundle locale e ne restituisce il percorso (lo fa cm-offload)."""
        prep = self.call("prepare", job["id"])
        rdir, sep = prep["dir"], prep.get("sep") or "/"
        job["remote_dir"], job["remote_sep"] = rdir, sep
        missing = []
        if job.get("manifest"):
            self.put(job["manifest"], rdir + sep + "manifest.txt")
            missing = self.call("missing", job["id"]).get("missing") or []
        bundle = build_bundle(missing)
        self.put(bundle, rdir + sep + "bundle.tar")
        self.call("unpack", job["id"], timeout=1800)
        return {"dir": rdir, "missing": missing, "free_gb": prep.get("free_gb")}

    def detach(self, job):
        return self.call("detach", job["id"]).get("id")

    def fetch(self, job, paths, dest):
        d = self.call("pack", job["id"], *paths, timeout=1800)
        dest = Path(dest)
        dest.mkdir(parents=True, exist_ok=True)
        tar_local = dest.parent / f".cm-out-{job['id']}.tar"
        self.get(d["tar"], tar_local)
        subprocess.run(["tar", "-xf", str(tar_local), "-C", str(dest)], check=True)
        tar_local.unlink()
        seen, out = set(), []
        for f in d.get("files") or []:   # un aiutante vecchio poteva elencare due volte lo stesso file
            if f["path"] not in seen:
                seen.add(f["path"])
                out.append(f)
        return out

    def cancel(self, job):
        return self.call("cancel", job["id"])

    def clean(self, job=None, older_days=None):
        if older_days is not None:
            return self.call("clean", "--older", str(older_days))
        return self.call("clean", job["id"])


class LocalPosix(Adapter):
    """L'host `local`: l'aiutante gira dalla copia del plugin, niente installazione e niente trasporto."""
    kind = "linux-tmux"
    remote = False

    def helper(self, verb, *args, timeout=120):
        try:
            p = subprocess.run(["sh", str(REMOTE / "cm-remote.sh"), self.root, verb, *args], capture_output=True,
                               text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise HostError("remote", f"{verb} timeout {timeout}s")
        d = parse_helper(p.stdout)
        if d is None:
            raise HostError("helper", p.stderr.strip()[-300:])
        return d

    def put(self, local, remote_abs):
        shutil.copyfile(local, remote_abs)

    def get(self, remote_abs, local):
        shutil.copyfile(remote_abs, local)

    def exec(self, cmd, timeout=30):
        p = subprocess.run(["sh", "-c", cmd], capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr

    def install_helper(self):
        return True

    def helper_ok(self):
        return True, local_helper_shas("posix")


class SSHPosix(Adapter):
    """linux-tmux, macos-tmux e wsl raggiunti via ssh: l'aiutante e' cm-remote.sh in ~/.claude-master-remote."""
    kind = "linux-tmux"

    def __init__(self, name, host, cfg, first_contact=False):
        super().__init__(name, host, cfg)
        self.ssh = SSH((host.get("transport") or {}).get("ssh") or name, self.state_dir, self.timeout, first_contact)

    def helper(self, verb, *args, timeout=120):
        cmd = "sh ~/%s/cm-remote.sh %s" % (HELPER_DIR, " ".join(shlex.quote(a) for a in (self.root, verb, *args)))
        p = self.ssh.run(cmd, timeout=timeout)
        d = parse_helper(p.stdout)
        if d is None:
            raise HostError("helper", (p.stderr or p.stdout).strip()[-300:])
        return d

    def put(self, local, remote_abs):
        self.ssh.put(local, remote_abs)

    def get(self, remote_abs, local):
        self.ssh.get(remote_abs, local)

    def exec(self, cmd, timeout=30):
        p = self.ssh.run("sh -c " + shlex.quote(cmd), timeout=timeout)
        return p.returncode, p.stdout, p.stderr

    def install_helper(self):
        rc, _, err = self.exec(f"mkdir -p ~/{HELPER_DIR}")
        if rc != 0:
            raise HostError("remote", err)
        for f in HELPER_FILES["posix"]:
            self.ssh.put(REMOTE / f, f"{HELPER_DIR}/{f}")
        return True


class MacOS(SSHPosix):
    kind = "macos-tmux"


class WSL(SSHPosix):
    kind = "wsl"


class WindowsNative(Adapter):
    """Windows nativo via OpenSSH: ogni chiamata e' `powershell -EncodedCommand` (base64 UTF-16: nessun problema di
    virgolette qualunque sia la shell di sshd, cmd o PowerShell); l'aiutante e' cm-remote.ps1 in
    %USERPROFILE%\\.claude-master-remote; i file solo con scp."""
    kind = "windows-native"
    family = "windows"

    # 09/11/2026 (supervisor-talk-win-testo-lungo-09-11): la riga di CreateProcess tiene 32.767 caratteri; lo script in
    # -EncodedCommand (UTF-16LE in base64) ne occupa quasi tre per carattere, con cm-session.js incorporato (8.928) e il
    # testo di un talk sopra. Oltre CMDLINE_SCRIPT_MAX lo script va per stdin a un avviatore breve, che lo legge in UTF-8
    CMDLINE_MAX = 32767
    CMDLINE_SCRIPT_MAX = 30000
    STDIN_BOOT = ("[Console]::InputEncoding=New-Object Text.UTF8Encoding($false);"
                  "$cmScript=[Console]::In.ReadToEnd();& ([scriptblock]::Create($cmScript))")
    PS_PRE = "$ProgressPreference='SilentlyContinue';[Console]::OutputEncoding=New-Object Text.UTF8Encoding($false);"

    def __init__(self, name, host, cfg, first_contact=False):
        super().__init__(name, host, cfg)
        self.ssh = SSH((host.get("transport") or {}).get("ssh") or name, self.state_dir, self.timeout, first_contact)
        self.ssh.cmdline_max = self.CMDLINE_MAX

    @classmethod
    def encoded(cls, script):
        b = base64.b64encode((cls.PS_PRE + script).encode("utf-16-le")).decode()
        return f"powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -EncodedCommand {b}"

    def run_ps(self, script, timeout):
        """Lo script sulla riga di comando se ci sta, altrimenti per stdin (stessa uscita, stessi codici)."""
        cmd = self.encoded(script)
        if len(cmd) <= self.CMDLINE_SCRIPT_MAX:
            return self.ssh.run(cmd, timeout=timeout)
        return self.ssh.run(self.encoded(self.STDIN_BOOT), timeout=timeout, input=self.PS_PRE + script)

    @staticmethod
    def q(s):
        return "'" + str(s).replace("'", "''") + "'"

    def helper(self, verb, *args, timeout=120):
        script = "& (Join-Path $env:USERPROFILE %s) %s" % (self.q(HELPER_DIR + "\\cm-remote.ps1"),
                                                         " ".join(self.q(a) for a in (self.root, verb, *args)))
        p = self.run_ps(script, timeout)
        d = parse_helper(p.stdout)
        if d is None:
            raise HostError("helper", clixml_text(p.stderr)[-300:] or p.stdout.strip()[-300:])
        return d

    @staticmethod
    def scp_path(p):
        return str(p).replace("\\", "/")

    def put(self, local, remote_abs):
        self.ssh.put(local, self.scp_path(remote_abs))

    def get(self, remote_abs, local):
        self.ssh.get(self.scp_path(remote_abs), local)

    def exec(self, cmd, timeout=30):
        p = self.run_ps(cmd, timeout)
        return p.returncode, p.stdout, clixml_text(p.stderr)

    def install_helper(self):
        rc, _, err = self.exec(f"New-Item -ItemType Directory -Force -Path (Join-Path $env:USERPROFILE '{HELPER_DIR}') | Out-Null")
        if rc != 0:
            raise HostError("remote", err)
        for f in HELPER_FILES["windows"]:
            self.ssh.put(REMOTE / f, f"{HELPER_DIR}/{f}")
        return True


    # --- sessioni Claude (piano multi-PC 4.2, fase 2.1): chiamate da cm-rsession.py
    verbs = Adapter.verbs | {"launch_session"}
    # i byte della fotografia restano quelli di qui: con core.autocrlf input il commit «base» di la' normalizzava i
    # file CRLF in LF e le patch di ritorno non si applicavano piu' sulla base di qui (prova reale del 02/10, 00:45)
    SEED_GIT_CONFIG = {"core.autocrlf": "false"}

    def ps_json(self, script, timeout=120):
        """Esegue uno script e legge l'ULTIMA riga dello stdout come JSON (il resto e' rumore di git o di PowerShell)."""
        rc, out, err = self.exec(script, timeout=timeout)
        lines = [l for l in (out or "").splitlines() if l.strip().startswith("{")]
        try:
            d = json.loads(lines[-1]) if lines else None
        except ValueError:
            d = None
        if d is None:
            raise HostError("remote", (err or out or f"rc {rc}").strip()[-300:])
        if d.get("error"):
            raise HostError("remote", d["error"])
        return d

    def rpath(self, p):
        """Un percorso remoto per scp: %USERPROFILE%\\x diventa relativo alla home (scp parte da li')."""
        p = str(p)
        if p.upper().startswith("%USERPROFILE%"):
            p = p[len("%USERPROFILE%"):].lstrip("\\/")
        return p.replace("\\", "/")

    _PS_DIR = "$d = [Environment]::ExpandEnvironmentVariables(%s); $m = Join-Path $d '.cm-session.json';"

    def session_prepare(self, rdir, here=None):
        """{exists, marker, base, root, ahead, dirty, dirty_tracked, contains_here}: la cartella c'e'? e' nostra
        (.cm-session.json)? quanti commit oltre la base, quanti file non committati (04/11: un lancio con una HEAD diversa
        rifa' la copia solo se sono zero). 12/11 (supervisor-host-rilancio-avanti-12-11): quanti di quelli sono tracciati
        (i non tracciati, log e schermate, non sono lavoro da riportare) e se la HEAD di qui (`here`) e' un antenato di
        quella di la'."""
        h = self.q(here) if here and re.fullmatch(r"[0-9a-f]{7,40}", str(here)) else "''"
        return self.ps_json(self._PS_DIR % self.q(rdir) + r"""
$h = """ + h + r"""
$r = @{ exists = [bool](Test-Path $d); marker = $false }
if (Test-Path $m) {
  $j = Get-Content $m -Raw | ConvertFrom-Json
  $r.marker = $true; $r.base = $j.base; $r.root = $j.root
  $r.ahead = [int](git -C $d rev-list --count "$($j.root)..HEAD" 2>$null)
  $st = @(git -C $d status --porcelain 2>$null | Where-Object { $_.Trim() })
  $r.dirty = $st.Count
  $r.dirty_tracked = @($st | Where-Object { -not $_.StartsWith('??') }).Count
  $r.contains_here = $false
  if ($h) { git -C $d merge-base --is-ancestor $h HEAD 2>$null; $r.contains_here = ($LASTEXITCODE -eq 0) }
}
ConvertTo-Json -InputObject $r -Compress""")

    def session_rebase(self, rdir, sha):
        """12/11: la base della copia la' si riallinea alla HEAD di qui (base e root del segnaposto), copia del segnaposto
        accanto. → {ok} o {error}."""
        if not re.fullmatch(r"[0-9a-f]{7,40}", str(sha)):
            return {"error": "bad sha"}
        return self.ps_json(self._PS_DIR % self.q(rdir) + f"""
try {{
  Copy-Item -LiteralPath $m -Destination ($m + '.bak-' + (Get-Date -Format 'yyyyMMddHHmmss')) -ErrorAction Stop
  $j = Get-Content $m -Raw | ConvertFrom-Json
  $j.base = {self.q(sha)}; $j.root = {self.q(sha)}
  ($j | ConvertTo-Json -Compress) | Set-Content -LiteralPath $m -Encoding UTF8 -ErrorAction Stop
  ConvertTo-Json -Compress @{{ ok = $true }}
}} catch {{ ConvertTo-Json -Compress @{{ error = $_.Exception.Message }} }}""")

    def session_retire(self, rdir, stamp):
        """04/11 (supervisor-launch-win-base-04-11): la copia vecchia si mette da parte, mai cancellata: rinominata in
        <cartella>.old-<stamp>. → {ok, to} o {error}."""
        return self.ps_json(self._PS_DIR % self.q(rdir) + f"""
$to = (Split-Path -Leaf $d) + '.old-' + {self.q(stamp)}
try {{ Rename-Item -LiteralPath $d -NewName $to -ErrorAction Stop; ConvertTo-Json -Compress @{{ ok = $true; to = (Join-Path (Split-Path -Parent $d) $to) }} }}
catch {{ ConvertTo-Json -Compress @{{ error = $_.Exception.Message }} }}""")

    def session_seed(self, rdir, tar, sha, who):
        """La fotografia diventa un repository nuovo: estrazione, git init, commit «base», .cm-session.json (escluso)."""
        seed = self.rpath(rdir.rstrip("\\/") + ".cm-seed.tar")
        rc, _, err = self.exec(self._PS_DIR % self.q(rdir) + "New-Item -ItemType Directory -Force -Path (Split-Path -Parent $d) | Out-Null")
        if rc != 0:
            raise HostError("remote", err)
        self.put(tar, seed)
        name, email = who
        seedcfg = "\n".join(f"git -C $d config {k} {v}" for k, v in self.SEED_GIT_CONFIG.items())
        return self.ps_json(self._PS_DIR % self.q(rdir) + f"""
$t = [Environment]::ExpandEnvironmentVariables({self.q(rdir.rstrip(chr(92) + '/') + '.cm-seed.tar')})
if (-not (Test-Path $t)) {{ $t = Join-Path $env:USERPROFILE {self.q(seed)} }}
New-Item -ItemType Directory -Force -Path $d | Out-Null
tar -xf $t -C $d; if ($LASTEXITCODE) {{ ConvertTo-Json -Compress @{{ error = "tar rc $LASTEXITCODE" }}; exit 1 }}
Remove-Item -Force $t
git -C $d init -q
{seedcfg}
git -C $d config user.name {self.q(name or 'supervisor')}
git -C $d config user.email {self.q(email or 'supervisor@localhost')}
Add-Content -Path (Join-Path $d '.git\\info\\exclude') -Value '.cm-session.json'
git -C $d add -A
git -C $d commit -q -m {self.q('supervisor: base ' + sha + ' from the control machine')}
if ($LASTEXITCODE) {{ ConvertTo-Json -Compress @{{ error = "git commit rc $LASTEXITCODE" }}; exit 1 }}
$root = (git -C $d rev-parse HEAD).Trim()
$j = @{{ base = {self.q(sha)}; root = $root; created = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ') }}
[IO.File]::WriteAllText($m, (ConvertTo-Json -InputObject $j -Compress))
ConvertTo-Json -Compress @{{ ok = $true; root = $root }}""", timeout=600)

    # la fiducia nella cartella si scrive con node (c'e' su ogni host con Claude Code): PowerShell 5.1 riscrivendo
    # .claude.json ne cambierebbe la forma (profondita' 2 di default, array singoli); scrittura atomica con rename
    _TRUST_JS = (
        "const fs=require('fs'),p=require('path'),os=require('os');"
        "const c=process.argv[3]||'';const f=c&&c!=='.claude'?p.join(os.homedir(),c,'.claude.json'):p.join(os.homedir(),'.claude.json');"
        "const d=fs.existsSync(f)?JSON.parse(fs.readFileSync(f,'utf8')):{};"
        "const k=process.argv[2].replace(/\\\\/g,'/');d.projects=d.projects||{};"
        "d.projects[k]=Object.assign({},d.projects[k]||{},{hasTrustDialogAccepted:true});"
        "if(fs.existsSync(f)&&!fs.existsSync(f+'.cm-bak'))fs.copyFileSync(f,f+'.cm-bak');"
        "fs.mkdirSync(p.dirname(f),{recursive:true});const t=f+'.cm-tmp';fs.writeFileSync(t,JSON.stringify(d,null,2));fs.renameSync(t,f);"
        "console.log(JSON.stringify({ok:true,key:k}))")

    @staticmethod
    def config_name(config_dir):
        """06/11/2026 (supervisor-win-altro-account-06-11): la cartella base della config di un account (.claude,
        .claude-pixel), la stessa che ha qui; sull'host sta in %USERPROFILE%. None per un nome non sicuro."""
        c = str(config_dir or ".claude")
        return c if re.fullmatch(r"\.claude(-[A-Za-z0-9_]+)?", c) else None

    def session_trust(self, rdir, config_dir=".claude"):
        """La fiducia nella cartella, nel .claude.json dell'account: %USERPROFILE%\\.claude.json per .claude, dentro la
        sua cartella per un altro (con CLAUDE_CONFIG_DIR Claude Code lo legge da li')."""
        cn = self.config_name(config_dir)
        if not cn:
            raise HostError("remote", f"bad config dir {config_dir}")
        js = base64.b64encode(self._TRUST_JS.encode()).decode()
        return self.ps_json(self._PS_DIR % self.q(rdir) + f"""
$js = Join-Path $env:TEMP 'cm-trust.js'
[IO.File]::WriteAllText($js, [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{js}')))
node $js $d {self.q(cn)}""")

    def session_start(self, name, rdir, args, config_dir=".claude"):
        """Un'attivita' Interactive sull'utente collegato al desktop: la console visibile su quel desktop e' il terminale
        di Claude Code (come CCwincompat). Senza nessuno collegato non parte: lo si dice. 06/11: un account diverso da
        .claude parte con CLAUDE_CONFIG_DIR=%USERPROFILE%\\<config_dir> nel .cmd."""
        cn = self.config_name(config_dir)
        if not cn:
            raise HostError("remote", f"bad config dir {config_dir}")
        # dentro la stringa PowerShell fra virgolette doppie: le virgolette del set con l'apice inverso
        env_line = "" if cn == ".claude" else "set `\"CLAUDE_CONFIG_DIR=%USERPROFILE%\\" + cn + "`\"`r`n"
        # 24/11/2026 (supervisor-lancio-trascrizione-24-11): il .cmd toglie il segno di sessione figlia, come cm-launch.sh: con
        # CLAUDE_CODE_CHILD_SESSION ereditato Claude Code non salva la trascrizione. Dal 24/11 (supervisor-lancio-ambiente-24-11) tutte
        # le variabili figlie (CHILD_ENV): con CLAUDE_CODE_EFFORT_LEVEL ereditato la sessione non usa lo sforzo dei settings
        env_line = "".join("set `\"" + v + "=`\"`r`n" for v in CHILD_ENV) + env_line
        def cq(a):
            a = str(a)
            return '"' + a.replace('"', '""') + '"' if re.search(r'[\s&|<>^()"]', a) else a
        line = "claude " + " ".join(cq(a) for a in args)
        if not re.fullmatch(r"[A-Za-z0-9._-]+", name):
            raise HostError("remote", f"bad session name {name}")
        return self.ps_json(self._PS_DIR % self.q(rdir) + f"""
$u = (Get-CimInstance Win32_ComputerSystem).UserName
if (-not $u) {{ ConvertTo-Json -Compress @{{ error = 'nobody is signed in to the desktop: an interactive session cannot start' }}; exit 1 }}
$sd = Join-Path $env:USERPROFILE '{HELPER_DIR}\\sessions'
New-Item -ItemType Directory -Force -Path $sd | Out-Null
$cmdf = Join-Path $sd '{name}.cmd'
[IO.File]::WriteAllText($cmdf, "@echo off`r`ntitle {name}`r`n{env_line}cd /d `"$d`"`r`n" + {self.q(line)} + "`r`n")
$a = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument "/c `"$cmdf`"" -WorkingDirectory $d
$pr = New-ScheduledTaskPrincipal -UserId $u -LogonType Interactive -RunLevel Limited
$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'cm-session-{name}' -TaskPath '\\claude-master\\' -Action $a -Principal $pr -Settings $s -Force -ErrorAction Stop | Out-Null
Start-ScheduledTask -TaskPath '\\claude-master\\' -TaskName 'cm-session-{name}' -ErrorAction Stop
ConvertTo-Json -Compress @{{ ok = $true; user = $u; task = 'cm-session-{name}' }}""")

    def session_history(self, rdir, n=2000):
        """05/11/2026 (supervisor-host-fetch-base-05-11): {root, hashes}: la base del seme e gli ultimi n commit della
        storia di HEAD la', dal piu' nuovo; il fetch ci cerca il primo che c'e' anche qui."""
        d = self.ps_json(self._PS_DIR % self.q(rdir) + f"""
if (-not (Test-Path $m)) {{ ConvertTo-Json -Compress @{{ error = "no .cm-session.json in $d" }}; exit 1 }}
$j = Get-Content $m -Raw | ConvertFrom-Json
$h = @(git -C $d rev-list -n {int(n)} HEAD)
ConvertTo-Json -Compress @{{ root = $j.root; hashes = $h }}""", timeout=120)
        return {"root": d.get("root"), "hashes": [str(x) for x in d.get("hashes") or []]}

    def session_patches(self, rdir, local_mbox, base=None):
        """{count, dirty}: i commit oltre la base come serie di patch, scritti byte per byte (cmd /c: la pipe di
        PowerShell 5.1 ricodificherebbe il testo), poi copiati qui con scp. base: un commit della storia di HEAD la'
        (05/11: dopo un riallineamento a origin la base del seme non e' piu' nella storia); senza, quella del seme."""
        out_rel = f"{HELPER_DIR}/out/{hashlib.sha1(rdir.encode()).hexdigest()[:12]}.mbox"
        if base is not None and not re.fullmatch(r"[0-9a-f]{7,40}", str(base)):
            raise HostError("remote", f"bad base {base}")
        d = self.ps_json(self._PS_DIR % self.q(rdir) + f"""
if (-not (Test-Path $m)) {{ ConvertTo-Json -Compress @{{ error = "no .cm-session.json in $d" }}; exit 1 }}
$j = Get-Content $m -Raw | ConvertFrom-Json
$b = {self.q(base) if base else "$j.root"}
$n = [int](git -C $d rev-list --count "$b..HEAD")
$dirty = @(git -C $d status --porcelain | Where-Object {{ $_ }}).Count
if ($n -gt 0) {{
  $o = Join-Path $env:USERPROFILE {self.q(out_rel.replace('/', chr(92)))}
  New-Item -ItemType Directory -Force -Path (Split-Path -Parent $o) | Out-Null
  cmd /c "git -C `"$d`" format-patch --stdout $b..HEAD > `"$o`""
}}
ConvertTo-Json -Compress @{{ count = $n; dirty = $dirty }}""", timeout=300)
        if d.get("count"):
            self.get(out_rel, local_mbox)
        return d

    # --- talk, wait e close verso le sessioni di questo host (fase 2.2): tutto in node (cm-session.js), passato in
    # base64 a ogni chiamata come il testo: niente da installare, nessuna virgoletta persa fra PowerShell e node
    def node_session(self, *args, timeout=120):
        # 08/11/2026 (supervisor-wait-win-lettura-08-11): un file per versione, scritto solo se manca. Prima ogni chiamata
        # riscriveva lo stesso %TEMP%\\cm-session.js, anche mentre il poller del relay lo stava usando; ogni tanto una
        # lettura la' restava ferma fino al timeout (56-120 s) mentre i comandi brevi rispondevano in meno di 1 s
        # 16/11/2026: lo script viaggia dentro -EncodedCommand, dove ogni byte ne pesa quasi tre. cm-session.js e' passato da
        # 6,7 a 9,4 KB (supervisor-modello-win e supervisor-blocco-permanente) e un talk breve finiva su stdin invece che
        # sulla riga di comando (win-cmdline-verify WL1): le righe di solo commento restano qui. Il codice non cambia.
        src = (REMOTE / "cm-session.js").read_text(encoding="utf-8")
        raw = "\n".join(l for l in src.split("\n") if not l.lstrip().startswith("//")).encode("utf-8")
        js = base64.b64encode(raw).decode()
        fname = f"cm-session-{hashlib.sha1(raw).hexdigest()[:10]}.js"
        argv = " ".join(self.q(a) for a in args)
        return self.ps_json(f"""
$js = Join-Path $env:TEMP '{fname}'
if (-not (Test-Path -LiteralPath $js)) {{
  $tmp = $js + '.' + $PID
  [IO.File]::WriteAllText($tmp, [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{js}')))
  try {{ Move-Item -LiteralPath $tmp -Destination $js -ErrorAction Stop }} catch {{ Remove-Item -LiteralPath $tmp -ErrorAction SilentlyContinue }}
}}
node $js {argv}""", timeout=timeout)

    def session_post(self, name, text, from_name, from_addr):
        b64 = base64.b64encode(text.encode()).decode()
        return self.node_session("post", name, b64, from_name, from_addr or "uds:")

    def session_read(self, name, offset, last=False, timeout=120):
        return self.node_session("read", name, str(offset), *(["last"] if last else []), timeout=timeout)

    def session_tail(self, name, offset, max_bytes=2 * 1024 * 1024):
        """09/10: {sid, cwd, status, alive, size, offset, data} — i byte del transcript dall'offset, in base64."""
        return self.node_session("tail", name, str(int(offset)), str(int(max_bytes)), timeout=180)

    def night_list(self, prefix, dirs, since):
        """21/10 (pagina «Notte»: le sessioni di win mancavano): {transcripts, docs}, ognuno [{path, size, mtime}],
        dei file scritti da `since` (epoch). transcripts: i .jsonl di %USERPROFILE%\\.claude*\\projects (ogni account, 06/11) nelle cartelle
        che cominciano con `prefix` (la radice delle sessioni come la scrive Claude Code), niente se prefix e' vuoto;
        docs: i .md di docs\\notte e docs\\proposte delle cartelle `dirs`."""
        ds = ",".join(self.q(d) for d in dirs) or "$null"
        d = self.ps_json(f"""
$since = [DateTimeOffset]::FromUnixTimeSeconds({int(since)}).UtcDateTime
function row($f) {{ @{{ path = $f.FullName; size = $f.Length; mtime = [DateTimeOffset]::new($f.LastWriteTimeUtc).ToUnixTimeSeconds() }} }}
$t = @(); $d = @()
$pre = {self.q(prefix or "")}
if ($pre) {{
  Get-ChildItem -Path $env:USERPROFILE -Directory -Force -Filter '.claude*' -ErrorAction SilentlyContinue | ForEach-Object {{ Get-ChildItem (Join-Path $_.FullName 'projects') -Directory -ErrorAction SilentlyContinue }} | Where-Object {{ $_.Name -like ($pre + '*') }} | ForEach-Object {{
    Get-ChildItem $_.FullName -Filter *.jsonl -File | Where-Object {{ $_.LastWriteTimeUtc -ge $since }} | ForEach-Object {{ $t += (row $_) }} }}
}}
foreach ($x in @({ds})) {{ if ($x) {{ foreach ($s in 'notte','proposte') {{
  $p = Join-Path $x ('docs\\' + $s)
  if (Test-Path -LiteralPath $p) {{ Get-ChildItem -LiteralPath $p -Filter *.md -File | Where-Object {{ $_.LastWriteTimeUtc -ge $since }} | ForEach-Object {{ $d += (row $_) }} }} }} }} }}
ConvertTo-Json -Compress -Depth 4 @{{ transcripts = @($t); docs = @($d) }}""", timeout=120)
        # PowerShell 5 scrive un array di un elemento come l'elemento
        return {k: [x for x in (v if isinstance(v, list) else [v]) if isinstance(x, dict)] for k, v in
                (("transcripts", d.get("transcripts") or []), ("docs", d.get("docs") or []))}

    def file_size(self, path):
        """10/10 (dal telefono: un file di una sessione su win «missing or unreadable»): i byte di un file di la',
        -1 se non c'e' o non e' un file."""
        d = self.ps_json(f"""
$p = {self.q(path)}
if (Test-Path -LiteralPath $p -PathType Leaf) {{ ConvertTo-Json -Compress @{{ size = (Get-Item -LiteralPath $p).Length }} }}
else {{ ConvertTo-Json -Compress @{{ size = -1 }} }}""")
        return int(d.get("size", -1))

    def kept_file(self, path):
        """31/12 (supervisor-copia-file-chat-30-12): (la copia di la', i suoi byte) di un file mandato in chat che non c'e' piu', o
        (None, -1). La cartella e' quella di sempre di cm-chat-files.py."""
        ref = hashlib.sha1(str(path).encode()).hexdigest() + ".json"
        d = self.ps_json(f"""
$d = Join-Path $env:USERPROFILE '.local\\share\\cc-supervisor\\chat-files'
$r = Join-Path $d {self.q("refs" + chr(92) + ref)}
$b = $null
if (Test-Path -LiteralPath $r -PathType Leaf) {{ $b = Join-Path $d ('blobs\\' + (Get-Content -LiteralPath $r -Raw -Encoding UTF8 | ConvertFrom-Json).sha256) }}
if ($b -and (Test-Path -LiteralPath $b -PathType Leaf)) {{ ConvertTo-Json -Compress @{{ path = $b; size = (Get-Item -LiteralPath $b).Length }} }}
else {{ ConvertTo-Json -Compress @{{ size = -1 }} }}""")
        return d.get("path"), int(d.get("size", -1))

    def file_get(self, path, local):
        """10/10: un file di la' (percorso assoluto, D:\\… o D:/…) copiato qui con scp."""
        self.ssh.get("/" + str(path).replace("\\", "/").lstrip("/"), local)

    def file_put(self, local, path):
        """10/10 (dal telefono: un allegato per una sessione su win): un file di qui scritto la' (percorso assoluto),
        creando la cartella."""
        parent = re.split(r"[\\/](?=[^\\/]*$)", str(path))[0]
        rc, _, err = self.exec(f"New-Item -ItemType Directory -Force -Path {self.q(parent)} | Out-Null")
        if rc != 0:
            raise HostError("remote", err.strip()[-200:] or f"mkdir {parent}")
        self.ssh.put(local, "/" + str(path).replace("\\", "/").lstrip("/"))

    def session_console(self, name, keys=None, timeout=90):
        """09/10: lo schermo della console della sessione (e prima i tasti, se ci sono), via cm-console.ps1 lanciato
        come attivita' Interactive nella sessione del desktop: da sshd AttachConsole non ci arriva. Tasti: «Up»,
        «Down», «Enter», «Esc», «text:…», «wait:ms». → {pid, screen}."""
        if not re.fullmatch(r"[A-Za-z0-9._-]+", name):
            raise HostError("remote", f"bad session name {name}")
        ps = base64.b64encode((REMOTE / "cm-console.ps1").read_bytes()).decode()
        kb = base64.b64encode(json.dumps(list(keys or [])).encode()).decode()
        tag = uuid.uuid4().hex[:10]
        d = self.ps_json(f"""
$R = Join-Path $env:USERPROFILE '{HELPER_DIR}'
New-Item -ItemType Directory -Force -Path (Join-Path $R 'out') | Out-Null
$ps = Join-Path $R 'cm-console.ps1'
[IO.File]::WriteAllText($ps, [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{ps}')))
$o = Join-Path $R 'out\console-{tag}.json'
$u = (Get-CimInstance Win32_ComputerSystem).UserName
if (-not $u) {{ ConvertTo-Json -Compress @{{ error = 'nobody is signed in to the desktop: the console cannot be reached' }}; exit 1 }}
$a = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$ps`" -Name {name} -Out `"$o`" -KeysB64 {kb}"
$pr = New-ScheduledTaskPrincipal -UserId $u -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName 'cm-console-{tag}' -TaskPath '\claude-master\' -Action $a -Principal $pr -Force -ErrorAction Stop | Out-Null
Start-ScheduledTask -TaskPath '\claude-master\' -TaskName 'cm-console-{tag}' -ErrorAction Stop
for ($i = 0; $i -lt 240 -and -not (Test-Path $o); $i++) {{ Start-Sleep -Milliseconds 250 }}
Start-Sleep -Milliseconds 200
Unregister-ScheduledTask -TaskPath '\claude-master\' -TaskName 'cm-console-{tag}' -Confirm:$false -ErrorAction SilentlyContinue
if (Test-Path $o) {{ (Get-Content $o -Raw).Trim(); Remove-Item -Force $o }} else {{ ConvertTo-Json -Compress @{{ error = 'console: no answer in 60 s' }} }}""", timeout=timeout)
        return {"pid": d.get("pid"), "screen": base64.b64decode(d.get("screen_b64") or "").decode("utf-8", "replace")}

    # --- 06/11/2026 (supervisor-win-altro-account-06-11): il login e il profilo di un altro account su questo host
    def login_start(self, config_dir, email, wait_s=45):
        """Avvia cm-login.js come attivita' Interactive (da sshd un processo staccato muore con la connessione) e aspetta
        l'indirizzo da aprire. → {url} o {error}."""
        cn = self.config_name(config_dir)
        if not cn or not re.fullmatch(r"[^\s\"'&|<>^%]+@[^\s\"'&|<>^%]+", email or ""):
            raise HostError("remote", f"bad login args {config_dir} {email}")
        js = base64.b64encode((REMOTE / "cm-login.js").read_bytes()).decode()
        return self.ps_json(f"""
$R = Join-Path $env:USERPROFILE '{HELPER_DIR}'
$L = Join-Path $R 'login\\{cn}'
New-Item -ItemType Directory -Force -Path $L | Out-Null
Remove-Item -Force (Join-Path $L '*') -ErrorAction SilentlyContinue
$js = Join-Path $R 'cm-login.js'
[IO.File]::WriteAllText($js, [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{js}')))
$u = (Get-CimInstance Win32_ComputerSystem).UserName
if (-not $u) {{ ConvertTo-Json -Compress @{{ error = 'nobody is signed in to the desktop: the login cannot start' }}; exit 1 }}
$a = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -Command node `"$js`" serve `"$L`" {cn} {email}"
$pr = New-ScheduledTaskPrincipal -UserId $u -LogonType Interactive -RunLevel Limited
$st = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 20)
Register-ScheduledTask -TaskName 'cm-login-{cn}' -TaskPath '\\claude-master\\' -Action $a -Principal $pr -Settings $st -Force -ErrorAction Stop | Out-Null
Start-ScheduledTask -TaskPath '\\claude-master\\' -TaskName 'cm-login-{cn}' -ErrorAction Stop
$o = Join-Path $L 'out.txt'; $url = $null
for ($i = 0; $i -lt {int(wait_s) * 2} -and -not $url; $i++) {{
  Start-Sleep -Milliseconds 500
  if (Test-Path $o) {{ $m = [regex]::Match((Get-Content $o -Raw -Encoding UTF8), 'visit:\\s*(https://\\S+)'); if ($m.Success) {{ $url = $m.Groups[1].Value }} }}
}}
if ($url) {{ ConvertTo-Json -Compress @{{ url = $url }} }}
else {{ $t = ''; if (Test-Path $o) {{ $t = (Get-Content $o -Raw) }}; ConvertTo-Json -Compress @{{ error = "no sign-in address in {int(wait_s)} s: $t" }} }}""", timeout=wait_s + 60)

    def login_code(self, config_dir, code, wait_s=90):
        """Il codice della pagina di login a claude, che aspetta; poi l'esito. → {rc, status, out} o {error}."""
        cn = self.config_name(config_dir)
        if not cn or not re.fullmatch(r"[A-Za-z0-9#_.~-]{8,600}", code or ""):
            raise HostError("remote", "bad login code")
        return self.ps_json(f"""
$L = Join-Path $env:USERPROFILE '{HELPER_DIR}\\login\\{cn}'
if (-not (Test-Path (Join-Path $L 'out.txt'))) {{ ConvertTo-Json -Compress @{{ error = 'no login waiting: start it first' }}; exit 1 }}
$r = Join-Path $L 'result.json'
if (Test-Path $r) {{ ConvertTo-Json -Compress @{{ error = 'the login waiting there is over: start it again'; result = (Get-Content $r -Raw | ConvertFrom-Json) }}; exit 1 }}
[IO.File]::WriteAllText((Join-Path $L 'code.txt.tmp'), {self.q(code)}); Move-Item -Force (Join-Path $L 'code.txt.tmp') (Join-Path $L 'code.txt')
for ($i = 0; $i -lt {int(wait_s) * 2} -and -not (Test-Path $r); $i++) {{ Start-Sleep -Milliseconds 500 }}
$out = (Get-Content (Join-Path $L 'out.txt') -Raw -Encoding UTF8) -replace 'https://\\S+', '<url>'
Unregister-ScheduledTask -TaskPath '\\claude-master\\' -TaskName 'cm-login-{cn}' -Confirm:$false -ErrorAction SilentlyContinue
if (Test-Path $r) {{ $j = Get-Content $r -Raw | ConvertFrom-Json; ConvertTo-Json -Compress -Depth 4 @{{ rc = $j.rc; status = $j.status; out = $out }} }}
else {{ ConvertTo-Json -Compress @{{ error = "no answer from claude in {int(wait_s)} s"; out = $out }} }}""", timeout=wait_s + 60)

    def profile_make(self, config_dir, claude_md=None, marketplaces=(), plugins=()):
        """Il profilo di un account la': settings.json come quello di .claude la' (se non c'e' gia'), il CLAUDE.md
        globale dato, i marketplace di .claude la' piu' quelli dati (cartelle di qui, copiate: un marketplace privato
        non chiede credenziali git la'), e i plugin abilitati in .claude la' piu' quelli dati, installati con la CLI di
        Claude Code con CLAUDE_CONFIG_DIR. → {dir, steps: [{what, rc, out}]}."""
        cn = self.config_name(config_dir)
        if not cn or cn == ".claude":
            raise HostError("remote", f"bad profile dir {config_dir}")
        rc, _, err = self.exec(f"New-Item -ItemType Directory -Force -Path (Join-Path $env:USERPROFILE '{cn}\\supervisor-marketplaces') | Out-Null")
        if rc != 0:
            raise HostError("remote", err)
        if claude_md:
            self.put(claude_md, f"{cn}/CLAUDE.md")
        mk_names = []
        for d in marketplaces:
            d = Path(d)
            tar = Path(tempfile.mkdtemp(prefix="cm-mk-")) / "mk.tar"
            subprocess.run(["tar", "-cf", str(tar), "-C", str(d), "--exclude=.git", "."], check=True, capture_output=True)
            self.put(str(tar), f"{cn}/supervisor-marketplaces/{d.name}.tar")
            shutil.rmtree(tar.parent, ignore_errors=True)
            mk_names.append(d.name)
        if not all(re.fullmatch(r"[A-Za-z0-9._-]+", x) for x in mk_names) or not all(re.fullmatch(r"[A-Za-z0-9._-]+@[A-Za-z0-9._-]+", x) for x in plugins):
            raise HostError("remote", "bad marketplace or plugin name")
        mks = ",".join(self.q(x) for x in mk_names) or ""
        pls = ",".join(self.q(x) for x in plugins) or ""
        return self.ps_json(f"""
$C = Join-Path $env:USERPROFILE '{cn}'; $P = Join-Path $env:USERPROFILE '.claude'
$env:CLAUDE_CONFIG_DIR = $C; Remove-Item Env:CLAUDECODE -ErrorAction SilentlyContinue
$steps = New-Object System.Collections.ArrayList
$mk = @({mks})
function Step($what, [scriptblock]$b) {{ $o = (& $b 2>&1 | Out-String); [void]$steps.Add(@{{ what = $what; rc = $LASTEXITCODE; out = $o.Trim().Substring(0, [Math]::Min(400, $o.Trim().Length)) }}) }}
if (-not (Test-Path (Join-Path $C 'settings.json')) -and (Test-Path (Join-Path $P 'settings.json'))) {{
  Copy-Item (Join-Path $P 'settings.json') (Join-Path $C 'settings.json'); [void]$steps.Add(@{{ what = 'settings.json from .claude'; rc = 0; out = '' }}) }}
$en = @()
if (Test-Path (Join-Path $P 'settings.json')) {{ $s = Get-Content (Join-Path $P 'settings.json') -Raw | ConvertFrom-Json; if ($s.enabledPlugins) {{ $en = @($s.enabledPlugins.PSObject.Properties | Where-Object {{ $_.Value }} | ForEach-Object Name) }} }}
$want = @(@($en) + @({pls}) | Where-Object {{ $_ }})
$need = @($want | ForEach-Object {{ ($_ -split '@')[-1] }})
$km = @{{}}; $kf = Join-Path $P 'plugins\\known_marketplaces.json'
if (Test-Path $kf) {{ $km = Get-Content $kf -Raw | ConvertFrom-Json }}
# solo i marketplace dei plugin da installare (06/11: uno dichiarato altrove con un'altra sorgente si rifiuta)
foreach ($n in @($km.PSObject.Properties.Name | Where-Object {{ $need -contains $_ -and $mk -notcontains $_ }})) {{
  $src = $km.$n.source; $arg = $null
  if ($src.source -eq 'github') {{ $arg = $src.repo }} elseif ($src.source -eq 'directory') {{ $arg = $src.path }} elseif ($src.url) {{ $arg = $src.url }}
  if ($arg) {{ Step "marketplace $n" {{ claude plugin marketplace add $arg }} }}
}}
foreach ($n in $mk) {{
  $d = Join-Path $C "supervisor-marketplaces\\$n"; $t = "$d.tar"
  if (Test-Path $d) {{ Remove-Item -Recurse -Force $d }}
  New-Item -ItemType Directory -Force -Path $d | Out-Null; tar -xf $t -C $d; Remove-Item -Force $t
  Step "marketplace $n (copied)" {{ claude plugin marketplace add $d }}
}}
foreach ($x in $want) {{ Step "plugin $x" {{ claude plugin install $x }} }}
ConvertTo-Json -Compress -Depth 4 @{{ dir = $C; steps = @($steps) }}""", timeout=1800)

    def session_close(self, name, force=False):
        if not re.fullmatch(r"[A-Za-z0-9._-]+", name):
            raise HostError("remote", f"bad session name {name}")
        d = self.node_session("close", name, *(["force"] if force else []))
        self.exec(f"Unregister-ScheduledTask -TaskPath '\\claude-master\\' -TaskName 'cm-session-{name}' -Confirm:$false "
                  f"-ErrorAction SilentlyContinue; Remove-Item -Force (Join-Path $env:USERPROFILE '{HELPER_DIR}\\sessions\\{name}.cmd') "
                  f"-ErrorAction SilentlyContinue")
        return d

class Cloud(Adapter):
    """Le sessioni cloud di Claude Code: niente exec ne' sync (ogni lavoro li' consumerebbe token). Le sessioni
    arrivano nella v2 (2.5); qui l'adattatore esiste perche' lo scheduler lo scarti con la sua regola."""
    kind = "cloud"
    verbs = {"launch_session", "post", "status"}

    def helper(self, verb, *args, timeout=120):
        raise HostError("refused", f"cloud: {verb}")

    def status(self):
        return {"ok": True, "at": int(time.time()), "jobs": {}, "sessions": [], "quota": []}


def adapter_for(name, host, cfg, first_contact=False):
    """L'adattatore di un host dichiarato (o di `local`)."""
    if name == "local":
        a = LocalPosix(name, host or {}, cfg)
        if os.uname().sysname == "Darwin":
            a.kind = "macos-tmux"
        return a
    kind = (host or {}).get("kind") or ""
    tr = (host or {}).get("transport") or {}
    if kind == "cloud" or tr.get("cloud"):
        return Cloud(name, host, cfg)
    cls = {"windows-native": WindowsNative, "macos-tmux": MacOS, "wsl": WSL}.get(kind, SSHPosix)
    return cls(name, host, cfg, first_contact=first_contact)


def detect_kind(name, host, cfg, first_contact=False):
    """Il tipo di un host ssh quando l'utente non l'ha dato: `uname -s` risponde su POSIX; su Windows risponde la
    PowerShell (o cmd) di sshd con un errore, e `$PSVersionTable` si'. Nessuna scrittura."""
    tmp = SSHPosix(name, host, cfg, first_contact=first_contact)
    p = tmp.ssh.run("uname -s 2>/dev/null || echo WINDOWS", timeout=30)
    out = (p.stdout or "").strip()
    if out.startswith("Linux"):
        p2 = tmp.ssh.run("grep -qi microsoft /proc/version && echo wsl || echo linux", timeout=30)
        return "wsl" if "wsl" in p2.stdout else "linux-tmux"
    if out.startswith("Darwin"):
        return "macos-tmux"
    p3 = tmp.ssh.run(WindowsNative.encoded("Write-Output ('CMWIN ' + $PSVersionTable.PSVersion.Major)"), timeout=30)
    if "CMWIN" in p3.stdout:
        return "windows-native"
    raise HostError("remote", f"unknown kind: {out[:80]} {clixml_text(p3.stderr)[:120]}")
