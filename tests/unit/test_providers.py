import httpx
import pytest
from pydantic import SecretStr
from soviak.app.application.provider_router import DataClassification, ProviderRouter
from soviak.app.config import Settings
from soviak.app.domain.connect import ConnectionDefinition, ConnectorKind
from soviak.app.infrastructure.providers import (
    MockProvider,
    ProviderPolicyError,
    ProviderRateLimited,
    build_provider_registry,
)
from soviak.app.infrastructure.research_connectors import (
    FirecrawlResearchConnector,
    WisprFlowConnector,
)


def test_mock_provider_is_explicit() -> None:
    result = MockProvider().execute("echo", {"value": "demo"})
    assert result["mock"] is True
    assert result["provider"] == "mock-local"


def _settings(**updates: object) -> Settings:
    return Settings(
        provider_mode="cloud_allowed",
        mistral_enabled=True,
        mistral_api_key=SecretStr("test-only"),
        **updates,
    )


def test_mistral_uses_bearer_auth_and_normalizes_output() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer test-only"
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "risk evidence"}}]},
        )

    registry = build_provider_registry(
        _settings(), transports={"mistral": httpx.MockTransport(handler)}
    )
    result = registry["mistral"].execute("analyze", {"prompt": "Assess continuity"})
    assert result["content"] == "risk evidence"
    assert result["trusted"] is False


def test_provider_quota_fails_closed() -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
    )
    registry = build_provider_registry(
        _settings(provider_max_requests=1), transports={"mistral": transport}
    )
    registry["mistral"].execute("analyze", {"prompt": "first"})
    with pytest.raises(ProviderRateLimited):
        registry["mistral"].execute("analyze", {"prompt": "second"})


def test_velum_playground_reports_usage_without_authorizing() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions"
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"proposals": []}'}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 16},
            },
        )

    settings = Settings(
        provider_mode="cloud_allowed",
        velum_enabled=True,
        velum_api_key=SecretStr("test-only"),
    )
    provider = build_provider_registry(
        settings, transports={"velum": httpx.MockTransport(handler)}
    )["velum"]
    result = provider.propose_actions(prompt="synthetic scenario", tools=[])
    assert result["usage"]["total_tokens"] == 16
    assert result["authorization"] is False
    assert result["latency_ms"] >= 0


def test_firecrawl_rejects_domains_outside_allowlist() -> None:
    settings = Settings(
        provider_mode="cloud_allowed",
        firecrawl_enabled=True,
        firecrawl_api_key=SecretStr("test-only"),
        firecrawl_allowed_domains="cisa.gov",
    )
    registry = build_provider_registry(settings)
    with pytest.raises(ProviderPolicyError):
        registry["firecrawl"].execute("search", {"query": "risk", "domains": ["untrusted.example"]})


def test_firecrawl_returns_traceable_public_evidence() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert '"includeDomains":["cisa.gov"]' in request.read().decode()
        return httpx.Response(
            200,
            json={
                "id": "research-1",
                "creditsUsed": 1,
                "data": {
                    "web": [
                        {
                            "url": "https://www.cisa.gov/news",
                            "title": "CISA advisory",
                            "description": "Operational risk notice",
                        }
                    ]
                },
            },
        )

    settings = Settings(
        provider_mode="cloud_allowed",
        firecrawl_enabled=True,
        firecrawl_api_key=SecretStr("test-only"),
        firecrawl_allowed_domains="cisa.gov",
    )
    registry = build_provider_registry(
        settings, transports={"firecrawl": httpx.MockTransport(handler)}
    )
    connection = ConnectionDefinition(
        connection_id="firecrawl-risk",
        organization_id="org-a",
        kind=ConnectorKind.REST,
        target="https://api.firecrawl.dev/v2/search",
        metadata={"purpose": "cve_research", "domains": ["cisa.gov"]},
    )
    evidence = FirecrawlResearchConnector(registry["firecrawl"]).collect(
        connection, "CVE-2026 operational impact"
    )
    assert evidence["authorization"] is False
    assert evidence["results"][0]["evidence_hash"]
    assert evidence["results"][0]["url"] == "https://www.cisa.gov/news"


def test_wispr_connector_allows_only_read_context_tools() -> None:
    class Client:
        def call_tool(self, name: str, arguments: dict[str, object]) -> dict[str, object]:
            return {"meetings": [], "tool": name}

    connection = ConnectionDefinition(
        connection_id="wispr-context",
        organization_id="org-a",
        kind=ConnectorKind.MCP,
        target="https://api.wisprflow.ai/connect/mcp",
    )
    result = WisprFlowConnector(Client()).collect(connection, "continuity risks")
    assert result["authorization"] is False
    assert result["tool"] == "search_meetings"


def test_router_keeps_confidential_data_local() -> None:
    registry = build_provider_registry(_settings())
    router = ProviderRouter(registry, "cloud_allowed")
    with pytest.raises(ProviderPolicyError):
        router.select("risk_analysis", DataClassification.CONFIDENTIAL, "mistral")
