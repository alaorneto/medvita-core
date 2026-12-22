"""Guardians and coverages: derived from the patient, two hops to the registry."""

from datetime import date
from itertools import count

import pytest

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.testing.applications import open_app
from skeleton.testing.derived import assert_derived_access_contract
from skeleton.testing.service_api import assert_cas_conflict, build_service_scenario

from ..models import Patient, PatientCoverage, PatientGuardian, PatientRegistry
from ..service_api import CoverageInput, GuardianInput, PatientService
from .helpers import new_patient, setup_registry


@pytest.fixture
def ready(clinic):
    setup_registry(clinic)
    setup_registry(clinic, clinic.b)
    return clinic


def service():
    return PatientService()


@pytest.mark.parametrize("model", [PatientGuardian, PatientCoverage])
def test_rows_follow_the_registry(skeleton_db, model):
    for label in ("med_patients", "med_scheduling", "med_records", "med_finance"):
        open_app(label)
    scenario = build_service_scenario(model, slug=f"rows-{model._meta.model_name}")
    numbers = count(1)

    def make_registry(*, organization, owner):
        registry = PatientRegistry(
            organization=organization, owner=owner, visibility="private", name=f"R{next(numbers)}"
        )
        registry.save()
        return registry

    def make_row(registry):
        patient = Patient(
            organization=registry.organization, registry=registry, code=f"P{next(numbers):06d}", full_name="Maria"
        )
        patient.save()
        if model is PatientGuardian:
            row = PatientGuardian(organization=registry.organization, patient=patient, name="Mãe")
        else:
            row = PatientCoverage(
                organization=registry.organization, patient=patient, insurer_name="X", card_number="1"
            )
        row.save()
        return row

    assert_derived_access_contract(child_model=model, make_anchor=make_registry, make_child=make_row, scenario=scenario)


def test_guardians_and_coverages_disappear_and_return_with_the_patient(ready):
    patient = new_patient(ready)
    with ready.as_user(ready.a.reception) as actor:
        guardian = service().add_guardian(actor=actor, patient_id=patient.sysid, data=GuardianInput(name="Mãe"))
        service().add_coverage(
            actor=actor, patient_id=patient.sysid, data=CoverageInput(insurer_name="Plano", card_number="123")
        )
        service().delete(actor=actor, patient_id=patient.sysid, expected_revision=patient.revision)
        with pytest.raises(NotFound):
            service().guardians(actor=actor, patient_id=patient.sysid)
        with pytest.raises(NotFound):
            service().update_guardian(
                actor=actor, guardian_id=guardian.sysid, data=GuardianInput(name="X"), expected_revision=1
            )
        service().restore(actor=actor, patient_id=patient.sysid, expected_revision=patient.revision + 1)
        assert [row.name for row in service().guardians(actor=actor, patient_id=patient.sysid)] == ["Mãe"]
        assert [row.card_number for row in service().coverages(actor=actor, patient_id=patient.sysid)] == ["123"]


def test_one_primary_coverage(ready):
    patient = new_patient(ready)
    with ready.as_user(ready.a.reception) as actor:
        first = service().add_coverage(
            actor=actor,
            patient_id=patient.sysid,
            data=CoverageInput(insurer_name="A", card_number="1", is_primary=True),
        )
        second = service().add_coverage(
            actor=actor,
            patient_id=patient.sysid,
            data=CoverageInput(insurer_name="B", card_number="2", is_primary=True),
        )
        rows = service().coverages(actor=actor, patient_id=patient.sysid)
        assert [(row.sysid, row.is_primary) for row in rows] == [(second.sysid, True), (first.sysid, False)]
        service().update_coverage(
            actor=actor,
            coverage_id=first.sysid,
            data=CoverageInput(insurer_name="A", card_number="1", is_primary=True),
            expected_revision=2,
        )
        rows = service().coverages(actor=actor, patient_id=patient.sysid)
        assert [row.sysid for row in rows if row.is_primary] == [first.sysid]


