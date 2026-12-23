"""Where "Pacientes" is in the menu of each person (#460): only presentation, every page authorizes.

Who registers patients (or manages the access) has it under "Atendimento"; who only consults the
registry, under "Gestão", through a route of its own that opens the same list.
"""

from __future__ import annotations

from typing import Any


def _use(actor: Any) -> str:
    from skeleton.service_api import request_memo
    from skeleton.service_api.access import AccessService

    from .policies import ids_allowed, readable_registries, writable_registry_ids

    def load() -> str:
        if "access.manage" in AccessService().capabilities(actor=actor):
            return "register"
        # The menu of every page asks this (#464): who registers needs one query, not two.
        if writable_registry_ids(actor):
            return "register"
        return "consult" if ids_allowed(readable_registries, actor) else ""

    return request_memo("med_patients.menu", actor.pk, load)


def list_visible(*, actor: Any) -> bool:
    return _use(actor) == "register"


def consult_visible(*, actor: Any) -> bool:
    return _use(actor) == "consult"


def register_menu() -> None:
    from skeleton.system.navigation_visibility import register_navigation_visibility

    register_navigation_visibility("med_patients:list", list_visible)
    register_navigation_visibility("med_patients:consult", consult_visible)
