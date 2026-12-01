"""Who reads the read trail, and the link to it only for them (#202, ADR-007).

The trail is read by who manages the access of the archive: its owner (a personal archive) or an
administrator, always within the clinical reading of the archive (#218: the administrator reads it
once granted the archive). A professional who only reads or writes the archive, even one who attended
the patient, neither sees the link nor opens the page; another organization reads nothing.
"""

from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse

from skeleton.service_api import Forbidden, NotFound

from ..service_api import RecordsService
from .helpers import (
    grant_admin_reading,
    new_patient,
    open_chart,
    prepare,
    register_doctor,
    save,
    setup_archive,
    setup_patients,
    setup_practice,
    start,
)

LINK = "Trilha de leitura"


def service():
    return RecordsService()


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def pages(ready, chart, organization=None):
    organization = organization or ready.org_a
    section = reverse("med_records:patient_section", args=(organization.pk, chart.patient_id))
    trail = reverse("med_records:access_log", args=(organization.pk, chart.sysid))
    return section, trail


def attended(ready, chart):
    """The doctor attends the patient: a signed encounter of the chart."""
    draft = save(ready, start(ready, chart), "med_records.free_text", text="consulta")
    with ready.as_user(ready.a.doctor) as doctor:
        service().sign_encounter(actor=doctor, encounter_id=draft.header.sysid, expected_revision=draft.header.revision)


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


@pytest.fixture
def chart(ready):
    return open_chart(ready, new_patient(ready))


def test_the_service_says_who_reads_the_trail(ready, chart):
    grant_admin_reading(ready)
    with ready.as_user(ready.a.admin) as admin:
        assert service().chart(actor=admin, chart_id=chart.sysid).can_read_access_log
        (mine,) = service().charts_for_patient(actor=admin, patient_id=chart.patient_id)
        assert mine.can_read_access_log
    with ready.as_user(ready.a.doctor) as doctor:
        assert not service().chart(actor=doctor, chart_id=chart.sysid).can_read_access_log
        (mine,) = service().charts_for_patient(actor=doctor, patient_id=chart.patient_id)
        assert not mine.can_read_access_log
    # Opening the chart again answers the same.
    assert not open_chart(ready, SimpleNamespace(sysid=chart.patient_id)).can_read_access_log


def test_the_administrator_sees_the_link_and_opens_the_trail(ready, chart):
    attended(ready, chart)
    grant_admin_reading(ready)
    section, trail = pages(ready, chart)
    admin = client_for(ready.a.admin)
    html = admin.get(section).content.decode()
    assert LINK in html and trail in html
    assert admin.get(trail).status_code == 200


def test_the_doctor_who_attended_neither_sees_the_link_nor_opens_the_trail(ready, chart):
    """C11: the link showed to the doctor and led to a 404. Before #202 this test failed on the link."""
    attended(ready, chart)
    section, trail = pages(ready, chart)
    doctor = client_for(ready.a.doctor)
    html = doctor.get(section).content.decode()
    assert "Prontuário" in html and trail not in html and LINK not in html
    assert doctor.get(trail).status_code == 404
    with ready.as_user(ready.a.doctor) as actor, pytest.raises(Forbidden):
        service().access_log(actor=actor, chart_id=chart.sysid)


def test_who_does_not_read_the_archive_reaches_no_trail(ready, chart):
    """The administrator without a grant on the archive included (#218): managing is not reading."""
    _section, trail = pages(ready, chart)
    for user in (ready.a.reception, ready.a.finance, ready.a.admin):
        assert client_for(user).get(trail).status_code == 404
        with ready.as_user(user) as actor, pytest.raises((NotFound, Forbidden)):
            service().access_log(actor=actor, chart_id=chart.sysid)


def test_organization_b_does_not_read_the_trail_of_organization_a(ready, chart):
    _section, trail_b = pages(ready, chart, organization=ready.org_b)
    assert client_for(ready.b.admin).get(trail_b).status_code == 404
    with ready.as_user(ready.b.admin, ready.org_b) as admin, pytest.raises(NotFound):
        service().access_log(actor=admin, chart_id=chart.sysid)
    with ready.as_user(ready.b.admin, ready.org_b) as admin, pytest.raises(NotFound):
        service().chart(actor=admin, chart_id=chart.sysid)


def test_the_owner_of_a_personal_archive_reads_the_trail_of_its_patients(clinic):
    setup_patients(clinic)
    setup_practice(clinic)
    register_doctor(clinic)
    setup_archive(clinic, mode="per_professional")
    chart = open_chart(clinic, new_patient(clinic))
    with clinic.as_user(clinic.a.doctor) as doctor:
        assert service().chart(actor=doctor, chart_id=chart.sysid).can_read_access_log
    section, trail = pages(clinic, chart)
    doctor = client_for(clinic.a.doctor)
    assert trail in doctor.get(section).content.decode()
    assert doctor.get(trail).status_code == 200
