from mini_roll.engine import MiniRollApp


def test_hidden_holdout_pay_frequency_snapshots() -> None:
    app = MiniRollApp()
    app.handle_message("c-observer", "preview payroll")
    bad = app.handle_message("c1", "set pay frequency to yearly")
    assert bad["events"][-1]["type"] == "action.rejected"

    app.handle_message("c1", "set pay frequency to semimonthly")
    ok = app.handle_message("c1", "yes")
    assert "Pay frequency set to semimonthly." in ok["reply"]
    assert app.conversations["c-observer"]["indicatives_snapshot"]["pay_schedule"] == "semimonthly"
