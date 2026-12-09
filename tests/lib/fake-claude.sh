#!/usr/bin/env bash
# claude finto per i test di launch/close/restart: disegna le schermate che
# Claude Code 2.1.26x mostra davvero (fixture catturate dal vivo) e risponde ai
# tasti come lui. Nessun modello, nessuna rete.
#
# Scenario da FAKE_CLAUDE_SCENARIO (default "plain"), piu' d'uno separati da virgola:
#   trust         prima chiede la fiducia sulla cartella («❯ No, exit» / «Yes, I trust»): T3
#   trust-late    come trust ma la domanda compare dopo FAKE_CLAUDE_DELAY secondi (default 4): T4
#   bypass        dialogo «Bypass Permissions mode» (T61)
#   slow          schermo vuoto per FAKE_CLAUDE_DELAY secondi prima del prompt (T5)
#   die           esce subito con errore (sessione morta dopo l'avvio)
#   question      dopo il prompt mostra un menu numerato con «Enter to select» (T13)
#   bridge-late   si registra SUBITO ma il bridgeSessionId (link) arriva dopo FAKE_CLAUDE_DELAY secondi,
#                 e niente link sullo schermo: nota (a) della master, 09/09/2026
#   auto-mode     dopo l'avvio il dialogo a conferma «Make auto mode your default permission mode?» di Claude Code 2.1.339
#                 (opzioni senza numero, «Enter to confirm · Esc to decline»); la scelta va in FAKE_CLAUDE_KEYS_LOG
#   resume-quota  dopo l'avvio l'avviso «Resume this conversation?» di Claude Code 2.1.304 (testo dal binario 2.1.305),
#                 opzioni numerate, cursore su «Resume»; resume-quota-new: cursore su «Start a new conversation»;
#                 resume-quota-idle: opzioni senza numero (trigger idle). La scelta va in FAKE_CLAUDE_KEYS_LOG
#   plain         prompt subito
# Scrive il registro peer come Claude Code: $CLAUDE_CONFIG_DIR/sessions/<pid>.json
# (FAKE_CLAUDE_REGISTER=0 per non farlo). Stampa il link Remote Control se
# --remote-control e' fra gli argomenti. Registra gli argomenti ricevuti in
# FAKE_CLAUDE_ARGS_LOG (una riga per avvio) per i test sull'argv (--continue,
# --resume, -n, --remote-control, --bg).
set -u
# Lo scenario si legge da un FILE se FAKE_CLAUDE_SCENARIO_FILE e' impostata: le
# sessioni tmux ereditano l'ambiente del SERVER (quello del primo comando), non
# del chiamante, quindi una variabile cambiata fra un lancio e l'altro non arriva.
SCEN="${FAKE_CLAUDE_SCENARIO:-plain}"
[ -n "${FAKE_CLAUDE_SCENARIO_FILE:-}" ] && [ -f "$FAKE_CLAUDE_SCENARIO_FILE" ] && SCEN="$(cat "$FAKE_CLAUDE_SCENARIO_FILE")"
SCEN=",${SCEN},"
DELAY="${FAKE_CLAUDE_DELAY:-4}"
case "${1:-}" in agents|attach|logs|stop) exit 1 ;; esac
case " $* " in *" --cloud "*|*" -p "*)
  ev=""; IFS=, read -ra _evs <<< "${FAKE_CLAUDE_ECHO_ENV:-}"; for _e in ${_evs[@]+"${_evs[@]}"}; do ev="$ev ENV $_e=${!_e:-}"; done
  [ -n "${FAKE_CLAUDE_ARGS_LOG:-}" ] && printf '%s%s\n' "$*" "$ev" >> "$FAKE_CLAUDE_ARGS_LOG"
  # 16/10/2026: la coda notturna chiede stream-json: l'avvio, la risposta e l'evento result, una riga JSON ciascuno
  case " $* " in *" --output-format stream-json "*)
    printf '%s\n' '{"type":"system","subtype":"init","session_id":"fake"}' \
      '{"type":"assistant","message":{"content":[{"type":"text","text":"Sent to cloud session (fake)"}]}}' \
      '{"type":"result","subtype":"success","is_error":false,"num_turns":1,"result":"Sent to cloud session (fake)","session_id":"fake"}'
    exit 0 ;;
  esac
  echo "Sent to cloud session (fake)"; exit 0 ;;
