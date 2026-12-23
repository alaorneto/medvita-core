"""Lab orders (#187): ordering by panel or marker, the issue as an exam request document, the seal and the scope rules."""

import json
import logging
from pathlib import Path
from uuid import uuid4

import pytest
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.testing.events import capture_events
from skeleton.testing.sealing import assert_sealed_contract
from skeleton.testing.service_api import (
    assert_denied_as_not_found,
    assert_rejects_other_actor,
    assert_unavailable_when_disabled,
)

from ..extension import isolated_registries
from ..labs import OrderLine, lab_order_text
from ..models import AccessLog, LabOrder, LabOrderItem
from ..service_api import LabScope, RecordsService, lab_order_extra, register_lab_scope
from .helpers import grant_admin_reading, new_patient, open_chart, prepare

CATALOG = Path(__file__).resolve().parents[1] / "refdata" / "lab_catalog_v1.csv"
LIPIDS = ("cholesterol_total", "hdl", "ldl", "vldl", "non_hdl", "triglycerides")
INDICATION = "Dislipidemia em acompanhamento, rastreio anual"
PAYLOAD = {"code", "chart", "patient", "document", "seal_digest"}


def service():
    return RecordsService()


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    # The administrator plays another professional of the archive here: she reads it once granted (#218).
    grant_admin_reading(clinic)
    call_command("load_lab_catalog", str(CATALOG), "--version", "v1", "--confirm")
    return clinic


@pytest.fixture
def chart(ready):
    return open_chart(ready, new_patient(ready, full_name="Maria Exame"))


def archive_of(clinic, side=None):
    side = side or clinic.a
    with clinic.as_user(side.doctor, side.organization) as doctor:
        (archive,) = service().archives(actor=doctor)
    return archive.sysid


def marker_ref(clinic, code):
    archive = archive_of(clinic)
    with clinic.as_user(clinic.a.doctor) as doctor:
        found = service().lab_markers(actor=doctor, archive_id=archive, query=code.replace("_", " "))
    return next(item.ref for item in found if item.code == code)


def draft(clinic, chart, key="order", user=None, **values):
    with clinic.as_user(user or clinic.a.doctor) as actor:
        return service().draft_lab_order(actor=actor, chart_id=chart.sysid, idempotency_key=key, **values)


def add(clinic, info, user=None, **values):
    with clinic.as_user(user or clinic.a.doctor) as actor:
        return service().add_lab_order_items(
            actor=actor, order_id=info.header.sysid, expected_revision=info.header.revision, **values
        )


def issue(clinic, info, user=None):
    with clinic.as_user(user or clinic.a.doctor) as actor:
        return service().issue_lab_order(
            actor=actor, order_id=info.header.sysid, expected_revision=info.header.revision
        )


def lipid_order(clinic, chart, key="order"):
    return add(clinic, draft(clinic, chart, key, clinical_indication=INDICATION), panel_code="lipid_profile")


# ----------------------------------------------------------------------------------- the order


