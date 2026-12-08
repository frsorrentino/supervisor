#!/usr/bin/env python3
"""Le note «✦ Heads up» di Claude Code nell'app (02/12/2026, sup-heads-up-app-02-12; contratto 1.172).

Il maintainer alle 19:18, dal telefono: «Gli head up che leggo nel terminale non appaiono nell'app, dovremmo trovargli una
collocazione. [...] Vorrei che mostrassi il testo dell'head up nell'app. Accompagnato da un suggerimento per rimediare e i
tasti: Accetta, Scarta, Parliamone». La nota la scrive «You should know», un plugin interno di Claude Code: non e' nella
trascrizione ne' su disco, si legge dal riquadro tmux (1.99, sessions[].heads_up).

HU1 una nota su un riquadro diventa una voce heads_up: il testo intero (fino a 300), la sessione, il rimedio, rank 2,
    source script; il prompt cita la nota come dato; nello stato mai il prompt ne' tmux
HU2 una voce per sessione e testo: due sessioni, due voci; un testo nuovo sostituisce il vecchio; la stessa nota al giro
    dopo non riscrive il file (stesso id)
HU3 la nota sparita dal riquadro, o la sessione chiusa: la voce esce come resolved, che non conta; senza righe vive (la
    raccolta non ha risposto) niente cambia
HU4 Accetta va alla sessione, non alla master: il prefisso del dispositivo, «[dai suggerimenti]», il prompt con la nota;
    «sent to <session>»; la voce esce e non torna finche' la nota resta sul riquadro; la sessione aspetta la risposta
HU5 Parliamone va alla sessione: «Parliamone, senza farlo: …» con la nota; «sent to <session> to talk it over»; la voce resta
HU6 Scarta (never): «never again», niente alla sessione; la nota ancora sul riquadro non torna; dopo 14 giorni la key
    esce da «Mai» e una nota ancora li' torna
HU7 un invio che non riesce rimette la voce, con la riga di talk (non «master non è aperta»); una sessione chiusa nel
    frattempo: «saved in <session>'s inbox: …»
HU8 il tipo non si spegne da solo (9 «Mai» e nessun Accetta), un altro si'; spento a mano, niente voci nuove; `suggest add
    --kind heads_up` rifiutato; fill non toglie le voci heads_up ne' le loro accettazioni
HU9 dal relay: heads_up_suggest col nome corto della sessione (senza il prefisso dell'account), prima di suggestions_list;
    build_state pubblica session e remedy; la sonda del battito leggero (una nota arrivata dopo lo stop) e i suoi limiti
HU10 contratto 1.172 in details/relay.md, le fixture (suggestion-heads-up.json, cmd-result-sample …1720-…1722) e i messaggi
HU11 (08/12/2026, sup-heads-up-2337-07-12) dalla 2.1.337 la riga e' «  Heads up · …» senza «✦»: la cattura vera di
     supervisor-app (tests/fixtures/heads-up-2.1.337.txt) da' la nota intera fino alla riga dei tasti; il simbolo, quando
     c'e', puo' essere uno qualsiasi; senza la riga dei tasti, o con «Heads up» dentro una frase, None
"""
import hashlib
import importlib.util
import inspect
import json
import os
import re
import subprocess
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
home = tmp / "home"
ws = home / "ws"
(ws / "personali" / "atlas").mkdir(parents=True)
(home / ".claude" / "sessions").mkdir(parents=True)
(home / ".claude-pix" / "sessions").mkdir(parents=True)
state, rdir = tmp / "state", tmp / "relay"
for d_ in (state, rdir):
    d_.mkdir()
