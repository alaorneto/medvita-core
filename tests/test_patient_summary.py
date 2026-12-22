"""The patient opens on "Resumo" (#136): the panels each app registers, by role, organization and activation,
and the one patient header of the four apps."""

import re
from datetime import UTC, datetime, time, timedelta
from unittest import mock

import pytest
from django.test import Client
from django.urls import reverse

from applications.med_finance.service_api import ChargeItemInput, FinanceService
from applications.med_patients.service_api import CoverageInput, PatientService
from applications.med_patients.tests.deferred import loaded
from applications.med_records.service_api import RecordsService
from applications.med_scheduling.service_api import SchedulingService
from skeleton.service_api import NotFound

from .journey import monday_at, new_patient, set_up

ALLERGY = "Dipirona Sódica"
MEDICATION = "Losartana Potássica"


class Ready:
    """The clinic fixture plus what the test prepared, forwarding everything else."""

    def __init__(self, clinic, **prepared):
        self._clinic = clinic
        self.__dict__.update(prepared)

    def __getattr__(self, name):
        return getattr(self._clinic, name)


# The decorative icons before a label (#144) are left out of markup comparisons.
ICON = re.compile(r"<svg\b[^>]*>.*?</svg>", re.S)


def without_icons(html):
    return ICON.sub("", html)


@pytest.fixture
def ready(clinic):
    a = set_up(clinic, clinic.a)
    set_up(clinic, clinic.b)
    # Two months past the tenth birthday: "10 anos" whatever the timezone a page uses (UTC or the clinic's).
    today = clinic.today()  # The clinic's day (#217), the one the panels count from.
    born = today.replace(year=today.year - 10, day=1) - timedelta(days=60)
    patient = new_patient(clinic, clinic.a, full_name="Paciente do Resumo", birth_date=born, sex="female")
    with clinic.as_user(clinic.a.reception) as actor:
        appointment = SchedulingService().book(
            actor=actor,
            schedule_id=a.schedule.sysid,
            patient_id=patient.sysid,
            appointment_type_id=a.kind.sysid,
            starts_at=monday_at(9),
            idempotency_key="book",
        )
        FinanceService().create_charge(
            actor=actor, patient_id=patient.sysid, items=(ChargeItemInput(code="C1"),), idempotency_key="charge"
        )
        PatientService().add_coverage(
            actor=actor,
            patient_id=patient.sysid,
            data=CoverageInput(
                insurer_name="Plano Resumo",
                card_number="4321",
                is_primary=True,
                valid_until=today + timedelta(days=10),
            ),
        )
    with clinic.as_user(clinic.a.doctor) as doctor:
        chart = RecordsService().open_chart(actor=doctor, patient_id=patient.sysid)
        RecordsService().add_allergy(
            actor=doctor, chart_id=chart.sysid, substance=ALLERGY, severity="severe", idempotency_key="allergy"
        )
        RecordsService().add_medication(actor=doctor, chart_id=chart.sysid, name=MEDICATION, idempotency_key="med")
    return Ready(clinic, patient=patient, appointment=appointment, chart=chart)


def page(user, address):
    """The page as the person sees it, with its deferred panels loaded (#311)."""
    client = Client()
    client.force_login(user)
    response = client.get(address)
    if response.status_code == 200:
        response.content = loaded(client, response.content.decode()).encode()
    return response


def summary_url(clinic, organization=None):
    return reverse("med_patients:detail", args=((organization or clinic.org_a).pk, clinic.patient.sysid))


def panels(html):
    return re.findall(r'data-panel="([a-z_.]+)"', html)


def panel_codes(clinic, user, organization=None):
    with clinic.as_user(user, organization) as actor:
        return [row.code for row in PatientService().summary_panels(actor=actor, patient_id=clinic.patient.sysid)]


