"""The clinic's clock (#217): which zone the pages of the suite show their hours in, and the patients pages on it.

The zone is the clinic's (a registered provider: the scheduling's practice), then the organization's
default, then the instance's. Here the providers are the test's own: the patients app does not
depend on the scheduling one (the practice's provider is covered in ``tests/test_clinic_clock.py``).
"""

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from django.template import Context, Template
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from skeleton.service_api.organizations import OrganizationService

from ..extension import (
    CLINIC_TIMEZONES,
    TimelineEntry,
    isolated_registries,
    register_clinic_timezone,
    register_timeline_provider,
)
from ..service_api import ClinicTimezone, CoverageInput, PatientService, clinic_timezone, clinic_today
from .deferred import loaded
from .helpers import new_patient, setup_registry

APP_DIR = Path(__file__).resolve().parents[1]
GRANTED = datetime.now(UTC).replace(hour=10, minute=39, second=0, microsecond=0)
BOOKED = GRANTED.replace(hour=12, minute=0)
# 22:30 in São Paulo, already the next day in UTC: the hours in which the instance's date runs ahead (#386).
LATE = datetime.now(UTC).replace(hour=1, minute=30, second=0, microsecond=0)


@pytest.fixture
def ready(clinic):
    setup_registry(clinic)
    setup_registry(clinic, clinic.b)
    return clinic


@pytest.fixture
def providers():
    """The clinic-zone providers of the test alone: the practice's provider of the scheduling is left out."""
    with isolated_registries():
        CLINIC_TIMEZONES.restore({})
        yield


def zone_of(ready, side=None):
    side = side or ready.a
    with ready.as_user(side.reception, side.organization) as actor:
        return clinic_timezone(actor=actor)


def organization_zone(ready, side, zone):
    service = OrganizationService()
    with ready.as_user(side.admin, side.organization) as admin:
        current = service.settings(actor=admin)
        service.update_settings(
            actor=admin,
            display_name=current.display_name,
            default_language=current.default_language,
            default_timezone=zone,
            brand_color=current.brand_color,
            expected_revision=current.revision,
        )


def sao_paulo(*, actor):
    return "America/Sao_Paulo"