def test_a_panel_order_is_issued_as_a_sealed_exam_request(ready, chart):
    first = draft(ready, chart, clinical_indication=INDICATION)
    assert first.header.code.startswith("X") and len(first.header.code) == 9
    assert first.header.status == "draft" and first.writable and first.document is None and first.text == ""
    assert draft(ready, chart, clinical_indication="outra").header.sysid == first.header.sysid
    ordered = add(ready, first, panel_code="lipid_profile")
    assert [item.marker_code for item in ordered.items] == list(LIPIDS)
    assert {(item.panel_code, item.panel_name) for item in ordered.items} == {("lipid_profile", "Perfil lipídico")}
    assert ordered.header.item_count == 6 and ordered.header.revision > first.header.revision
    again = add(ready, ordered, panel_code="lipid_profile", marker_refs=(marker_ref(ready, "tsh"),))
    assert [item.marker_code for item in again.items] == [*LIPIDS, "tsh"], "a marker already ordered is not repeated"
    assert again.items[-1].panel_code == ""
    with ready.as_user(ready.a.doctor) as doctor, capture_events() as events:
        issued = service().issue_lab_order(
            actor=doctor, order_id=again.header.sysid, expected_revision=again.header.revision
        )
        assert service().verify_document(actor=doctor, document_id=issued.document.sysid).valid
        (listed,) = service().documents(actor=doctor, chart_id=chart.sysid)
    assert issued.header.status == "issued" and issued.header.seal_digest and not issued.writable
    assert issued.document.kind == "med_records.exam_request" and issued.document.issued
    assert listed.sysid == issued.document.sysid and issued.header.document_id == listed.sysid
    expected = lab_order_text(
        [OrderLine(item.marker_name, item.panel_code, item.panel_name) for item in again.items], indication=INDICATION
    ).replace("{{patient_name}}", "Maria Exame")
    assert issued.text == expected
    assert issued.text.splitlines()[:6] == [
        "Paciente: Maria Exame",
        "",
        "Solicito:",
        "",
        "Perfil lipídico",
        "- Colesterol total",
    ]
    assert "Outros exames\n- TSH" in issued.text and issued.text.endswith(f"Indicação clínica:\n{INDICATION}\n")
    (event,) = [event for event in events if event.event_type == "med_records.lab_order_issued"]
    assert set(dict(event.data)) == PAYLOAD and dict(event.data)["document"] == str(issued.document.sysid)
    published = repr([event.data for event in events])
    assert "Dislipidemia" not in published and "Colesterol" not in published and "lipid_profile" not in published
    with ready.as_user(ready.a.doctor) as doctor:
        for call in (
            lambda: service().update_lab_order(
                actor=doctor,
                order_id=issued.header.sysid,
                clinical_indication="x",
                expected_revision=issued.header.revision,
            ),
            lambda: service().add_lab_order_items(
                actor=doctor,
                order_id=issued.header.sysid,
                panel_code="thyroid",
                expected_revision=issued.header.revision,
            ),
            lambda: service().remove_lab_order_item(
                actor=doctor,
                order_id=issued.header.sysid,
                item_id=issued.items[0].sysid,
                expected_revision=issued.header.revision,
            ),
            lambda: service().issue_lab_order(
                actor=doctor, order_id=issued.header.sysid, expected_revision=issued.header.revision
            ),
        ):
            with pytest.raises(Conflict) as error:
                call()
            assert error.value.code == "issued"


def test_the_same_order_gives_the_same_text(ready, chart):
    first = issue(ready, lipid_order(ready, chart, "one"))
    second = issue(ready, lipid_order(ready, chart, "two"))
    assert first.header.code != second.header.code and first.document.code != second.document.code
    assert first.text == second.text


def test_an_issued_order_does_not_change_by_model_or_sql(ready, chart):
    issued = issue(ready, lipid_order(ready, chart))
    with ready.as_user(ready.a.doctor):
        order = LabOrder.objects.get(pk=issued.header.sysid)
        order.clinical_indication = "alterada"
        with pytest.raises(Exception, match="(?i)seal"), transaction.atomic():
            order.save()
        item = LabOrderItem.objects.filter(order_id=order.pk).first()
        with pytest.raises(Exception, match="(?i)seal"), transaction.atomic():
            item.delete()
        for sql in (
            "UPDATE med_records_laborder SET clinical_indication = 'x', revision = revision + 1 WHERE sysid = %s",
            "UPDATE med_records_laborder SET status = 'draft', revision = revision + 1 WHERE sysid = %s",
        ):
            with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(sql, [order.pk])
        assert LabOrder.objects.get(pk=order.pk).clinical_indication == INDICATION


def test_seal_contract(ready, chart):
    keys = iter(range(100))
    doctor = ready.a.doctor  # acting() opens the doctor's context around make_record and seal.
    tsh = marker_ref(ready, "tsh")

    def make_record():
        info = service().draft_lab_order(actor=doctor, chart_id=chart.sysid, idempotency_key=f"s{next(keys)}")
        service().add_lab_order_items(
            actor=doctor, order_id=info.header.sysid, marker_refs=(tsh,), expected_revision=info.header.revision
        )
        return LabOrder.objects.get(pk=info.header.sysid)

    def seal(record):
        service().issue_lab_order(actor=doctor, order_id=record.pk, expected_revision=record.revision)
        return LabOrder.objects.get(pk=record.pk)

    def make_child(record):
        LabOrderItem(
            organization_id=record.organization_id,
            order=record,
            marker_ref=f"g:{uuid4()}",
            marker_code="ferritin",
            marker_name="Ferritina",
            position=9,
        ).save()

    assert_sealed_contract(
        LabOrder,
        make_record=make_record,
        seal=seal,
        acting=lambda: ready.as_user(ready.a.doctor),
        foreign=lambda: ready.as_user(ready.b.doctor, ready.org_b),
        make_child=make_child,
        extra=lab_order_extra,
    )


