"""Each profile sees only what it uses (#218): the chart in the menu, "Atender", "Receber" and "Substituir".

Hiding is only presentation: every case also checks that the direct request of who does not see the
item is refused by the service, so the page answers 404 and nothing is created. The clinic is the
one of the setup pages (the profile groups checked), with Dra. Ana and a nutritionist who writes the
same clinic archive, each with her own schedule.
"""

from datetime import date
from unittest import mock

import pytest
from django.test import Client
from django.urls import reverse

from applications.med_records.service_api import RecordsService
from applications.med_scheduling.service_api import AvailabilityRuleInput, SchedulingService
from skeleton.service_api import Forbidden
from skeleton.service_api.access import AccessService

from .journey import monday_at, new_patient, set_up

RESTRICTED = "O prontuário é restrito aos profissionais de saúde."
ASK = "Peça a quem administra a clínica acesso a um arquivo clínico."


class Ready:
    def __init__(self, clinic, **values):
        self._clinic = clinic
        self.__dict__.update(values)

    def __getattr__(self, name):
        return getattr(self._clinic, name)


def _person(clinic, key, groups=()):
    """A member of organization A in ``groups`` (by key), registered as a professional of the practice."""
    from skeleton.access.models import AccessGroup
    from skeleton.access.services import add_group_member
    from skeleton.testing.people import add_member, make_person
    from skeleton.testing.service_api import acting_as

    person = make_person(email=f"{key}@visibility.example.test")
    membership = add_member(organization=clinic.org_a, user=person)
    with acting_as(clinic.a.admin, clinic.org_a, source="fixture:visibility") as admin:
        for group_key in groups:
            add_group_member(
                user=admin,
                data={"group": AccessGroup.objects.get(pk=clinic.a.groups[group_key]), "membership": membership},
            )
        professional = SchedulingService().register_professional(
            actor=admin,
            display_name=key.capitalize(),
            council="crm",
            council_number="12345",
            council_state="SP",
            membership_user_id=person.pk,
            idempotency_key=f"professional-{key}",
        )
    return person, professional


@pytest.fixture
def ready(clinic):
    a = set_up(clinic, clinic.a, pages=True)
    set_up(clinic, clinic.b, pages=True)
    nutritionist, _professional = _person(clinic, "nutricionista", groups=("professionals",))
    # A physician the clinic has not given an archive yet: the clinic archive here is only the group
    # Profissional de saúde's (the doctor is in both groups and keeps reading it).
    newcomer, _professional = _person(clinic, "recemchegada", groups=("physicians",))
    with clinic.as_user(clinic.a.admin) as admin:
        (archive,) = RecordsService().managed_archives(actor=admin)
        for action in ("read", "update"):
            AccessService().revoke_record_access(
                actor=admin,
                table_key="med_records.archive",
                record_id=archive.sysid,
                action=action,
                group_id=clinic.a.groups["physicians"],
            )
    patient = new_patient(clinic, clinic.a, full_name="Paciente da Visibilidade")
    scheduling = SchedulingService()
    with clinic.as_user(clinic.a.reception) as actor:
        booked = scheduling.book(
            actor=actor,
            schedule_id=a.schedule.sysid,
            patient_id=patient.sysid,
            appointment_type_id=a.kind.sysid,
            starts_at=monday_at(9),
            idempotency_key="book",
        )
        with mock.patch("django.utils.timezone.now", return_value=monday_at(8, 50)):
            appointment = scheduling.check_in(
                actor=actor, appointment_id=booked.sysid, expected_revision=booked.revision
            )
    with clinic.as_user(clinic.a.doctor) as doctor:
        chart = RecordsService().open_chart(actor=doctor, patient_id=patient.sysid)
    return Ready(
        clinic, nutritionist=nutritionist, newcomer=newcomer, patient=patient, appointment=appointment, chart=chart
    )


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def actions(ready, user):
    with ready.as_user(user) as actor:
        return [
            item.code
            for item in SchedulingService().appointment_actions(actor=actor, appointment_id=ready.appointment.sysid)
        ]


def test_the_menu_and_the_home_show_the_chart_only_to_who_uses_it(ready, subtests):
    home = reverse("web:dashboard", kwargs={"organization_id": ready.org_a.pk})
    records = reverse("med_records:home", args=(ready.org_a.pk,))
    for role, shown in (("doctor", True), ("admin", True), ("reception", False), ("finance", False)):
        with subtests.test(role=role):
            response = client_for(getattr(ready.a, role)).get(home)
            entries = [entry["url"] for entry in response.context["application_navigation"]]
            assert (records in entries) is shown
            assert (f'href="{records}"' in response.content.decode()) is shown
    with subtests.test("a physician still without an archive"):
        entries = client_for(ready.newcomer).get(home).context["application_navigation"]
        assert records in [entry["url"] for entry in entries]
    # Hiding grants and refuses nothing: the direct address answers as before, with the reason.
    for user in (ready.a.reception, ready.a.finance):
        with subtests.test("direct address", user=user.email):
            response = client_for(user).get(records)
            html = response.content.decode()
            assert response.status_code == 200 and RESTRICTED in html and ASK not in html
            assert "Arquivos clínicos que você lê" not in html


