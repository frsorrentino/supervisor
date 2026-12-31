#!/usr/bin/env python3
"""Relay per gli ospiti (12/12/2026, supervisor-ospite-relay-12-12).

Design approvato dal maintainer il 12/12 alle 07:37 (accesso limitato con QR, §1-2, §6): da una cartella un invito di
10 minuti e un uso; chi lo scansiona ha chiave, canale e topic suoi, dove il relay scrive solo quella cartella e accetta
solo GUEST_OPS. La chiave del maintainer, /allowed e il suo topic non cambiano mai.

G-R1 impostazioni (nomi e valori) e confine della cartella (.., assoluto, link simbolico)
G-R2 invito: abbinamento col dispositivo finto, chiave dell'ospite consegnata cifrata, chiave del maintainer, /allowed e
     topic invariati; un secondo abbinamento sullo stesso invito non entra; un invito scaduto non abbina
G-R3 contesto dell'ospite: share/, file/, result/ sotto g/<gid>/ e la sua chiave; fuori dal contesto come prima
G-R4 stato filtrato: solo la sua cartella, nessuna chiave del maintainer, niente link; notifiche solo sue, sul suo topic
G-R5 operazioni vietate e uscite dalla cartella rifiutate senza eseguire niente
G-R6 launch dentro la cartella col profilo ristretto; con new_sessions false rifiutato
G-R7 revoca: canale cancellato, un comando gia' in coda non si esegue
G-R8 tetto con stop e avviso al maintainer; scadenza
G-R9 op del maintainer share_create/shares/share_set/share_revoke; stream di gcmd
"""
import base64
import hashlib
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

URL, CALLS, STORE = T.fake_rtdb()
tmp = Path(T.tmpdir())
home, state = tmp / "home", tmp / "state"
ws = home / "Desktop" / "workspaces"
folder = ws / "personali" / "pratiche"
pratica = folder / "accordo-01"
outside = ws / "personali" / "altro"
rdir = tmp / "relay"
for d in (home / ".claude", home / ".claude-ospiti" / "projects", state, pratica, outside, rdir):
    d.mkdir(parents=True)
(folder / "link-fuori").symlink_to(outside)
(outside / "segreto.txt").write_text("no")

from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
from cryptography.hazmat.primitives import serialization  # noqa: E402
pem = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
SA = tmp / "sa.json"
SA.write_text(json.dumps({"type": "service_account", "project_id": "fake-project", "private_key": pem,
                          "client_email": "relay@fake-project.iam.gserviceaccount.com", "token_uri": URL + "/token"}))
APP = {"api_key": "AIzaSyD-test-key", "project_id": "fake-project", "app_id": "1:123456789012:android:0a1b2c3d4e5f6a7b"}
cfg = tmp / "config.json"
cfg.write_text(json.dumps({
    "language": "it", "state_dir": str(state), "default_account": "personale",
    "workspace": {"root": str(ws)},
    "accounts": {"personale": {"config_dir": str(home / ".claude")},
                 "ospiti": {"config_dir": str(home / ".claude-ospiti"), "tmux_prefix": "osp-", "restricted": True,
                            "remote_control": False, "quota_of": "personale"}},
    "root": {"socket": str(tmp / "nessun-root.sock")},
    "relay": {"enabled": True, "firebase_url": URL, "service_account": str(SA), "token_url": URL + "/token", "fcm_url": URL,
              "dir": str(rdir), "host": "pc-test", "fcm_topic": "watch", "firebase_app": APP, "debounce_s": 1}}))
os.environ.update({"CC_SUPERVISOR_CONFIG": str(cfg), "HOME": str(home), "CM_HOME": str(home)})

import importlib.util as _ilu  # noqa: E402


def load(name):
    spec = _ilu.spec_from_file_location(name.replace("-", "_"), T.SCRIPTS / f"{name}.py")
    m = _ilu.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


C = load("cm-relay-crypto")
MAINT_KEY = C.new_key()
C.save_key(rdir, MAINT_KEY)
STORE["allowed"] = {"uid-maintainer": True}
RL = load("cm-relay")


