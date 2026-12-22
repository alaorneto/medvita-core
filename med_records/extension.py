"""Registries other apps use to plug into the records app (docs/extension-points.md of the repository).

The functions are re-exported by ``service_api``, the only module other apps may import, and are
called in ``ready()`` of the app that plugs in. Codes are ``<app_label>.<name>`` of the calling app;
a code registered again with something else is refused (``ValueError``); a contribution shows only
while its app is active in the current organization.

- ``register_section_type``: a structured section of an encounter. A new ``version`` of a type lives
  next to the old ones: forms use the latest, stored sections keep the version they were saved with.
- ``register_document_kind``: a kind of clinical document with its default text. The code of the
  kind is the ``kind`` that ``med_records.document_issued`` publishes. A kind with ``editor`` is
  written, issued and replaced only in the page of its app (#477).
- ``register_consumable_provider``: an app that owns a catalog (stock, vaccines) offers the items
  the author of a draft may record as consumed in the encounter.
- ``register_lab_scope``: a rule that limits the markers and panels an actor may order (#187);
  with more than one active rule, the intersection applies.
- ``register_pregnancy_status_provider``: an app that follows pregnancies (nutrition, obstetrics)
  tells the lab results the active trimester of a patient on the collection day (#188).
- ``register_document_note``: an app adds a short line to the text of a clinical document when it
  is issued, before the seal (#445); the Telemedicina says the document was issued at a distance.

The panels of a signed encounter and of an issued document go through the core's slots
(``slots.py``, #176). The DTOs ``EncounterPanel`` and ``DocumentPanel`` stay here for the deprecated
``register_encounter_panel`` and ``register_document_panel`` of ``service_api``, which turn them
into slot contributions (#178).
"""

from __future__ import annotations

import logging
import re
import sys
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

_CODE = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
_ROUTE = re.compile(r"^[a-z][a-z0-9_]*:[a-z][a-z0-9_-]*$")
_PLUMBING = (
    "applications.med_records.extension",
    "applications.med_records.service_api",
    "applications.med_records.sections",
    "applications.med_records.documents",
)
FIELD_KINDS = ("text", "long_text", "integer", "decimal", "boolean", "choice", "date", "icd10_list")


def _caller_label() -> str | None:
    from django.apps import apps

    frame = sys._getframe(2)
    while frame is not None:
        module = frame.f_globals.get("__name__", "")
        if module not in _PLUMBING:
            config = apps.get_containing_app_config(module)
            return config.label if config is not None else None
        frame = frame.f_back
    return None


# Frames of the core between a service method of this app and the code that called it.
_SERVICE_PLUMBING = ("skeleton.service_api", "functools", "contextlib")


def calling_app() -> str | None:
    """The app whose code called a service method of this app (#183), from the call stack.

    Like the registries: the first frame outside this app's plumbing and the core's service API
    decides, so the answer never comes from an argument. A frame of no app (a script, a test at
    the root of the repository) gives ``None``.
    """
    from django.apps import apps

    frame = sys._getframe(1)
    while frame is not None:
        module = frame.f_globals.get("__name__", "")
        if module not in _PLUMBING and not module.startswith(_SERVICE_PLUMBING):
            config = apps.get_containing_app_config(module)
            return config.label if config is not None else None
        frame = frame.f_back
    return None


def _check_code(kind: str, code: object, caller: str | None) -> str:
    if not isinstance(code, str) or not _CODE.fullmatch(code):
        raise ValueError(f"{kind}: code must look like '<app_label>.<name>' (got {code!r}).")
    owner = code.split(".", 1)[0]
    if caller is not None and owner != caller:
        raise ValueError(f"{kind}: {caller} cannot register {code!r}, which belongs to {owner}.")
    return code


@dataclass(frozen=True)
class SectionField:
    """One structured field of a section type. ``choices`` are ``(code, label)`` pairs."""

    name: str
    label: Any
    kind: str
    required: bool = False
    unit: str = ""
    min: float | None = None
    max: float | None = None
    choices: tuple[tuple[str, Any], ...] = ()

    def __post_init__(self) -> None:
        if self.kind not in FIELD_KINDS:
            raise ValueError(f"SectionField {self.name!r}: unknown kind {self.kind!r}.")
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", self.name):
            raise ValueError(f"SectionField name {self.name!r} must be a short snake_case identifier.")
        if self.kind == "choice" and not self.choices:
            raise ValueError(f"SectionField {self.name!r}: a choice field needs choices.")


