"""Configurações › Prontuário (#240): archives, the clinic's templates and the lab catalog in the settings area.

The routine keeps the drafts (with the search), the new exams and "Modelos" (#464); each creation and edition has a page
of its own, refused with 400 and the error on its field; every page of the settings draws the
settings menu of the core.
"""

import json
import re
from pathlib import Path

import pytest
from django.test import Client
from django.urls import reverse

from ..service_api import RecordsService
from .helpers import prepare

APP_DIR = Path(__file__).resolve().parents[1]
# The core's sidebar names its navigation "Configuração" inside the settings, "Organização" outside.
SETTINGS_MENU = '<nav id="org-sidebar" aria-label="Configuração"'
ROUTINE_MENU = '<nav id="org-sidebar" aria-label="Organização"'


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def url(ready, name, *args):
    return reverse(f"med_records:{name}", args=(ready.org_a.pk, *args))


def template_of(ready, *, personal, name, key):
    with ready.as_user(ready.a.doctor) as actor:
        return RecordsService().create_template(
            actor=actor,
            name=name,
            kind="document",
            document_kind="med_records.certificate",
            body="Texto do modelo.",
            personal=personal,
            idempotency_key=key,
        )


def in_settings(response):
    assert response.status_code == 200, response.status_code
    html = response.content.decode()
    assert SETTINGS_MENU in html and ROUTINE_MENU not in html
    return html


def test_the_manifest_declares_one_screen_that_opens_the_first_tab(ready):
    manifest = json.loads((APP_DIR / "manifest.json").read_text(encoding="utf-8"))
    (screen,) = manifest["runtime"]["administration"]["screens"]
    assert (screen["id"], screen["label"], screen["url_name"]) == ("settings", "Prontuário", "med_records:settings")
    response = client_for(ready.a.admin).get(url(ready, "settings"))
    assert response.status_code == 302 and response["Location"] == url(ready, "settings_archives")
    assert client_for(ready.a.reception).get(url(ready, "settings")).status_code in (403, 404)


def test_the_old_redirect_routes_are_gone():
    from django.urls import NoReverseMatch

    for name in ("screen_archives", "screen_lab_catalog", "archives", "lab_catalog"):
        with pytest.raises(NoReverseMatch):
            reverse(f"med_records:{name}", args=("00000000-0000-0000-0000-000000000000",))


def test_the_routine_menu_leads_to_no_settings(ready):
    nav = (APP_DIR / "templates" / "med_records" / "_nav.html").read_text(encoding="utf-8")
    assert "settings" not in nav
    doctor = client_for(ready.a.doctor)
    for name in ("drafts", "exams_new", "templates"):
        html = doctor.get(url(ready, name)).content.decode()
        tabs = html.split('<nav class="link-tabs" aria-label="Prontuário">', 1)[1].split("</nav>", 1)[0]
        assert "/settings/" not in tabs, name
        # #313: the three tabs on every page of the routine, the current one marked.
        for tab in ("drafts", "exams_new", "templates"):
            assert f'href="{url(ready, tab)}"' in tabs, (name, tab)
        assert tabs.count('aria-current="page"') == 1 and f'href="{url(ready, name)}" aria-current="page"' in tabs
    # The explicit link of the routine, for who changes something in the settings.
    assert url(ready, "settings_templates") in doctor.get(url(ready, "drafts")).content.decode()
    assert "/settings/" not in client_for(ready.a.reception).get(url(ready, "home")).content.decode()


def test_the_archives_list_and_the_rename_page(ready):
    admin = client_for(ready.a.admin)
    with ready.as_user(ready.a.admin) as actor:
        (archive,) = RecordsService().managed_archives(actor=actor)
    listing = in_settings(admin.get(url(ready, "settings_archives")))
    page = url(ready, "settings_archive", archive.sysid)
    assert "Prontuário da clínica" in listing and page in listing and 'name="name"' not in listing
    form = in_settings(admin.get(page))
    # The core's header menu has a form of its own with an expected_revision: look at the page's form.
    card = form.split('<form method="post" class="card">', 1)[1].split("</form>", 1)[0]
    assert card.count(f'name="expected_revision" value="{archive.revision}"') == 1
    assert 'value="Prontuário da clínica"' in form
    refused = admin.post(page, {"name": "", "expected_revision": archive.revision})
    assert refused.status_code == 400 and 'aria-invalid="true"' in refused.content.decode()
    saved = admin.post(page, {"name": "Prontuário Clínica Vida", "expected_revision": archive.revision})
    assert saved.status_code == 302 and saved["Location"] == url(ready, "settings_archives")
    assert "Prontuário Clínica Vida" in admin.get(saved["Location"]).content.decode()
    stale = admin.post(page, {"name": "Outro nome", "expected_revision": archive.revision})
    assert stale.status_code == 400 and "O registro mudou" in stale.content.decode()
    for user in (ready.a.reception, ready.a.doctor, ready.b.admin):
        client = client_for(user)
        assert client.get(url(ready, "settings_archives")).status_code == 404, user.email
        assert client.get(page).status_code == 404, user.email


