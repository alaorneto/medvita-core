""" "Exames novos" (#464): the results of the own orders, the seen mark, the notice and the row of the home."""

import re
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from skeleton.service_api import Conflict, Forbidden, NotFound
from skeleton.service_api.notifications import NotificationService
from skeleton.testing.jobs import run_pending_jobs
from skeleton.testing.service_api import assert_rejects_other_actor, assert_unavailable_when_disabled

from ..models import AccessLog, LabResultSeen
from ..service_api import RecordsService
from .helpers import grant_admin_reading, new_patient, open_chart, prepare
from .test_lab_page import CATALOG, ago, marker_ref

NAME = "Maria Exame Novo"
# Health data that a notice, a title, a message or an address never carries.
CLINICAL = ("Ferritina", "ferritin", "TSH", "10,5", "10.5", "ng/mL", "Exame Novo", "fora da faixa")


def service():
    return RecordsService()


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    # The administrator is the colleague who enters the results of the doctor's order (#218: once granted).
    grant_admin_reading(clinic)
    call_command("load_lab_catalog", str(CATALOG), "--version", "v1", "--confirm")
    return clinic


def ordered(clinic, chart, codes=("ferritin", "tsh"), *, side=None, author=None):
    """An issued order of ``codes`` by ``author`` (the doctor)."""
    side = side or clinic.a
    author = author or side.doctor
    refs = tuple(marker_ref(clinic, code, side) for code in codes)
    with clinic.as_user(author, side.organization) as actor:
        info = service().draft_lab_order(actor=actor, chart_id=chart.sysid, idempotency_key=uuid4().hex)
        info = service().add_lab_order_items(
            actor=actor, order_id=info.header.sysid, marker_refs=refs, expected_revision=info.header.revision
        )
        return service().issue_lab_order(
            actor=actor, order_id=info.header.sysid, expected_revision=info.header.revision
        )


def answered(clinic, chart, order, values, *, side=None, user=None, days=0, confirm=True):
    """The results of ``order``, entered and confirmed by ``user`` (the colleague)."""
    side = side or clinic.a
    refs = {code: marker_ref(clinic, code, side) for code in values}
    with clinic.as_user(user or side.admin, side.organization) as actor:
        info = service().draft_lab_results(
            actor=actor,
            chart_id=chart.sysid,
            collected_on=ago(days),
            order_id=order.header.sysid if order else None,
            idempotency_key=uuid4().hex,
        )
        for code, value in values.items():
            info = service().set_lab_result(
                actor=actor,
                result_set_id=info.header.sysid,
                marker_ref=refs[code],
                value=value,
                expected_revision=info.header.revision,
            )
        if not confirm:
            return info
        return service().confirm_lab_results(
            actor=actor, result_set_id=info.header.sysid, expected_revision=info.header.revision
        )


@pytest.fixture
def case(ready):
    patient = new_patient(ready, full_name=NAME, sex="female", birth_date=ago(30 * 365))
    chart = open_chart(ready, patient)
    order = ordered(ready, chart)
    results = answered(ready, chart, order, {"tsh": "2,1", "ferritin": "10,5"})
    return SimpleNamespace(patient=patient, chart=chart, order=order, results=results, sysid=results.header.sysid)


def mark(clinic, sysid, user=None, organization=None):
    with clinic.as_user(user or clinic.a.doctor, organization or clinic.org_a) as actor:
        return service().mark_lab_results_seen(actor=actor, result_set_id=sysid)


def new(clinic, user=None):
    with clinic.as_user(user or clinic.a.doctor) as actor:
        return service().new_lab_results(actor=actor)


def listed(clinic, *, seen=False, user=None):
    with clinic.as_user(user or clinic.a.doctor) as actor:
        return service().ordered_lab_results(actor=actor, seen=seen)


def client_of(user):
    client = Client()
    client.force_login(user)
    return client


def text_of(html):
    """The page without its tags: a date is a ``<time>`` in the middle of the sentence."""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html))


