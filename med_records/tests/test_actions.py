"""The document editor acts as the encounter editor: the primary action first, in a bar that stays (#160)."""

import re

from django.urls import reverse

from ..service_api import RecordsService
from .test_refused_forms import chart, doctor, ready  # noqa: F401 - fixtures


def test_both_editors_put_the_primary_action_first_in_the_sticky_bar(ready, chart):  # noqa: F811
    with ready.as_user(ready.a.doctor) as actor:
        document = RecordsService().draft_document(
            actor=actor, chart_id=chart.sysid, kind="med_records.certificate", idempotency_key="d"
        )
        encounter = RecordsService().start_encounter(actor=actor, chart_id=chart.sysid, idempotency_key="e")
    for name, sysid in (("document_edit", document.header.sysid), ("encounter_edit", encounter.header.sysid)):
        html = doctor(ready).get(reverse(f"med_records:{name}", args=(ready.org_a.pk, sysid))).content.decode()
        bar = re.search(r'<div class="form-actions editor-actions">(.*?)</div>', html, re.S).group(1)
        assert bar.index("btn-primary") < bar.index("btn-secondary"), name
        assert "data-unsaved-warning" in html and "med_records/med_records.js" in html, name
