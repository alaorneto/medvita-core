"""The clinic setup assistant (#219, #242): mandatory steps, in order, ending with a clinic that books and receives.

The steps are pages of the app that owns each one; a step opens only after the ones before it (any
other is sent to the first pending one), each has one form, and sending it goes on to the assistant,
which opens the next pending step. Once every step is done, the assistant says the clinic is ready,
with the way into the routine, and the reception books the first consultation and receives it at
the desk without any other configuration. The card on the organization's home shows the current
step for whom manages the access; a done step shows what it created, never the empty form again.
"""

from unittest import mock

import pytest
from django import forms
from django.test import Client
from django.urls import reverse

from applications.med_finance.service_api import FinanceService
from applications.med_patients.service_api import PatientService
from applications.med_records.service_api import RecordsService
from applications.med_scheduling.service_api import SchedulingService
from applications.med_scheduling.tests.helpers import on_the_day

from .journey import monday_at, new_patient, set_up

STEPS = (
    ("med_patients:setup-team", "Equipe"),
    ("med_patients:setup", "Cadastro de pacientes"),
    ("med_scheduling:setup", "Consultório"),
    ("med_scheduling:setup-professionals", "Profissionais"),
    ("med_scheduling:setup-types", "Tipos de atendimento"),
    ("med_scheduling:setup-schedules", "Agendas e horários"),
    ("med_records:setup", "Prontuário"),
    ("med_finance:setup", "Caixa"),
    ("med_finance:setup_prices", "Preços"),
    ("med_finance:payables_setup", "Contas a pagar"),
)


def area_tabs(html):
    """The row of the area "Dados da clínica" (#475), which the assistant opens; empty when it is not there."""
    return html.partition('<nav class="link-tabs" aria-label="Dados da clínica">')[2].partition("</nav>")[0]


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def home(clinic, user, organization=None):
    """The home as ``user`` opens it: the next step of the setup comes with the page (#460)."""
    organization = organization or clinic.org_a
    response = client_for(user).get(reverse("web:dashboard", kwargs={"organization_id": organization.pk}))
    assert response.status_code == 200
    return response.content.decode()


def send(client, url, chosen=None):
    """Post the step's form as it comes, with ``chosen`` (by field name) on top.

    A required choice that comes empty gets its first option, the way a person picks one.
    """
    page = client.get(url)
    assert page.status_code == 200, (url, page.status_code)
    form = page.context["form"]
    data = {}
    for name, field in form.fields.items():
        bound = form[name]
        value = (chosen or {}).get(name, bound.value())
        if value in (None, "", []) and field.required and isinstance(field, forms.ChoiceField):
            value = next(str(key) for key, _label in field.choices if key not in ("", None))
        if value not in (None, ""):
            data[bound.html_name] = value
    if page.context.get("idempotency_key"):
        data["idempotency_key"] = page.context["idempotency_key"]
    return client.post(url, data)


def test_the_steps_come_in_order_and_an_early_page_leads_to_the_first_pending(clinic):
    with clinic.as_user(clinic.a.admin) as admin:
        flow = PatientService().setup_flow(actor=admin)
    assert [(step.url_name, step.label) for step in flow.steps] == list(STEPS)
    # In the clinic fixture the doctor is already in the clinical profile groups, so Equipe is done.
    assert flow.steps[0].done and flow.pending.number == 2 and not any(step.done for step in flow.steps[1:])
    admin = client_for(clinic.a.admin)
    first_pending = reverse(STEPS[1][0], args=(clinic.org_a.pk,))
    assistant = reverse("med_patients:clinic_setup", args=(clinic.org_a.pk,))
    assert admin.get(assistant)["Location"] == first_pending
    for page, _label in STEPS[2:]:
        response = admin.get(reverse(page, args=(clinic.org_a.pk,)))
        assert response.status_code == 302 and response["Location"] == first_pending, page
        followed = admin.get(reverse(page, args=(clinic.org_a.pk,)), follow=True).content.decode()
        assert "Conclua primeiro o passo" in followed, page


