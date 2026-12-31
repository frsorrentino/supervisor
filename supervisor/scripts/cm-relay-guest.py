# Part of cm-relay.py: guests with restricted access to one folder (12/12/2026, supervisor-ospite-relay-12-12).
# Not a module of its own: cm-relay.py executes this file in its own namespace, after cm-relay-cmds.py, so the names here
# share globals with cm-relay.py (the tests patch them there).
#
# Design approved by the maintainer on 12/12 at 07:37 (restricted access with a QR code, §1-2, §6): from a folder the
# maintainer makes an invite (10 minutes, one use); whoever scans it gets a key, a channel and a notification topic of
# their own, where the relay writes only that folder and accepts only GUEST_OPS. The maintainer's key (<relay.dir>/key),
# /allowed, devices.json and relay.fcm_topic never change for a guest: a pairing that regenerated the key revoked every
# device of the maintainer, as on 07/12.
#
# On the bus:
#   g/<gid>/allowed/<uid>   true, written only by the relay
#   g/<gid>/state           the filtered state, sealed with the guest's key
#   g/<gid>/events/<key>    the guest's events
#   g/<gid>/result/<cid>    the results of the guest's commands
#   g/<gid>/share/<id>      attachments the guest sends (same envelope as /share)
#   g/<gid>/file/<id>       files the relay sends to the guest (same envelope as /file)
#   gcmd/<gid>/<cid>        the guest's commands, apart from g/ so the relay's SSE stream never sees its own writes
# The guest's commands run in a per-thread context (GUEST.ctx): key() gives the guest's key and rtdb() moves share/, file/
# and result/ under g/<gid>/, so report and file work unchanged.
#
# The registry is <state_dir>/shares.json, {"shares": [{name, folder, gid, created_at, last_used, settings, devices}]}: the
# same file cm-guest.shares() reads to decide which folders start in the restricted profile. Secrets stay in
# <relay.dir>/guests/<gid>/ (0700): key, invite.json (the X25519 private key of an open invite), last-state.json,
# usage.json. Logs carry op, gid and reason, never texts, file names or attachments.

GUEST = threading.local()
# what the guest mode of the app needs (design §2, §5): its sessions — open, resume, write with attachments, answer,
# close, read the chat and the documents —, the folders (projects, new pratica), its suggestions, past conversations
GUEST_OPS = ("prompt", "report", "answer", "elicit", "launch", "reopen", "close", "interrupt", "transcript", "last",
             "file", "projects", "project_new", "suggestion", "conversations", "works")
GUEST_SESSION_OPS = ("prompt", "report", "answer", "elicit", "close", "interrupt", "transcript", "last", "file", "works")
SHARE_OPS = ("share_create", "shares", "share_set", "share_revoke")   # only from the maintainer's devices
GUEST_INVITE_TTL_S = 600
GUEST_NEAR = 0.8   # the alert «close to the cap» at 80% of it
GUEST_PREFIXED = ("share/", "file/", "result/")
GUEST_SETTINGS_DEFAULT = {"quota_week": None, "at_cap": "avviso", "new_sessions": True, "new_pratiche": True,
                          "past": True, "expires": None, "alerts": ["apertura", "tetto"]}
GUEST_ALERTS = ("apertura", "tetto")
# the keys of a session row the guest sees: an allow-list, so a field added later for the maintainer never leaks (link
# claude.ai, handoff, advice, heads_up, changes, next carry the maintainer's context or other clients' names)
GUEST_ROW_KEYS = ("id", "name", "account", "project", "state", "since", "turn_started", "tool", "tool_note", "question",
                  "outcome", "model", "effort", "context", "icon", "color", "suggestion", "fallback", "works_rev")
GUEST_PROJECTS_MAX = 200   # subfolders in the guest's list, the most recent (the maintainer's favourites keep 60: his state is far bigger)
_GUEST_LOCK = threading.Lock()


class guest_ctx:
    """The context of one guest's command: key() and the share/file/result paths are the guest's."""

    def __init__(self, gid, k):
        self.gid, self.k = gid, k

    def __enter__(self):
        self.prev = getattr(GUEST, "ctx", None)
        GUEST.ctx = {"gid": self.gid, "key": self.k}
        return self

    def __exit__(self, *a):
        GUEST.ctx = self.prev
        return False


def guest_path(path):
    """`path` as the current context writes it: under g/<gid>/ for share/, file/, result/ of a guest."""
    ctx = getattr(GUEST, "ctx", None)
    p = str(path).strip("/")
    if ctx and any(p.startswith(x) or p == x[:-1] for x in GUEST_PREFIXED):
        return f"g/{ctx['gid']}/{p}"
    return p


def guest_key_now():
    ctx = getattr(GUEST, "ctx", None)
    return ctx["key"] if ctx else None


# ------------------------------------------------------------------ registry
def guest_state_dir():
    return Path(cm.expand(CFG.get("state_dir") or "~/.claude"))


def guest_registry_path():
    return guest_state_dir() / "shares.json"


def guest_dir(gid):
    return rdir() / "guests" / gid


def guest_registry():
    d = read_json(guest_registry_path(), {})
    items = d.get("shares") if isinstance(d, dict) else d
    return {"shares": [s for s in (items or []) if isinstance(s, dict) and s.get("name") and s.get("folder")]}


def guest_registry_write(reg):
    p = guest_registry_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    write_json(p, reg)


