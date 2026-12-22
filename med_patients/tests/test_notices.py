"""Notices to the patient (#293): what a job or a consumer reads and records, with no actor.

``clinic.as_system`` is the context a job or an event consumer of an app runs in: ``actor=None``
in the organization's tenant. Each method decides there what may leave about the patient.
"""

from datetime import date

import pytest

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound, Unavailable
from skeleton.service_api.audit import AuditLogService
from skeleton.testing.applications import activate_app, open_app
from skeleton.testing.events import capture_events
from skeleton.testing.jobs import run_pending_jobs
from skeleton.testing.service_api import assert_rejects_other_actor, assert_unavailable_when_disabled

from ..extension import isolated_registries
from ..service_api import (
    CONTACT_REASONS,
    CoverageInput,
    GuardianInput,
    NoticeResult,
    PatientService,
    register_notice_sender,
)
from .helpers import new_patient, setup_registry

PURPOSE = "med_patients.contact"


@pytest.fixture
def ready(clinic):
    setup_registry(clinic)
    setup_registry(clinic, clinic.b)
    return clinic


def service():
    return PatientService()


def grant(clinic, patient, side=None):
    side = side or clinic.a
    with clinic.as_user(side.reception, side.organization) as actor:
        return service().grant_consent(
            actor=actor,
            patient_id=patient.sysid,
            purpose=PURPOSE,
            collected_via="paper",
            idempotency_key=f"grant-{patient.sysid}",
        )


def contact(clinic, patient, organization=None, purpose=PURPOSE):
    with clinic.as_system(organization) as actor:
        return service().contact_for(actor=actor, patient_id=patient.sysid, purpose=purpose)


def send(actor, patient, text="Aviso de teste", key="example:notice"):
    return service().send_notice(actor=actor, patient_id=patient.sysid, purpose=PURPOSE, text=text, idempotency_key=key)


def test_send_notice_queues_one_private_email_and_rechecks_consent(ready, mailoutbox, caplog):
    address = "notice-recipient@example.test"
    patient = new_patient(ready, email=address, contact_preference="email")
    grant(ready, patient)
    link = "https://example.test/receita/aviso-confidencial"
    text = f"Acesse a receita em {link}"
    caplog.clear()
    with capture_events() as events:
        with ready.as_user(ready.a.reception) as actor:
            result = send(actor, patient, text)
            assert result == NoticeResult(True)
        with ready.as_system() as actor:
            assert send(actor, patient, text) == NoticeResult(True, duplicate=True)
            with pytest.raises(Conflict) as mismatch:
                send(actor, patient, "Conteúdo alterado")
            assert mismatch.value.code == "idempotency_mismatch"
        assert not mailoutbox
        run_pending_jobs()
    assert [(message.to, message.body) for message in mailoutbox] == [([address], text)]
    with ready.as_user(ready.a.admin) as admin:
        audit = AuditLogService().events(actor=admin).items
    assert not events
    visible = repr((result, audit, [record.__dict__ for record in caplog.records]))
    assert link not in visible and address not in visible
    with ready.as_system() as actor:
        service().revoke_consent_by_patient(actor=actor, patient_id=patient.sysid, purpose=PURPOSE)
        assert send(actor, patient, text) == NoticeResult(False, "no_consent")


def test_send_notice_refuses_without_falling_back_or_sending(ready, mailoutbox):
    minor = new_patient(ready, birth_date=date(2020, 1, 1), contact_preference="email", email="minor@example.test")
    missing = new_patient(ready, contact_preference="email", phone="61999990002")
    disabled = new_patient(ready, contact_preference="phone", phone="61999990003", email="no@example.test")
    for patient in (minor, missing, disabled):
        grant(ready, patient)
    with ready.as_user(ready.a.reception) as actor:
        assert send(actor, minor) == NoticeResult(False, "guardian_required")
        assert send(actor, missing) == NoticeResult(False, "no_channel")
        assert send(actor, disabled) == NoticeResult(False, "no_sender")
        assert_rejects_other_actor(lambda: send(ready.a.admin, minor))
        for key, text in (("", "a"), ("  ", "a"), ("k" * 201, "a"), ("k", " "), ("k", "a" * 100_001)):
            with pytest.raises(InvalidInput):
                send(actor, minor, text, key)
    with ready.as_user(ready.b.admin, ready.org_b) as actor, pytest.raises(NotFound):
        send(actor, minor)
    with ready.as_system(ready.org_b) as actor, pytest.raises(NotFound):
        send(actor, minor)
    assert_unavailable_when_disabled(
        ready.caller(lambda actor: send(actor, minor), ready.a.reception),
        disabled=lambda: ready.app_disabled("med_patients"),
    )
    run_pending_jobs()
    assert not mailoutbox


