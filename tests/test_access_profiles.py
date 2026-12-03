"""The access profiles of the suite (#181): the groups an organization gets by activating the apps.

``med_patients`` offers Recepção, Profissional de saúde, Médico and Administrador da clínica and
``med_finance`` offers Financeiro; each app adds the permissions on its own containers to them. A
profile only gives table permissions, never a capability, and never the chart to the reception, the
finance or the clinic's administrators: who reads a record is still decided by the setup's grants.
"""

import pytest

from applications.med_records.service_api import RecordsService
from skeleton.access.models import AccessGroup, TablePermission
from skeleton.service_api import Forbidden, NotFound
from skeleton.service_api.access import AccessService
from skeleton.system.applications import configure_application
from skeleton.testing.applications import activation_revision
from skeleton.testing.people import make_organization, make_person
from skeleton.testing.service_api import acting_as

from .journey import new_patient, set_up
from .support import APPS

REGISTRY = "med_patients.patientregistry"
PRACTICE, SCHEDULE = "med_scheduling.practice", "med_scheduling.schedule"
ARCHIVE = "med_records.archive"
DESK, PRICES = "med_finance.cashdesk", "med_finance.pricelist"
PAYABLES = "med_finance.payablewallet"
RW, R = ("read", "update"), ("read",)

# The profile, its group, and the table permissions it gets with the four apps active.
EXPECTED = {
    "med_patients.reception": (
        "Recepção",
        {REGISTRY: RW, PRACTICE: RW, SCHEDULE: RW, DESK: RW, PRICES: R},
    ),
    "med_patients.health_professional": (
        "Profissional de saúde",
        {REGISTRY: RW, PRACTICE: R, SCHEDULE: RW, ARCHIVE: RW, PRICES: R},
    ),
    "med_patients.physician": (
        "Médico",
        {REGISTRY: RW, PRACTICE: R, SCHEDULE: RW, ARCHIVE: RW, PRICES: R},
    ),
    # The finance reads the schedules (#213): what was seen and not billed; it never books. It alone
    # writes the accounts payable (#230): the reception does not see the clinic's expenses.
    "med_finance.finance": (
        "Financeiro",
        {REGISTRY: R, PRACTICE: R, SCHEDULE: R, DESK: RW, PRICES: RW, PAYABLES: RW},
    ),
    "med_patients.clinic_admin": ("Administrador da clínica", {REGISTRY: R, PRACTICE: R, PRICES: R}),
}
NEVER_THE_CHART = ("med_patients.reception", "med_finance.finance", "med_patients.clinic_admin")


def pairs(tables):
    return sorted((table, action) for table, actions in tables.items() for action in actions)


def permissions(profile_id):
    return sorted(
        TablePermission.objects.filter(role__profile_id=profile_id).values_list("table__model_label", "action")
    )


def switch(admin, app_label, enabled):
    configure_application(
        app_label, user=admin, enabled=enabled, configuration={}, revision=activation_revision(app_label)
    )


@pytest.fixture
def new_clinic(clinic):
    """A new organization with no app active yet; the clinic fixture opened the apps to everyone."""
    admin = make_person(email="admin@profiles.clinic.example.test")
    organization = make_organization(owner=admin, slug="profiles-new", name="Clínica Nova")
    return organization, admin


def test_activating_the_apps_creates_the_profile_groups_with_their_permissions(new_clinic, subtests):
    organization, admin = new_clinic
    with acting_as(admin, organization, source="test:profiles") as actor:
        assert not AccessGroup.objects.filter(profile_id__isnull=False).exists()
        for label in APPS:
            switch(actor, label, True)
        groups = {group.profile_id: group for group in AccessGroup.objects.filter(profile_id__isnull=False)}
        assert set(groups) == set(EXPECTED)
        for profile_id, (name, tables) in EXPECTED.items():
            with subtests.test(profile=profile_id):
                assert groups[profile_id].name == name
                assert permissions(profile_id) == pairs(tables)
                assert AccessService().profile_group(actor=actor, profile_id=profile_id).sysid == groups[profile_id].pk


def test_turning_the_records_off_takes_the_chart_from_the_profiles(new_clinic):
    organization, admin = new_clinic
    with acting_as(admin, organization, source="test:profiles") as actor:
        for label in APPS:
            switch(actor, label, True)
        groups = set(AccessGroup.objects.filter(profile_id__isnull=False).values_list("pk", flat=True))
        switch(actor, "med_records", False)
        for profile_id, (_name, tables) in EXPECTED.items():
            assert permissions(profile_id) == pairs({table: tables[table] for table in tables if table != ARCHIVE})
        # The groups and their people stay for a reactivation.
        assert set(AccessGroup.objects.filter(profile_id__isnull=False).values_list("pk", flat=True)) == groups
        switch(actor, "med_records", True)
        for profile_id, (_name, tables) in EXPECTED.items():
            assert permissions(profile_id) == pairs(tables)


