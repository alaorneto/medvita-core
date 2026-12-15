"""The ICD-10, the exams and the LOINC code searched on the server (#378): the core's live fields, checked by the
records services.

Each field is a live field of the core (``LiveMultipleChoiceField``, or ``LiveChoiceField`` for the LOINC code):
the chosen ones stay inside the field, the term goes by ``POST`` with the CSRF token to a route of this app
(``live_search_response``), never in the URL nor in a log, and ``resolve`` asks the same service for the values sent, so a code or an exam typed by hand outside the list
is refused ("Escolha uma opção da lista.").

- **Diagnoses** (``DiagnosesField``): the value is what the section always stored, a line per diagnosis
  ("J45.0 Asma"), the principal first. The principal is the first chosen, or the one marked in the radios
  ``<name>_primary`` under the field. A diagnosis already saved keeps its line even if the catalog does not
  have its code (typed while it was not loaded): nothing saved is lost. Without the catalog loaded the field
  is the text of the lines, typed (``diagnoses_text_field``).
- **Exams** (``ExamsField``): the references of the order's items, a marker of the archive's catalog
  (``<sysid>`` or ``catalog:<code>``) or a TUSS exam (``t:<code>``), offered only inside the scope of the
  clinic's rules and when not in the order yet.
- **LOINC** (``loinc_field``, #377): the code of an archive's own marker, a term of the loaded table shown with its
  official name, or empty.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from typing import Any

from django import forms
from django.core.exceptions import ValidationError
from django.utils.html import format_html, format_html_join
from django.utils.safestring import SafeString, mark_safe
from django.utils.translation import gettext, gettext_lazy

from skeleton.service_api import Forbidden, InvalidInput, NotFound
from skeleton.web.form_widgets import LiveMultipleChoiceField, LiveSearchMultiple
from skeleton.web.live_search import LiveOption

LIVE_LIMIT = 20
MAX_DIAGNOSES = 20
MAX_EXAMS = 100


def diagnosis_lines(value: Any) -> list[tuple[str, str]]:
    """The ``(code, description)`` of each line of a diagnoses value ("J45.0 Asma"), in order, one per code."""
    rows: list[tuple[str, str]] = []
    seen: set[str] = set()
    for line in str(value or "").splitlines():
        parts = line.strip().split(None, 1)
        if not parts:
            continue
        code = parts[0].upper()
        if code in seen:
            continue
        seen.add(code)
        rows.append((code, parts[1] if len(parts) > 1 else ""))
    return rows


# ---------------------------------------------------------------------------------------------- ICD-10


def icd_option(row: Any) -> LiveOption:
    """An ICD-10 code as an option: the description, with the code as its detail."""
    return LiveOption(row.code, row.description or row.code, row.code)


def search_icd_options(actor: Any, term: str) -> Iterable[LiveOption]:
    from .service_api import RecordsService

    try:
        found = RecordsService().search_icd10(actor=actor, query=term, limit=LIVE_LIMIT + 1)
    except InvalidInput:
        return ()
    return (icd_option(row) for row in found)


class DiagnosesSelect(LiveSearchMultiple):
    """The codes chosen inside the field, and under it the radios of the principal (``<name>_primary``).

    What is sent comes in the order chosen, the principal first. With the script (``med_records.js``) the
    radios of the principal follow the codes as they are chosen; without it, after the page comes back.
    Radios, not a select: the core turns every select into a combobox, built once from its options.
    """

    def value_from_datadict(self, data: Any, files: Any, name: str) -> list[str]:
        values = data.getlist(name) if hasattr(data, "getlist") else list(data.get(name) or ())
        codes = list(dict.fromkeys(str(value).strip().upper() for value in values if str(value).strip()))
        primary = str(data.get(f"{name}_primary") or "").strip().upper()
        if primary in codes:
            codes.sort(key=lambda code: code != primary)  # Stable: the others keep their order.
        return codes

    def value_omitted_from_data(self, data: Any, files: Any, name: str) -> bool:
        return False  # Nothing chosen is an empty list, as a select multiple sends.

    def format_value(self, value: Any) -> list[str]:
        return _codes(value)  # The stored lines ("J45.0 Asma") are chosen by their codes.

    def render(self, name: str, value: Any, attrs: dict[str, Any] | None = None, renderer: Any = None) -> SafeString:
        attrs = {**(attrs or {}), "data-diagnoses": f"{name}_primary"}
        html = super().render(name, value, attrs, renderer)
        labels = dict(self.choices)
        chosen = _codes(value)
        element = f"{attrs.get('id', name)}_primary"
        options = format_html_join(
            "",
            '<div class="form-field-check"><input type="radio" name="{}" value="{}" id="{}_{}"{}>'
            '<label for="{}_{}"><span translate="no">{}</span> {}</label></div>',
            (
                (f"{name}_primary", code, element, index, mark_safe(" checked") if index == 0 else "", element, index)
                + (code, labels.get(code, ""))
                for index, code in enumerate(chosen)
            ),
        )
        primary = format_html(
            '<fieldset class="form-field choice-group diagnoses-primary" id="{id}"{hidden}>'
            '<legend>{label}</legend><div class="choice-list" data-diagnoses-choices>{options}</div>'
            '<p class="helptext">{hint}</p></fieldset>',
            id=element,
            hidden=mark_safe(" hidden") if not chosen else "",
            label=gettext("Diagnóstico principal"),
            options=options,
            hint=gettext("O primeiro escolhido é o principal até você marcar outro aqui."),
        )
        return html + primary  # Both are safe: the core's select and format_html.


def _codes(value: Any) -> list[str]:
    """The codes of a value of the field: the lines stored ("J45.0 Asma") or the list sent."""
    if value in (None, "", [], ()):
        return []
    if isinstance(value, str):
        return [code for code, _description in diagnosis_lines(value)]
    return list(dict.fromkeys(str(item).strip().upper() for item in value if str(item).strip()))


class DiagnosesField(LiveMultipleChoiceField):
    """The diagnoses of a section with the catalog loaded (#378): codes of the ICD-10, the principal first.

    ``saved`` is the value stored (the lines): a code of it stays valid with its description even when the
    catalog does not have it. The cleaned value is the lines, as ``section_data`` takes them.
    """

    widget = DiagnosesSelect

    def __init__(self, *, source: str, actor: Any, saved: Any = "", **kwargs: Any) -> None:
        self.saved = dict(diagnosis_lines(saved))
        self.actor = actor
        kwargs.setdefault("placeholder", gettext_lazy("Código ou palavras, como J45 ou asma"))
        super().__init__(source=source, resolve=self._resolve, max_choices=MAX_DIAGNOSES, **kwargs)

    def _resolve(self, values: Sequence[str]) -> list[LiveOption]:
        from .service_api import RecordsService

        wanted = [str(value).strip().upper() for value in values][:50]
        try:
            found = {row.code: row for row in RecordsService().icd10_codes(actor=self.actor, codes=wanted)}
        except InvalidInput:
            found = {}
        options = []
        for code in wanted:
            if code in found:
                options.append(icd_option(found[code]))
            elif code in self.saved:
                options.append(LiveOption(code, self.saved[code] or code, code))
        return options

    def _values(self, value: Any) -> list[str]:
        return _codes(value)

    def to_python(self, value: Any) -> list[str]:
        if value in self.empty_values:
            return []
        if not isinstance(value, (list, tuple)):
            raise ValidationError(self.error_messages["invalid_list"], code="invalid_list")
        return _codes(value)

    def clean(self, value: Any) -> str:
        codes = super().clean(value)
        options = {option.value: option for option in self.options_for(codes)}
        lines = []
        for code in codes:
            description = options[code].label
            lines.append(f"{code} {'' if description == code else description}".strip())
        return "\n".join(lines)

    def has_changed(self, initial: Any, data: Any) -> bool:
        return not self.disabled and _codes(initial) != _codes(data)  # The order says the principal.


def diagnoses_text_field(**kwargs: Any) -> forms.CharField:
    """The diagnoses without the catalog loaded: a line per diagnosis, code and description, typed."""
    kwargs.setdefault(
        "help_text",
        gettext_lazy(
            "Um diagnóstico por linha, o código e a descrição, como J45.0 Asma. O primeiro é o principal. "
            "Com o catálogo CID-10 carregado, os códigos são buscados e escolhidos na lista."
        ),
    )
    return forms.CharField(widget=forms.Textarea(attrs={"rows": 3, "spellcheck": "false"}), **kwargs)


class IcdChoice:
    """What the editor's forms need of the ICD-10 in one request: the search route, the actor, the catalog."""

    def __init__(self, *, source: str, actor: Any, loaded: bool) -> None:
        self.source, self.actor, self.loaded = source, actor, loaded

    def field(self, *, saved: Any = "", **kwargs: Any) -> forms.Field:
        if not self.loaded:
            return diagnoses_text_field(**kwargs)
        return DiagnosesField(source=self.source, actor=self.actor, saved=saved, **kwargs)


# ----------------------------------------------------------------------------------------------- exams


def exam_option(item: Any) -> LiveOption:
    """An exam (a marker of the catalog or a TUSS exam): the name, with the unit or the TUSS code as its detail."""
    ref, name, unit, code = (_part(item, key) for key in ("ref", "name", "unit", "code"))
    detail = unit or (gettext("TUSS %(code)s") % {"code": code} if ref.startswith("t:") else code)
    return LiveOption(ref, name, detail)


def _part(item: Any, key: str) -> str:
    return str((item.get(key) if isinstance(item, dict) else getattr(item, key, "")) or "")


class ExamsField(LiveMultipleChoiceField):
    """The exams to add to a lab order (#378): references ``g:``/``a:`` of markers and ``t:`` of TUSS exams.

    ``resolve_items(refs)`` gives the exams of ``refs`` the actor may still add to the order (inside the
    scope of the clinic's rules, not in the order yet): any other reference sent is refused.
    """

    def __init__(self, *, source: str, resolve_items: Callable[[Sequence[str]], Iterable[Any]], **kwargs: Any) -> None:
        self.resolve_items = resolve_items
        kwargs.setdefault("required", False)
        kwargs.setdefault("placeholder", gettext_lazy("Hemograma, TSH, 58410-2"))
        super().__init__(
            source=source,
            resolve=lambda values: [exam_option(item) for item in resolve_items(list(values)[:MAX_EXAMS])],
            max_choices=MAX_EXAMS,
            **kwargs,
        )


def live_exams(find: Callable[[str], Iterable[Any]]) -> Callable[[str], Iterable[LiveOption]]:
    """The search of the exams route: the exams ``find(term)`` offers, as options."""

    def search(term: str) -> Iterable[LiveOption]:
        try:
            return [exam_option(item) for item in find(term)]
        except (NotFound, Forbidden, InvalidInput):
            return []

    return search


# ---------------------------------------------------------------------------------------------- LOINC


def loinc_option(term: Any) -> LiveOption:
    """A LOINC term as an option: the official name (#377), with the code as its detail."""
    return LiveOption(term.code, term.name, term.code)


def search_loinc_options(actor: Any, term: str) -> Iterable[LiveOption]:
    from .service_api import RecordsService

    try:
        found = RecordsService().search_loinc(actor=actor, query=term, limit=LIVE_LIMIT + 1)
    except InvalidInput:
        return ()
    return (loinc_option(row) for row in found)


def loinc_field(*, source: str, actor: Any) -> forms.Field:
    """The LOINC code of an archive's own marker (#377, #378): one term of the loaded table, or empty.

    The code is never shown without the official name of its term, so the field offers only terms of the
    table, found on the server, and ``resolve`` reads the code sent back through ``loinc_terms``: a code
    typed by hand outside the table is refused before the service refuses it again.
    """
    from skeleton.web.form_widgets import LiveChoiceField

    from .service_api import RecordsService

    def resolve(values: Sequence[str]) -> list[LiveOption]:
        try:
            return [loinc_option(row) for row in RecordsService().loinc_terms(actor=actor, codes=list(values))]
        except InvalidInput:
            return []

    return LiveChoiceField(
        source=source,
        resolve=resolve,
        required=False,
        label=gettext_lazy("Código LOINC"),
        placeholder=gettext("Nenhum"),
        help_text=gettext_lazy(
            "Busque pelo código ou pelo nome do termo na tabela LOINC carregada (Bases de referência). "
            "Deixe vazio se não tiver certeza."
        ),
    )
