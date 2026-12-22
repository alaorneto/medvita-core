"""The configuration of the four apps in the organization's settings area (#182, #237).

Each app declares in ``runtime.administration`` one ``custom`` screen whose route is the hub of its
configuration (``<app>:settings``, under ``<app>/settings/``), plus the clinic setup assistant of the
patients app: the core shows them in Configurações, in the group of the suite, to whom holds ``apps.manage`` and guards
the hub with that capability. The tabs below the hub keep their own authorization, so who configures
without ``apps.manage`` (the reception the agenda, the finance the prices) reaches them by the
explicit link of the routine.
"""

import pytest
from django.test import Client
from django.urls import reverse

from skeleton.system.administration import tenant_screen_url
from skeleton.system.app_registry import get_app

from .journey import set_up

# (app, screen, label, the page the entry is), in the order the core lists them: the apps in the order of
# the suite's members (suite.json: the schedule first, #312), then each app's screens by ``order``, so the clinic
# setup assistant of the patients app comes after Agenda médica. Since core v0.19.0 (#247), the core libraries
# (skeleton_calendar and skeleton_ledger) also appear in Configurações → Apps while a suite app depends on them.
SCREENS = (
    ("med_scheduling", "settings", "Agenda médica", "med_scheduling:settings"),
    ("med_patients", "clinic_setup", "Configuração da clínica", "med_patients:clinic_setup"),
    ("med_patients", "settings", "Pacientes", "med_patients:settings"),
    ("med_records", "settings", "Prontuário", "med_records:settings"),
    ("med_finance", "settings", "Financeiro", "med_finance:settings"),
)
LIBRARY_SCREENS = (
    ("skeleton_calendar", "settings", "Calendário"),
    ("skeleton_ledger", "settings", "Livro contábil"),
    ("skeleton_ledger", "accounts", "Plano de contas"),
)

# Where the hub of each app leads the administrator: its first tab.
FIRST_TABS = {
    "med_finance:settings": "med_finance:settings_desks",
    "med_patients:settings": "med_patients:settings-registry",
    "med_records:settings": "med_records:settings_archives",
    "med_scheduling:settings": "med_scheduling:settings-practice",
}


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def entry_url(app, screen_id, organization_id):
    manifest = get_app(app)
    screen = next(item for item in manifest.administration.screens if item.id == screen_id)
    return tenant_screen_url(manifest, screen, organization_id)


# The apps of an installed suite have their own group, named after the suite (skeleton#1141), which the
# tests see since core v0.22.0 (skeleton#1192); the "Apps" group keeps the rest, here the core libraries.
SUITE_GROUP = "suite-io-medvita-core"


def apps_group(response, group_id="apps"):
    assert response.status_code == 200
    return next((group for group in response.context["groups"] if group["id"] == group_id), None)


def hub(user, organization_id):
    return client_for(user).get(reverse("web:organization-admin", kwargs={"organization_id": organization_id}))


def test_each_app_declares_one_configuration_screen(skeleton_db):
    for app in ("med_patients", "med_scheduling", "med_records", "med_finance"):
        declared = [
            (screen.id, screen.label, screen.scope, screen.kind, screen.organization_admin_only, screen.url_name)
            for screen in get_app(app).administration.screens
        ]
        expected = [
            (screen, label, "organization", "custom", True, page)
            for owner, screen, label, page in SCREENS
            if owner == app
        ]
        assert declared == expected, app


