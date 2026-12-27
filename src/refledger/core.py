"""Capture deterministic, bounded-scope evidence from local Git repositories."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from typing import BinaryIO

MIB = 1024 * 1024
DEFAULT_LIMIT = 100 * MIB
SCOPES = {"heads": ("refs/heads/",), "heads-tags": ("refs/heads/", "refs/tags/")}
TYPES = ("blob", "commit", "tag", "tree")
SCHEMA = 1


class AuditError(Exception):
    """An audit could not be completed reliably."""


class Git:
    def __init__(self, path: Path, timeout: float):
        self.path = path.resolve(strict=True)
        if not self.path.is_dir():
            raise AuditError("Repository path must be a directory.")
        self.timeout = timeout
        # Do not inherit Git-specific overrides from the calling shell.
        self.env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        self.env.update(
            GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
            GIT_NO_REPLACE_OBJECTS="1", GIT_GRAFT_FILE=os.devnull,
            GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0",
            GIT_TERMINAL_PROMPT="0", GIT_PROTOCOL_FROM_USER="0",
            GIT_ALLOW_PROTOCOL="", LC_ALL="C",
        )

    def run(self, *args: str, stdin: BinaryIO | None = None,
            stdout: BinaryIO | None = None, allowed: tuple[int, ...] = (0,)) -> subprocess.CompletedProcess:
        # No shell; no remote operations, no hooks, no checkout.
        command = ["git", "-C", str(self.path), "-c", "protocol.allow=never",
                   "-c", "core.fsmonitor=false", *args]
        try:
            result = subprocess.run(command, stdin=stdin if stdin is not None else subprocess.DEVNULL,
                                    stdout=stdout if stdout is not None else subprocess.PIPE,
                                    stderr=subprocess.PIPE, env=self.env, timeout=self.timeout,
                                    check=False)
        except subprocess.TimeoutExpired as exc:
            raise AuditError(f"Git {args[0]} exceeded the per-command timeout.") from exc
        except OSError as exc:
            raise AuditError("Could not start Git; install Git and check PATH.") from exc
        if result.returncode not in allowed:
            # Avoid echoing arbitrary repository paths/configuration or control characters.
            raise AuditError(f"Git {args[0]} failed (exit {result.returncode}). Check repository access and integrity.")
        return result

    def check(self) -> str:
        fmt = self.run("rev-parse", "--show-object-format").stdout.decode("ascii").strip()
        if fmt not in ("sha1", "sha256"):
            raise AuditError("Unsupported Git object format.")
        if self.run("rev-parse", "--is-shallow-repository").stdout.strip() != b"false":
            raise AuditError("Shallow repository: acquire complete history before auditing.")
        if self.run("config", "--get-regexp", r"^(extensions\.partialclone|remote\..*\.promisor)$",
                    allowed=(0, 1)).returncode == 0:
            raise AuditError("Partial/promisor configuration detected; use a complete non-partial clone.")
        # Reject parent-directory discovery: an accidental nested path is unsafe scope.
        bare = self.run("rev-parse", "--is-bare-repository").stdout.strip() == b"true"
        if not bare:
            top = Path(os.fsdecode(self.run("rev-parse", "--show-toplevel").stdout.rstrip(b"\n"))).resolve()
            if top != self.path:
                raise AuditError("Provide the repository root, not a nested directory.")
        elif self.run("rev-parse", "--absolute-git-dir").stdout.rstrip(b"\n"):
            gitdir = Path(os.fsdecode(self.run("rev-parse", "--absolute-git-dir").stdout.rstrip(b"\n"))).resolve()
            if gitdir != self.path:
                raise AuditError("Provide the bare repository root.")
        return fmt

    def refs(self, scope: str, fmt: str) -> dict[str, str]:
        data = self.run("for-each-ref", "--format=%(objectname)%09%(refname)", *SCOPES[scope]).stdout
        result = {}
        for line in data.split(b"\n"):
            if not line:
                continue
            fields = line.split(b"\t")
            if len(fields) != 2:
                raise AuditError("Unexpected Git ref output.")
            oid = fields[0].decode("ascii")
            name = fields[1].decode("utf-8", errors="surrogateescape")
            if not valid_oid(oid, fmt) or not name.startswith(SCOPES[scope]) or name in result:
                raise AuditError("Unexpected Git ref data.")
            result[name] = oid
        return dict(sorted(result.items()))

    def head(self) -> str | None:
        result = self.run("symbolic-ref", "--quiet", "HEAD", allowed=(0, 1))
        return (result.stdout.rstrip(b"\n").decode("utf-8", "surrogateescape")
                if result.returncode == 0 else None)


def valid_oid(value: object, fmt: str) -> bool:
    return isinstance(value, str) and re.fullmatch(
        r"[0-9a-f]{%d}" % (40 if fmt == "sha1" else 64), value) is not None


def capture(path: Path, *, scope: str = "heads-tags", limit: int = DEFAULT_LIMIT,
            timeout: float = 300) -> dict:
    """Scan unique reachable objects from captured ref OIDs, not moving ref names."""
    import math
    if scope not in SCOPES or type(limit) is not int or limit < 1 or not math.isfinite(timeout) or timeout <= 0:
        raise AuditError("Invalid scope, limit or timeout.")
    git = Git(path, timeout)
    fmt = git.check()
    refs = git.refs(scope, fmt)
    head = git.head()
    counts = dict.fromkeys(TYPES, 0)
    blob_bytes = 0
    largest_blob = 0
    oversized = []
    if refs:
        # Spool object IDs and headers to disk, never read blob contents into Python.
        with tempfile.TemporaryFile() as roots, tempfile.TemporaryFile() as objects, tempfile.TemporaryFile() as headers:
            for oid in sorted(set(refs.values())):
                roots.write(oid.encode("ascii") + b"\n")
            roots.seek(0)
            git.run("rev-list", "--objects", "--no-object-names", "--stdin", stdin=roots, stdout=objects)
            objects.seek(0)
            git.run("cat-file", "--batch-check=%(objectname) %(objecttype) %(objectsize)",
                    stdin=objects, stdout=headers)
            headers.seek(0)
            for line in headers:
                parts = line.split()
                if len(parts) != 3:
                    raise AuditError("Missing or unreadable reachable object.")
                oid, kind, size_text = (part.decode("ascii") for part in parts)
                if not valid_oid(oid, fmt) or kind not in counts or not size_text.isdecimal():
                    raise AuditError("Unexpected object metadata.")
                size = int(size_text)
                counts[kind] += 1
                if kind == "blob":
                    blob_bytes += size
                    largest_blob = max(largest_blob, size)
                    if size >= limit:
                        oversized.append({"oid": oid, "bytes": size})
    if refs != git.refs(scope, fmt) or head != git.head():
        raise AuditError("Repository refs changed during capture; retry with a quiescent repository.")
    return {
        "schema": SCHEMA, "object_format": fmt, "scope": scope,
        "limit_bytes_inclusive": limit, "symbolic_head": head, "refs": refs,
        "object_counts": counts, "blob_bytes": blob_bytes, "largest_blob_bytes": largest_blob,
        "oversized_blobs": sorted(oversized, key=lambda item: (-item["bytes"], item["oid"])),
    }


def validate(data: object) -> dict:
    """Reject malformed or incompatible snapshots rather than report a false match."""
    def require(condition: bool) -> None:
        if not condition:
            raise AuditError("Invalid or unsupported snapshot.")
    def nonnegative(value: object) -> bool:
        return type(value) is int and value >= 0
    require(isinstance(data, dict))
    d = data
    require(set(d) == {"schema", "object_format", "scope", "limit_bytes_inclusive", "symbolic_head",
                       "refs", "object_counts", "blob_bytes", "largest_blob_bytes", "oversized_blobs"})
    require(type(d["schema"]) is int and d["schema"] == SCHEMA)
    fmt, scope = d["object_format"], d["scope"]
    require(fmt in ("sha1", "sha256") and isinstance(scope, str) and scope in SCOPES)
    limit = d["limit_bytes_inclusive"]
    require(nonnegative(limit) and limit > 0)
    require(d["symbolic_head"] is None or isinstance(d["symbolic_head"], str))
    refs = d["refs"]
    require(isinstance(refs, dict))
    require(all(isinstance(name, str) and name.startswith(SCOPES[scope]) and valid_oid(oid, fmt)
                for name, oid in refs.items()))
    counts = d["object_counts"]
    require(isinstance(counts, dict) and set(counts) == set(TYPES) and all(nonnegative(v) for v in counts.values()))
    require(nonnegative(d["blob_bytes"]) and nonnegative(d["largest_blob_bytes"]))
    require(d["largest_blob_bytes"] <= d["blob_bytes"])
    require(counts["blob"] > 0 or d["blob_bytes"] == 0)
    require(bool(refs) == bool(sum(counts.values())))
    oversized = d["oversized_blobs"]
    require(isinstance(oversized, list))
    seen = set()
    for item in oversized:
        require(isinstance(item, dict) and set(item) == {"oid", "bytes"})
        require(valid_oid(item["oid"], fmt) and nonnegative(item["bytes"]) and limit <= item["bytes"] <= d["largest_blob_bytes"])
        require(item["oid"] not in seen)
        seen.add(item["oid"])
    flagged_bytes = sum(i["bytes"] for i in oversized)
    require(len(seen) <= counts["blob"] and flagged_bytes <= d["blob_bytes"])
    # Every unflagged blob is smaller than the inclusive limit and no
    # larger than the recorded maximum. Zero-length blobs are valid.
    remaining_count = counts["blob"] - len(seen)
    remaining_bytes = d["blob_bytes"] - flagged_bytes
    require(remaining_bytes <= remaining_count * min(limit - 1, d["largest_blob_bytes"]))
    require(bool(oversized) == (d["largest_blob_bytes"] >= limit))
    if oversized:
        require(max(i["bytes"] for i in oversized) == d["largest_blob_bytes"])
    return d


def read_snapshot(path: Path) -> dict:
    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise AuditError("Duplicate key in snapshot.")
            result[key] = value
        return result
    try:
        with path.open(encoding="utf-8") as stream:
            return validate(json.load(stream, object_pairs_hook=unique_pairs))
    except (OSError, ValueError, RecursionError) as exc:
        raise AuditError("Could not read snapshot as UTF-8 JSON.") from exc


def compare(source: dict, target: dict, *, check_head: bool = False, allow_extra: bool = False) -> dict:
    source, target = validate(source), validate(target)
    for field in ("object_format", "scope", "limit_bytes_inclusive"):
        if source[field] != target[field]:
            raise AuditError(f"Incompatible snapshots: {field} differs.")
    left, right = source["refs"], target["refs"]
    missing = sorted(left.keys() - right.keys())
    extra = sorted(right.keys() - left.keys())
    changed = [{"ref": name, "source": left[name], "target": right[name]}
               for name in sorted(left.keys() & right.keys()) if left[name] != right[name]]
    head_equal = source["symbolic_head"] == target["symbolic_head"]
    # Reachable aggregates should match when the complete ref maps match.
    same_aggregates = all(source[k] == target[k] for k in ("object_counts", "blob_bytes", "largest_blob_bytes"))
    same_aggregates &= {i["oid"]: i["bytes"] for i in source["oversized_blobs"]} == {
        i["oid"]: i["bytes"] for i in target["oversized_blobs"]}
    matched = not (missing or changed or (extra and not allow_extra) or (check_head and not head_equal))
    if not extra and not same_aggregates:
        matched = False
    return {
        "schema": SCHEMA, "matched": matched, "source_ref_count": len(left),
        "target_ref_count": len(right), "missing_refs": missing, "extra_refs": extra,
        "changed_refs": changed, "symbolic_head_equal": head_equal,
        "aggregate_metadata_equal": same_aggregates,
        "policy": {"allow_extra": allow_extra, "check_head": check_head},
    }
