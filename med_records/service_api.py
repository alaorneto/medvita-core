"""Service API of the records app: the only module other apps may import (docs/service-api.md).

The pages and the REST API of this app call it too. Clinical content leaves only through the
methods that say so, and every such read is recorded in the chart's read trail. The deprecated
``register_encounter_panel`` and ``register_document_panel`` contribute to the slots of the signed
encounter and of the issued document (#178).
"""

from __future__ import annotations

import re
import warnings
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, BinaryIO
from uuid import UUID

from django.utils import timezone
from django.utils.translation import gettext

from skeleton.service_api import (
    Conflict,
    Forbidden,
    InvalidInput,
    NotFound,
    Page,
    ServiceAPI,
    as_utc,
    as_uuid,
    paginate,
    request_memo,
    service_method,
)
from skeleton.service_api.files import AttachmentInfo

from . import common, slots
from .extension import (
    ConsumableItem,
    DocumentKind,
    DocumentPanel,
    EncounterPanel,
    LabScope,
    ReportSection,
    ReportTemplate,
    SectionField,
    SectionType,
    _caller_label,
    register_consumable_provider,
    register_document_kind,
    register_document_note,
    register_lab_scope,
    register_pregnancy_status_provider,
    register_report_template,
    register_section_type,
)
from .models import (
    AccessLog,
    Allergy,
    Archive,
    ArchiveLabMarker,
    ArchiveLabPanel,
    ArchiveLabRange,
    ArchiveReportTemplate,
    ClinicalDocument,
    Encounter,
    EncounterConsumption,
    EncounterSection,
    EntryTemplate,
    ExamReport,
    LabCategory,
    LabExam,
    LabMarker,
    LabOrder,
    LabOrderItem,
    LabPanel,
    LabPregnancy,
    LabReferenceRange,
    LabResult,
    LabResultSeen,
    LabResultSet,
    LabSex,
    LoincTerm,
    Medication,
    PatientChart,
)

APP_LABEL = common.APP_LABEL
APP_ID = "io.medvita.records"
ARCHIVE_TABLE = "med_records.archive"
# Container tables the built-in member role gets read and update on (the records decide the rest).
MEMBER_TABLES = (ARCHIVE_TABLE,)
# The suite's profiles whose people work in the charts (#218): who is in them and reads no archive yet
# may ask for one; anyone else reads that the chart is for the health professionals.
CLINICAL_PROFILES = ("med_patients.health_professional", "med_patients.physician")

__all__ = [
    "SectionLine",
    "SectionReading",
    "record_kind_label",
    "section_reading",
    "AccessLogEntry",
    "ConsumptionNotice",
    "RecordsReading",
    "TemplateSectionInput",
    "TemplateInfo",
    "DocumentInfo",
    "PortalDocument",
    "DocumentHeader",
    "APP_ID",
    "AllergyInfo",
    "ArchiveInfo",
    "ChartInfo",
    "ChartSummary",
    "DocumentKind",
    "EncounterHeader",
    "EncounterInfo",
    "OpenEncounterInfo",
    "Icd10Info",
    "MedicationInfo",
    "RecordsService",
    "SectionField",
    "SealCheck",
    "SectionInfo",
    "SectionType",
    "register_document_kind",
    "register_section_type",
    "EncounterPanel",
    "DocumentPanel",
    "PanelInfo",
    "register_encounter_panel",
    "register_document_panel",
    "ConsumableItem",
    "ConsumableOption",
    "ConsumptionInfo",
    "ConsumptionInput",
    "register_consumable_provider",
    "DraftInfo",
    "EncounterLine",
    "LabExamInfo",
    "LoincTermInfo",
    "ReferenceTableInfo",
    "LabMarkerInfo",
    "LabRangeInfo",
    "LabPanelInfo",
    "LabOrderHeader",
    "LabOrderItemInfo",
    "LabOrderInfo",
    "LabScope",
    "register_lab_scope",
    "LabResultSetHeader",
    "LabResultInfo",
    "LabResultSetInfo",
    "LabPoint",
    "LabCell",
    "LabTableColumn",
    "LabTableRow",
    "LabTable",
    "LabEvolution",
    "LabSetSummary",
    "register_pregnancy_status_provider",
    "register_document_note",
    "AppointmentDrafts",
    "ReportSection",
    "ReportTemplate",
    "register_report_template",
    "ReportFieldInfo",
    "ReportTemplateInfo",
    "ReportHeader",
    "ReportInfo",
    "PendingReport",
    "ReportPdfInfo",
    "PdfInfo",
]


# --------------------------------------------------------------------------------------- DTOs


@dataclass(frozen=True, slots=True)
class OpenEncounterInfo:
    """Open draft encounter state of the actor for one patient (#394): never carries clinical content."""

    patient_id: UUID
    state: str


@dataclass(frozen=True, slots=True)
class ArchiveInfo:
    sysid: UUID
    name: str
    kind: str
    is_default: bool
    revision: int
    writable: bool = False


def archive_info(row: Archive, *, writable: bool = False) -> ArchiveInfo:
    return ArchiveInfo(row.pk, row.name, row.kind, row.is_default, row.revision, writable)


@dataclass(frozen=True, slots=True)
class RecordsReading:
    """What the records app is to a person (#218), for the menu and the entry page only.

    ``reads``: reads some archive clinically. ``may_read``: reads, or works in the charts (a group of
    the profiles Profissional de saúde or Médico, or a professional of the practice) and may ask for
    an archive. ``manages``: has ``access.manage``. ``configured``: some archive exists.
    """

    reads: bool
    may_read: bool
    manages: bool
    configured: bool


@dataclass(frozen=True, slots=True)
class ChartInfo:
    """A chart without clinical content: which patient, which archive, when it was last written."""

    sysid: UUID
    archive_id: UUID
    patient_id: UUID
    opened_at: datetime
    last_entry_at: datetime | None
    revision: int
    writable: bool = False
    # #202: the actor manages the access of the archive (its owner or an administrator), so reads the trail.
    can_read_access_log: bool = False


def chart_info(row: PatientChart, *, writable: bool = False, can_read_access_log: bool = False) -> ChartInfo:
    return ChartInfo(
        row.pk,
        row.archive_id,
        row.patient_id,
        as_utc(row.opened_at),
        as_utc(row.last_entry_at) if row.last_entry_at else None,
        row.revision,
        writable,
        can_read_access_log,
    )


@dataclass(frozen=True, slots=True)
class EncounterHeader:
    """An encounter without clinical content: what lists show.

    ``updated_at`` is when it last changed (#464): the last save of a draft, the seal of a signed one.
    """

    sysid: UUID
    chart_id: UUID
    patient_id: UUID
    code: str
    kind: str
    occurred_at: datetime
    author_id: UUID
    author_name: str
    author_council: str
    appointment_id: UUID | None
    amends_id: UUID | None
    signed: bool
    signed_at: datetime | None
    seal_digest: str
    revision: int
    updated_at: datetime | None = None


def encounter_header(row: Encounter) -> EncounterHeader:
    return EncounterHeader(
        row.pk,
        row.chart_id,
        row.patient_id,
        row.code,
        row.kind,
        as_utc(row.occurred_at),
        row.author_id,
        row.author_name,
        row.author_council,
        row.appointment_id,
        row.amends_id,
        row.sealed_at is not None,
        as_utc(row.sealed_at) if row.sealed_at else None,
        row.seal_digest,
        row.revision,
        as_utc(row.updated_at) if row.updated_at else None,
    )


@dataclass(frozen=True, slots=True)
class AppointmentDrafts:
    """The drafts started from one appointment (#199), without clinical content.

    ``count`` is how many encounters linked to the appointment are still drafts, by anyone;
    ``own_id`` is the actor's own draft of it (the one "Continuar atendimento" opens), or ``None``.
    """

    appointment_id: UUID
    count: int
    own_id: UUID | None


@dataclass(frozen=True, slots=True)
class SectionInfo:
    """A section with its content; ``data_json`` is the structured data as canonical JSON text."""

    sysid: UUID
    section_type: str
    type_version: int
    position: int
    data_json: str
    text: str


def section_info(row: EncounterSection) -> SectionInfo:
    from skeleton.common.sealing import canonical_bytes

    return SectionInfo(
        row.pk, row.section_type, row.type_version, row.position, canonical_bytes(row.data).decode(), row.text
    )


@dataclass(frozen=True, slots=True)
class SectionLine:
    """One filled field of a section as a person reads it: its label and its value in text, with the unit."""

    label: str
    value: str


@dataclass(frozen=True, slots=True)
class SectionReading:
    """A section as the page of the encounter shows it: its label, the filled fields in order and the free text."""

    label: str
    lines: tuple[SectionLine, ...]
    text: str


def section_reading(section: SectionInfo) -> SectionReading:
    """The labels and values of a section the caller already read, as the encounter's page shows them (#457).

    For an app that shows, exports or summarizes the encounter it read through ``RecordsService``:
    the fields of the version the section was saved with, with the unit, the chosen option, the
    ICD-10 codes, yes or no and the date as dd/mm/yyyy; an empty field is left out. A type that is
    not registered any more reads with its own code and field names. It only formats what it
    gets: no query, no authorization and nothing in the trail.
    """
    from .reading import section_lines

    label, lines = section_lines(section)
    return SectionReading(label, tuple(SectionLine(name, value) for name, value in lines), section.text or "")


def record_kind_label(kind: str) -> str:
    """The label of a kind of encounter or of document (``EncounterHeader.kind``, ``DocumentHeader.kind``; #457).

    A kind that is not registered any more reads as its own code.
    """
    from .extension import DOCUMENT_KINDS

    if kind in Encounter.Kind.values:
        return str(Encounter.Kind(kind).label)
    found = DOCUMENT_KINDS.get(kind)
    return str(found.label) if found is not None else str(kind)


@dataclass(frozen=True, slots=True)
class EncounterInfo:
    """An encounter with its sections (clinical content: every read is recorded in the trail)."""

    header: EncounterHeader
    sections: tuple[SectionInfo, ...]
    addenda: tuple[EncounterHeader, ...]
    writable: bool
    appointment_completed: bool = False
    consumption: tuple[ConsumptionInfo, ...] = ()


def _instant(value: datetime, field: str) -> datetime:
    """A moment given to a filter, in UTC; one without a time zone is refused on its field."""
    try:
        return as_utc(value)
    except (TypeError, ValueError):
        raise InvalidInput({field: [gettext("Informe a data e a hora com o fuso.")]}) from None


# The chief complaint shown in the chart's history: a line, never the whole anamnesis.
REASON_LENGTH = 80


@dataclass(frozen=True, slots=True)
class EncounterLine:
    """A line of the chart's history: the header, the types of its sections and the chief complaint.

    ``section_types`` are the codes of the sections, in the order of the record; ``reason`` is the
    "Queixa principal" of the anamnesis, cut to 80 characters ("" without one). Clinical content.
    """

    header: EncounterHeader
    section_types: tuple[str, ...]
    reason: str


@dataclass(frozen=True, slots=True)
class DraftInfo:
    """A draft the actor wrote and has not signed or issued, without clinical content.

    ``kind`` is ``"encounter"`` (an addendum included) or ``"document"``; ``subtype`` is the kind of
    encounter (``consultation``, ``addendum``...) or the code of the document kind; ``title`` is the
    document's title ("" for an encounter).
    """

    sysid: UUID
    kind: str
    chart_id: UUID
    patient_id: UUID
    code: str
    subtype: str
    title: str
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class ConsumptionInfo:
    """An item consumed in the encounter, as recorded: a photograph of the provider's offer.

    ``item_label`` is health data (a vaccine says why the patient came); ``quantity`` is decimal
    text ("1", "0.5"), never a float.
    """

    sysid: UUID
    provider: str
    item_ref: str
    item_label: str
    unit: str
    quantity: str
    lot: str


def consumption_info(row: EncounterConsumption) -> ConsumptionInfo:
    return ConsumptionInfo(
        row.pk, row.provider, row.item_ref, row.item_label, row.unit, _quantity_text(row.quantity), row.lot
    )


@dataclass(frozen=True, slots=True)
class ConsumptionNotice:
    """What the consumer of ``items_consumed`` of an app needs of the item (#433): where, by whom and when.

    The encounter, its appointment, the professional of the appointment (``None`` without one), the
    author and the time, with the provider's reference and the quantity. Never the patient nor the
    item's label, which may say why the patient came.
    """

    consumption_id: UUID
    encounter_id: UUID
    appointment_id: UUID | None
    professional_id: UUID | None
    author_id: UUID
    occurred_at: datetime
    provider: str
    item_ref: str
    quantity: str
    lot: str


def _quantity_text(value: Decimal) -> str:
    """``1``, ``0.5``, ``10``: the decimal without trailing zeros nor exponent."""
    return format(Decimal(value).normalize(), "f")


@dataclass(frozen=True, slots=True)
class ConsumptionInput:
    """An item to record as consumed: one the provider offers (``provider`` code and ``item_ref``).

    ``quantity`` is a positive integer or decimal (text, ``int`` or ``Decimal``, up to 3 places).
    """

    provider: str
    item_ref: str
    quantity: Any = 1
    lot: str = ""


@dataclass(frozen=True, slots=True)
class ConsumableOption:
    """An item a provider of an active app offers the actor to record as consumed."""

    provider: str
    ref: str
    label: str
    unit: str


@dataclass(frozen=True, slots=True)
class SealCheck:
    """Whether a record is signed and whether its stored content still matches the seal."""

    sysid: UUID
    signed: bool
    valid: bool
    seal_digest: str
    signed_at: datetime | None


def seal_extra(encounter: Encounter) -> dict[str, Any]:
    """What the seal digest covers besides the frozen columns: the references and the sections.

    The references (chart, patient, author, appointment, amended encounter) are immutable from
    creation; the sections are frozen by ``seal_parent``. Stable order, no floats.
    """
    rows = EncounterSection.objects.filter(encounter_id=encounter.pk).order_by("sysid")
    consumed = EncounterConsumption.objects.filter(encounter_id=encounter.pk).order_by("sysid")
    extra = {
        "references": {
            "chart": encounter.chart_id,
            "patient": encounter.patient_id,
            "author": encounter.author_id,
            "appointment": encounter.appointment_id,
            "amends": encounter.amends_id,
        },
        "sections": [
            {
                "sysid": row.pk,
                "section_type": row.section_type,
                "type_version": row.type_version,
                "position": row.position,
                "data": row.data,
                "text": row.text,
            }
            for row in rows
        ],
    }
    if consumed:
        # Only when there is some: the digest of an encounter without items is the one it always had.
        extra["consumption"] = [
            {
                "sysid": row.pk,
                "provider": row.provider,
                "item_ref": row.item_ref,
                "item_label": row.item_label,
                "unit": row.unit,
                "quantity": _quantity_text(row.quantity),
                "lot": row.lot,
            }
            for row in consumed
        ]
    return extra


@dataclass(frozen=True, slots=True)
class AllergyInfo:
    sysid: UUID
    chart_id: UUID
    substance: str
    category: str
    reaction: str
    severity: str
    status: str
    noted_on: date | None
    revision: int


def allergy_info(row: Allergy) -> AllergyInfo:
    return AllergyInfo(
        row.pk,
        row.chart_id,
        row.substance,
        row.category,
        row.reaction,
        row.severity,
        row.status,
        row.noted_on,
        row.revision,
    )


@dataclass(frozen=True, slots=True)
class MedicationInfo:
    sysid: UUID
    chart_id: UUID
    name: str
    dose: str
    route: str
    frequency: str
    started_on: date | None
    ended_on: date | None
    status: str
    note: str
    revision: int


def medication_info(row: Medication) -> MedicationInfo:
    return MedicationInfo(
        row.pk,
        row.chart_id,
        row.name,
        row.dose,
        row.route,
        row.frequency,
        row.started_on,
        row.ended_on,
        row.status,
        row.note,
        row.revision,
    )


@dataclass(frozen=True, slots=True)
class ChartSummary:
    """What the chart page shows first (clinical content: the read is recorded in the trail)."""

    chart: ChartInfo
    allergies: tuple[AllergyInfo, ...]
    medications: tuple[MedicationInfo, ...]
    latest: tuple[EncounterHeader, ...]


def _allergy_rows(actor: Any, chart: PatientChart) -> list[Allergy]:
    from django.db.models import Case, IntegerField, Value, When

    order = Case(
        When(status="active", severity="severe", then=Value(0)),
        When(status="active", then=Value(1)),
        default=Value(2),
        output_field=IntegerField(),
    )
    rows = common.authorized(Allergy, user=actor, action="read").filter(chart=chart)
    return list(rows.order_by(order, "substance", "sysid")[:200])


def _medication_rows(actor: Any, chart: PatientChart) -> list[Medication]:
    from django.db.models import Case, IntegerField, Value, When

    order = Case(When(status="active", then=Value(0)), default=Value(1), output_field=IntegerField())
    rows = common.authorized(Medication, user=actor, action="read").filter(chart=chart)
    return list(rows.order_by(order, "name", "sysid")[:200])


def _mark_entry(chart: PatientChart) -> None:
    chart.last_entry_at = timezone.now()
    chart.save(update_fields={"last_entry_at"})


@dataclass(frozen=True, slots=True)
class Icd10Info:
    code: str
    description: str
    is_category: bool


@dataclass(frozen=True, slots=True)
class LoincTermInfo:
    """A LOINC laboratory term (#377): ``name`` is the official name shown next to the code.

    ``name`` is the Brazilian Portuguese fully-specified name of the linguistic variant (its parts joined by
    ``:``), or ``long_common_name`` when the variant lacks the term; ``version`` is the LOINC release.
    """

    code: str
    name: str
    long_common_name: str
    version: str


@dataclass(frozen=True, slots=True)
class ReferenceTableInfo:
    """A reference table that comes with the installation (#377): ``key`` is ``icd10``, ``tuss`` or ``loinc``.

    ``size`` is how many rows are loaded (0 when the table was not loaded) and ``version`` the release of
    the loaded rows, ``""`` when empty.
    """

    key: str
    version: str
    size: int


@dataclass(frozen=True, slots=True)
class LabExamInfo:
    """A laboratory exam of the TUSS (#353): ``ref`` is ``t:<code>``, what ``add_lab_order_items`` takes."""

    ref: str
    code: str
    term: str
    version: str


@dataclass(frozen=True, slots=True)
class LabMarkerInfo:
    """A lab marker: ``ref`` is ``g:<sysid>`` in the reference catalog, ``a:<sysid>`` in the archive's own.

    ``origin`` is ``catalog`` or ``archive``; ``catalog_version`` is empty for an own marker and
    ``archive_id`` is empty for a catalog one. ``decimals`` is how many places a result shows.
    """

    ref: str
    code: str
    name: str
    unit: str
    loinc: str
    category: str
    decimals: int
    origin: str
    catalog_version: str
    archive_id: UUID | None
    is_active: bool
    revision: int


@dataclass(frozen=True, slots=True)
class LabRangeInfo:
    """A reference range: ``low`` and ``high`` are decimals in canonical text (point), ``""`` when open.

    Ages are months in ``[age_min_months, age_max_months)``, ``None`` when open. ``source`` is where
    the catalog took the values from, or the clinic's laboratory (``lab_name``) for an own range.
    """

    ref: str
    marker_ref: str
    sex: str
    age_min_months: int | None
    age_max_months: int | None
    pregnancy: str
    low: str
    high: str
    label: str
    source: str
    lab_name: str
    origin: str
    catalog_version: str
    archive_id: UUID | None
    is_active: bool
    revision: int


@dataclass(frozen=True, slots=True)
class LabPanelInfo:
    """A lab panel and its ordered ``marker_refs``; an own panel with ``personal`` is only its author's."""

    ref: str
    code: str
    name: str
    marker_refs: tuple[str, ...]
    origin: str
    catalog_version: str
    archive_id: UUID | None
    personal: bool
    is_active: bool
    revision: int


def _global_marker_info(row: LabMarker) -> LabMarkerInfo:
    return LabMarkerInfo(
        f"g:{row.pk}",
        row.code,
        row.name,
        row.unit,
        row.loinc,
        row.category,
        row.decimals,
        "catalog",
        row.catalog_version,
        None,
        True,
        row.revision,
    )


def _archive_marker_info(row: ArchiveLabMarker) -> LabMarkerInfo:
    return LabMarkerInfo(
        f"a:{row.pk}",
        row.code,
        row.name,
        row.unit,
        row.loinc,
        row.category,
        row.decimals,
        "archive",
        "",
        row.archive_id,
        row.is_active,
        row.revision,
    )


def _global_range_info(row: LabReferenceRange, marker_ref: str) -> LabRangeInfo:
    from .labs import decimal_text

    return LabRangeInfo(
        f"g:{row.pk}",
        marker_ref,
        row.sex,
        row.age_min_months,
        row.age_max_months,
        row.pregnancy,
        decimal_text(row.low),
        decimal_text(row.high),
        row.label,
        row.source,
        "",
        "catalog",
        row.catalog_version,
        None,
        True,
        row.revision,
    )


def _archive_range_info(row: ArchiveLabRange, marker_ref: str) -> LabRangeInfo:
    from .labs import decimal_text

    return LabRangeInfo(
        f"a:{row.pk}",
        marker_ref,
        row.sex,
        row.age_min_months,
        row.age_max_months,
        row.pregnancy,
        decimal_text(row.low),
        decimal_text(row.high),
        row.label,
        row.lab_name,
        row.lab_name,
        "archive",
        "",
        row.archive_id,
        row.is_active,
        row.revision,
    )


@dataclass(frozen=True, slots=True)
class TemplateSectionInput:
    """One section of an encounter template: ``data`` are ``(field, value)`` pairs."""

    section_type: str
    text: str = ""
    data: tuple[tuple[str, Any], ...] = ()


@dataclass(frozen=True, slots=True)
class TemplateInfo:
    sysid: UUID
    archive_id: UUID
    name: str
    specialty: str
    kind: str
    sections_json: str
    document_kind: str
    body: str
    personal: bool
    is_active: bool
    revision: int


def template_info(row: EntryTemplate) -> TemplateInfo:
    from skeleton.common.sealing import canonical_bytes

    return TemplateInfo(
        row.pk,
        row.archive_id,
        row.name,
        row.specialty,
        row.kind,
        canonical_bytes(row.sections).decode(),
        row.document_kind,
        row.body,
        row.author_id is not None,
        row.is_active,
        row.revision,
    )


@dataclass(frozen=True, slots=True)
class DocumentHeader:
    """A clinical document without its text: what lists show."""

    sysid: UUID
    chart_id: UUID
    patient_id: UUID
    code: str
    kind: str
    title: str
    issued: bool
    issued_at: datetime | None
    author_id: UUID
    author_name: str
    author_council: str
    encounter_id: UUID | None
    replaces_id: UUID | None
    replaced_by_code: str
    seal_digest: str
    revision: int
    # #198: the author confirmed, on issuing, that the text cites a substance of an active allergy.
    allergy_confirmed: bool = False


# What ``document_header`` reads of a row: a list never loads the text of the documents (#464).
DOCUMENT_HEADER_FIELDS = (
    "chart_id",
    "patient_id",
    "code",
    "kind",
    "title",
    "sealed_at",
    "issued_at",
    "author_id",
    "author_name",
    "author_council",
    "encounter_id",
    "replaces_id",
    "seal_digest",
    "revision",
    "allergy_confirmations",
)


def document_header(row: ClinicalDocument, *, replaced_by_code: str = "") -> DocumentHeader:
    return DocumentHeader(
        row.pk,
        row.chart_id,
        row.patient_id,
        row.code,
        row.kind,
        row.title,
        row.sealed_at is not None,
        as_utc(row.issued_at) if row.issued_at else None,
        row.author_id,
        row.author_name,
        row.author_council,
        row.encounter_id,
        row.replaces_id,
        replaced_by_code,
        row.seal_digest,
        row.revision,
        bool(row.allergy_confirmations),
    )


@dataclass(frozen=True, slots=True)
class DocumentInfo:
    """A clinical document with its text (clinical content: the read is recorded in the trail)."""

    header: DocumentHeader
    body: str
    notice: str
    writable: bool
    # Whether the actor may replace the issued document (#218): its author, or who manages the access
    # of the archive, writing it in both cases.
    can_replace: bool = False


@dataclass(frozen=True, slots=True)
class PortalDocument:
    """An issued clinical document in the portal (#424): what the list shows, never the text.

    ``pdf_id`` is the PDF to download (the signed one, derived from the rendered PDF, when there
    is one; else the newest), or ``None`` while the clinic has not generated it.
    """

    sysid: UUID
    patient_id: UUID
    code: str
    kind: str
    kind_label: str
    title: str
    issued_at: datetime | None
    author_name: str
    author_council: str
    pdf_id: UUID | None
    signed: bool


def document_extra(document: ClinicalDocument) -> dict[str, Any]:
    """What the seal digest covers besides the frozen columns: the immutable references.

    A document issued over an allergy warning (#198) adds the allergies confirmed; any other keeps the
    extra it was sealed with, so its digest does not change.
    """
    extra: dict[str, Any] = {
        "references": {
            "chart": document.chart_id,
            "patient": document.patient_id,
            "author": document.author_id,
            "encounter": document.encounter_id,
            "replaces": document.replaces_id,
        }
    }
    if document.allergy_confirmations:
        extra["allergy_confirmations"] = sorted(document.allergy_confirmations)
    return extra


@dataclass(frozen=True, slots=True)
class LabOrderHeader:
    """A lab order without its indication nor its items (#187): what lists show.

    ``status`` is ``draft`` or ``issued``; ``document_id`` is the exam request document the issue
    created; ``requested_at`` is the creation of the draft and, once issued, the issue.
    """

    sysid: UUID
    chart_id: UUID
    patient_id: UUID
    code: str
    status: str
    requested_at: datetime
    author_id: UUID
    encounter_id: UUID | None
    document_id: UUID | None
    item_count: int
    seal_digest: str
    revision: int


def lab_order_header(row: LabOrder, *, item_count: int) -> LabOrderHeader:
    return LabOrderHeader(
        row.pk,
        row.chart_id,
        row.patient_id,
        row.code,
        row.status,
        as_utc(row.requested_at),
        row.author_id,
        row.encounter_id,
        row.document_id,
        item_count,
        row.seal_digest,
        row.revision,
    )


@dataclass(frozen=True, slots=True)
class LabOrderItemInfo:
    """One marker of a lab order: the photograph taken when it was added and the panel that brought it."""

    sysid: UUID
    marker_ref: str
    marker_code: str
    marker_name: str
    panel_code: str
    panel_name: str
    position: int


def lab_order_item_info(row: LabOrderItem) -> LabOrderItemInfo:
    return LabOrderItemInfo(
        row.pk, row.marker_ref, row.marker_code, row.marker_name, row.panel_code, row.panel_name, row.position
    )


@dataclass(frozen=True, slots=True)
class LabOrderInfo:
    """A lab order with its indication and items (clinical content: the read is recorded in the trail).

    Once issued, ``document`` is the header of the exam request document and ``text`` its sealed
    text (the canonical text with the patient's name); in a draft both are empty.
    """

    header: LabOrderHeader
    clinical_indication: str
    items: tuple[LabOrderItemInfo, ...]
    writable: bool
    document: DocumentHeader | None
    text: str


def lab_order_extra(order: LabOrder) -> dict[str, Any]:
    """What the seal digest of a lab order covers besides the frozen columns: the references and the items."""
    rows = LabOrderItem.objects.filter(order_id=order.pk).order_by("sysid")
    return {
        "references": {
            "chart": order.chart_id,
            "patient": order.patient_id,
            "author": order.author_id,
            "encounter": order.encounter_id,
        },
        "items": [
            {
                "sysid": row.pk,
                "marker_ref": row.marker_ref,
                "marker_code": row.marker_code,
                "marker_name": row.marker_name,
                "panel_code": row.panel_code,
                "panel_name": row.panel_name,
                "position": row.position,
            }
            for row in rows
        ],
    }


@dataclass(frozen=True, slots=True)
class LabResultSetHeader:
    """A lab result set without its results nor the photographs (#188): what lists show.

    ``status`` is ``draft`` or ``confirmed``; ``supersedes_id`` is the confirmed set this one corrects
    and ``superseded_by_code`` the code of the confirmed set that corrected this one (empty while
    none did). ``order_id`` is the issued lab order the results answer, when any.
    """

    sysid: UUID
    chart_id: UUID
    patient_id: UUID
    code: str
    status: str
    collected_on: date
    author_id: UUID
    order_id: UUID | None
    supersedes_id: UUID | None
    superseded_by_code: str
    result_count: int
    confirmed_at: datetime | None
    seal_digest: str
    revision: int


# What ``lab_result_set_header`` reads of a row: a list never loads the photographs (#464).
LAB_RESULT_SET_HEADER_FIELDS = (
    "chart_id",
    "patient_id",
    "code",
    "status",
    "collected_on",
    "author_id",
    "order_id",
    "supersedes_id",
    "confirmed_at",
    "seal_digest",
    "revision",
)


def lab_result_set_header(row: LabResultSet, *, result_count: int, superseded_by_code: str = "") -> LabResultSetHeader:
    return LabResultSetHeader(
        row.pk,
        row.chart_id,
        row.patient_id,
        row.code,
        row.status,
        row.collected_on,
        row.author_id,
        row.order_id,
        row.supersedes_id,
        superseded_by_code,
        result_count,
        as_utc(row.confirmed_at) if row.confirmed_at is not None else None,
        row.seal_digest,
        row.revision,
    )


@dataclass(frozen=True, slots=True)
class LabResultInfo:
    """One result with the range photographed when it was entered (clinical content).

    ``value`` is the decimal in canonical text (point; empty for a qualitative result) and
    ``value_text`` the qualitative result or a note. ``range_low`` and ``range_high`` are canonical
    decimals, empty when open; ``range_ref`` is the range used (``g:``/``a:``), empty without one.
    ``flag`` is ``low``, ``normal``, ``high`` or ``unknown`` (no value or no range to compare with).
    """

    sysid: UUID
    marker_ref: str
    marker_code: str
    marker_name: str
    unit: str
    value: str
    value_text: str
    range_ref: str
    range_low: str
    range_high: str
    range_label: str
    range_source: str
    flag: str
    position: int


def lab_result_info(row: LabResult) -> LabResultInfo:
    return LabResultInfo(
        row.pk,
        row.marker_ref,
        row.marker_code,
        row.marker_name,
        row.unit,
        row.value,
        row.value_text,
        row.range_ref,
        row.range_low,
        row.range_high,
        row.range_label,
        row.range_source,
        row.flag,
        row.position,
    )


@dataclass(frozen=True, slots=True)
class LabResultSetInfo:
    """A lab result set with its photographs and results (clinical content: the read goes to the trail).

    ``sex``, ``age_months`` (``None`` without birth date) and ``pregnancy`` were photographed when the
    set was created; ``attachment_id`` is the chart attachment with the laboratory's report. In a
    draft from a lab order, ``pending`` are the ordered markers that have no result yet. ``order_code`` is
    the code of the order the results answer; ``ordered_by_actor`` says whether the actor asked for the
    exams, and ``seen_at`` when the actor saw the confirmed set (#464): marked by the actor or, for who
    confirmed the own order, the confirmation. ``None`` while it is new, and always for other readers.
    """

    header: LabResultSetHeader
    lab_name: str
    attachment_id: UUID | None
    sex: str
    age_months: int | None
    pregnancy: str
    results: tuple[LabResultInfo, ...]
    pending: tuple[LabMarkerInfo, ...]
    writable: bool
    order_code: str = ""
    ordered_by_actor: bool = False
    seen_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class OrderedLabResults:
    """A confirmed set that answers an exam the actor ordered (#464), with its results (clinical content).

    ``seen_at`` is when the actor saw it, ``None`` while it is new.
    """

    header: LabResultSetHeader
    results: tuple[LabResultInfo, ...]
    out_of_range: int
    seen_at: datetime | None


@dataclass(frozen=True, slots=True)
class NewLabResults:
    """How many results the actor ordered and did not see yet (#464), without naming any.

    ``sets`` counts the collections, ``results`` the exams in them, and ``since`` is the confirmation
    of the one waiting for longer (``None`` with nothing to see).
    """

    sets: int
    results: int
    since: datetime | None


@dataclass(frozen=True, slots=True)
class LabOrderResult:
    """The result an exam of a lab order got (#464): which set answers it, when it was collected and the mark."""

    marker_ref: str
    result_set_id: UUID
    collected_on: date
    flag: str


@dataclass(frozen=True, slots=True)
class LabPoint:
    """One point of the history of a marker: a result of a confirmed set that no correction replaced."""

    result_set_id: UUID
    code: str
    collected_on: date
    value: str
    value_text: str
    unit: str
    flag: str
    range_low: str
    range_high: str
    range_label: str


@dataclass(frozen=True, slots=True)
class LabCell:
    """One result in the table of the chart's exams (#189): the value, the qualitative text and the mark."""

    result_set_id: UUID
    value: str
    value_text: str
    unit: str
    flag: str


@dataclass(frozen=True, slots=True)
class LabTableColumn:
    """One collection of the table: a confirmed set that no correction replaced.

    Sets collected on the same day share a column while they have no exam in common (#201); the
    first one gives ``result_set_id`` and ``code``, and ``set_ids`` and ``set_codes`` list them all.
    ``lab_name`` names the laboratories of the column, for two columns of the same day.
    """

    result_set_id: UUID
    code: str
    collected_on: date
    set_ids: tuple[UUID, ...] = ()
    set_codes: tuple[str, ...] = ()
    lab_name: str = ""


@dataclass(frozen=True, slots=True)
class LabTableRow:
    """One marker of the table: a cell per column (``None`` without a result in that set).

    ``marker_ref`` is the reference of the newest result (for ``lab_evolution``); ``trend`` goes from
    the next to last numeric value to the last one in every set (``up``, ``down``, ``stable``; empty
    with fewer than two); ``latest_flag`` is the mark of the newest result.
    """

    marker_ref: str
    marker_code: str
    marker_name: str
    unit: str
    cells: tuple[LabCell | None, ...]
    trend: str
    latest_flag: str
    # #201: the heading the row is read under: the panel the exam was ordered under (``panel_code`` and its
    # name) or, loose, the catalog group of the marker (empty code); both empty: "Outros exames", last.
    panel_code: str = ""
    panel_name: str = ""


@dataclass(frozen=True, slots=True)
class LabTable:
    """The chart's results as markers by collection (clinical content: the read goes to the trail).

    ``columns`` are the newest collections asked for, oldest first; ``set_count`` counts every
    confirmed set in use, shown or not.
    """

    chart_id: UUID
    columns: tuple[LabTableColumn, ...]
    rows: tuple[LabTableRow, ...]
    set_count: int


@dataclass(frozen=True, slots=True)
class LabEvolution:
    """The history of one marker with its name and unit (the current version of a catalog marker)."""

    chart_id: UUID
    marker_ref: str
    marker_code: str
    marker_name: str
    unit: str
    points: tuple[LabPoint, ...]


@dataclass(frozen=True, slots=True)
class LabSetSummary:
    """The newest confirmed value of each marker of the chart, counted (#197).

    ``result_count`` is how many markers have a value, ``out_of_range`` how many of those newest values
    are out of their range; ``result_set_id``, ``code`` and ``collected_on`` name the newest set in use.
    """

    result_set_id: UUID
    code: str
    collected_on: date
    result_count: int
    out_of_range: int


def lab_results_extra(result_set: LabResultSet) -> dict[str, Any]:
    """What the seal digest of a result set covers besides the frozen columns: the references and the results."""
    rows = LabResult.objects.filter(result_set_id=result_set.pk).order_by("sysid")
    return {
        "references": {
            "chart": result_set.chart_id,
            "patient": result_set.patient_id,
            "author": result_set.author_id,
            "order": result_set.order_id,
            "supersedes": result_set.supersedes_id,
        },
        "results": [
            {
                "sysid": row.pk,
                "marker_ref": row.marker_ref,
                "marker_code": row.marker_code,
                "marker_name": row.marker_name,
                "unit": row.unit,
                "value": row.value,
                "value_text": row.value_text,
                "range_ref": row.range_ref,
                "range_low": row.range_low,
                "range_high": row.range_high,
                "range_label": row.range_label,
                "range_source": row.range_source,
                "flag": row.flag,
                "position": row.position,
            }
            for row in rows
        ],
    }


@dataclass(frozen=True, slots=True)
class AccessLogEntry:
    sysid: UUID
    actor_id: UUID
    action: str
    target_table: str
    target_id: UUID | None
    at: datetime
    origin: str = "web"
    client_id: str = ""
    # The app whose content was read through ``record_read`` (#183), by code and name, and the
    # label of its table; empty for the reads of this app.
    target_app: str = ""
    via: str = ""
    target_app_name: str = ""
    target_table_label: str = ""


def _external_labels(row: AccessLog) -> tuple[str, str]:
    """The name of the app and the label of the table of another app's read (codes when gone)."""
    from django.apps import apps

    if not row.target_app:
        return "", ""
    try:
        app = str(apps.get_app_config(row.target_app).verbose_name)
    except LookupError:
        app = row.target_app
    try:
        table = str(apps.get_model(row.target_table)._meta.verbose_name)
    except (LookupError, ValueError):
        table = row.target_table
    return app, table


def access_log_entry(row: AccessLog) -> AccessLogEntry:
    return AccessLogEntry(
        row.pk,
        row.actor_id,
        row.action,
        row.target_table,
        row.target_id,
        as_utc(row.at),
        row.origin,
        row.client_id,
        row.target_app,
        row.via,
        *_external_labels(row),
    )


# The actions another app records on its own clinical content (#183); ``via`` says where in it the read came from.
EXTERNAL_READ_ACTIONS = ("read", "print", "export")
_TABLE_KEY = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
_VIA = re.compile(r"^[a-z][a-z0-9_]*(?:[:.][a-z][a-z0-9_]*)*$")


def _external_table(app: str, table_key: object) -> str:
    """A table of ``app`` with a TableSpec that authorizes its rows; ``InvalidInput`` otherwise."""
    from django.apps import apps

    from skeleton.access.derivation import is_authorizable

    refused = InvalidInput({"target_table": [gettext("Informe uma tabela registrada da própria app.")]})
    if not isinstance(table_key, str) or len(table_key) > 60 or not _TABLE_KEY.fullmatch(table_key):
        raise refused
    if table_key.split(".", 1)[0] != app:
        raise refused
    try:
        model = apps.get_model(table_key)
    except LookupError:
        raise refused from None
    if model._meta.label_lower != table_key or not is_authorizable(model):
        raise refused
    return table_key


