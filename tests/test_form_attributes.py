"""Personal, health and money fields open the right keyboard and stay out of the browser's history (#120)."""

import pytest


@pytest.mark.parametrize(
    ("factory", "name", "expected"),
    [
        ("med_patients.forms:PatientForm", "cpf", {"inputmode": "numeric", "autocomplete": "off"}),
        ("med_patients.forms:PatientForm", "national_health_card", {"inputmode": "numeric"}),
        ("med_patients.forms:PatientForm", "postal_code", {"inputmode": "numeric"}),
        ("med_patients.forms:PatientForm", "phone", {"type": "tel", "autocomplete": "off"}),
        ("med_patients.forms:PatientForm", "email", {"spellcheck": "false", "autocomplete": "off"}),
        ("med_patients.forms:PatientForm", "full_name", {"autocomplete": "off"}),
        ("med_patients.forms:GuardianForm", "phone", {"type": "tel", "autocomplete": "off"}),
        ("med_finance.forms:PaymentForm", "amount", {"inputmode": "decimal", "autocomplete": "off"}),
        ("med_finance.forms:CloseSessionForm", "counted_amount", {"inputmode": "decimal"}),
        ("med_finance.forms:PaymentForm", "authorization_code", {"spellcheck": "false"}),
        ("med_scheduling.forms:PracticeForm", "phone", {"type": "tel"}),
    ],
)
def test_the_widget_says_what_the_field_holds(factory, name, expected):
    from importlib import import_module

    module, _sep, cls = factory.partition(":")
    form = getattr(import_module(f"applications.{module}"), cls)()
    html = str(form[name])
    for attribute, value in expected.items():
        assert f'{attribute}="{value}"' in html, (factory, name, attribute, html)


def _section_forms():
    from applications.med_records.forms import section_form
    from applications.med_records.sections import BASIC_TYPES

    return [section_form(section_type) for section_type in BASIC_TYPES]


# Every form that takes personal or clinical data (#153). A new one enters this list in the same change.
PRIVATE_FORMS = (
    "med_patients.forms:PatientForm",
    "med_patients.forms:GuardianForm",
    "med_patients.forms:CoverageForm",
    "med_records.forms:AddendumForm",
    "med_records.forms:AllergyForm",
    "med_records.forms:MedicationForm",
    "med_records.forms:DocumentForm",
    "med_records.forms:TemplateForm",
    "med_finance.forms:ChargeForm",
)


@pytest.mark.parametrize("factory", PRIVATE_FORMS)
def test_personal_and_clinical_fields_stay_out_of_the_browser_history(factory):
    from importlib import import_module

    module, _sep, cls = factory.partition(":")
    form = getattr(import_module(f"applications.{module}"), cls)()
    for field in form.visible_fields():
        assert 'autocomplete="off"' in str(field), (factory, field.name)


def test_every_section_field_of_the_record_stays_out_of_the_browser_history():
    for form in _section_forms():
        for field in form.visible_fields():
            assert 'autocomplete="off"' in str(field), field.name
