"""The consent the person accepts in the portal for a linked patient (#419): recorded in the core, never by a grant.

The portal app is the reference app (``med_example``): it admits the person and links the patient
through ``register_portal_patients``.
"""

import pytest

from applications.med_example.apps import PORTAL_LINKS
from applications.med_patients.service_api import PatientService
from applications.med_patients.tests.helpers import new_patient, setup_registry
from skeleton.service_api import Forbidden, InvalidInput, NotFound
from skeleton.service_api.external import ExternalAccessService
from skeleton.testing.applications import activate_app, open_app
from skeleton.testing.events import capture_events
from skeleton.testing.external import acting_external, assert_external_contract
from tests.support import portal_scenario, with_new_outsider

PURPOSE = "med_patients.contact"


class Ready:
    def __init__(self, clinic):
        self.clinic = clinic

    def __getattr__(self, name):
        return getattr(self.clinic, name)


@pytest.fixture
def ready(clinic):

    setup_registry(clinic)
    open_app("med_example")
    for organization in (clinic.org_a, clinic.org_b):
        activate_app("med_example", organization.pk)
    ready = Ready(clinic)
    ready.scenario = portal_scenario(clinic, "med_example")
    ready.patient = new_patient(clinic, full_name="Maria Termo")
    ready.other = new_patient(clinic, full_name="Outra Pessoa")
    PORTAL_LINKS.clear()
    with acting_external(ready.scenario.external, clinic.org_a) as actor:
        PORTAL_LINKS[ExternalAccessService().me(actor=actor).sysid] = (ready.patient.sysid,)
    yield ready
    PORTAL_LINKS.clear()


def accept(ready, patient=None, **values):
    with acting_external(ready.scenario.external, ready.org_a) as actor:
        return PatientService().grant_consent_in_portal(
            actor=actor, patient_id=(patient or ready.patient).sysid, purpose=PURPOSE, **values
        )


def test_the_person_accepts_and_the_consent_is_recorded_as_the_portals(ready):
    with capture_events() as events:
        granted = accept(ready, term_version="v2", evidence_note="Aceite no portal")
    assert (granted.status, granted.collected_via, granted.term_version) == ("granted", "portal", "v2")
    assert accept(ready, term_version="v2").sysid == granted.sysid  # The same version keeps the live consent.
    (event,) = [item for item in events if item.event_type == "med_patients.consent_changed"]
    assert dict(event.data) == {"patient": str(ready.patient.sysid), "purpose": PURPOSE, "status": "granted"}
    with acting_external(ready.scenario.external, ready.org_a) as actor:
        (seen,) = PatientService().consents_in_portal(actor=actor, patient_id=ready.patient.sysid)
    assert seen.sysid == granted.sysid
    with ready.as_user(ready.a.reception) as actor:
        assert PatientService().has_consent(actor=actor, patient_id=ready.patient.sysid, purpose=PURPOSE)


def test_a_new_version_of_the_term_replaces_the_live_consent(ready):
    first = accept(ready, term_version="v1")
    second = accept(ready, term_version="v2")
    assert second.sysid != first.sysid and second.term_version == "v2"
    with ready.as_user(ready.a.reception) as actor:
        rows = {row.sysid: row for row in PatientService().consents(actor=actor, patient_id=ready.patient.sysid)}
    assert (rows[first.sysid].status, rows[second.sysid].status) == ("revoked", "granted")
    assert rows[first.sysid].revoked_at is not None


def test_what_is_refused(ready):
    with pytest.raises(NotFound):
        accept(ready, ready.other)
    with acting_external(ready.scenario.external, ready.org_a) as actor, pytest.raises(InvalidInput):
        PatientService().grant_consent_in_portal(actor=actor, patient_id=ready.patient.sysid, purpose="nope")
    with ready.as_user(ready.a.reception) as member, pytest.raises(Forbidden):
        PatientService().grant_consent_in_portal(actor=member, patient_id=ready.patient.sysid, purpose=PURPOSE)
    with ready.as_user(ready.a.reception) as member, pytest.raises(InvalidInput):
        PatientService().grant_consent(
            actor=member,
            patient_id=ready.patient.sysid,
            purpose=PURPOSE,
            collected_via="portal",
            idempotency_key="as-if-portal",
        )


def test_the_portal_contract(ready):
    service = PatientService()
    assert_external_contract(
        PatientService,
        "consents_in_portal",
        scenario=with_new_outsider(ready.scenario, "consents_in_portal"),
        call=lambda actor: service.consents_in_portal(actor=actor, patient_id=ready.patient.sysid),
        unlinked=lambda result: result is None,
        disabled=lambda: ready.app_disabled("med_patients"),
    )
