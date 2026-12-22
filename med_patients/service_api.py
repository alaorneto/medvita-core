"""Service API of the patients app: the only module other apps may import (docs/service-api.md).

The pages and the REST API of this app call it too. Besides ``PatientService`` it re-exports the
registries other apps call in ``ready()`` to plug into the patient (``extension.py``), the clinic's
clock every page of the suite runs on (``clock.py``, #217) and keeps the
deprecated ``register_patient_section`` and ``register_summary_panel``, which contribute to the
slots of the patient page (#178).
"""

from __future__ import annotations

import hashlib
import warnings
from dataclasses import dataclass, fields
from datetime import date, datetime
from typing import Any, BinaryIO
from uuid import UUID

from django.utils.translation import gettext

from skeleton.service_api import (
    Conflict,
    Forbidden,
    InvalidInput,
    NotFound,
    Page,
    ServiceAPI,
    Unavailable,
    as_utc,
    as_uuid,
    paginate,
    request_memo,
    service_method,
)
from skeleton.service_api.dto import DEFAULT_PAGE_SIZE

from . import slots
from .clock import (
    ClinicTimezone,
    clinic_greeting,
    clinic_local,
    clinic_page,
    clinic_timezone,
    clinic_today,
    day_text,
    person_greeting,
)
from .extension import (
    PORTAL_SCOPES,
    ConsentPurpose,
    PatientSection,
    RetentionHold,
    SetupStep,
    SummaryPanel,
    TimelineEntry,
    _caller_label,
    register_clinic_timezone,
    register_consent_purpose,
    register_notice_sender,
    register_patient_data_provider,
    register_portal_patients,
    register_retention_guard,
    register_setup_step,
    register_timeline_provider,
)
from .fields import MoneyField, UnitInput, range_hint
from .models import Consent, ImportBatch, Patient, PatientCoverage, PatientGuardian, PatientRegistry
from .pickers import PatientChoiceField
from .policies import (
    REGISTRY_TABLE,
    ids_allowed,
    readable_patients,
    readable_registries,
    writable_patients,
    writable_registries,
)

APP_LABEL = "med_patients"
APP_ID = "io.medvita.patients"
MAX_GROUPS = 20
MAX_SUMMARIES = 200
Scalar = str | int | bool | date | None

__all__ = [
    "APP_ID",
    "PORTAL_SCOPES",
    "PortalGuardian",
    "ClinicTimezone",
    "ConsentInfo",
    "ConsentPurpose",
    "ConsentPurposeInfo",
    "CoverageInfo",
    "CoverageInput",
    "CoverageName",
    "GuardianInfo",
    "GuardianInput",
    "ImportRefusal",
    "ImportStatus",
    "CONTACT_REASONS",
    "NOTICE_REASONS",
    "NoticeResult",
    "NoticeRoute",
    "PatientActionInfo",
    "PatientContact",
    "PatientDataReport",
    "PatientHeader",
    "ReportSection",
    "PatientInfo",
    "PatientInput",
    "PatientService",
    "PatientHit",
    "PatientLookup",
    "PatientPhone",
    "PatientSummary",
    "PatientSection",
    "PatientSectionInfo",
    "RegistryInfo",
    "RetentionHold",
    "SetupStep",
    "SetupFlow",
    "SetupFlowStep",
    "SetupProgress",
    "SetupStepInfo",
    "SummaryPanel",
    "SummaryPanelInfo",
    "TimelineEntry",
    "TimelinePage",
    "PatientChoiceField",
    "MoneyField",
    "UnitInput",
    "clinic_page",
    "clinic_timezone",
    "clinic_greeting",
    "clinic_local",
    "clinic_today",
    "day_text",
    "person_greeting",
    "range_hint",
    "register_clinic_timezone",
    "register_consent_purpose",
    "register_notice_sender",
    "register_patient_data_provider",
    "register_patient_section",
    "register_retention_guard",
    "register_setup_step",
    "register_portal_patients",
    "register_summary_panel",
    "register_timeline_provider",
    "summary_panel_context",
]


# --------------------------------------------------------------------------------------- DTOs


@dataclass(frozen=True, slots=True)
class RegistryInfo:
    sysid: UUID
    name: str
    is_default: bool
    revision: int
    writable: bool = False


def registry_info(registry: PatientRegistry, *, writable: bool = False) -> RegistryInfo:
    return RegistryInfo(registry.pk, registry.name, registry.is_default, registry.revision, writable)


@dataclass(frozen=True, slots=True)
class PatientSummary:
    """What other apps show of a patient in a list: never contacts, documents or address."""

    sysid: UUID
    code: str
    display_name: str
    birth_date: date | None
    status: str
    revision: int
    processing_restricted: bool = False
    anonymized: bool = False


@dataclass(frozen=True, slots=True)
class PatientHit:
    """A patient of the registry's search page (#220): the summary, the last four digits of a phone
    to confirm the person on the line, and the guardian whose name matched (empty when the
    patient's own name, CPF, code or phone did)."""

    patient: PatientSummary
    phone_end: str = ""
    guardian_name: str = ""


@dataclass(frozen=True, slots=True)
class PatientLookup:
    """What ``lookup`` found: ``kind`` is how the query was read (``"all"``, ``"cpf"``, ``"code"``,
    ``"phone"``, ``"short_phone"``, digits too few to be the end of a phone, or ``"name"``)."""

    kind: str
    page: Page[PatientHit]


def patient_summary(patient: Patient) -> PatientSummary:
    return PatientSummary(
        patient.pk,
        patient.code,
        patient.display_name,
        patient.birth_date,
        patient.status,
        patient.revision,
        patient.processing_restricted,
        patient.anonymized_at is not None,
    )


def age_on(born: date | None, today: date) -> int | None:
    """Whole years from ``born`` to ``today`` (``None`` without a birth date)."""
    if born is None:
        return None
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


@dataclass(frozen=True, slots=True)
class PatientHeader:
    """The one header of the patient in the four apps (#136): who, how old, the status and the warnings.

    ``age`` is in whole years on the local date of the organization (``None`` without a birth date);
    ``needs_guardian`` marks a minor without a legal representative, ``processing_restricted`` and
    ``anonymized`` the LGPD states. ``writable`` says whether the actor changes the registration.
    Never contacts, documents or address.
    """

    sysid: UUID
    code: str
    display_name: str
    full_name: str
    social_name: str
    birth_date: date | None
    age: int | None
    sex: str
    status: str
    needs_guardian: bool
    processing_restricted: bool
    anonymized: bool
    writable: bool
    revision: int


@dataclass(frozen=True, slots=True)
class PatientInfo:
    sysid: UUID
    registry_id: UUID
    code: str
    full_name: str
    social_name: str
    display_name: str
    birth_date: date | None
    sex: str
    cpf: str
    national_health_card: str
    identity_document: str
    mother_name: str
    phone: str
    phone_secondary: str
    email: str
    contact_preference: str
    postal_code: str
    street: str
    number: str
    complement: str
    district: str
    city: str
    state: str
    status: str
    deceased_on: date | None
    notes: str
    processing_restricted: bool
    anonymized_at: datetime | None
    revision: int
    updated_at: datetime
    writable: bool = False
    needs_guardian: bool = False


def patient_info(patient: Patient, *, writable: bool = False, needs_guardian: bool = False) -> PatientInfo:
    return PatientInfo(
        sysid=patient.pk,
        registry_id=patient.registry_id,
        code=patient.code,
        full_name=patient.full_name,
        social_name=patient.social_name,
        display_name=patient.display_name,
        birth_date=patient.birth_date,
        sex=patient.sex,
        cpf=patient.cpf,
        national_health_card=patient.national_health_card,
        identity_document=patient.identity_document,
        mother_name=patient.mother_name,
        phone=patient.phone,
        phone_secondary=patient.phone_secondary,
        email=patient.email,
        contact_preference=patient.contact_preference,
        postal_code=patient.postal_code,
        street=patient.street,
        number=patient.number,
        complement=patient.complement,
        district=patient.district,
        city=patient.city,
        state=patient.state,
        status=patient.status,
        deceased_on=patient.deceased_on,
        notes=patient.notes,
        processing_restricted=patient.processing_restricted,
        anonymized_at=as_utc(patient.anonymized_at) if patient.anonymized_at else None,
        revision=patient.revision,
        updated_at=as_utc(patient.updated_at),
        writable=writable,
        needs_guardian=needs_guardian,
    )


@dataclass(frozen=True, slots=True)
class PatientInput:
    """The fields a person fills in to register a patient; ``full_name`` is the only required one."""

    full_name: str
    social_name: str = ""
    birth_date: date | None = None
    sex: str = "unknown"
    cpf: str = ""
    national_health_card: str = ""
    identity_document: str = ""
    mother_name: str = ""
    phone: str = ""
    phone_secondary: str = ""
    email: str = ""
    contact_preference: str = "phone"
    postal_code: str = ""
    street: str = ""
    number: str = ""
    complement: str = ""
    district: str = ""
    city: str = ""
    state: str = ""
    notes: str = ""


@dataclass(frozen=True, slots=True)
class GuardianInfo:
    sysid: UUID
    patient_id: UUID
    name: str
    relationship: str
    cpf: str
    phone: str
    email: str
    is_legal_representative: bool
    is_financial_responsible: bool
    notes: str
    revision: int


@dataclass(frozen=True, slots=True)
class PortalGuardian:
    """A guardian as the portal shows them to who acts for the patient (#423): no contact nor document."""

    sysid: UUID
    patient_id: UUID
    name: str
    relationship: str
    is_legal_representative: bool


def guardian_info(row: PatientGuardian) -> GuardianInfo:
    return GuardianInfo(
        row.pk,
        row.patient_id,
        row.name,
        row.relationship,
        row.cpf,
        row.phone,
        row.email,
        row.is_legal_representative,
        row.is_financial_responsible,
        row.notes,
        row.revision,
    )


@dataclass(frozen=True, slots=True)
class GuardianInput:
    name: str
    relationship: str = "other"
    cpf: str = ""
    phone: str = ""
    email: str = ""
    is_legal_representative: bool = False
    is_financial_responsible: bool = False
    notes: str = ""


@dataclass(frozen=True, slots=True)
class CoverageInfo:
    sysid: UUID
    patient_id: UUID
    insurer_name: str
    insurer_code: str
    plan_name: str
    card_number: str
    holder_name: str
    valid_until: date | None
    is_primary: bool
    revision: int


def coverage_info(row: PatientCoverage) -> CoverageInfo:
    return CoverageInfo(
        row.pk,
        row.patient_id,
        row.insurer_name,
        row.insurer_code,
        row.plan_name,
        row.card_number,
        row.holder_name,
        row.valid_until,
        row.is_primary,
        row.revision,
    )


@dataclass(frozen=True, slots=True)
class CoverageName:
    """The operator and the plan of a health plan card, for a list; never the card number nor the holder."""

    sysid: UUID
    insurer_name: str
    plan_name: str


@dataclass(frozen=True, slots=True)
class CoverageInput:
    insurer_name: str
    card_number: str
    insurer_code: str = ""
    plan_name: str = ""
    holder_name: str = ""
    valid_until: date | None = None
    is_primary: bool = False


@dataclass(frozen=True, slots=True)
class ConsentInfo:
    sysid: UUID
    patient_id: UUID
    purpose: str
    status: str
    granted_at: datetime
    revoked_at: datetime | None
    collected_via: str
    term_version: str
    evidence_note: str
    revision: int


def consent_info(row: Consent) -> ConsentInfo:
    return ConsentInfo(
        row.pk,
        row.patient_id,
        row.purpose,
        row.status,
        as_utc(row.granted_at),
        as_utc(row.revoked_at) if row.revoked_at else None,
        row.collected_via,
        row.term_version,
        row.evidence_note,
        row.revision,
    )


@dataclass(frozen=True, slots=True)
class PatientContact:
    """How to reach a patient for a notice of one purpose (#294): the minimum, and only when allowed.

    ``allowed`` is false with the reason in ``reason`` (``CONTACT_REASONS``), and then every
    contact field is empty. When allowed, ``channel`` is the patient's preference (``phone``,
    ``whatsapp`` or ``email``) and only the contact of that channel comes: ``phone`` for the first
    two, ``email`` for the last. ``first_name`` is the first word of the name the patient goes by.
    """

    patient_id: UUID
    allowed: bool
    reason: str = ""
    channel: str = ""
    phone: str = ""
    email: str = ""
    first_name: str = ""


# Why a notice cannot go to the patient (``PatientContact.reason``), in the order they are checked.
CONTACT_REASONS = ("anonymized", "deceased", "restricted", "no_consent", "guardian_required", "no_channel")
NOTICE_REASONS = (*CONTACT_REASONS, "no_sender")


@dataclass(frozen=True, slots=True)
class NoticeResult:
    """Outcome of a utility notice request. No address, phone, message or provider response."""

    queued: bool
    reason: str = ""
    duplicate: bool = False


@dataclass(frozen=True, slots=True)
class NoticeRoute:
    """How a utility notice would go to the patient now (#462): the channel, or why it would not go.

    Never the contact itself. ``reason`` is a code of ``CONTACT_REASONS`` or ``"no_sender"``, when no
    app of the clinic delivers on the patient's channel.
    """

    patient_id: UUID
    allowed: bool
    reason: str = ""
    channel: str = ""


@dataclass(frozen=True, slots=True)
class PatientPhone:
    """The phone the clinic calls a patient on (#462), for the lists of the front desk."""

    patient_id: UUID
    phone: str


@dataclass(frozen=True, slots=True)
class ConsentPurposeInfo:
    code: str
    label: str
    description: str


@dataclass(frozen=True, slots=True)
class PatientSectionInfo:
    """A tab of the patient page; ``icon`` is the concept its icon draws (#144), empty for none."""

    code: str
    label: str
    url_name: str
    order: int
    icon: str = ""


@dataclass(frozen=True, slots=True)
class PatientActionInfo:
    """A button of the patient's header an app contributes (#461); its route receives ``org`` and ``patient_id``."""

    code: str
    label: str
    url_name: str
    order: int
    icon: str = ""


@dataclass(frozen=True, slots=True)
class SummaryPanelInfo:
    """A panel of the "Resumo" tab the actor sees: ``template`` is rendered with what
    ``summary_panel_context`` returns for it, plus ``organization_id`` and ``patient_id``."""

    code: str
    label: str
    template: str
    order: int
    icon: str = ""


