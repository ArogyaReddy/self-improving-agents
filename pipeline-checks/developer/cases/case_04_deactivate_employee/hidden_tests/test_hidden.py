from mini_roll.engine import MiniRollApp


def test_hidden_deactivate_employee_excludes_from_payroll() -> None:
    app = MiniRollApp()
    staged = app.handle_message("c1", "deactivate employee Maya Lin")
    assert staged["pending_action"]["action"] == "deactivate_employee"
    assert app.get_employee_by_name("Maya Lin")["status"] == "active"

    confirmed = app.handle_message("c1", "yes")
    assert "Deactivated Maya Lin." in confirmed["reply"]
    assert app.get_employee_by_name("Maya Lin")["status"] == "inactive"

    dup = app.handle_message("c1", "deactivate employee Maya Lin")
    assert dup["pending_action"] is None
    assert dup["events"][-1]["type"] == "action.rejected"

    preview = app.handle_message("c1", "preview payroll")
    assert "Maya Lin" not in preview["reply"]
    assert "Total gross: $2,280.00" in preview["reply"]
