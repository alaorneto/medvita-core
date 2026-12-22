"""The choices of a form have a name and a sensible value (#161)."""

import re

from django.urls import reverse

from .test_refused_forms import chart, doctor, ready  # noqa: F401 - fixtures


def test_the_kind_of_a_new_encounter_is_a_named_field_with_a_sensible_choice(ready, chart):  # noqa: F811
    page = reverse("med_records:encounter_new", args=(ready.org_a.pk, chart.sysid))
    html = doctor(ready).get(page).content.decode()
    # #464: the kind and the template in one line, the kind already chosen.
    field = re.search(r'<select name="encounter-kind"[^>]*id="([^"]+)"', html)
    assert field and re.search(rf'<label[^>]*for="{field.group(1)}"[^>]*>(?:<span[^>]*>)?Tipo', html)
    assert re.search(r'<option value="consultation" selected', html)
    assert 'for=""' not in html