def test_the_draft_is_edited_by_its_author_only(ready, chart):
    order = lipid_order(ready, chart)
    with ready.as_user(ready.a.doctor) as doctor:
        changed = service().update_lab_order(
            actor=doctor,
            order_id=order.header.sysid,
            clinical_indication="  Nova indicação  ",
            expected_revision=order.header.revision,
        )
        assert changed.clinical_indication == "Nova indicação"
        with pytest.raises(Conflict) as stale:
            service().update_lab_order(
                actor=doctor,
                order_id=order.header.sysid,
                clinical_indication="x",
                expected_revision=order.header.revision,
            )
        assert stale.value.code == "stale_revision"
        removed = service().remove_lab_order_item(
            actor=doctor,
            order_id=order.header.sysid,
            item_id=changed.items[0].sysid,
            expected_revision=changed.header.revision,
        )
        assert [item.marker_code for item in removed.items] == list(LIPIDS[1:])
        with pytest.raises(NotFound):
            service().remove_lab_order_item(
                actor=doctor, order_id=order.header.sysid, item_id=uuid4(), expected_revision=removed.header.revision
            )
        with pytest.raises(InvalidInput):
            service().update_lab_order(
                actor=doctor,
                order_id=order.header.sysid,
                clinical_indication="x" * 2001,
                expected_revision=removed.header.revision,
            )
    # The admin writes the archive but did not write this draft: Forbidden, as for any draft of another person.
    with ready.as_user(ready.a.admin) as admin:
        assert service().lab_order(actor=admin, order_id=order.header.sysid).items
        for call in (
            lambda: service().update_lab_order(
                actor=admin,
                order_id=order.header.sysid,
                clinical_indication="x",
                expected_revision=removed.header.revision,
            ),
            lambda: service().add_lab_order_items(
                actor=admin,
                order_id=order.header.sysid,
                panel_code="thyroid",
                expected_revision=removed.header.revision,
            ),
            lambda: service().remove_lab_order_item(
                actor=admin,
                order_id=order.header.sysid,
                item_id=removed.items[0].sysid,
                expected_revision=removed.header.revision,
            ),
            lambda: service().issue_lab_order(
                actor=admin, order_id=order.header.sysid, expected_revision=removed.header.revision
            ),
        ):
            with pytest.raises(Forbidden):
                call()
        assert not service().lab_order(actor=admin, order_id=order.header.sysid).writable


def test_invalid_items_are_refused(ready, chart):
    order = draft(ready, chart)
    archive = archive_of(ready)
    with ready.as_user(ready.a.doctor) as doctor:
        own = service().create_lab_marker(
            actor=doctor, archive_id=archive, code="omega3_index", name="Índice ômega-3", unit="%", idempotency_key="o"
        )
        service().update_lab_marker(
            actor=doctor, marker_id=own.ref[2:], changes=(("is_active", False),), expected_revision=own.revision
        )
    for values, field in (
        ({}, "marker_refs"),
        ({"panel_code": "unknown_panel"}, "panel_code"),
        ({"panel_code": "Bad Code"}, "panel_code"),
        ({"marker_refs": ("tsh",)}, "marker_refs"),
        ({"marker_refs": (f"g:{uuid4()}",)}, "marker_refs"),
        ({"marker_refs": (own.ref,)}, "marker_refs"),
        ({"marker_refs": ["g:x"]}, "marker_refs"),
    ):
        with pytest.raises(InvalidInput) as error:
            add(ready, order, **values)
        assert field in error.value.errors, values
    with ready.as_user(ready.a.doctor) as doctor:
        assert service().lab_order(actor=doctor, order_id=order.header.sysid).items == ()


