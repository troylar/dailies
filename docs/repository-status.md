# Repository status

Dailies can import a pull request observation from a local YAML or JSON file. Use the **Repositories** tab on an issue to inspect the reported source branch, actual target, branch comparison, review, and checks. GitHub and Bitbucket Data Center support explicit read-only refresh. The file contract also accepts Bitbucket Cloud evidence. [Connector design and follow-up](https://github.com/troylar/dailies/issues/8)

[![Repository evidence showing a target branch and previous-revision approval](images/web-repositories.png)](images/web-repositories.png)

## Refresh one Bitbucket Data Center pull request

Set `DAILIES_BITBUCKET_DC_URL` to the HTTPS base URL of your instance. Include the context path and any non-default port, such as `https://git.example.org:8443/bitbucket`. Supply a scoped HTTP access token through `DAILIES_BITBUCKET_DC_TOKEN` when authentication is required.

```sh
dailies repo APP-42 --bitbucket-dc 'PROJ/portal#14'
```

The refresh uses read requests to the configured instance. It verifies TLS, declines redirects and keeps the token out of saved observations. It records the reported PR state and the commits in its source and target refs, including the source repository for a fork. Review remains unknown unless supplied through import. [Data Center pull requests](https://developer.atlassian.com/server/bitbucket/rest/v809/api-group-pull-requests/) · [HTTP access tokens](https://confluence.atlassian.com/bitbucketserver100/managing-http-access-tokens-1680279390.html)

The build status lookup uses the exact source commit and the instance's commit build-status listing. If the endpoint is unavailable or its response is incomplete, checks stay unknown. A same-repository comparison reads up to three pages of 100 commits in each direction using the recorded hashes. Cross-repository differences remain unknown unless provided by import. [Build statuses](https://developer.atlassian.com/server/bitbucket/rest/v1100/api-group-deprecated/) · [Commit comparison](https://developer.atlassian.com/server/bitbucket/rest/v1100/api-group-repository/#api-latest-projects-projectkey-repos-repositoryslug-compare-commits-get)

## Refresh one GitHub pull request

On a machine with an authenticated GitHub CLI, run an explicit refresh. Dailies stores the result locally under the issue you choose.

```sh
dailies repo APP-42 --github 'example/portal#14'
```

The refresh reads the pull request's head and base, compares those recorded commits, reads check runs on the head SHA, and reports the provider PR state. Results from a missing or incomplete response stay unknown. A report without usable branch data records a partial observation and preserves the last available report. Reviews and other provider evidence can still be supplied through the import format. [GitHub commit comparison](https://docs.github.com/en/rest/commits/commits#compare-two-commits) · [GitHub check runs](https://docs.github.com/en/rest/checks/runs#list-check-runs-for-a-git-reference)

The GitHub CLI supplies authentication. The refresh sends only explicit read requests to GitHub.com. The browser reads local evidence. [GitHub CLI API command](https://cli.github.com/manual/gh_api)

## Import an observation

Use the [example file](https://github.com/troylar/dailies/blob/codex/36-repository-evidence/examples/repository-observation.yaml) as a template. Set the provider, repository, pull request number, and the time your tool observed the information. Use full commit hashes in the source and target records. The source can come from a fork.

```sh
dailies repo APP-42 --from repository-observation.yaml
dailies repo APP-42 --json
dailies web
```

- **Providers** use `github`, `bitbucket-cloud`, or `bitbucket-data-center`. Repository identifiers are `host/owner/repository`. Data Center can include a port and context path before the project key and repository. The pull request repository matches the target repository.
- **Available observations** include `head` and `target`, each with a repository, branch, and commit. The optional `pr_state` records the provider state separately from the local PR. A comparison includes both full hashes and nonnegative ahead and behind counts. Omit unknown fields.
- **Review and checks** identify their own head revision. Review states are `approved`, `changes_requested`, `pending`, and `unknown`. Check states are `passed`, `failed`, `pending`, `skipped`, and `stopped`. Check names are unique within a report.
- **Offline and partial observations** contain only `version`, `provider`, `repository`, `number`, `observed_at`, and `availability`. Use the same identity to preserve the last available report. The observer's timestamp determines which report is latest.
- **Times** include a timezone. The view marks an available report stale after 30 minutes. Different reports for one PR at the same observation time are flagged as conflicting.
- **Scope** is one local issue per import. Repeat for each linked change. The browser displays up to twelve linked changes on the issue, and the CLI can list all of them.

An ahead or behind count describes the recorded commits. A comparison from other revisions stays unknown. Review or check evidence on a previous head stays labeled as such. Imports leave local PR status, review gates, Git branches, merges, and deployment records unchanged.

## Planned provider refresh

1. Allow several repository roots per project. Detect configured remotes locally. Ask when the target is ambiguous. Store the provider, host and repository identity separately from local paths and credentials.
2. Extend the explicit GitHub and Data Center refreshes and add a live Bitbucket Cloud adapter. Page through open PRs and fetch details only for changed heads. Retain the latest successful observation, timestamp, source and stale reason. Treat incomplete results as unknown. Never infer a merge from a missing PR.
3. Compare the exact PR head to its actual base, including fork targets. Without a PR use the remote’s advertised default or an explicit override. Avoid guessing `main` or `master`. Use provider comparisons or count unique commits on both sides of locally available refs. Surface missing refs and shallow history.
4. Scope approvals and checks to the observed head. Distinguish missing, pending, failed and stale evidence. Keep remote observations separate from team gates and manual decisions. Use explicit links when a feature spans several repositories.
5. Begin with manual refresh and local caching. Add opt-in polling with rate limits later. Keep the default workflow offline. Never fetch Git objects, edit the working tree, rebase, push or publish local history automatically.

Validate adapters against sample responses for forks, renamed defaults, partial pages, changed heads, stale caches, offline use and revoked access before enabling a live provider.
