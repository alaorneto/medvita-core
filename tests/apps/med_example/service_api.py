"""Service API of the reference app (tests only): it uses the four apps only through their service APIs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.utils.translation import gettext

from skeleton.service_api import Forbidden, InvalidInput, NotFound, ServiceAPI, as_uuid, service_method

from .models import ExampleBoard, ExampleNote

APP_LABEL = "med_example"
BOARD_TABLE = "med_example.exampleboard"
NOTE_TABLE = "med_example.examplenote"

__all__ = ["BoardInfo", "ExampleService", "NoteInfo"]


@dataclass(frozen=True, slots=True)
class BoardInfo:
    sysid: UUID
    name: str


@dataclass(frozen=True, slots=True)
class NoteInfo:
    sysid: UUID
    patient_id: UUID
    source: str
    text: str
    keep: bool


def note_info(row: ExampleNote) -> NoteInfo:
    return NoteInfo(row.pk, row.patient_id, row.source, row.text, row.keep)


def _board(actor: Any, *, write: bool = False) -> ExampleBoard:
    from skeleton.access.policies import authorized_queryset

    rows = authorized_queryset(ExampleBoard, user=actor, action="update" if write else "read")
    board = rows.first()
    if board is None:
        if write and authorized_queryset(ExampleBoard, user=actor, action="read").exists():
            raise Forbidden()
        raise NotFound()
    return board


class ExampleService(ServiceAPI):
    """Notes about patients, written by people and by consumers of the other apps' events."""

    app_label = APP_LABEL

    @service_method(read_only=False, since="0.1.0")
    def setup(self, *, actor: Any, writer_group_ids: tuple[UUID, ...] = (), idempotency_key: str) -> UUID:
        """Create the board and share it with groups.

        Autorização: a capacidade ``access.manage`` e ``create`` na tabela do quadro.
        Erros: Forbidden; InvalidInput para chave ou grupos inválidos.
        Efeitos: cria o quadro, dá ao papel ``member`` leitura e alteração da tabela e concede
        leitura e alteração aos grupos. A mesma chave devolve o já criado.
        """
        import uuid

        from skeleton.access.policies import has_table_permission
        from skeleton.service_api.access import AccessService
        from skeleton.tenancy.context import current_context

        if not isinstance(idempotency_key, str) or not idempotency_key:
            raise InvalidInput({"idempotency_key": [gettext("Informe a chave.")]})
        access = AccessService()
        if "access.manage" not in access.capabilities(actor=actor):
            raise Forbidden()
        if not has_table_permission(ExampleBoard, user=actor, action="create"):
            raise Forbidden()
        organization = current_context().organization_id
        sysid = uuid.uuid5(uuid.NAMESPACE_URL, f"med-example:board:{organization}:{idempotency_key}")
        if ExampleBoard.objects.filter(pk=sysid).exists():
            return sysid
        board = ExampleBoard(
            sysid=sysid, organization_id=organization, owner_id=actor.pk, visibility="private", name="Quadro"
        )
        board.save()
        access.grant_member_table_access(actor=actor, table_key=BOARD_TABLE, actions=("read", "update"))
        for group in writer_group_ids:
            for action in ("read", "update"):
                access.grant_record_access(
                    actor=actor, table_key=BOARD_TABLE, record_id=board.pk, action=action, group_id=group
                )
        return board.pk

    @service_method(read_only=True, since="0.1.0")
    def notes(self, *, actor: Any, patient_id: UUID) -> tuple[NoteInfo, ...]:
        """The notes about a patient the actor reads.

        Autorização: leitura do quadro e do paciente (``PatientService.summary``), na organização do contexto.
        Erros: NotFound sem quadro legível, para paciente inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        from applications.med_patients.service_api import PatientService

        board = _board(actor)
        patient = PatientService().summary(actor=actor, patient_id=as_uuid(patient_id, field="patient_id"))
        rows = ExampleNote.objects.filter(board=board, patient_id=patient.sysid)
        return tuple(note_info(row) for row in rows.order_by("created_at", "sysid"))

    @service_method(read_only=True, since="0.1.0")
    def read_note(self, *, actor: Any, note_id: UUID, chart_id: UUID, via: str = "") -> NoteInfo:
        """One note, read as clinical content: the read goes to the trail of the patient's chart (#183).

        Autorização: leitura do quadro; a de ``RecordsService.record_read`` (leitura do prontuário).
        Erros: NotFound para nota ilegível ou prontuário ilegível; os de ``record_read``.
        Efeitos: grava a leitura na trilha do prontuário, depois de autorizar a da nota.
        """
        from applications.med_records.service_api import RecordsService

        board = _board(actor)
        row = ExampleNote.objects.filter(board=board, pk=as_uuid(note_id, field="note_id")).first()
        if row is None:
            raise NotFound()
        RecordsService().record_read(
            actor=actor,
            chart_id=chart_id,
            target_app=APP_LABEL,
            target_table=NOTE_TABLE,
            target_id=row.pk,
            via=via,
        )
        return note_info(row)

    @service_method(read_only=False, since="0.1.0")
    def add_note(self, *, actor: Any, patient_id: UUID, text: str, keep: bool = False) -> NoteInfo:
        """Write a note about a patient the actor reads.

        Autorização: alteração no quadro e leitura do paciente.
        Erros: NotFound; Forbidden; InvalidInput para texto vazio ou longo.
        Efeitos: grava a nota.
        """
        from applications.med_patients.service_api import PatientService
        from skeleton.access.policies import require_parent_action

        if not isinstance(text, str) or not text.strip() or len(text) > 300:
            raise InvalidInput({"text": [gettext("Escreva até 300 caracteres.")]})
        board = _board(actor, write=True)
        patient = PatientService().summary(actor=actor, patient_id=as_uuid(patient_id, field="patient_id"))
        require_parent_action(ExampleNote, board, user=actor, action="create")
        row = ExampleNote(
            organization_id=board.organization_id, board=board, patient_id=patient.sysid, text=text.strip(), keep=keep
        )
        row.save()
        return note_info(row)

    @service_method(read_only=False, since="0.1.0")
    def bill(self, *, actor: Any, patient_id: UUID, amount: int, key: str, idempotency_key: str) -> UUID:
        """Bill a patient through the finance app, as a registered charge origin.

        Autorização: a de ``FinanceService.create_charge`` (alteração no caixa).
        Erros: os de ``FinanceService.create_charge``.
        Efeitos: cria (ou devolve, pela origem) a conta.
        """
        from applications.med_finance.service_api import ChargeItemInput, FinanceService

        detail = FinanceService().create_charge(
            actor=actor,
            patient_id=as_uuid(patient_id, field="patient_id"),
            items=(ChargeItemInput(description="Laudo", unit_amount=amount),),
            origin_app=APP_LABEL,
            origin_key=key,
            idempotency_key=idempotency_key,
        )
        return detail.charge.sysid

    @service_method(read_only=True, since="0.1.0")
    def board(self, *, actor: Any, board_id: UUID) -> BoardInfo:
        """One readable board of the example app.

        Autorização: leitura do quadro.
        Erros: NotFound para quadro inexistente, de outra organização ou ilegível.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        row = (
            authorized_queryset(ExampleBoard, user=actor, action="read")
            .filter(pk=as_uuid(board_id, field="board_id"))
            .first()
        )
        if row is None:
            raise NotFound()
        return BoardInfo(row.pk, row.name)

    @service_method(read_only=True, since="0.1.0")
    def boards(
        self, *, actor: Any, query: str = "", board_ids: tuple[UUID, ...] | None = None
    ) -> tuple[BoardInfo, ...]:
        """Readable boards filtered by name or by ids (up to 50).

        Autorização: leitura de cada quadro.
        Erros: InvalidInput para mais de 50 identificadores ou identificador inválido.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        rows = authorized_queryset(ExampleBoard, user=actor, action="read")
        if board_ids is not None:
            if not isinstance(board_ids, tuple) or len(board_ids) > 50:
                raise InvalidInput({"board_ids": [gettext("Informe até 50 quadros.")]})
            wanted = tuple(dict.fromkeys(as_uuid(item, field="board_ids") for item in board_ids))
            if not wanted:
                return ()
            by_id = {row.pk: row for row in rows.filter(pk__in=wanted)}
            return tuple(BoardInfo(by_id[pk].pk, by_id[pk].name) for pk in wanted if pk in by_id)
        if query:
            rows = rows.filter(name__icontains=query.strip()[:100])
        return tuple(BoardInfo(row.pk, row.name) for row in rows.order_by("name", "sysid")[:50])

    @service_method(read_only=True, since="0.1.0")
    def patients_with_kept_notes(self, *, actor: Any, patient_ids: tuple[UUID, ...]) -> tuple[UUID, ...]:
        """Which of up to 20 patients have a note marked ``keep=True`` on a board the actor reads (#393).

        Never returns note text (``sensitive_fields``).
        Autorização: leitura de cada quadro.
        Erros: InvalidInput para mais de 20 identificadores ou identificador inválido.
        Efeitos: nenhum.
        """
        from skeleton.access.policies import authorized_queryset

        if not isinstance(patient_ids, tuple) or len(patient_ids) > 20:
            raise InvalidInput({"patient_ids": [gettext("Informe até 20 pacientes.")]})
        wanted = tuple(dict.fromkeys(as_uuid(item, field="patient_ids") for item in patient_ids))
        if not wanted:
            return ()
        found = set(
            authorized_queryset(ExampleNote, user=actor, action="read")
            .filter(patient_id__in=wanted, keep=True)
            .values_list("patient_id", flat=True)
        )
        return tuple(pk for pk in wanted if pk in found)
