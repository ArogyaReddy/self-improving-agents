"""Personas for external projects, session limits, spend of stopped sessions, analyzer notes."""

from __future__ import annotations

import unittest
from pathlib import Path

from tools.pipeline import default_limits
from tools.prompts import developer_prompt
from tools.runtimes import ClaudeAdapter, RuntimeStoppedError, stopped_error

ROOT = Path(__file__).resolve().parents[1]
PLAN = {
    "title": "t", "goal": "g", "acceptance_criteria": ["c"], "ui_check_required": False,
    "scope_paths": ["a.js"], "expected_test_changes": [], "assumptions": [],
    "plan_steps": ["s"],
}


class PersonaTests(unittest.TestCase):
    def test_project_personas_do_not_mention_the_practice_app(self) -> None:
        adapter = ClaudeAdapter(project_root=ROOT)
        adapter.external_project = True
        for role in ("planner", "analyzer", "developer"):
            prompt = adapter.build_system_prompt(role, None).lower()
            for bad in ("mini-roll", "mini_roll", "practice-repo", "pytest", "synthetic"):
                self.assertNotIn(bad, prompt, (role, bad))

    def test_the_practice_persona_is_unchanged(self) -> None:
        prompt = ClaudeAdapter(project_root=ROOT).build_system_prompt("developer", None)
        self.assertIn("Mini-ROLL", ClaudeAdapter(project_root=ROOT).build_system_prompt(
            "planner", None))
        self.assertIn("pytest", prompt)


class LimitTests(unittest.TestCase):
    def test_planned_runs_get_room_to_finish_and_lite_runs_stay_cheap(self) -> None:
        self.assertEqual(default_limits(planned=True), (3.0, None))
        self.assertEqual(default_limits(planned=False), (0.80, None))
        self.assertEqual(ClaudeAdapter(project_root=ROOT).timeout_sec, 900.0)

    def test_a_stopped_session_keeps_what_it_cost(self) -> None:
        error = stopped_error("planner", {"total_cost_usd": 0.81}, "error_max_budget_usd")
        self.assertIsInstance(error, RuntimeStoppedError)
        self.assertEqual(error.cost_usd, 0.81)


class AnalyzerNoteTests(unittest.TestCase):
    def test_the_developer_is_given_the_analyzers_notes(self) -> None:
        prompt = developer_prompt(PLAN, "project", notes=["Retry wording is wrong"])
        self.assertIn("Retry wording is wrong", prompt)


if __name__ == "__main__":
    unittest.main()