def fp(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def put(path, obj):
    req = urllib.request.Request(f"{URL}/{path}.json", data=json.dumps(obj).encode(), method="PUT")
    urllib.request.urlopen(req, timeout=5).read()


def node(path):
    n = STORE
    for k in path.strip("/").split("/"):
        if not isinstance(n, dict) or k not in n:
            return None
        n = n[k]
    return n


def device_answer(qr, uid="uid-ospite", name="Telefono ospite"):
    """Il dispositivo finto: scambio X25519 vero sul nodo del QR; torna la chiave concordata."""
    priv, pub = C.pair_keys()
    k = C.shared_key(priv, qr["c"])
    put(f"pair/{qr['i']}/watch", {"watch_pub": pub, "uid": uid, "name": name, "check": C.check_code(k, qr["i"])})
    return k


# righe di sessioni finte (sessions --json) e registratori al posto della CLI
ROWS = [{"name": "accordo-01", "tmux": "accordo-01", "cwd": str(pratica), "account": "personale", "session_id": "S1"},
        {"name": "altro", "tmux": "altro", "cwd": str(outside), "account": "personale", "session_id": "S2"},
        {"name": "master", "tmux": "master", "cwd": str(ws), "account": "personale", "session_id": "S3"}]
RUN, TALK, EXEC = [], [], []
RL._json_cmd = lambda *a, **k: [dict(r) for r in ROWS] if a and a[0] == "sessions" else None
RL.run_cm = lambda *a, **k: (RUN.append(a), (0, "ok"))[1]
RL.relay_talk = lambda *a, **k: (TALK.append(a), (0, "ok"))[1]
_real_execute = RL.execute
RL.execute = lambda cmd: (EXEC.append(cmd), (True, "eseguito"))[1]
RL.push_async = lambda *a, **k: None

# ---------------------------------------------------------------- G-R1
_s, _e = RL.guest_settings(None, {})
bad = [RL.guest_settings(None, x)[1] for x in ({"quota_week": 0}, {"at_cap": "x"}, {"expires": "2026-13-01"},
                                               {"alerts": ["altro"]}, {"new_sessions": "si"}, {"boh": 1})]
T.check("G-R1 settings: defaults complete; zero cap, unknown at_cap, bad date, unknown alert, non-bool, unknown key → errors",
        _e is None and _s == RL.GUEST_SETTINGS_DEFAULT and all(bad), str((_s, bad)))
T.check("G-R1 under: .. and absolute outside and a link pointing outside → no; a subfolder → yes",
        not RL.under(folder, str(folder / ".." / "altro")) and not RL.under(folder, "/etc")
        and not RL.under(folder, str(folder / "link-fuori")) and not RL.under(folder, "link-fuori/segreto.txt")
        and RL.under(folder, str(pratica)) and RL.under(folder, "accordo-01"), "")

# ---------------------------------------------------------------- G-R2
maint_fp, allowed_before = fp(rdir / "key"), json.dumps(STORE.get("allowed"), sort_keys=True)
t0 = time.time()
ok, inv = RL.guest_invite(str(folder), "Ospite Uno", {"quota_week": 20, "at_cap": "stop"}, now=t0)
gid = inv["gid"] if ok else ""
qr = inv.get("qr") if ok else {}
T.check("G-R2 invite: QR of a guest (m guest, g gid, topic g-<gid>, not the maintainer's), 600 s, /pair node with mode guest",
        ok and qr["m"] == "guest" and qr["g"] == gid and qr["f"]["t"] == f"g-{gid}" and qr["f"]["t"] != "watch"
        and inv["expires_at"] - int(t0) == 600 and node(f"pair/{qr['i']}")["mode"] == "guest", str(inv)[:300])
k_pair = device_answer(qr)
r1 = RL.guest_invite_poll(gid)
okdoc = (node(f"pair/{qr['i']}") or {}).get("ok") or {}
try:
    guest_k = bytes.fromhex(C.decrypt(okdoc["key"], k_pair)["key"])
except Exception:   # noqa: BLE001
    guest_k = None
T.check("G-R2 pairing: paired, the guest's key in the confirmation decrypts to the key on disk, gid in the confirmation, g/<gid>/allowed has the device",
        r1 == "paired" and guest_k and guest_k == C.load_key(rdir / "guests" / gid) and okdoc.get("gid") == gid
        and node(f"g/{gid}/allowed") == {"uid-ospite": True}, f"{r1} {okdoc}")
T.check("G-R2 the maintainer's key, /allowed and devices untouched; the guest key differs from his",
        fp(rdir / "key") == maint_fp and json.dumps(STORE.get("allowed"), sort_keys=True) == allowed_before
        and guest_k != MAINT_KEY and not (rdir / "devices.json").exists(), "")
device_answer(qr, uid="uid-intruso")
r2 = RL.guest_invite_poll(gid)
T.check("G-R2 one use: a second answer on the same invite → none, no new device",
        r2 == "none" and node(f"g/{gid}/allowed") == {"uid-ospite": True}
        and set(RL.guest_by("gid", gid)["devices"]) == {"uid-ospite"}, str(r2))
ok3, inv3 = RL.guest_invite(str(folder), "Ospite Scaduto", now=time.time() - 700)
r3 = RL.guest_invite_poll(inv3["gid"])
T.check("G-R2 an invite past its 10 minutes → expired, node gone, no key",
        r3 == "expired" and node(f"pair/{inv3['qr']['i']}") is None and C.load_key(rdir / "guests" / inv3["gid"]) is None, str(r3))
RL.guest_revoke("Ospite Scaduto")
_ok_other, _ = RL.guest_invite(str(outside), "Ospite Uno")
T.check("G-R2 the same name on another folder is refused", _ok_other is False, "")

# ---------------------------------------------------------------- G-R3
with RL.guest_ctx(gid, guest_k):
    RL.put_encrypted("file/c1", {"mime": "text/plain", "data": "eA=="})
    k_in = RL.key()
RL.put_encrypted("file/c2", {"mime": "text/plain", "data": "eQ=="})
doc_g = node(f"g/{gid}/file/c1")
T.check("G-R3 inside the guest's context file/ goes under g/<gid>/ sealed with the guest's key (not the maintainer's); outside, file/ as before",
        doc_g and C.decrypt(doc_g, guest_k)["data"] == "eA==" and k_in == guest_k and node("file/c1") is None
        and node("file/c2") and C.decrypt(node("file/c2"), MAINT_KEY)["data"] == "eQ==", str(doc_g)[:80])
try:
    C.decrypt(doc_g, MAINT_KEY)
    maint_reads = True
except ValueError:
    maint_reads = False
T.check("G-R3 the maintainer's key does not open the guest's file", not maint_reads, "")

# ---------------------------------------------------------------- G-R4
FULL = {"v": 1, "ts": int(time.time()), "host": "pc-test", "published_at": round(time.time(), 3),
        "sessions": [{"name": "accordo-01", "account": "personale", "state": "idle", "link": "https://claude.ai/code/x",
                      "handoff": "h", "heads_up": "un altro cliente", "advice": "a", "next": "n", "project": "personali/pratiche/accordo-01",
                      "question": None, "outcome": None},
                     {"name": "altro", "account": "personale", "state": "idle", "project": "personali/altro", "question": None, "outcome": None},
                     {"name": "master", "account": "personale", "state": "idle", "project": "", "question": None, "outcome": None}],
        "projects": [{"path": str(pratica), "name": "accordo-01", "account": "personale", "last_used": 1},
                     {"path": str(outside), "name": "altro", "account": "personale", "last_used": 2}],
        "suggestions": [{"id": "s1", "kind": "heads_up", "session": "accordo-01", "text": "t"},
                        {"id": "s2", "kind": "heads_up", "session": "altro", "text": "t2"},
                        {"id": "s3", "kind": "master", "text": "t3"}],
        "attention": [{"kind": "question", "session": "accordo-01"}, {"kind": "card", "session": "altro"}],
        "quota": {"personale": {"w7": 10, "reset_w7": int(time.time()) + 86400}}, "devices": [{"uid": "u"}],
        "commitments": [1], "recap": {"x": 1}, "approvals": [], "share": {"max_bytes": 1}, "ops": ["approve"]}
share = RL.guest_by("gid", gid)
gst = RL.guest_state(share, FULL, ROWS)
T.check("G-R4 filtered state: only the folder's session and project, the heads-up of its session, no key of the maintainer, no link/handoff/heads_up",
        [s["name"] for s in gst["sessions"]] == ["accordo-01"] and [p["name"] for p in gst["projects"]] == ["pratiche", "accordo-01"]
        and [x["id"] for x in gst["suggestions"]] == ["s1"] and [x["session"] for x in gst["attention"]] == ["accordo-01"]
        and not ({"quota", "devices", "commitments", "recap", "approvals"} & set(gst))
        and not ({"link", "handoff", "heads_up", "advice", "next"} & set(gst["sessions"][0]))
        and gst["ops"] == list(RL.GUEST_OPS) and gst["guest"]["name"] == "Ospite Uno", json.dumps(gst)[:400])
FULL_M = json.loads(json.dumps(FULL))
RL.guest_mark(FULL_M, ROWS)
T.check("G-R4 the maintainer's state marks the sessions of a shared folder with the guest's name (sessions[].guest), only those; the guest's own state never carries it",
        [s.get("guest") for s in FULL_M["sessions"]] == ["Ospite Uno", None, None]
        and "guest" not in RL.guest_state(share, FULL_M, ROWS)["sessions"][0], str([s.get("guest") for s in FULL_M["sessions"]]))
FXD = Path(__file__).resolve().parent / "fixtures" / "relay"
# the fixture's sessions, suggestions and attention are real rows of the maintainer's fixtures passed through guest_state:
# the shapes the app reads (question with kind/options/tier, model, suggestions) are the relay's, not a hand copy.
# CM_WRITE_FIXTURE=1 rewrites them from here
SRC = json.loads((FXD / "state-1-question.json").read_text())
SRC["suggestions"] = [dict(x, session="ledger-api") for x in json.loads((FXD / "suggestion-heads-up.json").read_text())["suggestions"]][:1]
SRC_ROWS = [{"name": "ledger-api", "tmux": "ledger-api", "cwd": str(pratica)}] + [{"name": x["name"], "tmux": x["name"], "cwd": str(outside)} for x in SRC["sessions"][1:]]
gfx = RL.guest_state(share, SRC, SRC_ROWS)
if os.environ.get("CM_WRITE_FIXTURE") == "1":
    _fx = json.loads((FXD / "guest-sample.json").read_text())
    for k in ("sessions", "suggestions", "attention"):
        _fx["state"][k] = gfx[k]
    (FXD / "guest-sample.json").write_text(json.dumps(_fx, ensure_ascii=False, indent=1) + "\n")
FIX = json.loads((FXD / "guest-sample.json").read_text())
T.check("G-R4 the fixture's sessions, suggestions and attention are exactly what guest_state makes of the maintainer's fixtures (state-1-question, suggestion-heads-up)",
        all(FIX["state"][k] == gfx[k] for k in ("sessions", "suggestions", "attention")) and gfx["sessions"][0]["question"].get("options")
        and gfx["suggestions"] and gfx["attention"], json.dumps({k: gfx[k] for k in ("sessions",)}, ensure_ascii=False)[:300])
fs = FIX["state"]
T.check("G-R4 the fixture guest-sample.json has the shape the relay writes: same keys of the state and of guest, ops = GUEST_OPS, session keys among the allowed ones, qr with m guest and topic g-<gid>",
        set(fs) == set(gst) and set(fs["guest"]) == set(gst["guest"]) and set(fs["guest"]["usage"]) == set(gst["guest"]["usage"])
        and set(fs["guest"]["settings"]) == set(gst["guest"]["settings"]) and fs["ops"] == list(RL.GUEST_OPS)
        and set(fs["sessions"][0]) <= set(RL.GUEST_ROW_KEYS) and FIX["qr"]["m"] == "guest" and FIX["qr"]["f"]["t"] == "g-" + FIX["qr"]["g"]
        and set(FIX["confirm"]["ok"]) == set(okdoc)
        and all(len(x) == 22 for x in (FIX["qr"]["i"], FIX["qr"]["g"], qr["i"], gid)), str(set(fs) ^ set(gst)))

# ---------------------------------------------------------------- G-R10 supervisor-ospite-elenco-28-12
for n in ("accordo-02-bis", ".nascosta", "_archivio", "pozzo/dentro"):
    (folder / n).mkdir(parents=True)
(folder / "un-file.txt").write_text("x")
(folder / "link-dentro").symlink_to(folder / "pozzo")
(folder / "link-nascosta").symlink_to(folder / ".nascosta")
(folder / "link-madre").symlink_to(folder)
(folder / "link-rotto").symlink_to(tmp / "non-esiste")
slug = lambda p: re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(p))  # noqa: E731
for base, p, at in ((".claude", pratica, 1000), (".claude-ospiti", pratica, 2000), (".claude-ospiti", folder / "pozzo", 3000)):
    d = home / base / "projects" / slug(p)
    d.mkdir(parents=True, exist_ok=True)
    (d / "c.jsonl").write_text("{}")
    os.utime(d / "c.jsonl", (at, at))
