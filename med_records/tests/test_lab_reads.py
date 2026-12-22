"""The markers of an order, a draft and a panel are read together, never one by one (#464)."""

from pathlib import Path

import pytest
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext

from ..service_api import RecordsService
from .helpers import new_patient, open_chart, prepare

CATALOG = Path(__file__).resolve().parents[1] / "refdata" / "lab_catalog_v1.csv"
SHORT, LONG = "thyroid", "nutrology_routine"  # 2 and 23 markers.


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    call_command("load_lab_catalog", str(CATALOG), "--version", "v1", "--confirm")
    return clinic


def queries_of(ready, read):
    """How many queries the call makes, in a unit of work of its own; the first one warms up."""
    for _ in range(2):
        with (
            ready.as_user(ready.a.doctor) as doctor,
            CaptureQueriesContext(
                connection,
            ) as captured,
        ):
            result = read(doctor)
    return len(captured), result


def test_a_draft_of_results_reads_the_ordered_markers_at_once(ready):
    from datetime import date

    chart = open_chart(ready, new_patient(ready))
    records = RecordsService()
    cost = {}
    for panel in (SHORT, LONG):
        with ready.as_user(ready.a.doctor) as doctor:
            order = records.draft_lab_order(actor=doctor, chart_id=chart.sysid, idempotency_key=f"order-{panel}")
            order = records.add_lab_order_items(
                actor=doctor, order_id=order.header.sysid, panel_code=panel, expected_revision=order.header.revision
            )
            order = records.issue_lab_order(
                actor=doctor, order_id=order.header.sysid, expected_revision=order.header.revision
            )
            draft = records.draft_lab_results(
                actor=doctor,
                chart_id=chart.sysid,
                collected_on=date(2026, 1, 5),
                order_id=order.header.sysid,
                idempotency_key=f"results-{panel}",
            )
        cost[panel], info = queries_of(
            ready, lambda actor, pk=draft.header.sysid: records.lab_result_set(actor=actor, result_set_id=pk)
        )
        assert [item.ref for item in info.pending] == [item.marker_ref for item in order.items]
    assert cost[LONG] == cost[SHORT]


def test_the_own_panels_are_read_at_once_and_keep_their_order(ready):
    records = RecordsService()
    with ready.as_user(ready.a.doctor) as doctor:
        (archive,) = records.archives(actor=doctor)
        own = records.create_lab_marker(
            actor=doctor,
            archive_id=archive.sysid,
            code="own_marker",
            name="Marcador da clínica",
            unit="mg",
            idempotency_key="own",
        )
        catalog = [
            item.ref for item in records.lab_markers(actor=doctor, archive_id=archive.sysid) if item.origin == "catalog"
        ]

    def panel(name, refs):
        with ready.as_user(ready.a.doctor) as doctor:
            return records.create_lab_panel(
                actor=doctor, archive_id=archive.sysid, code=name, name=name, marker_refs=refs, idempotency_key=name
            )

    def panels(actor):
        return records.lab_panels(actor=actor, archive_id=archive.sysid, own_only=True)

    first = panel("panel_a", (own.ref, catalog[0]))
    alone, _found = queries_of(ready, panels)
    refs = (*reversed(catalog[:15]), own.ref)
    for name in ("panel_b", "panel_c", "panel_d"):
        panel(name, refs)
    together, found = queries_of(ready, panels)
    assert together == alone
    assert [item.marker_refs for item in found] == [first.marker_refs, refs, refs, refs]