def test_minor_without_legal_representative_needs_a_guardian(ready):
    today = date.today()
    minor = new_patient(ready, birth_date=today.replace(year=today.year - 10))
    adult = new_patient(ready, full_name="Adulto", birth_date=date(1980, 1, 1))
    with ready.as_user(ready.a.reception) as actor:
        assert service().get(actor=actor, patient_id=minor.sysid).needs_guardian
        assert not service().get(actor=actor, patient_id=adult.sysid).needs_guardian
        service().add_guardian(
            actor=actor, patient_id=minor.sysid, data=GuardianInput(name="Mãe", is_legal_representative=True)
        )
        assert not service().get(actor=actor, patient_id=minor.sysid).needs_guardian


def test_writes_need_update_on_the_registry_and_use_cas(ready):
    patient = new_patient(ready)
    with ready.as_user(ready.a.reception) as actor:
        guardian = service().add_guardian(actor=actor, patient_id=patient.sysid, data=GuardianInput(name="Pai"))
    with ready.as_user(ready.a.finance) as actor:
        assert [row.sysid for row in service().guardians(actor=actor, patient_id=patient.sysid)] == [guardian.sysid]
        with pytest.raises(Forbidden):
            service().add_guardian(actor=actor, patient_id=patient.sysid, data=GuardianInput(name="X"))
        with pytest.raises(Forbidden):
            service().remove_guardian(actor=actor, guardian_id=guardian.sysid, expected_revision=1)

    def rename(name):
        def call():
            with ready.as_user(ready.a.reception) as actor:
                return service().update_guardian(
                    actor=actor, guardian_id=guardian.sysid, data=GuardianInput(name=name), expected_revision=1
                )

        return call

    assert assert_cas_conflict(rename("Pai Novo"), rename("Outro")).name == "Pai Novo"
    with ready.as_user(ready.b.reception, ready.org_b) as actor, pytest.raises(NotFound):
        service().guardians(actor=actor, patient_id=patient.sysid)
    with ready.as_user(ready.a.reception) as actor:
        with pytest.raises(Conflict):
            service().remove_guardian(actor=actor, guardian_id=guardian.sysid, expected_revision=1)
        service().remove_guardian(actor=actor, guardian_id=guardian.sysid, expected_revision=2)
        assert service().guardians(actor=actor, patient_id=patient.sysid) == ()


def test_idempotent_additions(ready):
    patient = new_patient(ready)
    with ready.as_user(ready.a.reception) as actor:
        data = GuardianInput(name="Mãe")
        one = service().add_guardian(actor=actor, patient_id=patient.sysid, data=data, idempotency_key="g1")
        two = service().add_guardian(actor=actor, patient_id=patient.sysid, data=data, idempotency_key="g1")
        assert one.sysid == two.sysid
        assert len(service().guardians(actor=actor, patient_id=patient.sysid)) == 1


# ---------------------------------------------------------------- #211 edit guardians and coverages on the page


def _client(user):
    from django.test import Client

    client = Client()
    client.force_login(user)
    return client


def _url(clinic, name, *args, organization=None):
    from django.urls import reverse

    return reverse(f"med_patients:{name}", args=((organization or clinic.org_a).pk, *args))


def _coverage(ready, patient, **values):
    values.setdefault("insurer_name", "Plano Bom")
    values.setdefault("card_number", "999")
    with ready.as_user(ready.a.reception) as actor:
        return service().add_coverage(actor=actor, patient_id=patient.sysid, data=CoverageInput(**values))


def _coverage_fields(row, **values):
    data = {
        "revision": row.revision,
        "insurer_name": row.insurer_name,
        "insurer_code": row.insurer_code,
        "plan_name": row.plan_name,
        "card_number": row.card_number,
        "holder_name": row.holder_name,
        "valid_until": row.valid_until.isoformat() if row.valid_until else "",
        "is_primary": "on" if row.is_primary else None,
        **values,
    }
    return {name: value for name, value in data.items() if value is not None}


