#!/usr/bin/env bash
# Funzioni comuni degli script bash di supervisor. Si fa `source`.
#
# Carica la configurazione UNA volta (export CM_* + MSG_*), poi:
#   cm_tmux ...              tmux con il socket giusto (CM_TMUX_ARGS nei test, tmux.socket in config)
#   cm_account_of_name NOME  account dal prefisso tmux (prefisso piu' lungo vince; "" = quello senza prefisso); per
#                            la sessione della radice, che non ha prefisso, l'account della sua cartella
#   cm_get ACCOUNT CAMPO     campo di un account (CONFIG_DIR, TMUX_PREFIX, SHAPE, SHELL_COMMAND, LABEL)
#   cm_msg CHIAVE k=v ...    messaggio formattato nella lingua configurata
#   cm_orphan_hook           hook tmux session-closed: chiude i claude rimasti senza pannello (28/10/2026)
CM_SCRIPTS="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
# T81 (11/09/2026, dal polso dell'utente): dal cron PATH=/usr/bin:/bin e `claude` (link in ~/.local/bin)
# non si trova: il bot rispondeva «AVVIO FALLITO». Ogni script passa di qui: si antepone una volta.
case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) export PATH="$HOME/.local/bin:/usr/local/bin:$PATH" ;;
esac
# 11/11 (supervisor-macos-11-11): su macOS tmux sta in /opt/homebrew/bin (Homebrew su Apple Silicon) e lsof, sysctl in
# /usr/sbin: dal cron e dal demone del relay, col PATH ridotto, «tmux non installato»
if [ "$(uname -s 2>/dev/null)" = Darwin ]; then
  for _cm_d in /opt/homebrew/bin /usr/local/bin /usr/sbin /sbin; do
    case ":$PATH:" in *":$_cm_d:"*) ;; *) [ -d "$_cm_d" ] && PATH="$PATH:$_cm_d" ;; esac
  done
  export PATH; unset _cm_d
fi
# setsid (util-linux) su macOS non c'e': staccato vuol dire senza, il figlio parte comunque in fondo (&)
cm_setsid() { if command -v setsid >/dev/null 2>&1; then setsid "$@"; else "$@"; fi; }
# Una volta per catena di script, ma legata a QUALE config: la chiave e' file, data di modifica e home.
# Con il solo «1» (fino al 14/09/2026) le CM_* passavano dal server tmux, partito da uno script al boot, a
# ogni sessione e ai suoi figli: un test con la sua config e il suo tmux scriveva nel registro colori vero
# e potava le sessioni vive (schede e polso con colori diversi); e una config cambiata restava invisibile.
_cm_cfg="${CC_SUPERVISOR_CONFIG:-${TEAM_SUPERVISOR_CONFIG:-${CLAUDE_MASTER_CONFIG:-${CM_HOME:-$HOME}/.config/cc-supervisor/config.json}}}"
_cm_key="$_cm_cfg|$(date -r "$_cm_cfg" +%s 2>/dev/null)|${CM_HOME:-}|$HOME"
if [ "${CM_CONFIG_LOADED:-}" != "$_cm_key" ]; then
  eval "$(python3 "$CM_SCRIPTS/cm-config.py" --sh)"
  export CM_CONFIG_LOADED="$_cm_key"
fi
unset _cm_cfg _cm_key

# 24/11/2026 (supervisor-lancio-ambiente-24-11): le variabili che Claude Code mette nell'ambiente dei suoi figli (la sessione, il
# relay dei messaggi, il plugin, lo sforzo scelto). Una sessione lanciata dal Bash della master le ereditava, anche
# dall'ambiente globale del server tmux: sul Chromebook 16 variabili della master 27560c52 del 20/11, e con
# CLAUDE_CODE_EFFORT_LEVEL=max e CLAUDE_EFFORT=max ogni sessione girava a max invece dello sforzo dei settings. Il lancio
# le toglie tutte (CM_ENV_UNSET, argomenti di env); restano CLAUDE_CONFIG_DIR, che il lancio imposta per l'account, le
# preferenze come CLAUDE_CODE_DISABLE_CFC_PROMPT e quello che il profilo rimette. Copia in cm-adapters.py (CHILD_ENV)
CM_CHILD_ENV="CLAUDECODE CLAUDE_CODE_BRIDGE_SESSION_ID CLAUDE_CODE_CHILD_NOTES_DIR CLAUDE_CODE_CHILD_SESSION CLAUDE_CODE_EFFORT_LEVEL CLAUDE_CODE_ENTRYPOINT CLAUDE_CODE_MESSAGING_SOCKET CLAUDE_CODE_MESSAGING_TOKEN CLAUDE_CODE_SESSION_ATTENDED CLAUDE_CODE_SESSION_ID CLAUDE_CODE_SSE_PORT CLAUDE_EFFORT CLAUDE_ENV_FILE CLAUDE_PID CLAUDE_PLUGIN_DATA CLAUDE_PLUGIN_ROOT CLAUDE_PROJECT_DIR"
CM_ENV_UNSET=()
for _cm_v in $CM_CHILD_ENV; do CM_ENV_UNSET+=(-u "$_cm_v"); done
unset _cm_v

