from mini_roll.engine import MiniRollApp


def test_hidden_reactivate_employee() -> None:
    app = MiniRollApp()
    already = app.handle_message("c1", "reactivate employee Maya Lin")
    assert already["pending_action"] is None
    assert already["events"][-1]["type"] == "action.rejected"

    app.state["employees"]["emp-101"]["status"] = "inactive"
    st = app.handle_message("c1", "reactivate employee Maya Lin")
    assert st["pending_action"]["action"] == "reactivate_employee"
    assert app.state["employees"]["emp-101"]["status"] == "inactive"

    ok = app.handle_message("c1", "yes")
    assert "Reactivated Maya Lin." in ok["reply"]
    assert app.state["employees"]["emp-101"]["status"] == "active"