g10 = RL.guest_state(share, FULL, ROWS)["projects"]
T.check("G-R10 supervisor-ospite-elenco-28-12: the guest's list has the shared folder and the ones right below it; never a hidden one, a file, a deeper one, a link that leads out, to a hidden one or back",
        [p["name"] for p in g10] == ["pratiche", "accordo-01", "accordo-02-bis", "link-dentro", "pozzo"] and all(set(p) == {"path", "name", "last_used"} for p in g10)
        and "altro" not in json.dumps(g10) and all(RL.under(folder, p["path"]) for p in g10), json.dumps(g10)[:600])
T.check("G-R10 last_used: the last conversation in any account (the guest's is in the restricted profile), null without one",
        {p["name"]: p["last_used"] for p in g10} == {"pratiche": None, "accordo-01": 2000, "accordo-02-bis": None, "link-dentro": 3000, "pozzo": 3000}, json.dumps(g10)[:600])
with RL.guest_ctx(gid, guest_k):
    op10 = RL.guest_execute(share, {"op": "projects"})
T.check("G-R10 the op `projects` gives the same list", op10[0] and json.loads(op10[1]) == g10, str(op10)[:400])
RL.guest_push_one(share, FULL, ROWS, force=True)
still = RL.guest_push_one(share, FULL, ROWS)
os.utime(home / ".claude-ospiti" / "projects" / slug(pratica) / "c.jsonl", (2500, 2500))
moved = RL.guest_push_one(share, FULL, ROWS)
RL.MEMO_ON = True
RL.guest_push_one(share, FULL, ROWS)
(folder / "nuova-pratica").mkdir()
new = RL.guest_push_one(share, FULL, ROWS)
RL.MEMO_ON = False
sent = C.decrypt(node(f"g/{gid}/state"), guest_k)["projects"]
T.check("G-R10 nothing is sent when nothing changes, nor for a date of use alone; a new folder leaves at the next push, with the dates of now",
        (still, moved, new) == (False, False, True) and [p["last_used"] for p in sent if p["name"] == "accordo-01"] == [2500] and "nuova-pratica" in [p["name"] for p in sent],
        str((still, moved, new)) + json.dumps(sent)[:400])
