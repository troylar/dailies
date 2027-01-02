"""Dailies. One local database, optional local web view."""

import argparse
import getpass
import json
import math
import os
import re
import shlex
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing
from datetime import date
from pathlib import Path

from . import (
    __version__,
    access,
    artifacts,
    assistants,
    changelog,
    client_board,
    connected,
    dashboards,
    decisions,
    discussions,
    display,
    environment,
    git_hook,
    hooks,
    inbox,
    integrations,
    issue_report,
    kits,
    live_board,
    live_tools,
    mcp,
    permissions,
    policy,
    policy_cli,
    roadmap,
    schemes,
    settings,
    sharing,
    shifts,
    sources,
    status_updates,
    subscriptions,
    sync,
    sync_background,
    upgrade,
    vault,
    web_overview,
    workflow,
    writers,
)
from . import projects as project_registry
from .demo import demo
from .hooks import dispatch
from .storage import SCHEMA_VERSION, Store
from .tracker import COMMAND_HEARTBEAT, LINK_TYPES, PR_STATES, Error, require

GROUPS = {
    "Get started": "init integrate mcp environment run changelog update",
    "Find work": "demo info now watch web list rollup search decision thread inbox profile settings views kit kit-review kit-roster attention show users milestones briefing",
    "Plan and update": "project post git-hook sources plan describe correct attach roadmap link depends hierarchy add start note wait answer pause resume done result drop reopen",
    "Time a workflow": "flow begin pulse end time activity",
    "Trace the day": "today timeline session sessions handoff shift",
    "Review and deliver": "config defaults stages stage delivery pr prs repo-distance repo-open repo preflight review gate",
    "Manage local data": "policy permissions scheme workflow sharing withdraw withdrawal-checkpoint retirement-checkpoint grant-checkpoint backup restore storage storage-check archive-review vault-create vault-import",
    "Work as a team": "sync server",
    "Report and integrate": "report client-board client-feedback client-priority publish share team-keygen team-checkpoint team-notice-keygen team-notice team-retire team-grant team-plan team-send team-receive team-outbox team-compare team-suspend team-progress team-dependency events hook receipt subscription writer revoke-access record observe hook-status",
}


def clean(s):
    if not s.strip() or not s.isprintable():
        raise argparse.ArgumentTypeError("Expected a nonempty, single-line value.")
    return s.strip()


def payload(text):
    """Allow structured plugin observations, never arbitrary event fields."""
    try:
        value = json.loads(text)
        json.dumps(value, allow_nan=False, ensure_ascii=False).encode("utf-8")
    except (ValueError, RecursionError) as exc:
        raise argparse.ArgumentTypeError("Expected a finite JSON object.") from exc
    if not isinstance(value, dict):
        raise argparse.ArgumentTypeError("Expected a JSON object.")
    return value


def head(s):
    if not re.fullmatch(r"[0-9a-fA-F]{40}(?:[0-9a-fA-F]{24})?", s):
        raise argparse.ArgumentTypeError("Supply the full commit hash.")
    return s.lower()


def cost(s):
    value = float(s)
    if not math.isfinite(value) or value < 0:
        raise argparse.ArgumentTypeError("Expected a nonnegative cost.")
    return value


def tokens(s):
    value = int(s)
    if value < 0:
        raise argparse.ArgumentTypeError("Expected a nonnegative token count.")
    return value


