from __future__ import annotations

import httpx


class TwilioError(RuntimeError):
    """Safe Twilio error. Never contains response bodies or credentials."""


class TwilioNotConfigured(TwilioError):
    pass


class TwilioWhatsApp:
    """Minimal Twilio WhatsApp client: fetch inbound media and send messages."""

    def __init__(
        self,
        *,
        account_sid: str | None,
        auth_token: str | None,
        whatsapp_from: str | None,
        timeout_seconds: float,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._sid = account_sid
        self._token = auth_token
        self._from = whatsapp_from
        self._client = httpx.Client(timeout=timeout_seconds, transport=transport)

    @property
    def configured(self) -> bool:
        return bool(self._sid and self._token and self._from)

    def _auth(self) -> tuple[str, str]:
        if not self._sid or not self._token:
            raise TwilioNotConfigured("Twilio is not configured")
        return (self._sid, self._token)

    def fetch_media(self, media_url: str) -> tuple[bytes, str]:
        """Download inbound media (Twilio media URLs require Basic auth)."""
        try:
            response = self._client.get(media_url, auth=self._auth(), follow_redirects=True)
        except httpx.HTTPError as exc:
            raise TwilioError("media download failed") from exc
        if response.status_code >= 400:
            raise TwilioError(f"media download returned HTTP {response.status_code}")
        content_type = response.headers.get("content-type", "application/octet-stream")
        return response.content, content_type

    def send_message(
        self,
        *,
        to: str,
        body: str,
        media_url: str | None = None,
    ) -> None:
        if not self.configured:
            raise TwilioNotConfigured("Twilio is not configured")
        payload = {"From": self._from, "To": to, "Body": body[:1500]}
        if media_url:
            payload["MediaUrl"] = media_url
        try:
            response = self._client.post(
                f"https://api.twilio.com/2010-04-01/Accounts/{self._sid}/Messages.json",
                auth=self._auth(),
                data=payload,
            )
        except httpx.HTTPError as exc:
            raise TwilioError("message send failed") from exc
        if response.status_code >= 400:
            raise TwilioError(f"message send returned HTTP {response.status_code}")
