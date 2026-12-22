"""The exams on the patient page (#189, #464): the views inside the "Prontuário" tab, the chart of a marker, the highlight, timeline and report."""

import re
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from applications.med_patients.service_api import PatientService
from skeleton.service_api import InvalidInput, NotFound
from skeleton.testing.slots import SLOT_CONTRACT_STEPS, assert_slot_contract, resolve_slot_for

from ..models import AccessLog
from ..service_api import RecordsService
from .helpers import new_patient, open_chart, prepare

CATALOG = Path(__file__).resolve().parents[1] / "refdata" / "lab_catalog_v1.csv"
NAME = "Maria Exames"
UUID_PATH = re.compile(r"^/o/[0-9a-f-]{36}/apps/med_records/(?:[a-z-]+/[0-9a-f-]{36}/?)+$")
# What must never leave the clinical pages: the markers and the values of the three sets below (no bare number:
# a sysid may have one).
CLINICAL = ("Ferritina", "ferritin", "Glicemia", "glucose", "TSH", "tsh", "10.5", "10,5", "ng/mL", "mg/dL", "2,1")


def service():
    return RecordsService()


def ago(days):
    """``days`` before today at the clinic (A's practice in São Paulo, #217), not at the instance (UTC)."""
    return timezone.localtime(timezone.now(), ZoneInfo("America/Sao_Paulo")).date() - timedelta(days=days)


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    call_command("load_lab_catalog", str(CATALOG), "--version", "v1", "--confirm")
    return clinic


def patient_chart(clinic, side=None, name=NAME):
    side = side or clinic.a
    patient = new_patient(clinic, side, full_name=name, sex="female", birth_date=ago(30 * 365))
    return open_chart(clinic, patient, side)


def marker_ref(clinic, code, side=None):
    side = side or clinic.a
    with clinic.as_user(side.doctor, side.organization) as doctor:
        (archive,) = service().archives(actor=doctor)
        found = service().lab_markers(actor=doctor, archive_id=archive.sysid, query=code.replace("_", " "))
    return next(item.ref for item in found if item.code == code)


def confirmed(clinic, chart, days, values, *, side=None, key=None):
    """A confirmed set collected ``days`` ago with ``values`` (marker code or reference -> value)."""
    side = side or clinic.a
    with clinic.as_user(side.doctor, side.organization) as doctor:
        info = service().draft_lab_results(
            actor=doctor, chart_id=chart.sysid, collected_on=ago(days), idempotency_key=key or f"set-{days}"
        )
    for code, value in values.items():
        ref = code if ":" in code else marker_ref(clinic, code, side)
        with clinic.as_user(side.doctor, side.organization) as doctor:
            info = service().set_lab_result(
                actor=doctor,
                result_set_id=info.header.sysid,
                marker_ref=ref,
                value=value,
                expected_revision=info.header.revision,
            )
    with clinic.as_user(side.doctor, side.organization) as doctor:
        return service().confirm_lab_results(
            actor=doctor, result_set_id=info.header.sysid, expected_revision=info.header.revision
        )


@pytest.fixture
def chart(ready):
    """A woman of 30 with three confirmed sets: ferritin low, then in range, then high; glucose up to high."""
    chart = patient_chart(ready)
    confirmed(ready, chart, 90, {"ferritin": "10,5", "glucose_fasting": "85"})
    confirmed(ready, chart, 60, {"ferritin": "40", "glucose_fasting": "95"})
    confirmed(ready, chart, 1, {"ferritin": "200", "glucose_fasting": "120", "tsh": "2,1"})
    return chart


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def tab_url(clinic, chart, organization=None):
    return reverse("med_records:patient_labs", args=((organization or clinic.org_a).pk, chart.patient_id))


def chart_url(clinic, chart, ref, organization=None):
    return reverse(
        "med_records:lab_marker_chart", args=((organization or clinic.org_a).pk, chart.sysid, ref.split(":", 1)[1])
    )


def page_title(html):
    return re.search(r"<title>(.*?)</title>", html, re.S).group(1)


