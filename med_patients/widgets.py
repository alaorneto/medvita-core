"""The clinic setup card of the organization's home (#219), a widget of the core's dashboard slot.

Only whom manages the access sees it (the widget's gate is the capability ``access.manage``, and the
context asks ``PatientService.setup_progress``, which refuses anyone else): "Configuração da clínica:
2 de 4", with the next step and the list of steps.
"""

from __future__ import annotations

from typing import Any

from django.urls import NoReverseMatch, reverse
from django.utils.translation import gettext_lazy

CLINIC_SETUP_WIDGET = "med_patients.clinic_setup"


def clinic_setup_context(*, request: Any, actor: Any) -> dict[str, Any]:
    from skeleton.tenancy.context import current_context

    from .service_api import PatientService

    organization_id = current_context().organization_id
    progress = PatientService().setup_progress(actor=actor)
    next_url = ""
    if progress.next_url_name:
        try:
            next_url = reverse(progress.next_url_name, args=(organization_id,))
        except NoReverseMatch:
            next_url = ""
    return {
        "progress": progress,
        "next_url": next_url,
        "setup_url": reverse("med_patients:clinic_setup", args=(organization_id,)),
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
        )
    )
