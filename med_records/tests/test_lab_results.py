"""Lab results (#188): the set, the photographed range, the seal, the correction and the pregnancy providers."""

import io
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.testing.events import capture_events
from skeleton.testing.sealing import assert_sealed_contract
from skeleton.testing.service_api import (
    assert_denied_as_not_found,
    assert_rejects_other_actor,
    assert_unavailable_when_disabled,
)

from ..extension import isolated_registries
from ..models import AccessLog, LabResult, LabResultSet
from ..service_api import RecordsService, lab_results_extra, register_pregnancy_status_provider
from .helpers import grant_admin_reading, new_patient, open_chart, prepare

CATALOG = Path(__file__).resolve().parents[1] / "refdata" / "lab_catalog_v1.csv"
PAYLOAD = {"code", "chart", "patient", "status", "supersedes", "seal_digest"}
PDF = b"%PDF-1.4\n%%EOF\n"
FERRITIN_SOURCE = "Intervalo de referência laboratorial usual em adultos"


def service():
    return RecordsService()


def today():
    """Today at the clinic (A's practice in São Paulo, #217): the last collection day its pages accept.

    Not ``timezone.localdate()``, the instance's (UTC), which is already tomorrow after 21h there.
    """
    return timezone.localtime(timezone.now(), ZoneInfo("America/Sao_Paulo")).date()


def years_ago(years):
    return date(today().year - years, 1, 1)


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    # The administrator plays another professional of the archive here: she reads it once granted (#218).
    grant_admin_reading(clinic)
    call_command("load_lab_catalog", str(CATALOG), "--version", "v1", "--confirm")
    return clinic


@pytest.fixture
def chart(ready):
    """The chart of a woman of 30 years."""
    patient = new_patient(ready, full_name="Maria Resultado", sex="female", birth_date=years_ago(30))
    return open_chart(ready, patient)


def archive_of(clinic):
    with clinic.as_user(clinic.a.doctor) as doctor:
        (archive,) = service().archives(actor=doctor)
    return archive.sysid


def marker_ref(clinic, code):
    archive = archive_of(clinic)
    with clinic.as_user(clinic.a.doctor) as doctor:
        found = service().lab_markers(actor=doctor, archive_id=archive, query=code.replace("_", " "))
    return next(item.ref for item in found if item.code == code)


def draft(clinic, chart, key="results", user=None, **values):
    values.setdefault("collected_on", today())
    with clinic.as_user(user or clinic.a.doctor) as actor:
        return service().draft_lab_results(actor=actor, chart_id=chart.sysid, idempotency_key=key, **values)


def put(clinic, info, code, value=None, user=None, **values):
    ref = values.pop("ref", None) or marker_ref(clinic, code)
    with clinic.as_user(user or clinic.a.doctor) as actor:
        return service().set_lab_result(
            actor=actor,
            result_set_id=info.header.sysid,
            marker_ref=ref,
            value=value,
            expected_revision=info.header.revision,
            **values,
        )


def confirm(clinic, info, user=None):
    with clinic.as_user(user or clinic.a.doctor) as actor:
        return service().confirm_lab_results(
            actor=actor, result_set_id=info.header.sysid, expected_revision=info.header.revision
        )


def read(clinic, info, user=None):
    with clinic.as_user(user or clinic.a.doctor) as actor:
        return service().lab_result_set(actor=actor, result_set_id=info.header.sysid)


def result(info, code):
    return next(item for item in info.results if item.marker_code == code)


