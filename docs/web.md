# Follow work in a browser

**0.4 development preview** · [Install the preview from a wheel or checkout](start.md#install-from-a-checkout-or-wheel). No account, agent or real project is required for this tour.

```sh
dailies web --demo
```

## Explore the demo

Start on **Team** with two sample contributors. The demo keeps time fixed at launch so the same attempts remain visible. Run `dailies web` without `--demo` for live tracking. Use **Next** and **Back**, or open the chapter selector to jump straight to a feature. **Terminal examples** explains what a developer or agent would run. Copy a command into your terminal when you want to use it. Replace sample issue keys, repository names and paths with your own. The tour uses fictional data and leaves all commands as text. Select **End tour** to restore the full project browser. **Take tour** brings the guide back.

[![Guided demo with contributor filters and a shared issue](images/web-tour.png)](images/web-tour.png)

| Stops | Try this |
| --- | --- |
| 1–4 · Plan | Compare Riley and Sam, scan the portfolio, inspect an [approved milestone](milestones.md) and open a [nested feature](hierarchy.md). |
| 5–8 · Build | Read the new scope on GH-52, inspect two [agent attempts](agents.md), compare active and paused time, and try a forecast scenario. |
| 9–12 · Verify | Switch between failing, passing and missing [Preflight](preflight.md) reports. Compare a recorded PR with [repository evidence](repository-status.md). See why a 90% review is still pending. |
| 13–15 · Deliver | Find a release waiting for QA, preview a standup and explore [reports](reports.md), [events and hooks](hooks.md). |

**Try the review decision.** On **Scored review gates**, UI-92 has a completed task plan. The required accessibility check still needs a human. An AI suggestion cannot supply that decision. See [how to define a team checklist](teams.md#verify-a-specific-revision).

[![The completed UI-92 task still has a pending human check](images/web-review.png)](images/web-review.png)

### Open the demo without a web server

To make a copy for another machine, build the standalone demo from the repository root with Dailies installed.

```sh
python -m tools.demo_html Dailies-Demo.html
```

Copy only `Dailies-Demo.html` and open it in a current browser. The file embeds the demo stories, all six views and the full tour. The sample clock stays fixed. No Python, local server, database or network connection is needed on the receiving machine.

### Explore freely

Select **End tour** for the full sidebar. Select **Help and appearance** to try dark mode or follow your operating system.

Open **Portfolio** to see task progress across your projects and issues that need attention. Select **Portal** and expand **Profile ready** to see its outstanding tasks across API-24, QA-12 and WEB-14. Expand **API-24** to see its milestone tasks and their parent groups in place. Only tasks assigned to this milestone appear. Choose **Open issue** for the complete task tree and timeline. Larger milestone task lists load 20 leaves at a time. Task completion and confirmed delivery have separate counts.

[![Portal milestones with Profile ready expanded](images/web-milestones.png)](images/web-milestones.png)

Open **Briefing** for all projects or use the project selector to narrow it. The opening count uses local midnight for existing issues and the initial plan for work started today. The briefing reports completed, added, reopened and removed open tasks. Use **Preview text** or **Copy standup**. If clipboard access is blocked, Dailies selects the text for you to copy.

[![Daily briefing with changes and issues needing attention](images/web-briefing.png)](images/web-briefing.png)

## View a team

Open **Team** in the demo to see two contributors working on the same feature. Select a person in the sidebar to focus on their published work. Expand **Verify session expiry** to inspect two reports that count once in the feature total. [Connect your team through a synced folder](team-dashboard.md)

## Follow an issue

[![Dailies web view showing a project list, the progress of GH-52, remaining tasks and timestamped work](images/web.png)](images/web.png)

On the **Issues** view, select **Publish a client update**. Six of ten tasks are complete. The dashed line shows how one extra task changed the total. The green line shows each completion. The range estimates the remaining task time from completed work. It excludes downstream review and deployment.

- Press **/** to find work by issue key, title, linked reference, project or contributor. Use **All projects** to narrow the list. The list shows up to 60 issues per page.
- Expand a task group to see its children. **Delivery** shows workflow durations and the stages still ahead. **Pull requests** shows recorded review states.
- Read the latest events alongside the tasks. **Show earlier activity** expands the timeline up to 1,000 events. For the entire history, use `dailies timeline FEATURE`.
- On a narrow screen, open the menu for the issue list or tap **Timeline** next to the task tabs.

[![Dailies on a phone in dark mode shows the selected issue, task progress and the timeline control](images/web-mobile.png){ .phone-capture }](images/web-mobile.png)

## Open your projects

Stop the demo with **Ctrl+C** in its terminal. Start the viewer in the same environment as your CLI or assistant.

```sh
dailies info
dailies web
```

The browser opens automatically. Keep the terminal running. The page checks for updates every two seconds while visible. Time-based status changes refresh within 30 seconds. Try adding a note to an existing issue in another terminal.

```sh
dailies note APP-42 "Review ready"
```

Replace `APP-42` with your own issue key. If the list is empty, check that both terminals use the same `DAILIES_DB`. A missing database stays empty until you [create your first plan](start.md#track-a-real-change). If the schema differs, [check the upgrade instructions](recovery.md#before-an-upgrade). The viewer opens existing databases read-only.

## Follow agent activity

Open **Agents** to see reported workflow attempts from the past hour. Choose a wider window, select a project, or search by issue, link, or contributor. Select a lane to see its attempts, their results, and who reported them. **Open issue** opens the associated task tree and timeline.

[![Overlapping workflow lanes and a failed unit-test retry](images/web-activity.png)](images/web-activity.png)

The chart uses the existing workflow timers. **Reported step time** adds the plotted intervals. **Elapsed with activity** counts overlapping intervals once. A pause or missing heartbeat can leave a gap. Workflow results and task completion are tracked separately.

Use `dailies begin`, `dailies pulse`, and `dailies end`, or wrap a command with `dailies time`. The chart displays up to eight recent issues per page, four lanes per issue, and the latest twelve attempts per lane. The issue timeline has the remaining history. The agent activity view is the first piece of the 0.5 design in this development build.

## Estimate remaining effort

Open **Forecast** and select an issue from the work list. In the demo, select **Launch checks**, open **REL-17**, then choose **Suppose the hold clears**. The scenario reads the same local records and makes no changes to the issue.

[![A forecast based on ten completed sample runs, conditional on the test environment recovering](images/web-forecast.png)](images/web-forecast.png)

The view checks up to 60 recent issue summaries in the same project. A sample must use the same declared lane and step sequence, the same recorded policy digest, and the same outstanding task and test counts at the checkpoint. Each completed issue supplies at most one sample. Pauses and time without a recorded step do not add to active effort. Recorded retries contribute to effort. Incomplete or stopped histories are excluded.

The estimate uses ten qualifying samples. P50 is the fifth shortest remaining duration, and P80 is the eighth. Open **Estimate evidence** to see the sample issues. If work is paused, stale, running in parallel, or lacks comparable history, the view explains why it cannot show a range. The delivery section stays separate from active workflow effort. The existing per-issue CLI estimates keep their original method.

## Trace an issue to its parent feature

Filter the demo to **Platform** and open **PORTAL-200**, then choose **Hierarchy**. Open **Authentication and recovery** to follow its child issues, including **SEC-18** from the Security project. The total includes tasks on the selected feature and every descendant. [Organize linked issues](hierarchy.md)

## Check a branch before pushing

In the demo, select **Platform**, open **API-142**, then select **Preflight**. The team requires 95% coverage on changed executable lines and a passing unit suite. Open **Inspect reported uncovered lines** to see where coverage is missing. Switch to **WEB-87** to see a passing report or **DATA-33** to see what the dashboard looks like before anyone submits evidence.

[Set team standards and import results](preflight.md)

## Inspect repository evidence

Open **Repositories** on a selected issue to compare reported source and target revisions, review evidence, and checks. In the demo, **GH-52** has two reported changes. One source is offline, so its last available observation is labeled with its timestamp. [Import an observation](repository-status.md)

## Change appearance

Open **Help and appearance** in the header and choose **System**, **Light** or **Dark**. System follows your device setting. The browser remembers your choice for the same address and port.

[![Portal milestones in dark mode](images/web-dark.png)](images/web-dark.png)

## Choose a port

```sh
dailies web --no-open --port 8765
```

Open the printed URL on this computer. Omit `--port` to choose an available port. Dailies binds to `127.0.0.1` and serves the page and its assets locally. Anyone with local access to that port can read the displayed work. Stop the server with **Ctrl+C** when you finish. The demo uses an isolated temporary database.

## Web performance

The issue list loads up to 60 rows at a time. The browser keeps the existing list when a refresh produces the same rows. Unchanged requests return an empty 304 response. The milestone view reuses the latest project’s task projection and replays only changed issues during the same local day.

Run `python -B check_scale.py` from the checkout. The fixture exercises 1,000 issues, 100,000 tasks and more than 280,000 events. It verifies live changes, page and payload limits for the fixture, and reports cold response times and the 95th percentile of update times, including workflow lanes. These measurements cover the local API.
