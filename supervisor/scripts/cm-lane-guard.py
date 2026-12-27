#!/usr/bin/env python3
"""Hook PreToolUse (Bash, Monitor): la guardia della corsia chiusa (fase 1, 03/10/2026).

Nega `git push`, `gh release create|upload|edit|delete`, `npm publish`, `claude plugin publish` e uno script
`release.sh` quando nella cartella del comando non c'e' un compito che li copre:
- un compito in corso (o con l'ok) di un piano con l'ok, senza `hold`, la cui cartella contiene quella del
  comando; oppure
- un compito con un ok registrato nella stessa cartella, non ancora chiuso.
La cartella del comando (09/10/2026) e' quella in cui gira davvero: dopo un `cd <dir>` della stessa catena
(`&&`, `;`, `||`, `|`, a capo) o con `git -C <dir> push`, relativa alla cartella di prima e con ~ espansa; senza,
la cartella della sessione. Un `cd` che non si sa leggere (una variabile, `cd -`) lascia una cartella che nessun
compito copre: negato, mai concesso per sbaglio. Con piu' comandi chiusi nella catena, li deve coprire tutti.
Non chiede un secondo ok: controlla soltanto. Spenta di default (`tasks.guard`), e senza registro non fa nulla:
in quei casi il comportamento e' quello di prima. Un errore della guardia non blocca mai il comando.
Sempre accesa, invece, la parte sui tasti (23/10/2026): `tmux send-keys` e `paste-buffer` verso qualunque pannello sono
negati, perche' quello che compare in un terminale conta come scritto dalla persona (un ok).

Con `--strict` (12/10/2026, fail-closed solo per i push): hooks.json la lancia una seconda volta con un filtro `if`
sui comandi che pubblicano e `onFailure: "block"`. Li' un errore esce con 1 invece di lasciar passare, e Claude Code
(dalla 2.1.295) blocca il push; un comando che il filtro non prende non avvia nemmeno lo script, quindi un errore
della guardia non ferma mai gli altri comandi. Le versioni precedenti ignorano la chiave: il push passa, come prima.
"""
import importlib.util
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
# release.sh (16/10/2026) solo dove e' il comando: in testa al segmento, dopo assegnazioni, nice/nohup/time e bash/sh;
# come argomento (`grep -n x release.sh`, `cat release.sh`) e' una lettura, e veniva negata
CLOSED = re.compile(r"(?:^|[;&|(\s])(?:git\s+(?:-C\s+\S+\s+)?push\b(?!.*--dry-run)|gh\s+release\s+(?:create|upload|edit|delete)\b"
                    r"|npm\s+publish\b(?!.*--dry-run)|claude\s+plugin\s+publish\b)"
                    r"|(?:^|[;&|(\n])\s*(?:\w+=\S*\s+)*(?:(?:nice(?:\s+-n\s*-?\d+|\s+-\d+)?|nohup|time)\s+)*"
                    r"(?:(?:ba)?sh\s+(?:-\w+\s+)*)?(?:\S*/)?release\.sh\b(?!.*--check)")


def _load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def covered(con, cwd):
    """(coperto, motivo). Il compito copre la cartella se il comando gira dentro la sua. Le letture del registro stanno
    in cm-tasks (26/11/2026, supervisor-directory-hook-credenziali-26-11): la guardia decide soltanto se negare."""
    return _load("cm-tasks").lane_covered(con, cwd)


def waiting_start(con, cwd):
    """22/11/2026 (supervisor-guardia-ok-start-22-11): l'id di un compito di questa cartella con l'ok registrato ma non
    ancora partito, o None: il rifiuto dice di lanciare `supervisor task start ID`. La lettura sta in cm-tasks."""
    return _load("cm-tasks").lane_waiting_start(con, cwd)


SEP = re.compile(r"&&|\|\||[;|\n]")
# 26/11/2026 (supervisor-directory-hook-credenziali-26-11, seconda misura del portale): nel testo della guardia nessuna sequenza con la barra
# rovescia che una shell o un parser JSON trasformino in un carattere stampabile; la barra rovescia e il
# carattere zero si costruiscono con chr(), le virgolette doppie stanno fra apici
NUL = chr(0)
BS = re.escape(chr(92))
QUOTED = re.compile("'[^']*'|" + '"(?:[^"' + BS + "]|" + BS + '.)*"')
HEREDOC = re.compile(r'''<<-?\s*['"]?(?P<tag>\w+)['"]?.*?^(?P=tag)$''', re.S | re.M)


