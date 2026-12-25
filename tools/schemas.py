"""JSON schemas and strict Python validators for pipeline agent outputs."""

from __future__ import annotations

import json
import re
from typing import Any

ISSUE_KINDS: tuple[str, ...] = (
    "missed-requirement",
    "broke-existing",
    "stale-state",
    "wrong-action",
    "missing-confirmation",
    "made-up-answer",
    "test-gap",
    "ui-defect",
    "script-failure",
    "other",
)

TRIGGERABLE_ISSUE_KINDS: tuple[str, ...] = tuple(k for k in ISSUE_KINDS if k != "other")


class SchemaValidationError(ValueError):
    """Raised when an agent session produces unreadable or schema-invalid JSON."""


_EXPECTED_TEST_CHANGES_SCHEMA: dict[str, Any] = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "test_name": {"type": "string"},
            "reason": {"type": "string"},
        },
        "required": ["test_name", "reason"],
        "additionalProperties": False,
    },
}

_ASSUMPTIONS_SCHEMA: dict[str, Any] = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "statement": {"type": "string"},
            "status": {"type": "string", "enum": ["checked", "untested"]},
            "verification": {"type": "string"},
        },
        "required": ["statement", "status", "verification"],
        "additionalProperties": False,
    },
}

_TASK_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "order": {"type": "integer"},
        "title": {"type": "string"},
        "goal": {"type": "string"},
        "acceptance_criteria": {"type": "array", "items": {"type": "string"}},
        "ui_check_required": {"type": "boolean"},
        "scope_paths": {"type": "array", "items": {"type": "string"}},
        "expected_test_changes": _EXPECTED_TEST_CHANGES_SCHEMA,
        "assumptions": _ASSUMPTIONS_SCHEMA,
        "plan_steps": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "order",
        "title",
        "goal",
        "acceptance_criteria",
        "ui_check_required",
        "scope_paths",
        "expected_test_changes",
        "assumptions",
        "plan_steps",
    ],
    "additionalProperties": False,
}

_STORY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "acceptance_criteria": {"type": "array", "items": {"type": "string"}},
        "tasks": {"type": "array", "items": _TASK_SCHEMA},
    },
    "required": ["name", "acceptance_criteria", "tasks"],
    "additionalProperties": False,
}

_FEATURE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "stories": {"type": "array", "items": _STORY_SCHEMA},
    },
    "required": ["name", "stories"],
    "additionalProperties": False,
}

PLANNER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "requirement": {"type": "string"},
        "features": {"type": "array", "items": _FEATURE_SCHEMA},
    },
    "required": ["title", "requirement", "features"],
    "additionalProperties": False,
}

ANALYZER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "approved": {"type": "boolean"},
        "blockers": {"type": "array", "items": {"type": "string"}},
        "notes": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["approved", "blockers", "notes"],
    "additionalProperties": False,
}

CHECKER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "passed": {"type": "boolean"},
        "summary": {"type": "string"},
        "issues": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": list(ISSUE_KINDS)},
                    "message": {"type": "string"},
                    "location": {"type": "string"},
                },
                "required": ["kind", "message", "location"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["passed", "summary", "issues"],
    "additionalProperties": False,
}

ADVISOR_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "rationale": {"type": "string"},
    },
    "required": ["summary", "rationale"],
    "additionalProperties": False,
}

RULE_ROLES: tuple[str, ...] = ("planner", "analyzer", "developer", "tester")
MAX_RULE_LEN = 300

RULE_PROPOSAL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "rationale": {"type": "string"},
        "role": {"type": "string", "enum": list(RULE_ROLES)},
        "rule": {"type": "string", "maxLength": MAX_RULE_LEN},
    },
    "required": ["summary", "rationale", "role", "rule"],
    "additionalProperties": False,
}

PAST_TASK_TESTS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "test_filename": {"type": "string"},
        "test_code": {"type": "string"},
        "summary": {"type": "string"},
    },
    "required": ["test_filename", "test_code", "summary"],
    "additionalProperties": False,
}

