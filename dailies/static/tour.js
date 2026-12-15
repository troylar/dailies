"use strict";

// Only the demo can activate these chapters. Commands are inert, illustrative text.
const chapters = [
  {
    id: "team", label: "Team dashboard", view: "team",
    title: "How much is left?",
    story: "Riley is preparing keyboard navigation for the Portal pilot. Sam is retesting expired links and waiting for the QA environment. They both published the session-expiry issue. The team view counts the shared work once.",
    try: "Expand Verify session expiry. The two reports count once. Filter by person below.",
    cli: "dailies share --project Portal --as Riley --folder DIR\ndailies web --team-folder DIR",
    detail: "Each person keeps a separate local tracker. Only selected projects are published. Use a dedicated synced folder. A stale report is marked after 24 hours."
  },
  {
    id: "portfolio", label: "Portfolio", view: "portfolio",
    title: "Where does work need help?",
    story: "The portfolio groups issues by project. A nearly finished project can still have a blocked release.",
    try: "Compare the unfinished work across projects. Open Portal for a closer look.",
    cli: "dailies list --json\ndailies attention\ndailies watch",
    detail: "In the terminal use 0 for the issue list, 1 for tasks, 2 for activity, 3 for today and 4 for the log. Use 5 for PRs, 6 for attention, 7 for delivery and 8 for sessions."
  },
  {
    id: "milestones", label: "Milestones", view: "portfolio", project: "Portal", milestone: "profile", taskIssue: "API-24",
    title: "What would we show a client?",
    story: "Profile ready groups specific tasks across three issues. Five tasks define the outcome. Three are finished.",
    try: "Inspect API-24 and the work waiting for a test inbox.",
    cli: "dailies milestones show Portal --json\ndailies milestones export Portal",
    detail: "An assistant can propose a YAML plan. Review the draft diff and approve the exact revision before applying it. Tasks retain their history."
  },
  {
    id: "hierarchy", label: "Feature hierarchy", issue: "PORTAL-200", project: "Platform", tab: "Hierarchy",
    title: "Which issues belong together?",
    story: "Twenty-eight pilot accounts need self-service recovery. Support raised the problem after customers got stuck on expired links. Platform owns recovery, while Security needs audit evidence before the pilot can expand.",
    try: "Expand Authentication and recovery. Open SEC-18 to see which checks passed and what Security is still investigating.",
    cli: "dailies hierarchy PORTAL-200 --json\ndailies hierarchy SEC-18 --under AUTH-SLICE",
    detail: "Use a Jira or GitHub issue URL or a shared dailies:slug for the same work across trackers. Use children when the work is distinct."
  },
  {
    id: "tasks", label: "Tasks and scope", issue: "GH-52",
    title: "Why is the finish line moving?",
    story: "The plan started with nine tasks. Reject stale drafts was added during implementation. Six of ten tasks are complete.",
    try: "Expand Draft the update. Follow the change in scope on the chart and the timestamped timeline.",
    cli: "dailies show GH-52 --json\ndailies changelog GH-52 --limit 8\ndailies timeline GH-52",
    detail: "Tasks nest under groups and other tasks. Only leaves count. Use notes to explain decisions and record a separate result for each test task."
  },
  {
    id: "agents", label: "Assistants and handoffs", view: "activity",
    title: "Who is working on what?",
    story: "An assistant session tracks a process. Each agent reports its own workflow steps. One step can cover several tasks.",
    try: "Open the API-24 attempts. The failed run and the retry each have their own duration.",
    cli: "dailies init codex --dry-run\ndailies init codex\ndailies init codex --check\ndailies run API-24 codex",
    detail: "Choose claude, opencode, codex, kiro or copilot. Ask the assistant to use the Dailies skill. End timers and release claims before a handoff. The launcher records process boundaries only."
  },
  {
    id: "time", label: "Timing and pauses", issue: "GH-52", tab: "Delivery",
    title: "Where did the time go?",
    story: "Compare elapsed, active and paused time. The factory workflow is running unit tests while four tasks remain.",
    try: "Look below the delivery stages for the individual steps and their durations.",
    cli: "dailies time GH-52 unit-tests -- python -m unittest\ndailies activity GH-52 --json\ndailies sessions GH-52 --json",
    detail: "Use begin and end for manual steps, or time for an actual command. Record the test result separately. Pause one task when switching focus. Pausing the whole issue affects everyone working on it."
  },
  {
    id: "forecast", label: "Remaining effort", view: "forecast", issue: "REL-17", project: "Launch checks",
    title: "When could we finish?",
    story: "The test environment is down. Ten earlier runs can help estimate the effort once it comes back.",
    try: "Try the scenario, then inspect the historical runs behind the range.",
    cli: "dailies activity REL-17 --json\ndailies attention REL-17",
    detail: "The range measures remaining work. Waiting for an environment, approval or deployment can move the delivery date."
  },
  {
    id: "preflight", label: "Coverage and Preflight", issue: "API-142", project: "Platform", tab: "Preflight",
    title: "Is this ready to push?",
    story: "Support reported expired links looping back to sign-in. API-142 returns a fresh link, but one path still accepts the old token during a parallel reset. The branch has two failed tests and covers 46 of 50 changed lines against a 95% minimum.",
    try: "Inspect the uncovered lines. WEB-87 has a passing keyboard-navigation receipt. DATA-33 is waiting on the synthetic tenant fixture needed to produce its first receipt.",
    cli: "dailies preflight API-142 --json\ndailies preflight API-142 --from receipt.yaml\ndailies preflight API-142 --worktree . --repository github.com/example/portal --json",
    detail: "Import measured JUnit and coverage reports against the tested head and target. Replace receipt.yaml with your evidence file and use your checkout path to check its revisions. Confirm hosted CI separately."
  },
  {
    id: "pulls", label: "Pull requests", issue: "GH-52", tab: "Pull requests",
    title: "Did all the code land?",
    story: "The web change merged while the API change is still a draft. Both contribute to the same issue.",
    try: "Compare the two repositories and check which tasks each change covers.",
    cli: "dailies prs GH-52 --json\ndailies pr --help",
    detail: "Record observed changes with the full head hash. A new head clears earlier review evidence for that pull request."
  },
  {
    id: "repositories", label: "Repository checks", issue: "GH-52", tab: "Repositories",
    title: "Is the evidence current?",
    story: "GitHub and Bitbucket Data Center observations show exact branches and revisions. One review belongs to a previous head.",
    try: "Find the older review and the last known Bitbucket result. Check the observation time before relying on either.",
    cli: "dailies repo GH-52 --json\ndailies repo GH-52 --github 'example/portal#14'\ndailies repo GH-52 --bitbucket-dc 'PROJ/portal#14'",
    detail: "The refresh commands use example repositories. For a real PR, supply its identity and configure read access. Use file import for Bitbucket Cloud or other recorded observations. The tour uses sample data."
  },
  {
    id: "review", label: "Scored review gates", issue: "UI-92", project: "Portal", tab: "Delivery",
    title: "Why is 90% still blocked?",
    story: "Support can now search for a pilot case by keyboard. The automated tests and code review earned 90 points. A reviewer still needs to try the focus behavior with assistive technology and record the final 10-point accessibility decision.",
    try: "Find the missing 10 points. The AI recommendation is advisory.",
    cli: "dailies gate UI-92 --json\ndailies delivery UI-92 --json\ndailies policy --help",
    detail: "YAML profiles define weights, required sources and stages. Signed team policies support preview, rollout and rollback. A local decision records evidence. Your repository controls merging."
  },
  {
    id: "release", label: "Release and blockers", issue: "OPS-08", project: "Dispatch", tab: "Delivery",
    title: "What is holding up release?",
    story: "Sam verified the Dispatch packages, including the rollback build. A staging database refresh blocks the rehearsal. Support is holding the pilot window until QA can check the recovered environment.",
    try: "Check the wait reason and compare it with the latest activity in the timeline.",
    cli: "dailies delivery OPS-08 --json\ndailies attention OPS-08",
    detail: "You can resume a wait, confirm a stage with evidence or reopen a stage. Reopening a stage resets the later ones while preserving the timeline."
  },
  {
    id: "briefing", label: "Daily briefing", view: "briefing", project: "Portal",
    title: "What happened while I was away?",
    story: "The briefing compares the opening plan with the latest work. Change the time window to catch up on finished tasks, added scope and outstanding decisions.",
    try: "Switch to the last seven days, then preview the standup text for that window.",
    cli: "dailies briefing --project Portal --days 7 --json\ndailies publish GH-52 --demo -o update.html\ndailies publish GH-52 --demo -o update.md",
    detail: "You can use a template to publish an issue as HTML or Markdown. Choose an output folder and audience explicitly. The demo report command creates a sample file when run in your own terminal."
  },
  {
    id: "tools", label: "Events and local setup", issue: "GH-52",
    title: "Make it your own",
    story: "The timeline is a human view of work. Programs can read versioned JSON Lines, record observations and consume events through named hooks.",
    try: "Open the terminal examples. End the tour to explore freely, or launch dailies web without --demo for your own tracker.",
    cli: "dailies info --json\ndailies events --feature GH-52 --limit 5\ndailies hook --help\ndailies backup --help\ndailies restore --help\ndailies changelog",
    detail: "The demo is isolated from your database. These issue examples assume matching work in your own tracker. A hook runs a local program. Review its destination and the fields it receives. Keep backups private."
  }
];