def test_the_patient_opens_on_the_summary_with_the_panels_of_each_role(ready, subtests):
    with subtests.test("reception: the next appointment, the contact, the money and the coverage; no allergies"):
        response = page(ready.a.reception, summary_url(ready))
        html = without_icons(response.content.decode())
        assert response.status_code == 200
        current = re.search(r'<a href="([^"]+)" aria-current="page">([^<]+)</a>', html)
        assert current.group(2) == "Resumo" and current.group(1) == summary_url(ready)
        assert panels(html) == [
            "med_scheduling.appointments",
            "med_patients.contact",
            "med_scheduling.history",
            "med_finance.balance",
            "med_patients.coverage",
        ]
        assert ready.appointment.code not in html  # The panel links the appointment by its date, not its code.
        assert reverse("med_scheduling:appointment", args=(ready.org_a.pk, ready.appointment.sysid)) in html
        assert "Marcar consulta" in html and "Nova conta" in html and "Falta pagar" in html
        # #461: the next appointment is changed from here.
        for name in ("med_scheduling:reschedule", "med_scheduling:cancel"):
            assert reverse(name, args=(ready.org_a.pk, ready.appointment.sysid)) in html
        assert "Abrir o prontuário" not in html
        assert "R$" in html and "Plano Resumo" in html and "Vence em 10 dias" in html
        assert ALLERGY not in html and MEDICATION not in html and "Alergias" not in html
    with subtests.test("doctor: the allergies first, then the appointments; no balance"):
        html = without_icons(page(ready.a.doctor, summary_url(ready)).content.decode())
        assert panels(html) == [
            "med_records.allergies",
            "med_scheduling.appointments",
            "med_patients.contact",
            "med_scheduling.history",
            "med_patients.coverage",
        ]
        assert ALLERGY in html and "Alergia grave" in html and MEDICATION in html
        assert "Nova conta" not in html and "Falta pagar" not in html and "Abrir o prontuário" in html
    with subtests.test("finance: balance and coverage; no schedule, no chart"):
        assert panel_codes(ready, ready.a.finance) == [
            "med_patients.contact",
            "med_finance.balance",
            "med_patients.coverage",
        ]
    with subtests.test("admin reads everything but the chart (#218)"):
        assert panel_codes(ready, ready.a.admin) == [
            "med_scheduling.appointments",
            "med_patients.contact",
            "med_scheduling.history",
            "med_finance.balance",
            "med_patients.coverage",
        ]


def test_the_coverage_counts_on_the_clinic_s_calendar_late_in_the_evening(ready, subtests):
    """At 22h in São Paulo the instance's date (UTC) is already tomorrow: the Resumo panel, the coverages
    table and the warning of a past validity all count from the clinic's day, the practice's (#217, #399)."""
    zone = ready.zone()
    with ready.as_user(ready.a.reception) as actor:
        (coverage,) = PatientService().coverages(actor=actor, patient_id=ready.patient.sysid)
    day = coverage.valid_until - timedelta(days=10)  # The clinic's day the fixture counted from.
    late = datetime.combine(day, time(22), tzinfo=zone)
    coverages_url = reverse("med_patients:coverages", args=(ready.org_a.pk, ready.patient.sysid))
    new_url = reverse("med_patients:coverage-new", args=(ready.org_a.pk, ready.patient.sysid))
    reception = Client()
    reception.force_login(ready.a.reception)
    with mock.patch("django.utils.timezone.now", return_value=late):
        assert ready.today() == day and late.astimezone(UTC).date() == day + timedelta(days=1)  # The hours of #399.
        with subtests.test("the Resumo panel: ten days, not nine"):
            assert "Vence em 10 dias" in without_icons(page(ready.a.reception, summary_url(ready)).content.decode())
        with subtests.test("the coverages table: ten days, not nine"):
            assert "Vence em 10 dias" in without_icons(page(ready.a.reception, coverages_url).content.decode())
        with subtests.test("a validity of today on the clinic's day is not past"):
            fields = {"insurer_name": "Plano Hoje", "card_number": "1", "valid_until": day.isoformat()}
            html = reception.post(new_url, fields, follow=True).content.decode()
            assert "Convênio incluído." in html and "já passou" not in html and "Vence hoje" in html
        with subtests.test("negative: yesterday on the clinic's day is past"):
            yesterday = (day - timedelta(days=1)).isoformat()
            fields = {"insurer_name": "Plano Ontem", "card_number": "2", "valid_until": yesterday}
            html = reception.post(new_url, fields, follow=True).content.decode()
            assert "Convênio incluído." in html and "já passou" in html and "Vencido" in html


