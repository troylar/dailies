# Release Dailies

A version tag identifies a single commit. The Release workflow builds the distributions, runs the same checks as a pull request, then waits for approval before uploading those files to PyPI.

## What runs

| Event | Result |
| --- | --- |
| Feature branch push | Check issue references for new commits |
| Pull request, merge queue or main push | Run CI and report **Dailies CI** |
| Manual CI run | Verify the selected revision without publishing |
| New annotated `vX.Y.Z` tag on a commit reachable from main | Run CI, wait for the `pypi` reviewer and publish the approved files |

CI checks issue references, workflow syntax, formatting and the release version. It builds a source archive and then builds the wheel from that archive. For both distributions, the verifier checks the package name, version and Python requirement, rejects missing, duplicate or unexpected files, and compares every file under `dailies/` byte for byte with the checkout. A separate smoke test runs the installed CLI.

Linux jobs install that same wheel on Python 3.11 through 3.15. macOS runs Python 3.13. The Linux 3.13 job enforces 100% package line and branch coverage and checks the handbook, examples, CLI and 100,000-task fixture.

The aggregate check fails if any dependency fails, is cancelled or is skipped. After the workflow first runs, make **Dailies CI** a required check for main in the repository rules. Keep the issue reference in the final squash or merge message.

## Configure once

1. In GitHub, restrict the `pypi` environment to tags matching `v*`. Require a reviewer and disable administrator bypass. Restrict release tag creation to maintainers and block tag updates and deletions in repository rules.
2. In the [existing project’s PyPI publishing settings](https://pypi.org/manage/project/dailies-tracker/settings/publishing/), add a GitHub trusted publisher. Set owner `troylar`, repository `dailies`, workflow `release.yml` and environment `pypi`. Use the filename only. Confirm the saved entry before tagging.
3. Keep publishing credentials out of the repository. Only the gated publish job requests an OIDC token. It downloads the artifact by ID without checking out project code or building again. See [PyPI Trusted Publishing](https://docs.pypi.org/trusted-publishers/adding-a-publisher/) and [GitHub environments](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments).

## Prepare a release

Use a release issue. Set the same stable version in `pyproject.toml`, `dailies/__init__.py` and the first entry of `dailies/changelog.py`. Mark that entry `Released`, link the changes to their issues, and update the installation and upgrade instructions. Keep previous entries intact. Development versions such as `0.3.0.dev0` must remain `Preview` and cannot publish.

On Python 3.13, follow [the documentation checks](maintainers.md), regenerate the reference and captures, and build into a new directory.

```sh
python -m tools.reference
python -m tools.screens --refresh
out=$(mktemp -d)
uv build --out-dir "$out"
python -m tools.release --dist "$out"
```

Merge the reviewed release change. Confirm the exact commit on main has passed CI and verify that the version is unused on PyPI and GitHub. Set `VERSION` to the approved stable version and `ISSUE` to its Dailies issue number. From a clean checkout of that commit run the following commands.

```sh
git fetch origin main --tags
test "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" &&
  git tag -a "v${VERSION:?}" -m "Dailies $VERSION (Refs #${ISSUE:?})" &&
  python -m tools.release --tag "v$VERSION" &&
  git push origin "refs/tags/v$VERSION"
```

## Approve and verify

Open the **Release** run. Check the commit, annotated tag, CI results and artifact SHA256SUMS. Review the package contents and changelog. Approve the `pypi` environment only when ready. The job checks the tag object again, verifies both checksums, and publishes with attestations. A separate **Verify public PyPI files** job polls the public index and compares both reported digests with the CI manifest. It retries temporary errors and partial listings for a bounded period. An unexpected file or hash mismatch fails immediately.

If CI fails, inspect the failed job before approving anything. If publishing fails, check which files are already on PyPI. Retry a transient failure only after verifying nothing was uploaded. For a partial upload, compare digests with the approved bundle and resolve the missing file separately. If a published package is incorrect, prepare a new patch release. Never move a published tag or reuse a published filename.

## Retry public verification

If **Publish** passed and **Verify public PyPI files** timed out, the package upload is complete. Re-run only **Verify public PyPI files** in GitHub Actions while the verified bundle is retained. GitHub reuses the successful CI and Publish job outputs. [Re-run a specific job](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/re-run-workflows-and-jobs#re-running-a-specific-job-in-a-workflow).

If you saved the CI manifest, verify from a checkout of this guide without requesting an upload.

```sh
python -m tools.verify_publication 0.4.0 /path/to/SHA256SUMS
```

Use your actual release version and its approved manifest. Keep the manifest with the release record so you can verify after GitHub's artifact retention expires. An unexpected filename or digest requires investigation before taking any further release action.

## Historical baseline

[Version 0.2.0](https://github.com/troylar/dailies/tree/v0.2.0) predates this workflow. Its annotated tag points to commit `2af54655110137446597f6b3c5672bdb700bcc8c` on the original milestones branch. Both rebuilt files matched [the published distribution](https://pypi.org/project/dailies-tracker/0.2.0/#files). The tag records their SHA-256 digests. No package was republished.
