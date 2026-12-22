#!/usr/bin/env bash
# supervisor — apertura di una finestra di terminale attaccata a una sessione tmux.
#
#   cm-terminal.sh open <nome> [ephemeral]   apre la finestra (backend da config, `auto` = rilevato)
#   cm-terminal.sh detect                    stampa il backend che userebbe
#   cm-terminal.sh pending <nome>            exit 0 se una scheda di Yakuake per <nome> c'e' gia' e aspetta di essere vista
#
# Backend: chromeos (garcon, Terminale di ChromeOS) · gnome (gnome-terminal) ·
# kitty · konsole (KDE: una scheda della finestra aperta) · yakuake (KDE: una scheda nuova, via D-Bus) ·
# iterm2 · macos-terminal ·
# wt (Windows Terminal + WSL) · none ·
# fake (test: registra la chiamata in CM_TERMINAL_FAKE_LOG, e con
# CM_TERMINAL_FAKE_ATTACH=1 attacca davvero un client tmux su uno pty).
#
# Ogni backend esegue `supervisor attach <nome> [ephemeral]` (il dispatcher
# del plugin): argomenti senza trattini, cosi' passano integri dal parser di
# garcon (T6). Senza display (cron, headless) si salta in silenzio (T57).
# CM_TERMINAL_DRY_RUN=1 stampa il comando invece di eseguirlo (test D8: i
# backend non provabili qui si verificano sull'argv).
set -u
source "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/cm-lib.sh"
DISPATCH="$CM_PLUGIN_DIR/scripts/supervisor"

cm_terminal_detect() {
  case "${CM_TERMINAL_BACKEND:-auto}" in
    auto) ;;
    *) printf '%s' "$CM_TERMINAL_BACKEND"; return ;;
  esac
  # 19/11/2026 (supervisor-master-riconosciuta-19-11): dentro WSL la finestra e' Windows Terminal, prima di ogni altro
  if [ -n "${WSL_DISTRO_NAME:-}" ] && { [ -n "${WT_SESSION:-}" ] || command -v wt.exe >/dev/null 2>&1; }; then printf wt
  elif [ -x "$CM_TERMINAL_GARCON" ]; then printf chromeos
  elif [ "${TERM_PROGRAM:-}" = "iTerm.app" ]; then printf iterm2
  elif [ "${TERM_PROGRAM:-}" = "Apple_Terminal" ]; then printf macos-terminal
  # 04/12/2026 (KDE): prima il terminale in cui si e' (kitty, poi Konsole: un kitty aperto da Konsole ne eredita
  # KONSOLE_VERSION), poi quelli installati; Konsole per ultima, cosi' chi ha kitty o gnome-terminal non cambia
  elif [ -n "${KITTY_WINDOW_ID:-}" ]; then printf kitty
  elif [ -n "${KONSOLE_VERSION:-}" ]; then printf konsole
  elif command -v kitty >/dev/null 2>&1; then printf kitty
  elif [ -n "${WT_SESSION:-}" ] || command -v wt.exe >/dev/null 2>&1; then printf wt
  elif command -v gnome-terminal >/dev/null 2>&1; then printf gnome
  elif command -v konsole >/dev/null 2>&1; then printf konsole
  else printf none; fi
}

run_detached() {  # esegue staccato dal terminale corrente, oppure stampa (dry run)
  if [ "${CM_TERMINAL_DRY_RUN:-}" = 1 ]; then printf '%q ' "$@"; echo; return 0; fi
  cm_setsid "$@" >/dev/null 2>&1 < /dev/null &   # 11/11: su macOS senza setsid (la finestra di Terminale non si apriva)
}

