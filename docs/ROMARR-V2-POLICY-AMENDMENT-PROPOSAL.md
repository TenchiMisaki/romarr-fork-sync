# ROMarr fork-main synchronization — superseded protected policy proposal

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

**Historical November 15 status (superseded November 16):** APPROVED IN PRINCIPLE / DRAFTED ONLY. The owner explicitly approved a narrowly scoped automated public-content privacy exception and asked to correct other overly narrow rules. This document is a **candidate amendment**, not a change to authoritative Project Knowledge, OneDrive, Project Instructions, installed GitHub automation or the public fork. The exact replacements and publication preflight still follow current `00` §2.

**Former proposed publication targets — DO NOT APPLY THIS SUPERSEDED DRAFT:** `70-Homelab-GitHub-Issue-Reporting-Standard-CURRENT.md` effective layer, and one short cross-reference/decision pointer in `00-Homelab-Index-CURRENT.md`. No edits to sections `90`, immutable history, raw `99-` evidence, archives, host/runtime references, or unrelated documents.

## A1 — `70` §0.7: narrowly scoped automated upstream-source publication gate

**Insert immediately after existing inherited-official-upstream paragraph.** It qualifies §0.7 item 3 only for this narrow case, not all public content or PRs.

> **Owner-approved narrow fork-main upstream-sync exception (November 15, 2026 PST; implementation not yet accepted).** For **only** the private `TenchiMisaki/romarr-fork-sync` controller updating the existing public `TenchiMisaki/romarr:main` with independently verified commits from `BlizzHacker/romarr:main`, the normal per-write *human* privacy/path review in item 3 may be replaced by independently executed, version-pinned, fail-closed automated privacy/path scanning and security policy checks **only when all the following are true**:
>
> 1. The actual outgoing commit graph, tree, changed paths, newly reachable history, generated metadata and transfer artifact are pinned by SHA and verified. The only newly introduced upstream content is already publicly reachable from the official upstream repository at the exact independently verified SHA. Any retained fork-only source must already exist at the exact original public fork head, with no unreviewed new fork-authored content introduced by the candidate.
> 2. Scan **both** actual outgoing tree and full newly reachable commit history with the approved scanner revision/digest, plus independently implemented path, filename, size, symlink/LFS/metadata and disclosure-risk checks that block private Homelab or workplace data. Newly added unexpected executables/workflows, privileged Actions/permissions, credentials, deployment hooks, and high-risk paths require human security review; automation does not invent approval.
> 3. A known false-positive exception is accepted **only for a separately approved, immutable exact file blob + detection rule + lines + finding count**, with clear public/synthetic provenance. Changed or extra findings block publication. No generalized tests-directory exclusion, scanner disablement, protection bypass or discretionary automatic warning waiver.
> 4. Source identities, branch tips, ancestry, comparison, two-parent merge commit, tree, test results and job provenance must all agree. Run the merged source's applicable isolated Python, Docker and Windows validations under unprivileged jobs **without any publication credential**. Execute untrusted code only inside appropriately isolated test jobs.
> 5. A trusted publisher independent of the untrusted candidate validates exact-run receipts, protection/ruleset requirements, permissions, source and target refs and security evidence. It updates the protected target **only** via a supported non-force exact-old-head conditional ref operation after the exact verified commit object is available at the destination, and independently reads back the resulting head and parent/tree identity. No force-push, branch-rule bypass, silent retry on ambiguous writes or changes to production services.
> 6. If any condition is unverified, inconsistent, unexpected, or fails, **BLOCK** that write, preserve public fork `main` and all source history, and surface an actionable sanitized alert. Newly introduced fork-specific content, new/ambiguous or private-origin source, upstream Git/REST identity disagreement, security exceptions, unexpected changed paths, secrets, and changed protection requirements retain an explicit human decision/review.
>
> This exception is **scope-specific approval of a review *method***, not a claim that a green CI job proves the security gate, not permission for unrelated branches/repos/issues/PRs/releases, and not an automatic override of the protection and owner authorization rules in `00`, `10`, or this document. Keep the existing manual gate for every other public write. **Effective only after** the publisher implementation, security acceptance, protected documentation publication and independent readback are each verified. Until then item 3 remains operative in full.