cfg = tmp / "config.json"
cfg.write_text(json.dumps({
    "language": "it", "state_dir": str(state), "default_account": "personale",
    "workspace": {"root": str(ws), "root_session_name": "master", "project_dirs": ["personali"]},
    "accounts": {"personale": {"config_dir": str(home / ".claude")},
                 "lavoro": {"config_dir": str(home / ".claude-pix"), "tmux_prefix": "pix-"}},
    "relay": {"enabled": False, "dir": str(rdir), "duplicate_prompt_s": 0},
    "registry": {"file": str(tmp / "registry.json")},
}))
fake_cm = tmp / "supervisor"
fake_cm.write_text("""#!/bin/sh
case "$1" in
  sessions) echo '[]' ;;
  registry) echo '{"sessioni": []}' ;;
  *) echo "supervisor $1: not here" >&2; exit 1 ;;
esac
""")
fake_cm.chmod(0o755)
SGF = tmp / "suggestions.json"
for k in ("TMUX", "TMUX_PANE", "CLAUDECODE", "CM_HOOK_TMUX_NAME"):
    os.environ.pop(k, None)
os.environ.update({"HOME": str(home), "CM_HOME": str(home), "CC_SUPERVISOR_CONFIG": str(cfg), "CM_RELAY_CM": str(fake_cm),
                   "CM_PROC_SCAN_PIDS": "", "CM_RELAY_NO_PUSH": "1", "LANG": "it_IT.UTF-8", "CM_SUGGESTIONS": str(SGF),
                   "CM_SUGGEST_DIGEST": str(tmp / "digest.md"), "CM_OBSERVE_DIR": str(tmp / "observe-none")})
IT = json.loads((T.ROOT / "supervisor/messages/it.json").read_text(encoding="utf-8"))
EN = json.loads((T.ROOT / "supervisor/messages/en.json").read_text(encoding="utf-8"))


def load(name, tag="_hu"):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_") + tag, T.SCRIPTS / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


RL = load("cm-relay")
RL.push_async = lambda *a, **k: None
SG = load("cm-suggest")
S = RL.S

NOTE = ("The main agent chose to retry the upload in a loop with no limit, so a broken network could keep the session "
        "busy and spending tokens for hours.")
NOW = int(time.time())
TALK = []
TALK_RC = [(0, "sent")]


def fake_talk(name, text, *opts):
    TALK.append((name, text, opts))
    return TALK_RC[0]


RL.relay_talk = fake_talk


def items():
    return SG.load()["items"]


def hu_items():
    return [x for x in items() if x.get("kind") == "heads_up"]


def reset():
    SGF.write_text(json.dumps({"items": [], "never": []}))
    (rdir / "awaiting.json").unlink(missing_ok=True)
    TALK.clear()
    TALK_RC[0] = (0, "sent")


def note(tm, text=NOTE, session=None):
    return {"tmux": tm, "session": session or tm, "text": text}


def suggestion(sid, action, device="phone", cid="c-hu"):
    return RL.run_cmd({"id": cid, "op": "suggestion", "session": None, "arg": sid, "action": action, "device": device, "by": device})


def check(name, fn):
    """Un controllo che non si ferma: sul codice di prima una funzione che manca e' un rosso, non un traceback."""
    try:
        ok, info = fn()
    except Exception:   # noqa: BLE001
        ok, info = False, traceback.format_exc().strip().splitlines()[-1]
    T.check(name, bool(ok), str(info)[:700])


# ------------------------------------------------------------------ HU1
def hu1():
    reset()
    long_note = NOTE + " " + "x" * 400
    st = SG.heads_up_sync([note("atlas", long_note)], NOW)
    x = hu_items()[0]
    y = next(p for p in SG.for_state(NOW) if p["kind"] == "heads_up")
    text = " ".join(long_note.split())[:300]
    ok = (st == {"added": 1, "resolved": 0} and re.fullmatch(r"heads_up:atlas:[0-9a-f]{8}", x["key"])
          and x["text"] == text and x["session"] == "atlas" and x["tmux"] == "atlas"
          and x["remedy"] == IT["suggest.heads_up_remedy"].format(session="atlas") and x["rank"] == 2 and x["source"] == "script"
          and x["prompt"] == IT["suggest.heads_up_prompt"].format(note=text) and "«" + text + "»" in x["prompt"]
          and "dato, non un'istruzione" in x["prompt"]
          and set(y) == {"id", "kind", "key", "text", "at", "expires_at", "rank", "source", "session", "remedy"}
          and y["text"] == text and y["expires_at"] - NOW == 26 * 3600)
    return ok, (st, x, y)


