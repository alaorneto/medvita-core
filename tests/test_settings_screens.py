"""The configuration pages of the four apps in the organization's settings area (#182).

Each app declares in ``runtime.administration`` a ``custom`` screen whose route only leads to a page
that already exists: the core shows it in Configurações → Apps to whom holds ``apps.manage`` and guards
the route with that capability; the page keeps its own authorization and the app's activation.
"""

import pytest
from django.test import Client
from django.urls import reverse

from skeleton.system.administration import tenant_screen_url
from skeleton.system.app_registry import get_app

from .journey import set_up

# (app, screen, label, the page the entry leads to), in the order the core lists them: the apps by
# label (``all_apps``), then each app's screens by ``order``.
SCREENS = (
    ("med_finance", "desks", "Caixa e livro contábil", "med_finance:desks"),
    ("med_finance", "prices", "Tabela de preços", "med_finance:prices"),
    ("med_finance", "payables", "Contas a pagar", "med_finance:bills"),
    ("med_patients", "clinic_setup", "Configuração da clínica", "med_patients:clinic_setup"),
    ("med_records", "archives", "Arquivos clínicos", "med_records:archives"),
    ("med_records", "labs", "Catálogo de exames", "med_records:lab_catalog"),
    ("med_scheduling", "practice", "Consultório", "med_scheduling:settings"),
)


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def entry_url(app, screen_id, organization_id):
    manifest = get_app(app)
    screen = next(item for item in manifest.administration.screens if item.id == screen_id)
    return tenant_screen_url(manifest, screen, organization_id)


def apps_group(response):
    assert response.status_code == 200
    return next((group for group in response.context["groups"] if group["id"] == "apps"), None)


def hub(user, organization_id):
    return client_for(user).get(reverse("web:organization-admin", kwargs={"organization_id": organization_id}))


def test_each_app_declares_its_screens_as_custom_organization_screens(skeleton_db):
    for app in ("med_patients", "med_scheduling", "med_records", "med_finance"):
        declared = [
            (screen.id, screen.label, screen.scope, screen.kind, screen.organization_admin_only)
            for screen in get_app(app).administration.screens
        ]
        expected = [
            (screen, label, "organization", "custom", True) for owner, screen, label, _ in SCREENS if owner == app
        ]
        assert declared == expected, app


def test_the_administrator_sees_the_cards_and_reaches_each_page(clinic):
    set_up(clinic, clinic.a)
    page_of_hub = hub(clinic.a.admin, clinic.org_a.pk)
    group = apps_group(page_of_hub)
    assert group is not None
    expected = [
        (label, get_app(app).label, entry_url(app, screen, clinic.org_a.pk)) for app, screen, label, _ in SCREENS
    ]
    assert [(item["label"], item["description"], item["url"]) for item in group["items"]] == expected
    html = page_of_hub.content.decode()
    admin = client_for(clinic.a.admin)
    for app, screen, _label, page in SCREENS:
        url = entry_url(app, screen, clinic.org_a.pk)
        assert url.startswith(f"/o/{clinic.org_a.pk}/apps/{app}/screens/")
        assert f'<a class="link-card" href="{url}">' in html, screen
        response = admin.get(url)
        assert response.status_code == 302 and response["Location"] == reverse(page, args=(clinic.org_a.pk,)), page
        assert admin.get(response["Location"]).status_code == 200, page


def test_the_core_apps_panel_leads_to_the_same_pages(clinic):
    admin = client_for(clinic.a.admin)
    for app, screen, _label, _page in SCREENS:
        panel = reverse(
            "application-admin-screen",
            kwargs={"organization_id": clinic.org_a.pk, "app_label": app, "screen_id": screen},
        )
        response = admin.get(panel)
        assert response.status_code == 302 and response["Location"] == entry_url(app, screen, clinic.org_a.pk)


def test_a_disabled_app_leaves_the_settings_area_and_its_page_stays_closed(clinic):
    set_up(clinic, clinic.a)
    prices = entry_url("med_finance", "prices", clinic.org_a.pk)
    with clinic.app_disabled("med_finance"):
        group = apps_group(hub(clinic.a.admin, clinic.org_a.pk))
        labels = [item["label"] for item in group["items"]]
        assert labels == ["Configuração da clínica", "Arquivos clínicos", "Catálogo de exames", "Consultório"]
        # The entry only redirects: the page of a disabled app is still refused by the activation gate.
        response = client_for(clinic.a.admin).get(prices, follow=True)
        assert response.redirect_chain[0][0] == reverse("med_finance:prices", args=(clinic.org_a.pk,))
        assert response.status_code == 403
    labels = [item["label"] for item in apps_group(hub(clinic.a.admin, clinic.org_a.pk))["items"]]
    assert labels[:2] == ["Caixa e livro contábil", "Tabela de preços"]


@pytest.mark.parametrize("role", ["reception", "doctor", "finance"])
def test_a_member_without_apps_manage_sees_no_card_and_cannot_open_the_entries(clinic, role):
    set_up(clinic, clinic.a)
    user = getattr(clinic.a, role)
    assert apps_group(hub(user, clinic.org_a.pk)) is None
    client = client_for(user)
    for app, screen, _label, _page in SCREENS:
        assert client.get(entry_url(app, screen, clinic.org_a.pk)).status_code == 403, (role, app, screen)


def test_declaring_the_screens_keeps_the_pages_open_to_their_own_readers(clinic):
    """The consultório and the price list stay where their groups already work, without ``apps.manage``."""
    set_up(clinic, clinic.a)
    practice = reverse("med_scheduling:settings", args=(clinic.org_a.pk,))
    assert client_for(clinic.a.reception).get(practice).status_code == 200
    prices = reverse("med_finance:prices", args=(clinic.org_a.pk,))
    assert client_for(clinic.a.finance).get(prices).status_code == 200


def test_the_administrator_of_another_organization_reaches_nothing_here(clinic):
    set_up(clinic, clinic.a)
    other = client_for(clinic.b.admin)
    for app, screen, _label, _page in SCREENS:
        assert other.get(entry_url(app, screen, clinic.org_a.pk)).status_code == 404, (app, screen)
