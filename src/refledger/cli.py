"""CLI for RefLedger. JSON is emitted to stdout; diagnostics to stderr."""
import argparse
import json
from pathlib import Path
import sys

from . import __version__
from .core import AuditError, DEFAULT_LIMIT, SCOPES, capture, compare, read_snapshot


def parser():
    root = argparse.ArgumentParser(prog="refledger", description=__doc__)
    root.add_argument("--version", action="version", version=__version__)
    subs = root.add_subparsers(dest="command", required=True)
    scan = subs.add_parser("scan", help="Audit local reachable Git objects and emit a snapshot")
    scan.add_argument("repository", type=Path)
    scan.add_argument("--scope", choices=SCOPES, default="heads-tags")
    scan.add_argument("--limit-bytes", type=int, default=DEFAULT_LIMIT,
                      help="Flag blobs at or above this byte count (default: 100 MiB)")
    scan.add_argument("--timeout", type=float, default=300, help="Seconds per Git command")
    diff = subs.add_parser("compare", help="Compare two previously captured JSON snapshots")
    diff.add_argument("source", type=Path)
    diff.add_argument("target", type=Path)
    diff.add_argument("--check-head", action="store_true", help="Also require symbolic HEAD equality")
    diff.add_argument("--allow-extra", action="store_true", help="Permit additional target refs")
    check = subs.add_parser("validate", help="Validate a saved scan snapshot without a repository")
    check.add_argument("snapshot", type=Path)
    return root


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.command == "scan":
            report = capture(args.repository, scope=args.scope, limit=args.limit_bytes, timeout=args.timeout)
            failed = bool(report["oversized_blobs"])
        elif args.command == "compare":
            report = compare(read_snapshot(args.source), read_snapshot(args.target),
                             check_head=args.check_head, allow_extra=args.allow_extra)
            failed = not report["matched"]
        else:
            snapshot = read_snapshot(args.snapshot)
            report = {"valid": True, "schema": snapshot["schema"]}
            failed = False
        print(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=True))
        return int(failed)
    except (AuditError, OSError, UnicodeError) as exc:
        # Avoid leaking filesystem paths in OSError messages.
        message = str(exc) if isinstance(exc, AuditError) else "Could not access or decode local data."
        print(f"refledger: {message}", file=sys.stderr)
        return 2
