"""The marks of required and optional fields follow the core (#163, alaorneto/skeleton#944).

Only the fields that are not required carry "(opcional)", once, in the label or in the legend of a
group; required fields carry no mark, and no page says "Campos com * são obrigatórios.". A lone
checkbox never carries the mark (the core draws it the same way).
"""

import re
from importlib import import_module
from pathlib import Path
from uuid import UUID

import pytest

ROOT = Path(__file__).resolve().parents[1]

# One or more forms of each app, built without the database (choices come as arguments).
FORMS = (
    "med_patients.forms:PatientForm",
    "med_patients.forms:GuardianForm",
    "med_patients.forms:CoverageForm",
    "med_patients.forms:StatusForm",
    "med_scheduling.forms:BookForm",
    "med_scheduling.forms:PracticeForm",
    "med_scheduling.forms:ProfessionalForm",
    "med_scheduling.forms:TypeForm",
    "med_scheduling.forms:BlockForm",
    "med_scheduling.forms:WaitlistForm",
    "med_records.forms:AllergyForm",
    "med_records.forms:MedicationForm",
    "med_records.forms:AddendumForm",
    "med_finance.forms:OpenSessionForm",
    "med_finance.forms:MovementForm",
    "med_finance.forms:PaymentForm",
    "med_finance.forms:ChargeForm",
    "med_finance.forms:PriceForm",
)


# What a form needs to be built (#378: the patient of the waitlist is searched on the organization's route).
FORM_KWARGS = {"med_scheduling.forms:WaitlistForm": {"organization_id": UUID(int=1), "actor": None}}


def _form(factory):
    module, _sep, cls = factory.partition(":")
    return getattr(import_module(f"applications.{module}"), cls)(**FORM_KWARGS.get(factory, {}))


def _marked(field):
    """Whether the core would mark this field: not required and not a lone checkbox."""
    widget = field.field.widget
    lone_checkbox = getattr(widget, "input_type", None) == "checkbox" and not field.use_fieldset
    return not field.field.required and not lone_checkbox


@pytest.mark.parametrize("factory", FORMS)
def test_only_optional_fields_carry_a_mark_and_once(factory):
    from django.template.loader import render_to_string

    form = _form(factory)
    app = factory.split(".", 1)[0]
    html = render_to_string(f"{app}/_fields.html", {"form": form})
    assert 'class="required"' not in html, factory
    assert "Campos com" not in html, factory
    for field in form.visible_fields():
        label = re.escape(str(field.label))
        marks = re.findall(
            rf'(?:<span class="field-label">{label}</span>|>{label})'
            rf' <span class="optional">\(opcional\)</span></(?:label|legend)>',
            html,
        )
        expected = 1 if _marked(field) else 0
        assert len(marks) == expected, (factory, field.name, len(marks))
    expected_total = sum(_marked(field) for field in form.visible_fields())
    assert html.count("(opcional)") == expected_total, factory


def test_no_template_brings_back_the_star_or_its_legend():
    problems = []
    for template in sorted(ROOT.glob("med_*/templates/**/*.html")):
        text = template.read_text(encoding="utf-8")
        if "Campos com *" in text or re.search(r'class="required"', text):
            problems.append(template.relative_to(ROOT).as_posix())
    assert problems == []
