#!/usr/bin/env python3
"""Le sessioni cadute tutte insieme a PC acceso (27/12/2026, supervisor-tmux-caduto-27-12).

Il 27/12 alle 04:08 un `tmux kill-server` partito da una prova ha chiuso le quattro sessioni del PC. Le ha trovate ferme la
persona alle 08:46: nessuno l'aveva detto, e `restore`, dopo la prima riaperta, non proponeva piu' le altre (il registro
tiene solo le vive, e la fotografia vista dopo l'avvio del PC vale come «chiusa a mano»).

  cm-crash.py note [--closed NOME]   da cm-registry.sh (hook, launch, cron): segna quale server tmux tiene le sessioni e
                                     quali sono. Se il server segnato non c'e' piu' e il PC non e' ripartito, scrive la caduta.
                                     Le sessioni (cm-sessions --json) arrivano in CM_SESSIONS_JSON
  cm-crash.py check                  da `guard run`, staccato: riapre le cadute (cm-restore.sh --crash) e lo dice

File in state_dir: tmux-alive.json {server: {pid, start}, boot, seen, sessions: {nome: {cartella, account, session_id, gone?}}};
tmux-crash.json {id, at, boot, sessions: [{nome, cartella, account, session_id, effort, busy}], done, told}; tmux-crash-last (l'ora
dell'ultima riapertura automatica). `restore` legge la caduta: finche' una sessione non torna viva, o non si chiude apposta, la propone.

Mai riaperture a catena: due cadute in meno di un'ora, la seconda si dice soltanto (la causa puo' essere la sessione riaperta).
"""
import fcntl
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cm = _load("cm-config")
PROC = _load("cm-proc")
CFG = cm.load(warn=False)
M = lambda k, **kw: cm.msg(CFG, k, **kw)  # noqa: E731
STATE = Path(cm.expand(CFG["state_dir"]))
ALIVE, CRASH, LAST = STATE / "tmux-alive.json", STATE / "tmux-crash.json", STATE / "tmux-crash-last"
CM_BIN = os.environ.get("CM_GUARD_CM") or str(HERE / "supervisor")
GONE_KEEP_S = 600      # una sessione sparita da sola resta segnata per poco: durante una caduta spariscono in secondi diversi
GONE_WITH_S = 30       # sparita al piu' da tanto quando il server e' stato visto l'ultima volta: e' caduta con lui
CRASH_KEEP_S = 86400
AGAIN_S = 3600
SETTLE_S = float(os.environ.get("CM_CRASH_SETTLE_S") or 45)   # un `restart` della sola sessione aperta spegne il server per qualche secondo