def test_a_coverage_is_edited_and_its_validity_changes_the_badge(ready, subtests):
    from datetime import timedelta

    from django.utils import timezone

    patient = new_patient(ready)
    row = _coverage(ready, patient, valid_until=timezone.localdate() + timedelta(days=200))
    reception = _client(ready.a.reception)
    tab = _url(ready, "coverages", patient.sysid)
    page = _url(ready, "coverage-edit", patient.sysid, row.sysid)
    with subtests.test("the tab leads to the edit"):
        assert page in reception.get(tab).content.decode()
        assert reception.get(page).status_code == 200
    with subtests.test("a validity already past is saved, with a warning, and shows as Vencido"):
        past = timezone.localdate() - timedelta(days=3)
        response = reception.post(page, _coverage_fields(row, valid_until=past.isoformat()), follow=True)
        html = response.content.decode()
        assert response.redirect_chain[-1][0] == tab
        assert "Convênio salvo." in html and "já passou" in html and "Vencido" in html
        with ready.as_user(ready.a.reception) as actor:
            (row,) = service().coverages(actor=actor, patient_id=patient.sysid)
        assert row.valid_until == past
    with subtests.test("back to a validity ahead: no more Vencido"):
        ahead = timezone.localdate() + timedelta(days=100)
        response = reception.post(page, _coverage_fields(row, valid_until=ahead.isoformat()), follow=True)
        html = response.content.decode()
        assert "Vencido" not in html and "já passou" not in html
    with subtests.test("adding an expired coverage warns and saves"):
        past = (timezone.localdate() - timedelta(days=1)).isoformat()
        response = reception.post(
            _url(ready, "coverage-new", patient.sysid),
            {"insurer_name": "Plano Velho", "card_number": "1", "valid_until": past},
            follow=True,
        )
        html = response.content.decode()
        assert "Convênio incluído." in html and "já passou" in html
        with ready.as_user(ready.a.reception) as actor:
            assert {item.insurer_name for item in service().coverages(actor=actor, patient_id=patient.sysid)} == {
                "Plano Bom",
                "Plano Velho",
            }


def test_a_guardian_is_edited(ready):
    patient = new_patient(ready)
    with ready.as_user(ready.a.reception) as actor:
        row = service().add_guardian(
            actor=actor, patient_id=patient.sysid, data=GuardianInput(name="Mae", relationship="mother")
        )
    reception = _client(ready.a.reception)
    page = _url(ready, "guardian-edit", patient.sysid, row.sysid)
    assert page in reception.get(_url(ready, "guardians", patient.sysid)).content.decode()
    data = {"revision": row.revision, "name": "Maria Mãe", "relationship": "mother", "is_legal_representative": "on"}
    response = reception.post(page, data)
    assert response.status_code == 302
    with ready.as_user(ready.a.reception) as actor:
        (saved,) = service().guardians(actor=actor, patient_id=patient.sysid)
    assert (saved.name, saved.is_legal_representative, saved.sysid) == ("Maria Mãe", True, row.sysid)


def test_the_guardian_note_is_read_formatted_and_escaped(ready):
    """#375: the note is Markdown from the core's editor; the page renders it on the server, escaping HTML."""
    patient = new_patient(ready)
    note = "**Ligar** depois das 18h\nfalar com a filha\n\n- celular\n- fixo\n\n<script>alert(1)</script>"
    with ready.as_user(ready.a.reception) as actor:
        service().add_guardian(actor=actor, patient_id=patient.sysid, data=GuardianInput(name="Mae", notes=note))
    page = _client(ready.a.reception).get(_url(ready, "guardians", patient.sysid)).content.decode()
    assert "<strong>Ligar</strong> depois das 18h<br>" in page
    assert "<li>celular</li>" in page
    assert "<script>alert(1)</script>" not in page and "&lt;script&gt;alert(1)&lt;/script&gt;" in page


def test_the_edits_refuse_a_stale_revision(ready, subtests):
    patient = new_patient(ready)
    row = _coverage(ready, patient)
    with ready.as_user(ready.a.reception) as actor:
        newer = service().update_coverage(
            actor=actor,
            coverage_id=row.sysid,
            data=CoverageInput(insurer_name="Plano Novo", card_number="999"),
            expected_revision=row.revision,
        )
    page = _url(ready, "coverage-edit", patient.sysid, row.sysid)
    response = _client(ready.a.reception).post(page, _coverage_fields(row, insurer_name="Por cima"), follow=True)
    assert response.redirect_chain[-1][0] == page
    assert "mudou desde que a página abriu" in response.content.decode()
    with ready.as_user(ready.a.reception) as actor:
        (kept,) = service().coverages(actor=actor, patient_id=patient.sysid)
    assert (kept.insurer_name, kept.revision) == ("Plano Novo", newer.revision)


