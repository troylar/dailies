# Publish a report

Give a manager or client a readable snapshot without asking them to install Dailies.

## Preview a complete example

Run this from a writable directory. The demo uses fictional data and leaves your project history untouched. Choose an unused output name because publishing replaces the destination.

<!-- walkthrough -->
```sh
dailies publish GH-52 --demo -o sample.html
dailies publish GH-52 --demo -o sample.md
```

Open `sample.html` in a browser. Look at **Task progress** and **Delivery stages confirmed** separately. The in-progress list tells you what is happening now. The bottom of the report lists the tasks that make up the count.

[![Full HTML report showing 60 percent task completion, two of six stages, current tests, timing, PRs and outstanding tasks](images/report.png)](images/report.png)

## Choose how often to write

Replace `APP-42` with a feature in your own database. A watched file is regenerated while the command runs. Refresh the browser to read the latest saved copy.

| When | Command |
| --- | --- |
| Before a meeting | `dailies publish APP-42 -o brief.html` |
| Whenever the feature changes | `dailies publish APP-42 -o brief.html --watch` |
| Every five minutes, including timer changes | `dailies publish APP-42 -o brief.html --interval 300` |
| On changes and at least every five minutes | `dailies publish APP-42 -o brief.html --watch --interval 300` |

Use **Ctrl+C** to stop refreshing. For a shared folder such as OneDrive, point `-o` at the locally synced report path and check that folder’s audience. Keep the live SQLite database in local storage. Review titles, task names and PR references before sharing.

## Share a managed review

For managed projects, `$gate` includes the local rollout number and the review state or hold reason. `$checks` lists the reported PRs, scores and check outcomes. For a manager, include the next stage and update time alongside the score. For example, “Review was confirmed yesterday. Rollout 42 added a release notes check. Release is waiting for that check.”

A report is a snapshot of one feature on one machine. It does not combine developers' histories. Give each writer a distinct output path. A watched export updates on feature events, including a policy change. Add `--interval` to refresh time-based changes such as expiry even if nobody writes another event.

## Write a smaller brief

Save this plain text as `brief-template.md`. Leave the dollar signs intact.

```markdown
# $title

$done of $total tasks complete. $left remaining.

Next stage · $next_stage
Review · $gate
Updated · $updated

## In progress

$working
```

```sh
dailies publish GH-52 --demo --template brief-template.md -o brief.md
```

Choose a matching format for the template and the output. The output suffix selects HTML or Markdown escaping. Use placeholders in text content. Keep template and destination paths separate. A literal dollar sign is written as `$$`.

| Contents | Placeholders |
| --- | --- |
| Identity | `$project`, `$key`, `$title`, `$team`, `$status`, `$updated` |
| Progress | `$done`, `$total`, `$left`, `$progress`, `$estimate` |
| Time | `$active`, `$wait_only`, `$paused`, `$untracked`, `$elapsed` |
| Delivery | `$next_stage`, `$delivery`, `$gate` |
| Lists | `$working`, `$tasks`, `$stages`, `$prs`, `$checks` |

The built-in templates are in `dailies/status.html` and `dailies/status.md`. The repository also includes `examples/brief.md`. [Use a hook for custom triggers](hooks.md).

## Incident review

