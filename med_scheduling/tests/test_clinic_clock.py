"""The practice gives the clinic's clock of the whole suite (#217): the provider this app registers in the patients app."""

from datetime import UTC, date, datetime
from unittest import mock

import pytest

from applications.med_patients.service_api import ClinicTimezone, clinic_timezone, clinic_today

from ..service_api import SchedulingService
from .booking import prepare, setup_patients, setup_practice


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


def zone_of(clinic, side, user=None):
    with clinic.as_user(user or side.finance, side.organization) as actor:
        return clinic_timezone(actor=actor)


def move_practice(clinic, side, zone):
    service = SchedulingService()
    with clinic.as_user(side.admin, side.organization) as admin:
        practice = service.practice(actor=admin)
        service.update_practice(actor=admin, changes=(("timezone", zone),), expected_revision=practice.revision)


def test_the_clinic_clock_is_the_practice_s(ready):
    assert zone_of(ready, ready.a) == ClinicTimezone("America/Sao_Paulo", "clinic", "med_scheduling.practice")
    move_practice(ready, ready.a, "America/Manaus")
    assert zone_of(ready, ready.a).name == "America/Manaus"
    assert zone_of(ready, ready.a, ready.a.reception).name == "America/Manaus"


def test_organization_b_keeps_its_own_practice_s_zone(ready):
    move_practice(ready, ready.a, "America/Manaus")
    move_practice(ready, ready.b, "America/Rio_Branco")
    assert zone_of(ready, ready.a).name == "America/Manaus"
    assert zone_of(ready, ready.b) == ClinicTimezone("America/Rio_Branco", "clinic", "med_scheduling.practice")


def test_without_a_practice_or_the_app_the_clock_falls_back(clinic, settings):
    settings.SKELETON_DEFAULT_TIMEZONE = "America/Recife"
    assert zone_of(clinic, clinic.a) == ClinicTimezone("America/Recife", "instance")
    prepare(clinic)
    assert zone_of(clinic, clinic.a).source == "clinic"
    with clinic.app_disabled("med_scheduling"):
        assert zone_of(clinic, clinic.a) == ClinicTimezone("America/Recife", "instance")


def test_a_job_has_the_practice_s_zone_with_no_actor(clinic, settings):
    """A job, a consumer and a public link run with no actor, in the organization's context (#473)."""
    settings.SKELETON_DEFAULT_TIMEZONE = "UTC"
    prepare(clinic)
    move_practice(clinic, clinic.a, "America/Manaus")
    with clinic.as_system():
        assert clinic_timezone(actor=None) == ClinicTimezone("America/Manaus", "clinic", "med_scheduling.practice")
        with mock.patch("django.utils.timezone.now", return_value=datetime(2027, 1, 1, 2, tzinfo=UTC)):
            assert clinic_today(actor=None) == date(2026, 12, 31)


def test_a_job_of_an_organization_with_no_practice_does_not_take_another_s_zone(clinic, settings):
    settings.SKELETON_DEFAULT_TIMEZONE = "America/Recife"
    for side in (clinic.a, clinic.b):
        setup_patients(clinic, side)
    setup_practice(clinic, clinic.a, managers=("reception",))
    move_practice(clinic, clinic.a, "America/Manaus")
    with clinic.as_system(clinic.org_b):
        assert clinic_timezone(actor=None) == ClinicTimezone("America/Recife", "instance")


def test_the_zone_and_the_practice_are_read_again_after_a_write_in_the_same_request(ready):
    """#283: the clinic's zone and the practice are kept for the request, until a write in it."""
    service = SchedulingService()
    with ready.as_user(ready.a.admin) as admin:
        practice = service.practice(actor=admin)
        assert clinic_timezone(actor=admin).name == "America/Sao_Paulo"
        assert service.practice(actor=admin) == practice
        service.update_practice(
            actor=admin, changes=(("timezone", "America/Manaus"),), expected_revision=practice.revision
        )
        assert clinic_timezone(actor=admin).name == "America/Manaus"
        assert service.practice(actor=admin).revision > practice.revision
