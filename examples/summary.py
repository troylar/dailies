"""An example stdin hook with no dependency on the Dailies package."""

import json
import sys

for line in sys.stdin:
    event = json.loads(line)
    if event["schema"] != "dailies.event.v1":
        sys.exit("Unsupported event schema")
    print(event["id"], event["feature"], event["kind"])
