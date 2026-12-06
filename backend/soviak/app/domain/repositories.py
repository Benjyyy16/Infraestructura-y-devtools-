from __future__ import annotations

from typing import Protocol

from .policy import PolicyDocument


class PolicyRepository(Protocol):
    def save(self, policy: PolicyDocument) -> None: ...

    def get(self, policy_id: str) -> PolicyDocument | None: ...

    def list(self) -> tuple[PolicyDocument, ...]: ...

