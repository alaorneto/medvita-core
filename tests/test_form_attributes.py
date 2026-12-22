"""Personal, health and money fields open the right keyboard and stay out of the browser's history (#120).

And one logical form per ``<form>`` (#194): a required field of another form never shares it.
"""

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    ("factory", "name", "expected"),
    [
        ("med_patients.forms:PatientForm", "cpf", {"inputmode": "numeric", "autocomplete": "off"}),
        ("med_patients.forms:PatientForm", "national_health_card", {"inputmode": "numeric"}),
        ("med_patients.forms:PatientForm", "postal_code", {"inputmode": "numeric"}),
        ("med_patients.forms:PatientForm", "phone", {"type": "tel", "autocomplete": "off"}),
        ("med_patients.forms:PatientForm", "email", {"spellcheck": "false", "autocomplete": "off"}),
        ("med_patients.forms:PatientForm", "full_name", {"autocomplete": "off"}),
        ("med_patients.forms:GuardianForm", "phone", {"type": "tel", "autocomplete": "off"}),
        ("med_finance.forms:PaymentForm", "amount", {"inputmode": "decimal", "autocomplete": "off"}),
        ("med_finance.forms:CloseSessionForm", "counted_amount", {"inputmode": "decimal"}),
        ("med_finance.forms:PaymentForm", "authorization_code", {"spellcheck": "false"}),
        ("med_finance.forms:SupplierForm", "document", {"inputmode": "numeric", "autocomplete": "off"}),
        ("med_finance.forms:SupplierForm", "phone", {"type": "tel", "autocomplete": "off"}),
        ("med_scheduling.forms:PracticeForm", "phone", {"type": "tel"}),
    ],
)
def test_the_widget_says_what_the_field_holds(factory, name, expected):
    from importlib import import_module

    module, _sep, cls = factory.partition(":")
    form = getattr(import_module(f"applications.{module}"), cls)()
    html = str(form[name])
    for attribute, value in expected.items():
        assert f'{attribute}="{value}"' in html, (factory, name, attribute, html)


def _section_forms():
    from applications.med_records.forms import section_form
    from applications.med_records.sections import BASIC_TYPES

    return [section_form(section_type) for section_type in BASIC_TYPES]


# Every form that takes personal or clinical data (#153). A new one enters this list in the same change.
PRIVATE_FORMS = (
    "med_patients.forms:PatientForm",
    "med_patients.forms:GuardianForm",
    "med_patients.forms:CoverageForm",
    "med_records.forms:AddendumForm",
    "med_records.forms:AllergyForm",
    "med_records.forms:MedicationForm",
    "med_records.forms:DocumentForm",
    "med_records.forms:TemplateForm",
    "med_finance.forms:ChargeForm",
    "med_finance.forms:SupplierForm",
)


@pytest.mark.parametrize("factory", PRIVATE_FORMS)
def test_personal_and_clinical_fields_stay_out_of_the_browser_history(factory):
    from importlib import import_module

    module, _sep, cls = factory.partition(":")
    form = getattr(import_module(f"applications.{module}"), cls)()
    for field in form.visible_fields():
        assert 'autocomplete="off"' in str(field), (factory, field.name)


def test_every_section_field_of_the_record_stays_out_of_the_browser_history():
    for form in _section_forms():
        for field in form.visible_fields():
            assert 'autocomplete="off"' in str(field), field.name


# ------------------------------------------------------------------ #194: one logical form per <form>
#
# The browser checks every ``required`` field of a ``<form>`` before any of its buttons sends it. A
# required field of another form inside the ``<form>`` (the file of the encounter editor) stopped every
# button, and the test client never saw it: it posts whatever a test writes. These tests read the
# rendered pages: a ``<form>`` carries a required field only next to fields of the same form.

ROOT = Path(__file__).resolve().parents[1]
APPS = ("med_patients", "med_scheduling", "med_records", "med_finance")
FORM_BLOCK = re.compile(r"<form\b[^>]*>(?P<body>.*?)</form>", re.S)
SUBMIT = re.compile(r'<button\b[^>]*type="submit"|<input\b[^>]*type="submit"')
# What draws a field in a template: anything but a hidden input written by hand or an icon.
DRAWN = re.compile(
    r"<select\b|<textarea\b|\{%\s*include\b(?!\s+\"skeleton/web/components/icon\.html\")|\{%\s*for\s+\w+\s+in\s+[\w.]*form|"
    r"\{\{\s*[\w.]*(?:form|field)[\w.]*\s*\}\}|<input\b(?![^>]*type=\"hidden\")"
)


