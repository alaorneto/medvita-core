"""The clinic setup assistant (#242): the steps of the active apps, in order, for administrators only."""

import pytest
from django.test import Client
from django.urls import reverse

from ..extension import SETUP_STEPS, SetupStep
from ..service_api import PatientService
from .helpers import setup_registry


def test_clinic_setup_flow(clinic):
    url = reverse("med_patients:clinic_setup", args=(clinic.org_a.pk,))
    admin = Client()
    admin.force_login(clinic.a.admin)
    with clinic.as_user(clinic.a.admin) as actor:
        before = PatientService().setup_flow(actor=actor, current="med_scheduling.practice")
    assert [step.code for step in before.steps] == [
        "med_patients.team",
        "med_patients.registry",
        "med_scheduling.practice",
        "med_scheduling.professionals",
        "med_scheduling.types",
        "med_scheduling.schedules",
        "med_records.archives",
        "med_finance.desk",
        "med_finance.prices",
        "med_finance.payables",
    ]
    assert [step.number for step in before.steps] == list(range(1, 11))
    # The clinic fixture already has the doctor in the Médico / Profissional de saúde groups.
    assert before.steps[0].done and before.pending.code == "med_patients.registry" and before.blocked
    assert before.current.code == "med_scheduling.practice" and not before.current.unlocked
    assert admin.get(url)["Location"] == reverse("med_patients:setup", args=(clinic.org_a.pk,))
    team = admin.get(reverse("med_patients:setup-team", args=(clinic.org_a.pk,))).content.decode()
    assert "Passo 1 de 10" in team and "Médico" in team and "Continuar" in team
    setup_registry(clinic)
    with clinic.as_user(clinic.a.admin) as actor:
        after = PatientService().setup_flow(actor=actor, current="med_scheduling.practice")
    assert after.steps[1].done and after.pending.code == "med_scheduling.practice" and not after.blocked
    assert admin.get(url)["Location"] == reverse("med_scheduling:setup", args=(clinic.org_a.pk,))
    # The registry's step shows what exists, with "Continuar".
    page = admin.get(reverse("med_patients:setup", args=(clinic.org_a.pk,))).content.decode()
    assert "O cadastro está criado." in page and "Passo 2 de 10" in page and "Salvar e continuar" not in page
    reception = Client()
    reception.force_login(clinic.a.reception)
    # The assistant is a screen of the manifest: the core guards it with ``apps.manage``.
    assert reception.get(url).status_code == 403
    assert reception.get(reverse("med_patients:setup", args=(clinic.org_a.pk,))).status_code == 404


def test_the_owner_who_sees_patients_joins_the_physicians_on_the_page(clinic):
    """#463: one button of the team step, no trip to the groups; twice changes nothing more."""
    from skeleton.service_api.access import AccessService

    url = reverse("med_patients:setup-team", args=(clinic.org_a.pk,))
    admin = Client()
    admin.force_login(clinic.a.admin)
    before = admin.get(url).content.decode()
    assert "Você também atende pacientes?" in before and "Eu atendo pacientes" in before
    # The invitation of the core asks the group, which is the function in the clinic.
    assert reverse("web:access-create", args=(clinic.org_a.pk, "invitations")) in before
    for _ in range(2):
        response = admin.post(url, {"action": "join"})
        assert response.status_code == 302 and response["Location"] == url
    after = admin.get(url).content.decode()
    assert "Você entrou no grupo Médico." in after and "Você também atende pacientes?" not in after
    with clinic.as_user(clinic.a.admin) as actor:
        group = AccessService().profile_group(actor=actor, profile_id="med_patients.physician")
        members = AccessService().group_members(actor=actor, group_id=group.sysid)
        assert [row.user_id for row in members].count(clinic.a.admin.pk) == 1
    with clinic.as_user(clinic.b.admin, clinic.org_b) as actor:
        group = AccessService().profile_group(actor=actor, profile_id="med_patients.physician")
        members = AccessService().group_members(actor=actor, group_id=group.sysid)
        assert clinic.a.admin.pk not in [row.user_id for row in members]


