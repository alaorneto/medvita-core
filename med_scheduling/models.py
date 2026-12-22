"""Tables of the scheduling app (docs/spec.md, "Modelo de dados").

Two containers decide access: ``Practice`` (the clinic and its configuration) and ``Schedule``
(the agenda of a professional, room or piece of equipment). Every other table is derived from one
of them (``TableSpec.access_parent``).
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext, gettext_lazy

from skeleton.common.models import OrganizationRecord, SecuredRecord

COLORS = ("blue", "green", "amber", "red", "purple", "teal", "gray", "pink")


class PaymentKind(models.TextChoices):
    """How an appointment is paid for: the kind of appointment says it, the appointment keeps its copy."""

    PRIVATE = "private", gettext_lazy("Particular")
    INSURANCE = "insurance", gettext_lazy("Convênio")
    COURTESY = "courtesy", gettext_lazy("Cortesia")


class Mode(models.TextChoices):
    """How a period sees its patients: at a booked time, or in the order they arrive."""

    BOOKED = "booked", gettext_lazy("Hora marcada")
    WALK_IN = "walk_in", gettext_lazy("Ordem de chegada")


class Modality(models.TextChoices):
    """Where the patient is seen: in the practice, or at a distance (telehealth)."""

    IN_PERSON = "in_person", gettext_lazy("Presencial")
    TELEHEALTH = "telehealth", gettext_lazy("Teleconsulta")


def validate_timezone(value: str) -> None:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValidationError(gettext("Fuso horário desconhecido.")) from None


class Practice(SecuredRecord):
    """The clinic: establishment data and the configuration every schedule shares."""

    name = models.CharField(max_length=120)
    legal_name = models.CharField(max_length=200, blank=True)
    tax_id = models.CharField(max_length=14, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    address = models.CharField(max_length=300, blank=True)
    city = models.CharField(max_length=80, blank=True)
    state = models.CharField(max_length=2, blank=True)
    timezone = models.CharField(max_length=64, default="America/Sao_Paulo", validators=[validate_timezone])
    is_default = models.BooleanField(default=False)

    class Meta(SecuredRecord.Meta):
        constraints = SecuredRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("organization",),
                condition=Q(is_default=True, deleted_at__isnull=True),
                name="med_scheduling_one_default_practice",
                violation_error_code="unique",
            ),
            models.CheckConstraint(
                condition=Q(tax_id__regex=r"^([0-9]{11}|[0-9]{14})?$"), name="med_scheduling_practice_tax_id"
            ),
        ]
        ordering = ("-is_default", "name", "sysid")

    def __str__(self) -> str:
        return self.name


# The councils organized by numbered region, not by UF (#210): CRN-3 covers SP and MS, CREFITO-3 SP.
REGIONAL_COUNCILS = frozenset({"crn", "crefito", "crp", "crfa"})


class Professional(OrganizationRecord):
    """A health professional of the practice, optionally linked to a member of the organization.

    A council by UF (CRM, CRO, COREN) takes ``council_state``; one by region (``REGIONAL_COUNCILS``)
    takes ``council_region``, 1 to 99. A professional registered before the region existed keeps
    the UF it had in a regional council and is still valid: ``council_needs_region`` asks for it.
    """

    class Council(models.TextChoices):
        CRM = "crm", "CRM"
        CRO = "cro", "CRO"
        CRP = "crp", "CRP"
        COREN = "coren", "COREN"
        CREFITO = "crefito", "CREFITO"
        CRN = "crn", "CRN"
        CRFA = "crfa", "CRFa"
        OTHER = "other", gettext_lazy("Outro")

    practice = models.ForeignKey(Practice, on_delete=models.PROTECT, related_name="+")
    user = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    display_name = models.CharField(max_length=200)
    council = models.CharField(max_length=10, choices=Council.choices, default=Council.CRM)
    council_number = models.CharField(max_length=20, blank=True)
    council_state = models.CharField(max_length=2, blank=True)
    council_region = models.PositiveSmallIntegerField(null=True, blank=True)
    specialty = models.CharField(max_length=120, blank=True)
    rqe = models.CharField(max_length=20, blank=True)
    tax_id = models.CharField(max_length=11, blank=True)
    # Cartão Nacional de Saúde (#447): the RNDS asks for the professional's on every call.
    cns = models.CharField(max_length=15, blank=True)
    is_active = models.BooleanField(default=True)
    immutable_fields = ("practice_id",)

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("practice", "user"),
                condition=Q(deleted_at__isnull=True, user__isnull=False),
                name="med_scheduling_one_professional_per_member",
                violation_error_code="unique",
            ),
            models.CheckConstraint(
                condition=Q(tax_id__regex=r"^([0-9]{11})?$"), name="med_scheduling_professional_tax_id"
            ),
            models.CheckConstraint(condition=Q(cns__regex=r"^([0-9]{15})?$"), name="med_scheduling_professional_cns"),
            models.CheckConstraint(
                condition=Q(council_region__isnull=True) | Q(council_region__gte=1, council_region__lte=99),
                name="med_scheduling_professional_council_region",
            ),
        ]
        ordering = ("display_name", "sysid")

    @property
    def council_label(self) -> str:
        """``CRM-SP 123456`` or ``CRN-3 54321``: what documents and receipts print."""
        if not self.council_number:
            return ""
        if self.council in REGIONAL_COUNCILS and self.council_region:
            place = f"-{self.council_region}"
        else:
            place = f"-{self.council_state}" if self.council_state else ""
        return f"{self.get_council_display()}{place} {self.council_number}"

    @property
    def council_needs_region(self) -> bool:
        """A council by region with a number and no region (registered by UF before #210): to be corrected."""
        return self.council in REGIONAL_COUNCILS and bool(self.council_number) and not self.council_region


class Room(OrganizationRecord):
    class Kind(models.TextChoices):
        ROOM = "room", gettext_lazy("Sala")
        EQUIPMENT = "equipment", gettext_lazy("Equipamento")

    practice = models.ForeignKey(Practice, on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=80)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.ROOM)
    is_active = models.BooleanField(default=True)
    immutable_fields = ("practice_id",)

    class Meta(OrganizationRecord.Meta):
        ordering = ("name", "sysid")


