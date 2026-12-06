import pytest
from soviak.app.api.skill_schemas import SkillChannel
from soviak.app.application.skill_studio import (
    SkillStudioNotReady,
    SkillStudioService,
    SkillStudioSessionNotFound,
)


def test_new_session_starts_with_empty_draft() -> None:
    service = SkillStudioService()
    session = service.create_session(SkillChannel.WHATSAPP)
    assert session.channel == SkillChannel.WHATSAPP
    assert session.draft.readiness == 0
    assert session.messages[0].role == "assistant"


def test_conversation_builds_ready_skill() -> None:
    service = SkillStudioService()
    session = service.create_session(SkillChannel.WEB)
    session = service.add_message(
        session.session_id,
        "Revisar solicitudes de mantenimiento cada mañana",
    )
    session = service.add_message(session.session_id, "SAP, correo y manuales internos")
    session = service.add_message(session.session_id, "Pedir aprobación antes de cerrar una orden")
    assert session.draft.ready is True
    assert session.draft.readiness == 100
    assert "SAP" in session.draft.systems


def test_publish_requires_ready_skill_and_preserves_version() -> None:
    service = SkillStudioService()
    session = service.create_session(SkillChannel.VOICE)
    with pytest.raises(SkillStudioNotReady):
        service.publish(session.session_id)
    for message in ("Crear reporte de turno", "ERP", "Aprobar cambios de producción"):
        session = service.add_message(session.session_id, message)
    published = service.publish(session.session_id)
    original_objective = published.published_versions[0].draft.objective
    updated = service.add_message(session.session_id, "Nunca borrar información")
    assert updated.published_versions[0].draft.objective == original_objective


def test_missing_session_raises_not_found() -> None:
    service = SkillStudioService()
    with pytest.raises(SkillStudioSessionNotFound):
        service.add_message("missing", "hello")
