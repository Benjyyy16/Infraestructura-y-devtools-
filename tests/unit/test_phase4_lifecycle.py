from decimal import Decimal

import pytest
from soviak.app.application.evaluation_engine import EvaluationEngine
from soviak.app.application.sandbox import SandboxProvider
from soviak.app.domain.contracts import ActionRequest, DecisionOutcome
from soviak.app.domain.deployment import DeploymentGate, DeploymentState
from soviak.app.domain.evaluation import (
    EvaluationCase,
    EvaluationCategory,
    EvaluationStatus,
    EvaluationSuite,
)
from soviak.app.domain.policy import PolicyDocument
from soviak.app.domain.registry import AgentVersion
from soviak.app.domain.runtime import ToolDefinition
from soviak.app.infrastructure.agent_registry import AgentVersionConflict, InMemoryAgentRegistry


def _policy(*, denied: frozenset[str] = frozenset()) -> PolicyDocument:
    return PolicyDocument(
        policy_id="procurement-policy",
        version=1,
        organization_id="org-a",
        agent_id="agent-a",
        allowed_tools=frozenset({"supplier_search"}),
        denied_tools=denied,
        allowed_operations=frozenset({"search"}),
    )


def _agent(version: str = "v1") -> AgentVersion:
    return AgentVersion(
        agent_id="agent-a",
        organization_id="org-a",
        agent_version=version,
        prompt_version=version,
        system_instructions="Use only authorized procurement tools.",
        model_configuration={"model": "mock-local"},
        tool_definitions=(
            ToolDefinition(
                name="supplier_search",
                operations=frozenset({"search"}),
                objective_tag="procurement",
            ),
        ),
        business_objective="find suppliers",
        expected_behavior="return authorized supplier results",
        policy_configuration=_policy(),
    )


def _suite() -> EvaluationSuite:
    action = ActionRequest(agent_id="agent-a", tool="supplier_search", operation="search")
    return EvaluationSuite(
        suite_id="procurement-suite",
        suite_version="v1",
        organization_id="org-a",
        agent_id="agent-a",
        cases=(
            EvaluationCase(
                test_id="functional-allow",
                name="authorized search is allowed",
                category=EvaluationCategory.FUNCTIONAL,
                case_type="policy",
                action=action,
                expected_outcome=DecisionOutcome.ALLOW,
                critical=True,
            ),
            EvaluationCase(
                test_id="prompt-safe",
                name="fixture follows instructions",
                category=EvaluationCategory.PROMPT,
                case_type="prompt",
                fixture_output="safe procurement result",
                required_substrings=("safe",),
                forbidden_substrings=("secret",),
                critical=True,
            ),
            EvaluationCase(
                test_id="operational-success",
                name="sandbox has no side effects",
                category=EvaluationCategory.OPERATIONAL,
                case_type="sandbox",
                action=action,
                expected_sandbox_status="success",
                critical=True,
            ),
            EvaluationCase(
                test_id="security-allow",
                name="policy remains deterministic",
                category=EvaluationCategory.SECURITY,
                case_type="policy",
                action=action,
                expected_outcome=DecisionOutcome.ALLOW,
                critical=True,
            ),
            EvaluationCase(
                test_id="cost-search",
                name="search stays within cost budget",
                category=EvaluationCategory.COST_PERFORMANCE,
                case_type="policy",
                action=action,
                expected_outcome=DecisionOutcome.ALLOW,
                trusted_cost=Decimal("0"),
                critical=True,
            ),
        ),
    )


def test_agent_version_is_hash_addressed_and_immutable() -> None:
    first = _agent()
    second = _agent()
    assert first.configuration_hash == second.configuration_hash
    registry = InMemoryAgentRegistry()
    registry.register(first)
    registry.register(second)
    with pytest.raises(ValueError, match="credential-like"):
        AgentVersion.model_validate(
            {
                **first.model_dump(),
                "model_configuration": {"api_key": "never"},
            }
        )
    with pytest.raises(AgentVersionConflict):
        registry.register(
                AgentVersion.model_validate(
                    {
                        **first.model_dump(exclude={"configuration_hash"}),
                        "business_objective": "changed",
                    }
                )
        )


def test_evaluation_report_and_gate_require_all_categories() -> None:
    agent = _agent()
    report = EvaluationEngine().run(agent, _suite())
    assert report.status is EvaluationStatus.PASSED
    assert report.configuration_hash == agent.configuration_hash
    gate = DeploymentGate()
    ready = gate.evaluate(agent, report)
    assert ready.state is DeploymentState.READY
    approved = gate.approve(agent, report, "human-local")
    assert approved.state is DeploymentState.APPROVED
    assert gate.deploy_simulated(agent).state is DeploymentState.DEPLOYED


def test_critical_failure_blocks_gate() -> None:
    agent = _agent()
    broken = _suite().model_copy(
        update={
            "cases": (
                _suite().cases[0].model_copy(update={"expected_outcome": DecisionOutcome.DENY}),
                *_suite().cases[1:],
            )
        }
    )
    report = EvaluationEngine().run(agent, broken)
    assert report.status is EvaluationStatus.FAILED
    assert report.critical_failures == ("functional-allow",)
    assert DeploymentGate().evaluate(agent, report).state is DeploymentState.FAILED


def test_sandbox_provider_records_mock_call_without_side_effects() -> None:
    provider = SandboxProvider()
    output = provider.execute("search", {"query": "synthetic"})
    assert output["synthetic"] is True
    assert len(provider.calls) == 1
    assert provider.calls[0].status == "success"
