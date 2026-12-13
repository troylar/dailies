"""Sample work for the in-memory demo."""

import time


def demo(store):
    key = "GH-52"
    t = time.time() - 300 * 60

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