class guest_registry_lock:
    """One writer at a time on shares.json: the CLI, the daemon's invite poller and the ops from the phone."""

    def __enter__(self):
        guest_state_dir().mkdir(parents=True, exist_ok=True)
        self.f = open(guest_state_dir() / "shares.lock", "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        self.f.close()
        return False


def guest_by(field, value):
    return next((s for s in guest_registry()["shares"] if s.get(field) == value), None)


def guest_update(gid, **fields):
    with guest_registry_lock():
        reg = guest_registry()
        for s in reg["shares"]:
            if s.get("gid") == gid:
                s.update(fields)
        guest_registry_write(reg)


def under(root, path):
    """True if `path`, real (links resolved), is `root` or below it. A relative path counts from `root`."""
    if not root or not path:
        return False
    r = os.path.realpath(str(root))
    p = str(path)
    p = os.path.realpath(p if os.path.isabs(p) else os.path.join(r, p))
    return p == r or p.startswith(r.rstrip(os.sep) + os.sep)


def guest_settings(base, changes):
    """(settings, None) or (None, error text): `base` (or the defaults) with `changes` applied and checked."""
    out = dict(GUEST_SETTINGS_DEFAULT)
    out.update({k: v for k, v in (base or {}).items() if k in GUEST_SETTINGS_DEFAULT})
    for k, v in (changes or {}).items():
        if k not in GUEST_SETTINGS_DEFAULT:
            return None, M("share.bad_setting", key=k)
        if k == "quota_week":
            if v is not None and not (isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 100):
                return None, M("share.bad_value", key=k, value=v)
        elif k == "at_cap":
            if v not in ("avviso", "stop"):
                return None, M("share.bad_value", key=k, value=v)
        elif k in ("new_sessions", "new_pratiche", "past"):
            if not isinstance(v, bool):
                return None, M("share.bad_value", key=k, value=v)
        elif k == "expires":
            if v is not None:
                try:
                    dt.date.fromisoformat(str(v))
                except ValueError:
                    return None, M("share.bad_value", key=k, value=v)
        elif k == "alerts":
            if not isinstance(v, list) or any(a not in GUEST_ALERTS for a in v):
                return None, M("share.bad_value", key=k, value=v)
            v = [a for a in GUEST_ALERTS if a in v]
        out[k] = v
    return out, None


def guest_expired(share, now=None):
    exp = (share.get("settings") or {}).get("expires")
    if not exp:
        return False
    try:
        d = dt.date.fromisoformat(str(exp))
    except ValueError:
        return False
    end = time.mktime((d.year, d.month, d.day, 23, 59, 59, 0, 0, -1))
    return float(now or time.time()) > end


def guest_key(gid):
    return C.load_key(guest_dir(gid)) if gid else None


# ------------------------------------------------------------------ invites and pairing
def guest_topic(gid):
    return f"g-{gid}"


def _x25519_raw(priv):
    _, _, _, _, _, serialization = C._crypto()
    return priv.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())


def _x25519_load(raw):
    x25519 = C._crypto()[1]
    return x25519.X25519PrivateKey.from_private_bytes(raw)


def guest_invite(folder, name, settings=None, now=None):
    """(True, {"qr": doc, "expires_at": exp, "gid": gid}) or (False, text). Creates the share of `name` (or reuses it,
    same folder) and opens an invite: /pair/<id> {pc_pub, host, exp, mode: guest}, the private key in
    <relay.dir>/guests/<gid>/invite.json (0600). The folder must be a real folder under workspace.root."""
    now = float(now or time.time())
    name = " ".join(str(name or "").split())
    if not name or len(name) > 60:
        return False, M("share.bad_name")
    real = os.path.realpath(cm.expand(str(folder or "")))
    if not os.path.isdir(real) or not under(cm.expand(CFG["workspace"]["root"]), real):
        return False, M("share.bad_folder", folder=str(folder or "?"))
    app, why = firebase_app()
    if not app:
        return False, M("share.no_app", why=why)
    with guest_registry_lock():
        reg = guest_registry()
        cur = next((s for s in reg["shares"] if s["name"] == name), None)
        if cur and os.path.realpath(cur["folder"]) != real:
            return False, M("share.name_taken", name=name, folder=cur["folder"])
        st, err = guest_settings((cur or {}).get("settings"), settings or {})
        if err:
            return False, err
        if not cur:
            gid = base64.urlsafe_b64encode(os.urandom(16)).rstrip(b"=").decode()
            cur = {"name": name, "folder": real, "gid": gid, "created_at": int(now), "last_used": None,
                   "settings": st, "devices": {}}
            reg["shares"].append(cur)
        else:
            cur["settings"] = st
        guest_registry_write(reg)
    gid = cur["gid"]
    gd = guest_dir(gid)
    gd.mkdir(parents=True, exist_ok=True)
    os.chmod(gd, 0o700)
    old = read_json(gd / "invite.json", None)
    if isinstance(old, dict) and old.get("id"):
        try:
            rtdb("DELETE", f"pair/{old['id']}")
        except (urllib.error.URLError, OSError, ValueError):
            pass
    priv, pub = C.pair_keys()
    pair_id = base64.urlsafe_b64encode(os.urandom(16)).rstrip(b"=").decode()
    exp = int(now + GUEST_INVITE_TTL_S)
    host = str(R.get("host") or socket.gethostname())
    rtdb("PUT", f"pair/{pair_id}", {"pc_pub": pub, "host": host, "exp": exp, "mode": "guest"}, {"print": "silent"})
    write_json(gd / "invite.json", {"id": pair_id, "priv": _x25519_raw(priv).hex(), "exp": exp, "created_at": int(now)})
    doc = qr_payload(pair_id, pub, host, exp, app)
    doc["m"] = "guest"
    doc["g"] = gid
    doc["f"]["t"] = guest_topic(gid)
    log(f"guest {gid}: invito aperto, scade {exp}")
    return True, {"qr": doc, "expires_at": exp, "gid": gid}