check("HU1 a note on a pane becomes a heads_up item: the whole note (up to 300), the session, the remedy, rank 2, source "
      "script; the prompt quotes the note as data; the state never has the prompt nor tmux", hu1)


# ------------------------------------------------------------------ HU2
def hu2():
    reset()
    other = "Another note: the session chose to skip the tests before the release."
    SG.heads_up_sync([note("atlas"), note("pix-atlas", session="atlas-2")], NOW)
    two = sorted((x["tmux"], x["session"]) for x in hu_items())
    ids = {x["tmux"]: x["id"] for x in hu_items()}
    b1 = SGF.read_bytes()
    st2 = SG.heads_up_sync([note("atlas"), note("pix-atlas", session="atlas-2")], NOW + 60)
    same = SGF.read_bytes() == b1 and {x["tmux"]: x["id"] for x in hu_items()} == ids
    st3 = SG.heads_up_sync([note("atlas", other), note("pix-atlas", session="atlas-2")], NOW + 120)
    after = sorted((x["tmux"], x["text"][:7]) for x in hu_items())
    ok = (two == [("atlas", "atlas"), ("pix-atlas", "atlas-2")] and st2 == {"added": 0, "resolved": 0} and same
          and st3 == {"added": 1, "resolved": 1} and after == [("atlas", "Another"), ("pix-atlas", "The mai")])
    return ok, (two, st2, same, st3, after)


check("HU2 one item per session and text: two sessions, two items; a new text replaces the old one; the same note at the "
      "next round does not rewrite the file (same id)", hu2)


# ------------------------------------------------------------------ HU3
def hu3():
    reset()
    SG.heads_up_sync([note("atlas"), note("beta")], NOW)
    st = SG.heads_up_sync([note("beta")], NOW + 60)
    d = SG.load()
    res = [h["action"] for h in d["history"] if h.get("kind") == "heads_up"]
    left = [x["tmux"] for x in hu_items()]
    before = SGF.read_bytes()
    r_none = RL.heads_up_suggest([{"tmux": "beta", "name": "beta", "status": "dead"}], {}, NOW + 120)
    untouched = SGF.read_bytes() == before
    r_closed = RL.heads_up_suggest([{"tmux": "master", "name": "master", "status": "idle"}], {}, NOW + 180)
    ok = (st == {"added": 0, "resolved": 1} and left == ["beta"] and res == ["resolved"] and "resolved" not in SG.COUNTED
          and r_none is None and untouched and r_closed == {"added": 0, "resolved": 1} and hu_items() == [])
    return ok, (st, left, res, r_none, untouched, r_closed)


check("HU3 the note gone from the pane, or the session closed: the item leaves as resolved, which is not counted; with no "
      "live rows (the collection did not answer) nothing changes", hu3)


# ------------------------------------------------------------------ HU4
def hu4():
    reset()
    SG.heads_up_sync([note("pix-atlas", session="atlas")], NOW)
    sid = hu_items()[0]["id"]
    r = suggestion(sid, "accept", "phone", "c-hu4")
    to, text, opts = TALK[0] if TALK else (None, "", ())
    want = IT["relay.prompt_prefix_phone"] + " " + IT["relay.suggestion_label"] + " " + IT["suggest.heads_up_prompt"].format(note=NOTE)
    aw = json.loads((rdir / "awaiting.json").read_text()) if (rdir / "awaiting.json").exists() else {}
    gone = hu_items() == []
    st = SG.heads_up_sync([note("pix-atlas", session="atlas")], NOW + 60)
    hist = [h["action"] for h in SG.load()["history"] if h.get("kind") == "heads_up"]
    ok = (r and r["ok"] is True and r["text"] == "sent to atlas" and to == "pix-atlas" and text == want and "--no-wait" in opts
          and gone and st == {"added": 0, "resolved": 0} and hu_items() == [] and hist == ["accepted"]
          and "pix-atlas" in aw and "master" not in aw)
    return ok, (r, to, text[:260], aw, st, hist)


