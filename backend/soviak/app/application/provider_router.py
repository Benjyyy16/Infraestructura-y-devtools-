from __future__ import annotations

from enum import StrEnum

from ..infrastructure.providers import Provider, ProviderPolicyError


class DataClassification(StrEnum):
    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    RESTRICTED = "restricted"


class ProviderRouter:
    """Selects evidence providers; it never grants tool authorization."""

    def __init__(self, providers: dict[str, Provider], mode: str) -> None:
        self.providers = providers
        self.mode = mode

    def select(
        self,
        capability: str,
        classification: DataClassification,
        preferred: str | None = None,
    ) -> Provider:
        candidates = [preferred] if preferred else list(self.providers)
        for name in candidates:
            provider = self.providers.get(name or "")
            if provider is None or capability not in provider.capabilities:
                continue
            if classification in {DataClassification.CONFIDENTIAL, DataClassification.RESTRICTED}:
                if name != "local":
                    continue
            if self.mode in {"local_only", "deterministic_only"} and name not in {"local", "mock"}:
                continue
            return provider
        raise ProviderPolicyError("no provider satisfies capability and data policy")
