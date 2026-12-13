"""Shared source admission policy for cache preparation and local analysis."""
from __future__ import annotations

from hashlib import sha256
import os
from pathlib import Path
import re
import subprocess
from threading import Timer

MAX_LISTING = 16_000_000
MAX_FILES = 2_000
MAX_SOURCE = 512_000
MAX_TREE = 8_000_000


def allowed(path: str) -> bool:
    parts = path.replace("\\", "/").split("/")
    return (path.endswith((".py", ".pyi")) and not any(
        part in ("", ".", "..") or part.casefold().startswith(".env")
        or re.search("secret|token|credential|key", part, re.I) for part in parts))


def git(checkout, *args, data=None):
    """Never negotiate a transport, even for missing partial-clone objects."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_ALLOW_PROTOCOL="",
               GIT_NO_LAZY_FETCH="1", GIT_NO_REPLACE_OBJECTS="1", GIT_TERMINAL_PROMPT="0")
    directory = Path(checkout)
    if str(directory).startswith(("//", "\\\\")) or not directory.is_dir():
        raise ValueError("expected a local object cache")
    command = ["git", "--no-lazy-fetch", "-C", str(directory), *args]
    if args[0] != "ls-tree":
        # Headers and payloads here are bounded by the admitted object IDs and sizes.
        return subprocess.run(command, input=data or b"", stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, env=env, timeout=30, check=True).stdout
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, env=env) as child:
        timer = Timer(30, child.kill)
        timer.start()
        try:
            listing = child.stdout.read(MAX_LISTING + 1)
            if len(listing) > MAX_LISTING:
                child.kill()
                raise ValueError("oversized cached tree listing")
            if child.wait() != 0:
                raise ValueError("cached tree unavailable")
            return listing
        finally:
            timer.cancel()


def tree(checkout, ref):
    """Read normal Python blobs only, hashing actual bytes before UTF-8 decoding."""
    selected = []
    partial = False
    records = git(checkout, "ls-tree", "-rz", ref)
    for record in records.split(b"\0"):
        if not record:
            continue
        info, raw = record.split(b"\t", 1)
        if not raw.endswith((b".py", b".pyi")):
            continue
        mode, kind, oid = info.split()
        try:
            path = raw.decode()
        except UnicodeError:
            partial = True
            continue
        if (not allowed(path) or mode not in (b"100644", b"100755")
                or kind != b"blob" or len(selected) >= MAX_FILES):
            partial = True
            continue
        selected.append((path, oid))
    headers = git(checkout, "cat-file", "--batch-check",
                  data=b"".join(oid + b"\n" for _, oid in selected)).splitlines()
    requested = []
    total = 0
    for (path, oid), header in zip(selected, headers, strict=True):
        fields = header.split()
        if fields[:2] != [oid, b"blob"]:
            partial = True
            continue
        size = int(fields[2])
        if size > MAX_SOURCE or total + size > MAX_TREE:
            partial = True
            continue
        total += size
        requested.append((path, oid, size))
    stream = git(checkout, "cat-file", "--batch",
                 data=b"".join(oid + b"\n" for _, oid, _ in requested))
    files, digests = {}, {}
    pos = 0
    for path, oid, size in requested:
        start = stream.index(b"\n", pos) + 1
        if stream[pos:start].split() != [oid, b"blob", str(size).encode()]:
            raise ValueError("cached blob changed")
        raw = stream[start:start + size]
        pos = start + size + 1
        try:
            files[path] = raw.decode("utf-8-sig")
        except UnicodeError:
            partial = True
            continue
        digests[path] = sha256(raw).hexdigest()
    if selected and not files:
        raise ValueError("no available source blobs")
    return files, digests, partial


def cached_sources(checkout, head, *, snapshot_only=False, expected=None):
    """Use first parent (HEAD~1), falling back to the available HEAD snapshot."""
    if not re.fullmatch(r"[a-f0-9]{40}", head):
        raise ValueError("target needs a full Git revision")
    try:
        after, hashes, partial = tree(checkout, head)
    except (OSError, subprocess.SubprocessError, ValueError):
        if expected is not None:
            raise
        return {"gap": "cached revision unavailable"}
    if expected is not None and hashes != expected["head"]:
        raise ValueError("HEAD digest mismatch")
    single = {"files": after, "partial": partial}
    if snapshot_only:
        return single
    try:
        base = git(checkout, "rev-parse", "--verify", head + "~1").decode().strip()
        before, hashes, before_partial = tree(checkout, base)
    except (OSError, subprocess.SubprocessError, ValueError):
        if expected is not None:
            raise
        return {**single, "gap": "root, shallow or unavailable parent"}
    if expected is not None and hashes != expected["base"]:
        raise ValueError("base digest mismatch")
    result = {"base_commit": base, "before": before, "after": after,
              "partial": partial or before_partial}
    if before_partial and not partial:
        result["head_partial"] = False
    return result
