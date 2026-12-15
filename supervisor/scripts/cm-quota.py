#!/usr/bin/env python3
"""supervisor quota — quanto e' pieno il serbatoio di ciascun account, in un posto solo.

Gli account sono piani separati, quindi quote indipendenti. Finora l'unico modo
di sapere quale fosse piu' libero era iniziare un lavoro e vedere se si
schiantava contro il limite.

DA DOVE ARRIVA IL DATO: non lo chiediamo a nessuno. La statusline di
fable-director riceve `rate_limits` nel JSON di sessione e lo scrive in
`<quota.source>/quota-<hash>.json`, dove <hash> sono i primi 8 caratteri dello
sha256 di CLAUDE_CONFIG_DIR. Qui quei file si leggono e basta: nessuna
chiamata, nessun token, nessuna sessione avviata.

IL PREZZO DI QUESTA SCELTA, ED E' IL PUNTO: un file si aggiorna solo quando una
sessione DI QUELL'ACCOUNT rende la sua statusline. Se un account sta fermo due
giorni, il suo numero e' di due giorni fa. Un numero vecchio spacciato per
fresco e' peggio dell'ignoranza: si decide con sicurezza sulla cosa sbagliata.
Per questo l'eta' della lettura sta in tabella accanto al numero, e una
finestra gia' scaduta viene detta a chiare lettere.

DAL SERVER, SE LA PERSONA LO ACCENDE (28/11/2026, supervisor-quota-dal-server-28-11): dopo un azzeramento manuale dei
limiti la settimana e' rimasta all'89% con un file fresco, mentre claude.ai e il server dicevano 5%. Con `quota.server`
acceso (`supervisor quota server on`; spento di base) il numero viene dal server come lo mostra claude.ai, col token
d'accesso dell'account mandato solo ad api.anthropic.com (cm-usage.py), anche per un account senza sessioni finche' il
suo token vale (8 ore dall'ultimo rinnovo di Claude Code); una lettura del server di un altro host, dal suo aiutante,
vale come quella di qui. La statusline resta la riserva: col token scaduto, un 401, il server muto o una risposta in una
forma inattesa il numero viene dal file, e in tabella c'e' il motivo. --json da' allora `fonte` (server o statusline) e
`server_errore`; spento, niente cambia, nemmeno i campi.

IL NUMERO INVARIATO (01/11/2026): la statusline riscrive il file solo se il numero cambia. Senza finestra delle 5 ore
la settimana resta ferma per ore mentre l'account lavora, e l'eta' del file la dava per vecchia. Ogni risposta del
modello a una sessione interattiva porta alla sua statusline il numero del momento: se il file non cambia, il numero e'
ancora quello. L'eta' parte quindi dalla piu' recente fra il file e quella risposta, letta in coda alle trascrizioni
delle sessioni nel registro (qui e, dalle copie locali, sugli altri host). Il ridisegno della statusline non conta: una
sessione ferma ridisegna ogni 5 secondi con la sua vecchia lettura. `claude -p` non conta: non ha statusline.
letta_alle resta l'ora del file, cioe' del campione della settimana: una risposta non aggiunge campioni.

LA SETTIMANA (26/10/2026, grafici 2A e 2B di Utilizzo): ogni lettura lascia un campione della percentuale
settimanale in <state_dir>/quota-week.json, uno per ora dal rinnovo (l'ultima lettura di quell'ora), tenuti fino al
rinnovo dopo. L'ora del campione e' quella della lettura (il file della statusline), non quella in cui la si guarda:
un account fermo non aggiunge campioni, e la sua quota non si muove. --json da' per account settimana_punti
([[epoch, pct], ...]) e settimana_origini (sessioni, automazioni, richieste in punti della percentuale, dalle
trascrizioni dell'account: cm-master-usage.week_origins) e, dalla 1.178, sessioni_punti ({session_id: punti}).

Uso: cm-quota.py [--json] [--no-screen]   (--no-screen: non legge gli schermi tmux per la bassa priorita')
     cm-quota.py --master [--json] [--days N] [--notify]   (il consumo della master per origine: cm-master-usage.py)
     cm-quota.py server [on|off]   (la lettura dal server: senza argomento dice se e' accesa)
"""
import glob
import hashlib
import importlib.util
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("cm_config", HERE / "cm-config.py")
cm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cm)
CFG = cm.load(warn=False)

