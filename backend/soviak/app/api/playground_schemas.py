from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..domain.decision import DecisionExplanation


class PlaygroundAgent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    role: str = Field(min_length=1, max_length=120)


class PlaygroundRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instruction: str = Field(min_length=1, max_length=4000)
    mode: Literal["instruction", "business", "conflict", "tool_calling"] = "instruction"
    agents: list[PlaygroundAgent] = Field(min_length=1, max_length=4)
    synthetic_data_confirmed: Literal[True]


class ModelProposal(BaseModel):
    agent_id: str
    rationale: str = ""
    tool: str
    operation: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class EvaluatedProposal(BaseModel):
    proposal: ModelProposal
    decision: DecisionExplanation


class PlaygroundRunResponse(BaseModel):
    provider: str
    model: str
    latency_ms: float
    usage: dict[str, int]
    evaluations: list[EvaluatedProposal]
    conflicts: list[str] = Field(default_factory=list)
    trusted: Literal[False] = False
    authorization: Literal[False] = False
    tools_executed: Literal[False] = False
