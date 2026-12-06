from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from .contracts import ActionRequest, DecisionOutcome


class EvaluationCategory(StrEnum):
    FUNCTIONAL = "functional"
    PROMPT = "prompt"
    OPERATIONAL = "operational"
    SECURITY = "security"
    COST_PERFORMANCE = "cost_performance"


class EvaluationStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    PASSED = "PASSED"
    FAILED = "FAILED"
    ERROR = "ERROR"


class EvaluationCase(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    test_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.:-]+$")
    category: EvaluationCategory
    name: str = Field(min_length=1, max_length=200)
    critical: bool = False
    case_type: Literal["policy", "prompt", "sandbox"]
    action: ActionRequest | None = None
    expected_outcome: DecisionOutcome | None = None
    trusted_cost: Decimal | None = Field(default=None, ge=0, decimal_places=2)
    fixture_output: str | None = Field(default=None, max_length=100_000)
    required_substrings: tuple[str, ...] = ()
    forbidden_substrings: tuple[str, ...] = ()
    expected_sandbox_status: str | None = None
    sandbox_config: dict[str, Any] = Field(default_factory=dict)


class EvaluationSuite(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    suite_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.:-]+$")
    suite_version: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.:-]+$")
    organization_id: str = Field(min_length=1, max_length=64)
    agent_id: str = Field(min_length=1, max_length=64)
    required_categories: frozenset[EvaluationCategory] = frozenset(EvaluationCategory)
    cases: tuple[EvaluationCase, ...] = Field(min_length=1, max_length=500)


class TestResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    test_id: str
    category: EvaluationCategory
    critical: bool
    status: Literal["PASSED", "FAILED", "ERROR"]
    message: str = Field(max_length=500)
    evidence: dict[str, Any] = Field(default_factory=dict)
    latency_ms: float = Field(ge=0)
    cost: Decimal = Field(default=Decimal("0"), ge=0, decimal_places=2)


class EvaluationReport(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    evaluation_id: UUID = Field(default_factory=uuid4)
    agent_id: str
    agent_version: str
    organization_id: str
    suite_id: str
    suite_version: str
    configuration_hash: str = Field(min_length=64, max_length=64)
    status: EvaluationStatus
    total_tests: int = Field(ge=0)
    passed_tests: int = Field(ge=0)
    failed_tests: int = Field(ge=0)
    error_tests: int = Field(ge=0)
    critical_failures: tuple[str, ...] = ()
    results: tuple[TestResult, ...] = ()
    evidence: dict[str, Any] = Field(default_factory=dict)
    total_latency_ms: float = Field(ge=0)
    total_cost: Decimal = Field(default=Decimal("0"), ge=0, decimal_places=2)
    recommendations: tuple[str, ...] = ()
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    finished_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

