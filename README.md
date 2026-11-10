# ROMarr Fork — Safe Main Synchronization

This **private automation repository** maintains `TenchiMisaki/romarr:main` in sync with `BlizzHacker/romarr:main` without adding automation code to the ROMarr fork.

The workflow is `.github/workflows/romarr-sync.yml`; the implementation is `scripts/sync.py`, with regression tests in `tests/test_sync.py`. It checks at **11 and 41 minutes past each hour (UTC)**. GitHub may occasionally delay a scheduled run.

## Safety and scope

- Only `TenchiMisaki/romarr:main` can be changed; PR and review branches are untouched.
- Verify the upstream and fork repository identities, default branches, fork parent, and exact Git commits.
- If already identical, do nothing. If the fork is only behind, accept a **non-force fast-forward** after rechecking both heads.
- If ahead, diverged, ambiguous, unavailable, or inconsistent, **stop without writing**.
- Read operations have bounded retries. Write operations are **never automatically retried**.
- Production Docker, PR merges, GitHub issues, and project documentation are outside this workflow.

**Scheduled writes are disarmed unless the repository Actions variable `ROMARR_SYNC_ENABLED` is set to `true`.** A secret alone does not enable writes.

## One-time activation

1. Create a **fine-grained GitHub personal access token** owned by `TenchiMisaki`. Limit repository access to **only `TenchiMisaki/romarr`**, with repository **Contents: Read and write**. Prefer a limited lifetime and rotate before expiration. Never store this token in git, chat, or issue comments.
2. In this **private `romarr-fork-sync` repository**, go to **Settings → Secrets and variables → Actions → Secrets → New repository secret**. Name it `ROMARR_FORK_TOKEN` and enter the token.
3. Open **Actions → ROMarr fork main safe sync → Run workflow** and leave `dry_run` checked. Verify the expected repository identity, current commits, and **PASS: already synchronized** or **PASS: DRY RUN**. A dry run never changes ROMarr.
4. Only after the dry run and standing authorization are accepted, open **Settings → Secrets and variables → Actions → Variables** and create `ROMARR_SYNC_ENABLED` with value `true`.
5. Check the first scheduled run and confirm the result. For failures, inspect the GitHub Actions run logs; do not force a Git sync.

## Emergency stop and recovery

Remove or set `ROMARR_SYNC_ENABLED` to anything other than `true` to disarm future writes. For immediate cancellation, disable the workflow in GitHub Actions. Never use a force push or a reset to recover from an unexpected state. Reinspect the actual refs and investigate before a separately approved repair.

## Verification limits

The original implementation package passed local Python compilation, all **9** decision-regression tests, YAML parsing, and ZIP checksums. Exact Git blob SHAs were checked before publication. **GitHub runner execution, token permissions, dry-run API access, scheduled delivery, and a real fast-forward are not yet verified.**

[GitHub Actions workflow trigger documentation](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows) · [GitHub API — updating Git refs](https://docs.github.com/en/rest/git/refs)
