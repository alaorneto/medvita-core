"""Service API of the scheduling app: the only module other apps may import (docs/service-api.md).

The pages and the REST API of this app call it too. Besides ``SchedulingService`` it keeps the
deprecated ``register_appointment_action``, which contributes to the slot of the appointment
actions (#178).
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

from django.utils.translation import gettext, ngettext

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
from skeleton.tenancy.context import current_context

from . import common
from .extension import (
    AppointmentAction,
    BookingPortal,
    BookingPortalStatus,
    CompletionWarning,
    RowMark,
    TypePrice,
    TypePrices,
    TypePricing,
    _caller_label,
)
from .interface_slots import APPOINTMENT_PANELS
from .models import (
    Appointment,
    AppointmentMove,
    AppointmentType,
    AvailabilityRule,
    AvailabilityRuleType,
    Modality,
    Mode,
    PaymentKind,
    Practice,
    Professional,
    ReturnRequest,
    Room,
    RoomBlock,
    Schedule,
    ScheduleAppointmentType,
    ScheduleBlock,
    WaitlistEntry,
)

APP_LABEL = common.APP_LABEL
APP_ID = "io.medvita.scheduling"
PRACTICE_TABLE = "med_scheduling.practice"
SCHEDULE_TABLE = "med_scheduling.schedule"
# Container tables the built-in member role gets read and update on (the records decide the rest).
MEMBER_TABLES = (PRACTICE_TABLE, SCHEDULE_TABLE, "skeleton_calendar.calendar")
QUOTA_ACTIVE_PROFESSIONALS = "med_scheduling.active_professionals"
Scalar = str | int | bool | date | None
BOOKED = Mode.BOOKED.value
WALK_IN = Mode.WALK_IN.value

__all__ = [
    "PortalAppointment",
    "PublicSchedule",
    "PublicType",
    "APP_ID",
    "AgendaUse",
    "ARRIVED_ELSEWHERE",
    "CHECK_IN_UNDO_MINUTES",
    "AppointmentAction",
    "AppointmentActionInfo",
    "AppointmentActions",
    "AppointmentDetail",
    "AppointmentInfo",
    "AppointmentTypeInfo",
    "AvailabilityRuleInfo",
    "AvailabilityRuleInput",
    "BlockInfo",
    "BlockedAppointment",
    "BlockedPeriod",
    "CalendarEntry",
    "CalendarFeedLink",
    "CalendarPages",
    "ClinicContact",
    "CoverageChoice",
    "DayAgenda",
    "DayException",
    "DayWindowInput",
    "MoveInfo",
    "OpenSlot",
    "PatientAppointmentsInfo",
    "PatientDayInfo",
    "PeriodBookings",
    "PeriodCounts",
    "PeriodPlan",
    "PlanConflict",
    "PracticeInfo",
    "ProfessionalInfo",
    "QueueEntry",
    "QueueSession",
    "RescheduleEntry",
    "RoomBlockInfo",
    "RoomInfo",
    "RowMark",
    "RowMarkInfo",
    "ScheduleAccess",
    "ScheduleAvailabilityInfo",
    "ScheduleDayInfo",
    "ScheduleInfo",
    "ScheduleTypeInfo",
    "ScheduleTypeInput",
    "SchedulingService",
    "Slot",
    "WARNINGS",
    "WaitlistInfo",
    "register_appointment_action",
    "CompletionWarning",
    "CompletionWarningInfo",
    "register_completion_warning",
    "register_row_marks",
    "BookingPortal",
    "BookingPortalStatus",
    "OnlineKind",
    "OnlineReadiness",
    "ProfessionalPending",
    "TypePrice",
    "TypePrices",
    "TypePricing",
    "register_booking_portal",
    "register_type_pricing",
    "ReturnRequestInfo",
    "APPOINTMENT_PANELS",
    "AppointmentNotice",
    "ReturnNotice",
    "WaitlistOffer",
]


# --------------------------------------------------------------------------------------- DTOs


@dataclass(frozen=True, slots=True)
class AgendaUse:
    """What the agenda is to the actor (#460): who attends, who is at the front desk, who manages.

    Only presentation: the menu and the home choose what to show by it; every page and method keeps
    authorizing on its own. It comes from the access of the person, never from the name of a role.
    ``professional_id`` and ``display_name`` are of the active professional linked to the person;
    ``own_schedule_ids`` are its active schedules and ``desk_schedule_ids`` those of others (or of a
    room) the person changes. ``front_desk``: books for others, being in the group of the profile
    Recepção or, out of it, neither a professional nor who manages the access, who writes every
    schedule by the role. ``manages`` is the capability ``access.manage``.
    """

    professional_id: UUID | None
    display_name: str
    own_schedule_ids: tuple[UUID, ...]
    desk_schedule_ids: tuple[UUID, ...]
    front_desk: bool
    manages: bool

    @property
    def attends(self) -> bool:
        return bool(self.own_schedule_ids)


@dataclass(frozen=True, slots=True)
class BlockedAppointment:
    """An appointment still to happen inside a block of its schedule (#460): the patient needs another time."""

    appointment: AppointmentInfo
    block_id: UUID
    block_starts_at: datetime
    block_ends_at: datetime


@dataclass(frozen=True, slots=True)
class RescheduleEntry:
    """An appointment still to happen whose patient needs another time (#462), and whether they were told.

    ``reason`` is ``"block"`` (``block`` covers its time) or ``"professional"`` (the professional of its
    schedule left the clinic). ``contact`` is ``"told"``, ``"no_answer"`` or empty; a mark from before
    the block does not count.
    """

    appointment: AppointmentInfo
    reason: str
    block: BlockInfo | None = None
    professional_id: UUID | None = None
    contact: str = ""
    contacted_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class PeriodBookings:
    """Who is booked in a period somebody is about to block (#462), nearest first.

    ``appointments`` has the first 200 of ``total``. ``token`` stands for exactly this set: given back to
    ``block_schedules``, it proves that who blocks saw it.
    """

    appointments: tuple[AppointmentInfo, ...]
    total: int
    token: str


@dataclass(frozen=True, slots=True)
class BlockedPeriod:
    """What ``block_schedules`` did (#462): a block per schedule, how many patients need another time, who was asked.

    ``asked`` says whether the people who book in those schedules were told to reschedule.
    """

    blocks: tuple[BlockInfo, ...]
    to_reschedule: int
    asked: bool = False


@dataclass(frozen=True, slots=True)
class RowMarkInfo:
    """What another app says of one row of the desk (#462): see ``RowMark``; ``code`` is the provider's."""

    row_id: UUID
    code: str
    kind: str
    text: str
    tone: str = "neutral"
    detail: str = ""


@dataclass(frozen=True, slots=True)
class OpenSlot:
    """The first free time of a day somebody on the waitlist wants (#460): how many fit it, never who."""

    schedule_id: UUID
    starts_at: datetime
    ends_at: datetime
    waiting: int


@dataclass(frozen=True, slots=True)
class PeriodCounts:
    """The appointments of a period of local days by what became of them (#460); ``booked`` leaves out the cancelled."""

    booked: int
    completed: int
    no_show: int
    cancelled: int


RECEPTION_PROFILE = "med_patients.reception"


def _agenda_use(actor: Any) -> AgendaUse:
    from django.core.exceptions import PermissionDenied

    from skeleton.service_api.access import AccessService

    access, service = AccessService(), SchedulingService()
    manages = "access.manage" in access.capabilities(actor=actor)
    try:
        schedules = service.schedules(actor=actor)
    except (Forbidden, PermissionDenied):
        schedules = ()
    professional = service.my_professional(actor=actor)
    mine = professional.sysid if professional is not None else None
    own = tuple(item.sysid for item in schedules if mine is not None and item.professional_id == mine)
    desk = tuple(item.sysid for item in schedules if item.writable and item.sysid not in own)
    front_desk = bool(desk) and professional is None and not manages
    if desk and not front_desk:
        group = access.profile_group(actor=actor, profile_id=RECEPTION_PROFILE)
        front_desk = group is not None and group.sysid in {item.sysid for item in access.my_groups(actor=actor)}
    return AgendaUse(
        mine, professional.display_name if professional is not None else "", own, desk, front_desk, manages
    )


@dataclass(frozen=True, slots=True)
class PatientDayInfo:
    """Most relevant scheduling situation for one patient on a clinic day (#393).

    Never carries appointment type, clinical reason, professional or room; ``at`` is in UTC.
    """

    patient_id: UUID
    situation: str
    at: datetime | None
    own_schedule: bool = False


@dataclass(frozen=True, slots=True)
class ScheduleDayInfo:
    """Day summary of one schedule (#393): whether the actor is its professional and how many patients arrived."""

    schedule_id: UUID
    waiting_count: int
    own_schedule: bool = False


@dataclass(frozen=True, slots=True)
class PracticeInfo:
    sysid: UUID
    name: str
    legal_name: str
    tax_id: str
    phone: str
    email: str
    address: str
    city: str
    state: str
    timezone: str
    revision: int
    writable: bool = False


def practice_info(practice: Practice, *, writable: bool = False) -> PracticeInfo:
    return PracticeInfo(
        practice.pk,
        practice.name,
        practice.legal_name,
        practice.tax_id,
        practice.phone,
        practice.email,
        practice.address,
        practice.city,
        practice.state,
        practice.timezone,
        practice.revision,
        writable,
    )


# "Como chegar": a search of the clinic's own name and address, opened only when the patient follows it.
MAPS_URL = "https://www.google.com/maps/search/?"
# The practices the foot of a patient's page lists, at most.
CLINIC_CONTACTS = 20


@dataclass(frozen=True, slots=True)
class ClinicContact:
    """How a patient reaches the clinic (#462): what the practice already prints for them, and nothing else.

    Never a professional, a member, the e-mail, the tax id nor anything of the settings. A text is
    empty when the practice did not fill it: ``phone`` is as stored, ``phone_url`` is ``tel:`` and what
    to dial, ``place`` is the address with the city in one line, and ``map_url`` ("Como chegar") an
    ``https://`` search of the name and the ``place``, empty without an address.
    """

    practice_id: UUID
    name: str
    address: str
    city: str
    state: str
    place: str
    phone: str
    phone_url: str
    map_url: str


def _clinic_contact(practice: Practice) -> ClinicContact:
    name, address, city, state, phone = (
        " ".join(text.split())
        for text in (practice.name, practice.address, practice.city, practice.state, practice.phone)
    )
    place = ", ".join(part for part in (address, "/".join(part for part in (city, state) if part)) if part)
    digits = common.dial_digits(phone)
    return ClinicContact(
        practice.pk,
        name,
        address,
        city,
        state,
        place if address else "",
        phone,
        f"tel:{digits}" if digits else "",
        MAPS_URL + urlencode({"api": "1", "query": f"{name}, {place}"}) if address else "",
    )


@dataclass(frozen=True, slots=True)
class ProfessionalInfo:
    sysid: UUID
    practice_id: UUID
    user_id: UUID | None
    display_name: str
    council: str
    council_number: str
    council_state: str
    council_label: str
    specialty: str
    rqe: str
    tax_id: str
    is_active: bool
    revision: int
    council_region: int | None = None
    council_needs_region: bool = False
    cns: str = ""


def professional_info(row: Professional) -> ProfessionalInfo:
    return ProfessionalInfo(
        row.pk,
        row.practice_id,
        row.user_id,
        row.display_name,
        row.council,
        row.council_number,
        row.council_state,
        row.council_label,
        row.specialty,
        row.rqe,
        row.tax_id,
        row.is_active,
        row.revision,
        row.council_region,
        row.council_needs_region,
        row.cns,
    )


@dataclass(frozen=True, slots=True)
class RoomInfo:
    sysid: UUID
    practice_id: UUID
    name: str
    kind: str
    is_active: bool
    revision: int


def room_info(row: Room) -> RoomInfo:
    return RoomInfo(row.pk, row.practice_id, row.name, row.kind, row.is_active, row.revision)


@dataclass(frozen=True, slots=True)
class RoomBlockInfo:
    """A block of a room or a piece of equipment (#432); ``ends_at`` is ``None`` while it is open."""

    sysid: UUID
    room_id: UUID
    starts_at: datetime
    ends_at: datetime | None
    reason: str
    note: str
    origin_app: str
    origin_key: str
    revision: int


def room_block_info(row: RoomBlock) -> RoomBlockInfo:
    from skeleton.service_api import as_utc

    return RoomBlockInfo(
        row.pk,
        row.room_id,
        as_utc(row.starts_at),
        as_utc(row.ends_at) if row.ends_at is not None else None,
        row.reason,
        row.note,
        row.origin_app,
        row.origin_key,
        row.revision,
    )


@dataclass(frozen=True, slots=True)
class AppointmentTypeInfo:
    sysid: UUID
    practice_id: UUID
    code: str
    name: str
    duration_minutes: int
    color: str
    billing_code: str
    requires_room: bool
    is_active: bool
    revision: int
    payment_kind: str = "private"
    modality: str = "in_person"
    online_booking: bool = False
    # The name is left out of a notice to the patient (#295).
    discreet: bool = False


def type_info(row: AppointmentType) -> AppointmentTypeInfo:
    return AppointmentTypeInfo(
        row.pk,
        row.practice_id,
        row.code,
        row.name,
        row.duration_minutes,
        row.color,
        row.billing_code,
        row.requires_room,
        row.is_active,
        row.revision,
        str(row.payment_kind),
        str(row.modality),
        row.online_booking,
        row.discreet,
    )


@dataclass(frozen=True, slots=True)
class ScheduleTypeInput:
    """A kind of appointment a schedule takes: its own duration there (``None``: the one of the kind) and the modes."""

    appointment_type_id: UUID
    duration_minutes: int | None = None
    allow_booked: bool = True
    allow_walk_in: bool = True


@dataclass(frozen=True, slots=True)
class ScheduleTypeInfo:
    """A kind of appointment as one schedule takes it.

    ``duration_minutes`` is the duration in force there: ``own_duration`` when the schedule has one,
    otherwise the one of the kind. ``configured`` is False while the schedule takes every active kind.
    """

    appointment_type_id: UUID
    duration_minutes: int
    own_duration: int | None
    allow_booked: bool
    allow_walk_in: bool
    configured: bool


@dataclass(frozen=True, slots=True)
class ScheduleInfo:
    sysid: UUID
    practice_id: UUID
    name: str
    professional_id: UUID | None
    room_id: UUID | None
    calendar_id: UUID
    slot_minutes: int
    booking_horizon_days: int
    is_active: bool
    revision: int
    writable: bool = False
    online_booking: bool = False
    online_min_notice_hours: int = 24
    online_horizon_days: int = 30
    # A time cancelled here may be offered to the waitlist by message (#298).
    offer_waitlist: bool = False


def schedule_info(row: Schedule, *, writable: bool = False) -> ScheduleInfo:
    return ScheduleInfo(
        row.pk,
        row.practice_id,
        row.name,
        row.professional_id,
        row.room_id,
        row.calendar_id,
        row.slot_minutes,
        row.booking_horizon_days,
        row.is_active,
        row.revision,
        writable,
        row.online_booking,
        row.online_min_notice_hours,
        row.online_horizon_days,
        row.offer_waitlist,
    )


@dataclass(frozen=True, slots=True)
class OnlineKind:
    """A kind a schedule takes at a booked time, and whether the patient finds it on the portal (#463).

    One that needs a room is never offered (the portal does not choose rooms), whatever ``published`` says.
    """

    sysid: UUID
    name: str
    minutes: int
    published: bool
    requires_room: bool
    revision: int


@dataclass(frozen=True, slots=True)
class OnlineReadiness:
    """What a patient needs to book in a schedule (#463): the portal, a kind offered, the schedule published.

    ``portal`` is ``None`` when no app says how the portal is; ``kinds_writable`` whether the actor
    changes which kinds are offered, which hold for every published schedule.
    """

    published: bool
    kinds: tuple[OnlineKind, ...]
    kinds_writable: bool
    portal: BookingPortalStatus | None = None

    @property
    def offered(self) -> int:
        return sum(1 for kind in self.kinds if kind.published and not kind.requires_room)


@dataclass(frozen=True, slots=True)
class ProfessionalPending:
    """What deactivating a professional leaves behind (#463): only what the actor reads.

    ``appointments`` counts the open appointments from now on in the professional's schedules, the
    first at ``first_at`` in ``first_schedule_id``; ``published`` are the active schedules in which
    patients still book online.
    """

    appointments: int
    first_at: datetime | None
    first_schedule_id: UUID | None
    published: tuple[ScheduleInfo, ...]


@dataclass(frozen=True, slots=True)
class ScheduleAccess:
    """Who writes and who only reads a schedule and its calendar, as ``set_schedule_access`` left them.

    ``writer_user_ids`` are the people granted writing by name; the owner of the schedule (the
    professional's person) always writes and is not listed. ``revision`` is the schedule's, the CAS
    of ``set_schedule_access``.
    """

    schedule_id: UUID
    writer_group_ids: tuple[UUID, ...]
    reader_group_ids: tuple[UUID, ...]
    writer_user_ids: tuple[UUID, ...]
    revision: int


@dataclass(frozen=True, slots=True)
class CalendarEntry:
    """A calendar of the core the actor reads, as the schedules page lists it.

    ``schedule_id`` names the schedule the calendar belongs to. It is ``None`` for any other
    calendar (a personal or a shared one), which holds common events of the core: no appointment
    rule applies to it. ``is_own`` marks the actor's own personal calendar. ``is_managed`` says
    the core has the calendar of a schedule as managed by this app (its pages do not change it);
    ``writable`` says the actor writes on the calendar.
    """

    calendar_id: UUID
    name: str
    kind: str
    is_own: bool = False
    schedule_id: UUID | None = None
    schedule_is_active: bool = True
    is_managed: bool = False
    writable: bool = False


@dataclass(frozen=True, slots=True)
class CalendarPages:
    """Deprecated (#245): the core calendar has no member pages any more.

    ``calendar_path`` is the page of a managed schedule calendar in this app (empty for others) and
    ``subscription_path`` is always empty. Use ``export_calendar`` and ``issue_calendar_link``.
    """

    calendar_path: str
    subscription_path: str


@dataclass(frozen=True, slots=True)
class CalendarFeedLink:
    """A subscription address to one calendar (#245), shown once and never stored or logged.

    ``path`` starts at the site root (``/me/apps/skeleton_calendar/...``): make it absolute with
    ``request.build_absolute_uri(path)``. The core keeps only the token digest and rereads the
    person's authorization on every feed request.
    """

    path: str
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class AvailabilityRuleInput:
    """A weekly window: ``weekday`` 0 (Monday) to 6, minutes of the day in the practice's time zone.

    ``appointment_type_ids`` are the kinds the period takes; none means every kind the schedule
    takes. ``appointment_type_id`` is the older way of naming a single kind and joins the set.
    ``mode`` is "booked" (each appointment has its time) or "walk_in" (patients are seen in the
    order they arrive); a walk-in period may say its ``capacity``, how many appointments a day of
    it takes.
    """

    weekday: int
    start_minute: int
    end_minute: int
    valid_from: date
    valid_until: date | None = None
    appointment_type_id: UUID | None = None
    appointment_type_ids: tuple[UUID, ...] = ()
    mode: str = "booked"
    capacity: int | None = None


@dataclass(frozen=True, slots=True)
class AvailabilityRuleInfo:
    sysid: UUID
    schedule_id: UUID
    weekday: int
    start_minute: int
    end_minute: int
    valid_from: date
    valid_until: date | None
    appointment_type_id: UUID | None
    appointment_type_ids: tuple[UUID, ...] = ()
    mode: str = "booked"
    capacity: int | None = None
    on_date: date | None = None  # the day of the exception the window belongs to; none in the weekly grid


@dataclass(frozen=True, slots=True)
class ScheduleAvailabilityInfo:
    """The weekly grid of one schedule, for ``availabilities`` (#283)."""

    schedule_id: UUID
    rules: tuple[AvailabilityRuleInfo, ...]


def rule_info(row: AvailabilityRule, kinds: Any = ()) -> AvailabilityRuleInfo:
    """A window with the kinds its period lists; ``appointment_type_id`` answers while there is a single one."""
    ids = _kinds_of_rule(row, kinds)
    return AvailabilityRuleInfo(
        row.pk,
        row.schedule_id,
        row.weekday,
        row.start_minute,
        row.end_minute,
        row.valid_from,
        row.valid_until,
        ids[0] if len(ids) == 1 else None,
        ids,
        str(row.mode),
        row.capacity,
        row.on_date,
    )


def _kinds_of_rule(row: AvailabilityRule, kinds: Any = ()) -> tuple[UUID, ...]:
    """The kinds of a window: the link rows plus the single kind an older row still carries."""
    found = set(kinds)
    if row.appointment_type_id is not None:
        found.add(row.appointment_type_id)
    return tuple(sorted(found, key=str))


@dataclass(frozen=True, slots=True)
class BlockInfo:
    sysid: UUID
    schedule_id: UUID
    starts_at: datetime
    ends_at: datetime
    reason: str
    note: str
    revision: int
    # Who blocked and when (#462): the list "A remarcar" says who to ask; ``None`` for a block of the system.
    created_by_id: UUID | None = None
    created_at: datetime | None = None


def block_info(row: ScheduleBlock) -> BlockInfo:
    return BlockInfo(
        row.pk,
        row.schedule_id,
        as_utc(row.starts_at),
        as_utc(row.ends_at),
        row.reason,
        row.note,
        row.revision,
        row.created_by,
        as_utc(row.created_at),
    )


@dataclass(frozen=True, slots=True)
class Slot:
    """A free time; ``appointment_type_ids`` are the kinds its period takes (none: every kind of the schedule)."""

    starts_at: datetime
    ends_at: datetime
    schedule_id: UUID
    appointment_type_ids: tuple[UUID, ...] = ()


@dataclass(frozen=True, slots=True)
class AppointmentInfo:
    """An appointment as lists show it: never the notes of the reception nor the priority mark.

    In a walk-in appointment (``mode`` "walk_in") ``starts_at`` and ``ends_at`` are the bounds of
    its period, not a time of its own; ``duration_minutes`` is what was planned for it and
    ``arrival_number`` its number in the session once the patient arrives. ``arrived_at`` is when
    the arrival was registered (``None`` before it, and again after the arrival is taken back).
    """

    sysid: UUID
    code: str
    schedule_id: UUID
    patient_id: UUID
    appointment_type_id: UUID
    professional_id: UUID | None
    room_id: UUID | None
    starts_at: datetime
    ends_at: datetime
    status: str
    is_fit_in: bool
    billing_code: str
    payment_kind: str
    rescheduled_from_id: UUID | None
    revision: int
    mode: str = "booked"
    duration_minutes: int = 0
    arrival_number: int | None = None
    modality: str = "in_person"
    booked_online: bool = False
    arrived_at: datetime | None = None
    coverage_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class CoverageChoice:
    """A health plan card of the patient the booking may be paid by (#207); never the card number."""

    sysid: UUID
    insurer_name: str
    plan_name: str
    valid_until: date | None
    is_primary: bool


def _planned(row: Any) -> int:
    """The minutes planned for an appointment; a row from before the column says them by its interval."""
    return row.duration_minutes or int((row.ends_at - row.starts_at).total_seconds() // 60)


@dataclass(frozen=True, slots=True)
class PatientAppointmentsInfo:
    """The agenda of one patient in short (#461): the next appointment, the last three and the missed ones of a year."""

    upcoming: AppointmentInfo | None
    upcoming_writable: bool
    recent: tuple[AppointmentInfo, ...]
    no_shows: int


def appointment_info(row: Appointment) -> AppointmentInfo:
    return AppointmentInfo(
        row.pk,
        row.code,
        row.schedule_id,
        row.patient_id,
        row.appointment_type_id,
        row.professional_id,
        row.room_id,
        as_utc(row.starts_at),
        as_utc(row.ends_at),
        row.status,
        row.is_fit_in,
        row.billing_code,
        row.payment_kind,
        row.rescheduled_from_id,
        row.revision,
        str(row.mode),
        _planned(row),
        # An arrival taken back keeps its number in the row, so the session never gives it again,
        # but the appointment no longer holds it.
        row.arrival_number if row.arrived_at is not None else None,
        str(row.modality),
        row.booked_online,
        as_utc(row.arrived_at) if row.arrived_at else None,
        row.coverage_id,
    )


@dataclass(frozen=True, slots=True)
class MoveInfo:
    """Where and when an appointment was before one reschedule (#206), and when it was moved."""

    from_schedule_id: UUID
    from_starts_at: datetime
    from_ends_at: datetime
    from_mode: str
    moved_at: datetime


def move_info(row: AppointmentMove) -> MoveInfo:
    return MoveInfo(
        row.from_schedule_id, as_utc(row.from_starts_at), as_utc(row.from_ends_at), row.from_mode, as_utc(row.moved_at)
    )


@dataclass(frozen=True, slots=True)
class AppointmentDetail:
    """One appointment with the notes, the history of its state and the priority mark (sensitive)."""

    appointment: AppointmentInfo
    notes: str
    confirmed_at: datetime | None
    arrived_at: datetime | None
    started_at: datetime | None
    completed_at: datetime | None
    cancelled_at: datetime | None
    cancel_reason: str
    cancel_note: str
    writable: bool
    is_priority: bool = False
    confirmed_by_id: UUID | None = None
    moves: tuple[MoveInfo, ...] = ()
    # The appointment this one is the return of, when it was booked from a return request (#203).
    return_of_id: UUID | None = None
    return_of_code: str = ""
    # Who confirmed and who cancelled (#296): "staff", "patient_link", or empty.
    confirmed_via: str = ""
    cancelled_via: str = ""
    booked_via: str = ""


def appointment_detail(
    row: Appointment, *, writable: bool, moves: tuple[MoveInfo, ...] = (), return_of: Appointment | None = None
) -> AppointmentDetail:
    def stamp(value: datetime | None) -> datetime | None:
        return as_utc(value) if value else None

    return AppointmentDetail(
        appointment_info(row),
        row.notes,
        stamp(row.confirmed_at),
        stamp(row.arrived_at),
        stamp(row.started_at),
        stamp(row.completed_at),
        stamp(row.cancelled_at),
        row.cancel_reason,
        row.cancel_note,
        writable,
        row.is_priority,
        row.confirmed_by_id,
        moves,
        return_of.pk if return_of is not None else None,
        return_of.code if return_of is not None else "",
        row.confirmed_via,
        row.cancelled_via,
        row.booked_via,
    )


@dataclass(frozen=True, slots=True)
class QueueEntry:
    """An appointment of a walk-in session as the queue shows it, with the priority mark (sensitive).

    ``position`` is the place in the call order among those who wait (1 is called next); ``None``
    for whoever is not waiting.
    """

    appointment: AppointmentInfo
    arrived_at: datetime | None
    is_priority: bool
    position: int | None = None


@dataclass(frozen=True, slots=True)
class QueueSession:
    """A walk-in session: a schedule and one of its walk-in periods on a day.

    ``taken`` counts the appointments that use the room of the session (not cancelled, not a
    fit-in) and ``planned_minutes`` adds their durations; ``is_full`` says no other fits.
    ``waiting`` is in the call order (priority first, then the arrival number), ``expected`` (not
    arrived yet) in the order they were booked; ``finished`` gathers who was seen and who missed.
    """

    schedule_id: UUID
    day: date
    starts_at: datetime
    ends_at: datetime
    capacity: int | None
    taken: int
    planned_minutes: int
    open_minutes: int
    is_full: bool
    waiting: tuple[QueueEntry, ...]
    expected: tuple[QueueEntry, ...]
    in_progress: tuple[QueueEntry, ...]
    finished: tuple[QueueEntry, ...]


@dataclass(frozen=True, slots=True)
class PeriodPlan:
    """A period a schedule works on one day, with how much of it is taken.

    ``taken`` counts the appointments of the period that are not cancelled nor a fit-in, and
    ``planned_minutes`` adds their durations; ``open_minutes`` are the minutes no block takes.
    ``is_full`` is about a walk-in period (in booked time the free slots say it).
    ``is_exception`` tells a period that holds only on that day from one of the weekly grid.
    """

    schedule_id: UUID
    day: date
    start_minute: int
    end_minute: int
    starts_at: datetime
    ends_at: datetime
    mode: str
    capacity: int | None
    appointment_type_ids: tuple[UUID, ...]
    taken: int
    planned_minutes: int
    open_minutes: int
    is_full: bool
    is_exception: bool = False


@dataclass(frozen=True, slots=True)
class DayAgenda:
    """A schedule on one day; ``sessions`` are its walk-in sessions, whose appointments are in ``appointments`` too.

    ``taken`` are the times of the grid that a live appointment with a time covers without starting
    on them (#209): the 10:30 of a 45-minute appointment at 10:00 on a grid of 30 minutes.
    """

    schedule: ScheduleInfo
    appointments: tuple[AppointmentInfo, ...]
    free: tuple[Slot, ...]
    sessions: tuple[QueueSession, ...] = ()
    taken: tuple[Slot, ...] = ()
    periods: tuple[PeriodPlan, ...] = ()
    blocks: tuple[BlockInfo, ...] = ()
    day: date | None = None


@dataclass(frozen=True, slots=True)
class DayWindowInput:
    """A period of the exception of a day: minutes of that day on the practice's clock.

    ``mode``, ``capacity`` and ``appointment_type_ids`` mean what they mean in a window of the
    weekly grid (``AvailabilityRuleInput``).
    """

    start_minute: int
    end_minute: int
    mode: str = "booked"
    capacity: int | None = None
    appointment_type_ids: tuple[UUID, ...] = ()


@dataclass(frozen=True, slots=True)
class DayException:
    """The periods a schedule follows on one day in place of its weekly grid, by start."""

    schedule_id: UUID
    date: date
    windows: tuple[AvailabilityRuleInfo, ...]


@dataclass(frozen=True, slots=True)
class PlanConflict:
    """An appointment that a change of the periods of its day does not hold as it is.

    ``reason`` says what the change does to it. Two are moves the owner confirms: "to_walk_in"
    (it had a time and its period becomes walk-in: it goes to the session) and "to_session" (a
    walk-in one whose period changes its bounds: it follows the period). The others refuse the
    change (``blocking``): "to_booked" (a walk-in one whose period becomes booked time), "outside"
    (no period holds it) and "arrived" (the patient already arrived: the queue keeps its numbers).
    ``starts_at`` and ``ends_at`` are the bounds of the period a move goes to. A move ignores the
    room of the session and the kinds its period lists: ``over_capacity`` and ``kind_not_listed``
    say when it does.
    """

    appointment: AppointmentInfo
    reason: str
    blocking: bool
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    over_capacity: bool = False
    kind_not_listed: bool = False


@dataclass(frozen=True, slots=True)
class AppointmentActionInfo:
    """A button of another app on an appointment; ``icon`` is the concept its icon draws (#144).

    ``method`` is how the screen sends it (#177): ``post`` (a form with CSRF, every action of the
    deprecated ``register_appointment_action``) or ``get`` (a link), as the slot contribution says.
    """

    code: str
    label: str
    url_name: str
    order: int
    icon: str = ""
    method: str = "post"


@dataclass(frozen=True, slots=True)
class AppointmentActions:
    """The actions of other apps on one appointment of a list (#462), as ``appointment_actions`` gives them."""

    appointment_id: UUID
    actions: tuple[AppointmentActionInfo, ...]


@dataclass(frozen=True, slots=True)
class CompletionWarningInfo:
    """A warning of another app before the appointment is concluded (#199); ``code`` is the provider's."""

    code: str
    message: str
    url_name: str = ""
    link_label: str = ""


@dataclass(frozen=True, slots=True)
class ReturnRequestInfo:
    """A return asked for at an appointment (#203): administrative only, never anything of the record.

    ``origin_code`` and ``origin_starts_at`` say the appointment it came from; ``note`` is the short
    message to the desk (sensitive: it leaves only here, to who books in the schedule).
    """

    sysid: UUID
    schedule_id: UUID
    origin_id: UUID
    origin_code: str
    origin_starts_at: datetime
    patient_id: UUID
    appointment_type_id: UUID | None
    days: int
    target_date: date
    note: str
    status: str
    booked_appointment_id: UUID | None
    dismiss_reason: str
    revision: int


def return_info(row: ReturnRequest) -> ReturnRequestInfo:
    return ReturnRequestInfo(
        row.pk,
        row.schedule_id,
        row.origin_id,
        row.origin.code,
        as_utc(row.origin.starts_at),
        row.patient_id,
        row.appointment_type_id,
        row.days,
        row.target_date,
        row.note,
        row.status,
        row.booked_appointment_id,
        row.dismiss_reason,
        row.revision,
    )


@dataclass(frozen=True, slots=True)
class WaitlistInfo:
    sysid: UUID
    patient_id: UUID
    appointment_type_id: UUID | None
    schedule_id: UUID | None
    preferred_period: str
    earliest_date: date
    latest_date: date | None
    priority: str
    status: str
    note: str
    booked_appointment_id: UUID | None
    created_at: datetime
    revision: int


def waitlist_info(row: WaitlistEntry) -> WaitlistInfo:
    return WaitlistInfo(
        row.pk,
        row.patient_id,
        row.appointment_type_id,
        row.schedule_id,
        row.preferred_period,
        row.earliest_date,
        row.latest_date,
        row.priority,
        row.status,
        row.note,
        row.booked_appointment_id,
        as_utc(row.created_at),
        row.revision,
    )


@dataclass(frozen=True, slots=True)
class AppointmentNotice:
    """What a notice to the patient says of an appointment (#295): when, where and with whom.

    Never the notes, the priority mark nor anything clinical; ``type_label`` is empty for a kind
    marked discreet. A walk-in appointment (``mode``) has the bounds of its period as the times.
    The clinic is the practice: name, address and phone as registered there.
    """

    appointment_id: UUID
    patient_id: UUID
    code: str
    status: str
    starts_at: datetime
    ends_at: datetime
    mode: str
    modality: str
    schedule_id: UUID
    schedule_name: str
    professional_name: str
    clinic_name: str
    clinic_address: str
    clinic_city: str
    clinic_state: str
    clinic_phone: str
    timezone: str
    type_label: str
    confirmed_via: str
    # How the appointment is paid ("private", "insurance", "courtesy"; #417): a charge only for "private".
    payment_kind: str = "private"
    # Booked by the person in the portal (``book_external``), and the billing code of its kind (#422).
    booked_online: bool = False
    billing_code: str = ""
    # The professional of the appointment's schedule (#433), for the apps that share by who saw the patient.
    professional_id: UUID | None = None
    # The health plan card it was booked by (#450), for the app that bills the plan: only its id.
    coverage_id: UUID | None = None
    # The number the patient is called by in an arrival-order session (#462); None before the arrival
    # and in a booked time.
    arrival_number: int | None = None


@dataclass(frozen=True, slots=True)
class WaitlistOffer:
    """A waiting patient a cancelled time may be offered to (#298), with the time freed.

    ``starts_at`` and ``ends_at`` are the cancelled appointment's; the patient is booked for that
    time with ``book_from_waitlist_by_patient`` and the kind of the entry.
    """

    entry_id: UUID
    patient_id: UUID
    appointment_type_id: UUID
    schedule_id: UUID
    starts_at: datetime
    ends_at: datetime
    priority: str
    revision: int


@dataclass(frozen=True, slots=True)
class ReturnNotice:
    """A return asked for (#299), as a notice to the patient needs it: the target date and whether it is booked.

    ``has_appointment`` is true when the return was booked from the request or the patient already
    has an appointment to come in the same schedule. Never the note to the desk.
    """

    request_id: UUID
    patient_id: UUID
    schedule_id: UUID
    origin_id: UUID
    appointment_type_id: UUID | None
    target_date: date
    status: str
    booked_appointment_id: UUID | None
    has_appointment: bool


# ----------------------------------------------------- deprecated registry of the appointment (#178)

DEPRECATED_SINCE = "0.4.0"
REMOVED_IN = "0.5.0"


def register_appointment_action(action: AppointmentAction) -> AppointmentAction:
    """Deprecated since 0.4.0, removed in 0.5.0: contribute to ``med_scheduling.appointment_actions`` (#178).

    Still adds the button, as the contribution ``<code>_action``: a POST with the action's label,
    route (it receives ``organization_id`` and ``appointment_id``), order and icon, shown in the
    ``statuses`` of the appointment (its ``visible``); the page code stays the action's code.
    Emits ``DeprecationWarning``.
    """
    from .interface_slots import APPOINTMENT_ACTIONS, contribute_legacy

    warnings.warn(
        f"register_appointment_action is deprecated since {DEPRECATED_SINCE} and goes away in {REMOVED_IN}: "
        f"contribute to the slot {APPOINTMENT_ACTIONS} with skeleton.system.slots.contribute("
        f"SlotContribution(slot={APPOINTMENT_ACTIONS!r}, ...)).",
        DeprecationWarning,
        stacklevel=2,
    )
    if not isinstance(action, AppointmentAction):
        raise TypeError("register_appointment_action takes an AppointmentAction.")
    contribute_legacy(action, caller=_caller_label())
    return action


def register_completion_warning(code: str, provider: Any) -> Any:
    """Warn before an appointment is concluded (#199); call it in ``ready()`` of the app that warns.

    ``provider(*, actor, appointment_id)`` authorizes through its own service and returns a
    ``CompletionWarning`` or ``None``; ``NotFound``, ``Forbidden`` and ``PermissionDenied`` mean
    nothing to say. Only the providers of apps active in the organization are asked. The warning is
    a state ("há atendimento em rascunho"), never clinical content: the page shows it to whoever
    concludes the appointment.
    """
    from .extension import add_completion_warning

    return add_completion_warning(code, provider, _caller_label())


def register_row_marks(code: str, provider: Any, *, rows: str = "appointment") -> Any:
    """Say something of the rows of the desk (#462); call it in ``ready()`` of the app that knows it.

    ``provider(*, actor, ids)`` receives every row of the list at once (``rows="appointment"``: the
    ``sysid`` of appointments the actor reads; ``rows="waitlist"``: of waitlist entries), authorizes
    through its own service and returns ``{id: RowMark}`` with the rows it has something to say of. It
    reads them in one query, whatever their number: the reception asks it on every opening. A refusal
    or a failure says nothing.
    """
    from .extension import add_row_marks

    return add_row_marks(code, provider, rows, _caller_label())


def register_type_pricing(pricing: TypePricing) -> TypePricing:
    """Give the prices of the appointment kinds (#463); call it in ``ready()`` of the app of the price list.

    The settings of the agenda read and change the price through it, in the transaction of the kind.
    The provider authorizes on its own: who may not change prices sees them and does not edit them.
    """
    from .extension import TYPE_PRICING, add_provider

    return add_provider(TYPE_PRICING, TypePricing, pricing, _caller_label())


def register_booking_portal(portal: BookingPortal) -> BookingPortal:
    """Say how the patient portal of the clinic is (#463); call it in ``ready()`` of the app of the portal.

    The page of a schedule's online booking checks it among what a patient needs to book.
    """
    from .extension import BOOKING_PORTALS, add_provider

    return add_provider(BOOKING_PORTALS, BookingPortal, portal, _caller_label())


# ------------------------------------------------------------------------------------ helpers


def _practice(actor: Any, *, write: bool = False, lock: bool = False) -> Practice:
    """The default practice; ``NotFound`` when unreadable or not set up, ``Forbidden`` when only readable."""
    from skeleton.access.policies import authorized_queryset

    if write:
        rows = authorized_queryset(Practice, user=actor, action="update").filter(is_default=True)
        found = (rows.select_for_update() if lock else rows).first()
        if found is not None:
            return found
        if authorized_queryset(Practice, user=actor, action="read").filter(is_default=True).exists():
            raise Forbidden()
        raise NotFound()

    # Read once per request (#464): the clinic's clock, the kinds of appointment and the practice itself ask
    # for the same row. The memo keeps its values, never the model, and ends at the first write.
    names = tuple(item.attname for item in Practice._meta.concrete_fields)

    def load() -> tuple[str, tuple[Any, ...]]:
        rows = authorized_queryset(Practice, user=actor, action="read").filter(is_default=True)
        values = rows.values_list(*names).first()
        if values is None:
            raise NotFound()
        return rows.db, tuple(values)

    using, values = request_memo("med_scheduling.practice_row", getattr(actor, "pk", None), load)
    return Practice.from_db(using, list(names), list(values))


def practice_zone(actor: Any) -> str:
    """The time zone of the default practice, without asking whether the actor changes it (#464)."""
    return _practice(actor).timezone


def _practice_writable(actor: Any, practice: Practice) -> bool:
    from django.core.exceptions import PermissionDenied

    from skeleton.access.policies import authorized_queryset

    try:
        return authorized_queryset(Practice, user=actor, action="update").filter(pk=practice.pk).exists()
    except PermissionDenied:
        return False


def _new_child(actor: Any, model: type, practice: Practice, idempotency_key: str | None, kind: str) -> Any:
    from skeleton.access.policies import require_parent_action

    require_parent_action(model, practice, user=actor, action="create")
    row = model(organization_id=practice.organization_id, practice=practice)
    if idempotency_key is not None:
        row.sysid = common.deterministic_id(kind, actor, common.key(idempotency_key))
    return row


def _free_code(
    actor: Any,
    practice: Practice,
    name: str,
    *,
    taken: tuple[str, ...] = (),
    but: AppointmentType | None = None,
) -> str:
    """A code made from a name ("Consulta com ultrassom" is "consulta-com-ultrassom"), with a number when taken.

    Free of the codes and billing codes of the other kinds of the practice and of the codes the price
    list already has, so a new kind never takes the price of another by accident. The unique
    constraint still decides between two people at once.
    """
    from django.utils.text import slugify

    prices = _type_prices(actor)
    used = set(taken) | ({item.code for item in prices.items}.union(prices.taken) if prices is not None else set())
    others = AppointmentType.objects.filter(practice=practice)
    if but is not None:
        others = others.exclude(pk=but.pk)
    for pair in others.values_list("code", "billing_code"):
        used.update(pair)
    base = slugify(name)[:34].strip("-_") or "tipo"
    return next(code for code in (base, *(f"{base}-{number}" for number in range(2, 1000))) if code not in used)


def _ask(what: str, call: Any, actor: Any) -> Any:
    """What another app answers, ``None`` when it refuses or fails: a page of the agenda never breaks for it."""
    import logging

    from django.core.exceptions import PermissionDenied
    from django.db import transaction

    try:
        with transaction.atomic():  # A failed query of the app never breaks the page's transaction.
            return call(actor=actor)
    except (NotFound, Forbidden, PermissionDenied, Unavailable):
        return None
    except Exception:  # noqa: BLE001 - only what was asked goes to the log.
        logging.getLogger(__name__).warning("extension.failed", extra={"code": what})
        return None


def _type_prices(actor: Any) -> TypePrices | None:
    from .extension import TYPE_PRICING, active_provider

    pricing = active_provider(TYPE_PRICING, actor)
    return _ask("type_pricing", pricing.read, actor) if pricing is not None else None


def _room_blocked(room: Room, start: datetime, end: datetime) -> bool:
    """Whether a block of the room, open or closed, overlaps the interval (#432)."""
    from django.db.models import Q

    return (
        RoomBlock.objects.filter(room=room, starts_at__lt=end)
        .filter(Q(ends_at__isnull=True) | Q(ends_at__gt=start))
        .exists()
    )


def _calling_app() -> str:
    """The Django app whose code called this service, from the call stack; never from an argument (#432)."""
    import sys

    from django.apps import apps

    frame = sys._getframe(1)
    while frame is not None:
        module = frame.f_globals.get("__name__", "")
        if not module.startswith(("skeleton.service_api", "functools", "contextlib")) and module != __name__:
            config = apps.get_containing_app_config(module)
            return config.label if config is not None else ""
        frame = frame.f_back
    return ""


def _system_room(room_id: object, *, lock: bool = False) -> Room:
    rows = Room.objects.filter(pk=as_uuid(room_id, field="room_id"))
    row = (rows.select_for_update() if lock else rows).first()
    if row is None:
        raise NotFound()
    return row


def _refuse_room_twice(actor: Any, practice: Practice, name: str, *, keep: UUID | None) -> None:
    """``InvalidInput`` on the name when another active room of the practice has it (``services.room_key``)."""
    from skeleton.access.policies import authorized_queryset

    from .services import room_key

    wanted = room_key(name)
    others = authorized_queryset(Room, user=actor, action="read").filter(practice=practice, is_active=True)
    if keep is not None:
        others = others.exclude(pk=keep)
    if any(room_key(other) == wanted for other in others.values_list("name", flat=True)):
        raise InvalidInput({"name": [gettext("Já existe uma sala ou equipamento ativo com este nome.")]})


def _schedule(actor: Any, schedule_id: object, *, write: bool = False, lock: bool = False) -> Schedule:
    from skeleton.access.policies import authorized_queryset

    pk = as_uuid(schedule_id, field="schedule_id")
    if write:
        rows = authorized_queryset(Schedule, user=actor, action="update").filter(pk=pk)
        found = (rows.select_for_update() if lock else rows).first()
        if found is not None:
            return found
    found = authorized_queryset(Schedule, user=actor, action="read").filter(pk=pk).first()
    if found is None:
        raise NotFound()
    if write:
        raise Forbidden()
    return found


def _kept_rows(name: str, actor: Any, key: Any, model: type, find: Any, fields: tuple[str, ...]) -> list[Any]:
    """The rows ``find`` reads, kept for the request with only ``fields``: the others are read if asked for.

    For the pages that only show (#480): a write reads its own rows under the lock, never these. The
    memo keeps values, never the model, is of this actor and organization and ends at the first write.
    """

    def load() -> tuple[str, tuple[tuple[Any, ...], ...]]:
        rows = find()
        return rows.db, tuple(rows.values_list(*fields))

    using, found = request_memo(f"med_scheduling.{name}", (getattr(actor, "pk", None), key), load)
    return [model.from_db(using, list(fields), list(values)) for values in found]


def _fields(model: type, *left_out: str) -> tuple[str, ...]:
    """The columns of a model in its own order, as ``from_db`` wants them, without the ones named."""
    return tuple(item.attname for item in model._meta.concrete_fields if item.name not in left_out)


def _shown_schedule(actor: Any, schedule_id: object) -> Schedule:
    """The schedule a page shows, with its practice and professional: one read each per request (#480).

    The groups and people of its access are lists, which the memo does not keep: they are read if asked for.
    """
    from django.core.exceptions import PermissionDenied

    from skeleton.access.policies import authorized_queryset

    pk = as_uuid(schedule_id, field="schedule_id")
    found = _kept_rows(
        "shown_schedule",
        actor,
        pk,
        Schedule,
        lambda: authorized_queryset(Schedule, user=actor, action="read").filter(pk=pk),
        _fields(Schedule, "writer_groups", "reader_groups", "writer_users"),
    )
    if not found:
        raise NotFound()
    schedule = found[0]
    # Who does not read the practice or the professional on its own still follows the relation, as before.
    for name, model in (("practice", Practice), ("professional", Professional)):
        related = getattr(schedule, f"{name}_id")
        if related is not None:
            try:
                rows = _kept_rows(
                    f"shown_{name}",
                    actor,
                    related,
                    model,
                    lambda model=model, related=related: common.readable(actor, model).filter(pk=related),
                    _fields(model),
                )
            except PermissionDenied:
                rows = []
            if rows:
                setattr(schedule, name, rows[0])
    return schedule


def _shown_kind(actor: Any, type_id: object) -> AppointmentType:
    """A kind of appointment for a page that only shows, read once per request (#480)."""
    from skeleton.access.policies import authorized_queryset

    pk = as_uuid(type_id, field="appointment_type_id")
    found = _kept_rows(
        "shown_kind",
        actor,
        pk,
        AppointmentType,
        lambda: authorized_queryset(AppointmentType, user=actor, action="read").filter(pk=pk),
        _fields(AppointmentType),
    )
    if not found:
        raise NotFound()
    return found[0]


def _shown_type_rows(actor: Any, schedule: Schedule) -> dict[UUID, ScheduleAppointmentType]:
    """``_schedule_type_rows`` for a page that only shows, read once per request (#480)."""
    rows = _kept_rows(
        "shown_schedule_types",
        actor,
        schedule.pk,
        ScheduleAppointmentType,
        lambda: common.readable(actor, ScheduleAppointmentType).filter(schedule=schedule),
        _fields(ScheduleAppointmentType),
    )
    return {row.appointment_type_id: row for row in rows}


def _shown_windows(actor: Any, schedule: Schedule) -> list[Any]:
    """``_schedule_windows`` for a page that only shows, read once per request (#480)."""
    from .slots import windows_of

    rules = _kept_rows(
        "shown_rules",
        actor,
        schedule.pk,
        AvailabilityRule,
        lambda: common.readable(actor, AvailabilityRule).filter(schedule=schedule),
        _fields(AvailabilityRule),
    )
    kinds = request_memo(
        "med_scheduling.shown_rule_kinds",
        (getattr(actor, "pk", None), schedule.pk),
        lambda: tuple((rule_id, tuple(found)) for rule_id, found in _rule_kinds(actor, rules).items()),
    )
    return windows_of(rules, dict(kinds))


def _shown_blocks(actor: Any, schedule: Schedule, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """``_blocked`` for a page that only shows, read once per request for the same days (#480)."""
    return list(
        request_memo(
            "med_scheduling.shown_blocks",
            (getattr(actor, "pk", None), schedule.pk, start, end),
            lambda: tuple(_blocked(actor, schedule, start, end)),
        )
    )


# The states of an appointment a return may be asked from (#203): the patient came.
RETURN_STATUSES = ("arrived", "in_progress", "completed")


def _return_request(actor: Any, request_id: object, *, lock: bool = False) -> ReturnRequest:
    """A return request of a schedule the actor books in (#203); ``NotFound`` for any other."""
    from skeleton.access.policies import authorized_queryset

    pk = as_uuid(request_id, field="request_id")
    rows = authorized_queryset(ReturnRequest, user=actor, action="read").filter(
        pk=pk, schedule_id__in=_writable_schedule_ids(actor)
    )
    if lock:
        rows = rows.select_for_update(of=("self",))
    found = rows.select_related("origin").first()
    if found is None:
        raise NotFound()
    return found


def _writable_schedule_ids(actor: Any) -> set[UUID]:
    """The schedules the actor changes, read once per request (#283)."""
    from django.core.exceptions import PermissionDenied

    from skeleton.access.policies import authorized_queryset

    def load() -> frozenset[UUID]:
        try:
            return frozenset(authorized_queryset(Schedule, user=actor, action="update").values_list("pk", flat=True))
        except PermissionDenied:
            return frozenset()

    return set(request_memo("med_scheduling.writable_schedule_ids", getattr(actor, "pk", None), load))


def _upcoming_in(actor: Any, schedule_ids: Any) -> Any:
    """The appointments still to happen of the schedules, whose patient has not arrived."""
    from django.utils import timezone as dj_timezone

    from skeleton.access.policies import authorized_queryset

    return authorized_queryset(Appointment, user=actor, action="read").filter(
        schedule_id__in=schedule_ids, status__in=("scheduled", "confirmed"), starts_at__gte=dj_timezone.now()
    )


def _with_block(actor: Any, rows: Any) -> Any:
    """``rows`` with ``block_id``: the first block of the schedule that covers the appointment, or ``None``."""
    from django.db.models import OuterRef, Subquery, UUIDField

    from skeleton.access.policies import authorized_queryset

    covering = (
        authorized_queryset(ScheduleBlock, user=actor, action="read")
        .filter(schedule_id=OuterRef("schedule_id"), starts_at__lt=OuterRef("ends_at"))
        .filter(ends_at__gt=OuterRef("starts_at"))
        .order_by("starts_at", "sysid")
    )
    return rows.annotate(block_id=Subquery(covering.values("pk")[:1], output_field=UUIDField()))


def _blocks_by_id(actor: Any, block_ids: Any) -> dict[UUID, ScheduleBlock]:
    from skeleton.access.policies import authorized_queryset

    wanted = {pk for pk in block_ids if pk is not None}
    if not wanted:
        return {}
    return {row.pk: row for row in authorized_queryset(ScheduleBlock, user=actor, action="read").filter(pk__in=wanted)}


def _check_block(starts_at: object, ends_at: object, reason: object, note: object) -> tuple[datetime, datetime]:
    begin, finish = _aware(starts_at, "starts_at"), _aware(ends_at, "ends_at")
    if finish <= begin:
        raise InvalidInput({"ends_at": [gettext("O fim precisa ser depois do início.")]})
    if reason not in ScheduleBlock.Reason.values:
        raise InvalidInput({"reason": [gettext("Motivo desconhecido.")]})
    if len(str(note)) > 200:
        raise InvalidInput({"note": [gettext("Texto longo demais.")]})
    return begin, finish


def _put_block(actor: Any, schedule: Schedule, row: ScheduleBlock) -> None:
    """Save a new block of the schedule and its event in the schedule's calendar."""
    from . import calendar_bridge

    row.save()
    calendar_bridge.put_event(
        actor,
        source_key=f"block:{row.pk}",
        calendar_id=schedule.calendar_id,
        title=gettext("Bloqueio"),
        starts_at=row.starts_at,
        ends_at=row.ends_at,
        tzid=schedule.practice.timezone,
        attendee_user_ids=(),
        path=calendar_bridge.source_path(schedule.pk),
    )


MAX_BLOCK_DAYS = 400
MAX_BLOCK_SCHEDULES = 20
MAX_BOOKINGS_SHOWN = 200


def _bookings_in(actor: Any, schedule_ids: Any, starts_at: datetime, ends_at: datetime) -> Any:
    return _upcoming_in(actor, schedule_ids).filter(starts_at__lt=ends_at, ends_at__gt=starts_at)


def _bookings_token(ids: Any) -> str:
    """What stands for a set of appointments: who blocks gives back the token of the ones the page showed."""
    import hashlib

    return hashlib.sha256(",".join(sorted(str(pk) for pk in ids)).encode()).hexdigest()


def _block_targets(actor: Any, schedule_ids: object) -> tuple[UUID, ...]:
    if not isinstance(schedule_ids, tuple) or not 1 <= len(schedule_ids) <= MAX_BLOCK_SCHEDULES:
        raise InvalidInput({"schedule_ids": [gettext("Escolha de 1 a 20 agendas.")]})
    wanted = tuple(sorted({as_uuid(item, field="schedule_ids") for item in schedule_ids}, key=str))
    writable = _writable_schedule_ids(actor)
    for pk in wanted:
        if pk not in writable:
            _schedule(actor, pk, write=True)  # NotFound for one the actor does not read, Forbidden for one only read.
    return wanted


def _block_window(starts_at: object, ends_at: object) -> tuple[datetime, datetime]:
    begin, finish = _aware(starts_at, "starts_at"), _aware(ends_at, "ends_at")
    if finish <= begin:
        raise InvalidInput({"ends_at": [gettext("O fim precisa ser depois do início.")]})
    if (finish - begin).days > MAX_BLOCK_DAYS:
        raise InvalidInput({"ends_at": [gettext("Bloqueie no máximo 400 dias por vez.")]})
    return begin, finish


def period_text(starts_at: datetime, ends_at: datetime, timezone: str) -> str:
    """A period as the desk says it: the whole days, or the hours of a day."""
    from datetime import time
    from zoneinfo import ZoneInfo

    zone = ZoneInfo(timezone)
    first, last = starts_at.astimezone(zone), ends_at.astimezone(zone)
    whole = first.time() == time() and last.time() == time()
    if whole:
        last -= timedelta(days=1)
        if first.date() == last.date():
            return gettext("%(day)s, dia inteiro") % {"day": f"{first:%d/%m/%Y}"}
        return gettext("%(first)s a %(last)s, dia inteiro") % {
            "first": f"{first:%d/%m/%Y}",
            "last": f"{last:%d/%m/%Y}",
        }
    if first.date() == last.date() or (last.time() == time() and last.date() - first.date() == timedelta(days=1)):
        return gettext("%(day)s, das %(start)s às %(end)s") % {
            "day": f"{first:%d/%m/%Y}",
            "start": f"{first:%H:%M}",
            "end": f"{last:%H:%M}",
        }
    return gettext("%(first)s a %(last)s") % {"first": f"{first:%d/%m/%Y %H:%M}", "last": f"{last:%d/%m/%Y %H:%M}"}


def _ask_to_reschedule(actor: Any, schedule: Schedule, block: ScheduleBlock, count: int) -> bool:
    """Tell who books in the schedule that a block left patients to reschedule: how many, never who."""
    from skeleton.service_api.notifications import NotificationService, Recipients

    from .registration import RESCHEDULE_NOTIFICATION

    groups = tuple(UUID(str(item)) for item in schedule.writer_groups)
    users = tuple(UUID(str(item)) for item in schedule.writer_users if str(item) != str(actor.pk))
    if not groups and not users:
        return False
    NotificationService().notify(
        actor=actor,
        type_code=RESCHEDULE_NOTIFICATION,
        recipients=Recipients(users=users, groups=groups),
        payload=(
            ("schedule", schedule.name),
            ("period", period_text(block.starts_at, block.ends_at, schedule.practice.timezone)),
            ("count", count),
        ),
        target_table_key="med_scheduling.scheduleblock",
        target_id=block.pk,
        dedupe_key=f"reschedule:{block.pk}",
    )
    return True


def _tell_new_time(actor: Any, appointment: AppointmentInfo) -> None:
    """Queue the notice of the new time in the caller's transaction (#462): the page never sends it."""
    from skeleton.service_api.jobs import JobService

    from .registration import RESCHEDULE_NOTICE_JOB

    JobService().enqueue(
        actor=actor,
        job_type=RESCHEDULE_NOTICE_JOB,
        payload=(("appointment_id", str(appointment.sysid)),),
        idempotency_key=f"rescheduled:{appointment.sysid}:{appointment.starts_at.isoformat()}",
    )


def _bump(record: Any) -> None:
    """A new revision for a container whose children changed (the CAS of a whole grid)."""
    record.save(update_fields={"updated_at"})


def _aware(value: object, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise InvalidInput({field: [gettext("Use data e hora com fuso.")]})
    return value


def _check_mode(value: object) -> str:
    if not isinstance(value, str) or value not in Mode.values:
        raise InvalidInput({"mode": [gettext("Modo de atendimento desconhecido.")]})
    return str(value)


def _check_flag(value: object, field: str) -> bool:
    if type(value) is not bool:
        raise InvalidInput({field: [gettext("Informe verdadeiro ou falso.")]})
    return value


def _input_kinds(rule: Any) -> frozenset[UUID]:
    ids = rule.appointment_type_ids
    if not isinstance(ids, tuple) or len(ids) > MAX_SCHEDULE_TYPES:
        raise InvalidInput(
            {"appointment_type_ids": [gettext("Informe os tipos do período numa tupla de identificadores.")]}
        )
    found = {as_uuid(value, field="appointment_type_ids") for value in ids}
    if rule.appointment_type_id is not None:
        found.add(as_uuid(rule.appointment_type_id, field="appointment_type_id"))
    return frozenset(found)


def _shape(rule: Any) -> tuple[int, int, int, date, date | None]:
    """What makes a window the same window, in an input and in a row."""
    return (rule.weekday, rule.start_minute, rule.end_minute, rule.valid_from, rule.valid_until)


def _rule_kinds(actor: Any, rules: Any) -> dict[UUID, list[UUID]]:
    """The kinds each window lists, by window, in one query for all of them."""

    ids = [rule.pk for rule in rules]
    found: dict[UUID, list[UUID]] = {}
    if not ids:
        return found
    links = common.readable(actor, AvailabilityRuleType).filter(rule_id__in=ids)
    for rule_id, type_id in links.values_list("rule_id", "appointment_type_id"):
        found.setdefault(rule_id, []).append(type_id)
    return found


def _windows(actor: Any, rules: Any) -> list[Any]:
    """The windows of the rules of one or more schedules, each with the kinds its period lists."""
    from .slots import windows_of

    rules = list(rules)
    return windows_of(rules, _rule_kinds(actor, rules))


def _availability(actor: Any, schedule: Schedule) -> tuple[AvailabilityRuleInfo, ...]:
    from skeleton.access.policies import authorized_queryset

    rows = list(
        authorized_queryset(AvailabilityRule, user=actor, action="read")
        .filter(schedule=schedule, on_date__isnull=True)
        .order_by("weekday", "start_minute", "sysid")
    )
    kinds = _rule_kinds(actor, rows)
    return tuple(rule_info(row, kinds.get(row.pk, ())) for row in rows)


def _check_rules(rules: object) -> list[tuple[AvailabilityRuleInput, frozenset[UUID]]]:
    """The windows asked for, by weekday and start, each with its kinds: well formed and not overlapping."""
    if (
        not isinstance(rules, tuple)
        or len(rules) > 100
        or not all(isinstance(rule, AvailabilityRuleInput) for rule in rules)
    ):
        raise InvalidInput({"rules": [gettext("Informe até 100 faixas (AvailabilityRuleInput).")]})
    kinds = {}
    for rule in rules:
        if type(rule.weekday) is not int or not 0 <= rule.weekday <= 6:
            raise InvalidInput({"weekday": [gettext("Dia da semana de 0 (segunda) a 6 (domingo).")]})
        if (
            type(rule.start_minute) is not int
            or type(rule.end_minute) is not int
            or not 0 <= rule.start_minute < rule.end_minute <= 1440
        ):
            raise InvalidInput(
                {"start_minute": [gettext("O fim da faixa precisa ser depois do início, no mesmo dia.")]}
            )
        if not isinstance(rule.valid_from, date) or (
            rule.valid_until is not None and rule.valid_until < rule.valid_from
        ):
            raise InvalidInput({"valid_until": [gettext("A validade termina antes de começar.")]})
        if _check_mode(rule.mode) != WALK_IN and rule.capacity is not None:
            raise InvalidInput({"capacity": [gettext("Só um período de ordem de chegada tem vagas.")]})
        if rule.capacity is not None and (type(rule.capacity) is not int or not 1 <= rule.capacity <= 500):
            raise InvalidInput({"capacity": [gettext("Use de 1 a 500 vagas.")]})
        kinds[id(rule)] = _input_kinds(rule)
    from .slots import collide

    ordered = sorted(rules, key=lambda rule: (rule.weekday, rule.start_minute))
    for index, first in enumerate(ordered):
        if any(collide(first, second) for second in ordered[index + 1 :]):
            raise InvalidInput({"rules": [gettext("Duas faixas da agenda se sobrepõem no mesmo dia.")]})
    return [(rule, kinds[id(rule)]) for rule in ordered]


MAX_SLOT_DAYS = 62
MAX_AGENDA_DAYS = 31
MAX_SCHEDULE_TYPES = 200
MAX_AVAILABILITIES = 200
MAX_ROWS = 200  # The rows of one list of the desk (#462).
MAX_APPOINTMENTS_BY_ID = 50


def _schedule_type_rows(actor: Any, schedule: Schedule) -> dict[UUID, ScheduleAppointmentType]:
    """The kinds a schedule was configured with, by kind; empty while it takes every active kind."""

    rows = common.readable(actor, ScheduleAppointmentType).filter(schedule=schedule)
    return {row.appointment_type_id: row for row in rows}


def _schedule_windows(actor: Any, schedule: Schedule) -> list[Any]:
    """Every window of a schedule, of the weekly grid and of the exceptions of its days, each with its kinds,
    mode and capacity. Which of them a day follows is ``slots.windows_on``."""
    return _windows(actor, common.readable(actor, AvailabilityRule).filter(schedule=schedule))


def _blocked(actor: Any, schedule: Schedule, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """The blocks of a schedule that overlap an interval."""
    return list(
        common.readable(actor, ScheduleBlock)
        .filter(schedule=schedule, starts_at__lt=end, ends_at__gt=start)
        .values_list("starts_at", "ends_at")
    )


def _type_duration(
    actor: Any,
    schedule: Schedule,
    kind: AppointmentType,
    *,
    mode: str = "booked",
    rows: dict[UUID, ScheduleAppointmentType] | None = None,
) -> int | None:
    """The duration a schedule gives a kind in ``mode``; ``None`` when the schedule does not take the kind.

    A kind is taken when it is active and the schedule either has no kinds configured or has this
    one with the mode allowed. ``rows`` are the kinds of the schedule, when the caller already read them.
    """
    if not kind.is_active:
        return None
    if rows is None:
        rows = _schedule_type_rows(actor, schedule)
    if not rows:
        return kind.duration_minutes
    row = rows.get(kind.pk)
    if row is None or not (row.allow_booked if mode == "booked" else row.allow_walk_in):
        return None
    return row.duration_minutes or kind.duration_minutes


def _practice_kinds(actor: Any, practice_id: UUID) -> tuple[tuple[UUID, int], ...]:
    """The active kinds of a practice, by name, each with its duration."""
    from skeleton.access.policies import authorized_queryset

    return tuple(
        authorized_queryset(AppointmentType, user=actor, action="read")
        .filter(practice_id=practice_id, is_active=True)
        .order_by("name", "sysid")
        .values_list("pk", "duration_minutes")[:MAX_SCHEDULE_TYPES]
    )


def _schedule_types(
    actor: Any, schedule: Schedule, *, rows: dict[UUID, ScheduleAppointmentType] | None = None, shown: bool = False
) -> tuple[ScheduleTypeInfo, ...]:
    """The kinds a schedule takes; ``shown``: for a page that only shows, which reads the kinds once (#480)."""
    practice_id = schedule.practice_id
    if shown:
        key = (getattr(actor, "pk", None), practice_id)
        kinds = request_memo("med_scheduling.shown_kinds", key, lambda: _practice_kinds(actor, practice_id))
    else:
        kinds = _practice_kinds(actor, practice_id)
    if rows is None:
        rows = _schedule_type_rows(actor, schedule)
    if not rows:
        return tuple(ScheduleTypeInfo(pk, minutes, None, True, True, False) for pk, minutes in kinds)
    return tuple(
        ScheduleTypeInfo(
            pk,
            rows[pk].duration_minutes or minutes,
            rows[pk].duration_minutes,
            rows[pk].allow_booked,
            rows[pk].allow_walk_in,
            True,
        )
        for pk, minutes in kinds
        if pk in rows
    )


def _check_schedule_types(types: object, schedule: Schedule, actor: Any) -> dict[UUID, ScheduleTypeInput]:
    from skeleton.access.policies import authorized_queryset

    if (
        not isinstance(types, tuple)
        or len(types) > MAX_SCHEDULE_TYPES
        or not all(isinstance(item, ScheduleTypeInput) for item in types)
    ):
        raise InvalidInput({"types": [gettext("Informe até 200 tipos (ScheduleTypeInput).")]})
    known = set(
        authorized_queryset(AppointmentType, user=actor, action="read")
        .filter(practice_id=schedule.practice_id, is_active=True)
        .values_list("pk", flat=True)
    )
    wanted: dict[UUID, ScheduleTypeInput] = {}
    for item in types:
        type_id = as_uuid(item.appointment_type_id, field="appointment_type_id")
        if type_id not in known:
            raise InvalidInput({"appointment_type_id": [gettext("Tipo de atendimento desconhecido ou inativo.")]})
        if type_id in wanted:
            raise InvalidInput({"types": [gettext("O mesmo tipo de atendimento aparece duas vezes.")]})
        if item.duration_minutes is not None and (
            type(item.duration_minutes) is not int or not 5 <= item.duration_minutes <= 480
        ):
            raise InvalidInput({"duration_minutes": [gettext("Use de 5 a 480 minutos.")]})
        if type(item.allow_booked) is not bool or type(item.allow_walk_in) is not bool:
            raise InvalidInput({"allow_booked": [gettext("Informe os modos com verdadeiro ou falso.")]})
        if not (item.allow_booked or item.allow_walk_in):
            raise InvalidInput({"allow_booked": [gettext("Marque ao menos um modo de atendimento para o tipo.")]})
        wanted[type_id] = item
    return wanted


def _taken(
    actor: Any,
    schedule: Schedule,
    start: datetime,
    end: datetime,
    *,
    blocked: list[tuple[datetime, datetime]] | None = None,
) -> list[tuple[datetime, datetime]]:
    """Blocks, live appointments and busy intervals of the professional that overlap the window.

    ``blocked`` are the blocks of the window, when the caller already read them.
    """

    from . import calendar_bridge

    taken = list(_blocked(actor, schedule, start, end) if blocked is None else blocked)
    taken += _appointments_taken(actor, schedule, start, end)
    user_id = schedule.professional.user_id if schedule.professional_id else None
    # The core does not open people's free/busy in the portal nor to the system (a patient's answer to
    # a message, #298): there, the schedule's own blocks and appointments decide (ADR-017).
    if user_id is not None and actor is not None and not current_context().external:
        taken += [
            (block.starts_at, block.ends_at)
            for block in calendar_bridge.busy_of_people(actor, user_ids=(user_id,), start=start, end=end)
        ]
    return taken


def _appointments_taken(
    actor: Any, schedule: Schedule, start: datetime, end: datetime
) -> list[tuple[datetime, datetime]]:
    """Live appointments of the schedule that overlap the window."""

    from .transitions import LIVE

    return list(
        common.readable(actor, Appointment)
        .filter(schedule=schedule, status__in=LIVE, starts_at__lt=end, ends_at__gt=start)
        .values_list("starts_at", "ends_at")
    )


def _day_window(day_start: date, day_end: date, timezone: str) -> tuple[datetime, datetime]:
    from datetime import time, timedelta
    from zoneinfo import ZoneInfo

    zone = ZoneInfo(timezone)
    return (
        datetime.combine(day_start, time(), tzinfo=zone),
        datetime.combine(day_end + timedelta(days=1), time(), tzinfo=zone),
    )


def _appointment(actor: Any, appointment_id: object, *, write: bool = False, lock: bool = False) -> Appointment:
    return common.row(actor, Appointment, appointment_id, field="appointment_id", write=write, lock=lock)


@dataclass(frozen=True, slots=True)
class PublicType:
    """A kind of appointment offered for online booking on a published schedule."""

    sysid: UUID
    name: str
    duration_minutes: int
    modality: str


@dataclass(frozen=True, slots=True)
class PublicSchedule:
    """A schedule published for online booking, as the patient portal shows it: no member data."""

    sysid: UUID
    name: str
    professional_name: str
    specialty: str
    min_notice_hours: int
    horizon_days: int
    types: tuple[PublicType, ...]


@dataclass(frozen=True, slots=True)
class PortalAppointment:
    """An appointment as the portal shows it to the person who acts for the patient (#416).

    No member datum but the professional of the schedule; ``type_name`` is empty for a kind marked
    discreet. ``status`` is the appointment's ("scheduled", "confirmed", "arrived", "completed",
    "cancelled", "no_show", "rescheduled").
    """

    sysid: UUID
    code: str
    patient_id: UUID
    schedule_id: UUID
    schedule_name: str
    professional_name: str
    type_name: str
    modality: str
    starts_at: datetime
    ends_at: datetime
    status: str
    booked_online: bool


# The appointments the portal lists: the future ones and the past this many days, at most this many.
PORTAL_PAST_DAYS = 30
PORTAL_APPOINTMENTS = 50


# Online booking: at most this many by one patient in a day, and by everyone in one schedule in an hour.
PORTAL_BOOKINGS_PER_PATIENT_DAY = 3
PORTAL_BOOKINGS_PER_SCHEDULE_HOUR = 30


def _portal_patient(actor: Any, patient_id: object) -> Any:
    """A patient the external person acts for (the portal app's link), or ``NotFound``."""
    from applications.med_patients.service_api import PatientService

    pk = as_uuid(patient_id, field="patient_id")
    patients = PatientService().portal_patients(actor=actor, scope="act")
    found = next((item for item in patients if item.sysid == pk), None)
    if found is None:
        raise NotFound()
    return found


def _published_schedule(schedule_id: object, *, lock: bool = False) -> Schedule:
    """An active schedule published for online booking; any other answers like a missing one."""
    rows = Schedule.objects.filter(pk=as_uuid(schedule_id, field="schedule_id"), online_booking=True, is_active=True)
    found = (rows.select_for_update() if lock else rows).first()
    if found is None:
        raise NotFound()
    return found


def _published_kinds(actor: Any, schedule: Schedule) -> list[tuple[AppointmentType, int]]:
    """The kinds published for online booking that the schedule takes at a booked time, with the duration.

    A kind that requires a room is never offered: the portal does not choose rooms.
    """
    kinds = AppointmentType.objects.filter(
        practice_id=schedule.practice_id, online_booking=True, is_active=True, requires_room=False
    ).order_by("name", "sysid")
    result = []
    for kind in kinds:
        duration = _type_duration(actor, schedule, kind)
        if duration is not None:
            result.append((kind, duration))
    return result


def _published_kind(actor: Any, schedule: Schedule, type_id: object) -> tuple[AppointmentType, int]:
    pk = as_uuid(type_id, field="appointment_type_id")
    found = next((item for item in _published_kinds(actor, schedule) if item[0].pk == pk), None)
    if found is None:
        raise NotFound()
    return found


def _public_free(
    actor: Any, schedule: Schedule, kind: AppointmentType, duration: int, start_date: date, end_date: date
) -> list[tuple[datetime, datetime]]:
    """Free booked-time slots of the kind, from the schedule's notice to its online horizon."""
    from datetime import timedelta

    from django.utils import timezone as dj_timezone

    from .slots import typed_slots
    from .transitions import LIVE

    now = dj_timezone.now()
    earliest = now + timedelta(hours=schedule.online_min_notice_hours)
    horizon = min(schedule.online_horizon_days, schedule.booking_horizon_days)
    latest = now + timedelta(days=horizon)
    timezone = schedule.practice.timezone
    start, end = _day_window(start_date, end_date, timezone)
    taken = _taken(actor, schedule, start, end)
    if schedule.room_id is not None:
        # The room of the schedule, busy in any schedule.
        taken += list(
            Appointment.objects.filter(
                room_id=schedule.room_id, status__in=LIVE, starts_at__lt=end, ends_at__gt=start
            ).values_list("starts_at", "ends_at")
        )
    found = typed_slots(
        windows=_windows(actor, common.readable(actor, AvailabilityRule).filter(schedule=schedule)),
        taken=taken,
        start_date=start_date,
        end_date=end_date,
        slot_minutes=schedule.slot_minutes,
        duration_minutes=duration,
        timezone=timezone,
        now=earliest,
        horizon_days=horizon,
        appointment_type_id=kind.pk,
    )
    return [(begin, finish) for begin, finish, _kinds in found if begin >= earliest and finish <= latest]


def _book_online(
    actor: Any, sysid: UUID, patient_id: UUID, schedule_id: object, type_id: object, starts_at: datetime
) -> Appointment:
    """Book a published slot for a patient online (the portal or a conversation, #439), with the limits."""
    from datetime import timedelta
    from zoneinfo import ZoneInfo

    from django.utils import timezone as dj_timezone

    from skeleton.service_api.sequences import SequenceService

    from .registration import APPOINTMENT_SEQUENCE

    schedule = _published_schedule(schedule_id, lock=True)
    kind, duration = _published_kind(actor, schedule, type_id)
    now = dj_timezone.now()
    online = Appointment.objects.filter(booked_online=True)
    if (
        online.filter(patient_id=patient_id, created_at__gte=now - timedelta(days=1)).count()
        >= PORTAL_BOOKINGS_PER_PATIENT_DAY
        or online.filter(schedule=schedule, created_at__gte=now - timedelta(hours=1)).count()
        >= PORTAL_BOOKINGS_PER_SCHEDULE_HOUR
    ):
        raise Conflict("rate_limited", gettext("Muitas marcações em pouco tempo. Tente mais tarde."))
    day = starts_at.astimezone(ZoneInfo(schedule.practice.timezone)).date()
    ends_at = starts_at + timedelta(minutes=duration)
    if (starts_at, ends_at) not in _public_free(actor, schedule, kind, duration, day, day):
        raise Conflict("slot_unavailable", gettext("Este horário não está mais livre."))
    number = SequenceService().next_number(actor=actor, key=APPOINTMENT_SEQUENCE)
    row = Appointment(
        sysid=sysid,
        organization_id=schedule.organization_id,
        schedule=schedule,
        code=number.formatted,
        patient_id=patient_id,
        appointment_type=kind,
        professional_id=schedule.professional_id,
        room_id=schedule.room_id,
        starts_at=starts_at,
        ends_at=ends_at,
        billing_code=kind.billing_code,
        payment_kind=str(kind.payment_kind),
        modality=str(kind.modality),
        mode=Mode.BOOKED,
        duration_minutes=duration,
        booked_online=True,
    )
    row.save()
    _project(actor, row, schedule)
    _publish(actor, "booked", row)
    return row


def _portal_appointment(row: Appointment) -> PortalAppointment:
    professional = row.schedule.professional
    kind = row.appointment_type
    return PortalAppointment(
        row.pk,
        row.code,
        row.patient_id,
        row.schedule_id,
        row.schedule.name,
        professional.display_name if professional else "",
        "" if kind is None or kind.discreet else kind.name,
        str(row.modality),
        row.starts_at,
        row.ends_at,
        str(row.status),
        row.booked_online,
    )


def _payload(row: Appointment) -> tuple[tuple[str, str], ...]:
    return (
        ("code", row.code),
        ("schedule", str(row.schedule_id)),
        ("patient", str(row.patient_id)),
        ("appointment_type", str(row.appointment_type_id)),
        ("billing_code", row.billing_code),
        ("starts_at", as_utc(row.starts_at).isoformat()),
        ("ends_at", as_utc(row.ends_at).isoformat()),
        ("status", row.status),
        ("mode", str(row.mode)),
        ("modality", str(row.modality)),
    )


def _publish(actor: Any, suffix: str, row: Appointment) -> None:
    from skeleton.service_api.events import EventService

    data = _payload(row)
    if suffix == "confirmed":
        data += (("confirmed_via", row.confirmed_via),)
    elif suffix == "cancelled":
        # Version 2 (#297): why, by whom and, moved to another schedule, the new appointment.
        moved = str(row.rescheduled_to_id) if row.rescheduled_to_id else ""
        data += (("cancel_reason", row.cancel_reason), ("cancelled_via", row.cancelled_via), ("rescheduled_to", moved))
    EventService().publish(actor=actor, event_type=f"{APP_LABEL}.appointment_{suffix}", record_id=row.pk, data=data)


def _project_session(actor: Any, schedule: Schedule, starts_at: datetime) -> None:
    """The walk-in session that starts at ``starts_at`` in the schedule's calendar: how many, never who.

    One event for the session, counting its appointments that are not cancelled, so that it stays
    in the calendar while the patients are seen; with none left the event goes away.
    """
    from zoneinfo import ZoneInfo

    from . import calendar_bridge
    from .transitions import CANCELLED

    rows = Appointment.objects.filter(schedule=schedule, mode=WALK_IN, starts_at=starts_at).exclude(status=CANCELLED)
    ends_at = rows.values_list("ends_at", flat=True).first()
    local = starts_at.astimezone(ZoneInfo(schedule.practice.timezone))
    attendees = ()
    if schedule.professional_id is not None:
        user = Professional.objects.filter(pk=schedule.professional_id).values_list("user_id", flat=True).first()
        attendees = (user,) if user else ()
    calendar_bridge.put_session_event(
        actor,
        schedule_id=schedule.pk,
        calendar_id=schedule.calendar_id,
        day=local.date(),
        minute=local.hour * 60 + local.minute,
        count=rows.count() if ends_at is not None else 0,
        starts_at=starts_at,
        ends_at=ends_at,
        tzid=schedule.practice.timezone,
        attendee_user_ids=attendees,
    )


def _project(actor: Any, row: Appointment, schedule: Schedule) -> None:
    """The appointment in the schedule's calendar: kind and code only, never the patient.

    A walk-in appointment has no event of its own: its session has one.
    """
    from . import calendar_bridge

    if row.mode == WALK_IN:
        _project_session(actor, schedule, row.starts_at)
        return
    attendees = ()
    # In the portal the core leaves the attendees as they are: the event has none of its own.
    if row.professional_id is not None and not current_context().external:
        user = Professional.objects.filter(pk=row.professional_id).values_list("user_id", flat=True).first()
        attendees = (user,) if user else ()
    calendar_bridge.put_event(
        actor,
        source_key=str(row.pk),
        calendar_id=schedule.calendar_id,
        title=f"{row.appointment_type.name} · {row.code}",
        starts_at=row.starts_at,
        ends_at=row.ends_at,
        tzid=schedule.practice.timezone,
        attendee_user_ids=attendees,
        path=calendar_bridge.source_path(schedule.pk, row.pk),
    )


def _readable_patient(actor: Any, patient_id: object) -> Any:
    from applications.med_patients.service_api import PatientService

    summary = PatientService().summary(actor=actor, patient_id=as_uuid(patient_id, field="patient_id"))
    if summary.status != "active":
        raise Conflict("patient_inactive", gettext("O paciente não está ativo."))
    if summary.processing_restricted:
        raise Conflict("processing_restricted", gettext("O tratamento dos dados deste paciente está restrito."))
    return summary


# The warnings of a booking and of an arrival (#205): a likely mistake the person confirms. The service
# checks them only when the caller asks (``acknowledged`` given, the pages do); each is a Conflict with
# its code, and passes once the code is in ``acknowledged``.
FIT_IN_OVERLAP = "fit_in_overlap"
PAST_TIME = "past_time"
ARRIVED_ELSEWHERE = "arrived_elsewhere"
WARNINGS = (FIT_IN_OVERLAP, PAST_TIME, ARRIVED_ELSEWHERE)


def _check_acknowledged(value: object) -> frozenset[str] | None:
    if value is None:
        return None
    if isinstance(value, str) or not all(item in WARNINGS for item in value):  # type: ignore[union-attr]
        raise InvalidInput({"acknowledged": [gettext("Aviso desconhecido.")]})
    return frozenset(value)  # type: ignore[arg-type]


def _clock(moments: Any, timezone: str) -> str:
    """The hours of the instants on the practice's clock, as a warning says them ("08:00 e 08:30")."""
    from zoneinfo import ZoneInfo

    from django.utils.text import get_text_list

    zone = ZoneInfo(timezone)
    return str(get_text_list([f"{moment.astimezone(zone):%H:%M}" for moment in moments], gettext("e")))


def _warn_booking(
    schedule: Schedule, starts_at: datetime, ends_at: datetime, *, fit_in: bool, acknowledged: frozenset[str]
) -> None:
    """The warnings of a booking with a time, the first not acknowledged: a past time, then a fit-in over others.

    A fit-in over a live appointment with a time of the same schedule says the hours it crosses.
    """
    from django.utils import timezone as dj_timezone

    from .transitions import LIVE

    timezone = schedule.practice.timezone
    if PAST_TIME not in acknowledged and starts_at < dj_timezone.now():
        raise Conflict(
            PAST_TIME,
            gettext("O horário %(time)s já passou. Confira o dia e a hora antes de marcar.")
            % {"time": _clock([starts_at], timezone)},
        )
    if fit_in and FIT_IN_OVERLAP not in acknowledged:
        crossed = list(
            Appointment.objects.filter(
                schedule=schedule, mode=BOOKED, status__in=LIVE, starts_at__lt=ends_at, ends_at__gt=starts_at
            )
            .order_by("starts_at")
            .values_list("starts_at", flat=True)[:10]
        )
        if crossed:
            raise Conflict(
                FIT_IN_OVERLAP,
                ngettext(
                    "O encaixe fica por cima da consulta das %(times)s.",
                    "O encaixe fica por cima das consultas das %(times)s.",
                    len(crossed),
                )
                % {"times": _clock(crossed, timezone)},
            )


def _coverages_on(actor: Any, patient_id: UUID, day: date) -> tuple[Any, ...]:
    """The patient's health plan cards valid on ``day``, read by ``PatientService`` (#207)."""
    from applications.med_patients.service_api import PatientService

    from .services import valid_coverages

    return valid_coverages(PatientService().coverages(actor=actor, patient_id=patient_id), day)


def _book(
    actor: Any,
    *,
    schedule_id: object,
    patient_id: object,
    appointment_type_id: object,
    starts_at: object,
    duration_minutes: object,
    fit_in: object,
    notes: object,
    payment_kind: object,
    room_id: object,
    idempotency_key: object,
    rescheduled_from: Appointment | None = None,
    mode: object = "booked",
    modality: object = None,
    acknowledged: object = None,
    coverage_id: object = None,
    coverage_checked: bool = False,
) -> Appointment:
    """Book an appointment (the body of ``SchedulingService.book``, shared with a reschedule).

    ``acknowledged`` turns the warnings on (``_warn_booking``); ``None`` books without them.
    """
    from datetime import timedelta

    acknowledged = _check_acknowledged(acknowledged)

    from skeleton.access.policies import require_parent_action
    from skeleton.service_api.sequences import SequenceService

    from .registration import APPOINTMENT_SEQUENCE

    key = common.key(idempotency_key)
    starts_at = _aware(starts_at, "starts_at")
    mode = _check_mode(mode)
    if payment_kind is not None and payment_kind not in PaymentKind.values:
        raise InvalidInput({"payment_kind": [gettext("Forma de pagamento desconhecida.")]})
    if modality is not None and modality not in Modality.values:
        raise InvalidInput({"modality": [gettext("Modalidade desconhecida.")]})
    if len(str(notes)) > 2000:
        raise InvalidInput({"notes": [gettext("Use até 2.000 caracteres.")]})
    if duration_minutes is not None and (type(duration_minutes) is not int or not 5 <= duration_minutes <= 480):
        raise InvalidInput({"duration_minutes": [gettext("Use de 5 a 480 minutos.")]})
    sysid = common.deterministic_id("appointment", actor, key)
    existing = Appointment.objects.filter(pk=sysid).first()
    if existing is not None:
        return existing
    schedule = _schedule(actor, schedule_id, write=True, lock=True)
    require_parent_action(Appointment, schedule, user=actor, action="create")
    patient = _readable_patient(actor, patient_id)
    kind = common.row(actor, AppointmentType, appointment_type_id, field="appointment_type_id", write=False)
    own_duration = _type_duration(actor, schedule, kind, mode=mode)
    if own_duration is None:
        raise _type_not_taken(mode)
    room = common.row(actor, Room, room_id, field="room_id", write=False) if room_id is not None else schedule.room
    if kind.requires_room and room is None:
        raise InvalidInput({"room_id": [gettext("Este tipo de atendimento exige uma sala.")]})
    planned = duration_minutes or own_duration
    coverage = None
    if coverage_id is not None:
        # The card of this patient, valid on the day (#207), read by the patients app; a move keeps its own.
        coverage = as_uuid(coverage_id, field="coverage_id")
        if not coverage_checked:
            from zoneinfo import ZoneInfo

            day = starts_at.astimezone(ZoneInfo(schedule.practice.timezone)).date()
            if coverage not in {item.sysid for item in _coverages_on(actor, patient.sysid, day)}:
                raise InvalidInput(
                    {"coverage_id": [gettext("Escolha um convênio do paciente válido no dia da consulta.")]}
                )
        payment_kind = PaymentKind.INSURANCE
    if mode == WALK_IN:
        # No time of its own: the appointment takes the bounds of the walk-in period that holds the instant.
        period = _session_for(actor, schedule, starts_at)
        _check_session(actor, schedule, kind, period, planned, fit_in=bool(fit_in), room=room)
        starts_at, ends_at = period.starts_at, period.ends_at
    else:
        ends_at = starts_at + timedelta(minutes=planned)
        _check_interval(actor, schedule, kind, starts_at, ends_at, fit_in=bool(fit_in), room=room)
        if acknowledged is not None:
            _warn_booking(schedule, starts_at, ends_at, fit_in=bool(fit_in), acknowledged=acknowledged)
    number = SequenceService().next_number(actor=actor, key=APPOINTMENT_SEQUENCE)
    row = Appointment(
        sysid=sysid,
        organization_id=schedule.organization_id,
        schedule=schedule,
        code=number.formatted,
        patient_id=patient.sysid,
        appointment_type=kind,
        professional_id=schedule.professional_id,
        room=room,
        starts_at=starts_at,
        ends_at=ends_at,
        is_fit_in=bool(fit_in),
        billing_code=kind.billing_code,
        payment_kind=str(kind.payment_kind if payment_kind is None else payment_kind),
        notes=str(notes).strip(),
        rescheduled_from=rescheduled_from,
        mode=mode,
        duration_minutes=planned,
        modality=str(kind.modality if modality is None else modality),
        coverage_id=coverage,
    )
    row.save()
    _project(actor, row, schedule)
    _publish(actor, "booked", row)
    return row


def _moves(row: Appointment) -> Any:
    return AppointmentMove.objects.filter(appointment=row).order_by("moved_at", "sysid")


def _record_move(
    row: Appointment, schedule_id: UUID, starts_at: datetime, ends_at: datetime, mode: str, moved_at: datetime
) -> None:
    """A line of the history of the appointment: where and when it was, and when it left (#206)."""
    AppointmentMove(
        organization_id=row.organization_id,
        appointment=row,
        from_schedule_id=schedule_id,
        from_starts_at=starts_at,
        from_ends_at=ends_at,
        from_mode=mode,
        moved_at=moved_at,
    ).save()


def _check_interval(
    actor: Any,
    schedule: Schedule,
    kind: AppointmentType,
    starts_at: datetime,
    ends_at: datetime,
    *,
    fit_in: bool,
    room: Room | None,
    ignore: UUID | None = None,
) -> None:
    """The rules of a booking with a time: in the grid of booked time and free (unless a fit-in), never over a block.

    A time inside a walk-in period is refused as ``mode_mismatch``: there the booking has no time.
    """
    from . import plan
    from .slots import fits_grid
    from .transitions import LIVE

    if _blocked(actor, schedule, starts_at, ends_at):
        raise Conflict("slot_unavailable", gettext("O horário está bloqueado."))
    if not fit_in:
        windows = _schedule_windows(actor, schedule)
        timezone = schedule.practice.timezone
        if not fits_grid(windows, starts_at, ends_at, timezone=timezone, appointment_type_id=kind.pk):
            periods = plan.periods_on(windows, plan.local_day(starts_at, timezone), timezone)
            if any(
                period.mode == WALK_IN and period.starts_at < ends_at and starts_at < period.ends_at
                for period in periods
            ):
                raise Conflict(
                    "mode_mismatch",
                    gettext("Este período atende por ordem de chegada: marque sem hora, ou como encaixe."),
                )
            raise Conflict("slot_unavailable", gettext("O horário está fora da grade da agenda."))
        live = Appointment.objects.filter(
            schedule=schedule, status__in=LIVE, starts_at__lt=ends_at, ends_at__gt=starts_at
        )
        if ignore is not None:
            live = live.exclude(pk=ignore)
        if live.exists():
            raise Conflict("slot_unavailable", gettext("Já existe consulta neste horário."))
    if room is not None:
        # The walk-in appointments of this schedule share their period: they take the room as one.
        busy_room = Appointment.objects.filter(
            room=room, status__in=LIVE, starts_at__lt=ends_at, ends_at__gt=starts_at
        ).exclude(schedule=schedule, mode=WALK_IN)
        if ignore is not None:
            busy_room = busy_room.exclude(pk=ignore)
        if busy_room.exists():
            raise Conflict("room_unavailable", gettext("A sala já está ocupada neste horário."))
        if _room_blocked(room, starts_at, ends_at):
            raise Conflict("room_unavailable", gettext("A sala ou o equipamento está bloqueado neste horário."))


def _type_not_taken(mode: str) -> Conflict:
    if mode == WALK_IN:
        return Conflict(
            "type_not_allowed", gettext("Esta agenda não atende este tipo de atendimento por ordem de chegada.")
        )
    return Conflict("type_not_allowed", gettext("Esta agenda não atende este tipo de atendimento."))


# The shortest appointment: a session with less room than this is full.
MIN_DURATION = 5


def _session_for(actor: Any, schedule: Schedule, moment: datetime) -> Any:
    """The walk-in period of the schedule that holds the instant (``plan.Period``)."""
    from . import plan

    timezone = schedule.practice.timezone
    periods = plan.periods_on(_schedule_windows(actor, schedule), plan.local_day(moment, timezone), timezone)
    found = plan.period_at(periods, moment, WALK_IN)
    if found is None:
        if plan.period_at(periods, moment) is not None:
            raise Conflict("mode_mismatch", gettext("Este período atende com hora marcada: escolha um horário."))
        raise Conflict("slot_unavailable", gettext("Não há período de ordem de chegada neste horário."))
    return found


def _check_session(
    actor: Any,
    schedule: Schedule,
    kind: AppointmentType,
    period: Any,
    planned: int,
    *,
    fit_in: bool,
    room: Room | None,
    ignore: UUID | None = None,
) -> None:
    """The rules of a walk-in booking: a period some block leaves open, of the kind and with room (unless a fit-in).

    The room of the session is its capacity, or its open minutes against the planned durations.
    The appointments of the session share the interval, so they never dispute the schedule's room
    with each other, only with other schedules.
    """
    from . import plan
    from .transitions import CANCELLED, LIVE

    blocked = _blocked(actor, schedule, period.starts_at, period.ends_at)
    if plan.open_minutes(period, blocked) <= 0:
        raise Conflict("slot_unavailable", gettext("O período está bloqueado."))
    if not fit_in:
        if period.kinds and kind.pk not in period.kinds:
            raise Conflict("type_not_allowed", gettext("Este período não atende este tipo de atendimento."))
        rows = Appointment.objects.filter(
            schedule=schedule, mode=WALK_IN, starts_at=period.starts_at, is_fit_in=False
        ).exclude(status=CANCELLED)
        if ignore is not None:
            rows = rows.exclude(pk=ignore)
        taken = [_planned(row) for row in rows.only("duration_minutes", "starts_at", "ends_at")]
        if plan.is_full(period, taken, planned, blocked=blocked):
            raise Conflict("session_full", gettext("O período de ordem de chegada está lotado."))
    if room is not None:
        busy_room = Appointment.objects.filter(
            room=room, status__in=LIVE, starts_at__lt=period.ends_at, ends_at__gt=period.starts_at
        ).exclude(schedule=schedule)
        if busy_room.exists():
            raise Conflict("room_unavailable", gettext("A sala já está ocupada neste horário."))
        if _room_blocked(room, period.starts_at, period.ends_at):
            raise Conflict("room_unavailable", gettext("A sala ou o equipamento está bloqueado neste horário."))


def _locked(actor: Any, appointment_id: object, expected_revision: object) -> tuple[Schedule, Appointment]:
    """The schedule and then the appointment, locked in the order every operation uses, with CAS."""
    # Read without a lock only to learn the schedule, which never changes.
    seen = _appointment(actor, appointment_id, write=True)
    schedule = _schedule(actor, seen.schedule_id, write=True, lock=True)
    row = _appointment(actor, appointment_id, write=True, lock=True)
    common.check_revision(row, expected_revision)
    return schedule, row


def _agenda_days(actor: Any, first: date, last: date, schedule_ids: tuple[UUID, ...] | None) -> tuple[DayAgenda, ...]:
    """The agendas of each local day between ``first`` and ``last``, read in batch (#309).

    Schedules, appointments, windows with their kinds, blocks and the busy times of the
    professionals are read once for the whole interval; each day and schedule is then computed in
    memory, so the number of queries grows with neither.
    """
    from datetime import timedelta
    from zoneinfo import ZoneInfo

    from django.utils import timezone as dj_timezone

    from skeleton.access.policies import authorized_queryset

    from . import calendar_bridge, plan
    from .slots import candidate_starts, covered, typed_slots, windows_of
    from .transitions import CANCELLED, LIVE

    schedules = authorized_queryset(Schedule, user=actor, action="read").filter(is_active=True)
    if schedule_ids is not None:
        if not isinstance(schedule_ids, tuple) or len(schedule_ids) > 20:
            raise InvalidInput({"schedule_ids": [gettext("Informe até 20 agendas.")]})
        schedules = schedules.filter(pk__in=[as_uuid(value, field="schedule_ids") for value in schedule_ids])
    schedules = list(schedules.select_related("practice", "professional").order_by("name", "sysid")[:20])
    if not schedules:
        return ()
    timezone = schedules[0].practice.timezone
    start, end = _day_window(first, last, timezone)
    ids = [schedule.pk for schedule in schedules]
    appointments: dict[UUID, list[Appointment]] = {pk: [] for pk in ids}
    for row in (
        authorized_queryset(Appointment, user=actor, action="read")
        .filter(schedule_id__in=ids, starts_at__lt=end, ends_at__gt=start)
        .order_by("starts_at", "sysid")
    ):
        appointments[row.schedule_id].append(row)
    rules: dict[UUID, list[AvailabilityRule]] = {pk: [] for pk in ids}
    for rule in authorized_queryset(AvailabilityRule, user=actor, action="read").filter(schedule_id__in=ids):
        rules[rule.schedule_id].append(rule)
    # The kinds of every window of the schedules in one query, whatever the number of windows.
    rule_kinds = _rule_kinds(actor, [rule for found in rules.values() for rule in found])
    blocks: dict[UUID, list[ScheduleBlock]] = {pk: [] for pk in ids}
    for block in (
        authorized_queryset(ScheduleBlock, user=actor, action="read")
        .filter(schedule_id__in=ids, starts_at__lt=end, ends_at__gt=start)
        .order_by("starts_at", "sysid")
    ):
        blocks[block.schedule_id].append(block)
    people = tuple({s.professional.user_id for s in schedules if s.professional_id and s.professional.user_id})
    busy: dict[UUID, list[tuple[datetime, datetime]]] = {}
    for item in calendar_bridge.busy_of_people(actor, user_ids=people, start=start, end=end):
        busy.setdefault(item.user_id, []).append((item.starts_at, item.ends_at))
    writable = _writable_schedule_ids(actor)
    windows = {schedule.pk: windows_of(rules[schedule.pk], rule_kinds) for schedule in schedules}
    now = dj_timezone.now()
    result = []
    day = first
    while day <= last:
        day_start, day_end = _day_window(day, day, timezone)
        agendas = []
        for schedule in schedules:
            zone = schedule.practice.timezone
            rows = [row for row in appointments[schedule.pk] if row.starts_at < day_end and row.ends_at > day_start]
            day_blocks = [
                block for block in blocks[schedule.pk] if block.starts_at < day_end and block.ends_at > day_start
            ]
            blocked = [(block.starts_at, block.ends_at) for block in day_blocks]
            live = [(row.starts_at, row.ends_at) for row in rows if row.status in LIVE]
            person = schedule.professional.user_id if schedule.professional_id else None
            person_busy = [
                (begin, finish) for begin, finish in busy.get(person, []) if begin < day_end and finish > day_start
            ]
            free = typed_slots(
                windows=windows[schedule.pk],
                taken=blocked + live + person_busy,
                start_date=day,
                end_date=day,
                slot_minutes=schedule.slot_minutes,
                duration_minutes=schedule.slot_minutes,
                timezone=zone,
                now=now,
                horizon_days=schedule.booking_horizon_days,
                any_type=True,
            )
            grid = candidate_starts(
                windows[schedule.pk],
                day,
                zone=ZoneInfo(zone),
                slot_minutes=schedule.slot_minutes,
                duration_minutes=schedule.slot_minutes,
                any_type=True,
            )
            timed = [(row.starts_at, row.ends_at) for row in rows if row.status in LIVE and row.mode == BOOKED]
            taken = covered(grid, slot_minutes=schedule.slot_minutes, appointments=timed)
            periods = plan.periods_on(windows[schedule.pk], day, zone)
            counted = [row for row in rows if not row.is_fit_in and row.status != CANCELLED]
            agendas.append(
                DayAgenda(
                    schedule_info(schedule, writable=schedule.pk in writable),
                    tuple(appointment_info(row) for row in rows),
                    tuple(
                        Slot(slot_start, slot_end, schedule.pk, tuple(sorted(kinds, key=str)))
                        for slot_start, slot_end, kinds in free
                    ),
                    _sessions(schedule.pk, day, periods, rows, blocked),
                    tuple(Slot(slot_start, slot_end, schedule.pk) for slot_start, slot_end in taken),
                    _period_plans(schedule.pk, day, periods, counted, blocked),
                    tuple(block_info(block) for block in day_blocks[:500]),
                    day,
                )
            )
        result += agendas
        day += timedelta(days=1)
    return tuple(result)


def _period_plans(
    schedule_id: UUID, day: date, periods: Any, rows: list[Appointment], blocked: list[tuple[datetime, datetime]]
) -> tuple[PeriodPlan, ...]:
    """The periods of a schedule on one day with what each holds; ``rows`` are its appointments that count
    (not cancelled nor a fit-in), read already."""
    from . import plan

    result = []
    for period in periods:
        if period.mode == WALK_IN:
            planned = [_planned(row) for row in rows if row.mode == WALK_IN and row.starts_at == period.starts_at]
        else:
            planned = [
                _planned(row)
                for row in rows
                if row.mode != WALK_IN and period.starts_at <= row.starts_at < period.ends_at
            ]
        result.append(
            PeriodPlan(
                schedule_id,
                day,
                period.start_minute,
                period.end_minute,
                as_utc(period.starts_at),
                as_utc(period.ends_at),
                period.mode,
                period.capacity,
                tuple(sorted(period.kinds, key=str)),
                len(planned),
                sum(planned),
                plan.open_minutes(period, blocked),
                period.mode == WALK_IN and plan.is_full(period, planned, MIN_DURATION, blocked=blocked),
                period.is_exception,
            )
        )
    return tuple(result)


def _sessions(
    schedule_id: UUID, day: date, periods: Any, rows: Any, blocked: list[tuple[datetime, datetime]]
) -> tuple[QueueSession, ...]:
    """The walk-in sessions of a schedule on a day, from its periods and the appointments already read.

    A session whose period left the grid since still shows, by the bounds its appointments keep.
    """
    from . import plan, queue
    from .transitions import ARRIVED, CANCELLED, COMPLETED, CONFIRMED, IN_PROGRESS, NO_SHOW, SCHEDULED

    booked: dict[datetime, list[Appointment]] = {}
    for row in rows:
        if row.mode == WALK_IN:
            booked.setdefault(row.starts_at, []).append(row)
    bounds = {period.starts_at: period for period in periods if period.mode == WALK_IN}
    for start, found in booked.items():
        bounds.setdefault(start, plan.Period(day, 0, 0, start, found[0].ends_at, WALK_IN))

    def entry(row: Appointment, position: int | None = None) -> QueueEntry:
        return QueueEntry(
            appointment_info(row), as_utc(row.arrived_at) if row.arrived_at else None, row.is_priority, position
        )

    result = []
    for start in sorted(bounds):
        period = bounds[start]
        found = sorted(booked.get(start, []), key=lambda row: (row.code, str(row.pk)))  # The order they were booked.
        counted = [_planned(row) for row in found if row.status != CANCELLED and not row.is_fit_in]
        waiting = queue.call_order(row for row in found if row.status == ARRIVED)
        result.append(
            QueueSession(
                schedule_id,
                day,
                as_utc(period.starts_at),
                as_utc(period.ends_at),
                period.capacity,
                len(counted),
                sum(counted),
                plan.open_minutes(period, blocked),
                plan.is_full(period, counted, MIN_DURATION, blocked=blocked),
                tuple(entry(row, position) for position, row in enumerate(waiting, start=1)),
                tuple(entry(row) for row in found if row.status in (SCHEDULED, CONFIRMED)),
                tuple(entry(row) for row in found if row.status == IN_PROGRESS),
                tuple(entry(row) for row in found if row.status in (COMPLETED, NO_SHOW)),
            )
        )
    return tuple(result)


def _transition(
    actor: Any, appointment_id: object, expected_revision: object, action: str, *, extra: Any = None
) -> Appointment:
    """Apply one transition of ``transitions.py`` with CAS, stamp its time and publish its event.

    ``extra(schedule, row)`` gives more values to save with the state; it runs once the transition
    is known to be allowed, with the schedule locked before the appointment.
    """
    from django.utils import timezone

    from . import transitions

    schedule = None
    if extra is None:
        row = _appointment(actor, appointment_id, write=True, lock=True)
        common.check_revision(row, expected_revision)
    else:
        schedule, row = _locked(actor, appointment_id, expected_revision)
    try:
        state = transitions.target(action, row.status)
    except transitions.InvalidTransition:
        raise Conflict("invalid_transition", gettext("Esta mudança de situação não é permitida agora.")) from None
    now = timezone.now()
    if action == "mark_no_show":
        if row.mode == WALK_IN and now < row.ends_at:
            raise Conflict("invalid_transition", gettext("Só é possível marcar falta depois do fim do período."))
        if now < row.starts_at:
            raise Conflict("invalid_transition", gettext("Só é possível marcar falta depois do horário da consulta."))
    values: dict[str, Any] = {"status": state}
    stamp = transitions.STAMP_OF.get(action)
    if stamp is not None:
        values[stamp] = now
    if action == "confirm":
        # Who confirmed, with the time (#205): the appointment page shows both; the patient by link (#296).
        values["confirmed_by_id"] = actor.pk
        values["confirmed_via"] = Appointment.Via.STAFF
    if extra is not None:
        values.update(extra(schedule, row))
    common.apply_changes(row, values)
    _publish(actor, transitions.EVENT_OF[action], row)
    return row


def _check_arrival_day(actor: Any, schedule: Schedule, row: Appointment, acknowledged: frozenset[str] | None) -> None:
    """The arrival is of the day of the appointment, and (when warned) of a patient not arrived elsewhere (#205)."""
    from zoneinfo import ZoneInfo

    from django.utils import timezone as dj_timezone

    from skeleton.access.policies import authorized_queryset

    from .transitions import ARRIVED

    timezone = schedule.practice.timezone
    zone = ZoneInfo(timezone)
    today = dj_timezone.now().astimezone(zone).date()
    if row.starts_at.astimezone(zone).date() != today:
        raise Conflict("not_today", gettext("A chegada só é registrada no dia da consulta."))
    if acknowledged is None or ARRIVED_ELSEWHERE in acknowledged:
        return
    start, end = _day_window(today, today, timezone)
    other = (
        authorized_queryset(Appointment, user=actor, action="read")
        .filter(patient_id=row.patient_id, status=ARRIVED, starts_at__lt=end, ends_at__gt=start)
        .exclude(pk=row.pk)
        .select_related("schedule")
        .order_by("starts_at")
        .first()
    )
    if other is not None:
        raise Conflict(
            ARRIVED_ELSEWHERE,
            gettext("O paciente já está como “chegou” na consulta das %(time)s, na agenda %(schedule)s.")
            % {"time": _clock([other.starts_at], timezone), "schedule": other.schedule.name},
        )


def _notify_arrival(actor: Any, row: Appointment) -> None:
    from zoneinfo import ZoneInfo

    from skeleton.service_api.notifications import NotificationService, Recipients

    from .registration import ARRIVAL_NOTIFICATION

    if row.professional_id is None:
        return
    person = Professional.objects.filter(pk=row.professional_id).values_list("user_id", flat=True).first()
    if person is None:
        return
    # The hour on the practice's clock (#208, #217): the text says it as the pages do.
    timezone = Schedule.objects.filter(pk=row.schedule_id).values_list("practice__timezone", flat=True).first()
    hour = row.starts_at.astimezone(ZoneInfo(timezone or "UTC")).strftime("%H:%M")
    NotificationService().notify(
        actor=actor,
        type_code=ARRIVAL_NOTIFICATION,
        recipients=Recipients(users=(person,)),
        payload=(
            ("code", row.code),
            ("starts_at", as_utc(row.starts_at).isoformat()),
            ("time", hour),
            ("status", str(Appointment.Status(row.status).label)),
        ),
        target_table_key="med_scheduling.appointment",
        target_id=row.pk,
        dedupe_key=f"arrived:{row.pk}",
    )


# How long after the arrival the reception may take it back ("Desfazer chegada").
CHECK_IN_UNDO_MINUTES = 10

PERIODS = {"morning": (0, 12 * 60), "afternoon": (12 * 60, 18 * 60), "evening": (18 * 60, 24 * 60), "any": (0, 24 * 60)}


def _priority_first() -> Any:
    """High priority first: an explicit order (the codes do not sort by importance)."""
    from django.db.models import Case, IntegerField, Value, When

    return Case(When(priority="high", then=Value(0)), default=Value(1), output_field=IntegerField())


def _put_rules(
    actor: Any,
    schedule: Schedule,
    wanted: list[tuple[AvailabilityRuleInput, frozenset[UUID]]],
    rows: Any,
    on_date: date | None = None,
) -> None:
    """Make ``rows`` (the weekly grid of a schedule, or the exception of ``on_date``) be the windows ``wanted``.

    A window that stays (same weekday, minutes and validity) keeps its row and only what changed
    in it is written; the others are created, and the rows no window wants are deleted, their
    kinds first.
    """
    from skeleton.access.policies import authorized_queryset

    existing: dict[Any, AvailabilityRule] = {}
    leaving: list[AvailabilityRule] = []
    for row in rows:
        # Two live rows of the same window should not exist; if they do, one stays.
        if _shape(row) in existing:
            leaving.append(row)
        else:
            existing[_shape(row)] = row
    links: dict[UUID, dict[UUID, AvailabilityRuleType]] = {}
    for link in authorized_queryset(AvailabilityRuleType, user=actor, action="delete").filter(
        rule_id__in=[row.pk for row in (*existing.values(), *leaving)]
    ):
        links.setdefault(link.rule_id, {})[link.appointment_type_id] = link
    types = _schedule_types(actor, schedule)
    taken = {
        BOOKED: {item.appointment_type_id for item in types if item.allow_booked},
        WALK_IN: {item.appointment_type_id for item in types if item.allow_walk_in},
    }

    def refuse_unknown(kinds: frozenset[UUID], mode: str) -> None:
        if kinds - taken[mode]:
            raise InvalidInput(
                {
                    "appointment_type_ids": [
                        gettext(
                            "O período lista um tipo de atendimento desconhecido, inativo ou que a agenda"
                            " não atende neste modo."
                        )
                    ]
                }
            )

    for rule, kinds in wanted:
        row = existing.pop(_shape(rule), None)
        current: dict[UUID, AvailabilityRuleType] = {}
        if row is None:
            refuse_unknown(kinds, rule.mode)
            row = AvailabilityRule(
                organization_id=schedule.organization_id,
                schedule=schedule,
                weekday=rule.weekday,
                start_minute=rule.start_minute,
                end_minute=rule.end_minute,
                valid_from=rule.valid_from,
                valid_until=rule.valid_until,
                mode=rule.mode,
                capacity=rule.capacity,
                on_date=on_date,
            )
            row.save()
        else:
            current = links.get(row.pk, {})
            had = frozenset(_kinds_of_rule(row, current))
            same_mode = row.mode == rule.mode
            if had == kinds and same_mode and row.capacity == rule.capacity:
                continue
            # While the mode stays only what comes in is checked: a kind the window already had
            # may have left the schedule since.
            refuse_unknown(kinds - had if same_mode else kinds, rule.mode)
            # The single kind of an older row moves to the link rows with the others.
            common.apply_changes(row, {"mode": rule.mode, "capacity": rule.capacity, "appointment_type_id": None})
        for type_id, link in current.items():
            if type_id not in kinds:
                link.delete()
        for type_id in sorted(kinds - set(current), key=str):
            AvailabilityRuleType(organization_id=schedule.organization_id, rule=row, appointment_type_id=type_id).save()
    for row in (*existing.values(), *leaving):
        # The links first: the way from a link to the schedule goes through a live window.
        for link in links.get(row.pk, {}).values():
            link.delete()
        row.delete()


MAX_DAY_WINDOWS = 20


def _exception_windows(actor: Any, schedule: Schedule, day: date) -> list[AvailabilityRuleInfo]:
    """The periods of the exception of a day, by start."""
    from skeleton.access.policies import authorized_queryset

    rows = list(
        authorized_queryset(AvailabilityRule, user=actor, action="read")
        .filter(schedule=schedule, on_date=day)
        .order_by("start_minute", "sysid")
    )
    kinds = _rule_kinds(actor, rows)
    return [rule_info(row, kinds.get(row.pk, ())) for row in rows]


# The moves a change of plan makes once the owner confirms them (``plan.TO_WALK_IN``, ``plan.TO_SESSION``).
MOVES = ("to_walk_in", "to_session")


def _check_day(schedule: Schedule, day: object, *, past: bool = False) -> date:
    """A local day of the practice; one already over is refused unless ``past`` takes it."""
    from django.utils import timezone as dj_timezone

    from . import plan

    if type(day) is not date:
        raise InvalidInput({"date": [gettext("Informe uma data.")]})
    if not past and day < plan.local_day(dj_timezone.now(), schedule.practice.timezone):
        raise InvalidInput({"date": [gettext("Este dia já passou.")]})
    return day


def _check_day_windows(windows: object, day: date) -> list[tuple[AvailabilityRuleInput, frozenset[UUID]]]:
    """The periods asked for a day, as windows of that day only: at least one, well formed, not overlapping."""
    if (
        not isinstance(windows, tuple)
        or not 1 <= len(windows) <= MAX_DAY_WINDOWS
        or not all(isinstance(window, DayWindowInput) for window in windows)
    ):
        raise InvalidInput(
            {"windows": [gettext("Informe de 1 a 20 períodos (DayWindowInput). Para fechar o dia, use um bloqueio.")]}
        )
    asked = tuple(
        AvailabilityRuleInput(
            day.weekday(),
            window.start_minute,
            window.end_minute,
            day,
            day,
            None,
            window.appointment_type_ids,
            window.mode,
            window.capacity,
        )
        for window in windows
    )
    try:
        return _check_rules(asked)
    except InvalidInput as error:
        if "rules" in error.errors:
            raise InvalidInput({"windows": [gettext("Dois períodos do dia se sobrepõem.")]}) from None
        raise


def _day_windows(wanted: list[tuple[AvailabilityRuleInput, frozenset[UUID]]], day: date | None) -> list[Any]:
    """The windows asked for as the pure functions take them; of the exception of ``day`` when given."""
    from .slots import Window

    return [
        Window(
            rule.weekday,
            rule.start_minute,
            rule.end_minute,
            rule.valid_from,
            rule.valid_until,
            None,
            kinds,
            rule.mode,
            rule.capacity,
            day,
        )
        for rule, kinds in wanted
    ]


def _plan_rows(queryset: Any, schedule: Schedule, since: datetime, until: datetime | None = None) -> list[Appointment]:
    """The appointments a change of plan looks at, among those that start from ``since`` (before ``until``).

    They are the ones that still follow the grid (scheduled, confirmed or arrived) and whoever
    holds an arrival number, whose session must stay as it is. A fit-in with a time never
    followed the grid, and an appointment with a time being attended or over is not touched.
    """
    from django.db.models import Q

    from .transitions import ARRIVED, CANCELLED, CONFIRMED, SCHEDULED

    rows = queryset.filter(schedule=schedule, starts_at__gte=since)
    if until is not None:
        rows = rows.filter(starts_at__lt=until)
    rows = (
        rows.filter(Q(status__in=(SCHEDULED, CONFIRMED, ARRIVED)) | Q(mode=WALK_IN, arrival_number__isnull=False))
        .exclude(status=CANCELLED)
        .exclude(mode=BOOKED, is_fit_in=True)
    )
    return list(rows.order_by("starts_at", "code", "sysid"))


def _plan_changes(
    schedule: Schedule, rows: list[Appointment], current: list[Any], wanted: list[Any]
) -> list[tuple[Appointment, str, Any]]:
    """What the windows ``wanted`` do to ``rows`` that the ``current`` ones do not: ``(row, reason, period)``.

    An appointment the current plan already fails to hold for the same reason is not a change.
    """
    from . import plan
    from .transitions import ARRIVED

    timezone = schedule.practice.timezone
    by_day: dict[date, list[Appointment]] = {}
    for row in rows:
        by_day.setdefault(plan.local_day(row.starts_at, timezone), []).append(row)
    found = []
    for day in sorted(by_day):
        known = {row.pk: row for row in by_day[day]}
        bookings = [
            plan.Booking(
                row.pk,
                str(row.mode),
                row.starts_at,
                row.ends_at,
                row.status == ARRIVED or row.arrival_number is not None,
            )
            for row in by_day[day]
        ]
        already = {
            (booking.key, reason)
            for booking, reason, _period in plan.conflicts(plan.periods_on(current, day, timezone), bookings)
        }
        for booking, reason, period in plan.conflicts(plan.periods_on(wanted, day, timezone), bookings):
            if (booking.key, reason) not in already:
                found.append((known[booking.key], reason, period))
    return found


def _plan_conflicts(
    actor: Any, schedule: Schedule, changes: list[tuple[Appointment, str, Any]], rows: list[Appointment]
) -> tuple[PlanConflict, ...]:
    """The changes as the confirmation shows them, with what a move ignores: the room of the session and its kinds."""
    from . import plan

    moving = {row.pk for row, reason, _period in changes if reason in MOVES}
    over: dict[datetime, bool] = {}
    result = []
    for row, reason, period in changes:
        crowded = unlisted = False
        if reason in MOVES:
            unlisted = bool(period.kinds) and row.appointment_type_id not in period.kinds
            if period.starts_at not in over:
                planned = [
                    _planned(other)
                    for other in rows
                    if other.mode == WALK_IN
                    and other.pk not in moving
                    and not other.is_fit_in
                    and (other.starts_at, other.ends_at) == (period.starts_at, period.ends_at)
                ]
                planned += [
                    _planned(other)
                    for other, why, target in changes
                    if why in MOVES and target.starts_at == period.starts_at and not other.is_fit_in
                ]
                if period.capacity is not None:
                    over[period.starts_at] = len(planned) > period.capacity
                else:
                    blocked = _blocked(actor, schedule, period.starts_at, period.ends_at)
                    over[period.starts_at] = sum(planned) > plan.open_minutes(period, blocked)
            crowded = over[period.starts_at] and not row.is_fit_in
        result.append(
            PlanConflict(
                appointment_info(row),
                reason,
                reason in plan.BLOCKING,
                as_utc(period.starts_at) if period is not None else None,
                as_utc(period.ends_at) if period is not None else None,
                crowded,
                unlisted,
            )
        )
    return tuple(result)


def _replan_day(
    actor: Any,
    schedule: Schedule,
    day: date,
    wanted: list[Any],
    convert_existing: object,
    expected_affected: object,
) -> list[tuple[Appointment, Any]]:
    """Check what the windows ``wanted`` for ``day`` do to its appointments; the moves to make come back.

    The schedule is locked, so nobody books meanwhile; the rows are locked after it. The list the
    owner confirmed (``expected_affected``) has to be the one found now: booking an appointment
    does not change the revision of the schedule, so the CAS alone does not protect it.
    """
    from . import plan

    convert = _check_flag(convert_existing, "convert_existing")
    start, end = _day_window(day, day, schedule.practice.timezone)
    rows = _plan_rows(Appointment.objects.select_for_update(), schedule, start, end)
    changes = _plan_changes(schedule, rows, _schedule_windows(actor, schedule), wanted)
    if any(reason in plan.BLOCKING for _row, reason, _period in changes):
        raise Conflict(
            "plan_conflicts",
            gettext("Há consultas neste dia que a mudança não comporta. Remarque-as ou ajuste os períodos."),
        )
    moves = [(row, period) for row, _reason, period in changes]
    if not convert:
        if moves:
            raise Conflict(
                "plan_conflicts",
                gettext("A mudança leva consultas já marcadas para a ordem de chegada. Confira a lista e confirme."),
            )
        return []
    if not isinstance(expected_affected, tuple):
        raise InvalidInput({"expected_affected": [gettext("Informe as consultas conferidas numa tupla.")]})
    expected = {as_uuid(value, field="expected_affected") for value in expected_affected}
    if expected != {row.pk for row, _period in moves}:
        raise Conflict(
            "plan_changed",
            gettext("As consultas deste dia mudaram desde a conferência. Confira a lista de novo."),
        )
    return moves


def _move_to_sessions(actor: Any, schedule: Schedule, moves: list[tuple[Appointment, Any]]) -> None:
    """Take each appointment to the walk-in session of its new period: the same code, no time of its own.

    A confirmed one goes back to scheduled, as in a reschedule. The limits of the session (its
    capacity, the kinds of its period) are not checked: the owner saw them in the confirmation.
    """
    from . import calendar_bridge
    from .transitions import CONFIRMED, SCHEDULED

    touched: set[datetime] = set()
    for row, period in moves:
        left = (str(row.mode), row.starts_at)
        values: dict[str, Any] = {
            "starts_at": period.starts_at,
            "ends_at": period.ends_at,
            "mode": WALK_IN,
            "duration_minutes": _planned(row),
            "arrival_number": None,
        }
        if row.status == CONFIRMED:
            values["status"] = SCHEDULED
        common.apply_changes(row, values)
        if left[0] == WALK_IN:
            touched.add(left[1])
        else:
            calendar_bridge.remove_event(actor, source_key=str(row.pk))
        touched.add(period.starts_at)
        _publish(actor, "rescheduled", row)
    for starts_at in sorted(touched):
        _project_session(actor, schedule, starts_at)


def _grid_changes(
    actor: Any, schedule: Schedule, wanted: list[tuple[AvailabilityRuleInput, frozenset[UUID]]], queryset: Any
) -> list[tuple[Appointment, str, Any]]:
    """The appointments from today on that a new weekly grid would leave in a period of the other mode.

    The days with an exception keep following it, so nothing changes on them.
    """
    from django.utils import timezone as dj_timezone

    from . import plan

    timezone = schedule.practice.timezone
    today = plan.local_day(dj_timezone.now(), timezone)
    rows = _plan_rows(queryset, schedule, _day_window(today, today, timezone)[0])
    if not rows:
        return []
    current = _schedule_windows(actor, schedule)
    grid = _day_windows(wanted, None) + [window for window in current if window.on_date is not None]
    return [
        (row, reason, period)
        for row, reason, period in _plan_changes(schedule, rows, current, grid)
        if reason in (plan.TO_WALK_IN, plan.TO_BOOKED) or (reason == plan.ARRIVED and row.mode == BOOKED)
    ]


def _refuse_mode_conflicts(
    actor: Any, schedule: Schedule, wanted: list[tuple[AvailabilityRuleInput, frozenset[UUID]]]
) -> None:
    """Refuse a weekly grid that changes the mode of a period under appointments already booked."""
    from . import plan

    clash = _grid_changes(actor, schedule, wanted, Appointment.objects)
    if clash:
        last = max(plan.local_day(row.starts_at, schedule.practice.timezone) for row, _reason, _period in clash)
        raise Conflict(
            "plan_conflicts",
            gettext(
                "A grade nova troca o modo de períodos que têm consultas marcadas até %(day)s. Faça a mudança"
                " valer depois desse dia, ou altere um dia de cada vez."
            )
            % {"day": f"{last:%d/%m/%Y}"},
        )


def _system_only(actor: Any) -> None:
    """A method made for jobs and consumers (#293): a person never calls it, not even an admin."""
    if actor is not None:
        raise Forbidden(gettext("Operação só para tarefas do sistema."))


def _system_appointment(appointment_id: object) -> Appointment:
    """An appointment of the system context's organization, with what a notice reads of it."""
    row = (
        Appointment.objects.select_related("schedule__practice", "appointment_type", "professional")
        .filter(pk=as_uuid(appointment_id, field="appointment_id"))
        .first()
    )
    if row is None:
        raise NotFound()
    return row


def _locked_for_patient(appointment_id: object) -> tuple[Schedule, Appointment]:
    """The schedule and then the appointment, locked in the order every operation uses (system context)."""
    pk = as_uuid(appointment_id, field="appointment_id")
    schedule_id = Appointment.objects.filter(pk=pk).values_list("schedule_id", flat=True).first()
    if schedule_id is None:
        raise NotFound()
    schedule = Schedule.objects.select_for_update(of=("self",)).select_related("practice").get(pk=schedule_id)
    row = (
        Appointment.objects.select_for_update(of=("self",))
        .select_related("schedule__practice", "appointment_type", "professional")
        .get(pk=pk)
    )
    return schedule, row


def _todays_appointment_of(patient_id: object) -> UUID | None:
    """The appointment of the day the patient arrives for (#437), in the system context's organization.

    Of the patient's appointments of today on each practice's clock, scheduled or confirmed, the
    first that has not ended yet; past all of them, the last one (a late patient); with none waiting,
    one that already has the arrival, so that a second identification answers it unchanged.
    """
    from datetime import timedelta
    from zoneinfo import ZoneInfo

    from django.utils import timezone

    from .transitions import ARRIVED, CONFIRMED, SCHEDULED

    now = timezone.now()
    rows = (
        Appointment.objects.filter(
            patient_id=as_uuid(patient_id, field="patient_id"),
            status__in=(SCHEDULED, CONFIRMED, ARRIVED),
            starts_at__gte=now - timedelta(hours=36),
            starts_at__lte=now + timedelta(hours=36),
        )
        .select_related("schedule__practice")
        .order_by("starts_at", "sysid")[:50]
    )
    today = []
    for row in rows:
        zone = ZoneInfo(row.schedule.practice.timezone)
        if row.starts_at.astimezone(zone).date() == now.astimezone(zone).date():
            today.append(row)
    waiting = [row for row in today if row.status != ARRIVED]
    if waiting:
        coming = [row for row in waiting if row.ends_at > now]
        return (coming[0] if coming else waiting[-1]).pk
    return today[0].pk if today else None


def _check_patient_answer(row: Appointment, expected: datetime) -> None:
    """The patient answers the appointment the message announced, before it starts (#296)."""
    from django.utils import timezone

    from .transitions import ARRIVED, COMPLETED, IN_PROGRESS, NO_SHOW

    if row.starts_at != expected:
        raise Conflict("rescheduled", gettext("O horário desta consulta mudou."))
    if row.status in (ARRIVED, IN_PROGRESS, COMPLETED, NO_SHOW):
        raise Conflict("invalid_transition", gettext("Esta consulta não pode mais mudar."))
    if row.starts_at <= timezone.now():
        raise Conflict("started", gettext("A consulta já começou."))


def _notice(row: Appointment) -> AppointmentNotice:
    schedule = row.schedule
    practice = schedule.practice
    kind = row.appointment_type
    return AppointmentNotice(
        row.pk,
        row.patient_id,
        row.code,
        row.status,
        as_utc(row.starts_at),
        as_utc(row.ends_at),
        str(row.mode),
        str(row.modality),
        schedule.pk,
        schedule.name,
        row.professional.display_name if row.professional_id else "",
        practice.name,
        practice.address,
        practice.city,
        practice.state,
        practice.phone,
        practice.timezone,
        "" if kind.discreet else kind.name,
        row.confirmed_via,
        str(row.payment_kind),
        row.booked_online,
        row.billing_code,
        row.professional_id,
        row.coverage_id,
        row.arrival_number,
    )


def _patient_of(row: dict[str, Any]) -> UUID:
    return row["patient_id"]


def _publish_return(actor: Any, row: ReturnRequest) -> None:
    """``med_scheduling.return_requested`` (#299): ids, the target date and the state, never the note."""
    from skeleton.service_api.events import EventService

    from .registration import RETURN_EVENT

    EventService().publish(
        actor=actor,
        event_type=RETURN_EVENT,
        record_id=row.pk,
        data=(
            ("schedule", str(row.schedule_id)),
            ("origin", str(row.origin_id)),
            ("patient", str(row.patient_id)),
            ("appointment_type", str(row.appointment_type_id) if row.appointment_type_id else ""),
            ("target_date", row.target_date.isoformat()),
            ("status", row.status),
        ),
    )


def _fits_period(period: str, starts_at: datetime, timezone: str) -> bool:
    from zoneinfo import ZoneInfo

    local = starts_at.astimezone(ZoneInfo(timezone))
    minute = local.hour * 60 + local.minute
    start, end = PERIODS.get(period, PERIODS["any"])
    return start <= minute < end


DETAIL_MEMO = "med_scheduling.appointment"


def _details(actor: Any, rows: list[Appointment]) -> dict[UUID, AppointmentDetail]:
    """The detail of each appointment, read by the actor already: two queries, whatever their number."""
    from skeleton.access.policies import authorized_queryset

    ids = [row.pk for row in rows]
    moves: dict[UUID, list[MoveInfo]] = {}
    found = authorized_queryset(AppointmentMove, user=actor, action="read").filter(appointment_id__in=ids)
    for move in found.order_by("moved_at", "sysid"):
        moves.setdefault(move.appointment_id, []).append(move_info(move))
    # Booked from a return request (#203): the request, of the same schedule, names the origin.
    origins = {
        request.booked_appointment_id: request.origin
        for request in authorized_queryset(ReturnRequest, user=actor, action="read")
        .filter(booked_appointment_id__in=ids)
        .select_related("origin")
    }
    writable = _writable_schedule_ids(actor)
    return {
        row.pk: appointment_detail(
            row,
            writable=row.schedule_id in writable,
            moves=tuple(moves.get(row.pk, ())[:50]),
            return_of=origins.get(row.pk),
        )
        for row in rows
    }


# ------------------------------------------------------------------------------------ service


class SchedulingService(ServiceAPI):
    """The clinic's agenda: practice, professionals, rooms, schedules, appointments and the waitlist."""

    app_label = APP_LABEL

    # ------------------------------------------------------------------ practice

    @service_method(read_only=False, since="0.1.0")
    def setup(
        self,
        *,
        actor: Any,
        practice_name: str,
        timezone: str = "America/Sao_Paulo",
        reader_group_ids: tuple[UUID, ...] = (),
        manager_group_ids: tuple[UUID, ...] = (),
        idempotency_key: str,
    ) -> PracticeInfo:
        """Create the default practice of the organization and share it with groups.

        Autorização: a capacidade ``access.manage`` e ``create`` em med_scheduling.practice.
        Erros: Forbidden; InvalidInput para nome vazio, fuso desconhecido, chave inválida ou mais
        de 20 grupos; Conflict("already_set_up") com um consultório padrão criado por outra chave.
        Efeitos: cria o consultório (privado, dono o ator), dá ao papel ``member`` leitura das
        tabelas do consultório e das agendas, concede leitura aos grupos de leitura e leitura e
        alteração aos de gestão. A mesma chave do mesmo ator devolve o já criado.
        """
        from skeleton.access.policies import has_table_permission
        from skeleton.service_api.access import AccessService
        from skeleton.tenancy.context import current_context

        from .services import clean_practice

        key = common.key(idempotency_key)
        managers = common.group_ids(manager_group_ids, "manager_group_ids")
        readers = tuple(
            group for group in common.group_ids(reader_group_ids, "reader_group_ids") if group not in managers
        )
        values = clean_practice({"name": practice_name, "timezone": timezone}, partial=False)
        common.require_access_manager(actor)
        if not has_table_permission(Practice, user=actor, action="create"):
            raise Forbidden()
        sysid = common.deterministic_id("practice", actor, key)
        existing = Practice.objects.filter(pk=sysid).first()
        if existing is not None:
            return practice_info(existing, writable=True)
        if Practice.objects.filter(is_default=True).exists():
            raise Conflict("already_set_up")
        practice = Practice(
            sysid=sysid,
            organization_id=current_context().organization_id,
            owner_id=actor.pk,
            visibility=Practice.Visibility.PRIVATE,
            is_default=True,
            **values,
        )
        practice.save()
        access = AccessService()
        for table in MEMBER_TABLES:
            access.grant_member_table_access(actor=actor, table_key=table, actions=("read", "update"))
        for group in readers + managers:
            access.grant_record_access(
                actor=actor, table_key=PRACTICE_TABLE, record_id=practice.pk, action="read", group_id=group
            )
        for group in managers:
            access.grant_record_access(
                actor=actor, table_key=PRACTICE_TABLE, record_id=practice.pk, action="update", group_id=group
            )
        return practice_info(practice, writable=True)

    @service_method(read_only=True, since="0.1.0")
    def practice(self, *, actor: Any) -> PracticeInfo:
        """The default practice of the organization.

        Autorização: leitura do consultório.
        Erros: NotFound sem consultório configurado ou sem leitura.
        Efeitos: nenhum.
        """

        def load() -> PracticeInfo:
            practice = _practice(actor)
            return practice_info(practice, writable=_practice_writable(actor, practice))

        return request_memo("med_scheduling.practice", actor.pk, load)

    @service_method(read_only=True, since="0.32.0", allow_external=True, allow_system=True)
    def clinic_contacts(self, *, actor: Any, practice_id: UUID | None = None) -> tuple[ClinicContact, ...]:
        """How the patient reaches the clinic (#462), for the foot of the pages a patient opens.

        With ``practice_id``, that practice; without it, every practice of the organization (at most
        20), the default one first: one item in the usual clinic, and the page lists them when there
        are more. The include ``med_scheduling/_clinic_contact.html`` draws the result.
        Autorização: leitura do consultório; no portal, o acesso externo ativo da pessoa; ou em
        ``system_context`` (``actor=None``), o de um link público já conferido.
        Erros: InvalidInput para um ``practice_id`` que não é identificador; NotFound para o inexistente, de
        outra organização ou ilegível, e no portal sem acesso externo ativo.
        Efeitos: nenhum.
        """
        wanted = as_uuid(practice_id, field="practice_id") if practice_id is not None else None

        def load() -> tuple[ClinicContact, ...]:
            from skeleton.access.policies import authorized_queryset

            if actor is None:
                rows = Practice.objects.all()
            elif current_context().external:
                from skeleton.service_api.external import ExternalAccessService

                ExternalAccessService().me(actor=actor)
                rows = Practice.objects.all()  # The portal reads no member record by access.
            else:
                rows = authorized_queryset(Practice, user=actor, action="read")
            if wanted is not None:
                rows = rows.filter(pk=wanted)
            found = rows.order_by("-is_default", "name", "sysid")[:CLINIC_CONTACTS]
            return tuple(_clinic_contact(practice) for practice in found)

        found = request_memo("med_scheduling.clinic_contacts", (getattr(actor, "pk", None), wanted), load)
        if wanted is not None and not found:
            raise NotFound()
        return found

    @service_method(read_only=True, since="0.32.0")
    def agenda_use(self, *, actor: Any) -> AgendaUse:
        """What the agenda is to the actor (#460): whether it attends, books at the desk or manages.

        Only presentation: the menu and the home show each person what it uses.
        Autorização: vínculo ativo do ator; só as agendas que ele lê.
        Erros: nenhum além do contrato.
        Efeitos: nenhum.
        """
        return request_memo("med_scheduling.agenda_use", actor.pk, lambda: _agenda_use(actor))

    @service_method(read_only=False, since="0.1.0")
    def update_practice(
        self, *, actor: Any, changes: tuple[tuple[str, Scalar], ...], expected_revision: int
    ) -> PracticeInfo:
        """Change the establishment data or the time zone of the practice, with CAS.

        Autorização: alteração no consultório.
        Erros: NotFound; Forbidden; InvalidInput com o nome do campo; Conflict("stale_revision").
        Efeitos: grava só os campos que mudaram.
        """
        from .services import PRACTICE_FIELDS, clean_practice

        values = common.changes_dict(changes)
        common.refuse_unknown(values, PRACTICE_FIELDS)
        clean = clean_practice(values, partial=True)
        practice = _practice(actor, write=True, lock=True)
        common.check_revision(practice, expected_revision)
        common.apply_changes(practice, clean)
        return practice_info(practice, writable=True)

    # ------------------------------------------------------------------ professionals

    @service_method(read_only=True, since="0.1.0")
    def professionals(self, *, actor: Any, active_only: bool = True) -> tuple[ProfessionalInfo, ...]:
        """Professionals of the practice, by name.

        Autorização: leitura do consultório.
        Erros: NotFound sem consultório legível.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        def load() -> tuple[ProfessionalInfo, ...]:
            practice = _practice(actor)
            rows = authorized_queryset(Professional, user=actor, action="read").filter(practice=practice)
            if active_only:
                rows = rows.filter(is_active=True)
            return tuple(professional_info(row) for row in rows.order_by("display_name", "sysid")[:500])

        return request_memo("med_scheduling.professionals", (actor.pk, bool(active_only)), load)

    @service_method(read_only=True, since="0.1.0")
    def professional(self, *, actor: Any, professional_id: UUID) -> ProfessionalInfo:
        """One professional.

        Autorização: leitura do consultório.
        Erros: NotFound para profissional inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        return professional_info(common.row(actor, Professional, professional_id, field="professional_id", write=False))

    @service_method(read_only=True, since="0.1.0")
    def my_professional(self, *, actor: Any) -> ProfessionalInfo | None:
        """The active professional record linked to the actor, or ``None``.

        Autorização: leitura do consultório.
        Erros: nenhum além do contrato; sem consultório legível, ``None``.
        Efeitos: nenhum.
        """
        from django.core.exceptions import PermissionDenied

        from skeleton.access.policies import authorized_queryset

        def load() -> ProfessionalInfo | None:
            try:
                row = (
                    authorized_queryset(Professional, user=actor, action="read")
                    .filter(user_id=actor.pk, is_active=True)
                    .order_by("created_at")
                    .first()
                )
            except PermissionDenied:
                return None
            return professional_info(row) if row is not None else None

        # Read once per request (#464): the menu, the agenda and the author of a draft ask for it.
        return request_memo("med_scheduling.my_professional", actor.pk, load)

    @service_method(read_only=False, since="0.1.0")
    def register_professional(
        self,
        *,
        actor: Any,
        display_name: str,
        council: str = "crm",
        council_number: str = "",
        council_state: str = "",
        specialty: str = "",
        rqe: str = "",
        tax_id: str = "",
        membership_user_id: UUID | None = None,
        idempotency_key: str | None = None,
        council_region: int | None = None,
        cns: str = "",
    ) -> ProfessionalInfo:
        """Register a professional of the practice, optionally linked to a member of the organization.

        A council by UF takes ``council_state``; a council by region (CRN, CREFITO, CRP, CRFa)
        takes ``council_region`` (1 to 99) and leaves the UF empty: "CRN-3 54321" (#210). The
        ``cns`` (Cartão Nacional de Saúde, 15 digits, optional) is checked by its digit (#447).

        Autorização: alteração no consultório.
        Erros: NotFound sem consultório; Forbidden se só lê; InvalidInput com o nome do campo ou
        para pessoa que não é membro ativo; Conflict("integrity_conflict") para pessoa já ligada a
        outro profissional vivo; Conflict("quota_exceeded") acima do limite de profissionais do plano.
        Efeitos: grava o profissional; a mesma chave do mesmo ator devolve o já criado.
        """
        from skeleton.service_api.organizations import OrganizationService

        from .services import clean_professional

        values = clean_professional(
            {
                "display_name": display_name,
                "council": council,
                "council_number": council_number,
                "council_state": council_state,
                "council_region": council_region,
                "specialty": specialty,
                "rqe": rqe,
                "tax_id": tax_id,
                "cns": cns,
            },
            partial=False,
        )
        practice = _practice(actor, write=True)
        row = _new_child(actor, Professional, practice, idempotency_key, "professional")
        if idempotency_key is not None:
            existing = Professional.objects.filter(pk=row.sysid).first()
            if existing is not None:
                return professional_info(existing)
        if membership_user_id is not None:
            user = as_uuid(membership_user_id, field="membership_user_id")
            if not OrganizationService().is_member(actor=actor, user_id=user):
                raise InvalidInput(
                    {"membership_user_id": [gettext("A pessoa precisa ser membro ativo da organização.")]}
                )
            row.user_id = user
        for name, value in values.items():
            setattr(row, name, value)
        self._check_quota(actor)
        row.save()
        return professional_info(row)

    def _check_quota(self, actor: Any) -> None:
        """One more active professional must fit the plan (``med_scheduling.active_professionals``).

        With the platform billing off (the default) or a plan without that limit, nothing is refused;
        above the limit the core's ``Conflict("quota_exceeded")`` passes through untranslated.
        """
        from skeleton.service_api.billing import BillingService

        BillingService().check_quota(actor=actor, metric=QUOTA_ACTIVE_PROFESSIONALS, increment=1)

    @service_method(read_only=False, since="0.1.0")
    def update_professional(
        self, *, actor: Any, professional_id: UUID, changes: tuple[tuple[str, Scalar], ...], expected_revision: int
    ) -> ProfessionalInfo:
        """Change the data of a professional, with CAS; the linked person never changes.

        A change to the council checks it whole, as the registration does (#210); a change that
        leaves the council alone keeps an old UF in a council by region.
        Autorização: alteração no consultório.
        Erros: NotFound; Forbidden; InvalidInput; Conflict("stale_revision").
        Efeitos: grava só os campos que mudaram.
        """
        from .services import COUNCIL_FIELDS, PROFESSIONAL_FIELDS, clean_professional

        values = common.changes_dict(changes)
        common.refuse_unknown(values, PROFESSIONAL_FIELDS)
        row = common.row(actor, Professional, professional_id, field="professional_id", write=True, lock=True)
        clean = clean_professional(values, partial=True, current={name: getattr(row, name) for name in COUNCIL_FIELDS})
        common.check_revision(row, expected_revision)
        common.apply_changes(row, clean)
        return professional_info(row)

    @service_method(read_only=False, since="0.1.0")
    def set_professional_active(
        self, *, actor: Any, professional_id: UUID, active: bool, expected_revision: int
    ) -> ProfessionalInfo:
        """Deactivate (or reactivate) a professional, with CAS.

        Autorização: alteração no consultório.
        Erros: NotFound; Forbidden; Conflict("stale_revision"); Conflict("quota_exceeded") ao
        reativar acima do limite de profissionais do plano.
        Efeitos: grava a situação; um profissional inativo some das listas e não recebe agenda nova.
        """
        row = common.row(actor, Professional, professional_id, field="professional_id", write=True, lock=True)
        common.check_revision(row, expected_revision)
        if active and not row.is_active:
            self._check_quota(actor)
        common.apply_changes(row, {"is_active": bool(active)})
        return professional_info(row)

    @service_method(read_only=True, since="0.32.0")
    def professional_pending(self, *, actor: Any, professional_id: UUID) -> ProfessionalPending:
        """What a professional still has ahead, to be read before deactivating one (#463).

        Deactivating changes neither the appointments nor the schedules: this says how many
        appointments are still open from now on and in which schedules patients still book online.
        Autorização: leitura do profissional e de cada agenda; o que o ator não lê não é contado.
        Erros: NotFound para profissional inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        from django.utils import timezone

        from skeleton.access.policies import authorized_queryset

        row = common.row(actor, Professional, professional_id, field="professional_id", write=False)
        schedules = tuple(
            authorized_queryset(Schedule, user=actor, action="read").filter(professional=row).order_by("name", "sysid")
        )
        ahead = authorized_queryset(Appointment, user=actor, action="read").filter(
            schedule__in=[item.pk for item in schedules],
            starts_at__gte=timezone.now(),
            status__in=("scheduled", "confirmed"),
        )
        first = ahead.order_by("starts_at", "sysid").first()
        writable = _writable_schedule_ids(actor)
        return ProfessionalPending(
            appointments=ahead.count() if first is not None else 0,
            first_at=first.starts_at if first is not None else None,
            first_schedule_id=first.schedule_id if first is not None else None,
            published=tuple(
                schedule_info(item, writable=item.pk in writable)
                for item in schedules
                if item.online_booking and item.is_active
            ),
        )

    # ------------------------------------------------------------------ rooms and appointment types

    @service_method(read_only=True, since="0.1.0")
    def rooms(self, *, actor: Any, active_only: bool = True) -> tuple[RoomInfo, ...]:
        """Rooms and equipment of the practice.

        Autorização: leitura do consultório.
        Erros: NotFound sem consultório legível.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        practice = _practice(actor)
        rows = authorized_queryset(Room, user=actor, action="read").filter(practice=practice)
        if active_only:
            rows = rows.filter(is_active=True)
        return tuple(room_info(row) for row in rows.order_by("name", "sysid")[:200])

    @service_method(read_only=False, since="0.1.0")
    def add_room(self, *, actor: Any, name: str, kind: str = "room", idempotency_key: str | None = None) -> RoomInfo:
        """Add a room or a piece of equipment.

        The name is unique among the active rooms of the practice, without case and with the spaces
        folded (#211): "consultório 1 " is "Consultório 1".
        Autorização: alteração no consultório.
        Erros: NotFound; Forbidden; InvalidInput, também para nome de outra sala ativa.
        Efeitos: grava a sala; a mesma chave do mesmo ator devolve a já criada.
        """
        from .services import clean_room

        values = clean_room({"name": name, "kind": kind}, partial=False)
        practice = _practice(actor, write=True, lock=True)
        row = _new_child(actor, Room, practice, idempotency_key, "room")
        existing = Room.objects.filter(pk=row.sysid).first() if idempotency_key is not None else None
        if existing is not None:
            return room_info(existing)
        _refuse_room_twice(actor, practice, values["name"], keep=None)
        for field, value in values.items():
            setattr(row, field, value)
        row.save()
        return room_info(row)

    @service_method(read_only=False, since="0.1.0")
    def update_room(
        self, *, actor: Any, room_id: UUID, changes: tuple[tuple[str, Scalar], ...], expected_revision: int
    ) -> RoomInfo:
        """Rename, change the kind or (de)activate a room, with CAS.

        A room inactive leaves the choices of new schedules and bookings; what was booked in it
        keeps it. An active room never takes the name of another active one (#211).
        Autorização: alteração no consultório.
        Erros: NotFound; Forbidden; InvalidInput, também para nome de outra sala ativa;
        Conflict("stale_revision").
        Efeitos: grava só os campos que mudaram.
        """
        from .services import ROOM_FIELDS, clean_room

        values = common.changes_dict(changes)
        common.refuse_unknown(values, ROOM_FIELDS)
        clean = clean_room(values, partial=True)
        practice = _practice(actor, write=True, lock=True)
        row = common.row(actor, Room, room_id, field="room_id", write=True, lock=True)
        common.check_revision(row, expected_revision)
        if clean.get("is_active", row.is_active):
            _refuse_room_twice(actor, practice, clean.get("name", row.name), keep=row.pk)
        common.apply_changes(row, clean)
        return room_info(row)

    @service_method(read_only=True, since="0.1.0")
    def appointment_types(self, *, actor: Any, active_only: bool = True) -> tuple[AppointmentTypeInfo, ...]:
        """Kinds of appointment of the practice.

        Autorização: leitura do consultório.
        Erros: NotFound sem consultório legível.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        def load() -> tuple[AppointmentTypeInfo, ...]:
            practice = _practice(actor)
            rows = authorized_queryset(AppointmentType, user=actor, action="read").filter(practice=practice)
            if active_only:
                rows = rows.filter(is_active=True)
            return tuple(type_info(row) for row in rows.order_by("name", "sysid")[:200])

        return request_memo("med_scheduling.appointment_types", (actor.pk, bool(active_only)), load)

    @service_method(read_only=False, since="0.1.0")
    def add_appointment_type(
        self,
        *,
        actor: Any,
        code: str = "",
        name: str,
        duration_minutes: int = 30,
        color: str = "blue",
        billing_code: str = "",
        requires_room: bool = False,
        idempotency_key: str | None = None,
        payment_kind: str = "private",
        modality: str = "in_person",
        online_booking: bool = False,
        discreet: bool = False,
    ) -> AppointmentTypeInfo:
        """Add a kind of appointment; the code is unique in the practice.

        Without a ``code`` (#463) the kind takes one made from its name, free in the practice, and
        a private one takes the same as its billing code when none came: nobody types a code twice.

        ``discreet`` (since 0.10.0, #295) marks a kind whose name says something of the patient's
        health: a notice to the patient leaves the name out (``appointment_notice``).

        The kind says how it is paid for ("private", "insurance" or "courtesy") and where the patient
        is seen ("in_person" or "telehealth"): an appointment booked with it starts with both.
        ``online_booking`` offers the kind in the patient portal, on the schedules published for it.
        Autorização: alteração no consultório.
        Erros: NotFound; Forbidden; InvalidInput; Conflict("integrity_conflict") para código já usado.
        Efeitos: grava o tipo; a mesma chave do mesmo ator devolve o já criado.
        """
        from .services import clean_type

        named = code == ""
        values = clean_type(
            {
                "code": "tipo" if named else code,
                "name": name,
                "duration_minutes": duration_minutes,
                "payment_kind": payment_kind,
                "modality": modality,
                "online_booking": online_booking,
                "discreet": discreet,
                "color": color,
                "billing_code": billing_code,
                "requires_room": requires_room,
            },
            partial=False,
        )
        practice = _practice(actor, write=True)
        row = _new_child(actor, AppointmentType, practice, idempotency_key, "type")
        existing = AppointmentType.objects.filter(pk=row.sysid).first() if idempotency_key is not None else None
        if existing is not None:
            return type_info(existing)
        if named:
            values["code"] = _free_code(actor, practice, values["name"])
            if values["payment_kind"] == "private":
                values["billing_code"] = values["billing_code"] or values["code"]
        for field, value in values.items():
            setattr(row, field, value)
        row.save()
        return type_info(row)

    @service_method(read_only=False, since="0.1.0")
    def update_appointment_type(
        self, *, actor: Any, type_id: UUID, changes: tuple[tuple[str, Scalar], ...], expected_revision: int
    ) -> AppointmentTypeInfo:
        """Change a kind of appointment, with CAS; the code never changes.

        Autorização: alteração no consultório.
        Erros: NotFound; Forbidden; InvalidInput; Conflict("stale_revision").
        Efeitos: grava só os campos que mudaram; consultas já marcadas guardam a cópia do código de
        cobrança, da forma de pagamento e da modalidade.
        """
        from .services import TYPE_FIELDS, clean_type

        values = common.changes_dict(changes)
        common.refuse_unknown(values, TYPE_FIELDS)
        clean = clean_type(values, partial=True)
        row = common.row(actor, AppointmentType, type_id, field="type_id", write=True, lock=True)
        common.check_revision(row, expected_revision)
        common.apply_changes(row, clean)
        return type_info(row)

    @service_method(read_only=True, since="0.32.0")
    def type_prices(self, *, actor: Any) -> TypePrices | None:
        """The prices the kinds of appointment charge, by billing code, as the app of the price list tells (#463).

        ``None`` when no app of prices is active or the actor reads no price list: the pages then say
        nothing about prices. ``writable`` says whether the actor changes them here.
        Autorização: leitura do consultório; os preços pela app que os guarda (``register_type_pricing``).
        Erros: NotFound sem consultório legível.
        Efeitos: nenhum.
        """
        _practice(actor)
        return _type_prices(actor)

    @service_method(read_only=False, since="0.32.0")
    def set_type_price(
        self, *, actor: Any, type_id: UUID, amount: int, expected_revision: int | None, idempotency_key: str
    ) -> AppointmentTypeInfo:
        """Give a kind of appointment its price from today, in integer cents, in the price list (#463).

        ``expected_revision`` is the revision of the price item the page showed (``TypePrice.revision``),
        or ``None`` for a kind still without a price: the item is then created with the name of the
        kind, under its billing code, or under a new one made from its name when that is not free.
        The price holds for the next charges; every kind with the same billing code changes with it.
        Autorização: alteração no consultório; a da tabela de preços, pela app que a guarda.
        Erros: NotFound; Forbidden para quem só lê os preços; InvalidInput para valor inválido;
        Unavailable sem app de preços ou sem tabela legível; Conflict("stale_revision") quando o preço
        mudou desde a leitura.
        Efeitos: grava o preço na tabela de preços e, se preciso, o código de cobrança do tipo. O mesmo
        valor não grava nada; a mesma chave não grava duas vezes.
        """
        from .extension import TYPE_PRICING, active_provider

        key = common.key(idempotency_key)
        if type(amount) is not int or amount < 0:
            raise InvalidInput({"amount": [gettext("Informe o preço em centavos inteiros, a partir de zero.")]})
        row = common.row(actor, AppointmentType, type_id, field="type_id", write=True, lock=True)
        pricing, prices = active_provider(TYPE_PRICING, actor), _type_prices(actor)
        if pricing is None or prices is None:
            raise Unavailable(gettext("Esta organização ainda não tem uma tabela de preços."))
        if not prices.writable:
            raise Forbidden()
        item = next((item for item in prices.items if item.code == row.billing_code), None)
        if item is not None and item.amount == amount:
            return type_info(row)
        if (item is None) != (expected_revision is None):
            raise Conflict("stale_revision")
        if item is None and (not row.billing_code or row.billing_code in prices.taken):
            code = _free_code(actor, row.practice, row.name, taken=prices.taken, but=row)
            common.apply_changes(row, {"billing_code": code})
        pricing.save(
            actor=actor,
            code=row.billing_code,
            label=item.label if item is not None else row.name,
            amount=amount,
            expected_revision=expected_revision,
            idempotency_key=f"med_scheduling:type-price:{key}"[:200],
        )
        return type_info(row)

    # ------------------------------------------------------------------ schedules

    @service_method(read_only=True, since="0.1.0")
    def schedules(self, *, actor: Any, active_only: bool = True) -> tuple[ScheduleInfo, ...]:
        """Schedules the actor reads, by name.

        Autorização: leitura de cada agenda.
        Erros: Forbidden sem a permissão de tabela das agendas.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        def load() -> tuple[ScheduleInfo, ...]:
            rows = authorized_queryset(Schedule, user=actor, action="read")
            if active_only:
                rows = rows.filter(is_active=True)
            writable = _writable_schedule_ids(actor)
            return tuple(
                schedule_info(row, writable=row.pk in writable) for row in rows.order_by("name", "sysid")[:200]
            )

        return request_memo("med_scheduling.schedules", (actor.pk, bool(active_only)), load)

    @service_method(read_only=True, since="0.1.0")
    def schedule(self, *, actor: Any, schedule_id: UUID) -> ScheduleInfo:
        """One schedule.

        Autorização: leitura da agenda.
        Erros: NotFound para agenda inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        row = _schedule(actor, schedule_id)
        return schedule_info(row, writable=row.pk in _writable_schedule_ids(actor))

    @service_method(read_only=True, since="0.1.0")
    def calendars(self, *, actor: Any) -> tuple[CalendarEntry, ...]:
        """The calendars of the core the actor reads: those of the schedules by name, then the others.

        The calendar of a schedule shows its appointments and follows its rules; any other (a
        personal or a shared one) holds common events of the core calendar. Nothing is created:
        the personal calendar of a person exists after their first visit to the core calendar.
        Autorização: cada calendário pela leitura dele no núcleo, e a agenda dele pela leitura da agenda.
        Erros: Unavailable com a agenda do núcleo desativada.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        from . import calendar_bridge

        schedules = {row.calendar_id: row for row in authorized_queryset(Schedule, user=actor, action="read")[:200]}
        of_schedules, others = [], []
        for info in calendar_bridge.readable_calendars(actor)[:200]:
            schedule = schedules.get(info.sysid)
            if schedule is not None:
                of_schedules.append(
                    CalendarEntry(
                        info.sysid,
                        schedule.name,
                        info.kind,
                        schedule_id=schedule.pk,
                        schedule_is_active=schedule.is_active,
                        is_managed=calendar_bridge.is_managed(info),
                        writable=info.writable,
                    )
                )
            else:
                own = info.kind == "personal" and info.owner_id == actor.pk
                others.append(CalendarEntry(info.sysid, info.name, info.kind, is_own=own, writable=info.writable))
        of_schedules.sort(key=lambda entry: (entry.name.casefold(), str(entry.calendar_id)))
        return (*of_schedules, *others)

    @service_method(read_only=True, since="0.1.0")
    def calendar_pages(self, *, actor: Any, calendar_id: UUID) -> CalendarPages:
        """Deprecated (#245): the core calendar has no member pages any more; use ``export_calendar`` and ``issue_calendar_link``.

        ``calendar_path`` is the schedule page of a managed calendar (empty for others) and
        ``subscription_path`` is always empty.
        Autorização: leitura do calendário no núcleo, que é a da agenda no calendário de uma agenda.
        Erros: NotFound para calendário inexistente, ilegível ou de outra organização; Unavailable
        com a agenda do núcleo desativada.
        Efeitos: nenhum (emite ``DeprecationWarning``).
        """
        from . import calendar_bridge

        warnings.warn(
            "SchedulingService.calendar_pages está depreciado: use export_calendar e issue_calendar_link.",
            DeprecationWarning,
            stacklevel=3,
        )
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            links = calendar_bridge.calendar_links(actor, calendar_id)
        return CalendarPages(links.calendar_path, links.subscription_path)

    @service_method(read_only=True, since="0.8.0")
    def export_calendar(self, *, actor: Any, calendar_id: UUID, busy_only: bool = False) -> str:
        """The calendar as iCalendar (RFC 5545) text (``text/calendar``, UTF-8) (#245).

        Masked for the actor by the core: a private event of someone else goes as "Ocupado";
        ``busy_only`` exports only busy blocks. Never includes patient data.
        Autorização: leitura do calendário na organização atual.
        Erros: NotFound para calendário inexistente, ilegível ou de outra organização; InvalidInput
        para ``calendar_id`` inválido ou ``busy_only`` não booleano; Unavailable com a agenda do
        núcleo desativada.
        Efeitos: nenhum.
        """
        from . import calendar_bridge

        identifier = as_uuid(calendar_id, field="calendar_id")
        if type(busy_only) is not bool:
            raise InvalidInput({"busy_only": [gettext("Informe verdadeiro ou falso.")]})
        if not any(item.sysid == identifier for item in calendar_bridge.readable_calendars(actor)):
            raise NotFound()
        return calendar_bridge.export_calendar(actor, identifier, busy_only=busy_only)

    @service_method(read_only=False, since="0.8.0")
    def issue_calendar_link(self, *, actor: Any, calendar_id: UUID) -> CalendarFeedLink:
        """Issue the actor's own subscription link to one calendar, valid for a year (#245).

        Show the address once (with ``Cache-Control: no-store``) and never store or log it. Each
        feed request rereads the person's authorization in the core: losing access to the schedule
        stops the feed on the next request.
        Autorização: a própria pessoa autenticada, que lê o calendário; política de MFA do núcleo.
        Erros: NotFound para calendário inexistente, ilegível ou de outra organização; Forbidden
        para conta de serviço, sem MFA exigida pela política ou quando a requisição vem de um token;
        InvalidInput para ``calendar_id`` inválido; Unavailable com a agenda do núcleo desativada.
        Efeitos: grava o token no núcleo (só o digest do segredo) na transação do chamador.
        """
        from . import calendar_bridge

        identifier = as_uuid(calendar_id, field="calendar_id")
        if not any(item.sysid == identifier for item in calendar_bridge.readable_calendars(actor)):
            raise NotFound()
        issued = calendar_bridge.issue_calendar_link(actor, identifier)
        return CalendarFeedLink(path=issued.path, expires_at=issued.expires_at)

    @service_method(read_only=False, since="0.1.0")
    def claim_schedule_calendars(self, *, actor: Any) -> int:
        """Mark in the core, as managed by this app, the calendars of the schedules that are not yet.

        The pages of the core calendar do not rename, share nor delete a managed calendar: its
        access changes only with the schedule (``set_schedule_access``). ``create_schedule`` marks
        the calendar it creates; this is the step for the schedules created before the marker
        existed. Repeating it marks nothing.
        Autorização: a capacidade ``access.manage``; cada calendário pela escrita dele no núcleo (o
        que o ator não escreve fica como está).
        Erros: Forbidden sem a capacidade; Conflict("stale_revision") para calendário alterado
        durante a marcação; Unavailable com a agenda do núcleo desativada.
        Efeitos: grava a origem em cada calendário (auditada pelo núcleo), na transação do
        chamador; devolve quantos calendários marcou.
        """
        from skeleton.access.policies import authorized_queryset

        from . import calendar_bridge

        common.require_access_manager(actor)
        schedules = dict(authorized_queryset(Schedule, user=actor, action="read").values_list("calendar_id", "pk"))
        marked = 0
        for info in calendar_bridge.readable_calendars(actor):
            schedule_id = schedules.get(info.sysid)
            # A calendar some app already manages (this one included) and one the actor does not write stay as they are.
            if schedule_id is None or info.source_app or not info.writable:
                continue
            calendar_bridge.claim_calendar(
                actor, calendar_id=info.sysid, schedule_id=schedule_id, expected_revision=info.revision
            )
            marked += 1
        return marked

    @service_method(read_only=False, since="0.1.0")
    def create_schedule(
        self,
        *,
        actor: Any,
        name: str,
        professional_id: UUID | None = None,
        room_id: UUID | None = None,
        slot_minutes: int = 30,
        writer_group_ids: tuple[UUID, ...] = (),
        reader_group_ids: tuple[UUID, ...] = (),
        writer_user_ids: tuple[UUID, ...] = (),
        idempotency_key: str,
    ) -> ScheduleInfo:
        """Create the schedule of a professional or room, with its shared calendar and the same access.

        The owner is the professional's person (or the actor, for a room): the owner always writes.
        The calendar is born managed by this app in the core, whose pages then leave it alone: its
        access changes only with the schedule, and it keeps the name the schedule was created with.
        Autorização: a capacidade ``access.manage`` e ``create`` em med_scheduling.schedule.
        Erros: Forbidden; NotFound para profissional ou sala ilegível; InvalidInput para nome vazio,
        sem profissional nem sala, intervalo fora de 5 a 120 minutos, mais de 20 grupos ou pessoas;
        Unavailable com a agenda do núcleo desativada.
        Efeitos: cria o calendário compartilhado, a agenda e as concessões nas duas, na transação do
        chamador; a mesma chave do mesmo ator devolve a agenda já criada.
        """
        from skeleton.access.policies import has_table_permission
        from skeleton.service_api.organizations import OrganizationService

        from . import calendar_bridge

        key = common.key(idempotency_key)
        writers = common.group_ids(writer_group_ids, "writer_group_ids")
        readers = tuple(
            group for group in common.group_ids(reader_group_ids, "reader_group_ids") if group not in writers
        )
        users = common.group_ids(writer_user_ids, "writer_user_ids")
        clean_name = str(name or "").strip()
        if not clean_name or len(clean_name) > 120:
            raise InvalidInput({"name": [gettext("Informe o nome da agenda (até 120 caracteres).")]})
        if type(slot_minutes) is not int or not 5 <= slot_minutes <= 120:
            raise InvalidInput({"slot_minutes": [gettext("Use de 5 a 120 minutos.")]})
        if professional_id is None and room_id is None:
            raise InvalidInput({"professional_id": [gettext("Escolha o profissional ou a sala da agenda.")]})
        common.require_access_manager(actor)
        if not has_table_permission(Schedule, user=actor, action="create"):
            raise Forbidden()
        sysid = common.deterministic_id("schedule", actor, key)
        existing = Schedule.objects.filter(pk=sysid).first()
        if existing is not None:
            return schedule_info(existing, writable=True)
        practice = _practice(actor)
        professional = (
            common.row(actor, Professional, professional_id, field="professional_id", write=False)
            if professional_id is not None
            else None
        )
        room = common.row(actor, Room, room_id, field="room_id", write=False) if room_id is not None else None
        if users and len(OrganizationService().member_refs(actor=actor, user_ids=users)) != len(users):
            raise InvalidInput({"writer_user_ids": [gettext("Toda pessoa precisa ser membro ativo da organização.")]})
        owner = professional.user_id if professional is not None and professional.user_id else actor.pk
        calendar_id = calendar_bridge.create_calendar(
            actor,
            name=clean_name,
            owner_user_id=owner,
            timezone=practice.timezone,
            writer_group_ids=writers,
            reader_group_ids=readers,
            idempotency_key=key,
            schedule_id=sysid,
        )
        schedule = Schedule(
            sysid=sysid,
            organization_id=practice.organization_id,
            owner_id=owner,
            visibility=Schedule.Visibility.PRIVATE,
            practice=practice,
            name=clean_name,
            professional=professional,
            room=room,
            calendar_id=calendar_id,
            slot_minutes=slot_minutes,
        )
        schedule.save()
        calendar_bridge.mirror_access(
            actor,
            schedule,
            writer_groups={str(group) for group in writers},
            reader_groups={str(group) for group in readers},
            writer_users={str(user) for user in users},
        )
        schedule.writer_groups = sorted(str(group) for group in writers)
        schedule.reader_groups = sorted(str(group) for group in readers)
        schedule.writer_users = sorted(str(user) for user in users)
        schedule.save(update_fields={"writer_groups", "reader_groups", "writer_users"})
        return schedule_info(schedule, writable=True)

    @service_method(read_only=False, since="0.1.0")
    def update_schedule(
        self, *, actor: Any, schedule_id: UUID, changes: tuple[tuple[str, Scalar], ...], expected_revision: int
    ) -> ScheduleInfo:
        """Rename a schedule, change its slot, booking horizon or activity, with CAS.

        The slot (``slot_minutes``) is the step of the times offered from then on; the booked
        appointments keep their times and durations, and the times of the new grid they cover show
        as taken on the day (#209).

        Autorização: alteração na agenda.
        Erros: NotFound; Forbidden; InvalidInput; Conflict("stale_revision").
        Efeitos: grava só os campos que mudaram.
        """
        values = common.changes_dict(changes)
        common.refuse_unknown(values, ("name", "slot_minutes", "booking_horizon_days", "is_active"))
        if "name" in values and not str(values["name"] or "").strip():
            raise InvalidInput({"name": [gettext("Informe o nome da agenda.")]})
        if "slot_minutes" in values and (
            type(values["slot_minutes"]) is not int or not 5 <= values["slot_minutes"] <= 120
        ):
            raise InvalidInput({"slot_minutes": [gettext("Use de 5 a 120 minutos.")]})
        if "booking_horizon_days" in values and (
            type(values["booking_horizon_days"]) is not int or not 1 <= values["booking_horizon_days"] <= 730
        ):
            raise InvalidInput({"booking_horizon_days": [gettext("Use de 1 a 730 dias.")]})
        if "name" in values:
            values["name"] = str(values["name"]).strip()
        if "is_active" in values:
            values["is_active"] = bool(values["is_active"])
        row = _schedule(actor, schedule_id, write=True, lock=True)
        common.check_revision(row, expected_revision)
        common.apply_changes(row, values)
        return schedule_info(row, writable=True)

    @service_method(read_only=False, since="0.2.0")
    def set_online_booking(
        self,
        *,
        actor: Any,
        schedule_id: UUID,
        enabled: bool,
        expected_revision: int,
        min_notice_hours: int = 24,
        horizon_days: int = 30,
        offer_waitlist: bool | None = None,
    ) -> ScheduleInfo:
        """Publish a schedule for online booking in the patient portal, or take it off, with CAS.

        ``offer_waitlist`` (since 0.10.0, #298), when given, lets a time cancelled in the schedule be
        offered to the waitlist by message, the first patient who accepts taking it
        (``waitlist_offer_candidates``, ``book_from_waitlist_by_patient``); ``None`` keeps it as is.

        The portal books only the kinds also published (``online_booking`` of the kind), from
        ``min_notice_hours`` (0 to 720) from now to ``horizon_days`` (1 to 365) ahead, never beyond
        the booking horizon of the schedule. Taking it off keeps the appointments already booked.
        Autorização: alteração na agenda.
        Erros: NotFound; Forbidden; InvalidInput; Conflict("stale_revision").
        Efeitos: grava a publicação da agenda.
        """
        _check_flag(enabled, "enabled")
        if offer_waitlist is not None:
            _check_flag(offer_waitlist, "offer_waitlist")
        if type(min_notice_hours) is not int or not 0 <= min_notice_hours <= 720:
            raise InvalidInput({"min_notice_hours": [gettext("Use de 0 a 720 horas.")]})
        if type(horizon_days) is not int or not 1 <= horizon_days <= 365:
            raise InvalidInput({"horizon_days": [gettext("Use de 1 a 365 dias.")]})
        schedule = _schedule(actor, schedule_id, write=True, lock=True)
        common.check_revision(schedule, expected_revision)
        values: dict[str, Any] = {
            "online_booking": enabled,
            "online_min_notice_hours": min_notice_hours,
            "online_horizon_days": horizon_days,
        }
        if offer_waitlist is not None:
            values["offer_waitlist"] = offer_waitlist
        common.apply_changes(schedule, values)
        return schedule_info(schedule, writable=True)

    @service_method(read_only=True, since="0.32.0")
    def online_readiness(self, *, actor: Any, schedule_id: UUID) -> OnlineReadiness:
        """What a patient needs to book in a schedule on the portal, and what is still missing (#463).

        Autorização: leitura da agenda; a situação do portal pela app dele (``register_booking_portal``).
        Erros: NotFound para agenda inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        from .extension import BOOKING_PORTALS, active_provider

        schedule = _schedule(actor, schedule_id)
        kinds = authorized_queryset(AppointmentType, user=actor, action="read").filter(
            practice_id=schedule.practice_id, is_active=True
        )
        chosen = _schedule_type_rows(actor, schedule)
        taken = []
        for kind in kinds.order_by("name", "sysid")[:200]:
            row = chosen.get(kind.pk)
            if chosen and (row is None or not row.allow_booked):
                continue
            minutes = (row.duration_minutes if row is not None else None) or kind.duration_minutes
            taken.append(
                OnlineKind(kind.pk, kind.name, minutes, kind.online_booking, kind.requires_room, kind.revision)
            )
        portal = active_provider(BOOKING_PORTALS, actor)
        status = _ask("booking_portal", portal.status, actor) if portal is not None else None
        return OnlineReadiness(
            published=schedule.online_booking and schedule.is_active,
            kinds=tuple(taken),
            kinds_writable=_practice_writable(actor, schedule.practice),
            portal=status if isinstance(status, BookingPortalStatus) else None,
        )

    @service_method(read_only=True, since="0.5.0")
    def schedule_access(self, *, actor: Any, schedule_id: UUID) -> ScheduleAccess:
        """Who writes and who only reads a schedule (and its calendar), for the page that changes it.

        Autorização: a capacidade ``access.manage`` e leitura da agenda.
        Erros: Forbidden sem a capacidade; NotFound para agenda inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        common.require_access_manager(actor)
        row = _schedule(actor, schedule_id)
        return ScheduleAccess(
            row.pk,
            tuple(UUID(str(group)) for group in row.writer_groups),
            tuple(UUID(str(group)) for group in row.reader_groups),
            tuple(UUID(str(user)) for user in row.writer_users),
            row.revision,
        )

    @service_method(read_only=False, since="0.1.0")
    def set_schedule_access(
        self,
        *,
        actor: Any,
        schedule_id: UUID,
        writer_group_ids: tuple[UUID, ...],
        reader_group_ids: tuple[UUID, ...],
        writer_user_ids: tuple[UUID, ...] = (),
        expected_revision: int,
    ) -> ScheduleInfo:
        """Share a schedule and its calendar, together, with exactly these groups and people, with CAS.

        This is the only way to change who sees and writes a schedule: changing the access of the
        schedule or of the calendar alone, on the core access pages, breaks the projection.
        Autorização: a capacidade ``access.manage``.
        Erros: Forbidden; NotFound; InvalidInput; Conflict("stale_revision").
        Efeitos: revoga nas duas o que saiu e concede o que entrou; vale na requisição seguinte.
        """
        from skeleton.service_api.organizations import OrganizationService

        from . import calendar_bridge

        writers = common.group_ids(writer_group_ids, "writer_group_ids")
        readers = tuple(
            group for group in common.group_ids(reader_group_ids, "reader_group_ids") if group not in writers
        )
        users = common.group_ids(writer_user_ids, "writer_user_ids")
        common.require_access_manager(actor)
        row = _schedule(actor, schedule_id, write=True, lock=True)
        common.check_revision(row, expected_revision)
        if users and len(OrganizationService().member_refs(actor=actor, user_ids=users)) != len(users):
            raise InvalidInput({"writer_user_ids": [gettext("Toda pessoa precisa ser membro ativo da organização.")]})
        calendar_bridge.mirror_access(
            actor,
            row,
            writer_groups={str(group) for group in writers},
            reader_groups={str(group) for group in readers},
            writer_users={str(user) for user in users},
        )
        row.writer_groups = sorted(str(group) for group in writers)
        row.reader_groups = sorted(str(group) for group in readers)
        row.writer_users = sorted(str(user) for user in users)
        row.save(update_fields={"writer_groups", "reader_groups", "writer_users"})
        return schedule_info(row, writable=True)

    # ------------------------------------------------------------------ availability and blocks

    @service_method(read_only=True, since="0.1.0")
    def availability(self, *, actor: Any, schedule_id: UUID) -> tuple[AvailabilityRuleInfo, ...]:
        """The weekly grid of a schedule, by weekday and start.

        Autorização: leitura da agenda.
        Erros: NotFound para agenda ilegível.
        Efeitos: nenhum.
        """
        return _availability(actor, _schedule(actor, schedule_id))

    @service_method(read_only=True, since="0.12.0")
    def availabilities(self, *, actor: Any, schedule_ids: tuple[UUID, ...]) -> tuple[ScheduleAvailabilityInfo, ...]:
        """The weekly grids of up to 200 schedules in one read (#283), in the order asked.

        The ones the actor does not read are left out, as ``availability`` answers NotFound for them;
        a schedule repeated in ``schedule_ids`` comes once.
        Autorização: leitura de cada agenda.
        Erros: InvalidInput para mais de 200 identificadores ou identificador inválido.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        if not isinstance(schedule_ids, tuple) or len(schedule_ids) > MAX_AVAILABILITIES:
            raise InvalidInput({"schedule_ids": [gettext("Informe até 200 agendas.")]})
        wanted = list(dict.fromkeys(as_uuid(item, field="schedule_ids") for item in schedule_ids))
        if not wanted:
            return ()
        readable = set(
            authorized_queryset(Schedule, user=actor, action="read").filter(pk__in=wanted).values_list("pk", flat=True)
        )
        rows = list(
            authorized_queryset(AvailabilityRule, user=actor, action="read")
            .filter(schedule_id__in=readable, on_date__isnull=True)
            .order_by("weekday", "start_minute", "sysid")
        )
        kinds = _rule_kinds(actor, rows)
        grids: dict[UUID, list[AvailabilityRuleInfo]] = {pk: [] for pk in readable}
        for row in rows:
            grids[row.schedule_id].append(rule_info(row, kinds.get(row.pk, ())))
        return tuple(ScheduleAvailabilityInfo(pk, tuple(grids[pk])) for pk in wanted if pk in readable)

    @service_method(read_only=True, since="0.1.0")
    def schedule_types(self, *, actor: Any, schedule_id: UUID) -> tuple[ScheduleTypeInfo, ...]:
        """The kinds of appointment a schedule takes, by name, each with the duration it has there.

        A schedule nobody configured takes every active kind of the practice (``configured`` False).
        Autorização: leitura da agenda.
        Erros: NotFound para agenda inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        schedule = _shown_schedule(actor, schedule_id)
        return _schedule_types(actor, schedule, rows=_shown_type_rows(actor, schedule), shown=True)

    @service_method(read_only=False, since="0.1.0")
    def set_schedule_types(
        self, *, actor: Any, schedule_id: UUID, types: tuple[ScheduleTypeInput, ...], expected_revision: int
    ) -> tuple[ScheduleTypeInfo, ...]:
        """Replace the kinds of appointment a schedule takes, with the schedule's revision as CAS.

        An empty list puts the schedule back to taking every active kind of the practice.
        Autorização: alteração na agenda.
        Erros: NotFound; Forbidden; InvalidInput para tipo desconhecido, inativo ou repetido, duração
        fora de 5 a 480 minutos ou tipo sem nenhum modo; Conflict("stale_revision").
        Efeitos: grava as linhas novas, altera as que mudaram, exclui logicamente as que saíram e dá
        uma revisão nova à agenda. As consultas já marcadas não mudam.
        """
        from skeleton.access.policies import authorized_queryset

        schedule = _schedule(actor, schedule_id, write=True, lock=True)
        common.check_revision(schedule, expected_revision)
        wanted = _check_schedule_types(types, schedule, actor)
        for old in authorized_queryset(ScheduleAppointmentType, user=actor, action="delete").filter(schedule=schedule):
            if old.appointment_type_id not in wanted:
                old.delete()
        kept = {
            row.appointment_type_id: row
            for row in authorized_queryset(ScheduleAppointmentType, user=actor, action="update").filter(
                schedule=schedule
            )
        }
        for type_id, item in wanted.items():
            values = {
                "duration_minutes": item.duration_minutes,
                "allow_booked": item.allow_booked,
                "allow_walk_in": item.allow_walk_in,
            }
            row = kept.get(type_id)
            if row is None:
                ScheduleAppointmentType(
                    organization_id=schedule.organization_id, schedule=schedule, appointment_type_id=type_id, **values
                ).save()
            else:
                common.apply_changes(row, values)
        _bump(schedule)
        return _schedule_types(actor, schedule)

    @service_method(read_only=False, since="0.1.0")
    def set_availability(
        self, *, actor: Any, schedule_id: UUID, rules: tuple[AvailabilityRuleInput, ...], expected_revision: int
    ) -> tuple[AvailabilityRuleInfo, ...]:
        """Make the weekly grid of a schedule be ``rules``, with the schedule's revision as CAS.

        The grid is compared with what exists: a window that stays (same weekday, minutes and
        validity) keeps its row, and only what changed in it is written (kinds, mode, capacity). A
        window lists the kinds its period takes (none: every kind the schedule takes) and says its
        mode: booked time, or walk-in with an optional capacity.
        The exceptions of single days are not part of the grid: they stay as they are. The grid
        converts no appointment: a change that would leave an appointment from today on in a
        period of the other mode is refused (``availability_conflicts`` lists them), and passes
        once it holds from after the last of them, or once those days are changed one by one.
        Autorização: alteração na agenda.
        Erros: NotFound; Forbidden; InvalidInput para faixa inválida ou sobreposta, mais de 100
        faixas, modo desconhecido, vagas fora de 1 a 500 ou num período de hora marcada, ou tipo
        novo num período que seja desconhecido, inativo, de outra organização ou que a agenda não
        atende naquele modo; Conflict("stale_revision"); Conflict("plan_conflicts") quando a
        grade nova troca o modo de um período com consulta marcada de hoje em diante.
        Efeitos: grava as faixas novas, exclui logicamente as que saíram (os tipos delas antes) e
        acerta os tipos, o modo e as vagas das que ficaram; a agenda ganha uma revisão nova. As
        consultas já marcadas não mudam.
        """
        from skeleton.access.policies import authorized_queryset

        schedule = _schedule(actor, schedule_id, write=True, lock=True)
        common.check_revision(schedule, expected_revision)
        wanted = _check_rules(rules)
        _refuse_mode_conflicts(actor, schedule, wanted)
        rows = authorized_queryset(AvailabilityRule, user=actor, action="delete").filter(
            schedule=schedule, on_date__isnull=True
        )
        _put_rules(actor, schedule, wanted, rows)
        _bump(schedule)
        return _availability(actor, schedule)

    @service_method(read_only=True, since="0.1.0")
    def day_exceptions(
        self, *, actor: Any, schedule_id: UUID, start_date: date | None = None, end_date: date | None = None
    ) -> tuple[DayException, ...]:
        """The days on which a schedule follows periods of their own in place of the weekly grid, by day.

        From ``start_date`` (today at the practice, when not given) to ``end_date`` (no end, when
        not given); at most 400 days come back.
        Autorização: leitura da agenda.
        Erros: NotFound para agenda ilegível; InvalidInput para data inválida ou intervalo invertido.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        schedule = _schedule(actor, schedule_id)
        first = _check_day(schedule, start_date, past=True) if start_date is not None else None
        if first is None:
            from django.utils import timezone as dj_timezone

            from . import plan

            first = plan.local_day(dj_timezone.now(), schedule.practice.timezone)
        rows = authorized_queryset(AvailabilityRule, user=actor, action="read").filter(
            schedule=schedule, on_date__gte=first
        )
        if end_date is not None:
            if _check_day(schedule, end_date, past=True) < first:
                raise InvalidInput({"end_date": [gettext("O fim precisa ser depois do início.")]})
            rows = rows.filter(on_date__lte=end_date)
        rows = list(rows.order_by("on_date", "start_minute", "sysid")[: 400 * MAX_DAY_WINDOWS])
        kinds = _rule_kinds(actor, rows)
        days: dict[Any, list[AvailabilityRuleInfo]] = {}
        for row in rows:
            days.setdefault(row.on_date, []).append(rule_info(row, kinds.get(row.pk, ())))
        return tuple(DayException(schedule.pk, day, tuple(found)) for day, found in list(days.items())[:400])

    @service_method(read_only=True, since="0.1.0")
    def plan_conflicts(
        self, *, actor: Any, schedule_id: UUID, date: date, windows: tuple[DayWindowInput, ...] | None = None
    ) -> tuple[PlanConflict, ...]:
        """What changing the periods of one day would do to the appointments already booked on it.

        ``windows`` are the periods the day would follow; ``None`` asks about going back to the
        weekly grid. Each appointment the new periods do not hold as it is comes with the reason:
        a move the owner confirms (``set_day_exception`` with ``convert_existing``), or a refusal.
        An appointment being attended and a fit-in with a time are never touched.
        Autorização: leitura da agenda.
        Erros: NotFound para agenda ilegível; InvalidInput para data ou períodos inválidos.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        schedule = _schedule(actor, schedule_id)
        day = _check_day(schedule, date, past=True)
        current = _schedule_windows(actor, schedule)
        wanted = [window for window in current if window.on_date != day]
        if windows is not None:
            wanted += _day_windows(_check_day_windows(windows, day), day)
        start, end = _day_window(day, day, schedule.practice.timezone)
        rows = _plan_rows(authorized_queryset(Appointment, user=actor, action="read"), schedule, start, end)
        return _plan_conflicts(actor, schedule, _plan_changes(schedule, rows, current, wanted), rows)

    @service_method(read_only=True, since="0.1.0")
    def availability_conflicts(
        self, *, actor: Any, schedule_id: UUID, rules: tuple[AvailabilityRuleInput, ...]
    ) -> tuple[PlanConflict, ...]:
        """The appointments from today on that a new weekly grid would leave in a period of the other mode.

        They are what makes ``set_availability`` answer ``plan_conflicts``: the grid has no mass
        conversion. The last of them says from when the change may hold.
        Autorização: leitura da agenda.
        Erros: NotFound para agenda ilegível; InvalidInput para faixa inválida ou sobreposta.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        schedule = _schedule(actor, schedule_id)
        readable = authorized_queryset(Appointment, user=actor, action="read")
        changes = _grid_changes(actor, schedule, _check_rules(rules), readable)
        return _plan_conflicts(actor, schedule, changes, [row for row, _reason, _period in changes])

    @service_method(read_only=False, since="0.1.0")
    def set_day_exception(
        self,
        *,
        actor: Any,
        schedule_id: UUID,
        date: date,
        windows: tuple[DayWindowInput, ...],
        expected_revision: int,
        convert_existing: bool = False,
        expected_affected: tuple[UUID, ...] | None = None,
    ) -> DayException:
        """Make one day of a schedule follow ``windows`` in place of the weekly grid, with the schedule's revision as CAS.

        The day keeps at least one period (to close a day, block it). An appointment with a time
        whose period becomes walk-in, and a walk-in one whose period changes its bounds, are moved
        to the session of the new period only with ``convert_existing`` and the exact list the
        owner saw (``expected_affected``, from ``plan_conflicts``): each keeps its code, loses its
        time and goes back to "agendada" when it was confirmed. The room of the session and the
        kinds of its period are not checked in the move.
        Autorização: alteração na agenda.
        Erros: NotFound; Forbidden; InvalidInput para dia que já passou, nenhum período, períodos
        sobrepostos ou inválidos, ou tipo que a agenda não atende no modo do período;
        Conflict("stale_revision"); Conflict("plan_conflicts") quando há consulta que a mudança
        não comporta (fora dos períodos novos, de ordem de chegada num período que vira hora
        marcada, ou com chegada registrada) ou que ela moveria sem ``convert_existing``;
        Conflict("plan_changed") quando as consultas a mover não são as de ``expected_affected``.
        Efeitos: grava os períodos do dia (os que ficam mantêm a linha), move as consultas
        confirmadas na lista, troca o evento de cada uma no calendário pelo da sessão, publica
        ``appointment_rescheduled`` de cada uma e dá revisão nova à agenda.
        """
        from skeleton.access.policies import authorized_queryset

        schedule = _schedule(actor, schedule_id, write=True, lock=True)
        common.check_revision(schedule, expected_revision)
        day = _check_day(schedule, date)
        wanted = _check_day_windows(windows, day)
        kept = [window for window in _schedule_windows(actor, schedule) if window.on_date != day]
        moves = _replan_day(actor, schedule, day, kept + _day_windows(wanted, day), convert_existing, expected_affected)
        rows = authorized_queryset(AvailabilityRule, user=actor, action="delete").filter(schedule=schedule, on_date=day)
        _put_rules(actor, schedule, wanted, rows, on_date=day)
        _move_to_sessions(actor, schedule, moves)
        _bump(schedule)
        return DayException(schedule.pk, day, tuple(_exception_windows(actor, schedule, day)))

    @service_method(read_only=False, since="0.1.0")
    def clear_day_exception(
        self,
        *,
        actor: Any,
        schedule_id: UUID,
        date: date,
        expected_revision: int,
        convert_existing: bool = False,
        expected_affected: tuple[UUID, ...] | None = None,
    ) -> None:
        """Make one day of a schedule follow the weekly grid again, with the schedule's revision as CAS.

        The appointments of the day are treated as in ``set_day_exception``: what the weekly grid
        does not hold refuses the change, and what it would move asks for ``convert_existing``
        with the list the owner saw. A day without an exception stays as it is.
        Autorização: alteração na agenda.
        Erros: NotFound; Forbidden; InvalidInput para dia que já passou; Conflict("stale_revision",
        "plan_conflicts", "plan_changed").
        Efeitos: exclui logicamente os períodos do dia (os tipos deles antes), move as consultas
        confirmadas na lista como em ``set_day_exception`` e dá revisão nova à agenda.
        """
        from skeleton.access.policies import authorized_queryset

        schedule = _schedule(actor, schedule_id, write=True, lock=True)
        common.check_revision(schedule, expected_revision)
        day = _check_day(schedule, date)
        kept = [window for window in _schedule_windows(actor, schedule) if window.on_date != day]
        moves = _replan_day(actor, schedule, day, kept, convert_existing, expected_affected)
        rows = authorized_queryset(AvailabilityRule, user=actor, action="delete").filter(schedule=schedule, on_date=day)
        _put_rules(actor, schedule, [], rows, on_date=day)
        _move_to_sessions(actor, schedule, moves)
        _bump(schedule)

    @service_method(read_only=True, since="0.1.0")
    def blocks(self, *, actor: Any, schedule_id: UUID, start: datetime, end: datetime) -> tuple[BlockInfo, ...]:
        """Blocks of a schedule that overlap a window.

        Autorização: leitura da agenda.
        Erros: NotFound; InvalidInput para janela sem fuso, invertida ou acima de 400 dias.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        start, end = _aware(start, "start"), _aware(end, "end")
        if end <= start or (end - start).days > 400:
            raise InvalidInput({"end": [gettext("Use uma janela de até 400 dias.")]})
        schedule = _schedule(actor, schedule_id)
        rows = authorized_queryset(ScheduleBlock, user=actor, action="read").filter(
            schedule=schedule, starts_at__lt=end, ends_at__gt=start
        )
        return tuple(block_info(row) for row in rows.order_by("starts_at", "sysid")[:500])

    @service_method(read_only=False, since="0.1.0")
    def add_block(
        self,
        *,
        actor: Any,
        schedule_id: UUID,
        starts_at: datetime,
        ends_at: datetime,
        reason: str = "other",
        note: str = "",
        idempotency_key: str | None = None,
    ) -> BlockInfo:
        """Block a period of a schedule; it shows as busy in the schedule's calendar too.

        The appointments already booked in the period stay, and go to the list ``rescheduling``; nobody is
        asked here. A page uses ``block_schedules``, which refuses to block over patients nobody was shown.

        Autorização: alteração na agenda.
        Erros: NotFound; Forbidden; InvalidInput para período sem fuso ou invertido, motivo desconhecido
        ou observação acima de 200 caracteres.
        Efeitos: grava o bloqueio e o projeta no calendário como evento gerenciado ("Bloqueio").
        """
        from skeleton.access.policies import require_parent_action

        starts_at, ends_at = _check_block(starts_at, ends_at, reason, note)
        schedule = _schedule(actor, schedule_id, write=True)
        require_parent_action(ScheduleBlock, schedule, user=actor, action="create")
        row = ScheduleBlock(
            organization_id=schedule.organization_id,
            schedule=schedule,
            starts_at=starts_at,
            ends_at=ends_at,
            reason=reason,
            note=str(note).strip(),
        )
        if idempotency_key is not None:
            row.sysid = common.deterministic_id("block", actor, common.key(idempotency_key))
            existing = ScheduleBlock.objects.filter(pk=row.sysid).first()
            if existing is not None:
                return block_info(existing)
        _put_block(actor, schedule, row)
        return block_info(row)

    @service_method(read_only=True, since="0.32.0")
    def period_bookings(
        self, *, actor: Any, schedule_ids: tuple[UUID, ...], starts_at: datetime, ends_at: datetime
    ) -> PeriodBookings:
        """Who is booked in a period of up to 20 schedules (#462): what a block of it would leave to reschedule.

        The appointments still to happen, booked or confirmed; one of a walk-in session counts when the
        period touches the session.
        Autorização: alteração em cada agenda.
        Erros: NotFound; Forbidden; InvalidInput para período sem fuso, invertido ou acima de 400 dias, ou
        nenhuma ou mais de 20 agendas.
        Efeitos: nenhum.
        """
        begin, finish = _block_window(starts_at, ends_at)
        rows = _bookings_in(actor, _block_targets(actor, schedule_ids), begin, finish).order_by("starts_at", "sysid")
        ids = list(rows.values_list("pk", flat=True))
        shown = tuple(appointment_info(row) for row in rows[:MAX_BOOKINGS_SHOWN]) if ids else ()
        return PeriodBookings(shown, len(ids), _bookings_token(ids))

    @service_method(read_only=False, since="0.32.0")
    def block_schedules(
        self,
        *,
        actor: Any,
        schedule_ids: tuple[UUID, ...],
        starts_at: datetime,
        ends_at: datetime,
        reason: str,
        idempotency_key: str,
        seen_token: str,
        note: str = "",
        ask_to_reschedule: bool = False,
    ) -> BlockedPeriod:
        """Block one period of up to 20 schedules at once, knowing who is booked in it (#462).

        ``seen_token`` is the one of ``period_bookings`` for the same schedules and period: with the
        schedules locked, a different set of appointments refuses the block, so nobody is left inside
        it without who blocks having seen. The appointments stay booked and go to ``rescheduling``.
        ``ask_to_reschedule`` tells who books in each schedule with patients in the period.
        Autorização: alteração em cada agenda; uma recusada não bloqueia nenhuma.
        Erros: NotFound; Forbidden; InvalidInput; Conflict("bookings_changed") quando alguém marcou,
        remarcou ou cancelou no período depois de a pessoa ver a lista.
        Efeitos: grava um bloqueio por agenda, projeta cada um no calendário e, se pedido, notifica com a
        agenda, o período e a contagem, nunca o paciente. A mesma chave devolve os bloqueios já feitos.
        """
        from skeleton.access.policies import require_parent_action

        begin, finish = _check_block(starts_at, ends_at, reason, note)
        _block_window(begin, finish)
        _check_flag(ask_to_reschedule, "ask_to_reschedule")
        key = common.key(idempotency_key)
        # Locked in the order of the ids, as ``reschedule`` does: no booking enters while this looks.
        schedules = [_schedule(actor, pk, write=True, lock=True) for pk in sorted(_block_targets(actor, schedule_ids))]
        ids = {schedule.pk: common.deterministic_id("block", actor, f"{key}:{schedule.pk}") for schedule in schedules}
        done = {row.schedule_id: row for row in ScheduleBlock.objects.filter(pk__in=ids.values())}
        booked = list(
            _bookings_in(actor, [schedule.pk for schedule in schedules], begin, finish).values_list("pk", "schedule_id")
        )
        if len(done) == len(schedules):
            return BlockedPeriod(tuple(block_info(done[item.pk]) for item in schedules), len(booked), ask_to_reschedule)
        if seen_token != _bookings_token(pk for pk, _schedule_id in booked):
            raise Conflict(
                "bookings_changed",
                gettext("Os pacientes marcados neste período mudaram. Confira a lista de novo antes de bloquear."),
            )
        counts: dict[UUID, int] = {}
        for _pk, schedule_id in booked:
            counts[schedule_id] = counts.get(schedule_id, 0) + 1
        asked = False
        rows = []
        for schedule in schedules:
            require_parent_action(ScheduleBlock, schedule, user=actor, action="create")
            row = ScheduleBlock(
                sysid=ids[schedule.pk],
                organization_id=schedule.organization_id,
                schedule=schedule,
                starts_at=begin,
                ends_at=finish,
                reason=reason,
                note=str(note).strip(),
            )
            _put_block(actor, schedule, row)
            rows.append(row)
            if ask_to_reschedule and counts.get(schedule.pk):
                asked = _ask_to_reschedule(actor, schedule, row, counts[schedule.pk]) or asked
        return BlockedPeriod(tuple(block_info(row) for row in rows), len(booked), asked)

    @service_method(read_only=False, since="0.1.0")
    def remove_block(self, *, actor: Any, block_id: UUID, expected_revision: int) -> None:
        """Remove a block of a schedule, with CAS, and its calendar event.

        Autorização: alteração na agenda.
        Erros: NotFound; Forbidden; Conflict("stale_revision").
        Efeitos: exclusão lógica do bloqueio e do evento projetado.
        """
        from . import calendar_bridge

        row = common.row(actor, ScheduleBlock, block_id, field="block_id", write=True, lock=True)
        common.check_revision(row, expected_revision)
        row.delete()
        calendar_bridge.remove_event(actor, source_key=f"block:{row.pk}")

    # ------------------------------------------------------------------ free slots

    # ------------------------------------------------------------------ blocks of rooms and equipment

    @service_method(read_only=True, since="0.25.0")
    def room_blocks(self, *, actor: Any, room_id: UUID, open_only: bool = False) -> tuple[RoomBlockInfo, ...]:
        """The blocks of a room or a piece of equipment, the newest first (#432).

        Autorização: leitura do consultório.
        Erros: NotFound para sala inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        room = common.row(actor, Room, room_id, field="room_id", write=False)
        rows = common.readable(actor, RoomBlock).filter(room=room)
        if open_only:
            rows = rows.filter(ends_at__isnull=True)
        return tuple(room_block_info(row) for row in rows.order_by("-starts_at", "-sysid")[:200])

    @service_method(read_only=False, since="0.25.0", allow_system=True)
    def block_room(
        self,
        *,
        actor: Any,
        room_id: UUID,
        starts_at: datetime,
        ends_at: datetime | None = None,
        reason: str = "other",
        note: str = "",
        origin_key: str = "",
        idempotency_key: str | None = None,
    ) -> RoomBlockInfo:
        """Block a room or a piece of equipment from ``starts_at``, until ``ends_at`` or its release (#432).

        A booking or a move with the room over the block is refused (``room_unavailable``); what was
        booked before stays. From the system (``actor=None``) an app blocks by its origin: the app,
        read from the call stack, and ``origin_key`` (the ``sysid`` of its record); the same origin
        returns the same block.
        Autorização: alteração no consultório; ou só o sistema, com ``origin_key``.
        Erros: NotFound; Forbidden; InvalidInput para período sem fuso ou invertido, motivo desconhecido,
        observação acima de 200 caracteres ou origem ausente no sistema.
        Efeitos: grava o bloqueio.
        """
        starts_at = _aware(starts_at, "starts_at")
        if ends_at is not None:
            ends_at = _aware(ends_at, "ends_at")
            if ends_at <= starts_at:
                raise InvalidInput({"ends_at": [gettext("O fim precisa ser depois do início.")]})
        if reason not in RoomBlock.Reason.values:
            raise InvalidInput({"reason": [gettext("Motivo desconhecido.")]})
        if not isinstance(note, str) or len(note) > 200:
            raise InvalidInput({"note": [gettext("Texto longo demais.")]})
        if not isinstance(origin_key, str) or len(origin_key) > 100:
            raise InvalidInput({"origin_key": [gettext("Use até 100 caracteres.")]})
        values = {"starts_at": starts_at, "ends_at": ends_at, "reason": reason, "note": note.strip()}
        if actor is None:
            origin = _calling_app()
            if not origin or not origin_key:
                raise InvalidInput({"origin_key": [gettext("Informe a origem do bloqueio.")]})
            room = _system_room(room_id, lock=True)
            existing = RoomBlock.objects.filter(origin_app=origin, origin_key=origin_key).first()
            if existing is not None:
                return room_block_info(existing)
            row = RoomBlock(
                organization_id=room.organization_id, room=room, origin_app=origin, origin_key=origin_key, **values
            )
            row.save()
            return room_block_info(row)
        from skeleton.access.policies import require_parent_action

        _practice(actor, write=True)
        room = common.row(actor, Room, room_id, field="room_id", write=True, lock=True)
        require_parent_action(RoomBlock, room, user=actor, action="create")
        row = RoomBlock(organization_id=room.organization_id, room=room, **values)
        if idempotency_key is not None:
            row.sysid = common.deterministic_id("room-block", actor, common.key(idempotency_key))
            existing = RoomBlock.objects.filter(pk=row.sysid).first()
            if existing is not None:
                return room_block_info(existing)
        row.save()
        return room_block_info(row)

    @service_method(read_only=False, since="0.25.0", allow_system=True)
    def release_room_block(self, *, actor: Any, block_id: UUID, ends_at: datetime | None = None) -> RoomBlockInfo:
        """End a block of a room now, or at ``ends_at`` (#432); a block already ended earlier stays as it is.

        A block that has not started yet ends one second after its start: nothing is deleted. From
        the system, only the app that made the block releases it.
        Autorização: alteração no consultório; ou só o sistema, a app de origem do bloqueio.
        Erros: NotFound; Forbidden; InvalidInput para hora sem fuso.
        Efeitos: grava o fim do bloqueio.
        """
        from datetime import timedelta

        from django.utils import timezone

        moment = _aware(ends_at, "ends_at") if ends_at is not None else timezone.now()
        if actor is None:
            row = RoomBlock.objects.select_for_update().filter(pk=as_uuid(block_id, field="block_id")).first()
            if row is None:
                raise NotFound()
            if not row.origin_app or row.origin_app != _calling_app():
                raise Forbidden()
        else:
            _practice(actor, write=True)
            row = common.row(actor, RoomBlock, block_id, field="block_id", write=True, lock=True)
        if row.ends_at is not None and row.ends_at <= moment:
            return room_block_info(row)
        common.apply_changes(row, {"ends_at": max(moment, row.starts_at + timedelta(seconds=1))})
        return room_block_info(row)

    @service_method(read_only=False, since="0.25.0", allow_system=True)
    def set_room_active(self, *, actor: Any, room_id: UUID, active: bool) -> RoomInfo:
        """Turn a room or a piece of equipment on or off (#432), as ``update_room`` does with ``is_active``.

        For the app that owns the equipment (inactive or retired there), from the system. A room
        off leaves the choices of new schedules and bookings; what was booked keeps it. Turned on,
        it never takes the name of another active room.
        Autorização: alteração no consultório; ou o sistema.
        Erros: NotFound; Forbidden; InvalidInput para nome de outra sala ativa ao ligar.
        Efeitos: grava ``is_active`` quando muda.
        """
        from .services import room_key

        if type(active) is not bool:
            raise InvalidInput({"active": [gettext("Informe se a sala fica ativa.")]})
        if actor is None:
            row = _system_room(room_id, lock=True)
            others = Room.objects.filter(practice_id=row.practice_id, is_active=True).exclude(pk=row.pk)
            if active and any(room_key(name) == room_key(row.name) for name in others.values_list("name", flat=True)):
                raise InvalidInput({"name": [gettext("Já existe uma sala ou equipamento ativo com este nome.")]})
        else:
            practice = _practice(actor, write=True, lock=True)
            row = common.row(actor, Room, room_id, field="room_id", write=True, lock=True)
            if active:
                _refuse_room_twice(actor, practice, row.name, keep=row.pk)
        if row.is_active != active:
            common.apply_changes(row, {"is_active": active})
        return room_info(row)

    @service_method(read_only=True, since="0.1.0")
    def available_slots(
        self,
        *,
        actor: Any,
        schedule_id: UUID,
        start_date: date,
        end_date: date,
        appointment_type_id: UUID | None = None,
        duration_minutes: int | None = None,
    ) -> tuple[Slot, ...]:
        """Free slots of a schedule between two dates (inclusive, at most 62 days).

        A slot is free when it is inside the weekly grid (of the type, when the window restricts
        it), not in the past, not beyond the booking horizon, and crosses no block, no live
        appointment of the schedule and no busy interval of the professional in the calendar.
        The slot lasts ``duration_minutes`` when given; otherwise what the schedule gives the kind,
        then the duration of the kind, then the interval of the schedule. A kind the schedule does
        not take has no free slot.
        Autorização: leitura da agenda.
        Erros: NotFound para agenda ou tipo ilegível; InvalidInput para intervalo invertido ou acima
        de 62 dias, ou duração fora de 5 a 480 minutos.
        Efeitos: nenhum.
        """
        from django.utils import timezone as dj_timezone

        from .slots import typed_slots

        if not isinstance(start_date, date) or not isinstance(end_date, date) or end_date < start_date:
            raise InvalidInput({"end_date": [gettext("O fim precisa ser depois do início.")]})
        if (end_date - start_date).days >= MAX_SLOT_DAYS:
            raise InvalidInput({"end_date": [gettext("Consulte no máximo 62 dias por vez.")]})
        schedule = _shown_schedule(actor, schedule_id)
        practice = schedule.practice
        if duration_minutes is not None and (type(duration_minutes) is not int or not 5 <= duration_minutes <= 480):
            raise InvalidInput({"duration_minutes": [gettext("Use de 5 a 480 minutos.")]})
        duration = schedule.slot_minutes
        if appointment_type_id is not None:
            kind = _shown_kind(actor, appointment_type_id)
            own_duration = _type_duration(actor, schedule, kind, rows=_shown_type_rows(actor, schedule))
            if own_duration is None:
                return ()
            duration = own_duration
        if duration_minutes is not None:
            duration = duration_minutes
        start, end = _day_window(start_date, end_date, practice.timezone)
        found = typed_slots(
            windows=_shown_windows(actor, schedule),
            taken=_taken(actor, schedule, start, end, blocked=_shown_blocks(actor, schedule, start, end)),
            start_date=start_date,
            end_date=end_date,
            slot_minutes=schedule.slot_minutes,
            duration_minutes=duration,
            timezone=practice.timezone,
            now=dj_timezone.now(),
            horizon_days=schedule.booking_horizon_days,
            appointment_type_id=appointment_type_id,
        )
        return tuple(Slot(start, end, schedule.pk, tuple(sorted(kinds, key=str))) for start, end, kinds in found)

    # ------------------------------------------------------------------ appointments

    @service_method(read_only=False, since="0.1.0")
    def book(
        self,
        *,
        actor: Any,
        schedule_id: UUID,
        patient_id: UUID,
        appointment_type_id: UUID,
        starts_at: datetime,
        duration_minutes: int | None = None,
        fit_in: bool = False,
        notes: str = "",
        payment_kind: str | None = None,
        room_id: UUID | None = None,
        idempotency_key: str,
        mode: str = "booked",
        modality: str | None = None,
        acknowledged: tuple[str, ...] | None = None,
        coverage_id: UUID | None = None,
        return_request_id: UUID | None = None,
    ) -> AppointmentInfo:
        """Book an appointment; a fit-in skips the grid and the overlap check, never a block.

        The schedule is locked while the interval is checked: two bookings of the same slot never
        both win. The calendar of the schedule gets the event "<tipo> · <código>", never the patient.
        The kind must be active and taken by the schedule in the mode, fit-in or not. Without
        ``duration_minutes`` the appointment lasts what the schedule gives the kind, then the duration
        of the kind; without ``payment_kind`` it is paid for as the kind says; without ``modality``
        ("in_person" or "telehealth") it takes the modality of the kind.

        ``mode`` is explicit. "booked" takes the time asked for, which must be in a period of booked
        time. "walk_in" has no time: ``starts_at`` is any instant of a walk-in period, and the
        appointment takes the bounds of that period (its session) and keeps the planned duration.
        A session takes its capacity or, without one, the durations that fit its open minutes; the
        kind must be one the period lists. A fit-in skips the room of the session and the kinds of
        the period, and with a time it is taken inside a walk-in period too. The calendar gets one
        event per session ("Ordem de chegada · N pacientes"), not one per appointment.

        ``acknowledged`` turns on the warnings of the booking with a time (#205), which the pages
        use: ``Conflict("past_time")`` for a time already past and ``Conflict("fit_in_overlap")``
        for a fit-in over a live appointment with a time of the schedule, each with the hours in the
        message, until its code is in ``acknowledged``. ``None`` (the default) books without them.

        ``coverage_id`` (#207) books it by a health plan card of the patient valid on the day of the
        appointment (``booking_coverages``): the appointment keeps the card's ``sysid`` and is paid
        as "insurance". A card of another patient, removed or expired that day is refused.

        ``return_request_id`` (#203) books the return of an open request of the same patient: the
        request becomes "marcado" with the appointment, in the same transaction, and the appointment
        names its origin (``AppointmentDetail.return_of_id``). The request must be of a schedule the
        actor books in.
        Autorização: alteração na agenda e leitura do paciente.
        Erros: NotFound (agenda, paciente, tipo ou sala ilegível); Forbidden se só lê a agenda;
        InvalidInput (horário sem fuso, duração fora de 5 a 480, modo, forma de pagamento,
        modalidade, observação longa, sala exigida pelo tipo, aviso desconhecido, convênio que não é
        do paciente ou não vale no dia, pedido de retorno de outro paciente); Conflict("type_not_allowed",
        "slot_unavailable", "mode_mismatch" para hora num período de ordem de chegada ou o contrário,
        "session_full", "room_unavailable", "patient_inactive", "processing_restricted",
        "invalid_transition" para pedido de retorno que já saiu da fila; com ``acknowledged``,
        "past_time" e "fit_in_overlap").
        Efeitos: código da sequência sem lacunas, consulta gravada, evento no calendário e
        ``med_scheduling.appointment_booked`` publicados; a mesma chave devolve a já marcada.
        """
        request = None
        if return_request_id is not None:
            request = _return_request(actor, return_request_id, lock=True)
            if request.patient_id != as_uuid(patient_id, field="patient_id"):
                raise InvalidInput({"return_request_id": [gettext("O pedido de retorno é de outro paciente.")]})
            sysid = common.deterministic_id("appointment", actor, common.key(idempotency_key))
            if request.status != ReturnRequest.Status.OPEN and request.booked_appointment_id != sysid:
                raise Conflict("invalid_transition", gettext("Este retorno já saiu da fila."))
        row = _book(
            actor,
            schedule_id=schedule_id,
            patient_id=patient_id,
            appointment_type_id=appointment_type_id,
            starts_at=starts_at,
            duration_minutes=duration_minutes,
            fit_in=fit_in,
            notes=notes,
            payment_kind=payment_kind,
            room_id=room_id,
            idempotency_key=idempotency_key,
            mode=mode,
            modality=modality,
            acknowledged=acknowledged,
            coverage_id=coverage_id,
        )
        if request is not None and request.status == ReturnRequest.Status.OPEN:
            common.apply_changes(request, {"status": ReturnRequest.Status.BOOKED, "booked_appointment_id": row.pk})
        return appointment_info(row)

    @service_method(read_only=True, since="0.5.0")
    def booking_coverages(self, *, actor: Any, patient_id: UUID, day: date) -> tuple[CoverageChoice, ...]:
        """The health plan cards a booking of the patient on ``day`` may be paid by (#207), the primary first.

        Read from ``PatientService.coverages`` with the actor's access: the ones without an end of
        validity or valid until ``day`` or later; insurer, plan, validity and whether primary, never
        the card number.
        Autorização: leitura do cadastro do paciente.
        Erros: NotFound para paciente ilegível; InvalidInput sem data.
        Efeitos: nenhum.
        """
        if not isinstance(day, date):
            raise InvalidInput({"day": [gettext("Informe o dia da consulta.")]})
        found = _coverages_on(actor, as_uuid(patient_id, field="patient_id"), day)
        return tuple(
            CoverageChoice(item.sysid, item.insurer_name, item.plan_name, item.valid_until, item.is_primary)
            for item in found
        )

    # ------------------------------------------------------------------ online booking (portal)

    @service_method(read_only=True, since="0.2.0", allow_external=True, allow_system=True)
    def public_schedules(self, *, actor: Any) -> tuple[PublicSchedule, ...]:
        """The schedules published for online booking, each with the kinds offered on it.

        In the portal, and in ``system_context`` for the app that books for a patient who wrote to
        the clinic (#439). A schedule without any published kind it takes is left out.
        Autorização: no portal, para a pessoa externa com um paciente ligado pela app do portal; ou
        em ``system_context`` (``actor=None``).
        Erros: Forbidden fora do portal com um ator; NotFound sem acesso externo ativo.
        Efeitos: nenhum.
        """
        from applications.med_patients.service_api import PatientService

        if actor is not None and not PatientService().portal_patients(actor=actor, scope="act"):
            return ()
        result = []
        for schedule in Schedule.objects.filter(online_booking=True, is_active=True).order_by("name", "sysid")[:100]:
            kinds = _published_kinds(actor, schedule)
            if not kinds:
                continue
            professional = schedule.professional
            result.append(
                PublicSchedule(
                    schedule.pk,
                    schedule.name,
                    professional.display_name if professional else "",
                    professional.specialty if professional else "",
                    schedule.online_min_notice_hours,
                    min(schedule.online_horizon_days, schedule.booking_horizon_days),
                    tuple(PublicType(kind.pk, kind.name, minutes, str(kind.modality)) for kind, minutes in kinds),
                )
            )
        return tuple(result)

    @service_method(read_only=True, since="0.2.0", allow_external=True, allow_system=True)
    def public_slots(
        self, *, actor: Any, schedule_id: UUID, appointment_type_id: UUID, start_date: date, end_date: date
    ) -> tuple[Slot, ...]:
        """Free booked-time slots of a published kind on a published schedule (at most 62 days).

        Only from the schedule's minimum notice to its online horizon (never beyond the booking
        horizon). A schedule or kind not published answers like a missing one. The professional's
        own calendar is not consulted in the portal: the schedule's blocks and appointments are.
        The same slots in ``system_context`` (#439), for ``book_by_patient`` and
        ``reschedule_by_patient``.
        Autorização: no portal, para a pessoa externa com um paciente ligado pela app do portal; ou
        em ``system_context`` (``actor=None``).
        Erros: Forbidden fora do portal com um ator; NotFound para agenda ou tipo não publicado;
        InvalidInput para intervalo invertido ou acima de 62 dias.
        Efeitos: nenhum.
        """
        from applications.med_patients.service_api import PatientService

        if not isinstance(start_date, date) or not isinstance(end_date, date) or end_date < start_date:
            raise InvalidInput({"end_date": [gettext("O fim precisa ser depois do início.")]})
        if (end_date - start_date).days >= MAX_SLOT_DAYS:
            raise InvalidInput({"end_date": [gettext("Consulte no máximo 62 dias por vez.")]})
        if actor is not None and not PatientService().portal_patients(actor=actor, scope="act"):
            raise NotFound()
        schedule = _published_schedule(schedule_id)
        kind, duration = _published_kind(actor, schedule, appointment_type_id)
        found = _public_free(actor, schedule, kind, duration, start_date, end_date)
        return tuple(Slot(begin, finish, schedule.pk, (kind.pk,)) for begin, finish in found)

    @service_method(read_only=False, since="0.2.0", allow_external=True)
    def book_external(
        self,
        *,
        actor: Any,
        schedule_id: UUID,
        appointment_type_id: UUID,
        patient_id: UUID,
        starts_at: datetime,
        idempotency_key: str,
    ) -> AppointmentInfo:
        """Book, from the portal, a free slot of a published kind for a patient the person acts for.

        The patient must be linked to the person by the portal app (``register_portal_patients``);
        the time must be one ``public_slots`` offers. The schedule is locked as in ``book``: two
        requests for the same time never both win. The appointment is marked ``booked_online``,
        takes the payment kind and the modality of the kind, and enters the schedule's calendar
        without attendees (the core does not change them from the portal).
        Autorização: só no portal, pela publicação da agenda e do tipo e pelo vínculo do paciente;
        nenhuma concessão na agenda.
        Erros: Forbidden fora do portal; NotFound para agenda ou tipo não publicado e paciente não
        ligado; InvalidInput para horário sem fuso ou chave inválida; Conflict("slot_unavailable"),
        Conflict("rate_limited") acima de 3 marcações do paciente em 24 horas ou de 30 na agenda
        em uma hora, Conflict("patient_inactive"), Conflict("processing_restricted").
        Efeitos: código da sequência, consulta gravada, evento no calendário e
        ``med_scheduling.appointment_booked`` com a pessoa externa como ator; a mesma chave devolve
        a mesma consulta.
        """
        key = common.key(idempotency_key)
        starts_at = _aware(starts_at, "starts_at")
        patient = _portal_patient(actor, patient_id)
        sysid = common.deterministic_id("portal-appointment", actor, key)
        existing = Appointment.objects.filter(pk=sysid).first()
        if existing is not None:
            if existing.patient_id != patient.sysid:
                raise NotFound()
            return appointment_info(existing)
        if patient.status != "active":
            raise Conflict("patient_inactive", gettext("O paciente não está ativo."))
        if patient.processing_restricted:
            raise Conflict("processing_restricted", gettext("O tratamento dos dados deste paciente está restrito."))
        return appointment_info(_book_online(actor, sysid, patient.sysid, schedule_id, appointment_type_id, starts_at))

    @service_method(read_only=False, since="0.26.0", allow_system=True)
    def book_by_patient(
        self,
        *,
        actor: Any,
        schedule_id: UUID,
        appointment_type_id: UUID,
        patient_id: UUID,
        starts_at: datetime,
        idempotency_key: str,
    ) -> AppointmentInfo:
        """Book the slot a patient chose from a conversation with the clinic (#439), as in ``book_external``.

        For the app that identified the patient (by the phone that wrote, for example) and offered
        the slots of ``public_slots``. The same schedule lock, the same limits and the same marks
        as the portal's booking; the appointment is booked by the patient (``booked_via``
        "patient_link"). The same key for the same patient returns the same appointment.
        Autorização: só em ``system_context`` (``actor=None``), pela publicação da agenda e do tipo.
        Erros: Forbidden com um ator; NotFound para agenda ou tipo não publicado ou chave de outro
        paciente; InvalidInput para horário sem fuso ou chave inválida; Conflict("slot_unavailable"),
        Conflict("rate_limited"), Conflict("patient_inactive") para paciente inativo, restrito,
        anonimizado ou de outra organização.
        Efeitos: código da sequência, consulta gravada, evento no calendário e
        ``med_scheduling.appointment_booked``.
        """
        from applications.med_patients.service_api import PatientService

        _system_only(actor)
        key = common.key(idempotency_key)
        starts_at = _aware(starts_at, "starts_at")
        patient = as_uuid(patient_id, field="patient_id")
        sysid = common.deterministic_id("patient-appointment", None, key)
        existing = Appointment.objects.filter(pk=sysid).first()
        if existing is not None:
            if existing.patient_id != patient:
                raise NotFound()
            return appointment_info(existing)
        if not PatientService().notice_candidates(actor=None, patient_ids=(patient,)):
            raise Conflict("patient_inactive", gettext("O paciente não está ativo."))
        row = _book_online(None, sysid, patient, schedule_id, appointment_type_id, starts_at)
        row.booked_via = Appointment.Via.PATIENT_LINK
        row.save(update_fields={"booked_via"})
        return appointment_info(row)

    @service_method(read_only=True, since="0.26.0", allow_system=True)
    def patient_appointments(self, *, actor: Any, patient_id: UUID) -> tuple[AppointmentInfo, ...]:
        """The future live appointments of a patient (#439), earliest first, at most 20.

        For the app that talks with the patient and offers to move one: the schedule and the kind
        of each are the ones ``public_schedules`` names, when published.
        Autorização: só em ``system_context`` (``actor=None``).
        Erros: Forbidden com um ator; InvalidInput para identificador inválido.
        Efeitos: nenhum.
        """
        from django.utils import timezone as dj_timezone

        from .transitions import LIVE

        _system_only(actor)
        patient = as_uuid(patient_id, field="patient_id")
        rows = Appointment.objects.filter(
            patient_id=patient, status__in=LIVE, starts_at__gt=dj_timezone.now()
        ).order_by("starts_at", "sysid")[:20]
        return tuple(appointment_info(row) for row in rows)

    @service_method(read_only=False, since="0.26.0", allow_system=True)
    def reschedule_by_patient(
        self, *, actor: Any, appointment_id: UUID, patient_id: UUID, starts_at: datetime, expected_starts_at: datetime
    ) -> AppointmentInfo:
        """Move the patient's appointment to a slot they chose from a conversation (#439), in the same schedule.

        Only a future appointment, scheduled or confirmed, of that patient, on a schedule and of a
        kind still published, to a slot ``public_slots`` offers; ``expected_starts_at`` is the
        start the patient saw, and a moved appointment is refused. As ``reschedule`` in the same
        schedule: the time left stays in a line of its own, the appointment goes back to
        "agendada", and the same choice again returns it unchanged. The slot the appointment holds
        counts as taken: a move that overlaps its own current time is not offered.
        Autorização: só em ``system_context`` (``actor=None``), pela publicação da agenda e do tipo.
        Erros: Forbidden com um ator; NotFound para consulta de outro paciente ou de outra
        organização, agenda ou tipo não publicado; InvalidInput para horário sem fuso;
        Conflict("stale") para consulta já mudada, Conflict("invalid_transition") para consulta que
        não está agendada nem confirmada ou já começou, Conflict("slot_unavailable").
        Efeitos: atualiza a consulta e o evento do calendário e publica
        ``med_scheduling.appointment_rescheduled``.
        """
        from datetime import timedelta
        from zoneinfo import ZoneInfo

        from django.utils import timezone as dj_timezone

        from .transitions import CONFIRMED, SCHEDULED

        _system_only(actor)
        starts_at = _aware(starts_at, "starts_at")
        expected = _aware(expected_starts_at, "expected_starts_at")
        patient = as_uuid(patient_id, field="patient_id")
        seen = Appointment.objects.filter(pk=as_uuid(appointment_id, field="appointment_id")).first()
        if seen is None or seen.patient_id != patient:
            raise NotFound()
        schedule = _published_schedule(seen.schedule_id, lock=True)
        row = Appointment.objects.select_for_update(of=("self",)).select_related("appointment_type").get(pk=seen.pk)
        if row.starts_at == starts_at and row.status == SCHEDULED:
            return appointment_info(row)
        if row.starts_at != expected:
            raise Conflict("stale", gettext("A consulta mudou desde a escolha."))
        if row.status not in (SCHEDULED, CONFIRMED) or row.mode != Mode.BOOKED or row.starts_at <= dj_timezone.now():
            raise Conflict("invalid_transition", gettext("Esta consulta não pode mais ser remarcada."))
        kind, duration = _published_kind(None, schedule, row.appointment_type_id)
        minutes = _planned(row)
        day = starts_at.astimezone(ZoneInfo(schedule.practice.timezone)).date()
        ends_at = starts_at + timedelta(minutes=minutes)
        if minutes != duration or (starts_at, ends_at) not in _public_free(None, schedule, kind, duration, day, day):
            raise Conflict("slot_unavailable", gettext("Este horário não está mais livre."))
        before = (row.schedule_id, row.starts_at, row.ends_at, str(row.mode))
        _record_move(row, *before, dj_timezone.now())
        common.apply_changes(row, {"starts_at": starts_at, "ends_at": ends_at, "status": SCHEDULED})
        _project(None, row, schedule)
        _publish(None, "rescheduled", row)
        return appointment_info(row)

    @service_method(read_only=True, since="0.23.0", allow_external=True)
    def portal_appointments(self, *, actor: Any) -> tuple[PortalAppointment, ...]:
        """The appointments of the patients the person acts for: the future ones and the last 30 days (#416).

        Earliest first, at most 50. The patients are the ones the portal app links to the person
        (``register_portal_patients``); a kind marked discreet shows without its name.
        Autorização: só no portal, pelo vínculo do paciente; nenhuma concessão na agenda.
        Erros: Forbidden fora do portal; NotFound sem acesso externo ativo.
        Efeitos: nenhum.
        """
        from datetime import timedelta

        from django.utils import timezone as dj_timezone

        from applications.med_patients.service_api import PatientService

        patients = tuple(item.sysid for item in PatientService().portal_patients(actor=actor, scope="appointments"))
        if not patients:
            return ()
        since = dj_timezone.now() - timedelta(days=PORTAL_PAST_DAYS)
        rows = (
            Appointment.objects.filter(patient_id__in=patients, ends_at__gte=since)
            .select_related("schedule", "schedule__professional", "appointment_type")
            .order_by("starts_at", "sysid")[:PORTAL_APPOINTMENTS]
        )
        return tuple(_portal_appointment(row) for row in rows)

    @service_method(read_only=False, since="0.1.0")
    def reschedule(
        self,
        *,
        actor: Any,
        appointment_id: UUID,
        starts_at: datetime,
        expected_revision: int,
        schedule_id: UUID | None = None,
        idempotency_key: str | None = None,
        fit_in: bool | None = None,
        mode: str | None = None,
        notify_patient: bool = False,
    ) -> AppointmentInfo:
        """Move an appointment to another time (same duration), with CAS; to another schedule, a new one.

        In the same schedule the appointment keeps its code and goes back to "agendada"; to another
        schedule the current one is cancelled ("remarcada") and a new one is booked pointing to it.
        Each move keeps the schedule and the time left behind in a line of its own
        (``AppointmentDetail.moves``, #206); the new appointment of a move to another schedule gets
        the lines of the old one too. The target schedule must take the kind (``type_not_allowed``).
        It stays the fit-in or the regular appointment it was, unless ``fit_in`` says otherwise, and
        in the mode it had, unless ``mode`` says otherwise: to "walk_in", ``starts_at`` is an instant
        of the walk-in period it goes to, as in ``book``. A walk-in appointment whose patient already
        arrived is not moved, nor is an arrived one moved into a session: the queue keeps its numbers.
        The schedules are locked before the appointment, in the order of their ids.
        ``notify_patient`` (#462) queues a notice of the new time: a job asks the patients app to send it,
        which checks consent and channel then; nothing goes while the caller waits.
        Autorização: alteração na agenda atual (e na nova, quando outra).
        Erros: NotFound; Forbidden; InvalidInput; Conflict("stale_revision", "invalid_transition",
        "slot_unavailable", "mode_mismatch", "session_full", "room_unavailable"; "type_not_allowed"
        quando a agenda de destino não atende o tipo, ou não naquele modo ou período).
        Efeitos: atualiza (ou cancela e cria) a consulta e os eventos do calendário (o da consulta
        ou o da sessão de onde sai e o da sessão aonde chega) e publica ``appointment_rescheduled``
        (ou ``appointment_cancelled`` e ``appointment_booked``). Apaga a marca de ``mark_contact`` e, com
        ``notify_patient``, enfileira o aviso na mesma transação.
        """
        from datetime import timedelta

        from . import calendar_bridge
        from .transitions import ARRIVED, CANCELLED, CONFIRMED, LIVE, SCHEDULED

        starts_at = _aware(starts_at, "starts_at")
        if fit_in is not None and type(fit_in) is not bool:
            raise InvalidInput({"fit_in": [gettext("Informe se é encaixe com verdadeiro ou falso.")]})
        if mode is not None:
            _check_mode(mode)
        _check_flag(notify_patient, "notify_patient")
        # Read without a lock only to learn the schedule (it never changes), so that every operation
        # locks in the same order: the schedules by id, then the appointment.
        seen = _appointment(actor, appointment_id, write=True)
        common.check_revision(seen, expected_revision)
        target_id = seen.schedule_id if schedule_id is None else as_uuid(schedule_id, field="schedule_id")
        locked = {pk: _schedule(actor, pk, write=True, lock=True) for pk in sorted({seen.schedule_id, target_id})}
        row = _appointment(actor, appointment_id, write=True, lock=True)
        common.check_revision(row, expected_revision)
        if row.status not in LIVE or row.status == "in_progress":
            raise Conflict("invalid_transition", gettext("Esta consulta não pode mais ser remarcada."))
        target_mode = str(row.mode) if mode is None else mode
        if row.status == ARRIVED and WALK_IN in (row.mode, target_mode):
            raise Conflict(
                "invalid_transition",
                gettext("O paciente já chegou: na ordem de chegada a consulta não é remarcada."),
            )
        minutes = _planned(row)
        as_fit_in = row.is_fit_in if fit_in is None else fit_in
        left = (str(row.mode), row.starts_at)
        before = (row.schedule_id, row.starts_at, row.ends_at, str(row.mode))
        if target_id != row.schedule_id:
            from django.utils import timezone as dj_timezone

            row.status = CANCELLED
            row.cancel_reason = Appointment.CancelReason.RESCHEDULED
            row.cancelled_at = dj_timezone.now()
            row.cancelled_via = Appointment.Via.STAFF
            row.save(update_fields={"status", "cancel_reason", "cancelled_at", "cancelled_via"})
            if left[0] == WALK_IN:
                _project_session(actor, locked[row.schedule_id], left[1])
            else:
                calendar_bridge.remove_event(actor, source_key=str(row.pk))
            moved = _book(
                actor,
                schedule_id=target_id,
                patient_id=row.patient_id,
                appointment_type_id=row.appointment_type_id,
                starts_at=starts_at,
                duration_minutes=minutes,
                fit_in=as_fit_in,
                notes=row.notes,
                payment_kind=row.payment_kind,
                room_id=None,
                idempotency_key=idempotency_key or f"reschedule:{row.pk}:{starts_at.isoformat()}",
                rescheduled_from=row,
                mode=target_mode,
                modality=row.modality,
                # The card it was booked by goes with it, as the payment does (#207).
                coverage_id=row.coverage_id,
                coverage_checked=True,
            )
            # The cancellation names the new appointment (#297): a consumer tells a move from a cancellation.
            row.rescheduled_to = moved
            row.save(update_fields={"rescheduled_to"})
            _publish(actor, "cancelled", row)
            if moved.rescheduled_from_id == row.pk and not _moves(moved).exists():
                # The new appointment keeps the history of the old one, and this move (#206).
                for earlier in _moves(row):
                    _record_move(
                        moved,
                        earlier.from_schedule_id,
                        earlier.from_starts_at,
                        earlier.from_ends_at,
                        earlier.from_mode,
                        earlier.moved_at,
                    )
                _record_move(moved, *before, dj_timezone.now())
            if notify_patient:
                _tell_new_time(actor, appointment_info(moved))
            return appointment_info(moved)
        schedule = locked[row.schedule_id]
        kind = row.appointment_type
        if target_mode != row.mode and _type_duration(actor, schedule, kind, mode=target_mode) is None:
            raise _type_not_taken(target_mode)
        if target_mode == WALK_IN:
            period = _session_for(actor, schedule, starts_at)
            _check_session(actor, schedule, kind, period, minutes, fit_in=as_fit_in, room=row.room, ignore=row.pk)
            starts_at, ends_at = period.starts_at, period.ends_at
        else:
            ends_at = starts_at + timedelta(minutes=minutes)
            _check_interval(actor, schedule, kind, starts_at, ends_at, fit_in=as_fit_in, room=row.room, ignore=row.pk)
        values = {
            "starts_at": starts_at,
            "ends_at": ends_at,
            "is_fit_in": as_fit_in,
            "mode": target_mode,
            "duration_minutes": minutes,
            # The number belongs to the session the appointment leaves.
            "arrival_number": None,
            # Told of the change (#462): settled by the new time.
            "contact_outcome": "",
            "contacted_at": None,
        }
        if row.status == CONFIRMED:
            values["status"] = SCHEDULED
        if (starts_at, ends_at, target_mode) != (row.starts_at, row.ends_at, str(row.mode)):
            from django.utils import timezone as dj_timezone

            # The time it leaves stays in a line of its own (#206): the change never erases it.
            _record_move(row, *before, dj_timezone.now())
        common.apply_changes(row, values)
        if left[0] == WALK_IN:
            _project_session(actor, schedule, left[1])
        elif target_mode == WALK_IN:
            calendar_bridge.remove_event(actor, source_key=str(row.pk))
        _project(actor, row, schedule)
        _publish(actor, "rescheduled", row)
        if notify_patient:
            _tell_new_time(actor, appointment_info(row))
        return appointment_info(row)

    @service_method(read_only=False, since="0.1.0")
    def cancel(
        self, *, actor: Any, appointment_id: UUID, reason: str, expected_revision: int, note: str = ""
    ) -> AppointmentInfo:
        """Cancel an appointment (scheduled, confirmed or arrived), with CAS.

        Autorização: alteração na agenda.
        Erros: NotFound; Forbidden; InvalidInput para motivo desconhecido ou observação acima de 200
        caracteres; Conflict("stale_revision", "invalid_transition").
        Efeitos: grava a situação e o motivo, remove o evento do calendário (o de uma consulta de
        ordem de chegada é o da sessão, que passa a contar uma a menos e some com a última) e
        publica ``med_scheduling.appointment_cancelled``. O número de chegada fica com a cancelada.
        """
        from django.utils import timezone

        from . import calendar_bridge, transitions

        if reason not in Appointment.CancelReason.values:
            raise InvalidInput({"reason": [gettext("Motivo desconhecido.")]})
        if len(str(note)) > 200:
            raise InvalidInput({"note": [gettext("Texto longo demais.")]})
        schedule, row = _locked(actor, appointment_id, expected_revision)
        try:
            state = transitions.target("cancel", row.status)
        except transitions.InvalidTransition:
            raise Conflict("invalid_transition", gettext("Esta consulta não pode ser cancelada.")) from None
        common.apply_changes(
            row,
            {
                "status": state,
                "cancel_reason": reason,
                "cancel_note": str(note).strip(),
                "cancelled_at": timezone.now(),
                "cancelled_via": Appointment.Via.STAFF,
            },
        )
        if row.mode == WALK_IN:
            _project_session(actor, schedule, row.starts_at)
        else:
            calendar_bridge.remove_event(actor, source_key=str(row.pk))
        _publish(actor, "cancelled", row)
        return appointment_info(row)

    @service_method(read_only=True, since="0.1.0")
    def appointment(self, *, actor: Any, appointment_id: UUID) -> AppointmentDetail:
        """One appointment with its notes, the times of each state and where it was before each reschedule.

        Autorização: leitura da agenda.
        Erros: NotFound para consulta inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        pk = as_uuid(appointment_id, field="appointment_id")
        return request_memo(DETAIL_MEMO, pk, lambda: _details(actor, [_appointment(actor, pk)])[pk])

    @service_method(read_only=True, since="0.32.0")
    def patient_appointments_summary(self, *, actor: Any, patient_id: UUID) -> PatientAppointmentsInfo:
        """What the patient's summary says of the agenda, on the schedules the actor reads (#461).

        ``upcoming`` is the first appointment booked or confirmed that is not over; ``upcoming_writable``
        whether the actor may reschedule or cancel it. ``recent`` are the last three that already began,
        or whose patient already arrived, newest first, without the cancelled ones; ``no_shows`` how many
        times the patient missed an appointment in the last 365 days. Never the notes nor the priority mark.
        Autorização: leitura do paciente e de cada agenda.
        Erros: NotFound para paciente inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        from django.db.models import Q
        from django.utils import timezone as dj_timezone

        from applications.med_patients.service_api import PatientService
        from skeleton.access.policies import authorized_queryset

        patient = PatientService().summary(actor=actor, patient_id=as_uuid(patient_id, field="patient_id"))
        now = dj_timezone.now()
        status = Appointment.Status
        rows = authorized_queryset(Appointment, user=actor, action="read").filter(patient_id=patient.sysid)
        upcoming = (
            rows.filter(status__in=(status.SCHEDULED, status.CONFIRMED), ends_at__gt=now)
            .order_by("starts_at", "sysid")
            .first()
        )
        recent = rows.exclude(status=status.CANCELLED).filter(
            Q(starts_at__lte=now) | Q(status__in=(status.ARRIVED, status.IN_PROGRESS))
        )
        if upcoming is not None:
            recent = recent.exclude(pk=upcoming.pk)
        return PatientAppointmentsInfo(
            upcoming=appointment_info(upcoming) if upcoming is not None else None,
            upcoming_writable=upcoming is not None and upcoming.schedule_id in _writable_schedule_ids(actor),
            recent=tuple(appointment_info(row) for row in recent.order_by("-starts_at", "-sysid")[:3]),
            no_shows=rows.filter(status=status.NO_SHOW, starts_at__gte=now - timedelta(days=365)).count(),
        )

    @service_method(read_only=True, since="0.12.0")
    def appointments_by_id(self, *, actor: Any, appointment_ids: tuple[UUID, ...]) -> tuple[AppointmentInfo, ...]:
        """Up to 50 appointments by id in one read (#310), in the order asked: what ``appointment`` gives
        in ``appointment`` for each.

        An appointment that does not exist, is of another organization or that the actor does not
        read is left out, the same way for the three; one repeated in ``appointment_ids`` comes once.
        Autorização: leitura de cada agenda.
        Erros: InvalidInput para mais de 50 identificadores ou identificador inválido.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        if not isinstance(appointment_ids, tuple) or len(appointment_ids) > MAX_APPOINTMENTS_BY_ID:
            raise InvalidInput({"appointment_ids": [gettext("Informe até 50 consultas.")]})
        wanted = list(dict.fromkeys(as_uuid(item, field="appointment_ids") for item in appointment_ids))
        if not wanted:
            return ()
        rows = {
            row.pk: row for row in authorized_queryset(Appointment, user=actor, action="read").filter(pk__in=wanted)
        }
        return tuple(appointment_info(rows[pk]) for pk in wanted if pk in rows)

    @service_method(read_only=True, since="0.20.0")
    def patients_day(
        self, *, actor: Any, patient_ids: tuple[UUID, ...], on: date | None = None
    ) -> tuple[PatientDayInfo, ...]:
        """Most relevant scheduling situation on ``on`` (default: clinic's today) for up to 20 patients (#393).

        Checks today's readable appointments (in progress, arrived, scheduled/confirmed, completed,
        no-show), then upcoming scheduled/confirmed appointments in the next 7 days, and finally
        active waitlist entries. Cancelled appointments are ignored; between two appointments in
        the same situation the one closest to now wins. Returns only patients with a situation, in
        the order asked, never carrying appointment type, reason, professional or room.
        Autorização: leitura de cada agenda (e do consultório para a lista de espera).
        Erros: InvalidInput para mais de 20 pacientes, identificador inválido ou data inválida.
        Efeitos: nenhum.
        """
        from datetime import time, timedelta
        from zoneinfo import ZoneInfo

        from django.core.exceptions import PermissionDenied
        from django.db.models import DateTimeField, UUIDField, Value
        from django.utils import timezone as dj_timezone

        from applications.med_patients.service_api import clinic_timezone, clinic_today
        from skeleton.access.policies import authorized_queryset

        if not isinstance(patient_ids, tuple) or len(patient_ids) > 20:
            raise InvalidInput({"patient_ids": [gettext("Informe até 20 pacientes.")]})
        wanted = tuple(dict.fromkeys(as_uuid(item, field="patient_ids") for item in patient_ids))
        if on is not None and (not isinstance(on, date) or isinstance(on, datetime)):
            raise InvalidInput({"on": [gettext("Informe uma data.")]})
        if not wanted:
            return ()
        day = clinic_today(actor=actor) if on is None else on
        zone = ZoneInfo(clinic_timezone(actor=actor).name)
        day_start = datetime.combine(day, time.min, tzinfo=zone)
        day_end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone)
        horizon_end = datetime.combine(day + timedelta(days=8), time.min, tzinfo=zone)
        actor_pk = getattr(actor, "pk", None)

        def load() -> tuple[PatientDayInfo, ...]:
            now = dj_timezone.now()
            rows = (
                authorized_queryset(Appointment, user=actor, action="read")
                .filter(patient_id__in=wanted, starts_at__gte=day_start, starts_at__lt=horizon_end)
                .exclude(status=Appointment.Status.CANCELLED)
                .values_list(
                    "pk",
                    "patient_id",
                    "status",
                    "starts_at",
                    "arrived_at",
                    "started_at",
                    "completed_at",
                    "schedule__professional__user_id",
                )
            )
            # The two sources have different access parents. Authorize each independently,
            # then read them together, including patients with only a waitlist entry.
            try:
                waiting = authorized_queryset(WaitlistEntry, user=actor, action="read")
            except PermissionDenied:
                pass  # No practice access: readable appointments still contribute.
            else:
                no_time = Value(None, output_field=DateTimeField())
                rows = rows.union(
                    waiting.filter(patient_id__in=wanted, status=WaitlistEntry.Status.WAITING).values_list(
                        "pk",
                        "patient_id",
                        "status",
                        no_time,
                        no_time,
                        no_time,
                        no_time,
                        Value(None, output_field=UUIDField()),
                    ),
                    all=True,
                )
            best: dict[UUID, tuple[tuple[int, float, datetime, str], PatientDayInfo]] = {}
            for pk, patient_id, status, starts_at, arrived_at, started_at, completed_at, prof_user_id in rows:
                if starts_at is None:  # Only waitlist entries lack a start time. Any appointment outranks them.
                    best.setdefault(
                        patient_id, ((6, 0.0, day_start, str(pk)), PatientDayInfo(patient_id, "waitlist", None))
                    )
                    continue
                if starts_at < day_end:
                    if status == Appointment.Status.IN_PROGRESS:
                        rank, situation, at = 0, "in_progress", started_at or starts_at
                    elif status == Appointment.Status.ARRIVED:
                        rank, situation, at = 1, "arrived", arrived_at or starts_at
                    elif status in (Appointment.Status.SCHEDULED, Appointment.Status.CONFIRMED):
                        rank, situation, at = 2, "today", starts_at
                    elif status == Appointment.Status.COMPLETED:
                        rank, situation, at = 3, "completed", completed_at or starts_at
                    elif status == Appointment.Status.NO_SHOW:
                        rank, situation, at = 4, "no_show", None
                    else:
                        continue
                elif status in (Appointment.Status.SCHEDULED, Appointment.Status.CONFIRMED):
                    rank, situation, at = 5, "upcoming", starts_at
                else:
                    continue
                order = (rank, abs((starts_at - now).total_seconds()), starts_at, str(pk))
                current = best.get(patient_id)
                if current is None or order < current[0]:
                    best[patient_id] = (
                        order,
                        PatientDayInfo(
                            patient_id=patient_id,
                            situation=situation,
                            at=as_utc(at) if at is not None else None,
                            own_schedule=actor_pk is not None and prof_user_id == actor_pk,
                        ),
                    )
            return tuple(info for _, info in best.values())

        batch = request_memo("med_scheduling.patients_day", (frozenset(wanted), day, actor_pk), load)
        by_patient = {info.patient_id: info for info in batch}
        return tuple(by_patient[pk] for pk in wanted if pk in by_patient)

    @service_method(read_only=True, since="0.20.0")
    def schedules_day(
        self, *, actor: Any, schedule_ids: tuple[UUID, ...], on: date | None = None
    ) -> tuple[ScheduleDayInfo, ...]:
        """Day summary for up to 20 readable schedules (#393): ownership by the actor and waiting count.

        Autorização: leitura de cada agenda.
        Erros: InvalidInput para mais de 20 agendas, identificador inválido ou data inválida.
        Efeitos: nenhum.
        """
        from datetime import time, timedelta
        from zoneinfo import ZoneInfo

        from django.db.models import Count, OuterRef, Subquery

        from applications.med_patients.service_api import clinic_timezone, clinic_today
        from skeleton.access.policies import authorized_queryset

        if not isinstance(schedule_ids, tuple) or len(schedule_ids) > 20:
            raise InvalidInput({"schedule_ids": [gettext("Informe até 20 agendas.")]})
        wanted = tuple(dict.fromkeys(as_uuid(item, field="schedule_ids") for item in schedule_ids))
        if on is not None and (not isinstance(on, date) or isinstance(on, datetime)):
            raise InvalidInput({"on": [gettext("Informe uma data.")]})
        if not wanted:
            return ()
        day = clinic_today(actor=actor) if on is None else on
        zone = ZoneInfo(clinic_timezone(actor=actor).name)
        day_start = datetime.combine(day, time.min, tzinfo=zone)
        day_end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone)
        actor_pk = getattr(actor, "pk", None)

        def load() -> tuple[ScheduleDayInfo, ...]:
            arrivals = (
                authorized_queryset(Appointment, user=actor, action="read")
                .filter(
                    schedule_id=OuterRef("pk"),
                    starts_at__gte=day_start,
                    starts_at__lt=day_end,
                    status=Appointment.Status.ARRIVED,
                )
                .order_by()
                .values("schedule_id")
                .annotate(total=Count("pk"))
                .values("total")
            )
            readable = (
                authorized_queryset(Schedule, user=actor, action="read")
                .filter(pk__in=wanted)
                .values_list("pk", "professional__user_id", Subquery(arrivals))
            )
            return tuple(
                ScheduleDayInfo(
                    schedule_id=pk,
                    waiting_count=count or 0,
                    own_schedule=actor_pk is not None and user_id == actor_pk,
                )
                for pk, user_id, count in readable
            )

        batch = request_memo("med_scheduling.schedules_day", (frozenset(wanted), day, actor_pk), load)
        by_schedule = {info.schedule_id: info for info in batch}
        return tuple(by_schedule[pk] for pk in wanted if pk in by_schedule)

    @service_method(read_only=True, since="0.1.0")
    def appointments(
        self,
        *,
        actor: Any,
        schedule_id: UUID | None = None,
        patient_id: UUID | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        status: str | None = None,
        cursor: str | None = None,
        page_size: int = 50,
        modality: str | None = None,
        code: str = "",
    ) -> Page[AppointmentInfo]:
        """Appointments of the schedules the actor reads, by start time, filtered.

        ``modality`` ("in_person" or "telehealth") keeps only the appointments seen that way;
        ``code`` the appointment of that number (``A0000123``, case ignored; #315).
        Autorização: leitura de cada agenda.
        Erros: InvalidInput para filtro, número, cursor ou tamanho de página inválidos.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        rows = authorized_queryset(Appointment, user=actor, action="read")
        if not isinstance(code, str) or len(code) > 20:
            raise InvalidInput({"code": [gettext("Use até 20 caracteres.")]})
        if code.strip():
            rows = rows.filter(code=code.strip().upper())
        if schedule_id is not None:
            rows = rows.filter(schedule_id=as_uuid(schedule_id, field="schedule_id"))
        if patient_id is not None:
            rows = rows.filter(patient_id=as_uuid(patient_id, field="patient_id"))
        if start is not None:
            rows = rows.filter(ends_at__gt=_aware(start, "start"))
        if end is not None:
            rows = rows.filter(starts_at__lt=_aware(end, "end"))
        if status is not None:
            if status not in Appointment.Status.values:
                raise InvalidInput({"status": [gettext("Situação desconhecida.")]})
            rows = rows.filter(status=status)
        if modality is not None:
            if modality not in Modality.values:
                raise InvalidInput({"modality": [gettext("Modalidade desconhecida.")]})
            rows = rows.filter(modality=modality)
        return paginate(rows, convert=appointment_info, cursor=cursor, page_size=page_size, key=("starts_at", "sysid"))

    @service_method(read_only=True, since="0.1.0")
    def day(self, *, actor: Any, date: date, schedule_ids: tuple[UUID, ...] | None = None) -> tuple[DayAgenda, ...]:
        """The appointments and free slots of one local day, for every schedule the actor reads.

        The free slots are those of every window of booked time of the day, whatever the kinds a
        window is restricted to; each slot says the kinds of its window. ``taken`` are the times of
        the grid a live appointment covers without starting on them. ``sessions`` are the walk-in
        sessions of the day with their queues. The number of queries does not grow with the number
        of appointments or of windows.
        Autorização: leitura de cada agenda.
        Erros: InvalidInput para data inválida ou mais de 20 agendas.
        Efeitos: nenhum.
        """
        from django.utils import timezone as dj_timezone

        day = date
        if not isinstance(day, type(dj_timezone.localdate())):
            raise InvalidInput({"date": [gettext("Informe uma data.")]})
        return _agenda_days(actor, day, day, schedule_ids)

    @service_method(read_only=True, since="0.12.0")
    def days(
        self, *, actor: Any, start_date: date, end_date: date, schedule_ids: tuple[UUID, ...] | None = None
    ) -> tuple[DayAgenda, ...]:
        """``day`` for every local day between two dates (inclusive, at most 31), read once for all of them (#309).

        Day by day in order, and in each day the agendas ``day`` gives for that date; ``day`` of each
        says its date. No schedule readable: empty. The number of queries does not grow with the
        number of days.
        Autorização: leitura de cada agenda.
        Erros: InvalidInput para datas inválidas, intervalo invertido ou acima de 31 dias, ou mais de 20 agendas.
        Efeitos: nenhum.
        """
        from django.utils import timezone as dj_timezone

        kind = type(dj_timezone.localdate())
        if not isinstance(start_date, kind) or not isinstance(end_date, kind) or end_date < start_date:
            raise InvalidInput({"end_date": [gettext("O fim precisa ser depois do início.")]})
        if (end_date - start_date).days >= MAX_AGENDA_DAYS:
            raise InvalidInput({"end_date": [gettext("Consulte no máximo 31 dias por vez.")]})
        return _agenda_days(actor, start_date, end_date, schedule_ids)

    @service_method(read_only=True, since="0.32.0")
    def to_reschedule(self, *, actor: Any, limit: int = 200) -> tuple[BlockedAppointment, ...]:
        """The appointments still to happen that a block of their schedule covers, the nearest first (#460).

        Only of the schedules the actor books in: who only reads one does not resolve it. An
        appointment leaves the list when it is moved or cancelled, or when the block is removed.
        Autorização: alteração em cada agenda.
        Erros: InvalidInput para ``limit`` fora de 1 a 200.
        Efeitos: nenhum.
        """
        if type(limit) is not int or not 1 <= limit <= 200:
            raise InvalidInput({"limit": [gettext("Informe um limite de 1 a 200.")]})
        writable = _writable_schedule_ids(actor)
        if not writable:
            return ()
        found = _with_block(actor, _upcoming_in(actor, writable)).filter(block_id__isnull=False)
        rows = list(found.order_by("starts_at", "sysid")[:limit])
        blocks = _blocks_by_id(actor, [row.block_id for row in rows])
        return tuple(
            BlockedAppointment(appointment_info(row), block.pk, as_utc(block.starts_at), as_utc(block.ends_at))
            for row in rows
            if (block := blocks.get(row.block_id)) is not None
        )

    @service_method(read_only=True, since="0.32.0")
    def rescheduling(
        self, *, actor: Any, schedule_id: UUID | None = None, limit: int = 200
    ) -> tuple[RescheduleEntry, ...]:
        """Everybody who needs another time, the nearest first (#462): the list "A remarcar".

        The appointments still to happen that a block covers, as ``to_reschedule``, and those in the
        schedule of a professional who was deactivated, with the mark of who was already told
        (``mark_contact``). Only of the schedules the actor books in; ``schedule_id`` keeps one. A row
        leaves the list when the appointment is moved out, cancelled or over, when the block is removed or
        when the professional comes back.
        Autorização: alteração em cada agenda.
        Erros: InvalidInput para ``limit`` fora de 1 a 200 ou agenda inválida.
        Efeitos: nenhum.
        """
        from django.db.models import Q

        if type(limit) is not int or not 1 <= limit <= 200:
            raise InvalidInput({"limit": [gettext("Informe um limite de 1 a 200.")]})
        writable = _writable_schedule_ids(actor)
        if schedule_id is not None:
            writable &= {as_uuid(schedule_id, field="schedule_id")}
        if not writable:
            return ()
        rows = list(
            _with_block(actor, _upcoming_in(actor, writable))
            .filter(Q(block_id__isnull=False) | Q(schedule__professional__is_active=False))
            .select_related("schedule__professional")
            .order_by("starts_at", "sysid")[:limit]
        )
        blocks = _blocks_by_id(actor, [row.block_id for row in rows])
        entries = []
        for row in rows:
            professional = row.schedule.professional
            gone = professional is not None and not professional.is_active
            block = None if gone else blocks.get(row.block_id)
            if not gone and block is None:
                continue
            # A mark from before the block was of another change: this one is still to be told.
            counts = row.contacted_at is not None and (block is None or row.contacted_at >= block.created_at)
            entries.append(
                RescheduleEntry(
                    appointment_info(row),
                    "professional" if gone else "block",
                    block_info(block) if block is not None else None,
                    row.schedule.professional_id,
                    row.contact_outcome if counts else "",
                    as_utc(row.contacted_at) if counts else None,
                )
            )
        return tuple(entries)

    @service_method(read_only=False, since="0.32.0")
    def mark_contact(
        self, *, actor: Any, appointment_id: UUID, outcome: str, expected_revision: int
    ) -> AppointmentInfo:
        """Mark that the patient was told the time has to change, or did not answer (#462), with CAS.

        ``outcome`` is ``"told"``, ``"no_answer"`` or empty, which takes the mark back. It changes nothing
        of the appointment, sends nothing and goes away when the appointment is rescheduled.
        Autorização: alteração na agenda.
        Erros: NotFound; Forbidden; InvalidInput para resultado desconhecido; Conflict("stale_revision";
        "invalid_transition" para consulta que já chegou, acabou ou foi cancelada).
        Efeitos: grava o resultado e a hora (auditados pelo núcleo); nenhum evento.
        """
        from django.utils import timezone as dj_timezone

        if outcome not in ("", *Appointment.Contact.values):
            raise InvalidInput({"outcome": [gettext("Resultado do contato desconhecido.")]})
        row = _appointment(actor, appointment_id, write=True, lock=True)
        common.check_revision(row, expected_revision)
        if row.status not in ("scheduled", "confirmed"):
            raise Conflict("invalid_transition", gettext("Esta consulta não espera mais um novo horário."))
        common.apply_changes(row, {"contact_outcome": outcome, "contacted_at": dj_timezone.now() if outcome else None})
        return appointment_info(row)

    @service_method(read_only=True, since="0.32.0")
    def open_slot(self, *, actor: Any, date: date) -> OpenSlot | None:
        """The first free time of the day that somebody on the waitlist wants, with how many do (#460).

        In the schedules the actor books in; the entries fit as in ``waitlist_candidates``. Read once
        for the whole day, whatever the number of free times. ``None`` when nobody waiting fits any.
        Autorização: alteração em cada agenda e leitura do consultório.
        Erros: InvalidInput para data inválida.
        Efeitos: nenhum.
        """
        from django.db.models import Q
        from django.utils import timezone as dj_timezone

        from skeleton.access.policies import authorized_queryset

        day = date
        if not isinstance(day, type(dj_timezone.localdate())):
            raise InvalidInput({"date": [gettext("Informe uma data.")]})
        writable = _writable_schedule_ids(actor)
        waiting = (
            list(
                authorized_queryset(WaitlistEntry, user=actor, action="read")
                .filter(
                    Q(latest_date__isnull=True) | Q(latest_date__gte=day),
                    status=WaitlistEntry.Status.WAITING,
                    earliest_date__lte=day,
                )
                .select_related("appointment_type")[:200]
            )
            if writable
            else []
        )
        if not waiting:
            return None
        chosen = tuple(sorted(writable, key=str)[:20])
        timezone = self.practice(actor=actor).timezone
        free = sorted(
            (slot for agenda in _agenda_days(actor, day, day, chosen) for slot in agenda.free),
            key=lambda slot: (slot.starts_at, str(slot.schedule_id)),
        )
        for slot in free:
            minutes = int((slot.ends_at - slot.starts_at).total_seconds() // 60)
            fits = sum(
                1
                for row in waiting
                if row.schedule_id in (None, slot.schedule_id)
                and _fits_period(row.preferred_period, slot.starts_at, timezone)
                and (row.appointment_type is None or row.appointment_type.duration_minutes <= minutes)
            )
            if fits:
                return OpenSlot(slot.schedule_id, slot.starts_at, slot.ends_at, fits)
        return None

    @service_method(read_only=True, since="0.32.0")
    def period_counts(self, *, actor: Any, start_date: date, end_date: date) -> PeriodCounts:
        """How many appointments the days between two local dates have, by what became of them (#460).

        Inclusive, at most 366 days, on the schedules the actor reads: one query, whatever the number.
        Autorização: leitura de cada agenda.
        Erros: NotFound sem consultório legível; InvalidInput para datas inválidas, intervalo invertido
        ou acima de 366 dias.
        Efeitos: nenhum.
        """
        from django.db.models import Count, Q
        from django.utils import timezone as dj_timezone

        from skeleton.access.policies import authorized_queryset

        kind = type(dj_timezone.localdate())
        if not isinstance(start_date, kind) or not isinstance(end_date, kind) or end_date < start_date:
            raise InvalidInput({"end_date": [gettext("O fim precisa ser depois do início.")]})
        if (end_date - start_date).days >= 366:
            raise InvalidInput({"end_date": [gettext("Consulte no máximo 366 dias por vez.")]})
        start, end = _day_window(start_date, end_date, self.practice(actor=actor).timezone)
        found = (
            authorized_queryset(Appointment, user=actor, action="read")
            .filter(starts_at__gte=start, starts_at__lt=end)
            .aggregate(
                booked=Count("pk", filter=~Q(status="cancelled")),
                completed=Count("pk", filter=Q(status="completed")),
                no_show=Count("pk", filter=Q(status="no_show")),
                cancelled=Count("pk", filter=Q(status="cancelled")),
            )
        )
        return PeriodCounts(found["booked"], found["completed"], found["no_show"], found["cancelled"])

    @service_method(read_only=True, since="0.1.0")
    def day_plan(self, *, actor: Any, schedule_id: UUID, start_date: date, end_date: date) -> tuple[PeriodPlan, ...]:
        """The periods a schedule works between two local dates (inclusive, at most 62 days), with what is taken.

        Each period says its mode, its capacity, the kinds it takes (none: every kind of the
        schedule) and how many appointments and minutes it already holds.
        Autorização: leitura da agenda.
        Erros: NotFound para agenda ilegível; InvalidInput para intervalo invertido ou acima de 62 dias.
        Efeitos: nenhum.
        """
        from datetime import timedelta

        from skeleton.access.policies import authorized_queryset

        from . import plan
        from .transitions import CANCELLED

        if not isinstance(start_date, date) or not isinstance(end_date, date) or end_date < start_date:
            raise InvalidInput({"end_date": [gettext("O fim precisa ser depois do início.")]})
        if (end_date - start_date).days >= MAX_SLOT_DAYS:
            raise InvalidInput({"end_date": [gettext("Consulte no máximo 62 dias por vez.")]})
        schedule = _shown_schedule(actor, schedule_id)
        timezone = schedule.practice.timezone
        windows = _shown_windows(actor, schedule)
        start, end = _day_window(start_date, end_date, timezone)
        blocked = _shown_blocks(actor, schedule, start, end)
        rows = list(
            authorized_queryset(Appointment, user=actor, action="read")
            .filter(schedule=schedule, starts_at__lt=end, ends_at__gt=start, is_fit_in=False)
            .exclude(status=CANCELLED)
            .only("mode", "starts_at", "ends_at", "duration_minutes")
        )
        result: list[PeriodPlan] = []
        day = start_date
        while day <= end_date:
            result += _period_plans(schedule.pk, day, plan.periods_on(windows, day, timezone), rows, blocked)
            day += timedelta(days=1)
        return tuple(result)

    @service_method(read_only=True, since="0.1.0")
    def queue(self, *, actor: Any, schedule_id: UUID, date: date) -> tuple[QueueSession, ...]:
        """The walk-in sessions of a schedule on one local day, each with its queue.

        Who waits is in the call order: legal priority first, then the arrival number. The priority
        mark is sensitive and leaves only here and in the detail of an appointment. The patient is
        an id: the name comes from the patients service, for whoever reads the patient.
        Autorização: leitura da agenda.
        Erros: NotFound para agenda inexistente, de outra organização ou ilegível; InvalidInput para data inválida.
        Efeitos: nenhum.
        """
        from django.utils import timezone as dj_timezone

        from skeleton.access.policies import authorized_queryset

        from . import plan

        day = date
        if not isinstance(day, type(dj_timezone.localdate())):
            raise InvalidInput({"date": [gettext("Informe uma data.")]})
        schedule = _schedule(actor, schedule_id)
        timezone = schedule.practice.timezone
        start, end = _day_window(day, day, timezone)
        rows = authorized_queryset(Appointment, user=actor, action="read").filter(
            schedule=schedule, mode=WALK_IN, starts_at__gte=start, starts_at__lt=end
        )
        return _sessions(
            schedule.pk,
            day,
            plan.periods_on(_schedule_windows(actor, schedule), day, timezone),
            list(rows),
            _blocked(actor, schedule, start, end),
        )

    # ------------------------------------------------------------------ attendance

    @service_method(read_only=False, since="0.1.0")
    def confirm(self, *, actor: Any, appointment_id: UUID, expected_revision: int) -> AppointmentInfo:
        """Confirm a scheduled appointment, with CAS.

        Autorização: alteração na agenda.
        Erros: NotFound; Forbidden; Conflict("stale_revision", "invalid_transition").
        Efeitos: grava a situação, a hora e quem confirmou (``AppointmentDetail.confirmed_by_id``) e
        publica ``med_scheduling.appointment_confirmed``.
        """
        return appointment_info(_transition(actor, appointment_id, expected_revision, "confirm"))

    @service_method(read_only=False, since="0.1.0")
    def check_in(
        self,
        *,
        actor: Any,
        appointment_id: UUID,
        expected_revision: int,
        priority: bool = False,
        acknowledged: tuple[str, ...] | None = None,
    ) -> AppointmentInfo:
        """Register that the patient arrived, with CAS, and tell the professional.

        In a walk-in session the arrival takes the next number of the session, given with the
        schedule locked: a number is never repeated nor used again, even after a cancellation.
        ``priority`` marks the legal priority (Lei 10.048), which puts the patient ahead in the
        queue; False leaves the mark as it is (``set_priority`` takes it off). The mark is sensitive:
        it is in no event and in no notification.

        The arrival is registered only on the day of the appointment, on the practice's clock (#205):
        another day is ``Conflict("not_today")``. With ``acknowledged`` (the pages give it), a patient
        who already arrived for another appointment of the day, in a schedule the actor reads, is
        ``Conflict("arrived_elsewhere")`` (with the hour and the schedule) until it is acknowledged.
        Autorização: alteração na agenda.
        Erros: NotFound; Forbidden; InvalidInput para prioridade que não seja verdadeiro ou falso ou
        aviso desconhecido; Conflict("stale_revision", "invalid_transition", "not_today"; com
        ``acknowledged``, "arrived_elsewhere"), sem dar número.
        Efeitos: grava a situação, a hora, o número de chegada e a prioridade, publica
        ``med_scheduling.appointment_arrived`` e notifica o profissional da agenda (uma vez por
        consulta; a notificação leva o código, a hora e a situação, nunca o paciente nem a prioridade).
        """
        from . import queue

        _check_flag(priority, "priority")
        warned = _check_acknowledged(acknowledged)

        def arrival(schedule: Schedule, row: Appointment) -> dict[str, Any]:
            _check_arrival_day(actor, schedule, row, warned)
            values: dict[str, Any] = {"is_priority": row.is_priority or priority}
            if row.mode == WALK_IN:
                given = Appointment.all_objects.filter(schedule=schedule, mode=WALK_IN, starts_at=row.starts_at)
                values["arrival_number"] = queue.next_number(given.values_list("arrival_number", flat=True))
            return values

        row = _transition(actor, appointment_id, expected_revision, "check_in", extra=arrival)
        _notify_arrival(actor, row)
        return appointment_info(row)

    @service_method(read_only=False, since="0.2.0")
    def undo_check_in(self, *, actor: Any, appointment_id: UUID, expected_revision: int) -> AppointmentInfo:
        """Take back an arrival registered by mistake, with CAS, up to ``CHECK_IN_UNDO_MINUTES`` after it.

        The appointment goes back to the state before the arrival: "confirmada" when it had been
        confirmed, "agendada" otherwise, and the time of the arrival is cleared. In a walk-in
        session the number given stays used (the next arrival gets the one after it) and the
        appointment no longer shows it; the priority mark stays as it is (``set_priority``).
        Autorização: alteração na agenda, como registrar a chegada.
        Erros: NotFound; Forbidden; Conflict("stale_revision"; "invalid_transition" fora de
        aguardando; "undo_expired" depois do prazo).
        Efeitos: grava a situação e apaga a hora da chegada (auditado pelo núcleo) e publica
        ``med_scheduling.appointment_arrival_undone``, sem o paciente nem a prioridade.
        """
        from datetime import timedelta

        from django.utils import timezone

        from . import transitions

        _schedule_row, row = _locked(actor, appointment_id, expected_revision)
        try:
            transitions.target("undo_check_in", row.status)
        except transitions.InvalidTransition:
            raise Conflict("invalid_transition", gettext("Só se desfaz a chegada de quem está aguardando.")) from None
        if row.arrived_at is None or timezone.now() > row.arrived_at + timedelta(minutes=CHECK_IN_UNDO_MINUTES):
            raise Conflict(
                "undo_expired",
                gettext("O prazo de %(minutes)d minutos para desfazer a chegada terminou.")
                % {"minutes": CHECK_IN_UNDO_MINUTES},
            )
        state = transitions.undo_target(confirmed=row.confirmed_at is not None)
        common.apply_changes(row, {"status": state, "arrived_at": None})
        _publish(actor, transitions.EVENT_OF["undo_check_in"], row)
        return appointment_info(row)

    @service_method(read_only=False, since="0.1.0")
    def set_priority(
        self, *, actor: Any, appointment_id: UUID, priority: bool, expected_revision: int
    ) -> AppointmentInfo:
        """Set or take off the legal priority mark of an appointment not yet started, with CAS.

        The mark is sensitive: the answer does not carry it (``appointment`` and ``queue`` do).
        Autorização: alteração na agenda.
        Erros: NotFound; Forbidden; InvalidInput para prioridade que não seja verdadeiro ou falso;
        Conflict("stale_revision"; "invalid_transition" fora de agendada, confirmada ou aguardando).
        Efeitos: grava a marca; nenhum evento nem notificação.
        """
        from .transitions import ARRIVED, CONFIRMED, SCHEDULED

        _check_flag(priority, "priority")
        _schedule_row, row = _locked(actor, appointment_id, expected_revision)
        if row.status not in (SCHEDULED, CONFIRMED, ARRIVED):
            raise Conflict("invalid_transition", gettext("A prioridade só muda antes do atendimento começar."))
        common.apply_changes(row, {"is_priority": priority})
        return appointment_info(row)

    @service_method(read_only=False, since="0.2.0")
    def set_modality(
        self, *, actor: Any, appointment_id: UUID, modality: str, expected_revision: int
    ) -> AppointmentInfo:
        """Change where an appointment not yet started is seen ("in_person" or "telehealth"), with CAS.

        Asking for the modality it already has changes nothing and publishes nothing.
        Autorização: alteração na agenda.
        Erros: NotFound; Forbidden; InvalidInput para modalidade desconhecida; Conflict("stale_revision";
        "invalid_transition" fora de agendada, confirmada ou aguardando).
        Efeitos: grava a modalidade e publica ``med_scheduling.appointment_modality_changed``.
        """
        from .transitions import ARRIVED, CONFIRMED, SCHEDULED

        if modality not in Modality.values:
            raise InvalidInput({"modality": [gettext("Modalidade desconhecida.")]})
        _schedule_row, row = _locked(actor, appointment_id, expected_revision)
        if row.status not in (SCHEDULED, CONFIRMED, ARRIVED):
            raise Conflict("invalid_transition", gettext("A modalidade só muda antes do atendimento começar."))
        if row.modality == modality:
            return appointment_info(row)
        common.apply_changes(row, {"modality": modality})
        _publish(actor, "modality_changed", row)
        return appointment_info(row)

    @service_method(read_only=False, since="0.1.0")
    def start(self, *, actor: Any, appointment_id: UUID, expected_revision: int) -> AppointmentInfo:
        """Start the care of an arrived patient, with CAS.

        Autorização: alteração na agenda.
        Erros: NotFound; Forbidden; Conflict("stale_revision", "invalid_transition").
        Efeitos: grava a situação e a hora e publica ``med_scheduling.appointment_started``.
        """
        return appointment_info(_transition(actor, appointment_id, expected_revision, "start"))

    @service_method(read_only=False, since="0.1.0")
    def complete(self, *, actor: Any, appointment_id: UUID, expected_revision: int) -> AppointmentInfo:
        """Finish an appointment (arrived or in progress), with CAS.

        Autorização: alteração na agenda.
        Erros: NotFound; Forbidden; Conflict("stale_revision", "invalid_transition").
        Efeitos: grava a situação e a hora e publica ``med_scheduling.appointment_completed``.
        """
        return appointment_info(_transition(actor, appointment_id, expected_revision, "complete"))

    @service_method(read_only=False, since="0.1.0")
    def mark_no_show(self, *, actor: Any, appointment_id: UUID, expected_revision: int) -> AppointmentInfo:
        """Mark that the patient did not come, with CAS: after the start time, or after the end of a walk-in period.

        Autorização: alteração na agenda.
        Erros: NotFound; Forbidden; Conflict("stale_revision", "invalid_transition").
        Efeitos: grava a situação, mantém o evento no calendário e publica ``med_scheduling.appointment_no_show``.
        """
        return appointment_info(_transition(actor, appointment_id, expected_revision, "mark_no_show"))

    @service_method(read_only=True, since="0.1.0")
    def appointment_actions(self, *, actor: Any, appointment_id: UUID) -> tuple[AppointmentActionInfo, ...]:
        """Actions of other apps for the current state of an appointment, by order then code.

        The contributions to the slot ``med_scheduling.appointment_actions`` (#177) that the core
        shows the actor (apps effective, gate, ``visible``, which says the states the action fits;
        ``context`` is not run here); the deprecated ``register_appointment_action`` contributes
        there too (#178).
        Autorização: leitura da agenda (cada ação autoriza a própria página).
        Erros: NotFound para consulta ilegível.
        Efeitos: nenhum.
        """
        from .interface_slots import icon_of, page_code, visible_actions

        row = _appointment(actor, appointment_id)
        found = [
            AppointmentActionInfo(
                page_code(item), str(item.label), item.url_name, item.order, icon_of(item), item.method
            )
            for item in visible_actions(actor=actor, appointment_id=row.sysid)
        ]
        return tuple(sorted(found, key=lambda action: (action.order, action.code)))

    @service_method(read_only=True, since="0.32.0")
    def actions_by_appointment(
        self, *, actor: Any, appointment_ids: tuple[UUID, ...]
    ) -> tuple[AppointmentActions, ...]:
        """``appointment_actions`` of up to 200 appointments of a list (#462), in the order asked.

        The appointments are read once for all of them, and what the contributions ask of each one through
        ``appointment`` in the same request is answered from that read. One the actor does not read is left out.
        Autorização: leitura de cada agenda (cada ação autoriza a própria página).
        Erros: InvalidInput para mais de 200 identificadores ou identificador inválido.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        from .interface_slots import icon_of, page_code, visible_actions_of

        if not isinstance(appointment_ids, tuple) or len(appointment_ids) > MAX_ROWS:
            raise InvalidInput({"appointment_ids": [gettext("Informe até 200 consultas.")]})
        wanted = tuple(dict.fromkeys(as_uuid(item, field="appointment_ids") for item in appointment_ids))
        if not wanted:
            return ()
        rows = list(authorized_queryset(Appointment, user=actor, action="read").filter(pk__in=wanted))
        details = _details(actor, rows)
        for pk, detail in details.items():
            request_memo(DETAIL_MEMO, pk, lambda detail=detail: detail)
        found = visible_actions_of(actor=actor, appointment_ids=tuple(pk for pk in wanted if pk in details))
        return tuple(
            AppointmentActions(
                pk,
                tuple(
                    sorted(
                        (
                            AppointmentActionInfo(
                                page_code(item), str(item.label), item.url_name, item.order, icon_of(item), item.method
                            )
                            for item in actions
                        ),
                        key=lambda action: (action.order, action.code),
                    )
                ),
            )
            for pk, actions in found.items()
        )

    @service_method(read_only=True, since="0.32.0")
    def row_marks(self, *, actor: Any, rows: str, ids: tuple[UUID, ...]) -> tuple[RowMarkInfo, ...]:
        """What the other apps say of the rows of a list of the desk (#462), by provider code.

        The providers of ``register_row_marks`` for ``rows`` (``"appointment"`` or ``"waitlist"``) of the
        apps active in the organization, each asked once with the rows the actor reads. One that refuses
        or fails says nothing, and a failure goes to the log by its code only.
        Autorização: leitura da agenda ou do consultório (cada provedor autoriza o que diz).
        Erros: InvalidInput para tipo de linha desconhecido, mais de 200 identificadores ou identificador inválido.
        Efeitos: nenhum.
        """
        import logging

        from django.core.exceptions import PermissionDenied
        from django.db import transaction

        from skeleton.access.policies import authorized_queryset
        from skeleton.service_api import Unavailable
        from skeleton.service_api.applications import ApplicationService

        from .extension import MARK_ROWS, ROW_MARKS

        if rows not in MARK_ROWS:
            raise InvalidInput({"rows": [gettext("Tipo de linha desconhecido.")]})
        if not isinstance(ids, tuple) or len(ids) > MAX_ROWS:
            raise InvalidInput({"ids": [gettext("Informe até 200 linhas.")]})
        wanted = tuple(dict.fromkeys(as_uuid(item, field="ids") for item in ids))
        providers = [(code, item) for code, (kind, item) in sorted(ROW_MARKS.items()) if kind == rows]
        if not wanted or not providers:
            return ()
        model = Appointment if rows == "appointment" else WaitlistEntry
        readable = set(
            authorized_queryset(model, user=actor, action="read").filter(pk__in=wanted).values_list("pk", flat=True)
        )
        asked = tuple(pk for pk in wanted if pk in readable)
        found = []
        apps = ApplicationService()
        for code, provider in providers if asked else ():
            if not apps.is_enabled(actor=actor, app_id=code.split(".", 1)[0]):
                continue
            try:
                with transaction.atomic():  # A failed query of the app never breaks the page's transaction.
                    marks = provider(actor=actor, ids=asked) or {}
            except (NotFound, Forbidden, PermissionDenied, Unavailable):
                continue
            except Exception:  # noqa: BLE001 - a provider never breaks the list.
                logging.getLogger(__name__).warning("row_marks.failed", extra={"code": code})
                continue
            found += [
                RowMarkInfo(pk, code, mark.kind, str(mark.text)[:40], mark.tone, str(mark.detail)[:40])
                for pk in asked
                if isinstance(mark := marks.get(pk), RowMark)
            ]
        return tuple(found)

    @service_method(read_only=True, since="0.5.0")
    def completion_warnings(self, *, actor: Any, appointment_id: UUID) -> tuple[CompletionWarningInfo, ...]:
        """What the other apps warn about before the appointment is concluded (#199), by code.

        The providers of ``register_completion_warning`` of the apps active in the organization, asked
        with the actor; one that refuses (``NotFound``, ``Forbidden``, ``PermissionDenied``,
        ``Unavailable``) or fails says nothing, and a failure goes to the log by its code only.
        Concluding stays possible: the page shows the warnings before the confirmation.
        Autorização: leitura da consulta (cada provedor autoriza o próprio aviso).
        Erros: NotFound para consulta ilegível.
        Efeitos: nenhum.
        """
        import logging

        from django.core.exceptions import PermissionDenied

        from skeleton.service_api.applications import ApplicationService

        from .extension import COMPLETION_WARNINGS

        row = _appointment(actor, appointment_id)
        found = []
        apps = ApplicationService()
        for code, provider in sorted(COMPLETION_WARNINGS.items()):
            if not apps.is_enabled(actor=actor, app_id=code.split(".", 1)[0]):
                continue
            try:
                warning = provider(actor=actor, appointment_id=row.sysid)
            except (NotFound, Forbidden, PermissionDenied, Unavailable):
                continue
            except Exception:  # noqa: BLE001 - a provider never breaks the conclusion.
                logging.getLogger(__name__).warning("completion_warning.failed", extra={"code": code})
                continue
            if isinstance(warning, CompletionWarning):
                found.append(
                    CompletionWarningInfo(code, str(warning.message), warning.url_name, str(warning.link_label or ""))
                )
        return tuple(found)

    # ------------------------------------------------------------------ returns (#203)

    @service_method(read_only=False, since="0.5.0")
    def request_return(
        self,
        *,
        actor: Any,
        appointment_id: UUID,
        days: int,
        appointment_type_id: UUID | None = None,
        note: str = "",
        idempotency_key: str,
    ) -> ReturnRequestInfo:
        """Ask the desk for a return in ``days`` days of an appointment that was attended (#203).

        The request lives in the schedule of the appointment, for whoever books there: the target
        date is the appointment's day on the practice's clock plus ``days`` (1 to 365). Without
        ``appointment_type_id`` the return is of the appointment's kind. ``note`` is a short message
        to the desk (up to 120 characters), never anything of the record. One open request per
        appointment.
        Autorização: alteração na agenda da consulta (o profissional dono dela ou quem marca nela).
        Erros: NotFound para consulta ou tipo ilegíveis; Forbidden se só lê a agenda; InvalidInput
        para dias fora de 1 a 365, recado longo ou tipo inativo; Conflict("not_attended") para
        consulta que não chegou, "return_requested" com outro pedido aberto da mesma consulta.
        Efeitos: grava o pedido e publica ``med_scheduling.return_requested`` (desde 0.10.0, #299),
        sem notificação. A mesma chave devolve o mesmo pedido.
        """
        from datetime import timedelta
        from zoneinfo import ZoneInfo

        from skeleton.access.policies import require_parent_action

        key = common.key(idempotency_key)
        if type(days) is not int or not 1 <= days <= 365:
            raise InvalidInput({"days": [gettext("Use de 1 a 365 dias.")]})
        if not isinstance(note, str) or len(note.strip()) > 120:
            raise InvalidInput({"note": [gettext("Use um recado de até 120 caracteres.")]})
        sysid = common.deterministic_id("return", actor, key)
        existing = ReturnRequest.objects.filter(pk=sysid).select_related("origin").first()
        if existing is not None:
            return return_info(existing)
        row = _appointment(actor, appointment_id, write=True)
        # The schedule locked first, as every operation does: two requests of the same appointment queue up.
        schedule = _schedule(actor, row.schedule_id, write=True, lock=True)
        require_parent_action(ReturnRequest, schedule, user=actor, action="create")
        if row.status not in RETURN_STATUSES:
            raise Conflict("not_attended", gettext("Peça o retorno de uma consulta em que o paciente chegou."))
        kind_id = row.appointment_type_id
        if appointment_type_id is not None:
            kind = common.row(actor, AppointmentType, appointment_type_id, field="appointment_type_id", write=False)
            if not kind.is_active:
                raise InvalidInput({"appointment_type_id": [gettext("Escolha um tipo de atendimento ativo.")]})
            kind_id = kind.pk
        if ReturnRequest.objects.filter(origin=row, status=ReturnRequest.Status.OPEN).exists():
            raise Conflict("return_requested", gettext("Já há um retorno pedido para esta consulta."))
        day = row.starts_at.astimezone(ZoneInfo(schedule.practice.timezone)).date()
        request = ReturnRequest(
            sysid=sysid,
            organization_id=schedule.organization_id,
            schedule=schedule,
            origin=row,
            patient_id=row.patient_id,
            appointment_type_id=kind_id,
            days=days,
            target_date=day + timedelta(days=days),
            note=note.strip(),
        )
        request.save()
        _publish_return(actor, request)
        return return_info(request)

    @service_method(read_only=True, since="0.5.0")
    def return_requests(
        self,
        *,
        actor: Any,
        status: str | None = "open",
        origin_id: UUID | None = None,
        cursor: str | None = None,
        page_size: int = 50,
    ) -> Page[ReturnRequestInfo]:
        """The returns to book (#203): of the schedules the actor books in, the nearest target date first.

        ``status`` ``None`` lists every state; ``origin_id`` keeps the requests of one appointment.
        Who only reads a schedule does not see its requests: the queue is of who books.
        Autorização: alteração em cada agenda.
        Erros: InvalidInput para situação, cursor ou página inválidos.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        rows = authorized_queryset(ReturnRequest, user=actor, action="read").filter(
            schedule_id__in=_writable_schedule_ids(actor)
        )
        if status is not None:
            if status not in ReturnRequest.Status.values:
                raise InvalidInput({"status": [gettext("Situação desconhecida.")]})
            rows = rows.filter(status=status)
        if origin_id is not None:
            rows = rows.filter(origin_id=as_uuid(origin_id, field="origin_id"))
        return paginate(
            rows.select_related("origin"),
            convert=return_info,
            cursor=cursor,
            page_size=page_size,
            key=("target_date", "sysid"),
        )

    @service_method(read_only=True, since="0.5.0")
    def return_request(self, *, actor: Any, request_id: UUID) -> ReturnRequestInfo:
        """One return request (#203), for who books in its schedule.

        Autorização: alteração na agenda do pedido.
        Erros: NotFound para pedido inexistente, de outra organização ou de agenda que o ator não altera.
        Efeitos: nenhum.
        """
        return return_info(_return_request(actor, request_id))

    @service_method(read_only=False, since="0.5.0")
    def dismiss_return(self, *, actor: Any, request_id: UUID, reason: str, expected_revision: int) -> ReturnRequestInfo:
        """Take a return out of the queue without booking it (#203), with the reason, with CAS.

        Autorização: alteração na agenda do pedido.
        Erros: NotFound; InvalidInput sem motivo ou com motivo de mais de 200 caracteres;
        Conflict("stale_revision", "invalid_transition" para pedido que não está aberto).
        Efeitos: grava a situação e o motivo; nenhum evento.
        """
        if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 200:
            raise InvalidInput({"reason": [gettext("Informe o motivo, com até 200 caracteres.")]})
        row = _return_request(actor, request_id, lock=True)
        common.check_revision(row, expected_revision)
        if row.status != ReturnRequest.Status.OPEN:
            raise Conflict("invalid_transition", gettext("Este retorno já saiu da fila."))
        common.apply_changes(row, {"status": ReturnRequest.Status.DISMISSED, "dismiss_reason": reason.strip()})
        return return_info(row)

    # ------------------------------------------------------------------ waitlist

    @service_method(read_only=True, since="0.1.0")
    def waitlist(
        self, *, actor: Any, status: str = "waiting", cursor: str | None = None, page_size: int = 50
    ) -> Page[WaitlistInfo]:
        """The waitlist of the practice, high priority first, then the oldest.

        Autorização: leitura do consultório.
        Erros: NotFound sem consultório; InvalidInput para situação, cursor ou página inválidos.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        if status not in WaitlistEntry.Status.values:
            raise InvalidInput({"status": [gettext("Situação desconhecida.")]})
        practice = _practice(actor)
        rows = authorized_queryset(WaitlistEntry, user=actor, action="read").filter(practice=practice, status=status)
        return paginate(
            rows.order_by(_priority_first(), "created_at", "sysid"),
            convert=waitlist_info,
            cursor=cursor,
            page_size=page_size,
        )

    @service_method(read_only=False, since="0.1.0")
    def add_to_waitlist(
        self,
        *,
        actor: Any,
        patient_id: UUID,
        earliest_date: date,
        appointment_type_id: UUID | None = None,
        schedule_id: UUID | None = None,
        preferred_period: str = "any",
        latest_date: date | None = None,
        priority: str = "normal",
        note: str = "",
        idempotency_key: str,
    ) -> WaitlistInfo:
        """Put a patient on the waitlist of the practice.

        Autorização: alteração no consultório e leitura do paciente.
        Erros: NotFound (consultório, paciente, tipo ou agenda ilegível); Forbidden se só lê o
        consultório; InvalidInput para período, prioridade, datas ou observação inválidos;
        Conflict("patient_inactive", "processing_restricted").
        Efeitos: grava a entrada; a mesma chave do mesmo ator devolve a já criada.
        """
        from skeleton.access.policies import require_parent_action

        key = common.key(idempotency_key)
        if preferred_period not in WaitlistEntry.Period.values:
            raise InvalidInput({"preferred_period": [gettext("Período desconhecido.")]})
        if priority not in WaitlistEntry.Priority.values:
            raise InvalidInput({"priority": [gettext("Prioridade desconhecida.")]})
        if not isinstance(earliest_date, date) or (latest_date is not None and latest_date < earliest_date):
            raise InvalidInput({"latest_date": [gettext("A última data é antes da primeira.")]})
        if len(str(note)) > 200:
            raise InvalidInput({"note": [gettext("Texto longo demais.")]})
        sysid = common.deterministic_id("waitlist", actor, key)
        existing = WaitlistEntry.objects.filter(pk=sysid).first()
        if existing is not None:
            return waitlist_info(existing)
        practice = _practice(actor, write=True)
        require_parent_action(WaitlistEntry, practice, user=actor, action="create")
        patient = _readable_patient(actor, patient_id)
        if appointment_type_id is not None:
            common.row(actor, AppointmentType, appointment_type_id, field="appointment_type_id", write=False)
        if schedule_id is not None:
            _schedule(actor, schedule_id)
        row = WaitlistEntry(
            sysid=sysid,
            organization_id=practice.organization_id,
            practice=practice,
            patient_id=patient.sysid,
            appointment_type_id=appointment_type_id,
            schedule_id=schedule_id,
            preferred_period=preferred_period,
            earliest_date=earliest_date,
            latest_date=latest_date,
            priority=priority,
            note=str(note).strip(),
        )
        row.save()
        return waitlist_info(row)

    @service_method(read_only=False, since="0.1.0")
    def cancel_waitlist_entry(self, *, actor: Any, entry_id: UUID, expected_revision: int) -> WaitlistInfo:
        """Take a patient off the waitlist, with CAS.

        Autorização: alteração no consultório.
        Erros: NotFound; Forbidden; Conflict("stale_revision", "invalid_transition") fora de "aguardando".
        Efeitos: grava a situação "cancelado".
        """
        row = common.row(actor, WaitlistEntry, entry_id, field="entry_id", write=True, lock=True)
        common.check_revision(row, expected_revision)
        if row.status != WaitlistEntry.Status.WAITING:
            raise Conflict("invalid_transition")
        common.apply_changes(row, {"status": WaitlistEntry.Status.CANCELLED})
        return waitlist_info(row)

    @service_method(read_only=True, since="0.1.0")
    def waitlist_candidates(
        self,
        *,
        actor: Any,
        schedule_id: UUID,
        starts_at: datetime,
        ends_at: datetime,
        appointment_type_id: UUID | None = None,
    ) -> tuple[WaitlistInfo, ...]:
        """Waiting patients that fit a free time of a schedule: type, schedule, period and dates.

        High priority first, then the oldest. The reception decides; nobody is booked automatically.
        An entry with a schedule fits only that schedule. With ``appointment_type_id`` (the kind of
        the appointment just cancelled, #206) only the entries of that kind fit.
        Autorização: leitura da agenda e do consultório.
        Erros: NotFound; InvalidInput para horário sem fuso ou invertido.
        Efeitos: nenhum.
        """
        from django.db.models import Q

        from skeleton.access.policies import authorized_queryset

        starts_at, ends_at = _aware(starts_at, "starts_at"), _aware(ends_at, "ends_at")
        if ends_at <= starts_at:
            raise InvalidInput({"ends_at": [gettext("O fim precisa ser depois do início.")]})
        schedule = _schedule(actor, schedule_id)
        timezone = schedule.practice.timezone
        from zoneinfo import ZoneInfo

        day = starts_at.astimezone(ZoneInfo(timezone)).date()
        minutes = int((ends_at - starts_at).total_seconds() // 60)
        rows = authorized_queryset(WaitlistEntry, user=actor, action="read").filter(
            Q(schedule__isnull=True) | Q(schedule=schedule),
            Q(latest_date__isnull=True) | Q(latest_date__gte=day),
            practice=schedule.practice,
            status=WaitlistEntry.Status.WAITING,
            earliest_date__lte=day,
        )
        if appointment_type_id is not None:
            rows = rows.filter(appointment_type_id=as_uuid(appointment_type_id, field="appointment_type_id"))
        rows = rows.select_related("appointment_type").order_by(_priority_first(), "created_at", "sysid")[:200]
        return tuple(
            waitlist_info(row)
            for row in rows
            if _fits_period(row.preferred_period, starts_at, timezone)
            and (row.appointment_type is None or row.appointment_type.duration_minutes <= minutes)
        )

    @service_method(read_only=False, since="0.1.0")
    def book_from_waitlist(
        self,
        *,
        actor: Any,
        entry_id: UUID,
        schedule_id: UUID,
        starts_at: datetime,
        expected_revision: int,
        idempotency_key: str,
        duration_minutes: int | None = None,
        mode: str = "booked",
        acknowledged: tuple[str, ...] | None = None,
        coverage_id: UUID | None = None,
    ) -> AppointmentInfo:
        """Book the appointment of a waiting patient and mark the entry booked, in one transaction.

        The kind is the one of the entry; without ``duration_minutes`` the appointment lasts what the
        schedule gives that kind. ``mode`` is the one of ``book``: "walk_in" puts the patient in the
        session of the walk-in period that holds ``starts_at``. ``acknowledged`` and ``coverage_id``
        are the ones of ``book``.
        Autorização: alteração no consultório e na agenda.
        Erros: NotFound; Forbidden; InvalidInput sem tipo de atendimento na entrada ou com duração
        fora de 5 a 480 minutos;
        Conflict("stale_revision", "invalid_transition", "type_not_allowed", "slot_unavailable",
        "mode_mismatch", "session_full"): com o horário ocupado, a sessão lotada ou o tipo não
        atendido pela agenda, a entrada continua aguardando.
        Efeitos: os de ``book`` e a entrada em "agendado" com a consulta.
        """
        entry = common.row(actor, WaitlistEntry, entry_id, field="entry_id", write=True, lock=True)
        common.check_revision(entry, expected_revision)
        if entry.status != WaitlistEntry.Status.WAITING:
            raise Conflict("invalid_transition")
        if entry.appointment_type_id is None:
            raise InvalidInput({"appointment_type_id": [gettext("Escolha o tipo de atendimento da entrada.")]})
        appointment = _book(
            actor,
            schedule_id=schedule_id,
            patient_id=entry.patient_id,
            appointment_type_id=entry.appointment_type_id,
            starts_at=starts_at,
            duration_minutes=duration_minutes,
            fit_in=False,
            notes="",
            payment_kind=None,
            room_id=None,
            idempotency_key=idempotency_key,
            mode=mode,
            acknowledged=acknowledged,
            coverage_id=coverage_id,
        )
        common.apply_changes(entry, {"status": WaitlistEntry.Status.BOOKED, "booked_appointment_id": appointment.pk})
        return appointment_info(appointment)

    # ------------------------------------------------------------------ notices to the patient (#293)

    @service_method(read_only=True, since="0.10.0", allow_system=True)
    def appointment_notice(self, *, actor: Any, appointment_id: UUID) -> AppointmentNotice:
        """What a notice to the patient says of an appointment (#295): when, where, with whom.

        Never the notes, the priority mark nor the name of a kind marked discreet.
        Autorização: leitura da agenda; ``actor=None`` em ``system_context`` (um job ou consumidor),
        com a consulta na organização do contexto.
        Erros: NotFound para consulta inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        if actor is None:
            row = _system_appointment(appointment_id)
        else:
            row = _appointment(actor, appointment_id)
        return _notice(row)

    @service_method(read_only=False, since="0.10.0", allow_system=True)
    def confirm_by_patient(
        self, *, actor: Any, appointment_id: UUID, expected_starts_at: datetime
    ) -> AppointmentNotice:
        """Confirm the appointment for the patient, who answered a message (#296).

        The app that sent the message checked the patient's link (the core's public link) and calls
        this in ``system_context``. ``expected_starts_at`` is the time the message announced: moved
        since, the answer is refused. Confirming again an appointment the patient or the clinic
        already confirmed returns it unchanged: a link may be opened twice.
        Autorização: só em ``system_context`` (``actor=None``): a resposta do paciente, não de uma pessoa.
        Erros: Forbidden com um ator; NotFound; InvalidInput para horário sem fuso;
        Conflict("rescheduled") quando o horário mudou, "started" quando a consulta já começou,
        "invalid_transition" para consulta cancelada, com chegada ou encerrada.
        Efeitos: grava a situação, a hora e a origem ``patient_link`` e publica
        ``med_scheduling.appointment_confirmed`` (versão 2, com ``confirmed_via``).
        """
        from django.utils import timezone

        from .transitions import CONFIRMED, SCHEDULED

        _system_only(actor)
        expected = _aware(expected_starts_at, "expected_starts_at")
        _schedule_row, row = _locked_for_patient(appointment_id)
        _check_patient_answer(row, expected)
        if row.status == CONFIRMED:
            return _notice(row)
        if row.status != SCHEDULED:
            raise Conflict("invalid_transition", gettext("Esta consulta não pode mais ser confirmada."))
        common.apply_changes(
            row,
            {"status": CONFIRMED, "confirmed_at": timezone.now(), "confirmed_via": Appointment.Via.PATIENT_LINK},
        )
        _publish(None, "confirmed", row)
        return _notice(row)

    @service_method(read_only=False, since="0.26.0", allow_system=True)
    def check_in_by_patient(
        self, *, actor: Any, appointment_id: UUID | None = None, patient_id: UUID | None = None
    ) -> AppointmentNotice | None:
        """Register the arrival for the patient, who identified at a link or a kiosk (#437).

        The app that owns the link or the kiosk checked the patient (the core's public link; a CPF
        and a birth date through ``PatientsService.recognize_patient``) and calls this in
        ``system_context``, with one of the two:

        - ``appointment_id``: that appointment, on its day on the practice's clock;
        - ``patient_id``: the patient's appointment of the day, scheduled or confirmed, in any
          schedule of the organization: the first not ended yet, or the last one past all of them.
          With none, ``None``: the caller says "procure a recepção" without telling why.

        With both, the appointment must be the patient's (``NotFound`` otherwise).

        An appointment that already has the arrival is answered unchanged: a link or a kiosk may be
        used twice. The arrival is the one of ``check_in``: the number of a walk-in session, the
        event and the notice to the professional; the legal priority stays with the reception.
        Autorização: só em ``system_context`` (``actor=None``): a chegada informada pelo paciente.
        Erros: Forbidden com um ator; InvalidInput sem a consulta nem o paciente;
        NotFound para consulta inexistente ou de outra organização; Conflict("not_today") para
        consulta de outro dia; Conflict("invalid_transition") para consulta cancelada, em
        atendimento ou encerrada.
        Efeitos: grava a situação, a hora e o número de chegada, publica
        ``med_scheduling.appointment_arrived`` e notifica o profissional da agenda, como ``check_in``.
        """
        from zoneinfo import ZoneInfo

        from django.utils import timezone

        from . import queue, transitions
        from .transitions import ARRIVED

        _system_only(actor)
        if appointment_id is None and patient_id is None:
            raise InvalidInput({"appointment_id": [gettext("Informe a consulta ou o paciente.")]})
        if appointment_id is None:
            appointment_id = _todays_appointment_of(patient_id)
            if appointment_id is None:
                return None
        schedule, row = _locked_for_patient(appointment_id)
        if patient_id is not None and row.patient_id != as_uuid(patient_id, field="patient_id"):
            raise NotFound()
        zone = ZoneInfo(schedule.practice.timezone)
        now = timezone.now()
        if row.starts_at.astimezone(zone).date() != now.astimezone(zone).date():
            raise Conflict("not_today", gettext("A chegada só é registrada no dia da consulta."))
        if row.status == ARRIVED:
            return _notice(row)
        try:
            state = transitions.target("check_in", row.status)
        except transitions.InvalidTransition:
            raise Conflict("invalid_transition", gettext("Esta consulta não pode mais registrar chegada.")) from None
        values: dict[str, Any] = {"status": state, transitions.STAMP_OF["check_in"]: now}
        if row.mode == WALK_IN:
            given = Appointment.all_objects.filter(schedule=schedule, mode=WALK_IN, starts_at=row.starts_at)
            values["arrival_number"] = queue.next_number(given.values_list("arrival_number", flat=True))
        common.apply_changes(row, values)
        _publish(None, transitions.EVENT_OF["check_in"], row)
        _notify_arrival(None, row)
        return _notice(row)

    @service_method(read_only=False, since="0.10.0", allow_system=True)
    def cancel_by_patient(self, *, actor: Any, appointment_id: UUID, expected_starts_at: datetime) -> AppointmentNotice:
        """Cancel the appointment for the patient, who answered a message (#296).

        As ``confirm_by_patient``: called in ``system_context`` once the patient's link was checked,
        refused when the time changed since the message. The reason is "patient" and the origin
        ``patient_link``; the time goes back to the schedule (``waitlist_offer_candidates``).
        Autorização: só em ``system_context`` (``actor=None``).
        Erros: Forbidden com um ator; NotFound; InvalidInput para horário sem fuso;
        Conflict("rescheduled", "started"); Conflict("invalid_transition") para consulta já
        cancelada, com chegada ou encerrada.
        Efeitos: grava a situação, o motivo e a origem, tira a consulta do calendário (a de ordem de
        chegada conta uma a menos na sessão) e publica ``med_scheduling.appointment_cancelled``.
        """
        from django.utils import timezone

        from . import calendar_bridge
        from .transitions import CANCELLED, CONFIRMED, SCHEDULED

        _system_only(actor)
        expected = _aware(expected_starts_at, "expected_starts_at")
        schedule, row = _locked_for_patient(appointment_id)
        _check_patient_answer(row, expected)
        if row.status not in (SCHEDULED, CONFIRMED):
            raise Conflict("invalid_transition", gettext("Esta consulta não pode ser cancelada."))
        common.apply_changes(
            row,
            {
                "status": CANCELLED,
                "cancel_reason": Appointment.CancelReason.PATIENT,
                "cancelled_at": timezone.now(),
                "cancelled_via": Appointment.Via.PATIENT_LINK,
            },
        )
        if row.mode == WALK_IN:
            _project_session(None, schedule, row.starts_at)
        else:
            calendar_bridge.remove_event(None, source_key=str(row.pk))
        _publish(None, "cancelled", row)
        return _notice(row)

    @service_method(read_only=True, since="0.10.0", allow_system=True)
    def waitlist_offer_candidates(self, *, actor: Any, appointment_id: UUID) -> tuple[WaitlistOffer, ...]:
        """The waiting patients a cancelled time may be offered to (#298), in the order of the list.

        Only in a schedule where the reception turned on "offer cancelled times to the waitlist"
        (``set_online_booking(offer_waitlist=True)``): the reception decided there, once, that the
        first patient who accepts takes the time (the waitlist's invariant). The time must still be
        free and to come; a walk-in appointment frees no time. The entries are those of
        ``waitlist_candidates`` with a kind the schedule takes that fits the time: high priority
        first, then the oldest; at most 200.
        Autorização: só em ``system_context`` (``actor=None``).
        Erros: Forbidden com um ator; NotFound; Conflict("offer_disabled") com a opção desligada.
        Efeitos: nenhum.
        """
        from zoneinfo import ZoneInfo

        from django.db.models import Q
        from django.utils import timezone

        from .transitions import CANCELLED

        _system_only(actor)
        row = _system_appointment(appointment_id)
        schedule = row.schedule
        if not (schedule.offer_waitlist and schedule.is_active):
            raise Conflict("offer_disabled", gettext("Esta agenda não oferece vagas à lista de espera."))
        if row.status != CANCELLED or row.mode == WALK_IN or row.starts_at <= timezone.now():
            return ()
        if _appointments_taken(None, schedule, row.starts_at, row.ends_at):
            return ()
        tz = schedule.practice.timezone
        day = row.starts_at.astimezone(ZoneInfo(tz)).date()
        minutes = int((row.ends_at - row.starts_at).total_seconds() // 60)
        entries = (
            WaitlistEntry.objects.filter(
                Q(schedule__isnull=True) | Q(schedule=schedule),
                Q(latest_date__isnull=True) | Q(latest_date__gte=day),
                practice_id=schedule.practice_id,
                status=WaitlistEntry.Status.WAITING,
                earliest_date__lte=day,
                appointment_type__isnull=False,
            )
            .select_related("appointment_type")
            .order_by(_priority_first(), "created_at", "sysid")[:200]
        )
        found = []
        for entry in entries:
            duration = _type_duration(None, schedule, entry.appointment_type)
            if duration is None or duration > minutes or not _fits_period(entry.preferred_period, row.starts_at, tz):
                continue
            found.append(
                WaitlistOffer(
                    entry.pk,
                    entry.patient_id,
                    entry.appointment_type_id,
                    schedule.pk,
                    as_utc(row.starts_at),
                    as_utc(row.ends_at),
                    entry.priority,
                    entry.revision,
                )
            )
        return tuple(found)

    @service_method(read_only=False, since="0.10.0", allow_system=True)
    def book_from_waitlist_by_patient(
        self, *, actor: Any, entry_id: UUID, schedule_id: UUID, starts_at: datetime
    ) -> AppointmentInfo:
        """Book the time a waiting patient accepted from a message (#298); the first to accept takes it.

        Only in a schedule with the waitlist offer on. The schedule is locked as in ``book``: of two
        acceptances of the same time, one books and the other gets ``Conflict("slot_taken")``, its
        entry still waiting. The appointment is of the entry's kind, with the duration the schedule
        gives it, booked by the patient (``booked_via`` "patient_link"). The same entry accepting
        again returns the appointment it already got.
        Autorização: só em ``system_context`` (``actor=None``), com a opção da agenda ligada.
        Erros: Forbidden com um ator; NotFound para agenda, entrada ou tipo de outra organização ou
        que não cabe na agenda; InvalidInput para horário sem fuso ou entrada sem tipo;
        Conflict("offer_disabled"), Conflict("invalid_transition") para entrada que não aguarda,
        Conflict("expired") para entrada vencida, Conflict("type_not_allowed"),
        Conflict("patient_inactive"), Conflict("slot_taken").
        Efeitos: código da sequência, consulta gravada e no calendário, a entrada em "agendado",
        ``med_scheduling.appointment_booked``.
        """
        import uuid
        from datetime import timedelta
        from zoneinfo import ZoneInfo

        from django.utils import timezone

        from applications.med_patients.service_api import PatientService
        from skeleton.service_api.sequences import SequenceService

        from .registration import APPOINTMENT_SEQUENCE

        _system_only(actor)
        starts_at = _aware(starts_at, "starts_at")
        schedule = (
            Schedule.objects.select_for_update(of=("self",))
            .select_related("practice")
            .filter(pk=as_uuid(schedule_id, field="schedule_id"), is_active=True)
            .first()
        )
        if schedule is None:
            raise NotFound()
        if not schedule.offer_waitlist:
            raise Conflict("offer_disabled", gettext("Esta agenda não oferece vagas à lista de espera."))
        entry = (
            WaitlistEntry.objects.select_for_update(of=("self",))
            .select_related("appointment_type")
            .filter(pk=as_uuid(entry_id, field="entry_id"))
            .first()
        )
        if entry is None or entry.practice_id != schedule.practice_id:
            raise NotFound()
        if entry.schedule_id is not None and entry.schedule_id != schedule.pk:
            raise NotFound()
        organization = current_context().organization_id
        sysid = uuid.uuid5(uuid.NAMESPACE_URL, f"med-scheduling:waitlist-offer:{organization}:{entry.pk}")
        existing = Appointment.objects.filter(pk=sysid).first()
        if existing is not None:
            # The same acceptance again gets the same appointment; another time is refused.
            if existing.schedule_id == schedule.pk and existing.starts_at == starts_at:
                return appointment_info(existing)
            raise Conflict("invalid_transition", gettext("Esta entrada não está mais na lista de espera."))
        if entry.status != WaitlistEntry.Status.WAITING:
            raise Conflict("invalid_transition", gettext("Esta entrada não está mais na lista de espera."))
        kind = entry.appointment_type
        if kind is None:
            raise InvalidInput({"appointment_type_id": [gettext("Escolha o tipo de atendimento da entrada.")]})
        day = starts_at.astimezone(ZoneInfo(schedule.practice.timezone)).date()
        if entry.latest_date is not None and entry.latest_date < day:
            raise Conflict("expired", gettext("A entrada da lista de espera venceu."))
        duration = _type_duration(None, schedule, kind)
        if duration is None or (kind.requires_room and schedule.room_id is None):
            raise _type_not_taken(BOOKED)
        if not PatientService().notice_candidates(actor=None, patient_ids=(entry.patient_id,)):
            raise Conflict("patient_inactive", gettext("O paciente não está ativo."))
        ends_at = starts_at + timedelta(minutes=duration)
        try:
            if starts_at <= timezone.now() or entry.earliest_date > day:
                raise Conflict("slot_unavailable")
            _check_interval(None, schedule, kind, starts_at, ends_at, fit_in=False, room=schedule.room)
        except Conflict:
            raise Conflict("slot_taken", gettext("Este horário não está mais livre.")) from None
        number = SequenceService().next_number(actor=None, key=APPOINTMENT_SEQUENCE)
        row = Appointment(
            sysid=sysid,
            organization_id=schedule.organization_id,
            schedule=schedule,
            code=number.formatted,
            patient_id=entry.patient_id,
            appointment_type=kind,
            professional_id=schedule.professional_id,
            room_id=schedule.room_id,
            starts_at=starts_at,
            ends_at=ends_at,
            billing_code=kind.billing_code,
            payment_kind=str(kind.payment_kind),
            modality=str(kind.modality),
            mode=Mode.BOOKED,
            duration_minutes=duration,
            booked_via=Appointment.Via.PATIENT_LINK,
        )
        row.save()
        _project(None, row, schedule)
        _publish(None, "booked", row)
        common.apply_changes(entry, {"status": WaitlistEntry.Status.BOOKED, "booked_appointment_id": row.pk})
        return appointment_info(row)

    @service_method(read_only=True, since="0.10.0", allow_system=True)
    def return_notice(self, *, actor: Any, request_id: UUID) -> ReturnNotice:
        """A return asked for, as a notice to the patient needs it (#299): the target date and whether booked.

        Autorização: alteração na agenda do pedido; ``actor=None`` em ``system_context``.
        Erros: NotFound para pedido inexistente, de outra organização ou de agenda que o ator não altera.
        Efeitos: nenhum.
        """
        from django.utils import timezone

        from .transitions import CONFIRMED, SCHEDULED

        if actor is None:
            row = ReturnRequest.objects.filter(pk=as_uuid(request_id, field="request_id")).first()
            if row is None:
                raise NotFound()
        else:
            row = _return_request(actor, request_id)
        booked = row.booked_appointment_id is not None or (
            Appointment.objects.filter(
                patient_id=row.patient_id,
                schedule_id=row.schedule_id,
                status__in=(SCHEDULED, CONFIRMED),
                starts_at__gt=timezone.now(),
            )
            .exclude(pk=row.origin_id)
            .exists()
        )
        return ReturnNotice(
            row.pk,
            row.patient_id,
            row.schedule_id,
            row.origin_id,
            row.appointment_type_id,
            row.target_date,
            row.status,
            row.booked_appointment_id,
            booked,
        )

    @service_method(read_only=True, since="0.10.0", allow_system=True)
    def inactive_patients(
        self, *, actor: Any, since: date, cursor: str | None = None, page_size: int = 100
    ) -> Page[UUID]:
        """The ids of the patients whose last appointment attended was before ``since`` (#301).

        Attended is "realizada"; a patient with an appointment to come (scheduled or confirmed) is
        left out, and so are those the registry leaves out of notices (``notice_candidates``:
        anonymized, deceased, inactive, restricted), so a page may come with fewer ids. ``since``
        is a day on the practice's clock. Only ids: the contact comes by ``contact_for``.
        Autorização: só em ``system_context`` (``actor=None``): é uma lista para avisos.
        Erros: Forbidden com um ator; InvalidInput para data, cursor ou página inválidos.
        Efeitos: nenhum.
        """
        from datetime import time
        from zoneinfo import ZoneInfo

        from django.db.models import Max
        from django.utils import timezone

        from applications.med_patients.service_api import PatientService

        from .transitions import COMPLETED, CONFIRMED, SCHEDULED

        _system_only(actor)
        if not isinstance(since, date) or isinstance(since, datetime):
            raise InvalidInput({"since": [gettext("Informe uma data.")]})
        if type(page_size) is not int or not 1 <= page_size <= 100:
            raise InvalidInput({"page_size": [gettext("Use de 1 a 100 por página.")]})
        practice = Practice.objects.first()
        zone = ZoneInfo(practice.timezone if practice is not None else "UTC")
        boundary = datetime.combine(since, time(), tzinfo=zone)
        upcoming = Appointment.objects.filter(status__in=(SCHEDULED, CONFIRMED), starts_at__gte=timezone.now())
        rows = (
            Appointment.objects.filter(status=COMPLETED)
            .values("patient_id")
            .annotate(last=Max("starts_at"))
            .filter(last__lt=boundary)
            .exclude(patient_id__in=upcoming.values("patient_id"))
            .order_by("patient_id")
        )
        page = paginate(rows, convert=_patient_of, cursor=cursor, page_size=page_size)
        keep = set(PatientService().notice_candidates(actor=None, patient_ids=page.items)) if page.items else set()
        return Page(
            items=tuple(item for item in page.items if item in keep),
            next_cursor=page.next_cursor,
            page_size=page.page_size,
        )