def test_notice_sender_registration_and_private_failure(ready, caplog):
    patient = new_patient(ready, contact_preference="phone", phone="61999990003")
    grant(ready, patient)

    def broken(**kwargs):
        raise RuntimeError(kwargs["destination"], kwargs["text"])

    with isolated_registries():
        with pytest.raises(ValueError):
            register_notice_sender("other", broken)
        with pytest.raises(TypeError):
            register_notice_sender("phone", None)
        register_notice_sender("phone", broken)
        register_notice_sender("phone", broken)
        with pytest.raises(ValueError):
            register_notice_sender("phone", lambda **kwargs: "queued")
        caplog.clear()
        with ready.as_system() as actor, pytest.raises(Unavailable) as error:
            send(actor, patient, "sigiloso")
        assert error.value.code == "notice_sender_failed"
        visible = repr((error.value, [record.__dict__ for record in caplog.records]))
        assert "sigiloso" not in visible and "61999990003" not in visible
        open_app("med_example")
        activate_app("med_example", ready.org_a.pk)
        with ready.as_user(ready.a.reception) as actor, pytest.raises(Unavailable) as ambiguous:
            send(actor, patient)
        assert ambiguous.value.code == "ambiguous_notice_sender"


def test_contact_for_gives_the_preferred_channel_only_with_consent(ready):
    """Acceptance (#294): without consent nothing leaves; with it, the preferred channel and its contact."""
    patient = new_patient(
        ready,
        full_name="Maria Aparecida da Silva",
        social_name="Cida Silva",
        phone="61999990000",
        email="cida@example.test",
        contact_preference="whatsapp",
    )
    refused = contact(ready, patient)
    assert (refused.allowed, refused.reason, refused.phone, refused.email, refused.first_name) == (
        False,
        "no_consent",
        "",
        "",
        "",
    )
    grant(ready, patient)
    found = contact(ready, patient)
    assert (found.allowed, found.reason, found.channel, found.phone, found.email, found.first_name) == (
        True,
        "",
        "whatsapp",
        "61999990000",
        "",
        "Cida",
    )


def test_contact_for_by_email_and_without_a_contact_of_the_channel(ready):
    by_email = new_patient(ready, full_name="Ana Souza", email="ana@example.test", contact_preference="email")
    no_phone = new_patient(ready, full_name="Bia Souza", email="bia@example.test", contact_preference="phone")
    nothing = new_patient(ready, full_name="Caio Souza", phone="61999990001", contact_preference="none")
    for patient in (by_email, no_phone, nothing):
        grant(ready, patient)
    found = contact(ready, by_email)
    assert (found.allowed, found.channel, found.email, found.phone) == (True, "email", "ana@example.test", "")
    assert contact(ready, no_phone).reason == "no_channel"
    assert contact(ready, nothing).reason == "no_channel"


