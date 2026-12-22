"""What the finance app puts in the menu and on the organization's home (#460).

One entry for each way of working: "Financeiro" under its own subject for who pays the bills or
manages the access, and the same desk under "Balcão" for who only receives. The boxes of the home
read ``FinanceService`` with the person's own access. Order numbers, regions and slots are the
contract of docs/extension-points.md.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from django.urls import reverse
from django.utils import timezone as dj_timezone
from django.utils.translation import gettext, gettext_lazy, ngettext

ROWS_TEMPLATE = "skeleton/web/components/action-list.html"
OVERDUE_BUCKETS = ("1-30", "31-60", "61-90", "90+")
# How long the home remembers a closing with a difference; the next closing of the desk replaces it.
DIFFERENCE_DAYS = 7
WEEK_ROWS = 8
# The boxes that draw a table, which is its own card: the core leaves out the frame.
TABLE_BOXES = ("payables_week",)


def _service() -> Any:
    from .service_api import FinanceService

    return FinanceService()


def _organization_id() -> Any:
    from skeleton.tenancy.context import current_context

    return current_context().organization_id


def _today(actor: Any) -> date:
    from applications.med_patients.service_api import clinic_today

    return clinic_today(actor=actor)


def _local(moment: datetime, actor: Any) -> datetime:
    """On the clinic's clock: the request of a box is the core's, in the person's zone."""
    from applications.med_patients.service_api import clinic_local

    return clinic_local(moment, actor=actor)


def _brl(cents: int) -> str:
    from .templatetags.med_finance_format import brl

    return brl(cents)


def _url(name: str, *args: Any, query: str = "") -> str:
    address = reverse(f"med_finance:{name}", args=(_organization_id(), *args))
    return f"{address}?{query}" if query else address


def _days(count: int) -> str:
    return ngettext("%(count)d dia", "%(count)d dias", count) % {"count": count}


def _use(actor: Any) -> Any:
    from .service_api import FinanceService

    return FinanceService().finance_use(actor=actor)


def home_visible(*, actor: Any) -> bool:
    use = _use(actor)
    return use.manages or ((use.reads_desk or use.reads_wallet) and not use.counter)


def counter_visible(*, actor: Any) -> bool:
    return _use(actor).counter


# ------------------------------------------------------------------------------- the heading


def heading(*, actor: Any) -> Any:
    """ "Financeiro de hoje", for who pays the bills and neither attends nor manages the clinic."""
    from applications.med_patients.service_api import day_text
    from skeleton.system.dashboard_widgets import HomeHeading

    use = _use(actor)
    if not use.pays or use.manages:
        return None
    return HomeHeading(
        gettext("Financeiro de hoje"),
        gettext("%(day)s · o que vence, o que está atrasado e o que precisa ser conferido.")
        % {"day": day_text(_today(actor))},
    )


# ------------------------------------------------------------------------------- rows of "Precisa de você"


def reads_wallet(*, actor: Any, organization_id: Any = None) -> bool:
    return _use(actor).reads_wallet


def pays(*, actor: Any, organization_id: Any = None) -> bool:
    return _use(actor).pays


def _due(actor: Any, today: date) -> Any:
    """The bills overdue or due today, the oldest first, kept for the request: the menu counts them too."""
    from skeleton.service_api import request_memo

    return request_memo(
        "med_finance.home_due",
        (actor.pk, today),
        lambda: _service().bills(actor=actor, outstanding=True, end=today, page_size=100),
    )


def due_count(*, actor: Any) -> int:
    """How many bills are overdue or due today: the number beside "Financeiro" for who pays them."""
    return len(_due(actor, _today(actor)).items) if _use(actor).pays else 0


def _bill_row(bills: list[Any], *, more: bool, overdue: bool, today: date) -> dict[str, Any]:
    from .views import OUTSTANDING
    from .views_payables import _bills_query

    total = _brl(sum(bill.balance for bill in bills))
    first = bills[0]
    if len(bills) == 1 and not more:
        values = {"bill": first.description or first.supplier_name, "days": _days((today - first.due_date).days)}
        title = (gettext("%(bill)s: vencida há %(days)s") if overdue else gettext("%(bill)s: vence hoje")) % values
        detail = f"{total} · {first.supplier_name}"
        url = _url("bill", first.sysid)
    else:
        count = f"{len(bills)}+" if more else str(len(bills))
        title = (
            gettext("%(count)s contas a pagar vencidas") if overdue else gettext("%(count)s contas vencem hoje")
        ) % {"count": count}
        detail = total if not more else gettext("Mais de %(total)s") % {"total": total}
        if overdue:
            detail += " · " + gettext("a mais antiga há %(days)s") % {"days": _days((today - first.due_date).days)}
        url = _url(
            "bills",
            query=_bills_query(status=OUTSTANDING, due_to=today - timedelta(days=1))
            if overdue
            else _bills_query(status=OUTSTANDING, due_from=today, due_to=today),
        )
    return {
        "title": title,
        "detail": detail,
        "icon": "billing",
        "tone": "danger" if overdue else "warning",
        "action": {"label": gettext("Pagar"), "url": url, "subject": title},
    }


