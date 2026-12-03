"""One primary action per screen, a verb on each, and a confirmation before ending or removing (#160)."""

import re
from datetime import date

from ..service_api import SchedulingService
from .helpers import new_patient
from .test_board_views import client_for, ready, url  # noqa: F401 - ready is a fixture

PRIMARY = re.compile(r'class="btn btn-primary\b')


def test_each_sub_tab_and_the_settings_have_one_primary_action(ready):  # noqa: F811
    client = client_for(ready.a.admin)
    for name in (
        "schedule-block",
        "settings-schedule",
        "settings-schedule-periods",
        "settings-schedule-slot",
        "settings-schedule-types",
        "settings-schedule-online",
    ):
        html = client.get(url(ready, name, ready.schedule.sysid)).content.decode()
        assert len(PRIMARY.findall(html)) == 1, name
    for name in (
        "settings-practice",
        "settings-professionals",
        "settings-professional-new",
        "settings-rooms",
        "settings-room-new",
        "settings-types",
        "settings-type-new",
        "settings-schedules",
        "settings-schedule-new",
    ):
        assert len(PRIMARY.findall(client.get(url(ready, name)).content.decode())) == 1, name


def test_taking_an_entry_off_the_waitlist_asks_first(ready):  # noqa: F811
    patient = new_patient(ready, full_name="Paula Espera")
    with ready.as_user(ready.a.admin) as actor:
        entry = SchedulingService().add_to_waitlist(
            actor=actor, patient_id=patient.sysid, earliest_date=date.today(), idempotency_key="w"
        )
    client = client_for(ready.a.admin)
    page = client.get(url(ready, "waitlist")).content.decode()
    cancel = url(ready, "waitlist-cancel", entry.sysid)
    assert f'<a class="btn btn-danger-outline btn-sm" href="{cancel}">' in page
    asked = client.get(cancel).content.decode()
    assert "Tirar da lista de espera" in asked and "Paula Espera" in asked
    with ready.as_user(ready.a.admin) as actor:
        assert [item.sysid for item in SchedulingService().waitlist(actor=actor).items] == [entry.sysid]
    done = client.post(cancel, {"revision": entry.revision})
    assert done.status_code == 302
    with ready.as_user(ready.a.admin) as actor:
        assert SchedulingService().waitlist(actor=actor).items == ()