class RoomBlock(OrganizationRecord):
    """A period in which a room or a piece of equipment takes no appointment (maintenance, calibration; #432).

    Open while ``ends_at`` is empty. An app blocks from the system by its origin (``origin_app``,
    ``origin_key``), and the same origin keeps one block; a person blocks without one.
    """

    class Reason(models.TextChoices):
        MAINTENANCE = "maintenance", gettext_lazy("Manutenção")
        CALIBRATION = "calibration", gettext_lazy("Calibração")
        OTHER = "other", gettext_lazy("Outro")

    room = models.ForeignKey(Room, on_delete=models.PROTECT, related_name="+")
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField(null=True, blank=True)
    reason = models.CharField(max_length=12, choices=Reason.choices, default=Reason.OTHER)
    note = models.CharField(max_length=200, blank=True)
    origin_app = models.CharField(max_length=60, blank=True)
    origin_key = models.CharField(max_length=100, blank=True)
    immutable_fields = ("room_id", "starts_at", "origin_app", "origin_key")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.CheckConstraint(
                condition=Q(ends_at__isnull=True) | Q(starts_at__lt=models.F("ends_at")),
                name="med_scheduling_room_block_window",
            ),
            models.UniqueConstraint(
                fields=("organization", "origin_app", "origin_key"),
                condition=~Q(origin_app=""),
                name="med_scheduling_room_block_origin",
            ),
        ]
        indexes = [models.Index(fields=("room", "starts_at"), name="med_scheduling_room_block")]
        ordering = ("starts_at", "sysid")