# 11/12/2026 (supervisor-yakuake-11-12): il maintainer vuole le sessioni in Yakuake, non in Konsole. Yakuake non ha una riga di
# comando per «scheda nuova con questo comando»: si passa da D-Bus (qdbus6, qdbus se manca). addSession apre la scheda,
# setTabTitle le da' il titolo della sessione (provato: resta, l'OSC 0 di attach non lo sovrascrive), runCommandInTerminal
# scrive nella shell « exec <dispatcher> attach NOME [ephemeral]»: con exec la shell diventa attach, e quando attach esce
# la scheda si chiude da sola (provato sullo Yoga l'11/12); lo spazio in testa lo tiene fuori dalla cronologia.
# Non invadente: la scheda attiva torna quella di prima (raiseSession) e Yakuake chiuso resta chiuso (niente
# toggleWindowState). Yakuake spento si avvia e si aspetta il suo nome su D-Bus; appena avviato si usa la sua prima
# scheda, invece di lasciarne una vuota. Mai Konsole al suo posto: senza Yakuake o senza risposta, errore e uscita 3.
# 22/12/2026 (supervisor-schede-doppie-22-12): da quando Yakuake si accende alla prima volta che la sua finestra si apre, una
# scheda nuova non ha shell: il comando aspetta e parte quando la scheda si vede (riprodotto con Yakuake 26.08 in un KWin
# virtuale; con la finestra gia' vista una volta la shell parte subito). launch non vedeva l'aggancio e ne creava una
# seconda: nove schede per quattro sessioni, tutte partite insieme ore dopo. Ogni scheda creata si annota (processo di
# Yakuake e id della scheda): finche' c'e', per quella sessione non se ne crea un'altra.
yakuake_setup() {   # il client D-Bus in YQ e il bus di sessione; 1 = niente qdbus
  YQ="$(command -v qdbus6 || command -v qdbus)" || return 1
  # il relay e cron non hanno l'indirizzo del bus di sessione: quello di systemd, se c'e'
  if [ -z "${DBUS_SESSION_BUS_ADDRESS:-}" ]; then
    local bus="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/bus"
    [ -S "$bus" ] && export DBUS_SESSION_BUS_ADDRESS="unix:path=$bus"
  fi
  return 0
}
yq() { timeout 10 "$YQ" org.kde.yakuake "$@" 2>/dev/null; }
yakuake_pid() { timeout 10 "$YQ" org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus.GetConnectionUnixProcessID org.kde.yakuake 2>/dev/null; }
yakuake_note() { printf '%s/yakuake-tabs/%s' "$CM_STATE_DIR" "$(printf '%s' "$1" | tr '/' '_')"; }
yakuake_pending() {
  local f pid sid
  f="$(yakuake_note "$1")"; [ -f "$f" ] || return 1
  yakuake_setup || return 1
  read -r pid sid < "$f" || return 1
  [ -n "$pid" ] && [ -n "$sid" ] && [ "$(yakuake_pid)" = "$pid" ] || return 1
  case ",$(yq /yakuake/sessions sessionIdList)," in *",$sid,"*) return 0 ;; *) return 1 ;; esac
}

