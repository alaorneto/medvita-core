"""Attend, document and see the exams without leaving the encounter (#464): the pages around the draft."""

import re
from datetime import timedelta
from unittest import mock

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from applications.med_scheduling.service_api import SchedulingService
from skeleton.service_api import Forbidden, NotFound

from ..models import AccessLog
from ..service_api import RecordsService
from .helpers import book_arrived, monday_at, new_patient, open_chart, prepare, register_doctor, save, start

NAME = "Joana Sem Sair"


def service():
    return RecordsService()


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


@pytest.fixture
def chart(ready):
    return open_chart(ready, new_patient(ready, full_name=NAME))


def client_of(user):
    client = Client()
    client.force_login(user)
    return client


def url(clinic, name, *args, side=None):
    return reverse(f"med_records:{name}", args=((side or clinic.a).organization.pk, *args))


def html_of(clinic, name, *args, user=None, query=""):
    page = client_of(user or clinic.a.doctor).get(url(clinic, name, *args) + query)
    assert page.status_code == 200, (name, page.status_code)
    return page.content.decode()


def signed(clinic, chart, text, *, key="old", **values):
    draft = save(clinic, start(clinic, chart, key=key, **values), "med_records.free_text", text=text)
    with clinic.as_user(clinic.a.doctor) as actor:
        return service().sign_encounter(
            actor=actor, encounter_id=draft.header.sysid, expected_revision=draft.header.revision
        )


def letter(clinic, chart, encounter=None, *, issue=True, text="Compareceu.", key="letter"):
    with clinic.as_user(clinic.a.doctor) as actor:
        info = service().draft_document(
            actor=actor,
            chart_id=chart.sysid,
            kind="med_records.certificate",
            title="Atestado",
            body=text,
            encounter_id=encounter.header.sysid if encounter else None,
            idempotency_key=key,
        )
        if not issue:
            return info
        return service().issue_document(
            actor=actor, document_id=info.header.sysid, expected_revision=info.header.revision
        )


# ---------------------------------------------------------------------------- beside the draft


def test_the_previous_encounter_is_read_beside_the_draft(ready, chart, subtests):
    old = signed(ready, chart, "conduta anterior")
    draft = start(ready, chart, key="now")
    region = url(ready, "encounter_previous", draft.header.sysid)
    with subtests.test("the editor names who is in the room and loads the last visit apart"):
        html = html_of(ready, "encounter_edit", draft.header.sysid)
        title = html.split("<title>")[1].split("</title>")[0]
        heading = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.S).group(1)
        assert NAME in heading and NAME not in title and region in html and "conduta anterior" not in html
    with subtests.test("the region shows the content and records the read"):
        html = html_of(ready, "encounter_previous", draft.header.sysid)
        assert "conduta anterior" in html and url(ready, "encounter", old.header.sysid) in html
        with ready.as_user(ready.a.doctor):
            assert AccessLog.objects.filter(action="view_encounter", target_id=old.header.sysid).exists()
    with subtests.test("the first visit says so"):
        first = start(ready, open_chart(ready, new_patient(ready, full_name="Primeira Vez")), key="first")
        assert "conduta anterior" not in html_of(ready, "encounter_previous", first.header.sysid)
    with subtests.test("who does not write the draft does not get it"):
        assert client_of(ready.a.reception).get(region).status_code == 404
        other = reverse("med_records:encounter_previous", args=(ready.org_b.pk, draft.header.sysid))
        assert client_of(ready.b.doctor).get(other).status_code == 404
        for user, organization in ((ready.a.reception, ready.org_a), (ready.b.doctor, ready.org_b)):
            with ready.as_user(user, organization) as actor, pytest.raises(NotFound):
                service().previous_encounter(actor=actor, encounter_id=draft.header.sysid)


def test_the_correction_shows_the_signed_record_beside_and_the_record_warns_of_it(ready, chart):
    old = signed(ready, chart, "texto assinado")
    with ready.as_user(ready.a.doctor) as actor:
        fix = service().add_addendum(
            actor=actor, encounter_id=old.header.sysid, text="texto certo", idempotency_key="fix"
        )
    assert "texto assinado" in html_of(ready, "encounter_previous", fix.header.sysid)
    assert "Leia junto" not in html_of(ready, "encounter", old.header.sysid)
    with ready.as_user(ready.a.doctor) as actor:
        service().sign_encounter(actor=actor, encounter_id=fix.header.sysid, expected_revision=fix.header.revision)
    html = html_of(ready, "encounter", old.header.sysid)
    assert "Tem 1 correção. Leia junto com este registro." in html and "Ver a correção" in html
    chart_page = html_of(ready, "patient_section", chart.patient_id)
    assert "Com correção" in chart_page


