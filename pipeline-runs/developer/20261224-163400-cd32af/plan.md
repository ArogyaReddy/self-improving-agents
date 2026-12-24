# Task Plan: Local 12-hour AM/PM run IDs with correct chronological ordering in the Pipeline runs table

**Goal:** Change `generate_run_id()` in `tools/pipeline.py` to stamp run IDs with local time in 12-hour AM/PM format (e.g. `20261224-041640PM-18080b`, no spaces or colons) instead of 24-hour UTC. Because 12-hour-labelled run IDs do not sort correctly as plain strings (e.g. `12:30 AM` and `12:00 PM` sort out of chronological order relative to other hours on the same day), add a separate UTC creation timestamp to each run's `state.json` and make `tools/review_doc.py`'s `_rows()` use that timestamp (falling back to parsing the old 24-hour UTC run-id stamp for pre-existing runs that lack it) so the "Pipeline runs" table in the review doc always lists runs oldest-first, across both old 24-hour-UTC-named runs and new 12-hour-local-named runs. Existing run folders must not be renamed or otherwise touched.
**UI Check Required:** `False`

## Acceptance Criteria
- generate_run_id() returns a string matching ^\d{8}-\d{2}\d{2}\d{2}(AM|PM)-[0-9a-f]{6}$ (e.g. 20261224-041640PM-18080b), with no spaces or colons anywhere in the string.
- generate_run_id() derives its timestamp from local time (datetime.now() with no explicit UTC timezone), not datetime.now(dt.UTC).
- Each pipeline run's state.json (written by run_pipeline_start) gains a UTC creation-timestamp field (e.g. created_at_utc, ISO-8601, produced by datetime.now(dt.UTC).isoformat()) independent of the human-readable run_id, populated on both the quick and planned run_pipeline_start paths.
- tools/review_doc.py::_rows() (and therefore update_review_doc) orders rows oldest-first by actual time: it uses each state's created_at_utc when present, and falls back to parsing the legacy YYYYMMDD-HHMMSS prefix of run_id as a UTC timestamp when created_at_utc is absent (pre-existing/legacy runs).
- A test fixture mixing one legacy 24-hour-UTC-named run (no created_at_utc) with two new 12-hour-local-named runs on the same calendar day, chosen so that plain lexical/path sort of the run IDs would misorder them (e.g. a 12:30 AM run and an 11:30 PM run on the same day), demonstrates the table lists all three runs oldest-first by actual time, not by string/lexical order of run_id.
- No existing run folder under pipeline-runs/developer/ is renamed, moved, or deleted by this change; legacy runs keep their original 24-hour UTC run_id and directory name forever.
- All new and existing tests in tests/test_pipeline.py, tests/test_review_doc.py, tests/test_containment.py, tests/test_self_change.py, and tests/test_improve.py pass.
- ruff passes on all modified/added files.

## Allowed Scope Paths
- `tools/pipeline.py`
- `tools/review_doc.py`
- `tests/test_pipeline.py`
- `tests/test_review_doc.py`

## Expected Existing Test Changes
- *(none)*

## Assumptions
- **[checked]** generate_run_id() currently returns a single string built from dt.datetime.now(dt.UTC).strftime("%Y%m%d-%H%M%S") plus a 6-char uuid hex suffix, and is called exactly once per run, in run_pipeline_start (tools/pipeline.py:62-64,227). *(verify: Read tools/pipeline.py lines 58-65 and 225-254.)*
- **[checked]** tools/review_doc.py::_rows() currently builds rows in sorted(glob(...)) order, which is a path/string sort, and relies on the old run_id format sorting identically to chronological order; it skips any state.json lacking a "mode" key (used to exclude improve-* round states). *(verify: Read tools/review_doc.py lines 20-35.)*
- **[checked]** No other code in the repo (tests or tools/improve.py) depends on run IDs sorting lexicographically as a proxy for chronological order in a way that is in scope for this task; tools/improve.py's own sorted(results_dir.iterdir()) in evaluate_trigger_status only needs a deterministic (not necessarily chronological) order and is unaffected functionally by the run_id format change, so it is out of scope. *(verify: Grepped tools/improve.py and tests/ for generate_run_id, run_id, _rows, created_at, sorted(; read tools/improve.py:90-160,255-304.)*
- **[checked]** No test currently asserts on the exact run_id regex/format or on multi-row ordering in the Pipeline runs table, so introducing the new format and new sort key will not require expected_test_changes to any existing baseline test. *(verify: Grepped tests/ for generate_run_id, run_id, _rows, 'Pipeline runs', created_at; read tests/test_containment.py ReviewDocTests (lines 168-185) and tests/test_self_change.py and tests/test_pipeline.py in full.)*
- **[checked]** state.json is free-form JSON (no schema validation enforced on the full state dict, only on task.json/analyzer/checker outputs via tools/schemas.py), so adding a new created_at_utc key to the state dict will not break validate_task_plan/validate_analyzer_output/validate_checker_output or JSON schema checks. *(verify: Read tools/schemas.py usage sites in tools/pipeline.py; state dict is only ever round-tripped via json.dumps/json.loads in save_run_state/review_doc/improve.py, never schema-validated.)*

