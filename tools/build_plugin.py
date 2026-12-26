#!/usr/bin/env python3
"""Build the `axon-pipeline` kit for Claude Code or Copilot.

`tools/build_plugin.py <dest>` assembles a self-contained, installable Claude Code plugin
bundle from this repo's own `pipeline/` and `tools/` content: a local marketplace listing
the plugin, the plugin's agents/skills/hooks, and a vendored copy of `tools/`+`pipeline/`
under `lib/` sufficient to run `tools/pipeline.py` standalone, with no dependency on this
repo's own tree at runtime.

`tools/build_plugin.py --runtime copilot --target-project <path>` installs the equivalent
kit directly into a target project's `.github/`, since Copilot has no plugin/marketplace
concept: `.github/agents/*.agent.md`, `.github/skills/`, and the same vendored `lib/`,
with no Claude Code plugin manifest involved.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import stat
import sys
import tempfile
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.rules_home import INSTALLED_MARKER
from tools.sync_runtimes import render_agent_markdown  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]

PLUGIN_NAME = "axon-pipeline"
PLUGIN_VERSION = "0.1.0"
PLUGIN_DESCRIPTION = (
    "Self-Improving Agent Pipeline: Planner/Analyzer/Developer/Reviewer/Tester/Advisor "
    "roles driven by tools/pipeline.py."
)

AGENT_NAMES = (
    "pipeline-planner.md",
    "pipeline-analyzer.md",
    "pipeline-developer.md",
    "pipeline-reviewer.md",
    "pipeline-tester.md",
    "pipeline-advisor.md",
)

SKILL_NAMES = ("pipeline", "developer-playbook")

HOOK_SCRIPT_NAME = "pipeline-autostart.sh"

# The subset of tools/ that tools/pipeline.py needs, directly or transitively, to run
# standalone (see each module's own `from tools...import` lines).
REQUIRED_TOOL_MODULES = (
    "__init__.py",
    "interpreter.py",
    "progress.py",
    "rules_home.py",
    "learn.py",
    "project_config.py",
    "project_run.py",
    "prompts.py",
    "review_doc.py",
    "runtimes.py",
    "schemas.py",
    "sandbox_profile.py",
    "egress_proxy.py",
    "sync_runtimes.py",
    "pipeline.py",
)


class BuildError(RuntimeError):
    """Raised when the plugin bundle cannot be built safely or completely."""


def _ensure_dest_is_safe(dest: Path) -> None:
    """Refuse a destination that is, or is reached through, a symlink.

    This is checked before anything else so a malicious or mistaken destination path can
    never cause a write outside the intended tree.
    """
    if dest.is_symlink():
        raise BuildError(f"Refusing to build: destination path is a symlink: {dest}")
    parent = Path(os.path.abspath(str(dest.parent)))
    for folder in (parent, *parent.parents):
        # Root-owned links are part of the system (macOS has /tmp and /var), not a redirect.
        if folder.is_symlink() and folder.lstat().st_uid != 0:
            raise BuildError(
                "Refusing to build: a symlink in the destination's parent directory chain "
                f"resolves outside that parent ({folder} -> {folder.resolve()})"
            )


def _ensure_no_escaping_symlink(root: Path, path: Path) -> None:
    """Refuse `path` if it is, or is reached through, a symlink escaping `root`.

    Same idea as `_ensure_dest_is_safe`, anchored at an explicit root, since both `build()`
    and `install_copilot_kit()` write several directories under their root rather than
    just one top-level `dest`, so pre-existing nested contents need the same check.
    """
    if path.is_symlink():
        raise BuildError(f"Refusing to write: path is a symlink: {path}")
    real_root = Path(os.path.abspath(str(root))).resolve()
    real_path = Path(os.path.abspath(str(path))).resolve()
    try:
        real_path.relative_to(real_root)
    except ValueError:
        raise BuildError(
            f"Refusing to write: {path} resolves outside the destination root "
            f"({real_path} is not under {real_root})"
        ) from None


def _write_skill(root: Path, name: str, dst_dir: Path, run: str, follow: str) -> None:
    """Point an installed skill at the vendored pipeline, run against the user's project."""
    text = (root / "pipeline" / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
    # `--target repo` edits this pipeline's own code, which an installed copy does not have.
    text = re.sub(r"\n- \*\*Target the pipeline's own code.*?\n  ```\n", "\n", text, flags=re.S)
    text = text.replace("python3 tools/pipeline.py", run)
    text = text.replace("python3 tools/follow.py", f"python3 {follow}")
    (dst_dir / "SKILL.md").write_text(text, encoding="utf-8")


def _required_kit_sources(repo_root: Path) -> list[Path]:
    """Agent/skill/tool sources shared by both the Claude plugin and the Copilot kit."""
    sources = [repo_root / "pipeline" / "agents" / name for name in AGENT_NAMES]
    sources += [repo_root / "pipeline" / "skills" / name / "SKILL.md" for name in SKILL_NAMES]
    sources += [repo_root / "tools" / name for name in REQUIRED_TOOL_MODULES]
    return sources


def _required_sources(repo_root: Path) -> list[Path]:
    return _required_kit_sources(repo_root) + [
        repo_root / "pipeline" / "hooks" / HOOK_SCRIPT_NAME
    ]


def _check_required_sources(repo_root: Path, sources: list[Path] | None = None) -> None:
    for src in sources if sources is not None else _required_sources(repo_root):
        if not src.is_file():
            raise BuildError(f"Required source file is missing, build aborted: {src}")


def _ignore_pycache(_dir: str, names: list[str]) -> set[str]:
    skip = ("__pycache__", "node_modules")
    return {n for n in names if n in skip or n.endswith((".pyc", ".pyo", ".zip"))}


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def build(dest: Path) -> None:
    """Build the `axon-pipeline` plugin bundle into `dest` (created if needed)."""
    dest = Path(dest)
    _ensure_dest_is_safe(dest)
    _check_required_sources(REPO_ROOT)

    plugin_dir = dest / "plugins" / PLUGIN_NAME
    agents_dir = plugin_dir / "agents"
    skills_dir = plugin_dir / "skills"
    hooks_dir = plugin_dir / "hooks"
    lib_dir = plugin_dir / "lib"
    # dest itself was already checked by _ensure_dest_is_safe; this also refuses any of
    # dest's pre-existing nested contents (e.g. dest/plugins or dest/plugins/*/lib) planted
    # as a symlink escaping dest, before any file is written.
    for candidate in (
        dest / "plugins",
        plugin_dir,
        agents_dir,
        skills_dir,
        hooks_dir,
        lib_dir,
        dest / ".claude-plugin",
        plugin_dir / ".claude-plugin",
    ):
        _ensure_no_escaping_symlink(dest, candidate)

    dest.mkdir(parents=True, exist_ok=True)

    agents_dir.mkdir(parents=True, exist_ok=True)
    for name in AGENT_NAMES:
        shutil.copy2(REPO_ROOT / "pipeline" / "agents" / name, agents_dir / name)

    for name in SKILL_NAMES:
        dst_dir = skills_dir / name
        dst_dir.mkdir(parents=True, exist_ok=True)
        _write_skill(
            REPO_ROOT, name, dst_dir,
            'python3 "${CLAUDE_PLUGIN_ROOT}/lib/tools/pipeline.py" --project "$PWD"',
            '"${CLAUDE_PLUGIN_ROOT}/lib/tools/follow.py"',
        )

    hooks_dir.mkdir(parents=True, exist_ok=True)
    hook_dest = hooks_dir / HOOK_SCRIPT_NAME
    shutil.copy2(REPO_ROOT / "pipeline" / "hooks" / HOOK_SCRIPT_NAME, hook_dest)
    hook_dest.chmod(hook_dest.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    _write_json(
        hooks_dir / "hooks.json",
        {
            "hooks": {
                "UserPromptSubmit": [
                    {
                        "hooks": [
                            {
                                "type": "command",
                                "command": "${CLAUDE_PLUGIN_ROOT}/hooks/pipeline-autostart.sh",
                            }
                        ]
                    }
                ]
            }
        },
    )

    lib_dir.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        REPO_ROOT / "tools", lib_dir / "tools", ignore=_ignore_pycache, dirs_exist_ok=True
    )
    shutil.copytree(
        REPO_ROOT / "pipeline", lib_dir / "pipeline", ignore=_ignore_pycache, dirs_exist_ok=True
    )
    (lib_dir / INSTALLED_MARKER).write_text("", encoding="utf-8")

    _write_json(
        plugin_dir / ".claude-plugin" / "plugin.json",
        {
            "name": PLUGIN_NAME,
            "version": PLUGIN_VERSION,
            "description": PLUGIN_DESCRIPTION,
            "skills": "./skills",
        },
    )

    _write_json(
        dest / ".claude-plugin" / "marketplace.json",
        {
            "name": f"{PLUGIN_NAME}-marketplace",
            "description": PLUGIN_DESCRIPTION,
            "owner": {"name": "Axon"},
            "plugins": [
                {
                    "name": PLUGIN_NAME,
                    "source": f"./plugins/{PLUGIN_NAME}",
                    "description": PLUGIN_DESCRIPTION,
                }
            ],
        },
    )


COPILOT_KIT_DIR = Path(".github") / "pipeline-kit"


def install_copilot_kit(target_project: Path, source_root: Path = REPO_ROOT) -> None:
    """Install the axon-pipeline kit directly into a target project for Copilot.

    Copilot has no plugin/marketplace concept, so this writes `.github/agents/*.agent.md`
    (rendered the same way `tools/sync_runtimes.py` renders its own `.github/agents/`
    runtime copies) and `.github/skills/` straight into `target_project`, plus a vendored
    `lib/` of `tools/`+`pipeline/` under `.github/pipeline-kit/lib/` sufficient to run
    `tools/pipeline.py` standalone from inside that project. There is no plugin manifest.
    """
    target_project = Path(target_project)
    kit_sources = _required_kit_sources(source_root)
    _check_required_sources(source_root, kit_sources)

    github_dir = target_project / ".github"
    agents_dir = github_dir / "agents"
    skills_dir = github_dir / "skills"
    lib_dir = target_project / COPILOT_KIT_DIR / "lib"
    for candidate in (github_dir, agents_dir, skills_dir, lib_dir):
        _ensure_no_escaping_symlink(target_project, candidate)

    agents_dir.mkdir(parents=True, exist_ok=True)
    for name in AGENT_NAMES:
        src = source_root / "pipeline" / "agents" / name
        rendered = render_agent_markdown(src.read_text(encoding="utf-8"), "copilot")
        (agents_dir / f"{src.stem}.agent.md").write_text(rendered, encoding="utf-8")

    for name in SKILL_NAMES:
        dst_dir = skills_dir / name
        dst_dir.mkdir(parents=True, exist_ok=True)
        _write_skill(
            source_root, name, dst_dir,
            f"python3 {COPILOT_KIT_DIR}/lib/tools/pipeline.py --runtime copilot --project .",
            f"{COPILOT_KIT_DIR}/lib/tools/follow.py",
        )

    lib_dir.mkdir(parents=True, exist_ok=True)
    # Python writes caches here on the first run; a dirty project would stop the next one.
    ignore_file = lib_dir.parent / ".gitignore"
    _ensure_no_escaping_symlink(target_project, ignore_file)
    ignore_file.write_text(
        "__pycache__/\nlib/pipeline-rejected-changes/\n", encoding="utf-8"
    )
    shutil.copytree(
        source_root / "tools", lib_dir / "tools", ignore=_ignore_pycache, dirs_exist_ok=True
    )
    shutil.copytree(
        source_root / "pipeline", lib_dir / "pipeline", ignore=_ignore_pycache, dirs_exist_ok=True
    )
    (lib_dir / INSTALLED_MARKER).write_text("", encoding="utf-8")


_AXON_AUTOSTART = """## Automatic start (off unless switched on)

Axon already steers ordinary requests, so this plugin starts only when asked
(`/axon-pipeline:pipeline <what you want>`). A project switches automatic start on with an empty
`.pipeline-autostart` file at its top folder, or `PIPELINE_AUTOSTART=1`; `0` switches it off.

"""


def export_to_axon(axon_root: Path) -> Path:
    """Write the plugin into the Axon framework's `plugins/axon-pipeline/`, and nothing else.

    Axon's marketplace file and settings are hand-maintained there. The copy follows Axon's
    rules: no version, no em dash, one skill, and automatic start off.
    """
    axon_root = Path(axon_root).resolve()
    market = axon_root / ".claude-plugin" / "marketplace.json"
    if not market.is_file() or json.loads(market.read_text("utf-8")).get("name") != "axon":
        raise BuildError(f"Not the Axon framework (no 'axon' marketplace): {axon_root}")
    target = axon_root / "plugins" / PLUGIN_NAME
    _ensure_no_escaping_symlink(axon_root, target)

    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp).resolve() / "out"
        build(stage)
        plugin = stage / "plugins" / PLUGIN_NAME
        shutil.rmtree(plugin / "agents")
        for skill in (plugin / "skills").iterdir():
            if skill.name != "pipeline":
                shutil.rmtree(skill)

        skill_file = plugin / "skills" / "pipeline" / "SKILL.md"
        text = skill_file.read_text("utf-8")
        start = text.index("## Also triggered by the autostart hook")
        text = text[:start] + _AXON_AUTOSTART + text[text.index("## How to invoke"):]
        text = text.replace("python3 ", "PYTHONDONTWRITEBYTECODE=1 python3 ")
        skill_file.write_text(text, encoding="utf-8")

        hooks_file = plugin / "hooks" / "hooks.json"
        hooks = json.loads(hooks_file.read_text("utf-8"))
        entry = hooks["hooks"]["UserPromptSubmit"][0]["hooks"][0]
        entry["command"] = f"PIPELINE_AUTOSTART_DEFAULT=off {entry['command']}"
        _write_json(hooks_file, hooks)

        _write_json(
            plugin / ".claude-plugin" / "plugin.json",
            {"name": PLUGIN_NAME, "description": PLUGIN_DESCRIPTION, "author": {"name": "arog"}},
        )
        (plugin / "lib" / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
        for path in plugin.rglob("*"):
            if path.is_file():
                content = path.read_bytes()
                if "\u2014".encode() in content:
                    path.write_bytes(content.replace("\u2014".encode(), b"-"))

        # The folder is generated, so replace it whole: a file removed here must not linger.
        if target.exists():
            shutil.rmtree(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(plugin, target)
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build the axon-pipeline Claude Code plugin bundle, or install the "
        "equivalent Copilot kit into a target project."
    )
    parser.add_argument(
        "dest",
        type=Path,
        nargs="?",
        help="Destination directory for the Claude Code plugin bundle (--runtime claude).",
    )
    parser.add_argument(
        "--runtime",
        choices=("claude", "copilot"),
        default="claude",
        help="Which kit to build: the Claude Code plugin bundle, or a Copilot install.",
    )
    parser.add_argument(
        "--target-project",
        type=Path,
        help="Target project directory to install the Copilot kit into (--runtime copilot).",
    )
    parser.add_argument(
        "--into-axon",
        type=Path,
        help="Refresh the axon-pipeline plugin inside the Axon framework at this folder.",
    )
    args = parser.parse_args(argv)

    if args.into_axon is not None:
        try:
            written = export_to_axon(args.into_axon)
        except BuildError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        print(f"Wrote {written}")
        return 0

    if args.runtime == "copilot":
        if args.target_project is None:
            parser.error("--runtime copilot requires --target-project")
        try:
            install_copilot_kit(args.target_project)
        except BuildError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        print(f"Installed {PLUGIN_NAME} Copilot kit into {args.target_project.resolve()}")
        return 0

    if args.dest is None:
        parser.error("dest is required for --runtime claude")
    try:
        build(args.dest)
    except BuildError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"Built {PLUGIN_NAME} plugin bundle at {args.dest.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
