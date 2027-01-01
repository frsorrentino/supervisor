#!/usr/bin/env python3
"""permesso_esplicito (02/11/2026, segnalazione del maintainer): una domanda di permesso dice cosa si approva. Il dialogo di
tests/fixtures/permission-dialog-real.txt e' lo schermo vero di Claude Code 2.1.316, con il percorso sostituito."""
import importlib.util
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import cm_test as T  # noqa: E402

tmp = Path(T.tmpdir())
cfg = tmp / "config.json"
cfg.write_text(json.dumps({"language": "it", "state_dir": str(tmp / "s"), "accounts": {"personal": {"config_dir": str(tmp / "c")}}, "default_account": "personal",
                           "workspace": {"root": str(tmp)}, "relay": {"dir": str(tmp / "r")}}))
(tmp / "r").mkdir()
os.environ.update({"CC_SUPERVISOR_CONFIG": str(cfg), "HOME": str(tmp), "CM_HOME": str(tmp)})


def load(n):
    sp = importlib.util.spec_from_file_location(n.replace("-", "_"), T.SCRIPTS / f"{n}.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


A, RL = load("cm-answer"), load("cm-relay")
S = RL.S
real = (T.ROOT / "tests/fixtures/permission-dialog-real.txt").read_text()
d = A.parse(real)
T.check("permesso_esplicito the real dialog's question stays the one line, the box does not leak into it", d and d[1] == "Do you want to proceed?", str(d and d[1]))
T.check("permesso_esplicito still four options on the real dialog", d and len(d[2]) == 4, str(d and d[2]))
b = A.dialog_body(real)
T.check("permesso_esplicito real dialog: the description", b and b["description"] == "Crea il file di prova", str(b))
T.check("permesso_esplicito real dialog: the command, whole across the wrapped lines", b and b["command"].startswith("touch /tmp/demo-work/") and b["command"].endswith("really/probe-x"), str(b))
T.check("permesso_esplicito real dialog: title and tip stay out", b and not any("Bash command" in x or "Tip:" in x for x in b["lines"]), str(b))
agent = (" Tool use\n\n   Agent(Review Task 5)\n   │ Launch a new agent\n\n │ Hook PreToolUse:Agent requires confirmation for this tool:\n"
         " │ cost checkpoint.\n\n Do you want to proceed?\n ❯ 1. Yes\n   2. No\n\n Esc to cancel · Tab to amend\n")
ba = A.dialog_body(agent)
T.check("permesso_esplicito Agent: command and description, the hook only in the body", ba and ba["command"] == "Agent(Review Task 5)" and ba["description"] == "Launch a new agent" and any("Hook" in x for x in ba["lines"]), str(ba))
T.check("permesso_esplicito a «☐» question has no body", A.dialog_body(" ☐ Scelta\n\n Quale?\n ❯ 1. A\n   2. B\n\n Enter to select · Esc to cancel\n") is None, "")

RL.run_cm = lambda *a, **k: (0, json.dumps(b))
p = RL.permission_body("x", "Bash", {})
T.check("permesso_esplicito from the screen: description first, then the command", p["what"].startswith("Crea il file di prova: touch "), str(p))
p = RL.permission_body("x", "Bash", {"command": "git push origin main", "description": "Publish the docs"})
T.check("permesso_esplicito the hook's input wins: it has the whole command", p["what"] == "Publish the docs: git push origin main", str(p))
p = RL.permission_body("x", "Workflow", {"description": "Review the release", "script": "export const meta"})
T.check("permesso_esplicito Workflow: description and script", p["what"].startswith("Review the release: export"), str(p))
T.check("permesso_esplicito AskUserQuestion has none", RL.permission_body("x", "AskUserQuestion", {"question": "q"}) == {}, "")
RL.run_cm = lambda *a, **k: (1, "")
T.check("permesso_esplicito nothing known: nothing invented", RL.permission_body("x", "Bash", {}) == {}, "")


def src(what="Publish: git push https://u:TOKEN=abc123secret@h", body="Publish\nTOKEN=abc123secret"):
    return {"host": "h", "root": str(tmp), "prefixes": [], "ledger": [],
            "rows": [{"name": "atlas", "tmux": "atlas", "pid": 1, "status": "busy", "waiting": True, "session_id": "S", "account": "personal", "cwd": str(tmp)}],
            "questions": {"atlas": {"tool": "Bash", "text": "Do you want to proceed?", "options": ["Yes", "No"], "asked_at": 100, "what": what, "body": body}}}


st = S.build_state(src(), 200)
q = next((x["question"] for x in st["sessions"] if x.get("question")), None)
T.check("permesso_esplicito /state: what and body, past the preview mask", q and q["what"].startswith("Publish: git push") and "abc123secret" not in q["what"] + q["body"], str(q))
T.check("permesso_esplicito the attention entry shows what is approved", st["attention"][0]["title"] == q["what"], str(st.get("attention")))
ev, _ = S.events_between({"sessions": []}, {"sessions": [dict(st["sessions"][0])], "quota": {}}, 200)
qe = [e for e in ev if e["kind"] == "question"]
T.check("permesso_esplicito the notification's text is what is approved, not the question", qe and qe[0]["body"] == q["what"] and "proceed" not in qe[0]["body"], str(qe))
# 28/12 (supervisor-tool-note-tetto-22-12): il corpo cade solo se cosi' lo stato rientra; altrimenti resta
_fit = lambda n: S.fit_state(json.loads(json.dumps(dict(st, pad="x" * n))))  # noqa: E731
_ok = lambda x: S.size_of(x) + S.PUBLISHED_AT_BYTES <= 8 * 1024  # noqa: E731
_cap = _fit(max(n for n in range(4000, 9000, 5) if _ok(_fit(n))))["sessions"][0]["question"]
T.check("permesso_esplicito at the cap: body dropped by fit_state, what kept", "body" not in _cap and _cap.get("what"), str(_cap))
_over = _fit(9000)["sessions"][0]["question"]
T.check("permesso_esplicito over the cap whatever is dropped: body stays", _over.get("body") and _over.get("what"), str(_over))
st2 = S.build_state(dict(src(), questions={"atlas": {"tool": "AskUserQuestion", "text": "Quale?", "options": ["A", "B"], "asked_at": 100}}), 200)
T.check("permesso_esplicito a plain question gains no field", "what" not in st2["sessions"][0]["question"] and "body" not in st2["sessions"][0]["question"], str(st2["sessions"][0]["question"]))
# 01/01/2027 (supervisor-domanda-mcp-resta-01-01): la domanda di un server MCP aperta nel terminale copre il permesso. Il relay scriveva
# dialog-unreadable e la scheda non diceva perche'; schermi di tests/fixtures/mcp-dialogs.txt
SCR = {x.split("\n", 1)[0]: x.split("\n", 1)[1] for x in (T.ROOT / "tests/fixtures/mcp-dialogs.txt").read_text().split("=== ")[1:]}
(tmp / "s/elicit").mkdir(parents=True, exist_ok=True)
(tmp / "s/elicit/e-1a2b.json").write_text(json.dumps({"id": "e-1a2b", "session": "atlas", "session_id": "S", "server": "deposito", "mode": "form", "fields": [], "asked_at": 50, "where": "terminal", "terminal_at": 170,
                                                     "expires_at": 90000, "message": "deposito recorded 1 error of its own tools. Send it?\nNothing leaves"}))


def coperto(schermo, name="atlas"):
    RL.run_cm = lambda *a, **k: (0, json.dumps({"readable": bool(A.parse(schermo))}))
    RL.pane_screen = lambda _n: schermo
    q = {"tool": "Bash", "text": "Bash {}", "options": [], "asked_at": 100, **RL.permission_body(name, "Bash", {"command": "touch prova-uno", "description": "Crea il file di prova"})}
    RL.permission_state(name, q, None, 200)
    return q


RL._load("cm-sessions")
q = coperto(SCR["coperto"])
T.check("permesso_coperto the card says which question covers the permission, and carries its id; what is approved stays",
        q.get("covered_by") == {"server": "deposito", "id": "e-1a2b"} and q.get("unreadable") is True and "«deposito recorded 1 error of its own tools. Send it?»" in q["text"] and q["what"] == "Crea il file di prova: touch prova-uno", str(q))
T.check("permesso_coperto it is not a dialog that supervisor does not recognize: no screen saved", not (tmp / "s/dialogo-non-riconosciuto.txt").exists(), "")
q2 = coperto(SCR["misto"])
T.check("permesso_coperto a question without a card (another one, or a form the phone cannot show): the server all the same, no id", q2.get("covered_by") == {"server": "deposito"} and "Which environment?" in q2["text"], str(q2))
spazio = SCR["misto"].replace("→ to expand", "space to toggle")
T.check("permesso_coperto the cursor on a yes/no of the form («space to toggle»): not a question of `supervisor answer`", A.parse(spazio) is None and coperto(spazio).get("covered_by") == {"server": "deposito"}, str(A.parse(spazio)))
st3 = S.build_state(dict(src(), questions={"atlas": dict(src()["questions"]["atlas"], **q)}), 200)
T.check("permesso_coperto /state: the question and the attention entry carry covered_by", st3["sessions"][0]["question"].get("covered_by") == q["covered_by"] and st3["attention"][0].get("covered_by") == q["covered_by"] and st3["sessions"][0]["question"]["text"] == q["text"], str(st3["attention"]))
RL.run_cm = lambda *a, **k: (1, "no question") if a[0] == "answer" else (0, "[]")
RL.last_sessions = lambda: {"atlas": {"question": dict(q)}}
no = RL.execute({"op": "answer", "session": "atlas", "arg": "1", "by": "phone-pixel8"})
T.check("permesso_coperto an answer to the permission from the phone is refused with that sentence", no == (False, q["text"]), str(no))
q = coperto(real)
T.check("permesso_coperto once the question is answered the permission is readable again", "covered_by" not in q and "unreadable" not in q, str(q))
_el = json.loads((T.ROOT / "tests/fixtures/relay/elicitation-terminal.json").read_text())
T.check("permesso_coperto the contract's sample has what the code sends", set(_el["session_question"]["covered_by"]) == {"server", "id"} and _el["elicitation"]["where"] == "terminal" and _el["elicitation"]["id"] == _el["session_question"]["covered_by"]["id"]
        and "Contract 1.200" in (T.ROOT / "details/relay.md").read_text(), "")
_fx = json.loads((T.ROOT / "tests/fixtures/relay/question-permission.json").read_text())
T.check("permesso_esplicito the contract's sample has what the code sends", {"what", "body"} <= set(_fx["session_question"]) and _fx["event"]["body"] == _fx["session_question"]["what"], "")
T.finish()
