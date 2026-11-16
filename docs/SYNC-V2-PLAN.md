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

- Private draft PR #1; installed scheduler and public ROMarr fork remain unchanged.
- Verified v2 classification, REST/Git source integrity, and exact-blob scanner
  adjudication: **47 decision tests PASS** on GitHub Actions head
  `3acbd32923519be61cdeeeeb51a6d3ff646bf470`.
- Source discrepancy confirmed using authenticated GitHub REST: Git transport
  repeatedly advertised `b142c40` while REST upstream main advanced through
  `ee3636a` to `8ca782f`. The Git-transport commit is not a descendant
  of the previously accepted upstream baseline; do not use it as a merge tip.
- Isolated exact REST-pinned non-force merge successfully constructed for
  fork `74755b3` + upstream `8ca782f`; the merged tree SHA was
  `b534f08317385673d0b061f95a6921745756b93c`. The candidate's commit
  SHA varies with runner Git committer timestamps, so the tree and exact two
  parents, not an earlier candidate SHA, identify equivalent content.
- The pinned Gitleaks v8.30.1 amd64 container digest is independently
  confirmed from the official package listing. Initial full-tree scan found
  two `generic-api-key` hits in `tests/test_totp.py`, at lines 23 and 50.
  The corresponding file blob `8c6724d5ed3be5e3687a22cbc6aca533d435b96e`
  is byte-identical on both source tips, and contains public synthetic TOTP
  fixtures. A narrowly scoped deterministic adjudication permits exactly
  those two findings **only while the blob is unchanged**. Other scanner
  findings or changes fail closed.
- Live [validation run 43787962862](https://github.com/TenchiMisaki/romarr-fork-sync/actions/runs/43787962862)
  completed the isolated merge, full-tree scanner/adjudication, Git history
  scanner (exact merge-base through candidate), and source test prerequisite
  installation with success. **Full Python test stage was running at the
  latest observation**; its final result must be rechecked and not inferred.
- Git ref disagreement is recorded in the staging manifest, with
  `promotion_authorized=false`. The REST-pinned candidate is for isolated
  testing only; it grants no unattended write permission.

**Remaining:** exact-candidate Python results, independent privacy/provenance
review, Docker/image and Windows/native EXE acceptance, evidence transfer
and exact-head promotion with fresh source verification, negative-path
security tests, failure deduplication, and approved private policy amendment.
Do not publish, deploy, or activate unattended merging until all required
gates are independently accepted.

## Rollback

Close this PR or revert its commits. The installed controller remains
`scripts/sync.py` and `.github/workflows/romarr-sync.yml` at existing main.
