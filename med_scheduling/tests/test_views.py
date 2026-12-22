"""Pages of the scheduling app: booking and attendance through the screens, authorization, safe HTML."""

import re
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from django.test import Client
from django.urls import reverse

from applications.med_patients.service_api import PatientService

from ..service_api import AvailabilityRuleInput, ScheduleTypeInput, SchedulingService
from .booking import SP, at, book, prepare
from .helpers import new_patient, setup_patients

INLINE_SCRIPT = re.compile(r"<script(?![^>]*\bsrc=)", re.IGNORECASE)
UNSAFE = re.compile(r"\sstyle=|\son[a-z]+=", re.IGNORECASE)
APP_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def url(ready, name, *args, organization=None):
    return reverse(f"med_scheduling:{name}", args=((organization or ready.org_a).pk, *args))


def assert_safe(response):
    assert response.status_code == 200, response.status_code
    html = response.content.decode()
    assert not INLINE_SCRIPT.search(html), "inline script"
    assert not UNSAFE.search(html), "style= or on*= attribute"
    title = re.search(r"<title>(.*?)</title>", html, re.S).group(1)
    assert "·" in title
    return html


def detail(ready, appointment_id, user=None):
    with ready.as_user(user or ready.a.reception) as actor:
        return SchedulingService().appointment(actor=actor, appointment_id=appointment_id).appointment


def test_pages_use_only_the_services():
    source = (APP_DIR / "views.py").read_text(encoding="utf-8")
    assert ".objects" not in source and "authorized_queryset" not in source and "from .services" not in source
    # Every page is on the practice's clock: none takes the core's decorator directly.
    assert "@tenant_page" not in source and source.count("@practice_page") >= 23


def test_every_page_renders_safe_html(ready, subtests):
    appointment = book(ready, 9)
    client = client_for(ready.a.admin)
    pages = {
        "day": url(ready, "day") + f"?date={ready.monday:%Y-%m-%d}",
        "week": url(ready, "week", ready.schedule.sysid) + f"?start={ready.monday:%Y-%m-%d}",
        "book": url(ready, "book") + f"?patient={ready.patient.sysid}",
        "appointment": url(ready, "appointment", appointment.sysid),
        "reception": url(ready, "reception"),
        "queue": url(ready, "queue", ready.schedule.sysid, ready.monday.isoformat()),
        "waitlist": url(ready, "waitlist"),
        "schedules": url(ready, "schedules"),
        "schedule": url(ready, "schedule", ready.schedule.sysid),
        "schedule-block": url(ready, "schedule-block", ready.schedule.sysid),
        "day-exception": url(ready, "day-exception", ready.schedule.sysid) + f"?date={ready.monday:%Y-%m-%d}",
        "patient_section": url(ready, "patient_section", ready.patient.sysid),
        # Configurações › Agenda médica (#238): one page per concept, one form per page.
        "settings-practice": url(ready, "settings-practice"),
        "settings-professionals": url(ready, "settings-professionals"),
        "settings-professional-new": url(ready, "settings-professional-new"),
        "settings-professional": url(ready, "settings-professional", ready.doctor.sysid),
        "settings-rooms": url(ready, "settings-rooms"),
        "settings-room-new": url(ready, "settings-room-new"),
        "settings-types": url(ready, "settings-types"),
        "settings-type-new": url(ready, "settings-type-new"),
        "settings-type": url(ready, "settings-type", ready.kind.sysid),
        "settings-schedules": url(ready, "settings-schedules"),
        "settings-schedule-new": url(ready, "settings-schedule-new"),
        "settings-schedule": url(ready, "settings-schedule", ready.schedule.sysid),
        "settings-schedule-periods": url(ready, "settings-schedule-periods", ready.schedule.sysid),
        "settings-schedule-slot": url(ready, "settings-schedule-slot", ready.schedule.sysid),
        "settings-schedule-types": url(ready, "settings-schedule-types", ready.schedule.sysid),
        "settings-schedule-online": url(ready, "settings-schedule-online", ready.schedule.sysid),
        "settings-schedule-access": url(ready, "settings-schedule-access", ready.schedule.sysid),
        "settings-period": url(ready, "settings-period", ready.schedule.sysid, grid(ready)[0].sysid),
        # The steps of the clinic setup (#242), each one done for this clinic.
        "setup": url(ready, "setup"),
        "setup-professionals": url(ready, "setup-professionals"),
        "setup-types": url(ready, "setup-types"),
        "setup-schedules": url(ready, "setup-schedules"),
    }
    for name, address in pages.items():
        with subtests.test(page=name):
            assert_safe(client.get(address))
    with subtests.test("the entry of Configurações › Agenda médica leads to its first tab"):
        response = client.get(url(ready, "settings"))
        assert (response.status_code, response["Location"]) == (302, url(ready, "settings-practice"))
        assert client.post(url(ready, "settings")).status_code == 405


def test_book_and_attend_through_the_pages(ready, monkeypatch):
    # Monday morning on the practice's clock: the arrival is registered on the day (#205).
    monkeypatch.setattr("django.utils.timezone.now", lambda: at(ready, 8))
    client = client_for(ready.a.reception)
    query = {
        "patient": ready.patient.sysid,
        "schedule": ready.schedule.sysid,
        "appointment_type": ready.kind.sysid,
        "day": ready.monday.isoformat(),
    }
    html = assert_safe(client.get(url(ready, "book"), query))
    offered = {datetime.fromisoformat(value): value for value in re.findall(r'name="slot" value="([^"]+)"', html)}
    slot = offered[at(ready, 10)]
    response = client.post(
        url(ready, "book"), {**query, "slot": slot, "payment_kind": "private", "idempotency_key": "page-book"}
    )
    assert response.status_code == 302
    with ready.as_user(ready.a.reception) as actor:
        (row,) = SchedulingService().appointments(actor=actor, patient_id=ready.patient.sysid).items
    assert row.starts_at == at(ready, 10)

    page = assert_safe(client.get(url(ready, "appointment", row.sysid)))
    assert "Maria Paciente Secreta" in page and "Registrar chegada" in page

    for name in ("confirm", "check_in"):
        current = detail(ready, row.sysid)
        response = client.post(url(ready, "transition", row.sysid, name), {"revision": current.revision})
        assert response.status_code == 302
    assert detail(ready, row.sysid).status == "arrived"
    reception = assert_safe(client.get(url(ready, "reception")))
    assert "Maria Paciente Secreta" in reception or "Aguardando" in reception

    stale = client.post(url(ready, "transition", row.sysid, "start"), {"revision": 1}, follow=True)
    assert "mudou desde que a página abriu" in stale.content.decode()
    assert detail(ready, row.sysid).status == "arrived"

    # #119: cancelling asks first, with the reason on the confirmation page; the GET changes nothing.
    asked = assert_safe(client.get(url(ready, "cancel", row.sysid)))
    assert "Cancelar a consulta" in asked and 'name="reason"' in asked and "Maria Paciente Secreta" in asked
    assert detail(ready, row.sysid).status == "arrived"
    unexplained = client.post(
        url(ready, "cancel", row.sysid), {"reason": "", "revision": detail(ready, row.sysid).revision}
    )
    assert unexplained.status_code == 400 and detail(ready, row.sysid).status == "arrived"
    current = detail(ready, row.sysid)
    response = client.post(
        url(ready, "cancel", row.sysid), {"reason": "patient", "note": "", "revision": current.revision}
    )
    assert response.status_code == 302
    assert detail(ready, row.sysid).status == "cancelled"
    assert client.get(url(ready, "cancel", row.sysid)).status_code == 404  # Nothing left to cancel.


def test_final_transitions_ask_first(ready, monkeypatch):
    monkeypatch.setattr("django.utils.timezone.now", lambda: at(ready, 8))  # The day of the arrival (#205).
    appointment = book(ready, 9)
    client = client_for(ready.a.reception)
    page = assert_safe(client.get(url(ready, "appointment", appointment.sysid)))
    no_show = url(ready, "transition", appointment.sysid, "mark_no_show")
    # A future appointment cannot be a no-show yet: the page does not offer it, the confirmation is 404.
    assert no_show not in page and client.get(no_show).status_code == 404
    assert client.get(url(ready, "transition", appointment.sysid, "confirm")).status_code == 405
    for name in ("confirm", "check_in", "start"):
        current = detail(ready, appointment.sysid)
        assert (
            client.post(url(ready, "transition", appointment.sysid, name), {"revision": current.revision}).status_code
            == 302
        )
    complete = url(ready, "transition", appointment.sysid, "complete")
    assert f'href="{complete}"' in assert_safe(client.get(url(ready, "appointment", appointment.sysid)))
    asked = assert_safe(client.get(complete))
    assert "Concluir a consulta" in asked and "não volta atrás" in asked
    assert detail(ready, appointment.sysid).status == "in_progress"
    outsider = client_for(ready.b.reception)
    assert (
        outsider.get(url(ready, "transition", appointment.sysid, "complete", organization=ready.org_b)).status_code
        == 404
    )
    assert client.post(complete, {"revision": detail(ready, appointment.sysid).revision}).status_code == 302
    assert detail(ready, appointment.sysid).status == "completed"


def test_reschedule_through_the_page(ready, subtests):
    """#130: the reschedule offers the free times of the chosen day, as the booking does."""
    appointment = book(ready, 9)
    taken = book(ready, 10, key="taken", patient_id=new_patient(ready, full_name="Outro Paciente").sysid)
    client = client_for(ready.a.reception)
    page = url(ready, "reschedule", appointment.sysid)
    with subtests.test("the free times of the day, without the taken one"):
        html = assert_safe(client.get(page, {"day": ready.monday.isoformat()}))
        offered = offered_slots(html)
        assert at(ready, 11) in offered and at(ready, 10) not in offered and at(ready, 9) not in offered
        assert "Remarcar a consulta de Maria Paciente Secreta" in html
        assert f"Remarcar para {ready.monday:%d/%m} às 11:00" in html and "data-slot-submit" in html
        following = (ready.monday + timedelta(days=7)).isoformat()
        assert f'id="offer-{following}"' in html  # The next day with a grid (Mondays, #206), in the same picker.
    with subtests.test("a time already taken is refused"):
        response = client.post(
            url(ready, "reschedule", appointment.sysid),
            {"day": ready.monday.isoformat(), "slot": at(ready, 10).isoformat(), "revision": appointment.revision},
        )
        assert response.status_code == 400 and "O horário não está livre." in response.content.decode()
        assert detail(ready, appointment.sysid).starts_at == at(ready, 9)
        assert detail(ready, taken.sysid).starts_at == at(ready, 10)
    with subtests.test("no choice is refused"):
        response = client.post(
            url(ready, "reschedule", appointment.sysid),
            {"day": ready.monday.isoformat(), "slot": "", "revision": appointment.revision},
        )
        assert response.status_code == 400 and "Escolha um horário livre" in response.content.decode()
    with subtests.test("moved to a free time"):
        response = client.post(
            url(ready, "reschedule", appointment.sysid),
            {"day": ready.monday.isoformat(), "slot": at(ready, 11).isoformat(), "revision": appointment.revision},
        )
        assert response.status_code == 302
        assert detail(ready, appointment.sysid).starts_at == at(ready, 11)


def test_unknown_transition_and_other_organization_answer_404(ready):
    appointment = book(ready, 9)
    client = client_for(ready.a.reception)
    assert client.post(url(ready, "transition", appointment.sysid, "delete"), {"revision": 1}).status_code == 404
    outsider = client_for(ready.b.reception)
    assert outsider.get(url(ready, "appointment", appointment.sysid, organization=ready.org_b)).status_code == 404
    assert outsider.get(url(ready, "schedule", ready.schedule.sysid, organization=ready.org_b)).status_code == 404


def test_actor_without_schedule_grant_does_not_see_it(ready):
    book(ready, 9)
    client = client_for(ready.a.finance)
    html = assert_safe(client.get(url(ready, "day") + f"?date={ready.monday:%Y-%m-%d}"))
    assert "Agenda da Dra. Ana" not in html and "Maria Paciente Secreta" not in html


