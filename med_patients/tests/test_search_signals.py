"""Unit tests for patients search resolution (#392) and birthday signal (#393)."""

from __future__ import annotations

from datetime import date
from uuid import uuid4

import pytest

from skeleton.system.search_providers import HitBadge, Signal

from ..search import CONCEPT, annotate_birthday, is_birthday_on, resolve_patients
from ..service_api import PatientService
from .helpers import new_patient, setup_registry


@pytest.fixture
def ready(clinic):
    setup_registry(clinic, clinic.a)
    setup_registry(clinic, clinic.b)
    return clinic


def test_is_birthday_on_handles_leap_day():
    assert is_birthday_on(date(1990, 5, 10), date(2026, 5, 10))
    assert not is_birthday_on(date(1990, 5, 10), date(2026, 5, 11))
    assert not is_birthday_on(None, date(2026, 5, 10))
    # Born on 29 Feb counts on 28 Feb in non-leap years and on 29 Feb in leap years.
    assert is_birthday_on(date(1996, 2, 29), date(2026, 2, 28))
    assert not is_birthday_on(date(1996, 2, 29), date(2028, 2, 28))
    assert is_birthday_on(date(1996, 2, 29), date(2028, 2, 29))


def test_resolve_patients_omits_unreadable_deleted_and_anonymized(ready):
    alive = new_patient(ready, ready.a, full_name="Ana Viva")
    restricted = new_patient(ready, ready.a, full_name="Bruno Restrito")
    anonymized = new_patient(ready, ready.a, full_name="Carla Anonimizada")
    deleted = new_patient(ready, ready.a, full_name="Diego Excluído")
    foreign = new_patient(ready, ready.b, full_name="Elena Outra Org")

    with ready.as_user(ready.a.admin) as admin:
        PatientService().restrict_processing(
            actor=admin, patient_id=restricted.sysid, restricted=True, expected_revision=restricted.revision
        )
        PatientService().anonymize(actor=admin, patient_id=anonymized.sysid, expected_revision=anonymized.revision)
    with ready.as_user(ready.a.reception) as actor:
        PatientService().delete(actor=actor, patient_id=deleted.sysid, expected_revision=deleted.revision)

    refs = (alive.sysid, restricted.sysid, anonymized.sysid, deleted.sysid, foreign.sysid, uuid4())
    with ready.as_user(ready.a.reception) as actor:
        resolved = resolve_patients(actor=actor, refs=refs)

    assert set(resolved) == {alive.sysid, restricted.sysid}
    assert resolved[alive.sysid].ref == alive.sysid
    assert resolved[alive.sysid].concept == CONCEPT
    assert resolved[alive.sysid].label == "Ana Viva"


def test_annotate_birthday_marks_only_living_non_anonymized_birthdays(ready):
    from ..clock import clinic_today

    with ready.as_user(ready.a.reception) as actor:
        today = clinic_today(actor=actor)
    other_day = date(1990, 1, 2) if (today.month, today.day) == (1, 1) else date(1990, 1, 1)

    bday_alive = new_patient(ready, ready.a, full_name="Niver Vivo", birth_date=today.replace(year=1992))
    bday_deceased = new_patient(ready, ready.a, full_name="Niver Falecido", birth_date=today.replace(year=1950))
    not_bday = new_patient(ready, ready.a, full_name="Outro Dia", birth_date=other_day)

    with ready.as_user(ready.a.reception) as actor:
        PatientService().set_status(
            actor=actor,
            patient_id=bday_deceased.sysid,
            status="deceased",
            deceased_on=today,
            expected_revision=bday_deceased.revision,
        )
        signals = annotate_birthday(actor=actor, refs=(bday_alive.sysid, bday_deceased.sysid, not_bday.sysid, uuid4()))

    assert signals == {bday_alive.sysid: Signal(HitBadge("Aniversário hoje", "neutral"), 10)}