yakuake_open() {
  local nome="$1" mode="${2:-}" sid tid prev cmd avviato=no i titolo="$1" pid nota
  cmd=" exec $(printf '%q ' "$DISPATCH" attach "$nome" ${mode:+"$mode"})"
  cmd="${cmd% }"
  if [ "${CM_TERMINAL_DRY_RUN:-}" = 1 ]; then printf 'yakuake tab %s:%s\n' "$nome" "$cmd"; return 0; fi
  yakuake_setup || { cm_msg terminal.backend_missing "backend=yakuake" "bin=qdbus6" >&2; return 3; }
  # mai una seconda scheda: la sessione e' gia' attaccata da qualche parte, o la sua scheda aspetta di essere vista
  [ "$(cm_attached "$nome")" -gt 0 ] && return 0
  yakuake_pending "$nome" && return 0
  if ! prev="$(yq /yakuake/sessions activeSessionId)" || ! [[ "$prev" =~ ^-?[0-9]+$ ]]; then
    command -v yakuake >/dev/null 2>&1 || { cm_msg terminal.backend_missing "backend=yakuake" "bin=yakuake" >&2; return 3; }
    run_detached yakuake
    avviato=si
    for i in $(seq 1 $(( ${CM_TERMINAL_YAKUAKE_WAIT_S:-10} * 4 ))); do
      prev="$(yq /yakuake/sessions activeSessionId)" && [[ "$prev" =~ ^[0-9]+$ ]] && break
      prev=""; sleep 0.25
    done
    [ -n "$prev" ] || { cm_msg terminal.yakuake_no_dbus "s=${CM_TERMINAL_YAKUAKE_WAIT_S:-10}" >&2; return 3; }
  fi
  if [ "$avviato" = si ]; then
    sid="$prev"
  else
    sid="$(yq /yakuake/sessions addSession)"
    [[ "$sid" =~ ^[0-9]+$ ]] || { cm_msg terminal.yakuake_no_dbus "s=10" >&2; return 3; }
    [ "$prev" -ge 0 ] && yq /yakuake/sessions raiseSession "$prev" >/dev/null
  fi
  tid="$(yq /yakuake/sessions terminalIdsForSessionId "$sid")"; tid="${tid%%,*}"
  [[ "$tid" =~ ^[0-9]+$ ]] || { cm_msg terminal.yakuake_no_dbus "s=10" >&2; return 3; }
  # 11/12/2026 (heads-up dal telefono): nel titolo il pallino colorato che attach scrive con OSC 0 e Konsole mostrava
  # (tabtitle=%w), non il nome nudo: Yakuake tiene il titolo di setTabTitle e ignora l'OSC 0, quindi lo stesso titolo
  # qui, da cm-color.sh (il colore sta nel registro della sessione viva: lo stesso che attach chiede dopo)
  if [ "${CM_TABS_TITLE:-true}" = true ]; then titolo="$("$CM_SCRIPTS/cm-color.sh" "$nome" 2>/dev/null)" || titolo="$nome"; fi
  yq /yakuake/tabs setTabTitle "$sid" "${titolo:-$nome}" >/dev/null
  yq /yakuake/sessions runCommandInTerminal "$tid" "$cmd" >/dev/null || { cm_msg terminal.yakuake_no_dbus "s=10" >&2; return 3; }
  nota="$(yakuake_note "$nome")"; pid="$(yakuake_pid)"
  [ -n "$pid" ] && mkdir -p "${nota%/*}" && printf '%s %s\n' "$pid" "$sid" > "$nota"
  return 0
}