def test_who_only_reads_the_patient_neither_sees_nor_sends_the_edits(ready, subtests):
    patient = new_patient(ready)
    row = _coverage(ready, patient)
    with ready.as_user(ready.a.reception) as actor:
        guardian = service().add_guardian(actor=actor, patient_id=patient.sysid, data=GuardianInput(name="Mae"))
    pages = {
        "coverages": (_url(ready, "coverage-edit", patient.sysid, row.sysid), _coverage_fields(row, insurer_name="X")),
        "guardians": (
            _url(ready, "guardian-edit", patient.sysid, guardian.sysid),
            {"revision": guardian.revision, "name": "X", "relationship": "other"},
        ),
    }
    finance = _client(ready.a.finance)  # Reads the registry, does not change it.
    for tab, (page, data) in pages.items():
        with subtests.test("no edit link, and refused", tab=tab):
            assert page not in finance.get(_url(ready, tab, patient.sysid)).content.decode()
            assert finance.get(page).status_code == 404
            assert finance.post(page, data).status_code == 404
        with subtests.test("organization B", tab=tab):
            other = _url(ready, f"{tab[:-1]}-edit", patient.sysid, (row if tab == "coverages" else guardian).sysid)
            other = other.replace(str(ready.org_a.pk), str(ready.org_b.pk))
            assert _client(ready.b.admin).post(other, data).status_code == 404
    with ready.as_user(ready.a.reception) as actor:
        assert service().coverages(actor=actor, patient_id=patient.sysid)[0].insurer_name == "Plano Bom"
        assert service().guardians(actor=actor, patient_id=patient.sysid)[0].name == "Mae"


def test_one_coverage_is_read_by_its_id(ready, subtests):
    """#450: by who reads the patient, and by a consumer in the system context of the organization."""
    patient = new_patient(ready)
    with ready.as_user(ready.a.reception) as actor:
        card = service().add_coverage(
            actor=actor, patient_id=patient.sysid, data=CoverageInput(insurer_name="Plano", card_number="123")
        )
        assert service().coverage(actor=actor, coverage_id=card.sysid) == card
    with subtests.test("without an actor"), ready.as_system() as system:
        assert service().coverage(actor=system, coverage_id=card.sysid) == card
        with pytest.raises(NotFound):
            service().coverage(actor=system, coverage_id=patient.sysid)
    with subtests.test("another organization"):
        with ready.as_system(ready.b.organization) as system, pytest.raises(NotFound):
            service().coverage(actor=system, coverage_id=card.sysid)
        with ready.as_user(ready.b.reception, ready.b.organization) as other, pytest.raises(NotFound):
            service().coverage(actor=other, coverage_id=card.sysid)
    with subtests.test("removed"):
        with ready.as_user(ready.a.reception) as actor:
            service().remove_coverage(actor=actor, coverage_id=card.sysid, expected_revision=card.revision)
        with ready.as_system() as system, pytest.raises(NotFound):
            service().coverage(actor=system, coverage_id=card.sysid)


def test_the_names_of_the_cards_are_read_at_once(ready):
    """#465: the operator and the plan of several cards, never the number; what is not readable is left out."""
    patient = new_patient(ready)
    with ready.as_user(ready.a.reception) as actor:
        cards = [
            service().add_coverage(
                actor=actor, patient_id=patient.sysid, data=CoverageInput(insurer_name=name, card_number="123")
            )
            for name in ("Plano A", "Plano B")
        ]
        wanted = (cards[1].sysid, patient.sysid, cards[0].sysid, cards[1].sysid)
        found = service().coverage_names(actor=actor, coverage_ids=wanted)
        assert [(item.sysid, item.insurer_name) for item in found] == [
            (cards[1].sysid, "Plano B"),
            (cards[0].sysid, "Plano A"),
        ]
        assert "123" not in repr(found) and service().coverage_names(actor=actor, coverage_ids=()) == ()
        for wrong in ([cards[0].sysid], (cards[0].sysid,) * 201, ("x",)):
            with pytest.raises(InvalidInput):
                service().coverage_names(actor=actor, coverage_ids=wrong)
    with ready.as_user(ready.b.reception, ready.b.organization) as other:
        assert service().coverage_names(actor=other, coverage_ids=wanted) == ()
