#!/usr/bin/env python3
"""L'ok di una scheda dice quello che la persona ha visto (24/12/2026, supervisor-schede-ok-24-12, contratto 1.182).

Il 23/12 due schede dello stesso compito hanno detto il falso. Alle 14:55 un sì senza opzioni e' arrivato alla sessione con
«scelta: …», la risposta data tre ore prima a un'altra scheda. Nella stessa scheda, un compito dichiarato con --also non ha
ricevuto l'ok: la voce di `attese` che l'app mostra non lo elencava in un modo leggibile, e nessuno l'ha detto a chi aspettava.

SK1 una scheda con scelta, poi una senza opzioni sullo stesso compito: il via alla sessione e la riga alla master non portano la
    scelta vecchia; la prima scheda porta la sua
SK2 una seconda scelta sullo stesso compito porta la sua etichetta, non quella di prima
SK3 `attese`: also = [{task, short, title}], null senza --also; il tasto «Approva» non porta also (lo aggiunge l'app che l'ha mostrato)
SK4 l'app che manda l'elenco mostrato: l'ok passa ai compiti dichiarati e il via non avvisa di niente
SK5 l'ok senza elenco (app vecchia, orologio): vale per il padre solo, e il via alla sessione dice per quali compiti non vale
SK6 op suggestion: accept su una voce di scelta e' rifiutato con le opzioni, la voce resta; choose passa
SK7 il contratto 1.182 e la fixture con also pieno
"""
import importlib.util
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
proj, home, state_dir = tmp / "proj", tmp / "home", tmp / "state"
for d in (proj, home, state_dir):
    d.mkdir()
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(state_dir), "accounts": {"personal": {"config_dir": str(home / ".claude")}},
                           "default_account": "personal", "workspace": {"root": str(tmp), "root_session_name": "master"},
                           "relay": {"dir": str(tmp / "relay")}}))
fake_cm = tmp / "fake-cm"
fake_cm.write_text("#!/bin/sh\nexit 0\n")
fake_cm.chmod(0o755)
ENV = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "TMUX", "TMUX_PANE", "CM_APPROVE_VIA", "CM_RELAY_CM")}
ENV.update({"CM_TASKS_DB": str(tmp / "tasks.db"), "CC_SUPERVISOR_CONFIG": str(cfg), "HOME": str(home), "CM_HOME": str(home),
            "CM_TASK_TALK_BIN": str(fake_cm), "CM_SUGGESTIONS": str(tmp / "suggestions.json")})
for k in ("CLAUDECODE", "TMUX", "TMUX_PANE", "CM_APPROVE_VIA", "CM_RELAY_CM"):
    os.environ.pop(k, None)
os.environ.update(ENV)
CLI = str(T.SCRIPTS / "supervisor")


