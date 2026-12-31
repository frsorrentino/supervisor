# Configuration

Back to the [README](../README.md).


One file for the whole machine, `~/.config/cc-supervisor/config.json`, written
by `supervisor init` from what it finds: your accounts and their folders,
the workspace root, the terminal you use, the language of the messages. You
rarely touch it; when you do, `supervisor doctor` tells you if something no
longer adds up. A minimal example for two accounts:

```json
{
  "workspace": {"root": "~/Desktop/workspaces"},
  "accounts": {
    "personal": {"config_dir": "~/.claude", "shell_command": "claude"},
    "work":     {"config_dir": "~/.claude-work", "tmux_prefix": "work-", "shell_command": "claude-work"}
  },
  "default_account": "personal",
  "folder_map": [{"path": "~/Desktop/workspaces/clients", "account": "work"}],
  "session": {"claude_args": ["--dangerously-skip-permissions"]},
  "terminal": {"backend": "chromeos"}
}
```

| key | what it decides |
|---|---|
| `accounts.<name>` | one entry per Claude account: its config folder, the tab's shape, a prefix for its session names, the shell command that opens it, and `remote_control` (true/false) to override `session.remote_control` for that account. `restricted: true` (12/12/2026, set by `supervisor share setup` on the `ospiti` account) makes it the guests' restricted profile: its sessions start in the wrapper of `cm-guest.py` (`--restricted`, Bash sandbox on the shared folder, no MCP servers or claude.ai connectors), without `session.claude_args`, profiles or Remote Control |
| `profiles.<name>` | a launch profile for `supervisor launch --profile <name>`: `args`, `model`, `effort`, `env`, `bg`, `window`. The name takes letters, digits, `_` and `-` (0.8.256). `private: true` (0.8.257) makes its sessions private: their text never goes to a cloud model or a service outside the PC (the recap's summary, Telegram, the end-of-session summary, the synthesis of a question, the master's inbox, the relay's Telegram fallback); the phone still gets it, encrypted. A session whose `ANTHROPIC_BASE_URL` is on loopback is private anyway |
| `folder_profiles` | the profile a session takes from its folder when the launch names none: a list of `{"path": …, "profile": …}`, the longest matching path wins, so an entry on `workspace.root` is the default for every session. It also holds on restart, on resume, with `--host`, and (model and effort only) for `claude` typed in a terminal; `--profile`, `--model` and `--effort` still win. The master takes `workspace.root_profile` instead, guests' sessions take none. |
| `folder_map` · `workspace.root` | which folders belong to which account; the root opens the `master` session. Never your home folder: there Claude Code asks for trust at every start, so a master started without hands would stay stuck. Setup proposes `~/workspaces` and creates it, and doctor warns about a root in the home |
| `workspace.sessions_scope` · `workspace.sessions_also` | which Claude sessions supervisor reads. `root` (the default): only those whose folder is under the root, under a folder listed in `sessions_also`, or one where supervisor ran an automation (the night queue). The others stay private: their transcripts are never opened, and they are left out of counts, search, recap, timeline, the first collection and everything that goes to the relay and the phone. `supervisor sessions` in the terminal still lists them. On another host the root of its sessions (`hosts.<name>.sessions.root`) counts. `all`: every session, as before 0.8.152 |
| `session.claude_args` · `session.link_wait_s` | flags every session starts with; how long `launch` waits for the Remote Control link (20 s) |
| `sessions.max_sessions` · `sessions.idle_hours` | past this many sessions at work `launch` asks (5); after this many idle hours `sessions` suggests closing (2) |
| `sessions.orphan_grace_s` · `sessions.orphan_wait_s` | a claude left without its tmux pane is closed after this many seconds (120), each signal of HUP, TERM, KILL waits this long (3) |
| `system.*` | the relay's machine monitor : load per core yellow/red (1.0/2.0), memory available yellow/red (1536/1024 MB), the context of an idle session worth closing (50%), a heavy job's CPU (50%), the patterns of processes without a parent that «Close» may end (`kill_patterns`), the heavy jobs to move to another host (`heavy_patterns`), the waits of processes stuck on ChromeOS's graphic bridge (`stuck_wchan`) and the units «Stop the loop» may stop (`stuck_units`, from `stuck_min_restarts` restarts) |
| `terminal.backend` | `chromeos`, `gnome`, `kitty`, `konsole`, `yakuake`, `iterm2`, `macos-terminal`, `wt`, `none` |
| `shell.*` · `tmux.keybindings` · `tile.*` | the wrappers and aliases `init --shell` generates, the three keys of the `.tmux.conf` block, the window layout rules |
| `bot.*` · `recap.*` · `night.*` · `guard.*` | one-way Telegram, the evening diary, the night queue, the quota guard: all off or empty until you turn them on |
| `quota.server` | the quota read from the server as claude.ai shows it, with each account's access token sent only to `api.anthropic.com` (`false`; `supervisor quota server on` turns it on). Off, `.credentials.json` is never opened and the numbers come from the statusline |
| `language` | `it` or `en` |

The full list with defaults: [`supervisor/config.example.json`](../supervisor/config.example.json).

## Terminal backends

| backend | tried on real hardware | notes |
|---|---|---|
| `chromeos` | **yes**, daily | ChromeOS Terminal; tabs, colours, `tile`/`merge`/`move`/`layout` |
| `none` | yes | no tab: sessions live in tmux, `tmux attach -t =<name>` |
| `gnome` | no | `gnome-terminal --tab`; written from the docs, covered only by tests with a fake terminal |
| `kitty` | yes, KDE Plasma on Kubuntu 26.10 (Wayland) | `kitty --title <name>`: a window of its own for each session |
| `konsole` | yes, KDE Plasma on Kubuntu 26.10 (Wayland) | with `terminal.open_as_tab` (the default) a tab of the open Konsole window (`--new-tab`), named with the title and colour `attach` writes (`tabtitle=%w`). Konsole adds a tab to an open window only with «Run all Konsole windows in a single process» on (Settings → Configure Konsole → General; off by default): without it each session gets a window of its own, and `doctor` says how to turn it on. `open_as_tab: false` asks for windows |
| `yakuake` | yes, KDE Plasma on Kubuntu 26.10 (Wayland) | a new tab of Yakuake, through D-Bus (`qdbus6`, or `qdbus`), named with the title and colour `attach` writes (`supervisor color`; the bare name with `tabs.title: false`); it runs `exec supervisor attach <name>`, so the tab closes when the session ends, and `close` closes it like a Konsole tab. Never intrusive: the active tab stays the one you had and a hidden Yakuake stays hidden. When Yakuake is not running it is started and its first tab is used; when it is missing or does not answer on D-Bus, `launch` says so and never opens Konsole instead. Not chosen by `auto`: set it in the config |
| `iterm2` · `macos-terminal` | no | same, through AppleScript |
| `wt` | yes, a clean WSL2 install | Windows Terminal, from a Linux shell under WSL; `launch` opened the session in its own tab |

On an untried backend the first launch is the test: `launch` says whether the
tab attached and, if it did not, prints the `tmux attach` line so nothing is
lost. If it fails, `terminal.backend: none` keeps everything else working.
Arranging windows exists only on ChromeOS through chrome-bridge, and Chrome
only sees a monitor that has a window on it: `move` tells you to drag one there.

## Files sent in chat

A file a session sends you with `SendUserFile` still opens, from the phone, the web and Results, after the original has been moved or
deleted (31/12/2026). supervisor copies it just before it is sent, in `~/.local/share/cc-supervisor/chat-files`: on the
computer of the session, readable only by you. While the original is there, the original opens. **A file you delete on purpose
stays in the copy until it expires**: `supervisor chat-files rm FILE` removes it, `clear --yes` removes them all.

| `chat_files.` | default | |
|---|---|---|
| `enabled` | `true` | `false` = no new copies |
| `days` | 90 | a copy leaves after these days from the last time the file was sent |
| `max_gb` | 3 | over this the oldest leave; the same content counts once |
| `exclude` | `[]` | folders whose files are never copied, their links included; what was already copied leaves at the next file sent |
| `dir` | `""` | another folder on this computer. With sessions on another host leave it empty there: it is looked for in the default one |

## Videos

A video sent to a session (from the phone, the web or `supervisor report`) arrives with
one or two frames for each sentence, cropped where most of the movement is, and the
sentences with their time (28/12/2026). The frames need `ffmpeg`; the words also a
Whisper model on this computer. Nothing leaves it.

| `film.` | default | |
|---|---|---|
| `python` | `""` | a Python with `openvino_genai` and `numpy`; empty = frames only |
| `model` | `""` | the folder of a Whisper model for OpenVINO |
| `device` · `cache_dir` | `NPU` · `""` | the OpenVINO device, and where it keeps the compiled model: a folder on disk, never `/tmp` (without it an NPU compiles for minutes at every start) |
| `busy` | `[]` | pieces of the command line of the programs that keep a model in memory: while one runs, no words |
| `min_free_mb` | 5000 | with less free memory, no words |
| `max_s` | 20 | over these seconds the video arrives as it is, and the message says so |

## Requirements

- tmux (tested with 3.3a), python3 ≥ 3.8, bash; Claude Code ≥ 2.1.263.
- `crossSessionInbound: accept` in an account's settings, only to receive
  `talk` from the other account.
- [chrome-bridge](https://github.com/frsorrentino/chrome-bridge) ≥ 1.16.1, only for the window commands on ChromeOS.
- `python3-cryptography` and `crontab`, only for the relay of the Wear OS app
  (`doctor` checks both when `relay.enabled` is true; `relay pair` and
  `relay install` stop before doing anything if one is missing).
- Claude Code's `telegram` plugin, only to send: the diary, the night summary,
  the quota warnings and the watch's backup.

## Windows

supervisor does not run on native Windows: use it inside WSL2. Installed there
by mistake, disable it with `claude plugin disable supervisor`. With Git for
Windows it stays quiet (the `supervisor` command prints one line and exits 3);
without it, from Claude Code 2.1.299, its hooks block every permission request
and every Bash command. [How](windows.md).
