#!/usr/bin/env python3
"""Package the exact tested, private, read-only ROMarr merge candidate."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time

SHA = re.compile(r"^[0-9a-f]{40}$")


def git(directory, *args):
    result = subprocess.run(["git", *args], cwd=directory, capture_output=True,
                            text=True, check=True, timeout=60)
    return result.stdout.strip()



def reject_archive_transformations(source, candidate_sha):
    """Reject attributes that can make git archive differ from the pinned Git tree."""
    entries = subprocess.run(
        ["git", "ls-tree", "-r", "-t", "-z", candidate_sha],
        cwd=source, capture_output=True, check=True, timeout=60,
    ).stdout
    if not entries or not entries.endswith(b"\0"):
        raise ValueError("Git tree path inventory missing or malformed")
    paths = []
    for entry in entries.split(b"\0")[:-1]:
        metadata, separator, path = entry.partition(b"\t")
        parts = metadata.split(b" ")
        if (not separator or not path or len(parts) != 3
                or parts[1] not in (b"blob", b"tree")
                or len(parts[2]) != 40):
            raise ValueError("Malformed or unsupported pinned Git tree entry")
        # Git archive checks directory attributes using the trailing-slash form.
        # ls-tree prints directory paths without it; preserve that distinction.
        paths.append(path + (b"/" if parts[1] == b"tree" else b""))
    attribute_paths = b"\0".join(paths) + b"\0"
    result = subprocess.run(
        ["git", "check-attr", "--source=" + candidate_sha, "--stdin", "-z",
         "export-ignore", "export-subst"],
        cwd=source, input=attribute_paths, capture_output=True, check=True, timeout=60,
    ).stdout
    fields = result.split(b"\0")
    if not result.endswith(b"\0") or len(fields) - 1 != len(paths) * 6:
        raise ValueError("Git export attribute inventory incomplete")
    expected = (b"export-ignore", b"export-subst")
    for index, path in enumerate(paths):
        for offset, attribute in enumerate(expected):
            start = index * 6 + offset * 3
            if fields[start] != path or fields[start + 1] != attribute:
                raise ValueError("Git export attribute identity mismatch")
            if fields[start + 2] not in (b"unspecified", b"unset"):
                raise ValueError("Git archive would transform the pinned tree")



def package(source, manifest, bundle, receipt):
    source, manifest = Path(source).resolve(), Path(manifest)
    bundle, receipt = Path(bundle).resolve(), Path(receipt).resolve()
    if not source.is_dir() or not manifest.is_file():
        raise ValueError("Missing source checkout or pinned manifest")
    if bundle.exists() or receipt.exists():
        raise ValueError("Package output exists; refusing overwrite")
    if not bundle.parent.is_dir() or not receipt.parent.is_dir():
        raise ValueError("Package parent missing")
    info = json.loads(manifest.read_text(encoding="utf-8"))
    for key in ("upstream_sha", "fork_sha", "candidate_sha", "candidate_tree_sha"):
        if not isinstance(info.get(key), str) or not SHA.fullmatch(info[key]):
            raise ValueError("Invalid candidate manifest field: " + key)
    if info.get("remote_write") is not False or info.get("promotion_authorized") is not False:
        raise ValueError("Candidate manifest unexpectedly authorizes a write")
    if git(source, "rev-parse", "HEAD") != info["candidate_sha"]:
        raise ValueError("Candidate HEAD changed since validation")
    if git(source, "rev-parse", "HEAD^{tree}") != info["candidate_tree_sha"]:
        raise ValueError("Candidate tree changed since validation")
    if git(source, "status", "--porcelain", "--untracked-files=no"):
        raise ValueError("Tracked source modified during tests")
    parents = git(source, "rev-list", "--parents", "-n", "1", "HEAD").split()
    if info["disposition"] == "merge-candidate" and parents != [
        info["candidate_sha"], info["fork_sha"], info["upstream_sha"]
    ]:
        raise ValueError("Merge parents differ from independently pinned candidate")
    # Refuse Git archive attribute transformations before hashing or receipt creation.
    reject_archive_transformations(source, info["candidate_sha"])
    # Git archive includes only tracked content from the exact validated commit.
    subprocess.run(["git", "archive", "--format=tar", "--output", str(bundle),
                    info["candidate_sha"]], cwd=source, check=True, timeout=90)
    digest=hashlib.sha256()
    with bundle.open("rb") as stream:
        for block in iter(lambda: stream.read(1024*1024),b""):
            digest.update(block)
    info["archive_sha256"]=digest.hexdigest()
    receipt.write_text(json.dumps(info,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    return info


def main():
    p=argparse.ArgumentParser()
    for name in ("source","manifest","bundle","receipt"):
        p.add_argument("--"+name,required=True)
    args=p.parse_args()
    try:
        report=package(args.source,args.manifest,args.bundle,args.receipt)
    except (OSError,ValueError,subprocess.SubprocessError) as err:
        print("BLOCKED: candidate packaging failed: "+type(err).__name__+": "+str(err))
        sys.exit(2)
    print("PASS: exact tested Git HEAD/tree and both parents preserved")
    print("Candidate tree: "+report["candidate_tree_sha"])
    print("Archive SHA256: "+report["archive_sha256"])
    print("Public writes: NO")


if __name__=="__main__":
    main()
