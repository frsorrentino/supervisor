#!/usr/bin/env python3
"""Meno byte da Firebase per chi lo chiede (28/12/2026, supervisor-firebase-sotto-10gb-27-12; contratto 1.195).

Misurato: 435 MB al giorno riletti dai dispositivi, 228 di file e 207 fra risposte, stato, chat ed eventi. Tutto additivo: chi
non dichiara niente riceve gli stessi documenti di prima. Bus finto in memoria: nessuna rete.

PB1 la busta compressa: {v, enc, z: 1} si riapre uguale e pesa meno; senza z la busta di sempre; un testo che non si riduce va
    com'e', senza z; il campione delle fixture si riapre con la sua chiave
PB2 una risposta: compressa solo se il comando porta z: 1
PB3 una push scrive anche /tail/~z/state: lo stesso stato, con l'etag di /state in chiaro; /state e' quello di sempre
PB4 la chat: /tail/~z/<id> con lo stesso corpo di /tail/<id>; una sessione finita li perde tutti e due
PB5 una PNG con webp: true: image/webp con gli stessi punti, `original` {mime, size}, a pezzi e in una busta sola; anche con la
    trasparenza, compresi i colori sotto i punti trasparenti
PB6 senza webp, e per cio' che non si converte (16 bit, animata, JPEG, piu' pesante in WebP): l'originale byte per byte
PB7 contratto 1.195 in details/relay.md
"""
import importlib.util
import json
import os
import sys
import time
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402
from PIL import Image  # noqa: E402

tmp = Path(T.tmpdir())
home = tmp / "home"
proj = home / "ws" / "personali" / "field"
proj.mkdir(parents=True)
(home / ".claude").mkdir(parents=True)
rd = tmp / "relay"
rd.mkdir()
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(tmp / "state"), "workspace": {"root": str(home / "ws"), "project_dirs": ["personali"]},
                           "accounts": {"p": {"config_dir": str(home / ".claude")}}, "default_account": "p",
                           "relay": {"enabled": True, "dir": str(rd), "firebase_url": "https://finto-default-rtdb.example"}}))
for v in ("TMUX", "TMUX_PANE", "CLAUDECODE"):
    os.environ.pop(v, None)
os.environ.update({"CC_SUPERVISOR_CONFIG": str(cfg), "HOME": str(home), "CM_HOME": str(home), "CM_RELAY_NO_PUSH": "1"})
sp = importlib.util.spec_from_file_location("cm_relay_peso", T.SCRIPTS / "cm-relay.py")
RL = importlib.util.module_from_spec(sp)
sp.loader.exec_module(RL)
C = RL.C
K = bytes(range(32))
C.save_key(str(rd), K)
DB = {}


def fake_rtdb(method, path, obj=None, query=None, timeout=20):
    parts = path.strip("/").split("/")
    node = DB
    for p in parts[:-1]:
        node = node.setdefault(p, {})
    if method == "PUT":
        node[parts[-1]] = obj
    elif method == "PATCH":
        at = node.setdefault(parts[-1], {})
        for x, y in obj.items():
            at.pop(x, None) if y is None else at.__setitem__(x, y)
    elif method == "DELETE":
        node.pop(parts[-1], None)
    elif method == "GET":
        return node.get(parts[-1])
    return None


RL.rtdb = fake_rtdb
RL.log = lambda *_a, **_k: None

# ------------------------------------------------------------------ PB1
doc = {"text": "La finestra è aperta, il bordo ambra trema. " * 200, "n": [1, 2, 3]}
small, plain = C.encrypt(doc, K, z=True), C.encrypt(doc, K)
T.check("PB1 a compressed envelope {v, enc, z: 1} opens to the same object and weighs under a third", small.get("z") == 1 and small["v"] == 1
        and C.decrypt(small, K) == doc and len(small["enc"]) < len(plain["enc"]) / 3, f"{len(small['enc'])} {len(plain['enc'])}")
