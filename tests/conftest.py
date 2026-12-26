"""Runs under test must never ping the desktop: they are rehearsals, not the Manager's runs."""

import os

os.environ["PIPELINE_NOTIFY"] = "0"
