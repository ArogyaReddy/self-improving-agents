"""Runtime adapters for isolated Claude Code (`claude -p`) and Copilot CLI (`copilot -p`) runs."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tools.egress_proxy import CLAUDE_HOSTS, COPILOT_HOSTS, EgressProxy
from tools.rules_home import rule_files
from tools.sandbox_profile import build_sbpl_profile, claude_project_slug, run_sandboxed
from tools.schemas import SchemaValidationError, extract_json_object
from tools.sync_runtimes import render_agent_markdown

DEFAULT_CLAUDE_MODEL = "claude-sonnet-5"
# The one model name every Copilot plan accepts; --model picks another where the plan allows.
DEFAULT_COPILOT_MODEL = "auto"


class RuntimeStoppedError(RuntimeError):
    """Raised when a session hits budget, timeout, auth missing, crash, or unreadable output."""

    cost_usd = 0.0  # spent by the session that failed, when the CLI reported it


def stopped_error(
    role: str, envelope: dict[str, Any], detail: str, cls: type | None = None
) -> RuntimeStoppedError:
    """The error for a failed session, carrying what that session already cost."""
    error = (cls or RuntimeStoppedError)(f"agent_error ({role}): {detail}")
    error.cost_usd = float(envelope.get("total_cost_usd") or 0.0)
    return error


class InfraError(RuntimeStoppedError):
    """The session could not run (login, CLI, provider). Not the agent's failure."""


class SessionBudgetExceeded(RuntimeStoppedError):
    """The session itself hit its own budget/credit cap, not a generic failure."""


INFRA_MARKERS = (
    "not logged in",
    "please run /login",
    "authentication",
    "api error",
    "overloaded",
    "rate limit",
    "connection error",
)

CREDIT_LIMIT_MARKERS = (
    "--max-ai-credits",
    "credit limit",
    "credit cap",
    "usage limit",
    "ai credits",
)


def _upstream_proxy() -> str | None:
    return os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")


def _read_copilot_credits(usage_file: Path) -> float:
    """Best-effort read of a Copilot session's already-spent credits."""
    if not usage_file.is_file():
        return 0.0
    try:
        u = json.loads(usage_file.read_text(encoding="utf-8"))
        return float(u.get("totalPremiumRequestCost") or 0.0)
    except (json.JSONDecodeError, ValueError):
        return 0.0


def _refuse_links(root: Path, path: Path) -> None:
    """The session can write under `root`; the host must not follow a link planted there."""
    for part in (path, *path.parents):
        if part.is_symlink():
            raise RuntimeStoppedError(f"planted_symlink: {part.name}")
        if part == root:
            return


def _session_scratch(session_meta_dir: Path) -> dict[str, str]:
    tmp = session_meta_dir / "tmp"
    _refuse_links(session_meta_dir, tmp)
    tmp.mkdir(parents=True, exist_ok=True)
    real = str(tmp.resolve())
    return {"TMPDIR": real, "CLAUDE_CODE_TMPDIR": real}


@dataclass
class AgentCallResult:
    role: str
    session_id: str
    resume: bool
    raw_text: str
    structured: dict[str, Any] | None
    cost_usd: float
    credits: float
    input_tokens: int
    output_tokens: int
    cli_version: str
    model: str


CLAUDE_ROLE_TOOLS: dict[str, tuple[str, str]] = {
    "planner": ("Read,Grep,Glob", "Edit,Write,NotebookEdit,Bash,WebFetch,WebSearch"),
    "analyzer": ("Read,Grep,Glob", "Edit,Write,NotebookEdit,Bash,WebFetch,WebSearch"),
    "developer": ("Read,Edit,Write,Grep,Glob,Bash", "WebFetch,WebSearch"),
    "reviewer": ("Read,Grep,Glob", "Edit,Write,NotebookEdit,Bash,WebFetch,WebSearch"),
    "tester": ("Read,Grep,Glob,Bash", "Edit,Write,NotebookEdit,WebFetch,WebSearch"),
    "advisor": ("Read,Edit,Write,Grep,Glob", "NotebookEdit,Bash,WebFetch,WebSearch"),
}