def parser():
    p = argparse.ArgumentParser(
        prog="dailies",
        usage="dailies [--version] COMMAND [options]",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="""Dailies · Track work locally, from first task to delivery.

Start here
  dailies init                           Connect a coding assistant.
  dailies changelog                      Explore what is new.
  dailies demo                           Explore sample work. Press q to quit.
  dailies plan APP-42 "Invite a user"    Create your own feature.
  dailies add APP-42 "Write the email"   Get a task ID.
  dailies start APP-42 1                 Use the ID you received.
  dailies watch APP-42                   Follow progress live.""",
        epilog="Commands by purpose\n"
        + "\n".join(f"  {group:<22} {names}" for group, names in GROUPS.items())
        + "\n\nRun dailies COMMAND --help for available options."
        + "\nUse dailies info to locate your database. Use --json for machine-readable reports.",
    )
    p.add_argument("--version", action="version", version=f"Dailies {__version__}")
    p.add_argument("--origin", type=clean, help="source label for new events, e.g. CI or Claude Desktop")
    p.add_argument(
        "--person", type=clean, metavar="NAME", help="read a teammate's synced work, e.g. --person Dana now"
    )
    sub = p.add_subparsers(dest="action", prog=p.prog, help=argparse.SUPPRESS, metavar="COMMAND")

    subscriptions.register(sub, clean)
    writers.register(sub, clean)
    sync.arguments(sub, clean)
    access.register(sub, clean)
    browser = sub.add_parser("web", help="Open the local, live dashboard (read-only by default)")
    browser.add_argument(
        "--edit", action="store_true", help="enable local links, task timers and wait requests"
    )
    browser.add_argument(
        "operation",
        nargs="?",
        choices=("start", "status", "stop"),
        help="manage the background dashboard for this workspace",
    )
    browser.add_argument(
        "--json", action="store_true", help="print background status without opening a browser"
    )
    browser.add_argument("--demo", action="store_true", help="show isolated sample projects")
    browser.add_argument("--port", type=int, default=0, help="local port (default: choose a free port)")
    browser.add_argument("--no-open", action="store_true", help="print the URL without opening a browser")
    browser.add_argument(
        "--team-folder", type=clean, metavar="DIR", help="read team snapshots from this synced folder"
    )
    browser.add_argument("--team-trust", type=clean, metavar="FILE", help="require signed team snapshots")
    browser.add_argument(
        "--recipient-key", type=clean, metavar="FILE", help="require encrypted team snapshots"
    )
    share = sub.add_parser("share", help="Publish selected project summaries to a team folder")
    share.add_argument("--folder", type=clean, required=True)
    share.add_argument("--project", dest="projects", type=clean, required=True, action="append")
    share.add_argument("--as", dest="owner", type=clean, required=True, help="your team display name")
    share.add_argument(
        "--roadmap",
        dest="include_roadmap",
        action="store_true",
        help="include rank, priority and dates in version 2 summaries",
    )
    share.add_argument("--exchange", type=clean, metavar="NAME", help="exchange name for signed snapshots")
    share.add_argument("--signing-key", type=clean, metavar="FILE", help="owner-only Ed25519 signing key")
    share.add_argument(
        "--recipients", type=clean, metavar="FILE", help="encrypt for a local YAML list of public keys"
    )
    share.add_argument("--json", action="store_true")
    keygen = sub.add_parser(
        "team-keygen", help="Create an encrypted-folder recipient key with POSIX ownership checks"
    )
    keygen.description = "Create a private recipient key on a device with POSIX ownership checks."
    keygen.add_argument("file", type=clean)
    keygen.add_argument("--json", action="store_true")
    setup = sub.add_parser(
        "team-grant", help="Prepare and inspect grants or block a recipient on this publisher"
    )
    grant_ops = setup.add_subparsers(dest="operation", required=True)
    prepare = grant_ops.add_parser(
        "prepare",
        help="Write new local grant YAML for one project and recipient",
        description="Write a new local YAML file for one project and one recipient. Expiry is at the start of the selected UTC date",
    )
    for option in ("project", "exchange", "signing-key", "recipients", "output"):
        prepare.add_argument("--" + option, type=clean, required=True)
    prepare.add_argument(
        "--plan-issue",
        type=clean,
        help="Create a dedicated grant for one issue plan, including task names and dependency references",
    )
    prepare.add_argument(
        "--expires",
        type=date.fromisoformat,
        metavar="YYYY-MM-DD",
        required=True,
        help="expires at midnight UTC at the start of this date",
    )
    prepare.add_argument(
        "--allow-pipe", action="store_true", help="Authorize process pipes in addition to folders"
    )
    prepare.add_argument("--json", action="store_true")
    block = grant_ops.add_parser(
        "block-recipient",
        description="Preview a permanent block on this publisher. Confirm only after independently verifying both IDs. Existing copies and other publishers are unaffected",
        help="Permanently stop encrypted team publication to a lost key on this publisher",
    )
    block.add_argument(
        "--recipient-id", type=clean, required=True, help="independently verified full fingerprint"
    )
    block.add_argument("--confirm", type=clean, help="token from the reviewed local preview")
    block.add_argument("--json", action="store_true")
    inventory = grant_ops.add_parser(
        "inventory",
        help="Compare reviewed local grant files with recorded publisher streams",
        description="Find streams for a recipient in one publishing workspace without changing grants",
    )
    inventory.add_argument(
        "--recipient-id", type=clean, required=True, help="full recipient fingerprint from a trusted grant"
    )
    inventory.add_argument(
        "--grant",
        type=clean,
        action="append",
        required=True,
        help="local grant YAML file, repeat in review order",
    )
    inventory.add_argument("--json", action="store_true")
    verify = grant_ops.add_parser(
        "check",
        help="Compare a local grant with an independently verified digest",
        description="Compare the local recipient, grant digest and stored membership without enrolling",
    )
    verify.add_argument("--grant", type=clean, required=True)
    verify.add_argument("--recipient-key", type=clean, required=True)
    verify.add_argument(
        "--expect", type=clean, required=True, help="full grant digest obtained independently"
    )
    verify.add_argument("--json", action="store_true")
    shared_plan = sub.add_parser(
        "team-plan", help="Preview or read a signed issue plan without importing tasks"
    )
    shared_plan.add_argument(
        "operation",
        choices=("preview", "show", "compare", "pickup"),
        help="Use pickup for unfinished work in the received plan",
    )
    shared_plan.add_argument("--grant", type=clean, required=True)
    shared_plan.add_argument("--recipient-key", type=clean, help="Required for show, compare and pickup")
    shared_plan.add_argument(
        "--expect-pin", metavar="PIN", help="Require an independently confirmed plan pin for pickup"
    )
    shared_plan.add_argument(
        "--expect-stream", metavar="CODE", help="Require the publisher's comparison code to match at pickup"
    )
    shared_plan.add_argument(
        "--baseline", type=clean, metavar="FILE", help="Compare with an accepted encrypted batch"
    )
    shared_plan.add_argument("--json", action="store_true")
    send = sub.add_parser("team-send", help="Queue and write an encrypted progress batch")
    for option in ("grant", "signing-key", "recipients"):
        send.add_argument("--" + option, type=clean, required=True)
    route = send.add_mutually_exclusive_group(required=True)
    route.add_argument(
        "--pipe", action="store_true", help="Send one encrypted batch to a POSIX pipe on stdout"
    )
    route.add_argument(
        "--folder",
        type=clean,
        action="append",
        help="Write the same batch to each selected folder (up to 8)",
    )
    selection = send.add_mutually_exclusive_group(required=True)
    selection.add_argument("--issue", action="append", type=clean)
    selection.add_argument("--replay", type=int)
    selection.add_argument(
        "--plan", type=clean, metavar="DIGEST", help="Send the exact reviewed team-plan preview"
    )
    send.add_argument("--json", action="store_true")
    suspend = sub.add_parser(
        "team-suspend", help="Preview or apply a disabled grant on one offline publisher"
    )
    suspend.add_argument("--previous", type=clean, required=True, help="previous enabled grant file")
    suspend.add_argument("--grant", type=clean, required=True, help="newer disabled grant file")
    suspend.add_argument(
        "--before-first-send",
        action="store_true",
        help="record a suspension only for a prepared, unregistered stream",
    )
    suspend.add_argument("--confirm", type=clean, help="token from the reviewed preview")
    suspend.add_argument("--json", action="store_true")
    outbox = sub.add_parser(
        "team-outbox", help="Check queued progress files in a local folder without sending"
    )
    outbox.add_argument("--grant", required=True, type=clean)
    outbox.add_argument(
        "--folder",
        required=True,
        type=clean,
        action="append",
        help="Check copies in selection order (up to 8 folders)",
    )
    outbox.add_argument("--start", type=int, default=1, help="first queued batch position to inspect")
    outbox.add_argument("--json", action="store_true")
    compare = sub.add_parser("team-compare", help="Compare offline progress positions without sending")
    compare.add_argument("side", choices=("publisher", "receiver"))
    compare.add_argument("--grant", required=True, type=clean)
    compare.add_argument("--recipient-key", type=clean, help="required on the receiver only")
    compare.add_argument("--expect", type=clean, metavar="CODE", help="code from the opposite side")
    compare.add_argument("--json", action="store_true")
    progress = sub.add_parser(
        "team-progress", help="Inspect latest issue counts in a received progress stream"
    )
    progress.add_argument("--grant", required=True, type=clean)
    progress.add_argument("--recipient-key", required=True, type=clean)
    mode = progress.add_mutually_exclusive_group()
    mode.add_argument("--after", type=clean, help="continue with the preceding page token")
    mode.add_argument(
        "--dependency",
        nargs=4,
        type=clean,
        metavar=("LOCAL", "REFERENCE", "STREAM", "KEY"),
        help="compare a private requirement with one explicitly selected publisher issue",
    )
    progress.add_argument("--json", action="store_true")
    matches = sub.add_parser("team-dependency", help="Reuse a confirmed dependency in a receiving vault")
    match_ops = matches.add_subparsers(dest="operation", required=True)
    combined = match_ops.add_parser(
        "combined",
        help="Compare confirmed dependencies across publisher streams",
        description="Check 1–50 local issues across 2–16 streams of one exchange. Each shared upstream issue counts once.",
    )
    combined.add_argument(
        "--grant",
        type=clean,
        action="append",
        required=True,
        metavar="FILE",
        help="repeat for each selected stream",
    )
    combined.add_argument("--recipient-key", type=clean, required=True, metavar="FILE")
    combined.add_argument(
        "--summary", action="store_true", help="only counts and status breakdowns for a current comparison"
    )
    combined.add_argument("--json", action="store_true")
    overview = match_ops.add_parser(
        "overview",
        help="Count shared upstream work once across selected issues",
        description="Group saved requirements for up to 50 distinct local issues. Only fresh reports contribute to totals.",
    )
    for comparison in (overview, combined):
        comparison.add_argument(
            "--impact",
            action="store_true",
            help="rank dependencies by the number of selected issues they affect",
        )
        comparison.add_argument("locals", nargs="*", type=clean, metavar="LOCAL")
        comparison.add_argument(
            "--dashboard",
            type=clean,
            metavar="ID",
            help="use a saved dashboard instead of listing local issues",
        )
        comparison.add_argument(
            "--revision", type=int, help="use this layout revision instead of the pin or latest"
        )
        comparison.add_argument("--user", type=clean, help="local dashboard owner")
    overview.add_argument("--grant", type=clean, required=True)
    overview.add_argument("--recipient-key", type=clean, required=True)
    overview.add_argument("--json", action="store_true")
    for op, description in (
        ("save", "Save the selected issue for a private requirement"),
        ("show", "Read the latest progress for a saved match"),
        ("forget", "Forget only the specified match"),
    ):
        pair = match_ops.add_parser(op, help=description, description=description)
        pair.add_argument("local", type=clean, metavar="LOCAL")
        pair.add_argument("reference", type=clean, metavar="REFERENCE")
        if op != "show":
            pair.add_argument("stream", type=clean, metavar="STREAM")
            pair.add_argument("issue", type=clean, metavar="KEY")
        pair.add_argument("--grant", type=clean, required=True)
        pair.add_argument("--recipient-key", type=clean, required=True)
        pair.add_argument("--json", action="store_true")
    receive = sub.add_parser(
        "team-receive", help="Receive an encrypted progress batch in a protected workspace"
    )
    receive.add_argument("--grant", type=clean, required=True)
    receive.add_argument("--recipient-key", type=clean, required=True)
    delivery = receive.add_mutually_exclusive_group()
    delivery.add_argument(
        "--pipe", action="store_true", help="Read one encrypted batch from a POSIX pipe on stdin"
    )
    delivery.add_argument("--file", type=clean, help="Receive one encrypted batch")
    delivery.add_argument(
        "--folder",
        action="append",
        type=clean,
        help="Scan progress batches together (repeat for up to 8 folders)",
    )
    mode = receive.add_mutually_exclusive_group()
    mode.add_argument(
        "--until",
        type=clean,
        metavar="CODE",
        help="Receive until the exact publisher comparison code matches a clean folder scan",
    )
    receive.add_argument(
        "--timeout",
        type=int,
        metavar="SECONDS",
        help="Wait budget for --until (1–3600 seconds, default 120)",
    )
    mode.add_argument("--follow", action="store_true", help="Watch a folder until interrupted or suspended")
    receive.add_argument("--interval", type=int, help="Seconds between folder polls (1–3600, default 10)")
    receive.add_argument("--json", action="store_true")
    checkpoint = sub.add_parser(
        "team-checkpoint", help="Record verified folder revisions in this workspace"
    )
    checkpoint.add_argument("--team-folder", required=True, type=clean, metavar="DIR")
    checkpoint.add_argument("--team-trust", required=True, type=clean, metavar="FILE")
    checkpoint.add_argument("--recipient-key", type=clean, metavar="FILE")
    checkpoint.add_argument("--json", action="store_true")
    authority_key = sub.add_parser(
        "team-notice-keygen",
        help="Create a dedicated ML-DSA-65 retirement authority with POSIX ownership checks and print its fingerprint",
    )
    authority_key.description = "Create a private retirement authority key with POSIX ownership checks."
    authority_key.add_argument("file", type=clean, metavar="PRIVATE_FILE")
    authority_key.add_argument("--json", action="store_true")
    notice = sub.add_parser("team-notice", help="Sign a publisher retirement proposal for other receivers")
    notice.add_argument("--exchange", required=True, type=clean)
    notice.add_argument(
        "--public-key", required=True, type=clean, help="Publisher signing public key to retire"
    )
    signer = notice.add_mutually_exclusive_group(required=True)
    signer.add_argument(
        "--ml-dsa-key", type=clean, metavar="FILE", help="Dedicated ML-DSA-65 authority private key"
    )
    signer.add_argument(
        "--signing-key",
        type=clean,
        metavar="FILE",
        help="Dedicated Ed25519 retirement authority private key",
    )
    notice.add_argument(
        "--expires",
        required=True,
        type=date.fromisoformat,
        metavar="YYYY-MM-DD",
        help="First invalid day at midnight UTC",
    )
    notice.add_argument("--output", required=True, type=clean, metavar="FILE")
    notice.add_argument("--json", action="store_true")
    retire = sub.add_parser(
        "team-retire", help="Preview or permanently retire a publisher on this receiver"
    )
    retire.add_argument("--exchange", required=True, type=clean)
    subject = retire.add_mutually_exclusive_group(required=True)
    subject.add_argument("--notice", type=clean, metavar="FILE", help="Signed retirement proposal")
    retire.add_argument(
        "--authority", type=clean, help="Trusted Ed25519 public key or mldsa65: fingerprint"
    )
    subject.add_argument("--public-key", type=clean, help="Publisher signing public key in lowercase hex")
    retire.add_argument(
        "--confirm", type=clean, help="Repeat the preview confirmation to retire this key for this exchange"
    )
    retire.add_argument("--json", action="store_true")
    assistants.register(sub, clean)
    integrations.register(sub, clean)
    from .web_activity import WINDOWS

    status = sub.add_parser(
        "hook-status", help="Check observed tool calls and issue links across all projects"
    )
    status.add_argument("--hours", type=int, choices=WINDOWS, default=1)
    status.add_argument("--json", action="store_true")
    environment.register(sub, clean)
    project_registry.arguments(sub, clean)
    status_updates.arguments(sub, clean)
    sources.arguments(sub, clean)
    live_board.arguments(sub, clean)
    settings.arguments(sub, clean)
    mcp.arguments(sub, clean)
    connected.arguments(sub, clean)
    git_hook.arguments(sub, clean)
    changelog.register(sub, clean)
    update = sub.add_parser(
        "update", help="Check PyPI for a newer stable release or install an exact update"
    )
    operation = update.add_mutually_exclusive_group()
    operation.add_argument(
        "--apply",
        type=clean,
        metavar="VERSION",
        help="back up the database and install this newer stable version",
    )
    operation.add_argument("--json", action="store_true", help="print the check result as JSON")
    operation.add_argument("--skills", action="store_true", help="refresh existing managed skills offline")
    update.add_argument("--skill-path", type=clean, help="skill root to check or refresh (default home)")
    policy_cli.register(sub, clean)
    permissions.register(sub)
    schemes.register(sub)
    kits.register(sub)
    client_board.register(sub)
    create = sub.add_parser(
        "vault-create",
        help="Create a private SQLCipher workspace on macOS or Linux using the OS key service",
    )
    create.description = "Protected workspaces require macOS or Linux, SQLCipher and the OS key service."
    create.add_argument("directory", type=clean, metavar="DIR.vault")
    conversion = sub.add_parser(
        "vault-import", help="Convert an offline schema 6 snapshot to a new encrypted archive"
    )
    conversion.add_argument("snapshot", type=clean)
    conversion.add_argument("destination", type=clean, metavar="DIR.backup.vault")
    conversion.add_argument("--json", action="store_true")
    usage = sub.add_parser(
        "storage", help="Measure local database files and free space. Open only for --breakdown"
    )
    usage.add_argument(
        "--reserve-mib",
        type=int,
        default=0,
        help="compare available space to this reserve without changing any settings",
    )
    sample = usage.add_mutually_exclusive_group()
    sample.add_argument(
        "--record-day", action="store_true", help="save today's UTC allocation sample locally"
    )
    sample.add_argument(
        "--import-day", action="store_true", help="save today's sample and flag a one-off import"
    )
    sample.add_argument(
        "--breakdown",
        action="store_true",
        help="open the current workspace read-only to inspect database pages",
    )
    usage.add_argument("--json", action="store_true")
    checkpoint = sub.add_parser(
        "withdrawal-checkpoint", help="Check local withdrawal receipts and print their recovery digest"
    )
    checkpoint.add_argument("--json", action="store_true")
    grants = sub.add_parser(
        "grant-checkpoint", help="Print a recovery digest for local team grants and blocked recipients"
    )
    coverage = grants.add_mutually_exclusive_group()
    coverage.add_argument(
        "--include-streams",
        action="store_true",
        help="Check publisher batches and received progress, including gaps, plans and conflicts",
    )
    coverage.add_argument(
        "--include-outbox",
        action="store_true",
        help="Include every local encrypted publisher batch in the checkpoint for restore or storage-check",
    )
    grants.add_argument(
        "--save-blocks",
        type=clean,
        metavar="FILE",
        help="Save recipient fingerprints from a regular publisher to a new private file",
    )
    grants.add_argument("--json", action="store_true")
    retirements = sub.add_parser(
        "retirement-checkpoint", help="Print a recovery digest for local publisher retirements"
    )
    retirements.add_argument(
        "--save", type=clean, metavar="FILE", help="Save opaque retirement records to a new private file"
    )
    retirements.add_argument("--json", action="store_true")
    archive = sub.add_parser(
        "archive-review", help="Review holds on a trusted offline archive without modifying it"
    )
    archive.add_argument(
        "archive", nargs="?", metavar="ARCHIVE", type=clean, help="trusted offline SQLite copy"
    )
    archive.add_argument(
        "--checkpoint", type=clean, metavar="FILE", help="independently confirmed current JSON checkpoint"
    )
    archive.add_argument("--demo", action="store_true", help="practice with synthetic records in memory")
    archive.add_argument(
        "--sequences",
        action="store_true",
        help="include missing and conflicting sequence numbers as inclusive ranges",
    )
    archive.add_argument("--json", action="store_true")
    storage = sub.add_parser("storage-check", help="Inspect local storage without applying a migration")
    storage.add_argument("--json", action="store_true")
    storage.add_argument(
        "--backup-id",
        metavar="ID",
        help="Check an offline .backup.vault selected by DAILIES_DB against its saved ID",
    )
    storage.add_argument(
        "--grant-checkpoint",
        type=clean,
        metavar="DIGEST",
        help="With --backup-id, also verify the saved stream grant checkpoint",
    )
    info = sub.add_parser("info", help="Show the local database path and version without upgrading it")
    info.add_argument("--json", action="store_true")

    milestones = sub.add_parser("milestones", help="Plan and track project milestones across features")
    commands = milestones.add_subparsers(dest="operation", required=True)
    for operation, description in {
        "show": "Show approved milestones, task IDs and unassigned work",
        "watch": "Follow live project totals and browse milestones",
        "export": "Print editable YAML for the current plan or a specific draft",
        "compare": "Compare task progress with a YAML proposal without saving it",
        "draft": "Validate and save a proposal without changing the approved plan",
        "diff": "Inspect a proposed revision and task moves",
        "apply": "Approve an exact draft after review",
        "history": "Show proposal and approval timestamps",
    }.items():
        op = commands.add_parser(operation, help=description, description=description)
        demoable = operation in ("show", "watch", "export")
        op.add_argument("project", metavar="PROJECT", type=clean, nargs="?" if demoable else None)
        if demoable:
            op.add_argument("--demo", action="store_true", help="use the in-memory Portal example")
        if operation == "show":
            op.add_argument(
                "--html",
                metavar="FILE",
                type=clean,
                help="save selected release totals to a new offline HTML file",
            )
            from .reports import DELIVERY_FILTERS

            op.add_argument(
                "--delivery",
                choices=DELIVERY_FILTERS,
                help="show contributing issues for selected releases",
            )
            op.add_argument(
                "--remaining", action="store_true", help="list unfinished tasks in selected releases"
            )
            op.add_argument("--page", type=int, help="remaining task or delivery issue page, starting at 1")
            scope = op.add_mutually_exclusive_group()
            scope.add_argument(
                "--release",
                action="append",
                type=clean,
                metavar="ID",
                help="combine approved milestone IDs into a release roadmap (repeatable)",
            )
            scope.add_argument(
                "--milestone", type=clean, metavar="ID", help="show one milestone or unassigned"
            )
        if operation in ("apply", "diff", "export"):
            op.add_argument("--draft", type=clean, required=operation == "apply", metavar="vN")
        if operation == "compare":
            op.add_argument(
                "--release",
                action="append",
                type=clean,
                metavar="ID",
                help="limit both plans to selected milestone IDs (repeatable)",
            )
        if operation in ("draft", "compare"):
            op.add_argument("--from", dest="source", type=clean, required=True, metavar="FILE")
        if operation in ("draft", "apply"):
            op.add_argument(
                "--user", type=clean, default=os.environ.get("DAILIES_USER") or getpass.getuser()
            )
            op.add_argument("--agent", type=clean, default=os.environ.get("DAILIES_AGENT") or None)
        if operation != "watch":
            op.add_argument("--json", action="store_true")

    for action, help_text in (
        ("events", "Stream committed events as JSON Lines"),
        ("hook", "Deliver events to a named consumer via stdin. Append -- COMMAND"),
    ):
        stream = sub.add_parser(action, help=help_text, description=help_text)
        if action == "hook":
            stream.add_argument("name", type=clean)
            stream.add_argument("--timeout", type=int, default=30)
            stream.add_argument("--attempts", type=int, default=1, help="total attempts per page, 1–5")
        else:
            stream.add_argument("--after", type=int, default=0)
        stream.add_argument(
            "--metadata-only",
            action="store_true",
            help="send only change identifiers, scope, kind and time (requires --project)",
        )
        stream.add_argument("--follow", action="store_true")
        stream.add_argument(
            "--limit", type=int, help="source events to scan (per page with --follow, 1–5000)"
        )
        stream.add_argument("--kind", action="append", type=clean)
        stream.add_argument("--project", type=clean)
        stream.add_argument("--feature", type=clean)

    export = sub.add_parser("publish", help="Write a Markdown or HTML snapshot to a local file")
    export.add_argument("key", type=clean, metavar="FEATURE")
    export.add_argument("--output", "-o", type=clean, required=True)
    export.add_argument("--template", type=clean)
    export.add_argument("--watch", action="store_true", help="update when the feature changes")
    export.add_argument("--interval", type=int, metavar="SECONDS", help="refresh at a regular interval")
    export.add_argument("--demo", action="store_true", help="use in-memory sample work")

    def cmd(name, help, key=True):
        a = sub.add_parser(name, help=help, description=help)
        if key:
            a.add_argument("key", type=clean, metavar="FEATURE")
        if name not in ["demo", "watch", "time"]:
            a.add_argument("--json", action="store_true")
        if name not in [
            "defaults",
            "config",
            "gate",
            "demo",
            "watch",
            "show",
            "list",
            "rollup",
            "search",
            "today",
            "timeline",
            "activity",
            "prs",
            "users",
            "delivery",
            "sessions",
            "handoff",
            "attention",
        ]:
            a.add_argument(
                "--user",
                type=clean,
                default=os.environ.get("DAILIES_USER") or getpass.getuser(),
                help="human reporting this change",
            )
            a.add_argument("--agent", type=clean, default=os.environ.get("DAILIES_AGENT") or None)
            a.add_argument(
                "--origin", type=clean, default=argparse.SUPPRESS, help="source label for this update"
            )
        return a

    def lane(a):
        a.add_argument(
            "--lane",
            type=clean,
            default=os.environ.get("DAILIES_LANE") or "default",
            help="stable workflow name shared across issues",
        )

    def team_options(a):
        a.add_argument("--config", type=clean, default=os.environ.get("DAILIES_CONFIG") or None)
        a.add_argument("--team", type=clean, default=os.environ.get("DAILIES_TEAM") or None)

    team_options(cmd("config", "Validate and display shared team profiles", False))
    a = cmd("plan", "Create a feature with optional issue links")
    team_options(a)
    a.add_argument("title", type=clean)
    a.add_argument("--project", type=clean)
    a.add_argument("--ref", dest="refs", action="append", type=clean, default=[])
    a.add_argument("--description", help="purpose and expected outcome")
    a = cmd("correct", "Correct an issue or task title at a known issue revision")
    a.add_argument("--task", dest="id", type=int)
    a.add_argument("--title", required=True)
    a.add_argument("--reason", required=True)
    a.add_argument("--revision", type=int, required=True, dest="expected_events")
    a = cmd("describe", "Replace the issue description without changing progress")
    group = a.add_mutually_exclusive_group(required=True)
    group.add_argument("description", nargs="?", default=argparse.SUPPRESS)
    group.add_argument("--clear", action="store_const", const="", dest="description")
    a = cmd("attach", "List, add, save or remove local issue files")
    update = a.add_mutually_exclusive_group()
    update.add_argument("--add", metavar="FILE", type=clean)
    update.add_argument(
        "--verify", action="store_true", help="verify stored attachment bytes without modifying them"
    )
    update.add_argument(
        "--check", metavar="FILE", type=clean, help="estimate a new local attachment without saving"
    )
    update.add_argument("--limits", action="store_true", help="show effective attachment budgets")
    update.add_argument("--usage", action="store_true", help="compare logical and stored attachment bytes")
    update.add_argument("--remove", metavar="ID", type=clean)
    update.add_argument("--get", metavar="ID", type=clean)
    update.add_argument("--pin", metavar="ID", type=clean, help="retain an exact evidence revision")
    update.add_argument("--restore", metavar="ID", type=clean, help="copy a revision into a new head")
    update.add_argument(
        "--compare", metavar="ID", nargs=2, type=clean, help="compare two revisions locally"
    )
    a.add_argument("--base", metavar="ID", type=clean, help="revision an edit started from")
    a.add_argument(
        "--resolve", metavar="ID", type=clean, help="candidate to reconcile with the current base"
    )
    a.add_argument("--reason", type=clean, help="why this revision or pin matters")
    a.add_argument("--reserve-mib", type=int, help="leave this much free space when saving a revision")
    a.add_argument("--output", metavar="FILE", type=clean, help="new file for --get")
    a = cmd("link", "Link issue keys, URLs or other references")
    a.add_argument("refs", nargs="*", type=clean)
    a.add_argument(
        "--current-branch", action="store_true", help="link the current dedicated Git branch to this issue"
    )
    a.add_argument("--task", dest="id", type=int, help="attach to a task or group")
    a.add_argument(
        "--kind",
        dest="category",
        choices=LINK_TYPES,
        help="use issue for a GitHub issue or pr for a pull request when attaching owner/repo#123",
    )
    a.add_argument("--label", type=clean)
    a = cmd("depends", "Show upstream conditions and blocked issues, or change a private dependency")
    update = a.add_mutually_exclusive_group()
    update.add_argument("--add", type=clean, metavar="REFERENCE")
    update.add_argument("--remove", type=clean, metavar="REFERENCE")
    update.add_argument(
        "--set-tasks", type=clean, metavar="REFERENCE", help="replace the tasks for an existing requirement"
    )
    a.add_argument(
        "--task",
        dest="tasks",
        type=int,
        action="append",
        help="affected local task ID, repeat up to 24 times",
    )
    a.add_argument("--whole-issue", action="store_true", help="clear task selection with --set-tasks")
    a.add_argument("--condition", type=clean, help="what must happen before resuming")
    a.add_argument(
        "--team-folder", type=clean, metavar="DIR", help="read existing team snapshots for this query"
    )
    a.add_argument("--team-trust", type=clean, metavar="FILE", help="require signed team snapshots")
    a.add_argument("--recipient-key", type=clean, metavar="FILE", help="require encrypted team snapshots")
    a.add_argument(
        "--offset", type=int, default=0, help="first local dependent to show, direct issues first"
    )
    a = cmd("hierarchy", "Show or change the parent feature and roll up descendant issues")
    placement = a.add_mutually_exclusive_group()
    placement.add_argument("--under", dest="parent", type=clean, metavar="PARENT")
    placement.add_argument("--detach", action="store_true")
    a.add_argument("--limit", type=int, default=24)
    a.add_argument("--offset", type=int, default=0)
    a = cmd("add", "Add a task or group. Returns its local ID.")
    a.add_argument("name", type=clean)
    group = a.add_mutually_exclusive_group()
    group.add_argument("--parent", type=int, help="nest under a queued task or group ID")
    group.add_argument(
        "--group",
        "--milestone",
        dest="milestone",
        metavar="NAME",
        type=clean,
        help="nest under a local task group. Use dailies milestones for project outcomes",
    )
    a.add_argument("--test", action="store_true", help="require a passing test result to complete")
    for verb, desc in [
        ("start", "Claim or resume a task"),
        ("done", "Complete a task"),
        ("wait", "Record a blocker"),
        ("answer", "Answer a wait that names you and end it"),
        ("pause", "Pause a feature or release one task"),
        ("result", "Pass completes a test, fail marks it failed. Use --partial for a subset"),
        ("drop", "Remove a task from scope with its history intact"),
        ("reopen", "Restore a closed task"),
        ("note", "Add a timeline comment"),
    ]:
        a = cmd(verb, desc)
        if verb == "wait":
            a.add_argument("--on", type=clean, help="who needs to respond, or me for the reporting user")
        if verb == "note":
            a.add_argument(
                "--markdown", action="store_true", help="format this note in the web view. Use - for stdin"
            )
            a.add_argument("--task", dest="id", type=int)
            a.add_argument(
                "--check-in",
                action="store_true",
                help="record a routine check without moving the issue up the sidebar",
            )
        else:
            a.add_argument("id", type=int, metavar="TASK", nargs="?" if verb == "pause" else None)
        if verb == "result":
            a.add_argument("outcome", choices=["pass", "fail"])
            a.add_argument(
                "--partial",
                action="store_true",
                help="save a task note without changing status or timers. Include what ran and what remains",
            )
        if verb == "start":
            a.add_argument(
                "--current-branch",
                action="store_true",
                help="link this dedicated Git branch and start the task together",
            )
        else:
            if verb in ("note", "wait", "answer", "drop"):
                a.add_argument("detail", type=clean)
            else:
                a.add_argument("detail", nargs="?", type=clean, default=None)
    cmd("resume", "Resume a paused feature and its timers")
    a = cmd("flow", "Declare the ordered steps of a workflow. Tasks are tracked separately.")
    a.add_argument("names", nargs="+", type=clean)
    lane(a)
    for verb, desc in [
        ("begin", "Start a named step timer"),
        ("end", "End a timer and record the outcome"),
        ("pulse", "Confirm a long-running step is active"),
        ("time", "Time a command. Append -- followed by its arguments."),
    ]:
        a = cmd(verb, desc)
        a.add_argument("name", type=clean, metavar="STEP")
        lane(a)
        if verb == "end":
            a.add_argument("outcome", choices=["ok", "failed", "stopped"])
            a.add_argument("detail", nargs="?", type=clean, default=None)
        if verb in ("time", "begin"):
            a.add_argument("--task", dest="tasks", type=int, action="append", default=[])

    def filters(a):
        a.add_argument("--project", action="append", type=clean)
        a.add_argument("--user", action="append", type=clean, help="features this user has contributed to")
        a.add_argument("--active", action="store_true", help="only currently running work")

    a = cmd("sharing", "Pause or review outbound publication for the local workspace", False)
    a.add_argument("operation", choices=("status", "history", "pause", "resume"))
    a.add_argument("reference", nargs="?", metavar="ID", type=clean, help="specific pause to release")
    a.add_argument(
        "--hook", type=clean, metavar="NAME", help="limit this operation to an existing named hook"
    )
    a = cmd("withdraw", "List note IDs or withdraw a note from local history")
    choice = a.add_mutually_exclusive_group()
    choice.add_argument(
        "--status", type=clean, metavar="ID", help="inspect named hook delivery for a withdrawn note"
    )
    choice.add_argument(
        "--note", type=clean, metavar="ID", help="replace the selected note with a withdrawal marker"
    )
    a = cmd("search", "Find local work and decisions", False)
    a.add_argument("term", type=clean)
    a.add_argument("--project", type=clean)
    a.add_argument("--page", type=int, default=1)
    report = cmd("report", "Write a dashboard snapshot to a new local folder", False)
    report.add_argument("view_id")
    report.add_argument("--revision", type=int, required=True)
    report.add_argument("--output", type=clean, required=True)
    cmd("receipt", "Inspect the last scanned sequence for a named hook", False).add_argument(
        "name", type=clean
    )
    kit = cmd("kit", "Inspect pinned local guides and checklists")
    kit.add_argument(
        "--export", help="write a new portable JSON bundle of the pinned guides and checklists"
    )
    kit.add_argument("--signing-key", help="local private Ed25519 key for a portable bundle")
    kit.add_argument("manifest", type=clean, help="pinned YAML attachment ID")
    kit.add_argument("--withdrawn", action="append", default=[], metavar="SHA256")
    kit.add_argument("--preview", type=clean, metavar="SLOT")
    dashboards.register(cmd("views", "Save, inspect or reuse local dashboards", False))
    inbox.register(
        cmd("profile", "Set a local name, photo, role and quiet hours", False),
        cmd("inbox", "Review personal requests and discussion replies", False),
    )
    discussions.register(cmd("thread", "Read or update local issue discussions"), clean)
    a = cmd("decision", "Record, compare or withdraw issue decisions")
    ops = a.add_mutually_exclusive_group()
    ops.add_argument("--add", type=clean, metavar="TEXT", help="use - to read one line from stdin")
    ops.add_argument("--show", type=clean, metavar="ID")
    ops.add_argument("--redact", type=clean, metavar="ID")
    a.add_argument("--supersede", type=clean, metavar="ID")
    a.add_argument("--page", type=int, default=1)
    a = cmd("list", "Show all features", False)
    filters(a)
    from .reports import DELIVERY_FILTERS, STATUS_FILTERS

    a.add_argument(
        "--status", choices=STATUS_FILTERS, action="append", help="repeat to include any selected status"
    )
    a.add_argument(
        "--delivery",
        choices=DELIVERY_FILTERS,
        help="narrow by delivery evidence, independently of task status",
    )
    a.add_argument("--sort", choices=roadmap.SORTS)
    workflow.register(cmd("workflow", "Inspect or sign an issue workflow transition"))
    roadmap.register(cmd("roadmap", "Set planning dates, shared priority, rank and local custom fields"))
    a = sub.add_parser("repo-distance", help="Compare HEAD with a cached remote branch without fetching")
    a.add_argument("--worktree", required=True, help="root of a local checkout")
    a.add_argument("--remote", default="origin", help="remote name (default origin)")
    a.add_argument("--target", help="branch name (default cached remote HEAD)")
    a.add_argument("--json", action="store_true")
    a = sub.add_parser("repo-open", help="List one page of open pull requests without opening the tracker")
    source = a.add_mutually_exclusive_group(required=True)
    source.add_argument("--github", dest="github_slug", metavar="OWNER/REPOSITORY", type=clean)
    source.add_argument("--bitbucket-dc", metavar="PROJECT/REPOSITORY", type=clean)
    a.add_argument("--page", type=int, help="GitHub page number, starting at 1")
    a.add_argument("--start", type=int, help="Data Center start position, initially 0")
    a.add_argument("--json", action="store_true")
    a = cmd("repo", "Read or import revision-specific repository evidence")
    source = a.add_mutually_exclusive_group()
    source.add_argument("--from", dest="source", metavar="FILE", type=clean)
    source.add_argument("--github", metavar="OWNER/REPOSITORY#NUMBER", type=clean)
    source.add_argument("--bitbucket-dc", metavar="PROJECT/REPOSITORY#NUMBER", type=clean)
    source.add_argument("--bitbucket-cloud", metavar="WORKSPACE/REPOSITORY#NUMBER", type=clean)
    a = cmd("preflight", "Show or import checks required before pushing")
    a.add_argument("--from", dest="source", metavar="FILE", type=clean)
    a.add_argument("--pr", type=clean, help="bind this import to an existing PR head")
    a.add_argument("--worktree", metavar="PATH", type=clean)
    a.add_argument("--repository", metavar="HOST/OWNER/REPO", type=clean)
    a.add_argument("--coverage-json", metavar="FILE", type=clean, help="coverage.py head report")
    a.add_argument("--baseline-json", metavar="FILE", type=clean, help="coverage.py target report")
    a.add_argument("--scope", type=clean, help="name of the instrumented suite")
    a.add_argument("--junit-xml", metavar="FILE", type=clean, help="test cases from JUnit XML")
    a = cmd("record", "Append a namespaced plugin observation")
    a.add_argument("topic", type=clean)
    a.add_argument("payload", type=payload, metavar="JSON")
    cmd("show", "Print the feature and task tree")
    a = cmd("defaults", "Show or update the delivery stages for future features", False)
    a.add_argument("project", type=clean)
    a.add_argument("names", nargs="*", metavar="STAGE", type=clean)
    a.add_argument("--clear", action="store_true")
    a = cmd("attention", "List items needing attention", False)
    a.add_argument("--mine", action="store_true", help="only task waits directed to me")
    a.add_argument("keys", nargs="*", type=clean)
    filters(a)
    a = cmd("stages", "Set an ordered delivery plan, or adopt the project default")
    a.add_argument("names", type=clean, nargs="*", metavar="STAGE")
    a.add_argument(
        "--project-default",
        action="store_true",
        help="also use these stages for future features in this project",
    )
    a = cmd("stage", "Confirm the next delivery stage or record a wait")
    a.add_argument("name", type=clean, metavar="STAGE")
    group = a.add_mutually_exclusive_group()
    group.add_argument("--wait", type=clean, metavar="REASON")
    group.add_argument("--resume", action="store_true")
    group.add_argument("--reopen", action="store_true", help="reset this stage and every later one")
    a.add_argument("--note", type=clean, dest="detail")
    cmd("delivery", "Delivery stages, evidence and elapsed times")
    a = cmd("handoff", "Preview a local plan without notes or session details")
    a.add_argument("--pin", type=clean)
    a.add_argument(
        "--remaining",
        action="store_true",
        help="Show unfinished tasks and their groups at the selected pin",
    )
    shifts.register(cmd("shift", "Record a local shift request, response or acknowledgment"))
    cmd("sessions", "Agent session history and handoffs")
    a = cmd("session", "Track one session per user and agent on a feature")
    a.add_argument("operation", choices=("start", "end", "pulse", "stop", "handoff"))
    a.add_argument("session", type=clean, metavar="ID")
    for field in ("model", "skill", "version", "repo", "branch", "worktree"):
        a.add_argument("--" + field, type=clean)
    a.add_argument("--from", dest="source", type=clean, help="claim a previous handoff by session ID")
    a.add_argument("--note", dest="detail", type=clean)
    a.add_argument("--tokens", type=tokens)
    a.add_argument("--cost-usd", type=cost)
    a = cmd("timeline", "Show timestamped events")
    a.add_argument("--user", type=clean)
    cmd("gate", "Evaluate all required checks against the reported PR heads")
    a = cmd("review", "Report one checklist result for an exact PR commit")
    a.add_argument("ref", type=clean)
    a.add_argument("check", type=clean)
    a.add_argument("outcome", choices=("pass", "fail"))
    a.add_argument("--source", choices=("human", "ci", "ai"), required=True)
    a.add_argument("--evidence", type=clean, dest="detail", required=True)
    a.add_argument("--head", type=head, required=True)
    a = cmd("pr", "Record a pull request or update its last reported state")
    a.add_argument("--head", type=head)
    a.add_argument("ref", type=clean)
    a.add_argument("status", nargs="?", choices=PR_STATES)
    a.add_argument("--title", type=clean)
    a.add_argument("--author", type=clean)
    a.add_argument("--note", dest="detail", type=clean)
    a.add_argument("--task", dest="tasks", type=int, action="append", default=[])
    a = cmd("prs", "List tracked pull requests", False)
    a.add_argument("keys", nargs="*", type=clean)
    a.add_argument("--open", action="store_true")
    filters(a)
    a = cmd("users", "List contributors to locally tracked features", False)
    a.add_argument("--project", action="append", type=clean)
    a = cmd("rollup", "Combine task progress and remaining effort for watched issues", False)
    a.add_argument("keys", nargs="*", type=clean, metavar="ISSUE")
    a.add_argument(
        "--dashboard", type=clean, help="estimate a saved dashboard instead of listing issue keys"
    )
    a.add_argument("--revision", type=int, help="use this layout revision instead of the pin or latest")
    a.add_argument("--user", type=clean, help="local dashboard owner")
    a = cmd("briefing", "Summarize completed work, scope changes and what needs attention", False)
    a.add_argument("--project", type=clean)
    a.add_argument("--days", type=int, choices=web_overview.BRIEFING_DAYS, default=1)
    a = cmd("today", "Compare the start and end of a local calendar day")
    a.add_argument("--date", type=date.fromisoformat, metavar="YYYY-MM-DD")
    cmd("activity", "Step timings, current work, retries and historical estimates")
    for verb, desc in [("watch", "Follow progress live"), ("demo", "Explore the sample in memory")]:
        a = cmd(verb, desc, False)
        a.add_argument("--attention", action="store_true", help="open the attention view")
        if verb == "watch":
            a.add_argument("keys", nargs="*", type=clean)
            filters(a)
        a.add_argument("--once", action="store_true")
    return p


