"""An optional app owns the active sender. The caller needs only the patients service (#409)."""

import pytest

from applications.med_patients.service_api import NoticeResult, PatientService
from skeleton.service_api import Conflict, InvalidInput
from skeleton.testing.applications import activate_app, open_app
from tests.journey import new_patient, set_up_containers

from ..notices import capture_notices


def test_notice_delivery_uses_only_the_active_providers_preferred_channel(clinic):
    set_up_containers(clinic, clinic.a)
    open_app("med_example")
    patients = {
        channel: new_patient(
            clinic,
            clinic.a,
            full_name=f"Teste {channel}",
            phone="61999990001",
            email="other@example.test",
            contact_preference=channel,
        )
        for channel in ("whatsapp", "phone")
    }
    service = PatientService()
    purpose = "med_patients.contact"
    text = "Acesse https://example.test/aviso/privado"

    def send(actor, patient, body=text):
        return service.send_notice(
            actor=actor, patient_id=patient.sysid, purpose=purpose, text=body, idempotency_key="example:1"
        )

    first = patients["whatsapp"]
    with capture_notices() as outbox:
        with clinic.as_system() as actor:
            for patient in patients.values():
                service.grant_consent_by_patient(actor=actor, patient_id=patient.sysid, purpose=purpose)
            assert send(actor, first) == NoticeResult(False, "no_sender")
        assert not outbox
        activate_app("med_example", clinic.org_a.pk)
        with clinic.as_user(clinic.a.reception) as actor:
            for patient in patients.values():
                assert send(actor, patient) == NoticeResult(True)
        with clinic.as_system() as actor:
            assert send(actor, first) == NoticeResult(True, duplicate=True)
            with pytest.raises(Conflict) as mismatch:
                send(actor, first, "Outro texto")
            assert mismatch.value.code == "idempotency_mismatch"
            with pytest.raises(InvalidInput):
                service.send_notice(
                    actor=actor,
                    patient_id=first.sysid,
                    purpose="med_example.reminders",
                    text=text,
                    idempotency_key="example:2",
                )
        assert list(outbox.values()) == [
            (patient.sysid, purpose, channel, "61999990001", text) for channel, patient in patients.items()
        ]
        with clinic.app_disabled("med_example"), clinic.as_user(clinic.a.reception) as actor:
            assert send(actor, first) == NoticeResult(False, "no_sender")
        with clinic.as_system() as actor:
            service.revoke_consent_by_patient(actor=actor, patient_id=first.sysid, purpose=purpose)
            assert send(actor, first) == NoticeResult(False, "no_consent")
        assert len(outbox) == 2
