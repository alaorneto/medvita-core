"""What the records app puts on the organization's home and in the menu (#460).

For who writes in a clinical archive: the own drafts without a signature and the reports to write, in
"Para resolver", and the number of drafts beside "Prontuário". On the highlight of the patient in
turn, what the professional needs before calling: allergies, exams out of range, medications and the
last visit, read through ``RecordsService`` (default deny, with the line of the read in the trail),
only of a patient who arrived.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from django.utils.translation import gettext, gettext_lazy, ngettext

ROWS_TEMPLATE = "skeleton/web/components/action-list.html"
MAX_DRAFTS = 100
NAMES = 2  # Allergies and medications named on the highlight; the others are a count.


def _service() -> Any:
    from .service_api import RecordsService

    return RecordsService()


def writes_an_archive(*, actor: Any, organization_id: Any = None) -> bool:
    return any(archive.writable for archive in _service().archives(actor=actor))


def _drafts(actor: Any) -> tuple[Any, ...]:
    from skeleton.service_api import request_memo

    return request_memo(
        "med_records.home_drafts", actor.pk, lambda: _service().my_drafts(actor=actor, limit=MAX_DRAFTS)
    )


def draft_count(*, actor: Any) -> int:
    """The own drafts without a signature: the number beside "Prontuário" (up to 100)."""
    return len(_drafts(actor)) if writes_an_archive(actor=actor) else 0


def _age(since: datetime, actor: Any) -> str:
    from applications.med_patients.service_api import clinic_local, clinic_today

    days = (clinic_today(actor=actor) - clinic_local(since, actor=actor).date()).days
    if days <= 0:
        return gettext("hoje")
    return ngettext("há %(days)d dia", "há %(days)d dias", days) % {"days": days}


def to_finish_context(*, request: Any, actor: Any, organization_id: Any) -> dict[str, Any] | None:
    """The drafts to sign and the reports to write: how many and since when, never a patient."""
    from django.urls import reverse

    rows = []
    drafts = _drafts(actor)
    if drafts:
        count = len(drafts)
        title = ngettext("%(count)s rascunho para assinar", "%(count)s rascunhos para assinar", count) % {
            "count": f"{count}+" if count == MAX_DRAFTS else count
        }
        rows.append(
            {
                "title": title,
                "detail": gettext("O mais antigo mudou %(age)s")
                % {"age": _age(min(draft.updated_at for draft in drafts), actor)},
                "icon": "files",
                "tone": "warning",
                "action": {
                    "label": gettext("Abrir"),
                    "url": reverse("med_records:drafts", args=(organization_id,)),
                    "subject": title,
                },
            }
        )
    reports = _service().pending_report_count(actor=actor)
    if reports:
        title = ngettext("%(count)d laudo por fazer", "%(count)d laudos por fazer", reports) % {"count": reports}
        rows.append(
            {
                "title": title,
                "detail": gettext("Pedidos com exame realizado aqui, sem laudo emitido"),
                "icon": "files",
                "action": {
                    "label": gettext("Ver"),
                    "url": reverse("med_records:reports_pending", args=(organization_id,)),
                    "subject": title,
                },
            }
        )
    return {"rows": rows} if rows else None


def reads_an_archive(*, actor: Any, organization_id: Any = None) -> bool:
    return bool(_service().archives(actor=actor))


def new_exams_context(*, request: Any, actor: Any, organization_id: UUID) -> Any:
    """ "2 exames por ver": how many results of the own orders arrived, and since when; never which nor whose."""
    from django.urls import reverse

    new = _service().new_lab_results(actor=actor)
    if not new.results:
        return None
    title = ngettext("%(count)d exame por ver", "%(count)d exames por ver", new.results) % {"count": new.results}
    row = {
        "title": title,
        "detail": gettext("O mais antigo chegou %(age)s") % {"age": _age(new.since, actor)},
        "icon": "files",
        "action": {
            "label": gettext("Ver"),
            "url": reverse("med_records:exams_new", args=(organization_id,)),
            "subject": title,
        },
    }
    return {"rows": [row]}


def reads_the_chart(*, actor: Any, appointment_id: UUID, patient_id: UUID) -> bool:
    return bool(_service().charts_for_patient(actor=actor, patient_id=patient_id))


def _names(names: list[str]) -> str:
    text = ", ".join(names[:NAMES])
    left = len(names) - NAMES
    return gettext("%(names)s e mais %(count)d") % {"names": text, "count": left} if left > 0 else text


def turn_context(*, request: Any, actor: Any, appointment_id: UUID, patient_id: UUID) -> Any:
    from applications.med_patients.service_api import clinic_local
    from skeleton.system.slots import Highlight

    charts = _service().charts_for_patient(actor=actor, patient_id=patient_id)
    if not charts:
        return None
    summary = _service().chart_summary(actor=actor, chart_id=charts[0].sysid)
    found = []
    if summary.allergies:
        names = [item.substance for item in summary.allergies]
        found.append(Highlight(label=ngettext("Alergia", "Alergias", len(names)), value=_names(names), tone="warning"))
    last = next((item for item in summary.latest if item.signed and item.appointment_id != appointment_id), None)
    if last is not None:
        when = clinic_local(last.occurred_at, actor=actor)
        found.append(
            Highlight(
                label=gettext("Último atendimento"),
                value=f"{when:%d/%m/%Y}",
                href_name="med_records:patient_section",
                href_args=("patient_id",),
            )
        )
    if summary.medications:
        found.append(Highlight(label=gettext("Em uso"), value=_names([item.name for item in summary.medications])))
    return tuple(found)


def turn_labs_context(*, request: Any, actor: Any, appointment_id: UUID, patient_id: UUID) -> Any:
    from skeleton.system.slots import Highlight

    charts = _service().charts_for_patient(actor=actor, patient_id=patient_id)
    summary = _service().lab_latest_summary(actor=actor, chart_id=charts[0].sysid) if charts else None
    if summary is None or not summary.out_of_range:
        return None
    count = summary.out_of_range
    return Highlight(
        label=gettext("Fora da faixa"),
        value=count,
        unit=ngettext("exame", "exames", count),
        tone="warning",
        href_name="med_records:patient_labs",
        href_args=("patient_id",),
    )


def register() -> None:
    from skeleton.system.navigation_counts import register_navigation_count
    from skeleton.system.slots import SlotContribution, contribute

    register_navigation_count("med_records:home", draft_count)
    contribute(
        SlotContribution(
            slot="med_patients.home_to_finish",
            name="med_records.home_to_finish",
            owner_app="med_records",
            label=gettext_lazy("Rascunhos e laudos"),
            order=10,
            visible=writes_an_archive,
            context=to_finish_context,
            template=ROWS_TEMPLATE,
        )
    )
    contribute(
        SlotContribution(
            slot="med_patients.home_to_finish",
            name="med_records.home_new_exams",
            owner_app="med_records",
            label=gettext_lazy("Exames novos"),
            order=20,
            visible=reads_an_archive,
            context=new_exams_context,
            template=ROWS_TEMPLATE,
        )
    )
    for name, label, order, context in (
        ("turn_chart", gettext_lazy("Alergias e último atendimento"), 10, turn_context),
        ("turn_labs", gettext_lazy("Exames fora da faixa"), 20, turn_labs_context),
    ):
        contribute(
            SlotContribution(
                slot="med_scheduling.turn_highlights",
                name=f"med_records.{name}",
                owner_app="med_records",
                label=label,
                order=order,
                visible=reads_the_chart,
                context=context,
            )
        )
