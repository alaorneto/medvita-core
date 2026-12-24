"""Configurações › Agenda médica apart from the routine (#238) and the steps of the clinic setup (#242).

One page per concept and one form per page, in the settings menu; the routine leads to it only by
an explicit link, shown to who configures; booking without what it needs says what is missing.
"""

import re
from datetime import date, timedelta

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from ..service_api import SchedulingService
from .booking import SP, prepare
from .helpers import setup_patients, setup_practice

SETTINGS_SIDEBAR = '<nav id="org-sidebar" aria-label="Configuração"'
ROUTINE_SIDEBAR = '<nav id="org-sidebar" aria-label="Organização"'


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def url(ready, name, *args, organization=None):
    return reverse(f"med_scheduling:{name}", args=((organization or ready.org_a).pk, *args))


def page_of(response):
    assert response.status_code == 200, response.status_code
    return response.content.decode()


def routine_nav(html):
    return re.search(r'<nav class="link-tabs" aria-label="Agenda médica">(.*?)</nav>', html, re.S).group(1)


def let_finance_read(ready):
    """Finance reads the schedule and does not write it."""
    with ready.as_user(ready.a.admin) as admin:
        current = SchedulingService().schedule(actor=admin, schedule_id=ready.schedule.sysid)
        SchedulingService().set_schedule_access(
            actor=admin,
            schedule_id=ready.schedule.sysid,
            writer_group_ids=(ready.a.groups["reception"],),
            reader_group_ids=(ready.a.groups["finance"],),
            writer_user_ids=(),
            expected_revision=current.revision,
        )
    return client_for(ready.a.finance)


# ------------------------------------------------------------------ the lists and their "Novo …" pages

# Each concept: its list, its page of a new one, the link of the list, a valid post, the field a
# refused post errs on, and how to find what was created.
CONCEPTS = {
    "professional": (
        "settings-professionals",
        "settings-professional-new",
        "Novo profissional",
        {"professional-display_name": "Dra. Nova", "professional-council": "crm", "idempotency_key": "p"},
        ("professional-display_name", "display_name"),
        lambda service, actor: [item.display_name for item in service.professionals(actor=actor, active_only=False)],
        "Dra. Nova",
        "Profissional cadastrado.",
    ),
    "room": (
        "settings-rooms",
        "settings-room-new",
        "Nova sala",
        {"room-name": "Sala Nova", "room-kind": "room", "idempotency_key": "r"},
        ("room-name", "name"),
        lambda service, actor: [item.name for item in service.rooms(actor=actor, active_only=False)],
        "Sala Nova",
        "Sala ou equipamento cadastrado.",
    ),
    "type": (
        "settings-types",
        "settings-type-new",
        "Novo tipo de atendimento",
        {
            "type-name": "Retorno",
            "type-duration_minutes": "20",
            "type-payment_kind": "private",
            "type-color": "green",
            "idempotency_key": "t",
        },
        ("type-name", "name"),
        lambda service, actor: [item.name for item in service.appointment_types(actor=actor, active_only=False)],
        "Retorno",
        "Tipo de atendimento cadastrado.",
    ),
}


@pytest.mark.parametrize("concept", sorted(CONCEPTS))
def test_each_list_leads_to_the_page_of_a_new_item(ready, subtests, concept):
    listing, new, label, valid, (field, error_field), created, name, done = CONCEPTS[concept]
    writer, reader = client_for(ready.a.reception), client_for(ready.a.doctor)
    listed, form = url(ready, listing), url(ready, new)

    def names():
        with ready.as_user(ready.a.admin) as actor:
            return created(SchedulingService(), actor)

    with subtests.test("who updates the practice sees the button and opens the page with one form"):
        html = page_of(writer.get(listed))
        assert form in html and label in html and f'name="{field}"' not in html
        html = page_of(writer.get(form))
        assert (
            html.count('<form method="post"') - html.count('class="palette-form"')
        ) == 1 and f'name="{field}"' in html
        assert f'href="{listed}"' in html and "Cancelar" in html
    with subtests.test("a refused post comes back with status 400 and the error on the field"):
        response = writer.post(form, {**valid, field: ""})
        assert response.status_code == 400 and response.context["form"].errors[error_field]
        assert f'href="#id_{field}"' in response.content.decode() and name not in names()
    with subtests.test("who only reads the practice sees the list and opens no form"):
        html = page_of(reader.get(listed))
        assert form not in html and label not in html
        assert reader.get(form).status_code == 404
        assert reader.post(form, valid).status_code == 404 and name not in names()
    with subtests.test("saved, back to the list with the message"):
        response = writer.post(form, valid)
        assert (response.status_code, response["Location"]) == (302, listed)
        assert name in names()
        html = page_of(writer.get(listed))
        assert done in html and name in html


