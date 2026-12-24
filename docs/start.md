# Your first feature

Go from a fresh installation to a working task list, a timed test and a status report in one terminal session.

For the guided demo, install Dailies and open the web view. To track work in a real project, [connect an assistant](assistants.md) or follow the terminal exercise on this page.

## Install Dailies

Use Python 3.11 or later on macOS, Linux or [Windows](#use-dailies-on-windows). The distribution is called `dailies-tracker`. It installs the `dailies` command. Choose one installation below. Use a fresh shell for practice.

Run `python3 --version` before installing. If it reports a version below 3.11, install a newer Python and create a fresh virtual environment with that interpreter. An existing virtual environment keeps its original Python version.

### Install from a checkout or wheel

If you have a source checkout or a local release wheel, open a terminal in its folder. Create an isolated environment.

```sh
python3 -m venv .venv
source .venv/bin/activate
```

**Local wheel** · Substitute the filename you downloaded. This example uses 0.6.0.

```sh
python -m pip install ./dailies_tracker-0.6.0-py3-none-any.whl
```

**Source checkout** · If you have the source checkout, run `python -m pip install .` at its root. Use the same installation in every terminal.

```sh
dailies info --json
dailies web --demo
```

Check the installed version with `dailies --version`. A checkout reports the version in its `pyproject.toml`. Dailies 0.4 to 0.6 expect supported schema **6** and a null schema on a new machine. No database initialization is required. Your first plan creates it. The [15-stop demo](web.md#explore-the-demo) starts on Team and keeps sample work separate. Stop it with **Ctrl+C**.

### Install the published CLI

Install from PyPI with `uv tool install dailies-tracker`, `pipx install dailies-tracker` or `python -m pip install dailies-tracker` in an active virtual environment. Check your version first. PyPI may lag behind a tag or preview. Use `dailies demo` for the terminal or `dailies web --demo` on 0.4 and later. Coming from 0.5.0? [Follow the short upgrade](recovery.md#upgrade-from-05). Coming from 0.3.0? [Back up and migrate your store](recovery.md#upgrade-from-03) before starting the dashboard. Run `command -v dailies` and `dailies info` to check which client you have. For existing data see [backup and recovery](recovery.md#before-an-upgrade).

The walkthroughs use the `python` command. If only `python3` is available, use it in the examples or activate a virtual environment.

### Use Dailies on Windows

In PowerShell, check that Python is 3.11 or later, then install in an environment of its own.

```powershell
py --version
py -m venv $HOME\dailies-env
& $HOME\dailies-env\Scripts\Activate.ps1
python -m pip install dailies-tracker
dailies web --demo
```

If pip reports **No matching distribution found**, look at two things. An older Python cannot use this version. A company package index may not carry it yet: `python -m pip config list` shows which index pip asks, and whoever runs that index can add `dailies-tracker`.

If PowerShell does not allow `Activate.ps1`, run `$HOME\dailies-env\Scripts\dailies.exe` by its full path.

Tracking, the web page, assistants, Git hooks and team sync through a shared folder work as on other systems. These parts differ:

- `dailies web` stays in its window. The background commands `dailies web start`, `status` and `stop` need macOS or Linux.
- `dailies watch` and `dailies demo` print one view instead of refreshing.
- `dailies storage` shows file sizes, without the space they take on the disk or a daily record.
- Private signing keys, protected vaults and running a shared server need macOS or Linux.

Output that goes to a file, a pipe or an assistant is UTF-8. Set `PYTHONIOENCODING` to choose another encoding. Windows PowerShell 5 reads piped output in an older encoding, so run `[Console]::OutputEncoding = [Text.Encoding]::UTF8` first if accents look wrong there.

## Check for updates

`dailies changelog --latest` describes the installed build offline. `dailies update` asks PyPI for the latest stable version with a non-yanked wheel. A preview can be ahead of PyPI. A stable build replaces a preview with the same version number once available.

```sh
dailies --version
dailies changelog --search wait
dailies update
```

For scripts, `dailies update --json` returns `installed`, `latest`, `checked` (Unix seconds) `status` and `skills` (one entry per skill path with installed and bundled versions and status). Expect `current`, `ahead` or `available`. An unavailable check returns `unavailable` and exit 1. These checks leave the tracker untouched.

### Install a newer stable build

1. Verify `command -v dailies` and `dailies info --json` in a terminal outside the assistant. Stop dashboards, agents, hooks and other writers. If several stores are in use, [back each one up](recovery.md#before-an-upgrade).
2. Only when an update is available, run `dailies update --apply VERSION` with the **exact version** shown. It checks PyPI again, rejects stale choices and snapshots an existing selected database beside it as `NAME.before-VERSION-TIMESTAMP.bak`. A failed backup stops installation.
3. Dailies invokes the matching uv tool installation or the active virtual environment's pip. For pipx use `pipx upgrade dailies-tracker`. For system packages, custom pins or a source checkout use the original installer. Back up manually before those paths.
4. The new updater checks and refreshes recognized older personal skills. For the first upgrade from 0.5.0 or earlier, external installers or a retry, run `dailies update --skills` after installation. [Refresh project copies separately](assistants.md#upgrade-assistant-skills). Verify the version and schema again. [Check skill copies and native hooks](assistants.md#use-the-skill-across-projects), then restart the dashboard and clients. If you need to recover, [rehearse on a separate path](recovery.md#rehearse-on-a-new-path). Keep older clients away from upgraded stores.

## Try the demo without writing data

Run `dailies demo` to open the sample project.

Look for **6 of 10 tasks done** and **4 left**. Press **3** to see the scope change, **7** for delivery and **6** to see what needs attention across all projects. Press **q** to quit.

[![Attention includes a failed address test, a stale session, a review, a QA wait and a handoff](images/attention.png)](images/attention.png)

The demo uses an in-memory database. It resets on exit. In a noninteractive shell, `dailies demo --once` prints a single report. [Explore every view](tour.md).

## Track a real change

Try a small local exercise. Use a fresh shell in the repository with the environment active. The following setup keeps the exercise separate from your usual work.

```sh
workdir="$(mktemp -d)"
export DAILIES_DB="$workdir/practice.db"
unset DAILIES_TEAM DAILIES_CONFIG DAILIES_LANE
```

For ongoing work, start a new shell and leave `DAILIES_DB` unset to use the default local file. Leave this shell open while you follow along.

### Group related issues

<!-- walkthrough -->
```sh
dailies plan APP-42 "Normalize display names" --project Portal --ref APP-42
dailies link APP-42 API-18
dailies add APP-42 "Choose a normalization rule" --group "Display names"
dailies add APP-42 "Verify surrounding spaces" --parent 1 --test
dailies show APP-42
```

The two references point to one feature. Dailies stores them as labels. The task group gets ID **1**, the decision gets **2** and the test gets **3**. Only the two leaves count toward progress. Use the IDs your own commands return. In a terminal Dailies labels the group and task separately, then suggests a command using the new task ID. Piped output and `--json` stay suitable for scripts.

Use `--group` to organize one feature. The older `--milestone` flag still creates a group. [Project milestones](milestones.md) are separate outcomes that can combine tasks from several features.

### Record the decision

<!-- walkthrough -->
```sh
dailies start APP-42 2
dailies note APP-42 "Keep interior spaces and trim the ends." --task 2
dailies done APP-42 2 "Use Python str.strip()"
dailies show APP-42
```

Look for **1 of 2** tasks complete. To see changes live while you work, run `dailies watch APP-42` in a second terminal with the same environment and absolute database path. Run `dailies info` in both terminals to compare paths.

### Time a test and record its result

<!-- walkthrough -->
```sh
dailies start APP-42 3
dailies time APP-42 unit-tests --task 3 -- python -c "assert '  Jo Lee  '.strip() == 'Jo Lee'"
dailies activity APP-42
```

The timer reports the command’s outcome. The test task stays open until you record the result. After confirming that the assertion passed, run the next block. If it failed, use `dailies result APP-42 3 fail "Unexpected display name"` and investigate before retrying.

<!-- walkthrough -->
```sh
dailies result APP-42 3 pass "Outer spaces removed and inner space preserved"
dailies today APP-42
dailies publish APP-42 -o "$workdir/update.html"
```

Open the printed HTML path. You have **2 of 2** tasks complete and no delivery stages configured. That answers the task question. A team that tracks releases separately can [define delivery stages](teams.md).

## Continue tomorrow

Resume regular work with `dailies list`. Use `dailies attention` to find unfinished reviews or blockers. The practice history remains in the temporary directory until your system cleans it up. Close the exercise shell to restore your normal environment.

[Follow a working day](working-day.md) · [Understand the numbers](progress.md) · [Customize the HTML report](reports.md)

## Formatted notes

In the preview, start with **Now** in an empty local workspace. Open a second terminal in the same environment and use your own key in place of APP-42. Run `dailies plan APP-42 "Invite a user" --project Portal`, then `dailies add APP-42 "Draft invitation"` and `dailies start APP-42 1` for the new task. Check the task number before starting an existing task. You can work without assistant setup or publishing.

Use `dailies note APP-42 '**Next** Review the invite' --markdown` to emphasize a next step. To enter several lines, run `dailies note APP-42 - --markdown --task 1`, type the following, then press Enter and Ctrl+D on macOS or Linux.

```text
## Review
- **Ready** for an accessibility check
- Verify the `invite` command
```

In the timeline, focus **Read full update** and press Enter to expand. The web view supports these four forms. Inline code uses a theme-aware color in both light and dark mode. Images, links, HTML and checkbox markers remain text. A checkmark in a note never completes a task. The CLI and copied text preserve the original syntax. Older notes and new notes without `--markdown` stay literal.

Use printable characters and line breaks, up to 8,192 characters and 128 lines including a trailing blank line. Use `NO_COLOR=1 dailies changelog APP-42` for a plain terminal history. Run `dailies changelog --latest` for product news and `dailies init --all --check` to inspect project skills without installing them.

### What counts as recent work?

When you check an issue and nothing has changed, skip the update or record a routine check with `dailies note APP-42 "Reviewed without changes" --check-in`. A check-in, timer heartbeat or description edit stays in the history without moving older work up the default list or restarting the 24-hour idle reminder. Use an ordinary note for a decision or a new result.

The timestamps in `dailies list` and `dailies watch` follow the last meaningful change, just like **Recent changes** on the web. For example, checking yesterday’s issue after updating today’s work leaves today’s work first. Events at the same time are ordered by their recording sequence, newest first. Explicit roadmap, priority and date sorts still use their own fields.

In `dailies list --json`, use `change_at` when present and fall back to `updated` for the last meaningful change. The raw `updated` value always records the latest event, including routine checks. Personal pins apply to the lists in the web view.
