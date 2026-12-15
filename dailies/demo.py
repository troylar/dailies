"""Sample work for the in-memory demo."""


def demo(store):
    key = "GH-52"
    t = store.clock() - 300 * 60

    def put(m, verb, **kw):
        user = kw.pop("user", "Sam" if 115 <= m < 190 else "Riley")
        store.write(key, verb, "Codex" if user == "Riley" else "Claude", user=user, now=t + m * 60, **kw)

    put(
        0,
        "plan",
        title="Publish a client update",
        project="Dailies",
        refs=["demo/web#52", "APP-312"],
    )
    put(0, "stages", names=["Plan", "Implementation", "Unit tests", "Review", "QA", "Production"])
    put(0, "session", operation="start", session="design", skill="plan", repo="demo/web")
    put(0, "flow", lane="factory", names=["plan", "implement", "unit-tests", "review", "verify"])
    put(0, "begin", name="plan", lane="factory")
    for title, items in [
        ("Draft the update", ["Load current story", "Build draft editor", "Compare versions"]),
        ("Publish safely", ["Check staff access", "Confirm with passkey", "Publish reviewed text"]),
        ("Verify with client", ["Show client update", "Test reply thread", "Final review"]),
    ]:
        for item in items:
            put(0, "add", name=item, milestone=title, test=item == "Test reply thread")
    put(
        1,
        "note",
        detail="Customer success needs a reviewed update before the 4 PM pilot call. Keep staff drafts private.",
    )
    put(4, "end", name="plan", lane="factory", outcome="ok")
    put(4, "stage", name="Plan", detail="Scope agreed")
    put(4, "session", operation="handoff", session="design", detail="Build the update editor")
    put(
        4,
        "session",
        operation="start",
        session="build",
        source="design",
        skill="implement",
        repo="demo/web",
    )
    put(4, "begin", name="implement", lane="factory")
    for i, a, b in [(2, 4, 30), (3, 30, 75), (4, 75, 115), (6, 115, 150), (7, 150, 190), (8, 240, 280)]:
        if i == 6:
            put(a, "session", operation="start", session="api", skill="review", repo="demo/api")
        put(a, "start", id=i)
        if i == 4:
            put(
                78,
                "pr",
                ref="demo/web#83",
                status="draft",
                title="Draft comparison",
                author="Riley",
                tasks=[2, 3, 4],
            )
        if i == 7:
            put(165, "add", name="Reject stale drafts", parent=5)
            put(
                166,
                "note",
                id=13,
                detail="Pilot feedback: two editors can reopen the same draft. Reject the older version and preserve their text.",
            )
            put(178, "pr", ref="demo/web#83", status="approved", user="Sam")
        put(b, "done", id=i, user="Sam" if i in (6, 7) else "Riley")
        if i == 4:
            put(
                115,
                "pr",
                ref="demo/web#83",
                status="review",
                user="Riley",
            )
        if i == 7:
            put(190, "pr", ref="demo/web#83", status="merged", user="Sam")
            put(190, "session", operation="end", session="api", user="Sam")
            put(190, "suspend")
            put(240, "resume")
    put(280, "start", id=13)
    put(
        285,
        "pr",
        ref="demo/api#91",
        status="draft",
        title="Stale draft check",
        author="Riley",
        tasks=[8, 13],
    )
    put(294, "end", name="implement", lane="factory", outcome="ok")
    put(294, "stage", name="Implementation", detail="Draft and publish handlers wired")
    put(294, "begin", name="unit-tests", lane="factory", tasks=[8, 13])
    # Additional sample features exercise the cross-project attention queue.
    for sample, title, events in [
        (
            "API-12",
            "Sync addresses",
            [
                (
                    4,
                    "note",
                    dict(
                        detail="Dispatch needs validated delivery addresses before the pilot import. Keep the source record intact for support."
                    ),
                ),
                (5, "add", dict(name="Map source address fields")),
                (22, "add", dict(name="Check address format", test=True)),
                (23, "add", dict(name="Verify an invalid address stays out of dispatch", test=True)),
                (24, "add", dict(name="Run a dry import with 25 addresses")),
                (40, "done", dict(id=1, detail="Kept the source postcode alongside the normalized value")),
                (
                    65,
                    "result",
                    dict(
                        id=2,
                        outcome="fail",
                        detail="Invalid postcode: the legacy export adds a non-breaking space",
                    ),
                ),
                (
                    250,
                    "note",
                    dict(
                        id=2,
                        detail="Use the synthetic UK fixture to verify whitespace cleanup before retrying the import.",
                    ),
                ),
            ],
        ),
        (
            "WEB-31",
            "Client sign-off",
            [
                (
                    12,
                    "note",
                    dict(
                        detail="The pilot coordinator asked for a preview that hides internal notes and shows when the update was published."
                    ),
                ),
                (13, "add", dict(name="Show the published timestamp")),
                (14, "add", dict(name="Hide internal notes from the client view")),
                (15, "add", dict(name="Approve the preview with Customer Success", test=True)),
                (92, "done", dict(id=1, detail="Show the time in the recipient’s time zone")),
                (
                    115,
                    "done",
                    dict(id=2, detail="Verified that staff-only comments are absent from the preview"),
                ),
                (
                    116,
                    "pr",
                    dict(ref="demo/web#104", title="Client-safe preview", status="review", tasks=[1, 2]),
                ),
                (
                    265,
                    "note",
                    dict(
                        id=3,
                        detail="Keep the preview ready for the 4 PM pilot call. The client still has to approve it.",
                    ),
                ),
            ],
        ),
        (
            "DB-90",
            "Prepare import",
            [
                (
                    8,
                    "note",
                    dict(
                        detail="Prepare an import that can be rerun without creating duplicate deliveries. Use synthetic rows until the pilot workspace is ready."
                    ),
                ),
                (9, "add", dict(name="Freeze the source column map")),
                (10, "add", dict(name="Check duplicate delivery IDs", test=True)),
                (11, "add", dict(name="Prove a second import changes no records", test=True)),
                (80, "session", dict(operation="start", session="importer")),
                (
                    105,
                    "done",
                    dict(id=1, detail="Three optional fields stay empty when absent from the source"),
                ),
                (
                    135,
                    "result",
                    dict(id=2, outcome="pass", detail="Duplicate IDs report the original row number"),
                ),
                (
                    180,
                    "note",
                    dict(
                        id=3,
                        detail="Rerun the import from a clean snapshot and compare the two result summaries.",
                    ),
                ),
            ],
        ),
        (
            "OPS-08",
            "Publish release",
            [
                (
                    18,
                    "note",
                    dict(
                        detail="Release the Dispatch pilot after QA can verify imports, sign-off and the rollback package in staging."
                    ),
                ),
                (19, "add", dict(name="Record the package checksum")),
                (20, "stages", dict(names=["QA", "Release"])),
                (21, "add", dict(name="Rehearse staging rollback", test=True)),
                (22, "add", dict(name="Confirm the pilot window with support")),
                (
                    208,
                    "done",
                    dict(id=1, detail="Candidate and rollback package match their recorded checksums"),
                ),
                (211, "stage", dict(name="QA", wait="Awaiting test environment")),
                (
                    272,
                    "note",
                    dict(
                        id=2,
                        detail="Staging is paused during a database refresh. Recheck the health endpoint before starting QA.",
                    ),
                ),
            ],
        ),
        (
            "UX-14",
            "Review navigation",
            [
                (
                    40,
                    "note",
                    dict(
                        detail="A keyboard user can reach the client review drawer but loses their place when it closes."
                    ),
                ),
                (41, "add", dict(name="Map the current tab sequence")),
                (42, "add", dict(name="Return focus to the review button")),
                (43, "add", dict(name="Verify Escape and reverse tab order", test=True)),
                (192, "session", dict(operation="start", session="nav")),
                (240, "done", dict(id=1, detail="Focus currently falls back to the page header")),
                (
                    252,
                    "session",
                    dict(
                        operation="handoff",
                        session="nav",
                        detail="Check keyboard navigation. Start with the review drawer and verify focus returns to its trigger.",
                    ),
                ),
            ],
        ),
    ]:
        store.write(sample, "plan", "Claude", user="Sam", project="Dispatch", title=title, now=t)
        for minute, kind, fields in events:
            store.write(sample, kind, "Claude", user="Sam", now=t + 60 * minute, **fields)
    return key


