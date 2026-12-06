from __future__ import annotations

import hashlib
import json
from datetime import datetime
from decimal import Decimal

from ..domain.contracts import ActionRequest, DecisionOutcome
from ..domain.decision import DecisionExplanation, ReasonCode, RuleEvaluation
from ..domain.repositories import PolicyRepository
from .idempotency import IdempotencyStore, StoredDecision
from .policy_engine import PolicyEngine


class PolicyService:
    def __init__(
        self,
        repository: PolicyRepository,
        engine: PolicyEngine,
        decisions: IdempotencyStore,
    ) -> None:
        self.repository = repository
        self.engine = engine
        self.decisions = decisions

    def evaluate(
        self,
        request: ActionRequest,
        policy_id: str,
        organization_id: str,
        *,
        cumulative_spent: Decimal = Decimal("0"),
        agent_spent: Decimal = Decimal("0"),
        organization_spent: Decimal = Decimal("0"),
        calls_in_window: int = 0,
        trusted_cost: Decimal | None = None,
        approval_granted: bool = False,
        now: datetime | None = None,
        persist: bool = True,
    ) -> DecisionExplanation:
        policy = self.repository.get(policy_id)
        fingerprint = self._fingerprint(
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
        )
        stored = self.decisions.get(request.request_id)
        if stored is not None:
            if stored.fingerprint == fingerprint:
                return stored.decision
            return DecisionExplanation(
                action_id=request.request_id,
                agent_id=request.agent_id,
                outcome=DecisionOutcome.DENY,
                reason_code=ReasonCode.DUPLICATE_REQUEST,
                explanation="action id was reused with different request data",
                policy_id=policy.policy_id if policy else None,
                policy_version=policy.version if policy else None,
                rules_evaluated=(RuleEvaluation(rule="idempotency", passed=False),),
                evaluation_ms=0.0,
            )
        decision = self.engine.evaluate(
            request,
            policy,
            organization_id=organization_id,
            cumulative_spent=cumulative_spent,
            agent_spent=agent_spent,
            organization_spent=organization_spent,
            calls_in_window=calls_in_window,
            trusted_cost=trusted_cost,
            approval_granted=approval_granted,
            now=now,
        )
        if persist:
            self.decisions.save(request.request_id, StoredDecision(fingerprint, decision))
        return decision

    @staticmethod
    def _fingerprint(request, policy, organization_id, *values) -> str:
        normalized_values = [
            str(value)
            if isinstance(value, Decimal)
            else value.isoformat()
            if isinstance(value, datetime)
            else value
            for value in values
        ]
        payload = {
            "request": request.model_dump(mode="json"),
            "policy": policy.model_dump(mode="json") if policy else None,
            "organization_id": organization_id,
            "values": normalized_values,
        }
        serialized = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(serialized).hexdigest()