T.check("PB1 without z the envelope is the one of always", set(plain) == {"v", "enc"} and C.decrypt(plain, K) == doc)
tiny = C.encrypt({"ok": True}, K, z=True)
T.check("PB1 a text that does not get smaller goes as it is, without z", set(tiny) == {"v", "enc"} and C.decrypt(tiny, K) == {"ok": True}, str(tiny))
fx = json.loads((T.ROOT / "tests/fixtures/relay/bus-compressed-sample.json").read_text(encoding="utf-8"))
T.check("PB1 the fixture opens with its key: result and state, compressed", all(fx[x]["doc"].get("z") == 1 and C.decrypt(fx[x]["doc"], bytes.fromhex(fx["key"])) == fx[x]["plain"]
        for x in ("result", "state")) and len(fx["state"]["doc"]["etag"]) == 16)

# ------------------------------------------------------------------ PB2
RL.run_cmd = lambda cmd, arrived=None: {"id": cmd["id"], "ok": True, "text": "voce " * 500}
RL.result_written = lambda cid: None
for cid, extra in (("c-old", {}), ("c-new", {"z": 1})):
    RL.handle_cmd(cid, C.encrypt(dict({"id": cid, "op": "transcript", "session": "field"}, **extra), K), [])
old, new = DB["result"]["c-old"], DB["result"]["c-new"]
T.check("PB2 a result is compressed only when the command carries z: 1; same content", set(old) == {"v", "enc"} and new.get("z") == 1
        and C.decrypt(old, K)["text"] == C.decrypt(new, K)["text"] and len(new["enc"]) < len(old["enc"]) / 3, f"{old.keys()} {new.keys()}")

# ------------------------------------------------------------------ PB4 (prima di PB3, che toglie push_tails)
tr = tmp / "S-A.jsonl"
tr.write_text("\n".join(json.dumps({"type": "assistant", "uuid": f"t{i}", "timestamp": "2026-12-28T10:00:00.000Z",
                                    "message": {"content": [{"type": "text", "text": f"voce {i}"}]}}) for i in range(40)) + "\n")
row = {"name": "atlas", "tmux": "atlas", "session_id": "S-A", "status": "idle"}
RL.core.transcript_of = lambda r: str(tr) if r else None
RL.push_tails([row], {"sessions": [{"name": "atlas", "id": "S-A", "state": "idle"}]}, time.time())
a, z = DB["tail"].get("S-A"), DB["tail"].get("~z", {}).get("S-A")
T.check("PB4 the chat is in /tail/<id> as before and compressed in /tail/~z/<id>, the same body", a and z and "z" not in a and z.get("z") == 1
        and C.decrypt(a, K) == C.decrypt(z, K) and len(C.decrypt(z, K)["entries"]) == 30, str(list(DB["tail"])))
RL.push_tails([], {"sessions": []}, time.time())
T.check("PB4 a session that is over loses both", "S-A" not in DB["tail"] and "S-A" not in DB["tail"]["~z"], str(DB["tail"].keys()))

# ------------------------------------------------------------------ PB3
STATE = {"v": 1, "sessions": [{"name": f"alfa-{i}", "state": "idle", "id": f"s{i}"} for i in range(20)]}
RL.collect_sources = lambda now: {"rows": [], "prefixes": (), "state_max_kb": 8}
RL.S.build_state = lambda src, now, fit=False: dict(json.loads(json.dumps(STATE)), ts=now)
RL.S.fit_state = lambda st, kb: st
RL.S.events_between = lambda old, new, now, seq, warn_pct=95: ([], seq)
for name in ("note_tail_paths", "push_tails", "attention_reminders", "unseen_notice", "fallback_clear", "prune_events", "prune_share", "prune_local"):
    setattr(RL, name, lambda *a, **k: None)
RL._push(False, time.time(), {})
sz = DB["tail"]["~z"].get("state") or {}
T.check("PB3 a push also writes /tail/~z/state: the same state, compressed, with the etag of /state in clear", sz.get("z") == 1 and C.decrypt(sz, K) == C.decrypt(DB["state"], K)
        and sz.get("etag") == RL.etag_of(DB["state"]["enc"]) == json.loads((rd / "last-state.json").read_text())["pub"]["etag"], str(sz)[:200])
T.check("PB3 /state is the one of always", set(DB["state"]) == {"v", "enc"})

# ------------------------------------------------------------------ PB5-PB6
listed = set()
RL._json_cmd = lambda *a, **k: [dict(row, name="field", tmux="field", cwd=str(proj))] if a and a[0] == "sessions" else None
RL.core.transcript_entries = lambda t, start=0, **k: [{"files": [{"path": p} for p in sorted(listed)]}]
N = [0]


