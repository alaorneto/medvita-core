"""The patient who identified at a kiosk (#437): the registry's CPF and birth date, only for the system."""

from datetime import date, datetime

import pytest

from skeleton.service_api import Forbidden

from ..service_api import PatientService
from .helpers import new_patient, setup_registry

BIRTH = date(1980, 5, 2)
CPF = "529.982.247-25"


@pytest.fixture
def ready(clinic):
    setup_registry(clinic)
    setup_registry(clinic, clinic.b)
    return clinic


def recognize(clinic, cpf, birth_date=BIRTH, organization=None):
    with clinic.as_system(organization) as actor:
        return PatientService().recognize_patient(actor=actor, cpf=cpf, birth_date=birth_date)


def test_only_the_live_patient_with_the_cpf_and_the_birth_date(ready):
    maria = new_patient(ready, full_name="Maria Totem", cpf=CPF, birth_date=BIRTH)
    new_patient(ready, ready.b, full_name="Outra Clínica", cpf="11144477735", birth_date=BIRTH)
    assert recognize(ready, CPF) == maria.sysid == recognize(ready, "52998224725")
    assert recognize(ready, CPF, date(1980, 5, 3)) is None
    assert recognize(ready, "111.444.777-35") is None  # Another organization's patient.
    assert recognize(ready, "5299822472") is None and recognize(ready, "") is None
    assert recognize(ready, CPF, None) is None and recognize(ready, CPF, datetime(1980, 5, 2)) is None
    assert recognize(ready, "52998224725" + " " * 20) is None and recognize(ready, 52998224725) is None


def test_an_inactive_patient_and_a_person_are_refused(ready):
    patient = new_patient(ready, full_name="Inativa Totem", cpf=CPF, birth_date=BIRTH)
    with ready.as_user(ready.a.reception) as actor:
        with pytest.raises(Forbidden):
            PatientService().recognize_patient(actor=actor, cpf=CPF, birth_date=BIRTH)
        PatientService().set_status(
            actor=actor, patient_id=patient.sysid, status="inactive", expected_revision=patient.revision
        )
    assert recognize(ready, CPF) is None
