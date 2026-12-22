"""The event of a document's PDF asked for (#464), and the recipe to wait for it, as the core's queue keeps them.

Here and not in the app: they read the events, the queue and the registries of the core, which are not a
surface of an app.
"""

import pytest

from applications.med_records.tests.test_record_pdfs import chart, document_draft, issued, ready, service
from skeleton.events import registry as event_registry
from skeleton.events.models import DomainEvent
from skeleton.events.registry import Consumer
from skeleton.jobs import registry as job_registry
from skeleton.jobs.registry import JobType
from skeleton.service_api import Conflict, Forbidden, NotFound
from skeleton.tenancy.context import system_context
from skeleton.testing.documents import pdf_engine_double
from skeleton.testing.events import capture_events
from skeleton.testing.jobs import run_pending_jobs

__all__ = ["chart", "ready"]

REQUESTED = "med_records.document_pdf_requested"


def requests_in(events):
    return [event for event in events if event.event_type == REQUESTED]


def test_only_a_new_request_of_the_pdf_is_published_with_identifiers_alone(ready, chart):
    """#464: who tells the patient learns that the PDF was asked for, never what the document says."""
    document = issued(ready, chart)
    draft = document_draft(ready, chart, key="open")
    ids = {"actor": None, "document_id": document.header.sysid}

    def ask(key, **changes):
        with ready.as_user(ready.a.doctor) as doctor:
            return service().issue_document_pdf(**{**ids, "actor": doctor, **changes}, idempotency_key=key)

    with capture_events() as events:
        first = ask("pdf")
    (event,) = requests_in(events)
    assert event.record_sysid == document.header.sysid and event.actor_id == ready.a.doctor.pk
    assert dict(event.data) == {
        "code": document.header.code,
        "chart": str(chart.sysid),
        "patient": str(chart.patient_id),
    }
    with capture_events() as events:
        assert ask("pdf").sysid == first.sysid
        with pytest.raises(Conflict):
            ask("draft", document_id=draft.header.sysid)
        with ready.as_user(ready.b.doctor, ready.org_b) as other, pytest.raises(NotFound):
            service().issue_document_pdf(actor=other, document_id=document.header.sysid, idempotency_key="b")
    assert requests_in(events) == [], "a repeated key, a draft and another organization ask for nothing new"
    with capture_events() as events:
        assert ask("again").sysid != first.sysid
    assert len(requests_in(events)) == 1

    with capture_events() as events, pytest.raises(RuntimeError), ready.as_user(ready.a.doctor) as doctor:
        service().issue_document_pdf(actor=doctor, document_id=document.header.sysid, idempotency_key="undone")
        raise RuntimeError
    with ready.as_user(ready.a.doctor):
        assert DomainEvent.objects.filter(event_type=REQUESTED).count() == 2, "the caller's rollback undoes it"


def test_a_consumer_waits_for_the_pdf_in_a_job_of_who_asked_for_it(ready, chart, monkeypatch):
    """The recipe of docs/service-api.md (#464): the event, a job ``run_as="actor"`` and ``document_pdfs``."""
    seen = []

    def wait(*, actor, document_id):
        (pdf,) = service().document_pdfs(actor=actor, document_id=document_id)
        seen.append((actor.pk, pdf.state))
        if pdf.state != "available":
            raise RuntimeError("not yet")

    job = JobType(
        "med_records.test_wait", wait, {"document_id": "uuid"}, run_as="actor", max_attempts=3, owner_app="med_records"
    )

    def on_requested(envelope):
        job.enqueue(
            actor=envelope.actor_id,
            organization_id=envelope.organization_id,
            payload={"document_id": str(envelope.record_sysid)},
        )

    monkeypatch.setitem(job_registry._registry, job.code, job)
    consumer = Consumer(REQUESTED, "med_records.test_consumer", on_requested, owner_app="med_records")
    monkeypatch.setitem(event_registry._consumers, consumer.code, consumer)
    document = issued(ready, chart)
    with ready.as_user(ready.a.doctor) as doctor:
        service().issue_document_pdf(actor=doctor, document_id=document.header.sysid, idempotency_key="wait")
        (pending,) = service().document_pdfs(actor=doctor, document_id=document.header.sysid)
        assert pending.state == "pending"
    with pdf_engine_double():
        run_pending_jobs()
    assert seen == [(ready.a.doctor.pk, "available")]
    with system_context(reason="test", organization_id=ready.org_a.pk), pytest.raises(Forbidden):
        service().document_pdfs(actor=None, document_id=document.header.sysid)
