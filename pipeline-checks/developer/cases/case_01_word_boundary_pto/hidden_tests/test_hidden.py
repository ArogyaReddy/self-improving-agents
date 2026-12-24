from mini_roll.engine import MiniRollApp


def test_hidden_pto_and_crypto_word_boundary() -> None:
    app = MiniRollApp()
    pto = app.handle_message("c1", "How does PTO work?")
    assert pto["reply"] == "Full-time employees accrue 15 days of PTO per year."
    assert pto["events"][-1]["type"] == "knowledge.answered"
    assert pto["events"][-1]["detail"] == {"topic": "pto"}

    crypto = app.handle_message("c1", "What is the crypto bonus policy?")
    assert "don't have verified information" in crypto["reply"]
    assert crypto["events"][-1]["type"] == "knowledge.unmatched"