def milestone_demo(store):
    """A project plan covering tasks in different features, isolated from real data."""
    from .milestones import Project

    now = store.clock()
    project = "Portal"

    def put(minutes, key, action, **fields):
        user = "Sam" if key.startswith("API") else "Riley"
        store.write(key, action, "Codex", now=now - minutes * 60, user=user, **fields)

    for key, title, tasks in [
        (
            "WEB-14",
            "Customer portal",
            [
                "Create an invitation",
                "Build the profile form",
                "Show validation errors",
                "Write the welcome guide",
            ],
        ),
        ("API-24", "Customer API", ["Validate invitation links", "Save contact details"]),
        (
            "QA-12",
            "Pilot checks",
            ["Test the first sign-in", "Test profile changes", "Walk through the pilot"],
        ),
    ]:
        put(210, key, "plan", title=title, project=project)
        for name in tasks:
            put(209, key, "add", name=name, test=key == "QA-12")
        put(200, key, "start", id=1)
        if key == "QA-12":
            put(178, key, "result", id=1, outcome="pass")
        else:
            put(178, key, "done", id=1)
    put(146, "WEB-14", "done", id=2)
    put(128, "WEB-14", "done", id=3)
    put(
        110,
        "API-24",
        "done",
        id=2,
        detail="A customer can save contact details without changing their sign-in address.",
    )
    put(
        103,
        "WEB-14",
        "note",
        detail="The pilot profile form now keeps entered data when validation fails. Help text for first-time users is still open.",
    )
    put(
        94,
        "QA-12",
        "note",
        detail="The invitation path passed for a new customer. Next verify that an existing customer can edit a profile without another invite.",
    )
    put(90, "API-24", "add", name="Verify email delivery")
    put(88, "API-24", "add", name="Email integration checks", parent=3)
    put(87, "API-24", "add", name="Confirm receipt in the test inbox", parent=4, test=True)
    put(42, "API-24", "wait", id=5, on="Riley", detail="Waiting for a test inbox")
    put(6, "QA-12", "start", id=2)
    put(6, "QA-12", "begin", name="unit-tests", lane="factory", tasks=[2])
    plan = {
        "version": 1,
        "project": project,
        "milestones": [
            {
                "id": "access",
                "name": "First sign-in",
                "goal": "An invited customer can access the portal.",
                "tasks": {"WEB-14": [1], "API-24": [1], "QA-12": [1]},
            },
            {
                "id": "profile",
                "name": "Profile ready",
                "goal": "A customer can update and verify their contact details.",
                "tasks": {"WEB-14": [2, 3], "API-24": [2, 5], "QA-12": [2]},
            },
            {
                "id": "pilot",
                "name": "Pilot handoff",
                "goal": "Pilot customers can complete onboarding without help.",
                "tasks": {"WEB-14": [4], "QA-12": [3]},
            },
        ],
    }
    view = Project(store, project)
    view.run("draft", document=plan, agent="planner", user="Riley", now=now - 60)
    view.run("apply", draft="v1", user="Riley", now=now)
    return project


