"""Routine and configuration apart, one form per page (#237, docs/interface.md).

- Every configuration page of the four apps (a route named ``settings…``) opens with the core's
  settings menu, so who came through Configurações never lands in the app's routine.
- No routine menu of an app (``_nav.html``) leads to a configuration page.
- A template draws at most one form with fields that posts; the few flows that need more are listed
  in ``SEVERAL_FORMS`` with the reason. Search (GET), one-click actions and transition buttons
  (a form of hidden inputs and a button) do not count.
"""

from __future__ import annotations

import importlib
import re
from pathlib import Path

import pytest
from django.test import Client
from django.urls import reverse

from .journey import set_up

ROOT = Path(__file__).resolve().parents[1]
APPS = ("med_patients", "med_scheduling", "med_records", "med_finance")
SETTINGS_MENU = '<nav id="org-sidebar" aria-label="Configuração"'

POST_FORM = re.compile(r"<form\b(?P<attrs>[^>]*)>(?P<body>.*?)</form>", re.S)
# What draws a field: an input that is not hidden, a select, a textarea or the include of a field.
FIELDS = re.compile(
    r"<select\b|<textarea\b|<input\b(?![^>]*type=\"(?:hidden|submit)\")"
    r"|\{%\s*include\s+\"[^\"]*(?:_fields?|form-field|_boxes|_choices|segmented|_archive_choice|_sections|_panels)\.html\""
    r"|\{%\s*for\s+\w+\s+in\s+[\w.]*form|\{\{\s*[\w.]*(?:form|field)[\w.]*\s*\}\}"
)

# Templates that draw more than one form with fields, and why.
SEVERAL_FORMS = {
    # One flow with several steps on the same page: the search of the patient, then the booking.
    "med_scheduling/book.html": "a busca do paciente e a marcação são dois passos da mesma tela",
    "med_scheduling/waitlist_new.html": "a busca do paciente e a inclusão são dois passos da mesma tela",
    # The editors of an encounter and of a document: sections saved apart, signing and attachments.
    "med_records/encounter_edit.html": "o editor do atendimento salva cada seção e assina",
    "med_finance/charge.html": "a conta a receber: itens, pagamento e estorno no mesmo fluxo",
    "med_finance/charge_new.html": "a busca do paciente e a conta nova são dois passos da mesma tela",
    "med_finance/bill.html": "a conta a pagar: pagamento e anexo de boleto ou nota no mesmo fluxo",
    "med_finance/suppliers.html": "a busca de fornecedor vai por POST (sem dado pessoal na URL) junto ao cadastro",
}


def post_forms_with_fields(text: str) -> int:
    return sum(
        1
        for match in POST_FORM.finditer(text)
        if 'method="post"' in match.group("attrs") and FIELDS.search(match.group("body"))
    )


def templates():
    for app in APPS:
        for path in sorted((ROOT / app / "templates").rglob("*.html")):
            yield path.relative_to(ROOT / app / "templates").as_posix(), path.read_text(encoding="utf-8")


def test_a_page_draws_one_form_with_fields():
    found = {name: count for name, text in templates() if (count := post_forms_with_fields(text)) > 1}
    unexpected = sorted(set(found) - set(SEVERAL_FORMS))
    assert unexpected == [], f"mais de um formulário com campos na página: {unexpected} (docs/interface.md)"
    stale = sorted(set(SEVERAL_FORMS) - set(found))
    assert stale == [], f"exceção que não tem mais motivo em SEVERAL_FORMS: {stale}"


def test_the_rule_of_one_form_counts_only_forms_with_fields():
    action = (
        '<form method="post"><input type="hidden" name="revision" value="1"><button type="submit">Ok</button></form>'
    )
    search = '<form method="get"><input type="search" name="q"></form>'
    one = '<form method="post">{% include "med_scheduling/_fields.html" %}</form>'
    assert post_forms_with_fields(action + search + one) == 1
    assert post_forms_with_fields(one + '<form method="post" class="x"><select name="a"></select></form>') == 2


def test_no_routine_menu_leads_to_the_configuration():
    for app in APPS:
        nav = ROOT / app / "templates" / app / "_nav.html"
        if nav.exists():
            assert f"'{app}:settings" not in nav.read_text(encoding="utf-8"), app


def settings_routes(app):
    """``(name, parameters)`` of each route of ``app`` named ``settings…``."""
    module = importlib.import_module(f"applications.{app}.urls")
    for pattern in module.urlpatterns:
        name = getattr(pattern, "name", None) or ""
        if name.startswith("settings"):
            yield name, set(pattern.pattern.converters) - {"organization_id"}


def test_each_app_has_its_configuration_routes():
    for app in APPS:
        assert ("settings", set()) in list(settings_routes(app)), app


@pytest.fixture
def ready(clinic):
    return set_up(clinic, clinic.a)


def test_every_configuration_page_opens_with_the_settings_menu(clinic, ready):
    """Each page of the configuration keeps the core's settings menu, for whom it opens.

    Each page is opened by the first of the clinic's people it is for: the administrator, the
    reception (the agenda), the doctor (the clinic's templates and the lab catalog of the archive
    they write) or the finance team (the prices). The routes with a parameter this clinic can fill
    (its schedule, professional and kind) are opened too; the pages of a record are checked by the
    tests of each app.
    """
    known = {
        "schedule_id": ready.schedule.sysid,
        "professional_id": ready.professional.sysid,
        "type_id": ready.kind.sysid,
    }
    clients = []
    for user in (clinic.a.admin, clinic.a.reception, clinic.a.doctor, clinic.a.finance):
        client = Client()
        client.force_login(user)
        clients.append(client)
    opened = []
    for app in APPS:
        for name, parameters in settings_routes(app):
            if not parameters <= set(known) or name.endswith(("remove", "deactivate", "reactivate", "apply")):
                continue
            url = reverse(
                f"{app}:{name}", kwargs={"organization_id": clinic.org_a.pk, **{key: known[key] for key in parameters}}
            )
            statuses = []
            for client in clients:
                response = client.get(url, follow=True)
                statuses.append(response.status_code)
                if response.status_code == 200:
                    break
            assert statuses[-1] == 200, (url, statuses)
            assert SETTINGS_MENU in response.content.decode(), url
            opened.append(f"{app}:{name}")
    assert len(opened) >= 20, opened


def test_the_entry_of_each_app_leads_to_its_first_tab(clinic, ready):
    client = Client()
    client.force_login(clinic.a.admin)
    for app in APPS:
        response = client.get(reverse(f"{app}:settings", args=(clinic.org_a.pk,)))
        assert response.status_code == 302, app
        assert response["Location"].startswith(reverse(f"{app}:settings", args=(clinic.org_a.pk,))), app
