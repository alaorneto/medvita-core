"""The read trail of the chart: who read clinical content, what, when and from where.

The core audit covers writes only. Every service method that returns clinical content calls
``record_access`` after authorizing the read; the row is written by the service (the reader only
needs read access) and repeated reads of the same target by the same person, from the same
origin, within five minutes are recorded once.

The origin comes from the credential of the request, which the core names in the context's
``source``: ``http`` for a web session, ``http:oidc:<client_id>`` for a native client and
``http:token:<prefix>`` for an API token (#61). Only the client id of a native client is kept: it
identifies an application registered by the operator, never a person or a secret.

Another app records the reads of its own clinical content through ``RecordsService.record_read``
(#183), which lands here too: the row names the app (``target_app``), its table and the internal
place the read came from (``via``), with the same origin and the same five-minute window.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from django.utils import timezone

DEDUPLICATION = timedelta(minutes=5)
NATIVE_CLIENT_SOURCE = "http:oidc:"
PORTAL_SOURCE = "http:portal"
API_TOKEN_SOURCE = "http:token:"  # noqa: S105 - the source prefix the core gives a token request, not a secret


def request_origin(source: str) -> tuple[str, str]:
    """``(origin, client_id)`` of a read, from the ``source`` of the context."""
    from .models import AccessLog

    if source == "http":
        return AccessLog.Origin.WEB, ""
    if source == PORTAL_SOURCE:  # The external person of the portal (#424): the patient or who acts for them.
        return AccessLog.Origin.PORTAL, ""
    if source.startswith(NATIVE_CLIENT_SOURCE):
        return AccessLog.Origin.NATIVE_CLIENT, source.removeprefix(NATIVE_CLIENT_SOURCE)[:64]
    if source.startswith(API_TOKEN_SOURCE):
        return AccessLog.Origin.API_TOKEN, ""
    return AccessLog.Origin.OTHER, ""


def record_access(actor: Any, chart: Any, action: str, target: Any = None) -> None:
    """Record a read of clinical content of ``chart`` (a PatientChart), after it was authorized."""
    write_access(
        actor,
        chart,
        action,
        target_table=target._meta.label_lower if target is not None else "",
        target_id=target.pk if target is not None else None,
    )


def record_accesses(actor: Any, chart: Any, action: str, targets: list[Any]) -> None:
    """Record the reads of several targets of one chart at once (#354): one query finds those already recorded.

    The same row and the same five-minute window as ``record_access``; a page that reads twenty
    encounters costs one query (plus a row for each target not read in the window), not twenty.
    """
    record_chart_accesses(actor, action, [(chart, target) for target in targets])


def record_chart_accesses(actor: Any, action: str, reads: list[tuple[Any, Any]]) -> None:
    """Record the reads of targets of several charts, ``(chart, target)``, with one query for the lines there are (#464).

    The same rows as ``record_accesses``: a list with the results of many patients costs one check,
    not one for each chart.
    """
    from skeleton.tenancy.context import current_context

    from .models import AccessLog

    if not reads:
        return
    now = timezone.now()
    origin, client_id = request_origin(current_context().source or "")
    table = reads[0][1]._meta.label_lower
    recent = set(
        AccessLog.objects.filter(
            chart_id__in={chart.pk for chart, _target in reads},
            actor_id=actor.pk,
            action=action,
            target_app="",
            target_table=table,
            target_id__in=[target.pk for _chart, target in reads],
            origin=origin,
            client_id=client_id,
            at__gte=now - DEDUPLICATION,
        ).values_list("target_id", flat=True)
    )
    for chart, target in reads:
        if target.pk in recent:
            continue
        recent.add(target.pk)
        AccessLog(
            organization_id=chart.organization_id,
            chart_id=chart.pk,
            actor_id=actor.pk,
            action=action,
            target_app="",
            target_table=table,
            target_id=target.pk,
            via="",
            origin=origin,
            client_id=client_id,
            at=now,
        ).save()


def write_access(
    actor: Any,
    chart: Any,
    action: str,
    *,
    target_table: str = "",
    target_id: Any = None,
    target_app: str = "",
    via: str = "",
) -> None:
    """Write the row of a read, once per person, action, target and origin within ``DEDUPLICATION``.

    The lines of the chart already written by this person from this origin in the window are read
    once per request (#364): a patient page records the chart, its lists and the reads of other
    apps, each one a check of its own before. After a record write the core's ``request_memo``
    keeps nothing, so a line this request wrote is always seen by the next check.
    """
    from skeleton.service_api import request_memo
    from skeleton.tenancy.context import current_context

    from .models import AccessLog

    now = timezone.now()
    origin, client_id = request_origin(current_context().source or "")

    def written() -> frozenset[tuple[Any, ...]]:
        rows = AccessLog.objects.filter(
            chart_id=chart.pk,
            actor_id=actor.pk,
            origin=origin,
            client_id=client_id,
            at__gte=now - DEDUPLICATION,
        )
        return frozenset(rows.values_list("action", "target_app", "target_table", "target_id"))

    recent = request_memo(
        "med_records.recent_reads", (chart.pk, getattr(actor, "pk", None), origin, client_id), written
    )
    # Text, not the enum member of a caller: a member hashes by its name, never equal to the column's value.
    if (str(action), str(target_app), str(target_table), target_id) in recent:
        return
    AccessLog(
        organization_id=chart.organization_id,
        chart_id=chart.pk,
        actor_id=actor.pk,
        action=action,
        target_app=target_app,
        target_table=target_table,
        target_id=target_id,
        via=via,
        origin=origin,
        client_id=client_id,
        at=now,
    ).save()
