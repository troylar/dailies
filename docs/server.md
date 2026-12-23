# Prepare a shared server

Decide who may open which project before a team shares one Dailies server. You can add people, give them roles, make keys for assistants, move projects in and read a log of every change and refusal.

The server is not finished. It runs only as commands in a terminal. There is no sign-in, web page or network connection yet. Your own Dailies works as before and does not need it.

## Set it up

```sh
dailies-server init --email olive@example.com --name Olive
dailies-server project add Portal
dailies-server person add dana@example.com --name Dana --project Portal --role member
```

The person in `init` is the first owner. Data goes in `~/.dailies-server`. Choose another folder with `--data` or `DAILIES_SERVER_DATA`. Only your account can open the file.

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

Each project has its own database file on the server. A request is checked against the person, their role and their key before the server knows which file to open, so a mistake in a search cannot show another project's work. Changes are saved under the person's email address, or the key's name together with its maker's address, whatever name the request claims.

## Choose a role

| Role | Client view | Read | Change issues and tasks | Approve milestone plans | Add people |
| --- | --- | --- | --- | --- | --- |
| Client | Yes | No | No | No | No |
| Member | Yes | Yes | Yes | No | No |
| Manager | Yes | Yes | Yes | Yes | Members and clients |
| Owner | Yes | Yes | Yes | Yes | Everyone |

A client, member or manager has that role on one project at a time. An owner has the whole server. Only an owner can add projects, managers and other owners. Add a second owner before you remove the only one.

Someone who is not on a project gets the same answer as if it did not exist.

## Give an assistant a key

```sh
dailies-server --as dana@example.com key add laptop --project Portal --to ~/laptop.dailies-key
dailies-server check change --project Portal --key-file ~/laptop.dailies-key
```

- **A key can do only what its maker can do now,** on the projects you name. If Dana becomes a client, her key can no longer change anything.
- **A key never approves milestone plans or manages access,** even when an owner made it. Add `--read-only` to stop it from changing work.
- **Every key expires,** after 30 days unless you choose 1 to 365 with `--days`.
- **The key is shown once.** The server keeps only a SHA-384 hash of it, so make a new key if you lose one.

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

The log records access changes, refusals and the first use of each key every day. It does not keep keys or the names people typed for projects that do not exist. Entries stay for one year. Change that with `dailies-server log keep DAYS`, from 30 days up. Run `dailies-server log prune` to drop older ones.

`log verify` finds entries that were changed or removed. Someone who can rewrite the whole file could also rebuild the checks, so save the line it prints somewhere else. Later, `dailies-server log verify --seen NUMBER:HASH` tells you whether the log still contains that entry.

Removed people stay in the log by email address until their entries are too old to keep. Their record stays in the server's data so older entries still have a name.
