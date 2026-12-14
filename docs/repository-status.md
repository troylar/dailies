# Repository status

Dailies can import a pull request observation from a local YAML or JSON file. Use the **Repositories** tab on an issue to inspect the reported source branch, actual target, branch comparison, review, and checks. The file contract accepts evidence from GitHub, Bitbucket Cloud, and Bitbucket Data Center. [Connector design and follow-up](https://github.com/troylar/dailies/issues/8)

[![Repository evidence showing a target branch and previous-revision approval](images/web-repositories.png)](images/web-repositories.png)

## Refresh one GitHub pull request

On a machine with an authenticated GitHub CLI, run an explicit refresh. Dailies stores the result locally under the issue you choose.

```sh
dailies repo APP-42 --github 'example/portal#14'
```

The refresh reads the pull request's head and base, compares those recorded commits, and reads check runs on the head SHA. Results from a missing or incomplete response stay unknown. A report without usable branch data records a partial observation and preserves the last available report. Reviews and other provider evidence can still be supplied through the import format. [GitHub commit comparison](https://docs.github.com/en/rest/commits/commits#compare-two-commits) · [GitHub check runs](https://docs.github.com/en/rest/checks/runs#list-check-runs-for-a-git-reference)

The GitHub CLI supplies authentication. The refresh sends only explicit read requests to GitHub.com. The browser reads local evidence. [GitHub CLI API command](https://cli.github.com/manual/gh_api)

## Import an observation

Use the [example file](https://github.com/troylar/dailies/blob/codex/36-repository-evidence/examples/repository-observation.yaml) as a template. Set the provider, repository, pull request number, and the time your tool observed the information. Use full commit hashes in the source and target records. The source can come from a fork.

```sh
dailies repo APP-42 --from repository-observation.yaml
dailies repo APP-42 --json
dailies web
```

- **Providers** use `github`, `bitbucket-cloud`, or `bitbucket-data-center`. Repository identifiers are `host/owner/repository`. The pull request repository matches the target repository.
- **Available observations** include `head` and `target`, each with a repository, branch, and commit. The optional comparison includes both full hashes and nonnegative ahead and behind counts. Omit unknown fields.
- **Review and checks** identify their own head revision. Review states are `approved`, `changes_requested`, `pending`, and `unknown`. Check states are `passed`, `failed`, `pending`, and `skipped`. Check names are unique within a report.
- **Offline and partial observations** contain only `version`, `provider`, `repository`, `number`, `observed_at`, and `availability`. Use the same identity to preserve the last available report. The observer's timestamp determines which report is latest.
- **Times** include a timezone. The view marks an available report stale after 30 minutes. Different reports for one PR at the same observation time are flagged as conflicting.
- **Scope** is one local issue per import. Repeat for each linked change. The browser displays up to twelve linked changes on the issue, and the CLI can list all of them.

An ahead or behind count describes the recorded commits. A comparison from other revisions stays unknown. Review or check evidence on a previous head stays labeled as such. Imports leave local PR status, review gates, Git branches, merges, and deployment records unchanged.

## Planned provider refresh

1. Allow several repository roots per project. Detect configured remotes locally. Ask when the target is ambiguous. Store the provider, host and repository identity separately from local paths and credentials.
2. Extend the explicit GitHub refresh and add Bitbucket Cloud and Bitbucket Data Center adapters. Page through open PRs and fetch details only for changed heads. Retain the latest successful observation, timestamp, source and stale reason. Treat incomplete results as unknown. Never infer a merge from a missing PR.
3. Compare the exact PR head to its actual base, including fork targets. Without a PR use the remote’s advertised default or an explicit override. Avoid guessing `main` or `master`. Use provider comparisons or count unique commits on both sides of locally available refs. Surface missing refs and shallow history.
4. Scope approvals and checks to the observed head. Distinguish missing, pending, failed and stale evidence. Keep remote observations separate from team gates and manual decisions. Use explicit links when a feature spans several repositories.
5. Begin with manual refresh and local caching. Add opt-in polling with rate limits later. Keep the default workflow offline. Never fetch Git objects, edit the working tree, rebase, push or publish local history automatically.

Validate adapters against sample responses for forks, renamed defaults, partial pages, changed heads, stale caches, offline use and revoked access before enabling a live provider.
