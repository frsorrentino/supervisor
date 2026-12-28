#!/usr/bin/env python3
"""I dialoghi di Claude Code 2.1.355 dalle schermate vere (tests/fixtures/dialogs-2.1.355), il conto alla rovescia, l'urgenza e il
dialogo non riconosciuto nello stato del relay (22/12/2026, supervisor-permesso-footer-22-12, contratto 1.181).

DR1 permesso col piè nuovo e col vecchio, in ogni ordine e maiuscola; etichette a capo intere; il motivo nel corpo
DR2 conto alla rovescia: secondi letti, fuori dalla domanda
DR3 un testo qualsiasi che cita quelle parole non è un dialogo; il selettore di /model nemmeno
DR4 domande: intestazione «Ask · X», più domande, scelta multipla
DR5 stato: expires_at fermo fra due letture, urgent su domanda, voce ed evento, mai quieto; annunciata di nuovo se scatta dopo
DR6 stato: dialogo non riconosciuto → unreadable e testo chiaro, schermo salvato 0600, una riga nel ledger; non nei primi secondi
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
cfg.write_text(json.dumps({"language": "it", "state_dir": str(tmp / "s"), "accounts": {"personal": {"config_dir": str(tmp / "c")}}, "default_account": "personal",
                           "workspace": {"root": str(tmp)}, "relay": {"dir": str(tmp / "r")}}))
(tmp / "r").mkdir()
(tmp / "s").mkdir()
os.environ.update({"CC_SUPERVISOR_CONFIG": str(cfg), "HOME": str(tmp), "CM_HOME": str(tmp), "CM_TMUX_ARGS": f"-L nessuno-{os.getpid()}"})


def load(n):
    sp = importlib.util.spec_from_file_location(n.replace("-", "_"), T.SCRIPTS / f"{n}.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


A, RL = load("cm-answer"), load("cm-relay")
S = RL.S
fx = lambda n: (T.FIXTURES / "dialogs-2.1.355" / f"{n}.txt").read_text()  # noqa: E731
labels = lambda t: [o[1] for o in (A.parse(t) or ("", "", []))[2]]  # noqa: E731

bash, count = fx("bash"), fx("countdown")
d, b = A.parse(bash), A.dialog_body(bash)
T.check("DR1 the 2.1.355 permission dialog: four options, the wrapped one whole", d and d[1] == "Do you want to proceed?" and labels(bash)[0] == "Yes" and labels(bash)[3] == "No"
        and labels(bash)[1].endswith("commands in /tmp/demo/work"), str(d))
T.check("DR1 its body: description, command without the box, the reason apart", b and b["command"] == "rm -rf ocr/* && touch /etc/x" and b["description"] == "Prova"
        and b["reason"].startswith("*, ? and square"), str(b))
# supervisor-domanda-titolo-28-12: dal vero con 2.1.358, piu' domande in fila (tests/fixtures/dialogs-2.1.358)
f8 = {n: (T.FIXTURES / "dialogs-2.1.358" / f"{n}.txt").read_text() for n in ("fetch-1-di-3", "ricerca-1-di-3", "comando", "fetch-indirizzo-lungo", "fetch-stretta")}
b8 = {n: A.dialog_body(t) or {} for n, t in f8.items()}
T.check("DR6 supervisor-domanda-titolo-28-12: no words of the terminal in what is asked, with more questions in line", all(b8.values())
        and not any(w in json.dumps(b, ensure_ascii=False) for b in b8.values() for w in ("ctrl+x", " of 3", " of 2", "Fetch ", "Tool use", "│")), str(b8))
T.check("DR6 a page: the whole address first, then the request; also when the bar is only before the request, and when the address wraps",
        b8["fetch-1-di-3"]["command"] == "https://www.python.org/downloads/ — Elenca tutte le sezioni e sottosezioni con i link" and b8["fetch-1-di-3"]["description"] == ""
        and b8["fetch-stretta"]["command"].startswith("https://www.gnu.org/software/ — Elenca tutte") and b8["fetch-stretta"]["command"].endswith("e segnala quelle vuote")
        and b8["fetch-indirizzo-lungo"]["url"] == "https://www.regione.example.org/servizi/anagrafe/orari-e-sedi/elenco-completo-delle-sedi-territoriali?ordine=nome&pagina=1&formato=esteso", str(b8))
T.check("DR6 a search and a command", b8["ricerca-1-di-3"]["command"] == 'Web Search("orari anagrafe comune di Roma")' and b8["comando"]["command"] == "FOO=bar sh -c 'echo $FOO'"
        and b8["comando"]["description"] == "Print FOO env var via sh -c", str(b8))
RL.run_cm = lambda *a, **k: (0, json.dumps(b8["fetch-stretta"]))
w8 = [RL.permission_body("x", "WebFetch", i).get("what") for i in ({}, {"url": "https://www.gnu.org/software/"})]
T.check("DR6 the card: address and request, with or without the hook's input", w8 == [b8["fetch-stretta"]["command"]] * 2, str(w8))
long8 = f8["fetch-stretta"].replace(" │ in ordine", " │ riga in piu' della richiesta\n" * 20 + " │ in ordine")
T.check("DR6 a long request does not push the address out", (A.dialog_body(long8) or {}).get("url") == "https://www.gnu.org/software/", str(A.dialog_body(long8))[:300])
T.check("DR6 a line of text that begins like a title is not one", not A.DIALOG_TITLE.match("Fetch the list of 3 files") and not A.DIALOG_TITLE.match("Agent 2 of 3 is done"), "")

base = " Do you want to proceed?\n ❯ 1. Yes\n   2. No\n\n %s\n"
feet = ["Esc to cancel · Tab to amend", "tab to amend · esc to cancel", "ctrl+x r to report unwanted prompt · ESC TO CANCEL · Tab to amend", "tab to amend · ctrl+x r to report\n unwanted prompt · esc to cancel"]
T.check("DR1 every order, case and wrap of the footer", all(labels(base % f) == ["Yes", "No"] for f in feet), str([labels(base % f) for f in feet]))
d = A.parse(count)
T.check("DR2 the countdown is read (13 s) and stays out of the question, «↑ 11 more lines» out of the options", A.without_countdown(count)[1] == 13 and d and d[1] == "Do you want to proceed?"
        and labels(count) == ["Yes", "No"], str(d))
T.check("DR2 other spellings of the time", [A.without_countdown(f"⚠ Claude Code will automatically block this request in {x}, to avoid holding up an unattended session\n")[1] for x in ("1:05", "45s", "2m 10s")] == [65, 45, 130], "")
prose = [base % "press tab to amend · esc to cancel closes it, he said", base % "Il piè dice esc to cancel · tab to amend e poi altro", base % "tab to amend · esc to cancel\n\n────\n❯ \n────",
         bash.replace("❯", " "), "tab to amend · esc to cancel\n", fx("model")]
T.check("DR3 prose with those words, a dialog quoted above the prompt box, no cursor, /model: none is a question", [bool(A.parse(x)) for x in prose] == [False] * 6, str([bool(A.parse(x)) for x in prose]))
q1, q2, q3 = A.parse(fx("ask")), A.parse(fx("multi")), A.parse(fx("msel"))
T.check("DR4 «Ask · Colore»: header, question, descriptions, no fixed entry", q1 and q1[:2] == ("Colore", "Quale colore?") and [(o[1], o[3]) for o in q1[2]] == [("Rosso", "caldo"), ("Blu", "freddo")], str(q1))
T.check("DR4 more questions, and several choices", q2 and q2[0] == "Colore · Taglia" and len(q2[2]) == 2 and q3 and q3[0] == "Cose" and len(q3[2]) == 2, str(q2) + str(q3))

now = 1789210800
Q = lambda **k: {"tool": "Bash", "text": "Bash {}", "options": ["Yes", "No"], "asked_at": now - 30, "what": "Prova: rm", **k}  # noqa: E731
one, two = Q(readable=True, expires_in=40), Q(readable=True, expires_in=37)
RL.permission_state("demo", one, None, now)
RL.permission_state("demo", two, {"asked_at": now - 30, "expires_at": one["expires_at"]}, now + 2)
T.check("DR5 expires_at from the countdown, the same at the next reading", one["expires_at"] == now + 40 == two["expires_at"] and "readable" not in one and "expires_in" not in one, str((one, two)))
ROW = {"tmux": "demo", "name": "demo", "session_id": "sid", "account": "personal", "status": "waiting", "waiting": True, "cwd": str(tmp), "attached": True, "started": now - 900}


def state(q):
    return S.build_state({"rows": [dict(ROW)], "prefixes": (), "ledger": [], "questions": {"demo": q}}, now, fit=False)


calm, urg = state(Q()), state(dict(one))
s = urg["sessions"][0]
T.check("DR5 question and attention carry urgent and expires_at; without a countdown neither", s["question"]["urgent"] is True and s["question"]["expires_at"] == now + 40
        and urg["attention"][0]["urgent"] is True and "urgent" not in calm["sessions"][0]["question"], json.dumps(s["question"]))
for x in (calm, urg):
    x["sessions"][0]["at_pc"] = True
ev = [e for e in S.events_between(calm, urg, now)[0] if e["kind"] == "question"]
same = [e for e in S.events_between(urg, urg, now)[0] if e["kind"] == "question"]
T.check("DR5 the countdown appears later → announced once more, urgent, not quiet at the PC", len(ev) == 1 and ev[0].get("urgent") is True and "quiet" not in ev[0] and not same, str((ev, same)))

early, late = Q(options=[], readable=False), Q(options=[], readable=False)
early["asked_at"] = now - 2
RL.permission_state("demo", early, None, now)
RL.permission_state("demo", late, None, now)
RL.permission_state("demo", Q(options=[], readable=False), late | {"asked_at": now - 30}, now)
saved = tmp / "s" / "dialogo-non-riconosciuto.txt"
led = (tmp / "s" / "ledger.jsonl").read_text() if (tmp / "s" / "ledger.jsonl").exists() else ""
T.check("DR6 a dialog that waits and is not recognized: unreadable with a plain text, only after the first seconds", late.get("unreadable") is True and "non si riconosce" in late["text"] and "unreadable" not in early, str((late, early)))
T.check("DR6 the screen is saved 0600 and the ledger has one row", saved.exists() and oct(saved.stat().st_mode)[-3:] == "600" and led.count("dialog-unreadable") == 1, led)
u = state(late)
T.check("DR6 the state says it on the question and on the attention item", u["sessions"][0]["question"].get("unreadable") is True and u["attention"][0].get("unreadable") is True, json.dumps(u["sessions"][0]["question"]))
T.finish()
