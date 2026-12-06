from pathlib import Path

from soviak.app.api.skill_schemas import SkillDraftResponse
from soviak.app.application.skill_studio import SkillStudioService
from soviak.app.application.whatsapp import WhatsAppSkillBridge, render_skill_md


class FakeTwilio:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    def fetch_media(self, media_url):  # pragma: no cover - text path only
        return b"audio", "audio/ogg"

    def send_message(self, *, to, body, media_url=None):
        self.sent.append({"to": to, "body": body, "media_url": media_url})


class FakeWhisper:
    def transcribe(self, audio, *, filename="a.ogg", content_type="audio/ogg", language=None):
        return "transcripción de audio"


def _bridge(tmp_path: Path) -> tuple[WhatsAppSkillBridge, FakeTwilio]:
    twilio = FakeTwilio()
    bridge = WhatsAppSkillBridge(
        studio=SkillStudioService(),  # no LLM -> deterministic heuristic
        twilio=twilio,
        whisper=FakeWhisper(),
        voice_provider=None,
        voice_dir=tmp_path / "voice",
    )
    return bridge, twilio


def test_text_conversation_reaches_ready_and_sends_md(tmp_path: Path) -> None:
    bridge, twilio = _bridge(tmp_path)
    phone = "whatsapp:+51927684674"
    assert (
        bridge.handle_inbound(
            from_number=phone, body="Validar facturas", media_url=None, public_base_url="https://x"
        )
        == "teaching"
    )
    assert (
        bridge.handle_inbound(
            from_number=phone, body="ERP y correo", media_url=None, public_base_url="https://x"
        )
        == "teaching"
    )
    result = bridge.handle_inbound(
        from_number=phone,
        body="Nunca pagar sin aprobación",
        media_url=None,
        public_base_url="https://x",
    )
    assert result == "ready"
    assert "# " in twilio.sent[-1]["body"]
    assert "## Flujo" in twilio.sent[-1]["body"]


def test_empty_message_prompts_user(tmp_path: Path) -> None:
    bridge, twilio = _bridge(tmp_path)
    assert (
        bridge.handle_inbound(
            from_number="whatsapp:+1", body="", media_url=None, public_base_url="https://x"
        )
        == "empty"
    )
    assert twilio.sent


def test_render_skill_md_has_sections() -> None:
    md = render_skill_md(
        SkillDraftResponse(
            name="Validación facturas",
            objective="Pagar solo con OC",
            systems=["ERP"],
            guardrails=["No pagar sin OC"],
            steps=["Recibir", "Validar"],
            readiness=100,
            ready=True,
        )
    )
    assert "# Validación facturas" in md
    assert "## Sistemas" in md
    assert "1. Recibir" in md