def activity_demo(store):
    """Add overlapping workflow attempts without changing task completion."""
    now = store.clock()
    traces = [
        (
            "API-24",
            "Codex",
            "Sam",
            "email-checks",
            "integration-tests",
            40,
            29,
            "failed",
            "Test inbox unavailable",
        ),
        (
            "API-24",
            "Codex",
            "Sam",
            "email-checks",
            "integration-tests",
            26,
            18,
            "failed",
            "Test inbox unavailable",
        ),
        (
            "WEB-14",
            "Claude Code",
            "Riley",
            "portal",
            "accessibility",
            38,
            23,
            "ok",
            "Keyboard checks passed",
        ),
        ("WEB-14", "Claude Code", "Riley", "portal", "unit-tests", 19, 10, "ok", "Form tests passed"),
        ("OPS-08", "OpenCode", "Sam", "release", "package-check", 14, 3, "ok", "Package contents verified"),
    ]
    for key, agent, user, lane, name, start, end, outcome, detail in traces:
        store.write(key, "begin", agent, user=user, lane=lane, name=name, now=now - start * 60)
        store.write(
            key,
            "end",
            agent,
            user=user,
            lane=lane,
            name=name,
            now=now - end * 60,
            outcome=outcome,
            detail=detail,
        )


def forecast_demo(store):
    """Build a named comparison cohort from fictional but real local events."""
    now = store.clock()
    project = "Launch checks"
    lane, step = "release-validation", "smoke-test"
    runs = (
        ("Invitation delivery", "Checked the seed inbox and expired link behavior", 13),
        ("Profile save", "Reloaded the session and checked saved contact details", 16),
        ("Client preview", "Verified the client view with a read-only account", 18),
        ("Address import", "Validated a 25-row import and rejected duplicates", 20),
        ("Search navigation", "Checked focus restoration in three browsers", 24),
        ("Rollback rehearsal", "Restored the previous package and checked its health endpoint", 26),
        ("Audit export", "Compared exported columns with the privacy checklist", 29),
        ("Session cleanup", "Verified expiry across two signed-in clients", 36),
        ("Test inbox recovery", "Verified delivery after the staging mail queue drained", 42),
        ("Pilot candidate", "Ran the smoke checklist with all pilot data enabled", 48),
    )
    for i, (title, observation, minutes) in enumerate(runs, start=1):
        key = f"REL-H{i:02}"
        start = now - i * 86400
        end = start + minutes * 60
        store.write(key, "plan", "Riley", title=f"Smoke rehearsal · {title}", project=project, now=start)
        store.write(key, "add", "Riley", name="Run smoke checks", test=True, now=start)
        store.write(key, "flow", "Riley", lane=lane, names=[step], now=start)
        store.write(key, "begin", "Codex", user="Riley", lane=lane, name=step, tasks=[1], now=start)
        store.write(key, "end", "Codex", user="Riley", lane=lane, name=step, outcome="ok", now=end)
        store.write(key, "result", "Codex", user="Riley", id=1, outcome="pass", detail=observation, now=end)
    key = "REL-17"
    start = now - 25 * 60
    store.write(key, "plan", "Riley", title="Verify the launch candidate", project=project, now=start)
    store.write(key, "add", "Riley", name="Run smoke checks", test=True, now=start)
    store.write(key, "flow", "Riley", lane=lane, names=[step], now=start)
    store.write(key, "stages", "Riley", names=["Review", "Deployment"], now=start)
    store.write(key, "wait", "Riley", id=1, detail="The test environment is down", now=start)
    store.write(
        key,
        "note",
        "Riley",
        id=1,
        detail="The smoke run is the only remaining check. Use the same pilot account, smoke script and staging profile as the ten rehearsals.",
        now=now - 19 * 60,
    )


