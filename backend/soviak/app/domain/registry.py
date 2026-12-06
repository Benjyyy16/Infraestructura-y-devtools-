from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .policy import PolicyDocument
from .runtime import ToolDefinition

_VERSION = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"
_SECRET_KEY = re.compile(r"(secret|password|token|api[_-]?key|private[_-]?key|credential)", re.I)
_SECRET_VALUE = re.compile(r"(BEGIN [A-Z ]+ PRIVATE KEY|sk-[A-Za-z0-9]{12,}|AKIA[A-Z0-9]{12,})")


class AgentVersion(BaseModel):
    """Immutable, hash-addressed agent configuration. No credentials allowed."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    agent_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    organization_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    agent_version: str = Field(min_length=1, max_length=64, pattern=_VERSION)
    prompt_version: str = Field(min_length=1, max_length=64, pattern=_VERSION)
    system_instructions: str = Field(min_length=1, max_length=100_000)
    model_configuration: dict[str, Any] = Field(default_factory=dict)
    tool_definitions: tuple[ToolDefinition, ...] = ()
    business_objective: str = Field(min_length=1, max_length=500)
    expected_behavior: str = Field(min_length=1, max_length=10_000)
    policy_configuration: PolicyDocument
    evaluation_configuration: dict[str, Any] = Field(default_factory=dict)
    configuration_hash: str | None = Field(default=None, max_length=64, pattern=r"^[a-f0-9]{64}$")
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def validate_configuration(self) -> AgentVersion:
        _reject_secrets(self.model_dump(mode="json", exclude={"configuration_hash", "created_at"}))
        expected = self.compute_hash()
        if self.configuration_hash and self.configuration_hash != expected:
            raise ValueError("configuration_hash does not match immutable configuration")
        object.__setattr__(self, "configuration_hash", expected)
        return self

    def compute_hash(self) -> str:
        payload = self.model_dump(mode="json", exclude={"configuration_hash", "created_at"})
        serialized = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(serialized).hexdigest()


def _reject_secrets(value: Any) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            if _SECRET_KEY.search(str(key)):
                raise ValueError("agent configuration contains a credential-like field")
            _reject_secrets(child)
    elif isinstance(value, (list, tuple, set, frozenset)):
        for child in value:
            _reject_secrets(child)
    elif isinstance(value, str) and _SECRET_VALUE.search(value):
        raise ValueError("agent configuration contains secret-like material")

