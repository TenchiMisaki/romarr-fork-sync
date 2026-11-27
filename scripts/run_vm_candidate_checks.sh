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
if ! mkdir -m 0700 -- "$record" 2>/dev/null; then
    test -d "$record"
    printf 'NO_ACTION: source pair already claimed, see %s\n' "$record"
    exit 0
fi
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
for path in Dockerfile.candidate-tests pytest_git_shape_adapter.py gitleaks-trusted.toml; do
    git show "$controller:ci/$path" > "$work/inputs/$path"
done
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
    test "$(git rev-parse HEAD:requirements.txt)" = aa5e1443cc55bf6cfcebb59a7a93f31cd4d81012
    git show HEAD:requirements.txt > "$work/inputs/requirements.txt"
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
printf '%s\n' 'COPY requirements.txt /tmp/romarr-requirements.txt' 'RUN python -m pip install --no-cache-dir -r /tmp/romarr-requirements.txt' >> "$work/inputs/Dockerfile.candidate-tests"
docker build --progress=plain --iidfile "$work/image.id" -f "$work/inputs/Dockerfile.candidate-tests" "$work/inputs" > "$record/build.log" 2>&1
docker run --rm --network none --cap-drop ALL --security-opt no-new-privileges --read-only \
    --tmpfs /tmp:rw,exec,nosuid,nodev,size=4g --tmpfs /root:rw,nosuid,nodev,size=128m \
    --mount "type=bind,source=$source,target=/source,readonly" "$(cat "$work/image.id")" \
    python -m pytest tests/ -q -rfEs --no-fold-skipped > "$record/pytest.log" 2>&1
tail -n 5 "$record/pytest.log"
(
    git -C "$source" diff --quiet "$fork" HEAD -- Dockerfile Dockerfile.browser .dockerignore
    mkdir -m 0755 "$work/docker-source"
    git -C "$source" -c tar.umask=0022 archive HEAD | tar --no-same-owner -xp -C "$work/docker-source"
    test "$(stat -c '%a' "$work/docker-source/romarr/__init__.py")" = 644
    for edition in standard browser; do
        case "$edition" in
            standard) dockerfile=Dockerfile ;;
            browser) dockerfile=Dockerfile.browser ;;
        esac
        docker build --progress=plain -f "$work/docker-source/$dockerfile" \
            --build-arg ROMARR_BUILD_KIND=development --build-arg ROMARR_SOURCE_REVISION="$candidate" \
            --build-arg ROMARR_SOURCE_REF=local-staged-candidate --build-arg ROMARR_SOURCE_REPOSITORY=local-staged-candidate \
            --iidfile "$work/$edition.id" "$work/docker-source" > "$record/docker-$edition-build.log" 2>&1
        container=$(docker run -d --network none --security-opt no-new-privileges \
            -e PUID=1000 -e PGID=1000 -e UMASK=002 \
            --tmpfs /config:rw,nosuid,nodev,mode=0777,size=1g \
            --tmpfs /roms:rw,nosuid,nodev,mode=0777,size=128m "$(cat "$work/$edition.id")")
        trap 'docker logs "$container" > "$record/docker-$edition-container.log" 2>&1 || true; docker rm -f "$container" >/dev/null 2>&1 || true' EXIT
        stable=0
        printf 'Docker %s: readiness interval 2s, limit 40, require two consecutive passes\n' "$edition"
        for attempt in $(seq 1 40); do
            if docker exec "$container" python -c 'import urllib.request; assert urllib.request.urlopen("http://127.0.0.1:6868/api/health", timeout=3).status == 200' >/dev/null 2>&1; then
                stable=$((stable + 1))
            else
                stable=0
            fi
            printf '%s attempt %s/40 stable=%s/2 elapsed=%ss\n' "$edition" "$attempt" "$stable" "$(($(date +%s) - START_EPOCH))"
            test "$stable" -lt 2 || break
            test "$(docker inspect --format '{{.State.Running}}' "$container")" = true
            sleep 2
        done
        test "$stable" = 2
        docker exec -i "$container" python - <<'PY'
import urllib.error
import urllib.request

try:
    urllib.request.urlopen("http://127.0.0.1:6868/api/v1/system/status", timeout=3)
except urllib.error.HTTPError as error:
    assert error.code == 401
else:
    raise AssertionError("expected HTTP 401")
PY
        docker exec "$container" sh -c 'command -v bsdtar >/dev/null && command -v git >/dev/null'
        docker exec "$container" python -c 'import requests,romarr.app'
        docker rm -f "$container" >/dev/null
        trap - EXIT
        printf 'PASS: %s Docker image health and authorization checks\n' "$edition"
    done
)
test "$(gh api --method GET repos/TenchiMisaki/romarr/git/ref/heads/main --jq .object.sha)" = "$fork"
test "$(gh api --method GET repos/BlizzHacker/romarr/git/ref/heads/main --jq .object.sha)" = "$upstream"
git -C "$source" branch romarr-local-candidate "$candidate"
git -C "$source" bundle create "$record/candidate.bundle" refs/heads/romarr-local-candidate
printf '%s\n' 'PASS: Linux application tests, security scans and Docker smoke checks. Windows-native checks and publishing remain outside this job.'
)