def repository_demo(store):
    """Attach fictional revision-specific receipts to the demo issue."""
    from datetime import datetime, timezone

    from .repository_evidence import TOPIC, validate

    now = store.clock()
    for repo, provider, number, commit, target, ago in (
        ("github.com/demo/api", "github", 91, "a" * 40, "b" * 40, 120),
        ("git.example.com/bitbucket/PORTAL/web", "bitbucket-data-center", 83, "c" * 40, "d" * 40, 90),
    ):
        observed = now - ago
        receipt = {
            "version": 1,
            "provider": provider,
            "repository": repo,
            "number": number,
            "observed_at": datetime.fromtimestamp(observed, timezone.utc).isoformat(),
            "availability": "available",
            "pr_state": "open",
            "head": {"repository": repo, "branch": "reject-stale-drafts", "commit": commit},
            "target": {"repository": repo, "branch": "release/2.1", "commit": target},
            "comparison": {"head": commit, "target": target, "ahead": 3, "behind": 2},
            "review": {"head": "e" * 40, "state": "approved"},
            "checks": [{"name": "unit tests", "head": commit, "state": "failed"}],
        }
        store.write(
            "GH-52",
            "record",
            "demo",
            user="Riley",
            topic=TOPIC,
            payload=validate(receipt, observed),
            now=observed,
        )
        if provider == "bitbucket-data-center":
            offline = {
                key: val
                for key, val in receipt.items()
                if key in ("version", "provider", "repository", "number", "observed_at", "availability")
            }
            offline.update(
                availability="offline",
                observed_at=datetime.fromtimestamp(now - 60, timezone.utc).isoformat(),
            )
            store.write(
                "GH-52",
                "record",
                "demo",
                user="Riley",
                topic=TOPIC,
                payload=validate(offline, now - 60),
                now=now - 60,
            )


