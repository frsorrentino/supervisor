#!/usr/bin/env python3
"""Un monitoraggio senza valori nuovi da troppo tempo si dichiara fermo e avvisa una volta sola (28/12/2026,
supervisor-monitor-fermi-28-12, contratto 1.190). Tutto in una cartella temporanea, orologio finto (CM_MONITOR_NOW).

MF1 fermo oltre il doppio di `every`, non prima; mai sotto un'ora; senza `every`, con uno che non si capisce, d'esempio o
    senza valori: mai
MF2 da fermo: stale, stale_since, watch, la frase di supervisor al posto dell'altra, niente variazione ne' soglie; show, list, line
MF3 --late: la tolleranza si somma; 0 la toglie; una durata sbagliata e' rifiutata
MF4 le ore a PC spento o sospeso non contano, ne' quelle passate ne' la coda prima del primo giro della guardia
MF5 la guardia: prova una volta l'aggiornamento; arriva un valore → nessun avviso
MF6 non arriva → UNA voce sola in Bacheca, non torna ai giri dopo ne' se la si toglie; esce quando i valori tornano; alla
    fermata dopo una voce nuova
MF7 la voce di una soglia esce quando il valore e' vecchio
MF8 un aggiornamento che esce con 0 senza valori lo dice; con un valore no
"""
import datetime as dt
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(tmp / "state"), "accounts": {"p": {"config_dir": str(tmp / ".claude")}}, "default_account": "p",
                           "workspace": {"root": str(tmp)}, "relay": {"dir": str(tmp / "relay"), "web_app_url": "https://app.example.test"}}))
ENV = {"PATH": os.environ["PATH"], "HOME": str(tmp), "CM_HOME": str(tmp), "CC_SUPERVISOR_CONFIG": str(cfg), "CM_MONITORS": str(tmp / "monitors"),
       "CM_SUGGESTIONS": str(tmp / "suggestions.json"), "CM_RELAY_NO_PUSH": "1", "TZ": "Europe/Rome", "LANG": "C.UTF-8"}
os.environ["TZ"] = "Europe/Rome"
time.tzset()
D0 = int(dt.datetime(2026, 12, 9, 6, 47).timestamp())
H, D = 3600, 86400
CLI = str(T.SCRIPTS / "supervisor")


def mo(*a, now=D0):
    return subprocess.run([CLI, "monitor", *a], capture_output=True, text=True, env=dict(ENV, CM_MONITOR_NOW=str(now)), timeout=60)


def show(mid, now):
    return json.loads(mo("show", mid, "--json", now=now).stdout)


def new(mid, *a, at=D0, value="165"):
    mo("add", mid, "--title", mid.capitalize(), "--form", "line", "--unit", "utenti", *a)
    if value is not None:
        mo("point", mid, value, "--ts", str(at))


def board():
    try:
        return [x for x in json.loads((tmp / "suggestions.json").read_text())["items"]]
    except (OSError, ValueError):
        return []


def stops():
    return [x for x in board() if x["key"].startswith("monitor-stale:")]


def idle(mid):
    return T.wait_until(lambda: json.loads((tmp / "monitors" / mid / "refresh.json").read_text()).get("state") != "running", 20)


# MF1
new("negozio", "--every", "1d")
new("svelto", "--every", "10m")
new("libero")
new("strano", "--every", "quando capita")
new("finto", "--every", "1h", "--example")
new("vuoto", "--every", "1h", value=None)
T.check("MF1 supervisor-monitor-fermi-28-12: stopped past twice `every`, not before", show("negozio", D0 + 2 * D)["stale"] is False and show("negozio", D0 + 2 * D + 60)["stale"] is True, "")
T.check("MF1 never before an hour", show("svelto", D0 + H)["stale"] is False and show("svelto", D0 + H + 60)["stale"] is True, "")
T.check("MF1 no every, one that cannot be read, an example, no values → never stopped, and both fields are there",
        all(show(m, D0 + 90 * D)["stale"] is False and show(m, D0 + 90 * D)["stale_since"] is None for m in ("libero", "strano", "finto", "vuoto")), "")