def test_reader_of_the_schedule_without_the_patient_sees_the_code_only(ready):
    appointment = book(ready, 9)
    with ready.as_user(ready.a.admin) as admin:
        SchedulingService().set_schedule_access(
            actor=admin,
            schedule_id=ready.schedule.sysid,
            writer_group_ids=(ready.a.groups["reception"],),
            reader_group_ids=(ready.a.groups["finance"],),
            writer_user_ids=(),
            expected_revision=SchedulingService().schedule(actor=admin, schedule_id=ready.schedule.sysid).revision,
        )
        registry = PatientService().registries(actor=admin)[0]
    from skeleton.service_api.access import AccessService

    with ready.as_user(ready.a.admin) as admin:
        AccessService().revoke_record_access(
            actor=admin,
            table_key="med_patients.patientregistry",
            record_id=registry.sysid,
            group_id=ready.a.groups["finance"],
            action="read",
        )
    html = assert_safe(client_for(ready.a.finance).get(url(ready, "appointment", appointment.sysid)))
    assert "Paciente não disponível" in html and "Maria Paciente Secreta" not in html


def test_patient_page_tab_lists_the_appointments(ready):
    book(ready, 9)
    client = client_for(ready.a.reception)
    patient_page = client.get(reverse("med_patients:detail", args=(ready.org_a.pk, ready.patient.sysid)))
    assert url(ready, "patient_section", ready.patient.sysid) in patient_page.content.decode()
    html = assert_safe(client.get(url(ready, "patient_section", ready.patient.sysid)))
    assert "Agendada" in html or "Consulta" in html
    with ready.as_user(ready.a.reception) as actor:
        timeline = PatientService().timeline(actor=actor, patient_id=ready.patient.sysid).items
    assert [entry.title for entry in timeline if entry.source == "med_scheduling.appointments"] == ["Consulta agendada"]


def test_calendar_title_never_shows_the_patient(ready):
    appointment = book(ready, 9)
    from skeleton.contrib.calendar.service_api import CalendarService

    with ready.as_user(ready.a.reception) as actor:
        event = CalendarService().managed_event(
            actor=actor, source_app="med_scheduling", source_key=str(appointment.sysid)
        )
    assert "Maria" not in event.title and appointment.code in event.title


def test_day_page_query_count_does_not_grow(ready):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    client = client_for(ready.a.reception)
    address = url(ready, "day") + f"?date={ready.monday:%Y-%m-%d}"

    def count():
        # The core rereads the instance appearance at most every few seconds per process, so one of
        # two back-to-back requests may carry that read; the smaller count is the page's own.
        sizes = []
        for _ in range(2):
            with CaptureQueriesContext(connection) as context:
                assert client.get(address).status_code == 200
            sizes.append(len(context))
        return min(sizes)

    book(ready, 8)
    client.get(address)
    one = count()
    for hour, minute in ((8, 30), (9, 0), (9, 30), (10, 0), (10, 30), (11, 0)):
        book(ready, hour, minute)
    assert count() == one


def test_the_type_is_written_in_a_neutral_marker_never_a_colour(ready, subtests, monkeypatch):
    """#317: on the agenda colour is the state; the type is its name in a neutral marker, a fit-in an icon and a word."""
    from datetime import time

    from django.utils import timezone

    from skeleton.service_api import NotFound

    service = SchedulingService()
    with ready.as_user(ready.a.admin) as admin:
        kind = service.add_appointment_type(
            actor=admin, code="retorno", name="Retorno", duration_minutes=30, color="red", idempotency_key="retorno"
        )
    plain = book(ready, 9)
    noon_today = datetime.combine(timezone.localdate(timezone=SP), time(12), tzinfo=SP)  # the practice's day
    booked = {}
    with ready.as_user(ready.a.reception) as actor:
        for key, starts_at, fit_in in (("monday", at(ready, 10), False), ("today", noon_today, True)):
            booked[key] = service.book(
                actor=actor,
                schedule_id=ready.schedule.sysid,
                patient_id=ready.patient.sysid,
                appointment_type_id=kind.sysid,
                starts_at=starts_at,
                fit_in=fit_in,
                idempotency_key=f"retorno-{key}",
            )
    with ready.as_user(ready.a.admin) as admin:
        # A kind that left the list keeps naming the appointments already booked with it.
        service.update_appointment_type(
            actor=admin, type_id=kind.sysid, changes=(("is_active", False),), expected_revision=kind.revision
        )
    client = client_for(ready.a.reception)

    def kinds_on(address):
        """The kind block that follows each appointment's first link on the page."""
        html = assert_safe(client.get(address))
        assert "category-dot" not in html and "appt-color" not in html
        found = {}
        for match in re.finditer(r'href="([^"]+/appointments/[^"/]+/)"', html):
            if match.group(1) in found:
                continue
            rest = html[match.end() :]
            block = re.search(r'<span class="appt-kind">(.*?)</span>(?:</p>|</td>|</div>)', rest, re.S)
            following = re.search(r'href="[^"]+/appointments/[^"/]+/"', rest)
            if block and (
                following is None or block.start() < following.start() or following.group(0) == match.group(0)
            ):
                found[match.group(1)] = block.group(1)
        return found

    def link(appointment):
        return url(ready, "appointment", appointment.sysid)

    day = url(ready, "day") + f"?date={ready.monday:%Y-%m-%d}"
    week = url(ready, "week", ready.schedule.sysid) + f"?start={ready.monday:%Y-%m-%d}"
    for name, address in (("day", day), ("week", week)):
        with subtests.test(page=name):
            found = kinds_on(address)
            assert "Retorno" in found[link(booked["monday"])] and "Retorno" not in found[link(plain)]
            assert "Encaixe" not in found[link(booked["monday"])]
    with subtests.test(page="reception"):
        # The desk reads the kind in the line under the name (#462), as plain text.
        html = client.get(url(ready, "reception")).content.decode()
        row = next(row for row in re.findall(r"<tr>.*?</tr>", html, re.S) if link(booked["today"]) in row)
        assert "Retorno" in row and "encaixe" in row
    with subtests.test("kinds the actor cannot read are left out; the page still opens"):

        def unreadable(self, **_arguments):
            raise NotFound()

        monkeypatch.setattr(SchedulingService, "appointment_types", unreadable)
        assert all("Retorno" not in block for block in kinds_on(day).values())


def test_start_and_complete_through_the_pages(ready, monkeypatch):
    monkeypatch.setattr("django.utils.timezone.now", lambda: at(ready, 8))  # The day of the arrival (#205).
    appointment = book(ready, 9)
    client = client_for(ready.a.reception)
    for name, status in (("check_in", "arrived"), ("start", "in_progress"), ("complete", "completed")):
        current = detail(ready, appointment.sysid)
        response = client.post(url(ready, "transition", appointment.sysid, name), {"revision": current.revision})
        assert response.status_code == 302
        assert detail(ready, appointment.sysid).status == status
    page = assert_safe(client.get(url(ready, "appointment", appointment.sysid)))
    assert "Concluir" not in page and "Cancelar consulta" not in page


def test_waitlist_add_and_book_from_it_through_the_pages(ready):
    client = client_for(ready.a.reception)
    # #130, #238, #378: the inclusion has its own page; the patient is its first field, searched on the
    # patients app's route as the person types.
    assert url(ready, "waitlist-new") in assert_safe(client.get(url(ready, "waitlist")))
    empty = assert_safe(client.get(url(ready, "waitlist-new")))
    live = reverse("med_patients:live-patients", args=(ready.org_a.pk,))
    assert f'data-combobox-source="{live}"' in empty and "Maria Paciente Secreta" not in empty
    chosen = assert_safe(client.get(url(ready, "waitlist-new"), {"patient": ready.patient.sysid}))
    assert re.search(rf'<option value="{ready.patient.sysid}" selected[^>]*>Maria Paciente Secreta', chosen)
    nobody = client.post(
        url(ready, "waitlist-new"),
        {"appointment_type": ready.kind.sysid, "preferred_period": "any", "earliest_date": ready.monday.isoformat()}
        | {"priority": "high", "idempotency_key": "page-nobody"},
    )
    assert nobody.status_code == 400 and "Este campo é obrigatório." in nobody.content.decode()
    response = client.post(
        url(ready, "waitlist-new"),
        {
            "patient": ready.patient.sysid,
            "appointment_type": ready.kind.sysid,
            "preferred_period": "any",
            "earliest_date": ready.monday.isoformat(),
            "priority": "high",
            "note": "",
            "idempotency_key": "page-wait",
        },
    )
    assert response.status_code == 302
    assert client_for(ready.a.doctor).get(url(ready, "waitlist-new")).status_code == 404
    with ready.as_user(ready.a.reception) as actor:
        (entry,) = SchedulingService().waitlist(actor=actor).items
    page = assert_safe(client.get(url(ready, "waitlist")))
    assert f"entry={entry.sysid}" in page

    query = {
        "patient": ready.patient.sysid,
        "entry": entry.sysid,
        "revision": entry.revision,
        "schedule": ready.schedule.sysid,
        "appointment_type": ready.kind.sysid,
        "day": ready.monday.isoformat(),
    }
    html = assert_safe(client.get(url(ready, "book"), query))
    offered = {datetime.fromisoformat(value): value for value in re.findall(r'name="slot" value="([^"]+)"', html)}
    response = client.post(url(ready, "book"), {**query, "slot": offered[at(ready, 11)], "idempotency_key": "w-1"})
    assert response.status_code == 302
    with ready.as_user(ready.a.reception) as actor:
        assert SchedulingService().waitlist(actor=actor).items == ()
        (row,) = SchedulingService().appointments(actor=actor, patient_id=ready.patient.sysid).items
    assert row.starts_at == at(ready, 11)


# ------------------------------------------------------ kinds: payment, schedule and duration


def add_kind(ready, code="unimed", name="Unimed", **values):
    values.setdefault("duration_minutes", 20)
    values.setdefault("payment_kind", "insurance")
    with ready.as_user(ready.a.admin) as admin:
        return SchedulingService().add_appointment_type(
            actor=admin, code=code, name=name, idempotency_key=code, **values
        )


def kinds(ready):
    with ready.as_user(ready.a.admin) as admin:
        return {kind.code: kind for kind in SchedulingService().appointment_types(actor=admin, active_only=False)}


def schedule_kinds(ready):
    """(kind, duration in force, own duration) of each kind the schedule was configured with."""
    with ready.as_user(ready.a.reception) as actor:
        taken = SchedulingService().schedule_types(actor=actor, schedule_id=ready.schedule.sysid)
    return [(item.appointment_type_id, item.duration_minutes, item.own_duration) for item in taken if item.configured]


def schedule_revision(ready):
    with ready.as_user(ready.a.reception) as actor:
        return SchedulingService().schedule(actor=actor, schedule_id=ready.schedule.sysid).revision


def take(ready, *types):
    """Configure the schedule with (kind, own duration or None) pairs, or ScheduleTypeInput as they are."""
    revision = schedule_revision(ready)
    wanted = tuple(
        item if isinstance(item, ScheduleTypeInput) else ScheduleTypeInput(item[0].sysid, item[1]) for item in types
    )
    with ready.as_user(ready.a.reception) as actor:
        SchedulingService().set_schedule_types(
            actor=actor, schedule_id=ready.schedule.sysid, types=wanted, expected_revision=revision
        )


def offered_kinds(html):
    select = re.search(r'<select name="appointment_type".*?</select>', html, re.S).group(0)
    return [label.strip() for label in re.findall(r"<option[^>]*>([^<]+)</option>", select)]


def duration_shown(html):
    field = next(
        # #350: a box with the unit inside ("min") and the numeric keyboard, no longer type="number".
        tag
        for tag in re.findall(r"<input[^>]*>", html)
        if 'name="duration"' in tag and 'inputmode="numeric"' in tag
    )
    return re.search(r'value="(\d+)"', field).group(1)


def offered_slots(html):
    return {datetime.fromisoformat(value) for value in re.findall(r'name="slot" value="([^"]+)"', html)}


def booked(ready):
    with ready.as_user(ready.a.reception) as actor:
        return list(SchedulingService().appointments(actor=actor, patient_id=ready.patient.sysid).items)


