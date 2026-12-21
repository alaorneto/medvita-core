"""The patient a self signup to the portal is (#429): the registry's email and birth date, only for the system."""

from datetime import date

import pytest

from skeleton.service_api import Forbidden

from ..service_api import PatientService
from .helpers import new_patient, setup_registry

BIRTH = date(1980, 5, 2)


@pytest.fixture
def ready(clinic):
    setup_registry(clinic)
    setup_registry(clinic, clinic.b)
    return clinic


def recognize(clinic, email, birth_date=BIRTH, organization=None):
    with clinic.as_system(organization) as actor:
        return PatientService().recognize_portal_patient(actor=actor, email=email, birth_date=birth_date)


def test_only_one_live_patient_with_the_email_and_the_birth_date(ready):
    maria = new_patient(ready, full_name="Maria Portal", email="maria@example.test", birth_date=BIRTH)
    new_patient(ready, full_name="Filho Portal", email="maria@example.test", birth_date=date(2015, 1, 9))
    new_patient(ready, ready.b, full_name="Outra Clínica", email="outra@example.test", birth_date=BIRTH)
    assert recognize(ready, "MARIA@example.test") == maria.sysid
    assert recognize(ready, "maria@example.test", date(1980, 5, 3)) is None
    assert recognize(ready, "ninguem@example.test") is None
    assert recognize(ready, "outra@example.test") is None  # Another organization's patient.
    assert recognize(ready, "") is None and recognize(ready, "maria@example.test", None) is None
    new_patient(ready, full_name="Gêmea Portal", email="maria@example.test", birth_date=BIRTH)
    assert recognize(ready, "maria@example.test") is None  # Two patients match: nobody.


def test_an_inactive_patient_and_a_person_are_refused(ready):
    patient = new_patient(ready, full_name="Inativa Portal", email="inativa@example.test", birth_date=BIRTH)
    with ready.as_user(ready.a.reception) as actor:
        with pytest.raises(Forbidden):
            PatientService().recognize_portal_patient(actor=actor, email="inativa@example.test", birth_date=BIRTH)
        PatientService().set_status(
            actor=actor, patient_id=patient.sysid, status="inactive", expected_revision=patient.revision
        )
    assert recognize(ready, "inativa@example.test") is None
