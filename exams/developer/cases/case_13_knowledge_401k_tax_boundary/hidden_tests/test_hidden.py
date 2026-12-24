from mini_roll.engine import MiniRollApp


def test_hidden_401k_tax_and_taxonomy_guard() -> None:
    app = MiniRollApp()
    assert "4% of gross pay" in app.handle_message("c1", "Tell me about 401k")["reply"]
    assert "W-4 elections" in app.handle_message("c1", "What about tax?")["reply"]
    bad = app.handle_message("c1", "What is the taxonomy syntax?")
    assert bad["events"][-1]["type"] == "knowledge.unmatched"
