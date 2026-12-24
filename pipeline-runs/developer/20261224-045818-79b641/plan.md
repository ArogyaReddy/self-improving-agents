# Task Plan: Add active employee count badge to Mini-ROLL chat header

**Goal:** Add an element with id='employee-count-badge' inside the header of mini_roll/static/index.html that displays '<N> active employees' (for example '2 active employees') updated dynamically from data.employees inside refreshState(), and add a test in tests/test_mini_roll.py verifying GET / includes id="employee-count-badge".
**UI Check Required:** `True`

## Acceptance Criteria
- GET / returns HTML containing an element with id="employee-count-badge".
- In refreshState() in mini_roll/static/index.html, #employee-count-badge textContent updates to '<count> active employees' based on active employees in data.employees (rendering '2 active employees' on initial load).
- A test in tests/test_mini_roll.py asserts id="employee-count-badge" is present in GET / response HTML and all existing tests continue to pass.

## Allowed Scope Paths
- `mini_roll/static/index.html`
- `tests/test_mini_roll.py`

## Expected Existing Test Changes
- *(none)*

## Assumptions
- **[checked]** /api/state returns employees array with status field. *(verify: Read mini_roll/engine.py get_conversation_state and mini_roll/data.py)*

## Implementation Steps
1. Add <div class="badge" id="employee-count-badge"></div> in header of mini_roll/static/index.html and update its textContent in renderSidebar/refreshState to `${activeCount} active employees`.
2. Add assertion or test in tests/test_mini_roll.py checking id="employee-count-badge" in GET /.
3. Run pytest and ruff check . without creating lockfiles.
