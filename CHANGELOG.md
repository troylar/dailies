# What’s new in Dailies

Open **What’s new** in the dashboard or run `dailies changelog --latest` for this build. Search offline with `dailies changelog --search wait`. Add `--json` for the same notes in a script. Neither command opens a database.

**Before upgrading** · Check `dailies info` and [back up your database](docs/recovery.md#before-an-upgrade). The first command that opens an older store can upgrade it.

## 0.9.0 · Released

**The Split look** · 2027-01-01

### Same look everywhere

Every page of Dailies now matches Now, including dialogs, errors, printed pages, exported reports and the team server. The old fonts, stripes and arcs are gone.

`dailies web --help`

[Words on each page](docs/web.md#words-on-each-page) · [#694](https://github.com/troylar/dailies/issues/694)

### Team server answers and names

On a team server you can answer a question from the issue page, and people are shown by the name in their account.

`dailies-server --help`

[Answer a question on a team server](docs/server.md#answer-a-question) · [#694](https://github.com/troylar/dailies/issues/694)

### Names and full titles

On a team server, a waiting lane names the person it waits for instead of showing their email address. Stuck and question rows under today's lanes show their whole title.

`dailies-server --help`

[Follow your team's work in a browser](docs/server.md#follow-your-teams-work-in-a-browser) · [#694](https://github.com/troylar/dailies/issues/694) · [#701](https://github.com/troylar/dailies/issues/701)

### Upgrading from 0.7.1

Version 0.8.0 was never published, so 0.9.0 includes everything in it: read the 0.8.0 notes as part of this release. Your data needs no change. After upgrading, run dailies update --skills so your assistants read the current instructions. If you use the OpenCode plugin, also run dailies integrate opencode --user --install.

`dailies update --skills`

[Upgrade from 0.7](docs/recovery.md#upgrade-from-07) · [#694](https://github.com/troylar/dailies/issues/694)

### Upgrade a team server

If you run a team server, make a backup, stop it, install the new version or rebuild the Docker image, and start it again. Settings and stored data stay as they are.

`dailies-server --settings settings.toml backup make`

[Upgrade the server](docs/server.md#upgrade-the-server) · [#694](https://github.com/troylar/dailies/issues/694)

### Today's lanes

Now and each project lead with what needs you, then show every person and assistant in a lane of their own, with silence, waiting and worked-out ends drawn apart from work. With more than ten issues, the quiet and done ones fold into one row.

`dailies web --help`

[Read today's lanes](docs/web.md#read-todays-lanes) · [#694](https://github.com/troylar/dailies/issues/694)

### Team server Now

On a team server, Now covers every project you can read, members and managers answer questions from the page, each project has its own page and a connected computer's show command prints answers.

`dailies-server --help`

[Follow your team's work in a browser](docs/server.md#follow-your-teams-work-in-a-browser) · [#695](https://github.com/troylar/dailies/issues/695)

### Connect from your clone

dailies server connect now stops, and saves nothing, in a folder without a usable origin remote, because a new issue or commit from there would stay on your computer. Run it inside a clone of the project, or add --no-repository and name the project when you start an issue. Replacing the key of a connection you already have works from any folder.

`dailies server connect https://dailies.example.com --project Portal`

[Use a server project](docs/server.md#use-a-server-project-from-your-computer) · [#699](https://github.com/troylar/dailies/issues/699)

## 0.8.0 · Released

**Your work in pictures, and help upgrading older data** · 2026-12-31

### Upgrade older data

When your data was last saved by Dailies 0.2 or 0.3, every page and command now says that nothing is lost and gives the backup and upgrade commands, instead of saying that the database cannot be read.

`dailies backup --help`

[Upgrade your data](docs/recovery.md#if-dailies-asks-you-to-upgrade) · [#654](https://github.com/troylar/dailies/issues/654)

### Older work on the Now page

When Projects, People or Issues cannot be shown but Dailies is running, the header now says that updates are paused instead of Not connected.

`dailies web`

[Find a page that fails](docs/web.md#if-a-page-fails) · [#654](https://github.com/troylar/dailies/issues/654)

### No more flicker

Linked tracker references and reported uncovered lines now stay open while an issue refreshes. On Now, the header arcs rise once for each tab, even when the server is slow to answer.

`dailies web`

[Follow an issue](docs/web.md#follow-an-issue) · [#659](https://github.com/troylar/dailies/issues/659)

### See your work at a glance

Now draws your work: questions you can answer on the spot, a ring for each project, what is happening, who is on what and what got finished. Full still writes out every detail.

`dailies web`

[Read what each picture means](docs/web.md#see-what-is-done-now-and-next) · [#684](https://github.com/troylar/dailies/issues/684)

### Press a picture to see what is behind it

Projects, people, milestones and issues are drawn as pictures too. Press a person, a bar or a stage of your pull requests to open the page behind it. Full still writes out every detail.

`dailies web`

[Read what each picture means](docs/web.md#see-what-is-done-now-and-next) · [#686](https://github.com/troylar/dailies/issues/686) · [#684](https://github.com/troylar/dailies/issues/684)

## 0.7.1 · Released

**The changes in 0.7.0, ready to install** · 2026-12-24

## 0.7.0 · Released

**See your team's work, on Windows too** · 2026-12-24

### Done, now and next

Open Now in the web view to see what was finished since yesterday evening, what is happening now and what comes next, across all projects or for one. Requests that wait for you come first. Choose a shorter or longer period, and show a little or a lot of detail. The page says when a source is old or missing.

`dailies now`

[See what is done, now and next](docs/web.md#see-what-is-done-now-and-next) · [#602](https://github.com/troylar/dailies/issues/602)

### Progress arcs on Now

A set of arcs on Now fills as milestone tasks get done. With a lot going on, Now shows eight cards, requests first, and opens the rest as one-line rows.

`dailies web`

[See what is done, now and next](docs/web.md#see-what-is-done-now-and-next) · [#602](https://github.com/troylar/dailies/issues/602)

### New tasks count in milestones

A milestone's percentage now includes tasks added to its issues after you approved the plan, and shows how many were added. 80% done means 80% of the work known today, so the figure can go down when work grows. Plans you approved earlier follow the same rule.

`dailies milestones show PROJECT`

[Count tasks added later](docs/milestones.md#count-tasks-added-later) · [#613](https://github.com/troylar/dailies/issues/613)

### Approve while work continues

Assistants can keep working while you review a milestone draft. Notes and progress no longer make it stale, and tasks added meanwhile are listed with where they will count. Approval is refused only when a task in the draft was dropped, split or renamed, or another plan replaced it, and the message says which.

`dailies milestones diff PROJECT`

[Approve while work continues](docs/milestones.md#approve-while-work-continues) · [#614](https://github.com/troylar/dailies/issues/614)

### Background sync

Team sync now keeps going after you close the terminal. After you restart the computer, it starts again with your next Dailies command. The sync status shows whether it is running and when it last worked.

`dailies sync start`

[Keep syncing](docs/sync.md#keep-syncing) · [#616](https://github.com/troylar/dailies/issues/616) · [#651](https://github.com/troylar/dailies/issues/651)

### Team sync

See what teammates are doing without a server. Choose which projects to share, and Dailies sends them to a folder you already share, such as one in OneDrive or Google Drive. You each keep your own database, and other projects stay on your computer. This early version runs from the command line and is not yet tested on a real folder service.

`dailies sync run`

[Share work through a folder](docs/sync.md#set-it-up) · [#616](https://github.com/troylar/dailies/issues/616)

### Client view on a shared server

Give clients a page in plain words with live progress. A manager chooses the milestones and issues, writes the wording and sees the exact page before sharing it. Issue keys, tasks, notes, people and code stay hidden.

`dailies-server person add client@example.com --project Portal --role client`

[Show a client their progress](docs/server.md#show-a-client-their-progress) · [#618](https://github.com/troylar/dailies/issues/618)

### Client sign-in

Clients sign in to a shared server like everyone else and reach only what a manager shared with them. Every change to what they see is recorded. An owner can turn all client views off.

`dailies-server person add client@example.com --project Portal --role client`

[Show a client their progress](docs/server.md#show-a-client-their-progress) · [#620](https://github.com/troylar/dailies/issues/620)

### Server projects

Copy a project from your own Dailies into a shared server with its history and permanent IDs. Each project has its own file there, and every read and change checks the person, their role and their key first. A project uses the server or folder sync, never both. The server still runs only in a terminal.

`dailies-server project import PROJECT --from FILE`

[Move a project in](docs/server.md#move-a-project-in) · [#620](https://github.com/troylar/dailies/issues/620)

### Encrypted server backups

Save encrypted backups of a shared server to another disk or any storage that speaks S3. Each one is fetched again and opened, so you know that it can be restored.

`dailies-server backup make`

[Back up the server](docs/server.md#back-up-the-server) · [#620](https://github.com/troylar/dailies/issues/620)

### Server names

Run every dailies-server command inside Docker, also when the container's account has no name. Changes made with an assistant key now always show whose key it is, and a key's name can no longer hold an email address.

`docker compose exec dailies dailies-server person list`

[Use Docker](docs/server.md#use-docker) · [#620](https://github.com/troylar/dailies/issues/620)

### Server projects on your computer

Connect a project to a shared server and keep your usual commands, Git hook and assistant tools. Changes made without a connection wait on your computer and are sent once, in order. A key reaches only its chosen projects and stops working on the next request after it is canceled.

`dailies server connect URL --project NAME`

[Connect a project](docs/server.md#use-a-server-project-from-your-computer) · [#620](https://github.com/troylar/dailies/issues/620)

### Server sign-in and web pages

Run a shared server with one settings file. People open an invite, sign in with Google or GitHub and see only their projects, and owners confirm with a passkey. It listens only on its own computer until you choose otherwise.

`dailies-server settings new FILE`

[Start a server](docs/server.md#set-it-up) · [#620](https://github.com/troylar/dailies/issues/620)

### Server access

Decide who may open which project before your team shares a server. Add people as managers, members or clients, give assistants keys that expire, and read a log of every change and refusal. This first part runs only in a terminal: there is no sign-in or network connection yet.

`dailies-server init --email YOU@EXAMPLE.COM`

[Prepare a shared server](docs/server.md#set-it-up) · [#620](https://github.com/troylar/dailies/issues/620)

### Backups sealed with AES-256

Backups are encrypted before they leave the server, with a key that only you keep. A damaged or changed backup is refused.

`dailies-server backup check`

[Back up the server](docs/server.md#back-up-the-server) · [#621](https://github.com/troylar/dailies/issues/621)

### Post-quantum connections

The shared server accepts only TLS 1.3 with a post-quantum key exchange unless you choose otherwise, and shows what it really accepts.

`dailies-server tls`

[See what protects a connection](docs/server.md#what-protects-a-connection) · [#621](https://github.com/troylar/dailies/issues/621)

### Post-quantum passkeys

A shared server asks for a post-quantum passkey first, and accepts an ordinary one from devices that cannot make it. You can also require the new kind.

`dailies-server serve`

[What protects a connection](docs/server.md#what-protects-a-connection) · [#621](https://github.com/troylar/dailies/issues/621)

### Post-quantum server certificate

A shared server can hold a second certificate with a post-quantum signature, for connected computers that trust it. Browsers keep the ordinary one.

`dailies-server tls`

[What protects a connection](docs/server.md#what-protects-a-connection) · [#621](https://github.com/troylar/dailies/issues/621)

### Issues and tasks through MCP

Ask a connected assistant to create an issue, add tasks, or start, finish, block or reopen a task. An unclear name or a misspelled project changes nothing, and a repeated request counts once.

`dailies mcp`

[See what an assistant can do](docs/mcp.md#what-an-assistant-can-do) · [#623](https://github.com/troylar/dailies/issues/623)

### Assistants through MCP

Ask a connected assistant what is in progress or waiting, add a note, or change your view settings in plain words. It uses the same facts and checks as the command line. An unclear issue name changes nothing, a repeated update counts once, and you can limit an assistant to one project.

`dailies mcp`

[Connect an assistant](docs/mcp.md#connect-once) · [#623](https://github.com/troylar/dailies/issues/623)

### One look

Every page of the web view now shares one warm, 1970s-inspired look in light and dark, with the navigation and words of the Now page, and the web view opens on Now. Portfolio is called Projects. Type a question in the dark bar and copy it for your assistant. Existing links and commands keep working.

`dailies web`

[Words on each page](docs/web.md#words-on-each-page) · [#640](https://github.com/troylar/dailies/issues/640)

### Tool switcher

Link Sightline or Flightdeck to move between your tools from the top corner. Nothing appears until you link one.

`dailies settings sightline-link ~/Documents/sightline.html`

[Link your other tools](docs/web.md#link-your-other-tools) · [#640](https://github.com/troylar/dailies/issues/640)

### Simpler pages

The web view has four menu items: Now, Projects, People and More. Find is on every page and the side list is gone. Projects, issues and people are grouped by status with what needs you first, and long lists shorten to one line per row. An issue has the same status on every page. Choose Simple or Full on a project or an issue. Old links keep working.

`dailies web`

[Review a large backlog](docs/web.md#review-a-large-backlog) · [#644](https://github.com/troylar/dailies/issues/644)

### Answer a request

Choose Answer on anything that needs you, on Now or on the issue. Your answer is saved on the issue and the wait ends. The assistant finds it when it returns, and you can copy a message that gets it going now. A person who asked sees the answer in their Inbox. This works without the edit option. Moving by keyboard no longer hides the selected item behind the bar at the bottom.

`dailies answer APP-42 1 "Use the shared test inbox"`

[Answer a request](docs/web.md#answer-a-request) · [#653](https://github.com/troylar/dailies/issues/653)

### Older work on the Now page

Now, Projects and People open issues last saved by an older version. Before, one such issue with an open workflow step could stop the whole page. If a page fails for another reason, it now says that Dailies is running and names the place that failed, instead of saying that Dailies cannot be reached.

`dailies web`

[Find a page that fails](docs/web.md#if-a-page-fails) · [#654](https://github.com/troylar/dailies/issues/654)

### One card per session

An assistant session that links its branch to an issue leaves Work not linked to an issue right away. Before, the Now page could show it in both places for up to 10 minutes.

`dailies now`

[See what is done, now and next](docs/web.md#see-what-is-done-now-and-next) · [#656](https://github.com/troylar/dailies/issues/656)

### No more flicker

Moving between pages no longer flashes an empty page, a different font or the wrong theme. The page before stays on screen until the next one is ready. A refresh redraws only what changed, so nothing blinks under your pointer and an open list stays open.

`dailies web`

[Follow an issue](docs/web.md#follow-an-issue) · [#659](https://github.com/troylar/dailies/issues/659)

### Windows

Dailies runs on Windows for everyday tracking. Assistants and scripts can read what every command prints, where a title such as 東京 or a check mark could stop it before. The inbox opens, notes can be withdrawn, timed commands can start tools such as npm and an updated assistant skill stays up to date. On Windows, dailies web keeps its window open.

`dailies web`

[Use Dailies on Windows](docs/start.md#use-dailies-on-windows) · [#676](https://github.com/troylar/dailies/issues/676)

## 0.6.0 · Released

**Work that reports itself** · 2026-12-23

### Project repositories

List your projects and link each one to its repositories. SSH and HTTPS clones of one repository count once. Projects and new issues also get permanent IDs in JSON output.

`dailies project repo PROJECT --add`

[Link repositories to a project](docs/repository-status.md#link-repositories-to-a-project) · [#589](https://github.com/troylar/dailies/issues/589)

### Current project

Inside any clone or worktree of a linked repository, Dailies names its project and says how it knows. If DAILIES_PROJECT names another project, it points out the difference.

`dailies project current`

[Know the current project](docs/repository-status.md#know-the-current-project) · [#590](https://github.com/troylar/dailies/issues/590)

### New issues go to the right project

An issue you or an assistant creates inside a linked repository goes to that project instead of Personal, without --project. Saved updates name the project they went to.

`dailies plan KEY TITLE`

[Know the current project](docs/repository-status.md#know-the-current-project) · [#591](https://github.com/troylar/dailies/issues/591)

### Shared updates

Send updates from any person, assistant or tool in one JSON format. Sending the same update twice changes nothing.

`dailies post --from update.json`

[Send an update from any tool](docs/updates.md#send-an-update-from-any-tool) · [#609](https://github.com/troylar/dailies/issues/609) · [#589](https://github.com/troylar/dailies/issues/589)

### Automatic commits

Install one Git hook and every commit reaches its issue, with or without an assistant running. Commits that match no single issue are listed instead of guessed.

`dailies git-hook --install`

[Record commits automatically](docs/updates.md#record-commits-automatically) · [#610](https://github.com/troylar/dailies/issues/610)

### Assistant commands

Commits, pull requests, tests and builds that an assistant runs as part of a longer command now show under their own name instead of Shell. Anything unclear stays Shell.

`dailies activity KEY`

[Follow a run](docs/assistants.md#follow-a-run) · [#611](https://github.com/troylar/dailies/issues/611)

### Assistant checks of Jira and GitHub

Ask an assistant to check the linked Jira and GitHub items, or add one sentence to your project instructions to have it check at the start of every session. It uses the access you already gave it, reports what moved, who moved it and when, and says when a service could not be checked.

`dailies sources --json`

[Let an assistant check Jira and GitHub](docs/updates.md#let-an-assistant-check-jira-and-github) · [#612](https://github.com/troylar/dailies/issues/612)

### Jira and GitHub status

See what a linked Jira or GitHub item last said, who changed it and when it was last checked. An old status or a failed check is marked, so it never looks current. An assistant or script sends the updates with your own access, and Dailies stores no login.

`dailies sources PROJECT`

[Show Jira and GitHub status](docs/updates.md#show-jira-and-github-status) · [#612](https://github.com/troylar/dailies/issues/612)

### Sidebar priority from anywhere

Pin or lower an issue in your sidebar from the command line or the local API, with undo and a history of who changed it. Priorities you already chose are kept.

`dailies settings`

[Sidebar priority](docs/web.md#sidebar-priority) · [#622](https://github.com/troylar/dailies/issues/622)

### Settings from anywhere

Set the appearance and the order of the issue list from the screen, the command line or a local API, with the same checks and one shared history. Open pages follow the change, and every browser you use with the workspace shows the same choice. You can preview and undo a change.

`dailies settings`

[Change settings without the browser](docs/web.md#change-settings-without-the-browser) · [#622](https://github.com/troylar/dailies/issues/622)

## 0.5.1.dev96 · Preview

**Read running work and branch labels more easily** · 2026-12-18

### Status icons

The selected issue’s Running label and the source and target labels in Repositories now stand out more clearly against their backgrounds.

`dailies web --demo`

[Read task status](docs/web.md#read-task-status) · [#573](https://github.com/troylar/dailies/issues/573)

## 0.5.1.dev95 · Preview

**Check the exact publisher list before reading a guide** · 2026-12-18

### Kit roster

Two signed lists can share a revision. Confirm the roster fingerprint with your team and pass it to kit-review with --expect-roster before opening a guide or checklist.

`dailies kit-review --help`

[Verify the publisher list](docs/web.md#review-against-a-signed-publisher-roster) · [#571](https://github.com/troylar/dailies/issues/571)

## 0.5.1.dev94 · Preview

**See why assistant calls have no issue** · 2026-12-18

### Assistant hooks

The Assistant hooks panel and CLI separate common branch names from other unmatched calls. Check whether to start an issue session or link a dedicated checkout.

`dailies hook-status`

[Check observed calls](docs/assistants.md#did-any-calls-arrive) · [#569](https://github.com/troylar/dailies/issues/569)

## 0.5.1.dev93 · Preview

**Review milestones without changing the database** · 2026-12-18

### Milestone checks

Compare drafts, export YAML or watch a project without changing the database journal mode or upgrading its schema.

`dailies milestones diff --help`

[Inspect a milestone plan](docs/milestones.md#inspect-a-milestone-plan) · [#567](https://github.com/troylar/dailies/issues/567)

## 0.5.1.dev92 · Preview

**Check support before creating keys** · 2026-12-18

### Protected setup

On Windows, Dailies explains the platform requirements before creating a private key or vault. Ordinary local tracking stays available.

`dailies vault-create --help`

[Check platform support](docs/team-dashboard.md#before-protected-setup) · [#565](https://github.com/troylar/dailies/issues/565)

## 0.5.1.dev91 · Preview

**Catch up when another receiver delivers** · 2026-12-18

### Handoff waits

A waiting receiver now notices new batches, gaps and conflicts in the same vault even when its own folders stay unchanged.

`dailies team-receive --help`

[Follow a delivery](docs/team-dashboard.md#follow-a-progress-folder) · [#561](https://github.com/troylar/dailies/issues/561)

## 0.5.1.dev90 · Preview

**Find out why calls have no issue** · 2026-12-18

### Missing links

Open Assistant hooks in Agents to see which calls have no branch or PR, no matching issue or multiple matches.

`dailies hook-status --hours 4`

[Understand unlinked calls](docs/assistants.md#verify-hook-trust) · [#553](https://github.com/troylar/dailies/issues/553)

## 0.5.1.dev89 · Preview

**Recognize tests and builds from Codex** · 2026-12-18

### Codex activity

See direct test and build commands from Codex exec_command under their activity labels. Direct Dailies commands stay out of the feed.

`dailies integrate codex --user --check`

[Check Codex hooks](docs/assistants.md#native-hooks) · [#551](https://github.com/troylar/dailies/issues/551)

## 0.5.1.dev88 · Preview

**Link a related issue from a task** · 2026-12-18

### Issue links

Choose Issue when attaching a GitHub ticket by number. Open the ticket from the task without adding a pull request or changing delivery status.

`dailies link APP-42 'org/repo#123' --kind issue --task 1`

[Attach a related issue](docs/web.md#task-details) · [#549](https://github.com/troylar/dailies/issues/549)

## 0.5.1.dev87 · Preview

**Hear each task status once** · 2026-12-18

### Status icons

Read the selected tab count in both themes. Screen readers can skip decorative icons beside task, step and gate results.

`dailies web --demo`

[Read task status](docs/web.md#read-task-status) · [#546](https://github.com/troylar/dailies/issues/546) · [#547](https://github.com/troylar/dailies/issues/547)

## 0.5.1.dev86 · Preview

**Identify incompatible SQLite builds before conversion** · 2026-12-18

### Offline inspection

See when SQLite cannot check the hierarchy index safely. Keep the backup unchanged and retry with a compatible Python build.

`dailies storage-check --help`

[Check SQLite compatibility](docs/recovery.md#sqlite-compatibility) · [#542](https://github.com/troylar/dailies/issues/542)

## 0.5.1.dev85 · Preview

**Capture recovery checks with your backup** · 2026-12-18

### Backup checkpoints

Save stream, retirement and withdrawal checkpoints in one backup command. Keep the results separately to verify a restore.

`dailies backup --help`

[Verify a backup](docs/recovery.md#capture-recovery-checkpoints) · [#540](https://github.com/troylar/dailies/issues/540)

## 0.5.1.dev84 · Preview

**Review and revoke local reads and writes together** · 2026-12-18

### Revoke local access

Review selected subscriptions and writers in one audience. Confirm once to stop them together. Changed grants require a fresh review.

`dailies revoke-access --help`

[Review access](docs/hooks.md#revoke-reads-and-writes-together) · [#536](https://github.com/troylar/dailies/issues/536)

## 0.5.1.dev83 · Preview

**Keep local writers separate by audience** · 2026-12-18

### Writer audiences

Two trusted tools can share a writer name while keeping grants, retries and receipts separate. Use the same audience on every command.

`dailies writer audiences --help`

[Separate local writers](docs/hooks.md#separate-writers-by-audience) · [#196](https://github.com/troylar/dailies/issues/196)

## 0.5.1.dev82 · Preview

**Verify Windows directory identities during local review** · 2026-12-17

### Quarantine recovery

The offline Windows drill now holds directory handles through consent and checks cleanup after cancellation. Team receipt and export stay disabled.

`dailies attach --help`

[Restore a holding database](docs/pilot.md#team-file-isolation) · [#195](https://github.com/troylar/dailies/issues/195)

## 0.5.1.dev81 · Preview

**Hold selected folders during local review** · 2026-12-17

### Quarantine recovery

The offline drill keeps directory handles open on macOS and Linux. Windows checks metadata only. Team receipt and export remain disabled.

`dailies attach --help`

[Restore a holding database](docs/pilot.md#team-file-isolation) · [#195](https://github.com/troylar/dailies/issues/195)

## 0.5.1.dev80 · Preview

**Recheck the folders around a selected file** · 2026-12-17

### Quarantine recovery

The offline review drill stops if a parent folder changes during approval. Team file receipt and export stay disabled.

`dailies attach --help`

[Restore a holding database](docs/pilot.md#team-file-isolation) · [#195](https://github.com/troylar/dailies/issues/195)

## 0.5.1.dev79 · Preview

**See which assistant calls reached Dailies** · 2026-12-17

### Assistant hooks

Expand Assistant hooks in Agents to compare observed calls, endings and issue links across all projects.

`dailies hook-status`

[Check observed calls](docs/assistants.md#did-any-calls-arrive) · [#529](https://github.com/troylar/dailies/issues/529)

## 0.5.1.dev78 · Preview

**Check the selected file during review** · 2026-12-17

### Quarantine recovery

The offline drill refuses an edited or replaced destination. Team file receipt and export stay disabled.

`dailies attach --help`

[Restore a holding database](docs/pilot.md#team-file-isolation) · [#195](https://github.com/troylar/dailies/issues/195)

## 0.5.1.dev77 · Preview

**Compare local revisions in a separate process** · 2026-12-17

### File history

Small text comparisons now run in a separate process. Protected files and unavailable previews show metadata only.

`dailies attach --help`

[Review revisions](docs/web.md#file-history) · [#195](https://github.com/troylar/dailies/issues/195)

## 0.5.1.dev76 · Preview

**Check a file decision before export** · 2026-12-17

### Quarantine recovery

The offline drill checks local approval for one revision and destination. A changed choice or reused approval stops the check. Team file export stays disabled.

`dailies attach --help`

[Restore a holding database](docs/pilot.md#team-file-isolation) · [#195](https://github.com/troylar/dailies/issues/195)

## 0.5.1.dev75 · Preview

**Find missing file revisions after a restore** · 2026-12-17

### Quarantine recovery

The offline drill identifies missing revisions and checks one file’s size without exposing its contents. Team file receipt stays disabled.

`dailies attach --help`

[Restore a holding database](docs/pilot.md#team-file-isolation) · [#195](https://github.com/troylar/dailies/issues/195)

## 0.5.1.dev74 · Preview

**Keep milestone drafts through routine updates** · 2026-12-17

### Milestone review

Routine note check-ins stay on the timeline without invalidating a milestone proposal. New context, task changes and newer drafts still require review.

`dailies milestones diff Portal --json`

[Change the plan safely](docs/milestones.md#change-the-plan-safely) · [#515](https://github.com/troylar/dailies/issues/515)

## 0.5.1.dev73 · Preview

**See when a Copilot command fails** · 2026-12-17

### Copilot shell activity

A completed Copilot tool call can contain a failed shell command. Dailies now recognizes the command’s exit status without saving the output.

`dailies activity APP-42 --json`

[Read Copilot activity](docs/assistants.md#read-copilot-shell-activity) · [#512](https://github.com/troylar/dailies/issues/512)

## 0.5.1.dev72 · Preview

**Start work with the right issue** · 2026-12-17

### Branch at task start

Start a task and link its dedicated Git branch in one command. If another issue owns the branch, the timer stays off.

`dailies start --help`

[Link a task at start](docs/assistants.md#start-on-a-dedicated-branch) · [#510](https://github.com/troylar/dailies/issues/510)

## 0.5.1.dev71 · Preview

**Know when the next shift can start** · 2026-12-17

### Handoff wait

Wait for an exact publisher position across synced folders. A gap, late match or conflicting update keeps automation from proceeding.

`dailies team-receive --help`

[Wait for a handoff](docs/team-dashboard.md#wait-for-a-specific-handoff) · [#508](https://github.com/troylar/dailies/issues/508)

## 0.5.1.dev70 · Preview

**Keep a dispute visible after recovery** · 2026-12-17

### Receiver recovery

Check sent and received progress together before restoring. Detect a backup from before a missing batch, a disputed update or a newer plan.

`dailies grant-checkpoint --help`

[Verify received work](docs/recovery.md#verify-received-work) · [#506](https://github.com/troylar/dailies/issues/506)

## 0.5.1.dev69 · Preview

**Catch missing sends before restoring** · 2026-12-17

### Publisher queue

Include the encrypted outbox in your recovery checkpoint. Detect a backup with missing or changed batches even when permissions stayed the same.

`dailies grant-checkpoint --help`

[Verify the outbox](docs/recovery.md#verify-the-encrypted-publisher-queue) · [#504](https://github.com/troylar/dailies/issues/504)

## 0.5.1.dev68 · Preview

**Recover work after a device loss** · 2026-12-17

### Publisher recovery

Recover an older publisher backup with missing key blocks and suspended grants. Verify the latest independent checkpoint and keep sharing paused while you check the queue.

`dailies restore --help`

[Restore restrictions](docs/recovery.md#restore-missing-publisher-restrictions) · [#502](https://github.com/troylar/dailies/issues/502)

## 0.5.1.dev67 · Preview

**Stop sending to a lost device** · 2026-12-17

### Recipient block

Block a verified recipient key on each local publisher, even with the folder offline. Existing shared copies remain accessible to anyone who still has the key.

`dailies team-grant block-recipient --help`

[Block a lost key](docs/team-dashboard.md#block-a-lost-recipient-key) · [#500](https://github.com/troylar/dailies/issues/500)

## 0.5.1.dev66 · Preview

**See what’s left across milestones** · 2026-12-17

### Remaining tasks

Select milestones in Portfolio and open the remaining count to see each unfinished task and its issue. The CLI lists the same tasks in plan order.

`dailies milestones show --demo --release profile --remaining`

[Inspect remaining tasks](docs/milestones.md#inspect-remaining-tasks) · [#498](https://github.com/troylar/dailies/issues/498)

## 0.5.1.dev65 · Preview

**Keep old backups from restoring access** · 2026-12-17

### Quarantine recovery

The offline drill rejects a revoked sender after an older database is restored. It requires a separate current recovery record. Team file receipt stays disabled.

`dailies attach --help`

[Restore a holding database](docs/pilot.md#team-file-isolation) · [#195](https://github.com/troylar/dailies/issues/195)

## 0.5.1.dev64 · Preview

**Check who can send a file** · 2026-12-17

### Sender permissions

The offline rehearsal checks signed permissions and rejects delayed files after a sender loses access. Team file receipt remains disabled.

`dailies attach --help`

[Check sender permissions](docs/pilot.md#team-file-isolation) · [#195](https://github.com/troylar/dailies/issues/195)

## 0.5.1.dev63 · Preview

**Test file isolation before team use** · 2026-12-17

### File quarantine

Native tests now stage synthetic revisions in a separate encrypted holding area and verify recovery after interruption. Team file receipt stays disabled.

`dailies attach --help`

[Check isolation limits](docs/pilot.md#team-file-isolation) · [#195](https://github.com/troylar/dailies/issues/195)

## 0.5.1.dev62 · Preview

**Stop a grant before the first update** · 2026-12-17

### Prepared grants

If a device goes missing before delivery, review and suspend its prepared grant on the offline publisher.

`dailies team-suspend --help`

[Suspend before sending](docs/team-dashboard.md#before-the-first-send) · [#493](https://github.com/troylar/dailies/issues/493)

## 0.5.1.dev61 · Preview

**Review hook trust after setup** · 2026-12-17

### Hook setup

Setup now distinguishes configured files from runtime trust. Open /hooks in Codex CLI to review the Dailies commands.

`dailies integrate --user --check`

[Verify hook trust](docs/assistants.md#verify-hook-trust) · [#491](https://github.com/troylar/dailies/issues/491)

## 0.5.1.dev60 · Preview

**Find streams affected by a lost device** · 2026-12-17

### Delivery filters

Reopen the status filter immediately after closing it. Cancel discards edits and Apply keeps your delivery selection.

`dailies web --help`

[Filter issues by delivery](docs/web.md#filter-issues-by-delivery) · [#488](https://github.com/troylar/dailies/issues/488)

### Grant inventory

Compare current local grants with the publisher’s records. See which streams match a recipient and where evidence is missing before deciding what to suspend.

`dailies team-grant inventory --help`

[Find affected streams](docs/team-dashboard.md#find-affected-streams) · [#486](https://github.com/troylar/dailies/issues/486)

## 0.5.1.dev59 · Preview

**Find missing updates after reconnecting** · 2026-12-17

### Sync gaps

Review missing batch ranges together. When files were skipped or deferred, finish downloading and rescan before asking for a replay.

`dailies team-receive --help`

[Find missing updates](docs/team-dashboard.md#read-the-scan-result) · [#482](https://github.com/troylar/dailies/issues/482)

## 0.5.1.dev58 · Preview

**See which issues still need delivery evidence** · 2026-12-17

### Release issues

Select milestones in Portfolio and choose No stages, Pending or Delivered. Open an issue to inspect its delivery evidence.

`dailies milestones show --demo --release profile --delivery unknown`

[Check issue delivery](docs/milestones.md#check-issue-delivery) · [#478](https://github.com/troylar/dailies/issues/478)

## 0.5.1.dev57 · Preview

**Find finished work with no delivery record** · 2026-12-17

### Delivery filters

In Issues, open More and choose No stages under Delivery. Combine it with Tasks done to see where shipment is still unknown.

`dailies list --delivery unknown --status tasks-done`

[Filter issues by delivery](docs/web.md#filter-issues-by-delivery) · [#476](https://github.com/troylar/dailies/issues/476)

## 0.5.1.dev56 · Preview

**Check for missing updates before a handoff** · 2026-12-17

### Publisher history

Use the sender’s comparison code to verify the batch position and history before reading remaining tasks. A mismatch withholds the plan.

`dailies team-plan --help`

[Check the publisher history](docs/team-dashboard.md#check-for-an-update-still-on-the-other-computer) · [#472](https://github.com/troylar/dailies/issues/472)

## 0.5.1.dev55 · Preview

**Read repeated copies faster in shared folders** · 2026-12-17

### Folder replay

Dailies verifies identical copies once per scan. Every copy still counts toward the folder limit. Scan again after a partial file finishes syncing.

`dailies team-receive --help`

[Read the scan result](docs/team-dashboard.md#read-the-scan-result) · [#470](https://github.com/troylar/dailies/issues/470)

## 0.5.1.dev54 · Preview

**Check a team backup before creating a workspace** · 2026-12-17

### Offline grant check

Compare a closed encrypted backup with your saved backup ID and current stream grant checkpoint. Keep a suspended plan unavailable after recovery.

`dailies storage-check --help`

[Inspect grant decisions](docs/recovery.md#check-an-offline-archive) · [#468](https://github.com/troylar/dailies/issues/468)

## 0.5.1.dev53 · Preview

**Check stream permissions before restoring** · 2026-12-17

### Stream recovery

Save a checkpoint after a grant change or suspension. Supply it during restore to reject backups with different recorded stream permissions.

`dailies grant-checkpoint --help`

[Check stream grants](docs/recovery.md#check-stream-grants-before-restoring) · [#466](https://github.com/troylar/dailies/issues/466)

## 0.5.1.dev52 · Preview

**See what was left at handoff** · 2026-12-17

### Local pickup

Switch between the full local plan and unfinished tasks at the same pin. Compare a saved pin without opening the Portfolio dialog.

`dailies handoff --help`

[Review local handoffs](docs/web.md#local-handoff-drafts) · [#462](https://github.com/troylar/dailies/issues/462)

## 0.5.1.dev51 · Preview

**Pick up unfinished work on the next shift** · 2026-12-17

### Shift pickup

Review unfinished tasks and their requirements in a protected receiving vault. Check the agreed plan pin before acting on a handoff.

`dailies team-plan --help`

[Pick up remaining work](docs/team-dashboard.md#pick-up-remaining-work) · [#460](https://github.com/troylar/dailies/issues/460)

## 0.5.1.dev50 · Preview

**Check a protected backup before restoring** · 2026-12-17

### Backup inspection

Check an offline archive against its saved ID using the original OS key. Verify local integrity without creating a workspace. Rehearse recovery separately.

`dailies storage-check --help`

[Check an offline archive](docs/recovery.md#check-an-offline-archive) · [#458](https://github.com/troylar/dailies/issues/458)

## 0.5.1.dev49 · Preview

**See which issues have delivery evidence** · 2026-12-17

### Delivery evidence

Compare finished, pending and unknown delivery in Portfolio, Briefing, watched groups and saved dashboards. Completing every task can still leave delivery unknown.

`dailies web --demo`

[Check issue delivery](docs/milestones.md#check-issue-delivery) · [#454](https://github.com/troylar/dailies/issues/454)

## 0.5.1.dev48 · Preview

**Keep your place in a milestone** · 2026-12-17

### Milestone focus

Open a blocked milestone in Portfolio. Its focused heading stays in view as blockers clear, even on a phone. Scroll away and updates leave you there.

`dailies web --demo`

[Keep your place in a milestone](docs/milestones.md#catch-up-on-a-release) · [#452](https://github.com/troylar/dailies/issues/452)

## 0.5.1.dev47 · Preview

**Confirm the backup before restoring** · 2026-12-17

### Protected backup ID

Save the ID when creating a protected backup. Supply it on restore to stop a mix-up before a new workspace is created.

`dailies restore --help`

[Confirm the backup before restoring](docs/recovery.md#confirm-a-protected-backup) · [#450](https://github.com/troylar/dailies/issues/450)

## 0.5.1.dev46 · Preview

**Check issue delivery** · 2026-12-17

### Release delivery

Compare task progress with recorded deliveries in Portfolio. An issue counts once even when its tasks span several selected milestones.

`dailies milestones show --demo --release profile --release access`

[Check issue delivery](docs/milestones.md#check-issue-delivery) · [#448](https://github.com/troylar/dailies/issues/448)

## 0.5.1.dev45 · Preview

**Find remaining work** · 2026-12-17

### Subscription breakdown

See which watched issues still have open tasks. Read individual counts and the total together without returning issue titles or notes.

`dailies subscription breakdown --help`

[Find remaining work](docs/hooks.md#find-remaining-work) · [#446](https://github.com/troylar/dailies/issues/446)

## 0.5.1.dev44 · Preview

**Locate missing submissions** · 2026-12-16

### Archive sequences

Ask for missing and conflicting sequence ranges during a private archive review. Default reports still show counts only.

`dailies archive-review --demo --sequences`

[Locate missing submissions](docs/pilot.md#locate-missing-submissions) · [#440](https://github.com/troylar/dailies/issues/440)

## 0.5.1.dev43 · Preview

**Compare a plan in Portfolio** · 2026-12-16

### Portfolio comparison

Select a local YAML proposal in Portfolio. Compare remaining work with the approved plan without saving changes.

`dailies web`

[Compare a plan in Portfolio](docs/milestones.md#compare-a-plan-in-portfolio) · [#436](https://github.com/troylar/dailies/issues/436)

## 0.5.1.dev42 · Preview

**Compare release plans** · 2026-12-16

### Compare plans

See approved and proposed progress side by side. Find completed tasks entering scope before you save a draft.

`dailies milestones compare --help`

[Compare release plans](docs/milestones.md#compare-release-plans) · [#434](https://github.com/troylar/dailies/issues/434)

## 0.5.1.dev41 · Preview

**Review an offline archive** · 2026-12-16

### Archive review

See what keeps records on hold and who needs to act. Try a private in-memory example without opening your tracker.

`dailies archive-review --demo`

[Inspect an offline archive](docs/pilot.md#inspect-an-offline-archive) · [#432](https://github.com/troylar/dailies/issues/432)

## 0.5.1.dev40 · Preview

**Check archive holds before review** · 2026-12-16

### Archive holds

Preview signed schedules, protect overlapping holds and check the decision history before owner review. The exercise never deletes records.

`python -B -m unittest tests.test_retention`

[Review archive holds](docs/pilot.md#review-archive-holds) · [#430](https://github.com/troylar/dailies/issues/430)

## 0.5.1.dev39 · Preview

**Verify encrypted archive receipts** · 2026-12-16

### Archive receipts

Developers can verify signed receipts for encrypted records in an independent local archive. The source checkout includes a recovery exercise.

`python -B -m unittest tests.test_custody`

[Verify an archive receipt](docs/pilot.md#verify-an-archive-receipt) · [#428](https://github.com/troylar/dailies/issues/428)

## 0.5.1.dev38 · Preview

**Connect an approved process pipe** · 2026-12-16

### Encrypted pipe

Send one encrypted batch through a POSIX pipe with an explicit grant. Folder-only grants keep their original permissions.

`dailies team-grant prepare --help`

[Connect a process pipe](docs/team-dashboard.md#connect-a-process-pipe) · [#424](https://github.com/troylar/dailies/issues/424)

## 0.5.1.dev37 · Preview

**Catch up on a release** · 2026-12-16

### Review activity

See how many selected tasks finished today, which are active or stale and where work is blocked. Open a blocked milestone from Portfolio.

`dailies milestones show --demo --release profile --release access`

[Catch up on a release](docs/milestones.md#catch-up-on-a-release) · [#422](https://github.com/troylar/dailies/issues/422)

## 0.5.1.dev36 · Preview

**Take a release roadmap offline** · 2026-12-16

### Save a roadmap

Save selected milestones and task counts to a new standalone HTML file. Read it offline without exposing issue titles, people or notes.

`dailies milestones show --help`

[Save a snapshot](docs/milestones.md#save-a-roadmap) · [#416](https://github.com/troylar/dailies/issues/416)

## 0.5.1.dev35 · Preview

**Follow a release roadmap** · 2026-12-16

### Choose milestones

Select milestones in Portfolio to combine their tasks. See what remains and review changed scope before trusting a percentage.

`dailies milestones show --demo --release profile`

[Follow a release roadmap](docs/milestones.md#release-roadmap) · [#413](https://github.com/troylar/dailies/issues/413)

## 0.5.1.dev34 · Preview

**See what changed since the last shift** · 2026-12-16

### Compare received plans

Compare an earlier accepted encrypted batch with the latest received plan. Review changed tasks and dependency scope without importing either plan.

`dailies team-plan --help`

[Compare received plans](docs/team-dashboard.md#compare-received-plans) · [#412](https://github.com/troylar/dailies/issues/412)

## 0.5.1.dev33 · Preview

**Review and stop local subscriptions together** · 2026-12-16

### Review audiences

Find labelled groups, inspect their subscriptions and revoke up to 50 selected names together. A missing name cancels the whole change.

`dailies subscription audiences --help`

[Review and stop subscriptions](docs/hooks.md#review-and-stop-subscriptions) · [#410](https://github.com/troylar/dailies/issues/410)

## 0.5.1.dev32 · Preview

**Keep subscription audiences separate** · 2026-12-16

### Subscription audiences

Choose one audience for a local dashboard. Reads, receipts and totals stay in the selected group.

`dailies subscription create --help`

[Separate subscription audiences](docs/hooks.md#separate-subscription-audiences) · [#408](https://github.com/troylar/dailies/issues/408)

## 0.5.1.dev31 · Preview

**Follow progress across approved issues** · 2026-12-16

### Subscription rollups

Read one task total across approved local subscriptions. Repeated issues count once. Missing permission withholds the entire result.

`dailies subscription rollup --help`

[Combine approved issues](docs/hooks.md#combine-approved-issues) · [#406](https://github.com/troylar/dailies/issues/406)

## 0.5.1.dev30 · Preview

**Check progress without reading issue details** · 2026-12-16

### Scoped task counts

An operator can allow one local subscription to read current task counts for one issue. Existing subscriptions keep their permissions.

`dailies subscription counts --help`

[Read current task counts](docs/hooks.md#read-current-task-counts) · [#404](https://github.com/troylar/dailies/issues/404)

## 0.5.1.dev29 · Preview

**Keep running tools in view** · 2026-12-16

### Running tool visibility

A burst of finished calls from another session no longer hides a recent running tool in the CLI or Agents view.

`dailies activity --help`

[Track regular assistant sessions](docs/assistants.md#track-regular-assistant-sessions) · [#400](https://github.com/troylar/dailies/issues/400)

## 0.5.1.dev28 · Preview

**Review the next shift’s issue plan** · 2026-12-16

### Issue plan exchange

Preview one issue and its dependencies before sharing a pinned copy with a designated receiver.

`dailies team-plan --help`

[Share a reviewed issue plan](docs/team-dashboard.md#share-a-reviewed-issue-plan) · [#396](https://github.com/troylar/dailies/issues/396)

## 0.5.1.dev27 · Preview

**Publish one update to selected folders** · 2026-12-16

### Publisher copies

Queue once and check which folders have a matching copy before retrying an interrupted write.

`dailies team-outbox --help`

[Publish to multiple folders](docs/team-dashboard.md#publish-to-multiple-folders) · [#394](https://github.com/troylar/dailies/issues/394)

## 0.5.1.dev26 · Preview

**Receive progress from multiple folders** · 2026-12-16

### Progress folders

Scan up to eight selected folders together. Mirrored copies advance progress once.

`dailies team-receive --help`

[Receive from multiple folders](docs/team-dashboard.md#receive-from-multiple-folders) · [#392](https://github.com/troylar/dailies/issues/392)

## 0.5.1.dev25 · Preview

**Keep partial exports out of the destination** · 2026-12-16

### Local exports

Local attachment exports appear at the requested name only after the copy finishes. Existing files keep their contents.

`dailies attach --help`

[Export a local revision](docs/web.md#export-a-local-revision) · [#195](https://github.com/troylar/dailies/issues/195)

## 0.5.1.dev24 · Preview

**See which tasks can overlap** · 2026-12-16

### Partial dependencies

Watchlists let independent tasks run alongside prerequisites when only part of an issue depends on them.

`dailies rollup --help`

[Overlap part of an issue](docs/web.md#overlap-part-of-an-issue) · [#386](https://github.com/troylar/dailies/issues/386)

## 0.5.1.dev23 · Preview

**Review changed tasks before accepting a handoff** · 2026-12-16

### Handoff scope

Changing the tasks linked to a requirement now prompts a fresh review before acceptance or acknowledgment.

`dailies handoff --help`

[Review a changed handoff](docs/hierarchy.md#review-a-changed-handoff) · [#384](https://github.com/troylar/dailies/issues/384)

## 0.5.1.dev22 · Preview

**See which tasks need an upstream issue** · 2026-12-16

### Task dependencies

Link a requirement to specific tasks. Check their progress and open waits from either issue.

`dailies depends --help`

[Link tasks to a requirement](docs/hierarchy.md#link-tasks-to-a-requirement) · [#381](https://github.com/troylar/dailies/issues/381)

## 0.5.1.dev21 · Preview

**Review a large backlog** · 2026-12-16

### Backlog reminders

Portfolio and Briefing skip formatting idle reminders beyond the visible list. The CLI still lists every alert.

`dailies attention --help`

[Review a large backlog](docs/web.md#review-a-large-backlog) · [#85](https://github.com/troylar/dailies/issues/85)

## 0.5.1.dev20 · Preview

**Keep updates during short database waits** · 2026-12-16

### Assistant callbacks

Concurrent assistants can wait briefly for a write. If the database stays busy, check activity for a missing update.

`dailies activity --help`

[Track regular assistant sessions](docs/assistants.md#track-regular-assistant-sessions) · [#378](https://github.com/troylar/dailies/issues/378)

## 0.5.1.dev19 · Preview

**Spot cycles among dependent issues** · 2026-12-16

### Dependency cycles

See which dependent issues are waiting on each other. Follow a link into the loop from Hierarchy.

`dailies depends --help`

[Trace a dependency](docs/hierarchy.md#trace-a-dependency) · [#376](https://github.com/troylar/dailies/issues/376)

## 0.5.1.dev18 · Preview

**Keep routine reviews out of recent work** · 2026-12-16

### Routine writers

Name a local writer check-in:daily to keep every note on the timeline without reordering work.

`dailies writer create --help`

[Keep scheduled check-ins out of recent work](docs/hooks.md#keep-scheduled-check-ins-out-of-recent-work) · [#373](https://github.com/troylar/dailies/issues/373)

## 0.5.1.dev17 · Preview

**Keep tied issues in the same order** · 2026-12-16

### Portfolio order

Keep paused issues in the same recent order across Portfolio and Briefing, even after a routine check-in. Avoid sorting the full portfolio twice.

`dailies briefing --help`

[Web performance](docs/web.md#web-performance) · [#85](https://github.com/troylar/dailies/issues/85)

## 0.5.1.dev16 · Preview

**Scan agent activity by session** · 2026-12-16

### Grouped tool calls

See running tools and failures first. Expand a session to inspect individual calls and timings.

`dailies activity --help`

[Track regular assistant sessions](docs/assistants.md#track-regular-assistant-sessions) · [#370](https://github.com/troylar/dailies/issues/370)

## 0.5.1.dev15 · Preview

**See how long a handoff has taken** · 2026-12-16

### Handoff timing

See how long the current action has been open and when the whole handoff finished.

`dailies shift --help`

[Shift receipts](docs/web.md#shift-receipts) · [#368](https://github.com/troylar/dailies/issues/368)

## 0.5.1.dev14 · Preview

**See what downstream teams need** · 2026-12-16

### Downstream requirements

Open Blocks in Hierarchy to see each dependent’s task progress and what it needs from the next issue on its path.

`dailies depends --help`

[Trace a dependency](docs/hierarchy.md#trace-a-dependency) · [#360](https://github.com/troylar/dailies/issues/360)

## 0.5.1.dev13 · Preview

**Refresh a Bitbucket Cloud pull request** · 2026-12-16

### Bitbucket Cloud refresh

Read one Bitbucket Cloud pull request into local repository evidence. Check the actual target and source revision before relying on reported builds.

`dailies repo --help`

[Refresh one Bitbucket Cloud pull request](docs/repository-status.md#refresh-one-bitbucket-cloud-pull-request) · [#40](https://github.com/troylar/dailies/issues/40)

## 0.5.1.dev12 · Preview

**Compare your branch with its cached target** · 2026-12-16

### Local branch distance

Compare HEAD with a locally cached target branch before opening a PR. Missing and shallow history keep the distance unknown.

`dailies repo-distance --help`

[Compare a local branch](docs/repository-status.md#compare-a-local-branch) · [#357](https://github.com/troylar/dailies/issues/357)

## 0.5.1.dev11 · Preview

**Find open pull requests by repository** · 2026-12-16

### Open pull requests

List one page of inbound pull requests from GitHub or Bitbucket Data Center. Check the source and target before choosing a pull request to refresh.

`dailies repo-open --help`

[Find open pull requests](docs/repository-status.md#find-open-pull-requests) · [#355](https://github.com/troylar/dailies/issues/355)

## 0.5.1.dev10 · Preview

**Browse issues with the keyboard on narrow screens** · 2026-12-16

### Work browser focus

Use Tab to stay inside the open work browser. Escape returns to the previous control. Choose an issue to move focus to its heading.

`dailies web --help`

[Browse with the keyboard](docs/web.md#browse-with-the-keyboard) · [#351](https://github.com/troylar/dailies/issues/351)

## 0.5.1.dev9 · Preview

**See what is running alongside a blocker** · 2026-12-16

### Parallel activity

See active tasks and steps beside blockers. Check the last report for quiet steps and the timer expiry for stale tasks before resuming.

`dailies show --help`

[Check parallel work](docs/web.md#check-parallel-work) · [#349](https://github.com/troylar/dailies/issues/349)

## 0.5.1.dev8 · Preview

**Follow a dependency across projects** · 2026-12-16

### Dependency paths

Open Hierarchy to see direct and indirect dependents. Follow a via link back toward the prerequisite. Issues reached by several paths count once.

`dailies depends --help`

[Trace a dependency](docs/hierarchy.md#trace-a-dependency) · [#345](https://github.com/troylar/dailies/issues/345)

## 0.5.1.dev7 · Preview

**Keep a test open while checks are running** · 2026-12-16

### Partial checks

Use --partial to record which checks passed or failed and what remains. The task keeps its status, timer and any open wait.

`dailies result --help`

[Record a partial check](docs/working-day.md#partial-checks) · [#343](https://github.com/troylar/dailies/issues/343)

## 0.5.1.dev6 · Preview

**See which team reports count** · 2026-12-16

### Team dashboard

Encrypted reports unavailable to your key now share one expandable notice. Check the publisher IDs there if you expected access.

`dailies web --help`

[Share work with your team](docs/team-dashboard.md) · [#334](https://github.com/troylar/dailies/issues/334)

## 0.5.1.dev5 · Preview

**Keep progress when a grant changes** · 2026-12-16

### Membership changes

The receiver checks your local grant before saving membership and again before saving work. If the file changed, confirm the current grant before retrying.

`dailies team-receive --help`

[Recover after a grant change](docs/team-dashboard.md#recover-after-a-grant-change) · [#331](https://github.com/troylar/dailies/issues/331)

## 0.5.1.dev4 · Preview

**Find a missing team update** · 2026-12-16

### Offline comparison

Compare queued and accepted batches privately. Find an unseen last update even when the receiver shows Current.

`dailies team-compare --help`

[Compare offline positions](docs/team-dashboard.md#compare-offline-positions) · [#327](https://github.com/troylar/dailies/issues/327)

## 0.5.1.dev3 · Preview

**Resume sharing after an interruption** · 2026-12-16

### Snapshot recovery

Publish again from the original tracker after an interrupted write. A skipped revision keeps the last valid report available while you retry.

`dailies share --help`

[Check the last report](docs/team-dashboard.md#resume-an-interrupted-publication) · [#325](https://github.com/troylar/dailies/issues/325)

## 0.5.1.dev2 · Preview

**See which work depends on your team** · 2026-12-16

### Assistant versions

Check the CLI, skill and OpenCode plugin together before switching previews. Keep local edits for manual comparison.

`dailies init --all --check`

[Check skills and plugins](docs/assistants.md#match-skills-and-plugins-to-the-cli) · [#322](https://github.com/troylar/dailies/issues/322)

### Dependency impact

See which prerequisite affects the most watched issues, follow indirect links and review cycles before planning the work.

`dailies team-dependency combined --help`

[Rank dependency impact](docs/team-dashboard.md#rank-dependency-impact) · [#320](https://github.com/troylar/dailies/issues/320)

### Saved watchlists

Check dependencies across a saved dashboard. Follow a pinned release or see what changed for every issue in a project.

`dailies team-dependency combined --help`

[Check a saved dashboard](docs/team-dashboard.md#check-a-saved-dashboard) · [#318](https://github.com/troylar/dailies/issues/318)

### Publisher agreement

Compare reports from different teammates. See shared work once and find disagreements before relying on a task total.

`dailies team-dependency combined --help`

[Compare multiple publishers](docs/team-dashboard.md#compare-multiple-publishers) · [#316](https://github.com/troylar/dailies/issues/316)

### Shared requirements

See which issues depend on the same work. Count each upstream report once and keep disputed or outdated counts out of the total.

`dailies team-dependency overview --help`

[Group shared dependencies](docs/team-dashboard.md#group-shared-dependencies) · [#314](https://github.com/troylar/dailies/issues/314)

### Saved matches

Save a confirmed upstream issue in your receiving vault. Check its latest task counts without retyping the publisher issue or stream.

`dailies team-dependency --help`

[Reuse a confirmed match](docs/team-dashboard.md#reuse-a-confirmed-match) · [#312](https://github.com/troylar/dailies/issues/312)

### Dependency check

Compare a private requirement with one received issue. See stale reports and missing batches before deciding whether to resume work.

`dailies team-progress --help`

[Compare a team dependency](docs/team-dashboard.md#compare-a-team-dependency) · [#310](https://github.com/troylar/dailies/issues/310)

### Installed recovery

Rehearse an upgrade on a disposable store. Installed CLI checks now verify the original five events after restore and retry an empty backup.

`dailies backup --help`

[Rehearse a restore](docs/recovery.md#rehearse-on-a-new-path) · [#308](https://github.com/troylar/dailies/issues/308)

### Folder setup

Prepare a new stream without typing identifiers or timestamps. Check the recipient’s local copy before sending the first update.

`dailies team-grant --help`

[Set up one stream](docs/team-dashboard.md#set-up-one-stream) · [#306](https://github.com/troylar/dailies/issues/306)

### Offline suspension

Stop a configured publisher stream while its folder is offline. Preview the change and keep queued updates for review.

`dailies team-suspend --help`

[Suspend a publisher](docs/team-dashboard.md#suspend-an-offline-publisher) · [#304](https://github.com/troylar/dailies/issues/304)

### Outbox check

Find missing or changed progress files before replaying an update. Check the local folder without sending anything.

`dailies team-outbox --help`

[Check queued files](docs/team-dashboard.md#check-queued-files) · [#302](https://github.com/troylar/dailies/issues/302)

### Stream progress

See the latest task counts for each issue in a receiving vault. Spot missing batches and conflicts before relying on the totals.

`dailies team-progress --help`

[Inspect received issues](docs/team-dashboard.md#inspect-received-issues) · [#300](https://github.com/troylar/dailies/issues/300)

### Writer receipts

Check whether a progress note arrived without sending it again. See when it landed and whether it was withdrawn.

`dailies writer receipts --help`

[Check a request](docs/hooks.md#did-the-note-arrive) · [#298](https://github.com/troylar/dailies/issues/298)

### Local writers

Give a trusted local tool a time limit and one issue. Retry a progress note without posting it twice.

`dailies writer --help`

[Post a progress note](docs/hooks.md#post-a-progress-note) · [#296](https://github.com/troylar/dailies/issues/296)

### Local subscriptions

Let a trusted tool poll new changes for one project. Set a lifetime, acknowledge each page and revoke access to that subscription.

`dailies subscription --help`

[Poll a project](docs/hooks.md#poll-a-local-subscription) · [#293](https://github.com/troylar/dailies/issues/293)

### Change feed

Let a trusted reader track changes in one project without sending titles, note text or actor details. Use --metadata-only with events or hook.

`dailies events --help`

[Read change metadata](docs/hooks.md#send-only-change-metadata) · [#291](https://github.com/troylar/dailies/issues/291)

### Shift inbox

Find local handoffs in Needs you. Review the requested plan and see who acts next without changing ownership.

`dailies inbox --filter needs-you`

[Review a handoff](docs/web.md#shift-receipts) · [#289](https://github.com/troylar/dailies/issues/289)

### Hook pauses

Pause one named consumer while others keep working. Review its history and release each hold before restarting.

`dailies sharing --help`

[Pause a consumer](docs/hooks.md#pause-one-named-hook) · [#287](https://github.com/troylar/dailies/issues/287)

### ML-DSA retirement notices

Use a dedicated ML-DSA-65 authority for retirement proposals. Receivers verify the independently trusted fingerprint before accepting a notice.

`dailies team-notice-keygen --help`

[Choose ML-DSA](docs/team-dashboard.md#sign-a-notice-with-ml-dsa-65) · [#283](https://github.com/troylar/dailies/issues/283)

### Signed retirement notices

Review a signed request to retire a publisher. Each receiver decides whether to apply it locally.

`dailies team-notice --help`

[Review a notice](docs/team-dashboard.md#review-a-signed-retirement-notice) · [#281](https://github.com/troylar/dailies/issues/281)

### Recover retirements

Recover missing publisher retirements from a private record file and a separately trusted checkpoint when restoring an older backup.

`dailies retirement-checkpoint --help`

[Recover missing decisions](docs/recovery.md#recover-missing-retirements-on-a-replacement-device) · [#279](https://github.com/troylar/dailies/issues/279)

### Check retired publishers

Compare a backup with your saved retirement checkpoint before trusting a restored receiver.

`dailies retirement-checkpoint --json`

[Check a backup](docs/recovery.md#check-publisher-retirements-before-restoring) · [#277](https://github.com/troylar/dailies/issues/277)

### Profile photos

Preview a photo in the dashboard or use profile --preview in a protected workspace. Keep initials or explicitly request one Gravatar lookup.

`dailies profile --help`

[Choose a photo](docs/web.md#profile-photos) · [#186](https://github.com/troylar/dailies/issues/186)

### Issue dependencies

Open Hierarchy to see dependencies and the issues you block. Ambiguous team reports are flagged separately so local conditions stay together and cycles stay visible.

`dailies depends APP-7 --add local:API-4 --condition 'Approve the contract'`

[Track dependencies](docs/hierarchy.md#dependencies) · [#150](https://github.com/troylar/dailies/issues/150)

### Issue context

Explain why an issue matters above its chart. Description edits and routine check-ins preserve recent work order and idle reminders in the CLI and dashboard.

`dailies describe APP-7 'Let the next shift verify a fix while the sender keeps ownership.'`

[Explain an issue](docs/web.md#issue-context) · [#77](https://github.com/troylar/dailies/issues/77)

## 0.5.1.dev1 · Preview

**Plan through delivery** · 2026-12-15

### Offline client board

Reply to a shared story message and check the original question during review. Priority receipts show which stories moved. Use --rehearse for practice.

`dailies client-board examples/client-board.yaml -o client.html`

[Build a client board](docs/reports.md#export-a-client-board) · [#194](https://github.com/troylar/dailies/issues/194)

### Workflow preview

Preview schemes offline. On unmanaged issues, use workflow to sign local moves, check evidence and migrate states. Native delivery stays separate.

`dailies scheme examples/schemes.yaml Checkout`

[Try a scheme](docs/teams.md#preview-workflow-schemes) · [#193](https://github.com/troylar/dailies/issues/193)

### Background dashboard

Keep the dashboard running after closing the terminal. Reopen it from another shell with the same workspace and options, or stop it with web stop.

`dailies web start`

[Manage the server](docs/web.md#background-dashboard) · [#197](https://github.com/troylar/dailies/issues/197)

### Issue navigation

Follow an issue into each milestone, see its tasks and return to the project.

`dailies milestones show Portal`

[Explore milestones](docs/web.md) · [#244](https://github.com/troylar/dailies/issues/244)

### Milestone details

Follow an issue to a milestone in the terminal and see which other issues contribute.

`dailies milestones show --demo --milestone profile`

[Inspect one outcome](docs/milestones.md#follow-an-issue-to-a-milestone) · [#248](https://github.com/troylar/dailies/issues/248)

### Work sidebar

Workspace search, personal requests and issue filters now have separate sections.

`dailies web`

[Filter work](docs/web.md) · [#245](https://github.com/troylar/dailies/issues/245)

### Priority menu

Read each priority option on one line, including the selected checkmark.

`dailies web`

[Choose an order](docs/web.md) · [#243](https://github.com/troylar/dailies/issues/243)

### Issue filters

Narrow the Issues sidebar by status or combine several states across the backlog.

`dailies list --status in-progress --status blocked`

[Filter by status](docs/web.md#filter-issues-by-status) · [#192](https://github.com/troylar/dailies/issues/192)

### Project budgets

Set a local attachment budget across issues. Capped saves stop if a file’s project is missing or differs from its plan.

`dailies attach APP-7 --limits`

[Set a project limit](docs/web.md#project-attachment-budgets) · [#190](https://github.com/troylar/dailies/issues/190)

### Storage breakdown

Inspect reusable database pages and see how much space attachments and profile photos occupy.

`dailies storage --breakdown`

[Inspect database pages](docs/recovery.md#database-pages) · [#188](https://github.com/troylar/dailies/issues/188)

### Profile photos

Preview a local image in a protected workspace. Keep initials or explicitly request one Gravatar lookup.

`dailies profile --help`

[Choose a photo](docs/web.md#profile-photos) · [#186](https://github.com/troylar/dailies/issues/186)

### Hook receipts

Inspect a named consumer’s scope and checkpoint. Opt into bounded retries for idempotent consumers.

`dailies receipt --help`

[Check delivery](docs/hooks.md#delivery-receipts) · [#182](https://github.com/troylar/dailies/issues/182)

### Assistant startup

Native hooks skip the full command parser. Existing assistant settings keep working.

`dailies observe --help`

[Check native hooks](docs/assistants.md#native-hooks) · [#242](https://github.com/troylar/dailies/issues/242)

### Local kits

Export pinned guides and checklists in an offline kit. Verify publishers directly or against a signed project roster.

`dailies kit --help`

[Inspect a kit](docs/web.md#local-kits) · [#180](https://github.com/troylar/dailies/issues/180)

### Dashboard reports

Review timing coverage and historical estimate errors. Capture HTML and Markdown together from one dashboard revision.

`dailies report --help`

[Capture a report](docs/web.md#dashboard-reports) · [#173](https://github.com/troylar/dailies/issues/173)

### Saved dashboards

Group projects or watched issues in a live dashboard. Pin a layout revision and reuse its sections without sharing work data.

`dailies views`

[Build a dashboard](docs/web.md#saved-dashboards) · [#172](https://github.com/troylar/dailies/issues/172)

### Personal inbox

See direct requests and the latest reply in each followed discussion. Set local quiet hours, mark items read or snooze them without changing work.

`dailies inbox`

[Set quiet hours](docs/web.md#personal-inbox) · [#170](https://github.com/troylar/dailies/issues/170)

### Discussions

Keep local threaded discussions with multiline notes, replies and corrections. Link to a specific message or anchor a thread to an issue, task or file.

`dailies thread APP-7`

[Discuss local work](docs/web.md#discussions) · [#161](https://github.com/troylar/dailies/issues/161)

### Title corrections

Correct an issue or task title with a reason. Earlier wording stays in history and a stale edit stops for review.

`dailies show APP-7 --json`

[Correct a title](docs/web.md#corrections) · [#163](https://github.com/troylar/dailies/issues/163)

### Attachment limits

Set file and issue budgets in team YAML. Check a file before adding it and see when your issue approaches its limit.

`dailies attach APP-7 --limits`

[Set file budgets](docs/web.md#attachment-limits) · [#165](https://github.com/troylar/dailies/issues/165)

### Evidence storage

Identical file copies on an issue share storage. See how many bytes you saved without dropping revisions.

`dailies attach APP-7 --usage`

[Measure space](docs/web.md#evidence-storage) · [#164](https://github.com/troylar/dailies/issues/164)

### File history

Pin the exact local copy you reviewed. Compare competing edits and restore a previous file as a new revision.

`dailies attach APP-7 --json`

[Review revisions](docs/web.md#file-history) · [#160](https://github.com/troylar/dailies/issues/160)

### Approval simulation

Try different roles and independent review counts per project before adopting a workflow. No permissions are granted.

`dailies permissions examples/permissions.yaml Studio skill.publish --proposer maya --reviewer jo`

[Try team rules](docs/rollouts.md#simulate-permissions) · [#155](https://github.com/troylar/dailies/issues/155)

### Local attachments

Keep screenshots and reports with the issue. List local files under the title and save a copy from the CLI.

`dailies attach APP-7 --add screenshot.png`

[Attach evidence](docs/web.md#local-attachments) · [#154](https://github.com/troylar/dailies/issues/154)

### Issue context

Explain why an issue matters above its chart. Edit the description without moving the issue up the work list.

`dailies describe APP-7 'Let the next shift verify a fix while the sender keeps ownership.'`

[Explain an issue](docs/web.md#issue-context) · [#153](https://github.com/troylar/dailies/issues/153)

### Shift receipts

Record a verification request or ownership transfer on one device. Check the reviewed plan before accepting work and keep a receipt for each step.

`dailies shift APP-7`

[Record a local handoff](docs/web.md#shift-receipts) · [#152](https://github.com/troylar/dailies/issues/152)

### Issue dependencies

Record what must happen upstream. Open Hierarchy to see dependencies and the issues you block, without changing task totals.

`dailies depends APP-7 --add local:API-4 --condition 'Approve the contract'`

[Track dependencies](docs/hierarchy.md#dependencies) · [#150](https://github.com/troylar/dailies/issues/150)

### Storage trends

Save a daily sample to compare database growth over 7 and 30 days. Select the full vault directory for protected workspaces, where history stays off.

`dailies storage --record-day`

[Track daily growth](docs/recovery.md#daily-growth) · [#148](https://github.com/troylar/dailies/issues/148)

### Keyboard navigation

Press Enter on a milestone in Briefing to focus its heading in Portfolio. Tab continues into its issues.

`dailies web --demo`

[Explore milestones](docs/milestones.md#remaining-task-time) · [#146](https://github.com/troylar/dailies/issues/146)

### Milestone estimates

Compare remaining task time across milestones in Briefing and Portfolio. See why a range is missing when work is on hold or history is thin.

`dailies milestones show --demo`

[Understand remaining task time](docs/milestones.md#remaining-task-time) · [#144](https://github.com/troylar/dailies/issues/144)

### Environment check

Compare assistant skills and native hooks in your home and project folders. Unrelated Claude and Codex settings no longer count as duplicate hooks.

`dailies environment`

[Compare setup](docs/assistants.md#compare-user-and-project-setup) · [#140](https://github.com/troylar/dailies/issues/140)

### Storage usage

Open Help → Local storage to measure the database and its journals. Compare free space with a reserve without changing settings.

`dailies storage --reserve-mib 1024`

[Measure local storage](docs/recovery.md#local-storage) · [#138](https://github.com/troylar/dailies/issues/138)

### Saved estimates

Open Remaining work on a saved dashboard to see time and dependency order for up to 25 issues. Use the displayed layout or a pinned revision.

`dailies rollup --dashboard handoff`

[Check remaining work](docs/web.md#remaining-work-on-a-saved-dashboard) · [#260](https://github.com/troylar/dailies/issues/260)

### Task order

See which watched issues can run together and how dependencies change remaining task time. Check unclear links before trusting an estimate.

`dailies rollup API-24 WEB-14 QA-12`

[Check task order](docs/web.md#watch-a-group-of-issues) · [#258](https://github.com/troylar/dailies/issues/258)

### Watchlists

Compare task progress, issue delivery and milestone forecasts in CLI and web Briefing. Catch up on the last three or seven calendar days without routine check-ins crowding out recent work.

`dailies rollup --help`

[Follow progress](docs/web.md#watch-a-group-of-issues) · [#135](https://github.com/troylar/dailies/issues/135)

### Missed heartbeats

New timed commands show as stale after 15 minutes without a heartbeat. Manual timers and older runs keep their 90-minute window.

`dailies activity APP-42`

[Check a silent command](docs/help.md#a-timed-command-was-interrupted) · [#238](https://github.com/troylar/dailies/issues/238)

### Branch attribution

Connect a dedicated checkout to its issue once. Repeating the link keeps the issue in place and recent matching calls become visible.

`dailies link APP-42 --current-branch`

[Connect a feature branch](docs/assistants.md#connect-a-feature-branch) · [#240](https://github.com/troylar/dailies/issues/240)

### Interrupted timers

A normal termination request stops the timed child and releases its lane for a retry on macOS and Linux.

`dailies time --help`

[Recover a timer](docs/help.md#a-timed-command-was-interrupted) · [#226](https://github.com/troylar/dailies/issues/226)

### Withdrawal checkpoint

Save a fingerprint of local withdrawal receipts. Require it when restoring an older backup to catch missing receipts before opening the recovered workspace.

`dailies withdrawal-checkpoint --json`

[Check receipts](docs/recovery.md#check-withdrawal-receipts-before-restoring) · [#234](https://github.com/troylar/dailies/issues/234)

### Publisher migration

Convert an offline publisher backup without losing queued progress batches. The restored protected workspace keeps publication disabled.

`dailies vault-import --help`

[Convert a backup](docs/recovery.md#offline-conversion) · [#232](https://github.com/troylar/dailies/issues/232)

### Folder watcher

Follow a shared progress folder. Get a receipt when the picture changes and see when the folder goes offline or comes back.

`dailies team-receive --help`

[Follow a folder](docs/team-dashboard.md#follow-a-progress-folder) · [#230](https://github.com/troylar/dailies/issues/230)

### Folder receipt

Receive progress from a shared folder in one pass. See which batches advanced, which need review and which position to request next.

`dailies team-receive --help`

[Scan a folder](docs/team-dashboard.md#receive-a-folder-in-one-pass) · [#228](https://github.com/troylar/dailies/issues/228)

### Progress batches

Send selected issue counts to one protected receiver. Inspect missing batches, retry a local write and withhold disputed progress.

`dailies team-receive --help`

[Exchange progress](docs/team-dashboard.md#exchange-progress-batches) · [#224](https://github.com/troylar/dailies/issues/224)

### Stop retired streams

Retiring a publisher now stops encrypted progress imports on this receiver, even when the watched folder is offline.

`dailies team-receive --help`

[Review stream status](docs/team-dashboard.md#publish-and-receive) · [#273](https://github.com/troylar/dailies/issues/273)

### Retire a publisher

Keep a lost publisher’s signing key blocked on this receiver even if an older trust file returns.

`dailies team-retire --help`

[Replace a publisher](docs/team-dashboard.md#retire-a-lost-publisher-on-this-receiver) · [#271](https://github.com/troylar/dailies/issues/271)

### Team checkpoints

Record verified shared-folder revisions and recipient exclusions so a restart cannot display a superseded report.

`dailies team-checkpoint --help`

[Keep a checkpoint](docs/team-dashboard.md#keep-a-checkpoint-across-restarts) · [#222](https://github.com/troylar/dailies/issues/222)

### Encrypted team summaries

Publish a signed summary encrypted for selected recipients using hybrid ML-KEM-768 and X25519.

`dailies team-keygen --help`

[Encrypt summaries](docs/team-dashboard.md#encrypt-summaries-for-selected-recipients) · [#220](https://github.com/troylar/dailies/issues/220)

### Signed team snapshots

Require a trusted publisher key, approved projects and a minimum revision for shared-folder summaries.

`dailies web --help`

[Verify publishers](docs/team-dashboard.md#require-signed-snapshots) · [#218](https://github.com/troylar/dailies/issues/218)

### Team conflicts

A newer report no longer hides conflicting copies of an earlier revision still visible in the shared folder. Other contributors stay visible.

`dailies share --help`

[Reconcile snapshots](docs/team-dashboard.md) · [#134](https://github.com/troylar/dailies/issues/134)

### Policy confirmation

After a restore, see which projects still need a trusted policy checkpoint before you can resume sharing.

`dailies sharing status`

[Review restored rules](docs/recovery.md#confirm-restored-policies) · [#132](https://github.com/troylar/dailies/issues/132)

### Publication pause

Pause outbound reports, event delivery, team sharing and milestone exports while local work continues. Restored databases start paused for review.

`dailies sharing status`

[Review publication](docs/recovery.md#pause-publication) · [#130](https://github.com/troylar/dailies/issues/130)

### Delivery timeline

Open a withdrawn note’s delivery status from the timeline. Follow named hooks as they reconnect without resending events.

`dailies withdraw --help`

[Open the report](docs/web.md#withdrawing-a-note) · [#128](https://github.com/troylar/dailies/issues/128)

### Withdrawal delivery

Withdrawal delivery follows the original project. A checkpoint without a receipt now shows as unconfirmed.

`dailies withdraw --help`

[Check delivery](docs/hooks.md#check-withdrawal-delivery) · [#126](https://github.com/troylar/dailies/issues/126)

### Note receipts

Note confirmations return an ID without repeating the body. JSON callers should read note for the reference and use the timeline for content.

`dailies note --help`

[Use the receipt](docs/recovery.md#withdraw-a-note) · [#124](https://github.com/troylar/dailies/issues/124)

### Decision recovery

New decision redactions leave local receipts so restoring an older backup can preserve the withdrawal and replacement link.

`dailies decision --help`

[Verify a revision](docs/web.md#decision-log) · [#122](https://github.com/troylar/dailies/issues/122)

### Note withdrawal

Withdraw a specific note by ID. Local receipts reapply the marker during a restore under the same account.

`dailies withdraw --help`

[Withdraw a note](docs/recovery.md#withdraw-a-note) · [#120](https://github.com/troylar/dailies/issues/120)

### Sensitive content

Catch common credential patterns locally before recording issue updates or sending reports, team snapshots and event pages.

`dailies note --help`

[Review screening limits](docs/recovery.md#sensitive-content) · [#118](https://github.com/troylar/dailies/issues/118)

### Recovery interruption

Protected copies now appear in one rename after verification. An interrupted restore can be retried in a fresh directory.

`dailies restore --help`

[Check a restore](docs/recovery.md#encrypted-backup) · [#116](https://github.com/troylar/dailies/issues/116)

### Offline conversion

Offline conversion stops on unknown or changed indexes. Restore and verify the new encrypted archive before switching workspaces.

`dailies vault-import --help`

[Convert an offline copy](docs/recovery.md#offline-conversion) · [#114](https://github.com/troylar/dailies/issues/114)

### Encrypted backup

Back up an encrypted workspace with an independent OS key and restore into a new directory under the same login.

`dailies backup --help`

[Restore a protected copy](docs/recovery.md#encrypted-backup) · [#112](https://github.com/troylar/dailies/issues/112)

### Protected workspaces

Try a fresh encrypted local workspace with SQLCipher and your OS key service. Use sample data only. No automatic migration.

`dailies vault-create --help`

[Try an encrypted workspace](docs/recovery.md#protected-workspaces) · [#110](https://github.com/troylar/dailies/issues/110)

### Storage check

Inspect local space and SQLite sidecars. Check an offline snapshot without applying a migration. Legacy databases stay unchanged.

`dailies storage-check`

[Inspect storage](docs/recovery.md#storage-check) · [#106](https://github.com/troylar/dailies/issues/106)

### Formatted notes

Start a local issue from the empty Work view guide. Use Markdown with theme-aware inline code. Earlier notes stay literal.

`dailies note APP-42 "**Next** Review the invite" --markdown`

[Format a note](docs/start.md#formatted-notes) · [#104](https://github.com/troylar/dailies/issues/104)

### Decision log

Search local decisions with Ctrl or Command + K. Follow a replacement from the original link and withdraw an earlier decision from current results.

`dailies search TERM`

[Find decisions](docs/web.md#decision-log) · [#102](https://github.com/troylar/dailies/issues/102)

### Revision evidence

Bind Preflight receipts to a recorded PR. A changed PR head marks evidence stale. Reported results remain distinct from checkout verification.

`dailies preflight KEY`

[Check revisions](docs/preflight.md#bind-a-receipt-to-a-pull-request) · [#100](https://github.com/troylar/dailies/issues/100)

### Pinned drafts

Preview an issue plan locally. Compare a saved pin with changes to tasks, milestones and pull requests without including private notes.

`dailies handoff KEY`

[Compare handoffs](docs/web.md#local-handoff-drafts) · [#98](https://github.com/troylar/dailies/issues/98)

### Resume summary

Open a local issue to see the next action, last recorded result and direct requests. Routine check-ins leave the last meaningful change intact.

`dailies show KEY`

[Return to an issue](docs/web.md#resume-summary) · [#254](https://github.com/troylar/dailies/issues/254)

### Roadmap order

Sort by rank, priority or dates. Share planning fields by choice and compare conflicting reports in Team.

`dailies list --sort roadmap`

[Plan work](docs/web.md#roadmap-order) · [#93](https://github.com/troylar/dailies/issues/93)

### Assistant continuity

Check recent live calls from the CLI. Pauses flag uncertain timing and project filters exclude unlinked activity.

`dailies activity KEY`

[Inspect tool activity](docs/assistants.md#track-regular-assistant-sessions) · [#92](https://github.com/troylar/dailies/issues/92)

### Private defaults

Automatic PyPI checks now require opt-in. Live issue details and CLI JSON include stable local workspace, issue and task IDs.

`dailies show KEY --json`

[Local identity](docs/web.md#local-identity) · [#90](https://github.com/troylar/dailies/issues/90)

### Delivery planning

Assistants plan required checks, review and merge before reporting completion. The shared skill and OpenCode plugin carry the Dailies version.

`dailies init --all --check`

[Define done](docs/assistants.md#define-done-before-work-starts) · [#88](https://github.com/troylar/dailies/issues/88)

### Dashboard refresh

Portfolio counts tasks and statuses in one pass per project. Portfolio and Briefing reuse unchanged summaries and keep timers current.

`dailies web`

[Measure web performance](docs/web.md#web-performance) · [#85](https://github.com/troylar/dailies/issues/85)

### Live assistant activity

Follow tools from regular assistant sessions in the live dashboard. Dailies links activity to an issue when a checkout matches a known branch.

`dailies integrate --user --check`

[Follow regular sessions](docs/assistants.md#track-regular-assistant-sessions) · [#81](https://github.com/troylar/dailies/issues/81)

### Skill updates

Check installed skill versions and refresh recognized older copies during upgrades. Customized files stay yours.

`dailies update --skills`

[Upgrade assistant skills](docs/assistants.md#upgrade-assistant-skills) · [#79](https://github.com/troylar/dailies/issues/79)

### Sidebar priorities

Pin important issues, give low-priority work its own place, and record routine check-ins without moving older work up the sidebar.

`dailies web`

[Organize the issue list](docs/web.md#sidebar-priority) · [#77](https://github.com/troylar/dailies/issues/77)

### Issue updates

Scan event types, outcomes and sources in the handoff and timeline. Open long evidence, see recorded commits and linked tasks, and follow pull request links. Wait updates identify when a previous wait ended.

`dailies web`

[Read the handoff](docs/web.md#update-sources) · [#75](https://github.com/troylar/dailies/issues/75)

### Attention layout

The Needs attention label stays intact when an issue has long blocker notes. The evidence wraps below the label on phones.

`dailies web`

[Read requests and blockers](docs/web.md#waiting-on-you) · [#73](https://github.com/troylar/dailies/issues/73)

## 0.5.0 · Released

**Pick up where your agents left off** · 2026-12-14

### Changelog

Open What’s new to search releases by feature or issue. In the terminal, use --latest for this build.

`dailies changelog --latest`

[Browse releases](docs/web.md#whats-new) · [#6](https://github.com/troylar/dailies/issues/6)

### Updates

The live dashboard checks PyPI daily. Check on demand from the terminal and choose when to install a newer stable version.

`dailies update`

[Check for updates](docs/start.md#check-for-updates) · [#66](https://github.com/troylar/dailies/issues/66)

### Assistant guide

Use shorter status queries, follow an assigned wait through a handoff and check which timings you can trust.

`dailies init --all --check`

[Understand the evidence](docs/agents.md#how-much-can-i-trust-the-data) · [#65](https://github.com/troylar/dailies/issues/65)

### Project picker

Filter and sort work with theme-aware menus. Keep the selected request when it moves to another page.

`dailies web`

[Filter your work](docs/web.md#find-recent-work) · [#64](https://github.com/troylar/dailies/issues/64)

### Catch up

See what changed since your last visit, even across assistant switches. Mark updates seen without changing the issue.

`dailies web`

[See what changed](docs/web.md#since-you-last-looked) · [#63](https://github.com/troylar/dailies/issues/63)

### Issue order

Spot running work and the latest updates across projects. Switch to Oldest first to revisit quiet work or group issues by project.

`dailies web`

[Find recent work](docs/web.md#find-recent-work) · [#62](https://github.com/troylar/dailies/issues/62)

### Task details

Open linked PRs and branches beside each task. See recorded starts, finishes and active time. Enable local edits to attach links and control your timers. Active claims show who can pause them.

`dailies web --edit`

[Attach evidence](docs/web.md#task-details) · [#59](https://github.com/troylar/dailies/issues/59)

### Waiting on you

See who needs your input and for how long. Keep each wait separate from active work. Repeating the same request preserves its timer.

`dailies attention --mine`

[Track requests](docs/web.md#waiting-on-you) · [#60](https://github.com/troylar/dailies/issues/60)

### Sources

Use Pick up here to copy a handoff and see quiet sessions. Trace each update to its assistant, CLI, import or web session.

`dailies timeline APP-42`

[Trace an update](docs/web.md#update-sources) · [#61](https://github.com/troylar/dailies/issues/61)

### Native hooks

Follow local tools, retries and timings in Claude Code, Codex, OpenCode, Kiro and GitHub Copilot. Back up and merge existing user hooks with --merge. Ambiguous callbacks across pauses leave timing unknown. Status checks can inspect a missing store without creating it. Test results still require evidence.

`dailies integrate`

[Connect local tools](docs/assistants.md#native-hooks) · [#58](https://github.com/troylar/dailies/issues/58)

### Upgrade from 0.3

Stop older clients and back up schema 5 before migrating. Open waits stay visible and activity totals include intervals beyond the chart limit. Create a plan before following events.

`dailies info --json`

[Upgrade safely](docs/recovery.md#upgrade-from-03) · [#67](https://github.com/troylar/dailies/issues/67)

## 0.4.0 · Tagged

**A live view of your work** · 2026-12-14

### Demo tour

Follow a Portal pilot and a Dispatch release from planning to delivery. Export a standalone HTML demo that opens offline.

`dailies web --demo`

[Walk through the sample team](docs/web.md#explore-the-demo) · [#5](https://github.com/troylar/dailies/issues/5) · [#53](https://github.com/troylar/dailies/issues/53)

### Assistant skill

Guide an assistant through nested work, local checks, repository observations and handoffs. Ctrl+C preserves the assistant’s exit status.

`dailies init --all --dry-run`

[Verify your assistant setup](docs/assistants.md) · [#4](https://github.com/troylar/dailies/issues/4) · [#17](https://github.com/troylar/dailies/issues/17)

### Visual handbook

Follow a working day from a fresh plan through timed tests, review evidence and handoff. Compare the preview and published features.

`dailies web --demo`

[Follow a working day](docs/working-day.md) · [#51](https://github.com/troylar/dailies/issues/51)

### Python support

Use Python 3.11 or later. If your virtual environment uses an older Python, create a new one before installing.

`python3 --version`

[Install Dailies](docs/start.md#install-dailies) · [#50](https://github.com/troylar/dailies/issues/50) · [#55](https://github.com/troylar/dailies/issues/55)

### Web view

Search projects and follow an issue’s progress, tasks and timeline in your browser.

`dailies web --demo`

[Launch the web view](docs/web.md) · [#28](https://github.com/troylar/dailies/issues/28)

### Portfolio and briefing

Explore approved milestones and nested tasks across issues. Copy the day’s progress in light or dark mode.

`dailies web --demo`

[Explore your projects](docs/web.md#explore-the-demo) · [#30](https://github.com/troylar/dailies/issues/30)

### Agent activity

Compare reported workflow timings across issues and inspect individual attempts.

`dailies web --demo`

[Read workflow timings](docs/web.md#follow-agent-activity) · [#32](https://github.com/troylar/dailies/issues/32)

### Workflow forecast

See remaining active workflow effort from ten comparable runs, with the evidence and reasons to withhold.

`dailies web --demo`

[Read remaining effort](docs/web.md#estimate-remaining-effort) · [#34](https://github.com/troylar/dailies/issues/34)

### Repository evidence

Import revision-specific pull request, review, and check observations from a local file.

`dailies web --demo`

[Import repository observations](docs/repository-status.md) · [#36](https://github.com/troylar/dailies/issues/36)

### GitHub refresh

Read one GitHub pull request and record its source, target and check runs locally.

`dailies repo APP-42 --github 'example/portal#14'`

[Refresh a GitHub change](docs/repository-status.md#refresh-one-github-pull-request) · [#38](https://github.com/troylar/dailies/issues/38)

### Bitbucket Data Center refresh

Read a Data Center pull request from a configured HTTPS instance and record its state and revisions.

`dailies repo APP-42 --bitbucket-dc 'PROJ/portal#14'`

[Refresh a Data Center change](docs/repository-status.md#refresh-one-bitbucket-data-center-pull-request) · [#41](https://github.com/troylar/dailies/issues/41)

### Preflight

See the team’s required checks before pushing, including changed line coverage, repository coverage and test results.

`dailies preflight APP-42 --json`

[Check a branch before pushing](docs/preflight.md) · [#43](https://github.com/troylar/dailies/issues/43)

### Feature hierarchy

Group issues and subfeatures across projects. Roll up completed and remaining tasks into a local or tracker-linked feature.

`dailies hierarchy APP-42 --under FEATURE-1`

[Organize linked issues](docs/hierarchy.md) · [#45](https://github.com/troylar/dailies/issues/45)

### Team dashboard

Publish selected projects to a synced folder and follow combined feature progress, contributors and blockers.

`dailies web --demo`

[Share work with your team](docs/team-dashboard.md) · [#46](https://github.com/troylar/dailies/issues/46)

## 0.3.0 · Released

**One issue, five coding assistants** · 2026-12-13

### Setup

Choose Claude Code, OpenCode, Codex, Kiro or GitHub Copilot. Review the files Dailies will add before you confirm.

`dailies init`

[Connect an assistant](docs/assistants.md) · [#5](https://github.com/troylar/dailies/issues/5)

### Sessions

Assistants can handle Ctrl+C and keep running. Retry the same handoff if the assistant fails to start.

`dailies run APP-42 codex`

[Hand off an issue](docs/assistants.md#switch-assistants) · [#4](https://github.com/troylar/dailies/issues/4) · [#17](https://github.com/troylar/dailies/issues/17) · [#19](https://github.com/troylar/dailies/issues/19)

### History

Task IDs distinguish checks with the same name in the terminal and JSON history.

`dailies changelog GH-52 --demo`

[Read a work history](docs/changelog.md#what-changed-on-one-issue) · [#6](https://github.com/troylar/dailies/issues/6) · [#22](https://github.com/troylar/dailies/issues/22)

### Team policy

See the active rollout in delivery defaults. Missing workflows stay on hold when rules are reissued.

`dailies policy --help`

[Try a rollback](docs/policies.md) · [#9](https://github.com/troylar/dailies/issues/9) · [#18](https://github.com/troylar/dailies/issues/18) · [#23](https://github.com/troylar/dailies/issues/23)

### Upgrade

Back up before upgrading to schema 5. Restore rebuilds summaries and requires fresh review evidence for managed work.

`dailies backup before.db`

[Practice recovery](docs/recovery.md) · [#9](https://github.com/troylar/dailies/issues/9) · [#16](https://github.com/troylar/dailies/issues/16)

## 0.2.0 · Released

**Follow a milestone across issues** · 2026-12-13

### Milestones

Review a YAML plan and see the tasks behind each outcome. Track open work even when it has no milestone.

`dailies milestones watch --demo`

[Plan a milestone](docs/milestones.md) · [#10](https://github.com/troylar/dailies/issues/10)

### Review

See unresolved change requests after delivery. Inspect your database version and path before upgrading.

`dailies info`

[Check a review](docs/teams.md) · [#10](https://github.com/troylar/dailies/issues/10)

## Release verification

Release checks [compare archive file lists](https://github.com/troylar/dailies/issues/20) and [recognize explicit issue references](https://github.com/troylar/dailies/issues/21). The [generated guide](https://github.com/troylar/dailies/issues/24) follows the release status.

[How releases are tested and published](docs/releases.md) · [Git tags](https://github.com/troylar/dailies/tags) · [CI #12](https://github.com/troylar/dailies/issues/12) · [Versioning #13](https://github.com/troylar/dailies/issues/13) · [Publishing #14](https://github.com/troylar/dailies/issues/14)

## In the terminal

[![Release notes with version, status, linked issues and example commands](docs/images/release.png)](docs/images/release.png)

## What changed on one issue?

Use `dailies changelog APP-42 --limit 6` for recent work in local time. Task events include the task number and expose it as `task_id` in JSON. The newest entry comes first. Use `dailies timeline APP-42` for every event, including heartbeats.

Try the in-memory example. Riley started unit tests after the implementation stage was confirmed. Six tasks are complete. Four remain.

<!-- walkthrough -->
```sh
dailies changelog --latest
dailies changelog --search wait
dailies changelog GH-52 --demo --limit 6
```

[![Six recent changes for GH-52 from a draft PR to running tests](docs/images/changes.png)](docs/images/changes.png)