class _FormFields(HTMLParser):
    """The named fields of each ``<form>``: (name, type, required), honouring the ``form`` attribute."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.forms: list[list[tuple[str, str, bool]]] = []
        self.ids: dict[str, int] = {}
        self.elsewhere: list[tuple[str, tuple[str, str, bool]]] = []
        self.current: int | None = None

    def handle_starttag(self, tag, attrs):
        values = {key: value or "" for key, value in attrs}
        if tag == "form":
            self.current = len(self.forms)
            self.forms.append([])
            if values.get("id"):
                self.ids[values["id"]] = self.current
        elif tag in ("input", "select", "textarea") and values.get("name"):
            kind = values.get("type", "text").lower() if tag == "input" else tag
            item = (values["name"], kind, "required" in values and "disabled" not in values)
            if values.get("form"):
                self.elsewhere.append((values["form"], item))
            elif self.current is not None:
                self.forms[self.current].append(item)

    def handle_endtag(self, tag):
        if tag == "form":
            self.current = None


def page_forms(html: str) -> list[list[tuple[str, str, bool]]]:
    parser = _FormFields()
    parser.feed(html)
    for target, item in parser.elsewhere:
        if target in parser.ids:
            parser.forms[parser.ids[target]].append(item)
    return parser.forms


def forms_in(context) -> list:
    """The Django forms the page was rendered with (cards, side forms, the forms of a formset)."""
    from django.forms import BaseForm
    from django.forms.formsets import BaseFormSet

    found, seen = [], set()

    def walk(value, depth=0):
        if id(value) in seen or depth > 5:
            return
        seen.add(id(value))
        if isinstance(value, BaseForm):
            found.append(value)
        elif isinstance(value, BaseFormSet):
            for item in (value.management_form, *value.forms):
                walk(item, depth + 1)
        elif isinstance(value, dict):
            for item in value.values():
                walk(item, depth + 1)
        elif isinstance(value, (list, tuple)):
            for item in value:
                walk(item, depth + 1)

    for layer in context if isinstance(context, list) else [context]:
        walk(layer.flatten())
    return found


def field_names(form) -> set[str]:
    names = set()
    for name in form.fields:
        bound = form[name]
        names.add(bound.html_name)
        parts = len(getattr(bound.field.widget, "widgets", ()))
        names.update(f"{bound.html_name}_{index}" for index in range(parts))
    return names


def stray_required(html: str, forms: list) -> list[str]:
    """Required fields sharing a ``<form>`` with a field of another form: the browser asks every button for them."""
    owners: dict[str, set[int]] = {}
    for number, form in enumerate(forms):
        for name in field_names(form):
            owners.setdefault(name, set()).add(number)
    found = []
    for fields in page_forms(html):
        named = [(name, required) for name, kind, required in fields if name in owners and kind != "hidden"]
        for name, required in named:
            if not required:
                continue
            others = sorted({other for other, _required in named if not owners[other] & owners[name]})
            if others:
                found.append(f"{name} (obrigatório) no <form> de {others[0]}")
    return found


def multi_action_templates() -> dict[str, bool]:
    """Templates with a ``<form>`` of more than one button, and whether such a form draws any field."""
    found = {}
    for app in APPS:
        for path in sorted((ROOT / app / "templates").rglob("*.html")):
            bodies = [match.group("body") for match in FORM_BLOCK.finditer(path.read_text(encoding="utf-8"))]
            several = [body for body in bodies if len(SUBMIT.findall(body)) > 1]
            if several:
                name = path.relative_to(ROOT / app / "templates").as_posix()
                found[name] = any(DRAWN.search(body) for body in several)
    return found


def test_the_rule_catches_a_required_field_of_another_form():
    from django import forms

    class Card(forms.Form):
        text = forms.CharField(required=False)

    class Attach(forms.Form):
        file = forms.FileField()

    card, attach = Card(prefix="s0"), Attach()
    button = '<button type="submit">Salvar</button>'
    together = f'<form method="post">{card["text"]}{attach["file"]}{button}</form>'
    assert stray_required(together, [card, attach]) == ["file (obrigatório) no <form> de s0-text"]
    apart = f'<form method="post">{card["text"]}</form><form method="post">{attach["file"]}</form>'
    assert stray_required(apart, [card, attach]) == []
    moved = f'<form>{card["text"]}<input type="file" name="file" required form="x"></form><form id="x"></form>'
    assert stray_required(moved, [card, attach]) == []
    assert multi_action_templates()["med_scheduling/_queue.html"] is False  # Hidden inputs only.
    assert DRAWN.search('<input type="hidden" name="a">') is None and DRAWN.search('<input type="file">')


def repeating_bill(clinic):
    """The payables of the clinic with one bill of every month."""
    from applications.med_finance.service_api import FinanceService

    finance, side, today = FinanceService(), clinic.a, clinic.today()
    with clinic.as_user(side.admin) as admin:
        if not finance.wallets(actor=admin):
            finance.setup_payables(actor=admin, writer_group_ids=(side.groups["finance"],), idempotency_key="w")
    with clinic.as_user(side.finance) as actor:
        supplier = finance.add_supplier(actor=actor, name="Fornecedor dos Formulários", idempotency_key="s")
        return finance.create_recurrence(
            actor=actor,
            supplier_id=supplier.sysid,
            description="Internet",
            category="med_finance.expense_utilities",
            amount=10000,
            day_of_month=10,
            start_date=today,
            idempotency_key="r",
        )


@pytest.fixture
def pages(clinic):
    """A page of every template whose ``<form>`` has several buttons, with the user who opens it."""
    from datetime import date

    from django.core.management import call_command
    from django.urls import reverse

    from applications.med_records.service_api import RecordsService
    from applications.med_scheduling.service_api import SchedulingService

    from .journey import monday_at, new_patient, set_up

    ready = set_up(clinic, clinic.a)
    catalog = ROOT / "med_records" / "refdata" / "lab_catalog_v1.csv"
    call_command("load_lab_catalog", str(catalog), "--version", "v1", "--confirm")
    patient = new_patient(
        clinic, clinic.a, full_name="Paciente dos Formulários", sex="female", birth_date=date(1990, 1, 1)
    )
    records = RecordsService()
    with clinic.as_user(clinic.a.doctor) as doctor:
        chart = records.open_chart(actor=doctor, patient_id=patient.sysid)
        encounter = records.start_encounter(actor=doctor, chart_id=chart.sysid, idempotency_key="e")
        document = records.draft_document(
            actor=doctor, chart_id=chart.sysid, kind="med_records.certificate", idempotency_key="d"
        )
        order = records.draft_lab_order(actor=doctor, chart_id=chart.sysid, idempotency_key="o")
        results = records.draft_lab_results(
            actor=doctor, chart_id=chart.sysid, collected_on=date(2026, 1, 5), idempotency_key="r"
        )
        (archive,) = records.archives(actor=doctor)
        (marker, *_rest) = records.lab_markers(actor=doctor, archive_id=archive.sysid, query="glucose fasting")
        basic = next(
            item for item in records.report_templates(actor=doctor, archive_id=archive.sysid) if item.source == "app"
        )
        report = records.draft_report(actor=doctor, chart_id=chart.sysid, template_ref=basic.ref, idempotency_key="l")
        records.set_lab_result(
            actor=doctor,
            result_set_id=results.header.sysid,
            marker_ref=marker.ref,
            value="90",
            expected_revision=results.header.revision,
        )
    with clinic.as_user(clinic.a.reception) as reception:
        (rule,) = SchedulingService().availability(actor=reception, schedule_id=ready.schedule.sysid)
    recurrence = repeating_bill(clinic)
    org = clinic.org_a.pk
    doctor, reception = clinic.a.doctor, clinic.a.reception
    return [
        (doctor, reverse("med_records:encounter_edit", args=(org, encounter.header.sysid)) + "?add=med_records.vitals"),
        (doctor, reverse("med_records:document_edit", args=(org, document.header.sysid))),
        (doctor, reverse("med_records:lab_order_edit", args=(org, order.header.sysid))),
        (doctor, reverse("med_records:lab_results_edit", args=(org, results.header.sysid))),
        (doctor, reverse("med_records:report_edit", args=(org, report.header.sysid))),
        (doctor, reverse("med_records:patient_section", args=(org, patient.sysid))),
        # The records' pages of one form each (#240): what the chart's header and the settings open.
        *(
            (doctor, reverse(f"med_records:{name}", args=(org, chart.sysid)))
            for name in ("encounter_new", "document_new", "lab_order_new", "chart_attach")
        ),
        *(
            (doctor, reverse("med_records:list_add", args=(org, chart.sysid, kind)))
            for kind in ("allergy", "medication")
        ),
        *(
            (doctor, reverse(f"med_records:{name}", args=(org,)))
            for name in ("template_new", "settings_template_new", "settings_lab_range_new", "settings_lab_panel_new")
        ),
        (reception, reverse("med_scheduling:settings-period", args=(org, ready.schedule.sysid, rule.sysid))),
        # The booking (#204, #205): the form of the schedule ("Ver horários", "Trocar agenda") and the
        # one of the time, with the times of the day drawn.
        (
            reception,
            reverse("med_scheduling:book", args=(org,))
            + f"?patient={patient.sysid}&schedule={ready.schedule.sysid}&appointment_type={ready.kind.sysid}"
            + f"&day={monday_at(9).date().isoformat()}",
        ),
        # Blocking a time (#462): the check of who is booked and the block, from one form.
        (reception, reverse("med_scheduling:schedule-block", args=(org, ready.schedule.sysid))),
        (reception, reverse("med_finance:charge_new", args=(org,))),
        (clinic.a.finance, reverse("med_finance:settings_prices_adjust", args=(org,))),
        # The bill with its preview and the confirmation with another way out (#466).
        (clinic.a.finance, reverse("med_finance:bill_new", args=(org,))),
        (clinic.a.finance, reverse("med_finance:recurrence_end", args=(org, recurrence.sysid))),
    ]


def test_no_form_of_the_four_apps_holds_a_required_field_of_another(pages, subtests):
    from django.test import Client

    rendered = set()
    for user, url in pages:
        client = Client()
        client.force_login(user)
        response = client.get(url)
        with subtests.test(url=url):
            assert response.status_code == 200
            rendered.update(template.name for template in response.templates)
            assert stray_required(response.content.decode(), forms_in(response.context)) == []
    # Every template whose <form> has several buttons and draws a field is among the pages above.
    drawing = {name for name, draws in multi_action_templates().items() if draws}
    assert drawing - rendered == set()