# 22/12/2026 (issue 9, supervisor-messaggi-ambiente-22-12): fino alla 0.8.267 il catalogo dei messaggi era esportato intero
# (MSG_*, 2.052 variabili, 176 KB): il server tmux nato da qui lo passava a ogni sessione, e bash le importa a ogni avvio
# (cm-fast.sh pre, a ogni comando Bash: 96 ms con, 10 senza). Non si esporta piu' (un testo si chiede a cm_msg); chi lo
# eredita da una sessione di prima lo toglie qui, e cm_tmux_clean_env lo toglie dal server. Solo i nomi del catalogo
cm_msg_vars() { sed -n 's/^ *"\([a-z0-9_.]*\)" *:.*/\1/p' "$CM_SCRIPTS/../messages/en.json" | tr 'a-z.' 'A-Z_' | sed 's/^/MSG_/'; }
if [ -n "${MSG_RESTORE_SRC_REGISTRY+x}" ]; then
  # shellcheck disable=SC2046
  unset $(cm_msg_vars)
fi

cm_tmux() {
  # shellcheck disable=SC2086
  if [ -n "${CM_TMUX_ARGS:-}" ]; then tmux $CM_TMUX_ARGS "$@"
  elif [ -n "${CM_TMUX_SOCKET:-}" ]; then tmux -L "$CM_TMUX_SOCKET" "$@"
  else tmux "$@"; fi
}

# quanti client tmux guardano la sessione $1 (0 anche se non c'e')
cm_attached() {
  cm_tmux list-sessions -F '#{session_name} #{session_attached}' 2>/dev/null | awk -v n="$1" '$1 == n {k = $2} END {print k + 0}'
}

cm_tmux_clean_env() {  # toglie le variabili di CM_CHILD_ENV dall'ambiente globale del server tmux (24/11/2026)
  # Il server le prende da chi lo avvia (la master, dal suo Bash) e le passa a ogni sessione aperta a mano nel tmux;
  # una volta tolte, le sessioni gia' aperte restano come sono
  # 22/12/2026: e i messaggi (MSG_*) che un supervisor di prima ci ha lasciato, migliaia: un comando solo per tutte
  local now drop
  now="$(cm_tmux show-environment -g 2>/dev/null | sed -n 's/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p')"
  drop="$(printf '%s\n' $CM_CHILD_ENV; case "$now" in *MSG_RESTORE_SRC_REGISTRY*) cm_msg_vars ;; esac)"
  drop="$(awk 'NR == FNR {d[$0]; next} $0 in d {print "set-environment -g -u " $0}' <(printf '%s\n' "$drop") <(printf '%s\n' "$now"))"
  [ -n "$drop" ] && printf '%s\n' "$drop" | cm_tmux source-file - 2>/dev/null
  return 0
}