cm_terminal_open() {
  local nome="$1" mode="${2:-}" be
  be="$(cm_terminal_detect)"
  case "$be" in
    chromeos|gnome|kitty|konsole|yakuake)
      if [ -z "${WAYLAND_DISPLAY:-}${DISPLAY:-}" ] && [ "$CM_TERMINAL_HEADLESS_SKIP" = true ]; then
        [ "${CM_TERMINAL_DRY_RUN:-}" = 1 ] && echo "skip: headless"
        return 0
      fi ;;
  esac
  case "$be" in
    chromeos)
      [ -x "$CM_TERMINAL_GARCON" ] || { cm_msg terminal.backend_missing "backend=chromeos" "bin=$CM_TERMINAL_GARCON" >&2; return 3; }
      # «sempre tutte schede» (terminal.open_as_tab, 11/09/2026): prima come scheda di una finestra
      # gia' aperta (cm-tile.py open-tab: duplicazione + segnaposto; senza finestre ne apre UNA semplice);
      # garcon col comando attach solo senza bridge (exit 5), con open_as_tab false, o quando
      # `tile` vuole apposta una finestra app nuova (CM_TERMINAL_FORCE_WINDOW=1)
      if [ "${CM_TERMINAL_OPEN_AS_TAB:-true}" = true ] && [ "${CM_TERMINAL_FORCE_WINDOW:-}" != 1 ] && [ "${CM_TERMINAL_DRY_RUN:-}" != 1 ]; then
        python3 "$CM_SCRIPTS/cm-tile.py" open-tab "$nome" ${mode:+"$mode"}; local rc=$?
        [ "$rc" -eq 0 ] && return 0
        [ "$rc" -eq 5 ] || return "$rc"
      fi
      run_detached "$CM_TERMINAL_GARCON" --client --terminal "$DISPATCH" attach "$nome" ${mode:+"$mode"} ;;
    gnome)
      run_detached gnome-terminal --title "$nome" -- "$DISPATCH" attach "$nome" ${mode:+"$mode"} ;;
    kitty)
      run_detached kitty --title "$nome" "$DISPATCH" attach "$nome" ${mode:+"$mode"} ;;
    konsole)
      # 04/12/2026 (KDE): con terminal.open_as_tab una scheda della finestra di Konsole gia' aperta (--new-tab; senza
      # finestre Konsole ne apre una), come le schede del Terminale di ChromeOS. tabtitle=%w: nella scheda il titolo
      # che attach scrive con OSC 0 (nome e colore), non «cartella : programma». -e per ultimo: il resto e' il comando.
      if [ "${CM_TERMINAL_OPEN_AS_TAB:-true}" = true ] && [ "${CM_TERMINAL_FORCE_WINDOW:-}" != 1 ]; then
        run_detached konsole --new-tab -p tabtitle=%w -e "$DISPATCH" attach "$nome" ${mode:+"$mode"}
      else
        run_detached konsole -p tabtitle=%w -e "$DISPATCH" attach "$nome" ${mode:+"$mode"}
      fi ;;
    yakuake)
      yakuake_open "$nome" "$mode" ;;
    iterm2)
      run_detached osascript -e "tell application \"iTerm2\" to create window with default profile command \"$DISPATCH attach $nome ${mode}\"" ;;
    macos-terminal)
      run_detached osascript -e "tell application \"Terminal\" to do script \"$DISPATCH attach $nome ${mode}\"" ;;
    wt)
      # 19/11/2026 (supervisor-master-riconosciuta-19-11, D8): -d con la distribuzione di qui, non la predefinita di
      # Windows (con due distribuzioni la finestra si apriva nell'altra, dove la sessione non c'e')
      run_detached wt.exe -w new nt --title "$nome" wsl.exe ${WSL_DISTRO_NAME:+-d "$WSL_DISTRO_NAME"} -e "$DISPATCH" attach "$nome" ${mode:+"$mode"} ;;
    none)
      [ "${CM_TERMINAL_DRY_RUN:-}" = 1 ] && echo "skip: backend none"
      return 0 ;;
    fake)
      printf 'open %s %s\n' "$nome" "$mode" >> "${CM_TERMINAL_FAKE_LOG:-/dev/null}"
      if [ "${CM_TERMINAL_FAKE_ATTACH:-}" = 1 ]; then
        # staccato e senza stdout/stderr ereditati: altrimenti chi ha lanciato
        # `open` resta appeso finche' il client tmux finto non muore
        cm_setsid python3 - "$nome" "$mode" "$CM_SCRIPTS" >/dev/null 2>&1 <<'PY' &
import os, pty, select, subprocess, sys, time
nome, mode, scripts = sys.argv[1], sys.argv[2], sys.argv[3]
m, s = pty.openpty()
env = dict(os.environ); env.pop("TMUX", None)
env.setdefault("TERM", "xterm-256color")   # senza TERM il client tmux rifiuta: «terminal does not support clear»
p = subprocess.Popen([f"{scripts}/cm-attach.sh", nome] + ([mode] if mode else []), stdin=s, stdout=s, stderr=s,
                     start_new_session=True, env=env)
# 11/10: il lato slave chiuso qui e la lettura con un limite di tempo. Prima un os.read bloccato sul master
# non vedeva morire il client tmux e questo processo restava acceso per giorni (22 rimasti dalle suite)
os.close(s)
log = os.environ.get("CM_TERMINAL_FAKE_LOG", "/dev/null") + ".attach"
with open(log, "ab") as f:
    while p.poll() is None:
        if not select.select([m], [], [], 0.5)[0]:
            continue
        try:
            f.write(os.read(m, 4096)); f.flush()
        except OSError:
            time.sleep(0.2)
PY
      fi
      return 0 ;;
    *)
      cm_msg terminal.backend_unknown "backend=$be" >&2; return 2 ;;
  esac
}

case "${1:-}" in
  open)   shift; cm_terminal_open "$@" ;;
  detect) cm_terminal_detect; echo ;;
  pending) shift; [ "$(cm_terminal_detect)" = yakuake ] && yakuake_pending "${1:-}" ;;
  *) echo "uso: cm-terminal.sh open <nome> [ephemeral] | detect | pending <nome>" >&2; exit 2 ;;
esac
