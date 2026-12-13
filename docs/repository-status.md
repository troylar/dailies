# Repository status proposal

[Issue #8](https://github.com/troylar/dailies/issues/8) tracks this design. Today, `dailies pr` records a reported change locally and `dailies prs` displays it. The example below illustrates a possible future view.

## Does this branch need attention?

| Repository and PR | Target | Review | Checks | Branch | Observed |
| --- | --- | --- | --- | --- | --- |
| portal/web #83 | release/2 | Approved | 8 passed | 2 ahead, 4 behind | 2 min ago |
| portal/api #91 | main | Draft | Running | Unknown | 1 min ago |
| portal/mail #12 | master | Changes requested | Previous head | Stale | Yesterday |

Four commits behind means four changes on the target are absent from the feature branch. Recommend an update only if the repository requires a current branch or a conflict needs attention. Let the developer choose merge or rebase.

## Start with a read-only refresh

1. Allow several repository roots per project. Detect configured remotes locally. Ask when the target is ambiguous. Store the provider, host and repository identity separately from local paths and credentials.
2. Support separate adapters for GitHub, Bitbucket Cloud and Bitbucket Data Center. Page through open PRs and fetch details only for changed heads. Retain the latest successful observation, timestamp, source and stale reason. Treat incomplete results as unknown. Never infer a merge from a missing PR.
3. Compare the exact PR head to its actual base, including fork targets. Without a PR use the remote’s advertised default or an explicit override. Avoid guessing `main` or `master`. Use provider comparisons or count unique commits on both sides of locally available refs. Surface missing refs and shallow history.
4. Scope approvals and checks to the observed head. Distinguish missing, pending, failed and stale evidence. Keep remote observations separate from team gates and manual decisions. Use explicit links when a feature spans several repositories.
5. Begin with manual refresh and local caching. Add opt-in polling with rate limits later. Keep the default workflow offline. Never fetch Git objects, edit the working tree, rebase, push or publish local history automatically.

Validate adapters against sample responses for forks, renamed defaults, partial pages, changed heads, stale caches, offline use and revoked access before enabling a live provider.