@dataclass(frozen=True)
class SectionType:
    """A structured section of an encounter: its fields, version and whether it takes free text."""

    code: str
    label: Any
    fields: tuple[SectionField, ...] = ()
    version: int = 1
    has_text: bool = True

    def __post_init__(self) -> None:
        names = [field.name for field in self.fields]
        if len(names) != len(set(names)):
            raise ValueError(f"SectionType {self.code!r}: duplicated field names.")
        if type(self.version) is not int or self.version < 1:
            raise ValueError(f"SectionType {self.code!r}: version is a positive integer.")
        if not self.fields and not self.has_text:
            raise ValueError(f"SectionType {self.code!r}: a section needs fields or free text.")


@dataclass(frozen=True)
class DocumentKind:
    """A kind of clinical document. ``default_body`` may use {{patient_name}}, {{date}}, {{professional_name}}.

    ``editor`` (#477) is the route of the app's own editor, ``<app>:<route>``, with the organization
    and the ``sysid`` of the document. The common pages never write a kind that has one: they lead there.
    """

    code: str
    label: Any
    default_body: Any = ""
    notice: Any = ""
    editor: str = ""

    def __post_init__(self) -> None:
        if not self.editor:
            return
        app = str(self.code).split(".", 1)[0]
        if not isinstance(self.editor, str) or not _ROUTE.fullmatch(self.editor):
            raise ValueError(f"DocumentKind {self.code!r}: editor must be '<app>:<route>'.")
        if self.editor.split(":", 1)[0] != app:
            raise ValueError(f"DocumentKind {self.code!r}: editor must be a route of {app!r}, the app of the kind.")


@dataclass(frozen=True)
class ReportSection:
    """One text section of an exam report template (#358): technique, findings, conclusion and the like."""

    name: str
    label: Any
    default_text: Any = ""
    required: bool = False

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", self.name):
            raise ValueError(f"ReportSection name {self.name!r} must be a short snake_case identifier.")


REPORT_FIELD_KINDS = ("text", "integer", "decimal", "boolean", "choice", "date")
_TUSS = re.compile(r"^[0-9]{8}$")


@dataclass(frozen=True)
class ReportTemplate:
    """An exam report template an app ships (#358), versioned like the section types.

    ``exam_codes`` are the TUSS codes of the exams it reports: an issued lab order with one of them
    waits for a report in the queue (#360); a template without codes reports any exam. ``fields``
    are short structured values (no long text nor diagnoses: the sections carry the text) and
    ``phrases`` the ready sentences the editor offers.
    """

    code: str
    label: Any
    sections: tuple[ReportSection, ...] = ()
    fields: tuple[SectionField, ...] = ()
    exam_codes: tuple[str, ...] = ()
    phrases: tuple[Any, ...] = ()
    version: int = 1

    def __post_init__(self) -> None:
        if not self.sections:
            raise ValueError(f"ReportTemplate {self.code!r}: a report needs at least one section.")
        names = [item.name for item in self.sections] + [item.name for item in self.fields]
        if len(names) != len(set(names)):
            raise ValueError(f"ReportTemplate {self.code!r}: duplicated section or field names.")
        if any(item.kind not in REPORT_FIELD_KINDS for item in self.fields):
            raise ValueError(f"ReportTemplate {self.code!r}: fields are short values, not long text nor diagnoses.")
        if any(not isinstance(code, str) or not _TUSS.fullmatch(code) for code in self.exam_codes):
            raise ValueError(f"ReportTemplate {self.code!r}: exam codes are the 8 digits of the TUSS.")
        if type(self.version) is not int or self.version < 1:
            raise ValueError(f"ReportTemplate {self.code!r}: version is a positive integer.")