# --available-tools takes Copilot's real tool names (they differ by model, so list each variant);
# --allow-tool and --deny-tool take the permission kinds read, write and shell.
_COPILOT_READ = ["view", "grep", "glob", "rg"]
_COPILOT_EDIT = ["apply_patch", "edit", "create"]
_COPILOT_SHELL = ["bash", "read_bash", "stop_bash"]
COPILOT_ROLE_TOOLS: dict[str, tuple[list[str], list[str], list[str]]] = {
    "planner": (_COPILOT_READ, ["read"], ["write", "shell"]),
    "analyzer": (_COPILOT_READ, ["read"], ["write", "shell"]),
    "developer": (
        [*_COPILOT_READ, *_COPILOT_EDIT, *_COPILOT_SHELL],
        ["read", "write", "shell"],
        [],
    ),
    "reviewer": (_COPILOT_READ, ["read"], ["write", "shell"]),
    "tester": ([*_COPILOT_READ, *_COPILOT_SHELL], ["read", "shell"], ["write"]),
    "advisor": ([*_COPILOT_READ, *_COPILOT_EDIT], ["read", "write"], ["shell"]),
}


def strip_frontmatter(md_text: str) -> str:
    if md_text.startswith("---\n"):
        end_idx = md_text.find("\n---\n", 4)
        if end_idx != -1:
            return md_text[end_idx + 5 :].strip()
    return md_text.strip()


def load_canonical_agent_markdown(project_root: Path, role: str, external: bool = False) -> str:
    """`external` picks the role's wording for another repository, where one exists."""
    agents = project_root / "pipeline" / "agents"
    path = agents / f"pipeline-{role}.md"
    if external and (agents / "project" / path.name).is_file():
        path = agents / "project" / path.name
    if not path.is_file():
        raise FileNotFoundError(f"Missing canonical agent file: {path}")
    return path.read_text(encoding="utf-8")


def load_role_rules(project_root: Path, role: str) -> str:
    """Rules approved by the Manager for this role, if any (see `tools/rules_home.py`)."""
    found = [p.read_text(encoding="utf-8").strip() for p in rule_files(project_root, role)
             if p.is_file()]
    return "\n".join(text for text in found if text)


