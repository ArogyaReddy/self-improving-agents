"""Unit tests for tools/review_doc.py's chronological ordering of the runs table."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tools.review_doc import END, START, update_review_doc


def write_state(run_dir: Path, run_id: str, **extra: object) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    state = {
        "run_id": run_id,
        "status": "DONE",
        "mode": "quick",
        "target": "practice",
        "branch": f"task/{run_id}",
        **extra,
    }
    (run_dir / "state.json").write_text(json.dumps(state, indent=2), encoding="utf-8")


class RunsTableOrderingTests(unittest.TestCase):
    def test_runs_are_listed_oldest_first_despite_lexical_run_id_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_root = Path(tmp)
            runs_dir = repo_root / "pipeline-runs" / "developer"

            # Legacy 24-hour-UTC-named run, no created_at_utc: actual middle time.
            legacy_run_id = "20261224-093000-aaaaaa"
            write_state(runs_dir / legacy_run_id, legacy_run_id)

            # New 12-hour-local-named run, 12:30 AM, chronologically earliest.
            early_run_id = "20261224-123000AM-bbbbbb"
            write_state(
                runs_dir / early_run_id,
                early_run_id,
                created_at_utc="2026-12-24T00:30:00+00:00",
            )

            # New 12-hour-local-named run, 11:30 PM, chronologically latest.
            # Lexically, "1130..." < "1230..." < "0930..." is NOT how run_id strings sort,
            # but the point is that plain string sort of run_id does not match real time.
            late_run_id = "20261224-113000PM-cccccc"
            write_state(
                runs_dir / late_run_id,
                late_run_id,
                created_at_utc="2026-12-24T23:30:00+00:00",
            )

            doc = repo_root / "report.md"
            doc.write_text(f"# Report\n\n{START}\n{END}\n", encoding="utf-8")

            update_review_doc(repo_root, doc)

            text = doc.read_text(encoding="utf-8")
            ordered_ids = (early_run_id, legacy_run_id, late_run_id)
            positions = [text.index(run_id) for run_id in ordered_ids]
            self.assertEqual(positions, sorted(positions))

            # Legacy run folder/run_id must remain untouched on disk.
            self.assertTrue((runs_dir / legacy_run_id / "state.json").is_file())
            legacy_state = json.loads(
                (runs_dir / legacy_run_id / "state.json").read_text(encoding="utf-8")
            )
            self.assertEqual(legacy_state["run_id"], legacy_run_id)
            self.assertNotIn("created_at_utc", legacy_state)


if __name__ == "__main__":
    unittest.main()
