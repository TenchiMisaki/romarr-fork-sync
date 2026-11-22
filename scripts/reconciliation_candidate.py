"""Prepare and verify a two-parent candidate in a disposable local clone.

This module has no network, credential, ref-update, or publication path. The
caller supplies immutable source commit IDs obtained by an independently
verified read-only source collector.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess

SHA = re.compile(r"^[0-9a-f]{40}$")


class ReconciliationBlocked(RuntimeError):
    """Missing, stale, conflicting, or unverifiable source state."""


class MergeConflict(ReconciliationBlocked):
    """The exact source commits cannot be merged cleanly."""


# A reviewed resolution for one fork customization overlapping upstream. It
# remains applicable only to this fork/base and a descendant of the reviewed
# upstream anchor whose conflicting file still has the exact pinned blobs.
KNOWN_CONFLICTS = {
    (
        "b31743a7fb55613996c4f9156d572fd5314a83bc",
        "465a820905a160d4cd286f1c4c27cfe96335a436",
    ): {
        "id": "romarr-chat-providers-deadline-and-win-other-evidence-v1",
        "merge_base_sha": "465a820905a160d4cd286f1c4c27cfe96335a436",
        "upstream_anchor_sha": "4ac2156027eefe3e714210d94e5e5cae669f4f12",
        "path": "romarr/chat_providers.py",
        "stage_blobs": {
            1: "69e697647cc893b8fd58618952e9ef7d04414d98",
            2: "38e42aa022aaa1f6cad8ece63507ee974584c9a5",
            3: "677d80f36a3c2d23964f9db312e44661fdce55d8",
        },
        "resolved_blob_sha": "394c437acacfdcefb0fd026b92e38508c500b23c",
        "upstream_to_resolved": (
            ("import json\n", "import json\nimport time\n"),
            (
                '''def _scrub(text: str, cfg: dict) -> str:
    """Shorten provider text and remove the configured key if it was echoed."""
    text = " ".join(str(text or "").split())[:300]
    key = str(cfg.get("api_key") or "")
    return text.replace(key, "[key]") if len(key) >= 4 else text
''',
                '''def _scrub(text: str, cfg: dict) -> str:
    """Shorten provider text and remove the configured key if it was echoed."""
    text = str(text or "")
    key = str(cfg.get("api_key") or "")
    if key:
        text = text.replace(key, "[key]")
    return " ".join(text.split())[:300]
''',
            ),
            (
                '''    url = _endpoint(cfg, path)
    try:
''',
                '''    url = _endpoint(cfg, path)
    parts = urlsplit(url)
    if cfg.get("api_key") and parts.scheme != "https" and parts.hostname not in (
            "localhost", "127.0.0.1", "::1"):
        raise ProviderError("Provider API keys require HTTPS outside loopback.")
    try:
''',
            ),
            (
                '''def _lines(response) -> Iterator[str]:
    """Decoded, bounded lines from a streamed response."""
    try:
        for raw in response.iter_lines(chunk_size=1024, decode_unicode=False):
            if len(raw) > MAX_LINE:
                raise ProviderError("The provider sent an oversized stream line.")
            yield raw.decode("utf-8", "replace")
    except requests.RequestException:
        raise ProviderError("The provider connection dropped mid-reply.") from None
    finally:
        response.close()
''',
                '''def _lines(response, deadline: float = float("inf")) -> Iterator[str]:
    """Decoded, bounded lines from a streamed response."""
    try:
        pending = bytearray()
        reader = getattr(response, "iter_content", None)
        if callable(reader):
            chunks = reader(chunk_size=1024)
        else:
            line_reader = getattr(response, "iter_lines", None)
            if not callable(line_reader):
                raise ProviderError("The provider response cannot be streamed.")
            chunks = (line if isinstance(line, bytes) else str(line).encode("utf-8")
                      for line in line_reader(chunk_size=1024, decode_unicode=False))
            chunks = (line + b"\\n" for line in chunks)
        skip_lf = False
        for chunk in chunks:
            if time.monotonic() > deadline:
                raise ProviderError("Stopped: the provider stream exceeded the reply deadline.")
            for byte in chunk:
                if skip_lf:
                    skip_lf = False
                    if byte == 10:
                        continue
                if byte == 13:
                    yield pending.decode("utf-8", "replace")
                    pending.clear()
                    skip_lf = True
                elif byte == 10:
                    yield pending.decode("utf-8", "replace")
                    pending.clear()
                else:
                    if len(pending) >= MAX_LINE:
                        raise ProviderError("The provider sent an oversized stream line.")
                    pending.append(byte)
        if pending:
            yield pending.decode("utf-8", "replace").rstrip("\\r")
    except requests.RequestException:
        raise ProviderError("The provider connection dropped mid-reply.") from None
    finally:
        response.close()
''',
            ),
            (
                '''def _sse(response) -> Iterator[dict]:
    """JSON payloads of a server-sent-event stream (`data:` lines)."""
    for line in _lines(response):
''',
                '''def _sse(response, deadline: float = float("inf")) -> Iterator[dict]:
    """JSON payloads of a server-sent-event stream (`data:` lines)."""
    for line in _lines(response, deadline):
''',
            ),
            ("for line in _lines(response):",
             'for line in _lines(response, cfg.get("_reply_deadline", float("inf"))):'),
            ("for chunk in _sse(response):",
             'for chunk in _sse(response, cfg.get("_reply_deadline", float("inf"))):'),
            ("for event in _sse(response):",
             'for event in _sse(response, cfg.get("_reply_deadline", float("inf"))):'),
        ),
        # Exact merged-tree pin for the fork's stricter Windows evidence gate.
        # Keep it aligned with upstream's version-string admission under Other.
        "candidate_adjustments": (
            {
                "path": "romarr/selection.py",
                "input_blob_sha": "a4418cbe44d05662fe661339ec9073e20d4ac561",
                "resolved_blob_sha": "87bd7c3ec380a2dac5f7f592478ff9a30391eb47",
                "replacements": (
                    (
                        """    pc_category = (platform is not None and platform.slug == "win"
                   and any(4000 <= int(category) <= 4999
                           for category in release.categories))
