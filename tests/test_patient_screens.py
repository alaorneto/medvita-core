"""The patient screens of the persona epic (#461): next steps, contact, folded registration and privacy."""

import re
from datetime import datetime, time, timedelta
from unittest import mock

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from applications.med_patients.service_api import PatientService
from applications.med_records.service_api import RecordsService
from applications.med_records.tests.helpers import grant_admin_reading
from applications.med_scheduling.service_api import SchedulingService
from skeleton.service_api import Forbidden, NotFound

from .journey import SP, monday_at, new_patient, set_up
from .test_patient_summary import Ready, page, without_icons


@pytest.fixture
def ready(clinic):
    return Ready(clinic, setup=set_up(clinic, clinic.a))


def url(clinic, name, patient, **query):
    address = reverse(f"med_patients:{name}", args=(clinic.org_a.pk, patient.sysid))
    return address + ("?" + "&".join(f"{key}={value}" for key, value in query.items()) if query else "")


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def current(clinic, patient):
    with clinic.as_user(clinic.a.admin) as admin:
        return PatientService().get(actor=admin, patient_id=patient.sysid)


def open_chart(clinic, patient):
    """A chart with one entry: the legal keeping counts from the newest one."""
    with clinic.as_user(clinic.a.doctor) as doctor:
        chart = RecordsService().open_chart(actor=doctor, patient_id=patient.sysid)
        RecordsService().add_allergy(
            actor=doctor, chart_id=chart.sysid, substance="Dipirona", severity="mild", idempotency_key="entry"
        )
        return chart


def kept_until(entry_day):
    """The first day the registration may be anonymized: 20 years and 5 leap days, and the next one."""
    return entry_day + timedelta(days=365 * 20 + 6)


def book(clinic, patient, hour, key):
    with clinic.as_user(clinic.a.reception) as actor:
        return SchedulingService().book(
            actor=actor,
            schedule_id=clinic.setup.schedule.sysid,
            patient_id=patient.sysid,
            appointment_type_id=clinic.setup.kind.sysid,
            starts_at=monday_at(hour),
            idempotency_key=key,
        )


# ------------------------------------------------------------------------------------- services


def test_the_next_steps_follow_what_the_person_does(ready, subtests):
    patient = new_patient(ready, ready.a, full_name="Paciente Passos")
    expected = {
        "reception": ["med_scheduling.book"],
        "doctor": ["med_scheduling.book", "med_records.open_chart"],
        "finance": [],
    }
    for role, codes in expected.items():
        with subtests.test(role=role), ready.as_user(getattr(ready.a, role)) as actor:
            found = PatientService().page_actions(actor=actor, patient_id=patient.sysid)
            assert [action.code for action in found] == codes
    with subtests.test("organization B"), ready.as_user(ready.b.admin, ready.org_b) as actor:
        with pytest.raises(NotFound):
            PatientService().page_actions(actor=actor, patient_id=patient.sysid)
        with pytest.raises(NotFound):
            PatientService().manages_privacy(actor=actor, patient_id=patient.sysid)
    with subtests.test("only who manages the registry opens the privacy page"):
        for role, answer in (("admin", True), ("reception", False), ("doctor", False)):
            with ready.as_user(getattr(ready.a, role)) as actor:
                assert PatientService().manages_privacy(actor=actor, patient_id=patient.sysid) is answer


def test_the_agenda_of_the_patient_in_short(ready, subtests):
    patient = new_patient(ready, ready.a, full_name="Paciente Agenda")
    other = new_patient(ready, ready.a, full_name="Outra Pessoa")
    missed, following = book(ready, patient, 9, "missed"), book(ready, patient, 11, "next")
    book(ready, other, 10, "other")

    def summary(user, organization=None):
        with ready.as_user(user, organization) as actor:
            return SchedulingService().patient_appointments_summary(actor=actor, patient_id=patient.sysid)

    with subtests.test("before any of them: the first is the next, nothing behind"):
        found = summary(ready.a.reception)
        assert found.upcoming.sysid == missed.sysid and found.upcoming_writable
        assert found.recent == () and found.no_shows == 0
    with mock.patch("django.utils.timezone.now", return_value=monday_at(10)):
        with ready.as_user(ready.a.reception) as actor:
            SchedulingService().mark_no_show(
                actor=actor, appointment_id=missed.sysid, expected_revision=missed.revision
            )
        with subtests.test("after a missed one: it is behind, and counted"):
            found = summary(ready.a.reception)
            assert found.upcoming.sysid == following.sysid
            assert [row.sysid for row in found.recent] == [missed.sysid] and found.no_shows == 1
        with subtests.test("who reads no schedule: nothing"):
            found = summary(ready.a.finance)
            assert (found.upcoming, found.upcoming_writable, found.recent, found.no_shows) == (None, False, (), 0)
    with subtests.test("a year later it does not count any more"):
        later = monday_at(10) + timedelta(days=366)
        with mock.patch("django.utils.timezone.now", return_value=later):
            found = summary(ready.a.reception)
            assert found.no_shows == 0 and found.upcoming is None
    with subtests.test("organization B"), pytest.raises(NotFound):
        summary(ready.b.reception, ready.org_b)


