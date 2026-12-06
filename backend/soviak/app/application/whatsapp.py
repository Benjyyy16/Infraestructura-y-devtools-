from __future__ import annotations

import base64
from pathlib import Path
from threading import Lock
from uuid import uuid4

from ..api.skill_schemas import SkillDraftResponse, SkillStudioSessionResponse
from ..infrastructure.providers import Provider, ProviderError
from ..infrastructure.transcription import TranscriptionError, WhisperClient
from ..infrastructure.twilio_client import TwilioError, TwilioWhatsApp
from .skill_studio import SkillStudioService


def render_skill_md(draft: SkillDraftResponse) -> str:
    lines = [f"# {draft.name}", "", f"**Objetivo:** {draft.objective}", ""]
    lines.append("## Sistemas")
    lines += [f"- {item}" for item in draft.systems] or ["- (sin definir)"]
    lines += ["", "## Flujo"]
    flow = [f"{index}. {step}" for index, step in enumerate(draft.steps, 1)]
    lines += flow or ["1. (sin definir)"]
    lines += ["", "## Reglas de seguridad"]
    lines += [f"- {rail}" for rail in draft.guardrails] or ["- (sin definir)"]
    return "\n".join(lines) + "\n"


def _voice_summary(draft: SkillDraftResponse) -> str:
    guardrail = draft.guardrails[0] if draft.guardrails else "con aprobación humana"
    return (
        f"Tu skill {draft.name} está lista. {draft.objective} "
        f"Regla principal: {guardrail}."
    )[:480]


class WhatsAppSkillBridge:
    """Turns an inbound WhatsApp voice note into a published skill + spoken reply."""

    def __init__(
        self,
        *,
        studio: SkillStudioService,
        twilio: TwilioWhatsApp,
        whisper: WhisperClient,
        voice_provider: Provider | None,
        voice_dir: Path,
    ) -> None:
        self._studio = studio
        self._twilio = twilio
        self._whisper = whisper
        self._voice = voice_provider
        self._voice_dir = voice_dir
        self._sessions: dict[str, str] = {}
        self._lock = Lock()

    def _session_for(self, phone: str) -> str:
        with self._lock:
            session_id = self._sessions.get(phone)
            if session_id is None:
                session_id = self._studio.create_session("whatsapp").session_id
                self._sessions[phone] = session_id
            return session_id

    def _save_voice(self, text: str) -> str | None:
        if self._voice is None:
            return None
        try:
            result = self._voice.execute(
                "synthesize", {"text": text, "classification": "internal"}
            )
            audio = base64.b64decode(result["audio_base64"])
        except (ProviderError, KeyError, ValueError, TypeError):
            return None
        self._voice_dir.mkdir(parents=True, exist_ok=True)
        name = f"{uuid4().hex}.mp3"
        (self._voice_dir / name).write_bytes(audio)
        return name

    def handle_inbound(
        self,
        *,
        from_number: str,
        body: str,
        media_url: str | None,
        public_base_url: str,
    ) -> tuple[str, str | None]:
        """Process an inbound message and return (reply_text, media_url).

        The caller replies via TwiML so free-form text works on Twilio trial
        accounts (the REST API requires approved templates there).
        """
        text = (body or "").strip()
        if media_url:
            try:
                audio, content_type = self._twilio.fetch_media(media_url)
                text = self._whisper.transcribe(audio, content_type=content_type, language="es")
            except (TwilioError, TranscriptionError):
                return "No pude procesar el audio. Intenta de nuevo.", None
        if not text:
            return "Envíame un audio o texto describiendo el proceso.", None

        session_id = self._session_for(from_number)
        session: SkillStudioSessionResponse = self._studio.add_message(session_id, text)
        assistant = next(
            (m.content for m in reversed(session.messages) if m.role == "assistant"), ""
        )

        if not session.draft.ready:
            return assistant, None

        md = render_skill_md(session.draft)
        voice_name = self._save_voice(_voice_summary(session.draft))
        media = f"{public_base_url.rstrip('/')}/static/voice/{voice_name}" if voice_name else None
        return f"{assistant}\n\n{md}", media

    def _reply(self, to: str, body: str, media_url: str | None) -> None:
        try:
            self._twilio.send_message(to=to, body=body, media_url=media_url)
        except TwilioError:
            pass
