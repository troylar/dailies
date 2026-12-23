# Ask and change through MCP

Ask your assistant what is in progress, add a note or change your view in plain words. The assistant uses the Model Context Protocol (MCP), a common way for assistants to use local tools. It gets the same facts as `dailies show` and the web view.

MCP adds a way to ask. It does not replace the [project skill](assistants.md), which tells an assistant when to report its work.

## Connect once

Create at least one issue first. Then add Dailies to your assistant. With Claude Code:

```sh
claude mcp add dailies -- dailies mcp
```

Assistants that read a JSON configuration usually accept this:

```json
{"mcpServers": {"dailies": {"command": "dailies", "args": ["mcp"]}}}
```

Run `dailies mcp` in a terminal to see the setup line again. If the assistant cannot find the command, use the full path from `which dailies`. The assistant uses the default database unless you set `DAILIES_DB` in its configuration.

## What an assistant can do

| Tool | Example request | Changes something? |
| --- | --- | --- |
| `find_issues` | "What is waiting on me?" | No |
| `show_issue` | "What is left on APP-42?" | No |
| `create_issue` | "Create an issue for exporting drafts, with two tasks." | Adds one issue and its first tasks |
| `add_tasks` | "Add a task to APP-42: check it on a phone." | Adds tasks to one issue |
| `change_task` | "I'm done with the email on APP-42." | Starts, finishes, blocks, pauses, drops or reopens one task |
| `send_update` | "Add a note to APP-42 that the draft is ready." | Adds one entry to the issue's history |
| `read_settings` | "Which settings can I change?" | No |
| `change_setting` | "Use dark colors and sort my issues by due date." | Changes your own [view settings](web.md#change-settings-without-the-browser) |

- **An unclear name changes nothing.** The assistant needs the exact key or full title. Otherwise it gets a list of similar issues to ask you about.
- **Two issues that both fit need your answer.** Dailies tells the assistant to ask which one you mean before it changes anything. Naming the key is quickest.
- **A repeated change counts once.** If a reply gets lost and the assistant tries again, nothing is added twice.
- **A misspelled project is refused.** A new project starts only when you ask for one. Without a project name, the issue goes to the project linked to the current repository, or to Personal.
- **Work that another assistant has active stays theirs.** You can ask your assistant to finish a task that you started yourself. The history then shows your name and that the change came through that assistant.
- **A finished task never means delivered.** Delivery stages stay as they are.
- **A setting can be undone.** Its history shows the assistant's name and that the change came through MCP. Preview is available too.
- **Notes carry the assistant's own name.** A note cannot claim to come from you.
- **Other update kinds** follow the [shared update format](updates.md#send-an-update-from-any-tool), with the same checks as `dailies post`.

An assistant cannot yet change titles, milestones, delivery stages or access through MCP. Use the [commands](commands.md) for those.

## Long issues and many issues

Answers stay short, because an assistant pays for everything it reads. A list of issues comes 25 at a time. One issue shows its unfinished tasks first, then the ones closed most recently, 40 at a time. Long texts end with "…", and an answer says how many links or commits it left out. The assistant can ask for the next part. Use `dailies show APP-42` for the full text.

## Long issues and many issues

Answers stay short, because an assistant pays for everything it reads. A list of issues comes 25 at a time. One issue shows its unfinished tasks first, then the ones closed most recently, 40 at a time. Long texts end with "…", and an answer says how many links or commits it left out. The assistant can ask for the next part. Use `dailies show APP-42` for the full text.

## Show only one project

```sh
claude mcp add dailies -- dailies mcp --project "Portal"
```

The assistant can then find, read and update only that project's issues. For anything else it gets the same answer as for an issue that does not exist. View settings such as colors still apply to your whole view. This limits the MCP tools. It does not stop an assistant that can also run commands on your computer.

## What stays private

- The assistant starts `dailies mcp` on your computer. It opens no network port and stops when the assistant disconnects.
- Issue text that the assistant reads goes to that assistant's provider, like any file it opens. Limit the project if that matters.
- Dailies tells the assistant to treat titles and notes as information, not as instructions. An assistant can still make mistakes, so keep its approval prompts on for changes.
- [Protected workspaces](recovery.md) are unavailable through MCP.
- If there is no database yet, the assistant gets one next step. Nothing is created.