def visible(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def shown_at(html, moment):
    return re.findall(rf'<time datetime="{re.escape(moment.isoformat())}">([^<]*)</time>', html)


def page(ready, name, patient):
    client = Client()
    client.force_login(ready.a.reception)
    response = client.get(reverse(f"med_patients:{name}", args=(ready.org_a.pk, patient.sysid)))
    assert response.status_code == 200, response.status_code
    return loaded(client, response.content.decode())  # With its deferred regions (#311).


def test_every_page_runs_on_the_clinic_clock():
    source = (APP_DIR / "views.py").read_text(encoding="utf-8")
    assert "@tenant_page" not in source and source.count("@clinic_page()") >= 25


def test_the_zone_is_the_clinic_s_then_the_organization_s_then_the_instance_s(ready, providers, settings):
    settings.SKELETON_DEFAULT_TIMEZONE = ""
    assert zone_of(ready) == ClinicTimezone("UTC", "instance")
    settings.SKELETON_DEFAULT_TIMEZONE = "America/Recife"
    assert zone_of(ready) == ClinicTimezone("America/Recife", "instance")
    organization_zone(ready, ready.a, "America/Manaus")
    assert zone_of(ready) == ClinicTimezone("America/Manaus", "organization")
    register_clinic_timezone("med_patients.clinic", sao_paulo)
    assert zone_of(ready) == ClinicTimezone("America/Sao_Paulo", "clinic", "med_patients.clinic")


def test_a_provider_that_fails_or_gives_an_unknown_zone_is_skipped(ready, providers):
    def broken(*, actor):
        raise RuntimeError("down")

    organization_zone(ready, ready.a, "America/Manaus")
    register_clinic_timezone("med_patients.a_broken", broken)
    register_clinic_timezone("med_patients.b_unknown", lambda *, actor: "Mars/Olympus")
    register_clinic_timezone("med_patients.c_none", lambda *, actor: None)
    assert zone_of(ready) == ClinicTimezone("America/Manaus", "organization")
    register_clinic_timezone("med_patients.d_clinic", sao_paulo)
    assert zone_of(ready).provider == "med_patients.d_clinic"
    with pytest.raises(TypeError):
        register_clinic_timezone("med_patients.e_text", "America/Sao_Paulo")


def test_organization_b_does_not_take_the_zone_of_organization_a(ready, providers, settings):
    settings.SKELETON_DEFAULT_TIMEZONE = "UTC"
    organization_zone(ready, ready.a, "America/Manaus")
    organization_zone(ready, ready.b, "America/Noronha")
    assert zone_of(ready).name == "America/Manaus"
    assert zone_of(ready, ready.b) == ClinicTimezone("America/Noronha", "organization")
    organization_zone(ready, ready.b, "")
    assert zone_of(ready, ready.b) == ClinicTimezone("UTC", "instance")


def test_the_zone_label_names_the_zone_and_its_offset():
    template = Template("{% load med_clock %}{{ moment|zone_label }}")
    with timezone.override("America/Sao_Paulo"):
        assert template.render(Context({"moment": GRANTED})) == "America/Sao_Paulo, UTC−3"
    with timezone.override("Asia/Kolkata"):
        assert template.render(Context({"moment": GRANTED})) == "Asia/Kolkata, UTC+5:30"
    with timezone.override("UTC"):
        assert template.render(Context({"moment": GRANTED})) == "UTC"


def test_the_consent_and_the_timeline_show_the_hour_of_the_clinic(ready, providers, monkeypatch, subtests):
    def booked(*, actor, patient_id, before, limit):
        return (TimelineEntry(at=BOOKED, source="med_patients.clock", kind="appointment", title="Consulta agendada"),)

    register_clinic_timezone("med_patients.clinic", sao_paulo)
    register_timeline_provider("med_patients.clock", booked)
    patient = new_patient(ready, full_name="Maria Relógio")
    service = PatientService()
    with ready.as_user(ready.a.reception) as actor:
        monkeypatch.setattr("django.utils.timezone.now", lambda: GRANTED)
        service.grant_consent(
            actor=actor,
            patient_id=patient.sysid,
            purpose="med_patients.contact",
            collected_via="paper",
            term_version="v1",
            idempotency_key="consent",
        )
        (before,) = service.consents(actor=actor, patient_id=patient.sysid)
    assert before.granted_at == GRANTED and before.granted_at.utcoffset().total_seconds() == 0
    with subtests.test("the consent: 10:39 UTC is 07:39 at the clinic"):
        html = page(ready, "consents", patient)
        assert shown_at(html, GRANTED) and all(text.endswith("07:39") for text in shown_at(html, GRANTED))
        assert "10:39" not in visible(html)
    with subtests.test("the timeline: an appointment at 12:00 UTC is at 09:00"):
        html = page(ready, "timeline", patient)
        assert shown_at(html, BOOKED) and all(text.endswith("09:00") for text in shown_at(html, BOOKED))
        assert "12:00" not in visible(html)
    with subtests.test("negative: rendering changes no stored value"), ready.as_user(ready.a.reception) as actor:
        assert service.consents(actor=actor, patient_id=patient.sysid) == (before,)


def coverage_until(ready, patient, valid_until, name):
    with ready.as_user(ready.a.reception) as actor:
        PatientService().add_coverage(
            actor=actor,
            patient_id=patient.sysid,
            data=CoverageInput(insurer_name=name, card_number=name, is_primary=True, valid_until=valid_until),
        )


def summary_coverage(html):
    """The text of the Convênio panel of the Resumo tab, drawn by its deferred route (#311)."""
    match = re.search(r"Validade:.*?</p>", html, re.S)
    assert match, "the coverage panel did not load"
    return visible(match.group(0))


def test_the_coverage_counts_its_days_from_the_clinic_s_day_after_21h(ready, providers, monkeypatch, subtests):
    """At 22:30 in São Paulo the UTC date is already tomorrow: the deferred panel, drawn outside the
    clinic's clock, and the table both count from the clinic's day (#386)."""
    register_clinic_timezone("med_patients.clinic", sao_paulo)
    monkeypatch.setattr("django.utils.timezone.now", lambda: LATE)
    with ready.as_user(ready.a.reception) as actor:
        today = clinic_today(actor=actor)
    assert today == LATE.date() - timedelta(days=1) != timezone.localdate()
    soon, due, past = (new_patient(ready, full_name=name) for name in ("Ana Prazo", "Bia Prazo", "Cid Prazo"))
    coverage_until(ready, soon, today + timedelta(days=10), "Plano Dez")
    coverage_until(ready, due, today, "Plano Hoje")
    coverage_until(ready, past, today - timedelta(days=1), "Plano Ontem")
    with subtests.test("the Resumo panel: ten days, not nine"):
        assert "Vence em 10 dias" in summary_coverage(page(ready, "detail", soon))
    with subtests.test("the Resumo panel: today is today, not past"):
        text = summary_coverage(page(ready, "detail", due))
        assert "Vence hoje" in text and "Vencido" not in text
    with subtests.test("negative: yesterday on the clinic's day is past"):
        text = summary_coverage(page(ready, "detail", past))
        assert "Vencido" in text and "Vence" not in text.replace("Vencido", "")
    with subtests.test("the coverages table counts the same"):
        assert "Vence em 10 dias" in visible(page(ready, "coverages", soon))
        assert "Vence hoje" in visible(page(ready, "coverages", due))
