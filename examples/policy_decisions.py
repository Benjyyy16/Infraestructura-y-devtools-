"""Reproduce one ALLOW, DENY, REVIEW and REROUTE decision."""

from datetime import UTC, datetime
from uuid import UUID

from soviak.app.application.policy_engine import PolicyEngine
from soviak.app.domain.contracts import ActionRequest
from soviak.app.domain.policy import PolicyDocument

NOW = datetime(2026, 1, 1, tzinfo=UTC)
ENGINE = PolicyEngine()


def action(tool: str, index: int) -> ActionRequest:
    return ActionRequest(
        request_id=UUID(f"00000000-0000-0000-0000-{index:012d}"),
        agent_id="agent-demo",
        tool=tool,
        operation="read",
    )


def policy(policy_id: str, **changes: object) -> PolicyDocument:
    values = {
        "policy_id": policy_id,
        "version": 1,
        "organization_id": "org-demo",
        "allowed_tools": frozenset({"search"}),
        "allowed_operations": frozenset({"read"}),
    }
    values.update(changes)
    return PolicyDocument(**values)


def main() -> None:
    cases = {
        "allow": (action("search", 1), policy("pol-allow")),
        "deny": (action("search", 2), policy("pol-deny", denied_tools=frozenset({"search"}))),
        "review": (action("search", 3), policy("pol-review", requires_human_approval=True)),
        "reroute": (action("unknown", 4), policy("pol-reroute", alternatives=("search",))),
    }
    for name, (request, selected_policy) in cases.items():
        decision = ENGINE.evaluate(request, selected_policy, organization_id="org-demo", now=NOW)
        print(f"{name}: {decision.outcome} ({decision.reason_code})")


if __name__ == "__main__":
    main()

