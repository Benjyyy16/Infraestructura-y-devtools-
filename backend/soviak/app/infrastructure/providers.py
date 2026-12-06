from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class Provider(ABC):
    """Contrato provider-agnostic. No endpoint ni credencial vive aquí."""

    name: str

    @abstractmethod
    def execute(self, operation: str, arguments: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError


class MockProvider(Provider):
    name = "mock-local"

    def execute(self, operation: str, arguments: dict[str, Any]) -> dict[str, Any]:
        return {"provider": self.name, "operation": operation, "arguments": arguments, "mock": True}


class UnconfiguredProvider(Provider):
    def __init__(self, name: str) -> None:
        self.name = name

    def execute(self, operation: str, arguments: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError(f"provider {self.name} is not configured")


PROVIDERS: dict[str, Provider] = {"mock": MockProvider()}
