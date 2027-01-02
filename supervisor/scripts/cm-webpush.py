#!/usr/bin/env python3
"""Web push (31/12/2026, supervisor-web-push-22-12, contract 1.196): the notifications of the web app with its page closed.

The browser subscribes with this PC's VAPID public key (`state.push.vapid`) and writes its subscription, encrypted with the
relay's key, in /push/<uid>. For each event that rings, the relay posts to the browser's push service (Google, Apple, Mozilla,
Microsoft) a message only that browser can read (RFC 8291, aes128gcm), signed with VAPID (RFC 8292).

- The private key is <relay.dir>/vapid.json, 0600: it never leaves this PC. Without it, or with a new one, every browser
  has to turn the notifications on again.
- A subscription the push service says is over (404, 410) is removed from /push.
- Only https and only the known push services: the address comes from a device.
- `cryptography` missing: no key in the state, and the app says that this relay does not send them.
"""
import base64
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SERVICES = ("fcm.googleapis.com", "push.services.mozilla.com", "push.apple.com", "notify.windows.com")
SUBJECT = "https://github.com/frsorrentino/supervisor"   # who to write to about these messages: the project, never a person
TTL_S = 3600   # a browser that is off for longer finds the state when it opens
JWT_S = 12 * 3600
RECORD = 4096
PLAIN_MAX = 3000   # a push service takes 4096 bytes in all
# as on the phone, a session that starts and an answer given do not ring. An item closed elsewhere neither (02/01/2027,
# supervisor-risolto-altrove-02-01): a browser must show something for each push, and «Resolved elsewhere» says nothing to the person
SILENT_KINDS = ("launched", "answered", "attention_closed")
CLOSED_S, CLOSED_MAX = 86400, 20   # 1.202: the closed items that the next push names
_JWT = {}   # (public key, audience) -> (token, expiry)


def b64u(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def unb64u(text):
    t = str(text).replace("+", "-").replace("/", "_").rstrip("=")
    return base64.urlsafe_b64decode(t + "=" * (-len(t) % 4))


def _crypto():
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec, utils
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    return hashes, serialization, ec, utils, AESGCM, HKDF


def _point(pub):
    _, ser, *_ = _crypto()
    return pub.public_bytes(ser.Encoding.X962, ser.PublicFormat.UncompressedPoint)


def key_file(directory):
    return Path(directory) / "vapid.json"


def private_key(directory):
    """The VAPID key of this PC, made the first time. None without `cryptography`, or with a file that cannot be read: it is not
    replaced, or every browser would lose its subscription without a word."""
    try:
        _, _, ec, *_ = _crypto()
    except ImportError:
        return None
    p = key_file(directory)
    if not p.exists():
        k = ec.generate_private_key(ec.SECP256R1())
        t = p.with_name(f"{p.name}.{os.getpid()}.tmp")
        fd = os.open(t, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps({"private": b64u(k.private_numbers().private_value.to_bytes(32, "big")), "at": int(time.time())}))
        try:
            os.link(t, p)   # two processes at the same time: the first one wins, both read the same key
        except FileExistsError:
            pass
        finally:
            os.unlink(t)
    try:
        return ec.derive_private_key(int.from_bytes(unb64u(json.loads(p.read_text())["private"]), "big"), ec.SECP256R1())
    except (OSError, ValueError, KeyError, TypeError):
        return None


def public(directory):
    """The public key in base64url (the 65 bytes of the point), for state.push.vapid; None if there is no key."""
    k = private_key(directory)
    return b64u(_point(k.public_key())) if k else None


def encrypt(plain, p256dh, auth, salt=None, key=None):
    """The body of the message (RFC 8291 over RFC 8188, one record). `salt` and `key` only from the test with the RFC's numbers."""
    hashes, _, ec, _, AESGCM, HKDF = _crypto()
    ua_raw = unb64u(p256dh)
    ua = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_raw)
    key, salt = key or ec.generate_private_key(ec.SECP256R1()), salt or secrets.token_bytes(16)
    mine = _point(key.public_key())
    hkdf = lambda n, s, info, ikm: HKDF(algorithm=hashes.SHA256(), length=n, salt=s, info=info).derive(ikm)  # noqa: E731
    ikm = hkdf(32, unb64u(auth), b"WebPush: info\0" + ua_raw + mine, key.exchange(ec.ECDH(), ua))
    cek, nonce = hkdf(16, salt, b"Content-Encoding: aes128gcm\0", ikm), hkdf(12, salt, b"Content-Encoding: nonce\0", ikm)
    return salt + RECORD.to_bytes(4, "big") + bytes([len(mine)]) + mine + AESGCM(cek).encrypt(nonce, plain + b"\x02", None)


