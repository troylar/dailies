# Design rules for every screen

Read this before you add or change anything a person sees. It covers Sightline, Flightdeck and Dailies.
They are separate tools that should feel like one place, so the same file is in all three repositories.
Change it in all three together.

The look is a homage to the 1970s: olive, gold and rust on cream, soft chunky headlines, stripes, a sunrise of arcs, and
plain drawings that carry the answer. The hill and sunrise scenes belong to Sightline only. Dailies and Flightdeck have none.

These rules are for the tools' own screens. They don't cover the Calvinware logo or website.

## Decided

The owner of the three tools decided these. Don't change them, or build around them, without asking the owner first.

1. **One 1970s look for all three.** Olive, gold and rust on cream and dark green. Each tool has one color.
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

## Before you start

1. Open [`tools/design-example.html`](tools/design-example.html) in a browser. It is one finished screen with every part
   in it: each tool, light and dark, a phone, and a page with ten times more. Read its code before you write yours.
2. Find the nearest finished screen in this repository and copy its structure. Reuse its classes before you write new
   ones. [Where each part is](#where-each-part-is) says where to look.
3. Use the color and font names below. Never type a color code in a screen.
4. Build light and dark, wide and phone, at the same time.
5. Run `python3 tools/design.py`. It fails when a screen uses a color or font this file doesn't list.
6. Look at the real screen with the [checklist](#check-your-screen) at the end. The check can't judge layout or words.

Some older screens don't follow every rule yet. Where an old screen and this file differ, follow this file.

## Exact values

The names are the shared ones. The [next table](#names-in-each-tool) has the name to type in each tool.

```css
:root {
  /* One color for each tool. They say which tool you are in, and nothing else. Same in light and dark. */
  --sightline: #3f6212;   --on-sightline: #f3ede1;    /* olive, cream text */
  --flightdeck: #e6b566;  --on-flightdeck: #1a2e1a;   /* gold, dark text */
  --dailies: #9a3412;     --on-dailies: #f3ede1;      /* rust, cream text */
  --terracotta: #c2734a;                              /* stripes, arcs, phase bands, progress on the Needs you bar */
  --muted-on-flightdeck: #3d4a24;                     /* second lines on Flightdeck's gold, in light and dark */

  /* The page. The first value is light, the second is dark. */
  --bg: light-dark(#f3ede1, #1a2e1a);
  --ink: light-dark(#1a2e1a, #f3ede1);                /* text, lines that matter, solid buttons */
  --ink-inverse: light-dark(#f3ede1, #1a2e1a);        /* text on ink */
  --muted: light-dark(#5b5e4a, #c9c6b2);              /* second lines */
  --line: light-dark(#d8cfbb, #43573f);               /* thin dividers */
  --side: light-dark(#e8dfcb, #243a24);               /* a quiet surface, a shade off the page */

  /* The Ask bar. Same in light and dark. */
  --bar: #1a2e1a;  --on-bar: #f3ede1;  --bar-field: #3f4f3f;  --bar-hint: #d8d3c1;
}
```

Fonts, with the only fallbacks to use. The last five are for code and commands.

```fonts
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

| Text | Font | Size, line height and weight |
| --- | --- | --- |
| Headline | Fraunces Headline | `clamp(34px, 4.4vw, 56px)`, 1.05, 800. Flightdeck: `clamp(30px, 3.4vw, 40px)`, 1.08 |
| Headline that would take three lines | Fraunces Headline | 46px or less, 1.08, 800 |
| Headline on a full page | Fraunces Headline | 32px, 1.05, 800 |
| Tool name | Fraunces Headline | 24px, 1.4, 800 |
| Section heading | Fraunces Headline | 20px to 26px, 1.2, 800 |
| Name of an item | Rethink Sans | 16px to 18px, 1.4, 700 |
| Everything else | Rethink Sans | 16px, 1.4, 500 |
| Smallest text | Rethink Sans | 14px, 1.4, 500 |

Fraunces has letter spacing of -0.02em. The file in each repository is already cut to its soft, chunky shapes (weight 800,
`SOFT` 100, `WONK` 1, `opsz` 100), so don't replace it with another Fraunces. Both fonts ship inside the tool with their
licenses, so it works offline. Never load a font or anything else from another site.

| Size | Value |
| --- | --- |
| Left and right edge of the page | `clamp(18px, 4vw, 48px)` |
| Corners of cards and the Needs you bar | 16px |
| Corners of buttons and text boxes | 22px |
| Corners of switcher squares | 10px |
| Height of anything you can press | 44px or more, and 36px for switcher squares |
| Keyboard focus | 3px solid outline, 2px away, in the text color |
| Stripes | four, 5px each |
| Arcs, in Sightline and Dailies | 210 by 105px, or half that on a full page |
| Columns in a row of work | 128px status, name, up to 200px owner, 104px date or number, 18px apart |
| Gap inside the page | 24px under the top block or top bar |

### Names in each tool

| Shared name | Dailies | Sightline | Flightdeck |
| --- | --- | --- | --- |
| Where they are set | `dailies/static/shared.css` | `src/sightline.template.html` | `src/page.html` |
| This tool's color | `--tool` | `--brand` | `--tool` |
| Text on it | `--on-tool` | `--on-brand` | `--on-tool` |
| `--bg` | `--bg` | `--surface` | `--paper` |
| `--ink` | `--ink` | `--ink` | `--ink` |
| `--ink-inverse` | `--ink-inverse` | `--surface` | `--paper` |
| `--muted` | `--muted` | `--ink-3` | `--muted` |
| `--muted-on-flightdeck` |  |  | `--muted`, set again on gold |
| `--line` | `--line` | `--rule` | `--line` |
| `--side` | `--side` | `--paper` | `--chip` |
| Stripes | `--stripes` | `--stripes` | `--stripes` |
| Text font | `--font` | `--font-ui` | `--body` |
| Headline font | `--headline` | `--font-head` | `--headline` |

### Where each part is

| Part | Example page | Dailies, in `dailies/static/` | Sightline, in `src/sightline.template.html` | Flightdeck, in `src/ui/` |
| --- | --- | --- | --- | --- |
| Top block | `.slab` | `.slab` in `index.html`, `setHeader` in `pages.js` | `ezSlab` | none; `V.slab` in `views/common.js` is the plain head |
| Arcs | `.arcs` | `#arcs` | `ezArcs` | none |
| Switcher | `.tools` | `#tools` in `shared.js` | `#otherTools` | `switcher` in `views/common.js` |
| Status | `.status` | `stateMark` in `pages.js` | `ezStatusEl`, `ezIcon` | its own step and run marks |
| Needs you | `.needs` | `.row.needs` | `ezNeedBar` | `.big1` and `.needs` in `views/home.js` |
| Row of work | `.rows` | `.row`, `issueRow` in `pages.js` | `ezProjectRow` | the lists in `views/` |
| Long list | `.full` | `groupView` in `pages.js` | `ezRowList` | `paged` in `views/common.js` |
| Ask bar | `.ask` | `#ask` | `ezAskBar` | `renderAsk` in `app.js` |

## What goes where

Every page has the same parts in the same order. Only the work in the middle differs.

| Same in every tool | Different in each tool |
| --- | --- |
| Top bar: mark, name, menu, switcher | The color and the mark |
| One headline that says how things stand | The menu items between home and More |
| “Needs you” first, then the work | What the work is |
| Rows: status, name, then one date or number | Views only one tool needs, such as Sightline's six weeks |
| The dark Ask bar | The example question in it |
| Fonts, sizes, spacing, corners, status shapes and words | The order of the stripe colors |

1. **Top bar.** The tool's mark and name, a menu, then the switcher. The menu has four items at most: the home page
   first and More last. A Projects page is second and is called Projects. Sightline has
   two: its menu is Boards, The plan, For you and More. The current page is bold with a 3px underline.
   One or two of the tool's own actions, such as Find or Add, can sit just left of the switcher. Settings, help, refresh
   and what's new go in More.
2. **Headline.** One plain sentence that says how things stand. Write “14 projects in progress”, not “Projects”. The
   top block is the tool's color. Four stripes close it and the arcs sit at the right. One short line can go under the
   headline, and neither runs under the arcs. A page about one thing has a way back above its headline.
   Sightline's Boards have no top block. Their stripes sit under the top bar, and the first picture says how things stand.
   The plan in Sightline and Dailies' picture pages keep the big colored top block.
   Flightdeck's pages have no top block and no arcs: the headline sits plain on the page, under the gold top bar and its
   stripes, because the tool is for one step with little decoration. Its work screens, such as a run or the editor, have
   one compact gold row with stripes in place of the top bar.
3. **Needs you.** What waits on the person reading. It's the one solid bar on the page, `--ink` with `--ink-inverse`
   text. Say what to do, then give one button that starts with a verb. Only a message about something that went wrong may
   look the same. Flightdeck's Home has no such bar. It shows the next step as its [gold part](#flightdecks-gold-and-phases),
   with anything else that needs you as plain rows beside it.
4. **The work.** Rows or cards on the page color. Each has its status, its name, then one date or number. That last
   column is the same kind of thing all the way down the list. A second line gives one reason or one source. If nobody
   has it, write “No owner yet”.
5. **Ask your assistant.** The dark bar at the bottom, with a text box and one button. The button says Send when an
   assistant is connected and Copy when none is. The gray example is something a person would really ask here. On a wide
   screen the bar stays in view. On a phone it ends the page, so it never covers the work. Sightline and Dailies fill the
   button with the tool's color. Flightdeck outlines it in `--on-bar`. The example page fills it.

- **No sidebar on a main page.** Extra pages go in More, which is a page of links in groups. Each link has one line that
  says what it's for. “Made by Calvinware” goes there once, in words, and nowhere else.
- **The switcher** shows only tools the person has linked, always in the order Sightline, Flightdeck, Dailies. The current
  tool is outlined with no fill, and the others have their own color. With none linked there is no switcher. Each square
  says “Open Dailies” or “You're in Dailies” to a screen reader. From five tools on, use one button that opens a list.
- **Buttons:** solid for the main action, a 2px outline for the other one, an underline for a link. One solid button for
  each decision.
- **A quiet row button** is a small button inside a list row, neither solid nor outlined. In Sightline, the button that
  removes a row shows its outline only under the pointer or the keyboard.
- **Top-bar actions and tabs** are neither solid nor outlined. The current page has an underline. Some differ today:
  Flightdeck's small top-bar buttons, such as Search, have a thin outline. The tour button in the Dailies demo has
  an outline too. Sightline fills the picked tab on Boards.
- **Detail:** a page that can show a lot has a Simple / Full switch by the headline and opens on Simple.

### On a phone

- The first row is the mark, name and switcher. The second row is the menu. The tool's own actions move into More.
- In a row of work the name comes first, over its status and its date or number. The owner is left out.
- Arcs, where a tool has them, are half size. On a full page they are gone, to make room for Find.
- Nothing scrolls sideways.

## Pictures

A picture replaces words. It never sits beside them saying the same thing, and it never makes an answer harder to find.

- **Each picture answers one question** a person would ask out loud, such as “Who's around?”. The question or its short
  name is the title.
- **Press anything in a picture to go in.** A ring opens its team, a team's ring opens the project, and a project opens the
  work in it. Each step is a picture too, with Back and the way you came at the top. The title opens everything behind the
  picture. Never answer a press with a plain list of text, and never stop at a mark that can't be pressed.
- **The answer is in words inside the picture.** The scene that opens a board has the headline in it. A chart has its
  number on it, and a mark has its word under it. Someone who sees no color and reads one line still gets the answer.
- **Draw only what the plan says.** Every shape stands for something: a ring is a team, a mark on it is a project, a
  square is a day. The hill and the sunrise behind Sightline's first picture are the only shapes that stand for nothing.
- **Flat shapes, the palette above, one line weight.** No gradients, shadows, photos, faces or characters. Sightline's
  hill is `--bar` and its sky is the tool's color. Gold, terracotta and rust are for shapes, never for good or bad.
- **Size and shape tell things apart, not color alone.** A late project's mark is longer than one that's going. A day off
  has a bag on it.
- **An icon always has a word next to it.** People are initials in a circle, with the full name on hover and focus.
- **Ten times more:** a picture keeps its size and counts what it can't draw. Show the few that need a look first, then
  one mark that says “19 more teams”. Never shrink words to fit; 15px is the least on a board.
- **A project is a block, and its name is in it.** Its color is its workstream's: the tool's color, gold and rust, in the
  order of the workstreams. The color only groups, so the same project has it everywhere on the page. Where it stands is a
  shape on the block, and how far along it is a strip along the bottom. A block that hasn't started is an outline with a
  colored edge. On a phone the name has a line of its own over the block, so it's never cut to fit.
- **A person has one color too**, on their initials wherever they show.
- **Details are tiles, not a sentence.** Six at most: a picture, one or two words, and what it's for. The whole tile is the button that
  changes it. Work inside a project is a square for each piece and a count for each status, and a list only after a press.
- **Dates are a calendar.** Monday to Friday, two or three things a day, then “4 more”.
- **A page's job decides how much picture it gets.** A question gets one small line of time that shows why it matters: the
  project, what waits for it, and today. A page whose result is words someone will send, such as Share, stays words, on a
  light sheet in both themes. Don't add a hill, a scene or a chart to a page that doesn't need one.
- **An answer is a big button** with a small drawing: a calendar page for a date, a person's initials for asking them, a
  check for done. Three at most, with the likely one filled. The rest are links under them.
- **What's left is counted by kind** when there are more than three: a number and one or two words on each tile.
- **Dark:** outline a shape that would fade into the page, as for any chart.
- **Nothing in a picture is only a picture.** Anything you can press is a button, in reading order, with a name.

## Color

- The tool's color goes in the top block, the switcher, the Ask button, pictures, and progress bars and charts. Nowhere else.
  Flightdeck has no top block, so its gold is on the top bar and its work screens' header row. It also puts its gold on the
  one thing to do now, and outlines its Ask button instead.
- Color never means good, bad, late or urgent. There is no red for errors and no green for done.
- A status is always a shape in the text color and a word.
- A link to another tool uses that tool's color and mark.
- Terracotta is for the stripes, the arcs, Flightdeck's phase bands, and progress on the Needs you bar, where a tool's own
  color can't be seen.
- The stripes, the arcs, and the hill and sunrise behind a Sightline board's first picture are the only decoration. No
  gradients, shadows, glows or tints. Use one set on a page, at the top, and never behind text.
- The arcs can carry one number, such as the share of tasks done in Dailies. Then say the number in words beside them.
- The stripes and arcs use cream, then the palette without the tool's own color. Dailies: cream, gold, terracotta, olive.
  Sightline: cream, gold, terracotta, rust. Flightdeck's stripes: cream, terracotta, rust, olive.
- Gold is never text or a thin line on cream. It's too pale to read (1.6 to 1).
- Text needs contrast of 4.5 to 1 or more. The text pairs above all pass. The one exception is large text on terracotta:
  `--on-flightdeck` on it is 4.03 to 1, so use it only for text 20px bold or larger.

| Do | Don't |
| --- | --- |
| `color: var(--ink)` | `color: #222`, `color: black` |
| `background: var(--side)` for a quiet group | a new beige, or a tint of the tool's color |
| `<svg …/> Stuck` in the text color | a red “Stuck” badge |
| “Couldn't save. Check that Dailies is running.” in a solid ink bar | a red error box |
| `background: var(--ink)` on the main button | a button in olive, gold or rust outside the Ask bar |

```css
/* Do */
.report { background: var(--bg); color: var(--ink); border: 2px solid var(--ink); border-radius: 16px; }
.report h2 { font: 800 20px/1.2 var(--headline); letter-spacing: -0.02em; }

/* Don't: typed colors break in dark mode, and the shadow, blue and font aren't ours */
.report { background: #fff; color: #333; box-shadow: 0 2px 8px rgba(0, 0, 0, .1); }
.report h2 { color: #2563eb; font: 600 20px Inter, sans-serif; }
```

### Flightdeck's gold and phases

- **The one thing to do now is gold.** Home's next step is one, and so is a run's current step. Its text and its button are
  the dark ink of `--on-flightdeck`, in light and dark. Second lines on it are `--muted-on-flightdeck`.
- **Numbered phase headings are bands** of terracotta, rust and olive, then again. The number and name always show, so
  color is never the only signal. In dark, rust and olive bands get a 2px outline.
- Text straight on a band is 20px bold or larger. Smaller text on a band sits on a cream chip.

## Light and dark

- Every screen ships in both. Follow the system setting, and let people choose Light or Dark in More.
- With the names above, dark needs no extra work. A typed color is what breaks it.
- The top block, Flightdeck's gold top bar, stripes, arcs and Ask bar are the same in both. The page, text and lines swap.
- Olive and rust are hard to see on the dark page (2 to 1). Give progress bars, charts and blocks a 2px `--ink` outline.
- The dark page is dark green. Don't use black or gray.
- The Needs you bar swaps too, so it is cream in dark mode and still stands out most.
- Small muted text and thin lines are the first to disappear. Look at those twice.
- **A menu is a card**: 16px words, rows at least 44px tall, a 2px ink edge and the card radius. Headings are 15px and
  muted. A row in File and in your own menu has a drawing beside its words.
- **A window** has the tool's color along its top, a title in the headline font, 24px of room and round buttons. Every
  menu and window gets this look, not only the newest ones.
- Dim the page behind a dialog with `rgb(26 46 26 / 60%)`, the Ask bar's color, in both.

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

```html
<!-- The six shapes, 20 by 20px. Set --mark to the color behind the shape: --bg on the page, --ink on the Needs you bar. -->
<svg viewBox="0 0 20 20" aria-hidden="true"> one of these </svg>

needs you    <path d="M10 0 20 10 10 20 0 10z" fill="currentColor"/><path d="M10 5v6M10 13v2" stroke="var(--mark)" stroke-width="2.2"/>
working      <circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" stroke-width="2"/><path d="M10 2a8 8 0 0 1 0 16z" fill="currentColor"/>
waiting      <circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" stroke-width="2"/><path d="M10 5v5h4" fill="none" stroke="currentColor" stroke-width="2"/>
stuck        <path d="M10 1.5 19 18H1z" fill="none" stroke="currentColor" stroke-width="2"/><path d="M10 7v5M10 14v1.8" stroke="currentColor" stroke-width="2"/>
done         <circle cx="10" cy="10" r="9" fill="currentColor"/><path d="M5.8 10.3l2.9 2.9 5.6-6" fill="none" stroke="var(--mark)" stroke-width="2.2"/>
not started  <circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" stroke-width="2"/>
```

The tools' own marks are 24 by 24, in one solid color:

```html
Sightline, a sunrise   <path d="M4 15a8 8 0 0 1 16 0z"/><path d="M2 17.5h20v3H2z"/>
Flightdeck, steps      <path d="M3 16h18v4H3zM9 10h12v4H9zM15 4h6v4h-6z"/>
Dailies, bars          <path d="M3 9h4v11H3zM10 3h4v17h-4zM17 12h4v8h-4z"/>
```

Any other icon is a plain outline in the text color, next to a word. In a [picture](#pictures) it can be cream or gold. Never use an icon alone, or an emoji as an icon.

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
never moves.

| Items on the page | Use |
| --- | --- |
| Up to 8 | Cards, or rows with a second line |
| 9 to 20 | Rows with a second line |
| 21 or more | One-line rows in groups, with Find above them, a 32px headline and, where a tool has arcs, half-size ones |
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

- Arcs rise once when a page opens, and a finished item gets one small bounce. Nothing else moves by itself.
- Movement never makes anyone wait, and none of it runs under `prefers-reduced-motion: reduce`.

## Check your screen

1. `python3 tools/design.py` passes.
2. The top bar, headline and Ask bar are there, in that order. The menu has four items or fewer. Flightdeck's work screens
   have their gold header row in place of the top bar.
3. The headline makes sense if you read nothing else.
4. You looked at it in light and dark, at 1366px and 375px wide. Nothing is cut off or hard to read.
5. It works with only a keyboard, and focus is easy to see.
6. It works with 60 projects, 300 issues and a very long name.
7. Every status is a shape and a word from the table.
8. The tool's color is only in the top block, the switcher, the Ask button, pictures, and progress and charts. Flightdeck
   has it on its top bar, its work screens' header row and the one thing to do now.
9. Every picture still gives its answer with the color taken away.
10. Put it beside `tools/design-example.html`. Only the color and the work should differ, and
   Flightdeck's top as [Headline](#what-goes-where) says.

## When the check fails

It names the file, line and value. Replace the value with a name from this file.

`tools/design.json` lists the screens it reads. It also counts older colors and fonts that were there before the check.
Those counts only go down: after a cleanup, run `python3 tools/design.py --lower`. Don't raise a count or add a color or
font to this file to make the check pass. If a screen really needs a new one, ask the person who owns the design first.