def test_the_holds_say_until_when(ready, subtests):
    patient = new_patient(ready, ready.a, full_name="Paciente Guarda")

    def holds(user, organization=None):
        with ready.as_user(user, organization) as actor:
            return PatientService().anonymization_holds(actor=actor, patient_id=patient.sysid)

    assert holds(ready.a.admin) == ()
    open_chart(ready, patient)
    with subtests.test("the chart holds for 20 years"):
        (hold,) = holds(ready.a.admin)
        assert "20 anos" in hold.reason and str(hold) == hold.reason
        assert hold.until == kept_until(timezone.localdate())
        with ready.as_user(ready.a.admin) as admin:
            vetoes = PatientService().anonymization_vetoes(actor=admin, patient_id=patient.sysid)
        assert vetoes == (hold.reason,)
    with subtests.test("who only reads the patient"), pytest.raises(Forbidden):
        holds(ready.a.reception)
    with subtests.test("organization B"), pytest.raises(NotFound):
        holds(ready.b.admin, ready.org_b)


# ---------------------------------------------------------------------------------------- pages


def test_the_list_offers_the_import_and_the_first_patient(ready, subtests):
    address = reverse("med_patients:list", args=(ready.org_a.pk,))
    imports = reverse("med_patients:settings-import-new", args=(ready.org_a.pk,))
    configure = reverse("med_patients:settings-registry", args=(ready.org_a.pk,))
    with subtests.test("nobody registered: the two ways to begin, no table"):
        html = client_for(ready.a.reception).get(address).content.decode()
        assert "Nenhum paciente cadastrado." in html and "<table" not in html
        assert imports in html and reverse("med_patients:create", args=(ready.org_a.pk,)) in html
    with subtests.test("who only reads is told to wait"):
        html = client_for(ready.a.finance).get(address).content.decode()
        assert "quando a recepção cadastrar" in html and imports not in html
    new_patient(ready, ready.a, full_name="Primeira Pessoa")
    with subtests.test("the reception imports from the menu; the primary action is the last"):
        html = without_icons(client_for(ready.a.reception).get(address).content.decode())
        assert "<table" in html and "Importar de outro sistema" in html and configure not in html
        toolbar = re.search(r'<nav class="toolbar" aria-label="Ações">(.*?)</nav>', html, re.S).group(1)
        assert re.findall(r'class="btn ([a-z-]+)', toolbar) == ["btn-secondary", "btn-primary"]
        assert toolbar.rstrip().endswith("Cadastrar paciente</a>")
    with subtests.test("who only reads has no menu"):
        html = client_for(ready.a.finance).get(address).content.decode()
        assert imports not in html and "Cadastrar paciente" not in html
    with subtests.test("a filter without result is not the first use"):
        html = client_for(ready.a.reception).get(address, {"status": "deceased"}).content.decode()
        assert "Nenhum paciente encontrado." in html and "Nenhum paciente cadastrado." not in html


def test_a_new_patient_asks_three_data_and_folds_the_rest(ready, subtests):
    address = reverse("med_patients:create", args=(ready.org_a.pk,))
    reception = client_for(ready.a.reception)
    with subtests.test("three data in sight, three parts folded"):
        html = reception.get(address).content.decode()
        essential = re.search(r'<fieldset class="form-section">(.*?)</fieldset>', html, re.S).group(1)
        assert re.findall(r'<input[^>]* name="([a-z_]+)"', essential) == ["full_name", "phone", "birth_date"]
        assert html.count('<details class="patient-fold">') == 3 and 'patient-fold" open' not in html
    with subtests.test("a part with an error comes back open, the others folded"):
        data = {"full_name": "Pessoa", "sex": "unknown", "contact_preference": "phone", "cpf": "123"}
        refused = reception.post(address, data)
        html = refused.content.decode()
        assert refused.status_code == 400 and html.count('<details class="patient-fold" open>') == 1
        assert html.index('<details class="patient-fold" open>') < html.index('name="cpf"')
    with subtests.test("the name alone registers"):
        done = reception.post(address, {"full_name": "Pessoa Mínima", "sex": "unknown", "contact_preference": "phone"})
        assert done.status_code == 302


