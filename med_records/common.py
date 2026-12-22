"""Small helpers shared by the modules of the records app (never imported by other apps)."""

from __future__ import annotations

import uuid
from typing import Any
from uuid import UUID

from django.utils.translation import gettext

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound, as_uuid, request_memo
from skeleton.tenancy.context import current_context

APP_LABEL = "med_records"


def key(value: object, field: str = "idempotency_key") -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= 200:
        raise InvalidInput({field: [gettext("Use uma chave de 1 a 200 caracteres.")]})
    return value


def revision(value: object) -> int:
    if type(value) is not int or value < 1:
        raise InvalidInput({"expected_revision": [gettext("Informe a revisão inteira do registro.")]})
    return value


def check_revision(record: Any, expected_revision: object) -> None:
    if record.revision != revision(expected_revision):
        raise Conflict("stale_revision")


def deterministic_id(kind: str, actor: Any, idempotency_key: str) -> UUID:
    organization = current_context().organization_id
    return uuid.uuid5(uuid.NAMESPACE_URL, f"med-records:{kind}:{organization}:{actor.pk}:{idempotency_key}")


def group_ids(value: object, field: str, limit: int = 20) -> tuple[UUID, ...]:
    if not isinstance(value, tuple) or len(value) > limit:
        raise InvalidInput({field: [gettext("Informe até 20 grupos.")]})
    return tuple(dict.fromkeys(as_uuid(item, field=field) for item in value))


def require_access_manager(actor: Any) -> None:
    from skeleton.service_api.access import AccessService

    if "access.manage" not in AccessService().capabilities(actor=actor):
        raise Forbidden()


ARCHIVE_TABLE = "med_records.archive"
# How each table of a patient's chart reaches its archive (#218): the clinical content, read only by
# who reads the archive clinically (``clinical_archive_ids``). The archive's own settings (templates,
# own lab catalog) stay under the container's rule, so whoever manages the clinic configures them.
CLINICAL_PATHS: dict[str, str] = {
    "med_records.patientchart": "archive",
    "med_records.encounter": "chart__archive",
    "med_records.encountersection": "encounter__chart__archive",
    "med_records.encounterconsumption": "encounter__chart__archive",
    "med_records.allergy": "chart__archive",
    "med_records.medication": "chart__archive",
    "med_records.clinicaldocument": "chart__archive",
    "med_records.laborder": "chart__archive",
    "med_records.laborderitem": "order__chart__archive",
    "med_records.labresultset": "chart__archive",
    "med_records.labresult": "result_set__chart__archive",
    "med_records.labresultseen": "result_set__chart__archive",
    "med_records.accesslog": "chart__archive",
}
ARCHIVE_SETTINGS = frozenset(
    {
        "med_records.entrytemplate",
        "med_records.archivelabmarker",
        "med_records.archivelabrange",
        "med_records.archivelabpanel",
    }
)
_GRANT_BATCH = 500


def clinical_archive_ids(actor: Any, action: str = "read") -> list[UUID]:
    """The archives whose clinical content the actor reads (``read``) or writes (any other action) (#218).

    The container's rule, narrowed (a rule beyond the container only restricts): a clinic archive
    opens only by a record grant to the person, one of its groups or one of its roles; a personal
    archive also to its owner, the professional. The organization administrator's role, which the
    core lets read every record, and the ownership of whom set the clinic archive up never open the
    content: the administrator manages who reads, and reads only if granted, like anyone else.
    ``PermissionDenied`` of the core (no table permission) goes up as before.

    Read once per request for each person and action (the core's ``request_memo``, #283): the
    header, the tabs and every panel of a patient page ask it again.
    """
    mapped = "read" if action == "read" else "update"
    key = (getattr(actor, "pk", None), mapped)
    return list(request_memo("med_records.clinical_archive_ids", key, lambda: _clinical_archive_ids(actor, mapped)))


def _clinical_archive_ids(actor: Any, mapped: str) -> tuple[UUID, ...]:
    from skeleton.access.policies import authorized_queryset
    from skeleton.service_api.access import AccessService

    from .models import Archive

    rows = list(authorized_queryset(Archive, user=actor, action=mapped).values_list("pk", "kind", "owner_id"))
    owned = [pk for pk, kind, owner in rows if kind == Archive.Kind.PERSONAL and owner == actor.pk]
    others = tuple(pk for pk, kind, owner in rows if pk not in owned)
    granted: list[UUID] = []
    for start in range(0, len(others), _GRANT_BATCH):
        granted += AccessService().granted_record_ids(
            actor=actor, table_key=ARCHIVE_TABLE, record_ids=others[start : start + _GRANT_BATCH], action=mapped
        )
    return (*owned, *granted)