for n in range(70):
    (folder / f"tante-{n:02}").mkdir()
T.check("G-R10 more than the 60 of a favourite: all of them", len(RL.guest_projects(share)) == len(sent) + 70, str(len(RL.guest_projects(share))))
for n in range(70):
    (folder / f"tante-{n:02}").rmdir()
deep = dict(share, folder=str(pratica))
for base, q in ((".claude", pratica), (".claude-ospiti", pratica), (".claude-ospiti", folder / "pozzo")):
    T.rm(home / base / "projects" / slug(q))   # the tests below have conversations of their own
T.check("G-R10 a shared folder the inventory does not know, with nothing below: itself alone", [p["name"] for p in RL.guest_projects(deep)] == ["accordo-01"], str(RL.guest_projects(deep)))

RL.guest_push_one(share, FULL, ROWS, force=True)
fcm_before = len(CALLS["fcm"])
FULL2 = json.loads(json.dumps(FULL))
FULL2["sessions"][1]["question"] = {"id": "q-altro", "text": "domanda fuori"}
RL.guest_push_one(share, FULL2, ROWS)
fcm_out = CALLS["fcm"][fcm_before:]
FULL3 = json.loads(json.dumps(FULL2))
FULL3["sessions"][0]["question"] = {"id": "q-mia", "text": "domanda sua"}
RL.guest_push_one(share, FULL3, ROWS)
fcm_in = CALLS["fcm"][fcm_before + len(fcm_out):]


