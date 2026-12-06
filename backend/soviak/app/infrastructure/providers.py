from __future__ import annotations

import base64
import hashlib
import json
import re
import time
from abc import ABC, abstractmethod
from collections import deque
from datetime import UTC, datetime
from threading import Lock
from typing import Any
from urllib.parse import urlparse

import httpx

from ..config import Settings


class ProviderError(RuntimeError):
    """Safe provider error. Never contains response bodies or credentials."""


class ProviderUnavailable(ProviderError):
    pass


class ProviderRateLimited(ProviderError):
    pass


class ProviderPolicyError(ProviderError):
    pass


class Provider(ABC):
    """Providers supply evidence, never authorization."""

    name: str
    capabilities: frozenset[str] = frozenset()

    @abstractmethod
    def execute(self, operation: str, arguments: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def health(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": "configured",
            "capabilities": sorted(self.capabilities),
        }


class RequestQuota:
    def __init__(self, limit: int, window_seconds: int = 60) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        self._requests: deque[float] = deque()
        self._lock = Lock()

    def consume(self) -> None:
        now = time.monotonic()
        with self._lock:
            while self._requests and now - self._requests[0] >= self.window_seconds:
                self._requests.popleft()
            if len(self._requests) >= self.limit:
                raise ProviderRateLimited("provider request quota exceeded")
            self._requests.append(now)

    @property
    def used(self) -> int:
        with self._lock:
            return len(self._requests)


class HTTPProvider(Provider):
    def __init__(
        self,
        *,
        name: str,
        base_url: str,
        api_key: str,
        timeout: float,
        max_requests: int,
        max_retries: int,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.name = name
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._max_retries = max_retries
        self._quota = RequestQuota(max_requests)
        self._client = httpx.Client(timeout=timeout, transport=transport)

    def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        for attempt in range(self._max_retries + 1):
            self._quota.consume()
            try:
                response = self._client.request(method, f"{self.base_url}{path}", **kwargs)
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                if attempt < self._max_retries:
                    continue
                raise ProviderUnavailable("provider connection failed") from exc
            except httpx.HTTPError as exc:
                raise ProviderUnavailable("provider connection failed") from exc
            if response.status_code == 429:
                raise ProviderRateLimited("provider rate limit exceeded")
            if response.status_code >= 500 and attempt < self._max_retries:
                continue
            if response.status_code >= 400:
                raise ProviderUnavailable(f"provider returned HTTP {response.status_code}")
            return response
        raise ProviderUnavailable("provider request failed")

    def health(self) -> dict[str, Any]:
        result = super().health()
        result["requests_in_window"] = self._quota.used
        return result


class OpenAICompatibleProvider(HTTPProvider):
    capabilities = frozenset({"risk_analysis", "agent_coordination", "continuity_planning"})

    def __init__(self, *, model: str, max_input_chars: int, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.model = model
        self.max_input_chars = max_input_chars

    def execute(self, operation: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if operation not in {"analyze", "coordinate", "summarize"}:
            raise ProviderPolicyError("unsupported provider operation")
        prompt = str(arguments.get("prompt", ""))
        if not prompt or len(prompt) > self.max_input_chars:
            raise ProviderPolicyError("prompt is empty or exceeds configured limit")
        response = self._request(
            "POST",
            "/chat/completions",
            headers={"Authorization": f"Bearer {self._api_key}"},
            json={
                "model": self.model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0,
            },
        )
        try:
            content = response.json()["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderUnavailable("provider returned an invalid response") from exc
        return {"provider": self.name, "model": self.model, "content": content, "trusted": False}

    def generate(
        self,
        *,
        messages: list[dict[str, str]],
        max_tokens: int = 1200,
    ) -> str:
        total = sum(len(str(message.get("content", ""))) for message in messages)
        if total == 0 or total > self.max_input_chars:
            raise ProviderPolicyError("prompt is empty or exceeds configured limit")
        response = self._request(
            "POST",
            "/chat/completions",
            headers={"Authorization": f"Bearer {self._api_key}"},
            json={
                "model": self.model,
                "messages": messages,
                "temperature": 0,
                "max_tokens": max_tokens,
            },
        )
        try:
            content = response.json()["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderUnavailable("provider returned an invalid response") from exc
        return content or ""

    def propose_actions(
        self,
        *,
        prompt: str,
        tools: list[dict[str, Any]],
    ) -> dict[str, Any]:
        if not prompt or len(prompt) > self.max_input_chars:
            raise ProviderPolicyError("prompt is empty or exceeds configured limit")
        started = time.perf_counter()
        response = self._request(
            "POST",
            "/chat/completions",
            headers={"Authorization": f"Bearer {self._api_key}"},
            json={
                "model": self.model,
                "messages": [{"role": "user", "content": prompt}],
                "tools": tools,
                "tool_choice": "auto",
                "temperature": 0,
            },
        )
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        try:
            payload = response.json()
            message = payload["choices"][0]["message"]
            usage = payload.get("usage") or {}
        except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ProviderUnavailable("provider returned an invalid response") from exc
        return {
            "provider": self.name,
            "model": self.model,
            "content": message.get("content"),
            "tool_calls": message.get("tool_calls") or [],
            "usage": {
                "prompt_tokens": int(usage.get("prompt_tokens", 0)),
                "completion_tokens": int(usage.get("completion_tokens", 0)),
                "total_tokens": int(usage.get("total_tokens", 0)),
            },
            "latency_ms": latency_ms,
            "trusted": False,
            "authorization": False,
        }


class FirecrawlProvider(HTTPProvider):
    capabilities = frozenset({"public_risk_evidence", "regulatory_monitoring"})

    def __init__(self, *, allowed_domains: set[str], max_credits: int, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.allowed_domains = allowed_domains
        self.max_credits = max_credits
        self._credits_used = 0

    def execute(self, operation: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if operation != "search":
            raise ProviderPolicyError("unsupported provider operation")
        query = str(arguments.get("query", ""))
        classification = arguments.get("classification", "public")
        purpose = arguments.get("purpose", "operational_risk")
        limit = min(max(int(arguments.get("limit", 5)), 1), 10)
        domains = set(arguments.get("domains") or self.allowed_domains)
        if classification != "public" or purpose not in {
            "official_documentation",
            "cve_research",
            "dependency_change",
            "operational_risk",
        }:
            raise ProviderPolicyError("research rejected by data policy")
        if re.search(r"(?i)(api[_ -]?key|secret|password|bearer)\s*[:=]", query):
            raise ProviderPolicyError("query appears to contain sensitive data")
        if not query or len(query) > 500 or not domains <= self.allowed_domains:
            raise ProviderPolicyError("search violates source or input policy")
        if self._credits_used + limit > self.max_credits:
            raise ProviderRateLimited("Firecrawl credit budget exceeded")
        response = self._request(
            "POST",
            "/search",
            headers={"Authorization": f"Bearer {self._api_key}"},
            json={
                "query": query,
                "limit": limit,
                "sources": [{"type": "web"}],
                "includeDomains": sorted(domains),
                "safe": True,
                "threatProtection": {"riskScoreThreshold": 75},
            },
        )
        payload = response.json()
        results = payload.get("data", {}).get("web", payload.get("data", []))
        safe_results = []
        for item in results if isinstance(results, list) else []:
            host = urlparse(str(item.get("url", ""))).hostname or ""
            if any(host == domain or host.endswith(f".{domain}") for domain in domains):
                url = str(item.get("url", ""))
                description = str(item.get("description", ""))[:2000]
                safe_results.append(
                    {
                        "url": url,
                        "title": item.get("title"),
                        "description": description,
                        "evidence_hash": hashlib.sha256(
                            f"{url}\n{description}".encode()
                        ).hexdigest(),
                    }
                )
        credits_used = int(payload.get("creditsUsed", limit))
        self._credits_used += credits_used
        return {
            "provider": self.name,
            "research_id": payload.get("id"),
            "purpose": purpose,
            "observed_at": datetime.now(UTC).isoformat(),
            "results": safe_results,
            "credits_used": credits_used,
            "trusted": False,
            "authorization": False,
        }

    def health(self) -> dict[str, Any]:
        result = super().health()
        result.update({"credits_used": self._credits_used, "credit_limit": self.max_credits})
        return result


class ElevenLabsProvider(HTTPProvider):
    capabilities = frozenset({"sanitized_operational_alerts"})

    def __init__(self, *, voice_id: str, model: str, max_chars: int, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.voice_id = voice_id
        self.model = model
        self.max_chars = max_chars

    def execute(self, operation: str, arguments: dict[str, Any]) -> dict[str, Any]:
        text = str(arguments.get("text", ""))
        classification = arguments.get("classification", "internal")
        if operation != "synthesize" or classification not in {"public", "internal"}:
            raise ProviderPolicyError("speech output rejected by data policy")
        if not text or len(text) > self.max_chars:
            raise ProviderPolicyError("speech text is empty or exceeds configured limit")
        response = self._request(
            "POST",
            f"/v1/text-to-speech/{self.voice_id}",
            headers={"xi-api-key": self._api_key, "Accept": "audio/mpeg"},
            json={"text": text, "model_id": self.model},
        )
        return {
            "provider": self.name,
            "media_type": "audio/mpeg",
            "audio_base64": base64.b64encode(response.content).decode("ascii"),
        }


class MockProvider(Provider):
    name = "mock-local"
    capabilities = frozenset({"deterministic_testing"})

    def execute(self, operation: str, arguments: dict[str, Any]) -> dict[str, Any]:
        return {"provider": self.name, "operation": operation, "arguments": arguments, "mock": True}


class UnconfiguredProvider(Provider):
    def __init__(self, name: str) -> None:
        self.name = name

    def execute(self, operation: str, arguments: dict[str, Any]) -> dict[str, Any]:
        raise ProviderUnavailable(f"provider {self.name} is not configured")


def build_provider_registry(
    settings: Settings, *, transports: dict[str, httpx.BaseTransport] | None = None
) -> dict[str, Provider]:
    providers: dict[str, Provider] = {"mock": MockProvider()}
    transports = transports or {}
    common = {
        "timeout": settings.provider_timeout_seconds,
        "max_requests": settings.provider_max_requests,
        "max_retries": settings.provider_max_retries,
    }
    if settings.provider_mode == "deterministic_only":
        return providers
    if settings.velum_enabled and settings.velum_api_key:
        providers["velum"] = OpenAICompatibleProvider(
            name="velum",
            base_url=settings.velum_base_url,
            api_key=settings.velum_api_key.get_secret_value(),
            model=settings.velum_model,
            max_input_chars=settings.provider_max_input_chars,
            transport=transports.get("velum"),
            **common,
        )
    if settings.mistral_enabled and settings.mistral_api_key:
        providers["mistral"] = OpenAICompatibleProvider(
            name="mistral",
            base_url=settings.mistral_base_url,
            api_key=settings.mistral_api_key.get_secret_value(),
            model=settings.mistral_model,
            max_input_chars=settings.provider_max_input_chars,
            transport=transports.get("mistral"),
            **common,
        )
    if settings.firecrawl_enabled and settings.firecrawl_api_key:
        providers["firecrawl"] = FirecrawlProvider(
            name="firecrawl",
            base_url=settings.firecrawl_base_url,
            api_key=settings.firecrawl_api_key.get_secret_value(),
            allowed_domains={
                d.strip() for d in settings.firecrawl_allowed_domains.split(",") if d.strip()
            },
            max_credits=settings.firecrawl_max_credits_per_run,
            transport=transports.get("firecrawl"),
            **common,
        )
    if settings.elevenlabs_enabled and settings.elevenlabs_api_key and settings.elevenlabs_voice_id:
        providers["elevenlabs"] = ElevenLabsProvider(
            name="elevenlabs",
            base_url="https://api.elevenlabs.io",
            api_key=settings.elevenlabs_api_key.get_secret_value(),
            voice_id=settings.elevenlabs_voice_id,
            model=settings.elevenlabs_model,
            max_chars=settings.elevenlabs_max_chars,
            transport=transports.get("elevenlabs"),
            **common,
        )
    if settings.local_llm_enabled and settings.local_llm_base_url and settings.local_llm_model:
        api_key = (
            settings.local_llm_api_key.get_secret_value() if settings.local_llm_api_key else "local"
        )
        providers["local"] = OpenAICompatibleProvider(
            name="local",
            base_url=settings.local_llm_base_url,
            api_key=api_key,
            model=settings.local_llm_model,
            max_input_chars=settings.provider_max_input_chars,
            transport=transports.get("local"),
            **common,
        )
    return providers


PROVIDERS: dict[str, Provider] = {"mock": MockProvider()}
