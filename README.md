# ROMarr fork — safe main synchronization

This **private** automation repository contains the existing fast-forward-only controller for `TenchiMisaki/romarr:main` and read-only staging work. It never authorizes changes to ROMarr contributor/PR branches, upstream `BlizzHacker/romarr`, or Docker/Proxmox services.

> **Current decision — November 16, 2026:** Use **safe fast-forward or notify**. The unattended two-parent merge publisher is **retired**, not awaiting completion. Do not activate it or apply the superseded v2 protected-policy amendment.

## Intended sync decisions

| Verified relationship: personal fork versus official upstream | Behavior |
|---|---|
| IDENTICAL | No-op; no write |
| BEHIND ONLY | Non-force fast-forward **only after** all current independent security, source, protection, authorization, and readback requirements pass |
| AHEAD ONLY | Preserve fork-only commits; successful no-op |
| DIVERGED | Preserve both histories; **no automatic merge, rebase, reset, force-push, or write**. After verified stable refs, issue a GitHub Actions warning with zero exit (expected no-write); the existing separate read-only status watch continues to report divergence as **FAIL**. This does not establish delivered notification. |
| UNKNOWN, changed refs, source mismatch, or failed security/permission checks | Fail closed; no write; provide actionable notification |

The public fork's relationship is dynamic; read actual fresh GitHub refs before interpreting a run. A workflow `success` is neither publication proof nor acceptance of unrelated security checks.

## Actual installed controller versus private staging

- The installed default-branch workflow is `.github/workflows/romarr-sync.yml` and invokes `scripts/sync.py` at **:11 and :41 UTC**. GitHub scheduling may be delayed. A manual `workflow_dispatch` defaults to dry run.
- `scripts/sync.py` enforces fixed repository identities, no-force behind-only ref updates, read-only retries, redirected-API refusal, and verified ahead-only no-op. **Its installed default-branch write path does not yet include an independently accepted outgoing-history/privacy/secret prepublication gate.**
- Private merged PR #3 added API redirect protection. Private merged PR #4 introduced `scripts/check_fast_forward_tree.py` as a **read-only path/history preflight**. That preflight is **not integrated into the installed sync write path and is not a secret scanner**.
- Private merged PR #5 retired the v2 auto-merge design and its proposed policy amendment. The older v2 code and tests remain historical/staged evidence, not authority for unattended publication.
- [Private merged PR #6](https://github.com/TenchiMisaki/romarr-fork-sync/pull/6) installed the **temporary fail-closed publication hold** in default-branch `scripts/sync.py` (merge commit `10c4bf8a9164e4bf189bd8bad20eb7722777c242`, independently read back). When the fork is verified BEHIND ONLY and scheduled writes are enabled, the runner now blocks before any public ref update until an independently accepted privacy/secret prepublication gate is implemented. **This is a safety stop, not completion of that gate or proof of a scheduled run.**
- `scripts/notification_policy.py` is **pure, testable decision logic**; it does not establish a connected alert sender, durable state, delivery receipts, or actual user notification.

## Write enablement — security hold

**Do not set or retain `ROMARR_SYNC_ENABLED=true` for unattended public writes until the effective Homelab `00`/`70` publication requirements and the implemented independent security gate have been explicitly accepted.** The existence of a token, an Actions variable, CodeRabbit success, or a clean private PR is not sufficient.

To disarm unattended writes, set the repository Actions variable `ROMARR_SYNC_ENABLED` explicitly to `false` or remove it. The installed script compares its value **case-insensitively**; `TRUE`, `True`, and `true` all enable writes, so changing letter case is **not** an emergency stop. Confirm the variable and subsequent actual workflow behavior; changing it does not stop an already-running job. This documentation change does not read, change, or revoke repository secrets, variables, or branch protections.

The `ROMARR_FORK_TOKEN` secret must never be copied into a test job that executes untrusted ROMarr source. A future trusted publisher must independently verify exact source refs and ancestry, all outgoing content and newly reachable history, path/mode privacy controls, pinned secret scans, branch protection, run-specific validation, and expected-old-head non-force update/readback. Missing evidence blocks publication; a green CI run cannot substitute for those gates.

## Validation, alerts, and recovery

Use current-head GitHub Actions **job results**, complete CodeRabbit comments/threads, exact changed files, source hashes, and current protection requirements. The retired v2 full-merge pipeline does not by itself authorize this simpler fast-forward publisher.

For divergence or safety failure, preserve the refs and investigate the recorded reason. Workflow failures and GitHub notifications must not be assumed to guarantee delivery. Integrate and verify one actionable alert path with real delivery/readback and failure tests before calling notifications accepted.

**Emergency stop:** set `ROMARR_SYNC_ENABLED=false` (or remove it) and, when warranted, disable the private workflow in GitHub Actions. **Disabling a workflow does not cancel existing runs.** Cancel any queued or in-progress sync runs, verify none remain active, and independently re-read the public fork's `main` ref to check whether an earlier run already updated it. An already-running job may have received the previously enabled variable before the change. Disabling a workflow does not revoke its token. Never use force push or reset to recover; preserve existing commits and follow current `00`/`70` approval and recovery rules.

[Existing workflow](.github/workflows/romarr-sync.yml) · [Installed code](scripts/sync.py) · [History/path preflight](scripts/check_fast_forward_tree.py) · [Superseded v2 plan](docs/SYNC-V2-PLAN.md)
