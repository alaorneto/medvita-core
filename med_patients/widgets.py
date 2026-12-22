"""The next step of the clinic setup on top of the organization's home (#219, #460).

Only whom manages the access sees it, and only while a step is pending: "Próximo passo: agendas e
horários", with the way to go on. It is a box of the core's ``now`` region (the template draws the
core's highlight), and ``PatientService.setup_progress`` refuses anyone else.
"""

from __future__ import annotations

from typing import Any

from django.utils.translation import gettext, gettext_lazy

CLINIC_SETUP_WIDGET = "med_patients.clinic_setup"


def _progress(actor: Any) -> Any:
    from skeleton.service_api import request_memo

    from .service_api import PatientService

    return request_memo("med_patients.setup_progress", actor.pk, lambda: PatientService().setup_progress(actor=actor))


def clinic_setup_visible(*, actor: Any) -> bool:
    return _progress(actor).pending


def clinic_setup_context(*, request: Any, actor: Any) -> dict[str, Any] | None:
    from django.urls import reverse

    from skeleton.tenancy.context import current_context

    progress = _progress(actor)
    if not progress.pending:
        return None
    organization_id = current_context().organization_id
    # The assistant opens on the pending step, with every step on its side: one action is enough.
    setup_url = reverse("med_patients:clinic_setup", args=(organization_id,))
    return {
        "eyebrow": gettext("Configuração da clínica · passo %(number)d de %(total)d")
        % {"number": progress.done + 1, "total": progress.total},
        "title": gettext("Próximo passo: %(step)s") % {"step": progress.next_label},
        "detail": gettext(
            "Os passos seguem uma ordem e terminam com a clínica pronta para marcar consultas e receber."
        ),
        "primary": {"label": gettext("Continuar"), "url": setup_url, "icon": "arrow-right"},
    }


def register_widgets() -> None:
    from skeleton.system.dashboard_widgets import DashboardWidget, register_dashboard_widget

    register_dashboard_widget(
        DashboardWidget(
            name=CLINIC_SETUP_WIDGET,
            owner_app="med_patients",
            label=gettext_lazy("Configuração da clínica"),
            template="med_patients/widgets/clinic_setup.html",
            context=clinic_setup_context,
            capability="access.manage",
            deferred=False,  # Whether it shows is known with the page: what it draws costs nothing more.
            region="now",
            order=30,
            visible=clinic_setup_visible,
        )
    )
