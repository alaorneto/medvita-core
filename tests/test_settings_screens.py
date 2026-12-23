"""The configuration of the four apps in the organization's settings area (#182, #237).

Each app declares in ``runtime.administration`` one ``custom`` screen whose route is the hub of its
configuration (``<app>:settings``, under ``<app>/settings/``), plus the clinic setup assistant of the
patients app: the core shows them in Configurações, in the section "Medvita" that the patients app declares (#460),
one entry of the menu for each area, to whom holds ``apps.manage``, and guards the hub with that capability. The tabs below the hub keep their own authorization, so who configures
without ``apps.manage`` (the reception the agenda, the finance the prices) reaches them by the
explicit link of the routine.
"""

import pytest
from django.test import Client
from django.urls import reverse

from skeleton.system.administration import tenant_screen_url
from skeleton.system.app_registry import get_app
from skeleton.testing.applications import activate_app, open_app

from .journey import set_up

# (app, screen, label, the page the entry is), by area of the section "Medvita" and then by ``order`` (#460).
# Since core v0.19.0 (#247), the core libraries (skeleton_calendar and skeleton_ledger) also appear in
# Configurações → Apps while a suite app depends on them.
SCREENS = (
    ("med_patients", "clinic_setup", "Configuração da clínica", "med_patients:clinic_setup"),
    ("med_patients", "settings", "Pacientes", "med_patients:settings"),
    ("med_scheduling", "settings", "Agenda", "med_scheduling:settings"),
    ("med_records", "settings", "Prontuário", "med_records:settings"),
    ("med_finance", "settings", "Caixas e preços", "med_finance:settings"),
)
# The areas of the section with a screen of the core apps, and the app screen each opens on. The others
# (Mensagens e portal, Nutrição, Equipamentos e estoque) show once an add-on puts a screen there.
AREAS = (
    ("Dados da clínica", "med_patients:clinic_setup"),
    ("Agenda", "med_scheduling:settings"),
    ("Prontuário", "med_records:settings"),
    ("Financeiro e notas", "med_finance:settings"),
)
LIBRARY_SCREENS = (
    ("skeleton_calendar", "settings", "Calendário"),
    ("skeleton_ledger", "settings", "Livro contábil"),
    ("skeleton_ledger", "accounts", "Plano de contas"),
)
LIBRARY_CARDS = [("Calendário", "skeleton_calendar"), ("Livro contábil", "skeleton_ledger")]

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


def rail_of(response, label):
    """The areas under this heading of the settings menu, ``(label, url)`` in order; None without the heading."""
    assert response.status_code == 200
    for heading in response.context["settings_rail"]:
        if str(heading["label"]) == label:
            return [(str(entry["label"]), entry["url"]) for entry in heading["entries"]]
    return None


def library_screens(response):
    """The individual library screens behind the overview cards."""
    return next(
        (group["items"] for group in response.context["groups"] if group.get("list") and str(group["label"]) == "Apps"),
        [],
    )


def library_cards(response):
    """The settings of the core libraries, which the overview shows as cards and the menu does not."""
    return [
        (str(card["label"]), card["url"].split("/apps/")[1].split("/")[0]) for card in response.context["app_cards"]
    ]


def hub(user, organization_id):
    return client_for(user).get(reverse("web:organization-admin", kwargs={"organization_id": organization_id}))


def test_each_app_declares_one_configuration_screen(skeleton_db):
    for app in ("med_patients", "med_scheduling", "med_records", "med_finance"):
        declared = [
            (screen.id, screen.label, screen.scope, screen.kind, screen.organization_admin_only, screen.url_name)
            for screen in sorted(get_app(app).administration.screens, key=lambda item: item.order)
        ]
        expected = [
            (screen, label, "organization", "custom", True, page)
            for owner, screen, label, page in SCREENS
            if owner == app
        ]
        assert declared == expected, app


