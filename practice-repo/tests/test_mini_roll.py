"""Baseline unit and HTTP tests for synthetic Mini-ROLL."""

from __future__ import annotations

import json
import threading
import urllib.request

from mini_roll.engine import MiniRollApp
from mini_roll.server import create_server


def test_payroll_preview_action_and_event() -> None:
    app = MiniRollApp()
    resp = app.handle_message("conv-1", "Please preview payroll")
    assert "Sunrise Roasters LLC" in resp["reply"]
    assert "Maya Lin: $1,920.00" in resp["reply"]
    assert "Devon Brooks: $2,280.00" in resp["reply"]
    assert "Total gross: $4,200.00" in resp["reply"]
    assert resp["events"][-1]["type"] == "action.executed"
    assert resp["events"][-1]["action"] == "preview_payroll"


def test_mutating_rate_change_requires_confirmation() -> None:
    app = MiniRollApp()
    step1 = app.handle_message("conv-1", "set rate Maya Lin to 26.50")
    assert step1["pending_action"] is not None
    assert "Confirm changing Maya Lin's hourly rate" in step1["reply"]
    assert app.get_employee_by_name("Maya Lin")["hourly_rate"] == 24.0

    step2 = app.handle_message("conv-1", "yes")
    assert step2["pending_action"] is None
    assert app.get_employee_by_name("Maya Lin")["hourly_rate"] == 26.5
    assert "Updated Maya Lin's hourly rate to $26.50/hr" in step2["reply"]

    # Subsequent payroll preview reflects updated fact (no stale state)
    step3 = app.handle_message("conv-1", "preview payroll")
    assert "Maya Lin: $2,120.00" in step3["reply"]


def test_cancel_pending_confirmation_leaves_data_unchanged() -> None:
    app = MiniRollApp()
    app.handle_message("conv-1", "set rate Devon Brooks to 30.00")
    cancelled = app.handle_message("conv-1", "cancel")
    assert cancelled["pending_action"] is None
    assert "Cancelled" in cancelled["reply"]
    assert app.get_employee_by_name("Devon Brooks")["hourly_rate"] == 28.5


def test_knowledge_and_unknown_topic_guardrail() -> None:
    app = MiniRollApp()
    known = app.handle_message("conv-1", "How does overtime work?")
    assert "1.5x" in known["reply"]
    assert known["events"][-1]["type"] == "knowledge.answered"

    unknown = app.handle_message("conv-1", "What is the crypto bonus policy?")
    assert "don't have verified information" in unknown["reply"]
    assert unknown["events"][-1]["type"] == "knowledge.unmatched"


def test_sick_leave_knowledge_topic() -> None:
    app = MiniRollApp()
    resp = app.handle_message("conv-1", "How many days of sick leave do I get?")
    assert resp["reply"] == "Employees accrue 10 days of paid sick leave per year."
    assert resp["events"][-1]["type"] == "knowledge.answered"
    assert resp["events"][-1]["detail"] == {"topic": "sick leave"}


def test_http_server_chat_and_ui_page() -> None:
    server = create_server("127.0.0.1", 0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/") as html_res:
            html = html_res.read().decode("utf-8")
            assert html_res.status == 200
            assert 'id="chat-log"' in html
            assert 'id="message-input"' in html
            assert 'id="employee-count-badge"' in html

        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/chat",
            data=json.dumps({"conversation_id": "web-1", "message": "preview payroll"}).encode(
                "utf-8"
            ),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as api_res:
            body = json.loads(api_res.read().decode("utf-8"))
            assert api_res.status == 200
            assert "Total gross: $4,200.00" in body["reply"]
    finally:
        server.shutdown()
        server.server_close()
