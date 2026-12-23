# Share work through a folder

See what your teammates are working on without a server. You each keep your own database. Dailies sends the projects you choose to a folder you already share, such as one in OneDrive or Google Drive, and reads what others sent.

This is an early version. It is tested with separate databases on one computer, not yet with two computers on a real folder service.

## Set it up

Do this on each computer. Use the same shared folder.

```sh
dailies sync folder ~/Shared/Team --as "Dana"
dailies sync on Portal
dailies sync run
```

Choose a folder that only your team can open. Your database stays where it is, outside that folder. Someone who only reads can skip `dailies sync on`.

## Keep syncing

```sh
dailies sync start
```

Dailies now syncs every minute in the background. You can close the terminal. Choose another pace with `--interval SECONDS`, at least 10.

- **After you restart the computer**, it starts again with your next `dailies` command, except in an assistant session that Dailies launched. It does not start by itself when you log in.
- **After an update**, your next `dailies` command replaces the running process with the new version.
- **To stop**, run `dailies sync stop`. Your choices and the copies you received stay as they are.

`dailies sync run` syncs once. `dailies sync run --follow` repeats in the terminal and shows each result.

## See a teammate's work

Put `--person` before a command that reads:

```sh
dailies --person Dana now
dailies --person Dana show WEB-5
```

It works with `now`, `list`, `show`, `attention`, `timeline`, `today`, `activity`, `delivery`, `sessions`, `prs`, `users`, `search`, `decision`, `thread`, `milestones`, `project` and `sources`. The first line says how old the information is. The web view does not show teammates' work yet.

- **Their work is read-only.** You cannot change a teammate's issue.
- **Two issues with the same key stay apart.** Your WEB-5 and Dana's WEB-5 never mix.
- **Two computers with one name** need an ID. Dailies lists the IDs when you ask for that name.

## What is shared

| Synced, for each project you turn on | Never synced |
| --- | --- |
| Issues, tasks, stages and time | Projects you did not turn on, including their names |
| Notes, decisions and discussions | Folders on your computer |
| Milestones and their approved plans | Personal settings |
| Linked repositories, pull requests, commits and checks | Issues with text that looks like a password or key |
| Names and links of attachments | Attached files |

Turning on a project covers all of its repositories and its whole history. A parent issue or dependency in a project that you do not sync is left out.

**Anyone who can open the folder can read everything in it.** The files are not encrypted. Anyone who can change files there could also change what others see, so share it only with people you trust.

An issue that may contain a password or key stays on your computer. `dailies sync status` names it. [Withdraw the text](recovery.md#withdraw-a-note), then sync again.

If you need signed or encrypted delivery, use the [protected team setup](team-dashboard.md#before-protected-setup) instead.

## Stop sharing

```sh
dailies sync off Portal
```

This takes the project out of the folder. Teammates lose their copy the next time they sync. A withdrawn note also disappears from the folder and from their copies. Your folder service may keep older versions of files, and somebody may have made a copy, so treat anything you shared as seen.

`dailies sharing pause` also stops sending. You still receive.

## Check that it works

`dailies sync status` shows the last successful sync, whether background sync is running, your projects, and how old each teammate's work is. Someone whose last update is over an hour old may have stopped syncing.

| Message | What to do |
| --- | --- |
| The shared folder is not available | Connect the drive. Your work is saved here and goes out with the next sync. |
| waiting, files not here yet | Nothing. The folder service is still delivering. You keep the earlier copy until all files arrive. |
| skipped, damaged file | The earlier copy stays. If it remains, ask that person to run `dailies sync restart`. |
| The folder has newer updates from this database | You restored a backup or copied the database. See below. |

## After restoring a backup

Dailies stops sending when the folder holds newer work than your database. That protects your teammates from going back in time. If this is now your only copy, send everything again:

```sh
dailies sync restart
```

Do not sync two copies of one database. On a second computer, start with a new database.

## How the files work

Each database writes only to its own folder, `dailies-sync/<id>/`, so two computers never change the same file. History is stored in compressed JSON files that are named by their checksum. `manifest.json` lists the files that belong together. A reader uses a new list only when every file in it has arrived and matches its checksum. Copies made by a folder service after a conflict are ignored. Files from the folder are treated as data and are never run.