@dataclass(frozen=True)
class _Panel:
    code: str
    label: Any  # Lazy gettext text.
    template: str = ""
    url_name: str = ""
    order: int = 100
    visible: Callable[..., bool] | None = None
    context: Callable[..., Mapping[str, Any]] | None = None

    def __post_init__(self) -> None:
        if bool(self.template) == bool(self.url_name):
            raise ValueError(f"{type(self).__name__} {self.code!r}: give a template or a url_name, not both.")
        if type(self.order) is not int:
            raise ValueError(f"{type(self).__name__} {self.code!r}: order is an integer.")
        for name in ("visible", "context"):
            value = getattr(self, name)
            if value is not None and not callable(value):
                raise ValueError(f"{type(self).__name__} {self.code!r}: {name} is a callable.")


@dataclass(frozen=True)
class EncounterPanel(_Panel):
    """A panel on the page of a signed encounter, after the records app's own content.

    Deprecated since 0.4.0 with ``register_encounter_panel`` (#178): contribute to the slot
    ``med_records.encounter_panels`` instead.

    ``template`` is rendered in the page with ``organization_id``, ``encounter_id`` and what
    ``context(actor=..., encounter_id=...)`` returns; ``url_name``, instead, is a link to a page
    of the app that receives ``org`` and ``encounter_id``. ``visible(actor=..., encounter_id=...)``,
    when given, hides the panel; a failure of either hides it too. The panel gets the ``sysid``
    only: no clinical content passes through it.
    """


@dataclass(frozen=True)
class ConsumableItem:
    """One item a provider offers to record as consumed: its opaque ``ref``, what the professional
    reads (``label``) and the unit of the quantity ("un", "ml"). The encounter keeps a photograph."""

    ref: str
    label: Any
    unit: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.ref, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,79}", self.ref):
            raise ValueError(f"ConsumableItem ref {self.ref!r} must be 1 to 80 letters, digits or ._:-.")
        if not str(self.label).strip() or len(str(self.label)) > 200:
            raise ValueError(f"ConsumableItem {self.ref!r}: the label has 1 to 200 characters.")
        if not isinstance(self.unit, str) or len(self.unit) > 20:
            raise ValueError(f"ConsumableItem {self.ref!r}: the unit has up to 20 characters.")


@dataclass(frozen=True)
class _Provider:
    code: str
    provider: Callable[..., Any]


@dataclass(frozen=True)
class DocumentPanel(_Panel):
    """A panel on the page of an issued document, like ``EncounterPanel`` with ``document_id``.

    Deprecated since 0.4.0 with ``register_document_panel`` (#178): contribute to the slot
    ``med_records.document_panels`` instead.
    """


@dataclass(frozen=True)
class LabScope:
    """What one rule lets the actor order (#187): marker and panel codes, ``None`` meaning everything.

    ``markers`` are codes of markers (of the reference catalog or of the archive, ``tsh``,
    ``omega3_index``); ``panels`` are codes of panels. A scope only restricts: an empty set allows
    nothing of that kind.
    """

    markers: frozenset[str] | None = None
    panels: frozenset[str] | None = None

    def __post_init__(self) -> None:
        for name in ("markers", "panels"):
            value = getattr(self, name)
            if value is not None and (
                not isinstance(value, frozenset) or not all(isinstance(item, str) for item in value)
            ):
                raise ValueError(f"LabScope.{name} is None or a frozenset of codes.")

    def allows(self, *, marker_code: str, panel_code: str = "") -> bool:
        """Whether the marker (and the panel that brought it, when any) is inside the scope."""
        if self.markers is not None and marker_code not in self.markers:
            return False
        return not (panel_code and self.panels is not None and panel_code not in self.panels)


NOTHING = LabScope(frozenset(), frozenset())


def intersect_scopes(scopes: Any) -> LabScope:
    """The scope every rule allows: the intersection of each kind (``None`` is everything; no rule, everything)."""
    markers: frozenset[str] | None = None
    panels: frozenset[str] | None = None
    for scope in scopes:
        if scope.markers is not None:
            markers = scope.markers if markers is None else markers & scope.markers
        if scope.panels is not None:
            panels = scope.panels if panels is None else panels & scope.panels
    return LabScope(markers, panels)


