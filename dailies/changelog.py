"""Offline release notes and a short, human-readable issue history."""

import json
import re
import sys
import textwrap
from datetime import datetime
from itertools import islice

from . import display, welcome, withdrawals
from .dashboard import ESC, cell, ink, row
from .tracker import require, web_url

RELEASES = [
    dict(
        version="0.9.0",
        date="2027-01-01",
        status="Released",
        title="The Split look",
        issues={
            "Same look everywhere": 694,
            "Team server answers and names": 694,
            "Names and full titles": 694,
            "Upgrading from 0.7.1": 694,
            "Upgrade a team server": 694,
            "Today's lanes": 694,
            "Team server Now": 695,
            "Connect from your clone": 699,
        },
        fixes={"Names and full titles": [701]},
        changes=[
            (
                "Same look everywhere",
                "Every page of Dailies now matches Now, including dialogs, errors, printed pages, exported reports and the team server. The old fonts, stripes and arcs are gone.",
                "dailies web --help",
            ),
            (
                "Team server answers and names",
                "On a team server you can answer a question from the issue page, and people are shown by the name in their account.",
                "dailies-server --help",
            ),
            (
                "Names and full titles",
                "On a team server, a waiting lane names the person it waits for instead of showing their email address. Stuck and question rows under today's lanes show their whole title.",
                "dailies-server --help",
            ),
            (
                "Upgrading from 0.7.1",
                "Version 0.8.0 was never published, so 0.9.0 includes everything in it: read the 0.8.0 notes as part of this release. Your data needs no change. After upgrading, run dailies update --skills so your assistants read the current instructions. If you use the OpenCode plugin, also run dailies integrate opencode --user --install.",
                "dailies update --skills",
            ),
            (
                "Upgrade a team server",
                "If you run a team server, make a backup, stop it, install the new version or rebuild the Docker image, and start it again. Settings and stored data stay as they are.",
                "dailies-server --settings settings.toml backup make",
            ),
            (
                "Today's lanes",
                "Now and each project lead with what needs you, then show every person and assistant in a lane of their own, with silence, waiting and worked-out ends drawn apart from work. With more than ten issues, the quiet and done ones fold into one row.",
                "dailies web --help",
            ),
            (
                "Team server Now",
                "On a team server, Now covers every project you can read, members and managers answer questions from the page, each project has its own page and a connected computer's show command prints answers.",
                "dailies-server --help",
            ),
            (
                "Connect from your clone",
                "dailies server connect now stops, and saves nothing, in a folder without a usable origin remote, because a new issue or commit from there would stay on your computer. Run it inside a clone of the project, or add --no-repository and name the project when you start an issue. Replacing the key of a connection you already have works from any folder.",
                "dailies server connect https://dailies.example.com --project Portal",
            ),
        ],
    ),
    dict(
        version="0.8.0",
        date="2026-12-31",
        status="Released",
        title="Your work in pictures, and help upgrading older data",
        issues={
            "Upgrade older data": 654,
            "Older work on the Now page": 654,
            "No more flicker": 659,
            "See your work at a glance": 684,
            "Press a picture to see what is behind it": 686,
        },
        fixes={"Press a picture to see what is behind it": [684]},
        changes=[
            (
                "Upgrade older data",
                "When your data was last saved by Dailies 0.2 or 0.3, every page and command now says that nothing is lost and gives the backup and upgrade commands, instead of saying that the database cannot be read.",
                "dailies backup --help",
            ),
            (
                "Older work on the Now page",
                "When Projects, People or Issues cannot be shown but Dailies is running, the header now says that updates are paused instead of Not connected.",
                "dailies web",
            ),
            (
                "No more flicker",
                "Linked tracker references and reported uncovered lines now stay open while an issue refreshes. On Now, the header arcs rise once for each tab, even when the server is slow to answer.",
                "dailies web",
            ),
            (
                "See your work at a glance",
                "Now draws your work: questions you can answer on the spot, a ring for each project, what is happening, who is on what and what got finished. Full still writes out every detail.",
                "dailies web",
            ),
            (
                "Press a picture to see what is behind it",
                "Projects, people, milestones and issues are drawn as pictures too. Press a person, a bar or a stage of your pull requests to open the page behind it. Full still writes out every detail.",
                "dailies web",
            ),
        ],
    ),
    dict(
        version="0.7.1",
        date="2026-12-24",
        status="Released",
        title="The changes in 0.7.0, ready to install",
        issues={},
        changes=[],
    ),
    dict(
        version="0.7.0",
        date="2026-12-24",
        status="Released",
        title="See your team's work, on Windows too",
        issues={
            "Done, now and next": 602,
            "Progress arcs on Now": 602,
            "New tasks count in milestones": 613,
            "Approve while work continues": 614,
            "Background sync": 616,
            "Team sync": 616,
            "Client view on a shared server": 618,
            "Client sign-in": 620,
            "Server projects": 620,
            "Encrypted server backups": 620,
            "Server names": 620,
            "Server projects on your computer": 620,
            "Server sign-in and web pages": 620,
            "Server access": 620,
            "Backups sealed with AES-256": 621,
            "Post-quantum connections": 621,
            "Post-quantum passkeys": 621,
            "Post-quantum server certificate": 621,
            "Issues and tasks through MCP": 623,
            "Assistants through MCP": 623,
            "One look": 640,
            "Tool switcher": 640,
            "Simpler pages": 644,
            "Answer a request": 653,
            "Older work on the Now page": 654,
            "One card per session": 656,
            "No more flicker": 659,
            "Windows": 676,
        },
        fixes={"Background sync": [651]},
        changes=[
            (
                "Done, now and next",
                "Open Now in the web view to see what was finished since yesterday evening, what is happening now and what comes next, across all projects or for one. Requests that wait for you come first. Choose a shorter or longer period, and show a little or a lot of detail. The page says when a source is old or missing.",
                "dailies now",
            ),
            (
                "Progress arcs on Now",
                "A set of arcs on Now fills as milestone tasks get done. With a lot going on, Now shows eight cards, requests first, and opens the rest as one-line rows.",
                "dailies web",
            ),
            (
                "New tasks count in milestones",
                "A milestone's percentage now includes tasks added to its issues after you approved the plan, and shows how many were added. 80% done means 80% of the work known today, so the figure can go down when work grows. Plans you approved earlier follow the same rule.",
                "dailies milestones show PROJECT",
            ),
            (
                "Approve while work continues",
                "Assistants can keep working while you review a milestone draft. Notes and progress no longer make it stale, and tasks added meanwhile are listed with where they will count. Approval is refused only when a task in the draft was dropped, split or renamed, or another plan replaced it, and the message says which.",
                "dailies milestones diff PROJECT",
            ),
            (
                "Background sync",
                "Team sync now keeps going after you close the terminal. After you restart the computer, it starts again with your next Dailies command. The sync status shows whether it is running and when it last worked.",
                "dailies sync start",
            ),
            (
                "Team sync",
                "See what teammates are doing without a server. Choose which projects to share, and Dailies sends them to a folder you already share, such as one in OneDrive or Google Drive. You each keep your own database, and other projects stay on your computer. This early version runs from the command line and is not yet tested on a real folder service.",
                "dailies sync run",
            ),
            (
                "Client view on a shared server",
                "Give clients a page in plain words with live progress. A manager chooses the milestones and issues, writes the wording and sees the exact page before sharing it. Issue keys, tasks, notes, people and code stay hidden.",
                "dailies-server person add client@example.com --project Portal --role client",
            ),
            (
                "Client sign-in",
                "Clients sign in to a shared server like everyone else and reach only what a manager shared with them. Every change to what they see is recorded. An owner can turn all client views off.",
                "dailies-server person add client@example.com --project Portal --role client",
            ),
            (
                "Server projects",
                "Copy a project from your own Dailies into a shared server with its history and permanent IDs. Each project has its own file there, and every read and change checks the person, their role and their key first. A project uses the server or folder sync, never both. The server still runs only in a terminal.",
                "dailies-server project import PROJECT --from FILE",
            ),
            (
                "Encrypted server backups",
                "Save encrypted backups of a shared server to another disk or any storage that speaks S3. Each one is fetched again and opened, so you know that it can be restored.",
                "dailies-server backup make",
            ),
            (
                "Server names",
                "Run every dailies-server command inside Docker, also when the container's account has no name. Changes made with an assistant key now always show whose key it is, and a key's name can no longer hold an email address.",
                "docker compose exec dailies dailies-server person list",
            ),
            (
                "Server projects on your computer",
                "Connect a project to a shared server and keep your usual commands, Git hook and assistant tools. Changes made without a connection wait on your computer and are sent once, in order. A key reaches only its chosen projects and stops working on the next request after it is canceled.",
                "dailies server connect URL --project NAME",
            ),
            (
                "Server sign-in and web pages",
                "Run a shared server with one settings file. People open an invite, sign in with Google or GitHub and see only their projects, and owners confirm with a passkey. It listens only on its own computer until you choose otherwise.",
                "dailies-server settings new FILE",
            ),
            (
                "Server access",
                "Decide who may open which project before your team shares a server. Add people as managers, members or clients, give assistants keys that expire, and read a log of every change and refusal. This first part runs only in a terminal: there is no sign-in or network connection yet.",
                "dailies-server init --email YOU@EXAMPLE.COM",
            ),
            (
                "Backups sealed with AES-256",
                "Backups are encrypted before they leave the server, with a key that only you keep. A damaged or changed backup is refused.",
                "dailies-server backup check",
            ),
            (
                "Post-quantum connections",
                "The shared server accepts only TLS 1.3 with a post-quantum key exchange unless you choose otherwise, and shows what it really accepts.",
                "dailies-server tls",
            ),
            (
                "Post-quantum passkeys",
                "A shared server asks for a post-quantum passkey first, and accepts an ordinary one from devices that cannot make it. You can also require the new kind.",
                "dailies-server serve",
            ),
            (
                "Post-quantum server certificate",
                "A shared server can hold a second certificate with a post-quantum signature, for connected computers that trust it. Browsers keep the ordinary one.",
                "dailies-server tls",
            ),
            (
                "Issues and tasks through MCP",
                "Ask a connected assistant to create an issue, add tasks, or start, finish, block or reopen a task. An unclear name or a misspelled project changes nothing, and a repeated request counts once.",
                "dailies mcp",
            ),
            (
                "Assistants through MCP",
                "Ask a connected assistant what is in progress or waiting, add a note, or change your view settings in plain words. It uses the same facts and checks as the command line. An unclear issue name changes nothing, a repeated update counts once, and you can limit an assistant to one project.",
                "dailies mcp",
            ),
            (
                "One look",
                "Every page of the web view now shares one warm, 1970s-inspired look in light and dark, with the navigation and words of the Now page, and the web view opens on Now. Portfolio is called Projects. Type a question in the dark bar and copy it for your assistant. Existing links and commands keep working.",
                "dailies web",
            ),
            (
                "Tool switcher",
                "Link Sightline or Flightdeck to move between your tools from the top corner. Nothing appears until you link one.",
                "dailies settings sightline-link ~/Documents/sightline.html",
            ),
            (
                "Simpler pages",
                "The web view has four menu items: Now, Projects, People and More. Find is on every page and the side list is gone. Projects, issues and people are grouped by status with what needs you first, and long lists shorten to one line per row. An issue has the same status on every page. Choose Simple or Full on a project or an issue. Old links keep working.",
                "dailies web",
            ),
            (
                "Answer a request",
                "Choose Answer on anything that needs you, on Now or on the issue. Your answer is saved on the issue and the wait ends. The assistant finds it when it returns, and you can copy a message that gets it going now. A person who asked sees the answer in their Inbox. This works without the edit option. Moving by keyboard no longer hides the selected item behind the bar at the bottom.",
                'dailies answer APP-42 1 "Use the shared test inbox"',
            ),
            (
                "Older work on the Now page",
                "Now, Projects and People open issues last saved by an older version. Before, one such issue with an open workflow step could stop the whole page. If a page fails for another reason, it now says that Dailies is running and names the place that failed, instead of saying that Dailies cannot be reached.",
                "dailies web",
            ),
            (
                "One card per session",
                "An assistant session that links its branch to an issue leaves Work not linked to an issue right away. Before, the Now page could show it in both places for up to 10 minutes.",
                "dailies now",
            ),
            (
                "No more flicker",
                "Moving between pages no longer flashes an empty page, a different font or the wrong theme. The page before stays on screen until the next one is ready. A refresh redraws only what changed, so nothing blinks under your pointer and an open list stays open.",
                "dailies web",
            ),
            (
                "Windows",
                "Dailies runs on Windows for everyday tracking. Assistants and scripts can read what every command prints, where a title such as 東京 or a check mark could stop it before. The inbox opens, notes can be withdrawn, timed commands can start tools such as npm and an updated assistant skill stays up to date. On Windows, dailies web keeps its window open.",
                "dailies web",
            ),
        ],
    ),
    dict(
        version="0.6.0",
        date="2026-12-23",
        status="Released",
        title="Work that reports itself",
        issues={
            "Project repositories": 589,
            "Current project": 590,
            "New issues go to the right project": 591,
            "Shared updates": 609,
            "Automatic commits": 610,
            "Assistant commands": 611,
            "Assistant checks of Jira and GitHub": 612,
            "Jira and GitHub status": 612,
            "Sidebar priority from anywhere": 622,
            "Settings from anywhere": 622,
        },
        fixes={"Shared updates": [589]},
        changes=[
            (
                "Project repositories",
                "List your projects and link each one to its repositories. SSH and HTTPS clones of one repository count once. Projects and new issues also get permanent IDs in JSON output.",
                "dailies project repo PROJECT --add",
            ),
            (
                "Current project",
                "Inside any clone or worktree of a linked repository, Dailies names its project and says how it knows. If DAILIES_PROJECT names another project, it points out the difference.",
                "dailies project current",
            ),
            (
                "New issues go to the right project",
                "An issue you or an assistant creates inside a linked repository goes to that project instead of Personal, without --project. Saved updates name the project they went to.",
                "dailies plan KEY TITLE",
            ),
            (
                "Shared updates",
                "Send updates from any person, assistant or tool in one JSON format. Sending the same update twice changes nothing.",
                "dailies post --from update.json",
            ),
            (
                "Automatic commits",
                "Install one Git hook and every commit reaches its issue, with or without an assistant running. Commits that match no single issue are listed instead of guessed.",
                "dailies git-hook --install",
            ),
            (
                "Assistant commands",
                "Commits, pull requests, tests and builds that an assistant runs as part of a longer command now show under their own name instead of Shell. Anything unclear stays Shell.",
                "dailies activity KEY",
            ),
            (
                "Assistant checks of Jira and GitHub",
                "Ask an assistant to check the linked Jira and GitHub items, or add one sentence to your project instructions to have it check at the start of every session. It uses the access you already gave it, reports what moved, who moved it and when, and says when a service could not be checked.",
                "dailies sources --json",
            ),
            (
                "Jira and GitHub status",
                "See what a linked Jira or GitHub item last said, who changed it and when it was last checked. An old status or a failed check is marked, so it never looks current. An assistant or script sends the updates with your own access, and Dailies stores no login.",
                "dailies sources PROJECT",
            ),
            (
                "Sidebar priority from anywhere",
                "Pin or lower an issue in your sidebar from the command line or the local API, with undo and a history of who changed it. Priorities you already chose are kept.",
                "dailies settings",
            ),
            (
                "Settings from anywhere",
                "Set the appearance and the order of the issue list from the screen, the command line or a local API, with the same checks and one shared history. Open pages follow the change, and every browser you use with the workspace shows the same choice. You can preview and undo a change.",
                "dailies settings",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev96",
        date="2026-12-18",
        status="Preview",
        title="Read running work and branch labels more easily",
        issues={"Status icons": 573},
        changes=[
            (
                "Status icons",
                "The selected issue’s Running label and the source and target labels in Repositories now stand out more clearly against their backgrounds.",
                "dailies web --demo",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev95",
        date="2026-12-18",
        status="Preview",
        title="Check the exact publisher list before reading a guide",
        issues={"Kit roster": 571},
        changes=[
            (
                "Kit roster",
                "Two signed lists can share a revision. Confirm the roster fingerprint with your team and pass it to kit-review with --expect-roster before opening a guide or checklist.",
                "dailies kit-review --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev94",
        date="2026-12-18",
        status="Preview",
        title="See why assistant calls have no issue",
        issues={"Assistant hooks": 569},
        changes=[
            (
                "Assistant hooks",
                "The Assistant hooks panel and CLI separate common branch names from other unmatched calls. Check whether to start an issue session or link a dedicated checkout.",
                "dailies hook-status",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev93",
        date="2026-12-18",
        status="Preview",
        title="Review milestones without changing the database",
        issues={"Milestone checks": 567},
        changes=[
            (
                "Milestone checks",
                "Compare drafts, export YAML or watch a project without changing the database journal mode or upgrading its schema.",
                "dailies milestones diff --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev92",
        date="2026-12-18",
        status="Preview",
        title="Check support before creating keys",
        issues={"Protected setup": 565},
        changes=[
            (
                "Protected setup",
                "On Windows, Dailies explains the platform requirements before creating a private key or vault. Ordinary local tracking stays available.",
                "dailies vault-create --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev91",
        date="2026-12-18",
        status="Preview",
        title="Catch up when another receiver delivers",
        issues={"Handoff waits": 561},
        changes=[
            (
                "Handoff waits",
                "A waiting receiver now notices new batches, gaps and conflicts in the same vault even when its own folders stay unchanged.",
                "dailies team-receive --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev90",
        date="2026-12-18",
        status="Preview",
        title="Find out why calls have no issue",
        issues={"Missing links": 553},
        changes=[
            (
                "Missing links",
                "Open Assistant hooks in Agents to see which calls have no branch or PR, no matching issue or multiple matches.",
                "dailies hook-status --hours 4",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev89",
        date="2026-12-18",
        status="Preview",
        title="Recognize tests and builds from Codex",
        issues={"Codex activity": 551},
        changes=[
            (
                "Codex activity",
                "See direct test and build commands from Codex exec_command under their activity labels. Direct Dailies commands stay out of the feed.",
                "dailies integrate codex --user --check",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev88",
        date="2026-12-18",
        status="Preview",
        title="Link a related issue from a task",
        issues={"Issue links": 549},
        changes=[
            (
                "Issue links",
                "Choose Issue when attaching a GitHub ticket by number. Open the ticket from the task without adding a pull request or changing delivery status.",
                "dailies link APP-42 'org/repo#123' --kind issue --task 1",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev87",
        date="2026-12-18",
        status="Preview",
        title="Hear each task status once",
        issues={"Status icons": 546},
        fixes={"Status icons": [547]},
        changes=[
            (
                "Status icons",
                "Read the selected tab count in both themes. Screen readers can skip decorative icons beside task, step and gate results.",
                "dailies web --demo",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev86",
        date="2026-12-18",
        status="Preview",
        title="Identify incompatible SQLite builds before conversion",
        issues={"Offline inspection": 542},
        changes=[
            (
                "Offline inspection",
                "See when SQLite cannot check the hierarchy index safely. Keep the backup unchanged and retry with a compatible Python build.",
                "dailies storage-check --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev85",
        date="2026-12-18",
        status="Preview",
        title="Capture recovery checks with your backup",
        issues={"Backup checkpoints": 540},
        changes=[
            (
                "Backup checkpoints",
                "Save stream, retirement and withdrawal checkpoints in one backup command. Keep the results separately to verify a restore.",
                "dailies backup --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev84",
        date="2026-12-18",
        status="Preview",
        title="Review and revoke local reads and writes together",
        issues={"Revoke local access": 536},
        changes=[
            (
                "Revoke local access",
                "Review selected subscriptions and writers in one audience. Confirm once to stop them together. Changed grants require a fresh review.",
                "dailies revoke-access --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev83",
        date="2026-12-18",
        status="Preview",
        title="Keep local writers separate by audience",
        issues={"Writer audiences": 196},
        changes=[
            (
                "Writer audiences",
                "Two trusted tools can share a writer name while keeping grants, retries and receipts separate. Use the same audience on every command.",
                "dailies writer audiences --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev82",
        date="2026-12-17",
        status="Preview",
        title="Verify Windows directory identities during local review",
        issues={"Quarantine recovery": 195},
        changes=[
            (
                "Quarantine recovery",
                "The offline Windows drill now holds directory handles through consent and checks cleanup after cancellation. Team receipt and export stay disabled.",
                "dailies attach --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev81",
        date="2026-12-17",
        status="Preview",
        title="Hold selected folders during local review",
        issues={"Quarantine recovery": 195},
        changes=[
            (
                "Quarantine recovery",
                "The offline drill keeps directory handles open on macOS and Linux. Windows checks metadata only. Team receipt and export remain disabled.",
                "dailies attach --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev80",
        date="2026-12-17",
        status="Preview",
        title="Recheck the folders around a selected file",
        issues={"Quarantine recovery": 195},
        changes=[
            (
                "Quarantine recovery",
                "The offline review drill stops if a parent folder changes during approval. Team file receipt and export stay disabled.",
                "dailies attach --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev79",
        date="2026-12-17",
        status="Preview",
        title="See which assistant calls reached Dailies",
        issues={"Assistant hooks": 529},
        changes=[
            (
                "Assistant hooks",
                "Expand Assistant hooks in Agents to compare observed calls, endings and issue links across all projects.",
                "dailies hook-status",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev78",
        date="2026-12-17",
        status="Preview",
        title="Check the selected file during review",
        issues={"Quarantine recovery": 195},
        changes=[
            (
                "Quarantine recovery",
                "The offline drill refuses an edited or replaced destination. Team file receipt and export stay disabled.",
                "dailies attach --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev77",
        date="2026-12-17",
        status="Preview",
        title="Compare local revisions in a separate process",
        issues={"File history": 195},
        changes=[
            (
                "File history",
                "Small text comparisons now run in a separate process. Protected files and unavailable previews show metadata only.",
                "dailies attach --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev76",
        date="2026-12-17",
        status="Preview",
        title="Check a file decision before export",
        issues={"Quarantine recovery": 195},
        changes=[
            (
                "Quarantine recovery",
                "The offline drill checks local approval for one revision and destination. A changed choice or reused approval stops the check. Team file export stays disabled.",
                "dailies attach --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev75",
        date="2026-12-17",
        status="Preview",
        title="Find missing file revisions after a restore",
        issues={"Quarantine recovery": 195},
        changes=[
            (
                "Quarantine recovery",
                "The offline drill identifies missing revisions and checks one file’s size without exposing its contents. Team file receipt stays disabled.",
                "dailies attach --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev74",
        date="2026-12-17",
        status="Preview",
        title="Keep milestone drafts through routine updates",
        issues={"Milestone review": 515},
        changes=[
            (
                "Milestone review",
                "Routine note check-ins stay on the timeline without invalidating a milestone proposal. New context, task changes and newer drafts still require review.",
                "dailies milestones diff Portal --json",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev73",
        date="2026-12-17",
        status="Preview",
        title="See when a Copilot command fails",
        issues={"Copilot shell activity": 512},
        changes=[
            (
                "Copilot shell activity",
                "A completed Copilot tool call can contain a failed shell command. Dailies now recognizes the command’s exit status without saving the output.",
                "dailies activity APP-42 --json",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev72",
        date="2026-12-17",
        status="Preview",
        title="Start work with the right issue",
        issues={"Branch at task start": 510},
        changes=[
            (
                "Branch at task start",
                "Start a task and link its dedicated Git branch in one command. If another issue owns the branch, the timer stays off.",
                "dailies start --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev71",
        date="2026-12-17",
        status="Preview",
        title="Know when the next shift can start",
        issues={"Handoff wait": 508},
        changes=[
            (
                "Handoff wait",
                "Wait for an exact publisher position across synced folders. A gap, late match or conflicting update keeps automation from proceeding.",
                "dailies team-receive --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev70",
        date="2026-12-17",
        status="Preview",
        title="Keep a dispute visible after recovery",
        issues={"Receiver recovery": 506},
        changes=[
            (
                "Receiver recovery",
                "Check sent and received progress together before restoring. Detect a backup from before a missing batch, a disputed update or a newer plan.",
                "dailies grant-checkpoint --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev69",
        date="2026-12-17",
        status="Preview",
        title="Catch missing sends before restoring",
        issues={"Publisher queue": 504},
        changes=[
            (
                "Publisher queue",
                "Include the encrypted outbox in your recovery checkpoint. Detect a backup with missing or changed batches even when permissions stayed the same.",
                "dailies grant-checkpoint --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev68",
        date="2026-12-17",
        status="Preview",
        title="Recover work after a device loss",
        issues={"Publisher recovery": 502},
        changes=[
            (
                "Publisher recovery",
                "Recover an older publisher backup with missing key blocks and suspended grants. Verify the latest independent checkpoint and keep sharing paused while you check the queue.",
                "dailies restore --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev67",
        date="2026-12-17",
        status="Preview",
        title="Stop sending to a lost device",
        issues={"Recipient block": 500},
        changes=[
            (
                "Recipient block",
                "Block a verified recipient key on each local publisher, even with the folder offline. Existing shared copies remain accessible to anyone who still has the key.",
                "dailies team-grant block-recipient --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev66",
        date="2026-12-17",
        status="Preview",
        title="See what’s left across milestones",
        issues={"Remaining tasks": 498},
        changes=[
            (
                "Remaining tasks",
                "Select milestones in Portfolio and open the remaining count to see each unfinished task and its issue. The CLI lists the same tasks in plan order.",
                "dailies milestones show --demo --release profile --remaining",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev65",
        date="2026-12-17",
        status="Preview",
        title="Keep old backups from restoring access",
        issues={"Quarantine recovery": 195},
        changes=[
            (
                "Quarantine recovery",
                "The offline drill rejects a revoked sender after an older database is restored. It requires a separate current recovery record. Team file receipt stays disabled.",
                "dailies attach --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev64",
        date="2026-12-17",
        status="Preview",
        title="Check who can send a file",
        issues={"Sender permissions": 195},
        changes=[
            (
                "Sender permissions",
                "The offline rehearsal checks signed permissions and rejects delayed files after a sender loses access. Team file receipt remains disabled.",
                "dailies attach --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev63",
        date="2026-12-17",
        status="Preview",
        title="Test file isolation before team use",
        issues={"File quarantine": 195},
        changes=[
            (
                "File quarantine",
                "Native tests now stage synthetic revisions in a separate encrypted holding area and verify recovery after interruption. Team file receipt stays disabled.",
                "dailies attach --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev62",
        date="2026-12-17",
        status="Preview",
        title="Stop a grant before the first update",
        issues={"Prepared grants": 493},
        changes=[
            (
                "Prepared grants",
                "If a device goes missing before delivery, review and suspend its prepared grant on the offline publisher.",
                "dailies team-suspend --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev61",
        date="2026-12-17",
        status="Preview",
        title="Review hook trust after setup",
        issues={"Hook setup": 491},
        changes=[
            (
                "Hook setup",
                "Setup now distinguishes configured files from runtime trust. Open /hooks in Codex CLI to review the Dailies commands.",
                "dailies integrate --user --check",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev60",
        date="2026-12-17",
        status="Preview",
        title="Find streams affected by a lost device",
        issues={"Grant inventory": 486, "Delivery filters": 488},
        changes=[
            (
                "Delivery filters",
                "Reopen the status filter immediately after closing it. Cancel discards edits and Apply keeps your delivery selection.",
                "dailies web --help",
            ),
            (
                "Grant inventory",
                "Compare current local grants with the publisher’s records. See which streams match a recipient and where evidence is missing before deciding what to suspend.",
                "dailies team-grant inventory --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev59",
        date="2026-12-17",
        status="Preview",
        title="Find missing updates after reconnecting",
        issues={"Sync gaps": 482},
        changes=[
            (
                "Sync gaps",
                "Review missing batch ranges together. When files were skipped or deferred, finish downloading and rescan before asking for a replay.",
                "dailies team-receive --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev58",
        date="2026-12-17",
        status="Preview",
        title="See which issues still need delivery evidence",
        issues={"Release issues": 478},
        changes=[
            (
                "Release issues",
                "Select milestones in Portfolio and choose No stages, Pending or Delivered. Open an issue to inspect its delivery evidence.",
                "dailies milestones show --demo --release profile --delivery unknown",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev57",
        date="2026-12-17",
        status="Preview",
        title="Find finished work with no delivery record",
        issues={"Delivery filters": 476},
        changes=[
            (
                "Delivery filters",
                "In Issues, open More and choose No stages under Delivery. Combine it with Tasks done to see where shipment is still unknown.",
                "dailies list --delivery unknown --status tasks-done",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev56",
        date="2026-12-17",
        status="Preview",
        title="Check for missing updates before a handoff",
        issues={"Publisher history": 472},
        changes=[
            (
                "Publisher history",
                "Use the sender’s comparison code to verify the batch position and history before reading remaining tasks. A mismatch withholds the plan.",
                "dailies team-plan --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev55",
        date="2026-12-17",
        status="Preview",
        title="Read repeated copies faster in shared folders",
        issues={"Folder replay": 470},
        changes=[
            (
                "Folder replay",
                "Dailies verifies identical copies once per scan. Every copy still counts toward the folder limit. Scan again after a partial file finishes syncing.",
                "dailies team-receive --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev54",
        date="2026-12-17",
        status="Preview",
        title="Check a team backup before creating a workspace",
        issues={"Offline grant check": 468},
        changes=[
            (
                "Offline grant check",
                "Compare a closed encrypted backup with your saved backup ID and current stream grant checkpoint. Keep a suspended plan unavailable after recovery.",
                "dailies storage-check --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev53",
        date="2026-12-17",
        status="Preview",
        title="Check stream permissions before restoring",
        issues={"Stream recovery": 466},
        changes=[
            (
                "Stream recovery",
                "Save a checkpoint after a grant change or suspension. Supply it during restore to reject backups with different recorded stream permissions.",
                "dailies grant-checkpoint --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev52",
        date="2026-12-17",
        status="Preview",
        title="See what was left at handoff",
        issues={"Local pickup": 462},
        changes=[
            (
                "Local pickup",
                "Switch between the full local plan and unfinished tasks at the same pin. Compare a saved pin without opening the Portfolio dialog.",
                "dailies handoff --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev51",
        date="2026-12-17",
        status="Preview",
        title="Pick up unfinished work on the next shift",
        issues={"Shift pickup": 460},
        changes=[
            (
                "Shift pickup",
                "Review unfinished tasks and their requirements in a protected receiving vault. Check the agreed plan pin before acting on a handoff.",
                "dailies team-plan --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev50",
        date="2026-12-17",
        status="Preview",
        title="Check a protected backup before restoring",
        issues={"Backup inspection": 458},
        changes=[
            (
                "Backup inspection",
                "Check an offline archive against its saved ID using the original OS key. Verify local integrity without creating a workspace. Rehearse recovery separately.",
                "dailies storage-check --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev49",
        date="2026-12-17",
        status="Preview",
        title="See which issues have delivery evidence",
        issues={"Delivery evidence": 454},
        changes=[
            (
                "Delivery evidence",
                "Compare finished, pending and unknown delivery in Portfolio, Briefing, watched groups and saved dashboards. Completing every task can still leave delivery unknown.",
                "dailies web --demo",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev48",
        date="2026-12-17",
        status="Preview",
        title="Keep your place in a milestone",
        issues={"Milestone focus": 452},
        changes=[
            (
                "Milestone focus",
                "Open a blocked milestone in Portfolio. Its focused heading stays in view as blockers clear, even on a phone. Scroll away and updates leave you there.",
                "dailies web --demo",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev47",
        date="2026-12-17",
        status="Preview",
        title="Confirm the backup before restoring",
        issues={"Protected backup ID": 450},
        changes=[
            (
                "Protected backup ID",
                "Save the ID when creating a protected backup. Supply it on restore to stop a mix-up before a new workspace is created.",
                "dailies restore --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev46",
        date="2026-12-17",
        status="Preview",
        title="Check issue delivery",
        issues={"Release delivery": 448},
        changes=[
            (
                "Release delivery",
                "Compare task progress with recorded deliveries in Portfolio. An issue counts once even when its tasks span several selected milestones.",
                "dailies milestones show --demo --release profile --release access",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev45",
        date="2026-12-17",
        status="Preview",
        title="Find remaining work",
        issues={"Subscription breakdown": 446},
        changes=[
            (
                "Subscription breakdown",
                "See which watched issues still have open tasks. Read individual counts and the total together without returning issue titles or notes.",
                "dailies subscription breakdown --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev44",
        date="2026-12-16",
        status="Preview",
        title="Locate missing submissions",
        issues={"Archive sequences": 440},
        changes=[
            (
                "Archive sequences",
                "Ask for missing and conflicting sequence ranges during a private archive review. Default reports still show counts only.",
                "dailies archive-review --demo --sequences",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev43",
        date="2026-12-16",
        status="Preview",
        title="Compare a plan in Portfolio",
        issues={"Portfolio comparison": 436},
        changes=[
            (
                "Portfolio comparison",
                "Select a local YAML proposal in Portfolio. Compare remaining work with the approved plan without saving changes.",
                "dailies web",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev42",
        date="2026-12-16",
        status="Preview",
        title="Compare release plans",
        issues={"Compare plans": 434},
        changes=[
            (
                "Compare plans",
                "See approved and proposed progress side by side. Find completed tasks entering scope before you save a draft.",
                "dailies milestones compare --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev41",
        date="2026-12-16",
        status="Preview",
        title="Review an offline archive",
        issues={"Archive review": 432},
        changes=[
            (
                "Archive review",
                "See what keeps records on hold and who needs to act. Try a private in-memory example without opening your tracker.",
                "dailies archive-review --demo",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev40",
        date="2026-12-16",
        status="Preview",
        title="Check archive holds before review",
        issues={"Archive holds": 430},
        changes=[
            (
                "Archive holds",
                "Preview signed schedules, protect overlapping holds and check the decision history before owner review. The exercise never deletes records.",
                "python -B -m unittest tests.test_retention",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev39",
        date="2026-12-16",
        status="Preview",
        title="Verify encrypted archive receipts",
        issues={"Archive receipts": 428},
        changes=[
            (
                "Archive receipts",
                "Developers can verify signed receipts for encrypted records in an independent local archive. The source checkout includes a recovery exercise.",
                "python -B -m unittest tests.test_custody",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev38",
        date="2026-12-16",
        status="Preview",
        title="Connect an approved process pipe",
        issues={"Encrypted pipe": 424},
        changes=[
            (
                "Encrypted pipe",
                "Send one encrypted batch through a POSIX pipe with an explicit grant. Folder-only grants keep their original permissions.",
                "dailies team-grant prepare --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev37",
        date="2026-12-16",
        status="Preview",
        title="Catch up on a release",
        issues={"Review activity": 422},
        changes=[
            (
                "Review activity",
                "See how many selected tasks finished today, which are active or stale and where work is blocked. Open a blocked milestone from Portfolio.",
                "dailies milestones show --demo --release profile --release access",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev36",
        date="2026-12-16",
        status="Preview",
        title="Take a release roadmap offline",
        issues={"Save a roadmap": 416},
        changes=[
            (
                "Save a roadmap",
                "Save selected milestones and task counts to a new standalone HTML file. Read it offline without exposing issue titles, people or notes.",
                "dailies milestones show --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev35",
        date="2026-12-16",
        status="Preview",
        title="Follow a release roadmap",
        issues={"Choose milestones": 413},
        changes=[
            (
                "Choose milestones",
                "Select milestones in Portfolio to combine their tasks. See what remains and review changed scope before trusting a percentage.",
                "dailies milestones show --demo --release profile",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev34",
        date="2026-12-16",
        status="Preview",
        title="See what changed since the last shift",
        issues={"Compare received plans": 412},
        changes=[
            (
                "Compare received plans",
                "Compare an earlier accepted encrypted batch with the latest received plan. Review changed tasks and dependency scope without importing either plan.",
                "dailies team-plan --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev33",
        date="2026-12-16",
        status="Preview",
        title="Review and stop local subscriptions together",
        issues={"Review audiences": 410},
        changes=[
            (
                "Review audiences",
                "Find labelled groups, inspect their subscriptions and revoke up to 50 selected names together. A missing name cancels the whole change.",
                "dailies subscription audiences --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev32",
        date="2026-12-16",
        status="Preview",
        title="Keep subscription audiences separate",
        issues={"Subscription audiences": 408},
        changes=[
            (
                "Subscription audiences",
                "Choose one audience for a local dashboard. Reads, receipts and totals stay in the selected group.",
                "dailies subscription create --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev31",
        date="2026-12-16",
        status="Preview",
        title="Follow progress across approved issues",
        issues={"Subscription rollups": 406},
        changes=[
            (
                "Subscription rollups",
                "Read one task total across approved local subscriptions. Repeated issues count once. Missing permission withholds the entire result.",
                "dailies subscription rollup --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev30",
        date="2026-12-16",
        status="Preview",
        title="Check progress without reading issue details",
        issues={"Scoped task counts": 404},
        changes=[
            (
                "Scoped task counts",
                "An operator can allow one local subscription to read current task counts for one issue. Existing subscriptions keep their permissions.",
                "dailies subscription counts --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev29",
        date="2026-12-16",
        status="Preview",
        title="Keep running tools in view",
        issues={"Running tool visibility": 400},
        changes=[
            (
                "Running tool visibility",
                "A burst of finished calls from another session no longer hides a recent running tool in the CLI or Agents view.",
                "dailies activity --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev28",
        date="2026-12-16",
        status="Preview",
        title="Review the next shift’s issue plan",
        issues={"Issue plan exchange": 396},
        changes=[
            (
                "Issue plan exchange",
                "Preview one issue and its dependencies before sharing a pinned copy with a designated receiver.",
                "dailies team-plan --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev27",
        date="2026-12-16",
        status="Preview",
        title="Publish one update to selected folders",
        issues={"Publisher copies": 394},
        changes=[
            (
                "Publisher copies",
                "Queue once and check which folders have a matching copy before retrying an interrupted write.",
                "dailies team-outbox --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev26",
        date="2026-12-16",
        status="Preview",
        title="Receive progress from multiple folders",
        issues={"Progress folders": 392},
        changes=[
            (
                "Progress folders",
                "Scan up to eight selected folders together. Mirrored copies advance progress once.",
                "dailies team-receive --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev25",
        date="2026-12-16",
        status="Preview",
        title="Keep partial exports out of the destination",
        issues={"Local exports": 195},
        changes=[
            (
                "Local exports",
                "Local attachment exports appear at the requested name only after the copy finishes. Existing files keep their contents.",
                "dailies attach --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev24",
        date="2026-12-16",
        status="Preview",
        title="See which tasks can overlap",
        issues={"Partial dependencies": 386},
        changes=[
            (
                "Partial dependencies",
                "Watchlists let independent tasks run alongside prerequisites when only part of an issue depends on them.",
                "dailies rollup --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev23",
        date="2026-12-16",
        status="Preview",
        title="Review changed tasks before accepting a handoff",
        issues={"Handoff scope": 384},
        changes=[
            (
                "Handoff scope",
                "Changing the tasks linked to a requirement now prompts a fresh review before acceptance or acknowledgment.",
                "dailies handoff --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev22",
        date="2026-12-16",
        status="Preview",
        title="See which tasks need an upstream issue",
        issues={"Task dependencies": 381},
        changes=[
            (
                "Task dependencies",
                "Link a requirement to specific tasks. Check their progress and open waits from either issue.",
                "dailies depends --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev21",
        date="2026-12-16",
        status="Preview",
        title="Review a large backlog",
        issues={"Backlog reminders": 85},
        changes=[
            (
                "Backlog reminders",
                "Portfolio and Briefing skip formatting idle reminders beyond the visible list. The CLI still lists every alert.",
                "dailies attention --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev20",
        date="2026-12-16",
        status="Preview",
        title="Keep updates during short database waits",
        issues={"Assistant callbacks": 378},
        changes=[
            (
                "Assistant callbacks",
                "Concurrent assistants can wait briefly for a write. If the database stays busy, check activity for a missing update.",
                "dailies activity --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev19",
        date="2026-12-16",
        status="Preview",
        title="Spot cycles among dependent issues",
        issues={"Dependency cycles": 376},
        changes=[
            (
                "Dependency cycles",
                "See which dependent issues are waiting on each other. Follow a link into the loop from Hierarchy.",
                "dailies depends --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev18",
        date="2026-12-16",
        status="Preview",
        title="Keep routine reviews out of recent work",
        issues={"Routine writers": 373},
        changes=[
            (
                "Routine writers",
                "Name a local writer check-in:daily to keep every note on the timeline without reordering work.",
                "dailies writer create --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev17",
        date="2026-12-16",
        status="Preview",
        title="Keep tied issues in the same order",
        issues={"Portfolio order": 85},
        changes=[
            (
                "Portfolio order",
                "Keep paused issues in the same recent order across Portfolio and Briefing, even after a routine check-in. Avoid sorting the full portfolio twice.",
                "dailies briefing --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev16",
        date="2026-12-16",
        status="Preview",
        title="Scan agent activity by session",
        issues={"Grouped tool calls": 370},
        changes=[
            (
                "Grouped tool calls",
                "See running tools and failures first. Expand a session to inspect individual calls and timings.",
                "dailies activity --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev15",
        date="2026-12-16",
        status="Preview",
        title="See how long a handoff has taken",
        issues={"Handoff timing": 368},
        changes=[
            (
                "Handoff timing",
                "See how long the current action has been open and when the whole handoff finished.",
                "dailies shift --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev14",
        date="2026-12-16",
        status="Preview",
        title="See what downstream teams need",
        issues={"Downstream requirements": 360},
        changes=[
            (
                "Downstream requirements",
                "Open Blocks in Hierarchy to see each dependent’s task progress and what it needs from the next issue on its path.",
                "dailies depends --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev13",
        date="2026-12-16",
        status="Preview",
        title="Refresh a Bitbucket Cloud pull request",
        issues={"Bitbucket Cloud refresh": 40},
        changes=[
            (
                "Bitbucket Cloud refresh",
                "Read one Bitbucket Cloud pull request into local repository evidence. Check the actual target and source revision before relying on reported builds.",
                "dailies repo --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev12",
        date="2026-12-16",
        status="Preview",
        title="Compare your branch with its cached target",
        issues={"Local branch distance": 357},
        changes=[
            (
                "Local branch distance",
                "Compare HEAD with a locally cached target branch before opening a PR. Missing and shallow history keep the distance unknown.",
                "dailies repo-distance --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev11",
        date="2026-12-16",
        status="Preview",
        title="Find open pull requests by repository",
        issues={"Open pull requests": 355},
        changes=[
            (
                "Open pull requests",
                "List one page of inbound pull requests from GitHub or Bitbucket Data Center. Check the source and target before choosing a pull request to refresh.",
                "dailies repo-open --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev10",
        date="2026-12-16",
        status="Preview",
        title="Browse issues with the keyboard on narrow screens",
        issues={"Work browser focus": 351},
        changes=[
            (
                "Work browser focus",
                "Use Tab to stay inside the open work browser. Escape returns to the previous control. Choose an issue to move focus to its heading.",
                "dailies web --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev9",
        date="2026-12-16",
        status="Preview",
        title="See what is running alongside a blocker",
        issues={"Parallel activity": 349},
        changes=[
            (
                "Parallel activity",
                "See active tasks and steps beside blockers. Check the last report for quiet steps and the timer expiry for stale tasks before resuming.",
                "dailies show --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev8",
        date="2026-12-16",
        status="Preview",
        title="Follow a dependency across projects",
        issues={"Dependency paths": 345},
        changes=[
            (
                "Dependency paths",
                "Open Hierarchy to see direct and indirect dependents. Follow a via link back toward the prerequisite. Issues reached by several paths count once.",
                "dailies depends --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev7",
        date="2026-12-16",
        status="Preview",
        title="Keep a test open while checks are running",
        issues={"Partial checks": 343},
        changes=[
            (
                "Partial checks",
                "Use --partial to record which checks passed or failed and what remains. The task keeps its status, timer and any open wait.",
                "dailies result --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev6",
        date="2026-12-16",
        status="Preview",
        title="See which team reports count",
        issues={"Team dashboard": 334},
        changes=[
            (
                "Team dashboard",
                "Encrypted reports unavailable to your key now share one expandable notice. Check the publisher IDs there if you expected access.",
                "dailies web --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev5",
        date="2026-12-16",
        status="Preview",
        title="Keep progress when a grant changes",
        issues={"Membership changes": 331},
        changes=[
            (
                "Membership changes",
                "The receiver checks your local grant before saving membership and again before saving work. If the file changed, confirm the current grant before retrying.",
                "dailies team-receive --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev4",
        date="2026-12-16",
        status="Preview",
        title="Find a missing team update",
        issues={"Offline comparison": 327},
        changes=[
            (
                "Offline comparison",
                "Compare queued and accepted batches privately. Find an unseen last update even when the receiver shows Current.",
                "dailies team-compare --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev3",
        date="2026-12-16",
        status="Preview",
        title="Resume sharing after an interruption",
        issues={"Snapshot recovery": 325},
        changes=[
            (
                "Snapshot recovery",
                "Publish again from the original tracker after an interrupted write. A skipped revision keeps the last valid report available while you retry.",
                "dailies share --help",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev2",
        date="2026-12-16",
        status="Preview",
        title="See which work depends on your team",
        issues={
            "Assistant versions": 322,
            "Dependency impact": 320,
            "Saved watchlists": 318,
            "Publisher agreement": 316,
            "Shared requirements": 314,
            "Saved matches": 312,
            "Dependency check": 310,
            "Installed recovery": 308,
            "Folder setup": 306,
            "Offline suspension": 304,
            "Outbox check": 302,
            "Stream progress": 300,
            "Writer receipts": 298,
            "Local writers": 296,
            "Local subscriptions": 293,
            "Change feed": 291,
            "Shift inbox": 289,
            "Hook pauses": 287,
            "ML-DSA retirement notices": 283,
            "Signed retirement notices": 281,
            "Recover retirements": 279,
            "Check retired publishers": 277,
            "Profile photos": 186,
            "Issue dependencies": 150,
            "Issue context": 77,
        },
        changes=[
            (
                "Assistant versions",
                "Check the CLI, skill and OpenCode plugin together before switching previews. Keep local edits for manual comparison.",
                "dailies init --all --check",
            ),
            (
                "Dependency impact",
                "See which prerequisite affects the most watched issues, follow indirect links and review cycles before planning the work.",
                "dailies team-dependency combined --help",
            ),
            (
                "Saved watchlists",
                "Check dependencies across a saved dashboard. Follow a pinned release or see what changed for every issue in a project.",
                "dailies team-dependency combined --help",
            ),
            (
                "Publisher agreement",
                "Compare reports from different teammates. See shared work once and find disagreements before relying on a task total.",
                "dailies team-dependency combined --help",
            ),
            (
                "Shared requirements",
                "See which issues depend on the same work. Count each upstream report once and keep disputed or outdated counts out of the total.",
                "dailies team-dependency overview --help",
            ),
            (
                "Saved matches",
                "Save a confirmed upstream issue in your receiving vault. Check its latest task counts without retyping the publisher issue or stream.",
                "dailies team-dependency --help",
            ),
            (
                "Dependency check",
                "Compare a private requirement with one received issue. See stale reports and missing batches before deciding whether to resume work.",
                "dailies team-progress --help",
            ),
            (
                "Installed recovery",
                "Rehearse an upgrade on a disposable store. Installed CLI checks now verify the original five events after restore and retry an empty backup.",
                "dailies backup --help",
            ),
            (
                "Folder setup",
                "Prepare a new stream without typing identifiers or timestamps. Check the recipient’s local copy before sending the first update.",
                "dailies team-grant --help",
            ),
            (
                "Offline suspension",
                "Stop a configured publisher stream while its folder is offline. Preview the change and keep queued updates for review.",
                "dailies team-suspend --help",
            ),
            (
                "Outbox check",
                "Find missing or changed progress files before replaying an update. Check the local folder without sending anything.",
                "dailies team-outbox --help",
            ),
            (
                "Stream progress",
                "See the latest task counts for each issue in a receiving vault. Spot missing batches and conflicts before relying on the totals.",
                "dailies team-progress --help",
            ),
            (
                "Writer receipts",
                "Check whether a progress note arrived without sending it again. See when it landed and whether it was withdrawn.",
                "dailies writer receipts --help",
            ),
            (
                "Local writers",
                "Give a trusted local tool a time limit and one issue. Retry a progress note without posting it twice.",
                "dailies writer --help",
            ),
            (
                "Local subscriptions",
                "Let a trusted tool poll new changes for one project. Set a lifetime, acknowledge each page and revoke access to that subscription.",
                "dailies subscription --help",
            ),
            (
                "Change feed",
                "Let a trusted reader track changes in one project without sending titles, note text or actor details. Use --metadata-only with events or hook.",
                "dailies events --help",
            ),
            (
                "Shift inbox",
                "Find local handoffs in Needs you. Review the requested plan and see who acts next without changing ownership.",
                "dailies inbox --filter needs-you",
            ),
            (
                "Hook pauses",
                "Pause one named consumer while others keep working. Review its history and release each hold before restarting.",
                "dailies sharing --help",
            ),
            (
                "ML-DSA retirement notices",
                "Use a dedicated ML-DSA-65 authority for retirement proposals. Receivers verify the independently trusted fingerprint before accepting a notice.",
                "dailies team-notice-keygen --help",
            ),
            (
                "Signed retirement notices",
                "Review a signed request to retire a publisher. Each receiver decides whether to apply it locally.",
                "dailies team-notice --help",
            ),
            (
                "Recover retirements",
                "Recover missing publisher retirements from a private record file and a separately trusted checkpoint when restoring an older backup.",
                "dailies retirement-checkpoint --help",
            ),
            (
                "Check retired publishers",
                "Compare a backup with your saved retirement checkpoint before trusting a restored receiver.",
                "dailies retirement-checkpoint --json",
            ),
            (
                "Profile photos",
                "Preview a photo in the dashboard or use profile --preview in a protected workspace. Keep initials or explicitly request one Gravatar lookup.",
                "dailies profile --help",
            ),
            (
                "Issue dependencies",
                "Open Hierarchy to see dependencies and the issues you block. Ambiguous team reports are flagged separately so local conditions stay together and cycles stay visible.",
                "dailies depends APP-7 --add local:API-4 --condition 'Approve the contract'",
            ),
            (
                "Issue context",
                "Explain why an issue matters above its chart. Description edits and routine check-ins preserve recent work order and idle reminders in the CLI and dashboard.",
                "dailies describe APP-7 'Let the next shift verify a fix while the sender keeps ownership.'",
            ),
        ],
    ),
    dict(
        version="0.5.1.dev1",
        date="2026-12-15",
        status="Preview",
        title="Plan through delivery",
        issues={
            "Offline client board": 194,
            "Workflow preview": 193,
            "Background dashboard": 197,
            "Issue filters": 192,
            "Issue navigation": 244,
            "Milestone details": 248,
            "Work sidebar": 245,
            "Priority menu": 243,
            "Project budgets": 190,
            "Storage breakdown": 188,
            "Profile photos": 186,
            "Hook receipts": 182,
            "Assistant startup": 242,
            "Local kits": 180,
            "Dashboard reports": 173,
            "Saved dashboards": 172,
            "Personal inbox": 170,
            "Discussions": 161,
            "Title corrections": 163,
            "Attachment limits": 165,
            "Evidence storage": 164,
            "File history": 160,
            "Approval simulation": 155,
            "Local attachments": 154,
            "Issue context": 153,
            "Shift receipts": 152,
            "Issue dependencies": 150,
            "Storage trends": 148,
            "Keyboard navigation": 146,
            "Milestone estimates": 144,
            "Environment check": 140,
            "Storage usage": 138,
            "Saved estimates": 260,
            "Task order": 258,
            "Watchlists": 135,
            "Missed heartbeats": 238,
            "Branch attribution": 240,
            "Interrupted timers": 226,
            "Withdrawal checkpoint": 234,
            "Publisher migration": 232,
            "Folder watcher": 230,
            "Folder receipt": 228,
            "Progress batches": 224,
            "Stop retired streams": 273,
            "Retire a publisher": 271,
            "Team checkpoints": 222,
            "Encrypted team summaries": 220,
            "Signed team snapshots": 218,
            "Team conflicts": 134,
            "Policy confirmation": 132,
            "Publication pause": 130,
            "Delivery timeline": 128,
            "Withdrawal delivery": 126,
            "Note receipts": 124,
            "Decision recovery": 122,
            "Note withdrawal": 120,
            "Sensitive content": 118,
            "Recovery interruption": 116,
            "Offline conversion": 114,
            "Encrypted backup": 112,
            "Protected workspaces": 110,
            "Storage check": 106,
            "Formatted notes": 104,
            "Decision log": 102,
            "Revision evidence": 100,
            "Pinned drafts": 98,
            "Resume summary": 254,
            "Roadmap order": 93,
            "Assistant continuity": 92,
            "Private defaults": 90,
            "Delivery planning": 88,
            "Attention layout": 73,
            "Issue updates": 75,
            "Sidebar priorities": 77,
            "Skill updates": 79,
            "Live assistant activity": 81,
            "Dashboard refresh": 85,
        },
        changes=[
            (
                "Offline client board",
                "Reply to a shared story message and check the original question during review. Priority receipts show which stories moved. Use --rehearse for practice.",
                "dailies client-board examples/client-board.yaml -o client.html",
            ),
            (
                "Workflow preview",
                "Preview schemes offline. On unmanaged issues, use workflow to sign local moves, check evidence and migrate states. Native delivery stays separate.",
                "dailies scheme examples/schemes.yaml Checkout",
            ),
            (
                "Background dashboard",
                "Keep the dashboard running after closing the terminal. Reopen it from another shell with the same workspace and options, or stop it with web stop.",
                "dailies web start",
            ),
            (
                "Issue navigation",
                "Follow an issue into each milestone, see its tasks and return to the project.",
                "dailies milestones show Portal",
            ),
            (
                "Milestone details",
                "Follow an issue to a milestone in the terminal and see which other issues contribute.",
                "dailies milestones show --demo --milestone profile",
            ),
            (
                "Work sidebar",
                "Workspace search, personal requests and issue filters now have separate sections.",
                "dailies web",
            ),
            (
                "Priority menu",
                "Read each priority option on one line, including the selected checkmark.",
                "dailies web",
            ),
            (
                "Issue filters",
                "Narrow the Issues sidebar by status or combine several states across the backlog.",
                "dailies list --status in-progress --status blocked",
            ),
            (
                "Project budgets",
                "Set a local attachment budget across issues. Capped saves stop if a file’s project is missing or differs from its plan.",
                "dailies attach APP-7 --limits",
            ),
            (
                "Storage breakdown",
                "Inspect reusable database pages and see how much space attachments and profile photos occupy.",
                "dailies storage --breakdown",
            ),
            (
                "Profile photos",
                "Preview a local image in a protected workspace. Keep initials or explicitly request one Gravatar lookup.",
                "dailies profile --help",
            ),
            (
                "Hook receipts",
                "Inspect a named consumer’s scope and checkpoint. Opt into bounded retries for idempotent consumers.",
                "dailies receipt --help",
            ),
            (
                "Assistant startup",
                "Native hooks skip the full command parser. Existing assistant settings keep working.",
                "dailies observe --help",
            ),
            (
                "Local kits",
                "Export pinned guides and checklists in an offline kit. Verify publishers directly or against a signed project roster.",
                "dailies kit --help",
            ),
            (
                "Dashboard reports",
                "Review timing coverage and historical estimate errors. Capture HTML and Markdown together from one dashboard revision.",
                "dailies report --help",
            ),
            (
                "Saved dashboards",
                "Group projects or watched issues in a live dashboard. Pin a layout revision and reuse its sections without sharing work data.",
                "dailies views",
            ),
            (
                "Personal inbox",
                "See direct requests and the latest reply in each followed discussion. Set local quiet hours, mark items read or snooze them without changing work.",
                "dailies inbox",
            ),
            (
                "Discussions",
                "Keep local threaded discussions with multiline notes, replies and corrections. Link to a specific message or anchor a thread to an issue, task or file.",
                "dailies thread APP-7",
            ),
            (
                "Title corrections",
                "Correct an issue or task title with a reason. Earlier wording stays in history and a stale edit stops for review.",
                "dailies show APP-7 --json",
            ),
            (
                "Attachment limits",
                "Set file and issue budgets in team YAML. Check a file before adding it and see when your issue approaches its limit.",
                "dailies attach APP-7 --limits",
            ),
            (
                "Evidence storage",
                "Identical file copies on an issue share storage. See how many bytes you saved without dropping revisions.",
                "dailies attach APP-7 --usage",
            ),
            (
                "File history",
                "Pin the exact local copy you reviewed. Compare competing edits and restore a previous file as a new revision.",
                "dailies attach APP-7 --json",
            ),
            (
                "Approval simulation",
                "Try different roles and independent review counts per project before adopting a workflow. No permissions are granted.",
                "dailies permissions examples/permissions.yaml Studio skill.publish --proposer maya --reviewer jo",
            ),
            (
                "Local attachments",
                "Keep screenshots and reports with the issue. List local files under the title and save a copy from the CLI.",
                "dailies attach APP-7 --add screenshot.png",
            ),
            (
                "Issue context",
                "Explain why an issue matters above its chart. Edit the description without moving the issue up the work list.",
                "dailies describe APP-7 'Let the next shift verify a fix while the sender keeps ownership.'",
            ),
            (
                "Shift receipts",
                "Record a verification request or ownership transfer on one device. Check the reviewed plan before accepting work and keep a receipt for each step.",
                "dailies shift APP-7",
            ),
            (
                "Issue dependencies",
                "Record what must happen upstream. Open Hierarchy to see dependencies and the issues you block, without changing task totals.",
                "dailies depends APP-7 --add local:API-4 --condition 'Approve the contract'",
            ),
            (
                "Storage trends",
                "Save a daily sample to compare database growth over 7 and 30 days. Select the full vault directory for protected workspaces, where history stays off.",
                "dailies storage --record-day",
            ),
            (
                "Keyboard navigation",
                "Press Enter on a milestone in Briefing to focus its heading in Portfolio. Tab continues into its issues.",
                "dailies web --demo",
            ),
            (
                "Milestone estimates",
                "Compare remaining task time across milestones in Briefing and Portfolio. See why a range is missing when work is on hold or history is thin.",
                "dailies milestones show --demo",
            ),
            (
                "Environment check",
                "Compare assistant skills and native hooks in your home and project folders. Unrelated Claude and Codex settings no longer count as duplicate hooks.",
                "dailies environment",
            ),
            (
                "Storage usage",
                "Open Help → Local storage to measure the database and its journals. Compare free space with a reserve without changing settings.",
                "dailies storage --reserve-mib 1024",
            ),
            (
                "Saved estimates",
                "Open Remaining work on a saved dashboard to see time and dependency order for up to 25 issues. Use the displayed layout or a pinned revision.",
                "dailies rollup --dashboard handoff",
            ),
            (
                "Task order",
                "See which watched issues can run together and how dependencies change remaining task time. Check unclear links before trusting an estimate.",
                "dailies rollup API-24 WEB-14 QA-12",
            ),
            (
                "Watchlists",
                "Compare task progress, issue delivery and milestone forecasts in CLI and web Briefing. Catch up on the last three or seven calendar days without routine check-ins crowding out recent work.",
                "dailies rollup --help",
            ),
            (
                "Missed heartbeats",
                "New timed commands show as stale after 15 minutes without a heartbeat. Manual timers and older runs keep their 90-minute window.",
                "dailies activity APP-42",
            ),
            (
                "Branch attribution",
                "Connect a dedicated checkout to its issue once. Repeating the link keeps the issue in place and recent matching calls become visible.",
                "dailies link APP-42 --current-branch",
            ),
            (
                "Interrupted timers",
                "A normal termination request stops the timed child and releases its lane for a retry on macOS and Linux.",
                "dailies time --help",
            ),
            (
                "Withdrawal checkpoint",
                "Save a fingerprint of local withdrawal receipts. Require it when restoring an older backup to catch missing receipts before opening the recovered workspace.",
                "dailies withdrawal-checkpoint --json",
            ),
            (
                "Publisher migration",
                "Convert an offline publisher backup without losing queued progress batches. The restored protected workspace keeps publication disabled.",
                "dailies vault-import --help",
            ),
            (
                "Folder watcher",
                "Follow a shared progress folder. Get a receipt when the picture changes and see when the folder goes offline or comes back.",
                "dailies team-receive --help",
            ),
            (
                "Folder receipt",
                "Receive progress from a shared folder in one pass. See which batches advanced, which need review and which position to request next.",
                "dailies team-receive --help",
            ),
            (
                "Progress batches",
                "Send selected issue counts to one protected receiver. Inspect missing batches, retry a local write and withhold disputed progress.",
                "dailies team-receive --help",
            ),
            (
                "Stop retired streams",
                "Retiring a publisher now stops encrypted progress imports on this receiver, even when the watched folder is offline.",
                "dailies team-receive --help",
            ),
            (
                "Retire a publisher",
                "Keep a lost publisher’s signing key blocked on this receiver even if an older trust file returns.",
                "dailies team-retire --help",
            ),
            (
                "Team checkpoints",
                "Record verified shared-folder revisions and recipient exclusions so a restart cannot display a superseded report.",
                "dailies team-checkpoint --help",
            ),
            (
                "Encrypted team summaries",
                "Publish a signed summary encrypted for selected recipients using hybrid ML-KEM-768 and X25519.",
                "dailies team-keygen --help",
            ),
            (
                "Signed team snapshots",
                "Require a trusted publisher key, approved projects and a minimum revision for shared-folder summaries.",
                "dailies web --help",
            ),
            (
                "Team conflicts",
                "A newer report no longer hides conflicting copies of an earlier revision still visible in the shared folder. Other contributors stay visible.",
                "dailies share --help",
            ),
            (
                "Policy confirmation",
                "After a restore, see which projects still need a trusted policy checkpoint before you can resume sharing.",
                "dailies sharing status",
            ),
            (
                "Publication pause",
                "Pause outbound reports, event delivery, team sharing and milestone exports while local work continues. Restored databases start paused for review.",
                "dailies sharing status",
            ),
            (
                "Delivery timeline",
                "Open a withdrawn note’s delivery status from the timeline. Follow named hooks as they reconnect without resending events.",
                "dailies withdraw --help",
            ),
            (
                "Withdrawal delivery",
                "Withdrawal delivery follows the original project. A checkpoint without a receipt now shows as unconfirmed.",
                "dailies withdraw --help",
            ),
            (
                "Note receipts",
                "Note confirmations return an ID without repeating the body. JSON callers should read note for the reference and use the timeline for content.",
                "dailies note --help",
            ),
            (
                "Decision recovery",
                "New decision redactions leave local receipts so restoring an older backup can preserve the withdrawal and replacement link.",
                "dailies decision --help",
            ),
            (
                "Note withdrawal",
                "Withdraw a specific note by ID. Local receipts reapply the marker during a restore under the same account.",
                "dailies withdraw --help",
            ),
            (
                "Sensitive content",
                "Catch common credential patterns locally before recording issue updates or sending reports, team snapshots and event pages.",
                "dailies note --help",
            ),
            (
                "Recovery interruption",
                "Protected copies now appear in one rename after verification. An interrupted restore can be retried in a fresh directory.",
                "dailies restore --help",
            ),
            (
                "Offline conversion",
                "Offline conversion stops on unknown or changed indexes. Restore and verify the new encrypted archive before switching workspaces.",
                "dailies vault-import --help",
            ),
            (
                "Encrypted backup",
                "Back up an encrypted workspace with an independent OS key and restore into a new directory under the same login.",
                "dailies backup --help",
            ),
            (
                "Protected workspaces",
                "Try a fresh encrypted local workspace with SQLCipher and your OS key service. Use sample data only. No automatic migration.",
                "dailies vault-create --help",
            ),
            (
                "Storage check",
                "Inspect local space and SQLite sidecars. Check an offline snapshot without applying a migration. Legacy databases stay unchanged.",
                "dailies storage-check",
            ),
            (
                "Formatted notes",
                "Start a local issue from the empty Work view guide. Use Markdown with theme-aware inline code. Earlier notes stay literal.",
                'dailies note APP-42 "**Next** Review the invite" --markdown',
            ),
            (
                "Decision log",
                "Search local decisions with Ctrl or Command + K. Follow a replacement from the original link and withdraw an earlier decision from current results.",
                "dailies search TERM",
            ),
            (
                "Revision evidence",
                "Bind Preflight receipts to a recorded PR. A changed PR head marks evidence stale. Reported results remain distinct from checkout verification.",
                "dailies preflight KEY",
            ),
            (
                "Pinned drafts",
                "Preview an issue plan locally. Compare a saved pin with changes to tasks, milestones and pull requests without including private notes.",
                "dailies handoff KEY",
            ),
            (
                "Resume summary",
                "Open a local issue to see the next action, last recorded result and direct requests. Routine check-ins leave the last meaningful change intact.",
                "dailies show KEY",
            ),
            (
                "Roadmap order",
                "Sort by rank, priority or dates. Share planning fields by choice and compare conflicting reports in Team.",
                "dailies list --sort roadmap",
            ),
            (
                "Assistant continuity",
                "Check recent live calls from the CLI. Pauses flag uncertain timing and project filters exclude unlinked activity.",
                "dailies activity KEY",
            ),
            (
                "Private defaults",
                "Automatic PyPI checks now require opt-in. Live issue details and CLI JSON include stable local workspace, issue and task IDs.",
                "dailies show KEY --json",
            ),
            (
                "Delivery planning",
                "Assistants plan required checks, review and merge before reporting completion. The shared skill and OpenCode plugin carry the Dailies version.",
                "dailies init --all --check",
            ),
            (
                "Dashboard refresh",
                "Portfolio counts tasks and statuses in one pass per project. Portfolio and Briefing reuse unchanged summaries and keep timers current.",
                "dailies web",
            ),
            (
                "Live assistant activity",
                "Follow tools from regular assistant sessions in the live dashboard. Dailies links activity to an issue when a checkout matches a known branch.",
                "dailies integrate --user --check",
            ),
            (
                "Skill updates",
                "Check installed skill versions and refresh recognized older copies during upgrades. Customized files stay yours.",
                "dailies update --skills",
            ),
            (
                "Sidebar priorities",
                "Pin important issues, give low-priority work its own place, and record routine check-ins without moving older work up the sidebar.",
                "dailies web",
            ),
            (
                "Issue updates",
                "Scan event types, outcomes and sources in the handoff and timeline. Open long evidence, see recorded commits and linked tasks, and follow pull request links. Wait updates identify when a previous wait ended.",
                "dailies web",
            ),
            (
                "Attention layout",
                "The Needs attention label stays intact when an issue has long blocker notes. The evidence wraps below the label on phones.",
                "dailies web",
            ),
        ],
    ),
    dict(
        version="0.5.0",
        date="2026-12-14",
        status="Released",
        title="Pick up where your agents left off",
        issues={
            "Changelog": 6,
            "Updates": 66,
            "Assistant guide": 65,
            "Project picker": 64,
            "Catch up": 63,
            "Issue order": 62,
            "Task details": 59,
            "Waiting on you": 60,
            "Sources": 61,
            "Native hooks": 58,
            "Upgrade from 0.3": 67,
        },
        changes=[
            (
                "Changelog",
                "Open What’s new to search releases by feature or issue. In the terminal, use --latest for this build.",
                "dailies changelog --latest",
            ),
            (
                "Updates",
                "The live dashboard checks PyPI daily. Check on demand from the terminal and choose when to install a newer stable version.",
                "dailies update",
            ),
            (
                "Assistant guide",
                "Use shorter status queries, follow an assigned wait through a handoff and check which timings you can trust.",
                "dailies init --all --check",
            ),
            (
                "Project picker",
                "Filter and sort work with theme-aware menus. Keep the selected request when it moves to another page.",
                "dailies web",
            ),
            (
                "Catch up",
                "See what changed since your last visit, even across assistant switches. Mark updates seen without changing the issue.",
                "dailies web",
            ),
            (
                "Issue order",
                "Spot running work and the latest updates across projects. Switch to Oldest first to revisit quiet work or group issues by project.",
                "dailies web",
            ),
            (
                "Task details",
                "Open linked PRs and branches beside each task. See recorded starts, finishes and active time. Enable local edits to attach links and control your timers. Active claims show who can pause them.",
                "dailies web --edit",
            ),
            (
                "Waiting on you",
                "See who needs your input and for how long. Keep each wait separate from active work. Repeating the same request preserves its timer.",
                "dailies attention --mine",
            ),
            (
                "Sources",
                "Use Pick up here to copy a handoff and see quiet sessions. Trace each update to its assistant, CLI, import or web session.",
                "dailies timeline APP-42",
            ),
            (
                "Native hooks",
                "Follow local tools, retries and timings in Claude Code, Codex, OpenCode, Kiro and GitHub Copilot. Back up and merge existing user hooks with --merge. Ambiguous callbacks across pauses leave timing unknown. Status checks can inspect a missing store without creating it. Test results still require evidence.",
                "dailies integrate",
            ),
            (
                "Upgrade from 0.3",
                "Stop older clients and back up schema 5 before migrating. Open waits stay visible and activity totals include intervals beyond the chart limit. Create a plan before following events.",
                "dailies info --json",
            ),
        ],
    ),
    dict(
        version="0.4.0",
        date="2026-12-14",
        status="Tagged",
        title="A live view of your work",
        issues={
            "Web view": 28,
            "Portfolio and briefing": 30,
            "Agent activity": 32,
            "Workflow forecast": 34,
            "Repository evidence": 36,
            "GitHub refresh": 38,
            "Bitbucket Data Center refresh": 41,
            "Preflight": 43,
            "Feature hierarchy": 45,
            "Team dashboard": 46,
            "Demo tour": 5,
            "Assistant skill": 4,
            "Python support": 50,
            "Visual handbook": 51,
        },
        fixes={"Assistant skill": [17], "Demo tour": [53], "Python support": [55]},
        changes=[
            (
                "Demo tour",
                "Follow a Portal pilot and a Dispatch release from planning to delivery. Export a standalone HTML demo that opens offline.",
                "dailies web --demo",
            ),
            (
                "Assistant skill",
                "Guide an assistant through nested work, local checks, repository observations and handoffs. Ctrl+C preserves the assistant’s exit status.",
                "dailies init --all --dry-run",
            ),
            (
                "Visual handbook",
                "Follow a working day from a fresh plan through timed tests, review evidence and handoff. Compare the preview and published features.",
                "dailies web --demo",
            ),
            (
                "Python support",
                "Use Python 3.11 or later. If your virtual environment uses an older Python, create a new one before installing.",
                "python3 --version",
            ),
            (
                "Web view",
                "Search projects and follow an issue’s progress, tasks and timeline in your browser.",
                "dailies web --demo",
            ),
            (
                "Portfolio and briefing",
                "Explore approved milestones and nested tasks across issues. Copy the day’s progress in light or dark mode.",
                "dailies web --demo",
            ),
            (
                "Agent activity",
                "Compare reported workflow timings across issues and inspect individual attempts.",
                "dailies web --demo",
            ),
            (
                "Workflow forecast",
                "See remaining active workflow effort from ten comparable runs, with the evidence and reasons to withhold.",
                "dailies web --demo",
            ),
            (
                "Repository evidence",
                "Import revision-specific pull request, review, and check observations from a local file.",
                "dailies web --demo",
            ),
            (
                "GitHub refresh",
                "Read one GitHub pull request and record its source, target and check runs locally.",
                "dailies repo APP-42 --github 'example/portal#14'",
            ),
            (
                "Bitbucket Data Center refresh",
                "Read a Data Center pull request from a configured HTTPS instance and record its state and revisions.",
                "dailies repo APP-42 --bitbucket-dc 'PROJ/portal#14'",
            ),
            (
                "Preflight",
                "See the team’s required checks before pushing, including changed line coverage, repository coverage and test results.",
                "dailies preflight APP-42 --json",
            ),
            (
                "Feature hierarchy",
                "Group issues and subfeatures across projects. Roll up completed and remaining tasks into a local or tracker-linked feature.",
                "dailies hierarchy APP-42 --under FEATURE-1",
            ),
            (
                "Team dashboard",
                "Publish selected projects to a synced folder and follow combined feature progress, contributors and blockers.",
                "dailies web --demo",
            ),
        ],
    ),
    dict(
        version="0.3.0",
        date="2026-12-13",
        status="Released",
        title="One issue, five coding assistants",
        issues={"Setup": 5, "Sessions": 4, "History": 6, "Team policy": 9, "Upgrade": 9},
        fixes={"Sessions": [17, 19], "History": [22], "Team policy": [18, 23], "Upgrade": [16]},
        changes=[
            (
                "Setup",
                "Choose Claude Code, OpenCode, Codex, Kiro or GitHub Copilot. Review the files Dailies will add before you confirm.",
                "dailies init",
            ),
            (
                "Sessions",
                "Assistants can handle Ctrl+C and keep running. Retry the same handoff if the assistant fails to start.",
                "dailies run APP-42 codex",
            ),
            (
                "History",
                "Task IDs distinguish checks with the same name in the terminal and JSON history.",
                "dailies changelog GH-52 --demo",
            ),
            (
                "Team policy",
                "See the active rollout in delivery defaults. Missing workflows stay on hold when rules are reissued.",
                "dailies policy --help",
            ),
            (
                "Upgrade",
                "Back up before upgrading to schema 5. Restore rebuilds summaries and requires fresh review evidence for managed work.",
                "dailies backup before.db",
            ),
        ],
    ),
    dict(
        version="0.2.0",
        date="2026-12-13",
        status="Released",
        title="Follow a milestone across issues",
        issues={"Milestones": 10, "Review": 10},
        changes=[
            (
                "Milestones",
                "Review a YAML plan and see the tasks behind each outcome. Track open work even when it has no milestone.",
                "dailies milestones watch --demo",
            ),
            (
                "Review",
                "See unresolved change requests after delivery. Inspect your database version and path before upgrading.",
                "dailies info",
            ),
        ],
    ),
]


def register(sub, clean):
    cmd = sub.add_parser("changelog", help="Read release notes or recent changes on one feature")
    cmd.add_argument("key", nargs="?", type=clean, metavar="FEATURE")
    cmd.add_argument("--demo", action="store_true", help="use the sample feature in memory")
    cmd.add_argument("--limit", type=int, default=12, help="recent issue events to show")
    cmd.add_argument("--latest", action="store_true", help="only show the current build")
    cmd.add_argument("--search", type=clean, help="find product changes by version, text, command or issue")
    cmd.add_argument("--json", action="store_true")


def issue_numbers(release, label):
    return [release["issues"][label], *release.get("fixes", {}).get(label, [])]


def product_releases(latest=False, search=None):
    releases = RELEASES[:1] if latest else RELEASES
    if not search:
        return releases
    matches = []
    for release in releases:
        changes = []
        for label, detail, command in release["changes"]:
            fields = [release[k] for k in ("version", "title", "status", "date")]
            fields.extend([label, detail, command, *(f"#{i}" for i in issue_numbers(release, label))])
            if search.casefold() in " ".join(fields).casefold():
                changes.append((label, detail, command))
        if changes:
            matches.append(dict(release, changes=changes))
    return matches


def release_lines(size, releases=RELEASES):
    lines = welcome.heading("What’s new", "Release notes", size)
    if not releases:
        lines.extend(welcome.wrapped("No matching changes. Try another word or issue number.", size))
    for release in releases:
        count = len(release["changes"])
        label_count = "1 entry" if count == 1 else f"{count} entries"
        lines += [
            "",
            row(ink(release["version"], "mint", True), ink(release["status"].upper(), "peach"), size),
            ink(release["date"] + "  ·  " + label_count, "muted"),
            ink("─" * size, "rule"),
        ]
        lines.extend(ink(part, "ink", True) for part in welcome.wrapped(release["title"], size))
        for label, detail, command in release["changes"]:
            lines += [""]
            ref = " ".join(f"#{number}" for number in issue_numbers(release, label))
            lines.extend(ink(part, "sky", True) for part in welcome.wrapped(f"{label}  {ref}", size))
            lines.extend(welcome.wrapped(detail, size))
            lines.extend(ink(part, "mint") for part in welcome.wrapped(command, size))
    lines.extend(["", *welcome.wrapped("Copyright © 2026 Calvinware, LLC", size)])
    return welcome.frame(lines, size)


def wait_note(event):
    label = "previous wait ended after" if event["kind"] == "wait" else "waited"
    return f"{label} {event['wait_seconds']:.1f}s"


def entry(f, e):
    kind = e["kind"]
    labels = {
        "add": "Added",
        "start": "Started",
        "wait": "Blocked",
        "done": "Finished",
        "result": "Test",
        "drop": "Removed",
        "reopen": "Reopened",
        "pause": "Paused",
        "note": "Note",
    }
    text = (
        display.event_detail({k: v for k, v in e.items() if k != "session"}).removeprefix(kind).strip()
        or kind
    )
    raw_kind = kind
    if e.get("answer"):
        labels["pause"] = "Answered"
    if kind in labels:
        name = f"#{e['id']} {f.tasks[e['id']].name}" if e.get("id") else ""
        text = " · ".join(s for s in (name, e.get("outcome"), e.get("detail")) if s)
        kind = "Check-in" if e.get("check_in") else labels[kind]
        if e.get("on"):
            kind = "Waiting on " + e["on"]
        if "wait_seconds" in e:
            text += " · " + wait_note(e)
    elif kind == "correct":
        kind = "Title corrected"
        target = f"Task #{e['id']}" if e["id"] else "Issue"
        text = f"{target} · {e['previous']} → {e['title']} · {e['reason']}"
    elif e.get("native") or e.get("native_gap"):
        kind, text = "Tool", e["detail"]
    elif kind == "session":
        kind = e["action"].title()
        text = " · ".join(s for s in (e["session"], e.get("detail")) if s)
    elif kind in ("begin", "end"):
        tasks = ", ".join(f"#{i}" for i in e.get("tasks", []))
        text = " · ".join(s for s in (e["name"], e["lane"], tasks, e.get("detail")) if s)
        kind = {"ok": "Step passed", "failed": "Step failed", "stopped": "Stopped"}.get(
            e.get("outcome"), "Step started"
        )
    elif kind == "stage" and "decision" in e:
        text += f" · local review under rollout {e['decision']['rollout']}"
    item = dict(at=e["at"], kind=raw_kind, label=kind, actor=display.identity(e), text=text)
    item["origin"] = e.get("origin")
    if raw_kind in labels and e.get("id"):
        item["task_id"] = e["id"]
    return item


def web_entry(feature, event, position):
    """Expose the same history with separate display fields for the dashboard."""
    item = dict(entry(feature, event), position=position)
    if event["kind"] == "record" and event.get("topic") == withdrawals.TOPIC:
        payload = event.get("payload")
        uid = payload.get("note") if isinstance(payload, dict) else None
        if isinstance(uid, str) and re.fullmatch("[0-9a-f]{32}", uid):
            item.update(label="Note withdrawn", text="Local history updated", withdrawal=uid)
    if event["kind"] == "note" and event.get("markdown") is True:
        item["markdown"] = True
    task_id = item.get("task_id")
    if task_id:
        detail = event.get("detail", "")
        if "wait_seconds" in event:
            detail = " · ".join(filter(None, (detail, wait_note(event).capitalize())))
        item.update(
            title=f"#{task_id} {feature.tasks[task_id].name}",
            detail=detail,
            outcome=event.get("outcome"),
        )
    elif event["kind"] in ("begin", "end"):
        item.update(
            title=event["name"],
            detail=event.get("detail", ""),
            context=event["lane"],
            tasks=event.get("tasks", []),
            outcome=event.get("outcome"),
        )
    elif event["kind"] == "pr":
        item.update(
            title=event["ref"],
            url=web_url(event["ref"]),
            detail="\n\n".join(filter(None, (event.get("title"), event.get("detail")))),
            head=event.get("head"),
            tasks=event.get("tasks", []),
            outcome=event["status"],
        )
    return item


def history(f, limit, *, dashboard=False):
    require(f.key, "Unknown feature. Use dailies list.")
    require(1 <= limit <= 1000, "Choose --limit from 1 to 1000.")
    events = (
        (i, f.events[i])
        for i in reversed(range(len(f.events)))
        if f.events[i]["kind"] != "pulse" and f.events[i].get("action") != "pulse"
    )
    done, total = f.counts()
    return dict(
        key=f.key,
        title=f.title,
        project=f.project,
        done=done,
        total=total,
        delivery=f.delivery.summary(),
        entries=[web_entry(f, e, i) if dashboard else entry(f, e) for i, e in islice(events, limit)],
    )


def issue_lines(data, size):
    lines = welcome.heading(data["key"], data["project"], size)
    stage = data["delivery"]
    next_step = (
        "Delivered" if stage["finished"] else "Next · " + stage["next"] if stage["next"] else "No stages"
    )
    lines += [
        "",
        ink(cell(data["title"], size), "ink", True),
        row(ink(f"{data['done']} / {data['total']} tasks", "mint"), ink(next_step, "peach"), size),
    ]
    day = None
    for item in data["entries"]:
        stamp = datetime.fromtimestamp(item["at"])
        if stamp.date() != day:
            day = stamp.date()
            lines += ["", ink(row(day.isoformat(), "─" * max(0, size - 12), size), "sky")]
        tone = {
            "Finished": "mint",
            "Step passed": "mint",
            "Blocked": "peach",
            "Step failed": "rose",
            "stage": "mint",
        }.get(item["label"], "violet")
        left = ink(stamp.strftime("%H:%M"), "muted") + "  " + ink(item["label"].upper(), tone, True)
        lines.append(row(left, ink(item["actor"], "muted"), size))
        lines.extend("       " + part for part in textwrap.wrap(item["text"], size - 7))
    return welcome.frame(lines, size)


def show(as_json, feature=None, limit=12, *, latest=False, search=None):
    data = history(feature, limit) if feature else {"releases": product_releases(latest, search)}
    if as_json:
        print(json.dumps(data, ensure_ascii=False))
        return
    size = max(48, welcome.columns()) if not sys.stdout.isatty() else welcome.columns()
    lines = issue_lines(data, size) if feature else release_lines(size, data["releases"])
    if not sys.stdout.isatty():
        lines = [ESC.sub("", line).rstrip() for line in lines]
    welcome.print_lines(lines)