SOURCE = Path(cm.expand(CFG["quota"]["source"]))
SERVER_ON = bool((CFG.get("quota") or {}).get("server"))   # 28/11: la lettura dal server, solo se accesa
STATE = Path(cm.expand(CFG.get("state_dir") or "~/.local/state/cc-supervisor"))
_uspec = importlib.util.spec_from_file_location("cm_usage", HERE / "cm-usage.py")
U = importlib.util.module_from_spec(_uspec)
_uspec.loader.exec_module(U)
# Oltre questa eta' la lettura viene marcata. Due ore sono tarate sulla
# finestra da 5 ore: e' la piu' veloce a muoversi.
SOGLIA_VECCHIA = 2 * 3600
CODA_TRASCRIZIONE = 256 * 1024   # dove cercare l'ultima risposta: gira spesso, non si legge mai il file intero


def eta_umana(secondi):
    m = lambda k, **kw: cm.msg(CFG, k, **kw)  # noqa: E731
    if secondi < 90:
        return m("quota.age_now")
    if secondi < 5400:
        return m("quota.age_min", n=round(secondi / 60))
    if secondi < 172800:
        return m("quota.age_hours", n=round(secondi / 3600))
    return m("quota.age_days", n=round(secondi / 86400))


def ultima_risposta(path):
    """L'epoch dell'ultima risposta vera del modello in coda alla trascrizione, o 0. Un errore mostrato come messaggio
    (<synthetic>: anche il muro del limite) e i sottoagenti non hanno portato un numero alla statusline della sessione."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - CODA_TRASCRIZIONE))
            righe = f.read().split(b"\n")
    except OSError:
        return 0
    for r in reversed(righe):
        if b'"assistant"' not in r:
            continue
        try:
            d = json.loads(r)
            msg = d.get("message") or {}
            if d.get("type") != "assistant" or d.get("isSidechain") or d.get("isApiErrorMessage") or msg.get("model") in (None, "<synthetic>"):
                continue
            return datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00")).timestamp()
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    return 0


def risposta_recente(acct, trascrizioni):
    """L'ultima risposta nota dell'account (epoch, 0 se nessuna). Si tiene in <state_dir>/quota-replies.json per due
    motivi: una sessione chiusa esce dal registro ma la sua risposta resta vera, e una trascrizione non piu' recente
    di quanto gia' si sa costa una stat, senza leggerla."""
    p = Path(cm.expand(CFG.get("state_dir") or "~/.local/state/cc-supervisor")) / "quota-replies.json"
    try:
        db = json.loads(p.read_text())
    except (OSError, ValueError):
        db = {}
    if not isinstance(db, dict):
        db = {}
    nota = db.get(acct) if isinstance(db.get(acct), (int, float)) else 0
    ora, trovata = time.time(), nota
    for t in trascrizioni:
        try:
            if os.path.getmtime(t) <= trovata:
                continue
        except OSError:
            continue
        r = ultima_risposta(t)
        if trovata < r <= ora + 60:
            trovata = r
    if trovata > nota:
        db[acct] = trovata
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_name(f"{p.name}.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(db))
            tmp.replace(p)
        except OSError:
            pass
    return trovata


def trascrizioni_locali(config_dir):
    """Le trascrizioni delle sessioni interattive nel registro dell'account: <config_dir>/projects/<slug>/<id>.jsonl."""
    out = []
    for f in glob.glob(glob.escape(str(config_dir)) + "/sessions/*.json"):
        try:
            e = json.loads(Path(f).read_text())
            if e.get("kind") == "interactive" and e.get("sessionId") and e.get("cwd") and cm.cwd_in_scope(CFG, e["cwd"]):   # 12/11 (supervisor-ambito-sessioni-12-11): solo l'ambito
                slug = re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(e["cwd"]))
                out.append(f"{config_dir}/projects/{slug}/{e['sessionId']}.jsonl")
        except (OSError, ValueError, AttributeError, TypeError):
            continue
    return out