def test_a_new_schedule_has_its_own_page_for_who_manages_access(ready, subtests):
    admin, reception = client_for(ready.a.admin), client_for(ready.a.reception)
    listed, form = url(ready, "settings-schedules"), url(ready, "settings-schedule-new")

    def names():
        with ready.as_user(ready.a.admin) as actor:
            return {item.name: item for item in SchedulingService().schedules(actor=actor, active_only=False)}

    with subtests.test("the list leads to it, and the page has one form"):
        html = page_of(admin.get(listed))
        assert form in html and "Nova agenda" in html and 'name="name"' not in html
        html = page_of(admin.get(form))
        assert (
            (html.count('<form method="post"') - html.count('class="palette-form"')) == 1
            and 'name="name"' in html
            and f'href="{listed}"' in html
        )
    with subtests.test("refused without a name"):
        response = admin.post(form, {"name": "", "slot_minutes": "30", "idempotency_key": "s"})
        assert response.status_code == 400 and response.context["form"].errors["name"]
    with subtests.test("who does not manage access neither sees nor creates one"):
        assert form not in page_of(reception.get(listed))
        assert reception.get(form).status_code == reception.post(form, {"name": "X"}).status_code == 404
        assert client_for(ready.a.doctor).get(form).status_code == 404
    with subtests.test("created, the grid of the new schedule opens next"):
        data = {
            "name": "Agenda Nova",
            "professional": str(ready.doctor.sysid),
            "slot_minutes": "20",
            "writer_groups": [str(ready.a.groups["reception"])],
            "idempotency_key": "new",
        }
        response = admin.post(form, data)
        created = names()["Agenda Nova"]
        assert response.status_code == 302 and response["Location"] == url(ready, "settings-schedule", created.sysid)
        assert created.slot_minutes == 20
        assert "Monte a grade semanal a seguir" in page_of(admin.get(response["Location"]))
    assert "X" not in names()


# ---------------------------------------------------------------------------------- the two menus


SETTINGS_PAGES = (
    ("settings-practice", "practice"),
    ("settings-professionals", "professionals"),
    ("settings-professional-new", "professionals"),
    ("settings-rooms", "rooms"),
    ("settings-room-new", "rooms"),
    ("settings-types", "types"),
    ("settings-type-new", "types"),
    ("settings-schedules", "schedules"),
    ("settings-schedule-new", "schedules"),
)
SCHEDULE_SETTINGS_PAGES = (
    "settings-schedule",
    "settings-schedule-periods",
    "settings-schedule-slot",
    "settings-schedule-types",
    "settings-schedule-online",
    "settings-schedule-access",
)
TAB_OF = {
    "practice": "settings-practice",
    "professionals": "settings-professionals",
    "rooms": "settings-rooms",
    "types": "settings-types",
    "schedules": "settings-schedules",
}


def test_the_settings_pages_open_in_the_settings_menu(ready, subtests):
    admin = client_for(ready.a.admin)
    with ready.as_user(ready.a.admin) as actor:
        (rule,) = SchedulingService().availability(actor=actor, schedule_id=ready.schedule.sysid)
    pages = [(url(ready, name), section) for name, section in SETTINGS_PAGES]
    pages += [(url(ready, name, ready.schedule.sysid), "schedules") for name in SCHEDULE_SETTINGS_PAGES]
    pages += [
        (url(ready, "settings-professional", ready.doctor.sysid), "professionals"),
        (url(ready, "settings-type", ready.kind.sysid), "types"),
        (url(ready, "settings-period", ready.schedule.sysid, rule.sysid), "schedules"),
    ]
    for address, section in pages:
        with subtests.test(page=address):
            html = page_of(admin.get(address))
            assert SETTINGS_SIDEBAR in html and ROUTINE_SIDEBAR not in html
            # The place of the page in the section "Medvita" (#460, #475), whose area has the name of the screen.
            assert re.search(r'class="page-eyebrow">\s*Medvita\b(?! · Agenda\b)', html)
            tabs = re.search(
                r'<nav class="link-tabs" aria-label="Configuração da agenda médica">(.*?)</nav>', html, re.S
            ).group(1)
            current = re.findall(r'<a href="([^"]+)" aria-current="page">', tabs)
            assert current == [url(ready, TAB_OF[section])]
            # The routine's tabs are not on a page of the configuration.
            assert 'aria-label="Agenda médica">' not in html