def test_a_kind_is_added_and_changed_through_the_settings_pages(ready, subtests):
    client = client_for(ready.a.reception)
    types = url(ready, "settings-types")
    new = url(ready, "settings-type-new")
    with subtests.test("the list leads to the page of a new kind"):
        html = assert_safe(client.get(types))
        assert new in html and "Novo tipo de atendimento" in html and 'name="type-name"' not in html
        form = assert_safe(client.get(new))
        # Nobody types a code (#463): the service makes it from the name.
        assert 'name="type-name"' in form and "code" not in re.findall(r'name="type-([a-z_]+)"', form)
    with subtests.test("a kind without a name is refused on its field"):
        response = client.post(new, {"type-name": "", "type-duration_minutes": "20"})
        assert response.status_code == 400 and response.context["form"].errors["name"]
        assert 'href="#id_type-name"' in response.content.decode() and len(kinds(ready)) == 1
    with subtests.test("added with how it is paid for"):
        response = client.post(
            new,
            {
                "type-name": "Unimed",
                "type-duration_minutes": "20",
                "type-payment_kind": "insurance",
                "type-color": "green",
                "idempotency_key": "page-type",
            },
        )
        assert (response.status_code, response["Location"]) == (302, types)
        assert kinds(ready)["unimed"].payment_kind == "insurance"
        assert "Tipo de atendimento cadastrado" in assert_safe(client.get(types))
    kind = kinds(ready)["unimed"]
    edit = url(ready, "settings-type", kind.sysid)
    with subtests.test("the list shows the payment and the way to the edit page"):
        html = assert_safe(client.get(types))
        assert "Convênio" in html and edit in html
    with subtests.test("the edit page comes filled"):
        html = assert_safe(client.get(edit))
        assert (
            'value="Unimed"' in html and re.search(r'value="insurance"[^>]*checked', html) and 'name="code"' not in html
        )
    values = {
        "name": "Unimed Retorno",
        "duration_minutes": "15",
        "payment_kind": "courtesy",
        "color": "teal",
        "is_active": "on",
    }
    with subtests.test("changed"):
        response = client.post(edit, {**values, "revision": kind.revision})
        assert (response.status_code, response["Location"]) == (302, types)
        saved = kinds(ready)["unimed"]
        # The form has no colour (#317): a colour sent along is ignored and the stored one stays.
        assert (saved.name, saved.duration_minutes, saved.payment_kind, saved.color, saved.billing_code) == (
            "Unimed Retorno",
            15,
            "courtesy",
            kind.color,
            kind.billing_code,
        )
        assert saved.is_active and saved.code == "unimed"
    with subtests.test("a duration out of range shows the error and changes nothing"):
        current = kinds(ready)["unimed"]
        response = client.post(edit, {**values, "duration_minutes": "4", "revision": current.revision})
        assert response.status_code == 400 and kinds(ready)["unimed"] == current
        assert response.context["form"].errors["duration_minutes"]
    with subtests.test("a page that opened before another change saves nothing"):
        current = kinds(ready)["unimed"]
        response = client.post(edit, {**values, "name": "Velho", "revision": kind.revision}, follow=True)
        assert "mudou desde que a página abriu" in response.content.decode()
        assert response.redirect_chain[-1][0] == edit
        assert kinds(ready)["unimed"] == current
    with subtests.test("deactivated"):
        current = kinds(ready)["unimed"]
        inactive = {name: value for name, value in values.items() if name != "is_active"}
        assert client.post(edit, {**inactive, "revision": current.revision}).status_code == 302
        assert not kinds(ready)["unimed"].is_active
        assert "Inativo" in assert_safe(client.get(types))
    with subtests.test("who only reads the practice does not change nor add a kind"):
        reader = client_for(ready.a.doctor)
        current = kinds(ready)["unimed"]
        listed = assert_safe(reader.get(types))
        assert edit not in listed and new not in listed and "Unimed" in listed
        assert reader.get(edit).status_code == 404 and reader.get(new).status_code == 404
        assert reader.post(edit, {**values, "revision": current.revision}).status_code == 404
        refused = {"type-name": "Outro", "type-duration_minutes": "20", "idempotency_key": "r"}
        assert reader.post(new, refused).status_code == 404
        assert kinds(ready)["unimed"] == current and "outro" not in kinds(ready)
    with subtests.test("another organization and an unknown kind"):
        outsider = client_for(ready.b.reception)
        assert outsider.get(url(ready, "settings-type", kind.sysid, organization=ready.org_b)).status_code == 404
        assert client.get(url(ready, "settings-type", uuid4())).status_code == 404


def test_the_kinds_of_a_schedule_are_chosen_on_its_page(ready, subtests):
    insured = add_kind(ready)
    client = client_for(ready.a.reception)
    page = url(ready, "settings-schedule-types", ready.schedule.sysid)  # The sub-tab "Tipos" (#138).
    on, minutes = f"types-on_{insured.sysid.hex}", f"types-minutes_{insured.sysid.hex}"
    # The two modes come ticked on the page; their own cases are in test_walk_in_views.
    modes = {f"types-booked_{insured.sysid.hex}": "on", f"types-walk_in_{insured.sysid.hex}": "on"}

    def save(who=client, revision=None, **fields):
        fields = {"revision": revision or schedule_revision(ready), **fields}
        return who.post(page, fields, follow=True)

    with subtests.test("without configuration the schedule takes every kind"):
        html = assert_safe(client.get(page))
        assert "Esta agenda atende todos os tipos de atendimento ativos" in html
        assert re.search(r'name="types-scope" value="all"[^>]*checked', html)
    with subtests.test("the ticked kinds with the duration of the schedule"):
        response = save(**{"types-scope": "chosen", on: "on", minutes: "40", **modes})
        assert response.status_code == 200 and "Tipos de atendimento da agenda salvos" in response.content.decode()
        assert schedule_kinds(ready) == [(insured.sysid, 40, 40)]
        html = assert_safe(client.get(page))
        assert "Esta agenda atende todos" not in html and "Duração desta agenda" in html
        assert re.search(rf'name="{on}"[^>]*checked', html) and re.search(rf'name="{minutes}"[^>]*value="40"', html)
        assert re.search(r'name="types-scope" value="chosen"[^>]*checked', html)
    with subtests.test("only the ticked ones, with none ticked"):
        response = save(**{"types-scope": "chosen"})
        assert response.status_code == 400 and "Marque ao menos um tipo de atendimento" in response.content.decode()
    with subtests.test("a duration out of range"):
        assert save(**{"types-scope": "chosen", on: "on", minutes: "4", **modes}).status_code == 400
    with subtests.test("a page that opened before another change saves nothing"):
        response = save(revision=1, **{"types-scope": "all"})
        assert "A agenda mudou desde que a página abriu" in response.content.decode()
    assert schedule_kinds(ready) == [(insured.sysid, 40, 40)]
    with subtests.test("who only reads the schedule sees the kinds and does not change them"):
        with ready.as_user(ready.a.admin) as admin:
            SchedulingService().set_schedule_access(
                actor=admin,
                schedule_id=ready.schedule.sysid,
                writer_group_ids=(ready.a.groups["reception"],),
                reader_group_ids=(ready.a.groups["finance"],),
                writer_user_ids=(),
                expected_revision=SchedulingService().schedule(actor=admin, schedule_id=ready.schedule.sysid).revision,
            )
        reader = client_for(ready.a.finance)
        html = assert_safe(reader.get(page))
        assert "Tipos atendidos nesta agenda" in html and "Unimed" in html and 'name="types-scope"' not in html
        assert save(who=reader, **{"types-scope": "all"}).status_code == 404
        assert schedule_kinds(ready) == [(insured.sysid, 40, 40)]
    with subtests.test("another organization"):
        outsider = client_for(ready.b.reception)
        address = url(ready, "settings-schedule-types", ready.schedule.sysid, organization=ready.org_b)
        assert outsider.post(address, {"revision": 1, "types-scope": "all"}).status_code == 404
    with subtests.test("the professional of the schedule puts it back to every kind"):
        assert save(who=client_for(ready.a.doctor), **{"types-scope": "all"}).status_code == 200
        assert schedule_kinds(ready) == []


def test_booking_offers_the_kinds_of_the_schedule_with_the_suggested_duration(ready, subtests):
    insured = add_kind(ready)
    take(ready, (insured, 40))
    client = client_for(ready.a.reception)
    base = {"patient": ready.patient.sysid}
    query = {
        **base,
        "schedule": ready.schedule.sysid,
        "appointment_type": insured.sysid,
        "day": ready.monday.isoformat(),
    }

    with subtests.test("before any choice: the kinds of the schedule and the duration of the first"):
        html = assert_safe(client.get(url(ready, "book"), base))
        assert offered_kinds(html) == ["Unimed · 40 min"] and duration_shown(html) == "40"
        assert at(ready, 11).astimezone(UTC).isoformat() in html and "Convênio" in html  # The times come with the page.
    with subtests.test("the free slots are the ones the suggested duration fits"):
        html = assert_safe(client.get(url(ready, "book"), query))
        slots = offered_slots(html)
        assert at(ready, 11) in slots and at(ready, 11, 30) not in slots
        assert duration_shown(html) == "40" and "Convênio" in html
    with subtests.test("a typed duration is kept and the slots follow it"):
        html = assert_safe(client.get(url(ready, "book"), {**query, "duration": "90", "suggested_duration": "40"}))
        slots = offered_slots(html)
        assert at(ready, 10, 30) in slots and at(ready, 11) not in slots
        assert duration_shown(html) == "90" and "o padrão é 40 min" in html
    with subtests.test("a duration out of range shows the error and no slot"):
        response = client.get(url(ready, "book"), {**query, "duration": "500", "suggested_duration": "40"})
        html = assert_safe(response)
        assert 'name="slot"' not in html and "error-summary" in html
    take(ready, (insured, 40), (ready.kind, None))
    with subtests.test("an untouched suggestion follows the kind"):
        asked = {**query, "appointment_type": ready.kind.sysid, "duration": "40", "suggested_duration": "40"}
        html = assert_safe(client.get(url(ready, "book"), asked))
        assert offered_kinds(html) == ["Consulta · 30 min", "Unimed · 40 min"]
        assert duration_shown(html) == "30" and at(ready, 11, 30) in offered_slots(html)
    take(ready, (insured, 40))
    with subtests.test("a kind the schedule does not take"):
        asked = {**query, "appointment_type": ready.kind.sysid}
        html = assert_safe(client.get(url(ready, "book"), asked))
        assert "Esta agenda não atende este tipo de atendimento" in html and 'name="slot"' not in html
        response = client.post(
            url(ready, "book"), {**asked, "slot": at(ready, 9).isoformat(), "idempotency_key": "refused"}
        )
        assert response.status_code == 400 and booked(ready) == []
    with subtests.test("booked with the typed duration and paid for as the kind says"):
        typed = {"duration": "50", "suggested_duration": "40", "slot": at(ready, 9).isoformat()}
        response = client.post(url(ready, "book"), {**query, **typed, "idempotency_key": "typed"})
        assert response.status_code == 302
        (row,) = booked(ready)
        assert (row.appointment_type_id, row.payment_kind) == (insured.sysid, "insurance")
        assert (row.starts_at, row.ends_at) == (at(ready, 9), at(ready, 9, 50))
    with subtests.test("booked without a duration: the one of the schedule for the kind"):
        response = client.post(
            url(ready, "book"), {**query, "slot": at(ready, 10).isoformat(), "idempotency_key": "suggested"}
        )
        assert response.status_code == 302
        latest = max(booked(ready), key=lambda row: row.starts_at)
        assert (latest.starts_at, latest.ends_at) == (at(ready, 10), at(ready, 10, 40))
    with subtests.test("a kind the schedule takes only by order of arrival has no free time"):
        take(ready, ScheduleTypeInput(insured.sysid, allow_booked=False))
        html = assert_safe(client.get(url(ready, "book"), {**query, "duration": "", "suggested_duration": ""}))
        assert offered_kinds(html) == ["Unimed · 20 min"] and offered_slots(html) == set()
        assert "A agenda não atende Unimed com hora marcada." in html