def preflight_demo(store):
    """Show failed, passing and missing evidence without touching a checkout."""
    from datetime import datetime, timezone

    from .preflight import TOPIC, policy_stamp

    profile = {
        "team": "Platform",
        "revision": "7",
        "digest": "a" * 64,
        "stages": ["Build", "Review", "Release"],
        "preflight": {
            "changed_lines": {"mode": "required", "minimum": 95},
            "unit_tests": {"mode": "required"},
            "repository_lines": {"mode": "required", "no_regression": True},
            "code_style": {"mode": "required"},
            "commit_references": {"mode": "required"},
            "repository_branches": {"mode": "advisory", "minimum": 85},
        },
    }
    now = store.clock()
    examples = (
        (
            "API-142",
            "Customer authentication",
            "git.example.com/bitbucket/PORTAL/api",
            False,
            "Support saw expired links loop back to sign-in. Give the pilot a way to recover without reviving the expired session.",
            [
                "Return a fresh link after expiry",
                "Verify that an old token is rejected",
                "Exercise two concurrent reset requests",
                "Check the staging recovery flow",
            ],
            "The endpoint sends one fresh link without exposing whether the account exists.",
            "A parallel request still accepts the previous token. Two tests fail on the current head.",
        ),
        (
            "WEB-87",
            "Keyboard navigation",
            "github.com/demo/portal-web",
            True,
            "Pilot users must reach recovery from the keyboard. Keep focus in the sign-in flow and return it to a predictable position.",
            [
                "Add a skip link before the sign-in form",
                "Verify Tab and Escape return focus",
                "Check recovery with a screen reader",
                "Request review on the passing revision",
            ],
            "The skip link moves focus to the recovery heading.",
            "Tab, reverse Tab and Escape passed in the browser test. The screen reader pass is still open.",
        ),
        (
            "DATA-33",
            "Export audit history",
            "git.example.com/bitbucket/PORTAL/audit",
            None,
            "Support needs a readable history of recovery events. Include actor, event and time. Exclude reset tokens, emails and session identifiers.",
            [
                "Agree on the export columns",
                "Verify CSV escaping and privacy filters",
                "Create a fixture for a large tenant",
                "Import the first coverage receipt",
            ],
            "Security approved actor, event and UTC timestamp. Emails and raw tokens stay private.",
            "Waiting for the synthetic tenant fixture. No coverage or test receipt has been attached.",
        ),
    )
    for key, title, repository, passing, goal, tasks, finished, evidence_note in examples:
        started = now - 75 * 60
        store.write(
            key,
            "plan",
            "Riley",
            user="Riley",
            project="Platform",
            title=title,
            profile=profile,
            now=started,
        )
        store.write(key, "note", "Riley", user="Riley", detail=goal, now=started)
        for index, task in enumerate(tasks):
            store.write(key, "add", "Riley", user="Riley", name=task, test=index == 1, now=started + 60)
        store.write(key, "done", "Riley", user="Riley", id=1, detail=finished, now=now - 36 * 60)
        if passing is None:
            store.write(key, "wait", "Riley", user="Riley", id=2, detail=evidence_note, now=now - 9 * 60)
            continue
        store.write(
            key,
            "result",
            "Codex",
            user="Riley",
            id=2,
            outcome="pass" if passing else "fail",
            detail=evidence_note,
            now=now - 7 * 60,
        )
        receipt = {
            "version": 1,
            "policy": policy_stamp(profile),
            "repository": repository,
            "branch": "feat/" + key.lower(),
            "head": "d31a902" + "a" * 33,
            "target_ref": "refs/remotes/origin/main",
            "target": "8af6711" + "b" * 33,
            "observed_at": datetime.fromtimestamp(now, timezone.utc).isoformat(),
            "coverage": {
                "changed_lines": {"head": [49 if passing else 46, 50], "scope": "Unit suite"},
                "repository_lines": {"head": [842, 1000], "target": [839, 1000], "scope": "Unit suite"},
                "repository_branches": {"head": [83, 100], "scope": "Unit suite"},
            },
            "tests": {
                "passed": 344 if passing else 342,
                "failed": 0 if passing else 2,
                "skipped": 0,
                "duration_ms": 102000,
            },
            "uncovered": [["src/accessibility/focus.ts", 48]]
            if passing
            else [["src/auth/session.py", line] for line in (48, 60, 61)] + [["src/auth/token.py", 93]],
            "checks": {"code_style": "pass", "commit_references": "pass"},
        }
        store.write(key, "record", "demo", user="Riley", topic=TOPIC, payload=receipt)