def load_v2(tmp_path, old, new):
    changed = tmp_path / "v2.csv"
    changed.write_text(CATALOG.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
    call_command("load_lab_catalog", str(changed), "--version", "v2", "--confirm")


# ------------------------------------------------------------------------------ the result set


def test_a_low_ferritin_of_a_woman_of_30_is_photographed_and_sealed(ready, chart):
    first = draft(ready, chart, lab_name="  Laboratório   Central ")
    header = first.header
    assert header.code.startswith("R") and len(header.code) == 9 and header.status == "draft"
    assert (first.sex, first.age_months, first.pregnancy, first.lab_name) == (
        "female",
        (today().year - years_ago(30).year) * 12 + today().month - 1,
        "none",
        "Laboratório Central",
    )
    assert first.writable and first.results == () and first.pending == ()
    assert draft(ready, chart).header.sysid == header.sysid, "the same key gives the same draft"
    entered = put(ready, first, "ferritin", "10,5")
    ferritin = result(entered, "ferritin")
    assert (ferritin.value, ferritin.flag, ferritin.unit) == ("10.5", "low", "ng/mL")
    assert (ferritin.range_low, ferritin.range_high, ferritin.range_label) == ("15", "150", "Mulher adulta")
    assert ferritin.range_source.startswith(FERRITIN_SOURCE) and ferritin.range_ref.startswith("g:")
    assert entered.header.revision > header.revision and entered.header.result_count == 1
    with ready.as_user(ready.a.doctor) as doctor, capture_events() as events:
        confirmed = service().confirm_lab_results(
            actor=doctor, result_set_id=entered.header.sysid, expected_revision=entered.header.revision
        )
    assert confirmed.header.status == "confirmed" and confirmed.header.seal_digest and not confirmed.writable
    assert confirmed.header.confirmed_at is not None
    (event,) = [item for item in events if item.event_type == "med_records.lab_results_confirmed"]
    data = dict(event.data)
    assert set(data) == PAYLOAD and data["status"] == "confirmed" and data["supersedes"] is None
    assert data["code"] == confirmed.header.code and data["chart"] == str(chart.sysid)
    published = repr([item.data for item in events])
    assert "10.5" not in published and "ferritin" not in published and "Ferritina" not in published


def test_a_new_catalog_version_does_not_change_a_confirmed_set(ready, chart, tmp_path):
    confirmed = confirm(ready, put(ready, draft(ready, chart), "ferritin", "14"))
    load_v2(tmp_path, ";15;150;Mulher adulta;", ";10;200;Mulher adulta;")
    again = read(ready, confirmed)
    ferritin = result(again, "ferritin")
    assert (ferritin.range_low, ferritin.range_high, ferritin.flag) == ("15", "150", "low")
    assert again.header.seal_digest == confirmed.header.seal_digest
    newer = put(ready, draft(ready, chart, "newer"), "ferritin", "14")
    current = result(newer, "ferritin")
    assert (current.range_low, current.range_high, current.flag) == ("10", "200", "normal")
    assert current.range_ref != ferritin.range_ref


def test_a_marker_without_a_fitting_range_is_unknown(ready, chart):
    archive = archive_of(ready)
    with ready.as_user(ready.a.doctor) as doctor:
        own = service().create_lab_marker(
            actor=doctor,
            archive_id=archive,
            code="omega3_index",
            name="Índice ômega-3",
            unit="%",
            idempotency_key="o",
        )
    info = put(ready, draft(ready, chart), "omega3_index", "6.1", ref=own.ref)
    own_result = result(info, "omega3_index")
    assert (own_result.flag, own_result.range_ref, own_result.range_low, own_result.range_high) == (
        "unknown",
        "",
        "",
        "",
    )
    child = open_chart(ready, new_patient(ready, full_name="Criança", sex="female", birth_date=years_ago(5)))
    assert result(put(ready, draft(ready, child, "child"), "ferritin", "5"), "ferritin").flag == "unknown"
    nobody = open_chart(ready, new_patient(ready, full_name="Sem nascimento", sex="female"))
    unknown_age = draft(ready, nobody, "no-birth")
    assert unknown_age.age_months is None
    assert result(put(ready, unknown_age, "ferritin", "5"), "ferritin").flag == "unknown"
    qualitative = put(ready, info, "ferritin", value_text="Amostra hemolisada")
    assert (result(qualitative, "ferritin").value, result(qualitative, "ferritin").flag) == ("", "unknown")


def test_the_range_can_be_chosen_and_the_clinic_laboratory_wins(ready, chart):
    archive, ferritin = archive_of(ready), marker_ref(ready, "ferritin")
    with ready.as_user(ready.a.doctor) as doctor:
        own = service().create_lab_range(
            actor=doctor,
            archive_id=archive,
            marker_ref=ferritin,
            lab_name="Laboratório Central",
            sex="female",
            age_min_months=216,
            low="5",
            high="120",
            label="Mulher adulta (lab)",
            idempotency_key="lab",
        )
    other_lab = put(ready, draft(ready, chart, "other", lab_name="Outro"), "ferritin", "10")
    assert result(other_lab, "ferritin").range_low == "15", "another laboratory keeps the catalog's range"
    info = put(ready, draft(ready, chart, lab_name="laboratório central"), "ferritin", "10")
    chosen = result(info, "ferritin")
    assert (chosen.range_ref, chosen.range_low, chosen.flag, chosen.range_source) == (
        own.ref,
        "5",
        "normal",
        "Laboratório Central",
    )
    none = put(ready, info, "ferritin", "10", range_choice="none")
    assert (result(none, "ferritin").flag, result(none, "ferritin").range_ref) == ("unknown", "")
    with ready.as_user(ready.a.doctor) as doctor:
        male = next(
            item
            for item in service().lab_ranges(actor=doctor, archive_id=archive, marker_ref=ferritin)
            if item.sex == "male"
        )
    picked = put(ready, none, "ferritin", "10", range_choice=male.ref)
    assert (result(picked, "ferritin").range_low, result(picked, "ferritin").flag) == ("30", "low")
    tsh_range = next(
        item for item in service_ranges(ready, archive, marker_ref(ready, "tsh")) if item.origin == "catalog"
    )
    with pytest.raises(InvalidInput) as error:
        put(ready, picked, "ferritin", "10", range_choice=tsh_range.ref)
    assert set(error.value.errors) == {"range_choice"}


def service_ranges(clinic, archive, ref):
    with clinic.as_user(clinic.a.doctor) as doctor:
        return service().lab_ranges(actor=doctor, archive_id=archive, marker_ref=ref)


def test_a_rewritten_result_keeps_one_row_and_an_empty_one_leaves(ready, chart):
    info = put(ready, draft(ready, chart), "ferritin", "10")
    info = put(ready, info, "ferritin", Decimal("20"))
    assert [(item.marker_code, item.value, item.flag) for item in info.results] == [("ferritin", "20", "normal")]
    info = put(ready, info, "tsh", 2)
    assert [item.marker_code for item in info.results] == ["ferritin", "tsh"]
    removed = put(ready, info, "ferritin", "", value_text="  ")
    assert [item.marker_code for item in removed.results] == ["tsh"]
    with pytest.raises(Conflict) as stale:
        put(ready, info, "tsh", "3")
    assert stale.value.code == "stale_revision"


# ---------------------------------------------------------------------------------- pregnancy


def _provider(answer):
    def provider(*, actor, patient_id, on):
        return answer

    return provider


def test_the_pregnancy_provider_chooses_the_t2_range(ready, chart):
    with isolated_registries():
        register_pregnancy_status_provider("med_records.test_pregnancy", _provider("t2"))
        info = draft(ready, chart, pregnancy="none")
        assert info.pregnancy == "t2", "the provider wins over what was informed"
        glucose = result(put(ready, info, "glucose_fasting", "92"), "glucose_fasting")
        assert (glucose.flag, glucose.range_high, glucose.range_label) == ("high", "91", "Gestante")
        tsh = result(put(ready, read(ready, info), "tsh", "3.5"), "tsh")
        assert (tsh.range_low, tsh.range_high, tsh.flag) == ("0.2", "3", "high")
    with isolated_registries():
        register_pregnancy_status_provider("med_records.test_pregnancy", _provider(None))
        assert draft(ready, chart, "not-pregnant", pregnancy="t2").pregnancy == "none"
    not_pregnant = put(ready, draft(ready, chart, "plain"), "glucose_fasting", "92")
    assert result(not_pregnant, "glucose_fasting").flag == "normal"


def test_without_a_provider_the_form_informs_the_trimester(ready, chart):
    informed = draft(ready, chart, pregnancy="t2")
    assert informed.pregnancy == "t2"
    assert result(put(ready, informed, "glucose_fasting", "92"), "glucose_fasting").flag == "high"
    with isolated_registries():

        def broken(*, actor, patient_id, on):
            raise RuntimeError("down")

        register_pregnancy_status_provider("med_records.test_broken", broken)
        register_pregnancy_status_provider("med_records.test_invalid", _provider("nine months"))
        assert draft(ready, chart, "fallback", pregnancy="t3").pregnancy == "t3", "a failing provider falls back"
    man = open_chart(ready, new_patient(ready, full_name="João", sex="male", birth_date=years_ago(40)))
    with isolated_registries():
        register_pregnancy_status_provider("med_records.test_pregnancy", _provider("t2"))
        assert draft(ready, man, "man").pregnancy == "none"
    with pytest.raises(InvalidInput) as error:
        draft(ready, man, "man-t2", pregnancy="t2")
    assert set(error.value.errors) == {"pregnancy"}
    with pytest.raises(ValueError):
        register_pregnancy_status_provider("med_patients.not_mine", _provider(None))


# ----------------------------------------------------------------------------- the lab order


def test_results_from_an_issued_order_bring_its_markers(ready, chart):
    with ready.as_user(ready.a.doctor) as doctor:
        order = service().draft_lab_order(actor=doctor, chart_id=chart.sysid, idempotency_key="order")
        order = service().add_lab_order_items(
            actor=doctor, order_id=order.header.sysid, panel_code="thyroid", expected_revision=order.header.revision
        )
        with pytest.raises(InvalidInput) as error:
            service().draft_lab_results(
                actor=doctor,
                chart_id=chart.sysid,
                collected_on=today(),
                order_id=order.header.sysid,
                idempotency_key="d",
            )
        assert set(error.value.errors) == {"order_id"}, "a draft order receives no results"
        issued = service().issue_lab_order(
            actor=doctor, order_id=order.header.sysid, expected_revision=order.header.revision
        )
    info = draft(ready, chart, order_id=issued.header.sysid)
    assert info.header.order_id == issued.header.sysid
    assert [item.code for item in info.pending] == ["tsh", "free_t4"]
    info = put(ready, info, "tsh", "2,1", ref=info.pending[0].ref)
    assert [item.code for item in info.pending] == ["free_t4"] and info.results[0].value == "2.1"
    other = open_chart(ready, new_patient(ready, full_name="Outra"))
    with pytest.raises(InvalidInput) as error:
        draft(ready, other, "other-chart", order_id=issued.header.sysid)
    assert set(error.value.errors) == {"order_id"}
    assert confirm(ready, info).pending == ()


def test_the_report_is_a_chart_attachment(ready, chart):
    with ready.as_user(ready.a.doctor) as doctor:
        attachment = service().attach_to_chart(
            actor=doctor, chart_id=chart.sysid, filename="laudo.pdf", stream=io.BytesIO(PDF)
        )
    info = draft(ready, chart, attachment_id=attachment.sysid)
    assert info.attachment_id == attachment.sysid
    with pytest.raises(InvalidInput) as error:
        draft(ready, chart, "unknown-attachment", attachment_id=uuid4())
    assert set(error.value.errors) == {"attachment_id"}


# -------------------------------------------------------------------------------- refusals


def test_invalid_values_are_refused_without_repeating_them(ready, chart):
    info = draft(ready, chart)
    for values, field in (
        ({"value": "dez vírgula cinco"}, "value"),
        ({"value": 10.5}, "value"),
        ({"value": "1.23456"}, "value"),
        ({"value": "1e3"}, "value"),
        ({"value": "1", "value_text": "x" * 201}, "value_text"),
        ({"value": "1", "range_choice": "g:x"}, "range_choice"),
    ):
        with pytest.raises(InvalidInput) as error:
            put(ready, info, "ferritin", **values)
        assert set(error.value.errors) == {field}, values
        assert "dez" not in str(error.value.errors) and "1.23456" not in str(error.value.errors)
    for ref in ("ferritin", f"g:{uuid4()}"):
        with pytest.raises(InvalidInput) as error:
            put(ready, info, "ferritin", "1", ref=ref)
        assert set(error.value.errors) == {"marker_ref"}
    for values, field in (
        ({"collected_on": today() + timedelta(days=1)}, "collected_on"),
        ({"collected_on": years_ago(31)}, "collected_on"),
        ({"collected_on": "2026-01-01"}, "collected_on"),
        ({"lab_name": "x" * 121}, "lab_name"),
        ({"pregnancy": "t4"}, "pregnancy"),
    ):
        with pytest.raises(InvalidInput) as error:
            draft(ready, chart, f"bad-{field}-{len(str(values))}", **values)
        assert set(error.value.errors) == {field}, values
    assert read(ready, info).results == ()


def test_confirming_needs_a_result_and_the_author(ready, chart):
    empty = draft(ready, chart)
    with pytest.raises(Conflict) as error:
        confirm(ready, empty)
    assert error.value.code == "empty"
    info = put(ready, empty, "ferritin", "20")
    # The admin writes the archive but did not write this draft: Forbidden, as for any draft of another person.
    with ready.as_user(ready.a.admin) as admin:
        assert service().lab_result_set(actor=admin, result_set_id=info.header.sysid).results
        assert not service().lab_result_set(actor=admin, result_set_id=info.header.sysid).writable
    for call in (
        lambda: put(ready, info, "ferritin", "30", user=ready.a.admin),
        lambda: confirm(ready, info, user=ready.a.admin),
    ):
        with pytest.raises(Forbidden):
            call()


def test_a_confirmed_set_does_not_change_by_service_model_or_sql(ready, chart):
    confirmed = confirm(ready, put(ready, put(ready, draft(ready, chart), "ferritin", "20"), "tsh", "2"))
    for call in (
        lambda: put(ready, confirmed, "ferritin", "30"),
        lambda: put(ready, confirmed, "ferritin", ""),
        lambda: confirm(ready, confirmed),
    ):
        with pytest.raises(Conflict) as error:
            call()
        assert error.value.code == "confirmed"
    with ready.as_user(ready.a.doctor):
        row = LabResultSet.objects.get(pk=confirmed.header.sysid)
        row.pregnancy = "t2"
        with pytest.raises(Exception, match="(?i)seal"), transaction.atomic():
            row.save()
        child = LabResult.objects.filter(result_set_id=row.pk).first()
        child.value = "99"
        with pytest.raises(Exception, match="(?i)seal"), transaction.atomic():
            child.save()
        with pytest.raises(Exception, match="(?i)seal"), transaction.atomic():
            child.delete()
        for sql in (
            "UPDATE med_records_labresultset SET status = 'draft', revision = revision + 1 WHERE sysid = %s",
            "UPDATE med_records_labresult SET value = '99', revision = revision + 1 WHERE result_set_id = %s",
        ):
            with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(sql, [row.pk])
    assert result(read(ready, confirmed), "ferritin").value == "20"


def test_seal_contract(ready, chart):
    keys = iter(range(100))
    doctor = ready.a.doctor  # acting() opens the doctor's context around make_record and seal.
    tsh = marker_ref(ready, "tsh")

    def make_record():
        # With a report attached: the seal contract changes every frozen column, the attachment too.
        report = service().attach_to_chart(
            actor=doctor, chart_id=chart.sysid, filename="laudo.pdf", stream=io.BytesIO(PDF)
        )
        info = service().draft_lab_results(
            actor=doctor,
            chart_id=chart.sysid,
            collected_on=today(),
            attachment_id=report.sysid,
            idempotency_key=f"s{next(keys)}",
        )
        service().set_lab_result(
            actor=doctor,
            result_set_id=info.header.sysid,
            marker_ref=tsh,
            value="2",
            expected_revision=info.header.revision,
        )
        return LabResultSet.objects.get(pk=info.header.sysid)

    def seal(record):
        service().confirm_lab_results(actor=doctor, result_set_id=record.pk, expected_revision=record.revision)
        return LabResultSet.objects.get(pk=record.pk)

    def make_child(record):
        LabResult(
            organization_id=record.organization_id,
            result_set=record,
            marker_ref=f"g:{uuid4()}",
            marker_code="ferritin",
            marker_name="Ferritina",
            unit="ng/mL",
            value="10",
            position=9,
        ).save()

    assert_sealed_contract(
        LabResultSet,
        make_record=make_record,
        seal=seal,
        acting=lambda: ready.as_user(ready.a.doctor),
        foreign=lambda: ready.as_user(ready.b.doctor, ready.org_b),
        make_child=make_child,
        extra=lab_results_extra,
    )


# ------------------------------------------------------------------------------ the correction


def test_a_correction_supersedes_the_confirmed_set(ready, chart):
    original = confirm(ready, put(ready, put(ready, draft(ready, chart), "ferritin", "10"), "tsh", "2"))
    pending = draft(ready, chart, "pending")
    with ready.as_user(ready.a.doctor) as doctor:
        with pytest.raises(Conflict) as error:
            service().supersede_lab_results(actor=doctor, result_set_id=pending.header.sysid, idempotency_key="p")
        assert error.value.code == "not_confirmed"
        correction = service().supersede_lab_results(
            actor=doctor, result_set_id=original.header.sysid, idempotency_key="fix"
        )
        assert (
            service()
            .supersede_lab_results(actor=doctor, result_set_id=original.header.sysid, idempotency_key="fix")
            .header.sysid
            == correction.header.sysid
        )
    assert correction.header.supersedes_id == original.header.sysid and correction.header.status == "draft"
    assert correction.header.code != original.header.code and correction.writable
    assert [(item.marker_code, item.value, item.range_low) for item in correction.results] == [
        ("ferritin", "10", "15"),
        ("tsh", "2", "0.4"),
    ]
    assert (correction.sex, correction.age_months) == (original.sex, original.age_months)
    fixed = put(ready, correction, "ferritin", "100")
    with ready.as_user(ready.a.doctor) as doctor, capture_events() as events:
        done = service().confirm_lab_results(
            actor=doctor, result_set_id=fixed.header.sysid, expected_revision=fixed.header.revision
        )
    (event,) = [item for item in events if item.event_type == "med_records.lab_results_confirmed"]
    assert dict(event.data)["supersedes"] == str(original.header.sysid)
    assert read(ready, original).header.superseded_by_code == done.header.code
    assert result(read(ready, original), "ferritin").value == "10", "the original never changes"
    ferritin = marker_ref(ready, "ferritin")
    with ready.as_user(ready.a.doctor) as doctor:
        listed = {item.sysid: item for item in service().lab_results(actor=doctor, chart_id=chart.sysid)}
        assert listed[original.header.sysid].superseded_by_code == done.header.code
        assert listed[done.header.sysid].superseded_by_code == ""
        history = service().lab_marker_history(actor=doctor, chart_id=chart.sysid, marker_ref=ferritin)
        assert [(point.code, point.value, point.flag) for point in history] == [(done.header.code, "100", "normal")]
        with pytest.raises(Conflict) as error:
            service().supersede_lab_results(actor=doctor, result_set_id=original.header.sysid, idempotency_key="again")
        assert error.value.code == "superseded"
        late = service().supersede_lab_results(actor=doctor, result_set_id=done.header.sysid, idempotency_key="late")
        rival = service().supersede_lab_results(
            actor=doctor, result_set_id=late.header.supersedes_id, idempotency_key="rival"
        )
    confirm(ready, late)
    with ready.as_user(ready.a.doctor) as doctor:
        with pytest.raises(Conflict) as error:
            service().confirm_lab_results(
                actor=doctor, result_set_id=rival.header.sysid, expected_revision=rival.header.revision
            )
        assert error.value.code == "superseded", "two corrections of the same set are not both confirmed"


# ------------------------------------------------------------------------------- reading


def test_the_history_follows_the_collection_dates(ready, chart, tmp_path):
    older = confirm(
        ready, put(ready, draft(ready, chart, "older", collected_on=today() - timedelta(days=60)), "ferritin", "10")
    )
    newer = confirm(ready, put(ready, draft(ready, chart, "newer"), "ferritin", "40"))
    put(ready, draft(ready, chart, "draft"), "ferritin", "99")
    load_v2(tmp_path, ";15;150;Mulher adulta;", ";10;200;Mulher adulta;")
    current, tsh = marker_ref(ready, "ferritin"), marker_ref(ready, "tsh")
    with ready.as_user(ready.a.doctor) as doctor:
        points = service().lab_marker_history(actor=doctor, chart_id=chart.sysid, marker_ref=current)
        assert [(point.code, point.value, point.flag, point.range_high) for point in points] == [
            (older.header.code, "10", "low", "150"),
            (newer.header.code, "40", "normal", "150"),
        ], "a catalog marker joins its code in every version; drafts stay out"
        assert service().lab_marker_history(actor=doctor, chart_id=chart.sysid, marker_ref=tsh) == ()
        with pytest.raises(NotFound):
            service().lab_marker_history(actor=doctor, chart_id=chart.sysid, marker_ref=f"a:{uuid4()}")


def test_reading_goes_to_the_trail(ready, chart):
    info = confirm(ready, put(ready, draft(ready, chart), "ferritin", "10"))
    ferritin = marker_ref(ready, "ferritin")
    with ready.as_user(ready.a.doctor) as doctor:
        (header,) = service().lab_results(actor=doctor, chart_id=chart.sysid)
        assert header.sysid == info.header.sysid and header.result_count == 1 and header.status == "confirmed"
        assert not AccessLog.objects.filter(action="view_lab_results").exists(), "the list is no read"
        service().lab_result_set(actor=doctor, result_set_id=info.header.sysid)
        service().lab_marker_history(actor=doctor, chart_id=chart.sysid, marker_ref=ferritin)
        rows = set(AccessLog.objects.filter(action="view_lab_results").values_list("target_table", "target_id"))
    assert rows == {("med_records.labresultset", info.header.sysid), ("med_records.patientchart", chart.sysid)}


def _calls(info, chart_id, ref):
    return {
        "lab_result_set": lambda actor: service().lab_result_set(actor=actor, result_set_id=info.header.sysid),
        "lab_results": lambda actor: service().lab_results(actor=actor, chart_id=chart_id),
        "lab_marker_history": lambda actor: service().lab_marker_history(
            actor=actor, chart_id=chart_id, marker_ref=ref
        ),
        "draft_lab_results": lambda actor: service().draft_lab_results(
            actor=actor, chart_id=chart_id, collected_on=today(), idempotency_key="x"
        ),
        "set_lab_result": lambda actor: service().set_lab_result(
            actor=actor,
            result_set_id=info.header.sysid,
            marker_ref=ref,
            value="1",
            expected_revision=info.header.revision,
        ),
        "confirm_lab_results": lambda actor: service().confirm_lab_results(
            actor=actor, result_set_id=info.header.sysid, expected_revision=info.header.revision
        ),
        "supersede_lab_results": lambda actor: service().supersede_lab_results(
            actor=actor, result_set_id=info.header.sysid, idempotency_key="y"
        ),
    }


def test_the_reception_organization_b_and_another_archive_reach_nothing(ready, chart, subtests):
    ferritin = marker_ref(ready, "ferritin")
    info = put(ready, draft(ready, chart), "ferritin", "10")
    calls = _calls(info, chart.sysid, ferritin)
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
            hidden = service().draft_lab_results(
                actor=admin, chart_id=hidden_chart.sysid, collected_on=today(), idempotency_key="h"
            )
        for call in _calls(hidden, hidden_chart.sysid, ferritin).values():
            assert_denied_as_not_found(ready.caller(call, ready.a.doctor))
    with subtests.test("app disabled"):
        for name in ("lab_result_set", "lab_results", "draft_lab_results"):
            assert_unavailable_when_disabled(
                ready.caller(calls[name], ready.a.doctor), disabled=lambda: ready.app_disabled("med_records")
            )
    with subtests.test("other actor"), ready.as_user(ready.a.doctor):
        for call in calls.values():
            assert_rejects_other_actor(lambda c=call: c(ready.a.admin))


# ---------------------------------------------------------------------------------------- pages


def client_for(user):
    from django.test import Client

    client = Client()
    client.force_login(user)
    return client


def url(clinic, name, *args):
    from django.urls import reverse

    return reverse(f"med_records:{name}", args=(clinic.org_a.pk, *args))


def current(clinic, set_id):
    with clinic.as_user(clinic.a.doctor) as doctor:
        return service().lab_result_set(actor=doctor, result_set_id=set_id)


FIVE = ("ferritin", "tsh", "glucose_fasting", "hdl", "vitamin_d_25oh")


def test_the_pages_enter_and_confirm_five_markers(ready, chart):
    import re

    refs = {code: marker_ref(ready, code) for code in FIVE}
    doctor = client_for(ready.a.doctor)
    tab = doctor.get(url(ready, "patient_section", chart.patient_id), {"show": "labs"}).content.decode()
    assert "Lançar resultados" in tab and "Nenhum pedido ou resultado de exame." in tab
    new = doctor.get(url(ready, "lab_results_new", chart.sysid))
    html = new.content.decode()
    assert new.status_code == 200 and "no-store" in new["Cache-Control"]
    assert 'name="pregnancy"' in html, "without a provider the form asks the trimester"
    assert "Maria Resultado" not in re.search(r"<title>(.*?)</title>", html, re.S).group(1)
    future = (today() + timedelta(days=1)).isoformat()
    refused = doctor.post(
        url(ready, "lab_results_new", chart.sysid),
        {"collected_on": future, "pregnancy": "none", "idempotency_key": "k"},
    )
    assert refused.status_code == 400 and "não pode ser futura" in refused.content.decode()
    created = doctor.post(
        url(ready, "lab_results_new", chart.sysid),
        {"collected_on": today().isoformat(), "lab_name": "Lab Central", "pregnancy": "none", "idempotency_key": "k"},
    )
    assert created.status_code == 302
    set_id = created["Location"].rstrip("/").split("/")[-2]
    editor = doctor.get(created["Location"])
    assert editor.status_code == 200 and "no-store" in editor["Cache-Control"]
    searched = doctor.post(
        created["Location"],
        {"revision": current(ready, set_id).header.revision, "action": "search", "query": "ferritina"},
    )
    assert searched.status_code == 200 and f'name="value-{refs["ferritin"]}"' in searched.content.decode()
    assert "ferritina" not in searched.request["QUERY_STRING"]
    values = {"revision": current(ready, set_id).header.revision, "action": "save", "refs": list(refs.values())}
    values.update(
        {f"value-{refs[code]}": value for code, value in zip(FIVE, ("10,5", "2", "92", "55", "nove"), strict=True)}
    )
    bad = doctor.post(created["Location"], values)
    text = bad.content.decode()
    assert bad.status_code == 400 and "nenhum resultado foi gravado" in text and "Use um número" in text
    assert 'aria-invalid="true"' in text and current(ready, set_id).results == (), "all or nothing"
    values[f"value-{refs['vitamin_d_25oh']}"] = "31,2"
    values[f"text-{refs['hdl']}"] = "Jejum de 12 horas"
    assert doctor.post(created["Location"], values).status_code == 302
    info = current(ready, set_id)
    assert [(item.marker_code, item.value) for item in info.results] == [
        ("ferritin", "10.5"),
        ("tsh", "2"),
        ("glucose_fasting", "92"),
        ("hdl", "55"),
        ("vitamin_d_25oh", "31.2"),
    ]
    assert (result(info, "ferritin").flag, result(info, "tsh").flag) == ("low", "normal")
    assert result(info, "hdl").value_text == "Jejum de 12 horas"
    page = doctor.get(created["Location"]).content.decode()
    assert 'value="10,5"' in page and "Abaixo da faixa" in page and "Mulher adulta" in page
    to_confirm = doctor.post(created["Location"], {**values, "revision": info.header.revision, "action": "confirm"})
    assert to_confirm.status_code == 302 and to_confirm["Location"] == url(ready, "lab_results_confirm", set_id)
    confirm_page = doctor.get(to_confirm["Location"])
    assert confirm_page.status_code == 200 and "5 resultados" in confirm_page.content.decode()
    done = doctor.post(to_confirm["Location"], {"revision": current(ready, set_id).header.revision})
    assert done.status_code == 302 and done["Location"] == url(ready, "lab_results", set_id)
    view = doctor.get(done["Location"]).content.decode()
    assert "Resultados confirmados em" in view and "10,5 ng/mL" in view and "15 – 150 ng/mL" in view
    assert doctor.get(url(ready, "lab_results_edit", set_id))["Location"] == url(ready, "lab_results", set_id)
    tab = doctor.get(url(ready, "patient_section", chart.patient_id)).content.decode()
    assert url(ready, "lab_results", set_id) in tab and "Confirmado" in tab
    correction = doctor.get(url(ready, "lab_results_supersede", set_id))
    assert correction.status_code == 200 and "Criar o rascunho da correção" in correction.content.decode()
    key = re.search(r'name="idempotency_key" value="([^"]+)"', correction.content.decode()).group(1)
    fixed = doctor.post(url(ready, "lab_results_supersede", set_id), {"idempotency_key": key})
    assert fixed.status_code == 302 and fixed["Location"].endswith("/edit/") and set_id not in fixed["Location"]
    with ready.as_user(ready.a.doctor):
        assert AccessLog.objects.filter(action="view_lab_results", target_id=set_id).exists()


def test_the_new_page_follows_the_provider_the_order_and_the_sex(ready, chart):
    doctor = client_for(ready.a.doctor)
    with isolated_registries():
        register_pregnancy_status_provider("med_records.test_pregnancy", _provider("t2"))
        page = doctor.get(url(ready, "lab_results_new", chart.sysid)).content.decode()
        assert 'name="pregnancy"' not in page and "informada pelo acompanhamento" in page
        created = doctor.post(
            url(ready, "lab_results_new", chart.sysid), {"collected_on": today().isoformat(), "idempotency_key": "p"}
        )
        assert current(ready, created["Location"].rstrip("/").split("/")[-2]).pregnancy == "t2"
    man = open_chart(ready, new_patient(ready, full_name="João", sex="male", birth_date=years_ago(40)))
    assert 'name="pregnancy"' not in doctor.get(url(ready, "lab_results_new", man.sysid)).content.decode()
    with ready.as_user(ready.a.doctor) as actor:
        order = service().draft_lab_order(actor=actor, chart_id=chart.sysid, idempotency_key="o")
        order = service().add_lab_order_items(
            actor=actor, order_id=order.header.sysid, panel_code="thyroid", expected_revision=order.header.revision
        )
        issued = service().issue_lab_order(
            actor=actor, order_id=order.header.sysid, expected_revision=order.header.revision
        )
    start = f"{url(ready, 'lab_results_new', chart.sysid)}?order={issued.header.sysid}"
    assert start in doctor.get(url(ready, "lab_order", issued.header.sysid)).content.decode()
    form = doctor.get(start).content.decode()
    assert f'<option value="{issued.header.sysid}" selected>' in form
    created = doctor.post(
        start,
        {
            "collected_on": today().isoformat(),
            "order": str(issued.header.sysid),
            "pregnancy": "none",
            "idempotency_key": "from-order",
        },
    )
    editor = doctor.get(created["Location"]).content.decode()
    assert "TSH" in editor and "T4 livre" in editor and "Não lançado" in editor


def test_the_pages_refuse_who_cannot_read_or_write(ready, chart):
    info = put(ready, draft(ready, chart), "ferritin", "10")
    set_id = info.header.sysid
    for user in (ready.a.reception, ready.b.doctor):
        client = client_for(user)
        for name in ("lab_results", "lab_results_edit", "lab_results_confirm", "lab_results_supersede"):
            assert client.get(url(ready, name, set_id)).status_code in (403, 404), (user, name)
        assert client.get(url(ready, "lab_results_new", chart.sysid)).status_code in (403, 404)
    admin = client_for(ready.a.admin)
    assert admin.get(url(ready, "lab_results_edit", set_id))["Location"] == url(ready, "lab_results", set_id)
    assert admin.get(url(ready, "lab_results_confirm", set_id)).status_code == 404
    assert admin.get(url(ready, "lab_results_supersede", set_id)).status_code == 404, "a draft is not corrected"
