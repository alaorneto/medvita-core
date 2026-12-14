"""The order of the suite's apps in the core's left rail and on the home (#312).

The core lists the entries in the order of ``members`` in ``suite.json``: the day's work first. Since
core 0.26 the rail groups them by the ``subject`` of each navigation entry, never by suite (#344,
alaorneto/skeleton#1276): Atendimento for the first three, Gestão for the finance app, which joins
the group before it while it is the only app of its subject. Rendered here as the browser gets it.
"""

import re

from django.test import Client
from django.urls import reverse

MENU_ORDER = ("med_scheduling", "med_patients", "med_records", "med_finance")


def _app_order(html: str) -> list[str]:
    """The suite apps in the order their links appear, each once."""
    found = []
    for label in re.findall(r'href="[^"]*/apps/(med_[a-z]+)/', html):
        if label not in found:
            found.append(label)
    return found


def test_the_rail_and_the_home_list_the_apps_in_the_suite_order(clinic):
    client = Client()
    client.force_login(clinic.a.admin)
    response = client.get(reverse("web:dashboard", kwargs={"organization_id": clinic.org_a.pk}))
    assert response.status_code == 200, response.status_code
    html = response.content.decode()

    rail = html[html.index('id="org-sidebar"') :]
    rail = rail[: rail.index("</nav>")]
    assert ">Atendimento<" in rail
    assert "Medvita Core" not in rail
    # Core 0.26.0 orders the entries by app label before grouping: fixed in alaorneto/skeleton#1316.
    assert _app_order(rail) == list(MENU_ORDER)

    home = html[html.index("</nav>") :]
    assert _app_order(home) == list(MENU_ORDER)