""",
                        """    pc_category = (platform is not None and platform.slug == "win"
                   and any(4000 <= int(category) <= 4999
                           for category in release.categories))
    pc_other_evidence = (platform is not None and platform.slug == "win"
                         and is_other_release(release)
                         and other_has_rom_evidence(release, platform))
""",
                    ),
                    ("            or pc_category):", "            or pc_category or pc_other_evidence):"),
                ),
            },
        ),
    },
}


def _run(repo: Path, *args: str, allow_failure: bool = False,
         text: bool = True) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    for key in tuple(env):
        if key.startswith("GIT_") or key in {
            "ROMARR_READ_TOKEN", "ROMARR_FORK_TOKEN", "GH_TOKEN",
            "GITHUB_TOKEN", "ACTIONS_RUNTIME_TOKEN",
        }:
            env.pop(key, None)
    env.update({
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_NO_REPLACE_OBJECTS": "1",
    })
    try:
        result = subprocess.run(
            ["git", *args], cwd=repo, env=env, text=text,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ReconciliationBlocked(f"Git {args[0]} unavailable or timed out") from exc
    if result.returncode and not allow_failure:
        raise ReconciliationBlocked(f"Git {args[0]} failed ({result.returncode})")
    return result


def _commit(repo: Path, value: str, label: str) -> str:
    if not isinstance(value, str) or not SHA.fullmatch(value):
        raise ReconciliationBlocked(f"invalid {label} commit SHA")
    resolved = _run(repo, "rev-parse", "--verify", f"{value}^{{commit}}").stdout.strip()
    if resolved != value:
        raise ReconciliationBlocked(f"{label} commit is unavailable or mismatched")
    return value


def _ancestor(repo: Path, older: str, newer: str) -> bool:
    result = _run(repo, "merge-base", "--is-ancestor", older, newer, allow_failure=True)
    if result.returncode not in (0, 1):
        raise ReconciliationBlocked("Git could not verify source ancestry")
    return result.returncode == 0


def classify(repo: Path, fork_sha: str, upstream_sha: str) -> tuple[str, str | None]:
    """Classify exact local Git ancestry; remote/API comparison is separate."""
    fork_sha = _commit(repo, fork_sha, "fork")
    upstream_sha = _commit(repo, upstream_sha, "upstream")
    if fork_sha == upstream_sha:
        return "identical", fork_sha
    common = _run(repo, "merge-base", fork_sha, upstream_sha, allow_failure=True)
    base = common.stdout.strip()
    if common.returncode or not SHA.fullmatch(base):
        raise ReconciliationBlocked("common ancestor is missing or invalid")
    fork_ancestor = _ancestor(repo, fork_sha, upstream_sha)
    upstream_ancestor = _ancestor(repo, upstream_sha, fork_sha)
    if fork_ancestor and not upstream_ancestor:
        return "fast-forward-only", base
    if upstream_ancestor and not fork_ancestor:
        return "ahead-noop", base
    if not fork_ancestor and not upstream_ancestor and base not in (fork_sha, upstream_sha):
        return "merge-candidate", base
    raise ReconciliationBlocked("Git ancestry is inconsistent; no candidate prepared")


def require_stable_tips(expected_fork: str, expected_upstream: str,
                        live_fork: str, live_upstream: str) -> None:
    """Reject candidate evidence if either independently read ref has moved."""
    values = (expected_fork, expected_upstream, live_fork, live_upstream)
    if any(not isinstance(value, str) or not SHA.fullmatch(value) for value in values):
        raise ReconciliationBlocked("missing or malformed live source tip")
    if (live_fork, live_upstream) != (expected_fork, expected_upstream):
        raise ReconciliationBlocked("source refs moved; discard this candidate and recollect")


def _apply_replacements(content: str, replacements: tuple[tuple[str, str], ...]) -> str:
    """Apply exact single-use anchors from a pinned conflict resolution."""
    for original, replacement in replacements:
        if content.count(original) != 1:
            raise MergeConflict("upstream resolution anchor changed; preserving both source refs")
        content = content.replace(original, replacement, 1)
    return content


def _git_blob_sha(content: str) -> str:
    """Return Git's SHA-1 blob identity for UTF-8 text without writing an object."""
    data = content.encode("utf-8")
    header = f"blob {len(data)}\0".encode("ascii")
    return hashlib.sha1(header + data).hexdigest()


