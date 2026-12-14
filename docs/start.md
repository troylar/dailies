# Your first feature

Go from a fresh installation to a working task list, a timed test and a status report in one terminal session.

For the full guided demo, install the preview below. To track work in a real project, [connect an assistant](assistants.md) or follow the terminal exercise on this page.

## Install Dailies

Use Python 3.11 or later on macOS or Linux. The distribution is called `dailies-tracker`. It installs the `dailies` command. Choose one installation below. Use a fresh shell for practice.

Run `python3 --version` before installing. If it reports a version below 3.11, install a newer Python and create a fresh virtual environment with that interpreter. An existing virtual environment keeps its original Python version.

### Install from a checkout or wheel

For the complete tour, open a terminal in the preview checkout or unpack the pilot kit and open its folder. Create an isolated environment.

```sh
python3 -m venv .venv
source .venv/bin/activate
```

**Pilot kit** · Run this in the directory containing the wheel.

```sh
python -m pip install ./dailies_tracker-0.4.0.dev0-py3-none-any.whl
```

**Source checkout** · If you have the preview source instead, run `python -m pip install .` at its root. Use the same installation in every terminal.

```sh
dailies info --json
dailies web --demo
```

Expect version **0.4.0.dev0**, supported schema **6** and a null schema on a new machine. No database initialization is required. Your first plan creates it. The [15-stop demo](web.md#explore-the-demo) starts on Team and keeps sample work separate. Stop it with **Ctrl+C**.

### Install the published CLI

For the terminal experience you can use `uv tool install dailies-tracker`, `pipx install dailies-tracker` or `python -m pip install dailies-tracker` in an active virtual environment. The **0.3.0** release uses schema **5**. It lacks the preview web tour, team sharing, hierarchy, repository refresh and Preflight. Run `command -v dailies` and `dailies info` to check which client you have. For existing data see [backup and recovery](recovery.md#before-an-upgrade).

The walkthroughs use the `python` command. If only `python3` is available, use it in the examples or activate a virtual environment.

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