def test_an_own_panel_wins_and_brings_own_markers(ready, chart):
    archive, tsh = archive_of(ready), marker_ref(ready, "tsh")
    with ready.as_user(ready.a.doctor) as doctor:
        own = service().create_lab_marker(
            actor=doctor, archive_id=archive, code="omega3_index", name="Índice ômega-3", unit="%", idempotency_key="o"
        )
        service().create_lab_panel(
            actor=doctor,
            archive_id=archive,
            code="thyroid",
            name="Tireoide da clínica",
            marker_refs=(tsh, own.ref),
            idempotency_key="p",
        )
    order = add(ready, draft(ready, chart), panel_code="thyroid")
    assert [(item.marker_code, item.panel_name) for item in order.items] == [
        ("tsh", "Tireoide da clínica"),
        ("omega3_index", "Tireoide da clínica"),
    ]
    assert order.items[1].marker_ref == own.ref


# ------------------------------------------------------------------------------- issue refusals


def test_issuing_needs_an_item_and_a_professional_with_a_council(ready, chart):
    empty = draft(ready, chart)
    with pytest.raises(Conflict) as error:
        issue(ready, empty)
    assert error.value.code == "empty"
    with ready.as_user(ready.a.admin) as admin:
        mine = service().draft_lab_order(actor=admin, chart_id=chart.sysid, idempotency_key="admin")
    mine = add(ready, mine, user=ready.a.admin, panel_code="thyroid")
    with pytest.raises(Conflict) as error:
        issue(ready, mine, user=ready.a.admin)
    assert error.value.code == "professional_required"
    with ready.as_user(ready.a.admin) as admin:
        assert service().lab_order(actor=admin, order_id=mine.header.sysid).header.status == "draft"
        assert service().documents(actor=admin, chart_id=chart.sysid) == ()


# ---------------------------------------------------------------------------------- lab scope


def _only(markers=None, panels=None):
    def scope(*, actor):
        return LabScope(markers=markers, panels=panels)

    return scope


def test_a_lab_scope_refuses_the_addition_and_the_issue(ready, chart):
    tsh, glucose = marker_ref(ready, "tsh"), marker_ref(ready, "glucose_fasting")
    pending = add(ready, draft(ready, chart, "pending"), marker_refs=(tsh,))
    with isolated_registries():
        register_lab_scope("med_records.test_scope", _only(markers=frozenset({"glucose_fasting"})))
        order = draft(ready, chart)
        with pytest.raises(Forbidden) as error:
            add(ready, order, marker_refs=(glucose, tsh))
        assert error.value.code == "lab_scope" and "TSH" not in str(error.value)
        with pytest.raises(Forbidden) as error:
            add(ready, order, panel_code="nutrology_routine")
        assert error.value.code == "lab_scope"
        allowed = add(ready, order, marker_refs=(glucose,))
        assert [item.marker_code for item in allowed.items] == ["glucose_fasting"]
        with pytest.raises(Forbidden) as error:
            issue(ready, pending)
        assert error.value.code == "lab_scope"
        assert issue(ready, allowed).header.status == "issued"
    with ready.as_user(ready.a.doctor) as doctor:
        assert service().lab_order(actor=doctor, order_id=pending.header.sysid).header.status == "draft"


def test_lab_scopes_intersect_and_a_broken_one_allows_nothing(ready, chart):
    order = draft(ready, chart)
    with isolated_registries():
        register_lab_scope("med_records.test_panels", _only(panels=frozenset({"thyroid", "lipid_profile"})))
        register_lab_scope("med_records.test_markers", _only(markers=frozenset({"tsh", "free_t4", "hdl"})))
        thyroid = add(ready, order, panel_code="thyroid")
        assert [item.marker_code for item in thyroid.items] == ["tsh", "free_t4"]
        with pytest.raises(Forbidden):
            add(ready, thyroid, panel_code="lipid_profile")  # The panel is allowed, five of its markers are not.
        with pytest.raises(Forbidden):
            add(ready, thyroid, panel_code="anemia")
        loose = add(ready, thyroid, marker_refs=(marker_ref(ready, "hdl"),))
        assert loose.header.item_count == 3

        def broken(*, actor):
            raise RuntimeError("down")

        register_lab_scope("med_records.test_broken", broken)
        with pytest.raises(Forbidden):
            issue(ready, loose)
    with pytest.raises(ValueError):
        register_lab_scope("med_patients.not_mine", _only())


