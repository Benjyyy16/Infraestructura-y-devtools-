from soviak.app.application.execution_gateway import ExecutionGateway
from soviak.app.application.idempotency import InMemoryIdempotencyStore
from soviak.app.application.policy_engine import PolicyEngine
from soviak.app.application.policy_service import PolicyService
from soviak.app.application.runtime_metrics import RuntimeMetrics
from soviak.app.application.sandbox import SandboxConfig, SandboxProvider
from soviak.app.application.tools import ControlledToolExecutor, InMemoryToolRegistry
from soviak.app.domain.contracts import ActionRequest
from soviak.app.domain.policy import PolicyDocument
from soviak.app.domain.runtime import ExecutionStatus, ToolDefinition, WorkflowState
from soviak.app.infrastructure.audit import AuditRepository
from soviak.app.infrastructure.policy_store import InMemoryPolicyRepository
from soviak.app.infrastructure.providers import MockProvider
from soviak.app.infrastructure.workflow_store import InMemoryWorkflowStore


def test_provider_failure_recovers_only_through_authorized_alternative() -> None:
    policies = InMemoryPolicyRepository()
    policies.save(
        PolicyDocument(
            policy_id="runtime-recovery",
            version=1,
            organization_id="org-recovery",
            agent_id="agent-recovery",
            allowed_tools=frozenset({"primary", "backup"}),
            allowed_operations=frozenset({"search"}),
            alternatives=("backup",),
        )
    )
    tools = InMemoryToolRegistry()
    tools.register(
        ToolDefinition(
            name="primary",
            operations=frozenset({"search"}),
            objective_tag="lookup",
            alternatives=("backup",),
            alternative_operations={"backup": "search"},
            provider="outage",
        )
    )
    tools.register(
        ToolDefinition(
            name="backup",
            operations=frozenset({"search"}),
            objective_tag="lookup",
            provider="mock",
        )
    )
    metrics = RuntimeMetrics()
    gateway = ExecutionGateway(
        policy_service=PolicyService(
            policies,
            PolicyEngine(),
            decisions=InMemoryIdempotencyStore(),
        ),
        policy_repository=policies,
        tool_registry=tools,
        tool_executor=ControlledToolExecutor(
            {
                "outage": SandboxProvider(SandboxConfig(provider_outage=True)),
                "mock": MockProvider(),
            }
        ),
        workflows=InMemoryWorkflowStore(),
        audit=AuditRepository(),
        metrics=metrics,
    )
    workflow = gateway.start_workflow(
        agent_id="agent-recovery",
        organization_id="org-recovery",
        business_objective="lookup authorized data",
    )
    result = gateway.execute_action(
        workflow.workflow_id,
        ActionRequest(agent_id="agent-recovery", tool="primary", operation="search"),
        "runtime-recovery",
    )
    assert result.action.execution_status is ExecutionStatus.REROUTED
    assert result.workflow.actions[0].execution_status is ExecutionStatus.FAILED
    assert result.workflow.actions[1].parent_action_id == result.workflow.actions[0].action_id
    assert gateway.complete_workflow(workflow.workflow_id).state is WorkflowState.COMPLETED
    assert metrics.snapshot()["recoveries_successful"] == 1