def review_demo(store):
    """Show how a weighted score differs from an approved review."""
    profile = {
        "team": "Platform",
        "revision": "7",
        "digest": "a" * 64,
        "stages": ["Build", "Review", "Release"],
        "review": {
            "stage": "Review",
            "checks": {
                "tests": {"source": "ci", "weight": 60},
                "code-review": {"source": "human", "weight": 30},
                "accessibility": {"source": "human", "weight": 10},
            },
        },
    }
    key = "UI-92"
    pr = dict(ref="demo/web#92", head="f" * 40)
    store.write(key, "plan", "Riley", title="Keyboard access to search", project="Portal", profile=profile)
    store.write(
        key,
        "note",
        "Riley",
        detail="Support must find a pilot case without touching the mouse. Open search from the shortcut and return focus to its trigger on Escape.",
    )
    for task in (
        "Move focus into search",
        "Restore focus when the search closes",
        "Verify shortcut and Escape in the browser",
    ):
        store.write(key, "add", "Riley", name=task)
    for task, evidence in enumerate(
        (
            "The slash shortcut focuses the search input.",
            "Escape closes the drawer and restores focus to the search button.",
            "Browser checks cover repeated opens and a blank query.",
        ),
        start=1,
    ):
        store.write(key, "done", "Riley", id=task, detail=evidence)
    store.write(key, "stage", "Riley", name="Build")
    store.write(key, "pr", "Riley", status="review", **pr)
    for name, source, detail in (
        ("tests", "ci", "Search checks passed"),
        ("code-review", "human", "Implementation reviewed"),
        ("accessibility", "ai", "Suggested keyboard check"),
    ):
        store.write(key, "review", "Sam", check=name, source=source, outcome="pass", detail=detail, **pr)


def hierarchy_demo(store):
    """Show a feature spanning linked tracker issues across projects."""
    now = store.clock()

    def put(key, minutes_ago, action, user="Riley", **fields):
        store.write(key, action, user, user=user, now=now - minutes_ago * 60, **fields)

    for key, project, title, refs in (
        ("PORTAL-200", "Platform", "Self-service access", ["https://jira.example.org/browse/PORTAL-200"]),
        ("AUTH-SLICE", "Platform", "Authentication and recovery", []),
        (
            "SEC-18",
            "Security",
            "Validate audit evidence",
            ["https://github.com/example/security/issues/18"],
        ),
    ):
        put(key, 140, "plan", project=project, title=title, refs=refs)
    for key, goal, tasks in (
        (
            "PORTAL-200",
            "Launch self-service access for the 28 pilot accounts. Support needs a recovery path, a usable keyboard flow, and a record of what happened.",
            ["Agree on the pilot acceptance criteria", "Review the end-to-end pilot with support"],
        ),
        (
            "AUTH-SLICE",
            "A customer with an expired link can recover access without support. Leave evidence that security can trace without exposing credentials.",
            [
                "Agree on recovery and expiry rules",
                "Write the retry and lockout support checklist",
                "Walk through an expired link on staging",
            ],
        ),
        (
            "SEC-18",
            "Verify new and expired sessions produce distinct audit entries. Compare staging results with the approved retention and privacy requirements.",
            [
                "Confirm session event fields",
                "Check expired-session audit events",
                "Inspect the staging archive for raw tokens",
            ],
        ),
    ):
        put(key, 125, "note", detail=goal)
        for index, name in enumerate(tasks, start=1):
            put(key, 120 - index, "add", name=name, test=key == "SEC-18" and index > 1)
        put(key, 53, "done", id=1, detail="Acceptance criteria agreed with support and security.")
    put("AUTH-SLICE", 28, "start", id=2)
    put(
        "AUTH-SLICE",
        10,
        "wait",
        id=3,
        detail="Waiting for staging and the passing authentication receipt from API-142.",
    )
    put(
        "SEC-18",
        22,
        "result",
        user="Sam",
        id=2,
        outcome="pass",
        detail="Expired sessions log the session lifecycle event without a token.",
    )
    put("SEC-18", 6, "start", user="Sam", id=3)

    for child, parent in (
        ("AUTH-SLICE", "PORTAL-200"),
        ("WEB-87", "PORTAL-200"),
        ("API-142", "AUTH-SLICE"),
        ("DATA-33", "AUTH-SLICE"),
        ("SEC-18", "AUTH-SLICE"),
    ):
        put(child, 0, "parent", parent=parent)
    put(
        "PORTAL-200",
        0,
        "depends",
        add="example/security#18",
        condition="Confirm the audit evidence before rollout",
    )
    put(
        "PORTAL-200",
        0,
        "depends",
        add="https://jira.example.org/browse/OPS-41",
        condition="Confirm support coverage for the pilot",
    )