def notices(clinic, user):
    with clinic.as_user(user) as actor:
        found = NotificationService().inbox(actor=actor).items
    return [item for item in found if item.type_code == "med_records.lab_results_ready"]


def address(clinic, name="exams_new", *args):
    return reverse(f"med_records:{name}", args=(clinic.org_a.pk, *args))


# ------------------------------------------------------------------------------------ the services


def test_only_who_ordered_has_the_result_to_see_and_marks_it(ready, case, subtests):
    with subtests.test("the orderer"):
        counted = new(ready)
        assert (counted.sets, counted.results) == (1, 2) and counted.since is not None
        (item,) = listed(ready)
        assert item.header.sysid == case.sysid and item.out_of_range == 1 and item.seen_at is None
        assert [result.marker_code for result in item.results][0] == "ferritin", "out of the range first"
    with subtests.test("the colleague of the same archive has nothing to see and cannot mark"):
        assert new(ready, ready.a.admin).results == 0 and listed(ready, user=ready.a.admin) == ()
        with pytest.raises(Forbidden):
            mark(ready, case.sysid, ready.a.admin)
    with subtests.test("who reads no archive"):
        assert new(ready, ready.a.reception).results == 0
        with pytest.raises(NotFound):
            mark(ready, case.sysid, ready.a.reception)
    with subtests.test("another organization"):
        with pytest.raises(NotFound):
            mark(ready, case.sysid, ready.b.doctor, ready.org_b)
        with ready.as_user(ready.b.doctor, ready.org_b) as actor:
            assert service().ordered_lab_results(actor=actor) == ()
            assert LabResultSeen.objects.count() == 0
    with subtests.test("marked once, the first time stays"):
        first = mark(ready, case.sysid)
        assert mark(ready, case.sysid) == first
        with ready.as_user(ready.a.doctor):
            (row,) = LabResultSeen.objects.all()
            assert (row.person_id, row.result_set_id, row.organization_id) == (
                ready.a.doctor.pk,
                case.sysid,
                ready.org_a.pk,
            )
        assert new(ready).results == 0 and listed(ready) == ()
        assert [item.header.sysid for item in listed(ready, seen=True)] == [case.sysid]


def test_a_draft_is_not_marked_and_the_own_confirmation_counts_as_seen(ready, case):
    draft = answered(ready, case.chart, case.order, {"tsh": "3"}, user=ready.a.doctor, confirm=False)
    with pytest.raises(Conflict) as refused:
        mark(ready, draft.header.sysid)
    assert refused.value.code == "not_confirmed"
    with ready.as_user(ready.a.doctor) as actor:
        done = service().confirm_lab_results(
            actor=actor, result_set_id=draft.header.sysid, expected_revision=draft.header.revision
        )
    assert done.header.sysid not in [item.header.sysid for item in listed(ready)]
    alone = answered(ready, case.chart, None, {"tsh": "4"})
    assert alone.header.sysid not in [item.header.sysid for item in listed(ready)], "no order, nobody to see it"


def test_a_correction_is_new_again_and_takes_the_place_of_the_corrected(ready, case):
    mark(ready, case.sysid)
    with ready.as_user(ready.a.admin) as actor:
        fixed = service().supersede_lab_results(actor=actor, result_set_id=case.sysid, idempotency_key="fix")
        fixed = service().confirm_lab_results(
            actor=actor, result_set_id=fixed.header.sysid, expected_revision=fixed.header.revision
        )
    assert [item.header.sysid for item in listed(ready)] == [fixed.header.sysid]


def test_the_reads_go_to_the_trail_and_the_count_does_not(ready, case):
    def reads():
        with ready.as_user(ready.a.doctor):
            return AccessLog.objects.filter(actor=ready.a.doctor, action="view_lab_results").count()

    before = reads()
    new(ready)
    assert reads() == before
    listed(ready)
    assert reads() == before + 1