def test_contact_for_refuses_restricted_deceased_anonymized_and_minor_without_guardian(ready, subtests):
    """Negative (#294): each reason of its own, with no contact."""
    patients = {
        reason: new_patient(ready, full_name=f"Paciente {reason}", phone="61999990002")
        for reason in ("restricted", "deceased", "anonymized")
    }
    minor = new_patient(ready, full_name="Pedro Menor", phone="61999990003", birth_date=date(2020, 1, 1))
    for patient in (*patients.values(), minor):
        grant(ready, patient)
    with ready.as_user(ready.a.admin) as admin:
        service().restrict_processing(
            actor=admin, patient_id=patients["restricted"].sysid, restricted=True, expected_revision=1
        )
        service().set_status(
            actor=admin,
            patient_id=patients["deceased"].sysid,
            status="deceased",
            deceased_on=date(2026, 1, 2),
            expected_revision=1,
        )
        service().anonymize(actor=admin, patient_id=patients["anonymized"].sysid, expected_revision=1)
    for reason, patient in patients.items():
        with subtests.test(reason=reason):
            found = contact(ready, patient)
            assert (found.allowed, found.reason, found.phone, found.first_name) == (False, reason, "", "")
    with subtests.test(reason="guardian_required"):
        assert contact(ready, minor).reason == "guardian_required"
        with ready.as_user(ready.a.reception) as actor:
            service().add_guardian(
                actor=actor,
                patient_id=minor.sysid,
                data=GuardianInput(name="Ana Menor", relationship="mother", is_legal_representative=True),
            )
        assert contact(ready, minor).allowed is True
    assert set(CONTACT_REASONS) >= {*patients, "guardian_required", "no_consent", "no_channel"}


def test_contact_for_refuses_an_unknown_purpose_and_another_organization(ready):
    patient = new_patient(ready, phone="61999990004")
    with pytest.raises(InvalidInput):
        contact(ready, patient, purpose="med_patients.unknown")
    with pytest.raises(NotFound):
        contact(ready, patient, organization=ready.b.organization)


def test_contact_for_with_an_actor_needs_the_read_of_the_patient(ready):
    patient = new_patient(ready, phone="61999990005")
    grant(ready, patient)
    with ready.as_user(ready.a.reception) as actor:
        assert service().contact_for(actor=actor, patient_id=patient.sysid, purpose=PURPOSE).allowed is True
    with ready.as_user(ready.b.reception, ready.b.organization) as actor, pytest.raises(NotFound):
        service().contact_for(actor=actor, patient_id=patient.sysid, purpose=PURPOSE)


def test_the_patient_grants_and_revokes_by_link(ready):
    """Acceptance (#300): collected by link, idempotent, shown in the history, and the next contact refused."""
    patient = new_patient(ready, phone="61999990006")
    with ready.as_system() as actor, capture_events() as events:
        granted = service().grant_consent_by_patient(
            actor=actor, patient_id=patient.sysid, purpose=PURPOSE, term_version="campanhas-v1"
        )
        again = service().grant_consent_by_patient(actor=actor, patient_id=patient.sysid, purpose=PURPOSE)
    assert granted.sysid == again.sysid and granted.collected_via == "link"
    assert [dict(event.data)["status"] for event in events] == ["granted"]
    assert contact(ready, patient).allowed is True
    with ready.as_system() as actor:
        revoked = service().revoke_consent_by_patient(actor=actor, patient_id=patient.sysid, purpose=PURPOSE)
        with pytest.raises(Conflict) as error:
            service().revoke_consent_by_patient(actor=actor, patient_id=patient.sysid, purpose=PURPOSE)
    assert error.value.code == "not_granted"
    assert revoked.status == "revoked" and revoked.revoked_at is not None
    assert contact(ready, patient).reason == "no_consent"
    with ready.as_user(ready.a.reception) as actor:
        history = service().consents(actor=actor, patient_id=patient.sysid)
    assert [(row.collected_via, row.status) for row in history] == [("link", "revoked")]


