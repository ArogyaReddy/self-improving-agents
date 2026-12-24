from mini_roll.engine import MiniRollApp


def test_hidden_transfer_department() -> None:
    app = MiniRollApp()
    miss = app.handle_message("c1", "transfer Ghost Person to Sales")
    assert miss["pending_action"] is None
    assert miss["events"][-1]["type"] == "action.rejected"

    st = app.handle_message("c1", "transfer Maya Lin to Operations")
    assert st["pending_action"]["action"] == "transfer_department"
    assert app.get_employee_by_name("Maya Lin")["department"] == "Retail"

    ok = app.handle_message("c1", "yes")
    assert "Transferred Maya Lin to Operations." in ok["reply"]
    assert app.get_employee_by_name("Maya Lin")["department"] == "Operations"
