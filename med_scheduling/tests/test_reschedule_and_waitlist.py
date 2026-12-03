"""The slot a cancellation opens goes to the waitlist, and a reschedule changes schedule with its history (#206).

B6: the reschedule offered only the same schedule, lost the old date, took no typed day and went to
days without a grid. B7: cancelling did not remind of who waited. B8: the waitlist took no professional.
"""

import re
from datetime import date, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from django.test import Client
from django.urls import reverse

from skeleton.service_api import Conflict

from ..plan import nearest_open_day
from ..service_api import AvailabilityRuleInput, ScheduleTypeInput, SchedulingService
from .booking import at, book, prepare
from .helpers import new_patient


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def url(ready, name, *args):
    return reverse(f"med_scheduling:{name}", args=(ready.org_a.pk, *args))


def other_schedule(ready, name="Agenda da Dra. Bia", kinds=(), doctor_writes=False):
    """Another professional's schedule, the reception writes it; Mondays 08:00-12:00; ``kinds`` it takes."""
    service = SchedulingService()
    with ready.as_user(ready.a.admin) as admin:
        professional = service.register_professional(actor=admin, display_name=f"Dra. {name}", idempotency_key=name)
        schedule = service.create_schedule(
            actor=admin,
            name=name,
            professional_id=professional.sysid,
            writer_group_ids=(ready.a.groups["reception"],),
            writer_user_ids=(ready.a.doctor.pk,) if doctor_writes else (),
            idempotency_key=name,
        )
    with ready.as_user(ready.a.reception) as actor:
        service.set_availability(
            actor=actor,
            schedule_id=schedule.sysid,
            rules=(AvailabilityRuleInput(0, 8 * 60, 12 * 60, date(2026, 1, 1)),),
            expected_revision=schedule.revision,
        )
        schedule = service.schedule(actor=actor, schedule_id=schedule.sysid)
        if kinds:
            service.set_schedule_types(
                actor=actor,
                schedule_id=schedule.sysid,
                types=tuple(ScheduleTypeInput(kind.sysid) for kind in kinds),
                expected_revision=schedule.revision,
            )
    return schedule


def detail(ready, appointment_id, user=None):
    with ready.as_user(user or ready.a.reception) as actor:
        return SchedulingService().appointment(actor=actor, appointment_id=appointment_id)


def wait(ready, key, *, patient=None, schedule=None, kind=None, earliest=None):
    with ready.as_user(ready.a.reception) as actor:
        return SchedulingService().add_to_waitlist(
            actor=actor,
            patient_id=(patient or ready.patient).sysid,
            appointment_type_id=(kind or ready.kind).sysid,
            schedule_id=schedule.sysid if schedule else None,
            earliest_date=earliest or ready.monday,
            idempotency_key=key,
        )


def cancel(ready, appointment):
    with ready.as_user(ready.a.reception) as actor:
        return SchedulingService().cancel(
            actor=actor, appointment_id=appointment.sysid, reason="patient", expected_revision=appointment.revision
        )


# ------------------------------------------------------------------ the next day with a grid, pure


def test_the_next_and_the_previous_day_skip_the_days_without_a_period():
    mondays = {date(2026, 12, 7), date(2026, 12, 14), date(2026, 12, 21)}
    assert nearest_open_day(mondays, date(2026, 12, 7)) == date(2026, 12, 14)
    assert nearest_open_day(mondays, date(2026, 12, 8)) == date(2026, 12, 14)
    assert nearest_open_day(mondays, date(2026, 12, 21)) is None
    assert nearest_open_day(mondays, date(2026, 12, 14), forward=False) == date(2026, 12, 7)
    assert nearest_open_day(mondays, date(2026, 12, 14), forward=False, floor=date(2026, 12, 8)) is None
    assert nearest_open_day(set(), date(2026, 12, 7)) is None


# ------------------------------------------------------------------ the service


