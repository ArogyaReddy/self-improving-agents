"""Conversation, Event, and scripted intent engine for synthetic Mini-ROLL."""

from __future__ import annotations

import copy
import re
from typing import Any

from mini_roll.actions import execute_preview_payroll, execute_update_hourly_rate
from mini_roll.data import make_initial_state

RATE_PATTERN = re.compile(
    r"set\s+rate\s+(?P<name>[a-zA-Z][a-zA-Z\s.'-]+?)\s+to\s+\$?(?P<rate>-?\d+(?:\.\d+)?)\b",
    re.IGNORECASE,
)


class MiniRollApp:
    """In-memory conversational engine modeling Conversations, Events, Actions, Facts, Knowledge."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.state: dict[str, Any] = make_initial_state()
        self.conversations: dict[str, dict[str, Any]] = {}
        self.events: list[dict[str, Any]] = []

    def _ensure_conversation(self, conversation_id: str) -> dict[str, Any]:
        if conversation_id not in self.conversations:
            self.conversations[conversation_id] = {
                "id": conversation_id,
                "messages": [],
                "pending_action": None,
                "indicatives_snapshot": copy.deepcopy(self.state["indicatives"]),
            }
        return self.conversations[conversation_id]

    def _emit_event(
        self,
        conversation_id: str,
        event_type: str,
        action: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        evt = {
            "seq": len(self.events) + 1,
            "conversation_id": conversation_id,
            "type": event_type,
            "action": action,
            "detail": detail or {},
        }
        self.events.append(evt)
        return evt

    def get_employee_by_name(self, name: str) -> dict[str, Any] | None:
        needle = name.strip().lower()
        for emp in self.state["employees"].values():
            if emp["name"].lower() == needle:
                return emp
        return None

    def get_conversation_state(self, conversation_id: str = "default") -> dict[str, Any]:
        conv = self._ensure_conversation(conversation_id)
        return {
            "conversation_id": conversation_id,
            "messages": list(conv["messages"]),
            "pending_action": copy.deepcopy(conv["pending_action"]),
            "indicatives": copy.deepcopy(self.state["indicatives"]),
            "employees": copy.deepcopy(list(self.state["employees"].values())),
            "events": [e for e in self.events if e["conversation_id"] == conversation_id],
        }

    def handle_message(self, conversation_id: str, message: str) -> dict[str, Any]:
        conv = self._ensure_conversation(conversation_id)
        text = message.strip()
        conv["messages"].append({"role": "user", "text": text})
        self._emit_event(conversation_id, "message.received", detail={"text": text})

        lower = text.lower()
        pending = conv["pending_action"]

        if pending is not None and lower in {"yes", "y", "confirm"}:
            reply = self._confirm_pending(conversation_id, conv, pending)
        elif pending is not None and lower in {"no", "n", "cancel"}:
            conv["pending_action"] = None
            self._emit_event(
                conversation_id,
                "action.cancelled",
                action=pending["action"],
                detail=pending["params"],
            )
            reply = "Cancelled pending update. No employee records were changed."
        elif "preview payroll" in lower or "payroll preview" in lower:
            res = execute_preview_payroll(self.state)
            self._emit_event(
                conversation_id,
                "action.executed",
                action="preview_payroll",
                detail={"total_gross": res["total_gross"]},
            )
            reply = res["message"]
        elif m := RATE_PATTERN.search(text):
            reply = self._stage_rate_change(
                conversation_id,
                conv,
                m.group("name").strip(),
                float(m.group("rate")),
            )
        else:
            reply = self._answer_knowledge(conversation_id, lower)

        conv["indicatives_snapshot"] = copy.deepcopy(self.state["indicatives"])
        conv["messages"].append({"role": "assistant", "text": reply})
        return {
            "conversation_id": conversation_id,
            "reply": reply,
            "pending_action": copy.deepcopy(conv["pending_action"]),
            "messages": list(conv["messages"]),
            "events": [e for e in self.events if e["conversation_id"] == conversation_id],
        }

    def _stage_rate_change(
        self,
        conversation_id: str,
        conv: dict[str, Any],
        name: str,
        new_rate: float,
    ) -> str:
        if new_rate <= 0:
            self._emit_event(
                conversation_id,
                "action.rejected",
                action="update_hourly_rate",
                detail={"reason": "non_positive_rate", "rate": new_rate},
            )
            return "Hourly rate must be greater than $0.00."

        emp = self.get_employee_by_name(name)
        if emp is None:
            self._emit_event(
                conversation_id,
                "action.rejected",
                action="update_hourly_rate",
                detail={"reason": "unknown_employee", "name": name},
            )
            return f"Could not find an employee named '{name}'."

        conv["pending_action"] = {
            "action": "update_hourly_rate",
            "params": {
                "employee_id": emp["id"],
                "employee_name": emp["name"],
                "new_rate": round(new_rate, 2),
            },
        }
        self._emit_event(
            conversation_id,
            "action.confirmation_requested",
            action="update_hourly_rate",
            detail=conv["pending_action"]["params"],
        )
        return (
            f"Confirm changing {emp['name']}'s hourly rate from "
            f"${emp['hourly_rate']:.2f}/hr to ${new_rate:.2f}/hr? Reply 'yes' or 'cancel'."
        )

    def _confirm_pending(
        self,
        conversation_id: str,
        conv: dict[str, Any],
        pending: dict[str, Any],
    ) -> str:
        conv["pending_action"] = None
        if pending["action"] == "update_hourly_rate":
            params = pending["params"]
            res = execute_update_hourly_rate(
                self.state,
                employee_id=params["employee_id"],
                new_rate=params["new_rate"],
            )
            self._emit_event(
                conversation_id,
                "action.executed",
                action="update_hourly_rate",
                detail={
                    "employee_id": res["employee_id"],
                    "old_rate": res["old_rate"],
                    "new_rate": res["new_rate"],
                },
            )
            return res["message"]
        return "Unsupported pending action."

    def _answer_knowledge(self, conversation_id: str, lower_query: str) -> str:
        for topic, answer in self.state["knowledge"].items():
            if topic in lower_query:
                self._emit_event(
                    conversation_id,
                    "knowledge.answered",
                    detail={"topic": topic},
                )
                return answer
        self._emit_event(
            conversation_id,
            "knowledge.unmatched",
            detail={"query": lower_query},
        )
        return "I don't have verified information on that topic."
