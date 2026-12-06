import os

import pytest
from soviak.app.config import Settings
from soviak.app.infrastructure.providers import build_provider_registry


@pytest.mark.skipif(
    os.getenv("SOVIAK_LIVE_PROVIDER_TESTS", "false").lower() != "true",
    reason="live provider tests are opt-in and consume credits",
)
def test_firecrawl_live_public_research() -> None:
    provider = build_provider_registry(Settings()).get("firecrawl")
    assert provider is not None, "enable Firecrawl and configure a rotated key in .env"
    result = provider.execute(
        "search",
        {
            "query": "Known Exploited Vulnerabilities catalog",
            "domains": ["cisa.gov"],
            "classification": "public",
            "purpose": "cve_research",
            "limit": 1,
        },
    )
    assert result["results"]
    assert result["authorization"] is False
