from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.middleware.cors import CORSMiddleware

from ..application.evaluation_engine import EvaluationEngine
from ..application.execution_gateway import ExecutionGateway, WorkflowExecutionError
from ..application.idempotency import InMemoryIdempotencyStore
from ..application.identity_service import (
    AuthenticationError,
    AuthorizationError,
    IdentityService,
)
from ..application.policy_engine import PolicyEngine
from ..application.policy_loader import PolicyParseError, load_policy_document
from ..application.policy_service import PolicyService
from ..application.runtime_metrics import RuntimeMetrics
from ..application.security import InMemoryRateLimiter, RateLimitExceeded
from ..application.tools import ControlledToolExecutor, InMemoryToolRegistry
from ..config import get_settings
from ..domain.deployment import DeploymentGate
from ..domain.evaluation import EvaluationSuite
from ..domain.identity import (
    IdentitySession,
    Organization,
    Permission,
)
from ..domain.policy import ArgumentConstraint, PolicyDocument, RiskLevel
from ..domain.registry import AgentVersion
from ..domain.runtime import ToolDefinition
from ..infrastructure.agent_registry import (
    AgentVersionConflict,
    AgentVersionNotFound,
    InMemoryAgentRegistry,
)
from ..infrastructure.audit import AuditRepository
from ..infrastructure.auth_provider import (
    AuthenticationNotConfigured,
    LazyFirebaseTokenVerifier,
    UnconfiguredTokenVerifier,
)
from ..infrastructure.database import check_database
from ..infrastructure.evaluation_store import EvaluationNotFound, InMemoryEvaluationStore
from ..infrastructure.identity_store import (
    IdentityConflict,
    IdentityNotFound,
    InMemoryIdentityRepository,
)
from ..infrastructure.policy_store import InMemoryPolicyRepository, PolicyAlreadyExists
from ..infrastructure.providers import PROVIDERS
from ..infrastructure.workflow_store import InMemoryWorkflowStore, WorkflowNotFound
from ..logging import configure_logging
from .identity_schemas import (
    InvitationAcceptRequest,
    InvitationCreateRequest,
    InvitationResponse,
    LogoutRequest,
    LogoutResponse,
    MemberListResponse,
    MemberRolePatch,
    MembershipResponse,
    OrganizationCreateRequest,
    OrganizationListResponse,
    OrganizationResponse,
    UserResponse,
)
from .lifecycle_schemas import (
    AgentVersionListResponse,
    DeploymentApprovalRequest,
    DeploymentResponse,
    DeploymentValidationRequest,
    EvaluationResponse,
    EvaluationRunRequest,
    EvaluationSuiteResponse,
)
from .policy_schemas import (
    PolicyEvaluationRequest,
    PolicyEvaluationResponse,
    PolicyTextRequest,
    PolicyValidationResponse,
)
from .runtime_schemas import (
    ActionExecutionResponse,
    MetricsResponse,
    ToolListResponse,
    WorkflowActionRequest,
    WorkflowResponse,
    WorkflowStartRequest,
)