@dataclass(frozen=True, slots=True)
class TimelinePage:
    """A page of the timeline; ``unavailable`` lists the providers that failed (their items are missing)."""

    items: tuple[TimelineEntry, ...]
    next_cursor: str | None
    unavailable: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SetupStepInfo:
    """A step of the clinic setup; ``optional`` for the step of an add-on, which nothing waits for (#463)."""

    code: str
    label: str
    url_name: str
    order: int
    done: bool
    optional: bool = False
    description: str = ""


@dataclass(frozen=True, slots=True)
class SetupProgress:
    """How far the clinic setup is (#219): ``done`` of ``total`` steps and the first pending one.

    Only the steps the clinic follows to open its doors: the optional ones (#463) are never pending.
    ``next_code``, ``next_label`` and ``next_url_name`` are empty once every step is done.
    """

    done: int
    total: int
    next_code: str = ""
    next_label: str = ""
    next_url_name: str = ""

    @property
    def pending(self) -> bool:
        return self.done < self.total


@dataclass(frozen=True, slots=True)
class SetupFlowStep:
    """A step of the clinic setup assistant (#242), numbered from 1 in order.

    ``unlocked`` is true when every step before it is done: the assistant is followed in order, and
    a step that is not unlocked yet is not opened. An ``optional`` step (#463, of an add-on) has the
    number 0 and is unlocked once the numbered ones are all done, in any order among the optional.
    """

    number: int
    code: str
    label: str
    url_name: str
    done: bool
    current: bool
    unlocked: bool
    optional: bool = False
    description: str = ""


@dataclass(frozen=True, slots=True)
class SetupFlow:
    """The clinic setup assistant seen from one step (#242).

    ``current`` is the step asked (``None`` when the code is not a step of the active apps) and
    ``pending`` the first step not done (``None`` once the clinic is set up). ``steps`` are the ones
    to follow, numbered; ``optional`` those of the add-ons (#463), which ``current`` may also be.
    """

    steps: tuple[SetupFlowStep, ...]
    current: SetupFlowStep | None
    pending: SetupFlowStep | None
    optional: tuple[SetupFlowStep, ...] = ()

    @property
    def complete(self) -> bool:
        return self.pending is None

    @property
    def blocked(self) -> bool:
        """The step asked cannot be opened yet: a step before it is not done."""
        return self.current is not None and not self.current.unlocked


@dataclass(frozen=True, slots=True)
class ImportRefusal:
    """A row left out of an import (#463): its number in the file, why, and the name the file gives the person."""

    row: int
    code: str
    name: str = ""


@dataclass(frozen=True, slots=True)
class ImportStatus:
    """A CSV import: the counts and the rows left out, as (row, error code) in ``report`` and with the name in
    ``refused``; no other cell of the file. ``names_removed`` says the names were taken out, 30 days after the end.
    """

    sysid: UUID
    registry_id: UUID
    status: str
    filename: str
    columns: tuple[str, ...]
    mapping: tuple[tuple[str, str], ...]
    total_rows: int
    valid_rows: int
    applied_rows: int
    created_rows: int
    skipped_rows: int
    error_rows: int
    report: tuple[tuple[int, str], ...]
    error_code: str
    revision: int
    created_at: datetime
    finished_at: datetime | None
    refused: tuple[ImportRefusal, ...] = ()
    names_removed: bool = False


def import_status(batch: ImportBatch) -> ImportStatus:
    return ImportStatus(
        sysid=batch.pk,
        registry_id=batch.registry_id,
        status=batch.status,
        filename=batch.filename,
        columns=tuple(batch.columns),
        mapping=tuple(sorted((str(column), str(field)) for column, field in dict(batch.mapping).items())),
        total_rows=batch.total_rows,
        valid_rows=batch.valid_rows,
        applied_rows=batch.applied_rows,
        created_rows=batch.created_rows,
        skipped_rows=batch.skipped_rows,
        error_rows=batch.error_rows,
        report=tuple((int(row[0]), str(row[1])) for row in batch.report),
        error_code=batch.error_code,
        revision=batch.revision,
        created_at=as_utc(batch.created_at),
        finished_at=as_utc(batch.finished_at) if batch.finished_at else None,
        refused=tuple(
            ImportRefusal(int(row[0]), str(row[1]), str(row[2] or "") if len(row) > 2 else "") for row in batch.report
        ),
        names_removed=any(len(row) > 2 and row[2] is None for row in batch.report),
    )


@dataclass(frozen=True, slots=True)
class ReportSection:
    """One section of the data subject report: a title and (label, value) lines."""

    code: str
    title: str
    lines: tuple[tuple[str, str], ...]
    available: bool = True


@dataclass(frozen=True, slots=True)
class PatientDataReport:
    patient: PatientInfo
    guardians: tuple[GuardianInfo, ...]
    coverages: tuple[CoverageInfo, ...]
    consents: tuple[ConsentInfo, ...]
    sections: tuple[ReportSection, ...]
    generated_at: datetime


# ---------------------------------------------------------- deprecated registries of the page (#178)

DEPRECATED_SINCE = "0.4.0"
REMOVED_IN = "0.5.0"


def _deprecated(function: str, slot: str) -> None:
    warnings.warn(
        f"{function} is deprecated since {DEPRECATED_SINCE} and goes away in {REMOVED_IN}: contribute to the "
        f"slot {slot} with skeleton.system.slots.contribute(SlotContribution(slot={slot!r}, ...)).",
        DeprecationWarning,
        stacklevel=3,
    )


def register_patient_section(section: PatientSection) -> PatientSection:
    """Deprecated since 0.4.0, removed in 0.5.0: contribute to the slot ``med_patients.tabs`` (#178).

    Still adds the tab, as the contribution ``<code>_tab`` with the section's label, route, order,
    ``visible`` and icon; the page code stays the section's code. Emits ``DeprecationWarning``.
    """
    _deprecated("register_patient_section", slots.TABS)
    if not isinstance(section, PatientSection):
        raise TypeError("register_patient_section takes a PatientSection.")
    slots.contribute_legacy(
        "patient section",
        section.code,
        lambda: slots.section_contribution(section),
        caller=_caller_label(),
        icon=section.icon,
    )
    return section


def register_summary_panel(panel: SummaryPanel) -> SummaryPanel:
    """Deprecated since 0.4.0, removed in 0.5.0: contribute to the slot ``med_patients.summary`` (#178).

    Still adds the panel to the "Resumo" tab, as the contribution ``<code>_panel`` with the panel's
    label, template, order, ``visible``, ``context`` (run without the request) and icon; the page
    code stays the panel's code. Emits ``DeprecationWarning``.
    """
    _deprecated("register_summary_panel", slots.SUMMARY)
    if not isinstance(panel, SummaryPanel):
        raise TypeError("register_summary_panel takes a SummaryPanel.")
    slots.contribute_legacy(
        "summary panel",
        panel.code,
        lambda: slots.summary_panel_contribution(panel),
        caller=_caller_label(),
        icon=panel.icon,
    )
    return panel


def summary_panel_context(*, actor: Any, patient_id: Any, code: str) -> dict[str, Any] | None:
    """What the panel ``code`` of the "Resumo" tab shows for the actor and the patient (#136).

    Call it only for a panel ``PatientService().summary_panels`` returned (it authorized the
    patient and applied ``visible``). The contribution's ``context`` to ``med_patients.summary``
    runs without a request, with the actor's access. ``None`` when the panel is gone, its app is
    not active, or its ``context`` is refused, fails, has nothing to show or is not a mapping of
    names (logged by name and error type only): the page then leaves the panel out.
    """
    return slots.panel_values(actor=actor, patient_id=patient_id, code=code)


# ------------------------------------------------------------------------------------ helpers


def _key(value: object, field: str = "idempotency_key") -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= 200:
        raise InvalidInput({field: [gettext("Use uma chave de 1 a 200 caracteres.")]})
    return value


def _revision(value: object) -> int:
    if type(value) is not int or value < 1:
        raise InvalidInput({"expected_revision": [gettext("Informe a revisão inteira do registro.")]})
    return value


def _group_ids(value: object, field: str) -> tuple[UUID, ...]:
    if not isinstance(value, tuple) or len(value) > MAX_GROUPS:
        raise InvalidInput({field: [gettext("Informe até 20 grupos.")]})
    return tuple(dict.fromkeys(as_uuid(item, field=field) for item in value))


def _require_access_manager(actor: Any) -> None:
    from skeleton.service_api.access import AccessService

    if "access.manage" not in AccessService().capabilities(actor=actor):
        raise Forbidden()


def _readable(actor: Any, patient_id: object, *, include_deleted: bool = False) -> Patient:
    pk = as_uuid(patient_id, field="patient_id")
    if include_deleted:
        from skeleton.access.policies import authorized_queryset

        rows = authorized_queryset(Patient, user=actor, action="restore", include_deleted=True)
    else:
        rows = readable_patients(actor)
    patient = rows.select_related("registry").filter(pk=pk).first()
    if patient is None:
        raise NotFound()
    return patient


@dataclass(frozen=True, slots=True)
class _PatientRef:
    """A patient the actor reads, for the methods that need only its identifiers (#283)."""

    sysid: UUID
    registry_id: UUID


# What the header, the summary and the reference of a patient read of the row (#372): never the
# contact, the documents, the address nor the notes.
_PAGE_FIELDS = (
    "sysid",
    "registry_id",
    "code",
    "full_name",
    "social_name",
    "birth_date",
    "sex",
    "status",
    "processing_restricted",
    "anonymized_at",
    "revision",
)


def _page_patient(actor: Any, pk: UUID) -> Patient:
    """The readable patient with ``_PAGE_FIELDS`` only, read once per request (#372).

    The header, the summary and the reference of a patient page used to read the row each: three
    queries, and three authorized querysets built, for one patient. The core's ``request_memo``
    keeps the values (never the model) after ``readable_patients`` authorized them, and each call
    gets its own instance; ``NotFound`` is not kept, and after any record write it is read again.
    The other fields are deferred: only these helpers use it.
    """

    # ``from_db`` with some fields wants them in the model's order.
    names = [field.attname for field in Patient._meta.concrete_fields if field.attname in _PAGE_FIELDS]

    def load() -> tuple[str, tuple[Any, ...]]:
        rows = readable_patients(actor)
        found = rows.filter(pk=pk).values_list(*names).first()
        if found is None:
            raise NotFound()
        return rows.db, tuple(found)

    using, values = request_memo("med_patients.page_patient", (getattr(actor, "pk", None), pk), load)
    return Patient.from_db(using, names, list(values))


def _readable_ref(actor: Any, patient_id: object) -> _PatientRef:
    """``_readable`` for a method that needs only the ``sysid`` and the registry: read once per request."""
    pk = as_uuid(patient_id, field="patient_id")
    patient = _page_patient(actor, pk)
    return _PatientRef(patient.pk, patient.registry_id)


def _header(actor: Any, pk: UUID) -> PatientHeader:
    from django.core.exceptions import PermissionDenied

    from .services import needs_guardian

    patient = _page_patient(actor, pk)
    try:
        writable = writable_patients(actor).filter(pk=patient.pk).exists()
    except PermissionDenied:
        writable = False
    return PatientHeader(
        sysid=patient.pk,
        code=patient.code,
        display_name=patient.display_name,
        full_name=patient.full_name,
        social_name=patient.social_name,
        birth_date=patient.birth_date,
        age=age_on(patient.birth_date, clinic_today(actor=actor)),
        sex=patient.sex,
        status=patient.status,
        needs_guardian=needs_guardian(patient, actor),
        processing_restricted=patient.processing_restricted,
        anonymized=patient.anonymized_at is not None,
        writable=writable,
        revision=patient.revision,
    )


def _writable(actor: Any, patient_id: object, *, lock: bool = False) -> Patient:
    """The patient for a write: ``NotFound`` when unreadable, ``Forbidden`` when only readable."""
    pk = as_uuid(patient_id, field="patient_id")
    rows = writable_patients(actor)
    if lock:
        rows = rows.select_for_update()
    patient = rows.filter(pk=pk).first()
    if patient is None:
        _readable(actor, pk)  # NotFound when the actor does not even read it.
        raise Forbidden()
    return patient


def _check_revision(record: Any, expected_revision: int) -> None:
    if record.revision != _revision(expected_revision):
        raise Conflict("stale_revision")


def _require_changeable(patient: Patient) -> None:
    if patient.anonymized_at is not None:
        raise Conflict("anonymized", gettext("Paciente anonimizado: o cadastro é somente leitura."))
    if patient.processing_restricted:
        raise Conflict("processing_restricted", gettext("O tratamento dos dados deste paciente está restrito."))


def _publish(actor: Any, name: str, patient: Patient) -> None:
    from skeleton.service_api.events import EventService

    EventService().publish(
        actor=actor,
        event_type=f"{APP_LABEL}.{name}",
        record_id=patient.pk,
        data=(("code", patient.code), ("status", patient.status), ("registry", str(patient.registry_id))),
    )


def _default_writable_registry(actor: Any, registry_id: object) -> PatientRegistry:
    from skeleton.access.policies import require_parent_action

    if registry_id is not None:
        pk = as_uuid(registry_id, field="registry_id")
        registry = readable_registries(actor).filter(pk=pk).first()
    else:
        registry = readable_registries(actor).filter(is_default=True).first()
    if registry is None:
        raise NotFound()
    require_parent_action(Patient, registry, user=actor, action="create")
    return registry


def _input_values(data: object, kind: type) -> dict[str, Any]:
    if not isinstance(data, kind):
        raise InvalidInput({"data": [gettext("Use {name}.").format(name=kind.__name__)]})
    return {field.name: getattr(data, field.name) for field in fields(data)}


def _row(actor: Any, model: type, row_id: object, *, field: str, write: bool) -> Any:
    """A guardian or coverage: ``NotFound`` when unreadable, ``Forbidden`` when only readable."""
    from skeleton.access.policies import authorized_queryset

    pk = as_uuid(row_id, field=field)
    if write:
        row = authorized_queryset(model, user=actor, action="update").select_for_update().filter(pk=pk).first()
        if row is not None:
            return row
    row = authorized_queryset(model, user=actor, action="read").filter(pk=pk).first()
    if row is None:
        raise NotFound()
    if write:
        raise Forbidden()
    return row


def _patient_for_child(actor: Any, patient_id: object) -> Patient:
    """The live, changeable patient a new guardian or coverage is added to."""
    from skeleton.access.policies import require_parent_action

    patient = _readable(actor, patient_id)
    require_parent_action(PatientGuardian, patient, user=actor, action="create")
    _require_changeable(patient)
    return patient