class ClaudeAdapter:
    runtime_name = "claude"
    external_project = False

    def __init__(
        self,
        project_root: Path,
        model: str = DEFAULT_CLAUDE_MODEL,
        budget_usd: float = 0.75,
        timeout_sec: float = 900.0,
        claude_bin: str | None = None,
    ) -> None:
        self.project_root = project_root.resolve()
        self.model = model
        self.budget_usd = budget_usd
        self.timeout_sec = timeout_sec
        self.claude_bin = claude_bin or shutil.which("claude") or "/opt/homebrew/bin/claude"
        self._cli_version: str | None = None

    def get_cli_version(self) -> str:
        if self._cli_version is None:
            res = subprocess.run(
                [self.claude_bin, "--version"],
                capture_output=True,
                text=True,
                check=False,
            )
            self._cli_version = res.stdout.strip() or "unknown"
        return self._cli_version

    def build_system_prompt(self, role: str, playbook_text: str | None) -> str:
        raw_agent = load_canonical_agent_markdown(self.project_root, role, self.external_project)
        body = strip_frontmatter(raw_agent)
        if playbook_text:
            body = f"{body}\n\n## Injected Playbook\n{playbook_text.strip()}"
        rules = load_role_rules(self.project_root, role)
        if rules:
            body = f"{body}\n\n## Learned Rules\n{rules}"
        return body

    def build_command(
        self,
        role: str,
        prompt: str,
        session_id: str,
        resume: bool,
        playbook_text: str | None,
        json_schema: dict[str, Any] | None,
        model: str | None = None,
        effort: str | None = None,
    ) -> list[str]:
        allowed_tools, disallowed_tools = CLAUDE_ROLE_TOOLS[role]
        sys_prompt = self.build_system_prompt(role, playbook_text)
        cmd = [
            self.claude_bin,
            "-p",
            prompt,
            "--model",
            model or self.model,
            "--setting-sources",
            "",
            "--strict-mcp-config",
            "--settings",
            '{"sandbox":{"enabled":false}}',
            "--permission-mode",
            "bypassPermissions",
            "--max-budget-usd",
            f"{self.budget_usd:.2f}",
            "--tools",
            allowed_tools,
            "--disallowedTools",
            disallowed_tools,
            "--append-system-prompt",
            sys_prompt,
            "--output-format",
            "json",
        ]
        if effort:
            cmd.extend(["--effort", effort])
        if resume:
            cmd.extend(["--resume", session_id])
        else:
            cmd.extend(["--session-id", session_id])
        if json_schema is not None:
            cmd.extend(["--json-schema", json.dumps(json_schema, separators=(",", ":"))])
        return cmd

    def run_role(
        self,
        role: str,
        prompt: str,
        work_dir: Path,
        session_meta_dir: Path,
        session_id: str | None = None,
        resume: bool = False,
        playbook_text: str | None = None,
        json_schema: dict[str, Any] | None = None,
        validator: Callable[[Any], dict[str, Any]] | None = None,
        extra_deny_paths: Sequence[Path] = (),
        model: str | None = None,
        effort: str | None = None,
    ) -> AgentCallResult:
        sid = session_id or str(uuid.uuid4())
        session_meta_dir.mkdir(parents=True, exist_ok=True)
        host_only = tempfile.TemporaryDirectory()
        profile_path = Path(host_only.name) / f"{role}.sb"
        profile_path.write_text(
            build_sbpl_profile(
                project_root=self.project_root,
                work_dir=work_dir,
                extra_deny_paths=extra_deny_paths,
                write_dirs=[session_meta_dir],
                session_id=sid,
            ),
            encoding="utf-8",
        )

        extra_env = _session_scratch(session_meta_dir)
        if os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") or os.environ.get("ANTHROPIC_API_KEY"):
            cfg_dir = session_meta_dir / "claude_config"
            cfg_dir.mkdir(parents=True, exist_ok=True)
            extra_env["CLAUDE_CONFIG_DIR"] = str(cfg_dir)

        cmd = self.build_command(
            role=role,
            prompt=prompt,
            session_id=sid,
            resume=resume,
            playbook_text=playbook_text,
            json_schema=json_schema,
            model=model,
            effort=effort,
        )

        try:
            with EgressProxy(CLAUDE_HOSTS, _upstream_proxy()) as proxy:
                proc = run_sandboxed(
                    profile_path=profile_path,
                    cwd=work_dir,
                    cmd=cmd,
                    extra_env={**extra_env, **proxy.env()},
                    timeout_sec=self.timeout_sec,
                )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeStoppedError(f"timeout: {role} exceeded {self.timeout_sec}s") from exc

        raw_lines = [ln for ln in proc.stdout.strip().splitlines() if ln.strip()]
        if not raw_lines:
            raise InfraError(
                f"crash_or_empty_output ({role}, rc={proc.returncode}): {proc.stderr[:400]}"
            )
        try:
            envelope = json.loads(raw_lines[-1])
        except json.JSONDecodeError as exc:
            raise RuntimeStoppedError(f"unreadable_cli_json ({role}): {exc}") from exc

        if envelope.get("is_error"):
            detail = str(envelope.get("result") or envelope.get("subtype"))
            infra = any(marker in detail.lower() for marker in INFRA_MARKERS)
            error = InfraError if infra else RuntimeStoppedError
            raise stopped_error(role, envelope, detail, error)
        if envelope.get("subtype") == "error_max_budget_usd":
            detail = f"cap ${self.budget_usd:.2f}"
            raise stopped_error(role, envelope, detail, SessionBudgetExceeded)

        raw_text = str(envelope.get("result") or "")
        structured_obj: dict[str, Any] | None = None
        if json_schema is not None or validator is not None:
            candidate = envelope.get("structured_output")
            if not isinstance(candidate, dict):
                try:
                    candidate = extract_json_object(raw_text)
                except SchemaValidationError as exc:
                    raise RuntimeStoppedError(f"unreadable_findings ({role}): {exc}") from exc
            if validator is not None:
                try:
                    structured_obj = validator(candidate)
                except SchemaValidationError as exc:
                    raise RuntimeStoppedError(f"invalid_findings_schema ({role}): {exc}") from exc
            else:
                structured_obj = candidate

        usage = envelope.get("usage") or {}
        in_tok = int(usage.get("input_tokens") or 0) + int(
            usage.get("cache_read_input_tokens") or 0
        ) + int(usage.get("cache_creation_input_tokens") or 0)
        out_tok = int(usage.get("output_tokens") or 0)
        cost_usd = float(envelope.get("total_cost_usd") or 0.0)

        return AgentCallResult(
            role=role,
            session_id=sid,
            resume=resume,
            raw_text=raw_text,
            structured=structured_obj,
            cost_usd=cost_usd,
            credits=0.0,
            input_tokens=in_tok,
            output_tokens=out_tok,
            cli_version=self.get_cli_version(),
            model=self.model,
        )

    def cleanup_session_transcript(self, work_dir: Path) -> None:
        if work_dir.is_symlink():
            return  # the slug of a planted link would name someone else's transcripts
        slug = claude_project_slug(work_dir)
        transcript_dir = Path.home() / ".claude" / "projects" / slug
        if transcript_dir.is_dir():
            shutil.rmtree(transcript_dir, ignore_errors=True)