def tab_codes(clinic, user, patient_id, organization=None):
    with clinic.as_user(user, organization) as actor:
        return [tab.code for tab in PatientService().page_tabs(actor=actor, patient_id=patient_id)]


def lab_reads(clinic, chart, **filters):
    """The ``view_lab_results`` rows of the chart's trail, read in A's context."""
    with clinic.as_user(clinic.a.doctor):
        return list(AccessLog.objects.filter(chart_id=chart.sysid, action="view_lab_results", **filters))


# ------------------------------------------------------------------------------------ the service


def test_the_table_puts_the_markers_by_collection_with_trend_and_mark(ready, chart):
    with ready.as_user(ready.a.doctor) as doctor:
        table = service().lab_table(actor=doctor, chart_id=chart.sysid)
    assert [column.collected_on for column in table.columns] == [ago(90), ago(60), ago(1)] and table.set_count == 3
    assert [row.marker_code for row in table.rows] == ["ferritin", "glucose_fasting", "tsh"], "by name"
    ferritin, glucose, tsh = table.rows
    assert [(cell.value, cell.flag) for cell in ferritin.cells] == [("10.5", "low"), ("40", "normal"), ("200", "high")]
    assert (ferritin.trend, ferritin.latest_flag, ferritin.unit) == ("up", "high", "ng/mL")
    assert (glucose.trend, glucose.latest_flag) == ("up", "high")
    assert tsh.cells[:2] == (None, None) and tsh.cells[2].value == "2.1" and tsh.trend == ""
    assert lab_reads(ready, chart, target_id=chart.sysid), "the read goes to the trail"
    with ready.as_user(ready.a.doctor) as doctor:
        newest = service().lab_table(actor=doctor, chart_id=chart.sysid, columns=2)
        summary = service().lab_latest_summary(actor=doctor, chart_id=chart.sysid)
        for columns in (0, 25, "8"):
            with pytest.raises(InvalidInput):
                service().lab_table(actor=doctor, chart_id=chart.sysid, columns=columns)
    assert [column.collected_on for column in newest.columns] == [ago(60), ago(1)] and newest.set_count == 3
    assert newest.rows[0].trend == "up", "the trend reads every set, shown or not"
    assert (summary.collected_on, summary.result_count, summary.out_of_range) == (ago(1), 3, 2)


def test_a_correction_replaces_the_corrected_set_in_the_table_and_drafts_stay_out(ready, chart):
    ferritin_ref = marker_ref(ready, "ferritin")
    with ready.as_user(ready.a.doctor) as doctor:
        last = service().lab_table(actor=doctor, chart_id=chart.sysid).columns[-1]
        correction = service().supersede_lab_results(
            actor=doctor, result_set_id=last.result_set_id, idempotency_key="fix"
        )
        correction = service().set_lab_result(
            actor=doctor,
            result_set_id=correction.header.sysid,
            marker_ref=ferritin_ref,
            value="100",
            expected_revision=correction.header.revision,
        )
        service().confirm_lab_results(
            actor=doctor, result_set_id=correction.header.sysid, expected_revision=correction.header.revision
        )
        service().draft_lab_results(actor=doctor, chart_id=chart.sysid, collected_on=ago(0), idempotency_key="open")
        table = service().lab_table(actor=doctor, chart_id=chart.sysid)
        summary = service().lab_latest_summary(actor=doctor, chart_id=chart.sysid)
    assert [column.code for column in table.columns][-1] == correction.header.code and table.set_count == 3
    ferritin = table.rows[0]
    assert (ferritin.cells[-1].value, ferritin.cells[-1].flag, ferritin.latest_flag) == ("100", "normal", "normal")
    assert summary.result_set_id == correction.header.sysid and summary.out_of_range == 1