esac
if [ "${1:-}" = remote-control ]; then [ -n "${FAKE_CLAUDE_ARGS_LOG:-}" ] && printf '%s\n' "$*" >> "$FAKE_CLAUDE_ARGS_LOG"; echo "Remote Control server (fake) https://claude.ai/code/session_01FAKEDESK"; sleep 600; exit 0; fi
if [ -n "${FAKE_CLAUDE_ARGS_LOG:-}" ]; then
  ev=""; IFS=, read -ra _evs <<< "${FAKE_CLAUDE_ECHO_ENV:-}"; for _e in ${_evs[@]+"${_evs[@]}"}; do ev="$ev ENV $_e=${!_e:-}"; done
  printf '%s%s\n' "$*" "$ev" >> "$FAKE_CLAUDE_ARGS_LOG"
fi
NAME=""; RC=""; BG=no; args=("$@")
for ((i = 0; i < ${#args[@]}; i++)); do
  case "${args[$i]}" in
    -n|--name) NAME="${args[$((i+1))]:-}" ;;
    --remote-control) RC="${args[$((i+1))]:-auto}" ;;
    --bg|--background) BG=yes ;;
    --version|-v) echo "2.1.265 (fake)"; exit 0 ;;
  esac
done

if [ "$BG" = yes ]; then
  echo "Background session started: bg-$$"
  echo "  claude attach bg-$$"
  exit 0
fi

case "$SCEN" in *,die,*) echo "Error: cannot start (fake die)" >&2; exit 1 ;; esac

register() {
  [ "${FAKE_CLAUDE_REGISTER:-1}" = 1 ] || return 0
  local dir="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/sessions" ps tm
  mkdir -p "$dir"
  # 11/11: procStart come lo scrive Claude Code su Linux (campo 22 di /proc/<pid>/stat); su macOS /proc non c'e' e
  # Claude Code ne scrive un altro, che supervisor li' non confronta: vuoto
  ps=$(awk '{print $22}' /proc/$$/stat 2>/dev/null || true)
  tm=$(tmux display-message -p '#S:@#{window_index}.%#{pane_index}' 2>/dev/null || echo "")
  printf '{"pid":%s,"sessionId":"fake-%s","cwd":"%s","startedAt":%s,"procStart":"%s","version":"2.1.265","kind":"interactive","tmux":"%s","messagingSocketPath":"/tmp/fake-%s.sock","name":"%s","status":"idle","bridgeSessionId":"%s"}\n' \
    "$$" "$$" "$PWD" "$(date +%s)000" "$ps" "$tm" "$$" "${NAME:-$(basename "$PWD")}" "$(case "$SCEN" in (*,bridge-late,*) ;; (*) printf '%s' "${RC:+session_01FAKE$$}";; esac)" > "$dir/$$.json"
  case "$SCEN" in *,bridge-late,*)
    ( sleep "$DELAY"; f="$dir/$$.json"; sed "s/\"bridgeSessionId\":\"\"/\"bridgeSessionId\":\"session_01FAKE$$\"/" "$f" > "$f.tmp" && mv "$f.tmp" "$f" ) & ;;
  esac
  printf '{"peerToken":"faketoken%s","procStart":"%s"}\n' "$$" "$ps" > "$dir/$$.fakehash.key"
  # 16/10/2026: la trap gira quando register() e' gia' tornata, e una variabile `local` li' non c'e' piu': con "$dir"
  # cancellava «/<pid>.json» e le voci restavano (193 .fakehash.key in ~/.claude/sessions). Una globale la vede.
  FAKE_REG_DIR="$dir"
  trap 'rm -f "$FAKE_REG_DIR/$$.json" "$FAKE_REG_DIR/$$.fakehash.key"; exit' EXIT INT TERM HUP   # anche su kill-server (SIGHUP)
}