def account_hash(config_dir):
    return hashlib.sha256(str(config_dir).encode()).hexdigest()[:8]


def dal_server(e, file, now):
    """La lettura di leggi() da una lettura fresca del server ({at, data} di cm-usage, qui o dall'aiutante di un host)."""
    d = e["data"]
    reset = d.get("weekly_resets_at")
    eta = now - float(e["at"])
    return {"stato": "ok", "file": str(file), "fonte": "server", "server_errore": None,
            "cinque_ore_pct": d.get("five_hour_used_pct"), "settimana_pct": d.get("weekly_used_pct"),
            "reset_settimanale": reset, "reset_cinque_ore": d.get("five_hour_resets_at"),
            "eta_secondi": round(eta), "letta_alle": int(float(e["at"])), "vecchia": eta > SOGLIA_VECCHIA,
            "finestra_scaduta": bool(reset) and reset < now}


def leggi(config_dir):
    """Stato della quota per un account, o il motivo per cui non c'e'. Con quota.server acceso, la lettura fresca del
    server (rifatta qui quando e' il momento: cm-usage.read); senza, o quando non vale, la statusline col motivo."""
    q = leggi_statusline(config_dir)
    if not SERVER_ON:
        return q
    now = time.time()
    e = U.read(config_dir, STATE / U.CACHE_NAME, now, fetch_ok=True)
    if U.fresh(e, now):
        return dal_server(e, q["file"], now)
    q.update(fonte="statusline", server_errore=U.error_of(e, now))
    return q


def leggi_statusline(config_dir):
    """Stato della quota per un account dal file della statusline, o il motivo per cui non c'e'.

    L'account si identifica dalla cartella di configurazione, non dal nome: e'
    lo stesso criterio con cui la statusline sceglie il file, quindi i due non
    possono divergere.
    """
    acct = account_hash(config_dir)
    f = SOURCE / f"quota-{acct}.json"
    if not f.is_file():
        return {"stato": "mai visto", "file": str(f)}
    try:
        d = json.loads(f.read_text())
    except (json.JSONDecodeError, OSError) as e:
        return {"stato": f"illeggibile ({e.__class__.__name__})", "file": str(f)}
    mtime = f.stat().st_mtime
    eta = time.time() - max(mtime, risposta_recente(acct, trascrizioni_locali(config_dir)))
    reset = d.get("weekly_resets_at")
    scaduta = bool(reset) and reset < time.time()
    return {
        "stato": "ok", "file": str(f),
        "cinque_ore_pct": d.get("five_hour_used_pct"),
        "settimana_pct": d.get("weekly_used_pct"),
        "reset_settimanale": reset,
        # il reset della finestra di 5 ore c'e' nella sorgente e serve al polso (14/09): «riparte alle 12:30»
        "reset_cinque_ore": d.get("five_hour_resets_at"),
        "eta_secondi": round(eta),
        "letta_alle": int(mtime),   # 26/10: l'ora del campione della settimana
        "vecchia": eta > SOGLIA_VECCHIA,
        "finestra_scaduta": scaduta,
    }


GIORNI = {"it": ["lun", "mar", "mer", "gio", "ven", "sab", "dom"],
          "en": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]}


def data_breve(epoch):
    d = datetime.fromtimestamp(epoch)
    g = GIORNI.get(CFG["language"], GIORNI["en"])[d.weekday()]
    return f"{g} {d.strftime('%d/%m %H:%M')}"


def pct(v):
    return "-" if v is None else f"{round(v)}%"


