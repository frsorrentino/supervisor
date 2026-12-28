#!/usr/bin/env bash
# supervisor report — inoltra una segnalazione (screenshot + testo) alla sessione del progetto.
#
# E' il gesto piu' frequente dal telefono: arriva uno screenshot di un cliente,
# va archiviato nel progetto giusto e la sessione di quel progetto deve
# riceverlo con il testo. Tre passi che diventano uno.
#
# Uso: supervisor report <progetto> <immagine|-> "testo" [--no-launch] [--session NOME]     (it: --senza-lancio)
#   <progetto>   nome o pezzo del nome della cartella (sito, cliente-a): si cerca in
#                `workspace.project_dirs` sotto la radice, prima esatto, poi prefisso, poi sottostringa;
#                un percorso assoluto di una cartella esistente si prende cosi' com'e' (il relay, contratto 1.19)
#   --session    consegna a quella sessione (tmux, --bg col solo socket o remota) invece che a quella col nome di
#                launch (field-notes-2 accanto a field-notes): deve esistere, non si lancia
#   <immagine>   percorso del file (png/jpg/webp/gif); "-" per nessuna immagine
#   --no-launch  se la sessione non c'e', non la lancia: archivia e basta
#
# Copia l'immagine in `<progetto>/<report.subdir>/<data>-<slug>.<ext>` (chmod 644,
# cosi' la sessione la legge), trova la sessione (tmux o --bg) con lo stesso nome che
# darebbe `launch` (o la lancia, account dedotto dal percorso) e le consegna il
# testo con il percorso dell'immagine via `talk --no-wait` (socket se c'e', tmux
# altrimenti). Non aspetta la risposta.
# Una sessione su un altro host (--session HOST:nome, o una lanciata con launch --host) riceve l'immagine anche la':
# cm-report-host.py la scrive nella sua cartella sull'host come gli allegati del relay, e nel prompt va il percorso
# dell'host (27/11/2026). Se l'host non la prende, exit 7 e niente prompt con un percorso che la' non si apre.
set -u
source "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/cm-lib.sh"