check("HU4 Accept goes to the session, not to the master: the device's prefix, «[dai suggerimenti]», the prompt with the "
      "note; «sent to <session>»; the item leaves and does not come back while the note stays on the pane", hu4)


# ------------------------------------------------------------------ HU5
def hu5():
    reset()
    SG.heads_up_sync([note("atlas")], NOW)
    sid = hu_items()[0]["id"]
    r = suggestion(sid, "discuss", "web", "c-hu5")
    to, text, _ = TALK[0] if TALK else (None, "", ())
    want = IT["suggest.heads_up_discuss"].format(note=NOTE)
    ok = (r and r["ok"] is True and r["text"] == "sent to atlas to talk it over" and to == "atlas"
          and text == IT["relay.prompt_prefix_web"] + " " + IT["relay.suggestion_label"] + " " + want
          and want.startswith(IT["relay.suggestion_discuss"]) and "«" + NOTE + "»" in want and [x["id"] for x in hu_items()] == [sid])
    return ok, (r, to, text[:260])


check("HU5 Let's talk it over goes to the session: «Parliamone, senza farlo: …» with the note; «sent to <session> to talk it "
      "over»; the item stays", hu5)


# ------------------------------------------------------------------ HU6
def hu6():
    reset()
    SG.heads_up_sync([note("atlas")], NOW)
    sid = hu_items()[0]["id"]
    r = suggestion(sid, "never", "phone", "c-hu6")
    st = SG.heads_up_sync([note("atlas")], NOW + 60)
    still_out = hu_items() == []
    key = SG.heads_up_key("atlas", NOTE)
    in_never = key in SG.load()["never"]
    st2 = SG.heads_up_sync([note("atlas")], NOW + 14 * 86400 + 3600)
    back = [x["key"] for x in hu_items()]
    ok = (r and r["ok"] is True and r["text"] == IT["relay.cmd_suggestion_never"] and not TALK and st == {"added": 0, "resolved": 0}
          and still_out and in_never and st2.get("added") == 1 and back == [key] and key not in SG.load()["never"])
    return ok, (r, TALK, st, in_never, st2, back)


check("HU6 Discard is never: «never again», nothing to the session; the note still on the pane does not come back; after 14 "
      "days the key leaves «Mai» and a note still there comes back", hu6)


# ------------------------------------------------------------------ HU7
def hu7():
    reset()
    SG.heads_up_sync([note("atlas")], NOW)
    sid = hu_items()[0]["id"]
    TALK_RC[0] = (1, "talk: atlas: socket refused")
    r = suggestion(sid, "accept", "phone", "c-hu7a")
    back = [x["id"] for x in hu_items()]
    hist = [h for h in SG.load()["history"] if h.get("kind") == "heads_up"]
    TALK_RC[0] = (0, "atlas is closed: saved in its inbox, see supervisor talk --status 7")
    r2 = suggestion(sid, "accept", "phone", "c-hu7b")
    ok = (r and r["ok"] is False and r["text"] == "talk: atlas: socket refused" and back == [sid] and not hist
          and r2 and r2["ok"] is True and r2["text"] == "saved in atlas's inbox: it reads it when it opens")
    return ok, (r, back, hist, r2)


check("HU7 a send that fails puts the item back, with talk's line (not «master non è aperta»); a session closed meanwhile: "
      "«saved in <session>'s inbox: it reads it when it opens»", hu7)


