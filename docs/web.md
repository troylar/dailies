# Follow work in a browser

**0.4 development preview** · Install this checkout with `python -m pip install .` in an active virtual environment. The web command is available in the preview.

```sh
dailies web --demo
```

[![Dailies web view showing a project list, the progress of GH-52, remaining tasks and timestamped work](images/web.png)](images/web.png)

Start with **Publish a client update**. Six of ten tasks are complete. The dashed line shows how one extra task changed the total. The green line shows each completion. The range estimates the remaining task time from completed work. It excludes downstream review and deployment.

- Press **/** to find work by issue key, title, linked reference, project or contributor. Use **All projects** to narrow the list. The list shows up to 60 issues per page.
- Expand a task group to see its children. **Delivery** shows workflow durations and the stages still ahead. **Pull requests** shows recorded review states.
- Read the latest events alongside the tasks. **Show earlier activity** expands the timeline up to 1,000 events. For the entire history, use `dailies timeline FEATURE`.
- On a narrow screen, open the menu for the issue list or tap **Timeline** next to the task tabs.

## Open your projects

Stop the demo with **Ctrl+C** in its terminal. Start the viewer in the same environment as your CLI or assistant.

```sh
dailies info
dailies web
```

The browser opens automatically. Keep the terminal running. The page checks for updates every two seconds while visible. Time-based status changes refresh within 30 seconds. Try adding a note to an existing issue in another terminal.

```sh
dailies note APP-42 "Review ready"
```

Replace `APP-42` with your own issue key. If the list is empty, check that both terminals use the same `DAILIES_DB`. A missing database stays empty until you [create your first plan](start.md#track-a-real-change). If the schema differs, [check the upgrade instructions](recovery.md#before-an-upgrade). The viewer opens existing databases read-only.

## Choose a port

```sh
dailies web --no-open --port 8765
```

Open the printed URL on this computer. Omit `--port` to choose an available port. Dailies binds to `127.0.0.1` and serves the page and its assets locally. Anyone with local access to that port can read the displayed work. Stop the server with **Ctrl+C** when you finish. The demo uses an isolated temporary database.