**Modify the first clause of §0.7 item 3 only** to read:

> **Verify before exposure, in the appropriate mode.** Unless the exact operation satisfies the separately accepted narrow ROMarr fork-main exception above, code, file, archive, branch or commit uploads require a locally verified read-only secret scan of the actual outgoing content/history plus an independent manual privacy/path/file review. For the exception, require all its independently verified automated gates instead. Failure, lack of evidence or ambiguous scope remains **SECURITY GATE: BLOCKED**.

Retain item 3's current safeguards for public text, no post-push substitution, and no execution of untrusted code solely for scanning.

## A2 — `70` §0.3: classify divergence without blanket prohibition

**Replace only §0.3 step 3's AHEAD ONLY/DIVERGED sentence:**

> **AHEAD ONLY:** after verified ancestry, preserve fork-only commits and record a successful, write-free no-op; do not call expected fork-only commits a sync failure. **DIVERGED:** preserve both histories. If and only if the owner-approved v2 fork-main controller is independently installed, authorized and fully accepted under the narrow §0.7 exception and §0.4 release gates, it may prepare and promote a non-force, exact-two-parent merge after complete validation. Otherwise report **MERGE CANDIDATE — NOT PUBLISHED / BLOCKED** and retain the current public ref. **UNKNOWN/conflict/auth/rate-limit:** block the dependent write.

**Replace the historical November 11 standing-authorization paragraph's final restriction with this qualification:**

> The original November 11 standing authorization remains **behind-only fast-forward** and does not independently authorize an ahead/diverged merge. The owner's November 15 approval **allows development and approval of a separately gated v2 scope**, but unattended merge writes are not enabled by a documentation proposal or staging-test PASS. Contributor/review branches and upstream-facing submissions keep separate permissions.

Do not rewrite old dated evidence into new live installation claims.

## A3 — `70` §0.4: retain installed history and add v2 replacement gates

**Add a new clearly labeled subsection *after* the existing §0.4 historical/installed behavior:**

> **Proposed successor — fork-main validated merge v2 (OWNER SCOPE APPROVED; NOT INSTALLED).** Private draft `TenchiMisaki/romarr-fork-sync` PR #1 stages ancestry classification, private exact-Git-object artifacts, full security/Python/Docker/Windows validation and non-writing publication-policy tests. It is **not** the currently installed scheduler. Existing `romarr-sync.yml` and default-branch `scripts/sync.py` remain the original behind-only writer until the approved replacement is explicitly published, tested and enabled.
>
> In the accepted successor, IDENTICAL and AHEAD ONLY are successful no-op states; BEHIND ONLY permits verified non-force fast-forward with exact-head readback; DIVERGED permits only a validated, non-force, exact-two-parent merge through the credential-separated trusted publisher after §0.7's narrow security exception and all applicable branch protection requirements. Failed or missing gates stop publication, preserve source refs, and emit a sanitized failure receipt. Duplicate alerts may be suppressed only after verified delivery with bounded re-alert and recovery behavior. All control variables, credentials and emergency disarm must be demonstrated in the effective installed revision, not assumed from prototype code or old runs.
>
> **Activation acceptance:** independently verify all jobs at the **exact installed controller HEAD**; exact artifact/commit/parent/tree provenance and scanner scope; manual review of any required exceptions; current Git/REST refs and destination branch rules; target credential isolation; known-good source and old-head lease; write conflict/timeout/recovery tests; independent readback; owner-approved policy and emergency disable; and successful staged end-to-end dry-run. **No protected-branch bypass.** Do not switch the installed schedule before these gates pass.

