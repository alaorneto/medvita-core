"""Configurações › Pacientes and the pages that add to the patient, each with its one form (#241).

The configuration (the registry, the import) lives under ``settings/`` with the settings menu; the
routine only leads there by the "…" menu of the list (#461). Guardians, coverages and consents are lists whose
"Incluir …" opens its own page: valid, back to the list; refused, the same page with 400.
"""

import re

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings

from ..extension import isolated_registries
from ..service_api import PatientService
from .helpers import new_patient, setup_registry
from .test_views import assert_safe, client_for, url

# The core's sidebar names its navigation "Configuração" inside the settings area (org-sidebar.html).
SETTINGS_MENU = '<nav id="org-sidebar" aria-label="Configuração"'
ROUTINE_MENU = '<nav id="org-sidebar" aria-label="Organização"'


@pytest.fixture
def ready(clinic):
    setup_registry(clinic)
    with isolated_registries():
        yield clinic


@pytest.fixture
def files(tmp_path):
    from django.conf import settings

    storage = {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
        "OPTIONS": {"location": str(tmp_path / "files"), "base_url": None},
    }
    with override_settings(STORAGES={**settings.STORAGES, "skeleton_files": storage}):
        yield


def settings_page(response, tab):
    """A page of Configurações › Pacientes: the settings menu, the header and the tab marked."""
    html = assert_safe(response)
    assert SETTINGS_MENU in html and ROUTINE_MENU not in html
    # The place in the section "Medvita" (#460, #475) for who administers; the app alone for who only configures it.
    assert "Medvita · Dados da clínica" in html or "Configuração · Pacientes" in html
    assert re.search(rf'<a href="[^"]*/settings/{tab}/"[^>]* aria-current="page">', html), tab
    return html


def csv_upload(content=b"Nome;CPF\nAna Import;\n"):
    return SimpleUploadedFile("lista.csv", content, content_type="text/csv")


# ------------------------------------------------------------------------------- the settings


def test_the_entry_leads_to_the_first_tab_the_person_opens(ready):
    response = client_for(ready.a.admin).get(url(ready, "settings"))
    assert response.status_code == 302 and response["Location"] == url(ready, "settings-registry")


def test_the_registry_tab_says_who_registers_and_who_consults(ready):
    admin = client_for(ready.a.admin)
    html = settings_page(admin.get(url(ready, "settings-registry")), "registry")
    assert "Pacientes da clínica" in html
    writers = re.search(r"<dt>Cadastram e alteram</dt><dd>([^<]*)</dd>", html).group(1)
    readers = re.search(r"<dt>Só consultam</dt><dd>([^<]*)</dd>", html).group(1)
    assert "Recepção" in writers and "Recepção" not in readers and readers != "—"
    assert "/access/record-grants/" in html  # The way to the core's grants, where the groups change.
    assert 'name="writer_groups"' not in html  # The registry exists: nothing to create.
    # Only who manages the access opens it, as the setup.
    assert client_for(ready.a.reception).get(url(ready, "settings-registry")).status_code == 404
    assert client_for(ready.a.finance).get(url(ready, "settings-registry")).status_code == 404


def test_without_a_registry_the_tab_creates_it_with_one_form(clinic):
    admin = client_for(clinic.a.admin)
    page = url(clinic, "settings-registry")
    html = settings_page(admin.get(page), "registry")
    assert 'name="writer_groups"' in html and 'name="name"' in html
    refused = admin.post(page, {"name": ""})
    assert refused.status_code == 400
    refused_html = settings_page(refused, "registry")
    assert 'href="#id_name"' in refused_html
    with clinic.as_user(clinic.a.admin) as actor:
        assert PatientService().registries(actor=actor) == ()
    done = admin.post(page, {"name": "Cadastro da clínica", "writer_groups": [str(clinic.a.groups["reception"])]})
    assert done.status_code == 302 and done["Location"] == page
    shown = settings_page(admin.get(page), "registry")
    assert "Cadastro da clínica" in shown and 'name="writer_groups"' not in shown
    assert client_for(clinic.a.reception).post(page, {"name": "X"}).status_code == 404


def test_the_import_lives_in_the_settings_with_its_own_page(ready, files):
    reception = client_for(ready.a.reception)
    listing = settings_page(reception.get(url(ready, "settings-imports")), "imports")
    new = url(ready, "settings-import-new")
    assert f'href="{new}"' in listing and "Nova importação" in listing and 'type="file"' not in listing
    form = settings_page(reception.get(new), "imports")
    assert 'type="file"' in form and f'href="{url(ready, "settings-imports")}"' in form  # "Cancelar"
    refused = reception.post(new, {"file": csv_upload(b"Nome\n")})
    assert refused.status_code == 400 and 'href="#id_file"' in settings_page(refused, "imports")
    sent = reception.post(new, {"file": csv_upload()})
    assert sent.status_code == 302
    batch = settings_page(reception.get(sent["Location"]), "imports")
    assert "Colunas do arquivo" in batch
    # Who only reads the registry sees the imports, never the way to send one.
    finance = client_for(ready.a.finance)
    assert f'href="{new}"' not in assert_safe(finance.get(url(ready, "settings-imports")))
    assert finance.get(new).status_code == 404
    assert finance.post(new, {"file": csv_upload()}).status_code == 404


def test_the_routes_of_the_settings_are_named_settings():
    from .. import urls

    found = [pattern.name for pattern in urls.urlpatterns if str(pattern.pattern).startswith("settings/")]
    assert found and all(name.startswith("settings") for name in found)
    assert not any("import" in str(pattern.pattern) for pattern in urls.urlpatterns if pattern.name not in found)


