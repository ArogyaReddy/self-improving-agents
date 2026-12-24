"""Unit and integration tests for tools/sandbox_profile.py (M1a isolation proofs)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from tests.support import needs_host

ROOT = Path(__file__).resolve().parents[1]


class SandboxProfileTests(unittest.TestCase):
    def test_claude_project_slug_replaces_non_alnum_with_dash(self) -> None:
        from tools.sandbox_profile import claude_project_slug

        self.assertEqual(
            claude_project_slug(Path("/private/var/folders/tmp.AbC_12/work")),
            "-private-var-folders-tmp-AbC-12-work",
        )

    @needs_host
    def test_sandbox_blocks_repo_and_outbound_port80_but_allows_work_dir(self) -> None:
        from tools.sandbox_profile import build_sbpl_profile, run_sandboxed

        with tempfile.TemporaryDirectory() as tmp:
            work_dir = Path(tmp).resolve()
            (work_dir / "allowed.txt").write_text("hello-work", encoding="utf-8")
            profile_text = build_sbpl_profile(
                project_root=ROOT,
                work_dir=work_dir,
                extra_deny_paths=[],
            )
            profile_path = work_dir / "test.sb"
            profile_path.write_text(profile_text, encoding="utf-8")

            # 1. Reading inside work_dir succeeds
            ok_res = run_sandboxed(
                profile_path=profile_path,
                cwd=work_dir,
                cmd=["/bin/cat", str(work_dir / "allowed.txt")],
            )
            self.assertEqual(ok_res.returncode, 0, ok_res.stderr)
            self.assertEqual(ok_res.stdout, "hello-work")

            # 2. The project root (check answers included) is blocked by the kernel sandbox
            denied_file = ROOT / "pipeline-checks" / "developer" / "CHECKSUMS"
            deny_res = run_sandboxed(
                profile_path=profile_path,
                cwd=work_dir,
                cmd=["/bin/cat", str(denied_file)],
            )
            self.assertNotEqual(deny_res.returncode, 0)
            self.assertIn("Operation not permitted", deny_res.stderr)

            # 3. Non-443 outbound TCP (e.g. port 80) is blocked by kernel sandbox
            net_res = run_sandboxed(
                profile_path=profile_path,
                cwd=work_dir,
                cmd=[
                    sys.executable,
                    "-c",
                    (
                        "import socket; s=socket.socket(); s.settimeout(1.5); "
                        "s.connect(('1.1.1.1', 80))"
                    ),
                ],
            )
            self.assertNotEqual(net_res.returncode, 0)
            self.assertIn("PermissionError", net_res.stderr)


if __name__ == "__main__":
    unittest.main()