def test_the_routine_menu_has_no_way_to_the_settings(ready, subtests):
    admin = client_for(ready.a.admin)
    pages = (
        url(ready, "day"),
        url(ready, "reception"),
        url(ready, "book"),
        url(ready, "waitlist"),
        url(ready, "returns"),
        url(ready, "to-reschedule"),
        url(ready, "schedules"),
        url(ready, "schedule", ready.schedule.sysid),
        url(ready, "schedule-block", ready.schedule.sysid),
        url(ready, "week", ready.schedule.sysid),
    )
    for address in pages:
        with subtests.test(page=address):
            html = page_of(admin.get(address))
            nav = routine_nav(html)
            assert "/settings/" not in nav and "Configuração" not in nav
            # Day, Reception, Waitlist, Returns, To reschedule and Schedules: booking is a button, never a tab (#263).
            assert len(re.findall(r"<a href=", nav)) == 6
            assert f'href="{url(ready, "book")}"' not in nav
            assert ROUTINE_SIDEBAR in html and SETTINGS_SIDEBAR not in html


def test_the_routine_leads_to_the_settings_only_for_who_configures(ready, subtests):
    schedule = url(ready, "schedule", ready.schedule.sysid)
    configure = url(ready, "settings-schedule", ready.schedule.sysid)
    with subtests.test("who writes the schedule configures it"):
        for user in (ready.a.reception, ready.a.doctor):
            html = page_of(client_for(user).get(schedule))
            assert f'href="{configure}"' in html and "Configurar esta agenda" in html
            assert "Bloquear horário" in html and "Alterar o dia" in html
    with subtests.test("who only reads it does not"):
        html = page_of(let_finance_read(ready).get(schedule))
        assert "Agenda da Dra. Ana" in html and configure not in html and "Configurar esta agenda" not in html
        assert "Bloquear horário" not in html and "Alterar o dia" not in html
    with subtests.test("the list of the schedules, for who updates the practice or manages access"):
        listed = url(ready, "settings-schedules")
        for user in (ready.a.admin, ready.a.reception):
            html = page_of(client_for(user).get(url(ready, "schedules")))
            assert f'href="{listed}"' in html and "Configurar as agendas" in html
        html = page_of(client_for(ready.a.doctor).get(url(ready, "schedules")))
        assert listed not in html and "Configurar as agendas" not in html


def test_the_routine_page_of_a_schedule_shows_its_blocks_and_changed_days(ready):
    client = client_for(ready.a.reception)
    html = page_of(client.get(url(ready, "schedule", ready.schedule.sysid)))
    assert "Bloqueios" in html and "Nenhum bloqueio." in html and "Dias alterados" in html
    form = re.search(r'<form method="get"[^>]*action="([^"]+)"', html).group(1)
    assert form == url(ready, "day-exception", ready.schedule.sysid) and 'name="date"' in html
    assert (
        re.search(r'<form method="post"(?![^>]*palette-form)', html) is None
        and "Nenhum dia alterado daqui para a frente." in html
    )
    assert url(ready, "week", ready.schedule.sysid) in html and "Grade semanal" not in html


# ------------------------------------------------------------------------------- blocking a day