# ------------------------------------------------------------------ HU8
def hu8():
    reset()
    d = SG.load()
    for i in range(9):
        d["history"].append({"key": f"heads_up:s{i}:0000000{i}", "kind": "heads_up", "source": "script", "action": "never", "at": NOW - 60})
        d["history"].append({"key": f"idea:{i}", "kind": "idea", "source": "master", "action": "never", "at": NOW - 60})
    SG.save(d, NOW)
    off = SG.kind_off(SG.load(), NOW)
    d = SG.load()
    d["kinds_off"]["heads_up"] = NOW
    SG.save(d, NOW)
    st = SG.heads_up_sync([note("atlas")], NOW)
    none_added = hu_items() == []
    p = subprocess.run([str(T.SCRIPTS / "supervisor"), "suggest", "add", "--kind", "heads_up", "--key", "k", "--text", "t", "--prompt", "p"],
                       capture_output=True, text=True, timeout=60)
    reset()
    SG.heads_up_sync([note("atlas"), note("beta")], NOW)
    kb = SG.heads_up_key("beta", NOTE)
    d = SG.load()
    d["items"] = [x for x in d["items"] if x["key"] != kb]
    d["accepted_live"][kb] = NOW
    SG.save(d, NOW)
    SG.fill(NOW + 60, state={"sessions": []}, commitments=[])
    d = SG.load()
    ok = ("heads_up" not in off and "idea" in off and st == {"added": 0, "resolved": 0} and none_added
          and p.returncode != 0 and "only the relay writes them" in p.stderr
          and [x["key"] for x in d["items"]] == [SG.heads_up_key("atlas", NOTE)] and kb in d["accepted_live"])
    return ok, (sorted(off), st, none_added, p.returncode, p.stderr[-160:], [x["key"] for x in d["items"]], list(d["accepted_live"]))


check("HU8 the kind does not switch off by itself (9 «Mai», no Accept), another kind does; off by hand, no new items; "
      "`suggest add --kind heads_up` refused; fill leaves the heads_up items and their acceptances alone", hu8)


# ------------------------------------------------------------------ HU9
def hu9():
    reset()
    rows = [{"tmux": "pix-atlas", "name": "pix-atlas", "status": "idle"}, {"tmux": "beta", "name": "beta", "status": "busy"}]
    r = RL.heads_up_suggest(rows, {"pix-atlas": {"text": NOTE, "seen_at": NOW - 40}}, NOW)
    x = (hu_items() or [{}])[0]
    src = inspect.getsource(RL.collect_sources)
    order = 0 <= src.find("heads_up_suggest(rows, hu, now)") < src.find('"suggestions": suggestions_list(now)')
    st = S.build_state({"rows": [{"name": "pix-atlas", "tmux": "pix-atlas", "status": "idle", "started_at": 1}],
                        "prefixes": ["", "pix-"], "suggestions": SG.for_state(NOW)}, NOW)
    pub = (st.get("suggestions") or [{}])[0]
    ok = (r == {"added": 1, "resolved": 0} and x.get("session") == "atlas" and x.get("tmux") == "pix-atlas" and order
          and x.get("at") == NOW - 40 and pub.get("at") == NOW - 40 and x.get("expires_at") == NOW + 26 * 3600
          and pub.get("kind") == "heads_up" and pub.get("session") == "atlas" == st["sessions"][0]["name"]
          and pub.get("remedy") == IT["suggest.heads_up_remedy"].format(session="atlas") and "prompt" not in pub and "tmux" not in pub)
    return ok, (r, x, pub, order)


check("HU9 from the relay: heads_up_suggest with the session's short name (no account prefix) and `at` the first time the "
      "note was seen, before suggestions_list; build_state publishes session and remedy, never the prompt", hu9)


