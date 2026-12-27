#!/usr/bin/env bash
# supervisor restore — rilancia le sessioni registrate prima di un riavvio.
#
#   supervisor restore            rilancia: con un terminale chiede conferma (N s poi si'),
#                                    SENZA terminale si ferma alla lista (serve --yes)
#   supervisor restore --dry-run  dice cosa farebbe                                  (it: --prova)
#   supervisor restore --yes      non chiede                                          (it: --si)
#   --crash (da cm-crash.py)      solo le sessioni cadute col server tmux, con la finestra anche dal cron
#
# Legge il registro (`registry.file`, aggiornato dagli hook di sessione e da `launch`;
# il cron lo riconcilia). Ogni sessione riparte con --resume <session_id> quando il registro ha
# l'id e la sua trascrizione esiste (14/10: con --continue due sessioni nella stessa cartella
# riprendevano tutte e due l'ultima conversazione di quella cartella), altrimenti con
# --continue, e lo dice; ognuna con la sua finestra, in parallelo; quella della radice (`restore.last`)
# per ultima: e' quella a cui ci si attacca. Se una sessione con quel nome e' gia' viva
# la salta: si puo' rilanciare a meta'. Le cartelle sparite si saltano e si dicono.
#
# Le sessioni PARCHEGGIATE non sono nel registro (park le chiude e l'hook SessionEnd
# aggiorna il registro): restano parcheggiate, si riprendono con `unpark`.
set -u
source "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/cm-lib.sh"
REG="$CM_REGISTRY_FILE"
GOOD="$CM_REGISTRY_GOOD_FILE"
PROVA=no; CONFERMA=si; CADUTE=()
for a in "$@"; do case "$a" in --dry-run|--prova) PROVA=si ;; --yes|--si) CONFERMA=no ;; --crash) CADUTE=(crash) ;; esac; done
[ -f "$REG" ] || [ -f "$GOOD" ] || { cm_msg restore.no_registry "path=$REG"; exit 1; }
LOGDIR="$CM_STATE_DIR/restore"; mkdir -p "$LOGDIR"

# unione del registro riconciliato e della fotografia «ultimo insieme buono» (11/09/2026): una
# sessione chiusa a mano prima del riavvio sta solo nella fotografia; si dice da dove viene ciascuna
# La fotografia non dimagrisce da sola (cm-registry.sh): senza filtro riportava in vita sessioni
# morte da giorni (28/09/2026: due sessioni chiuse il 19/09 e il 20/09). Se ne prendono solo
# le voci viste nell'ultima accensione prima di questa, entro `restore.snapshot_window_min`
# dall'ultimo segno di vita; quelle viste dopo l'avvio chiuse a mano restano chiuse.
RIGHE=()   # 11/11: un ciclo e non mapfile, e lo script Python in un file suo (bash 3.2 su macOS)
while IFS= read -r _riga; do RIGHE+=("$_riga"); done < <(python3 "$CM_SCRIPTS/cm-restore-list.py" "$REG" "$GOOD" "$(cm_msg restore.src_registry)" "$(cm_msg restore.src_snapshot)" "${CM_RESTORE_SNAPSHOT_WINDOW_MIN:-60}" "${CM_UPTIME_FILE:-/proc/uptime}" "$(cm_msg restore.src_crash)" ${CADUTE[@]+"${CADUTE[@]}"})
[ "${#RIGHE[@]}" -gt 0 ] || { cm_msg restore.empty; exit 1; }
SALVATO=$(python3 -c "import json,sys
for p in sys.argv[1:]:
    try: print(json.load(open(p)).get('salvato','')[:16]); break
    except Exception: pass" "$REG" "$GOOD")

# come riprende una sessione (14/10): --resume <id> se il registro ha l'id e la trascrizione c'e' nell'account,
# altrimenti --continue. Imposta `opz` e `modo` (la parola per la lista)
come_riprendere() {  # $1 cartella, $2 account, $3 session_id; di una caduta anche $4 lo sforzo di prima («-» = non si sa), $5 1 = a meta' turno
  local a="$2" conf
  [ -n "$a" ] || a="$(python3 "$CM_SCRIPTS/cm-config.py" --account-for "$1" 2>/dev/null)"
  conf="$(cm_get "$a" CONFIG_DIR 2>/dev/null || true)"
  opz=(--continue); modo="continue"
  # lo stesso controllo di launch --resume (T10): la trascrizione nella cartella della sessione
  local tr="$conf/projects/$(readlink -f "$1" | sed 's|[^A-Za-z0-9]|-|g')/$3.jsonl"
  if [ -n "$3" ] && [ -n "$conf" ] && [ -f "$tr" ]; then
    opz=(--resume "$3"); modo="resume ${3:0:8}"
    # 06/11 (supervisor-riavvii-allineamenti-06-11): alle 10:45 il container e' ripartito e la sessione ripresa e' rimasta
    # ferma al prompt con un comando in background interrotto (la notifica di Claude Code non apre un turno). Se la
    # conversazione ha lavoro interrotto mai detto, riparte con un primo prompt; il SessionStart le elenca cosa
    local rotti; rotti="$(python3 "$CM_SCRIPTS/cm-jobs.py" interrupted "$tr" --unreported 2>/dev/null)"
    if [ -n "$rotti" ] && [ "$rotti" != "[]" ]; then
      opz+=(--prompt "$(cm_msg restore.resume_prompt)"); modo="$modo +interrotti"
    elif [ "${5:-0}" = 1 ]; then   # 27/12: caduta a meta' turno: senza un prompt resterebbe ferma dov'era
      opz+=(--prompt "$(cm_msg restore.crash_prompt)"); modo="$modo +interrotti"
    fi
  fi
  case "${4:-}" in ''|-) ;; *) opz+=(--effort "$4"); modo="$modo $4" ;; esac
  [ "${#CADUTE[@]}" -gt 0 ] && opz+=(--window)   # dal cron: launch recupera il display, come «Riprendi» dell'app
  [ -n "$2" ] && opz+=(--account "$2")
  return 0
}

