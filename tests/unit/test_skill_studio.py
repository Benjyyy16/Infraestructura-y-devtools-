import pytest
from soviak.app.api.skill_schemas import SkillChannel
from soviak.app.application.skill_studio import (
    SkillCompositionError,
    SkillStudioDuplicateSkill,
    SkillStudioNotReady,
    SkillStudioService,
    SkillStudioSessionNotFound,
    compile_skill_contract,
    policy_from_skill_contract,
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


def test_published_contract_inherits_operational_baseline() -> None:
    service = SkillStudioService()
    session = service.create_session(SkillChannel.WEB)
    for message in ("Actualizar inventario", "ERP", "Aprobar cambios críticos"):
        session = service.add_message(session.session_id, message)

    contract = compile_skill_contract(session.draft, session.session_id)
    policy = policy_from_skill_contract(contract)

    assert "least_privilege" in contract.baseline_controls
    assert "audit_logging" in contract.rules
    assert contract.engineering_structure[0] == "intention"
    assert "gateway_enforced" in contract.verification_checks
    assert "policy decision is recorded" in contract.acceptance_criteria
    assert contract.human_approval_required is True
    assert policy.rate_limit is not None
    assert policy.rate_limit.max_calls == 30
    assert "update_inventory" in policy.approval_tools


def _publish_ready(service: SkillStudioService, messages: tuple[str, str, str]):
    session = service.create_session(SkillChannel.WEB)
    for message in messages:
        session = service.add_message(session.session_id, message)
    return service.publish(session.session_id)


def test_published_skill_enters_internal_library_and_duplicates_are_recommended() -> None:
    service = SkillStudioService()
    first = _publish_ready(
        service,
        ("Preparar el relevo de turno", "SAP, WhatsApp", "Pedir aprobación para incidentes"),
    )

    assert len(service.list_library()) == 1
    duplicate = service.create_session(SkillChannel.WEB)
    for message in (
        "Preparar el relevo de turno",
        "SAP, WhatsApp",
        "Pedir aprobación para incidentes",
    ):
        duplicate = service.add_message(duplicate.session_id, message)

    with pytest.raises(SkillStudioDuplicateSkill) as error:
        service.publish(duplicate.session_id)

    assert first.published_versions[0].draft.name in str(error.value)
    assert "Reutilízala" in str(error.value)
    assert len(service.list_library()) == 1


def test_skill_composition_is_saved_in_contract_and_cycles_are_rejected() -> None:
    service = SkillStudioService()
    child = _publish_ready(
        service,
        ("Validar proveedor", "ERP", "Nunca aprobar sin revisión humana"),
    )
    child_skill_id = service.list_library()[0].skill_id
    parent = service.create_session(SkillChannel.WEB)
    for message in ("Orquestar compras", "ERP", "Pedir aprobación antes de comprar"):
        parent = service.add_message(parent.session_id, message)

    parent = service.compose(parent.session_id, [child_skill_id])
    assert parent.draft.child_skill_ids == (child_skill_id,)
    parent = service.publish(parent.session_id)
    assert parent.published_versions[0].draft.contract.child_skill_ids == (child_skill_id,)

    with pytest.raises(SkillCompositionError, match="ciclo"):
        service.compose(child.session_id, [f"skill-{parent.session_id[:12]}"])


def test_homologation_marks_alias_and_keeps_canonical_standard() -> None:
    service = SkillStudioService()
    canonical = _publish_ready(
        service,
        ("Aprobar compras corporativas", "ERP", "Revisión humana obligatoria"),
    )
    alias = _publish_ready(
        service,
        ("Validar proveedores nuevos", "ERP", "Revisión humana obligatoria"),
    )
    entries = {entry.skill_id: entry for entry in service.list_library()}
    canonical_id = f"skill-{canonical.session_id[:12]}"
    alias_id = f"skill-{alias.session_id[:12]}"

    result = service.homologate(alias_id, canonical_id)

    assert result.source.status == "homologated"
    assert result.source.canonical_skill_id == canonical_id
    assert alias_id in result.canonical.homologated_skill_ids
    assert entries[canonical_id].status == "canonical"