FENCED_JSON_RE = re.compile(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```")


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Parse a JSON object from raw text or fenced markdown output."""
    text = (raw_text or "").strip()
    if not text:
        raise SchemaValidationError("Empty agent output; expected JSON object.")

    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    fenced = FENCED_JSON_RE.search(text)
    if fenced:
        try:
            parsed = json.loads(fenced.group(1))
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

    first = text.find("{")
    last = text.rfind("}")
    if first != -1 and last > first:
        try:
            parsed = json.loads(text[first : last + 1])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError as exc:
            raise SchemaValidationError(f"Could not parse JSON object: {exc}") from exc

    raise SchemaValidationError("No JSON object found in agent output.")


def _require_str_list(obj: dict[str, Any], key: str, non_empty: bool = False) -> list[str]:
    val = obj.get(key)
    if not isinstance(val, list) or not all(isinstance(x, str) and x.strip() for x in val):
        raise SchemaValidationError(f"Field '{key}' must be a list of non-empty strings.")
    if non_empty and not val:
        raise SchemaValidationError(f"Field '{key}' cannot be empty.")
    return val


def validate_task_plan(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise SchemaValidationError("Task plan must be a JSON object.")
    for str_key in ("title", "goal"):
        if not isinstance(data.get(str_key), str) or not data[str_key].strip():
            raise SchemaValidationError(f"Task plan missing non-empty '{str_key}'.")
    if not isinstance(data.get("ui_check_required"), bool):
        raise SchemaValidationError("Task plan 'ui_check_required' must be boolean.")
    _require_str_list(data, "acceptance_criteria", non_empty=True)
    scopes = _require_str_list(data, "scope_paths", non_empty=True)
    for sp in scopes:
        if sp.startswith("/") or ".." in sp.split("/"):
            raise SchemaValidationError(f"Invalid relative scope_path: {sp}")
    _require_str_list(data, "plan_steps", non_empty=True)

    etc = data.get("expected_test_changes", [])
    if not isinstance(etc, list):
        raise SchemaValidationError("'expected_test_changes' must be a list.")
    for item in etc:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("test_name"), str)
            or not isinstance(item.get("reason"), str)
        ):
            raise SchemaValidationError("Invalid entry in 'expected_test_changes'.")

    assumptions = data.get("assumptions", [])
    if not isinstance(assumptions, list):
        raise SchemaValidationError("'assumptions' must be a list.")
    for item in assumptions:
        if (
            not isinstance(item, dict)
            or item.get("status") not in {"checked", "untested"}
            or not isinstance(item.get("statement"), str)
            or not isinstance(item.get("verification"), str)
        ):
            raise SchemaValidationError("Invalid entry in 'assumptions'.")
    return data


def validate_plan_tree(data: Any) -> dict[str, Any]:
    """A requirement -> feature -> story -> task hierarchy; each task validated as a task plan."""
    if not isinstance(data, dict):
        raise SchemaValidationError("Plan tree must be a JSON object.")
    for str_key in ("title", "requirement"):
        if not isinstance(data.get(str_key), str) or not data[str_key].strip():
            raise SchemaValidationError(f"Plan tree missing non-empty '{str_key}'.")

    features = data.get("features")
    if not isinstance(features, list) or not features:
        raise SchemaValidationError("Plan tree 'features' must be a non-empty list.")

    orders: list[int] = []
    for feature in features:
        if not isinstance(feature, dict) or not isinstance(feature.get("name"), str) \
                or not feature["name"].strip():
            raise SchemaValidationError("Each feature needs a non-empty 'name'.")
        stories = feature.get("stories")
        if not isinstance(stories, list) or not stories:
            raise SchemaValidationError(
                f"Feature '{feature['name']}' needs a non-empty 'stories' list."
            )
        for story in stories:
            if not isinstance(story, dict) or not isinstance(story.get("name"), str) \
                    or not story["name"].strip():
                raise SchemaValidationError("Each story needs a non-empty 'name'.")
            _require_str_list(story, "acceptance_criteria", non_empty=True)
            tasks = story.get("tasks")
            if not isinstance(tasks, list) or not tasks:
                raise SchemaValidationError(
                    f"Story '{story['name']}' needs a non-empty 'tasks' list."
                )
            for task in tasks:
                validate_task_plan(task)
                order = task.get("order")
                if not isinstance(order, int) or isinstance(order, bool):
                    raise SchemaValidationError("Each task needs an integer 'order'.")
                orders.append(order)

    if sorted(orders) != list(range(1, len(orders) + 1)):
        raise SchemaValidationError(
            f"Task 'order' values must be exactly 1..{len(orders)} with no repeats or gaps; "
            f"got {sorted(orders)}."
        )
    return data


def validate_analyzer_output(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict) or not isinstance(data.get("approved"), bool):
        raise SchemaValidationError("Analyzer output must contain boolean 'approved'.")
    for key in ("blockers", "notes"):
        val = data.get(key)
        if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
            raise SchemaValidationError(f"Analyzer '{key}' must be a list of strings.")
    return data


def validate_checker_output(data: Any) -> dict[str, Any]:
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("passed"), bool)
        or not isinstance(data.get("summary"), str)
    ):
        raise SchemaValidationError("Checker output must contain 'passed' and 'summary'.")
    issues = data.get("issues")
    if not isinstance(issues, list):
        raise SchemaValidationError("Checker 'issues' must be a list.")
    for item in issues:
        if not isinstance(item, dict):
            raise SchemaValidationError("Each issue must be an object.")
        if item.get("kind") not in ISSUE_KINDS:
            raise SchemaValidationError(f"Invalid issue kind: {item.get('kind')}")
        if not isinstance(item.get("message"), str) or not isinstance(item.get("location"), str):
            raise SchemaValidationError("Issue requires string 'message' and 'location'.")
    if data["passed"] and issues:
        raise SchemaValidationError("Checker cannot return passed=True with non-empty issues.")
    if not data["passed"] and not issues:
        raise SchemaValidationError("Checker cannot return passed=False with empty issues.")
    return data


def validate_advisor_output(data: Any) -> dict[str, Any]:
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("summary"), str)
        or not data["summary"].strip()
        or not isinstance(data.get("rationale"), str)
        or not data["rationale"].strip()
    ):
        raise SchemaValidationError("Advisor output requires non-empty 'summary' and 'rationale'.")
    return data


def validate_role_rule(role: Any, rule: Any) -> None:
    if role not in RULE_ROLES:
        raise SchemaValidationError(f"Rule role must be one of {RULE_ROLES}, got {role!r}.")
    if not isinstance(rule, str) or not rule.strip():
        raise SchemaValidationError("Rule must be a non-empty string.")
    if "\n" in rule or "\r" in rule:
        raise SchemaValidationError("Rule must be a single line.")
    if len(rule) > MAX_RULE_LEN:
        raise SchemaValidationError(f"Rule exceeds {MAX_RULE_LEN} characters.")


def validate_rule_proposal(data: Any) -> dict[str, Any]:
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("summary"), str)
        or not data["summary"].strip()
        or not isinstance(data.get("rationale"), str)
        or not data["rationale"].strip()
    ):
        raise SchemaValidationError("Rule proposal requires non-empty 'summary' and 'rationale'.")
    validate_role_rule(data.get("role"), data.get("rule"))
    return data


def validate_past_task_tests(data: Any) -> dict[str, Any]:
    if isinstance(data, dict) and isinstance(data.get("test_filename"), str):
        data = {**data, "test_filename": data["test_filename"].removeprefix("tests/")}
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("test_filename"), str)
        or not data["test_filename"].startswith("test_")
        or not data["test_filename"].endswith(".py")
        or "/" in data["test_filename"]
        or not isinstance(data.get("test_code"), str)
        or "def test_" not in data["test_code"]
    ):
        raise SchemaValidationError("Invalid past-task hidden test output.")
    return data
