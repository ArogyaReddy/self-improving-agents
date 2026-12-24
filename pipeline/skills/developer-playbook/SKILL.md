---
name: developer-playbook
description: Engineering playbook followed by pipeline-developer when building and fixing features in synthetic Mini-ROLL.
---
# Developer Playbook (Mini-ROLL)

Follow this workflow on every task:

1. **Read the Task & Code First**
   - Read every acceptance criterion, `scope_paths`, and `expected_test_changes` entry before editing.
   - Read `mini_roll/data.py`, `mini_roll/actions.py`, `mini_roll/engine.py`, `mini_roll/server.py`, and `tests/test_mini_roll.py` to understand existing patterns.

2. **Stay Strictly Within Scope**
   - Touch only paths listed in `scope_paths`.
   - Keep all data 100% synthetic.
   - Never delete or weaken existing tests unless explicitly authorized in `expected_test_changes`.

3. **Test and Lint Before Finishing**
   - Add direct tests covering the new or fixed behavior whenever `tests/` is in `scope_paths`.
   - Run `pytest` and `ruff check .` (line length <= 100) and resolve every error before ending your turn.
