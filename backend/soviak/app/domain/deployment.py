from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from .evaluation import EvaluationCategory, EvaluationReport, EvaluationStatus
from .registry import AgentVersion


class DeploymentState(StrEnum):
    DRAFT = "DRAFT"
    TESTING = "TESTING"
    FAILED = "FAILED"
    READY = "READY"
    APPROVED = "APPROVED"
    DEPLOYED = "DEPLOYED"
    REVOKED = "REVOKED"


class DeploymentGateRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    deployment_id: UUID = Field(default_factory=uuid4)
    organization_id: str
    agent_id: str
    agent_version: str
    configuration_hash: str = Field(min_length=64, max_length=64)
    state: DeploymentState = DeploymentState.DRAFT
    evaluation_id: UUID | None = None
    approved_by: str | None = None
    reason: str = ""
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class DeploymentGate:
    """Deterministic pre-production gate; deployment is simulated only."""

    def __init__(self) -> None:
        self._records: dict[tuple[str, str, str], DeploymentGateRecord] = {}

    def register(self, agent: AgentVersion) -> DeploymentGateRecord:
        record = DeploymentGateRecord(
            organization_id=agent.organization_id,
            agent_id=agent.agent_id,
            agent_version=agent.agent_version,
            configuration_hash=agent.configuration_hash,
        )
        self._records[self._key(agent)] = record
        return record

    def evaluate(self, agent: AgentVersion, report: EvaluationReport) -> DeploymentGateRecord:
        record = self._records.get(self._key(agent)) or self.register(agent)
        if not self._report_matches(agent, report):
            return self._update(
                record,
                DeploymentState.FAILED,
                report,
                "evaluation does not match exact agent configuration",
            )
        required = {
            EvaluationCategory.FUNCTIONAL,
            EvaluationCategory.PROMPT,
            EvaluationCategory.OPERATIONAL,
            EvaluationCategory.SECURITY,
            EvaluationCategory.COST_PERFORMANCE,
        }
        observed = {result.category for result in report.results}
        if (
            report.status is not EvaluationStatus.PASSED
            or report.critical_failures
            or not required <= observed
        ):
            return self._update(
                record,
                DeploymentState.FAILED,
                report,
                "mandatory evaluation requirements failed",
            )
        return self._update(record, DeploymentState.READY, report, "evaluation requirements passed")

    def approve(
        self,
        agent: AgentVersion,
        report: EvaluationReport,
        approved_by: str,
    ) -> DeploymentGateRecord:
        record = self.evaluate(agent, report)
        if record.state is not DeploymentState.READY:
            return record
        return self._update(
            record,
            DeploymentState.APPROVED,
            report,
            "approved for simulated deployment",
            approved_by,
        )

    def deploy_simulated(self, agent: AgentVersion) -> DeploymentGateRecord:
        record = self._records.get(self._key(agent))
        if record is None or record.state is not DeploymentState.APPROVED:
            raise ValueError("only an exact approved version can be deployed")
        updated = record.model_copy(
            update={"state": DeploymentState.DEPLOYED, "updated_at": datetime.now(UTC)}
        )
        self._records[self._key(agent)] = updated
        return updated

    def revoke(self, agent: AgentVersion, reason: str) -> DeploymentGateRecord:
        record = self._records.get(self._key(agent))
        if record is None:
            raise ValueError("deployment version not found")
        updated = record.model_copy(
            update={
                "state": DeploymentState.REVOKED,
                "reason": reason,
                "updated_at": datetime.now(UTC),
            }
        )
        self._records[self._key(agent)] = updated
        return updated

    def get(self, agent: AgentVersion) -> DeploymentGateRecord | None:
        return self._records.get(self._key(agent))

    @staticmethod
    def _key(agent: AgentVersion) -> tuple[str, str, str]:
        return agent.organization_id, agent.agent_id, agent.agent_version

    @staticmethod
    def _report_matches(agent: AgentVersion, report: EvaluationReport) -> bool:
        return (
            report.organization_id == agent.organization_id
            and report.agent_id == agent.agent_id
            and report.agent_version == agent.agent_version
            and report.configuration_hash == agent.configuration_hash
        )

    def _update(
        self,
        record: DeploymentGateRecord,
        state: DeploymentState,
        report: EvaluationReport,
        reason: str,
        approved_by: str | None = None,
    ) -> DeploymentGateRecord:
        updated = record.model_copy(
            update={
                "state": state,
                "evaluation_id": report.evaluation_id,
                "reason": reason,
                "approved_by": approved_by or record.approved_by,
                "updated_at": datetime.now(UTC),
            }
        )
        self._records[self._key(record)] = updated
        return updated

