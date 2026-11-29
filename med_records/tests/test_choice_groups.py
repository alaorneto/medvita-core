"""Groups of choices are named fieldsets (#161)."""

import re

from django.urls import reverse

from .test_refused_forms import chart, doctor, ready  # noqa: F401 - fixtures


def test_the_kind_of_a_new_encounter_is_a_named_group_with_a_sensible_choice(ready, chart):  # noqa: F811
    page = reverse("med_records:patient_section", args=(ready.org_a.pk, chart.patient_id))
    html = doctor(ready).get(page).content.decode()
    assert re.search(r'data-group="kind"[^>]*><legend>Tipo', html)
    assert re.search(r'name="encounter-kind" value="consultation"[^>]*checked', html)
    assert 'for=""' not in html