def test_the_chart_never_goes_to_the_reception_the_finance_or_the_clinic_admins(clinic):
    with clinic.as_user(clinic.a.admin):
        for profile_id in NEVER_THE_CHART:
            assert ARCHIVE not in {table for table, _action in permissions(profile_id)}, profile_id
        for profile_id in ("med_patients.health_professional", "med_patients.physician"):
            assert (ARCHIVE, "read") in permissions(profile_id)


def test_a_profile_gives_no_capability(clinic):
    for person in (clinic.a.reception, clinic.a.doctor, clinic.a.finance):
        with clinic.as_user(person) as actor:
            assert AccessService().capabilities(actor=actor) == ()


def test_the_reception_reads_no_chart_through_its_profile(clinic):
    set_up(clinic, clinic.a, pages=True)
    patient = new_patient(clinic, clinic.a, full_name="Paciente do Perfil")
    with clinic.as_user(clinic.a.doctor) as doctor:
        chart = RecordsService().open_chart(actor=doctor, patient_id=patient.sysid)
    for person in (clinic.a.reception, clinic.a.finance):
        with clinic.as_user(person) as actor:
            with pytest.raises(NotFound):
                RecordsService().chart(actor=actor, chart_id=chart.sysid)
            with pytest.raises((Forbidden, NotFound)):
                RecordsService().open_chart(actor=actor, patient_id=patient.sysid)


def test_the_reception_books_in_the_schedule_created_with_the_professional(clinic):
    """#195: from an empty organization to the first "Consulta marcada." by the reception, through the
    pages and with no grant by hand: the schedule created with the professional gets the profile groups."""
    import re

    from django.test import Client
    from django.urls import reverse

    from applications.med_records.tests.browser import payload
    from applications.med_scheduling.service_api import SchedulingService

    from .journey import confirm_setups, next_monday

    side = clinic.a
    confirm_setups(side)

    def client_for(user):
        client = Client()
        client.force_login(user)
        return client

    def press(client, url, button, typed):
        action, data = payload(client.get(url).content.decode(), button, typed)
        return client.post(action or url, data)

    admin, reception = client_for(side.admin), client_for(side.reception)
    response = press(
        admin,
        reverse("med_scheduling:settings-type-new", args=(side.pk,)),
        "Cadastrar tipo de atendimento",
        {"type-code": "consulta", "type-name": "Consulta", "type-duration_minutes": "30"},
    )
    assert response.status_code == 302, response.status_code
    response = press(
        admin,
        reverse("med_scheduling:settings-professional-new", args=(side.pk,)),
        "Cadastrar profissional",
        {"professional-display_name": "Dra. Nina", "professional-member": str(side.doctor.pk)},
    )
    assert response.status_code == 302, response.status_code
    schedule_url = response["Location"]
    with clinic.as_user(side.reception) as actor:
        (schedule,) = SchedulingService().schedules(actor=actor)
        (kind,) = SchedulingService().appointment_types(actor=actor)
    assert schedule.writable and schedule_url.endswith(f"/settings/schedules/{schedule.sysid}/")
    # The reception sets the grid of the schedule it now writes, on the page of its periods.
    response = press(
        reception,
        reverse("med_scheduling:settings-schedule-periods", args=(side.pk, schedule.sysid)),
        "Adicionar à grade",
        {"periods-weekdays": "0", "periods-start_1": "08:00", "periods-end_1": "12:00"},
    )
    assert response.status_code == 302, response.status_code
    patient = new_patient(clinic, side, full_name="Paciente da Recepção")
    book = reverse("med_scheduling:book", args=(side.pk,))
    query = {
        "patient": patient.sysid,
        "schedule": schedule.sysid,
        "appointment_type": kind.sysid,
        "day": next_monday().isoformat(),
    }
    page = reception.get(book, query)
    assert page.status_code == 200
    slot = re.findall(r'name="slot" value="([^"]+)"', page.content.decode())[0]
    booked = reception.post(
        book, {**query, "slot": slot, "payment_kind": "private", "idempotency_key": "first"}, follow=True
    )
    assert "Consulta marcada." in booked.content.decode()
    for person in (side.doctor, side.finance, side.admin):
        with clinic.as_user(person) as actor:
            assert SchedulingService().schedule(actor=actor, schedule_id=schedule.sysid)
