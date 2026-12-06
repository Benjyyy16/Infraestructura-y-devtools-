from __future__ import annotations

from abc import ABC, abstractmethod
from threading import Lock
from typing import Any, Protocol

from ..domain.contracts import ActionRequest
from ..domain.runtime import ExecutionContext, ToolDefinition
from ..infrastructure.providers import Provider


class ToolRegistry(Protocol):
    def register(self, definition: ToolDefinition) -> None: ...

    def get(self, name: str) -> ToolDefinition | None: ...

    def list(self) -> tuple[ToolDefinition, ...]: ...


class InMemoryToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolDefinition] = {}
        self._lock = Lock()

    def register(self, definition: ToolDefinition) -> None:
        with self._lock:
            self._tools[definition.name] = definition

    def get(self, name: str) -> ToolDefinition | None:
        with self._lock:
            return self._tools.get(name)

    def list(self) -> tuple[ToolDefinition, ...]:
        with self._lock:
            return tuple(self._tools.values())


class ToolExecutionError(RuntimeError):
    pass


class ActionInterceptor(ABC):
    """Boundary before policy evaluation and before any provider side effect."""

    @abstractmethod
    def intercept(self, context: ExecutionContext, request: ActionRequest) -> ActionRequest:
        raise NotImplementedError


class DefaultActionInterceptor(ActionInterceptor):
    def intercept(self, context: ExecutionContext, request: ActionRequest) -> ActionRequest:
        if request.agent_id != context.agent_id:
            raise ToolExecutionError("action agent does not match execution context")
        return request


class ControlledToolExecutor:
    """Executes only registered providers after the gateway has authorized."""

    def __init__(self, providers: dict[str, Provider]) -> None:
        self.providers = providers

    def execute(
        self,
        context: ExecutionContext,
        request: ActionRequest,
        definition: ToolDefinition,
    ) -> dict[str, Any]:
        if request.operation not in definition.operations:
            raise ToolExecutionError("operation is not registered for tool")
        for constraint in definition.argument_constraints:
            failure = constraint.evaluate(
                constraint.name in request.arguments,
                request.arguments.get(constraint.name),
            )
            if failure is not None:
                raise ToolExecutionError("tool arguments failed registered schema")
        provider = self.providers.get(definition.provider)
        if provider is None:
            raise ToolExecutionError("tool provider is not configured")
        try:
            return provider.execute(request.operation, request.arguments)
        except ToolExecutionError:
            raise
        except Exception as exc:
            raise ToolExecutionError("provider execution failed") from exc

