"""Reviews that show what is sealed and the edges of the lab pages (#201).

"Revisar e emitir" shows the text, "Confirmar os resultados" lists the results, the order has one
verification code (the one of its document, on the page and on paper), a lab order draft is discarded
without being deleted, the search of markers neither keeps the term nor drops a row still empty, and
the evolution groups the exams by panel with the collections of one day in one column.
"""

import re
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from skeleton.service_api import Conflict, Forbidden, NotFound

from ..labs import day_columns
from ..models import LabOrder
from ..service_api import RecordsService
from .helpers import new_patient, open_chart, prepare

CATALOG = Path(__file__).resolve().parents[1] / "refdata" / "lab_catalog_v1.csv"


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


@pytest.fixture
def chart(ready):
    patient = new_patient(ready, full_name="Roberto Revisão", sex="male", birth_date=ago(60 * 365))
    return open_chart(ready, patient)


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def url(ready, name, *args, organization=None):
    return reverse(f"med_records:{name}", args=((organization or ready.org_a).pk, *args))


def marker_ref(clinic, code):
    with clinic.as_user(clinic.a.doctor) as doctor:
        (archive,) = service().archives(actor=doctor)
        found = service().lab_markers(actor=doctor, archive_id=archive.sysid, query=code.replace("_", " "))
    return next(item.ref for item in found if item.code == code)


def results_draft(clinic, chart, days=0, key="set", lab_name=""):
    with clinic.as_user(clinic.a.doctor) as doctor:
        return service().draft_lab_results(
            actor=doctor, chart_id=chart.sysid, collected_on=ago(days), lab_name=lab_name, idempotency_key=key
        )


def put(clinic, info, values):
    for code, value in values.items():
        ref = marker_ref(clinic, code)
        with clinic.as_user(clinic.a.doctor) as doctor:
            info = service().set_lab_result(
                actor=doctor,
                result_set_id=info.header.sysid,
                marker_ref=ref,
                value=value,
                expected_revision=info.header.revision,
            )
    return info


def confirmed(clinic, chart, days, values, key, lab_name=""):
    info = put(clinic, results_draft(clinic, chart, days, key, lab_name), values)
    with clinic.as_user(clinic.a.doctor) as doctor:
        return service().confirm_lab_results(
            actor=doctor, result_set_id=info.header.sysid, expected_revision=info.header.revision
        )


def lab_order(clinic, chart, key="order"):
    with clinic.as_user(clinic.a.doctor) as doctor:
        info = service().draft_lab_order(
            actor=doctor, chart_id=chart.sysid, clinical_indication="rastreio anual", idempotency_key=key
        )
        return service().add_lab_order_items(
            actor=doctor, order_id=info.header.sysid, panel_code="thyroid", expected_revision=info.header.revision
        )


# ------------------------------------------------------------------ reviews with the content


def test_the_review_of_a_document_shows_the_text_that_will_be_sealed(ready, chart):
    from .browser import submit

    with ready.as_user(ready.a.doctor) as doctor:
        info = service().draft_document(
            actor=doctor,
            chart_id=chart.sysid,
            kind="med_records.simple_prescription",
            body="Paracetamol 750 mg <b>6/6 h</b>",
            idempotency_key="rx",
        )
    client = client_for(ready.a.doctor)
    edit = url(ready, "document_edit", info.header.sysid)
    review = submit(client, edit, "Revisar e emitir", {"body": "Paracetamol 750 mg <b>de 6/6 h</b>"})
    assert review.status_code == 302
    html = client.get(review["Location"]).content.decode()
    assert "Texto que será emitido" in html and "data-review-body" in html
    assert "Paracetamol 750 mg &lt;b&gt;de 6/6 h&lt;/b&gt;" in html, "the text is the one saved, escaped"
    assert "não serve para medicamentos sujeitos a controle especial" in html
    assert submit(client, review["Location"], "Emitir o documento").status_code == 302