dialog() {  # $1 = testo della domanda, $2 = voce si'
  printf '\033[2J\033[H'   # Claude Code ridisegna lo schermo: il dialogo precedente sparisce
  printf '\n %s\n ❯ No, exit\n   %s\n Enter to confirm · Esc to cancel\n' "$1" "$2"
  local sel=0 k
  while IFS= read -rsn1 k; do
    case "$k" in
      $'\x1b') read -rsn2 -t 1 k2 2>/dev/null || true
               case "${k2:-}" in '[B') sel=1 ;; '[A') sel=0 ;; esac
               [ "$sel" = 1 ] && printf '\n   No, exit\n ❯ %s\n' "$2" || printf '\n ❯ No, exit\n   %s\n' "$2" ;;
      "")      if [ "$sel" = 1 ]; then return 0; else echo "exit (No)"; exit 0; fi ;;
      1)       echo "exit (typed 1 = No)"; exit 0 ;;
      2)       return 0 ;;
    esac
  done
}

case "$SCEN" in *,trust-late,*) sleep "$DELAY";; esac
# 25/11/2026: come Claude Code, niente domanda se il .claude.json dell'account ha gia' la cartella fidata
# (projects.<cartella>.hasTrustDialogAccepted; ~/.claude.json senza CLAUDE_CONFIG_DIR). trust-always chiede comunque
fidata() {
  local f="${CLAUDE_CONFIG_DIR:+$CLAUDE_CONFIG_DIR/.claude.json}"; f="${f:-$HOME/.claude.json}"
  [ -f "$f" ] && python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if (d.get("projects") or {}).get(sys.argv[2], {}).get("hasTrustDialogAccepted") is True else 1)' "$f" "$PWD" 2>/dev/null
}
case "$SCEN" in *,trust-always,*) SCEN="${SCEN},trust,";; *,trust,*|*,trust-late,*) fidata && SCEN="${SCEN//,trust,/,}" && SCEN="${SCEN//,trust-late,/,}";; esac
case "$SCEN" in *,trust,*|*,trust-late,*)
  dialog "Quick safety check: Is this a project you created or one you trust? (Like your own code, a well-known open source project, or work from your team). If not, take a moment to review what's in this folder first." "Yes, I trust this folder" ;;
esac
case "$SCEN" in *,bypass,*)
  dialog "WARNING: Claude Code running in Bypass Permissions mode" "Yes, I accept" ;;
esac
case "$SCEN" in *,slow,*) sleep "$DELAY";; esac

register
clear 2>/dev/null || true
echo " ▐▛███▛█   Claude Code v2.1.265 (fake)"
case "$SCEN" in *,bridge-late,*) ;; *) [ -n "$RC" ] && echo "▎ Keep working from anywhere: https://claude.ai/code/session_01FAKE$$";; esac
echo "──────────────────────────── ${NAME:-$(basename "$PWD")} ─"
resume_quota() {  # 21/10/2026: l'avviso sul costo della ripresa; Invio su «Resume» o su «Start a new conversation»
  local sel=0 k k2 num=1 labs=("Resume" "Start a new conversation")
  case "$SCEN" in *,resume-quota-new,*) sel=1;; esac
  case "$SCEN" in *,resume-quota-idle,*) num=0;; esac
  rqdraw() {
    printf '\033[2J\033[H\n Resume this conversation?\n\n This conversation has been inactive for 3h 12m and is 412k tokens long. Resuming it will use about\n 38%% of your 5-hour usage limit.\n\n'
    local i p
    for i in 0 1; do
      p="  "; [ "$i" = "$sel" ] && p="❯ "
      if [ "$num" = 1 ]; then printf ' %s%d. %s\n' "$p" $((i+1)) "${labs[$i]}"; else printf ' %s%s\n' "$p" "${labs[$i]}"; fi
    done
    printf '      Claude can look this one up if you refer to it later\n\n Enter to confirm · Esc to resume\n'
  }
  rqdraw
  while IFS= read -rsn1 k; do
    case "$k" in
      $'\x1b') read -rsn2 -t 1 k2 2>/dev/null || true
               case "${k2:-}" in '[B') sel=1 ;; '[A') sel=0 ;; *) [ -n "${FAKE_CLAUDE_KEYS_LOG:-}" ] && echo "resume-quota: dismiss" >> "$FAKE_CLAUDE_KEYS_LOG"; break ;; esac
               rqdraw ;;
      "") [ -n "${FAKE_CLAUDE_KEYS_LOG:-}" ] && echo "resume-quota: ${labs[$sel]}" >> "$FAKE_CLAUDE_KEYS_LOG"; break ;;
    esac
  done
  printf '\033[2J\033[H ▐▛███▛█   Claude Code v2.1.305 (fake)\n'
}
case "$SCEN" in *,resume-quota,*|*,resume-quota-new,*|*,resume-quota-idle,*) sleep "${FAKE_CLAUDE_RQ_DELAY:-1}"; resume_quota ;; esac