def test_organization_b_sees_nothing_of_a(ready, subtests):
    for role in ("reception", "doctor", "finance", "admin"):
        user = getattr(ready.b, role)
        with subtests.test(role=role):
            assert page(user, summary_url(ready, ready.org_b)).status_code == 404
            with ready.as_user(user, ready.org_b) as actor, pytest.raises(NotFound):
                PatientService().summary_panels(actor=actor, patient_id=ready.patient.sysid)
    other = new_patient(ready, ready.b, full_name="Paciente de B")
    html = without_icons(
        page(ready.b.doctor, reverse("med_patients:detail", args=(ready.org_b.pk, other.sysid))).content.decode()
    )
    assert ALLERGY not in html and "Plano Resumo" not in html and ready.appointment.code not in html
    assert "Sem alergias registradas" not in html  # B's patient has no chart: the panel says so, it reads nothing of A.
    assert "ainda não tem prontuário" in html


def test_the_summary_closes_with_the_suite(ready):
    # The four apps go off together (skeleton#1150): the summary goes with them, not panel by panel.
    with ready.app_disabled("med_finance"):
        assert page(ready.a.reception, summary_url(ready)).status_code != 200
    assert page(ready.a.reception, summary_url(ready)).status_code == 200


def test_tabs_go_by_use(ready):
    with ready.as_user(ready.a.admin) as actor:
        tabs = [tab.code for tab in PatientService().page_tabs(actor=actor, patient_id=ready.patient.sysid)]
    # The administrator reads no chart without a grant (#218): no "Prontuário".
    assert tabs == [
        "summary",
        "med_scheduling.appointments",
        "med_finance.account",
        "registration",
    ]
    with ready.as_user(ready.a.doctor) as actor:
        tabs = [tab.code for tab in PatientService().page_tabs(actor=actor, patient_id=ready.patient.sysid)]
    # #464: the exams are a view of "Prontuário", not a tab of the patient.
    assert tabs == ["summary", "med_scheduling.appointments", "med_records.chart", "registration"]


