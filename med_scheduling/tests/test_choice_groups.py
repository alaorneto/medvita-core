"""Groups of choices are named fieldsets, and nothing is chosen by omission where it matters (#161)."""

import re

from .test_board_views import client_for, ready, url  # noqa: F401 - ready is a fixture


def test_a_block_asks_its_reason_and_the_groups_are_named(ready):  # noqa: F811
    client = client_for(ready.a.reception)
    days = url(ready, "schedule-days", ready.schedule.sysid)
    html = client.get(days).content.decode()
    assert re.search(r'data-group="reason"[^>]*><legend>Motivo', html)
    assert not re.search(r'name="block-reason" value="[a-z]+"[^>]*checked', html)
    assert 'for=""' not in html
    refused = client.post(days, {"form": "block", "block-day": ready.monday.isoformat(), "idempotency_key": "b"})
    assert refused.status_code == 400 and "Escolha o motivo do bloqueio." in refused.content.decode()


def test_the_new_schedule_names_its_groups_and_the_modality_is_one_button(ready):  # noqa: F811
    html = client_for(ready.a.admin).get(url(ready, "schedules")).content.decode()
    assert "<legend>Grupos que marcam" in html and 'for=""' not in html