class AppointmentType(OrganizationRecord):
    """A kind of appointment: duration, payment, color and the opaque billing code finance resolves.

    "Particular", "Convênio X" and "Retorno Convênio X" are kinds: each one carries how it is paid for.
    """

    practice = models.ForeignKey(Practice, on_delete=models.PROTECT, related_name="+")
    code = models.SlugField(max_length=40)
    name = models.CharField(max_length=120)
    duration_minutes = models.PositiveSmallIntegerField(default=30)
    payment_kind = models.CharField(max_length=12, choices=PaymentKind.choices, default=PaymentKind.PRIVATE)
    color = models.CharField(max_length=10, default="blue")
    billing_code = models.CharField(max_length=40, blank=True)
    requires_room = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    # The modality an appointment of this kind starts with; the appointment keeps its own copy.
    modality = models.CharField(max_length=10, choices=Modality.choices, default=Modality.IN_PERSON)
    # Offered for online booking in the patient portal, on the schedules published for it.
    online_booking = models.BooleanField(default=False)
    # Its name says something of the patient's health ("Psiquiatria"): a notice to the patient leaves
    # it out (#295, ``SchedulingService.appointment_notice``).
    discreet = models.BooleanField(default=False)
    immutable_fields = ("practice_id",)

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("practice", "code"),
                condition=Q(deleted_at__isnull=True),
                name="med_scheduling_type_live_code",
                violation_error_code="unique",
            ),
            models.CheckConstraint(
                condition=Q(duration_minutes__gte=5, duration_minutes__lte=480), name="med_scheduling_type_duration"
            ),
            models.CheckConstraint(condition=Q(color__in=COLORS), name="med_scheduling_type_color"),
            models.CheckConstraint(
                condition=Q(payment_kind__in=("private", "insurance", "courtesy")),
                name="med_scheduling_type_payment_kind",
            ),
            models.CheckConstraint(
                condition=Q(modality__in=("in_person", "telehealth")), name="med_scheduling_type_modality"
            ),
        ]
        ordering = ("name", "sysid")


class Schedule(SecuredRecord):
    """The agenda of a professional, a room or a piece of equipment, mirrored by a core calendar.

    ``writer_groups``, ``reader_groups`` and ``writer_users`` record the access the schedule was
    shared with; ``SchedulingService.set_schedule_access`` keeps the schedule and its calendar equal.
    """

    practice = models.ForeignKey(Practice, on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=120)
    professional = models.ForeignKey(Professional, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    room = models.ForeignKey(Room, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    calendar = models.ForeignKey("skeleton_calendar.Calendar", on_delete=models.PROTECT, related_name="+")
    slot_minutes = models.PositiveSmallIntegerField(default=30)
    booking_horizon_days = models.PositiveSmallIntegerField(default=180)
    is_active = models.BooleanField(default=True)
    writer_groups = models.JSONField(default=list, blank=True)
    reader_groups = models.JSONField(default=list, blank=True)
    writer_users = models.JSONField(default=list, blank=True)
    # Published for online booking: the patient portal sees the free times of the kinds published
    # too, from ``online_min_notice_hours`` from now to ``online_horizon_days`` ahead.
    online_booking = models.BooleanField(default=False)
    online_min_notice_hours = models.PositiveSmallIntegerField(default=24)
    online_horizon_days = models.PositiveSmallIntegerField(default=30)
    # The reception lets a time cancelled here be offered to the waitlist, the first patient who
    # accepts taking it (#298); off, nobody is booked without the reception (invariant 6).
    offer_waitlist = models.BooleanField(default=False)
    immutable_fields = ("practice_id", "calendar_id")

    class Meta(SecuredRecord.Meta):
        constraints = SecuredRecord.Meta.constraints + [
            models.CheckConstraint(
                condition=Q(professional__isnull=False) | Q(room__isnull=False), name="med_scheduling_schedule_target"
            ),
            models.CheckConstraint(
                condition=Q(slot_minutes__gte=5, slot_minutes__lte=120), name="med_scheduling_schedule_slot"
            ),
            models.CheckConstraint(
                condition=Q(booking_horizon_days__gte=1, booking_horizon_days__lte=730),
                name="med_scheduling_schedule_horizon",
            ),
            models.CheckConstraint(
                condition=Q(online_min_notice_hours__lte=720, online_horizon_days__gte=1, online_horizon_days__lte=365),
                name="med_scheduling_schedule_online",
            ),
        ]
        ordering = ("name", "sysid")

    def __str__(self) -> str:
        return self.name


class ScheduleAppointmentType(OrganizationRecord):
    """A kind of appointment one schedule takes: its own duration there and the modes it is taken in.

    A schedule with no live row takes every active kind of the practice, with the duration of the kind.
    """

    schedule = models.ForeignKey(Schedule, on_delete=models.PROTECT, related_name="+")
    appointment_type = models.ForeignKey(AppointmentType, on_delete=models.PROTECT, related_name="+")
    duration_minutes = models.PositiveSmallIntegerField(null=True, blank=True)  # None: the duration of the kind
    allow_booked = models.BooleanField(default=True)
    allow_walk_in = models.BooleanField(default=True)
    immutable_fields = ("schedule_id", "appointment_type_id")

    class Meta(OrganizationRecord.Meta):
        # A short table name: the names the core derives from it must fit PostgreSQL's 63 bytes.
        db_table = "med_scheduling_schedule_type"
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("schedule", "appointment_type"),
                condition=Q(deleted_at__isnull=True),
                name="med_scheduling_schedule_type_live",
                violation_error_code="unique",
            ),
            models.CheckConstraint(
                condition=Q(duration_minutes__isnull=True) | Q(duration_minutes__gte=5, duration_minutes__lte=480),
                name="med_scheduling_schedule_type_duration",
            ),
            models.CheckConstraint(
                condition=Q(allow_booked=True) | Q(allow_walk_in=True), name="med_scheduling_schedule_type_mode"
            ),
        ]
        ordering = ("schedule", "appointment_type", "sysid")


