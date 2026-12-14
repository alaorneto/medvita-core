"""Exam reports (#357–#362, ADR-009): the templates, the text of the PDF and the dashboard card.

A report is drafted from a template: one of the clinic (``ArchiveReportTemplate``, a version of a
family, referenced as ``a:<sysid>``) or one an app ships (``register_report_template``, referenced
by its code). The draft photographs the template's sections, labels and version, so a new version
of the template never changes a report. The service (``RecordsService``) is the only writer; this
module only describes and formats.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.utils.translation import gettext, gettext_lazy

from .extension import ReportSection, ReportTemplate

ARCHIVE_PREFIX = "a:"
# The three sections of a clinic's template and of the basic template: technique, findings and conclusion.
BASIC_SECTIONS = (
    ReportSection("technique", gettext_lazy("Técnica")),
    ReportSection("findings", gettext_lazy("Achados")),
    ReportSection("conclusion", gettext_lazy("Conclusão"), required=True),
)
BASIC_TEMPLATE = ReportTemplate(
    code="med_records.exam_report", label=gettext_lazy("Laudo de exame"), sections=BASIC_SECTIONS
)
TEXT_LIMIT = 20_000
PHRASES_LIMIT = 40
EXAM_CODES_LIMIT = 20
PDF_TEMPLATE = "io.medvita.records.laudo"
PENDING_WIDGET = "med_records.pending_reports"


@dataclass(frozen=True)
class Source:
    """What a draft takes from its template: the reference, the version, the name and the parts."""

    ref: str
    version: int
    name: str
    sections: tuple[tuple[str, str, str, bool], ...]  # (name, label, default text, required)
    fields: tuple[Any, ...]
    exam_codes: tuple[str, ...]
    phrases: tuple[str, ...]


def archive_ref(sysid: UUID) -> str:
    return f"{ARCHIVE_PREFIX}{sysid}"


def app_source(template: ReportTemplate) -> Source:
    return Source(
        ref=template.code,
        version=template.version,
        name=str(template.label),
        sections=tuple(
            (item.name, str(item.label), str(item.default_text), item.required) for item in template.sections
        ),
        fields=template.fields,
        exam_codes=template.exam_codes,
        phrases=tuple(str(item) for item in template.phrases),
    )


def archive_source(row: Any) -> Source:
    """A version of a clinic's template; the conclusion is the one section a report must fill."""
    return Source(
        ref=archive_ref(row.pk),
        version=row.version,
        name=row.name,
        sections=tuple(
            (item["name"], item["label"], item.get("text", ""), item["name"] == "conclusion") for item in row.sections
        ),
        fields=(),
        exam_codes=tuple(row.exam_codes),
        phrases=tuple(row.phrases),
    )


def basic_sections(texts: dict[str, str]) -> list[dict[str, str]]:
    """The stored sections of a clinic's template: the three basic ones with their default text."""
    return [{"name": item.name, "label": str(item.label), "text": texts.get(item.name, "")} for item in BASIC_SECTIONS]


def field_value(field: Any, value: Any) -> str:
    """A structured value as the reading shows it (and the seal keeps): a choice by its label, yes or no."""
    from django.utils import formats

    if value in (None, ""):
        return ""
    if field.kind == "boolean":
        return gettext("Sim") if value else gettext("Não")
    if field.kind == "choice":
        return str(dict(field.choices).get(value, value))
    if field.kind == "date":
        return formats.date_format(value, "SHORT_DATE_FORMAT")
    if field.kind == "decimal":
        text = formats.number_format(value, use_l10n=True)
        return f"{text} {field.unit}" if field.unit else text
    text = str(value)
    return f"{text} {field.unit}" if field.unit and field.kind == "integer" else text


# ASCII punctuation but the braces, which the body of a core document doubles instead (they open placeholders).
_PUNCTUATION = re.compile(r"([!-/:-@\[-`|~])")


def _plain(value: Any) -> str:
    """A value as literal Markdown text of one line: punctuation escaped, braces doubled."""
    text = " ".join(str(value or "").split())
    return _PUNCTUATION.sub(r"\\\1", text).replace("{", "{{").replace("}", "}}")


def _literal(text: str) -> str:
    """Report text as the body of a core document: Markdown kept, braces literal (they are no placeholder)."""
    return text.replace("{", "{{").replace("}", "}}")


def pdf_markdown(info: Any, patient_name: str) -> str:
    """The body of the PDF of an issued report (#362): patient, exam, values, sections and the seal."""
    from django.utils import formats

    escape_markdown = _plain
    header = info.header
    lines = [
        f"**{escape_markdown(gettext('Paciente'))}:** {escape_markdown(patient_name)}",
        "",
        f"**{escape_markdown(gettext('Exame'))}:** {escape_markdown(header.exam_name or header.template_name)}",
        "",
    ]
    for _name, label, value in info.data:
        if value:
            lines += [f"**{escape_markdown(label)}:** {escape_markdown(value)}", ""]
    for _name, label, text in info.sections:
        if text.strip():
            lines += [f"## {escape_markdown(label)}", "", _literal(text.strip()), ""]
    issued = formats.date_format(header.issued_at, "SHORT_DATETIME_FORMAT") if header.issued_at else ""
    signer = f"{header.author_name} · {info.author_council}" if info.author_council else header.author_name
    lines += [
        "---",
        "",
        escape_markdown(signer),
        "",
        escape_markdown(
            gettext("Emitido em %(date)s. Código de verificação %(digest)s.")
            % {
                "date": issued,
                "digest": header.seal_digest[:16],
            }
        ),
        "",
        escape_markdown(gettext("Documento selado no Medvita, sem assinatura digital ICP-Brasil.")),
    ]
    return "\n".join(lines)


def pending_context(*, request: Any, actor: Any) -> dict[str, Any]:
    """The dashboard card (#360): how many reports wait for the actor, never a patient nor an exam."""
    from django.urls import reverse

    from skeleton.tenancy.context import current_context

    from .service_api import RecordsService

    count = RecordsService().pending_report_count(actor=actor)
    return {
        "count": count,
        "pending_url": reverse("med_records:reports_pending", args=(current_context().organization_id,)),
    }


def register_widget() -> None:
    from skeleton.system.dashboard_widgets import DashboardWidget, register_dashboard_widget

    register_dashboard_widget(
        DashboardWidget(
            name=PENDING_WIDGET,
            owner_app="med_records",
            label=gettext_lazy("Laudos pendentes"),
            template="med_records/widgets/pending_reports.html",
            context=pending_context,
            # Who writes a clinical archive; the count still comes only from the archives the actor writes.
            table_key="med_records.archive",
            action="update",
        )
    )