def fcm_msg(c):
    try:
        return json.loads(c)["message"] if isinstance(c, str) else c["message"]
    except Exception:   # noqa: BLE001
        return c.get("message", {}) if isinstance(c, dict) else {}


T.check("G-R4 notifications: a question in a session outside the folder sends nothing to the guest; one in its session rings its topic g-<gid> with only kind/session/ts/key",
        fcm_out == [] and len(fcm_in) == 1 and fcm_msg(fcm_in[0])["topic"] == f"g-{gid}"
        and fcm_msg(fcm_in[0])["data"]["session"] == "accordo-01"
        and set(fcm_msg(fcm_in[0])["data"]) == {"kind", "session", "ts", "key"}, str(fcm_out) + str(fcm_in))
st_doc = node(f"g/{gid}/state")
T.check("G-R4 g/<gid>/state opens with the guest's key and carries only its session",
        st_doc and [s["name"] for s in C.decrypt(st_doc, guest_k)["sessions"]] == ["accordo-01"], "")


# ---------------------------------------------------------------- G-R5
def gcmd(cmd, cid=None):
    cid = cid or f"c{time.time_ns()}"
    doc = C.encrypt(cmd, guest_k)
    put(f"gcmd/{gid}/{cid}", doc)
    RL.guest_handle(gid, cid, doc)
    res = node(f"g/{gid}/result/{cid}")
    return C.decrypt(res, guest_k) if res else None