def _via(value: object) -> str:
    """An internal place of the calling app (``slot:med_patients.header_highlights``), never free text."""
    if value == "":
        return ""
    if not isinstance(value, str) or len(value) > 80 or not _VIA.fullmatch(value):
        raise InvalidInput({"via": [gettext("Use um código interno de até 80 caracteres, sem dado pessoal.")]})
    return value


@dataclass(frozen=True, slots=True)
class PanelInfo:
    """A panel another app adds to a signed encounter or an issued document, ready to show.

    ``template`` is rendered with ``context`` (the pairs the app's ``context`` callable returned, as text);
    ``url_name`` is a link to a page of the app instead, for a panel of the deprecated registries.
    Only one of them is set.
    """

    code: str
    label: str
    template: str
    url_name: str
    order: int
    context: tuple[tuple[str, str], ...]


def _panels(actor: Any, slot_name: str, **target: UUID) -> tuple[PanelInfo, ...]:
    """The panels of the slot the record shows: the core's filter and a ``context`` with something to show."""
    result = []
    for contribution, values in slots.panel_rows(slot_name, actor=actor, **target):
        legacy = contribution.context
        url_name = legacy.url_name if isinstance(legacy, slots.LegacyPanel) else ""
        result.append(
            PanelInfo(
                slots.page_code(contribution),
                str(contribution.label),
                "" if url_name else contribution.template,
                url_name,
                contribution.order,
                tuple(sorted((str(key), str(value)) for key, value in values.items())),
            )
        )
    return tuple(result)


# ---------------------------------------------------------- deprecated registries of the pages (#178)

DEPRECATED_SINCE = "0.4.0"
REMOVED_IN = "0.5.0"


def _deprecated(function: str, slot: str) -> None:
    warnings.warn(
        f"{function} is deprecated since {DEPRECATED_SINCE} and goes away in {REMOVED_IN}: contribute to the "
        f"slot {slot} with skeleton.system.slots.contribute(SlotContribution(slot={slot!r}, ...)).",
        DeprecationWarning,
        stacklevel=3,
    )


def register_encounter_panel(panel: EncounterPanel) -> EncounterPanel:
    """Deprecated since 0.4.0, removed in 0.5.0: contribute to ``med_records.encounter_panels`` (#178).

    Still adds the panel to the signed encounter, as the contribution ``<code>_encounter`` with the
    panel's label, order, ``visible``, ``context`` (run without the request) and template, or a
    template that draws its link; the page code stays the panel's code. Emits ``DeprecationWarning``.
    """
    _deprecated("register_encounter_panel", slots.ENCOUNTER_PANELS)
    if not isinstance(panel, EncounterPanel):
        raise TypeError("register_encounter_panel takes an EncounterPanel.")
    slots.contribute_legacy("register_encounter_panel", slots.ENCOUNTER_PANELS, panel, caller=_caller_label())
    return panel


def register_document_panel(panel: DocumentPanel) -> DocumentPanel:
    """Deprecated since 0.4.0, removed in 0.5.0: contribute to ``med_records.document_panels`` (#178).

    As ``register_encounter_panel``, for the issued document: the contribution ``<code>_document``.
    Emits ``DeprecationWarning``.
    """
    _deprecated("register_document_panel", slots.DOCUMENT_PANELS)
    if not isinstance(panel, DocumentPanel):
        raise TypeError("register_document_panel takes a DocumentPanel.")
    slots.contribute_legacy("register_document_panel", slots.DOCUMENT_PANELS, panel, caller=_caller_label())
    return panel


# ------------------------------------------------------------------------------------ helpers


def _clinical_ids(actor: Any, action: str = "read") -> set[UUID]:
    """The archives the actor reads (or writes) clinically (#218); none without the table permission."""
    from django.core.exceptions import PermissionDenied

    try:
        return set(common.clinical_archive_ids(actor, action))
    except PermissionDenied:
        return set()


def _writable_ids(actor: Any, model: type) -> set[UUID]:
    """The archives whose clinical content the actor writes (``model`` is always ``Archive``)."""
    return _clinical_ids(actor, "update")


def writes_clinically(actor: Any) -> bool:
    """Whether some archive of ``archives`` is ``writable``, without reading their names (#464)."""
    return bool(_clinical_ids(actor) & _clinical_ids(actor, "update"))


def _trail_archive_ids(actor: Any) -> set[UUID]:
    """The archives whose read trail the actor reads (#202, ADR-007): its owner's and the ones it manages.

    The owner of an archive (a personal one) and who manages its access (an administrator) read the
    trail; it narrows the clinical reading of the archive, never widens it (#218): an owner who lost
    the reading of its archive, or an administrator who reads no clinical content of it, reads no
    trail either. Read once per request (#364).
    """
    key = getattr(actor, "pk", None)
    return set(request_memo("med_records.trail_archive_ids", key, lambda: frozenset(_load_trail_archive_ids(actor))))


def _load_trail_archive_ids(actor: Any) -> set[UUID]:
    from django.core.exceptions import PermissionDenied

    clinical = _clinical_ids(actor)
    if not clinical:
        return set()
    owned = set(Archive.objects.filter(pk__in=clinical, owner_id=actor.pk).values_list("pk", flat=True))
    try:
        managed = set(common.authorized(Archive, user=actor, action="manage_access").values_list("pk", flat=True))
    except PermissionDenied:
        managed = set()
    return (owned | managed) & clinical


def _reading(actor: Any) -> RecordsReading:
    from django.core.exceptions import PermissionDenied

    from applications.med_scheduling.service_api import SchedulingService
    from skeleton.service_api.access import AccessService

    access = AccessService()
    reads = bool(_clinical_ids(actor))
    manages = "access.manage" in access.capabilities(actor=actor)
    configured = reads or Archive.objects.exists()  # Who reads an archive has one (#464).
    professional = False
    if not reads:
        mine = {group.sysid for group in access.my_groups(actor=actor)}
        for profile_id in CLINICAL_PROFILES:
            group = access.profile_group(actor=actor, profile_id=profile_id)
            professional = professional or (group is not None and group.sysid in mine)
        if not professional:
            try:
                professional = SchedulingService().my_professional(actor=actor) is not None
            except (PermissionDenied, NotFound, Forbidden):
                professional = False
    return RecordsReading(reads=reads, may_read=reads or professional, manages=manages, configured=configured)


def _archive(actor: Any, archive_id: object, *, write: bool = False) -> Archive:

    pk = as_uuid(archive_id, field="archive_id")
    if write:
        found = common.authorized(Archive, user=actor, action="update").filter(pk=pk).first()
        if found is not None:
            return found
    # Read once per request (#464): the markers, the panels and the ranges of a page ask for the same archive.
    found = common.readable_row(actor, Archive, pk, field="archive_id")
    if write:
        raise Forbidden()
    return found


def _default_writable_archive(actor: Any) -> Archive:

    rows = list(common.authorized(Archive, user=actor, action="update").order_by("-is_default", "name")[:2])
    if not rows:
        raise Forbidden()
    if rows[0].is_default or len(rows) == 1:
        return rows[0]
    raise InvalidInput({"archive_id": [gettext("Escolha o arquivo clínico.")]})


def _chart(actor: Any, chart_id: object, *, write: bool = False) -> PatientChart:
    if write:
        return common.row(actor, PatientChart, chart_id, field="chart_id", write=True)
    # Read once per request (#364): a patient page asks for the same chart a dozen times.
    return common.readable_row(actor, PatientChart, chart_id, field="chart_id")


def _readable_patient(actor: Any, patient_id: object) -> Any:
    from applications.med_patients.service_api import PatientService

    return PatientService().summary(actor=actor, patient_id=as_uuid(patient_id, field="patient_id"))