def test_team_step_blocks_until_someone_is_in_a_clinical_group(clinic):
    from skeleton.access.models import AccessGroup
    from skeleton.access.services import add_group_member
    from skeleton.system.suites import configure_suite, suite_state
    from skeleton.tenancy.models import Membership
    from skeleton.testing.people import make_organization, make_person
    from skeleton.testing.service_api import acting_as

    owner = make_person(email="solo-admin@clinic.example.test")
    organization = make_organization(owner=owner, slug="solo-setup", name="Clínica Solo")
    with acting_as(owner, organization, source="test:setup") as actor:
        # The four apps form the suite: they come on together (skeleton#1150).
        configure_suite(
            "io.medvita.core", user=actor, enabled=True, revision=suite_state("io.medvita.core")["revision"]
        )
        before = PatientService().setup_flow(actor=actor)
    assert before.pending.code == "med_patients.team" and before.pending.number == 1
    admin = client_for(owner)
    team_url = reverse("med_patients:setup-team", args=(organization.pk,))
    assert admin.get(reverse("med_patients:clinic_setup", args=(organization.pk,)))["Location"] == team_url
    blocked = admin.get(reverse("med_patients:setup", args=(organization.pk,)))
    assert blocked.status_code == 302 and blocked["Location"] == team_url
    team_html = admin.get(team_url).content.decode()
    assert f"Passo 1 de {len(STEPS)}" in team_html and "Ninguém ainda" in team_html and "Falta uma pessoa" in team_html
    with acting_as(owner, organization, source="test:setup") as actor:
        group = AccessGroup.objects.get(profile_id="med_patients.physician")
        membership = Membership.objects.get(user=owner, is_active=True)
        add_group_member(user=actor, data={"group": group, "membership": membership})
        after = PatientService().setup_flow(actor=actor)
    assert after.steps[0].done and after.pending.code == "med_patients.registry"
    assert "Continuar" in admin.get(team_url).content.decode()


def test_the_assistant_ends_with_a_clinic_that_books_and_receives(clinic):
    side = clinic.a
    admin = client_for(side.admin)
    assistant = reverse("med_patients:clinic_setup", args=(side.pk,))
    patients = reverse("med_patients:settings", args=(side.pk,))
    chosen = {
        "med_scheduling:setup-professionals": {"display_name": "Dra. Nina", "member": str(side.doctor.pk)},
        "med_scheduling:setup-schedules": {"start_1": "08:00", "end_1": "12:00"},
        "med_records:setup": {"mode": "shared"},
        "med_finance:setup_prices": {"price_0": "250,00"},
    }
    team_html = admin.get(reverse(STEPS[0][0], args=(side.pk,))).content.decode()
    assert f"Passo 1 de {len(STEPS)}" in team_html and "Continuar" in team_html
    for number, (page, _label) in enumerate(STEPS[1:], start=2):
        url = reverse(page, args=(side.pk,))
        assert admin.get(assistant)["Location"] == url, page
        html = admin.get(url).content.decode()
        assert f"Passo {number} de {len(STEPS)}" in html, page
        assert '<nav id="org-sidebar" aria-label="Configuração"' in html, page
        # The way into the settings of the patients, also while a step of another app is pending.
        assert f'href="{assistant}" aria-current="page"' in area_tabs(html) and patients in area_tabs(html), page
        response = send(admin, url, chosen.get(page))
        assert response.status_code == 302, (page, response.status_code)
        # A step of a list (professionals, types, schedules) stays on its page with "Continuar".
        assert response["Location"] in (assistant, url), page
        done = admin.get(url).content.decode()
        assert "Continuar" in done, page
    ready = admin.get(assistant)
    html = ready.content.decode()
    assert ready.status_code == 200 and "Clínica pronta para usar" in html
    assert f'href="{assistant}" aria-current="page"' in area_tabs(html) and patients in area_tabs(html)
    assert reverse("med_scheduling:book", args=(side.pk,)) in html
    assert reverse("med_patients:settings-import-new", args=(side.pk,)) in html
    assert f"Os {len(STEPS)} passos estão feitos" in html and "Ligue quando quiser" not in html
    with clinic.as_user(side.admin) as actor:
        assert not PatientService().setup_progress(actor=actor).pending

    # The reception books the first consultation, the patient arrives and pays at the desk.
    patient = new_patient(clinic, side, full_name="Primeira Paciente")
    scheduling, finance = SchedulingService(), FinanceService()
    with clinic.as_user(side.reception) as actor:
        (schedule,) = scheduling.schedules(actor=actor)
        (kind,) = scheduling.appointment_types(actor=actor)
        assert schedule.writable and kind.billing_code == "consulta"
        booked = scheduling.book(
            actor=actor,
            schedule_id=schedule.sysid,
            patient_id=patient.sysid,
            appointment_type_id=kind.sysid,
            starts_at=monday_at(9),
            idempotency_key="first",
        )
        with on_the_day(monday_at(8, 55)):
            scheduling.check_in(actor=actor, appointment_id=booked.sysid, expected_revision=booked.revision)
            finance.open_session(actor=actor, opening_amount=0, idempotency_key="open")
            charge = finance.charge_for_appointment(
                actor=actor, appointment_id=booked.sysid, idempotency_key="collect"
            ).charge
            assert charge.total == 25000
            finance.register_payment(
                actor=actor,
                charge_id=charge.sysid,
                method="pix",
                amount=25000,
                expected_revision=charge.revision,
                idempotency_key="pix",
            )
            assert finance.charge(actor=actor, charge_id=charge.sysid).charge.status == "paid"


