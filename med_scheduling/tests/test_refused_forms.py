"""A refused form of the schedule pages comes back with what was typed and the error on its field (#158)."""

import re
from types import SimpleNamespace

from skeleton.service_api import InvalidInput

from ..forms import BlockForm, BookForm, ScheduleForm, apply_service_errors
from .booking import at
from .test_board_views import client_for, ready, url  # noqa: F401 - ready is a fixture

LINK = re.compile(r'<a href="#([^"]*)">')


def links_lead_somewhere(html):
    for summary in html.split("data-error-summary")[1:]:
        for target in LINK.findall(summary.split("</div>", 1)[0]):
            assert target and f'id="{target}"' in html, target


def test_the_keys_of_the_service_go_to_the_fields_of_the_form():
    cases = (
        (ScheduleForm(professionals=(), rooms=()), "professional_id", "professional"),
        (ScheduleForm(professionals=(), rooms=()), "room_id", "room"),
        (BookForm(), "duration_minutes", "duration"),
        (BookForm(), "appointment_type_id", "appointment_type"),
        (BlockForm(), "ends_at", "end"),
    )
    for form, key, field in cases:
        form.cleaned_data = {}
        form._errors = {}
        apply_service_errors(form, InvalidInput({key: ["Recusado."]}))
        assert form.errors == {field: ["Recusado."]}, key
    assert SimpleNamespace(ok=True).ok


def test_the_online_booking_refused_stays_on_the_tab_with_what_was_typed(ready):  # noqa: F811
    page = url(ready, "settings-schedule-online", ready.schedule.sysid)
    response = client_for(ready.a.reception).post(
        page, {"enabled": "on", "min_notice_hours": "-3", "horizon_days": "30", "revision": ready.schedule.revision}
    )
    assert response.status_code == 400
    html = response.content.decode()
    assert 'href="#id_min_notice_hours"' in html and 'value="-3"' in html
    links_lead_somewhere(html)


def test_an_arrival_on_another_day_is_told_on_the_day(ready):  # noqa: F811
    response = client_for(ready.a.reception).post(
        url(ready, "book"),
        {
            "schedule": ready.schedule.sysid,
            "day": ready.monday.isoformat(),
            "slot": at(ready, 10).isoformat(),
            "patient": ready.patient.sysid,
            "appointment_type": ready.kind.sysid,
            "arrived": "on",
            "idempotency_key": "arrived-elsewhere",
        },
    )
    assert response.status_code == 400
    html = response.content.decode()
    assert "A chegada só é registrada no dia da consulta." in html
    assert 'href="#id_arrived"' in html
    links_lead_somewhere(html)
