"""The menu of each profile (#460): the entries it uses, by subject, in the order of docs/extension-points.md.

What decides is the access of the person (the schedules, registries, desks and wallets it changes),
never the name of a role. Rendered here as the browser gets it. Order numbers are a contract with the
add-ons, which put their entries between these.
"""

import pytest
from django.test import Client
from django.urls import reverse

from skeleton.system.app_registry import get_app

from .journey import set_up

# Route -> (order, subject, label): the numbers published to the add-ons.
ENTRIES = {
    "med_scheduling:home": (110, "Atendimento", "Agenda"),
    "med_patients:list": (120, "Atendimento", "Pacientes"),
    "med_records:home": (130, "Atendimento", "Prontuário"),
    "med_finance:counter": (310, "Balcão", "Financeiro"),
    "med_finance:home": (410, "Financeiro", "Financeiro"),
    "med_patients:consult": (540, "Gestão", "Pacientes"),
}
MENUS = {
    "admin": ["med_scheduling:home", "med_patients:list", "med_records:home", "med_finance:home"],
    "doctor": ["med_scheduling:home", "med_patients:list", "med_records:home"],
    "reception": ["med_scheduling:home", "med_patients:list", "med_finance:counter"],
    "finance": ["med_finance:home", "med_patients:consult"],
}


@pytest.fixture
def ready(clinic):
    set_up(clinic, clinic.a, pages=True)
    return clinic


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def test_the_manifests_declare_the_published_order_and_subject(skeleton_db):
    declared = {
        entry.url_name: (entry.order, entry.subject, entry.label)
        for app in ("med_scheduling", "med_patients", "med_records", "med_finance")
        for entry in get_app(app).navigation
    }
    assert declared == ENTRIES


@pytest.mark.parametrize("role", list(MENUS))
def test_each_profile_sees_the_menu_it_uses(ready, role):
    response = client_for(getattr(ready.a, role)).get(
        reverse("web:dashboard", kwargs={"organization_id": ready.org_a.pk})
    )
    assert response.status_code == 200
    urls = [entry["url"] for entry in response.context["application_navigation"]]
    assert urls == [reverse(name, args=(ready.org_a.pk,)) for name in MENUS[role]]
    html = response.content.decode()
    rail = html[html.index('id="org-sidebar"') :]
    rail = rail[: rail.index("</nav>")]
    assert [url for url in urls if f'href="{url}"' not in rail] == []
    assert "Medvita Core" not in rail


def test_a_second_entry_opens_the_same_page_and_stays_marked(ready):
    """The routes of the counter and of who only consults change nothing but the place in the menu."""
    for role, name in (("reception", "med_finance:counter"), ("finance", "med_patients:consult")):
        client = client_for(getattr(ready.a, role))
        response = client.get(reverse(name, args=(ready.org_a.pk,)))
        assert response.status_code == 200, name
        assert [entry["url_name"] for entry in response.context["application_navigation"] if entry["current"]] == [name]


def test_hiding_an_entry_refuses_nothing(ready):
    """The finance still reads the day (#213) at the direct address: the menu is only presentation."""
    agenda = client_for(ready.a.finance).get(reverse("med_scheduling:day", args=(ready.org_a.pk,)))
    assert agenda.status_code == 200


def test_another_organization_has_its_own_menu(ready):
    """Who works in A sees nothing of B, and a clinic still without setup shows a member no entry."""
    outside = client_for(ready.a.reception).get(reverse("web:dashboard", kwargs={"organization_id": ready.org_b.pk}))
    assert outside.status_code in (403, 404)
    empty = client_for(ready.b.finance).get(reverse("web:dashboard", kwargs={"organization_id": ready.org_b.pk}))
    assert empty.status_code == 200 and empty.context["application_navigation"] == []
