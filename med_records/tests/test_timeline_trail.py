"""The chart's timeline as a trail (#376): "Quando", a marker on one vertical line, one card per record."""

import re
from datetime import date, datetime, timedelta
from types import SimpleNamespace

from django.template.loader import render_to_string
from django.utils import timezone

from ..service_api import RecordsService
from .helpers import save, start
from .test_timeline import chart, client_for, get, ready, signed, tab  # noqa: F401 - fixtures


def rows(html):
    """The rows of the trail, in the order of the page."""
    trail = html.split('<div class="records-trail">', 1)[1]
    return re.findall(r'<li class="records-row[^"]*">.*?</li>', trail, re.S)


def test_every_record_is_a_row_with_its_moment_its_marker_and_its_card(ready, chart):  # noqa: F811
    three_days_ago = timezone.localdate() - timedelta(days=3)
    old = signed(ready, chart, key="old", days_ago=6, complaint="Cansaço")
    draft = start(ready, chart, key="draft", occurred_at=timezone.now() - timedelta(days=5))
    draft = save(ready, draft, "med_records.anamnesis", (("chief_complaint", "Febre à noite"),))
    with ready.as_user(ready.a.doctor) as doctor:
        service = RecordsService()
        document = service.draft_document(
            actor=doctor, chart_id=chart.sysid, kind="med_records.certificate", idempotency_key="doc"
        )
        order = service.draft_lab_order(actor=doctor, chart_id=chart.sysid, idempotency_key="lab")
        results = service.draft_lab_results(
            actor=doctor, chart_id=chart.sysid, collected_on=three_days_ago, idempotency_key="res"
        )
    html = get(client_for(ready.a.doctor), ready, chart)
    found = rows(html)
    codes = [document.header.code, order.header.code, results.header.code, draft.header.code, old.header.code]
    assert len(found) == 5
    for code in codes:
        assert sum(code in row for row in found) == 1, code
    position = {code: next(i for i, row in enumerate(found) if code in row) for code in codes}
    assert position[results.header.code] < position[draft.header.code] < position[old.header.code]
    assert max(position[document.header.code], position[order.header.code]) < position[results.header.code]
    for row in found:
        # The marker is decorative; the card follows it, and the first thing inside the card is the moment.
        assert '<span class="records-marker" aria-hidden="true"></span><div class="card records-entry' in row
    # Only the newest record has the full marker.
    assert [("records-row-latest" in row) for row in found] == [True, False, False, False, False]
    # Day and hour on the clinic's clock; the results only by the day of the collection; a draft document has none.
    encounter_row = found[position[old.header.code]]
    stamp = re.search(r'<time class="records-when" datetime="([^"]+)">', encounter_row).group(1)
    moment = datetime.fromisoformat(stamp)  # On the clinic's clock (São Paulo), the same instant.
    assert moment == old.header.occurred_at and moment.utcoffset() == timedelta(hours=-3)
    assert f">{moment:%H:%M}</span></time>" in encounter_row
    results_row = found[position[results.header.code]]
    assert f'datetime="{three_days_ago.isoformat()}"' in results_row and "records-when-time" not in results_row
    assert "<time" not in found[position[document.header.code]]
    # The newest encounter (the draft) is open; the older one opens in place. Each card ends with its link.
    assert "<details" not in found[position[draft.header.code]] and "<details" in encounter_row
    assert "Febre à noite" in found[position[draft.header.code]]
    for code in (draft.header.code, old.header.code):
        row = found[position[code]]
        assert re.search(r"Abrir o atendimento</a></p></div>(</details>)?</div></li>$", row), code
    assert ">Consulta</a>" in encounter_row and ">Assinado<" in encounter_row
    assert ">Rascunho<" in found[position[draft.header.code]]


def test_the_month_labels_sit_on_one_trail(ready, chart):  # noqa: F811
    signed(ready, chart, key="a", days_ago=1, complaint="Tosse")
    signed(ready, chart, key="b", days_ago=70, complaint="Asma")
    html = get(client_for(ready.a.doctor), ready, chart)
    assert html.count('<div class="records-trail">') == 1
    trail = html.split('<div class="records-trail">', 1)[1].split("</div>\n", 1)[0]
    assert trail.count('class="records-month"') == 2 and "<hr" not in trail


def test_the_later_pages_have_no_newest_marker(ready, chart):  # noqa: F811
    for day in range(1, 23):
        signed(ready, chart, key=f"e{day}", days_ago=day, complaint=f"Visita {day}")
    doctor = client_for(ready.a.doctor)
    first = get(doctor, ready, chart)
    assert first.count("records-row-latest") == 1
    token = first.split("cursor=", 1)[1].split("#", 1)[0].split('"', 1)[0].replace("&amp;", "&")
    path, _query = tab(ready, chart)
    second = doctor.get(f"{path}?cursor={token}").content.decode()
    assert "records-row-latest" not in second and len(rows(second)) == 2


def test_the_moment_reads_day_and_hour_or_only_the_day():
    at = timezone.make_aware(datetime(2026, 12, 14, 9, 40))
    html = render_to_string("med_records/_timeline_when.html", {"entry": SimpleNamespace(at=at, date_only=False)})
    assert '<span class="records-when-day">14 dez</span> <span class="records-when-time">09:40</span>' in html
    day = render_to_string(
        "med_records/_timeline_when.html", {"entry": SimpleNamespace(at=date(2026, 3, 2), date_only=True)}
    )
    assert 'datetime="2026-03-02"' in day and "2 mar" in day and "records-when-time" not in day
    assert render_to_string("med_records/_timeline_when.html", {"entry": SimpleNamespace(at=None)}).strip() == ""
