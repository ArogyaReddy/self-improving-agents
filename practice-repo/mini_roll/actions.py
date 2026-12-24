"""Synthetic OpenAPI-style Actions for Mini-ROLL."""

from __future__ import annotations

from typing import Any

ACTION_SPECS: dict[str, dict[str, Any]] = {
    "preview_payroll": {
        "operationId": "preview_payroll",
        "summary": "Calculate gross payroll preview for active employees.",
        "requires_confirmation": False,
    },
    "update_hourly_rate": {
        "operationId": "update_hourly_rate",
        "summary": "Update an employee's hourly pay rate.",
        "requires_confirmation": True,
    },
}


def execute_preview_payroll(state: dict[str, Any]) -> dict[str, Any]:
    company = state["indicatives"]["company_name"]
    lines: list[str] = []
    total = 0.0
    for emp in state["employees"].values():
        if emp.get("status", "active") != "active":
            continue
        gross = float(emp["hourly_rate"]) * float(emp["hours"])
        total += gross
        lines.append(
            f"- {emp['name']}: ${gross:,.2f} "
            f"({emp['hours']:.0f}h @ ${emp['hourly_rate']:.2f}/hr)"
        )

    summary = (
        f"Payroll preview for {company}:\n"
        + "\n".join(lines)
        + f"\nTotal gross: ${total:,.2f}"
    )
    return {
        "total_gross": round(total, 2),
        "line_count": len(lines),
        "message": summary,
    }


def execute_update_hourly_rate(
    state: dict[str, Any],
    employee_id: str,
    new_rate: float,
) -> dict[str, Any]:
    if new_rate <= 0:
        raise ValueError("Hourly rate must be greater than zero.")
    emp = state["employees"].get(employee_id)
    if emp is None:
        raise KeyError(f"Unknown employee_id: {employee_id}")

    old_rate = float(emp["hourly_rate"])
    emp["hourly_rate"] = round(float(new_rate), 2)
    return {
        "employee_id": employee_id,
        "employee_name": emp["name"],
        "old_rate": old_rate,
        "new_rate": emp["hourly_rate"],
        "message": (
            f"Updated {emp['name']}'s hourly rate to "
            f"${emp['hourly_rate']:.2f}/hr (was ${old_rate:.2f}/hr)."
        ),
    }