def test_a_reschedule_keeps_where_and_when_the_appointment_was(ready, subtests):
    other = other_schedule(ready)
    first = book(ready, 9)
    with subtests.test("in the same schedule: a line with the time it left"):
        with ready.as_user(ready.a.reception) as actor:
            moved = SchedulingService().reschedule(
                actor=actor, appointment_id=first.sysid, starts_at=at(ready, 10), expected_revision=first.revision
            )
        (line,) = detail(ready, moved.sysid).moves
        assert (line.from_schedule_id, line.from_starts_at, line.from_ends_at) == (
            ready.schedule.sysid,
            at(ready, 9),
            at(ready, 9, 30),
        )
        assert moved.sysid == first.sysid and moved.starts_at == at(ready, 10)
    with subtests.test("to another schedule: the new appointment keeps the history and this move"):
        with ready.as_user(ready.a.reception) as actor:
            again = SchedulingService().reschedule(
                actor=actor,
                appointment_id=moved.sysid,
                schedule_id=other.sysid,
                starts_at=at(ready, 11),
                expected_revision=moved.revision,
            )
        lines = detail(ready, again.sysid).moves
        assert [(line.from_schedule_id, line.from_starts_at) for line in lines] == [
            (ready.schedule.sysid, at(ready, 9)),
            (ready.schedule.sysid, at(ready, 10)),
        ]
        left = detail(ready, moved.sysid)
        assert (left.appointment.status, left.cancel_reason) == ("cancelled", "rescheduled")
        assert again.schedule_id == other.sysid and again.starts_at == at(ready, 11)
    with subtests.test("negative: a schedule that does not take the kind refuses the move"):
        assessment = _kind(ready, "avaliacao", "Avaliação")
        third = other_schedule(ready, "Agenda da Nutri", kinds=(assessment,))
        with ready.as_user(ready.a.reception) as actor, pytest.raises(Conflict) as error:
            SchedulingService().reschedule(
                actor=actor,
                appointment_id=again.sysid,
                schedule_id=third.sysid,
                starts_at=at(ready, 9),
                expected_revision=again.revision,
            )
        assert error.value.code == "type_not_allowed"
        assert detail(ready, again.sysid).appointment.status == "scheduled"


def _kind(ready, code, name):
    with ready.as_user(ready.a.admin) as admin:
        return SchedulingService().add_appointment_type(
            actor=admin, code=code, name=name, duration_minutes=30, idempotency_key=code
        )


def test_the_candidates_of_a_cancelled_time_follow_the_kind_and_the_schedule(ready):
    other = other_schedule(ready)
    assessment = _kind(ready, "avaliacao", "Avaliação")
    anyone = wait(ready, "anyone")
    mine = wait(ready, "mine", patient=new_patient(ready, full_name="Paciente da Dra. Ana"), schedule=ready.schedule)
    theirs = wait(ready, "theirs", patient=new_patient(ready, full_name="Paciente da Dra. Bia"), schedule=other)
    wait(ready, "kind", patient=new_patient(ready, full_name="Paciente da Avaliação"), kind=assessment)
    with ready.as_user(ready.a.reception) as actor:
        found = SchedulingService().waitlist_candidates(
            actor=actor,
            schedule_id=ready.schedule.sysid,
            starts_at=at(ready, 9),
            ends_at=at(ready, 9, 30),
            appointment_type_id=ready.kind.sysid,
        )
    assert {entry.sysid for entry in found} == {anyone.sysid, mine.sysid}
    assert theirs.sysid not in {entry.sysid for entry in found}


# ------------------------------------------------------------------ the pages