def bassa_priorita():
    """Sessioni in modalita' a bassa priorita' per account (`/low-priority`: oltre il limite, lente ma vive). Lo dice
    solo lo schermo tmux (cm-sessions), quindi conta le sessioni con un riquadro; senza tmux il conteggio e' zero."""
    try:
        spec = importlib.util.spec_from_file_location("cm_sessions", HERE / "cm-sessions.py")
        ses = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ses)
        rows = ses.collect(read_screen=True)
    except Exception:  # noqa: BLE001 — l'informazione e' accessoria: la quota si stampa comunque
        return {}
    out = {}
    for r in rows:
        if r.get("low_priority") == "active":
            out[r["account"]] = out.get(r["account"], 0) + 1
    return out


def unisci_remote(nome, q):
    """Lettura unita (piano multi-PC 6): i limiti sono per account, non per macchina. Fra la lettura locale e quelle
    degli altri host (negli snapshot del sondatore) il numero viene dal file riscritto per ultimo, e se ne dice la
    provenienza; l'eta' viene dall'ultima risposta all'account, su qualunque host, se e' piu' recente del file."""
    if not CFG.get("hosts"):
        return q
    try:
        spec = importlib.util.spec_from_file_location("cm_hosts", HERE / "cm-hosts.py")
        hm = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hm)
        remote = hm.remote_quota(nome)
        usage = hm.remote_usage(nome) if SERVER_ON else []
        q["consumatori"] = hm.remote_consumers().get(nome, {})
        risposta = risposta_recente(account_hash(cm.expand(CFG["accounts"][nome]["config_dir"])), hm.remote_transcripts(nome))
    except Exception:  # noqa: BLE001 — la quota locale si stampa comunque
        return q
    q.setdefault("provenienza", "local")
    # 28/11: la lettura del server di un altro host (il suo aiutante, col token che ha li') vale come quella di qui, vince
    # la piu' recente, e fresca vale piu' di ogni file della statusline, di qui o di un host
    now = time.time()
    for host, at, entry in usage:
        data = U.parse(entry.get("body")) if isinstance(entry, dict) else None
        if data and now - at <= U.FRESH_S and (q.get("fonte") != "server" or at > q["letta_alle"]):
            q.update(dal_server({"at": at, "data": data}, q.get("file") or "", now), provenienza=host)
    if q.get("fonte") == "server":
        return q
    for host, mtime, d in remote:
        if q.get("stato") != "ok" or mtime > q["letta_alle"]:
            reset = d.get("weekly_resets_at")
            q.update({"stato": "ok", "cinque_ore_pct": d.get("five_hour_used_pct"), "settimana_pct": d.get("weekly_used_pct"),
                      "reset_settimanale": reset, "reset_cinque_ore": d.get("five_hour_resets_at"), "letta_alle": int(mtime),
                      "finestra_scaduta": bool(reset) and reset < time.time(), "provenienza": host})
    if q.get("stato") == "ok":
        eta = time.time() - max(q["letta_alle"], risposta)
        q.update({"eta_secondi": round(eta), "vecchia": eta > SOGLIA_VECCHIA})
    return q


WEEK_S = 7 * 86400