def timed(store, key, actor, params, argv, *, spawn=subprocess.Popen):
    require(argv, "Supply a command after --")
    stopping = False

    def request_stop(signum, frame):
        nonlocal stopping
        stopping = True

    previous = signal.getsignal(signal.SIGTERM)
    handle_term = threading.current_thread() is threading.main_thread() and previous != signal.SIG_IGN
    if handle_term:
        signal.signal(signal.SIGTERM, request_stop)
    try:
        return run_timed(store, key, actor, params, argv, spawn, lambda: stopping)
    finally:
        if handle_term:
            signal.signal(signal.SIGTERM, previous)


def run_timed(store, key, actor, params, argv, spawn, stopping):
    event = store.write(key, "begin", actor, wrapped=True, **params)[0]
    ident = {"user": params["user"], "lane": params["lane"], "name": params["name"], "token": event["at"]}
    outcome, code = "stopped", 130
    child = None
    try:
        if stopping():
            raise KeyboardInterrupt
        child = spawn(hooks.command(argv))
        heartbeat = time.monotonic() + COMMAND_HEARTBEAT
        while not stopping():
            try:
                code = child.wait(timeout=1)
                break
            except subprocess.TimeoutExpired:
                if time.monotonic() >= heartbeat:
                    store.write(key, "pulse", actor, **ident)
                    heartbeat = time.monotonic() + COMMAND_HEARTBEAT
        if stopping():
            raise KeyboardInterrupt
        if code < 0:
            code = 128 - code
        outcome = "ok" if code == 0 else "failed"
    except KeyboardInterrupt:
        code = 143 if stopping() else 130
        if child and child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
    except OSError as err:
        code = 127
        print("dailies:", err, file=sys.stderr)
    finally:
        closing = store.write(key, "end", actor, outcome=outcome, exit=code, **ident)[0]
        print(
            f"dailies · {key} · {params['name']} · {outcome} · {display.duration(closing['at'] - event['at'])}",
            file=sys.stderr,
        )
    return code


