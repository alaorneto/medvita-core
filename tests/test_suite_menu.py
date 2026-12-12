"""The order of the suite's apps in the core's left rail and on the home (#312).

The core groups the entries of a suite under its name and lists them in the order of ``members`` in
``suite.json``: the day's work first. Rendered here as the browser gets it, from the home page.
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
    assert "Medvita Core" in rail
    assert _app_order(rail) == list(MENU_ORDER)

    home = html[html.index("</nav>") :]
    assert _app_order(home) == list(MENU_ORDER)
