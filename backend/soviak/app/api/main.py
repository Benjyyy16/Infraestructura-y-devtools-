from pathlib import Path
from threading import Lock
from typing import Annotated
from uuid import UUID
from xml.sax import saxutils

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.concurrency import run_in_threadpool
from starlette.middleware.cors import CORSMiddleware
from starlette.staticfiles import StaticFiles

from ..application.evaluation_engine import EvaluationEngine
from ..application.execution_gateway import ExecutionGateway, WorkflowExecutionError
from ..application.idempotency import InMemoryIdempotencyStore
from ..application.identity_service import (
    AuthenticationError,
    AuthorizationError,
    IdentityService,
)
from ..application.playground import PlaygroundRejected, PlaygroundService
from ..application.policy_engine import PolicyEngine
from ..application.policy_loader import PolicyParseError, load_policy_document
from ..application.policy_service import PolicyService
from ..application.runtime_metrics import RuntimeMetrics
from ..application.security import InMemoryRateLimiter, RateLimitExceeded
from ..application.skill_studio import (
    SkillCompositionError,
    SkillHomologationError,
    SkillStudioDuplicateSkill,
    SkillStudioNotReady,
    SkillStudioService,
    SkillStudioSessionNotFound,
    policy_from_skill_contract,
)
from ..application.tools import ControlledToolExecutor, InMemoryToolRegistry
from ..application.whatsapp import WhatsAppSkillBridge, render_skill_md
from ..config import get_settings
from ..domain.contracts import ActionRequest, DecisionOutcome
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
from ..infrastructure.croma import CromaClient, CromaNotConfigured, CromaRequestError
from ..infrastructure.database import check_database
from ..infrastructure.evaluation_store import EvaluationNotFound, InMemoryEvaluationStore
from ..infrastructure.identity_store import (
    IdentityConflict,
    IdentityNotFound,
    InMemoryIdentityRepository,
)
from ..infrastructure.policy_store import InMemoryPolicyRepository, PolicyAlreadyExists
from ..infrastructure.providers import (
    OpenAICompatibleProvider,
    ProviderError,
    build_provider_registry,
)
from ..infrastructure.transcription import TranscriptionError, WhisperClient
from ..infrastructure.twilio_client import TwilioWhatsApp
from ..infrastructure.workflow_store import InMemoryWorkflowStore, WorkflowNotFound
from ..logging import configure_logging
from .croma_schemas import (
    CromaCompanyLookupRequest,
    CromaCompanyLookupResponse,
    CromaStatusResponse,
)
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
from .playground_schemas import PlaygroundRunRequest, PlaygroundRunResponse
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
from .skill_schemas import (
    SkillCompositionRequest,
    SkillExecutionRequest,
    SkillExecutionResponse,
    SkillHomologationRequest,
    SkillHomologationResponse,
    SkillLibraryResponse,
    SkillStudioMessageCreate,
    SkillStudioSessionCreate,
    SkillStudioSessionListResponse,
    SkillStudioSessionResponse,
)

