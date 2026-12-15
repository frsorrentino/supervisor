#!/usr/bin/env python3
"""sessions[].w7_share in /state (contratto 1.178, 15/12/2026, home affectUI dell'app): i punti della quota settimanale
del suo account consumati dalla sessione dal rinnovo, subagenti compresi, dalla stessa lettura delle trascrizioni di
w7_origins (cm-quota --json, settimana_origini.sessioni_punti).

W1 una sessione di questo PC con la lettura finita: w7_share = i suoi punti; senza consumo dal rinnovo 0.0
W2 assente (null per l'app) con la lettura a meta', su un altro host, senza session_id, per un account senza origini
W3 la fixture w7-share-sample.json (quota e tre sessioni) e' quello che build_quota e build_session danno
"""
import importlib.util
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "accounts": {"personale": {"config_dir": str(tmp / ".claude")}}}))
os.environ.update({"CC_SUPERVISOR_CONFIG": str(cfg), "HOME": str(tmp), "CM_HOME": str(tmp)})
_spec = importlib.util.spec_from_file_location("cm_relay_state", T.SCRIPTS / "cm-relay-state.py")
S = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(S)


def quota(completo=True):
    return {"personale": {"stato": "ok", "settimana_pct": 30.0,
                          "settimana_origini": {"sessioni": 7.3, "automazioni": 15.7, "richieste": 7.0, "completo": completo,
                                                "sessioni_punti": {"sidA": 23.9, "sidB": 6.1}}}}


def row(**kw):
    r = {"session_id": "sidA", "tmux": "alfa", "name": "alfa", "account": "personale", "status": "idle", "cwd": str(tmp / "ws" / "a")}
    r.update(kw)
    return r


def share(r, q):
    return S.build_session(r, {"quota": q}).get("w7_share", "ABSENT")


T.check("W1 a session of this PC, the reading finished: w7_share = its points of the weekly quota",
        share(row(), quota()) == 23.9 and share(row(session_id="sidB", tmux="beta", name="beta"), quota()) == 6.1,
        str(share(row(), quota())))
T.check("W1 a session with nothing since the reset: 0.0, not absent",
        share(row(session_id="sidC", tmux="gamma", name="gamma"), quota()) == 0.0, str(share(row(session_id="sidC"), quota())))
T.check("W2 absent with the reading not finished, on another host, without session_id, for an account without origins",
        share(row(), quota(completo=False)) == "ABSENT" and share(row(host="win"), quota()) == "ABSENT"
        and share(row(session_id=None), quota()) == "ABSENT" and share(row(account="altro"), quota()) == "ABSENT"
        and share(row(), {}) == "ABSENT" and share(row(), None) == "ABSENT",
        f"{share(row(), quota(completo=False))} {share(row(host='win'), quota())} {share(row(account='altro'), quota())}")
T.check("W1 host «local» counts as this PC",
        share(row(host="local"), quota()) == 23.9, str(share(row(host="local"), quota())))

Q3 = {"personale": dict(quota()["personale"], reset_settimanale=1797300000, cinque_ore_pct=12, reset_cinque_ore=1797200000)}
R3 = [row(started_at=1797090000000), row(session_id="sidC", tmux="gamma", name="gamma", started_at=1797090000000),
      row(session_id="sidW", tmux="bluey", name="win:bluey", host="win", started_at=1797090000000)]
got = {"quota": {"personale": {k: v for k, v in S.build_quota(Q3)["personale"].items() if k in ("w7", "reset_w7", "w7_origins")}},
       "sessions": [{k: v for k, v in S.build_session(r, {"quota": Q3}).items() if k in ("id", "name", "account", "w7_share")} for r in R3]}
fx = json.loads((T.ROOT / "tests" / "fixtures" / "relay" / "w7-share-sample.json").read_text())
T.check("W3 the fixture w7-share-sample.json is what build_quota and build_session give (w7, w7_origins; id, name, account, w7_share)",
        fx == got, json.dumps(got))

T.rm(str(tmp))
T.finish()