def database_info(path, as_json):
    """Inspect the selected file without running any Store migrations."""
    schema, project = None, None
    if path != ":memory:":
        file = (
            Path(path).expanduser().absolute()
            if vault.selected(path)
            else Path(path).expanduser().resolve()
        )
        path = str(file)
        if vault.selected(path):
            with closing(Store(path, read_only=True).db) as db:
                schema = db.execute("PRAGMA user_version").fetchone()[0]
                project = project_registry.current(db)
        elif file.exists():
            with closing(sqlite3.connect(file.as_uri() + "?mode=ro", uri=True)) as db:
                schema = db.execute("PRAGMA user_version").fetchone()[0]
                project = project_registry.current(db)
    project = project or project_registry.current(None)
    if as_json:
        print(
            json.dumps(
                dict(
                    version=__version__,
                    database=path,
                    schema=schema,
                    supported_schema=SCHEMA_VERSION,
                    project=project,
                    **({"protected": True} if vault.selected(path) else {}),
                )
            )
        )
        return
    if vault.selected(path):
        print("Protected workspace · SQLCipher")
    print(f"Dailies {__version__}  ·  supports schema {SCHEMA_VERSION}")
    print("Database", path)
    if schema is None:
        print("In memory" if path == ":memory:" else "No database yet. Try dailies demo or dailies plan.")
    elif 0 < schema < SCHEMA_VERSION:
        print(f"Schema {schema} · older data")
        print(upgrade.words(schema))
    elif schema < SCHEMA_VERSION:
        print(f"Schema {schema} · Back up this file and update all local clients before opening it.")
    elif schema > SCHEMA_VERSION:
        print(f"Schema {schema} · Update this client before opening the database.")
    else:
        print(f"Schema {schema} · up to date")
    if project["project"]:
        print(project_registry.explain(dict(project, project_source=project["source"])))