def test_the_contact_is_changed_from_where_it_is_read(ready, subtests):
    patient = new_patient(ready, ready.a, full_name="Paciente Contato", phone="11988887777")
    reception = client_for(ready.a.reception)
    with subtests.test("the registration opens on the contact"):
        html = without_icons(reception.get(url(ready, "registration", patient)).content.decode())
        titles = re.findall(r'<h2 id="registration-\d" class="form-section-title">([^<]+)</h2>', html)
        assert titles == ["Contato", "Identificação", "Endereço", "Observações"]
        assert url(ready, "edit", patient, part="contact") in html
    with subtests.test("the form opens on the phone and goes back to the summary"):
        address = url(ready, "edit", patient, part="contact", back="summary")
        html = reception.get(address).content.decode()
        assert "autofocus" in re.search(r'<input[^>]* name="phone"[^>]*>', html).group(0)
        assert '<nav class="link-tabs"' in html and "data-patient-steps" not in html
        data = {"full_name": patient.full_name, "phone": "11977776666", "sex": "unknown"}
        data |= {"contact_preference": "phone", "revision": patient.revision, "back": "summary"}
        done = reception.post(url(ready, "edit", patient), data)
        assert done.status_code == 302 and done["Location"] == url(ready, "detail", patient)
        assert "(11) 97777-6666" in page(ready.a.reception, url(ready, "detail", patient)).content.decode()
    with subtests.test("the revision already used changes nothing"):
        stale = reception.post(url(ready, "edit", patient), {**data, "phone": "11900000000"})
        assert stale.status_code == 400 and current(ready, patient).phone == "11977776666"
    with subtests.test("who only reads has no button and no form"):
        finance = client_for(ready.a.finance)
        html = finance.get(url(ready, "registration", patient)).content.decode()
        assert "Alterar contato" not in html and "Alterar situação" not in html
        for name in ("edit", "status"):
            assert finance.get(url(ready, name, patient)).status_code == 404


def test_the_status_has_its_own_page(ready, subtests):
    patient = new_patient(ready, ready.a, full_name="Paciente Situação")
    reception = client_for(ready.a.reception)
    address = url(ready, "status", patient)
    with subtests.test("in the menu of the registration"):
        assert address in reception.get(url(ready, "registration", patient)).content.decode()
        assert "Alterar situação" in reception.get(address).content.decode()
    with subtests.test("a death without its day comes back here"):
        refused = reception.post(address, {"status": "deceased", "revision": patient.revision})
        assert refused.status_code == 400 and "Informe a data do óbito." in refused.content.decode()
    with subtests.test("inactive, and back to the registration"):
        done = reception.post(address, {"status": "inactive", "revision": patient.revision})
        assert done.status_code == 302 and done["Location"] == url(ready, "registration", patient)
        assert current(ready, patient).status == "inactive"


def test_a_held_registration_explains_and_offers_the_restriction(ready, subtests):
    patient = new_patient(ready, ready.a, full_name="Paciente Vetado", cpf="52998224725")
    # At 22:00 in São Paulo it is already tomorrow in UTC. The page uses the clinic's clock.
    entry = monday_at(22)
    with mock.patch("django.utils.timezone.now", return_value=entry):
        open_chart(ready, patient)
    expected = kept_until(entry.astimezone(ready.zone()).date())
    admin = client_for(ready.a.admin)
    with subtests.test("the privacy page says until when and offers no anonymization"):
        html = admin.get(url(ready, "privacy", patient)).content.decode()
        text = re.sub(r"<[^>]+>", "", html)
        assert f"não pode ser anonimizado antes de {expected:%d/%m/%Y}" in text
        assert "20 anos" in html and url(ready, "anonymize", patient) not in html
        assert "Restringir o tratamento" in html
    with subtests.test("asked directly, it explains; sent, it erases nothing"):
        asked = admin.get(url(ready, "anonymize", patient))
        assert asked.status_code == 200 and "O que dá para fazer agora" in asked.content.decode()
        sent = admin.post(url(ready, "anonymize", patient), {"revision": 1, "confirm_word": patient.code})
        assert sent.status_code == 400 and current(ready, patient).anonymized_at is None
    with subtests.test("the restriction is done at once and undone from the message"):
        revision = current(ready, patient).revision
        done = admin.post(url(ready, "restrict", patient), {"restricted": "1", "revision": revision}, follow=True)
        html = done.content.decode()
        assert current(ready, patient).processing_restricted and "Desfazer" in html and "Tratamento restrito" in html
        stale = admin.post(url(ready, "restrict", patient), {"restricted": "0", "revision": revision})
        assert stale.status_code == 302 and current(ready, patient).processing_restricted
        admin.post(url(ready, "restrict", patient), {"restricted": "0", "revision": current(ready, patient).revision})
        assert not current(ready, patient).processing_restricted
    with subtests.test("who does not manage the access reaches none of them"):
        reception = client_for(ready.a.reception)
        for name in ("privacy", "privacy-report", "anonymize"):
            assert reception.get(url(ready, name, patient)).status_code == 404
        assert reception.post(url(ready, "restrict", patient), {"restricted": "1", "revision": 1}).status_code == 404