settings = get_settings()
PROVIDERS = build_provider_registry(settings)
configure_logging(settings.log_level)
app = FastAPI(
    title="SOVIAK Gateway",
    version="0.2.0",
    description="Local modular agent engineering runtime; external side effects are disabled.",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        item.strip() for item in settings.cors_allowed_origins.split(",") if item.strip()
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)
static_directory = Path(__file__).resolve().parent.parent / "static"
app.mount("/static", StaticFiles(directory=static_directory), name="static")
policy_repository = InMemoryPolicyRepository()
policy_repository.save(
    PolicyDocument(
        policy_id="playground-sandbox-v1",
        version=1,
        organization_id="org-playground",
        allowed_tools=frozenset({"supplier_search", "external_risk_research"}),
        denied_tools=frozenset({"external_content_export", "purchase_request"}),
        allowed_operations=frozenset({"search"}),
        risk=RiskLevel.LOW,
        max_cost_per_action=0,
    )
)
policy_repository.save(
    PolicyDocument(
        policy_id="frontend-operational-v1",
        version=1,
        organization_id="org-playground",
        allowed_tools=frozenset({"read_inventory", "update_inventory"}),
        denied_tools=frozenset({"delete_record", "read_customer_sensitive_data"}),
        allowed_operations=frozenset({"read", "update"}),
        approval_tools=frozenset({"update_inventory"}),
        risk=RiskLevel.LOW,
        max_cost_per_action=0,
    )
)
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
if "firecrawl" in PROVIDERS:
    tool_registry.register(
        ToolDefinition(
            name="external_risk_research",
            operations=frozenset({"search"}),
            capabilities=frozenset({"read_public_risk_evidence"}),
            objective_tag="operational_continuity",
            risk=RiskLevel.LOW,
            argument_constraints=(
                ArgumentConstraint(name="query", required=True, max_length=500),
                ArgumentConstraint(name="classification", required=True, one_of=("public",)),
            ),
            provider="firecrawl",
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
tool_registry.register(
    ToolDefinition(
        name="read_inventory",
        operations=frozenset({"read"}),
        capabilities=frozenset({"read_inventory"}),
        objective_tag="operations",
        risk=RiskLevel.LOW,
    )
)
tool_registry.register(
    ToolDefinition(
        name="update_inventory",
        operations=frozenset({"update"}),
        capabilities=frozenset({"write_inventory"}),
        objective_tag="operations",
        risk=RiskLevel.MEDIUM,
    )
)
tool_registry.register(
    ToolDefinition(
        name="delete_record",
        operations=frozenset({"delete"}),
        capabilities=frozenset({"delete_data"}),
        objective_tag="operations",
        risk=RiskLevel.CRITICAL,
    )
)
tool_registry.register(
    ToolDefinition(
        name="read_customer_sensitive_data",
        operations=frozenset({"read"}),
        capabilities=frozenset({"read_sensitive_data"}),
        objective_tag="operations",
        risk=RiskLevel.CRITICAL,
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
_velum_provider = PROVIDERS.get("velum")
skill_studio_service = SkillStudioService(
    provider=_velum_provider if isinstance(_velum_provider, OpenAICompatibleProvider) else None
)
croma_client = CromaClient(
    api_key=settings.croma_api_key.get_secret_value() if settings.croma_api_key else None,
    base_url=settings.croma_base_url,
    timeout_seconds=settings.provider_timeout_seconds,
)
twilio_client = TwilioWhatsApp(
    account_sid=settings.twilio_account_sid,
    auth_token=(
        settings.twilio_auth_token.get_secret_value() if settings.twilio_auth_token else None
    ),
    whatsapp_from=settings.twilio_whatsapp_from,
    timeout_seconds=settings.provider_timeout_seconds,
)
whisper_client = WhisperClient(
    api_key=settings.openai_api_key.get_secret_value() if settings.openai_api_key else None,
    base_url=settings.openai_stt_base_url,
    model=settings.openai_stt_model,
    timeout_seconds=settings.provider_timeout_seconds,
)
whatsapp_bridge = WhatsAppSkillBridge(
    studio=skill_studio_service,
    twilio=twilio_client,
    whisper=whisper_client,
    voice_provider=PROVIDERS.get("elevenlabs"),
    voice_dir=static_directory / "voice",
)


@app.get(
    "/api/integrations/croma/status",
    response_model=CromaStatusResponse,
    tags=["integrations"],
)
def croma_status() -> CromaStatusResponse:
    return CromaStatusResponse(
        configured=croma_client.configured,
        enabled=settings.croma_enabled,
        capabilities=["company_registry", "sanctions", "public_procurement"],
    )


@app.post(
    "/api/integrations/croma/company",
    response_model=CromaCompanyLookupResponse,
    tags=["integrations"],
)
def croma_company_lookup(
    payload: CromaCompanyLookupRequest,
) -> CromaCompanyLookupResponse:
    if not settings.croma_enabled:
        raise HTTPException(status_code=503, detail="Croma integration is disabled")
    try:
        result = croma_client.company_by_nit(payload.document_number)
    except CromaNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except CromaRequestError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return CromaCompanyLookupResponse(data=result)


@app.post(
    "/api/skill-studio/sessions",
    response_model=SkillStudioSessionResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["skill-studio"],
)
def create_skill_studio_session(
    payload: SkillStudioSessionCreate,
) -> SkillStudioSessionResponse:
    return skill_studio_service.create_session(payload.channel)


@app.get(
    "/api/skill-studio/sessions",
    response_model=SkillStudioSessionListResponse,
    tags=["skill-studio"],
)
def list_skill_studio_sessions() -> SkillStudioSessionListResponse:
    return SkillStudioSessionListResponse(sessions=skill_studio_service.list_sessions())


@app.get(
    "/api/skill-studio/library",
    response_model=SkillLibraryResponse,
    tags=["skill-studio"],
)
def list_skill_library() -> SkillLibraryResponse:
    return SkillLibraryResponse(skills=skill_studio_service.list_library())


@app.post(
    "/api/skill-studio/library/{skill_id}/homologate",
    response_model=SkillHomologationResponse,
    tags=["skill-studio"],
)
def homologate_skill(
    skill_id: str,
    payload: SkillHomologationRequest,
) -> SkillHomologationResponse:
    try:
        return skill_studio_service.homologate(skill_id, payload.canonical_skill_id)
    except SkillHomologationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post(
    "/api/skill-studio/sessions/{session_id}/compose",
    response_model=SkillStudioSessionResponse,
    tags=["skill-studio"],
)
def compose_skill_studio_session(
    session_id: str,
    payload: SkillCompositionRequest,
) -> SkillStudioSessionResponse:
    try:
        return skill_studio_service.compose(session_id, payload.child_skill_ids)
    except SkillStudioSessionNotFound as exc:
        raise HTTPException(status_code=404, detail="skill studio session not found") from exc
    except SkillCompositionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post(
    "/api/skill-studio/sessions/{session_id}/messages",
    response_model=SkillStudioSessionResponse,
    tags=["skill-studio"],
)
def add_skill_studio_message(
    session_id: str,
    payload: SkillStudioMessageCreate,
) -> SkillStudioSessionResponse:
    try:
        return skill_studio_service.add_message(session_id, payload.content)
    except SkillStudioSessionNotFound as exc:
        raise HTTPException(status_code=404, detail="skill studio session not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class TranscriptToSkillRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    transcript: str = Field(min_length=10, max_length=12000)
    channel: str = Field(default="voice", pattern=r"^(web|whatsapp|voice)$")
    source: str | None = Field(default=None, max_length=120)


@app.post("/api/skill-studio/from-transcript", tags=["skill-studio"])
def skill_from_transcript(payload: TranscriptToSkillRequest) -> dict[str, object]:
    session = skill_studio_service.create_session(payload.channel)
    framed = (
        "Genera la skill a partir de este proceso explicado en una reunión o audio. "
        f"Transcripción:\n{payload.transcript}"
    )
    session = skill_studio_service.add_message(session.session_id, framed)
    return {
        "session": session.model_dump(mode="json"),
        "markdown": render_skill_md(session.draft),
        "source": payload.source,
    }


@app.post(
    "/api/skill-studio/sessions/{session_id}/publish",
    response_model=SkillStudioSessionResponse,
    tags=["skill-studio"],
)
def publish_skill_studio_session(session_id: str) -> SkillStudioSessionResponse:
    try:
        published = skill_studio_service.publish(session_id)
        contract = published.published_versions[-1].draft.contract
        if contract is None:
            raise SkillStudioNotReady("skill execution contract was not compiled")
        policy_repository.save(policy_from_skill_contract(contract))
        return published
    except SkillStudioSessionNotFound as exc:
        raise HTTPException(status_code=404, detail="skill studio session not found") from exc
    except SkillStudioNotReady as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except SkillStudioDuplicateSkill as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "skill_exists",
                "message": str(exc),
                "recommended_skill": exc.entry.model_dump(mode="json"),
                "similarity": round(exc.similarity, 3),
            },
        ) from exc


@app.post(
    "/api/skill-studio/sessions/{session_id}/execute",
    response_model=SkillExecutionResponse,
    tags=["skill-studio"],
)
def execute_published_skill(
    session_id: str,
    payload: SkillExecutionRequest,
) -> SkillExecutionResponse:
    try:
        session = skill_studio_service.get_session(session_id)
    except SkillStudioSessionNotFound as exc:
        raise HTTPException(status_code=404, detail="skill studio session not found") from exc
    if not session.published_versions:
        raise HTTPException(status_code=409, detail="publish the skill before execution")
    contract = session.published_versions[-1].draft.contract
    if contract is None:
        raise HTTPException(status_code=409, detail="published skill has no execution contract")
    workflow = execution_gateway.start_workflow(
        agent_id=contract.agent_id,
        organization_id=contract.organization_id,
        business_objective=session.draft.objective,
    )
    try:
        result = execution_gateway.execute_action(
            workflow.workflow_id,
            ActionRequest(
                agent_id=contract.agent_id,
                tool=payload.tool,
                operation=payload.operation,
                arguments=payload.arguments,
            ),
            contract.policy_id,
            trusted_cost=payload.trusted_cost,
        )
    except WorkflowExecutionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return SkillExecutionResponse(
        contract=contract,
        workflow_id=str(workflow.workflow_id),
        result=result.model_dump(mode="json"),
    )


@app.get("/api/skill-studio/workflows/{workflow_id}/activity", tags=["skill-studio"])
def skill_workflow_activity(workflow_id: UUID) -> dict[str, object]:
    try:
        workflow = execution_gateway.get_workflow(workflow_id)
    except WorkflowNotFound as exc:
        raise HTTPException(status_code=404, detail="workflow not found") from exc
    return {
        "workflow_id": str(workflow.workflow_id),
        "state": workflow.state,
        "activity": [
            {
                "action_id": str(action.action_id),
                "tool": action.requested_tool,
                "operation": action.operation,
                "decision": action.decision.outcome,
                "status": action.execution_status,
                "created_at": action.created_at,
            }
            for action in workflow.actions
        ],
    }


@app.post(
    "/api/skill-studio/workflows/{workflow_id}/approve",
    response_model=ActionExecutionResponse,
    tags=["skill-studio"],
)
def approve_skill_workflow(workflow_id: UUID) -> ActionExecutionResponse:
    try:
        return ActionExecutionResponse(result=execution_gateway.approve_workflow(workflow_id))
    except WorkflowNotFound as exc:
        raise HTTPException(status_code=404, detail="workflow not found") from exc
    except WorkflowExecutionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/transcribe", tags=["skill-studio"])
async def transcribe_audio(file: Annotated[UploadFile, File()]) -> dict[str, str]:
    if not settings.openai_stt_enabled or not whisper_client.configured:
        raise HTTPException(status_code=503, detail="speech-to-text no configurado")
    audio = await file.read()
    if len(audio) > 10_000_000:
        raise HTTPException(status_code=413, detail="audio demasiado grande")
    try:
        text = await run_in_threadpool(
            whisper_client.transcribe,
            audio,
            filename=file.filename or "audio.webm",
            content_type=file.content_type or "audio/webm",
            language="es",
        )
    except TranscriptionError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"text": text}


@app.post("/api/whatsapp/webhook", include_in_schema=False)
async def whatsapp_webhook(
    request: Request,
    From: Annotated[str, Form()] = "",
    Body: Annotated[str, Form()] = "",
    NumMedia: Annotated[str, Form()] = "0",
    MediaUrl0: Annotated[str | None, Form()] = None,
) -> Response:
    if not settings.whatsapp_enabled:
        raise HTTPException(status_code=503, detail="WhatsApp integration is disabled")
    media_url = MediaUrl0 if (NumMedia or "0") != "0" else None
    public_base_url = str(request.base_url)
    reply_text, reply_media = await run_in_threadpool(
        whatsapp_bridge.handle_inbound,
        from_number=From,
        body=Body,
        media_url=media_url,
        public_base_url=public_base_url,
    )
    safe_text = saxutils.escape(reply_text or "")
    media_tag = f"<Media>{saxutils.escape(reply_media)}</Media>" if reply_media else ""
    return Response(
        content=(
            "<?xml version='1.0' encoding='UTF-8'?><Response>"
            f"<Message><Body>{safe_text}</Body>{media_tag}</Message>"
            "</Response>"
        ),
        media_type="application/xml",
    )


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


class FrontendEvaluationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt: str | None = Field(default=None, min_length=1, max_length=4000)
    tool: str | None = Field(default=None, min_length=1, max_length=120, pattern=r"^[A-Za-z0-9_]+$")
    arguments: dict[str, str | int | float] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_input_mode(self) -> "FrontendEvaluationRequest":
        if bool(self.prompt) == bool(self.tool):
            raise ValueError("send either prompt or tool")
        return self


class FrontendReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: str = Field(min_length=1, max_length=40)


_frontend_audit: list[dict[str, object]] = []
_frontend_audit_lock = Lock()


def _frontend_item(payload: FrontendEvaluationRequest) -> dict[str, object]:
    if payload.prompt:
        provider = PROVIDERS.get("velum")
        if not isinstance(provider, OpenAICompatibleProvider):
            raise HTTPException(status_code=503, detail="Velum is not configured")
        result = PlaygroundService(provider, policy_service).run(
            PlaygroundRunRequest(
                instruction=payload.prompt,
                mode="instruction",
                agents=[{"agent_id": "frontend-demo-agent", "role": "operations analyst"}],
                synthetic_data_confirmed=True,
            )
        )
        if not result.evaluations:
            raise HTTPException(status_code=422, detail="provider returned no proposals")
        evaluated = result.evaluations[0]
        decision = evaluated.decision
        proposal = evaluated.proposal
        translated = {
            DecisionOutcome.ALLOW: "PERMITIR",
            DecisionOutcome.REVIEW: "REVISAR",
            DecisionOutcome.DENY: "BLOQUEAR",
            DecisionOutcome.REROUTE: "BLOQUEAR",
        }[decision.outcome]
        return {
            "id": str(decision.decision_id),
            "tool": proposal.tool,
            "arguments": proposal.arguments,
            "decision": translated,
            "reason": decision.explanation,
            "status": "PENDIENTE" if translated == "REVISAR" else "EVALUADA",
            "created_at": decision.evaluated_at.isoformat(),
            "ai_explanation": proposal.rationale or None,
        }

    operation = {
        "read_inventory": "read",
        "update_inventory": "update",
        "delete_record": "delete",
        "read_customer_sensitive_data": "read",
        "export_payroll": "export",
    }.get(payload.tool or "", "unknown")
    decision = policy_service.evaluate(
        ActionRequest(
            agent_id="frontend-demo-agent",
            tool=payload.tool or "",
            operation=operation,
            arguments=payload.arguments,
        ),
        "frontend-operational-v1",
        "org-playground",
    )
    translated = {
        DecisionOutcome.ALLOW: "PERMITIR",
        DecisionOutcome.REVIEW: "REVISAR",
        DecisionOutcome.DENY: "BLOQUEAR",
        DecisionOutcome.REROUTE: "BLOQUEAR",
    }[decision.outcome]
    return {
        "id": str(decision.decision_id),
        "tool": payload.tool,
        "arguments": payload.arguments,
        "decision": translated,
        "reason": decision.explanation,
        "status": "PENDIENTE" if translated == "REVISAR" else "EVALUADA",
        "created_at": decision.evaluated_at.isoformat(),
        "ai_explanation": None,
    }


@app.post("/api/evaluate", tags=["frontend-demo"])
def frontend_evaluate(payload: FrontendEvaluationRequest) -> dict[str, object]:
    _require_local()
    item = _frontend_item(payload)
    with _frontend_audit_lock:
        _frontend_audit.insert(0, item)
    return item


@app.get("/api/summary", tags=["frontend-demo"])
def frontend_summary() -> dict[str, object]:
    _require_local()
    with _frontend_audit_lock:
        items = list(_frontend_audit)
    counts = {
        key: sum(item["decision"] == key for item in items)
        for key in ("PERMITIR", "REVISAR", "BLOQUEAR")
    }
    return {
        "total": len(items),
        "counts": counts,
        "pending_reviews": sum(item["status"] == "PENDIENTE" for item in items),
        "recent": items[:8],
    }


@app.get("/api/audit", tags=["frontend-demo"])
def frontend_audit(
    result: str = "TODOS", limit: int = Query(default=100, ge=1, le=1000)
) -> dict[str, object]:
    _require_local()
    with _frontend_audit_lock:
        items = list(_frontend_audit)
    if result != "TODOS":
        items = [item for item in items if item["decision"] == result]
    return {"items": items[:limit]}


@app.get("/api/approvals", tags=["frontend-demo"])
def frontend_approvals() -> dict[str, object]:
    _require_local()
    with _frontend_audit_lock:
        items = [item for item in _frontend_audit if item["status"] == "PENDIENTE"]
    return {"items": items}


@app.post("/api/audit/{decision_id}/review", tags=["frontend-demo"])
def frontend_review(
    decision_id: UUID, payload: FrontendReviewRequest
) -> dict[str, object]:
    _require_local()
    with _frontend_audit_lock:
        for item in _frontend_audit:
            if item["id"] == str(decision_id) and item["status"] == "PENDIENTE":
                item["status"] = payload.outcome
                return item
    raise HTTPException(status_code=404, detail="pending decision not found")


@app.get("/api/policies", tags=["frontend-demo"])
def frontend_policies() -> dict[str, object]:
    decisions = {
        "read_inventory": ("PERMITIR", "Lectura ficticia autorizada", []),
        "update_inventory": ("REVISAR", "Requiere supervisión humana", ["approval"]),
        "delete_record": ("BLOQUEAR", "Eliminación prohibida", []),
        "read_customer_sensitive_data": ("BLOQUEAR", "Datos sensibles restringidos", []),
        "export_payroll": ("BLOQUEAR", "Fuera de la lista autorizada", []),
    }
    return {
        "tools": {
            tool: {"decision": value[0], "description": value[1], "required": value[2]}
            for tool, value in decisions.items()
        }
    }


@app.get("/api/integration-status", tags=["frontend-demo"])
def frontend_integration_status() -> dict[str, object]:
    return {
        "configured": isinstance(PROVIDERS.get("velum"), OpenAICompatibleProvider),
        "model": settings.velum_model,
        "base_url": settings.velum_base_url,
    }


@app.get("/health", tags=["system"])
def health() -> dict[str, str]:
    return {"status": "ok", "environment": settings.environment}


@app.get("/", include_in_schema=False)
def dashboard() -> FileResponse:
    return FileResponse(static_directory / "index.html")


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


@app.get("/v1/providers/{provider_name}", tags=["providers"])
def provider_detail(provider_name: str) -> dict[str, object]:
    provider = PROVIDERS.get(provider_name)
    if provider is None:
        raise HTTPException(status_code=404, detail="provider not configured")
    return provider.health()


@app.get("/v1/playground/status", tags=["playground"])
def playground_status() -> dict[str, object]:
    _require_local()
    return {
        "configured": isinstance(PROVIDERS.get("velum"), OpenAICompatibleProvider),
        "model": settings.velum_model,
        "base_url": settings.velum_base_url,
        "sandbox": True,
        "tools_executed": False,
    }


@app.post(
    "/v1/playground/run",
    response_model=PlaygroundRunResponse,
    tags=["playground"],
)
def run_playground(payload: PlaygroundRunRequest) -> PlaygroundRunResponse:
    _require_local()
    provider = PROVIDERS.get("velum")
    if not isinstance(provider, OpenAICompatibleProvider):
        raise HTTPException(status_code=503, detail="Velum is not configured")
    try:
        return PlaygroundService(provider, policy_service).run(payload)
    except PlaygroundRejected as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ProviderError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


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