def main(args):
    argv = []
    offset = (
        2 if args[:1] and args[0] == "--origin" else int(bool(args) and args[0].startswith("--origin="))
    )
    if len(args) > offset and args[offset] in ("time", "hook", "run", "server") and "--" in args:
        cut = args.index("--")
        args, argv = args[:cut], args[cut + 1 :]
    opts = vars(parser().parse_args(args or ["list"]))
    action = opts.pop("action")
    origin = opts.pop("origin") or os.environ.get("DAILIES_ORIGIN")
    require(not origin or (origin.isprintable() and len(origin) <= 100), "Use a short source label.")
    person = opts.pop("person")
    require(not person or action in sync.READS, sync.READ_ONLY)
    key = opts.pop("key", None)
    as_json = opts.pop("json", False)
    if action == "archive-review":
        from . import archive_review

        return archive_review.show(as_json=as_json, **opts)
    if action == "repo-distance":
        from . import branch_distance

        return branch_distance.show(branch_distance.compare(**opts), as_json)
    if action == "repo-open":
        from . import open_pulls

        open_pulls.show(open_pulls.discover(**opts), as_json)
        return 0
    if action == "note" and opts["markdown"] and opts["detail"] == "-":
        opts["detail"] = sys.stdin.read(8193)
    if action == "changelog":
        latest, search = opts.pop("latest"), opts.pop("search")
        if not key and not opts["demo"]:
            return changelog.show(as_json, latest=latest, search=search)
        require(not (latest or search), "Use --latest and --search for product releases only.")
    if action == "client-feedback":
        return client_board.feedback(as_json=as_json, origin=origin, **opts)
    if action == "client-priority":
        return client_board.review(as_json=as_json, **opts)
    if action == "client-board":
        return client_board.export(as_json=as_json, **opts)
    if action == "team-keygen":
        from .team_crypto import keygen

        key = keygen(opts["file"])
        print(json.dumps(key) if as_json else key["public_key"])
        return 0
    if action == "kit-review":
        return kits.review(as_json=as_json, **opts)
    if action == "kit-roster":
        return kits.sign_roster(as_json=as_json, **opts)
    if action == "scheme":
        return schemes.show(as_json=as_json, **opts)
    if action == "permissions":
        return permissions.show(as_json=as_json, **opts)
    if action == "environment":
        return environment.show(as_json=as_json, **opts)
    if action == "integrate":
        return integrations.setup(**opts)
    if action == "observe":
        from .observations import receive

        return receive(**opts)
    if action == "init":
        return assistants.setup(as_json=as_json, **opts)
    # Project commands record the author and tool separately. Other writes
    # use the agent or fall back to the user as the event actor.
    actor = None if action in ("milestones", "run") else opts.pop("agent", None) or opts.get("user")
    path = os.environ.get("DAILIES_DB") or "~/.local/share/dailies/dailies.db"
    if action == "sync":
        return sync.command(path, opts, as_json)
    if action == "server":
        return connected.command(path, opts | ({"argv": argv} if argv else {}), as_json)
    sync_background.revive(path)
    if person:
        path = sync.reading(path, person, time.time())
    elif key or action == "list":
        if action == "time" and (code := connected.time_command(path, key, opts, argv)) is not None:
            return code
        if (code := connected.issue_command(path, action, key, opts, as_json)) is not None:
            return code
    if action == "git-hook":
        return git_hook.command(path, opts, as_json)
    if action == "hook-status":
        require(
            Path(path).expanduser().exists(),
            "No local store. Check dailies info and the selected database.",
        )
        with closing(Store(path, read_only=True, existing=True).db) as db:
            db.execute("BEGIN")
            now = time.time()
            hours = opts["hours"]
            rows = []
            unlinked = live_tools.link_counts()
            if live_tools.revision(db) is not None:
                rows = live_tools.recent(db, now, now - hours * 3600, "", "", unlinked=unlinked)
            live_tools.show_status(live_tools.hook_status(rows, hours, unlinked), as_json)
        return 0
    if action == "team-grant":
        from . import team_grants

        name = opts.pop("operation")
        if name == "block-recipient":
            from . import team_blocks

            team_blocks.display(team_blocks.command(path, **opts), as_json)
            return 0
        if name == "inventory":
            from . import team_inventory

            team_inventory.display(team_inventory.inventory(path, **opts), as_json)
            return 0
        operation = team_grants.prepare if name == "prepare" else team_grants.check
        return team_grants.display(operation(path, **opts), as_json)
    if action == "team-plan":
        from . import team_plans

        return team_plans.display(team_plans.command(path, **opts), as_json)
    if action == "team-send":
        from . import team_batches

        require(not (opts["pipe"] and as_json), "Pipe output is encrypted data. Omit --json.")
        result = team_batches.send(
            path,
            opts["grant"],
            opts["signing_key"],
            opts["recipients"],
            opts["folder"],
            opts["issue"],
            opts["replay"],
            plan=opts["plan"],
            pipe=opts["pipe"],
        )
        if opts["pipe"]:
            print(
                f"Queued position {result['position']} · Pipe written · Delivery unknown", file=sys.stderr
            )
        else:
            policy_cli.show(result, as_json)
        return 0
    if action == "team-suspend":
        from . import team_suspension

        return team_suspension.display(team_suspension.command(path, **opts), as_json)
    if action == "team-outbox":
        from . import team_outbox

        return team_outbox.display(team_outbox.command(path, **opts), as_json)
    if action == "team-dependency":
        if opts["operation"] in ("combined", "overview"):
            from . import team_combined, team_overview

            combined = opts["operation"] == "combined"
            module = team_combined if combined else team_overview
            result = module.command(
                path,
                opts["locals"],
                opts["grant"],
                opts["recipient_key"],
                dashboard=opts["dashboard"],
                revision=opts["revision"],
                user=opts["user"],
            )
            if opts["impact"] and "groups" in result:
                from . import dependency_impact

                result["impact"] = dependency_impact.team(result)
            if combined:
                return team_combined.display(result, as_json, summary=opts["summary"])
            return team_overview.display(result, as_json)
        from . import team_matches

        return team_matches.display(team_matches.command(path, **opts), as_json)
    if action == "team-compare":
        from . import team_compare

        team_compare.display(team_compare.command(path, **opts), as_json)
        return 0
    if action == "team-progress":
        from . import team_progress

        return team_progress.display(team_progress.command(path, **opts), as_json)
    if action == "team-receive":
        from . import team_batches

        args = (path, opts["grant"], opts["recipient_key"])
        interval = opts["interval"]
        if opts["until"]:
            from . import team_wait

            result = team_wait.wait(
                *args,
                opts["folder"],
                opts["until"],
                interval=10 if interval is None else interval,
                timeout=120 if opts["timeout"] is None else opts["timeout"],
            )
            return team_wait.display(result, as_json)
        require(opts["timeout"] is None, "--timeout requires --until.")
        require(not (opts["pipe"] and opts["follow"]), "Use --follow only with a folder.")
        if opts["follow"]:
            receipts = team_batches.follow(*args, opts["folder"], 10 if interval is None else interval)
        else:
            require(interval is None, "--interval requires --follow.")
            receipts = (team_batches.command(*args, opts["file"], opts["folder"], pipe=opts["pipe"]),)
        for result in receipts:
            if as_json:
                print(json.dumps(result))
            else:
                hidden = {"recent", "missing_ranges", "rescan_first"}
                policy_cli.show({k: v for k, v in result.items() if k not in hidden}, False)
                if "missing_ranges" in result:
                    from . import team_progress

                    print("Gap ·", team_progress.gap_message(result))
                for item in result.get("recent", []):
                    print(f"  {item['project']} · {item['key']} · {item['done']}/{item['total']} done")
            sys.stdout.flush()
        return 0
    if action == "team-notice-keygen":
        from . import team_notices

        return policy_cli.show(team_notices.generate(**opts), as_json)
    if action == "team-notice":
        from . import team_notices

        return policy_cli.show(team_notices.sign(**opts), as_json)
    if action == "team-retire":
        from . import team_checkpoints

        policy_cli.show(team_checkpoints.retire(path, **opts), as_json)
        return 0
    if action == "team-checkpoint":
        from .team import Folder

        result = Folder(
            opts["team_folder"],
            trust=opts["team_trust"],
            recipient_key=opts["recipient_key"],
            workspace=path,
        ).checkpoint(time.time())
        if as_json:
            print(json.dumps(result))
        else:
            print(
                f"Recorded {len(result['recorded'])} team checkpoints from {result['observed']} publishers."
            )
            for warning in result["warnings"]:
                print(warning)
        return 0
    if action == "vault-import":
        from . import vault_import

        return policy_cli.show(vault_import.convert(opts["snapshot"], opts["destination"]), as_json)
    if action == "vault-create":
        return vault.create(opts["directory"])
    if action == "profile" and (opts["photo"] is not None or opts["gravatar"] or opts["remove_photo"]):
        require(vault.selected(path), "Photos require an enabled protected workspace.")
    if vault.selected(path):
        require(
            action
            not in (
                "report",
                "publish",
                "share",
                "events",
                "hook",
                "subscription",
                "writer",
                "revoke-access",
            )
            and not (action == "milestones" and (opts["operation"] == "export" or opts.get("html")))
            and not (action == "update" and opts["apply"]),
            "This operation is unavailable for protected workspaces.",
        )
    if action == "update":
        from . import updates

        return updates.command(path, opts["apply"], as_json, opts["skills"], opts["skill_path"])
    if action == "mcp":
        return mcp.command(path, opts["project"])
    if action == "settings":
        user = os.environ.get("DAILIES_USER") or getpass.getuser()
        return settings.command(path, user, os.environ.get("DAILIES_AGENT") or user, opts, as_json)
    if action == "web":
        if operation := opts.pop("operation"):
            require(
                sys.platform != "win32",
                "Background web commands require macOS or Linux. Run dailies web and leave its window open.",
            )
            from . import web_service

            return web_service.command(path, operation, as_json, **opts)
        require(not as_json, "Use --json with web start, status or stop.")
        from .web import serve

        return serve(path, **opts)
    if action == "storage":
        from . import space

        return space.show(
            path,
            opts["reserve_mib"],
            as_json,
            record=opts["record_day"] or opts["import_day"],
            imported=opts["import_day"],
            details=opts["breakdown"],
        )
    if action in ("retirement-checkpoint", "grant-checkpoint"):
        require(
            not opts.get("save_blocks") or not vault.selected(path),
            "Export recipient blocks only from a regular publisher.",
        )
        from . import team_checkpoints

        with closing(Store(path, read_only=True, existing=True).db) as db:
            db.execute("BEGIN")
            if action == "grant-checkpoint":
                return policy_cli.show(
                    team_checkpoints.grant_checkpoint(
                        db,
                        save_blocks=opts["save_blocks"],
                        include_outbox=opts["include_outbox"],
                        include_streams=opts["include_streams"],
                    ),
                    as_json,
                )
            return policy_cli.show(team_checkpoints.retirement_checkpoint(db, save=opts["save"]), as_json)
    if action == "withdrawal-checkpoint":
        from . import withdrawals

        with closing(Store(path, read_only=True).db) as db:
            db.execute("BEGIN")
            return policy_cli.show(withdrawals.checkpoint(db, list(withdrawals.receipts(db))), as_json)
    if action == "storage-check":
        from . import readiness

        return readiness.show(
            path, as_json, backup_id=opts["backup_id"], grant_checkpoint=opts["grant_checkpoint"]
        )
    if action == "info":
        return database_info(path, as_json)
    if action in ("backup", "restore") or (action == "policy" and opts["operation"] in ("keygen", "sign")):
        return policy_cli.show(policy_cli.admin(action, path, opts), as_json)
    sample = action in ("config", "demo") or opts.get("demo")
    save_roadmap = action == "milestones" and bool(opts.get("html"))
    query = (
        action
        in {
            "receipt",
            "kit",
            "list",
            "rollup",
            "search",
            "show",
            "prs",
            "users",
            "attention",
            "timeline",
            "today",
            "briefing",
            "activity",
            "delivery",
            "sessions",
            "handoff",
            "events",
            "gate",
            "changelog",
            "sources",
            "now",
        }
        or (action == "project" and not project_registry.writing(opts))
        or (action == "workflow" and not workflow.writing(opts))
        or (action == "views" and not dashboards.writing(opts))
        or (action in ("profile", "inbox") and not inbox.writing(action, opts))
        or (action == "shift" and opts["operation"] == "status")
        or (action == "revoke-access" and opts["confirm"] is None)
        or (action == "writer" and opts["operation"] in ("list", "status", "receipts", "audiences"))
        or (action == "subscription" and opts["operation"] in subscriptions.INSPECT)
        or (action == "sharing" and opts["operation"] in ("status", "history"))
        or (action == "withdraw" and not opts["note"])
        or (
            action == "thread"
            and not any(opts[k] for k in ("new", "reply", "correct", *discussions.ACTIONS))
        )
        or (action == "decision" and not (opts["add"] or opts["redact"]))
        or (action == "attach" and not (opts["add"] or opts["remove"] or opts["pin"] or opts["restore"]))
        or (action == "depends" and not (opts["add"] or opts["remove"] or opts["set_tasks"]))
        or (action == "hierarchy" and not (opts["parent"] or opts["detach"]))
        or (
            action == "repo"
            and not (opts["source"] or opts["github"] or opts["bitbucket_dc"] or opts["bitbucket_cloud"])
        )
        or (action == "preflight" and not opts.get("source"))
        or (
            action == "milestones"
            and opts["operation"] in ("history", "show", "compare", "diff", "export", "watch")
        )
        or (action == "policy" and opts["operation"] == "status")
    )
    require(not person or query, sync.READ_ONLY)
    # An empty installation can still show the onboarding hints. Never create
    # or silently migrate the user's database for an inspection.
    memory = (
        sample
        or path == ":memory:"
        # Linking and posting need an existing project or issue, so a missing store has nothing to write.
        or (
            (query or action in ("project", "post"))
            and not vault.selected(path)
            and not Path(path).expanduser().exists()
        )
    )
    require(
        not (action == "events" and opts["follow"] and memory),
        "Create a plan in a persistent database before using dailies events --follow.",
    )
    require(
        action not in ("sharing", "subscription", "writer", "revoke-access") or not memory,
        "Choose an existing workspace. Check dailies info.",
    )
    current_branch = action in ("link", "start") and opts.pop("current_branch")
    if current_branch:
        require(
            action == "start"
            or (not opts["refs"] and all(opts[k] is None for k in ("id", "label", "category"))),
            "Use --current-branch alone with the issue key.",
        )
        refs = live_tools.branch_refs(os.getcwd(), for_link=True)
        require(
            refs,
            "Use a dedicated branch with a known origin and origin/HEAD, or link a verified URL explicitly.",
        )
        opts["branch_candidates"] = refs
        if action == "link":
            opts.update(refs=[refs[0]], category="branch")
    elif action == "link":
        require(opts["refs"], "Supply a reference or --current-branch.")
    store = Store(
        ":memory:" if memory else path,
        read_only=query and not memory and not save_roadmap,
        existing=(save_roadmap and not memory)
        or current_branch
        or action in ("sharing", "report", "workflow", "subscription", "writer", "revoke-access"),
    )
    store.origin = origin or "CLI"
    if not sample and os.getenv("DAILIES_SESSION") and os.getenv("DAILIES_FEATURE") and action != "run":
        store.binding = (os.environ["DAILIES_FEATURE"], os.environ["DAILIES_SESSION"])
    if action == "repo":
        store.origin += " · " + (
            "GitHub"
            if opts["github"]
            else "Bitbucket Cloud"
            if opts["bitbucket_cloud"]
            else "Bitbucket"
            if opts["bitbucket_dc"]
            else "Repository import"
        )
    if action == "preflight":
        store.origin += " · Preflight"
    with closing(store.db):
        return execute(store, action, key, actor, opts, as_json, argv)