def test_a_document_opens_inside_the_encounter_and_comes_back_to_it(ready, chart, subtests):
    draft = save(ready, start(ready, chart), "med_records.free_text", text="gravado")
    edit = url(ready, "encounter_edit", draft.header.sysid)
    with subtests.test("the button saves what was typed and opens the editor of the kind"):
        (section,) = draft.sections
        done = client_of(ready.a.doctor).post(
            edit,
            {
                "action": "document:med_records.certificate",
                "revision": draft.header.revision,
                "cards": 1,
                "s0-section": section.sysid,
                "s0-text": "digitado agora",
            },
        )
        with ready.as_user(ready.a.doctor) as actor:
            (document,) = service().documents(actor=actor, chart_id=chart.sysid)
            saved = service().encounter(actor=actor, encounter_id=draft.header.sysid)
        assert done["Location"] == url(ready, "document_edit", document.sysid)
        assert document.encounter_id == draft.header.sysid and document.kind == "med_records.certificate"
        assert saved.sections[0].text == "digitado agora"
        assert edit in html_of(ready, "document_edit", document.sysid)
    with subtests.test("issued, straight back to the encounter, which lists it"):
        with ready.as_user(ready.a.doctor) as actor:
            info = service().update_document(
                actor=actor,
                document_id=document.sysid,
                title="Atestado",
                body="Compareceu hoje.",
                expected_revision=document.revision,
            )
        done = client_of(ready.a.doctor).post(
            url(ready, "document_issue", document.sysid), {"revision": info.header.revision}
        )
        assert done["Location"] == edit
        html = html_of(ready, "encounter_edit", draft.header.sysid)
        assert info.header.code in html and url(ready, "document_print", document.sysid) in html
    with subtests.test("an unknown kind is refused and nothing is created"):
        current = service_info(ready, draft.header.sysid)
        client_of(ready.a.doctor).post(
            edit, {"action": "document:x.y", "revision": current.header.revision, "cards": 0}
        )
        with ready.as_user(ready.a.doctor) as actor:
            assert len(service().documents(actor=actor, chart_id=chart.sysid)) == 1


def service_info(clinic, encounter_id):
    with clinic.as_user(clinic.a.doctor) as actor:
        return service().encounter(actor=actor, encounter_id=encounter_id)


def test_a_document_outside_an_encounter_stays_on_its_own_page(ready, chart):
    info = letter(ready, chart, issue=False)
    done = client_of(ready.a.doctor).post(
        url(ready, "document_issue", info.header.sysid), {"revision": info.header.revision}
    )
    assert done["Location"] == url(ready, "document", info.header.sysid)


def test_the_review_says_what_is_sealed_what_goes_along_and_what_stays(ready, chart):
    draft = save(ready, start(ready, chart), "med_records.free_text", text="conteúdo a selar")
    waiting = letter(ready, chart, draft, issue=False)
    html = html_of(ready, "encounter_sign", draft.header.sysid)
    assert "conteúdo a selar" in html and "O atendimento assinado não muda mais nem é excluído." in html
    assert f"Atestado ({waiting.header.code}) continua em rascunho" in html and "Voltar ao atendimento" in html


def test_after_signing_the_next_patient_of_the_day_is_the_main_action(ready):
    doctor = register_doctor(ready)
    first, second = (new_patient(ready, full_name=name) for name in (NAME, "Bruno Seguinte"))
    booked = book_arrived(ready, first, doctor)
    with ready.as_user(ready.a.reception) as actor:
        SchedulingService().book(
            actor=actor,
            schedule_id=booked.schedule_id,
            patient_id=second.sysid,
            appointment_type_id=booked.appointment_type_id,
            starts_at=monday_at(9, 30),
            idempotency_key="second",
        )
    with mock.patch("django.utils.timezone.now", return_value=monday_at(9, 10)):
        done = signed(ready, open_chart(ready, first), "feito", appointment_id=booked.sysid)
        html = html_of(ready, "encounter", done.header.sysid)
        assert "Próximo paciente: Bruno, 09:30" in html and "Seguinte" not in html.split("</title>")[0]
    # Days later it is a record to read: no next patient.
    with mock.patch("django.utils.timezone.now", return_value=monday_at(9, 10) + timedelta(days=2)):
        assert "Próximo paciente" not in html_of(ready, "encounter", done.header.sysid)


