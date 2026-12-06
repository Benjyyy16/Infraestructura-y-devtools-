from __future__ import annotations

import httpx


class TranscriptionError(RuntimeError):
    """Safe STT error. Never contains response bodies or credentials."""


class TranscriptionNotConfigured(TranscriptionError):
    pass


class WhisperClient:
    """OpenAI-compatible speech-to-text (Whisper)."""

    def __init__(
        self,
        *,
        api_key: str | None,
        base_url: str,
        model: str,
        timeout_seconds: float,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._client = httpx.Client(timeout=timeout_seconds, transport=transport)

    @property
    def configured(self) -> bool:
        return bool(self._api_key)

    def transcribe(
        self,
        audio: bytes,
        *,
        filename: str = "audio.ogg",
        content_type: str = "audio/ogg",
        language: str | None = None,
    ) -> str:
        if not self._api_key:
            raise TranscriptionNotConfigured("speech-to-text provider is not configured")
        if not audio:
            raise TranscriptionError("empty audio payload")
        data = {"model": self._model}
        if language:
            data["language"] = language
        try:
            response = self._client.post(
                f"{self._base_url}/audio/transcriptions",
                headers={"Authorization": f"Bearer {self._api_key}"},
                data=data,
                files={"file": (filename, audio, content_type)},
            )
        except httpx.HTTPError as exc:
            raise TranscriptionError("speech-to-text request failed") from exc
        if response.status_code >= 400:
            raise TranscriptionError(f"speech-to-text returned HTTP {response.status_code}")
        try:
            text = response.json()["text"]
        except (KeyError, ValueError, TypeError) as exc:
            raise TranscriptionError("speech-to-text returned an invalid response") from exc
        return str(text).strip()
