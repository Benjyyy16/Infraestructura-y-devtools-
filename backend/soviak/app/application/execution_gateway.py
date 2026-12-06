from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from threading import Lock
from typing import Any
from uuid import UUID, uuid4

from ..domain.contracts import ActionRequest, AuditEvent, DecisionOutcome
from ..domain.decision import DecisionExplanation, ReasonCode, RuleEvaluation
from ..domain.policy import PolicyDocument, RiskLevel
from ..domain.runtime import (
    ActionExecutionResult,
    ExecutionContext,
    ExecutionStatus,
    ToolDefinition,
    WorkflowAction,
    WorkflowRecord,
    WorkflowState,
)
from ..infrastructure.audit import AuditRepository
from ..infrastructure.policy_store import InMemoryPolicyRepository
from ..infrastructure.workflow_store import InMemoryWorkflowStore
from .budget import BudgetLedger, InMemoryBudgetLedger
from .policy_service import PolicyService
from .runtime_metrics import RuntimeMetrics
from .tools import (
    ActionInterceptor,
    ControlledToolExecutor,
    DefaultActionInterceptor,
    ToolExecutionError,
    ToolRegistry,
)


class InvalidWorkflowTransition(RuntimeError):
    pass


class WorkflowExecutionError(RuntimeError):
    pass


@dataclass(frozen=True)
class PendingApproval:
    request: ActionRequest
    policy_id: str
    trusted_cost: Decimal | None
    parent_action_id: UUID | None


