#!/usr/bin/env python3
"""Sync canonical agents and skills from kit/ into .claude/ and .github/.

Enforces F22 safeguards:
- Fails (exit 1) when kit/ contains 0 canonical files.
- Detects (--check) and removes orphan files in .claude/ and .github/.
- Never overwrites or deletes an existing Reviewer runtime copy without --allow-reviewer.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IGNORED_NAMES = {".DS_Store", ".gitkeep"}
LOCKED_REVIEWER_NAMES = {"axon-reviewer.md", "axon-reviewer.agent.md"}


def is_locked_reviewer(path: Path) -> bool:
    return path.name in LOCKED_REVIEWER_NAMES


def expected_mappings(root: Path = ROOT) -> list[tuple[Path, Path]]:
    kit_agents = root / "kit" / "agents"
    kit_skills = root / "kit" / "skills"
    claude_agents = root / ".claude" / "agents"
    claude_skills = root / ".claude" / "skills"
    github_agents = root / ".github" / "agents"
    github_skills = root / ".github" / "skills"

    pairs: list[tuple[Path, Path]] = []

    if kit_agents.is_dir():
        for src in sorted(kit_agents.glob("*.md")):
            # Claude Code uses <name>.md; VS Code Copilot uses <name>.agent.md
            pairs.append((src, claude_agents / src.name))
            pairs.append((src, github_agents / f"{src.stem}.agent.md"))

    if kit_skills.is_dir():
        for src in sorted(kit_skills.rglob("*")):
            if not src.is_file() or src.name in IGNORED_NAMES:
                continue
            rel = src.relative_to(kit_skills)
            pairs.append((src, claude_skills / rel))
            pairs.append((src, github_skills / rel))

    return pairs


def collect_runtime_files(root: Path = ROOT) -> list[tuple[Path, Path]]:
    """Return (file_path, base_runtime_dir) for every existing synced file."""
    bases = [
        root / ".claude" / "agents",
        root / ".github" / "agents",
        root / ".claude" / "skills",
        root / ".github" / "skills",
    ]
    found: list[tuple[Path, Path]] = []
    for base in bases:
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file() or p.name in IGNORED_NAMES:
                continue
            found.append((p, base))
    return found


def prune_empty_parents(file_path: Path, stop_at: Path) -> None:
    parent = file_path.parent
    while parent != stop_at and stop_at in parent.parents:
        try:
            parent.rmdir()
        except OSError:
            break
        parent = parent.parent


def sync(
    check_only: bool = False,
    allow_reviewer: bool = False,
    root: Path = ROOT,
) -> int:
    pairs = expected_mappings(root)
    if not pairs:
        print(
            f"ERROR: No canonical agent or skill files found under {root / 'kit'} (0 files).",
            file=sys.stderr,
        )
        return 1

    expected_dsts = {dst for _, dst in pairs}
    orphans = [
        (path, base)
        for path, base in collect_runtime_files(root)
        if path not in expected_dsts
    ]

    if check_only:
        out_of_sync: list[str] = []
        for src, dst in pairs:
            if not dst.is_file() or dst.read_bytes() != src.read_bytes():
                out_of_sync.append(f"{dst.relative_to(root)} != {src.relative_to(root)}")
        for orphan_path, _ in orphans:
            out_of_sync.append(f"ORPHAN: {orphan_path.relative_to(root)}")

        if out_of_sync:
            print("Runtime sync drift detected:", file=sys.stderr)
            for item in out_of_sync:
                print(f"  {item}", file=sys.stderr)
            return 1
        print(f"OK: {len(pairs)} runtime file mappings are in sync.")
        return 0

    # Pre-flight lock check before touching any files
    if not allow_reviewer:
        locked_targets: list[str] = []
        for src, dst in pairs:
            if is_locked_reviewer(dst) and dst.is_file() and dst.read_bytes() != src.read_bytes():
                locked_targets.append(f"OVERWRITE: {dst.relative_to(root)}")
        for orphan_path, _ in orphans:
            if is_locked_reviewer(orphan_path):
                locked_targets.append(f"DELETE:    {orphan_path.relative_to(root)}")
        if locked_targets:
            print(
                "ERROR: Refusing to overwrite or delete locked Reviewer runtime file(s) "
                "without --allow-reviewer:",
                file=sys.stderr,
            )
            for item in locked_targets:
                print(f"  {item}", file=sys.stderr)
            return 1

    for src, dst in pairs:
        src_bytes = src.read_bytes()
        if dst.is_file() and dst.read_bytes() == src_bytes:
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        print(f"Synced {src.relative_to(root)} -> {dst.relative_to(root)}")

    for orphan_path, base in orphans:
        orphan_path.unlink()
        prune_empty_parents(orphan_path, base)
        print(f"Removed orphan {orphan_path.relative_to(root)}")

    print(
        f"Done: Synced {len(pairs)} runtime file mappings across .claude/ and .github/ "
        f"(removed {len(orphans)} orphan(s))."
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Sync canonical kit/ into .claude/ and .github/."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Check parity (including orphans and non-empty kit/) without writing files.",
    )
    parser.add_argument(
        "--allow-reviewer",
        action="store_true",
        help="Human Manager flag allowing overwrite or removal of locked axon-reviewer copies.",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=ROOT,
        help="Repository root directory (defaults to project root; override in tests).",
    )
    args = parser.parse_args()
    return sync(
        check_only=args.check,
        allow_reviewer=args.allow_reviewer,
        root=args.root.resolve(),
    )


if __name__ == "__main__":
    raise SystemExit(main())
