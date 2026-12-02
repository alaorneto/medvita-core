"""The OpenAPI of the suite's REST views (#61): what a token sees, and the schemas match the real JSON.

The core builds ``/api/v1/openapi.json`` from the ``openapi`` declaration of each view and filters
it by the caller: a token sees only the methods of ``token_methods`` and the operations of its
scopes. The shapes come from the DTOs (``api_support.dto_schema``); here a real response of every
kind is compared with its schema, key by key, so a DTO and its documentation cannot drift apart.
"""

import json
from datetime import date, timedelta

import pytest
from django.test import Client

from applications.med_finance.tests.helpers import add_price, setup_finance
from applications.med_patients.service_api import PatientInput, PatientService
from applications.med_records.tests.helpers import open_chart, setup_archive
from applications.med_scheduling.service_api import AvailabilityRuleInput, SchedulingService
from applications.med_scheduling.tests.booking import at, prepare
from applications.med_scheduling.tests.helpers import on_the_day

APPS = ("med_patients", "med_scheduling", "med_records", "med_finance")
WRITES = {
    ("med_patients", "patients/", "post"),
    ("med_patients", "patients/{patient_id}/", "patch"),
    ("med_scheduling", "appointments/", "post"),
    ("med_scheduling", "appointments/{appointment_id}/{transition}/", "post"),
    ("med_scheduling", "appointments/{appointment_id}/priority/", "post"),
    ("med_finance", "charges/", "post"),
    ("med_finance", "charges/{charge_id}/payments/", "post"),
    ("med_finance", "bills/", "post"),
    ("med_finance", "bills/{bill_id}/payments/", "post"),
}


@pytest.fixture
def ready(clinic):
    from applications.med_finance.service_api import FinanceService

    prepared = prepare(clinic)  # Patients, the practice, a schedule and a patient in A.
    setup_archive(clinic)
    setup_finance(clinic, clinic.a)
    with clinic.as_user(clinic.a.admin) as admin:
        FinanceService().setup_payables(
            actor=admin, writer_group_ids=(clinic.a.groups["finance"],), idempotency_key="payables"
        )
    add_price(clinic, "C1", 25000)
    return prepared


def operations(document):
    """``{(app, path under the app, method)}`` of the suite's routes in an OpenAPI document."""
    found = set()
    for path, item in document["paths"].items():
        for app in APPS:
            prefix = f"/api/v1/o/{{organization_id}}/apps/{app}/"
            if path.startswith(prefix):
                found |= {(app, path.removeprefix(prefix), method) for method in item}
    return found


def schema_of(client):
    response = client.get("/api/v1/openapi.json")
    assert response.status_code == 200, response.content
    return response.json()


def test_a_token_sees_only_what_it_may_call(ready, native_clients):
    browser = Client()
    browser.force_login(ready.a.reception)
    by_session = operations(schema_of(browser))
    assert WRITES <= by_session
    assert ("med_records", "encounters/{encounter_id}/", "get") in by_session
    assert {("med_scheduling", f"schedules/{{schedule_id}}/{name}/", "get") for name in ("plan", "queue")} <= by_session
    broad = schema_of(native_clients.client(ready.a.reception))
    assert operations(broad) == by_session  # Every view of the suite declares its methods and scopes.
    patient_path = broad["paths"]["/api/v1/o/{organization_id}/apps/med_patients/patients/"]
    assert {"bearerAuth": []} in patient_path["get"]["security"]
    native_clients.register("medvita-read", scopes=("patients:read", "med_patients.patientregistry:read"))
    reader = native_clients.client(
        ready.a.reception, scope="openid patients:read med_patients.patientregistry:read", client_id="medvita-read"
    )
    assert operations(schema_of(reader)) == {
        ("med_patients", "patients/", "get"),
        ("med_patients", "patients/{patient_id}/", "get"),
        ("med_patients", "patients/{patient_id}/guardians/", "get"),
        ("med_patients", "patients/{patient_id}/coverages/", "get"),
    }
    native_clients.register("medvita-payables-read", scopes=("finance:read", "med_finance.payablewallet:read"))
    payables_reader = native_clients.client(
        ready.a.finance,
        scope="openid finance:read med_finance.payablewallet:read",
        client_id="medvita-payables-read",
    )
    payables_ops = operations(schema_of(payables_reader))
    assert {
        ("med_finance", "bills/", "get"),
        ("med_finance", "bills/{bill_id}/", "get"),
        ("med_finance", "bills/{bill_id}/payments/", "get"),
        ("med_finance", "suppliers/", "get"),
    } <= payables_ops
    assert ("med_finance", "bills/", "post") not in payables_ops
    assert ("med_finance", "bills/{bill_id}/payments/", "post") not in payables_ops


def keys_match(schema, value, document, where="$"):
    """The property names of ``schema`` are exactly the keys of ``value``, recursively."""
    if "$ref" in schema:
        schema = document["components"]["schemas"][schema["$ref"].rsplit("/", 1)[-1]]
    if "allOf" in schema:
        for part in schema["allOf"]:
            if part.get("properties"):
                keys_match(
                    {**part, "additionalProperties": False}, {k: value[k] for k in part["properties"]}, document, where
                )
        return
    if "anyOf" in schema:
        if value is None:
            return
        schema = next(part for part in schema["anyOf"] if part.get("type") != "null")
    if isinstance(value, dict) and "properties" in schema:
        assert set(value) == set(schema["properties"]), (where, sorted(set(value) ^ set(schema["properties"])))
        for name, item in value.items():
            keys_match(schema["properties"][name], item, document, f"{where}.{name}")
    elif isinstance(value, list) and isinstance(schema.get("items"), dict):
        for index, item in enumerate(value):
            keys_match(schema["items"], item, document, f"{where}[{index}]")