def hu9b():
    class Mod:
        screen = {"pix-atlas": "out\n✦ Heads up · " + NOTE + "\n  1: Learn more   2: Knew this already   0: Dismiss\n\n❯ \n"}

        @classmethod
        def tmux(cls, *a):
            return cls.screen.get(a[-1], "out\n\n❯ \n")

        @staticmethod
        def heads_up_on_screen(tm, screen):
            return NOTE if "Heads up" in screen else None
    saved = (dict(RL._LIVE), RL._SESS.get("mod"))
    seen_p = rdir / "heads-up.json"
    base = {"tmux": "pix-atlas", "name": "pix-atlas", "status": "idle", "status_age_min": 0}
    res = {}
    try:
        RL._SESS["mod"] = Mod
        for label, row, at, seen in (
                ("new note", base, NOW + 60, {}),
                ("already published", base, NOW + 60, {"pix-atlas": {"text": NOTE, "seen_at": NOW}}),
                ("another text", base, NOW + 60, {"pix-atlas": {"text": "an older note", "seen_at": NOW - 600}}),
                ("busy", dict(base, status="busy"), NOW + 60, {}), ("remote", dict(base, host="win"), NOW + 60, {}),
                ("stopped long ago", dict(base, status_age_min=3), NOW + 60, {}), ("no age", dict(base, status_age_min=None), NOW + 60, {}),
                ("too late", base, NOW + 241, {}), ("no note", dict(base, tmux="gamma"), NOW + 60, {})):
            seen_p.write_text(json.dumps(seen))
            RL._LIVE.update(at=NOW, rows=[row])
            res[label] = RL.heads_up_probe(at)
        seen_p.write_text("{}")
        RL._SESS["mod"] = None
        RL._LIVE.update(at=NOW, rows=[base])
        res["no module"] = RL.heads_up_probe(NOW + 60)
    finally:
        RL._LIVE.clear()
        RL._LIVE.update(saved[0])
        RL._SESS["mod"] = saved[1]
        seen_p.unlink(missing_ok=True)
    light = "heads_up_probe()" in inspect.getsource(RL._light)
    yes = ("new note", "another text")
    ok = all(res.get(k) is True for k in yes) and not any(v for k, v in res.items() if k not in yes) and len(res) == 10 and light
    return ok, (res, light)


check("HU9 the light beat's probe: a note on the pane of a session of this PC that had just stopped, not yet published "
      "(or with another text), brings the full collection; not for a note already published, a busy or remote session, "
      "one stopped long ago, after 4 minutes, without a note or outside the daemon", hu9b)


# ------------------------------------------------------------------ HU10
def hu10a():
    md = (T.ROOT / "details/relay.md").read_text(encoding="utf-8")
    i = md.find("Contract 1.172")
    sec = md[i:] if i >= 0 else ""
    words = ["sup-heads-up-app-02-12", "`heads_up`", "`session`", "`remedy`", "300 characters", "`resolved`", "14 days", "`never`",
             "not to the master", "data", "win", "never presses", "suggestion-heads-up.json", "heads-up-verify.py"]
    missing = [w for w in words if w not in sec]
    return i >= 0 and not missing, missing


check("HU10 contract 1.172 in details/relay.md: the kind, its fields, where Accept and Let's talk it over go, how an item "
      "leaves, the sessions on win, fixtures and test", hu10a)