class ExecutionGateway:
    """Vertical runtime coordinator: intercept -> decide -> route -> execute -> audit."""

    _transitions = {
        WorkflowState.CREATED: {WorkflowState.RUNNING, WorkflowState.FAILED},
        WorkflowState.RUNNING: {
            WorkflowState.BLOCKED,
            WorkflowState.REROUTING,
            WorkflowState.WAITING_APPROVAL,
            WorkflowState.COMPLETED,
            WorkflowState.FAILED,
        },
        WorkflowState.BLOCKED: {WorkflowState.REROUTING, WorkflowState.FAILED},
        WorkflowState.REROUTING: {
            WorkflowState.RUNNING,
            WorkflowState.BLOCKED,
            WorkflowState.FAILED,
        },
        WorkflowState.WAITING_APPROVAL: {
            WorkflowState.RUNNING,
            WorkflowState.BLOCKED,
            WorkflowState.FAILED,
        },
        WorkflowState.COMPLETED: set(),
        WorkflowState.FAILED: set(),
    }

    def __init__(
        self,
        policy_service: PolicyService,
        policy_repository: InMemoryPolicyRepository,
        tool_registry: ToolRegistry,
        tool_executor: ControlledToolExecutor,
        workflows: InMemoryWorkflowStore,
        audit: AuditRepository,
        metrics: RuntimeMetrics,
        budget_ledger: BudgetLedger | None = None,
        interceptor: ActionInterceptor | None = None,
    ) -> None:
        self.policy_service = policy_service
        self.policy_repository = policy_repository
        self.tool_registry = tool_registry
        self.tool_executor = tool_executor
        self.workflows = workflows
        self.audit = audit
        self.metrics = metrics
        self.budget_ledger = budget_ledger or InMemoryBudgetLedger()
        self.interceptor = interceptor or DefaultActionInterceptor()
        self._pending: dict[UUID, PendingApproval] = {}
        self._action_results: dict[UUID, ActionExecutionResult] = {}
        self._lock = Lock()

    def start_workflow(
        self,
        *,
        agent_id: str,
        organization_id: str,
        business_objective: str,
    ) -> WorkflowRecord:
        workflow = WorkflowRecord(
            agent_id=agent_id,
            organization_id=organization_id,
            business_objective=business_objective,
        )
        self.workflows.create(workflow)
        self.metrics.workflow_started()
        event_id = self._audit(workflow, "workflow.created", None, None, {})
        workflow = workflow.model_copy(update={"audit_trace": (event_id,)})
        self.workflows.save(workflow)
        return workflow

    def execute_action(
        self,
        workflow_id: UUID,
        request: ActionRequest,
        policy_id: str,
        *,
        trusted_cost: Decimal | None = None,
        parent_action_id: UUID | None = None,
        approval_granted: bool = False,
    ) -> ActionExecutionResult:
        with self._lock:
            existing = self._action_results.get(request.request_id)
            if existing is not None:
                return existing
        workflow = self.workflows.get(workflow_id)
        if workflow.state in {WorkflowState.COMPLETED, WorkflowState.FAILED}:
            raise WorkflowExecutionError("workflow is terminal")
        if workflow.state is WorkflowState.WAITING_APPROVAL and not approval_granted:
            raise WorkflowExecutionError("workflow is waiting for human approval")
        if approval_granted:
            workflow = self._set_state(
                workflow,
                WorkflowState.RUNNING,
                pending_approval_action_id=None,
            )
        elif workflow.state is not WorkflowState.RUNNING:
            workflow = self._set_state(workflow, WorkflowState.RUNNING)
        context = ExecutionContext(
            workflow_id=workflow.workflow_id,
            agent_id=workflow.agent_id,
            organization_id=workflow.organization_id,
            business_objective=workflow.business_objective,
            parent_action_id=parent_action_id,
        )
        try:
            request = self.interceptor.intercept(context, request)
        except ToolExecutionError:
            decision = self._deny_decision(
                request,
                ReasonCode.INVALID_REQUEST,
                "action context validation failed",
            )
            return self._block(workflow, request, decision, parent_action_id)

        policy = self.policy_repository.get(policy_id)
        snapshot = self.budget_ledger.snapshot(workflow.agent_id, workflow.organization_id)
        decision = self.policy_service.evaluate(
            request,
            policy_id,
            workflow.organization_id,
            cumulative_spent=workflow.total_cost,
            agent_spent=snapshot.agent_spent,
            organization_spent=snapshot.organization_spent,
            trusted_cost=trusted_cost,
            persist=True,
            approval_granted=approval_granted,
        )
        self.metrics.action_evaluated(decision.outcome, decision.evaluation_ms)
        definition = self.tool_registry.get(request.tool)
        if decision.outcome is DecisionOutcome.REVIEW:
            workflow = self._set_state(
                workflow,
                WorkflowState.WAITING_APPROVAL,
                pending_approval_action_id=request.request_id,
            )
            self._pending[workflow.workflow_id] = PendingApproval(
                request=request,
                policy_id=policy_id,
                trusted_cost=trusted_cost,
                parent_action_id=parent_action_id,
            )
            action = self._action(
                request,
                decision,
                ExecutionStatus.WAITING_APPROVAL,
                definition,
                parent_action_id=parent_action_id,
            )
            updated = self._save_action(workflow, action, "workflow.waiting_approval")
            return ActionExecutionResult(workflow=updated, action=action)
        if decision.outcome is DecisionOutcome.ALLOW:
            if definition is None:
                decision = self._deny_decision(
                    decision,
                    ReasonCode.TOOL_NOT_REGISTERED,
                    "tool is not registered; denied (fail closed)",
                )
                return self._block(workflow, request, decision, parent_action_id)
            return self._execute_authorized(
                workflow,
                request,
                decision,
                definition,
                trusted_cost,
                parent_action_id,
            )

        candidates = decision.alternatives or (policy.alternatives if policy else ())
        if candidates:
            workflow = self._set_state(workflow, WorkflowState.REROUTING)
        blocked = self._action(
            request,
            decision,
            ExecutionStatus.BLOCKED,
            definition,
            parent_action_id=parent_action_id,
        )
        workflow = self._save_action(workflow, blocked, "action.blocked")
        for alternative in candidates:
            result = self._try_alternative(
                workflow,
                request,
                policy,
                policy_id,
                alternative,
                trusted_cost,
            )
            if result is not None:
                return result
        workflow = self._set_state(workflow, WorkflowState.BLOCKED)
        result = ActionExecutionResult(workflow=workflow, action=blocked)
        with self._lock:
            self._action_results[request.request_id] = result
        return result

    def approve_workflow(self, workflow_id: UUID) -> ActionExecutionResult:
        workflow = self.workflows.get(workflow_id)
        if workflow.state is not WorkflowState.WAITING_APPROVAL:
            raise WorkflowExecutionError("workflow is not waiting for approval")
        pending = self._pending.pop(workflow_id, None)
        if pending is None:
            raise WorkflowExecutionError("approval request is missing")
        approved_request = pending.request.model_copy(update={"request_id": uuid4()})
        return self.execute_action(
            workflow_id,
            approved_request,
            pending.policy_id,
            trusted_cost=pending.trusted_cost,
            parent_action_id=pending.request.request_id,
            approval_granted=True,
        )

    def complete_workflow(self, workflow_id: UUID) -> WorkflowRecord:
        workflow = self.workflows.get(workflow_id)
        if workflow.state is not WorkflowState.RUNNING:
            raise WorkflowExecutionError("only a running workflow can complete")
        workflow = self._set_state(workflow, WorkflowState.COMPLETED)
        self.metrics.workflow_completed()
        event_id = self._audit(workflow, "workflow.completed", None, None, {})
        workflow = workflow.model_copy(update={"audit_trace": workflow.audit_trace + (event_id,)})
        self.workflows.save(workflow)
        return workflow

    def get_workflow(self, workflow_id: UUID) -> WorkflowRecord:
        return self.workflows.get(workflow_id)

    def list_tools(self) -> tuple[ToolDefinition, ...]:
        return self.tool_registry.list()

    def _try_alternative(
        self,
        workflow: WorkflowRecord,
        original: ActionRequest,
        policy: PolicyDocument | None,
        policy_id: str,
        alternative: str,
        trusted_cost: Decimal | None,
        *,
        allow_recovery: bool = True,
    ) -> ActionExecutionResult | None:
        original_definition = self.tool_registry.get(original.tool)
        alternative_definition = self.tool_registry.get(alternative)
        if (
            policy is None
            or alternative not in policy.alternatives
            or original_definition is None
            or alternative not in original_definition.alternatives
            or alternative_definition is None
            or alternative_definition.objective_tag != original_definition.objective_tag
        ):
            self.metrics.alternative_rejected()
            return None
        alternative_operation = original_definition.alternative_operations.get(
            alternative,
            original.operation,
        )
        if alternative_operation not in alternative_definition.operations:
            self.metrics.alternative_rejected()
            return None
        alternative_request = original.model_copy(
            update={
                "request_id": uuid4(),
                "tool": alternative,
                "operation": alternative_operation,
            }
        )
        decision = self.policy_service.evaluate(
            alternative_request,
            policy_id,
            workflow.organization_id,
            cumulative_spent=workflow.total_cost,
            trusted_cost=trusted_cost,
            persist=True,
        )
        self.metrics.action_evaluated(decision.outcome, decision.evaluation_ms)
        if decision.outcome is not DecisionOutcome.ALLOW:
            self.metrics.alternative_rejected()
            return None
        result = self._execute_authorized(
            workflow,
            alternative_request,
            decision,
            alternative_definition,
            trusted_cost,
            original.request_id,
            status=ExecutionStatus.REROUTED,
            allow_recovery=allow_recovery,
        )
        if result.action.execution_status is ExecutionStatus.REROUTED:
            self.metrics.recovery_successful()
        return result

    def _execute_authorized(
        self,
        workflow: WorkflowRecord,
        request: ActionRequest,
        decision: DecisionExplanation,
        definition: ToolDefinition,
        trusted_cost: Decimal | None,
        parent_action_id: UUID | None,
        *,
        status: ExecutionStatus = ExecutionStatus.EXECUTED,
        allow_recovery: bool = True,
    ) -> ActionExecutionResult:
        if workflow.state is WorkflowState.REROUTING:
            workflow = self._set_state(workflow, WorkflowState.RUNNING)
        amount = trusted_cost or Decimal("0")
        policy = self.policy_repository.get(decision.policy_id or "")
        reservation = self.budget_ledger.reserve(
            request.request_id,
            workflow.agent_id,
            workflow.organization_id,
            amount,
            agent_limit=policy.max_cost_per_agent if policy else None,
            organization_limit=policy.max_cost_per_organization if policy else None,
        )
        if not reservation.accepted:
            decision = self._deny_decision(
                decision,
                ReasonCode.BUDGET_RESERVATION_FAILED,
                "budget reservation failed; denied before execution",
            )
            return self._block(workflow, request, decision, parent_action_id)
        context = ExecutionContext(
            workflow_id=workflow.workflow_id,
            agent_id=workflow.agent_id,
            organization_id=workflow.organization_id,
            business_objective=workflow.business_objective,
            parent_action_id=parent_action_id,
            risk=definition.risk,
        )
        started = datetime.now(UTC)
        try:
            output = self.tool_executor.execute(context, request, definition)
        except ToolExecutionError:
            action = self._action(
                request,
                self._deny_decision(decision, ReasonCode.INTERNAL_ERROR, "tool execution failed"),
                ExecutionStatus.FAILED,
                definition,
                parent_action_id=parent_action_id,
                latency_ms=(datetime.now(UTC) - started).total_seconds() * 1000,
            )
            updated = self._save_action(workflow, action, "action.failed")
            if allow_recovery and definition.alternatives:
                rerouting = self._set_state(updated, WorkflowState.REROUTING)
                policy = self.policy_repository.get(decision.policy_id or "")
                for alternative in definition.alternatives:
                    recovered = self._try_alternative(
                        rerouting,
                        request,
                        policy,
                        decision.policy_id or "",
                        alternative,
                        trusted_cost,
                        allow_recovery=False,
                    )
                    if recovered is not None:
                        return recovered
            failed = self._set_state(updated, WorkflowState.FAILED)
            result = ActionExecutionResult(workflow=failed, action=action)
            with self._lock:
                self._action_results[request.request_id] = result
            return result
        action = self._action(
            request,
            decision,
            status,
            definition,
            parent_action_id=parent_action_id,
            latency_ms=(datetime.now(UTC) - started).total_seconds() * 1000,
            execution_cost=amount,
            output=output,
        )
        workflow = self._save_action(workflow, action, "action.executed")
        self.metrics.cost_recorded(amount)
        result = ActionExecutionResult(workflow=workflow, action=action)
        with self._lock:
            self._action_results[request.request_id] = result
        return result

    def _block(
        self,
        workflow: WorkflowRecord,
        request: ActionRequest,
        decision: DecisionExplanation,
        parent_action_id: UUID | None,
    ) -> ActionExecutionResult:
        workflow = self._set_state(workflow, WorkflowState.BLOCKED)
        action = self._action(
            request,
            decision,
            ExecutionStatus.BLOCKED,
            self.tool_registry.get(request.tool),
            parent_action_id=parent_action_id,
        )
        workflow = self._save_action(workflow, action, "action.blocked")
        result = ActionExecutionResult(workflow=workflow, action=action)
        with self._lock:
            self._action_results[request.request_id] = result
        return result

    @staticmethod
    def _action(
        request: ActionRequest,
        decision: DecisionExplanation,
        status: ExecutionStatus,
        definition: ToolDefinition | None,
        *,
        parent_action_id: UUID | None,
        latency_ms: float = 0.0,
        execution_cost: Decimal = Decimal("0"),
        output: dict[str, Any] | None = None,
    ) -> WorkflowAction:
        return WorkflowAction(
            action_id=request.request_id,
            parent_action_id=parent_action_id,
            requested_tool=request.tool,
            executed_tool=request.tool if output is not None else None,
            operation=request.operation,
            arguments=request.arguments,
            decision=decision,
            execution_status=status,
            alternative_actions=decision.alternatives,
            risk=definition.risk if definition else RiskLevel.MEDIUM,
            execution_cost=execution_cost,
            latency_ms=latency_ms,
            output=output,
        )

    def _save_action(
        self,
        workflow: WorkflowRecord,
        action: WorkflowAction,
        event_type: str,
    ) -> WorkflowRecord:
        event_id = self._audit(
            workflow,
            event_type,
            action.action_id,
            action.decision.outcome,
            {
                "workflow_id": str(workflow.workflow_id),
                "requested_tool": action.requested_tool,
                "executed_tool": action.executed_tool,
                "execution_status": action.execution_status,
                "parent_action_id": (
                    str(action.parent_action_id) if action.parent_action_id else None
                ),
                "latency_ms": action.latency_ms,
                "execution_cost": str(action.execution_cost),
            },
        )
        updated = workflow.model_copy(
            update={
                "actions": workflow.actions + (action,),
                "audit_trace": workflow.audit_trace + (event_id,),
                "total_cost": workflow.total_cost + action.execution_cost,
                "total_latency_ms": workflow.total_latency_ms + action.latency_ms,
                "updated_at": datetime.now(UTC),
            }
        )
        self.workflows.save(updated)
        return updated

    def _set_state(
        self,
        workflow: WorkflowRecord,
        state: WorkflowState,
        **updates: Any,
    ) -> WorkflowRecord:
        if state is not workflow.state and state not in self._transitions[workflow.state]:
            raise InvalidWorkflowTransition(f"{workflow.state} -> {state}")
        updated = workflow.model_copy(
            update={"state": state, "updated_at": datetime.now(UTC), **updates}
        )
        self.workflows.save(updated)
        return updated

    def _audit(
        self,
        workflow: WorkflowRecord,
        event_type: str,
        action_id: UUID | None,
        outcome: DecisionOutcome | None,
        payload: dict[str, Any],
    ) -> UUID:
        event = AuditEvent(
            event_type=event_type,
            request_id=action_id,
            agent_id=workflow.agent_id,
            outcome=outcome,
            payload=payload,
        )
        self.audit.append(event)
        return event.event_id

    @staticmethod
    def _deny_decision(
        decision: DecisionExplanation,
        reason_code: ReasonCode,
        explanation: str,
    ) -> DecisionExplanation:
        return decision.model_copy(
            update={
                "outcome": DecisionOutcome.DENY,
                "reason_code": reason_code,
                "explanation": explanation,
                "rules_evaluated": decision.rules_evaluated
                + (RuleEvaluation(rule="gateway_boundary", passed=False),),
            }
        )