def test_the_previous_value_and_the_results_of_an_order(ready, case):
    with ready.as_user(ready.a.doctor) as actor:
        assert service().lab_previous_results(actor=actor, result_set_id=case.sysid) == ()
        found = service().lab_order_results(actor=actor, order_id=case.order.header.sysid)
    assert {item.result_set_id for item in found} == {case.sysid} and len(found) == 2
    older = answered(ready, case.chart, None, {"ferritin": "8"}, days=40)
    with ready.as_user(ready.a.doctor) as actor:
        ((ref, point),) = service().lab_previous_results(actor=actor, result_set_id=case.sysid)
        assert service().lab_previous_results(actor=actor, result_set_id=older.header.sysid) == ()
    assert ref == marker_ref(ready, "ferritin") and (point.value, point.collected_on) == ("8", ago(40))
    for name, values in (
        ("lab_previous_results", {"result_set_id": case.sysid}),
        ("lab_order_results", {"order_id": case.order.header.sysid}),
    ):
        for user, organization in ((ready.a.reception, ready.org_a), (ready.b.doctor, ready.org_b)):
            with ready.as_user(user, organization) as actor, pytest.raises(NotFound):
                getattr(service(), name)(actor=actor, **values)


def test_the_contract_of_the_new_methods(ready, case):
    subjects = {
        "new_lab_results": {},
        "ordered_lab_results": {},
        "mark_lab_results_seen": {"result_set_id": case.sysid},
        "lab_previous_results": {"result_set_id": case.sysid},
        "lab_order_results": {"order_id": case.order.header.sysid},
    }
    calls = {
        name: lambda actor, name=name, values=values: getattr(service(), name)(actor=actor, **values)
        for name, values in subjects.items()
    }
    with ready.as_user(ready.a.doctor):
        for call in calls.values():
            assert_rejects_other_actor(lambda c=call: c(ready.a.admin))
    for name in ("new_lab_results", "mark_lab_results_seen"):
        assert_unavailable_when_disabled(
            ready.caller(calls[name], ready.a.doctor), disabled=lambda: ready.app_disabled("med_records")
        )


# -------------------------------------------------------------------------------------- the notice


def test_the_notice_goes_to_who_ordered_and_says_nothing_of_the_exam_nor_the_patient(ready, case):
    run_pending_jobs()
    (notice,) = notices(ready, ready.a.doctor)
    assert notice.title == f"Resultado de exame disponível: {case.results.header.code}"
    shown = " ".join((notice.title, notice.body, str(notice.snapshot), str(notice.payload)))
    assert not [word for word in CLINICAL if word in shown] and str(case.patient.sysid) not in shown
    assert case.patient.code not in shown
    assert notices(ready, ready.a.admin) == [], "not to who confirmed"
    opened = client_of(ready.a.doctor).get(reverse("notifications:open", args=(ready.org_a.pk, notice.sysid)))
    assert opened.status_code == 302 and opened["Location"] == address(ready, "lab_results", case.sysid)


def test_the_own_confirmation_and_a_result_without_an_order_tell_nobody(ready):
    chart = open_chart(ready, new_patient(ready, sex="female", birth_date=ago(30 * 365)))
    answered(ready, chart, ordered(ready, chart), {"tsh": "2"}, user=ready.a.doctor)
    answered(ready, chart, None, {"tsh": "2"})
    run_pending_jobs()
    assert notices(ready, ready.a.doctor) == []


# --------------------------------------------------------------------------------------- the pages


