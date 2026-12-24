from mini_roll.engine import MiniRollApp


def test_hidden_hire_employee() -> None:
    app = MiniRollApp()
    dup = app.handle_message("c1", "hire Maya Lin as Cashier in Retail at $22.00/hr")
    assert dup["pending_action"] is None
    assert dup["events"][-1]["type"] == "action.rejected"

    bad_rate = app.handle_message("c1", "hire Sam Patel as Baker in Production at $-5/hr")
    assert bad_rate["pending_action"] is None
    assert bad_rate["events"][-1]["type"] == "action.rejected"

    st = app.handle_message("c1", "hire Sam Patel as Baker in Production at $25.00/hr")
    assert st["pending_action"]["action"] == "hire_employee"
    assert app.get_employee_by_name("Sam Patel") is None

    ok = app.handle_message("c1", "yes")
    assert "Hired Sam Patel (emp-103) at $25.00/hr." in ok["reply"]
    prev = app.handle_message("c1", "preview payroll")
    assert "Total gross: $6,200.00" in prev["reply"]
