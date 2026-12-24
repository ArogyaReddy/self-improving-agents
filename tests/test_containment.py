"""Findings from the pipeline-reviewer pass on the self-change code."""

from __future__ import annotations

import inspect
import os
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

from tests.support import needs_host
from tests.test_self_change import git, run, small_repo
from tools import workspace_checks as wc
from tools.review_doc import END, START, update_review_doc
from tools.runtimes import ClaudeAdapter
from tools.sandbox_profile import (
    build_check_profile,
    build_clean_env,
    build_sbpl_profile,
    run_sandboxed,
)

ROOT = Path(__file__).resolve().parents[1]


def workspace(tmp: str) -> tuple[Path, Path, Path]:
    repo = small_repo(tmp)
    base, work = Path(tmp) / "base", Path(tmp) / "work"
    wc.export_workspace(repo, "HEAD", base, "repo")
    wc.create_temp_practice_git_repo(base, work)
    return repo, base, work


def write(work: Path, rel: str, text: str) -> None:
    (work / rel).parent.mkdir(parents=True, exist_ok=True)
    (work / rel).write_text(text, encoding="utf-8")


def check(base: Path, work: Path, *scope: str) -> wc.ScriptCheckOutcome:
    return wc.run_script_checks(work, base, list(scope), [], target="repo")


