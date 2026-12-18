"""CLI for local policy administration and recovery."""

import json
from datetime import date, datetime, timezone

from . import recovery, rollouts
from .tracker import require


def register(sub, clean):
    manager = sub.add_parser("policy", help="Sign, preview and apply project rules")
    commands = manager.add_subparsers(dest="operation", required=True)
    for name, description in {
        "keygen": "Create a private Ed25519 key file with POSIX ownership checks and print its public key",
        "sign": "Sign one complete rollout with the maintainer's private key",
        "preview": "Check a signed package and count affected local features without applying it",
        "apply": "Install a signed policy for one local project",
        "status": "Show the active rollout and its expiry",
        "history": "List accepted rollouts for this project",
    }.items():
        p = commands.add_parser(name, help=description, description=description)
        p.add_argument("--json", action="store_true")
        if name == "keygen":
            p.add_argument("path", type=clean, metavar="PRIVATE_FILE")
            continue
        p.add_argument("project", type=clean, metavar="PROJECT")
        if name == "sign":
            for field in ("config", "team", "reason", "signing-key", "output"):
                p.add_argument("--" + field, type=clean, required=True)
            p.add_argument("--rollout", type=int, required=True)
            p.add_argument(
                "--expires",
                type=date.fromisoformat,
                required=True,
                metavar="YYYY-MM-DD",
                help="first invalid day, midnight UTC",
            )
            p.add_argument(
                "--keep",
                action="append",
                default=[],
                metavar="DIGEST",
                help="allow an original managed plan with this digest to keep its checks",
            )
        if name in ("apply", "preview"):
            p.add_argument("path", type=clean, metavar="PACKAGE")
            p.add_argument(
                "--trust", type=clean, metavar="PUBLIC_KEY", help="first use only, verify independently"
            )
            p.add_argument(
                "--checkpoint",
                type=int,
                metavar="ROLLOUT",
                help="independently confirmed current rollout for enrollment or recovery",
            )
            p.add_argument(
                "--baseline", type=clean, metavar="FILE", help="pin one organization profile on first use"
            )
    for name, description in (
        ("backup", "Back up to a new file or a .backup.vault directory for protected workspaces"),
        ("restore", "Restore a backup to an unused DAILIES_DB path"),
    ):
        cmd = sub.add_parser(name, help=description, description=description)
        if name == "backup":
            cmd.add_argument(
                "--include-checkpoints",
                action="store_true",
                help="Return stream, retirement and withdrawal checkpoints from the copied state",
            )
        if name == "restore":
            cmd.add_argument(
                "--backup-id",
                type=clean,
                metavar="ID",
                help="Require the saved protected backup ID before creating a workspace",
            )
            cmd.add_argument(
                "--grant-checkpoint",
                type=clean,
                metavar="DIGEST",
                help="Require the independently saved team stream grant checkpoint",
            )
            cmd.add_argument(
                "--recipient-blocks",
                type=clean,
                metavar="FILE",
                help="Recover local blocks with --grant-checkpoint on a regular publisher",
            )
            cmd.add_argument(
                "--disabled-grant",
                type=clean,
                action="append",
                metavar="FILE",
                help="Reapply a disabled publisher grant with --grant-checkpoint (repeatable)",
            )
            cmd.add_argument(
                "--retirement-records",
                type=clean,
                metavar="FILE",
                help="Recover missing local retirements using --retirement-checkpoint",
            )
            cmd.add_argument(
                "--retirement-checkpoint",
                type=clean,
                metavar="DIGEST",
                help="Require the independently saved publisher retirement checkpoint",
            )
            cmd.add_argument(
                "--withdrawal-checkpoint",
                type=clean,
                metavar="DIGEST",
                help="Require the independently saved withdrawal receipt checkpoint",
            )
        cmd.add_argument("file", type=clean)
        cmd.add_argument("--json", action="store_true")


def admin(action, path, opts):
    if action == "backup":
        return recovery.snapshot(path, opts["file"], include_checkpoints=opts["include_checkpoints"])
    if action == "restore":
        return recovery.snapshot(
            opts["file"],
            path,
            restore=True,
            backup_id=opts["backup_id"],
            grant_checkpoint=opts["grant_checkpoint"],
            recipient_blocks=opts["recipient_blocks"],
            disabled_grants=opts["disabled_grant"],
            withdrawal_checkpoint=opts["withdrawal_checkpoint"],
            retirement_records=opts["retirement_records"],
            retirement_checkpoint=opts["retirement_checkpoint"],
        )
    operation = opts.pop("operation")
    if operation == "keygen":
        return rollouts.generate(**opts)
    return rollouts.sign(**opts)


def run(store, operation, project, **opts):
    if operation in ("preview", "apply"):
        return rollouts.activate(store, project, preview=operation == "preview", **opts)
    state = rollouts.current(store.db, project)
    require(state, "No managed policy for this project.")
    now = store.clock()
    if operation == "status":
        return rollouts.summary(state, now)
    return {
        "history": [
            rollouts.summary(json.loads(row[0]), now)
            for row in store.db.execute(
                "SELECT state FROM policy_rollouts WHERE project=? ORDER BY rollout", (project,)
            )
        ]
    }


def show(result, as_json):
    if as_json:
        print(json.dumps(result))
    elif "history" in result:
        for item in result["history"]:
            print(item["rollout"], "·", item["team"], item["revision"], "·", item["reason"])
    else:
        for name, value in result.items():
            if value is not None:
                if name == "expires" and isinstance(value, (int, float)):
                    value = datetime.fromtimestamp(value, timezone.utc).isoformat()
                print(f"{name.replace('_', ' ').capitalize():<14} {value}")