class AvailabilityRule(OrganizationRecord):
    """A weekly working window of a schedule, in minutes of the day of the practice's time zone.

    ``mode`` says how the period sees its patients. A walk-in period may have a ``capacity`` (how
    many appointments one day of it takes); without one, the planned durations fill its minutes.

    A row with ``on_date`` is a period of the exception of that day: the day follows its exception
    in place of the weekly grid. Its weekday and validity are the ones of the day.
    """

    schedule = models.ForeignKey(Schedule, on_delete=models.PROTECT, related_name="+")
    weekday = models.PositiveSmallIntegerField()  # 0 = Monday ... 6 = Sunday
    start_minute = models.PositiveSmallIntegerField()
    end_minute = models.PositiveSmallIntegerField()
    valid_from = models.DateField()
    valid_until = models.DateField(null=True, blank=True)
    appointment_type = models.ForeignKey(
        AppointmentType, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    mode = models.CharField(max_length=8, choices=Mode.choices, default=Mode.BOOKED)
    capacity = models.PositiveSmallIntegerField(null=True, blank=True)
    on_date = models.DateField(null=True, blank=True)
    immutable_fields = ("schedule_id", "on_date")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.CheckConstraint(condition=Q(mode__in=("booked", "walk_in")), name="med_scheduling_rule_mode"),
            models.CheckConstraint(
                condition=Q(on_date__isnull=True) | Q(valid_from=models.F("on_date"), valid_until=models.F("on_date")),
                name="med_scheduling_rule_on_date",
            ),
            models.CheckConstraint(
                condition=Q(capacity__isnull=True) | Q(mode="walk_in", capacity__gte=1, capacity__lte=500),
                name="med_scheduling_rule_capacity",
            ),
            models.CheckConstraint(condition=Q(weekday__lte=6), name="med_scheduling_rule_weekday"),
            models.CheckConstraint(
                condition=Q(start_minute__lt=models.F("end_minute"), end_minute__lte=1440),
                name="med_scheduling_rule_window",
            ),
            models.CheckConstraint(
                condition=Q(valid_until__isnull=True) | Q(valid_until__gte=models.F("valid_from")),
                name="med_scheduling_rule_validity",
            ),
        ]
        ordering = ("weekday", "start_minute", "sysid")


class AvailabilityRuleType(OrganizationRecord):
    """A kind of appointment a weekly window takes.

    A window with no live row (and no ``appointment_type`` of its own, the older way of naming a
    single kind) takes every kind the schedule takes.
    """

    rule = models.ForeignKey(AvailabilityRule, on_delete=models.PROTECT, related_name="+")
    appointment_type = models.ForeignKey(AppointmentType, on_delete=models.PROTECT, related_name="+")
    immutable_fields = ("rule_id", "appointment_type_id")

    class Meta(OrganizationRecord.Meta):
        # A short table name: the names the core derives from it must fit PostgreSQL's 63 bytes.
        db_table = "med_scheduling_rule_type"
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("rule", "appointment_type"),
                condition=Q(deleted_at__isnull=True),
                name="med_scheduling_rule_type_live",
                violation_error_code="unique",
            ),
        ]
        ordering = ("rule", "appointment_type", "sysid")


class ScheduleBlock(OrganizationRecord):
    """A period in which the schedule takes no appointment (vacation, holiday, meeting)."""

    class Reason(models.TextChoices):
        VACATION = "vacation", gettext_lazy("Férias")
        HOLIDAY = "holiday", gettext_lazy("Feriado")
        MEETING = "meeting", gettext_lazy("Reunião")
        PERSONAL = "personal", gettext_lazy("Compromisso pessoal")
        OTHER = "other", gettext_lazy("Outro")

    schedule = models.ForeignKey(Schedule, on_delete=models.PROTECT, related_name="+")
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    reason = models.CharField(max_length=12, choices=Reason.choices, default=Reason.OTHER)
    note = models.CharField(max_length=200, blank=True)
    immutable_fields = ("schedule_id",)

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.CheckConstraint(condition=Q(starts_at__lt=models.F("ends_at")), name="med_scheduling_block_window"),
        ]
        ordering = ("starts_at", "sysid")


