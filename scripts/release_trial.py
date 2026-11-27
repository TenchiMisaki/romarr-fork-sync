"""Read-only eligibility check for a single official upstream version bump."""
import re

ANDROID = "desktop/android/app/build.gradle"
WINDOWS = "desktop/windows/ROMarr.Desktop.csproj"
BUILD_SCRIPT = "scripts/build-windows-desktop.ps1"
VERSION = rb"(?:0|[1-9][0-9]{0,5})"
TRIPLET = rb"\.".join((VERSION,) * 3)
PATTERNS = {
    ANDROID: {
        "number": rb"^  versionCode Integer\.parseInt\(System\.getenv\('ROMARR_ANDROID_VERSION_CODE'\) \?: '(?P<value>" + VERSION + rb")'\)$",
        "version": rb"^  versionName \(System\.getenv\('ROMARR_ANDROID_VERSION'\) \?: '(?P<value>" + TRIPLET + rb")'\)$",
    },
    WINDOWS: {"version": rb"^    <Version>(?P<value>" + TRIPLET + rb")</Version><Product>ROMarr</Product><Company>MoveWeight</Company>$"},
    BUILD_SCRIPT: {"version": rb"^    \[string\]\$Version = '(?P<value>" + TRIPLET + rb")',$"},
}
MAX_METADATA_BYTES = 128 * 1024
RAW_CHANGE = re.compile(r":(100644|100755) \1 ([0-9a-f]{40}) ([0-9a-f]{40}) M\t(.*)")


class ReleaseTrialBlocked(ValueError):
    """Candidate evidence is outside the proposed version-only trial."""


def _fields(path, blob):
    fields = {}
    for key, pattern in PATTERNS[path].items():
        matches = list(re.finditer(pattern, blob, re.MULTILINE))
        if len(matches) != 1:
            raise ReleaseTrialBlocked("Expected one release field in " + path)
        fields[key] = matches[0]
    return fields


def _diff_versions(base, tip, git):
    changes = {}
    for line in git("diff-tree", "-r", "--no-commit-id", "--no-renames", "--raw", "--no-abbrev", base, tip).splitlines():
        match = RAW_CHANGE.fullmatch(line)
        if not match or match[4] not in PATTERNS or match[4] in changes:
            raise ReleaseTrialBlocked("Unexpected path, file type, or mode change")
        changes[match[4]] = (match[2], match[3])
    if changes.keys() != PATTERNS.keys():
        raise ReleaseTrialBlocked("Release metadata changes are incomplete")

    versions = set()
    android_code = None
    for path, (old_oid, new_oid) in changes.items():
        if any(not 0 < int(git("cat-file", "-s", oid)) <= MAX_METADATA_BYTES for oid in (old_oid, new_oid)):
            raise ReleaseTrialBlocked("Release metadata size exceeds trial scope")
        old = git("cat-file", "blob", old_oid, binary=True)
        new = git("cat-file", "blob", new_oid, binary=True)
        before, after = _fields(path, old), _fields(path, new)
        versions.add((before["version"]["value"], after["version"]["value"]))
        expected = old
        for key, field in sorted(before.items(), key=lambda item: item[1].start(), reverse=True):
            start, end = field.span("value")
            expected = expected[:start] + after[key]["value"] + expected[end:]
        if expected != new:
            raise ReleaseTrialBlocked("Changes extend beyond release fields in " + path)
        if path == ANDROID:
            android_code = int(before["number"]["value"]), int(after["number"]["value"])
    if len(versions) != 1:
        raise ReleaseTrialBlocked("Desktop and Android release versions differ")
    old_version, new_version = versions.pop()
    if (tuple(map(int, new_version.split(b"."))) <= tuple(map(int, old_version.split(b".")))
            or android_code[1] != android_code[0] + 1):
        raise ReleaseTrialBlocked("Release version or Android build code did not advance as expected")
    return old_version, new_version, android_code


def assess_release_trial(receipt, git):
    """Verify one upstream commit and identical version transitions on fork and upstream."""
    upstream, fork, candidate = (receipt[key] for key in ("upstream_sha", "fork_sha", "candidate_sha"))
    parent_record = git("rev-list", "--parents", "-n", "1", upstream).split()
    if len(parent_record) != 2 or parent_record[0] != upstream:
        raise ReleaseTrialBlocked("Official upstream change must be one single-parent commit")
    base = git("merge-base", "--all", fork, upstream)
    if base != parent_record[1]:
        raise ReleaseTrialBlocked("Fork must contain the exact parent of the upstream bump")
    upstream_change = _diff_versions(base, upstream, git)
    if _diff_versions(fork, candidate, git) != upstream_change:
        raise ReleaseTrialBlocked("Candidate release change differs from official upstream")
    return {"release_version_only_eligible": True, "release_version": upstream_change[1].decode("ascii")}
