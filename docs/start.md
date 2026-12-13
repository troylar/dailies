# Your first feature

Go from a fresh installation to a working task list, a timed test and a status report in one terminal session.

Using a coding assistant? Install Dailies 0.3.0 below, then [see your first live update](assistants.md). Check [what’s new](changelog.md) before upgrading.

## Install Dailies

Use Python 3.9 or later on macOS or Linux. The distribution is called `dailies-tracker`. It installs the `dailies` command. Choose one installation below. Use a fresh shell for practice.

### Install the published CLI

```sh
uv tool install dailies-tracker
dailies --version
dailies info
dailies demo
```

You can also use `pipx install dailies-tracker` or `python -m pip install dailies-tracker` in an activated virtual environment. For an existing installation, use `uv tool upgrade dailies-tracker`, `pipx upgrade dailies-tracker`, or `python -m pip install --upgrade dailies-tracker` in the active environment. Read the [backup instructions](recovery.md#before-an-upgrade) before using the upgraded CLI on an existing database.

### Install from a checkout or wheel

From the repository root, create a separate environment. If you received a wheel, replace the dot in the install command with its local path. Run the examples from the directory containing `examples/`.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
dailies --version
dailies info
dailies policy --help
```

Expect **0.3.0** and support for **schema 5**. Both `info` and the in-memory demo leave the normal database alone. [Back up any earlier database](recovery.md#before-an-upgrade) before running a command that opens it. In a new terminal, activate the same environment or check the executable with `command -v dailies`.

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

[Understand the numbers](progress.md) · [Customize the HTML report](reports.md)