def test_who_does_not_read_the_archive_reads_no_table_no_chart_no_summary(ready, chart):
    ref = marker_ref(ready, "ferritin")
    for user in (ready.a.reception, ready.a.finance):
        with ready.as_user(user) as actor:
            for call in (
                lambda: service().lab_table(actor=actor, chart_id=chart.sysid),
                lambda: service().lab_evolution(actor=actor, chart_id=chart.sysid, marker_ref=ref),
                lambda: service().lab_latest_summary(actor=actor, chart_id=chart.sysid),
            ):
                with pytest.raises(NotFound):
                    call()
    with ready.as_user(ready.b.doctor, ready.org_b) as outsider, pytest.raises(NotFound):
        service().lab_table(actor=outsider, chart_id=chart.sysid)


# ------------------------------------------------------------------------------------ the tab


def test_the_exams_are_inside_the_chart_tab_for_who_reads_an_archive_only(ready, chart, subtests):
    with subtests.test("the doctor"):
        codes = tab_codes(ready, ready.a.doctor, chart.patient_id)
        assert "med_records.chart" in codes and "med_records.labs" not in codes
    for role in ("reception", "finance"):
        with subtests.test(role=role):
            assert "med_records.chart" not in tab_codes(ready, getattr(ready.a, role), chart.patient_id)
    with subtests.test("the suite disabled"), ready.app_disabled("med_records"):
        # The records app goes off only with the whole suite (skeleton#1150), the patient page too.
        assert client_for(ready.a.doctor).get(tab_url(ready, chart)).status_code != 200
    with subtests.test("from the chart, beside the line of time"):
        section = reverse("med_records:patient_section", args=(ready.org_a.pk, chart.patient_id))
        html = client_for(ready.a.doctor).get(section).content.decode()
        for view in ("", "&amp;view=orders", "&amp;view=results", "&amp;view=reports"):
            assert f'href="{tab_url(ready, chart)}?archive={chart.archive_id}{view}"' in html, view
        detail = reverse("med_patients:detail", args=(ready.org_a.pk, chart.patient_id))
        html = client_for(ready.a.reception).get(detail).content.decode()
        assert tab_url(ready, chart) not in html


def test_the_tab_shows_the_table_orders_and_sets_and_records_the_read(ready, chart):
    response = client_for(ready.a.doctor).get(tab_url(ready, chart))
    assert response.status_code == 200 and "no-store" in response["Cache-Control"]
    html = response.content.decode()
    assert NAME not in page_title(html) and not any(term in page_title(html) for term in CLINICAL)
    nav = re.search(r'<nav class="link-tabs" aria-label="Seções do paciente">(.*?)</nav>', html, re.S).group(1)
    assert re.findall(r'aria-current="page">(?:<svg.*?</svg>)?([^<]+)</a>', nav, re.S) == ["Prontuário"]
    table = re.search(r'<table class="lab-grid">(.*?)</table>', html, re.S).group(1)
    assert table.index("Ferritina") < table.index("Glicemia de jejum") < table.index("TSH")
    assert 'lab-grid-out">10,5</span> <span class="lab-out-mark">baixo</span>' in table
    assert 'lab-grid-out">200</span> <span class="lab-out-mark">alto</span>' in table
    assert ">40</span>" in table and 'lab-grid-out">40' not in table
    assert table.count("Subiu") == 2 and "Sem tendência" in table and "Sem resultado" in table
    links = re.findall(r'href="([^"]+)"', table)
    assert chart_url(ready, chart, marker_ref(ready, "ferritin")) in links
    assert all(UUID_PATH.match(link) for link in links), "links carry only sysids"
    assert "Pedir exames" in html and "Lançar resultados" in html
    # One view at a time (#464): the orders and the sets have their own.
    assert "Pedidos de exames" not in html and "Resultados de exames</h2>" not in html
    for view, heading in (("orders", "Pedidos de exames"), ("results", "Resultados de exames")):
        shown = client_for(ready.a.doctor).get(tab_url(ready, chart), {"view": view}).content.decode()
        assert f"{heading}</h2>" in shown and "lab-grid" not in shown, view
    assert client_for(ready.a.doctor).get(tab_url(ready, chart), {"view": "x"}).status_code == 200
    assert len(lab_reads(ready, chart, actor_id=ready.a.doctor.pk, target_id=chart.sysid)) == 1
    client_for(ready.a.doctor).get(tab_url(ready, chart))
    assert len(lab_reads(ready, chart, actor_id=ready.a.doctor.pk)) == 1, "one row in 5 minutes"


