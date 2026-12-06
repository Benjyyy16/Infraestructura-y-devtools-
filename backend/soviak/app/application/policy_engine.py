"""Deterministic, LLM-independent Policy Engine.

Given an :class:`ActionRequest` and a :class:`PolicyDocument`, produce a
:class:`DecisionExplanation`. The evaluation is pure and deterministic: identical
inputs always yield the same outcome and reason code (only ``evaluation_ms`` and
``decision_id`` vary).

Precedence (spec):
    1. Fail closed on any internal error -> DENY.
    2. Missing / invalid policy -> DENY.
    3. Organization / agent scope mismatch -> DENY.
    4. Inactive policy (validity window) -> DENY.
    5. Explicit prohibition (denied tool/operation) prevails over any permit -> DENY.
    6. Not in allow-list -> REROUTE when an authorized alternative exists,
       otherwise DENY. REROUTE never bypasses a prohibition and is NOT an
       execution authorization.
    7. Argument constraint rejected -> DENY.
    8. Cost over per-action or cumulative budget -> DENY.
    9. Human approval required -> REVIEW (never auto-executes).
    10. Otherwise -> ALLOW.
"""

from __future__ import annotations

import json
import time
from datetime import datetime
from decimal import Decimal
from uuid import uuid4

from ..domain.contracts import ActionRequest, DecisionOutcome
from ..domain.decision import (
    DecisionExplanation,
    ReasonCode,
    RuleEvaluation,
)
from ..domain.policy import PolicyDocument


