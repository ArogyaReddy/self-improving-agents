from mini_roll.engine import MiniRollApp


def test_hidden_holdout_ira_and_pirate_guard() -> None:
    app = MiniRollApp()
    ok = app.handle_message("c1", "Can I contribute to an IRA?")
    assert "Roth or Traditional IRA" in ok["reply"]
    no = app.handle_message("c1", "Is there a pirate miracle bonus?")
    assert no["events"][-1]["type"] == "knowledge.unmatched"
