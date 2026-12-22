"""The organization's home of the clinic (#460): the boxes that gather rows of every app.

The core draws three regions (``now``, ``main``, ``side``) with what the apps register. This app
owns what belongs to no single one: the greeting, the next step of the clinic setup, the lists
"Precisa de você" and "Para resolver" and the card of the month. Their rows come from slots any app
fills by name, without importing this one:

| Slot | Kind | Subject | Box |
|---|---|---|---|
| ``med_patients.home_pending`` | panel | ``organization_id`` | main, "Precisa de você": what the work of the day asks of the person |
| ``med_patients.home_to_finish`` | panel | ``organization_id`` | side, "Para resolver": what the person started and has not finished |
| ``med_patients.home_month`` | highlight | ``organization_id`` | side, "Mês até hoje": numbers of the month so far |

A panel's ``context`` returns ``{"rows": [...]}``, the rows of the core's ``action-list.html``, or
``None``; its ``visible`` says who the contribution is for and runs with the page, so it only reads
facts kept for the request. A box shows to who some contribution is for; what it finds comes in the
deferred request of the box. Orders and names are the contract of docs/extension-points.md.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from django.utils.translation import gettext, gettext_lazy, ngettext

from skeleton.system.slots import Slot

logger = logging.getLogger(__name__)

HOME_PENDING = "med_patients.home_pending"
HOME_TO_FINISH = "med_patients.home_to_finish"
HOME_MONTH = "med_patients.home_month"
# The template of a contribution to the two lists: the box draws the rows of all of them in one list.
ROWS_TEMPLATE = "skeleton/web/components/action-list.html"
INVOICE_NOTICE_DAYS = 7

HOME_SLOTS = (
    Slot(
        name=HOME_PENDING,
        owner_app="med_patients",
        kind="panel",
        subject=("organization_id",),
        label=gettext_lazy("Início: precisa de você"),
        description=gettext_lazy("Linhas da lista do início com o que o trabalho do dia pede à pessoa."),
        audience="member",
        limit=20,
    ),
    Slot(
        name=HOME_TO_FINISH,
        owner_app="med_patients",
        kind="panel",
        subject=("organization_id",),
        label=gettext_lazy("Início: para resolver"),
        description=gettext_lazy("Linhas da lista do início com o que a pessoa começou e não terminou."),
        audience="member",
        limit=12,
    ),
    Slot(
        name=HOME_MONTH,
        owner_app="med_patients",
        kind="highlight",
        subject=("organization_id",),
        label=gettext_lazy("Início: o mês até hoje"),
        description=gettext_lazy("Números do mês no cartão lateral do início."),
        audience="member",
        limit=8,
    ),
)


def declare_home_slots() -> None:
    from skeleton.system.slots import declare_slot

    for slot in HOME_SLOTS:
        declare_slot(slot)


def _organization_id() -> Any:
    from skeleton.tenancy.context import current_context

    return current_context().organization_id


def _someone_contributes(slot_name: str, actor: Any) -> bool:
    """Whether some contribution to the slot is for the actor: the box shows only then."""
    from .slots import offered

    return bool(offered(HOME_BY_NAME[slot_name], actor=actor, organization_id=_organization_id()))


HOME_BY_NAME = {slot.name: slot for slot in HOME_SLOTS}


def pending_visible(*, actor: Any) -> bool:
    return _someone_contributes(HOME_PENDING, actor)


def to_finish_visible(*, actor: Any) -> bool:
    return _someone_contributes(HOME_TO_FINISH, actor)


def month_visible(*, actor: Any) -> bool:
    return _someone_contributes(HOME_MONTH, actor)


def _rows(request: Any, slot_name: str) -> list[dict[str, Any]]:
    """The rows of every contribution to the slot, by its order; what is not a row is left out and logged."""
    from skeleton.web.slots import resolve_slot

    rows: list[dict[str, Any]] = []
    for item in resolve_slot(request, slot_name, load_deferred=True, organization_id=_organization_id()):
        found = item.data.get("rows") if isinstance(item.data, Mapping) else None
        if not isinstance(found, list | tuple) or not all(
            isinstance(row, Mapping) and row.get("title") for row in found
        ):
            logger.warning("med_patients.home_rows_invalid", extra={"contribution": item.contribution.name})
            continue
        rows += [dict(row) for row in found]
    return rows


def pending_context(*, request: Any, actor: Any) -> dict[str, Any]:
    return {"rows": _rows(request, HOME_PENDING)}


def to_finish_context(*, request: Any, actor: Any) -> dict[str, Any]:
    return {"rows": _rows(request, HOME_TO_FINISH)}


def month_context(*, request: Any, actor: Any) -> dict[str, Any]:
    from django.utils.dateformat import format as date_format

    from skeleton.web.slots import resolve_slot

    from .clock import clinic_today

    items = [
        {"label": highlight.label, "value": highlight.value, "unit": highlight.unit, "detail": highlight.detail}
        | {"url": url}
        for item in resolve_slot(request, HOME_MONTH, organization_id=_organization_id())
        for highlight, url in zip(item.data, item.urls, strict=False)
    ]
    today = clinic_today(actor=actor)
    if today.day == 1:
        span = gettext("Só hoje, 1º de %(month)s") % {"month": date_format(today, "F").lower()}
    else:
        span = gettext("De 1º a %(day)d de %(month)s") % {"day": today.day, "month": date_format(today, "F").lower()}
    return {"heading": span, "items": items}


# ------------------------------------------------------------------ the owner's system invoice


def invoice_visible(*, actor: Any, organization_id: Any) -> bool:
    from skeleton.service_api.access import AccessService

    return "billing.view" in AccessService().capabilities(actor=actor)


def invoice_context(*, request: Any, actor: Any, organization_id: Any) -> dict[str, Any] | None:
    """The open invoices of the system due in the next days or already late: what only the owner pays."""
    from django.urls import NoReverseMatch, reverse
    from django.utils.formats import number_format

    from skeleton.common.money import exponent, format_amount
    from skeleton.service_api.access import AccessService
    from skeleton.service_api.billing import BillingService

    from .clock import clinic_local, clinic_today

    today = clinic_today(actor=actor)
    manages = "billing.manage" in AccessService().capabilities(actor=actor)
    try:
        url = reverse("billing-overview", args=(organization_id,))
    except NoReverseMatch:
        return None  # The billing pages are off in this instance.
    rows = []
    for invoice in BillingService().list_invoices(actor=actor, page_size=20).items:
        days = (clinic_local(invoice.due_at, actor=actor).date() - today).days
        if invoice.status != "open" or days > INVOICE_NOTICE_DAYS:
            continue
        if days < 0 and manages:
            continue  # The core's own list of the home has the overdue invoice for who pays it.
        if days < 0:
            title = ngettext(
                "Fatura do sistema vencida há %(days)d dia", "Fatura do sistema vencida há %(days)d dias", -days
            ) % {"days": -days}
        elif days == 0:
            title = gettext("Fatura do sistema vence hoje")
        else:
            title = ngettext(
                "Fatura do sistema vence em %(days)d dia", "Fatura do sistema vence em %(days)d dias", days
            ) % {"days": days}
        due = Decimal(format_amount(invoice.total - invoice.amount_paid, invoice.currency))
        amount = number_format(due, exponent(invoice.currency), force_grouping=True)
        amount = f"R$ {amount}" if invoice.currency == "BRL" else f"{amount} {invoice.currency}"
        rows.append(
            {
                "title": title,
                "detail": f"{amount} · {invoice.number}",
                "icon": "billing",
                "tone": "danger" if days < 0 else "warning",
                "action": {"label": gettext("Pagar"), "url": url, "subject": title},
            }
        )
    return {"rows": rows} if rows else None


# --------------------------------------------------------------------------------- the heading


def heading(*, actor: Any) -> Any:
    """The greeting of who no other app of the clinic greets: the owner, with the day."""
    from skeleton.service_api.access import AccessService
    from skeleton.system.dashboard_widgets import HomeHeading

    from .clock import clinic_today, day_text, person_greeting

    day = day_text(clinic_today(actor=actor))
    line = day
    if "access.manage" in AccessService().capabilities(actor=actor):
        line = gettext("%(day)s · a clínica em uma tela.") % {"day": day}
    return HomeHeading(person_greeting(actor=actor), line)


def register_home() -> None:
    from skeleton.system.dashboard_widgets import DashboardWidget, register_dashboard_widget, register_home_heading
    from skeleton.system.slots import SlotContribution, contribute

    contribute(
        SlotContribution(
            slot=HOME_PENDING,
            name="med_patients.home_invoice",
            owner_app="med_patients",
            label=gettext_lazy("Fatura do sistema"),
            order=110,
            visible=invoice_visible,
            context=invoice_context,
            template=ROWS_TEMPLATE,
        )
    )
    for name, label, region, order, visible, context, template in (
        ("home_pending", gettext_lazy("Precisa de você"), "main", 20, pending_visible, pending_context, "rows"),
        ("home_to_finish", gettext_lazy("Para resolver"), "side", 10, to_finish_visible, to_finish_context, "rows"),
        ("home_month", gettext_lazy("Mês até hoje"), "side", 50, month_visible, month_context, "values"),
    ):
        register_dashboard_widget(
            DashboardWidget(
                name=f"med_patients.{name}_box",
                owner_app="med_patients",
                label=label,
                template=f"med_patients/widgets/home_{template}.html",
                context=context,
                region=region,
                order=order,
                visible=visible,
            )
        )
    register_home_heading("med_patients", heading, order=30)