## A4 — `70` §1.6: remove duplicative strict default-branch prohibition

**Replace the §1.6 step 2 sentence beginning `For a verified behind-only personal-fork main` and subsequent AHEAD/DIVERGED blanket block with:**

> For fork **default-branch** synchronization, use the exact, effective installed authority under §§0.3–0.4. A verified AHEAD ONLY state is a preserve-and-no-write outcome, not an error; a DIVERGED state is eligible for automatic publication **only after** the separately accepted successor with the §0.7 security gate is installed and its publication evidence passes. Until activation, the original behind-only fast-forward rule remains binding. This does **not** authorize modifying or promoting contributor/review/upstream-PR-connected branches: those require their existing separate approvals and exact-head review gates.

## A5 — `00` index: one decision pointer, not a second procedure

**Add a brief current decision-register entry with ID `HL-GIT-SYNC-V2`:**

> **Owner-approved direction November 15, 2026 PST:** develop a private, credential-isolated, validated non-force upstream-to-personal-fork `main` sync successor that safely preserves fork-only commits. The narrow **automated** pre-publication review *method* may replace per-write human review only for independently verified, already-public upstream content under `70` §0.7, with no new fork-authored source in the outgoing candidate; all other public writes retain human review. Required source/payload/secret/privacy and test gates, branch protection, publisher attestation, expected-head transaction and recovery remain mandatory. **Policy direction approved; current protected-document publication, trusted publisher installation, unattended merge acceptance and live write NOT VERIFIED.** Canonical detail: `70` §§0.3–0.4, 0.7, 1.6.

**Do not relax `00` §2's independent protected-document approval, exact-diff, expected-original-hash and Project Knowledge/OneDrive readback gates.** Nothing in this package replaces the protected originals.

## Other rules reviewed for possible overrestriction — retain, not loosen now

- `70` §2.2 upstream-connected contributor-branch promotion: separate owner approval is warranted because it immediately changes a live upstream PR.
- `70` §1.6 exact-head CodeRabbit and validation gates: do not replace review evidence with generic green CI.
- `00` §1.2 user-only critical decisions and §2 protected-document publishing: necessary to stop consequential security/production/publication changes and prevent cloud revision clobbering.
- `10` production host/guest targeting, no-force, backup/recovery, `50` production/preview isolation, `60` update/backup scheduling: not barriers to GitHub fork-only sync; no change recommended.
- `80` immutable history/archive retirement: no archival deletion or alteration proposed.

## Current evidence and independent remaining work

- [GitHub Actions #43794437143](https://github.com/TenchiMisaki/romarr-fork-sync/actions/runs/43794437143): **five jobs PASS** at private controller `a007a3bc4bc695f956852e74d748c79f3a833d36`. Tests support staging, not live write authorization.
- The draft includes a **pure, no-write** GraphQL expected-head publication request contract and tests, **not** a credential-bearing publisher with independent evidence attestation.
- Connected GitHub branch protection endpoint for the public fork returned **HTTP 403**; do not infer rule bypass or compliance. Public fork's main tip and exact publisher permission must be reverified.
- Earlier authenticated official GitHub REST and Git transport returned discrepant upstream `main` SHAs; the candidate may be tested read-only, but its manifest disallows promotion until resolved.
- The original privacy/security exception's exact scan policy, known fixture exception review, audit findings and owner approval apply separately from GitHub Actions completion.
- This proposed replacement requires **current exact-file SHA-256 baseline**, full before/after diff, all effective section/cross-reference checks, original recovery copy, owner review of the final exact replacements, and **a distinct explicit publication authorization** under current `00` §2 before touching Project Knowledge or OneDrive. After any publication, verify each destination independently; do not infer that publication from a private GitHub PR.

**RELEASE STATUS:** policy amendment DRAFTED; protected source files unchanged; production/app/public fork unchanged; installation/activation NOT AUTHORIZED by this document.
