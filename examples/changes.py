"""Count project changes without accepting a full event payload."""

import json
import sys

count = 0
for line in sys.stdin:
    event = json.loads(line)
    if event.get("schema") != "dailies.change.v1" or set(event) != {
        "schema",
        "id",
        "seq",
        "project",
        "feature",
        "kind",
        "at",
    }:
        sys.exit("Expected a metadata-only change")
    count += 1
print(f"Changes in this page: {count}")