def test_only_who_manages_the_access_joins_a_group_on_the_page(clinic):
    from skeleton.service_api.access import AccessService

    url = reverse("med_patients:setup-team", args=(clinic.org_a.pk,))
    for user in (clinic.a.reception, clinic.b.admin):
        client = Client()
        client.force_login(user)
        assert client.post(url, {"action": "join"}).status_code in (403, 404)
    admin = Client()
    admin.force_login(clinic.a.admin)
    assert admin.post(url, {"action": "anything"}).status_code == 404
    with clinic.as_user(clinic.a.admin) as actor:
        group = AccessService().profile_group(actor=actor, profile_id="med_patients.physician")
        members = {row.user_id for row in AccessService().group_members(actor=actor, group_id=group.sysid)}
    assert not members & {clinic.a.reception.pk, clinic.a.admin.pk}


@pytest.fixture
def add_on_step(monkeypatch):
    """A step of an app that is not of the suite, still to do, in the registry for one test."""
    step = SetupStep(
        "med_example.portal",
        "Portal do paciente",
        "med_patients:setup",
        lambda **kw: False,
        order=1,
        description="Marcação pela internet",
    )
    active = SETUP_STEPS.active
    monkeypatch.setattr(SETUP_STEPS, "active", lambda actor: (*active(actor), (step.code, step)))
    return step


def test_the_step_of_an_add_on_is_optional(clinic, add_on_step):
    """#463: it is neither counted nor pending, and opens once the numbered steps are done."""
    with clinic.as_user(clinic.a.admin) as actor:
        service = PatientService()
        flow = service.setup_flow(actor=actor, current=add_on_step.code)
        progress = service.setup_progress(actor=actor)
        numbered = [step for step in service.setup_steps(actor=actor) if not step.optional]
    assert len(flow.steps) == progress.total == len(numbered) == 10
    assert add_on_step.code not in [step.code for step in flow.steps]
    (optional,) = flow.optional
    assert (optional.number, optional.label, optional.description) == (
        0,
        "Portal do paciente",
        "Marcação pela internet",
    )
    assert flow.current == optional and flow.blocked and progress.next_code != add_on_step.code


def test_the_ready_clinic_lists_what_it_may_turn_on(clinic, add_on_step, monkeypatch):
    """Every numbered step done: the add-on's step shows on the last page, without holding it back."""
    done = SETUP_STEPS.active
    monkeypatch.setattr(
        SETUP_STEPS,
        "active",
        lambda actor: tuple(
            (code, step if step.optional else SetupStep(code, step.label, step.url_name, lambda **kw: True, step.order))
            for code, step in done(actor)
        ),
    )
    admin = Client()
    admin.force_login(clinic.a.admin)
    response = admin.get(reverse("med_patients:clinic_setup", args=(clinic.org_a.pk,)))
    html = response.content.decode()
    assert response.status_code == 200 and "Clínica pronta para usar" in html
    assert "Os 10 passos estão feitos" in html
    assert "Ligue quando quiser" in html and "Marcação pela internet" in html
    with clinic.as_user(clinic.a.admin) as actor:
        flow = PatientService().setup_flow(actor=actor, current=add_on_step.code)
    assert flow.complete and not flow.blocked


def test_the_suite_keeps_the_team_step_in_one_assistant_only(clinic):
    """#463: the core offers its own assistant, with a step "Equipe", only while an app gives it steps.

    The suite gives it none: the clinic has one counter and one step about the team, those of its own
    assistant. A step registered in the core's would bring a second one.
    """
    from django.urls import NoReverseMatch

    try:
        url = reverse("web:setup-team", args=(clinic.org_a.pk,))
    except NoReverseMatch:
        pytest.skip("This core has no team step of its own.")
    admin = Client()
    admin.force_login(clinic.a.admin)
    assert admin.get(url).status_code == 404