def test_the_waitlist_takes_a_professional_and_marcar_opens_on_its_schedule(ready):
    other = other_schedule(ready)
    client = client_for(ready.a.reception)
    form = client.get(url(ready, "waitlist-new"), {"patient": ready.patient.sysid}).content.decode()
    assert 'name="schedule"' in form and "Qualquer agenda" in form and "Agenda da Dra. Bia" in form
    response = client.post(
        url(ready, "waitlist-new"),
        {
            "patient": ready.patient.sysid,
            "appointment_type": ready.kind.sysid,
            "schedule": other.sysid,
            "preferred_period": "any",
            "earliest_date": ready.monday.isoformat(),
            "priority": "normal",
            "idempotency_key": "with-schedule",
        },
    )
    assert response.status_code == 302
    with ready.as_user(ready.a.reception) as actor:
        (entry,) = SchedulingService().waitlist(actor=actor).items
    assert entry.schedule_id == other.sysid
    page = client.get(url(ready, "waitlist")).content.decode()
    assert re.search(r'data-label="Agenda">Agenda da Dra. Bia</td>', page)
    link = re.search(r'href="([^"]*entry=[^"]+)"', page).group(1).replace("&amp;", "&")
    query = parse_qs(urlsplit(link).query)
    assert query["schedule"] == [str(other.sysid)] and query["day"] == [ready.monday.isoformat()]
    html = client.get(link).content.decode()
    select = re.search(r'<select name="schedule".*?</select>', html, re.S).group(0)
    assert re.search(rf'<option value="{other.sysid}" selected>', select) and 'name="slot"' in html


def test_cancelling_offers_the_time_to_who_waits(ready, subtests):
    other = other_schedule(ready, doctor_writes=True)
    waiting = new_patient(ready, full_name="Paulo Henrique Esperando")
    entry = wait(ready, "paulo", patient=waiting)
    elsewhere = wait(ready, "bia", patient=new_patient(ready, full_name="Quem Espera a Dra. Bia"), schedule=other)
    first = book(ready, 10)
    cancel(ready, first)
    client = client_for(ready.a.reception)

    with subtests.test("the cancelled appointment shows who waits for the kind, with “Marcar neste horário”"):
        page = client.get(url(ready, "appointment", first.sysid)).content.decode()
        assert "Paulo Henrique Esperando" in page and "Marcar neste horário" in page
        assert "Quem Espera a Dra. Bia" not in page  # Waits for another schedule.
        links = [
            parse_qs(urlsplit(href.replace("&amp;", "&")).query)
            for href in re.findall(r'href="([^"]*entry=[^"]+)"', page)
        ]
        (query,) = links
        assert query["entry"] == [str(entry.sysid)] and query["schedule"] == [str(ready.schedule.sysid)]
        assert datetime.fromisoformat(query["slot"][0]) == at(ready, 10) and query["day"] == [ready.monday.isoformat()]
    with subtests.test("the link books the patient of the list in the freed time"):
        response = client.post(url(ready, "book"), {**{k: v[0] for k, v in query.items()}, "idempotency_key": "x"})
        assert response.status_code == 302
        with ready.as_user(ready.a.reception) as actor:
            (row,) = SchedulingService().appointments(actor=actor, patient_id=waiting.sysid).items
            assert [item.sysid for item in SchedulingService().waitlist(actor=actor).items] == [elsewhere.sysid]
        assert row.starts_at == at(ready, 10)
    with subtests.test("an entry with a professional shows only in the cancellations of that schedule"):
        theirs = book(ready, 9, key="bia", schedule_id=other.sysid)
        cancel(ready, theirs)
        page = client.get(url(ready, "appointment", theirs.sysid)).content.decode()
        assert "Quem Espera a Dra. Bia" in page and str(elsewhere.sysid) in page
    with subtests.test("negative: who does not manage the waitlist is not offered the time"):
        page = client_for(ready.a.doctor).get(url(ready, "appointment", theirs.sysid)).content.decode()
        assert "Quem Espera a Dra. Bia" not in page and "Marcar neste horário" not in page


