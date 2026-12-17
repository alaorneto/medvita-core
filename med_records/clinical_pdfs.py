"""The PDFs of the signed encounter and of the issued document (#402), built from the sealed text.

Like the report's (#362), the body is Markdown handed to the core's documents: the values are escaped
as literal text and the clinical text keeps its Markdown, with the braces doubled (they are no
placeholder). Only ``{titulo}`` opens the body, filled by the core with the document's title.
"""

from __future__ import annotations

from typing import Any

from django.utils import formats
from django.utils.translation import gettext

from .reports import _literal, _plain

ENCOUNTER_TEMPLATE = "io.medvita.records.atendimento"
DOCUMENT_TEMPLATE = "io.medvita.records.documento"


def _when(value: Any, fmt: str = "SHORT_DATETIME_FORMAT") -> str:
    return formats.date_format(value, fmt) if value else ""


def _seal(author_name: str, author_council: str, sealed_at: Any, digest: str, sentence: str) -> list[str]:
    """The closing of the PDF: who signed and the verification code of the seal."""
    signer = f"{author_name} · {author_council}" if author_council else author_name
    # No thematic break: the core's Markdown has a closed list of features, and "---" would print as text.
    return [
        _plain(signer),
        "",
        _plain(sentence % {"date": _when(sealed_at), "digest": digest[:16]}),
    ]


def _row(row: dict[str, Any]) -> list[str]:
    """A field of a section: ``**label:** value``; a long text goes under its label, as Markdown."""
    label = f"**{_plain(row['label'])}:**"
    value = row["value"]
    if row.get("kind") == "long_text":
        return [label, "", _literal(str(value).strip()), ""]
    if row.get("kind") == "date":
        from datetime import date

        value = _when(date.fromisoformat(str(value)), "SHORT_DATE_FORMAT")
    note = f" ({_plain(row['note'])})" if row.get("note") else ""
    return [f"{label} {_plain(value)}{note}", ""]


def encounter_markdown(info: Any, patient_name: str, kind_label: str) -> str:
    """The body of the PDF of a signed encounter: patient, kind and moment, the filled sections and the seal."""
    from .reading import sections

    header = info.header
    lines = [
        "# {titulo}",
        "",
        f"**{_plain(gettext('Paciente'))}:** {_plain(patient_name)}",
        "",
        f"**{_plain(gettext('Atendimento'))}:** {_plain(kind_label)} · {_plain(_when(header.occurred_at))}",
        "",
    ]
    for item in sections(info):
        if item["empty"]:
            continue
        lines += [f"## {_plain(item['label'])}", ""]
        for row in item["rows"]:
            lines += _row(row)
        text = (item["section"].text or "").strip()
        if text:
            lines += [f"**{_plain(gettext('Observações'))}:**", "", _literal(text), ""]
    lines += _seal(
        header.author_name,
        header.author_council,
        header.signed_at,
        header.seal_digest,
        gettext("Assinado no prontuário em %(date)s. Código de verificação %(digest)s."),
    )
    return "\n".join(lines)


def document_markdown(info: Any, patient_name: str, city: str = "") -> str:
    """The body of the PDF of an issued document: patient, the sealed text, place and date, and the seal."""
    header = info.header
    place = f"{city}, " if city else ""
    lines = [
        "# {titulo}",
        "",
        f"**{_plain(gettext('Paciente'))}:** {_plain(patient_name)}",
        "",
        _literal(info.body.strip()),
        "",
        _plain(place + _when(header.issued_at, "SHORT_DATE_FORMAT")),
        "",
    ]
    lines += _seal(
        header.author_name,
        header.author_council,
        header.issued_at,
        header.seal_digest,
        gettext("Emitido em %(date)s. Código de verificação %(digest)s."),
    )
    if info.notice:
        lines += ["", _plain(info.notice)]
    return "\n".join(lines)