class _VersionedRegistry:
    """Section types (or report templates, #358) by code and version."""

    def __init__(self, kind: str = "register_section_type") -> None:
        self.kind = kind
        self._items: dict[str, dict[int, Any]] = {}

    def add(self, item: Any, *, caller: str | None) -> Any:
        code = _check_code(self.kind, item.code, caller)
        versions = self._items.setdefault(code, {})
        existing = versions.get(item.version)
        if existing is not None and existing != item:
            raise ValueError(f"{self.kind}: {code!r} version {item.version} is already registered.")
        versions[item.version] = item
        return item

    def get(self, code: str, version: int | None = None) -> Any:
        versions = self._items.get(code) or {}
        if not versions:
            return None
        return versions.get(max(versions) if version is None else version)

    def latest(self) -> tuple[Any, ...]:
        return tuple(versions[max(versions)] for _code, versions in sorted(self._items.items()) if versions)

    def snapshot(self) -> dict[str, dict[int, Any]]:
        return {code: dict(versions) for code, versions in self._items.items()}

    def restore(self, items: dict[str, dict[int, Any]]) -> None:
        self._items = {code: dict(versions) for code, versions in items.items()}


class _Registry:
    def __init__(self, kind: str) -> None:
        self.kind = kind
        self._items: dict[str, Any] = {}

    def add(self, code: str, value: Any, *, caller: str | None) -> Any:
        _check_code(self.kind, code, caller)
        existing = self._items.get(code)
        if existing is not None and existing != value:
            raise ValueError(f"{self.kind}: {code!r} is already registered.")
        self._items[code] = value
        return value

    def get(self, code: str) -> Any:
        return self._items.get(code)

    def all(self) -> tuple[Any, ...]:
        return tuple(value for _code, value in sorted(self._items.items()))

    def snapshot(self) -> dict[str, Any]:
        return dict(self._items)

    def restore(self, items: dict[str, Any]) -> None:
        self._items = dict(items)


SECTION_TYPES = _VersionedRegistry()
DOCUMENT_KINDS = _Registry("register_document_kind")
CONSUMABLE_PROVIDERS = _Registry("register_consumable_provider")
LAB_SCOPES = _Registry("register_lab_scope")
PREGNANCY_PROVIDERS = _Registry("register_pregnancy_status_provider")
REPORT_TEMPLATES = _VersionedRegistry("register_report_template")
DOCUMENT_NOTES = _Registry("register_document_note")
REGISTRIES = (
    SECTION_TYPES,
    DOCUMENT_KINDS,
    CONSUMABLE_PROVIDERS,
    LAB_SCOPES,
    PREGNANCY_PROVIDERS,
    REPORT_TEMPLATES,
    DOCUMENT_NOTES,
)
# A document note (#445): one line of the app's own text, a few per document.
NOTE_MAX_LENGTH = 300
NOTE_MAX_COUNT = 3
TRIMESTERS = ("t1", "t2", "t3")


def register_section_type(section_type: SectionType) -> SectionType:
    """Declare a section type (or a new version of one); call it in ``ready()``."""
    if not isinstance(section_type, SectionType):
        raise TypeError("register_section_type takes a SectionType.")
    return SECTION_TYPES.add(section_type, caller=_caller_label())


def register_document_kind(kind: DocumentKind) -> DocumentKind:
    """Declare a kind of clinical document; call it in ``ready()``."""
    if not isinstance(kind, DocumentKind):
        raise TypeError("register_document_kind takes a DocumentKind.")
    return DOCUMENT_KINDS.add(kind.code, kind, caller=_caller_label())


def register_report_template(template: ReportTemplate) -> ReportTemplate:
    """Declare an exam report template (or a new version of one, #358); call it in ``ready()``.

    The code is ``<app_label>.<name>`` of the calling app; the same code and version with other
    content raises ``ValueError``. A template shows only where its app is active.
    """
    if not isinstance(template, ReportTemplate):
        raise TypeError("register_report_template takes a ReportTemplate.")
    return REPORT_TEMPLATES.add(template, caller=_caller_label())