class Appointment(OrganizationRecord):
    """An appointment of a patient in a schedule; its state changes only through ``transitions.py``.

    A walk-in appointment (``mode``) has no time of its own: ``starts_at`` and ``ends_at`` are the
    bounds of its period on that day, which with the schedule make its session. It keeps the
    duration planned for it and, once the patient arrives, the arrival number in the session.
    ``is_priority`` marks the legal priority in the queue and is sensitive: it says nothing of why.
    """

    class Status(models.TextChoices):
        SCHEDULED = "scheduled", gettext_lazy("Agendada")
        CONFIRMED = "confirmed", gettext_lazy("Confirmada")
        ARRIVED = "arrived", gettext_lazy("Paciente chegou")
        IN_PROGRESS = "in_progress", gettext_lazy("Em atendimento")
        COMPLETED = "completed", gettext_lazy("Realizada")
        NO_SHOW = "no_show", gettext_lazy("Falta")
        CANCELLED = "cancelled", gettext_lazy("Cancelada")

    PaymentKind = PaymentKind  # Kept under its first name: the choices now belong to the module.

    class CancelReason(models.TextChoices):
        PATIENT = "patient", gettext_lazy("Pedido do paciente")
        PROFESSIONAL = "professional", gettext_lazy("Pedido do profissional")
        CLINIC = "clinic", gettext_lazy("Pedido da clínica")
        RESCHEDULED = "rescheduled", gettext_lazy("Remarcada")
        OTHER = "other", gettext_lazy("Outro")

    class Contact(models.TextChoices):
        """What came of telling the patient that the time has to change (#462)."""

        TOLD = "told", gettext_lazy("Avisado")
        NO_ANSWER = "no_answer", gettext_lazy("Não atendeu")

    class Via(models.TextChoices):
        """Who confirmed or cancelled (#296): the staff on the pages, or the patient through a link."""

        STAFF = "staff", gettext_lazy("Pela clínica")
        PATIENT_LINK = "patient_link", gettext_lazy("Pelo paciente")

    schedule = models.ForeignKey(Schedule, on_delete=models.PROTECT, related_name="+")
    code = models.CharField(max_length=20)
    patient = models.ForeignKey(
        "med_patients.Patient", on_delete=models.PROTECT, related_name="med_scheduling_appointments"
    )
    appointment_type = models.ForeignKey(AppointmentType, on_delete=models.PROTECT, related_name="+")
    professional = models.ForeignKey(Professional, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    room = models.ForeignKey(Room, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.SCHEDULED)
    is_fit_in = models.BooleanField(default=False)
    billing_code = models.CharField(max_length=40, blank=True)
    payment_kind = models.CharField(max_length=12, choices=PaymentKind.choices, default=PaymentKind.PRIVATE)
    notes = models.TextField(blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    # Who confirmed (#205): shown on the appointment with the time; empty before the column existed.
    confirmed_by = models.ForeignKey(
        "sk_accounts.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    arrived_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=12, choices=CancelReason.choices, blank=True)
    cancel_note = models.CharField(max_length=200, blank=True)
    rescheduled_from = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    # Moved to another schedule (#297): the new appointment, set when this one is cancelled for it.
    rescheduled_to = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    # Who confirmed and who cancelled (#296); empty before they happened (and before the column existed).
    confirmed_via = models.CharField(max_length=12, choices=Via.choices, blank=True)
    cancelled_via = models.CharField(max_length=12, choices=Via.choices, blank=True)
    # Booked by the patient accepting a time offered from the waitlist (#298); empty: by the clinic.
    booked_via = models.CharField(max_length=12, choices=Via.choices, blank=True)
    mode = models.CharField(max_length=8, choices=Mode.choices, default=Mode.BOOKED)
    duration_minutes = models.PositiveSmallIntegerField(null=True, blank=True)
    arrival_number = models.PositiveIntegerField(null=True, blank=True)
    is_priority = models.BooleanField(default=False)
    # Copied from the kind when booked; changes only before the appointment starts.
    modality = models.CharField(max_length=10, choices=Modality.choices, default=Modality.IN_PERSON)
    # Booked by the patient in the portal (``book_external``), not by the reception.
    booked_online = models.BooleanField(default=False)
    # The ``sysid`` of the patient's health plan card it is paid by (#207); empty: as ``payment_kind``
    # says. Only the id, read by the patients app's service: a relation would keep the patient from
    # ever removing a card some appointment used.
    coverage_id = models.UUIDField(null=True, blank=True)
    # The mark of the list "A remarcar" (#462): whether the patient was told that the time has to change,
    # and when. Empty until somebody marks it, and again once the appointment moves.
    contact_outcome = models.CharField(max_length=10, choices=Contact.choices, blank=True)
    contacted_at = models.DateTimeField(null=True, blank=True)
    immutable_fields = ("schedule_id", "code", "patient_id", "rescheduled_from_id", "booked_online")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("organization", "code"), name="med_scheduling_appointment_code", violation_error_code="unique"
            ),
            models.CheckConstraint(
                condition=Q(starts_at__lt=models.F("ends_at")), name="med_scheduling_appointment_window"
            ),
            models.CheckConstraint(
                condition=Q(
                    status__in=("scheduled", "confirmed", "arrived", "in_progress", "completed", "no_show", "cancelled")
                ),
                name="med_scheduling_appointment_status",
            ),
            models.CheckConstraint(
                condition=Q(payment_kind__in=("private", "insurance", "courtesy")),
                name="med_scheduling_appointment_payment_kind",
            ),
            models.CheckConstraint(condition=Q(mode__in=("booked", "walk_in")), name="med_scheduling_appointment_mode"),
            models.CheckConstraint(
                condition=Q(modality__in=("in_person", "telehealth")), name="med_scheduling_appointment_modality"
            ),
            models.CheckConstraint(
                condition=Q(duration_minutes__isnull=True) | Q(duration_minutes__gte=5, duration_minutes__lte=480),
                name="med_scheduling_appointment_duration",
            ),
            models.CheckConstraint(
                condition=Q(arrival_number__isnull=True) | Q(mode="walk_in", arrival_number__gte=1),
                name="med_scheduling_appointment_arrival",
            ),
            # One number per arrival in a session (the schedule and the start of the period). A
            # cancelled appointment keeps its number: it is never given again.
            models.UniqueConstraint(
                fields=("schedule", "starts_at", "arrival_number"),
                condition=Q(arrival_number__isnull=False),
                name="med_scheduling_appointment_arrival_number",
                violation_error_code="unique",
            ),
        ]
        indexes = [
            models.Index(fields=("schedule", "starts_at"), name="med_sched_appt_schedule_start"),
            models.Index(fields=("patient", "starts_at"), name="med_sched_appt_patient_start"),
            models.Index(fields=("organization", "status", "starts_at"), name="med_sched_appt_status_start"),
        ]
        ordering = ("starts_at", "sysid")

    def __str__(self) -> str:
        return self.code


class AppointmentMove(OrganizationRecord):
    """Where and when an appointment was before a reschedule (#206): a line per move, never edited.

    Derived from the appointment (two hops from its schedule). A move in the same schedule is a line
    of the appointment itself; a move to another schedule cancels the appointment and books a new
    one (``rescheduled_from``), which gets the lines of the old one and the line of this move.
    """

    appointment = models.ForeignKey(Appointment, on_delete=models.PROTECT, related_name="+")
    from_schedule = models.ForeignKey(Schedule, on_delete=models.PROTECT, related_name="+")
    from_starts_at = models.DateTimeField()
    from_ends_at = models.DateTimeField()
    from_mode = models.CharField(max_length=8, choices=Mode.choices, default=Mode.BOOKED)
    moved_at = models.DateTimeField()
    immutable_fields = ("appointment_id", "from_schedule_id", "from_starts_at", "from_ends_at", "from_mode", "moved_at")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.CheckConstraint(
                condition=Q(from_starts_at__lt=models.F("from_ends_at")), name="med_scheduling_move_window"
            ),
            models.CheckConstraint(condition=Q(from_mode__in=("booked", "walk_in")), name="med_scheduling_move_mode"),
        ]
        indexes = [models.Index(fields=("appointment", "moved_at"), name="med_sched_move_appointment")]
        ordering = ("moved_at", "sysid")