# ------------------------------------------------------------------------------- who reaches it


def _calls(order, chart_id):
    return {
        "lab_order": lambda actor: service().lab_order(actor=actor, order_id=order.header.sysid),
        "lab_orders": lambda actor: service().lab_orders(actor=actor, chart_id=chart_id),
        "draft_lab_order": lambda actor: service().draft_lab_order(actor=actor, chart_id=chart_id, idempotency_key="x"),
        "update_lab_order": lambda actor: service().update_lab_order(
            actor=actor, order_id=order.header.sysid, clinical_indication="x", expected_revision=order.header.revision
        ),
        "add_lab_order_items": lambda actor: service().add_lab_order_items(
            actor=actor, order_id=order.header.sysid, panel_code="thyroid", expected_revision=order.header.revision
        ),
        "remove_lab_order_item": lambda actor: service().remove_lab_order_item(
            actor=actor,
            order_id=order.header.sysid,
            item_id=order.items[0].sysid,
            expected_revision=order.header.revision,
        ),
        "issue_lab_order": lambda actor: service().issue_lab_order(
            actor=actor, order_id=order.header.sysid, expected_revision=order.header.revision
        ),
    }


def test_the_reception_organization_b_and_another_archive_reach_nothing(ready, chart, subtests):
    order = lipid_order(ready, chart)
    calls = _calls(order, chart.sysid)
    for name, call in calls.items():
        with subtests.test(f"{name}: reception"):
            assert_denied_as_not_found(ready.caller(call, ready.a.reception))
        with subtests.test(f"{name}: organization B"):
            assert_denied_as_not_found(ready.caller(call, ready.b.doctor, ready.org_b))
    with subtests.test("a professional of another archive"):
        with ready.as_user(ready.a.admin) as admin:
            other = service().create_archive(
                actor=admin, name="Arquivo restrito", kind="personal", idempotency_key="restrito"
            )
            hidden_chart = service().open_chart(actor=admin, patient_id=chart.patient_id, archive_id=other.sysid)
            hidden = service().draft_lab_order(actor=admin, chart_id=hidden_chart.sysid, idempotency_key="h")
        hidden = add(ready, hidden, user=ready.a.admin, panel_code="thyroid")
        for call in _calls(hidden, hidden_chart.sysid).values():
            assert_denied_as_not_found(ready.caller(call, ready.a.doctor))
    with subtests.test("app disabled"):
        for name in ("lab_order", "lab_orders", "draft_lab_order"):
            assert_unavailable_when_disabled(
                ready.caller(calls[name], ready.a.doctor), disabled=lambda: ready.app_disabled("med_records")
            )
    with subtests.test("other actor"), ready.as_user(ready.a.doctor):
        for call in calls.values():
            assert_rejects_other_actor(lambda c=call: c(ready.a.admin))


def test_reading_and_printing_go_to_the_trail(ready, chart):
    order = issue(ready, lipid_order(ready, chart))
    with ready.as_user(ready.a.doctor) as doctor:
        (header,) = service().lab_orders(actor=doctor, chart_id=chart.sysid)
        assert header.sysid == order.header.sysid and header.item_count == 6 and header.status == "issued"
        assert not AccessLog.objects.filter(target_table="med_records.laborder").exists(), "the list is no read"
        service().lab_order(actor=doctor, order_id=order.header.sysid)
        service().lab_order(actor=doctor, order_id=order.header.sysid, printing=True)
        actions = set(
            AccessLog.objects.filter(target_table="med_records.laborder", target_id=order.header.sysid).values_list(
                "action", flat=True
            )
        )
    assert actions == {"view_lab_order", "print_lab_order"}


# ---------------------------------------------------------------------------------------- pages


def client_for(user):
    from django.test import Client

    client = Client()
    client.force_login(user)
    return client


def url(clinic, name, *args):
    from django.urls import reverse

    return reverse(f"med_records:{name}", args=(clinic.org_a.pk, *args))