def authorization(key, endpoint, now=None):
    """The VAPID header for that push service; the token is kept until an hour before it expires."""
    hashes, _, ec, utils, *_ = _crypto()
    now = int(now or time.time())
    u = urllib.parse.urlsplit(endpoint)
    pub, aud = b64u(_point(key.public_key())), f"{u.scheme}://{u.netloc}"
    tok, exp = _JWT.get((pub, aud), ("", 0))
    if exp - 3600 < now:
        exp = now + JWT_S
        head = ".".join(b64u(json.dumps(x, separators=(",", ":")).encode()) for x in ({"typ": "JWT", "alg": "ES256"}, {"aud": aud, "exp": exp, "sub": SUBJECT}))
        r, s = utils.decode_dss_signature(key.sign(head.encode(), ec.ECDSA(hashes.SHA256())))
        tok = f"{head}.{b64u(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
        _JWT[(pub, aud)] = (tok, exp)
    return f"vapid t={tok}, k={pub}"


def known(endpoint):
    try:
        u = urllib.parse.urlsplit(str(endpoint))
        host = (u.hostname or "").lower()
        return u.scheme == "https" and u.port in (None, 443) and not u.username and any(host == s or host.endswith("." + s) for s in SERVICES)
    except ValueError:
        return False


def wanted(ev, followed=()):
    """Does this event ring? The phone's rule: an outcome only of a followed session."""
    k = ev.get("kind")
    return k not in SILENT_KINDS and (k != "outcome" or ev.get("session") in followed)


def closed_items(events, still_open, now):
    """1.202: the items closed in the last CLOSED_S, newest first, one per ref, [{ref, wid?, at}]: the browser removes their
    notifications born before `at`. `still_open` {ref: since}: the ref of a turn is its session's name, so an item open now can
    have the ref of a closed one; `at` is then not after its beginning, and its notification stays."""
    out = {}
    for e in sorted((e for e in events if e.get("kind") == "attention_closed" and e.get("ref") and float(e.get("ts") or 0) >= now - CLOSED_S), key=lambda e: -float(e["ts"])):
        ref = str(e["ref"])
        if ref not in out:
            out[ref] = {"ref": ref, **({"wid": str(e["wid"])} if e.get("wid") else {}), "at": int(min(float(e["ts"]), float(still_open.get(ref) or e["ts"])))}
    return list(out.values())[:CLOSED_MAX]


def payload(ev, closed=()):
    """What the service worker shows: title and body already without secrets (`preview`), within PLAIN_MAX bytes; `closed` is
    what it removes (1.202), and gives way to the text: the oldest first."""
    pv = ev.get("preview") or {}
    out = {"kind": ev.get("kind"), "title": str(pv.get("title") or ev.get("title") or "")[:200], "body": str(pv.get("body") or ev.get("body") or "")[:600],
           "session": ev.get("session"), "key": ev.get("key")}
    out.update({k: "1" for k in ("quiet", "urgent") if ev.get(k)})
    out.update({k: str(ev[k]) for k in ("ref", "wid") if ev.get(k)})
    raw = lambda: json.dumps(out, ensure_ascii=False, separators=(",", ":")).encode()  # noqa: E731
    if closed:
        out["closed"] = list(closed)
    while len(raw()) > PLAIN_MAX and out.get("closed"):
        out["closed"].pop()
        if not out["closed"]:
            del out["closed"]
    while len(raw()) > PLAIN_MAX and out["body"]:
        out["body"] = out["body"][:len(out["body"]) * 3 // 4]
    return raw()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def post(endpoint, body, headers, context=None):
    """The HTTP status of the push service."""
    op = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=context))
    try:
        with op.open(urllib.request.Request(endpoint, data=body, method="POST", headers=headers), timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def send(directory, subs, events, followed=(), context=None, log=lambda t: None, closed=()):
    """The events that ring to every subscription {uid: {endpoint, p256dh, auth}}. → the uids whose subscription is over. The log
    never has the address: whoever knows it can write to that browser."""
    ring, key = [e for e in events if wanted(e, followed)], private_key(directory)
    gone = []
    if not ring or not key:
        return gone
    for uid, s in subs.items():
        if not isinstance(s, dict) or not known(s.get("endpoint")):
            log(f"web push {uid[:6]}: not a known push service, skipped")
            continue
        for e in ring:
            try:
                code = post(s["endpoint"], encrypt(payload(e, closed), s["p256dh"], s["auth"]), {
                    "Authorization": authorization(key, s["endpoint"]), "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream",
                    "TTL": str(TTL_S), "Urgency": "low" if e.get("quiet") else "high"}, context)
            except (OSError, ValueError, KeyError, TypeError) as ex:   # the network, or a broken subscription: the others go on
                log(f"web push {uid[:6]} FAILED: {type(ex).__name__}")
                break
            if code in (404, 410):
                gone.append(uid)
                break
            if code >= 300:
                log(f"web push {uid[:6]} FAILED: HTTP {code}")
    return gone
