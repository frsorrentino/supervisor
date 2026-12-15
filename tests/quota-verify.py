#!/usr/bin/env python3
"""Verifica cm-quota.py su file quota finti (formato della statusline di fable-director).

Q1 file per account = quota-<sha256(config_dir)[:8]>.json nella cartella quota.source
Q2 percentuali e reset in tabella; eta' della lettura accanto
Q3 lettura vecchia (> 2 h) marcata; finestra settimanale scaduta dichiarata
Q4 account senza file → «mai visto» + nota; --json con i campi
Q5 (26/10/2026) settimana_punti: un campione per ora dal rinnovo, l'ultima lettura dell'ora sostituisce la prima, una
   lettura piu' vecchia non aggiunge niente, i campioni della settimana prima cadono, una finestra scaduta non campiona
Q6 settimana_origini: tutte le trascrizioni dell'account dal rinnovo, ogni turno alla sua voce (terminale e telefono →
   richieste; un'altra sessione e `claude -p` → sessioni; un'automazione in elenco, anche il recap lanciato con -p, e
   le compattazioni → automazioni; i risultati in sottofondo restano a chi li ha avviati), in punti con somma = pct;
   le righe prima del rinnovo non contano; completo True
Q7 la lettura si spezza: con un tempo esaurito completo False, la chiamata dopo finisce e da' lo stesso conto
Q8 (01/11/2026) il file si riscrive solo se il numero cambia: una risposta del modello a una sessione interattiva
   dell'account dice che il numero invariato e' ancora quello. L'eta' parte da li', anche dopo la chiusura della
   sessione e per le sessioni su un altro host; letta_alle resta l'ora del file e i campioni non si muovono. Non contano
   un turno senza risposta, un errore <synthetic>, `claude -p` (nessuna statusline) ne' una risposta oltre le 2 ore
"""
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = T.tmpdir()
home = Path(tmp) / "home"
src = Path(tmp) / "quota"
src.mkdir()
for d in (".claude", ".claude-pixel"):
    (home / d).mkdir(parents=True)
cfg = Path(tmp) / "config.json"
cfg.write_text(json.dumps({
    "language": "it",
    "accounts": {"personale": {"config_dir": str(home / ".claude")},
                 "professionale": {"config_dir": str(home / ".claude-pixel"), "tmux_prefix": "pix-"}},
    "quota": {"source": str(src)},
    "workspace": {"sessions_scope": "all"},   # 12/11: le sessioni finte stanno in /ws, fuori dalla root di default (~)
}))


def qfile(config_dir):
    return src / f"quota-{hashlib.sha256(str(config_dir).encode()).hexdigest()[:8]}.json"


now = time.time()
qfile(home / ".claude").write_text(json.dumps({"five_hour_used_pct": 12.4, "weekly_used_pct": 55.6, "weekly_resets_at": now + 86400}))
f2 = qfile(home / ".claude-pixel")
f2.write_text(json.dumps({"five_hour_used_pct": 90, "weekly_used_pct": 99, "weekly_resets_at": now - 3600}))
os.utime(f2, (now - 3 * 3600, now - 3 * 3600))


def run(*args):
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg)}
    return subprocess.run([sys.executable, str(T.SCRIPTS / "cm-quota.py")] + list(args), capture_output=True, text=True, env=env, timeout=30)


r = run()
T.check("Q1 both accounts listed", "personale" in r.stdout and "professionale" in r.stdout, r.stdout + r.stderr)
T.check("Q2 percentages rendered", "12%" in r.stdout and "56%" in r.stdout and "90%" in r.stdout, r.stdout)
T.check("Q2 age shown", "ora" in r.stdout, r.stdout)
T.check("Q3 old reading marked", "vecchia" in r.stdout, r.stdout)
T.check("Q3 expired weekly window declared", "professionale" in r.stdout and "ripartita" in r.stdout, r.stdout)
r = run("--json")
d = json.loads(r.stdout)
T.check("Q4 json fields", d["personale"]["stato"] == "ok" and d["personale"]["settimana_pct"] == 55.6 and d["professionale"]["vecchia"] is True
        and d["professionale"]["finestra_scaduta"] is True, r.stdout[:400])
f2.unlink()
r = run()
T.check("Q4 missing file → mai visto + note", "mai visto" in r.stdout and "statusline" in r.stdout, r.stdout)

