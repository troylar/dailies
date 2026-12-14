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
                (22, "add", dict(name="Check address format", test=True)),
                (65, "result", dict(id=1, outcome="fail", detail="Invalid postcode")),
            ],
        ),
        ("WEB-31", "Client sign-off", [(116, "pr", dict(ref="demo/web#104", status="review"))]),
        ("DB-90", "Prepare import", [(80, "session", dict(operation="start", session="importer"))]),
        (
            "OPS-08",
            "Publish release",
            [
                (20, "stages", dict(names=["QA", "Release"])),
                (211, "stage", dict(name="QA", wait="Awaiting test environment")),
            ],
        ),
        (
            "UX-14",
            "Review navigation",
            [
                (192, "session", dict(operation="start", session="nav")),
                (
                    252,
                    "session",
                    dict(operation="handoff", session="nav", detail="Check keyboard navigation"),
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
    put(110, "API-24", "done", id=2)
    put(90, "API-24", "add", name="Verify email delivery")
    put(88, "API-24", "add", name="Email integration checks", parent=3)
    put(87, "API-24", "add", name="Confirm receipt in the test inbox", parent=4, test=True)
    put(42, "API-24", "wait", id=5, detail="Waiting for a test inbox")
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
    for i, minutes in enumerate((13, 16, 18, 20, 24, 26, 29, 36, 42, 48), start=1):
        key = f"REL-H{i:02}"
        start = now - i * 86400
        end = start + minutes * 60
        store.write(key, "plan", "Riley", title=f"Verify release candidate {i}", project=project, now=start)
        store.write(key, "add", "Riley", name="Run smoke checks", test=True, now=start)
        store.write(key, "flow", "Riley", lane=lane, names=[step], now=start)
        store.write(key, "begin", "Codex", user="Riley", lane=lane, name=step, tasks=[1], now=start)
        store.write(key, "end", "Codex", user="Riley", lane=lane, name=step, outcome="ok", now=end)
        store.write(key, "result", "Codex", user="Riley", id=1, outcome="pass", now=end)
    key = "REL-17"
    start = now - 25 * 60
    store.write(key, "plan", "Riley", title="Verify the launch candidate", project=project, now=start)
    store.write(key, "add", "Riley", name="Run smoke checks", test=True, now=start)
    store.write(key, "flow", "Riley", lane=lane, names=[step], now=start)
    store.write(key, "stages", "Riley", names=["Review", "Deployment"], now=start)
    store.write(key, "wait", "Riley", id=1, detail="The test environment is down", now=start)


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
    for key, title, repository, passing in (
        ("API-142", "Customer authentication", "git.example.com/bitbucket/PORTAL/api", False),
        ("WEB-87", "Keyboard navigation", "github.com/demo/portal-web", True),
        ("DATA-33", "Export audit history", "git.example.com/bitbucket/PORTAL/audit", None),
    ):
        store.write(key, "plan", "demo", user="Riley", project="Platform", title=title, profile=profile)
        store.write(key, "add", "demo", user="Riley", name="Verify team standards", test=True)
        if passing is None:
            continue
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
            "uncovered": [["src/auth/session.py", 48]]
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
    store.write(key, "add", "Riley", name="Move focus into search")
    store.write(key, "done", "Riley", id=1, detail="Focus moves to the search box")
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
        store.write(key, "plan", "demo", user="Riley", project=project, title=title, refs=refs)
    for child, parent in (
        ("AUTH-SLICE", "PORTAL-200"),
        ("WEB-87", "PORTAL-200"),
        ("API-142", "AUTH-SLICE"),
        ("DATA-33", "AUTH-SLICE"),
        ("SEC-18", "AUTH-SLICE"),
    ):
        store.write(child, "parent", "demo", user="Riley", parent=parent)
    store.write("SEC-18", "add", "demo", user="Riley", name="Validate audit log")
    store.write("SEC-18", "done", "demo", user="Riley", id=1, detail="Verified sample audit entries")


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
                total=0,
                done=0,
                current=None,
                blocked=False,
                *,
                store=store,
                owner=owner,
            ):
                store.write(key, "plan", owner, title=title, project="Portal", refs=[ref] if ref else [])
                if parent:
                    store.write(key, "parent", owner, parent=parent)
                for task in range(1, total + 1):
                    store.write(
                        key, "add", owner, name=current if task == done + 1 and current else f"Check {task}"
                    )
                    if task <= done:
                        store.write(key, "done", owner, id=task)
                if current:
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
                5,
                4,
            )
            if number:
                work(
                    "API-32", "Reset an expired link", "AUTH", total=6, done=3, current="Run recovery tests"
                )
                work(
                    "OPS-8",
                    "Refresh the test environment",
                    total=3,
                    done=1,
                    current="Start QA",
                    blocked=True,
                )
            else:
                work(
                    "WEB-87",
                    "Keyboard navigation",
                    "ACCESS",
                    total=8,
                    done=6,
                    current="Check the focus order",
                )
                work("DOC-14", "Update the support guide", total=2, done=2)
            publish(store, folder, ["Portal"], owner)