RUN.clear(); TALK.clear(); EXEC.clear()
forbidden = ["approve", "approval_close", "talk", "task", "sys_kill", "sys_unit_stop", "open_url", "show_path", "night_add", "monitors",
             "monitor_refresh", "pair_add", "unpair", "share_create", "shares", "share_set", "share_revoke", "slash",
             "permission_mode", "model", "seguiti_azione", "attesa", "decision", "agenda_set", "max_sessions_set", "thumb", "fd_runs", "handoffs"]
res5 = {op: gcmd({"op": op, "session": "accordo-01", "arg": "x"}) for op in forbidden}
T.check("G-R5 every forbidden op (tasks, approvals, root, open_url, recurring, monitors, devices, shares, …) → ok false, nothing run",
        all(r and r["ok"] is False for r in res5.values()) and not RUN and not TALK and not EXEC,
        str({k: v for k, v in res5.items() if not v or v["ok"]}) + str(RUN + TALK + EXEC)[:200])
esc = [gcmd({"op": "launch", "arg": a}) for a in (str(folder / ".." / "altro"), "/etc", str(folder / "link-fuori"))]
esc += [gcmd({"op": "prompt", "session": "altro", "arg": "ciao"}), gcmd({"op": "prompt", "session": "master", "arg": "ciao"}),
        gcmd({"op": "file", "session": "accordo-01", "arg": str(outside / "segreto.txt")}),
        gcmd({"op": "project_new", "arg": "../fuori"}), gcmd({"op": "transcript", "arg": "50"}),
        gcmd({"op": "suggestion", "arg": "s2", "action": "accept"}), gcmd({"op": "suggestion", "arg": "s3", "action": "accept"})]
T.check("G-R5 out of the folder: launch with .., absolute, link; prompt to a session outside and to the master; file outside; project_new ..; a session-less transcript; a suggestion not its own → refused, nothing run",
        all(r and r["ok"] is False for r in esc) and not RUN and not TALK and not EXEC and not (ws / "personali" / "fuori").exists(),
        str([r and r.get("text") for r in esc]) + str(RUN + TALK + EXEC)[:200])
log_text = (rdir / "relay.log").read_text() if (rdir / "relay.log").exists() else ""
T.check("G-R5 the log names op and gid of the refusals, never the texts", f"guest {gid}: op approve rifiutata" in log_text and "segreto" not in log_text and "ciao" not in log_text,
        log_text[-300:])

# ---------------------------------------------------------------- G-R6
RUN.clear()
r6 = gcmd({"op": "launch", "arg": str(pratica)})
T.check("G-R6 launch in the folder → supervisor launch with the restricted account, never the maintainer's",
        r6 and r6["ok"] and RUN and RUN[0][:3] == ("launch", str(pratica), "--account") and RUN[0][3] == "ospiti", str(r6) + str(RUN))
RL.guest_set("Ospite Uno", {"new_sessions": False})
RUN.clear()
r6b = gcmd({"op": "launch", "arg": str(pratica)})
T.check("G-R6 with new_sessions false the launch is refused", r6b and r6b["ok"] is False and not RUN, str(r6b))
RL.guest_set("Ospite Uno", {"new_sessions": True})
RUN.clear()
r6n = gcmd({"op": "project_new", "text": "../evasa", "confirm": True})
r6m = gcmd({"op": "project_new", "text": "accordo-02"})
r6o = gcmd({"op": "project_new", "text": "accordo-02", "confirm": True})
T.check("G-R6 project_new: a name with .. refused; without confirm nothing created; with confirm the subfolder in the share and its session in the restricted profile",
        r6n["ok"] is False and r6m["ok"] is False and r6o["ok"] and (folder / "accordo-02").is_dir()
        and not (ws / "personali" / "evasa").exists() and RUN == [("launch", str(folder / "accordo-02"), "--account", "ospiti", "--no-window", "--force")],
        str((r6n, r6m, r6o, RUN)))