def test_the_administrator_sees_the_cards_and_each_opens_in_the_settings_area(clinic):
    set_up(clinic, clinic.a)
    page_of_hub = hub(clinic.a.admin, clinic.org_a.pk)
    suite, libraries = apps_group(page_of_hub, SUITE_GROUP), apps_group(page_of_hub)
    assert suite is not None and libraries is not None
    assert suite["label"] == "Medvita Core"
    expected = [
        (label, get_app(app).label, entry_url(app, screen, clinic.org_a.pk)) for app, screen, label, _ in SCREENS
    ]
    assert [(item["label"], item["description"], item["url"]) for item in suite["items"]] == expected
    expected = [
        (label, get_app(app).label, entry_url(app, screen, clinic.org_a.pk)) for app, screen, label in LIBRARY_SCREENS
    ]
    assert [(item["label"], item["description"], item["url"]) for item in libraries["items"]] == expected
    html = page_of_hub.content.decode()
    admin = client_for(clinic.a.admin)
    for app, screen, _label, page in SCREENS:
        url = entry_url(app, screen, clinic.org_a.pk)
        # The entry is the app's own page: nothing in between that leaves the settings area.
        assert url == reverse(page, args=(clinic.org_a.pk,)), page
        assert f'<a class="link-card" href="{url}">' in html, screen
        response = admin.get(url, follow=True)
        assert response.status_code == 200, page
        if page in FIRST_TABS:
            assert response.redirect_chain[0][0] == reverse(FIRST_TABS[page], args=(clinic.org_a.pk,)), (
                page,
                response.redirect_chain,
            )
        assert '<nav id="org-sidebar" aria-label="Configuração"' in response.content.decode(), page


def test_a_disabled_app_leaves_the_settings_area_and_its_pages_stay_closed(clinic):
    set_up(clinic, clinic.a)
    prices = reverse("med_finance:settings_prices", args=(clinic.org_a.pk,))
    with clinic.app_disabled("med_finance"):
        # The four apps go off together (skeleton#1150), and the libraries with the apps that use them.
        page_of_hub = hub(clinic.a.admin, clinic.org_a.pk)
        assert apps_group(page_of_hub, SUITE_GROUP) is None and apps_group(page_of_hub) is None
        assert client_for(clinic.a.finance).get(prices).status_code == 403
    labels = [item["label"] for item in apps_group(hub(clinic.a.admin, clinic.org_a.pk), SUITE_GROUP)["items"]]
    assert labels == [label for _app, _screen, label, _page in SCREENS]


@pytest.mark.parametrize("role", ["reception", "doctor", "finance"])
def test_a_member_without_apps_manage_sees_no_card_and_cannot_open_the_hubs(clinic, role):
    set_up(clinic, clinic.a)
    user = getattr(clinic.a, role)
    client = client_for(user)
    # With nothing to configure, the core opens the person's own membership instead of an empty hub.
    response = client.get(reverse("web:organization-admin", args=(clinic.org_a.pk,)), follow=True)
    assert response.redirect_chain == [(reverse("web:membership", args=(clinic.org_a.pk,)), 302)]
    content = response.content.decode()
    for app, screen, _label, _page in SCREENS:
        assert entry_url(app, screen, clinic.org_a.pk) not in content, (role, app, screen)
        assert client.get(entry_url(app, screen, clinic.org_a.pk)).status_code == 403, (role, app, screen)


def test_the_tabs_stay_open_to_who_configures_without_apps_manage(clinic):
    """The consultório and the price list stay where their groups already work, in the settings area."""
    set_up(clinic, clinic.a)
    for user, page in (
        (clinic.a.reception, "med_scheduling:settings-practice"),
        (clinic.a.reception, "med_scheduling:settings-types"),
        (clinic.a.finance, "med_finance:settings_prices"),
    ):
        response = client_for(user).get(reverse(page, args=(clinic.org_a.pk,)))
        assert response.status_code == 200, page
        assert '<nav id="org-sidebar" aria-label="Configuração"' in response.content.decode(), page


def test_the_administrator_of_another_organization_reaches_nothing_here(clinic):
    set_up(clinic, clinic.a)
    other = client_for(clinic.b.admin)
    for app, screen, _label, _page in SCREENS:
        assert other.get(entry_url(app, screen, clinic.org_a.pk)).status_code in (403, 404), (app, screen)
