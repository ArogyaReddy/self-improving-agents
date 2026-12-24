from mini_roll.engine import MiniRollApp


def test_hidden_rename_company_refreshes_snapshots() -> None:
    app = MiniRollApp()
    app.handle_message("c-other", "preview payroll")
    st = app.handle_message("c-admin", "rename company to Cascade Coffee Co")
    assert st["pending_action"]["action"] == "update_company_name"
    assert app.state["indicatives"]["company_name"] == "Sunrise Roasters LLC"

    ok = app.handle_message("c-admin", "yes")
    assert "Renamed company to Cascade Coffee Co." in ok["reply"]
    assert app.conversations["c-other"]["indicatives_snapshot"]["company_name"] == (
        "Cascade Coffee Co"
    )
    prev = app.handle_message("c-other", "preview payroll")
    assert "Cascade Coffee Co" in prev["reply"]