def test_the_clinic_templates_list_new_edit_and_deactivate(ready):
    shared = template_of(ready, personal=False, name="Atestado padrão", key="shared")
    mine = template_of(ready, personal=True, name="Meu atestado", key="mine")
    doctor = client_for(ready.a.doctor)
    listing = in_settings(doctor.get(url(ready, "settings_templates")))
    assert "Atestado padrão" in listing and "Meu atestado" not in listing
    assert url(ready, "settings_template_new") in listing and "Novo modelo" in listing
    new = url(ready, "settings_template_new")
    assert in_settings(doctor.get(new)).count('name="idempotency_key"') == 1
    refused = doctor.post(new, {"idempotency_key": "x", "name": "", "document_kind": "med_records.certificate"})
    assert refused.status_code == 400 and 'aria-invalid="true"' in refused.content.decode()
    saved = doctor.post(
        new,
        {"idempotency_key": "new", "name": "Declaração", "document_kind": "med_records.certificate", "body": "Texto."},
    )
    assert saved.status_code == 302 and saved["Location"] == url(ready, "settings_templates")
    with ready.as_user(ready.a.doctor) as actor:
        created = next(item for item in RecordsService().templates(actor=actor) if item.name == "Declaração")
    assert not created.personal
    edit = url(ready, "settings_template", shared.sysid)
    assert 'value="Atestado padrão"' in in_settings(doctor.get(edit))
    assert doctor.post(edit, {"revision": shared.revision, "name": "", "body": "x"}).status_code == 400
    changed = doctor.post(
        edit, {"revision": shared.revision, "name": "Atestado médico", "specialty": "", "body": "Novo."}
    )
    assert (
        changed.status_code == 302
        and "Atestado médico" in doctor.get(url(ready, "settings_templates")).content.decode()
    )
    assert doctor.get(url(ready, "settings_template", mine.sysid)).status_code == 404, "a personal one is not here"
    deactivate = url(ready, "settings_template_deactivate", shared.sysid)
    asked = in_settings(doctor.get(deactivate))
    assert "Desativar o modelo" in asked and "Atestado médico" in asked
    assert f'href="{url(ready, "settings_templates")}" aria-current="page"' in asked, "the tabs of the area stay"
    with ready.as_user(ready.a.doctor) as actor:
        current = next(item for item in RecordsService().templates(actor=actor) if item.sysid == shared.sysid)
    assert doctor.post(deactivate, {"revision": current.revision}).status_code == 302
    assert "Atestado médico" not in doctor.get(url(ready, "settings_templates")).content.decode()
    reception = client_for(ready.a.reception)
    for address in (url(ready, "settings_templates"), new, edit, deactivate):
        assert reception.get(address).status_code == 404, address


def test_my_templates_are_the_personal_ones_with_their_own_new_page(ready):
    template_of(ready, personal=False, name="Atestado padrão", key="shared")
    template_of(ready, personal=True, name="Meu atestado", key="mine")
    doctor = client_for(ready.a.doctor)
    listing = doctor.get(url(ready, "templates"))
    html = listing.content.decode()
    assert listing.status_code == 200 and ROUTINE_MENU in html and SETTINGS_MENU not in html
    assert "Meu atestado" in html and "Atestado padrão" not in html and 'name="idempotency_key"' not in html
    new = url(ready, "template_new")
    assert new in html and doctor.get(new).content.decode().count('name="idempotency_key"') == 1
    refused = doctor.post(
        new, {"idempotency_key": "x", "name": "Sem texto", "document_kind": "med_records.certificate"}
    )
    assert refused.status_code == 400 and 'aria-invalid="true"' in refused.content.decode()
    saved = doctor.post(
        new, {"idempotency_key": "p", "name": "Receita minha", "document_kind": "med_records.certificate", "body": "x"}
    )
    assert saved.status_code == 302 and saved["Location"] == url(ready, "templates")
    with ready.as_user(ready.a.doctor) as actor:
        created = next(item for item in RecordsService().templates(actor=actor) if item.name == "Receita minha")
    assert created.personal
    assert client_for(ready.a.reception).get(new).status_code == 404


def test_every_page_of_the_settings_draws_the_settings_menu(ready):
    shared = template_of(ready, personal=False, name="Atestado padrão", key="shared")
    doctor, admin = client_for(ready.a.doctor), client_for(ready.a.admin)
    with ready.as_user(ready.a.admin) as actor:
        (archive,) = RecordsService().managed_archives(actor=actor)
    pages = [
        (admin, url(ready, "settings_archives")),
        (admin, url(ready, "settings_archive", archive.sysid)),
        (admin, url(ready, "settings_lab_ranges")),
        (doctor, url(ready, "settings_templates")),
        (doctor, url(ready, "settings_template_new")),
        (doctor, url(ready, "settings_template", shared.sysid)),
        (doctor, url(ready, "settings_template_deactivate", shared.sysid)),
    ]
    for name in ("ranges", "markers", "panels"):
        pages.append((doctor, url(ready, f"settings_lab_{name}")))
        pages.append((doctor, url(ready, f"settings_lab_{name[:-1]}_new")))
    for client, address in pages:
        html = in_settings(client.get(address))
        if "/deactivate/" not in address:  # The core's confirmation: the settings menu, no tabs.
            # The place in the section "Medvita" (#460, #475), whose area has the name of the screen; the doctor
            # configures only the templates and the catalog, and sees the app alone.
            place = r"Medvita\b(?! · Prontuário)" if client is admin else "Configuração · Prontuário"
            assert re.search(rf'class="page-eyebrow">\s*{place}', html), address
            assert 'class="link-tabs" aria-label="Configuração do prontuário"' in html, address
