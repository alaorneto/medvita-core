"""Forms of the records pages: format checks only; the rules live in RecordsService.

The section form is built on the server from the ``SectionField`` list of the section type, so
no page edits JSON by hand.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Any

from django import forms
from django.core.exceptions import NON_FIELD_ERRORS
from django.utils import timezone
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from applications.med_patients.service_api import UnitInput, range_hint
from skeleton.web.markdown_widget import MarkdownTextarea

from .models import Allergy, Archive, Encounter, LabCategory, LabPregnancy, LabSex, Medication


def _date():
    return forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


# The formatting a clinical text offers (the Markdown editor's toolbar): a document's body (#280) and, since
# #348, every long text of the chart. The pages that show the text render it with the same list
# (`|markdown:"emphasis,underline,heading,lists,quote"`, `CLINICAL_MARKDOWN`): no link, no code, no strike.
DOCUMENT_TEXT_FEATURES = ("emphasis", "underline", "heading", "lists", "quote")
CLINICAL_MARKDOWN = ",".join(DOCUMENT_TEXT_FEATURES)


def clinical_text(rows: int) -> MarkdownTextarea:
    """The widget of a long clinical text (#348): a textarea the core's Markdown editor enhances."""
    return MarkdownTextarea(attrs={"rows": rows}, features=DOCUMENT_TEXT_FEATURES)


def keep_private(form: forms.Form) -> None:
    """Clinical text never goes to the browser's form history: the office computer is shared (#120, #153).

    The same rule as ``keep_private`` of med_patients, written again because an app imports
    only the ``service_api`` of another.
    """
    for field in form.fields.values():
        field.widget.attrs.setdefault("autocomplete", "off")


class PrivateForm(forms.Form):
    """A form whose every field stays out of the browser's history."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        keep_private(self)


# The keys of the service whose field has another name in the forms of the app (#158).
SERVICE_KEYS = {"member_group_ids": "member_groups"}


def apply_service_errors(form: forms.Form, error: Any, aliases: dict[str, str] | None = None) -> None:
    """Show an InvalidInput of the service on the form, by field when the form has it."""
    names = {**SERVICE_KEYS, **getattr(form, "service_aliases", {}), **(aliases or {})}
    for name, messages in error.errors.items():
        target = name.removeprefix("data.")
        target = names.get(target, target)
        field = target if target in form.fields else None
        for message in messages:
            form.add_error(field, message)


class Radios(forms.RadioSelect):
    """Radios whose field has an id to link to: the one of the first radio (the error summary uses it).

    The page draws them as a group with ``med_records/_choices.html`` until the core's field
    component does (alaorneto/skeleton#946).
    """

    def id_for_label(self, id_, index=None):
        return super().id_for_label(id_, "0" if index is None else index)


class Boxes(forms.CheckboxSelectMultiple):
    """Checkboxes whose field has an id to link to: the one of the first box (the error summary uses it, #161)."""

    def id_for_label(self, id_, index=None):
        return super().id_for_label(id_, "0" if index is None else index)


class SetupForm(forms.Form):
    # No option checked: how the chart is organized is decided once, and on purpose (#161).
    mode = forms.ChoiceField(
        label=_("Organização do prontuário"),
        choices=(
            ("shared", _("Um prontuário da clínica, compartilhado pelos grupos escolhidos")),
            ("per_professional", _("Um prontuário por profissional, que só ele lê")),
        ),
        widget=Radios,
        error_messages={"required": _("Escolha como o prontuário é organizado.")},
    )
    name = forms.CharField(label=_("Nome do arquivo (prontuário da clínica)"), max_length=120, required=False)
    member_groups = forms.MultipleChoiceField(
        label=_("Grupos que leem e escrevem (prontuário da clínica)"), required=False, widget=Boxes
    )

    # The groups of the suite's access profiles each field comes with, checked (#181). Never the
    # reception nor the finance: the chart is only for the health professionals.
    profile_defaults = {"member_groups": ("med_patients.health_professional", "med_patients.physician")}

    def __init__(self, *args, groups=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["member_groups"].choices = [(str(group.sysid), group.name) for group in groups]


class NewEncounterForm(forms.Form):
    kind = forms.ChoiceField(
        label=_("Tipo"),
        choices=[(code, label) for code, label in Encounter.Kind.choices if code != "addendum"],
        initial=Encounter.Kind.CONSULTATION,
        widget=Radios,
    )
    template = forms.ChoiceField(label=_("Modelo"), required=False)

    def __init__(self, *args, templates=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["template"].choices = [("", "—"), *((str(item.sysid), item.name) for item in templates)]


# #350: the example in an empty number field and the decimals its mask lets in, by section field. A field of an
# extension's section type has neither: its mask takes two decimals and its help says the range.
FIELD_EXAMPLES = {
    "systolic": "120",
    "diastolic": "80",
    "heart_rate": "72",
    "respiratory_rate": "16",
    "temperature": "36,5",
    "spo2": "98",
    "weight": "70,5",
    "height": "170",
    "glucose": "90",
    "abdominal": "90",
    "waist": "80",
    "hip": "100",
}
FIELD_DECIMALS = {"temperature": 1, "weight": 2, "abdominal": 1, "waist": 1, "hip": 1}


def number_widget(field: Any) -> UnitInput:
    """The control of a number of a section (#350): the unit inside the box, the example and the mask."""
    mask = "integer" if field.kind == "integer" else "decimal"
    decimals = FIELD_DECIMALS.get(field.name, 2) if mask == "decimal" else 0
    return UnitInput(
        unit=field.unit,
        mask=mask,
        decimals=decimals,
        minimum=field.min,
        maximum=field.max,
        example=FIELD_EXAMPLES.get(field.name, ""),
        attrs={"maxlength": 20},
    )


def diagnosis_lines(value: Any) -> list[tuple[str, str]]:
    """The ``(code, description)`` of each line of a diagnoses value ("J45.0 Asma"), in order, one per code."""
    rows: list[tuple[str, str]] = []
    seen: set[str] = set()
    for line in str(value or "").splitlines():
        parts = line.strip().split(None, 1)
        if not parts:
            continue
        code = parts[0].upper()
        if code in seen:
            continue
        seen.add(code)
        rows.append((code, parts[1] if len(parts) > 1 else ""))
    return rows


class DiagnosesInput(forms.Widget):
    """The diagnoses of a section (#352): the chosen ones as rows, the search of the ICD-10 inside the card.

    What is sent is what the field always took, a line per diagnosis ("J45.0 Asma"), the principal first: one
    hidden ``<name>`` per row, the code of the principal in ``<name>_primary`` and, typed by hand, one more line
    in ``<name>_typed``. The search (``<name>_search``) and its boxes (``<name>_pick``) are read by the view
    (``icd_search:``/``icd_add:``/``icd_remove:`` actions). Without JavaScript every step is a button of the
    editor, which saves first; ``med_records.js`` searches as the person types and adds or removes a row as a box
    is ticked, without sending the page.
    """

    template_name = "med_records/widgets/diagnoses.html"
    # Set by the editor: the term and the codes found on the card whose search was sent, and the search route.
    search: dict[str, Any] | None = None
    picker_url: str = ""

    def value_from_datadict(self, data: Any, files: Any, name: str) -> str:
        if hasattr(data, "getlist"):
            lines = [line for value in data.getlist(name) for line in str(value).splitlines()]
        else:
            lines = str(data.get(name) or "").splitlines()
        typed = str(data.get(f"{name}_typed") or "").strip()
        if typed:
            lines.append(typed)
        rows = diagnosis_lines("\n".join(lines))
        primary = str(data.get(f"{name}_primary") or "").strip().upper()
        if primary:
            rows.sort(key=lambda row: row[0] != primary)  # Stable: the others keep their order.
        return "\n".join(f"{code} {description}".strip() for code, description in rows)

    def value_omitted_from_data(self, data: Any, files: Any, name: str) -> bool:
        return name not in data and f"{name}_typed" not in data

    def get_context(self, name: str, value: Any, attrs: dict[str, Any] | None) -> dict[str, Any]:
        context = super().get_context(name, value, attrs)
        rows = diagnosis_lines(value)
        search = self.search or {}
        chosen = {code for code, _description in rows}
        context["widget"].update(
            rows=[
                {"code": code, "description": description, "primary": index == 0}
                for index, (code, description) in enumerate(rows)
            ],
            query=search.get("query", ""),
            results=[
                {"code": item.code, "description": item.description, "chosen": item.code in chosen}
                for item in search.get("results", ())
            ],
            searched=bool(search),
            picker_url=self.picker_url,
            # The help or the error of the field describe the search, which the field's label names.
            described=" ".join(
                filter(
                    None,
                    (
                        context["widget"]["attrs"].get("aria-describedby"),
                        f"{attrs.get('id', name) if attrs else name}_search-hint",
                    ),
                )
            ),
        )
        return context


def _field(field: Any, help_text: Any = "") -> forms.Field:
    """The form field of a section field. Numbers are text, so the section's own rules tell the mistake (#157).

    Since #350 the unit is not in the label: it is inside the number's box (``UnitInput``), read with the field.
    """
    # A field the section type requires is marked and refused empty; a boolean is never required to be ticked.
    options = {
        "label": field.label,
        "required": field.required and field.kind != "boolean",
        "error_messages": {"required": _("Preencha este campo."), "invalid": _("Informe uma data válida.")},
    }
    if field.kind == "text":
        return forms.CharField(max_length=500, **options)
    if field.kind == "long_text":
        return forms.CharField(widget=clinical_text(rows=3), **options)
    if field.kind in ("integer", "decimal"):
        widget = number_widget(field)
        options["help_text"] = help_text or range_hint(widget.mask, widget.decimals, field.min, field.max)
        return forms.CharField(max_length=20, widget=widget, **options)
    if field.kind == "boolean":
        return forms.BooleanField(**options)
    if field.kind == "choice":
        return forms.ChoiceField(choices=[("", "—"), *field.choices], **options)
    if field.kind == "date":
        return forms.DateField(widget=_date(), **options)
    # #352: the ICD-10 is searched and chosen inside the card, several at once; the principal is marked.
    return forms.CharField(widget=DiagnosesInput(), **options)


# #350: the blood pressure is typed in one control, "120/80", and stored as the two fields it always was.
PRESSURE = "pressure"
PRESSURE_PARTS = ("systolic", "diastolic")
PRESSURE_TYPED = re.compile(r"\s*(\d{1,3})\s*[/xX×]\s*(\d{1,3})\s*")


def pressure_pair(section_type: Any) -> bool:
    """Whether the section's form asks the pressure in one control: the vital signs, with both of its fields."""
    names = {field.name for field in getattr(section_type, "fields", ())}
    return getattr(section_type, "code", "") == "med_records.vitals" and set(PRESSURE_PARTS) <= names


def pressure_text(systolic: Any, diastolic: Any) -> str:
    """The pressure as the control and the reading write it ("120/80"); a part never typed is empty."""
    if systolic in (None, "") and diastolic in (None, ""):
        return ""
    return f"{'' if systolic in (None, '') else systolic}/{'' if diastolic in (None, '') else diastolic}"


class SectionForm(PrivateForm):
    """The fields of one section; ``clean`` tells every mistake of the section type's rules on its field (#157)."""

    section_type: Any = None
    # The keys of the service and of the rules shown on another field of this form (#350: the pressure).
    service_aliases: dict[str, str] = {}

    def clean(self) -> dict[str, Any]:
        from .sections import field_errors

        data = super().clean()
        if PRESSURE in self.fields:
            self._split_pressure(data)
        typed = dict(section_data(self.section_type, data))
        labels = {field.name: field.label for field in self.section_type.fields}
        for name, message in field_errors(self.section_type, typed).items():
            target = self.service_aliases.get(name, name)
            if target in self.errors:
                continue
            if target != name:
                message = f"{labels[name]}: {message}"  # Which of the two numbers is out of range.
            self.add_error(target, message)
        return data

    def _split_pressure(self, data: dict[str, Any]) -> None:
        typed = (data.get(PRESSURE) or "").strip()
        data.update(dict.fromkeys(PRESSURE_PARTS, ""))
        if not typed:
            return
        match = PRESSURE_TYPED.fullmatch(typed)
        if match is None:
            self.add_error(PRESSURE, gettext("Informe a sistólica e a diastólica, como 120/80."))
            return
        data["systolic"], data["diastolic"] = match.groups()


# The vital signs on the 12-column grid (#162): the pressure and the rates on one row, then the
# temperature, saturation and glucose, then weight and height (the BMI is read next to them).
SECTION_LAYOUTS = {
    "med_records.vitals": (
        (PRESSURE, 6),  # #350: systolic and diastolic in one control.
        ("heart_rate", 3),
        ("respiratory_rate", 3),
        ("temperature", 4),
        ("spo2", 4),
        ("glucose", 4),
        ("weight", 6),
        ("height", 6),
    ),
    # #200: weight and height on one row (the BMI is computed from them on saving), the circumferences on the next.
    "med_records.anthropometry": (
        ("weight", 6),
        ("height", 6),
        ("abdominal", 4),
        ("waist", 4),
        ("hip", 4),
    ),
}

# A help under a section field that takes more than its unit says (#200: the height in metres too).
FIELD_HELP = {
    ("med_records.anthropometry", "height"): _("Em centímetros (175) ou em metros (1,75)."),
    ("med_records.anthropometry", "weight"): _("O IMC é calculado ao salvar."),
}


def section_form(section_type: Any, *args: Any, **kwargs: Any) -> forms.Form:
    """A form with one field per structured field of the section type, plus the free text.

    A card nobody typed in is not checked (``empty_permitted``): a new section left blank is not a
    section yet. The browser does not check required fields: every button of the editor saves.
    The card is the section's group: a known layout puts its fields on the grid, untitled.
    """
    fields: dict[str, Any] = {
        field.name: _field(field, FIELD_HELP.get((section_type.code, field.name), "")) for field in section_type.fields
    }
    extra: dict[str, Any] = {"section_type": section_type}
    if pressure_pair(section_type):
        for name in PRESSURE_PARTS:
            fields.pop(name)
        fields[PRESSURE] = forms.CharField(
            label=gettext("Pressão arterial"),
            required=False,
            max_length=20,
            widget=UnitInput(unit="mmHg", mask="pressure", example="120/80", attrs={"maxlength": 7}),
            help_text=gettext("Sistólica/diastólica, como 120/80."),
        )
        extra["service_aliases"] = dict.fromkeys(PRESSURE_PARTS, PRESSURE)
    if section_type.has_text:
        # #348: the section's own text is its notes ("Observações"), written with the Markdown editor.
        fields["text"] = forms.CharField(label=gettext("Observações"), required=False, widget=clinical_text(rows=4))
    layout = SECTION_LAYOUTS.get(section_type.code)
    if layout:
        extra["sections"] = ((None, layout),)
    form_class = type("SectionForm", (SectionForm,), {**fields, **extra})
    kwargs.setdefault("empty_permitted", True)
    kwargs.setdefault("use_required_attribute", False)
    return form_class(*args, **kwargs)


def section_initial(section_type: Any, data: dict[str, Any], text: str) -> dict[str, Any]:
    """The values of a stored section as its form shows them: a decimal with a comma, the pressure as "120/80"."""
    initial = dict(data)
    for field in section_type.fields:
        if field.kind == "icd10_list" and isinstance(data.get(field.name), list):
            initial[field.name] = "\n".join(
                f"{item.get('code', '')} {item.get('description', '')}".strip() for item in data[field.name]
            )
        elif field.kind == "decimal" and isinstance(data.get(field.name), str):
            initial[field.name] = data[field.name].replace(".", ",")  # As it is typed (#200, #350).
    if pressure_pair(section_type):
        initial[PRESSURE] = pressure_text(data.get("systolic"), data.get("diastolic"))
    initial["text"] = text
    return initial


def section_data(section_type: Any, cleaned: dict[str, Any]) -> tuple[tuple[str, Any], ...]:
    """The ``(field, value)`` pairs RecordsService.save_section takes."""
    pairs = []
    for field in section_type.fields:
        value = cleaned.get(field.name)
        if field.kind == "icd10_list":
            items = []
            for number, line in enumerate((value or "").splitlines()):
                parts = line.strip().split(None, 1)
                if parts:
                    items.append(
                        {"code": parts[0], "description": parts[1] if len(parts) > 1 else "", "primary": number == 0}
                    )
            value = items
        elif field.kind == "date" and value is not None:
            value = value.isoformat()
        elif field.kind == "boolean":
            value = bool(value)
        if value in (None, "", []) or (field.kind == "boolean" and value is False):
            continue
        pairs.append((field.name, value))
    return tuple(pairs)


class AddendumForm(PrivateForm):
    text = forms.CharField(
        label=_("Texto do adendo"),
        widget=clinical_text(rows=4),
        error_messages={"required": _("Escreva o texto do adendo.")},
    )


class ConsumptionForm(PrivateForm):
    """An item used in the encounter, typed in the editor; kept as typed when the page comes back (#157)."""

    # The service checks the item: the form only draws the options it offers (``offer``).
    item = forms.CharField(label=_("Item"), required=False, widget=forms.Select(attrs={"id": "consumable"}))
    quantity = forms.CharField(
        label=_("Quantidade"),
        max_length=20,
        required=False,
        initial="1",
        widget=forms.TextInput(attrs={"inputmode": "decimal"}),
    )
    lot = forms.CharField(
        label=_("Lote (opcional)"),
        max_length=40,
        required=False,
        widget=forms.TextInput(attrs={"spellcheck": "false"}),
    )

    def offer(self, items: Any) -> None:
        self.fields["item"].widget.choices = [
            (f"{option.provider}|{option.ref}", f"{option.label} ({option.unit})" if option.unit else option.label)
            for option in items
        ]


class TemplateNameForm(PrivateForm):
    """The name of a template made from the editor's sections; kept as typed when the page comes back (#157)."""

    template_name = forms.CharField(label=_("Salvar as seções como modelo"), max_length=120, required=False)
    personal = forms.BooleanField(label=_("Só para mim"), required=False)


class EditorErrors(forms.Form):
    """Every error of the editor in one form, so the core's error summary (form-errors.html) links each field.

    Not a form anybody posts: its fields stand for the fields with errors of the cards and of the
    side forms, labelled "Section · Field" and with the id of the field on the page. It stays until
    the core's summary takes several forms (alaorneto/skeleton#967).
    """

    def __init__(self, groups: Any, general: Any = ()) -> None:
        from django.forms.utils import ErrorDict

        super().__init__(data={})
        errors = ErrorDict()
        messages = [str(text) for text in general]
        for title, form in groups:
            if form is None or not form.is_bound:
                continue
            for name, texts in form.errors.items():
                if name == NON_FIELD_ERRORS:
                    messages += [str(text) for text in texts]
                    continue
                bound = form[name]
                key = bound.html_name
                label = f"{title} · {bound.label}" if title else str(bound.label)
                self.fields[key] = forms.CharField(
                    label=label, required=False, widget=forms.TextInput(attrs={"id": bound.id_for_label})
                )
                errors[key] = self.error_class(texts)
        if messages:
            errors[NON_FIELD_ERRORS] = self.error_class(messages)
        self._errors = errors
        self.cleaned_data = {}


class AttachForm(forms.Form):
    """An exam or an outside document for the chart; its name is never kept (it may carry the patient's)."""

    file = forms.FileField(
        label=_("Exame ou documento externo (PDF, JPEG, PNG)"),
        help_text=_("Até 20 MB."),
        widget=forms.ClearableFileInput(attrs={"accept": "application/pdf,image/jpeg,image/png"}),
        error_messages={"required": _("Escolha um arquivo.")},
    )


class ReturnForm(forms.Form):
    """ "Pedir retorno" in the editor of an encounter of an appointment (#203): a form of its own (#194).

    What goes to the agenda is the number of days, the kind and a short note to the desk: never the
    text of the record.
    """

    days = forms.IntegerField(
        label=_("Retorno em"),
        min_value=1,
        max_value=365,
        # #350: "dias" inside the box, the example and the range checked on leaving the field.
        widget=UnitInput(unit=_("dias"), minimum=1, maximum=365, example="30"),
        help_text=_("De 1 a 365 dias."),
    )
    appointment_type = forms.ChoiceField(label=_("Tipo de atendimento do retorno"), required=False)
    note = forms.CharField(
        label=_("Recado para a recepção"),
        max_length=120,
        required=False,
        help_text=_("Só o que a recepção precisa para marcar. Nada do prontuário."),
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
    )

    def __init__(self, *args, types=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["appointment_type"].choices = [
            ("", gettext("O mesmo da consulta")),
            *((str(item.sysid), item.name) for item in types),
        ]


class AllergyForm(PrivateForm):
    """Category and severity are chosen, never taken by default: the severity guides a clinical decision (#155)."""

    substance = forms.CharField(label=_("Substância"), max_length=200)
    category = forms.ChoiceField(
        label=_("Categoria"),
        choices=Allergy.Category.choices,
        widget=Radios,
        error_messages={"required": _("Escolha a categoria.")},
    )
    reaction = forms.CharField(label=_("Reação"), max_length=300, required=False)
    severity = forms.ChoiceField(
        label=_("Gravidade"),
        choices=[
            (Allergy.Severity.MILD, Allergy.Severity.MILD.label),
            (Allergy.Severity.MODERATE, Allergy.Severity.MODERATE.label),
            (Allergy.Severity.SEVERE, _("Grave: risco à vida")),
            (Allergy.Severity.UNKNOWN, Allergy.Severity.UNKNOWN.label),
        ],
        widget=Radios,
        error_messages={"required": _("Escolha a gravidade. Se não souber, marque Não informada.")},
    )
    noted_on = forms.DateField(label=_("Desde"), required=False, widget=_date())

    sections = (
        (
            _("Alergia"),
            (("substance", 8), ("noted_on", 4), ("category", 12), ("severity", 12), ("reaction", 12)),
        ),
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        from django.utils import timezone

        super().__init__(*args, **kwargs)
        self.fields["noted_on"].widget.attrs["max"] = timezone.localdate().isoformat()  # Never in the future (#159).


class MedicationForm(PrivateForm):
    name = forms.CharField(label=_("Medicamento"), max_length=200)
    dose = forms.CharField(label=_("Dose"), max_length=80, required=False)
    route = forms.CharField(label=_("Via"), max_length=40, required=False)
    frequency = forms.CharField(label=_("Posologia"), max_length=120, required=False)
    started_on = forms.DateField(label=_("Início"), required=False, widget=_date())
    note = forms.CharField(label=_("Observação"), max_length=300, required=False)

    sections = (
        (
            _("Medicamento"),
            (("name", 6), ("dose", 3), ("route", 3), ("frequency", 8), ("started_on", 4), ("note", 12)),
        ),
    )


class StatusForm(forms.Form):
    status = forms.CharField(max_length=10)


class NewDocumentForm(forms.Form):
    kind = forms.ChoiceField(label=_("Tipo de documento"))
    template = forms.ChoiceField(label=_("Modelo"), required=False)

    def __init__(self, *args, kinds=(), templates=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["kind"].choices = [(item.code, str(item.label)) for item in kinds]
        self.fields["template"].choices = [("", "—"), *((str(item.sysid), item.name) for item in templates)]


class DocumentForm(PrivateForm):
    title = forms.CharField(label=_("Título"), max_length=200)
    body = forms.CharField(
        label=_("Texto"), widget=MarkdownTextarea(attrs={"rows": 12}, features=DOCUMENT_TEXT_FEATURES), required=False
    )


class TemplateForm(PrivateForm):
    name = forms.CharField(label=_("Nome"), max_length=120)
    specialty = forms.CharField(label=_("Especialidade"), max_length=80, required=False)
    document_kind = forms.ChoiceField(label=_("Tipo de documento"))
    body = forms.CharField(
        label=_("Texto"),
        widget=MarkdownTextarea(attrs={"rows": 6}, features=DOCUMENT_TEXT_FEATURES),
        help_text=_("Marcadores: {{patient_name}}, {{date}}, {{professional_name}}."),
    )

    def __init__(self, *args, kinds=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["document_kind"].choices = [(item.code, str(item.label)) for item in kinds]


class TemplateEditForm(PrivateForm):
    """A template of the clinic, changed in its own page (#240): the text only for a document's template."""

    name = forms.CharField(label=_("Nome"), max_length=120)
    specialty = forms.CharField(label=_("Especialidade"), max_length=80, required=False)
    body = forms.CharField(
        label=_("Texto"),
        widget=MarkdownTextarea(attrs={"rows": 6}, features=DOCUMENT_TEXT_FEATURES),
        help_text=_("Marcadores: {{patient_name}}, {{date}}, {{professional_name}}."),
    )

    def __init__(self, *args, document: bool = True, **kwargs):
        super().__init__(*args, **kwargs)
        if not document:
            del self.fields["body"]  # The sections of an encounter's template come from the editor of a draft.


class ArchiveNameForm(forms.Form):
    """The name of a clinical archive (#219, #240): never a chart, never clinical content."""

    name = forms.CharField(label=_("Nome do arquivo"), max_length=120)


# The keys of the lab catalog services whose field has another name on the catalog page (#186).
LAB_ALIASES = {
    "marker_ref": "marker",
    "marker_refs": "markers",
    "age_min_months": "age_min_years",
    "age_max_months": "age_max_years",
}


class LabRangeForm(PrivateForm):
    """A reference range of the clinic's laboratory: ages in whole years, limits with a comma or a point."""

    marker = forms.ChoiceField(label=_("Marcador"))
    lab_name = forms.CharField(label=_("Laboratório"), max_length=120)
    sex = forms.ChoiceField(label=_("Sexo"), choices=LabSex.choices, initial=LabSex.ANY)
    pregnancy = forms.ChoiceField(label=_("Gestação"), choices=LabPregnancy.choices, initial=LabPregnancy.ANY)
    # #350: the unit of each number inside its box ("anos"); the limits are in the marker's unit, shown in its name.
    age_min_years = forms.IntegerField(
        label=_("A partir de"),
        min_value=0,
        max_value=150,
        required=False,
        widget=UnitInput(unit=_("anos"), minimum=0, maximum=150, example="18"),
    )
    age_max_years = forms.IntegerField(
        label=_("Até antes de"),
        min_value=1,
        max_value=150,
        required=False,
        help_text=_("Vazio: sem limite. A faixa vale até o dia anterior a essa idade."),
        widget=UnitInput(unit=_("anos"), minimum=1, maximum=150, example="60"),
    )
    low = forms.CharField(
        label=_("Limite inferior"),
        max_length=20,
        required=False,
        widget=UnitInput(mask="decimal", decimals=4, example="0,5", range_text=""),
    )
    high = forms.CharField(
        label=_("Limite superior"),
        max_length=20,
        required=False,
        widget=UnitInput(mask="decimal", decimals=4, example="4,5", range_text=""),
    )
    label = forms.CharField(
        label=_("Rótulo"), max_length=120, required=False, help_text=_("Por exemplo, Mulher adulta.")
    )

    sections = (
        (
            _("Faixa do laboratório"),
            (
                ("marker", 6),
                ("lab_name", 6),
                ("sex", 4),
                ("pregnancy", 4),
                ("age_min_years", 2),
                ("age_max_years", 2),
                ("low", 3),
                ("high", 3),
                ("label", 6),
            ),
        ),
    )

    def __init__(self, *args: Any, markers: Any = (), **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["marker"].choices = [(item.ref, f"{item.name} ({item.unit})") for item in markers]


class LabMarkerForm(PrivateForm):
    code = forms.CharField(
        label=_("Código"),
        max_length=40,
        help_text=_("Letras minúsculas sem acento, números e _, como omega3_index."),
    )
    name = forms.CharField(label=_("Nome"), max_length=120)
    unit = forms.CharField(label=_("Unidade"), max_length=20)
    category = forms.ChoiceField(label=_("Categoria"), choices=LabCategory.choices, initial=LabCategory.OTHER)
    decimals = forms.TypedChoiceField(
        label=_("Casas decimais"), choices=[(str(value), str(value)) for value in range(5)], coerce=int, initial="0"
    )
    loinc = forms.CharField(
        label=_("Código LOINC"),
        max_length=10,
        required=False,
        help_text=_("Um código da tabela LOINC carregada (Bases de referência). Deixe vazio se não tiver certeza."),
    )

    sections = (
        (
            _("Marcador"),
            (("code", 4), ("name", 8), ("unit", 3), ("decimals", 3), ("category", 6), ("loinc", 4)),
        ),
    )


class LabPanelForm(PrivateForm):
    code = forms.CharField(label=_("Código"), max_length=40, help_text=_("Letras minúsculas sem acento, números e _."))
    name = forms.CharField(label=_("Nome"), max_length=120)
    markers = forms.MultipleChoiceField(
        label=_("Marcadores"), widget=Boxes, help_text=_("O painel lista os marcadores na ordem desta lista.")
    )
    personal = forms.BooleanField(label=_("Só para mim"), required=False)

    sections = ((_("Painel"), (("code", 4), ("name", 8), ("markers", 12), ("personal", 12))),)

    def __init__(self, *args: Any, markers: Any = (), **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["markers"].choices = [(item.ref, f"{item.name} ({item.unit})") for item in markers]


class EncounterLabForm(PrivateForm):
    """The lab order of the encounter, inside its editor (#352): the indication and the search of exams.

    The fields carry the prefix ``lab``; the boxes of the exams found (``lab-pick``), the order's revision
    (``lab-revision``) and the buttons (``lab_add``, ``lab_panel:``, ``lab_remove:``, ``lab_issue``) are read by
    the view. The order is created when the first exam or the indication is saved.
    """

    clinical_indication = forms.CharField(
        label=_("Indicação clínica"),
        max_length=2000,
        required=False,
        widget=clinical_text(rows=3),
        help_text=_("Sai no pedido impresso, depois dos exames."),
    )
    search = forms.CharField(label=_("Buscar exame (nome, código ou LOINC)"), max_length=100, required=False)


class LabOrderForm(PrivateForm):
    """The lab order draft (#187): the clinical indication and the search of loose markers.

    The checked markers of the search and the panel of each button are read by the view from the
    POST and checked by the service; the search term goes only by POST, never to the URL.
    """

    clinical_indication = forms.CharField(
        label=_("Indicação clínica"),
        max_length=2000,
        required=False,
        widget=clinical_text(rows=3),
        help_text=_("Sai no pedido impresso, depois dos exames."),
    )
    query = forms.CharField(
        label=_("Buscar marcador (nome, código ou LOINC)"),
        max_length=100,
        required=False,
        widget=forms.SearchInput(attrs={"spellcheck": "false", "aria-describedby": "query-hint"}),
    )


# The keys of the lab results service whose field has another name on the pages (#188).
LAB_RESULTS_ALIASES = {"order_id": "order", "attachment_id": "attachment"}


class NewLabResultsForm(PrivateForm):
    """A new set of lab results (#188): the collection, the laboratory, the order, the report and the pregnancy.

    The pregnancy is asked only when no app informs it and the patient is not of the male sex; the
    view removes the field otherwise. Orders and attachments are those of the chart, by ``sysid``.
    """

    collected_on = forms.DateField(label=_("Data da coleta"), widget=_date())
    lab_name = forms.CharField(
        label=_("Laboratório"),
        max_length=120,
        required=False,
        help_text=_("Com o nome, valem as faixas desse laboratório cadastradas no catálogo de exames."),
    )
    order = forms.ChoiceField(label=_("Pedido de exames"), required=False)
    attachment = forms.ChoiceField(label=_("Laudo anexado ao prontuário"), required=False)
    pregnancy = forms.ChoiceField(
        label=_("Gestação na data da coleta"),
        choices=(
            ("none", _("Fora da gestação")),
            ("t1", _("1º trimestre")),
            ("t2", _("2º trimestre")),
            ("t3", _("3º trimestre")),
        ),
        initial="none",
        widget=Radios,
        help_text=_("Escolhe as faixas de referência de gestante."),
    )

    sections = (
        (
            _("Coleta"),
            (("collected_on", 4), ("lab_name", 8), ("order", 6), ("attachment", 6), ("pregnancy", 12)),
        ),
    )

    def __init__(
        self, *args: Any, orders: Any = (), attachments: Any = (), ask_pregnancy: bool = True, **kwargs: Any
    ) -> None:
        super().__init__(*args, **kwargs)
        self.fields["order"].choices = [
            ("", _("Lançamento avulso")),
            *((str(item.sysid), item.code) for item in orders),
        ]
        self.fields["attachment"].choices = [
            ("", _("Sem laudo anexado")),
            *(
                (str(item.sysid), f"{item.filename} · {timezone.localtime(item.created_at):%d/%m/%Y}")
                for item in attachments
            ),
        ]
        if not ask_pregnancy:
            del self.fields["pregnancy"]


class LabResultsForm(PrivateForm):
    """The search of loose markers in the results editor (#188); the values of each row are read by the view."""

    query = forms.CharField(
        label=_("Buscar marcador (nome, código ou LOINC)"),
        max_length=100,
        required=False,
        widget=forms.SearchInput(attrs={"spellcheck": "false", "aria-describedby": "query-hint"}),
    )


ARCHIVE_KINDS = Archive.Kind
MEDICATION_STATUSES = Medication.Status


# ------------------------------------------------------------------------------ exam reports (#358, #359)


def _report_codes(value: str) -> tuple[str, ...]:
    """The TUSS codes typed in a template: separated by commas, spaces or lines; the service checks them."""
    return tuple(dict.fromkeys(item for item in re.split(r"[\s,;]+", value or "") if item))


class ReportTemplateForm(PrivateForm):
    """A clinic's report template (#358): its name, the exams it reports, the three sections and the phrases."""

    name = forms.CharField(label=_("Nome"), max_length=120)
    exam_codes = forms.CharField(
        label=_("Exames (códigos TUSS)"),
        required=False,
        max_length=400,
        help_text=_(
            "Os códigos de 8 dígitos dos exames que o modelo lauda, separados por vírgula. Vazio: qualquer exame."
        ),
    )
    technique = forms.CharField(label=_("Técnica"), widget=clinical_text(4), required=False)
    findings = forms.CharField(label=_("Achados"), widget=clinical_text(6), required=False)
    conclusion = forms.CharField(label=_("Conclusão"), widget=clinical_text(3), required=False)
    phrases = forms.CharField(
        label=_("Frases prontas"),
        widget=forms.Textarea(attrs={"rows": 4}),
        required=False,
        help_text=_("Uma por linha. O editor do laudo as mostra para copiar."),
    )
    service_aliases = {"sections": "conclusion"}

    def values(self) -> dict[str, Any]:
        data = self.cleaned_data
        return {
            "name": data["name"],
            "exam_codes": _report_codes(data["exam_codes"]),
            "sections": {name: data[name] for name in ("technique", "findings", "conclusion")},
            "phrases": tuple(line.strip() for line in (data["phrases"] or "").splitlines() if line.strip()),
        }


class NewReportForm(forms.Form):
    """The template and, optionally, the issued lab order of a new report (#359)."""

    template = forms.ChoiceField(label=_("Modelo de laudo"))
    order = forms.ChoiceField(label=_("Pedido de exames"), required=False)
    service_aliases = {"template_ref": "template", "order_id": "order"}

    def __init__(self, *args: Any, templates: Any = (), orders: Any = (), **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["template"].choices = [(item.ref, item.name) for item in templates]
        self.fields["order"].choices = [("", _("Sem pedido: laudo avulso")), *orders]


REPORT_IMAGE_TYPES = ("image/jpeg", "image/png")


def _limits(field: Any) -> Any:
    """A report field (``ReportFieldInfo``, limits as text) with the numeric limits the section controls take."""
    from dataclasses import replace

    return replace(
        field,
        min=float(field.min) if field.min else None,
        max=float(field.max) if field.max else None,
    )


class ReportForm(PrivateForm):
    """The draft of a report (#359): the exam, the template's values, one text per section and the images.

    The sections are ``s_<name>`` and the values ``v_<name>``; numbers are typed with comma or point.
    """

    exam_name = forms.CharField(label=_("Exame"), max_length=300, required=False)

    def __init__(self, *args: Any, info: Any, images: Any = (), **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.report_fields = info.fields
        raw = dict(info.values)
        self.initial.setdefault("exam_name", info.header.exam_name)
        for field in info.fields:
            name = f"v_{field.name}"
            self.fields[name] = _field(_limits(field))
            value = raw.get(field.name)
            if field.kind == "decimal" and value:
                value = value.replace(".", ",")
            elif field.kind == "date" and value:
                value = date.fromisoformat(value)
            elif field.kind == "boolean":
                value = value == "1"
            self.initial.setdefault(name, value)
        required = set(info.required_sections)
        for name, label, text in info.sections:
            self.fields[f"s_{name}"] = forms.CharField(
                label=label,
                widget=clinical_text(8 if name == "findings" else 4),
                required=False,
                help_text=_("Obrigatória para emitir o laudo.") if name in required else "",
            )
            self.initial.setdefault(f"s_{name}", text)
        choices = [(str(item.sysid), item.filename) for item in images if item.content_type in REPORT_IMAGE_TYPES]
        if choices:
            self.fields["attachments"] = forms.MultipleChoiceField(
                label=_("Imagens do prontuário"),
                choices=choices,
                required=False,
                widget=forms.CheckboxSelectMultiple,
                help_text=_("As imagens anexadas ao prontuário que acompanham o laudo."),
            )
            self.initial.setdefault("attachments", [str(item.sysid) for item in info.attachments])
        self.service_aliases = {
            **{name: f"s_{name}" for name, _label, _text in info.sections},
            **{field.name: f"v_{field.name}" for field in info.fields},
            "attachment_ids": "attachments",
        }

    def clean(self) -> dict[str, Any]:
        data = super().clean()
        for field in self.report_fields:
            name = f"v_{field.name}"
            value = data.get(name)
            if field.kind in ("integer", "decimal") and value not in (None, ""):
                text = str(value).strip().replace(",", ".")
                try:
                    data[name] = int(text) if field.kind == "integer" else Decimal(text)
                except (ValueError, ArithmeticError):
                    self.add_error(name, _("Informe um número."))
        return data

    def section_texts(self) -> dict[str, str]:
        return {name.removeprefix("s_"): value for name, value in self.cleaned_data.items() if name.startswith("s_")}

    def values(self) -> dict[str, Any] | None:
        if not self.report_fields:
            return None
        return {
            name.removeprefix("v_"): value
            for name, value in self.cleaned_data.items()
            if name.startswith("v_") and value not in (None, "")
        }

    def attachment_ids(self) -> tuple[str, ...]:
        return tuple(self.cleaned_data.get("attachments") or ())


class ReportFilterForm(forms.Form):
    """The filters of the reports queue (#360): exam (TUSS code), executor and period, in the query."""

    exame = forms.CharField(label=_("Exame (código TUSS)"), required=False, max_length=8)
    executante = forms.ChoiceField(label=_("Executante"), required=False)
    de = forms.DateField(label=_("Desde"), required=False, widget=_date())
    ate = forms.DateField(label=_("Até"), required=False, widget=_date())

    def __init__(self, *args: Any, authors: Any = (), **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["executante"].choices = [("", _("Todos")), *authors]

    def clean_exame(self) -> str:
        value = (self.cleaned_data.get("exame") or "").strip()
        if value and not re.fullmatch(r"[0-9]{8}", value):
            raise forms.ValidationError(_("Informe os 8 dígitos do código TUSS."))
        return value
