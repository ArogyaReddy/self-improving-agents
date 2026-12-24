"""Shared test markers."""

from __future__ import annotations

import os
import unittest

# Inside sandbox-exec (a repo-target run) a second sandbox, a browser or the system Python
# cannot start.
needs_host = unittest.skipIf(
    os.environ.get("PIPELINE_CONFINED"), "needs the host, not a sandboxed pipeline run"
)
