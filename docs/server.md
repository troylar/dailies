# Manage server access

Decide who can use a shared Dailies server, which projects they see and what they can change there. You can also give each assistant its own key and see every change of access in one log.

**This is the first part of the Dailies server.** You can set up people, roles and keys today, on the computer that will run the server. Nobody can connect to it yet, and these commands do not open a network connection. Your own local work needs no account. To share work today, use a [shared folder](sync.md).

## Add people

Add yourself first, as the owner. Then add a teammate and give them a role on a project that exists.

```sh
dailies server add-person "Dana" --owner
dailies server add-person "Sam"
dailies server role "Sam" Portal member
dailies server people
```

A new person sees nothing until they have a role. Roles belong to one project, so Sam can be a manager on Portal and a member on another project.

| What they can do | Owner | Manager | Member | Client |
| --- | --- | --- | --- | --- |
| See the project's work | Every project | Yes | Yes | Client view only |
| Change issues and tasks | Yes | Yes | Yes | No |
| Approve milestone plans | Yes | Yes | No | No |
| Give people roles | Any role | Member and client | No | No |

`dailies server owner "Sam" on` lets someone manage the whole server. There is always at least one owner.

## Remove access

```sh
dailies server role "Sam" Portal none
dailies server remove-person "Sam"
```

Removing a person takes away every role and cancels their keys at once. Their earlier work and log entries stay. Somebody added later with the same name starts with nothing.

## Give an assistant a key

Make one key for each assistant or tool, so you can cancel one without affecting the others.

```sh
dailies server add-key "Claude Code on a laptop" --for "Sam" --project Portal
dailies server keys
dailies server cancel-key ID
```

- **The key is shown once.** Dailies keeps only a SHA-384 fingerprint of it.
- **It works only for the projects you name,** and never does more than its person can do now. If Sam loses a project, so does the key.
- **It expires after 90 days.** Use `--days` to choose 1 to 365.
- **`--read-only`** makes a key that cannot change anything.
- **A key can never approve a plan or change who has access,** even when an owner made it.

## Read the activity log

```sh
dailies server log
dailies server log --check
```

The log records each person, role and key that was added, changed or removed. It also records refusals and when a key is used, at most once an hour per key. Add `--json` to export a page and `--before` to continue with older entries.

Dailies cannot change or delete an entry, and each entry is tied to the one before it. `--check` finds an entry that was changed or removed from the middle. It prints a code for the newest entry. Save that code somewhere else if you want to prove later that the newest entries are still there. Someone with full control of the server's files could replace the whole log, so the code is your independent record.

## Where it is stored

People, roles, keys and the log are in one private file next to your database, with `-access` added to its name. `dailies backup` does not include this file yet. Do not put it in a shared folder.
