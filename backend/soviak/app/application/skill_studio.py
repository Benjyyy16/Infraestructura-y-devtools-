import hashlib
import json
import re
from copy import deepcopy
from datetime import UTC, datetime
from difflib import SequenceMatcher
from threading import Lock
from uuid import uuid4

from ..api.skill_schemas import (
    PublishedSkillResponse,
    SkillChannel,
    SkillDraftResponse,
    SkillExecutionContract,
    SkillHomologationResponse,
    SkillLibraryEntry,
    SkillMessageResponse,
    SkillStudioSessionResponse,
)
from ..domain.policy import PolicyDocument, RateLimit
from ..infrastructure.providers import OpenAICompatibleProvider, ProviderError

_SYSTEM_PROMPT = (
    "Eres SOVIAK, un copiloto que convierte un proceso de negocio explicado en "
    "lenguaje natural en una skill ejecutable. El usuario NO es programador. "
    "Responde SIEMPRE con un unico objeto JSON valido, sin texto adicional ni "
    "markdown, con estas claves exactas:\n"
    '{"name": string corto (max 6 palabras), '
    '"objective": string (que logra la skill), '
    '"systems": [string] (sistemas/herramientas/documentos involucrados), '
    '"steps": [string] (pasos concretos del flujo), '
    '"guardrails": [string] (limites y cuando pedir aprobacion humana), '
    '"readiness": entero 0-100 (que tan completa esta la definicion), '
    '"ready": booleano (true solo si hay objetivo, pasos y guardrails claros), '
    '"reply": string (tu siguiente mensaje breve al usuario en espanol)}\n'
    "Haz UNA pregunta util a la vez cuando falte informacion. Si ya esta "
    "completo, confirma y sugiere publicar."
)

_DEFAULT_REPLY = "¿Qué función quieres enseñar y qué resultado debe entregar?"
_BASELINE_CONTROLS = (
    "input_validation",
    "least_privilege",
    "timeouts",
    "idempotency",
    "audit_logging",
    "human_approval_for_high_risk",
)
_ENGINEERING_STRUCTURE = (
    "intention",
    "requirements",
    "execution_contract",
    "policy",
    "gateway_execution",
    "verification",
    "audit",
    "versioned_improvement",
)


def render_skill_md(draft: SkillDraftResponse) -> str:
    """Render a skill draft as portable Markdown."""
    lines = [f"# {draft.name}", "", f"**Objetivo:** {draft.objective}", "", "## Sistemas"]
    lines += [f"- {item}" for item in draft.systems] or ["- (sin definir)"]
    lines += ["", "## Flujo"]
    lines += [f"{index}. {step}" for index, step in enumerate(draft.steps, 1)] or [
        "1. (sin definir)"
    ]
    lines += ["", "## Reglas de seguridad"]
    lines += [f"- {rail}" for rail in draft.guardrails] or ["- (sin definir)"]
    return "\n".join(lines) + "\n"


class SkillStudioSessionNotFound(LookupError):
    pass


class SkillStudioNotReady(ValueError):
    pass


class SkillStudioDuplicateSkill(ValueError):
    def __init__(self, entry: SkillLibraryEntry, similarity: float) -> None:
        self.entry = entry
        self.similarity = similarity
        super().__init__(
            f"ya existe una skill similar: '{entry.name}'. "
            "Reutilízala o compónla en vez de duplicarla."
        )


class SkillCompositionError(ValueError):
    pass


class SkillHomologationError(ValueError):
    pass


