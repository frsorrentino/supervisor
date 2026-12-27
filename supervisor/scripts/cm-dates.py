#!/usr/bin/env python3
"""supervisor dates — tutto quello che ha una data, dalla piu' vicina (27/12/2026, per il calendario del desktop).

  supervisor dates [--json]     i ricontrolli dei compiti in pausa, gli accessi che scadono, i suggerimenti con una scadenza

--json: [{at, all_day, text, who, source, id}]. `at` epoch in secondi, la mezzanotte locale con `all_day` true quando l'ora
non c'e'; `who` = `me` se tocca alla persona, `sessions` se ci pensano le sessioni; `source` = task | login | suggestion;
`id` = il compito, l'account, il suggerimento. Un suggerimento con due scadenze da' due voci con lo stesso id. Le date di
ieri e prima non ci sono. Sola lettura, niente rete: gli accessi sono quelli dell'ultima lettura della guardia.
"""
import datetime as dt
import importlib.util
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cm = _load("cm-config")
CFG = cm.load(warn=False)


def entry(at, text, who, source, id_):
    t = time.localtime(int(at))
    return {"at": int(at), "all_day": (t.tm_hour, t.tm_min, t.tm_sec) == (0, 0, 0), "text": " ".join(str(text).split()), "who": who, "source": source, "id": id_}


def from_tasks():
    """Le pause aperte con un ricontrollo. Una pausa che aspetta la persona tocca a lei, le altre alle sessioni."""
    tk = _load("cm-tasks")
    con = tk.connect()
    try:
        rows = con.execute("SELECT p.task, p.recheck, p.waits, t.title, t.contract FROM pauses p JOIN tasks t ON t.id=p.task WHERE p.resumed_at IS NULL "
                           "AND p.recheck IS NOT NULL AND t.state NOT IN ('done','cancelled','superseded','failed')").fetchall()
    finally:
        con.close()
    out = []
    for r in rows:
        try:
            c = json.loads(r["contract"] or "{}")
            c = c.get("task") if isinstance(c.get("task"), dict) else c
        except (ValueError, AttributeError):
            c = {}
        out.append(entry(r["recheck"], tk.short_of({"short": c.get("short"), "title": r["title"]}), "me" if r["waits"] == "person" else "sessions", "task", r["task"]))
    return out


def from_logins():
    p = _load("cm-login")._path()
    try:
        accs = json.loads(p.read_text()).get("accounts") or {} if p else {}
    except (OSError, ValueError, AttributeError):
        return []
    return [entry(a["expires_at"], cm.msg(CFG, "dates.login", account=a.get("label") or n), "me", "login", n) for n, a in accs.items() if a.get("expires_at")]


def from_suggestions():
    sg = _load("cm-suggest")
    return [entry(at, x["text"], "me", "suggestion", x["id"]) for x in sg.live(sg.load()["items"], int(time.time())) for at in x.get("due") or []]


def dates(now=None):
    start = dt.datetime.combine(dt.datetime.fromtimestamp(now or time.time()).date(), dt.time()).timestamp()
    out = from_tasks() + from_logins() + from_suggestions()
    return sorted((x for x in out if x["at"] >= start), key=lambda x: (x["at"], x["source"], x["id"]))


def main(argv):
    if [a for a in argv if a != "--json"]:
        print("usage: supervisor dates [--json]", file=sys.stderr)
        return 2
    items = dates()
    if "--json" in argv:
        print(json.dumps(items, ensure_ascii=False, indent=1))
        return 0
    for x in items:
        t = time.localtime(x["at"])
        print(f"{time.strftime('%d/%m/%Y' if x['all_day'] else '%d/%m/%Y %H:%M', t):<16}  {cm.msg(CFG, 'dates.who_' + x['who']):<8}  {x['text']}")
    if not items:
        print(cm.msg(CFG, "dates.none"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