class PolicyEngine:
    """Stateless deterministic evaluator."""

    def evaluate(
        self,
        request: ActionRequest,
        policy: PolicyDocument | None,
        *,
        organization_id: str,
        cumulative_spent: Decimal = Decimal("0"),
        agent_spent: Decimal = Decimal("0"),
        organization_spent: Decimal = Decimal("0"),
        calls_in_window: int = 0,
        trusted_cost: Decimal | None = None,
        approval_granted: bool = False,
        now: datetime | None = None,
    ) -> DecisionExplanation:
        start = time.perf_counter()
        rules: list[RuleEvaluation] = []
        action_id = getattr(request, "request_id", uuid4())
        agent_id = getattr(request, "agent_id", "unknown")
        try:
            self._validate_input(
                request,
                organization_id,
                cumulative_spent,
                agent_spent,
                organization_spent,
                calls_in_window,
                trusted_cost,
                approval_granted,
                now,
            )
            outcome, code, message, alternatives = self._decide(
                request,
                policy,
                organization_id,
                cumulative_spent,
                agent_spent,
                organization_spent,
                calls_in_window,
                trusted_cost,
                approval_granted,
                now,
                rules,
            )
        except ValueError as exc:
            outcome = DecisionOutcome.DENY
            code = ReasonCode.INVALID_REQUEST
            message = str(exc)
            alternatives = ()
            rules.append(RuleEvaluation(rule="request_validation", passed=False, detail=message))
        except Exception:  # fail closed: never leak internals
            outcome = DecisionOutcome.DENY
            code = ReasonCode.INTERNAL_ERROR
            message = "internal evaluation error; denied (fail closed)"
            alternatives = ()
            rules.append(RuleEvaluation(rule="fail_closed", passed=False, detail=message))

        return DecisionExplanation(
            action_id=action_id,
            agent_id=agent_id,
            outcome=outcome,
            reason_code=code,
            explanation=message,
            policy_id=getattr(policy, "policy_id", None),
            policy_version=getattr(policy, "version", None),
            rules_evaluated=tuple(rules),
            alternatives=tuple(alternatives),
            evaluation_ms=(time.perf_counter() - start) * 1000.0,
        )

    def evaluate_alternative(
        self,
        request: ActionRequest,
        policy: PolicyDocument,
        alternative: str,
        **kwargs: object,
    ) -> DecisionExplanation:
        """Re-evaluate an explicitly listed alternative as a new policy pass."""
        if alternative not in policy.alternatives:
            return self._static_deny(
                request,
                ReasonCode.ALTERNATIVE_NOT_AUTHORIZED,
                "alternative is not explicitly authorized by policy",
                policy,
            )
        routed_policy = policy.model_copy(update={"alternatives": ()})
        routed_request = request.model_copy(update={"tool": alternative})
        return self.evaluate(routed_request, routed_policy, **kwargs)

    # -- internal -----------------------------------------------------------

    def _decide(
        self,
        request: ActionRequest,
        policy: PolicyDocument | None,
        organization_id: str,
        cumulative_spent: Decimal,
        agent_spent: Decimal,
        organization_spent: Decimal,
        calls_in_window: int,
        trusted_cost: Decimal | None,
        approval_granted: bool,
        now: datetime | None,
        rules: list[RuleEvaluation],
    ) -> tuple[DecisionOutcome, ReasonCode, str, tuple[str, ...]]:
        now = now or PolicyDocument.now()

        if policy is None:
            rules.append(RuleEvaluation(rule="policy_present", passed=False))
            return (
                DecisionOutcome.DENY,
                ReasonCode.POLICY_MISSING,
                "no policy resolved for request; denied (fail closed)",
                (),
            )
        if not isinstance(policy, PolicyDocument):
            rules.append(RuleEvaluation(rule="policy_valid", passed=False))
            return (
                DecisionOutcome.DENY,
                ReasonCode.POLICY_INVALID,
                "policy is invalid; denied (fail closed)",
                (),
            )
        rules.append(RuleEvaluation(rule="policy_present", passed=True))

        if policy.organization_id != organization_id:
            rules.append(RuleEvaluation(rule="organization_scope", passed=False))
            return (
                DecisionOutcome.DENY,
                ReasonCode.ORG_MISMATCH,
                "policy organization does not match request organization",
                (),
            )
        rules.append(RuleEvaluation(rule="organization_scope", passed=True))

        if policy.agent_id is not None and policy.agent_id != request.agent_id:
            rules.append(RuleEvaluation(rule="agent_scope", passed=False))
            return (
                DecisionOutcome.DENY,
                ReasonCode.AGENT_MISMATCH,
                "policy is scoped to a different agent",
                (),
            )
        rules.append(RuleEvaluation(rule="agent_scope", passed=True))

        if not policy.is_active(now):
            rules.append(RuleEvaluation(rule="validity_window", passed=False))
            return (
                DecisionOutcome.DENY,
                ReasonCode.POLICY_INACTIVE,
                "policy is outside its validity window",
                (),
            )
        rules.append(RuleEvaluation(rule="validity_window", passed=True))

        # Explicit prohibitions prevail over any permit.
        if request.tool in policy.denied_tools:
            rules.append(RuleEvaluation(rule="tool_not_denied", passed=False))
            return (
                DecisionOutcome.DENY,
                ReasonCode.TOOL_DENIED,
                f"tool '{request.tool}' is explicitly denied",
                (),
            )
        if request.operation in policy.denied_operations:
            rules.append(RuleEvaluation(rule="operation_not_denied", passed=False))
            return (
                DecisionOutcome.DENY,
                ReasonCode.OPERATION_DENIED,
                f"operation '{request.operation}' is explicitly denied",
                (),
            )
        rules.append(RuleEvaluation(rule="not_explicitly_denied", passed=True))

        # Allow-list. Empty allow-list means "nothing allowed" (fail closed).
        if request.tool not in policy.allowed_tools:
            return self._not_allowed(
                policy, rules, ReasonCode.TOOL_NOT_ALLOWED,
                f"tool '{request.tool}' is not in the allow-list",
            )
        if request.operation not in policy.allowed_operations:
            return self._not_allowed(
                policy, rules, ReasonCode.OPERATION_NOT_ALLOWED,
                f"operation '{request.operation}' is not in the allow-list",
            )
        rules.append(RuleEvaluation(rule="allow_list", passed=True))

        # Argument constraints (declarative, no code execution).
        for constraint in policy.argument_constraints:
            present = constraint.name in request.arguments
            failure = constraint.evaluate(present, request.arguments.get(constraint.name))
            if failure is not None:
                rules.append(
                    RuleEvaluation(rule=f"arg:{constraint.name}", passed=False, detail=failure)
                )
                return (
                    DecisionOutcome.DENY,
                    ReasonCode.ARGUMENT_REJECTED,
                    failure,
                    (),
                )
        rules.append(RuleEvaluation(rule="argument_constraints", passed=True))

        # Budget. A budgeted action requires a trusted cost source; the agent's
        # estimate alone is never sufficient for a critical decision.
        budgeted = (
            policy.max_cost_per_action > 0
            or policy.max_cost_per_agent is not None
            or policy.max_cost_per_organization is not None
            or policy.cumulative_budget is not None
        )
        if budgeted and trusted_cost is None:
            rules.append(RuleEvaluation(rule="trusted_cost", passed=False))
            return (
                DecisionOutcome.DENY,
                ReasonCode.COST_UNVERIFIED,
                "budgeted action has no trusted cost; denied (fail closed)",
                (),
            )
        cost = trusted_cost if trusted_cost is not None else request.estimated_cost
        if policy.max_cost_per_action > 0 and cost > policy.max_cost_per_action:
            rules.append(RuleEvaluation(rule="per_action_cost", passed=False))
            return (
                DecisionOutcome.DENY,
                ReasonCode.COST_EXCEEDS_ACTION_LIMIT,
                "estimated cost exceeds per-action limit",
                (),
            )
        if (
            policy.cumulative_budget is not None
            and cumulative_spent + cost > policy.cumulative_budget
        ):
            rules.append(RuleEvaluation(rule="cumulative_budget", passed=False))
            return (
                DecisionOutcome.DENY,
                ReasonCode.BUDGET_EXHAUSTED,
                "cumulative budget would be exceeded",
                (),
            )
        if (
            policy.max_cost_per_agent is not None
            and agent_spent + cost > policy.max_cost_per_agent
        ):
            rules.append(RuleEvaluation(rule="agent_budget", passed=False))
            return (
                DecisionOutcome.DENY,
                ReasonCode.AGENT_BUDGET_EXHAUSTED,
                "agent budget would be exceeded",
                (),
            )
        if (
            policy.max_cost_per_organization is not None
            and organization_spent + cost > policy.max_cost_per_organization
        ):
            rules.append(RuleEvaluation(rule="organization_budget", passed=False))
            return (
                DecisionOutcome.DENY,
                ReasonCode.ORGANIZATION_BUDGET_EXHAUSTED,
                "organization budget would be exceeded",
                (),
            )
        if policy.rate_limit is not None and calls_in_window >= policy.rate_limit.max_calls:
            rules.append(RuleEvaluation(rule="rate_limit", passed=False))
            return (
                DecisionOutcome.DENY,
                ReasonCode.RATE_LIMIT_EXCEEDED,
                "policy rate limit would be exceeded",
                (),
            )
        rules.append(RuleEvaluation(rule="budget", passed=True))

        # Human approval short-circuits to REVIEW (never auto-executes).
        if (
            policy.requires_human_approval
            or request.tool in policy.approval_tools
            or request.operation in policy.approval_operations
        ) and not approval_granted:
            rules.append(RuleEvaluation(rule="human_approval", passed=False))
            return (
                DecisionOutcome.REVIEW,
                ReasonCode.HUMAN_APPROVAL_REQUIRED,
                "action requires human approval before execution",
                (),
            )
        rules.append(
            RuleEvaluation(
                rule="human_approval",
                passed=True,
                detail="approval recorded" if approval_granted else "not required",
            )
        )

        return (
            DecisionOutcome.ALLOW,
            ReasonCode.EXPLICIT_ALLOW,
            "action authorized by policy",
            (),
        )

    @staticmethod
    def _not_allowed(
        policy: PolicyDocument,
        rules: list[RuleEvaluation],
        deny_code: ReasonCode,
        message: str,
    ) -> tuple[DecisionOutcome, ReasonCode, str, tuple[str, ...]]:
        rules.append(RuleEvaluation(rule="allow_list", passed=False, detail=message))
        if policy.alternatives:
            authorized = tuple(
                alternative
                for alternative in policy.alternatives
                if alternative in policy.allowed_tools and alternative not in policy.denied_tools
            )
            if not authorized:
                rules.append(RuleEvaluation(rule="alternative_authorization", passed=False))
                return (
                    DecisionOutcome.DENY,
                    ReasonCode.ALTERNATIVE_NOT_AUTHORIZED,
                    "no policy-authorized alternative is available",
                    (),
                )
            # REROUTE is not an execution authorization; the alternative must be
            # evaluated again before being authorized.
            return (
                DecisionOutcome.REROUTE,
                ReasonCode.ALTERNATIVE_AVAILABLE,
                f"{message}; an authorized alternative must be evaluated",
                authorized,
            )
        return (DecisionOutcome.DENY, deny_code, message, ())

    @staticmethod
    def _validate_input(
        request: ActionRequest,
        organization_id: str,
        cumulative_spent: Decimal,
        agent_spent: Decimal,
        organization_spent: Decimal,
        calls_in_window: int,
        trusted_cost: Decimal | None,
        approval_granted: bool,
        now: datetime | None,
    ) -> None:
        if not isinstance(request, ActionRequest):
            raise ValueError("request is invalid")
        if not organization_id or len(organization_id) > 64:
            raise ValueError("organization scope is invalid")
        if len(request.arguments) > 100 or any(
            not isinstance(key, str) or not 0 < len(key) <= 120 for key in request.arguments
        ):
            raise ValueError("request arguments are invalid")
        try:
            serialized_arguments = json.dumps(request.arguments, allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("request arguments are not JSON-compatible") from exc
        if len(serialized_arguments.encode()) > 100_000:
            raise ValueError("request arguments are too large")
        for amount in (request.estimated_cost, cumulative_spent, agent_spent, organization_spent):
            if not isinstance(amount, Decimal) or not amount.is_finite() or amount < 0:
                raise ValueError("monetary value is invalid")
        if trusted_cost is not None and (
            not isinstance(trusted_cost, Decimal)
            or not trusted_cost.is_finite()
            or trusted_cost < 0
        ):
            raise ValueError("trusted cost is invalid")
        if not isinstance(approval_granted, bool):
            raise ValueError("approval state is invalid")
        if (
            not isinstance(calls_in_window, int)
            or isinstance(calls_in_window, bool)
            or calls_in_window < 0
        ):
            raise ValueError("rate-limit counter is invalid")
        if now is not None and (now.tzinfo is None or now.utcoffset() is None):
            raise ValueError("evaluation time must be timezone-aware")

    @staticmethod
    def _static_deny(
        request: ActionRequest,
        reason_code: ReasonCode,
        explanation: str,
        policy: PolicyDocument | None,
    ) -> DecisionExplanation:
        return DecisionExplanation(
            action_id=request.request_id,
            agent_id=request.agent_id,
            outcome=DecisionOutcome.DENY,
            reason_code=reason_code,
            explanation=explanation,
            policy_id=getattr(policy, "policy_id", None),
            policy_version=getattr(policy, "version", None),
            rules_evaluated=(RuleEvaluation(rule="alternative_authorization", passed=False),),
            evaluation_ms=0.0,
        )
