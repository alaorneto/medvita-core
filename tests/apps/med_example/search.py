"""Search provider, recent accesses and patient context signal of the reference app (#392, #393)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from django.urls import reverse

from skeleton.system.search_providers import (
    HitBadge,
    ProviderHit,
    ProviderResults,
    SearchProvider,
    SearchSignal,
    Signal,
    register_search_provider,
    register_search_signal,
)
from skeleton.tenancy.context import current_context

BOARD_CONCEPT = "med_example.board"


def board_hit(organization_id: Any, board: Any) -> ProviderHit:
    return ProviderHit(
        label=board.name,
        url=reverse("med_example:board", kwargs={"organization_id": organization_id, "board_id": board.sysid}),
        ref=board.sysid,
        concept=BOARD_CONCEPT,
    )


def search_boards(*, actor: Any, term: str, limit: int) -> ProviderResults:
    from .service_api import ExampleService

    boards = ExampleService().boards(actor=actor, query=term)
    organization_id = current_context().organization_id
    return ProviderResults(
        hits=tuple(board_hit(organization_id, board) for board in boards[:limit]),
        has_more=len(boards) > limit,
    )


def resolve_boards(*, actor: Any, refs: tuple[UUID, ...]) -> Mapping[UUID, ProviderHit]:
    from .service_api import ExampleService

    if not refs:
        return {}
    organization_id = current_context().organization_id
    boards = ExampleService().boards(actor=actor, board_ids=tuple(refs)[:50])
    return {board.sysid: board_hit(organization_id, board) for board in boards}


def annotate_patient_notes(*, actor: Any, refs: tuple[UUID, ...]) -> Mapping[UUID, Signal]:
    from .service_api import ExampleService

    if not refs:
        return {}
    badge = HitBadge(text="Nota de exemplo", tone="neutral")
    return {
        patient_id: Signal(badge=badge, weight=15)
        for patient_id in ExampleService().patients_with_kept_notes(actor=actor, patient_ids=tuple(refs)[:20])
    }


BOARDS = SearchProvider(
    name="med_example.boards",
    owner_app="med_example",
    label="Quadros de exemplo",
    search=search_boards,
    order=70,
    table_key="med_example.exampleboard",
    action="read",
    concept=BOARD_CONCEPT,
    resolve=resolve_boards,
)
PATIENT_NOTES = SearchSignal(
    name="med_example.patient_notes",
    owner_app="med_example",
    concept="med_patients.patient",
    providers=("med_patients.patients",),
    annotate=annotate_patient_notes,
    order=80,
    table_key="med_example.exampleboard",
    action="read",
)


def register() -> None:
    register_search_provider(BOARDS)
    register_search_signal(PATIENT_NOTES)