def test_the_entry_page_tells_each_profile_why_it_reads_no_chart(ready):
    records = reverse("med_records:home", args=(ready.org_a.pk,))
    newcomer = client_for(ready.newcomer).get(records).content.decode()
    assert ASK in newcomer and RESTRICTED not in newcomer
    admin = client_for(ready.a.admin).get(records)
    html = admin.content.decode()
    assert RESTRICTED in html and ASK not in html
    assert "Arquivos clínicos que você lê" not in html and admin.context["archives"] == ()
    # The archive exists: nothing to set up again; the link leads to Configurações › Prontuário (#240).
    assert reverse("med_records:setup", args=(ready.org_a.pk,)) not in html
    assert reverse("med_records:settings_archives", args=(ready.org_a.pk,)) in html
    # Who reads an archive is taken to the drafts (#464); the search says which archives the person reads.
    assert client_for(ready.a.doctor).get(records)["Location"] == reverse("med_records:drafts", args=(ready.org_a.pk,))
    doctor = client_for(ready.a.doctor).get(reverse("med_records:search", args=(ready.org_a.pk,)))
    assert "Arquivos clínicos que você lê" in doctor.content.decode() and len(doctor.context["archives"]) == 1
    # Organization B's doctor reads B's archive only.
    with ready.as_user(ready.a.doctor) as actor:
        (archive_a,) = RecordsService().archives(actor=actor)
    other = client_for(ready.b.doctor).get(reverse("med_records:search", args=(ready.org_b.pk,)))
    assert archive_a.sysid not in [item.sysid for item in other.context["archives"]]


def test_atender_is_only_for_the_professional_of_the_schedule(ready):
    assert "med_records.attend" in actions(ready, ready.a.doctor)
    for user in (ready.a.reception, ready.a.finance, ready.a.admin, ready.nutritionist):
        assert "med_records.attend" not in actions(ready, user), user.email
    # The reception's direct post is refused by the service: 404, and no draft.
    attend = reverse("med_records:attend", args=(ready.org_a.pk, ready.appointment.sysid))
    assert client_for(ready.a.reception).post(attend).status_code == 404
    with ready.as_user(ready.a.doctor) as doctor:
        assert RecordsService().appointment_drafts(actor=doctor, appointment_id=ready.appointment.sysid).count == 0


def test_receber_is_only_for_who_receives_at_the_desk(ready):
    for user in (ready.a.reception, ready.a.finance):
        assert "med_finance.collect" in actions(ready, user), user.email
    for user in (ready.a.doctor, ready.nutritionist):
        assert "med_finance.collect" not in actions(ready, user), user.email
    collect = reverse("med_finance:collect", args=(ready.org_a.pk, ready.appointment.sysid))
    assert client_for(ready.a.doctor).post(collect, {"confirmed": "1"}).status_code == 404


def test_substituir_is_only_for_the_author_or_who_manages_the_archive(ready):
    records = RecordsService()
    with ready.as_user(ready.a.doctor) as doctor:
        draft = records.draft_document(
            actor=doctor,
            chart_id=ready.chart.sysid,
            kind="med_records.simple_prescription",
            body="Dipirona 500 mg.",
            idempotency_key="prescription",
        )
        issued = records.issue_document(
            actor=doctor, document_id=draft.header.sysid, expected_revision=draft.header.revision
        )
        assert records.document(actor=doctor, document_id=issued.header.sysid).can_replace
    page = reverse("med_records:document", args=(ready.org_a.pk, issued.header.sysid))
    replace = reverse("med_records:document_replace", args=(ready.org_a.pk, issued.header.sysid))
    assert f'href="{replace}"' in client_for(ready.a.doctor).get(page).content.decode()
    # The nutritionist writes the same archive and reads the prescription, but does not replace it.
    nutritionist = client_for(ready.nutritionist)
    html = nutritionist.get(page).content.decode()
    assert issued.header.code in html and f'href="{replace}"' not in html
    assert nutritionist.get(replace).status_code == 404
    assert nutritionist.post(replace, {"idempotency_key": "x"}).status_code == 404
    with ready.as_user(ready.nutritionist) as actor:
        assert not records.document(actor=actor, document_id=issued.header.sysid).can_replace
        with pytest.raises(Forbidden):
            records.replace_document(actor=actor, document_id=issued.header.sysid, idempotency_key="direct")
    with ready.as_user(ready.a.doctor) as doctor:
        assert [item.sysid for item in records.documents(actor=doctor, chart_id=ready.chart.sysid)] == [
            issued.header.sysid
        ]
    # Who manages the archive's access, once granted the writing of it, replaces it (an author who left).
    with ready.as_user(ready.a.admin) as admin:
        (archive,) = records.managed_archives(actor=admin)
        for action in ("read", "update"):
            AccessService().grant_record_access(
                actor=admin,
                table_key="med_records.archive",
                record_id=archive.sysid,
                action=action,
                membership_user_id=admin.pk,
            )
        assert records.document(actor=admin, document_id=issued.header.sysid).can_replace


def test_the_reception_keeps_the_schedule_settings(ready):
    """Out of #218's hiding, by the decision of the schedule setup: the reception manages the schedule."""
    with ready.as_user(ready.a.reception) as actor:
        (schedule,) = [item for item in SchedulingService().schedules(actor=actor) if item.professional_id]
        assert schedule.writable
        SchedulingService().set_availability(
            actor=actor,
            schedule_id=schedule.sysid,
            rules=(AvailabilityRuleInput(1, 8 * 60, 12 * 60, date(2026, 1, 1)),),
            expected_revision=schedule.revision,
        )
