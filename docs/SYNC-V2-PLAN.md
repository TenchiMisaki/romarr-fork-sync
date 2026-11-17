# Fork-main sync v2: staged implementation (historical)

## November 17, 2026 — exact fixture exception approved; isolated wiring staged

The owner explicitly approved the exact proposal after reviewing its public
source identity, finding location and dormant implementation. This approval
covers only `generic-api-key` at `tests/soundtracks_support.py:18`, Git blob
`be5413a930121e137664633f64ddcbf482deccf9`, alongside the two existing exact
TOTP findings. It does not authorize a generic exclusion, merge, unattended
activation, public fork update, or revival of the retired publisher.

The review branch now wires the exception into the tree and raw-history gates.
The tree CLI hashes the actual regular fixture bytes with Git filters disabled.
The history gate binds the extra finding to the exact SHA-named raw blob,
rule and start/end line; every per-blob scanner canary remains mandatory.
Changed blobs, paths, rules, line extents, extra/duplicate findings, scanner
failures and missing coverage still block.

Verification at this checkpoint: **36 focused controller tests PASS** on local
Python 3.15; the original failed candidate's redacted tree report passes only
with the exact independently hashed files, and its historical report verifies
all 70 canaries plus the single approved fixture. The original failed merge
commit was also independently reconstructed exactly as
`e514c47165bd8c96f395f672150f387ee30ca69f`, without changing the checkout.
Full current-source hosted acceptance and new exact-head CodeRabbit review are
pending; prior successful source/platform evidence is not transplanted to
newer source. Earlier NOT APPROVED and dormant checkpoints below remain
historical. The approval and wiring do not imply default-branch installation.

**Continuation:** complete full isolated source/security/Python/Docker/Windows/
object-transfer CI and exact-head review; correct legitimate findings, preserve
private reports and previous artifacts, then report the next owner gate.
No Project 2 repository, backlog, workflows or documentation are part of this
workstream. No merge, public ref update, production change or activation.

## November 17, 2026 security-failure investigation — exception NOT APPROVED

This focused owner-requested investigation supersedes any inference that the
November 16 candidate-specific scan result validates later source. The retired
merge-publisher design remains retired; the active fast-forward publication hold
and all independent source/review/test gates remain unchanged.

