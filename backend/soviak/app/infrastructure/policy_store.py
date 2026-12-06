from __future__ import annotations

from threading import Lock

from ..domain.policy import PolicyDocument


class PolicyAlreadyExists(ValueError):
    pass


class InMemoryPolicyRepository:
    def __init__(self) -> None:
        self._policies: dict[str, PolicyDocument] = {}
        self._lock = Lock()

    def save(self, policy: PolicyDocument) -> None:
        with self._lock:
            if policy.policy_id in self._policies:
                raise PolicyAlreadyExists(policy.policy_id)
            self._policies[policy.policy_id] = policy

    def get(self, policy_id: str) -> PolicyDocument | None:
        with self._lock:
            return self._policies.get(policy_id)

    def list(self) -> tuple[PolicyDocument, ...]:
        with self._lock:
            return tuple(self._policies.values())

