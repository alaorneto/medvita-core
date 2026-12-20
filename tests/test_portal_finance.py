"""The receipts of the person's patients in the portal (#418): by the portal app's link, never by a desk grant.

The portal app is the reference app (``med_example``): it admits the person and links the patient
through ``register_portal_patients``.
"""

import pytest

from applications.med_example.apps import PORTAL_LINKS
from applications.med_finance.service_api import ChargeItemInput, FinanceService
from applications.med_finance.tests.helpers import add_price, new_patient, prepare
from skeleton.service_api import Forbidden, NotFound
from skeleton.service_api.external import ExternalAccessService
from skeleton.testing.applications import activate_app, open_app
from skeleton.testing.external import acting_external, assert_external_contract
from tests.support import portal_scenario, with_new_outsider


def paid(clinic, patient, key):
    service = FinanceService()
    with clinic.as_user(clinic.a.reception) as actor:
        charge = service.create_charge(
            actor=actor, patient_id=patient.sysid, items=(ChargeItemInput(code="C1"),), idempotency_key=key
        ).charge
        service.register_payment(
            actor=actor,
            charge_id=charge.sysid,
            method="pix",
            amount=charge.total,
            expected_revision=charge.revision,
            idempotency_key=f"pay-{key}",
            issue_receipt=True,
        )
        return service.receipts(actor=actor, charge_id=charge.sysid).items[0]


class Ready:
    """The clinic, with the portal scenario and the two patients."""

    def __init__(self, clinic):
        self.clinic = clinic

    def __getattr__(self, name):
        return getattr(self.clinic, name)


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    add_price(clinic, "C1", 25000)
    with clinic.as_user(clinic.a.reception) as actor:
        FinanceService().open_session(actor=actor, idempotency_key="open")
    open_app("med_example")
    for organization in (clinic.org_a, clinic.org_b):
        activate_app("med_example", organization.pk)
    ready = Ready(clinic)
    ready.scenario = portal_scenario(clinic, "med_example")
    ready.patient = new_patient(clinic, full_name="Maria Recibo")
    ready.other = new_patient(clinic, full_name="Outra Pessoa")
    PORTAL_LINKS.clear()
    with acting_external(ready.scenario.external, clinic.org_a) as actor:
        PORTAL_LINKS[ExternalAccessService().me(actor=actor).sysid] = (ready.patient.sysid,)
    yield ready
    PORTAL_LINKS.clear()


def test_the_person_sees_only_the_receipts_of_the_linked_patients(ready):
    mine = paid(ready, ready.patient, "mine")
    theirs = paid(ready, ready.other, "theirs")
    service = FinanceService()
    with acting_external(ready.scenario.external, ready.org_a) as actor:
        (seen,) = service.portal_receipts(actor=actor)
        one = service.portal_receipt(actor=actor, receipt_id=mine.sysid)
        with pytest.raises(NotFound):
            service.portal_receipt(actor=actor, receipt_id=theirs.sysid)
    assert seen.sysid == mine.sysid and seen.patient_name == "Maria Recibo" and seen.amount == 25000
    assert one.number == mine.number and not one.voided
    with ready.as_user(ready.a.reception) as member, pytest.raises(Forbidden):
        service.portal_receipts(actor=member)


def test_the_portal_contract(ready):
    mine = paid(ready, ready.patient, "contract")
    service = FinanceService()
    assert_external_contract(
        FinanceService,
        "portal_receipts",
        scenario=with_new_outsider(ready.scenario, "portal_receipts"),
        call=lambda actor: service.portal_receipts(actor=actor),
        unlinked=lambda result: not result,
        disabled=lambda: ready.app_disabled("med_finance"),
    )
    assert_external_contract(
        FinanceService,
        "portal_receipt",
        scenario=with_new_outsider(ready.scenario, "portal_receipt"),
        call=lambda actor: service.portal_receipt(actor=actor, receipt_id=mine.sysid),
        unlinked=lambda result: result is None,
        disabled=lambda: ready.app_disabled("med_finance"),
    )