def register_consumable_provider(code: str, provider: Callable[..., Any]) -> Callable[..., Any]:
    """Offer items to record as consumed in an encounter; call it in ``ready()``.

    ``provider(*, actor)`` authorizes with its own service and returns the ``ConsumableItem``
    tuple the actor may choose (at most 200; ``()`` when the actor reads nothing).
    """
    if not callable(provider):
        raise TypeError("register_consumable_provider takes a callable.")
    CONSUMABLE_PROVIDERS.add(code, _Provider(code, provider), caller=_caller_label())
    return provider


def register_lab_scope(code: str, scope: Callable[..., LabScope]) -> Callable[..., LabScope]:
    """Limit what an actor may put in a lab order (#187); call it in ``ready()``.

    ``scope(*, actor)`` decides with the app's own service (the actor's council, what the clinic
    allowed) and returns a ``LabScope``. With more than one active rule, the order takes the
    intersection: a rule only restricts. A rule that fails or returns something else allows nothing.
    """
    if not callable(scope):
        raise TypeError("register_lab_scope takes a callable.")
    LAB_SCOPES.add(code, _Provider(code, scope), caller=_caller_label())
    return scope


def active_lab_scope(actor: Any) -> LabScope:
    """The intersection of the lab scopes of the active apps for the actor; everything without a rule.

    A failure counts as "nothing allowed" (fail closed): ordering an exam by mistake is worse than a
    refusal the professional sees and reports. Failures are logged by code and error type only.
    """
    scopes = []
    for entry in _active(actor, LAB_SCOPES.all()):
        ok, value = call_safely(entry.code, entry.provider, actor=actor)
        if not ok or not isinstance(value, LabScope):
            if ok:
                logger.warning("med_records.lab_scope_invalid", extra={"contribution": entry.code})
            return NOTHING
        scopes.append(value)
    return intersect_scopes(scopes)


def register_pregnancy_status_provider(code: str, provider: Callable[..., str | None]) -> Callable[..., str | None]:
    """Tell the lab results the patient's active pregnancy (#188); call it in ``ready()``.

    ``provider(*, actor, patient_id, on)`` authorizes with the app's own service and returns the
    trimester on the date ``on`` (``"t1"``, ``"t2"`` or ``"t3"``) or ``None`` when the app knows no
    active pregnancy (or the actor reads nothing of it). The answer is photographed in the result set
    when it is created; without an active provider, the professional informs the trimester.
    """
    if not callable(provider):
        raise TypeError("register_pregnancy_status_provider takes a callable.")
    PREGNANCY_PROVIDERS.add(code, _Provider(code, provider), caller=_caller_label())
    return provider


def register_document_note(code: str, provider: Callable[..., str | None]) -> Callable[..., str | None]:
    """Add a short line to a clinical document when it is issued, before the seal (#445); call it in ``ready()``.

    ``provider(*, actor, patient_id, kind, encounter_id, issued_at)`` decides with the app's own
    service and returns the line, or ``None``. The line is the app's text, never a patient's data: at
    most 300 characters, without line breaks or control characters (anything else is left out). The
    lines of the active apps go to the end of the text, after a blank line, in the order of their
    codes, at most three and without repeating; a provider that fails is left out and never stops the
    issue. The line is part of the sealed text: it shows in the PDF and on the verification page.
    """
    if not callable(provider):
        raise TypeError("register_document_note takes a callable.")
    DOCUMENT_NOTES.add(code, _Provider(code, provider), caller=_caller_label())
    return provider


