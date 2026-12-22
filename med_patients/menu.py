"""Where "Pacientes" is in the menu of each person (#460): only presentation, every page authorizes.

Who registers patients (or manages the access) has it under "Atendimento"; who only consults the
registry, under "Gestão", through a route of its own that opens the same list.
"""

from __future__ import annotations

from typing import Any


def _use(actor: Any) -> str:
    from skeleton.service_api import Forbidden, request_memo
    from skeleton.service_api.access import AccessService

    from .service_api import PatientService

    def load() -> str:
        if "access.manage" in AccessService().capabilities(actor=actor):
            return "register"
        try:
            registries = PatientService().registries(actor=actor)
        except Forbidden:
            return ""
        if any(item.writable for item in registries):
            return "register"
        return "consult" if registries else ""

    return request_memo("med_patients.menu", actor.pk, load)


def list_visible(*, actor: Any) -> bool:
    return _use(actor) == "register"


def consult_visible(*, actor: Any) -> bool:
    return _use(actor) == "consult"


def register_menu() -> None:
    from skeleton.system.navigation_visibility import register_navigation_visibility

    register_navigation_visibility("med_patients:list", list_visible)
    register_navigation_visibility("med_patients:consult", consult_visible)
