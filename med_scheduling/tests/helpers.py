"""Shared preparation of the scheduling tests, through the public services of the suite."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from typing import Any
from unittest import mock

from applications.med_patients.service_api import PatientInput, PatientService

from ..service_api import SchedulingService


def setup_patients(clinic: Any, side: Any = None) -> Any:
    side = side or clinic.a
    with clinic.as_user(side.admin, side.organization) as admin:
        return PatientService().setup(
            actor=admin,
            name="Pacientes",
            writer_group_ids=(side.groups["reception"], side.groups["professionals"]),
            reader_group_ids=(side.groups["finance"],),
            idempotency_key="patients",
        )


def setup_practice(clinic: Any, side: Any = None, *, managers: tuple[str, ...] = ()) -> Any:
    """The default practice: every group reads; the groups in ``managers`` also change it (and the waitlist)."""
    side = side or clinic.a
    with clinic.as_user(side.admin, side.organization) as admin:
        return SchedulingService().setup(
            actor=admin,
            practice_name="Consultório Central",
            reader_group_ids=tuple(side.groups.values()),
            manager_group_ids=tuple(side.groups[name] for name in managers),
            idempotency_key="practice",
        )


def new_patient(clinic: Any, side: Any = None, **values: Any) -> Any:
    side = side or clinic.a
    values.setdefault("full_name", "Paciente da Agenda")
    with clinic.as_user(side.reception, side.organization) as actor:
        return PatientService().create(actor=actor, data=PatientInput(**values))


def as_admin(clinic: Any, side: Any = None) -> Any:
    side = side or clinic.a
    return clinic.as_user(side.admin, side.organization)


class Prepared:
    """The clinic fixture plus what a test prepared (``ready.schedule``), forwarding everything else."""

    def __init__(self, clinic: Any, **extra: Any) -> None:
        self._clinic = clinic
        self.__dict__.update(extra)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._clinic, name)


@contextmanager
def on_the_day(moment: Any) -> Iterator[Any]:
    """The clock at ``moment``: the arrival is registered only on the day of the appointment (#205).

    The service and the pages read ``django.utils.timezone.now``; a test that books on a coming
    Monday registers the arrival with this clock on that Monday.
    """
    with mock.patch("django.utils.timezone.now", return_value=moment):
        yield moment


def arrival_clock(name: str, appointment: Any) -> Any:
    """The clock a step of an appointment runs on: the arrival, on the day of the appointment (#205).

    Only ``check_in`` on another day than the clock's moves it, to the start of the appointment;
    everything else (and an arrival already on the day, as a test with a fixed clock books) keeps it.
    """
    from zoneinfo import ZoneInfo

    from django.utils import timezone

    zone = ZoneInfo("America/Sao_Paulo")
    if name != "check_in" or appointment.starts_at.astimezone(zone).date() == timezone.now().astimezone(zone).date():
        return nullcontext()
    return on_the_day(appointment.starts_at)
