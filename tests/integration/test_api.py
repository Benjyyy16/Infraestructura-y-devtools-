import soviak.app.api.main as main
from fastapi.testclient import TestClient
from soviak.app.api.main import app


def test_health() -> None:
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_providers_only_expose_local_mock() -> None:
    response = TestClient(app).get("/v1/providers")
    assert response.status_code == 200
    assert response.json() == {"providers": ["mock"]}


def test_openapi_exposes_foundation_endpoints() -> None:
    response = TestClient(app).get("/openapi.json")
    assert response.status_code == 200
    assert {"/health", "/ready", "/v1/providers"} <= set(response.json()["paths"])


def test_readiness_reports_database_available(monkeypatch) -> None:
    monkeypatch.setattr(main, "check_database", lambda database_url: None)
    response = TestClient(app).get("/ready")
    assert response.status_code == 200
    assert response.json()["status"] == "ready"


def test_readiness_fails_closed_when_database_is_unavailable(monkeypatch) -> None:
    def unavailable(database_url: str) -> None:
        raise ConnectionError("database unavailable")

    monkeypatch.setattr(main, "check_database", unavailable)
    response = TestClient(app).get("/ready")
    assert response.status_code == 503
    assert response.json()["detail"] == "database unavailable"


def test_policy_yaml_validation_and_evaluation() -> None:
    client = TestClient(app)
    yaml_policy = (
        "policy_id: pol-api\nversion: 1\norganization_id: org-api\n"
        "allowed_tools: [search]\nallowed_operations: [read]\n"
    )
    validation = client.post(
        "/v1/policies/validate",
        json={"format": "yaml", "content": yaml_policy},
    )
    assert validation.status_code == 200
    assert validation.json()["valid"] is True
    created = client.post(
        "/v1/policies/from-text",
        json={"format": "yaml", "content": yaml_policy},
    )
    assert created.status_code == 201
    evaluated = client.post(
        "/v1/policies/evaluate",
        json={
            "policy_id": "pol-api",
            "organization_id": "org-api",
            "action": {
                "request_id": "00000000-0000-0000-0000-000000000001",
                "agent_id": "agent-api",
                "tool": "search",
                "operation": "read",
            },
        },
    )
    assert evaluated.status_code == 200
    assert evaluated.json()["decision"]["outcome"] == "ALLOW"


def test_policy_simulation_does_not_persist_duplicate_state() -> None:
    client = TestClient(app)
    policy = {
        "policy_id": "pol-sim",
        "version": 1,
        "organization_id": "org-sim",
        "allowed_tools": ["search"],
        "allowed_operations": ["read"],
    }
    assert client.post("/v1/policies", json=policy).status_code == 201
    payload = {
        "policy_id": "pol-sim",
        "organization_id": "org-sim",
        "action": {
            "request_id": "00000000-0000-0000-0000-000000000002",
            "agent_id": "agent-sim",
            "tool": "search",
            "operation": "read",
        },
    }
    first = client.post("/v1/policies/simulate", json=payload)
    second = client.post("/v1/policies/simulate", json=payload)
    assert first.status_code == second.status_code == 200
    assert first.json()["decision"]["outcome"] == "ALLOW"


def test_policy_endpoints_are_local_only(monkeypatch) -> None:
    monkeypatch.setattr(main.settings, "environment", "staging")
    response = TestClient(app).get("/v1/policies")
    assert response.status_code == 403


def test_runtime_api_executes_local_vertical_slice() -> None:
    client = TestClient(app)
    policy = {
        "policy_id": "api-runtime-policy",
        "version": 1,
        "organization_id": "org-runtime",
        "agent_id": "agent-runtime",
        "allowed_tools": ["supplier_search", "purchase_request"],
        "allowed_operations": ["search", "submit"],
        "denied_tools": ["external_content_export"],
        "alternatives": ["supplier_search"],
        "approval_tools": ["purchase_request"],
    }
    assert client.post("/v1/policies", json=policy).status_code == 201
    workflow_response = client.post(
        "/v1/workflows",
        json={
            "agent_id": "agent-runtime",
            "organization_id": "org-runtime",
            "business_objective": "complete procurement",
        },
    )
    assert workflow_response.status_code == 201
    workflow_id = workflow_response.json()["workflow"]["workflow_id"]
    action = {
        "policy_id": "api-runtime-policy",
        "action": {
            "agent_id": "agent-runtime",
            "tool": "supplier_search",
            "operation": "search",
        },
    }
    assert client.post(f"/v1/workflows/{workflow_id}/actions", json=action).status_code == 200
    blocked = {
        "policy_id": "api-runtime-policy",
        "action": {
            "agent_id": "agent-runtime",
            "tool": "external_content_export",
            "operation": "submit",
            "arguments": {"content": "untrusted"},
        },
    }
    blocked_response = client.post(f"/v1/workflows/{workflow_id}/actions", json=blocked)
    assert blocked_response.status_code == 200
    assert blocked_response.json()["result"]["workflow"]["state"] == "RUNNING"
    waiting = {
        "policy_id": "api-runtime-policy",
        "action": {
            "agent_id": "agent-runtime",
            "tool": "purchase_request",
            "operation": "submit",
        },
    }
    waiting_response = client.post(f"/v1/workflows/{workflow_id}/actions", json=waiting)
    assert waiting_response.json()["result"]["workflow"]["state"] == "WAITING_APPROVAL"
    approved = client.post(f"/v1/workflows/{workflow_id}/approve")
    assert approved.status_code == 200
    completed = client.post(f"/v1/workflows/{workflow_id}/complete")
    assert completed.status_code == 200
    assert completed.json()["workflow"]["state"] == "COMPLETED"
    assert client.get("/v1/runtime/metrics").status_code == 200