def targets(cmd, cwd):
    """[(cartella, leggibile)] dei comandi chiusi di una catena (heredoc gia' tolti), seguendo i `cd`. Leggibile
    False dopo un `cd` con una variabile, un `$(…)`, un backtick o `-`, finche' un `cd` assoluto non la rimette."""
    keep = []

    def hold(m):
        keep.append(m.group(0)[1:-1])
        return f"{NUL}{len(keep) - 1}{NUL}"

    def word(w):
        return os.path.expanduser(re.sub(NUL + "([0-9]+)" + NUL, lambda m: keep[int(m.group(1))], w))

    cur, readable, out = cwd, True, []
    for seg in SEP.split(QUOTED.sub(hold, cmd)):
        seg = seg.strip().lstrip("(").strip()
        parts = seg.split()
        if parts and parts[0] in ("cd", "pushd"):
            arg = word(parts[1]) if len(parts) > 1 else os.path.expanduser("~")
            if arg == "-" or re.search(r"[$`]", arg):
                readable = False
            elif os.path.isabs(arg):
                readable = True
            cur = os.path.join(cur, arg)
            continue
        if CLOSED.search(re.sub(NUL + "[0-9]+" + NUL, "''", seg)):
            m = re.search(r"\bgit\s+-C\s+(\S+)", seg)
            d = word(m.group(1)) if m else ""
            out.append((os.path.join(cur, d) if d else cur,
                        (readable or os.path.isabs(d)) and not re.search(r"[$`]", d)))
    return out


# 23/10/2026 18:53 (the maintainer from the phone: «se io scrivo un ok è sempre valido»): quello che compare in un
# terminale e' la persona, quindi nessuna sessione Claude digita nei pannelli: `tmux send-keys` (alias `send`) e
# `paste-buffer` (`pasteb`) sono negati sempre, anche a guardia spenta; le sessioni si parlano con `supervisor talk`
# 22/12/2026 (issue 9, supervisor-guardia-innocui-22-12): prima una regex sul testo, che negava `notify-send`, `send-report.md` e
# `./send/` accanto alla parola tmux e lasciava passare `tmux "send-keys"`, `"/usr/bin/tmux" send-keys`, il punto e virgola di tmux, l'a
# capo, `tmux paste` e `bash -c 'tmux send-keys …'`. Ora si leggono le parole: tmux (anche con un percorso) seguito nello
# stesso comando da una parola che E' il verbo, o una sua abbreviazione che tmux accetta. Fra virgolette conta solo se tmux e'
# il comando che parte: un messaggio che ne parla passa. Non copre un heredoc dato a una shell, ne' le variabili ($T send-keys)
WRAPPERS = {"sudo", "env", "timeout", "nice", "ionice", "nohup", "setsid", "exec", "command", "builtin", "time", "xargs", "stdbuf",
            "doas", "if", "then", "else", "elif", "do", "while", "until", "!", "{"}
SHELLS = {"sh", "bash", "dash", "zsh", "ksh"}


def types_verb(w):
    """send-keys, send-prefix e paste-buffer, con gli alias e le abbreviazioni di tmux (send, send-k, paste, pasteb)."""
    return (w in ("send", "pasteb") or (len(w) > 5 and any(v.startswith(w) for v in ("send-keys", "send-prefix")))
            or (len(w) > 1 and "paste-buffer".startswith(w)))


def types_in_pane(cmd, depth=0):
    """True se il comando digita in un pannello tmux."""
    keep = []

    def hold(m):
        keep.append(m.group(0)[1:-1])
        return f"{NUL}{len(keep) - 1}{NUL}"

    def plain(w):   # la parola come la vede la shell: senza virgolette ne' barre rovesce
        return re.sub(NUL + "([0-9]+)" + NUL, lambda m: keep[int(m.group(1))], w).replace(chr(92), "")

    def is_tmux(w):
        return w.rsplit("/", 1)[-1] == "tmux"

    text = QUOTED.sub(hold, cmd.replace(chr(92) + chr(10), " ")).replace(chr(92) + ";", " ")   # il punto e virgola con la barra separa i comandi DENTRO tmux
    for seg in re.split(r"[;|&\n]", text):
        words = re.split(r"[\s()`<>]+", seg)
        at = next((i for i, w in enumerate(words) if is_tmux(w.replace(chr(92), ""))), None)
        if at is not None and any(types_verb(w) for w in words[at + 1:]):
            return True
        for part in re.split(r"[()`]", seg):
            words, wrapped, i = part.split(), False, 0
            while i < len(words):   # fino al comando che parte: assegnazioni, parole della shell, sudo/timeout/xargs… con le opzioni
                w = plain(words[i])
                if w.rsplit("/", 1)[-1] in WRAPPERS:
                    wrapped = True
                elif re.match(r"\w+=", w) or (wrapped and re.match(r"-|[\d.]+[smhd]?$", w)):
                    pass
                elif wrapped and i and words[i - 1].startswith("-") and not is_tmux(w) and w.rsplit("/", 1)[-1] not in SHELLS | {"eval"}:
                    pass   # il valore di un'opzione (sudo -u NOME)
                else:
                    break
                i += 1
            if i >= len(words):
                continue
            head, rest = plain(words[i]), [plain(w) for w in words[i + 1:]]
            if is_tmux(head) and any(types_verb(w) for w in rest):
                return True
            inner = ""
            if head == "eval":
                inner = " ".join(rest)
            elif head.rsplit("/", 1)[-1] in SHELLS:
                c = next((k for k, w in enumerate(rest) if re.match(r"-[a-z]*c$", w)), None)
                inner = rest[c + 1] if c is not None and c + 1 < len(rest) else ""
            if inner and depth < 3 and types_in_pane(inner, depth + 1):
                return True
    return False


