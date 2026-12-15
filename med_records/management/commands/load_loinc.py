"""Load (or refresh) the LOINC laboratory terms from ``loinc_laboratorio.csv`` (#377).

The installation loads ``refdata/loinc_laboratorio.csv`` by itself after ``migrate``; this command is for a newer
LOINC release (``tools/refdata_loinc.py`` builds the file from the official package). The whole file is validated
before anything is written, in one transaction; running it again only updates the terms that changed. A term is
never removed: a marker keeps the code it was written with.
"""

from __future__ import annotations

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from skeleton.tenancy.context import command_context


class Command(BaseCommand):
    help = "Load or refresh the LOINC laboratory terms of the records app from loinc_laboratorio.csv."

    def create_parser(self, prog_name, subcommand, **kwargs):
        # ``--version`` is the LOINC release here, in place of Django's "show the version" option.
        kwargs.setdefault("conflict_handler", "resolve")
        return super().create_parser(prog_name, subcommand, **kwargs)

    def add_arguments(self, parser):
        parser.add_argument("path", type=Path)
        parser.add_argument("--version", dest="release", required=True, help="The LOINC release, as 2.83.")
        parser.add_argument("--confirm", action="store_true", help="Write the table (without it, only validate).")

    def handle(self, *args, path: Path, release: str, confirm: bool, **options):
        from ...models import LoincTerm
        from ...reference_data import LOINC_COLUMNS, LOINC_RELEASE, ReferenceDataError, read_loinc
        from ...services import fold

        if not path.is_file():
            raise CommandError("File not found.")
        if not LOINC_RELEASE.fullmatch(release or ""):
            raise CommandError("The LOINC version is the release number, as 2.83.")
        try:
            rows = read_loinc(path)
        except ReferenceDataError as error:
            raise CommandError(str(error)) from None
        if not confirm:
            self.stdout.write(f"{len(rows)} terms are valid; nothing was written (use --confirm).")
            return
        fields = [field for _, field, _ in LOINC_COLUMNS if field != "code"]
        created = updated = 0
        # The core accepts writes to a global app table only in a system context without organization.
        with command_context(reason="med_records:load_loinc"), transaction.atomic():
            existing = {row.code: row for row in LoincTerm.objects.all()}
            new = []
            for values in rows:
                row = existing.get(values["code"])
                candidate = LoincTerm(**values, version=release)
                search = fold(f"{values['code']} {candidate.display_name} {values['long_common_name']}")[:320]
                if row is None:
                    candidate.search_text = search
                    new.append(candidate)
                elif any(getattr(row, field) != values[field] for field in fields):
                    for field in fields:
                        setattr(row, field, values[field])
                    row.version, row.search_text = release, search
                    row.save(update_fields={*fields, "version", "search_text"})
                    updated += 1
            # New terms go in batches, through the core's bulk_create, which validates each record as save() does.
            created = len(LoincTerm.objects.bulk_create(new, batch_size=1000))
        self.stdout.write(f"{created} created, {updated} updated, {len(rows) - created - updated} unchanged.")
