#!/usr/bin/env python3
"""Il match bash di supervisor/observe/tool.json (sup-observe-smistamento-03-12, 04/12/2026).

Fra le 127 note nuove di claude-observe dal 02/11, alcune «certe» non erano di supervisor: `gh release view -R
frsorrentino/supervisor` (4af17592), `sed -n … scripts/cm-tasks.py` (21d37ff6). Il match di prima,
`(^|\\s|/)(supervisor|claude-master)(\\s|$)`, prendeva «supervisor» anche come ultima parte di un percorso o del nome
del repository, e `/scripts/cm-*.py` anche quando lo script era solo letto. Ora supervisor conta solo dove e' il
comando: all'inizio, dopo un separatore o uno spazio, o come …/bin/supervisor; uno script cm-* solo se e' eseguito.

OM1 i comandi di supervisor restano suoi, certi quando sono l'ultimo pezzo della riga
OM2 una riga composta col comando di supervisor non in fondo resta incerta
OM3 percorsi e nome del repository non sono supervisor: niente nota
OM4 uno script cm-* letto (sed, grep, cat) non e' supervisor; eseguito si'
"""
import importlib.util
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
os.environ["XDG_STATE_HOME"] = str(tmp / "state")
os.environ["CLAUDE_OBSERVE_CONFIG"] = str(tmp / "observe.json")
spec = importlib.util.spec_from_file_location("observe_copy", T.PLUGIN / "observe" / "observe.py")
OB = importlib.util.module_from_spec(spec)
spec.loader.exec_module(OB)


def who(cmd):
    hit = OB.tool_of("Bash", {"command": cmd})
    return None if not hit else ("certain" if hit[3] else "uncertain")


CERTAIN = [
    "supervisor task show sup-x-03-12",
    "supervisor --version",
    "timeout 55 supervisor talk master ciao --no-wait",
    "~/.local/bin/supervisor sessions --json",
    "S=sup-x supervisor task done sup-x",
    "cd ~/Desktop/workspaces/personali/supervisor && supervisor task released sup-x --repo frsorrentino/supervisor",
    "echo $(supervisor root)",
    "python3 ~/Desktop/workspaces/personali/supervisor/supervisor/scripts/cm-relay.py status",
    "bash /opt/supervisor/scripts/cm-launch.sh /tmp/p",
    "/opt/supervisor/scripts/cm-close.sh pix-x",
]
UNCERTAIN = [
    "supervisor task show sup-x --json | python3 -c 'import json,sys; json.load(sys.stdin)'",
    "cd /tmp && supervisor inbox --all 2>&1 | tail -3; grep -c x f",
]
NONE = [
    "gh release view v0.8.238 -R frsorrentino/supervisor --json name -q .name",
    "cd ~/Desktop/workspaces/personali/supervisor && git status --short",
    "git -C ~/Desktop/workspaces/personali/supervisor log --oneline -1",
    "cat ~/Desktop/workspaces/personali/supervisor/CHANGELOG.md | head -5",
    "ls ~/.claude/plugins/cache/supervisor-dev/supervisor/",
]
READ = [
    "sed -n 1,20p supervisor/scripts/cm-tasks.py",
    "grep -n def ~/Desktop/workspaces/personali/supervisor/supervisor/scripts/cm-relay.py",
    "wc -l /opt/supervisor/scripts/cm-launch.sh",
]

bad = [(c, who(c)) for c in CERTAIN if who(c) != "certain"]
T.check("OM1 supervisor's own commands stay supervisor's, certain when last in the line", not bad, bad)
bad = [(c, who(c)) for c in UNCERTAIN if who(c) != "uncertain"]
T.check("OM2 a compound line with supervisor not last stays uncertain", not bad, bad)
bad = [(c, who(c)) for c in NONE if who(c) is not None]
T.check("OM3 a path or the repository's name is not supervisor: no note", not bad, bad)
bad = [(c, who(c)) for c in READ if who(c) is not None]
T.check("OM4 a cm-* script that is only read is not supervisor (executed it is: OM1)", not bad, bad)
T.finish()
