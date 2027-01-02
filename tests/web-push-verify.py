#!/usr/bin/env python3
"""Gli avvisi della web app a pagina chiusa (31/12/2026, supervisor-web-push-22-12, contratto 1.196). Bus finto, nessuna rete.

WP1 la cifratura e' quella della RFC 8291: con i numeri del suo esempio esce lo stesso messaggio, byte per byte
WP2 la chiave: 0600, la stessa a ogni lettura e fra due processi insieme; un file rotto non si sostituisce
WP3 la firma VAPID (RFC 8292): si verifica con la chiave pubblica, dice il servizio giusto e il progetto, mai una persona
WP4 che cosa suona: un esito solo di una sessione seguita, mai «avviata» o «risposta data»; il testo e' quello senza segreti e
    sta nei limiti
WP5 una push del relay: ogni browser iscritto riceve gli eventi e li apre con la sua chiave; una iscrizione finita (404, 410) si
    toglie; un servizio sconosciuto, un dispositivo non accoppiato o una iscrizione illeggibile no, e gli altri si'
WP6 un evento fuori dal giro (un promemoria) con ref e wid («chiusa» non va ai browser: risolto-altrove-verify); «Scollega» toglie l'iscrizione
WP7 lo stato porta push.vapid solo con Firebase; il registro non ha mai l'indirizzo; le regole del database: ognuno la propria
WP8 contratto 1.196 in details/relay.md
"""
import base64
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402
from cryptography.hazmat.primitives import hashes  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec, utils  # noqa: E402
from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: E402
from cryptography.hazmat.primitives.kdf.hkdf import HKDF  # noqa: E402

tmp = Path(T.tmpdir())
home, rd = tmp / "home", tmp / "relay"
(home / ".claude").mkdir(parents=True)
rd.mkdir()
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(tmp / "state"), "workspace": {"root": str(home)}, "accounts": {"p": {"config_dir": str(home / ".claude")}},
                           "default_account": "p", "relay": {"enabled": True, "dir": str(rd), "firebase_url": "https://finto-default-rtdb.example"}}))
for v in ("TMUX", "TMUX_PANE", "CLAUDECODE"):
    os.environ.pop(v, None)
os.environ.update({"CC_SUPERVISOR_CONFIG": str(cfg), "HOME": str(home), "CM_HOME": str(home), "CM_RELAY_NO_PUSH": "1"})


def load(name):
    sp = importlib.util.spec_from_file_location(name.replace("-", "_") + "_wp", T.SCRIPTS / f"{name}.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


WP, RL = load("cm-webpush"), load("cm-relay")
b64u, un = WP.b64u, WP.unb64u


class Browser:
    """Un browser iscritto: la sua coppia di chiavi e come apre un messaggio."""

    def __init__(self, endpoint):
        self.k, self.auth, self.endpoint = ec.generate_private_key(ec.SECP256R1()), os.urandom(16), endpoint
        self.pub = WP._point(self.k.public_key())
        self.doc = {"endpoint": endpoint, "p256dh": b64u(self.pub), "auth": b64u(self.auth)}

    def open(self, body):
        salt, n = body[:16], body[20]
        srv, ct = body[21:21 + n], body[21 + n:]
        hk = lambda size, s, info, ikm: HKDF(algorithm=hashes.SHA256(), length=size, salt=s, info=info).derive(ikm)  # noqa: E731
        ikm = hk(32, self.auth, b"WebPush: info\0" + self.pub + srv, self.k.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), srv)))
        plain = AESGCM(hk(16, salt, b"Content-Encoding: aes128gcm\0", ikm)).decrypt(hk(12, salt, b"Content-Encoding: nonce\0", ikm), ct, None)
        assert plain[-1:] == b"\x02"
        return json.loads(plain[:-1])


# ------------------------------------------------------------------ WP1 (RFC 8291, appendice A)
as_priv = ec.derive_private_key(int.from_bytes(un("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"), ec.SECP256R1())
got = WP.encrypt(b"When I grow up, I want to be a watermelon", "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4", "BTBZMqHH6r4Tts7J_aSIgg",
                 salt=un("DGv6ra1nlYgDCS1FRnbzlw"), key=as_priv)
T.check("WP1 the example of RFC 8291 gives its message, byte for byte", b64u(got) == "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN", b64u(got))

# ------------------------------------------------------------------ WP2
d2 = tmp / "d2"
d2.mkdir()
code = f"import importlib.util as u;s=u.spec_from_file_location('w',{str(T.SCRIPTS / 'cm-webpush.py')!r});m=u.module_from_spec(s);s.loader.exec_module(m);print(m.public({str(d2)!r}))"
ps = [subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True) for _ in range(6)]
keys = {p.communicate(timeout=60)[0].strip() for p in ps}
pub2 = WP.public(d2)
T.check("WP2 six processes at the same time: one key, 65 bytes, in a 0600 file, nothing else left there", keys == {pub2} and len(un(pub2)) == 65 and un(pub2)[0] == 4
        and (d2 / "vapid.json").stat().st_mode & 0o777 == 0o600 and [p.name for p in d2.iterdir()] == ["vapid.json"], str((keys, list(d2.iterdir()))))
