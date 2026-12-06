from typing import Any

import httpx


class CromaNotConfigured(RuntimeError):
    pass


class CromaRequestError(RuntimeError):
    pass


class CromaClient:
    """Small allowlisted client for Croma government-data endpoints."""

    def __init__(
        self,
        api_key: str | None,
        base_url: str = "https://api.croma.run",
        timeout_seconds: float = 15.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._timeout_seconds = timeout_seconds
        self._transport = transport

    @property
    def configured(self) -> bool:
        return bool(self._api_key)

    def company_by_nit(self, document_number: str) -> dict[str, Any]:
        if not self._api_key:
            raise CromaNotConfigured("Croma is not configured")
        try:
            with httpx.Client(
                timeout=self._timeout_seconds,
                transport=self._transport,
            ) as client:
                response = client.post(
                    f"{self._base_url}/co/rues/entity-by-nit/v1",
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Content-Type": "application/json",
                    },
                    json={"document_number": document_number},
                )
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise CromaRequestError("Croma lookup failed") from exc
        if not isinstance(payload, dict):
            raise CromaRequestError("Croma returned an invalid response")
        return payload