def test_the_review_of_results_lists_each_marker_with_value_and_situation(ready, chart):
    from .browser import submit

    info = put(ready, results_draft(ready, chart), {"tsh": "6,1", "free_t4": "1.2"})
    client = client_for(ready.a.doctor)
    review = submit(client, url(ready, "lab_results_edit", info.header.sysid), "Revisar e confirmar")
    assert review.status_code == 302
    html = client.get(review["Location"]).content.decode()
    assert "Resultados que serão confirmados" in html
    for text in ("TSH", "6,1", "Acima da faixa", "T4 livre", "1,2", "Na faixa"):
        assert text in html, text
    assert submit(client, review["Location"], "Confirmar os resultados").status_code == 302


def test_the_review_of_a_lab_order_lists_its_exams(ready, chart):
    info = lab_order(ready, chart)
    html = client_for(ready.a.doctor).get(url(ready, "lab_order_issue", info.header.sysid)).content.decode()
    assert "Exames que serão pedidos" in html and "Tireoide" in html and "TSH" in html
    assert "rastreio anual" in html


def test_who_does_not_write_the_draft_does_not_reach_the_reviews(ready, chart):
    order = lab_order(ready, chart)
    results = put(ready, results_draft(ready, chart), {"tsh": "2"})
    for user in (ready.a.reception, ready.a.finance):
        client = client_for(user)
        assert client.get(url(ready, "lab_order_issue", order.header.sysid)).status_code == 404
        assert client.get(url(ready, "lab_results_confirm", results.header.sysid)).status_code == 404
    other = client_for(ready.b.doctor)
    assert other.get(url(ready, "lab_order_issue", order.header.sysid, organization=ready.org_b)).status_code == 404


# ------------------------------------------------------------------ one verification code


def test_the_order_page_and_its_print_show_the_code_of_the_document(ready, chart):
    info = lab_order(ready, chart)
    with ready.as_user(ready.a.doctor) as doctor:
        issued = service().issue_lab_order(
            actor=doctor, order_id=info.header.sysid, expected_revision=info.header.revision
        )
        check = service().verify_document(actor=doctor, document_id=issued.document.sysid)
    assert check.valid and check.seal_digest == issued.document.seal_digest
    assert issued.header.seal_digest != issued.document.seal_digest
    client = client_for(ready.a.doctor)
    page = client.get(url(ready, "lab_order", info.header.sysid)).content.decode()
    paper = client.get(url(ready, "lab_order_print", info.header.sysid)).content.decode()
    for html in (page, paper):
        assert issued.document.seal_digest in html
        assert issued.header.seal_digest not in html, "a second code would confuse who checks the paper"


# ------------------------------------------------------------------ discarding a lab order draft


def test_a_discarded_draft_leaves_the_lists_and_keeps_its_number(ready, chart):
    from .browser import submit

    info = lab_order(ready, chart)
    client = client_for(ready.a.doctor)
    edit = url(ready, "lab_order_edit", info.header.sysid)
    assert url(ready, "lab_order_discard", info.header.sysid) in client.get(edit).content.decode()
    discarded = submit(client, url(ready, "lab_order_discard", info.header.sysid), "Descartar o rascunho")
    assert discarded.status_code == 302
    with ready.as_user(ready.a.doctor) as doctor:
        assert service().lab_orders(actor=doctor, chart_id=chart.sysid) == ()
        kept = service().lab_order(actor=doctor, order_id=info.header.sysid)
        row = LabOrder.objects.get(pk=info.header.sysid)
    assert kept.header.status == "discarded" and kept.header.code == info.header.code and not kept.writable
    assert row.deleted_at is None and kept.header.item_count == info.header.item_count
    page = client.get(url(ready, "lab_order", info.header.sysid)).content.decode()
    assert "Descartado" in page and "Continuar o rascunho" not in page
    # The editor sends back to the page; nothing reopens it.
    assert client.get(edit).status_code == 302
    with ready.as_user(ready.a.doctor) as doctor, pytest.raises(Conflict) as refused:
        service().issue_lab_order(actor=doctor, order_id=info.header.sysid, expected_revision=kept.header.revision)
    assert refused.value.code == "discarded"


