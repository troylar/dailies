# Working on Dailies

Claude, Codex and human contributors use the same acceptance criteria and checks.
Keep this file authoritative. CLAUDE.md imports it. Read [CONTRIBUTING.md](CONTRIBUTING.md)
for setup, module boundaries and the [commit policy](CONTRIBUTING.md#link-every-commit-to-an-issue).

## Before editing

1. Search [the issue tracker](https://github.com/troylar/dailies/issues). Reuse the matching issue or open one for each distinct change. Record the outcome, exclusions and observable acceptance tests. If tracking is unavailable, report it before committing. Include `Refs #NUMBER` with the actual issue in **every** commit, including fixes, merges and reverts.
2. Agree on the target branch and base SHA, owner, files and interfaces. Use a clean separate checkout and branch per writer. Inspect existing changes and preserve them. A stacked change targets its actual parent. Assign one integrator for shared schemas, CLI routes, web entry points, version files and generated output. Parallelize independent modules and fixtures. Stop and coordinate overlapping edits.
3. When tracking work locally, use the installed CLI to check `dailies info --json` and confirm the database and schema before writing. Check the issue first. Record the source, task starts, meaningful progress, waits with owner and next action, and outcomes. Keep timed runs separate from test evidence. Never invent earlier timings. Keep the user's installed tools, profiles and store separate from preview builds.

## Define the result before writing code

Use the [feature brief](.github/ISSUE_TEMPLATE/feature.md) in the existing issue, including when creating it through an API. Pin a reference and concrete examples before choosing an implementation. For a small fix, a failing example and the intended correction suffice. If two plausible designs would change what the user sees, resolve the difference with the owner first. Never silently replace the reference with the implementation's own output.

### Product and interface

- Read [DESIGN.md](DESIGN.md) before you add or change a screen, a message or a page that Dailies writes. It is the whole design: what the owner decided, exact colors and fonts for light and dark, what goes where, status shapes and words, do and don't examples, phones, and what changes with ten times more on the page. `tools/design-example.html` is one finished screen to copy. `python3 tools/design.py` fails on a color or font outside it, and the test suite runs the same check.
- Start with the decision the person needs to make. Lead with status, remaining work and the next action or owner. Keep detailed evidence expandable. Use plain language, sentence case and explicit units. Distinguish elapsed time, measured effort and predictions. Missing time is unknown. Task completion alone never proves delivery.
- Match the nearest shipped view in `dailies/static/index.html`, `app.js` and `app.css`. Reuse its controls, spacing, responsive breakpoints and the theme variables in `shared.css`, which every page loads. Rust, cream and dark green, Fraunces headlines, Rethink Sans text, stripes and rounded corners are the Dailies look, shared with Sightline (olive) and Flightdeck (gold). Color only says which tool this is. Show status as a shape in the text color plus a word. In dark mode, give filled bars an edge in the text color. Avoid new palettes, fonts, card layouts or interaction patterns unless the brief calls for them.
- Use the same words on every page: Needs you, Working, Waiting, Stuck, Done, Not started, Next up, Needs a look and Projects. CLI verbs, JSON fields and stored status names keep their own words. The table is in [the web guide](docs/web.md#words-on-each-page).
- Cover first use, loading, empty, partial, stale, blocked, error, recovery and success where relevant. Keep selection, focus, expanded details and scroll position stable during refresh. Let long labels and evidence wrap without squeezing status words into columns. Animate only current activity and respect reduced motion.
- Use native controls with accessible names, logical keyboard order and visible focus. Verify at 375 and 1366 CSS pixels in both themes, plus keyboard-only use and 200% zoom. Check clipping, contrast, focus return and meaningful status without color. Review screenshots beside the reference using the same browser, fixture, clock and fonts. Explain every visible difference. Never blindly accept regenerated snapshots.
- Keep CLI verbs, help, defaults, exit codes and JSON fields consistent with adjacent commands. Separate diagnostics from machine output. A narrow terminal and redirected output must remain useful. Compare equivalent CLI and web results on the same fixture.

### Engineering

- Follow [module ownership](CONTRIBUTING.md#where-changes-belong). Keep transitions and validation in domain code, persistence in the store, shared calculations in reports and presentation in adapters. Never calculate competing versions of status in JavaScript and Python.
- Write small functions with explicit inputs, outputs and error handling. Type new public interfaces, document units and invariants, and use descriptive names. Follow the repository Ruff configuration. Avoid unrelated formatting, new dependencies or abstraction layers without a demonstrated need.
- Validate before mutating. Make related writes atomic, retries safe and migrations recoverable. Preserve stable identifiers and existing event meanings. Use explicit time zones at boundaries and deterministic tie breaking. Surface actionable failures without exposing private data.
- Keep work bounded as history grows. Page large lists, avoid repeated full replay and per-row queries, and invalidate caches on relevant changes. Measure cold and warm paths and response size. Check correctness under concurrent updates as well as speed.
- Preserve least privilege and local control. No implicit network access, execution of imported content or automatic activation of shared hooks. Minimize stored data. Review trust and retention changes explicitly. Use synthetic fixtures for logs and tests.

### Acceptance by comparison

Write the expected result independently of the implementation. Reuse the same fixture and assertions for every author. For example, given two completed tasks and an active CI run, show 2 of 2 tasks complete, keep CI visibly active, and withhold any claim of delivery. Replaying the same update must leave the counts unchanged. Verify the same facts in the CLI and web view.

Use the [PR evidence template](.github/pull_request_template.md) even for API-created PRs. A reviewer should be able to reproduce the result without the author's chat. Treat unexplained differences in behavior, appearance, accessibility, data, performance or recovery as unresolved. Internal implementation details can differ when the shared contract holds.

- For persistence changes, prove replay, upgrade, retry, concurrent writes and recovery with older fixtures. Preserve existing history. For UI changes, check keyboard access, long content, narrow and wide layouts and both themes. Verify the real rendered result.
- Test observable outcomes against the issue, including failure and boundary cases. For a bug, reproduce it before the fix and retain a regression test. Never weaken tests, coverage scope, checks or budgets to get a pass.

## Before requesting review

Use a disposable environment with the checkout installed and the dependencies described in CONTRIBUTING.md and .github/workflows/tests.yml. Run focused checks first, then the following from the root with Python 3.13.

```sh
ruff check .
ruff format --check .
python tools/design.py
python -m coverage erase
python -B -m coverage run -m unittest discover -s tests -t . -v
python -m coverage report --fail-under=100
python -m coverage report --fail-under=100 tools/checkpoint.py tools/issues.py tools/release.py tools/soak.py tools/updates.py tools/verify_publication.py
python -m tools.reference --check
python -m tools.screens
python -m tools.checkpoint check-pr --base "$(git rev-parse origin/main)" --head "$(git rev-parse HEAD)"
python -m tools.walkthroughs
mkdocs build --strict
python -B check_scale.py
```

- Every PR requires all tests passing and 100% statement and branch coverage of the configured package. Run the scale fixture on every PR. For performance changes compare equivalent base and head workloads, report sizes and p95, and distinguish advisory timings from enforced limits.
- Update user-facing prose documentation and examples for changed behavior. Add one fragment under `changes/` that names the issue ([format](changes/README.md)). Use `internal = true` with a reason when nothing user-facing changed. A feature PR never changes version strings, `CHANGELOG.md`, `docs/changelog.md`, `dailies/changelog.py`, the skill and plugin digest maps, generated references (`docs/commands.md`, the guide build marker, `dailies/static/releases.json`) or screenshots (`tools/screens.json`, `docs/images/*.png`). Attach rendered evidence of UI changes to the PR instead. The integrator runs `python -m tools.checkpoint apply` on main to turn all pending fragments into the next version and reviews that result as its own PR. CI runs `check-pr` and fails a feature PR that edits those files or lacks a fragment. Verify the installed artifact in isolation for packaging or integration changes.

## Handoff and review

Open a draft PR against the agreed base. Include the issue, base and head SHAs, acceptance evidence, commands and results, risks, recovery steps and remaining work. Have someone other than the author check the diff against the issue and independently exercise the main behavior and a failure case. Resolve findings and repeat affected checks on the final head.

Verify all required hosted checks on that exact head, including the Python matrix and packaging. Pending, skipped and unrun checks are not passes. Report local validation, hosted CI, independent review, approval, merge and publication separately. Keep the issue open until its acceptance criteria are met. Do not merge, tag, publish or upgrade a user's installation without authorization.