def test_the_registration_pages_mark_cadastro_and_show_their_sub_tabs(ready, subtests):
    """#149: Responsáveis, Convênios and Consentimentos live under Cadastro, so no tab is pushed off."""
    org, patient = ready.org_a.pk, ready.patient.sysid
    names = {
        "registration": "Dados pessoais",
        "guardians": "Responsáveis",
        "coverages": "Convênios",
        "consents": "Consentimentos",
        "privacy": "Privacidade",
    }
    for name, label in names.items():
        with subtests.test(page=name):
            html = without_icons(
                page(ready.a.admin, reverse(f"med_patients:{name}", args=(org, patient))).content.decode()
            )
            main = re.search(r'<nav class="link-tabs" aria-label="Seções do paciente">(.*?)</nav>', html, re.S).group(1)
            assert re.findall(r'aria-current="page">([^<]+)</a>', main) == ["Cadastro"]
            assert len(re.findall(r"<a ", main)) == 4  # No chart tabs (#218); the views are not tabs (#461).
            # The pages under Cadastro are a segmented control (#321), plain labels.
            sub = re.search(r'<nav class="segmented patient-subtabs"[^>]*>(.*?)</nav>', html, re.S).group(1)
            assert re.findall(r'aria-current="page">([^<]+)</a>', sub) == [label]
            assert re.findall(r">([^<>]+)</a>", sub) == list(names.values())
    with subtests.test("who does not manage the access has no Privacidade"):
        html = without_icons(
            page(ready.a.reception, reverse("med_patients:registration", args=(org, patient))).content.decode()
        )
        assert "Consentimentos</a>" in html and "Privacidade</a>" not in html
        privacy = page(ready.a.reception, reverse("med_patients:privacy", args=(org, patient)))
        assert privacy.status_code == 404
    with subtests.test("the timeline is a view of Resumo (#461)"):
        for name, label in (("detail", "Resumo"), ("timeline", "Linha do tempo")):
            html = without_icons(
                page(ready.a.reception, reverse(f"med_patients:{name}", args=(org, patient))).content.decode()
            )
            main = re.search(r'<nav class="link-tabs" aria-label="Seções do paciente">(.*?)</nav>', html, re.S).group(1)
            assert re.findall(r'aria-current="page">([^<]+)</a>', main) == ["Resumo"]
            sub = re.search(r'<nav class="segmented patient-subtabs"[^>]*>(.*?)</nav>', html, re.S).group(1)
            assert re.findall(r'aria-current="page">([^<]+)</a>', sub) == [label]
            assert re.findall(r">([^<>]+)</a>", sub) == ["Resumo", "Linha do tempo"]


def test_the_four_apps_show_the_same_patient_header(ready, subtests):
    org, patient = ready.org_a.pk, ready.patient.sysid
    pages = {
        "med_patients": (ready.a.reception, reverse("med_patients:detail", args=(org, patient))),
        "med_scheduling": (ready.a.reception, reverse("med_scheduling:patient_section", args=(org, patient))),
        "med_records": (ready.a.doctor, reverse("med_records:patient_section", args=(org, patient))),
        "med_finance": (ready.a.reception, reverse("med_finance:patient_section", args=(org, patient))),
    }
    headers = {}
    for app, (user, address) in pages.items():
        with subtests.test(app):
            response = page(user, address)
            assert response.status_code == 200
            html = without_icons(response.content.decode())
            header = re.search(r'<div class="page-header">.*?<nav class="link-tabs"', html, re.S).group(0)
            assert "<h1>Paciente do Resumo</h1>" in header and ready.patient.code in header
            assert "10 anos" in header and "Ativo" in header
            assert "Menor sem responsável legal cadastrado" in header  # The LGPD and minor warnings, in every app.
            # The way back is a breadcrumb above the name (#321); the same in every app.
            headers[app] = re.search(r'<nav class="breadcrumbs patient-breadcrumbs".*?</h1>', header, re.S).group(0)
    assert len(set(headers.values())) == 1


def test_every_patient_tab_and_panel_title_shows_the_icon_of_its_concept(ready):
    """#144: the icon sits before the label, decorative, and the label is still there."""
    html = page(ready.a.doctor, summary_url(ready)).content.decode()
    nav = re.search(r'<nav class="link-tabs" aria-label="Seções do paciente">(.*?)</nav>', html, re.S).group(1)
    tabs = re.findall(r"<a [^>]*>(.*?)</a>", nav, re.S)
    assert len(tabs) >= 4
    assert all(re.match(r'<svg aria-hidden="true"[^>]*>.*</svg>[^<\s]', tab, re.S) for tab in tabs), tabs
    titles = re.findall(r'<h2 [^>]*class="section-heading patient-summary-heading">(.*?)</h2>', html, re.S)
    assert titles and all(title.startswith('<svg aria-hidden="true"') for title in titles)


