#!/usr/bin/env bash
# supervisor close — chiude una sessione Claude per davvero.
#
#   supervisor close <nome-tmux> [--subito]   chiude quella sessione; prima le chiede il passaggio di consegne se serve
#   supervisor close <nome-tmux> --subito --question   anche se e' ferma su una domanda a video, che finisce con la sessione (it: --domanda)
#   supervisor close --abandoned [--dry-run]  quelle staccate E ferme su una domanda   (it: --abbandonate --prova)
#
# 19/11/2026 (supervisor-chiudi-salva-19-11, l'utente: «se chiudo da supervisor la sessione prima di exit dovrebbe
# controllare se occorre salvare stato, eseguire e poi chiudere»): senza --subito (it: --now) una sessione Claude riceve
# la richiesta del passaggio di consegne (lo scrive se ha decisioni o lavoro in corso, altrimenti risponde «niente da
# salvare»), si aspetta la fine di quel turno al piu' close.save_timeout_s (180 s) e poi si chiude, anche se il tempo e'
# scaduto (lo dice). Anche le sessioni su win. Chi chiama da un programma (il relay, park, plan) passa --subito.
#
# Esiste perche' le sessioni sopravvivono alla chiusura della finestra: una
# finestra e' una vista, la sessione vive finche' non la chiudi tu. Una sessione ATTACCATA
# si chiude solo se idle, chiudendo la sua scheda (07/10/2026; prima T14 le rifiutava tutte).
# Una sessione non puo' chiudere se stessa: il kill arriverebbe a turno aperto (c'e' `restart`).
#
# `kill-session -t =NOME` (T1/T50): senza `=` tmux aggancia per prefisso e con i
# nomi -2/-3 uccide la sessione sbagliata — l'08/09/2026 e' morta `fable-director-2`.
set -u
source "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/cm-lib.sh"

PROVA=no; BERSAGLIO=""; ABBANDONATE=no; FORZA=""; SUBITO=no; DOMANDA=no
for arg in "$@"; do
  case "$arg" in
    --dry-run|--prova) PROVA=si ;;
    --subito|--now) SUBITO=si ;;
    --force|--forza) FORZA=--force ;;   # solo per le sessioni su un altro host: chiude anche una busy o waiting
    --question|--domanda) DOMANDA=si ;;   # 01/01/2027: anche ferma su una domanda a video, che finisce con la sessione («Chiudi subito» dell'app)
    --abandoned|--abbandonate) ABBANDONATE=si ;;
    -*) cm_msg close.unknown_option "opt=$arg" >&2; exit 2 ;;
    *) BERSAGLIO="$arg" ;;
  esac
done

attaccata() {
  [ "$(cm_tmux list-sessions -F '#{session_name} #{session_attached}' 2>/dev/null | awk -v n="$1" '$1 == n {print $2}')" = "1" ]
}
chiudi() {
  if [ "$PROVA" = si ]; then echo "  $(cm_msg close.would_close "name=$1")"; return; fi
  cm_tmux kill-session -t "=$1" 2>/dev/null && echo "  $(cm_msg close.closed "name=$1")"
  "$CM_SCRIPTS/cm-registry.sh" --closed "$1" >/dev/null 2>&1   # chiusura esplicita: esce dalla fotografia
}
# 19/11 (supervisor-chiudi-salva-19-11): il passaggio di consegne prima di chiudere, e una riga che dice com'e' andata
salva() {   # $1 nome, $2 --remote o niente
  [ "$SUBITO" = si ] || [ "$PROVA" = si ] && return 0
  python3 "$CM_SCRIPTS/cm-closesave.py" save "$1" ${2:+"$2"} --line 2>/dev/null || true
}
dopo() {   # $1 nome, $2 codice della chiusura
  if [ "$2" -eq 0 ]; then python3 "$CM_SCRIPTS/cm-closesave.py" clear "$1"; else python3 "$CM_SCRIPTS/cm-closesave.py" drop "$1"; fi
}
detto() {   # la riga del salvataggio
  [ -n "$1" ] && echo "  $1"
  return 0
}

