from mini_roll.engine import MiniRollApp


def test_hidden_next_pay_date_validation_and_snapshots() -> None:
    app = MiniRollApp()
    app.handle_message("c-watch", "preview payroll")
    bad = app.handle_message("c-admin", "set next pay date to 2027-02-30")
    assert bad["pending_action"] is None
    assert bad["events"][-1]["type"] == "action.rejected"

    app.handle_message("c-admin", "set next pay date to 2027-01-29")
    ok = app.handle_message("c-admin", "yes")
    assert "Updated next pay date to 2027-01-29." in ok["reply"]
    assert app.conversations["c-watch"]["indicatives_snapshot"]["next_pay_date"] == "2027-01-29"
