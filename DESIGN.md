# Design rules for every screen

Read this before you add or change anything a person sees. It covers Sightline, Flightdeck and Dailies.
They are separate tools that should feel like one place, so the same file is in all three repositories.
Change it in all three together.

The look is a homage to the 1970s: olive, gold and rust on cream, soft chunky headlines, stripes and a sunrise of arcs.

These rules are for the tools' own screens. They don't cover the Calvinware logo or website.

## Before you start

1. Find the nearest finished screen in this repository and copy its structure. Reuse its classes before you write new ones.
2. Use the color and font names below. Never type a color code in a screen.
3. Build light and dark, wide and phone, at the same time.
4. Run `python3 tools/design.py`. It fails when a screen uses a color or font this file doesn't list.
5. Look at the real screen with the [checklist](#check-your-screen) at the end. The check can't judge layout or words.

Some older screens don't follow every rule yet. Where an old screen and this file differ, follow this file.

## Exact values

The names are the shared ones. The [next table](#names-in-each-tool) has the name to type in each tool.

```css
:root {
  /* One color for each tool. They say which tool you are in, and nothing else. Same in light and dark. */
  --sightline: #3f6212;   --on-sightline: #f3ede1;    /* olive, cream text */
  --flightdeck: #e6b566;  --on-flightdeck: #1a2e1a;   /* gold, dark text */
  --dailies: #9a3412;     --on-dailies: #f3ede1;      /* rust, cream text */
  --terracotta: #c2734a;                              /* stripes, arcs, and progress on the Needs you bar */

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
| Headline | Fraunces Headline | `clamp(34px, 4.4vw, 56px)`, 1.05, 800 |
| Headline on a full page | Fraunces Headline | 32px, 1.05, 800 |
| Tool name | Fraunces Headline | 24px, 1.4, 800 |
| Section heading | Fraunces Headline | 20px to 26px, 1.2, 800 |
| Name of an item | Rethink Sans | 16px to 18px, 1.4, 700 |
| Everything else | Rethink Sans | 16px, 1.4, 500 |
| Smallest text | Rethink Sans | 14px, 1.4, 500 |

Fraunces has letter spacing of -0.02em. Both fonts ship inside the tool, so it works offline. Never load a font or
anything else from another site.

| Size | Value |
| --- | --- |
| Left and right edge of the page | `clamp(18px, 4vw, 48px)` |
| Corners of cards and the Needs you bar | 16px |
| Corners of buttons and text boxes | 22px |
| Corners of switcher squares | 10px |
| Height of anything you can press | 44px or more, and 36px for switcher squares |
| Keyboard focus | 3px solid outline, 2px away, in the text color |
| Stripes | four, 5px each |
| Arcs | 210 by 105px, or half that on a full page |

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
| `--line` | `--line` | `--rule` | `--line` |
| `--side` | `--side` | `--paper` | `--chip` |
| Stripes | `--stripes` | `--stripes` | `--stripes` |
| Text font | `--font` | `--font-ui` | `--body` |
| Headline font | `--headline` | `--font-head` | `--headline` |

## What goes where

Every page has the same parts in the same order. Only the work in the middle differs.

1. **Top bar.** The tool's mark and name, a menu, then the switcher. The menu has four items at most: the home page
   first and More last. Settings, help, refresh and what's new go in More.
2. **Headline.** One plain sentence that says how things stand. Write “14 projects in progress”, not “Projects”. The
   top block is the tool's color. Four stripes close it and the arcs sit at the right.
3. **Needs you.** What waits on the person reading. It's the one solid bar on the page, `--ink` with `--ink-inverse`
   text. Say what to do, then give one button.
4. **The work.** Rows or cards on the page color. Each has its status, its name, then one date or number.
5. **Ask your assistant.** The dark bar at the bottom, with a text box and one button. The button says Send when an
   assistant is connected and Copy when none is. On a phone the bar ends the page, so it never covers the work.

The switcher shows only tools the person has linked, always in the order Sightline, Flightdeck, Dailies. The current
tool is outlined.

## Color

- The tool's color goes in the top block, the switcher, the Ask button, and progress bars and charts. Nowhere else.
- Color never means good, bad, late or urgent. There is no red for errors and no green for done.
- A status is always a shape in the text color and a word.
- The stripes and arcs are the only decoration. No gradients, shadows, glows or tints.
- The stripes and arcs use cream, then the palette without the tool's own color. Dailies: cream, gold, terracotta, olive.
  Sightline: cream, gold, terracotta, rust. Flightdeck: cream, terracotta, rust, olive.
- Gold is never text or a thin line on cream. It's too pale to read (1.6 to 1).
- Text needs contrast of 4.5 to 1 or more. The pairs above all pass.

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

## Light and dark

- Every screen ships in both. Follow the system setting, and let people choose Light or Dark in More.
- With the names above, dark needs no extra work. A typed color is what breaks it.
- The top block, stripes, arcs and Ask bar are the same in both. The page, text and lines swap.
- Olive and rust are hard to see on the dark page (2 to 1). Give progress bars, charts and blocks a 2px `--ink` outline.
- The dark page is dark green. Don't use black or gray.
- Dim the page behind a dialog with `rgb(26 46 26 / 60%)`, the Ask bar's color, in both.

## Status and words

Use these words beside a status, on every screen.

| Use | For | Not |
| --- | --- | --- |
| Needs you | Waiting on the person reading | Action required, Attention |
| Working | Someone or an assistant is on it now | In progress, Active, Running |
| Waiting | Waiting on someone or something else | Pending, On hold |
| Stuck | Can't go on until something is fixed | Blocked, Failed |
| Done | Finished | Complete, Closed |
| Not started | Nobody has begun | To do, Backlog |

Also use “Needs a look” for a reason under an item, “Next up” for what comes after now, and “Projects” for a list of
projects. In a headline, “4 in progress” is fine because it reads as a sentence. Commands, file formats and stored data
keep their own names. Flightdeck keeps the step and run words it has today, so don't rename those.

- Say the answer first, in everyday words. Use “you”, contractions and US spelling.
- Use sentence case for headings, buttons and menus.
- No hype, jargon, exclamation marks or emoji.
- When something goes wrong, say what happened and what to do. Never joke there.
- A light line is welcome when something is finished or a list is empty: “Nothing needs you. Enjoy your coffee.”
- Dates are Jan 15. Times are 8:02 AM. Recent things are “6 min ago”.
- Name the source when it isn't ours: “From Jira”, “From GitHub”.

| Write | Not |
| --- | --- |
| 3 tests are failing | Pipeline execution failure detected |
| Copied. Paste it into your assistant. | Prompt successfully copied to clipboard |
| No owner yet | Unassigned (null) |

## Ten times more

Every screen has to work with 60 projects, 300 issues and very long names. Decoration gives way first. What needs you
never moves.

| Items on the page | Use |
| --- | --- |
| Up to 8 | Cards, or rows with a second line |
| 9 to 20 | Rows with a second line |
| 21 or more | One-line rows in groups, with Find above them, a 32px headline and half-size arcs |
| A home page of any size | Eight cards, a count for each status, then “Show all 80” |

- Show up to four things that need you. With five or more, show three, then “Show all 12”.
- Groups go Stuck, Working, Waiting, Not started, Done, each with its count. The last three start closed.
- Show ten in a group, then “Show all 34”. Always say the number.
- In one-line rows a long name ends in “…” and shows in full on hover and focus. Anywhere else it gets two lines.
- Never cut a status, a count or a date. The name gives up space first.
- Draw 50 rows at a time. Find still looks through everything. Big numbers get a comma: 1,240 tasks.

## Movement

- The arcs rise once when a page opens, and a finished item gets one small bounce. Nothing else moves by itself.
- Movement never makes anyone wait, and none of it runs under `prefers-reduced-motion: reduce`.

## Check your screen

1. `python3 tools/design.py` passes.
2. The top bar, headline and Ask bar are there, in that order.
3. The headline makes sense if you read nothing else.
4. You looked at it in light and dark, at 1366px and 375px wide. Nothing is cut off or hard to read.
5. It works with only a keyboard, and focus is easy to see.
6. It works with 60 projects, 300 issues and a very long name.
7. Every status is a shape and a word from the table.

## When the check fails

It names the file, line and value. Replace the value with a name from this file.

`tools/design.json` lists the screens it reads. It also counts older colors and fonts that were there before the check.
Those counts only go down: after a cleanup, run `python3 tools/design.py --lower`. Don't raise a count or add a color or
font to this file to make the check pass. If a screen really needs a new one, ask the person who owns the design first.