# ------------------------------------------------------------------------------ back to where one was


@pytest.mark.parametrize("kind", ["allergy", "medication"])
def test_adding_to_the_lists_goes_back_to_where_the_person_was(ready, chart, kind):
    draft = start(ready, chart)
    back = url(ready, "encounter_edit", draft.header.sysid)
    page = url(ready, "list_add", chart.sysid, kind)
    html = client_of(ready.a.doctor).get(page, {"next": back}).content.decode()
    assert f'name="next" value="{back}"' in html and f'href="{back}"' in html
    values = {
        "allergy": {"substance": "Látex", "category": "environment", "severity": "mild"},
        "medication": {"name": "Losartana"},
    }[kind]
    typed = {f"{kind}-{name}": value for name, value in values.items()}
    done = client_of(ready.a.doctor).post(page, {**typed, "next": back, "idempotency_key": "add"})
    assert done.status_code == 302 and done["Location"] == back, done.content.decode()[:2000]


def test_a_return_outside_the_apps_of_the_organization_is_ignored(ready, chart):
    page = url(ready, "list_add", chart.sysid, "allergy")
    lists = url(ready, "lists", chart.sysid)
    mine, theirs = f"/o/{ready.org_a.pk}/apps/", f"/o/{ready.org_b.pk}/apps/med_records/"
    for bad in (
        "https://mal.example/",
        "//mal.example/",
        "/\\mal.example",
        theirs,
        "/platform/",
        f"{mine}../admin/",
        f"{mine}%2e%2e/admin/",
        f"{mine}x\\y",
        "javascript:alert(1)",
    ):
        html = client_of(ready.a.doctor).get(page, {"next": bad}).content.decode()
        assert 'name="next"' not in html and f'href="{lists}"' in html, bad


# ------------------------------------------------------------------------------------- the routine


def test_the_menu_opens_the_drafts_and_the_search_is_there(ready, chart):
    client = client_of(ready.a.doctor)
    assert client.get(url(ready, "home"))["Location"] == url(ready, "drafts")
    draft = start(ready, chart)
    later = timezone.now() + timedelta(days=5)
    with mock.patch("django.utils.timezone.now", return_value=later):
        html = html_of(ready, "drafts")
    assert "1 rascunho: 1 atendimento. O mais antigo espera há 5 dias." in html
    assert "Continuar" in html and url(ready, "encounter_edit", draft.header.sysid) in html
    assert url(ready, "search") in html
    assert client_of(ready.a.reception).get(url(ready, "drafts")).status_code == 404


def test_the_trail_is_read_by_person_and_by_period(ready, chart):
    from .helpers import grant_admin_reading

    grant_admin_reading(ready)
    with ready.as_user(ready.a.doctor) as actor:
        service().chart_summary(actor=actor, chart_id=chart.sysid)
    with ready.as_user(ready.a.admin) as actor:
        service().chart_summary(actor=actor, chart_id=chart.sysid)
        people = service().access_log_people(actor=actor, chart_id=chart.sysid)
        assert set(people) == {ready.a.doctor.pk, ready.a.admin.pk}
        only = service().access_log(actor=actor, chart_id=chart.sysid, person_id=ready.a.doctor.pk)
        assert {entry.actor_id for entry in only.items} == {ready.a.doctor.pk}
        future = timezone.now() + timedelta(days=1)
        assert service().access_log(actor=actor, chart_id=chart.sysid, since=future).items == ()
    page = url(ready, "access_log", chart.sysid)
    admin = client_of(ready.a.admin)
    assert admin.get(page, {"pessoa": str(ready.a.doctor.pk), "periodo": "7"}).status_code == 200
    with mock.patch("django.utils.timezone.now", return_value=timezone.now() + timedelta(days=61)):
        later = client_of(ready.a.admin)
        assert "Nenhuma leitura" in later.get(page).content.decode()
        assert "Nenhuma leitura" not in later.get(page, {"periodo": "all"}).content.decode()
    assert client_of(ready.a.doctor).get(page).status_code == 404
    with ready.as_user(ready.a.doctor) as actor, pytest.raises(Forbidden):
        service().access_log_people(actor=actor, chart_id=chart.sysid)
    with ready.as_user(ready.b.doctor, ready.org_b) as actor, pytest.raises(NotFound):
        service().access_log_people(actor=actor, chart_id=chart.sysid)
