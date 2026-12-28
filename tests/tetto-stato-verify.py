#!/usr/bin/env python3
"""I campi che cadono per ultimi quando lo stato supera il tetto (28/12/2026, supervisor-tool-note-tetto-22-12). Nomi inventati.

TS1 stato che non puo' rientrare: tool_note delle sessioni al lavoro e il corpo delle domande restano; il resto cade come prima
TS2 stato che rientra senza di loro: cadono, dopo tutto il resto
TS3 stato che rientra coi tagli di prima: restano, e lo stato e' sotto il tetto
TS4 la spesa e' limitata: al piu' 120 caratteri per nota e 600 per corpo; gli impegni non perdono niente in piu'
"""
import copy
import importlib.util
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

sp = importlib.util.spec_from_file_location("S", T.SCRIPTS / "cm-relay-state.py")
S = importlib.util.module_from_spec(sp)
sp.loader.exec_module(S)
NOW = 1798460000


def state(live=6, pad=0):
    """Uno stato vero (build_state): due sessioni al lavoro con la nota, una con una domanda di permesso, le altre ferme."""
    rows = [{"name": f"orto-{i}", "tmux": f"orto-{i}", "cwd": f"/w/orto-{i}", "status": "busy" if i < 2 else "waiting" if i == 2 else "idle", "waiting": i == 2,
             "account": "personal", "session_id": f"s{i}"} for i in range(live)]
    src = {"rows": rows, "tools": {"orto-0": "Bash make", "orto-1": "Bash make"}, "tool_notes": {"orto-0": "Provo la pompa", "orto-1": "Leggo il pozzo"},
           "questions": {"orto-2": {"tool": "Bash", "text": "Do you want to proceed?", "options": ["Yes", "No"], "asked_at": NOW - 60, "body": "Svuota la vasca grande", "what": "Svuota"}},
           "projects": [{"path": f"/w/p{i}", "name": f"p{i}", "account": "personal", "last_used": NOW - i} for i in range(12)]}
    st = S.build_state(src, NOW, fit=False)
    st["commitments"] = [{"task": f"c{i}", "title": "impegno " * 12, "next": "x" * pad} for i in range(5)]
    return st


full = state()
by = lambda st: {s["name"]: s for s in st["sessions"]}  # noqa: E731
note = lambda st: [by(st)[f"orto-{i}"]["tool_note"] for i in (0, 1)]  # noqa: E731
body = lambda st: (by(st)["orto-2"].get("question") or {}).get("body")  # noqa: E731
T.check("TS0 the state of the test has two notes and the text of a question", note(full) == ["Provo la pompa", "Leggo il pozzo"] and body(full) == "Svuota la vasca grande", str(note(full)) + str(body(full)))

over = S.fit_state(state(pad=3000), 8)
T.check("TS1 supervisor-tool-note-tetto-22-12: over the cap whatever is cut, the notes of the sessions at work and the text of the question stay; projects go as before",
        S.size_of(over) > 8192 and note(over) == note(full) and body(over) == body(full) and over["projects"] == [] and len(over["sessions"]) == 6, str(note(over)) + str(body(over)))

bare = S.fit_state(state(pad=3000), 8)
for s in bare["sessions"]:
    s["tool_note"] = None
    (s.get("question") or {}).pop("body", None)
edge = (S.size_of(bare) + S.PUBLISHED_AT_BYTES + 10) / 1024
last = S.fit_state(state(pad=3000), edge)
T.check("TS2 when the state fits only without them, they leave, after everything else", note(last) == [None, None] and body(last) is None and by(last)["orto-2"]["question"]["what"] == "Svuota"
        and last["projects"] == [] and S.size_of(last) <= edge * 1024, str(note(last)) + str(S.size_of(last)))

some = (S.size_of(full) - 200) / 1024
light = S.fit_state(copy.deepcopy(full), some)
T.check("TS3 when the earlier cuts are enough they stay and the state is under the cap", note(light) == note(full) and body(light) == body(full) and S.size_of(light) <= some * 1024
        and len(light["projects"]) < 12, f"{S.size_of(full)} {S.size_of(light)} {note(light)}")

T.check("TS4 what stays is small: a few hundred bytes here, and the commitments are the ones of before",
        0 < S.size_of(over) - S.size_of(bare) < 200 and over["commitments"] == bare["commitments"] and len(over["commitments"]) == 5 and S.BODY_MAX == 600, str(S.size_of(over) - S.size_of(bare)))
T.finish()