def test_the_declared_schemas_match_the_responses(ready, native_clients):
    with ready.as_user(ready.a.reception) as actor:
        PatientService().create(actor=actor, data=PatientInput(full_name="Paciente Schema"))
    token = native_clients.client(ready.a.reception)
    doctor = native_clients.client(ready.a.doctor)
    chart = open_chart(ready, ready.patient)
    org = ready.org_a.pk
    booked = token.post(
        f"/api/v1/o/{org}/apps/med_scheduling/appointments/",
        data=json.dumps(
            {
                "schedule": str(ready.schedule.sysid),
                "patient": str(ready.patient.sysid),
                "appointment_type": str(ready.kind.sysid),
                "starts_at": at(ready, 9).isoformat(),
            }
        ),
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY="schema",
    ).json()
    # A walk-in session on Tuesday with one patient who arrived, so the queue has every shape to compare.
    tuesday = ready.monday + timedelta(days=1)
    with ready.as_user(ready.a.reception) as actor:
        scheduling = SchedulingService()
        current = scheduling.schedule(actor=actor, schedule_id=ready.schedule.sysid).revision
        scheduling.set_availability(
            actor=actor,
            schedule_id=ready.schedule.sysid,
            rules=(
                AvailabilityRuleInput(0, 480, 720, date(2026, 1, 1)),
                AvailabilityRuleInput(1, 480, 720, date(2026, 1, 1), mode="walk_in", capacity=5),
            ),
            expected_revision=current,
        )
        waiting = scheduling.book(
            actor=actor,
            schedule_id=ready.schedule.sysid,
            patient_id=ready.patient.sysid,
            appointment_type_id=ready.kind.sysid,
            starts_at=at(ready, 9, day=tuesday),
            mode="walk_in",
            idempotency_key="schema-queue",
        )
        with on_the_day(at(ready, 9, day=tuesday)):  # The arrival is of the day of the appointment (#205).
            scheduling.check_in(actor=actor, appointment_id=waiting.sysid, expected_revision=waiting.revision)
    charge = token.post(
        f"/api/v1/o/{org}/apps/med_finance/charges/",
        data=json.dumps({"patient": str(ready.patient.sysid), "items": [{"code": "C1"}], "confirm": False}),
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY="schema",
    )
    calls = [
        (token, "med_patients", "patients/", ""),
        (token, "med_patients", f"patients/{ready.patient.sysid}/", ""),
        (token, "med_patients", f"patients/{ready.patient.sysid}/guardians/", ""),
        (token, "med_scheduling", "schedules/", ""),
        (token, "med_scheduling", f"schedules/{ready.schedule.sysid}/slots/", f"?start={ready.monday:%Y-%m-%d}"),
        (
            token,
            "med_scheduling",
            f"schedules/{ready.schedule.sysid}/plan/",
            f"?start={ready.monday:%Y-%m-%d}&end={tuesday:%Y-%m-%d}",
        ),
        (token, "med_scheduling", f"schedules/{ready.schedule.sysid}/queue/", f"?date={tuesday:%Y-%m-%d}"),
        (token, "med_scheduling", "appointments/", ""),
        (token, "med_scheduling", f"appointments/{booked['sysid']}/", ""),
        (token, "med_finance", "price-items/", ""),
        (token, "med_finance", "charges/", ""),
        (doctor, "med_records", "charts/", f"?patient={ready.patient.sysid}"),
        (doctor, "med_records", f"charts/{chart.sysid}/encounters/", ""),
    ]
    assert charge.status_code == 201, charge.content
    calls.append((token, "med_finance", f"charges/{charge.json()['charge']['sysid']}/", ""))
    from applications.med_finance.service_api import FinanceService

    with ready.as_user(ready.a.finance) as actor:
        supplier = FinanceService().add_supplier(actor=actor, name="Fornecedor Schema", idempotency_key="schema-sup")
    finance = native_clients.client(ready.a.finance)
    bill_response = finance.post(
        f"/api/v1/o/{org}/apps/med_finance/bills/",
        data=json.dumps(
            {
                "supplier": str(supplier.sysid),
                "description": "Energia",
                "category": "med_finance.expense_utilities",
                "amount": 15000,
                "due_date": ready.monday.isoformat(),
            }
        ),
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY="schema-bill",
    )
    assert bill_response.status_code == 201, bill_response.content
    bill_id = bill_response.json()["results"][0]["sysid"]
    calls.extend(
        [
            (finance, "med_finance", "suppliers/", ""),
            (finance, "med_finance", "bills/", ""),
            (finance, "med_finance", f"bills/{bill_id}/", ""),
            (finance, "med_finance", f"bills/{bill_id}/payments/", ""),
        ]
    )
    browser = Client()
    browser.force_login(ready.a.doctor)
    document = schema_of(browser)
    templates = document["paths"]
    for client, app, path, query in calls:
        response = client.get(f"/api/v1/o/{org}/apps/{app}/{path}{query}")
        assert response.status_code == 200, (app, path, response.content)
        template = next(
            key
            for key in templates
            if key.startswith(f"/api/v1/o/{{organization_id}}/apps/{app}/")
            and _matches(key.removeprefix(f"/api/v1/o/{{organization_id}}/apps/{app}/"), path)
        )
        body = templates[template]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
        keys_match(body, response.json(), document, f"{app}/{path}")


def _matches(template, path):
    parts, real = template.strip("/").split("/"), path.strip("/").split("/")
    return len(parts) == len(real) and all(a == b or a.startswith("{") for a, b in zip(parts, real, strict=True))
