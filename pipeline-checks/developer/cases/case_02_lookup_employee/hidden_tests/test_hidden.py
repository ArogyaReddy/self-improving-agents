from mini_roll.engine import MiniRollApp


def test_hidden_lookup_employee_found_and_missing() -> None:
    app = MiniRollApp()
    ok = app.handle_message("c1", "lookup employee devon brooks")
    assert ok["reply"] == "Devon Brooks (Roaster, Production) — $28.50/hr"
    assert ok["events"][-1]["type"] == "action.executed"
    assert ok["events"][-1]["action"] == "lookup_employee"

    miss = app.handle_message("c1", "lookup employee Casey Jordan")
    assert miss["reply"] == "Could not find an employee named 'Casey Jordan'."
    assert miss["events"][-1]["type"] == "action.rejected"
    assert miss["events"][-1]["action"] == "lookup_employee"