def team_demo(folder, now):
    """Produce two independent example shares using the normal publication path."""
    from contextlib import closing

    from .storage import Store
    from .team import publish

    for number, owner in enumerate(("Riley", "Sam")):
        published = now - (480 if number else 180)
        store = Store(":memory:", clock=lambda stamp=published: stamp)
        with closing(store.db):
            source = f"00000000-0000-0000-0000-{number:012}"
            store.db.execute("UPDATE metadata SET value=? WHERE key='source'", (source,))
            store.db.commit()

            def work(
                key,
                title,
                parent=None,
                ref=None,
                tasks=(),
                done=0,
                active=False,
                blocked=False,
                *,
                store=store,
                owner=owner,
            ):
                store.write(key, "plan", owner, title=title, project="Portal", refs=[ref] if ref else [])
                if parent:
                    store.write(key, "parent", owner, parent=parent)
                for task, name in enumerate(tasks, start=1):
                    store.write(key, "add", owner, name=name)
                    if task <= done:
                        store.write(key, "done", owner, id=task)
                if active:
                    if blocked:
                        store.write(key, "wait", owner, id=done + 1, detail="Private environment note")
                    else:
                        store.write(key, "start", owner, id=done + 1, user=owner)

            work("ACCESS", "Self-service access", ref="dailies:access")
            work("AUTH", "Sign-in and recovery", "ACCESS", "https://jira.example.org/browse/PORTAL-200")
            work(
                "SEC-18" if number else "VERIFY",
                "Verify session expiry",
                "AUTH",
                "https://github.com/example/auth/issues/18",
                [
                    "Confirm the idle timeout",
                    "Expire a session on the server",
                    "Reject an expired cookie",
                    "Confirm the expiry event is logged",
                    "Recheck the second browser session",
                ],
                done=4,
                active=True,
            )
            if number:
                work(
                    "API-32",
                    "Reset an expired link",
                    "AUTH",
                    tasks=[
                        "Reject the expired link",
                        "Issue a fresh link",
                        "Keep response text generic",
                        "Run recovery tests",
                        "Verify two requests cannot redeem one token",
                        "Record the recovery event",
                    ],
                    done=3,
                    active=True,
                )
                work(
                    "OPS-8",
                    "Refresh the test environment",
                    tasks=["Refresh the staging database", "Start QA", "Verify staging health checks"],
                    done=1,
                    active=True,
                    blocked=True,
                )
            else:
                work(
                    "WEB-87",
                    "Keyboard navigation",
                    "ACCESS",
                    tasks=[
                        "Add a skip link",
                        "Give the form a heading",
                        "Label the recovery button",
                        "Announce errors",
                        "Restore focus on Escape",
                        "Add reverse Tab coverage",
                        "Check the focus order",
                        "Run a screen reader smoke test",
                    ],
                    done=6,
                    active=True,
                )
                work(
                    "DOC-14",
                    "Update the support guide",
                    tasks=["Explain when a link expires", "Add a recovery troubleshooting checklist"],
                    done=2,
                )
            publish(store, folder, ["Portal"], owner)
