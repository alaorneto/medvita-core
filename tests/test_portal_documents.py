"""The issued clinical documents of the person's patients in the portal (#424): listed and downloaded by the link.

The portal app is the reference app (``med_example``): it admits the person and links the patient
through ``register_portal_patients``. The download is the core's (``/portal/<org>/documents/<id>/``),
which asks the records app again on every request.
"""

import pytest
from django.test import Client
from django.urls import reverse

from applications.med_example.apps import PORTAL_LINKS
from applications.med_records.models import AccessLog
from applications.med_records.service_api import RecordsService
from applications.med_records.tests.helpers import grant_admin_reading, new_patient, open_chart, prepare
from skeleton.service_api import Forbidden, NotFound
from skeleton.service_api.external import ExternalAccessService
from skeleton.testing.applications import activate_app, open_app
from skeleton.testing.documents import pdf_engine_double
from skeleton.testing.external import acting_external
from skeleton.testing.jobs import run_pending_jobs
from tests.support import portal_scenario

BODY = "Atesto que a paciente esteve em consulta; afastamento de 2 dias."


def service():
    return RecordsService()


def issued(clinic, chart, key, *, pdf=True):
    with clinic.as_user(clinic.a.doctor) as doctor:
        info = service().draft_document(
            actor=doctor, chart_id=chart.sysid, kind="med_records.certificate", idempotency_key=key
        )
        info = service().update_document(
            actor=doctor,
            document_id=info.header.sysid,
            title="Atestado médico",
            body=BODY,
            expected_revision=info.header.revision,
        )
        document = service().issue_document(
            actor=doctor, document_id=info.header.sysid, expected_revision=info.header.revision
        )
        if pdf:
            service().issue_document_pdf(actor=doctor, document_id=document.header.sysid, idempotency_key=key)
    if pdf:
        with pdf_engine_double():
            run_pending_jobs()
    return document


def link(ready, *patients):
    PORTAL_LINKS.clear()
    with acting_external(ready.scenario.external, ready.org_a) as actor:
        PORTAL_LINKS[ExternalAccessService().me(actor=actor).sysid] = patients


class Ready:
    """The clinic, with the portal scenario, the two patients and their charts."""

    def __init__(self, clinic):
        self.clinic = clinic

    def __getattr__(self, name):
        return getattr(self.clinic, name)


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    grant_admin_reading(clinic)
    open_app("med_example")
    for organization in (clinic.org_a, clinic.org_b):
        activate_app("med_example", organization.pk)
    ready = Ready(clinic)
    ready.scenario = portal_scenario(clinic, "med_example")
    ready.patient = new_patient(clinic, full_name="Maria Portal")
    ready.other = new_patient(clinic, full_name="Outra Pessoa")
    ready.chart = open_chart(clinic, ready.patient)
    ready.other_chart = open_chart(clinic, ready.other)
    link(ready, ready.patient.sysid)
    yield ready
    PORTAL_LINKS.clear()


def test_the_person_lists_and_downloads_only_the_live_documents_of_the_linked_patient(ready):
    mine = issued(ready, ready.chart, "mine")
    theirs = issued(ready, ready.other_chart, "theirs")
    waiting = issued(ready, ready.chart, "waiting", pdf=False)
    with ready.as_user(ready.a.doctor) as doctor:
        draft = service().draft_document(
            actor=doctor, chart_id=ready.chart.sysid, kind="med_records.certificate", idempotency_key="draft"
        )
    with acting_external(ready.scenario.external, ready.org_a) as actor:
        listed = {item.sysid: item for item in service().portal_documents(actor=actor)}
        assert set(listed) == {mine.header.sysid, waiting.header.sysid}
        assert draft.header.sysid not in listed and theirs.header.sysid not in listed
        item = listed[mine.header.sysid]
        assert item.title == "Atestado médico" and item.code == mine.header.code and item.pdf_id is not None
        assert not item.signed and BODY not in repr(item) and listed[waiting.header.sysid].pdf_id is None
        url = service().portal_document_url(actor=actor, document_id=mine.header.sysid, pdf_id=item.pdf_id)
        assert url == reverse(
            "documents:portal-download", kwargs={"organization_id": ready.org_a.pk, "document_id": item.pdf_id}
        )
        for document, pdf in ((theirs.header.sysid, item.pdf_id), (waiting.header.sysid, item.pdf_id)):
            with pytest.raises(NotFound):
                service().portal_document_url(actor=actor, document_id=document, pdf_id=pdf)
    with ready.as_user(ready.a.admin):
        trail = AccessLog.objects.get(action="print_document", target_id=mine.header.sysid, origin="portal")
    assert trail.origin == "portal" and trail.actor_id == ready.scenario.external.pk
    with ready.as_user(ready.a.reception) as member, pytest.raises(Forbidden):
        service().portal_documents(actor=member)


def test_a_replaced_document_and_a_link_without_the_scope_leave_the_portal(ready):
    old = issued(ready, ready.chart, "old")
    with acting_external(ready.scenario.external, ready.org_a) as actor:
        (item,) = service().portal_documents(actor=actor)
    client = Client()
    client.force_login(ready.scenario.external)
    path = reverse("documents:portal-download", kwargs={"organization_id": ready.org_a.pk, "document_id": item.pdf_id})
    assert client.get(path).status_code == 200
    with ready.as_user(ready.a.doctor) as doctor:
        draft = service().replace_document(actor=doctor, document_id=old.header.sysid, idempotency_key="new")
        new = service().issue_document(
            actor=doctor, document_id=draft.header.sysid, expected_revision=draft.header.revision
        )
    assert client.get(path).status_code == 404  # Asked again: the replaced document is closed.
    with acting_external(ready.scenario.external, ready.org_a) as actor:
        assert [item.sysid for item in service().portal_documents(actor=actor)] == [new.header.sysid]
    link(ready, (ready.patient.sysid, ("appointments", "receipts")))
    with acting_external(ready.scenario.external, ready.org_a) as actor:
        assert service().portal_documents(actor=actor) == ()
