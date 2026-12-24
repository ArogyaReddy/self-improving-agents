from mini_roll.engine import MiniRollApp


def test_hidden_holdout_promote_role() -> None:
    app = MiniRollApp()
    miss = app.handle_message("c1", "promote Nobody to Director")
    assert miss["pending_action"] is None
    assert miss["events"][-1]["type"] == "action.rejected"

    st = app.handle_message("c1", "promote Maya Lin to Store Manager")
    assert st["pending_action"]["action"] == "update_role"
    assert app.get_employee_by_name("Maya Lin")["role"] == "Barista Lead"

    ok = app.handle_message("c1", "yes")
    assert "Updated Maya Lin's role to Store Manager." in ok["reply"]
    assert app.get_employee_by_name("Maya Lin")["role"] == "Store Manager"