def test_booking_from_the_waitlist_keeps_the_kind_of_the_entry(ready):
    add_kind(ready)
    with ready.as_user(ready.a.reception) as actor:
        entry = SchedulingService().add_to_waitlist(
            actor=actor,
            patient_id=ready.patient.sysid,
            appointment_type_id=ready.kind.sysid,
            earliest_date=ready.monday,
            idempotency_key="entry",
        )
    client = client_for(ready.a.reception)
    query = {
        "patient": ready.patient.sysid,
        "entry": entry.sysid,
        "revision": entry.revision,
        "appointment_type": ready.kind.sysid,
    }
    html = assert_safe(client.get(url(ready, "book"), query))
    assert offered_kinds(html) == ["Consulta · 30 min"] and duration_shown(html) == "30"
    chosen = {
        "schedule": ready.schedule.sysid,
        "day": ready.monday.isoformat(),
        "duration": "45",
        "suggested_duration": "30",
        "slot": at(ready, 9).isoformat(),
    }
    response = client.post(url(ready, "book"), {**query, **chosen, "idempotency_key": "from-the-list"})
    assert response.status_code == 302
    (row,) = booked(ready)
    assert (row.appointment_type_id, row.ends_at) == (ready.kind.sysid, at(ready, 9, 45))


# ------------------------------------------------------ changing the schedule of the booking (#204)


def second_schedule(ready, name="A Agenda da Nutri", *kinds):
    """A schedule first in the list (by name), the reception writes, Mondays 08:00-12:00, taking ``kinds``."""
    service = SchedulingService()
    with ready.as_user(ready.a.admin) as admin:
        professional = service.register_professional(
            actor=admin, display_name=f"Profissional {name}", idempotency_key=name
        )
        other = service.create_schedule(
            actor=admin,
            name=name,
            professional_id=professional.sysid,
            writer_group_ids=(ready.a.groups["reception"],),
            idempotency_key=name,
        )
    with ready.as_user(ready.a.reception) as actor:
        service.set_availability(
            actor=actor,
            schedule_id=other.sysid,
            rules=(AvailabilityRuleInput(0, 8 * 60, 12 * 60, date(2026, 1, 1)),),
            expected_revision=other.revision,
        )
        other = service.schedule(actor=actor, schedule_id=other.sysid)
        if kinds:
            service.set_schedule_types(
                actor=actor,
                schedule_id=other.sysid,
                types=tuple(ScheduleTypeInput(kind.sysid) for kind in kinds),
                expected_revision=other.revision,
            )
    return other


def schedule_picked(html):
    select = re.search(r'<select name="schedule".*?</select>', html, re.S).group(0)
    return re.search(r'<option value="([^"]+)"[^>]*selected', select).group(1)


def test_changing_the_schedule_brings_its_kinds_without_an_error(ready, subtests):
    """B4: the kinds of the old schedule stayed on the page until a refused "Ver horários"."""
    assessment = add_kind(ready, code="avaliacao", name="Avaliação", duration_minutes=45, payment_kind="private")
    follow_up = add_kind(ready, code="retorno", name="Retorno", duration_minutes=20, payment_kind="private")
    nutri = second_schedule(ready, "A Agenda da Nutri", assessment, follow_up)
    take(ready, (ready.kind, None), (follow_up, None))
    client = client_for(ready.a.reception)
    base = {"patient": ready.patient.sysid, "day": ready.monday.isoformat()}

    with subtests.test("the page opens on the first schedule, with its kinds"):
        html = assert_safe(client.get(url(ready, "book"), {"patient": ready.patient.sysid}))
        assert schedule_picked(html) == str(nutri.sysid)
        assert offered_kinds(html) == ["Avaliação · 45 min", "Retorno · 20 min"]
        assert f'name="types_of" value="{nutri.sysid}"' in html and "data-schedule-refresh" in html
    with subtests.test("another schedule that takes the kind: the free times, without the message of the kind"):
        asked = {**base, "types_of": nutri.sysid, "schedule": ready.schedule.sysid, "appointment_type": follow_up.sysid}
        html = assert_safe(client.get(url(ready, "book"), asked))
        assert "não atende este tipo" not in html and "error-summary" not in html
        assert offered_kinds(html) == ["Consulta · 30 min", "Retorno · 20 min"] and duration_shown(html) == "20"
        assert at(ready, 9) in offered_slots(html) and f'name="types_of" value="{ready.schedule.sysid}"' in html
    with subtests.test("another schedule that does not take the kind: the field comes empty, without an error"):
        asked = {
            **base,
            "types_of": nutri.sysid,
            "schedule": ready.schedule.sysid,
            "appointment_type": assessment.sysid,
        }
        response = client.get(url(ready, "book"), asked)
        html = assert_safe(response)
        assert "não atende este tipo" not in html and "error-summary" not in html and 'name="slot"' not in html
        assert offered_kinds(html) == ["Escolha o tipo de atendimento", "Consulta · 30 min", "Retorno · 20 min"]
        assert re.search(r'<option value="" selected>Escolha o tipo de atendimento</option>', html)
        assert "não atende o tipo escolhido antes" in html and schedule_picked(html) == str(ready.schedule.sysid)
    with subtests.test("“Trocar agenda” only updates the form, keeping the kind the new schedule takes"):
        asked = {
            **base,
            "types_of": nutri.sysid,
            "schedule": ready.schedule.sysid,
            "appointment_type": follow_up.sysid,
            "step": "schedule",
        }
        html = assert_safe(client.get(url(ready, "book"), asked))
        assert 'name="slot"' not in html and "error-summary" not in html
        assert re.search(rf'<option value="{follow_up.sysid}" selected>Retorno · 20 min</option>', html)
        assert f'name="types_of" value="{ready.schedule.sysid}"' in html and duration_shown(html) == "20"
    with subtests.test("negative: a kind forced on the same schedule is still refused with the field's message"):
        asked = {
            **base,
            "types_of": ready.schedule.sysid,
            "schedule": ready.schedule.sysid,
            "appointment_type": assessment.sysid,
        }
        response = client.get(url(ready, "book"), asked)
        html = response.content.decode()
        assert "Esta agenda não atende este tipo de atendimento. Escolha outro." in html and 'name="slot"' not in html
        sent = client.post(url(ready, "book"), {**asked, "slot": at(ready, 9).isoformat(), "idempotency_key": "x"})
        assert sent.status_code == 400 and booked(ready) == []
    with subtests.test("negative: the message of no active kind is only for a schedule without one"):
        assert "nenhum tipo de atendimento ativo" not in html
        for kind in (assessment, follow_up):
            current = kinds(ready)[kind.code]
            with ready.as_user(ready.a.admin) as admin:
                SchedulingService().update_appointment_type(
                    actor=admin, type_id=kind.sysid, changes=(("is_active", False),), expected_revision=current.revision
                )
        html = assert_safe(client.get(url(ready, "book"), {**base, "schedule": nutri.sysid}))
        assert "Esta agenda não atende nenhum tipo de atendimento ativo" in html


def test_booking_from_the_waitlist_opens_on_a_schedule_that_takes_the_kind(ready, subtests):
    """B8: the waitlist opened the booking on the first schedule by name, with a false message."""
    assessment = add_kind(ready, code="avaliacao", name="Avaliação", duration_minutes=45, payment_kind="private")
    nutri = second_schedule(ready, "A Agenda da Nutri", assessment)
    take(ready, (ready.kind, None))
    with ready.as_user(ready.a.reception) as actor:
        SchedulingService().add_to_waitlist(
            actor=actor,
            patient_id=ready.patient.sysid,
            appointment_type_id=ready.kind.sysid,
            earliest_date=ready.monday,
            idempotency_key="entry",
        )
    client = client_for(ready.a.reception)
    waitlist = assert_safe(client.get(url(ready, "waitlist")))
    link = re.search(r'href="([^"]*entry=[^"]+)"', waitlist).group(1).replace("&amp;", "&")
    query = dict(item.split("=", 1) for item in link.split("?", 1)[1].split("&"))

    with subtests.test("“Marcar” opens on the schedule that takes the kind of the entry"):
        html = assert_safe(client.get(url(ready, "book"), query))
        assert schedule_picked(html) == str(ready.schedule.sysid)
        assert offered_kinds(html) == ["Consulta · 30 min"] and "nenhum tipo de atendimento ativo" not in html
    with subtests.test("a schedule that does not take it says which one does, without an error"):
        asked = {**query, "schedule": nutri.sysid, "types_of": ready.schedule.sysid, "day": ready.monday.isoformat()}
        html = assert_safe(client.get(url(ready, "book"), asked))
        assert "Esta agenda não atende Consulta. Atende: Agenda da Dra. Ana." in html
        assert "nenhum tipo de atendimento ativo" not in html and "error-summary" not in html
        assert 'name="slot"' not in html and f'name="entry_kind" value="{ready.kind.sysid}"' in html
    with subtests.test("back to the schedule that takes it, the free times and the booking from the entry"):
        asked = {
            **query,
            "entry_kind": ready.kind.sysid,
            "schedule": ready.schedule.sysid,
            "types_of": nutri.sysid,
            "day": ready.monday.isoformat(),
        }
        html = assert_safe(client.get(url(ready, "book"), asked))
        assert at(ready, 9) in offered_slots(html) and "error-summary" not in html
        chosen = {**query, "schedule": ready.schedule.sysid, "day": ready.monday.isoformat()}
        response = client.post(
            url(ready, "book"), {**chosen, "slot": at(ready, 9).isoformat(), "idempotency_key": "from-the-list"}
        )
        assert response.status_code == 302
        (row,) = booked(ready)
        assert (row.schedule_id, row.appointment_type_id) == (ready.schedule.sysid, ready.kind.sysid)
    with subtests.test("negative: no schedule takes the kind, and the page says so"):
        follow_up = add_kind(ready, code="retorno", name="Retorno", duration_minutes=20, payment_kind="private")
        asked = {**query, "appointment_type": follow_up.sysid}
        html = assert_safe(client.get(url(ready, "book"), asked))
        assert "Nenhuma agenda em que você marca atende Retorno." in html
        assert "nenhum tipo de atendimento ativo" not in html


# ------------------------------------------------------ the weekly grid: periods and their kinds

MONDAY_MORNING = (0, 480, 720, ())


def grid(ready):
    with ready.as_user(ready.a.reception) as actor:
        return SchedulingService().availability(actor=actor, schedule_id=ready.schedule.sysid)


def shapes(ready):
    return [(rule.weekday, rule.start_minute, rule.end_minute, rule.appointment_type_ids) for rule in grid(ready)]


def let_finance_read(ready):
    """Finance reads the schedule and does not write it."""
    with ready.as_user(ready.a.admin) as admin:
        SchedulingService().set_schedule_access(
            actor=admin,
            schedule_id=ready.schedule.sysid,
            writer_group_ids=(ready.a.groups["reception"],),
            reader_group_ids=(ready.a.groups["finance"],),
            writer_user_ids=(),
            expected_revision=SchedulingService().schedule(actor=admin, schedule_id=ready.schedule.sysid).revision,
        )
    return client_for(ready.a.finance)