# ------------------------------------------------------------------ Q5 i campioni della settimana
H = int(now // 3600) * 3600            # le ore contate dall'inizio della settimana cadono sulle ore intere
START = H - 3 * 86400
RESET = START + 7 * 86400
f1 = qfile(home / ".claude")
wk = home / ".local" / "state" / "cc-supervisor" / "quota-week.json"
wk.parent.mkdir(parents=True, exist_ok=True)
wk.write_text(json.dumps({"personale": {"reset": RESET - 7 * 86400, "points": [[START - 7200, 90.0], [START + 60, 1.0]]}}))


def reading(pct, at):
    f1.write_text(json.dumps({"five_hour_used_pct": 5, "weekly_used_pct": pct, "weekly_resets_at": RESET}))
    os.utime(f1, (at, at))
    return json.loads(run("--json", "--no-screen").stdout)["personale"]["settimana_punti"]


p1 = reading(40.0, H - 3600 + 600)
p2 = reading(41.26, H - 3600 + 1800)
p3 = reading(43.0, H + 300)
p4 = reading(39.0, H - 7200)
T.check("Q5 the previous week's sample drops, this week's stays; a second reading in the same hour replaces the first (rounded to one decimal)",
        p1 == [[START + 60, 1.0], [H - 3000, 40.0]] and p2 == [[START + 60, 1.0], [H - 1800, 41.3]], f"{p1} {p2}")
T.check("Q5 the next hour appends; an older reading adds nothing; the file keeps the reset",
        p3 == [[START + 60, 1.0], [H - 1800, 41.3], [H + 300, 43.0]] and p4 == p3 and json.loads(wk.read_text())["personale"]["reset"] == RESET, f"{p3} {p4}")
f2.write_text(json.dumps({"five_hour_used_pct": 90, "weekly_used_pct": 99, "weekly_resets_at": now - 3600}))
d = json.loads(run("--json", "--no-screen").stdout)
T.check("Q5 an expired weekly window takes no sample; settimana_punti [] and settimana_origini null",
        d["professionale"]["settimana_punti"] == [] and d["professionale"]["settimana_origini"] is None, json.dumps(d["professionale"])[:300])

# ------------------------------------------------------------------ Q6 da dove viene la settimana
def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def user(t, text, origin=None):
    d = {"type": "user", "timestamp": iso(t), "message": {"role": "user", "content": text}}
    if origin:
        d["turnOrigin"] = origin
    return json.dumps(d, ensure_ascii=False)


def peer(t, text):
    return user(t, f'<cross-session-message from="uds:/x.sock" from-name="master" from-mode="bypass">\n{text}\n</cross-session-message>', "peer")


def reply(t, mid, inp=100, out=10):
    return json.dumps({"type": "assistant", "timestamp": iso(t), "message": {"id": mid, "model": "claude-opus-5-5", "role": "assistant",
                       "usage": {"input_tokens": inp, "output_tokens": out}, "content": [{"type": "text", "text": "ok"}]}})


a = START + 3600
pa = home / ".claude" / "projects" / "-ws-a"
pb = home / ".claude" / "projects" / "-ws-b"
for d_ in (pa, pb, pa / "s1" / "subagents"):
    d_.mkdir(parents=True, exist_ok=True)
(pa / "s1.jsonl").write_text("\n".join([
    user(START - 600, "prima del rinnovo", "human"), reply(START - 500, "m0", inp=99999),   # non conta
    reply(START + 10, "m0b", inp=200, out=0),                    # dopo il rinnovo, ancora il turno di prima: richieste 200
    user(a, "fai la cosa", "human"), reply(a + 5, "m1"),         # richieste 150
    reply(a + 6, "m1"),                                           # lo stesso messaggio a pezzi: una volta
    user(a + 100, "Dall'utente via telefono. ciao"), reply(a + 105, "m2", inp=300),   # richieste 350
    user(a + 200, "<task-notification>finito</task-notification>", "task_notification"), reply(a + 205, "m3", inp=50, out=0),   # resta a richieste: 50
    peer(a + 300, "Giro dei suggerimenti delle 19"), reply(a + 305, "m4", inp=1000, out=0),   # automazioni 1000
    peer(a + 400, "fai il compito X"), reply(a + 405, "m5", inp=500, out=0),                  # sessioni 500
    json.dumps({"type": "system", "subtype": "compact_boundary", "timestamp": iso(a + 500), "compactMetadata": {"preTokens": 4000}}),   # 4000 * 0,05 = 200
    reply(a + 505, "m6", inp=70, out=0),                                                        # la prima dopo: automazioni 70
]) + "\n")
(pa / "s1" / "subagents" / "agent-1.jsonl").write_text(reply(a + 410, "s1", inp=30, out=0) + "\n")   # sul turno che l'ha avviato: sessioni 30
(pb / "s2.jsonl").write_text("\n".join([
    user(a + 600, "Per ogni progetto qui sotto hai i messaggi di fine turno di una sessione", "sdk"), reply(a + 605, "r1", inp=400, out=0),   # automazioni 400
    user(a + 700, "Apri la pagina e compila il form", "sdk"), reply(a + 705, "r2", inp=250, out=0),   # sessioni 250
]) + "\n")
f1.write_text(json.dumps({"five_hour_used_pct": 5, "weekly_used_pct": 30.0, "weekly_resets_at": RESET}))
os.utime(f1, (now, now))
(wk.parent / "week-usage.json").unlink()   # la lettura finita di Q5 (nessuna trascrizione) vale 5 minuti
o = json.loads(run("--json", "--no-screen").stdout)["personale"]["settimana_origini"]
EQ = {"richieste": 750, "automazioni": 1670, "sessioni": 780}
TOT = sum(EQ.values())
T.check("Q6 the week's eq by origin over every transcript of the account since the reset (requests, sessions, automations)",
        o and o["eq"] == EQ and o["completo"] is True, json.dumps(o))
T.check("Q6 the three in points of the weekly percentage, one decimal, summing to it",
        o and all(o[k] == round(30.0 * EQ[k] / TOT, 1) for k in EQ) and abs(sum(o[k] for k in EQ) - 30.0) <= 0.15, json.dumps(o))
# 15/12/2026 (contratto 1.178, home affectUI): per sessione, subagenti compresi (s1 = 2520 + il suo subagente 30)
SESS = {"s1": 2550, "s2": 650}
T.check("Q6 (1.178) sessioni_punti: each session's share of the weekly percentage, its subagents included, one decimal, same proportion as the three",
        o and o.get("sessioni_punti") == {k: round(30.0 * v / TOT, 1) for k, v in SESS.items()}, json.dumps(o))

# ------------------------------------------------------------------ Q7 la lettura a pezzi
spec = importlib.util.spec_from_file_location("mu", T.SCRIPTS / "cm-master-usage.py")
os.environ.update({"HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg)})
mu = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mu)
mu.week_path().unlink()
w1 = mu.week_origins({"personale": (str(home / ".claude"), RESET)}, budget=-1)
w2 = mu.week_origins({"personale": (str(home / ".claude"), RESET)})
T.check("Q7 out of time → completo False and nothing counted yet; the next call finishes with the same count",
        w1["personale"]["completo"] is False and w2["personale"]["completo"] is True
        and {k: w2["personale"][k] for k in EQ} == EQ, f"{w1} {w2}")
T.check("Q7 (1.178) per_sessione: the eq of each session since the reset, its subagents included; the sum is the three's",
        w2["personale"].get("per_sessione") == SESS and sum(SESS.values()) == TOT, f"{w2}")
_c = json.loads(mu.week_path().read_text())
_c["accounts"]["personale"].pop("sess", None)   # una cache scritta prima della 1.178: letta a meta' per sessione
mu.week_path().write_text(json.dumps(_c))
w3 = mu.week_origins({"personale": (str(home / ".claude"), RESET)})
T.check("Q7 (1.178) a cache from before per-session counting is read again from the start, not trusted",
        w3["personale"].get("per_sessione") == SESS and {k: w3["personale"][k] for k in EQ} == EQ, f"{w3}")

# ------------------------------------------------------------------ Q8 il numero invariato non e' vecchio
OLD = now - 3 * 3600
f2.write_text(json.dumps({"weekly_used_pct": 39.0, "weekly_resets_at": now + 86400}))
os.utime(f2, (OLD, OLD))
pix = home / ".claude-pixel"
(pix / "sessions").mkdir()
pdir = pix / "projects" / "-ws-q8"
pdir.mkdir(parents=True)
reg = pix / "sessions" / "4242.json"


def session(lines, kind="interactive"):
    reg.write_text(json.dumps({"pid": 4242, "sessionId": "q8", "cwd": "/ws/q8", "kind": kind}))
    (pdir / "q8.jsonl").write_text("\n".join(lines) + "\n")


def pix_reading():
    return json.loads(run("--json", "--no-screen").stdout)["professionale"]


synthetic = json.dumps({"type": "assistant", "timestamp": iso(now - 60), "message": {"id": "e1", "model": "<synthetic>", "role": "assistant",
                        "usage": {"input_tokens": 0, "output_tokens": 0}, "content": [{"type": "text", "text": "limit"}]}})
session([reply(now - 3 * 3600, "q0"), user(now - 60, "ci sei?", "human"), synthetic])
q = pix_reading()
T.check("Q8 a recent prompt and a synthetic error are not model replies: the reading stays old", q["vecchia"] is True, json.dumps(q)[:300])
session([reply(now - 60, "q1")], kind="sdk")
q = pix_reading()
T.check("Q8 `claude -p` draws no statusline: its reply says nothing about the number, the reading stays old", q["vecchia"] is True, json.dumps(q)[:300])
session([reply(OLD - 60, "q2")])
q = pix_reading()
T.check("Q8 no reply for over 2 hours: the reading stays old", q["vecchia"] is True and q["eta_secondi"] >= 3 * 3600 - 5, json.dumps(q)[:300])
session([reply(now - 600, "q3"), user(now - 60, "ci sei?", "human")])
pts = len(json.loads(wk.read_text()).get("professionale", {}).get("points") or [])
q = pix_reading()
T.check("Q8 unchanged reading: a file over 2 hours old with a recent model reply to a session of the account is not old",
        q["vecchia"] is False and 595 <= q["eta_secondi"] <= 630, json.dumps(q)[:300])
T.check("Q8 letta_alle stays the file's time and a reply adds no weekly sample",
        q["letta_alle"] == int(OLD) and len(q["settimana_punti"]) == pts and all(x[0] <= OLD + 1 for x in q["settimana_punti"]), json.dumps(q)[:400])
reg.unlink()
q = pix_reading()
T.check("Q8 the session closes: its last reply still counts", q["vecchia"] is False and 595 <= q["eta_secondi"] <= 630, json.dumps(q)[:300])

# su un altro host: la risposta arriva dalla copia del transcript, il numero piu' fresco resta quello scelto dal file
qh = hashlib.sha256("/rh/.claude".encode()).hexdigest()[:8]
snap = home / ".local" / "state" / "cc-supervisor" / "hosts" / "box.json"
snap.parent.mkdir(parents=True, exist_ok=True)
mirror = snap.parent / "transcripts" / "box" / "rq8.jsonl"
mirror.parent.mkdir(parents=True)
os.utime(f1, (OLD, OLD))
f1.write_text(json.dumps({"weekly_used_pct": 20.0, "weekly_resets_at": RESET}))
os.utime(f1, (OLD, OLD))


def box_status(file_mtime, kind="interactive"):
    snap.write_text(json.dumps({"name": "box", "read_at": now, "status": {
        "sessions": [{"alive": True, "config_dir": ".claude", "entry": {"name": "box-q8", "sessionId": "rq8", "kind": kind}}],
        "quota": [{"file": f"quota-{qh}.json", "mtime": file_mtime, "data": {"weekly_used_pct": 21.0, "weekly_resets_at": RESET}}]}}))
    d_ = json.loads(run_hosts().stdout)["personale"]
    return d_


cfg2 = Path(tmp) / "config2.json"
cfg2.write_text(json.dumps(dict(json.loads(cfg.read_text()), hosts={"box": {"kind": "linux-tmux", "transport": {"ssh": "box"}, "measured": {"home": "/rh"}}})))


def run_hosts():
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg2)}
    return subprocess.run([sys.executable, str(T.SCRIPTS / "cm-quota.py"), "--json", "--no-screen"], capture_output=True, text=True, env=env, timeout=30)


mirror.write_text(reply(now - 4 * 3600, "b0") + "\n")
q = box_status(now - 4 * 3600)
T.check("Q8 other host, no recent reply: the local number wins by its file time and stays old",
        q["provenienza"] == "local" and q["settimana_pct"] == 20.0 and q["vecchia"] is True, json.dumps(q)[:300])
mirror.write_text(reply(now - 300, "b1") + "\n")
q = box_status(now - 4 * 3600)
T.check("Q8 other host: a reply there keeps the unchanged reading fresh, but an older file there does not win the number",
        q["provenienza"] == "local" and q["settimana_pct"] == 20.0 and q["vecchia"] is False and 295 <= q["eta_secondi"] <= 330, json.dumps(q)[:300])
q = box_status(now - 2.5 * 3600)
T.check("Q8 other host: the fresher file wins the number with its own letta_alle; the age is still from the reply",
        q["provenienza"] == "box" and q["settimana_pct"] == 21.0 and q["letta_alle"] == int(now - 2.5 * 3600) and q["vecchia"] is False, json.dumps(q)[:300])

T.rm(tmp)
T.finish()