def current(clinic, order_id):
    with clinic.as_user(clinic.a.doctor) as doctor:
        return service().lab_order(actor=doctor, order_id=order_id)


def test_the_pages_order_issue_and_print_a_panel(ready, chart):
    import re

    doctor = client_for(ready.a.doctor)
    tab = doctor.get(url(ready, "patient_section", chart.patient_id), {"show": "labs"}).content.decode()
    assert url(ready, "lab_order_new", chart.sysid) in tab and "Nenhum pedido ou resultado de exame." in tab
    assert "Começar o pedido" in doctor.get(url(ready, "lab_order_new", chart.sysid)).content.decode()
    created = doctor.post(url(ready, "lab_order_new", chart.sysid), {"idempotency_key": "page"})
    assert created.status_code == 302
    order_id = created["Location"].rstrip("/").split("/")[-2]
    page = doctor.get(created["Location"])
    html = page.content.decode()
    assert page.status_code == 200 and "no-store" in page["Cache-Control"]
    assert "Maria Exame" not in re.search(r"<title>(.*?)</title>", html, re.S).group(1)
    assert 'value="panel:lipid_profile"' in html and "Perfil lipídico" in html
    revision = current(ready, order_id).header.revision
    added = doctor.post(
        created["Location"],
        {"revision": revision, "clinical_indication": "<script>x</script> rastreio", "action": "panel:lipid_profile"},
    )
    assert added.status_code == 302
    info = current(ready, order_id)
    assert info.clinical_indication == "<script>x</script> rastreio" and info.header.item_count == 6
    # #378: the exams come from the chart's live route; one sent outside what it offers is refused.
    tsh = marker_ref(ready, "tsh")
    found = json.loads(doctor.post(url(ready, "live_exams", chart.sysid), {"q": "tsh"}).content)["results"]
    assert tsh in [item["value"] for item in found]
    outside = doctor.post(
        created["Location"],
        {
            "revision": info.header.revision,
            "clinical_indication": info.clinical_indication,
            "action": "markers",
            "markers": ["g:00000000-0000-0000-0000-000000000000"],
        },
    )
    assert outside.status_code == 400 and "Escolha uma opção da lista." in outside.content.decode()
    info = current(ready, order_id)
    assert (
        doctor.post(
            created["Location"],
            {
                "revision": info.header.revision,
                "clinical_indication": info.clinical_indication,
                "action": "markers",
                "markers": [tsh],
            },
        ).status_code
        == 302
    )
    info = current(ready, order_id)
    assert [item.marker_code for item in info.items][-1] == "tsh"
    assert doctor.get(url(ready, "lab_order_print", order_id)).status_code == 404, "a draft is not printed"
    to_issue = doctor.post(
        created["Location"],
        {"revision": info.header.revision, "clinical_indication": info.clinical_indication, "action": "issue"},
    )
    assert to_issue.status_code == 302 and to_issue["Location"] == url(ready, "lab_order_issue", order_id)
    confirm = doctor.get(to_issue["Location"])
    assert confirm.status_code == 200 and "7 exames" in confirm.content.decode()
    issued = doctor.post(to_issue["Location"], {"revision": info.header.revision})
    assert issued.status_code == 302 and issued["Location"] == url(ready, "lab_order", order_id)
    view = doctor.get(issued["Location"]).content.decode()
    assert "Emitido" in view and "&lt;script&gt;x&lt;/script&gt; rastreio" in view and "<script>x</script>" not in view
    assert doctor.get(url(ready, "lab_order_edit", order_id))["Location"] == url(ready, "lab_order", order_id)
    printed = doctor.get(url(ready, "lab_order_print", order_id))
    text = printed.content.decode()
    assert printed.status_code == 200 and "Maria Exame" in text and "Perfil lipídico" in text and "Dra. Ana" in text
    assert current(ready, order_id).header.seal_digest
    with ready.as_user(ready.a.doctor):
        assert set(AccessLog.objects.filter(target_id=order_id).values_list("action", flat=True)) == {
            "view_lab_order",
            "print_lab_order",
        }


# ------------------------------------------------------------------ the order inside the encounter (#352)