def test_the_reschedule_goes_to_another_schedule_and_shows_where_it_came_from(ready, subtests):
    other = other_schedule(ready)
    appointment = book(ready, 9)
    client = client_for(ready.a.reception)
    page = url(ready, "reschedule", appointment.sysid)

    with subtests.test("the appointment links to the reschedule page and schedules that take the kind are offered"):
        assert page in client.get(url(ready, "appointment", appointment.sysid)).content.decode()
        html = client.get(page).content.decode()
        select = re.search(r'<select[^>]*name="schedule"[^>]*>.*?</select>', html, re.S).group(0)
        assert "Agenda da Dra. Ana" in select and "Agenda da Dra. Bia" in select
    with subtests.test("another schedule shows its free times"):
        html = client.get(page, {"schedule": other.sysid, "day": ready.monday.isoformat()}).content.decode()
        assert f'name="schedule" value="{other.sysid}"' in html and at(ready, 11).isoformat() in html
    with subtests.test("negative: a schedule that does not take the kind is refused, and nothing moves"):
        assessment = _kind(ready, "avaliacao", "Avaliação")
        third = other_schedule(ready, "Agenda da Nutri", kinds=(assessment,))
        current = detail(ready, appointment.sysid).appointment
        response = client.post(
            url(ready, "reschedule", appointment.sysid),
            {"revision": current.revision, "schedule": third.sysid, "day": ready.monday, "slot": at(ready, 11)},
        )
        assert response.status_code == 400 and "não atende este tipo" in response.content.decode()
        assert detail(ready, appointment.sysid).appointment.status == "scheduled"
    with subtests.test("moved: a new appointment there, saying where and when it was"):
        current = detail(ready, appointment.sysid).appointment
        response = client.post(
            url(ready, "reschedule", appointment.sysid),
            {
                "revision": current.revision,
                "schedule": other.sysid,
                "day": ready.monday.isoformat(),
                "slot": at(ready, 11).isoformat(),
            },
        )
        assert response.status_code == 302
        moved_id = response.url.rstrip("/").rsplit("/", 1)[1]
        html = client.get(response.url).content.decode()
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html))
        assert f"Remarcada de {ready.monday:%d/%m/%Y} 09:00 · Agenda da Dra. Ana, em" in text
        assert str(detail(ready, moved_id).appointment.schedule_id) == str(other.sysid)


def test_the_reschedule_day_takes_a_typed_date_and_the_days_skip_the_ones_without_a_grid(ready, subtests):
    appointment = book(ready, 9)
    client = client_for(ready.a.reception)
    appointment_page = url(ready, "appointment", appointment.sysid)
    page = url(ready, "reschedule", appointment.sysid)
    following = ready.monday + timedelta(days=7)

    with subtests.test("the day typed as dd/mm/aaaa shows its free times"):
        html = client.get(page, {"day": f"{following:%d/%m/%Y}"}).content.decode()
        offered = {value for value in re.findall(r'name="slot" value="([^"]+)"', html)}
        assert offered and all(value.startswith(following.isoformat()) for value in offered)
    with subtests.test("“Próximo dia” and “Dia anterior” of the reschedule go from Monday to Monday"):
        html = client.get(page, {"day": following.isoformat()}).content.decode()
        days = dict(re.findall(r'href="\?day=([\d-]+)">.*?(Dia anterior|Próximo dia)', html))
        assert days == {
            ready.monday.isoformat(): "Dia anterior",
            (following + timedelta(days=7)).isoformat(): "Próximo dia",
        }
    with subtests.test("the booking's “Próximo dia” too"):
        query = {
            "patient": ready.patient.sysid,
            "schedule": ready.schedule.sysid,
            "appointment_type": ready.kind.sysid,
            "day": ready.monday.isoformat(),
        }
        html = client.get(url(ready, "book"), query).content.decode()
        link = re.search(r'href="(\?[^"]+)"[^>]*>Próximo dia', html).group(1).replace("&amp;", "&")
        assert parse_qs(link[1:])["day"] == [following.isoformat()]
    with subtests.test("the history of a move in the same schedule"):
        current = detail(ready, appointment.sysid).appointment
        client.post(
            url(ready, "reschedule", appointment.sysid),
            {"revision": current.revision, "day": ready.monday.isoformat(), "slot": at(ready, 10).isoformat()},
        )
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", client.get(appointment_page).content.decode()))
        assert f"Remarcada de {ready.monday:%d/%m/%Y} 09:00 · Agenda da Dra. Ana, em" in text
