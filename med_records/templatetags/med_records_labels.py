"""Template filters of the records pages: labels of stored codes and the core state and marker of each one.

``{{ code|records_label:"allergy_status" }}`` is the translated label of a stored choice; ``records_state`` and
``records_marker`` give the core code of the tone this app chose, so ``status_badge`` and ``marker`` draw it.
"""

from django import template

from ..models import (
    AccessLog,
    Allergy,
    Archive,
    Encounter,
    EntryTemplate,
    LabCategory,
    LabPregnancy,
    LabResult,
    LabResultSet,
    LabSex,
    Medication,
)

register = template.Library()


@register.filter
def records_when(value: object) -> str:
    """The "Quando" of a record of the chart's trail (#376), in a <time>: the day ("14 dez") over the hour ("09:40").

    An instant is read on the active clock (the clinic's, on every records page) and has the day and the hour;
    a date (the collection of results) has only the day. Empty for none: a draft document has no moment yet.
    """
    from datetime import date, datetime

    from django.utils import timezone
    from django.utils.dateformat import format as date_format
    from django.utils.html import format_html

    if not isinstance(value, date):
        return ""
    if isinstance(value, datetime):
        local = timezone.localtime(value) if timezone.is_aware(value) else value
        return format_html(
            '<time class="records-when" datetime="{}"><span class="records-when-day">{}</span> '
            '<span class="records-when-time">{}</span></time>',
            local.isoformat(timespec="seconds"),
            date_format(local, "j b"),
            date_format(local, "H:i"),
        )
    day = timezone.localtime(value) if isinstance(value, datetime) and timezone.is_aware(value) else value
    day = day.date() if isinstance(day, datetime) else day
    return format_html(
        '<time class="records-when" datetime="{}"><span class="records-when-day">{}</span></time>',
        day.isoformat(),
        date_format(day, "j b"),
    )


CHOICES = {
    "allergy_category": Allergy.Category,
    "allergy_severity": Allergy.Severity,
    "allergy_status": Allergy.Status,
    "medication_status": Medication.Status,
    "access_action": AccessLog.Action,
    "archive_kind": Archive.Kind,
    "template_kind": EntryTemplate.Kind,
    "encounter_kind": Encounter.Kind,
    "lab_category": LabCategory,
    "lab_sex": LabSex,
    "lab_pregnancy": LabPregnancy,
    "lab_flag": LabResult.Flag,
    "result_sex": LabResultSet.Sex,
    "result_pregnancy": LabResultSet.Pregnancy,
}

# The core's status_badge and marker read fixed maps (#121): a state or marker of this app is shown with a core code
# of the same tone and this app's own label. Tones: success concluído; brand em andamento; warning pede atenção;
# danger falhou ou é irreversível; neutral inativo, encerrado ou rascunho.
STATE_TONE_CODE = {
    "success": "completed",
    "brand": "running",
    "warning": "pending",
    "danger": "failed",
    "neutral": "withdrawn",
}
MARKER_TONE_CODE = {"brand": "primary", "warning": "locked", "neutral": "private"}
TONES = {
    # An encounter and a document have no stored status: the page names the state from signed/issued/replaced.
    ("encounter", "draft"): "neutral",
    ("encounter", "signed"): "success",
    ("document", "draft"): "neutral",
    ("document", "issued"): "success",
    ("document", "replaced"): "neutral",
    ("allergy_status", "active"): "warning",
    ("allergy_status", "resolved"): "neutral",
    ("allergy_status", "refuted"): "neutral",
    ("medication_status", "active"): "brand",
    ("medication_status", "suspended"): "warning",
    ("medication_status", "ended"): "neutral",
    # An item of the archive's own lab catalog (#186): active or deactivated.
    ("lab_item", "True"): "success",
    ("lab_item", "False"): "neutral",
    # A reference table of the installation (#377): loaded, or not loaded (the switch off).
    ("reference_table", "loaded"): "success",
    ("reference_table", "missing"): "warning",
    # A lab order (#187): a draft, or issued as an exam request document.
    ("lab_order", "draft"): "neutral",
    ("lab_order", "issued"): "success",
    ("lab_order", "discarded"): "neutral",  # #201: a draft its author gave up.
    # A lab result set (#188): a draft, confirmed, or corrected by a newer confirmed set.
    ("lab_results", "draft"): "neutral",
    ("lab_results", "confirmed"): "success",
    ("lab_results", "superseded"): "neutral",
    # An exam report (#359–#361): a draft, issued, corrected by a newer issued one, given up; "pending" is an
    # issued order still waiting for its report in the queue (#360).
    ("report", "draft"): "neutral",
    ("report", "pending"): "warning",
    ("report", "issued"): "success",
    ("report", "replaced"): "neutral",
    ("report", "discarded"): "neutral",
    # A result against its photographed range: out of it asks attention, no comparison is neutral.
    ("lab_flag", "low"): "warning",
    ("lab_flag", "high"): "warning",
    ("lab_flag", "normal"): "success",
    ("lab_flag", "unknown"): "neutral",
}


@register.filter
def records_label(value: object, kind: str) -> str:
    """The translated label of a stored code: {{ item.status|records_label:"allergy_status" }}."""
    choices = CHOICES.get(kind)
    if choices is None:
        return str(value)
    return str(dict(choices.choices).get(value, value))


@register.filter
def records_state(value: object, kind: str) -> str:
    """The core state code with this app's tone: {{ code|records_state:"allergy_status"|status_badge:label }}."""
    return STATE_TONE_CODE[TONES.get((kind, str(value)), "neutral")]


@register.filter
def records_tone(value: object) -> str:
    """The core state code of a tone the page chose: {{ row.tone|records_tone|status_badge:row.wait }}."""
    return STATE_TONE_CODE.get(str(value), STATE_TONE_CODE["neutral"])


@register.filter
def records_marker(tone: object) -> str:
    """The core marker code of a tone: {{ "neutral"|records_marker|marker:_("Pessoal") }}."""
    return MARKER_TONE_CODE.get(str(tone), "private")
