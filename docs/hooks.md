# Build a hook

Use the JSON Lines feed to connect another program to Dailies without depending on its SQLite tables.

## Inspect a real event

Run these commands from the repository root using a fresh exercise database.

<!-- walkthrough -->
```sh
dailies plan API-12 "Address validation" --project Dispatch
dailies record API-12 example.build '{"build":42,"result":"passed"}'
dailies events --feature API-12 --kind record
```

The last command emits one JSON object per line. A record keeps a custom observation on the timeline. To change task or review state, use the corresponding CLI command with the required evidence.

| Field | How to use it |
| --- | --- |
| `schema` | Expect `dailies.event.v1` and tolerate additional fields |
| `id` | Deduplicate by this database-specific event ID |
| `seq` | Resume the source feed after this local sequence number |
| `project`, `feature`, `kind` | Select work and event types |
| `at` | Convert Unix seconds to the reader’s local time |
| `user`, `agent`, `session` | Attribute the change where available. Some fields can be null |
| `data` | Read the event-specific fields. For `record` look for `topic` and `payload` |

## Test a named consumer

<!-- walkthrough -->
```sh
dailies hook build-log --feature API-12 --kind record -- python examples/summary.py
dailies hook build-log --feature API-12 --kind record -- python examples/summary.py
```

The first invocation prints an event ID, the feature key and `record`. The second prints nothing after the first batch is acknowledged. Add another observation and run the same command again to see only the new record.

### Write your own reader

Any executable that reads UTF-8 lines from standard input can consume this feed. Save this example as `builds.py`.

```python
import json
import sys

for line in sys.stdin:
    event = json.loads(line)
    if event["schema"] != "dailies.event.v1":
        raise SystemExit("Unsupported event schema")
    data = event["data"]
    if event["kind"] == "record" and data["topic"] == "example.build":
        print(event["id"], event["feature"], data["payload"]["result"])
```

Try `dailies events --feature API-12 | python builds.py`. To continue listening, use `dailies hook builds --feature API-12 --kind record --follow -- python builds.py`.

## Plan for retries

- A named hook saves its cursor only after a successful batch. A timeout or nonzero exit leaves the batch available to retry. A consumer that writes elsewhere should deduplicate by event ID.
- Use one worker per hook name. Choose a new name when changing its filters. A new name reads from the beginning.
- `--limit` bounds source events scanned, so a filtered page can contain fewer matches. For your own cursor, read the unfiltered feed and persist the last processed `seq`. A command can emit multiple events.
- A hook inherits the local environment and receives the full selected event payload. Only invoke programs you trust. Filter out events your own consumer emits to avoid loops.

[All commands](commands.md) · [Troubleshooting](help.md)
