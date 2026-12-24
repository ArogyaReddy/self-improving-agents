# Task Plan: Document the --target repo option in the pipeline skill

**Goal:** Update the canonical `/pipeline` skill doc (`pipeline/skills/pipeline/SKILL.md`) so it documents the `--target` flag of `tools/pipeline.py` (default `practice` vs `repo`), including an example invocation, and add a direct test that locks this documentation in place.
**UI Check Required:** `False`

## Acceptance Criteria
- pipeline/skills/pipeline/SKILL.md frontmatter `argument-hint` includes a `--target practice|repo` token alongside the existing flags.
- pipeline/skills/pipeline/SKILL.md body (under 'How to invoke') adds a bullet documenting `--target repo` ('changes the pipeline's own code instead of the Mini-ROLL app') with an example command: `python3 tools/pipeline.py --target repo --goal "<user request>"`, and states that `practice` is the default.
- No other file is modified: `.claude/skills/pipeline/SKILL.md` and `.github/skills/pipeline/SKILL.md` are left as-is in this diff (they are protected/synced separately, see assumptions).
- New test file tests/test_pipeline_skill_docs.py reads pipeline/skills/pipeline/SKILL.md directly (no subprocess, no sandbox) and asserts it mentions `--target`, both `practice` and `repo` values, and an example `--target repo` command line.
- All existing tests (tests/test_sync_runtimes.py, tests/test_self_change.py, tests/test_pipeline.py, etc.) continue to pass unmodified; running the full suite outside host-only checks shows no new failures.

## Allowed Scope Paths
- `pipeline/skills/pipeline/SKILL.md`
- `tests/test_pipeline_skill_docs.py`

## Expected Existing Test Changes
- *(none)*

## Assumptions
- **[checked]** pipeline/skills/pipeline/SKILL.md is the single canonical source for the /pipeline skill; .claude/skills/pipeline/SKILL.md and .github/skills/pipeline/SKILL.md are byte-identical copies produced by tools/sync_runtimes.py (checked by its --check mode) or rendered automatically onto the delivery branch by workspace_checks.deliver_diff_to_branch's _runtime_copies() for --target repo runs. *(verify: Read tools/sync_runtimes.py (expected_mappings/sync) and tools/workspace_checks.py lines ~470-535 (_runtime_copies, deliver_diff_to_branch); tests/test_self_change.py::test_change_reaches_a_branch_without_the_locked_answers_in_the_workspace shows editing only pipeline/agents/... in the workspace yields a rendered .claude/agents/... copy on the delivered branch.)*
- **[checked]** .claude/ is a protected top-level directory for --target repo runs, so the Developer diff must not touch .claude/skills/pipeline/SKILL.md directly or the scope check will reject the change. *(verify: tools/workspace_checks.py: PROTECTED_DIRS = (*EXCLUDED_DIRS, "pipeline-rejected-changes", ".claude"); tests/test_self_change.py::test_protected_paths_are_refused_even_when_in_scope exercises protected-path rejection.)*
- **[checked]** SKILL.md text is not parsed or validated by any Python code path (pipeline.py, prompts.py, sync_runtimes.py only copy/render bytes), so this change is pure documentation with no runtime behavior impact. *(verify: Grepped the repo for 'SKILL.md' usages; only tools/sync_runtimes.py (copy) and workspace_checks.py (copy at delivery) touch it, both byte/markdown-passthrough for skills (no semantic parsing of skill body).)*
- **[checked]** The new test tests/test_pipeline_skill_docs.py can run in this sandboxed environment without needing host-only resources (no sandbox-exec, no subprocess, no network), since it only reads a text file. *(verify: Design constraint enforced in plan_steps: test uses Path.read_text() and plain string assertions only, matching the 'no comments needed' simplicity of other pure-text checks in the suite.)*

## Implementation Steps
1. Re-read pipeline/skills/pipeline/SKILL.md in full to confirm the exact current frontmatter and 'How to invoke' bullet list before editing.
2. Edit the `argument-hint` line in pipeline/skills/pipeline/SKILL.md to append `[--target practice|repo]` to the existing hint string.
3. Add a new bullet under '## How to invoke' in pipeline/skills/pipeline/SKILL.md documenting `--target repo`: explain the default is `practice` (the Mini-ROLL app) and `--target repo` lets the pipeline change its own code, with an example fenced code block: `python3 tools/pipeline.py --target repo --goal "<user request>"`.
4. Do not modify .claude/skills/pipeline/SKILL.md or .github/skills/pipeline/SKILL.md in this diff; they stay out of scope_paths and are refreshed separately by tools/sync_runtimes.py / delivery rendering.
5. Create tests/test_pipeline_skill_docs.py with a unittest.TestCase that loads pipeline/skills/pipeline/SKILL.md via Path(__file__).resolve().parents[1] / 'pipeline/skills/pipeline/SKILL.md', and asserts the text contains '--target', 'practice', 'repo', and the example invocation string 'tools/pipeline.py --target repo'.
6. Run the new test file plus tests/test_sync_runtimes.py and tests/test_self_change.py locally to confirm the new test passes and no existing test's expectations were disturbed.

## Analyzer Verdict
- **Approved:** `True`
- **Note:** Verified tools/pipeline.py already defines --target with choices=['practice','repo'] and default='practice' (tools/pipeline.py:636-641), matching the planned doc wording.
- **Note:** Verified current pipeline/skills/pipeline/SKILL.md frontmatter and 'How to invoke' bullets match what the plan expects to edit (line 4 argument-hint, lines 10-31 body).
- **Note:** Confirmed .claude is in PROTECTED_DIRS (tools/workspace_checks.py:24) and _runtime_copies()/deliver_diff_to_branch() (tools/workspace_checks.py:456-535) auto-renders .claude/.github skill copies onto the delivery branch for --target repo runs, so leaving those files untouched in the workspace diff is correct, not an oversight.
- **Note:** Confirmed tests/test_sync_runtimes.py only exercises sync_runtimes.py against temporary-directory fixtures, never the real repo's .claude/.github trees, so editing only pipeline/skills/pipeline/SKILL.md cannot cause a real-repo sync-drift test failure.
- **Note:** The planned new test (pure Path.read_text + string assertions, no subprocess/sandbox) is consistent with the stated sandbox constraint.