DA_FARE=()
for r in ${RIGHE[@]+"${RIGHE[@]}"}; do
  IFS=$'\t' read -r nome cartella acct fonte sid sforzo turno <<<"$r"
  if cm_tmux has-session -t "=$nome" 2>/dev/null; then echo "  $(cm_msg restore.alive "name=$nome")"; continue; fi
  [ -d "$cartella" ] || { echo "  $(cm_msg restore.gone "name=$nome" "dir=$cartella")"; continue; }
  DA_FARE+=("$r")
done
[ "${#DA_FARE[@]}" -gt 0 ] || { cm_msg restore.nothing; exit 0; }

cm_msg restore.todo "n=${#DA_FARE[@]}" "saved=$SALVATO"
for r in ${DA_FARE[@]+"${DA_FARE[@]}"}; do
  IFS=$'\t' read -r nome cartella acct fonte sid sforzo turno <<<"$r"; come_riprendere "$cartella" "$acct" "$sid" "$sforzo" "$turno"
  printf '  %-28s %-13s %-40s %-24s %s\n' "$nome" "$acct" "$cartella" "$fonte" "$modo"
  [ "$modo" = continue ] && echo "    $(cm_msg restore.continue_no_id "name=$nome")"
done
# modalita' scheda (terminal.open_as_tab, 11/09/2026): tutte in UNA finestra del Terminale, quindi in
# SEQUENZA (una duplicazione per volta, ~20 s l'una), non in parallelo
A_SCHEDE=no
if [ "${CM_TERMINAL_OPEN_AS_TAB:-true}" = true ] && [ "$("$CM_SCRIPTS/cm-terminal.sh" detect)" = chromeos ]; then
  A_SCHEDE=si
  IFS=$'\t' read -r nome cartella acct fonte sid sforzo turno <<<"${DA_FARE[0]}"
  piano=$(python3 "$CM_SCRIPTS/cm-tile.py" open-tab "$nome" --dry-run 2>/dev/null) && echo "  $(cm_msg restore.as_tabs "plan=$piano")"
fi
[ "$PROVA" = si ] && exit 0
if [ "$CONFERMA" = si ]; then
  if [ -t 0 ]; then
    read -r -t "$CM_RESTORE_CONFIRM_TIMEOUT_S" -p "$(cm_msg restore.confirm "s=$CM_RESTORE_CONFIRM_TIMEOUT_S") " risp || risp=s
    case "${risp:-s}" in [nN]*) cm_msg restore.aborted; exit 0 ;; esac   # n, N, no, No
  else
    # senza terminale nessuno puo' rispondere: si ferma alla lista (come --dry-run) e dice
    # come eseguire davvero. Un `restore` letto «per vedere» da una sessione Claude rilanciava
    # tutto (master, 09/09/2026 23:20).
    cm_msg restore.no_tty
    exit 0
  fi
fi

# tutte in parallelo tranne l'ultima (restore.last), che va per ultima
ULTIMA=""
for r in ${DA_FARE[@]+"${DA_FARE[@]}"}; do
  IFS=$'\t' read -r nome cartella acct fonte sid sforzo turno <<<"$r"
  if [ "$nome" = "$CM_RESTORE_LAST" ]; then ULTIMA="$r"; continue; fi
  come_riprendere "$cartella" "$acct" "$sid" "$sforzo" "$turno"
  if [ "$A_SCHEDE" = si ]; then
    "$CM_SCRIPTS/cm-launch.sh" "$cartella" ${opz[@]+"${opz[@]}"} >"$LOGDIR/$nome.log" 2>&1 \
      && echo "  $(cm_msg restore.ok "name=$nome")" || echo "  $(cm_msg restore.failed "name=$nome" "log=$LOGDIR/$nome.log")"
  else
    ( "$CM_SCRIPTS/cm-launch.sh" "$cartella" ${opz[@]+"${opz[@]}"} >"$LOGDIR/$nome.log" 2>&1 \
        && echo "  $(cm_msg restore.ok "name=$nome")" || echo "  $(cm_msg restore.failed "name=$nome" "log=$LOGDIR/$nome.log")" ) &
  fi
done
wait
if [ -n "$ULTIMA" ]; then
  IFS=$'\t' read -r nome cartella acct fonte sid sforzo turno <<<"$ULTIMA"
  come_riprendere "$cartella" "$acct" "$sid" "$sforzo" "$turno"
  "$CM_SCRIPTS/cm-launch.sh" "$cartella" ${opz[@]+"${opz[@]}"} >"$LOGDIR/$nome.log" 2>&1 \
    && echo "  $(cm_msg restore.ok "name=$nome")" || echo "  $(cm_msg restore.failed "name=$nome" "log=$LOGDIR/$nome.log")"
fi
cm_msg restore.done; cm_tmux list-sessions -F '  #{session_name}' 2>/dev/null
# il bot del telefono riparte subito col ripristino, senza aspettare il cron (mandato 11/09 18:30)