def _clean_note(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if not text or len(text) > NOTE_MAX_LENGTH or any(ord(char) < 32 or 127 <= ord(char) < 160 for char in text):
        return ""
    return text


def document_notes(actor: Any, **arguments: Any) -> tuple[str, ...]:
    """The lines the active apps add to a document being issued (#445), cleaned, in code order."""
    found: list[str] = []
    for entry in _active(actor, DOCUMENT_NOTES.all()):
        ok, value = call_safely(entry.code, entry.provider, actor=actor, **arguments)
        note = _clean_note(value) if ok else ""
        if value is not None and ok and not note:
            logger.warning("med_records.document_note_invalid", extra={"contribution": entry.code})
        if note and note not in found:
            found.append(note)
        if len(found) == NOTE_MAX_COUNT:
            break
    return tuple(found)


def has_pregnancy_provider(actor: Any) -> bool:
    """Whether an active app informs the pregnancy (the form of a new result set does not ask it then)."""
    return bool(_active(actor, PREGNANCY_PROVIDERS.all()))


def active_pregnancy_status(actor: Any, *, patient_id: Any, on: Any) -> str | None:
    """The pregnancy the active providers report on ``on``: a trimester, ``"none"``, or ``None`` if none answered.

    Providers are asked in the order of their codes; the first trimester wins. A provider that fails
    or answers something else is left out (logged by code and error type only), so with no valid
    answer the caller falls back to what the professional informed.
    """
    answered = False
    for entry in _active(actor, PREGNANCY_PROVIDERS.all()):
        ok, value = call_safely(entry.code, entry.provider, actor=actor, patient_id=patient_id, on=on)
        if not ok:
            continue
        if value in TRIMESTERS:
            return value
        if value is None:
            answered = True
        else:
            logger.warning("med_records.pregnancy_status_invalid", extra={"contribution": entry.code})
    return "none" if answered else None


def active_consumable_providers(actor: Any) -> tuple[_Provider, ...]:
    """The consumable providers of active apps, by code."""
    return _active(actor, CONSUMABLE_PROVIDERS.all())


def call_safely(code: str, function: Callable[..., Any], **arguments: Any) -> tuple[bool, Any]:
    """Run a contribution; a failure is logged (by code and error type only) and reported as ``(False, None)``."""
    try:
        return True, function(**arguments)
    except Exception as exc:  # noqa: BLE001 - one app's failure never breaks a clinical page
        logger.warning("med_records.contribution_failed", extra={"contribution": code, "error": type(exc).__name__})
        return False, None


def _active(actor: Any, items: tuple[Any, ...]) -> tuple[Any, ...]:
    from skeleton.service_api.applications import ApplicationService

    service = ApplicationService()
    enabled: dict[str, bool] = {}
    result = []
    for item in items:
        app = item.code.split(".", 1)[0]
        if app not in enabled:
            enabled[app] = service.is_enabled(actor=actor, app_id=app)
        if enabled[app]:
            result.append(item)
    return tuple(result)


def active_section_types(actor: Any) -> tuple[SectionType, ...]:
    """The latest version of each section type of an active app."""
    return _active(actor, SECTION_TYPES.latest())


def active_document_kinds(actor: Any) -> tuple[DocumentKind, ...]:
    return _active(actor, DOCUMENT_KINDS.all())


def common_document_kinds(actor: Any) -> tuple[DocumentKind, ...]:
    """The active kinds the text editor of the records writes: the ones without an editor of their own (#477)."""
    return tuple(kind for kind in active_document_kinds(actor) if not kind.editor)


def document_editor(actor: Any, code: str) -> str | None:
    """Who writes a document of this kind (#477): ``None`` for the common editor, else the route of its app.

    ``""`` when nobody does now: the app of the kind is off, or no app registers the kind any more, and
    then nothing tells which rules the text had to follow. The document is only read.
    """
    kind = DOCUMENT_KINDS.get(code)
    if kind is None:
        return ""
    if not kind.editor:
        return None
    from skeleton.service_api import request_memo

    active = request_memo("med_records.document_editor", code, lambda: bool(_active(actor, (kind,))))
    return kind.editor if active else ""


def active_report_templates(actor: Any) -> tuple[ReportTemplate, ...]:
    """The latest version of each report template of an active app (#358)."""
    return _active(actor, REPORT_TEMPLATES.latest())


@contextmanager
def isolated_registries(*, empty: bool = False) -> Iterator[None]:
    """Tests only: changes to the registries inside the block are undone afterwards."""
    saved = [(registry, registry.snapshot()) for registry in REGISTRIES]
    if empty:
        for registry, _items in saved:
            registry.restore({})
    try:
        yield
    finally:
        for registry, items in saved:
            registry.restore(items)