def read(p):
    try:
        d = json.loads(p.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def write(p, d):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"{p.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1))
    os.replace(tmp, p)


def tmux(*args):
    """tmux sul server delle sessioni: quello di chi non e' dentro tmux (TMUX di chi chiama puo' essere un altro server)."""
    extra = os.environ.get("CM_TMUX_ARGS", "").split()
    sock = str((CFG.get("tmux") or {}).get("socket") or "")
    env = {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE")}
    return subprocess.run(["tmux"] + (extra or (["-L", sock] if sock else [])) + list(args), capture_output=True, text=True, timeout=10, env=env)


def server():
    """({pid, start}, nomi) del server delle sessioni; (None, []) se non c'e'; OSError o TimeoutExpired se non si sa."""
    r = tmux("list-sessions", "-F", "#{pid} #{start_time} #{session_name}")
    rows = [x.split(" ", 2) for x in r.stdout.splitlines() if x.count(" ") >= 2] if r.returncode == 0 else []
    return ({"pid": int(rows[0][0]), "start": int(rows[0][1])}, [x[2] for x in rows]) if rows else (None, [])


def same_boot(d):
    """Il PC non e' ripartito da quando `d` e' stato scritto. Anche l'ora dell'avvio: in un container ripartito da solo il
    boot_id del kernel resta quello di prima."""
    boot = PROC.boot_time()
    return d.get("boot") == PROC.boot_id() and not (boot and float(d.get("seen") or d.get("at") or 0) < float(boot) - 5)


def ledger_facts(sids, since):
    """(l'ora dell'ultima fine, gli id fermati a meta' turno) dalla coda del diario: l'ultimo evento e' un prompt senza stop."""
    last, end = {}, 0
    try:
        with open(STATE / "ledger.jsonl", "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 8_000_000))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return 0, set()
    for ln in lines:
        if '"event"' not in ln:
            continue
        try:
            e = json.loads(ln)
            sid, ev = e.get("session_id"), e.get("event")
            if sid not in sids:
                continue
            if ev in ("prompt", "stop", "stop-failure"):
                last[sid] = ev
            elif ev == "end" and e.get("reason") not in ("clear", "resume"):
                t = time.mktime(time.strptime(str(e["ts"])[:19], "%Y-%m-%dT%H:%M:%S"))
                end = max(end, t if t >= since - 60 else 0)
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    return end, {s for s, ev in last.items() if ev == "prompt"}


def effort_of(core, name, e):
    """Lo sforzo che la sessione aveva: il profilo della cartella puo' dirne un altro (tema-plasma, 27/12)."""
    try:
        return core.session_runtime({"tmux": name, "name": name, "cwd": e["cartella"], "account": e["account"], "session_id": e["session_id"]}).get("effort") or ""
    except Exception:   # noqa: BLE001 — senza, si riapre con quello del profilo
        return ""


def fallen(alive, now):
    """La caduta dal ricordo del server: le sessioni che c'erano quando e' stato visto l'ultima volta."""
    seen = float(alive.get("seen") or 0)
    lost = {n: e for n, e in (alive.get("sessions") or {}).items() if not e.get("gone") or float(e["gone"]) >= seen - GONE_WITH_S}
    if not lost:
        return None
    end, busy = ledger_facts({e.get("session_id") for e in lost.values() if e.get("session_id")}, seen)
    core = _load("cm-core")
    return {"id": f"{int(now)}", "at": int(end or seen), "boot": alive.get("boot"), "done": False,
            "sessions": [{"nome": n, "cartella": e["cartella"], "account": e["account"], "session_id": e["session_id"],
                          "effort": effort_of(core, n, e), "busy": e["session_id"] in busy} for n, e in lost.items()]}


def drop(names):
    """Queste sessioni non sono piu' da riaprire: vive di nuovo, o chiuse apposta."""
    c = read(CRASH)
    if not c:
        return
    left = [s for s in c.get("sessions") or [] if s["nome"] not in names]
    if not left:
        CRASH.unlink(missing_ok=True)
    elif len(left) != len(c["sessions"]):
        write(CRASH, dict(c, sessions=left))


def note(rows, closed="", now=None):
    now = now or time.time()
    STATE.mkdir(parents=True, exist_ok=True)
    with open(STATE / "tmux-alive.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            srv, names = server()
        except (OSError, subprocess.TimeoutExpired, ValueError):
            return   # tmux non risponde: non e' una caduta
        alive = read(ALIVE)
        if closed and closed in (alive.get("sessions") or {}):
            del alive["sessions"][closed]
            write(ALIVE, alive)
        old = alive.get("server")
        if old and old != srv:
            up = PROC.alive(int(old["pid"])) and "tmux" in str(PROC.comm(int(old["pid"])) or "")
            if srv is None and up:
                return   # il processo c'e' ancora: sta uscendo, o non ha risposto
            if not up and same_boot(alive):
                c = fallen(alive, now)
                if c:
                    before = [s for s in read(CRASH).get("sessions") or [] if s["nome"] not in {x["nome"] for x in c["sessions"]}]
                    write(CRASH, dict(c, sessions=c["sessions"] + before))
            alive = {}
        if srv is None:
            ALIVE.unlink(missing_ok=True)
        else:
            kept = {}
            for n, e in (alive.get("sessions") or {}).items():
                e = {k: v for k, v in e.items() if k != "gone"} if n in names else dict(e, gone=e.get("gone") or now)
                if now - float(e.get("gone") or now) <= GONE_KEEP_S:
                    kept[n] = e
            for r in rows:
                if r.get("tmux") in names and r.get("cwd") and r["tmux"] != closed:
                    kept[r["tmux"]] = {"cartella": r["cwd"], "account": r.get("account") or "", "session_id": r.get("session_id") or ""}
            write(ALIVE, {"server": srv, "boot": PROC.boot_id(), "seen": now, "sessions": kept})
        drop({r.get("tmux") for r in rows if r.get("tmux") in names} | ({closed} if closed else set()))


def pending():
    """La caduta che `restore` deve ancora proporre, o {}."""
    c = read(CRASH)
    return c if c.get("sessions") and same_boot(c) and time.time() - float(c.get("at") or 0) <= CRASH_KEEP_S else {}


def live_rows():
    try:
        r = subprocess.run([sys.executable, str(HERE / "cm-sessions.py"), "--json", "--no-screen"], capture_output=True, text=True, timeout=120)
        return [x for x in json.loads(r.stdout or "[]") if x.get("tmux")]
    except (OSError, subprocess.SubprocessError, ValueError):
        return []


def stopping():
    """Il PC si sta spegnendo: le sessioni si chiudono e nessuno le deve riaprire."""
    try:
        return subprocess.run(["systemctl", "is-system-running"], capture_output=True, text=True, timeout=5).stdout.strip() == "stopping"
    except (OSError, subprocess.SubprocessError):
        return False


def tell(c, back, left, auto, guard):
    """Alla persona un evento `reminder` (il telefono mostra il titolo, quindi dice tutto lui); di notte senza suono se sono
    tornate tutte. Telegram di scorta solo se qualcuna manca. Alla master il resto, con talk."""
    hm = time.strftime("%H:%M", time.localtime(c["at"]))
    n = len(back) + len(left)
    title = (M("crash.title_ok", t=hm, n=n) if not left else M("crash.title_some", t=hm, ok=len(back), n=n, names=", ".join(left)) if auto
             else M("crash.title_again", t=hm, n=n))
    body = M("crash.body", back=", ".join(back) or "-", left=", ".join(left) or "-") + (" " + M("crash.how") if left else "")
    quiet = not left and guard.quiet_now(time.time())
    _load("cm-core").relay_event("reminder", title, body, ref=f"crash:{c['id']}", extra={"quiet": True} if quiet else None)
    if left:
        guard.notify(title + "\n" + body)
    guard.log("caduta di tmux: " + title)
    master = str((CFG.get("workspace") or {}).get("root_session_name") or "master")
    try:
        subprocess.run([CM_BIN, "talk", master, title + ". " + body + " " + M("crash.to_master"), "--no-wait",
                        "--inbox-cwd", cm.expand((CFG.get("workspace") or {}).get("root") or "~")], capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        pass


def check():
    STATE.mkdir(parents=True, exist_ok=True)
    with open(STATE / "tmux-crash.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return 0   # un giro di prima sta gia' riaprendo
        note(live_rows())
        c = read(CRASH)
        if not c:
            return 0
        if not same_boot(c) or time.time() - float(c.get("at") or 0) > CRASH_KEEP_S:
            CRASH.unlink(missing_ok=True)
            return 0
        if c.get("done") or stopping():
            return 0
        time.sleep(SETTLE_S)
        note(live_rows())
        c = read(CRASH)
        if not c or c.get("done") or stopping():
            return 0
        names = [s["nome"] for s in c["sessions"]]
        try:
            recent = time.time() - LAST.stat().st_mtime < AGAIN_S
        except OSError:
            recent = False
        auto = bool((CFG.get("restore") or {}).get("after_crash", True)) and not recent
        write(CRASH, dict(c, done=True))
        if auto:
            LAST.touch()
            os.utime(LAST)
            try:
                subprocess.run([str(HERE / "cm-restore.sh"), "--yes", "--crash"], capture_output=True, text=True, timeout=1800, stdin=subprocess.DEVNULL)
            except (OSError, subprocess.SubprocessError):
                pass
            note(live_rows())
        left = [s["nome"] for s in read(CRASH).get("sessions") or [] if s["nome"] in names]
        tell(c, [n for n in names if n not in left], left, auto, _load("cm-guard"))
    return 0


def main(argv):
    if argv[:1] == ["note"]:
        try:
            rows = [r for r in json.loads(os.environ.get("CM_SESSIONS_JSON") or "[]") if isinstance(r, dict)]
        except ValueError:
            rows = []
        note(rows, argv[2] if argv[1:2] == ["--closed"] and len(argv) > 2 else "")
        return 0
    if argv[:1] == ["check"]:
        return check()
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
