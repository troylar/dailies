# Change fragments

Every pull request adds exactly one fragment here. A fragment says what changed for the person using Dailies.
One fragment can hold several `[[change]]` entries and cite several issues.
Feature pull requests do not change the version, release notes, generated references or screenshots.
A checkpoint turns all pending fragments into the next version in one commit.

Name the file `<issue>.toml`, or `<issue>-<slug>.toml` for a second fragment on one issue. Copy
`TEMPLATE.toml`. Use `internal = true` with `issues` and a `reason` when nothing user-facing changed.
A new label's `link` must name a prose page under `docs/` and a section on it, which the same pull request may add. Do not link to `commands.md` or `changelog.md`: the checkpoint regenerates them.
A label that already exists reuses its link exactly. The fragments must cover every issue your commits cite.
Fragments must be UTF-8. A title, label, text, command and the link action text are plain text: put the one link in `link`, not Markdown links, reference definitions (even inside a quote or list) or HTML. Each is one line: no line breaks, no leading code fence, and no backticks in `command`, because the note wraps it in one code span. The checkpoint `--title` override follows the same rules.

```sh
python -m tools.checkpoint preview   # show the next release without writing
python -m tools.checkpoint apply     # write it and refresh the screenshots
```

Maintainers run `apply` on the main branch and review the result as its own pull request. See
[Release Dailies](../docs/releases.md) and [CONTRIBUTING.md](../CONTRIBUTING.md).