def load(n):
    sp = importlib.util.spec_from_file_location(n.replace("-", "_") + "_sk", T.SCRIPTS / f"{n}.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def cm(*args, stdin=None):
    return T.cli_or_device(CLI, args, ENV, stdin)


def add(tid, title):
    c = {"schema_version": 1, "task": {"id": tid, "title": title, "short": title[:28], "plan": "un piano", "where": {"project": str(proj), "session": "negozio", "host": "local", "account": None},
                                       "check": {"cmd": "true", "cwd": None, "timeout_s": 30}, "perimeter": ["src/**"], "lane": "open", "depends_on": [], "route": "session",
                                       "hold": False, "attempts_max": 3, "data_class": "internal", "requested_by": "test"}}
    rc, out = cm("add", "-", stdin=json.dumps(c))[:2]
    assert rc == 0, out


def card(tid, *extra):
    rc = cm("wait-ok", tid, "--consiglio", "va bene: prova", "--what", "pubblico?", "--where", "web", *extra)
    assert rc[0] == 0, rc


def oks(tid):
    return [a for a in json.loads(cm("show", tid, "--json")[1])["approvals"] if a["by_"] and a["what"] != "confirmed"]


RL = load("cm-relay")
AT = load("cm-attese")
SENT = []
RL.clear_needs_you = lambda s: None
_run = RL.run_cm
RL.run_cm = lambda *a, **k: (SENT.append(a), (0, "consegnato"))[1] if a and a[0] == "talk" else _run(*a, **k)


def tap(tid, **kw):
    """L'ok dal telefono, e i messaggi partiti: {nome: testo}."""
    SENT.clear()
    r = RL.execute(dict({"op": "approve", "arg": tid, "text": "ok", "device": "phone", "by": "telefono", "session": None}, **kw))
    if r[0]:
        T.wait_until(lambda: len([a for a in SENT if a[0] == "talk"]) >= 2, 20)
    return r, {a[1]: a[2] for a in SENT if a[0] == "talk"}


def item(tid):
    return next((a for a in AT.collect(state={}) if a.get("task") == tid), None)


# SK1, SK2
add("sk-mappe", "Mappe dei siti")
card("sk-mappe", "--option", "Tutti e 8|a|", "--option", "Solo 4|b|", "--consigliata", "1")
r1, m1 = tap("sk-mappe", choice="Tutti e 8")
T.check("SK1 a choice card: the go and the master's line carry its choice", r1[0] and all("scelta: Tutti e 8" in m1.get(n, "") for n in ("negozio", "master")), str((r1, m1)))
card("sk-mappe")
r2, m2 = tap("sk-mappe")
T.check("SK1 the next card of the same task has no options: neither message carries the old choice, the registry has none",
        r2[0] and len(m2) == 2 and not any("Tutti e 8" in t or "scelta" in t for t in m2.values()) and oks("sk-mappe")[-1]["choice"] is None, str((r2, m2)))
card("sk-mappe", "--option", "Tutti e 8|a|", "--option", "Solo 4|b|", "--consigliata", "1")
r3, m3 = tap("sk-mappe", choice="Solo 4")
T.check("SK2 a second choice carries its own label", r3[0] and "scelta: Solo 4" in m3.get("negozio", "") and "Tutti e 8" not in m3.get("negozio", ""), str((r3, m3)))

# SK3, SK4
add("sk-padre", "Mappa del portale")
add("sk-figlio", "Indirizzo nella mappa")
card("sk-padre")
T.check("SK3 without --also the item has also null", item("sk-padre") is not None and item("sk-padre").get("also") is None, str(item("sk-padre")))
card("sk-padre", "--also", "sk-figlio")
it = item("sk-padre") or {}
T.check("SK3 with --also the item lists the tasks with their names, for the app to show",
        it.get("also") == [{"task": "sk-figlio", "short": "Indirizzo nella mappa", "title": "Indirizzo nella mappa"}], str(it.get("also")))
T.check("SK3 the «Approva» button carries no also: only an app that showed the list may add it",
        [a["cmd"].get("also") for a in it.get("actions") or [] if a["cmd"].get("op") == "approve"] == [None], str(it.get("actions")))
r4, m4 = tap("sk-padre", also=["sk-figlio"])
T.check("SK4 the app sends the list it showed: the ok reaches the declared task, no warning in the go",
        r4[0] and len(oks("sk-figlio")) == 1 and "sk-figlio" not in m4.get("negozio", ""), str((r4, m4)))

# SK5
add("sk-padre2", "Mappa del museo")
add("sk-figlio2", "Orari del museo")
card("sk-padre2", "--also", "sk-figlio2")
r5, m5 = tap("sk-padre2")
T.check("SK5 an ok without the list approves the parent only, and the go says which task it does not cover",
        r5[0] and oks("sk-padre2") and not oks("sk-figlio2") and "sk-figlio2" in m5.get("negozio", "") and "NON vale" in m5.get("negozio", ""), str((r5, m5)))

# SK6
now = int(time.time())
sug = tmp / "suggestions.json"
sug.write_text(json.dumps({"items": [{"id": "s-aaaaaaaaaa", "kind": "choice", "key": "k", "text": "Quale effetto?", "prompt": "Tengo la {choice}", "options": ["A", "B"],
                                      "at": now, "expires_at": now + 3600, "rank": 3, "source": "master"}], "never": []}))
RL.relay_talk = lambda to, text, *o: (SENT.append(("relay_talk", to, text)), (0, ""))[1]
SENT.clear()
r6 = RL.execute({"op": "suggestion", "arg": "s-aaaaaaaaaa", "action": "accept", "device": "phone", "by": "telefono", "session": None})
left = [x["id"] for x in json.loads(sug.read_text())["items"]]
T.check("SK6 accept on a choice is refused and names the options; the item stays, nothing leaves",
        r6[0] is False and "A, B" in r6[1] and "{choice}" not in r6[1] and left == ["s-aaaaaaaaaa"] and not SENT, str((r6, left, SENT)))
r7 = RL.execute({"op": "suggestion", "arg": "s-aaaaaaaaaa", "action": "choose", "choice": "B", "device": "phone", "by": "telefono", "session": None})
T.check("SK6 choose on the same item still works", r7[0] and SENT and SENT[-1][2].endswith("Tengo la B") and not json.loads(sug.read_text())["items"], str((r7, SENT)))

# SK7
doc = (T.ROOT / "details" / "relay.md").read_text(encoding="utf-8")
fx = json.loads((T.ROOT / "tests" / "fixtures" / "relay" / "attese-rd-sample.json").read_text(encoding="utf-8"))
al = [a["also"] for a in fx["attese"]["items"] if a.get("also")] if isinstance(fx.get("attese"), dict) else []
T.check("SK7 details/relay.md has contract 1.182; the fixture has an ok card with also filled in",
        "Contract 1.182" in doc and al and all(sorted(x) == ["short", "task", "title"] for x in al[0]), str(al))

T.rm(str(tmp))
T.finish()
