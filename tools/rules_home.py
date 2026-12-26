"""Where approved and rejected role rules live."""

from __future__ import annotations

from pathlib import Path

# Written into an installed copy (plugin or Copilot kit) by the builder. Such a copy is replaced
# on every update, so what the Manager decides there is kept in the user's own folder.
INSTALLED_MARKER = "INSTALLED_COPY"
USER_HOME = Path.home() / ".axon" / "pipeline"


def is_installed_copy(root: Path) -> bool:
    return (root / INSTALLED_MARKER).is_file()


def rule_files(root: Path, role: str) -> list[Path]:
    """Every file holding rules for `role`, the shipped one first."""
    files = [root / "pipeline" / "rules" / f"{role}.md"]
    if is_installed_copy(root):
        files.append(USER_HOME / "rules" / f"{role}.md")
    return files


def approved_path(root: Path, role: str) -> Path:
    return rule_files(root, role)[-1]


def rejected_path(root: Path, repo_log: str) -> Path:
    return USER_HOME / "rejected-rules.md" if is_installed_copy(root) else root / repo_log
