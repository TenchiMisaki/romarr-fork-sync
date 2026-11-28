# ROMarr fork repair automation

Tenchi-dev VM999 runs the fork repair observer on a 15-minute interval after each run completes. The observer fetches public refs into a separate bare Git cache. It does not check out candidate code. It writes its result to the user journal. The hourly combined watcher reads that evidence and compares it with GitHub.

## Approved rule

`nas-workflow-isolation-v1` recognizes the three exact conflict-stage blobs from upstream #312 and the original fork's NAS workflow and carrier blobs. The approved output is the public source from fork #49. The rule only changes the three reviewed NAS workflow paths. The trial merge must be clean and carry the pinned upstream image-readiness workflow.

An unrecognized conflict needs a reviewed repair rule before unattended publication. A version bump or the name of a conflicting file alone does not qualify. Each run pins its source commits and a unique staging branch. A prior write intent holds retries until live readback can confirm what happened.

## Deployment boundaries

The observer and live publisher are separate systemd user services and timers. The observer runs without an owner login or app credential. The live publisher is disabled until the fork-only GitHub App is enrolled and its operations are verified.

Install a private personal-account GitHub App on `TenchiMisaki/romarr` only. Disable webhooks. Grant repository Contents, Pull requests, and Workflows read/write plus Actions and Checks read-only. The app must have no branch-protection bypass. The installation token is limited to the fork repository ID and expires. The existing normal upstream publisher keeps its own credentials.

Store the private key directly in the target account at `/home/chatgpt-dev/.config/romarr-fork-repair/app.pem` with mode 0600. Store `app_id`, `installation_id` and the absolute path `gitleaks` to the approved Linux x64 Gitleaks 8.30.1 executable in `app.json` beside it. The publisher pins the executable's SHA-256. Neither credential belongs in the repository or journal. The systemd service loads both files as credentials.

Before enabling the live timer, verify that an installation token can read only the fork and that the GitHub PR and checks contracts work for the exact source. Check the current branch rules and signed-off workflow blobs. The live publisher matches exact PR-head checks, then compares the GitHub merge result's two parents and tree against local Git. Its non-force push verifies the expected old ref through a pre-push check and Git's reference transaction. It reads back both fork main and PR state. If that readback is uncertain, reconcile the exact source pair and journal receipt before any write.

Stop the corresponding observer or live user timer to suspend it. Existing validator and publisher units are independent of both. Preserve the state directory and attempt markers when diagnosing a held write.