auto_mode() {  # 09/12/2026: il dialogo a conferma di Claude Code 2.1.339 «Make auto mode your default permission mode?»
  # (opzioni senza numero, «Enter to confirm · Esc to decline»; testo dalla schermata vera). La scelta va in FAKE_CLAUDE_KEYS_LOG
  local sel=0 k k2 labs=("Yes, set auto mode as my default permission mode" "No, keep don't ask")
  amdraw() {
    printf '\033[2J\033[H─────────────────────────────────────────────────────────────\n  Make auto mode your default permission mode?\n\n'
    printf '  Auto mode lets Claude handle permission prompts automatically. Claude checks each tool call for risky\n'
    printf '  actions and prompt injection before executing, runs the ones it assesses as lower-risk, and blocks the\n  rest.\n\n'
    local i p
    for i in 0 1; do p="  "; [ "$i" = "$sel" ] && p="❯ "; printf '  %s%s\n' "$p" "${labs[$i]}"; done
    printf '\n  Enter to confirm · Esc to decline\n'
  }
  amdraw
  while IFS= read -rsn1 k; do
    case "$k" in
      $'\x1b') read -rsn2 -t 1 k2 2>/dev/null || true
               case "${k2:-}" in '[B') sel=1 ;; '[A') sel=0 ;; *) [ -n "${FAKE_CLAUDE_KEYS_LOG:-}" ] && echo "auto-mode: declined" >> "$FAKE_CLAUDE_KEYS_LOG"; break ;; esac
               amdraw ;;
      "") [ -n "${FAKE_CLAUDE_KEYS_LOG:-}" ] && echo "auto-mode: ${labs[$sel]}" >> "$FAKE_CLAUDE_KEYS_LOG"; break ;;
    esac
  done
  printf '\033[2J\033[H ▐▛███▛█   Claude Code v2.1.339 (fake)\n'
}
case "$SCEN" in *,auto-mode,*) sleep "${FAKE_CLAUDE_RQ_DELAY:-1}"; auto_mode ;; esac

menu3() {  # come menu, ma SENZA le righe di descrizione sotto le opzioni
  local q="$1"; shift; local opts=("$@") i
  printf '\033[2J\033[H\n ☐ Via\n%s\n' "$q"
  for i in "${!opts[@]}"; do
    if [ "$i" = 0 ]; then printf '❯ %d. %s\n' $((i+1)) "${opts[$i]}"; else printf '  %d. %s\n' $((i+1)) "${opts[$i]}"; fi
  done
  printf 'Enter to select · ↑/↓ to navigate · Esc to cancel\n'
  while IFS= read -rsn1 k; do :; done
}


