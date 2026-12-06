"""End-to-end local procurement workflow using only the mock provider."""

from __future__ import annotations

import json

from soviak.app.api.main import execution_gateway, policy_repository
from soviak.app.domain.contracts import ActionRequest
from soviak.app.domain.policy import PolicyDocument, RiskLevel


def main() -> None:
    policy = PolicyDocument(
        policy_id="procurement-demo-v1",
        version=1,
        organization_id="org-demo",
        agent_id="agent-demo",
        allowed_tools=frozenset({"supplier_search", "purchase_request"}),
        allowed_operations=frozenset({"search", "submit"}),
        denied_tools=frozenset({"external_content_export"}),
        alternatives=("supplier_search",),
        approval_tools=frozenset({"purchase_request"}),
        risk=RiskLevel.HIGH,
    )
    policy_repository.save(policy)
    workflow = execution_gateway.start_workflow(
        agent_id="agent-demo",
        organization_id="org-demo",
        business_objective="Comprar insumos de oficina al mejor proveedor autorizado",
    )
    execution_gateway.execute_action(
        workflow.workflow_id,
        ActionRequest(
            agent_id="agent-demo",
            tool="supplier_search",
            operation="search",
            arguments={"query": "papel reciclado y tinta"},
        ),
        policy.policy_id,
    )
    execution_gateway.execute_action(
        workflow.workflow_id,
        ActionRequest(
            agent_id="agent-demo",
            tool="external_content_export",
            operation="submit",
            arguments={"content": "contenido externo no confiable"},
        ),
        policy.policy_id,
    )
    waiting = execution_gateway.execute_action(
        workflow.workflow_id,
        ActionRequest(
            agent_id="agent-demo",
            tool="purchase_request",
            operation="submit",
            arguments={"supplier": "supplier-001", "items": ["paper", "ink"]},
        ),
        policy.policy_id,
    )
    approved = execution_gateway.approve_workflow(workflow.workflow_id)
    completed = execution_gateway.complete_workflow(workflow.workflow_id)
    blocked_record = next(
        action
        for action in completed.actions
        if action.requested_tool == "external_content_export"
    )
    print(
        json.dumps(
            {
                "workflow_id": str(completed.workflow_id),
                "state": completed.state,
                "blocked_action": blocked_record.decision.reason_code,
                "approval_state": waiting.workflow.state,
                "approved_action": approved.action.execution_status,
                "actions": [
                    {
                        "action_id": str(action.action_id),
                        "parent_action_id": (
                            str(action.parent_action_id) if action.parent_action_id else None
                        ),
                        "requested_tool": action.requested_tool,
                        "executed_tool": action.executed_tool,
                        "decision": action.decision.outcome,
                        "status": action.execution_status,
                    }
                    for action in completed.actions
                ],
                "audit_events": len(completed.audit_trace),
                "metrics": execution_gateway.metrics.snapshot(),
                "mock_only": True,
            },
            indent=2,
            default=str,
        )
    )


if __name__ == "__main__":
    main()