def encounter_with_text(ready, chart):
    from .helpers import save, start

    encounter = start(ready, chart)
    save(ready, encounter, "med_records.free_text", text="queixa")
    with ready.as_user(ready.a.doctor) as doctor:
        return service().encounter(actor=doctor, encounter_id=encounter.header.sysid)


def editor_post(ready, client, encounter_id, action, **fields):
    """What the editor sends: its one stored card, the action and the lab order's fields."""
    with ready.as_user(ready.a.doctor) as doctor:
        info = service().encounter(actor=doctor, encounter_id=encounter_id)
    (section,) = info.sections
    data = {
        "action": action,
        "revision": info.header.revision,
        "idempotency_key": f"editor-{action}",
        "cards": 1,
        "s0-section": section.sysid,
        "s0-text": section.text,
    }
    data.update(fields)
    return client.post(url(ready, "encounter_edit", encounter_id), data)


def encounter_orders(ready, chart, encounter_id):
    with ready.as_user(ready.a.doctor) as doctor:
        return [
            order
            for order in service().lab_orders(actor=doctor, chart_id=chart.sysid)
            if order.encounter_id == encounter_id
        ]


def test_the_order_is_written_in_the_encounter_editor_and_issued_with_the_signature(ready, chart):
    encounter = encounter_with_text(ready, chart)
    encounter_id = encounter.header.sysid
    doctor = client_for(ready.a.doctor)
    editor = doctor.get(url(ready, "encounter_edit", encounter_id)).content.decode()
    panels_url = url(ready, "encounter_lab_panels", encounter_id)
    assert f'data-deferred-url="{panels_url}"' in editor and 'name="lab-exams"' in editor
    panels = doctor.get(panels_url, headers={"X-Skeleton-Fragment": "1"}).content.decode()
    assert 'form="encounter-draft" name="action" value="lab_panel:lipid_profile"' in panels
    assert 'id="encounter-draft"' in editor  # The button saves the text of the page with the panel.
    assert f'data-combobox-source="{url(ready, "live_exams", chart.sysid)}"' in editor
    assert url(ready, "lab_order_new", chart.sysid) not in editor  # No other page to order from the encounter.

    tsh = marker_ref(ready, "tsh")
    refused = editor_post(ready, doctor, encounter_id, "save", **{"lab-exams": ["g:not-a-marker"]})
    assert refused.status_code == 400 and "Escolha uma opção da lista." in refused.content.decode()
    assert encounter_orders(ready, chart, encounter_id) == [], "an exam outside the list writes no order"

    panel = editor_post(
        ready, doctor, encounter_id, "lab_panel:lipid_profile", **{"lab-clinical_indication": "rastreio **anual**"}
    )
    assert panel.status_code == 200
    (order,) = encounter_orders(ready, chart, encounter_id)
    info = current(ready, order.sysid)
    assert info.header.item_count == 6 and info.clinical_indication == "rastreio **anual**"
    assert info.header.status == "draft"

    fields = {
        "lab-order": str(order.sysid),
        "lab-revision": info.header.revision,
        "lab-clinical_indication": info.clinical_indication,
        "lab-exams": [tsh],
    }
    assert editor_post(ready, doctor, encounter_id, "save", **fields).status_code == 302
    info = current(ready, order.sysid)
    assert [item.marker_code for item in info.items][-1] == "tsh" and len(info.items) == 7
    page = doctor.get(url(ready, "encounter_edit", encounter_id)).content.decode()
    assert f'value="lab_remove:{info.items[-1].sysid}"' in page

    fields.update({"lab-revision": info.header.revision, "lab-exams": []})
    removed = editor_post(ready, doctor, encounter_id, f"lab_remove:{info.items[-1].sysid}", **fields)
    assert removed.status_code == 200 and len(current(ready, order.sysid).items) == 6

    review = editor_post(
        ready, doctor, encounter_id, "sign", **{**fields, "lab-revision": current(ready, order.sysid).header.revision}
    )
    assert review.status_code == 302
    confirm = doctor.get(review["Location"]).content.decode()
    assert f"O pedido de exames {order.code}, com 6 exames, é emitido." in confirm
    with ready.as_user(ready.a.doctor) as actor:
        revision = service().encounter(actor=actor, encounter_id=encounter_id).header.revision
    signed = doctor.post(review["Location"], {"revision": revision}, follow=True)
    assert signed.status_code == 200 and f"Pedido de exames {order.code} emitido." in signed.content.decode()
    issued = current(ready, order.sysid)
    assert issued.header.status == "issued" and issued.header.seal_digest and issued.document is not None


