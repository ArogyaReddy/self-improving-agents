from mini_roll.engine import MiniRollApp


def test_hidden_update_jurisdiction() -> None:
    app = MiniRollApp()
    app.handle_message("c-other", "preview payroll")
    bad = app.handle_message("c1", "set jurisdiction to OREGON")
    assert bad["pending_action"] is None
    assert bad["events"][-1]["type"] == "action.rejected"

    app.handle_message("c1", "set jurisdiction to wa")
    ok = app.handle_message("c1", "yes")
    assert "Updated jurisdiction to WA." in ok["reply"]
    assert app.conversations["c-other"]["indicatives_snapshot"]["state_jurisdiction"] == "WA"
