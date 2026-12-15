"""The main forms of the suite on the core's 12-column grid, in titled sections (#162, alaorneto/skeleton#951).

Every visible field is listed in one declared section, every row of a section adds up to 12 columns,
and the app's ``_fields.html`` draws each section as a fieldset with its legend and each field with
its width. A new main form enters this list in the same change.
"""

from importlib import import_module
from uuid import UUID

import pytest

FULL = 12

FORMS = (
    "med_patients.forms:PatientForm",
    "med_patients.forms:GuardianForm",
    "med_patients.forms:CoverageForm",
    "med_patients.forms:ConsentForm",
    "med_scheduling.forms:PracticeForm",
    "med_scheduling.forms:ProfessionalForm",
    "med_scheduling.forms:ProfessionalEditForm",
    "med_scheduling.forms:RoomForm",
    "med_scheduling.forms:RoomEditForm",
    "med_scheduling.forms:TypeForm",
    "med_scheduling.forms:TypeEditForm",
    "med_scheduling.forms:OnlineBookingForm",
    "med_scheduling.forms:ScheduleForm",
    "med_scheduling.forms:BlockForm",
    "med_scheduling.forms:WaitlistForm",
    "med_scheduling.forms:ReturnForm",
    "med_scheduling.forms:SetupForm",
    "med_records.forms:AllergyForm",
    "med_records.forms:MedicationForm",
    "med_finance.forms:SetupForm",
    "med_finance.forms:ChargeForm",
)

# The forms of a card: the card's heading names them, so their one group is untitled.
CARD_FORMS = (
    "med_finance.forms:OpenSessionForm",
    "med_finance.forms:MovementForm",
    "med_finance.forms:CloseSessionForm",
    "med_finance.forms:PaymentForm",
    "med_finance.forms:PriceForm",
    "med_finance.forms:PriceChangeForm",
    "med_finance.forms:DeskNameForm",
    "med_finance.forms:TableItemForm",
    "med_finance.forms:FreeItemForm",
)


def test_the_vital_signs_take_the_rows_of_the_issue():
    from applications.med_records.forms import section_form
    from applications.med_records.sections import BASIC_TYPES
    from skeleton.web.form_layout import form_layout

    (vitals,) = [kind for kind in BASIC_TYPES if kind.code == "med_records.vitals"]
    (group,) = form_layout(section_form(vitals))
    spans = [item["span"] for item in group["fields"] if item["bound"].name != "text"]
    # #350: the pressure is one control ("120/80"), as wide as the systolic and the diastolic were together.
    assert _rows(spans) == [[6, 3, 3], [4, 4, 4], [6, 6]]


# What a form needs to be built (#378: the patient of the waitlist is searched on the organization's route).
FORM_KWARGS = {"med_scheduling.forms:WaitlistForm": {"organization_id": UUID(int=1), "actor": None}}


def _form(factory):
    module, _sep, cls = factory.partition(":")
    return getattr(import_module(f"applications.{module}"), cls)(**FORM_KWARGS.get(factory, {}))


def _rows(spans):
    rows, row = [], []
    for span in spans:
        if row and sum(row) + span > FULL:
            rows.append(row)
            row = []
        row.append(span)
    if row:
        rows.append(row)
    return rows


@pytest.mark.parametrize("factory", FORMS + CARD_FORMS)
def test_every_field_is_in_a_section_and_every_row_adds_up_to_12(factory):
    from skeleton.web.form_layout import form_layout

    form = _form(factory)
    declared = [
        entry if isinstance(entry, str) else entry[0] for _title, entries, *_ in form.sections for entry in entries
    ]
    visible = [field.name for field in form.visible_fields()]
    assert sorted(set(declared) & set(visible)) == sorted(visible), (factory, set(visible) - set(declared))
    assert len(declared) == len(set(declared)), factory
    for group in form_layout(form):
        assert bool(group["title"]) == (factory in FORMS), factory
        rows = _rows([item["span"] for item in group["fields"]])
        assert all(sum(row) == FULL for row in rows), (factory, str(group["title"]), rows)


@pytest.mark.parametrize("factory", FORMS)
def test_the_app_partial_draws_the_sections_on_the_grid(factory):
    from django.template.loader import render_to_string

    form = _form(factory)
    app = factory.split(".", 1)[0]
    html = render_to_string(f"{app}/_fields.html", {"form": form})
    assert html.count('<fieldset class="form-section') == len(form.sections), factory
    for title, *_rest in form.sections:
        assert f"<legend>{title}</legend>" in html, (factory, str(title))
    assert html.count("field-span-") >= len(form.visible_fields()), factory
