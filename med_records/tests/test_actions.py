"""The document editor acts as the encounter editor (#160), and "Atender" leads to one draft per appointment (#199)."""

import re

from django.test import Client
from django.urls import reverse

from applications.med_patients.service_api import PatientService
from applications.med_scheduling.service_api import SchedulingService

from ..service_api import RecordsService
from .helpers import book_arrived, register_doctor
from .test_refused_forms import chart, doctor, ready  # noqa: F401 - fixtures


def test_both_editors_put_the_primary_action_last_in_the_sticky_bar(ready, chart):  # noqa: F811
    with ready.as_user(ready.a.doctor) as actor:
        document = RecordsService().draft_document(
            actor=actor, chart_id=chart.sysid, kind="med_records.certificate", idempotency_key="d"
        )
        encounter = RecordsService().start_encounter(actor=actor, chart_id=chart.sysid, idempotency_key="e")
    for name, sysid in (("document_edit", document.header.sysid), ("encounter_edit", encounter.header.sysid)):
        html = doctor(ready).get(reverse(f"med_records:{name}", args=(ready.org_a.pk, sysid))).content.decode()
        bar = re.search(r'<div class="form-actions editor-actions">(.*?)</div>', html, re.S).group(1)
        # #464: the main action at the right end, as on every page; Enter in a field saves the draft.
        assert bar.index("btn-secondary") < bar.index("btn-primary"), name
        assert "data-unsaved-warning" in html and "med_records/med_records.js" in html, name


def client_of(user):
    client = Client()
    client.force_login(user)
    return client


def arrived(ready, chart, **kind):  # noqa: F811
    with ready.as_user(ready.a.reception) as actor:
        patient = PatientService().summary(actor=actor, patient_id=chart.patient_id)
    return book_arrived(ready, patient, register_doctor(ready), **kind)


def test_atender_then_continuar_atendimento_open_the_same_draft(ready, chart):  # noqa: F811
    """#199: "Atender" twice is one draft; once it exists, the appointment offers "Continuar atendimento"."""
    appointment = arrived(ready, chart, kind_code="avaliacao", kind_name="Avaliação nutricional")
    page = reverse("med_scheduling:appointment", args=(ready.org_a.pk, appointment.sysid))
    attend = reverse("med_records:attend", args=(ready.org_a.pk, appointment.sysid))
    client = client_of(ready.a.doctor)
    html = client.get(page).content.decode()
    assert f'action="{attend}"' in html and "Atender" in html and "Continuar atendimento" not in html
    first = client.post(attend)
    second = client.post(attend)
    assert first.status_code == second.status_code == 302 and first["Location"] == second["Location"]
    with ready.as_user(ready.a.doctor) as actor:
        drafts = RecordsService().appointment_drafts(actor=actor, appointment_id=appointment.sysid)
        draft = RecordsService().encounter(actor=actor, encounter_id=drafts.own_id)
    assert drafts.count == 1 and draft.header.kind == "assessment"
    assert first["Location"] == reverse("med_records:encounter_edit", args=(ready.org_a.pk, drafts.own_id))
    html = client.get(page).content.decode()
    assert "Continuar atendimento" in html and f'action="{attend}"' in html
    assert re.search(r'class="btn btn-primary"[^>]*>(?:<svg.*?</svg>)?Continuar atendimento', html, re.S)
    # The reception writes no clinical archive and is not the professional of the schedule: no action of the
    # records at all (#218), and its direct post is refused.
    with ready.as_user(ready.a.reception) as actor:
        assert [
            action.code
            for action in SchedulingService().appointment_actions(actor=actor, appointment_id=appointment.sysid)
            if action.code.startswith("med_records.")
        ] == []
    assert client_of(ready.a.reception).post(attend).status_code == 404


def test_the_encounter_list_says_the_appointment_and_the_professional(ready, chart):  # noqa: F811
    """#199: the draft from "Atender" shows its appointment and its author, never "—"."""
    appointment = arrived(ready, chart)
    client_of(ready.a.doctor).post(reverse("med_records:attend", args=(ready.org_a.pk, appointment.sysid)))
    html = (
        client_of(ready.a.doctor)
        .get(reverse("med_records:patient_section", args=(ready.org_a.pk, chart.patient_id)))
        .content.decode()
    )
    row = html[html.index('<ol class="records-line') :]
    row = row[: row.index("</li>")]
    assert f"Consulta {appointment.code} de" in row and ">Dra. Ana<" in row