def test_the_tab_without_chart_or_results_says_so(ready):
    chart = patient_chart(ready, name="Sem Resultados")
    html = client_for(ready.a.doctor).get(tab_url(ready, chart)).content.decode()
    assert "Nenhum resultado confirmado." in html and "lab-grid" not in html
    other = new_patient(ready, full_name="Sem Prontuário")
    response = client_for(ready.a.doctor).get(reverse("med_records:patient_labs", args=(ready.org_a.pk, other.sysid)))
    assert response.status_code == 200 and "ainda não tem prontuário" in response.content.decode()


def test_the_tab_and_the_chart_answer_404_to_who_does_not_read_the_archive(ready, chart, subtests):
    ref = marker_ref(ready, "ferritin")
    addresses = {"tab": tab_url(ready, chart), "chart": chart_url(ready, chart, ref)}
    for role in ("reception", "finance"):
        for name, address in addresses.items():
            with subtests.test(role=role, page=name):
                assert client_for(getattr(ready.a, role)).get(address).status_code == 404
    for name, address in addresses.items():
        with subtests.test(role="doctor of B", page=name):
            foreign = address.replace(str(ready.org_a.pk), str(ready.org_b.pk))
            assert client_for(ready.b.doctor).get(foreign).status_code == 404
    with subtests.test("a marker that does not exist"):
        missing = reverse("med_records:lab_marker_chart", args=(ready.org_a.pk, chart.sysid, chart.sysid))
        assert client_for(ready.a.doctor).get(missing).status_code == 404


# ------------------------------------------------------------------------------------ the chart


def test_the_chart_draws_the_svg_with_the_band_and_a_table_with_the_same_values(ready, chart):
    address = chart_url(ready, chart, marker_ref(ready, "ferritin"))
    assert UUID_PATH.match(address)
    response = client_for(ready.a.doctor).get(address)
    assert response.status_code == 200 and "no-store" in response["Cache-Control"]
    html = response.content.decode()
    title = page_title(html)
    assert NAME not in title and not any(term in title for term in CLINICAL)
    svg = re.search(r"<svg class=\"line-chart\".*?</svg>", html, re.S).group(0)
    assert 'role="img"' in svg and '<title id="lab-chart-title">Evolução de Ferritina</title>' in svg
    assert "3 resultados numéricos" in svg and "2 fora da faixa de referência" in svg
    assert svg.count('class="line-chart-point line-chart-point-out"') == 2 and svg.count("<circle") == 1
    assert '<g class="line-chart-band" aria-hidden="true"><rect' in svg and "<path" in svg
    assert "style=" not in svg and "<script" not in svg
    values = re.search(r'<table><caption class="sr-only">Valores do gráfico</caption>(.*?)</table>', html, re.S).group(
        1
    )
    for text in ("10,5 ng/mL", "40 ng/mL", "200 ng/mL", "15 – 150 ng/mL", "Abaixo da faixa", "Acima da faixa"):
        assert text in values
    assert values.count("<tr>") == 4
    assert lab_reads(ready, chart, actor_id=ready.a.doctor.pk, target_id=chart.sysid)


