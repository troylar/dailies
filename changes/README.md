# Change fragments

Every pull request adds one fragment here. A fragment says what changed for the person using Dailies.
Feature pull requests do not change the version, release notes, generated references or screenshots.
A checkpoint turns all pending fragments into the next version in one commit.

Name the file `<issue>.toml`, or `<issue>-<slug>.toml` for a second fragment on one issue. Copy
`TEMPLATE.toml`. Use `internal = true` with `issues` and a `reason` when nothing user-facing changed.

```sh
python -m tools.checkpoint preview   # show the next release without writing
python -m tools.checkpoint apply     # write it, then run python -m tools.screens --refresh
```

Maintainers run `apply` on the main branch and review the result as its own pull request. See
[Release Dailies](../docs/releases.md) and [CONTRIBUTING.md](../CONTRIBUTING.md).
