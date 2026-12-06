from __future__ import annotations

from enum import StrEnum
from typing import Any, Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field


class ConnectorKind(StrEnum):
    GITHUB = "github"
    GITLAB = "gitlab"
    DOCKER = "docker"
    MCP = "mcp"
    SSH = "ssh"
    REST = "rest"
    POSTGRES = "postgres"


class ConnectionDefinition(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    connection_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.:-]+$")
    organization_id: str = Field(min_length=1, max_length=64)
    kind: ConnectorKind
    target: str = Field(min_length=1, max_length=300)
    read_only: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)


class Connector(Protocol):
    kind: ConnectorKind

    def collect(self, connection: ConnectionDefinition, query: str) -> dict[str, Any]: ...


class MockConnector:
    """Synthetic connector. It never opens sockets or uses credentials."""

    kind = ConnectorKind.REST

    def collect(self, connection: ConnectionDefinition, query: str) -> dict[str, Any]:
        return {
            "evidence_id": str(uuid4()),
            "connection_id": connection.connection_id,
            "kind": connection.kind,
            "query": query,
            "synthetic": True,
            "read_only": connection.read_only,
        }


class EvidenceBundle(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    evidence_id: UUID = Field(default_factory=uuid4)
    organization_id: str
    source: str
    items: tuple[dict[str, Any], ...] = ()
