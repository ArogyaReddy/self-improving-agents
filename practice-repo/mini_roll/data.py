"""100% synthetic Indicatives, Employee Facts, and Knowledge topics for Mini-ROLL."""

from __future__ import annotations

import copy
from typing import Any

INITIAL_INDICATIVES: dict[str, Any] = {
    "company_name": "Sunrise Roasters LLC",
    "pay_schedule": "biweekly",
    "next_pay_date": "2027-01-15",
    "state_jurisdiction": "OR",
}

INITIAL_EMPLOYEES: dict[str, dict[str, Any]] = {
    "emp-101": {
        "id": "emp-101",
        "name": "Maya Lin",
        "role": "Barista Lead",
        "department": "Retail",
        "hourly_rate": 24.00,
        "hours": 80.0,
        "status": "active",
    },
    "emp-102": {
        "id": "emp-102",
        "name": "Devon Brooks",
        "role": "Roaster",
        "department": "Production",
        "hourly_rate": 28.50,
        "hours": 80.0,
        "status": "active",
    },
}

KNOWLEDGE_TOPICS: dict[str, str] = {
    "overtime": (
        "Overtime is paid at 1.5x the hourly rate for hours worked beyond 40 in a workweek."
    ),
    "direct deposit": (
        "Direct deposit changes take effect on the next scheduled payroll cycle."
    ),
    "pay schedule": (
        "Sunrise Roasters LLC runs payroll on a biweekly schedule."
    ),
    "sick leave": "Employees accrue 10 days of paid sick leave per year.",
}


def make_initial_state() -> dict[str, Any]:
    return {
        "indicatives": copy.deepcopy(INITIAL_INDICATIVES),
        "employees": copy.deepcopy(INITIAL_EMPLOYEES),
        "knowledge": copy.deepcopy(KNOWLEDGE_TOPICS),
    }