def test_the_manifest_declares_the_settings_screen():
    import json
    from pathlib import Path

    manifest = json.loads((Path(__file__).resolve().parents[1] / "manifest.json").read_text(encoding="utf-8"))
    screens = {screen["id"]: screen for screen in manifest["runtime"]["administration"]["screens"]}
    settings = screens["settings"]
    assert (settings["label"], settings["url_name"], settings["kind"], settings["scope"]) == (
        "Pacientes",
        "med_patients:settings",
        "custom",
        "organization",
    )
    assert settings["organization_admin_only"] and settings["section_id"] == "settings"
    # The setup assistant opens the area "Dados da clínica", the first of the section "Medvita" (#475).
    administration = manifest["runtime"]["administration"]
    assert screens["clinic_setup"]["order"] < settings["order"]
    assert [section["label"] for section in administration["settings_sections"]] == ["Medvita"]
    first = min(administration["settings_areas"], key=lambda area: area["order"])
    assert first["id"] == "clinic_data" and first["icon_svg"] == "icons/clinic.svg"


# --------------------------------------------------------------- the rows of the patient


ADDS = {
    # tab: (add route, valid data, refused data, the field told, the success message)
    "guardians": (
        "guardian-new",
        {"name": "Maria Mãe", "relationship": "mother"},
        {"relationship": "mother"},
        "id_name",
        "Responsável incluído.",
    ),
    "coverages": (
        "coverage-new",
        {"insurer_name": "Plano Bom", "card_number": "999"},
        {"insurer_name": "Plano Bom"},
        "id_card_number",
        "Convênio incluído.",
    ),
    "consents": (
        "consent-new",
        {"purpose": "med_patients.contact", "collected_via": "paper"},
        {"purpose": "med_patients.contact"},
        "id_collected_via_0",
        "Consentimento registrado.",
    ),
}


@pytest.mark.parametrize("tab", ADDS)
def test_each_row_is_added_in_its_own_page(ready, tab):
    route, valid, refused_data, field, done = ADDS[tab]
    patient = new_patient(ready)
    reception = client_for(ready.a.reception)
    listing = url(ready, tab, patient.sysid)
    page = url(ready, route, patient.sysid)
    html = assert_safe(reception.get(listing))
    assert f'class="btn btn-primary" href="{page}"' in html  # In the header of the tab.
    assert 'method="post"' not in html.split('class="segmented patient-subtabs"', 1)[1].split("<table", 1)[0]
    form = assert_safe(reception.get(page))
    assert (
        (form.count('<form method="post"') - form.count('class="palette-form"')) == 1
        and f'href="{listing}"' in form
        and ">Cancelar</a>" in form
    )
    refused = reception.post(page, {**refused_data, "idempotency_key": f"refused-{tab}"})
    assert refused.status_code == 400 and f'href="#{field}"' in refused.content.decode()
    saved = reception.post(page, {**valid, "idempotency_key": f"valid-{tab}"}, follow=True)
    assert saved.redirect_chain[-1] == (listing, 302) and done in saved.content.decode()
    # The list takes no form any more.
    assert reception.post(listing, valid).status_code == 405


@pytest.mark.parametrize("tab", ADDS)
def test_who_only_reads_the_patient_neither_sees_nor_opens_the_adds(ready, tab):
    route, valid, _refused, _field, _done = ADDS[tab]
    patient = new_patient(ready)
    finance = client_for(ready.a.finance)
    page = url(ready, route, patient.sysid)
    assert page not in assert_safe(finance.get(url(ready, tab, patient.sysid)))
    assert finance.get(page).status_code == 404
    assert finance.post(page, valid).status_code == 404
    outsider = client_for(ready.b.admin)
    assert outsider.get(url(ready, route, patient.sysid, organization=ready.org_b)).status_code == 404


def test_the_term_is_attached_in_its_own_page(ready, files):
    patient = new_patient(ready)
    with ready.as_user(ready.a.reception) as actor:
        consent = PatientService().grant_consent(
            actor=actor,
            patient_id=patient.sysid,
            purpose="med_patients.contact",
            collected_via="paper",
            idempotency_key="term-page",
        )
    reception = client_for(ready.a.reception)
    listing = url(ready, "consents", patient.sysid)
    page = url(ready, "consent-term", patient.sysid, consent.sysid)
    html = assert_safe(reception.get(listing))
    assert f'href="{page}"' in html and 'type="file"' not in html
    form = assert_safe(reception.get(page))
    assert 'enctype="multipart/form-data"' in form and 'type="file"' in form and ">Cancelar</a>" in form
    refused = reception.post(page, {})
    assert refused.status_code == 400 and "Escolha o arquivo do termo." in refused.content.decode()
    upload = SimpleUploadedFile("termo de Maria.pdf", b"%PDF-1.4\n%%EOF\n", content_type="application/pdf")
    attached = reception.post(page, {"term": upload}, follow=True)
    assert attached.redirect_chain[-1] == (listing, 302)
    shown = attached.content.decode()
    assert "Termo anexado." in shown and "termo-de-consentimento.pdf" in shown and "Maria.pdf" not in shown
    assert client_for(ready.a.finance).get(page).status_code == 404
    with ready.as_user(ready.a.reception) as actor:
        PatientService().revoke_consent(actor=actor, consent_id=consent.sysid, expected_revision=consent.revision)
    assert reception.get(page).status_code == 404  # Revoked: no term to attach.
