from soviak.app.infrastructure.providers import MockProvider


def test_mock_provider_is_explicit() -> None:
    result = MockProvider().execute("echo", {"value": "demo"})
    assert result["mock"] is True
    assert result["provider"] == "mock-local"