## Implementation Steps
1. In tools/pipeline.py, change generate_run_id() to build its stamp from local time: dt.datetime.now().strftime("%Y%m%d-%I%M%S%p") (note %I for 12-hour, %p for AM/PM, no dt.UTC argument), keeping the existing -{uuid.uuid4().hex[:6]} suffix. Confirm %p output is uppercase AM/PM in the project's locale; uppercase the stamp explicitly only if needed so parsing/tests can rely on uppercase AM/PM.
2. In run_pipeline_start (tools/pipeline.py), right after computing run_id = generate_run_id(), add "created_at_utc": dt.datetime.now(dt.UTC).isoformat() to the state dict literal that is built for both the quick and planned paths (it is the same dict used by both, so one addition covers both).
3. In tools/review_doc.py, add 'import datetime as dt' and a small helper, e.g. _run_timestamp(state: dict, run_id: str) -> dt.datetime, that returns dt.datetime.fromisoformat(state["created_at_utc"]) when that key is present, and otherwise parses the legacy run-id prefix ("-".join(run_id.split("-")[:2])) with dt.datetime.strptime(stamp, "%Y%m%d-%H%M%S").replace(tzinfo=dt.UTC) as the fallback for pre-existing 24-hour-UTC-named runs.
4. Rewrite _rows() to: (1) iterate (repo_root / "pipeline-runs").glob("*/*/state.json") without pre-sorting, (2) load each state and skip entries missing "mode" exactly as before, (3) collect the surviving (state_file, state) pairs, (4) sort that collected list by _run_timestamp(state, state.get("run_id") or state_file.parent.name) ascending (oldest first), (5) build the same row strings as before but in that sorted order.
5. Add tests/test_pipeline.py::test_generate_run_id_is_local_12_hour_with_am_pm verifying the format via regex ^\d{8}-\d{6}(AM|PM)-[0-9a-f]{6}$ and no spaces/colons, plus test_generate_run_id_uses_local_time_not_utc that patches tools.pipeline.dt.datetime with a fixed datetime.now return value and asserts generate_run_id() embeds the expected 12-hour/AM-PM-formatted stamp and that .now() was called with no timezone argument.
6. Create tests/test_review_doc.py with direct unit tests against tools.review_doc.update_review_doc/_rows: build a temp repo with pipeline-runs/developer/<run_id>/state.json fixtures for (a) one legacy run with a 24-hour UTC run_id and no created_at_utc, (b) a new-format run named with a 12:30 AM local stamp plus an explicit created_at_utc that is chronologically earliest, and (c) a new-format run named with an 11:30 PM local stamp (same calendar day as (b)) plus a created_at_utc that is chronologically latest -- chosen so plain string/path sort of the run IDs would place (c) before (b). Call update_review_doc against a scratch markdown doc with the <!-- pipeline-runs:start/end --> markers and assert the three run_ids appear in the doc in oldest-first order matching their real timestamps, not their lexical run_id order. Also assert the legacy run's original run_id/folder name is unchanged/untouched on disk.
7. Run python3 -m pytest tests/test_pipeline.py tests/test_review_doc.py tests/test_containment.py tests/test_self_change.py tests/test_improve.py and ruff check tools/pipeline.py tools/review_doc.py tests/test_pipeline.py tests/test_review_doc.py.

## Analyzer Verdict
- **Approved:** `True`
- **Note:** Assumption 4's verification cites 'tests/test_containment.py ReviewDocTests (lines 168-185)' but the actual class there is `ReviewDocSafetyTests` (lines 154-162), which only tests broken-marker-pair safety, not ordering — a minor inaccuracy in the writeup, not a blocker since no conflicting assertion exists.
- **Note:** Plan step 1 already anticipates the %p-locale-casing risk and specifies a fallback (explicit uppercasing); worth confirming during implementation but not a blocker.
- **Note:** No real run folders currently exist under pipeline-runs/developer/ in this workspace, so the 'don't touch existing runs' criterion is only exercised via synthetic test fixtures — fine for this repo's current state.
