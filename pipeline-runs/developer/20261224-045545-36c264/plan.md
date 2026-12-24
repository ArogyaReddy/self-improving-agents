# Task Plan: Add 'sick leave' knowledge topic to Mini-ROLL

**Goal:** Add a new knowledge topic "sick leave" with answer "Employees accrue 10 days of paid sick leave per year." to mini_roll/data.py's KNOWLEDGE_TOPICS, so that MiniRollApp._answer_knowledge (mini_roll/engine.py) matches user queries containing "sick leave" and returns this answer while emitting a "knowledge.answered" event with detail {"topic": "sick leave"}. Add a unit test in tests/test_mini_roll.py that exercises this end-to-end via MiniRollApp.handle_message.
**UI Check Required:** `False`

## Acceptance Criteria
- mini_roll/data.py KNOWLEDGE_TOPICS dict contains a new entry with key 'sick leave' and value 'Employees accrue 10 days of paid sick leave per year.' (exact string match).
- No existing KNOWLEDGE_TOPICS entries are removed or altered; INITIAL_INDICATIVES and INITIAL_EMPLOYEES are untouched.
- A new test function in tests/test_mini_roll.py creates a fresh MiniRollApp(), calls handle_message with a message whose lowercased text contains the substring 'sick leave' (e.g. 'How many days of sick leave do I get?'), and asserts resp['reply'] == 'Employees accrue 10 days of paid sick leave per year.'.
- The same test asserts resp['events'][-1]['type'] == 'knowledge.answered' and resp['events'][-1]['detail'] == {'topic': 'sick leave'}.
- All pre-existing tests in tests/test_mini_roll.py continue to pass unmodified (no expected_test_changes).
- `uv run pytest` (or `pytest`) run from the workspace root passes with the new test included, with no new failures or errors.
- No changes are made to mini_roll/engine.py, mini_roll/actions.py, mini_roll/server.py, or mini_roll/static/index.html.

## Allowed Scope Paths
- `mini_roll/data.py`
- `tests/test_mini_roll.py`

## Expected Existing Test Changes
- *(none)*

## Assumptions
- **[checked]** _answer_knowledge in mini_roll/engine.py performs substring matching: `if topic in lower_query`, iterating state['knowledge'].items() where state['knowledge'] is deep-copied from KNOWLEDGE_TOPICS at app init, so adding the 'sick leave' key to KNOWLEDGE_TOPICS in data.py is sufficient for the engine to recognize and answer the topic without any engine.py changes. *(verify: Read mini_roll/engine.py lines 195-209 and mini_roll/data.py lines 36-54 directly.)*
- **[checked]** Dict iteration order in KNOWLEDGE_TOPICS does not cause a conflict: no existing topic key ('overtime', 'direct deposit', 'pay schedule') is a substring of a message that should match 'sick leave', and 'sick leave' is not a substring of any existing topic key, so match order is unambiguous for a query like 'How many days of sick leave do I get?'. *(verify: Read existing KNOWLEDGE_TOPICS keys in mini_roll/data.py lines 36-46; none overlap with 'sick leave' as substrings in either direction.)*
- **[untested]** Running the full test suite (`uv run pytest` or `pytest`) from the workspace root after the change produces no failures. *(verify: Developer/Tester should run `pytest tests/test_mini_roll.py -q` after implementing the change and confirm all tests, including the new sick-leave test, pass.)*

## Implementation Steps
1. In mini_roll/data.py, add a new key 'sick leave' to the KNOWLEDGE_TOPICS dict (after the existing 'pay schedule' entry) with value 'Employees accrue 10 days of paid sick leave per year.'
2. In tests/test_mini_roll.py, add a new test function (e.g. test_sick_leave_knowledge_topic) that: (a) instantiates app = MiniRollApp(); (b) calls resp = app.handle_message('conv-1', 'How many days of sick leave do I get?'); (c) asserts resp['reply'] == 'Employees accrue 10 days of paid sick leave per year.'; (d) asserts resp['events'][-1]['type'] == 'knowledge.answered'; (e) asserts resp['events'][-1]['detail'] == {'topic': 'sick leave'}.
3. Run pytest (e.g. `uv run pytest` or `pytest tests/test_mini_roll.py -q`) to confirm the new test and all pre-existing tests pass with no regressions.

## Analyzer Verdict
- **Approved:** `True`
- **Note:** Verified mini_roll/engine.py's _answer_knowledge does simple substring matching over state['knowledge'] (deep-copied from KNOWLEDGE_TOPICS), confirming no engine.py change is needed.
- **Note:** Verified no existing KNOWLEDGE_TOPICS key ('overtime', 'direct deposit', 'pay schedule') overlaps with 'sick leave' as a substring, so match order is unambiguous.
- **Note:** Confirmed knowledge.answered will indeed be events[-1] for a single matching message, since message.received is emitted first in handle_message.
- **Note:** tests/test_mini_roll.py already follows the exact MiniRollApp()/handle_message/events[-1] pattern specified, so the new test is consistent with existing conventions.
