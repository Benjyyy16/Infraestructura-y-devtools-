from __future__ import annotations

from threading import Lock

from ..domain.registry import AgentVersion


class AgentVersionConflict(ValueError):
    pass


class AgentVersionNotFound(KeyError):
    pass


class InMemoryAgentRegistry:
    """Local registry; production requires a transactional PostgreSQL adapter."""

    def __init__(self) -> None:
        self._items: dict[tuple[str, str, str], AgentVersion] = {}
        self._lock = Lock()

    def register(self, version: AgentVersion) -> AgentVersion:
        key = (version.organization_id, version.agent_id, version.agent_version)
        with self._lock:
            existing = self._items.get(key)
            if existing is not None and existing.configuration_hash != version.configuration_hash:
                raise AgentVersionConflict("agent version is immutable")
            self._items[key] = version
            return version

    def get(self, organization_id: str, agent_id: str, agent_version: str) -> AgentVersion:
        with self._lock:
            version = self._items.get((organization_id, agent_id, agent_version))
            if version is None:
                raise AgentVersionNotFound("agent version not found")
            return version

    def list(self, organization_id: str | None = None) -> tuple[AgentVersion, ...]:
        with self._lock:
            values = tuple(self._items.values())
            if organization_id is None:
                return values
            return tuple(item for item in values if item.organization_id == organization_id)

