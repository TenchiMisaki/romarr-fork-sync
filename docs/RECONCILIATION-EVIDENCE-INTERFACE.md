# Reconciliation evidence interface for the future CI Controller

Status: interface contract only. No receipt produced by the local controller is an attestation, approval, or publication authorization.

## Purpose and trust boundary

`romarr-fork-sync` prepares a reproducible source candidate and records what its isolated checks observed. Reproducibility here means the resulting Git tree identity for the exact source tips and merge procedure; separate runs may produce different merge commit IDs because commit metadata can differ. Every run's evidence remains bound to that run's exact candidate commit SHA as well as its tree SHA. The future approved CI Controller must independently retrieve and authenticate the evidence; it must not trust candidate-controlled JSON, test reports, log text, or a green workflow conclusion by themselves. The controller repository does not gain a second publisher or trusted-evidence authority.

The current candidate workflow has no public write permission and does not update ROMarr refs. `owner_approval` and `publication_authorization` are separate decisions from technical checks and must be absent or false unless independently authorized for the exact candidate under then-current policy.

## Required envelope

The machine-readable envelope must be versioned, canonicalized, size-bounded, and content-addressed. Unknown versions, duplicate keys, malformed values, missing required fields, ambiguous duplicate records, or digest/signature failures are blocking. A future CI Controller must verify the envelope signature or other approved authenticated transport against its independently provisioned trust root; this document does not choose or provision that root.

| Section | Required fields | Verification rule |
|---|---|---|
| `schema` | `name`, `version`, `created_at` | Exact supported schema name/version; timestamp is UTC RFC 3339. |
| `source` | `upstream_repository`, `upstream_ref`, `upstream_git_sha`, `upstream_api_sha`, `fork_repository`, `fork_ref`, `fork_git_sha`, `fork_api_sha`, `comparison_status`, `ahead_by`, `behind_by`, `merge_base_sha`, `observed_at`, `rechecked_at` | Fixed repositories and `refs/heads/main`; Git transport and API identities agree; compare base and counts match both exact tips; stable reread matches. Divergence requires positive counts and a merge base distinct from either tip. |
| `candidate` | `disposition`, `commit_sha`, `tree_sha`, ordered `parent_shas`, `bundle_sha256`, `bundle_size`, `manifest_sha256` | Disposition is `merge-candidate`; parent order is `[fork_git_sha, upstream_git_sha]`; imported Git object, tree and parent graph independently verify; bundle contains exactly the required history and no unrelated refs. |
| `functional_evidence` | `workflow_repository`, `workflow_path`, `workflow_sha`, `run_id`, `run_attempt`, `run_url`, `candidate_sha`, per-job `job_id`, `job_name`, `check_run_id`, `conclusion`, `started_at`, `completed_at`, `artifact_id`, `artifact_sha256`; test counts for passed/failed/skipped/deselected | Every job and artifact belongs to the exact controller run and attempt and is pinned to this candidate. Required jobs must be completed successfully. Any skip, cancellation, timeout, missing test case, or unexplained count is not a pass. |
| `security_evidence` | Scanner/tool name, exact version and binary/action digest; candidate tree and reachable-history scan scope; findings and approved exact fixture dispositions; source/provenance result; public-payload privacy review result and reviewer identity/time; skipped stages | Evidence must be independently readable, exact-candidate-bound, and complete. A scanner exit code alone is insufficient if findings, coverage, suppressions, or expected exceptions are not adjudicated. Any skipped/unknown stage blocks. |
| `code_review` | Provider/App identity, review/check identifiers, reviewed commit, completion time, findings/thread dispositions | Review covers the exact candidate head. Findings must be fixed or individually dispositioned under applicable policy. A successful status is not a zero-finding review. |
| `owner_approval` | `state`, `actor`, `candidate_sha`, `scope`, `approved_at`, `expires_at` | Independently authenticated owner decision names this exact candidate and operation. Owner approval is not technical verification. Missing, expired, changed-head, or broad approval blocks. |
| `publication_authorization` | `state`, `destination_repository`, `destination_ref`, `expected_old_sha`, `candidate_sha`, `operation`, `authorization_record` | Must remain `disabled` in current operation. Any future publisher requires an independently accepted trusted-evidence decision and a separate exact authorization; no receipt can self-authorize a write. |

## Required decision sequence

1. Validate envelope syntax, version, exact repositories, refs, SHAs, timestamps, unique run/job identities and declared digests.
2. Independently reread GitHub source refs and comparison. If a source moved after candidate creation, classify the candidate as stale and stop.
3. Import the candidate bundle into a fresh bare repository. Run strict object verification and confirm the exact merge commit, tree, ordered parents, full ancestry and bundle contents.
4. Retrieve run metadata, attempts, jobs, check-runs and artifacts from the authoritative GitHub API. Match each required check to the exact run/attempt and candidate SHA; reject missing, duplicated, skipped, cancelled, timed-out or failed checks.
5. Verify authenticated evidence and scanner provenance. Do not infer execution from pytest/JUnit/stdout or candidate-writable manifests. The independent-execution observer requirements remain owned by the CI Controller project.
6. Verify public payload privacy and source provenance against the exact candidate tree and complete newly reachable history. Unknown or unreviewed outgoing content blocks.
7. Verify exact-head CodeRabbit review and disposition of all actionable findings. Application findings are recorded and routed to the application workstream; they are never silently waived by the reconciliation process.
8. Read owner approval independently and confirm exact candidate, destination and operation. Keep it separate from technical findings.
9. Only a future separately approved publisher may recheck all evidence and expected old destination SHA immediately before one non-force write. It must make no retry after an ambiguous write response and must independently read back the resulting ref. Current policy keeps this step disabled.

## Recovery and stale evidence

An interrupted or ambiguous run is not retried as a write. Preserve source refs, candidate bundle, receipt, workflow run and artifact IDs; independently determine whether any destination ref changed. A candidate whose source refs moved is retained only as historical evidence and must not be repackaged as current. Recovery never uses reset, rebase of published history, force-push, or deletion of the old fork head.

## Current status

This interface is not yet consumed by the CI Controller. It defines required bindings and fail-closed outcomes, not a signature format, trusted key, accepted attestation provider, active publication permission, or production acceptance. Public-main publication remains disabled.