if [ "$ABBANDONATE" = si ]; then
  # stessa regola di `sessions`: flag dell'hook o due indizi sullo schermo, e nessuno attaccato
  trovate=0
  while read -r nome; do
    [ -n "$nome" ] || continue
    chiudi "$nome"; trovate=$((trovate + 1))
  done < <(python3 "$CM_SCRIPTS/cm-sessions.py" --json | python3 -c '
import json, sys
for r in json.load(sys.stdin):
    if r.get("tmux") and r.get("waiting") and not r.get("attached"):
        print(r["tmux"])')
  [ "$trovate" -eq 0 ] && echo "  $(cm_msg close.none_abandoned)"
  exit 0
fi

if [ -z "$BERSAGLIO" ]; then
  cm_msg close.usage >&2
  echo "  $(cm_msg close.running): $(cm_tmux list-sessions -F '#{session_name}' 2>/dev/null | tr '\n' ' ')" >&2
  exit 2
fi
# fase 2.2 del piano multi-PC: `HOST:nome` o una sessione lanciata con launch --host si chiude sull'host
if python3 "$CM_SCRIPTS/cm-rsession.py" resolve "$BERSAGLIO" >/dev/null 2>&1; then
  [ "$PROVA" = si ] && { echo "  $(cm_msg close.would_close "name=$BERSAGLIO")"; exit 0; }
  trap 'dopo "$BERSAGLIO" $?' EXIT
  detto "$(salva "$BERSAGLIO" --remote)"
  python3 "$CM_SCRIPTS/cm-rsession.py" close "$BERSAGLIO" $FORZA
  exit $?
fi
cm_tmux has-session -t "=$BERSAGLIO" 2>/dev/null || {
  cm_msg close.missing "name=$BERSAGLIO" >&2
  echo "  $(cm_msg close.running): $(cm_tmux list-sessions -F '#{session_name}' 2>/dev/null | tr '\n' ' ')" >&2
  exit 3
}
# il salvataggio, mai per la sessione da cui si chiama (si rifiuta sotto: non puo' chiudere se stessa)
SALVATA=no
if ! { [ -n "${TMUX:-}" ] && [ "$(cm_tmux display-message -p '#S' 2>/dev/null)" = "$BERSAGLIO" ]; }; then
  trap 'dopo "$BERSAGLIO" $?' EXIT
  detto "$(salva "$BERSAGLIO")"
  [ "$SUBITO" = si ] || [ "$PROVA" = si ] || SALVATA=si
fi
if attaccata "$BERSAGLIO"; then
  # 07/10/2026 (ok del maintainer): con destroy-unattached ogni sessione con finestra risulta attaccata, e la vecchia
  # regola T14 le rifiutava tutte. Ora un'attaccata IDLE si chiude chiudendo la sua scheda (chrome-bridge): la sessione
  # finisce da sola. Mai detach-client ne' kill-session su un'attaccata (05/10: un detach e' coinciso con la morte di
  # tutte le sessioni). Busy, ferma su una domanda o con un turno aperto: rifiutata come prima. Mai se stessa.
  if [ -n "${TMUX:-}" ] && [ "$(cm_tmux display-message -p '#S' 2>/dev/null)" = "$BERSAGLIO" ]; then
    cm_msg close.self "name=$BERSAGLIO" >&2; exit 4
  fi
  # con lo schermo: una domanda a video senza il flag dell'hook e' «waiting» solo leggendolo
  # 24/11/2026 (supervisor-close-autoclear-24-11): dopo il salvataggio la sessione puo' essere ancora al lavoro per un momento
  # (alle 18:55 l'autoclear le aveva appena mandato /clear e close l'ha rifiutata busy): si aspetta che si fermi
  if [ "$SALVATA" = si ]; then
    stato=$(python3 "$CM_SCRIPTS/cm-closesave.py" settle "$BERSAGLIO" 2>/dev/null || echo "?")
  else
  stato=$(python3 "$CM_SCRIPTS/cm-sessions.py" --json 2>/dev/null | python3 -c '
import json, sys
n = sys.argv[1]
for r in json.load(sys.stdin):
    if (r.get("tmux") or r.get("name")) == n:
        print("waiting" if r.get("waiting") else (r.get("status") or "?")); break
else:
    print("?")' "$BERSAGLIO")
  fi
  if [ "$stato" != idle ] && ! { [ "$DOMANDA" = si ] && [ "$stato" = waiting ]; }; then
    cm_msg close.attached_busy "name=$BERSAGLIO" "state=$stato" >&2; exit 4
  fi
  # 30/11/2026 (issue #5): rc 3 = nessuna scheda certa; gli altri (5 un terminale di cui supervisor non sa chiudere le schede,
  # 4 osascript che non risponde o rifiuta, 6 una scheda che divide la finestra con altre) dicono che da qui non si puo', col
  # motivo di cm-tile. Prima ogni uscita diceva «non trovo con certezza la sua scheda (rc 5)», anche sul Mac
  senza_scheda() {   # $1 rc di cm-tile, $2 la sua uscita
    if [ "$1" -eq 3 ]; then cm_msg close.attached_no_tab "name=$BERSAGLIO" "why=${2:-rc $1}" >&2
    else cm_msg close.attached_cannot "name=$BERSAGLIO" "why=${2:-rc $1}" >&2; fi
  }
  if [ "$PROVA" = si ]; then
    out=$(python3 "$CM_SCRIPTS/cm-tile.py" close-tab "$BERSAGLIO" --dry-run 2>&1); rc=$?
    [ $rc -eq 0 ] && { echo "  $(cm_msg close.would_close_tab "name=$BERSAGLIO" "tab=$out")"; exit 0; }
    senza_scheda "$rc" "$out"; exit 4
  fi
  out=$(python3 "$CM_SCRIPTS/cm-tile.py" close-tab "$BERSAGLIO" 2>&1); rc=$?
  if [ $rc -ne 0 ]; then
    senza_scheda "$rc" "$out"; exit 4
  fi
  for _ in $(seq 1 15); do cm_tmux has-session -t "=$BERSAGLIO" 2>/dev/null || break; sleep 1; done
  if cm_tmux has-session -t "=$BERSAGLIO" 2>/dev/null; then
    cm_msg close.attached_still "name=$BERSAGLIO" >&2; exit 4
  fi
  echo "  $(cm_msg close.closed "name=$BERSAGLIO")"
  "$CM_SCRIPTS/cm-registry.sh" --closed "$BERSAGLIO" >/dev/null 2>&1
  exit 0
fi
chiudi "$BERSAGLIO"