PROGETTO="${1:-}"; IMG="${2:-}"; TESTO="${3:-}"; LANCIO=si; SESSIONE=""
set -- "${@:4}"
while [ $# -gt 0 ]; do case "$1" in --no-launch|--senza-lancio) LANCIO=no ;; --session) SESSIONE="${2:-}"; shift ;; esac; shift; done
[ -n "$PROGETTO" ] && [ -n "$IMG" ] && [ -n "$TESTO" ] || { cm_msg report.usage >&2; exit 2; }
ROOT="$(eval echo "$CM_WORKSPACE_ROOT")"

trova() {  # le cartelle di progetto candidate (figlie dirette di ogni project_dir)
  local d
  for d in $CM_WORKSPACE_PROJECT_DIRS; do
    find "$ROOT/$d" -mindepth 1 -maxdepth 1 -type d 2>/dev/null
  done | grep -v -E "/($(echo "$CM_WORKSPACE_EXCLUDED_DIRS" | tr ' ' '|'))$" | sort -u
}
CAND=""
case "$PROGETTO" in /*) [ -d "$PROGETTO" ] && CAND="$(cd "$PROGETTO" && pwd -P)" ;; esac
[ -n "$CAND" ] || CAND=$(trova | grep -iE "/$PROGETTO$" | head -1)
[ -n "$CAND" ] || CAND=$(trova | grep -iE "/$PROGETTO[^/]*$" | head -1)
[ -n "$CAND" ] || CAND=$(trova | grep -iE "/[^/]*$PROGETTO[^/]*$" | head -1)
if [ -z "$CAND" ]; then
  cm_msg report.no_project "project=$PROGETTO" >&2
  echo "  $(trova | grep -i "${PROGETTO:0:3}" | xargs -n1 basename 2>/dev/null | tr '\n' ' ')" >&2
  exit 3
fi
CARTELLA="$CAND"
NOME_CARTELLA=$(basename "$CARTELLA")

# --- archivio dell'immagine -------------------------------------------------------
# 28/12/2026 (supervisor-filmati-parole-28-12): un filmato va nella casella della sessione (.claude-master-inbox, mai in un
# commit), con le parole col minuto e i fotogrammi dei momenti accanto (cm-film.py)
FILM=no
case "$(cm_lower "${IMG##*.}")" in mp4|m4v|mov|webm|mkv|3gp|avi) FILM=si; [ -f "$IMG" ] || { cm_msg report.no_image "path=$IMG" >&2; exit 4; } ;; esac
PERCORSO_IMG=""
if [ "$IMG" != "-" ] && [ "$FILM" = no ]; then
  [ -f "$IMG" ] || { cm_msg report.no_image "path=$IMG" >&2; exit 4; }
  EXT="${IMG##*.}"; EXT="$(cm_lower "$EXT")"
  case " $CM_REPORT_IMAGE_EXTS " in *" $EXT "*) ;; *) EXT=png ;; esac
  # 16/10/2026: per caratteri, non per byte (cut -c e tr di GNU contano i byte: «più» spezzata a meta' dava un nome
  # non UTF-8, e la riga col percorso spariva dal messaggio)
  SLUG=$(python3 -c 'import re, sys; print(re.sub(r"\W+|_", "-", sys.argv[1].lower())[:40].strip("-"))' "$TESTO")
  [ -n "$SLUG" ] || SLUG=report
  DEST_DIR="$CARTELLA/$CM_REPORT_SUBDIR"
  mkdir -p "$DEST_DIR"
  PERCORSO_IMG="$DEST_DIR/$(date +%Y-%m-%d)-$SLUG.$EXT"
  n=1; while [ -e "$PERCORSO_IMG" ]; do n=$((n+1)); PERCORSO_IMG="$DEST_DIR/$(date +%Y-%m-%d)-$SLUG-$n.$EXT"; done
  cp "$IMG" "$PERCORSO_IMG" && chmod 644 "$PERCORSO_IMG"
fi

# --- sessione del progetto: lo stesso nome che darebbe launch ------------------------
ACC="$CM_DEFAULT_ACCOUNT"; bestlen=0
while IFS=$'\t' read -r p a; do
  [ -n "$p" ] || continue
  case "$CARTELLA/" in "$p"/*) [ "${#p}" -gt "$bestlen" ] && { ACC="$a"; bestlen="${#p}"; } ;; esac
done <<<"$CM_FOLDER_MAP"
NOME="$(cm_get "$ACC" TMUX_PREFIX)$(printf '%s' "$NOME_CARTELLA" | sed 's/[^A-Za-z0-9]/-/g')"
# 17/10/2026 (dal vivo alle 15:34: due segnalazioni a una sessione lanciata con --bg, rifiutate): la sessione si cerca con
# la stessa fonte di talk (registro peer, per nome o per nome tmux, e host remoti), non solo in tmux. Una --bg non sta
# in tmux: con has-session --session dava exit 6 e senza --session report lanciava un doppione (il 15/10 l'app in crash)
esiste() { python3 "$CM_SCRIPTS/cm-talk.py" find "$1" 2>/dev/null; }
if [ -n "$SESSIONE" ]; then
  esiste "$SESSIONE" || { cm_msg report.no_session "name=$SESSIONE" >&2; exit 6; }
  NOME="$SESSIONE"
fi
if ! esiste "$NOME"; then
  if [ "$LANCIO" = no ]; then
    [ "$FILM" = no ] || PERCORSO_IMG="$(python3 "$CM_SCRIPTS/cm-film.py" deliver "$NOME" "$IMG" --cwd "$CARTELLA" | head -1)"
    cm_msg report.archived "path=${PERCORSO_IMG:-(-)}"
    cm_msg report.not_delivered "name=$NOME"
    exit 0
  fi
  cm_msg report.launching "name=$NOME" >&2
  "$CM_SCRIPTS/cm-launch.sh" "$CARTELLA" --no-window >&2 || { cm_msg report.launch_failed >&2; exit 5; }
fi

# --- l'immagine sull'host di una sessione remota ------------------------------------
# 27/11/2026 (supervisor-report-win-27-11): verso win:supervisor-app l'immagine restava solo nel progetto di qui, e la
# sessione riceveva un percorso di questo computer, che su win non si apre (la master l'ha copiata a mano). Ora la scrive
# sull'host la stessa via degli allegati del relay (contratto 1.50), e nel prompt va il percorso dell'host; l'archivio
# di qui resta come prima
PERCORSO_PROMPT="$PERCORSO_IMG"
if [ -n "$PERCORSO_IMG" ] && python3 "$CM_SCRIPTS/cm-rsession.py" resolve "$NOME" >/dev/null 2>&1; then
  PERCORSO_PROMPT="$(python3 "$CM_SCRIPTS/cm-report-host.py" "$NOME" "$PERCORSO_IMG" "$TESTO")" || exit 7
fi

# --- consegna, senza aspettare la risposta ---------------------------------------
PROMPT="$(cm_msg report.prompt "date=$(date +%d/%m/%Y)" "text=$TESTO")"
if [ -n "$PERCORSO_IMG" ]; then
  RIGA_IMG="$(cm_msg report.prompt_image "path=$PERCORSO_PROMPT")"
  # la riga col percorso non sparisce mai in silenzio: se il messaggio non esce, il percorso nudo e un avviso
  [ -n "$RIGA_IMG" ] || { RIGA_IMG="$PERCORSO_PROMPT"; echo "report: prompt_image line failed, path sent bare" >&2; }
  PROMPT="$PROMPT
$RIGA_IMG"
fi
if [ "$FILM" = si ]; then
  RIGHE_FILM="$(python3 "$CM_SCRIPTS/cm-film.py" deliver "$NOME" "$IMG" --cwd "$CARTELLA")" || exit 7
  PROMPT="$PROMPT
${RIGHE_FILM#*$'\n'}"
fi
NATIVO=no python3 "$CM_SCRIPTS/cm-talk.py" talk "$NOME" "$PROMPT" --no-wait --no-native-hint 2>"$CM_STATE_DIR/report-talk.err" || {
  cat "$CM_STATE_DIR/report-talk.err" >&2; exit 5; }
VIA=$(grep -o 'via [a-z]*' "$CM_STATE_DIR/report-talk.err" | head -1)
# T18: per la via tmux un testo lungo entra come "Pasted text" e Claude Code a volte
# non lo spedisce con l'Invio della stessa raffica: se e' rimasto nel campo, un
# secondo Invio lo manda. E' testo nostro, non un suggerimento.
if [ "$VIA" = "via tmux" ]; then
  sleep 3
  if cm_tmux capture-pane -p -t "$NOME" 2>/dev/null | grep -q 'Pasted text'; then cm_tmux send-keys -t "$NOME" Enter; fi
fi
cm_msg report.delivered "name=$NOME" "project=$NOME_CARTELLA" "via=${VIA#via }"
[ -n "$PERCORSO_IMG" ] && echo "  $(cm_msg report.image_line "path=$PERCORSO_IMG")"
[ "$FILM" = si ] && echo "  $(cm_msg report.film_line "path=${RIGHE_FILM%%$'\n'*}")"
[ "$PERCORSO_PROMPT" != "$PERCORSO_IMG" ] && echo "  $(cm_msg report.host_image_line "path=$PERCORSO_PROMPT")"
cm_msg report.followup "name=$NOME"
