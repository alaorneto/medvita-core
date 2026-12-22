"""The deprecated registries of the screens (#178): an app that still calls them keeps showing, with a warning.

Each ``register_*`` of a screen turns the old DTO into the equivalent contribution to the slot that
replaces it and emits ``DeprecationWarning`` naming that slot. Here the example app registers, for
one test at a time, a tab and a panel of the patient page, an action of the appointment, panels of
the signed encounter and of the issued document and panels of the charge and of the receipt through
the old functions, and the screens draw them with the codes of before; the link panels of before
come as a panel with the link. These are the only tests that call the deprecated functions on purpose.
"""

import ast
import re
from pathlib import Path
from unittest import mock

import pytest
from django.test import Client
from django.urls import reverse

from applications.med_finance.service_api import (
    ChargePanel,
    FinanceService,
    ReceiptPanel,
    register_charge_panel,
    register_receipt_panel,
)
from applications.med_patients.service_api import (
    PatientSection,
    PatientService,
    SummaryPanel,
    register_patient_section,
    register_summary_panel,
)
from applications.med_records.service_api import (
    DocumentPanel,
    EncounterPanel,
    RecordsService,
    register_document_panel,
    register_encounter_panel,
)
from applications.med_scheduling.service_api import (
    AppointmentAction,
    SchedulingService,
    register_appointment_action,
)
from skeleton.testing.applications import activate_app, open_app
from skeleton.testing.slots import isolated_slots
from tests.journey import monday_at, new_patient, set_up

from ..service_api import ExampleService


@pytest.fixture
def ready(clinic):
    prepared = set_up(clinic, clinic.a)
    open_app("med_example")
    activate_app("med_example", clinic.org_a.pk)
    with clinic.as_user(clinic.a.admin) as admin:
        ExampleService().setup(
            actor=admin,
            writer_group_ids=(clinic.a.groups["reception"], clinic.a.groups["professionals"]),
            idempotency_key="board",
        )
    patient = new_patient(clinic, clinic.a, full_name="Paciente dos Registros Antigos")
    with clinic.as_user(clinic.a.reception) as actor:
        ExampleService().add_note(actor=actor, patient_id=patient.sysid, text="Primeira nota")
        booked = SchedulingService().book(
            actor=actor,
            schedule_id=prepared.schedule.sysid,
            patient_id=patient.sysid,
            appointment_type_id=prepared.kind.sysid,
            starts_at=monday_at(9),
            idempotency_key="book",
        )
        with mock.patch(
            "django.utils.timezone.now", return_value=monday_at(8, 55)
        ):  # The arrival is of the day of the appointment (#205).
            arrived = SchedulingService().check_in(
                actor=actor, appointment_id=booked.sysid, expected_revision=booked.revision
            )
    return clinic, patient, arrived


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def html_of(response):
    assert response.status_code == 200, response.status_code
    return response.content.decode()


def deprecated(slot):
    """The warning names the slot that replaces the function and the versions of the deprecation."""
    return pytest.warns(DeprecationWarning, match=rf"deprecated since 0\.4\.0 and goes away in 0\.5\.0.*{slot}")


def test_an_app_that_still_registers_a_summary_panel_shows_on_the_summary(ready):
    """Acceptance: ``register_summary_panel`` still puts the panel on "Resumo", with ``DeprecationWarning``."""
    clinic, patient, _appointment = ready
    with isolated_slots():
        with deprecated("med_patients.summary") as caught:
            register_summary_panel(
                SummaryPanel(
                    "med_example.legacy",
                    "Painel antigo de exemplo",
                    "med_example/summary_panel.html",
                    order=5,
                    context=lambda *, actor, patient_id: {"note_count": 7},
                )
            )
        assert Path(caught[0].filename).name == Path(__file__).name  # It points at the caller, not at the suite.
        with deprecated("med_patients.tabs"):
            register_patient_section(PatientSection("med_example.legacy", "Aba antiga", "med_example:notes", order=91))
        html = html_of(
            client_for(clinic.a.reception).get(reverse("med_patients:detail", args=(clinic.org_a.pk, patient.sysid)))
        )
        panel = re.search(r'<section [^>]*data-panel="med_example\.legacy">.*?</section>', html, re.S)
        assert panel is not None and "Painel antigo de exemplo" in panel.group(0) and "Notas: 7" in panel.group(0)
        assert 'data-panel="med_example.notes"' in html  # The example app's own panel, by the slot.
        assert html.index('data-panel="med_example.legacy"') < html.index('data-panel="med_example.notes"')
        assert "Aba antiga" in html
        with clinic.as_user(clinic.a.reception) as actor:
            panels = PatientService().summary_panels(actor=actor, patient_id=patient.sysid)
            tabs = [tab.code for tab in PatientService().page_tabs(actor=actor, patient_id=patient.sysid)]
        legacy = next(row for row in panels if row.code == "med_example.legacy")
        assert (legacy.label, legacy.order) == ("Painel antigo de exemplo", 5)
        assert tabs.index("med_example.notes") < tabs.index("med_example.legacy")
        with clinic.app_disabled("med_example"):
            html = html_of(
                client_for(clinic.a.reception).get(
                    reverse("med_patients:detail", args=(clinic.org_a.pk, patient.sysid))
                )
            )
            assert "Painel antigo de exemplo" not in html and "Aba antiga" not in html