def test_by_patient_methods_refuse_a_person_unknown_purpose_and_anonymized(ready, subtests):
    patient = new_patient(ready, phone="61999990007")
    with subtests.test("a person"), ready.as_user(ready.a.admin) as admin:
        with pytest.raises(Forbidden):
            service().grant_consent_by_patient(actor=admin, patient_id=patient.sysid, purpose=PURPOSE)
        with pytest.raises(Forbidden):
            service().revoke_consent_by_patient(actor=admin, patient_id=patient.sysid, purpose=PURPOSE)
    with subtests.test("unknown purpose"), ready.as_system() as actor, pytest.raises(InvalidInput):
        service().grant_consent_by_patient(actor=actor, patient_id=patient.sysid, purpose="med_patients.nope")
    with subtests.test("another organization"), ready.as_system(ready.b.organization) as actor:
        with pytest.raises(NotFound):
            service().grant_consent_by_patient(actor=actor, patient_id=patient.sysid, purpose=PURPOSE)
    with subtests.test("anonymized"):
        with ready.as_user(ready.a.admin) as admin:
            service().anonymize(actor=admin, patient_id=patient.sysid, expected_revision=1)
        with ready.as_system() as actor:
            with pytest.raises(Conflict) as error:
                service().grant_consent_by_patient(actor=actor, patient_id=patient.sysid, purpose=PURPOSE)
            assert error.value.code == "anonymized"
            with pytest.raises(Conflict) as error:
                service().revoke_consent_by_patient(actor=actor, patient_id=patient.sysid, purpose=PURPOSE)
            assert error.value.code == "anonymized"


def test_the_staff_never_records_a_consent_as_by_link(ready):
    patient = new_patient(ready)
    with ready.as_user(ready.a.reception) as actor, pytest.raises(InvalidInput):
        service().grant_consent(
            actor=actor, patient_id=patient.sysid, purpose=PURPOSE, collected_via="link", idempotency_key="link"
        )


def birthdays(clinic, month, day=None, year=2027, organization=None, cursor=None, page_size=100):
    with clinic.as_system(organization) as actor:
        return service().birthday_patients(
            actor=actor, month=month, day=day, year=year, cursor=cursor, page_size=page_size
        )


def test_birthdays_by_day_and_month_and_the_29th_of_february(ready, subtests):
    """Acceptance (#301): only ids; the 29th of February comes on the 28th of a common year."""
    june = new_patient(ready, full_name="Joana Junho", birth_date=date(1990, 6, 15))
    june_other = new_patient(ready, full_name="Jorge Junho", birth_date=date(1985, 6, 16))
    leap = new_patient(ready, full_name="Lia Bissexta", birth_date=date(2000, 2, 29))
    february = new_patient(ready, full_name="Fábio Fevereiro", birth_date=date(1970, 2, 28))
    new_patient(ready, full_name="Sem Data")
    with subtests.test("by day"):
        assert birthdays(ready, 6, 15).items == (june.sysid,)
    with subtests.test("the whole month"):
        assert set(birthdays(ready, 6).items) == {june.sysid, june_other.sysid}
    with subtests.test("29 February in a common year"):
        assert set(birthdays(ready, 2, 28, year=2027).items) == {leap.sysid, february.sysid}
    with subtests.test("in a leap year, on its own day"):
        assert birthdays(ready, 2, 28, year=2028).items == (february.sysid,)
        assert birthdays(ready, 2, 29, year=2028).items == (leap.sysid,)
    with subtests.test("pages of at most 100"):
        first = birthdays(ready, 6, page_size=1)
        second = birthdays(ready, 6, page_size=1, cursor=first.next_cursor)
        assert {*first.items, *second.items} == {june.sysid, june_other.sysid}
        with pytest.raises(InvalidInput):
            birthdays(ready, 6, page_size=101)
    with subtests.test("another organization"):
        assert birthdays(ready, 6, 15, organization=ready.b.organization).items == ()