def bills_context(*, request: Any, actor: Any, organization_id: Any) -> dict[str, Any] | None:
    """The bills overdue and of today: one row each for who pays them, one in all for who only follows."""
    from .views import OUTSTANDING
    from .views_payables import _bills_query

    today = _today(actor)
    page = _due(actor, today)
    if not page.items:
        return None
    more = bool(page.next_cursor)
    overdue = [bill for bill in page.items if bill.due_date < today]
    due = [bill for bill in page.items if bill.due_date == today]
    if _use(actor).pays:
        rows = []
        if overdue:
            rows.append(_bill_row(overdue, more=more and not due, overdue=True, today=today))
        if due:
            rows.append(_bill_row(due, more=more, overdue=False, today=today))
        return {"rows": rows}
    count = len(page.items)
    title = ngettext(
        "%(count)s conta a pagar vencida ou de hoje", "%(count)s contas a pagar vencidas ou de hoje", count
    ) % {"count": f"{count}+" if more else count}
    detail = _brl(sum(bill.balance for bill in page.items))
    if more:
        detail = gettext("Mais de %(total)s") % {"total": detail}
    if overdue:
        detail += " · " + gettext("a mais antiga há %(days)s") % {"days": _days((today - overdue[0].due_date).days)}
    return {
        "rows": [
            {
                "title": title,
                "detail": detail,
                "icon": "billing",
                "tone": "danger" if overdue else "warning",
                "action": {
                    "label": gettext("Ver"),
                    "url": _url("bills", query=_bills_query(status=OUTSTANDING, due_to=today)),
                    "subject": title,
                },
            }
        ]
    }


def receivables_context(*, request: Any, actor: Any, organization_id: Any) -> dict[str, Any] | None:
    """The charges overdue: how many and how much, never a patient's name."""
    from .views import OUTSTANDING, _charges_query

    late = [item for item in _service().receivables(actor=actor).buckets if item.name in OVERDUE_BUCKETS and item.count]
    if not late:
        return None
    count = sum(item.count for item in late)
    title = ngettext("%(count)d conta a receber vencida", "%(count)d contas a receber vencidas", count) % {
        "count": count
    }
    detail = _brl(sum(item.amount for item in late))
    old = sum(item.count for item in late if item.name != "1-30")
    if old:
        detail += " · " + ngettext("%(count)d há mais de 30 dias", "%(count)d há mais de 30 dias", old) % {"count": old}
    return {
        "rows": [
            {
                "title": title,
                "detail": detail,
                "icon": "billing",
                "tone": "danger",
                "action": {
                    "label": gettext("Cobrar"),
                    "url": _url(
                        "charges",
                        query=_charges_query(status=OUTSTANDING, due_to=_today(actor) - timedelta(days=1)),
                    ),
                    "subject": title,
                },
            }
        ]
    }


def difference_visible(*, actor: Any, organization_id: Any = None) -> bool:
    use = _use(actor)
    return use.pays and use.reads_desk


def difference_context(*, request: Any, actor: Any, organization_id: Any) -> dict[str, Any] | None:
    """The last closing of the main desk, when the cash counted was not the expected."""
    from applications.med_patients.service_api import day_text
    from skeleton.service_api import NotFound

    try:
        sessions = _service().sessions(actor=actor, page_size=2).items
    except NotFound:
        return None  # No main desk.
    session = next((item for item in sessions if item.closed_at is not None), None)
    if session is None or not session.difference:
        return None
    if session.closed_at < dj_timezone.now() - timedelta(days=DIFFERENCE_DAYS):
        return None
    closed = _local(session.closed_at, actor)
    title = gettext("Caixa de %(day)s fechou com diferença") % {"day": day_text(closed.date()).lower()}
    missing = session.difference < 0
    amount = _brl(abs(session.difference))
    return {
        "rows": [
            {
                "title": title,
                "detail": (
                    gettext("Faltaram %(amount)s · fechado às %(time)s")
                    if missing
                    else gettext("Sobraram %(amount)s · fechado às %(time)s")
                )
                % {"amount": amount, "time": f"{closed:%H:%M}"},
                "icon": "billing",
                "tone": "warning",
                "action": {"label": gettext("Ver"), "url": _url("session", session.sysid), "subject": title},
            }
        ]
    }


# ------------------------------------------------------------------------------- boxes


def week_context(*, request: Any, actor: Any) -> dict[str, Any]:
    """The bills due from tomorrow to 7 days from now, each with the way to pay it."""
    from .views import OUTSTANDING
    from .views_payables import _bills_query

    today = _today(actor)
    first, last = today + timedelta(days=1), today + timedelta(days=7)
    page = _service().bills(actor=actor, outstanding=True, start=first, end=last, page_size=WEEK_ROWS)
    return {
        "rows": [{"bill": bill, "url": _url("bill", bill.sysid)} for bill in page.items],
        "writable": _use(actor).writes_wallet,
        "more_url": _url("bills", query=_bills_query(status=OUTSTANDING, due_from=first, due_to=last))
        if page.next_cursor
        else _url("bills"),
    }