def test_an_action_of_the_old_registry_follows_its_states(ready):
    clinic, _patient, arrived = ready
    with isolated_slots():
        with deprecated("med_scheduling.appointment_actions"):
            register_appointment_action(
                AppointmentAction(
                    "med_example.legacy", "Ação antiga", "med_example:look", statuses=("arrived",), order=95
                )
            )
        with clinic.as_user(clinic.a.reception) as actor:
            found = SchedulingService().appointment_actions(actor=actor, appointment_id=arrived.sysid)
        legacy = next(item for item in found if item.code == "med_example.legacy")
        assert (legacy.label, legacy.url_name, legacy.order, legacy.method) == (
            "Ação antiga",
            "med_example:look",
            95,
            "post",
        )
        html = html_of(
            client_for(clinic.a.reception).get(
                reverse("med_scheduling:appointment", args=(clinic.org_a.pk, arrived.sysid))
            )
        )
        url = reverse("med_example:look", args=(clinic.org_a.pk, arrived.sysid))
        assert re.search(rf'<form method="post" action="{re.escape(url)}">.*?Ação antiga</button></form>', html, re.S)
        with clinic.as_user(clinic.a.reception) as actor:
            current = SchedulingService().appointment(actor=actor, appointment_id=arrived.sysid).appointment
            SchedulingService().undo_check_in(
                actor=actor, appointment_id=arrived.sysid, expected_revision=current.revision
            )
            found = SchedulingService().appointment_actions(actor=actor, appointment_id=arrived.sysid)
        assert "med_example.legacy" not in [item.code for item in found]


def test_records_panels_of_the_old_registries_and_their_link(ready):
    clinic, patient, _appointment = ready
    records = RecordsService()
    with clinic.as_user(clinic.a.doctor) as doctor:
        chart = records.open_chart(actor=doctor, patient_id=patient.sysid)
        signed = records.start_encounter(actor=doctor, chart_id=chart.sysid, idempotency_key="signed")
        signed = records.save_section(
            actor=doctor,
            encounter_id=signed.header.sysid,
            section_type="med_records.free_text",
            text="Consulta de rotina.",
            expected_revision=signed.header.revision,
        )
        signed = records.sign_encounter(
            actor=doctor, encounter_id=signed.header.sysid, expected_revision=signed.header.revision
        )
        issued = records.draft_document(
            actor=doctor, chart_id=chart.sysid, kind="med_records.certificate", idempotency_key="issued"
        )
        issued = records.issue_document(
            actor=doctor, document_id=issued.header.sysid, expected_revision=issued.header.revision
        )
    org = clinic.org_a.pk
    with isolated_slots():
        # One code on both pages: two contributions, no collision.
        with deprecated("med_records.encounter_panels"):
            register_encounter_panel(
                EncounterPanel(
                    "med_example.legacy",
                    "Painel antigo do atendimento",
                    template="med_example/encounter_panel.html",
                    context=lambda *, actor, encounter_id: {"extra": "x"},
                )
            )
        with deprecated("med_records.document_panels"):
            register_document_panel(
                DocumentPanel("med_example.legacy", "Link antigo do documento", url_name="med_example:document_look")
            )
        doctor_client = client_for(clinic.a.doctor)
        html = html_of(doctor_client.get(reverse("med_records:encounter", args=(org, signed.header.sysid))))
        assert 'data-panel="med_example.legacy"' in html and f"Assinar o atendimento {signed.header.sysid}" in html
        html = html_of(doctor_client.get(reverse("med_records:document", args=(org, issued.header.sysid))))
        link = reverse("med_example:document_look", args=(org, issued.header.sysid))
        panel = re.search(r'<section [^>]*data-panel="med_example\.legacy">.*?</section>', html, re.S).group(0)
        assert "Link antigo do documento" in panel and f'<a href="{link}">Abrir</a>' in panel
        with clinic.as_user(clinic.a.doctor) as doctor:
            encounter_panels = records.encounter_panels(actor=doctor, encounter_id=signed.header.sysid)
            document_panels = records.document_panels(actor=doctor, document_id=issued.header.sysid)
        legacy = next(row for row in encounter_panels if row.code == "med_example.legacy")
        assert (legacy.template, legacy.url_name, legacy.context) == (
            "med_example/encounter_panel.html",
            "",
            (("extra", "x"),),
        )
        legacy = next(row for row in document_panels if row.code == "med_example.legacy")
        assert (legacy.template, legacy.url_name) == ("", "med_example:document_look")