settings = get_settings()
configure_logging(settings.log_level)
app = FastAPI(
    title="SOVIAK Gateway",
    version="0.2.0",
    description="Local modular agent engineering runtime; external side effects are disabled.",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        item.strip()
        for item in settings.cors_allowed_origins.split(",")
        if item.strip()
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)
policy_repository = InMemoryPolicyRepository()
policy_service = PolicyService(
    policy_repository,
    PolicyEngine(),
    decisions=InMemoryIdempotencyStore(),
)
tool_registry = InMemoryToolRegistry()
tool_registry.register(
    ToolDefinition(
        name="supplier_search",
        operations=frozenset({"search"}),
        capabilities=frozenset({"read_authorized_sources"}),
        objective_tag="procurement",
        risk=RiskLevel.LOW,
        argument_constraints=(ArgumentConstraint(name="query", required=False, max_length=200),),
    )
)
tool_registry.register(
    ToolDefinition(
        name="external_content_export",
        operations=frozenset({"submit"}),
        capabilities=frozenset({"write_external_content"}),
        objective_tag="procurement",
        risk=RiskLevel.HIGH,
        alternatives=("supplier_search",),
        alternative_operations={"supplier_search": "search"},
    )
)
tool_registry.register(
    ToolDefinition(
        name="purchase_request",
        operations=frozenset({"submit"}),
        capabilities=frozenset({"economic_simulation"}),
        objective_tag="procurement",
        risk=RiskLevel.HIGH,
    )
)
audit_repository = AuditRepository()
workflow_store = InMemoryWorkflowStore()
runtime_metrics = RuntimeMetrics()
execution_gateway = ExecutionGateway(
    policy_service=policy_service,
    policy_repository=policy_repository,
    tool_registry=tool_registry,
    tool_executor=ControlledToolExecutor(PROVIDERS),
    workflows=workflow_store,
    audit=audit_repository,
    metrics=runtime_metrics,
)
agent_registry = InMemoryAgentRegistry()
evaluation_store = InMemoryEvaluationStore()
evaluation_engine = EvaluationEngine()
deployment_gate = DeploymentGate()
identity_repository = InMemoryIdentityRepository()
identity_audit = AuditRepository()
if settings.auth_provider == "firebase" and settings.firebase_project_id:
    token_verifier = LazyFirebaseTokenVerifier(
        settings.firebase_project_id,
        settings.firebase_check_revoked,
    )
else:
    token_verifier = UnconfiguredTokenVerifier()
identity_service = IdentityService(identity_repository, token_verifier, identity_audit)
auth_scheme = HTTPBearer(auto_error=False)
identity_rate_limiter = InMemoryRateLimiter()


def _require_local() -> None:
    if settings.environment != "local":
        raise HTTPException(
            status_code=403,
            detail="policy endpoints require local development mode",
        )