def test_concluding_with_an_open_draft_warns_and_still_concludes(ready, chart):  # noqa: F811
    """#199: the conclusion warns about the open draft, with a link only for its author; it goes on when confirmed."""
    appointment = arrived(ready, chart)
    doctor_client = client_of(ready.a.doctor)
    doctor_client.post(reverse("med_records:attend", args=(ready.org_a.pk, appointment.sysid)))
    complete = reverse("med_scheduling:transition", args=(ready.org_a.pk, appointment.sysid, "complete"))
    draft_link = reverse("med_records:appointment_draft", args=(ready.org_a.pk, appointment.sysid))
    html = doctor_client.get(complete).content.decode()
    assert 'data-completion-warning="med_records.open_draft"' in html
    assert "O atendimento ainda está em rascunho e continua com você para assinar." in html
    assert f'href="{draft_link}">Abrir o rascunho</a>' in html and "Concluir mesmo assim" in html
    with ready.as_user(ready.a.doctor) as actor:
        own = RecordsService().appointment_drafts(actor=actor, appointment_id=appointment.sysid).own_id
    opened = doctor_client.get(draft_link)
    assert opened.status_code == 302
    assert opened["Location"] == reverse("med_records:encounter_edit", args=(ready.org_a.pk, own))
    # The reception reads the state only: no link, no clinical word, and the draft's page is not theirs.
    reception = client_of(ready.a.reception)
    html = reception.get(complete).content.decode()
    assert "Há um atendimento em rascunho" in html and draft_link not in html
    assert reception.get(draft_link).status_code == 404
    with ready.as_user(ready.a.reception) as actor:
        current = SchedulingService().appointment(actor=actor, appointment_id=appointment.sysid).appointment
    response = reception.post(complete, {"revision": current.revision})
    assert response.status_code == 302
    with ready.as_user(ready.a.reception) as actor:
        assert SchedulingService().appointment(actor=actor, appointment_id=appointment.sysid).appointment.status == (
            "completed"
        )


def test_concluding_without_a_draft_has_no_warning(ready, chart):  # noqa: F811
    appointment = arrived(ready, chart)
    complete = reverse("med_scheduling:transition", args=(ready.org_a.pk, appointment.sysid, "complete"))
    with ready.as_user(ready.a.reception) as actor:
        SchedulingService().start(
            actor=actor,
            appointment_id=appointment.sysid,
            expected_revision=SchedulingService()
            .appointment(actor=actor, appointment_id=appointment.sysid)
            .appointment.revision,
        )
    html = client_of(ready.a.reception).get(complete).content.decode()
    assert "data-completion-warning" not in html and "Concluir a consulta" in html


def test_the_editor_asks_the_return_of_its_appointment_without_the_record(ready, chart):  # noqa: F811
    """#203: "Pedir retorno" sends the days, the kind and a short note to the agenda, never the draft's text."""
    appointment = arrived(ready, chart)
    doctor_client = client_of(ready.a.doctor)
    editor = doctor_client.post(reverse("med_records:attend", args=(ready.org_a.pk, appointment.sysid)))["Location"]
    with ready.as_user(ready.a.doctor) as actor:
        own = RecordsService().appointment_drafts(actor=actor, appointment_id=appointment.sysid).own_id
    html = doctor_client.get(editor).content.decode()
    asking = reverse("med_records:encounter_return", args=(ready.org_a.pk, own))
    # #464: the agenda is read after the page, by the region of the editor.
    region = reverse("med_records:encounter_return_section", args=(ready.org_a.pk, own))
    assert f'data-deferred-url="{region}"' in html and 'name="return-days"' not in html
    html = doctor_client.get(region).content.decode()
    assert f'action="{asking}"' in html and 'name="return-days"' in html
    refused = doctor_client.post(asking, {"return-days": "0", "idempotency_key": "r1"})
    html = refused.content.decode()  # The form comes back in the page itself, with what was typed and the error.
    assert refused.status_code == 400 and "Retorno em" in html and 'name="return-days"' in html and region not in html
    with ready.as_user(ready.a.reception) as actor:
        assert SchedulingService().return_requests(actor=actor).items == ()
    response = doctor_client.post(
        asking, {"return-days": "30", "return-note": "Trazer exames", "idempotency_key": "r2"}
    )
    assert response.status_code == 302 and response["Location"] == editor
    with ready.as_user(ready.a.reception) as actor:
        (asked,) = SchedulingService().return_requests(actor=actor).items
    assert (asked.days, asked.note, asked.origin_id) == (30, "Trazer exames", appointment.sysid)
    assert "data-return-asked" in doctor_client.get(region).content.decode()
    # The reception does not write the draft: the route is not theirs.
    assert client_of(ready.a.reception).post(asking, {"return-days": "10"}).status_code == 404
    assert client_of(ready.a.reception).get(region).status_code == 404
    elsewhere = reverse("med_records:encounter_return_section", args=(ready.org_b.pk, own))
    assert client_of(ready.b.doctor).get(elsewhere).status_code == 404