class CopilotAdapter:
    runtime_name = "copilot"
    external_project = False

    def __init__(
        self,
        project_root: Path,
        model: str = DEFAULT_COPILOT_MODEL,
        max_credits: int = 30,
        timeout_sec: float = 900.0,
        copilot_bin: str | None = None,
    ) -> None:
        self.project_root = project_root.resolve()
        self.model = model
        self.max_credits = max(30, int(max_credits))
        self.timeout_sec = timeout_sec
        self.copilot_bin = (
            copilot_bin
            or shutil.which("copilot")
            or "copilot"
        )
        self._cli_version: str | None = None

    def get_cli_version(self) -> str:
        if self._cli_version is None:
            res = subprocess.run(
                [self.copilot_bin, "--version"],
                capture_output=True,
                text=True,
                check=False,
            )
            first = (res.stdout.strip().splitlines() or ["unknown"])[0]
            self._cli_version = first
        return self._cli_version

    def prepare_invocation(
        self,
        role: str,
        prompt: str,
        session_id: str,
        resume: bool,
        playbook_text: str | None,
        session_meta_dir: Path,
    ) -> tuple[list[str], dict[str, str], Path]:
        session_meta_dir.mkdir(parents=True, exist_ok=True)
        copilot_home = session_meta_dir / "copilot_home"
        agents_dir = copilot_home / "agents"
        agents_dir.mkdir(parents=True, exist_ok=True)

        raw_agent = load_canonical_agent_markdown(self.project_root, role, self.external_project)
        rendered = render_agent_markdown(raw_agent, "copilot")
        if playbook_text:
            rendered = f"{rendered}\n\n## Injected Playbook\n{playbook_text.strip()}\n"
        rules = load_role_rules(self.project_root, role)
        if rules:
            rendered = f"{rendered}\n\n## Learned Rules\n{rules}\n"
        agent_name = f"pipeline-{role}"
        agent_file = agents_dir / f"{agent_name}.agent.md"
        _refuse_links(session_meta_dir, agent_file)
        agent_file.write_text(rendered, encoding="utf-8")

        usage_file = session_meta_dir / f"usage-{role}-{uuid.uuid4().hex[:6]}.json"
        avail_tools, allow_tools, deny_tools = COPILOT_ROLE_TOOLS[role]

        cmd = [
            self.copilot_bin,
            "-p",
            prompt,
            "-s",
            "--agent",
            agent_name,
            "--model",
            self.model,
            "--no-custom-instructions",
            "--disable-builtin-mcps",
            "--excluded-tools=store_memory,vote_memory",
            "--no-ask-user",
            "--max-ai-credits",
            str(self.max_credits),
            "--usage-output-file",
            str(usage_file),
            "--available-tools",
            *avail_tools,
        ]
        for rule in allow_tools:
            cmd.extend(["--allow-tool", rule])
        for rule in deny_tools:
            cmd.extend(["--deny-tool", rule])
        if resume:
            cmd.extend(["--resume", session_id])
        else:
            cmd.extend(["--session-id", session_id])

        extra_env = {
            "COPILOT_HOME": str(copilot_home),
            "COPILOT_CACHE_HOME": str(session_meta_dir / "copilot_cache"),
            "COPILOT_PKG_CACHE_HOME": str(session_meta_dir / "copilot_cache" / "pkg"),
            "COPILOT_AUTO_UPDATE": "false",
        }
        return cmd, extra_env, usage_file

    def run_role(
        self,
        role: str,
        prompt: str,
        work_dir: Path,
        session_meta_dir: Path,
        session_id: str | None = None,
        resume: bool = False,
        playbook_text: str | None = None,
        json_schema: dict[str, Any] | None = None,
        validator: Callable[[Any], dict[str, Any]] | None = None,
        extra_deny_paths: Sequence[Path] = (),
        model: str | None = None,
        effort: str | None = None,
    ) -> AgentCallResult:
        sid = session_id or str(uuid.uuid4())
        full_prompt = prompt
        if json_schema is not None:
            full_prompt = (
                f"{prompt}\n\nRespond ONLY with a single JSON object matching this JSON Schema:\n"
                f"{json.dumps(json_schema)}"
            )
        cmd, extra_env, usage_file = self.prepare_invocation(
            role=role,
            prompt=full_prompt,
            session_id=sid,
            resume=resume,
            playbook_text=playbook_text,
            session_meta_dir=session_meta_dir,
        )
        host_only = tempfile.TemporaryDirectory()
        profile_path = Path(host_only.name) / f"copilot-{role}.sb"
        profile_path.write_text(
            build_sbpl_profile(
                project_root=self.project_root,
                work_dir=work_dir,
                extra_deny_paths=extra_deny_paths,
                write_dirs=[session_meta_dir],
            ),
            encoding="utf-8",
        )

        extra_env.update(_session_scratch(session_meta_dir))
        try:
            with EgressProxy(COPILOT_HOSTS, _upstream_proxy()) as proxy:
                proc = run_sandboxed(
                    profile_path=profile_path,
                    cwd=work_dir,
                    cmd=cmd,
                    extra_env={**extra_env, **proxy.env()},
                    timeout_sec=self.timeout_sec,
                )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeStoppedError(f"timeout: {role} exceeded {self.timeout_sec}s") from exc

        combined = f"{proc.stdout}\n{proc.stderr}"
        if "To authenticate" in combined or "Not logged in" in combined:
            raise InfraError(
                "copilot_not_authenticated: Run `copilot` -> `/login` and set COPILOT_GITHUB_TOKEN."
            )
        if proc.returncode != 0:
            detail = f"copilot_exit_{proc.returncode} ({role}): {combined.strip()[:400]}"
            if any(marker in combined.lower() for marker in CREDIT_LIMIT_MARKERS):
                error = SessionBudgetExceeded(detail)
                error.cost_usd = _read_copilot_credits(usage_file)
                raise error
            raise RuntimeStoppedError(detail)

        raw_text = proc.stdout.strip()
        structured_obj: dict[str, Any] | None = None
        if json_schema is not None or validator is not None:
            try:
                parsed = extract_json_object(raw_text)
                structured_obj = validator(parsed) if validator is not None else parsed
            except SchemaValidationError as exc:
                raise RuntimeStoppedError(f"invalid_findings_schema ({role}): {exc}") from exc

        in_tok = 0
        out_tok = 0
        credits = 0.0
        if usage_file.is_file():
            try:
                u = json.loads(usage_file.read_text(encoding="utf-8"))
                in_tok = int(u.get("lastCallInputTokens") or 0)
                out_tok = int(u.get("lastCallOutputTokens") or 0)
                credits = float(u.get("totalPremiumRequestCost") or 0.0)
            except (json.JSONDecodeError, ValueError):
                pass

        return AgentCallResult(
            role=role,
            session_id=sid,
            resume=resume,
            raw_text=raw_text,
            structured=structured_obj,
            cost_usd=0.0,
            credits=credits,
            input_tokens=in_tok,
            output_tokens=out_tok,
            cli_version=self.get_cli_version(),
            model=self.model,
        )

    def cleanup_session_transcript(self, work_dir: Path) -> None:
        return