def test_the_administrator_sees_the_menu_and_each_opens_in_the_settings_area(clinic):
    set_up(clinic, clinic.a)
    page_of_hub = hub(clinic.a.admin, clinic.org_a.pk)
    # The clinic comes first, and the heading is the product's name, whatever the package (#475).
    assert rail_of(page_of_hub, "Medvita") == [(label, reverse(page, args=(clinic.org_a.pk,))) for label, page in AREAS]
    # The clinic has an icon of its own, not the one of the patients.
    area = next(group for group in page_of_hub.context["settings_navigation"] if group["label"] == "Dados da clínica")
    assert area["icon_svg"] and area["icon_svg"] not in [tab["icon_svg"] for tab in area["items"]]
    assert [item.get("icon_svg") for group in page_of_hub.context["settings_rail"] for item in group["entries"]].count(
        area["icon_svg"]
    ) == 1
    tab = client_for(clinic.a.admin).get(reverse("med_patients:settings-registry", args=(clinic.org_a.pk,)))
    link = tab.content.decode().partition(f'<a href="{area["url"]}">')[2].partition("</a>")[0]
    assert str(area["icon_svg"]) in link
    libraries = library_screens(page_of_hub)
    expected = [
        (label, get_app(app).label, entry_url(app, screen, clinic.org_a.pk)) for app, screen, label in LIBRARY_SCREENS
    ]
    assert [(item["label"], item["description"], item["url"]) for item in libraries] == expected
    assert library_cards(page_of_hub) == LIBRARY_CARDS
    html = page_of_hub.content.decode()
    for label, page in AREAS:
        assert f'href="{reverse(page, args=(clinic.org_a.pk,))}"' in html, label
    admin = client_for(clinic.a.admin)
    for app, screen, _label, page in SCREENS:
        url = entry_url(app, screen, clinic.org_a.pk)
        # The entry is the app's own page: nothing in between that leaves the settings area.
        assert url == reverse(page, args=(clinic.org_a.pk,)), page
        response = admin.get(url, follow=True)
        assert response.status_code == 200, page
        if page in FIRST_TABS:
            assert response.redirect_chain[0][0] == reverse(FIRST_TABS[page], args=(clinic.org_a.pk,)), (
                page,
                response.redirect_chain,
            )
        assert '<nav id="org-sidebar" aria-label="Configuração"' in response.content.decode(), page


def test_an_add_on_joins_the_clinic_tabs_only_for_an_authorized_administrator(clinic):
    set_up(clinic, clinic.a)
    open_app("med_example")
    activate_app("med_example", clinic.org_a.pk)
    org = clinic.org_a.pk
    page = hub(clinic.a.admin, org)
    assert rail_of(page, "Medvita")[0] == ("Dados da clínica", reverse("med_patients:clinic_setup", args=(org,)))
    area = next(group for group in page.context["settings_navigation"] if group["label"] == "Dados da clínica")
    url = reverse("med_example:settings", args=(org,))
    assert [item["url"] for item in area["items"]] == [
        reverse("med_patients:clinic_setup", args=(org,)),
        reverse("med_patients:settings", args=(org,)),
        url,
    ]
    admin = client_for(clinic.a.admin)
    assert admin.get(url).status_code == 200
    assert f'href="{url}"' in admin.get(reverse("med_patients:settings-registry", args=(org,))).content.decode()
    assert client_for(clinic.a.reception).get(url).status_code == 403
    assert client_for(clinic.b.admin).get(url).status_code in (403, 404)


def test_a_disabled_app_leaves_the_settings_area_and_its_pages_stay_closed(clinic):
    set_up(clinic, clinic.a)
    prices = reverse("med_finance:settings_prices", args=(clinic.org_a.pk,))
    with clinic.app_disabled("med_finance"):
        # The four apps go off together (skeleton#1150), and the libraries with the apps that use them.
        page_of_hub = hub(clinic.a.admin, clinic.org_a.pk)
        assert rail_of(page_of_hub, "Medvita") is None
        assert library_screens(page_of_hub) == library_cards(page_of_hub) == []
        assert client_for(clinic.a.finance).get(prices).status_code == 403
    areas = rail_of(hub(clinic.a.admin, clinic.org_a.pk), "Medvita")
    assert [label for label, _url in areas] == [label for label, _page in AREAS]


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