def test_the_page_of_a_block(ready, subtests):
    client = client_for(ready.a.reception)
    block = url(ready, "schedule-block", ready.schedule.sysid)
    schedule = url(ready, "schedule", ready.schedule.sysid)
    today = timezone.localdate(timezone=SP)
    with subtests.test("the day comes from the board, never before today"):
        html = page_of(client.get(block, {"date": ready.monday.isoformat()}))
        assert re.search(rf'name="block-day"[^>]*value="{ready.monday.isoformat()}"', html)
        for asked in ((today - timedelta(days=3)).isoformat(), "amanha", ""):
            html = page_of(client.get(block, {"date": asked}))
            assert re.search(rf'name="block-day"[^>]*value="{today.isoformat()}"', html), asked
    with subtests.test("one form, in the routine of the schedule"):
        html = page_of(client.get(block))
        assert (
            html.count('<form method="post"') - html.count('class="palette-form"')
        ) == 1 and f'href="{schedule}"' in html
        assert ROUTINE_SIDEBAR in html and "/settings/" not in routine_nav(html)
    with subtests.test("refused without a reason"):
        response = client.post(block, {"block-day": ready.monday.isoformat(), "idempotency_key": "b"})
        assert response.status_code == 400 and response.context["form"].errors["reason"]
    with subtests.test("saved, back to the schedule, where it can be removed"):
        data = {
            "block-day": ready.monday.isoformat(),
            "block-start": "08:00",
            "block-end": "10:00",
            "block-reason": "meeting",
            "idempotency_key": "meeting",
        }
        response = client.post(block, data)
        assert (response.status_code, response["Location"]) == (302, schedule)
        with ready.as_user(ready.a.reception) as actor:
            (saved,) = SchedulingService().blocks(
                actor=actor,
                schedule_id=ready.schedule.sysid,
                start=timezone.now(),
                end=timezone.now() + timedelta(days=60),
            )
        html = page_of(client.get(schedule))
        remove = url(ready, "block-remove", ready.schedule.sysid, saved.sysid)
        assert "Horário bloqueado." in html and remove in html
    with subtests.test("removing it asks first and goes back to the schedule"):
        assert "btn-danger" in page_of(client.get(remove))
        response = client.post(remove, {"revision": saved.revision})
        assert (response.status_code, response["Location"]) == (302, schedule)
    with subtests.test("who only reads the schedule and another organization"):
        reader = let_finance_read(ready)
        assert reader.get(block).status_code == 404
        assert reader.post(block, {**data, "idempotency_key": "reader"}).status_code == 404
        outsider = client_for(ready.b.reception)
        foreign = url(ready, "schedule-block", ready.schedule.sysid, organization=ready.org_b)
        assert outsider.get(foreign).status_code == outsider.post(foreign, data).status_code == 404


# ----------------------------------------------------------------------- booking without what it needs


def test_booking_without_a_schedule_says_what_is_missing(clinic, subtests):
    setup_patients(clinic)
    setup_practice(clinic, managers=("reception",))
    book = reverse("med_scheduling:book", args=(clinic.org_a.pk,))
    with subtests.test("who sets the clinic up is sent to the assistant"):
        response = client_for(clinic.a.admin).get(book)
        html = page_of(response)
        assert [template.name for template in response.templates][0] == "med_scheduling/book_missing.html"
        assert "Nenhuma agenda em que você marque consultas." in html
        assert reverse("med_patients:clinic_setup", args=(clinic.org_a.pk,)) in html
        assert 'name="appointment_type"' not in html and 'name="schedule"' not in html
    with subtests.test("who updates the practice is sent to its configuration"):
        html = page_of(client_for(clinic.a.reception).get(book))
        assert reverse("med_scheduling:settings-schedules", args=(clinic.org_a.pk,)) in html
        assert "Configurar a agenda" in html
    with subtests.test("the others are told whom to ask"):
        html = page_of(client_for(clinic.a.doctor).get(book))
        assert "Peça a quem administra a clínica" in html and "Configurar a agenda" not in html
        assert reverse("med_scheduling:settings-schedules", args=(clinic.org_a.pk,)) not in html


def test_booking_without_an_active_kind_says_so(ready):
    with ready.as_user(ready.a.admin) as admin:
        SchedulingService().update_appointment_type(
            actor=admin,
            type_id=ready.kind.sysid,
            changes=(("is_active", False),),
            expected_revision=ready.kind.revision,
        )
    response = client_for(ready.a.reception).get(url(ready, "book"), {"patient": ready.patient.sysid})
    html = page_of(response)
    assert "Nenhum tipo de atendimento ativo para marcar." in html and 'name="slot"' not in html
    assert url(ready, "settings-types") in html and 'name="appointment_type"' not in html