def test_finance_panels_of_the_old_registries_and_their_link(ready):
    clinic, patient, _appointment = ready
    finance = FinanceService()
    with clinic.as_user(clinic.a.reception) as actor:
        charge_id = ExampleService().bill(
            actor=actor, patient_id=patient.sysid, amount=8000, key="antigo-1", idempotency_key="bill-legacy"
        )
        charge = finance.charge(actor=actor, charge_id=charge_id).charge
        if charge.status == "draft":
            charge = finance.confirm_charge(actor=actor, charge_id=charge_id, expected_revision=charge.revision).charge
        if finance.current_session(actor=actor) is None:
            finance.open_session(actor=actor, idempotency_key="session-legacy")
        finance.register_payment(
            actor=actor,
            charge_id=charge_id,
            method="cash",
            amount=8000,
            expected_revision=charge.revision,
            idempotency_key="pay-legacy",
        )
        receipt = finance.receipts(actor=actor, charge_id=charge_id).items[0]
    org = clinic.org_a.pk
    with isolated_slots():
        with deprecated("med_finance.charge_panels"):
            register_charge_panel(
                ChargePanel(
                    "med_example.legacy",
                    "Painel antigo da conta",
                    template="med_example/charge_panel.html",
                    order=95,
                    context=lambda *, actor, charge_id: {"situation": "Antiga"},
                )
            )
        with deprecated("med_finance.receipt_panels"):
            register_receipt_panel(
                ReceiptPanel("med_example.legacy", "Link antigo do recibo", url_name="med_example:receipt_look")
            )
        reception = client_for(clinic.a.reception)
        html = html_of(reception.get(reverse("med_finance:charge", args=(org, charge_id))))
        assert re.findall(r'data-panel="([a-z_.]+)"', html) == [
            "med_example.fiscal",
            "med_example.legacy",
            "med_example.fiscal_side",
        ]
        assert f"Situação de exemplo: Antiga · {charge_id}" in html
        html = html_of(reception.get(reverse("med_finance:receipt", args=(org, receipt.sysid))))
        link = reverse("med_example:receipt_look", args=(org, receipt.sysid))
        assert re.findall(r'data-panel="([a-z_.]+)"', html) == ["med_example.receipt", "med_example.legacy"]
        assert f'<a href="{link}">Abrir</a>' in html
        with clinic.as_user(clinic.a.reception) as actor:
            codes = [panel.code for panel in finance.charge_panels(actor=actor, charge_id=charge_id)]
        assert codes == ["med_example.fiscal", "med_example.legacy"]


DEPRECATED = frozenset(
    {
        "register_patient_section",
        "register_summary_panel",
        "register_encounter_panel",
        "register_document_panel",
        "register_appointment_action",
        "register_charge_panel",
        "register_receipt_panel",
    }
)


def test_the_suite_calls_none_of_the_deprecated_registries():
    """Acceptance: the four apps and the example app contribute to the slots directly, outside their tests."""
    root = Path(__file__).resolve().parents[4]
    packages = [root / label for label in ("med_patients", "med_scheduling", "med_records", "med_finance")]
    packages.append(root / "tests" / "apps" / "med_example")
    calls = []
    for package in packages:
        for path in package.rglob("*.py"):
            if "tests" in path.relative_to(package).parts:
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Call):
                    name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
                    if name in DEPRECATED:
                        calls.append(f"{path.relative_to(root)}:{node.lineno} {name}")
    assert calls == []
