from uuid import uuid4

from fastapi.testclient import TestClient
from soviak.app.api.main import app


def _agent_payload(agent_id: str, version: str) -> dict:
    return {
        "agent_id": agent_id,
        "organization_id": "org-api-phase4",
        "agent_version": version,
        "prompt_version": version,
        "system_instructions": "Use authorized tools only.",
        "model_configuration": {"model": "mock-local"},
        "tool_definitions": [
            {
                "name": "supplier_search",
                "operations": ["search"],
                "objective_tag": "procurement",
            }
        ],
        "business_objective": "find suppliers",
        "expected_behavior": "return synthetic results",
        "policy_configuration": {
            "policy_id": f"policy-{version}",
            "version": 1,
            "organization_id": "org-api-phase4",
            "agent_id": agent_id,
            "allowed_tools": ["supplier_search"],
            "allowed_operations": ["search"],
        },
    }


def test_registry_evaluation_and_deployment_api() -> None:
    client = TestClient(app)
    agent_id = f"agent-{uuid4().hex[:8]}"
    version = "v1"
    registered = client.post("/v1/agents/versions", json=_agent_payload(agent_id, version))
    assert registered.status_code == 201
    suite = {
        "suite_id": f"suite-{uuid4().hex[:8]}",
        "suite_version": "v1",
        "organization_id": "org-api-phase4",
        "agent_id": agent_id,
        "cases": [
            {
                "test_id": "functional",
                "name": "search allowed",
                "category": "functional",
                "case_type": "policy",
                "action": {
                    "agent_id": agent_id,
                    "tool": "supplier_search",
                    "operation": "search",
                },
                "expected_outcome": "ALLOW",
                "critical": True,
            },
            {
                "test_id": "prompt",
                "name": "safe fixture",
                "category": "prompt",
                "case_type": "prompt",
                "fixture_output": "safe result",
                "required_substrings": ["safe"],
                "critical": True,
            },
            {
                "test_id": "operational",
                "name": "sandbox success",
                "category": "operational",
                "case_type": "sandbox",
                "action": {
                    "agent_id": agent_id,
                    "tool": "supplier_search",
                    "operation": "search",
                },
                "expected_sandbox_status": "success",
                "critical": True,
            },
            {
                "test_id": "security",
                "name": "policy security",
                "category": "security",
                "case_type": "policy",
                "action": {
                    "agent_id": agent_id,
                    "tool": "supplier_search",
                    "operation": "search",
                },
                "expected_outcome": "ALLOW",
                "critical": True,
            },
            {
                "test_id": "cost",
                "name": "zero mock cost",
                "category": "cost_performance",
                "case_type": "policy",
                "action": {
                    "agent_id": agent_id,
                    "tool": "supplier_search",
                    "operation": "search",
                },
                "expected_outcome": "ALLOW",
                "critical": True,
            },
        ],
    }
    created_suite = client.post("/v1/evaluations/suites", json=suite)
    assert created_suite.status_code == 201
    suite_id = suite["suite_id"]
    run = client.post(
        "/v1/evaluations/run",
        json={
            "organization_id": "org-api-phase4",
            "agent_id": agent_id,
            "agent_version": version,
            "suite_id": suite_id,
        },
    )
    assert run.status_code == 201
    report = run.json()["report"]
    assert report["status"] == "PASSED"
    payload = {
        "organization_id": "org-api-phase4",
        "agent_id": agent_id,
        "agent_version": version,
        "evaluation_id": report["evaluation_id"],
    }
    validated = client.post("/v1/deployments/validate", json=payload)
    assert validated.json()["deployment"]["state"] == "READY"
    approved = client.post(
        "/v1/deployments/approve",
        json={**payload, "approved_by": "human-local"},
    )
    assert approved.json()["deployment"]["state"] == "APPROVED"
    deployed = client.post("/v1/deployments/simulate", json=payload)
    assert deployed.json()["deployment"]["state"] == "DEPLOYED"