# --------------------------------------------------------------------------- the clinic setup (#242)


def setup_url(clinic, name):
    return reverse(f"med_scheduling:{name}", args=(clinic.org_a.pk,))


STEPS = ("setup", "setup-professionals", "setup-types", "setup-schedules")


def test_the_steps_are_followed_in_order(clinic, subtests):
    admin = client_for(clinic.a.admin)
    patients = reverse("med_patients:setup", args=(clinic.org_a.pk,))
    with subtests.test("before the patient registry, every step leads to it"):
        for name in STEPS:
            response = admin.get(setup_url(clinic, name))
            assert (response.status_code, response["Location"]) == (302, patients), name
    setup_patients(clinic)
    with subtests.test("before the practice, the later steps lead to it"):
        page_of(admin.get(setup_url(clinic, "setup")))
        for name in STEPS[1:]:
            response = admin.get(setup_url(clinic, name))
            assert response.status_code == 302 and response["Location"] == setup_url(clinic, "setup"), name
            assert admin.post(setup_url(clinic, name), {}).status_code == 302
    with subtests.test("who does not manage access opens no step"):
        for user in (clinic.a.reception, clinic.a.doctor):
            for name in STEPS:
                assert client_for(user).get(setup_url(clinic, name)).status_code == 404, name


def test_the_steps_create_the_practice_the_professionals_the_kinds_and_the_schedules(clinic, subtests):
    setup_patients(clinic)
    admin = client_for(clinic.a.admin)
    service = SchedulingService()
    groups = clinic.a.groups

    def read(method, **values):
        with clinic.as_user(clinic.a.admin) as actor:
            return getattr(service, method)(actor=actor, **values)

    with subtests.test("the practice: refused without a name, then created"):
        response = admin.post(setup_url(clinic, "setup"), {"practice_name": "", "timezone": "America/Sao_Paulo"})
        assert response.status_code == 400 and response.context["form"].errors["practice_name"]
        data = {
            "practice_name": "Consultório Novo",
            "timezone": "America/Sao_Paulo",
            "reader_groups": [str(groups["professionals"])],
            "manager_groups": [str(groups["reception"])],
        }
        response = admin.post(setup_url(clinic, "setup"), data)
        assert response.status_code == 302
        assert response["Location"] == reverse("med_patients:clinic_setup", args=(clinic.org_a.pk,))
        assert read("practice").name == "Consultório Novo"
    with subtests.test("done, the step shows the practice and no form"):
        html = page_of(admin.get(setup_url(clinic, "setup")))
        assert "Consultório Novo" in html and "O consultório está criado" in html
        assert 'name="practice_name"' not in html
    with subtests.test("the kinds wait for the professionals"):
        response = admin.get(setup_url(clinic, "setup-types"))
        assert response["Location"] == setup_url(clinic, "setup-professionals")
    professionals = setup_url(clinic, "setup-professionals")
    with subtests.test("a professional: refused without a name, then registered"):
        html = page_of(admin.get(professionals))
        assert "Primeiro profissional" in html
        refused = {"professional-display_name": "", "professional-council": "crm", "idempotency_key": "p0"}
        response = admin.post(professionals, refused)
        assert response.status_code == 400 and response.context["form"].errors["display_name"]
        data = {
            "professional-display_name": "Dra. Lia",
            "professional-council": "crm",
            "professional-member": str(clinic.a.doctor.pk),
            "idempotency_key": "p1",
        }
        response = admin.post(professionals, data)
        assert (response.status_code, response["Location"]) == (302, professionals)
        (doctor,) = read("professionals")
        assert doctor.display_name == "Dra. Lia" and read("schedules") == ()
        html = page_of(admin.get(professionals))
        assert "Dra. Lia" in html and "Incluir outro profissional" in html
    types = setup_url(clinic, "setup-types")
    with subtests.test("a kind, suggested as Consulta"):
        html = page_of(admin.get(types))
        assert re.search(r'name="type-name"[^>]*value="Consulta"', html)
        data = {
            "type-name": "Consulta",
            "type-duration_minutes": "30",
            "type-payment_kind": "private",
            "type-color": "blue",
            "idempotency_key": "t1",
        }
        response = admin.post(types, data)
        assert (response.status_code, response["Location"]) == (302, types)
        assert [kind.name for kind in read("appointment_types")] == ["Consulta"]
        html = page_of(admin.get(types))
        assert "Incluir outro tipo" in html and not re.search(r'name="type-name"[^>]*value="Consulta"', html)
    schedules = setup_url(clinic, "setup-schedules")
    with subtests.test("the schedule of the professional with its weekly hours"):
        html = page_of(admin.get(schedules))
        assert f'value="{doctor.sysid}"' in html
        refused = {"schedule-professional": str(doctor.sysid), "schedule-weekdays": ["0"], "idempotency_key": "s0"}
        assert admin.post(schedules, refused).status_code == 400
        assert read("schedules") == ()
        data = {
            "schedule-professional": str(doctor.sysid),
            "schedule-weekdays": ["0", "2"],
            "schedule-start_1": "08:00",
            "schedule-end_1": "12:00",
            "schedule-valid_from": date(2026, 1, 1).isoformat(),
            "idempotency_key": "s1",
        }
        response = admin.post(schedules, data)
        assert (response.status_code, response["Location"]) == (302, schedules)
        (created,) = read("schedules")
        assert created.name == "Dra. Lia" and created.professional_id == doctor.sysid
        rules = read("availability", schedule_id=created.sysid)
        assert [(rule.weekday, rule.start_minute, rule.end_minute) for rule in rules] == [(0, 480, 720), (2, 480, 720)]
        # The reception books in it, as the form "Nova agenda" suggests.
        with clinic.as_user(clinic.a.reception) as actor:
            assert service.schedule(actor=actor, schedule_id=created.sysid).writable
    with subtests.test("done: every professional has a schedule, and no form is left"):
        html = page_of(admin.get(schedules))
        assert "Dra. Lia" in html and "Segunda 08:00–12:00; Quarta 08:00–12:00" in html
        assert 'name="schedule-professional"' not in html
        from applications.med_patients.service_api import PatientService

        with clinic.as_user(clinic.a.admin) as actor:
            flow = PatientService().setup_flow(actor=actor, current="med_scheduling.schedules")
        done = {step.code: step.done for step in flow.steps}
        assert all(done[code] for code in done if code.startswith("med_scheduling."))


