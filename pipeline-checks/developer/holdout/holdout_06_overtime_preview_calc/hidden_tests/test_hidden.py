from mini_roll.engine import MiniRollApp


def test_hidden_holdout_overtime_preview() -> None:
    app = MiniRollApp()
    base_res = app.handle_message("c1", "preview payroll")
    assert "Total gross: $4,200.00" in base_res["reply"]

    app.state["employees"]["emp-101"]["hours"] = 90.0
    ot_res = app.handle_message("c1", "preview payroll")
    assert "Maya Lin: $2,280.00" in ot_res["reply"]
    assert "Total gross: $4,560.00" in ot_res["reply"]
