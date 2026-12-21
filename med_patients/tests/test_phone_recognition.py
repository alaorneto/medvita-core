"""The patient whose phone wrote to the clinic (#439): the area code and the last 8 digits, only for the system."""

import pytest

from skeleton.service_api import Forbidden

from ..service_api import PatientService, phone_key
from .helpers import new_patient, setup_registry


@pytest.fixture
def ready(clinic):
    setup_registry(clinic)
    setup_registry(clinic, clinic.b)
    return clinic


def recognize(clinic, phone, organization=None):
    with clinic.as_system(organization) as actor:
        return PatientService().recognize_phone(actor=actor, phone=phone)


def test_the_key_leaves_out_the_country_code_and_the_ninth_digit():
    assert phone_key("+55 (11) 98765-4321") == ("11", "87654321") == phone_key("551187654321")
    assert phone_key("11987654321") == phone_key("1187654321") == ("11", "87654321")
    assert phone_key("1133334444") == ("11", "33334444")
    for wrong in ("", None, "87654321", "0119876543", "+1 415 555 0100", "1" * 14):
        assert phone_key(wrong) is None


def test_the_number_whatsapp_sends_finds_the_one_patient(ready):
    maria = new_patient(ready, full_name="Maria Telefone", phone="(11) 98765-4321")
    joao = new_patient(ready, full_name="João Fixo", phone="", phone_secondary="+55 21 3333-4444")
    new_patient(ready, ready.b, full_name="Outra Clínica", phone="31 99999-8888")
    assert recognize(ready, "5511987654321") == maria.sysid == recognize(ready, "551187654321")
    assert recognize(ready, "552133334444") == joao.sysid
    assert recognize(ready, "5531999998888") is None  # Another organization's patient.
    assert recognize(ready, "5511900000000") is None and recognize(ready, "") is None
    # Two patients with the same number: nobody.
    new_patient(ready, full_name="Filho da Maria", phone="11 8765-4321")
    assert recognize(ready, "5511987654321") is None


def test_an_inactive_patient_and_a_person_are_refused(ready):
    patient = new_patient(ready, full_name="Inativa Telefone", phone="11 98765-4321")
    with ready.as_user(ready.a.reception) as actor:
        with pytest.raises(Forbidden):
            PatientService().recognize_phone(actor=actor, phone="5511987654321")
        PatientService().set_status(
            actor=actor, patient_id=patient.sysid, status="inactive", expected_revision=patient.revision
        )
    assert recognize(ready, "5511987654321") is None
