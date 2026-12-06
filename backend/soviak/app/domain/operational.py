from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field


class OperationalEventType(StrEnum):
    ERROR = "error"
    UNAVAILABLE = "unavailable"
    DEPLOYMENT_FAILURE = "deployment_failure"
    HEALTH_CHECK_FAILED = "health_check_failed"
    PERFORMANCE_REGRESSION = "performance_regression"


class OperationalEvent(BaseModel):
    """Normalized, evidence-backed signal. Evidence is metadata, not secrets."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    event_id: UUID = Field(default_factory=uuid4)
    organization_id: str = Field(min_length=1, max_length=64)
    service: str = Field(min_length=1, max_length=120)
    event_type: OperationalEventType
    fingerprint: str = Field(min_length=1, max_length=128)
    summary: str = Field(min_length=1, max_length=500)
    evidence: dict[str, Any] = Field(default_factory=dict)
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class IncidentStatus(StrEnum):
    OPEN = "open"
    INVESTIGATING = "investigating"
    VALIDATED = "validated"
    RESOLVED = "resolved"


class Incident(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    incident_id: UUID = Field(default_factory=uuid4)
    organization_id: str = Field(min_length=1, max_length=64)
    fingerprint: str = Field(min_length=1, max_length=128)
    status: IncidentStatus = IncidentStatus.OPEN
    event_ids: tuple[UUID, ...] = ()
    evidence: tuple[dict[str, Any], ...] = ()
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class InvestigationReport(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    incident_id: UUID
    organization_id: str
    hypotheses: tuple[str, ...] = ()
    evidence: tuple[dict[str, Any], ...] = ()
    confidence: float = Field(ge=0, le=1)
    affected_services: tuple[str, ...] = ()
    proposed_correction: str = Field(min_length=1, max_length=1000)
    risks: tuple[str, ...] = ()