def test_the_chart_of_an_own_marker_and_of_a_qualitative_result(ready, chart):
    with ready.as_user(ready.a.doctor) as doctor:
        (archive,) = service().archives(actor=doctor)
        omega = service().create_lab_marker(
            actor=doctor,
            archive_id=archive.sysid,
            code="omega3_index",
            name="Índice ômega-3",
            unit="%",
            idempotency_key="omega",
        )
    confirmed(ready, chart, 2, {omega.ref: "6,5"}, key="omega-1")
    html = client_for(ready.a.doctor).get(chart_url(ready, chart, omega.ref)).content.decode()
    assert "<h1>Índice ômega-3</h1>" in html and "6,5 %" in html and "<svg" in html
    tsh_ref = marker_ref(ready, "tsh")
    with ready.as_user(ready.a.doctor) as doctor:
        info = service().draft_lab_results(
            actor=doctor, chart_id=chart.sysid, collected_on=ago(3), idempotency_key="text"
        )
        info = service().set_lab_result(
            actor=doctor,
            result_set_id=info.header.sysid,
            marker_ref=tsh_ref,
            value_text="Amostra hemolisada",
            expected_revision=info.header.revision,
        )
        service().confirm_lab_results(
            actor=doctor, result_set_id=info.header.sysid, expected_revision=info.header.revision
        )
    html = client_for(ready.a.doctor).get(chart_url(ready, chart, tsh_ref)).content.decode()
    assert "Amostra hemolisada" in html and html.count("<circle") == 1, "the qualitative result is only in the table"


# ------------------------------------------------------------------------------------ timeline, report, highlight


def lab_order(clinic, chart):
    ferritin_ref = marker_ref(clinic, "ferritin")
    with clinic.as_user(clinic.a.doctor) as doctor:
        order = service().draft_lab_order(actor=doctor, chart_id=chart.sysid, idempotency_key="order")
        order = service().add_lab_order_items(
            actor=doctor,
            order_id=order.header.sysid,
            marker_refs=(ferritin_ref,),
            expected_revision=order.header.revision,
        )
        return service().issue_lab_order(
            actor=doctor, order_id=order.header.sysid, expected_revision=order.header.revision
        )


def test_the_timeline_and_the_data_report_say_dates_codes_and_situation_only(ready, chart):
    order = lab_order(ready, chart)
    with ready.as_user(ready.a.doctor) as doctor:
        sets = service().lab_results(actor=doctor, chart_id=chart.sysid)
        timeline = PatientService().timeline(actor=doctor, patient_id=chart.patient_id, page_size=50).items
    ours = [entry for entry in timeline if entry.source == "med_records.records"]
    titles = [entry.title for entry in ours]
    assert titles.count("Exames pedidos") == 1 and titles.count("Resultados lançados") == 3
    assert {entry.url_args for entry in ours if entry.kind == "lab_order"} == {(str(order.header.sysid),)}
    assert {entry.url_args[0] for entry in ours if entry.kind == "lab_results"} == {str(item.sysid) for item in sets}
    assert not any(term in repr(ours) for term in CLINICAL)
    with ready.as_user(ready.a.admin) as admin:
        report = PatientService().data_report(actor=admin, patient_id=chart.patient_id)
    (section,) = [item for item in report.sections if item.code == "med_records.records"]
    lines = dict(section.lines)
    assert lines[f"Pedido de exames {order.header.code}"].endswith(" · Emitido")
    for item in sets:
        assert lines[f"Resultados de exames {item.code}"] == f"{item.collected_on:%Y-%m-%d} · Confirmado"
    assert not any(term in repr(section) for term in CLINICAL)
    with ready.as_user(ready.a.reception) as actor:
        timeline = PatientService().timeline(actor=actor, patient_id=chart.patient_id, page_size=50).items
    assert not [entry for entry in timeline if entry.source == "med_records.records"]


def test_the_highlight_counts_the_newest_values_out_of_range_for_who_reads_the_chart(ready, chart):
    lists = reverse("med_records:lists", args=(ready.org_a.pk, chart.sysid))
    html = client_for(ready.a.doctor).get(lists).content.decode()
    strip = re.search(r'<div class="clinical-strip-highlights".*?</section>', html, re.S).group(0)
    assert (
        "Fora da faixa" in strip and ">2<" in strip and "exames" in strip and "No último valor de cada exame" in strip
    )
    text = re.sub(r"<[^>]+>", " ", strip)
    assert f'href="{tab_url(ready, chart)}"' in strip and not any(term in text for term in CLINICAL)
    found = resolve_slot_for(
        "med_records.clinical_highlights",
        actor=ready.a.reception,
        organization=ready.org_a,
        patient_id=chart.patient_id,
        chart_id=chart.sysid,
    )
    assert not [item for item in found if item.contribution.name == "med_records.labs_out_of_range"]
    calm = patient_chart(ready, name="Paciente Na Faixa")
    confirmed(ready, calm, 5, {"ferritin": "40"}, key="calm")
    html = client_for(ready.a.doctor).get(reverse("med_records:lists", args=(ready.org_a.pk, calm.sysid))).content
    assert "Fora da faixa" not in html.decode(), "nothing out of range, nothing to show"