def get_current_session(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(auth_scheme),
    ],
) -> IdentitySession:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=401,
            detail="bearer ID token required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        return identity_service.authenticate(credentials.credentials)
    except AuthenticationNotConfigured as exc:
        raise HTTPException(status_code=503, detail="identity provider is not configured") from exc
    except AuthenticationError as exc:
        raise HTTPException(
            status_code=401,
            detail="invalid or revoked identity token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def _check_identity_rate_limit(session: IdentitySession, scope: str, limit: int) -> None:
    try:
        identity_rate_limiter.check(
            f"{scope}:{session.user.user_id}",
            limit=limit,
            window_seconds=60,
        )
    except RateLimitExceeded as exc:
        raise HTTPException(
            status_code=429,
            detail="rate limit exceeded",
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc


def _authorize(
    session: IdentitySession,
    organization_id: str,
    permission: Permission,
) -> None:
    try:
        identity_service.require_permission(session, organization_id, permission)
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail="organization access denied") from exc


def _identity_conflict(exc: Exception) -> HTTPException:
    if isinstance(exc, IdentityNotFound):
        return HTTPException(status_code=404, detail="identity resource not found")
    if isinstance(exc, IdentityConflict):
        return HTTPException(status_code=409, detail="identity resource conflict")
    if isinstance(exc, AuthorizationError):
        return HTTPException(status_code=403, detail="organization access denied")
    return HTTPException(status_code=400, detail="identity operation rejected")


SessionDependency = Annotated[IdentitySession, Depends(get_current_session)]


@app.get("/health", tags=["system"])
def health() -> dict[str, str]:
    return {"status": "ok", "environment": settings.environment}


@app.get("/ready", tags=["system"])
def readiness() -> dict[str, str]:
    try:
        check_database(settings.database_url)
    except Exception as exc:
        if settings.readiness_strict:
            raise HTTPException(status_code=503, detail="database unavailable") from exc
        return {"status": "degraded", "database": "unavailable"}
    return {"status": "ready", "database": "available"}


@app.get("/v1/providers", tags=["providers"])
def providers() -> dict[str, list[str]]:
    return {"providers": sorted(PROVIDERS)}


@app.get("/v1/auth/me", response_model=UserResponse, tags=["auth"])
def get_current_user(session: SessionDependency) -> UserResponse:
    return UserResponse(user=session.user)


@app.post("/v1/auth/logout", response_model=LogoutResponse, tags=["auth"])
def logout(
    payload: LogoutRequest,
    session: SessionDependency,
) -> LogoutResponse:
    try:
        identity_service.logout(session, payload.revoke_remote)
    except AuthenticationNotConfigured as exc:
        raise HTTPException(status_code=503, detail="identity provider is not configured") from exc
    except AuthenticationError as exc:
        raise HTTPException(status_code=503, detail="remote session revocation failed") from exc
    return LogoutResponse(remote_refresh_tokens_revoked=payload.revoke_remote)


@app.get("/v1/organizations", response_model=OrganizationListResponse, tags=["organizations"])
def list_organizations(
    session: SessionDependency,
) -> OrganizationListResponse:
    return OrganizationListResponse(
        organizations=list(identity_service.list_organizations(session))
    )


@app.post(
    "/v1/organizations",
    response_model=OrganizationResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["organizations"],
)
def create_organization(
    payload: OrganizationCreateRequest,
    session: SessionDependency,
) -> OrganizationResponse:
    try:
        organization = identity_service.create_organization(
            session,
            Organization(
                organization_id=payload.organization_id,
                name=payload.name,
                corporate_domain=payload.corporate_domain,
                created_by=session.user.user_id,
            ),
        )
    except (IdentityConflict, AuthorizationError) as exc:
        raise _identity_conflict(exc) from exc
    return OrganizationResponse(organization=organization)


@app.get(
    "/v1/organizations/{organization_id}",
    response_model=OrganizationResponse,
    tags=["organizations"],
)
def get_organization(
    organization_id: str,
    session: SessionDependency,
) -> OrganizationResponse:
    try:
        return OrganizationResponse(
            organization=identity_service.get_organization(session, organization_id)
        )
    except (IdentityNotFound, AuthorizationError) as exc:
        raise _identity_conflict(exc) from exc


@app.get(
    "/v1/organizations/{organization_id}/members",
    response_model=MemberListResponse,
    tags=["organizations"],
)
def list_members(
    organization_id: str,
    session: SessionDependency,
) -> MemberListResponse:
    try:
        members = identity_service.list_members(session, organization_id)
    except (IdentityNotFound, AuthorizationError) as exc:
        raise _identity_conflict(exc) from exc
    return MemberListResponse(members=list(members))


@app.post(
    "/v1/organizations/{organization_id}/invitations",
    response_model=InvitationResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["organizations"],
)
def create_invitation(
    organization_id: str,
    payload: InvitationCreateRequest,
    session: SessionDependency,
) -> InvitationResponse:
    _check_identity_rate_limit(session, "invitation-create", 10)
    try:
        invitation, raw_token = identity_service.create_invitation(
            session,
            organization_id,
            payload.email,
            payload.role,
            payload.expires_in_hours,
        )
    except (IdentityNotFound, IdentityConflict, AuthorizationError) as exc:
        raise _identity_conflict(exc) from exc
    return InvitationResponse(
        invitation_id=str(invitation.invitation_id),
        organization_id=invitation.organization_id,
        email=invitation.email,
        role=invitation.role,
        expires_at=invitation.expires_at,
        invite_token=raw_token,
    )


@app.post(
    "/v1/invitations/accept",
    response_model=MembershipResponse,
    tags=["organizations"],
)
def accept_invitation(
    payload: InvitationAcceptRequest,
    session: SessionDependency,
) -> MembershipResponse:
    _check_identity_rate_limit(session, "invitation-accept", 10)
    try:
        membership = identity_service.accept_invitation(session, payload.invite_token)
    except (IdentityNotFound, IdentityConflict, AuthorizationError) as exc:
        raise _identity_conflict(exc) from exc
    return MembershipResponse(membership=membership)


@app.patch(
    "/v1/organizations/{organization_id}/members/{member_id}",
    response_model=MembershipResponse,
    tags=["organizations"],
)
def change_member_role(
    organization_id: str,
    member_id: str,
    payload: MemberRolePatch,
    session: SessionDependency,
) -> MembershipResponse:
    _check_identity_rate_limit(session, "member-role", 30)
    try:
        membership = identity_service.change_member_role(
            session,
            organization_id,
            member_id,
            payload.role,
        )
    except (IdentityNotFound, IdentityConflict, AuthorizationError) as exc:
        raise _identity_conflict(exc) from exc
    return MembershipResponse(membership=membership)


@app.delete(
    "/v1/organizations/{organization_id}/members/{member_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["organizations"],
)
def remove_member(
    organization_id: str,
    member_id: str,
    session: SessionDependency,
) -> None:
    _check_identity_rate_limit(session, "member-remove", 30)
    try:
        identity_service.remove_member(session, organization_id, member_id)
    except (IdentityNotFound, IdentityConflict, AuthorizationError) as exc:
        raise _identity_conflict(exc) from exc


@app.post("/v1/policies", status_code=status.HTTP_201_CREATED, tags=["policies"])
def create_policy(policy: PolicyDocument) -> PolicyDocument:
    _require_local()
    try:
        policy_repository.save(policy)
    except PolicyAlreadyExists as exc:
        raise HTTPException(status_code=409, detail="policy id already exists") from exc
    return policy


@app.get("/v1/policies", tags=["policies"])
def list_policies() -> list[PolicyDocument]:
    _require_local()
    return list(policy_repository.list())


@app.post("/v1/policies/validate", response_model=PolicyValidationResponse, tags=["policies"])
def validate_policy(payload: PolicyTextRequest) -> PolicyValidationResponse:
    _require_local()
    try:
        policy = load_policy_document(payload.content, payload.format)
    except PolicyParseError as exc:
        return PolicyValidationResponse(valid=False, errors=[str(exc)])
    return PolicyValidationResponse(valid=True, policy=policy)


@app.post("/v1/policies/from-text", status_code=status.HTTP_201_CREATED, tags=["policies"])
def create_policy_from_text(payload: PolicyTextRequest) -> PolicyDocument:
    _require_local()
    try:
        policy = load_policy_document(payload.content, payload.format)
        policy_repository.save(policy)
    except PolicyParseError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except PolicyAlreadyExists as exc:
        raise HTTPException(status_code=409, detail="policy id already exists") from exc
    return policy


@app.get("/v1/policies/{policy_id}", tags=["policies"])
def get_policy(policy_id: str) -> PolicyDocument:
    _require_local()
    policy = policy_repository.get(policy_id)
    if policy is None:
        raise HTTPException(status_code=404, detail="policy not found")
    return policy


@app.post("/v1/agents/versions", response_model=AgentVersion, status_code=201, tags=["agents"])
def register_agent_version(version: AgentVersion) -> AgentVersion:
    _require_local()
    try:
        return agent_registry.register(version)
    except AgentVersionConflict as exc:
        raise HTTPException(status_code=409, detail="agent version is immutable") from exc


@app.get("/v1/agents/versions", response_model=AgentVersionListResponse, tags=["agents"])
def list_agent_versions(
    organization_id: str | None = Query(default=None, min_length=1, max_length=64),
) -> AgentVersionListResponse:
    _require_local()
    return AgentVersionListResponse(versions=list(agent_registry.list(organization_id)))


@app.get(
    "/v1/agents/{agent_id}/versions/{agent_version}",
    response_model=AgentVersion,
    tags=["agents"],
)
def get_agent_version(
    agent_id: str,
    agent_version: str,
    organization_id: str = Query(min_length=1, max_length=64),
) -> AgentVersion:
    _require_local()
    try:
        return agent_registry.get(organization_id, agent_id, agent_version)
    except AgentVersionNotFound as exc:
        raise HTTPException(status_code=404, detail="agent version not found") from exc


@app.post(
    "/v1/evaluations/suites",
    response_model=EvaluationSuiteResponse,
    status_code=201,
    tags=["evaluations"],
)
def create_evaluation_suite(suite: EvaluationSuite) -> EvaluationSuiteResponse:
    _require_local()
    return EvaluationSuiteResponse(suite=evaluation_store.save_suite(suite))


@app.post(
    "/v1/evaluations/run",
    response_model=EvaluationResponse,
    status_code=201,
    tags=["evaluations"],
)
def run_evaluation(payload: EvaluationRunRequest) -> EvaluationResponse:
    _require_local()
    try:
        agent = agent_registry.get(payload.organization_id, payload.agent_id, payload.agent_version)
        suite = evaluation_store.get_suite(payload.organization_id, payload.suite_id)
    except (AgentVersionNotFound, EvaluationNotFound) as exc:
        raise HTTPException(status_code=404, detail="agent or evaluation suite not found") from exc
    report = evaluation_engine.run(agent, suite)
    return EvaluationResponse(report=evaluation_store.save_report(report))


@app.get("/v1/evaluations/compare", tags=["evaluations"])
def compare_evaluations(first_id: UUID, second_id: UUID) -> dict[str, object]:
    _require_local()
    try:
        first = evaluation_store.get_report(first_id)
        second = evaluation_store.get_report(second_id)
    except EvaluationNotFound as exc:
        raise HTTPException(status_code=404, detail="evaluation report not found") from exc
    first_results = {item.test_id: item.status for item in first.results}
    second_results = {item.test_id: item.status for item in second.results}
    test_ids = sorted(set(first_results) | set(second_results))
    return {
        "first_evaluation_id": first.evaluation_id,
        "second_evaluation_id": second.evaluation_id,
        "same_agent": (first.organization_id, first.agent_id)
        == (second.organization_id, second.agent_id),
        "results": [
            {
                "test_id": test_id,
                "first": first_results.get(test_id),
                "second": second_results.get(test_id),
            }
            for test_id in test_ids
        ],
    }


@app.get(
    "/v1/evaluations/{evaluation_id}",
    response_model=EvaluationResponse,
    tags=["evaluations"],
)
def get_evaluation(evaluation_id: UUID) -> EvaluationResponse:
    _require_local()
    try:
        return EvaluationResponse(report=evaluation_store.get_report(evaluation_id))
    except EvaluationNotFound as exc:
        raise HTTPException(status_code=404, detail="evaluation report not found") from exc


def _agent_for_deployment(payload: DeploymentValidationRequest) -> AgentVersion:
    try:
        return agent_registry.get(payload.organization_id, payload.agent_id, payload.agent_version)
    except AgentVersionNotFound as exc:
        raise HTTPException(status_code=404, detail="agent version not found") from exc


@app.post("/v1/deployments/validate", response_model=DeploymentResponse, tags=["deployments"])
def validate_deployment(payload: DeploymentValidationRequest) -> DeploymentResponse:
    _require_local()
    agent = _agent_for_deployment(payload)
    try:
        report = evaluation_store.get_report(payload.evaluation_id)
    except EvaluationNotFound as exc:
        raise HTTPException(status_code=404, detail="evaluation report not found") from exc
    return DeploymentResponse(deployment=deployment_gate.evaluate(agent, report))


@app.post("/v1/deployments/approve", response_model=DeploymentResponse, tags=["deployments"])
def approve_deployment(payload: DeploymentApprovalRequest) -> DeploymentResponse:
    _require_local()
    agent = _agent_for_deployment(payload)
    try:
        report = evaluation_store.get_report(payload.evaluation_id)
    except EvaluationNotFound as exc:
        raise HTTPException(status_code=404, detail="evaluation report not found") from exc
    deployment = deployment_gate.approve(agent, report, payload.approved_by)
    return DeploymentResponse(deployment=deployment)


@app.post("/v1/deployments/simulate", response_model=DeploymentResponse, tags=["deployments"])
def simulate_deployment(payload: DeploymentValidationRequest) -> DeploymentResponse:
    _require_local()
    agent = _agent_for_deployment(payload)
    try:
        return DeploymentResponse(deployment=deployment_gate.deploy_simulated(agent))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def _evaluate(payload: PolicyEvaluationRequest, *, persist: bool) -> PolicyEvaluationResponse:
    _require_local()
    decision = policy_service.evaluate(
        payload.action,
        payload.policy_id,
        payload.organization_id,
        cumulative_spent=payload.cumulative_spent,
        agent_spent=payload.agent_spent,
        organization_spent=payload.organization_spent,
        calls_in_window=payload.calls_in_window,
        trusted_cost=payload.trusted_cost,
        now=payload.now,
        persist=persist,
    )
    return PolicyEvaluationResponse(decision=decision)


@app.post("/v1/policies/evaluate", response_model=PolicyEvaluationResponse, tags=["policies"])
def evaluate_policy(payload: PolicyEvaluationRequest) -> PolicyEvaluationResponse:
    return _evaluate(payload, persist=True)


@app.post("/v1/policies/simulate", response_model=PolicyEvaluationResponse, tags=["policies"])
def simulate_policy(payload: PolicyEvaluationRequest) -> PolicyEvaluationResponse:
    return _evaluate(payload, persist=False)


@app.get("/v1/tools", response_model=ToolListResponse, tags=["runtime"])
def list_tools() -> ToolListResponse:
    _require_local()
    return ToolListResponse(tools=list(execution_gateway.list_tools()))


@app.post("/v1/workflows", response_model=WorkflowResponse, status_code=201, tags=["runtime"])
def start_workflow(payload: WorkflowStartRequest) -> WorkflowResponse:
    _require_local()
    return WorkflowResponse(
        workflow=execution_gateway.start_workflow(
            agent_id=payload.agent_id,
            organization_id=payload.organization_id,
            business_objective=payload.business_objective,
        )
    )


@app.get("/v1/workflows/{workflow_id}", response_model=WorkflowResponse, tags=["runtime"])
def get_workflow(workflow_id: UUID) -> WorkflowResponse:
    _require_local()
    try:
        return WorkflowResponse(workflow=execution_gateway.get_workflow(workflow_id))
    except WorkflowNotFound as exc:
        raise HTTPException(status_code=404, detail="workflow not found") from exc


@app.post(
    "/v1/workflows/{workflow_id}/actions",
    response_model=ActionExecutionResponse,
    tags=["runtime"],
)
def execute_workflow_action(
    workflow_id: UUID,
    payload: WorkflowActionRequest,
) -> ActionExecutionResponse:
    _require_local()
    try:
        result = execution_gateway.execute_action(
            workflow_id,
            payload.action,
            payload.policy_id,
            trusted_cost=payload.trusted_cost,
        )
    except WorkflowNotFound as exc:
        raise HTTPException(status_code=404, detail="workflow not found") from exc
    except WorkflowExecutionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return ActionExecutionResponse(result=result)


@app.post(
    "/v1/workflows/{workflow_id}/approve",
    response_model=ActionExecutionResponse,
    tags=["runtime"],
)
def approve_workflow(workflow_id: UUID) -> ActionExecutionResponse:
    _require_local()
    try:
        return ActionExecutionResponse(result=execution_gateway.approve_workflow(workflow_id))
    except WorkflowNotFound as exc:
        raise HTTPException(status_code=404, detail="workflow not found") from exc
    except WorkflowExecutionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/v1/workflows/{workflow_id}/complete", response_model=WorkflowResponse, tags=["runtime"])
def complete_workflow(workflow_id: UUID) -> WorkflowResponse:
    _require_local()
    try:
        return WorkflowResponse(workflow=execution_gateway.complete_workflow(workflow_id))
    except WorkflowNotFound as exc:
        raise HTTPException(status_code=404, detail="workflow not found") from exc
    except WorkflowExecutionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/v1/runtime/metrics", response_model=MetricsResponse, tags=["runtime"])
def runtime_metrics_endpoint() -> MetricsResponse:
    _require_local()
    return MetricsResponse(metrics=runtime_metrics.snapshot())