def _apply_candidate_adjustments(repo: Path, adjustments: tuple[dict, ...]) -> None:
    """Apply exact, hash-pinned compatibility edits to a reviewed merge result."""
    repo_root = repo.resolve(strict=True)
    for adjustment in adjustments:
        path = adjustment["path"]
        entries = _run(repo, "ls-files", "--stage", "--", path).stdout.splitlines()
        if len(entries) != 1:
            raise MergeConflict("candidate adjustment requires one stage-0 index entry; preserving both source refs")
        try:
            metadata, staged_path = entries[0].split("\t", 1)
            mode, input_blob, stage = metadata.split()
        except ValueError:
            raise MergeConflict("candidate adjustment index entry is invalid; preserving both source refs") from None
        if (staged_path != path or mode not in {"100644", "100755"} or stage != "0"):
            raise MergeConflict("candidate adjustment source is not a stage-0 regular file; preserving both source refs")
        if input_blob != adjustment["input_blob_sha"]:
            raise MergeConflict("candidate adjustment input changed; preserving both source refs")

        target = repo_root / path
        try:
            if not stat.S_ISREG(target.lstat().st_mode):
                raise MergeConflict("candidate adjustment source is not a regular file; preserving both source refs")
            target.parent.resolve(strict=True).relative_to(repo_root)
            cursor = target.parent
            while cursor != repo_root:
                if cursor.is_symlink():
                    raise MergeConflict("candidate adjustment path contains a symlink; preserving both source refs")
                cursor = cursor.parent
            target.resolve(strict=True).relative_to(repo_root)
            indexed_bytes = _run(repo, "cat-file", "blob", input_blob, text=False).stdout
            if target.read_bytes() != indexed_bytes:
                raise MergeConflict("candidate adjustment worktree differs from its index blob; preserving both source refs")
            content = indexed_bytes.decode("utf-8")
        except MergeConflict:
            raise
        except (OSError, UnicodeError, ValueError):
            raise MergeConflict("candidate adjustment source is unavailable; preserving both source refs") from None
        resolved = _apply_replacements(content, adjustment["replacements"])
        if _git_blob_sha(resolved) != adjustment["resolved_blob_sha"]:
            raise MergeConflict("candidate adjustment output changed; preserving both source refs")
        target.write_bytes(resolved.encode("utf-8"))
        _run(repo, "add", "--", path)
        staged = _run(repo, "ls-files", "--stage", "--", path).stdout.splitlines()
        if len(staged) != 1:
            raise MergeConflict("candidate adjustment did not stage one regular file; preserving both source refs")
        try:
            metadata, staged_path = staged[0].split("\t", 1)
            mode, blob, stage = metadata.split()
        except ValueError:
            raise MergeConflict("candidate adjustment index entry is invalid; preserving both source refs") from None
        if (staged_path != path or mode not in {"100644", "100755"} or stage != "0"
                or blob != adjustment["resolved_blob_sha"]):
            raise MergeConflict("candidate adjustment staged object differs from its pin; preserving both source refs")


