"""What is missing for a patient to book, who is on the list of professionals and what deactivating leaves (#463)."""

import re
from datetime import timedelta

import pytest
from django.utils import timezone

from skeleton.service_api import NotFound

from .. import extension
from ..extension import BookingPortal, BookingPortalStatus
from ..models import Professional
from ..service_api import SchedulingService
from .booking import book
from .test_views import client_for, kinds, ready, url  # noqa: F401 - ready is a fixture


def schedule_of(clinic):
    with clinic.as_user(clinic.a.admin) as actor:
        return SchedulingService().schedule(actor=actor, schedule_id=clinic.schedule.sysid)


def text_of(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def posted(clinic, page, **values):
    revisions = re.search(r'name="kind_revisions" value="([^"]*)"', page)
    return {
        "enabled": "True" if schedule_of(clinic).online_booking else "False",
        "min_notice_hours": "24",
        "horizon_days": "30",
        "revision": schedule_of(clinic).revision,
        **({"kind_revisions": revisions.group(1)} if revisions else {}),
        **values,
    }


def test_the_kinds_and_the_schedule_are_turned_on_in_one_page(ready, subtests):  # noqa: F811
    admin = client_for(ready.a.reception)
    online = url(ready, "settings-schedule-online", ready.schedule.sysid)
    page = admin.get(online).content.decode()
    assert "0 de 2 prontos" in page and "Falta escolher" in page and "Falta publicar" in page
    with subtests.test("the kind ticked and the schedule published by the button of the list"):
        response = admin.post(online, posted(ready, page, kinds=[str(ready.kind.sysid)], publish="1"))
        assert (response.status_code, response["Location"]) == (302, online)
        page = admin.get(online).content.decode()
        assert "2 de 2 prontos" in page and "Publicada" in page and "Tirar do portal" in page
        assert schedule_of(ready).online_booking and kinds(ready)[ready.kind.code].online_booking
        assert "Publicada" in admin.get(url(ready, "settings-schedules")).content.decode()
    with subtests.test("saving the window keeps what is on"):
        response = admin.post(online, posted(ready, page, kinds=[str(ready.kind.sysid)], horizon_days="15"))
        assert response.status_code == 302 and schedule_of(ready).online_booking
        assert schedule_of(ready).online_horizon_days == 15 and kinds(ready)[ready.kind.code].online_booking
    with subtests.test("a kind changed since the page opened is not switched, and nothing else is saved"):
        revision = kinds(ready)[ready.kind.code].revision
        with ready.as_user(ready.a.admin) as actor:
            SchedulingService().update_appointment_type(
                actor=actor,
                type_id=ready.kind.sysid,
                changes=(("duration_minutes", 25),),
                expected_revision=revision,
            )
        response = admin.post(online, posted(ready, page, kinds=[], horizon_days="7"), follow=True)
        assert "mudou" in response.content.decode()
        assert kinds(ready)[ready.kind.code].online_booking and schedule_of(ready).online_horizon_days == 15
    with subtests.test("a page that sent no kinds switches none"):
        data = {"enabled": "True", "min_notice_hours": "24", "horizon_days": "20"}
        assert admin.post(online, {**data, "revision": schedule_of(ready).revision}).status_code == 302
        assert kinds(ready)[ready.kind.code].online_booking
    with subtests.test("off the portal"):
        page = admin.get(online).content.decode()
        assert admin.post(online, posted(ready, page, kinds=[str(ready.kind.sysid)], publish="0")).status_code == 302
        assert not schedule_of(ready).online_booking
    with subtests.test("who does not write the schedule changes nothing, and neither does another organization"):
        assert client_for(ready.a.finance).post(online, posted(ready, page, publish="1")).status_code == 404
        other = url(ready, "settings-schedule-online", ready.schedule.sysid, organization=ready.org_b)
        assert client_for(ready.b.admin).get(other).status_code == 404
        assert not schedule_of(ready).online_booking


def test_the_portal_of_another_app_enters_the_checklist(ready, monkeypatch, subtests):  # noqa: F811
    admin = client_for(ready.a.reception)
    online = url(ready, "settings-schedule-online", ready.schedule.sysid)
    states = [
        (BookingPortalStatus(False, "", "med_scheduling:settings-types"), "0 de 4 prontos", "Falta ligar"),
        (BookingPortalStatus(True, "https://clinic.example.test/"), "2 de 4 prontos", "Copiar endereço"),
    ]
    for status, count, label in states:
        with subtests.test(open=status.is_open):
            portal = BookingPortal(code="med_finance.portal", status=lambda *, actor, now=status: now)
            monkeypatch.setattr(extension, "BOOKING_PORTALS", {portal.code: portal})
            page = admin.get(online).content.decode()
            assert count in page and label in page
    with subtests.test("one that refuses says nothing, and the page asks to check it"):

        def refuses(*, actor):
            raise NotFound()

        portal = BookingPortal(code="med_finance.portal", status=refuses)
        monkeypatch.setattr(extension, "BOOKING_PORTALS", {portal.code: portal})
        page = admin.get(online).content.decode()
        assert "0 de 2 prontos" in page and "confira também se ele está ligado" in page


def test_a_kind_that_needs_a_room_is_not_offered(ready):  # noqa: F811
    revision = kinds(ready)[ready.kind.code].revision
    with ready.as_user(ready.a.admin) as actor:
        SchedulingService().update_appointment_type(
            actor=actor,
            type_id=ready.kind.sysid,
            changes=(("online_booking", True), ("requires_room", True)),
            expected_revision=revision,
        )
        found = SchedulingService().online_readiness(actor=actor, schedule_id=ready.schedule.sysid)
    assert found.offered == 0 and found.kinds[0].requires_room
    page = (
        client_for(ready.a.reception).get(url(ready, "settings-schedule-online", ready.schedule.sysid)).content.decode()
    )
    assert "porque exigem sala" in page and 'name="kinds"' not in page


def test_deactivating_a_professional_shows_what_stays(ready, subtests):  # noqa: F811
    doctor = ready.schedule.professional_id
    edit = url(ready, "settings-professional", doctor)
    admin = client_for(ready.a.admin)
    with subtests.test("nothing ahead, nothing to tell"):
        assert "Antes de desativar" not in admin.get(edit).content.decode()
    book(ready, 9)
    revision = schedule_of(ready).revision
    with ready.as_user(ready.a.admin) as actor:
        SchedulingService().set_online_booking(
            actor=actor, schedule_id=ready.schedule.sysid, enabled=True, expected_revision=revision
        )
        found = SchedulingService().professional_pending(actor=actor, professional_id=doctor)
    assert found.appointments == 1 and found.first_at > timezone.now() - timedelta(minutes=1)
    assert [item.sysid for item in found.published] == [ready.schedule.sysid]
    with subtests.test("the page tells the appointments and the open booking, with where to solve each"):
        page = text_of(admin.get(edit).content.decode())
        assert "Antes de desativar" in page and "1 consulta futura" in page and "Tirar do portal" in page
        assert "Secreta" not in page and "Abrir Pessoas" in page
    with subtests.test("once deactivated, the appointments are in the list of who needs another time (#462)"):
        with ready.as_user(ready.a.admin) as actor:
            current = SchedulingService().professional(actor=actor, professional_id=doctor)
            SchedulingService().set_professional_active(
                actor=actor, professional_id=doctor, active=False, expected_revision=current.revision
            )
        html = admin.get(edit).content.decode()
        listed = url(ready, "to-reschedule")
        assert "O que ficou pendente" in html and f'href="{listed}"><svg' in html and "Ver em A remarcar" in html
        assert "Secreta" in admin.get(listed).content.decode()
    with subtests.test("who reads no schedule counts nothing; another organization reads no professional"):
        with ready.as_user(ready.b.admin, ready.org_b) as actor, pytest.raises(NotFound):
            SchedulingService().professional_pending(actor=actor, professional_id=doctor)


def test_the_list_of_professionals_says_what_the_council_lacks(ready, subtests):  # noqa: F811
    cases = (
        ("Dra. Um", {"council": "crm"}, "Falta o número do CRM"),
        ("Dra. Dois", {"council": "crm", "council_number": "123"}, "Falta a UF do CRM"),
        ("Nutri. Três", {"council": "crn", "council_number": "123"}, "Falta a região do CRN"),
    )
    with ready.as_user(ready.a.admin) as actor:
        for name, values, _missing in cases:
            # As registered before the council was checked as a whole (#210).
            row = Professional.objects.get(
                pk=SchedulingService()
                .register_professional(actor=actor, display_name=name, council=values["council"], idempotency_key=name)
                .sysid
            )
            row.council_number = values.get("council_number", "")
            row.save()
    page = client_for(ready.a.admin).get(url(ready, "settings-professionals")).content.decode()
    for name, _values, missing in cases:
        with subtests.test(name):
            assert missing in page.split(name, 1)[1].split("</tr>", 1)[0]


def test_the_access_of_a_schedule_says_who_always_books(ready):  # noqa: F811
    page = client_for(ready.a.admin).get(url(ready, "settings-schedule-access", ready.schedule.sysid)).content.decode()
    assert "Sempre marca" in page and "na própria agenda" in page
