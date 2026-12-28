# Parte di cm-tasks.py, eseguita nel suo spazio dei nomi: la scheda urgente (`wait-ok --urgente`, `supervisor task urgente`).
#
# 28/12/2026 (supervisor-schede-urgenti-28-12, contratto 1.193). Due falle aperte hanno aspettato la persona 42 e 47 ore,
# mentre alle altre schede rispondeva in pochi minuti: le schede sono tutte uguali, e dopo 3 ore una scheda tace. Chi chiede
# dice che la sua e' urgente, per tre soli motivi, con una riga in parole semplici su che cosa succede intanto. L'urgenza non
# si deduce mai dalle parole del testo: se diventa di tutte, il segno perde valore.

URGENT_REASONS = ("falla", "fermo", "scadenza")   # una falla aperta o dati esposti; un sito o un servizio fermo; una scadenza entro oggi
URGENT_LINE_MAX = 90
URGENT_DOC = """
  supervisor task wait-ok ID … --urgente falla|fermo|scadenza --intanto T
                                                28/12: la scheda e' urgente. Solo per una falla aperta o dati esposti (falla), un
                                                sito o un servizio fermo (fermo), una scadenza entro oggi (scadenza). --intanto,
                                                obbligatoria: che cosa succede intanto, in parole semplici, al piu' 90 caratteri
                                                («Chiunque puo' leggere il database, senza login»). L'avviso suona dopo 1 ora e poi
                                                ogni 3, finche' la persona risponde; mai nelle ore di quiete
  supervisor task urgente ID MOTIVO --intanto T   lo stesso su una scheda gia' aperta, o cambia motivo e riga
  supervisor task urgente ID --togli            la scheda torna normale
"""


def parse_urgent(reason, line, verb="wait-ok"):
    """{reason, meanwhile, at} da motivo e riga, o None senza nessuno dei due; esce col motivo."""
    if reason is None and line is None:
        return None
    r, t = " ".join(str(reason or "").split()).lower(), " ".join(str(line or "").split())
    if r not in URGENT_REASONS:
        sys.exit(M("tasks.urgent_bad_reason", verb=verb, value=r[:40]))
    if not t:
        sys.exit(M("tasks.urgent_no_line", verb=verb, max=URGENT_LINE_MAX))
    if len(t) > URGENT_LINE_MAX:
        sys.exit(M("tasks.urgent_long_line", verb=verb, max=URGENT_LINE_MAX, n=len(t)))
    return {"reason": r, "meanwhile": t, "at": now()}


def pop_urgent(args, verb="wait-ok"):
    """Toglie da args --urgente e --intanto (o --urgent e --meanwhile) e li legge."""
    reason = _opt(args, "--urgente") if "--urgente" in args else _opt(args, "--urgent")
    line = _opt(args, "--intanto") if "--intanto" in args else _opt(args, "--meanwhile")
    return parse_urgent(reason, line, verb)


def urgent_of(raw):
    """L'urgenza salvata in una richiesta, o None."""
    try:
        u = json.loads(raw) if raw else None
    except ValueError:
        return None
    return u if isinstance(u, dict) and u.get("reason") in URGENT_REASONS and u.get("meanwhile") else None


def urgent_new(con, tid, n, urgency):
    """Al wait-ok: scrive l'urgenza sulla richiesta n. Senza, se il giro di prima era urgente e senza risposta, lo dice:
    una scheda riscritta non torna normale in silenzio."""
    if urgency:
        con.execute("UPDATE approvals SET urgent=? WHERE n=?", (json.dumps(urgency, ensure_ascii=False), n))
        print(M("tasks.urgent_set", task=tid, reason=urgency["reason"], line=urgency["meanwhile"]))
        return
    prev = con.execute("SELECT by_, urgent FROM approvals WHERE task=? AND n<? ORDER BY n DESC LIMIT 1", (tid, n)).fetchone()
    if prev and prev["by_"] is None and urgent_of(prev["urgent"]):
        print(M("tasks.urgent_lost", task=tid))


def urgent_cli(con, args):
    """`task urgente ID MOTIVO --intanto T` e `task urgente ID --togli`, sulla scheda aperta del compito."""
    off = _flag(args, "--togli") or _flag(args, "--off")
    line = _opt(args, "--intanto") if "--intanto" in args else _opt(args, "--meanwhile")
    if (len(args) != 1 or line is not None) if off else len(args) != 2:
        sys.exit("usage: task urgente ID falla|fermo|scadenza --intanto T   ·   task urgente ID --togli")
    tid = args[0]
    urgency = None if off else parse_urgent(args[1], line, "urgente")
    row, a = get_task(con, tid), open_card(con, tid)
    if a is None:
        sys.exit(M("tasks.urgent_no_card", task=tid, state=row["state"]))
    was = urgent_of(a["urgent"])
    if off and not was:
        print(M("tasks.urgent_not", task=tid))
        return 0
    if urgency and was:
        urgency["at"] = was["at"]   # cambia la riga, non il conto dei promemoria
    con.execute("UPDATE approvals SET urgent=? WHERE n=?", (json.dumps(urgency, ensure_ascii=False) if urgency else None, a["n"]))
    con.execute("UPDATE tasks SET updated_at=? WHERE id=?", (now(), tid))
    con.commit()
    print(M("tasks.urgent_set", task=tid, reason=urgency["reason"], line=urgency["meanwhile"]) if urgency else M("tasks.urgent_off", task=tid))
    return 0