def test_the_anonymization_says_what_it_erases_and_asks_the_code(ready, subtests):
    patient = new_patient(ready, ready.a, full_name="Paciente Livre", cpf="52998224725", phone="11988887777")
    admin = client_for(ready.a.admin)
    address = url(ready, "anonymize", patient)
    with subtests.test("offered in the privacy page"):
        assert address in admin.get(url(ready, "privacy", patient)).content.decode()
    with subtests.test("the confirmation lists what the service erases"):
        html = admin.get(address).content.decode()
        assert f"Paciente anonimizado {patient.code}" in html and "não dá para desfazer" in html.lower()
        assert 'name="confirm_word"' in html
    with subtests.test("another word, or none, erases nothing"):
        for word in ("P9", ""):
            refused = admin.post(address, {"revision": patient.revision, "confirm_word": word})
            assert refused.status_code == 400 and current(ready, patient).anonymized_at is None
    with subtests.test("a revision already passed erases nothing"):
        stale = admin.post(address, {"revision": patient.revision + 7, "confirm_word": patient.code})
        assert stale.status_code == 302 and current(ready, patient).anonymized_at is None
    with subtests.test("the code erases the identification"):
        done = admin.post(address, {"revision": patient.revision, "confirm_word": patient.code}, follow=True)
        found = current(ready, patient)
        assert found.anonymized_at is not None and found.cpf == found.phone == ""
        html = done.content.decode()
        assert "Paciente Livre" not in html and address not in html and "Restringir o tratamento" not in html


def test_the_report_counts_and_prints(ready, subtests):
    patient = new_patient(ready, ready.a, full_name="Paciente Relatório", cpf="52998224725")
    book(ready, patient, 9, "one")
    admin = client_for(ready.a.admin)
    html = admin.get(url(ready, "privacy", patient)).content.decode()
    assert "O que mais entra no relatório" in html and url(ready, "privacy-report", patient) in html
    printed = admin.get(url(ready, "privacy-report", patient))
    assert printed.status_code == 200
    assert "529.982.247-25" in printed.content.decode() and "data-print" in printed.content.decode()


def test_who_read_the_chart_shows_only_to_who_reads_the_trail(ready, subtests):
    patient = new_patient(ready, ready.a, full_name="Paciente Lido")
    chart = open_chart(ready, patient)
    client_for(ready.a.doctor).get(reverse("med_records:patient_section", args=(ready.org_a.pk, patient.sysid)))
    with ready.as_user(ready.a.doctor) as doctor:
        RecordsService().chart_summary(actor=doctor, chart_id=chart.sysid)
    with subtests.test("the administrator without a clinical grant (#218)"):
        html = page(ready.a.admin, url(ready, "privacy", patient)).content.decode()
        assert "Quem leu o prontuário" not in html
    grant_admin_reading(ready)
    with subtests.test("with the grant: who, never what"):
        html = page(ready.a.admin, url(ready, "privacy", patient)).content.decode()
        assert "Quem leu o prontuário" in html and 'data-panel="med_records.reads"' in html
        assert reverse("med_records:access_log", args=(ready.org_a.pk, chart.sysid)) in html


def test_booking_from_the_patient_starts_with_the_patient_chosen(ready, subtests):
    patient = new_patient(ready, ready.a, full_name="Paciente Marcar")
    address = reverse("med_scheduling:patient-book", args=(ready.org_a.pk, patient.sysid))
    done = client_for(ready.a.reception).get(address)
    assert done.status_code == 302 and done["Location"].endswith(f"book/?patient={patient.sysid}")
    with subtests.test("organization B"):
        foreign = reverse("med_scheduling:patient-book", args=(ready.org_b.pk, patient.sysid))
        assert client_for(ready.b.reception).get(foreign).status_code == 404


def test_the_situation_of_a_coverage_is_in_words(ready):
    from applications.med_patients.service_api import CoverageInput

    patient = new_patient(ready, ready.a, full_name="Paciente Convênio")
    today = ready.today()
    with ready.as_user(ready.a.reception) as actor:
        for index, days in enumerate((400, 20, -1, None)):
            PatientService().add_coverage(
                actor=actor,
                patient_id=patient.sysid,
                data=CoverageInput(
                    insurer_name=f"Plano {index}",
                    card_number=str(index),
                    valid_until=None if days is None else today + timedelta(days=days),
                ),
            )
    reading = datetime.combine(today, time(12), tzinfo=SP)
    with mock.patch("django.utils.timezone.now", return_value=reading):
        html = without_icons(client_for(ready.a.reception).get(url(ready, "coverages", patient)).content.decode())
    for text in ("Válido", "Vence em 20 dias", "Vencido", "Sem validade"):
        assert text in html
