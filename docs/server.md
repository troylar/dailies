# Run a shared server

Share projects with a team on a server you host. People sign in with Google or GitHub, see only their own projects, and work through the same rules as local Dailies. Your own Dailies works as before and does not need a server.

**New, and not yet audited by a person.** A separate automated review checked its security before it could listen on a network. It listens only on its own computer until you change `address.listen`.

## Set it up

You need Python 3.15 with OpenSSL 3.5, a name such as `dailies.example.com`, and a Google or GitHub sign-in app.

```sh
pip install 'dailies-tracker[server]'
dailies-server settings new settings.toml
dailies-server --settings settings.toml serve
```

1. **Make a sign-in app** at Google or GitHub. Its return address is your server's address followed by `/sign-in/google` or `/sign-in/github`.
2. **Fill in the settings file:** your email, the address, one way to sign in and its client ID. Put the client secret in its own file and run `chmod 600` on it.
3. **Start the server and open the link it prints.** It works once, for your address only. Then make a passkey.

The file explains every setting. Everything else has a safe default. [See every setting](server-settings.md).

## Use Docker

`examples/server/compose.yaml` runs the same server without root and with a read-only system. Put `settings.toml` and `secrets` in a folder named `dailies` beside it, then:

```sh
DAILIES_UID=$(id -u) DAILIES_GID=$(id -g) docker compose up
```

This builds the image, because none is published yet. Run any command below inside it, such as `docker compose exec dailies dailies-server person list`.

## Check that the server is well

```sh
dailies-server --settings settings.toml health
```

| It fails when | It only warns when |
| --- | --- |
| The server does not answer | There is no complete backup, the newest is incomplete, or it is more than two backup periods old |
| The access file cannot be read | Little disk space is left |
| A project's file is missing, damaged or in another format | A certificate ends in less than 14 days, or cannot be read |

It also prints the age of the newest complete backup, the free disk space and the days left on each certificate. Warnings do not change the exit status. Add `--strict` to make them fail, and run that from a scheduler that sends you a message. Nothing of this is shown to anyone who visits the server.

`health --serving` checks only that the server answers and can read its access file. The Docker image uses it, so a late backup or one damaged project never restarts a container that still serves the others.

## Invite people

Add someone to a project on the People page, then choose **Invite link** and send it to them yourself. On the server, use `dailies-server person invite EMAIL`.

- **A link works once,** for three days, with an account that has that verified address.
- **After that the account's permanent ID counts,** not its address. Somebody who takes over the address later gets nothing.
- **Lost an account or passkey?** An owner makes a new link. Using it replaces the old account and passkeys and ends every session. `dailies-server person sign-out EMAIL` ends sessions at once.

## What protects a connection

The server accepts only TLS 1.3 with a post-quantum key exchange and AES-256, so traffic recorded today should stay private from a future quantum computer. Browsers without that key exchange are refused. Run `dailies-server tls` to see what your server really accepts.

**Passkeys can be post-quantum.** The server asks for an ML-DSA passkey first and accepts an ordinary one from devices that cannot make it, which is most of them today. The standard for these passkeys is still a draft, and we have tested it only with a software passkey. **More → Passkeys** shows which kind you have.

Set `passkeys.post_quantum` to `require` to refuse ordinary ones. Each start then signs out owners who still have an ordinary passkey. Add a post-quantum passkey first. A new invite helps only if you have a device that can make one. If you lock yourself out, set it back to `prefer` and restart.

