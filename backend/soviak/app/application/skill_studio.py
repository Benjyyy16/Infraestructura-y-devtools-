import json
import re
from copy import deepcopy
from datetime import UTC, datetime
from threading import Lock
from uuid import uuid4

from ..api.skill_schemas import (
    PublishedSkillResponse,
    SkillChannel,
    SkillDraftResponse,
    SkillMessageResponse,
    SkillStudioSessionResponse,
)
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


class SkillStudioSessionNotFound(LookupError):
    pass


class SkillStudioNotReady(ValueError):
    pass


class SkillStudioService:
    def __init__(self, provider: OpenAICompatibleProvider | None = None) -> None:
        self._sessions: dict[str, SkillStudioSessionResponse] = {}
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
            now = datetime.now(UTC)
            version = PublishedSkillResponse(
                version=len(session.published_versions) + 1,
                published_at=now,
                draft=deepcopy(session.draft),
            )
            session.published_versions.append(version)
            session.status = "published"
            session.updated_at = now
            return deepcopy(session)

    def _get(self, session_id: str) -> SkillStudioSessionResponse:
        try:
            return self._sessions[session_id]
        except KeyError as exc:
            raise SkillStudioSessionNotFound(session_id) from exc

    def _advance(self, session: SkillStudioSessionResponse, now: datetime) -> None:
        parsed = self._llm_draft(session)
        if parsed is None:
            self._advance_heuristic(session, now)
            return
        draft = session.draft
        draft.name = str(parsed.get("name") or draft.name)[:60]
        draft.objective = str(parsed.get("objective") or draft.objective)
        draft.systems = [str(x).strip() for x in parsed.get("systems", []) if str(x).strip()][:8]
        draft.steps = [str(x).strip() for x in parsed.get("steps", []) if str(x).strip()][:12]
        draft.guardrails = [
            str(x).strip() for x in parsed.get("guardrails", []) if str(x).strip()
        ][:8]
        draft.readiness = max(0, min(100, int(parsed.get("readiness", draft.readiness))))
        draft.ready = bool(parsed.get("ready")) and bool(draft.steps) and bool(draft.guardrails)
        if draft.ready:
            session.status = "ready"
        reply = str(parsed.get("reply") or "").strip() or "Entendido. Cuéntame un poco más."
        session.messages.append(
            SkillMessageResponse(role="assistant", content=reply, created_at=now)
        )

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
