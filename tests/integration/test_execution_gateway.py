from __future__ import annotations

from soviak.app.application.execution_gateway import ExecutionGateway
from soviak.app.application.idempotency import InMemoryIdempotencyStore
from soviak.app.application.policy_engine import PolicyEngine
from soviak.app.application.policy_service import PolicyService
from soviak.app.application.runtime_metrics import RuntimeMetrics
from soviak.app.application.tools import ControlledToolExecutor, InMemoryToolRegistry
from soviak.app.domain.contracts import ActionRequest, DecisionOutcome
from soviak.app.domain.policy import PolicyDocument, RiskLevel
from soviak.app.domain.runtime import ExecutionStatus, ToolDefinition, WorkflowState
from soviak.app.infrastructure.audit import AuditRepository
from soviak.app.infrastructure.policy_store import InMemoryPolicyRepository
from soviak.app.infrastructure.providers import MockProvider
from soviak.app.infrastructure.workflow_store import InMemoryWorkflowStore


def _runtime() -> tuple[ExecutionGateway, PolicyDocument, RuntimeMetrics]:
    policies = InMemoryPolicyRepository()
    policy = PolicyDocument(
        policy_id="procurement-test",
        version=1,
        organization_id="org-test",
        agent_id="agent-test",
        allowed_tools=frozenset({"supplier_search", "purchase_request"}),
        allowed_operations=frozenset({"search", "submit"}),
        denied_tools=frozenset({"external_content_export"}),
        alternatives=("supplier_search",),
        approval_tools=frozenset({"purchase_request"}),
    )
    policies.save(policy)
    tools = InMemoryToolRegistry()
    tools.register(
        ToolDefinition(
            name="supplier_search",
            operations=frozenset({"search"}),
            objective_tag="procurement",
            risk=RiskLevel.LOW,
        )
    )
    tools.register(
        ToolDefinition(
            name="external_content_export",
            operations=frozenset({"submit"}),
            objective_tag="procurement",
            risk=RiskLevel.HIGH,
            alternatives=("supplier_search",),
            alternative_operations={"supplier_search": "search"},
        )
    )
    tools.register(
        ToolDefinition(
            name="purchase_request",
            operations=frozenset({"submit"}),
            objective_tag="procurement",
            risk=RiskLevel.HIGH,
        )
    )
    metrics = RuntimeMetrics()
    gateway = ExecutionGateway(
        policy_service=PolicyService(policies, PolicyEngine(), InMemoryIdempotencyStore()),
        policy_repository=policies,
        tool_registry=tools,
        tool_executor=ControlledToolExecutor({"mock": MockProvider()}),
        workflows=InMemoryWorkflowStore(),
        audit=AuditRepository(),
        metrics=metrics,
    )
    return gateway, policy, metrics


def test_procurement_workflow_continues_after_block_and_approval() -> None:
    gateway, policy, metrics = _runtime()
    workflow = gateway.start_workflow(
        agent_id="agent-test",
        organization_id="org-test",
        business_objective="complete procurement",
    )
    gateway.execute_action(
        workflow.workflow_id,
        ActionRequest(agent_id="agent-test", tool="supplier_search", operation="search"),
        policy.policy_id,
    )
    gateway.execute_action(
        workflow.workflow_id,
        ActionRequest(
            agent_id="agent-test",
            tool="external_content_export",
            operation="submit",
            arguments={"content": "untrusted"},
        ),
        policy.policy_id,
    )
    waiting = gateway.execute_action(
        workflow.workflow_id,
        ActionRequest(agent_id="agent-test", tool="purchase_request", operation="submit"),
        policy.policy_id,
    )
    assert waiting.workflow.state is WorkflowState.WAITING_APPROVAL
    approved = gateway.approve_workflow(workflow.workflow_id)
    completed = gateway.complete_workflow(workflow.workflow_id)
    assert approved.action.execution_status is ExecutionStatus.EXECUTED
    assert completed.state is WorkflowState.COMPLETED
    assert any(action.decision.outcome is DecisionOutcome.DENY for action in completed.actions)
    assert any(action.execution_status is ExecutionStatus.REROUTED for action in completed.actions)
    assert any(
        action.execution_status is ExecutionStatus.WAITING_APPROVAL
        for action in completed.actions
    )
    assert len(completed.audit_trace) >= len(completed.actions)
    snapshot = metrics.snapshot()
    assert snapshot["workflows_completed"] == 1
    assert snapshot["actions_blocked"] == 1
    assert snapshot["recoveries_successful"] == 1
    assert snapshot["operational_continuity_rate"] == 1.0


def test_prohibited_action_without_safe_alternative_stays_blocked() -> None:
    gateway, policy, _ = _runtime()
    blocked_policy = policy.model_copy(
        update={"policy_id": "procurement-blocked", "alternatives": ()}
    )
    gateway.policy_repository.save(blocked_policy)
    workflow = gateway.start_workflow(
        agent_id="agent-test",
        organization_id="org-test",
        business_objective="blocked procurement",
    )
    result = gateway.execute_action(
        workflow.workflow_id,
        ActionRequest(
            agent_id="agent-test",
            tool="external_content_export",
            operation="submit",
        ),
        blocked_policy.policy_id,
    )
    assert result.workflow.state is WorkflowState.BLOCKED
    assert result.action.executed_tool is None

