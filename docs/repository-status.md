# Repository status

Dailies can import a pull request observation from a local YAML or JSON file. Use the **Repositories** tab on an issue to inspect the reported source branch, actual target, branch comparison, review, and checks. GitHub, Bitbucket Cloud and Bitbucket Data Center support explicit read-only refresh. [Connector design and follow-up](https://github.com/troylar/dailies/issues/8)

[![Repository evidence showing a target branch and previous-revision approval](images/web-repositories.png)](images/web-repositories.png)

## Compare a local branch

Before opening a pull request, check what each branch has that the other lacks. Run this from the root of a trusted Git checkout.

```bash
dailies repo-distance --worktree .
dailies repo-distance --worktree . --remote upstream --target release/2.1 --json
```

**2 ahead · 1 behind** means two commits are unique to your checkout and one is unique to the cached target. Review both histories before deciding how to integrate. Counts use [Git’s symmetric difference](https://git-scm.com/docs/git-rev-list) and exclude uncommitted edits. Even a match says nothing about current server state, merge conflicts on a newer target or required checks.

The first command follows the locally cached default for `origin`. If it is missing, specify the intended branch with `--target`. The second compares against `upstream/release/2.1`. Detached checkouts compare the checked-out commit. This CLI check never fetches, rebases, updates a Dailies issue or changes the repository evidence in the web view.

For automation, `dailies.branch-distance.v1` returns `head`, `target_commit`, `target_source`, `observed_at` and `freshness` (always `unknown`). Exit 0 with `status=compared` includes both counts. Exit 1 with `status=unknown` includes a `reason` and null counts. Check the remote and target, use a complete clone for shallow or unrelated history, or retry if a branch moved. Invalid inputs can fail before JSON output.

## Find open pull requests

If you don’t know the PR number, choose **one** repository and provider. This is an explicit network read. Use the same GitHub CLI or Data Center configuration described below. The command works outside a checkout and never opens your Dailies database.

```sh
dailies repo-open --github example/portal
dailies repo-open --bitbucket-dc PROJ/portal --json
```

Look for the source on the left and the actual target on the right. A fork can point to a release branch. For example, this change targets `release/2.1`.

```text
#7 · Draft · github.com/fork/portal:fix/email (aaaaaaaaaaaa) → github.com/example/portal:release/2.1 (bbbbbbbbbbbb)
```

To save an observation for APP-42, first confirm that #7 belongs to the issue. Then run `dailies repo APP-42 --github 'example/portal#7'` and open **Repositories** in the dashboard. Discovery alone leaves the dashboard, PR links and gates unchanged. The browser makes no provider requests.

### Read another page

Each command requests up to 25 open inbound PRs. Reuse the same provider and repository. Follow the printed continuation only as far as needed.

| Provider | First request | How to continue |
| --- | --- | --- |
| [GitHub](https://docs.github.com/en/rest/pulls/pulls#list-pull-requests) | Page 1, newest created first | Use `--page 2` after a full first page. A full final page can be followed by an empty one. |
| [Bitbucket Data Center](https://developer.atlassian.com/server/bitbucket/rest/v1000/api-group-pull-requests/) | Start 0 | Pass the returned position with `--start`. The server can skip positions or return fewer than 25 items. |

**For scripts** · `--json` returns `dailies.open-pulls.v1`. Check `provider`, `repository` and the UTC read time `observed_at`. The `cursor` names the option for the current `position`. Stop when `next` is null. Each entry in `items` includes `number`, `draft`, `head` and `target`. Each available ref has a repository, branch and full commit. Missing source evidence or draft status is null. Treat branch names as data.

Pages can change between requests. Deduplicate by provider, repository and PR number. An absent PR never proves a merge. If the request fails or the target cannot be verified, the command exits with an error. Check access and retry the same page. No local cache or automatic refresh is involved.

## Refresh one Bitbucket Cloud pull request

Use the destination workspace and repository for the [pull request](https://developer.atlassian.com/cloud/bitbucket/rest/api-group-pullrequests/). Replace `APP-42` with an existing Dailies issue.

```bash
dailies repo APP-42 --bitbucket-cloud 'team/web#7' --json
dailies repo APP-42
```

The first command reads from Bitbucket Cloud and records evidence locally. The second reads saved observations offline. Open **Repositories** on the issue to see the same evidence. Refreshing never merges a PR, changes a gate or approves work.

- **Access** is anonymous by default. For private work, have your local secret manager supply a scoped bearer access token in `DAILIES_BITBUCKET_CLOUD_TOKEN` for this process, with read access to pull requests and repositories. Leave it unset for public reads. Keep it out of issue text, arguments and files shared with the team.
- **Revisions** come from the source and destination recorded on the PR. Dailies resolves shortened hashes in the owning repository and reads [build statuses](https://developer.atlassian.com/cloud/bitbucket/rest/api-group-commit-statuses/) for the full source commit. A fork can require separate access to its source. Review remains unknown.
- **Distance** counts [commits](https://developer.atlassian.com/cloud/bitbucket/rest/api-group-commits/) unique to each side within one repository. Forks have no distance here. Each direction must fit in one complete page of at most 100 commits. Checks must fit in one complete page of at most 32 statuses. Missing or conflicting results leave that section unknown.
- **Limits** are six GET requests at most, seven seconds of socket timeout per request and 1 MiB per response. Dailies never follows redirects or pagination links. If the PR or revisions cannot be verified, the attempt is partial. Check the slug, PR number and access before retrying. Earlier evidence remains historical.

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

Use the [example file](https://github.com/troylar/dailies/blob/main/examples/repository-observation.yaml) as a template. Set the provider, repository, pull request number, and the time your tool observed the information. Use full commit hashes in the source and target records. The source can come from a fork.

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
2. Extend on-demand repository discovery to Bitbucket Cloud. Use discovery pages to refresh details only for changed heads. Retain the latest successful observation, timestamp, source and stale reason. Treat incomplete results as unknown. Never infer a merge from a missing PR.
3. Compare the exact PR head to its actual base, including fork targets. Keep live comparisons separate from the local `repo-distance` check. Avoid guessing `main` or `master`. Use provider comparisons or count unique commits on both sides of locally available refs. Surface missing refs and shallow history.
4. Scope approvals and checks to the observed head. Distinguish missing, pending, failed and stale evidence. Keep remote observations separate from team gates and manual decisions. Use explicit links when a feature spans several repositories.
5. Begin with manual refresh and local caching. Add opt-in polling with rate limits later. Keep the default workflow offline. Never fetch Git objects, edit the working tree, rebase, push or publish local history automatically.

Validate adapters against sample responses for forks, renamed defaults, partial pages, changed heads, stale caches, offline use and revoked access before enabling a live provider.

## Link repositories to a project

A project can cover several repositories. Each repository belongs to one project. Try it with a practice database.

<!-- walkthrough -->
```sh
dailies plan WEB-5 "Save a draft" --project Portal
dailies project repo Portal --add --remote git@github.com:example/portal.git
dailies project repo Portal --add --remote https://github.com/example/api
dailies project list
dailies project show Portal
```

`dailies project list` shows each project with its issue count and repositories. In a real checkout, leave out `--remote`. Dailies reads the `origin` address from the current directory, or from `--path DIR`, without contacting the remote. SSH and HTTPS addresses for the same repository count as one, so a second clone or worktree reports `already linked`. Letter case is ignored. An SSH port is dropped, and an HTTPS port stays part of the address.

A repository linked elsewhere is refused with the name of that project. Remove it there first with `dailies project repo PROJECT --remove github.com/example/portal`. Removing a link leaves issues and their history alone.

Dailies never stores a username or token from the address. It remembers where the checkout is on this computer, in the local database only. If you move the checkout, remove the link and add it again from the new place. No command prints that location, and `share` and `publish` leave out repositories entirely.

### Know the current project

Inside a linked repository, you no longer need `--project`. Every clone and worktree of it belongs to the same project:

```sh
dailies project current
dailies plan WEB-20 "Avatar upload"
```

The new issue goes to Portal, and Dailies says `Project Portal · from repository`. Dailies uses the first of these that it finds:

1. `--project NAME` on the command.
2. The `DAILIES_PROJECT` variable, which an [assistant session](assistants.md) sets for its issue.
3. The project the repository is linked to.

Without any of them, a new issue goes to Personal. `dailies project current` then says why no project was found, for example because the repository is not linked yet. If `DAILIES_PROJECT` names another project than the repository, Dailies uses it and tells you about the difference.

When you save an update from inside a linked repository, Dailies also names the project it went to. An issue from another project keeps its own project, and the message says so.

`dailies project current` only reads the local Git configuration and your database. It never contacts the remote. With `--json` it returns `project`, its permanent `id`, `source` (`env`, `repository` or `none`), `remote`, `reason` and `conflicts`. `dailies info --json` includes the same details in `project`, and `dailies plan --json` adds `project_source`.

With `--json`, `project list` and `project show` return `id`, `project`, `issues` and `repos`, where each repository has `remote`, `added` (seconds since 1970) and `actor`. The `id` is [permanent](web.md#local-identity). It is `null` for a project from an earlier version until the next change to that project.
