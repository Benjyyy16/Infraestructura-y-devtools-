import httpx

from soviak.app.infrastructure.croma import CromaClient


def test_croma_company_lookup_uses_allowlisted_endpoint() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/co/rues/entity-by-nit/v1"
        assert request.headers["authorization"] == "Bearer test-key"
        return httpx.Response(200, json={"data": {"found": True}})

    client = CromaClient("test-key", transport=httpx.MockTransport(handler))
    result = client.company_by_nit("900843898")

    assert result["data"]["found"] is True