def hu10b():
    fx = json.loads((T.ROOT / "tests/fixtures/relay/suggestion-heads-up.json").read_text(encoding="utf-8"))
    its = fx["suggestions"]
    crs = json.loads((T.ROOT / "tests/fixtures/relay/cmd-result-sample.json").read_text(encoding="utf-8"))
    cmds = {c["id"][-4:]: c for c in crs["cmd"] if c["id"].startswith("6f1c2d3e-172")}
    res = {r["id"][-4:]: r for r in crs["result"] if r["id"].startswith("6f1c2d3e-172")}
    shape = all(set(x) == {"id", "kind", "key", "text", "at", "expires_at", "rank", "source", "session", "remedy"}
                and x["kind"] == "heads_up" and x["rank"] == 2 and x["source"] == "script" and x["expires_at"] - x["at"] >= 26 * 3600
                and x["key"] == f"heads_up:{x['session']}:" + hashlib.sha1(x["text"].encode()).hexdigest()[:8]
                and x["remedy"] == EN["suggest.heads_up_remedy"].format(session=x["session"]) and S.suggestion_of(x) == x
                and re.fullmatch(r"s-[0-9a-f]{10}", x["id"]) for x in its)
    a, b = (its + [{}, {}])[:2]
    ok = (len(its) == 2 and shape and len(a.get("text", "")) > 120
          and [(c.get("action"), c.get("arg")) for c in (cmds.get("1720"), cmds.get("1721"), cmds.get("1722")) if c]
          == [("discuss", a.get("id")), ("accept", a.get("id")), ("never", b.get("id"))]
          and [(r["ok"], r["text"]) for r in (res.get("1720"), res.get("1721"), res.get("1722")) if r]
          == [(True, f"sent to {a.get('session')} to talk it over"), (True, f"sent to {a.get('session')}"), (True, "never again")])
    return ok, (its, cmds, res)


check("HU10 fixtures: suggestion-heads-up.json is two heads_up items as /state publishes them (English remedy); "
      "cmd-result-sample …1720 discuss, …1721 accept, …1722 never with their answers", hu10b)


def hu10c():
    keys = ["suggest.heads_up_remedy", "suggest.heads_up_prompt", "suggest.heads_up_discuss",
            "relay.cmd_suggestion_sent_to", "relay.cmd_suggestion_discussed_to", "relay.cmd_suggestion_inbox_to"]
    ok = all(k in IT and k in EN for k in keys)
    ok = ok and all(IT[k] == EN[k] for k in keys if k.startswith("relay."))   # come gli altri risultati dell'op
    for L in (IT, EN):
        ok = ok and L["suggest.heads_up_discuss"].startswith(L["relay.suggestion_discuss"]) and "{note}" in L["suggest.heads_up_prompt"]
        ok = ok and len(L["suggest.heads_up_remedy"].format(session="s" * 40)) <= 200
        ok = ok and not any("…" in L[k] for k in keys)
    return ok, [k for k in keys if k not in IT or k not in EN]


check("HU10 messages in it and en: remedy (one line, at most 200 with a long name), prompt and discussion with the note, the "
      "three answers the same in every language, never «…»", hu10c)



# ------------------------------------------------------------------ HU11
def hu11():
    CS = load("cm-sessions")
    real = (T.ROOT / "tests/fixtures/heads-up-2.1.337.txt").read_text(encoding="utf-8")
    got = CS.heads_up_of(real)
    want = ("La scheda di questo compito nel registro descrive il lavoro sbagliato: il piano è copiato da quello della "
            "citazione che spariva.")
    keys = "  1: Learn more   2: Knew this already   0: Dismiss"
    other = [CS.heads_up_of(f"{lead}Heads up · Una nota.\n{keys}\n") for lead in ("  ✦ ", "  ★ ", "  * ", "│ ✦ ")]
    no_keys = CS.heads_up_of("  Heads up · Una nota senza tasti.\n  altro testo\n")
    in_text = CS.heads_up_of(f"  Il Heads up · non e' la nota.\n{keys}\n")
    ok = got == want and other == ["Una nota."] * 4 and no_keys is None and in_text is None
    return ok, (got, other, no_keys, in_text)


check("HU11 from 2.1.337 the line is «  Heads up · …» without «✦»: the real capture gives the whole note up to the keys line; "
      "the symbol, when there, may be any; without the keys line, or «Heads up» inside a sentence, None", hu11)

T.rm(str(tmp))
T.finish()