def send(path, **kw):
    """(esito, in chiaro il meta o la busta, i byte) dell'op file, a pezzi o no."""
    N[0] += 1
    cid = f"f{N[0]}"
    listed.add(str(path))
    got = RL.file_open(dict({"id": cid, "op": "file", "session": "field", "arg": str(path)}, **kw), "field", "field", str(path))
    node = DB.get("file", {}).get(cid) or {}
    if "meta" in node:
        meta = C.decrypt(node["meta"], K)
        return got, meta, b"".join(C.decrypt_raw(node["parts"][str(i)], K) for i in range(meta["n"]))
    import base64
    one = C.decrypt(node, K) if node else {}
    return got, one, base64.b64decode(one.get("data") or "")


def same_points(a, b, mode):
    x, y = Image.open(BytesIO(a)).convert(mode), Image.open(BytesIO(b)).convert(mode)
    return x.size == y.size and x.tobytes() == y.tobytes()


base = Image.linear_gradient("L").resize((900, 700)).convert("RGB")
base.paste((255, 176, 0), (100, 100, 400, 130))
shot = proj / "shot.png"
base.save(shot, "PNG", compress_level=1)
for kw in ({"parts": True}, {}):
    got, m, b = send(shot, webp=True, **kw)
    T.check(f"PB5 webp: true {'in parts' if kw else 'in one envelope'}: image/webp, the same points, lighter, original {{mime, size}}", got[0] is True and m.get("mime") == "image/webp"
            and m.get("original") == {"mime": "image/png", "size": shot.stat().st_size} and len(b) < shot.stat().st_size and Image.open(BytesIO(b)).format == "WEBP"
            and same_points(shot.read_bytes(), b, "RGB") and "image/webp" in got[1], f"{got} {str(m)[:200]}")
alpha = Image.merge("RGBA", (*base.split(), Image.linear_gradient("L").resize((900, 700)).point(lambda v: 0 if v < 128 else v)))
glass = proj / "glass.png"
alpha.save(glass, "PNG", compress_level=1)
got, m, b = send(glass, webp=True, parts=True)
T.check("PB5 with transparency too, the colours under the transparent points included", m.get("mime") == "image/webp" and same_points(glass.read_bytes(), b, "RGBA"), f"{got} {m}")

got, m, b = send(shot, parts=True)
T.check("PB6 without webp: the PNG byte for byte, no original", m.get("mime") == "image/png" and b == shot.read_bytes() and "original" not in m, str(m))
deep = proj / "deep.png"
Image.frombytes("I;16", (300, 300), bytes(range(256)) * 703 + bytes(32)).save(deep, "PNG", compress_level=0)
anim = proj / "anim.png"
# di rumore: pesa piu' di WEBP_MIN con ogni Pillow (quello del WSL non passa compress_level ai fotogrammi)
noise = [Image.frombytes("RGB", (120, 120), os.urandom(120 * 120 * 3)) for _ in range(2)]
noise[0].save(anim, "PNG", save_all=True, append_images=noise[1:])
photo = proj / "photo.jpg"
base.save(photo, "JPEG", quality=95)
for name, p in (("16 bits", deep), ("animated", anim), ("a JPEG", photo)):
    got, m, b = send(p, webp=True, parts=True)
    T.check(f"PB6 {name} with webp: true: the original byte for byte", got[0] is True and b == p.read_bytes() and "original" not in m and p.stat().st_size > RL.WEBP_MIN, f"{got} {m}")
real = Image.Image.save
Image.Image.save = lambda self, fp, fmt=None, **k: fp.write(b"x" * 9_000_000) if fmt == "WEBP" else real(self, fp, fmt, **k)
got, m, b = send(shot, webp=True, parts=True)
Image.Image.save = real
T.check("PB6 when the WebP is heavier, the PNG goes", m.get("mime") == "image/png" and b == shot.read_bytes(), str(m))

# ------------------------------------------------------------------ PB7
T.check("PB7 contract 1.195 in details/relay.md", "Contract 1.195" in (T.ROOT / "details/relay.md").read_text(encoding="utf-8"))
T.rm(str(tmp))
T.finish()
