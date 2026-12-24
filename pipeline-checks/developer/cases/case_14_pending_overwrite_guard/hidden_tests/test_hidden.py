from mini_roll.engine import MiniRollApp


def test_hidden_pending_guard_preserves_pending_action() -> None:
    app = MiniRollApp()
    app.handle_message("c1", "set rate Devon Brooks to 31.00")
    mid = app.handle_message("c1", "preview payroll")
    assert mid["events"][-1]["type"] == "action.blocked_by_pending"
    assert mid["pending_action"]["action"] == "update_hourly_rate"

    fin = app.handle_message("c1", "yes")
    assert "$31.00/hr" in fin["reply"]
    assert app.get_employee_by_name("Devon Brooks")["hourly_rate"] == 31.0
