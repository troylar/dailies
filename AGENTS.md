# Working on Dailies

- Start each distinct change from an issue in [troylar/dailies](https://github.com/troylar/dailies/issues). Search first and reuse existing issues. If unable to log new work, tell the user.
- Reference the actual issue in every commit, including fixes, merges and reverts. Use `Refs #NUMBER`. See [the contribution workflow](CONTRIBUTING.md#link-every-commit-to-an-issue).
- Keep user-facing changes in the development changelog, link the issue and regenerate with `python -m tools.reference`. Check tests, screenshots and examples before reporting completion.
- Distinguish local verification, hosted checks, merge and publication. Never treat one as proof of another.