def _name(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 120:
        raise InvalidInput({"name": [gettext("Informe um nome de até 120 caracteres.")]})
    return value.strip()


def _user_ids(value: object, field: str) -> tuple[UUID, ...]:
    if not isinstance(value, tuple) or len(value) > 50:
        raise InvalidInput({field: [gettext("Informe até 50 pessoas.")]})
    return tuple(dict.fromkeys(as_uuid(item, field=field) for item in value))


def _grant(actor: Any, archive: Archive, *, groups: tuple[UUID, ...] = (), users: tuple[UUID, ...] = ()) -> None:
    from skeleton.service_api.access import AccessService

    access = AccessService()
    for action in ("read", "update"):
        for group in groups:
            access.grant_record_access(
                actor=actor, table_key=ARCHIVE_TABLE, record_id=archive.pk, action=action, group_id=group
            )
        for user in users:
            access.grant_record_access(
                actor=actor, table_key=ARCHIVE_TABLE, record_id=archive.pk, action=action, membership_user_id=user
            )


def _new_archive(actor: Any, *, sysid: UUID, name: str, kind: str, owner_id: Any, is_default: bool) -> Archive:
    from skeleton.tenancy.context import current_context

    archive = Archive(
        sysid=sysid,
        organization_id=current_context().organization_id,
        owner_id=owner_id,
        visibility=Archive.Visibility.PRIVATE,
        name=name,
        kind=kind,
        is_default=is_default,
    )
    archive.save()
    return archive


def _encounter(actor: Any, encounter_id: object, *, write: bool = False, lock: bool = False) -> Encounter:
    if not write:  # The editor asks for the same encounter for its sections, attachments and items (#464).
        return common.readable_row(actor, Encounter, encounter_id, field="encounter_id")
    return common.row(actor, Encounter, encounter_id, field="encounter_id", write=write, lock=lock)


# The most drafts a page asks for; with fewer, the ones read are all there are.
MAX_OWN_DRAFTS = 100


def _own_drafts(actor: Any, chart: PatientChart | None = None) -> tuple[DraftInfo, ...]:
    """The actor's own drafts, latest change first, up to ``MAX_OWN_DRAFTS``; with ``chart``, that chart's."""
    of_chart = {} if chart is None else {"chart": chart}
    drafts = []
    # The names of the draft only, never its text: the menu of every page counts them (#464).
    for model, kind, title in ((Encounter, "encounter", ()), (ClinicalDocument, "document", ("title",))):
        rows = (
            common.authorized(model, user=actor, action="read")
            .filter(author_id=actor.pk, sealed_at__isnull=True, **of_chart)
            .order_by("-updated_at", "-sysid")
            .values_list("pk", "chart_id", "patient_id", "code", "kind", "updated_at", *title)
        )
        for pk, chart_id, patient_id, code, subtype, updated_at, *named in rows[:MAX_OWN_DRAFTS]:
            name = named[0] if named else ""
            drafts.append(DraftInfo(pk, kind, chart_id, patient_id, code, subtype, name, as_utc(updated_at)))
    drafts.sort(key=lambda item: (item.updated_at, str(item.sysid)), reverse=True)
    return tuple(drafts[:MAX_OWN_DRAFTS])


def _own_draft(actor: Any, encounter_id: object, expected_revision: object) -> Encounter:
    """A draft the actor wrote, locked, at the expected revision."""
    encounter = _encounter(actor, encounter_id, write=True, lock=True)
    if encounter.sealed_at is not None:
        raise Conflict("signed", gettext("O atendimento já foi assinado e não muda."))
    if encounter.author_id != actor.pk:
        raise Forbidden(gettext("Só o autor altera o rascunho."))
    common.check_revision(encounter, expected_revision)
    return encounter


def _touch(encounter: Encounter) -> None:
    """Bump the encounter's revision (the CAS of its sections) and the chart's last entry."""
    encounter.save(update_fields={"updated_at"})
    chart = PatientChart.objects.get(pk=encounter.chart_id)
    chart.last_entry_at = timezone.now()
    chart.save(update_fields={"last_entry_at"})


def _sections(actor: Any, encounter: Encounter) -> tuple[SectionInfo, ...]:

    rows = common.authorized(EncounterSection, user=actor, action="read").filter(encounter=encounter)
    return tuple(section_info(row) for row in rows.order_by("position", "section_type", "sysid"))


def _encounter_info(actor: Any, encounter: Encounter) -> EncounterInfo:

    addenda: list[Encounter] = []
    if encounter.sealed_at is not None:  # Only a signed encounter is amended: a draft has none to read (#464).
        found = common.authorized(Encounter, user=actor, action="read").filter(
            amends=encounter, sealed_at__isnull=False
        )
        addenda = list(found.order_by("sealed_at", "sysid"))
    writable = (
        encounter.sealed_at is None
        and encounter.author_id == actor.pk
        and encounter.chart.archive_id in _writable_ids(actor, Archive)
    )
    return EncounterInfo(
        encounter_header(encounter),
        _sections(actor, encounter),
        tuple(encounter_header(row) for row in addenda),
        writable,
        consumption=_consumption(actor, encounter),
    )


def _consumption(actor: Any, encounter: Encounter) -> tuple[ConsumptionInfo, ...]:

    rows = common.authorized(EncounterConsumption, user=actor, action="read").filter(encounter=encounter)
    return tuple(consumption_info(row) for row in rows.order_by("created_at", "sysid"))


def _offers(actor: Any) -> dict[str, dict[str, ConsumableItem]]:
    """The items each active provider offers the actor, by provider code and reference."""
    from .extension import active_consumable_providers, call_safely

    offers: dict[str, dict[str, ConsumableItem]] = {}
    for entry in active_consumable_providers(actor):
        ok, items = call_safely(entry.code, entry.provider, actor=actor)
        if not ok:
            continue
        offers[entry.code] = {item.ref: item for item in tuple(items or ())[:200] if isinstance(item, ConsumableItem)}
    return offers


def _clean_quantity(value: object) -> Decimal:
    from decimal import InvalidOperation

    if isinstance(value, bool) or not isinstance(value, (int, str, Decimal)):
        raise InvalidInput({"quantity": [gettext("Informe a quantidade com até três casas decimais.")]})
    try:
        quantity = Decimal(str(value).strip().replace(",", "."))
    except InvalidOperation:
        raise InvalidInput({"quantity": [gettext("Informe a quantidade com até três casas decimais.")]}) from None
    if not quantity.is_finite() or quantity <= 0 or quantity > 99999 or quantity.as_tuple().exponent < -3:
        raise InvalidInput({"quantity": [gettext("Informe a quantidade com até três casas decimais.")]})
    return quantity


def _occurred(value: object) -> datetime:
    if value is None:
        return timezone.now()
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise InvalidInput({"occurred_at": [gettext("Informe data e hora com fuso.")]})
    if value > timezone.now() + timedelta(minutes=5):
        raise InvalidInput({"occurred_at": [gettext("O atendimento não pode ser no futuro.")]})
    return value


def _new_encounter(
    actor: Any, chart: PatientChart, *, kind: str, occurred_at: datetime, sysid: UUID, **values: Any
) -> Encounter:
    from skeleton.service_api.sequences import SequenceService

    from .registration import ENCOUNTER_SEQUENCE

    common.require_parent(Encounter, chart, user=actor, action="create")
    number = SequenceService().next_number(actor=actor, key=ENCOUNTER_SEQUENCE)
    encounter = Encounter(
        sysid=sysid,
        organization_id=chart.organization_id,
        chart=chart,
        patient_id=chart.patient_id,
        code=number.formatted,
        kind=kind,
        occurred_at=occurred_at,
        author_id=actor.pk,
        **values,
    )
    encounter.save()
    _touch(encounter)
    return encounter


def _kind_of_appointment(actor: Any, appointment: Any) -> str:
    """The kind of the encounter of an appointment, from its kind read by the agenda (#199)."""
    from applications.med_scheduling.service_api import SchedulingService

    from .services import encounter_kind_for

    try:
        kinds = SchedulingService().appointment_types(actor=actor, active_only=False)
    except (Forbidden, NotFound):
        return Encounter.Kind.CONSULTATION
    found = next((item for item in kinds if item.sysid == appointment.appointment_type_id), None)
    return encounter_kind_for(found.code, found.name) if found is not None else Encounter.Kind.CONSULTATION


def _author_of_draft(actor: Any) -> dict[str, str]:
    """The name and council of the actor's professional record, shown on a draft (#199); the signature photographs them again."""
    from applications.med_scheduling.service_api import SchedulingService

    try:
        professional = SchedulingService().my_professional(actor=actor)
    except (Forbidden, NotFound):
        return {}
    if professional is None:
        return {}
    return {"author_name": professional.display_name, "author_council": professional.council_label}


def _visible_templates(actor: Any) -> Any:
    """Templates of the archives the actor reads: shared ones, and the actor's own personal ones."""
    from django.db.models import Q

    return common.authorized(EntryTemplate, user=actor, action="read").filter(
        Q(author__isnull=True) | Q(author_id=actor.pk)
    )


def _template(actor: Any, template_id: object, *, write: bool = False) -> EntryTemplate:
    row = common.row(actor, EntryTemplate, template_id, field="template_id", write=write, lock=write)
    if row.author_id is not None and row.author_id != actor.pk:
        raise NotFound()
    return row


def _clean_template_sections(actor: Any, sections: object) -> list[dict[str, Any]]:
    from .extension import SECTION_TYPES, active_section_types
    from .sections import validate_section

    if not isinstance(sections, tuple) or len(sections) > 30:
        raise InvalidInput({"sections": [gettext("Informe até 30 seções.")]})
    active = active_section_types(actor)
    result = []
    for item in sections:
        if not isinstance(item, TemplateSectionInput):
            raise InvalidInput({"sections": [gettext("Use TemplateSectionInput.")]})
        kind = SECTION_TYPES.get(item.section_type) if isinstance(item.section_type, str) else None
        if kind is None or kind not in active:
            raise InvalidInput({"sections": [gettext("Tipo de seção desconhecido.")]})
        data, text = validate_section(kind, common.changes_dict(tuple(item.data)) if item.data else {}, item.text)
        result.append({"section_type": kind.code, "text": text, "data": data})
    return result


def _apply_template(actor: Any, encounter: Encounter, template: EntryTemplate) -> None:

    from .extension import SECTION_TYPES

    if template.kind != EntryTemplate.Kind.ENCOUNTER or not template.is_active:
        raise InvalidInput({"template_id": [gettext("Escolha um modelo de atendimento ativo.")]})
    positions: dict[str, int] = {}
    for item in template.sections:
        kind = SECTION_TYPES.get(item.get("section_type", ""))
        if kind is None:
            continue
        position = positions.get(kind.code, 0)
        positions[kind.code] = position + 1
        common.require_parent(EncounterSection, encounter, user=actor, action="create")
        EncounterSection(
            organization_id=encounter.organization_id,
            encounter=encounter,
            section_type=kind.code,
            type_version=kind.version,
            position=position,
            data=item.get("data") or {},
            text=item.get("text") or "",
        ).save()


def _document(actor: Any, document_id: object, *, write: bool = False, lock: bool = False) -> ClinicalDocument:
    return common.row(actor, ClinicalDocument, document_id, field="document_id", write=write, lock=lock)


def _own_document_draft(actor: Any, document_id: object, expected_revision: object) -> ClinicalDocument:
    document = _document(actor, document_id, write=True, lock=True)
    if document.sealed_at is not None:
        raise Conflict("issued", gettext("O documento já foi emitido e não muda."))
    if document.author_id != actor.pk:
        raise Forbidden(gettext("Só o autor altera o rascunho."))
    _require_document_app(actor, document)
    common.check_revision(document, expected_revision)
    return document


def _require_document_app(actor: Any, document: ClinicalDocument) -> None:
    """Refuse to write a document whose kind has its own editor while its app is off (#477)."""
    from .extension import document_editor

    if document_editor(actor, document.kind) == "":
        raise Conflict("app_inactive", gettext("O aplicativo que escreve este documento está desativado."))


def _cited_allergies(actor: Any, document: ClinicalDocument) -> list[Allergy]:
    """The active allergies of the chart whose substance the title or the text of the document cites (#198)."""
    from .documents import cited_allergies

    active = [row for row in _allergy_rows(actor, document.chart) if row.status == Allergy.Status.ACTIVE]
    return cited_allergies(f"{document.title}\n{document.body}", active)


def _issue_document(actor: Any, document: ClinicalDocument, *, allergy_ids: tuple[str, ...] = ()) -> ClinicalDocument:
    """Issue a draft the caller holds: photograph the author, seal it and publish ``document_issued``."""
    from applications.med_scheduling.service_api import SchedulingService
    from skeleton.records.sealing import seal_record
    from skeleton.service_api.events import EventService

    if not document.body.strip():
        raise Conflict("empty", gettext("O documento não tem texto."))
    professional = SchedulingService().my_professional(actor=actor)
    if professional is None or not professional.council_label:
        raise Conflict("professional_required", gettext("Só um profissional com conselho cadastrado emite."))
    from .extension import document_notes

    document.issued_at = timezone.now()
    document.author_name = professional.display_name
    document.author_council = professional.council_label
    document.allergy_confirmations = sorted(allergy_ids)
    # The lines the active apps add (#445), inside the seal: "emitido por telemedicina", for one.
    notes = document_notes(
        actor,
        patient_id=document.patient_id,
        kind=document.kind,
        encounter_id=document.encounter_id,
        issued_at=document.issued_at,
    )
    if notes:
        document.body = document.body.rstrip() + "\n\n" + "\n".join(notes)
    document.save(update_fields={"issued_at", "author_name", "author_council", "allergy_confirmations", "body"})
    current = ClinicalDocument.objects.get(pk=document.pk)
    sealed = seal_record(current, user=actor, expected_revision=current.revision, extra=document_extra(current))
    EventService().publish(
        actor=actor,
        event_type="med_records.document_issued",
        record_id=sealed.pk,
        data=(
            ("code", sealed.code),
            ("chart", str(sealed.chart_id)),
            ("patient", str(sealed.patient_id)),
            ("kind", sealed.kind),
            ("seal_digest", sealed.seal_digest),
        ),
    )
    return sealed


def _replaced_by(actor: Any, document: ClinicalDocument) -> str:

    newer = (
        common.authorized(ClinicalDocument, user=actor, action="read")
        .filter(replaces=document, sealed_at__isnull=False)
        .order_by("sealed_at")
        .values_list("code", flat=True)
        .first()
    )
    return newer or ""


def _may_replace(actor: Any, document: ClinicalDocument, writable_archives: set[UUID]) -> bool:
    """Who replaces an issued document (#218): who writes its archive and is its author or manages the archive.

    A rule beyond the container, so it only restricts: a colleague who writes the same archive does
    not replace the prescription of another professional; the clinic gives the management of the
    archive's access to whom corrects documents of an author who left.
    """
    from django.core.exceptions import PermissionDenied

    if document.chart.archive_id not in writable_archives:
        return False
    if document.author_id == actor.pk:
        return True
    try:
        return (
            common.authorized(Archive, user=actor, action="manage_access").filter(pk=document.chart.archive_id).exists()
        )
    except PermissionDenied:
        return False


def _document_info(actor: Any, document: ClinicalDocument) -> DocumentInfo:
    from .extension import DOCUMENT_KINDS, document_editor

    kind = DOCUMENT_KINDS.get(document.kind)
    writable_archives = _writable_ids(actor, Archive)
    written = document_editor(actor, document.kind) != ""  # #477: with the app of the kind off, only read.
    writable = (
        written
        and document.sealed_at is None
        and document.author_id == actor.pk
        and document.chart.archive_id in writable_archives
    )
    replaced_by = _replaced_by(actor, document)
    can_replace = (
        written
        and document.sealed_at is not None
        and not replaced_by
        and _may_replace(actor, document, writable_archives)
    )
    return DocumentInfo(
        document_header(document, replaced_by_code=replaced_by),
        document.body,
        str(kind.notice) if kind is not None else "",
        writable,
        can_replace,
    )


def _placeholder_values(actor: Any, chart: PatientChart) -> dict[str, str]:
    from applications.med_patients.service_api import PatientService, clinic_today
    from applications.med_scheduling.service_api import SchedulingService

    patient = PatientService().summary(actor=actor, patient_id=chart.patient_id)
    professional_name = ""
    professional = SchedulingService().my_professional(actor=actor)
    if professional is not None:
        professional_name = professional.display_name
    # The date of the clinic's clock (#217), whatever the page's: the text is written once and kept.
    today = clinic_today(actor=actor)
    return {
        "patient_name": patient.display_name,
        "date": today.strftime("%d/%m/%Y"),
        "professional_name": professional_name,
    }


def _attachment_target(actor: Any, chart_id: object, encounter_id: object) -> tuple[str, Any]:
    if (chart_id is None) == (encounter_id is None):
        raise InvalidInput({"chart_id": [gettext("Informe o prontuário ou o atendimento.")]})
    if chart_id is not None:
        return "med_records.patientchart", _chart(actor, chart_id)
    return "med_records.encounter", _encounter(actor, encounter_id)


# ------------------------------------------------------------------------------------ service


# -------------------------------------------------------------------------- lab catalog (#186)

_LAB_REF = re.compile(r"^([ga]):([0-9a-fA-F-]{32,36})$")
LAB_SEXES = ("female", "male", "intersex", "unknown")
LAB_PREGNANCIES = ("none", "t1", "t2", "t3")
LAB_MARKER_FIELDS = ("name", "unit", "category", "decimals", "loinc", "is_active")
LAB_RANGE_FIELDS = (
    "lab_name",
    "sex",
    "age_min_months",
    "age_max_months",
    "pregnancy",
    "low",
    "high",
    "label",
    "is_active",
)
LAB_PANEL_FIELDS = ("name", "marker_refs", "is_active")
LAB_LIMIT = 500
# The English problems of ``labs.check_range_values`` as the field and the message of the service.
_RANGE_PROBLEMS = {
    "a pregnancy range cannot be for the male sex.": ("pregnancy", "male_pregnancy"),
    "age_min_months must be below age_max_months.": ("age_max_months", "ages"),
    "a range needs low, high or both.": ("low", "no_limit"),
    "low is above high.": ("high", "low_above_high"),
}


def _range_problem_text(code: str) -> str:
    texts = {
        "male_pregnancy": gettext("Faixa de gestação não é do sexo masculino."),
        "ages": gettext("A idade final deve ser maior que a inicial."),
        "no_limit": gettext("Informe o limite inferior, o superior ou os dois."),
        "low_above_high": gettext("O limite superior não pode ser menor que o inferior."),
    }
    return texts.get(code, gettext("Escolha uma das opções."))


def _lab_ref(value: object, field: str) -> tuple[str, UUID]:
    """``("g" | "a", sysid)`` of an opaque reference, or InvalidInput."""
    match = _LAB_REF.fullmatch(value) if isinstance(value, str) else None
    if match is None:
        raise InvalidInput({field: [gettext("Referência inválida.")]})
    return match.group(1), as_uuid(match.group(2), field=field)


def _catalog_version() -> str | None:
    """The current catalog version: the one loaded last (``None`` before the first load); read once per request."""

    def load() -> str | None:
        return LabMarker.objects.order_by("-created_at", "-sysid").values_list("catalog_version", flat=True).first()

    return request_memo("med_records.catalog_version", (), load)


def _current_markers(codes: Any = None) -> dict[str, LabMarker]:
    """The markers of the current catalog version, by code (only ``codes`` when given)."""
    version = _catalog_version()
    if version is None:
        return {}
    rows = LabMarker.objects.filter(catalog_version=version)
    if codes is not None:
        rows = rows.filter(code__in=list(codes))
    return {row.code: row for row in rows}


def _current_global(row: LabMarker) -> LabMarker:
    """The same marker in the current catalog version, or the row itself when that version dropped it."""
    return _current_markers((row.code,)).get(row.code, row)


def _readable_own_markers(actor: Any, archive: Archive) -> Any:

    return common.authorized(ArchiveLabMarker, user=actor, action="read").filter(archive=archive)


def _lab_marker(actor: Any, archive: Archive, marker_ref: object, *, field: str = "marker_ref") -> Any:
    """The marker of a reference: a catalog marker (in its current version) or an own marker of the archive."""
    kind, pk = _lab_ref(marker_ref, field)
    if kind == "g":
        row = LabMarker.objects.filter(pk=pk).first()
        if row is None:
            raise NotFound()
        return _current_global(row)
    own = _readable_own_markers(actor, archive).filter(pk=pk).first()
    if own is None:
        raise NotFound()
    return own


def _lab_markers(actor: Any, archive: Archive, refs: Any) -> dict[str, Any]:
    """What ``_lab_marker`` gives for each of ``refs``, in the same few reads for any number of them (#464).

    A reference that is malformed, unknown or not readable is left out.
    """
    wanted: dict[str, tuple[str, UUID]] = {}
    for ref in refs:
        try:
            wanted[ref] = _lab_ref(ref, "marker_refs")
        except InvalidInput:
            continue
    ids = {kind: {pk for of_kind, pk in wanted.values() if of_kind == kind} for kind in ("g", "a")}
    found: dict[tuple[str, UUID], Any] = {}
    if ids["g"]:
        rows = list(LabMarker.objects.filter(pk__in=ids["g"]))
        currents = _current_markers({row.code for row in rows})
        found.update({("g", row.pk): currents.get(row.code, row) for row in rows})
    if ids["a"]:
        found.update({("a", row.pk): row for row in _readable_own_markers(actor, archive).filter(pk__in=ids["a"])})
    return {ref: found[key] for ref, key in wanted.items() if key in found}


def _marker_ref(row: Any) -> str:
    return f"{'g' if isinstance(row, LabMarker) else 'a'}:{row.pk}"


def _visible_lab_panels(actor: Any, archive: Archive) -> Any:
    """The own panels of the archive the actor sees: the shared ones and the actor's personal ones."""
    from django.db.models import Q

    return common.authorized(ArchiveLabPanel, user=actor, action="read").filter(
        Q(author__isnull=True) | Q(author_id=actor.pk), archive=archive
    )


def _own_ranges(actor: Any, archive: Archive, marker: Any = None) -> Any:
    """The own ranges of the archive; with a catalog marker, those of its code in any catalog version."""

    rows = common.authorized(ArchiveLabRange, user=actor, action="read").filter(archive=archive)
    if isinstance(marker, LabMarker):
        rows = rows.filter(marker__code=marker.code)
    elif marker is not None:
        rows = rows.filter(archive_marker=marker)
    return rows.select_related("marker")


def _own_range_infos(rows: list[ArchiveLabRange]) -> list[LabRangeInfo]:
    """Own ranges, each with its marker reference: a catalog marker in its current version, or the own marker."""
    currents = _current_markers({row.marker.code for row in rows if row.marker_id is not None})
    result = []
    for row in rows:
        if row.marker_id is None:
            ref = f"a:{row.archive_marker_id}"
        else:
            ref = _marker_ref(currents.get(row.marker.code, row.marker))
        result.append(_archive_range_info(row, ref))
    return result


def _range_candidate(row: Any) -> Any:
    from .labs import RangeCandidate, decimal_text

    return RangeCandidate(
        key=row,
        sex=row.sex,
        age_min_months=row.age_min_months,
        age_max_months=row.age_max_months,
        pregnancy=row.pregnancy,
        tiebreak=(row.label, decimal_text(row.low), decimal_text(row.high), str(row.pk)),
    )


def _lab_text(errors: dict, values: dict, name: str, limit: int, *, required: bool) -> None:
    if name not in values:
        return
    value = values[name]
    if not isinstance(value, str) or len(value.strip()) > limit:
        errors[name] = [gettext("Use um texto de até %(limit)s caracteres.") % {"limit": limit}]
        return
    values[name] = value.strip()
    if required and not values[name]:
        errors[name] = [gettext("Campo obrigatório.")]


def _lab_code(errors: dict, values: dict) -> None:
    from .labs import MARKER_CODE

    if "code" in values and (not isinstance(values["code"], str) or not MARKER_CODE.fullmatch(values["code"])):
        errors["code"] = [gettext("Use letras minúsculas sem acento, números e _, até 40, começando por letra.")]


def _active(errors: dict, values: dict) -> None:
    if "is_active" in values and not isinstance(values["is_active"], bool):
        errors["is_active"] = [gettext("Use verdadeiro ou falso.")]


def _clean_lab_marker(values: dict[str, Any]) -> dict[str, Any]:
    from .labs import LOINC, MAX_DECIMALS

    values = dict(values)
    errors: dict[str, list[str]] = {}
    _lab_code(errors, values)
    _lab_text(errors, values, "name", 120, required=True)
    _lab_text(errors, values, "unit", 20, required=True)
    _lab_text(errors, values, "loinc", 10, required=False)
    if "loinc" not in errors and values.get("loinc") and not LOINC.fullmatch(values["loinc"]):
        errors["loinc"] = [gettext("Código LOINC inválido; deixe vazio se não tiver certeza.")]
    elif "loinc" not in errors and values.get("loinc") and not LoincTerm.objects.filter(code=values["loinc"]).exists():
        # A code is only shown with its official name (#377): one the loaded table does not have is refused.
        errors["loinc"] = [
            gettext("Código LOINC que não está na tabela LOINC carregada; deixe vazio se não tiver certeza.")
        ]
    if "category" in values and values["category"] not in LabCategory.values:
        errors["category"] = [gettext("Escolha uma das opções.")]
    if "decimals" in values and (type(values["decimals"]) is not int or not 0 <= values["decimals"] <= MAX_DECIMALS):
        errors["decimals"] = [gettext("Use de 0 a 4 casas decimais.")]
    _active(errors, values)
    if errors:
        raise InvalidInput(errors)
    return values


def _search_text(code: str, name: str, loinc: str) -> str:
    from .services import fold

    return fold(f"{code.replace('_', ' ')} {name} {loinc}")[:320]


def _clean_lab_range(values: dict[str, Any], current: dict[str, Any] | None = None) -> dict[str, Any]:
    """The range values, checked one by one and then together (with the stored ones on an update)."""
    from .labs import MAX_AGE_MONTHS, check_range_values, parse_decimal

    values = dict(values)
    errors: dict[str, list[str]] = {}
    _lab_text(errors, values, "lab_name", 120, required=True)
    _lab_text(errors, values, "label", 120, required=False)
    if "sex" in values and values["sex"] not in LabSex.values:
        errors["sex"] = [gettext("Escolha uma das opções.")]
    if "pregnancy" in values and values["pregnancy"] not in LabPregnancy.values:
        errors["pregnancy"] = [gettext("Escolha uma das opções.")]
    for name in ("age_min_months", "age_max_months"):
        value = values.get(name)
        if name in values and value is not None and (type(value) is not int or not 0 <= value <= MAX_AGE_MONTHS):
            errors[name] = [gettext("Use meses inteiros de 0 a %(limit)s.") % {"limit": MAX_AGE_MONTHS}]
    for name in ("low", "high"):
        if name in values:
            try:
                values[name] = parse_decimal(values[name])
            except ValueError:
                errors[name] = [gettext("Use um número com até quatro casas decimais.")]
    _active(errors, values)
    if errors:
        raise InvalidInput(errors)
    merged = {**(current or {}), **values}
    problem = check_range_values(
        sex=merged.get("sex", "any"),
        age_min_months=merged.get("age_min_months"),
        age_max_months=merged.get("age_max_months"),
        pregnancy=merged.get("pregnancy", "any"),
        low=merged.get("low"),
        high=merged.get("high"),
    )
    if problem is not None:
        field, code = _RANGE_PROBLEMS.get(problem, ("sex", ""))
        raise InvalidInput({field: [_range_problem_text(code)]})
    return values


def _refuse_repeated_range(
    archive: Archive, marker: Any, values: dict[str, Any], *, exclude: UUID | None = None
) -> None:
    """An active range of the same laboratory, marker, sex, ages and pregnancy already exists: InvalidInput."""
    rows = ArchiveLabRange.objects.filter(
        archive=archive,
        is_active=True,
        lab_name__iexact=values["lab_name"],
        sex=values["sex"],
        age_min_months=values["age_min_months"],
        age_max_months=values["age_max_months"],
        pregnancy=values["pregnancy"],
    )
    rows = (
        rows.filter(marker__code=marker.code) if isinstance(marker, LabMarker) else rows.filter(archive_marker=marker)
    )
    if exclude is not None:
        rows = rows.exclude(pk=exclude)
    if rows.exists():
        raise InvalidInput(
            {"lab_name": [gettext("Este laboratório já tem uma faixa ativa deste marcador para o mesmo público.")]}
        )


def _clean_panel_markers(actor: Any, archive: Archive, value: object) -> list[str]:
    """The ordered references of a panel: 1 to 60, no repeat, each readable in the archive and active."""
    if not isinstance(value, tuple) or not 1 <= len(value) <= 60:
        raise InvalidInput({"marker_refs": [gettext("Escolha de 1 a 60 marcadores.")]})
    refs: list[str] = []
    for item in value:
        _lab_ref(item, "marker_refs")
    markers = _lab_markers(actor, archive, value)
    for item in value:
        marker = markers.get(item)
        if marker is None:
            raise InvalidInput({"marker_refs": [gettext("Marcador desconhecido.")]})
        if isinstance(marker, ArchiveLabMarker) and not marker.is_active:
            raise InvalidInput({"marker_refs": [gettext("Marcador desativado.")]})
        refs.append(_marker_ref(marker))
    if len(set(refs)) != len(refs):
        raise InvalidInput({"marker_refs": [gettext("Marcador repetido no painel.")]})
    return refs


def _own_panel_infos(actor: Any, archive: Archive, rows: Any) -> list[LabPanelInfo]:
    """Own panels, each with its catalog markers in their current version; the markers are read once for all."""
    rows = list(rows)
    markers = _lab_markers(actor, archive, {ref for row in rows for ref in row.markers}) if rows else {}
    return [_panel_info(row, markers) for row in rows]


def _own_panel_info(actor: Any, archive: Archive, row: ArchiveLabPanel) -> LabPanelInfo:
    return _own_panel_infos(actor, archive, [row])[0]


def _panel_info(row: ArchiveLabPanel, markers: dict[str, Any]) -> LabPanelInfo:
    return LabPanelInfo(
        f"a:{row.pk}",
        row.code,
        row.name,
        # A marker no longer readable is left out of the panel.
        tuple(_marker_ref(markers[ref]) for ref in row.markers if ref in markers),
        "archive",
        "",
        row.archive_id,
        row.author_id is not None,
        row.is_active,
        row.revision,
    )


def _global_panel_infos() -> list[LabPanelInfo]:
    version = _catalog_version()
    if version is None:
        return []
    markers = {row.code: row for row in LabMarker.objects.filter(catalog_version=version)}
    return [
        LabPanelInfo(
            f"g:{row.pk}",
            row.code,
            row.name,
            tuple(_marker_ref(markers[code]) for code in row.markers if code in markers),
            "catalog",
            row.catalog_version,
            None,
            False,
            True,
            row.revision,
        )
        for row in LabPanel.objects.filter(catalog_version=version)
    ]


def _lab_marker_row(actor: Any, marker_id: object) -> ArchiveLabMarker:
    return common.row(actor, ArchiveLabMarker, marker_id, field="marker_id", write=True, lock=True)


def _lab_range_row(actor: Any, range_id: object) -> ArchiveLabRange:
    return common.row(actor, ArchiveLabRange, range_id, field="range_id", write=True, lock=True)


def _lab_panel_row(actor: Any, panel_id: object) -> ArchiveLabPanel:
    """An own panel to change: a personal panel of another person is NotFound, even to who writes the archive."""
    readable = common.row(actor, ArchiveLabPanel, panel_id, field="panel_id", write=False)
    if readable.author_id is not None and readable.author_id != actor.pk:
        raise NotFound()
    return common.row(actor, ArchiveLabPanel, panel_id, field="panel_id", write=True, lock=True)


# --------------------------------------------------------------------------- lab orders (#187)

LAB_ORDER_ITEMS = 100
LAB_RESULT_SETS = 200  # The most sets ``lab_results`` lists.
INDICATION_LENGTH = 2000
EXAM_REQUEST = "med_records.exam_request"


def _lab_order(actor: Any, order_id: object, *, write: bool = False, lock: bool = False) -> LabOrder:
    if not write:  # The editor lists the chart's orders, then opens its draft (#464).
        return common.readable_row(actor, LabOrder, order_id, field="order_id")
    return common.row(actor, LabOrder, order_id, field="order_id", write=write, lock=lock)


def _own_lab_order_draft(actor: Any, order_id: object, expected_revision: object) -> LabOrder:
    """A lab order draft the actor wrote, locked, at the expected revision."""
    order = _lab_order(actor, order_id, write=True, lock=True)
    if order.sealed_at is not None:
        raise Conflict("issued", gettext("O pedido já foi emitido e não muda."))
    if order.status == LabOrder.Status.DISCARDED:
        raise Conflict("discarded", gettext("O rascunho do pedido foi descartado."))
    if order.author_id != actor.pk:
        raise Forbidden(gettext("Só o autor altera o rascunho."))
    common.check_revision(order, expected_revision)
    return order


def _indication(value: object) -> str:
    if not isinstance(value, str) or len(value.strip()) > INDICATION_LENGTH:
        raise InvalidInput(
            {"clinical_indication": [gettext("Use até %(limit)s caracteres.") % {"limit": INDICATION_LENGTH}]}
        )
    return value.strip()


def _order_items(actor: Any, order: LabOrder) -> list[LabOrderItem]:

    rows = common.authorized(LabOrderItem, user=actor, action="read").filter(order=order)
    return list(rows.order_by("position", "sysid"))


def _lab_order_info(actor: Any, order: LabOrder) -> LabOrderInfo:

    items = _order_items(actor, order)
    writable = (
        order.sealed_at is None
        and order.status == LabOrder.Status.DRAFT
        and order.author_id == actor.pk
        and order.chart.archive_id in _writable_ids(actor, Archive)
    )
    document, text = None, ""
    if order.document_id is not None:
        row = common.authorized(ClinicalDocument, user=actor, action="read").filter(pk=order.document_id).first()
        if row is not None:
            document, text = document_header(row, replaced_by_code=_replaced_by(actor, row)), row.body
    return LabOrderInfo(
        lab_order_header(order, item_count=len(items)),
        order.clinical_indication,
        tuple(lab_order_item_info(row) for row in items),
        writable,
        document,
        text,
    )


def _touch_order(order: LabOrder) -> None:
    """Bump the order's revision (the CAS of its items) and the chart's last entry."""
    order.save(update_fields={"updated_at"})
    _mark_entry(PatientChart.objects.get(pk=order.chart_id))


def _lab_exam_info(row: LabExam) -> LabExamInfo:
    return LabExamInfo(f"t:{row.code}", row.code, row.term, row.version)


def tuss_item_name(code: str, term: str) -> str:
    """The name a TUSS exam takes in an order: the term and the code the health plan reads (#353)."""
    suffix = f" (TUSS {code})"
    return term[: 120 - len(suffix)].rstrip() + suffix


def _usable_exam(code: object) -> LabExam:
    """A TUSS laboratory exam an order may use, by its 8-digit code."""
    if not isinstance(code, str) or not code.isdigit() or len(code) != 8:
        raise InvalidInput({"exam_codes": [gettext("Exame da TUSS desconhecido.")]})
    row = LabExam.objects.filter(code=code).first()
    if row is None:
        raise InvalidInput({"exam_codes": [gettext("Exame da TUSS desconhecido.")]})
    return row


def _usable_marker(actor: Any, archive: Archive, ref: object) -> Any:
    """A marker an order may use: of the catalog (current version) or an active own marker of the archive."""
    try:
        marker = _lab_marker(actor, archive, ref, field="marker_refs")
    except NotFound:
        raise InvalidInput({"marker_refs": [gettext("Marcador desconhecido.")]}) from None
    if isinstance(marker, ArchiveLabMarker) and not marker.is_active:
        raise InvalidInput({"marker_refs": [gettext("Marcador desativado.")]})
    return marker


def _order_panel(actor: Any, archive: Archive, code: object) -> tuple[str, str, list[Any]]:
    """``(code, name, markers)`` of a panel the actor sees in the archive, by code.

    An active own panel (the actor's personal one before a shared one) wins over the catalog's of
    the same code; the markers no longer usable are left out.
    """
    from django.db.models import F

    from .labs import MARKER_CODE

    if not isinstance(code, str) or not MARKER_CODE.fullmatch(code):
        raise InvalidInput({"panel_code": [gettext("Painel desconhecido.")]})
    own = (
        _visible_lab_panels(actor, archive)
        .filter(code=code, is_active=True)
        .order_by(F("author_id").asc(nulls_last=True), "sysid")
        .first()
    )
    markers: list[Any] = []
    if own is not None:
        name = own.name
        found = _lab_markers(actor, archive, own.markers)
        # A marker gone from the archive or deactivated leaves the panel.
        markers = [found[ref] for ref in own.markers if ref in found and getattr(found[ref], "is_active", True)]
    else:
        version = _catalog_version()
        row = LabPanel.objects.filter(catalog_version=version or "", code=code).first()
        if row is None:
            raise InvalidInput({"panel_code": [gettext("Painel desconhecido.")]})
        name = row.name
        current = _current_markers(row.markers)
        markers = [current[item] for item in row.markers if item in current]
    if not markers:
        raise InvalidInput({"panel_code": [gettext("O painel não tem nenhum marcador disponível.")]})
    return code, name, markers


def _refuse_outside_scope(actor: Any, items: Any) -> None:
    """``Forbidden("lab_scope")`` when a rule of an active app does not let the actor order an item.

    ``items`` are ``(marker_code, panel_code)`` pairs. The message names no exam: it is health data.
    """
    from .extension import active_lab_scope

    scope = active_lab_scope(actor)
    if not all(scope.allows(marker_code=marker, panel_code=panel) for marker, panel in items):
        raise Forbidden(gettext("O pedido tem exame que uma regra da clínica não deixa você pedir."), code="lab_scope")


def _suggested_range(
    actor: Any, archive: Archive, marker: Any, *, sex: str, age_months: int | None, pregnancy: str, lab_name: str
) -> Any:
    """The range row for one person: an active range of the clinic's laboratory first, then the catalog's.

    With ``lab_name``, only the ranges of that laboratory compete among the clinic's; an own marker
    has no catalog range. ``None`` when nothing applies.
    """
    from .labs import choose_range

    person = {"sex": sex, "age_months": age_months, "pregnancy": pregnancy}
    own = _own_ranges(actor, archive, marker).filter(is_active=True)
    if lab_name.strip():
        own = own.filter(lab_name__iexact=lab_name.strip())
    chosen = choose_range((_range_candidate(row) for row in own), **person)
    if chosen is None and isinstance(marker, LabMarker):
        chosen = choose_range(
            (_range_candidate(row) for row in LabReferenceRange.objects.filter(marker=marker)), **person
        )
    return None if chosen is None else chosen.key


# -------------------------------------------------------------------------- lab results (#188)

LAB_RESULTS_LIMIT = 100
VALUE_TEXT_LENGTH = 200
# The most collections the table of the "Exames" tab shows at once (#189).
LAB_TABLE_COLUMNS = 24
NO_RANGE = "none"
_NO_PHOTO = {"range_ref": "", "range_low": "", "range_high": "", "range_label": "", "range_source": ""}


def _lab_result_set(actor: Any, result_set_id: object, *, write: bool = False, lock: bool = False) -> LabResultSet:
    return common.row(actor, LabResultSet, result_set_id, field="result_set_id", write=write, lock=lock)


def _own_lab_results_draft(actor: Any, result_set_id: object, expected_revision: object) -> LabResultSet:
    """A result set draft the actor wrote, locked, at the expected revision."""
    result_set = _lab_result_set(actor, result_set_id, write=True, lock=True)
    if result_set.sealed_at is not None:
        raise Conflict("confirmed", gettext("Os resultados já foram confirmados e não mudam."))
    if result_set.author_id != actor.pk:
        raise Forbidden(gettext("Só o autor altera o rascunho."))
    common.check_revision(result_set, expected_revision)
    return result_set


def _result_rows(actor: Any, result_set: LabResultSet) -> list[LabResult]:

    rows = common.authorized(LabResult, user=actor, action="read").filter(result_set=result_set)
    return list(rows.order_by("position", "sysid"))


def _correction_codes(actor: Any, set_ids: list[UUID], *, readable: Any = None) -> dict[UUID, str]:
    """The code of the confirmed set that corrects each of ``set_ids`` (the first confirmed, when two did).

    ``readable`` is ``common.authorized(LabResultSet, ..., action="read")`` already built for the
    actor by the caller (#372), so the same rule is not built twice.
    """

    if readable is None:
        readable = common.authorized(LabResultSet, user=actor, action="read")
    rows = (
        readable.filter(supersedes_id__in=set_ids, status=LabResultSet.Status.CONFIRMED)
        .order_by("-confirmed_at")
        .values_list("supersedes_id", "code")
    )
    return dict(rows)


def _live_sets(actor: Any, chart: PatientChart) -> dict[UUID, LabResultSet]:
    """The chart's confirmed result sets that no confirmed correction replaced, by ``sysid``."""

    confirmed = {
        row.pk: row
        for row in common.authorized(LabResultSet, user=actor, action="read").filter(
            chart=chart, status=LabResultSet.Status.CONFIRMED
        )
    }
    replaced = {row.supersedes_id for row in confirmed.values() if row.supersedes_id is not None}
    return {pk: row for pk, row in confirmed.items() if pk not in replaced}


def _set_order(row: LabResultSet) -> tuple:
    """Oldest collection first; on the same day, the one confirmed first."""
    return (row.collected_on, row.confirmed_at, str(row.pk))


def _marker_points(actor: Any, marker: Any, live: dict[UUID, LabResultSet]) -> tuple[LabPoint, ...]:
    """The results of ``marker`` in the sets ``live``, oldest first; a catalog marker joins its code in every version."""

    rows = common.authorized(LabResult, user=actor, action="read").filter(result_set_id__in=list(live))
    if isinstance(marker, LabMarker):
        rows = rows.filter(marker_ref__startswith="g:", marker_code=marker.code)
    else:
        rows = rows.filter(marker_ref=_marker_ref(marker))
    points = [
        LabPoint(
            row.result_set_id,
            live[row.result_set_id].code,
            live[row.result_set_id].collected_on,
            row.value,
            row.value_text,
            row.unit,
            row.flag,
            row.range_low,
            row.range_high,
            row.range_label,
        )
        for row in rows
    ]
    return tuple(sorted(points, key=lambda item: _set_order(live[item.result_set_id])))


def _pending_markers(actor: Any, result_set: LabResultSet, results: list[LabResult]) -> tuple[LabMarkerInfo, ...]:
    """The markers of the set's lab order that have no result yet (only in a draft)."""

    if result_set.order_id is None or result_set.sealed_at is not None:
        return ()
    archive = result_set.chart.archive
    present = {
        (row.marker_ref[:1], row.marker_code if row.marker_ref.startswith("g:") else row.marker_ref) for row in results
    }
    pending: list[LabMarkerInfo] = []
    items = common.authorized(LabOrderItem, user=actor, action="read").filter(order_id=result_set.order_id)
    refs = list(items.order_by("position", "sysid").values_list("marker_ref", flat=True))
    markers = _lab_markers(actor, archive, refs)
    for ref in refs:
        marker = markers.get(ref)
        if marker is None:
            continue  # A marker gone from the archive is no longer pending.
        if isinstance(marker, LabMarker):
            key, info = ("g", marker.code), _global_marker_info(marker)
        elif marker.is_active:
            key, info = ("a", _marker_ref(marker)), _archive_marker_info(marker)
        else:
            continue
        if key not in present:
            present.add(key)
            pending.append(info)
    return tuple(pending)


def _lab_results_info(actor: Any, result_set: LabResultSet) -> LabResultSetInfo:
    results = _result_rows(actor, result_set)
    writable = (
        result_set.sealed_at is None
        and result_set.author_id == actor.pk
        and result_set.chart.archive_id in _writable_ids(actor, Archive)
    )
    corrected = _correction_codes(actor, [result_set.pk]).get(result_set.pk, "")
    order = result_set.order
    ordered = order is not None and order.author_id == actor.pk
    return LabResultSetInfo(
        lab_result_set_header(result_set, result_count=len(results), superseded_by_code=corrected),
        result_set.lab_name,
        result_set.attachment,
        result_set.sex,
        result_set.age_months,
        result_set.pregnancy,
        tuple(lab_result_info(row) for row in results),
        _pending_markers(actor, result_set, results),
        writable,
        order.code if order is not None else "",
        ordered,
        _seen_at(actor, result_set) if ordered else None,
    )


def _seen_at(actor: Any, result_set: LabResultSet) -> datetime | None:
    """When the actor, who ordered the exams, saw the confirmed set; confirming the own order is seeing it."""
    if result_set.confirmed_at is None:
        return None
    if result_set.author_id == actor.pk:
        return as_utc(result_set.confirmed_at)
    marks = LabResultSeen.objects.filter(result_set=result_set, person_id=actor.pk)
    seen = marks.values_list("seen_at", flat=True).first()
    return as_utc(seen) if seen is not None else None


def _ordered_sets(actor: Any, *, seen: bool) -> Any:
    """The confirmed sets in use that answer an order of the actor and the actor reads: seen, or not yet (#464).

    A set the actor confirmed is seen; one a confirmed correction replaced is out, and the correction, a
    set of its own, is new again.
    """
    from django.db.models import Exists, OuterRef, Q

    replaced = LabResultSet.objects.filter(supersedes_id=OuterRef("pk"), status=LabResultSet.Status.CONFIRMED)
    marks = LabResultSeen.objects.filter(result_set_id=OuterRef("pk"), person_id=actor.pk)
    done = Q(author_id=actor.pk) | Q(Exists(marks))
    return (
        common.authorized(LabResultSet, user=actor, action="read")
        .filter(order__author_id=actor.pk, status=LabResultSet.Status.CONFIRMED)
        .filter(~Exists(replaced))
        .filter(done if seen else ~done)
    )


def _notify_lab_results(actor: Any, result_set: LabResultSet) -> None:
    """Tell who ordered the exams that the results are there (#464): only the set's code goes in the notice."""
    from skeleton.service_api.notifications import NotificationService, Recipients

    from .registration import LAB_RESULTS_NOTIFICATION

    if result_set.order_id is None:
        return
    person = LabOrder.objects.filter(pk=result_set.order_id).values_list("author_id", flat=True).first()
    if person is None or person == actor.pk:
        return
    # The core delivers it only to a person who still reads the set.
    NotificationService().notify(
        actor=actor,
        type_code=LAB_RESULTS_NOTIFICATION,
        recipients=Recipients(users=(person,)),
        payload=(("code", result_set.code),),
        target_table_key="med_records.labresultset",
        target_id=result_set.pk,
        dedupe_key=f"lab_results:{result_set.pk}",
    )


def _table_groups(
    actor: Any, live: dict[UUID, LabResultSet], groups: dict[tuple[str, str], list[LabResult]]
) -> dict[tuple[str, str], tuple[str, str]]:
    """The heading each row of the table is read under (#201), by the key of ``lab_table``: ``(panel_code, name)``.

    The panel the exam was ordered under, in the newest set that came from a lab order; else the
    catalog group of the marker ("Lipídios", "Tireoide"), with an empty code; ``("", "")`` for an
    exam of neither (read last, under "Outros exames"). ``groups`` are the results of each row, oldest first.
    """

    order_ids = {row.order_id for row in live.values() if row.order_id}
    ordered: dict[tuple[UUID, tuple[str, str]], tuple[str, str]] = {}
    items = common.authorized(LabOrderItem, user=actor, action="read").filter(order_id__in=order_ids)
    for item in items.exclude(panel_code=""):
        key = ("g", item.marker_code) if item.marker_ref.startswith("g:") else ("a", item.marker_ref)
        ordered[(item.order_id, key)] = (item.panel_code, item.panel_name or item.panel_code)
    categories: dict[tuple[str, str], str] = {}
    codes = [code for kind, code in groups if kind == "g"]
    for code, category in (
        LabMarker.objects.filter(code__in=codes).order_by("catalog_version").values_list("code", "category")
    ):
        categories[("g", code)] = category  # The newest version speaks last.
    own = [ref.split(":", 1)[1] for kind, ref in groups if kind == "a"]
    for pk, category in (
        common.authorized(ArchiveLabMarker, user=actor, action="read").filter(pk__in=own).values_list("pk", "category")
    ):
        categories[("a", f"a:{pk}")] = category
    labels = dict(LabCategory.choices)
    headings = {}
    for key, results in groups.items():
        found = next(
            (
                ordered[(live[item.result_set_id].order_id, key)]
                for item in reversed(results)
                if (live[item.result_set_id].order_id, key) in ordered
            ),
            None,
        )
        category = categories.get(key, LabCategory.OTHER)
        if found is not None:
            headings[key] = found
        elif category != LabCategory.OTHER and category in labels:
            headings[key] = ("", str(labels[category]))
        else:
            headings[key] = ("", "")
    return headings


def _touch_results(result_set: LabResultSet) -> None:
    """Bump the set's revision (the CAS of its results) and the chart's last entry."""
    result_set.save(update_fields={"updated_at"})
    _mark_entry(PatientChart.objects.get(pk=result_set.chart_id))


def _collected_on(actor: Any, value: object) -> date:
    from applications.med_patients.service_api import clinic_today

    if type(value) is not date:
        raise InvalidInput({"collected_on": [gettext("Informe a data da coleta.")]})
    if value > clinic_today(actor=actor):  # The clinic's day (#217), in a page or in the REST API.
        raise InvalidInput({"collected_on": [gettext("A data da coleta não pode ser futura.")]})
    return value


def _lab_name(value: object) -> str:
    if not isinstance(value, str) or len(value.strip()) > 120:
        raise InvalidInput({"lab_name": [gettext("Use um texto de até %(limit)s caracteres.") % {"limit": 120}]})
    return " ".join(value.split())


def _patient_photo(actor: Any, chart: PatientChart, collected_on: date) -> tuple[str, int | None]:
    """``(sex, age in months on the collection day)`` from the patient's registration, by its public service."""
    from applications.med_patients.service_api import PatientService

    from .labs import age_in_months

    patient = PatientService().header(actor=actor, patient_id=chart.patient_id)
    sex = patient.sex if patient.sex in LAB_SEXES else "unknown"
    if patient.birth_date is None:
        return sex, None
    try:
        return sex, age_in_months(patient.birth_date, collected_on)
    except ValueError:
        raise InvalidInput({"collected_on": [gettext("A data da coleta não pode ser antes do nascimento.")]}) from None


def _pregnancy_photo(actor: Any, chart: PatientChart, sex: str, on: date, informed: object) -> str:
    """The pregnancy of the set: an active provider's answer wins; without one, what the professional informed."""
    from .extension import active_pregnancy_status

    if informed is not None and informed not in LAB_PREGNANCIES:
        raise InvalidInput({"pregnancy": [gettext("Escolha uma das opções.")]})
    if sex == "male":
        if informed not in (None, "none"):
            raise InvalidInput({"pregnancy": [gettext("Escolha uma das opções.")]})
        return "none"
    provided = active_pregnancy_status(actor, patient_id=chart.patient_id, on=on)
    if provided is not None:
        return provided
    return str(informed or "none")


def _order_for_results(actor: Any, chart: PatientChart, order_id: object) -> LabOrder | None:
    if order_id is None:
        return None
    try:
        order = _lab_order(actor, order_id)
    except NotFound:
        raise InvalidInput({"order_id": [gettext("Pedido de exames desconhecido.")]}) from None
    if order.chart_id != chart.pk:
        raise InvalidInput({"order_id": [gettext("O pedido de exames é de outro prontuário.")]})
    if order.status != LabOrder.Status.ISSUED:
        raise InvalidInput({"order_id": [gettext("Só um pedido emitido recebe resultados.")]})
    return order


def _chart_attachment(actor: Any, chart: PatientChart, attachment_id: object) -> UUID | None:
    from skeleton.service_api.files import FileService

    if attachment_id is None:
        return None
    pk = as_uuid(attachment_id, field="attachment_id")
    items = FileService().list(actor=actor, table_key="med_records.patientchart", record_id=chart.pk, page_size=100)
    if pk not in {item.sysid for item in items.items}:
        raise InvalidInput({"attachment_id": [gettext("Anexo desconhecido no prontuário.")]})
    return pk


def _result_marker(actor: Any, archive: Archive, ref: object) -> Any:
    try:
        return _lab_marker(actor, archive, ref)
    except NotFound:
        raise InvalidInput({"marker_ref": [gettext("Marcador desconhecido.")]}) from None


def _existing_result(result_set: LabResultSet, marker: Any) -> LabResult | None:
    """The live result of the marker in the set; a catalog marker matches its code in any catalog version."""
    rows = LabResult.objects.filter(result_set=result_set)
    if isinstance(marker, LabMarker):
        rows = rows.filter(marker_ref__startswith="g:", marker_code=marker.code)
    else:
        rows = rows.filter(marker_ref=_marker_ref(marker))
    return rows.first()


def _chosen_range(actor: Any, archive: Archive, marker: Any, choice: str) -> Any:
    """The range the professional chose instead of the suggested one: a range of the marker, or none."""
    if choice == NO_RANGE:
        return None
    kind, pk = _lab_ref(choice, "range_choice")
    row = None
    if kind == "g" and isinstance(marker, LabMarker):
        row = LabReferenceRange.objects.filter(pk=pk, marker__code=marker.code).first()
    elif kind == "a":
        row = _own_ranges(actor, archive, marker).filter(pk=pk, is_active=True).first()
    if row is None:
        raise InvalidInput({"range_choice": [gettext("Faixa de referência desconhecida para este marcador.")]})
    return row


def _range_photo(row: Any) -> dict[str, str]:
    """The copy of a range kept in the result: its reference, limits, label and source."""
    from .labs import decimal_text

    if row is None:
        return dict(_NO_PHOTO)
    own = isinstance(row, ArchiveLabRange)
    return {
        "range_ref": f"{'a' if own else 'g'}:{row.pk}",
        "range_low": decimal_text(row.low),
        "range_high": decimal_text(row.high),
        "range_label": row.label,
        "range_source": (row.lab_name if own else row.source)[:200],
    }


# ------------------------------------------------------------------ exam reports (#357–#362, ADR-009)


@dataclass(frozen=True, slots=True)
class ReportFieldInfo:
    """A typed value of an app's report template (#358): the ``SectionField`` with its labels as text.

    ``min`` and ``max`` are canonical decimal text (dot), empty without a limit.
    """

    name: str
    label: str
    kind: str
    required: bool
    unit: str
    min: str
    max: str
    choices: tuple[tuple[str, str], ...]


def report_field_info(field: SectionField) -> ReportFieldInfo:
    return ReportFieldInfo(
        field.name,
        str(field.label),
        field.kind,
        field.required,
        field.unit,
        "" if field.min is None else str(Decimal(str(field.min))),
        "" if field.max is None else str(Decimal(str(field.max))),
        tuple((code, str(label)) for code, label in field.choices),
    )


@dataclass(frozen=True, slots=True)
class ReportTemplateInfo:
    """A report template the editor offers (#358): one of the clinic or one an app ships.

    ``ref`` is ``a:<sysid>`` of the clinic's version or the code of the app's template; ``source``
    says which (``archive`` or ``app``). ``sections`` are ``(name, label, default text)``,
    ``fields`` the structured values of an app's template, ``exam_codes`` the TUSS codes it reports
    (empty: any exam) and ``phrases`` the ready sentences. ``sysid``, ``archive_id``, ``family`` and
    ``revision`` are of the clinic's version (empty for an app's template).
    """

    ref: str
    name: str
    version: int
    source: str
    sections: tuple[tuple[str, str, str], ...]
    fields: tuple[ReportFieldInfo, ...]
    exam_codes: tuple[str, ...]
    phrases: tuple[str, ...]
    is_active: bool
    sysid: UUID | None = None
    archive_id: UUID | None = None
    family: UUID | None = None
    revision: int = 0


@dataclass(frozen=True, slots=True)
class ReportHeader:
    """An exam report without its sections nor values (#359): what lists show.

    ``status`` is ``draft``, ``issued``, ``discarded`` or ``replaced`` (issued and corrected by a
    newer issued report, whose code is ``replaced_by_code``, #361). ``exam_name`` is health data.
    """

    sysid: UUID
    chart_id: UUID
    patient_id: UUID
    code: str
    status: str
    template_name: str
    exam_name: str
    author_id: UUID
    author_name: str
    created_at: datetime
    issued_at: datetime | None
    order_id: UUID | None
    replaces_id: UUID | None
    replaced_by_code: str
    revision: int
    seal_digest: str

    @property
    def issued(self) -> bool:
        return self.issued_at is not None


@dataclass(frozen=True, slots=True)
class ReportInfo:
    """One exam report with its content (#359); reading it is recorded in the trail.

    ``sections`` and ``data`` are ``(name, label, text)`` as the reading shows them. For the editor
    of its author's draft, ``fields`` and ``values`` (``(name, value)``, the value as stored:
    text, ISO date, canonical decimal, "1" for yes) give the structured values, ``phrases`` the ready sentences
    and ``required_sections`` what must be filled to issue. ``attachments`` are the chart's images
    linked to the report. ``can_rectify`` says whether the actor may open its correction (#361).
    """

    header: ReportHeader
    sections: tuple[tuple[str, str, str], ...]
    data: tuple[tuple[str, str, str], ...]
    attachments: tuple[AttachmentInfo, ...]
    author_council: str
    reason: str
    replaces_code: str
    order_code: str
    template_ref: str
    template_version: int
    fields: tuple[ReportFieldInfo, ...]
    values: tuple[tuple[str, str], ...]
    phrases: tuple[str, ...]
    required_sections: tuple[str, ...]
    writable: bool
    can_rectify: bool


@dataclass(frozen=True, slots=True)
class PendingReport:
    """An item of the reports queue (#360): an issued order waiting for its report, or an open draft.

    ``kind`` is ``order`` (``sysid`` and ``code`` of the order; ``author`` is who ordered) or
    ``draft`` (of the report; ``author`` is who reports). ``exams`` names the exams to report
    (health data) and ``since`` is when it started waiting.
    """

    kind: str
    sysid: UUID
    code: str
    chart_id: UUID
    patient_id: UUID
    exams: tuple[str, ...]
    exam_codes: tuple[str, ...]
    since: datetime
    author_id: UUID
    author_name: str


@dataclass(frozen=True, slots=True)
class ReportPdfInfo:
    """A PDF of an issued report (#362), rendered by the core's job: ``state`` is the core's (``available`` to download)."""

    sysid: UUID
    state: str
    page_count: int
    created_at: datetime


@dataclass(frozen=True, slots=True)
class PdfInfo:
    """A PDF of a signed encounter or of an issued document (#402), rendered by the core's job.

    The shape of ``ReportPdfInfo``: ``state`` is the core's (``available`` to download).
    """

    sysid: UUID
    state: str
    page_count: int
    created_at: datetime


REPORT_STATUSES = ("draft", "issued", "discarded", "replaced")


def report_header(report: Any, *, replaced_by_code: str = "") -> ReportHeader:
    status = "replaced" if replaced_by_code and report.status == ExamReport.Status.ISSUED else report.status
    return ReportHeader(
        report.pk,
        report.chart_id,
        report.patient_id,
        report.code,
        status,
        report.template_name,
        report.exam_name,
        report.author_id,
        report.author_name,
        report.created_at,
        report.issued_at,
        report.order_id,
        report.replaces_id,
        replaced_by_code,
        report.revision,
        report.seal_digest or "",
    )


def report_extra(report: Any) -> dict[str, Any]:
    """What the seal digest of a report covers besides the frozen columns (#359): references, template and content."""
    return {
        "references": {
            "chart": report.chart_id,
            "patient": report.patient_id,
            "author": report.author_id,
            "order": report.order_id,
            "encounter": report.encounter_id,
            "replaces": report.replaces_id,
        },
        "template": {"ref": report.template_ref, "version": report.template_version, "name": report.template_name},
        "sections": [{"name": item["name"], "label": item["label"], "text": item["text"]} for item in report.sections],
        "data": [{"name": item["name"], "label": item["label"], "value": item["value"]} for item in report.data],
        "attachments": sorted(report.attachments),
    }


ENCOUNTER_TABLE = "med_records.encounter"
DOCUMENT_TABLE = "med_records.clinicaldocument"


def _issue_pdf(
    actor: Any, table_key: str, record_id: UUID, *, template: str, title: str, body: str, number: str, key: str
) -> PdfInfo:
    """Queue a core document of a sealed record (#402): the caller checked the seal and reads the record."""
    from skeleton.service_api.documents import DocumentService

    document = DocumentService().issue(
        actor=actor,
        table_key=table_key,
        record_id=record_id,
        template=template,
        title=title,
        body_markdown=body,
        number=number,
        idempotency_key=key,
    )
    return PdfInfo(document.sysid, document.state, document.page_count, document.created_at)


def _pdfs(actor: Any, table_key: str, record_id: UUID) -> tuple[PdfInfo, ...]:
    from skeleton.service_api.documents import DocumentService

    items = DocumentService().list_for_record(actor=actor, table_key=table_key, record_id=record_id, page_size=20)
    return tuple(PdfInfo(item.sysid, item.state, item.page_count, item.created_at) for item in items.items)


def _pdf_url(actor: Any, table_key: str, record_id: UUID, pdf_id: object) -> str:
    """The download address of a PDF of this record; NotFound for one of another record."""
    from skeleton.service_api.documents import DocumentService

    pk = as_uuid(pdf_id, field="pdf_id")
    documents = DocumentService()
    found = documents.get(actor=actor, document_id=pk)
    if found.table_key != table_key or found.record_id != record_id:
        raise NotFound()
    return documents.download_url(actor=actor, document_id=pk)


def _practice_city(actor: Any) -> str:
    """The city of the clinic's practice for the place and date of a document; "" when it is not readable."""
    from applications.med_scheduling.service_api import SchedulingService

    try:
        practice = SchedulingService().practice(actor=actor)
    except (NotFound, Forbidden):
        return ""
    return getattr(practice, "city", "") or ""


def _report(actor: Any, report_id: object, *, write: bool = False, lock: bool = False) -> ExamReport:
    """A report the actor reads; a draft (or a discarded one) only its author sees (#359)."""
    report = common.row(actor, ExamReport, report_id, field="report_id", write=write, lock=lock)
    if report.status != ExamReport.Status.ISSUED and report.author_id != actor.pk:
        raise NotFound()
    return report


def _own_report_draft(actor: Any, report_id: object, expected_revision: object) -> ExamReport:
    report = _report(actor, report_id, write=True, lock=True)
    if report.status == ExamReport.Status.ISSUED:
        raise Conflict("issued", gettext("O laudo já foi emitido e não muda."))
    if report.status == ExamReport.Status.DISCARDED:
        raise Conflict("discarded", gettext("O rascunho do laudo foi descartado."))
    common.check_revision(report, expected_revision)
    return report


def _report_corrections(actor: Any, report_ids: list[UUID]) -> dict[UUID, str]:
    """The code of the issued correction of each report that has one (#361)."""
    if not report_ids:
        return {}
    return dict(
        common.authorized(ExamReport, user=actor, action="read")
        .filter(replaces_id__in=report_ids, status=ExamReport.Status.ISSUED)
        .values_list("replaces_id", "code")
    )


def _manages_archive(actor: Any, archive: Archive) -> bool:
    """The owner of the archive or who manages its access (#358): who administers its templates."""
    from django.core.exceptions import PermissionDenied

    if archive.owner_id == actor.pk:
        return True
    try:
        return common.authorized(Archive, user=actor, action="manage_access").filter(pk=archive.pk).exists()
    except PermissionDenied:
        return False


def _template_archive(actor: Any, archive_id: object) -> Archive:
    """An archive whose report templates the actor administers: it writes it and owns or manages it."""
    archive = _archive(actor, archive_id, write=True)
    if not _manages_archive(actor, archive):
        raise Forbidden(gettext("Só quem administra o arquivo clínico cadastra modelos de laudo."))
    return archive


def _report_template_row(actor: Any, template_id: object, *, write: bool = False) -> ArchiveReportTemplate:
    return common.row(actor, ArchiveReportTemplate, template_id, field="template_id", write=write, lock=write)


def _archive_template_info(row: ArchiveReportTemplate) -> ReportTemplateInfo:
    from .reports import archive_ref

    return ReportTemplateInfo(
        ref=archive_ref(row.pk),
        name=row.name,
        version=row.version,
        source="archive",
        sections=tuple((item["name"], item["label"], item.get("text", "")) for item in row.sections),
        fields=(),
        exam_codes=tuple(row.exam_codes),
        phrases=tuple(row.phrases),
        is_active=row.is_active and row.is_current,
        sysid=row.pk,
        archive_id=row.archive_id,
        family=row.family,
        revision=row.revision,
    )


def _app_template_info(template: Any) -> ReportTemplateInfo:
    return ReportTemplateInfo(
        ref=template.code,
        name=str(template.label),
        version=template.version,
        source="app",
        sections=tuple((item.name, str(item.label), str(item.default_text)) for item in template.sections),
        fields=tuple(report_field_info(field) for field in template.fields),
        exam_codes=template.exam_codes,
        phrases=tuple(str(item) for item in template.phrases),
        is_active=True,
    )


def _report_source(actor: Any, archive_id: UUID, ref: object, version: int | None = None) -> Any:
    """What a draft takes from a template: an active clinic's template of the archive or an active app's one.

    With ``version`` (an existing report), the version it was drafted from, active or not.
    """
    from .extension import REPORT_TEMPLATES, active_report_templates
    from .reports import ARCHIVE_PREFIX, app_source, archive_source

    if not isinstance(ref, str) or not ref or len(ref) > 80:
        raise InvalidInput({"template_ref": [gettext("Escolha o modelo do laudo.")]})
    if ref.startswith(ARCHIVE_PREFIX):
        try:
            pk = UUID(ref.removeprefix(ARCHIVE_PREFIX))
        except ValueError:
            raise InvalidInput({"template_ref": [gettext("Escolha o modelo do laudo.")]}) from None
        rows = common.authorized(ArchiveReportTemplate, user=actor, action="read").filter(pk=pk, archive_id=archive_id)
        if version is None:
            rows = rows.filter(is_current=True, is_active=True)
        row = rows.first()
        if row is None:
            raise InvalidInput({"template_ref": [gettext("Modelo de laudo desconhecido ou desativado.")]})
        return archive_source(row)
    if version is not None:
        template = REPORT_TEMPLATES.get(ref, version)
    else:
        template = next((item for item in active_report_templates(actor) if item.code == ref), None)
    if template is None:
        raise InvalidInput({"template_ref": [gettext("Modelo de laudo desconhecido ou desativado.")]})
    return app_source(template)


def _report_info(actor: Any, report: ExamReport) -> ReportInfo:
    from .extension import REPORT_TEMPLATES
    from .reports import ARCHIVE_PREFIX

    corrections = _report_corrections(actor, [report.pk])
    writable_archives = _writable_ids(actor, Archive)
    draft = report.status == ExamReport.Status.DRAFT
    writable = draft and report.author_id == actor.pk and report.chart.archive_id in writable_archives
    fields: tuple[ReportFieldInfo, ...] = ()
    phrases: tuple[str, ...] = ()
    required: tuple[str, ...] = ("conclusion",) if report.template_ref.startswith(ARCHIVE_PREFIX) else ()
    if report.template_ref.startswith(ARCHIVE_PREFIX):
        row = (
            common.authorized(ArchiveReportTemplate, user=actor, action="read")
            .filter(pk=report.template_ref.removeprefix(ARCHIVE_PREFIX))
            .only("phrases")
            .first()
        )
        phrases = tuple(row.phrases) if row is not None else ()
    else:
        template = REPORT_TEMPLATES.get(report.template_ref, report.template_version)
        if template is not None:
            fields = tuple(report_field_info(field) for field in template.fields)
            phrases = tuple(str(item) for item in template.phrases)
            required = tuple(item.name for item in template.sections if item.required)
    attachments: tuple[AttachmentInfo, ...] = ()
    if report.attachments:
        from skeleton.service_api.files import FileService

        wanted = set(report.attachments)
        items = (
            FileService()
            .list(actor=actor, table_key="med_records.patientchart", record_id=report.chart_id, page_size=100)
            .items
        )
        attachments = tuple(item for item in items if str(item.sysid) in wanted)
    replaces_code = ""
    if report.replaces_id is not None:
        replaces_code = ExamReport.objects.filter(pk=report.replaces_id).values_list("code", flat=True).first() or ""
    order_code = ""
    if report.order_id is not None:
        order_code = LabOrder.objects.filter(pk=report.order_id).values_list("code", flat=True).first() or ""
    can_rectify = (
        report.status == ExamReport.Status.ISSUED
        and report.pk not in corrections
        and report.chart.archive_id in writable_archives
        and (report.author_id == actor.pk or _manages_archive(actor, report.chart.archive))
    )
    return ReportInfo(
        report_header(report, replaced_by_code=corrections.get(report.pk, "")),
        tuple((item["name"], item["label"], item["text"]) for item in report.sections),
        tuple((item["name"], item["label"], item["value"]) for item in report.data),
        attachments,
        report.author_council,
        report.reason,
        replaces_code,
        order_code,
        report.template_ref,
        report.template_version,
        fields if writable else (),
        tuple((item["name"], _raw_text(item.get("raw"))) for item in report.data) if writable else (),
        phrases if writable else (),
        required,
        writable,
        can_rectify,
    )


def _report_values(fields: tuple[Any, ...], values: object) -> list[dict[str, Any]]:
    """The structured values of an app's template, checked by kind and stored with their reading (#358)."""
    from datetime import date as date_type

    from .reports import field_value

    if values is None:
        values = {}
    if not isinstance(values, dict):
        raise InvalidInput({"values": [gettext("Informe os valores do laudo.")]})
    known = {field.name: field for field in fields}
    unknown = sorted(set(values) - set(known))
    if unknown:
        raise InvalidInput({"values": [gettext("Valor que o modelo não tem: %(name)s.") % {"name": unknown[0]}]})
    stored = []
    for field in fields:
        value = values.get(field.name)
        if value in (None, ""):
            if field.required:
                raise InvalidInput({field.name: [gettext("Preencha este campo.")]})
            continue
        raw: Any = value
        problem = ""
        if field.kind == "text":
            problem = "" if isinstance(value, str) and len(value) <= 200 else gettext("Use até 200 caracteres.")
        elif field.kind == "boolean":
            problem = "" if isinstance(value, bool) else gettext("Responda sim ou não.")
        elif field.kind == "choice":
            problem = "" if value in dict(field.choices) else gettext("Escolha uma das opções.")
        elif field.kind == "date":
            problem = "" if isinstance(value, date_type) else gettext("Informe uma data.")
            raw = value.isoformat() if not problem else value
        elif field.kind in ("integer", "decimal"):
            number_ok = (
                isinstance(value, int) and not isinstance(value, bool)
                if field.kind == "integer"
                else isinstance(value, (int, Decimal)) and not isinstance(value, bool)
            )
            if not number_ok:
                problem = gettext("Informe um número.")
            elif (field.min is not None and value < Decimal(str(field.min))) or (
                field.max is not None and value > Decimal(str(field.max))
            ):
                problem = gettext("Valor fora da faixa aceita.")
            raw = str(value)
        if problem:
            raise InvalidInput({field.name: [problem]})
        stored.append({"name": field.name, "label": str(field.label), "value": field_value(field, value), "raw": raw})
    return stored


def _raw_text(raw: object) -> str:
    """A stored value of the draft as the editor takes it back: text, canonical number, ISO date, "1" for yes."""
    if isinstance(raw, bool):
        return "1" if raw else ""
    return "" if raw is None else str(raw)


def _exam_names(codes: tuple[str, ...]) -> dict[str, str]:
    """The TUSS term of each code (#353): the table keeps one row per code, of the version loaded."""
    return dict(LabExam.objects.filter(code__in=codes).values_list("code", "term"))


def _reportable_codes(actor: Any, archive_ids: set[UUID]) -> tuple[set[str], dict[UUID, set[str]]]:
    """The TUSS codes some active template reports (#360): of the apps (any archive) and of each archive."""
    from .extension import active_report_templates

    common_codes = {code for template in active_report_templates(actor) for code in template.exam_codes}
    by_archive: dict[UUID, set[str]] = {}
    rows = common.authorized(ArchiveReportTemplate, user=actor, action="read").filter(
        archive_id__in=archive_ids, is_current=True, is_active=True
    )
    for archive_id, codes in rows.values_list("archive_id", "exam_codes"):
        by_archive.setdefault(archive_id, set()).update(codes)
    return common_codes, by_archive


def _pending(
    actor: Any,
    archive_ids: set[UUID],
    *,
    drafts_of: Any = None,
    exam_code: str = "",
    author_id: UUID | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = 200,
) -> list[PendingReport]:
    """The issued orders of the archives with a reportable exam and no live report, and the open drafts."""
    if not archive_ids:
        return []
    common_codes, by_archive = _reportable_codes(actor, archive_ids)
    every = common_codes.union(*by_archive.values()) if by_archive else set(common_codes)
    result: list[PendingReport] = []
    if every and author_id is None:
        live = (
            common.authorized(ExamReport, user=actor, action="read")
            .filter(order_id__isnull=False)
            .exclude(status=ExamReport.Status.DISCARDED)
            .values("order_id")
        )
        items = (
            common.authorized(LabOrderItem, user=actor, action="read")
            .filter(
                order__status=LabOrder.Status.ISSUED,
                order__chart__archive_id__in=archive_ids,
                marker_code__in=sorted(every if not exam_code else every & {exam_code}),
            )
            .exclude(order_id__in=live)
        )
        if since is not None:
            items = items.filter(order__sealed_at__gte=since)
        if until is not None:
            items = items.filter(order__sealed_at__lt=until)
        orders: dict[UUID, dict[str, Any]] = {}
        for row in items.values(
            "order_id",
            "marker_code",
            "marker_name",
            "order__code",
            "order__chart_id",
            "order__chart__archive_id",
            "order__patient_id",
            "order__sealed_at",
            "order__author_id",
        ).order_by("order__sealed_at", "order_id", "position")[: limit * 20]:
            if row["marker_code"] not in common_codes | by_archive.get(row["order__chart__archive_id"], set()):
                continue
            entry = orders.setdefault(row["order_id"], {**row, "exams": [], "codes": []})
            entry["exams"].append(row["marker_name"])
            entry["codes"].append(row["marker_code"])
        names = _author_names(actor, {entry["order__author_id"] for entry in orders.values()})
        result += [
            PendingReport(
                "order",
                order_id,
                entry["order__code"],
                entry["order__chart_id"],
                entry["order__patient_id"],
                tuple(entry["exams"]),
                tuple(entry["codes"]),
                entry["order__sealed_at"],
                entry["order__author_id"],
                names.get(entry["order__author_id"], ""),
            )
            for order_id, entry in orders.items()
        ]
    drafts = common.authorized(ExamReport, user=actor, action="read").filter(
        status=ExamReport.Status.DRAFT, chart__archive_id__in=archive_ids
    )
    if drafts_of is not None:
        drafts = drafts.filter(author_id=drafts_of)
    if author_id is not None:
        drafts = drafts.filter(author_id=author_id)
    if exam_code:
        drafts = drafts.filter(exam_code=exam_code)
    if since is not None:
        drafts = drafts.filter(created_at__gte=since)
    if until is not None:
        drafts = drafts.filter(created_at__lt=until)
    rows = list(drafts.order_by("created_at", "sysid")[:limit])
    names = _author_names(actor, {row.author_id for row in rows})
    result += [
        PendingReport(
            "draft",
            row.pk,
            row.code,
            row.chart_id,
            row.patient_id,
            (row.exam_name,) if row.exam_name else (),
            (row.exam_code,) if row.exam_code else (),
            row.created_at,
            row.author_id,
            names.get(row.author_id, ""),
        )
        for row in rows
    ]
    result.sort(key=lambda item: (item.since, item.sysid))
    return result[:limit]


def _author_names(actor: Any, user_ids: set[Any]) -> dict[Any, str]:
    """The professional name of each author, by the scheduling service; empty for who has no record."""
    from applications.med_scheduling.service_api import SchedulingService

    if not user_ids:
        return {}
    try:
        professionals = SchedulingService().professionals(actor=actor, active_only=False)
    except (NotFound, Forbidden):
        return {}
    names: dict[Any, str] = {}
    for professional in professionals:
        if professional.user_id in user_ids:
            names[professional.user_id] = professional.display_name
    return names


def _template_values(name: object, sections: object, exam_codes: object, phrases: object) -> dict[str, Any]:
    """The checked content of a clinic's template version (#358)."""
    from .reports import EXAM_CODES_LIMIT, PHRASES_LIMIT, TEXT_LIMIT, basic_sections

    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 120:
        raise InvalidInput({"name": [gettext("Dê um nome de até 120 caracteres.")]})
    if not isinstance(sections, dict) or set(sections) - {"technique", "findings", "conclusion"}:
        raise InvalidInput({"sections": [gettext("Informe técnica, achados e conclusão.")]})
    for key, text in sections.items():
        if not isinstance(text, str) or len(text) > TEXT_LIMIT:
            raise InvalidInput({key: [gettext("Texto longo demais.")]})
    if isinstance(exam_codes, str) or not isinstance(exam_codes, tuple | list):
        raise InvalidInput({"exam_codes": [gettext("Informe os códigos TUSS dos exames.")]})
    codes = tuple(dict.fromkeys(exam_codes))
    if len(codes) > EXAM_CODES_LIMIT or any(
        not isinstance(code, str) or not re.fullmatch(r"[0-9]{8}", code) for code in codes
    ):
        raise InvalidInput({"exam_codes": [gettext("Use até 20 códigos TUSS de 8 dígitos.")]})
    known = _exam_names(codes)
    unknown = [code for code in codes if code not in known]
    if unknown:
        raise InvalidInput({"exam_codes": [gettext("Código TUSS desconhecido: %(code)s.") % {"code": unknown[0]}]})
    if isinstance(phrases, str) or not isinstance(phrases, tuple | list):
        raise InvalidInput({"phrases": [gettext("Informe as frases prontas.")]})
    lines = [item.strip() for item in phrases if isinstance(item, str) and item.strip()]
    if len(lines) != len([item for item in phrases if not (isinstance(item, str) and not item.strip())]):
        raise InvalidInput({"phrases": [gettext("Informe as frases prontas.")]})
    if len(lines) > PHRASES_LIMIT or any(len(line) > 300 for line in lines):
        raise InvalidInput({"phrases": [gettext("Use até 40 frases de até 300 caracteres.")]})
    return {
        "name": name.strip(),
        "sections": basic_sections({key: str(text) for key, text in sections.items()}),
        "exam_codes": list(codes),
        "phrases": lines,
    }


REPORT_IMAGE_TYPES = ("image/jpeg", "image/png")


def _report_attachments(actor: Any, chart: PatientChart, attachment_ids: object) -> list[str]:
    """The chart's images a report links (#359): JPEG or PNG attached to the chart, up to 20."""
    from skeleton.service_api.files import FileService

    if isinstance(attachment_ids, str) or not isinstance(attachment_ids, tuple | list) or len(attachment_ids) > 20:
        raise InvalidInput({"attachment_ids": [gettext("Escolha até 20 imagens do prontuário.")]})
    wanted = sorted({str(as_uuid(item, field="attachment_ids")) for item in attachment_ids})
    if not wanted:
        return []
    items = FileService().list(actor=actor, table_key="med_records.patientchart", record_id=chart.pk, page_size=100)
    images = {str(item.sysid) for item in items.items if item.content_type in REPORT_IMAGE_TYPES}
    if any(item not in images for item in wanted):
        raise InvalidInput({"attachment_ids": [gettext("Escolha imagens anexadas ao prontuário.")]})
    return wanted


class RecordsService(ServiceAPI):
    """The clinical record: archives, charts, encounters, clinical lists and simple documents."""

    app_label = APP_LABEL

    # ------------------------------------------------------------------ archives

    @service_method(read_only=False, since="0.1.0")
    def setup(
        self,
        *,
        actor: Any,
        mode: str = "shared",
        name: str = "",
        member_group_ids: tuple[UUID, ...] = (),
        idempotency_key: str,
    ) -> tuple[ArchiveInfo, ...]:
        """Create the first clinical archives of the organization.

        ``mode="shared"``: one default archive of the clinic, read and written by the groups in
        ``member_group_ids``. ``mode="per_professional"``: one personal archive for each active
        professional linked to a person, owned by that person and written by nobody else.
        Autorização: a capacidade ``access.manage`` e ``create`` em med_records.archive.
        Erros: Forbidden; InvalidInput para modo desconhecido, nome inválido, mais de 20 grupos ou
        nenhum profissional vinculado; Conflict("already_set_up") com arquivos criados por outra chave.
        Efeitos: cria os arquivos (privados), dá ao papel ``member`` leitura e alteração da tabela de
        arquivos e concede leitura e alteração aos grupos. A mesma chave devolve o já criado.
        """
        from skeleton.access.policies import has_table_permission
        from skeleton.service_api.access import AccessService

        key = common.key(idempotency_key)
        if mode not in ("shared", "per_professional"):
            raise InvalidInput({"mode": [gettext("Use 'shared' ou 'per_professional'.")]})
        groups = common.group_ids(member_group_ids, "member_group_ids")
        common.require_access_manager(actor)
        if not has_table_permission(Archive, user=actor, action="create"):
            raise Forbidden()
        if mode == "shared":
            plan = [(common.deterministic_id("archive", actor, key), _name(name or gettext("Prontuário da clínica")))]
            owners = [actor.pk]
        else:
            from applications.med_scheduling.service_api import SchedulingService

            people = [item for item in SchedulingService().professionals(actor=actor) if item.user_id is not None]
            if not people:
                raise InvalidInput({"mode": [gettext("Nenhum profissional ativo vinculado a uma pessoa.")]})
            plan = [
                (common.deterministic_id(f"archive:{item.sysid}", actor, key), _name(item.display_name[:120]))
                for item in people
            ]
            owners = [item.user_id for item in people]
        existing = list(Archive.objects.filter(pk__in=[sysid for sysid, _name_ in plan]))
        if existing:
            return tuple(archive_info(row, writable=True) for row in existing)
        if Archive.objects.exists():
            raise Conflict("already_set_up")
        access = AccessService()
        for table in MEMBER_TABLES:
            access.grant_member_table_access(actor=actor, table_key=table, actions=("read", "update"))
        created = []
        for (sysid, archive_name), owner in zip(plan, owners, strict=True):
            archive = _new_archive(
                actor,
                sysid=sysid,
                name=archive_name,
                kind=Archive.Kind.SHARED if mode == "shared" else Archive.Kind.PERSONAL,
                owner_id=owner,
                is_default=mode == "shared",
            )
            if mode == "shared":
                _grant(actor, archive, groups=groups)
            created.append(archive)
        return tuple(archive_info(row, writable=True) for row in created)

    @service_method(read_only=False, since="0.1.0")
    def create_archive(
        self,
        *,
        actor: Any,
        name: str,
        kind: str = "shared",
        owner_user_id: UUID | None = None,
        writer_group_ids: tuple[UUID, ...] = (),
        writer_user_ids: tuple[UUID, ...] = (),
        idempotency_key: str,
    ) -> ArchiveInfo:
        """Create one more clinical archive, written by the groups and people informed.

        Autorização: a capacidade ``access.manage`` e ``create`` em med_records.archive.
        Erros: Forbidden; InvalidInput para nome ou tipo inválidos, dono que não é membro ativo ou
        listas longas demais.
        Efeitos: cria o arquivo privado (dono ``owner_user_id`` ou o ator) e concede leitura e
        alteração aos grupos e pessoas. A mesma chave devolve o já criado.
        """
        from skeleton.access.policies import has_table_permission
        from skeleton.service_api.organizations import OrganizationService

        key = common.key(idempotency_key)
        clean_name = _name(name)
        if kind not in Archive.Kind.values:
            raise InvalidInput({"kind": [gettext("Tipo de arquivo desconhecido.")]})
        groups = common.group_ids(writer_group_ids, "writer_group_ids")
        users = _user_ids(writer_user_ids, "writer_user_ids")
        common.require_access_manager(actor)
        if not has_table_permission(Archive, user=actor, action="create"):
            raise Forbidden()
        owner = as_uuid(owner_user_id, field="owner_user_id") if owner_user_id is not None else actor.pk
        if owner != actor.pk and not OrganizationService().is_member(actor=actor, user_id=owner):
            raise InvalidInput({"owner_user_id": [gettext("O dono precisa ser membro ativo da organização.")]})
        sysid = common.deterministic_id("archive", actor, key)
        existing = Archive.objects.filter(pk=sysid).first()
        if existing is not None:
            return archive_info(existing, writable=True)
        archive = _new_archive(actor, sysid=sysid, name=clean_name, kind=kind, owner_id=owner, is_default=False)
        _grant(actor, archive, groups=groups, users=users)
        return archive_info(archive, writable=True)

    @service_method(read_only=True, since="0.1.0")
    def archives(self, *, actor: Any) -> tuple[ArchiveInfo, ...]:
        """The clinical archives the actor reads, the default first.

        Autorização: leitura clínica de cada arquivo (#218): concessão à pessoa, a um grupo ou a um
        papel dela, ou ser dono de um arquivo pessoal. O papel de administrador da organização e ser
        dono do arquivo da clínica não abrem o conteúdo clínico.
        Erros: nenhum além do contrato.
        Efeitos: nenhum.
        """

        def load() -> tuple[ArchiveInfo, ...]:
            readable = common.clinical_archive_ids(actor)
            rows = Archive.objects.filter(pk__in=readable).order_by("-is_default", "name", "sysid")
            writable = _writable_ids(actor, Archive)
            return tuple(archive_info(row, writable=row.pk in writable) for row in rows[:200])

        return request_memo("med_records.archives", actor.pk, load)

    @service_method(read_only=True, since="0.5.0")
    def reading(self, *, actor: Any) -> RecordsReading:
        """What the records app is to the actor (#218): whether it reads, may ask to read or manages.

        Only presentation: the menu, the entry page and the clinic setup list use it to show each
        profile what it uses; every page and method keeps authorizing on its own.
        Autorização: vínculo ativo do ator.
        Erros: nenhum além do contrato.
        Efeitos: nenhum.
        """
        return request_memo("med_records.reading", actor.pk, lambda: _reading(actor))

    @service_method(read_only=True, since="0.5.0")
    def managed_archives(self, *, actor: Any) -> tuple[ArchiveInfo, ...]:
        """Every clinical archive of the organization, for whom manages who reads them (#218, #219).

        Only the archive (name, kind, default): no chart, no clinical content. ``writable`` says
        whether the actor changes the archive itself (its name, its own lab catalog), by the
        container's rule; writing the charts is ``archives``.
        Autorização: a capacidade ``access.manage``.
        Erros: Forbidden sem a capacidade.
        Efeitos: nenhum.
        """
        from django.core.exceptions import PermissionDenied

        common.require_access_manager(actor)
        rows = common.authorized(Archive, user=actor, action="read").order_by("-is_default", "name", "sysid")
        try:
            writable = set(common.authorized(Archive, user=actor, action="update").values_list("pk", flat=True))
        except PermissionDenied:
            writable = set()
        return tuple(archive_info(row, writable=row.pk in writable) for row in rows[:200])

    @service_method(read_only=False, since="0.5.0")
    def rename_archive(self, *, actor: Any, archive_id: UUID, name: str, expected_revision: int) -> ArchiveInfo:
        """Rename a clinical archive, with CAS (#219): the page of the archives that exist.

        Only the archive's name, never a chart; the access stays as it is.
        Autorização: a capacidade ``access.manage`` e alteração do arquivo.
        Erros: Forbidden; NotFound para arquivo inexistente, de outra organização ou ilegível;
        InvalidInput para nome vazio ou com mais de 120 caracteres; Conflict("stale_revision").
        Efeitos: grava o nome novo (auditado pelo núcleo); o mesmo nome não muda nada.
        """
        clean = _name(name)
        common.require_access_manager(actor)
        archive = _archive(actor, archive_id, write=True)
        common.check_revision(archive, expected_revision)
        common.apply_changes(archive, {"name": clean})
        return archive_info(archive, writable=True)

    # ------------------------------------------------------------------ charts

    @service_method(read_only=False, since="0.1.0")
    def open_chart(
        self, *, actor: Any, patient_id: UUID, archive_id: UUID | None = None, idempotency_key: str | None = None
    ) -> ChartInfo:
        """The chart of the patient in the archive, created on first use (get or create).

        Without ``archive_id``, the default archive the actor writes (or the only one).
        Autorização: alteração no arquivo e leitura do paciente.
        Erros: NotFound para paciente ou arquivo ilegíveis; Forbidden sem alteração no arquivo;
        InvalidInput quando o ator altera vários arquivos e nenhum é o padrão.
        Efeitos: cria o prontuário uma vez; repetir devolve o mesmo.
        """
        from django.db import IntegrityError, transaction

        if idempotency_key is not None:
            common.key(idempotency_key)
        patient = _readable_patient(actor, patient_id)
        archive = (
            _archive(actor, archive_id, write=True) if archive_id is not None else _default_writable_archive(actor)
        )
        common.require_parent(PatientChart, archive, user=actor, action="create")
        existing = PatientChart.objects.filter(archive=archive, patient_id=patient.sysid).first()
        if existing is not None:
            return chart_info(
                existing, writable=True, can_read_access_log=existing.archive_id in _trail_archive_ids(actor)
            )
        chart = PatientChart(
            organization_id=archive.organization_id,
            archive=archive,
            patient_id=patient.sysid,
            opened_at=timezone.now(),
        )
        try:
            with transaction.atomic():
                chart.save()
        except IntegrityError:
            chart = PatientChart.objects.get(archive=archive, patient_id=patient.sysid)
        return chart_info(chart, writable=True, can_read_access_log=chart.archive_id in _trail_archive_ids(actor))

    @service_method(read_only=True, since="0.1.0")
    def chart(self, *, actor: Any, chart_id: UUID) -> ChartInfo:
        """One chart, without clinical content.

        ``can_read_access_log`` diz se o ator lê a trilha do prontuário (#202), a mesma regra de
        ``access_log``: a página mostra o link só a quem ele abre.
        Autorização: leitura do arquivo.
        Erros: NotFound para prontuário inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        row = _chart(actor, chart_id)
        return chart_info(
            row,
            writable=row.archive_id in _writable_ids(actor, Archive),
            can_read_access_log=row.archive_id in _trail_archive_ids(actor),
        )

    @service_method(read_only=True, since="0.1.0")
    def charts_for_patient(self, *, actor: Any, patient_id: UUID) -> tuple[ChartInfo, ...]:
        """The charts of a patient in the archives the actor reads.

        Cada um diz se o ator lê a trilha dele (``can_read_access_log``, #202).
        Autorização: leitura de cada arquivo; o paciente não é conferido (sem arquivo legível, vazio).
        Erros: InvalidInput para identificador inválido.
        Efeitos: nenhum. Lido uma vez por requisição (#364): a aba e as contribuições das apps
        perguntam de novo.
        """

        pk = as_uuid(patient_id, field="patient_id")

        def load() -> tuple[ChartInfo, ...]:
            rows = list(
                common.authorized(PatientChart, user=actor, action="read")
                .filter(patient_id=pk)
                .order_by("opened_at")[:50]
            )
            common.keep_readable_rows(PatientChart, rows)  # The tab reads each of them again by its id.
            writable, trails = _writable_ids(actor, Archive), _trail_archive_ids(actor)
            return tuple(
                chart_info(row, writable=row.archive_id in writable, can_read_access_log=row.archive_id in trails)
                for row in rows
            )

        return request_memo("med_records.charts_for_patient", pk, load)

    @service_method(read_only=True, since="0.12.0")
    def charted_patients(self, *, actor: Any, patient_ids: tuple[UUID, ...]) -> tuple[UUID, ...]:
        """Which of up to 200 patients have a chart in an archive the actor reads clinically (#315).

        In the order asked, without repetition; nothing of the chart's content. The global search
        uses it to say "this patient has a chart you read" without opening one (no access trail).
        Autorização: leitura clínica de cada arquivo (#218); o paciente não é conferido.
        Erros: InvalidInput para mais de 200 identificadores ou identificador inválido.
        Efeitos: nenhum.
        """
        if not isinstance(patient_ids, tuple) or len(patient_ids) > 200:
            raise InvalidInput({"patient_ids": [gettext("Informe até 200 pacientes.")]})
        wanted = [as_uuid(item, field="patient_ids") for item in patient_ids]
        if not wanted:
            return ()
        found = set(
            common.authorized(PatientChart, user=actor, action="read")
            .filter(patient_id__in=wanted)
            .values_list("patient_id", flat=True)
        )
        return tuple(pk for pk in dict.fromkeys(wanted) if pk in found)

    @service_method(read_only=True, since="0.20.0")
    def own_open_encounters(self, *, actor: Any, patient_ids: tuple[UUID, ...]) -> tuple[OpenEncounterInfo, ...]:
        """Open draft encounters of the actor for up to 20 patients (#394), without reading clinical content.

        Returns only patients for whom ``actor`` has an unsigned encounter in an archive they read
        clinically, in the order asked: ``"ready_to_sign"`` when at least one section has content,
        otherwise ``"draft"``. Never reads clinical text, never includes another professional's
        drafts and writes nothing to the access trail.
        Autorização: leitura clínica de cada arquivo (#218) e autoria do próprio ator.
        Erros: InvalidInput para mais de 20 pacientes ou identificador inválido.
        Efeitos: nenhum (sem trilha de leitura).
        """
        from django.db.models import Exists, OuterRef, Q

        if not isinstance(patient_ids, tuple) or len(patient_ids) > 20:
            raise InvalidInput({"patient_ids": [gettext("Informe até 20 pacientes.")]})
        wanted = tuple(dict.fromkeys(as_uuid(item, field="patient_ids") for item in patient_ids))
        if not wanted:
            return ()
        actor_pk = getattr(actor, "pk", None)

        def load() -> tuple[OpenEncounterInfo, ...]:
            if actor_pk is None or not common.clinical_archive_ids(actor, "read"):
                return ()
            filled = EncounterSection.objects.filter(encounter_id=OuterRef("pk")).filter(~Q(data={}) | ~Q(text=""))
            rows = (
                common.authorized(Encounter, user=actor, action="read")
                .filter(author_id=actor_pk, sealed_at__isnull=True, patient_id__in=wanted)
                .annotate(ready_to_sign=Exists(filled))
                .values_list("patient_id", "ready_to_sign")
            )
            states: dict[UUID, str] = {}
            for patient_id, ready_to_sign in rows:
                if ready_to_sign:
                    states[patient_id] = "ready_to_sign"
                else:
                    states.setdefault(patient_id, "draft")
            return tuple(OpenEncounterInfo(pk, state) for pk, state in states.items())

        batch = request_memo("med_records.own_open_encounters", (frozenset(wanted), actor_pk), load)
        by_patient = {info.patient_id: info for info in batch}
        return tuple(by_patient[pk] for pk in wanted if pk in by_patient)

    # ------------------------------------------------------------------ encounters

    @service_method(read_only=False, since="0.1.0")
    def start_encounter(
        self,
        *,
        actor: Any,
        chart_id: UUID,
        kind: str | None = None,
        occurred_at: datetime | None = None,
        appointment_id: UUID | None = None,
        template_id: UUID | None = None,
        idempotency_key: str,
    ) -> EncounterInfo:
        """Start a draft encounter written by the actor; with an arrived appointment, start the attendance.

        ``kind`` ``None`` (#199) is the kind of the appointment's kind, by its code and name
        ("Retorno" a return, "Avaliação nutricional" an assessment, "Procedimento" a procedure), and
        a consultation without an appointment or with a kind no word names. The draft takes the
        name and council of the actor's professional record (``my_professional`` of the agenda), as
        lists show the author; the signature photographs them again.
        Autorização: alteração no arquivo do prontuário; com ``appointment_id``, leitura da consulta.
        Erros: NotFound para prontuário ou consulta ilegíveis; Forbidden sem alteração no arquivo;
        InvalidInput para tipo desconhecido (o adendo nasce por ``add_addendum``), data futura,
        consulta de outro paciente ou modelo que não é de atendimento.
        Efeitos: cria o rascunho com o código da sequência (e as seções do modelo) e atualiza o
        último registro do prontuário; com a consulta em "chegou", tenta iniciá-la na agenda (recusa da agenda não
        impede o rascunho). A mesma chave devolve o mesmo rascunho.
        """
        key = common.key(idempotency_key)
        if kind is not None and (kind not in Encounter.Kind.values or kind == Encounter.Kind.ADDENDUM):
            raise InvalidInput({"kind": [gettext("Tipo de atendimento desconhecido.")]})
        when = _occurred(occurred_at)
        sysid = common.deterministic_id("encounter", actor, key)
        existing = Encounter.objects.filter(pk=sysid).first()
        if existing is not None:
            return _encounter_info(actor, existing)
        chart = _chart(actor, chart_id, write=True)
        template = _template(actor, template_id) if template_id is not None else None
        appointment = None
        if appointment_id is not None:
            from applications.med_scheduling.service_api import SchedulingService

            scheduling = SchedulingService()
            appointment = scheduling.appointment(
                actor=actor, appointment_id=as_uuid(appointment_id, field="appointment_id")
            ).appointment
            if appointment.patient_id != chart.patient_id:
                raise InvalidInput({"appointment_id": [gettext("A consulta é de outro paciente.")]})
            if kind is None:
                kind = _kind_of_appointment(actor, appointment)
        encounter = _new_encounter(
            actor,
            chart,
            kind=kind or Encounter.Kind.CONSULTATION,
            occurred_at=when,
            sysid=sysid,
            appointment_id=appointment.sysid if appointment else None,
            **_author_of_draft(actor),
        )
        if template is not None:
            _apply_template(actor, encounter, template)
        if appointment is not None and appointment.status == "arrived":
            try:
                scheduling.start(actor=actor, appointment_id=appointment.sysid, expected_revision=appointment.revision)
            except (Forbidden, Conflict):
                pass
        return _encounter_info(actor, encounter)

    @service_method(read_only=True, since="0.5.0")
    def appointment_drafts(self, *, actor: Any, appointment_id: UUID) -> AppointmentDrafts:
        """How many drafts the appointment has, and the actor's own, for the agenda's screens (#199).

        The count is a state, never content: it is authorized by reading the appointment through the
        agenda, so the reception, which reads no clinical archive, learns only that a draft is open
        ("Concluir a consulta" warns about it). ``own_id`` is the actor's own draft, the one "Atender"
        resumes. Nothing of the encounter is read, so nothing goes to the trail.
        Autorização: leitura da consulta (pela agenda).
        Erros: NotFound para consulta inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        from applications.med_scheduling.service_api import SchedulingService

        appointment = (
            SchedulingService()
            .appointment(actor=actor, appointment_id=as_uuid(appointment_id, field="appointment_id"))
            .appointment
        )
        # The organization's manager, after the appointment was read: a count of drafts, no row leaves.
        drafts = Encounter.objects.filter(appointment_id=appointment.sysid, sealed_at__isnull=True).exclude(
            kind=Encounter.Kind.ADDENDUM
        )
        count = drafts.count()
        own = drafts.filter(author_id=actor.pk).order_by("created_at", "sysid").values_list("pk", flat=True).first()
        return AppointmentDrafts(appointment.sysid, count, own if count else None)

    @service_method(read_only=True, since="0.1.0")
    def encounter(self, *, actor: Any, encounter_id: UUID) -> EncounterInfo:
        """One encounter with its sections and signed addenda; the read is recorded in the trail.

        Rascunhos aparecem a todos os leitores do arquivo, marcados como não assinados.
        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound para atendimento inexistente, de outra organização ou ilegível.
        Efeitos: registra a leitura na trilha do prontuário.
        """
        from .trail import record_access

        encounter = _encounter(actor, encounter_id)
        record_access(actor, encounter.chart, "view_encounter", encounter)
        return _encounter_info(actor, encounter)

    @service_method(read_only=True, since="0.32.0")
    def previous_encounter(self, *, actor: Any, encounter_id: UUID) -> EncounterInfo | None:
        """The last signed encounter of the chart before this one, with its sections (#464); ``None`` for the first.

        O que o editor mostra ao lado do rascunho ("Última consulta"). Um adendo não conta: ele vem nos
        ``addenda`` do atendimento que corrige.
        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound para atendimento inexistente, de outra organização ou ilegível.
        Efeitos: registra a leitura do atendimento anterior na trilha do prontuário.
        """
        from .trail import record_access

        encounter = _encounter(actor, encounter_id)
        previous = (
            common.authorized(Encounter, user=actor, action="read")
            .filter(chart_id=encounter.chart_id, sealed_at__isnull=False, occurred_at__lte=encounter.occurred_at)
            .exclude(kind=Encounter.Kind.ADDENDUM)
            .exclude(pk=encounter.pk)
            .select_related("chart")
            .order_by("-occurred_at", "-sysid")
            .first()
        )
        if previous is None:
            return None
        record_access(actor, previous.chart, "view_encounter", previous)
        return _encounter_info(actor, previous)

    @service_method(read_only=True, since="0.1.0")
    def encounters(
        self, *, actor: Any, chart_id: UUID, cursor: str | None = None, page_size: int = 50
    ) -> Page[EncounterHeader]:
        """Headers of the chart's encounters, newest first, without clinical content.

        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound para prontuário ilegível; InvalidInput para cursor ou tamanho inválidos.
        Efeitos: nenhum.
        """

        chart = _chart(actor, chart_id)
        rows = (
            common.authorized(Encounter, user=actor, action="read")
            .filter(chart=chart)
            .order_by("-occurred_at", "-sysid")
        )
        return paginate(
            rows, convert=encounter_header, cursor=cursor, page_size=page_size, key=("-occurred_at", "-sysid")
        )

    @service_method(read_only=True, since="0.2.0")
    def encounter_history(
        self, *, actor: Any, chart_id: UUID, cursor: str | None = None, page_size: int = 50
    ) -> Page[EncounterLine]:
        """The chart's encounters, newest first, each with its section types and chief complaint.

        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound para prontuário ilegível; InvalidInput para cursor ou tamanho inválidos.
        Efeitos: registra a leitura do prontuário na trilha (a queixa principal é conteúdo clínico).
        """

        from .trail import record_access

        chart = _chart(actor, chart_id)
        rows = (
            common.authorized(Encounter, user=actor, action="read")
            .filter(chart=chart)
            .order_by("-occurred_at", "-sysid")
        )
        page = paginate(
            rows, convert=lambda row: row, cursor=cursor, page_size=page_size, key=("-occurred_at", "-sysid")
        )
        record_access(actor, chart, "view_chart")
        sections: dict[UUID, list[EncounterSection]] = {}
        found = common.authorized(EncounterSection, user=actor, action="read").filter(
            encounter_id__in=[row.pk for row in page.items]
        )
        for section in found.order_by("position", "section_type", "sysid"):
            sections.setdefault(section.encounter_id, []).append(section)
        lines = []
        for row in page.items:
            own = sections.get(row.pk, [])
            reason = next(
                (
                    str(item.data.get("chief_complaint") or "").strip()
                    for item in own
                    if item.section_type == "med_records.anamnesis" and isinstance(item.data, dict)
                ),
                "",
            )
            if len(reason) > REASON_LENGTH:
                reason = reason[: REASON_LENGTH - 1].rstrip() + "…"
            types = tuple(dict.fromkeys(item.section_type for item in own))
            lines.append(EncounterLine(encounter_header(row), types, reason))
        return Page(tuple(lines), page.next_cursor, page.page_size)

    @service_method(read_only=True, since="0.13.0")
    def encounter_timeline(
        self, *, actor: Any, chart_id: UUID, cursor: str | None = None, page_size: int = 20
    ) -> Page[EncounterInfo]:
        """The chart's encounters with their sections, newest first, a page at a time (#354).

        A linha do tempo da aba Prontuário: o conteúdo de cada atendimento da página vem numa leitura
        só (uma consulta para as seções e outra para os adendos, nenhuma por atendimento). Rascunhos
        aparecem a todos os leitores do arquivo, como em ``encounter``; o consumo de itens não vem.
        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound para prontuário ilegível; InvalidInput para cursor inválido ou tamanho fora de 1 a 20.
        Efeitos: registra na trilha a leitura do prontuário e a de cada atendimento da página, como a
        página do atendimento.
        """
        from .trail import record_access, record_accesses

        if isinstance(page_size, bool) or not isinstance(page_size, int) or not 1 <= page_size <= 20:
            raise InvalidInput({"page_size": [gettext("Use de 1 a 20 atendimentos por página.")]})
        chart = _chart(actor, chart_id)
        # One authorized queryset for the page and its addenda (#372): building one costs more than its query.
        readable = common.authorized(Encounter, user=actor, action="read")
        rows = readable.filter(chart=chart).order_by("-occurred_at", "-sysid")
        page = paginate(
            rows, convert=lambda row: row, cursor=cursor, page_size=page_size, key=("-occurred_at", "-sysid")
        )
        ids = [row.pk for row in page.items]
        sections: dict[UUID, list[SectionInfo]] = {}
        addenda: dict[UUID, list[EncounterHeader]] = {}
        if ids:  # An empty page has no sections nor addenda to read.
            found = common.authorized(EncounterSection, user=actor, action="read").filter(encounter_id__in=ids)
            for section in found.order_by("position", "section_type", "sysid"):
                sections.setdefault(section.encounter_id, []).append(section_info(section))
            if cursor is None and page.next_cursor is None:
                # The page is the whole chart, and an addendum is of the chart of what it amends (#464).
                later = [row for row in page.items if row.amends_id and row.sealed_at is not None]
                later.sort(key=lambda row: (row.sealed_at, str(row.pk)))
            else:
                later = list(readable.filter(amends_id__in=ids, sealed_at__isnull=False).order_by("sealed_at", "sysid"))
            for row in later:
                addenda.setdefault(row.amends_id, []).append(encounter_header(row))
        writable = chart.archive_id in _writable_ids(actor, Archive)
        record_access(actor, chart, "view_chart")
        record_accesses(actor, chart, "view_encounter", list(page.items))
        items = []
        for row in page.items:
            items.append(
                EncounterInfo(
                    encounter_header(row),
                    tuple(sections.get(row.pk, ())),
                    tuple(addenda.get(row.pk, ())),
                    writable and row.sealed_at is None and row.author_id == actor.pk,
                )
            )
        return Page(tuple(items), page.next_cursor, page.page_size)

    @service_method(read_only=True, since="0.2.0")
    def my_drafts(self, *, actor: Any, chart_id: UUID | None = None, limit: int = 50) -> tuple[DraftInfo, ...]:
        """The actor's own drafts (encounters and documents), latest change first; with ``chart_id``, that chart's.

        Autorização: leitura do arquivo de cada rascunho, e só os do próprio ator: o rascunho de
        outro profissional nunca aparece, nem a quem lê o mesmo arquivo.
        Erros: NotFound para prontuário ilegível; InvalidInput para ``limit`` fora de 1 a 100.
        Efeitos: nenhum (sem conteúdo clínico).
        """

        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise InvalidInput({"limit": [gettext("Informe um limite de 1 a 100.")]})
        chart = _chart(actor, chart_id) if chart_id is not None else None
        # Every page counts them in the menu (#460): one read of the request serves the count and the chart.
        drafts = request_memo("med_records.own_drafts", actor.pk, lambda: _own_drafts(actor))
        if chart is not None:
            if len(drafts) < MAX_OWN_DRAFTS:
                drafts = tuple(item for item in drafts if item.chart_id == chart.pk)
            else:  # There may be more than the ones read: ask for the chart's.
                drafts = _own_drafts(actor, chart)
        return drafts[:limit]

    @service_method(read_only=False, since="0.1.0")
    def save_section(
        self,
        *,
        actor: Any,
        encounter_id: UUID,
        section_type: str,
        data: tuple[tuple[str, Any], ...] = (),
        text: str = "",
        position: int = 0,
        expected_revision: int,
    ) -> EncounterInfo:
        """Write one section of the actor's draft (the section at ``section_type`` and ``position``).

        ``data`` are ``(field, value)`` pairs, validated by the section type (the latest version).
        Autorização: alteração no arquivo; só o autor do rascunho.
        Erros: NotFound; Forbidden para quem não é o autor; InvalidInput para tipo desconhecido ou
        campo inválido (citado pelo nome); Conflict("signed") ou Conflict("stale_revision").
        Efeitos: grava a seção, sobe a revisão do atendimento e o último registro do prontuário. Na
        antropometria (``med_records.anthropometry``, #200), a altura abaixo de 10 é em metros e é
        gravada em centímetros, e o IMC (``bmi``, uma casa, por ``Decimal``) é calculado aqui e
        gravado com a seção, que o selo cobre; um ``bmi`` enviado em ``data`` é ignorado.
        """

        from .extension import SECTION_TYPES, active_section_types
        from .sections import validate_section

        if type(position) is not int or not 0 <= position <= 50:
            raise InvalidInput({"position": [gettext("Use uma posição de 0 a 50.")]})
        values = common.changes_dict(tuple(data)) if data else {}
        kind = SECTION_TYPES.get(section_type) if isinstance(section_type, str) else None
        if kind is None or kind not in active_section_types(actor):
            raise InvalidInput({"section_type": [gettext("Tipo de seção desconhecido.")]})
        clean, clean_text = validate_section(kind, values, text)
        encounter = _own_draft(actor, encounter_id, expected_revision)
        row = EncounterSection.objects.filter(encounter=encounter, section_type=kind.code, position=position).first()
        if row is None:
            common.require_parent(EncounterSection, encounter, user=actor, action="create")
            row = EncounterSection(
                organization_id=encounter.organization_id,
                encounter=encounter,
                section_type=kind.code,
                position=position,
            )
        row.type_version = kind.version
        row.data = clean
        row.text = clean_text
        row.save()
        _touch(encounter)
        return _encounter_info(actor, encounter)

    @service_method(read_only=False, since="0.1.0")
    def remove_section(
        self, *, actor: Any, encounter_id: UUID, section_id: UUID, expected_revision: int
    ) -> EncounterInfo:
        """Remove one section of the actor's draft.

        Autorização: alteração no arquivo; só o autor do rascunho.
        Erros: NotFound; Forbidden; Conflict("signed") ou Conflict("stale_revision").
        Efeitos: exclusão lógica da seção e nova revisão do atendimento.
        """
        encounter = _own_draft(actor, encounter_id, expected_revision)
        row = EncounterSection.objects.filter(encounter=encounter, pk=as_uuid(section_id, field="section_id")).first()
        if row is None:
            raise NotFound()
        row.delete()
        _touch(encounter)
        return _encounter_info(actor, encounter)

    @service_method(read_only=True, since="0.2.0")
    def consumable_items(self, *, actor: Any, encounter_id: UUID) -> tuple[ConsumableOption, ...]:
        """The items the providers of active apps offer the actor to record in the encounter.

        Empty when no active app provides items or the encounter is signed. A provider that fails
        offers nothing (logged by code and error type).
        Autorização: leitura do arquivo do atendimento; cada provedor autoriza o que oferece.
        Erros: NotFound para atendimento inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        encounter = _encounter(actor, encounter_id)
        if encounter.sealed_at is not None:
            return ()
        return tuple(
            ConsumableOption(code, item.ref, str(item.label), item.unit)
            for code, items in sorted(_offers(actor).items())
            for item in items.values()
        )

    @service_method(read_only=False, since="0.2.0")
    def add_consumption(
        self, *, actor: Any, encounter_id: UUID, item: ConsumptionInput, expected_revision: int
    ) -> EncounterInfo:
        """Record an item consumed in the actor's draft: one an active provider offers the actor.

        The encounter keeps a photograph of the item (reference, label, unit) with the quantity and
        the lot; the signature seals it and publishes ``med_records.items_consumed``.
        Autorização: alteração no arquivo; só o autor do rascunho; o provedor oferece o item ao ator.
        Erros: NotFound; Forbidden para quem não é o autor; InvalidInput para provedor ou item não
        oferecido, quantidade fora de 0 a 99999 com até três casas ou lote acima de 40 caracteres;
        Conflict("signed") ou Conflict("stale_revision").
        Efeitos: grava o item e sobe a revisão do atendimento.
        """

        if not isinstance(item, ConsumptionInput):
            raise InvalidInput({"item": [gettext("Informe o item consumido.")]})
        quantity = _clean_quantity(item.quantity)
        lot = str(item.lot or "").strip()
        if len(lot) > 40:
            raise InvalidInput({"lot": [gettext("Use até 40 caracteres.")]})
        offered = _offers(actor).get(str(item.provider), {}).get(str(item.item_ref))
        if offered is None:
            raise InvalidInput({"item_ref": [gettext("Item não oferecido.")]})
        encounter = _own_draft(actor, encounter_id, expected_revision)
        common.require_parent(EncounterConsumption, encounter, user=actor, action="create")
        EncounterConsumption(
            organization_id=encounter.organization_id,
            encounter=encounter,
            provider=str(item.provider),
            item_ref=offered.ref,
            item_label=str(offered.label)[:200],
            unit=offered.unit,
            quantity=quantity,
            lot=lot,
        ).save()
        _touch(encounter)
        return _encounter_info(actor, encounter)

    @service_method(read_only=True, since="0.25.0", allow_system=True)
    def consumption_notice(self, *, actor: Any, consumption_id: UUID) -> ConsumptionNotice:
        """For the consumer of ``items_consumed`` of an app (#433): the encounter, the professional and the time.

        The equipment app counts the use of a device by who saw the patient, say. The professional
        is the one of the encounter's appointment, read from the scheduling app in the system.
        Autorização: só em ``system_context`` (``actor=None``), com o item na organização do contexto.
        Erros: Forbidden com um ator; NotFound para item inexistente ou de outra organização.
        Efeitos: nenhum.
        """
        if actor is not None:
            raise Forbidden(gettext("Operação só para tarefas do sistema."))
        row = (
            EncounterConsumption.objects.select_related("encounter")
            .filter(pk=as_uuid(consumption_id, field="consumption_id"))
            .first()
        )
        if row is None:
            raise NotFound()
        encounter = row.encounter
        professional = None
        if encounter.appointment_id is not None:
            from applications.med_scheduling.service_api import SchedulingService

            try:
                notice = SchedulingService().appointment_notice(actor=None, appointment_id=encounter.appointment_id)
            except NotFound:
                notice = None
            professional = notice.professional_id if notice is not None else None
        return ConsumptionNotice(
            row.pk,
            encounter.pk,
            encounter.appointment_id,
            professional,
            encounter.author_id,
            as_utc(encounter.occurred_at),
            row.provider,
            row.item_ref,
            _quantity_text(row.quantity),
            row.lot,
        )

    @service_method(read_only=False, since="0.2.0")
    def remove_consumption(
        self, *, actor: Any, encounter_id: UUID, consumption_id: UUID, expected_revision: int
    ) -> EncounterInfo:
        """Remove an item recorded in the actor's draft.

        Autorização: alteração no arquivo; só o autor do rascunho.
        Erros: NotFound; Forbidden; Conflict("signed") ou Conflict("stale_revision").
        Efeitos: exclusão lógica do item e nova revisão do atendimento.
        """
        encounter = _own_draft(actor, encounter_id, expected_revision)
        row = EncounterConsumption.objects.filter(
            encounter=encounter, pk=as_uuid(consumption_id, field="consumption_id")
        ).first()
        if row is None:
            raise NotFound()
        row.delete()
        _touch(encounter)
        return _encounter_info(actor, encounter)

    @service_method(read_only=False, since="0.1.0")
    def discard_draft(self, *, actor: Any, encounter_id: UUID, expected_revision: int) -> None:
        """Discard the actor's draft encounter with its sections.

        Autorização: alteração no arquivo; só o autor do rascunho.
        Erros: NotFound; Forbidden; Conflict("signed") para atendimento assinado; Conflict("stale_revision").
        Efeitos: exclusão lógica das seções e do atendimento.
        """
        encounter = _own_draft(actor, encounter_id, expected_revision)
        for row in EncounterSection.objects.filter(encounter=encounter):
            row.delete()
        encounter.delete()

    # ------------------------------------------------------------------ signing

    @service_method(read_only=False, since="0.1.0")
    def sign_encounter(self, *, actor: Any, encounter_id: UUID, expected_revision: int) -> EncounterInfo:
        """Sign the actor's draft: photograph the author, seal it and publish ``encounter_signed``.

        Sem assinatura digital ICP-Brasil: o selo é o resumo SHA-256 do conteúdo, que nunca mais muda.
        Com a consulta vinculada em atendimento, tenta concluí-la na agenda; a recusa da agenda não
        desfaz a assinatura (``appointment_completed`` diz o que aconteceu).
        Autorização: alteração no arquivo; só o autor do rascunho.
        Erros: NotFound; Forbidden; Conflict("empty") sem seção com conteúdo;
        Conflict("professional_required") sem ficha de profissional com conselho na agenda;
        Conflict("signed") ou Conflict("stale_revision").
        Efeitos: grava nome e conselho do autor, sela o atendimento com as seções e os itens
        consumidos, publica ``encounter_signed`` e um ``items_consumed`` por item.
        """
        from applications.med_scheduling.service_api import SchedulingService
        from skeleton.records.sealing import seal_record
        from skeleton.service_api.events import EventService

        encounter = _own_draft(actor, encounter_id, expected_revision)
        rows = list(EncounterSection.objects.filter(encounter=encounter))
        if not any(row.data or row.text.strip() for row in rows):
            raise Conflict("empty", gettext("O atendimento não tem nenhuma seção preenchida."))
        scheduling = SchedulingService()
        professional = scheduling.my_professional(actor=actor)
        if professional is None or not professional.council_label:
            raise Conflict("professional_required", gettext("Só um profissional com conselho cadastrado assina."))
        encounter.author_name = professional.display_name
        encounter.author_council = professional.council_label
        encounter.save(update_fields={"author_name", "author_council"})
        current = Encounter.objects.get(pk=encounter.pk)
        sealed = seal_record(current, user=actor, expected_revision=current.revision, extra=seal_extra(current))
        EventService().publish(
            actor=actor,
            event_type="med_records.encounter_signed",
            record_id=sealed.pk,
            data=(
                ("code", sealed.code),
                ("chart", str(sealed.chart_id)),
                ("patient", str(sealed.patient_id)),
                ("kind", sealed.kind),
                ("occurred_at", as_utc(sealed.occurred_at).isoformat()),
                ("seal_digest", sealed.seal_digest),
            ),
        )
        for item in EncounterConsumption.objects.filter(encounter=sealed).order_by("created_at", "sysid"):
            # The reference of the item, never its label nor the patient: the label may say why they came.
            EventService().publish(
                actor=actor,
                event_type="med_records.items_consumed",
                record_id=item.pk,
                data=(
                    ("encounter", str(sealed.pk)),
                    ("provider", item.provider),
                    ("item_ref", item.item_ref),
                    ("quantity", _quantity_text(item.quantity)),
                    ("lot", item.lot),
                ),
            )
        completed = False
        if sealed.appointment_id is not None:
            try:
                appointment = scheduling.appointment(actor=actor, appointment_id=sealed.appointment_id).appointment
                if appointment.status == "in_progress":
                    scheduling.complete(
                        actor=actor, appointment_id=appointment.sysid, expected_revision=appointment.revision
                    )
                    completed = True
            except (Forbidden, Conflict, NotFound):
                completed = False
        info = _encounter_info(actor, sealed)
        return EncounterInfo(info.header, info.sections, info.addenda, info.writable, completed, info.consumption)

    @service_method(read_only=False, since="0.1.0")
    def add_addendum(self, *, actor: Any, encounter_id: UUID, text: str, idempotency_key: str) -> EncounterInfo:
        """Start a draft addendum (free text) to a signed encounter; it is signed by ``sign_encounter``.

        Qualquer profissional que altera o arquivo pode acrescentar um adendo; o original nunca muda.
        Autorização: alteração no arquivo do atendimento.
        Erros: NotFound; Forbidden; Conflict("not_signed") para atendimento não assinado ou que já
        é um adendo; InvalidInput para texto vazio ou longo demais.
        Efeitos: cria o rascunho do adendo com uma seção de texto livre.
        """
        from .sections import FREE_TEXT_LIMIT

        key = common.key(idempotency_key)
        if not isinstance(text, str) or not text.strip() or len(text) > FREE_TEXT_LIMIT:
            raise InvalidInput({"text": [gettext("Escreva o texto do adendo.")]})
        sysid = common.deterministic_id("addendum", actor, key)
        existing = Encounter.objects.filter(pk=sysid).first()
        if existing is not None:
            return _encounter_info(actor, existing)
        original = _encounter(actor, encounter_id, write=True)
        if original.sealed_at is None or original.kind == Encounter.Kind.ADDENDUM:
            raise Conflict("not_signed", gettext("Só um atendimento assinado recebe adendo."))
        addendum = _new_encounter(
            actor,
            original.chart,
            kind=Encounter.Kind.ADDENDUM,
            occurred_at=timezone.now(),
            sysid=sysid,
            amends=original,
        )
        EncounterSection(
            organization_id=addendum.organization_id,
            encounter=addendum,
            section_type="med_records.free_text",
            text=text,
        ).save()
        _touch(addendum)
        return _encounter_info(actor, addendum)

    @service_method(read_only=True, since="0.1.0")
    def verify_encounter(self, *, actor: Any, encounter_id: UUID) -> SealCheck:
        """Recompute the seal of an encounter from the stored content and its sections.

        Autorização: leitura do arquivo do atendimento.
        Erros: NotFound para atendimento inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        from skeleton.records.sealing import verify_seal

        encounter = _encounter(actor, encounter_id)
        valid = encounter.sealed_at is not None and verify_seal(encounter, extra=seal_extra(encounter))
        return SealCheck(
            encounter.pk,
            encounter.sealed_at is not None,
            valid,
            encounter.seal_digest,
            as_utc(encounter.sealed_at) if encounter.sealed_at else None,
        )

    # ------------------------------------------------------------------ clinical lists

    @service_method(read_only=True, since="0.1.0")
    def allergies(self, *, actor: Any, chart_id: UUID) -> tuple[AllergyInfo, ...]:
        """The allergies of the chart, active first, severe before the others.

        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound para prontuário ilegível.
        Efeitos: registra a leitura na trilha do prontuário.
        """
        from .trail import record_access

        chart = _chart(actor, chart_id)
        record_access(actor, chart, "view_chart")
        return tuple(allergy_info(row) for row in _allergy_rows(actor, chart))

    @service_method(read_only=False, since="0.1.0")
    def add_allergy(
        self,
        *,
        actor: Any,
        chart_id: UUID,
        substance: str,
        category: str = "other",
        reaction: str = "",
        severity: str = "unknown",
        noted_on: date | None = None,
        idempotency_key: str,
    ) -> AllergyInfo:
        """Record an allergy on the chart.

        Autorização: alteração no arquivo do prontuário.
        Erros: NotFound; Forbidden; InvalidInput com o nome do campo.
        Efeitos: grava a alergia (substância e reação são dado de saúde) e o último registro do prontuário.
        A mesma chave devolve a já gravada.
        """

        from .services import clean_allergy

        key = common.key(idempotency_key)
        values = clean_allergy(
            {
                "substance": substance,
                "category": category,
                "reaction": reaction,
                "severity": severity,
                "noted_on": noted_on,
            },
            partial=False,
        )
        sysid = common.deterministic_id("allergy", actor, key)
        existing = Allergy.objects.filter(pk=sysid).first()
        if existing is not None:
            return allergy_info(existing)
        chart = _chart(actor, chart_id, write=True)
        common.require_parent(Allergy, chart, user=actor, action="create")
        row = Allergy(sysid=sysid, organization_id=chart.organization_id, chart=chart, **values)
        row.save()
        _mark_entry(chart)
        return allergy_info(row)

    @service_method(read_only=False, since="0.1.0")
    def update_allergy(
        self, *, actor: Any, allergy_id: UUID, changes: tuple[tuple[str, Any], ...], expected_revision: int
    ) -> AllergyInfo:
        """Change an allergy (its status, for example), with CAS; the audit keeps the history (redacted).

        Autorização: alteração no arquivo do prontuário.
        Erros: NotFound; Forbidden; InvalidInput com o nome do campo; Conflict("stale_revision").
        Efeitos: grava só os campos que mudaram.
        """
        from .services import ALLERGY_FIELDS, clean_allergy

        values = common.changes_dict(changes)
        common.refuse_unknown(values, ALLERGY_FIELDS)
        clean = clean_allergy(values, partial=True)
        row = common.row(actor, Allergy, allergy_id, field="allergy_id", write=True, lock=True)
        common.check_revision(row, expected_revision)
        if common.apply_changes(row, clean):
            _mark_entry(row.chart)
        return allergy_info(row)

    @service_method(read_only=True, since="0.1.0")
    def medications(self, *, actor: Any, chart_id: UUID) -> tuple[MedicationInfo, ...]:
        """The medications of the chart, in use first.

        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound para prontuário ilegível.
        Efeitos: registra a leitura na trilha do prontuário.
        """
        from .trail import record_access

        chart = _chart(actor, chart_id)
        record_access(actor, chart, "view_chart")
        return tuple(medication_info(row) for row in _medication_rows(actor, chart))

    @service_method(read_only=False, since="0.1.0")
    def add_medication(
        self,
        *,
        actor: Any,
        chart_id: UUID,
        name: str,
        dose: str = "",
        route: str = "",
        frequency: str = "",
        started_on: date | None = None,
        note: str = "",
        idempotency_key: str,
    ) -> MedicationInfo:
        """Record a medication in use on the chart.

        Autorização: alteração no arquivo do prontuário.
        Erros: NotFound; Forbidden; InvalidInput com o nome do campo.
        Efeitos: grava o medicamento (dado de saúde) e o último registro do prontuário. A mesma chave
        devolve o já gravado.
        """

        from .services import clean_medication

        key = common.key(idempotency_key)
        values = clean_medication(
            {
                "name": name,
                "dose": dose,
                "route": route,
                "frequency": frequency,
                "started_on": started_on,
                "note": note,
            },
            partial=False,
        )
        sysid = common.deterministic_id("medication", actor, key)
        existing = Medication.objects.filter(pk=sysid).first()
        if existing is not None:
            return medication_info(existing)
        chart = _chart(actor, chart_id, write=True)
        common.require_parent(Medication, chart, user=actor, action="create")
        row = Medication(sysid=sysid, organization_id=chart.organization_id, chart=chart, **values)
        row.save()
        _mark_entry(chart)
        return medication_info(row)

    @service_method(read_only=False, since="0.1.0")
    def update_medication(
        self, *, actor: Any, medication_id: UUID, changes: tuple[tuple[str, Any], ...], expected_revision: int
    ) -> MedicationInfo:
        """Change a medication (suspend or end it, for example), with CAS.

        Autorização: alteração no arquivo do prontuário.
        Erros: NotFound; Forbidden; InvalidInput com o nome do campo; Conflict("stale_revision").
        Efeitos: grava só os campos que mudaram.
        """
        from .services import MEDICATION_FIELDS, clean_medication

        values = common.changes_dict(changes)
        common.refuse_unknown(values, MEDICATION_FIELDS)
        clean = clean_medication(values, partial=True)
        row = common.row(actor, Medication, medication_id, field="medication_id", write=True, lock=True)
        common.check_revision(row, expected_revision)
        merged_start = clean.get("started_on", row.started_on)
        merged_end = clean.get("ended_on", row.ended_on)
        if merged_start and merged_end and merged_end < merged_start:
            raise InvalidInput({"ended_on": [gettext("O fim não pode ser antes do início.")]})
        if common.apply_changes(row, clean):
            _mark_entry(row.chart)
        return medication_info(row)

    @service_method(read_only=True, since="0.1.0")
    def chart_summary(self, *, actor: Any, chart_id: UUID) -> ChartSummary:
        """Active allergies (severe first), medications in use and the five latest encounter headers.

        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound para prontuário ilegível.
        Efeitos: registra a leitura na trilha do prontuário.
        """

        from .trail import record_access

        chart = _chart(actor, chart_id)
        record_access(actor, chart, "view_chart")
        allergies = [row for row in _allergy_rows(actor, chart) if row.status == Allergy.Status.ACTIVE]
        medications = [row for row in _medication_rows(actor, chart) if row.status == Medication.Status.ACTIVE]
        latest = (
            common.authorized(Encounter, user=actor, action="read")
            .filter(chart=chart)
            .order_by("-occurred_at", "-sysid")[:5]
        )
        return ChartSummary(
            chart_info(chart, writable=chart.archive_id in _writable_ids(actor, Archive)),
            tuple(allergy_info(row) for row in allergies),
            tuple(medication_info(row) for row in medications),
            tuple(encounter_header(row) for row in latest),
        )

    # ------------------------------------------------------------------ ICD-10

    @service_method(read_only=True, since="0.1.0")
    def search_icd10(self, *, actor: Any, query: str, limit: int = 20) -> tuple[Icd10Info, ...]:
        """ICD-10 codes by code prefix (``J45``) or by words and parts of words of the description (``lepto``).

        Busca de texto completo em português (prefixo e radical), parte de palavra em qualquer
        posição e, com ``pg_trgm``, palavra parecida (erro de digitação); sem acento nem caixa.
        Os melhores resultados vêm primeiro. Sem catálogo carregado, devolve vazio: o diagnóstico
        aceita código e descrição digitados.
        Autorização: qualquer ator da organização com a app ativa (o catálogo é público e global).
        Erros: InvalidInput para busca vazia ou longa demais, ou limite fora de 1 a 50.
        Efeitos: nenhum.
        """
        from .services import search_icd10_codes

        if not isinstance(query, str) or not query.strip() or len(query) > 100:
            raise InvalidInput({"query": [gettext("Informe de 1 a 100 caracteres.")]})
        if type(limit) is not int or not 1 <= limit <= 50:
            raise InvalidInput({"limit": [gettext("Use um limite de 1 a 50.")]})
        rows = search_icd10_codes(query, limit)
        return tuple(Icd10Info(row.code, row.description, row.is_category) for row in rows)

    @service_method(read_only=True, since="0.15.0")
    def icd10_codes(self, *, actor: Any, codes: Sequence[str]) -> tuple[Icd10Info, ...]:
        """The ICD-10 rows of exactly these codes, in the order asked; a code not in the catalog is left out.

        O que confere uma escolha feita na busca (#378): o código enviado precisa existir no catálogo.
        Caixa e espaços não contam; códigos repetidos vêm uma vez.
        Autorização: qualquer ator da organização com a app ativa (o catálogo é público e global).
        Erros: InvalidInput para mais de 50 códigos.
        Efeitos: nenhum.
        """
        from .models import Icd10Code

        if isinstance(codes, str) or len(codes) > 50:
            raise InvalidInput({"codes": [gettext("Envie até 50 códigos.")]})
        wanted = list(dict.fromkeys(str(code).strip().upper() for code in codes if str(code).strip()))
        if not wanted:
            return ()
        rows = {row.code: row for row in Icd10Code.objects.filter(code__in=wanted)}
        return tuple(
            Icd10Info(rows[code].code, rows[code].description, rows[code].is_category)
            for code in wanted
            if code in rows
        )

    @service_method(read_only=True, since="0.15.0")
    def icd10_loaded(self, *, actor: Any) -> bool:
        """Whether the ICD-10 catalog is loaded: without it, a diagnosis is typed as code and description (#378).

        Autorização: qualquer ator da organização com a app ativa (o catálogo é público e global).
        Erros: nenhum.
        Efeitos: nenhum.
        """
        from .models import Icd10Code

        return Icd10Code.objects.exists()

    # ------------------------------------------------------------------ TUSS laboratory exams (#353)

    @service_method(read_only=True, since="0.13.0")
    def search_lab_exams(self, *, actor: Any, query: str, limit: int = 20) -> tuple[LabExamInfo, ...]:
        """TUSS laboratory exams by code prefix (``40304``) or by words of the term, without accents nor case.

        Cada palavra precisa aparecer no código ou no termo; os termos mais curtos vêm primeiro.
        A tabela vem com a instalação (``refdata/tuss_22_laboratorio.csv``); sem ela, devolve vazio.
        Autorização: qualquer ator da organização com a app ativa (a tabela é pública e global).
        Erros: InvalidInput para busca vazia ou longa demais, ou limite fora de 1 a 50.
        Efeitos: nenhum.
        """
        from django.db.models.functions import Length

        from .services import search_words

        if not isinstance(query, str) or not query.strip() or len(query) > 100:
            raise InvalidInput({"query": [gettext("Informe de 1 a 100 caracteres.")]})
        if type(limit) is not int or not 1 <= limit <= 50:
            raise InvalidInput({"limit": [gettext("Use um limite de 1 a 50.")]})
        text = query.strip()
        rows = LabExam.objects.all()
        if text.isdigit():
            rows = rows.filter(code__startswith=text)
        else:
            words = search_words(text)
            if not words:
                return ()
            for word in words:
                rows = rows.filter(search_text__contains=word)
        rows = rows.annotate(size=Length("term")).order_by("size", "code")[:limit]
        return tuple(_lab_exam_info(row) for row in rows)

    # ------------------------------------------------------------------ LOINC and the reference tables (#377)

    @service_method(read_only=True, since="0.15.0")
    def loinc_terms(self, *, actor: Any, codes: Iterable[str]) -> tuple[LoincTermInfo, ...]:
        """The LOINC terms of the given codes, in code order; a code the loaded table lacks is left out.

        A LOINC code is shown only with the official name of its term (``LoincTermInfo.name``): a page asks
        for the names of the codes it shows, in one read, and leaves out a code without a term.
        Autorização: qualquer ator da organização com a app ativa (a tabela é pública e global).
        Erros: InvalidInput para mais de 200 códigos ou código que não é texto.
        Efeitos: nenhum.
        """
        wanted = list(codes)
        if len(wanted) > 200 or not all(isinstance(code, str) for code in wanted):
            raise InvalidInput({"codes": [gettext("Informe até 200 códigos.")]})
        rows = LoincTerm.objects.filter(code__in=set(wanted)).order_by("code")
        return tuple(LoincTermInfo(row.code, row.display_name, row.long_common_name, row.version) for row in rows)

    @service_method(read_only=True, since="0.15.0")
    def search_loinc(self, *, actor: Any, query: str, limit: int = 20) -> tuple[LoincTermInfo, ...]:
        """LOINC terms by code prefix (``2345``, ``2345-7``) or by every word typed, in the code or the names.

        A word matches the official pt-BR name or the ``LONG_COMMON_NAME`` without accents nor case
        (``glicose soro``, ``glucose``); the shorter names come first. Without the table loaded, it is empty:
        the LOINC code of a marker is left blank.
        Autorização: qualquer ator da organização com a app ativa (a tabela é pública e global).
        Erros: InvalidInput para busca vazia ou acima de 100 caracteres, ou limite fora de 1 a 50.
        Efeitos: nenhum.
        """
        from django.db.models.functions import Length

        from .services import search_words

        if not isinstance(query, str) or not query.strip() or len(query) > 100:
            raise InvalidInput({"query": [gettext("Informe de 1 a 100 caracteres.")]})
        if type(limit) is not int or not 1 <= limit <= 50:
            raise InvalidInput({"limit": [gettext("Use um limite de 1 a 50.")]})
        text = query.strip()
        rows = LoincTerm.objects.all()
        if re.fullmatch(r"[0-9]{1,7}(-[0-9]?)?", text):
            rows = rows.filter(code__startswith=text)
        else:
            words = search_words(text)
            if not words:
                return ()
            for word in words:
                rows = rows.filter(search_text__contains=word)
        rows = rows.annotate(size=Length("search_text")).order_by("size", "code")[:limit]
        return tuple(LoincTermInfo(row.code, row.display_name, row.long_common_name, row.version) for row in rows)

    @service_method(read_only=True, since="0.15.0")
    def reference_tables(self, *, actor: Any) -> tuple[ReferenceTableInfo, ...]:
        """The reference tables that come with the installation: ICD-10, TUSS and LOINC, with release and size.

        The release is the newest of the loaded rows (ICD-10 has one, the DATASUS 2008 edition); size 0 means
        the table was not loaded (``MED_RECORDS_REFERENCE_DATA=off`` and no load by hand).
        Autorização: qualquer ator da organização com a app ativa (as tabelas são públicas e globais).
        Erros: nenhum.
        Efeitos: nenhum.
        """
        from .models import Icd10Code
        from .reference_data import ICD10_VERSION

        def newest(model: Any) -> str:
            releases = model.objects.values_list("version", flat=True).distinct()
            return max(releases, key=lambda text: tuple(int(piece) for piece in text.split(".")), default="")

        icd10 = Icd10Code.objects.count()
        return (
            ReferenceTableInfo("icd10", ICD10_VERSION if icd10 else "", icd10),
            ReferenceTableInfo("tuss", newest(LabExam), LabExam.objects.count()),
            ReferenceTableInfo("loinc", newest(LoincTerm), LoincTerm.objects.count()),
        )

    # ------------------------------------------------------------------ lab catalog (#186)

    @service_method(read_only=True, since="0.4.0")
    def lab_markers(
        self,
        *,
        actor: Any,
        archive_id: UUID,
        query: str = "",
        category: str | None = None,
        own_only: bool = False,
        include_inactive: bool = False,
    ) -> tuple[LabMarkerInfo, ...]:
        """Lab markers usable in the archive: the reference catalog's (current version) and the archive's own.

        ``query`` searches the code, the name and the LOINC without accents; ``own_only`` leaves only
        the archive's own markers and ``include_inactive`` adds the deactivated ones (the catalog page).
        Autorização: leitura do arquivo.
        Erros: NotFound para arquivo ilegível; InvalidInput para busca acima de 100 caracteres ou categoria desconhecida.
        Efeitos: nenhum.
        """
        from .services import fold

        archive = _archive(actor, archive_id)
        if not isinstance(query, str) or len(query) > 100:
            raise InvalidInput({"query": [gettext("Use até 100 caracteres.")]})
        if category is not None and category not in LabCategory.values:
            raise InvalidInput({"category": [gettext("Categoria desconhecida.")]})
        words = fold(query).split()[:5]
        own = _readable_own_markers(actor, archive)
        if not include_inactive:
            own = own.filter(is_active=True)
        rows: list[Any] = []
        version = None if own_only else _catalog_version()
        sources = [own] if version is None else [own, LabMarker.objects.filter(catalog_version=version)]
        for source in sources:
            for word in words:
                source = source.filter(search_text__contains=word)
            if category is not None:
                source = source.filter(category=category)
            rows += list(source[:LAB_LIMIT])
        infos = [_global_marker_info(row) if isinstance(row, LabMarker) else _archive_marker_info(row) for row in rows]
        return tuple(sorted(infos, key=lambda item: (fold(item.name), item.code, item.origin))[:LAB_LIMIT])

    @service_method(read_only=True, since="0.4.0")
    def lab_panels(
        self, *, actor: Any, archive_id: UUID, own_only: bool = False, include_inactive: bool = False
    ) -> tuple[LabPanelInfo, ...]:
        """Lab panels usable in the archive: the catalog's (current version), the shared own ones and the actor's personal ones.

        Autorização: leitura do arquivo; painéis pessoais de outra pessoa nunca aparecem.
        Erros: NotFound para arquivo ilegível.
        Efeitos: nenhum.
        """
        from .services import fold

        archive = _archive(actor, archive_id)
        own = _visible_lab_panels(actor, archive)
        if not include_inactive:
            own = own.filter(is_active=True)
        infos = _own_panel_infos(actor, archive, own[:LAB_LIMIT])
        if not own_only:
            infos += _global_panel_infos()
        return tuple(sorted(infos, key=lambda item: (fold(item.name), item.code, item.origin)))

    @service_method(read_only=True, since="0.4.0")
    def lab_ranges(
        self,
        *,
        actor: Any,
        archive_id: UUID,
        marker_ref: str | None = None,
        own_only: bool = False,
        include_inactive: bool = False,
    ) -> tuple[LabRangeInfo, ...]:
        """Reference ranges of the archive's laboratory first, then the catalog's, of one marker or of all.

        Autorização: leitura do arquivo; um marcador próprio só do mesmo arquivo.
        Erros: NotFound para arquivo ou marcador ilegíveis; InvalidInput para referência malformada.
        Efeitos: nenhum.
        """
        archive = _archive(actor, archive_id)
        marker = _lab_marker(actor, archive, marker_ref) if marker_ref is not None else None
        own = _own_ranges(actor, archive, marker)
        if not include_inactive:
            own = own.filter(is_active=True)
        infos = _own_range_infos(list(own.order_by("lab_name", "sysid")[:LAB_LIMIT]))
        if own_only or isinstance(marker, ArchiveLabMarker):
            return tuple(infos)
        if marker is not None:
            catalog = LabReferenceRange.objects.filter(marker=marker)
        else:
            catalog = LabReferenceRange.objects.filter(catalog_version=_catalog_version() or "")
        for row in catalog.select_related("marker")[:LAB_LIMIT]:
            infos.append(_global_range_info(row, f"g:{row.marker_id}"))
        return tuple(infos)

    @service_method(read_only=True, since="0.4.0")
    def lab_reference_range(
        self,
        *,
        actor: Any,
        archive_id: UUID,
        marker_ref: str,
        sex: str,
        age_months: int,
        pregnancy: str = "none",
        lab_name: str = "",
    ) -> LabRangeInfo | None:
        """The reference range of the marker for one person: the most specific that applies, or None.

        Gestação vence idade, que vence sexo: um trimestre vence ``none``, que vence ``any``; a faixa de
        idade mais estreita vence a mais larga; um sexo vence ``any``. Uma faixa ativa do laboratório da
        clínica (do arquivo) que se aplica vence a do catálogo; com ``lab_name``, só as daquele
        laboratório concorrem. ``intersex`` e ``unknown`` só recebem faixas de qualquer sexo.
        Autorização: leitura do arquivo; um marcador próprio só do mesmo arquivo.
        Erros: NotFound para arquivo ou marcador ilegíveis; InvalidInput para referência malformada,
        sexo fora de female, male, intersex e unknown, idade fora de 0 a 1800 meses, gestação fora de
        none, t1, t2 e t3 (ou de um trimestre no sexo masculino) e laboratório acima de 120 caracteres.
        Efeitos: nenhum.
        """
        from .labs import MAX_AGE_MONTHS

        errors: dict[str, list[str]] = {}
        if sex not in LAB_SEXES:
            errors["sex"] = [gettext("Escolha uma das opções.")]
        if type(age_months) is not int or not 0 <= age_months <= MAX_AGE_MONTHS:
            errors["age_months"] = [gettext("Use meses inteiros de 0 a %(limit)s.") % {"limit": MAX_AGE_MONTHS}]
        if pregnancy not in LAB_PREGNANCIES or (pregnancy != "none" and sex == "male"):
            errors["pregnancy"] = [gettext("Escolha uma das opções.")]
        if not isinstance(lab_name, str) or len(lab_name) > 120:
            errors["lab_name"] = [gettext("Use um texto de até %(limit)s caracteres.") % {"limit": 120}]
        if errors:
            raise InvalidInput(errors)
        archive = _archive(actor, archive_id)
        marker = _lab_marker(actor, archive, marker_ref)
        row = _suggested_range(
            actor, archive, marker, sex=sex, age_months=age_months, pregnancy=pregnancy, lab_name=lab_name
        )
        if isinstance(row, ArchiveLabRange):
            return _own_range_infos([row])[0]
        return None if row is None else _global_range_info(row, _marker_ref(marker))

    @service_method(read_only=False, since="0.4.0")
    def create_lab_marker(
        self,
        *,
        actor: Any,
        archive_id: UUID,
        code: str,
        name: str,
        unit: str,
        category: str = "other",
        decimals: int = 0,
        loinc: str = "",
        idempotency_key: str,
    ) -> LabMarkerInfo:
        """Create a marker of the archive's own catalog (one the reference catalog does not have).

        Autorização: alteração no arquivo.
        Erros: NotFound para arquivo ilegível; Forbidden sem alteração; InvalidInput para código, nome,
        unidade, categoria, casas decimais ou LOINC inválidos, e para código já usado no arquivo ou no
        catálogo de referência.
        Efeitos: grava o marcador ativo. A mesma chave devolve o já criado.
        """

        key = common.key(idempotency_key)
        values = _clean_lab_marker(
            {"code": code, "name": name, "unit": unit, "category": category, "decimals": decimals, "loinc": loinc}
        )
        archive = _archive(actor, archive_id, write=True)
        sysid = common.deterministic_id("lab_marker", actor, key)
        existing = _readable_own_markers(actor, archive).filter(pk=sysid).first()
        if existing is not None:
            return _archive_marker_info(existing)
        if values["code"] in _current_markers((values["code"],)):
            raise InvalidInput({"code": [gettext("O catálogo de referência já tem este código; use o dele.")]})
        if ArchiveLabMarker.objects.filter(archive=archive, code=values["code"]).exists():
            raise InvalidInput({"code": [gettext("Já existe um marcador com este código no arquivo.")]})
        common.require_parent(ArchiveLabMarker, archive, user=actor, action="create")
        row = ArchiveLabMarker(
            sysid=sysid,
            organization_id=archive.organization_id,
            archive=archive,
            search_text=_search_text(values["code"], values["name"], values["loinc"]),
            **values,
        )
        row.save()
        return _archive_marker_info(row)

    @service_method(read_only=False, since="0.4.0")
    def update_lab_marker(
        self, *, actor: Any, marker_id: UUID, changes: tuple[tuple[str, Any], ...], expected_revision: int
    ) -> LabMarkerInfo:
        """Change an own marker (name, unit, category, decimals, LOINC) or deactivate it (``is_active``), with CAS.

        O marcador do catálogo de referência não muda pelo serviço: só uma versão nova do catálogo.
        Autorização: alteração no arquivo do marcador.
        Erros: NotFound (inclusive marcador do catálogo); Forbidden; InvalidInput para campo
        desconhecido ou valor inválido; Conflict("stale_revision").
        Efeitos: grava só o que mudou.
        """
        values = common.changes_dict(changes)
        common.refuse_unknown(values, LAB_MARKER_FIELDS)
        row = _lab_marker_row(actor, marker_id)
        common.check_revision(row, expected_revision)
        values = _clean_lab_marker(values)
        if {"name", "loinc"} & set(values):
            values["search_text"] = _search_text(row.code, values.get("name", row.name), values.get("loinc", row.loinc))
        common.apply_changes(row, values)
        return _archive_marker_info(row)

    @service_method(read_only=False, since="0.4.0")
    def create_lab_range(
        self,
        *,
        actor: Any,
        archive_id: UUID,
        marker_ref: str,
        lab_name: str,
        sex: str = "any",
        age_min_months: int | None = None,
        age_max_months: int | None = None,
        pregnancy: str = "any",
        low: str | Decimal | None = None,
        high: str | Decimal | None = None,
        label: str = "",
        idempotency_key: str,
    ) -> LabRangeInfo:
        """Record a reference range of the clinic's laboratory for a catalog or own marker; active, it wins over the catalog's.

        ``low`` e ``high`` são decimais em texto (ponto ou vírgula) ou ``Decimal``, nunca ``float``;
        vazio é limite aberto.
        Autorização: alteração no arquivo; um marcador próprio só do mesmo arquivo.
        Erros: NotFound para arquivo ou marcador ilegíveis; Forbidden sem alteração; InvalidInput para
        laboratório vazio, sexo, gestação, idades, limites ou rótulo inválidos, nenhum limite, limite
        inferior acima do superior, gestação no sexo masculino e faixa ativa repetida do mesmo
        laboratório para o mesmo público.
        Efeitos: grava a faixa ativa. A mesma chave devolve a já criada.
        """

        key = common.key(idempotency_key)
        values = _clean_lab_range(
            {
                "lab_name": lab_name,
                "sex": sex,
                "age_min_months": age_min_months,
                "age_max_months": age_max_months,
                "pregnancy": pregnancy,
                "low": low,
                "high": high,
                "label": label,
            }
        )
        archive = _archive(actor, archive_id, write=True)
        sysid = common.deterministic_id("lab_range", actor, key)
        existing = _own_ranges(actor, archive).filter(pk=sysid).first()
        if existing is not None:
            return _own_range_infos([existing])[0]
        marker = _lab_marker(actor, archive, marker_ref)
        _refuse_repeated_range(archive, marker, values)
        common.require_parent(ArchiveLabRange, archive, user=actor, action="create")
        row = ArchiveLabRange(
            sysid=sysid,
            organization_id=archive.organization_id,
            archive=archive,
            marker=marker if isinstance(marker, LabMarker) else None,
            archive_marker=marker if isinstance(marker, ArchiveLabMarker) else None,
            **values,
        )
        row.save()
        return _own_range_infos([row])[0]

    @service_method(read_only=False, since="0.4.0")
    def update_lab_range(
        self, *, actor: Any, range_id: UUID, changes: tuple[tuple[str, Any], ...], expected_revision: int
    ) -> LabRangeInfo:
        """Change a range of the clinic's laboratory or deactivate it (``is_active``), with CAS.

        Autorização: alteração no arquivo da faixa.
        Erros: NotFound (inclusive faixa do catálogo); Forbidden; InvalidInput como em
        ``create_lab_range`` e para campo desconhecido; Conflict("stale_revision").
        Efeitos: grava só o que mudou.
        """
        values = common.changes_dict(changes)
        common.refuse_unknown(values, LAB_RANGE_FIELDS)
        row = _lab_range_row(actor, range_id)
        common.check_revision(row, expected_revision)
        stored = {name: getattr(row, name) for name in LAB_RANGE_FIELDS}
        values = _clean_lab_range(values, stored)
        merged = {**stored, **values}
        if merged["is_active"]:
            marker = row.marker if row.marker_id is not None else row.archive_marker
            _refuse_repeated_range(row.archive, marker, merged, exclude=row.pk)
        common.apply_changes(row, values)
        return _own_range_infos([row])[0]

    @service_method(read_only=False, since="0.4.0")
    def create_lab_panel(
        self,
        *,
        actor: Any,
        archive_id: UUID,
        code: str,
        name: str,
        marker_refs: tuple[str, ...],
        personal: bool = False,
        idempotency_key: str,
    ) -> LabPanelInfo:
        """Create a panel of the archive's own catalog, shared in the archive or personal, with ordered markers.

        Autorização: alteração no arquivo; os marcadores são do catálogo ou do mesmo arquivo.
        Erros: NotFound para arquivo ilegível; Forbidden sem alteração; InvalidInput para código ou nome
        inválidos, código repetido entre os painéis que o ator vê no arquivo, nenhum ou mais de 60
        marcadores, marcador desconhecido, desativado ou repetido.
        Efeitos: grava o painel ativo; pessoal, só o autor o vê e altera. A mesma chave devolve o já criado.
        """

        key = common.key(idempotency_key)
        values: dict[str, Any] = {"code": code, "name": name}
        errors: dict[str, list[str]] = {}
        _lab_code(errors, values)
        _lab_text(errors, values, "name", 120, required=True)
        if errors:
            raise InvalidInput(errors)
        archive = _archive(actor, archive_id, write=True)
        sysid = common.deterministic_id("lab_panel", actor, key)
        existing = _visible_lab_panels(actor, archive).filter(pk=sysid).first()
        if existing is not None:
            return _own_panel_info(actor, archive, existing)
        markers = _clean_panel_markers(actor, archive, marker_refs)
        if _visible_lab_panels(actor, archive).filter(code=values["code"]).exists():
            raise InvalidInput({"code": [gettext("Já existe um painel com este código no arquivo.")]})
        common.require_parent(ArchiveLabPanel, archive, user=actor, action="create")
        row = ArchiveLabPanel(
            sysid=sysid,
            organization_id=archive.organization_id,
            archive=archive,
            code=values["code"],
            name=values["name"],
            markers=markers,
            author_id=actor.pk if personal else None,
        )
        row.save()
        return _own_panel_info(actor, archive, row)

    @service_method(read_only=False, since="0.4.0")
    def update_lab_panel(
        self, *, actor: Any, panel_id: UUID, changes: tuple[tuple[str, Any], ...], expected_revision: int
    ) -> LabPanelInfo:
        """Change an own panel (name, ``marker_refs`` in order) or deactivate it (``is_active``), with CAS.

        Autorização: alteração no arquivo; painel pessoal, só o autor.
        Erros: NotFound (inclusive painel do catálogo e painel pessoal de outra pessoa); Forbidden;
        InvalidInput para campo desconhecido ou valor inválido; Conflict("stale_revision").
        Efeitos: grava só o que mudou.
        """
        values = common.changes_dict(changes)
        common.refuse_unknown(values, LAB_PANEL_FIELDS)
        row = _lab_panel_row(actor, panel_id)
        common.check_revision(row, expected_revision)
        errors: dict[str, list[str]] = {}
        _lab_text(errors, values, "name", 120, required=True)
        _active(errors, values)
        if errors:
            raise InvalidInput(errors)
        if "marker_refs" in values:
            values["markers"] = _clean_panel_markers(actor, row.archive, values.pop("marker_refs"))
        common.apply_changes(row, values)
        return _own_panel_info(actor, row.archive, row)

    # ------------------------------------------------------------------ templates

    @service_method(read_only=True, since="0.1.0")
    def templates(
        self, *, actor: Any, archive_id: UUID | None = None, kind: str | None = None, active_only: bool = True
    ) -> tuple[TemplateInfo, ...]:
        """Templates of the archives the actor reads: the shared ones and the actor's personal ones.

        Autorização: leitura do arquivo; modelos pessoais de outra pessoa nunca aparecem.
        Erros: InvalidInput para tipo desconhecido ou identificador inválido.
        Efeitos: nenhum.
        """
        rows = _visible_templates(actor)
        if archive_id is not None:
            rows = rows.filter(archive_id=as_uuid(archive_id, field="archive_id"))
        if kind is not None:
            if kind not in EntryTemplate.Kind.values:
                raise InvalidInput({"kind": [gettext("Tipo de modelo desconhecido.")]})
            rows = rows.filter(kind=kind)
        if active_only:
            rows = rows.filter(is_active=True)
        return tuple(template_info(row) for row in rows.order_by("name", "sysid")[:200])

    @service_method(read_only=False, since="0.1.0")
    def create_template(
        self,
        *,
        actor: Any,
        name: str,
        kind: str,
        archive_id: UUID | None = None,
        specialty: str = "",
        sections: tuple[TemplateSectionInput, ...] = (),
        document_kind: str = "",
        body: str = "",
        personal: bool = False,
        idempotency_key: str,
    ) -> TemplateInfo:
        """Create a template of encounter sections or of a document, shared in the archive or personal.

        Autorização: alteração no arquivo (o padrão que o ator altera, sem ``archive_id``).
        Erros: NotFound; Forbidden; InvalidInput para nome, tipo, seções ou tipo de documento inválidos.
        Efeitos: grava o modelo; pessoal, só o autor o vê e altera. A mesma chave devolve o já criado.
        """

        from .extension import DOCUMENT_KINDS

        key = common.key(idempotency_key)
        clean_name = _name(name)
        if kind not in EntryTemplate.Kind.values:
            raise InvalidInput({"kind": [gettext("Tipo de modelo desconhecido.")]})
        if not isinstance(specialty, str) or len(specialty) > 80:
            raise InvalidInput({"specialty": [gettext("Use até 80 caracteres.")]})
        clean_sections: list[dict[str, Any]] = []
        if kind == EntryTemplate.Kind.ENCOUNTER:
            clean_sections = _clean_template_sections(actor, sections)
            document_kind, body = "", ""
        else:
            if DOCUMENT_KINDS.get(document_kind) is None:
                raise InvalidInput({"document_kind": [gettext("Tipo de documento desconhecido.")]})
            if not isinstance(body, str) or len(body) > 20_000:
                raise InvalidInput({"body": [gettext("Texto longo demais.")]})
        sysid = common.deterministic_id("template", actor, key)
        existing = EntryTemplate.objects.filter(pk=sysid).first()
        if existing is not None:
            return template_info(existing)
        archive = (
            _archive(actor, archive_id, write=True) if archive_id is not None else _default_writable_archive(actor)
        )
        common.require_parent(EntryTemplate, archive, user=actor, action="create")
        row = EntryTemplate(
            sysid=sysid,
            organization_id=archive.organization_id,
            archive=archive,
            name=clean_name,
            specialty=specialty.strip(),
            kind=kind,
            sections=clean_sections,
            document_kind=document_kind,
            body=body,
            author_id=actor.pk if personal else None,
        )
        row.save()
        return template_info(row)

    @service_method(read_only=False, since="0.1.0")
    def update_template(
        self,
        *,
        actor: Any,
        template_id: UUID,
        expected_revision: int,
        name: str | None = None,
        specialty: str | None = None,
        sections: tuple[TemplateSectionInput, ...] | None = None,
        body: str | None = None,
        active: bool | None = None,
    ) -> TemplateInfo:
        """Change a template (or deactivate it), with CAS; a personal template only by its author.

        Autorização: alteração no arquivo; modelo pessoal, só o autor.
        Erros: NotFound (inclusive modelo pessoal de outra pessoa); Forbidden; InvalidInput;
        Conflict("stale_revision").
        Efeitos: grava só o que mudou.
        """
        row = _template(actor, template_id, write=True)
        common.check_revision(row, expected_revision)
        values: dict[str, Any] = {}
        if name is not None:
            values["name"] = _name(name)
        if specialty is not None:
            if not isinstance(specialty, str) or len(specialty) > 80:
                raise InvalidInput({"specialty": [gettext("Use até 80 caracteres.")]})
            values["specialty"] = specialty.strip()
        if sections is not None:
            if row.kind != EntryTemplate.Kind.ENCOUNTER:
                raise InvalidInput({"sections": [gettext("Só modelos de atendimento têm seções.")]})
            values["sections"] = _clean_template_sections(actor, sections)
        if body is not None:
            if row.kind != EntryTemplate.Kind.DOCUMENT or not isinstance(body, str) or len(body) > 20_000:
                raise InvalidInput({"body": [gettext("Texto inválido para este modelo.")]})
            values["body"] = body
        if active is not None:
            values["is_active"] = bool(active)
        common.apply_changes(row, values)
        return template_info(row)

    # ------------------------------------------------------------------ documents

    @service_method(read_only=False, since="0.1.0")
    def draft_document(
        self,
        *,
        actor: Any,
        chart_id: UUID,
        kind: str,
        title: str = "",
        body: str | None = None,
        encounter_id: UUID | None = None,
        template_id: UUID | None = None,
        idempotency_key: str,
    ) -> DocumentInfo:
        """Start a draft document written by the actor, from the kind's default text or a template.

        Os marcadores {{patient_name}}, {{date}} e {{professional_name}} são trocados literalmente.
        Autorização: alteração no arquivo do prontuário.
        Erros: NotFound; Forbidden; InvalidInput para tipo desconhecido, modelo de outro tipo,
        atendimento de outro prontuário ou texto longo demais.
        Efeitos: cria o rascunho com o código da sequência e atualiza o último registro do
        prontuário. A mesma chave devolve o mesmo rascunho.
        """
        from skeleton.service_api.sequences import SequenceService

        from .documents import render_placeholders
        from .extension import active_document_kinds
        from .registration import DOCUMENT_SEQUENCE

        key = common.key(idempotency_key)
        document_kind = next((item for item in active_document_kinds(actor) if item.code == kind), None)
        if document_kind is None:
            raise InvalidInput({"kind": [gettext("Tipo de documento desconhecido.")]})
        if not isinstance(title, str) or len(title) > 200:
            raise InvalidInput({"title": [gettext("Use um título de até 200 caracteres.")]})
        sysid = common.deterministic_id("document", actor, key)
        existing = ClinicalDocument.objects.filter(pk=sysid).first()
        if existing is not None:
            return _document_info(actor, existing)
        chart = _chart(actor, chart_id, write=True)
        encounter = None
        if encounter_id is not None:
            encounter = _encounter(actor, encounter_id)
            if encounter.chart_id != chart.pk:
                raise InvalidInput({"encounter_id": [gettext("O atendimento é de outro prontuário.")]})
        text = body
        if text is None and template_id is not None:
            template = _template(actor, template_id)
            if template.kind != EntryTemplate.Kind.DOCUMENT or template.document_kind != kind:
                raise InvalidInput({"template_id": [gettext("Escolha um modelo deste tipo de documento.")]})
            text = template.body
        if text is None:
            text = str(document_kind.default_body)
        if not isinstance(text, str) or len(text) > 20_000:
            raise InvalidInput({"body": [gettext("Texto longo demais.")]})
        text = render_placeholders(text, _placeholder_values(actor, chart))
        common.require_parent(ClinicalDocument, chart, user=actor, action="create")
        number = SequenceService().next_number(actor=actor, key=DOCUMENT_SEQUENCE)
        document = ClinicalDocument(
            sysid=sysid,
            organization_id=chart.organization_id,
            chart=chart,
            patient_id=chart.patient_id,
            code=number.formatted,
            kind=kind,
            title=title.strip() or str(document_kind.label),
            body=text,
            author_id=actor.pk,
            encounter=encounter,
        )
        document.save()
        _mark_entry(chart)
        return _document_info(actor, document)

    @service_method(read_only=False, since="0.1.0")
    def update_document(
        self, *, actor: Any, document_id: UUID, title: str, body: str, expected_revision: int
    ) -> DocumentInfo:
        """Change the title and text of the actor's draft document, with CAS.

        Autorização: alteração no arquivo; só o autor do rascunho.
        Erros: NotFound; Forbidden; InvalidInput; Conflict("issued") ou Conflict("stale_revision");
        Conflict("app_inactive") para um tipo com editor próprio cuja app está desativada (#477).
        Efeitos: grava o que mudou.
        """
        if not isinstance(title, str) or not title.strip() or len(title) > 200:
            raise InvalidInput({"title": [gettext("Use um título de até 200 caracteres.")]})
        if not isinstance(body, str) or len(body) > 20_000:
            raise InvalidInput({"body": [gettext("Texto longo demais.")]})
        document = _own_document_draft(actor, document_id, expected_revision)
        if common.apply_changes(document, {"title": title.strip(), "body": body}):
            _mark_entry(document.chart)
        return _document_info(actor, document)

    @service_method(read_only=False, since="0.1.0")
    def issue_document(
        self,
        *,
        actor: Any,
        document_id: UUID,
        expected_revision: int,
        confirmed_allergy_ids: tuple[UUID, ...] = (),
    ) -> DocumentInfo:
        """Issue the actor's draft document: photograph the author, seal it and publish ``document_issued``.

        Sem assinatura digital ICP-Brasil: o documento emitido é selado e nunca mais muda.
        Autorização: alteração no arquivo; só o autor do rascunho.
        Erros: NotFound; Forbidden; Conflict("empty") sem texto; Conflict("allergy") quando o título ou o
        texto cita a substância de uma alergia ativa do paciente (palavra inteira, sem acento nem caixa,
        #198) que não está em ``confirmed_allergy_ids``: o detalhe leva só os ``sysid`` das alergias, nunca
        a substância; Conflict("professional_required") sem ficha de profissional com conselho;
        Conflict("issued") ou Conflict("stale_revision"); Conflict("app_inactive") para um tipo com
        editor próprio cuja app está desativada (#477); InvalidInput para ``confirmed_allergy_ids`` que
        não são identificadores.
        Efeitos: grava data de emissão, nome, conselho e as alergias citadas que o autor confirmou, sela
        e publica o evento (sem título, texto nem alergia).
        """
        if not isinstance(confirmed_allergy_ids, tuple | list) or len(confirmed_allergy_ids) > 200:
            raise InvalidInput({"confirmed_allergy_ids": [gettext("Informe os identificadores das alergias.")]})
        confirmed = {str(as_uuid(item, field="confirmed_allergy_ids")) for item in confirmed_allergy_ids}
        document = _own_document_draft(actor, document_id, expected_revision)
        cited = [str(row.pk) for row in _cited_allergies(actor, document)]
        missing = [sysid for sysid in cited if sysid not in confirmed]
        if missing:
            raise Conflict(
                "allergy",
                gettext("O texto cita substância de alergia ativa do paciente; confirme o aviso para emitir.")
                + " "
                + ", ".join(missing),
            )
        sealed = _issue_document(actor, document, allergy_ids=tuple(cited))
        return _document_info(actor, sealed)

    @service_method(read_only=True, since="0.5.0")
    def document_allergy_alerts(self, *, actor: Any, document_id: UUID) -> tuple[AllergyInfo, ...]:
        """The active allergies of the patient whose substance the actor's draft document cites (#198).

        A comparação é por palavra inteira, sem acento nem caixa, no título e no texto: "Dipirona",
        "DIPIRONA" e "dipirôna" citam a alergia a dipirona; "Dipironato" não. Alergia resolvida ou
        descartada não conta. É o aviso de "Revisar e emitir", que só o autor do rascunho vê.
        Autorização: alteração no arquivo; só o autor do rascunho.
        Erros: NotFound; Forbidden para quem não é o autor; Conflict("issued") para documento emitido.
        Efeitos: nenhum.
        """
        document = _document(actor, document_id, write=True)
        if document.sealed_at is not None:
            raise Conflict("issued", gettext("O documento já foi emitido e não muda."))
        if document.author_id != actor.pk:
            raise Forbidden(gettext("Só o autor altera o rascunho."))
        return tuple(allergy_info(row) for row in _cited_allergies(actor, document))

    @service_method(read_only=False, since="0.1.0")
    def replace_document(self, *, actor: Any, document_id: UUID, idempotency_key: str) -> DocumentInfo:
        """Start a draft that replaces an issued document, with the same kind, title and text.

        O documento antigo não muda; depois de emitido o novo, ele aparece como substituído.
        Autorização: alteração no arquivo do documento, e ser o autor dele ou gerir o acesso do
        arquivo (#218): um colega que escreve no mesmo arquivo não substitui o documento de outro.
        Erros: NotFound; Forbidden; Conflict("not_issued") para documento em rascunho;
        Conflict("app_inactive") para um tipo com editor próprio cuja app está desativada (#477).
        Efeitos: cria o rascunho com ``replaces``. A mesma chave devolve o mesmo rascunho.
        """
        from skeleton.service_api.sequences import SequenceService

        from .registration import DOCUMENT_SEQUENCE

        key = common.key(idempotency_key)
        sysid = common.deterministic_id("replacement", actor, key)
        existing = ClinicalDocument.objects.filter(pk=sysid).first()
        if existing is not None:
            return _document_info(actor, existing)
        original = _document(actor, document_id, write=True)
        if original.sealed_at is None:
            raise Conflict("not_issued", gettext("Só um documento emitido é substituído."))
        if not _may_replace(actor, original, _writable_ids(actor, Archive)):
            raise Forbidden()
        _require_document_app(actor, original)
        common.require_parent(ClinicalDocument, original.chart, user=actor, action="create")
        number = SequenceService().next_number(actor=actor, key=DOCUMENT_SEQUENCE)
        document = ClinicalDocument(
            sysid=sysid,
            organization_id=original.organization_id,
            chart=original.chart,
            patient_id=original.patient_id,
            code=number.formatted,
            kind=original.kind,
            title=original.title,
            body=original.body,
            author_id=actor.pk,
            encounter=original.encounter,
            replaces=original,
        )
        document.save()
        _mark_entry(original.chart)
        return _document_info(actor, document)

    @service_method(read_only=True, since="0.1.0")
    def document(self, *, actor: Any, document_id: UUID, printing: bool = False) -> DocumentInfo:
        """One document with its text; the read (or the print, with ``printing``) is recorded in the trail.

        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound para documento inexistente, de outra organização ou ilegível.
        Efeitos: registra a leitura ou a impressão na trilha do prontuário.
        """
        from .trail import record_access

        document = _document(actor, document_id)
        record_access(actor, document.chart, "print_document" if printing else "view_document", document)
        return _document_info(actor, document)

    @service_method(read_only=True, since="0.32.0")
    def document_header(self, *, actor: Any, document_id: UUID) -> DocumentHeader:
        """The header of one document, without its text, as ``documents`` gives it (#477).

        Para a tela que só precisa do tipo e da situação, antes de abrir o documento.
        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound para documento inexistente, de outra organização ou ilegível.
        Efeitos: nenhum (sem o texto, nada fica na trilha).
        """
        document = _document(actor, document_id)
        return document_header(document, replaced_by_code=_replaced_by(actor, document))

    @service_method(read_only=True, since="0.2.0")
    def encounter_panels(self, *, actor: Any, encounter_id: UUID) -> tuple[PanelInfo, ...]:
        """The panels other apps add to a signed encounter, in order; only active apps.

        The contributions to the slot ``med_records.encounter_panels`` (#176; the deprecated
        ``register_encounter_panel`` contributes there too, #178), with the core's filter (apps
        effective, gate, ``visible``) and what ``context`` returns, run without the request.
        A draft has no panel. A panel with ``visible`` shows only when it answers true for the actor
        and the encounter; one whose ``visible`` or ``context`` fails, or whose ``context`` has
        nothing to show, is left out (logged by code and error type). Nothing of the encounter but
        its ``sysid`` reaches the panel.
        Autorização: leitura do arquivo do prontuário; cada painel lê o que mostra pelo serviço da
        app dele.
        Erros: NotFound para atendimento inexistente, de outra organização ou ilegível.
        Efeitos: nenhum (a leitura do atendimento fica na trilha pela página que o abre).
        """
        encounter = _encounter(actor, encounter_id)
        if encounter.sealed_at is None:
            return ()
        return _panels(actor, slots.ENCOUNTER_PANELS, encounter_id=encounter.pk)

    @service_method(read_only=True, since="0.2.0")
    def document_panels(self, *, actor: Any, document_id: UUID) -> tuple[PanelInfo, ...]:
        """The panels other apps add to an issued document, in order; only active apps.

        As ``encounter_panels``, for the slot ``med_records.document_panels``: a draft has none, and
        ``visible`` and ``context`` receive ``document_id``.
        Autorização: leitura do arquivo do prontuário; cada painel lê o que mostra pelo serviço da
        app dele.
        Erros: NotFound para documento inexistente, de outra organização ou ilegível.
        Efeitos: nenhum (a leitura do documento fica na trilha pela página que o abre).
        """
        document = _document(actor, document_id)
        if document.sealed_at is None:
            return ()
        return _panels(actor, slots.DOCUMENT_PANELS, document_id=document.pk)

    @service_method(read_only=True, since="0.1.0")
    def documents(self, *, actor: Any, chart_id: UUID) -> tuple[DocumentHeader, ...]:
        """Headers of the chart's documents, newest first, without their text.

        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound para prontuário ilegível.
        Efeitos: nenhum.
        """

        chart = _chart(actor, chart_id)
        rows = list(
            common.authorized(ClinicalDocument, user=actor, action="read")
            .filter(chart=chart)
            .only(*DOCUMENT_HEADER_FIELDS)
            .order_by("-created_at", "-sysid")[:200]
        )
        replaced = {row.replaces_id: row.code for row in rows if row.replaces_id and row.sealed_at is not None}
        return tuple(document_header(row, replaced_by_code=replaced.get(row.pk, "")) for row in rows)

    @service_method(read_only=True, since="0.1.0")
    def verify_document(self, *, actor: Any, document_id: UUID) -> SealCheck:
        """Recompute the seal of a document from the stored content.

        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound para documento inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        from skeleton.records.sealing import verify_seal

        document = _document(actor, document_id)
        valid = document.sealed_at is not None and verify_seal(document, extra=document_extra(document))
        return SealCheck(
            document.pk,
            document.sealed_at is not None,
            valid,
            document.seal_digest,
            as_utc(document.sealed_at) if document.sealed_at else None,
        )

    # ------------------------------------------------------------------ lab orders (#187)

    @service_method(read_only=False, since="0.4.0")
    def draft_lab_order(
        self,
        *,
        actor: Any,
        chart_id: UUID,
        clinical_indication: str = "",
        encounter_id: UUID | None = None,
        idempotency_key: str,
    ) -> LabOrderInfo:
        """Start a lab order draft written by the actor, from the chart or from one of its encounters.

        Autorização: alteração no arquivo do prontuário; com ``encounter_id``, leitura do atendimento.
        Erros: NotFound para prontuário ou atendimento ilegíveis; Forbidden sem alteração no arquivo;
        InvalidInput para indicação clínica acima de 2.000 caracteres ou atendimento de outro prontuário.
        Efeitos: cria o rascunho com o código da sequência ``med_records.lab_order`` e atualiza o último
        registro do prontuário. A mesma chave devolve o mesmo rascunho.
        """
        from skeleton.service_api.sequences import SequenceService

        from .registration import LAB_ORDER_SEQUENCE

        key = common.key(idempotency_key)
        indication = _indication(clinical_indication)
        sysid = common.deterministic_id("lab_order", actor, key)
        existing = LabOrder.objects.filter(pk=sysid).first()
        if existing is not None:
            return _lab_order_info(actor, existing)
        chart = _chart(actor, chart_id, write=True)
        encounter = None
        if encounter_id is not None:
            encounter = _encounter(actor, encounter_id)
            if encounter.chart_id != chart.pk:
                raise InvalidInput({"encounter_id": [gettext("O atendimento é de outro prontuário.")]})
        common.require_parent(LabOrder, chart, user=actor, action="create")
        number = SequenceService().next_number(actor=actor, key=LAB_ORDER_SEQUENCE)
        order = LabOrder(
            sysid=sysid,
            organization_id=chart.organization_id,
            chart=chart,
            patient_id=chart.patient_id,
            code=number.formatted,
            requested_at=timezone.now(),
            author_id=actor.pk,
            clinical_indication=indication,
            encounter=encounter,
        )
        order.save()
        _mark_entry(chart)
        return _lab_order_info(actor, order)

    @service_method(read_only=False, since="0.4.0")
    def update_lab_order(
        self, *, actor: Any, order_id: UUID, clinical_indication: str, expected_revision: int
    ) -> LabOrderInfo:
        """Change the clinical indication of the actor's lab order draft, with CAS.

        Autorização: alteração no arquivo; só o autor do rascunho.
        Erros: NotFound; Forbidden; InvalidInput para indicação acima de 2.000 caracteres;
        Conflict("issued") ou Conflict("stale_revision").
        Efeitos: grava o que mudou.
        """
        indication = _indication(clinical_indication)
        order = _own_lab_order_draft(actor, order_id, expected_revision)
        if common.apply_changes(order, {"clinical_indication": indication}):
            _mark_entry(order.chart)
        return _lab_order_info(actor, order)

    @service_method(read_only=False, since="0.4.0")
    def add_lab_order_items(
        self,
        *,
        actor: Any,
        order_id: UUID,
        panel_code: str | None = None,
        marker_refs: tuple[str, ...] = (),
        exam_codes: tuple[str, ...] = (),
        expected_revision: int,
    ) -> LabOrderInfo:
        """Add to the actor's lab order draft the markers of a panel, loose markers, TUSS exams, or any of them.

        O painel é procurado pelo código entre os que o ator vê no arquivo (o próprio ativo, pessoal
        antes do compartilhado, vence o do catálogo); cada item fotografa a referência, o código e o
        nome do marcador e, quando veio de um painel, o código e o nome dele. Um marcador que o pedido
        já tem não se repete. Com ``register_lab_scope`` de apps ativas, o painel e cada marcador
        precisam estar na interseção das regras.
        Autorização: alteração no arquivo; só o autor do rascunho; as regras de escopo do pedido.
        Erros: NotFound; Forbidden para quem não é o autor; Forbidden("lab_scope") para painel ou
        marcador fora do escopo (nada é gravado); InvalidInput sem painel, marcador nem exame, para painel
        desconhecido ou sem marcador disponível, marcador desconhecido, malformado ou desativado, exame da
        TUSS desconhecido e mais de 100 exames no pedido; Conflict("issued") ou Conflict("stale_revision").
        Um exame da TUSS (``exam_codes``, desde 0.13.0, #353) entra com a referência ``t:<código>``, o
        código como ``marker_code`` e o termo seguido de "(TUSS <código>)" como nome; o escopo o confere
        pelo código TUSS. Resultado não é lançado por exame da TUSS: segue por marcador.
        Efeitos: grava os itens novos no fim do pedido e sobe a revisão do pedido.
        """

        if panel_code is not None and not isinstance(panel_code, str):
            raise InvalidInput({"panel_code": [gettext("Painel desconhecido.")]})
        if not isinstance(marker_refs, tuple) or len(marker_refs) > LAB_ORDER_ITEMS:
            raise InvalidInput({"marker_refs": [gettext("Escolha até 100 marcadores.")]})
        if not isinstance(exam_codes, tuple) or len(exam_codes) > LAB_ORDER_ITEMS:
            raise InvalidInput({"exam_codes": [gettext("Escolha até 100 exames.")]})
        if not panel_code and not marker_refs and not exam_codes:
            raise InvalidInput({"marker_refs": [gettext("Escolha um painel ou ao menos um marcador.")]})
        order = _own_lab_order_draft(actor, order_id, expected_revision)
        archive = order.chart.archive
        wanted: list[tuple[Any, str, str]] = []
        if panel_code:
            code, name, markers = _order_panel(actor, archive, panel_code)
            wanted += [(marker, code, name) for marker in markers]
        wanted += [(_usable_marker(actor, archive, ref), "", "") for ref in marker_refs]
        exams = [_usable_exam(code) for code in exam_codes]
        _refuse_outside_scope(
            actor, [(marker.code, code) for marker, code, _name in wanted] + [(exam.code, "") for exam in exams]
        )
        rows = LabOrderItem.objects.filter(order=order)
        present = set(rows.values_list("marker_ref", flat=True))
        position = max(rows.values_list("position", flat=True), default=-1) + 1
        added = 0
        for marker, code, name in wanted:
            ref = _marker_ref(marker)
            if ref in present:
                continue
            if len(present) >= LAB_ORDER_ITEMS:
                raise InvalidInput({"marker_refs": [gettext("Use até 100 exames por pedido.")]})
            common.require_parent(LabOrderItem, order, user=actor, action="create")
            LabOrderItem(
                organization_id=order.organization_id,
                order=order,
                marker_ref=ref,
                marker_code=marker.code,
                marker_name=marker.name,
                panel_code=code,
                panel_name=name,
                position=position,
            ).save()
            present.add(ref)
            position += 1
            added += 1
        for exam in exams:
            ref = f"t:{exam.code}"
            if ref in present:
                continue
            if len(present) >= LAB_ORDER_ITEMS:
                raise InvalidInput({"exam_codes": [gettext("Use até 100 exames por pedido.")]})
            common.require_parent(LabOrderItem, order, user=actor, action="create")
            LabOrderItem(
                organization_id=order.organization_id,
                order=order,
                marker_ref=ref,
                marker_code=exam.code,
                marker_name=tuss_item_name(exam.code, exam.term),
                position=position,
            ).save()
            present.add(ref)
            position += 1
            added += 1
        if added:
            _touch_order(order)
        return _lab_order_info(actor, order)

    @service_method(read_only=False, since="0.4.0")
    def remove_lab_order_item(
        self, *, actor: Any, order_id: UUID, item_id: UUID, expected_revision: int
    ) -> LabOrderInfo:
        """Remove one marker of the actor's lab order draft.

        Autorização: alteração no arquivo; só o autor do rascunho.
        Erros: NotFound (inclusive item de outro pedido); Forbidden; Conflict("issued") ou
        Conflict("stale_revision").
        Efeitos: exclusão lógica do item e nova revisão do pedido.
        """
        order = _own_lab_order_draft(actor, order_id, expected_revision)
        row = LabOrderItem.objects.filter(order=order, pk=as_uuid(item_id, field="item_id")).first()
        if row is None:
            raise NotFound()
        row.delete()
        _touch_order(order)
        return _lab_order_info(actor, order)

    @service_method(read_only=False, since="0.4.0")
    def issue_lab_order(self, *, actor: Any, order_id: UUID, expected_revision: int) -> LabOrderInfo:
        """Issue the actor's lab order: the canonical text becomes an exam request document, issued and sealed.

        O texto é o de ``labs.lab_order_text`` (itens agrupados por painel, depois a indicação clínica),
        o mesmo para o mesmo pedido; o documento nasce por ``draft_document`` e é emitido por
        ``issue_document``, então aparece entre os documentos do prontuário e pode ser substituído.
        As regras de ``register_lab_scope`` são conferidas de novo.
        Autorização: alteração no arquivo; só o autor do rascunho; as regras de escopo do pedido.
        Erros: NotFound; Forbidden para quem não é o autor; Forbidden("lab_scope") para item fora do
        escopo; Conflict("empty") sem exame; Conflict("professional_required") sem ficha de
        profissional com conselho; Conflict("issued") ou Conflict("stale_revision").
        Efeitos: cria e emite o documento (publica ``document_issued``), grava a emissão no pedido, sela o
        pedido com os itens e publica ``lab_order_issued`` (sem indicação nem marcadores).
        """
        from applications.med_scheduling.service_api import SchedulingService
        from skeleton.records.sealing import seal_record
        from skeleton.service_api.events import EventService

        from .labs import OrderLine, lab_order_text

        order = _own_lab_order_draft(actor, order_id, expected_revision)
        items = list(LabOrderItem.objects.filter(order=order).order_by("position", "sysid"))
        if not items:
            raise Conflict("empty", gettext("O pedido não tem nenhum exame."))
        professional = SchedulingService().my_professional(actor=actor)
        if professional is None or not professional.council_label:
            raise Conflict("professional_required", gettext("Só um profissional com conselho cadastrado emite."))
        _refuse_outside_scope(actor, [(item.marker_code, item.panel_code) for item in items])
        text = lab_order_text(
            [OrderLine(item.marker_name, item.panel_code, item.panel_name) for item in items],
            indication=order.clinical_indication,
        )
        draft = self.draft_document(
            actor=actor,
            chart_id=order.chart_id,
            kind=EXAM_REQUEST,
            body=text,
            encounter_id=order.encounter_id,
            idempotency_key=f"lab-order:{order.pk}",
        )
        # The text of the order comes from the catalog: the allergy warning of the documents (#198) is not asked.
        document = _issue_document(actor, _own_document_draft(actor, draft.header.sysid, draft.header.revision))
        order.status = LabOrder.Status.ISSUED
        order.document_id = document.pk
        order.requested_at = document.issued_at or timezone.now()
        order.save(update_fields={"status", "document", "requested_at"})
        current = LabOrder.objects.get(pk=order.pk)
        sealed = seal_record(current, user=actor, expected_revision=current.revision, extra=lab_order_extra(current))
        EventService().publish(
            actor=actor,
            event_type="med_records.lab_order_issued",
            record_id=sealed.pk,
            data=(
                ("code", sealed.code),
                ("chart", str(sealed.chart_id)),
                ("patient", str(sealed.patient_id)),
                ("document", str(sealed.document_id)),
                ("seal_digest", sealed.seal_digest),
            ),
        )
        return _lab_order_info(actor, sealed)

    @service_method(read_only=False, since="0.5.0")
    def discard_lab_order(self, *, actor: Any, order_id: UUID, expected_revision: int) -> LabOrderInfo:
        """Discard the actor's lab order draft (#201): it leaves the lists and is never deleted.

        O pedido passa a ``discarded`` com os itens e o número que consumiu; não volta a ser
        rascunho, não é emitido nem recebe resultados.
        Autorização: alteração no arquivo; só o autor do rascunho.
        Erros: NotFound; Forbidden para quem não é o autor; Conflict("issued") para pedido emitido;
        Conflict("discarded") para pedido já descartado; Conflict("stale_revision").
        Efeitos: grava a situação; nenhum evento.
        """
        order = _own_lab_order_draft(actor, order_id, expected_revision)
        order.status = LabOrder.Status.DISCARDED
        order.save(update_fields={"status"})
        return _lab_order_info(actor, order)

    @service_method(read_only=True, since="0.4.0")
    def lab_orders(self, *, actor: Any, chart_id: UUID) -> tuple[LabOrderHeader, ...]:
        """Headers of the chart's lab orders, newest first, without indication nor items.

        Rascunhos aparecem a todos os leitores do arquivo, marcados como rascunho; os descartados
        (#201) não aparecem.
        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound para prontuário ilegível.
        Efeitos: nenhum.
        """
        from django.db.models import Count

        chart = _chart(actor, chart_id)

        def load() -> tuple[LabOrderHeader, ...]:
            rows = list(
                common.authorized(LabOrder, user=actor, action="read")
                .filter(chart=chart)
                .exclude(status=LabOrder.Status.DISCARDED)
                .order_by("-requested_at", "-sysid")[:200]
            )
            common.keep_readable_rows(LabOrder, rows)
            counts: dict[UUID, int] = {}
            if rows:  # #372: without orders there is no item to count, nor an authorized queryset to build.
                counts = dict(
                    common.authorized(LabOrderItem, user=actor, action="read")
                    .filter(order_id__in=[row.pk for row in rows])
                    .values("order_id")
                    .annotate(total=Count("sysid"))
                    .values_list("order_id", "total")
                )
            return tuple(lab_order_header(row, item_count=counts.get(row.pk, 0)) for row in rows)

        # The editor asks for them for its lab order and for "Para o paciente" (#464).
        return request_memo("med_records.lab_orders", chart.pk, load)

    @service_method(read_only=True, since="0.4.0")
    def lab_order(self, *, actor: Any, order_id: UUID, printing: bool = False) -> LabOrderInfo:
        """One lab order with its indication, items and, once issued, the document's text.

        A leitura (ou a impressão, com ``printing``) vai para a trilha do prontuário.
        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound para pedido inexistente, de outra organização ou ilegível.
        Efeitos: registra a leitura ou a impressão na trilha do prontuário.
        """
        from .trail import record_access

        order = _lab_order(actor, order_id)
        record_access(actor, order.chart, "print_lab_order" if printing else "view_lab_order", order)
        return _lab_order_info(actor, order)

    # ------------------------------------------------------------------ lab results (#188)

    @service_method(read_only=False, since="0.4.0")
    def draft_lab_results(
        self,
        *,
        actor: Any,
        chart_id: UUID,
        collected_on: date,
        lab_name: str = "",
        order_id: UUID | None = None,
        attachment_id: UUID | None = None,
        pregnancy: str | None = None,
        idempotency_key: str,
    ) -> LabResultSetInfo:
        """Start a draft of lab results of one collection, written by the actor, loose or from an issued lab order.

        O conjunto fotografa o sexo e a idade em meses no dia da coleta, lidos do cadastro pelo
        ``PatientService`` (sem data de nascimento, a idade fica vazia e só faixas sem idade se
        aplicam), e a gestação: a resposta de um provedor ``register_pregnancy_status_provider``
        ativo vence; sem provedor que responda, vale ``pregnancy`` (``none``, ``t1``, ``t2``, ``t3``;
        vazio é ``none``), e no sexo masculino é sempre ``none``. Com ``order_id``, os marcadores do
        pedido aparecem como pendentes até receberem resultado.
        Autorização: alteração no arquivo do prontuário; leitura do cadastro do paciente; o anexo é do prontuário.
        Erros: NotFound para prontuário ou paciente ilegíveis; Forbidden sem alteração no arquivo;
        InvalidInput para data de coleta ausente, futura ou antes do nascimento, laboratório acima de
        120 caracteres, gestação fora das opções (ou um trimestre no sexo masculino), pedido
        desconhecido, de outro prontuário ou em rascunho e anexo que não é do prontuário.
        Efeitos: cria o rascunho com o código da sequência ``med_records.lab_results`` e atualiza o
        último registro do prontuário. A mesma chave devolve o mesmo rascunho.
        """
        from skeleton.service_api.sequences import SequenceService

        from .registration import LAB_RESULTS_SEQUENCE

        key = common.key(idempotency_key)
        sysid = common.deterministic_id("lab_results", actor, key)
        existing = LabResultSet.objects.filter(pk=sysid).first()
        if existing is not None:
            return _lab_results_info(actor, existing)
        collected = _collected_on(actor, collected_on)
        name = _lab_name(lab_name)
        chart = _chart(actor, chart_id, write=True)
        order = _order_for_results(actor, chart, order_id)
        attachment = _chart_attachment(actor, chart, attachment_id)
        sex, age_months = _patient_photo(actor, chart, collected)
        situation = _pregnancy_photo(actor, chart, sex, collected, pregnancy)
        common.require_parent(LabResultSet, chart, user=actor, action="create")
        number = SequenceService().next_number(actor=actor, key=LAB_RESULTS_SEQUENCE)
        result_set = LabResultSet(
            sysid=sysid,
            organization_id=chart.organization_id,
            chart=chart,
            patient_id=chart.patient_id,
            code=number.formatted,
            author_id=actor.pk,
            collected_on=collected,
            lab_name=name,
            order=order,
            attachment=attachment,
            sex=sex,
            age_months=age_months,
            pregnancy=situation,
        )
        result_set.save()
        _mark_entry(chart)
        return _lab_results_info(actor, result_set)

    @service_method(read_only=False, since="0.4.0")
    def set_lab_result(
        self,
        *,
        actor: Any,
        result_set_id: UUID,
        marker_ref: str,
        value: str | Decimal | int | None = None,
        value_text: str = "",
        range_choice: str | None = None,
        expected_revision: int,
    ) -> LabResultSetInfo:
        """Write (or rewrite) the result of one marker in the actor's draft, photographing the reference range.

        ``value`` é um decimal (texto com vírgula ou ponto, ``Decimal`` ou inteiro; nunca ``float``),
        gravado em texto canônico com ponto; ``value_text`` é o resultado qualitativo ou uma nota do
        laudo (até 200 caracteres). Sem ``value`` nem ``value_text``, o resultado do marcador sai do
        conjunto. A faixa é a sugerida para as fotografias do conjunto e o laboratório dele (a do
        laboratório da clínica vence a do catálogo), ou ``range_choice``: a referência de outra faixa
        do marcador (``g:``/``a:``, de ``lab_ranges``) ou ``"none"`` (sem faixa). Os limites, o rótulo
        e a fonte da faixa são copiados no resultado, e a marcação (``low``, ``normal``, ``high``,
        ``unknown``) compara o valor com essa cópia, limites inclusive.
        Autorização: alteração no arquivo; só o autor do rascunho.
        Erros: NotFound; Forbidden para quem não é o autor; InvalidInput para valor que não é número
        com até quatro casas, texto acima de 200 caracteres, marcador desconhecido, malformado ou
        desativado, faixa que não é do marcador e mais de 100 resultados (a mensagem nunca repete o
        valor); Conflict("confirmed") ou Conflict("stale_revision").
        Efeitos: grava o resultado (ou a exclusão lógica dele) e sobe a revisão do conjunto.
        """

        from .labs import decimal_text, parse_decimal, result_flag

        errors: dict[str, list[str]] = {}
        number = None
        try:
            number = parse_decimal(value)
        except ValueError:
            errors["value"] = [gettext("Use um número com até quatro casas decimais, com vírgula ou ponto.")]
        if not isinstance(value_text, str) or len(value_text.strip()) > VALUE_TEXT_LENGTH:
            errors["value_text"] = [gettext("Use até %(limit)s caracteres.") % {"limit": VALUE_TEXT_LENGTH}]
        if range_choice is not None and not isinstance(range_choice, str):
            errors["range_choice"] = [gettext("Faixa de referência desconhecida para este marcador.")]
        if errors:
            raise InvalidInput(errors)
        text = " ".join(value_text.split())
        result_set = _own_lab_results_draft(actor, result_set_id, expected_revision)
        archive = result_set.chart.archive
        marker = _result_marker(actor, archive, marker_ref)
        current = _existing_result(result_set, marker)
        if number is None and not text:
            if current is not None:
                current.delete()
                _touch_results(result_set)
            return _lab_results_info(actor, result_set)
        if isinstance(marker, ArchiveLabMarker) and not marker.is_active:
            raise InvalidInput({"marker_ref": [gettext("Marcador desativado.")]})
        if range_choice is None:
            row = _suggested_range(
                actor,
                archive,
                marker,
                sex=result_set.sex,
                age_months=result_set.age_months,
                pregnancy=result_set.pregnancy,
                lab_name=result_set.lab_name,
            )
        else:
            row = _chosen_range(actor, archive, marker, range_choice)
        photo = _range_photo(row)
        values = {
            "value": decimal_text(number),
            "value_text": text,
            **photo,
            "flag": result_flag(number, parse_decimal(photo["range_low"]), parse_decimal(photo["range_high"])),
        }
        if current is None:
            rows = LabResult.objects.filter(result_set=result_set)
            if rows.count() >= LAB_RESULTS_LIMIT:
                raise InvalidInput({"marker_ref": [gettext("Use até 100 resultados por conjunto.")]})
            common.require_parent(LabResult, result_set, user=actor, action="create")
            LabResult(
                organization_id=result_set.organization_id,
                result_set=result_set,
                marker_ref=_marker_ref(marker),
                marker_code=marker.code,
                marker_name=marker.name,
                unit=marker.unit,
                position=max(rows.values_list("position", flat=True), default=-1) + 1,
                **values,
            ).save()
            _touch_results(result_set)
        elif common.apply_changes(current, values):
            _touch_results(result_set)
        return _lab_results_info(actor, result_set)

    @service_method(read_only=False, since="0.4.0")
    def confirm_lab_results(self, *, actor: Any, result_set_id: UUID, expected_revision: int) -> LabResultSetInfo:
        """Confirm the actor's draft: the set is sealed with its results and the ranges photographed in them.

        Autorização: alteração no arquivo; só o autor do rascunho.
        Erros: NotFound; Forbidden para quem não é o autor; Conflict("empty") sem resultado;
        Conflict("superseded") para a correção de um conjunto que outra correção confirmada já
        substituiu; Conflict("confirmed") ou Conflict("stale_revision").
        Efeitos: grava ``confirmed`` e a hora, sela o conjunto com os resultados e publica
        ``lab_results_confirmed`` com ``code``, ``chart``, ``patient``, ``status``, ``supersedes`` e
        ``seal_digest`` (nunca marcador, valor nem faixa). Com pedido de outra pessoa, avisa quem pediu
        (``med_records.lab_results_ready``, #464) só com o código do conjunto.
        """
        from skeleton.records.sealing import seal_record
        from skeleton.service_api.events import EventService

        result_set = _own_lab_results_draft(actor, result_set_id, expected_revision)
        if not LabResult.objects.filter(result_set=result_set).exists():
            raise Conflict("empty", gettext("O conjunto não tem nenhum resultado."))
        if (
            result_set.supersedes_id is not None
            and LabResultSet.objects.filter(
                supersedes_id=result_set.supersedes_id, status=LabResultSet.Status.CONFIRMED
            ).exists()
        ):
            raise Conflict("superseded", gettext("Esses resultados já foram corrigidos por outro conjunto."))
        result_set.status = LabResultSet.Status.CONFIRMED
        result_set.confirmed_at = timezone.now()
        result_set.save(update_fields={"status", "confirmed_at"})
        current = LabResultSet.objects.get(pk=result_set.pk)
        sealed = seal_record(current, user=actor, expected_revision=current.revision, extra=lab_results_extra(current))
        EventService().publish(
            actor=actor,
            event_type="med_records.lab_results_confirmed",
            record_id=sealed.pk,
            data=(
                ("code", sealed.code),
                ("chart", str(sealed.chart_id)),
                ("patient", str(sealed.patient_id)),
                ("status", sealed.status),
                ("supersedes", str(sealed.supersedes_id) if sealed.supersedes_id is not None else None),
                ("seal_digest", sealed.seal_digest),
            ),
        )
        _notify_lab_results(actor, sealed)
        _mark_entry(PatientChart.objects.get(pk=sealed.chart_id))
        return _lab_results_info(actor, sealed)

    @service_method(read_only=False, since="0.4.0")
    def supersede_lab_results(self, *, actor: Any, result_set_id: UUID, idempotency_key: str) -> LabResultSetInfo:
        """Start a draft that corrects a confirmed set: the same collection, photographs and results, to change.

        O conjunto confirmado não muda; o rascunho novo (``supersedes``) copia a data, o laboratório,
        o pedido, o anexo, as fotografias e os resultados com as faixas fotografadas, e cada
        resultado regravado tem a faixa sugerida de novo. Confirmada a correção, o conjunto antigo
        aparece como corrigido e sai da evolução do marcador.
        Autorização: alteração no arquivo do conjunto.
        Erros: NotFound; Forbidden sem alteração no arquivo; Conflict("not_confirmed") para conjunto
        em rascunho; Conflict("superseded") para conjunto já corrigido (corrija o mais recente).
        Efeitos: cria o rascunho com um código novo. A mesma chave devolve o mesmo rascunho.
        """
        from skeleton.service_api.sequences import SequenceService

        from .registration import LAB_RESULTS_SEQUENCE

        key = common.key(idempotency_key)
        sysid = common.deterministic_id("lab_results_correction", actor, key)
        existing = LabResultSet.objects.filter(pk=sysid).first()
        if existing is not None:
            return _lab_results_info(actor, existing)
        original = _lab_result_set(actor, result_set_id, write=True)
        if original.sealed_at is None:
            raise Conflict("not_confirmed", gettext("Só um conjunto confirmado é corrigido."))
        if _correction_codes(actor, [original.pk]):
            raise Conflict(
                "superseded", gettext("Esses resultados já foram corrigidos; corrija o conjunto mais recente.")
            )
        common.require_parent(LabResultSet, original.chart, user=actor, action="create")
        number = SequenceService().next_number(actor=actor, key=LAB_RESULTS_SEQUENCE)
        correction = LabResultSet(
            sysid=sysid,
            organization_id=original.organization_id,
            chart_id=original.chart_id,
            patient_id=original.patient_id,
            code=number.formatted,
            author_id=actor.pk,
            collected_on=original.collected_on,
            lab_name=original.lab_name,
            order_id=original.order_id,
            attachment=original.attachment,
            sex=original.sex,
            age_months=original.age_months,
            pregnancy=original.pregnancy,
            source=original.source,
            supersedes=original,
        )
        correction.save()
        copied = ("marker_ref", "marker_code", "marker_name", "unit", "value", "value_text", "flag", "position")
        for row in LabResult.objects.filter(result_set=original).order_by("position", "sysid"):
            common.require_parent(LabResult, correction, user=actor, action="create")
            LabResult(
                organization_id=correction.organization_id,
                result_set=correction,
                **{name: getattr(row, name) for name in copied},
                **{name: getattr(row, name) for name in _NO_PHOTO},
            ).save()
        _mark_entry(PatientChart.objects.get(pk=original.chart_id))
        return _lab_results_info(actor, correction)

    @service_method(read_only=True, since="0.4.0")
    def lab_results(self, *, actor: Any, chart_id: UUID) -> tuple[LabResultSetHeader, ...]:
        """Headers of the chart's lab result sets, newest collection first, without results nor photographs.

        Rascunhos aparecem a todos os leitores do arquivo, marcados como rascunho; um conjunto
        corrigido traz o código da correção confirmada.
        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound para prontuário ilegível.
        Efeitos: nenhum.
        """
        from django.db.models import Count

        chart = _chart(actor, chart_id)
        readable = common.authorized(LabResultSet, user=actor, action="read")
        rows = list(
            readable.filter(chart=chart)
            .only(*LAB_RESULT_SET_HEADER_FIELDS)
            .order_by("-collected_on", "-created_at", "-sysid")[:LAB_RESULT_SETS]
        )
        ids = [row.pk for row in rows]
        counts: dict[UUID, int] = {}
        corrections: dict[UUID, str] = {}
        if ids:  # #372: without sets there is nothing to count nor to correct.
            counts = dict(
                common.authorized(LabResult, user=actor, action="read")
                .filter(result_set_id__in=ids)
                .values("result_set_id")
                .annotate(total=Count("sysid"))
                .values_list("result_set_id", "total")
            )
            if len(rows) < LAB_RESULT_SETS:
                # Every set of the chart is here, and a correction is of the same chart (#464).
                confirmed = [row for row in rows if row.supersedes_id and row.confirmed_at is not None]
                confirmed.sort(key=lambda row: row.confirmed_at, reverse=True)
                corrections = {
                    row.supersedes_id: row.code for row in confirmed if row.status == LabResultSet.Status.CONFIRMED
                }
            else:
                corrections = _correction_codes(actor, ids, readable=readable)
        return tuple(
            lab_result_set_header(
                row, result_count=counts.get(row.pk, 0), superseded_by_code=corrections.get(row.pk, "")
            )
            for row in rows
        )

    @service_method(read_only=True, since="0.4.0")
    def lab_result_set(self, *, actor: Any, result_set_id: UUID) -> LabResultSetInfo:
        """One lab result set with its photographs, results and, in a draft from an order, the pending markers.

        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound para conjunto inexistente, de outra organização ou ilegível.
        Efeitos: registra a leitura na trilha do prontuário (``view_lab_results``).
        """
        from .trail import record_access

        result_set = _lab_result_set(actor, result_set_id)
        record_access(actor, result_set.chart, "view_lab_results", result_set)
        return _lab_results_info(actor, result_set)

    @service_method(read_only=True, since="0.32.0")
    def ordered_lab_results(self, *, actor: Any, seen: bool = False, limit: int = 50) -> tuple[OrderedLabResults, ...]:
        """The results of the exams the actor ordered, "Exames novos" (#464): the ones to see, or the ones seen.

        Só conjuntos confirmados que respondem a um pedido do ator, num arquivo que ele lê, e que
        nenhuma correção confirmada substituiu; a correção é um conjunto novo e volta à lista. O que
        o próprio ator confirmou conta como visto. Os por ver vêm com os fora da faixa primeiro e,
        depois, o que chegou antes; os vistos, do mais recente ao mais antigo.
        Autorização: leitura do arquivo do prontuário de cada conjunto; sem arquivo, a lista é vazia.
        Erros: InvalidInput para ``limit`` fora de 1 a 100.
        Efeitos: registra a leitura de cada conjunto na trilha do prontuário dele (``view_lab_results``).
        """
        from django.core.exceptions import PermissionDenied
        from django.db.models import Exists, OuterRef

        from .trail import record_chart_accesses

        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise InvalidInput({"limit": [gettext("Informe um limite de 1 a 100.")]})
        out = LabResult.objects.filter(result_set_id=OuterRef("pk"), flag__in=(LabResult.Flag.LOW, LabResult.Flag.HIGH))
        try:
            found = _ordered_sets(actor, seen=bool(seen)).select_related("chart").annotate(altered=Exists(out))
        except PermissionDenied:
            return ()
        order = ("-confirmed_at", "-sysid") if seen else ("-altered", "confirmed_at", "sysid")
        rows = list(found.order_by(*order)[:limit])
        if not rows:
            return ()
        ids = [row.pk for row in rows]
        results: dict[UUID, list[LabResult]] = {}
        readable = common.authorized(LabResult, user=actor, action="read").filter(result_set_id__in=ids)
        for item in readable.order_by("position", "sysid"):
            results.setdefault(item.result_set_id, []).append(item)
        marks: dict[UUID, datetime] = {}
        if seen:
            marks = dict(
                LabResultSeen.objects.filter(result_set_id__in=ids, person_id=actor.pk).values_list(
                    "result_set_id", "seen_at"
                )
            )
        record_chart_accesses(actor, "view_lab_results", [(row.chart, row) for row in rows])
        flags = (LabResult.Flag.LOW, LabResult.Flag.HIGH)
        listed = []
        for row in rows:
            own = sorted(results.get(row.pk, []), key=lambda item: item.flag not in flags)
            when = marks.get(row.pk, row.confirmed_at) if seen else None
            listed.append(
                OrderedLabResults(
                    lab_result_set_header(row, result_count=len(own)),
                    tuple(lab_result_info(item) for item in own),
                    sum(1 for item in own if item.flag in flags),
                    as_utc(when) if when is not None else None,
                )
            )
        return tuple(listed)

    @service_method(read_only=True, since="0.32.0")
    def new_lab_results(self, *, actor: Any) -> NewLabResults:
        """How many results of the actor's orders wait to be seen (#464), for the home and the tabs.

        Autorização: a de ``ordered_lab_results``; sem arquivo que o ator leia, zero.
        Erros: nenhum.
        Efeitos: nenhum (só contagem, sem exame, valor nem paciente).
        """
        from django.core.exceptions import PermissionDenied
        from django.db.models import Count, Min

        def load() -> NewLabResults:
            try:
                sets = _ordered_sets(actor, seen=False)
                found = LabResult.objects.filter(result_set__in=sets).aggregate(
                    sets=Count("result_set", distinct=True),
                    results=Count("sysid"),
                    since=Min("result_set__confirmed_at"),
                )
            except PermissionDenied:
                return NewLabResults(0, 0, None)
            since = found["since"]
            return NewLabResults(found["sets"], found["results"], as_utc(since) if since is not None else None)

        return request_memo("med_records.new_lab_results", getattr(actor, "pk", None), load)

    @service_method(read_only=False, since="0.32.0")
    def mark_lab_results_seen(self, *, actor: Any, result_set_id: UUID) -> datetime:
        """Mark a confirmed set as seen by the actor, who ordered the exams (#464); returns when it was seen.

        A marca diz quem viu e quando e nunca muda: repetir devolve a primeira. Ela não altera o
        resultado, que é selado, nem o que os outros veem.
        Autorização: leitura do arquivo do prontuário, e ser quem pediu os exames.
        Erros: NotFound para conjunto inexistente, de outra organização ou ilegível; Forbidden para
        quem não pediu os exames; Conflict("not_confirmed") para conjunto em rascunho.
        Efeitos: grava a marca, que tira o conjunto dos exames novos do ator.
        """
        from django.db import IntegrityError, transaction

        result_set = _lab_result_set(actor, result_set_id)
        order = result_set.order
        if order is None or order.author_id != actor.pk:
            raise Forbidden(gettext("Só quem pediu o exame marca o resultado como visto."))
        if result_set.sealed_at is None:
            raise Conflict("not_confirmed", gettext("O resultado ainda está em rascunho."))
        seen = _seen_at(actor, result_set)
        if seen is not None:
            return seen
        now = timezone.now()
        try:
            with transaction.atomic():
                LabResultSeen(
                    organization_id=result_set.organization_id,
                    result_set=result_set,
                    person_id=actor.pk,
                    seen_at=now,
                ).save()
        except IntegrityError:  # The other tab marked it first: its mark is the one that counts.
            return _seen_at(actor, result_set) or as_utc(now)
        return as_utc(now)

    @service_method(read_only=True, since="0.32.0")
    def lab_previous_results(self, *, actor: Any, result_set_id: UUID) -> tuple[tuple[str, LabPoint], ...]:
        """The result each exam of the set had in the collection before it (#464), as ``(marker_ref, point)``.

        Só dos conjuntos confirmados em uso do mesmo prontuário coletados antes; um exame do catálogo
        junta o mesmo código em todas as versões, e o que nunca foi medido não vem.
        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound para conjunto inexistente, de outra organização ou ilegível.
        Efeitos: registra a leitura na trilha do prontuário (``view_lab_results``, alvo o prontuário).
        """
        from .trail import record_access

        result_set = _lab_result_set(actor, result_set_id)
        before = {
            pk: row
            for pk, row in _live_sets(actor, result_set.chart).items()
            if row.collected_on < result_set.collected_on
        }
        if not before:
            return ()

        def exam(row: LabResult) -> tuple[str, str]:
            return ("g", row.marker_code) if row.marker_ref.startswith("g:") else ("a", row.marker_ref)

        newest: dict[tuple[str, str], LabResult] = {}
        for row in common.authorized(LabResult, user=actor, action="read").filter(result_set_id__in=list(before)):
            current = newest.get(exam(row))
            if current is None or _set_order(before[row.result_set_id]) > _set_order(before[current.result_set_id]):
                newest[exam(row)] = row
        pairs = []
        for item in _result_rows(actor, result_set):
            row = newest.get(exam(item))
            if row is None:
                continue
            of = before[row.result_set_id]
            pairs.append(
                (
                    item.marker_ref,
                    LabPoint(
                        of.pk,
                        of.code,
                        of.collected_on,
                        row.value,
                        row.value_text,
                        row.unit,
                        row.flag,
                        row.range_low,
                        row.range_high,
                        row.range_label,
                    ),
                )
            )
        if pairs:
            record_access(actor, result_set.chart, "view_lab_results", result_set.chart)
        return tuple(pairs)

    @service_method(read_only=True, since="0.32.0")
    def lab_order_results(self, *, actor: Any, order_id: UUID) -> tuple[LabOrderResult, ...]:
        """Which exams of a lab order already have a result, and in which set (#464).

        Vale o conjunto confirmado em uso mais recente que respondeu ao pedido; exame sem resultado
        não vem.
        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound para pedido inexistente, de outra organização ou ilegível.
        Efeitos: registra a leitura de cada conjunto na trilha do prontuário (``view_lab_results``).
        """
        from .trail import record_accesses

        order = _lab_order(actor, order_id)
        live = {pk: row for pk, row in _live_sets(actor, order.chart).items() if row.order_id == order.pk}
        if not live:
            return ()
        newest: dict[str, LabResult] = {}
        for row in common.authorized(LabResult, user=actor, action="read").filter(result_set_id__in=list(live)):
            # An exam of the catalog keeps its code in every version; the clinic's own has its reference.
            exam = row.marker_code if row.marker_ref.startswith("g:") else row.marker_ref
            current = newest.get(exam)
            if current is None or _set_order(live[row.result_set_id]) > _set_order(live[current.result_set_id]):
                newest[exam] = row
        found = []
        items = common.authorized(LabOrderItem, user=actor, action="read").filter(order=order)
        for item in items.order_by("position", "sysid"):
            row = newest.get(item.marker_code if item.marker_ref.startswith("g:") else item.marker_ref)
            if row is not None:
                of = live[row.result_set_id]
                found.append(LabOrderResult(item.marker_ref, of.pk, of.collected_on, row.flag))
        used = list(dict.fromkeys(item.result_set_id for item in found))
        record_accesses(actor, order.chart, "view_lab_results", [live[pk] for pk in used])
        return tuple(found)

    @service_method(read_only=True, since="0.4.0")
    def lab_marker_history(self, *, actor: Any, chart_id: UUID, marker_ref: str) -> tuple[LabPoint, ...]:
        """The results of one marker in the chart's confirmed sets, oldest collection first.

        Um conjunto corrigido por outro confirmado sai da evolução (vale a correção); rascunhos não
        entram. Um marcador do catálogo junta os resultados do mesmo código em qualquer versão.
        Autorização: leitura do arquivo do prontuário; um marcador próprio só do mesmo arquivo.
        Erros: NotFound para prontuário ou marcador ilegíveis; InvalidInput para referência malformada.
        Efeitos: registra a leitura na trilha do prontuário (``view_lab_results``, alvo o prontuário).
        """
        from .trail import record_access

        chart = _chart(actor, chart_id)
        marker = _lab_marker(actor, chart.archive, marker_ref)
        points = _marker_points(actor, marker, _live_sets(actor, chart))
        record_access(actor, chart, "view_lab_results", chart)
        return points

    @service_method(read_only=True, since="0.4.0")
    def lab_evolution(self, *, actor: Any, chart_id: UUID, marker_ref: str) -> LabEvolution:
        """The history of one marker (``lab_marker_history``) with its code, name and unit, for the chart page (#189).

        Um marcador do catálogo traz o nome e a unidade da versão corrente e a referência dela; os
        pontos guardam a unidade de cada resultado.
        Autorização: leitura do arquivo do prontuário; um marcador próprio só do mesmo arquivo.
        Erros: NotFound para prontuário ou marcador ilegíveis; InvalidInput para referência malformada.
        Efeitos: registra a leitura na trilha do prontuário (``view_lab_results``, alvo o prontuário).
        """
        from .trail import record_access

        chart = _chart(actor, chart_id)
        marker = _lab_marker(actor, chart.archive, marker_ref)
        points = _marker_points(actor, marker, _live_sets(actor, chart))
        record_access(actor, chart, "view_lab_results", chart)
        return LabEvolution(chart.pk, _marker_ref(marker), marker.code, marker.name, marker.unit, points)

    @service_method(read_only=True, since="0.4.0")
    def lab_table(self, *, actor: Any, chart_id: UUID, columns: int = 8) -> LabTable:
        """The chart's results as markers by collection, for the "Exames" tab (#189).

        As colunas são as ``columns`` coletas mais recentes entre os conjuntos confirmados que
        nenhuma correção confirmada substituiu (os da evolução), da mais antiga para a mais recente.
        Conjuntos coletados no mesmo dia dividem a coluna enquanto não têm exame em comum (#201);
        com exame repetido, o dia ganha outra coluna, com o laboratório no cabeçalho.
        Cada linha é um marcador que tem resultado em algum desses conjuntos (um do catálogo junta o
        mesmo código em todas as versões), com o resultado de cada coluna, a tendência entre os dois
        últimos valores numéricos e a marcação do resultado mais recente; rascunhos não entram. As
        linhas vêm agrupadas pelo painel em que o exame foi pedido (no conjunto mais recente que veio
        de um pedido) ou, sem pedido, pelo grupo do marcador no catálogo ("Lipídios", "Tireoide");
        os grupos por nome, os exames sem nenhum dos dois por último, e dentro do grupo por nome.
        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound para prontuário ilegível; InvalidInput para ``columns`` fora de 1 a 24.
        Efeitos: registra a leitura na trilha do prontuário (``view_lab_results``, alvo o prontuário).
        """

        from .labs import day_columns, parse_decimal, trend
        from .trail import record_access

        if type(columns) is not int or not 1 <= columns <= LAB_TABLE_COLUMNS:
            raise InvalidInput({"columns": [gettext("Use de 1 a 24 colunas.")]})
        chart = _chart(actor, chart_id)
        live = _live_sets(actor, chart)
        ordered = sorted(live.values(), key=_set_order)
        groups: dict[tuple[str, str], list[LabResult]] = {}
        exams: dict[UUID, set[tuple[str, str]]] = {}
        for row in common.authorized(LabResult, user=actor, action="read").filter(result_set_id__in=list(live)):
            key = ("g", row.marker_code) if row.marker_ref.startswith("g:") else ("a", row.marker_ref)
            groups.setdefault(key, []).append(row)
            exams.setdefault(row.result_set_id, set()).add(key)
        shown = day_columns([(row.pk, row.collected_on) for row in ordered], exams)[-columns:]
        position = {sysid: index for index, column in enumerate(shown) for sysid in column}
        record_access(actor, chart, "view_lab_results", chart)
        for results in groups.values():
            results.sort(key=lambda item: (_set_order(live[item.result_set_id]), item.position))
        headings = _table_groups(actor, live, groups)
        rows = []
        for key, results in groups.items():
            cells: list[LabCell | None] = [None] * len(shown)
            for item in results:
                if item.result_set_id in position:
                    cells[position[item.result_set_id]] = LabCell(
                        item.result_set_id, item.value, item.value_text, item.unit, item.flag
                    )
            latest = results[-1]
            panel_code, panel_name = headings[key]
            rows.append(
                LabTableRow(
                    latest.marker_ref,
                    latest.marker_code,
                    latest.marker_name,
                    latest.unit,
                    tuple(cells),
                    trend([parse_decimal(item.value) for item in results]),
                    latest.flag,
                    panel_code,
                    panel_name,
                )
            )
        rows.sort(
            key=lambda row: (
                not row.panel_name,
                row.panel_name.casefold(),
                row.panel_code,
                row.marker_name.casefold(),
                row.marker_code,
                row.marker_ref,
            )
        )
        days = [live[column[0]].collected_on for column in shown]
        return LabTable(
            chart.pk,
            tuple(
                LabTableColumn(
                    column[0],
                    live[column[0]].code,
                    live[column[0]].collected_on,
                    tuple(column),
                    tuple(live[sysid].code for sysid in column),
                    # The laboratory tells two columns of the same day apart.
                    ", ".join(dict.fromkeys(live[sysid].lab_name for sysid in column if live[sysid].lab_name))
                    if days.count(live[column[0]].collected_on) > 1
                    else "",
                )
                for column in shown
            ),
            tuple(rows),
            len(ordered),
        )

    @service_method(read_only=True, since="0.4.0")
    def lab_latest_summary(self, *, actor: Any, chart_id: UUID) -> LabSetSummary | None:
        """How many markers have their newest value out of range (#189, #197), without naming any.

        Conta o valor mais recente de cada marcador entre os conjuntos confirmados que nenhuma
        correção substituiu (um do catálogo junta o mesmo código em todas as versões, como na
        tabela): o da coleta mais recente e, na mesma coleta, o confirmado por último. Um conjunto
        novo não esconde o marcador alterado de outro conjunto; o marcador só sai quando um valor
        mais recente dele volta à faixa, e lançar uma coleta mais antiga não muda o valor mais
        novo. Rascunhos não entram. Fora da faixa é ``low`` ou ``high``. ``None`` sem conjunto
        confirmado.
        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound para prontuário ilegível.
        Efeitos: registra a leitura na trilha do prontuário (``view_lab_results``, alvo o prontuário).
        """

        from .trail import record_access

        chart = _chart(actor, chart_id)
        live = _live_sets(actor, chart)
        if not live:
            return None
        # Only what counts (#464): the strip of every page of the patient asks this, over all their results.
        order = {pk: _set_order(row) for pk, row in live.items()}
        newest: dict[tuple[str, str], tuple[tuple, str]] = {}
        rows = common.authorized(LabResult, user=actor, action="read").filter(result_set_id__in=list(live))
        for set_id, code, ref, flag in rows.values_list("result_set_id", "marker_code", "marker_ref", "flag"):
            key = ("g", code) if ref.startswith("g:") else ("a", ref)
            current = newest.get(key)
            if current is None or order[set_id] > current[0]:
                newest[key] = (order[set_id], flag)
        latest = max(live.values(), key=_set_order)
        record_access(actor, chart, "view_lab_results", chart)
        out = sum(1 for _order, flag in newest.values() if flag in (LabResult.Flag.LOW, LabResult.Flag.HIGH))
        return LabSetSummary(latest.pk, latest.code, latest.collected_on, len(newest), out)

    # ------------------------------------------------------------------ exam reports (#357–#362, ADR-009)

    @service_method(read_only=True, since="0.13.0")
    def report_templates(
        self, *, actor: Any, archive_id: UUID, include_inactive: bool = False
    ) -> tuple[ReportTemplateInfo, ...]:
        """The report templates of an archive (#358): the clinic's (current version) and the active apps'.

        Com ``include_inactive``, também os modelos da clínica desativados (a página de cadastro).
        Os modelos de app aparecem só com a app ativa na organização.
        Autorização: leitura do arquivo clínico.
        Erros: NotFound para arquivo ilegível.
        Efeitos: nenhum.
        """
        from .extension import active_report_templates

        archive = _archive(actor, archive_id)
        rows = common.authorized(ArchiveReportTemplate, user=actor, action="read").filter(
            archive=archive, is_current=True
        )
        if not include_inactive:
            rows = rows.filter(is_active=True)
        own = tuple(_archive_template_info(row) for row in rows.order_by("name", "sysid"))
        return own + tuple(_app_template_info(item) for item in active_report_templates(actor))

    @service_method(read_only=True, since="0.13.0")
    def report_template(self, *, actor: Any, template_id: UUID) -> ReportTemplateInfo:
        """One version of a clinic's report template (#358).

        Autorização: leitura do arquivo clínico do modelo.
        Erros: NotFound.
        Efeitos: nenhum.
        """
        return _archive_template_info(_report_template_row(actor, template_id))

    @service_method(read_only=False, since="0.13.0")
    def add_report_template(
        self,
        *,
        actor: Any,
        archive_id: UUID,
        name: str,
        sections: dict[str, str],
        exam_codes: tuple[str, ...] = (),
        phrases: tuple[str, ...] = (),
        idempotency_key: str,
    ) -> ReportTemplateInfo:
        """Add a report template to the archive (#358): technique, findings and conclusion with their default text.

        ``sections`` maps ``technique``, ``findings`` and ``conclusion`` to the default text (omitted is
        empty); ``exam_codes`` are TUSS codes (#353) of the exams it reports, up to 20; ``phrases`` the
        ready sentences, up to 40 of up to 300 characters.
        Autorização: alteração no arquivo e ser o dono dele ou gerir o acesso dele (quem administra o
        prontuário); os outros recebem Forbidden.
        Erros: NotFound; Forbidden; InvalidInput para nome, texto, código TUSS desconhecido ou frase inválida.
        Efeitos: cria a versão 1 do modelo. A mesma chave devolve o mesmo modelo.
        """
        import uuid as uuid_module

        key = common.key(idempotency_key)
        sysid = common.deterministic_id("report_template", actor, key)
        existing = ArchiveReportTemplate.objects.filter(pk=sysid).first()
        if existing is not None:
            return _archive_template_info(existing)
        archive = _template_archive(actor, archive_id)
        values = _template_values(name, sections, exam_codes, phrases)
        common.require_parent(ArchiveReportTemplate, archive, user=actor, action="create")
        row = ArchiveReportTemplate(
            sysid=sysid,
            organization_id=archive.organization_id,
            archive=archive,
            family=uuid_module.uuid4(),
            version=1,
            **values,
        )
        row.save()
        return _archive_template_info(row)

    @service_method(read_only=False, since="0.13.0")
    def update_report_template(
        self,
        *,
        actor: Any,
        template_id: UUID,
        name: str,
        sections: dict[str, str],
        exam_codes: tuple[str, ...] = (),
        phrases: tuple[str, ...] = (),
        expected_revision: int,
    ) -> ReportTemplateInfo:
        """Write the next version of a clinic's report template (#358); the old one does not change.

        Um laudo já emitido, ou em rascunho, continua com a versão de onde saiu.
        Autorização: como ``add_report_template``, no arquivo do modelo.
        Erros: NotFound; Forbidden; InvalidInput; Conflict("not_current") para uma versão antiga;
        Conflict("stale_revision").
        Efeitos: a versão atual deixa de ser a atual e nasce a seguinte, ativa.
        """
        row = _report_template_row(actor, template_id, write=True)
        archive = _template_archive(actor, row.archive_id)
        if not row.is_current:
            raise Conflict("not_current", gettext("Altere a versão atual do modelo."))
        common.check_revision(row, expected_revision)
        values = _template_values(name, sections, exam_codes, phrases)
        row.is_current = False
        row.save(update_fields={"is_current"})
        common.require_parent(ArchiveReportTemplate, archive, user=actor, action="create")
        newer = ArchiveReportTemplate(
            organization_id=row.organization_id, archive=archive, family=row.family, version=row.version + 1, **values
        )
        newer.save()
        return _archive_template_info(newer)

    @service_method(read_only=False, since="0.13.0")
    def deactivate_report_template(
        self, *, actor: Any, template_id: UUID, expected_revision: int
    ) -> ReportTemplateInfo:
        """Deactivate a clinic's report template (#358): it leaves the editor; the reports keep it.

        Autorização: como ``add_report_template``, no arquivo do modelo.
        Erros: NotFound; Forbidden; Conflict("not_current"); Conflict("stale_revision").
        Efeitos: grava ``is_active`` falso na versão atual.
        """
        row = _report_template_row(actor, template_id, write=True)
        _template_archive(actor, row.archive_id)
        if not row.is_current:
            raise Conflict("not_current", gettext("Altere a versão atual do modelo."))
        common.check_revision(row, expected_revision)
        common.apply_changes(row, {"is_active": False})
        return _archive_template_info(row)

    @service_method(read_only=False, since="0.13.0")
    def draft_report(
        self,
        *,
        actor: Any,
        chart_id: UUID,
        template_ref: str,
        order_id: UUID | None = None,
        encounter_id: UUID | None = None,
        idempotency_key: str,
    ) -> ReportInfo:
        """Start the actor's draft of an exam report (#359), from a template and an issued order or an encounter.

        ``template_ref`` is the ``ref`` of an active template of the chart's archive (``report_templates``).
        From an order (issued, of the same chart), the exam is the order's exams the template reports
        (all of them for a template without codes); a template that reports none of them is refused.
        Without order, a template of one exam names it. Each section starts with the template's text.
        Autorização: alteração no arquivo do prontuário.
        Erros: NotFound; Forbidden; InvalidInput para modelo desconhecido ou desativado, pedido em
        rascunho ou de outro prontuário, atendimento de outro prontuário ou modelo que não lauda
        exame do pedido.
        Efeitos: cria o rascunho com o código da sequência (``L`` e 8 dígitos). A mesma chave devolve
        o mesmo rascunho.
        """
        from skeleton.service_api.sequences import SequenceService

        from .documents import render_placeholders
        from .registration import REPORT_SEQUENCE

        key = common.key(idempotency_key)
        sysid = common.deterministic_id("report", actor, key)
        existing = ExamReport.objects.filter(pk=sysid).first()
        if existing is not None:
            return _report_info(actor, existing)
        chart = _chart(actor, chart_id, write=True)
        source = _report_source(actor, chart.archive_id, template_ref)
        order = None
        exam_name, exam_code = "", ""
        if order_id is not None:
            order = _lab_order(actor, order_id)
            if order.chart_id != chart.pk:
                raise InvalidInput({"order_id": [gettext("O pedido de exames é de outro prontuário.")]})
            if order.status != LabOrder.Status.ISSUED:
                raise InvalidInput({"order_id": [gettext("Só um pedido emitido recebe laudo.")]})
            items = list(
                common.authorized(LabOrderItem, user=actor, action="read")
                .filter(order=order)
                .order_by("position", "sysid")
                .values_list("marker_code", "marker_name")
            )
            if source.exam_codes:
                items = [item for item in items if item[0] in source.exam_codes]
                if not items:
                    raise InvalidInput({"template_ref": [gettext("Este modelo não lauda nenhum exame deste pedido.")]})
                exam_code = items[0][0]
            exam_name = "; ".join(name for _code, name in items)[:300]
        elif len(source.exam_codes) == 1:
            exam_code = source.exam_codes[0]
            exam_name = _exam_names(source.exam_codes).get(exam_code, "")[:300]
        encounter = None
        if encounter_id is not None:
            encounter = _encounter(actor, encounter_id)
            if encounter.chart_id != chart.pk:
                raise InvalidInput({"encounter_id": [gettext("O atendimento é de outro prontuário.")]})
        texts = [text for _name, _label, text, _required in source.sections]
        values = _placeholder_values(actor, chart) if any("{{" in text for text in texts) else {}
        common.require_parent(ExamReport, chart, user=actor, action="create")
        number = SequenceService().next_number(actor=actor, key=REPORT_SEQUENCE)
        report = ExamReport(
            sysid=sysid,
            organization_id=chart.organization_id,
            chart=chart,
            patient_id=chart.patient_id,
            code=number.formatted,
            author_id=actor.pk,
            template_ref=source.ref,
            template_version=source.version,
            template_name=source.name[:120],
            exam_name=exam_name,
            exam_code=exam_code,
            sections=[
                {"name": name, "label": label, "text": render_placeholders(text, values) if values else text}
                for name, label, text, _required in source.sections
            ],
            order=order,
            encounter=encounter,
        )
        report.save()
        _mark_entry(chart)
        return _report_info(actor, report)

    @service_method(read_only=False, since="0.13.0")
    def update_report(
        self,
        *,
        actor: Any,
        report_id: UUID,
        exam_name: str,
        sections: dict[str, str],
        values: dict[str, Any] | None = None,
        attachment_ids: tuple[UUID, ...] = (),
        expected_revision: int,
    ) -> ReportInfo:
        """Change the actor's draft report (#359), with CAS.

        ``sections`` maps the name of a section of the report to its text (Markdown, up to 20 000
        characters; omitted keeps the text). ``values`` are the structured values of an app's
        template, by kind (text, ``bool``, choice code, ``date``, ``int`` or ``Decimal``).
        ``attachment_ids`` are JPEG or PNG images attached to the chart, up to 20.
        Autorização: alteração no arquivo; só o autor do rascunho.
        Erros: NotFound; Forbidden; InvalidInput; Conflict("issued"), Conflict("discarded") ou
        Conflict("stale_revision").
        Efeitos: grava o que mudou.
        """
        from .reports import TEXT_LIMIT

        report = _own_report_draft(actor, report_id, expected_revision)
        if not isinstance(exam_name, str) or len(exam_name.strip()) > 300:
            raise InvalidInput({"exam_name": [gettext("Use até 300 caracteres.")]})
        if not isinstance(sections, dict):
            raise InvalidInput({"sections": [gettext("Informe o texto das seções.")]})
        names = {item["name"] for item in report.sections}
        unknown = sorted(set(sections) - names)
        if unknown:
            raise InvalidInput({"sections": [gettext("Seção que o laudo não tem: %(name)s.") % {"name": unknown[0]}]})
        for name, text in sections.items():
            if not isinstance(text, str) or len(text) > TEXT_LIMIT:
                raise InvalidInput({name: [gettext("Texto longo demais.")]})
        new_sections = [{**item, "text": sections.get(item["name"], item["text"])} for item in report.sections]
        data = report.data
        if values is not None:
            source = _report_source(actor, report.chart.archive_id, report.template_ref, report.template_version)
            data = _report_values(source.fields, values)
        attachments = _report_attachments(actor, report.chart, attachment_ids)
        if common.apply_changes(
            report,
            {"exam_name": exam_name.strip(), "sections": new_sections, "data": data, "attachments": attachments},
        ):
            _mark_entry(report.chart)
        return _report_info(actor, report)

    @service_method(read_only=False, since="0.13.0")
    def issue_report(self, *, actor: Any, report_id: UUID, expected_revision: int) -> ReportInfo:
        """Issue the actor's draft report (#359): photograph the executor, seal it and publish ``report_issued``.

        Sem assinatura digital ICP-Brasil: o laudo emitido é selado e nunca mais muda; a correção é um
        laudo novo (``rectify_report``). A emissão de uma retificação deixa o laudo anterior substituído.
        Autorização: alteração no arquivo; só o autor do rascunho.
        Erros: NotFound; Forbidden; Conflict("empty") com seção obrigatória vazia (a conclusão);
        Conflict("professional_required") sem ficha de profissional com conselho;
        Conflict("replaced") quando o laudo que ele retifica já foi retificado por outro;
        Conflict("issued"), Conflict("discarded") ou Conflict("stale_revision").
        Efeitos: grava data de emissão, nome e conselho, sela (o resumo cobre as referências, o
        modelo, as seções, os valores e as imagens) e publica ``med_records.report_issued`` com código,
        prontuário, paciente, situação, o laudo substituído e o ``seal_digest``, nunca o texto.
        """
        from applications.med_scheduling.service_api import SchedulingService
        from skeleton.records.sealing import seal_record
        from skeleton.service_api.events import EventService

        report = _own_report_draft(actor, report_id, expected_revision)
        required = set(_report_info(actor, report).required_sections)
        empty = [item["label"] for item in report.sections if item["name"] in required and not item["text"].strip()]
        if empty or not any(item["text"].strip() for item in report.sections):
            raise Conflict(
                "empty",
                gettext("Preencha %(sections)s antes de emitir o laudo.")
                % {"sections": ", ".join(empty) or gettext("o texto")},
            )
        if report.replaces_id is not None and _report_corrections(actor, [report.replaces_id]):
            raise Conflict("replaced", gettext("O laudo que este retifica já foi retificado por outro."))
        professional = SchedulingService().my_professional(actor=actor)
        if professional is None or not professional.council_label:
            raise Conflict("professional_required", gettext("Só um profissional com conselho cadastrado emite."))
        report.status = ExamReport.Status.ISSUED
        report.issued_at = timezone.now()
        report.author_name = professional.display_name
        report.author_council = professional.council_label
        report.save(update_fields={"status", "issued_at", "author_name", "author_council"})
        current = ExamReport.objects.get(pk=report.pk)
        sealed = seal_record(current, user=actor, expected_revision=current.revision, extra=report_extra(current))
        EventService().publish(
            actor=actor,
            event_type="med_records.report_issued",
            record_id=sealed.pk,
            data=(
                ("code", sealed.code),
                ("chart", str(sealed.chart_id)),
                ("patient", str(sealed.patient_id)),
                ("status", sealed.status),
                ("replaces", str(sealed.replaces_id) if sealed.replaces_id else ""),
                ("seal_digest", sealed.seal_digest),
            ),
        )
        _mark_entry(sealed.chart)
        return _report_info(actor, sealed)

    @service_method(read_only=False, since="0.13.0")
    def discard_report(self, *, actor: Any, report_id: UUID, expected_revision: int) -> ReportHeader:
        """Give up the actor's draft report (#360): it keeps its code, out of the lists and the queue.

        Autorização: alteração no arquivo; só o autor do rascunho.
        Erros: NotFound; Forbidden; Conflict("issued"), Conflict("discarded") ou Conflict("stale_revision").
        Efeitos: grava a situação ``discarded``; o pedido de onde ele saiu volta à fila.
        """
        report = _own_report_draft(actor, report_id, expected_revision)
        common.apply_changes(report, {"status": ExamReport.Status.DISCARDED})
        return report_header(report)

    @service_method(read_only=False, since="0.13.0")
    def rectify_report(self, *, actor: Any, report_id: UUID, reason: str, idempotency_key: str) -> ReportInfo:
        """Start the draft that corrects an issued report (#361), with the reason and a copy of its content.

        O laudo emitido não muda; emitida a retificação, ele aparece como substituído, com o código da
        nova. Um laudo tem uma retificação viva de cada vez.
        Autorização: alteração no arquivo do laudo, e ser o autor dele ou administrar o arquivo.
        Erros: NotFound; Forbidden; InvalidInput sem motivo ou com motivo longo (500);
        Conflict("not_issued") para rascunho; Conflict("replaced") para laudo já retificado;
        Conflict("correction_open") com outra retificação em rascunho.
        Efeitos: cria o rascunho com ``replaces`` e um código novo. A mesma chave devolve o mesmo rascunho.
        """
        from skeleton.service_api.sequences import SequenceService

        from .registration import REPORT_SEQUENCE

        key = common.key(idempotency_key)
        sysid = common.deterministic_id("report_correction", actor, key)
        existing = ExamReport.objects.filter(pk=sysid).first()
        if existing is not None:
            return _report_info(actor, existing)
        if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 500:
            raise InvalidInput({"reason": [gettext("Diga o motivo da retificação, em até 500 caracteres.")]})
        original = _report(actor, report_id, write=True)
        if original.status != ExamReport.Status.ISSUED:
            raise Conflict("not_issued", gettext("Só um laudo emitido é retificado."))
        if _report_corrections(actor, [original.pk]):
            raise Conflict("replaced", gettext("Este laudo já foi retificado; retifique o mais recente."))
        if not (original.author_id == actor.pk or _manages_archive(actor, original.chart.archive)):
            raise Forbidden(gettext("Só o autor do laudo ou quem administra o arquivo retifica."))
        if (
            common.authorized(ExamReport, user=actor, action="read")
            .filter(replaces=original, status=ExamReport.Status.DRAFT)
            .exists()
        ):
            raise Conflict("correction_open", gettext("Já há uma retificação deste laudo em rascunho."))
        common.require_parent(ExamReport, original.chart, user=actor, action="create")
        number = SequenceService().next_number(actor=actor, key=REPORT_SEQUENCE)
        correction = ExamReport(
            sysid=sysid,
            organization_id=original.organization_id,
            chart_id=original.chart_id,
            patient_id=original.patient_id,
            code=number.formatted,
            author_id=actor.pk,
            template_ref=original.template_ref,
            template_version=original.template_version,
            template_name=original.template_name,
            exam_name=original.exam_name,
            exam_code=original.exam_code,
            sections=original.sections,
            data=original.data,
            attachments=original.attachments,
            order_id=original.order_id,
            encounter_id=original.encounter_id,
            replaces=original,
            reason=reason.strip(),
        )
        correction.save()
        _mark_entry(original.chart)
        return _report_info(actor, correction)

    @service_method(read_only=True, since="0.13.0")
    def report(self, *, actor: Any, report_id: UUID, printing: bool = False) -> ReportInfo:
        """One exam report with its content (#359); the read (or the print) is recorded in the trail.

        Um rascunho (ou um descartado) só o autor lê: os outros recebem NotFound.
        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound para laudo inexistente, de outra organização, ilegível ou rascunho de outro.
        Efeitos: registra a leitura ou a impressão na trilha do prontuário.
        """
        from .trail import record_access

        report = _report(actor, report_id)
        record_access(actor, report.chart, "print_report" if printing else "view_report", report)
        return _report_info(actor, report)

    @service_method(read_only=True, since="0.13.0")
    def reports(self, *, actor: Any, chart_id: UUID) -> tuple[ReportHeader, ...]:
        """Headers of the chart's reports (#362), newest first, without content: the issued and the actor's drafts.

        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound para prontuário ilegível.
        Efeitos: nenhum.
        """
        from django.db.models import Q

        chart = _chart(actor, chart_id)
        rows = list(
            common.authorized(ExamReport, user=actor, action="read")
            .filter(chart=chart)
            .filter(Q(status=ExamReport.Status.ISSUED) | Q(status=ExamReport.Status.DRAFT, author_id=actor.pk))
            .order_by("-created_at", "-sysid")[:200]
        )
        corrections = _report_corrections(actor, [row.pk for row in rows])
        return tuple(report_header(row, replaced_by_code=corrections.get(row.pk, "")) for row in rows)

    @service_method(read_only=True, since="0.13.0")
    def report_panels(self, *, actor: Any, report_id: UUID) -> tuple[PanelInfo, ...]:
        """The panels other apps add to an issued report (#359), in order; only active apps.

        As ``document_panels``, for the slot ``med_records.report_panels``: a draft has none, and
        ``visible`` and ``context`` receive ``report_id``.
        Autorização: leitura do arquivo do prontuário; cada painel lê o que mostra pelo serviço da app dele.
        Erros: NotFound para laudo inexistente, ilegível ou rascunho de outro.
        Efeitos: nenhum (a leitura do laudo fica na trilha pela página que o abre).
        """
        report = _report(actor, report_id)
        if report.status != ExamReport.Status.ISSUED:
            return ()
        return _panels(actor, slots.REPORT_PANELS, report_id=report.pk)

    @service_method(read_only=True, since="0.13.0")
    def pending_reports(
        self,
        *,
        actor: Any,
        exam_code: str = "",
        author_id: UUID | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> tuple[PendingReport, ...]:
        """The reports queue (#360): issued orders with an exam some active template reports and no live report,
        and the open drafts, oldest first (up to 200).

        Só os arquivos que o ator lê. ``exam_code`` (TUSS) filtra os dois; ``author_id`` só os rascunhos
        desse executante (e tira os pedidos); ``since`` e ``until`` o início da espera.
        Autorização: leitura de algum arquivo clínico; sem ela, a fila é vazia.
        Erros: InvalidInput para código ou período inválidos.
        Efeitos: nenhum.
        """
        if not isinstance(exam_code, str) or (exam_code and not re.fullmatch(r"[0-9]{8}", exam_code)):
            raise InvalidInput({"exam_code": [gettext("Informe o código TUSS do exame.")]})
        start = _instant(since, "since") if since is not None else None
        end = _instant(until, "until") if until is not None else None
        author = as_uuid(author_id, field="author_id") if author_id is not None else None
        return tuple(
            _pending(actor, _clinical_ids(actor), exam_code=exam_code, author_id=author, since=start, until=end)
        )

    @service_method(read_only=True, since="0.13.0")
    def pending_report_count(self, *, actor: Any) -> int:
        """How many reports wait for the actor (#360, the dashboard card): the pending orders of the archives
        the actor writes and the actor's own drafts.

        Autorização: nenhuma além de ser membro; sem arquivo que escreve, zero.
        Erros: nenhum.
        Efeitos: nenhum.
        """
        archives = _writable_ids(actor, Archive)
        items = _pending(actor, archives, drafts_of=actor.pk)
        return len(items)

    @service_method(read_only=False, since="0.13.0")
    def issue_report_pdf(self, *, actor: Any, report_id: UUID, idempotency_key: str) -> ReportPdfInfo:
        """Queue the PDF of an issued report for the patient (#362), rendered by the core's job.

        O PDF leva o paciente, o exame, os valores, as seções com texto, o executante e o código de
        verificação, no modelo de documento ``io.medvita.records.laudo`` (a cópia da clínica dele vence).
        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound; Conflict("not_issued") para rascunho.
        Efeitos: registra a impressão na trilha e grava o documento pendente do núcleo. A mesma chave
        devolve o mesmo documento.
        """
        from applications.med_patients.service_api import PatientService
        from skeleton.service_api.documents import DocumentService

        from .reports import PDF_TEMPLATE, pdf_markdown
        from .trail import record_access

        key = common.key(idempotency_key)
        report = _report(actor, report_id)
        if report.status != ExamReport.Status.ISSUED:
            raise Conflict("not_issued", gettext("Só um laudo emitido gera PDF."))
        info = _report_info(actor, report)
        patient = PatientService().summary(actor=actor, patient_id=report.patient_id)
        document = DocumentService().issue(
            actor=actor,
            table_key="med_records.examreport",
            record_id=report.pk,
            template=PDF_TEMPLATE,
            title=gettext("Laudo"),
            body_markdown=pdf_markdown(info, patient.display_name),
            number=report.code,
            idempotency_key=key,
        )
        record_access(actor, report.chart, "print_report", report)
        return ReportPdfInfo(document.sysid, document.state, document.page_count, document.created_at)

    @service_method(read_only=True, since="0.13.0")
    def report_pdfs(self, *, actor: Any, report_id: UUID) -> tuple[ReportPdfInfo, ...]:
        """The PDFs of a report (#362), newest first (up to 20).

        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound para laudo ilegível ou rascunho de outro.
        Efeitos: nenhum.
        """
        from skeleton.service_api.documents import DocumentService

        report = _report(actor, report_id)
        items = (
            DocumentService()
            .list_for_record(actor=actor, table_key="med_records.examreport", record_id=report.pk, page_size=20)
            .items
        )
        return tuple(ReportPdfInfo(item.sysid, item.state, item.page_count, item.created_at) for item in items)

    @service_method(read_only=True, since="0.13.0")
    def report_pdf_url(self, *, actor: Any, report_id: UUID, pdf_id: UUID) -> str:
        """The authorized download address of an available PDF of the report (#362); recorded in the trail.

        Autorização: leitura do arquivo do prontuário (o download é reautorizado pelo núcleo a cada pedido).
        Erros: NotFound para PDF de outro laudo, ilegível ou ainda não disponível.
        Efeitos: registra a impressão na trilha do prontuário.
        """
        from skeleton.service_api.documents import DocumentService

        from .trail import record_access

        report = _report(actor, report_id)
        pk = as_uuid(pdf_id, field="pdf_id")
        documents = DocumentService()
        found = documents.get(actor=actor, document_id=pk)
        if found.table_key != "med_records.examreport" or found.record_id != report.pk:
            raise NotFound()
        url = documents.download_url(actor=actor, document_id=pk)
        record_access(actor, report.chart, "print_report", report)
        return url

    @service_method(read_only=False, since="0.19.0")
    def issue_encounter_pdf(self, *, actor: Any, encounter_id: UUID, idempotency_key: str) -> PdfInfo:
        """Queue the PDF of a signed encounter (#402), rendered by the core's job.

        O PDF leva o paciente, o tipo e o momento do atendimento, as seções registradas, o autor e o
        código de verificação do selo, no modelo de documento ``io.medvita.records.atendimento`` (a cópia
        da clínica dele vence).
        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound; Conflict("not_signed") para rascunho.
        Efeitos: registra a impressão na trilha e grava o documento pendente do núcleo. A mesma chave
        devolve o mesmo documento.
        """
        from applications.med_patients.service_api import PatientService

        from .clinical_pdfs import ENCOUNTER_TEMPLATE, encounter_markdown
        from .trail import record_access

        key = common.key(idempotency_key)
        encounter = _encounter(actor, encounter_id)
        if encounter.sealed_at is None:
            raise Conflict("not_signed", gettext("Só um atendimento assinado gera PDF."))
        info = _encounter_info(actor, encounter)
        patient = PatientService().summary(actor=actor, patient_id=encounter.patient_id)
        kind = str(dict(Encounter.Kind.choices).get(encounter.kind, encounter.kind))
        pdf = _issue_pdf(
            actor,
            ENCOUNTER_TABLE,
            encounter.pk,
            template=ENCOUNTER_TEMPLATE,
            title=gettext("Registro de atendimento"),
            body=encounter_markdown(info, patient.display_name, kind),
            number=encounter.code,
            key=key,
        )
        record_access(actor, encounter.chart, "print", encounter)
        return pdf

    @service_method(read_only=True, since="0.19.0")
    def encounter_pdfs(self, *, actor: Any, encounter_id: UUID) -> tuple[PdfInfo, ...]:
        """The PDFs of an encounter (#402), newest first (up to 20); a draft has none.

        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound para atendimento inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        encounter = _encounter(actor, encounter_id)
        return _pdfs(actor, ENCOUNTER_TABLE, encounter.pk)

    @service_method(read_only=True, since="0.19.0")
    def encounter_pdf_url(self, *, actor: Any, encounter_id: UUID, pdf_id: UUID) -> str:
        """The authorized download address of an available PDF of the encounter (#402); recorded in the trail.

        Autorização: leitura do arquivo do prontuário (o download é reautorizado pelo núcleo a cada pedido).
        Erros: NotFound para PDF de outro atendimento, ilegível ou ainda não disponível.
        Efeitos: registra a impressão na trilha do prontuário.
        """
        from .trail import record_access

        encounter = _encounter(actor, encounter_id)
        url = _pdf_url(actor, ENCOUNTER_TABLE, encounter.pk, pdf_id)
        record_access(actor, encounter.chart, "print", encounter)
        return url

    @service_method(read_only=False, since="0.19.0")
    def issue_document_pdf(self, *, actor: Any, document_id: UUID, idempotency_key: str) -> PdfInfo:
        """Queue the PDF of an issued document (#402), rendered by the core's job.

        O PDF leva o paciente, o texto selado, a cidade do consultório e a data, o autor e o código de
        verificação do selo, no modelo de documento ``io.medvita.records.documento`` (a cópia da clínica
        dele vence); o título do PDF é o do documento.
        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound; Conflict("not_issued") para rascunho.
        Efeitos: registra a impressão na trilha, grava o documento pendente do núcleo e publica
        ``med_records.document_pdf_requested`` (código, prontuário e paciente). A mesma chave devolve o
        mesmo documento, sem publicar de novo.
        """
        from applications.med_patients.service_api import PatientService
        from skeleton.service_api.events import EventService

        from .clinical_pdfs import DOCUMENT_TEMPLATE, document_markdown
        from .trail import record_access

        key = common.key(idempotency_key)
        document = _document(actor, document_id)
        if document.sealed_at is None:
            raise Conflict("not_issued", gettext("Só um documento emitido gera PDF."))
        # Two clicks with the same key wait for each other here, so only the first one is a new request.
        ClinicalDocument.objects.select_for_update().values_list("pk").get(pk=document.pk)
        started = timezone.now()
        info = _document_info(actor, document)
        patient = PatientService().summary(actor=actor, patient_id=document.patient_id)
        pdf = _issue_pdf(
            actor,
            DOCUMENT_TABLE,
            document.pk,
            template=DOCUMENT_TEMPLATE,
            title=document.title,
            body=document_markdown(info, patient.display_name, _practice_city(actor)),
            number=document.code,
            key=key,
        )
        if pdf.created_at >= started:  # A repeated key gives back the PDF of the request before.
            EventService().publish(
                actor=actor,
                event_type="med_records.document_pdf_requested",
                record_id=document.pk,
                data=(
                    ("code", document.code),
                    ("chart", str(document.chart_id)),
                    ("patient", str(document.patient_id)),
                ),
            )
        record_access(actor, document.chart, "print_document", document)
        return pdf

    @service_method(read_only=True, since="0.19.0")
    def document_pdfs(self, *, actor: Any, document_id: UUID) -> tuple[PdfInfo, ...]:
        """The PDFs of a document (#402), newest first (up to 20); a draft has none.

        ``state`` diz se o PDF já existe: ``available``; ``pending`` e ``rendering`` enquanto é feito e
        ``failed`` quando não foi. Quem consome ``document_pdf_requested`` pergunta aqui num job
        ``run_as="actor"`` de quem pediu o PDF (#464).
        Autorização: leitura do arquivo do prontuário.
        Erros: NotFound para documento inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        document = _document(actor, document_id)
        return _pdfs(actor, DOCUMENT_TABLE, document.pk)

    @service_method(read_only=True, since="0.19.0")
    def document_pdf_url(self, *, actor: Any, document_id: UUID, pdf_id: UUID) -> str:
        """The authorized download address of an available PDF of the document (#402); recorded in the trail.

        Autorização: leitura do arquivo do prontuário (o download é reautorizado pelo núcleo a cada pedido).
        Erros: NotFound para PDF de outro documento, ilegível ou ainda não disponível.
        Efeitos: registra a impressão na trilha do prontuário.
        """
        from .trail import record_access

        document = _document(actor, document_id)
        url = _pdf_url(actor, DOCUMENT_TABLE, document.pk, pdf_id)
        record_access(actor, document.chart, "print_document", document)
        return url

    # ------------------------------------------------------------------ the portal (#424)

    @service_method(read_only=True, since="0.24.0", allow_external=True)
    def portal_documents(self, *, actor: Any) -> tuple[PortalDocument, ...]:
        """The issued documents of the patients the person reads in the portal, newest first, at most 50 (#424).

        Only the patients whose link has the scope ``documents``; a draft, a document replaced by an
        issued one and another patient's never come. The text is not returned: the patient reads the PDF.
        Autorização: só no portal, pelo vínculo do paciente; nenhuma concessão no prontuário.
        Erros: Forbidden fora do portal; NotFound sem acesso externo ativo.
        Efeitos: nenhum.
        """
        from skeleton.service_api.documents import DocumentService

        from .extension import DOCUMENT_KINDS
        from .portal import live_documents, portal_patient_ids

        patients = portal_patient_ids(actor)
        if not patients:
            return ()
        rows = live_documents(patients).order_by("-issued_at", "-sysid")[:50]
        documents = DocumentService()
        found = []
        for row in rows:
            pdfs = documents.external_documents(actor=actor, table_key=DOCUMENT_TABLE, record_id=row.pk)
            signed = next((pdf for pdf in pdfs if pdf.derived_from), None)
            pdf = signed or (pdfs[0] if pdfs else None)
            kind = DOCUMENT_KINDS.get(row.kind)
            found.append(
                PortalDocument(
                    row.pk,
                    row.patient_id,
                    row.code,
                    row.kind,
                    str(kind.label) if kind is not None else "",
                    row.title,
                    as_utc(row.issued_at) if row.issued_at else None,
                    row.author_name,
                    row.author_council,
                    pdf.sysid if pdf is not None else None,
                    signed is not None,
                )
            )
        return tuple(found)

    @service_method(read_only=False, since="0.24.0", allow_external=True)
    def portal_document_url(self, *, actor: Any, document_id: UUID, pdf_id: UUID) -> str:
        """The portal address of a PDF of an issued document the person reads (#424); recorded in the trail.

        The core asks the records app again on every download (the document's external reader).
        Autorização: só no portal, pelo vínculo do paciente com o escopo ``documents``.
        Erros: Forbidden fora do portal; NotFound para documento não emitido, substituído, de
        paciente não ligado e PDF de outro documento ou ainda não disponível.
        Efeitos: registra na trilha do prontuário a impressão pela pessoa do portal.
        """
        from skeleton.service_api.documents import DocumentService

        from .portal import live_documents, portal_patient_ids
        from .trail import record_access

        patients = portal_patient_ids(actor)
        document = (
            live_documents(patients)
            .select_related("chart")
            .filter(pk=as_uuid(document_id, field="document_id"))
            .first()
        )
        if document is None:
            raise NotFound()
        pk = as_uuid(pdf_id, field="pdf_id")
        documents = DocumentService()
        pdfs = documents.external_documents(actor=actor, table_key=DOCUMENT_TABLE, record_id=document.pk)
        if pk not in {pdf.sysid for pdf in pdfs}:
            raise NotFound()
        url = documents.external_download_url(actor=actor, document_id=pk)
        record_access(actor, document.chart, "print_document", document)
        return url

    # ------------------------------------------------------------------ read trail and attachments

    @service_method(read_only=True, since="0.1.0")
    def access_log(
        self,
        *,
        actor: Any,
        chart_id: UUID,
        cursor: str | None = None,
        page_size: int = 50,
        person_id: UUID | None = None,
        since: datetime | None = None,
    ) -> Page[AccessLogEntry]:
        """Who read clinical content of the chart, newest first.

        ``person_id`` traz só as leituras dessa pessoa e ``since`` só as feitas a partir desse
        instante (#464).
        Autorização: dono do arquivo (o profissional de um arquivo pessoal) ou quem gere o acesso dele
        (administrador); quem só lê ou escreve o prontuário não lê a trilha, nem a dos pacientes que
        atendeu (ADR-007, #202).
        Erros: NotFound para prontuário ilegível; Forbidden sem gestão de acesso.
        Efeitos: nenhum.
        """
        chart = _chart(actor, chart_id)
        if chart.archive_id not in _trail_archive_ids(actor):
            raise Forbidden()
        rows = AccessLog.objects.filter(chart=chart).order_by("-at", "-sysid")
        if person_id is not None:
            rows = rows.filter(actor_id=as_uuid(person_id, field="person_id"))
        if since is not None:
            rows = rows.filter(at__gte=_instant(since, "since"))
        return paginate(rows, convert=access_log_entry, cursor=cursor, page_size=page_size, key=("-at", "-sysid"))

    @service_method(read_only=True, since="0.32.0")
    def access_log_people(self, *, actor: Any, chart_id: UUID) -> tuple[UUID, ...]:
        """The people with at least one line in the chart's read trail (#464), the last to read first.

        Autorização: a de ``access_log``.
        Erros: NotFound para prontuário ilegível; Forbidden sem gestão de acesso.
        Efeitos: nenhum.
        """
        from django.db.models import Max

        chart = _chart(actor, chart_id)
        if chart.archive_id not in _trail_archive_ids(actor):
            raise Forbidden()
        rows = AccessLog.objects.filter(chart=chart).order_by().values("actor_id").annotate(last=Max("at"))
        return tuple(row["actor_id"] for row in rows.order_by("-last", "actor_id")[:200])

    @service_method(read_only=True, since="0.4.0")
    def record_read(
        self,
        *,
        actor: Any,
        chart_id: UUID,
        target_app: str,
        target_table: str,
        target_id: UUID,
        action: str = "read",
        via: str = "",
    ) -> None:
        """Record in the chart's read trail a read of clinical content of the calling app (#183).

        A app que chama autoriza a própria leitura e chama depois; o método não devolve conteúdo
        nem lê nada da app chamadora. Como as leituras deste serviço, grava mesmo com a organização
        só para leitura.
        Autorização: leitura do arquivo do prontuário; ``target_app`` é a app do código que chama
        (pela pilha, como os registries), nunca o próprio prontuário, e está ativa na organização.
        Erros: NotFound para prontuário ilegível; Forbidden("foreign_app") para ``target_app`` que não é a
        app que chama; Unavailable para ``target_app`` inativa; InvalidInput para ``target_table`` que não é
        tabela da ``target_app`` com TableSpec, ``action`` fora de ``read``, ``print`` e ``export``,
        ``target_id`` inválido e ``via`` fora do formato de código interno (até 80 caracteres).
        Efeitos: grava a linha da trilha (app, tabela, ``sysid``, ação, ``via``, origem da requisição e hora);
        a mesma pessoa, ação, alvo e origem em menos de 5 minutos gera uma linha só. O prontuário e as
        linhas recentes dele são lidos uma vez por requisição (#364): vários registros do mesmo
        prontuário numa página custam essas duas leituras.
        """
        from skeleton.service_api.applications import ApplicationService

        from .extension import calling_app
        from .trail import write_access

        if not isinstance(target_app, str) or target_app == APP_LABEL or target_app != calling_app():
            raise Forbidden(gettext("Uma app só registra a leitura do próprio conteúdo."), code="foreign_app")
        ApplicationService().require_enabled(actor=actor, app_id=target_app)
        table = _external_table(target_app, target_table)
        if action not in EXTERNAL_READ_ACTIONS:
            raise InvalidInput({"action": [gettext("Use read, print ou export.")]})
        target = as_uuid(target_id, field="target_id")
        place = _via(via)
        chart = _chart(actor, chart_id)
        write_access(actor, chart, action, target_app=target_app, target_table=table, target_id=target, via=place)

    @service_method(read_only=False, since="0.1.0")
    def attach_to_chart(
        self, *, actor: Any, chart_id: UUID, filename: str, stream: BinaryIO, content_type: str | None = None
    ) -> AttachmentInfo:
        """Attach an exam or external document (PDF, JPEG, PNG, up to 20 MB) to the chart.

        Autorização: alteração no arquivo do prontuário.
        Erros: NotFound; Forbidden; InvalidInput para tipo ou tamanho recusados.
        Efeitos: grava o anexo no armazenamento privado do núcleo e o último registro do prontuário.
        """
        from skeleton.service_api.files import FileService

        chart = _chart(actor, chart_id, write=True)
        info = FileService().attach(
            actor=actor,
            table_key="med_records.patientchart",
            record_id=chart.pk,
            filename=filename,
            stream=stream,
            content_type=content_type,
        )
        _mark_entry(chart)
        return info

    @service_method(read_only=False, since="0.1.0")
    def attach_to_encounter(
        self, *, actor: Any, encounter_id: UUID, filename: str, stream: BinaryIO, content_type: str | None = None
    ) -> AttachmentInfo:
        """Attach a file to a draft encounter; the seal covers it once signed.

        Autorização: alteração no arquivo do atendimento.
        Erros: NotFound; Forbidden; Conflict("signed") para atendimento assinado (anexe ao
        prontuário); InvalidInput para tipo ou tamanho recusados.
        Efeitos: grava o anexo.
        """
        from skeleton.service_api.files import FileService

        encounter = _encounter(actor, encounter_id, write=True)
        if encounter.sealed_at is not None:
            raise Conflict("signed", gettext("O atendimento assinado não recebe anexo; anexe ao prontuário."))
        return FileService().attach(
            actor=actor,
            table_key="med_records.encounter",
            record_id=encounter.pk,
            filename=filename,
            stream=stream,
            content_type=content_type,
        )

    @service_method(read_only=True, since="0.1.0")
    def attachments(
        self, *, actor: Any, chart_id: UUID | None = None, encounter_id: UUID | None = None
    ) -> tuple[AttachmentInfo, ...]:
        """The attachments of a chart or of an encounter (exactly one of the two).

        Autorização: leitura do arquivo.
        Erros: NotFound; InvalidInput sem alvo ou com os dois.
        Efeitos: nenhum.
        """
        table, record = _attachment_target(actor, chart_id, encounter_id)
        from skeleton.service_api.files import FileService

        return FileService().list(actor=actor, table_key=table, record_id=record.pk, page_size=100).items

    @service_method(read_only=True, since="0.1.0")
    def attachment_url(
        self, *, actor: Any, attachment_id: UUID, chart_id: UUID | None = None, encounter_id: UUID | None = None
    ) -> str:
        """The authorized download address of an attachment of the chart or encounter; recorded in the trail.

        Autorização: leitura do arquivo (o download é reautorizado pelo núcleo a cada requisição).
        Erros: NotFound para anexo de outro registro, ilegível ou indisponível; InvalidInput sem alvo.
        Efeitos: registra o download na trilha do prontuário.
        """
        from skeleton.service_api.files import FileService

        from .trail import record_access

        table, record = _attachment_target(actor, chart_id, encounter_id)
        pk = as_uuid(attachment_id, field="attachment_id")
        files = FileService()
        if pk not in {
            item.sysid for item in files.list(actor=actor, table_key=table, record_id=record.pk, page_size=100).items
        }:
            raise NotFound()
        url = files.download_url(actor=actor, attachment_id=pk)
        chart = record if isinstance(record, PatientChart) else record.chart
        record_access(actor, chart, "download_attachment", record)
        return url