# MF2
mo("point", "negozio", "154", "--ts", str(D0 - 7 * D))
mo("verdict", "negozio", "Settimana in crescita: 165 utenti")
mo("alert", "negozio", "--above", "160")
ok2, c2 = show("negozio", D0 + H), show("negozio", D0 + 19 * D)
T.check("MF2 while it works: the collector's sentence, the delta, the threshold", ok2["verdict"].startswith("Settimana") and ok2["delta"] and len(ok2["hits"]) == 1 and ok2["stale"] is False, str(ok2)[:300])
T.check("MF2 stopped: «Fermo dal 9/12, ultimo valore 165 utenti» in place of it, since the last value, to watch, no delta, no threshold",
        c2["verdict"] == "Fermo dal 9/12, ultimo valore 165 utenti" and c2["stale"] is True and c2["stale_since"] == D0 and c2["status"] == "watch"
        and c2["delta"] is None and c2["delta_pct"] is None and c2["hits"] == [] and c2["value"] == "165 utenti" and len(c2["alerts"]) == 1, str(c2)[:500])
l2 = json.loads(mo("list", "--json", now=D0 + 19 * D).stdout)["items"]
T.check("MF2 every item of list --json has stale; list and line say it", all("stale" in x and "stale_since" in x for x in l2)
        and "Fermo dal 9/12" in mo("list", now=D0 + 19 * D).stdout and "Fermo dal 9/12" in mo("line", "negozio", now=D0 + 19 * D).stdout, "")

# MF3
new("tardi", "--every", "1d", "--late", "3d")
r3 = mo("set", "tardi", "--late", "presto")
T.check("MF3 --late 3d: 64 hours, and up to five days, are normal; then stopped", show("tardi", D0 + 64 * H)["stale"] is False and show("tardi", D0 + 5 * D)["stale"] is False
        and show("tardi", D0 + 5 * D + 60)["stale"] is True, "")
T.check("MF3 a length of time that cannot be read is refused, nothing written", r3.returncode == 2 and show("tardi", D0 + 64 * H)["stale"] is False, r3.stderr)
mo("set", "tardi", "--late", "0")
T.check("MF3 --late 0 removes it", show("tardi", D0 + 64 * H)["stale"] is True, "")
for m in ("svelto", "libero", "strano", "finto", "vuoto", "tardi", "negozio"):
    mo("remove", m)

# MF4: la guardia gira fino a un'ora dopo il valore, poi il PC resta spento cinque giorni
A = D0 + 60 * D
new("acceso", "--every", "1d", at=A)
for i in range(0, 13):
    mo("stale-check", now=A + i * 300)
back = A + H + 5 * D
T.check("MF4 just switched on, before the first pass of the guard: not stopped", show("acceso", back)["stale"] is False, "")
mo("stale-check", now=back)
T.check("MF4 five days switched off do not count: not stopped, no notice", show("acceso", back + 60)["stale"] is False and stops() == [], str(stops()))
# la guardia ha girato ogni 5 minuti fin qui
(tmp / "monitors" / "acceso.json").write_text(json.dumps(dict(json.loads((tmp / "monitors" / "acceso.json").read_text()), last=back + 47 * H)))
T.check("MF4 then the hours switched on do: stopped after twice every of them", show("acceso", back + 47 * H - 60)["stale"] is False and show("acceso", back + 47 * H + 300)["stale"] is True, "")
mo("remove", "acceso")
(tmp / "monitors" / "acceso.json").unlink()


def guard(now):
    """Un giro della guardia; il PC e' sempre stato acceso."""
    f = tmp / "monitors" / "acceso.json"
    if f.exists():
        f.write_text(json.dumps({"last": now - 300, "off": []}))
    return mo("stale-check", now=now).stdout


