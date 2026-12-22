"""\"Exames novos\" (#464): the results of the exams the professional ordered, to see and already seen.

Clinical content: only the sets of the archives the actor reads, and only of the actor's own orders,
with a line in the trail of each chart. The page's title, the address and the messages name neither
the exam nor the patient. The mark says who saw the result and when; it never changes the result.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext, ngettext
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from applications.med_patients.service_api import PatientService, clinic_page
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound

from .views import _context, _decimal_shown, _photo_text, _service

SEEN = "seen"  # ?show=seen: the results already seen.


def _patients(request: HttpRequest, listed: tuple[Any, ...]) -> dict[UUID, Any]:
    ids = tuple(dict.fromkeys(item.header.patient_id for item in listed))
    if not ids:
        return {}
    try:
        return {row.sysid: row for row in PatientService().summaries(actor=request.user, patient_ids=ids)}
    except (Forbidden, InvalidInput):
        return {}


def _rows(request: HttpRequest, listed: tuple[Any, ...]) -> list[dict[str, Any]]:
    """One row per exam; the row's actions are of the collection it came in."""
    patients = _patients(request, listed)
    rows = []
    for item in listed:
        for result in item.results:
            value = f"{_decimal_shown(result.value)} {result.unit}".strip() if result.value else ""
            rows.append(
                {
                    "header": item.header,
                    "result": result,
                    "value": value,
                    "range": _photo_text(result),
                    "patient": patients.get(item.header.patient_id),
                    "seen_at": item.seen_at,
                }
            )
    return rows


def _summary(count: int, out: int) -> str:
    if not count:
        return gettext("São os exames que você pediu.")
    text = ngettext("%(count)d resultado por ver", "%(count)d resultados por ver", count) % {"count": count}
    if out:
        text += ngettext(", %(count)d fora da faixa", ", %(count)d fora da faixa", out) % {"count": out}
    return gettext("%(summary)s. São os exames que você pediu.") % {"summary": text}


@never_cache
@clinic_page()
def exams_new(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The results to see, those out of the range first; ``?show=seen``, the ones already seen."""
    if not _service().archives(actor=request.user):
        raise Http404
    seen = request.GET.get("show") == SEEN
    listed = _service().ordered_lab_results(actor=request.user, seen=seen)
    rows = _rows(request, listed)
    address = reverse("med_records:exams_new", args=(organization_id,))
    out = sum(item.out_of_range for item in listed)
    return render(
        request,
        "med_records/exams_new.html",
        _context(
            organization_id,
            records_section="exams",
            rows=rows,
            seen=seen,
            description=gettext("Os exames que você pediu e já viu.") if seen else _summary(len(rows), out),
            views=[
                {"label": gettext("Por ver"), "url": address, "current": not seen},
                {"label": gettext("Já vistos"), "url": f"{address}?show={SEEN}", "current": seen},
            ],
        ),
    )


@require_POST
@clinic_page()
def lab_results_seen(request: HttpRequest, organization_id: UUID, result_set_id: UUID) -> HttpResponse:
    """ "Marcar como visto": from the list, back to it; from the results' page, back to the results."""
    try:
        with transaction.atomic():
            _service().mark_lab_results_seen(actor=request.user, result_set_id=result_set_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    except Conflict:
        messages.error(request, gettext("Só um resultado confirmado é marcado como visto."))
        return redirect("med_records:lab_results", organization_id, result_set_id)
    messages.success(request, gettext("Resultado marcado como visto."))
    if request.POST.get("from") == "list":
        return redirect("med_records:exams_new", organization_id)
    return redirect("med_records:lab_results", organization_id, result_set_id)