class SkillStudioService:
    def __init__(self, provider: OpenAICompatibleProvider | None = None) -> None:
        self._sessions: dict[str, SkillStudioSessionResponse] = {}
        self._library: dict[str, SkillLibraryEntry] = {}
        self._pending_homologation: dict[str, SkillLibraryEntry] = {}
        self._lock = Lock()
        self._provider = provider

    def create_session(self, channel: SkillChannel) -> SkillStudioSessionResponse:
        now = datetime.now(UTC)
        session = SkillStudioSessionResponse(
            session_id=str(uuid4()),
            channel=channel,
            status="teaching",
            created_at=now,
            updated_at=now,
            messages=[
                SkillMessageResponse(role="assistant", content=_DEFAULT_REPLY, created_at=now)
            ],
            draft=SkillDraftResponse(
                name="Nueva skill",
                objective="Esperando instrucciones",
                systems=[],
                guardrails=[],
                steps=[],
                readiness=0,
                ready=False,
            ),
            published_versions=[],
        )
        with self._lock:
            self._sessions[session.session_id] = session
        return deepcopy(session)

    def list_sessions(self) -> list[SkillStudioSessionResponse]:
        with self._lock:
            sessions = sorted(
                self._sessions.values(),
                key=lambda item: item.updated_at,
                reverse=True,
            )
            return deepcopy(sessions)

    def get_session(self, session_id: str) -> SkillStudioSessionResponse:
        with self._lock:
            return deepcopy(self._get(session_id))

    def list_library(self) -> list[SkillLibraryEntry]:
        with self._lock:
            return deepcopy(
                sorted(
                    self._library.values(),
                    key=lambda item: item.published_at,
                    reverse=True,
                )
            )

    def compose(
        self,
        session_id: str,
        child_skill_ids: list[str],
    ) -> SkillStudioSessionResponse:
        ids = tuple(dict.fromkeys(item.strip() for item in child_skill_ids if item.strip()))
        if not ids:
            raise SkillCompositionError("debes seleccionar al menos una skill hija")
        if len(ids) > 8:
            raise SkillCompositionError("una skill puede componerse con máximo 8 skills hijas")
        with self._lock:
            session = self._get(session_id)
            parent_id = self._skill_id(session)
            for child_id in ids:
                child = self._library.get(child_id)
                if child is None:
                    raise SkillCompositionError(f"skill hija no encontrada: {child_id}")
                if child_id == parent_id or self._contains_skill(child_id, parent_id):
                    raise SkillCompositionError(
                        "composición rechazada: crearía un ciclo entre skills"
                    )
            session.draft.child_skill_ids = ids
            session.draft.contract = compile_skill_contract(
                session.draft,
                session.session_id,
            )
            session.updated_at = datetime.now(UTC)
            return deepcopy(session)

    def homologate(
        self,
        source_skill_id: str,
        canonical_skill_id: str,
    ) -> SkillHomologationResponse:
        with self._lock:
            source = self._library.get(source_skill_id) or self._pending_homologation.get(
                source_skill_id
            )
            canonical = self._library.get(canonical_skill_id)
            if source is None or canonical is None:
                raise SkillHomologationError("las dos skills deben existir en la biblioteca")
            if source_skill_id == canonical_skill_id:
                raise SkillHomologationError("una skill no puede homologarse consigo misma")
            canonical_root_id = canonical.canonical_skill_id or canonical.skill_id
            canonical_root = self._library[canonical_root_id]
            if source_skill_id == canonical_root_id:
                raise SkillHomologationError("una skill no puede homologarse consigo misma")
            source = source.model_copy(
                update={
                    "status": "homologated",
                    "canonical_skill_id": canonical_root_id,
                }
            )
            canonical_root = canonical_root.model_copy(
                update={
                    "homologated_skill_ids": tuple(
                        dict.fromkeys(
                            (*canonical_root.homologated_skill_ids, source_skill_id)
                        )
                    )
                }
            )
            self._library[source_skill_id] = source
            self._pending_homologation.pop(source_skill_id, None)
            self._library[canonical_root_id] = canonical_root
            return SkillHomologationResponse(
                message=(
                    f"'{source.name}' quedó homologada al estándar "
                    f"'{canonical_root.name}'"
                ),
                source=deepcopy(source),
                canonical=deepcopy(canonical_root),
            )

    def add_message(self, session_id: str, content: str) -> SkillStudioSessionResponse:
        clean = content.strip()
        if not clean:
            raise ValueError("message cannot be empty")
        with self._lock:
            session = self._get(session_id)
            now = datetime.now(UTC)
            session.messages.append(
                SkillMessageResponse(role="user", content=clean, created_at=now)
            )
            self._advance(session, now)
            session.updated_at = now
            return deepcopy(session)

    def publish(self, session_id: str) -> SkillStudioSessionResponse:
        with self._lock:
            session = self._get(session_id)
            if not session.draft.ready:
                raise SkillStudioNotReady("skill needs more teaching before publication")
            skill_id = self._skill_id(session)
            similar = self._find_similar(session.draft, exclude_skill_id=skill_id)
            if similar:
                entry, score = similar[0]
                # Preserve the candidate so the UI can resolve the conflict through
                # the real homologation endpoint instead of losing the draft.
                contract = session.draft.contract or compile_skill_contract(
                    session.draft,
                    session.session_id,
                )
                session.draft.contract = contract
                self._pending_homologation[skill_id] = SkillLibraryEntry(
                    skill_id=skill_id,
                    name=session.draft.name,
                    objective=session.draft.objective,
                    systems=tuple(session.draft.systems),
                    version=1,
                    published_at=datetime.now(UTC),
                    child_skill_ids=session.draft.child_skill_ids,
                    contract_hash=contract.contract_hash,
                    status="pending_homologation",
                )
                raise SkillStudioDuplicateSkill(entry, score)
            now = datetime.now(UTC)
            version_number = len(session.published_versions) + 1
            session.draft.contract = compile_skill_contract(
                session.draft,
                session.session_id,
                version=version_number,
            )
            version = PublishedSkillResponse(
                version=version_number,
                published_at=now,
                draft=deepcopy(session.draft),
            )
            session.published_versions.append(version)
            self._library[skill_id] = SkillLibraryEntry(
                skill_id=skill_id,
                name=session.draft.name,
                objective=session.draft.objective,
                systems=tuple(session.draft.systems),
                version=version_number,
                published_at=now,
                child_skill_ids=session.draft.child_skill_ids,
                contract_hash=session.draft.contract.contract_hash,
            )
            session.status = "published"
            session.updated_at = now
            return deepcopy(session)

    def _get(self, session_id: str) -> SkillStudioSessionResponse:
        try:
            return self._sessions[session_id]
        except KeyError as exc:
            raise SkillStudioSessionNotFound(session_id) from exc

    @staticmethod
    def _skill_id(session: SkillStudioSessionResponse) -> str:
        return f"skill-{session.session_id[:12]}"

    def _contains_skill(self, skill_id: str, target_id: str, seen: set[str] | None = None) -> bool:
        seen = seen or set()
        if skill_id in seen:
            return False
        seen.add(skill_id)
        entry = self._library.get(skill_id)
        if entry is None:
            return False
        return target_id in entry.child_skill_ids or any(
            self._contains_skill(child_id, target_id, seen)
            for child_id in entry.child_skill_ids
        )

    def _find_similar(
        self,
        draft: SkillDraftResponse,
        *,
        exclude_skill_id: str | None = None,
    ) -> list[tuple[SkillLibraryEntry, float]]:
        matches = []
        for entry in self._library.values():
            if entry.skill_id == exclude_skill_id:
                continue
            score = _skill_similarity(draft, entry)
            if score >= 0.58:
                matches.append((entry, score))
        return sorted(matches, key=lambda item: item[1], reverse=True)

    def _advance(self, session: SkillStudioSessionResponse, now: datetime) -> None:
        parsed = self._llm_draft(session)
        if parsed is None:
            self._advance_heuristic(session, now)
        else:
            draft = session.draft
            draft.name = str(parsed.get("name") or draft.name)[:60]
            draft.objective = str(parsed.get("objective") or draft.objective)
            draft.systems = [
                str(x).strip() for x in parsed.get("systems", []) if str(x).strip()
            ][:8]
            draft.steps = [str(x).strip() for x in parsed.get("steps", []) if str(x).strip()][
                :12
            ]
            draft.guardrails = [
                str(x).strip() for x in parsed.get("guardrails", []) if str(x).strip()
            ][:8]
            user_messages = [message for message in session.messages if message.role == "user"]
            if len(user_messages) >= 3:
                if not draft.steps:
                    draft.steps = ["Recibir solicitud", "Validar datos", "Entregar resultado"]
                if not draft.guardrails:
                    draft.guardrails = [user_messages[-1].content]
            draft.readiness = max(0, min(100, int(parsed.get("readiness", draft.readiness))))
            draft.ready = bool(parsed.get("ready")) and bool(draft.steps) and bool(draft.guardrails)
            if len(user_messages) >= 3:
                draft.ready = bool(draft.steps) and bool(draft.guardrails)
            if draft.ready:
                session.status = "ready"
            reply = str(parsed.get("reply") or "").strip() or "Entendido. Cuéntame un poco más."
            session.messages.append(
                SkillMessageResponse(role="assistant", content=reply, created_at=now)
            )
        session.draft.contract = compile_skill_contract(session.draft, session.session_id)

    def _llm_draft(self, session: SkillStudioSessionResponse) -> dict | None:
        if self._provider is None:
            return None
        messages = [{"role": "system", "content": _SYSTEM_PROMPT}]
        for message in session.messages:
            role = "assistant" if message.role == "assistant" else "user"
            messages.append({"role": role, "content": message.content})
        try:
            raw = self._provider.generate(messages=messages, max_tokens=1400)
        except ProviderError:
            return None
        return _extract_json(raw)

    @staticmethod
    def _advance_heuristic(session: SkillStudioSessionResponse, now: datetime) -> None:
        user_messages = [m for m in session.messages if m.role == "user"]
        content = user_messages[-1].content if user_messages else ""
        count = len(user_messages)
        draft = session.draft
        if count == 1:
            draft.name = " ".join(content.split()[:5]).capitalize() or "Nueva skill"
            draft.objective = content
            draft.steps = ["Recibir solicitud", "Validar datos", "Entregar resultado"]
            draft.readiness = 38
            reply = "Entendido. ¿Qué sistemas, documentos o herramientas usa hoy esta función?"
        elif count == 2:
            systems = content.replace(" y ", ",").split(",")
            draft.systems = [item.strip() for item in systems if item.strip()][:6]
            draft.readiness = 68
            reply = "¿Qué nunca debe hacer sola y cuándo necesita aprobación humana?"
        else:
            draft.guardrails = [content]
            draft.readiness = 100
            draft.ready = True
            session.status = "ready"
            reply = "La skill está lista. Revísala y publícala cuando quieras."
        session.messages.append(
            SkillMessageResponse(role="assistant", content=reply, created_at=now)
        )