def test_the_weekly_grid_is_built_on_the_page_of_the_schedule(ready, subtests):
    insured = add_kind(ready)
    client = client_for(ready.a.reception)
    page = url(ready, "settings-schedule", ready.schedule.sysid)
    periods = url(ready, "settings-schedule-periods", ready.schedule.sysid)
    (monday,) = grid(ready)

    def add(who=client, revision=None, **fields):
        fields = {f"periods-{name}": value for name, value in {"valid_from": "2026-01-01", **fields}.items()}
        return who.post(periods, {"revision": revision or schedule_revision(ready), **fields})

    with subtests.test("the week is shown by weekday, with what each period takes"):
        html = assert_safe(client.get(page))
        assert "Grade semanal" in html and "08:00–12:00" in html and "Todos os tipos da agenda" in html
        assert [
            day
            for day in ("Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo")
            if f">{day}</h3>" in html
        ] == [
            "Segunda",
            "Terça",
            "Quarta",
            "Quinta",
            "Sexta",
            "Sábado",
            "Domingo",
        ]
        assert html.count("Sem atendimento") == 6
        assert url(ready, "settings-period", ready.schedule.sysid, monday.sysid) in html
        # The grid has no form: "Adicionar períodos" opens the page of the form.
        assert periods in html and 'name="periods-weekdays"' not in html
        form = assert_safe(client.get(periods))
        assert "Adicionar períodos" in form and 'name="periods-weekdays"' in form and f'href="{page}"' in form
    with subtests.test("one period on several weekdays at once, with its kinds"):
        response = add(weekdays=["1", "3"], start_1="14:00", end_1="18:00", kinds=[str(insured.sysid)])
        assert (response.status_code, response["Location"]) == (302, page)
        assert shapes(ready) == [
            MONDAY_MORNING,
            (1, 840, 1080, (insured.sysid,)),
            (3, 840, 1080, (insured.sysid,)),
        ]
        assert grid(ready)[0] == monday
        html = assert_safe(client.get(page))
        assert "Períodos incluídos na grade semanal" in html and html.count("14:00–18:00") >= 2
        assert html.count("Sem atendimento") == 4 and re.search(r"<p>\s*Unimed\s*</p>", html)
    with subtests.test("three periods on the same day"):
        response = add(
            weekdays=["4"],
            start_1="07:00",
            end_1="09:00",
            start_2="10:00",
            end_2="12:00",
            start_3="13:00",
            end_3="00:00",
        )
        assert response.status_code == 302
        assert [shape[1:3] for shape in shapes(ready) if shape[0] == 4] == [(420, 540), (600, 720), (780, 1440)]
        assert "13:00–24:00" in assert_safe(client.get(page))
    saved = shapes(ready)
    with subtests.test("a period over another shows the mistake on its field and keeps what was typed"):
        response = add(weekdays=["0", "2"], start_1="11:00", end_1="13:00", start_2="15:00", end_2="16:00")
        html = response.content.decode()
        assert response.status_code == 400
        assert "Segunda: 11:00–13:00 se sobrepõe ao período 08:00–12:00" in html
        assert 'href="#id_periods-start_1"' in html and 'href="#id_periods-start_2"' not in html
        assert re.search(r'name="periods-start_1"[^>]*value="11:00"', html)
        assert re.search(r'name="periods-end_2"[^>]*value="16:00"', html)
        assert re.search(r'name="periods-weekdays" value="2"[^>]*checked', html)
    with subtests.test("no weekday ticked"):
        response = add(start_1="14:00", end_1="18:00")
        assert response.status_code == 400 and "Marque ao menos um dia da semana" in response.content.decode()
        assert 'href="#id_periods-weekdays_0"' in response.content.decode()
    with subtests.test("an end before its start, and half a line"):
        assert add(weekdays=["5"], start_1="10:00", end_1="09:00").status_code == 400
        assert add(weekdays=["5"], start_1="10:00", end_1="11:00", start_2="12:00").status_code == 400
    with subtests.test("a kind the schedule does not take"):
        take(ready, (ready.kind, None))
        response = add(weekdays=["5"], start_1="10:00", end_1="11:00", kinds=[str(insured.sysid)])
        assert response.status_code == 400
        assert "a agenda não atende mais" in assert_safe(client.get(page))
        assert f'value="{insured.sysid}"' not in assert_safe(client.get(periods))
        take(ready)
    with subtests.test("a page that opened before another change saves nothing"):
        response = add(revision=1, weekdays=["5"], start_1="10:00", end_1="11:00")
        assert (response.status_code, response["Location"]) == (302, page)
        assert "A agenda mudou desde que a página abriu" in client.get(page).content.decode()
    assert shapes(ready) == saved
    with subtests.test("the professional of the schedule adds too"):
        assert add(who=client_for(ready.a.doctor), weekdays=["5"], start_1="10:00", end_1="11:00").status_code == 302
        assert (5, 600, 660, ()) in shapes(ready)
    saved = shapes(ready)
    with subtests.test("who only reads the schedule sees the week and changes nothing"):
        reader = let_finance_read(ready)
        html = assert_safe(reader.get(page))
        assert "Grade semanal" in html and "14:00–18:00" in html and "Unimed" in html
        assert 'name="periods-weekdays"' not in html and "/periods/" not in html
        assert reader.get(periods).status_code == 404
        assert add(who=reader, weekdays=["6"], start_1="10:00", end_1="11:00").status_code == 404
    with subtests.test("another organization"):
        outsider = client_for(ready.b.reception)
        address = url(ready, "settings-schedule-periods", ready.schedule.sysid, organization=ready.org_b)
        fields = {"revision": 1, "periods-weekdays": "6", "periods-valid_from": "2026-01-01"}
        assert outsider.get(address).status_code == 404
        assert (
            outsider.post(address, {**fields, "periods-start_1": "10:00", "periods-end_1": "11:00"}).status_code == 404
        )
    assert shapes(ready) == saved


def test_a_period_is_changed_and_removed_from_the_grid(ready, subtests):
    insured = add_kind(ready)
    client = client_for(ready.a.reception)
    page = url(ready, "settings-schedule", ready.schedule.sysid)
    current = schedule_revision(ready)
    with ready.as_user(ready.a.reception) as actor:
        morning, afternoon = SchedulingService().set_availability(
            actor=actor,
            schedule_id=ready.schedule.sysid,
            rules=(
                AvailabilityRuleInput(0, 8 * 60, 12 * 60, date(2026, 1, 1)),
                AvailabilityRuleInput(0, 14 * 60, 18 * 60, date(2026, 1, 1), date(2030, 12, 31)),
            ),
            expected_revision=current,
        )
    edit = url(ready, "settings-period", ready.schedule.sysid, morning.sysid)
    values = {"weekday": "0", "start": "08:00", "end": "12:00", "valid_from": "2026-01-01"}

    def change(who=client, address=edit, revision=None, **fields):
        return who.post(address, {**values, "revision": revision or schedule_revision(ready), **fields})

    def remove(rule, who=client, revision=None, **options):
        address = url(ready, "settings-period-remove", ready.schedule.sysid, rule.sysid)
        return who.post(address, {"revision": revision or schedule_revision(ready)}, **options)

    with subtests.test("the page comes filled with the period"):
        html = assert_safe(client.get(edit))
        assert "Segunda, 08:00–12:00" in html and re.search(r'<option value="0"[^>]*selected', html)
        assert re.search(r'name="start"[^>]*value="08:00"', html) and re.search(r'name="end"[^>]*value="12:00"', html)
        assert re.search(r'name="valid_from"[^>]*value="2026-01-01"', html)
        assert not re.search(r'name="kinds"[^>]*checked', html)
        other = assert_safe(client.get(url(ready, "settings-period", ready.schedule.sysid, afternoon.sysid)))
        assert re.search(r'name="valid_until"[^>]*value="2030-12-31"', other)
    with subtests.test("the kinds change and the period is the same one"):
        response = change(kinds=[str(insured.sysid)])
        assert (response.status_code, response["Location"]) == (302, page)
        first, second = grid(ready)
        assert (first.sysid, first.appointment_type_ids, second) == (morning.sysid, (insured.sysid,), afternoon)
        assert "Período salvo" in client.get(page).content.decode()
        assert re.search(r'name="kinds"[^>]*checked', assert_safe(client.get(edit)))
    with subtests.test("over another period of the day"):
        response = change(end="15:00", kinds=[str(insured.sysid)])
        html = response.content.decode()
        assert response.status_code == 400 and "se sobrepõe ao período 14:00–18:00" in html
        assert 'href="#id_start"' in html and re.search(r'name="end"[^>]*value="15:00"', html)
    with subtests.test("a page that opened before another change saves nothing"):
        response = change(revision=1, end="11:00")
        assert response.status_code == 302 and response["Location"] == page
        assert "A agenda mudou desde que a página abriu" in client.get(page).content.decode()
    assert shapes(ready) == [(0, 480, 720, (insured.sysid,)), (0, 840, 1080, ())]
    with subtests.test("a kind the schedule stopped taking leaves the period on saving"):
        take(ready, (ready.kind, None))
        html = assert_safe(client.get(edit))
        assert "tipos que a agenda não atende mais (Unimed)" in html and f'value="{insured.sysid}"' not in html
        assert change().status_code == 302
        assert grid(ready)[0].appointment_type_ids == () and grid(ready)[0].sysid == morning.sysid
        take(ready)
    with subtests.test("who only reads, another organization and an unknown period"):
        reader = let_finance_read(ready)
        outsider = client_for(ready.b.reception)
        foreign = url(ready, "settings-period", ready.schedule.sysid, morning.sysid, organization=ready.org_b)
        gone = url(ready, "settings-period", ready.schedule.sysid, uuid4())
        assert reader.get(edit).status_code == change(who=reader, end="11:00").status_code == 404
        assert outsider.get(foreign).status_code == outsider.post(foreign, {**values, "revision": 1}).status_code == 404
        assert client.get(gone).status_code == change(address=gone).status_code == 404
        assert remove(morning, who=reader).status_code == 404
        away = url(ready, "settings-period-remove", ready.schedule.sysid, morning.sysid, organization=ready.org_b)
        assert outsider.post(away, {"revision": 1}).status_code == 404
        # #119: the GET is the confirmation; it changes nothing and names the period.
        removal = url(ready, "settings-period-remove", ready.schedule.sysid, morning.sysid)
        asked = assert_safe(client.get(removal))
        assert "Remover o período da grade" in asked and "btn-danger" in asked and f'href="{page}"' in asked
        assert reader.get(removal).status_code == 404
    assert shapes(ready) == [(0, 480, 720, ()), (0, 840, 1080, ())]
    with subtests.test("other hours make another period, and the old address is gone"):
        assert change(weekday="2", start="09:00", end="11:00").status_code == 302
        assert shapes(ready) == [(0, 840, 1080, ()), (2, 540, 660, ())]
        assert client.get(edit).status_code == 404
    with subtests.test("removed with a revision that is not the current one"):
        response = remove(afternoon, revision=1, follow=True)
        assert "A agenda mudou desde que a página abriu" in response.content.decode() and len(grid(ready)) == 2
    with subtests.test("removed"):
        response = remove(afternoon, follow=True)
        assert "Período removido da grade semanal" in response.content.decode()
        assert response.redirect_chain[-1][0] == page
        assert shapes(ready) == [(2, 540, 660, ())]
    with subtests.test("removed twice"):
        response = remove(afternoon, follow=True)
        assert "Este período já não está na grade" in response.content.decode() and len(grid(ready)) == 1
    with subtests.test("the appointments booked in a period that left stay booked"):
        appointment = detail(ready, book(ready, 15, fit_in=True).sysid)
        (last,) = grid(ready)
        assert remove(last).status_code == 302 and grid(ready) == ()
        assert detail(ready, appointment.sysid).status == "scheduled"