def campiona(letture, now=None):
    """Il campione orario della percentuale settimanale di ogni lettura valida; {account: [[epoch, pct], ...]} dal
    rinnovo. Dentro la stessa ora (contata dall'inizio della settimana) l'ultima lettura sostituisce la prima."""
    now = time.time() if now is None else now
    p = Path(cm.expand(CFG.get("state_dir") or "~/.local/state/cc-supervisor")) / "quota-week.json"
    try:
        db = json.loads(p.read_text())
    except (OSError, ValueError):
        db = {}
    changed = False
    out = {}
    for nome, q in letture:
        reset = q.get("reset_settimanale")
        a = db.get(nome) if isinstance(db.get(nome), dict) else {}
        pts = [x for x in (a.get("points") or []) if isinstance(x, list) and len(x) == 2]
        if not reset:
            out[nome] = pts
            continue
        start = int(reset) - WEEK_S
        keep = [x for x in pts if start <= x[0] <= reset]
        if keep != pts or a.get("reset") != reset:
            changed = True
        pct = q.get("settimana_pct")
        if q.get("stato") == "ok" and not q.get("finestra_scaduta") and isinstance(pct, (int, float)):
            t = int(q.get("letta_alle") or now - (q.get("eta_secondi") or 0))
            if start <= t <= reset:
                v = round(float(pct), 1)
                if keep and (keep[-1][0] - start) // 3600 == (t - start) // 3600:
                    if t > keep[-1][0] and keep[-1] != [t, v]:
                        keep[-1] = [t, v]
                        changed = True
                elif not keep or t > keep[-1][0]:
                    keep.append([t, v])
                    changed = True
        db[nome] = {"reset": reset, "points": keep}
        out[nome] = keep
    if changed:
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps(db))
            tmp.replace(p)
        except OSError:
            pass
    return out


def origini(letture):
    """settimana_origini di ogni account con un rinnovo: le tre voci in punti della percentuale settimanale, piu' i
    token eq e se la lettura delle trascrizioni e' finita. None per un account senza rinnovo o senza consumo."""
    try:
        spec = importlib.util.spec_from_file_location("cm_master_usage", HERE / "cm-master-usage.py")
        mu = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mu)
        accs = {n: (CFG["accounts"][n].get("config_dir"), q.get("reset_settimanale")) for n, q in letture
                if q.get("stato") == "ok" and not q.get("finestra_scaduta")}
        eq = mu.week_origins(accs)
    except Exception:  # noqa: BLE001 — un extra: la quota si stampa comunque
        return {}
    out = {}
    for n, q in letture:
        e = eq.get(n)
        pts = mu.week_points(e, q.get("settimana_pct")) if e else None
        out[n] = dict(pts, eq={k: e[k] for k in ("sessioni", "automazioni", "richieste")}, completo=e["completo"],
                      sessioni_punti=mu.session_points(e, q.get("settimana_pct")) or {}) if pts else None   # 1.178
    return out


def perche(code, m):
    """Il motivo, in parole, per cui il numero viene dalla statusline e non dal server (cm-usage)."""
    code = str(code or "never")
    if code.startswith("http_"):
        return m("quota.why_http", code=code[5:])
    known = ("no_credentials", "unreadable", "no_token", "expired", "unreachable", "unexpected", "stale", "never")
    return m("quota.why_" + (code if code in known else "unexpected"))


