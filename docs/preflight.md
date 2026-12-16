# Preflight before pushing

Open **Preflight** on an issue to see the team standard, the last reported results and the checks still outstanding. One issue can have reports from multiple branches and repositories, including GitHub and Bitbucket Data Center.

[![Dailies Preflight showing coverage and two outstanding requirements](images/web-preflight.png)](images/web-preflight.png)

## When the dashboard changes

| Trigger | Who sends the update | Mechanism |
| --- | --- | --- |
| An issue is planned or its scope changes | Developer or coding agent | Add or update the issue’s tasks. Mark independently verifiable requirements as test tasks. |
| A criterion is verified | Developer, agent or test runner | Run `dailies result FEATURE TASK pass "evidence reference"` or record `fail`. This updates the task’s recorded test result. |
| A test or coverage run finishes | Local task, agent workflow or CI script with access to the tracker | Run `dailies preflight FEATURE --from FILE` and supply the tool output in the receipt or via the report flags. |
| A developer switches issues | Developer | Select the next issue in the sidebar. The Preflight tab stays selected and shows that issue’s reports. |
| A branch or its target moves | Developer, agent, CI or an optional Git hook | Check the current worktree with `--worktree`. Capture and import fresh evidence for the new revisions. |
| A team standard changes | Team lead or policy maintainer | Update the shared profile and, for managed teams, sign and apply the next rollout. |
| A push starts hosted CI | GitHub or the CI service used by Bitbucket Data Center | Run checks against the pushed commit. Refresh a linked PR explicitly to bring back provider status. |

The local web app checks its SQLite-backed API every two seconds while visible. A hosted runner needs access to the tracker to record data there. For a developer’s standalone database, use the provider’s status refresh or bring the saved artifact back and import it locally.

Preflight saves each import in the issue timeline. It displays the latest report per branch and target plus the target coverage comparison. Historical charts across runs are a separate feature. Such charts can compare equivalent suites and instrumentation scopes, and use recorded durations to track changes in test speed.

## Set the standard

Add `preflight` to a team profile alongside its delivery stages and review rules. Use `required` for a blocking rule, `advisory` for a visible recommendation and `disabled` to turn a rule off.

```yaml
version: 1
teams:
  platform:
    revision: "7"
    stages: [build, review, release]
    preflight:
      changed_lines: {mode: required, minimum: 95}
      repository_lines: {mode: required, no_regression: true}
      repository_branches: {mode: advisory, minimum: 85}
      unit_tests: {mode: required}
      code_style: {mode: required}
      commit_references: {mode: required}
    review:
      stage: review
      checks:
        hosted-tests: {source: ci, weight: 60}
        code-review: {source: human, weight: 40}
```

Coverage rules accept integer percentages from 0 to 100. Repository scopes can also require no regression against the target baseline. `unit_tests` requires at least one executed test and zero failures, including test errors. Skips are shown separately. Other rule names belong to your team. Report a pass or fail after running the relevant tool or completing the checklist. Named checks work for lint, integration tests, issue references and documentation requirements.

Managed projects distribute Preflight rules through their existing signed rollout. An organization baseline can require specific rules, retain a no-regression requirement and set a minimum threshold. A new rollout requires a receipt for that rollout. [Manage team policies](rollouts.md)

## Record test and coverage evidence

Read the effective policy digest and rollout with `dailies preflight APP-42 --json`. The `policy` object goes into the receipt. Use UTC or include an offset in `observed_at`. Use the actual commit tested and the intended target, which can be a release branch.

```yaml
version: 1
repository: github.com/example/portal
branch: feat/sign-in
head: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
target_ref: refs/remotes/origin/main
target: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
observed_at: "2026-12-14T14:30:00Z"
policy:
  digest: "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
  rollout: null
coverage:
  changed_lines: {head: [46, 50], scope: Unit suite}
  repository_lines: {head: [842, 1000], target: [839, 1000], scope: Unit suite}
tests: {passed: 342, failed: 2, skipped: 0, duration_ms: 102000}
checks: {code_style: pass, commit_references: pass}
uncovered:
  - [src/auth/session.py, 48]
  - [src/auth/token.py, 93]
```

Coverage values are `[covered, total]` pairs. Include a target measurement only if it uses the same suite and instrumentation settings on the named target revision. A complete `[0, 0]` changed-line result records a change with no executable lines. Omit the metric if the changed files were not fully measured. Include up to 50 specific uncovered locations.

```sh
dailies preflight APP-42 --from receipt.yaml --json
```

For Python, run the same coverage.py suite against the head and the target, then export each as JSON. For `--coverage-json`, remove the `coverage` and `uncovered` fields from the receipt. For `--junit-xml`, remove the `tests` field. Keep generated reports outside the checkout or in ignored paths. Use Git-root-relative paths in coverage.py reports.

```sh
dailies preflight APP-42 --from receipt.yaml \
  --coverage-json /tmp/head-coverage.json \
  --baseline-json /tmp/target-coverage.json --scope 'Unit suite' \
  --junit-xml /tmp/junit.xml \
  --worktree . --repository github.com/example/portal --json
```

Changed-line coverage uses the Git diff from the merge base to the exact head. If a changed file is absent from the coverage.py report, Preflight leaves the changed-line measurement open. Tooling for other languages can import the same normalized receipt. The reporter supplies the measurement provenance, including which commit produced each artifact.

## Bind a receipt to a pull request

Before a PR exists, use an ordinary branch receipt. Once a PR is available, record its full head and bind the next import to it.

```sh
dailies pr APP-42 'example/portal#14' open --head "$HEAD_SHA"
dailies preflight APP-42 --from receipt.yaml --pr 'example/portal#14'
```

For github.com use the owner and repository. For other hosts record the same qualified reference in both commands, for example `git.example.org/bitbucket/WEB/portal#14`. The receipt repository and recorded PR head must match. A receipt can also carry the normalized `pr` directly. Keep unbound results separate. Multiple matching check sets leave the push decision unresolved.

A changed head, closed or merged PR invalidates linked readiness. If repository observations exist for this PR, stale, conflicting or unavailable data and branch or revision differences also put readiness on hold. Without a provider observation only the locally recorded PR is compared. Refresh provider state explicitly. An unbound receipt makes no claim about a PR.

**Reported results** come from the submitted receipt. **Checkout matched** means a current CLI invocation verified the clean branch and local revisions against that receipt for the repository name you supplied. It does not authenticate the reporter or establish that tests ran. The web view never inspects your checkout. When a receipt is on hold, **Stale evidence** means the check no longer establishes readiness. Read the reason above the checks. For example, a new PR head needs a fresh receipt for that commit. The separate review checklist is evaluated for each reported PR head and required source. It adds no tasks to the plan.

## Check the current checkout

```sh
dailies preflight APP-42 --worktree . \
  --repository github.com/example/portal --json
```

This exits zero when exactly one matching check set passes for the clean branch, local HEAD, target ref and active policy. A dirty worktree, moved commit, different policy, missing measurement or conflicting report keeps readiness open. Use the same command in an opt-in local script or Git hook. Refresh remote-tracking refs through your usual Git workflow before checking. The dashboard shows the time and revisions of the most recent report for each branch and target.

Configure CI to generate its own results for the commit it checks. The [PR review gate](teams.md#verify-a-specific-revision) records hosted CI and human approval after the change is pushed.