# a prompt to the full session of the maintainer swaps it to the restricted profile first
_swaps = []
RL.guest_swap = lambda share, cwd, conv: (_swaps.append((cwd, conv)), (True, "swapped", "osp-accordo-01"))[1]
TALK.clear()
r6c = gcmd({"op": "prompt", "session": "accordo-01", "arg": "scrivi la determina"})
T.check("G-R6 prompt to a full session of the maintainer → swap to restricted with its conversation, then the prompt to the restricted session with the guest's prefix",
        r6c and r6c["ok"] and _swaps == [(str(pratica), "S1")] and TALK and TALK[0][0] == "osp-accordo-01"
        and "Ospite Uno" in TALK[0][1] and "scrivi la determina" in TALK[0][1], str(r6c) + str(TALK))
RL.guest_swap = lambda share, cwd, conv: (False, "busy", "")
r6d = gcmd({"op": "prompt", "session": "accordo-01", "arg": "ancora"})
T.check("G-R6 the maintainer in the middle of a turn → refused with «ci sta lavorando», nothing sent",
        r6d and r6d["ok"] is False and "lavorando" in r6d["text"], str(r6d))

# ---------------------------------------------------------------- G-R8 (prima della revoca)
MU = load("cm-master-usage")
now = time.time()
reset = int(now) + 3 * 86400
start = reset - 7 * 86400
FULL_Q = dict(FULL, quota={"personale": {"w7": 50, "reset_w7": reset}})
RL.write_json(rdir / "last-state.json", {"full": FULL_Q})
usage = {"input_tokens": 100000, "output_tokens": 1000}
E = MU.eq_of(usage, "claude-haiku-5-5")
G = load("cm-guest")
tr = home / ".claude-ospiti" / "projects" / G.slug(str(pratica)) / "conv1.jsonl"
tr.parent.mkdir(parents=True)
tr.write_text(json.dumps({"type": "user", "cwd": str(pratica), "message": {"content": "ciao"}}) + "\n"
              + json.dumps({"type": "assistant", "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
                            "message": {"id": "m1", "model": "claude-haiku-5-5", "usage": usage}}) + "\n")
(state / "week-usage.json").write_text(json.dumps({"accounts": {"personale": {"start": start, "hours": {"0": {"sessioni": E}}}}}))
u8 = RL.guest_usage(RL.guest_by("gid", gid))
T.check("G-R8 usage: w7 50 × guest eq / (account eq + profile eq) = 25%, at the cap of 20%",
        u8["pct"] == 25.0 and u8["cap"] == 20 and u8["at_cap"] and u8["near"], str(u8))
TALK.clear()
fcm_b = len(CALLS["fcm"])
RL.guest_swap = lambda share, cwd, conv: (True, "swapped", "osp-accordo-01")
r8 = gcmd({"op": "prompt", "session": "accordo-01", "arg": "ancora"})
maint_alerts = [fcm_msg(c) for c in CALLS["fcm"][fcm_b:] if fcm_msg(c).get("topic") == "watch"]
T.check("G-R8 at the cap with stop: the prompt is refused with the cap text, nothing sent, the maintainer gets the alert on his topic",
        r8 and r8["ok"] is False and "tetto" in r8["text"] and not TALK and any(m["data"].get("kind") == "guest" for m in maint_alerts),
        str(r8) + str(maint_alerts))
RL.guest_set("Ospite Uno", {"at_cap": "avviso"})
r8b = gcmd({"op": "prompt", "session": "accordo-01", "arg": "ancora"})
T.check("G-R8 at the cap with avviso: the prompt goes", r8b and r8b["ok"], str(r8b))
yesterday = time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400))
RL.guest_set("Ospite Uno", {"expires": yesterday})
TALK.clear()
r8c = gcmd({"op": "prompt", "session": "accordo-01", "arg": "ancora"})
T.check("G-R8 past the expiry date every command is refused with the expiry text", r8c and r8c["ok"] is False and "scaduto" in r8c["text"] and not TALK, str(r8c))
RL.guest_set("Ospite Uno", {"expires": None})