# ------------------------------------------------------------------------------------ the core's slot kit


@pytest.fixture
def both(ready):
    person = ready.shared_person("labs-slots", ("professionals",))
    scenario = SimpleNamespace(a=ready.org_a, b=ready.org_b, admin_a=ready.a.admin)
    return SimpleNamespace(clinic=ready, person=person, scenario=scenario)


def labs_subject(both, organization):
    clinic = both.clinic
    side = clinic.side(organization)
    chart = patient_chart(clinic, side, name="Paciente do Contrato")
    confirmed(clinic, chart, 1, {"ferritin": "200"}, side=side, key=f"contract-{chart.sysid}")
    return {"patient_id": chart.patient_id, "chart_id": chart.sysid}


@pytest.mark.parametrize(
    ("name", "subject"),
    [("med_records.labs_out_of_range", ("patient_id", "chart_id"))],
)
def test_the_contributions_keep_the_core_slot_contract(both, name, subject):
    steps = assert_slot_contract(
        name,
        scenario=both.scenario,
        subject_factory=lambda organization: {
            key: value for key, value in labs_subject(both, organization).items() if key in subject
        },
        allowed_actor=both.person,
        denied_actor=both.clinic.a.reception,
    )
    assert steps == tuple(SLOT_CONTRACT_STEPS)


# ------------------------------------------------------------------ #197: the newest value of each exam

# The doctor's set of the usability test (D4): six exams out of range.
D4 = {
    "cholesterol_total": "238",
    "ldl": "160",
    "hdl": "38",
    "triglycerides": "210",
    "glucose_fasting": "118",
    "hba1c": "6,4",
}


def summary_of(clinic, chart, user=None, organization=None):
    with clinic.as_user(user or clinic.a.doctor, organization) as actor:
        summary = service().lab_latest_summary(actor=actor, chart_id=chart.sysid)
    return (summary.result_count, summary.out_of_range) if summary else None


def highlight(clinic, chart):
    lists = reverse("med_records:lists", args=(clinic.org_a.pk, chart.sysid))
    html = client_for(clinic.a.doctor).get(lists).content.decode()
    found = re.search(r'<div class="clinical-strip-highlights".*?</section>', html, re.S)
    return found.group(0) if found and "Fora da faixa" in found.group(0) else ""


def test_a_newer_set_does_not_hide_the_exams_out_of_range_of_another(ready):
    chart = patient_chart(ready, name="Paciente Dois Conjuntos")
    confirmed(ready, chart, 0, D4, key="doctor")
    assert summary_of(ready, chart) == (6, 6)
    # The nutritionist's set, the same collection day, confirmed after: one exam out of range.
    confirmed(ready, chart, 0, {"ferritin": "35", "vitamin_b12": "420", "vitamin_d_25oh": "18"}, key="nutri")
    assert summary_of(ready, chart) == (9, 7), "the six of the doctor's set stay"
    strip = highlight(ready, chart)
    assert ">7<" in strip and "No último valor de cada exame" in strip


def test_an_exam_leaves_only_when_a_newer_value_is_back_in_range(ready):
    chart = patient_chart(ready, name="Paciente Volta à Faixa")
    confirmed(ready, chart, 30, D4, key="doctor")
    confirmed(ready, chart, 10, {"glucose_fasting": "90", "hba1c": "5,2"}, key="newer")
    assert summary_of(ready, chart) == (6, 4)
    # The same collection day, confirmed later: the newer value of that day counts.
    confirmed(ready, chart, 10, {"glucose_fasting": "130"}, key="same-day")
    assert summary_of(ready, chart) == (6, 5)


