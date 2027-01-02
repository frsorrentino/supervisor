# The relay: protocol, contract and setup

Back to the [README](../README.md). The setup in short is in [Try it](../README.md#on-your-phone-the-web-app).

## Relay for the Wear OS app

`supervisor relay` puts the PC on the bus of the native watch app
([github.com/frsorrentino/supervisor-app](https://github.com/frsorrentino/supervisor-app),
whose README has the watch side under «Set up»):
`relay push` publishes an encrypted `/state` (the v1 contract in
`tests/fixtures/relay/`) to Firebase RTDB, appends `/events` and wakes the watch
with FCM; `relay serve` listens on `/cmd` and runs the allow-listed commands
(answer, prompt, launch — with an optional first message — follow, resume, reopen, screen, allow_all, last, model, effort) through the CLI,
writing `/result`; `relay pair` shows a QR for the phone app and a six-digit
code for the watch, and agrees the AES key over X25519 with whichever answers
first. Setup: a Firebase project with RTDB and FCM, its
service account JSON in `~/.cc-supervisor/relay/service-account.json` (0600,
never in the repo), `relay.enabled`, `relay.firebase_url` and `relay.fcm_topic`
in the config, then `relay pair`, `relay install`. RTDB rules: `/state`,
`/events` and `/result` readable only by a uid present in `/allowed`, `/cmd`
and `/share/<id>` writable only by those, `/pair/<code>/watch` and `/pair/<id>/watch` writable by
an anonymous user; the PC writes with the service account. `relay push
--dry-run` prints the clear state without touching the network.

Contract 1.16 adds two fields to every session in `/state`: `low_priority`
(`off`, `offered` when Claude Code proposes `/low-priority` at the usage limit,
`active` when the session runs on past it, `null` when there is no screen to
read it from — that state lives only in the session's memory) and `goal`
(`{text, since, met}` from the last `goal_status` of the transcript, `null`
without a `/goal`).

Contract 1.17 lets the app edit tonight's queue: `night_add` (the folder of a
published project and the prompt, run as `supervisor night add`) and
`night_remove` (the job id), and `/state` carries `night.items`, the queue in
run order with each prompt cut to 160 characters. The field is there even when
the queue is empty: its absence tells the app to ask for an update. The queue
holds at most `night.max_queued` jobs (8), and a job that has started cannot be
removed.

Contract 1.18 sends the long texts to the app too, as events with the FCM
wake-up: `recap` (the 20:00 diary) and `night_report` (the night shift's
summary), with the Telegram text without markup, cut at a line end within 4000
characters, and the day in `ref`; the quota guard's resume at the reset is a
`quota` event like the threshold warning.

Contract 1.19 is «Share» from the phone: the phone writes an image, encrypted
like a command, in `/share/<id>` (at most 1.5 MB, JPEG or PNG), then sends
`report` with the session, the text and that id; the relay runs
`supervisor report <session folder> <image|-> "<text>" --session <name>` and
deletes the node, whatever the outcome (unread nodes go after 10 minutes).
`/state` carries `share: {max_bytes}` so the app knows it can. The text goes up
to 20000 characters (4000 until 22/11/2026) and reaches the session whole.

A command that fails because of a normal state (no transcript yet, a question
already answered, a session that is not running, nothing to stop, the same
message just sent, `master is busy`) answers as before but no longer becomes an
error note in observe's box; the ones collected before are closed once
(`done`, `noise`) when the daemon starts with 0.8.197 (22/11/2026).

Contract 1.21 adds the Stop button: `interrupt` with the session runs
`supervisor interrupt`, and `/state` carries `ops`, the command ops this relay
executes, so the app shows a button only when its op is there.

Contract 1.22 is the conversation for the phone's chat: `transcript` with `n`,
`n:before=<id>` or `n:after=<id>` answers with the session's entries read from
its transcript — what the person typed, Claude's text, one line per tool call
(with its description, whether it failed, and the media or documents it wrote or
sent), and the tokens and times of each closed turn — at most 60 KB a page.

Contract 1.23 adds `suggestion` to every session in `/state`: the prompt Claude
Code suggests in dim text after `❯` when the input is empty, read with its
colours from the pane, for a session at the prompt only — never typed text.

Contract 1.24 opens a file from the conversation on the phone: `file` with the
session and, as `arg`, a `path` exactly as `transcript` lists it in `files`.
The relay serves only a path listed in that session's transcript and writes it
to `/file/<command id>`, encrypted like `/share`, as `{mime, data}`. A file
over the 1.5 MB envelope is refused (until 1.170 an image was reduced to a
JPEG; since 1.171 only when the command asks for it, `fit`). The device deletes the node after reading it; unread nodes go after
10 minutes. Refusals: «no session …», «not in the transcript», «missing or
unreadable», «too large: <bytes>».

Contract 1.25 sends slash commands from the phone: `slash` with the session, the
command without «/» as `arg` and its arguments as `text`. Only the commands in
`relay.slash_commands` (default compact, clear, exit, context, cost), listed in
`/state` as `slash`, are accepted. The relay types the command in the session's
pane like the person at the terminal; through the inbox socket it would arrive as
another session's message and not run. A busy session, or one on a dialog, is
refused («<name> is busy»), as is a command outside the list («not allowed: …»).
A command that opens a panel over the prompt (`/cost`, `/usage`) has its text
read and sent back in the result, then the panel is closed with one Esc
(`supervisor panel <name>`), so nothing stays open on the PC.

Contract 1.26 gives the phone the whole project list for «Launch»: `projects`
answers with every project of every account (the fields of `/state.projects`),
most recently used first, at most 60 KB. When `/state` must drop projects to
fit in 8 KB, it keeps the most recently used ones instead of the first by name.

Contract 1.27 lets the phone search every conversation: `search` with the text
(1 to 200 characters) looks through the user and assistant messages of the live
sessions and of those closed in the last 7 days, on both accounts, ignoring case
and accents. It answers at most 50 hits, newest first, each with the session,
the folder, the entry id of `transcript` to jump to, and a snippet of up to 160
characters with the word's position; past 50 hits, 60 KB or 10 s, `more` is true.

Contract 1.28 lets the phone send files of any format, not only images: a PDF,
a text, an archive lands in `.claude-master-inbox/` inside the session's folder
(ignored by git) and the session is told its name, type, size and path.

Contract 1.30 adds a device without unpairing the others: `relay pair --add`
keeps the relay's key and hands it to the new device encrypted inside the
pairing confirmation; the devices already paired stay (eight at most, contract 1.39: a browser with the web app counts as one). A plain
`relay pair` still replaces the key and every device.
From the phone the same happens without the PC's terminal (contract 1.31, op
`pair_add`): the relay opens the round by itself and the phone shows its QR to
the new device.
On a Chromebook the invite opens by itself in the app on the same machine
(contract 1.32, through adb to its Android), and `/state.devices` lists every
paired device with its kind and when it last read.
Contract 1.34 sends a file of the chat in parts of 1 MB, up to 25 MB, so a
long HTML report or a PDF opens on the phone as it is.
Contract 1.35 serves the web app on the same machine: with `relay.web.enabled`
the relay daemon listens on `127.0.0.1:<relay.web.port>` (8765 by default),
serves the built web app from `relay.web.dir` on `/` and a local API with the
contract's JSON in clear (state, events, a state stream, commands, files,
attachments) behind a local token. `supervisor relay web` prints the address
with the token and opens it in the browser. Without `relay.firebase_url` (13/10,
0.8.15) the relay runs in local mode: `relay web` turns on `relay.enabled` and
`relay.web.enabled` when the relay is off, the daemon keeps state and events only
in `<relay.dir>/local` (no bus, no FCM, no Telegram fallback), and without
`relay.web.dir` the web app comes from `relay.web_app_url`, each file fetched once
into `<relay.dir>/web-cache`: the files under `assets/` once, everything else
(`index.html`, `sw.js`, the manifest) again at every request, from the cache when
the site is unreachable. A relay off with `relay.firebase_url` set stays off.
Contract 1.36 labels what comes from the web app («via the web app»), and
contract 1.37 brings the master's help to the app: fable-director's advice of
model and effort for each session, the registry's tasks waiting for an ok with
an «Approve» button (op `approve`), «Save as decision» for the master's memory
(op `decision`), and the sessions that are finished or duplicated.
Contract 1.42 serves the app's live mode: a prompt dictated by voice
(`voice: true`) carries short spoken-answer instructions after the device's
prefix, and an approval given from the wrist (`via: "live"`) counts only with a
double confirmation (`confirmations` of 2 or more).