# MF5
E = D0 + 100 * D
S5 = E + 3 * D
runs = tmp / "giri"
new("ripreso", "--every", "1d", "--refresh", f"echo x >> {runs}; {CLI} monitor point ripreso 170 --ts {S5}", at=E)
g5 = guard(S5)
idle("ripreso")
c5 = show("ripreso", S5 + 300)
g5b = guard(S5 + 300)
T.check("MF5 stopped with a refresh: the guard runs it once; a value arrives → no notice, back to normal", "provo" in g5 and runs.read_text() == "x\n" and c5["stale"] is False
        and stops() == [] and g5b == "" and not (tmp / "monitors" / "ripreso" / "stale.json").exists(), g5 + g5b)

# MF6
runs.write_text("")
new("muto", "--every", "1d", "--refresh", f"echo x >> {runs}; echo aggiornato", at=S5)
S6 = S5 + 3 * D
mo("remove", "ripreso")
guard(S6)
first = stops()
idle("muto")
guard(S6 + 300)
one = stops()
for i in range(2, 6):
    guard(S6 + 300 * i)
T.check("MF6 no value arrives: nothing while it is tried, then one item with the sentence, the link and what the refresh said; the refresh ran once",
        first == [] and len(one) == 1 and one[0]["text"].startswith("Muto: Fermo dal") and one[0]["kind"] == "monitor" and one[0]["link"].endswith("/#/monitor/muto")
        and "nessun valore nuovo — aggiornato" in one[0]["prompt"] and [x["id"] for x in stops()] == [one[0]["id"]] and runs.read_text() == "x\n", str(one) + runs.read_text())
s = json.loads((tmp / "suggestions.json").read_text())
s["items"] = []
(tmp / "suggestions.json").write_text(json.dumps(s))
guard(S6 + 3000)
T.check("MF6 closed by the person: it does not come back for the same stop", stops() == [], str(stops()))
new_at = S6 + 4 * D
mo("point", "muto", "171", "--ts", str(new_at), now=new_at)
T.check("MF6 values are back: normal by itself", show("muto", new_at + H)["stale"] is False and not (tmp / "monitors" / "muto" / "stale.json").exists(), "")
guard(new_at + 3 * D)
idle("muto")
guard(new_at + 3 * D + 300)
again = stops()
mo("point", "muto", "172", "--ts", str(new_at + 4 * D), now=new_at + 4 * D)
T.check("MF6 the next stop has its own notice, and it leaves when a value arrives", len(again) == 1 and stops() == [], str(again))
mo("remove", "muto")

# MF7
F = D0 + 200 * D
new("soglia", "--every", "1d", at=F, value="10")
mo("alert", "soglia", "--below", "50", now=F)
before7 = [x["key"] for x in board()]
guard(F + 3 * D)
after7 = [x["key"] for x in board()]
mo("remove", "soglia")
T.check("MF7 the item of a threshold on an old value leaves, the stop one is there (no refresh to try); removing the monitor closes it", before7 == ["monitor:soglia"]
        and after7 == ["monitor-stale:soglia"] and board() == [], f"{before7} {after7}")

# MF8
new("zero", "--refresh", "echo fatto", "--refresh-min-interval", "0")
new("uno", "--refresh", f"{CLI} monitor point uno 7 >/dev/null; echo fatto", "--refresh-min-interval", "0")
r8, r8b = mo("refresh", "zero", "--wait"), mo("refresh", "uno", "--wait")
T.check("MF8 a refresh that exits 0 without a value says so, not «aggiornato»; with a value as before", r8.returncode == 0 and r8.stdout.strip() == "zero: nessun valore nuovo — fatto"
        and show("zero", D0)["refresh"]["message"] == "nessun valore nuovo — fatto" and r8b.stdout.strip() == "uno: aggiornato — fatto", r8.stdout + r8b.stdout)
T.rm(tmp)
T.finish()