def counter(*, actor: Any) -> bool:
    return _use(actor).counter


def cash_context(*, request: Any, actor: Any) -> dict[str, Any] | None:
    """The desk of the day for who receives at the counter: open or not, the cash and what came in."""
    desks = _service().desks(actor=actor)
    if not desks:
        return None
    desk = desks[0]
    session = _service().current_session(actor=actor, desk_id=desk.sysid)
    day = _service().daily_summary(actor=actor, date=_today(actor), desk_id=desk.sysid)
    if session is None:
        items = [
            {"label": gettext("Caixa"), "value": gettext("Fechado"), "detail": gettext("Abra para receber em dinheiro")}
        ]
    else:
        report = _service().session_report(actor=actor, session_id=session.sysid)
        opened = f"{_local(session.opened_at, actor):%H:%M}"
        items = [
            {
                "label": gettext("Em dinheiro"),
                "value": _brl(report.expected_cash),
                "detail": gettext("Aberto às %(time)s") % {"time": opened},
            }
        ]
    items.append({"label": gettext("Recebido hoje"), "value": _brl(day.received)})
    items.append(
        {
            "label": gettext("A receber hoje"),
            "value": _brl(day.open_due_total),
            "detail": ngettext("%(count)d conta", "%(count)d contas", day.open_due) % {"count": day.open_due},
        }
    )
    return {
        "heading": desk.name,
        "items": items,
        "action": {
            "label": gettext("Abrir o caixa") if session is None else gettext("Ver o caixa"),
            "url": _url("counter"),
        },
    }


def month_visible(*, actor: Any, organization_id: Any = None) -> bool:
    use = _use(actor)
    return (use.manages or use.pays) and (use.reads_desk or use.reads_wallet)


def month_context(*, request: Any, actor: Any, organization_id: Any) -> Any:
    """What came in, what went out and what is left of the month so far, for who sees both sides."""
    from skeleton.system.slots import Highlight

    today = _today(actor)
    totals = _service().period_totals(actor=actor, start=today.replace(day=1), end=today)
    found = []
    if totals.received is not None:
        found.append(Highlight(label=gettext("Recebido"), value=_brl(totals.received)))
    if totals.paid is not None:
        found.append(Highlight(label=gettext("Pago"), value=_brl(totals.paid)))
    if totals.received is not None and totals.paid is not None:
        left = totals.received - totals.paid
        found.append(
            Highlight(
                label=gettext("Resultado"),
                value=_brl(left),
                detail=gettext("Recebido menos pago, sem o que falta receber"),
            )
        )
    return tuple(found)


# ------------------------------------------------------------------------------- registration


def register_menu() -> None:
    from skeleton.system.navigation_counts import register_navigation_count
    from skeleton.system.navigation_visibility import register_navigation_visibility

    register_navigation_visibility("med_finance:home", home_visible)
    register_navigation_visibility("med_finance:counter", counter_visible)
    register_navigation_count("med_finance:home", due_count)


def register_home() -> None:
    from skeleton.system.dashboard_widgets import DashboardWidget, register_dashboard_widget, register_home_heading
    from skeleton.system.slots import SlotContribution, contribute

    register_home_heading("med_finance", heading, order=20)
    for name, label, region, order, visible, context in (
        ("payables_week", gettext_lazy("A pagar nos próximos 7 dias"), "main", 30, pays, week_context),
        ("cash_today", gettext_lazy("No caixa"), "side", 40, counter, cash_context),
    ):
        register_dashboard_widget(
            DashboardWidget(
                name=f"med_finance.{name}",
                owner_app="med_finance",
                label=label,
                template=f"med_finance/widgets/{name}.html",
                context=context,
                region=region,
                order=order,
                visible=visible,
                frame=name not in TABLE_BOXES,
            )
        )
    for name, label, order, visible, context in (
        ("home_bills", gettext_lazy("Contas a pagar"), 300, reads_wallet, bills_context),
        ("home_receivables", gettext_lazy("Contas a receber"), 310, difference_visible, receivables_context),
        ("home_difference", gettext_lazy("Diferença no caixa"), 320, difference_visible, difference_context),
    ):
        contribute(
            SlotContribution(
                slot="med_patients.home_pending",
                name=f"med_finance.{name}",
                owner_app="med_finance",
                label=label,
                order=order,
                visible=visible,
                context=context,
                template=ROWS_TEMPLATE,
            )
        )
    contribute(
        SlotContribution(
            slot="med_patients.home_month",
            name="med_finance.home_month",
            owner_app="med_finance",
            label=gettext_lazy("Dinheiro do mês"),
            order=20,
            visible=month_visible,
            context=month_context,
        )
    )