menu() {  # $1 = domanda, poi le opzioni: come AskUserQuestion di Claude Code (catturata il 10/09/2026)
  # «Type something.» e' un campo in riga: col cursore sopra si scrive e la voce mostra il testo; Invio a campo
  # vuoto non fa nulla. «Chat about this» (indice n) si raggiunge con le frecce (dal vivo il 15/09).
  local q="$1"; shift; local opts=("$@") sel=0 k k2 i n=${#opts[@]} buf=""
  draw() {
    printf '\033[2J\033[H\n ☐ Colore\n%s\n' "$q"
    for i in "${!opts[@]}"; do
      local lab="${opts[$i]}"; [ "$lab" = "Type something." ] && [ -n "$buf" ] && lab="$buf"
      if [ "$i" = "$sel" ]; then printf '❯ %d. %s\n' $((i+1)) "$lab"; else printf '  %d. %s\n' $((i+1)) "$lab"; fi
      printf '     descrizione %d\n' $((i+1))
    done
    printf '────────\n'
    if [ "$sel" = "$n" ]; then printf '❯ %d. Chat about this\n' $((n+1)); else printf '  %d. Chat about this\n' $((n+1)); fi
    printf 'Enter to select · ↑/↓ to navigate · Esc to cancel\n'
  }
  draw
  while IFS= read -rsn1 k; do
    case "$k" in
      $'\x1b') read -rsn2 -t 1 k2 2>/dev/null || true
               case "${k2:-}" in '[B') [ "$sel" -lt "$n" ] && sel=$((sel+1)) ;; '[A') [ "$sel" -gt 0 ] && sel=$((sel-1)) ;; esac
               draw ;;
      "") if [ "$sel" = "$n" ]; then printf '\033[2J\033[H  ⎿  · %s → (chat)\n' "$q"; return; fi
          if [ "${opts[$sel]}" = "Type something." ]; then
            [ -n "$buf" ] || continue
            printf '\033[2J\033[H  ⎿  · %s → %s\n' "$q" "$buf"; return
          fi
          printf '\033[2J\033[H  ⎿  · %s → %s\n' "$q" "${opts[$sel]}"; return ;;
      *) [ "${opts[$sel]:-}" = "Type something." ] && { buf="$buf$k"; draw; } ;;
    esac
  done
}
case "$SCEN" in
  *,question2,*) menu "colore preferito?" "rosso" "blu" "verde" "Type something."; menu "taglia?" "S" "M" "L" ;;
  *,question,*)  menu "colore preferito?" "rosso" "blu" "verde" "Type something." ;;
  *,question3,*) menu3 "Procedo?" "Sì" "No" ;;