def test_birthdays_and_candidates_leave_out_who_a_notice_never_reaches(ready, subtests):
    """Negative (#301): anonymized, deceased and restricted are out; a person cannot list."""
    alive = new_patient(ready, full_name="Viva", birth_date=date(1990, 3, 10))
    restricted = new_patient(ready, full_name="Restrita", birth_date=date(1990, 3, 10))
    deceased = new_patient(ready, full_name="Falecida", birth_date=date(1990, 3, 10))
    anonymized = new_patient(ready, full_name="Anônima", birth_date=date(1990, 3, 10))
    with ready.as_user(ready.a.admin) as admin:
        service().restrict_processing(actor=admin, patient_id=restricted.sysid, restricted=True, expected_revision=1)
        service().set_status(
            actor=admin, patient_id=deceased.sysid, status="deceased", deceased_on=date(2026, 1, 2), expected_revision=1
        )
        service().anonymize(actor=admin, patient_id=anonymized.sysid, expected_revision=1)
        with pytest.raises(Forbidden):
            service().birthday_patients(actor=admin, month=3)
    with subtests.test("birthdays"):
        assert birthdays(ready, 3, 10).items == (alive.sysid,)
    with subtests.test("candidates"), ready.as_system() as actor:
        ids = (anonymized.sysid, alive.sysid, restricted.sysid, deceased.sysid)
        assert service().notice_candidates(actor=actor, patient_ids=ids) == (alive.sysid,)
    with subtests.test("candidates of another organization"), ready.as_system(ready.b.organization) as actor:
        assert service().notice_candidates(actor=actor, patient_ids=(alive.sysid,)) == ()


# --------------------------------------------------------------- what the desk reads for its lists (#462)


def test_notice_route_says_whether_a_notice_would_go_without_the_contact(ready):
    reached = new_patient(ready, email="rota@example.test", contact_preference="email")
    silent = new_patient(ready, email="muda@example.test", contact_preference="email")
    phoned = new_patient(ready, phone="61999990009", contact_preference="phone")
    for patient in (reached, phoned):
        grant(ready, patient)

    def route(actor, patient):
        found = service().notice_route(actor=actor, patient_id=patient.sysid, purpose=PURPOSE)
        assert "example.test" not in repr(found) and "61999990009" not in repr(found)
        return found.allowed, found.reason, found.channel

    with ready.as_user(ready.a.reception) as actor:
        assert route(actor, reached) == (True, "", "email")
        assert route(actor, silent) == (False, "no_consent", "")
        assert route(actor, phoned) == (False, "no_sender", "phone")
    with ready.as_user(ready.b.admin, ready.org_b) as actor, pytest.raises(NotFound):
        route(actor, reached)


def test_phones_of_a_list_leave_out_who_is_not_called(ready):
    main = new_patient(ready, full_name="Ana Telefone", phone="61999990010", phone_secondary="6133330000")
    second = new_patient(ready, full_name="Bia Recado", phone_secondary="6133330001")
    none = new_patient(ready, full_name="Caio Mudo", email="caio@example.test")
    restricted = new_patient(ready, full_name="Dora Restrita", phone="61999990011")
    with ready.as_user(ready.a.admin) as admin:
        service().restrict_processing(actor=admin, patient_id=restricted.sysid, restricted=True, expected_revision=1)
    ids = tuple(patient.sysid for patient in (second, main, none, restricted))
    with ready.as_user(ready.a.reception) as actor:
        found = service().phones(actor=actor, patient_ids=ids)
        assert [(item.patient_id, item.phone) for item in found] == [
            (second.sysid, "6133330001"),
            (main.sysid, "61999990010"),
        ]
        assert service().phones(actor=actor, patient_ids=()) == ()
        with pytest.raises(InvalidInput):
            service().phones(actor=actor, patient_ids=list(ids))
    with ready.as_user(ready.b.admin, ready.org_b) as actor:
        assert service().phones(actor=actor, patient_ids=ids) == ()


def test_coverages_by_id_are_of_who_the_actor_reads(ready):
    patient = new_patient(ready)
    with ready.as_user(ready.a.reception) as actor:
        card = service().add_coverage(
            actor=actor, patient_id=patient.sysid, data=CoverageInput("Plano Bom", "55667788", plan_name="Ouro")
        )
        assert service().coverages_by_id(actor=actor, coverage_ids=(card.sysid, patient.sysid)) == (card,)
        with pytest.raises(InvalidInput):
            service().coverages_by_id(actor=actor, coverage_ids=("x",))
    with ready.as_user(ready.b.admin, ready.org_b) as actor:
        assert service().coverages_by_id(actor=actor, coverage_ids=(card.sysid,)) == ()