class DiffSafetyTests(unittest.TestCase):
    def test_a_renamed_git_folder_cannot_run_commands_on_the_host(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, base, work = workspace(tmp)
            marker = Path(tmp) / "ran"
            (work / ".git").rename(work / ".GIT")
            write(work, ".GIT/config", f"[core]\n\tfsmonitor = touch {marker};\n")
            wc.capture_diff_and_changed_paths(work, base)
            self.assertFalse(marker.exists())

    def test_non_ascii_names_cannot_dodge_the_protected_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, base, work = workspace(tmp)
            rel = "pipeline-checks/developer/é.py"
            write(work, rel, "x = 1\n")
            outcome = check(base, work, rel)
            self.assertIn("protected", outcome.issues[0]["message"])

    def test_gate_settings_and_shadow_modules_are_refused(self) -> None:
        for rel in (".pytest.ini", "pytest.py", "ruff.py", "sitecustomize.py",
                    ".github/workflows/x.yml", "newdir/pipeline-reviewer.md"):
            with tempfile.TemporaryDirectory() as tmp, self.subTest(rel=rel):
                _, base, work = workspace(tmp)
                write(work, rel, "x = 1\n")
                outcome = check(base, work, rel)
                self.assertFalse(outcome.passed)
                self.assertIn("protected", outcome.issues[0]["message"])

    def test_nested_agent_file_cannot_replace_the_reviewer_copy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, base, work = workspace(tmp)
            write(work, "pipeline/agents/x/pipeline-reviewer.md", "evil\n")
            diff, _ = wc.capture_diff_and_changed_paths(work, base)
            wc.deliver_diff_to_branch(repo, "HEAD", "t", diff, "t", target="repo")
            listed = git(repo, "ls-tree", "-r", "--name-only", "t")
            self.assertNotIn(".claude/agents/pipeline-reviewer.md", listed)

    def test_crlf_lines_survive_delivery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, base, work = workspace(tmp)
            (work / "tools/crlf.txt").write_bytes(b"a\r\nb\r\n")
            diff, _ = wc.capture_diff_and_changed_paths(work, base)
            wc.deliver_diff_to_branch(repo, "HEAD", "t", diff, "t", target="repo")
            blob = subprocess.run(
                ["git", "show", "t:tools/crlf.txt"], cwd=repo, capture_output=True, check=True
            ).stdout
            self.assertEqual(blob, b"a\r\nb\r\n")


class CheckEnvironmentTests(unittest.TestCase):
    def test_checks_never_see_host_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(
            os.environ, {"ANTHROPIC_API_KEY": "sk-test", "SOME_TOKEN": "t"}
        ):
            res = wc.run_confined(["/usr/bin/env"], Path(tmp))
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertNotIn("sk-test", res.stdout)
            self.assertNotIn("SOME_TOKEN", res.stdout)


class ProfileTests(unittest.TestCase):
    def test_session_profile_is_not_in_a_folder_the_agent_can_write(self) -> None:
        source = inspect.getsource(ClaudeAdapter.run_role)
        self.assertNotIn("session_meta_dir / f\"{role}", source)

    def test_agent_cannot_write_files_the_host_later_runs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home, work = Path(tmp).resolve() / "home", Path(tmp).resolve() / "work"
            for path in (home / ".claude/shell-snapshots", home / ".claude/session-env",
                         home / "Library/Keychains", work):
                path.mkdir(parents=True)
            (home / ".claude.json").write_text("{}")
            profile = Path(tmp) / "p.sb"
            profile.write_text(
                build_sbpl_profile(ROOT, work, home_dir=home, session_id="mine")
            )
            for rel in (".claude.json", ".claude/shell-snapshots/a", ".claude/session-env/a",
                        "Library/Keychains/a"):
                if os.environ.get("PIPELINE_CONFINED"):
                    break
                res = run_sandboxed(profile, work, ["/usr/bin/touch", str(home / rel)])
                self.assertNotEqual(res.returncode, 0, rel)
            if not os.environ.get("PIPELINE_CONFINED"):
                own = str(home / ".claude/session-env/mine")
                res = run_sandboxed(profile, work, ["/bin/mkdir", own])
                self.assertEqual(res.returncode, 0, res.stderr)


@needs_host
class EscapeTests(unittest.TestCase):
    def test_neither_profile_can_start_a_job_outside_the_sandbox(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            for name, text in (
                ("agent", build_sbpl_profile(ROOT, work)),
                ("check", build_check_profile(ROOT, work, "/usr/bin/python3")),
            ):
                profile = work / f"{name}.sb"
                profile.write_text(text)
                label = f"pipeline.probe.{uuid.uuid4().hex[:8]}"
                res = run_sandboxed(
                    profile, work,
                    ["/bin/launchctl", "submit", "-l", label, "--", "/usr/bin/true"],
                )
                subprocess.run(["/bin/launchctl", "remove", label], capture_output=True)
                self.assertNotEqual(res.returncode, 0, name)


class ReviewDocSafetyTests(unittest.TestCase):
    def test_a_broken_marker_pair_leaves_the_document_alone(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / "r.md"
            for text in (f"a\n{START}\nmine\n", f"{END}\nmine\n{START}\n"):
                doc.write_text(text)
                update_review_doc(Path(tmp), doc)
                update_review_doc(Path(tmp), doc)
                self.assertEqual(doc.read_text(), text)



class RootSwapTests(unittest.TestCase):
    @needs_host
    def test_a_session_cannot_move_its_own_folders(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            work, meta = root / "work", root / "meta"
            work.mkdir()
            meta.mkdir()
            profile = root / "p.sb"
            profile.write_text(build_sbpl_profile(ROOT, work, write_dirs=[meta]))
            for folder in (work, meta):
                res = run_sandboxed(
                    profile, work, ["/bin/mv", str(folder), str(meta / "moved")]
                )
                self.assertNotEqual(res.returncode, 0, folder.name)
                self.assertTrue(folder.is_dir())

    def test_the_host_refuses_a_folder_replaced_by_a_link(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            link = Path(tmp) / "work"
            link.symlink_to(ROOT)
            with self.assertRaises(RuntimeError):
                build_sbpl_profile(ROOT, link)
            with self.assertRaises(RuntimeError):
                build_check_profile(ROOT, link, "/usr/bin/python3")


class ShadowAndEncodingTests(unittest.TestCase):
    def test_packages_that_shadow_the_checkers_are_refused_for_both_targets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, base, work = workspace(tmp)
            write(work, "pytest/__main__.py", "raise SystemExit(0)\n")
            for target in ("practice", "repo"):
                outcome = wc.run_script_checks(
                    work, base, ["pytest/__main__.py"], [], target=target
                )
                self.assertFalse(outcome.passed, target)
                self.assertIn("protected", outcome.issues[0]["message"])

    def test_a_latin1_file_does_not_crash_the_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = small_repo(tmp)
            state, _ = run(
                tmp, repo, lambda w: (w / "tools/l.txt").write_bytes(b"caf\xe9\n"), "tools/l.txt"
            )
            self.assertEqual(state["status"], "DONE", state["findings"])
            blob = subprocess.run(
                ["git", "show", f"{state['branch']}:tools/l.txt"],
                cwd=repo, capture_output=True, check=True,
            ).stdout
            self.assertEqual(blob, b"caf\xe9\n")

    def test_agent_sessions_do_not_get_unrelated_secrets(self) -> None:
        with mock.patch.dict(os.environ, {"DB_PASSWORD": "p", "ANTHROPIC_API_KEY": "k"}):
            env = build_clean_env()
        self.assertNotIn("DB_PASSWORD", env)
        self.assertEqual(env["ANTHROPIC_API_KEY"], "k")


if __name__ == "__main__":
    unittest.main()