def test_the_list_shows_what_arrived_and_marks_it_from_the_row(ready, case):
    client = client_of(ready.a.doctor)
    page = client.get(address(ready))
    html = page.content.decode()
    title = html.split("<title>")[1].split("</title>")[0]
    assert page.status_code == 200 and "no-store" in page["Cache-Control"]
    assert html.index("Ferritina") < html.index("TSH") and NAME in html and "10,5 ng/mL" in html
    assert "2 resultados por ver, 1 fora da faixa" in html and "Exames novos" in title and NAME not in title
    done = client.post(address(ready, "lab_results_seen", case.sysid), {"from": "list"}, follow=True)
    after = done.content.decode()
    assert done.redirect_chain[0][0] == address(ready)
    assert "Resultado marcado como visto." in after and "Nenhum resultado por ver" in after
    assert "Quando um exame que você pediu tiver resultado" in after
    assert "Ferritina" in client.get(address(ready) + "?show=seen").content.decode()


def test_the_pages_refuse_who_does_not_read_or_did_not_order(ready, case):
    assert client_of(ready.a.reception).get(address(ready)).status_code == 404
    mark_url = address(ready, "lab_results_seen", case.sysid)
    assert client_of(ready.a.reception).post(mark_url).status_code == 404
    assert client_of(ready.a.admin).post(mark_url).status_code == 404
    assert client_of(ready.a.doctor).get(mark_url).status_code == 405
    other = reverse("med_records:lab_results_seen", args=(ready.org_b.pk, case.sysid))
    assert client_of(ready.b.doctor).post(other).status_code == 404
    with ready.as_user(ready.a.doctor):
        assert LabResultSeen.objects.count() == 0


def test_the_results_page_says_whether_it_was_seen_and_puts_the_previous_value_beside(ready, case):
    answered(ready, case.chart, None, {"ferritin": "8"}, days=40)
    client = client_of(ready.a.doctor)
    page = address(ready, "lab_results", case.sysid)
    html = client.get(page).content.decode()
    assert "Por ver" in html and "Marcar como visto" in html
    assert "Marcar retorno" not in html, "no schedule of the doctor's to book in"
    assert "Anterior" in html and f"{ago(40):%d/%m/%Y}" in text_of(html) and "8 ng/mL" in html
    assert html.index("Ferritina") < html.index("TSH")
    colleague = client_of(ready.a.admin).get(page).content.decode()
    assert "Marcar como visto" not in colleague and "Por ver" not in colleague
    html = client.post(address(ready, "lab_results_seen", case.sysid), follow=True).content.decode()
    assert "Marcar como visto" not in html and "Visto" in html


def test_the_order_leads_to_the_result_that_arrived(ready, case):
    html = client_of(ready.a.doctor).get(address(ready, "lab_order", case.order.header.sysid)).content.decode()
    assert f"Resultado de {ago(0):%d/%m/%Y}" in text_of(html) and address(ready, "lab_results", case.sysid) in html
    assert "Sem resultado" not in html
    waiting = ordered(ready, case.chart, ("tsh",))
    html = client_of(ready.a.doctor).get(address(ready, "lab_order", waiting.header.sysid)).content.decode()
    assert "Sem resultado" in html


def test_the_home_counts_the_new_exams_without_naming_them(ready, case):
    from skeleton.testing.slots import resolve_slot_for

    def rows(user):
        found = resolve_slot_for(
            "med_patients.home_to_finish", actor=user, organization=ready.org_a, organization_id=ready.org_a.pk
        )
        return [
            row for item in found if item.contribution.name == "med_records.home_new_exams" for row in item.data["rows"]
        ]

    (row,) = rows(ready.a.doctor)
    assert row["title"] == "2 exames por ver" and row["action"]["url"] == address(ready)
    assert not [word for word in CLINICAL if word in str(row)]
    assert rows(ready.a.admin) == [] and rows(ready.a.reception) == []
    mark(ready, case.sysid)
    assert rows(ready.a.doctor) == []


def test_the_age_of_the_waiting_result_does_not_change_the_order(ready, case):
    """Out of the range first, whatever the day it arrived."""
    fine = answered(ready, case.chart, ordered(ready, case.chart, ("tsh",)), {"tsh": "2"}, days=3)
    assert [item.header.sysid for item in listed(ready)] == [case.sysid, fine.header.sysid]