- Failed run [44081334526](https://github.com/TenchiMisaki/romarr-fork-sync/actions/runs/44081334526),
  controller `44150c0893add69162dbf8b4fb294af399be1884`, failed candidate
  `e514c47165bd8c96f395f672150f387ee30ca69f`.
- Reconstructed pinned fork `0e48c8855fbba318103f1b9986275eb2bb614580` plus
  upstream `4575141937f06d8091b0297caac53b57b4d351e3` in a fresh checkout.
  Clean reconstructed tree exactly matched failed tree
  `eaf08e71aeb37f24f97ce05acc9319892dd4cda8`. The original ephemeral commit
  object was unavailable; the reconstructed merge has a different commit SHA.
- Official-checksum-verified Windows Gitleaks 8.30.1, with the pinned controller
  trusted default configuration, empty external ignore file, allow-comments
  disabled and full redaction, reproduced three findings. This is native Windows
  same-version/tree reproduction, not a rerun of the digest-pinned Linux image.
- Third match: **generic-api-key / tests/soundtracks_support.py / line 18**,
  exact blob `be5413a930121e137664633f64ddcbf482deccf9`. Independently retrieved
  public upstream introduction
  [4ca16cd0](https://github.com/BlizzHacker/romarr/commit/4ca16cd0810b56699d6808f2b67909213fd76710);
  the public blob bytes match both pinned upstream and candidate. Source callers
  use this constant for a loopback-only fake RomM server and credential-redaction
  tests. **Synthetic test credential; no genuine credential exposure identified
  in this focused trace.** The two TOTP findings are unchanged. No finding values,
  raw scanner reports or private source-test logs are published.
- Existing trusted history exporter covered all 70 newly reachable blobs from
  the pinned old fork head. Every blob produced exactly its expected canary;
  the only additional match was the same soundtrack blob/rule/line. The
  filename-sensitive traversal found zero eligible aliases; its scan exited zero
  with zero findings. **Active history adjudication still blocks the unapproved
  extra fixture**; this investigation is not a publication PASS.
- Dormant `scripts/proposed_soundtrack_fixture.py` models precisely the three
  working-tree findings and one historical fixture match, preserving every
  required per-blob canary. It has no CLI, workflow import, credential or write
  path. The existing active tree/history evaluators are unchanged.
- Local Python 3.15 focused controller regressions: **22 PASS** (9 existing,
  13 new), including default rejection, changed identities/metadata/counts,
  traversal, duplicates, extra history matches and missing canaries. The real
  redacted reports also matched the proposed evaluators while the active tree
  evaluator rejected them. Broad local suite: **INCOMPLETE / NOT PASS**; bounded
  run terminated and a fail-fast diagnosis reached an unchanged POSIX
  pipe-selector preflight incompatible with Windows. Hosted Linux controller CI
  and exact-head CodeRabbit review remain separate pending gates.
- The failed hosted run skipped candidate history/Python, Windows, Docker and
  Git-object verification and produced no verified artifact. Preserve the
  November 16 successful run and its retained artifact unchanged.

**Exact continuation:** complete private review of this dormant proposal and
hosted controller regressions. A separately approved exception decision must
identify the exact public blob, path, rule, line and finding set above. Only then
prepare a separately reviewed wiring change that independently hashes the actual
fixture files, retains strict tree/history canary coverage, and passes full
current-source acceptance. Do not infer approval from the dormant model, merge
this review, change public refs, activate unattended tests or revive the retired
publisher.

> **SUPERSEDED DESIGN — November 16, 2026 PST.** The owner chose the simpler
> **safe fast-forward or notify** model: identical = no-op; verified behind-only =
> non-force fast-forward only after the effective security gates pass; ahead-only
> = preserve and no-op; diverged, uncertain, or failed verification = no write
> and actionable notification. **Do not implement or activate an unattended
> two-parent merge publisher.** Private PRs #3 and #4 added credential-redirect
> protection and a *read-only, not-yet-wired* Git path preflight. The existing
> scheduler remains fast-forward-only, and public fork `main` was not modified.
> The historical staging details below are preserved for engineering provenance,
> **not an operative release plan**. Effective security publication rules in
> the current Homelab `00` and `70` documents remain binding until separately
> reviewed, owner-approved replacement text is published and read back.

Historical status (before the November 16 change): **staged only**. This branch and PR must not change the installed
`romarr-sync.yml` scheduler or fork `main` until the full acceptance gates pass.

## Superseded v2 target behavior (historical only)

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

- Private draft PR #1 only. No installed scheduler, ROMarr fork `main`,
  container, deployment, or public repository changes.
- The full [validation run 43788781624](https://github.com/TenchiMisaki/romarr-fork-sync/actions/runs/43788781624)
  **PASS** at private controller SHA `b3fb6be` with isolated non-force merge,
  pinned Gitleaks working-tree/history checks, Python suite, exact-source
  private artifact transfer, Alpine and browser Docker build/health/auth smoke,
  Windows launcher and .NET server-address checks, self-contained desktop
  package, and real native Windows EXE smoke proof.
- The [earlier full Python run 43787962862](https://github.com/TenchiMisaki/romarr-fork-sync/actions/runs/43787962862)
  recorded **4,132 passed, 23 skipped, 1 deselected**, with scanner and Git
  history checks passed, for fork `74755b3` plus upstream `8ca782f`.
- Gitleaks initially found two synthetic public RFC TOTP fixture tokens
  in `tests/test_totp.py` lines 23/50; the exact known public blob
  `8c6724d5ed3be5e3687a22cbc6aca533d435b96e` is identical on both
  reviewed source tips. The staging adjudicator accepts those two specific
  rule/path/line/blob findings only, blocking any others. An actual public
  write remains subject to independent review and approval of the exception.
- Authenticated GitHub REST and Git transport advertised disagreeing upstream
  `main` refs (`8ca782f` versus `b142c40` at the initial accepted
  staging run). The runner fetches the exact REST-pinned commit to test source,
  verifies its object and accepted upstream baseline, and records disagreement.
  **No merge promotion is permitted while the discrepancy persists.**
- Latest direct upstream REST observation advanced to `740afe2`, while
  personal fork `main` remained `74755b3`. Do not reuse earlier
  cross-platform acceptance for this new upstream SHA.
- One intermediate Python test run failed in a shared-`time.sleep`
  monkeypatch test. The test passed elsewhere on the exact merged tree.
  Current staging runs it in a separate Python process and executes all other
  tests afterward; inspect latest execution receipts for a conclusive result.
- The privately staged `scripts/promotion_gate.py` is **pure and write-free**:
  it rejects stale or independently inconsistent heads, changed merge parents
  or trees, incomplete source/test/scanner/review evidence, missing explicit
  accepted policy, missing specific authorization and unsafe credential
  boundaries. The associated negative-path tests were added at
  `581ac82cf48536e941427ef1d95f12d411552abe`.
  **Latest-head execution result: NOT VERIFIED at the time of this note.**
  Inputs are untrusted claims; independently verified live data and
  evidence binding are still needed in an eventual privileged publisher.
- Notification policy now includes an explicit delivery-receipt state transition.
  [Run 43790805601](https://github.com/TenchiMisaki/romarr-fork-sync/actions/runs/43790805601)
  verified **90/90 pure policy tests PASS** at controller
  `cf9043ee0f665bdb0faa1fcc792d0447d0c7d456`. Tested negative
  paths include failed send, missing receipt, changed refs, expired/rolled-back
  clock, failed recovery delivery, stale decisions and invalid timestamp types.
  This is **not** an installed notification scheduler; external delivery receipts,
  secure durable state/locking and atomic persistence remain **NOT TESTED**.
- GitHub fork-main fast-forward-only scheduler remains the only installed
  path, with its original scope and existing failure behavior. The staging
  PR does not enable a replacement unattended scheduler.

## 2026-11-15/16 completion-phase engineering checkpoint

**Latest staging implementation SHA:** `e617c5c26dcd82cdc454cd4b4ac12e3425669a19`
([validation run 43793931831](https://github.com/TenchiMisaki/romarr-fork-sync/actions/runs/43793931831)).
At last verification, the **policy job PASS: 115/115**; the exact-candidate
Python/platform jobs were still executing. Do not promote a pending run.

- `scripts/verified_git_bundle.py` preserves the **actual candidate commit**,
  its exact Git tree and both parents as an internal private artifact and
  verifies it without checking out candidate code or supplying a write token.
  [Run 43792723104](https://github.com/TenchiMisaki/romarr-fork-sync/actions/runs/43792723104)
  **PASS** for all five staging jobs, including the read-only object-transfer
  preflight, at controller `8aecebc`.
- `scripts/publisher_transaction.py` models the documented GraphQL
  `updateRefs` atomic compare-and-swap using exact `beforeOid`,
  `afterOid`, `refs/heads/main`, and `force=false`. Its pure tests
  block stale tips, unverified object import, wrong parent/tree, missing
  policy approval, altered protection, incomplete validation and failed
  independent readback. **The code does not issue GitHub writes or import
  commits to the public destination.** Inputs are claims until a separate
  trusted evidence collector independently attests them.
- The existing `scripts/sync.py` is patched **on this draft branch only**
  to treat verified AHEAD ONLY as a successful preserve-and-no-write outcome.
  Invalid ancestry/ambiguous states still block; DIVERGED remains blocked
  until the separately approved publisher is installed.
- **Confirmed release blocker:** GitHub REST branch metadata identifies
  the public fork's `main` as protected, but the connected integration's
  branch-protection API returns HTTP 403. Specific required checks/permissions
  cannot be independently certified in this access context. Do not disable,
  bypass or assume compliance.
- **Confirmed source-integrity restriction:** GitHub Git-transport and
  authenticated REST advertised different official `main` SHAs during prior
  live runs. The REST-pinned candidate may be tested read-only, but the
  current publisher gate specifically rejects unresolved transport
  disagreement. A future accepted reconciliation requires its own security
  review, regression tests and owner-approved policy.
- **No trusted publisher exists yet.** The default-branch code, separate
  credential scope, isolated Actions environment, readback/error handling,
  exact run-bound attestation, validated public payload/privacy review and
  required protected documentation amendment are not installed/accepted.
  **A green five-job staging run does not make these checks PASS.**

## Superseded v2 acceptance gates — historical only

1. Confirm exact current-head CI results, actual review findings and source
   provenance; no inferred PASS from old commits.
2. Complete independent outgoing-source privacy/provenance and authorized
   fixture-exception review, including negative scanner cases.
3. Implement independently verified source/test/artifact receipts and secure,
   credential-separated expected-head publication. Do not execute candidate
   source with publisher credentials or treat policy-test booleans as proof.
4. Prove changed-tip, race, missing test, false PASS, corrupted artifact,
   permission, 409/422/conflict, duplicate run and readback failure cases.
5. Resolve Git-vs-REST ref identity for a publishable candidate.
6. Add scheduled idempotency and deduplication of previously rejected source
   pairs without obscuring real new issues or disabling notifications.
7. Obtain a separately approved effective policy amendment and verify
   approved staging promotion/dry-run before any unattended merge action.

## Rollback

Close this PR or revert its commits. The installed controller remains
`scripts/sync.py` and `.github/workflows/romarr-sync.yml` at existing main.