**Connected computers can check a post-quantum certificate.** Set `security.quantum_certificate` to `true` and restart. The server then also makes `quantum.crt` beside its data. Copy that file to each computer over a channel you trust, and name it with `--certificate` when you [connect](#use-a-server-project-from-your-computer). That computer then refuses anything else. Today's browsers do not support such certificates and keep getting the ordinary one. A program that supports post-quantum certificates but does not trust this file, such as a recent `curl` or a computer that connected without it, can no longer connect. That is why it is off at first. The file lasts `security.quantum_certificate_days`, and the server says at each start how many are left. To make a new one sooner, remove `quantum.crt` and `quantum.key`, restart, and copy the new file.

**Not post-quantum yet:** the certificate that browsers check, ordinary passkeys, and sign-in with Google and GitHub use today's signatures. An attacker would have to break those at the time of the attack. Recorded traffic would not help.

Use your own certificate with `address.certificate` and `address.private_key`. Without one the server makes its own. Browsers warn about it, and passkeys may not work.

**Renew the certificate, then restart the server.** The server reads the certificate once, when it starts. A renewed file on disk is not used until then, and browsers and computers are refused once the old one ends. Put the restart in the same job that renews it, for example a renewal hook that runs `docker compose restart dailies`. [The health check](#check-that-the-server-is-well) warns 14 days before the end.

**Slow or greedy connections are cut off.** A request must arrive within 15 seconds, and one address can hold 100 connections. If many people share an address, for example behind Docker or an office network, raise `limits.connections_each` and `limits.sign_ins`. A hundred people with the page open behind one address can reach the limit at the same moment. Somebody with many addresses can still fill `limits.connections`. If your server faces the internet, put a firewall or a proxy with its own limits in front, or let only your private network reach it.

Do not put a proxy that ends TLS in front of the server. Browsers would get the proxy's protection instead of this one, and all visitors would share one limit for sign-in tries.

## Manage it from a terminal

```sh
dailies-server --settings settings.toml project add Portal
dailies-server --settings settings.toml person add dana@example.com --name Dana --project Portal --role member
```

Set `DAILIES_SERVER_SETTINGS` to leave out `--settings`. Without a settings file, the commands use `~/.dailies-server`, `--data` or `DAILIES_SERVER_DATA`, and `dailies-server init` creates the data.

**Anyone who can use this account on the server has full control.** `--as EMAIL` chooses who a command acts for and applies that person's limits. It is not a sign-in.

## Move a project in

```sh
dailies-server project import Portal --from ~/.local/share/dailies/dailies.db
dailies-server call find_issues --project Portal
```

`dailies info` shows where your database is. The copy keeps the project's history, decisions, milestones, linked repositories and permanent IDs. Your own database stays, and other projects are not copied.

- **Attached files, checkout folders and personal settings stay behind.** Links to files are kept.
- **Finish or pause active tasks first.** A task that is active during the move stays under your local name.
- **Text that looks like a password or key stops the import.** [Withdraw it](recovery.md#withdraw-a-note), or add `--leave-out` to skip those issues.
- **A project uses the server or [folder sync](sync.md), never both.** Turn folder sync off first. Afterwards it cannot be turned on again for that project.

`call` runs the same tools an [assistant uses](mcp.md#what-an-assistant-can-do) and applies the same limits. Add `--key-file` to try a key.

## How projects stay apart

Each project has its own database file on the server. A request is checked against the person, their role and their key before the server knows which file to open, so a mistake in a search cannot show another project's work. Changes are saved under the person's email address, or the key's name together with its maker's address, whatever name the request claims. A key's name cannot hold an email address, and pages show whose key it is.

## Choose a role

| Role | Client view | Read | Change issues and tasks | Approve milestone plans | Add people |
| --- | --- | --- | --- | --- | --- |
| Client | Yes | No | No | No | No |
| Member | Yes | Yes | Yes | No | No |
| Manager | Yes | Yes | Yes | Yes | Members and clients |
| Owner | Yes | Yes | Yes | Yes | Everyone |
| View only | No | No | No | No | No |

A client, member or manager has that role on one project at a time. An owner has the whole server. Only an owner can add projects, managers and other owners. Add a second owner before you remove the only one. A new owner needs a new invite link, even if they already sign in, so that they can make a passkey.

Someone who is not on a project gets the same answer as if it did not exist.

### View only

**View only** is for somebody who was promised something and is not on the team. Signing in takes them to [`/promises`](#pages), which is all they have. On that project they can read the promises made to them that were confirmed, and where each one stands, by name. They see no addresses, no other issue or promise, no journal and no Now page, and they hold no assistant key.

A person has a role on a project or is view only there, never both: saving one replaces the other. A manager adds, changes and removes view-only people signed in, and each change is in the activity log. People lists them as **View only**. From a terminal the role is `viewer`:

```sh
dailies-server --settings settings.toml person add vera@example.com --name Vera --project Portal --role viewer
```

Removing the person, taking them off the project or removing the project ends what they can open on their next request, including on a page that is already open.

## Give an assistant a key

```sh
dailies-server --as dana@example.com key add laptop --project Portal --to ~/laptop.dailies-key
dailies-server check change --project Portal --key-file ~/laptop.dailies-key
```

- **A key can do only what its maker can do now,** on the projects you name. If Dana becomes a client, her key can no longer change anything.
- **A key never approves milestone plans or manages access,** even when an owner made it. Add `--read-only` to stop it from changing work. For a CI job, add `--results-only` with one `--project`: that key adds test and CI results to that project and can do nothing else, not even read it.
- **Every key expires,** after 30 days unless you choose 1 to 365 with `--days`.
- **The key is shown once.** The server keeps only a SHA-384 hash of it, so make a new key if you lose one.

## Use a server project from your computer

Make a key on the server's **More** page. Then, inside the project's repository:

```sh
pip install 'dailies-tracker[connect]'
dailies server connect https://dailies.example.com --project Portal
```

Paste the key when asked. It goes into your computer's key store. Use `--key-file` for a private file instead, and `--certificate` if the server made its own certificate.

Your usual commands, [Git hook](working-day.md) and [assistant tools](mcp.md) now use the server for that project. Everything else stays on your computer.

Connect stops, and saves nothing, in a folder without a usable `origin` remote, because a new issue or commit from there would stay on your computer. To connect without a repository, add `--no-repository` and name the project when you start an issue: `dailies plan KEY "Title" --project Portal`. Replacing the key of a connection you already have works from any folder.

- **These commands work:** `show`, `list --project` with one `--status`, `plan`, `add`, `link`, `start`, `done`, `wait`, `pause`, `drop`, `reopen`, `result`, `note` and `post`. Another command, or an option that the server cannot keep yet, is refused and changes nothing.
- **A server issue can carry its pull request, Jira and GitHub addresses.** Use `dailies link KEY ADDRESS`, or `--ref ADDRESS` with `plan`. A Jira or GitHub status update then works on it. Labels, link types and task links stay local.
- **Without a connection, changes wait on your computer** and are sent in order by your next command or `dailies server send`. A change counts once, even if its answer got lost. The computer says how long each change waited, so the server can keep when the work happened as well as when it arrived. The pages show when it happened, and work from an earlier day is not listed as today's. A change that waited more than seven days, or whose computer clock moved backwards, is still saved. Its time is left unknown, task lengths that need it show no number, and the computer is told "sent late, time unknown". The pages say the time is unknown. Running work says "Last heard" and has no clock, a wait gets no bar or age, a finished task is counted but put in no hour, and a total that leaves work out says that part of the time is not known.
- **You can still read** what you opened before, marked with the time of the copy. Add `--no-copies` to keep none.
- **A refused change stays in `dailies server status`** until you use `dailies server retry` or `dailies server drop`.
- **A canceled or expired key loses nothing.** Unsent changes wait until you connect with a new key. Saved copies are removed.
- **The Git hook sends** the commit's hash, time and the issue keys in its message, never its words or your code. Connect with `--commit-titles` to also send the first line and branch.
- **An issue key that exists in two places is never guessed.** Run the command inside the repository of the one you mean. With several servers, a key this computer has not seen is not sent to any of them.

Your Python needs OpenSSL 3.5 or later. From Python 3.15, your computer also refuses a server without a post-quantum key exchange. Before that, only the server decides, so keep `security.level` at `standard`. The live activity that [assistant hooks](assistants.md#native-hooks) record stays on your computer. Changes made with a key show the key's name and your address.

`--timeout` sets how long to wait for the server, and `--most` how many unsent changes to keep. Stop with `dailies server disconnect Portal`.

## Follow your team's work in a browser

Sign in and open **Now**. It covers every project you can read, and a filter narrows it to one. This browser remembers your choice. Press a project's name, or open it under **Projects**, to see its own page with today's lanes, its issues and its newest updates. **Milestone plan** there leads to the milestones.

- **Nothing needs you** appears only when that is true in every project shown. If a project cannot be read, the page names it and does not count it as nothing.
- Where two projects use the same issue key, the page adds the project's name to it.
- A wait names whoever it is waiting for. When it names your email address, it is yours. When it names nobody who may answer on that project, such as a first name, everyone who may answer sees it as **For someone on the team**. Dailies does not guess who a name means. Only owners see that a wait which names an owner is that owner's, unless the owner is also a member or manager of the project. Everyone else sees it as **For someone on the team** and may answer it.

Pages show people by the name in their account. Where two people share a name, the email address follows it. **People** shows both, and elsewhere the address appears when you point at a name. Only an owner sees an owner's name unless the owner also has a role on the project. Client views show no people.

### Answer a question

Members, managers and owners can press **Yes**, **No**, **Say more** or **Answer** under a question on **Now** or a project, and **Answer** at the top of an issue. The answer is saved under your name, and the waiting assistant finds it the next time it reads the issue. Clients and assistant keys cannot answer from the web page. An owner confirms with a passkey first if it has been a while.

`--on` is for a person only. A wait that names one is a question, and it stays open until that person answers it, or a manager closes it. While it is open, nobody else can start, finish, pause, drop or rewrite that task, and no key can, not even their own. A question that names nobody who may answer is for any person on the project, and still not for a key. A wait that names nobody is not a question and any member or key can end it, so leave `--on` out while you wait for a CI run, a build or a service.

A manager or owner can also answer a question that was asked of somebody else, on the issue's page. It is listed under **Asked of someone else** with the name of the person asked, never under **Needs you**, and the answer is saved under the manager's own name. A key cannot do this.

A manager can also close a question from a terminal on the server instead, here by pausing task 1 of `PORTAL-42`:

```sh
dailies-server --settings settings.toml --as max@example.com call change_task \
  --project Portal --with '{"issue": "PORTAL-42", "task": "1", "action": "pause"}'
```

The first answer stands. Somebody who answers the same question later is told who answered and what, and nothing of theirs is saved. The [activity log](#read-the-activity-log) records who answered which task, not what they wrote. Each person can send `limits.assistant_calls` answers a minute.

A connected computer on version 0.7.1 or earlier receives answers too. Its assistant tools and `dailies show KEY --json` include them, but its plain `dailies show KEY` does not print them.

## Show a client their progress

Add someone with the **Client** role, then open **Projects → Client view → Change what clients see**. A manager or owner decides what is shown:

1. Choose milestones from the approved plan, and add single issues if you want.
2. Write a plain title for each one, and a summary and date if they help.
3. Select **Preview**. It is the exact page that clients get. Then select **Share this with clients**.

- **Clients see only that wording, the dates, a state such as "Working" and a percentage.** Progress updates by itself. New work changes the percentage, but its name stays hidden.
- **Clients never get** project names, issue keys, task names, notes, people, branches, commits or links. The server refuses every other page and request.
- **Technical words are caught before you share.** The server refuses text that looks like an issue key, branch, commit, path or web address, or that names this project's repository. It cannot judge anything else, so read the preview as your client would.
- **Finished tasks are not called finished work** while a review or release is still open. The client sees "Final checks". The same goes for a milestone whose tasks changed until a manager approves the new plan.
- **An open page updates itself** every 30 seconds.
- **Stop sharing** works on the next request. Nobody can take back what a client already read.

Turn all client views off with `features.clients`.

## Back up the server

```sh
dailies-server --settings settings.toml backup key secrets/backup-key
```

**Copy that key somewhere else now,** such as a password manager. Nobody can open a backup without it, and that includes you. Then set `backups.to` and `backups.key_file` in the settings file and restart the server.

- **Where:** a folder on another disk, or any storage that speaks S3. For S3, run `pip install 'dailies-tracker[s3]'` first. The Docker image already has it.
- **When:** every day, keeping the newest 30. Change both with `backups.every_hours` and `backups.keep`.
- **What:** all projects, people, roles and the activity log. The settings file, its secrets and your certificate are not included, so keep your own copy of those.
- **How:** each backup is encrypted with AES-256 before it leaves the server. AES-256 is expected to stay safe from quantum computers. The storage sees only the size, time and number of backups.
- **Checked:** the server fetches each new backup again and opens it. `backups.check` turns that off.

A failed backup is recorded in the activity log and tried again an hour later. `dailies-server backup status` fails when the newest complete one is too old, so your monitoring can watch it.

**A damaged or missing project does not stop the backup of the others.** That backup is marked incomplete, and the activity log names the project. `backup make` and `backup status` then fail, so somebody notices. Incomplete backups are counted apart: they never push out a complete one, and `backups.keep` applies to each kind, so there can be twice as many files for a while. To repair one project, restore a complete backup into another `storage.folder` and copy that project's file from its `projects` folder over the damaged one, with the server stopped. The message names the file.

Someone who takes over the server can also delete the backups it can reach. Turn on versions or object lock in your storage, or use an access key that cannot delete and set `backups.keep` to 0.

### Restore

On the new server, use the same settings file and backup key, with an empty `storage.folder`:

```sh
dailies-server --settings settings.toml backup list
dailies-server --settings settings.toml backup restore
```

Only backups made with this key are listed, kept to the chosen number or deleted. Files that somebody else puts there are ignored.

Without a name, `restore` takes the newest complete backup, and says if a newer incomplete one exists. Name that one to restore it instead. It lacks the projects it names.

A restore never replaces existing data, and refuses a backup that is damaged, changed or made with another key. Everyone signs in again, and assistant keys are canceled so that none you removed since comes back. `--keep-keys` keeps them.

#### Required: check people and keys before you let anyone back in

A restore brings back people, roles and passkeys as they were when the backup was made. Anyone you removed or gave a smaller role since then has that access again, and can sign in with their usual account. Keep the server stopped until you have done this:

1. Run `dailies-server --settings settings.toml person list` and compare it with who should have access today.
2. Remove everyone who should not be there with `person remove EMAIL --everywhere`, and set smaller roles again with `person add`.
3. If you restored with `--keep-keys`, run `key list` and `key remove KEY-ID` for every key that was removed or should no longer work.
4. Start the server.

Try a restore now and then with another `storage.folder`.

## Upgrade the server

Your settings file stays as it is. If a new version stores project data or access data in a newer format, the server copies each file it changes into `before-upgrade` in its data folder and upgrades it when it starts. **The version that stores what a key is for does this to `access.db`. Older versions cannot open it afterwards. Going back means restoring a backup, and work saved after that backup is lost.** It does not start if one cannot be upgraded, and says which. Keep free disk space for those copies, and remove them once you are sure you will not go back.

1. Make a backup with `dailies-server --settings settings.toml backup make`. If you have not [set up backups](#back-up-the-server), do that first.
2. Stop the server.
3. Install the new version with `pip install --upgrade 'dailies-tracker[server]'`.
4. Start the server.

**With Docker,** run these where your `compose.yaml` is:

1. Make the backup inside the running server with `docker compose exec dailies dailies-server backup make`.
2. Run `docker compose stop`.
3. Update your copy of the source in place, for example by checking out the new release, and run `docker compose build`. If you get the source into a new folder instead, first move your `dailies` folder beside the new `compose.yaml`. It holds your settings and data.
4. Start the server as before, with the same `DAILIES_UID` and `DAILIES_GID`.

Computers connected with 0.7.1 keep working.

The version that adds **View only** also changes `access.db`: it adds one table and changes no other. Version 0.9.0 and earlier answer `A newer version of Dailies made this server data. Update Dailies.` and change nothing. Coming from 0.9.0, the copy from before is in `before-upgrade`, in a folder named for the two formats, such as `format-2-to-4`. To go back, stop the server, install the old version, copy that `access.db` over the one in the data folder and delete `access.db-wal` and `access.db-shm`. Nobody is view only afterwards.

A version that adds **View only** also changes how a project keeps its history, if an earlier version with a journal or a history check wrote it. When the server starts, it copies those projects into `before-upgrade/earlier-layout` and changes the copy it serves. Every entry, number and hash stays as it was, so a mark you saved still matches. A change to the history made before the upgrade still shows. To go back, put those copies back as described below.

### Go back to the old version

1. Stop the server.
2. Install the version you had, for example `pip install 'dailies-tracker[server]==0.9.0'`. With Docker, check out that release and run `docker compose build`.
3. If the new version did not change the data format, start the server. You are done.
4. If it did, the old version cannot read the upgraded files. Restore the backup you made before upgrading, with an empty `storage.folder`, and follow [Restore](#restore). Everyone signs in again, assistant keys are canceled unless you add `--keep-keys`, and you check people and keys before starting.

Work saved after the upgrade is not in that backup. The copies in `before-upgrade` hold each file as it was when the server first started on the new version. To use them, copy `access.db` and the files in `projects` over the ones in the data folder, and delete any file beside them that ends in `-wal` or `-shm`.

The copy of `access.db` holds no sign-ins or invites, and its keys are canceled, so that putting it back never brings back access you ended since. Everyone signs in again and assistants need new keys. People and roles are as they were that day, so check them with `dailies-server person list` before starting.

## Remove access

```sh
dailies-server person remove dana@example.com --project Portal
dailies-server person remove dana@example.com --everywhere
dailies-server key list
dailies-server key remove KEY-ID
```

Access is checked again on every request, so a removal works on the next one. Keys that person made lose the project too, and do not get it back if the person returns.

## Read the activity log

```sh
dailies-server log show --refused
dailies-server log export > log.jsonl
dailies-server log verify
```

The log records every sign-in, access change and refusal, and the first use of each key every day. Requests that fail before anyone is recognized, such as ones from another website or a sign-in that did not finish, are recorded once a minute for each address, and at most 60 a minute in all, so nobody can flood the log. A session that ended is not a refusal. The log does not keep keys or the names people typed for projects that do not exist. Entries stay for one year. Change that with `log.days` in the settings file, or `dailies-server log keep DAYS`, from 30 days up. A running server drops older entries by itself.

`log verify` finds entries that were changed or removed. Someone who can rewrite the whole file could also rebuild the checks, so save the line it prints somewhere else. Later, `dailies-server log verify --seen NUMBER:HASH` tells you whether the log still contains that entry.

Removed people stay in the log by email address until their entries are too old to keep. Their record stays in the server's data so older entries still have a name.

## Check that history was not changed

```sh
dailies-server --settings settings.toml log verify
dailies-server --settings settings.toml log verify --project Portal --seen NUMBER:HASH
```

Each new history row and journal entry is chained to the one before it. The check recalculates the activity log and every project, fails if a row was edited, removed or slipped in, and prints a mark for each project. The hashes cover what each row says, with a format version, so a later release can store it differently without breaking the check. **Save the marks somewhere the server cannot change.** Someone who can rewrite a whole file can rebuild its chain, and rows cut off the end leave a shorter chain that still checks. Only a saved mark shows either. A restored backup is older, so a mark saved after that backup no longer matches it.

The server makes its backups, and checks each history on the way, in a process of its own, so that a large project does not slow the people using the server.

What is current, such as the step each issue is on, its promises and the list of entries by issue, is made from the chain and is not part of the proof. A release with new rules makes it again. Checking one project's history also compares it, and if it differs, makes it again and notes that in the activity log. That is never reported as altered history and never marks a backup incomplete.

History written before this, moved in from a computer, or written by an older server version is chained when this version next starts or writes. The check shows no change to it only from then on.

**Every backup checks each project too**, and compares it with the last mark in the activity log. Each mark is recorded there. A project that does not check stays in the backup, the backup is marked incomplete and names it, and `log show --refused` lists it. Earlier complete backups are kept. A restore records a mark for each project it restored, and moving a project in records its mark as an import. These marks live on the server, so still save your own copy somewhere else.

### Where an update came from

A change or run report can say which piece of work it came from, so that a reader can find it again. Your `dailies` commands for server issues, `dailies time`, `dailies server report`, the assistant tools and the Git hook fill it in: the repository's `https` address without any user name or password, the worktree's folder name, the branch and the commit. Claude Code and Codex are named, with their session, only where their own environment says so. Each update also says whether the Git hook sent it, an assistant chose to, or somebody typed it. A change that waits offline keeps what was true when it was made. No full path, computer name, prompt or command line is sent, and the Git hook sends the branch only with `--commit-titles`.

It is the sender's word. It never changes who an entry is by or what a key may do, and reads mark it `said_by: sender`.

## Ask the server from a program

Each thing a program can ask of one project has a name: `find_issues`, `show_issue`, `create_issue`, `add_tasks`, `change_task`, `send_update`, `journal`, `ci_result`, `runs`, `times`, `run_start`, `run_heartbeat`, `run_finish`, `steps`, `set_steps`, `move_issue`, `promise`, `confirm_promise`, `change_promise`, `withdraw_promise`, `promises` and `show_promise`. Send an assistant key with it. The key can do what its person can do on the projects it names, and no more.

```sh
curl -H "Authorization: Bearer $DAILIES_KEY" \
  "https://dailies.example.com/api/v1/journal?project=Portal&after=0&limit=200"
curl -H "Authorization: Bearer $DAILIES_KEY" -H "Content-Type: application/json" \
  -d '{"project":"Portal","arguments":{"source_id":"3318:1","result":"passed","name":"tests","commit":"4f2a9c1"}}' \
  https://dailies.example.com/api/v1/ci_result
```

To read one issue, give `journal` or `runs` an `issue`. `journal` then lists only that issue's task changes, results and corrections, and `newest=true` puts the latest first:

```sh
curl -H "Authorization: Bearer $DAILIES_KEY" \
  "https://dailies.example.com/api/v1/journal?project=Portal&issue=PORTAL-42&newest=true&limit=50"
```

`journal` and `runs` can also be narrowed by `person`, their email address, and by `branch`.

A program says where a change came from with `from`, beside `arguments`. Every part may be left out, and what is left out stays unknown:

```json
{"project": "Portal", "id": "7f3a", "arguments": {"issue": "PORTAL-42", "task": "1", "action": "start"},
 "from": {"tool": "claude", "session": "s-8f2", "repository": "https://github.com/example/portal",
          "worktree": "portal-import", "branch": "import-fix", "commit": "4f2a9c1", "via": "skill",
          "links": {"pull_request": "https://github.com/example/portal/pull/7"}}}
```

`mode` is `with-person` or `alone`, and reads "not said" unless you send it. `via` is `hook`, `skill` or `command`. The only links you can send are `session` and `pull_request`, each an `https` address with no user name in it. For a `github.com` repository, reads add links to the branch, the commit and the comparison, listed under `not_checked` because the server never asks GitHub whether they exist. Other hosts get no built links. With `dailies-server call`, give the same object to `--from`.

Every entry says when it `happened`. Where that is not known, `happened` is empty and `happened_unknown` says why. Current states say `since` when, with the `seconds` so far by the server's clock at `now`. `times` gives one issue's time on each step, visit by visit and added up, and each task's active and waiting time apart. A total marked `at_least` is missing a length that is not known. A quiet run stops counting at its last word and says how long it has been quiet.

When a page has a `next`, send it back as `before` with `newest=true`, or as `after` without it. Entries that arrive meanwhile move nothing. Newest means the latest the server learned of, so a result sent after a day offline is listed as new. An issue that does not exist, or that you may not see, is refused as `show_issue` refuses it.

Reads use `GET`. Changes use `POST` with `project` and `arguments`; the issue and task operations also need an `id`, so that sending one twice changes nothing more. `ci_result` is recognized by its `source_id`: use the CI system's run number and attempt. Sending it again with another result is refused. On the server itself, `dailies-server call NAME --project Portal --with JSON` does the same.

## See what is running

On a connected computer, time a command for a server issue as you would a local one:

```sh
dailies time PORTAL-42 "unit tests" -- python -m unittest
```

The server shows it as running, with the worktree's folder name and branch, never a path or the computer's name. The command's words are not sent, only the name you gave. Its output and exit code do not change, and a server that cannot be reached is only mentioned. The start and the end wait on your computer and are sent later with their true times.

**From a CI job,** make a key with `key add ci --project Portal --results-only`, save it as a CI secret, and set `DAILIES_SERVER`, `DAILIES_PROJECT` and `DAILIES_KEY`. Then report a result, or run a command and report it while it runs:

```sh
dailies server report --id "$RUN_ID:$ATTEMPT" --result passed --name tests --commit "$COMMIT"
dailies server report --id "$RUN_ID:$ATTEMPT" --name tests -- python -m unittest
```

The same `--id` sent again adds nothing, and another result for it is refused. The server makes no calls to your CI system.

While a run is alive it says so about every two minutes, at a slightly random moment. Signs of life have their own limit for each key, `limits.signs_of_life`, so they never use up the room for results. After ten minutes without word the server calls it quiet. After 24 hours it records "Never reported back" with the result unknown; if the real result arrives later, it is added as a correction. Live progress is kept apart from history and overwritten. Programs read it with `journal` and `runs` through `/api/v1`, and send `run_start`, `run_heartbeat` and `run_finish`.

## Steps

A manager, signed in, gives a project its steps in order: 2 to 12, each with a label and one shared meaning, `not started`, `active`, `waiting` or `done`.

```sh
dailies-server --settings settings.toml --as max@example.com call set_steps --project Portal \
  --with '{"steps": [{"label": "Build", "meaning": "active"}, {"label": "Released", "meaning": "done"}]}'
dailies-server --settings settings.toml --as max@example.com call move_issue --project Portal \
  --with '{"issue": "PORTAL-42", "to": "Released", "from": "Build"}'
```

A person or a key that may change things moves an issue by naming the step. Tasks, tests and CI results never move one. A move names the step it is moving `from`, left out for an issue on none; if the issue has moved since, the move is refused and says where it is. A move that arrives late is kept but does not undo a newer one, and one of unknown time does not replace a known one. Renaming a step keeps its ID: send the `id` with the new label. A removed step stays on old entries, and an issue still on it says so until somebody moves it. `steps` lists them, and with an `issue` also where it is and since when. A project without steps works as before.

## Promises

A promise says what was promised, who promised it, to whom, by what date if any, the issues behind it and, in one line, the meeting it came from.

```sh
dailies-server --settings settings.toml --as pat@example.com call promise --project Portal \
  --with '{"what": "The import fix", "to": "dana@example.com", "date": "2027-03-01", "issues": ["PORTAL-42"]}'
```

**An assistant key only proposes one.** It counts once the person who promised, or a manager, confirms it signed in, with `confirm_promise`. Until then only those two see it, and the person who proposed it if they did so signed in, marked as not confirmed. No key does. In the project journal everybody else sees only "Not shown: waiting for somebody to confirm it", and one issue's journal leaves it out. A promise withdrawn before it was confirmed stays hidden. Changing the words or date (`change_promise`) and withdrawing (`withdraw_promise`) also need one of those two, signed in; the old date stays in its history.

`promises` lists them, and with `mine` ("to me" or "by me") or an `issue` only those. `show_promise` says where one stands, from records only: each issue's step and since when, the steps it has been on and those still to come, whether every task is finished on a step that says otherwise, and who finished the last one. It gives people by name, and each part says where it came from. For each issue it also gives the newest result of each check with any correction, what is running and when it was last heard, and the tasks left. Each part names the entries it came from. With several issues it shows each one and never merges them. A promise is late when its date has passed, unless every issue behind it is on a step that means done. That is worked out when read, never stored. Clients see none of this.

### Pages

`/promises` lists what was promised to you on every project you can read, six to a page. The promise that is late or due next and not done leads. `/promises/ID` answers where one stands: **Not ready yet**, the label of the step that means done, **We can't tell yet** (with what is missing) or **Withdrawn**, then a strip of steps by how long each took, **How we know** and **What's left**. A run with no word for ten minutes turns the yellow card into a dashed outline and gives the last time heard. **Copy a question** copies one sentence and the page's address; nothing is sent or saved.

While a page is open and visible it asks again every 30 seconds, and at once when you come back to it. Open rows and your place stay as they are. If the server does not answer, the page keeps what it shows, draws the card as a dashed outline and says **Not updated since** the time of the last answer.

Due days are days on your own calendar: something is late only once its due day has ended where you are. These pages show people by name and never send you their email addresses.

## Read a project's journal

```sh
dailies-server --settings settings.toml project journal Portal
dailies-server --settings settings.toml project journal Portal --after 200 --limit 200 --json
```

The journal lists what happened in one project in the order the server learned it. Each entry has a permanent ID, a number, a kind, one sentence, who did it and for whom, times, where it came from and how it is known: measured by a tool, reported by CI or stated by a person or assistant. What is not known stays empty. Anyone who can read the project can read its journal; clients cannot. A correction is a new entry, and the entry it corrects lists it under `corrected_by`. What is current follows corrections: results, the step an issue is on and promises.

New entries keep a person's ID and not their email address. Reading looks the address up, and says "(removed)" after the address of somebody who has been removed. History written for tasks and issues keeps what it held.

Task and issue changes appear as entries, and so do the CI results and runs that programs send. Entries do not yet name a milestone.