def test_the_script_is_an_optional_static_file_bound_by_data_attributes(ready):
    client = client_for(ready.a.reception)
    script = re.compile(r'<script src="[^"]*med_scheduling/med_scheduling\.js" defer></script>')
    booking = assert_safe(client.get(url(ready, "book"), {"patient": ready.patient.sysid}))
    assert script.search(booking)
    select = re.search(r'<select name="appointment_type"[^>]*>', booking).group(0)
    assert f'data-kind-durations="{{&quot;{ready.kind.sysid}&quot;: 30}}"' in select
    assert 'data-duration="typed"' in booking and 'data-duration="suggested"' in booking
    schedule = assert_safe(client.get(url(ready, "settings-schedule-periods", ready.schedule.sysid)))
    assert script.search(schedule) and "data-period-lines" in schedule and 'data-add-label="' in schedule
    assert len(re.findall(r"<div class=\"period-line\" data-period-line data-empty>", schedule)) == 3
    day = assert_safe(client.get(url(ready, "day-exception", ready.schedule.sysid), {"date": ready.monday}))
    # Each period of the day is a scope of its own for the script: its mode folds its own "Vagas".
    assert (
        script.search(day) and day.count("data-period-mode") == 2 * day.count("data-walk-in-only") == 8
    )  # two radios per line (#161)
    assert len(re.findall(r"<fieldset[^>]*data-period data-period-line", day)) == 4
    source = (APP_DIR / "static" / "med_scheduling" / "med_scheduling.js").read_text(encoding="utf-8")
    assert 'control.closest("[data-period]")' in source
    assert source.startswith('"use strict";')
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(|XMLHttpRequest", source)
    # The one request of the script, on the same origin: the reception asks its own address again (#129).
    # The booking only sends its own form when the schedule or the kind changes (#204, #462).
    assert source.count("fetch(") == 1 and source.count('credentials: "same-origin"') == 1 and "DOMParser" in source
    assert "data-book-kinds" in booking and "requestSubmit" in source


def test_day_page_query_count_does_not_grow_with_the_periods(ready):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    insured = add_kind(ready)
    client = client_for(ready.a.reception)
    address = url(ready, "day") + f"?date={ready.monday:%Y-%m-%d}"

    def count():
        sizes = []
        for _ in range(2):
            with CaptureQueriesContext(connection) as context:
                assert client.get(address).status_code == 200
            sizes.append(len(context))
        return min(sizes)

    def save(*rules):
        revision = schedule_revision(ready)
        with ready.as_user(ready.a.reception) as actor:
            SchedulingService().set_availability(
                actor=actor, schedule_id=ready.schedule.sysid, rules=rules, expected_revision=revision
            )

    kinds = (insured.sysid, ready.kind.sysid)
    save(AvailabilityRuleInput(0, 480, 540, date(2026, 1, 1), appointment_type_ids=kinds))
    client.get(address)
    one = count()
    save(
        *(
            AvailabilityRuleInput(0, 480 + 60 * hour, 540 + 60 * hour, date(2026, 1, 1), appointment_type_ids=kinds)
            for hour in range(8)
        )
    )
    assert count() == one


def test_the_pages_follow_the_clock_of_the_practice_not_of_the_reader(ready, subtests, monkeypatch):
    """The reader's time zone is the instance's, UTC; the practice's is São Paulo, where 09:00 is 12:00 UTC."""
    appointment = book(ready, 9)
    client = client_for(ready.a.reception)
    monday = f"{ready.monday:%d/%m/%Y}"
    with subtests.test("the appointment"):
        html = assert_safe(client.get(url(ready, "appointment", appointment.sysid)))
        described = re.search(r'<p class="page-description">(.*?)</p>', html, re.S).group(1)
        described = re.sub(r"<[^>]+>", "", described)  # The day and the hours are each in a <time>.
        assert f"{monday} às 09:00" in described and "30 min" in html
    with subtests.test("the day, with its free hours"):
        html = assert_safe(client.get(url(ready, "day"), {"date": ready.monday.isoformat()}))
        hours = set(re.findall(r">(\d\d:\d\d)</time>", html))
        assert {"08:00", "09:00", "11:30"} <= hours and max(hours) == "11:30"
    with subtests.test("the week"):
        html = assert_safe(client.get(url(ready, "week", ready.schedule.sysid), {"start": ready.monday.isoformat()}))
        assert ">09:00</time>" in html and ">12:00</time>" not in html
    with subtests.test("the free hours of the booking page"):
        query = {
            "patient": ready.patient.sysid,
            "schedule": ready.schedule.sysid,
            "appointment_type": ready.kind.sysid,
            "day": ready.monday.isoformat(),
        }
        html = assert_safe(client.get(url(ready, "book"), query))
        offered = re.findall(r'name="slot" value="([^"]+)"[^>]*> (\d\d:\d\d)</label>', html)
        assert offered and all(
            f"{datetime.fromisoformat(value).astimezone(SP):%H:%M}" == label for value, label in offered
        )
    with subtests.test("today is the day of the practice"):
        # Tuesday 01:30 UTC is still Monday 22:30 at the practice.
        late = datetime.combine(ready.monday + timedelta(days=1), time(1, 30), tzinfo=UTC)
        monkeypatch.setattr("django.utils.timezone.now", lambda: late)
        client = client_for(ready.a.reception)
        html = assert_safe(client.get(url(ready, "day")))
        assert f"{ready.monday:%d/%m}" in html and ">09:00</time>" in html
        html = assert_safe(client.get(url(ready, "reception")))
        assert ">09:00</time>" in html and "Maria Paciente Secreta" in html


def test_the_accessible_names_of_the_free_hours_are_the_practice_s(ready):
    """#217: a screen reader says the hour of the practice, not the instant in UTC the value carries."""
    query = {
        "patient": ready.patient.sysid,
        "schedule": ready.schedule.sysid,
        "appointment_type": ready.kind.sysid,
        "day": ready.monday.isoformat(),
    }
    html = assert_safe(client_for(ready.a.reception).get(url(ready, "book"), query))
    named = re.findall(r'name="slot" value="([^"]+)"[^>]* aria-label="([^"]+)">', html)
    assert named and len(named) == html.count('name="slot"')
    assert all(f"{datetime.fromisoformat(value).astimezone(SP):%H:%M}" == label for value, label in named)
    assert ("09:00" in dict(named).values()) and "12:00" not in dict(named).values()


def test_the_pages_open_before_the_practice_is_set_up(clinic):
    client = client_for(clinic.a.admin)

    def address(name):
        return reverse(f"med_scheduling:{name}", args=(clinic.org_a.pk,))

    assert_safe(client.get(address("home")))
    # The assistant is followed in order (#242): before the patient registry, its step comes first.
    response = client.get(address("setup"))
    assert (response.status_code, response["Location"]) == (302, reverse("med_patients:setup", args=(clinic.org_a.pk,)))
    setup_patients(clinic)
    assert_safe(client.get(address("setup")))
    response = client.get(address("day"))
    assert response.status_code == 302 and response["Location"] == address("home")


# ---------------------------------------------------------- the professional's schedule, calendars


def _professional(name, **extra):
    return {
        "professional-display_name": name,
        "professional-council": "crm",
        "professional-council_number": "",
        "professional-council_state": "",
        "professional-specialty": "",
        "professional-member": "",
        "idempotency_key": f"page-{name}",
        **extra,
    }


def _professionals(ready):
    with ready.as_user(ready.a.admin) as actor:
        return {item.display_name: item for item in SchedulingService().professionals(actor=actor, active_only=False)}


def _schedules(ready, user=None):
    with ready.as_user(user or ready.a.admin) as actor:
        return {item.name: item for item in SchedulingService().schedules(actor=actor, active_only=False)}


def test_a_professional_is_registered_with_the_schedule_in_one_step(ready, subtests, monkeypatch):
    from skeleton.service_api import InvalidInput

    admin = client_for(ready.a.admin)
    settings = url(ready, "settings-professional-new")
    listed = url(ready, "settings-professionals")
    with subtests.test("offered, already ticked, to who manages access"):
        html = assert_safe(admin.get(settings))
        box = re.search(r"<input[^>]*name=\"professional-create_schedule\"[^>]*>", html).group(0)
        assert "checked" in box and "Criar a agenda deste profissional" in html
        assert "professional-create_schedule" not in assert_safe(client_for(ready.a.reception).get(settings))
    with subtests.test("both are created, and the page goes to the grid of the schedule"):
        response = admin.post(
            settings,
            _professional(
                "Dr. Bruno", **{"professional-member": str(ready.a.finance.pk), "professional-create_schedule": "on"}
            ),
        )
        created = _schedules(ready)["Dr. Bruno"]
        assert response.status_code == 302 and response["Location"] == url(ready, "settings-schedule", created.sysid)
        assert created.professional_id == _professionals(ready)["Dr. Bruno"].sysid
        # The professional's person owns the schedule: it is theirs to change.
        assert _schedules(ready, ready.a.finance)["Dr. Bruno"].writable
    with subtests.test("born with the groups the form Nova agenda comes with (#195)"):
        schedule = _schedules(ready)["Dr. Bruno"]
        with ready.as_user(ready.a.admin) as actor:
            access = SchedulingService().schedule_access(actor=actor, schedule_id=schedule.sysid)
        suggested = assert_safe(admin.get(url(ready, "settings-schedule-new")))
        checked = set(re.findall(r'<input[^>]*name="(\w+_groups)"[^>]*value="([^"]+)"[^>]*checked', suggested))
        assert checked == {
            *(("writer_groups", str(group)) for group in access.writer_group_ids),
            *(("reader_groups", str(group)) for group in access.reader_group_ids),
        }
        groups = ready.a.groups
        assert set(access.writer_group_ids) == {groups["reception"]}
        assert set(access.reader_group_ids) == {
            groups[name] for name in ("physicians", "professionals", "finance", "clinic_admins")
        }
        # The reception books there; the doctor (Médico, Profissional de saúde) reads it.
        assert _schedules(ready, ready.a.reception)["Dr. Bruno"].writable
        assert not _schedules(ready, ready.a.doctor)["Dr. Bruno"].writable
    with subtests.test("unticked, only the professional"):
        response = admin.post(settings, _professional("Dra. Carla"))
        assert response.status_code == 302 and response["Location"] == listed
        assert "Profissional cadastrado." in assert_safe(admin.get(listed))
        assert "Dra. Carla" in _professionals(ready) and "Dra. Carla" not in _schedules(ready)
    with subtests.test("who does not manage access gets no schedule by asking"):
        response = client_for(ready.a.reception).post(
            settings, _professional("Dr. Davi", **{"professional-create_schedule": "on"})
        )
        assert response.status_code == 302 and response["Location"] == listed
        assert "Dr. Davi" in _professionals(ready) and "Dr. Davi" not in _schedules(ready)
    with subtests.test("a schedule that fails takes the professional back"):

        def refuse(self, **kwargs):
            raise InvalidInput({"name": ["Agenda recusada no teste."]})

        monkeypatch.setattr(SchedulingService, "create_schedule", refuse)
        response = admin.post(settings, _professional("Dra. Elisa", **{"professional-create_schedule": "on"}))
        assert response.status_code == 400 and "Agenda recusada no teste." in response.content.decode()
        assert "Dra. Elisa" not in _professionals(ready)


def _access_data(ready, writers=(), readers=(), revision=None):
    data = {
        "writer_groups": [str(ready.a.groups[name]) for name in writers],
        "reader_groups": [str(ready.a.groups[name]) for name in readers],
    }
    if revision is not None:
        data["revision"] = revision
    return data


def _access(ready, schedule_id):
    with ready.as_user(ready.a.admin) as actor:
        return SchedulingService().schedule_access(actor=actor, schedule_id=schedule_id)


def test_the_access_tab_changes_the_schedule_and_its_calendar(ready, subtests):
    """#195: who manages access changes, on the page of the schedule, who books and who only reads."""
    schedule = ready.schedule
    tab = url(ready, "settings-schedule-access", schedule.sysid)
    admin = client_for(ready.a.admin)
    with subtests.test("the tab shows the access as it is, to who manages access"):
        html = assert_safe(admin.get(url(ready, "settings-schedule", schedule.sysid)))
        assert tab in html
        page = assert_safe(admin.get(tab))
        assert "Grupos que marcam" in page and "Salvar o acesso" in page
        box = re.search(rf'<input[^>]*value="{ready.a.groups["reception"]}"[^>]*>', page).group(0)
        assert 'name="writer_groups"' in box and "checked" in box
    with subtests.test("the finance books, the reception only reads, and the calendar follows"):
        current = _access(ready, schedule.sysid)
        response = admin.post(tab, _access_data(ready, ("finance",), ("reception",), current.revision))
        assert response.status_code == 302 and response["Location"] == tab
        changed = _access(ready, schedule.sysid)
        assert changed.writer_group_ids == (ready.a.groups["finance"],)
        assert changed.reader_group_ids == (ready.a.groups["reception"],)
        assert changed.writer_user_ids == current.writer_user_ids
        assert not _schedules(ready, ready.a.reception)[schedule.name].writable
        assert _schedules(ready, ready.a.finance)[schedule.name].writable
        query = {
            "patient": ready.patient.sysid,
            "schedule": schedule.sysid,
            "appointment_type": ready.kind.sysid,
            "day": ready.monday.isoformat(),
        }
        offered = assert_safe(client_for(ready.a.reception).get(url(ready, "book"), query))
        assert f'value="{schedule.sysid}"' not in offered  # The reception no longer books there.
        with ready.as_user(ready.a.finance) as actor:
            calendars = {item.calendar_id: item for item in SchedulingService().calendars(actor=actor)}
        assert calendars[schedule.calendar_id].writable
    with subtests.test("back to the reception, which books as before"):
        current = _access(ready, schedule.sysid)
        response = admin.post(tab, _access_data(ready, ("reception",), (), current.revision))
        assert response.status_code == 302
        reception = client_for(ready.a.reception)
        html = assert_safe(reception.get(url(ready, "book"), query))
        slot = next(value for value in re.findall(r'name="slot" value="([^"]+)"', html))
        booking = {**query, "slot": slot, "payment_kind": "private", "idempotency_key": "back"}
        booked = reception.post(url(ready, "book"), booking, follow=True)
        assert "Consulta marcada." in booked.content.decode()
        assert _schedules(ready, ready.a.finance).get(schedule.name) is None


def test_the_access_tab_is_only_for_who_manages_access(ready, subtests):
    schedule = ready.schedule
    tab = url(ready, "settings-schedule-access", schedule.sysid)
    before = _access(ready, schedule.sysid)
    for role in ("reception", "doctor", "finance"):
        client = client_for(getattr(ready.a, role))
        with subtests.test("no tab and no page", role=role):
            if role != "finance":  # The finance does not read this schedule at all.
                assert tab not in assert_safe(client.get(url(ready, "settings-schedule", schedule.sysid)))
                assert tab not in assert_safe(client.get(url(ready, "schedule", schedule.sysid)))
            assert client.get(tab).status_code == 404
        with subtests.test("the direct post is refused and changes nothing", role=role):
            response = client.post(tab, _access_data(ready, (role if role != "doctor" else "physicians",), (), 1))
            assert response.status_code == 404
            assert _access(ready, schedule.sysid) == before


def test_the_access_tab_refuses_a_stale_revision(ready):
    schedule = ready.schedule
    tab = url(ready, "settings-schedule-access", schedule.sysid)
    admin = client_for(ready.a.admin)
    seen = _access(ready, schedule.sysid).revision
    # Somebody else changes the schedule after the page opened.
    with ready.as_user(ready.a.admin) as actor:
        SchedulingService().set_schedule_access(
            actor=actor,
            schedule_id=schedule.sysid,
            writer_group_ids=(ready.a.groups["reception"], ready.a.groups["physicians"]),
            reader_group_ids=(),
            expected_revision=seen,
        )
    other = _access(ready, schedule.sysid)
    response = admin.post(tab, _access_data(ready, ("finance",), (), seen), follow=True)
    assert response.redirect_chain[-1][0] == tab
    assert "A agenda mudou desde que a página abriu" in response.content.decode()
    assert _access(ready, schedule.sysid) == other


def test_organization_b_neither_sees_nor_changes_the_access_of_a(ready, subtests):
    schedule = ready.schedule
    before = _access(ready, schedule.sysid)
    tab = url(ready, "settings-schedule-access", schedule.sysid, organization=ready.org_b)
    admin_b = client_for(ready.b.admin)
    with subtests.test("page"):
        assert admin_b.get(tab).status_code == 404
    with subtests.test("post"):
        data = {"writer_groups": [str(ready.b.groups["reception"])], "revision": before.revision}
        assert admin_b.post(tab, data).status_code == 404
        assert _access(ready, schedule.sysid) == before
    with subtests.test("service"), ready.as_user(ready.b.admin, ready.org_b) as actor:
        from skeleton.service_api import NotFound

        with pytest.raises(NotFound):
            SchedulingService().schedule_access(actor=actor, schedule_id=schedule.sysid)


def test_the_council_by_region_on_the_settings_page(ready, subtests):
    """#210: the nutritionist is "CRN-3 54321", the doctor "CRM-SP 123456"; CRN with a UF and no region is refused."""
    admin = client_for(ready.a.admin)
    settings = url(ready, "settings-professional-new")
    listed = url(ready, "settings-professionals")
    with subtests.test("one of UF and region shows, as the council asks"):
        html = assert_safe(admin.get(settings))
        region = re.search(r'<input[^>]*name="professional-council_region"[^>]*>', html).group(0)
        state = re.search(r'<select[^>]*name="professional-council_state"[^>]*>', html).group(0)
        assert 'data-show-when="professional-council=crefito|crfa|crn|crp"' in region
        assert 'data-show-when="professional-council=crm|cro|coren|other"' in state
    with subtests.test("CRN with region 3"):
        data = _professional(
            "Nutri Três",
            **{
                "professional-council": "crn",
                "professional-council_number": "54321",
                "professional-council_region": "3",
            },
        )
        assert admin.post(settings, data).status_code == 302
        assert _professionals(ready)["Nutri Três"].council_label == "CRN-3 54321"
        assert "CRN-3 54321" in assert_safe(admin.get(listed))
    with subtests.test("CRM with UF SP"):
        data = _professional(
            "Dr. Uefe",
            **{"professional-council_number": "123456", "professional-council_state": "SP"},
        )
        assert admin.post(settings, data).status_code == 302
        assert _professionals(ready)["Dr. Uefe"].council_label == "CRM-SP 123456"
    with subtests.test("CRN with a UF and no region: refused on the field"):
        data = _professional(
            "Nutri Errada",
            **{
                "professional-council": "crn",
                "professional-council_number": "54321",
                "professional-council_state": "SP",
            },
        )
        response = admin.post(settings, data)
        assert response.status_code == 400
        assert "organizado por região" in response.content.decode()
        assert response.context["form"].errors["council_region"]
        assert "Nutri Errada" not in _professionals(ready)
    with subtests.test("a region out of 1 to 99: refused on the field"):
        data = _professional(
            "Nutri Cem",
            **{
                "professional-council": "crn",
                "professional-council_number": "54321",
                "professional-council_region": "100",
            },
        )
        response = admin.post(settings, data)
        assert response.status_code == 400 and response.context["form"].errors["council_region"]
    with subtests.test("an old CRN-SP stays listed, with the warning to correct it"):
        from ..models import Professional

        with ready.as_user(ready.a.admin) as actor:
            old = SchedulingService().register_professional(actor=actor, display_name="Nutri Antiga", council="crn")
            row = Professional.objects.get(pk=old.sysid)
            row.council_number, row.council_state = "54321", "SP"
            row.save()
        html = assert_safe(admin.get(listed))
        assert "CRN-SP 54321" in html and "Falta a região do CRN" in html


def test_each_calendar_has_its_own_subscription_link(ready, subtests):
    calendar = ready.schedule.calendar_id
    subscribe = url(ready, "calendar-subscribe", calendar)
    reception, doctor = client_for(ready.a.reception), client_for(ready.a.doctor)
    appointment = book(ready, 9, notes="queixa sigilosa")
    with subtests.test("on the page of the schedule"):
        html = assert_safe(reception.get(url(ready, "schedule", ready.schedule.sysid)))
        assert subscribe in html and "Assinar no celular" in html
    with subtests.test("GET explains the link without issuing any, with no-store"):
        response = reception.get(subscribe)
        html = assert_safe(response)
        assert response.status_code == 200 and "no-store" in response["Cache-Control"]
        assert "Gerar link de assinatura" in html and not response.context["url"]
    with subtests.test("POST without CSRF is refused"):
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(ready.a.reception)
        assert csrf_client.post(subscribe).status_code == 403
    with subtests.test("who does not read the schedule sees no link and gets a 404"):
        finance = client_for(ready.a.finance)
        assert finance.get(subscribe).status_code == 404
        assert finance.post(subscribe).status_code == 404
        assert finance.get(url(ready, "schedule", ready.schedule.sysid)).status_code == 404
        assert subscribe not in assert_safe(finance.get(url(ready, "schedules")))
    with subtests.test("organization B gets a 404 for a calendar of A"):
        other = client_for(ready.b.admin)
        other_url = url(ready, "calendar-subscribe", calendar, organization=ready.org_b)
        assert other.get(other_url).status_code == 404
        assert other.post(other_url).status_code == 404
    # Each person issues their own link on POST; the app shows it once with no-store and never stores it.
    links = {}
    for name, client in (("doctor", doctor), ("reception", reception)):
        issued = client.post(subscribe)
        assert issued.status_code == 201 and "no-store" in issued["Cache-Control"]
        links[name] = issued.context["url"]
        assert links[name] in issued.content.decode()
    with subtests.test("the owner of the schedule reads the kind and the code, never the patient"):
        feed = Client().get(links["doctor"])
        assert feed.status_code == 200 and feed["Content-Type"].startswith("text/calendar")
        body = feed.content.decode()
        assert f"Consulta · {appointment.code}" in body
        assert "Maria" not in body and "queixa sigilosa" not in body and str(ready.patient.sysid) not in body
    with subtests.test("a group taken out by the schedule stops receiving through the link, on the next request"):
        assert Client().get(links["reception"]).status_code == 200
        with ready.as_user(ready.a.admin) as admin:
            current = SchedulingService().schedule(actor=admin, schedule_id=ready.schedule.sysid)
            SchedulingService().set_schedule_access(
                actor=admin,
                schedule_id=current.sysid,
                writer_group_ids=(),
                reader_group_ids=(),
                expected_revision=current.revision,
            )
        assert Client().get(links["reception"]).status_code == 404
        assert reception.get(subscribe).status_code == 404
        # The owner keeps the schedule and the link.
        assert Client().get(links["doctor"]).status_code == 200


def test_the_core_service_leaves_the_calendar_of_a_schedule_to_the_schedule(ready, subtests, monkeypatch):
    from skeleton.contrib.calendar.service_api import CalendarService
    from skeleton.service_api import Conflict

    from .. import calendar_bridge

    admin = client_for(ready.a.admin)

    def unmarked(actor, *, schedule_id, idempotency_key, **values):
        created = CalendarService().create_shared_calendar(
            actor=actor, idempotency_key=f"old:{idempotency_key}", **values
        )
        return created.sysid

    with subtests.test("the core calendar service refuses to rename, share or delete a managed calendar"):
        with ready.as_user(ready.a.admin) as actor:
            calendars = {item.sysid: item for item in CalendarService().calendars(actor=actor)}
            cal = calendars[ready.schedule.calendar_id]
            with pytest.raises(Conflict) as err:
                CalendarService().rename_calendar(
                    actor=actor, calendar_id=cal.sysid, name="Outro", expected_revision=cal.revision
                )
            assert err.value.code == "managed_calendar"
            with pytest.raises(Conflict) as err:
                CalendarService().set_calendar_sharing(
                    actor=actor, calendar_id=cal.sysid, expected_revision=cal.revision
                )
            assert err.value.code == "managed_calendar"
            with pytest.raises(Conflict) as err:
                CalendarService().delete_calendar(actor=actor, calendar_id=cal.sysid, expected_revision=cal.revision)
            assert err.value.code == "managed_calendar"
        with ready.as_user(ready.a.reception) as actor:
            (entry,) = SchedulingService().calendars(actor=actor)
        assert entry.name == "Agenda da Dra. Ana"
    # A schedule created before the core had the marker: its calendar has no origin yet.
    with ready.as_user(ready.a.admin) as actor, monkeypatch.context() as patched:
        patched.setattr(calendar_bridge, "create_calendar", unmarked)
        room = SchedulingService().add_room(actor=actor, name="Sala 1", idempotency_key="room")
        SchedulingService().create_schedule(
            actor=actor,
            name="Sala antiga",
            room_id=room.sysid,
            writer_group_ids=(ready.a.groups["reception"],),
            idempotency_key="old-room",
        )
    claim = url(ready, "settings-schedules")
    with subtests.test("who manages access is told, in Configurações › Agendas, and nobody else"):
        html = assert_safe(admin.get(claim))
        assert "1 agenda foi criada antes" in html and "Vincular à agenda médica" in html
        # The routine list of the schedules has no form.
        assert "Vincular à agenda médica" not in assert_safe(admin.get(url(ready, "schedules")))
        reception = client_for(ready.a.reception)
        assert "Vincular à agenda médica" not in assert_safe(reception.get(claim))
        assert reception.post(claim).status_code == 404
        assert client_for(ready.a.doctor).post(claim).status_code == 404
        assert admin.post(url(ready, "schedules")).status_code == 405
    with subtests.test("marking once is enough"):
        response = admin.post(claim, follow=True)
        html = assert_safe(response)
        assert response.redirect_chain[-1][0] == claim
        assert "1 calendário foi vinculado à agenda médica" in html and "Vincular à agenda médica" not in html
        response = admin.post(claim, follow=True)
        assert "já estavam vinculados" in assert_safe(response)


def test_the_schedules_page_lists_the_calendars_the_person_reads(ready, subtests):
    from skeleton.contrib.calendar.service_api import CalendarService

    reception = client_for(ready.a.reception)
    ics = url(ready, "calendar-ics", ready.schedule.calendar_id)
    with subtests.test("the schedules, with this app's download and subscription links only"):
        html = assert_safe(reception.get(url(ready, "schedules")))
        section = html[html.index('id="schedules-heading"') :]
        assert "Agendas de atendimento" in section and url(ready, "schedule", ready.schedule.sysid) in section
        assert ics in section
        assert url(ready, "calendar-subscribe", ready.schedule.calendar_id) in section
        assert "Abrir o calendário" not in section and "Calendários compartilhados" not in section
        assert "só daquele calendário" in section
        assert "Vincular à agenda médica" not in html
        assert "valem só para as agendas de atendimento" not in section
        assert "Outros calendários" not in section and "Maria" not in html
    with subtests.test("the other calendars apart, when the person has a personal calendar"):
        with ready.as_user(ready.a.reception) as actor:
            CalendarService().my_calendars(actor=actor)
        section = assert_safe(reception.get(url(ready, "schedules")))
        section = section[section.index('id="calendars-heading"') :]
        assert "Outros calendários" in section and "Seu calendário" in section
        assert "valem só para as agendas de atendimento" in section
    with subtests.test(
        "the download is of that calendar, matches core export, supports busy=1 and rejects invalid busy"
    ):
        appointment = book(ready, 10)
        response = reception.get(ics)
        assert response.status_code == 200 and response["Content-Type"].startswith("text/calendar")
        assert "attachment" in response["Content-Disposition"] and "no-store" in response["Cache-Control"]
        with ready.as_user(ready.a.reception) as actor:
            expected = CalendarService().export_calendar(actor=actor, calendar_id=ready.schedule.calendar_id)
        assert response.content.decode() == expected and f"Consulta · {appointment.code}" in expected
        busy = reception.get(f"{ics}?busy=1")
        assert busy.status_code == 200 and "Ocupado" in busy.content.decode()
        assert f"Consulta · {appointment.code}" not in busy.content.decode()
        assert reception.get(f"{ics}?busy=sim").status_code == 400
        assert client_for(ready.a.finance).get(ics).status_code == 404
        assert (
            client_for(ready.b.admin)
            .get(url(ready, "calendar-ics", ready.schedule.calendar_id, organization=ready.org_b))
            .status_code
            == 404
        )
    with subtests.test("who reads no schedule sees no calendar of one"):
        html = assert_safe(client_for(ready.a.finance).get(url(ready, "schedules")))
        assert "Agenda da Dra. Ana" not in html and "Nenhuma agenda." in html
    with subtests.test("organization B sees nothing of A"):
        html = assert_safe(client_for(ready.b.admin).get(url(ready, "schedules", organization=ready.org_b)))
        assert "Agenda da Dra. Ana" not in html and str(ready.schedule.calendar_id) not in html


def test_setup_page_checks_the_profile_groups(clinic):
    groups = clinic.a.groups
    setup_patients(clinic)
    page = client_for(clinic.a.admin).get(reverse("med_scheduling:setup", args=(clinic.org_a.pk,)))
    form = page.context["form"]
    assert form["manager_groups"].value() == [str(groups["reception"])]
    assert set(form["reader_groups"].value()) == {
        str(groups[key]) for key in ("professionals", "physicians", "finance", "clinic_admins")
    }
    assert form["practice_name"].value() == "Consultório"


# ---------------------------------------------------------- #211 edit and deactivate rooms and professionals


def _rooms(ready, active_only=False):
    with ready.as_user(ready.a.admin) as actor:
        return {item.name: item for item in SchedulingService().rooms(actor=actor, active_only=active_only)}


def _edit_fields(form, current, **values):
    """What the edit page of a professional or a room sends: the record as it is, then ``values``."""
    data = {"revision": current.revision, **form}
    data.update(values)
    return {name: value for name, value in data.items() if value is not None}


def _professional_fields(item, **values):
    form = {
        "display_name": item.display_name,
        "council": item.council,
        "council_number": item.council_number,
        "council_state": item.council_state,
        "council_region": item.council_region or "",
        "specialty": item.specialty,
        "cns": item.cns,
        "is_active": "on" if item.is_active else None,
    }
    return _edit_fields(form, item, **values)


def test_rooms_and_professionals_are_edited_and_deactivated(ready, subtests):
    admin = client_for(ready.a.admin)
    settings = url(ready, "settings-rooms")
    professionals = url(ready, "settings-professionals")
    with ready.as_user(ready.a.admin) as actor:
        room = SchedulingService().add_room(actor=actor, name="Consultório 1", idempotency_key="room")
    booked = book(ready, 9, room_id=room.sysid)
    with subtests.test("the lists lead to each edit"):
        assert url(ready, "settings-room", room.sysid) in assert_safe(admin.get(settings))
        assert url(ready, "settings-professional", ready.doctor.sysid) in assert_safe(admin.get(professionals))
        assert_safe(admin.get(url(ready, "settings-room", room.sysid)))
        assert_safe(admin.get(url(ready, "settings-professional", ready.doctor.sysid)))
    with subtests.test("a second Consultório 1 is refused on the name"):
        data = {"room-name": "consultório 1 ", "room-kind": "room", "idempotency_key": "twice"}
        response = admin.post(url(ready, "settings-room-new"), data)
        assert response.status_code == 400 and response.context["form"].errors["name"]
        assert list(_rooms(ready)) == ["Consultório 1"]
    with subtests.test("renaming the room changes the list and the appointment shows it"):
        current = _rooms(ready)["Consultório 1"]
        data = _edit_fields({"name": "Consultório Azul", "kind": "room", "is_active": "on"}, current)
        response = admin.post(url(ready, "settings-room", room.sysid), data)
        assert response.status_code == 302 and response["Location"] == settings
        assert "Consultório Azul" in assert_safe(admin.get(settings))
        assert "Consultório Azul" in assert_safe(admin.get(url(ready, "appointment", booked.sysid)))
    with subtests.test("renaming the professional changes the list and the appointments"):
        with ready.as_user(ready.a.admin) as actor:
            item = SchedulingService().professional(actor=actor, professional_id=ready.doctor.sysid)
        response = admin.post(
            url(ready, "settings-professional", item.sysid), _professional_fields(item, display_name="Dra. Ana Souza")
        )
        assert response.status_code == 302 and response["Location"] == professionals
        assert "Dra. Ana Souza" in assert_safe(admin.get(professionals))
        assert "Dra. Ana Souza" in assert_safe(admin.get(url(ready, "appointment", booked.sysid)))
    with subtests.test("the CNS is typed in the edit and a wrong digit is refused on the field (#447)"):
        with ready.as_user(ready.a.admin) as actor:
            item = SchedulingService().professional(actor=actor, professional_id=ready.doctor.sysid)
        here = url(ready, "settings-professional", item.sysid)
        assert 'name="cns"' in assert_safe(admin.get(here))
        refused = admin.post(here, _professional_fields(item, cns="700000000000004"))
        assert refused.status_code == 400 and refused.context["form"].errors["cns"]
        assert admin.post(here, _professional_fields(item, cns="700 0000 0000 0005")).status_code == 302
        with ready.as_user(ready.a.admin) as actor:
            assert SchedulingService().professional(actor=actor, professional_id=item.sysid).cns == "700000000000005"
    with subtests.test("the deactivated room leaves the choices; the appointment keeps it"):
        current = _rooms(ready)["Consultório Azul"]
        data = _edit_fields({"name": current.name, "kind": "room"}, current)
        assert admin.post(url(ready, "settings-room", room.sysid), data).status_code == 302
        assert "Consultório Azul" not in _rooms(ready, active_only=True)
        new_schedule = assert_safe(admin.get(url(ready, "settings-schedule-new")))
        assert f'value="{room.sysid}"' not in new_schedule
        assert "Consultório Azul" in assert_safe(admin.get(url(ready, "appointment", booked.sysid)))
        assert "Inativa" in assert_safe(admin.get(settings))
    with subtests.test("the deactivated professional leaves the lists; the appointment stays"):
        with ready.as_user(ready.a.admin) as actor:
            item = SchedulingService().professional(actor=actor, professional_id=ready.doctor.sysid)
        assert (
            admin.post(url(ready, "settings-professional", item.sysid), _professional_fields(item, is_active=None))
        ).status_code == 302
        assert "Dra. Ana Souza" not in {p.display_name for p in _active_professionals(ready)}
        assert detail(ready, booked.sysid).status == "scheduled"


def _active_professionals(ready):
    with ready.as_user(ready.a.admin) as actor:
        return SchedulingService().professionals(actor=actor)


def test_the_edit_of_a_room_with_a_stale_revision_saves_nothing(ready):
    admin = client_for(ready.a.admin)
    with ready.as_user(ready.a.admin) as actor:
        room = SchedulingService().add_room(actor=actor, name="Sala 1", idempotency_key="room")
        SchedulingService().update_room(
            actor=actor, room_id=room.sysid, changes=(("name", "Sala Um"),), expected_revision=room.revision
        )
    page = url(ready, "settings-room", room.sysid)
    data = _edit_fields({"name": "Sala Antiga", "kind": "room", "is_active": "on"}, room)
    response = admin.post(page, data, follow=True)
    assert response.redirect_chain[-1][0] == page
    assert "A sala mudou desde que a página abriu" in response.content.decode()
    assert list(_rooms(ready)) == ["Sala Um"]


def test_who_does_not_manage_the_practice_neither_sees_nor_sends_the_edits(ready, subtests):
    with ready.as_user(ready.a.admin) as actor:
        room = SchedulingService().add_room(actor=actor, name="Sala 1", idempotency_key="room")
        item = SchedulingService().professional(actor=actor, professional_id=ready.doctor.sysid)
    pages = {
        "room": url(ready, "settings-room", room.sysid),
        "professional": url(ready, "settings-professional", item.sysid),
    }
    posts = {
        "room": _edit_fields({"name": "Outra", "kind": "room", "is_active": "on"}, room),
        "professional": _professional_fields(item, display_name="Outra"),
    }
    doctor = client_for(ready.a.doctor)  # Reads the practice, does not change it.
    with subtests.test("no edit link and no new item"):
        html = assert_safe(doctor.get(url(ready, "settings-rooms"))) + assert_safe(
            doctor.get(url(ready, "settings-professionals"))
        )
        assert pages["room"] not in html and pages["professional"] not in html
        assert "Sala 1" in html and "Dra. Ana" in html
        assert "Nova sala" not in html and "Novo profissional" not in html
        for name in ("settings-room-new", "settings-professional-new"):
            assert doctor.get(url(ready, name)).status_code == 404
    for name, page in pages.items():
        with subtests.test("refused", record=name):
            assert doctor.get(page).status_code == 404
            assert doctor.post(page, posts[name]).status_code == 404
    other = client_for(ready.b.admin)
    for name in pages:
        with subtests.test("organization B", record=name):
            address = url(
                ready, f"settings-{name}", room.sysid if name == "room" else item.sysid, organization=ready.org_b
            )
            assert other.get(address).status_code == 404
            assert other.post(address, posts[name]).status_code == 404
    assert list(_rooms(ready)) == ["Sala 1"]
    with ready.as_user(ready.a.admin) as actor:
        assert SchedulingService().professional(actor=actor, professional_id=item.sysid).display_name == "Dra. Ana"