def test_the_summary_and_the_timeline_open_before_their_content(ready, monkeypatch, subtests):
    """#311: the first answer draws the header and a region per panel; the panels and the entries come after."""
    from django.urls import reverse as named

    calls = []
    original = PatientService.timeline

    def counted(self, **values):
        calls.append(values["patient_id"])
        return original(self, **values)

    monkeypatch.setattr(PatientService, "timeline", counted)
    client = Client()
    client.force_login(ready.a.reception)
    with subtests.test("the summary: a region per panel, none of their content"):
        first = without_icons(client.get(summary_url(ready)).content.decode())
        assert len(panels(first)) == 5  # The contact is this app's own and comes with the page.
        assert first.count("data-deferred-frame") == 4 and first.count('class="deferred-region"') == 4
        assert "Plano Resumo" not in first and "Remarcar" not in first and "R$" not in first
        assert "Não foi possível carregar esta parte da página." in first  # The failure state waits in the page.
        full = without_icons(loaded(client, first))
        assert "Plano Resumo" in full and "Remarcar" in full and "R$" in full
    timeline = named("med_patients:timeline", args=(ready.org_a.pk, ready.patient.sysid))
    entries = named("med_patients:timeline-entries", args=(ready.org_a.pk, ready.patient.sysid))
    with subtests.test("the timeline: the region, not the entries"):
        first = client.get(timeline).content.decode()
        assert calls == [] and entries in first and "Consulta agendada" not in first
        assert "Consulta agendada" in loaded(client, first) and calls == [ready.patient.sysid]
    with subtests.test("the entries without JavaScript: inside the shell, with the way back"):
        plain = client.get(entries)
        assert plain.status_code == 200 and "Consulta agendada" in plain.content.decode()
        assert timeline in plain.content.decode() and "X-Skeleton-Fragment" not in plain
    with subtests.test("an invalid cursor is refused by the region, the tab still opens"):
        assert client.get(timeline, {"cursor": "nope"}).status_code == 200
        assert client.get(entries, {"cursor": "nope"}, headers={"X-Skeleton-Fragment": "1"}).status_code == 400


def test_the_deferred_parts_check_everything_again(ready, subtests):
    """#311, negative: a region is a request of its own; a patient one does not read answers as a missing one."""
    from urllib.parse import urlencode
    from uuid import uuid4

    from django.urls import reverse as named

    def region_urls(user):
        client = Client()
        client.force_login(user)
        html = client.get(summary_url(ready)).content.decode()
        return [url.replace("&amp;", "&") for url in re.findall(r'data-deferred-url="([^"]+)"', html)]

    panel_urls = region_urls(ready.a.reception)
    fragment = {"X-Skeleton-Fragment": "1"}
    with subtests.test("organization B asks for A's patient: 404, as for a patient that does not exist"):
        b = Client()
        b.force_login(ready.b.reception)
        address = named("med_patients:timeline-entries", args=(ready.org_b.pk, ready.patient.sysid))
        assert b.get(address, headers=fragment).status_code == 404
        for url in panel_urls:
            foreign = url.replace(str(ready.org_a.pk), str(ready.org_b.pk))
            assert b.get(foreign, headers=fragment).status_code == 404
    with subtests.test("a patient that does not exist: 404 from every region"):
        reception = Client()
        reception.force_login(ready.a.reception)
        for url in panel_urls:
            missing = url.replace(str(ready.patient.sysid), str(uuid4()))
            assert reception.get(missing, headers=fragment).status_code == 404
        address = named("med_patients:timeline-entries", args=(ready.org_a.pk, uuid4()))
        assert reception.get(address, headers=fragment).status_code == 404
    with subtests.test("a panel the person does not see answers like an unknown one"):
        finance = Client()
        finance.force_login(ready.a.finance)
        appointments = next(url for url in panel_urls if "med_scheduling.appointments" in url)
        assert finance.get(appointments, headers=fragment).status_code == 404
    with subtests.test("with the suite off, no panel answers"):
        reception = Client()
        reception.force_login(ready.a.reception)
        with ready.app_disabled("med_finance"):
            for url in panel_urls:
                assert reception.get(url, headers=fragment).status_code != 200
        query = urlencode({"patient_id": ready.patient.sysid})
        assert query in panel_urls[0]
