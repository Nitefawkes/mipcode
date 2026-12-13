"""Shared source admission policy for cache preparation and local analysis."""
from __future__ import annotations

from hashlib import sha256
from http.client import HTTPSConnection
import os
from pathlib import Path
import re
import subprocess
import tempfile
from threading import Timer
import time
from urllib.parse import quote

MAX_LISTING = 16_000_000
MAX_FILES = 2_000
MAX_SOURCE = 512_000
MAX_TREE = 8_000_000
MAX_BLOBS = 256
MAX_CACHE_BYTES = 48_000_000


def allowed(path: str) -> bool:
    parts = path.replace("\\", "/").split("/")
    return (path.endswith((".py", ".pyi")) and not any(
        part in ("", ".", "..") or ":" in part or "\0" in part
        or part.casefold().startswith(".env") or part.casefold().endswith((".pem", ".key"))
        or re.fullmatch(r"(?:secrets?|credentials?|private_key)\.pyi?", part, re.I)
        for part in parts))


def git_environment():
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_ALLOW_PROTOCOL="",
               GIT_NO_LAZY_FETCH="1", GIT_NO_REPLACE_OBJECTS="1", GIT_TERMINAL_PROMPT="0")
    return env


def git(checkout, *args, data=None):
    """Never negotiate a transport, even for missing partial-clone objects."""
    env = git_environment()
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


def selected_blobs(checkout, ref):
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
    return selected, partial


def tree(checkout, ref):
    """Read normal Python blobs only, hashing actual bytes before UTF-8 decoding."""
    selected, partial = selected_blobs(checkout, ref)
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


def cache_path(directory, repository, head):
    """Each revision owns an immutable bare cache, even for repeated daily scans."""
    identity = repository.lower() + "@" + head
    return Path(directory) / "objects" / sha256(identity.encode()).hexdigest()


def fetch_trees(directory, repository, head):
    """Network preparation only. No checkout, submodules, redirects or credential helpers."""
    git(directory, "init", "--bare", "-q")
    subprocess.run(["git", "--no-lazy-fetch", "-C", str(directory),
                    "-c", "credential.helper=", "-c", "http.followRedirects=false",
                    "fetch", "--no-tags", "--no-recurse-submodules", "--no-auto-maintenance",
                    "--depth=2", "--filter=blob:none", "https://github.com/" + repository + ".git", head],
                   env=dict(git_environment(), GIT_ALLOW_PROTOCOL="https"),
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   timeout=45, check=True)


def fetch_blobs(directory, repository, refs, deadline):
    """Read only admitted paths over anonymous HTTPS. Check each blob against the tree."""
    from contextlib import closing

    seen = set()
    remaining = 2 * MAX_TREE
    sides = [(ref, selected_blobs(directory, ref)[0]) for ref in refs]
    shared = set.intersection(*({oid for _, oid in files} for _, files in sides))
    # Spend the budget on changed paths on both sides before common context.
    targets = [(ref, path, oid) for ref, files in sides for path, oid in files]
    with closing(HTTPSConnection("raw.githubusercontent.com", timeout=10)) as client:
        for ref, path, oid in sorted(targets, key=lambda item: item[2] in shared):
            if oid in seen:
                continue
            if len(seen) >= MAX_BLOBS or time.monotonic() >= deadline or remaining <= 0:
                return
            seen.add(oid)
            client.request("GET", f"/{repository}/{ref}/{quote(path)}")
            with client.getresponse() as response:
                if response.status != 200:
                    raise ValueError("blob unavailable")
                body = response.read(min(MAX_SOURCE + 1, remaining + 1))
                remaining -= len(body)
                if remaining < 0 or len(body) > MAX_SOURCE:
                    client.close()
                    continue
            actual = git(directory, "hash-object", "-w", "--stdin", data=body).strip()
            if actual != oid:
                raise ValueError("blob identity mismatch")


def prepare_cache(directory, repository, head):
    """Explicit, bounded preparation. Publish a validated cache by same-volume rename."""
    if (not re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+", repository)
            or repository.split("/")[1] in {".", ".."} or not re.fullmatch("[0-9a-f]{40}", head)):
        raise ValueError("expected public owner/project and full commit")
    dest = cache_path(directory, repository, head)
    if str(dest).startswith(("//", "\\\\")):
        raise ValueError("expected local cache directory")
    if dest.is_dir():
        git(dest, "cat-file", "-e", head + "^{commit}")
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + 90
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / "bare"
        stage.mkdir()
        fetch_trees(stage, repository, head)
        parents = git(stage, "rev-list", "-1", "--parents", head).decode().split()
        if not parents or parents[0] != head:
            raise ValueError("revision mismatch")
        fetch_blobs(stage, repository, parents[:2], deadline)
        if sum(p.stat().st_size for p in stage.rglob("*") if p.is_file()) > MAX_CACHE_BYTES:
            raise ValueError("cache storage limit exceeded")
        # Reuse the offline reader before exposing any objects to the callback.
        data = cached_sources(stage, head)
        if "files" not in data and "after" not in data:
            raise ValueError("no usable snapshot")
        stage.rename(dest)
    return dest