def test_an_issued_order_has_no_discard_and_the_direct_post_is_refused(ready, chart):
    info = lab_order(ready, chart)
    with ready.as_user(ready.a.doctor) as doctor:
        issued = service().issue_lab_order(
            actor=doctor, order_id=info.header.sysid, expected_revision=info.header.revision
        )
    client = client_for(ready.a.doctor)
    discard = url(ready, "lab_order_discard", info.header.sysid)
    assert discard not in client.get(url(ready, "lab_order", info.header.sysid)).content.decode()
    assert client.get(discard).status_code == 404
    # The core's confirmation describes again on POST (alaorneto/skeleton#1280): the issued order has nothing to discard.
    assert client.post(discard, {"revision": issued.header.revision}).status_code == 404
    with ready.as_user(ready.a.doctor) as doctor:
        assert service().lab_order(actor=doctor, order_id=info.header.sysid).header.status == "issued"
        with pytest.raises(Conflict) as conflict:
            service().discard_lab_order(
                actor=doctor, order_id=info.header.sysid, expected_revision=issued.header.revision
            )
    assert conflict.value.code == "issued"


def test_only_the_author_discards(ready, chart):
    info = lab_order(ready, chart)
    for user in (ready.a.reception, ready.a.finance):
        with ready.as_user(user) as actor, pytest.raises((NotFound, Forbidden)):
            service().discard_lab_order(actor=actor, order_id=info.header.sysid, expected_revision=1)
        assert client_for(user).post(url(ready, "lab_order_discard", info.header.sysid)).status_code == 404
    with ready.as_user(ready.b.doctor, ready.org_b) as actor, pytest.raises(NotFound):
        service().discard_lab_order(actor=actor, order_id=info.header.sysid, expected_revision=1)


# ------------------------------------------------------------------ the search of markers in the results


def test_the_search_empties_its_field_keeps_empty_rows_and_tells_when_nothing_is_found(ready, chart):
    from .browser import payload

    info = results_draft(ready, chart)
    client = client_for(ready.a.doctor)
    edit = url(ready, "lab_results_edit", info.header.sysid)
    ferritin, b12 = marker_ref(ready, "ferritin"), marker_ref(ready, "vitamin_b12")

    def search(html, term):
        """Type ``term`` in the search of the page as rendered and press "Buscar", as the browser does."""
        action, data = payload(html, "Buscar", {"query": term})
        return client.post(action or edit, data)

    first = search(client.get(edit).content.decode(), "ferritina")
    html = first.content.decode()
    assert first.status_code == 200 and f'name="value-{ferritin}"' in html
    query = re.search(r'<input[^>]*name="query"[^>]*>', html).group(0)
    assert "ferritina" not in query, "the term was used: the field comes back empty"
    # The ferritin row, still empty, goes with the next search from the same page and stays in the table.
    second = search(html, "vitamina")
    html = second.content.decode()
    assert f'name="value-{ferritin}"' in html and f'name="value-{b12}"' in html
    assert "Nenhum marcador encontrado." not in html
    none = search(html, "ferritinavitamina")
    html = none.content.decode()
    assert "Nenhum marcador encontrado." in html
    assert f'name="value-{ferritin}"' in html and f'name="value-{b12}"' in html
    # Saving with the rows still empty writes nothing and keeps the draft as it was.
    action, data = payload(html, "Salvar rascunho")
    assert client.post(action or edit, data).status_code == 302
    with ready.as_user(ready.a.doctor) as doctor:
        assert service().lab_result_set(actor=doctor, result_set_id=info.header.sysid).results == ()


# ------------------------------------------------------------------ the evolution


def test_the_columns_join_a_day_without_hiding_a_value():
    assert day_columns([("a", 1), ("b", 1), ("c", 2)], {"a": {"x"}, "b": {"y"}, "c": {"x"}}) == [["a", "b"], ["c"]]
    # An exam repeated on the same day opens another column: no value is hidden.
    assert day_columns([("a", 1), ("b", 1)], {"a": {"x"}, "b": {"x", "y"}}) == [["a"], ["b"]]
    assert day_columns([], {}) == []


