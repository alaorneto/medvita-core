"""Unit tests for records search resolution (#392) and own open encounter signal (#394)."""

from __future__ import annotations

from uuid import uuid4

import pytest

from skeleton.service_api import InvalidInput
from skeleton.system.search_providers import HitBadge, Signal
from skeleton.testing.service_api import assert_rejects_other_actor, assert_unavailable_when_disabled

from ..search import CONCEPT, own_encounter_signal, resolve_charts
from ..service_api import OpenEncounterInfo, RecordsService
from .helpers import grant_admin_reading, new_patient, open_chart, prepare


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


def service():
    return RecordsService()


def test_own_encounter_signal_cases():
    pid = uuid4()
    assert own_encounter_signal(OpenEncounterInfo(pid, "ready_to_sign")) == Signal(
        HitBadge("Pronto para assinar", "brand"), 85
    )
    assert own_encounter_signal(OpenEncounterInfo(pid, "draft")) == Signal(
        HitBadge("Seu atendimento em rascunho", "neutral"), 75
    )
    assert own_encounter_signal(OpenEncounterInfo(pid, "unknown")) is None


def test_own_open_encounters_and_resolve_charts_contracts(ready, subtests):
    patient = new_patient(ready, ready.a, full_name="Paciente Rascunho")
    chart = open_chart(ready, patient, ready.a)

    with ready.as_user(ready.a.doctor) as doctor:
        draft = service().start_encounter(actor=doctor, chart_id=chart.sysid, idempotency_key="draft-1")

    grant_admin_reading(ready, ready.a)
    with ready.as_user(ready.a.admin) as admin:
        trail_before = len(service().access_log(actor=admin, chart_id=chart.sysid).items)

    with subtests.test("author sees draft state, then ready_to_sign after filling a section"):
        with ready.as_user(ready.a.doctor) as doctor:
            assert service().own_open_encounters(actor=doctor, patient_ids=(patient.sysid, uuid4())) == (
                OpenEncounterInfo(patient.sysid, "draft"),
            )
            service().save_section(
                actor=doctor,
                encounter_id=draft.header.sysid,
                section_type="med_records.evolution",
                data=(("subjective", "Nota clínica"),),
                expected_revision=draft.header.revision,
            )
            assert service().own_open_encounters(actor=doctor, patient_ids=(patient.sysid,)) == (
                OpenEncounterInfo(patient.sysid, "ready_to_sign"),
            )

    with subtests.test("memoized encounters follow the requested patient order"):
        other = new_patient(ready, ready.a, full_name="Outro Paciente")
        other_chart = open_chart(ready, other, ready.a)
        with ready.as_user(ready.a.doctor) as doctor:
            service().start_encounter(actor=doctor, chart_id=other_chart.sysid, idempotency_key="draft-2")
        with ready.as_user(ready.a.doctor) as doctor:
            ids = (patient.sysid, other.sysid)
            rows = service().own_open_encounters(actor=doctor, patient_ids=ids)
            assert tuple(row.patient_id for row in rows) == ids
            assert service().own_open_encounters(actor=doctor, patient_ids=ids[::-1]) == rows[::-1]

    with subtests.test("other users (even with clinical archive grant) never see another doctor's draft"):
        for user in (ready.a.admin, ready.a.reception, ready.a.finance):
            with ready.as_user(user) as actor:
                assert service().own_open_encounters(actor=actor, patient_ids=(patient.sysid,)) == ()
        with ready.as_user(ready.b.doctor, ready.org_b) as actor:
            assert service().own_open_encounters(actor=actor, patient_ids=(patient.sysid,)) == ()

    with subtests.test("signed encounter disappears from own_open_encounters"):
        with ready.as_user(ready.a.doctor) as doctor:
            current = service().encounter(actor=doctor, encounter_id=draft.header.sysid)
            service().sign_encounter(
                actor=doctor, encounter_id=draft.header.sysid, expected_revision=current.header.revision
            )
            assert service().own_open_encounters(actor=doctor, patient_ids=(patient.sysid,)) == ()

    with subtests.test("resolve_charts enforces clinical reading and writes no AccessLog"):
        with ready.as_user(ready.a.doctor) as doctor:
            resolved = resolve_charts(actor=doctor, refs=(patient.sysid, uuid4()))
        assert set(resolved) == {patient.sysid}
        assert resolved[patient.sysid].concept == CONCEPT
        assert resolved[patient.sysid].ref == patient.sysid
        with ready.as_user(ready.a.reception) as actor:
            assert resolve_charts(actor=actor, refs=(patient.sysid,)) == {}
        with ready.as_user(ready.a.admin) as admin:
            trail_after = len(service().access_log(actor=admin, chart_id=chart.sysid).items)
        # Only `encounter()` inside the sign test wrote to AccessLog; resolve_charts and own_open_encounters wrote none.
        assert trail_after <= trail_before + 1

    with subtests.test("invalid inputs, disabled and mismatched actor"):
        with ready.as_user(ready.a.doctor) as doctor:
            for bad in ([patient.sysid], tuple(uuid4() for _ in range(21)), ("bad",)):
                with pytest.raises(InvalidInput):
                    service().own_open_encounters(actor=doctor, patient_ids=bad)
        assert_unavailable_when_disabled(
            ready.caller(
                lambda actor: service().own_open_encounters(actor=actor, patient_ids=(patient.sysid,)),
                ready.a.doctor,
            ),
            disabled=lambda: ready.app_disabled("med_records"),
        )
        with ready.as_user(ready.a.doctor):
            assert_rejects_other_actor(
                lambda: service().own_open_encounters(actor=ready.a.reception, patient_ids=(patient.sysid,))
            )
