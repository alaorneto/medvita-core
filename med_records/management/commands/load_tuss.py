"""Load (or refresh) the TUSS laboratory exams from a ``code;term`` CSV file (#353).

The installation loads ``refdata/tuss_22_laboratorio.csv`` by itself after ``migrate``; this command is for a
newer TUSS release (``tools/refdata_tuss.py`` builds the file from the ANS package). The whole file is validated
before anything is written, in one transaction; running it again only updates the terms that changed.
"""

from __future__ import annotations

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from skeleton.tenancy.context import command_context


class Command(BaseCommand):
    help = "Load or refresh the TUSS laboratory exams of the records app from a code;term CSV."

    def create_parser(self, prog_name, subcommand, **kwargs):
        # ``--version`` is the TUSS release here, in place of Django's "show the version" option.
        kwargs.setdefault("conflict_handler", "resolve")
        return super().create_parser(prog_name, subcommand, **kwargs)

    def add_arguments(self, parser):
        parser.add_argument("path", type=Path)
        parser.add_argument("--version", dest="release", required=True, help="The TUSS release, AAAAMM.")
        parser.add_argument("--confirm", action="store_true", help="Write the table (without it, only validate).")

    def handle(self, *args, path: Path, release: str, confirm: bool, **options):
        from ...models import LabExam
        from ...reference_data import TUSS_RELEASE, ReferenceDataError, read_tuss
        from ...services import fold

        if not path.is_file():
            raise CommandError("File not found.")
        if not TUSS_RELEASE.fullmatch(release or ""):
            raise CommandError("The TUSS version is the release month, AAAAMM.")
        try:
            rows = read_tuss(path)
        except ReferenceDataError as error:
            raise CommandError(str(error)) from None
        if not confirm:
            self.stdout.write(f"{len(rows)} exams are valid; nothing was written (use --confirm).")
            return
        created = updated = 0
        # The core accepts writes to a global app table only in a system context without organization.
        # Nothing is ever removed: a lab order keeps the code and the term it was written with.
        with command_context(reason="med_records:load_tuss"), transaction.atomic():
            existing = {row.code: row for row in LabExam.objects.filter(code__in=[code for code, _ in rows])}
            new = []
            for code, term in rows:
                search = fold(f"{code} {term}")[:320]
                row = existing.get(code)
                if row is None:
                    new.append(LabExam(code=code, term=term, group=code[:5], version=release, search_text=search))
                elif row.term != term:
                    row.term, row.version, row.search_text = term, release, search
                    row.save(update_fields={"term", "version", "search_text"})
                    updated += 1
            # New exams go in batches, through the core's bulk_create, which validates each record as save() does.
            created = len(LabExam.objects.bulk_create(new, batch_size=1000))
        self.stdout.write(f"{created} created, {updated} updated, {len(rows) - created - updated} unchanged.")
