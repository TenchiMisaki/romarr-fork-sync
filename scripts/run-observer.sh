printf '\033[2J\033[3J\033[H'
(
set -euo pipefail
START_EPOCH="$(date +%s)"
trap 'printf "\n================ DIAGNOSTIC FINISH ================\n"; date -Iseconds; END_EPOCH="$(date +%s)"; printf "Elapsed seconds: %s\n" "$((END_EPOCH-START_EPOCH))"' EXIT
printf '================ PREFLIGHT CHECK ================\nROMarr fork repair\nExpected pve-office VM999 / tenchi-dev / chatgpt-dev / 192.168.245.86\n'
date -Iseconds
hostname
id -un
ip -4 -o addr show scope global
test "$(hostname)" = tenchi-dev && test "$(id -un)" = chatgpt-dev && ip -4 -o addr show scope global | grep -q '192\.168\.245\.86/' || { printf 'Target mismatch\n'; exit 1; }
case "${1:-}:${2:-}" in
  /home/chatgpt-dev/.local/state/romarr-fork-repair:)
    /usr/bin/python3 -Es /home/chatgpt-dev/.local/share/romarr-fork-repair/romarr_fork_repair.py --observe "$1/source.git"
    ;;
  /home/chatgpt-dev/.local/state/romarr-fork-repair-live:live)
    /usr/bin/python3 -Es /home/chatgpt-dev/.local/share/romarr-fork-repair/romarr_repair_publish.py "$1"
    ;;
  *) printf 'Unexpected state path or mode\n'; exit 1 ;;
esac
)