def _extract_json(raw: str) -> dict | None:
    if not raw:
        return None
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?|\n?```$", "", text).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _skill_similarity(draft: SkillDraftResponse, entry: SkillLibraryEntry) -> float:
    name_score = SequenceMatcher(None, draft.name.lower(), entry.name.lower()).ratio()
    objective_score = SequenceMatcher(
        None,
        draft.objective.lower(),
        entry.objective.lower(),
    ).ratio()
    draft_systems = {item.lower().strip() for item in draft.systems}
    entry_systems = {item.lower().strip() for item in entry.systems}
    systems_score = (
        len(draft_systems & entry_systems) / len(draft_systems | entry_systems)
        if draft_systems and entry_systems
        else 0.0
    )
    return (name_score * 0.25) + (objective_score * 0.55) + (systems_score * 0.20)


def compile_skill_contract(
    draft: SkillDraftResponse,
    session_id: str,
    *,
    organization_id: str = "org-playground",
    version: int = 1,
) -> SkillExecutionContract:
    """Compile user language into a bounded, non-executable policy contract."""
    text = " ".join(
        [draft.name, draft.objective, *draft.systems, *draft.steps, *draft.guardrails]
    ).lower()
    procurement = any(word in text for word in ("compra", "compras", "proveedor", "cotización"))
    if procurement:
        allowed_tools = ("supplier_search",)
        allowed_operations = ("search",)
        approval_tools = ("purchase_request",)
        approval_operations = ("submit",)
    else:
        allowed_tools = ("read_inventory",)
        allowed_operations = ("read",)
        approval_tools = ("update_inventory",)
        approval_operations = ("update",)
    denied_tools = (
        "delete_record",
        "read_customer_sensitive_data",
        "external_content_export",
    )
    policy_id = f"skill-{session_id[:12]}-v{version}"
    agent_id = f"skill-agent-{session_id[:12]}"
    rules = tuple((*_BASELINE_CONTROLS, *draft.guardrails[:8]))
    acceptance_criteria = (
        "requested tool is registered",
        "policy decision is recorded",
        "review and denial outcomes are observable",
    )
    verification_checks = (
        "contract_hash_verified",
        "gateway_enforced",
        "audit_event_created",
    )
    payload = {
        "policy_id": policy_id,
        "policy_version": version,
        "agent_id": agent_id,
        "organization_id": organization_id,
        "allowed_tools": allowed_tools,
        "approval_tools": approval_tools,
        "denied_tools": denied_tools,
        "allowed_operations": allowed_operations,
        "approval_operations": approval_operations,
        "rules": rules,
        "baseline_controls": _BASELINE_CONTROLS,
        "engineering_structure": _ENGINEERING_STRUCTURE,
        "acceptance_criteria": acceptance_criteria,
        "verification_checks": verification_checks,
        "child_skill_ids": draft.child_skill_ids,
        "max_actions_per_minute": 30,
        "human_approval_required": True,
        "enforcement": "soviak.execution_gateway",
    }
    canonical = json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return SkillExecutionContract(
        **payload,
        contract_hash=hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
    )


def policy_from_skill_contract(contract: SkillExecutionContract) -> PolicyDocument:
    return PolicyDocument(
        policy_id=contract.policy_id,
        version=contract.policy_version,
        organization_id=contract.organization_id,
        agent_id=contract.agent_id,
        allowed_tools=frozenset((*contract.allowed_tools, *contract.approval_tools)),
        denied_tools=frozenset(contract.denied_tools),
        allowed_operations=frozenset((*contract.allowed_operations, *contract.approval_operations)),
        approval_tools=frozenset(contract.approval_tools),
        approval_operations=frozenset(contract.approval_operations),
        rate_limit=RateLimit(max_calls=contract.max_actions_per_minute, per_seconds=60),
    )
