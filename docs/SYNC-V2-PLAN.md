# Fork-main sync v2: staged implementation

Status: **staged only**. This branch and PR must not change the installed
`romarr-sync.yml` scheduler or fork `main` until the full acceptance gates pass.

## Target behavior

- Identical: success/no-op.
- Fork behind only with verified ancestry: existing non-force fast-forward.
- Fork ahead only with verified ancestry: success/no-op, preserving fork commits.
- Diverged: construct a merge in an isolated unprivileged Git checkout, without
  passing a write credential to the job that executes merged ROMarr source.
- Failed checks, unexpected paths, ambiguous ancestry, moving tips, or conflict:
  block the dependent write; preserve existing refs and report the reason.

## Security and release gates not yet implemented or accepted

1. Fetch pinned public refs and create a two-parent merge candidate without push.
2. Locally scan complete outgoing commits and working tree using a version/digest
   pinned secret scanner; independently review paths, privacy and provenance.
3. Run exact-source native tests, Docker/image checks and Windows/native EXE
   checks on the *candidate*, not separate upstream/fork heads.
4. Collect and independently verify full test results and candidate identity.
5. Recheck upstream and fork refs, expected merge parents/tree and permissions
   in a privileged promotion job. Never execute candidate code with the write
   token. Use an ordinary non-force update and verify both parent histories.
6. Make schedule no-op on unchanged upstream SHA / accepted ancestor state;
   deduplicate failed source pairs to avoid repeated failure alerts.
7. Add negative-path acceptance tests: conflict, fake/changed SHA, leaked secret,
   missing scanner, stale test evidence, unavailable/changed refs and push rejection.
8. Obtain and publish separately reviewed changes to the protected Homelab
   GitHub procedure before extending standing unattended merge authorization.

## Current scope and verified staging evidence

- Strict pure classifier and 15 regression tests: **PASS** on GitHub Actions.
- Unprivileged, disposable Git checkout that fetches the exact observed source
  SHAs and requires two stable remote observations with at most three attempts.
- Verified non-force candidate construction only when current upstream history
  descends from the last accepted upstream parent and independent REST/Git refs
  agree. No candidate source is run with a write credential.
- Staged pinned Gitleaks whole-tree scan and merged-source Python test steps:
  **NOT EXECUTED** because source identity/history blocked in live probe.
- Docker image builds, Windows native EXE validation, history secret scanning,
  independent privacy review, evidence promotion and non-force publishing:
  **NOT IMPLEMENTED / NOT TESTED**.

Observed 2026-11-16 UTC: REST upstream main returned `ee3636a`, while Git
transport repeatedly advertised `b142c40`. The latter is 511 commits behind
and one ahead of the former in verified GitHub comparison. The initial disposable
merge conflicted on binary `docs/img/hub-plugins.png`. A stronger trusted
baseline gate then blocked the candidate before any scanner/test step at
`00b00d62105503e911672c8412add31a71e62b58`.
Do not presume this is an ordinary new upstream revision or a confirmed
force-push; reconcile the two different ref observations first.

No automatic merge promotion, fork-main changes, production updates, or relaxed
guardrails are included. The installed scheduled workflow remains unchanged.

## Rollback

Close this PR or revert its commits. The installed controller remains
`scripts/sync.py` and `.github/workflows/romarr-sync.yml` at existing main.