def test_the_evolution_groups_by_panel_and_joins_the_sets_of_a_day(ready, chart):
    first = confirmed(ready, chart, 1, {"tsh": "2", "ferritin": "50"}, "one", lab_name="Lab A")
    second = confirmed(ready, chart, 1, {"glucose_fasting": "90"}, "two", lab_name="Lab B")
    older = confirmed(ready, chart, 90, {"tsh": "3"}, "three")
    with ready.as_user(ready.a.doctor) as doctor:
        table = service().lab_table(actor=doctor, chart_id=chart.sysid)
    assert [column.collected_on for column in table.columns] == [ago(90), ago(1)] and table.set_count == 3
    assert table.columns[1].set_ids == (first.header.sysid, second.header.sysid)
    assert table.columns[1].lab_name == "" and table.columns[0].set_codes == (older.header.code,)
    # Loose sets: each exam under its group of the catalog, the groups by name.
    assert [(row.panel_code, row.panel_name, row.marker_code) for row in table.rows] == [
        ("", "Ferro", "ferritin"),
        ("", "Glicemia e insulina", "glucose_fasting"),
        ("", "Tireoide", "tsh"),
    ]
    html = client_for(ready.a.doctor).get(url(ready, "patient_labs", chart.patient_id)).content.decode()
    for code in (first.header.code, second.header.code, older.header.code):
        assert code in html
    assert html.count('class="lab-grid-panel"') == 3
    # The day of two reports is one column with a value on every row: no column of "Sem resultado".
    assert all(row.cells[1] is not None for row in table.rows)


def test_a_repeated_exam_on_the_same_day_keeps_two_columns_named_by_the_lab(ready, chart):
    confirmed(ready, chart, 1, {"tsh": "2"}, "one", lab_name="Lab A")
    confirmed(ready, chart, 1, {"tsh": "2,5"}, "two", lab_name="Lab B")
    with ready.as_user(ready.a.doctor) as doctor:
        table = service().lab_table(actor=doctor, chart_id=chart.sysid)
    assert [column.lab_name for column in table.columns] == ["Lab A", "Lab B"]
    (row,) = table.rows
    assert [cell.value for cell in row.cells] == ["2", "2.5"]


def test_on_a_phone_the_grid_opens_on_the_newest_collection():
    css = (Path(__file__).resolve().parents[1] / "static" / "med_records" / "med_records.css").read_text("utf-8")
    rule = re.search(r"@media \(max-width: 40rem\) \{(.*?)\n\}", css, re.S).group(1)
    assert ".lab-grid-scroll { direction: rtl; }" in rule and "direction: ltr" in rule


def test_an_exam_ordered_by_panel_is_read_under_that_panel(ready, chart):
    order = lab_order(ready, chart)
    with ready.as_user(ready.a.doctor) as doctor:
        service().issue_lab_order(actor=doctor, order_id=order.header.sysid, expected_revision=order.header.revision)
        draft = service().draft_lab_results(
            actor=doctor, chart_id=chart.sysid, collected_on=ago(2), order_id=order.header.sysid, idempotency_key="o"
        )
    info = put(ready, draft, {"tsh": "2", "free_t4": "1,1"})
    with ready.as_user(ready.a.doctor) as doctor:
        service().confirm_lab_results(
            actor=doctor, result_set_id=info.header.sysid, expected_revision=info.header.revision
        )
    confirmed(ready, chart, 1, {"hdl": "50", "ldl": "100"}, "loose")
    with ready.as_user(ready.a.doctor) as doctor:
        table = service().lab_table(actor=doctor, chart_id=chart.sysid)
    assert [(row.panel_code, row.panel_name, row.marker_code) for row in table.rows] == [
        ("", "Lipídios", "hdl"),
        ("", "Lipídios", "ldl"),
        ("thyroid", "Tireoide", "free_t4"),
        ("thyroid", "Tireoide", "tsh"),
    ]
