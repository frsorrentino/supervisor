#!/usr/bin/env python3
"""supervisor share — the guests' side of the relay from the command line, and its self-test (12/12/2026,
supervisor-ospite-relay-12-12). The logic is in cm-relay-guest.py (a part of cm-relay.py); this file parses arguments,
draws the QR, waits for the scan and runs the self-test.

  supervisor share <folder> --name NAME [--quota-week PCT|none] [--at-cap avviso|stop] [--new-sessions si|no]
                   [--new-pratiche si|no] [--past si|no] [--expires mai|YYYY-MM-DD] [--alerts apertura,tetto|nessuno]
                   draws the invite's QR (10 minutes, one use) and waits: exit 0 paired, 3 expired, 2 bad arguments
  supervisor share list [--json]
  supervisor share set NAME [settings]
  supervisor share revoke NAME
  supervisor share selftest relay [--json]   exit 0 only if every field is true

The self-test runs from the installation without the network: cm-relay.py loaded with a test configuration in a
temporary folder, an in-memory database instead of Firebase, the FCM wake-ups and the CLI recorded. A fake guest device
does the real X25519 exchange and seals its commands with the key it receives."""
import base64
import hashlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cm = _load("cm-config")


def M(key, **kw):
    return cm.msg(cm.load(warn=False), key, **kw)


SETTING_FLAGS = {"--quota-week": "quota_week", "--at-cap": "at_cap", "--new-sessions": "new_sessions",
                 "--new-pratiche": "new_pratiche", "--past": "past", "--expires": "expires", "--alerts": "alerts"}


def parse_settings(av):
    """(settings, rest, error): the setting flags of `av` as the relay names them, and what is left."""
    out, rest, i = {}, [], 0
    while i < len(av):
        a = av[i]
        if a in SETTING_FLAGS:
            if i + 1 >= len(av):
                return None, None, M("share.flag_value", flag=a)
            v, k = av[i + 1], SETTING_FLAGS[a]
            if k == "quota_week":
                if v in ("none", "nessuno", "0"):
                    out[k] = None
                elif v.isdigit():
                    out[k] = int(v)
                else:
                    return None, None, M("share.bad_value", key=k, value=v)
            elif k in ("new_sessions", "new_pratiche", "past"):
                if v not in ("si", "sì", "no", "yes"):
                    return None, None, M("share.bad_value", key=k, value=v)
                out[k] = v != "no"
            elif k == "expires":
                out[k] = None if v in ("mai", "never") else v
            elif k == "alerts":
                out[k] = [] if v in ("nessuno", "none", "") else [x.strip() for x in v.split(",") if x.strip()]
            else:
                out[k] = v
            i += 2
            continue
        rest.append(a)
        i += 1
    return out, rest, None


def _relay():
    return _load("cm-relay")


def cmd_create(av):
    st, rest, err = parse_settings(av)
    if err:
        print(err, file=sys.stderr)
        return 2
    name = None
    if "--name" in rest:
        i = rest.index("--name")
        name = rest[i + 1] if i + 1 < len(rest) else None
        rest = rest[:i] + rest[i + 2:]
    if len(rest) != 1 or not name:
        print(M("share.usage"), file=sys.stderr)
        return 2
    RL = _relay()
    ok, res = RL.guest_invite(rest[0], name, st)
    if not ok:
        print(res, file=sys.stderr)
        return 2
    line = json.dumps(res["qr"], ensure_ascii=False, separators=(",", ":"))
    link = RL.web_pair_link(line)
    print(M("share.invite_head", name=name, folder=RL.guest_by("gid", res["gid"])["folder"], min=10))
    print("\n".join(RL.qr_lines(line)))
    if link:
        print(M("share.invite_link", link=link))
    sys.stdout.flush()
    gid = res["gid"]
    while True:
        if RL.serve_alive():   # the daemon's poller does it: here we only watch the registry
            inv_open = (RL.guest_dir(gid) / "invite.json").exists()
            share = RL.guest_by("gid", gid) or {}
            if not inv_open:
                r = "paired" if share.get("devices") and RL.guest_key(gid) else "expired"
            elif time.time() > res["expires_at"] + 5:
                r = RL.guest_invite_poll(gid)
            else:
                r = "wait"
        else:
            r = RL.guest_invite_poll(gid)
        if r == "paired":
            print(M("share.invite_paired", name=name))
            return 0
        if r in ("expired", "none"):
            print(M("share.invite_expired"))
            return 3
        time.sleep(2)