def _unmark_other_primary(actor: Any, patient_id: UUID, keep: UUID | None) -> None:
    from skeleton.access.policies import authorized_queryset

    rows = authorized_queryset(PatientCoverage, user=actor, action="update").filter(
        patient_id=patient_id, is_primary=True
    )
    if keep is not None:
        rows = rows.exclude(pk=keep)
    for row in rows.select_for_update():
        row.is_primary = False
        row.save(update_fields={"is_primary"})


def _publish_consent(actor: Any, row: Consent) -> None:
    from skeleton.service_api.events import EventService

    EventService().publish(
        actor=actor,
        event_type=f"{APP_LABEL}.consent_changed",
        record_id=row.pk,
        data=(("patient", str(row.patient_id)), ("purpose", row.purpose), ("status", row.status)),
    )


def _timeline_cursor(cursor: object) -> tuple[datetime | None, str]:
    if cursor is None:
        return None, ""
    try:
        at, source = str(cursor).split("|", 1)
        parsed = datetime.fromisoformat(at)
    except ValueError:
        raise InvalidInput({"cursor": [gettext("Cursor inválido.")]}) from None
    if parsed.tzinfo is None:
        raise InvalidInput({"cursor": [gettext("Cursor inválido.")]})
    return parsed, source


def _system_only(actor: Any) -> None:
    """A method made for jobs and consumers (#293): a person never calls it, not even an admin."""
    if actor is not None:
        raise Forbidden(gettext("Operação só para tarefas do sistema."))


def _patient_for_notice(actor: Any, patient_id: object, *, lock: bool = False) -> Patient:
    """The patient a notice is about: readable by the actor, or alive in the system context's tenant."""
    if actor is not None:
        return _readable(actor, patient_id)
    rows = Patient.objects.select_related("registry")
    if lock:
        rows = rows.select_for_update(of=("self",))
    patient = rows.filter(pk=as_uuid(patient_id, field="patient_id")).first()
    if patient is None:
        raise NotFound()
    return patient


def _portal_item(item: Any) -> tuple[UUID, frozenset[str]]:
    """One item of a portal resolver (#423): a bare ``sysid`` sees everything; a pair, its known scopes."""
    if isinstance(item, tuple | list):
        pk, scopes = item
        if isinstance(scopes, str) or not isinstance(scopes, tuple | list | set | frozenset):
            raise TypeError("scopes")
        return as_uuid(pk, field="patient_id"), frozenset(scopes) & frozenset(PORTAL_SCOPES)
    return as_uuid(item, field="patient_id"), frozenset(PORTAL_SCOPES)


def _portal_linked(actor: Any, patient_id: object, *, lock: bool = False) -> Patient:
    """A patient the external person acts for (scope ``act``, #423), or ``NotFound`` (also for any other)."""
    pk = as_uuid(patient_id, field="patient_id")
    if pk not in {item.sysid for item in PatientService().portal_patients(actor=actor, scope="act")}:
        raise NotFound()
    rows = Patient.objects.select_for_update(of=("self",)) if lock else Patient.objects
    patient = rows.filter(pk=pk).first()
    if patient is None:
        raise NotFound()
    return patient


def _reachable(rows: Any) -> Any:
    """The patients a notice may consider: active, not anonymized, not restricted (#301)."""
    return rows.filter(status=Patient.Status.ACTIVE, anonymized_at__isnull=True, processing_restricted=False)


def _pk(row: Any) -> UUID:
    return row.pk


def _require_privacy_manager(actor: Any, patient: Patient) -> None:
    """Privacy operations need ``manage_access`` on the registry: table permission plus owner or admin."""
    from django.core.exceptions import PermissionDenied

    from skeleton.access.policies import require_record_action

    try:
        require_record_action(patient.registry, user=actor, action="manage_access")
    except PermissionDenied:
        raise Forbidden() from None


# ------------------------------------------------------------------------------------ service


_ACCENTED = "ÁÀÂÃÄÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇÑáàâãäéèêëíìîïóòôõöúùûüçñ"
_PLAIN = "AAAAAEEEEIIIIOOOOOUUUUCNaaaaaeeeeiiiiooooouuuucn"


def _same(row: Any) -> Any:
    return row


def _guardians_named(actor: Any, words: list[str]) -> Any:
    """The guardians the actor reads whose name has every word, without accents or case (#220).

    Empty when the actor reads no guardian. The name goes through the database's ``TRANSLATE``
    and ``LOWER``, as ``normalize_name`` writes the patient's ``search_name``.
    """
    from django.core.exceptions import PermissionDenied
    from django.db.models import F, Func, Value
    from django.db.models.functions import Lower

    from skeleton.access.policies import authorized_queryset

    try:
        rows = authorized_queryset(PatientGuardian, user=actor, action="read")
    except PermissionDenied:
        return PatientGuardian.objects.none()
    rows = rows.annotate(plain_name=Lower(Func(F("name"), Value(_ACCENTED), Value(_PLAIN), function="TRANSLATE")))
    for word in words:
        rows = rows.filter(plain_name__contains=word)
    return rows


def _searched(actor: Any, query: object, status: str | None) -> tuple[Any, str, list[str]]:
    """The patients the actor reads that the query finds, how it was read and its words."""
    from django.db.models import Q

    from .services import search_filter

    rows = readable_patients(actor)
    if status is not None:
        if status not in Patient.Status.values:
            raise InvalidInput({"status": [gettext("Situação desconhecida.")]})
        rows = rows.filter(status=status)
    kind, value = search_filter(query if isinstance(query, str) else "")
    words: list[str] = []
    if kind == "cpf":
        rows = rows.filter(cpf=value)
    elif kind == "code":
        rows = rows.filter(code=value)
    elif kind == "phone":
        words = [value]
        rows = rows.filter(Q(phone__endswith=value) | Q(phone_secondary__endswith=value))
    elif kind == "short_phone":
        rows = rows.none()
    else:
        words = value.split()[:8]
        if not words:
            return rows, "all", words
        own = Q()
        for word in words:
            own &= Q(search_name__contains=word)
        rows = rows.filter(own | Q(pk__in=_guardians_named(actor, words).values("patient_id")))
    return rows, kind, words


def _own_name_matches(row: Patient, words: list[str]) -> bool:
    return all(word in row.search_name for word in words)


def phone_key(value: object) -> tuple[str, str] | None:
    """A Brazilian phone as (area code, last 8 digits), or ``None`` (#439).

    The country code (55) and the ninth digit of a mobile are left out: WhatsApp sends the number
    with the country code, and some numbers without the ninth digit.
    """
    from .validators import digits

    number = digits(str(value or ""))
    if len(number) in (12, 13) and number.startswith("55"):
        number = number[2:]
    if len(number) == 11 and number[2] == "9":
        number = number[:2] + number[3:]
    if len(number) != 10 or number[0] == "0":
        return None
    return number[:2], number[2:]


def _phone_end(row: Patient, tail: str) -> str:
    """The last four digits of the phone that ends in ``tail``, or of the main phone (or the other)."""
    from .validators import digits

    phones = [digits(row.phone), digits(row.phone_secondary)]
    matched = next((phone for phone in phones if tail and phone.endswith(tail)), "")
    return (matched or next((phone for phone in phones if phone), ""))[-4:]


