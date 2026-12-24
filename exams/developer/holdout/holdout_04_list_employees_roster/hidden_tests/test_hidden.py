from mini_roll.engine import MiniRollApp


def test_hidden_holdout_list_employees() -> None:
    app = MiniRollApp()
    res = app.handle_message("c1", "list employees")
    assert "- emp-101: Maya Lin (Barista Lead, Retail) — $24.00/hr" in res["reply"]
    assert "- emp-102: Devon Brooks (Roaster, Production) — $28.50/hr" in res["reply"]
    assert res["events"][-1]["action"] == "list_employees"