def cmd_list(av):
    RL = _relay()
    items = RL.guest_list()
    if "--json" in av:
        print(json.dumps(items, ensure_ascii=False, indent=1))
        return 0
    if not items:
        print(M("share.list_empty"))
        return 0
    for x in items:
        st = x["settings"]
        print(M("share.list_row", name=x["name"], folder=x["folder"], devices=len(x["devices"]),
                since=time.strftime("%d/%m/%Y", time.localtime(x["since"] or 0)),
                last=time.strftime("%d/%m %H:%M", time.localtime(x["last_used"])) if x["last_used"] else "—",
                pct="—" if x["week_pct"] is None else f"{x['week_pct']}%", cap="—" if st.get("quota_week") is None else f"{st['quota_week']}%"))
    return 0


def cmd_set(av):
    st, rest, err = parse_settings(av)
    if err or len(rest) != 1 or not st:
        print(err or M("share.usage"), file=sys.stderr)
        return 2
    ok, text = _relay().guest_set(rest[0], st)
    print(text, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 2


def cmd_revoke(av):
    if len(av) != 1:
        print(M("share.usage"), file=sys.stderr)
        return 2
    ok, text = _relay().guest_revoke(av[0])
    print(text, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 2


# --- self-test -------------------------------------------------------------------------------------------------------

class MemBus:
    """An in-memory RTDB for the self-test: GET/PUT/PATCH/DELETE on paths, empty parents dropped like Firebase."""

    def __init__(self):
        self.root = {}

    def _parts(self, path):
        return [x for x in str(path).strip("/").split("/") if x]

    def get(self, path):
        n = self.root
        for k in self._parts(path):
            if not isinstance(n, dict) or k not in n:
                return None
            n = n[k]
        return json.loads(json.dumps(n))

    def put(self, path, value):
        ps = self._parts(path)
        if not ps:
            self.root = value if isinstance(value, dict) else {}
            return
        chain, n = [], self.root
        for k in ps[:-1]:
            if not isinstance(n.get(k), dict):
                n[k] = {}
            chain.append((n, k))
            n = n[k]
        if value is None:
            n.pop(ps[-1], None)
            for parent, k in reversed(chain):
                if parent[k] == {}:
                    parent.pop(k)
        else:
            n[ps[-1]] = json.loads(json.dumps(value))

    def rtdb(self, RL):
        def call(method, path, obj=None, query=None, timeout=20):
            path = RL.guest_path(path)
            if method == "GET":
                return self.get(path)
            if method == "PUT":
                self.put(path, obj)
            elif method == "PATCH":
                for k, v in (obj or {}).items():
                    self.put(f"{path}/{k}", v)
            elif method == "DELETE":
                self.put(path, None)
            return None
        return call


def selftest_relay(as_json=False):
    res = {k: False for k in ("invito_monouso", "invito_scade_10min", "chiave_maintainer_invariata", "stato_filtrato",
                              "operazioni_vietate_rifiutate", "uscita_cartella_rifiutata", "revoca_immediata",
                              "tetto_stop", "scadenza", "notifiche_solo_sue")}
    detail = {}
    tmp = Path(tempfile.mkdtemp(prefix="share-selftest-relay-"))
    saved_env = {k: os.environ.get(k) for k in ("CC_SUPERVISOR_CONFIG",)}
    try:
        home = tmp / "home"
        ws = home / "workspaces"
        folder, outside = ws / "pratiche", ws / "altro"
        pratica = folder / "accordo-01"
        rdir, state = tmp / "relay", tmp / "state"
        for d in (home / ".claude", home / ".claude-ospiti" / "projects", pratica, outside, rdir, state):
            d.mkdir(parents=True)
        (folder / "link-fuori").symlink_to(outside)
        lang = cm.load(warn=False).get("language") or "it"
        cfg = tmp / "config.json"
        cfg.write_text(json.dumps({
            "language": lang, "state_dir": str(state), "default_account": "personale", "workspace": {"root": str(ws)},
            "accounts": {"personale": {"config_dir": str(home / ".claude")},
                         "ospiti": {"config_dir": str(home / ".claude-ospiti"), "tmux_prefix": "osp-", "restricted": True,
                                    "remote_control": False, "quota_of": "personale"}},
            "root": {"socket": str(tmp / "nessun-root.sock")},
            "relay": {"enabled": True, "firebase_url": "http://127.0.0.1:9", "dir": str(rdir), "host": "selftest",
                      "fcm_topic": "watch", "firebase_app": {"api_key": "k", "project_id": "p", "app_id": "a"}}}))
        os.environ["CC_SUPERVISOR_CONFIG"] = str(cfg)
        C = _load("cm-relay-crypto")
        maint_key = C.new_key()
        C.save_key(rdir, maint_key)
        RL = _load("cm-relay")
        bus = MemBus()
        bus.put("allowed", {"uid-maintainer": True})
        RL.rtdb = bus.rtdb(RL)
        fcm = []
        RL.fcm_send = lambda data, topic=None: fcm.append({"topic": topic or "watch", "data": dict(data)}) or True
        rows = [{"name": "accordo-01", "tmux": "osp-accordo-01", "cwd": str(pratica), "account": "ospiti", "session_id": "S1"},
                {"name": "altro", "tmux": "altro", "cwd": str(outside), "account": "personale", "session_id": "S2"},
                {"name": "master", "tmux": "master", "cwd": str(ws), "account": "personale", "session_id": "S3"}]
        ran = []
        RL._json_cmd = lambda *a, **k: [dict(r) for r in rows] if a and a[0] == "sessions" else None
        RL.run_cm = lambda *a, **k: (ran.append(("run_cm",) + a), (0, "ok"))[1]
        RL.relay_talk = lambda *a, **k: (ran.append(("talk",) + a), (0, "ok"))[1]
        RL.execute = lambda cmd: (ran.append(("execute", cmd.get("op"))), (True, "ok"))[1]
        RL.guest_swap = lambda *a: (ran.append(("swap",) + a[1:]), (True, "swapped", "osp-accordo-01"))[1]
        RL.push_async = lambda *a, **k: None
        fp = lambda: hashlib.sha256((rdir / "key").read_bytes()).hexdigest()  # noqa: E731
        maint_before = (fp(), json.dumps(bus.get("allowed"), sort_keys=True))

        def answer(qr, uid):
            priv, pub = C.pair_keys()
            k = C.shared_key(priv, qr["c"])
            bus.put(f"pair/{qr['i']}/watch", {"watch_pub": pub, "uid": uid, "name": "selftest", "check": C.check_code(k, qr["i"])})
            return k

        # invites: 600 s, one use; an expired one does not pair
        t0 = time.time()
        ok, inv = RL.guest_invite(str(folder), "Ospite di prova", {"quota_week": 10, "at_cap": "stop"}, now=t0)
        if not ok:
            raise RuntimeError(f"invito non creato: {inv}")
        gid, qr = inv["gid"], inv["qr"]
        kp = answer(qr, "uid-ospite")
        first = RL.guest_invite_poll(gid)
        ok_doc = (bus.get(f"pair/{qr['i']}") or {}).get("ok") or {}
        gk = bytes.fromhex(C.decrypt(ok_doc["key"], kp)["key"]) if ok_doc.get("key") else None
        answer(qr, "uid-intruso")
        second = RL.guest_invite_poll(gid)
        res["invito_monouso"] = (first == "paired" and gk == RL.guest_key(gid) and second == "none"
                                 and bus.get(f"g/{gid}/allowed") == {"uid-ospite": True})
        detail["invito"] = {"primo": first, "secondo": second}
        ok2, inv2 = RL.guest_invite(str(folder), "Ospite scaduto", now=time.time() - RL.GUEST_INVITE_TTL_S - 1)
        answer(inv2["qr"], "uid-tardi")
        late = RL.guest_invite_poll(inv2["gid"])
        res["invito_scade_10min"] = (inv["expires_at"] - int(t0) == 600 and late == "expired"
                                     and RL.guest_key(inv2["gid"]) is None)
        RL.guest_revoke("Ospite scaduto")
        maint_after = (fp(), json.dumps(bus.get("allowed"), sort_keys=True))
        res["chiave_maintainer_invariata"] = (maint_before == maint_after and gk != maint_key and qr["f"]["t"] == f"g-{gid}"
                                         and qr["f"]["t"] != "watch" and not (rdir / "devices.json").exists())

        # filtered state and notifications
        full = {"v": 1, "ts": int(time.time()), "host": "selftest",
                "sessions": [{"name": "accordo-01", "account": "ospiti", "state": "idle", "link": "https://claude.ai/code/x",
                              "handoff": "h", "heads_up": "altro cliente", "question": None, "outcome": None},
                             {"name": "altro", "account": "personale", "state": "idle", "question": None, "outcome": None},
                             {"name": "master", "account": "personale", "state": "idle", "question": None, "outcome": None}],
                "projects": [{"path": str(pratica), "name": "accordo-01", "account": "personale"},
                             {"path": str(outside), "name": "altro", "account": "personale"}],
                "quota": {"personale": {"w7": 30}}, "devices": [{"uid": "u"}], "commitments": [1], "recap": {}, "approvals": []}
        share = RL.guest_by("gid", gid)
        RL.guest_push_one(share, full, rows, force=True)
        gstate = C.decrypt(bus.get(f"g/{gid}/state"), gk)
        res["stato_filtrato"] = ([s["name"] for s in gstate["sessions"]] == ["accordo-01"]
                                 and [p["name"] for p in gstate["projects"]] == [folder.name, "accordo-01"]
                                 and not ({"quota", "devices", "commitments", "recap", "approvals"} & set(gstate))
                                 and not ({"link", "handoff", "heads_up"} & set(gstate["sessions"][0])))
        n0 = len(fcm)
        full2 = json.loads(json.dumps(full))
        full2["sessions"][1]["question"] = {"id": "q1", "text": "fuori"}
        RL.guest_push_one(share, full2, rows)
        out_ev = fcm[n0:]
        full3 = json.loads(json.dumps(full2))
        full3["sessions"][0]["question"] = {"id": "q2", "text": "sua"}
        RL.guest_push_one(share, full3, rows)
        in_ev = fcm[n0 + len(out_ev):]
        res["notifiche_solo_sue"] = (out_ev == [] and len(in_ev) == 1 and in_ev[0]["topic"] == f"g-{gid}"
                                     and in_ev[0]["data"].get("session") == "accordo-01"
                                     and set(in_ev[0]["data"]) == {"kind", "session", "ts", "key"})

        def send(cmd):
            cid = f"c{time.time_ns()}"
            doc = C.encrypt(cmd, gk)
            bus.put(f"gcmd/{gid}/{cid}", doc)
            RL.guest_handle(gid, cid, doc)
            r = bus.get(f"g/{gid}/result/{cid}")
            return C.decrypt(r, gk) if r else None

        forbidden = ["approve", "approval_close", "talk", "task", "sys_kill", "open_url", "show_path", "night_add", "monitors",
                     "pair_add", "unpair", "share_create", "shares", "share_set", "share_revoke"]
        ran.clear()
        fr = {op: send({"op": op, "session": "accordo-01", "arg": "x"}) for op in forbidden}
        fr["prompt master"] = send({"op": "prompt", "session": "master", "arg": "x"})
        res["operazioni_vietate_rifiutate"] = all(r and r["ok"] is False for r in fr.values()) and not ran
        detail["vietate_eseguite"] = [k for k, r in fr.items() if not r or r["ok"]] + [str(x[:2]) for x in ran]
        ran.clear()
        ex = [send({"op": "launch", "arg": a}) for a in (str(folder / ".." / "altro"), "/etc", str(folder / "link-fuori"))]
        ex.append(send({"op": "file", "session": "accordo-01", "arg": str(outside)}))
        ex.append(send({"op": "prompt", "session": "altro", "arg": "x"}))
        res["uscita_cartella_rifiutata"] = all(r and r["ok"] is False for r in ex) and not ran
        # cap with stop: usage over the cap → refused, the maintainer alerted on his topic
        ran.clear()
        reg = RL.guest_registry()
        for s in reg["shares"]:
            if s["gid"] == gid:
                s["_usage"] = 12.0
        RL.guest_registry_write(reg)
        n1 = len(fcm)
        cap = send({"op": "prompt", "session": "accordo-01", "arg": "x"})
        alert = [f for f in fcm[n1:] if f["topic"] == "watch" and f["data"].get("kind") == "guest"]
        RL.guest_set("Ospite di prova", {"at_cap": "avviso"})
        cap_warn = send({"op": "prompt", "session": "accordo-01", "arg": "x"})
        res["tetto_stop"] = bool(cap and cap["ok"] is False and alert and cap_warn and cap_warn["ok"]
                                 and [x[0] for x in ran] == ["talk"])
        reg = RL.guest_registry()
        for s in reg["shares"]:
            s.pop("_usage", None)
        RL.guest_registry_write(reg)
        # expiry
        ran.clear()
        RL.guest_set("Ospite di prova", {"expires": time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400))})
        expd = send({"op": "prompt", "session": "accordo-01", "arg": "x"})
        RL.guest_set("Ospite di prova", {"expires": time.strftime("%Y-%m-%d", time.localtime(time.time() + 86400))})
        alive = send({"op": "prompt", "session": "accordo-01", "arg": "x"})
        res["scadenza"] = bool(expd and expd["ok"] is False and alive and alive["ok"] and len(ran) == 1)
        # revoke: the channel goes, a command already queued does not run
        ran.clear()
        queued = C.encrypt({"op": "prompt", "session": "accordo-01", "arg": "x"}, gk)
        bus.put(f"gcmd/{gid}/tardi", queued)
        RL.guest_revoke("Ospite di prova")
        after = RL.guest_handle(gid, "tardi", queued)
        res["revoca_immediata"] = (bus.get(f"g/{gid}") is None and bus.get(f"gcmd/{gid}") is None and after is None
                                   and not ran and RL.guest_key(gid) is None)
        res["chiave_maintainer_invariata"] = res["chiave_maintainer_invariata"] and (fp(), json.dumps(bus.get("allowed"), sort_keys=True)) == maint_before
    except Exception as e:   # noqa: BLE001 — the report says where it stopped
        detail["errore"] = f"{e.__class__.__name__}: {e}"
    finally:
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(tmp, ignore_errors=True)
    ok = all(res.values())
    if as_json:
        print(json.dumps({"ok": ok, **res, "dettagli": detail}, ensure_ascii=False, indent=2))
    else:
        for k, v in res.items():
            print(f"  {'OK ' if v else 'NO '} {k}")
        if detail.get("errore"):
            print(detail["errore"])
        print(M("share.selftest_relay_ok") if ok else M("share.selftest_relay_ko"))
    return 0 if ok else 1


def main(av):
    if av[:2] == ["selftest", "relay"]:
        return selftest_relay(as_json="--json" in av)
    if av[:1] == ["list"]:
        return cmd_list(av[1:])
    if av[:1] == ["set"]:
        return cmd_set(av[1:])
    if av[:1] in (["revoke"], ["togli"]):
        return cmd_revoke(av[1:])
    if av and not av[0].startswith("-"):
        return cmd_create(av)
    print(M("share.usage"), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