cm_orphan_hook() {  # l'hook session-closed del server tmux: alla morte di una sessione si chiudono i claude rimasti senza pannello
  # 28/10/2026: il claude della master (PID 13277) e' rimasto vivo e occupato per 52 minuti dopo che il suo tmux era
  # stato rifatto, col suo Remote Control «master» registrato; SIGHUP e SIGTERM non lo fermavano. L'hook e' globale
  # e con un indice suo (73), per non togliere quelli della persona; si riscrive a ogni launch (idempotente). L'uscita
  # va in state_dir/orphans.log: quella di run-shell comparirebbe nel pannello attivo.
  local cfg="${CC_SUPERVISOR_CONFIG:-${TEAM_SUPERVISOR_CONFIG:-${CLAUDE_MASTER_CONFIG:-${CM_HOME:-$HOME}/.config/cc-supervisor/config.json}}}"
  local envs="HOME='$HOME' CC_SUPERVISOR_CONFIG='$cfg' CM_TMUX_ARGS='-S #{socket_path}'"
  [ -n "${CM_HOME:-}" ] && envs="$envs CM_HOME='$CM_HOME'"
  cm_tmux set-hook -g 'session-closed[73]' \
    "run-shell -b \"env $envs python3 '$CM_SCRIPTS/cm-sessions.py' --reap-orphans --now >/dev/null 2>&1\"" 2>/dev/null || true
}

cm_recover_display() {  # esporta il display del desktop se manca: 0 = recuperato
  # 14/09/2026: il server tmux ripartito al boot del 12/09 senza DISPLAY/WAYLAND_DISPLAY/XDG_RUNTIME_DIR li nega
  # a ogni sessione e ai suoi figli (restart, launch): cm-terminal saltava la finestra come headless (T57).
  # Solo sotto tmux (TMUX impostata): cron e i daemon restano headless. Solo con il socket del compositor vivo.
  # Con «force» (una finestra chiesta apposta: `launch --window`, come fa `reopen` dal polso, 15/09) anche fuori
  # da tmux: il relay nato da cron non ha display, ma chi tocca «Riprendi» vuole vedere la sessione sul desktop.
  # XDG_RUNTIME_DIR anche: senza, un WAYLAND_DISPLAY relativo non trova il socket.
  [ -z "${WAYLAND_DISPLAY:-}${DISPLAY:-}" ] && { [ -n "${TMUX:-}" ] || [ "${1:-}" = force ]; } || return 1
  local rt="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
  [ -S "$rt/wayland-0" ] && export XDG_RUNTIME_DIR="$rt" WAYLAND_DISPLAY=wayland-0
  [ -S "${CM_X11_SOCKET_DIR:-/tmp/.X11-unix}/X0" ] && export DISPLAY=:0
  [ -n "${WAYLAND_DISPLAY:-}${DISPLAY:-}" ]
}

# 11/11 (supervisor-macos-11-11): niente sintassi di bash 4 (${x^^}, ${x,,}, mapfile): macOS ha bash 3.2
cm_upper() { printf '%s' "$1" | tr '[:lower:]' '[:upper:]'; }
cm_lower() { printf '%s' "$1" | tr '[:upper:]' '[:lower:]'; }

# Vivo = il processo c'e' e non e' uno zombie, su Linux e su macOS (dove /proc non c'e'): kill -0, poi lo stato di ps
cm_pid_alive() {
  kill -0 "$1" 2>/dev/null || return 1
  case "$(ps -o stat= -p "$1" 2>/dev/null)" in Z*) return 1 ;; esac
  return 0
}

cm_get() {  # cm_get personale TMUX_PREFIX
  local v="CM_ACCOUNTS_$(cm_upper "$1")_${2}"
  v="${v//-/_}"
  printf '%s' "${!v:-}"
}

cm_account_of_name() {
  local nome="$1" best="" bestlen=-1 acc pfx
  # 16/11/2026: la sessione della radice non ha prefisso; il suo account e' quello della cartella della radice
  if [ "$nome" = "${CM_WORKSPACE_ROOT_SESSION_NAME:-master}" ]; then
    acc="$(python3 "$CM_SCRIPTS/cm-config.py" --account-for "$(eval echo "$CM_WORKSPACE_ROOT")" 2>/dev/null)"
    [ -n "$acc" ] && { printf '%s' "$acc"; return; }
  fi
  for acc in $CM_ACCOUNTS_KEYS; do
    pfx="$(cm_get "$acc" TMUX_PREFIX)"
    if [ -z "$pfx" ]; then
      [ "$bestlen" -lt 0 ] && { best="$acc"; bestlen=0; }
    elif [ "${nome#"$pfx"}" != "$nome" ] && [ "${#pfx}" -gt "$bestlen" ]; then
      best="$acc"; bestlen="${#pfx}"
    fi
  done
  printf '%s' "${best:-$CM_DEFAULT_ACCOUNT}"
}

cm_msg() {
  python3 "$CM_SCRIPTS/cm-config.py" --msg "$@"
}