Contract 1.72 shows from the phone what changed in the files (15/10/2026,
additive, `v` stays 1). Every entry of `transcript` and of `/tail/<id>` carries
`diff`: null, or for a Write, Edit, MultiEdit or NotebookEdit with a structured
result `{path, kind, added, removed, hunks, cut}`. `path` is absolute; `kind`
is `edit`, `create` (a Write of a new file: every line of its content added) or
`overwrite`; `hunks` are `[{old_start, old_lines, new_start, new_lines,
lines}]`, every line starting with `-`, `+` or a space (no «\ No newline at
end of file», no trailing CR); `added` and `removed` count the whole passage;
`cut` is true past 200 lines or 16,000 bytes. A NotebookEdit diffs the cell,
numbered inside it. Op `diff` (`arg` = the entry's id) gives the passage whole,
up to 5000 lines and 1,000,000 bytes. Op `changes` (`arg` null, or
`file=<path>` with a `path` exactly as listed) answers `{source, repo, base,
files, totals, cut, at}`: with git, everything in the session's repository
against HEAD, new files not ignored included (`source` git, `repo` the root,
`base` the short hash of HEAD, null without commits, when every file is new);
outside git, or for a session on another host, the passages of the current
conversation by file, in order (`source` transcript, `repo` and `base` null,
`path` relative to the session's folder when inside it). `files` are `[{path,
status, added, removed, size, hunks, cut}]`, `status` modified, added,
deleted, renamed or binary, `size` null for a deleted file; at most 50 files
and 2000 lines (5000 with `file=`), `cut` past them; an empty list means
nothing changed. Binary files, files over 1 MB and sensitive names (`.env*`,
`*.pem`, `*.key`, `id_*`, `*.p12`, `credentials*`) come with name, status and
counts only, in the passages too; ignored files are never read; a link shows
its target. Every line goes through the preview mask (1.56) with its sign
kept. Each git call has 5 s: past it «git did not answer in 5 s». Other
refusals: «no session <name>», «<path> is not among the changes», «changes
<arg>: expected nothing or file=<path>», «no entry <id> in the transcript»,
«no diff for <id>», «diff <arg>: expected the id of a transcript entry».
`/state` carries `sessions[].changes`, `{files, added, removed, at}` or null
(nothing changed, git silent, a session on another host); outside git it
counts the passages of the current conversation, so the pill opens the
`transcript` view there too. It is counted when a turn ends and at most once
a minute per session; a closed session keeps its last value. `ops`
lists `changes` and `diff`, both reads.
Contract 1.73 serves the app's Studio page (18/10/2026, additive, `v` stays
1). Op `studio` (`session` and `arg` null) is a read on request, never in
`/state`; `ops` lists it. It answers `{cases, deadlines, outcomes, error}`:
`cases` are the entries of `calendar.cases` in the file's order, `{id, name,
project}`, `project` as in `sessions[].project`; a value can be the folder or
`{"dir": folder, "name": name}`, and without a name it is the folder's last
piece. `deadlines` are the calendar's events from today to 60 days ahead,
the nearest first, `{uid, summary, date, days_left, due, case}`: `due` is true
inside the event's reminder window, `case` is the event's case id or empty.
`outcomes` are, for each folder of the cases (once, even when several cases
share it), the last 3 «Esito:» lines of its sessions, live or closed, from
the last 60 days, newest first, `{project, session, at, short}`; `session`
is the live session's name, otherwise the folder's. `error` is
cm-calendar's text when the feed does not answer (the deadlines then come
from the cached copy, or none). With the calendar off the answer is still
ok, with the cases and outcomes, no deadlines and `error` «calendar off».
A `uid` can repeat (recurring events): `uid` with `date` is the key.
A `prompt` with `scope: "studio"` gets, after the device's prefix, a
`[studio]` … `[/studio]` block — the cases with their folders, the deadlines
of the next 60 days, the line of `calendar.studio_rule` when it is set — a
blank line, then the text. An unknown scope is ignored. `transcript` and the
timeline drop the block, so the entry ends with the text sent.
A `prompt` to a session with cards waiting for the person (02/12/2026,
sup-scheda-aperta-in-sessione-02-12) gets, after the text, a blank line and a
`[cards]` … `[/cards]` block: supervisor's lines, one per open card of that
session, with the card's id, what it asks, the options and the advised one,
and how to record the answer (for a session of this machine the `task ok`
command quoting the message's own inbox record, for a session on another host
the line «Ok della persona: …»). `transcript` and the timeline drop this block
too; the app sees no new key and nothing else changes.
Contract 1.74 serves the app's Night page (21/10/2026, additive, `v` stays
1). Op `nights` (`session` and `arg` null) is a read on request, never in
`/state`; `ops` lists it last. It answers `{nights: [{date, title,
generated_at, v}]}`, the reports on disk newest first, at most 60; `title` is
the report's short line («9 progetti: 7 fatti, 2 in parte»), null for a v1
report; with no report `nights` is empty and the answer is still ok. `night`
with a date opens one of them. The report itself is now `v` 2 (fixture
`night-report-sample.json`), a superset of v1: `title`; `window.end_source`
(`now` or `morning_message`, the person's first message after 06:00 from a
device or to the master), `window.morning`, `window.morning_message`, and
`start_source` `night_plan` when the night starts at its first plan
(`docs/proposte` with the night's date); session items carry `dir`, `host`
(`local` or the host's name), `role` (`master` or null), `spans` (`[[start,
end], …]`, work split by pauses over 20 minutes) and `assigned` (the message
another session gave it the work with, or null), and a session counts even
without a prompt from the person, sessions in a scratchpad never; `project`
is the repo, a worktree named `<repo>-…` included. Each project adds
`worktrees`, `hosts`, `spans` (`{session, host, start, end}`), `goals`
(`{title, file, at, points: [{title, state, done_at}], host, source:
proposta|assigned, reports, state, done_at}`), `reports` (the night's
`docs/notte` reports matched to no goal: `{file, title, at, fine, fine_at,
esito, stopped, decisions, host}`), `milestones` (`{at, kind: commit|push|
release|fine, text, ok, ref}`) and `where`, `{state: done|partial|stopped|
running|unknown, text, missing, needs_you}`. A goal's points carry its state
and time: the report does not say which point was done when.
Contract 1.75 serves the web's three-column home (21/10/2026, additive, `v`
stays 1). `/state` carries two new lists, absent with an older relay.
`hosts_status` has one entry per confirmed host of `supervisor hosts` (local
and cloud left out), `{name, up, at, error, cpu, ram_used, ram_total,
disk_free, disk_total, sessions}`, read from the snapshot the poller (`hosts
poll`, cron) writes at most once a minute while something runs there and every
10 minutes otherwise: `/state` never opens an ssh. `at` is the reading's epoch;
`cpu` is `load_pct` / 100 between 0 and 1 (on Windows the processors' current
load, on POSIX the one-minute load average over the threads); RAM and disk are
in bytes, the disk being the one holding the host's sessions root (`D:` on
win). The helper reports `ram_total_b`, `ram_free_b` and `disk` since 1.75; a
helper from before gives RAM from its GB figures and the disk null. `up` false
when the last reading failed («ssh: timeout»), when there is none («no reading
yet») or when it is older than two idle rounds («no reading for N min», the
poller stopped): `error` says which, every number is null. `sessions` are the
names of the live sessions on that host as in `sessions[].name`.
`published_today` is `[{at, kind, project, text, url}]` since local midnight,
newest first, at most 30 (`fit_state` cuts it to 10, then 5, before projects
and sessions). `kind` release: a tag of the day whose commit is on a remote
branch, `text` the tag without a leading «v», `url` the GitHub release page.
`kind` push: a remote branch updated by a push today (its reflog), once per
branch at its last push, `text` «origin/branch», `url` the branch on GitHub.
`kind` deploy: a `firebase deploy` run by a session with Bash whose result says
«Deploy complete!», `text` the `--only` targets (or «firebase») with the
Firebase project, `url` the Hosting URL; a failed deploy, one wrapped in a
script or `npm run`, and the Firebase MCP tool do not count. `url` is null for
a non-GitHub remote. The repositories are those of this machine's live
sessions and of the folders used today; sessions on another host stay out.
The list is counted by a detached `cm-relay.py published-refresh` at most once
a minute and kept in `<relay.dir>/published-today.json`; a copy from another
day is not served, so the first `/state` of the day may carry an empty list.

Contract 1.76 keeps the commitments visible (22/10/2026, additive, `v` stays
1; proposals P2-P4 of 21/10, approved by the maintainer at 23:58). `/state`
carries `commitments`, the task registry's view (`supervisor task impegni
--json`): every open task with a recorded ok or an approved plan, plus the
ones waiting for an ok, stalled first, then by idle time; absent with an older
relay, `[]` when there is nothing, cut to 10 then 5 by `fit_state` before
projects and sessions; the cut keeps first the tasks with an ok in
`approvals`, drops the paused ones first and leaves the rest in this order. Each entry: `task`, `title`, `project` (as
`sessions[].project`), `session` (who works on it, or null), `state`
(`proposed|assigned|running|awaiting_ok|approved`), `lane`, `plan`,
`approved`, `approved_at`, `approved_by`, `age_s` (since the ok, or since the
task when not approved), `last_step` (`{at, kind: state|approval|result|step|
amend|pause, text}`: only registry events, never a commit), `idle_s`, `next`
(the `--next` of the last `task step`, else from the state), `waits` (`{who,
on}`, `person` for the user: an `awaiting_ok` task waits on the person, every
other one on its session), `expected` and `outcome_kind` (the contract's
`outcome`, or null), `check` (`{outcome, at}` of the last recorded result, or
null), `paused` (`{reason, at, by}` or null, from `task pause`) and `stalled`
(approved, not paused, idle for `tasks.stall_hours`, 2 by default). An entry
leaves when `task done` is green or the task is cancelled. `/events` adds
`task_stalled`: one summary per guard round, `ref` the first task, `session`
the one whose turn it is, a line per task in `body`; in `tasks.quiet_hours`
(23-07) the person gets none and the morning report carries them. «Approve»
(op `approve`, unchanged) now also wakes the task's session with a `talk`
(«the user approved X at HH:MM: what. Go on, and close with task done X»),
tells the master with another `talk` when she is not the one, and removes the
session's «waiting for you» (`needs-you/<sid>.json`); the night report v2
carries `commitments` with the same entries. The app's request
(`docs/richieste/2026-10-22-impegni-approva.md` in supervisor-app) also asked
for `release`/`installed_at` fields, per-commitment events, `covers[]` on the
approvals and pause/step ops: the registry does not know a release or an
installation, the list in `/state` replaces per-item events, the «covers»
proposal is a later step, and pause/step stay CLI verbs of the sessions and
the master for now.

Contract 1.77 serves the «Fatto» block of the app's single «Lavori» page
(22/10/2026, mockup approved by the maintainer at 12:43; additive, `v` stays
1). Op `done` (a read, last in `ops`): `arg` a day `YYYY-MM-DD`, null for
today; `text` is `{date, rows, days, more}` from `supervisor task closed`.
`rows` are the tasks closed that day (`task done` green, auto-close,
`cancel`, the third red), newest first: `{task, title, project (as
sessions[].project), session, at (epoch of the closing), outcome:
green|cancelled|failed, proof}`. `proof` is one `{kind, value, url}` chosen
in this order: `release` when the check names a tag (`git tag -l v…`, `gh
release view …`, `tags/…`; `url` the GitHub release page when origin is on
GitHub), `commit` when the check or the outcome names a hash (short hash,
`url` the commit page), `file` when the outcome names a `docs/…md` report,
else `check` with the check's first line; `url` null when unknown. `days`
lists up to six earlier days with at least one closed task, `{date, n}`,
newest first. Rows beyond 60 KB are cut from the end and `more` is true. A
bad day is refused; without a registry `ok` is false, «no task registry». A
pause that waits for the person (`task pause ID --reason R --waits person
[--since T]`) shows in `commitments` with `waits = {who: the session, on:
person}` while it lasts, `paused.at` the real start when `--since` says it
(else the pause's record), never stalled; `task resume` brings `waits` back.

Contract 1.78 removes every emoji from the texts the relay and the plugin
generate for the app and the notifications (22/10/2026, the maintainer from
the web at 13:36: «non voglio emoji nell'app o nelle notifiche, solo svg o
fontawesome»; additive, `v` stays 1). Event titles are the plain name or
text (`ledger-api`, `atlas-shop`, `96 % personal`, `state stopped for 11
min`), the bodies of the recap, the night report and the quota events carry
no marks (`ok`/`KO` before a night job's name), the guard's and `needs-you`'s
messages, the stall and task-check titles, the question notices on Telegram
and the wrist lose their leading symbol. The app picks the icon from `kind`;
`task_check` events add `ok` (true when the check is green) because their
title no longer says it; the `preview.title` of an event follows the title.
The sessions' `icon` (the tab's colour circle) is data, not decoration, and
stays. Fixtures: `events-sample.json` and `local-api.json` without emoji,
`task_check` with `ok`.

Contract 1.79 gives every row of the app's «Lavori» page a short title
(22/10/2026, the maintainer's ok from the phone at 21:16 on the mockup of the
«In corso» block; additive, `v` stays 1): one line, at most 28 characters,
and the app never writes «…». Each entry of `/state.commitments` and each row
of op `done` carries `short` right after `title`: the task's `task.short`
when the contract has it (`supervisor task short ID "text"`, or `short` in
the contract given to `task add`, 1-28 characters), else one derived from the
title: spaces normalised, a leading `name: ` prefix without spaces dropped
(the project or the session, which the entry carries apart), whole words up
to 28, no comma, colon, open parenthesis, article or preposition left at the
end; a first word longer than 28 is cut at 28. The rows of op `agenda` (and
the row `agenda_set` answers with) carry `short` the same way: column 8 of
`relay.agenda_file` when written (`state, scope, blocks, title, ref, detail,
until, short`; the master writes it), else derived from the title. Fixtures:
`state-2-idle.json` and `state-3-stale.json` (one explicit short, the others
derived), `cmd-result-sample.json` (…0386, …0470-…0474, …0760),
`night-report-sample.json`.

Contract 1.80 (23/10/2026, the maintainer: «le richieste in attesa appaiano
solo quando ci sono davvero e scompaiano quando non ci sono più») gives every
`attention` item a `closes` field — `answer` (a question), `prompt` (the
session's next prompt, or its end), `check` (the relay verifies it: a
`needs-you --until` command run once a minute, a red task) — and, for a
`needs_you` item, `expires_at` (`--expires`, 24 h without); the session's
`needs_you` carries `until: true` and `expires_at` too. A request that comes
true, lapses, or belongs to a session gone for a day disappears by itself,
with a ledger row and (for the first two) a message in the session's inbox.
The new op `attention_done {kind, ref, since?}` is the app's «Done» button:
`needs_you` → the file goes and the session hears «done» from the person;
`turn_blocking` → closed for that turn (`attention-dismissed.json`), a new
turn shows it again; `turn_failed`, `quota_limit`, `task_red` → removed.
Without 1.80 the app works as before: the new fields are additive.
Since 0.8.262 (19/12/2026) «Done» on a session (`needs_you` or
`turn_blocking`) closes everything that keeps it waiting now, whatever the
kind shown: its needs-you request, looked up under every live session_id of
the session and under the name written in the file (after a `/clear` the
registry listed the dead row of the old id first, and the request stayed:
«nothing to close»); its wait for an answer to a wrist prompt
(`awaiting.json`); and its `turn_blocking` up to now, not up to the `since`
of the card shown. On a known session the answer is always ok; «nothing to
close» is left for a name that is no session.

Contract 1.81 (23/10/2026, the app's «scelte con tasti»: a task that asks a
choice shows one button per option instead of «Approve») adds `options` to an
`approvals[]` entry — two to four short labels (1-24 characters), from
`supervisor task wait-ok ID --what W --where D --options "A|B"`, absent when
the task asks only an ok — and `choice` to the op `approve`: one of those
labels, required when the entry has `options`, refused when it has none. The
registry records the ok with the choice (`task approve ID … --choice B`), the
result reads «approved <task> (B)», and the waiting session hears the choice
in its inbox («…: <what>; scelta: B. Prosegui…»). A label not among the
options → «<task>: choice X not among A, B»; a missing one → «<task>: choose
one of A, B». A standing ok never picks: a task with `options` always waits
for the person. Fixtures: `state-2-idle.json` (an approval with `options`),
`cmd-result-sample.json` (an `approve` with `choice`, one refused). Without
1.81 the app works as before: the field is additive.

Names (23/10/2026): a session on a remote host is `win:bluey` in
`sessions[].name` and `win-bluey` in `sessions[].remote_name` — the real
name on that host, the one the registry, `talk` and the lane guard use.
Inside `/state` the first one holds: `commitments[].session`, `waits` and the
`attention` items from the registry carry the state's name, so the app joins
on `sessions[].name` and nothing else.

Contract 1.82 (24/10/2026, the maintainer: «Nel riepilogo della notte, ogni
scheda deve essere cliccabile e portarmi alla sessione che ha lavorato»):
every `timeline` item of the night report carries `session_id` when it is
known — for a `session`, the id of the conversation that worked last (the
transcript's file name, a remote one's local copy too); for a `night_job`,
the id of its `claude -p` conversation (same folder, inside the job's
interval) — absent otherwise, never null. The op `transcript` also reads a
closed conversation: `session` null and `sid` = that id; the relay looks for
`<sid>.jsonl` under `projects/` of every account, then among the local copies
of the remote sessions, and answers as always (`{entries, more}`, same `arg`);
unknown → «no transcript for <sid>». Read only: nothing can be prompted.
Fixtures: `night-report-sample.json` (a closed session and a night job with
`session_id`), `cmd-result-sample.json` (a `transcript` with `sid`, one
refused).

Contract 1.83 (24/10/2026, the maintainer approved the proposal of 24/10:
«le domande dei server MCP sul telefono»): an MCP server that asks for input in
the middle of a tool call (elicitation) reaches the phone. The plugin's
`Elicitation` hook (every server) writes the question to
`<state_dir>/elicit/<id>.json` and waits up to `hooks.elicitation.wait_s`
(120 s, at most 140; the hook has 150): `/state.elicitations` lists the open
ones, oldest first — `{id, session, server, message, mode, asked_at,
expires_at}` plus `url` (mode `url`) or `fields` (mode `form`) — and the event
`elicitation` (title the server, body the question, ref the id) rings the
phone. A field is `{key, title, required, kind}` with `kind` one of `choice`
(`options` `[{value, label}]`, one button each: from `enum`, `enumNames` or
`oneOf` with `const`), `boolean` (Yes/No), `text` (`min_length`,
`max_length`, `format` email | uri | date | date-time), `number` or `integer`
(`min`, `max`); `description` and `default` when the schema has them. The new
op `elicit {arg: id, action: accept | decline | cancel, content: {key:
value}}` answers: the relay checks the values against the fields and writes
`<id>.answer.json` with origin `relay`; the hook passes it to Claude Code
(`hookSpecificOutput` with the action and the content). Results: «answered
<server> (<id>)», «declined …», «cancelled …»; refused: «<id>: no question
waiting» (unknown, expired or answered), «<id>: <server> asks to open a link,
answer in the terminal», «<id>: <key> is required», «<id>: <key> must be one
of A, B», «… must be true or false», «… must be a number», «… must be a
whole number», «… must be between X and Y», «… must be X to Y characters»,
«<id>: no field <key>», «<id>: already answered». Nothing answers by itself:
no standing ok, no default filled in. The question stays in the terminal —
no output from the hook — without a paired device, with
`hooks.elicitation.enabled` false, with a schema the phone cannot show (an
array, an object, more than 8 fields, more than 12 options) and when nobody
answers in time; then the card disappears (until 1.199: from 1.200 it stays). Mode `url` (a sign-in in the
browser): the card shows the link, the hook does not wait and the dialog
stays; `ElicitationResult` (an answer given in the terminal) removes the
session's cards, otherwise they lapse at `expires_at`. Fixtures:
`state-2-idle.json` (a form with the four kinds and a link),
`events-sample.json` (an `elicitation` event), `cmd-result-sample.json` (an
`elicit` accepted, two refused). Without 1.83 the app works as before: the
field and the event are additive.

Contract 1.84 (24/10/2026, asked by the app after the maintainer chose «Tutto» on
the mockup of the home page: the master's suggestions, true states, closing with the
state saved, today's quota per session). All additive, `v` stays 1.

- **Suggestions.** `supervisor suggest add --kind K --key KEY --text T --prompt P
  [--ttl 12h]`, `suggest list [--json]`, `suggest clear [--kind K]`. The master
  writes them twice a day (8:00 and 19:00, from the registry and the diary). `kind`
  is `recurring`, `cleanup`, `deadline` or `quota`; `key` is stable for the same
  suggestion and is what «Never» remembers; `text` is one line and never carries
  «…»; `prompt` is what the master receives. `/state.suggestions` lists
  `{id, kind, key, text, prompt, at, expires_at}`, newest first, at most 6 (`[]`
  when there are none; fit_state cuts them to 3; since 1.88 a queue of 12 without
  `prompt`, see below). The op `suggestion {arg: id,
  action: accept | later | never}`: accept sends `prompt` to the master like a
  prompt from the app, labelled «[dai suggerimenti]», and drops the item; later
  hides it until the next round (an `add` with the same key brings it back, with
  the new text); never drops it and puts its key on a list `add` then skips
  silently (exit 0, no output). Results «sent to master», «hidden until the next
  round», «never again», and since 1.87 «already gone» (ok) for an id no longer
  there. The file is `suggestions.json` next to the config.
- **Today's quota per session.** `/state.usage_today` lists `{session, account,
  tokens, share}`, biggest first, at most 12 (fit_state: 5). `tokens` are the
  tokens since local midnight from the transcripts of every account (input,
  output, cache, each message once; sessions closed today, the master and the
  subagents included), `share` their part of the account's total (0..1). The count
  is incremental (`usage-today.json` in the relay folder keeps where each file was
  read up to) and redone at most every 3 minutes; sessions on another host are not
  in it.
- **needs-you tied to a task.** `supervisor needs-you "<what>" --task ID`: when the
  task has a live session (its registry session, else `where.session`), the
  request goes on that session's `needs_you`, with `task` and `from` (who asked);
  otherwise it stays on the asker, with `task`. Both fields are optional.
- **Closing with the state saved.** The op `close_preview {arg: "a,b"}` (a passive
  read) answers `{sessions: [{name, closable, blocked_by, save}]}`: `blocked_by` is
  `busy`, `question`, `background` (a shell among the claude process's children: a
  Bash in the background or a job it started; for a session on win, since 23/11/2026,
  a shell of the Bash or PowerShell tool among the children the host's status reports),
  `gone` (not running) or null (since
  20/11/2026 a session open in a window on the PC is no longer `attached`: an idle one
  closes like with `supervisor close`, which closes its tab first); `save` (only when closable) is `{outcome, next, session_id, dirty_n,
  dirty}`, with `dirty` the first 20 paths of `git status --porcelain` and null
  outside git. The op `close {arg: "a,b"}` checks again, saves each closable
  session to `<state_dir>/closed/<tmux>.json` (outcome, next, dirty, session_id,
  closed_at, by), then runs `supervisor close`; the text says who is closed and who
  is not, with the reason; ok when at least one is closed. `/exit` from the app (op
  `slash`) takes the same road: the checks, the save, then the command. The texts
  of the closing follow `language` (in Italian with `it`, since 20/11/2026).
- **Closed sessions and «Resume».** Every `gone` session carries `closed`: always
  `{at, session_id}`; from a save also `outcome`, `next`, `dirty_n`, `dirty`
  (fit_state empties `dirty` before cutting sessions, `dirty_n` stays). A session
  closed at the PC carries only what the relay knows, `at` and `session_id`, while
  its outcome and next stay in the session's own fields. A save keeps the session
  in the state for 7 days even after `close` drops it from the registry. `reopen`
  of a saved session runs `launch --resume <closed.session_id>`; without that
  conversation on disk it refuses («the saved conversation … is not on disk: use
  launch»), never `--continue`.

Fixtures: `state-1-question.json` (`suggestions` empty, the gone `orbit-docs` with
`closed {at, session_id}`), `state-2-idle.json` (three suggestions of different
kinds, four `usage_today` rows on two accounts, a `needs_you` with `task` and
`from`), `state-3-stale.json` (a gone session closed from the app with two
uncommitted files), `cmd-result-sample.json` (a suggestion accepted, one already
gone; a `close_preview` and one with no session; a `close` with one session kept
and one of a busy session only, refused).

Contract 1.85 (25/10/2026, asked by the maintainer from the phone: at the limit of
one model the quota stop offered «another session», not «go on with Opus»).
Additive, `v` stays 1.

- **The limit of a model.** Claude Code writes it in the transcript as a
  `<synthetic>` message («You've reached your Fable limit. Run /usage-credits to
  continue or switch models with /model.»); the StopFailure hook only gets the
  generic 429. The hook now passes the error text and the transcript path, and the
  relay reads the last assistant message when the text names no model. Then the
  `quota_limit` event has `window: "model"`, the title «<name>: Fable limit
  reached» (with «, reset at HH:MM» only when the message says the time), and the
  new field `other_model`: the label of the model to go on with («Opus 5.5»),
  null when the stopped model is already Opus. `actions` is `other_model` first,
  then `other_account` when there is one, then `at_reset` only with a time.
- **The op `quota_route {arg: "other_model"}`** switches the session to
  `claude-opus-5-5[1m]` the way `supervisor model` does (stopped at the prompt,
  the picker, the confirmation in the pane), then sends it «continua»; result
  «<name> continues with Opus 5.5», or the first line of the refusal.
- **No more `pass`.** No `quota_limit` proposes `pass` any more (another session
  does not help when the quota is over): the 5-hour and weekly windows offer
  `other_account` and `at_reset`. The op still accepts `pass:<session>` from an
  older app.

Fixture: `events-sample.json` (the 5-hour `quota_limit` without `pass`; a new
one with `window: "model"`, `other_model: "Opus 5.5"`, `actions: ["other_model",
"other_account"]`, `reset_at: null`).

Contract 1.86 (26/10/2026, for the charts 2A and 2B of the app's Usage page,
chosen by the maintainer on the mockups of 25/10). Additive, `v` stays 1.

- **The week's hourly samples.** `quota.<account>.w7_points` is `{start, steps}`:
  `start` = `reset_w7` minus 7 days (epoch s); `steps` = `[[hour, pct], …]`, the
  hour counted from `start` and the weekly percentage (integer) at the last
  reading of that hour, an entry only when the percentage changes: it holds until
  the next entry (an hour with no reading is an hour the quota did not move, as
  far as this PC knows). A reading's time is the time the status line wrote it,
  not the time the relay looked: an idle account adds nothing. Samples start with
  this version: no history before it. The week before drops at the reset. At most
  168 entries; fit_state never drops it. Absent without a reset or without
  samples.
- **Where the week came from.** `quota.<account>.w7_origins` is `{sessions,
  automations, requests}` in points of `w7` (one decimal, the sum is `w7`): every
  transcript of the account since the reset, each turn given its origin with the
  classification of `supervisor quota --master` — `requests` the maintainer's
  (phone, web app, terminal, reports, accepted suggestions), `automations` the
  agreed ones of `automations.json` (the evening recap included), the scheduled
  turns not in the list and the compactions, `sessions` a message of another
  session and the scripted runs (`claude -p`); the results of background work stay
  with the turn that started them. Weighed in input-equivalent tokens like the
  fable-director receipts. Absent until the first reading of the week's
  transcripts is complete (it is split over several collections, at most 4 s
  each), and without a reset. Sessions on another host are not counted.

Fixture: `state-2-idle.json` (`personal` with `w7_points` — steps at hours 0, 2,
3, 24 and 25 — and `w7_origins`; `work` with neither: no samples, the count not
complete).

Contract 1.87 (27/10/2026, from the phone: after a suggestion was cleared on the
PC the card stayed on the home page, and «Not now» on it answered «unknown
suggestion»). `v` stays 1.

- **A suggestion no longer there is already gone.** The op `suggestion` on an id
  that is not in `suggestions.json` any more (cleared with `suggest clear`,
  expired, already answered from another device) answers `ok: true`, «already
  gone»: the app drops the card, as after «Not now».
- **The state follows the suggestions at once.** `suggestions.json` and the ids
  of the live suggestions are part of the push fingerprint: an `add`, a `clear`,
  an answer or an expiry republishes `/state` at the next beat, instead of the
  light beat resending the old list until the next full collection.
- **The master's usage alerts are notifications.** `supervisor quota --master
  --notify` (before: `--suggest`, which made them `quota` suggestions with Accept,
  Not now and Never) sends the new alerts of a round as one `week_pace` event
  (1.67: quiet, no buttons, opens Usage), `account: null`, `ref:
  "master-usage"`: one alert is the title; several are counted in the title and
  listed in the body, one per line, then `supervisor quota --master`. The same
  alert at most once every 24 hours.

Fixture: `cmd-result-sample.json` (the suggestion answered «later» on an id no
longer there: `ok: true`, «already gone»).

Contract 1.88 (27/10/2026, the suggestions queue, approved by the maintainer from
the phone on the design of 26/10: three suggestions at a time, the next one as soon
as one is used, new kinds, the master's own proposals). Additive, `v` stays 1.

- **New kinds.** `kind` adds `choice` (a choice waiting outside the registry, with
  `options`), `followup` (a next step left halfway in an idle session), `unsaved`
  (files a closed session did not commit), `waiting` (an external wait past its
  recheck), `idea` (an idea with a date) and `proposal` (something new the master
  proposes). An app that does not know a kind shows it with a neutral icon and the
  label «Suggestion», never as `quota`.
- **The queue.** `/state.suggestions` lists up to 12 items (fit_state: 6), ordered
  by `rank` (0-9, 0 on top) then newest first. Every item is `{id, kind, key, text,
  at, expires_at, rank, source}` plus `options` (2 to 4 labels) on a `choice`;
  `source` is `script` or `master`; an item written before 1.88 has rank 5 and
  source master. `prompt` is no longer in the state: the relay reads it from
  `suggestions.json` when the answer comes. The app keeps showing three (the
  variety rule, at most two of the same kind among the three, is the app's); when
  one is used the next push brings the next one of the queue. An item with a date
  (`suggest add --after`) is not in the state before that day.
- **The op `suggestion`** adds `action: choose` with `choice: <label>` (one of the
  item's `options`; the master gets the prompt with the choice: «sent to master with
  the choice»; a label outside them answers `ok: false`, «suggestion: «X» is not one
  of its options», and the item stays) and `action: discuss` (the master gets «Let's
  talk it over, without doing it: <text>», labelled «[dai suggerimenti]», «sent to
  master to talk it over»; the item stays). The app sends `discuss` instead of the
  prompt «Parliamone» it composed itself, so the ledger sees it.
- **«Not now» and the hourly script.** `suggest fill` runs every hour: it refreshes
  its own items in place (same id, same `at`), so an item in «Not now» stays hidden
  until the master's round (`suggest reshow`), as before. Its items last 26 hours and
  are renewed while the condition holds; when the condition is gone the item leaves
  as `resolved`.
- **The ledger.** Every `suggestion` row carries `kind` and `source` (and `choice`
  on `chosen`); `action` is `accepted`, `hidden`, `never`, `chosen`, `discussed`, or
  from the script `expired` (gone untouched) and `resolved`. The 14-day acceptance
  rate per kind (accepted and chosen over accepted, chosen, never and expired) is in
  the master's digest (`suggest digest`); the KPI field is not in 1.88.
- **CLI.** `suggest add --rank --source --options --after`, `suggest fill`,
  `suggest reshow`, `suggest kind on|off K`, `suggest digest`; `task pause ID
  --waits external --recheck 2d|ISO` (an external wait; `impegni --json` carries
  `paused.waits` and `paused.recheck`).

Fixtures: `state-3-stale.json` (one item for each new kind: the `choice` with
`options`, the three of the script with `source: "script"`; state-2 is already
close to its 8 KB, so the new kinds live in state-3), `state-2-idle.json` (the
three items with `rank` and `source`, without `prompt`, by rank),
`cmd-result-sample.json` (a `choose` outside the options refused, a `discuss`, a
`choose` accepted).

Contract 1.89 (28/10/2026, the last sign of life of every paired device,
accepted by the maintainer from the suggestions: «the list of devices in the app
shows for each the last arrival of a push, with Revoke beside it»). Additive, `v`
stays 1.

- **`Cmd.uid`** (optional): the Firebase uid of the device that sends the command,
  the same uid it paired with (`/allowed`). Phone, watch and the web app put it in
  every command, inside the encrypted document (bus and local API alike). The
  relay keeps the time of the last command per uid; a uid that is not paired is
  ignored, and a command without `uid` works as before.
- **`/state.devices[].cmd_at`** (epoch s): the last command received with that
  device's uid. Present only when there is one: an app that does not send `uid`
  yet leaves its device without it.
- **`/state.devices[].seen`** is now also the last arrival kept by the relay: the
  latest of `/seen/<uid>` and the arrival stored the last time `/seen` changed, so
  a device whose `/seen` node is missing still shows when it last read.
- Both live in `device-activity.json` next to `devices.json` (`{uid: {arrival,
  cmd}}`), not in `relay.log`, so they survive its rotation; a revoked device
  leaves the file at the next write. The last sign of life is the later of `seen`
  and `cmd_at`: the app computes it. Revoke is the existing op `unpair`.
- `cmd_at` reaches `/state` with the next full push (a command that changes
  something asks for one; a read waits for the next).

Fixture: `state-3-stale.json` (the phone with `cmd_at`; the browser with `cmd_at`
and a `seen` from the relay's arrival, no `/seen`; the Pixel 7 with a `seen` from
the relay's arrival only).

Contract 1.145 (13/11/2026, the maximum number of sessions could be changed only by hand in the configuration; task supervisor-max-sessioni-app-13-11, for the app app-tabellone-frazioni-13-11). Additive, `v` stays 1.

- **op `max_sessions_set`**, in `state.ops` only of the relays that can do it, a command (not a passive read): `arg` = a whole number from 1 to 20 inclusive, as text («7»; a JSON number is taken too). It sets `sessions.max_sessions` in the user's configuration and nothing else: the rest of the file stays as it is. The CmdResult's `text` is JSON `{"max_sessions": n}` with the new value.
- It holds at once: after an ok the relay publishes the state, with `kpi_health.sessions_max` = n (op `kpi`), the advice `too_many` uses it, and the launch cap reads it at the next launch.
- A value out of range, not a whole number or empty → `ok: false`, «max_sessions out of range 1-20», nothing written. A configuration file that cannot be read or is not JSON is not touched: `ok: false`, «max_sessions: the configuration was not changed (…)».

Fixture: `cmd-result-sample.json` (…1400 a new maximum, …1401 out of range); `max_sessions_set` last in the `ops` of the three states.

Contract 1.144 (13/11/2026, a colleague's Mac after a restart: the relay started by cron could not read the projects folder under Desktop, every push failed for about twenty hours and nobody was told; task supervisor-push-falliti-13-11). No new key, `v` stays 1.

- **An event `relay_stale` is also sent while the pushes fail**, once per run of failures, at the third failed push in a row: title «the phone is not being updated: N pushes failed in a row since HH:MM», body the last error and what to do (on macOS with the projects under Desktop, Documents or Downloads: Full Disk Access for `/usr/sbin/cron`). The event does not go through the collection of the state, so it leaves even when the projects folder cannot be read. With a bot configured the same text goes to Telegram. The event sent when the state moves again stays as it was (1.45).
- The relay counts the failed pushes in `<relay.dir>/push-fails.json`. `relay status` adds the last error (time and message) and the failed pushes of the last hour and in a row. `doctor` gives FAIL `relay_root_unreadable` or `relay_push_failed` while pushes are failing (the last one within 15 minutes), WARN `relay_state_old` when the daemon is alive and the state was last published more than 10 minutes ago.
- On macOS, when the projects folder is under Desktop, Documents or Downloads, `relay install` says that cron needs Full Disk Access and checks it with a test cron job that lists the folder once (up to 75 s; the job is removed from the crontab). The result stays in `<relay.dir>/cron-probe.json`: `doctor` gives FAIL `cron_disk_access_fail` or PASS `cron_disk_access_ok`, and `setup` shows the warning in its relay step.

Contract 1.143 (13/11/2026, a colleague's install with no agenda: the web app asked `agenda` 10,512 times in a minute; task supervisor-agenda-raffica-13-11, for the app app-agenda-raffica-13-11). No new key, `v` stays 1.

- **`ops` carries `agenda` and `agenda_set` only when `relay.agenda_file` names a file that exists.** Without it the app does not show the agenda and does not ask for it. A request sent anyway is still answered «no agenda file» (…0387).
- **The same command from the same client, repeated in a burst, runs at most once a second.** Same means every field but `id` and `issued`; the client is `uid`, or `by` and `device` without it. The first three in a second run as always; from the fourth, and until a second passes with no repeat, a repeat gets the CmdResult of the one that ran, with its own `id` and `at`, and nothing runs; while that one is still running the repeat waits for it (only after 60 s with no result it gets `ok: false` with «the same command again in under a second: not run»). A command of the user that ran drops the kept results of the reads, so the read that follows it runs. A client must not answer an error by asking again at once.
- `relay.log` writes equal lines in a row once, then «↑ ripetuta altre N volte». Errors (`FAILED`, `→ ERR`) are also in `relay-errors-YYYY-MM-DD.log` in the same folder, one file a day, kept 14 days.

Contract 1.142 (12/11/2026, seen by the master at 21:26 on the web app: #/attesa/wc90a9e6b58, a choice already made, opened as «Scelta fatta» with no image; task supervisor-file-scheda-chiusa-12-11). Additive, `v` stays 1.

- **Op `file` serves the declared files of a card in the archive**, not only while the request is open: an answered choice, a discarded round, a test already marked, for as long as `attesa` with `archive: true` finds the card (180 days from the request). Only the paths a request or a test declared (`files[].path` with `session` null); nothing else.
- Errors, in the relay's language: older than the archive, «file expired: the request that showed it is older than 180 days»; a path no request declared, with `session` null, «no request, open or archived, declares this file» (it said «no session ?»). A file gone from the disk stays «missing or unreadable».
- Fixture `cmd-result-sample.json`: …1371 (a file of an answered choice, served), …1372 (expired), …1373 (not declared).

Contract 1.141 (12/11/2026, supervisor-app: it had to guess whether a report came from the Android app or the web; task supervisor-segnalazione-origine-12-11). Additive, `v` stays 1.

- **Op `report`** takes three optional fields: `app` (`android`, `web` or `wear`), `app_version` (up to 40 characters) and `screen` (the screen it was sent from, up to 60). When any is there, the message to the session gets one more line, «Da: app Android 2.4.1 · schermata Verifica» (in English «From: Android app 2.4.1 · screen Verifica»). Without them the message is as before; an unknown `app` is ignored.

Contract 1.140 (12/11/2026, the maintainer: a reported test in Verifica could not be closed; supervisor-app's proposal; task supervisor-prova-ritirata-12-11). Additive, `v` stays 1.

- **Op `prova` takes `result: "ritirata"`** («No longer needed»): one id only, `text` optional (the reason, up to 300 characters). The test, without a result or reported («Non va»), leaves as superseded and never confirmed: it is no longer among the tests to do nor in `ko`, a step of the task says it with the reason, the task's session is told, and the task stays open with its other tests. Errors: more than one id, a test no longer in force. `ok` and `ko` as before; an old app that never sends `ritirata` sees nothing new.
- **Op `prove` with a number** (1.134): `state` can be `retired`, with `text` the reason (or null).
- In the terminal: `supervisor task prova-ritira N --by B [--reason T]`.
- Fixture `cmd-result-sample.json`: …1395 (retired), …1396 (two ids: refused), …1397 (`prove` of a retired test).

Contract 1.139 (12/11/2026, the maintainer at 15:23, 15:38 and 15:41: the question after pairing «serve molto più sintetico, tipo: Per completare la configurazione, effettua la scansione delle sessioni», the two guarantees in a small line; task supervisor-avvio-popola-12-11). Additive, `v` stays 1.

- **Op `prima_raccolta`** gains `ask`: `{text, note, yes, later, first_round: true}` while the question is open, else null. `text` is one line («Per completare la configurazione, effettua la scansione delle sessioni.»), `note` the small line under it (the data stays on this computer, the master's first round uses a small part of the quota), `yes` and `later` the labels of the two buttons («Scansiona», «Non ora»), in the relay's language. `ask_text` stays, equal to `ask.text`.
- **Op `prima_raccolta_azione`**, `action: consent`: `value: si` now also starts the master's first round by itself when the collection ends (once, as `first_round`); new `value: later` («Non ora») writes no consent and hides the question for a day (`ask` null, `state.prima_raccolta.ask` false), then it comes back. `no` as before.
- **Asked again on existing installs** (the maintainer at 16:32): `ask` appears where the scan has not happened. An install that never ran the collection gets `state.prima_raccolta` with `status: "none"` and `ask: true`. A no given to the old question is asked once more with the new text; a no to the new one stands. A yes without the master's first round is asked again («Scansiona» starts it). Collection and first round done: nothing.
- **First items**: a new install gets a first monitor, «Quota use (example)» (`consumo-quota`, meter on the week's quota, `example: true`, a point at every collection), when there is no monitor yet; and, when the registry has no task at all, the task `primi-passi` with one test, «send a message to the master from the phone».
- Fixture `cmd-result-sample.json`: the `prima_raccolta` sample with `ask`.

Contract 1.138 (12/11/2026, the maintainer at 15:19: «Sarebbe sufficiente che fosse cliccabile e che mi portasse alla pagina con il nuovo prezzo»; task supervisor-monitor-link-12-11, for the app app-monitor-link-12-11). Additive, `v` stays 1.

- **The link of the monitored thing.** `supervisor monitor point ID [--series S] VALUE --url URL` stores the page of that reading (the best offer changes shop from one reading to the next); `supervisor monitor add|set ID --link S=URL` (several times; `--link URL` for a monitor with one series; `S=` removes it) a fixed link of the series. Only `http` and `https`, one line, up to 2000 characters; anything else is refused and nothing is written.
- **Ops `monitors` and `monitor`**: every card gains `url`, every `series[]` item `url` (the url of its last point that has one, else the fixed link of the series, else null), every `hits[]` item `url` (the url of the point that set the threshold off), every `rows[]` item of a table `url`. The card's `url` is the first hit's, else the main series'. A monitor without links has `url: null` everywhere.
- **`state.suggestions[]`** of kind `monitor` carry `url` (the page of the threshold that went off) beside `link` (the card in the app), only when there is one.
- Fixture `cmd-result-sample.json`: …1310 and …1311 (the prices card with a url per series, on its hit and on the card), …1320 (`url` null).

Contract 1.137 (12/11/2026, the maintainer from the app at 14:36 and 15:03: «Un link a una sezione che non mostra immagini ma che mostra solo il testo non è di aiuto»; the choice card he approved at 15:10; tasks supervisor-attesa-allegati-12-11 and supervisor-scheda-scelta-12-11, for the app app-attesa-immagini-12-11). Additive, `v` stays 1.

- **A choice card in one command**: `supervisor task wait-ok ID --what "what to decide" --desc "the real description" --option "A arrows|pros and cons in one line|mock/a.png,mock/a2.png" --option "B panel|…|mock/b.png" [--where D] [--files x.pdf]`. 2 to 4 `--option`, labels up to 24 characters, «(consigliata)» in a label as before; relative paths from the task's folder; `--where` optional. `--options "A|B"` stays. A new `wait-ok` on the same task is a new round of the same card. Sessions on other hosts have no registry: the master opens the card for them. `task prova … --files` attaches files to a test.
- **Every item of ops `attese` and `attesa`** (ok, choice and test cards; chat items have the same keys, mostly null):
  - `description`: text or null;
  - `options[]`: as before `{n, label, value, recommended?}` plus `description` (the line of pros and cons, or null) and `files` (or null);
  - `files`: `[{path, name, mime, size, kind, session}]` or null. `kind` is `image`, `document` (pdf, text, markdown, html, office, svg) or `other`; `size` in bytes. A choice: the files of all its options plus `--files`; a test card: the files of its tests, each once. `session` null = declared in the request;
  - `card_id`: the card's stable id, the id of its first round (later rounds have new ids, as before, and the same `card_id`);
  - `state`: `open`; `answered`: null;
  - `actions` of a choice: after the options, «None, redo» `{op: "approval_redo", arg: <task>, session: null}` with `text_field: "text"`, then «Close without ok».
- **Op `attesa`** also carries `rounds`: the earlier rounds of the same card, oldest first, `[{id, at, text, description, options, files, state, reason, by, answered_at, choice}]` where `state` is `redo` (with the reason), `closed` or `replaced` (asked again with no answer); `[]` at the first round. A request with no declared files whose `msg` sent files (SendUserFile, a file written in that turn) gets those, with `session` = `msg.session`. Op `prove` with a number (1.134) has `files` too.
- **Archive**: op `attesa` with `archive: true` takes the id of ANY round of a card, open or not, also after the answer (up to 180 days): the card from its latest round, `state` `open` | `chosen` | `approved` | `redo` | `closed`, `answered` `{by, at, choice, reason}`, `actions` `[]` when it is no longer open, and its `rounds`. Without `archive: true`, as before: an error when it no longer waits, so old apps do not change.
- **New op `approval_redo`** («None, redo»): `arg` the task, `text` the reason (required, up to 300 characters). The round stays discarded with that reason (`state: redo`), the task goes back to work, the session receives «nessuna, rifare» with the reason. Errors: unknown task, empty reason. A task no longer waiting answers ok with `closed: false`, as `approval_close`. In the terminal: `supervisor task redo ID --by B --reason T`.
- **To show a file: op `file`** with `arg` = `files[].path` exactly and `session` = `files[].session`. A declared file (`session` null) is served only while its request is open; afterwards it is refused as «not listed». A file with a session is served as any file of that transcript (1.24). The rest of `file` as before (`parts`, the local web app; since 1.171 an image is reduced only with `fit`).
- **`msg` («Da dove viene») is chosen better.** A request with files: the message that sent them. Otherwise, in the turn of the call that opened it, the message sharing most words with the question and its options; with none better, the first after the call, as before. Messages are the assistant's texts and, new, the captions of SendUserFile: the question asked in a caption (as the master does with mockups) was skipped, and the card pointed to an unrelated text after it. `msg.id` can be a SendUserFile entry, found by `transcript n:around=<id>` as any entry.
- `ops` in the three state fixtures: `approval_redo` after `approval_close`. Fixture `cmd-result-sample.json`: …1300 (`attese`: the new keys on every item, the choice with files and «None, redo»), …1301 (`attesa`: options with lines and files, one earlier round discarded), …1370 (`file` of a declared file, `session` null), …1380-1382 (`approval_redo`: done, no reason, no longer waiting), …1390 (`attesa` with `archive: true` of a chosen card); `prove` with a number: `files` null.

Contract 1.136 (11/11/2026, the maintainer from the phone at 19:49 and 19:51: the documents of Verifica show only the generic icon; task supervisor-anteprime-documenti-11-11). Additive, `v` stays 1.

- **Op `thumb`** (a read, in the slow lane): `arg` = the id of a delivery of the results index (`state.results.items[].id`, the `items[].id` of op `results`). The answer is its preview, made once by the relay and kept: `{id, path, at, kind, …}` where `kind` is
  - `image`: `mime` `image/jpeg`, `data` (base64), `width` (at most 480 since 1.186, before 240) and `height`; under 30 KB. PDF: the first page; office documents (doc, docx, odt, rtf, xls, xlsx, ods, ppt, pptx, odp): through LibreOffice to PDF, then its first page; images: made smaller; on macOS Quick Look when the others are missing;
  - `text`: `text`, the first lines of txt, md, csv, tsv, json, log, yaml (at most 20 lines and 1200 characters);
  - `none`: `why` is `no_tool` (no converter on that computer), `missing` (the file is gone), `remote` (the delivery is on another computer), `type` (a kind with no preview).
- It carries `etag` like every read (1.135): the app asks once, keeps the preview, and later sends the `etag` to get `unchanged`. A preview is made again only when the file changes on disk. An id not in the index is an error («result <id> not found»).
- The results scan makes the missing previews at low priority, at most three per round, so the first request usually finds it ready.
- `ops` in the three state fixtures: `thumb` after `monitor_refresh`. Fixture: `cmd-result-sample.json` …1360 (image), …1361 (text), …1362 (none, `type`), …1363 (an unknown id).

Contract 1.135 (11/11/2026, tasks supervisor-installazione-semplice-11-11 and supervisor-plugin-frase-doppia-11-11: a colleague's web app showed the master closed while it was open; the maintainer from the app: «correggere la ripetizione "vale dalle sessioni nuove"»). Additive, `v` stays 1.

- **The daemon beats by itself.** Without cron the daemon published `/state` only when a hook or a command asked: the push of the master's start could run before Claude Code had registered the session, and nobody pushed again, so the app showed the master `gone`. Now the daemon asks for a light push every `relay.heartbeat_s` (60 s, at least 5) with no request in between, as the cron beat does; a new file in an account's `sessions/` folder makes the next beat a full collection.
- **`reopen` of a session that is running** answers ok true (it was ok false), with the same text («NAME is already running») and `session`: the app had asked from an old state, and a push follows at once.
- **`launch` of the master's folder with the master running** (no `text`) launches nothing: ok true, «master is already running», `session` the master; before, it opened a second master («master-2»).
- **`plugin_update` and `plugin_update_all`**: the text says what was updated and no longer ends with «it applies to new sessions», which the app adds itself: «chrisbanes-skills@chrisbanes-skills updated»; several plugins updated together are one line, «updated: a@m, b@m», followed by one line per plugin that failed. The CLI still prints the phrase, once, at the end.
- **The weight on Firebase** (task supervisor-relay-peso-firebase-11-11: 5,88 GB stored on 1 free, 288.812 entries in `/result` never removed, 12,3 GB downloaded in 11 days on 10 a month; the web app's reads every 30 s are most of it).
  - **`etag` and `unchanged`.** Every successful read (an op of the passive list: `transcript`, `monitors`, `decisioni`, `prove`, `results`, `agenda`…) carries `etag`, 16 hex characters, the fingerprint of its `text`. A Cmd may carry `etag`: the one of the last ok answer the app has for the same op and `arg`. If the text is the same the result is `{id, ok: true, text: "", etag, unchanged: true, at}`: the app keeps what it has. A Cmd without `etag`, and an older relay, get the whole text as before. A command that changes something has no `etag`.
  - **Results leave `/result` 6 hours after they are written** (`RESULT_TTL_S`): a device back online hours later still finds the result of a command it sent before; about 85 MB stay at today's rate. The entries written before this version stay until `supervisor relay results-prune --yes`, run only on the maintainer's choice (`--dry-run` counts them).
  - **`/state` equal to the one already published is not published again for 100 s** (`STATE_REPUBLISH_S`; 150 s until 0.8.263, which with a push a minute left 180-240 s between two publications, over the guard's and the apps' 180 s of «stale»): `published_at` stays the one of the last real publication. The local copy of `relay web` is always written.
  - **Connections are used again** (0.8.284, 27/12/2026): the relay's calls to Firebase share up to 6 open connections (`HTTP_POOL_MAX`), each used again within 50 s (`HTTP_IDLE_S`; Firebase closes an idle one between 40 and 75 s). A new connection costs about 5 KB of download, on 29,000 calls a day.
  - `supervisor relay usage [--json]`: the relay's own count of today (results and their bytes, unchanged answers, removed, state published and skipped), the source of the master's monitor.
  - What the apps can do to stay under the free threshold (not in the relay): send `etag`; read `/events` from the last key they have (`orderBy="$key"&startAt="<last key>"`: the keys start with the epoch) instead of the last 200 at every state; poll only the page on screen.
- Fixture: `cmd-result-sample.json`, the text of the `plugin_update` sample; …1350 (`monitors` with its `etag`), …1351 (the same read sent with that `etag`: `unchanged`).

Contract 1.134 (10/11/2026, supervisor-app's proposal for the links `#/prova/<n>`, task app-prova-link-10-11 approved by the maintainer; task supervisor-prova-numero-10-11). Additive, `v` stays 1.

