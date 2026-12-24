from mini_roll.engine import MiniRollApp


def test_hidden_holdout_clear_chat() -> None:
    app = MiniRollApp()
    app.handle_message("c1", "set rate Maya Lin to 29.00")
    app.handle_message("c2", "preview payroll")
    res = app.handle_message("c1", "clear chat")
    assert res["reply"] == "Conversation history cleared."
    assert res["pending_action"] is None
    assert len(res["messages"]) == 1
    assert res["events"][-1]["type"] == "conversation.cleared"
    assert len(app.conversations["c2"]["messages"]) == 2
