from __future__ import annotations

from typing import Any, Protocol

from ..domain.connect import ConnectionDefinition, ConnectorKind
from .providers import FirecrawlProvider, ProviderPolicyError


class FirecrawlResearchConnector:
    kind = ConnectorKind.REST

    def __init__(self, provider: FirecrawlProvider) -> None:
        self.provider = provider

    def collect(self, connection: ConnectionDefinition, query: str) -> dict[str, Any]:
        if not connection.read_only or connection.kind != self.kind:
            raise ProviderPolicyError("Firecrawl connection must be read-only REST")
        return self.provider.execute(
            "search",
            {
                "query": query,
                "classification": connection.metadata.get("classification", "public"),
                "purpose": connection.metadata.get("purpose", "operational_risk"),
                "domains": connection.metadata.get("domains"),
                "limit": connection.metadata.get("limit", 5),
            },
        )


class MCPToolClient(Protocol):
    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]: ...


class WisprFlowConnector:
    """Read-only adapter for an already OAuth-authorized Wispr MCP host."""

    kind = ConnectorKind.MCP
    _allowed_tools = frozenset(
        {
            "search_meetings",
            "get_meeting",
            "search_calendar_events",
            "get_calendar_event",
            "search_scratchpad_notes",
            "get_scratchpad_note",
        }
    )

    def __init__(self, client: MCPToolClient) -> None:
        self.client = client

    def collect(self, connection: ConnectionDefinition, query: str) -> dict[str, Any]:
        tool = str(connection.metadata.get("tool", "search_meetings"))
        if (
            not connection.read_only
            or connection.kind != self.kind
            or tool not in self._allowed_tools
        ):
            raise ProviderPolicyError("Wispr operation is not approved for read-only context")
        if len(query) > 500:
            raise ProviderPolicyError("Wispr query exceeds configured limit")
        return {
            "provider": "wispr_flow",
            "tool": tool,
            "result": self.client.call_tool(tool, {"query": query, "limit": 10}),
            "trusted": False,
            "authorization": False,
        }
