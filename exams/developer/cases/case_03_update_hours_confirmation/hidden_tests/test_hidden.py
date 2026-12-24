from mini_roll.engine import MiniRollApp


def test_hidden_update_hours_confirmation_and_bounds() -> None:
    app = MiniRollApp()
    bad = app.handle_message("c1", "set hours Maya Lin to 200")
    assert bad["pending_action"] is None
    assert bad["events"][-1]["type"] == "action.rejected"
    assert bad["events"][-1]["action"] == "update_hours"

    staged = app.handle_message("c1", "set hours Maya Lin to 70")
    assert staged["pending_action"] is not None
    assert staged["pending_action"]["action"] == "update_hours"
    assert app.get_employee_by_name("Maya Lin")["hours"] == 80.0

    done = app.handle_message("c1", "yes")
    assert done["pending_action"] is None
    assert "Updated Maya Lin's hours to 70.0h." in done["reply"]
    assert app.get_employee_by_name("Maya Lin")["hours"] == 70.0

    preview = app.handle_message("c1", "preview payroll")
    assert "Maya Lin: $1,680.00" in preview["reply"]