def execute(store, action, key, actor, opts, as_json, argv):
    if action == "project":
        return project_registry.command(store, opts, as_json)
    if action == "post":
        user = os.environ.get("DAILIES_USER") or getpass.getuser()
        path = os.environ.get("DAILIES_DB") or "~/.local/share/dailies/dailies.db"
        return status_updates.command(store, opts["source"], user, as_json, path)
    if action == "sources":
        return sources.command(store, opts, as_json)
    if action == "now":
        viewer = opts["user"] or os.environ.get("DAILIES_USER") or getpass.getuser()
        return live_board.command(store, viewer, opts, as_json)
    if action == "workflow":
        return workflow.command(store, key, actor, opts, as_json)
    if action == "revoke-access":
        return access.command(store, os.environ.get("DAILIES_USER") or getpass.getuser(), as_json, **opts)
    if action == "writer":
        return writers.command(store, os.environ.get("DAILIES_USER") or getpass.getuser(), as_json, **opts)
    if action == "subscription":
        return subscriptions.command(
            store, os.environ.get("DAILIES_USER") or getpass.getuser(), as_json, **opts
        )
    if action == "receipt":
        from .hooks import receipt

        return receipt(store, opts["name"], as_json)
    if action == "kit":
        return kits.command(store, key, opts, as_json)
    if action == "report":
        from . import dashboard_reports

        result = dashboard_reports.export(
            store, opts["user"], opts["view_id"], opts["revision"], opts["output"]
        )
        print(json.dumps(result) if as_json else f"Snapshot {result['capture_id']} · {result['output']}")
        return
    if action == "views":
        require(
            not (opts["share"] and vault.selected(os.environ.get("DAILIES_DB", ""))),
            "Definition sharing disabled for protected workspaces.",
        )
        return dashboards.command(store, opts, as_json)
    if action in ("profile", "inbox"):
        return inbox.command(store, action, opts, as_json)
    if action == "briefing":
        return web_overview.show_briefing(store, opts["project"], opts["days"], as_json)
    if action == "rollup":
        from . import rollup

        store.db.execute("BEGIN")
        if opts["dashboard"]:
            require(not opts["keys"], "Use --dashboard or issue keys separately.")
            viewer = opts["user"] or os.environ.get("DAILIES_USER") or getpass.getuser()
            group = dashboards.remaining(store, viewer, opts["dashboard"], opts["revision"], store.clock())
        else:
            require(
                opts["keys"] and opts["revision"] is None and not opts["user"],
                "Supply issue keys or use --dashboard with optional --user and --revision.",
            )
            group = rollup.watch(store, opts["keys"], store.clock())
        return rollup.display(group, as_json)
    if action == "sharing":
        return sharing.command(
            store, actor, opts["operation"], opts["reference"], as_json, hook=opts["hook"]
        )
    if action == "withdraw":
        from . import hook_scope, withdrawals

        if opts["status"]:
            return hook_scope.show(store, key, opts["status"], as_json)

        return withdrawals.command(store, key, opts["note"], actor, opts["user"], as_json)
    if action == "search":
        store.db.execute("BEGIN")
        return decisions.display(
            decisions.search(store.db, opts["term"], project=opts["project"] or "", page=opts["page"] - 1),
            as_json,
        )
    if action == "attach":
        if opts["add"] or opts["remove"] or opts["pin"] or opts["restore"]:
            require(not opts["output"], "Use --output only with --get.")
        else:
            require(
                not (opts["base"] or opts["resolve"] or opts["reason"] or opts["reserve_mib"] is not None),
                "Choose a file update.",
            )
            store.db.execute("BEGIN")
            require(store.read(key).key, "Unknown issue.")
            if opts["check"] or opts["limits"]:
                require(not opts["output"], "Limits are displayed locally.")
                return artifacts.budget(store, key, opts["check"], as_json)
            if opts["verify"]:
                require(not opts["output"], "Verification is displayed locally.")
                return artifacts.audit(store.db, key, as_json)
            if opts["usage"]:
                require(not opts["output"], "Usage is displayed locally.")
                result = artifacts.usage(artifacts.listing(store.db, key))
                print(
                    json.dumps(result)
                    if as_json
                    else f"{result['revisions']} revisions · {result['logical_bytes']:,} logical bytes · {result['stored_bytes']:,} stored · {result['saved_bytes']:,} saved"
                )
                return
            if opts["compare"]:
                require(not opts["output"], "Comparison is displayed locally.")
                return artifacts.compare(
                    store.db, key, opts["compare"], as_json, metadata_only=bool(store.workspace)
                )
            require(not opts["get"] or not store.workspace, "Cannot export from a protected workspace.")
            return artifacts.read(store.db, key, opts["get"], opts["output"], as_json)
    if action == "thread":
        return discussions.command(store, key, actor, as_json, **opts)
    if action == "decision":
        require(not opts["supersede"] or opts["add"], "--supersede requires --add.")
        if not (opts["add"] or opts["redact"]):
            store.db.execute("BEGIN")
            report = decisions.search(store.db, key=key, uid=opts["show"] or "", page=opts["page"] - 1)
            require(not opts["show"] or report["items"], "Unknown decision on this issue.")
            return decisions.display(report, as_json)
        require(opts["page"] == 1, "Page only applies to reads.")
        if opts["add"] == "-":
            opts["add"] = sys.stdin.readline(2002).rstrip("\r\n")
        result = store.write(key, action, actor, **opts)[0]["payload"]
        result["link"] = decisions.link(key, result["decision"])
        print(json.dumps(result) if as_json else "Decision " + result["action"] + " · " + result["link"])
        return
    if action == "shift":
        return shifts.command(store, key, actor, opts.pop("user"), as_json, **opts)
    if action == "handoff":
        from . import handoff

        store.db.execute("BEGIN")
        draft = handoff.preview(store, key, opts["pin"])
        if opts["remaining"]:
            draft = handoff.remaining(draft)
        if as_json:
            print(json.dumps(draft, ensure_ascii=False))
        else:
            print("Local draft · review names before sharing")
            print(handoff.render(draft))
            print(handoff.comparison(draft))
            print("Pin", draft["pin"])
        return
    if action == "changelog":
        if opts["demo"]:
            sample = demo(store)
            key = key or sample
        return changelog.show(as_json, store.read(key), opts["limit"])
    if action == "run":
        return assistants.launch(store, key, argv=argv, **opts)
    if action == "policy":
        return policy_cli.show(policy_cli.run(store, **opts), as_json)
    if action == "milestones":
        from . import milestone_view
        from .demo import milestone_demo
        from .milestones import Project, load_plan

        project = opts.pop("project")
        if opts.pop("demo", False):
            require(project in (None, "Portal"), "The demo uses project Portal.")
            project = milestone_demo(store)
        require(project, "Choose a project or use --demo.")
        view = Project(store, project)
        operation = opts.pop("operation")
        if operation == "watch":
            return milestone_view.watch(view)
        if operation == "compare":
            comparison = view.run("compare", document=load_plan(opts["source"]), releases=opts["release"])
            milestone_view.comparison(comparison, as_json)
            return 0
        if operation == "draft":
            opts["document"] = load_plan(opts.pop("source"))
            opts["agent"] = opts.get("agent") or ""
        generation = sharing.permit(store) if operation == "export" else None
        milestone = opts.pop("milestone", None)
        releases = opts.pop("release", None)
        delivery_filter = opts.pop("delivery", None)
        issue_page = opts.pop("page", None)
        remaining = opts.pop("remaining", False)
        require(
            issue_page is None or delivery_filter or remaining, "Use --page with --delivery or --remaining."
        )
        require(
            not remaining or (releases and not opts.get("html")),
            "Use --remaining with --release and without --html.",
        )
        require(
            not delivery_filter or (releases and not opts.get("html")),
            "Use --delivery with --release and without --html.",
        )
        if output := opts.pop("html", None):
            from . import roadmap_report

            return policy_cli.show(roadmap_report.export(view, releases or [], output), as_json)
        result = view.run(operation, **opts)
        if releases:
            milestone_view.release_summary(
                result,
                releases,
                as_json,
                delivery_filter=delivery_filter,
                remaining=remaining,
                page=1 if issue_page is None else issue_page,
                titles={k: v.title for k, v in view.scope.features.items()} if delivery_filter else None,
            )
            return 0
        if milestone:
            milestone_view.selected(result, milestone, as_json)
            return 0
        if operation == "export":
            import yaml

            output = (
                json.dumps(result, ensure_ascii=False) + "\n"
                if as_json
                else yaml.safe_dump(result, allow_unicode=True, sort_keys=False)
            )
            sharing.permit(store, generation)
            print(output, end="")
        else:
            milestone_view.snapshot(result, as_json)
        return 0
    if action == "share":
        from .team import publish

        report = publish(store, **opts)
        print(
            json.dumps(report)
            if as_json
            else f"Published {report['issues']} items · revision {report['revision']} · {report['file']}"
        )
        return 0
    if action == "depends":
        from . import dependencies

        return dependencies.command(store, key, actor, opts.pop("user"), as_json, **opts)
    if action == "hierarchy":
        from .hierarchy import command

        return command(store, key, actor, opts.pop("user"), as_json, **opts)
    if action == "preflight":
        from .preflight import command

        return command(store, key, actor, opts.pop("user"), as_json, **opts)
    if action == "repo":
        from .repository_evidence import command

        return command(
            store,
            key,
            actor,
            opts["user"],
            opts["source"],
            as_json,
            github=opts["github"],
            bitbucket_cloud=opts["bitbucket_cloud"],
            bitbucket_dc=opts["bitbucket_dc"],
        )
    if action == "publish":
        from .publishing import publish

        if opts.pop("demo"):
            demo(store)
        return publish(store, key, **opts)
    if action in ("events", "hook"):
        return dispatch(store, argv, **opts)
    if action == "pause" and opts.get("id") is None:
        require(not opts.get("detail"), "Use pause FEATURE or pause FEATURE TASK.")
        action = "suspend"
    if action == "demo":
        key = demo(store)
        display.watch(
            store,
            keys=[],
            initial=None if opts["attention"] else key,
            project=None,
            active=False,
            user=None,
            **opts,
        )
        if sys.stdout.isatty() and not opts["once"]:
            print('Demo closed. Start your own feature with dailies plan APP-42 "Invite a user"')
        return
    if action == "config":
        profiles = policy.profiles(opts["config"])
        if opts["team"]:
            require(opts["team"] in profiles, "Unknown team.")
            profiles = {opts["team"]: profiles[opts["team"]]}
        if as_json:
            print(json.dumps(profiles))
        else:
            for name, team in profiles.items():
                print(
                    name,
                    " · revision",
                    team["revision"],
                    " · ",
                    team["digest"][:12],
                    " · ",
                    " → ".join(team["stages"]),
                )
        return
    if action == "plan":
        path, team = opts.pop("config"), opts.pop("team")
        if path or team:
            opts["profile"] = policy.select(path, team)
        chosen = project_registry.current(store.db, flag=opts["project"])
        opts["project"] = chosen["project"]
    if action == "gate":
        f = store.read(key)
        require(f.key, "Unknown feature.")
        result = policy.evaluate(f.profile, f.prs.values(), store.clock())
        require(result, "No review policy on this feature.")
        display.print_gate(result, as_json)
        return 0 if result["passed"] else 1
    if action == "defaults":
        names, rollout = store.stage_defaults(**opts)
        source = f"Team policy · rollout {rollout} · " if rollout else ""
        print(json.dumps(names) if as_json else source + (" → ".join(names) or "No default stages"))
        return
    if action in ("list", "prs", "users", "attention"):
        cache = {}
        revisions = {}
        store.refresh(cache, projects=opts["project"], keys=opts.get("keys", []), revisions=revisions)
        for key in opts.get("keys", []):
            require(key in cache, "Unknown feature in this selection: " + key)
        now = store.clock()
        projects = display.choose(
            cache, opts.get("active", False), now, opts.get("user"), revisions=revisions
        )
        if opts.get("status"):
            from .reports import status_selection

            statuses = status_selection(opts["status"])
            projects = [row for row in projects if row["status"] in statuses]
        if action == "list" and opts["delivery"]:
            from .reports import delivery_bucket

            projects = [row for row in projects if delivery_bucket(row) == opts["delivery"]]
        if opts.get("sort"):
            projects.sort(key=lambda row: roadmap.order(row.get("roadmap", {}), opts["sort"], row["key"]))
        if action == "attention":
            return display.print_attention(
                projects,
                as_json,
                now=now,
                mine=(os.environ.get("DAILIES_USER") or getpass.getuser()) if opts["mine"] else None,
            )
        if action in ("prs", "users"):
            return display.directory(action, projects, as_json, opts.get("open", False), now=now)
        if as_json:
            print(json.dumps(projects))
        else:
            display.show_list(projects, now=now)
            if sys.stdout.isatty() and not projects and not any(opts.values()):
                print('Start here · dailies plan APP-42 "Invite a user"')
                print("Connect a coding assistant · dailies init    What’s new · dailies changelog")
                print("For a guided example, run dailies --help. Check your database with dailies info.")
        return
    if action == "watch":
        display.watch(store, **opts)
        return
    if action in ("show", "timeline", "today", "activity", "delivery", "sessions"):
        if action == "show":
            # A concurrent approval must not mix new assignments with old task states.
            store.db.execute("BEGIN")
        f = store.read(key)
        require(f.key, f"Unknown feature {key}. Run dailies list or check the database with dailies info.")
        now = store.clock()
        if action == "show":
            viewer = os.environ.get("DAILIES_USER") or getpass.getuser()
            data = issue_report.detail(store, f, viewer, now)
        else:
            hist = store.history(f) if action == "activity" else {}
            data = display.snapshot(f, action, now, hist, opts.get("date"))
        if action == "activity" and live_tools.revision(store.db) is not None:
            data["live"] = live_tools.recent(store.db, now, now - 3600, "", "", key=f.key)
        if action == "show" and as_json:
            store.identify(data)
        if action == "timeline" and opts.get("user"):
            data["events"] = [e for e in data["events"] if e.get("user") == opts["user"]]
        if as_json:
            print(json.dumps(data, ensure_ascii=False))
        else:
            display.output(data, action)
            if action == "show" and sys.stdout.isatty() and not f.tasks and not f.delivery.finished:
                print(f'Next · dailies add {shlex.quote(key)} "First task"')
        return
    if action == "time":
        return timed(store, key, actor, opts, argv)
    changes = store.write(key, action, actor, **opts)
    saved = project_registry.saved_to(store.db, key)
    if action == "plan" and (saved or chosen["source"] == "env"):
        saved = dict(
            saved or dict(project=chosen["project"], conflicts=[]), project_source=chosen["source"]
        )
    if action == "link" and not changes:
        return policy_cli.show({"result": "already linked", "key": key}, as_json)
    if action == "attach" and not as_json:
        change = changes[0]["payload"]
        print("Local attachment", change["action"], change["attachment"])
        if saved:
            print(project_registry.explain(saved))
        return
    if action == "note" or (action == "result" and opts["partial"]):
        event = changes[0]
        receipt = {
            name: event[name]
            for name in ("note", "at", "kind", "id", "check_in", "markdown")
            if name in event
        }
        label = "Note saved"
        if action == "result":
            receipt["partial_outcome"] = opts["outcome"]
            label = "Partial check saved · Task unchanged"
        print(json.dumps(receipt | (saved or {})) if as_json else label + " · " + receipt["note"])
        if saved and not as_json:
            print(project_registry.explain(saved))
        return
    if as_json:
        print(
            json.dumps(
                (changes[0] if action == "plan" else changes[-1]) | (saved or {}), ensure_ascii=False
            )
        )
    else:
        for e in changes:
            if action == "add" and sys.stdout.isatty():
                label = "Task" if e is changes[-1] else "Group"
                print(f"{label} #{e['id']}  {e['name']}")
            else:
                print(display.event_text(e))
        if saved:
            print(project_registry.explain(saved))
        if sys.stdout.isatty():
            feature = shlex.quote(key)
            if action == "plan":
                print(f'Next · dailies add {feature} "First task"')
            elif action == "add":
                if store.read(key).paused:
                    print(f"Next · dailies resume {feature} && dailies start {feature} {changes[-1]['id']}")
                else:
                    print(f"Next · dailies start {feature} {changes[-1]['id']}")
            elif action == "start":
                print(f"Next · dailies watch {feature}")
            elif action in ("done", "result"):
                print(f"Next · dailies today {feature}")


def entrypoint():
    try:
        sys.exit(main(sys.argv[1:]))
    except (Error, policy.ConfigError, sqlite3.Error, vault.driver().Error, OSError) as e:
        sys.exit(f"dailies: {e}")
    except KeyboardInterrupt:
        sys.exit(130)