def test_an_older_collection_launched_later_changes_nothing_newer(ready):
    chart = patient_chart(ready, name="Paciente Coleta Antiga")
    confirmed(ready, chart, 5, {"glucose_fasting": "90", "ferritin": "40"}, key="newest")
    assert summary_of(ready, chart) == (2, 0) and highlight(ready, chart) == ""
    confirmed(ready, chart, 400, {"glucose_fasting": "150", "ferritin": "5"}, key="old")
    assert summary_of(ready, chart) == (2, 0) and highlight(ready, chart) == ""
    confirmed(ready, chart, 300, {"ldl": "190"}, key="old-ldl")  # An exam only the old collection has counts.
    assert summary_of(ready, chart) == (3, 1)


def test_a_draft_or_a_replaced_set_stays_out_of_the_highlight(ready):
    chart = patient_chart(ready, name="Paciente Correção")
    first = confirmed(ready, chart, 10, {"glucose_fasting": "118"}, key="first")
    ferritin, glucose = marker_ref(ready, "ferritin"), marker_ref(ready, "glucose_fasting")
    with ready.as_user(ready.a.doctor) as doctor:
        draft = service().draft_lab_results(
            actor=doctor, chart_id=chart.sysid, collected_on=ago(0), idempotency_key="draft"
        )
        draft = service().set_lab_result(
            actor=doctor,
            result_set_id=draft.header.sysid,
            marker_ref=ferritin,
            value="5",
            expected_revision=draft.header.revision,
        )
    assert draft.header.status == "draft"
    assert summary_of(ready, chart) == (1, 1), "the draft's ferritin does not count"
    with ready.as_user(ready.a.doctor) as doctor:
        correction = service().supersede_lab_results(
            actor=doctor, result_set_id=first.header.sysid, idempotency_key="fix"
        )
        correction = service().set_lab_result(
            actor=doctor,
            result_set_id=correction.header.sysid,
            marker_ref=glucose,
            value="90",
            expected_revision=correction.header.revision,
        )
        service().confirm_lab_results(
            actor=doctor, result_set_id=correction.header.sysid, expected_revision=correction.header.revision
        )
    assert summary_of(ready, chart) == (1, 0), "the replaced set's glucose does not count"
    assert highlight(ready, chart) == ""


def test_who_does_not_read_the_archive_sees_no_highlight(ready):
    chart = patient_chart(ready, name="Paciente Sigilo")
    confirmed(ready, chart, 0, D4, key="doctor")
    for user, organization in ((ready.a.reception, None), (ready.a.finance, None), (ready.b.doctor, ready.org_b)):
        with pytest.raises(NotFound):
            summary_of(ready, chart, user, organization)
        found = resolve_slot_for(
            "med_records.clinical_highlights",
            actor=user,
            organization=organization or ready.org_a,
            patient_id=chart.patient_id,
            chart_id=chart.sysid,
        )
        assert not [item for item in found if item.contribution.name == "med_records.labs_out_of_range"]
    with ready.as_user(ready.a.admin) as admin:
        other = service().create_archive(
            actor=admin, name="Arquivo restrito", kind="personal", idempotency_key="restrito"
        )
        hidden = service().open_chart(actor=admin, patient_id=chart.patient_id, archive_id=other.sysid)
    with pytest.raises(NotFound):
        summary_of(ready, hidden)  # The doctor does not read the other archive.
    found = resolve_slot_for(
        "med_records.clinical_highlights",
        actor=ready.a.doctor,
        organization=ready.org_a,
        patient_id=chart.patient_id,
        chart_id=hidden.sysid,
    )
    assert not [item for item in found if item.contribution.name == "med_records.labs_out_of_range"]
    assert summary_of(ready, chart) == (6, 6)