def authorized(model: type, *, user: Any, action: str = "read", include_deleted: bool = False) -> Any:
    """``authorized_queryset`` of the core, narrowed to the clinical archives for the chart's tables (#218)."""
    from skeleton.access.policies import authorized_queryset

    rows = authorized_queryset(model, user=user, action=action, include_deleted=include_deleted)
    path = CLINICAL_PATHS.get(model._meta.label_lower)
    if path is None:
        return rows
    return rows.filter(**{f"{path}__in": clinical_archive_ids(user, action)})


def require_parent(model: type, parent: Any, *, user: Any, action: str = "create") -> Any:
    """``require_parent_action`` of the core, and, for a table of the chart, writing its archive clinically (#218)."""
    from django.core.exceptions import PermissionDenied

    from skeleton.access.policies import require_parent_action

    require_parent_action(model, parent, user=user, action=action)
    if model._meta.label_lower not in CLINICAL_PATHS:
        return parent
    label = parent._meta.label_lower
    if label == ARCHIVE_TABLE:
        archive_id = parent.pk
    else:
        archive_id = type(parent).objects.filter(pk=parent.pk).values_list(CLINICAL_PATHS[label], flat=True).first()
    if archive_id not in clinical_archive_ids(user, "update"):
        raise PermissionDenied("Record permission required.")
    return parent


def row(actor: Any, model: type, row_id: object, *, field: str, write: bool, lock: bool = False) -> Any:
    """A derived row: ``NotFound`` when unreadable, ``Forbidden`` when the actor only reads it."""
    pk = as_uuid(row_id, field=field)
    if write:
        rows = authorized(model, user=actor, action="update")
        if lock:
            rows = rows.select_for_update()
        found = rows.filter(pk=pk).first()
        if found is not None:
            return found
    found = authorized(model, user=actor, action="read").filter(pk=pk).first()
    if found is None:
        raise NotFound()
    if write:
        raise Forbidden()
    return found


def readable_row(actor: Any, model: type, row_id: object, *, field: str) -> Any:
    """``row`` for reading, read once per request (#364): the same row, built again for each caller.

    A patient page asks for the same chart from the header, each list of the tab and each app that
    records a read: one query each. The values of the authorized row are kept by the core's
    ``request_memo`` (never the model itself) and every call gets its own instance of them, so no
    caller sees another's changes. ``NotFound`` when unreadable is not kept. Only for reading: a
    write reads the row again through ``row(..., write=True)``, and after any record write the
    request reads it again too. Not for a model with a JSON field: the memo refuses lists and mappings.
    """
    pk = as_uuid(row_id, field=field)
    names = tuple(item.attname for item in model._meta.concrete_fields)

    def load() -> tuple[str, tuple[Any, ...]]:
        rows = authorized(model, user=actor, action="read")
        found = rows.filter(pk=pk).values_list(*names).first()
        if found is None:
            raise NotFound()
        return rows.db, tuple(found)

    using, values = request_memo("med_records.readable_row", (model._meta.label_lower, pk), load)
    return model.from_db(using, list(names), list(values))


def keep_readable_rows(model: type, rows: Any) -> None:
    """Keep ``rows``, already read through ``authorized(..., action="read")``, for ``readable_row`` (#364)."""
    names = tuple(item.attname for item in model._meta.concrete_fields)
    for item in rows:
        values = (item._state.db, tuple(getattr(item, name) for name in names))
        request_memo("med_records.readable_row", (model._meta.label_lower, item.pk), lambda values=values: values)


def changes_dict(changes: object) -> dict[str, Any]:
    if not isinstance(changes, tuple) or not all(isinstance(item, tuple) and len(item) == 2 for item in changes):
        raise InvalidInput({"changes": [gettext("Use pares (campo, valor).")]})
    return dict(changes)


def refuse_unknown(values: dict[str, Any], allowed: tuple[str, ...]) -> None:
    unknown = sorted(set(values) - set(allowed))
    if unknown:
        raise InvalidInput({name: [gettext("Campo não pode ser alterado por esta operação.")] for name in unknown})


def apply_changes(record: Any, values: dict[str, Any]) -> set[str]:
    """Set the values that really change and save only them; return the changed names."""
    changed = {name for name, value in values.items() if getattr(record, name) != value}
    for name in changed:
        setattr(record, name, values[name])
    record.save(update_fields=changed)
    return changed