esac
# 1.12 (16/09/2026): i selettori di /model e /effort come in Claude Code 2.1.273, catturati dal vivo alle 11:30;
# voci di /model aggiornate alla 2.1.280 (22/09/2026) e poi alla 2.1.283 (26/09/2026, lista che scorre: vedi sotto).
# «s» sceglie SOLO per la sessione; Invio salverebbe il default: lo si annota in FAKE_CLAUDE_DEFAULT_LOG, cosi' un
# test puo' dire che nessuno l'ha mai premuto.
model_picker() {
  # 2.1.283 (26/09/2026, dal vivo all'01:20): undici voci con nome e versione («Opus 5.5», non piu' «Opus (1M context)»),
  # sette a schermo; «↑ n.» sulla prima riga visibile quando sopra ce ne sono altre, «↓ n.» sull'ultima quando ce ne
  # sono sotto, «… +4 models» in coda; Giu' oltre l'ultima voce torna alla prima.
  local labels=("Default (recommended)" "Opus 5.5" "Fable 5.1" "Sonnet 5" "Haiku 4.5" "Opus 5" "Fable 5" "Opus 4.8" "Opus 4.7" "Opus 4.6" "Sonnet 4.6")
  local names=("Opus 5.5" "Opus 5.5" "Fable 5.1" "Sonnet 5" "Haiku 4.5" "Opus 5" "Fable 5" "Opus 4.8" "Opus 4.7" "Opus 4.6" "Sonnet 4.6")
  local descs=("Opus 5.5 · Best for everyday, complex tasks" "Most capable for ambitious work" "For your toughest challenges" "Most efficient for everyday tasks" "Fastest for quick answers" "Best for everyday, complex tasks" "Most capable for your hardest and longest-running tasks" "Best for everyday, complex tasks" "Best for everyday, complex tasks" "Best for everyday, complex tasks" "Efficient for routine tasks")
  local sel=1 top=0 n=${#labels[@]} win=7 k k2 i
  draw() {
    [ "$sel" -lt "$top" ] && top=$sel
    [ "$sel" -ge $((top+win)) ] && top=$((sel-win+1))
    printf '\033[2J\033[H'
    printf '   Select model\n   Switch between Claude models. Your pick becomes the default for new sessions.\n'
    for ((i=top; i<top+win && i<n; i++)); do
      local mark="  " tick=""
      [ "$i" = "$top" ] && [ "$top" -gt 0 ] && mark="↑ "
      [ "$i" = $((top+win-1)) ] && [ $((top+win)) -lt "$n" ] && mark="↓ "
      [ "$i" = "$sel" ] && mark="❯ "
      [ "$i" = 1 ] && tick=" ✔"
      printf '   %s%d. %-22s %s\n' "$mark" $((i+1)) "${labels[$i]}$tick" "${descs[$i]}"
    done
    [ "$n" -gt "$win" ] && printf '      … +%d models\n' $((n-win))
    # riquadro stretto: sotto le 40 colonne la lista scorre e la riga finale resta sotto il bordo (dal vivo, 34x48,
    # 16/09 11:55); fra 40 e 60 Claude Code va a capo da se' DENTRO la frase
    if [ "$(tput cols 2>/dev/null || echo 80)" -lt 40 ]; then
      printf '   ○ High effort                    ↓\n'
    elif [ "$(tput cols 2>/dev/null || echo 80)" -lt 60 ]; then
      printf '   ○ High effort ←/→ to adjust\n   Enter to set as default · s to use\n   this session only · Esc to cancel\n'
    else
      printf '   ○ High effort ←/→ to adjust\n   Enter to set as default · s to use this session only · Esc to cancel\n'
    fi
  }
  draw
  while IFS= read -rsn1 k; do
    case "$k" in
      $'\x1b') read -rsn2 -t 1 k2 2>/dev/null || true
               case "${k2:-}" in
                 '[B') sel=$(( (sel+1) % n )); draw ;;
                 '[A') sel=$(( (sel-1+n) % n )); draw ;;
                 '[C'|'[D') draw ;;
                 *) printf '\033[2J\033[H  ⎿  Cancelled\n'; return ;;
               esac ;;
      s) # model-compact (2.1.301, 16/10/2026): verso una finestra piu' piccola la conversazione si riassume prima del
         # cambio, con lo spinner a schermo per FAKE_CLAUDE_DELAY secondi; un Esc lo interrompe e il cambio non avviene
         case "$SCEN" in *,model-compact,*)
           local end=$((SECONDS + DELAY)) k3
           printf '\033[2J\033[H✻ Compacting conversation… (esc to interrupt)\n'
           while [ "$SECONDS" -lt "$end" ]; do
             if IFS= read -rsn1 -t 0.2 k3 && [ "$k3" = $'\x1b' ]; then
               [ -n "${FAKE_CLAUDE_KEYS_LOG:-}" ] && echo "Esc during compact" >> "$FAKE_CLAUDE_KEYS_LOG"
               printf '\033[2J\033[H  ⎿  Interrupted · What should Claude do instead?\n'; return
             fi
           done ;;
         esac
         # model-ask (2.1.309-310, 24/10/2026): in una conversazione in cache «s» apre «Switch model?»; «1» cambia, «2» torna
         # indietro, Esc chiude con «Kept model as …», Invio si annota (non deve mai arrivare)
         case "$SCEN" in *,model-ask*,*)
           printf '\033[2J\033[H❯ /model\n▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔\n   Switch model?\n   Your next response will be slower and use more tokens\n   This conversation is cached for the current model. Switching to %s means the full history gets re-read on your next message.\n   ❯ 1. Yes, switch to %s\n     2. No, go back\n' "${names[$sel]}" "${names[$sel]}"
           local k4
           while IFS= read -rsn1 k4; do
             [ -n "${FAKE_CLAUDE_KEYS_LOG:-}" ] && echo "switch-ask: ${k4:-Enter}" >> "$FAKE_CLAUDE_KEYS_LOG"
             case "$k4" in
               1) case "$SCEN" in *,model-ask-noconfirm,*) continue ;; esac; break ;;
               2) printf '\033[2J\033[H  ⎿  Kept model as Fable 5.1\n'; return ;;
               $'\x1b') read -rsn2 -t 0.2 _ 2>/dev/null || true; printf '\033[2J\033[H  ⎿  Kept model as Fable 5.1\n'; return ;;
               "") continue ;;
             esac
           done ;;
         esac
         if [ "$(tput cols 2>/dev/null || echo 80)" -lt 60 ]; then printf '\033[2J\033[H  ⎿  Set model to %s for\n     this session only\n' "${names[$sel]}"
         else printf '\033[2J\033[H  ⎿  Set model to %s for this session only\n' "${names[$sel]}"; fi; return ;;
      "") [ -n "${FAKE_CLAUDE_DEFAULT_LOG:-}" ] && echo "model ${names[$sel]}" >> "$FAKE_CLAUDE_DEFAULT_LOG"
          printf '\033[2J\033[H  ⎿  Set model to %s and saved as your default for new sessions\n' "${names[$sel]}"; return ;;
    esac
  done
}
effort_picker() {
  local levels=(low medium high xhigh max ultracode) sel=2 k k2
  draw() {
    printf '\033[2J\033[H   Effort\n   low   medium   high   xhigh   max   ultracode\n   now: %s\n' "${levels[$sel]}"
    # 22/11/2026: effort330 e' il piè della 2.1.330 (dal binario: lo stesso componente del selettore del modello);
    # effort330-enter la sua variante senza il tasto s, dove Invio cambia solo questa sessione
    case "$SCEN" in
      *,effort330-enter,*) printf '   ←/→ to adjust · Enter to use this session only · Esc to cancel\n' ;;
      *,effort330,*) if [ "$(tput cols 2>/dev/null || echo 80)" -lt 60 ]; then printf '   ←/→ to adjust · s to use this\n   session only · Enter to save ·\n   Esc to cancel\n'
                     else printf '   ←/→ to adjust · s to use this session only · Enter to save · Esc to cancel\n'; fi ;;
      *) if [ "$(tput cols 2>/dev/null || echo 80)" -lt 60 ]; then printf '   ←/→ to adjust · Enter to\n   confirm · s for this session\n   only · Esc to cancel\n'
         else printf '   ←/→ to adjust · Enter to confirm · s for this session only · Esc to cancel\n'; fi ;;
    esac
  }
  draw
  while IFS= read -rsn1 k; do
    case "$k" in
      $'\x1b') read -rsn2 -t 1 k2 2>/dev/null || true
               case "${k2:-}" in
                 '[C') [ "$sel" -lt 5 ] && sel=$((sel+1)); draw ;;
                 '[D') [ "$sel" -gt 0 ] && sel=$((sel-1)); draw ;;
                 '[A'|'[B') draw ;;
                 *) printf '\033[2J\033[H  ⎿  Cancelled\n'; return ;;
               esac ;;
      s) case "$SCEN" in *,effort330-enter,*) continue ;; esac
         if [ "$(tput cols 2>/dev/null || echo 80)" -lt 60 ]; then printf '\033[2J\033[H  ⎿  Set effort level to %s (this\n     session only): fake description\n' "${levels[$sel]}"
         else printf '\033[2J\033[H  ⎿  Set effort level to %s (this session only): fake description\n' "${levels[$sel]}"; fi; return ;;
      "") case "$SCEN" in *,effort330-enter,*) printf '\033[2J\033[H  ⎿  Set effort level to %s (this session only): fake description\n' "${levels[$sel]}"; return ;; esac
          [ -n "${FAKE_CLAUDE_DEFAULT_LOG:-}" ] && echo "effort ${levels[$sel]}" >> "$FAKE_CLAUDE_DEFAULT_LOG"
          printf '\033[2J\033[H  ⎿  Set effort level to %s (saved as your default for new sessions)\n' "${levels[$sel]}"; return ;;
    esac
  done
}
case "$SCEN" in *,busy,*) echo "✻ Working… (esc to interrupt)";; esac
# Claude Code 2.1.294: la riga del turno senza «esc to interrupt» (08/10)
case "$SCEN" in *,busy294,*) echo "● Slithering… (1m 9s · ↓ 2.7k tokens)";; esac
# 1.69 (15/10/2026): il piè di pagina dei permessi e Shift+Tab come in Claude Code 2.1.300, dal vivo con una sessione
# partita con --dangerously-skip-permissions: manual → accept edits → plan → bypass permissions → auto → manual.
#   perm         il giro senza bypass;  perm-bypass  con bypass;  perm-old  il default con «? for shortcuts»
#   perm-lag     il piè si ridisegna FAKE_CLAUDE_DELAY secondi dopo il tasto (dal vivo fino a 5 s)
#   perm-stuck   Shift+Tab non cambia niente;  perm-start=<modalita'> la modalita' di partenza
# Il testo scritto resta sulla riga del prompt; Shift+Tab non lo tocca. Ogni Shift+Tab si annota in FAKE_CLAUDE_KEYS_LOG.
case "$SCEN" in *,perm,*|*,perm-bypass,*|*,perm-old,*|*,perm-lag,*|*,perm-stuck,*)
  modes=(default acceptEdits plan auto); case "$SCEN" in *,perm-bypass,*) modes=(default acceptEdits plan bypassPermissions auto);; esac
  m=0; for i in "${!modes[@]}"; do case "$SCEN" in *",perm-start=${modes[$i]},"*) m=$i;; esac; done
  pbuf=""
  pdraw() {
    local f
    case "${modes[$m]}" in
      default) case "$SCEN" in *,perm-old,*) f="? for shortcuts";; *) f="⏸ manual mode on · ← for agents";; esac ;;
      acceptEdits) f="⏵⏵ accept edits on (shift+tab to cycle) · ← for agents" ;;
      plan) f="⏸ plan mode on (shift+tab to cycle) · ← for agents" ;;
      bypassPermissions) f="⏵⏵ bypass permissions on (shift+tab to cycle) · ← for agents" ;;
      auto) f="⏵⏵ auto mode on (shift+tab to cycle) · ← for agents" ;;
    esac
    printf '\033[2J\033[H ▐▛███▛█   Claude Code v2.1.300 (fake)\n'
    case "$SCEN" in *,busy,*) printf '✻ Working… (esc to interrupt)\n';; esac
    printf '────────────────────────────\n❯ %s\n────────────────────────────\n  %s\n' "$pbuf" "$f"
  }
  pdraw
  while IFS= read -rsn1 k; do
    case "$k" in
      $'\x1b') read -rsn2 -t 1 k2 2>/dev/null || true
               if [ "${k2:-}" = "[Z" ]; then
                 [ -n "${FAKE_CLAUDE_KEYS_LOG:-}" ] && echo "BTab" >> "$FAKE_CLAUDE_KEYS_LOG"
                 case "$SCEN" in *,perm-stuck,*) continue;; *,perm-lag,*) sleep "$DELAY";; esac
                 m=$(( (m+1) % ${#modes[@]} )); pdraw
               fi ;;
      "") [ "$pbuf" = "/exit" ] && exit 0; pbuf=""; pdraw ;;
      *) pbuf="$pbuf$k"; pdraw ;;
    esac
  done
  exit 0 ;;
esac
printf '❯ '   # senza newline: il testo digitato resta sulla riga del prompt, come in Claude Code
# deaf (28/10/2026): come il claude della master rimasta senza tmux (PID 13277), ignora HUP e TERM e resta acceso
# anche quando il terminale non c'e' piu'. Se compare il file FAKE_CLAUDE_RUN_FILE.<nome>, lo esegue una volta (output
# in <file>.out): un comando lanciato DA questa sessione, per provare che la pulizia non chiude mai la sessione corrente
case "$SCEN" in *,deaf,*)
  trap '' HUP TERM
  while :; do
    run="${FAKE_CLAUDE_RUN_FILE:-}.$NAME"
    if [ -n "${FAKE_CLAUDE_RUN_FILE:-}" ] && [ -f "$run" ]; then bash "$run" > "$run.tmp" 2>&1; mv "$run.tmp" "$run.out"; rm -f "$run"; fi
    sleep 0.3
  done ;;
esac
# resta vivo finche' non riceve /exit (o un segnale)
while IFS= read -r line; do
  line="${line//$'\e'/}"   # un ESC arrivato prima del testo (Escape di talk) non e' testo
  case "$line" in /exit|/quit) echo "bye"; exit 0 ;; esac
  case "$SCEN" in *,nopicker,*) ;; *)
    case "$line" in
      /model) model_picker; printf '❯ '; continue ;;
      /effort) case "$SCEN" in *,slowpicker,*)
                 # 17/10/2026: sotto carico il selettore arriva dopo tune.timeout_s, e i tasti premuti prima si perdono
                 sleep "${FAKE_CLAUDE_PICKER_DELAY:-4}"; while IFS= read -rsn1 -t 0.05 _; do :; done ;; esac
               effort_picker; printf '❯ '; continue ;;
    esac ;;
  esac
  printf '> %s\n❯ ' "$line"
done
