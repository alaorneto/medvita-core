"""Groups of choices are named fieldsets, and nothing is chosen by omission where it matters (#161)."""

import re

from ..service_api import PatientService
from .helpers import new_patient
from .test_refused_forms import ready  # noqa: F401 - a fixture
from .test_views import client_for, url


def test_the_registration_shows_the_short_choices_as_named_radios(ready):  # noqa: F811
    html = client_for(ready.a.reception).get(url(ready, "create")).content.decode()
    assert re.search(r'<fieldset class="form-field choice-group[^"]*" data-group="sex"[^>]*><legend>Sexo', html)
    assert 'type="radio" name="sex" value="unknown"' in html and 'for=""' not in html


def test_the_way_a_consent_was_collected_is_never_chosen_by_omission(ready):  # noqa: F811
    patient = new_patient(ready)
    client = client_for(ready.a.reception)
    page = client.get(url(ready, "consent-new", patient.sysid)).content.decode()
    assert (
        re.search(r'data-group="collected_via"', page) and 'name="collected_via" value="in_person" checked' not in page
    )
    assert 'for=""' not in page
    refused = client.post(
        url(ready, "consent-new", patient.sysid), {"purpose": "med_patients.contact", "idempotency_key": "c"}
    )
    assert refused.status_code == 400 and "Escolha a forma de coleta." in refused.content.decode()
    with ready.as_user(ready.a.reception) as actor:
        assert PatientService().consents(actor=actor, patient_id=patient.sysid) == ()
