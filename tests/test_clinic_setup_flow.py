"""Finding the clinic setup and coming back to it (#219).

The setup card on the organization's home (the core's dashboard slot) counts the pending steps for
whom manages the access; each setup page, once sent, goes back to the list saying the next step; the
cards of Configurações open the management of what already exists, never the empty first form; the
list reminds the Medvita brand while the instance shows another one.
"""

from unittest import mock

import pytest
from django.contrib.messages import get_messages
from django.test import Client
from django.urls import reverse

from applications.med_finance.service_api import FinanceService
from applications.med_patients.service_api import PatientService
from applications.med_records.service_api import RecordsService
from skeleton.testing.slots import render_slot_for

from .journey import SETUP_PAGES, set_up

WIDGET = "med_patients.clinic_setup"


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def card(clinic, user, organization=None):
    organization = organization or clinic.org_a
    return render_slot_for("skeleton.dashboard", actor=user, organization=organization, organization_id=organization.pk)


def send_setup(client, organization_id, page, chosen):
    url = reverse(page, args=(organization_id,))
    form = client.get(url).context["form"]
    data = {name: form[name].value() for name in form.fields if form[name].value() not in (None, "")}
    return client.post(url, {**data, **chosen})


def test_the_progress_counts_the_steps_of_the_active_apps(clinic):
    with clinic.as_user(clinic.a.admin) as admin:
        progress = PatientService().setup_progress(actor=admin)
    assert (progress.done, progress.total, progress.next_label) == (0, 5, "Pacientes")
    set_up(clinic, clinic.a)
    with clinic.as_user(clinic.a.admin) as admin:
        progress = PatientService().setup_progress(actor=admin)
    assert (progress.done, progress.total, progress.pending, progress.next_label) == (5, 5, False, "")


def test_the_home_card_counts_the_pending_steps_for_the_administrator_only(clinic, subtests):
    html = card(clinic, clinic.a.admin)
    assert "Configuração da clínica: 0 de 5" in html and "Próximo passo: Pacientes" in html
    assert reverse("med_patients:setup", args=(clinic.org_a.pk,)) in html
    for role in ("reception", "doctor", "finance"):
        with subtests.test(role=role):
            assert "Configuração da clínica" not in card(clinic, getattr(clinic.a, role))
    set_up(clinic, clinic.a)
    done = card(clinic, clinic.a.admin)
    assert "Configuração da clínica concluída." in done and "Próximo passo" not in done
    # Organization B's administrator counts B's steps, none of A's.
    assert "Configuração da clínica: 0 de 5" in card(clinic, clinic.b.admin, clinic.org_b)


def test_each_step_goes_back_to_the_list_saying_the_next_one(clinic):
    admin = client_for(clinic.a.admin)
    steps = reverse("med_patients:clinic_setup", args=(clinic.org_a.pk,))
    expected = ("Agenda médica", "Prontuário", "Financeiro", "Contas a pagar", None)
    for (page, chosen), following in zip(SETUP_PAGES, expected, strict=True):
        response = send_setup(admin, clinic.org_a.pk, page, chosen)
        texts = [str(message) for message in get_messages(response.wsgi_request)]
        assert response.status_code == 302, page
        if following:
            assert response["Location"] == steps
            assert any(f"Próximo passo: {following}." in text for text in texts), texts
            html = admin.get(steps).content.decode()
            assert f"Próximo passo: {following}" in html
        else:
            assert response["Location"] != steps
            assert any("configuração da clínica está completa" in text for text in texts), texts


def test_the_list_reminds_the_medvita_brand_until_it_shows(clinic):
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


def test_the_cards_open_what_exists(clinic):
    set_up(clinic, clinic.a)
    admin = client_for(clinic.a.admin)
    archives = reverse("med_records:archives", args=(clinic.org_a.pk,))
    desks = reverse("med_finance:desks", args=(clinic.org_a.pk,))
    for setup, management in (("med_records:setup", archives), ("med_finance:setup", desks)):
        response = admin.get(reverse(setup, args=(clinic.org_a.pk,)))
        assert response.status_code == 302 and response["Location"] == management, setup
    page = admin.get(archives)
    html = page.content.decode()
    assert page.status_code == 200 and "Prontuário da clínica" in html and "Profissional de saúde" in html
    page = admin.get(desks)
    html = page.content.decode()
    assert page.status_code == 200 and "Recepção" in html and "Financeiro" in html


def test_the_management_pages_rename_and_stay_closed_to_others(clinic):
    set_up(clinic, clinic.a)
    admin = client_for(clinic.a.admin)
    archives = reverse("med_records:archives", args=(clinic.org_a.pk,))
    desks = reverse("med_finance:desks", args=(clinic.org_a.pk,))
    with clinic.as_user(clinic.a.admin) as actor:
        (archive,) = RecordsService().managed_archives(actor=actor)
        (desk,) = FinanceService().managed_desks(actor=actor)
    response = admin.post(
        archives, {"archive": archive.sysid, "name": "Prontuário Clínica Vida", "expected_revision": archive.revision}
    )
    assert response.status_code == 302 and "Prontuário Clínica Vida" in admin.get(archives).content.decode()
    response = admin.post(desks, {"desk": desk.sysid, "name": "Caixa principal", "expected_revision": desk.revision})
    assert response.status_code == 302 and "Caixa principal" in admin.get(desks).content.decode()
    # A stale revision changes nothing.
    stale = admin.post(desks, {"desk": desk.sysid, "name": "Outro nome", "expected_revision": desk.revision})
    assert stale.status_code == 302 and "Outro nome" not in admin.get(desks).content.decode()
    for user in (clinic.a.reception, clinic.a.doctor, clinic.a.finance, clinic.b.admin):
        client = client_for(user)
        assert client.get(archives).status_code == 404, user.email
        assert client.get(desks).status_code == 404, user.email


def test_without_a_desk_or_an_archive_the_cards_open_the_first_form(clinic):
    admin = client_for(clinic.a.admin)
    for management, setup in (
        ("med_records:archives", "med_records:setup"),
        ("med_finance:desks", "med_finance:setup"),
    ):
        response = admin.get(reverse(management, args=(clinic.org_a.pk,)))
        assert response.status_code == 302 and response["Location"] == reverse(setup, args=(clinic.org_a.pk,))
        assert admin.get(response["Location"]).status_code == 200


@pytest.mark.parametrize("page", ["med_finance:setup", "med_records:setup"])
def test_the_first_form_does_not_create_a_second_desk_or_archive(clinic, page):
    """A first form posted again (an old tab) is refused: nothing is created a second time."""
    admin = client_for(clinic.a.admin)
    form_data = None
    url = reverse(page, args=(clinic.org_a.pk,))
    form = admin.get(url).context["form"]
    form_data = {name: form[name].value() for name in form.fields if form[name].value() not in (None, "")}
    chosen = {"mode": "shared"} if page == "med_records:setup" else {}
    set_up(clinic, clinic.a)
    response = admin.post(url, {**form_data, **chosen, "desk_name": "Segundo caixa", "name": "Segundo arquivo"})
    assert response.status_code == 400
    with clinic.as_user(clinic.a.admin) as actor:
        assert len(FinanceService().managed_desks(actor=actor)) == 1
        assert len(RecordsService().managed_archives(actor=actor)) == 1
