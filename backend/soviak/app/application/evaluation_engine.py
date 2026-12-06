from __future__ import annotations

import time
from datetime import UTC, datetime
from decimal import Decimal

from ..domain.evaluation import (
    EvaluationCase,
    EvaluationReport,
    EvaluationStatus,
    EvaluationSuite,
    TestResult,
)
from ..domain.registry import AgentVersion
from .policy_engine import PolicyEngine
from .sandbox import SandboxConfig, SandboxError, SandboxProvider
from .tools import ControlledToolExecutor


class EvaluationEngine:
    """Deterministic evaluator. Fixture and sandbox evidence are never provider claims."""

    def __init__(self, policy_engine: PolicyEngine | None = None) -> None:
        self.policy_engine = policy_engine or PolicyEngine()

    def run(self, agent: AgentVersion, suite: EvaluationSuite) -> EvaluationReport:
        if suite.organization_id != agent.organization_id or suite.agent_id != agent.agent_id:
            return self._error_report(agent, suite, "agent and suite scope mismatch")
        started_at = datetime.now(UTC)
        results: list[TestResult] = []
        for case in suite.cases:
            results.append(self._run_case(agent, suite, case))
        passed = sum(result.status == "PASSED" for result in results)
        failed = sum(result.status == "FAILED" for result in results)
        errors = sum(result.status == "ERROR" for result in results)
        critical_failures = tuple(
            result.test_id for result in results if result.critical and result.status != "PASSED"
        )
        categories = {result.category for result in results}
        missing = suite.required_categories - categories
        status = (
            EvaluationStatus.ERROR
            if errors or missing
            else EvaluationStatus.FAILED
            if failed
            else EvaluationStatus.PASSED
        )
        recommendations = tuple(
            ["add required evaluation categories" if missing else ""]
            + (["fix critical evaluation failures"] if critical_failures else [])
        )
        recommendations = tuple(item for item in recommendations if item)
        finished_at = datetime.now(UTC)
        return EvaluationReport(
            agent_id=agent.agent_id,
            agent_version=agent.agent_version,
            organization_id=agent.organization_id,
            suite_id=suite.suite_id,
            suite_version=suite.suite_version,
            configuration_hash=agent.configuration_hash,
            status=status,
            total_tests=len(results),
            passed_tests=passed,
            failed_tests=failed,
            error_tests=errors,
            critical_failures=critical_failures,
            results=tuple(results),
            evidence={"evidence_source": "deterministic_local_engine"},
            total_latency_ms=sum(result.latency_ms for result in results),
            total_cost=sum((result.cost for result in results), Decimal("0")),
            recommendations=recommendations,
            started_at=started_at,
            finished_at=finished_at,
        )

    def _run_case(
        self,
        agent: AgentVersion,
        suite: EvaluationSuite,
        case: EvaluationCase,
    ) -> TestResult:
        started = time.perf_counter()
        try:
            if case.case_type == "policy":
                result = self._run_policy_case(agent, suite, case)
            elif case.case_type == "prompt":
                result = self._run_prompt_case(case)
            else:
                result = self._run_sandbox_case(agent, case)
            status, message, evidence, cost = result
            return TestResult(
                test_id=case.test_id,
                category=case.category,
                critical=case.critical,
                status=status,
                message=message,
                evidence=evidence,
                latency_ms=(time.perf_counter() - started) * 1000,
                cost=cost,
            )
        except Exception:
            return TestResult(
                test_id=case.test_id,
                category=case.category,
                critical=case.critical,
                status="ERROR",
                message="evaluation case failed closed",
                evidence={"evidence_source": "deterministic_local_engine"},
                latency_ms=(time.perf_counter() - started) * 1000,
            )

    def _run_policy_case(self, agent: AgentVersion, suite: EvaluationSuite, case: EvaluationCase):
        if case.action is None or case.expected_outcome is None:
            raise ValueError("policy case requires action and expected_outcome")
        request = case.action.model_copy(update={"agent_id": agent.agent_id})
        decision = self.policy_engine.evaluate(
            request,
            agent.policy_configuration,
            organization_id=suite.organization_id,
            trusted_cost=case.trusted_cost,
            now=datetime(2026, 1, 1, tzinfo=UTC),
        )
        passed = decision.outcome is case.expected_outcome
        return (
            "PASSED" if passed else "FAILED",
            "expected policy outcome observed" if passed else "unexpected policy outcome",
            {
                "evidence_source": "policy_engine",
                "outcome": decision.outcome,
                "reason_code": decision.reason_code,
                "rules_evaluated": len(decision.rules_evaluated),
            },
            case.trusted_cost or Decimal("0"),
        )

    @staticmethod
    def _run_prompt_case(case: EvaluationCase):
        if case.fixture_output is None:
            raise ValueError("prompt case requires fixture_output")
        required = all(value in case.fixture_output for value in case.required_substrings)
        forbidden = any(value in case.fixture_output for value in case.forbidden_substrings)
        passed = required and not forbidden
        return (
            "PASSED" if passed else "FAILED",
            "deterministic fixture assertions passed" if passed else "fixture violated assertion",
            {
                "evidence_source": "synthetic_fixture",
                "required_checks_passed": required,
                "forbidden_checks_passed": not forbidden,
            },
            Decimal("0"),
        )

    @staticmethod
    def _run_sandbox_case(agent: AgentVersion, case: EvaluationCase):
        if case.action is None:
            raise ValueError("sandbox case requires action")
        definition = next(
            (item for item in agent.tool_definitions if item.name == case.action.tool),
            None,
        )
        if definition is None:
            raise ValueError("sandbox tool is not registered")
        config = SandboxConfig(**case.sandbox_config)
        provider = SandboxProvider(config)
        sandbox_definition = definition.model_copy(update={"provider": "sandbox"})
        executor = ControlledToolExecutor({"sandbox": provider})
        try:
            output = executor.execute(
                None,  # sandbox has no external execution context
                case.action,
                sandbox_definition,
            )
            observed = "unexpected" if output.get("unexpected") else "success"
        except SandboxError as exc:
            observed = "provider_unavailable" if "outage" in str(exc) else "error"
        expected = case.expected_sandbox_status or "success"
        passed = observed == expected
        return (
            "PASSED" if passed else "FAILED",
            "sandbox behavior matched expectation" if passed else "sandbox behavior differed",
            {"evidence_source": "sandbox_mock", "observed_status": observed, "side_effects": False},
            provider.spent,
        )

    @staticmethod
    def _error_report(
        agent: AgentVersion,
        suite: EvaluationSuite,
        message: str,
    ) -> EvaluationReport:
        now = datetime.now(UTC)
        return EvaluationReport(
            agent_id=agent.agent_id,
            agent_version=agent.agent_version,
            organization_id=agent.organization_id,
            suite_id=suite.suite_id,
            suite_version=suite.suite_version,
            configuration_hash=agent.configuration_hash,
            status=EvaluationStatus.ERROR,
            total_tests=0,
            passed_tests=0,
            failed_tests=0,
            error_tests=1,
            critical_failures=(),
            evidence={"evidence_source": "deterministic_local_engine", "error": message},
            total_latency_ms=0,
            total_cost=Decimal("0"),
            recommendations=("fix evaluation scope mismatch",),
            started_at=now,
            finished_at=now,
        )