(d2 / "vapid.json").write_text("{broken")
T.check("WP2 a broken file: no key, and the file is not replaced", WP.public(d2) is None and (d2 / "vapid.json").read_text() == "{broken")

# ------------------------------------------------------------------ WP3
key = WP.private_key(rd)
hdr = WP.authorization(key, "https://web.push.apple.com/abc")
tok, k_ = re.fullmatch(r"vapid t=([\w.-]+), k=([\w-]+)", hdr).groups()
h, c, sig = tok.split(".")
claims, raw = json.loads(un(c)), un(sig)
try:
    key.public_key().verify(utils.encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")), f"{h}.{c}".encode(), ec.ECDSA(hashes.SHA256()))
    valid = len(raw) == 64
except Exception:   # noqa: BLE001
    valid = False
T.check("WP3 the VAPID signature is valid, for that push service, within 24 hours; the contact is the project", valid and k_ == WP.public(rd) and json.loads(un(h)) == {"typ": "JWT", "alg": "ES256"}
        and claims["aud"] == "https://web.push.apple.com" and 0 < claims["exp"] - time.time() <= 86400 and claims["sub"].startswith("https://github.com/") and "@" not in claims["sub"], str(claims))
T.check("WP3 the token is kept, and made again near its end", WP.authorization(key, "https://web.push.apple.com/z") == hdr != WP.authorization(key, "https://web.push.apple.com/z", time.time() + WP.JWT_S - 1800))

# ------------------------------------------------------------------ WP4
evs = [{"kind": k, "session": s} for k, s in (("question", "atlas"), ("outcome", "atlas"), ("outcome", "borea"), ("launched", "atlas"), ("answered", "atlas"), ("needs_you", None))]
T.check("WP4 what rings", [WP.wanted(e, {"borea"}) for e in evs] == [True, False, True, False, False, True])
p4 = json.loads(WP.payload({"kind": "question", "session": "atlas", "key": "k1", "title": "atlas", "body": "la chiave è segretissima", "preview": {"title": "atlas", "body": "la chiave è •••"}, "quiet": True, "urgent": False, "ref": "r1"}))
big = WP.payload({"kind": "question", "title": "è" * 900, "body": "€\"" * 4000, "key": "k"})
T.check("WP4 the text without secrets only; quiet, ref; a long one within the limit", p4 == {"kind": "question", "title": "atlas", "body": "la chiave è •••", "session": "atlas", "key": "k1", "quiet": "1", "ref": "r1"}
        and len(big) <= WP.PLAIN_MAX and json.loads(big)["body"], str(p4))
T.check("WP4 known push services only", [WP.known(x) for x in ("https://fcm.googleapis.com/fcm/send/a", "https://web.push.apple.com/a", "https://updates.push.services.mozilla.com/wpush/v2/a", "https://db5p.notify.windows.com/w/?token=a",
        "http://fcm.googleapis.com/a", "https://127.0.0.1/a", "https://fcm.googleapis.com.example/a", "https://evilfcm.googleapis.com.example/", "https://a@fcm.googleapis.com/", "https://fcm.googleapis.com:8443/a", "")] == [True] * 4 + [False] * 7)

# ------------------------------------------------------------------ WP5
K = bytes(range(32))
RL.C.save_key(str(rd), K)
DB, LOG, SENT = {}, [], []


def bus(method, path, obj=None, query=None, timeout=20):
    parts, node = path.strip("/").split("/"), DB
    for p in parts[:-1]:
        node = node.setdefault(p, {})
    if method == "PUT":
        node[parts[-1]] = obj
    elif method == "PATCH":
        node.setdefault(parts[-1], {}).update(obj)
    elif method == "DELETE":
        node.pop(parts[-1], None)
    return node.get(parts[-1]) if method == "GET" else None


RL.rtdb, RL.log, RL.fcm_send = bus, LOG.append, lambda *a, **k: True
RL.sa_project = lambda: "finto"
B = {"phoneWeb": Browser("https://fcm.googleapis.com/fcm/send/SEGRETO-1"), "ipad": Browser("https://web.push.apple.com/SEGRETO-2"), "old": Browser("https://web.push.apple.com/SEGRETO-3"),
     "older": Browser("https://updates.push.services.mozilla.com/SEGRETO-4"), "odd": Browser("https://10.0.0.7/SEGRETO-5"), "stranger": Browser("https://fcm.googleapis.com/fcm/send/SEGRETO-6")}
RL.write_json(RL.devices_path(), {u: {"name": u} for u in [*B, "torn", "bad"] if u != "stranger"})
DB["push"] = {u: RL.C.encrypt(b.doc, K) for u, b in B.items()}
DB["push"]["torn"] = {"v": 1, "enc": "AAAA"}
DB["push"]["bad"] = RL.C.encrypt({"endpoint": "https://fcm.googleapis.com/fcm/send/SEGRETO-7", "p256dh": "xx", "auth": "yy"}, K)
over = {B["old"].endpoint: 410, B["older"].endpoint: 404}


def post(endpoint, body, headers, context=None):
    SENT.append((endpoint, body, headers))
    return over.get(endpoint, 201)


RL.webpush_mod().post = post
who = lambda u: [B[u].open(b) for e, b, _ in SENT if e == B[u].endpoint]  # noqa: E731
OLD = {"v": 1, "sessions": [{"name": "atlas", "account": "p", "state": "busy", "id": "s1", "project": "atlas"}]}
NEW = json.loads(json.dumps(OLD))
NEW["sessions"][0].update(state="waiting", question={"id": "q1", "text": "Pubblico la pagina?", "options": []})
now, seen = time.time(), []
RL.collect_sources = lambda n: {"rows": [], "prefixes": (), "state_max_kb": 8}
RL.S.build_state = lambda src, n, fit=False: dict(json.loads(json.dumps(NEW if seen else OLD)), ts=n)
RL.S.fit_state = lambda st, kb: st
for name in ("note_tail_paths", "push_tails", "attention_reminders", "unseen_notice", "fallback_clear", "fallback_notice", "prune_events", "prune_share", "prune_local", "guest_push"):
    setattr(RL, name, lambda *a, **k: None)


def settle():
    for t in RL.threading.enumerate():
        if t.name == "web-push":
            t.join(30)


for i in range(2):
    m = {}
    RL._push(False, now + i, m)
    if m.get("post"):
        m["post"]()
    settle()
    seen.append(1)
got5 = {u: [x["kind"] for x in who(u)] for u in ("phoneWeb", "ipad", "stranger")}
T.check("WP5 every subscribed browser gets the question, and opens it with its own key", got5 == {"phoneWeb": ["question"], "ipad": ["question"], "stranger": []} and who("ipad")[0]["session"] == "atlas"
        and "Pubblico la pagina?" in who("ipad")[0]["body"] and who("ipad")[0]["key"] in DB["events"], f"{got5} {LOG}")
hd = SENT[0][2] if SENT else {}
T.check("WP5 with the headers the push services ask for", hd.get("Content-Encoding") == "aes128gcm" and hd.get("TTL") == "3600" and hd.get("Urgency") == "high" and hd.get("Authorization", "").startswith("vapid t="), str(hd)[:200])
T.check("WP5 the subscriptions that are over leave /push; the others stay; an unknown service receives nothing", set(DB["push"]) == set(B) - {"old", "older"} | {"torn", "bad"} and not who("odd"), str(list(DB["push"])))

# ------------------------------------------------------------------ WP6
SENT.clear()
RL.emit("attention_reminder", "atlas", "", ref="r9", session="atlas", extra={"wid": "w9", "quiet": True})
settle()
x6 = who("ipad")
T.check("WP6 an event outside the round arrives too, quiet, with ref and wid", len(x6) == 1 and {k: x6[0].get(k) for k in ("kind", "ref", "wid", "quiet")} == {"kind": "attention_reminder", "ref": "r9", "wid": "w9", "quiet": "1"}
        and all(h_["Urgency"] == "low" for _, _, h_ in SENT) and len(SENT) == 2, f"{x6} {len(SENT)}")
DB["allowed"] = {u: True for u in B}
RL.unpair("ipad")
T.check("WP6 «Unlink» removes the subscription too", "ipad" not in DB["push"] and "phoneWeb" in DB["push"] and "ipad" not in RL.webpush_subs(), str(list(DB["push"])))

# ------------------------------------------------------------------ WP7
S2 = load("cm-relay-state")
base = {"rows": [], "prefixes": (), "accounts": {}, "host": "x"}
st = [S2.build_state(dict(base, vapid=v), now) for v in (WP.public(rd), None)]
RL.R["firebase_url"] = ""
off = RL.webpush_key()
RL.R["firebase_url"] = "https://finto-default-rtdb.example"
T.check("WP7 the state has push.vapid, only with Firebase", st[0].get("push") == {"vapid": WP.public(rd)} and "push" not in st[1] and off is None and RL.webpush_key() == WP.public(rd), str(st[0].get("push")))
T.check("WP7 the log never has an address", LOG and not any("SEGRETO" in x for x in LOG), str(LOG))
rules = json.loads((T.ROOT / "supervisor/relay/database.rules.json").read_text())["rules"]
T.check("WP7 the database rules: each device writes its own subscription only, nobody reads them; the same in the setup", "auth.uid === $uid" in rules["push"]["$uid"][".write"] and ".read" not in json.dumps(rules["push"])
        and load("cm-relay-setup").RULES["rules"]["push"] == rules["push"], str(rules.get("push")))
doc = (T.ROOT / "details/relay.md").read_text(encoding="utf-8")
T.check("WP8 contract 1.196", "Contract 1.196" in doc and "/push/<uid>" in doc and "state.push.vapid" in doc)

T.rm(str(tmp))
T.finish()
