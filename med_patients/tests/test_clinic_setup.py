"""The clinic setup assistant (#242): the steps of the active apps, in order, for administrators only."""

from django.test import Client
from django.urls import reverse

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
