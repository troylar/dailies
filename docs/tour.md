# Tour the dashboard

Run `dailies demo` in a terminal, then press the number shown beside any view. Each image opens at full resolution.

**Move around.** Press **Tab** to cycle through features and **j** or **k** to scroll. Use **g** for the top and **G** for the bottom. Press **q** to quit. A wide terminal places the task tree next to the burndown chart. A pipe or `--once` produces a text snapshot.

## 1 · Tasks

Start with the work that remains. Riley is working on **Reject stale drafts**. The three tasks under **Verify with client** have yet to start. The plus sign in the burndown marks a scope change.

[![Task tree, remaining work, burndown chart and two pull requests](images/show.png)](images/show.png)

**Try it.** Add the four open tasks. Then compare that count with the workflow position and delivery stage. [How Dailies counts tasks](progress.md).

## 2 · Steps

Check the active step, elapsed time and previous attempts. Planning and implementation have ended. Unit tests are running against tasks 8 and 13. One run can cover more than one task.

[![The factory workflow is on step three of five, six minutes into unit tests](images/activity.png)](images/activity.png)

## 3 · Today

Answer “How much changed?” Nine open tasks at the start, plus one added, minus six finished, leaves four. Of five elapsed hours, fifty minutes were paused.

[![Daily report showing six completed tasks, one added task and a fifty-minute pause](images/today.png)](images/today.png)

## 4 · Timeline

Trace the change to its source. Read the newest entries first to see who started testing and when implementation was confirmed. Scroll down to find the earlier handoff.

[![Timestamped events including the start of tests and confirmation of implementation](images/timeline.png)](images/timeline.png)

## 5 · Pull requests

The web change merged. The API change is still a draft. Ask about the draft before promising a release. For an overview across your selection, press **0**, then **5**.

[![The API pull request is a draft while the web pull request has merged](images/prs.png)](images/prs.png)

## 7 · Delivery

Only planning and implementation have been confirmed. Unit tests are next. A team profile can also require evidence for the review stage. [Configure a review](teams.md).

[![Two of six stages confirmed with unit tests next](images/delivery.png)](images/delivery.png)

Managed projects in the development preview also show the rollout number and any hold above the checks. [See a completed review with a newly blocked release](policies.md).

## 8 · Sessions

Follow work between people and agents. The design session passed its context to the build session. The API session ran separately. [Record a handoff](agents.md).

[![Session history for design, build and API work](images/sessions.png)](images/sessions.png)

## 0 · Portfolio

Zoom out to all six sample features. Each issue retains its own task totals, owners and current activity. In your own database use `dailies watch --project Portal --project Dispatch` to limit this view.

[![Portfolio of six features across two projects](images/board.png)](images/board.png)

## 6 · Attention

Find the next intervention. The address test failed, QA is waiting for an environment, and the navigation change needs someone to claim a handoff. Attention clears the focused feature. Press **Tab** to select one again.

[![Attention queue with actionable reasons and elapsed time](images/attention.png)](images/attention.png)

To organize tasks across issues by outcome, try the separate [project milestone view](milestones.md).

These captures use the same dashboard renderer as the CLI, a fixed demo clock and a 114-column viewport. Your times, estimates and visible rows will vary. [Refresh the screenshots](maintainers.md).
