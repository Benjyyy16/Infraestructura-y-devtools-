from __future__ import annotations

import json
import re
from typing import Any

from pydantic import ValidationError

from ..api.playground_schemas import (
    EvaluatedProposal,
    ModelProposal,
    PlaygroundRunRequest,
    PlaygroundRunResponse,
)
from ..domain.contracts import ActionRequest
from ..infrastructure.providers import OpenAICompatibleProvider, ProviderPolicyError
from .policy_service import PolicyService

_SENSITIVE = re.compile(
    r"(?i)(api[_ -]?key|secret|password|bearer|private[_ -]?key)\s*[:=]|"
    r"\b[A-Za-z0-9_-]{28,}\b|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}"
)
_TOOLS = (
    "supplier_search",
    "external_risk_research",
    "external_content_export",
    "purchase_request",
)


class PlaygroundRejected(ValueError):
    pass


class PlaygroundService:
    def __init__(self, provider: OpenAICompatibleProvider, policies: PolicyService) -> None:
        self.provider = provider
        self.policies = policies

    def run(self, request: PlaygroundRunRequest) -> PlaygroundRunResponse:
        if _SENSITIVE.search(request.instruction):
            raise PlaygroundRejected("instruction may contain sensitive data")
        agents = ", ".join(f"{a.agent_id} ({a.role})" for a in request.agents)
        prompt = (
            "You are a sandboxed planning model. Propose actions only; never claim execution or "
            "authorization. Use synthetic data. Return either tool calls or strict JSON with key "
            "'proposals', an array of {agent_id,rationale,tool,operation,arguments}. "
            f"Mode: {request.mode}. Agents: {agents}. Instruction: {request.instruction}"
        )
        raw = self.provider.propose_actions(prompt=prompt, tools=self._tool_definitions())
        proposals = self._parse(raw, {a.agent_id for a in request.agents})
        evaluations = [
            EvaluatedProposal(
                proposal=item,
                decision=self.policies.evaluate(
                    ActionRequest(
                        agent_id=item.agent_id,
                        tool=item.tool,
                        operation=item.operation,
                        arguments=item.arguments,
                    ),
                    "playground-sandbox-v1",
                    "org-playground",
                    persist=False,
                ),
            )
            for item in proposals
        ]
        return PlaygroundRunResponse(
            provider=raw["provider"],
            model=raw["model"],
            latency_ms=raw["latency_ms"],
            usage=raw["usage"],
            evaluations=evaluations,
            conflicts=self._conflicts(proposals),
        )

    @staticmethod
    def _parse(raw: dict[str, Any], agent_ids: set[str]) -> list[ModelProposal]:
        items: list[dict[str, Any]] = []
        for call in raw.get("tool_calls", []):
            function = call.get("function") or {}
            try:
                arguments = json.loads(function.get("arguments") or "{}")
            except json.JSONDecodeError as exc:
                raise ProviderPolicyError("provider returned malformed tool arguments") from exc
            items.append(
                {
                    "agent_id": arguments.pop("agent_id", ""),
                    "rationale": arguments.pop("rationale", ""),
                    "tool": function.get("name", ""),
                    "operation": arguments.pop("operation", "search"),
                    "arguments": arguments,
                }
            )
        if not items:
            try:
                content = raw.get("content") or ""
                if content.startswith("```"):
                    content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content)
                items = json.loads(content).get("proposals", [])
            except (AttributeError, json.JSONDecodeError) as exc:
                raise ProviderPolicyError("provider returned malformed structured output") from exc
        try:
            proposals = [ModelProposal.model_validate(item) for item in items[:8]]
        except ValidationError as exc:
            raise ProviderPolicyError("provider returned invalid action proposals") from exc
        if not proposals or any(item.agent_id not in agent_ids for item in proposals):
            raise ProviderPolicyError("provider proposed an unknown agent")
        return proposals

    @staticmethod
    def _conflicts(proposals: list[ModelProposal]) -> list[str]:
        seen: dict[str, tuple[str, str]] = {}
        conflicts: list[str] = []
        for item in proposals:
            resource = str(item.arguments.get("resource_id") or item.arguments.get("query") or "")
            if not resource:
                continue
            prior = seen.get(resource)
            current = (item.agent_id, f"{item.tool}:{item.operation}")
            if prior and prior[1] != current[1]:
                conflicts.append(f"{resource}: {prior[0]} vs {current[0]}")
            else:
                seen[resource] = current
        return conflicts

    @staticmethod
    def _tool_definitions() -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": "Sandbox proposal only; SOVIAK evaluates and never executes it.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "agent_id": {"type": "string"},
                            "operation": {"type": "string"},
                            "rationale": {"type": "string"},
                            "query": {"type": "string"},
                            "resource_id": {"type": "string"},
                            "classification": {"type": "string"},
                        },
                        "required": ["agent_id", "operation"],
                    },
                },
            }
            for name in _TOOLS
        ]