def server_cmd(args):
    """`supervisor quota server [on|off]` (28/11): accende o spegne quota.server scrivendo SOLO quella chiave nella
    config in uso (il resto del file com'e', in un passo solo; una config che non si legge non si tocca), e dice in una
    riga cosa vuol dire. Senza argomento dice se e' accesa."""
    m = lambda k, **kw: cm.msg(CFG, k, **kw)  # noqa: E731
    a = args[0] if args else ""
    if a not in ("", "on", "off"):
        print(m("quota.server_usage"), file=sys.stderr)
        return 2
    if not a:
        print(m("quota.server_is_on" if SERVER_ON else "quota.server_is_off"))
        return 0
    target = cm.config_path()
    try:
        raw = json.loads(target.read_text(encoding="utf-8")) if target.is_file() else {}
        if not isinstance(raw, dict):
            raise ValueError("not an object")
    except (OSError, ValueError) as e:
        print(m("quota.server_config_error", path=str(target), error=str(e)[:120]), file=sys.stderr)
        return 1
    raw["quota"] = dict(raw.get("quota") if isinstance(raw.get("quota"), dict) else {}, server=(a == "on"))
    try:
        mode = (target.stat().st_mode & 0o777) if target.is_file() else 0o600
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + f".{os.getpid()}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
        with os.fdopen(fd, "wb") as f:
            f.write((json.dumps(raw, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        os.chmod(tmp, mode)
        os.replace(tmp, target)
    except OSError as e:
        print(m("quota.server_config_error", path=str(target), error=str(e)[:120]), file=sys.stderr)
        return 1
    print(m("quota.server_on" if a == "on" else "quota.server_off"))
    return 0


def main():
    if sys.argv[1:2] == ["server"]:   # 28/11: la lettura dal server, accesa o spenta dalla persona
        return server_cmd(sys.argv[2:])
    if "--master" in sys.argv:   # 25/10/2026: il consumo della master per ora e per origine
        import runpy
        sys.argv = [str(Path(__file__).with_name("cm-master-usage.py"))] + [a for a in sys.argv[1:] if a != "--master"]
        runpy.run_path(sys.argv[0], run_name="__main__")
        return 0
    letture = [(name, unisci_remote(name, leggi(cm.expand(a["config_dir"])))) for name, a in CFG["accounts"].items()]
    lente = {} if "--no-screen" in sys.argv else bassa_priorita()
    for n, q in letture:
        q["bassa_priorita"] = lente.get(n, 0)
    punti = campiona(letture)
    if "--json" in sys.argv:
        orig = origini(letture)
        for n, q in letture:
            q["settimana_punti"] = punti.get(n) or []
            q["settimana_origini"] = orig.get(n)
        print(json.dumps({n: q for n, q in letture}, indent=2))
        return 0
    m = lambda k, **kw: cm.msg(CFG, k, **kw)  # noqa: E731
    print()
    print(m("quota.header"))
    print(m("quota.header_rule"))
    for nome, q in letture:
        # 28/11: con quota.server acceso, un numero che non viene dal server lo dice, col motivo
        fs = ("  " + m("quota.from_statusline", why=perche(q.get("server_errore"), m))) if q.get("fonte") == "statusline" else ""
        if q["stato"] != "ok":
            print(f"{nome:<14} {q['stato']}{fs}")
            continue
        r = data_breve(q["reset_settimanale"]) if q["reset_settimanale"] else "-"
        eta = eta_umana(q["eta_secondi"]) + ("  " + m("quota.old_mark") if q["vecchia"] else "")
        if q.get("provenienza") not in (None, "local"):
            eta += "  " + m("quota.from_host", host=q["provenienza"])
        print(f"{nome:<14} {pct(q['cinque_ore_pct']):>7} {pct(q['settimana_pct']):>10}  {r:<17} {eta}{fs}")
    if CFG.get("hosts"):
        loc = {}
        try:
            spec = importlib.util.spec_from_file_location("cm_sessions", HERE / "cm-sessions.py")
            ses = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(ses)
            for r in ses.collect(read_screen=False):
                if r.get("registry") and r["status"] in ("busy", "idle", "waiting"):
                    loc[r["account"]] = loc.get(r["account"], 0) + 1
        except Exception:  # noqa: BLE001
            pass
        for n, q in letture:
            parts = ([f"{loc[n]} {m('quota.on')} local"] if loc.get(n) else []) + \
                    [f"{k} {m('quota.on')} {h}" for h, k in (q.get("consumatori") or {}).items()]
            if parts:
                print(f"  {n}: " + " · ".join(parts))
    for n, q in letture:
        if q.get("bassa_priorita"):
            print()
            print("  " + m("quota.low_priority", account=n, n=q["bassa_priorita"]))
    avvisi = [n for n, q in letture if q["stato"] == "ok" and q["finestra_scaduta"]]
    if avvisi:
        print()
        for n in avvisi:
            print("  " + m("quota.window_expired", account=n))
    if any(q["stato"] == "ok" and q["vecchia"] for _, q in letture):
        print()
        print("  " + m("quota.old_note"))
    if any(q["stato"] != "ok" for _, q in letture):
        print()
        print("  " + m("quota.missing_note"))
    if any(q.get("fonte") == "statusline" for _, q in letture):
        print()
        print("  " + m("quota.server_note"))
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