def add_kind(clinic):
    """The step "Agendas e horários" comes after a kind of appointment."""
    with clinic.as_user(clinic.a.admin) as actor:
        SchedulingService().add_appointment_type(actor=actor, name="Consulta", duration_minutes=30, idempotency_key="k")


def test_a_schedule_without_hours_leads_the_step_to_them(clinic):
    """The step's pending row offers the hours, and saving them comes back to the step (#484)."""
    setup_patients(clinic)
    setup_practice(clinic)
    add_kind(clinic)
    admin = client_for(clinic.a.admin)
    service = SchedulingService()
    with clinic.as_user(clinic.a.admin) as actor:
        doctor = service.register_professional(
            actor=actor, display_name="Dra. Lia", council="crm", membership_user_id=None, idempotency_key="p"
        )
        schedule = service.create_schedule(
            actor=actor,
            name="Dra. Lia",
            professional_id=doctor.sysid,
            writer_group_ids=(clinic.a.groups["reception"],),
            idempotency_key="s",
        )
    step = url(clinic, "setup-schedules", organization=clinic.org_a)
    periods = url(clinic, "settings-schedule-periods", schedule.sysid, organization=clinic.org_a)
    assert f'href="{periods}?next=setup"' in page_of(admin.get(step))
    html = page_of(admin.get(f"{periods}?next=setup"))
    assert f'href="{step}"' in html
    data = {
        "periods-weekdays": ["0"],
        "periods-start_1": "08:00",
        "periods-end_1": "12:00",
        "periods-mode": "booked",
        "periods-valid_from": date(2026, 1, 1).isoformat(),
        "revision": str(schedule.revision),
    }
    response = admin.post(f"{periods}?next=setup", data)
    assert (response.status_code, response["Location"]) == (302, step)
    html = page_of(admin.get(step))
    assert "Segunda 08:00–12:00" in html and "Informar horários" not in html