- **Op `prove` with `arg`** (still a read): `arg` = the number of a test (the `id` of the list, the `<n>` of the link `#/prova/<n>`), as a string or a number. The answer is that test alone, also when it is confirmed, retired by a newer build, or its task is closed, so no longer in the list: `{id, task, short, title, session, project, build, dove, fai, atteso, state, text, at}`, in this order.
- **`state`**: `todo` (no outcome yet), `ok` (confirmed), `ko` («Non va»), `red` (confirmed, the task is still open and its check came back red: the same condition as an entry of the list's `red`). **`text`**: the person's words for `ko`, the reason of the red check for `red`, null otherwise. **`at`**: the epoch of the outcome (for `red`, of the red check); for `todo`, when the test was written.
- `short`, `title`, `session`, `project` are the task's, as in the list (`project` is the same name as `state.sessions[].project`); null when the task is no longer in the registry.
- Not ok, one line: a number that does not exist («prova 999: non esiste»), an `arg` that is not a number. With no `arg`, or an empty one, the answer is the list as before (`{at, n, builds, groups, ko, red, archived}`).
- No new op: `ops` in `/state` does not change, so an older relay cannot be told apart from the list of ops; it ignores `arg` and answers the whole list, which has no `id` at the top: the app treats that as «not supported».
- Fixture: `cmd-result-sample.json` …1330 (`todo`), …1331 (`ok`, task closed), …1332 (`ko` with its text), …1333 (`red` with the reason), …1334 (a number that does not exist).

Contract 1.133 (10/11/2026, the maintainer from the web app at 13:03: «nella sezione monitoraggio vorrei che aggiungessimo un tasto per ogni monitoraggio che effettui l'aggiornamento immediato»; task supervisor-monitor-aggiorna-10-11). Additive, `v` stays 1.

- **A refresh on request.** A monitor may declare a refresh command in its `def.json`: `refresh {cmd, timeout_s (default 180), min_interval_s (default 60)}`. It is written only from the CLI of the relay's machine (`supervisor monitor set ID --refresh "CMD" [--refresh-timeout S] [--refresh-min-interval S]`, `--no-refresh` to remove it; the same options on `monitor add`). The command's text never travels: not in the card, not in `/state`, and nothing the app sends is ever run or written.
- **Op `monitor_refresh`** (it changes something: not a read). `arg` = the monitor's id, nothing else; every other field of the Cmd is ignored. It is in `/state.ops` after `monitors`: when it is missing the relay is older and the app shows no button. Answer ok: `text` is the card (the same JSON as `monitors` with `arg`) with `refresh.state: "running"`; the run goes on in the background. When a run is already going the answer is still ok with the same card, and no second run starts. Answer not ok, one line to show: an id that is not valid, a monitor that is gone, a monitor with no refresh command, a request too soon after the last run (it says in how many seconds).
- **The card** gets two fields, in `monitors` with and without `arg`: **`refreshable`** (true when the monitor declares a command: show the button only then) and **`refresh`**, null when `refreshable` is false, otherwise `{state, started, ended, rc, message, retry_at, timeout_s}`: `state` `idle` (never run) `| running | ok | error`; `started` and `ended` epochs in seconds or null (`ended` is null while it runs); `rc` the command's exit code, 124 when it timed out, null when idle or running; `message` the last non-empty line of the command's output, at most 200 characters, or null (after a timeout, or a run that died before writing its outcome, the sentence is supervisor's); `retry_at` the epoch from which a new request is accepted (the end of the last run plus the minimum interval) or null: before it the button is disabled; `timeout_s` the longest a run may take.
- **Knowing it ended.** While `refresh.state` is `running` the app reads `monitors` with `arg` = the id again every few seconds, for `timeout_s` at most; when the state is `ok` or `error` the same card already has the new points, value and verdict. `/state.monitors` keeps its shape.
- **The run** (`supervisor monitor refresh ID [--wait]`, the same code for the op): `nice -n 19 sh -c CMD` in the home, with `SUPERVISOR_MONITOR_ID` in the environment; the command writes its values with `supervisor monitor point` (it is the collector's own script). One lock per monitor, held by whoever runs; at the timeout the command's whole process group is killed. The state is `monitors/<id>/refresh.json`; every run writes one `monitor-refresh` row in the ledger, and the op is logged and written in the ledger like every command that changes something. CLI exits: 0 started or done, 1 failed or timed out (`--wait`), 2 usage or no command, 3 already running, 4 too soon.
- Fixture: `cmd-result-sample.json` …1320 (`monitor_refresh` started: the card with `refresh` running), …1321 (a monitor with no command), …1322 (too soon); …1310 and …1311 get `refreshable` and `refresh`. `state-1/2/3`: only `ops` (`monitor_refresh` after `monitors`).

Contract 1.132 (09/11/2026, the maintainer at 09:07: «Ok, fai i compiti dei Monitoraggi», category «Board» at 09:08; task supervisor-monitoraggi-09-11). Additive, `v` stays 1.

- **The Monitors.** Values collected by scripts, never by a model, kept by `supervisor monitor` in one format: a folder per monitor next to the config (`monitors/<id>/def.json` and `points.jsonl`, one `{ts, series, value}` per line). The sentence (`verdict`) is written by whoever collects.
- **`/state.monitors`** `{n, watch, at}`: how many, how many to watch, the time of the last value. Absent with no monitors (the three state fixtures have none). The cards are too big for the 8 KB: they come from the ops.
- **Op `monitors`** (a read): with no `arg`, `{at, items: [card]}`; with `arg` an id, that card alone, and an id that is not valid or no longer there is an error. One op only: the ops list travels in `/state` (`ops` gets `monitors` after `attesa` in the three state fixtures). The link of a monitor is `<relay.web_app_url>/#/monitor/<id>`.
- **The card**: `id`, `title`, `form`, `unit` (or null), `status` `ok | watch` (watch = a threshold is hit now), `verdict` and `verdict_at`, `value` and `delta` already formatted in the config's language («1.749 €», «−9,8% in 7 giorni», «−1 in 7 giorni», «−10% dall'8/11»; for a currency the delta is a percentage), `delta_pct` (number or null), `delta_since` (the epoch it is compared with: the value of 7 days before, or the first one), `at` (the last value), `source`, `every`, `example` (true = not real data: show it), `alerts` `[{kind, value, series, text}]`, `hits` (the alerts hit now, same shape, `series` the one that hit), `series` `[{name, points: [[ts, value]], n, last, last_text, min, max}]`, `link`. `points` are at most 60 per series (the time split in 60 equal parts, the last value of each); `n`, `min` and `max` count the whole history.
- **The forms**, a closed catalog (Claude Code's dataviz skill, choosing-a-form): `tile` (a value with its delta and a sparkline), `line` (one series in time), `multiples` (several series, one small chart per series over the same days), `bars` (counts per day: the points of a day are summed, one point per day at midnight), `meter` (a value against a limit: the card adds `max`, `limit` formatted and `pct`), `table` (rows: the card adds `rows [{name, value, text}]`, the last value of each series), `status` (yes/no: `value` «sì» or «no», `delta` «da N giorni», one point per day, 1 or 0). One scale per chart, never two axes. A form outside the catalog is refused by the CLI.
- **Thresholds and «Board».** `alert` kinds: `below` and `above` (on the last value), `new_min` and `new_max` (the last value is strictly lower or higher than every earlier value of the series: a value that stays the same is not a hit), each bound to a series or to all. While one is hit there is ONE item in `state.suggestions`: `kind: monitor`, `key: monitor:<id>`, `source: script`, rank 3, and the new optional field **`link`** (the monitor's link; absent on every other item). It leaves when the value is back (closed as resolved). Accepting it sends the master its prompt; «Mai» and an accepted item are respected as for the other script items.
- Fixture: `cmd-result-sample.json` …1310 (`monitors`: a `multiples` to watch with its threshold and a `tile` marked example), …1311 (`monitors` with `arg`), …1312 (an id no longer there). `state-1/2/3`: only `ops`.

Contract 1.131 (07/11/2026, supervisor-app at 23:48: «actions espliciti, title, card.deploy»; task supervisor-attese-campi-07-11). Additive, `v` stays 1.

- **`title`** on every item of `attese` and `attesa`: one line, at most 120 characters, for lists («Ti aspettano anche»): the task's short name for a card, the question's text for chat; null when there is none.
- **`card.deploy`** on ok and choice cards: true when `what` or `where` names production (the same rule as `approvals[].deploy`): the card shows the «production» mark.
- **`actions`**, the card's buttons in display order: `[{label, style, cmd, text_field?, recommended?}]`. `style` `primary | option | secondary`; `cmd` the relay command ready to send (`op`, `session`, `arg` and the op's own fields: `text`, `choice`, `result`, `action`, `kind`, `question`); the app adds `id`, `issued`, `by`, `device`. `text_field` names the field of `cmd` the person writes before sending (the reason of a «Does not work», a free reply, the reason of «Close without ok», optional there); absent = send `cmd` as it is. Per kind:
  - ok: Approve (`approve`), Close without ok (`approval_close`, `text_field: text`).
  - choice: one button per option (`approve` with `choice` = the option's `value`, the recommended one `primary` with `recommended: true`), then Close without ok.
  - prova: Works (`prova`, every open id, `result: ok`), Does not work (`prova`, the first id, `result: ko`, `text_field: text`).
  - pausa waiting for a proof: Works (`decisione` `provato`), Does not work (`non_va`, `text_field: reason`), Not now (`not_now`); any other pause: Reply (`prompt` to the session, `text_field: arg`), Not now, Drop it (`drop`, `text_field: reason`).
  - question: one button per option (`answer` with `arg` the option's number and `question` the id).
  - prossimi: one button per item (`prompt` with the item's text), Reply (`prompt`, `text_field: arg`), Done (`attention_done`, `kind: turn_blocking`); needs_you: Reply, Done (`kind: needs_you`).
  - login: none (the master redoes it).
- **Fix of 1.130**: `answer` of a `question` was `{op: answer, arg: <question id>}`; it is now `{op: answer, session, question: <question id>}`, the option's number goes in `arg` (see its `actions`).
- No change to `/state` nor to `state-1/2/3`: the three fields live in the two ops. Fixture: `cmd-result-sample.json` …1300 and …1301 carry them.

Contract 1.130 (07/11/2026, the maintainer at 20:16: «ok … ti aspetta (o decidi)», the mockup approved at 21:04; task supervisor-attese-link-07-11, the card is app-scheda-ti-aspetta-07-11). Additive, `v` stays 1.

- **A «wait»** is any question waiting for the person, with a stable id: `w` and 10 hex digits from its key (task and time of the request, session and time of the turn, question id), the same in every read, a new one for a new request. `type` `carta` (from the registry: ok, choice, pause waiting for the person, proof, login) or `chat` (a turn closed with a «Next:» item marked «!», a `needs-you`, an AskUserQuestion).
- **Link**: `<relay.web_app_url>/#/attesa/<id>`; the Android app opens the same address. `relay.web_app_url = ""` gives `link: null`. The master's «Ti aspettano» line (UserPromptSubmit hook) now lists the ok cards too and puts each item's link; the master copies it into its «ti aspetta X» reminders.
- **`/state`**: `wid` on `attention[]` entries that are questions (`question`, `needs_you`, `turn_blocking`; absent on the others) and on every `approvals[]` entry. The `decisioni` items (ok, pause, needs_you, login) and the `prove` items carry `wid` too (one per task for the proofs).
- **New op `attese`** (a passive read): `{at, items}`, the open waits from the oldest. Each item: `{id, type, kind, label, label_text, session, task, text, options, at, card, link, answer}`.
  - `kind` `ok | choice | pausa | prova | login | prossimi | needs_you | question`; `label` `decide | choose | verify | reply` and `label_text` in the config's language («Decidi», «Scegli», «Verifica», «Rispondi»).
  - `options` `[{n, label, value, recommended?, description?}]` or null: `label` clean, `recommended` true for «(Recommended)»/«(consigliata)» at the end, `value` what the answering op wants (the label as written in the request).
  - `card` for ok and choice cards: `{what, where, untested, undo, undo_how}`, the fields wait-ok has (absent keys = not written), null otherwise.
  - `at` the time of the question (how long it has waited = now − at).
  - `answer` the op that answers, the same as the card's buttons: `{op: approve, arg: task}` (with `choice` for a choice), `{op: prova, arg: "n,n"}`, `{op: decisione, arg: group key}`, `{op: answer, arg: question id, session}`, `{op: prompt, arg: session, done: {op: attention_done, …}}` for a «Next:» (the chosen option is the prompt), `{op: attention_done, arg: session, kind: needs_you}`; null for a login (the master does it).
- **New op `attesa`** (a passive read, slow lane): `arg` the id. The item as in `attese` plus `msg`, where the question was explained: `{session, session_id, id, uuid, text, key, at}`. `id` is the transcript entry id (`<uuid>.<i>`, the same as in `transcript`: «Open in the transcript» asks `transcript` with `n:around=<id>`, and `session_id` for a closed session), `uuid` the message's uuid, `text` up to 1500 characters, `key` the sentence to highlight (the one sharing most words with the question and its options). `msg` is null when the transcript has no trace of it (an old request, a session on another host without a local copy). An invalid id or a wait that is no longer open is an error («<id>: this question is no longer waiting …»).
- Fixtures: `state-1/2/3` (`wid` on attention and approvals, `attese` and `attesa` in `ops` after `approval_close`; some test texts shorter to keep the 8 KB cap), `cmd-result-sample.json` (…1300 `attese`, …1301 `attesa` with `msg`, …1302 a wait no longer open).

Contract 1.129 (06/11/2026, the maintainer at 15:06: the choice cards must always close and never stay stuck; task supervisor-approval-close-06-11). Additive, `v` stays 1.

- **New op `approval_close`**, from a touch like `approve`: `arg` the task id (an entry of `approvals`), `text` the reason (optional, at most 300 characters). The relay withdraws the request for an ok without approving it: the registry records it as superseded («carta di ok chiusa da <by> senza ok (superata): <reason> (dal telefono)», in the task's steps and in the tidying log, never as an ok), the task goes back to `running` (or `assigned` when it has no session), and its session and the master get a `talk` saying the card was closed without an ok. The entry leaves `approvals` at the next push.
- **Answer**: ok with `{task, closed, state, text}`. `closed` is false when the task no longer waited for an ok (already approved, done, cancelled, or the card already closed): still ok, so the app removes the card in every case. Only an unknown or invalid id is an error («<id>: compito sconosciuto»).
- Fixture: `cmd-result-sample.json` (…1290 a choice card closed, back to `running`; …1291 a task already approved, `closed: false`; …1292 an unknown task, the error). Added after 0.8.137 at the app's request.

Contract 1.128 (06/11/2026, the maintainer: «dobbiamo migliorare la gestione dei riavvii improvvisi e gli allineamenti»; task supervisor-riavvii-allineamenti-06-11). Additive, `v` stays 1.

- **New event kind `plugin_stale`**: an account's supervisor plugin cache is behind the checkout (what `supervisor doctor` calls `plugin_stale`: the sessions' hooks run the old version, the commands the new one). The guard checks every 10 minutes and sends it once per (account, cache version, checkout version), after the mismatch has lasted 30 minutes (a release moves the checkout a few minutes before it installs). `account` and `ref` are the account, `session` null, `title` «Plugin supervisor indietro: <account>», `body` the versions and the command that aligns them. The master gets the same text with a `talk`; Telegram is the fallback as for the other guard events. An app that does not know the kind can show it as a plain notice.

No fixture change: an event has the shape of the others in `events-sample.json`.

Contract 1.127 (06/11/2026, the maintainer: «ho usato la ricerca, ma mi apre semplicemente la master sull'ultimo messaggio … la ricerca avrebbe dovuto riportarmi a quel punto del transcript della chat»; task supervisor-trascrizione-attorno-06-11). Additive, `v` stays 1.

- **op `transcript` takes `n:around=<id>`**: the `n` entries around that entry (the `entry` of a `search` hit), about half before and half after; near the start or the end the page moves to the other side, so it still holds `n` entries when there are. The entry may be in an earlier conversation of the same session (1.126): the page then carries the separators it crosses. The answer adds `anchor` (the id asked for) and `more_after` (true when newer entries follow); `more` keeps its meaning (older entries before). From there the app scrolls with `before=<first id>` and `after=<last id>`, which follow the chain both ways. An id that is not there is refused with «no entry <id> in the transcript», as `before=` is; pages without `around` carry no new key.
- **`search` hits gain `sid`** (the conversation's id). A hit in an earlier conversation of a live session (before its `/clear`, a restart or a resume) now carries that session's name and `live: true`, so the app opens the session and asks `around`. For a hit with `live: false` the app asks `op transcript` with `sid` and `session: null` (1.82), also with `around`.
- With `around` the page is trimmed to 60 KB from the end farther from the entry, which always stays.

Fixture: `cmd-result-sample.json` (…1240 a search hit before a `/clear` of a live session, …1241 the page around it, with the separator; …0170 hits now carry `sid`).

Contract 1.126 (05/11/2026, the maintainer: «con il clear automatico rimangono visibili solo i prompt inviati e non i transcript di risposta»; task supervisor-catena-trascrizioni-05-11). Additive, `v` stays 1.

- **op `transcript` follows the session across its conversations.** After a `/clear` (also the automatic one after a handoff), a restart or a resume, a session writes a new transcript; until now the chat showed only that one. Now, when a page reaches the start of the current conversation, or the id asked for is in an earlier one, the relay goes on into the conversations before, of the same session, up to 7 days (at most 12). A chat open across a `/clear` that asks `after=<id of before>` gets the new entries, no `reset`.
- **A new entry role, `separator`**, between two conversations: `{id, role: "separator", reason: "clear"|"startup"|"resume"|"restart"|"compact", at (epoch of the new conversation's start, from the PC), memory: "none"|"handoff"|"all"|"summary", handoff (the file announced, or null), text}`. `memory` is what the session remembers from there on: nothing after a `/clear` or a clean restart, only the handoff when one was announced, all after a resume. A compaction inside a conversation gives a lighter one (`reason: "compact"`, `memory: "summary"`) at its place. `text` is a readable line in the relay's language («/clear alle 18:52: da qui la sessione ricorda solo il passaggio di consegne»), so an app that does not know the role can still show it.
- The chain comes from this computer's session ledger; sessions on win have no chain yet (no hooks there).

Fixture: `cmd-result-sample.json` (…1230 a page across an automatic `/clear` after a handoff, with its separator).

Contract 1.125 (05/11/2026, the maintainer: «All'avvio di una sessione, o al clear o al riavvio, le informazioni sul modello mancano nell'header … se si cambia modello durante un turno, l'operazione riesca»; task supervisor-modello-stato-05-11). No new key, `v` stays 1.

- **`sessions[].model` and `effort` are there before the first turn.** After a start, a `/clear` or a restart the transcript has no turn yet. The model now comes from Claude Code's own SessionStart payload (`model`, measured in 2.1.318), noted for the session until a newer turn says it; the effort, and the model when that is missing, from what Claude Code gives the status line (fable-director's snapshot in `relay.window_hint_dir`). Never over a turn or a change from the selector. A session of win gets them at its first turn, as before (no hooks there).
- **op `model` and `effort` on a busy session succeed**: answered ok with «<name> is working: model <label> is chosen and applies at the end of the turn, before the next prompt» (effort alike). The change waits, `sessions[].model`/`effort` show the chosen value at once, and supervisor applies it as soon as the turn ends (the Stop hook here; the hosts poller for win), with the same checks as before. A session on a dialog or with text typed is still refused with its reason (rc 3); the effort refusal sample …0121 is now this answer.

Fixture: `cmd-result-sample.json` (…0121 effort on a busy session, ok with the pending text; …1220 model on a busy session).

Contract 1.124 (05/11/2026, from the master for the app: with the private repository «Invia dal mio GitHub» works only for who can read it; task supervisor-feedback-github-ok-05-11). Additive, `v` stays 1.

- **The draft of `feedback_app` gains `github_ok`** (bool, before `options`): true only when the GitHub account of the relay's computer can read frsorrentino/supervisor-feedback (`gh api repos/frsorrentino/supervisor-feedback` answers 200); false on 404, without gh or without its login. The answer is remembered 10 minutes; a gh that does not answer gives false and is asked again next time. The app shows «Invia dal mio GitHub» only with `github_ok: true`, and hides it when the key is missing (a relay before 1.124). `options` does not change.

Fixture: `cmd-result-sample.json` (…1210 the draft with `github_ok: true`).

Contract 1.123 (05/11/2026, the maintainer: «Nel Feedback l'immagine scelta probabilmente non arriva su GitHub: l'invio anonimo la scarta e da GitHub va aggiunta a mano. trova rimedio»; task supervisor-feedback-immagine-05-11). Additive, `v` stays 1.

- **op `feedback_app`, no new field in the command**: the screenshot still comes as `share` with `screenshot_ok: true` (1.121), as a JPEG or PNG. It now reaches the issue on both roads. Over 1 MB it does not go: the app should send it already reduced (1600 px, JPEG at 85 %).
- **Where it goes**: issues and screenshots go to the **private** repository frsorrentino/supervisor-feedback (the maintainer's choice, 05/11 12:51): nobody cleans what an image shows, so only the maintainer sees it. Before, the issues went to the public frsorrentino/supervisor.
- **The draft** gains `screenshot_notice`: with a screenshot, the line the sheet shows before the buttons («La schermata la vede solo il manutentore, nel repo privato dei feedback, così com'è: nessuno ne toglie nomi o dati. Guardala prima di inviare»); null without. The descriptions of `github` and `anonymous` say the screenshot goes with it and the repository is private; `github` says it works only for who can read it.
- **`anonymous`**: the screenshot goes to observe's service with the text, and the labels `app` and the kind; the service removes its metadata, stores it with a random name under `images/` of the private repository and links it at the end of the issue.
- **`github`**: the screenshot is uploaded first, the same way; `url` is the link of the issue already written on the private repository, its body ending with `- screenshot: ![screenshot](<link>)`. The person sends it without attaching anything; a person who cannot read the repository gets GitHub's 404, so the app may keep this button for the maintainer only.
- **The answer** gains `screenshot_url`: the image's link for `github`, null otherwise (for `anonymous` the link is in the issue). When the screenshot could not go (over 1 MB, the service's limit of the day, a service that refuses the image), the send still goes, without it (for `anonymous` the text is sent once more alone), and `text` says so and why.

Fixture: `cmd-result-sample.json` (…1210 the draft with `screenshot_notice`, …1211 anonymous with the screenshot, …1212 github with `screenshot_url` and the link in the body, …1213 later with `screenshot_url` null).

Contract 1.122 (05/11/2026, from the master: at 09:50 rule 1 of the tidying took tests #102-#106 of a pre-release out of «Prova» because a newer one contains it, and closed the pauses of four tasks never tested; at 10:29 an unrelated task closed green on the newer pre-release would have closed them as superseded; task supervisor-supera-prove-05-11). No new key, `v` stays 1.

- **Rule 1 carries a test over instead of taking it away.** When a newer tag of the same project contains the build of a test still to do, a test of the bench is retired and the same test (task, `dove`, `fai`, `atteso`) is written on the newer build: a new id in op `prove`, so an id the app showed before is refused as gone and the next read has the new one. A pause with `prova` stays open: its `prova.release` becomes the newer tag and its `reason` names it (the old tag in the text replaced, or «· si prova sulla pre-release <new>» added). The row in `state.tocca.today` says «portata avanti» (it), «carried over» (en).
- **A task closes as `superseded` only with a test of its own ok on the pre-release that carried it**, and nothing taking it up again (no open or new pause, no test to do, no step of its session). Another task of the project closed green on that pre-release closes nothing: its tests speak of its own work. A pause with a test is answered as before («Tutto va» / «Non va»), never closed by rule 1.

Contract 1.121 (04/11/2026, the maintainer from the phone: a Feedback button in the app for whoever uses it, by the observe road; task supervisor-feedback-app-04-11). Additive, `v` stays 1.

- **New op `feedback_app`**, only from a touch (`device`, as every feedback op), in two steps.
- **First step, the draft**: `kind` (`suggerimento` or `bug`), `text` (at most 4000 characters), `tech` (optional, the technical data the app adds by itself: `{key: value}`, keys `[a-z_]{1,20}`, at most 10, values cut at 80), `share` (optional, the id of a `/share` upload with the screenshot, as for «Condividi») together with `screenshot_ok: true`, the person's yes; a `share` without it is refused and the upload deleted. The relay records an observation of `supervisor-app` in observe's box (a note, `source: "app"`, `app_kind`, `tech`; the screenshot, if any, kept with it on the relay's computer, never sent) and answers ok with a JSON text: `{hash, kind, label, title, body, screenshot, options}`. `title` and `body` are the anonymized draft (home, file names, emails, secrets cleaned as in observe), in the form the anonymous service accepts. `options` are the three buttons, in order: `{id: "github", label: "Invia dal mio GitHub", description}`, `{id: "anonymous", label: "Invia anonimo", description}`, `{id: "later", label: "Non ora", description}`; the labels in the relay's language, the descriptions say when the screenshot does not go.
- **Second step, the send**: `hash` (the draft's) and `choice` (`github`, `anonymous` or `later`). Answers ok with `{choice, url, text}`. `github`: `url` is the link of the issue already written on frsorrentino/supervisor (title, body, labels `app` and the kind) for the app to open with the person's GitHub, where the person can attach the screenshot. `anonymous`: the draft goes to observe's anonymous service, never the screenshot (the service takes text only); `url` is the issue's. `later`: nothing goes, `url` null, the observation stays. A draft goes once and lasts a day: the same hash again, or an unknown one, is refused («write the feedback again»).
- **Where the issues go**: the public repo frsorrentino/supervisor, where the anonymous service already sends `supervisor-app`. From GitHub they carry the labels `app` and `bug` or `suggerimento` (applied by GitHub when the person can label the repo); the anonymous service puts its own labels (`from-observe`, `anonymous`) and the kind is in the title.

Fixture: `cmd-result-sample.json` (`feedback_app` …1210 the draft with a screenshot, …1211 anonymous, …1212 github, …1213 later, …1214 a screenshot without the yes, refused); every state fixture's `ops` has `feedback_app` after `feedback_text`.

Contract 1.120 (04/11/2026, the maintainer from the web app: «dobbiamo risolvere l'invio a vuoto di chiudi quando la sessione è senza finestra»; the master's proposal accepted at 13:23). Additive, `v` stays 1.

- **op `close` takes `when`**: `now` (or absent) as before; `after` = a session that is working, on a question or with a job in the background closes as soon as it stops; `force` = «Chiudi comunque», which the app confirms first: the relay sends Esc to the turn (or the question), stops the background shells, asks the session for a short handoff, and closes at the end of that turn or after 180 s anyway. An armed session answers ok with «<name> closes as soon as it finishes» or «<name>: stopped, writing the handoff; it closes at the end of the turn or within 180 s». A session that is not running is never armed: it stays with its reason; one open on the PC is armed like the others (20/11/2026, supervisor-chiudi-attaccate-20-11). An unknown `when` is refused with the valid values. The text always says the outcome, one line per session.
- **`state.sessions[].closing`** `{mode: "after"|"force", at, deadline}` (deadline null for after) while a closing is armed; absent otherwise. It goes when the session closes (then it is in `closed`), stops running, or after a day.
- **`/exit` (op `slash`) for a session without a window** goes the way of `close` (`supervisor close`), with its checks, the save and the outcome; nothing is typed in the pane. With a window it is typed as before.

Fixture: `cmd-result-sample.json` (`close` …1120 with when after, …1121 with when force).

Contract 1.119 (04/11/2026, the maintainer from the web app: «after reloading the PWA the transcript messages are lost, only the user's remain»). No new key, `v` stays 1.

- **`transcript` never answers an empty page with ok for a missing file.** A live session whose transcript cannot be found (its row, then its id in every account) is refused with «no transcript yet for <name>»; until now it was `{"entries": [], "more": false}` with ok, which the app took for the whole conversation and put in place of the entries it had. A session that has just started is refused the same way until its first turn: the app keeps what it shows and asks again.
- The short name the app shows (`x` for the tmux `pix-x`) finds its session when the names map of the last push does not translate it; the exact name always wins, and a short name two sessions share finds none.
- The local copy of a transcript on another host is made by one reading at a time: two readings together appended the same bytes twice.
- The relay.log line of a `transcript` says the page asked for (`· 50`, `· 50:after=<id>`).
- **`commitments[].session` and the keys of `sessions[].tocca` are the name of the live session** (`sessions[].name`): a task registered for `x` while only `win:x` runs is on `win:x`, a task of `pix-x` on `x`, so its «Approva» is on that card (supervisor-approva-sessione-win-04-11). The exact live name always wins; a name two live sessions share, a closed session or one never seen keep the registry name.

Contract 1.118 (04/11/2026, from the master: five pre-releases out overnight and «Prova» empty, the test written only in the steps). No new key, `v` stays 1.

- **A release with no test registered is noticed.** Every 10 minutes the guard runs `task unproven`: an open task, not paused and not superseded, with no test in force, whose commit (its id in the message) came out for the first time in a pre-release of the last 24 hours (the first tag containing it; the newest is named) or, without a tag, in a web published today (a deploy the relay saw, the commit between the previous deploy and this one). The session of the task (the master when it has none) is told once per release, with the `task prova` command to register it; the item then reaches «Prova» as usual.

Contract 1.117 (04/11/2026, from the master: Claude Code 2.1.318 `claude auth status` reports `loginExpiresAt`). Additive, `v` stays 1.

- **A new item kind in op `decisioni`, `login`**: an account whose login expires within 7 days, has expired, or is logged out. `{kind: "login", task: null, session: <the master's name>, account, label, expires_at (epoch, null when logged out), reason, since (the start of the 7 days, or the expiry once past), where: "here", asks: "other", title: null, plan_start: null}`; its group's `refs` is `["login:<account>"]`. `reason` says the date and time and what to do: write to the master «rifai il login di <label>» and keep ready the 6-digit code that arrives by email. No command for the person: the master does the login. The item counts in `state.tocca.decidi` and in the master's `sessions[].tocca`.
- The guard reads `claude auth status` of each account once an hour (every 10 minutes while an item is open) into `<state_dir>/login-expiry.json`; after the new login the item goes at the next reading. An account that does not answer keeps the reading before. «Non ora» works as on any group; «Lascia perdere» only tells the master.

Fixture: `cmd-result-sample.json` (`decisioni` …0901 with a login group).

Contract 1.116 (04/11/2026, from the master: a dependency closed as superseded). No new key, `v` stays 1.

- **A dependency is met by `done` and by `superseded`**: the work came out in a pre-release tested and closed, so the plan engine starts what waits on it, and a plan whose nodes are all done or superseded ends ok. Report card and KPIs still count only `done`.

Contract 1.115 (04/11/2026, from the master: some forty tasks of supervisor-app left running with no pause and no test after rule 1 of the tidying). Additive, `v` stays 1.

- **A new task state, `superseded`.** A task whose test rule 1 closed (a newer pre-release of the same project contains its build) and that nothing took up again since (no open or new pause, no test to do, no step of its session) closes as `superseded` when the task that carries that pre-release is closed green; at once if it already is. If that task is itself superseded, the newer pre-release that closed it is followed. An owner still open, failed or cancelled closes nothing. `superseded` is never `done`: no confirmation, no row in the report card, not in the closed-task counts of the KPIs; it is not an open state.
- **op `done`** (`task closed`): a row of a superseded task has `outcome: "superseded"`, its `at` the time of the closing.
- **`state.tocca.today.items[].kind`** gains `task` (rule 1): the task closed as superseded, among today's closings by themselves.
- Board counts (`task board`) gain the key `superseded`.

Fixture: `cmd-result-sample.json` (`done` …0760 with a row `outcome: "superseded"`).

Contract 1.114 (04/11/2026, from the master: four tasks «stalled» behind supervisor-app at work). No new key, `v` stays 1.

- **`state.commitments[].stalled`** (and `task impegni`, the master's hook, the night report) is measured on the session, as `task stall-check` since 0.8.115: a task of a session that made a step or a result on any task, or a commit in the folders of its tasks, within `tasks.stall_hours` is not stalled; it waits in the queue behind a session at work. `idle_s` and `last_step` stay those of the task.

Contract 1.113 (03/11/2026, the maintainer: «le decisioni superate devono andare da sole: semplificare, non dare compiti in più»). Additive, `v` stays 1.

- **Tidying, every 10 minutes (`task tidy`).** What no longer asks anything leaves «Tocca a te» by itself: (1) a test whose build a newer tag of the same project contains (`git merge-base --is-ancestor`), both a pause with `prova` and a test of the bench; (2) a pause, a test or a needs-you request of a task already done, closed or cancelled; (3) two needs-you requests on the same task: the newest stays; (4) tests only: no step for 7 days and the task not running, into the archive. A wait for an action of the person without a test never expires by itself. The closing is «superata»: the pause closes or the test is retired, with a step that says why; never a confirmation of the person, never a closed task (since 1.115 a task closes, as `superseded`, when the pre-release of rule 1 is closed green).
- **`state.tocca`**: `{n, prove, decidi, today}`, one count for home, menu and registry, from the same items as `sessions[].tocca` (1.111) and the sessionless ones: `prove` the tests of op `prove` plus the items of op `decisioni` with `prova`; `decidi` the other items of op `decisioni`; `n` their sum. `today`: `{n, items[≤10]}`, the closings of the tidying since midnight, newest first, `{task, short, kind ∈ pause|prova|needs_you, rule ∈ 1-4, at}`. Absent with a relay that does not compute it.
- **op `prove`**: `archived`, at most 30, newest first: `{task, short, kind, rule (4), text, at}`.

Fixture: `cmd-result-sample.json` (`prove` with `archived`); `state-2-idle.json` (`tocca` with two closings of today, a pause of rule 1 and a test of rule 2, since 0.8.114; other texts of that fixture were shortened to stay under the 8 KB cap).

Contract 1.112 (03/11/2026, reported by the maintainer: «cos'è questo messaggio che appare spesso?»). Additive, `v` stays 1.

- **A read replaced by a newer one** (several reads of the same op and session waiting together: only the newest runs; since 0.8.151, for `file`, `thumb`, `diff`, `changes`, `attesa`, `monitors` and `prove`, only those with the same `arg` too, so reads of different files or items all run) gets at once a result with `ok: false`, `superseded: true` and the text `relay.cmd_superseded` in the relay's language. `superseded` is present only there: a client closes that request in silence instead of showing an error, without reading the text.

Fixture: `cmd-result-sample.json` (a superseded read).

Contract 1.111 (03/11/2026, asked by the app for the session's single menu). Additive, `v` stays 1.

- **`state.sessions[].tocca`**: `{prove, decidi, guarda, segui}`, integers, only when at least one is not 0; absent otherwise and with an older relay. Counted as the pages count them, by the session's name (as `sessions[].name`): `prove` the tests to do of op `prove` plus the items of op `decisioni` that carry `prova` (1.107); `decidi` the other items of op `decisioni`; `guarda` the works of that session not yet seen in the results index (all of them, not only the ten of `state.results`); `segui` the items of op `seguiti` left behind (`rimasto`, stale) with that session, as of the hourly round.

Fixture: `state-2-idle.json` (atlas-shop). To stay under the 8 KB cap the fixture's commitments carry shorter `next` texts.

Contract 1.110 (03/11/2026, asked by the app: the win tile only while win works, the Chromebook's disk otherwise). Additive, `v` stays 1.

- **op `kpi`, `kpi_health.local_disk`**: `{free, total}` in bytes, the disk of this computer (the one holding the sessions' root), or null when it cannot be read.
- **`kpi_health.hosts[]`**: `working` (true or false) and `working_why`, the reasons in this order: `job` (a heavy job of `supervisor offload`/`heavy` running there, not queued), `session` (a session of that host busy), `cpu` (its CPU at or above `system.host_busy_cpu`, 0.25 by default, the same fraction as `cpu`). A host that is down does not work.

Fixture: `cmd-result-sample.json` (`kpi`).

Contract 1.109 (03/11/2026, asked by the app for the KPI bar). Additive, `v` stays 1.

- **op `kpi`, `kpi_health.commands`**: `{p50_s, p95_s, n}` or null: the response time of today's commands (the local day), from the device's `issued` to the result written on the bus, for every command of the bus (reads too); not the local API. `p95_s` at the nearest rank. A sample a little under zero (the device's clock ahead, up to 5 s) counts as 0; over an hour, or further under zero, is left out. Null with no commands today.

Fixture: `cmd-result-sample.json` (`kpi`).

Contract 1.108 (03/11/2026, asked by the app for the KPI bar). Additive, `v` stays 1.

- **op `kpi`, `kpi_health.latency`**: `p95_s`, beside `p50_s` and `max_s`, over the same samples (the last hour, from the push to a device's read): the value at the nearest rank, never interpolated; null with no samples.

Fixture: `cmd-result-sample.json` (`kpi`).

Contract 1.107 (03/11/2026, asked by the app for «Da provare» merged into the newest pre-release; `v` stays 1). The tests a pause waits for become fields, and «Da decidere» can close them.

- **op `decisioni`, every `items[]` of `kind` `pause`**: `prova`, `{project, release, web}` or null. Not null when the pause waits for the person to try something: `project` as the item's (as `sessions[].project`), `release` the pre-release tag or null, `web` the web version or null. A session writes it with `task pause ID --reason R --waits person --prova [--release TAG] [--web VERSION]`. A pause written before carries it only if its words say «prova» and name a pre-release (`pre-release <tag>`) or a web version (`web <x.y.z>`, `PWA <x.y.z>`); otherwise null.
- **op `decisione`**, two more actions, only a touch, on the group's items of `kind` `pause` (oks and needs-you stay where they are; a group with none is `ok: false`):
  - `action: "provato"` («Tutto va»): the person's confirmation on each of those tasks, with origin relay like a touch on Approve (`task confirmed` reads it), the pause closed, the session told; then each task's check runs in a process of its own: green closes it, red leaves it open with the session, as for the test bench. The answer does not wait for the checks.
  - `action: "non_va"` («Non va»), `reason` required (up to 300 characters): no confirmation, the pause closed, the reason recorded and sent to each task's session; the task goes back to it.
- To merge several groups (the same project's tests) the app sends one `decisione` per group key.

Fixture: `cmd-result-sample.json` (a pause with `prova` and one with `prova` null in `decisioni`, a `provato` and a `non_va`).

Contract 1.106 (02/11/2026, asked by the app for its «Da guardare» section). Additive, `v` stays 1. A result is a file a session sent with SendUserFile.

- **The index.** `<relay.dir>/results.json`, persistent: results, seen and notes outlive the session and its transcript. A detached scan at low priority, at most every 30 s, reads only the new bytes of the live transcripts and of the closed ones touched since the last scan, and only the lines naming SendUserFile; a send whose tool_result is an error is not a result, nor is a subagent's. A new index looks back 48 hours; what came more than a day before its birth is born seen. Deliveries older than 90 days leave the index. Sessions on another host are read from their local transcript copy.
- **One delivery, one result.** `path`, `mime`, `size`: the main file (a video, else an image, else an html page, else the first); the other files of the same send are in `files` (op `results` only). `kind`: `video`, `mockup` (an html page, usually with its image), `image`, `document`, `other`. `duration_s`: a video's length (ffprobe), else null.
- **Same work, versions.** In the same project, a caption with «versione N» / «version N» joins the work with the same title (the words before it), and `version` is N; without it, a send of the file the work's latest version sent is the next version (previous + 1) and keeps the work's title. `versions`: the highest version of the work. `changed`: the rest of the caption after «versione N», only for N > 1, otherwise null. Sessions often rewrite the same file for each version: `replaced` (op `results`) says the file on disk is no longer the one delivered.
- **`state.results`**: `{n_unseen, items}`, absent while the index is empty. `items[]`, at most 10, newest first: the latest version of each work not yet seen, `{id, session, title, kind, mime, path, size, at, duration_s, version, versions, changed, seen_at}`. `n_unseen` counts every such work. fit_state never cuts it, like `feedback`.
- **op `results`** (a passive read): `{groups, n_unseen, more}`. `groups[]`, the work touched last first: `{title, project, session, kind, at, versions, unseen, items}`; `items[]` from the newest version: the keys of `state.results` then `caption`, `files[{path, mime, size}]`, `notes[{at, text, pos_s}]`, `replaced` (true, false, or null for a file on another host). Past the 60 KB page the oldest works leave first, `more` true.
- **op `result_seen`**: `arg` the id. Seen counts for that version and the ones before it; the latest seen takes the work out of `state.results`.
- **Seen by feedback, a new version after a correction** (10/11/2026, task supervisor-verifica-feedback-10-11; the contract's fields do not change). A delivery is also seen when the person writes in that session after it, from the terminal or through the relay (never a message from another session, a notification or a reminder): `seen_at` is the time of that message. The session counts by name, so a message in the transcript that follows a `/clear` marks the deliveries of the one before. A delivery of the same session and kind that comes after such a message joins the work of the earlier one also when the file name differs, if the names are the same once version suffixes are dropped (`_sintetica`, `_corretta`, `_v2`, `-2`, a date): `version` is the previous + 1 and it keeps the work's title, so `state.results` carries the new file only. The index keeps `seen_by` (`feedback` or `touch`) and `feedback_at` for itself; they are not sent. The first scan with these rules goes over the index once.
- **op `result_note`**: `arg` the id, `text` up to 2000 characters, `pos_s` optional (a number ≥ 0, at most the video's length + 1). It reaches the session like any prompt from the phone, through the relay's `talk` (origin `relay`, the device prefix): «Nota su «Film», versione 8 di 8 a 36,7 s (path): text». With the session closed it stays in its inbox and the answer says so. Saved in the result's `notes` only once `talk` took it.
- **op `file`** also serves a path that is a result's file in the index, with the session closed too: the same paths a transcript listed, never a new one.

Fixture: `state-3-stale.json` (one result), `cmd-result-sample.json`.

Contract 1.105 (02/11/2026, asked by the maintainer on 28/10: a section of the app for the notes of claude-observe). Additive, `v` stays 1. Nothing is ever sent without the consent or a touch: the three ops refuse a command without `device`.

- **`state.feedback`**: `{at, plugins, notice}`, absent when no installed plugin carries a copy of claude-observe. One row per plugin (by name; of two accounts the newer version), read with that plugin's own copy of `observe.py`, at most every 5 minutes or right after a `feedback_*` op. `plugins[]`: `{plugin, version, new, pending, security, anonymous, consent{on, since}, last_sent{at, url} | null, top[{call, error, count}]}`. `new`: records not yet sorted; `pending`: what a send would carry; `security`: counted apart, never sent from the phone (they have a private path). `anonymous`: the anonymous service is available for this plugin. `consent.since`: when the yes was given (ISO), null when off. `last_sent`: the last send from the app, otherwise the URL of the last reported record with `at` null. `top`: the three most frequent errors among `pending`, cleaned as observe sends them (call ≤ 60, error ≤ 100 characters). fit_state never cuts `feedback`: it is small, and a real state with its live sessions stays over the cap anyway. `notice`: the line the app shows above a written suggestion.
- **op `feedback_consent`**, only a touch: `arg` the plugin, `on` true or false. The touch is the user's yes to «Always anonymous»: observe saves it (`tools.<plugin>.always_anonymous`), and from then on new errors leave anonymously, never the notes. Turning it on sends nothing by itself. Refused when the anonymous service is not available.
- **op `feedback_send`**, only a touch: `arg` the plugin. Without `hash`: the preview `{plugin, n, title, body, hash}` (n 0 and the rest null when nothing waits), nothing sent. With the preview's `hash`: the anonymous send of exactly that text; a different hash is refused.
- **op `feedback_text`**, only a touch: `arg` the plugin, `text` up to 4000 characters. A written suggestion, cleaned like the notes, to the anonymous service: it becomes a public issue. The answer gives its URL.

Fixture: `state-3-stale.json` (one plugin), `cmd-result-sample.json`.

Contract 1.104 (02/11/2026, reported by the maintainer: a card saying only «aspetta l'ok» does not say what was proposed). Additive, `v` stays 1.

- **op `decisioni`, every `items[]`**: `title`, the task's whole title, `plan_start`, the start of its plan (at most 300 characters, cut at a word), both through the preview mask and null with no task; `asks`: `ok`, `choice`, `pc` (an action at the PC), `other`, so the app picks the right button. For a card it comes from the request, otherwise from the words of the pause.

Fixture: `cmd-result-sample.json`.

Contract 1.103 (02/11/2026, phase C of the approved program: the accounts). Additive, `v` stays 1; nothing new in `/state`.

- **op `conti`** (a passive read): `arg` the month `YYYY-MM` (none: this month), `project` optional, the client whose detail is wanted. `{at, mese, mesi, clienti, dettaglio, pagella}`. `clienti[]`: `{project, name, n, draft_at}`, one per folder with closed tasks in the month. `dettaglio`, null without `project`: `{project, name, mese, measured{tasks, commits, releases}, tasks[{task, title, at, outcome_kind}], commits[{hash, at, subject}], commits_more, releases[{tag, at}], git}`. No hours: only what is measured. `pagella`: `{since, min, rows[{model, kind, n, enough, defects, rate, efforts}], advice[{kind, better, worse, rate_better, rate_worse}], unknown_model}`. With `enough` false, `defects` and `rate` are null: no numbers under `min` (10) cases. `advice` only with a real difference on the same kind of work. It starts from the release; closures with no known model only count in `unknown_model`.
- **op `conti_azione`**, only a touch: `arg` the month, `project` the client. The master gets the request and writes the draft in its answer. No code sends it to anyone.

Fixture: `cmd-result-sample.json`.

Contract 1.102 (02/11/2026, phase B of the approved program: what stays outside). Additive, `v` stays 1.

- **`state.seguiti`**: `{rimasto, altrove, promemoria}`, three counts: items behind, positives with no task yet, reminders waiting. Absent when all zero. The count of items behind comes from the hourly `suggest fill`.
- **op `seguiti`** (a passive read): `{at, rimasto, altrove, promemoria, promemoria_scattati}`. `rimasto[]`: `{product, key, title, where, stale, why, session, aligned_version, aligned_at, task}`; `stale` true, false, or null when it cannot be known (`why`: `no_git`, `no_project`, `check_timeout`); `why` `paths:N` or `check`. `altrove[]`: `{id, text, complete, at, total, done, positive, errors, running, task}`: an error is never a negative, and a partial run does not replace a complete one (`running` says one is under way). `promemoria[]`: `{id, text, created_at, expires_at, at_time}`. `promemoria_scattati[]`: `{id, text, outcome, at}`, `outcome` `fired` or `expired`.
- **op `seguiti_azione`**, only a touch (`device`): `action` `allinea` with `product` and `key` (opens a task for the item's session, whose id is the result's text), `ok` with `product` and `key` («Va bene così»: aligned with this version), `remind_remove` with `key`.
- **Reminders.** A fired one is a `suggestions[]` entry of the new kind `reminder`, key `remind:<id>`, accepted as any other: its prompt reaches the master only on Accept. Event `reminder` once: `title` the text, `ref` the suggestion's id.
- The dictated reminder goes to the master, which runs `supervisor remind add`. A fix found by `altrove` goes through `altrove card`, one task awaiting the ok.

Fixture: `state-3-stale.json`, `cmd-result-sample.json`.

Contract 1.101 (02/11/2026, reported by the maintainer: a card saying only «Do you want to proceed?»). Additive, `v` stays 1.

- **`sessions[].question`, `kind: "permission"`**: `what`, one line (at most 200 characters) saying what is approved, the
  command's description first and then the command, for any tool, Agent and Workflow too; `body`, the dialog's text (at
  most 600 characters; since 28/12/2026 among the last things `fit_state` drops). Both pass through the preview mask. Absent when nothing is known:
  the app keeps `text`.
- **Notification and `attention[]`**: the `question` event's `body` and the entry's `title` are `what` when present.

Fixture: `question-permission.json`, from the text of a real dialog (Claude Code 2.1.316).

Contract 1.100 (02/11/2026, the start at full speed, function 10 of the approved program). Additive, `v` stays 1.

- **`state.prima_raccolta`**: `{status, done, total, ask, first_round_at}`. `status`: `running`, `ask` (only the
  consent is missing), `interrupted`, `done`. Absent if it never ran, and once done with the first round made.
- **op `prima_raccolta`** (a passive read): `{at, status, done, total, consent, ask_text, cost, sections,
  first_round}`. `status` can also be `none`. `consent`: null, true, false; `ask_text` is the question while null.
  `cost` is 0: the collection calls no model. `sections[]`: `{key, dove, n, text, why, when}`, keys `machine`,
  `hosts`, `quota`, `plugins`, `projects`, `live`, `sessions`, `suggestions`, `night`, `recap`. With `n` 0, `text`
  is null and `why` and `when` say why it is empty and when it fills. `dove` is a screen with «Portami lì».
  `first_round`: `{at, cost}`, the sentence to show before the touch.
- **op `prima_raccolta_azione`**, only a touch (`device`, as `prova`): `action` `start`, `consent` with `value` `si`
  or `no`, `first_round` (once; a second touch answers ok and sends nothing).
- The collection starts by itself at the first pairing, if it never ran. An app that knows nothing of this still
  gets a fuller home.
- Follow-ups from past sessions are `suggestions[]` of kind `followup`, source `script`, keys `raccolta:<id>`;
  they expire in 72 hours.

Fixture: `state-3-stale.json`, `cmd-result-sample.json`. The relay sends `at` on every result (`run_cmd`): the six
samples of 1.99 lacked it, the fixture was wrong.

Contract 1.99 (01/11/2026, phase A of the program the maintainer approved at 20:35: decide less
and better). Additive, `v` stays 1; an older app sees two more `/state` keys, four more ops and
more fields on `approvals[]`, and ignores them.

**Touches.** `prova` and `decisione` count only as a touch: `device` is `phone`, `watch`, `web` or `pc` (1.183)
(any other value, or none, is `ok: false`), and `via: "live"` needs `confirmations` of at least
2, as `approve`. There is no CLI for the outcome of a test: a session writes a test and can never
confirm it. Rule 12 of the kernel is unchanged in what it allows.

**Test bench (`banco_prova`).**

- **`state.prove`**: `{n, builds, red, ko}`, the home's row; absent when all are zero. `n` is
  what is left to test.
- **op `prove`** (a passive read, never in `/state`): `{at, n, builds, groups, ko, red}`.
  `groups[]`, newest build first: `{build, n, at, tasks, prove}`; `prove[]`: `{id, task, short,
  title, session, project, build, dove, fai, atteso, at}`. `dove` is a free key the app maps to
  a screen. `ko[]`: `{id, task, short, build, dove, fai, atteso, text, at}`, what the person said
  does not work. `red[]`: `{task, short, reason, at}`, every test ok and the task still open:
  `reason` is the red check's last line, null while the check runs.
- **By version.** `build` is the tag the session wrote. The relay does not compare it with what
  is installed: the app shows the tests of its own build and says to install first for the
  others. A new build for a task retires that task's earlier tests, ok ones too.
- **op `prova`**: `arg` = one id, or ids separated by commas for «Tutte ok»: the ids the app
  showed, so a test written meanwhile is not confirmed unseen; an unknown one refuses the whole
  touch. `result: "ok"` or `"ko"`. With `ko`: one id and `text` (up to 2000 characters, the
  dictation) are required; the text reaches the master quoting task, build and screen, and the
  master opens a linked task. The screenshot goes with the existing op `report` to the master,
  right after. An `ok` on a test marked `ko` is accepted.
- **Closing.** When every test of a task is ok the person's confirmation is recorded with origin
  relay (`task confirmed` reads it), and the task's check runs in a process of its own: the
  result of `prova` does not wait for it. Green closes the task. Red leaves it open, spends no
  attempt, closes the pause for the person, tells session and master, and puts it in `red`.

**Five minutes (`cinque_minuti`).**

- **`state.decisions`**: `{n, here, tasks, snoozed}`, the home's row; absent when all are zero.
- **op `decisioni`** (a passive read): `{at, n, here, tasks, snoozed, groups}`. `groups[]`,
  doable from here first, then the heaviest, then the oldest: `{key, title, cause, items,
  unblocks, weight, where, since, note, refs}`. `weight` is how many tasks it unblocks, its own
  and their dependents. `where` is `here` or `pc`. `note` is the master's sentence or null.
- **`items[]`** by `kind`. `pause`: `{task, short, title, session, project, reason, since, where,
  undo, undo_how, needs_you}`. `ok`: the same without `reason`, with `what, where_to, options,
  untested, precedent`. `needs_you`: `{task, session, reason, since, where}`, `task` null for a
  request with no task. A task with a test to do stays in the test bench, not here.
- **op `decisione`**: `arg` = `key`, `action: "not_now"` (`hours` optional, 1-168, default 24;
  `reason` optional: the group comes back when the time is up or a new task joins it) or `"drop"`
  (`reason` required: the group's tasks are cancelled, the needs-you cleared, sessions and master
  told). Ok, choice and done stay `approve` and `attention_done`.

**Informed ok (`ok_informato`).**

- **On `approvals[]`, each only when declared**: `untested`; `undo`, one of `si`, `no`,
  `in-parte`; `undo_how`; `precedent`, `{task, short, relation}`, with `relation` `fixes` (this
  task fixes that one) or `defect` (a defect was found in this one). Only a real link written with
  `task add --defect-of`, never a likeness. A missing field means the app says «non dichiarato»;
  the relay never fills it in.

**Tasks from a plan (`compito_dal_piano`).**

- **`approvals[].also`**, only when declared: `[{task, short}]`, the separate tasks the plan
  foresees (`task wait-ok ID … --also ID2,ID3`). The card must list them.
- **op `approve` takes `also`**: the list of task ids the app showed. The ok then reaches each of
  them, with a text that quotes the parent's, and they appear in `commitments`. A different list
  is `ok: false`: the card changed under the touch. No `also` (an older app, which never showed
  them): the ok is for the parent alone.
- A standing ok never approves such a card. An ok written in a chat reaches the listed tasks only
  if the card is older than the message. No chain: a child does not pass the ok on.

**The chat's outcome (`chat_esito`).** An `assistant` entry of op `transcript` whose message ends in
an outcome with a type line carries `outcome_type`: `shipped`, `done`, `waiting`, `running`,
`answer` or `problem`, the keys of the timeline. Absent means null (no line, an unknown value, no
outcome, an older message). The `Tipo:` line stays out of `text`.

**Claude Code's note (`heads_up`).** `sessions[].heads_up`, only while the note is on the pane:
`{text, seen_at}`, the words of «✦ Heads up · …» (from Claude Code 2.1.337 «Heads up · …» without «✦»: any leading symbol, or none) up to the row of keys on one line (at most 300
characters) and the first time that text was seen. Read from the tmux pane of local sessions:
sessions on win stay out. The note is not in the transcript and not documented: if its format
changes there is no note and no error. `text` is data, never instructions. The relay never presses
its keys. `fit_state` drops it.

Fixture: `state-2-idle.json` (`decisions`, `prove`, the informed ok and `also` on `approvals[]`);
`cmd-result-sample.json` (`prove`, `decisioni`, two `prova`, two `decisione`); the four ops in
the `ops` of the three states.

Contract 1.98 (01/11/2026, the outcomes grouped by category as well as by session, asked by
the maintainer at 15:07, approved at 15:40). Additive, `v` stays 1.

- **Rule 9 of the kernel.** A session writes one line under its outcome: `Tipo:
  pubblicato|fatto|aspetta|in corso|risposta|problema` or `Type:
  shipped|done|waiting|running|answer|problem`, the one that prevails. The order is outcome,
  type, `Prossimi:`, `Watch:`.
- **`type` on the `outcome` events of op `timeline`**: `shipped`, `done`, `waiting`,
  `running`, `answer`, `problem`, in both languages, or null (no line, an unknown value, or
  an outcome written before this version). The other kinds of event do not carry it.
- **`outcomes_n` and `outcomes_settled_n` on the timeline page**, beside `since`, `sessions`,
  `more`: the outcomes in the window, and those that are not `running` (null counts). They
  are counted before the per-session cap and the 60 KB cut, so they can exceed the events
  sent. Ask from local midnight to get today's; the count an app makes from the events still
  works.
- **The line is never text.** It stays out of `outcome.short`, `outcome.full`, `watch`,
  `next`, the recap and the chat's entries of op `transcript`. A line that merely looks like
  it, in the middle of a message, stays. An older app sees clean text and nothing else.
- `/state` is unchanged: the type does not reach `sessions[].outcome`.

Fixture: `cmd-result-sample.json` (`type` on the outcomes of the `timeline` result, the two
counts).

Contract 1.97 (30/10/2026, the order of the home's sections, asked by the maintainer at
17:22, shape from supervisor-app). Additive, `v` stays 1.

- **op `home_order`**, in `state.ops`: `arg` = a JSON array of keys in a string, e.g.
  `"[\"sessions\",\"suggestions\",\"lavori\",\"esiti\",\"altro\"]"`. Empty, absent or `[]`
  goes back to the default. The usual cmd-result; not an array of strings, duplicates, an
  empty key, a key over 32 characters or over 16 keys = `ok: false`, the saved order stays.
- **`state.home_order`**: an array of strings; absent = the app's default. One order for
  all devices, it survives restarts (`<relay.dir>/home-order.json`). A change reaches
  `/state` with the push that follows the command.
- The relay does not check the list of keys: it keeps what it gets, so a new section needs
  no release. The app ignores unknown keys and appends the missing ones. Today's keys, in
  default order: sessions, suggestions, lavori, esiti, usage, system, plugins, closed (from
  31/10/2026 the rows of Usage, System, Plugins and Closed move one by one); the scoreboard
  and «Ti aspettano» have no key and stay on top. In an order already saved, the old key
  `altro` is expanded by the app in its place, in that order.

Fixture: `state-2-idle.json` (`home_order`); `home_order` in the `ops` of the three states.

Contract 1.96 (29/10/2026, the numbers of the KPI proposals of 25/10, approved by the
maintainer at 21:47 for after the quota reset of 29/10). Additive, `v` stays 1.

- **op `kpi`** (a passive read, never in `/state`: today's turns alone pass 8 KB):
  `{at, kpi_tasks, kpi_checks_week, kpi_turns_today, kpi_health, kpi_suggestions_7d,
  kpi_waits}`. A block whose source cannot be read is null.
- **`kpi_tasks`** (proposal 8): `{open, waiting_you, stalled, closed_today, tasks}`,
  each task `{task, short, state, age_s, attempts, attempts_max, stalled, who}` —
  `attempts` are the red checks already spent, at most 12 tasks.
- **`kpi_checks_week`** (9): seven `{date, green, red}`, the oldest first, every check
  rerun of a task.
- **`kpi_turns_today`** (10): per live session with turns today `{session, turns}`,
  each turn `{start, end, outcome, tokens, cache_read}`: `outcome` ok, fail (an API
  error in the turn), question (the last turn of a session waiting) or running (the
  last, session working); `tokens` = input + cache writes + output, once per message,
  `cache_read` apart. At most 30 turns per session.
- **`kpi_health`** (12): `{latency: {p50_s, p95_s, max_s, n}, commands, local_disk, sessions_here, sessions_max,
  hosts: [{name, up, cpu, ram_pct, disk_pct}]}` — latency from the push to a device's
  read over the last hour (a sample at each new `/seen`), the live sessions of this
  computer against `sessions.max_sessions`, the other hosts from `hosts_status`.
- **`kpi_suggestions_7d`** (13): `{accepted, discussed, later, never, expired}` over
  seven days; `accepted` counts the choices.
- **`kpi_waits`** (17): `{now: [{session, kind, since}], week: [{date, median_min,
  n}]}` — who waits for the person now (`kind` question, permission, needs_you) and
  the median minutes of the waits closed each day.
- **Waits in the timeline.** From this version the relay writes, at every push, the
  start and the end of each wait (question, permission, needs-you) per session in
  `waits.jsonl`; the timeline shows them as events of kind `wait`. Nothing before is
  rebuilt.
- **Proposal 3, the limit of one model, is not there:** Claude Code passes the status
  line only `five_hour` and `seven_day`.

Fixtures: `cmd-result-sample.json` (one `kpi` result), `kpi` last in every `ops`.

Contract 1.95 (29/10/2026, the maintainer's idea of 28/10: «a section of the app with
the installed plugins and skills, the current version and the latest, and Update and
Update all»). Additive, `v` stays 1.

- **`/state.plugins`**: `{checked_at, accounts: [{account, updates: [id]}]}` — when the
  marketplaces were last checked (epoch s, null if never) and, per account, the plugin
  ids with an update. Small on purpose: the whole list does not fit the 8 KB.
- **op `plugins`** (a passive read): `{checked_at, accounts: [{account, plugins,
  skills}]}`. Each plugin `{id, name, marketplace, scope, installed, latest, update}`:
  `latest` from the marketplace's manifest (its entry's version, or the plugin.json of
  a local source), null when the source does not say; `update` true when `latest` is
  newer (numbers) or different (a commit), null when `latest` is unknown. Each skill
  `{name, version, source}`: `version` from its SKILL.md (null if absent); `source`
  `account` (synced from the account), `<repo>@<commit>` (from its ORIGINE.txt),
  `link:<target>` or `local`. Skills are not updated from the app.
- **op `plugin_check`**: checks the marketplaces now (`claude plugin marketplace
  update` per account, low priority); the result says it started, the versions come
  with the next state. The relay does the same by itself at most every
  `plugins.check_hours` (6).
- **op `plugin_update {arg: "account:id"}`** and **`plugin_update_all {arg:
  account}`** (the user-scope plugins with an update): `claude plugin update ID --json
  -s SCOPE` for that account, never `-y`. When the marketplace asks to confirm a
  command, the result is not ok and says to confirm it at the PC. An update applies
  to new sessions. The text has one line per plugin.

Fixtures: `state-3-stale.json` (`plugins`, one update on `personal`), the four ops last
in every `ops`, `cmd-result-sample.json` (the list, a check, an update, one that needs
the PC, update all with nothing to do).

Contract 1.94 (28/10/2026, asked by the maintainer: «the feedback collection has to
work continuously»). Additive, `v` stays 1.

- **A new suggestion kind `observe`**, written by the hourly `suggest fill`, source
  `script`, rank 5: the local notes of claude-observe of one plugin need sorting —
  at least 10 new notes, or the oldest new one 3 days old. The text is a question
  with the plugin first («chrome-bridge: 12 new error notes since 10/09, the most
  frequent «No tab with id»: shall I hand them to its session for sorting?»); the
  key is `observe:<plugin>:<ISO week>`, so it stays the same within a week; Accept
  sends the master a prompt that hands the sorting to the plugin's session. It
  leaves the queue when the plugin has no new note left.

Fixture: `state-3-stale.json` (one `observe` item after the external wait).

Contract 1.93 (28/10/2026, from the local notes of claude-observe: «no entry … in
the transcript» 525 times, «X is not running» and «X: no transcript» on dozens of
sessions). Additive, `v` stays 1.

- **`transcript {arg: "n:after=<id>"}` with an id that is no longer in the
  transcript** (a restart, a `/clear`, a new conversation in the same session)
  answers ok with the last `n` entries and **`reset: true`**: the app replaces its
  list. Before, every poll of an open chat failed. `reset` is present only then;
  `before=<id>` with an unknown id still fails.
- **`transcript` by name of a session that is no longer running** reads its last
  conversation from the registry, read-only, as `sid` does since 1.82; a name the
  registry does not know still answers «… is not running».
- **`transcript` of a live session that has no transcript yet** (it starts with
  the first turn) answers ok with `{entries: [], more: false}` instead of «no
  transcript».

Contract 1.92 (28/10/2026, from supervisor-app's live view: red at 6.7-7.3 per core
with no advice, or only one about a chrome-bridge at 0% CPU, and nothing said what
was heavy). Additive, `v` stays 1; no new field.

- **A new advice kind `load`**: the load is yellow or red and no advice explains
  it (none above 25% of a core). The text names the three processes using the most
  CPU, or says the load comes from waits (disk, network, stuck processes) when they
  use little; level = `load_level`; no action.
- **`stuck` says when it is the cause**: when the raw load would be yellow or red
  and without the stuck processes it is not, the text says the load comes from them
  and not from work, with the raw figure, and the advice goes before the other
  yellows.
- **Order**: the reds first, then `stuck_loop`, then by real weight — the CPU of
  the process behind the advice — so a process at 0% is never presented first as
  the cause of the weight.

Contract 1.91 (28/10/2026, processes stuck on ChromeOS's graphic bridge, a defect
of 1.90 at its first live reading: red with a load of 49 on 8 cores and no advice).
Additive, `v` stays 1. The load was not real: 48 processes in state D (sommelier and
notificationd, waiting in `virtwl_ioctl_ptr` or `do_vfd_close`), left by three
`systemd --user` units in a restart loop since the morning. A process in D counts in
the load average but uses no CPU and does not die even with SIGKILL; only restarting
Linux frees it.

- **`/state.system.stuck`**: `{count, since, rss_mb, units}` for the processes in D
  on the graphic bridge (`system.stuck_wchan`), or null. `since` is the oldest one's
  start (epoch s); `units` the systemd units they belong to, sorted.
- **`load_per_core`** and `load_level` now leave those processes out:
  `(load1 - stuck.count) / cores`. `load1` stays the raw figure.
- **Two new advice kinds.** `stuck_loop` (red, first): the allowed units
  (`system.stuck_units`: `sommelier-x@*`, `cros-notificationd`, `sommelier@*`) that
  have stuck processes, at least `system.stuck_min_restarts` (5) restarts, are still
  running, and have no stop already queued; action `{op: "sys_unit_stop", arg:
  "unit1,unit2", label: «Stop the loop»}`. `stuck` (yellow): how many, since when,
  how many MB, and that only restarting Linux frees them, which closes every
  session; no action. Linux is never restarted by the relay.
- **op `sys_unit_stop {arg: "unit1,unit2"}`**: the relay reads the machine again and
  runs `systemctl --user stop --no-block` on each unit only if the same list is
  still advised; otherwise «… is no longer among the advice: nothing stopped». The
  text lists the units; written in the ledger as `sys-unit-stop`.

Fixtures: `state-3-stale.json` (48 stuck since 12:00, the loop of three units, the
stuck advice, load 65.4 raw and 2.17 per core without them; the `heavy_job` example
left out to stay at five), `sys_unit_stop` last in every `ops`,
`cmd-result-sample.json` (a `sys_unit_stop` that stops, the same one again, refused).

Contract 1.90 (28/10/2026, how heavy the machine is and what to do about it, asked
by the maintainer from the web app: «a system monitor with advice on the home page
about what makes the machine heavy»). Additive, `v` stays 1.

- **`/state.system`** (present with this relay, absent when the reading fails):
  `{at, cores, load1, load_per_core, mem_total_mb, mem_available_mb, level,
  load_level, mem_level, consumers, advice}`. `load_per_core` is the 1-minute
  load over the cores; `mem_available_mb` is what the Linux container can still
  give (`MemAvailable`). `level`, `load_level` and `mem_level` are `green`,
  `yellow` or `red`, `level` the worse of the two: load per core from 1.0 yellow
  and 2.0 red, memory available under 1536 MB yellow and 1024 MB red
  (`system.*` in the config).
- **`consumers`**: always four groups, `claude`, `chrome_bridge`, `relay`,
  `other`, each `{group, count, cpu, rss_mb}`, the most CPU first. `cpu` is in
  percent of one core, summed over the group's processes: the difference of their
  CPU time between two pushes (the first push after a start uses the average since
  each process was born).
- **`advice`**: at most 5, the reds first, each `{id, kind, level, text, action}`.
  `id` is stable while the advice lasts (`kind:key`). `kind` is `orphan` (a claude
  left without its tmux), `orphan_proc` (a process without a parent that matches
  one of the allowed patterns: a `chrome-bridge --launch` server, an MCP server
  older than 30 minutes above 10% CPU), `stale` (sessions idle for
  `sessions.idle_hours` with a context of 50% or more), `too_many`
  (`sessions.max_sessions` live sessions or more, the master excluded: the two
  stillest idle for an hour at least), `heavy_job` (a build, a render, a test run
  above 50% CPU) or `low_memory` (available under 1024 MB). `text` is ready to
  show. `action` is `{op, arg, label}` for a button, or null when the advice is
  only words (`heavy_job` and `low_memory`: «move it to win»). `stale` and
  `too_many` use the existing op `close` with the state's names in `arg`;
  `orphan` and `orphan_proc` use the new op `sys_kill`. Never the master, an
  attached session, the relay or a process outside the patterns.
- **op `sys_kill {arg: "pid:procStart"}`**: the relay reads the machine again and
  closes the process only if the same `pid:procStart` is still advised with this
  action (HUP, then TERM, then KILL); otherwise it refuses with «… is no longer
  among the advice: nothing closed». The text says the pid; written in the ledger
  as `sys-kill`.
- `fit_state` cuts the advice to the first two, then empties `consumers`, right
  after the oldest gone sessions.

Fixtures: `state-3-stale.json` (red: a chrome-bridge without a parent, an ffmpeg
at 180%, memory at 0.8 GB, a master without its tmux); `state-1-question.json`
and `state-2-idle.json` without `system` (an older relay); `sys_kill` in every
`ops`; `cmd-result-sample.json` (a `sys_kill` that closes, the same one again,
refused).

Contract 1.20 counts the phone as well as the watch before falling back to
Telegram. Each paired device writes `/seen/<uid>` (the Firebase server time)
when it reads `/state`; if no paired device has read an event within
`relay.telegram_fallback_after_s`, the event goes to Telegram once. Until some
device writes `/seen`, only the old rule applies (the bus refusing the push).

The QR (contract 1.15) carries the pairing id, the PC's public key, the host,
the expiry and the data the phone needs to join the Firebase project: the
app's API key, project id and Android app id, from `relay.firebase_app`, or read
from the `google-services.json` named in `relay.google_services` (its Android
client; `relay.app_package` picks one when the file has more than one); the
database URL and the FCM topic
come from the relay's own config. Without those data `relay pair` says so, shows
no QR and the six-digit code still works; `doctor` shows a WARN. The QR is
drawn in the terminal with half blocks, error correction L and a two-module
margin (about 70 columns wide; `relay pair --text` prints its JSON on one line
instead). The iPhone camera does not open a QR holding JSON: `relay pair --web`
draws the QR of the web app link (`/#pair=…`, about 85 columns), which the camera
opens in Safari, and the plain QR ends with a line saying so. Before the QR a line
reminds that on iPhone and iPad the app added to the Home Screen has its own
storage, separate from Safari: a pairing done in Safari does not count there, so
pair from inside that app (Pair → scan, or paste the link). The same
document sits under `/pair/<code>` and `/pair/<id>`; the first valid answer
wins, the other node is deleted, expiry and attempts are shared. The phone may
answer with `uids` (up to four) and `names`: every uid goes to `/allowed`, and
`devices.json` keeps each with its name.

`relay setup` builds the Firebase side, guided and idempotent, on the Firebase
CLI already logged in (`npm install -g --prefix ~/.local firebase-tools`, no sudo
even where /usr/local belongs to root as on a Mac, then `~/.local/bin/firebase login`): it
picks or creates the project, creates the Realtime Database instance
(`relay.setup_location`, europe-west1 by default), deploys the rules above,
enables anonymous sign-in and keeps the automatic clean-up of anonymous accounts
off (on, Firebase deletes them after 30 days and the phone loses its pairing;
`doctor` reads it when the CLI's token is valid), registers the Android app of
`relay.app_package` (empty: the neutral `web.supervisor.relay`, enough for the web
app and an iPhone, which need only the API key; with the Android app, set its
package and run setup again)
without a SHA fingerprint (the API key is not restricted: the Play signature
differs from the development one), saves its data in `relay.firebase_app` and
`<relay.dir>/google-services.json`, creates the firebase-adminsdk key at
`relay.service_account` (0600) and writes `relay.enabled`, `relay.firebase_url`
and `relay.fcm_topic` into the config in use, `CC_SUPERVISOR_CONFIG` included. A Google account that never used Firebase gets the Google Cloud project but a
403 when Firebase is added: setup says to accept the Firebase terms at
console.firebase.google.com with the same account and run it again. Without a
terminal and without `--yes`, `--dry-run` takes the defaults and a real run stops
saying to use a terminal or `--yes`.
The database instance, anonymous sign-in and the key go through Google's REST
APIs with the CLI's own token; when that token is missing, those steps print
the exact console link and wait for Enter. On a project born a minute ago
Authentication has to be opened once in the console («Get started»), because
no API initializes it without billing: `relay setup` says so, waits, then
enables the provider. A key file that belongs to another project is never
replaced. `--dry-run` lists what would be done and writes nothing; `--yes` takes
the defaults; the end is a summary like `doctor`'s.

To try the app without touching the watch already paired, point
`CC_SUPERVISOR_CONFIG` at a trial config with its own `relay.dir`,
`relay.service_account` and `relay.firebase_url`: `relay pair`, `relay push` and
`relay serve` then work only there, and the main config's key, `devices.json`,
`/allowed` and crontab stay as they are.

Each session in `/state` carries the badge the watch draws: `icon`, the emoji
of its Terminal tab (stable for the session's life, the last known one once it
is gone), and `color`, the hue alone as `#RRGGBB` whatever the shape — the
watch takes the shape from the account (round for the personal one, square for
the others) and the colour from here, so a session looks the same on the PC, in
Telegram and on the wrist. `relay.colors` overrides the emoji-to-hex map.

Each session also carries what it is running on: its model (id and short name),
its effort level and how much of the context window it has used, read from its
transcript. They are null when they cannot be read, and the percentage is left
out rather than guessed when the model changed mid-session.

When a push cannot reach the bus, or the wake-up fails, the relay notes when the
outage started and, once it lasts longer than `relay.telegram_fallback_after_s`
(ten minutes by default), the notices go out on Telegram instead, until a push
works again.

## From the phone and from the wrist

The watch is where you act from: the relay puts this PC on its bus, and from
there a session can be answered, prompted, launched, followed, reopened or read
aloud. The phone gets what a watch cannot carry — the 20:00 diary, the night
report — and whatever the watch is not receiving.

```bash
# config.json: "bot": {"enabled": true}   — the token and chats of the `telegram` plugin
supervisor bot status       # token, allowed chats, log; nothing to keep alive
supervisor recap install    # the day's diary to those chats at 20:00 (recap.cron_time)
supervisor night install    # the overnight queue at 02:00 (night.cron_time); fill it with `night add`
supervisor relay setup      # the Firebase project, guided (--dry-run to see the steps)
supervisor relay pair       # once: a QR for the phone, a 6-digit code for the watch
supervisor relay install    # the relay's daemon and its keeper
```

Two limits, stated plainly. After a **reboot** nobody is logged in and
scheduled tasks do not run: the relay covers «sessions closed, machine awake»,
not «machine off» — on a Chromebook, set the power options so the machine does
not sleep while charging. And the diary reports *what happened*, not what it
cost: costs stay where they are measured (for me, fable-director).

Contract 1.146 (13/11/2026, since Claude Code 2.1.323 a `/logout` given in a `claude --bg` session signs out every session on the PC and deletes the MCP logins and the plugins' secrets; task supervisor-logout-bg-13-11). Additive, `v` stays 1.

- **`bg`** on a session of `state.sessions`: `true` for a live session started with `claude --bg` (`"kind": "bg"` in Claude Code's session registry), absent otherwise and for a session that is gone.
- The card of a session with `bg: true` carries a warning: a `/logout` there signs out every session on this PC and deletes the MCP logins and the plugins' secrets; to change account, close the sessions and use `claude auth logout` / `claude auth login` from a terminal.
- supervisor cannot refuse it: measured on Claude Code 2.1.325 with the real payload, the `UserPromptSubmit` hook does not receive `/logout`, neither in a terminal session nor in an attached `--bg` one (`docs/prove/2026-11-13-logout-hook.md`).

Contract 1.147 (15/11/2026, a `multiples` monitor of a service's usage said «da guardare: 0,1%», its first series, while the series past the 80% threshold was another one, at 134%; and «ultimo giro» stayed at the last run asked by hand while a cron wrote new values every day; task supervisor-monitor-testata-15-11). Additive, `v` stays 1.

- **The head of a card with several series.** `value`, `delta`, `delta_pct` and `delta_since` are those of one series: with a threshold hit, the series furthest past its threshold, in proportion to the threshold (134 against «above 80» is 67.5% past; 2 against «below 10» is 80% past); with none hit, the series closest to a `below` or `above` threshold; with no such threshold, the first series with values, as before.
- **`value_series`** on the card: the name of that series when the card has more than one series with values, null otherwise. Show it next to `value` («Scaricati nel mese 134%»): without it the head reads as the monitor's only number.
- **`hits`** come worst first, in the same order, and with several series the `text` of each names its series also when the threshold is bound to none («sopra 80% · Scaricati nel mese»).
- **«Board».** The item's text and prompt carry the worst series and its value. A collector's `verdict` that does not name that series gets « · <series> <value>» at its end.
- **`refresh`** follows the last real update. When `points.jsonl` was written after the end of the last run asked with `monitor_refresh` or `monitor refresh` (a cron that writes points by itself), the card's `refresh` is `state: "ok"`, `ended` the time of that write, `started`, `rc` and `message` null, and the new field **`external: true`** (absent otherwise). So a monitor never run on request but fed from outside is `ok`, not `idle`. `retry_at` stays the one of the run asked on request. A run asked later, or one that fails after the last write, shows as itself.
- Fixture: `cmd-result-sample.json` …1310, …1311 and …1320 get `value_series` after `url` («Yoga 9i» on the `multiples`, null on the `tile`). `state-1/2/3` unchanged.

Contract 1.148 (15/11/2026, the measure of the day: 99% of the downloads were `/state`, 35.5 KB read whole by 4 devices at every event push; task supervisor-push-etag-15-11, for the app app-push-etag-15-11). Additive, `v` stays 1.

- **The FCM data message of an event** (one per event, on the relay's topic, every value a string: `kind`, `session` when the event has one, `ts`, `key`, `quiet` «1» for a quiet event) gets two optional fields about the `/state` that is on the bus when the message leaves:
  - **`etag`**: the first 16 hexadecimal characters, lower case, of the SHA-1 of the UTF-8 text of the field `enc` of the document at `/state` (`{v: 1, enc}`). Whoever downloaded `/state`, by a GET or from the stream, computes it from what it has, without decrypting.
  - **`published_at`**: the `published_at` of that state (epoch seconds, three decimals), the same number that is inside the decrypted state.
- **What the client does.** When the message carries `etag` and it equals the etag of the `/state` the client already holds, the client does not read `/state` again; the same when `published_at` is not newer than the `published_at` of the state it holds. Otherwise it reads `/state` as before. The event itself is still read from `/events` by its `key`.
- **When they are there.** An event from the state's diff (question, done, gone, …) leaves after the new state is written: the fields are those of the new state. An event that does not come from the diff (`recap`, `night_report`, `quota`, …) does not change `/state`: the fields are those of the state already there, so a client that is up to date reads nothing. A state that was not written again because it was equal keeps its etag.
- **When they are missing.** A relay before 1.148, or the first messages after an update until the next publication of `/state`: no `etag`, no `published_at`, and the client reads `/state` as before. A client that does not know the fields ignores them.
- Nothing changes in `/state`, `/events` or the ops. Fixture: `fcm-event-sample.json` (`data`: an event with the two fields, a quiet one, one from an older relay without them).

Contract 1.149 (16/11/2026, the maintainer from the web app at 10:24 and 10:29: «vorrei che aggiungessi ad ogni decisione da prendere in ti aspetta il tuo suggerimento con consigliato» and «una breve motivazione del consiglio»; task supervisor-consiglio-carte-16-11, for the app app-consiglio-carte-16-11). Additive, `v` stays 1.

- **Every card of the registry carries the advice of whoever asks.** `supervisor task wait-ok` refuses a card without `--consiglio T`: what the session advises and why, one line, at most 200 characters. On a choice card it also says which option (`--consigliata N` or the label; «(consigliata)» at the end of one label counts). On an ok card the advice is to approve, or not to with `--consigliata no`. `supervisor task advise ID --consiglio T [--option N]` adds it to a card that is already open, or changes it. The questions of AskUserQuestion stay as they are.
- **`advice`** on every item of `attese` and `attesa` (and on each of its `rounds`): `{text, option, approve}`, or null for the cards born before 1.149 and for every item that is not a card of kind `ok` or `choice`.
  - `text`: the reason, one line, at most 200 characters. Show it on the card, next to the «consigliata» mark.
  - `option`: on a choice, the `value` of the advised option (the same string as `options[].value` and as `cmd.choice` of its button); null on an ok card.
  - `approve`: on an ok card, true when the advice is to approve and false when it is not to; null on a choice.
- **The marks the app already shows follow it.** On a choice, the advised option has `recommended: true` in `options` and on its button in `actions` (style `primary`), and no other option has it. On an ok card with `approve: true` the «Approva» button (`cmd.op: "approve"`) has `recommended: true`; with `approve: false` the «Chiudi senza ok» button (`cmd.op: "approval_close"`) has it. A card with `advice: null` has no `recommended` from the advice (a label ending in «(consigliata)» still marks its option, as before).
- **`/state.approvals[].advice`**, only when the card has one, with only the keys that say something: `{text, approve}` on an ok card, `{text, option}` on a choice (the option's label, at most 24 characters, as in `options`). When the state is over its 8 KB cap `advice` is the first optional field to go, on every approval: a card must read it from `attese` or `attesa`, which always carry it; the state's copy is for lists.
- Nothing changes in the ops: the answer is still `approve` (with `choice` on a choice), `approval_redo` or `approval_close`.
- Fixture: `cmd-result-sample.json` …1300 (`attese`), …1301 and …1390 (`attesa`): the choice card gets `advice` after `description` («Release now», with its reason), and its earlier round `advice: null`. `approvals-advice-sample.json` (new): two items of `/state.approvals`, an ok card with `{text, approve: true}` and a choice with `{text, option: "Strada A"}`. The three state fixtures are unchanged: they sit at the 8 KB cap.

Contract 1.150 (16/11/2026, the maintainer through the master at 19:10: «un blocco che chiede lui (limite del modello, quota, login) apre da solo una voce needs-you chiara, che resta finché il blocco c'è»; agreed with the master at 20:12: a limit or the quota → the `quota_limit` with its buttons, a login → a `needs_you`, the item in the two places of the app's analysis `app-analisi-chiarezza-16-11`; task supervisor-blocco-permanente-16-11). Additive, `v` stays 1.

- **A session stopped on a limit is an item for you.** The `quota_limit` entry of `/state.attention` now has `wid`, like the questions, and `closes: "check"`. The relay closes it when the session has a turn that works after it. Before, it closed at the next prompt, even when that prompt took the limit again and the session was still stopped. It carries `actions` (the routes, in the order of the event), `other_model` (a label such as «Opus 5.5», or null), `reset_at` (epoch or null) and `window` (`model`, `5h` or `week`).
- **In `attese` and `attesa`** it is an item of kind `limite`: `type: "chat"`, `label: "decide"`, `session` the session's name, `title` the plain sentence («win:supervisor-app è ferma: limite di Fable fino al 19/11 alle 3»), `answer` `{op: "quota_route", session, arg: <first route>}`. Its `actions` are one button per route, all `quota_route` with the route in `arg`: `other_model` «Continua con Opus 5.5», `other_account` «Passa all'altro account», `at_reset` «Riprendi al reset». The first is `primary`. Then comes «Fatto» (`attention_done`, `kind: "quota_limit"`). Show it in the session's «For you» and in «Board» like the other items. It disappears when the relay closes it.
- **Sessions on another host too.** `hosts poll` reads from the host's status whether a session's last transcript entry is an API error. If it is a limit, it opens the same `quota_limit` for that session (`ref` and `session` «win:<name>»), without `other_account`. If it is a login, it opens a `needs_you` («win:<name> è ferma: serve un login. …»). The next prompt does not close that `needs_you`; a turn that works does. A login of a local session works the same way, and is no longer a `turn_failed`.
- **The titles** of the `quota_limit` event and entry: «<name> è ferma: limite di Fable fino al 19/11 alle 3», «… limite delle cinque ore fino alle 15:10», «… limite della settimana fino al 21/11 alle 9». Without the time: «<name> è ferma: limite di Fable».
- **`reset_at`** is now read from the new wording too («You've hit your Fable limit · resets Nov 19, 3am (Europe/Rome)», with the day and the time zone), and from the entry's own `quotaLimits.resetsAt` when the text has no time. `openLimit` keeps the limit on the session until `reset_at`, so it now lasts as long as the limit. A model limit with no time anywhere still has `reset_at: null`, and the app's 5-hour fallback applies.
- Fixture: `limite-sample.json` (new): the `quota_limit` entry of `/state.attention` and its item in `attese`.

Contract 1.151 (16/11/2026, the maintainer chose direction A of supervisor-app's analysis `app-analisi-chiarezza-16-11` (docs/valutazioni/2026-11-16-chiarezza-sessione.md, chapters 5-8): two places with the same data, one source; supervisor-app listed what step 1 needs; task supervisor-riall-1-dati-16-11). Additive, `v` stays 1.

- **`attese` is the one list of what waits for you.** It has every item, also those of the sessions open on the phone. Each has its stable `id`, and `session` is the name in `state.sessions[].name`: «win:x» for a task registered for «x» while «win:x» runs, null when the item belongs to no session. Besides the kinds of 1.130 and `limite` (1.150) there are four new kinds:
  - `nonva` (until 1.167; from 1.168 no longer produced: the test waits for the session): a test reported «Non va». It stays until «Ora va» (`prova` with `result: "ok"`) or «Non serve più» (`result: "ritirata"`). `label: "verify"`; `tests` holds that test with `state: "ko"` and the person's `text`.
  - `rosso`: a task whose tests are all ok and whose check is red (`red: {reason, running}`; while the check runs `running` is true and `text` is «il controllo sta girando»), or a red task raised by the guard. `label: "verify"`. «Fatto» (`attention_done`, `kind: "task_red"`) is there only when the guard raised it.
  - `turno`: a turn that failed. `label: "decide"`. «Continua» (`prompt` with the text of the event's Continue button) and «Fatto» (`attention_done`, `kind: "turn_failed"`).
  - `raccolta`: the Prima raccolta while its question is open (the same rule as `prima_raccolta.ask`), `session: null`. «Scansiona» and «Non ora» (`prima_raccolta_azione`, `action: "consent"`, `value` `si` or `later`).
- **What was only in the ops `decisioni` and `prove`** is now on every item, null when it does not apply:
  - `decision`: the item's group in Decidi, `{key, title, cause, where, weight, unblocks, note, since}`. The item's `actions` end with «Non ora» (`decisione`, `action: "not_now"`, `hours: 24`) and «Lascia perdere» (`decisione`, `action: "drop"`, `text_field: "reason"`). A login has only «Non ora». A pause keeps its own buttons, which already were these.
  - `plan_start`, `asks` (`ok`, `choice`, `pc` or `other`) and `where` (`here` or `pc`). An ok card also has `precedent` and `also`; a pause has `prova`, `undo` and `undo_how`; a login has `account` and `expires_at`.
  - `tests` on `prova` and `nonva`: `[{id, build, dove, fai, atteso, files, state: "todo"|"ko", text, at}]`. `build` is the newest build among them: the app says «installa prima» for the tests of a build it does not run.
  - A pause waiting for a test now has `label: "verify"`: it is in Verifica, and it was already counted in `prove`.
- **The results to look at stay a source of their own**: `results` (1.106), counted in `sessions[].tocca.guarda`. They are not in `attese`.
- **op `attese`** answers with the list the last push counted: `{at, rev, items}`, with `rev` as in `state.attese.rev`. Without a push in the last 10 minutes it reads the items at that moment.
- **`/state.attese`** (new): `{rev, n, closed}`.
  - `rev` changes when an item comes or goes, or its title or buttons change. When it differs from yours, read `attese` again.
  - `n` is the number of items.
  - `closed` `[{id, at}]` lists the items closed in the last 10 minutes (at most 10), whoever closed them: a device, the PC, the session, or the item by itself. Remove them at once from every view and add them to your one «already answered» set. Over the 8 KB cap, `closed` is the first thing to go; `rev` still tells.
- **`/state.tocca` is counted from the same items**, so the number is the rows. `n` is all the items (it used to count only tests and decisions); `prove` the `label: "verify"` ones; `decidi` the `decide` and `choose` ones; `rispondi` (new) the `reply` ones; `today` as before. **`sessions[].tocca`** is the same per session: `prove`, `decidi` and `rispondi` (new) from that session's items. `guarda` and `segui` keep their own sources.
- A registry that cannot be read (busy or broken) closes nothing: the items of the last good read stay.
- Fixture: `attese-rd-sample.json` (new). It holds the `attese` answer with an ok card and its decision, and one item of each new kind. It also holds the `/state` keys `attese` and `tocca`, and two sessions' `tocca`, all computed from those items.

Contract 1.152 (17/11/2026, step 4 of the realignment, the plugin: chapter 7 of supervisor-app's analysis `app-analisi-chiarezza-16-11`, direction A chosen by the maintainer; task supervisor-riall-4-plugin-16-11). Additive, `v` stays 1.

- **`sessions[].outcome` has the end-of-turn lines as fields**: `esito` (the text of the «Esito:» line), `tipo` (the key of the «Tipo:» line: `shipped`, `done`, `waiting`, `running`, `answer` or `problem`) and `watch` (the text of the «Watch:» line). Each is there only when its line is (the state has an 8 KB cap): absent means no line. `short` and `full` stay as they were. Over the cap `esito` and `watch` go after the lists are cut and before projects, the recap and the full outcomes: the chat carries them in `fields`.
- **A next step can be bound to an item**: a session writes `Prossimi: ! Approva #w0123456789 · …`, and the step in `sessions[].next_steps` has `wid` with the item's id (the `id` of `attese`), its `text` without the id. While the item is open the step stays. Once the item is closed (or if it never existed), the relay drops the step at the next push, so the app never shows it as tappable. A «!» bound to an item opens no `turn_blocking` of its own: the item is already in `attese`, with its buttons. Since 0.8.305 the name of a task that has a card (`! Approva #new-site-01-01`) counts as its `#w…`, in `next_steps` only: same `wid`, the text without the name. A card closed after the end of that turn still counts, so the step goes and the request does not come back. A name that is not a task, a task without a card, or two names in one step: the step stays a request as it is.
- **The chat (`transcript`)**: an assistant entry with at least one of the lines «Esito:», «Tipo:», «Prossimi:», «Watch:» has `fields` `{esito, tipo, watch, prossimi}` (`prossimi` as in `next_steps`, with `wid`; each null when missing) and `body`, the text without those lines. An app that shows the fields shows `body` instead of `text`. An entry without those lines has neither key. `text` and `outcome_type` stay.
- **The master's hook** no longer adds «Ti aspettano» at every prompt: each item comes once, when it comes in, with its link («Nuove voci per te: …»). An item that closes and comes back is new again.
- **The kernel** (rules 10 and 12): an item with its card has its button there, so the session does not put it in the next steps again; if needed, the step carries the item's id. With the card open the session does not rewrite the advice in the message: one line with the card's link.
- Fixture: `riall-plugin-sample.json` (new), generated from the code: a session's `outcome` with the fields and its `next_steps` with a `wid`, and the chat entry of the same message with `fields` and `body`.

Contract 1.153 (18/11/2026, the maintainer from the web app at 11:47 and 12:01: «se il progetto riguarda un sito, al posto dell'icona accanto al nome potremmo mettere la favicon del sito», then «ok, per favicon, prosegui» on the master's proposal; task supervisor-favicon-siti-18-11, for the app app-favicon-siti-18-11). Additive, `v` stays 1.

- **Which projects**: a session whose folder is named like a domain (`sito.com`, `www.studio.it`; not `supervisor`, `notes.md`, `v1.2`).
- **Where it comes from**: this PC downloads it from the site itself, never from a third-party service (the list of clients must not leave the PC): the `<link rel="icon">` of the home page (`shortcut icon` too; not SVG), then `/favicon.ico`. WordPress's own icon (`wp-includes/images/w-logo-…`, what WordPress serves when the site has none) does not count. Kept as a PNG of 64×64 px, under 16 KB, in `<relay.dir>/favicons/<domain>.json`, fetched again every week (a day after a network error). The fetch runs in a separate process at low priority, started by the push at most once every 10 minutes: the push never waits for the network.
- **`sessions[].favicon`**: the favicon's hash (12 hex characters), only on the sessions that have one; absent otherwise (no site, no icon, WordPress's icon, not fetched yet), so the other sessions add nothing to the push. The state never carries the image.
- **Op `favicon`** (a read): `arg` = the hash. The answer is `{hash, domain, mime: image/png, data (base64), width: 64, height: 64, at}`; an unknown hash is an error («favicon <hash> not found»). The app asks once per hash and keeps it: a new hash means a new icon. With no `favicon` the app keeps today's icon. Nothing on the watch.
- `ops` in the three state fixtures: `favicon` after `thumb` (their sessions are not sites, so no `favicon` key); three sample texts shortened to stay under the 8 KB cap (the question of ledger-api, the outcome of atlas-shop in state-2, a suggestion in state-3).

Contract 1.154 (19/11/2026, the maintainer at 09:38: «effettua tutte le modifiche per migliorare l'avvio e collegamento della master, assicurati che sia sempre perfettamente pilotabile in tutte le condizioni»; tasks supervisor-master-tocco-19-11 and supervisor-master-riconosciuta-19-11 from the analysis `docs/analisi/avvio-master-2026-11-19.md`, for the app app-master-avvia-19-11). Additive, `v` stays 1.

- **`sessions[].master`**: `true` on exactly one session, the master, however it was started; absent on the others (so the fixtures, with no session in the root, do not change). The master is, in this order: the live session named after `workspace.root_session_name` (tmux or Claude Code name); else a live session in `workspace.root` with any name, in tmux or not (tmux first, then the oldest); else the closed one with the master's name (for «Riapri»). A master started with plain `claude` (no tmux, no name) is no longer dropped: it is published under the master's name. The app recognises the master from this field, not from the name `master`.
- **`reopen` of the master** works outside the registry snapshot too (after `/exit`, on a fresh install): it launches `workspace.root` with the root's account, resuming its latest conversation that no live session holds, or a new one (text `started master (<account>): new conversation`); never `--continue`. Same answer shape as today. `session` = `master` means the master also when `root_session_name` has another name (the app sends it when the state has no master).
- **`launch` with `arg` = `workspace.root`** is accepted (the root is never in `projects`): master alive → ok «master is already running», nothing launched; closed → the same path as `reopen` of the master, then the `text`, if any, goes to it with `talk`. `result.session` is the master's name.
- A master outside tmux is visible and marked, but `prompt`, `restart` and `close` still need tmux: its first SessionStart tells the person how to bring it into tmux.

Contract 1.155 (19/11/2026, the maintainer at 15:10: «vorrei automatizzare, se chiudo da supervisor la sessione prima di exit dovrebbe controllare se occorre salvare stato, eseguire e poi chiudere»; at 15:16 the confirmation with two buttons, «Salva e chiudi» (main) and «Chiudi senza salvare»; task supervisor-chiudi-salva-19-11, for the app app-chiudi-salva-19-11). Additive, `v` stays 1.

- **op `close` takes `save`** (true | false). `save: true` («Salva e chiudi»): the session is asked to write its handoff if it has decisions or work in progress since the last one (otherwise it answers «nothing to save»); it closes at the end of that turn, or after 180 s anyway. A session at work, on a question or with a job in the background gets the request as soon as it stops. `save: false` or absent («Chiudi senza salvare», and older apps): as before. The answer of `close` keeps its shape; an armed session answers ok with «<name>: writing the handoff if needed, then it closes (within 180 s)».
- **`state.sessions[].closing.mode`** gains `"save"` (writing the handoff; `deadline` = when it closes anyway) and `"exit"` (the save is over, or was not needed, and the session is being closed, until it is gone). Also for a session closed from the PC with `supervisor close`, which saves the same way unless `--subito`.
- **`state.sessions[].closed`** of a gone session carries `handoff: true` and `file` (the handoff's path) when it was closed after writing a handoff, and `reason` (a short text, «salvataggio scaduto») when the save expired and it was closed anyway. Absent = closed without a handoff (as `favicon`: two more fields on each of ten gone sessions forced the 8 KB cut to shorten their outcomes).
- Fixtures: `closing` with mode save on atlas-shop in state-2-idle; `closed` with `reason` «salvataggio scaduto» in state-3-stale (closed from the app, the save expired). No fixture carries `handoff: true` (the three states are at the 8 KB cap): it is `"handoff": true, "file": "<path>"` inside `closed`. Sample texts shortened to stay under the cap: the night item, an elicitation's link and a suggestion (state-2), the saved outcome of orbit-docs (state-3).

Contract 1.156 (19/11/2026, asked by the app for the K the maintainer chose; task supervisor-relay-k-19-11). Additive, `v` stays 1.

- **`kpi_turns_today[].turns[]`** (op `kpi`) gains `text` and `entry`. `text`: the turn's outcome, the «Esito:» line of its final message without the prefix, otherwise the first line of that message, markdown links shown by their words; one line, cut within 120 characters at a whole word, never «…» (the app fades the end). `entry`: the id of that message in the app's chat (the `id` of the transcript entries, `<uuid>.<block>`), so a touch opens the outcome. A turn with no text yet has neither key.
- **`kpi_turns_today[].results`**: today's results of the session, newest first, at most 20, `[{kind, label, path | url, at, entry}]`. `kind` `image` or `file`: a file the session sent with SendUserFile (`path`, `label` its name, `entry` the call); `link` or `release`: an http(s) link in the final message of a turn (`url`; `release` when it points to `/releases/tag/`; `label` the words of a markdown link, else the host, or the tag for a release; `entry` that message). Links to the app itself (the host of `relay.web_app_url`, such as the cards `/#/attesa/…`) are never results. `[]` when there are none.

Contract 1.157 (20/11/2026, asked by the app for app-bozze-link-19-11; the maintainer on 19/11 at 18:19: the links to reopened cards were broken). Additive, `v` stays 1.

- **op `attesa` with an older round's id.** A card (1.137) gathers a task's rounds until an answer: a new wait-ok with no answer, or a close without ok followed by a wait-ok, stay in the same card with the same `card_id`; only a request after an answer starts a new card. With the id of an older round of a card that is open now, `attesa` answers the open card with `replaced_from`: the id asked, with `archive` true or false. A card with an answer (chosen or approved) stays from the archive (with `archive` true), also when the task has a new card open meanwhile.
- **A task with no open card.** The refusal stays as today (`ok` false, `text` the sentence), and the result carries `task`: the task's id, beside `ok` and `text`, so the card «Non aspetta più» can open the task or its session. Absent when the id is not a round of the registry.
- **Links use `card_id`.** The `link` of the items (op `attese`, the 20:00 recap) and the line «Nuove voci per te» of the master's hook point to `#/attesa/<card_id>`: the same link for every round of the card. The id stays «w» + 10 hex digits.

Contract 1.158 (23/11/2026, asked by the maintainer: «sul terminale i sottoagenti si vedono, su supervisor non ce n'è traccia»; task supervisor-sottoagenti-23-11). Additive, `v` stays 1.

- **`state.sessions[].subagents`**: the subagents the session launched (Agent/Task, also in the background, forks, and the agents of a Workflow), read from the files Claude Code writes beside the transcript (`<sid>/subagents/agent-<id>.meta.json` and `.jsonl`, `<sid>/subagents/workflows/wf_*/` with its `journal.jsonl`). `{n, running, at, items, workflows?}`: `n` launched, `running` still at work (a Workflow agent with a `started` line and no `result` in the journal, any other one whose meta.json has no `finished: true`; 0 for a session that is no longer running), `at` the start of the latest (epoch). `items`: at most 3, the running ones first, then the latest: `{id, type, desc, model, bg, depth, started, ended, finished, tokens}` plus `wf` and `phase` for a Workflow agent. `type` is Claude Code's agentType (Explore, general-purpose, fork, workflow-subagent, a plugin's agent); `desc` the description given at launch, one line, ≤80 characters; `model` the model of its transcript (`claude-haiku-5-5`), else the alias asked (`haiku`, `inherit`); `bg` launched in the background; `depth` 1 for a subagent of the session, 2 for one of a subagent; `started` the first line of its transcript, `ended` the last one once finished (null while at work); `tokens` `{in, out}` counted once per message (`in` = input + cache written + cache read), null without a transcript. `workflows`: `[{id, n, running}]`, at most 3. Absent = no subagents. Also for a session on win (from the host's status: `started` is the transcript's creation time there).
- **`fit_state`**: `items` and `workflows` are the first thing to go after the advice of the cards; `n`, `running` and `at` stay.
- **op `subagents`** (`session` = the session): `{"subagents": {...}}` with the same shape and up to 30 items, or `{"subagents": null}`. For a session on another host, the items its status carries (3).
- No fixture carries the field (the three states are at the 8 KB cap): the example is in `tests/sottoagenti-verify.py`, from real files in `tests/fixtures/subagents/`.

Contract 1.159 (23/11/2026, asked by the maintainer: an ok or a test of personal or work tasks that need no client's check can be given for granted when nobody answers; task supervisor-silenzio-assenso-23-11). Additive, `v` stays 1.

- **`silence_until`** (epoch, seconds; absent = no silent consent): on the items of `attese` (op `attese`, op `attesa`, `supervisor attese --json`) of kind `ok` when the open card has a deadline, and of kind `prova` when every test to do has one (the value is the latest); on `state.approvals[]`; on `groups[].prove[]` of op `prove`. At the deadline, on the guard's next pass (at most 10 minutes later) the registry closes the task, only if its check is green; with a red check the task stays open, a step says so and the session is told once.
- **op `silence`** (`arg` = the task id, `text` = `3d`, `48h`, `AAAA-MM-GG`, `AAAA-MM-GGTHH:MM`, empty for 3 days, `off` to remove it; between 1 hour and 60 days): puts the deadline on the task's open ok card, else on its tests still to do (`supervisor task silenzio ID [dur|off]`). Answer `{"ok": true, "text", "task", "silence_until", "on": "ok"|"prova"}` (`silence_until` null with `off`). Refused (`ok` false, the text in Italian) for a choice between options, for a task that publishes or pays (outcome kind release, deploy, push, merge, install, payment, send, or the words of the title, the outcome, the card), for a task that waits for nothing, for a closed task, for an invalid `text`. Last in `ops`, after `subagents`; not a passive read.
- **History:** a row of op `done` (`supervisor task closed --json`) closed by silent consent has `"silence": {"kind": "ok"|"prova", "until"}`, `outcome` stays `green`; the round of the card (op `attesa`, `rounds[]`) has `state: "silence"`, `reason` «silenzio assenso: nessuna risposta entro le …», `by` «silenzio assenso»; the task's steps have kind `silence` (closed) or `silence-red` (expired with a red check). Never `approved` nor `chosen`: no ok row with a name.
- The morning recap has the section «SILENZIO ASSENSO» with what closed and what stayed red in the last 24 hours. For 14 days a `task add` of a bug on the same project prints `supervisor task defect-of NEW OLD`.
- Test: `tests/silenzio-assenso-verify.py` (SI1-SI8).

Contract 1.160 (23/11/2026, task supervisor-promemoria-carte-23-11: a card stayed open five hours without a reminder, because «Serve te» had only questions, failed turns, quotas and red tasks; the maintainer's condition: an answer given in one place holds everywhere at once). Additive, `v` stays 1.

- **`state.attention[]` kind `card`**: the ok, choice and prova cards of a task with no open pause (neither for the person nor `--waits external`): `{kind: "card", session, ref, wid, task, card_kind: ok|choice|prova, title, since, closes: "answer"}`; `ref` = `wid` = the attese id; `title` at most 80 characters, emptied by `fit_state` right after the cards' advice (the item stays). No `attention_done`: it closes when the card is answered.
- **`attese.items[].blocking`**: `true` on the item of such a card, absent on the others.
- **`silence_ok`** (boolean, the registry's own rule for silent consent: never for a choice, never for what publishes or pays): on `attese.items[]` of kind ok, choice (always false) and prova (true only if true for each test), on `state.approvals[]`, on `groups[].prove[]` of op `prove`.
- **Reminders by kind**: `attention_reminder` after 1 and 3 hours for a `card`, still 10 and 30 minutes for the others; the evening recap lists the blocking cards first.
- **Quiet hours** (24/11/2026, supervisor-promemoria-notte-24-11): no `attention_reminder` within `tasks.quiet_hours` (default [23, 7), the same reading as the stall alarms). The thresholds passed at night ring once, at the first round after the quiet hours, with the item's true age in the text («(510 min)»); by day nothing changes. The item stays in `state.attention` the whole time. No change in the shape of any event.
- **Event `attention_closed`** `{ref, wid, attention_kind, quiet: true}` (quiet also in the FCM wake-up): an attention item that was there at the round before and is gone now, closed from any place; phone and watch drop the notification already shown. The FCM wake-up of `attention_closed` and `attention_reminder` also carries `ref` and `wid` (the web's service worker does not read /events).
- Test: `tests/promemoria-carte-verify.py` (PC1-PC6).

Contract 1.161 (26/11/2026, issue #4, the claude-observe report from a colleague's Mac: the app offered «Chat about this» and «don't ask again» on questions that do not have them, and asked `night` with no night report; task supervisor-issue4-osservazioni-26-11). Additive, `v` stays 1.

- **`state.questions.<tmux>.allow_all`** (boolean): the question has a «don't ask again» option, the one op `allow_all` chooses. Absent from a relay before 1.161: the client does as before.
- **`state.questions.<tmux>.foot`** (list of `"type"`, `"chat"`): the fixed entries at the bottom of the dialog that are really there («Type something.», «Chat about this»), the ones `answer` with `text:` and `chat` choose. Only when the question was read from the screen; absent otherwise (a session on another host, the hook payload only): the client does as before.
- **`state.ops`** has no `night` while there is no night report on disk, like `agenda` without an agenda file (1.143).
- **Results**: a file the conversation names but that is gone from the disk is «<name> is no longer on disk (moved or deleted after the conversation)», no longer «missing or unreadable»; `suggestion` with action accept, choose or discuss while the master is not running is refused with «master is not open: reopen it and accept again (the suggestion stays in the list)», and the suggestion goes back in the list (before, it was removed and the prompt lost).
- The notes of failed ops sent to claude-observe carry `<session>` instead of the session name; those already collected are cleaned once at the daemon's start.
- Test: `tests/segnalazione-4-verify.py` (S1-S8).

Contract 1.162 (26/11/2026, asked by supervisor-app for the steps of a test in the app, app-animazioni-otto-26-11; task supervisor-relay-tappe-26-11). Additive, `v` stays 1.

- **`sessions[].steps`**: `{task, items: [{key, label, state, at}]}` for a session with a task under test; absent otherwise, which the client reads as `null` (a key on every session would push the state over its 8 KB cut). `key` is `test`, `ci`, `prerelease` or `proof`; `label` is `Test`, `CI`, `Pre-release`, `Prova`; `state` is `todo`, `run`, `ok` or `ko`; `at` is the epoch s of the last change of that step, or null.
- **Which steps**: the ones the task's contract names in `outcome.proof` («test», «CI», «release» or «pre-release», «prova»), in the order it names them. A task is under test when it is open (not `proposed`), has a session and at least one step is not `todo`; of several tasks of one session, the one touched last.
- **Sources**: `test` the task's last result (green ok, red ko); `ci` the GitHub runs of the task's commit (the id in the commit message), read with `gh` in the project folder: one still running = run, all passed = ok, one failed = ko; `prerelease` a tag that contains the commit = ok; `proof` the task's tests (`task prova`): one open = run, all ok = ok, one ko = ko. When no step is running or failed, the first one still to do is `run`, with the `at` of the step before it.
- **Light on the relay's host**: `gh` only for tasks under test that have a commit, at most once per commit every 60 s; without `gh`, or with `gh` not signed in, `ci` stays `todo` and nothing is logged. A project whose public commits differ from the private ones (supervisor's public branch) has no runs for the private commit: `ci` stays `todo`.
- Fixture: `tests/fixtures/tappe/steps-in-verifica.json` (test ok, CI ok, pre-release run, prova todo; a session with `null`). Test: `tests/relay-tappe-verify.py` (TP1-TP5).

Same release, task supervisor-relay-file-corsia-26-11, no new key: two devices reading the same file (phone and web on one card) no longer replace each other's read: `superseded` only for an older read of the same device (the client is `uid`, else `by`/`device`). Test: `tests/relay-file-corsia-verify.py` (FC1-FC3).

Contract 1.163 (26/11/2026, task supervisor-standby-26-11, asked by the maintainer from the phone: some tasks are set aside and should leave «For you»; and an ok given from the app to a pause with no card was never recorded). Additive, `v` stays 1.

- **op `standby`** (`arg` = the task id, `on` = true or false, required; `reason` optional, at most 300 characters; with `device`, as `decisione`): `on: true` sets the task aside (`supervisor task standby ID`, the same as `task pause ID --waits standby`), `on: false` brings it back (`task standby ID --off`; `task resume` too). Answer `{ok, text}`. Refused for `on` missing or not a boolean, a task not open, `on: false` on a task not in stand by, a command with no device. Last in `ops`, after `silence`; not a passive read.
- **In the state:** `commitments[].paused.waits` is `standby` and `paused.at` the time it was set; `waits` is never `{on: person}`. The task is not in the decisions (op `decisioni`), not in «Tocca a te», not stalled, not among the releases with no test.
- **`attese.items[].actions`:** every item of a task (kind ok, choice, pausa, prova) ends with «Stand by», style secondary, `cmd` `{op: standby, arg: <task>, on: true}`.
- **«Ok» on a pause for the person** (kind `pausa` without a test): the first action, primary, `cmd` `{op: decisione, arg: <key>, action: ok}`, recorded as `supervisor task ok` (the pause closed with «Tutto va», the confirmation, the session and the master told); «Rispondi» stays, secondary. `approve` on a task with no card but a pause for the person does the same instead of `relay.cmd_approve_not_waiting`.
- **The guard's releases with no test** (`task unproven`): tags matching `tasks.unproven_ignore_tags` (default `["directory-*"]`) are not a release to test, and only commits that change something outside `docs/` count.
- Test: `tests/decisioni-verify.py` (SB0-SB11, UP5-UP6); fixture `tests/fixtures/relay/attese-rd-sample.json`.

Contract 1.164 (27/11/2026, task supervisor-suggest-accettati-27-11, from the maintainer's report at 21:18 with a screenshot: «Suggerimenti · 7 giorni» stayed at 0% accepted after five suggestions were accepted from the home. The history had them, 5 of 23, but the numbers were only in the op `kpi`, which the app reads at most every 5 minutes and not after an Accept). Additive, `v` stays 1.

- **`state.suggestions_7d`**: `{accepted, discussed, later, never, expired}`, the same numbers as `kpi_suggestions_7d` of the op `kpi` (1.96), in every push: `accepted` counts the choices; `resolved` items and those older than seven days do not count. The push that follows an Accept or a choice (op `suggestion`) already carries the new numbers, so the percentage of «Suggerimenti · 7 giorni» changes at once on every device, with no op `kpi`. Five integers from 0 up, never cut by the size fit. `later` and `discussed` are 0 today: «Non ora» and «Parliamone» leave the item open and write nothing in the history. Absent with an older relay, or when the history of the suggestions cannot be read: then the op `kpi` as before.
- Fixture: `suggestions-7d-sample.json`, the key as a push carries it with the numbers of the report (5 of 23: 22% with the app's formula). The three state fixtures stay as they are: they sit at the 8 KB cap on purpose (8180-8186 bytes), and one more key would make the fit cut something else. Test: `tests/suggerimenti-push-verify.py` (SP1-SP4).

Contract 1.165 (28/11/2026, reported by the maintainer from the phone at 16:47 with a screenshot: «perché vedo questi errori?», a VERIFICA card in Ti aspetta with the check's output «AssertionError: build-android.yml non contiene f9f23b6e»; task supervisor-verifiche-rosse-frasi-28-11). No new key, `v` stays 1.

- **op `attese`, op `attesa`, `/state.attese`, `/state.tocca`**: a task whose tests are all ok and whose check is red is no longer an item: it is the master's to follow, `task resettle` checks it again every 10 minutes and closes it as soon as the check is green. The kind `rosso` stays only for the guard's red task (`task_red`, `type: "chat"`, with «Fatto»); `attesa` with the id of an earlier `rosso` item of the registry answers as for any item that is gone. The counts of «Tocca a te» follow (`prove` no longer counts them).
- **op `prove`, `red[].reason`**: a sentence in the configured language saying what is missing and that the task closes by itself, never the check's output: «Prove ok, manca la build con questo lavoro: il compito si chiude da solo con la prossima build verde.», and the same for the release, the publication (deploy), the push, or the green check when nothing says which. What is missing is read from the check's output first, then from its command. Still null while the check runs. `/state.prove.red` still counts them.
- **op `prove` with a test's number**, `state: "red"`: `text` is the same sentence.
- `supervisor task prove` at the PC keeps the check's output, for the master.
- Fixture: `attese-rd-sample.json`, regenerated: its `rosso` item is the guard's; `cmd-result-sample.json` …0900 (`red[].reason`) and …1333 (`text`) carry the sentence. Test: `tests/verifiche-rosse-verify.py` (VR1-VR6).

Contract 1.166 (28/11/2026, reported by the maintainer from the phone at 16:38: «la sezione riprendi mi mostra cos'è rimasto indietro ma non mostra un tasto per accettare la ripresa»; task supervisor-seguiti-riprendi-28-11, for the app app-riprendi-tasto-28-11). Additive, `v` stays 1.

- **op `seguiti_azione`, `action: "riprendi"`** (only a touch, with `product` and `key`, like `allinea`): when the item's task (`rimasto[].task`) is still open, the relay sends it back to the item's session (else the task's session) with `talk --reopen`: a closed session is relaunched first in its folder, resuming its last conversation, then it gets «Riprendi il compito …». The answer is `{ok: true, text, task, session}`, `text` «atlas-shop riprende il compito X», or «atlas-shop era chiusa: riaperta, riprende il compito X». When the relaunch fails, the message waits in the session's inbox and the answer is ok false: «atlas-shop non si è riaperta: il compito X la aspetta nella sua casella».
- **No open task** (none, or closed): it does what `allinea` does, a new task for the item's session that is told at once, and answers `{ok: true, text: «atlas-shop: compito nuovo X per allineare demo», task, session}`. A refusal of `allinea` (a task with that id already in the registry) is ok false with its reason.
- An item that is not there: ok false, «non c'è: product/key». An unknown action: ok false, and the text lists `riprendi` too. `allinea`, `ok` and `remind_remove` are unchanged; `allinea` still answers with the task's id.
- Fixture: `cmd-result-sample.json` …1660 («riprendi», ok, with `task` and `session`) and …1661 (the relaunch failed). Test: `tests/seguiti-riprendi-verify.py` (SR1-SR8).

Contract 1.167 (28/11/2026, asked by the maintainer from the phone at 15:48: «Unisci bug, bugfix e correzioni e poi aggiungi l'effort alla pagella»; task supervisor-pagella-effort-28-11, for the app app-pagella-effort-28-11). Additive, `v` stays 1.

- **op `conti`, `pagella.rows[].kind`**: `bug` and `bugfix` count as `fix` (the app's «correzioni»). It happens when the report card is counted: the registry keeps the types as they were written, so the closures from before merge too. A model has one `fix` row for the three; `advice` compares the merged rows.
- **`pagella.rows[].by_effort`**: `[{effort, n, enough, defects, rate}]`, one item per effort the row's closures were made with, in the order `low`, `medium`, `high`, `xhigh`, `max`, then any other name, then `null` (the effort is not known, never deduced). `defects` and `rate` are as for the row: null under `min` (10) cases of that effort, and `rate` is a fraction (0.167), like the row's. The `n` of the items add up to the row's `n`. `efforts`, the counts by effort, stays as it is.
- **`pagella.advice[]`** is a list of objects `{kind, better, worse, rate_better, rate_worse}`, as since 1.103 (not strings). It is empty until two models have 10 cases of the same kind and a real difference; merging the three kinds makes that more likely.
- Fixture: `conti-pagella-effort.json`, the `pagella` of an op `conti` answer as the code gives it (a model with 14 fixes written as bug, bugfix and fix, 12 high and 2 medium; one with 20, 3 of them with no known effort; the advice on the merged rows); `cmd-result-sample.json` has `by_effort` too. Test: `tests/pagella-effort-verify.py` (PE1-PE5).

Contract 1.168 (28/11/2026, asked by the maintainer from the phone at 22:55: «dato che avevi già il non va, quella riga non doveva esserci»; task supervisor-prova-ko-fuori-per-te-28-11). `v` stays 1.

- **A test marked «Non va» waits for the session, not the person.** At 22:45 a test was marked «Non va» from the phone; at 22:53 it was still in Bacheca › Per te with its «Ora va», a touch to try the button took it for ok, and the task closed. From 1.168 such a test (from `task ok --ko` or from a device) leaves what is for the person until the session writes a new one, which comes back as a `prova` card with its «Va».
- **`attese`**: the kind `nonva` is no longer produced (until 1.167, the test marked «Non va» with «Ora va» and «Non serve più»), and its count in `tocca` goes with it.
- **op `prove`**: `ko` is always `[]`, so no row offers «Ora va». The master still sees those tests in `supervisor task prove`. With a number (the link `#/prova/<n>`) the test still reads `state: "ko"` with the person's words.
- **`prove.ko`** in the state (the home's numbers) is always `0`, kept so that a client adding `n + ko + red` still gets a number.
- **op `prova`** with `result: "ok"` on a test whose last result is ko is refused, all or nothing (also inside «Tutte ok»): `ok: false`, text «prova N: è già segnata «Non va», un «Va» non vale; aspetta che la sessione la corregga e scriva una prova nuova». `result: "ko"` and `"ritirata"` are as before.
- Fixtures: `attese-rd-sample.json` without the `nonva` item; `cmd-result-sample.json` with op `prove` at `ko: []` and the refusal (`…1680`). Test: `tests/prova-ko-fuori-verify.py` (PK1-PK8).

Contract 1.169 (30/11/2026, issue #5 of the public repository, from a colleague's Mac: «Salva e chiudi» from the app never closed a session with its window open on macOS's Terminal, and the app got no outcome; task sup-issue-5-4-30-11). Additive, `v` stays 1.

- **`state.sessions[].close_failed`** `{at, reason}`: an armed closing (`close` with `save: true`, `when: "after"` or `when: "force"`) whose last step, `supervisor close`, did not succeed. `reason` is that sentence without its «supervisor close:» prefix, in the relay's language, for example ««atlas-shop» è aperta in una finestra, ma da qui non posso chiudere la sua scheda (…): non la chiudo. Chiudi a mano la sua scheda del Terminale.»; `at` is when it failed (epoch s). Never together with `closing`. It goes when that session is asked to close again or ends, and otherwise after one hour; absent otherwise. Until 1.168 the failure went only into `relay.log`: `closing` disappeared, the session stayed alive, and the app's closing panel kept saying it was closing. The panel can show it as a refusal, with the reason.
- **A session open on the PC closes on macOS's Terminal too.** `supervisor close`, which the relay runs for every closing, finds its tab by the tty of the session's tmux client (`tty of tab` in Terminal's AppleScript) and closes the window of that tab when the tab is alone in it; the session ends by itself, as on ChromeOS. A tab that shares its window with others, no tab with that tty, Terminal not running, or an osascript that refuses or does not answer within 20 s leave the session as it is, with the reason. A `close` with `when: "now"` still answers at once, «<name> non chiusa: <reason>».
- Fixture: `tests/fixtures/relay/close-failed-sample.json`, a session with `close_failed` (the three state fixtures stay at the 8 KB cap). Test: `tests/chiusura-mac-verify.py` (CM1-CM10).

Contract 1.170 (02/12/2026, asked by the maintainer from the phone at 17:49 and 17:50: a key that sends the closing to the terminal at once, and shorter closings, the one that saves too; task sup-chiusure-rapide-02-12). Additive, `v` stays 1.

- **op `close` takes `when: "immediate"`** («Chiudi subito», which the app confirms first): Esc to a turn at work, the background shells stopped, then `supervisor close` at once, with no handoff, also for a session at work or waiting on a question (the closing ends the question with the session); on another host with `--force`. A session open in a window closes from its tab only once it has stopped: after the Esc the relay tries a second time, 2 s later. Since 0.8.306 this is true also for a session with its window open and a question on screen, which was refused before («è aperta e non è ferma (waiting)»). `save` does not count with it, and a closing already armed for that session is dropped. The answer is ok with «chiusa: <name>» and «<name>: chiusa subito, senza passaggio di consegne»; a session that is not running stays, with its reason. The gone session's `closed` has `handoff: false`. A relay before 1.170 refuses the mode: «chiudi: «immediate» non è un modo valido (now, after, force)».
- **op `close_preview` also answers `modes`**, the `when` values this relay takes: `["now", "after", "force", "immediate"]`. The app offers «Chiudi subito» only when `modes` has `immediate`.
- **«Salva e chiudi» with nothing new to save closes at once**, with no turn of the model, in three sure cases: the conversation has no prompt; its last turn ended registering a handoff (`handoff --written <file>` as the turn's last tool, the file there: `closed.handoff` is true with that file); its last turn already answered a closing request. The answer says «<name>: niente di nuovo da salvare, chiusa» or «<name>: il passaggio di consegne c'è già (<file>), chiusa». Any other case asks as before. `supervisor close` from the PC does the same. Only for a session of this PC.
- **The end of the saving turn closes the session right away.** Until 1.169 the relay looked at the armed closings only after a push: the `stop` of the saving turn asked for a push (2 s of debounce, then a collection of 2-15 s) and the closing came after it. Now a watcher in the daemon looks every second while a closing is armed. For a session of this PC the sign is the `stop` in the ledger after the request; the check is made then and there, so a prompt sent from the app after that stop still keeps the session open. A session on another host has no hooks, so no `stop` in the ledger, and it was closed only at the deadline with «salvataggio scaduto» even when it had answered in a few seconds. Its sign is now the `system` entry `turn_duration`, which Claude Code writes at the end of every turn, after the closing request and with no other prompt in between, in the copy of its transcript. The copy is refreshed every 3 s while the closing waits, and the host is read again before closing. A request in the copy older than the arming by more than 120 s does not count. `closing.deadline` stays: the session closes there at the latest.
- **The push after a closing starts without the debounce** (origin `close`), also the one that publishes `closing.mode: "exit"`: the app sees the session gone about 2 s sooner.
- **The longest handoff** is `close.save_timeout_s` of the configuration (the key `supervisor close` already read on the PC; at least 30 s), 180 s without it. `closing.deadline` and the answers follow it.
- **The ledger row `closed-from-app`** now carries `handoff`, and when known `cmd_at`, `asked_at`, `ended_at` (epochs in seconds), `late` and `nothing` (`empty`, `handoff` or `answered`); `armed` is `immediate` for «Chiudi subito». `supervisor relay closes [--days N] [--json]` prints the closings from the app of the last days phase by phase: command, request of the handoff, end of the turn, closed, published (the first push after it, from relay.log), with the medians by mode. A closing from before 1.170 gets its phases from the ledger's `watch-cmd`, `prompt` and `stop`; one on another host has only its total.
- Fixture: `cmd-result-sample.json`: `close_preview` (…0842) with `modes`; `close` with `when: "immediate"`, closed (…1700) and refused because the session is not running (…1701).
- Test: `tests/chiusure-rapide-verify.py` (CR1-CR11).

Contract 1.171 (02/12/2026, asked by the maintainer from the phone at 19:06: the app takes the original files; a file too large may be offered reduced, never reduced without the user knowing or choosing it; task sup-file-originali-02-12). Additive, `v` stays 1.

- **`file` sends the original.** In parts (`parts: true`, 1.34) any file up to 25 MB comes as it is, byte for byte, images too. Without `parts` (an old client) a file over the one 1.5 MB envelope is refused, images too: until 1.170 the relay reduced such an image to a JPEG without saying so. A file over the cap is refused without being read whole. The local web app still gets the whole file (1.35), and its path is no longer read by the relay at all.
- **Over the cap the answer says so** as before: «too large: <bytes> max <bytes>», the same in every language, so the app reads the two numbers. **The refusal of an image the relay can reduce also carries `fit: true`** in the result, beside `ok` and `text`: a JPEG, PNG, WebP, BMP, TIFF or GIF, up to 100 MB. The app offers the reduction only with it, so only to a relay that does it and for a file it can read; a PDF's refusal, or an old relay's, has no `fit`. Nothing goes in `/state` for this: every byte of its 8 KB cap counts.
- **`fit: true` in the command `file` asks for the reduction**, only of an image the relay can read: a JPEG whose longest side goes from 2048 px down (1600, 1280, 1024, 800, 640) until it fits the cap (in parts 25 MB, without parts the envelope), with the EXIF rotation applied to the pixels and any transparency on white. In parts its meta has, besides `{n, size, sha256, mime, name}`, `fitted: {w, h, from_bytes}` (the JPEG's size in pixels, the original's size in bytes), and `name` ends in `.jpg`; without parts the envelope's plain `{mime, data}` has `fitted` too. The answer: «file ready (image/jpeg, <bytes> bytes, reduced from <bytes> bytes)». A file that already fits comes as it is, without `fitted`, also with `fit`.
- **What cannot be reduced** is refused with «cannot reduce: <why>», nothing written: «not an image it can read» (a PDF, a video, a HEIC photo…), «an image with more than one frame» (an animated GIF, a TIFF of several pages; a phone's MPO photo is reduced as the JPEG it is), «too many pixels to read» (an image other than JPEG over 64 megapixels, any over 179), «too large to read: <bytes> max <bytes>» (over 100 MB), «it does not fit even at 640 px».
- **A file on another host** (win) is copied with the cap of the reduction, 100 MB, when `fit` is asked, so an image over 25 MB there is reduced here; without `fit` the copy's cap stays 25 MB.
- Thumbnails (`thumb`) stay small copies, as before; files shared from the device and reports keep their bytes as they are.
- Not for the app: `supervisor relay closes` (1.170) finds again the command of a closing from before 1.170. The ledger's `watch-cmd` row of a `close` has no session (it is in `arg`, not in `session`), so those closings came out with no phases; the command is now matched by the answer's text, which starts with the session's name.
- Fixture: `cmd-result-sample.json` …1710 (an image in parts over the cap, refused with `fit: true`) and …1711 (the same with `fit`, reduced); `file-parts-fitted.json` (like `file-parts.json`: a reduced JPEG in parts, the file in `file_b64`, its meta with `fitted`).
- Test: `tests/file-originali-verify.py` (FO1-FO10).

Contract 1.172 (02/12/2026, asked by the maintainer from the phone at 19:18: the «Heads up» notes read in the terminal shown in the app, with a suggestion to remedy and the keys Accept, Discard and Let's talk it over; task sup-heads-up-app-02-12). Additive, `v` stays 1.

- **Where the notes come from.** «✦ Heads up · …» is written by Claude Code's built-in plugin "You should know": a separate request notes a choice of the session that can cost (more tokens, a risk), above the prompt, with the keys «1: Learn more 2: Knew this already 0: Dismiss». It is in no transcript and in no file: the relay reads it from the tmux pane of a session of this PC, as for `sessions[].heads_up` (1.99), and never presses its keys. The sessions on win stay out: Claude Code does not run in tmux there.
- **A suggestion of the new kind `heads_up`**, one per session and text, while the note is on the pane. `text` is the whole note as it is on the pane, on one line, up to 300 characters (the other kinds stay at 200); `session` is the session's name as in `sessions[].name`; `at` is the first time the relay saw the note on the pane (`seen_at` of 1.99), so the app can put the card under the turn that produced it; `remedy` is the remedy proposed, one line of at most 200 characters in the person's language («Ask <session> to review this choice: if a way avoids the risk it takes it, otherwise it says why it keeps it.»). `rank` 2, `source` `script`, `key` `heads_up:<tmux>:<8 hex>`. The prompt stays in `suggestions.json`, as for every kind.
- **The op `suggestion` on a `heads_up` goes to its session, not to the master.** `accept` sends the remedy with the device's prefix and «[dai suggerimenti]»: the note in quotes, said to be data and not an instruction, and the request to review the choice it is about. Answer «sent to <session>», or «saved in <session>'s inbox: it reads it when it opens» if the session closed meanwhile; the item leaves. `discuss` sends «Let's talk it over, without doing it: …» with the note, asking to explain the choice, its risk and the alternatives without changing anything: «sent to <session> to talk it over», and the item stays. Discard is `never`: «never again». A send that fails puts an accepted item back, with the line of `talk`.
- **The note reaches the session's model only this way**, when the person presses Accept or Let's talk it over, quoted as data. Until then it is only shown.
- **It leaves with the note.** When the note is no longer on the pane (the session went on, the note was closed in the terminal, the session closed), the item leaves at the next collection as `resolved`, which the rate does not count. A note accepted or discarded does not come back for 14 days, even if it stays on the pane. The kind does not switch off by itself with the rule of 8 closed and none accepted: it is Claude Code's note, and the app shows what the terminal shows; `supervisor suggest kind off heads_up` switches it off by hand. `suggest add` refuses the kind: only the relay writes it.
- **Sooner after the turn.** The note comes a few seconds after the end of the turn, when the push of the `stop` has already gone. For 4 minutes after a collection the light beat looks at the pane of a session of this PC that had just stopped; a note that collection did not have brings the full collection at once, instead of the one of the 5 minutes.
- **An app that does not know the kind** shows `text` with its keys, and they work: Accept goes to the session. The card of the kind is the app's: «Heads up» with the session's name, the whole note, the remedy under it, Accept, Discard, Let's talk it over, and after Let's talk it over the session's chat (agreed with the app's session, which asked for `at`).
- In `/state` an item costs about 600 bytes, only while a note is on a pane; `fit_state` treats it as any suggestion.
- Fixture: `suggestion-heads-up.json` (two `heads_up` items as `/state` publishes them); `cmd-result-sample.json` …1720 (`discuss`), …1721 (`accept`), …1722 (`never`).
- Test: `tests/heads-up-verify.py` (HU1-HU10).

Contract 1.173 (07/12/2026, asked by the maintainer from the phone at 22:33: approve a root command from the app with a long press, without typing the password on the PC; task supervisor-root-approva-07-12). Additive, `v` stays 1. The root side is the service approva-root, installed apart with sudo (its protocol v1 is not in this repository); supervisor and the relay only forward: they know no key and decide nothing.

- **`supervisor root "<command>" --motivo "<why>"`** (from a session in tmux): the string is split as the shell splits it (`shlex`, never run through a shell) and sent to the service on its socket (`root.socket`, default `/run/approva-root/socket`; one JSON line per connection) with the reason and the session's name. The reason goes on one line: its control and format characters (Unicode Cc, Cf, Cs) become spaces, as the service refuses them (0.8.244); the command is never cleaned, the service refuses it. The service resolves the command, keeps its own copy, picks a 32-byte challenge and answers with `id`, `sfida`, the resolved argv and its text, `creata`, `scade` (10 minutes), `consueto`, `fuori_elenco`, `avviso`. It also keeps one request per session (`occupata`). supervisor writes the reply as it came to `<state_dir>/root/<id>.json` and waits for the outcome.
- **`/state.root`**: the requests, oldest first: waiting for the phone (`stato: in_attesa`), running (`in_esecuzione`, with `firmata` and `iniziata`), and closed less than an hour ago (`finita`, `scaduta`, `annullata`, `rifiutata`, `firma_non_valida`, `sconosciuta`). Each has the service's fields untouched — `id`, `sessione` (the state's session name), `motivo`, `comando` (the resolved argv), `comando_testo`, `sfida`, `creata`, `scade`, `consueto`, `fuori_elenco`, `avviso` — and `stato`; once `finita`, `exit`, `durata_s`, `coda` (the last 2000 characters of stdout and stderr, stderr after a `--- stderr ---` line) and `troncato`. Absent when there are none. `fit_state` never drops a request nor touches its command: over the cap only `coda` is cut to its last 300 characters, then left out, with `troncato: true`.
- **The app computes what it signs** from the argv it shows, with `id` and `sfida` of the card (protocol §4), and never signs a blob from the relay: what the person reads is what is signed. With `consueto: false` it asks a second confirmation, showing `fuori_elenco`; `avviso`, when not null, is shown anyway.
- **op `root_approva`** `{arg: id, firma: {…}}`: the signature object, at most 4 KiB serialized, is handed to the service byte for byte (`firma`). The service checks it, marks the request used and starts its copy of the command; the answer is ok «approvata: <session> (<id8>), in esecuzione». The relay then follows the outcome in a detached process (`supervisor root --segui ID`, long polls of 55 s, again after a restart of the relay or of the PC) and sends it to the session as a message (the tail of the output, quoted as data, and `supervisor root --esito ID` for the whole), unless the session's `supervisor root` is still waiting and prints it itself. A wrong signature closes the request (`firma_non_valida`): the session asks again. `gia_usata` does not mean cancelled: the service also gives it when the first signature already passed and its answer was lost (a slow network, the app sending again). The relay then asks `esito` with `attendi_s: 0` and follows the real state: running or finished as usual (ok), cancelled, refused or with a bad signature closed with that state (refused, `codice: gia_usata`).
- **op `root_rifiuta`** `{arg: id}`: the service cancels the request (`perche: rifiutata`); it is closed as `rifiutata` here even with the service down, and the session is told.
- **Registration of the phone**, once, at the PC: **`root_reg_info`** `{}`, **`root_registra`** `{arg: reg_id, tipo, spki, credential_id, firma, attestazione}`, **`root_reg_stato`** `{arg: reg_id}` call the service's `registrazione-info`, `registra`, `registrazione-stato` with those fields only, untouched; the service's answer comes in the result under `risposta`. The pairing code is shown only in a root terminal and never goes through the relay. `root_reg_info` and `root_reg_stato` are reads (`PASSIVE_OPS`).
- **A refusal carries `codice`** in the result: the service's code (`scaduta`, `gia_usata`, `firma_non_valida`, `sconosciuta`, `occupata`, `registrazione_chiusa`, …) or one of the relay's: `non_installato` (no socket), `non_risponde`, `non_in_attesa`, `risposta_non_valida`, `troppo_grande`, `reg_id_non_valido`. The app turns it into a sentence; `text` is already one.
- **The ops are outside `OPS`**, in their own list: always accepted, offered at the end of `/state.ops` only where the service's socket exists, so `/state.ops` does not change on a PC without it.
- **Events**: `root_request` for a new waiting card (title «🔑 root · <session>», body the whole command, `ref` the id), never `quiet`, also with the person at the PC: only the phone approves; `root_esito` when a request closes (body the `stato`, and `· exit N` once `finita`).
- Fixture: `root-sample.json` (`root` with a usual waiting card with a notice, one outside the list, one finished with exit 0; `root_after`; the events; the five ops in `cmds` and their `results`).
- Test: `tests/root-verify.py` (RT1-RT13, with a fake service on a unix socket), `tests/relay-verify.py` R70b.

Contract 1.174 (08/12/2026, asked by the maintainer from the phone at 16:43: a countermeasure to a duplicate master, and a button to close a duplicate in the list of sessions; task supervisor-doppioni-08-12). Additive, `v` stays 1. After a restart of the PC «master» (detached, restored) and «master-2» (opened by hand with `claude -c`) had resumed the same conversation.

- **No duplicate at the start.** `launch` (and `restore`, which goes through it) and the shell's `claude` wrapper first ask who already holds the conversation they would open: with `--resume ID` the live session with that id, with `--continue` the one holding the folder's latest conversation, in the root folder the live master in any case. When there is one, no «X-2» is opened: launch says where the conversation is open (with `--window` it opens a window on it, a first prompt goes to it as a message) and exits 0; the wrapper attaches to it. A new conversation in a folder that has a live session still opens «X-2».
- **`sessions[].duplicate_of`** (since 1.37, now with one rule shared by `supervisor sessions --json`): the short name of the session this one duplicates, absent otherwise. Two live sessions with the same conversation (same host, same `session_id`): the one keeping the right name for its folder stays, then the attached one, then the first opened; the other is the duplicate. «X-N» in the folder of a live «X» on the same host is a duplicate of X, whatever its conversation.
- **op `close_duplicate`** `{arg: name}`: closes at once, as «Chiudi subito» (no handoff: the conversation stays in the original), a session that is a duplicate now. Refused, with the reason in `text`: no such session, not a duplicate, the right name for its folder, open in a window at the PC (closed from there). The usual cmd-result; ok «chiuso il doppione «X-2»; resta «X»». It sits outside `OPS`, like the root ops: always accepted, offered at the end of `/state.ops` only while some session has `duplicate_of`, so `/state.ops` does not change without a duplicate.
- **An ok in the box of a former peer name.** A session renamed in tmux keeps its peer name until its next start, and the person's messages land in that name's box: `task approve --inbox` now accepts, from a session in tmux, a record addressed to a name that Claude Code's registry gives to an ancestor claude process of the caller.
- Fixture: `duplicate-sample.json` (two sessions as `/state` publishes them, one with `duplicate_of`; the op in `cmds`; an ok and two refusals in `results`).
- Test: `tests/sessions-duplicate-verify.py` (SD1-SD6).

Contract 1.175 (09/12/2026, asked by the maintainer from the web app at 10:44: «the links from supervisor must not open with the chrome supervisor account, but with mine»; task supervisor-link-pc-09-12). Additive, `v` stays 1. On the PC the app runs in a Chrome profile of its own, without the person's account, and Chrome opens a link in the profile of its window. The PC's default browser (`xdg-open`) is the person's.

- **`relay.pc_devices`**: the uids of the paired devices that are windows of the app on this PC (config, a list; empty by default). **`/state.pc_devices`**, only when not empty: those uids. An app that finds its own uid there is on the PC.
- **op `open_url`** `{arg: address}`: the relay opens the address with `relay.open_url_cmd` (default `xdg-open`, `open` on macOS), the address as its only argument, untouched, never through a shell, detached; the display of the desktop is added when the daemon has none. Accepted only from a device of `relay.pc_devices` (the command's `uid`), only a whole `http` or `https` address with a host, without spaces, control characters or credentials, at most 2048 characters. The usual cmd-result: ok «aperto nel browser del PC: <host>»; refusals with the reason in `text`.
- **Outside `OPS`**, like the root ops and `close_duplicate`: always accepted, offered at the end of `/state.ops` only with `relay.pc_devices`, so `/state.ops` does not change without it.
- The app, in its PC window, sends external links (`http`, `https`) with `open_url` instead of opening them itself; on a refusal it opens them as before. Links of the app itself stay in the app.
- Fixture: `open-url-sample.json` (`pc_devices` in the state, the op in `cmds`, an ok and two refusals in `results`).
- Test: `tests/link-pc-verify.py` (LP1-LP5).

Contract 1.176 (12/12/2026, asked by the maintainer from the phone on 11/12 at 21:40-21:48, design approved on 12/12 at 07:37; task supervisor-preferiti-12-12). Additive, `v` stays 1. Favourites, for a «Preferiti» section at the end of the app's «Sessioni»: folders, and groups (a parent folder whose subfolders are the client's matters).

- **Config `favorites`**: `[{"path": "<absolute>", "group": true|false}]`, in the order they were added. `supervisor fav add PATH [--group]` (idempotent; `--group` on an entry already there makes it a group), `fav remove PATH`, `fav list [--json]`. The path counts real (`realpath`): inside `workspace.root` or refused (exit 2), so a link leading out stays out; a folder that does not exist is refused too.
- **`/state.favorites`**, only when there is at least one: `[{path, name, group, open, session, missing, children}]`. `open`/`session`: a live session runs in that folder, and its tmux name (the attached one first). `missing: true` when the folder is gone (then `children: []`). With `group: true`, `children` are the direct subfolders, without hidden ones, `_archivio` and `workspace.excluded_dirs`, from the most recent (the latest mtime of the folder and its direct entries), at most 60, each `{path, name, open, session}`. `fit_state` does not cut it, like `feedback`. `supervisor fav list --json` prints the same object.
- **ops `fav_add`** `{arg: "<absolute path>", group: bool}` and **`fav_remove`** `{arg: "<absolute path>"}` (the format agreed with supervisor-app): the rules of `supervisor fav`, only the `favorites` key of the user config is written; the usual cmd-result, refusals (empty or non-string `arg`, `group` not a boolean, outside the workspace, no such folder, not a favourite) with the reason in `text`. Outside `OPS`, always accepted and always offered, right after the `OPS` in `/state.ops` (the ops that depend on something stay at the end).
- **op `project_new`** also takes a favourite group as the parent folder («Nuova pratica» in the group's sheet), with the same name rules and the same confirmation.
- `sessions[].project` stays relative to `workspace.root` while `favorites[].path` is absolute: a closed session of a favourite is the one whose `project` the path ends with (`path.endsWith("/" + project)`).
- Fixture: `favorites-sample.json` (a folder with its session open, a group with three children, a folder gone).
- Test: `tests/fav-verify.py` (F1-F10).

Contract 1.177 (12/12/2026, asked by the maintainer from the phone on 11/12 at 21:36-22:32, design of the restricted access with a QR code approved on 12/12 at 07:37; task supervisor-ospite-relay-12-12). Additive, `v` stays 1. From a folder the maintainer makes an invite; whoever scans it gets a key, a channel and a notification topic of their own, where the relay writes only that folder and accepts only a closed list of ops. The maintainer's key (`<relay.dir>/key`), `/allowed`, `devices.json` and `relay.fcm_topic` never change for a guest, and a guest is never in `/allowed`.

- **Invite**: the QR of `pair-qr.json` with `m: "guest"`, `g` = the guest's id (gid, 22 characters) and `f.t` = `g-<gid>`, the guest's FCM topic; `e` = 10 minutes after it was made. `/pair/<i>` carries `mode: "guest"`. Same handshake (X25519 + HKDF, `check` on `i`); the confirmation `/pair/<i>/ok` is `{host, check, key, gid}`, `key` the guest's own random 32-byte key sealed with the derived key, as `pair-add`. One use: after a pairing the node and the PC's private key are gone. An invite past its 10 minutes is deleted unpaired.
- **The guest's channel**: `g/<gid>/allowed/<uid>` (written only by the PC), `g/<gid>/state`, `g/<gid>/events/<key>`, `g/<gid>/result/<cid>`, `g/<gid>/share/<id>` (attachments, as `/share`), `g/<gid>/file/<id>` (files, as `/file`), `g/<gid>/seen/<uid>`; commands in **`gcmd/<gid>/<cid>`**. Everything sealed with the guest's key. Rules: readable and writable only by a uid in `g/<gid>/allowed` (`database.rules.json`, `RULES` of `relay setup`).
- **`g/<gid>/state`**: `{v, ts, host, published_at, sessions, projects, suggestions, attention, share, ops, guest}`. `sessions`: the rows whose folder (the live session's `cwd`) is the shared folder or below it, with only `id, name, account, project, state, since, turn_started, tool, tool_note, question, outcome, model, effort, context, icon, color, suggestion, fallback` (never `link`, `handoff`, `advice`, `heads_up`, `changes`, `next`); `projects`: those under the folder, `{path, name, last_used}`; `suggestions` and `attention` of those sessions; `ops` = `GUEST_OPS`; `guest` = `{name, folder (its last component), settings: {new_sessions, new_pratiche, past, expires}, usage: {pct, cap, at_cap, near}, expired}`. Events come from the diff of the guest's own states (none on the first); the wake-up goes to `g-<gid>` with only `kind, session, ts, key`.
- **`GUEST_OPS`**: `prompt`, `report` (attachments from `g/<gid>/share`), `answer`, `elicit`, `launch`, `reopen`, `close`, `interrupt`, `transcript`, `last`, `file` (into `g/<gid>/file`), `projects`, `project_new`, `suggestion`, `works` (1.184), and **`conversations`** (new): the past conversations of the folder, `text` = JSON `[{id, cwd, folder, at, title}]`, the most recent first, at most 100. Every other op is refused (`op X not allowed`) and logged with op and gid, never the content.
- **The folder is the limit**, counted real (`realpath`): a `session` whose folder is outside, a `launch`/`file` path or a `project_new` parent outside, a `..`, an absolute path elsewhere, a link leading out → «Fuori dalla cartella di questo accesso.». `suggestion` only for the heads-up notes of its own sessions. `close` only the session named.
- **The guest's own steps**: `launch` and `project_new` (same shape as the maintainer's: `arg` the parent, the folder by default, `text` the name, `confirm`) start the session in the restricted profile (`--account <restricted>`); `reopen` (`arg` = a conversation id from `conversations`, or `session` = a session closed from the app) and a `prompt`/`report` to a full session of the maintainer go through `cm-guest.py swap … --to limited` first (0.8.254): same conversation, restricted; with the maintainer in the middle of a turn the answer is «Ci sta lavorando chi ti ha dato l'accesso: riprova fra poco.» and nothing is sent. `answer`/`elicit` to a question of a full session are refused the same way. The prompt starts with «Da <name>, dall'app con l'accesso limitato a questa cartella:».
- **Settings** (`share_create`, `share_set`): `quota_week` (1-100 or null), `at_cap` (`avviso`|`stop`), `new_sessions`, `new_pratiche`, `past` (booleans), `expires` (null or `YYYY-MM-DD`, valid to 23:59:59 local time), `alerts` (subset of `["apertura", "tetto"]`). Defaults: no cap, `avviso`, everything allowed, no expiry, both alerts. Past the expiry every command is refused; at the cap with `stop`, `prompt`, `report`, `launch` and `reopen` are refused (the turn under way finishes). `usage.pct` = the weekly % of the account the restricted profile is logged into (`accounts.<restricted>.quota_of`, by default the account of `workspace.root`) × the guest folder's token-equivalents in the restricted profile ÷ (that account's + the whole profile's) since the weekly reset; null while not known.
- **`/state.sessions[].guest`** (the maintainer's state only): the share's name when the session's folder is a shared folder or below it; with `account` = the restricted account it gives the guests' sessions their label in his app (design §6). Never in a guest's state.
- **Alerts to the maintainer**, on his own channel and topic as events of kind `guest`: a session opened (`launch`, `project_new`, `reopen`) and, once a week, close to the cap (80%) and at the cap.
- **The maintainer's ops** (outside `OPS`, offered in `/state.ops` after `fav_add`/`fav_remove`; refused in a guest's channel): **`share_create`** `{arg: folder, text: name, settings}` → `text` = JSON `{invite: {qr, expires_at}}` (the daemon watches the invite); **`shares`** → JSON `[{name, folder, since, last_used, week_pct, settings, devices: [{uid, name, paired_at}], invite_open}]`; **`share_set`** `{text: name, settings}`; **`share_revoke`** `{text: name}`: `g/<gid>` and `gcmd/<gid>` deleted, the key gone, the entry removed; the guest's app reads nothing from then on, and a command already queued is not run.
- CLI: `supervisor share <folder> --name NAME [settings]` (draws the QR and waits: exit 0 paired, 3 expired), `share list [--json]`, `share set NAME [settings]`, `share revoke NAME`, `share selftest relay [--json]`.
- Registry `<state_dir>/shares.json` `{"shares": [{name, folder, gid, created_at, last_used, settings, devices}]}`, the one `cm-guest.shares()` reads; secrets in `<relay.dir>/guests/<gid>/` (0700).
- Fixture: `guest-sample.json` (QR, confirmation, state, guest commands and results, the maintainer's share ops).
- Test: `tests/guest-relay-verify.py` (G-R1…G-R9); self-test `supervisor share selftest relay`.

Contract 1.178 (15/12/2026, asked by supervisor-app for the new affectUI home, ok of the maintainer via the master on 15/12 at 18:00). Additive, `v` stays 1. Two numbers the home needs: each session's share of the weekly quota (the fleet cards) and fable-director's recent budgets (the Token Budget tile).

- **`/state.sessions[].w7_share`**: the points of its account's weekly quota (`quota.<account>.w7`, same window: from the weekly reset) used by this session, its subagents included, one decimal. It comes from the same reading of the transcripts as `w7_origins` and uses the same proportion (the session's eq over the eq of the three origins), so the shares of an account's sessions add up to about `w7` (less the rounding of many small ones). `0.0` for a session of this PC with nothing since the reset. Absent = null: the reading not finished (no `w7_origins` either), a session on another host (its transcripts are not here), an account without `w7_origins`. Always points of quota, never money.
- **`quota.<account>.w7_origins`**: unchanged. Its three entries are already scaled to `w7` and add up to it, less the rounding: «w7 minus the three» is not a remainder of its own but rounding noise. What the transcripts here do not see (claude.ai on the web, other hosts, folders out of scope) is spread over the three.
- **op `fd_runs`** (no `arg`), a passive read, never in `/state`: `{at, available, gate: {warn: 2, block: 3}, runs}`, the last 30 budgets closed in fable-director's telemetry (`~/.claude/fable-director/telemetry.db`, one for every account, opened read-only), oldest first. Each run: `id` (the event's), `at` (closed, epoch), `session`, `task`, `type`, `outcome` (`ok`|`flagged`|`abandoned`), `budget_out` and `budget_in` (the estimate), `used_out` and `used_in` (the Stop hook's measure: fresh input, without cache reads), `ratio` = `used_out / budget_out` (what the gate compares with `gate.warn` and `gate.block`), `tokens_eq`, `models` (the model ids in the run, the most read from the cache first). A budget closed without the Stop hook's measure has `used_*`, `ratio` and `tokens_eq` null and `models` empty: «senza misura». The telemetry keeps no budget in eq and no single model per run. Without fable-director: `available` false and `runs` empty. Outside `OPS`, always accepted and offered, in `/state.ops` after the share ops.
- Fixtures: `w7-share-sample.json` (an account's `w7`/`w7_origins` and three sessions: with a share, with `0.0`, on another host without it), `fd-runs-sample.json` (one run measured, one without measure).
- Test: `tests/w7-share-verify.py` (W1-W3), `tests/quota-verify.py` Q6-Q7 (per session), `tests/kpi-verify.py` K8, `tests/relay-verify.py` R18 and R94b.

Contract 1.179 (16/12/2026, asked by supervisor-app for the app's «Handoff» view, ok of the maintainer via the master on 16/12, «ordine A»). Additive, `v` stays 1. For a session, its exchanges with the other sessions (`supervisor talk` and SendMessage, sent and received), each with the outcome of the turn that received it.

- **Source**: supervisor's inbox (`<state_dir>/inbox`), 7 days. `talk` was already there (origin `session`). From 1.179 the UserPromptSubmit hook also records every `<cross-session-message>` a session receives (SendMessage) in its box, origin `peer`, delivered, `via: send`, the sender from `from-name`, with the receiver's folder and `to_sid` (its session id); a message already in the box as a recent `talk` with the same text is not recorded twice. No history before the release. A `peer` record is never an ok (`task ok --inbox` takes only `relay` and `terminal`).
- **Automatic messages are left out**: `talk` from a process outside tmux (the daemon, cron, supervisor's tools) signs with `talk.from_name`, like the session «supervisor»; from 1.179 its record carries `sender_kind: system`, like the copies of a needs-you to the master, `pin` and `offload`. Records written before are left out when signed with that name, by `pin` or `supervisor offload`, or delivered `silent` (the needs-you copies); for 7 days a few real talks of the session «supervisor» are missing too. The phone's messages (origin `relay`) are not exchanges.
- **op `handoffs`** (`session` = the session's name), a passive read, never in `/state`: `{at, session, items}`, newest first, at most 30, the last 7 days. Each item: `id`, `from`, `to` (session names), `at` (sent, epoch), `via` (`talk`|`send`), `status` (`delivered`|`pending`|`expired`|`cancelled`; a send is always `delivered`), `text` (one line, up to 300 characters), `files` (`[{name, path}]`, the absolute or `~/` paths the text cites, at most 5; empty if none), `outcome`: the receiver's first turn end after delivery (by `to_sid` when the record has it, otherwise by folder), `{line, type, at}` with `line` the text of the «Esito:» line (null without one) and `type` the key of the «Tipo:» line as in `sessions[].outcome.tipo` (1.152: `shipped`|`done`|`waiting`|`running`|`answer`|`problem`, null without one); null when not delivered or no turn ended yet. Without `session`: ok false. Outside `OPS`, always accepted and offered, in `/state.ops` right after `fd_runs`.
- **`/state.sessions[].handoffs_n`**: how many exchanges the session had in the window (the ones the op lists); absent = 0.
- Fixture: `handoffs-sample.json` (master → session with a file and its outcome, session → master by send without outcome).
- Test: `tests/handoffs-verify.py` (HF1-HF8), `tests/relay-verify.py` R18 and R94c, `tests/fav-verify.py` F8, `tests/guest-relay-verify.py` G-R5.

Contract 1.180 (22/12/2026, asked by the master for supervisor-app's task app-richiesta-in-vista-22-12, after the maintainer missed a fingerprint request that lasted two minutes, at the PC and in the right chat). Additive, `v` stays 1. A request for the person can be urgent.

- **`supervisor needs-you "<what>" --now`**: for what is gone in a minute or two (a fingerprint, a passkey, a code, a key). It goes with every other option (`--until`, `--expires 2m`, `--task`, `--session`).
- **`/state.sessions[].needs_you.urgent: true`** and **`/state.attention[].urgent: true`** on the item of kind `needs_you`; absent = not urgent.
- **Event `needs_you`**: `urgent: true`, and never `quiet`, also when the session is `at_pc`. Its FCM data message carries `urgent: "1"` and no `quiet`. The other events of that session stay quiet as before.
- Fixture: `needs-you-urgent-sample.json` (`session_needs_you`, `attention`, `event`, `fcm`).
- Test: `tests/urgente-verify.py` (UR1-UR5).

Contract 1.181 (22/12/2026, asked by the master after the maintainer could not answer a permission from the web app). Additive, `v` stays 1. A permission that expires by itself, and a dialog that cannot be read.

- **`/state.sessions[].question.expires_at`** (epoch) and **`urgent: true`**: Claude Code shows «will automatically block this request in m:ss» and blocks it at that time. Read from the screen and kept still between two readings. Absent = no countdown. Same two fields on the `/state.attention[]` item of kind `question`.
- **Event `question`**: `urgent: true` and never `quiet` with a countdown, `urgent: "1"` in its FCM data. If the countdown appears after the question was announced, the event is sent once more with the same `ref`.
- **`question.unreadable: true`** (also on the attention item): the session waits, but supervisor does not recognize the dialog on its screen, so `options` is empty and the op `answer` returns ok false with the same sentence as `question.text`. The app should show that text and no answer buttons. Never in the first 6 seconds, while the dialog is still being drawn.
- `question.foot` has `type` also for «Type something else» (Claude Code 2.1.355), which no longer offers «Chat about this».
- `question.body` includes the reason of the prompt; when the command is taller than the screen, its beginning comes from the hook.
- Test: `tests/dialoghi-2355-verify.py` (DR1-DR6), `tests/dialogo-vero-verify.py` (DV1-DV5, the installed Claude Code).

Contract 1.182 (24/12/2026, asked by the master after an ok on a card with `--also` did not reach the declared task, agreed with supervisor-app). Additive, `v` stays 1, except the shape of `also` in `attese` and `attesa`, which no app read until now.

- **`attese`/`attesa`: `also`** is `[{task, short, title}]` (it was the bare ids), null when the card declares none. The app shows the list, and only then sends `also: [id…]` with op `approve`, with or without `choice`. `actions[].cmd` does not carry it: an app that sends the button as it is, without having shown the list, still approves the parent only. `/state.approvals[].also` stays `[{task, short}]`.
- **An ok without the list** on a card that has one: the go to the session names the tasks it does not cover («questo ok NON vale per …»), so the session asks for theirs at once instead of finding out from the guard.
- **The go to the session and the line to the master** carry a choice only if the answer they report has one. A yes on a card without options used to carry the choice of an earlier card of the same task.
- **op `suggestion`, `action: accept`** on an item of kind `choice` returns ok false with its options, and the item stays: use `choose`. It used to send the prompt with `{choice}` still in it.
- Fixture: `attese-rd-sample.json`, regenerated: its ok card has `also`.
- Test: `tests/schede-ok-verify.py` (SK1-SK7), `tests/riallineamento-dati-verify.py` RD6.

A choice from a session with no task (26/12/2026, asked by the master after the maintainer found the same images in «For you» and in «Results», each with its own «Seen», and no button to choose). The contract stays 1.182: no field is new.

- **`supervisor scelta "<question>" --option … --consigliata N --consiglio T`** opens an item of `attese` with `kind: choice`, in the shape it already has (`options[].files`, `files`, `advice`, `actions`). Its `task` is a small task of the registry (`scelta-<session>-…`, type `scelta-rapida`) that lives as long as the card: `approve` with `choice` closes it, `approval_close` cancels it, `approval_redo` leaves it to the session's next round, in the same card. It never becomes `approved`, so it does not open a push, and it is not counted among the tasks closed.
- **The answer** (`approve`, `approval_redo`, `approval_close` on such an item) reaches the session as a message of the person, with the prefix of the device; the master is told only when the session did not get it.
- **`results`: an answer marks its images as seen.** When the person answers a request (ok, choice, test, pause; from the phone, the watch, the web app or the chat), the deliveries whose files were all in that request leave `/state.results`, with their earlier versions. With no declared file, the ones of the message that asked count, as in op `attesa`. A delivery with a file the request did not show stays. A standing ok marks nothing. `result_seen` never closes a request.
- Test: `tests/scelta-immagini-verify.py` (SI1-SI9).

Op `results` past 60 KB (26/12/2026, asked by supervisor-app): the works already seen leave first, from the oldest, and the unseen ones only if that is not enough. An unseen work beyond the ten of `/state.results` was counted in `n_unseen` and could not be reached. No field is new. Test: `tests/results-verify.py` VW5, VW6.

A choice from a session on another host (26/12/2026, supervisor-scelta-win-26-12), where the CLI is missing. The session writes this in its answer, outside a code fence, with absolute paths of its host (2 to 4 options; the text and the file of an option, and the `File:` line, are optional):

    Scelta per l'utente: Quale icona?
    - A | tonda | D:\lavoro\a.png
    - B | quadrata | D:\lavoro\b.png
    Consigliata: B | si distingue dalle altre
    File: D:\lavoro\tutte.png

In English: `Choice for the user:`, `Recommended:`, `Files:`. The round of the hosts opens the same `choice` item within a couple of minutes, with copies of the files kept here as long as the card; after «None, redo» the next block of the session is the new round of the same card. The answer marks as seen the delivery with the paths of that host. A block with a missing file or a wrong shape goes back to the session with the reason. A private session's block is ignored. Test: `tests/scelta-win-verify.py`.

A test keeps its item from build to build (26/12/2026, supervisor-prova-nuova-build-26-12). The `id`, `link` and `at` of a `prova` item, and the `wid` in `prove`, stay the same when a new build carries the test or the session registers it again (same place and same steps, versions aside); `build`, `tests` and `answer.arg` are those of the new build, and `state.attese.rev` changes with them. So no `attention_closed` and no second reminder. A different test, or the same one after a «ko», is a new item. `attesa` with the id of an earlier row answers with the open item of that task and `replaced_from`. Same shape, no new field. Test: `tests/prova-nuova-build-verify.py`.

Contract 1.183 (26/12/2026, asked by the master for a panel on the PC's desktop, supervisor-etichetta-pc-26-12). Additive, `v` stays 1: a new value of `device`, no new field.

- **`device: "pc"`** on a command is a panel on this PC's desktop that talks to the local API (`POST /api/cmd`). A prompt reaches the session as «Dall'utente via PC.» («From the user via the PC.») with the same instructions as the other devices. An ok, a choice or the outcome of a test from there is a touch like the others, and the registry writes «dal PC» («from the PC») next to it.
- **Local API**: without `by`, a command with `device: "pc"` is signed `pc`. Without `device` everything stays `web`, as before.
- **`transcript`, `/tail/<id>`, `timeline`, the night report**: such a message has origin `panel`. `pc` keeps meaning what was typed in the terminal. An app that does not know `panel` shows the message with no origin.
- **`supervisor quota --master`** counts these prompts as «pannello PC», apart from «web app».
- Fixture: `cmd-result-sample.json`, one more pair at the end (`…1830`, a prompt with `device: "pc"`).
- Test: `tests/etichetta-pc-verify.py` (PC1-PC6), `tests/relay-verify.py` R19 and R30 (1.183).

Sessions that fell together (27/12/2026, supervisor-tmux-caduto-27-12). The contract stays 1.183: no field and no kind is new. When the tmux server goes down with the PC on, the guard reopens the sessions and sends one event `reminder`, with `ref` `crash:<id>`, `session` null and a `title` that says it all («Sessioni cadute alle 04:08, riaperte: 4 su 4»; «… riaperte: 2 su 4. Mancano: …»; «Sessioni cadute di nuovo alle …, non riaperte»), because the phone shows only the title of this kind. `quiet` is true in `tasks.quiet_hours` when all of them are back. The `ref` is not a suggestion's id. Test: `tests/tmux-caduto-verify.py`.

Two answers that change, no field and no kind (27/12/2026, supervisor-observe-27-12; the contract stays 1.183). Op `root_approva` on a request already approved (`in_esecuzione` or `finita`) is ok with «già approvata: <session> (<id8>)», without calling the service: the app may send it again after a lost reply. A permission `question` that Claude Code closed by itself leaves the state within a few seconds of the result written in the transcript; before, it stayed until the next tool call. Test: `tests/observe-27-12-verify.py`.

Contract 1.184 (27/12/2026, asked by the master for supervisor-app's task app-lavori-per-aree-27-12, supervisor-lavori-per-aree-27-12). Additive, `v` stays 1. All the works of a session, by area, with the queue and the files of each one.

- **op `works`** (`arg` = the session's name), a passive read, never in `/state`; the same object as `supervisor task works SESSION --json`. It answers for a live session, a closed one and one on another host; without a name, ok false. A guest gets it for the sessions of the shared folder only.

      {"at": 1798390000, "session": "orbit-docs",
       "counts": {"done": 46, "now": 1, "queued": 15, "waiting": 1, "failed": 0},
       "areas": [{"name": "Search", "done": 10, "now": 0, "queued": 1, "waiting": 0, "failed": 0}],
       "works": [{"id": "orbit-index-26-12", "area": "Search", "short": "Index in one pass",
                  "text": "the search answers while the index is being built",
                  "state": "queued", "place": 1, "at": null, "since": null, "waits": null, "chat_at": null,
                  "files": [{"id": "0123456789abcdef", "kind": "video", "duration_s": 15.0, "seen": true}]}],
       "files_total": 246, "more": false}

- **A work** is a task of the registry with that session, without the quick choices (`scelta-rapida`), the cancelled and the superseded ones, plus the works recovered from before the registry (`id` starts with `past-`, `text` null). `short` as in 1.79, `text` = `outcome.expected`, null without one.
- **`state`**: `done` (closed green); `now` (started, not paused, waits for nobody); `queued` (open, not started, or put back in the queue: a pause without `--waits`, or a stand by); `waiting` (an open card, a test to do, a pause `--waits person` or `external`), also when the registry says `running`; `failed` (no attempts left).
- **`place`**: 1, 2, 3… among the `queued` ones, one queue per session across the areas, no gaps; null in the other states. **`at`** (epoch, seconds): when it closed, `done` and `failed` only; a recovered work has only a day, so its time is the one of its last file of that day, otherwise 12:00. **`since`** (epoch): `now` only, since it was started or taken up again.
- **`waits`**, `waiting` only: `{on, who, until, text}`. `on` is `person` or `external` (a fact or a date); `who` is who waits, the session, as in `commitments[].waits`; `until` an epoch in seconds (`task pause --recheck`), null without a date; `text` what it waits for, one line, at most 200 characters. Amber is for `on: person` only.
- **`chat_at`** (epoch or null): where «Open in chat» goes, asked as `transcript` with `n:at=<chat_at>`. The closing for `done` and `failed`, the start for `now`, the question for `waiting`. Null = no button: a queued or recovered work, or one older than the 7 days the chat goes back.
- **`files[]`**, oldest first: `id` is the one of `results`, `result_seen` and `thumb`; `kind` and `duration_s` as there; `seen` false only on the ones that `n_unseen` counts (the last version of a work not seen yet). `files_total`: the deliveries of the session, with or without a work.
- **Order of `works`**: done (oldest first), now, queued by place, waiting, failed. Past 60 KB the oldest done leave first, `more: true`; `counts`, `areas` and `files_total` stay whole. The open works are all there.
- **`areas`** in their order, only those with works; `Altro` («Other») last, for the works without one. Under six works, or when no work has an area, `areas` is `[]` and every `works[].area` is null: a plain list.
- **`/state.sessions[].works_rev`**: 8 hex characters that change when the answer of `works` changes (state, queue, area, files, seen). Absent = nothing to show: no work and no file. Whether supervisor has the op is in `/state.ops`.
- **op `transcript` takes `n:at=<epoch>`**: like `n:around=`, around the first entry from that time on; `anchor` is its id. A time before the oldest conversation that the chat reaches: ok false.
- **op `results` takes an `arg`**; without it the answer is the one of before. `session=<name>`: only the groups with deliveries of that session, same shape; `n_unseen` counts those. Past 60 KB the oldest groups leave, `more: true`, and `next` is the `at` to ask from: `session=<name>&before=<next>`. `id=<id>`: that delivery alone, in one group with one item, ok false if it is not in the index.
- **Which work a file belongs to**: the one that was `now` when it was sent (the last started, with more than one); sent within 10 minutes after a work closed or stopped to wait for the person, with no other one started, that work; otherwise none. Computed from the steps of the registry, also for old deliveries; `supervisor task work-file` corrects it.
- The command has no limit of size: only the op cuts the oldest done.
- Fixture: `works-sample.json` (`with_areas`, `under_six`, `no_works`, and a `session_row` with `works_rev`).
- Test: `tests/lavori-per-aree-verify.py` (LA1-LA12), `tests/fav-verify.py` F8, `tests/relay-verify.py` R18, `tests/guest-relay-verify.py` G-R4.

Contract 1.185 (27/12/2026, task supervisor-uscita-dopo-ok-27-12, the maintainer's choice of 19:20: after «Publish» the app says how far each exit is). Additive, `v` stays 1.

- **`state.exits`**: `[{task, short, session, ok_at, state, end, items: [{name, state, at, url}]}]`, the last ok first, at most 6; absent when nothing is going out. One entry for each card that says where it goes (`task wait-ok --where`, not «-») and got its ok.
- **`items`**: one for each exit. `name`: `sito` for the workflow «Deploy web», `telefono` for «Build Android APKs» (website, phone in English), otherwise the name of the workflow, or `release <tag>`. `state`: `run`, `ok`, `ko` (a run cancelled with no other one after it is `ko`). `at`: when it started while it runs, when it ended after. `url`: the page of the run or of the release, or null. `why`, only on a `ko` and only when GitHub says it: the name of the first step that failed, as the workflow calls it («Unit tests»).
- **`state`** of the entry: `wait` (the ok is there, nothing pushed yet, `items` empty), `run`, `ko` (one failed and none is running), `ok` (all done, `end` is the time of the last; null in the other cases).
- **How long**: born with the ok; `wait` for at most two hours, or until its task is closed; `ok` for 10 minutes after `end`; `ko` stays, at most 7 days. A second attempt goes on in the same entry: of each workflow the last run counts, so an exit already done stays done. After a good end, the commit of another work does not reopen it.
- **Which runs**: those of GitHub created after the ok, from a push, a release, a manual start or another workflow, on a commit that contains one that names the task. How many exits there will be is not known before the runs start: `items` can grow.
- **Light**: `gh` at most once a minute for each project, only after the push and only while an entry is there; one more reading for a run that failed, once; the ones that ended are remembered in `<relay.dir>/exits-over.json`. A repository on another host has no entry.
- Fixture: `exits-sample.json` (`wait`, `run`, `ko`, `ok`). Test: `tests/uscita-dopo-ok-verify.py` (UO1-UO8).

Contract 1.186 (27/12/2026, task supervisor-miniature-filmati-27-12, the maintainer from the phone at 20:09: the images inside every finished work of «Works»; many works have only a video). Additive, `v` stays 1.

- **Op `thumb` of a video** (mp4, webm, mov, m4v, mkv): `kind: image` with the same keys and limits as the others (at most 480 px wide and 960 high, under 30 KB). The frame is the one at a third of the length; if it is black, the first that is not among a half, two thirds, a sixth, five sixths and the start; if all are black, the lightest. Without ffmpeg: `none` with `why: no_tool`. ▶ and the length are drawn by the app (`duration_s`).
- **Op `thumb` of an HTML draft**: the image that goes with it, never a rendering of the page. The first image of the same delivery; without one, the nearest in time that the same session delivered within two minutes, because a draft and its image usually go out as two deliveries a second apart. Without one: `none` with `why: type`, as before. `path` stays the one of the draft.
- **`width` is at most 480**, it was 240: two per row on a phone are almost 490 pixels. The limit of 30 KB stays: a heavy image goes down in quality, then in width (400, 320, 240). The previews already kept are made again, at the next request or by the scan, only if their file is still there: those of a file that is gone stay 240 wide. PDF and office pages are 480 wide too: before, 240 was their longer side.
- An image taller than twice its width gives its top, 480×960: squeezed whole, a very long page became 15 px wide.
- An animated image (gif, webp) gives the frame at a third too: the first one is often empty.
- The previews kept as `type` by an older version are made again by themselves, and a draft's when its image arrives: a client that kept a `none` asks again with its `etag`.
- **A file that is gone keeps its preview**: `thumb` gives the `image` or `text` already made and never writes `none` over it. `none` with `why: missing` only when there was none. The same for a draft whose image is gone.
- The results scan prepares the videos too, at most three previews per round, with `nice`; and for a day also the deliveries already seen, because one opened from the phone before the scan never got its preview. Older ones are made at the first request, a video in less than a second.
- Test: `tests/thumb-verify.py` (TH10-TH17).

Contract 1.187 (27/12/2026, task supervisor-miniatura-grande-27-12, the maintainer's choice of the grid for «Works», 21:13: the work in progress and an open area have a large picture). Additive, `v` stays 1.

- **Op `thumb` with `arg` = `<id>:cover`**: the same answer plus `size: "cover"`, for the large picture. At most 1080 px wide and 1080 high, cut from the top, never enlarged, under 60 KB: a heavy one goes down in quality, then in width (900, 720, 540). `mime` is `image/webp`, or `image/jpeg` where the computer cannot write WebP: read it, do not assume it. Without `:cover` nothing changes, and there is no `size`.
- The same sources as the small one: images, the first page of PDF and office documents, a frame of a video, the image that goes with an HTML draft. `text` and `none` come as in the small one, with `size` too.
- **Only on request**: the results scan makes none. Its own files, in `<relay.dir>/covers`, and its own `etag`; the small one is never touched. A file that is gone keeps the cover already made, otherwise `none` with `why: missing`: the client stays on the small one, which may still be there.
- An id not in the index, and any other suffix, is refused as before («result <id> not found»). So does a relay before 1.187 with `:cover`: the client stays on the small one.
- Test: `tests/thumb-verify.py` (TH18-TH19).

Contract 1.188 (28/12/2026, task supervisor-lavori-insieme-28-12, the maintainer's choice of 13:09: «Works» of the home becomes the view of all the sessions together). Additive, `v` stays 1.

- **op `works_all`** (no `arg`), a passive read, never in `/state`; the same object as `supervisor task works --all --json`. In `/state.ops` right after `works`. A guest does not have it.

      {"at": 1798460000, "rev": "0a1b2c3d", "yesterday": 24, "more": false,
       "sessions": [{"session": "stu-atlas-shop", "name": "atlas-shop", "works": [], "cover": {"id": "0123456789abcdef", "kind": "image"}}]}

- **`sessions[]`**, by name: those with at least one work that is open or that was closed today (`done` or `failed`, from midnight, local time). `works` has only those works, each one as in op `works`. A session that is closed or on another host is there too: whether it is open, still or at work is in `/state.sessions[]`.
- **`session`** is the name in the registry, the one to give to op `works`; **`name`** is the same without the prefix of the account, as in `/state.sessions[].name`.
- **`cover`**: `{id, kind}`, the last picture of the last `done` work that has one, also of days before; the `id` is for `thumb`, the `kind` one of `image`, `mockup`, `video`. Only a file with a preview, already made or that can be made. Absent when no finished work of the session has one: a picture sent outside a work is not a cover.
- **`yesterday`**: how many works were `done` the day before, in every session.
- **`more`**: true past 60 KB: the works in the queue lose their `text` (null), from the end of the queue. No work leaves. The command has no limit.
- **`/state.works_all_rev`**: the `rev` of the answer, 8 hex characters; it changes only when the answer changes (`at` apart), at midnight too. Absent when it could not be read. The answer can be a few seconds newer than the state: a client keeps the rev of the state it had when it asked, not the one inside the answer.
- **Two fields of a work, here and in op `works`**, absent when they do not hold; `works_rev` changes with them. **`checking`** (epoch): since when the check of the work is running, whoever started it (`task done`, `task check`, the round of the relay). **`night`**: true when the work is in the queue of the night: the task given to `supervisor night add --task ID`, otherwise the only open task that the text of the job names; a job that names two says nothing.
- Light: read again only when the registry, the deliveries, the checks running, the queue of the night or the day change.
- Fixture: `works-all-sample.json` (`answer`, `state`). Test: `tests/lavori-insieme-verify.py` (LI1-LI7), `tests/fav-verify.py` F8, `tests/relay-verify.py` R18.

Contract 1.189 (28/12/2026, asked by the maintainer from the web app at 15:03: a root command is confirmed only on the device that can sign it, the others say where; task supervisor-root-dispositivo-28-12). Additive, `v` stays 1. The service approva-root holds one key and does not say whose it is.

- **`/state.root_device`** `{id, name, kind, since}`: the paired device that holds the key. `id` is its uid, the one in `devices[].uid`; `name` and `kind` as in `devices`; `since` (epoch) when it became the holder, kept while it stays the same. Two proofs, the later one holds: a `root_approva` that the service accepted, a registration confirmed in the root terminal (`root_registra`, then `confermata`; the relay asks the service by itself if the app was closed before). An answer «già approvata» is not a proof.
- **Null** when it is not known, when the device is no longer paired, when the key was removed (seen at the next request), when the signature came without a uid, when the service is not there. Absent: a relay before 1.189. With null or absent the app shows the card as before. `fit_state` never drops it.
- **Event `root_request`**: `root_device` `{id, name}`, absent when not known. Compare the `id`: two devices can have the same name.
- It is only a hint for the screen: any device may still send `root_approva`, and the service alone checks the signature.
- Fixture: `root-sample.json` (`root_device`, and the events). Test: `tests/root-verify.py` RT14.

Contract 1.190 (28/12/2026, task supervisor-monitor-fermi-28-12: a monitor with no value for 19 days still said «Settimana in crescita»). Additive, `v` stays 1.

- **The card of a monitor** (op `monitors`, with and without `arg`; `monitor list --json`, `monitor show --json`) gets **`stale`** (true or false, always there) and **`stale_since`** (the epoch of the last value, null when `stale` is false). Stopped = with `every` known («8h», «1d», «30m»), more than twice `every` since the last value, an hour at least, plus the tolerance `late` of a source that is late by itself (`supervisor monitor set ID --late 3d`, `0` removes it). The hours with the PC off or asleep do not count: the guard marks them (`monitors/acceso.json`). Never for a monitor with no `every`, with no value, or an example.
- **While it is stopped**: `status` is `watch`, `verdict` is supervisor's («Fermo dal 9/12, ultimo valore 165 utenti») with `verdict_at` null, `delta`, `delta_pct` and `delta_since` are null, `hits` is empty (the item of a threshold leaves «Board»). `value` and `series` stay. `/state.monitors.watch` counts it. An app that does not know the fields already shows the sentence.
- **The notice**: at its pass the guard runs the refresh command once, if there is one; at the next pass, with no new value, ONE item in `state.suggestions`: `kind: monitor`, `key: monitor-stale:<id>`, with `link`. It does not come back for the same stop, and leaves by itself when values are back.
- **`refresh.message`** of a run that exits 0 without writing anything begins with «nessun valore nuovo»; `state` stays `ok`.
- Fixture: `cmd-result-sample.json` …1310, …1311, …1320 (the two fields). Test: `tests/monitor-fermi-verify.py` (MF1-MF8).

Contract 1.191 (28/12/2026, task supervisor-rimisura-28-12: a closed task leaves a check with a date, and supervisor runs it again by itself). Additive, `v` stays 1.

- **`remeasure`** on a work of the ops `works` and `works_all`, absent when there is none: `[{at, label, state, before, value, measured_at}]`, by date. `at` (epoch) when it has to run; `label` a short name or null; `state` `waiting | held | broken | unmeasured`: it waits, it held (exit 0), it did not hold, the command did not start or timed out; `before` the last line printed when it was written, `value` the one of now, at most 200 characters, null while it waits; `measured_at` (epoch) or null, later than `at` when the PC was off. `works_rev` and `works_all_rev` change with it.
- It is a read: no op writes, moves or removes one. The command is written only from the CLI of this PC (`supervisor task remeasure`, `supervisor task done --remeasure`) and is in no answer.
- Test: `tests/rimisura-verify.py` (RM1-RM10).

Contract 1.192 (28/12/2026, task supervisor-ospite-elenco-28-12, reported by the maintainer: whoever enters a client's folder with the QR saw only the folder itself, not the pratiche in it). Same shape, `v` stays 1.

- **`projects` of a guest** (`g/<gid>/state` and the op `projects`, the same list): the shared folder first, then every folder right below it, by name, `{path, name, last_used}`; at most the 200 most recent. It no longer depends on the inventory of the PC. `last_used`: the last conversation in that folder in any account, null without one. Never a hidden folder, an excluded one (`workspace.excluded_dirs`, `_archivio`), a deeper one, nor a link that leads outside, to a hidden folder or back to the shared one.
- A new folder is in the next push, with no new pairing. The state leaves only when it changes, and a `last_used` that moves alone is not a change: it leaves with the next one.
- Test: `tests/guest-relay-verify.py` (G-R10).

Two fields that now arrive (28/12/2026, task supervisor-tool-note-tetto-22-12; no field is new, the contract stays 1.192). When the state is over its cap, `sessions[].tool_note` of a session at work (at most 120 characters) and `sessions[].question.body` (at most 600, while the question is open) leave last, and only if without them the state fits. A state with several live sessions is over the cap whatever is cut: there they stay. `commitments` is as before. Test: `tests/tetto-stato-verify.py`.

Contract 1.193 (28/12/2026, task supervisor-schede-urgenti-28-12, asked by the maintainer: a card can be urgent, for three reasons only, and its notice does not stop). Additive, `v` stays 1; a device that does not know the field shows a normal card.

- **`urgency`** `{reason, meanwhile, at}`: `reason` `falla` (an open security hole or exposed data), `fermo` (a site or a service down), `scadenza` (a deadline by today); `meanwhile` what happens until the person answers, in plain words, at most 90 characters; `at` (epoch) when the session marked it, later than the card's own date when the mark was put on an open card. Whoever asks writes it: nothing deduces it from the words.
- Where: on the `card` items of `state.attention` (absent when not urgent) and on the same item of `attese` (absent when not urgent; only ok and choice cards can have it). It never leaves the state over the cap. An urgent card is in `attention` also when its task is paused.
- **`attention_reminder` of an urgent card**: 1 hour after `at`, then every 3 hours from the last one, until the card is answered or no longer urgent; none in `tasks.quiet_hours`, one only when they end. The event has `urgent: true`, `urgency` and, as `body`, `meanwhile`; the wake-up has `urgent: "1"` with `ref` and `wid`. It is never `quiet`, also with the person at the PC. The other cards remind after 1 and 3 hours, as before.
- No op writes it: `task wait-ok … --urgente R --intanto T`, `task urgente ID R --intanto T`, `task urgente ID --togli` at the PC.
- Fixture: `tests/fixtures/relay/schede-urgenti-sample.json` (`attention`, `attese_urgency`, `event`, `fcm`). Test: `tests/schede-urgenti-verify.py` (SU1-SU8).

Contract 1.194 (28/12/2026, task supervisor-filmati-parole-28-12, asked by the maintainer: a session received only the path of a video; the frames were its job and nobody heard the voice). Additive, `v` stays 1.

- **Every video sent to a session arrives ready**: `report` with one or more attachments, and `supervisor report` at the PC. Next to the video, in the session's `.claude-master-inbox/`: `<name>-parole.txt`, the sentences with their time, and `<name>-momenti.png`, one or two frames for each sentence, cropped where most of the movement is. The message has the sentences, the path of the sheet, and says that the transcription is automatic and can be wrong. No voice: only the moments when something changes. Nothing for the app to do.
- 20 seconds for the whole message (`film.max_s`). Over them, or if preparing fails, the video arrives as before and the message says so. Without `ffmpeg` it arrives as before.
- **op `film_words`**, a read, `arg` = the id of a `/share/<id>` already uploaded: the words before sending. `{id, duration, voice, words: [{from, to, text}], why}`: seconds; `voice` false when there is none, null when it is not known; `why` null, or why there are no words: `no_model` (this PC has no model), `busy` (another model is in use), `memory`, `failed`, `late` (over 20 seconds), `no_ffmpeg`. The video can be sent in every case. It does not delete `/share/<id>`: `report` with the same id sends it, with no second download and no second transcription; not sent, it goes away by itself. A file that is not a video is refused. In `/state.ops` after `works_all`; not for a guest.
- **`words` in `report`** (optional, `[{from, to, text}]`): the sentences as the person read and corrected them, in place of the automatic ones; with one video only, ignored with more. At most 400 sentences of 600 characters.
- Whisper runs on this PC and nothing leaves it: `film.python` and `film.model` in the config, never two models at once. Without them, frames only.
- Fixture: `tests/fixtures/relay/film-words-sample.json` (`cmd`, `result`, `report`). Test: `tests/filmati-parole-verify.py` (FP1-FP11).

Contract 1.195 (28/12/2026, task supervisor-firebase-sotto-10gb-27-12: 435 MB a day read by the devices, half of them files, the rest results, state, chat and events). Additive, `v` stays 1: who asks for nothing receives the same documents as before.

- **Compressed envelope `{v, enc, z: 1}`**: the JSON is compressed with zlib (RFC 1950, `deflate` in `DecompressionStream`, `Inflater` in Java) and then encrypted as always. `z` absent: not compressed, also where it was asked for, when it would not weigh less. Always look at `z`.
- **Results**: a command with `z: 1` receives its `/result/<id>` compressed.
- **State**: `/tail/~z/state`, the same content as `/state`, compressed, plus `etag` in clear: the etag of `/state` (1.148), the one in the wake-ups. It is written right after `/state`. Listen to this one in place of `/state`.
- **Fresh chat**: `/tail/~z/<id>`, the same body as `/tail/<id>`, compressed. It is under `/tail`, which the devices can already read: no new database rule. Absent (an older relay, or a chat unchanged since the update): read `/state` or `/tail/<id>`.
- **op `file` with `webp: true`**: a PNG comes as `image/webp` without loss, the same points, with `original: {mime, size}` in the meta (in parts) or in the envelope. `size` and `sha256` are those of the WebP, `name` stays the one of the file. If it cannot be converted (animated, 16 bits, over 16383 px or 64 megapixels) or would weigh more, the PNG comes, without `original`. Save and Share: ask again without `webp`, and the original comes byte for byte.
- **For the device only, no change here**: `/file/<id>/meta` is written after the parts and has `sha256`; who already has that file reads the meta and skips the parts. `/events`: listen from the last key seen (`orderBy "$key"`, `startAt`) and not to the last 200 at every connection.
- The guests' channel (`g/<gid>/…`) does not change: `z` is ignored there and the envelope is the one of always.
- Fixture: `tests/fixtures/relay/bus-compressed-sample.json` (a test key, `result` and `state` as they are on the bus and in clear, `file_cmd`, `file_meta`). Test: `tests/peso-bus-verify.py` (PB1-PB7).

Contract 1.196 (31/12/2026, task supervisor-web-push-22-12). Additive, `v` stays 1. The notifications of the web app with its page closed.

- **`state.push.vapid`**: the relay's VAPID public key, base64url, the 65 bytes of the P-256 point, for `applicationServerKey`. Absent: this relay does not send web push (older, without Firebase, or without the Python module `cryptography`). If it changes, subscribe again.
- **`/push/<uid>`**: the browser writes its subscription `{endpoint, p256dh, auth}` there, encrypted as every document, and deletes it to turn the notifications off. Each device only its own; only the PC reads them. **It needs the new database rules**: publish `supervisor/relay/database.rules.json` or run `supervisor relay setup` again; without them the browser's write is refused.
- **The message** (RFC 8291, `aes128gcm`; VAPID, RFC 8292) is JSON: `{kind, title, body, session, key}` and, only when set, `quiet: "1"`, `urgent: "1"`, `ref`, `wid`. `title` and `body` are already without secrets (1.56), so there is no `preview`; at most 3000 bytes. The same events as the FCM wake-up, but not `launched` and `answered`, and `outcome` only for a followed session, as the phone does.
- `TTL` one hour, `Urgency` `high`, or `low` for a quiet event. The relay sends only to the push services of Google, Mozilla, Apple and Microsoft. A subscription that answers 404 or 410 is removed from `/push`; op `unpair` removes it too. A new subscription counts within a minute.
- The guests' channel does not have it: no `push` in the guest's state.
- Test: `tests/web-push-verify.py` (WP1-WP8).

Contract 1.197 (31/12/2026, asked by the maintainer from the PC at 11:41; task supervisor-apri-percorso-31-12). Additive, `v` stays 1. A path written in the chat opens in the PC's file manager, with the file selected.

- **op `show_path`** `{arg: path}`: only from a device of `relay.pc_devices`, or from the local API (`/api/cmd`: the Plasma panel, whose commands have no `uid`; the relay marks them itself, a mark written by the sender is dropped). Offered in `/state.ops` with `relay.pc_devices`, right after `open_url` (1.175). Every other device gets the same refusal whether the file exists or not. The file is never opened and never run.
- `arg` starts with `/` or `~/`; spaces and accents are fine, control characters are refused, at most 4096 characters. `:42` or `:42:7` at the end is dropped, unless a file with that name exists. No `file://`: the plain path as it is written.
- The cmd-result has **`shown`**: `file` (its folder is open, the file selected), `folder` (that folder is open), `parent` (the file is gone and the folder it was in is open; ok true), `none` (gone, and so is its folder; ok false, nothing opened). Absent: the path or the device was refused, or no file manager started. `text` is the sentence to show, and never has the path: the relay's log and ledger do not either.
- How: `org.freedesktop.FileManager1` (`ShowItems`, `ShowFolders`), then `xdg-open` on the folder; on macOS `open -R`; in WSL `explorer.exe /select,`, or the folder alone when the path has spaces.
- Fixture: `show-path-sample.json`. Test: `tests/apri-percorso-verify.py` (SP1-SP12).

Contract 1.198 (31/12/2026, asked by the maintainer at 18:14 and 19:07; task supervisor-note-canale-31-12). Additive, `v` stays 1. The person's notes, between a folder of the PC and their devices.

- **`relay.notes_dir`** (config, empty by default): the folder, one Markdown file per note. Empty: the three ops are not in `/state.ops` and are refused, and `/state.notes` is absent.
- **`/state.notes`** `{cursor, count}`: read again when `cursor` changes. Never a title or a text in the state, in the events, in the log. **A guest has neither the ops nor the count**, and `file` never serves a note to them.
- **op `notes`** `{arg: cursor | null}`, a reading. `text` = JSON `{cursor, more, full, notes: [...]}`, what changed after `cursor`, also from another program:
  - a note: `{id, rev, created, modified, written_on, color, labels, from, files: [{name, size, mime}], deleted: false, text}`; `text` is the Markdown without the header. `locked: true`: over 200,000 characters or not UTF-8, to read only; a `note_put` on it becomes a second note;
  - a deleted one: `{id, rev, deleted: true}`;
  - `more`: ask again with the new `cursor`;
  - **`full: true`**: this reading starts from everything (`arg` null, or a cursor the relay does not know any more). It names no deleted note: when it reaches `more: false`, a note the device has and that did not come is gone, unless it is still in the device's queue. The next pages have `full: false`.
- **op `note_put`** `{arg: JSON string}`: `{id, base, text, color, labels, from, created, modified, written_on, attach}`. `id`: eight hex digits, made by the device. `base`: the `rev` the change starts from, null for a new note. `color`, `labels`, `from`: absent = as they are, null or `[]` = removed. `color` and `written_on`: a lowercase word. Dates: ISO 8601 with the offset. `text` = `{id, rev}`.
  - If the note has changed since `base`, both stay: `{id, rev, conflict: true}`, with the id of the second note, titled «Caldaia (dal Pixel)». Then read `notes`: the first one comes as it is on the PC. The same words on both sides are not a conflict.
  - Deleted meanwhile: the note comes back with its id.
  - **The same command sent again** (every field the same, `modified` too) gives the same answer and writes nothing: until an answer arrives, repeat it as it was.
- **op `note_delete`** `{arg: JSON string}`: `{id, base}`. `{id, deleted: true}`, also when it is already gone; `{id, rev, conflict: true}` if it has changed, and it stays. The note goes to `.cestino/` in the folder, with its images.
- **Refusals**, `ok: false`: with **`retry: true`** the same command may work later (the folder is not there, it changed at that moment); without, sending it again is no use.
- **Images**: up to 5 per command (JPEG, PNG, WebP, GIF, HEIC), in `/share` in parts (1.48), their ids in `attach`. They go to `allegati/<id>/<name>`: write the link `![](allegati/<id>/<name>)` in `text`; without a link one is added at the end. Use a name of letters, digits, `-`, `_` and `.`, new for each image. If that name has another image already, the file and the link in the text change name: the text to keep is the one `notes` gives back. To read one: op `file` without a session, `arg` = `note:<id>/<name>`, in parts (1.34).
- `rev` is the fingerprint of text, colour, labels and link: a file saved again with the same words does not change it.
- Fixture: `notes-sample.json`. Test: `tests/note-canale-verify.py` (NC1-NC16).

Contract 1.199 (31/12/2026, asked by the maintainer at 23:05 and 23:21; task supervisor-note-date-31-12). Additive, `v` stays 1. A note of 1.198 can have a date: it is an appointment, a thing to do, a payment.

- **Five optional keys**, in the notes of `notes` and in `note_put`. The values are as they are written in the header of the file, in local time without a zone:

  | key | in the file | values |
  |---|---|---|
  | `when` | `quando` | `2027-01-14`, `2027-01-14T15:00`, a week `2027-W02` |
  | `end` | `fine` | a day, or a day and time |
  | `repeat` | `ripeti` | `ogni giorno`, `ogni settimana`, `ogni mese`, `ogni anno`; `ogni 2 settimane`, up to 999, with `giorni`, `settimane`, `mesi`, `anni` |
  | `amount` | `importo` | `12 €`, `450,50 €`: a normal space before `€`, no separator of the thousands |
  | `done` | `fatto` | a list of days, `["2027-01-14"]`, at most 4000 |

- **In `notes`** a key that the note does not have is absent. A value written by hand can be anything (`when: "domani"`): show the note without a date.
- **In `note_put` absent = as it is, null = removed** (`[]` too for `done`). An app of 1.198 does not send them and does not remove them. Send only the ones the person changed. Another value is refused without `retry` and nothing is written, unless it is the one the file already has.
- The relay does not compare `end` with `when`: who moves the beginning moves the end too. It never moves a date by itself.
- **`rev` changes with each of the five.** A note without any of them keeps the `rev` of 1.198, so what a device has in its queue is still good.
- When two changes were made together, each note has its own date; a command without the keys leaves the date of the first in the second too.
- `google`, the event of a calendar, is a line of the file for the programs of the PC: it is never in an answer, and a second note does not have it.
- Fixture: `notes-sample.json`. Test: `tests/note-canale-verify.py` (NC17-NC20).

Contract 1.200 (01/01/2027, task supervisor-domanda-mcp-resta-01-01). Additive, `v` stays 1. A question of an MCP server that nobody answered within `hooks.elicitation.wait_s` stays open in the terminal, even for hours, and covers the permissions that come after it. Before, its card went away at that moment: the session was stuck and the phone could do nothing.

- **The card stays** in `/state.elicitations` while the dialog is open. After the wait it carries **`where: "terminal"`** and `expires_at` becomes `asked_at` + 24 h: do not show it as a countdown. Same `id`, no second event. A link (`mode: "url"`) has `where: "terminal"` from the start.
- **op `elicit` is the same.** With `where: "terminal"` the relay writes the values in the dialog on the session's screen and reads each one back before it confirms. It can take up to about 20 seconds with many fields. Nothing answers by itself: without the person's op the dialog is not touched.
- **New refusals** (`ok: false`, the question stays and can be answered again): «<id>: another question covers it in the terminal, answer that one first»; «<id>: the terminal did not take the answer (<why>), the question is still open», where why is the dialog's own reason (a bad email address) or the field that could not be written.
- A text with a `default` that the person empties arrives to the server as an empty text, not as absent: Claude Code's dialog cannot remove it.
- **The card goes away** when the question is answered, from the phone or in the terminal; when the session ends; when the server takes the question back (within about 10 seconds).
- **`question.covered_by: {server, id?}`** (also on the attention item): the session waits for a permission, but a question of an MCP server is on top of it in the terminal. `text` says which one, `what` and `body` still say what is to be approved, `options` is empty and `unreadable` is true, so an app of 1.181 shows the sentence and no buttons. `id` is the card in `elicitations`, absent when the phone has no card for it (a form it cannot show). Once the question is answered the permission gets its options back, with the same question id. The op `answer` meanwhile is refused with the same sentence.
- Without tmux there is no screen to write on: the card goes away after the wait, as before.
- Fixture: `elicitation-terminal.json`. Tests: `tests/elicit-verify.py` (E6-E10), `tests/permesso-verify.py` (permesso_coperto), `tests/elicit-vero-verify.py` (EV1-EV7, with the real Claude Code).

Contract 1.201 (01/01/2027, task supervisor-avviso-domanda-chiusa-01-01). Additive, `v` stays 1. Since 1.200 a question of an MCP server stays open for hours, and so does its notification; nothing said when it closed, so with the app closed the notification could stay up to 24 hours.

- **Event `attention_closed`** (1.160) also for an item that left `/state.elicitations`: `{ref, attention_kind: "elicitation", wid: null, quiet: true}`, where `ref` is the question's `id`, the same as in the `elicitation` event. Once per question, however it closed: answered from a device or in the terminal, taken back by the server, its session ended, expired. The FCM wake-up carries `ref`.
- It does not say how the question closed. A question that closes before the relay has published it has neither event.
- No reminder for a question: `attention_reminder` stays as it was.
- Test: `tests/elicit-verify.py` (E11).

A session whose folder is gone (02/01/2027, supervisor-cartella-sparita-02-01). The contract stays 1.201: no field and no kind is new. When the folder of a session is deleted while it is open, Claude Code gives the hooks `/` as its folder: the session looked out of scope, and its outcomes and requests no longer reached the devices.

- The scope is now judged by the folder the session started in, when the folder of the payload is `/` or the starting one is gone. A session started out of scope stays private.
- **Event `reminder`** (1.102) also once per session whose folder is gone: `ref` is `folder:<session name>`, `title` says it all, `body` has the folder. `quiet: true` within `tasks.quiet_hours`. No item in `state`, nothing to answer.
- Test: `tests/cartella-sparita-verify.py` (CS1-CS4).

Contract 1.202 (02/01/2027, task supervisor-risolto-altrove-02-01). Additive, `v` stays 1. Only the web push of 1.196 changes: a browser must show a notification for each push, so a closed item became «Resolved elsewhere» on the screen.

- **`attention_closed` is no longer sent as a web push.** The event in `/events`, the FCM wake-up with `ref` and `wid`, and the state are as before.
- **`closed`, optional, in every other web push**: `[{ref, wid?, at}]`, the items closed in the last 24 hours, newest first, at most 20, one per `ref` (its last closure). Absent when there is none. Within the 3000 bytes of the message the oldest ones go first, then `body` gets shorter.
- **Rule for the service worker**: close the notifications with the same `ref` or `wid` whose event is **before `at`** (strictly; the epoch in front of `_` in their `key`), then show the one of this push. Ignore an entry without `at`.
- `at` is there because the `ref` of `turn_blocking`, `needs_you` and `turn_failed` is the session's name: without it, a closure of two hours ago would remove the notification of the item that is open now. When such an item is open, `at` is not after its `since`.
- With the page open the app does not need `closed`: it sees the item leave the state. The same caution about `ref` applies.
- Fixture: `web-push-closed.json`, with the notifications that go and the ones that stay. Test: `tests/risolto-altrove-verify.py` (RA1-RA6).
