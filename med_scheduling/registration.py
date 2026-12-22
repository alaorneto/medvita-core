"""Tables, gateway operations, sequences, events and jobs of the scheduling app, registered in ``ready()``."""

from __future__ import annotations

from django.utils.translation import gettext_lazy as _

APP_LABEL = "med_scheduling"


def _practice_update(record, *, user, values):
    """Generic gateway update of the practice: only the establishment fields."""
    for name, value in values.items():
        setattr(record, name, value)
    record.save(update_fields=set(values))


def register_practice_tables() -> None:
    from skeleton.system.record_operations import RecordOperations, register_record_operations
    from skeleton.system.registry import TableSpec, register

    from .models import AppointmentType, Practice, Professional, Room, RoomBlock

    register(
        TableSpec(
            model=Practice,
            description=_("Consultórios: dados do estabelecimento e a configuração de profissionais, salas e tipos."),
            label=_("Consultórios"),
            scope="organization",
            read_fields=(
                "name",
                "legal_name",
                "tax_id",
                "phone",
                "email",
                "address",
                "city",
                "state",
                "timezone",
                "is_default",
                "owner",
                "visibility",
            ),
            write_fields=("name", "legal_name", "phone", "email", "address", "city", "state"),
            sensitive_fields=(),
            expose_api=True,
        )
    )
    register_record_operations("med_scheduling.practice", RecordOperations(update=_practice_update))
    register(
        TableSpec(
            model=Professional,
            description=_("Profissionais de saúde do consultório; a autorização vem do consultório."),
            label=_("Profissionais"),
            scope="organization",
            read_fields=(
                "practice",
                "user",
                "display_name",
                "council",
                "council_number",
                "council_state",
                "council_region",
                "specialty",
                "rqe",
                "tax_id",
                "cns",
                "is_active",
            ),
            write_fields=(),
            sensitive_fields=(),
            personal_fields=("display_name", "council_number", "tax_id", "cns"),
            expose_api=False,
            access_parent="practice",
        )
    )
    register(
        TableSpec(
            model=Room,
            description=_("Salas e equipamentos do consultório."),
            label=_("Salas"),
            scope="organization",
            read_fields=("practice", "name", "kind", "is_active"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="practice",
        )
    )
    register(
        TableSpec(
            model=RoomBlock,
            description=_("Bloqueios de salas e equipamentos: manutenção e calibração."),
            label=_("Bloqueios de salas"),
            scope="organization",
            read_fields=("room", "starts_at", "ends_at", "reason", "note", "origin_app", "origin_key"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="room",
        )
    )
    register(
        TableSpec(
            model=AppointmentType,
            description=_("Tipos de atendimento do consultório: duração, forma de pagamento, cor e cobrança."),
            label=_("Tipos de atendimento"),
            scope="organization",
            read_fields=(
                "practice",
                "code",
                "name",
                "duration_minutes",
                "payment_kind",
                "color",
                "billing_code",
                "requires_room",
                "is_active",
                "modality",
                "online_booking",
                "discreet",
            ),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="practice",
        )
    )


def register_schedule_tables() -> None:
    from skeleton.system.record_operations import RecordOperations, register_record_operations
    from skeleton.system.registry import TableSpec, register

    from .models import AvailabilityRule, AvailabilityRuleType, Schedule, ScheduleAppointmentType, ScheduleBlock

    register(
        TableSpec(
            model=Schedule,
            description=_(
                "Agendas de profissionais, salas e equipamentos; cada uma projeta as consultas num calendário."
            ),
            label=_("Agendas"),
            scope="organization",
            read_fields=(
                "practice",
                "name",
                "professional",
                "room",
                "calendar",
                "slot_minutes",
                "booking_horizon_days",
                "is_active",
                "owner",
                "visibility",
                "online_booking",
                "online_min_notice_hours",
                "online_horizon_days",
                "offer_waitlist",
            ),
            write_fields=(),
            sensitive_fields=(),
            expose_api=True,
        )
    )
    # Schedules are created and shared only by SchedulingService (the calendar mirror depends on it).
    register_record_operations("med_scheduling.schedule", RecordOperations())
    register(
        TableSpec(
            model=ScheduleAppointmentType,
            description=_("Tipos de atendimento que cada agenda atende, com a duração própria da agenda."),
            label=_("Tipos da agenda"),
            scope="organization",
            read_fields=("schedule", "appointment_type", "duration_minutes", "allow_booked", "allow_walk_in"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="schedule",
        )
    )
    register(
        TableSpec(
            model=AvailabilityRule,
            description=_("Grade semanal de cada agenda e os períodos dos dias alterados."),
            label=_("Grade de horários"),
            scope="organization",
            read_fields=(
                "schedule",
                "weekday",
                "start_minute",
                "end_minute",
                "valid_from",
                "valid_until",
                "appointment_type",
                "mode",
                "capacity",
                "on_date",
            ),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="schedule",
        )
    )
    register(
        TableSpec(
            model=AvailabilityRuleType,
            description=_("Tipos de atendimento que cada período da grade semanal atende."),
            label=_("Tipos do período"),
            scope="organization",
            read_fields=("rule", "appointment_type"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="rule",
        )
    )
    register(
        TableSpec(
            model=ScheduleBlock,
            description=_("Bloqueios das agendas: férias, feriados, reuniões."),
            label=_("Bloqueios"),
            scope="organization",
            read_fields=("schedule", "starts_at", "ends_at", "reason", "note"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="schedule",
        )
    )


APPOINTMENT_SEQUENCE = "med_scheduling.appointment"
APPOINTMENT_EVENTS = (
    "booked",
    "rescheduled",
    "confirmed",
    "arrived",
    "started",
    "completed",
    "no_show",
    "cancelled",
    "modality_changed",
    "arrival_undone",
)
APPOINTMENT_PAYLOAD = (
    "code",
    "schedule",
    "patient",
    "appointment_type",
    "billing_code",
    "starts_at",
    "ends_at",
    "status",
    "mode",
    "modality",
)
# Version 2 of these two (#296, #297), additive: who confirmed or cancelled, why it was cancelled and,
# moved to another schedule, the new appointment. A consumer of version 1 reads what it always read.
EVENT_PAYLOAD_V2 = {
    "confirmed": (*APPOINTMENT_PAYLOAD, "confirmed_via"),
    "cancelled": (*APPOINTMENT_PAYLOAD, "cancel_reason", "cancelled_via", "rescheduled_to"),
}
RETURN_EVENT = "med_scheduling.return_requested"
RETURN_PAYLOAD = ("schedule", "origin", "patient", "appointment_type", "target_date", "status")


def register_appointments() -> None:
    from skeleton.events.registry import EventType, register_event_type
    from skeleton.sequences.registry import SequenceSpec, register_sequence
    from skeleton.system.registry import TableSpec, register

    from .models import Appointment, AppointmentMove

    register(
        TableSpec(
            model=Appointment,
            description=_("Consultas das agendas; as observações são sensíveis e nunca saem em eventos."),
            label=_("Consultas"),
            scope="organization",
            read_fields=(
                "schedule",
                "code",
                "patient",
                "appointment_type",
                "professional",
                "room",
                "starts_at",
                "ends_at",
                "status",
                "is_fit_in",
                "billing_code",
                "payment_kind",
                "notes",
                "confirmed_at",
                "confirmed_by",
                "arrived_at",
                "started_at",
                "completed_at",
                "cancelled_at",
                "cancel_reason",
                "cancel_note",
                "rescheduled_from",
                "mode",
                "duration_minutes",
                "arrival_number",
                "is_priority",
                "modality",
                "booked_online",
                "coverage_id",
                "rescheduled_to",
                "confirmed_via",
                "cancelled_via",
                "booked_via",
                "contact_outcome",
                "contacted_at",
            ),
            write_fields=(),
            # The priority mark lets one infer age, pregnancy or disability: it never leaves in an event.
            sensitive_fields=("notes", "cancel_note", "is_priority"),
            expose_api=False,
            access_parent="schedule",
        )
    )
    register(
        TableSpec(
            model=AppointmentMove,
            description=_("Remarcações de cada consulta: a agenda e o horário de antes (#206)."),
            label=_("Remarcações"),
            scope="organization",
            read_fields=("appointment", "from_schedule", "from_starts_at", "from_ends_at", "from_mode", "moved_at"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="appointment",
        )
    )
    register_sequence(
        SequenceSpec(key=APPOINTMENT_SEQUENCE, period="none", template="A{number:07d}", owner_app=APP_LABEL)
    )
    for name in APPOINTMENT_EVENTS:
        register_event_type(
            EventType(
                code=f"{APP_LABEL}.appointment_{name}",
                table_key="med_scheduling.appointment",
                payload_fields=EVENT_PAYLOAD_V2.get(name, APPOINTMENT_PAYLOAD),
                owner_app=APP_LABEL,
                version=2 if name in EVENT_PAYLOAD_V2 else 1,
            )
        )


ARRIVAL_NOTIFICATION = "med_scheduling.patient_arrived"


def arrival_link(user, row) -> str | None:
    """Where the arrival notice leads (#208): the appointment page.

    The appointment is a derived table without a generic page of the core, which calls this only
    after it re-authorized the person's read of the appointment; the link takes just the
    organization and the ``sysid``.
    """
    from django.urls import reverse

    if not row.target_sysid:
        return None
    return reverse("med_scheduling:appointment", args=(row.organization_id, row.target_sysid))


RESCHEDULE_NOTIFICATION = "med_scheduling.reschedule_requested"
RESCHEDULE_NOTICE_JOB = "med_scheduling.reschedule_notice"


def reschedule_link(user, row) -> str | None:
    """Where the request to reschedule leads (#462): the list, which shows only what the person books."""
    from django.urls import reverse

    return reverse("med_scheduling:to-reschedule", args=(row.organization_id,))


def register_reschedule_notice() -> None:
    """The job that tells the patient about the new time (#462); the patients app checks consent and channel."""
    from skeleton.jobs.registry import JobType, register_job_type

    from . import jobs

    register_job_type(
        JobType(
            code=RESCHEDULE_NOTICE_JOB,
            handler=jobs.reschedule_notice,
            payload_schema={"appointment_id": "uuid"},
            run_as="system",
            owner_app=APP_LABEL,
            label=_("Avisar o paciente do novo horário"),
        )
    )


def register_notifications() -> None:
    from skeleton.notifications.registry import NotificationField, NotificationType, register_notification_type

    register_notification_type(
        NotificationType(
            code=RESCHEDULE_NOTIFICATION,
            label="Pacientes para remarcar",
            # How many and in which schedule, never a patient.
            payload_fields=("schedule", "period", "count"),
            target_table_key="med_scheduling.scheduleblock",
            owner_app=APP_LABEL,
            open_url=reschedule_link,
            description=_("Quando alguém bloqueia um horário com pacientes marcados e pede à recepção para remarcar."),
            fields=(
                NotificationField("schedule", _("Agenda")),
                NotificationField("period", _("Período bloqueado")),
                NotificationField("count", _("Pacientes para remarcar")),
            ),
            title=_("Pacientes para remarcar na agenda {schedule}: {count}"),
            body=_(
                "A agenda {schedule} foi bloqueada ({period}). Veja quem precisa de outro horário na aba A remarcar."
            ),
        )
    )

    register_notification_type(
        NotificationType(
            code=ARRIVAL_NOTIFICATION,
            label="Paciente chegou",  # A plain string: the core inbox returns it as is.
            # The code, the hour on the practice's clock and the state (#208), never the patient.
            payload_fields=("code", "starts_at", "time", "status"),
            target_table_key="med_scheduling.appointment",
            owner_app=APP_LABEL,
            group_key="arrived:{target}",
            open_url=arrival_link,
            description=_("Quando a recepção registra a chegada do paciente numa consulta da agenda do profissional."),
            fields=(
                NotificationField("code", _("Código da consulta")),
                NotificationField("time", _("Hora da consulta")),
                NotificationField("status", _("Situação")),
            ),
            title=_("Paciente chegou: consulta {code} das {time}"),
            body=_("A consulta {code}, das {time}, está com a situação “{status}”."),
        )
    )


EXPIRE_WAITLIST_JOB = "med_scheduling.expire_waitlist"


def register_waitlist() -> None:
    from datetime import time

    from skeleton.jobs.periodic import register_periodic
    from skeleton.jobs.registry import JobType, register_job_type
    from skeleton.system.registry import TableSpec, register

    from . import jobs
    from .models import WaitlistEntry

    register(
        TableSpec(
            model=WaitlistEntry,
            description=_("Lista de espera do consultório; a observação é sensível."),
            label=_("Lista de espera"),
            scope="organization",
            read_fields=(
                "practice",
                "patient",
                "appointment_type",
                "schedule",
                "preferred_period",
                "earliest_date",
                "latest_date",
                "priority",
                "status",
                "note",
                "booked_appointment",
            ),
            write_fields=(),
            sensitive_fields=("note",),
            expose_api=False,
            access_parent="practice",
        )
    )
    register_job_type(
        JobType(code=EXPIRE_WAITLIST_JOB, handler=jobs.expire_waitlist, run_as="system", owner_app=APP_LABEL)
    )
    register_periodic(EXPIRE_WAITLIST_JOB, EXPIRE_WAITLIST_JOB, daily_at=time(6, 17))


def register_returns() -> None:
    """The returns asked for at an appointment (#203): derived from the schedule; the note is sensitive."""
    from skeleton.events.registry import EventType, register_event_type
    from skeleton.system.registry import TableSpec, register

    from .models import ReturnRequest

    register(
        TableSpec(
            model=ReturnRequest,
            description=_("Retornos pedidos numa consulta, para quem marca na agenda; o recado é sensível."),
            label=_("Retornos a marcar"),
            scope="organization",
            read_fields=(
                "schedule",
                "origin",
                "patient",
                "appointment_type",
                "days",
                "target_date",
                "note",
                "status",
                "booked_appointment",
                "dismiss_reason",
            ),
            write_fields=(),
            sensitive_fields=("note", "dismiss_reason"),
            expose_api=False,
            access_parent="schedule",
        )
    )
    # A return asked for (#299): ids, the target date and the state; never the note to the desk.
    register_event_type(
        EventType(
            code=RETURN_EVENT,
            table_key="med_scheduling.returnrequest",
            payload_fields=RETURN_PAYLOAD,
            owner_app=APP_LABEL,
        )
    )


def register_quota_metrics() -> None:
    """The number of active professionals, a metric a plan of the platform billing can limit."""
    from skeleton.service_api.billing import register_quota_metric

    register_quota_metric("med_scheduling.active_professionals", count_active_professionals)


def count_active_professionals(organization_id) -> int:
    from .models import Professional

    return Professional.objects.filter(organization_id=organization_id, is_active=True).count()


def register_token_scopes() -> None:
    """Named scopes of the REST API (#61); a broad OIDC token carries them too, the role still decides."""
    from skeleton.integrations.tokens.scopes import register_token_scope

    from .api_support import SCOPE_READ, SCOPE_WRITE

    register_token_scope(SCOPE_READ, _("Ler agendas, horários livres e consultas pela API"))
    register_token_scope(SCOPE_WRITE, _("Marcar consultas e mudar a situação delas pela API"))


def register_slots() -> None:
    """The slot of the appointment actions (#177): the appointment page and the reception board."""
    from .interface_slots import declare_slots

    declare_slots()