# ---------------------------------------------------------------- G-R9
RL.execute = _real_execute
t9 = time.time()
r9 = RL.execute({"op": "share_create", "arg": str(outside), "text": "Ospite Due", "settings": {"past": False}})
inv9 = json.loads(r9[1])["invite"] if r9[0] else {}
T.check("G-R9 share_create from the maintainer's channel → {invite: {qr (m guest), expires_at in 10 minutes}}",
        r9[0] and inv9["qr"]["m"] == "guest" and 595 <= inv9["expires_at"] - t9 <= 601, str(r9)[:300])
lst = json.loads(RL.execute({"op": "shares"})[1])
one = next((x for x in lst if x["name"] == "Ospite Uno"), {})
T.check("G-R9 the fixture's shares result has the keys of guest_list", set(json.loads(FIX["share_ops"]["results"][1]["text"])[0]) == set(one), str(set(one)))
T.check("G-R9 shares: name, folder, device, settings; the new share with its invite open",
        one.get("folder") == str(folder) and [d["uid"] for d in one.get("devices", [])] == ["uid-ospite"]
        and any(x["name"] == "Ospite Due" and x["invite_open"] and x["settings"]["past"] is False for x in lst), str(lst)[:300])
r9s = RL.execute({"op": "share_set", "text": "Ospite Due", "settings": {"new_pratiche": False}})
T.check("G-R9 share_set changes a setting; a bad one is refused",
        r9s[0] and RL.guest_by("name", "Ospite Due")["settings"]["new_pratiche"] is False
        and RL.execute({"op": "share_set", "text": "Ospite Due", "settings": {"quota_week": 500}})[0] is False, str(r9s))
r9r = RL.execute({"op": "share_revoke", "text": "Ospite Due"})
T.check("G-R9 share_revoke removes the share and its invite", r9r[0] and RL.guest_by("name", "Ospite Due") is None
        and node(f"pair/{inv9['qr']['i']}") is None, str(r9r))
T.check("G-R9 share ops are offered in the maintainer's state", set(RL.SHARE_OPS) <= set(RL.offered_ops()), "")
with RL.guest_ctx(gid, guest_k):
    r9g = RL.share_op({"op": "share_create", "arg": str(folder), "text": "x"})
T.check("G-R9 a share op inside a guest's context is refused", r9g[0] is False, str(r9g))
ev = RL.guest_commands_from("put", json.dumps({"path": "/", "data": {gid: {"c1": {"v": 1}}, "g2": {"c2": {"v": 1}}}}))
ev2 = RL.guest_commands_from("put", json.dumps({"path": f"/{gid}/c3", "data": {"v": 1}}))
ev3 = RL.guest_commands_from("patch", json.dumps({"path": f"/{gid}", "data": {"c4": {"v": 1}}}))
ev4 = RL.guest_commands_from("put", json.dumps({"path": f"/{gid}/c3", "data": None}))
T.check("G-R9 gcmd stream: initial put, a put of one command, a patch; a deletion is no command",
        sorted(ev) == sorted([(gid, "c1", {"v": 1}), ("g2", "c2", {"v": 1})]) and ev2 == [(gid, "c3", {"v": 1})]
        and ev3 == [(gid, "c4", {"v": 1})] and ev4 == [], str((ev, ev2, ev3, ev4)))

# ---------------------------------------------------------------- G-R7
RL.execute = lambda cmd: (EXEC.append(cmd), (True, "eseguito"))[1]
queued = C.encrypt({"op": "transcript", "session": "accordo-01", "arg": "50"}, guest_k)
put(f"gcmd/{gid}/late", queued)
okr, _ = RL.guest_revoke("Ospite Uno")
EXEC.clear()
r7 = RL.guest_handle(gid, "late", queued)
T.check("G-R7 revoke: g/<gid> and gcmd/<gid> gone, key gone, registry without it; a command already queued is not run and writes nothing",
        okr and not node(f"g/{gid}") and not node(f"gcmd/{gid}") and not (rdir / "guests" / gid).exists()
        and RL.guest_by("gid", gid) is None and r7 is None and not EXEC,
        str((okr, node(f"g/{gid}"), node(f"gcmd/{gid}"), (rdir / "guests" / gid).exists(), RL.guest_by("gid", gid), r7, EXEC))[:400])
T.check("G-R7 after everything the maintainer's key and /allowed are still the same", fp(rdir / "key") == maint_fp
        and json.dumps(STORE.get("allowed"), sort_keys=True) == allowed_before, "")

T.finish()
