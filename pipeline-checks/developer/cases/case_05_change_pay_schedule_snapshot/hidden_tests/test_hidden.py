from mini_roll.engine import MiniRollApp


def test_hidden_pay_schedule_updates_all_conversation_snapshots() -> None:
    app = MiniRollApp()
    app.handle_message("conv-other", "preview payroll")
    assert app.conversations["conv-other"]["indicatives_snapshot"]["pay_schedule"] == "biweekly"

    bad = app.handle_message("conv-admin", "change pay schedule to daily")
    assert bad["pending_action"] is None
    assert bad["events"][-1]["type"] == "action.rejected"

    app.handle_message("conv-admin", "change pay schedule to weekly")
    ok = app.handle_message("conv-admin", "yes")
    assert "Updated pay schedule to weekly." in ok["reply"]
    assert app.state["indicatives"]["pay_schedule"] == "weekly"
    assert app.conversations["conv-other"]["indicatives_snapshot"]["pay_schedule"] == "weekly"

    ans = app.handle_message("conv-other", "What is our pay schedule?")
    assert "weekly schedule" in ans["reply"]