class WaitlistEntry(OrganizationRecord):
    """A patient waiting for a slot; the reception books from here, nobody is booked automatically."""

    class Period(models.TextChoices):
        ANY = "any", gettext_lazy("Qualquer horário")
        MORNING = "morning", gettext_lazy("Manhã")
        AFTERNOON = "afternoon", gettext_lazy("Tarde")
        EVENING = "evening", gettext_lazy("Noite")

    class Priority(models.TextChoices):
        NORMAL = "normal", gettext_lazy("Normal")
        HIGH = "high", gettext_lazy("Alta")

    class Status(models.TextChoices):
        WAITING = "waiting", gettext_lazy("Aguardando")
        BOOKED = "booked", gettext_lazy("Agendado")
        CANCELLED = "cancelled", gettext_lazy("Cancelado")
        EXPIRED = "expired", gettext_lazy("Expirado")

    practice = models.ForeignKey(Practice, on_delete=models.PROTECT, related_name="+")
    patient = models.ForeignKey(
        "med_patients.Patient", on_delete=models.PROTECT, related_name="med_scheduling_waitlist"
    )
    appointment_type = models.ForeignKey(
        AppointmentType, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    schedule = models.ForeignKey(Schedule, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    preferred_period = models.CharField(max_length=10, choices=Period.choices, default=Period.ANY)
    earliest_date = models.DateField()
    latest_date = models.DateField(null=True, blank=True)
    priority = models.CharField(max_length=8, choices=Priority.choices, default=Priority.NORMAL)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.WAITING)
    note = models.CharField(max_length=200, blank=True)
    booked_appointment = models.ForeignKey(
        Appointment, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    immutable_fields = ("practice_id", "patient_id")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.CheckConstraint(
                condition=Q(latest_date__isnull=True) | Q(latest_date__gte=models.F("earliest_date")),
                name="med_scheduling_waitlist_dates",
            ),
            models.CheckConstraint(
                condition=Q(status__in=("waiting", "booked", "cancelled", "expired")),
                name="med_scheduling_waitlist_status",
            ),
        ]
        ordering = ("created_at", "sysid")


class ReturnRequest(OrganizationRecord):
    """A return the professional asked for at an appointment (#203), for whoever books in its schedule.

    Derived from the schedule of the appointment it came from: the professional who owns the
    schedule asks for it, and the reception that books there sees it in "Retornos a marcar" and
    books from it (``booked_appointment``) or dismisses it with a reason. Administrative only: the
    note to the reception is short and sensitive, and nothing of the record goes in it.
    """

    class Status(models.TextChoices):
        OPEN = "open", gettext_lazy("A marcar")
        BOOKED = "booked", gettext_lazy("Marcado")
        DISMISSED = "dismissed", gettext_lazy("Dispensado")

    schedule = models.ForeignKey(Schedule, on_delete=models.PROTECT, related_name="+")
    origin = models.ForeignKey(Appointment, on_delete=models.PROTECT, related_name="+")
    patient = models.ForeignKey("med_patients.Patient", on_delete=models.PROTECT, related_name="+")
    appointment_type = models.ForeignKey(
        AppointmentType, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    days = models.PositiveSmallIntegerField()
    target_date = models.DateField()
    note = models.CharField(max_length=120, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    booked_appointment = models.ForeignKey(
        Appointment, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    dismiss_reason = models.CharField(max_length=200, blank=True)
    immutable_fields = ("schedule_id", "origin_id", "patient_id", "days", "target_date")

    class Meta(OrganizationRecord.Meta):
        db_table = "med_scheduling_return"
        constraints = OrganizationRecord.Meta.constraints + [
            models.CheckConstraint(condition=Q(days__gte=1, days__lte=365), name="med_scheduling_return_days"),
            models.CheckConstraint(
                condition=Q(status__in=("open", "booked", "dismissed")), name="med_scheduling_return_status"
            ),
            # One open request per appointment: asking again is a mistake the service names.
            models.UniqueConstraint(
                fields=("origin",),
                condition=Q(status="open", deleted_at__isnull=True),
                name="med_scheduling_return_one_open",
                violation_error_code="unique",
            ),
        ]
        indexes = [models.Index(fields=("schedule", "status", "target_date"), name="med_sched_return_queue")]
        ordering = ("target_date", "sysid")