class PatientService(ServiceAPI):
    """Patients of the current organization: registry, identification, contacts and consents."""

    app_label = APP_LABEL

    # ------------------------------------------------------------------ registry

    @service_method(read_only=False, since="0.1.0")
    def setup(
        self,
        *,
        actor: Any,
        name: str,
        writer_group_ids: tuple[UUID, ...] = (),
        reader_group_ids: tuple[UUID, ...] = (),
        idempotency_key: str,
    ) -> RegistryInfo:
        """Create the organization's default patient registry and share it with groups.

        Autorização: a capacidade ``access.manage`` (administrador da organização) e ``create`` em
        med_patients.patientregistry.
        Erros: Forbidden sem a capacidade ou a permissão de tabela; InvalidInput para nome vazio,
        chave inválida, mais de 20 grupos ou grupo de outra organização; Conflict("already_set_up")
        quando a organização já tem um cadastro padrão criado com outra chave.
        Efeitos: cria o cadastro (privado, dono o ator), dá ao papel ``member`` leitura e alteração
        da tabela do cadastro, concede leitura e alteração aos grupos de escrita e leitura aos de
        leitura; tudo na transação do chamador. A mesma chave do mesmo ator devolve o cadastro já
        criado, sem repetir concessões.
        """
        from skeleton.access.policies import has_table_permission
        from skeleton.service_api.access import AccessService
        from skeleton.tenancy.context import current_context

        from .services import deterministic_id

        key = _key(idempotency_key)
        writers = _group_ids(writer_group_ids, "writer_group_ids")
        readers = tuple(group for group in _group_ids(reader_group_ids, "reader_group_ids") if group not in writers)
        clean_name = str(name or "").strip()
        if not clean_name or len(clean_name) > 120:
            raise InvalidInput({"name": [gettext("Informe o nome do cadastro (até 120 caracteres).")]})
        _require_access_manager(actor)
        if not has_table_permission(PatientRegistry, user=actor, action="create"):
            raise Forbidden()
        sysid = deterministic_id("registry", actor, key)
        existing = PatientRegistry.objects.filter(pk=sysid).first()
        if existing is not None:
            return registry_info(existing, writable=True)
        if PatientRegistry.objects.filter(is_default=True).exists():
            raise Conflict("already_set_up")
        registry = PatientRegistry(
            sysid=sysid,
            organization_id=current_context().organization_id,
            owner_id=actor.pk,
            visibility=PatientRegistry.Visibility.PRIVATE,
            name=clean_name,
            is_default=True,
        )
        registry.save()
        access = AccessService()
        access.grant_member_table_access(actor=actor, table_key=REGISTRY_TABLE, actions=("read", "update"))
        for group in writers:
            for action in ("read", "update"):
                access.grant_record_access(
                    actor=actor, table_key=REGISTRY_TABLE, record_id=registry.pk, action=action, group_id=group
                )
        for group in readers:
            access.grant_record_access(
                actor=actor, table_key=REGISTRY_TABLE, record_id=registry.pk, action="read", group_id=group
            )
        return registry_info(registry, writable=True)

    @service_method(read_only=True, since="0.1.0")
    def registries(self, *, actor: Any) -> tuple[RegistryInfo, ...]:
        """Patient registries the actor reads, the default one first.

        Autorização: TablePermission read em med_patients.patientregistry e leitura de cada cadastro.
        Erros: Forbidden sem a permissão de tabela; Unavailable com a app desativada.
        Efeitos: nenhum.
        """
        rows = list(readable_registries(actor))
        writable = ids_allowed(writable_registries, actor)
        return tuple(registry_info(row, writable=row.pk in writable) for row in rows)

    # ------------------------------------------------------------------ reading

    @service_method(read_only=True, since="0.1.0")
    def search(
        self,
        *,
        actor: Any,
        query: str = "",
        status: str | None = None,
        cursor: str | None = None,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> Page[PatientSummary]:
        """Patients the actor reads, by name order, filtered by a free-text query and a status.

        ``query`` with 11 digits forming a valid CPF is an exact CPF; ``P`` and digits is a code; 4
        or more digits (#220) are the end of a phone number, and 1 to 3 digits find nothing;
        anything else matches every word of the name or social name, without accents, or of the
        name of one of the patient's guardians (#220), read with the patient.
        Autorização: leitura do cadastro de cada paciente.
        Erros: InvalidInput para situação desconhecida, cursor ou tamanho de página inválidos;
        Forbidden sem a permissão de tabela do cadastro.
        Efeitos: nenhum.
        """
        rows, _kind, _words = _searched(actor, query, status)
        return paginate(rows, convert=patient_summary, cursor=cursor, page_size=page_size, key=("search_name", "sysid"))

    @service_method(read_only=True, since="0.5.0")
    def lookup(
        self,
        *,
        actor: Any,
        query: str = "",
        status: str | None = None,
        cursor: str | None = None,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> PatientLookup:
        """The registry's search page (#220): ``search`` with what confirms the person on the phone.

        Each ``PatientHit`` brings the last four digits of the phone that matched (or of the main
        one) and, when the patient was found by a guardian's name, that guardian's name. ``kind``
        says how the query was read, so the page can ask for 4 digits when it got fewer.
        Autorização: leitura do cadastro de cada paciente (e dos responsáveis dele, junto).
        Erros: como ``search``.
        Efeitos: nenhum.
        """
        rows, kind, words = _searched(actor, query, status)
        page = paginate(rows, convert=_same, cursor=cursor, page_size=page_size, key=("search_name", "sysid"))
        named: dict[UUID, str] = {}
        if kind == "name":
            matched = _guardians_named(actor, words).filter(patient_id__in=[row.pk for row in page.items])
            for patient_id, name in matched.order_by("created_at", "sysid").values_list("patient_id", "name"):
                named.setdefault(patient_id, name)
        hits = tuple(
            PatientHit(
                patient_summary(row),
                _phone_end(row, words[0] if kind == "phone" else ""),
                "" if _own_name_matches(row, words) else named.get(row.pk, ""),
            )
            for row in page.items
        )
        return PatientLookup(kind, Page(hits, page.next_cursor, page.page_size))

    @service_method(read_only=True, since="0.1.0")
    def get(self, *, actor: Any, patient_id: UUID) -> PatientInfo:
        """Everything the app keeps about one patient.

        Autorização: leitura do cadastro do paciente.
        Erros: NotFound para paciente inexistente, de outra organização ou ilegível (a mesma resposta).
        Efeitos: nenhum.
        """
        from django.core.exceptions import PermissionDenied

        from .services import needs_guardian

        patient = _readable(actor, patient_id)
        try:
            writable = writable_patients(actor).filter(pk=patient.pk).exists()
        except PermissionDenied:
            writable = False  # A token without the update scope reads, and the page offers no edit.
        return patient_info(patient, writable=writable, needs_guardian=needs_guardian(patient, actor))

    @service_method(read_only=True, since="0.1.0", allow_system=True)
    def summary(self, *, actor: Any, patient_id: UUID) -> PatientSummary:
        """Code, display name, birth date and status of one patient.

        Since 0.23.0 a job or consumer (``actor=None``, in ``system_context``) reads it too, for a
        patient of the context's organization (#417: the charge an app creates by its origin).
        Autorização: leitura do cadastro do paciente; ``actor=None`` em ``system_context``.
        Erros: NotFound para paciente inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        pk = as_uuid(patient_id, field="patient_id")
        if actor is None:
            return patient_summary(_patient_for_notice(None, pk))
        return request_memo("med_patients.summary", pk, lambda: patient_summary(_page_patient(actor, pk)))

    @service_method(read_only=True, since="0.2.0")
    def header(self, *, actor: Any, patient_id: UUID) -> PatientHeader:
        """The header of the patient pages of every app: name, code, age, sex, status and the warnings.

        The template ``med_patients/templates/med_patients/_patient_header.html`` shows it; the other apps include it in
        their patient tabs instead of building their own.
        Autorização: leitura do cadastro do paciente.
        Erros: NotFound para paciente inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        pk = as_uuid(patient_id, field="patient_id")
        return request_memo("med_patients.header", pk, lambda: _header(actor, pk))

    @service_method(read_only=True, since="0.1.0")
    def summaries(self, *, actor: Any, patient_ids: tuple[UUID, ...]) -> tuple[PatientSummary, ...]:
        """Summaries of up to 200 patients, in the order asked; the ones the actor does not read are left out.

        Autorização: leitura do cadastro de cada paciente.
        Erros: InvalidInput para mais de 200 identificadores ou identificador inválido.
        Efeitos: nenhum.
        """
        if not isinstance(patient_ids, tuple) or len(patient_ids) > MAX_SUMMARIES:
            raise InvalidInput({"patient_ids": [gettext("Informe até 200 pacientes.")]})
        wanted = [as_uuid(item, field="patient_ids") for item in patient_ids]
        unique = tuple(dict.fromkeys(wanted))
        if not unique:
            return ()

        def load() -> tuple[PatientSummary, ...]:
            found = {patient.pk: patient for patient in readable_patients(actor).filter(pk__in=unique)}
            return tuple(patient_summary(found[pk]) for pk in unique if pk in found)

        return request_memo("med_patients.summaries", unique, load)

    @service_method(read_only=True, since="0.2.0", allow_external=True)
    def portal_patients(self, *, actor: Any, scope: str = "") -> tuple[PatientSummary, ...]:
        """The patients the external person of the portal acts for: the ones the app that admitted
        the person linked to the access (``register_portal_patients``), live and in the organization.

        With ``scope`` (one of ``PORTAL_SCOPES``, #423), only the patients whose link lets the person
        see that part: the methods of the portal ask for theirs. Only in the portal. A resolver that
        fails, or returns something other than identifiers or ``(identifier, scopes)``, adds nothing
        (logged by code and error type).
        Autorização: só no portal, pela ligação da app que admitiu a pessoa.
        Erros: Forbidden fora do portal; NotFound sem acesso externo ativo; InvalidInput para
        escopo desconhecido.
        Efeitos: nenhum.
        """
        from skeleton.service_api.external import ExternalAccessService

        from .extension import PORTAL_PATIENTS, call_safely

        if scope and scope not in PORTAL_SCOPES:
            raise InvalidInput({"scope": [gettext("Escopo do portal desconhecido.")]})
        access = ExternalAccessService().me(actor=actor)
        wanted: dict[UUID, frozenset[str]] = {}
        for code, resolver in PORTAL_PATIENTS.all():
            if code.split(".", 1)[0] != access.app_label:
                continue
            ok, found = call_safely(code, resolver, actor=actor, access_id=access.sysid)
            if not ok:
                continue
            try:
                items = [_portal_item(item) for item in tuple(found or ())[:MAX_SUMMARIES]]
            except (InvalidInput, TypeError, ValueError):
                continue
            for pk, scopes in items:
                wanted[pk] = wanted.get(pk, frozenset()) | scopes
        if scope:
            wanted = {pk: scopes for pk, scopes in wanted.items() if scope in scopes}
        if not wanted:
            return ()
        # The portal reaches no member record by access: the app's link above is the authorization.
        rows = {row.pk: row for row in Patient.objects.filter(pk__in=tuple(wanted))}
        return tuple(patient_summary(rows[pk]) for pk in wanted if pk in rows)

    @service_method(read_only=True, since="0.1.0")
    def find_duplicates(
        self, *, actor: Any, cpf: str = "", full_name: str = "", birth_date: date | None = None
    ) -> tuple[PatientSummary, ...]:
        """Live patients that look like the same person: same CPF, or same name and birth date.

        Autorização: leitura do cadastro de cada paciente.
        Erros: nenhum além do contrato.
        Efeitos: nenhum.
        """
        from django.db.models import Q

        from . import validators

        condition = Q(pk__in=())
        plain = validators.digits(cpf)
        if plain:
            condition |= Q(cpf=plain)
        name = validators.normalize_name(full_name)
        if name and birth_date is not None:
            condition |= Q(search_name__startswith=name, birth_date=birth_date)
        rows = readable_patients(actor).filter(condition).order_by("search_name", "sysid")[:20]
        return tuple(patient_summary(row) for row in rows)

    # ------------------------------------------------------------------ commands

    @service_method(read_only=False, since="0.1.0")
    def create(
        self,
        *,
        actor: Any,
        data: PatientInput,
        registry_id: UUID | None = None,
        idempotency_key: str | None = None,
    ) -> PatientInfo:
        """Register a patient in a registry (the default one when not given).

        Autorização: alteração (``update``) no cadastro.
        Erros: NotFound para cadastro inexistente ou ilegível; Forbidden se só lê o cadastro;
        InvalidInput com o nome do campo inválido (nunca o valor); Conflict("integrity_conflict")
        para CPF já cadastrado entre os vivos.
        Efeitos: valida tudo, depois tira o código da sequência sem lacunas, grava o paciente e
        publica ``med_patients.patient_created``. A mesma chave do mesmo ator devolve o paciente
        já criado.
        """
        from skeleton.service_api.sequences import SequenceService
        from skeleton.tenancy.context import current_context

        from .registration import PATIENT_SEQUENCE
        from .services import apply_search_name, clean_patient_values, deterministic_id

        if not isinstance(data, PatientInput):
            raise InvalidInput({"data": [gettext("Use PatientInput.")]})
        values = clean_patient_values(
            {field.name: getattr(data, field.name) for field in fields(data)},
            partial=False,
            today=clinic_today(actor=actor),
        )
        registry = _default_writable_registry(actor, registry_id)
        sysid = None
        if idempotency_key is not None:
            sysid = deterministic_id("patient", actor, _key(idempotency_key))
            existing = readable_patients(actor).filter(pk=sysid).first()
            if existing is not None:
                return patient_info(existing, writable=True)
        number = SequenceService().next_number(actor=actor, key=PATIENT_SEQUENCE)
        patient = Patient(organization_id=current_context().organization_id, registry=registry, code=number.formatted)
        if sysid is not None:
            patient.sysid = sysid
        for name, value in values.items():
            setattr(patient, name, value)
        apply_search_name(patient)
        patient.save()
        _publish(actor, "patient_created", patient)
        return patient_info(patient, writable=True)

    @service_method(read_only=False, since="0.1.0")
    def update(
        self, *, actor: Any, patient_id: UUID, changes: tuple[tuple[str, Scalar], ...], expected_revision: int
    ) -> PatientInfo:
        """Change identification, contact or address fields of a patient, with CAS.

        Accepted fields: those of ``PatientInput``. Code, registry, status, anonymization and the
        processing restriction have their own operations.
        Autorização: alteração no cadastro do paciente.
        Erros: NotFound; Forbidden se só lê; InvalidInput com o nome do campo; Conflict
        ("stale_revision", "processing_restricted", "anonymized", "integrity_conflict").
        Efeitos: grava só os campos que mudaram e publica ``med_patients.patient_updated``; sem
        mudança real, não grava nem publica.
        """
        from .services import apply_search_name, clean_patient_values

        if not isinstance(changes, tuple) or not all(isinstance(item, tuple) and len(item) == 2 for item in changes):
            raise InvalidInput({"changes": [gettext("Use pares (campo, valor).")]})
        values = clean_patient_values(dict(changes), partial=True, today=clinic_today(actor=actor))
        patient = _writable(actor, patient_id, lock=True)
        _check_revision(patient, expected_revision)
        _require_changeable(patient)
        changed = {name for name, value in values.items() if getattr(patient, name) != value}
        if not changed:
            return patient_info(patient, writable=True)
        for name in changed:
            setattr(patient, name, values[name])
        if changed & {"full_name", "social_name"}:
            apply_search_name(patient)
            changed.add("search_name")
        patient.save(update_fields=changed)
        _publish(actor, "patient_updated", patient)
        return patient_info(patient, writable=True)

    @service_method(read_only=False, since="0.1.0")
    def set_status(
        self,
        *,
        actor: Any,
        patient_id: UUID,
        status: str,
        expected_revision: int,
        deceased_on: date | None = None,
    ) -> PatientInfo:
        """Mark a patient active, inactive or deceased (with the date of death), with CAS.

        Autorização: alteração no cadastro do paciente.
        Erros: NotFound; Forbidden; InvalidInput para situação desconhecida, óbito sem data ou data
        futura; Conflict("stale_revision", "anonymized").
        Efeitos: grava a situação e publica ``med_patients.patient_status_changed``.
        """
        if status not in Patient.Status.values:
            raise InvalidInput({"status": [gettext("Situação desconhecida.")]})
        if status == Patient.Status.DECEASED:
            if not isinstance(deceased_on, date) or deceased_on > clinic_today(actor=actor):
                raise InvalidInput({"deceased_on": [gettext("Informe a data do óbito, que não pode ser futura.")]})
        else:
            deceased_on = None
        patient = _writable(actor, patient_id, lock=True)
        _check_revision(patient, expected_revision)
        if patient.anonymized_at is not None:
            raise Conflict("anonymized")
        if (patient.status, patient.deceased_on) == (status, deceased_on):
            return patient_info(patient, writable=True)
        patient.status = status
        patient.deceased_on = deceased_on
        patient.save(update_fields={"status", "deceased_on"})
        _publish(actor, "patient_status_changed", patient)
        return patient_info(patient, writable=True)

    @service_method(read_only=False, since="0.1.0")
    def delete(self, *, actor: Any, patient_id: UUID, expected_revision: int) -> None:
        """Delete a patient (tombstone), with CAS; guardians, coverages and consents disappear with it.

        Autorização: alteração no cadastro do paciente.
        Erros: NotFound; Forbidden; Conflict("stale_revision"); Conflict("retention", motivo) quando
        uma guarda de retenção registrada veta; Conflict("live_references") quando registros de
        outras apps ainda apontam para o paciente.
        Efeitos: exclusão lógica; os dados continuam no banco e voltam com ``restore``.
        """
        patient = _writable(actor, patient_id, lock=True)
        _check_revision(patient, expected_revision)
        from .extension import retention_vetoes

        reasons = retention_vetoes(actor=actor, patient=patient)
        if reasons:
            raise Conflict("retention", "; ".join(reasons))
        patient.delete()

    @service_method(read_only=False, since="0.1.0")
    def restore(self, *, actor: Any, patient_id: UUID, expected_revision: int) -> PatientInfo:
        """Bring back a deleted patient with the same identifier, code and data, with CAS.

        Autorização: alteração no cadastro do paciente (o cadastro precisa estar vivo).
        Erros: NotFound para paciente inexistente, vivo-ilegível ou de outra organização;
        Conflict("stale_revision"); Conflict("integrity_conflict") quando o CPF já voltou a ser de
        outro paciente vivo.
        Efeitos: desfaz a exclusão lógica; responsáveis, convênios e consentimentos voltam junto.
        """
        patient = _readable(actor, patient_id, include_deleted=True)
        if patient.deleted_at is None:
            raise NotFound()
        _check_revision(patient, expected_revision)
        patient.restore()
        return patient_info(patient, writable=True)

    # ------------------------------------------------------------------ guardians and coverages

    @service_method(read_only=True, since="0.24.0", allow_external=True)
    def portal_guardians(self, *, actor: Any, patient_id: UUID) -> tuple[PortalGuardian, ...]:
        """In the portal (#423): the guardians of a patient the person acts for, by name, no contact.

        The portal app shows them to the patient, who sees whom they authorized to follow them.
        Autorização: só no portal, pela ligação da app do portal com o escopo ``act``.
        Erros: Forbidden fora do portal; NotFound para paciente que a pessoa não representa.
        Efeitos: nenhum.
        """
        patient = _portal_linked(actor, patient_id)
        rows = PatientGuardian.objects.filter(patient=patient).order_by("created_at", "sysid")[:MAX_SUMMARIES]
        return tuple(
            PortalGuardian(row.pk, patient.pk, row.name, row.relationship, row.is_legal_representative) for row in rows
        )

    @service_method(read_only=True, since="0.1.0")
    def guardians(self, *, actor: Any, patient_id: UUID) -> tuple[GuardianInfo, ...]:
        """Guardians and contact people of a patient, in the order they were added.

        Autorização: leitura do cadastro do paciente.
        Erros: NotFound para paciente inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        patient = _readable(actor, patient_id)
        rows = authorized_queryset(PatientGuardian, user=actor, action="read").filter(patient=patient)
        return tuple(guardian_info(row) for row in rows.order_by("created_at", "sysid")[:100])

    @service_method(read_only=False, since="0.1.0")
    def add_guardian(
        self, *, actor: Any, patient_id: UUID, data: GuardianInput, idempotency_key: str | None = None
    ) -> GuardianInfo:
        """Add a guardian or contact person to a patient.

        Autorização: alteração no cadastro do paciente.
        Erros: NotFound; Forbidden se só lê; InvalidInput com o nome do campo;
        Conflict("processing_restricted", "anonymized").
        Efeitos: grava o responsável; a mesma chave do mesmo ator devolve o já criado.
        """
        from .services import clean_guardian_values, deterministic_id

        values = clean_guardian_values(_input_values(data, GuardianInput))
        patient = _patient_for_child(actor, patient_id)
        row = PatientGuardian(organization_id=patient.organization_id, patient=patient, **values)
        if idempotency_key is not None:
            row.sysid = deterministic_id("guardian", actor, _key(idempotency_key))
            existing = PatientGuardian.objects.filter(pk=row.sysid).first()
            if existing is not None:
                return guardian_info(existing)
        row.save()
        return guardian_info(row)

    @service_method(read_only=False, since="0.1.0")
    def update_guardian(
        self, *, actor: Any, guardian_id: UUID, data: GuardianInput, expected_revision: int
    ) -> GuardianInfo:
        """Replace the data of a guardian, with CAS.

        Autorização: alteração no cadastro do paciente.
        Erros: NotFound; Forbidden; InvalidInput; Conflict("stale_revision", "processing_restricted",
        "anonymized").
        Efeitos: grava só os campos que mudaram; sem mudança real, não grava.
        """
        from .services import clean_guardian_values

        values = clean_guardian_values(_input_values(data, GuardianInput))
        row = _row(actor, PatientGuardian, guardian_id, field="guardian_id", write=True)
        _check_revision(row, expected_revision)
        _require_changeable(_readable(actor, row.patient_id))
        changed = {name for name, value in values.items() if getattr(row, name) != value}
        for name in changed:
            setattr(row, name, values[name])
        row.save(update_fields=changed)
        return guardian_info(row)

    @service_method(read_only=False, since="0.1.0")
    def remove_guardian(self, *, actor: Any, guardian_id: UUID, expected_revision: int) -> None:
        """Remove a guardian (tombstone), with CAS.

        Autorização: alteração no cadastro do paciente.
        Erros: NotFound; Forbidden; Conflict("stale_revision", "processing_restricted", "anonymized").
        Efeitos: exclusão lógica do responsável.
        """
        row = _row(actor, PatientGuardian, guardian_id, field="guardian_id", write=True)
        _check_revision(row, expected_revision)
        _require_changeable(_readable(actor, row.patient_id))
        row.delete()

    @service_method(read_only=True, since="0.32.0")
    def phones(self, *, actor: Any, patient_ids: tuple[UUID, ...]) -> tuple[PatientPhone, ...]:
        """The phone of up to 200 patients, for a list where the clinic calls them (#462), in the order asked.

        The main phone, or the second when there is no main one. Left out, the same way for all: who has
        no phone, whose processing is restricted, who died or was anonymized and who the actor does not read.
        Autorização: leitura do cadastro de cada paciente.
        Erros: InvalidInput para mais de 200 identificadores ou identificador inválido.
        Efeitos: nenhum.
        """
        if not isinstance(patient_ids, tuple) or len(patient_ids) > MAX_SUMMARIES:
            raise InvalidInput({"patient_ids": [gettext("Informe até 200 pacientes.")]})
        wanted = tuple(dict.fromkeys(as_uuid(item, field="patient_ids") for item in patient_ids))
        if not wanted:
            return ()

        def load() -> tuple[PatientPhone, ...]:
            rows = (
                readable_patients(actor)
                .filter(pk__in=wanted, processing_restricted=False, anonymized_at__isnull=True)
                .exclude(status=Patient.Status.DECEASED)
                .values_list("pk", "phone", "phone_secondary")
            )
            found = {pk: main or second for pk, main, second in rows}
            return tuple(PatientPhone(pk, found[pk]) for pk in wanted if found.get(pk))

        return request_memo("med_patients.phones", wanted, load)

    @service_method(read_only=True, since="0.32.0")
    def coverages_by_id(self, *, actor: Any, coverage_ids: tuple[UUID, ...]) -> tuple[CoverageInfo, ...]:
        """Up to 200 health plan cards by id in one read (#462): the cards the appointments of a day were booked by.

        A card that does not exist, was removed, is of another organization or that the actor does not
        read is left out, the same way for all.
        Autorização: leitura do cadastro de cada paciente.
        Erros: InvalidInput para mais de 200 identificadores ou identificador inválido.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        if not isinstance(coverage_ids, tuple) or len(coverage_ids) > MAX_SUMMARIES:
            raise InvalidInput({"coverage_ids": [gettext("Informe até 200 carteirinhas.")]})
        wanted = tuple(dict.fromkeys(as_uuid(item, field="coverage_ids") for item in coverage_ids))
        if not wanted:
            return ()
        rows = authorized_queryset(PatientCoverage, user=actor, action="read").filter(pk__in=wanted)
        found = {row.pk: coverage_info(row) for row in rows}
        return tuple(found[pk] for pk in wanted if pk in found)

    @service_method(read_only=True, since="0.1.0")
    def coverages(self, *, actor: Any, patient_id: UUID) -> tuple[CoverageInfo, ...]:
        """Health plan cards of a patient, the primary one first.

        Autorização: leitura do cadastro do paciente.
        Erros: NotFound para paciente inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        patient = _readable_ref(actor, patient_id)
        rows = authorized_queryset(PatientCoverage, user=actor, action="read").filter(patient_id=patient.sysid)
        return tuple(coverage_info(row) for row in rows.order_by("-is_primary", "insurer_name", "sysid")[:50])

    @service_method(read_only=True, since="0.29.0", allow_system=True)
    def coverage(self, *, actor: Any, coverage_id: UUID) -> CoverageInfo:
        """One health plan card by its id: the card an appointment was booked by (#450).

        A job or consumer (``actor=None``, in ``system_context``) reads a card of the context's
        organization: the app that bills the plan learns the id from ``appointment_notice``.
        Autorização: leitura do cadastro do paciente; ``actor=None`` em ``system_context``.
        Erros: NotFound para carteirinha inexistente, removida, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        pk = as_uuid(coverage_id, field="coverage_id")
        rows = PatientCoverage.objects.all()
        if actor is not None:
            rows = authorized_queryset(PatientCoverage, user=actor, action="read")
        row = rows.filter(pk=pk).first()
        if row is None:
            raise NotFound()
        _patient_for_notice(actor, row.patient_id)
        return coverage_info(row)

    @service_method(read_only=True, since="0.32.0")
    def coverage_names(self, *, actor: Any, coverage_ids: tuple[UUID, ...]) -> tuple[CoverageName, ...]:
        """The operator and the plan of up to 200 cards in one read, in the order asked (alaorneto/medvita-core#465).

        A card that does not exist, was removed, is of another organization or that the actor does not
        read is left out, the same way for all.
        Autorização: leitura do cadastro de cada paciente.
        Erros: InvalidInput para mais de 200 identificadores ou identificador inválido.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        if not isinstance(coverage_ids, tuple) or len(coverage_ids) > MAX_SUMMARIES:
            raise InvalidInput({"coverage_ids": [gettext("Informe até 200 carteirinhas.")]})
        wanted = tuple(dict.fromkeys(as_uuid(item, field="coverage_ids") for item in coverage_ids))
        if not wanted:
            return ()
        rows = {
            row.pk: row for row in authorized_queryset(PatientCoverage, user=actor, action="read").filter(pk__in=wanted)
        }
        return tuple(CoverageName(pk, rows[pk].insurer_name, rows[pk].plan_name) for pk in wanted if pk in rows)

    @service_method(read_only=False, since="0.1.0")
    def add_coverage(
        self, *, actor: Any, patient_id: UUID, data: CoverageInput, idempotency_key: str | None = None
    ) -> CoverageInfo:
        """Add a health plan card to a patient; marking it primary unmarks the previous primary one.

        Autorização: alteração no cadastro do paciente.
        Erros: NotFound; Forbidden se só lê; InvalidInput com o nome do campo;
        Conflict("processing_restricted", "anonymized").
        Efeitos: grava o convênio (e desmarca o principal anterior) na mesma transação; a mesma
        chave do mesmo ator devolve o já criado.
        """
        from .services import clean_coverage_values, deterministic_id

        values = clean_coverage_values(_input_values(data, CoverageInput))
        patient = _patient_for_child(actor, patient_id)
        row = PatientCoverage(organization_id=patient.organization_id, patient=patient, **values)
        if idempotency_key is not None:
            row.sysid = deterministic_id("coverage", actor, _key(idempotency_key))
            existing = PatientCoverage.objects.filter(pk=row.sysid).first()
            if existing is not None:
                return coverage_info(existing)
        if row.is_primary:
            _unmark_other_primary(actor, patient.pk, keep=None)
        row.save()
        return coverage_info(row)

    @service_method(read_only=False, since="0.1.0")
    def update_coverage(
        self, *, actor: Any, coverage_id: UUID, data: CoverageInput, expected_revision: int
    ) -> CoverageInfo:
        """Replace the data of a health plan card, with CAS; marking it primary unmarks the others.

        Autorização: alteração no cadastro do paciente.
        Erros: NotFound; Forbidden; InvalidInput; Conflict("stale_revision", "processing_restricted",
        "anonymized").
        Efeitos: grava só os campos que mudaram; sem mudança real, não grava.
        """
        from .services import clean_coverage_values

        values = clean_coverage_values(_input_values(data, CoverageInput))
        row = _row(actor, PatientCoverage, coverage_id, field="coverage_id", write=True)
        _check_revision(row, expected_revision)
        _require_changeable(_readable(actor, row.patient_id))
        changed = {name for name, value in values.items() if getattr(row, name) != value}
        if values["is_primary"] and "is_primary" in changed:
            _unmark_other_primary(actor, row.patient_id, keep=row.pk)
        for name in changed:
            setattr(row, name, values[name])
        row.save(update_fields=changed)
        return coverage_info(row)

    @service_method(read_only=False, since="0.1.0")
    def remove_coverage(self, *, actor: Any, coverage_id: UUID, expected_revision: int) -> None:
        """Remove a health plan card (tombstone), with CAS.

        Autorização: alteração no cadastro do paciente.
        Erros: NotFound; Forbidden; Conflict("stale_revision", "processing_restricted", "anonymized").
        Efeitos: exclusão lógica do convênio.
        """
        row = _row(actor, PatientCoverage, coverage_id, field="coverage_id", write=True)
        _check_revision(row, expected_revision)
        _require_changeable(_readable(actor, row.patient_id))
        row.delete()

    # ------------------------------------------------------------------ consents

    @service_method(read_only=True, since="0.1.0")
    def consent_purposes(self, *, actor: Any) -> tuple[ConsentPurposeInfo, ...]:
        """Consent purposes declared by the apps active in the organization.

        Autorização: vínculo ativo do ator.
        Erros: nenhum além do contrato.
        Efeitos: nenhum.
        """
        from .extension import CONSENT_PURPOSES

        return tuple(
            ConsentPurposeInfo(purpose.code, str(purpose.label), str(purpose.description))
            for _code, purpose in CONSENT_PURPOSES.active(actor)
        )

    @service_method(read_only=True, since="0.1.0")
    def consents(self, *, actor: Any, patient_id: UUID) -> tuple[ConsentInfo, ...]:
        """Every consent of a patient, granted and revoked, the most recent first.

        Autorização: leitura do cadastro do paciente.
        Erros: NotFound para paciente inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        patient = _readable(actor, patient_id)
        rows = authorized_queryset(Consent, user=actor, action="read").filter(patient=patient)
        return tuple(consent_info(row) for row in rows.order_by("-granted_at", "sysid")[:200])

    @service_method(read_only=True, since="0.1.0")
    def has_consent(self, *, actor: Any, patient_id: UUID, purpose: str) -> bool:
        """Whether the patient has a live granted consent for the purpose.

        Autorização: leitura do cadastro do paciente.
        Erros: NotFound para paciente inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        patient = _readable(actor, patient_id)
        rows = authorized_queryset(Consent, user=actor, action="read")
        return rows.filter(patient=patient, purpose=purpose, status=Consent.Status.GRANTED).exists()

    @service_method(read_only=False, since="0.1.0")
    def grant_consent(
        self,
        *,
        actor: Any,
        patient_id: UUID,
        purpose: str,
        collected_via: str,
        term_version: str = "",
        evidence_note: str = "",
        idempotency_key: str,
    ) -> ConsentInfo:
        """Record a granted consent for a purpose; the digitized term goes as an attachment of it.

        Autorização: alteração no cadastro do paciente.
        Erros: NotFound; Forbidden se só lê; InvalidInput para finalidade não registrada (ou de app
        desativada) e forma de coleta desconhecida; Conflict("already_granted") com um consentimento
        vivo para a mesma finalidade; Conflict("processing_restricted", "anonymized").
        Efeitos: grava o consentimento e publica ``med_patients.consent_changed``; a mesma chave do
        mesmo ator devolve o já criado.
        """
        from django.utils import timezone

        from skeleton.access.policies import authorized_queryset, require_parent_action

        from .extension import CONSENT_PURPOSES
        from .services import deterministic_id

        key = _key(idempotency_key)
        if purpose not in dict(CONSENT_PURPOSES.active(actor)):
            raise InvalidInput({"purpose": [gettext("Finalidade não registrada.")]})
        if collected_via not in Consent.CollectedVia.values or collected_via in (
            Consent.CollectedVia.LINK,
            Consent.CollectedVia.PORTAL,
        ):
            # "link" and "portal" are the patient's own (``grant_consent_by_patient``, #300; the portal, #419).
            raise InvalidInput({"collected_via": [gettext("Escolha uma das opções.")]})
        if len(str(term_version)) > 40 or len(str(evidence_note)) > 2000:
            raise InvalidInput({"evidence_note": [gettext("Texto longo demais.")]})
        patient = _readable(actor, patient_id)
        require_parent_action(Consent, patient, user=actor, action="create")
        _require_changeable(patient)
        sysid = deterministic_id("consent", actor, key)
        existing = Consent.objects.filter(pk=sysid).first()
        if existing is not None:
            return consent_info(existing)
        live = authorized_queryset(Consent, user=actor, action="read").filter(
            patient=patient, purpose=purpose, status=Consent.Status.GRANTED
        )
        if live.exists():
            raise Conflict("already_granted")
        row = Consent(
            sysid=sysid,
            organization_id=patient.organization_id,
            patient=patient,
            purpose=purpose,
            status=Consent.Status.GRANTED,
            granted_at=timezone.now(),
            collected_via=collected_via,
            term_version=str(term_version).strip(),
            evidence_note=str(evidence_note).strip(),
        )
        row.save()
        _publish_consent(actor, row)
        return consent_info(row)

    @service_method(read_only=False, since="0.1.0")
    def revoke_consent(self, *, actor: Any, consent_id: UUID, expected_revision: int) -> ConsentInfo:
        """Revoke a granted consent, with CAS; the row stays, with the revocation time.

        Autorização: alteração no cadastro do paciente.
        Erros: NotFound; Forbidden; Conflict("stale_revision"); Conflict("already_revoked").
        Efeitos: grava a revogação e publica ``med_patients.consent_changed``.
        """
        from django.utils import timezone

        row = _row(actor, Consent, consent_id, field="consent_id", write=True)
        _check_revision(row, expected_revision)
        if row.status == Consent.Status.REVOKED:
            raise Conflict("already_revoked")
        row.status = Consent.Status.REVOKED
        row.revoked_at = timezone.now()
        row.save(update_fields={"status", "revoked_at"})
        _publish_consent(actor, row)
        return consent_info(row)

    # ------------------------------------------------------------------ notices (#293)

    @service_method(read_only=True, since="0.10.0", allow_system=True)
    def contact_for(self, *, actor: Any, patient_id: UUID, purpose: str) -> PatientContact:
        """Whether a notice of ``purpose`` may go to the patient, and by which channel and contact (#294).

        The check is made here, every time: the patient alive in the registry (not anonymized nor
        deceased), processing not restricted, a live consent for the purpose, a legal
        representative for a minor and a contact for the preferred channel. Refused, the contact
        fields come empty and ``reason`` says why (``CONTACT_REASONS``). Never the address, a
        document nor anything clinical.
        Autorização: leitura do cadastro do paciente; ``actor=None`` em ``system_context`` (um job
        ou consumidor), com o paciente vivo na organização do contexto.
        Erros: NotFound para paciente inexistente, de outra organização ou ilegível; InvalidInput
        para finalidade não registrada ou de app desativada.
        Efeitos: nenhum.
        """
        from .extension import CONSENT_PURPOSES
        from .services import needs_guardian

        if not isinstance(purpose, str) or purpose not in dict(CONSENT_PURPOSES.active(actor)):
            raise InvalidInput({"purpose": [gettext("Finalidade não registrada.")]})
        patient = _patient_for_notice(actor, patient_id)

        def refused(reason: str) -> PatientContact:
            return PatientContact(patient.pk, False, reason)

        if patient.anonymized_at is not None:
            return refused("anonymized")
        if patient.status == Patient.Status.DECEASED:
            return refused("deceased")
        if patient.processing_restricted:
            return refused("restricted")
        if not Consent.objects.filter(patient=patient, purpose=purpose, status=Consent.Status.GRANTED).exists():
            return refused("no_consent")
        if needs_guardian(patient, actor):
            return refused("guardian_required")
        channel = str(patient.contact_preference)
        phone = patient.phone or patient.phone_secondary
        email = patient.email
        if channel in (Patient.ContactPreference.PHONE, Patient.ContactPreference.WHATSAPP) and phone:
            email = ""
        elif channel == Patient.ContactPreference.EMAIL and email:
            phone = ""
        else:
            return refused("no_channel")
        first = (patient.display_name.split() or [""])[0]
        return PatientContact(patient.pk, True, "", channel, phone=phone, email=email, first_name=first)

    @service_method(read_only=True, since="0.32.0")
    def notice_route(self, *, actor: Any, patient_id: UUID, purpose: str) -> NoticeRoute:
        """Whether ``send_notice`` would reach the patient now and by which channel (#462): a page says it before asking.

        The same checks of ``contact_for``, plus an active app that delivers on the channel. It promises
        nothing: ``send_notice`` checks again when the notice goes.
        Autorização: leitura do cadastro do paciente.
        Erros: NotFound para paciente ilegível; InvalidInput para finalidade não registrada ou de app desativada.
        Efeitos: nenhum. Nunca devolve o contato.
        """
        from .extension import notice_sender

        contact = self.contact_for(actor=actor, patient_id=patient_id, purpose=purpose)
        if not contact.allowed:
            return NoticeRoute(contact.patient_id, False, contact.reason)
        try:
            sender = notice_sender(actor, contact.channel)
        except Unavailable:
            sender = None
        if sender is None:
            return NoticeRoute(contact.patient_id, False, "no_sender", contact.channel)
        return NoticeRoute(contact.patient_id, True, "", contact.channel)

    @service_method(read_only=False, since="0.20.0", allow_system=True)
    def send_notice(
        self, *, actor: Any, patient_id: UUID, purpose: str, text: str, idempotency_key: str
    ) -> NoticeResult:
        """Queue a utility notice on the preferred channel, rechecking contact and consent on every call (#409).

        A refusal returns a code from ``NOTICE_REASONS``. A duplicate is already queued, not a new delivery.
        The provider owns the message and deduplicates the caller's key per patient and purpose.
        Autorização: leitura do cadastro como em ``contact_for``, inclusive em contexto de sistema
        com ``actor=None``. Só finalidades de aviso de utilidade.
        Erros: NotFound para paciente ilegível, InvalidInput para finalidade, texto ou chave inválidos,
        Conflict("idempotency_mismatch") para conteúdo diferente na mesma chave, Unavailable para
        falha ou ambiguidade do provedor.
        Efeitos: enfileira no provedor ativo ou no MailService para e-mail. Nunca devolve o contato.
        """
        from skeleton.tenancy.context import current_context

        from .extension import CONSENT_PURPOSES, notice_sender

        key = _key(idempotency_key)
        if not key.strip():
            raise InvalidInput({"idempotency_key": [gettext("Informe uma chave de idempotência.")]})
        if not isinstance(text, str) or not text.strip() or len(text) > 100_000 or "\x00" in text:
            raise InvalidInput({"text": [gettext("Informe o texto do aviso com até 100 mil caracteres.")]})
        contact = self.contact_for(actor=actor, patient_id=patient_id, purpose=purpose)
        if dict(CONSENT_PURPOSES.all())[purpose].utility_notices is not True:
            raise InvalidInput({"purpose": [gettext("Esta finalidade não permite avisos de utilidade.")]})
        if not contact.allowed:
            return NoticeResult(False, reason=contact.reason)
        sender = notice_sender(actor, contact.channel)
        if sender is None:
            return NoticeResult(False, reason="no_sender")

        # The key is opaque and independent of content: a changed message must conflict, not resend.
        scope = f"{current_context().organization_id}:{contact.patient_id}:{purpose}:{key}"
        notice_key = "notice:" + hashlib.sha256(scope.encode()).hexdigest()
        try:
            outcome = sender(
                actor=actor,
                patient_id=contact.patient_id,
                purpose=purpose,
                channel=contact.channel,
                destination=contact.email or contact.phone,
                text=text,
                idempotency_key=notice_key,
            )
        except Conflict as error:
            if error.code == "idempotency_mismatch":
                raise Conflict("idempotency_mismatch") from None
            raise Unavailable(code="notice_sender_failed") from None
        except Exception:  # noqa: BLE001 - provider errors may contain contact details or links
            raise Unavailable(code="notice_sender_failed") from None
        if type(outcome) is not str or outcome not in ("queued", "duplicate"):
            raise Unavailable(code="notice_sender_failed")
        return NoticeResult(True, duplicate=outcome == "duplicate")

    @service_method(read_only=True, since="0.10.0", allow_system=True)
    def notice_candidates(self, *, actor: Any, patient_ids: tuple[UUID, ...]) -> tuple[UUID, ...]:
        """Of ``patient_ids``, the patients a notice may consider (#301): alive, active, not restricted.

        Leaves out the patients deleted, anonymized, deceased, inactive or with processing
        restricted, in the order given. Says nothing of consent or contact: that is ``contact_for``,
        at the moment of each notice. For the lists of other apps (the inactive patients of the
        schedule, for example), which cannot read the registry.
        Autorização: leitura do cadastro; ``actor=None`` em ``system_context``.
        Erros: InvalidInput para identificador inválido ou mais de 200.
        Efeitos: nenhum.
        """
        if not isinstance(patient_ids, tuple) or len(patient_ids) > MAX_SUMMARIES:
            raise InvalidInput({"patient_ids": [gettext("Informe até 200 pacientes.")]})
        wanted = [as_uuid(item, field="patient_ids") for item in patient_ids]
        rows = Patient.objects.all() if actor is None else readable_patients(actor)
        found = set(_reachable(rows).filter(pk__in=wanted).values_list("pk", flat=True))
        return tuple(dict.fromkeys(pk for pk in wanted if pk in found))

    @service_method(read_only=True, since="0.24.0", allow_system=True)
    def recognize_portal_patient(self, *, actor: Any, email: str, birth_date: date) -> UUID | None:
        """The patient a self signup to the portal is (#429): the registry's email and birth date, or ``None``.

        For the recognizer of the portal app (the core's self signup), which proves the email and
        asks for the birth date. Only a single live, active patient of the context's organization,
        not anonymized nor restricted, whose email (case ignored) and birth date match; ``None`` for
        anything else, two patients with the email included, never saying why.
        Autorização: só em ``system_context`` (``actor=None``).
        Erros: Forbidden com um ator.
        Efeitos: nenhum.
        """
        _system_only(actor)
        if not isinstance(email, str) or not email.strip() or not isinstance(birth_date, date):
            return None
        if isinstance(birth_date, datetime):
            return None
        found = list(
            _reachable(Patient.objects.all())
            .filter(email__iexact=email.strip(), birth_date=birth_date)
            .values_list("pk", flat=True)[:2]
        )
        return found[0] if len(found) == 1 else None

    @service_method(read_only=True, since="0.26.0", allow_system=True)
    def recognize_patient(self, *, actor: Any, cpf: str, birth_date: date) -> UUID | None:
        """The patient who identified with the CPF and the birth date at a kiosk (#437), or ``None``.

        For the app that owns the kiosk or the link, which limits the attempts. Only a single live,
        active patient of the context's organization, not anonymized nor restricted, whose CPF (the
        11 digits; dots and dash ignored) and birth date match; ``None`` for anything else, never
        saying why.
        Autorização: só em ``system_context`` (``actor=None``).
        Erros: Forbidden com um ator.
        Efeitos: nenhum.
        """
        _system_only(actor)
        if not isinstance(cpf, str) or not isinstance(birth_date, date) or isinstance(birth_date, datetime):
            return None
        digits = "".join(character for character in cpf if character.isdigit())
        if len(digits) != 11 or len(cpf) > 14:
            return None
        found = list(
            _reachable(Patient.objects.all()).filter(cpf=digits, birth_date=birth_date).values_list("pk", flat=True)[:2]
        )
        return found[0] if len(found) == 1 else None

    @service_method(read_only=True, since="0.26.0", allow_system=True)
    def recognize_phone(self, *, actor: Any, phone: str) -> UUID | None:
        """The patient whose phone wrote to the clinic (#439), or ``None``.

        For the app that receives the patient's messages. The number is compared by its area code
        and its last 8 digits, without the country code (55), in the main phone or the other: it
        matches what WhatsApp sends with or without the ninth digit. Only a single live, active
        patient of the context's organization, not anonymized nor restricted; ``None`` for anything
        else, never saying why.
        Autorização: só em ``system_context`` (``actor=None``).
        Erros: Forbidden com um ator.
        Efeitos: nenhum.
        """
        from django.db.models import Q

        _system_only(actor)
        key = phone_key(phone)
        if not key:
            return None
        area, tail = key
        rows = _reachable(Patient.objects.all()).filter(Q(phone__endswith=tail) | Q(phone_secondary__endswith=tail))
        found = []
        for pk, main, other in rows.values_list("pk", "phone", "phone_secondary")[:20]:
            if key in (phone_key(main), phone_key(other)):
                found.append(pk)
            if len(found) > 1:
                return None
        return found[0] if found else None

    @service_method(read_only=True, since="0.10.0", allow_system=True)
    def birthday_patients(
        self,
        *,
        actor: Any,
        month: int,
        day: int | None = None,
        year: int | None = None,
        cursor: str | None = None,
        page_size: int = 100,
    ) -> Page[UUID]:
        """The ids of the patients born on ``day`` of ``month`` (the whole month without ``day``) (#301).

        Only ids: the contact of each comes by ``contact_for``. In a year that is not a leap year
        (``year``, by default the current one on the clinic's clock), the patients born on 29
        February come on the 28th. Leaves out the anonymized, deceased, inactive and restricted.
        Ordered by id, at most 100 a page.
        Autorização: só em ``system_context`` (``actor=None``): é uma lista para avisos, não uma busca.
        Erros: Forbidden com um ator; InvalidInput para mês, dia, ano, cursor ou página inválidos.
        Efeitos: nenhum.
        """
        import calendar

        from django.db.models import Q

        from .clock import clinic_today

        _system_only(actor)
        if type(month) is not int or not 1 <= month <= 12:
            raise InvalidInput({"month": [gettext("Use um mês de 1 a 12.")]})
        if year is None:
            year = clinic_today(actor=actor).year
        if type(year) is not int or not 1900 <= year <= 2200:
            raise InvalidInput({"year": [gettext("Ano inválido.")]})
        if type(page_size) is not int or not 1 <= page_size <= 100:
            raise InvalidInput({"page_size": [gettext("Use de 1 a 100 por página.")]})
        rows = _reachable(Patient.objects.all()).filter(birth_date__month=month)
        if day is not None:
            if type(day) is not int or not 1 <= day <= calendar.monthrange(2000, month)[1]:
                raise InvalidInput({"day": [gettext("Dia inválido para o mês.")]})
            born = Q(birth_date__day=day)
            if month == 2 and day == 28 and not calendar.isleap(year):
                born |= Q(birth_date__day=29)
            rows = rows.filter(born)
        return paginate(rows, convert=_pk, cursor=cursor, page_size=page_size, key=("sysid",))

    @service_method(read_only=False, since="0.10.0", allow_system=True)
    def grant_consent_by_patient(
        self, *, actor: Any, patient_id: UUID, purpose: str, term_version: str = ""
    ) -> ConsentInfo:
        """Record the consent the patient gave through a link (#300), ``collected_via="link"``.

        The app that sent the link checked it first (the core's public link). Accepting again a
        purpose already granted returns the live consent, unchanged: a link may be opened twice.
        Autorização: só em ``system_context`` (``actor=None``), com o paciente vivo na organização.
        Erros: Forbidden com um ator; NotFound para paciente inexistente ou de outra organização;
        InvalidInput para finalidade não registrada ou termo longo;
        Conflict("anonymized", "processing_restricted").
        Efeitos: grava o consentimento e publica ``med_patients.consent_changed``.
        """
        from django.utils import timezone

        from .extension import CONSENT_PURPOSES

        _system_only(actor)
        if not isinstance(purpose, str) or purpose not in dict(CONSENT_PURPOSES.active(actor)):
            raise InvalidInput({"purpose": [gettext("Finalidade não registrada.")]})
        if not isinstance(term_version, str) or len(term_version.strip()) > 40:
            raise InvalidInput({"term_version": [gettext("Texto longo demais.")]})
        patient = _patient_for_notice(actor, patient_id, lock=True)
        _require_changeable(patient)
        live = Consent.objects.filter(patient=patient, purpose=purpose, status=Consent.Status.GRANTED).first()
        if live is not None:
            return consent_info(live)
        row = Consent(
            organization_id=patient.organization_id,
            patient=patient,
            purpose=purpose,
            status=Consent.Status.GRANTED,
            granted_at=timezone.now(),
            collected_via=Consent.CollectedVia.LINK,
            term_version=term_version.strip(),
        )
        row.save()
        _publish_consent(actor, row)
        return consent_info(row)

    @service_method(read_only=True, since="0.23.0", allow_external=True)
    def consents_in_portal(self, *, actor: Any, patient_id: UUID) -> tuple[ConsentInfo, ...]:
        """The consents of a patient the person acts for, the most recent first (#419).

        Autorização: só no portal, pelo vínculo do paciente (``register_portal_patients``).
        Erros: Forbidden fora do portal; NotFound para paciente não ligado à pessoa.
        Efeitos: nenhum.
        """
        patient = _portal_linked(actor, patient_id)
        rows = Consent.objects.filter(patient=patient).order_by("-granted_at", "sysid")[:200]
        return tuple(consent_info(row) for row in rows)

    @service_method(read_only=False, since="0.23.0", allow_external=True)
    def grant_consent_in_portal(
        self, *, actor: Any, patient_id: UUID, purpose: str, term_version: str = "", evidence_note: str = ""
    ) -> ConsentInfo:
        """Record the consent the person accepted in the portal for a linked patient (#419), ``collected_via="portal"``.

        The portal app showed the term and keeps the evidence of the acceptance; ``evidence_note``
        says where (for example, the app's acceptance record). Accepting again the same
        ``term_version`` returns the live consent, unchanged; accepting another version (the term
        changed) revokes the live consent and records the new one, so the history keeps both.
        Autorização: só no portal, pelo vínculo do paciente.
        Erros: Forbidden fora do portal; NotFound para paciente não ligado à pessoa; InvalidInput para
        finalidade não registrada ou texto longo; Conflict("anonymized", "processing_restricted").
        Efeitos: grava o consentimento (e revoga o vivo de outra versão) e publica
        ``med_patients.consent_changed`` com a pessoa externa como ator.
        """
        from django.utils import timezone

        from .extension import CONSENT_PURPOSES

        if not isinstance(purpose, str) or purpose not in dict(CONSENT_PURPOSES.active(actor)):
            raise InvalidInput({"purpose": [gettext("Finalidade não registrada.")]})
        if not isinstance(term_version, str) or not isinstance(evidence_note, str):
            raise InvalidInput({"evidence_note": [gettext("Texto longo demais.")]})
        if len(term_version.strip()) > 40 or len(evidence_note.strip()) > 2000:
            raise InvalidInput({"evidence_note": [gettext("Texto longo demais.")]})
        patient = _portal_linked(actor, patient_id, lock=True)
        _require_changeable(patient)
        live = Consent.objects.filter(patient=patient, purpose=purpose, status=Consent.Status.GRANTED).first()
        now = timezone.now()
        if live is not None:
            if live.term_version == term_version.strip():
                return consent_info(live)
            live.status, live.revoked_at = Consent.Status.REVOKED, now
            live.save()
            _publish_consent(actor, live)
        row = Consent(
            organization_id=patient.organization_id,
            patient=patient,
            purpose=purpose,
            status=Consent.Status.GRANTED,
            granted_at=now,
            collected_via=Consent.CollectedVia.PORTAL,
            term_version=term_version.strip(),
            evidence_note=evidence_note.strip(),
        )
        row.save()
        _publish_consent(actor, row)
        return consent_info(row)

    @service_method(read_only=False, since="0.10.0", allow_system=True)
    def revoke_consent_by_patient(self, *, actor: Any, patient_id: UUID, purpose: str) -> ConsentInfo:
        """Revoke, through a link the patient opened (#300), the live consent of a purpose.

        The unsubscribe in one tap: the row stays with the revocation time, and the next
        ``contact_for`` of the purpose answers ``no_consent``. A patient with processing
        restricted may still revoke.
        Autorização: só em ``system_context`` (``actor=None``), com o paciente vivo na organização.
        Erros: Forbidden com um ator; NotFound para paciente inexistente ou de outra organização;
        InvalidInput para finalidade não registrada; Conflict("anonymized");
        Conflict("not_granted") sem consentimento vivo para a finalidade.
        Efeitos: grava a revogação e publica ``med_patients.consent_changed``.
        """
        from django.utils import timezone

        from .extension import CONSENT_PURPOSES

        _system_only(actor)
        if not isinstance(purpose, str) or purpose not in dict(CONSENT_PURPOSES.all()):
            raise InvalidInput({"purpose": [gettext("Finalidade não registrada.")]})
        patient = _patient_for_notice(actor, patient_id, lock=True)
        if patient.anonymized_at is not None:
            raise Conflict("anonymized", gettext("Paciente anonimizado: o cadastro é somente leitura."))
        row = (
            Consent.objects.select_for_update()
            .filter(patient=patient, purpose=purpose, status=Consent.Status.GRANTED)
            .first()
        )
        if row is None:
            raise Conflict("not_granted", gettext("Não há consentimento vivo para esta finalidade."))
        row.status = Consent.Status.REVOKED
        row.revoked_at = timezone.now()
        row.save(update_fields={"status", "revoked_at"})
        _publish_consent(actor, row)
        return consent_info(row)

    # ------------------------------------------------------------------ extension points

    @service_method(read_only=True, since="0.1.0")
    def patient_sections(self, *, actor: Any) -> tuple[PatientSectionInfo, ...]:
        """Tabs and shortcuts other apps add to the patient page, in order; only active apps.

        The tabs contributed to the slot ``med_patients.tabs`` (#175; the deprecated
        ``register_patient_section`` contributes there too, #178); without a patient, no ``visible`` is asked.
        Autorização: vínculo ativo do ator; cada aba autoriza a própria página.
        Erros: nenhum além do contrato.
        Efeitos: nenhum.
        """
        return tuple(_sections(actor, None))

    @service_method(read_only=True, since="0.1.0")
    def page_tabs(self, *, actor: Any, patient_id: UUID) -> tuple[PatientSectionInfo, ...]:
        """Every tab of the patient page, by use (#136): Resumo first (``order`` 0), the sections of
        active apps by their ``order`` (the suite's Consultas 20, Prontuário 30, Financeiro 40), then
        the app's own Cadastro (50); a section of a higher ``order`` comes after it. The other pages of
        the registration are views inside a tab, never tabs of the row (#149, #461): Linha do tempo in
        Resumo; Responsáveis, Convênios, Consentimentos and Privacidade in Cadastro. A page of another
        app renders the same navigation from it (the route of each tab receives ``org`` and
        ``patient_id``). A section with ``visible`` shows only when it answers ``True`` for the actor
        and the patient.

        Autorização: leitura do cadastro do paciente.
        Erros: NotFound para paciente inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        patient = _readable_ref(actor, patient_id)
        own = [
            PatientSectionInfo("summary", gettext("Resumo"), "med_patients:detail", 0, "overview"),
            PatientSectionInfo(
                "registration", gettext("Cadastro"), "med_patients:registration", 50, "patient_registration"
            ),
        ]
        sections = _sections(actor, patient.sysid)
        # Own tabs win a tie: a section of order 50 comes after Cadastro.
        rows = [(row.order, 0, index, row) for index, row in enumerate(own)]
        rows += [(row.order, 1, index, row) for index, row in enumerate(sections)]
        return tuple(row for *_key, row in sorted(rows, key=lambda item: item[:3]))

    @service_method(read_only=True, since="0.32.0")
    def page_actions(self, *, actor: Any, patient_id: UUID) -> tuple[PatientActionInfo, ...]:
        """What the apps offer to do next with the patient, in order (#461); the first is the main action.

        The contributions to the slot ``med_patients.actions`` of the active apps, whose ``visible``
        answers ``True`` for the actor and the patient ("Marcar consulta" for who books, "Abrir o
        prontuário" for who reads a clinical archive). Each is a link: its route receives ``org`` and
        ``patient_id`` and authorizes again. The "Resumo" and "Linha do tempo" pages show them.
        Autorização: leitura do cadastro do paciente; cada ação autoriza o que faz.
        Erros: NotFound para paciente inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        patient = _readable_ref(actor, patient_id)
        return tuple(
            PatientActionInfo(
                slots.page_code(contribution),
                str(contribution.label),
                contribution.url_name,
                contribution.order,
                slots.icon_of(contribution),
            )
            for contribution in slots.listed(slots.ACTIONS, actor=actor, patient_id=patient.sysid)
        )

    @service_method(read_only=True, since="0.32.0")
    def manages_privacy(self, *, actor: Any, patient_id: UUID) -> bool:
        """Whether the actor opens the privacy page of the patient: who manages the access to the registry (#461).

        The page is a view of Cadastro only for them; the methods of the page ask the same again.
        Autorização: leitura do cadastro do paciente.
        Erros: NotFound para paciente inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        from skeleton.service_api.access import AccessService

        patient = _readable_ref(actor, patient_id)
        return AccessService().can(
            actor=actor, action="manage_access", table_key=REGISTRY_TABLE, record_id=patient.registry_id
        )

    @service_method(read_only=True, since="0.2.0")
    def summary_panels(self, *, actor: Any, patient_id: UUID) -> tuple[SummaryPanelInfo, ...]:
        """The panels of the "Resumo" tab the actor sees, in order; only active apps.

        A panel with ``visible`` shows only when it answers ``True`` for the actor and the patient;
        one whose ``visible`` fails is left out (logged by code and error type). The panels are the
        contributions to the slot ``med_patients.summary`` (#175; the deprecated
        ``register_summary_panel`` contributes there too, #178). What each panel shows comes from its
        ``context`` (the page runs it through the core; ``summary_panel_context`` without a request),
        read by the service of the panel's app with the actor's access: this method passes only the ``sysid``.
        Autorização: leitura do cadastro do paciente; cada painel autoriza o que mostra.
        Erros: NotFound para paciente inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        patient = _readable_ref(actor, patient_id)
        shown = []
        for contribution in slots.listed(slots.SUMMARY, actor=actor, patient_id=patient.sysid):
            shown.append(
                SummaryPanelInfo(
                    slots.page_code(contribution),
                    str(contribution.label),
                    contribution.template,
                    contribution.order,
                    slots.icon_of(contribution),
                )
            )
        return tuple(sorted(shown, key=lambda row: (row.order, row.code)))

    @service_method(read_only=True, since="0.1.0")
    def timeline(self, *, actor: Any, patient_id: UUID, cursor: str | None = None, page_size: int = 20) -> TimelinePage:
        """The patient timeline: items of the providers of active apps, newest first.

        Each provider authorizes what it returns. The cursor is the time and source of the last
        item seen. A provider that fails is listed in ``unavailable`` and logged without data.
        Autorização: leitura do cadastro do paciente (e a de cada provedor).
        Erros: NotFound para paciente inexistente, de outra organização ou ilegível; InvalidInput
        para cursor ou tamanho de página inválidos.
        Efeitos: nenhum.
        """
        from .extension import TIMELINE_PROVIDERS, call_safely

        if type(page_size) is not int or not 1 <= page_size <= 100:
            raise InvalidInput({"page_size": [gettext("Use de 1 a 100 itens por página.")]})
        before, after_source = _timeline_cursor(cursor)
        patient = _readable_ref(actor, patient_id)
        entries: list[TimelineEntry] = []
        unavailable = []
        for code, provider in TIMELINE_PROVIDERS.active(actor):
            ok, found = call_safely(
                code, provider, actor=actor, patient_id=patient.sysid, before=before, limit=page_size + 1
            )
            if not ok or not isinstance(found, tuple):
                unavailable.append(code)
                continue
            for entry in found:
                if not isinstance(entry, TimelineEntry):
                    continue
                if before is not None and (entry.at > before or (entry.at == before and entry.source >= after_source)):
                    continue
                entries.append(entry)
        entries.sort(key=lambda entry: (entry.at, entry.source), reverse=True)
        page = tuple(entries[:page_size])
        following = None
        if len(entries) > page_size:
            last = page[-1]
            following = f"{last.at.isoformat()}|{last.source}"
        return TimelinePage(page, following, tuple(unavailable))

    @service_method(read_only=True, since="0.1.0")
    def setup_steps(self, *, actor: Any) -> tuple[SetupStepInfo, ...]:
        """The steps of the clinic setup list contributed by the active apps, in order, with their state.

        Autorização: a capacidade ``access.manage`` (administrador da organização).
        Erros: Forbidden sem a capacidade.
        Efeitos: nenhum.
        """
        from .extension import SETUP_STEPS, call_safely

        _require_access_manager(actor)

        def load() -> tuple[SetupStepInfo, ...]:
            steps = sorted(
                (step for _code, step in SETUP_STEPS.active(actor)), key=lambda step: (step.order, step.code)
            )
            result = []
            for step in steps:
                ok, done = call_safely(step.code, step.is_done, actor=actor)
                result.append(
                    SetupStepInfo(
                        step.code,
                        str(step.label),
                        step.url_name,
                        step.order,
                        bool(ok and done),
                        step.optional,
                        str(step.description),
                    )
                )
            return tuple(result)

        # Each setup page asks it for its gate and again for its list: computed once per request (#283).
        return request_memo("med_patients.setup_steps", actor.pk, load)

    @service_method(read_only=True, since="0.5.0")
    def setup_progress(self, *, actor: Any) -> SetupProgress:
        """How many steps of the clinic setup list are done, and the first pending one, in order (#219).

        The steps of the add-ons are optional (#463): they are neither counted nor pending.
        For the card on the organization's home and the message after each step ("Próximo passo").
        Autorização: a capacidade ``access.manage`` (administrador da organização).
        Erros: Forbidden sem a capacidade.
        Efeitos: nenhum.
        """
        steps = [step for step in self.setup_steps(actor=actor) if not step.optional]
        following = next((step for step in steps if not step.done), None)
        if following is None:
            return SetupProgress(len(steps), len(steps))
        done = sum(1 for step in steps if step.done)
        return SetupProgress(done, len(steps), following.code, following.label, following.url_name)

    @service_method(read_only=True, since="0.6.0")
    def setup_flow(self, *, actor: Any, current: str = "") -> SetupFlow:
        """The clinic setup assistant: its steps in order, which one is ``current`` and the first pending (#242).

        A step is unlocked once every step before it is done; the page of a step that is not
        unlocked sends the person to ``pending``, so the assistant is followed in order. The steps of
        the add-ons come apart, in ``optional`` (#463): not numbered, open once the others are done.
        Autorização: a capacidade ``access.manage`` (administrador da organização).
        Erros: Forbidden sem a capacidade.
        Efeitos: nenhum.
        """
        steps = self.setup_steps(actor=actor)

        def flow_step(number: int, step: SetupStepInfo, unlocked: bool) -> SetupFlowStep:
            return SetupFlowStep(
                number,
                step.code,
                step.label,
                step.url_name,
                step.done,
                step.code == current,
                unlocked,
                step.optional,
                step.description,
            )

        flow = []
        unlocked = True
        for number, step in enumerate((step for step in steps if not step.optional), start=1):
            flow.append(flow_step(number, step, unlocked))
            unlocked = unlocked and step.done
        optional = tuple(flow_step(0, step, unlocked) for step in steps if step.optional)
        return SetupFlow(
            tuple(flow),
            next((step for step in (*flow, *optional) if step.current), None),
            next((step for step in flow if not step.done), None),
            optional,
        )

    # ------------------------------------------------------------------ CSV import

    @service_method(read_only=False, since="0.1.0")
    def start_import(
        self, *, actor: Any, stream: BinaryIO, registry_id: UUID | None = None, idempotency_key: str
    ) -> ImportStatus:
        """Upload a patient CSV into a registry; nothing is created until the batch is mapped and applied.

        Autorização: alteração no cadastro (o padrão quando não informado).
        Erros: NotFound para cadastro ilegível; Forbidden se só lê; InvalidInput("file") para arquivo
        acima de 10 MB, com mais de 20.000 linhas, vazio, sem cabeçalho ou que não é CSV (antes de
        gravar qualquer coisa).
        Efeitos: grava o lote (com o texto do arquivo, apagado quando o lote termina) e anexa o
        arquivo original; a mesma chave do mesmo ator devolve o lote já criado.
        """
        import io

        from skeleton.service_api.files import FileService

        from .importer import MAX_BYTES, ImportFileError, parse
        from .services import deterministic_id

        key = _key(idempotency_key)
        registry = _default_writable_registry(actor, registry_id)
        sysid = deterministic_id("import", actor, key)
        existing = ImportBatch.objects.filter(pk=sysid).first()
        if existing is not None:
            return import_status(existing)
        raw = stream.read(MAX_BYTES + 1) if hasattr(stream, "read") else b""
        if not isinstance(raw, bytes):
            raise InvalidInput({"file": [gettext("Envie o arquivo em bytes.")]})
        try:
            parsed = parse(raw)
        except ImportFileError as error:
            messages = {
                "too_large": gettext("O arquivo passa de 10 MB."),
                "too_many_rows": gettext("O arquivo passa de 20.000 linhas."),
                "empty": gettext("O arquivo não tem linhas de dados."),
                "bad_header": gettext("A primeira linha precisa ter os nomes das colunas, sem repetição."),
            }
            raise InvalidInput(
                {"file": [messages.get(error.code, gettext("O arquivo não é um CSV válido."))]}
            ) from None
        batch = ImportBatch(
            sysid=sysid,
            organization_id=registry.organization_id,
            registry=registry,
            filename="pacientes.csv",
            encoding=parsed.encoding,
            delimiter=parsed.delimiter,
            columns=list(parsed.columns),
            content=parsed.text,
            total_rows=parsed.total_rows,
        )
        batch.save()
        FileService().attach(
            actor=actor,
            table_key="med_patients.importbatch",
            record_id=batch.pk,
            filename="pacientes.csv",
            stream=io.BytesIO(raw),
            content_type="text/csv",
        )
        return import_status(batch)

    @service_method(read_only=False, since="0.1.0")
    def map_import(
        self, *, actor: Any, batch_id: UUID, mapping: tuple[tuple[str, str], ...], expected_revision: int
    ) -> ImportStatus:
        """Say which column feeds which patient field, with CAS, and queue the validation of every row.

        Autorização: alteração no cadastro do lote.
        Erros: NotFound; Forbidden; InvalidInput para coluna inexistente, campo que não é de
        ``PatientInput``, campo repetido ou ``full_name`` sem coluna; Conflict("stale_revision");
        Conflict("import_state") fora de "enviado" ou "validado".
        Efeitos: grava o mapeamento e enfileira o job de validação (situação "validando").
        """
        from . import jobs

        batch = _row(actor, ImportBatch, batch_id, field="batch_id", write=True)
        _check_revision(batch, expected_revision)
        if batch.status not in (ImportBatch.Status.UPLOADED, ImportBatch.Status.VALIDATED):
            raise Conflict("import_state")
        if not isinstance(mapping, tuple) or not all(isinstance(item, tuple) and len(item) == 2 for item in mapping):
            raise InvalidInput({"mapping": [gettext("Use pares (coluna, campo).")]})
        chosen = {str(column): str(field) for column, field in mapping if str(field)}
        errors: dict[str, list[str]] = {}
        allowed = set(PatientInput.__dataclass_fields__)
        for column, field in chosen.items():
            if column not in batch.columns:
                errors.setdefault("mapping", []).append(gettext("Coluna inexistente no arquivo."))
            if field not in allowed:
                errors.setdefault("mapping", []).append(gettext("Campo que o cadastro não aceita."))
        if len(set(chosen.values())) != len(chosen):
            errors.setdefault("mapping", []).append(gettext("Cada campo recebe uma coluna só."))
        if "full_name" not in chosen.values():
            errors["full_name"] = [gettext("Escolha a coluna do nome completo.")]
        if errors:
            raise InvalidInput(errors)
        batch.mapping = chosen
        batch.status = ImportBatch.Status.VALIDATING
        batch.report = []
        batch.save(update_fields={"mapping", "status", "report"})
        jobs.enqueue(actor, jobs.VALIDATE_JOB, batch, step=batch.revision)
        return import_status(batch)

    @service_method(read_only=False, since="0.1.0")
    def apply_import(self, *, actor: Any, batch_id: UUID, expected_revision: int) -> ImportStatus:
        """Create the patients of a validated batch, by jobs of 200 rows, with CAS.

        Rows with a CPF already in a live patient are skipped (never overwritten); invalid rows
        are counted as errors.
        Autorização: alteração no cadastro do lote (conferida de novo por cada job).
        Erros: NotFound; Forbidden; Conflict("stale_revision"); Conflict("import_state") fora de
        "validado".
        Efeitos: muda a situação para "importando" e enfileira o primeiro job.
        """
        from . import jobs

        batch = _row(actor, ImportBatch, batch_id, field="batch_id", write=True)
        _check_revision(batch, expected_revision)
        if batch.status != ImportBatch.Status.VALIDATED:
            raise Conflict("import_state")
        batch.status = ImportBatch.Status.IMPORTING
        batch.applied_rows = batch.created_rows = batch.skipped_rows = batch.error_rows = 0
        batch.save(update_fields={"status", "applied_rows", "created_rows", "skipped_rows", "error_rows"})
        jobs.enqueue(actor, jobs.APPLY_JOB, batch, step=0)
        return import_status(batch)

    @service_method(read_only=True, since="0.1.0")
    def import_status(self, *, actor: Any, batch_id: UUID) -> ImportStatus:
        """The state, counts and report of one import.

        Autorização: leitura do cadastro do lote.
        Erros: NotFound para lote inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        return import_status(_row(actor, ImportBatch, batch_id, field="batch_id", write=False))

    @service_method(read_only=True, since="0.1.0")
    def imports(self, *, actor: Any) -> tuple[ImportStatus, ...]:
        """The 50 most recent imports the actor reads.

        Autorização: leitura do cadastro de cada lote.
        Erros: nenhum além do contrato.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        rows = authorized_queryset(ImportBatch, user=actor, action="read").order_by("-created_at", "sysid")[:50]
        return tuple(import_status(row) for row in rows)

    # ------------------------------------------------------------------ data subject rights

    @service_method(read_only=True, since="0.1.0")
    def data_report(self, *, actor: Any, patient_id: UUID) -> PatientDataReport:
        """Everything the suite keeps about a patient, for the data subject (LGPD art. 18).

        The core sections (registry, guardians, coverages, consents) come with the sections of
        the active apps (``register_patient_data_provider``); a provider that fails is marked
        unavailable. The report is logged with the patient and actor identifiers only.
        Autorização: ``manage_access`` no cadastro (permissão de tabela mais dono ou administrador).
        Erros: NotFound para paciente ilegível; Forbidden para quem lê sem gerir o acesso.
        Efeitos: registra no log estruturado que o relatório foi gerado (sem nome nem dados).
        """
        import logging

        from django.utils import timezone

        from .extension import DATA_PROVIDERS, call_safely

        patient = _readable(actor, patient_id)
        _require_privacy_manager(actor, patient)
        sections = []
        for code, provider in DATA_PROVIDERS.active(actor):
            ok, lines = call_safely(code, provider, actor=actor, patient_id=patient.pk)
            valid = ok and isinstance(lines, tuple)
            sections.append(
                ReportSection(
                    code=code,
                    title=code.split(".", 1)[0],
                    lines=tuple((str(label), str(value)) for label, value in lines) if valid else (),
                    available=valid,
                )
            )
        logging.getLogger("med_patients.privacy").info(
            "med_patients.data_report_generated", extra={"patient": str(patient.pk), "actor": str(actor.pk)}
        )
        return PatientDataReport(
            patient=patient_info(patient, writable=False),
            guardians=self.guardians(actor=actor, patient_id=patient.pk),
            coverages=self.coverages(actor=actor, patient_id=patient.pk),
            consents=self.consents(actor=actor, patient_id=patient.pk),
            sections=tuple(sections),
            generated_at=timezone.now(),
        )

    @service_method(read_only=False, since="0.1.0")
    def restrict_processing(
        self, *, actor: Any, patient_id: UUID, restricted: bool, expected_revision: int
    ) -> PatientInfo:
        """Restrict (or lift the restriction on) the processing of a patient's data, with CAS.

        While restricted, the record keeps being read and found, but nothing about the patient
        changes (``Conflict("processing_restricted")``) until the restriction is lifted.
        Autorização: ``manage_access`` no cadastro.
        Erros: NotFound; Forbidden; InvalidInput; Conflict("stale_revision", "anonymized").
        Efeitos: grava a marcação (auditada pelo núcleo).
        """
        if type(restricted) is not bool:
            raise InvalidInput({"restricted": [gettext("Informe verdadeiro ou falso.")]})
        patient = _readable(actor, patient_id)
        _require_privacy_manager(actor, patient)
        patient = _writable(actor, patient_id, lock=True)
        _check_revision(patient, expected_revision)
        if patient.anonymized_at is not None:
            raise Conflict("anonymized")
        if patient.processing_restricted != restricted:
            patient.processing_restricted = restricted
            patient.save(update_fields={"processing_restricted"})
        return patient_info(patient, writable=True)

    @service_method(read_only=True, since="0.2.0")
    def anonymization_vetoes(self, *, actor: Any, patient_id: UUID) -> tuple[str, ...]:
        """The reasons the retention guards give today to refuse anonymizing a patient (empty: none vetoes).

        The same guards ``anonymize`` consults, asked before the attempt, so the page explains
        the refusal instead of offering the form; ``anonymize`` asks them again when it runs.
        Autorização: ``manage_access`` no cadastro.
        Erros: NotFound para paciente ilegível; Forbidden para quem lê sem gerir o acesso.
        Efeitos: nenhum.
        """
        return tuple(hold.reason for hold in self.anonymization_holds(actor=actor, patient_id=patient_id))

    @service_method(read_only=True, since="0.32.0")
    def anonymization_holds(self, *, actor: Any, patient_id: UUID) -> tuple[RetentionHold, ...]:
        """``anonymization_vetoes`` with the day each guard stops vetoing (#461), the longest one first.

        ``until`` is counted from the last record known today, so a new record moves it; a guard that
        only gives its reason, or that failed, has none and comes first, because nobody knows when it ends.
        Autorização: ``manage_access`` no cadastro.
        Erros: NotFound para paciente ilegível; Forbidden para quem lê sem gerir o acesso.
        Efeitos: nenhum.
        """
        from .extension import retention_holds

        patient = _readable(actor, patient_id)
        _require_privacy_manager(actor, patient)
        holds = retention_holds(actor=actor, patient=patient)
        return tuple(sorted(holds, key=lambda hold: hold.until or date.max, reverse=True))

    @service_method(read_only=False, since="0.1.0")
    def anonymize(self, *, actor: Any, patient_id: UUID, expected_revision: int) -> PatientInfo:
        """Erase the identification of a patient for good, when no retention guard vetoes, with CAS.

        Name becomes "Paciente anonimizado <código>", every personal field is emptied, guardians and
        coverages get a tombstone, consents lose their evidence note and the patient becomes
        inactive and read-only. The audit history was already redacted. Irreversible.
        Autorização: ``manage_access`` no cadastro.
        Erros: NotFound; Forbidden; Conflict("stale_revision", "anonymized"); Conflict("retention",
        motivo) quando uma guarda veta.
        Efeitos: grava o cadastro anonimizado e as exclusões lógicas; nenhum evento de domínio.
        """
        from django.utils import timezone

        from skeleton.access.policies import authorized_queryset

        from .extension import retention_vetoes
        from .registration import PATIENT_PERSONAL_FIELDS

        patient = _readable(actor, patient_id)
        _require_privacy_manager(actor, patient)
        patient = _writable(actor, patient_id, lock=True)
        _check_revision(patient, expected_revision)
        if patient.anonymized_at is not None:
            raise Conflict("anonymized")
        reasons = retention_vetoes(actor=actor, patient=patient)
        if reasons:
            raise Conflict("retention", "; ".join(reasons))
        for model in (PatientGuardian, PatientCoverage):
            for row in authorized_queryset(model, user=actor, action="delete").filter(patient=patient):
                row.delete()
        for consent in (
            authorized_queryset(Consent, user=actor, action="update").filter(patient=patient).exclude(evidence_note="")
        ):
            consent.evidence_note = ""
            consent.save(update_fields={"evidence_note"})
        # An import that left this person out keeps the name in its report (#463).
        for batch in authorized_queryset(ImportBatch, user=actor, action="update").filter(
            report__contains=[[patient.full_name]]
        ):
            batch.report = [[*row[:2], ""] if row[2:] == [patient.full_name] else row for row in batch.report]
            batch.save(update_fields={"report"})
        cleared = set()
        for name in PATIENT_PERSONAL_FIELDS:
            field = Patient._meta.get_field(name)
            empty = None if field.null else ("unknown" if name == "sex" else "")
            setattr(patient, name, empty)
            cleared.add(name)
        patient.full_name = gettext("Paciente anonimizado %(code)s") % {"code": patient.code}
        patient.search_name = patient.full_name.lower()
        patient.status = Patient.Status.INACTIVE
        patient.processing_restricted = False
        patient.anonymized_at = timezone.now()
        patient.save(
            update_fields=cleared | {"full_name", "search_name", "status", "processing_restricted", "anonymized_at"}
        )
        return patient_info(patient, writable=False)


def _sections(actor: Any, patient_id: UUID | None) -> list[PatientSectionInfo]:
    """The tabs other apps add to the slot ``med_patients.tabs``, by ``order`` then code.

    With a patient, a tab whose ``visible`` is false or fails is left out (logged by code and error type).
    """
    rows = []
    for contribution in slots.listed(slots.TABS, actor=actor, patient_id=patient_id):
        rows.append(
            PatientSectionInfo(
                slots.page_code(contribution),
                str(contribution.label),
                contribution.url_name,
                contribution.order,
                slots.icon_of(contribution),
            )
        )
    return sorted(rows, key=lambda row: (row.order, row.code))
