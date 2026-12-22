"""How a patient reaches the clinic (#462): the read, for whom it works, and the foot of the patient's pages.

The portal app is the reference app (``med_example``), as in ``tests/test_online_booking.py``.
"""

from uuid import uuid4

import pytest
from django.db import connection
from django.template.loader import render_to_string
from django.test.utils import CaptureQueriesContext

from skeleton.service_api import NotFound
from skeleton.testing.external import acting_external

from ..models import Practice
from ..service_api import SchedulingService
from .helpers import as_admin, setup_practice

ADDRESS = "SGAS 915, Bloco B, sala 101"
PHONE = "(61) 3333-0000"
STORED = "6133330000"  # The practice keeps the digits.
PLACE = "SGAS 915, Bloco B, sala 101, Brasília/DF"


@pytest.fixture
def ready(clinic):
    for side in (clinic.a, clinic.b):
        setup_practice(clinic, side, managers=("reception",))
    return clinic


def service():
    return SchedulingService()


def fill(ready, **values):
    with as_admin(ready) as admin:
        practice = service().practice(actor=admin)
        return service().update_practice(
            actor=admin, changes=tuple(values.items()), expected_revision=practice.revision
        )


def filled(ready):
    return fill(
        ready,
        phone=PHONE,
        address=ADDRESS,
        city="Brasília",
        state="DF",
        email="interno@clinica.example",
        legal_name="Razão Interna Ltda",
    )


def another_practice(ready, name="Unidade Asa Norte", **values):
    """A second practice of A, private to the administrator: the app's pages create only the default one."""
    with as_admin(ready) as admin:
        return Practice.objects.create(
            organization_id=ready.org_a.pk,
            owner_id=admin.pk,
            visibility=Practice.Visibility.PRIVATE,
            name=name,
            timezone="America/Sao_Paulo",
            **values,
        ).pk


def reads(captured):
    return sum('FROM "med_scheduling_practice"' in item["sql"] for item in captured.captured_queries)


def foot(clinics):
    return render_to_string("med_scheduling/_clinic_contact.html", {"clinics": clinics})


def test_a_member_and_a_public_link_read_what_the_clinic_prints(ready, subtests):
    practice = filled(ready)
    with ready.as_user(ready.a.reception) as actor:
        (found,) = service().clinic_contacts(actor=actor)
    assert (found.practice_id, found.name, found.place) == (practice.sysid, "Consultório Central", PLACE)
    assert (found.phone, found.phone_url) == (STORED, "tel:6133330000")
    assert found.map_url.startswith("https://www.google.com/maps/search/?api=1&query=Consult%C3%B3rio+Central%2C+SGAS")
    assert "interno" not in repr(found) and "Razão" not in repr(found)  # Nothing of the settings.
    with ready.as_system() as actor:
        with subtests.test("the system, of a public link"):
            assert service().clinic_contacts(actor=actor) == (found,)
            assert service().clinic_contacts(actor=actor, practice_id=practice.sysid) == (found,)
        with subtests.test("a practice that does not exist"), pytest.raises(NotFound):
            service().clinic_contacts(actor=actor, practice_id=uuid4())
    with subtests.test("another organization"), ready.as_system(ready.b.organization) as actor:
        (other,) = service().clinic_contacts(actor=actor)
        assert other.practice_id != found.practice_id and other.phone == other.place == other.map_url == ""
        with pytest.raises(NotFound):
            service().clinic_contacts(actor=actor, practice_id=practice.sysid)


def test_the_external_person_reads_it_in_the_portal(ready):
    from skeleton.testing.applications import activate_app, open_app
    from tests.support import portal_scenario

    practice = filled(ready)
    open_app("med_example")
    for organization in (ready.org_a, ready.org_b):
        activate_app("med_example", organization.pk)
    scenario = portal_scenario(ready, "med_example")
    # With no patient linked and no appointment: the foot is on every page of the portal.
    with acting_external(scenario.external, ready.org_a) as actor:
        (found,) = service().clinic_contacts(actor=actor)
        assert (found.practice_id, found.phone) == (practice.sysid, STORED)
        with pytest.raises(NotFound):
            service().clinic_contacts(actor=actor, practice_id=uuid4())


def test_several_practices_are_listed_and_one_is_chosen(ready):
    filled(ready)
    second = another_practice(ready, phone="+351 21 000 0000", address="Rua Dois,\n10")
    with ready.as_system() as actor:
        with CaptureQueriesContext(connection) as captured:
            found = service().clinic_contacts(actor=actor)
        assert reads(captured) == 1  # Whatever the number of practices.
        (chosen,) = service().clinic_contacts(actor=actor, practice_id=second)
    assert [item.name for item in found] == ["Consultório Central", "Unidade Asa Norte"]  # The default one first.
    assert chosen == found[1] and (chosen.place, chosen.phone_url) == ("Rua Dois, 10", "tel:+351210000000")
    with ready.as_user(ready.a.reception) as actor:  # A member reads only the practices shared with them.
        assert [item.name for item in service().clinic_contacts(actor=actor)] == ["Consultório Central"]
        with pytest.raises(NotFound):
            service().clinic_contacts(actor=actor, practice_id=second)
        with CaptureQueriesContext(connection) as captured:
            service().clinic_contacts(actor=actor)
        assert reads(captured) == 0  # Read once in a request.
    html = foot(found)
    assert html.count("<section") == 1 and html.count("Como chegar") == 2 and "Unidade Asa Norte" in html


def test_the_clinic_without_a_practice_has_no_contact(clinic):
    with clinic.as_system() as actor:
        assert service().clinic_contacts(actor=actor) == ()
    assert foot(()).strip() == foot(None).strip() == ""


def test_the_foot_draws_only_what_the_clinic_filled(ready, subtests):
    with ready.as_system() as actor:
        nothing = service().clinic_contacts(actor=actor)
    assert nothing[0].name and foot(nothing).strip() == ""
    fill(ready, address=ADDRESS)
    with ready.as_system() as actor:
        no_phone = service().clinic_contacts(actor=actor)
    with subtests.test("an address and no phone"):
        html = foot(no_phone)
        assert ADDRESS in html and "Como chegar" in html and "tel:" not in html and "Ligar" not in html
    filled(ready)
    with ready.as_system() as actor:
        both = service().clinic_contacts(actor=actor)
    with subtests.test("both"):
        html = foot(both)
        assert "Falar com a clínica" in html and PHONE in html and 'href="tel:6133330000"' in html and PLACE in html
        assert 'rel="noopener noreferrer"' in html and "query=Consult%C3%B3rio+Central" in html
