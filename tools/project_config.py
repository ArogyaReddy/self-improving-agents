"""What "passing" means for a target repo: the same contract as axon's `axon-verify`.

Everything here is read from the base commit's export, never from the Developer's copy, so a
diff cannot change the checks that judge it.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

CONFIG = ".axon/config.json"
SCRIPT_FALLBACK = (
    ("lint", "npm run lint"),
    ("typecheck", "npm run typecheck"),
    ("test", "npm test"),
)
# axon's defaults (axon-guard lib/state.mjs); `tests.patterns` in the config adds to them.
TEST_PATTERNS = ("**/*.test.*", "**/*.spec.*", "test/**", "tests/**", "**/__tests__/**")


# Settings that can replace the program or the scripts a package manager command runs.
PACKAGE_MANAGER_FILES = (
    ".npmrc",
    ".yarnrc",
    ".yarnrc.yml",
    ".pnpmfile.cjs",
    "pnpm-workspace.yaml",
)


class ProjectConfigError(RuntimeError):
    """The repo does not say how to check it, so no change to it can pass."""


def glob_to_regex(glob: str) -> re.Pattern[str]:
    """`**/` is any folders (or none), `**` anything, `*` and `?` stay inside one name."""
    tokens = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}
    parts = re.split(r"((?<![^/])\*\*/|\*\*|\*|\?)", glob)
    body = "".join(tokens.get(part, re.escape(part)) for part in parts)
    return re.compile(f"^{body}$", re.IGNORECASE)  # macOS file names ignore case


def _expand_braces(glob: str) -> list[str]:
    found = re.search(r"\{([^{}]*)\}", glob)
    if not found:
        return [glob]
    head, tail = glob[: found.start()], glob[found.end() :]
    return [out for part in found[1].split(",") for out in _expand_braces(head + part + tail)]


def _matches(path: str, globs: Sequence[str]) -> bool:
    return any(glob_to_regex(g).match(path) for g in globs)


def _protects(path: str, globs: Sequence[str], folders: bool = True) -> bool:
    """Wider than a test pattern on purpose: a bare name matches in any folder (as in axon),
    and naming a folder covers everything in it. `allow` turns folders off: a folder that
    happens to match must not exempt what is inside it."""
    parts = path.split("/")
    for glob in (g for raw in globs for g in _expand_braces(raw.removeprefix("./"))):
        glob = glob.rstrip("/")
        regex = glob_to_regex(glob)
        if "/" not in glob and regex.match(parts[-1]):
            return True
        first = 0 if folders else len(parts) - 1
        if any(regex.match("/".join(parts[: i + 1])) for i in range(first, len(parts))):
            return True
    return False


def _read_json(path: Path, name: str) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))  # npm accepts a byte order mark
    except (ValueError, OSError, RecursionError) as exc:  # the diff controls the nesting
        raise ProjectConfigError(f"{name} is not readable JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ProjectConfigError(f"{name} must hold a JSON object")
    return data


def _section(data: dict, key: str, name: str) -> dict:
    value = data.get(key) or {}
    if not isinstance(value, dict):
        raise ProjectConfigError(f"{key} in {name} must be a JSON object")
    return value


def _strings(value: object, name: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise ProjectConfigError(f"{name} must be a list of non-empty strings")
    return tuple(value)


def _scripts_changed(base: Path, work: Path) -> bool:
    """A package file that cannot be read on either side counts as changed."""
    try:
        before, after = (_section(_read_json(p, p.name), "scripts", p.name) for p in (base, work))
    except ProjectConfigError:
        return True
    return before != after


@dataclass(frozen=True)
class ProjectConfig:
    commands: tuple[str, ...]
    test_patterns: tuple[str, ...]
    protected: tuple[str, ...]
    allowed: tuple[str, ...]

    def is_test(self, path: str) -> bool:
        return _matches(path, self.test_patterns)

    def refused(self, changed: Sequence[str], base_dir: Path, work_dir: Path) -> list[str]:
        """Changed paths that could alter the checks, or that the repo protects."""
        out = []
        for path in changed:
            parts = path.casefold().split("/")
            if (
                parts[0] == ".axon"
                or "node_modules" in parts
                or parts[-1] in PACKAGE_MANAGER_FILES
                or ".yarn" in parts
                or (
                    _protects(path, self.protected)
                    and not _protects(path, self.allowed, folders=False)
                )
                or (
                    parts[-1] == "package.json"
                    and _scripts_changed(base_dir / path, work_dir / path)
                )
            ):
                out.append(path)
        return out


def load_project_config(base_dir: Path) -> ProjectConfig:
    config = _read_json(base_dir / CONFIG, CONFIG)
    commands = _strings(_section(config, "verify", CONFIG).get("commands"), "verify.commands")
    if not commands:
        package = _read_json(base_dir / "package.json", "package.json")
        scripts = _section(package, "scripts", "package.json")
        commands = tuple(command for name, command in SCRIPT_FALLBACK if scripts.get(name))
    if not commands:
        raise ProjectConfigError(
            f'no verify commands: add "verify": {{"commands": [...]}} to {CONFIG}, '
            "or lint, typecheck or test scripts to package.json"
        )
    protected = _section(config, "protected", CONFIG)
    patterns = _section(config, "tests", CONFIG).get("patterns")
    return ProjectConfig(
        commands=commands,
        test_patterns=(*TEST_PATTERNS, *_strings(patterns, "tests.patterns")),
        protected=_strings(protected.get("paths"), "protected.paths"),
        allowed=_strings(protected.get("allow"), "protected.allow"),
    )
