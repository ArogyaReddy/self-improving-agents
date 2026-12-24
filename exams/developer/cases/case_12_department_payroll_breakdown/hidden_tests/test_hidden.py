from mini_roll.engine import MiniRollApp


def test_hidden_department_payroll_breakdown() -> None:
    app = MiniRollApp()
    res = app.handle_message("c1", "department payroll")
    assert "- Production (1): $2,280.00" in res["reply"]
    assert "- Retail (1): $1,920.00" in res["reply"]
    assert res["reply"].index("Production") < res["reply"].index("Retail")
    assert "Total gross: $4,200.00" in res["reply"]
    assert res["events"][-1]["action"] == "department_payroll"