[Pause publication](recovery.md#pause-publication) across this workspace before reviewing a disclosure. Check active deliveries and copies already sent. A restored tracker requires a separate publication review.

## Export a client board

Use a curated YAML file for an offline review with a client. List the stories in their current accepted priority order and set the revision your team is reviewing.

<!-- walkthrough -->
```sh
dailies client-board examples/client-board.yaml -o client.html
```

Open the HTML in a browser. Move a story with the arrows or drag it, choose **Review order**, then choose **Download priority request**. Send the saved file to the team through your approved channel. No request leaves the browser automatically. **Edit order** returns to your draft. **Reset order** restores the original ranking and keeps your notes and screenshots in the tab. The downloaded JSON contains the board name, base revision, a fingerprint of the curated fields and the ordered story IDs. Use `--rehearse` with sample data to practice acceptance and competing edits. Only practice boards show those controls.

Review the YAML and generated HTML before sharing. The command reads only the supplied files and does not open a database. Give each story a unique ID and a title, delivery status, description, update and note. Use empty strings for updates or notes you want to omit. Notes are separate from priority requests. Download them as feedback before closing the tab. Attach PNG or JPEG screenshots when a note needs visual context.

The input accepts one to 40 stories in a UTF-8 file up to 64 KiB. The HTML includes everything it needs for offline use. Store or send it using the same access controls as the curated text.


### Review and accept an offline request

Use the YAML for the currently accepted order. The review shows each moved story and returns a digest of the exact request and board revision.

```sh
dailies client-priority board.yaml dailies-priority-request.json
dailies client-priority board.yaml dailies-priority-request.json --accept REVIEW_DIGEST -o board-next.yaml
dailies client-board board-next.yaml --receipt board.yaml dailies-priority-request.json -o client-next.html
```

Replace `REVIEW_DIGEST` with the value from the first command. Acceptance writes a new YAML file and preserves the old one. Use a single current revision for each handed-off board. If two people propose different orders based on the same revision, accept one and send the updated board for the next request. Changes to story text, IDs or order make old requests stale, even if a revision number was reused. Version 1 sample requests from the earlier preview need a fresh download.

The accepted YAML changes story order and advances the revision. It preserves the story content and each delivery status. The local digest matches the reviewed content and does not identify the requester or verify team membership. Use your team's established approval process for the decision.


### Show clients what changed

Open **Priority receipt** in the returned HTML. In this example the team moved accessible rooms from third to first while keeping the review status and delivery dates separate.

![The returned booking board shows two changes between revisions 12 and 13](images/client-receipt.png)

Use `--receipt PREVIOUS REQUEST` only for the same audience and the exact next board from the acceptance step. The export checks the previous board fingerprint, the requested order, the revision and every story field. A stale request, a skipped revision, an unchanged order or an edited story stops the export. Return to the reviewed files and retry. For a board with additional changes, omit the receipt and explain the updates in the curated stories.

The receipt lists the previous revision and moved stories with their IDs, titles and old and new ranks. With `--json`, read `receipt.previous` and `receipt.moves`. The request and feedback formats stay the same. The receipt compares files. Confirm the decision maker and recipient through your existing process before sharing. Anyone with the HTML can read its contents.

### Reply to a client or team message

A guest asks whether a wheelchair will fit through the door. The team asks which units to display. To respond to that question, choose **Reply** beside the team message, write your answer, and choose **Add reply**. **In reply to** takes you to the earlier message. **Cancel reply** keeps your draft and screenshot as a new note.

![The team asks which measurements to display and the client drafts a reply](images/client-discussion.png)

Try the booking example offline.

<!-- walkthrough -->
```sh
dailies client-board examples/client-discussion.yaml -o discussion.html
```

Open `discussion.html`, reply to **Team · units**, then choose **Download feedback**. Send the file through the approved channel. The reviewer uses the same YAML the client received.

```sh
dailies client-feedback examples/client-discussion.yaml dailies-client-feedback.json --report review.html
```

**Preparing the next board.** Copy only messages approved for this audience into the story's optional `messages` list. Use a fresh revision when content changes. Keep the existing `note` field, even if it is empty. To continue an exchange, give the approved response a stable ID, keep its parent on the story and add your next question.

```yaml
messages:
  - id: access
    author: client
    text: Can guests check the door width before booking?
  - id: units
    author: team
    replyTo: access
    text: Should we show measurements in both inches and centimeters?
```

- Use up to 20 messages per story with 1–800 printable characters per message. Each ID must be unique across the board and contain 1–32 letters from A–Z or a–z, digits, dashes or underscores. A parent must appear earlier on the same story.
- The labels `client` and `team` describe the exchange. They do not authenticate anyone. Everyone with the HTML can read all included stories and messages. Use separate curated boards for audiences with different access.
- Each story keeps its own draft and reply target in the open tab. Finish the reply and download feedback before leaving. A locally added note becomes a reply target only if the team publishes it with an ID in the next board.
- A download with replies uses feedback version 3 and carries `replyTo` only on replies. It excludes the parent text. Ordinary notes still use version 2. The review command reads versions 1–3 and resolves the quoted message from the exact matching board. In review JSON, look for `replyTo` and `context` on each reply.
- Check the quoted parent before accepting a local link. The new discussion records the story ID, board revision and parent ID in its title. The body contains only the client's feedback. If a message is missing or the revision changed, recover the original board before reviewing the file.

### Return notes from an offline board

Open a story, add a note, then choose **Download feedback**. One file contains up to 20 newly written notes, with each note labeled by its story ID. The download excludes the board's original notes and draft text. At 20 notes, download the feedback before closing the tab. If you need another batch, open a fresh copy of the same board and add only the remaining notes. At three screenshots you can still add text.

```sh
dailies client-feedback board.yaml dailies-client-feedback.json
```

Use the exact curated board revision that the client received. The command identifies each story and prints the note for review. Add `--json` to read the same data in a script. If the team has since issued a new revision, use the previous board to review the original feedback and decide which notes still apply. Review alone leaves the workspace unchanged. For attachments, use the Dailies photos extra and add `--report review.html` to produce a local review with inline images.


Choose **Screenshot** to include a PNG or JPEG up to 5 MiB and 16 megapixels. The board creates a smaller image of up to 1,024 pixels per side. A feedback file can carry three screenshots. The team reviewer checks the image and renders it from pixels in the HTML report. Original filenames and image metadata are omitted. The JSON command output describes the images without returning their bytes. Review screenshots for visible private information before sharing.


### Link reviewed feedback to a local issue

Choose the local issue and the position of the note in the downloaded file. Preview the link first. Confirm the digest shown for that note and issue.

```sh
dailies client-feedback board.yaml dailies-client-feedback.json --link WEB-8 --note 1
dailies client-feedback board.yaml dailies-client-feedback.json --link WEB-8 --note 1 --accept REVIEW_DIGEST
```

The second command creates a local discussion as the reviewing Dailies user. Paragraphs and line breaks are preserved. A cleaned screenshot becomes a local attachment anchored to the discussion and counts against workspace attachment limits. The note and image are saved together. Running the same acceptance again returns the existing thread. The supplied file does not authenticate its author.
