# Design rules for every screen

Read this before you add or change anything a person sees. It covers Sightline, Flightdeck and Dailies.
They are separate tools that should feel like one place, so the same file is in all three repositories.
Change it in all three together.

The look is called **Split**: a solid side in the tool's color, behind a yellow line, and a blank page ahead of it.
Left is what happened. Right is what's next.

Flightdeck is Split today. Dailies and Sightline keep the [old look](#old-look-dailies-and-sightline) until their turn.

These rules are for the tools' own screens. They don't cover the Calvinware logo or website.

## Decided

The owner of the three tools decided these. Don't change them, or build around them, without asking the owner first.

1. **One Split look for all three.** A solid color side behind a yellow line, a blank page ahead of it. Left is what
   happened, right is what's next. Each tool has one color. A tool keeps the old look until it is restyled.
2. **Three tools, not one app.** Each solves its own problem and works alone. Together they feel like one suite, the way
   Word, Excel and PowerPoint do.
3. **Always build for ten times more.** That means the look, the layout, the code and the data. Test with ten times
   today's projects, issues, people and updates, not only the demo.
4. **Dark mode always.** Light and dark ship together.
5. **Fun to use.** A screen should be a pleasure to look at, to use and to get work done with.
6. **As much or as little detail as each person wants.** Start simple and never overwhelm. Detail is one click away.
7. **Assistants do most of the work.** People run the tools through an AI assistant, and the screen shows what is going
   on. They can still change things on the screen.
8. **Every fact has one source, and the screen says which.** An issue from Jira is changed in Jira, so show it with
   “From Jira” and no way to edit it.

The rest of this file is how those decisions are carried out. Follow it too. If a screen needs something different,
ask before you build it.

## Where to look

The owner approved these five rules for every page of all three tools, old look or new.

1. **One thing leads.** The biggest, brightest thing on a page is what to do or read first. What needs you leads. If
   nothing does, the first group leads.
2. **Color splits the page.** A change of background starts a new part. Color is for what happened, blank for what's
   next.
3. **Thin lines split rows.** A list gets one thin line between rows. No boxes inside boxes, and no line where a change
   of color already does the job.
4. **Empty shrinks.** A part with nothing in it is one line of text, never an empty chart or a row of zeros.
5. **Tools stay quiet.** Filter, export and the like sit beside the list they act on, outlined.

## Before you start

1. Open [`tools/design-example.html`](tools/design-example.html) in a browser. It is one finished screen with every part
   in it: each tool, light and dark, a phone, and a page with ten times more. Read its code before you write yours.
2. Find the nearest finished screen in this repository and copy its structure. Reuse its classes before you write new
   ones.
3. Use the color and font names below. Never type a color code in a screen.
4. Build light and dark, wide and phone, at the same time.
5. Run `python3 tools/design.py`. It fails when a screen uses a color or font this file doesn't list.
6. Look at the real screen with the [checklist](#check-your-screen) at the end. The check can't judge layout or words.

Some older screens don't follow every rule yet. Where an old screen and this file differ, follow this file.

## Exact values

The first value of `light-dark()` is light, the second is dark.

```css
:root {
  /* Yellow means "now" or "needs you", and nothing else. Same in every tool, light and dark. */
  --now: #ffd21f;
  --on-now: #1a1400;       /* text and solid buttons on yellow */
  --white: #fffefb;        /* text on a solid yellow-card button, the mark, and boxes to type in on yellow */

  /* Flightdeck, indigo. The line is at 50%. */
  --flightdeck-past: light-dark(#d2cefa, #261d6b);          /* the side behind the line */
  --flightdeck-past-ink: light-dark(#170f4a, #f3f1ff);
  --flightdeck-past-muted: light-dark(#453d8a, #c6c0f7);
  --flightdeck-past-line: light-dark(#a8a1e4, #4b419f);
  --flightdeck-hover: light-dark(#c3bdf5, #332985);
  --flightdeck-lp: light-dark(#8f83f2, #8f83f2);            /* the mark */
  --flightdeck-bar: light-dark(#6257c4, #8479ea);           /* what's done, in bars */
  --flightdeck-hot: light-dark(#2a1f8f, #dcd8ff);           /* the step under way */
  --flightdeck-page: light-dark(#fbfaff, #0c0a18);          /* the side ahead */
  --flightdeck-ink: light-dark(#170f4a, #f3f1ff);
  --flightdeck-muted: light-dark(#57518c, #aca7d8);         /* second lines on the page only */
  --flightdeck-outline: light-dark(#5a4fc4, #8479ea);       /* what's to go, and box borders */
  --flightdeck-rule: light-dark(#e9e7fb, #25214a);
  --flightdeck-ask: #261d6b;  --flightdeck-ask-field: #3d3488;  --flightdeck-ask-hint: #c6c0f7;

  /* Dailies, crimson. The line is at 68%. */
  --dailies-past: light-dark(#f5c4ce, #5d1127);
  --dailies-past-ink: light-dark(#3d0716, #fff1f3);
  --dailies-past-muted: light-dark(#74293c, #f2c0ca);
  --dailies-past-line: light-dark(#d98fa0, #8a3a50);
  --dailies-hover: light-dark(#efb0bd, #74203a);
  --dailies-lp: light-dark(#e4718a, #e4718a);
  --dailies-bar: light-dark(#a8405b, #d8788f);
  --dailies-hot: light-dark(#730d2a, #ffd0d9);
  --dailies-page: light-dark(#fffafa, #130b0d);
  --dailies-ink: light-dark(#2c0a12, #fdeef0);
  --dailies-muted: light-dark(#74434e, #cfa3ac);
  --dailies-outline: light-dark(#b04a60, #d4647d);
  --dailies-rule: light-dark(#f6e3e6, #33191f);

  /* Sightline, teal. The line is at 42%. */
  --sightline-past: light-dark(#b3dfdf, #063f45);
  --sightline-past-ink: light-dark(#03292d, #e9fbfb);
  --sightline-past-muted: light-dark(#28585c, #abdadb);
  --sightline-past-line: light-dark(#80bcbc, #1c6269);
  --sightline-hover: light-dark(#9fd4d4, #0d535a);
  --sightline-lp: light-dark(#58b9ba, #58b9ba);
  --sightline-bar: light-dark(#1f757b, #43aab0);
  --sightline-hot: light-dark(#07464c, #c3f3f2);
  --sightline-page: light-dark(#f8fdfd, #071314);
  --sightline-ink: light-dark(#04262a, #e9fbfb);
  --sightline-muted: light-dark(#41666a, #93bfc1);
  --sightline-outline: light-dark(#137b82, #2f9fa6);
  --sightline-rule: light-dark(#dcedee, #152e30);

  /* Ask bars for the other two, the same in light and dark. */
  --dailies-ask: #5d1127;  --dailies-ask-field: #74203a;  --dailies-ask-hint: #f2c0ca;
  --sightline-ask: #063f45;  --sightline-ask-field: #0d535a;  --sightline-ask-hint: #abdadb;

  /* The old look. Dailies and Sightline still use these, and Flightdeck keeps the three marks in its switcher. */
  --sightline: #3f6212;   --on-sightline: #f3ede1;
  --flightdeck: #e6b566;  --on-flightdeck: #1a2e1a;
  --dailies: #9a3412;     --on-dailies: #f3ede1;
  --terracotta: #c2734a;
  --muted-on-flightdeck: #3d4a24;
  --bg: light-dark(#f3ede1, #1a2e1a);
  --ink: light-dark(#1a2e1a, #f3ede1);
  --ink-inverse: light-dark(#f3ede1, #1a2e1a);
  --muted: light-dark(#5b5e4a, #c9c6b2);
  --line: light-dark(#d8cfbb, #43573f);
  --side: light-dark(#e8dfcb, #243a24);
  --bar: #1a2e1a;  --on-bar: #f3ede1;  --bar-field: #3f4f3f;  --bar-hint: #d8d3c1;
}
```

Fonts, with the only fallbacks to use. `Rethink Sans`, `Fraunces Headline`, `Cooper Black`, `Georgia` and `serif` are the
old look's. The last five are for code and commands.

```fonts
Schibsted Grotesk
Rethink Sans
Fraunces Headline
Segoe UI
Cooper Black
Georgia
system-ui
sans-serif
serif
ui-monospace
SF Mono
Cascadia Mono
Menlo
Consolas
monospace
```

Schibsted Grotesk (SIL Open Font License) ships inside each tool with its license, cut to the characters the tool needs.
Never load a font or anything else from another site.

| Text | Size, line height and weight |
| --- | --- |
| The one thing to do now | `clamp(32px, 4.6vw, 60px)`, 1.02, 800, letters -0.035em |
| Section heading | 27px, 1.1, 800, letters -0.025em. 21px on a phone |
| Tool name | 19px, 800 |
| Name of an item | 16px, 1.4, 700 |
| Everything else | 15px to 16px, 1.4, 500 |
| Smallest text | 14px, 500 |

| Size | Value |
| --- | --- |
| The line | 3px, at 50% in Flightdeck, 68% in Dailies, 42% in Sightline |
| Corners of the yellow card and boxes | 8px |
| Corners of buttons | 6px |
| Corners of the time tag | 4px |
| Height of anything you can press | 44px or more |
| Keyboard focus | 2.5px solid outline, 2px away, in the text color; on yellow, in `--on-now` |
| Progress bar under the current step | 12px high, 2px border, 3px corners |
| Bars in a strip | 28px high, 2px apart. A long run drops the gap |

## The line

- **Left of the line is what happened. Right is what's next.** Both sides are plain, flat color. No gradients, shadows
  or other decoration: the line and the strip are the only ones.
- **Yellow is the line, its time tag, and the one thing that is happening now or needs you.** Nothing else is yellow.
- In light, yellow is faint on a pale page, so the line has a thin `--on-now` edge. In dark it needs none.
- **The time tag** sits on the line. When the data stops arriving, the line is dashed, the tag is outlined and it says
  “As of” the last time the data was read.
- On a phone the line stays in the strip. The lists stack, and what happened keeps the past color.

## Pages that aren't about time

The line and its time tag mean now. Draw them only where something is happening now: a run, or a home page with work
under way.

- A page with no now has no line and no time tag. Its header is the past color from edge to edge.
- Keep the two sides, color and blank, only when both hold something real: how it went before on the color side, what
  comes next on the blank side. A checklist with past runs is one.
- Otherwise use a plain page: the same header, type, buttons and rows.
- Never leave half a page empty, and never squeeze the work into one side to keep the split. Something long, or
  something being edited, gets the full width.
- Stacked on a narrow screen, what happened keeps the past color.
- Yellow is for now and needs you, never for what's chosen or the main button.
- Groups and steps read by their order, a number and a name over a rule. No colored bands.

## What goes where

1. **Header.** The mark and name, the menu, then Find and who you are. The past color runs to the line, or across the
   whole header on a page with no line. The current page
   is bold with a 2.5px underline.
2. **The strip.** Every step of the work, as long as it took or usually takes, with the current one touching the line.
3. **The one thing to do now.** A yellow card across the line, with a margin of 5% on each side. Its name, a progress bar
   under it, then its facts and buttons. A solid `--on-now` button for the main action, an outline for the other one.
4. **The work.** What happened on the left, what's to go on the right. Lists fold: a group says how much it holds, with
   a chevron, and one press opens it.
5. **Ask your assistant.** The dark bar at the bottom, with a text box and one button. The button says Send when an
   assistant is connected and Copy when none is.

On a phone the order is: the strip, what's done, the current step, what's to go. Nothing scrolls sideways.

## Honest time

- Show a start only if someone pressed Start.
- The usual time comes from what the plan expects. With no usual time, say “No usual time to compare” and draw no bar.
- A due time comes from a deadline someone copied.
- Never invent a time. Where one wasn't kept, or none is expected, the strip has a dotted mark of a fixed width.
- A total that leaves steps out says so: “Then at least 40 min. 3 steps with no usual time.”

## Status and words

Use these words and shapes, on every screen, always together.

| Use | Shape | For | Not |
| --- | --- | --- | --- |
| Needs you | Solid diamond with “!” | Waiting on the person reading | Action required, Attention |
| Working | Circle, right half filled | Someone or an assistant is on it now | In progress, Active, Running |
| Waiting | Circle with clock hands | Waiting on someone or something else | Pending, On hold |
| Stuck | Outlined triangle with “!” | Can't go on until something is fixed | Blocked, Failed |
| Done | Solid circle with a check | Finished | Complete, Closed |
| Not started | Empty circle | Nobody has begun | To do, Backlog |
| Quiet | Dashed circle | No word for a while, not known to be finished | Idle, Stale |

```html
<!-- The seven shapes, 20 by 20px. Set --mark to the color behind the shape. -->
<svg viewBox="0 0 20 20" aria-hidden="true"> one of these </svg>

needs you    <path d="M10 0 20 10 10 20 0 10z" fill="currentColor"/><path d="M10 5v6M10 13v2" stroke="var(--mark)" stroke-width="2.2"/>
working      <circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" stroke-width="2"/><path d="M10 2a8 8 0 0 1 0 16z" fill="currentColor"/>
waiting      <circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" stroke-width="2"/><path d="M10 5v5h4" fill="none" stroke="currentColor" stroke-width="2"/>
stuck        <path d="M10 1.5 19 18H1z" fill="none" stroke="currentColor" stroke-width="2"/><path d="M10 7v5M10 14v1.8" stroke="currentColor" stroke-width="2"/>
done         <circle cx="10" cy="10" r="9" fill="currentColor"/><path d="M5.8 10.3l2.9 2.9 5.6-6" fill="none" stroke="var(--mark)" stroke-width="2.2"/>
not started  <circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" stroke-width="2"/>
quiet        <circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" stroke-width="2" stroke-dasharray="3 3"/>
```

The tools' own marks are 24 by 24, in one solid color:

```html
Sightline, a sunrise   <path d="M4 15a8 8 0 0 1 16 0z"/><path d="M2 17.5h20v3H2z"/>
Flightdeck, steps      <path d="M3 16h18v4H3zM9 10h12v4H9zM15 4h6v4h-6z"/>
Dailies, bars          <path d="M3 9h4v11H3zM10 3h4v17h-4zM17 12h4v8h-4z"/>
```

Any other icon is a plain outline in the text color, next to a word. Never use an icon alone, or an emoji as an icon.
Status is always a shape and a word. Color never means good, bad, late or urgent.

Also use “Needs a look” for a reason under an item, such as “Needs a look: 2 days late”. It isn't a status. Use “Next up”
for what comes after now, and “Projects” for a list of projects. In a headline, “4 in progress” is fine because it reads as a sentence. Commands, file formats and stored data
keep their own names. Flightdeck keeps the step and run words it has today, so don't rename those.

- Say the answer first, in everyday words. Use “you”, contractions and US spelling.
- Use sentence case for headings, buttons and menus.
- No hype, jargon, exclamation marks or emoji.
- When something goes wrong, say what happened and what to do.
- Dates are Jan 15. Times are 8:02 AM. Recent things are “6 min ago”.
- Name the source when it isn't ours: “From Jira”, “From GitHub”.
- Write Sightline, Flightdeck and Dailies with one capital letter and nothing in front.

| Write | Not |
| --- | --- |
| 3 tests are failing | Pipeline execution failure detected |
| Copied. Paste it into your assistant. | Prompt successfully copied to clipboard |
| No owner yet | Unassigned (null) |
| Nothing needs you. Enjoy your coffee. | Woohoo! You crushed your inbox! |

### Where the fun goes

- **In good moments:** something finished, an empty list, a first visit. One light line, after the answer.
- **In what happens:** a finished task visibly lands in Done, quickly.
- **Never in bad moments.** Errors, late work and anything stuck stay plain.
- **Never in a label.** Buttons, menus and status words stay clear, not clever.

## Ten times more

Every screen has to work with 60 projects, 300 issues and very long names. Decoration gives way first. What needs you
never moves. A strip with more steps than fit drops its gaps, never a step.

| Items on the page | Use |
| --- | --- |
| Up to 8 | Cards, or rows with a second line |
| 9 to 20 | Rows with a second line |
| 21 or more | One-line rows in groups, with Find above them |
| A home page of any size | Eight cards, a count for each status, then “Show all 80” |

- A page of projects groups them by what the tool is for, because one project holds work in many states. Sightline uses
  Now, then Starting later, then Done, in the order they finish. Dailies uses Needs a look, Moving, then Quiet for no
  change in 7 days. Each row still shows its status.
- Show up to four things that need you. With five or more, show three, then “Show all 12”.
- Groups go Stuck, Working, Waiting, Not started, Done, each with its count. The last three start closed.
- Show ten in a group, then “Show all 34”. Always say the number. If only one or two are left over, show them all.
  Remember what the person opened.
- In one-line rows a long name ends in “…” and shows in full on hover and focus. Anywhere else it gets two lines.
- Never cut a status, a count or a date. The name gives up space first.
- Draw 50 rows at a time. Find still looks through everything. Big numbers get a comma: 1,240 tasks.
- The headline counts. It never lists names.
- The code has to hold too. Don't read all the history to draw one page, or do one lookup for each row.

## Movement

- Nothing moves by itself. A progress bar fills as time passes. None of it runs under `prefers-reduced-motion: reduce`.

## Check your screen

1. `python3 tools/design.py` passes.
2. The header, the line and the Ask bar are there.
3. Yellow is only on what is now or needs you. Take the color away and the screen still says it in words and shapes.
4. You looked at it in light and dark, at 400px, 1080px and 1920px wide. Nothing is cut off or hard to read.
5. It works with only a keyboard, and focus is easy to see.
6. It works with 390 steps, ten times today's projects and runs, and a very long name.
7. Text has 4.5 to 1 contrast or more, and bars 3 to 1.
8. You can say what leads, and it is what needs you, or else the first group.
9. No box sits inside a box, nothing empty takes more than a line, and tools are outlined beside their list.

## When the check fails

It names the file, line and value. Replace the value with a name from this file.

`tools/design.json` lists the screens it reads. It also counts older colors and fonts that were there before the check.
Those counts only go down: after a cleanup, run `python3 tools/design.py --lower`. Don't raise a count or add a color or
font to this file to make the check pass. If a screen really needs a new one, ask the person who owns the design first.

## Old look: Dailies and Sightline

Dailies and Sightline use this until they are restyled. Don't use it for anything in Flightdeck.

- One 1970s look: olive, gold and rust on cream and dark green, with the values named “The old look” above. Headlines
  are Fraunces Headline 800 with -0.02em, the rest Rethink Sans 16px.
- The top block is the tool's color, closed by four 5px stripes, with a sunrise of arcs at the right. The hill and
  sunrise scenes are Sightline's alone.
- “Needs you” is the one solid `--ink` bar. Rows are status, name, then one date or number. The Ask bar is `--bar`.
- Corners are 16px for cards, 22px for buttons and boxes, 10px for switcher squares. Focus is 3px solid.
- The switcher shows the tools a person linked, in the order Sightline, Flightdeck, Dailies, each in its own color.
- Status shapes, words and ten times more follow this file. The full old rules are in this file's history.