KEYS_REASON = ("tmux send-keys/paste-buffer from a Claude session is blocked (23/10/2026): text typed into a pane counts as the person's. "
               "To reach a session: supervisor talk NAME «…»; to answer its question: supervisor answer; to close it: supervisor close NAME.")


# 27/12/2026 (supervisor-tmux-caduto-27-12): il server tmux delle sessioni non si spegne. `tmux kill-server`, anche da uno script, lo
# ferma tmux-guard/tmux, che sa quale server verrebbe colpito; qui solo cio' che dal PATH non passa: tmux col percorso
# intero, senza -L ne' -S, e pkill o killall di tmux, che chiudono tutti i server
KILL_PATH = re.compile(r"(?:^|\s)[^\s=]*/tmux(?![\w./-])(?!.*\s-[LS])[^\n]*\skill-ser(?:v(?:e(?:r)?)?)?(?=\s|$)")
KILL_ALL = re.compile(r"(?:^|\s)(?:\S*/)?(?:pkill|killall)\s+(?:-\S+\s+)*tmux\s*$")
KILL_REASON = ("This would close the tmux server that holds every session of this PC (27/12/2026: it happened at 04:08). "
               "For a test server: env -u TMUX -u TMUX_PANE tmux -L NAME, killed with the same -L. To close one session: supervisor close NAME.")


def kills_tmux(bare):
    """True se il comando, tolti heredoc e testo fra virgolette, spegne il tmux delle sessioni senza passare dal PATH."""
    return any(KILL_PATH.search(seg) or KILL_ALL.search(re.sub(r"\s\d*>\S*(?:\s|$)", " ", seg)) for seg in re.split(r"[;|&\n()`]", bare))


def shown(cmd):
    """La prima riga del comando, come la mostra il rifiuto: su una riga, senza virgolette doppie ne' barre rovesce,
    cosi' il JSON della risposta non ha sequenze di escape (26/11/2026, supervisor-directory-hook-credenziali-26-11)."""
    first = (cmd.strip().splitlines() or [""])[0]
    return " ".join(first.replace('"', "'").replace(chr(92), "/").split())[:120]


def decide(payload):
    """None = lascia passare; altrimenti il motivo del rifiuto."""
    cmd = str((payload.get("tool_input") or {}).get("command") or "")
    bare = HEREDOC.sub("", cmd)   # un heredoc non e' un comando
    if types_in_pane(bare):   # 19:26: un messaggio di `supervisor talk` che PARLA di send-keys passa; il comando no
        return KEYS_REASON
    bare = QUOTED.sub("''", bare)   # ne' il testo fra virgolette (messaggi di commit…)
    if "tmux" in bare and kills_tmux(bare):
        return KILL_REASON
    if not CLOSED.search(bare):   # il caso comune: nessun caricamento di config
        return None
    cm = _load("cm-config")
    cfg = cm.load(warn=False)
    if not (cfg.get("tasks") or {}).get("guard"):
        return None
    tk = _load("cm-tasks")
    con = tk.connect(create=False)
    if con is None:
        return None
    cwd = payload.get("cwd") or os.getcwd()
    plain = HEREDOC.sub("", cmd)
    bad = [(d, ok) for d, ok in (targets(plain, cwd) or [(cwd, True)]) if not (ok and covered(con, d)[0])]
    if not bad:
        return None
    if any(not ok for _, ok in bad):   # l'ok forse c'e': manca la cartella, non l'ok
        return cm.msg(cfg, "guard.lane_cd_unreadable", cmd=shown(cmd))
    tid = next((t for t in (waiting_start(con, d) for d, _ in bad) if t), None)
    if tid:
        return cm.msg(cfg, "guard.lane_needs_start", cmd=shown(cmd), id=tid)
    return cm.msg(cfg, "guard.lane_closed", cmd=shown(cmd))


def main():
    strict = "--strict" in sys.argv[1:]
    try:
        payload = json.load(sys.stdin)
        if payload.get("tool_name") not in ("Bash", "Monitor"):   # 30/10: i comandi del Monitor (Claude Code 2.1.314)
            return 0
        reason = decide(payload)
    except Exception as e:   # noqa: BLE001 — la guardia non deve mai rompere una sessione, salvo un push (--strict)
        if strict:
            print(f"supervisor lane guard failed, push blocked: {type(e).__name__}: {e}", file=sys.stderr)
            return 1
        return 0
    if reason:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": reason}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
