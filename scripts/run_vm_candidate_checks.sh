#!/bin/bash
# Stage and validate a public ROMarr merge on VM999. Never dispatch or publish.
printf '\033[2J\033[3J\033[H'
(
set -euo pipefail
umask 077
START_EPOCH="$(date +%s)"
printf '%s\n' '================ PREFLIGHT CHECK ================' 'ROMarr candidate validation | pve-office VM999 tenchi-dev / chatgpt-dev / 192.168.245.86'
date -Iseconds
hostname
id -un
test "$(hostname)" = tenchi-dev
test "$(id -un)" = chatgpt-dev
test "$(id -u)" = 1001
test "$HOME" = /home/chatgpt-dev
ip -4 -o addr show | rg -q '192\.168\.245\.86/'
cd /home/chatgpt-dev/.local/share/romarr-fork-sync
test "$(git remote get-url origin)" = https://github.com/TenchiMisaki/romarr-fork-sync.git
docker info --format '{{json .SecurityOptions}}' | rg -q 'name=rootless'
controller=afd97954356fc6f6e10b5eba819f4c37b9556aac
for script in scripts/adjudicate_scan.py scripts/materialize_history_blobs.py scripts/materialize_history_paths.py scripts/verify_history_scan.py; do
    test "$(git hash-object "$script")" = "$(git rev-parse "$controller:$script")"
done
fork="$(gh api --method GET repos/TenchiMisaki/romarr/git/ref/heads/main --jq .object.sha)"
upstream="$(gh api --method GET repos/BlizzHacker/romarr/git/ref/heads/main --jq .object.sha)"
[[ "$fork" =~ ^[a-f0-9]{40}$ && "$upstream" =~ ^[a-f0-9]{40}$ ]]
printf 'Fork: %s\nUpstream: %s\nController: %s\n' "$fork" "$upstream" "$controller"
test "$fork" != "$upstream" || { printf '%s\n' 'NO_ACTION: public tips are identical'; exit 0; }
results=/home/chatgpt-dev/.local/state/romarr-local-validation
test "$(stat -c '%u:%a' "$results")" = 1001:700
record="$results/$fork-$upstream-$controller"
if [[ -e "$record" || -L "$record" ]]; then
    test -d "$record" && test ! -L "$record"
    test "$(stat -c '%u:%a' "$record")" = 1001:700
    archive="$record.previous.$(date -u +%Y%m%dT%H%M%S.%N).$$"
    test ! -e "$archive" && test ! -L "$archive"
    mv -T -- "$record" "$archive"
    printf 'Preserved previous attempt: %s\n' "$archive"
fi
mkdir -m 0700 -- "$record"
work="$(mktemp -d /tmp/romarr-local-validation.XXXXXXXX)"
finish() {
    checks_exit=$?
    cleanup_exit=0
    rm -rf -- "$work" || cleanup_exit=$?
    result=$checks_exit
    if (( result == 0 )); then
        result=$cleanup_exit
    fi
    END_EPOCH="$(date +%s)"
    printf 'exit=%s\nchecks_exit=%s\ncleanup_exit=%s\nfinished=%s\n' \
        "$result" "$checks_exit" "$cleanup_exit" "$(date -Iseconds)" > "$record/result.tmp"
    mv -- "$record/result.tmp" "$record/result"
    printf '%s\n' '================ DIAGNOSTIC FINISH ================'
    date -Iseconds
    printf 'Elapsed seconds: %s | results: %s\n' "$((END_EPOCH - START_EPOCH))" "$record"
    exit "$result"
}
trap finish EXIT
mkdir "$work/inputs" "$work/git-home" "$work/trusted"
git show "$controller:ci/gitleaks-trusted.toml" > "$work/inputs/gitleaks-trusted.toml"
source="$work/candidate"
(
    export HOME="$work/git-home" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0
    git init -q "$source"
    cd "$source"
    git config core.hooksPath /dev/null
    git -c credential.helper= -c http.followRedirects=false fetch -q --no-tags https://github.com/TenchiMisaki/romarr.git refs/heads/main:refs/remotes/fork/main
    git -c credential.helper= -c http.followRedirects=false fetch -q --no-tags https://github.com/BlizzHacker/romarr.git refs/heads/main:refs/remotes/upstream/main
    test "$(git rev-parse refs/remotes/fork/main)" = "$fork"
    test "$(git rev-parse refs/remotes/upstream/main)" = "$upstream"
    if git merge-base --is-ancestor "$upstream" "$fork"; then
        printf '%s\n' 'NO_ACTION: fork already contains upstream'
        exit 0
    fi
    git checkout -q --detach "$fork"
    GIT_MERGE_AUTOEDIT=no git -c user.name='ROMarr Reconciliation Candidate' -c user.email=reconciliation@users.noreply.github.com merge --no-ff --no-edit "$upstream"
    # A merge conflict or different parent identity is a review item.
    test "$(git show -s --format=%P HEAD)" = "$fork $upstream"
    git diff --check "$fork" HEAD
    git rev-parse HEAD HEAD^{tree} | tee "$record/identity"
) > "$record/merge.log" 2>&1
test -f "$record/identity" || { printf '%s\n' 'NO_ACTION: fork already contains upstream'; exit 0; }
candidate=$(head -1 "$record/identity")
base=$(git -C "$source" merge-base "$fork" "$upstream")
test -z "$(find "$source" -name .gitleaksignore -print -quit)"
install -m 0444 "$work/inputs/gitleaks-trusted.toml" "$work/trusted/config.toml"
install -m 0444 /dev/null "$work/trusted/.gitleaksignore"
scan() {
    docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
        --mount "type=bind,source=$1,target=/source,readonly" \
        --mount "type=bind,source=$record,target=/report" \
        --mount "type=bind,source=$work/trusted,target=/trusted,readonly" \
        ghcr.io/gitleaks/gitleaks:v8.30.1@sha256:b109bc5f8f76a38196a3e413704fc5b9e3c32360bce4e4b603bd6f45b3721dbb \
        dir --redact --config /trusted/config.toml --gitleaks-ignore-path /trusted --ignore-gitleaks-allow \
        --report-format json --report-path "/report/$2.json" /source > "$record/$2.log" 2>&1
}
status=0
scan "$source" tree || status=$?
python3 scripts/adjudicate_scan.py --source "$source" --report "$record/tree.json" --scanner-exit "$status"
python3 scripts/materialize_history_blobs.py --source "$source" --base "$base" --head "$candidate" --dest "$work/history-raw" --manifest "$record/raw-inventory.json"
status=0
scan "$work/history-raw" raw || status=$?
python3 scripts/verify_history_scan.py --inventory "$record/raw-inventory.json" --report "$record/raw.json" --scanner-exit "$status"
python3 scripts/materialize_history_paths.py --source "$source" --base "$base" --head "$candidate" --raw-dir "$work/history-raw" --raw-manifest "$record/raw-inventory.json" --dest "$work/history-paths" --manifest "$record/paths-inventory.json"
status=0
scan "$work/history-paths" paths || status=$?
python3 scripts/verify_history_scan.py --inventory "$record/paths-inventory.json" --report "$record/paths.json" --scanner-exit "$status"
# The sync runner gates on source identity and secret scanning. Application pytest
# and Docker behavior checks belong to ROMarr development/PR validation.
test "$(gh api --method GET repos/TenchiMisaki/romarr/git/ref/heads/main --jq .object.sha)" = "$fork"
test "$(gh api --method GET repos/BlizzHacker/romarr/git/ref/heads/main --jq .object.sha)" = "$upstream"
git -C "$source" branch romarr-local-candidate "$candidate"
git -C "$source" bundle create "$record/candidate.bundle" refs/heads/romarr-local-candidate
printf '%s\n' 'PASS: exact merge identity and tree/history secret scans. Application tests and Docker behavior checks are outside fork sync.'
)