class FakeRuntimeAdapter:
    """Deterministic zero-token runtime adapter for fast automated testing."""

    runtime_name = "fake"

    def __init__(
        self,
        planner_outputs: list[dict[str, Any]] | None = None,
        analyzer_outputs: list[dict[str, Any]] | None = None,
        developer_fn: Callable[[Path, int, bool], dict[str, Any]] | None = None,
        reviewer_outputs: list[dict[str, Any]] | None = None,
        tester_outputs: list[dict[str, Any]] | None = None,
        tester_fn: Callable[[Path, int, bool], dict[str, Any]] | None = None,
        advisor_fn: Callable[[Path], dict[str, Any]] | None = None,
        model: str = "fake-model-1.0",
    ) -> None:
        self.queues: dict[str, list[dict[str, Any]]] = {
            "planner": list(planner_outputs or []),
            "analyzer": list(analyzer_outputs or []),
            "reviewer": list(reviewer_outputs or []),
            "tester": list(tester_outputs or []),
        }
        self.developer_fn = developer_fn
        self.tester_fn = tester_fn
        self.advisor_fn = advisor_fn
        self.model = model
        self.calls: list[dict[str, Any]] = []
        self._dev_count = 0
        self._test_count = 0

    def get_cli_version(self) -> str:
        return "fake-cli-1.0"

    def run_role(
        self,
        role: str,
        prompt: str,
        work_dir: Path,
        session_meta_dir: Path,
        session_id: str | None = None,
        resume: bool = False,
        playbook_text: str | None = None,
        json_schema: dict[str, Any] | None = None,
        validator: Callable[[Any], dict[str, Any]] | None = None,
        extra_deny_paths: Sequence[Path] = (),
        model: str | None = None,
        effort: str | None = None,
    ) -> AgentCallResult:
        sid = session_id or str(uuid.uuid4())
        self.calls.append(
            {
                "role": role,
                "session_id": sid,
                "resume": resume,
                "prompt": prompt,
                "playbook_text": playbook_text,
                "model": model,
                "effort": effort,
            }
        )

        structured: dict[str, Any] | None = None
        raw_text = ""
        if role == "developer":
            self._dev_count += 1
            if self.developer_fn is not None:
                out = self.developer_fn(work_dir, self._dev_count, resume)
                raw_text = str(out.get("text") or out.get("raw_text") or "ok")
        elif role == "advisor":
            if self.advisor_fn is not None:
                candidate = self.advisor_fn(work_dir)
                structured = validator(candidate) if validator else candidate
                raw_text = json.dumps(structured)
        else:
            if role == "tester":
                self._test_count += 1
                if self.tester_fn is not None:
                    self.tester_fn(work_dir, self._test_count, resume)
            queue = self.queues.get(role) or []
            if not queue:
                raise RuntimeStoppedError(f"FakeRuntimeAdapter ran out of outputs for {role}")
            candidate = queue.pop(0)
            structured = validator(candidate) if validator else candidate
            raw_text = json.dumps(structured)

        return AgentCallResult(
            role=role,
            session_id=sid,
            resume=resume,
            raw_text=raw_text,
            structured=structured,
            cost_usd=0.01,
            credits=1.0,
            input_tokens=100,
            output_tokens=50,
            cli_version="fake-cli-1.0",
            model=self.model,
        )

    def cleanup_session_transcript(self, work_dir: Path) -> None:
        return
