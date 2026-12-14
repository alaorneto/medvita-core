"""Load (or refresh) the global ICD-10 table from a ``code;description`` CSV file.

The installation loads ``refdata/cid10_datasus.csv`` by itself after ``migrate`` (#353); this command is for
another file (``tools/refdata_icd10.py`` builds it from the DATASUS package). The whole file is validated
before anything is written, in one transaction; running it again only updates descriptions.
"""

from __future__ import annotations

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from skeleton.tenancy.context import command_context


def read_rows(path: Path) -> list[tuple[str, str]]:
    """The (code, description) rows of the file, or ``CommandError`` naming the first bad line."""
    from ...reference_data import ReferenceDataError, read_icd10

    try:
        return read_icd10(path)
    except ReferenceDataError as error:
        raise CommandError(str(error)) from None


class Command(BaseCommand):
    help = "Load or refresh the global ICD-10 table of the records app from a code;description CSV."

    def add_arguments(self, parser):
        parser.add_argument("path", type=Path)
        parser.add_argument("--confirm", action="store_true", help="Write the table (without it, only validate).")

    def handle(self, *args, path: Path, confirm: bool, **options):
        if not path.is_file():
            raise CommandError("File not found.")
        rows = read_rows(path)
        if not confirm:
            self.stdout.write(f"{len(rows)} codes are valid; nothing was written (use --confirm).")
            return
        from ...models import Icd10Code
        from ...services import fold

        created = updated = 0
        # The core accepts writes to a global app table only in a system context without organization.
        with command_context(reason="med_records:load_icd10"), transaction.atomic():
            existing = {row.code: row for row in Icd10Code.objects.filter(code__in=[code for code, _ in rows])}
            new = []
            for code, description in rows:
                search = fold(f"{code} {description}")[:320]
                row = existing.get(code)
                if row is None:
                    new.append(
                        Icd10Code(code=code, description=description, is_category="." not in code, search_text=search)
                    )
                elif row.description != description:
                    row.description = description
                    row.search_text = search
                    row.save(update_fields={"description", "search_text"})
                    updated += 1
            # The whole DATASUS table is some 14 thousand codes: new ones go in batches, through the core's
            # bulk_create, which prepares and validates each record as save() does.
            created = len(Icd10Code.objects.bulk_create(new, batch_size=1000))
        self.stdout.write(f"{created} created, {updated} updated, {len(rows) - created - updated} unchanged.")