def test_an_encounter_without_exams_writes_no_order(ready, chart):
    encounter = encounter_with_text(ready, chart)
    doctor = client_for(ready.a.doctor)
    assert editor_post(ready, doctor, encounter.header.sysid, "save").status_code == 302
    assert encounter_orders(ready, chart, encounter.header.sysid) == []


def test_a_stale_order_in_the_editor_saves_nothing(ready, chart):
    encounter = encounter_with_text(ready, chart)
    encounter_id = encounter.header.sysid
    doctor = client_for(ready.a.doctor)
    editor_post(ready, doctor, encounter_id, "lab_panel:lipid_profile")
    (order,) = encounter_orders(ready, chart, encounter_id)
    stale = current(ready, order.sysid).header.revision - 1
    response = editor_post(
        ready,
        doctor,
        encounter_id,
        "save",
        **{"lab-order": str(order.sysid), "lab-revision": stale, "lab-clinical_indication": "mudou", "s0-text": "x"},
    )
    assert response.status_code == 400 and "O registro mudou" in response.content.decode()
    assert current(ready, order.sysid).clinical_indication == ""
    with ready.as_user(ready.a.doctor) as actor:
        assert service().encounter(actor=actor, encounter_id=encounter_id).sections[0].text == "queixa"


def test_the_exam_search_route_answers_options_by_post_only(ready, chart, caplog):
    address = url(ready, "live_exams", chart.sysid)
    doctor = client_for(ready.a.doctor)
    tsh = marker_ref(ready, "tsh")
    assert doctor.get(address, {"q": "tsh"}).status_code == 405
    with caplog.at_level(logging.DEBUG):
        found = doctor.post(address, {"q": "tireo"})
    assert found.status_code == 200 and "no-store" in found["Cache-Control"] and "tireo" not in caplog.text
    by_ref = {item["value"]: item for item in json.loads(doctor.post(address, {"q": "tsh"}).content)["results"]}
    assert tsh in by_ref and by_ref[tsh]["label"]
    assert json.loads(doctor.post(address, {"q": "zzzz"}).content)["results"] == []
    for user in (ready.b.doctor, ready.a.reception):
        assert client_for(user).post(address, {"q": "tsh"}).status_code in (403, 404)


def test_the_pages_refuse_who_cannot_order(ready, chart):
    order = lipid_order(ready, chart)
    order_id = order.header.sysid
    for user in (ready.a.reception, ready.b.doctor):
        client = client_for(user)
        for name in ("lab_order", "lab_order_edit", "lab_order_issue"):
            assert client.get(url(ready, name, order_id)).status_code in (403, 404), (user, name)
        assert client.post(url(ready, "lab_order_new", chart.sysid), {"idempotency_key": "x"}).status_code in (403, 404)
    admin = client_for(ready.a.admin)
    assert admin.get(url(ready, "lab_order_edit", order_id))["Location"] == url(ready, "lab_order", order_id)
    assert admin.get(url(ready, "lab_order_issue", order_id)).status_code == 404
    with isolated_registries():
        register_lab_scope("med_records.test_scope", _only(markers=frozenset({"glucose_fasting"})))
        doctor = client_for(ready.a.doctor)
        page = doctor.get(url(ready, "lab_order_edit", order_id)).content.decode()
        assert 'value="panel:lipid_profile"' not in page, "a panel outside the scope is not offered"
        refused = doctor.post(
            url(ready, "lab_order_edit", order_id),
            {"revision": order.header.revision, "clinical_indication": "", "action": "panel:thyroid"},
        )
        assert refused.status_code == 400 and "regra da clínica" in refused.content.decode()
        failed = doctor.post(
            url(ready, "lab_order_issue", order_id), {"revision": current(ready, order_id).header.revision}
        )
        assert failed.status_code == 409 and "regra da clínica" in failed.content.decode()