def test_the_prices_step_asks_one_amount_per_unpriced_code(clinic):
    side = clinic.a
    set_up(clinic, side)
    with clinic.as_user(side.admin) as actor:
        SchedulingService().add_appointment_type(
            actor=actor, code="retorno", name="Retorno", billing_code="R1", idempotency_key="return"
        )
        assert PatientService().setup_flow(actor=actor).pending.url_name == "med_finance:setup_prices"
    admin = client_for(side.admin)
    url = reverse("med_finance:setup_prices", args=(side.pk,))
    form = admin.get(url).context["form"]
    assert [field.label for field in form.fields.values()] == ["Retorno"]
    refused = admin.post(url, {"price_0": ""})
    assert refused.status_code == 400
    response = admin.post(url, {"price_0": "120,00"})
    assert response.status_code == 302
    with clinic.as_user(side.finance) as actor:
        assert FinanceService().price_for(actor=actor, code="R1").amount == 12000
    page = admin.get(url)
    assert page.status_code == 200 and "Todos os tipos têm preço" in page.content.decode()


def test_the_assistant_is_only_for_who_manages_the_access(clinic):
    for user in (clinic.a.reception, clinic.a.doctor, clinic.a.finance, clinic.b.admin):
        client = client_for(user)
        for page, _label in (("med_patients:clinic_setup", ""), *STEPS):
            assert client.get(reverse(page, args=(clinic.org_a.pk,))).status_code in (403, 404), (user.email, page)


def test_the_home_card_shows_the_current_step_for_the_administrator_only(clinic, subtests):
    html = home(clinic, clinic.a.admin)
    assert f"Configuração da clínica · passo 2 de {len(STEPS)}" in html
    assert "Próximo passo: Cadastro de pacientes" in html and "Continuar" in html
    assert reverse("med_patients:clinic_setup", args=(clinic.org_a.pk,)) in html
    for role in ("reception", "doctor", "finance"):
        with subtests.test(role=role):
            assert "Configuração da clínica" not in home(clinic, getattr(clinic.a, role))
    set_up(clinic, clinic.a)
    # Nothing pending: the highlight leaves the home instead of saying that it is done.
    assert "Próximo passo" not in home(clinic, clinic.a.admin)
    # Organization B's administrator counts B's steps, none of A's.
    assert f"passo 2 de {len(STEPS)}" in home(clinic, clinic.b.admin, clinic.org_b)


