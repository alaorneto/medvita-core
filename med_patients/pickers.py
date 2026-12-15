"""The choice of a patient searched on the server (#378), for the forms of every app of the suite.

``PatientChoiceField`` is the core's ``LiveChoiceField`` on the route ``med_patients:live-patients``,
which searches with ``PatientService.search`` in the request's context: the term goes by ``POST`` with
the CSRF token, never in the URL nor in a log, and each option is the name, with the code and the birth
date as its detail, the same that tell namesakes apart in the lists. A value sent is accepted only when
``PatientService.summaries`` returns it to the actor: a patient the actor does not read, or of another
organization, is refused with "Escolha uma opção da lista." and never drawn.

Other apps get it from ``applications.med_patients.service_api`` (as ``UnitInput``), never from here.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any
from uuid import UUID

from django.http import HttpRequest, HttpResponse
from django.urls import reverse
from django.utils import formats
from django.utils.translation import gettext, gettext_lazy

from skeleton.service_api import Forbidden, InvalidInput
from skeleton.web.form_widgets import LiveChoiceField
from skeleton.web.live_search import LiveOption, live_search_response

LIVE_LIMIT = 20


def patient_option(summary: Any) -> LiveOption:
    """A patient as an option: the name, then the code and the birth date (nothing of contact)."""
    detail = summary.code
    if summary.birth_date:
        detail = gettext("%(code)s · nascimento %(day)s") % {
            "code": summary.code,
            "day": formats.date_format(summary.birth_date, "SHORT_DATE_FORMAT"),
        }
    return LiveOption(str(summary.sysid), summary.display_name, detail)


def _uuids(values: Sequence[str]) -> tuple[UUID, ...]:
    found = []
    for value in values:
        try:
            found.append(UUID(str(value)))
        except ValueError:
            continue
    return tuple(found)


def readable_patient_options(actor: Any, values: Sequence[str]) -> list[LiveOption]:
    """The options of ``values`` the actor reads, in the order given; any other value is left out."""
    from .service_api import PatientService

    wanted = _uuids(values)[:200]
    if not wanted:
        return []
    try:
        return [patient_option(item) for item in PatientService().summaries(actor=actor, patient_ids=wanted)]
    except (Forbidden, InvalidInput):
        return []


def search_patient_options(actor: Any, term: str) -> Iterable[LiveOption]:
    """The patients the actor reads that match ``term`` (the registry's search), one option each."""
    from .service_api import PatientService

    try:
        page = PatientService().search(actor=actor, query=term, page_size=LIVE_LIMIT + 1)
    except (Forbidden, InvalidInput):
        return ()
    return (patient_option(item) for item in page.items)


class PatientChoiceField(LiveChoiceField):
    """One patient, searched on the server while the person types (#378).

    ``organization_id`` is the organization of the page (the route lives in it) and ``actor`` the person
    of the request, for whom ``resolve`` checks the value sent.
    """

    def __init__(self, *, organization_id: Any, actor: Any, **kwargs: Any) -> None:
        kwargs.setdefault("label", gettext_lazy("Paciente"))
        kwargs.setdefault("placeholder", gettext_lazy("Nome, CPF, código ou telefone"))
        super().__init__(
            source=reverse("med_patients:live-patients", args=(organization_id,)),
            resolve=lambda values: readable_patient_options(actor, values),
            **kwargs,
        )


def live_patients_response(request: HttpRequest) -> HttpResponse:
    """The answer of the route ``med_patients:live-patients``: only ``POST``, never the term echoed."""
    return live_search_response(request, lambda term: search_patient_options(request.user, term), limit=LIVE_LIMIT)