def guest_invite_poll(gid, now=None):
    """One look at the open invite of `gid`: "paired" (the guest's device is in, the invite is gone), "wait",
    "expired" (node and file removed, no key saved) or "none". One use: after a pairing the node and the private key are
    gone, and a second answer on the same id finds nothing."""
    now = float(now or time.time())
    gd = guest_dir(gid)
    if not (gd / "invite.json").exists():
        return "none"
    # the CLI and the daemon may both look: one process at a time (flock) and one thread at a time (_GUEST_LOCK)
    with _GUEST_LOCK, open(gd / "invite.lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        inv = read_json(gd / "invite.json", None)
        if not isinstance(inv, dict) or not inv.get("id"):
            return "none"
        node = inv["id"]
        if now > float(inv.get("exp") or 0):
            try:
                rtdb("DELETE", f"pair/{node}")
            except (urllib.error.URLError, OSError, ValueError):
                pass
            (gd / "invite.json").unlink(missing_ok=True)
            log(f"guest {gid}: invito scaduto")
            return "expired"
        try:
            w = rtdb("GET", f"pair/{node}/watch")
        except (urllib.error.URLError, OSError, ValueError):
            return "wait"
        if not (isinstance(w, dict) and w.get("watch_pub") and w.get("uid")):
            return "wait"
        host = str(R.get("host") or socket.gethostname())
        got = pair_accept(_x25519_load(bytes.fromhex(inv["priv"])), node, w, host)
        if not got:
            log(f"guest {gid}: risposta all'invito non valida")
            rtdb("DELETE", f"pair/{node}/watch")
            return "wait"
        k_pair, ok, devices = got
        share = guest_by("gid", gid)
        if not share:
            rtdb("DELETE", f"pair/{node}")
            (gd / "invite.json").unlink(missing_ok=True)
            return "none"
        gk = guest_key(gid) or C.new_key()
        C.save_key(gd, gk)
        union = dict(share.get("devices") or {}, **devices)
        rtdb("PUT", f"g/{gid}/allowed", {u: True for u in union}, {"print": "silent"})
        rtdb("PUT", f"pair/{node}", {"ok": dict(add_ok(ok, k_pair, gk), gid=gid)}, {"print": "silent"})
        (gd / "invite.json").unlink(missing_ok=True)
        guest_update(gid, devices=union, last_used=int(now))
        log(f"guest {gid}: abbinato, {len(union)} dispositivi")
    try:
        guest_push_one(guest_by("gid", gid), force=True)
    except Exception as e:   # noqa: BLE001 — the first state comes with the next push anyway
        log(f"guest {gid}: primo stato non scritto ({e})")
    return "paired"


def guest_open_invites():
    base = rdir() / "guests"
    return [p.parent.name for p in base.glob("*/invite.json")] if base.is_dir() else []


class InvitePoller(threading.Thread):
    """In the daemon: every 2 s a look at each open invite (made by `share` from the phone or by the CLI)."""

    def __init__(self):
        super().__init__(daemon=True, name="guest-invites")

    def run(self):
        while True:
            for gid in guest_open_invites():
                try:
                    guest_invite_poll(gid)
                except Exception as e:   # noqa: BLE001
                    log(f"guest {gid}: invito non letto ({e})")
            time.sleep(2)


def guest_revoke(name):
    """(ok, text): the share of `name` out — g/<gid> and gcmd/<gid> deleted, key and invite gone, registry entry
    removed. The guest's app stops at once: it can no longer read its channel nor decrypt anything new."""
    share = guest_by("name", name)
    if not share:
        return False, M("share.unknown", name=name)
    gid = share["gid"]
    for path in (f"g/{gid}", f"gcmd/{gid}"):
        try:
            rtdb("DELETE", path)
        except (urllib.error.URLError, OSError, ValueError) as e:
            log(f"guest {gid}: {path} non cancellato ({e})")
    inv = read_json(guest_dir(gid) / "invite.json", None)
    if isinstance(inv, dict) and inv.get("id"):
        try:
            rtdb("DELETE", f"pair/{inv['id']}")
        except (urllib.error.URLError, OSError, ValueError):
            pass
    shutil.rmtree(guest_dir(gid), ignore_errors=True)
    with guest_registry_lock():
        reg = guest_registry()
        reg["shares"] = [s for s in reg["shares"] if s.get("gid") != gid]
        guest_registry_write(reg)
    log(f"guest {gid}: revocato")
    return True, M("share.revoked", name=name)


def guest_set(name, changes):
    share = guest_by("name", name)
    if not share:
        return False, M("share.unknown", name=name)
    st, err = guest_settings(share.get("settings"), changes)
    if err:
        return False, err
    guest_update(share["gid"], settings=st)
    return True, M("share.set_ok", name=name)


def guest_list(now=None):
    out = []
    for s in guest_registry()["shares"]:
        u = guest_usage(s, now)
        out.append({"name": s["name"], "folder": s["folder"], "since": s.get("created_at"), "last_used": s.get("last_used"),
                    "week_pct": u.get("pct"), "settings": s.get("settings") or {},
                    "devices": [{"uid": k, **v} for k, v in (s.get("devices") or {}).items()],
                    "invite_open": (guest_dir(s["gid"]) / "invite.json").exists()})
    return out


# ------------------------------------------------------------------ usage and cap
def guest_account():
    return next((n for n, a in (CFG.get("accounts") or {}).items() if a.get("restricted") is True), None)


def guest_quota_account():
    g = guest_account()
    q = ((CFG.get("accounts") or {}).get(g) or {}).get("quota_of") if g else None
    if q:
        return q
    try:
        return account_for_path(cm.expand(CFG["workspace"]["root"]))
    except Exception:   # noqa: BLE001
        return CFG.get("default_account")


def _guest_week_eq(start, folder, gid):
    """(eq of the guest's folder, eq of the whole restricted profile) since `start`, from the transcripts of the
    restricted profile; incremental in <relay.dir>/guests/<gid>/usage.json."""
    g = guest_account()
    if not g:
        return 0, 0
    MU = _load("cm-master-usage")
    cdir = CFG["accounts"][g].get("config_dir")
    p = guest_dir(gid) / "usage.json"
    cache = read_json(p, {}) or {}
    econ = MU.signature([])   # the weights changed: the counts already made are redone, like those of the account
    if cache.get("start") != start or cache.get("econ") != econ:
        cache = {"start": start, "econ": econ, "files": {}}
    for path, size in MU._week_files(cdir, start):
        k = str(path)
        f = cache["files"].get(k) or {"off": 0, "cwd": "", "eq": 0, "last": ""}
        if size <= f["off"]:
            cache["files"][k] = f
            continue
        try:
            with open(path, "rb") as fh:
                fh.seek(f["off"])
                chunk = fh.read(size - f["off"])
        except OSError:
            continue
        end = chunk.rfind(b"\n") + 1
        for line in chunk[:end].splitlines():
            if b'"usage"' not in line and (f["cwd"] or b'"cwd"' not in line):
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not f["cwd"] and row.get("cwd"):
                f["cwd"] = str(row["cwd"])
            msg = row.get("message") if isinstance(row.get("message"), dict) else {}
            u = msg.get("usage")
            if row.get("type") != "assistant" or not isinstance(u, dict):
                continue
            ts = MU._epoch(row.get("timestamp")) if row.get("timestamp") else None
            if ts is not None and ts < start:
                continue
            mid = str(msg.get("id") or row.get("requestId") or "")
            if mid and mid == f["last"]:
                continue
            f["last"] = mid
            f["eq"] += MU.eq_of(u, str(msg.get("model") or ""))
        f["off"] += end
        cache["files"][k] = f
    try:
        write_json(p, cache)
    except OSError:
        pass
    mine = sum(f["eq"] for f in cache["files"].values() if f.get("cwd") and under(folder, f["cwd"]))
    return mine, sum(f["eq"] for f in cache["files"].values())


def _quota_of(acc, full=None):
    q = ((full or {}).get("quota") or {}).get(acc)
    if not q:
        last = read_json(rdir() / "last-state.json", {})
        q = ((last.get("full") or last.get("state") or {}).get("quota") or {}).get(acc)
    return q or {}


def _base_week_eq(acc, start):
    """The eq of the maintainer's account since `start`, from the cache of cm-master-usage (week-usage.json)."""
    MU = _load("cm-master-usage")
    a = ((read_json(MU.week_path(), {}) or {}).get("accounts") or {}).get(acc) or {}
    if a.get("start") != start:
        return None
    return sum(v for h in (a.get("hours") or {}).values() for v in h.values())


def guest_usage(share, now=None, full=None):
    """{pct, cap, at_cap, near}: the guest's share of the weekly quota of the account the restricted profile is logged
    into. pct = w7 of that account × eq of the guest's folder in the restricted profile / (eq of the account + eq of the
    whole restricted profile), since the weekly reset. None when the quota or the count is not known yet (then the cap
    is never reached: a stop needs a number)."""
    st = share.get("settings") or {}
    cap = st.get("quota_week")
    if "_usage" in share:   # the self-test sets it
        pct = share["_usage"]
    else:
        acc = guest_quota_account()
        q = _quota_of(acc, full)
        reset, w7 = q.get("reset_w7"), q.get("w7")
        pct = None
        if reset and w7 is not None:
            start = int(reset) - 7 * 86400
            mine, prof = _guest_week_eq(start, share["folder"], share["gid"])
            base = _base_week_eq(acc, start)
            if base is not None and base + prof > 0:
                pct = round(float(w7) * mine / (base + prof), 1)
            elif mine == 0:
                pct = 0.0
    at_cap = bool(cap and pct is not None and pct >= cap)
    near = bool(cap and pct is not None and pct >= GUEST_NEAR * cap)
    return {"pct": pct, "cap": cap, "at_cap": at_cap, "near": near}


def guest_alert(share, what, session=None, now=None):
    """An event for the maintainer (his channel, his topic), only if the share asks for it."""
    if what not in ((share.get("settings") or {}).get("alerts") or []):
        return
    title = M(f"share.alert_{what}_title", name=share["name"])
    body = M(f"share.alert_{what}_body", name=share["name"], session=session or "", folder=os.path.basename(share["folder"]))
    try:
        emit("guest", title, body, now=now, session=session)
    except Exception as e:   # noqa: BLE001 — an alert less, never a command less
        log(f"guest {share['gid']}: avviso non mandato ({e})")


def guest_cap_check(share, now=None):
    """The «tetto» alert once a week when the guest comes close to the cap, and once when it reaches it."""
    u = guest_usage(share, now)
    if not u["near"]:
        return u
    gd = guest_dir(share["gid"])
    sent = read_json(gd / "alerts.json", {}) or {}
    week = int(float(now or time.time()) // (7 * 86400))
    tag = f"{week}:{'cap' if u['at_cap'] else 'near'}"
    if tag not in sent.get("sent", []):
        sent.setdefault("sent", []).append(tag)
        sent["sent"] = sent["sent"][-20:]
        write_json(gd / "alerts.json", sent)
        guest_alert(share, "tetto", now=now)
    return u


# ------------------------------------------------------------------ filtered state
def guest_rows_under(share, rows):
    """{short name: row} of the live sessions whose cwd is under the share's folder."""
    out = {}
    for r in rows or []:
        cwd = r.get("cwd")
        if cwd and under(share["folder"], cwd):
            out[S.short_name(r.get("name") or r.get("tmux") or "?", prefixes())] = r
    return out


def guest_mark(full, rows):
    """In the maintainer's state: sessions[].guest = the name of the share whose folder holds the session (design §6: the
    guests' sessions have a label of their own in his app). Only for live sessions; never in a guest's state (not in
    GUEST_ROW_KEYS)."""
    shares = guest_registry()["shares"]
    if not shares:
        return
    cwd = {S.short_name(r.get("name") or r.get("tmux") or "?", prefixes()): r.get("cwd") for r in rows or []}
    for s in full.get("sessions") or []:
        c = cwd.get(s.get("name"))
        hit = next((x["name"] for x in shares if c and under(x["folder"], c)), None)
        if hit:
            s["guest"] = hit


def guest_projects(share):
    """The folders the guest sees, for its state and for the op `projects`: the shared folder and the ones right below it
    (28/12/2026, supervisor-ospite-elenco-28-12: the inventory knows only the folder of a client, not the 50 pratiche in
    it). The subfolders are those of a favourite group (cm-fav); never a hidden one nor a link that leads outside, to a
    hidden folder or back to the shared one. last_used: the last conversation in any account, null without one."""
    root = share["folder"].rstrip("/")
    real = os.path.realpath(root)

    def scan():
        subs = _load("cm-fav")._children(CFG, root, limit=None) if os.path.isdir(root) else []
        subs = [x for x in subs if under(root, x["path"])
                and not any(c.startswith(".") for c in os.path.relpath(os.path.realpath(x["path"]), real).split(os.sep))]
        out = []
        for p in [root] + sorted(x["path"] for x in subs[:GUEST_PROJECTS_MAX]):
            used = [t for t in (last_used_of(p, a) for a in CFG.get("accounts") or {"": {}}) if t]
            out.append({"path": p, "name": os.path.basename(p), "last_used": max(used, default=None)})
        return out
    return _memo("guest_projects:" + real, scan, ttl=120, deps=(real,))


def guest_same(a, b):
    """The same guest state, for the push: a date of use that moves alone (a conversation going on writes its transcript
    all the time) sends nothing, it leaves with the first real change; the list of folders is a real change."""
    def slim(st):
        return dict(st, projects=[p.get("path") for p in st.get("projects") or []]) if isinstance(st, dict) else st
    return _same_state(slim(a), slim(b))


def guest_state(share, full, rows, now=None):
    """The state the guest's app reads: only the sessions and the projects of its folder, its suggestions and questions,
    its usage against the cap. Nothing else of the maintainer's state (quota of the accounts, devices, tasks, recap…)."""
    now = float(now or time.time())
    mine = guest_rows_under(share, rows)
    sessions = [{k: s[k] for k in GUEST_ROW_KEYS if k in s} for s in (full.get("sessions") or []) if s.get("name") in mine]
    names = {s["name"] for s in sessions}
    st = share.get("settings") or {}
    out = {"v": 1, "ts": full.get("ts") or int(now), "host": full.get("host"), "sessions": sessions, "projects": guest_projects(share),
           "suggestions": [x for x in (full.get("suggestions") or []) if x.get("session") in names],
           "attention": [x for x in (full.get("attention") or []) if x.get("session") in names],
           "share": full.get("share") or {}, "ops": list(GUEST_OPS),
           "guest": {"name": share["name"], "folder": os.path.basename(share["folder"].rstrip("/")),
                     "settings": {k: st.get(k) for k in ("new_sessions", "new_pratiche", "past", "expires")},
                     "usage": guest_usage(share, now, full), "expired": guest_expired(share, now)}}
    if full.get("published_at") is not None:
        out["published_at"] = full["published_at"]
    return out


def guest_push_one(share, full=None, rows=None, now=None, force=False):
    """The filtered state of one share on g/<gid>/state (if it changed), its events and the wake-up on its topic."""
    if not share or not share.get("devices"):
        return False
    gid, gk = share["gid"], guest_key(share["gid"])
    if not gk:
        return False
    now = float(now or time.time())
    if full is None or rows is None:
        last = read_json(rdir() / "last-state.json", {})
        full = full if full is not None else (last.get("full") or last.get("state") or {})
        rows = rows if rows is not None else (_json_cmd("sessions", "--json", "--no-screen") or [])
    state = guest_state(share, full, rows, now)
    lp = guest_dir(gid) / "last-state.json"
    last = read_json(lp, {})
    events, seq = S.events_between(last.get("state") or {}, state, now, int(last.get("seq") or 0) + 1)
    if not last.get("state"):   # the first state: every session would look «launched», nothing to ring for
        events, seq = [], int(last.get("seq") or 0) + 1
    if not force and not events and guest_same(state, last.get("state")):
        return False
    rtdb("PUT", f"g/{gid}/state", C.encrypt(state, gk), {"print": "silent"})
    if events:
        rtdb("PATCH", f"g/{gid}/events", {e["key"]: C.encrypt(e, gk) for e in events}, {"print": "silent"})
    write_json(lp, {"state": state, "seq": seq - 1, "pushed_at": now})
    for e in events:
        try:
            fcm_send({"kind": e["kind"], "session": e["session"], "ts": e["ts"], "key": e["key"]}, topic=guest_topic(gid))
        except (urllib.error.URLError, OSError, ValueError) as ex:
            log(f"guest {gid}: fcm FAILED ({ex})")
    return True


def guest_push(full, rows, now=None):
    """After the maintainer's push: every share with a device gets its filtered state."""
    for share in guest_registry()["shares"]:
        try:
            guest_push_one(share, full, rows, now)
            guest_cap_check(share, now)
        except Exception as e:   # noqa: BLE001 — one guest never stops the others nor the push
            log(f"guest {share.get('gid')}: push FAILED ({e})")


# ------------------------------------------------------------------ the guest's commands
def guest_conversations(share):
    """The past conversations of the folder: [{id, cwd, folder, at, title}] from the transcripts of the full account
    of each subfolder and of the restricted profile, the most recent first, at most 100."""
    G = _load("cm-guest")
    seen, out = set(), []
    accs = [a for n, a in (CFG.get("accounts") or {}).items()]
    for a in accs:
        base = Path(cm.expand(a.get("config_dir") or "~/.claude")) / "projects"
        root_slug = G.slug(share["folder"])
        try:
            dirs = [d for d in base.iterdir() if d.is_dir() and (d.name == root_slug or d.name.startswith(root_slug + "-"))]
        except OSError:
            continue
        for d in dirs:
            for p in d.glob("*.jsonl"):
                if p.stem in seen:
                    continue
                cwd, title = "", ""
                try:
                    with open(p, encoding="utf-8", errors="replace") as fh:
                        for i, line in enumerate(fh):
                            if i > 200 or (cwd and title):
                                break
                            try:
                                row = json.loads(line)
                            except ValueError:
                                continue
                            cwd = cwd or str(row.get("cwd") or "")
                            if row.get("type") == "custom-title" and row.get("customTitle"):
                                title = str(row["customTitle"])
                            elif not title and row.get("type") == "user" and not row.get("isMeta"):
                                c = (row.get("message") or {}).get("content")
                                txt = c if isinstance(c, str) else " ".join(x.get("text", "") for x in (c or []) if isinstance(x, dict) and x.get("type") == "text")
                                txt = re.sub(r"<[^>]+>.*?</[^>]+>", "", txt, flags=re.S).strip()
                                title = " ".join(txt.split())[:80]
                except OSError:
                    continue
                if not cwd or not under(share["folder"], cwd):
                    continue
                seen.add(p.stem)
                out.append({"id": p.stem, "cwd": cwd, "folder": os.path.relpath(os.path.realpath(cwd), os.path.realpath(share["folder"])),
                            "at": int(p.stat().st_mtime), "title": title})
    out.sort(key=lambda x: -x["at"])
    return out[:100]


def guest_swap(share, cwd, conv_id):
    """(ok, reason, tmux name) of `cm-guest.py swap <cwd> <id> --to limited --root <folder>`: the session goes to the restricted
    profile, with the same conversation; reason «busy» when the maintainer is in the middle of a turn."""
    p = subprocess.run([sys.executable, str(HERE / "cm-guest.py"), "swap", cwd, conv_id, "--to", "limited",
                        "--root", share["folder"], "--json"], capture_output=True, text=True, timeout=120)
    try:
        d = json.loads(p.stdout or "{}")
    except ValueError:
        d = {}
    return bool(d.get("ok")), str(d.get("reason") or ("ok" if p.returncode == 0 else "failed")), str(d.get("name") or "")


def guest_launch(share, path):
    """(rc, out) of `supervisor launch <path> --account <restricted> --no-window`: never the maintainer's account."""
    return run_cm("launch", path, "--account", guest_account() or "ospiti", "--no-window", "--force",
                  env=dict(os.environ, CM_GUEST_ROOT=share["folder"]))


def _guest_refuse(gid, op, why, text):
    log(f"guest {gid}: op {op or '?'} rifiutata ({why})")
    return False, text


def guest_execute(share, cmd, now=None):
    """(ok, text[, extra]) for one command of the guest. Order: revoked/expired, the closed list of ops, the folder
    (session, path), the settings, the cap; then the op, with the guest's own launch, prompt and reopen."""
    gid = share["gid"]
    op = str(cmd.get("op") or "")
    if guest_expired(share, now):
        return _guest_refuse(gid, op, "scaduto", M("relay.guest_expired"))
    if op not in GUEST_OPS:
        return _guest_refuse(gid, op, "non ammessa", M("relay.cmd_not_allowed", op=op or "?"))
    st = share.get("settings") or {}
    folder = share["folder"]
    session = str(cmd.get("session") or "")
    if op == "works":   # 1.184: the session is in arg; the one checked is the one read
        session = str(cmd.get("arg") or session)
        cmd = dict(cmd, session=session, arg=session)
    rows = _json_cmd("sessions", "--json", "--no-screen") or []
    mine = guest_rows_under(share, rows)
    if (op in GUEST_SESSION_OPS or session) and op != "reopen" and session not in mine:
        return _guest_refuse(gid, op, "sessione fuori cartella", M("relay.guest_outside"))
    arg = cmd.get("arg")
    if op in ("launch", "project_new", "file"):
        p = str(arg or "").strip() or (folder if op == "project_new" else "")   # project_new: the parent, the folder by default
        if not p or not under(folder, p) or (R.get("notes_dir") and under(cm.expand(str(R["notes_dir"])), p)):   # 1.198: mai le note
            return _guest_refuse(gid, op, "percorso fuori cartella", M("relay.guest_outside"))
    if op == "launch" and not st.get("new_sessions", True):
        return _guest_refuse(gid, op, "impostazione", M("relay.guest_setting_off"))
    if op == "project_new" and not st.get("new_pratiche", True):
        return _guest_refuse(gid, op, "impostazione", M("relay.guest_setting_off"))
    if op in ("reopen", "conversations") and not st.get("past", True):
        return _guest_refuse(gid, op, "impostazione", M("relay.guest_setting_off"))
    if op in ("prompt", "report", "launch", "reopen"):
        u = guest_usage(share, now)
        if u["at_cap"] and st.get("at_cap") == "stop":
            guest_cap_check(share, now)
            return _guest_refuse(gid, op, "tetto", M("relay.guest_cap_stop"))
    if op == "conversations":
        return True, json.dumps(guest_conversations(share), ensure_ascii=False)
    if op == "projects":
        return True, json.dumps(guest_projects(share), ensure_ascii=False)
    if op == "project_new":
        # the same shape as the maintainer's (arg the parent, text the name, confirm), launched in the restricted profile
        name = str(cmd.get("text") or "").strip()
        if not PROJECT_NAME.fullmatch(name):
            return False, M("relay.cmd_project_bad_name", name=name or "?")
        parent = os.path.realpath(str(arg or "").strip() or folder)
        path = os.path.join(parent, name)
        if not under(folder, path):
            return _guest_refuse(gid, op, "percorso fuori cartella", M("relay.guest_outside"))
        if os.path.exists(path):
            return False, M("relay.cmd_project_exists", path=os.path.relpath(path, folder))
        if cmd.get("confirm") is not True:
            return False, M("relay.cmd_project_confirm", path=os.path.relpath(path, folder))
        os.mkdir(path)
        rc, out = guest_launch(share, path)
        if rc != 0:
            return False, fail_line(out, "launch failed")
        guest_alert(share, "apertura", session=name, now=now)
        return True, M("relay.guest_pratica_new", name=name)
    if op == "launch":
        rc, out = guest_launch(share, os.path.realpath(str(arg)))
        if rc != 0:
            return False, fail_line(out, "launch failed")
        guest_alert(share, "apertura", session=os.path.basename(str(arg)), now=now)
        text = " ".join(str(cmd.get("text") or "").split())
        if text:
            fresh = guest_rows_under(share, _json_cmd("sessions", "--json", "--no-screen") or [])
            new = [n for n, r in fresh.items() if n not in mine and os.path.realpath(r.get("cwd") or "") == os.path.realpath(str(arg))]
            if new:
                relay_talk(fresh[new[0]].get("tmux") or new[0], guest_prefix(share) + " " + text, "--no-wait")
        return True, M("relay.guest_launched", name=os.path.basename(str(arg)))
    if op == "reopen":
        conv = str(arg or "").strip()
        cwd = None
        if not conv and session:
            saved = closed_saved().get(tmux_of(session)) or {}
            conv, cwd = str(saved.get("session_id") or ""), saved.get("cwd")
        hit = next((c for c in guest_conversations(share) if c["id"] == conv), None) if conv else None
        if not hit:
            return _guest_refuse(gid, op, "conversazione fuori cartella", M("relay.guest_outside"))
        cwd = hit["cwd"]
        ok, why, _name = guest_swap(share, cwd, conv)
        if not ok:
            return False, M("relay.guest_busy") if why == "busy" else M("relay.guest_swap_failed", why=why)
        guest_alert(share, "apertura", session=os.path.basename(cwd), now=now)
        return True, M("relay.guest_reopened", name=os.path.basename(cwd))
    if op == "suggestion":
        # only the heads-up notes of its own sessions, which go back to that session; never a suggestion of the master
        last = read_json(rdir() / "last-state.json", {})
        items = (last.get("full") or last.get("state") or {}).get("suggestions") or []
        hit = next((x for x in items if x.get("id") == str(arg or "").strip()), None)
        if not hit or hit.get("session") not in mine or hit.get("kind") != "heads_up":
            return _guest_refuse(gid, op, "suggerimento non suo", M("relay.guest_outside"))
        return execute(cmd)
    row = mine.get(session)
    if row and row.get("account") != guest_account() and op in ("answer", "elicit"):
        return False, M("relay.guest_busy")   # a question of the maintainer's full session is his
    if row and row.get("account") != guest_account() and op in ("prompt", "report"):
        # a full session of the maintainer: it goes restricted first, with the same conversation (design §3)
        ok, why, name = guest_swap(share, row.get("cwd"), str(row.get("session_id") or ""))
        if not ok:
            return False, M("relay.guest_busy") if why == "busy" else M("relay.guest_swap_failed", why=why)
        row = {"tmux": name, "cwd": row.get("cwd"), "account": guest_account()}
        cmd = dict(cmd, session=name)
    if op == "close":
        cmd = dict(cmd, arg="")   # only the session named, never a list
    if op == "prompt":
        text = str(arg or "").strip()
        if not text:
            return False, "empty prompt"
        rc, out = relay_talk(row.get("tmux") or session, guest_prefix(share) + " " + text, "--no-wait")
        if rc != 0:
            return False, fail_line(out, "talk failed")
        return True, M("relay.cmd_delivered")
    if op == "report":
        cmd = dict(cmd, text=(guest_prefix(share) + " " + str(cmd.get("text") or "")).strip())
    return execute(cmd)


def guest_prefix(share):
    return M("relay.prompt_prefix_guest", name=share["name"])


def guest_run(gid, cmd, now=None):
    """The CmdResult of one guest command, or None when the share is gone (revoked: nothing runs, nothing is written)."""
    share = guest_by("gid", gid)
    gk = guest_key(gid)
    if not share or not gk:
        log(f"guest {gid}: comando senza condivisione, scartato")
        return None
    cid = str(cmd.get("id") or "")
    with guest_ctx(gid, gk):
        try:
            res = guest_execute(share, cmd, now)
        except Exception as e:   # noqa: BLE001 — the guest gets a short refusal, the log the class of the error
            log(f"guest {gid}: op {cmd.get('op')} errore {e.__class__.__name__}")
            res = (False, M("relay.guest_error"))
    ok, text = res[0], res[1]
    extra = res[2] if len(res) > 2 and isinstance(res[2], dict) else {}
    guest_update(gid, last_used=int(now or time.time()))
    log(f"guest {gid}: op {cmd.get('op')} → {'ok' if ok else 'ERR'}")
    return dict({"id": cid, "ok": bool(ok), "text": text, "at": int(time.time())}, **extra)


def guest_handle(gid, cid, doc):
    """One document from gcmd/<gid>/<cid>: decrypted with the guest's key, run, the result sealed in
    g/<gid>/result/<cid>, the command deleted."""
    gk = guest_key(gid)
    try:
        cmd = C.decrypt(doc, gk) if gk and isinstance(doc, dict) else None
    except ValueError:
        cmd = None
    res = None
    if isinstance(cmd, dict):
        cmd.pop("_local", None)
        cmd["id"] = cid
        res = guest_run(gid, cmd)
    else:
        log(f"guest {gid}: comando non decifrabile, scartato")
    try:
        if res is not None:
            rtdb("PUT", f"g/{gid}/result/{cid}", C.encrypt(res, gk), {"print": "silent"})
        rtdb("DELETE", f"gcmd/{gid}/{cid}")
    except (urllib.error.URLError, OSError, ValueError) as e:
        log(f"guest {gid}: esito non scritto ({e})")
    if res is not None and res.get("ok"):
        push_async("guest")
    return res


def guest_commands_from(ev, payload):
    """[(gid, cid, doc)] from a put/patch of the SSE stream on gcmd."""
    if ev not in ("put", "patch"):
        return []
    try:
        d = json.loads(payload or "null") or {}
    except ValueError:
        return []
    parts = [x for x in str(d.get("path") or "/").strip("/").split("/") if x]
    data = d.get("data")
    out = []
    if not parts:
        for gid, cmds in (data or {}).items() if isinstance(data, dict) else []:
            for cid, doc in (cmds or {}).items() if isinstance(cmds, dict) else []:
                out.append((gid, cid, doc))
    elif len(parts) == 1 and isinstance(data, dict):
        out = [(parts[0], cid, doc) for cid, doc in data.items()]
    elif len(parts) == 2 and ev == "put":
        out = [(parts[0], parts[1], data)]
    return [x for x in out if x[2] is not None]


class GuestStream(threading.Thread):
    """In the daemon: the SSE stream on gcmd, one guest command at a time."""

    def __init__(self):
        super().__init__(daemon=True, name="guest-cmd")
        self.done = set()

    def run(self):
        delay = 0
        while True:
            try:
                url = f"{base_url()}/gcmd.json?{urllib.parse.urlencode({'access_token': token()})}"
                req = urllib.request.Request(url, headers={"Accept": "text/event-stream", "Cache-Control": "no-cache"})
                with urllib.request.urlopen(req, timeout=float(R.get("stream_silence_s") or STREAM_SILENCE_S), context=ssl_ctx()) as resp:
                    delay = 0
                    for ev, payload in sse_lines(resp):
                        for gid, cid, doc in guest_commands_from(ev, payload):
                            if (gid, cid) in self.done:
                                continue
                            self.done.add((gid, cid))
                            if len(self.done) > 2000:
                                self.done = set(list(self.done)[-1000:])
                            guest_handle(gid, cid, doc)
            except Exception as e:   # noqa: BLE001 — the stream comes back after a pause
                log(f"guest stream: {e.__class__.__name__}, riprovo")
            time.sleep(BACKOFF[min(delay, len(BACKOFF) - 1)])
            delay += 1


# ------------------------------------------------------------------ the maintainer's ops (share_*)
def share_op(cmd):
    """(ok, text) for share_create, shares, share_set, share_revoke from the maintainer's devices. Never from a guest:
    they are not in GUEST_OPS, and a command in a guest context is refused here too."""
    if getattr(GUEST, "ctx", None):
        return False, M("relay.cmd_not_allowed", op=str(cmd.get("op") or "?"))
    op = str(cmd.get("op") or "")
    settings = cmd.get("settings") if isinstance(cmd.get("settings"), dict) else {}
    name = str(cmd.get("text") or cmd.get("name") or "").strip()
    if op == "share_create":
        ok, res = guest_invite(str(cmd.get("arg") or ""), name, settings)
        if not ok:
            return False, res
        return True, json.dumps({"invite": {"qr": res["qr"], "expires_at": res["expires_at"]}}, ensure_ascii=False)
    if op == "shares":
        return True, json.dumps(guest_list(), ensure_ascii=False)
    if op == "share_set":
        return guest_set(name, settings)
    if op == "share_revoke":
        return guest_revoke(name)
    return False, M("relay.cmd_not_allowed", op=op or "?")