def _resolve_known_conflict(repo: Path, fork_sha: str, upstream_sha: str,
                            merge_base_sha: str) -> str:
    """Apply only a pinned resolution whose reviewed source ancestry still holds."""
    spec = KNOWN_CONFLICTS.get((fork_sha, merge_base_sha))
    if spec is None:
        raise MergeConflict("unreviewed fork/base conflict; preserving both source refs")
    if merge_base_sha != spec["merge_base_sha"]:
        raise MergeConflict("known conflict merge base changed; preserving both source refs")
    if not _ancestor(repo, spec["upstream_anchor_sha"], upstream_sha):
        raise MergeConflict("upstream tip is not a reviewed descendant; preserving both source refs")

    entries = _run(repo, "ls-files", "-u").stdout.splitlines()
    stages: dict[str, dict[int, tuple[str, str]]] = {}
    for entry in entries:
        try:
            metadata, path = entry.split("\t", 1)
            mode, blob, stage = metadata.split()
            stages.setdefault(path, {})[int(stage)] = (mode, blob)
        except (ValueError, TypeError):
            raise MergeConflict("could not verify conflict index; preserving both source refs") from None
    expected_path = spec["path"]
    expected_stages = {stage: ("100644", blob)
                       for stage, blob in spec["stage_blobs"].items()}
    if stages != {expected_path: expected_stages}:
        paths = ", ".join(sorted(stages)) or "<unknown>"
        raise MergeConflict(f"conflict content differs from reviewed resolution ({paths})")

    upstream = _run(repo, "show", f"{upstream_sha}:{expected_path}").stdout
    resolved = _apply_replacements(upstream, spec["upstream_to_resolved"])
    if _git_blob_sha(resolved) != spec["resolved_blob_sha"]:
        raise MergeConflict("resolved blob differs from reviewed output; preserving both source refs")
    target = repo / expected_path
    target.write_text(resolved, encoding="utf-8", newline="")
    _run(repo, "add", "--", expected_path)
    _apply_candidate_adjustments(repo, spec.get("candidate_adjustments", ()))
    if _run(repo, "ls-files", "-u").stdout.strip():
        raise MergeConflict("conflict index was not fully resolved; preserving both source refs")
    return spec["id"]


def prepare(repo: Path, fork_sha: str, upstream_sha: str) -> dict[str, str]:
    """Merge exact divergent tips and verify immutable commit/tree/parent IDs."""
    repo = repo.resolve()
    state, base = classify(repo, fork_sha, upstream_sha)
    if state != "merge-candidate" or base is None:
        raise ReconciliationBlocked(f"state {state} does not require a two-parent merge")
    if _run(repo, "status", "--porcelain").stdout.strip():
        raise ReconciliationBlocked("candidate repository is not clean")

    # The source checkout is already an isolated disposable clone. Detaching at
    # the exact fork parent makes parent 1 explicit and keeps the candidate
    # branch from touching either remote-tracking ref.
    _run(repo, "checkout", "--detach", "--quiet", fork_sha)
    outcome = _run(
        repo, "-c", "user.name=ROMarr Reconciliation Candidate",
        "-c", "user.email=reconciliation@users.noreply.github.com",
        "-c", "core.hooksPath=/dev/null", "merge", "--no-ff", "--no-edit",
        upstream_sha, allow_failure=True,
    )
    resolution_id = "git-clean-merge"
    if outcome.returncode:
        conflict = _run(repo, "diff", "--name-only", "--diff-filter=U", allow_failure=True)
        paths = [line for line in conflict.stdout.splitlines() if line]
        if paths:
            resolution_id = _resolve_known_conflict(repo, fork_sha, upstream_sha, base)
            _run(
                repo, "-c", "user.name=ROMarr Reconciliation Candidate",
                "-c", "user.email=reconciliation@users.noreply.github.com",
                "-c", "core.hooksPath=/dev/null", "commit", "--no-edit",
            )
        else:
            raise ReconciliationBlocked(f"merge failed without a conflict ({outcome.returncode})")

    candidate = _run(repo, "rev-parse", "--verify", "HEAD").stdout.strip()
    tree = _run(repo, "rev-parse", "--verify", "HEAD^{tree}").stdout.strip()
    parents = _run(repo, "rev-list", "--parents", "-n", "1", candidate).stdout.strip().split()
    if parents != [candidate, fork_sha, upstream_sha]:
        raise ReconciliationBlocked("candidate ordered parents differ from exact source tips")
    if not SHA.fullmatch(candidate) or not SHA.fullmatch(tree):
        raise ReconciliationBlocked("candidate commit or tree identity is malformed")
    if not (_ancestor(repo, fork_sha, candidate) and _ancestor(repo, upstream_sha, candidate)):
        raise ReconciliationBlocked("candidate does not retain both source histories")
    if _run(repo, "status", "--porcelain").stdout.strip():
        raise ReconciliationBlocked("candidate checkout is not clean after merge")
    return {
        "disposition": "merge-candidate",
        "fork_sha": fork_sha,
        "upstream_sha": upstream_sha,
        "merge_base_sha": base,
        "candidate_sha": candidate,
        "candidate_tree_sha": tree,
        "resolution_id": resolution_id,
        "remote_write": "false",
        "promotion_authorized": "false",
    }

