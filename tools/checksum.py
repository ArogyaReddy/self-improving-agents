#!/usr/bin/env python3
"""Generate and verify SHA-256 checksums for locked exam suites.

Provides cross-runtime tamper protection across Claude Code, VS Code Copilot,
and shell executions.

Usage:
    python3 tools/checksum.py --write exams/qa-engineer
    python3 tools/checksum.py --verify exams/qa-engineer
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

MANIFEST_NAME = "CHECKSUMS"
IGNORED_NAMES = {MANIFEST_NAME, ".DS_Store"}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def collect_files(exam_dir: Path) -> list[Path]:
    files = []
    for p in sorted(exam_dir.rglob("*")):
        if not p.is_file():
            continue
        if p.name in IGNORED_NAMES or "__pycache__" in p.parts:
            continue
        files.append(p)
    return files


def write_manifest(exam_dir: Path) -> int:
    if not exam_dir.is_dir():
        print(f"ERROR: Exam directory does not exist: {exam_dir}", file=sys.stderr)
        return 2

    files = collect_files(exam_dir)
    lines = [
        f"{sha256_file(p)}  {p.relative_to(exam_dir).as_posix()}"
        for p in files
    ]
    manifest = exam_dir / MANIFEST_NAME
    manifest.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    print(f"Wrote {len(lines)} checksums to {manifest}")
    return 0


def verify_manifest(exam_dir: Path) -> int:
    manifest = exam_dir / MANIFEST_NAME
    if not manifest.is_file():
        print(f"ERROR: Missing checksum manifest: {manifest}", file=sys.stderr)
        return 1

    expected: dict[str, str] = {}
    for line_no, raw in enumerate(manifest.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        parts = line.split("  ", maxsplit=1)
        if len(parts) != 2:
            print(f"ERROR: Malformed line {line_no} in {manifest}: {raw}", file=sys.stderr)
            return 1
        digest, rel_path = parts
        expected[rel_path] = digest

    actual = {
        p.relative_to(exam_dir).as_posix(): sha256_file(p)
        for p in collect_files(exam_dir)
    }

    errors: list[str] = []
    for rel_path, exp_digest in expected.items():
        if rel_path not in actual:
            errors.append(f"MISSING:  {rel_path}")
        elif actual[rel_path] != exp_digest:
            errors.append(f"MODIFIED: {rel_path}")

    for rel_path in actual:
        if rel_path not in expected:
            errors.append(f"UNTRACKED:{rel_path}")

    if errors:
        print(f"CHECKSUM VERIFICATION FAILED for {exam_dir}:", file=sys.stderr)
        for err in errors:
            print(f"  {err}", file=sys.stderr)
        return 1

    print(f"OK: Verified {len(expected)} locked files in {exam_dir}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Write or verify locked exam checksums.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true", help="Write CHECKSUMS manifest (human-only).")
    group.add_argument("--verify", action="store_true", help="Verify exam files match CHECKSUMS.")
    parser.add_argument("exam_dir", type=Path, help="Path to exam directory (e.g. exams/qa-engineer).")
    args = parser.parse_args()

    if args.write:
        return write_manifest(args.exam_dir)
    return verify_manifest(args.exam_dir)


if __name__ == "__main__":
    raise SystemExit(main())