def test_the_list_reminds_the_medvita_brand_until_it_shows(clinic):
    set_up(clinic, clinic.a)
    admin = client_for(clinic.a.admin)
    steps = reverse("med_patients:clinic_setup", args=(clinic.org_a.pk,))
    html = admin.get(steps).content.decode()
    assert "Ativar a marca Medvita" in html and reverse("platform:appearance") in html
    from skeleton.web import instance_brand

    original = instance_brand.instance_brand

    def medvita(appearance, *, safe=False):
        return {**original(appearance, safe=safe), "name": "Medvita"}

    with mock.patch.object(instance_brand, "instance_brand", medvita):
        assert "Ativar a marca Medvita" not in admin.get(steps).content.decode()


def test_a_done_step_shows_what_it_created(clinic):
    set_up(clinic, clinic.a)
    admin = client_for(clinic.a.admin)
    for page, expected in (
        ("med_patients:setup", "O cadastro está criado."),
        ("med_scheduling:setup", "O consultório está criado."),
        ("med_records:setup", "O prontuário está criado."),
        ("med_finance:setup", "O caixa está criado."),
        ("med_finance:setup_prices", "Todos os tipos têm preço"),
        ("med_finance:payables_setup", "As contas a pagar estão configuradas."),
    ):
        response = admin.get(reverse(page, args=(clinic.org_a.pk,)))
        html = response.content.decode()
        assert response.status_code == 200 and expected in html and "Salvar e continuar" not in html, page


def test_the_management_pages_rename_and_stay_closed_to_others(clinic):
    set_up(clinic, clinic.a)
    admin = client_for(clinic.a.admin)
    archives = reverse("med_records:settings_archives", args=(clinic.org_a.pk,))
    desks = reverse("med_finance:settings_desks", args=(clinic.org_a.pk,))
    with clinic.as_user(clinic.a.admin) as actor:
        (archive,) = RecordsService().managed_archives(actor=actor)
        (desk,) = FinanceService().managed_desks(actor=actor)
    # The archive is renamed on its own page (#240).
    renamed = reverse("med_records:settings_archive", args=(clinic.org_a.pk, archive.sysid))
    response = admin.post(renamed, {"name": "Prontuário Clínica Vida", "expected_revision": archive.revision})
    assert response.status_code == 302 and "Prontuário Clínica Vida" in admin.get(archives).content.decode()
    # The desk is renamed on its own page (#239).
    rename = reverse("med_finance:settings_desk", args=(clinic.org_a.pk, desk.sysid))
    response = admin.post(rename, {"name": "Caixa principal", "expected_revision": desk.revision})
    assert response.status_code == 302 and "Caixa principal" in admin.get(desks).content.decode()
    # A stale revision changes nothing.
    stale = admin.post(rename, {"name": "Outro nome", "expected_revision": desk.revision})
    assert stale.status_code == 400 and "Outro nome" not in admin.get(desks).content.decode()
    for user in (clinic.a.reception, clinic.a.doctor, clinic.a.finance, clinic.b.admin):
        client = client_for(user)
        assert client.get(archives).status_code == 404, user.email
        assert client.get(renamed).status_code == 404, user.email
        assert client.get(desks).status_code == 404, user.email
        assert client.get(rename).status_code == 404, user.email


@pytest.mark.parametrize("page", ["med_finance:setup", "med_records:setup"])
def test_the_first_form_does_not_create_a_second_desk_or_archive(clinic, page):
    """A first form posted again (an old tab) creates nothing: the step shows what exists."""
    set_up(clinic, clinic.a)
    admin = client_for(clinic.a.admin)
    url = reverse(page, args=(clinic.org_a.pk,))
    response = admin.post(url, {"mode": "shared", "desk_name": "Segundo caixa", "name": "Segundo arquivo"})
    assert response.status_code == 200
    with clinic.as_user(clinic.a.admin) as actor:
        assert len(FinanceService().managed_desks(actor=actor)) == 1
        assert len(RecordsService().managed_archives(actor=actor)) == 1
