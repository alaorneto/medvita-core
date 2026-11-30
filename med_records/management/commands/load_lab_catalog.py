"""Load a version of the global reference lab catalog (markers, ranges and panels) from a CSV file (#186).

    python -m django load_lab_catalog med_records/refdata/lab_catalog_v1.csv --version v1            # validates
    python -m django load_lab_catalog med_records/refdata/lab_catalog_v1.csv --version v1 --confirm  # writes

Like ``load_icd10``: the whole file is validated before anything is written, in one transaction,
and an error names the line. Without ``--confirm`` it only validates. A version already loaded
changes nothing (with the same content it says so; with another content it refuses); a new version
creates new rows and never changes the old ones. The format is in ``refdata/README.md``.
"""

from __future__ import annotations

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from skeleton.tenancy.context import command_context


def read_file(path: Path) -> list[str]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise CommandError("Use a UTF-8 file.") from None
    return text.splitlines()


def _stored(version: str) -> tuple[set, set, set]:
    """What a stored version holds, in the shape of the file, to compare a reload."""
    from ...labs import decimal_text
    from ...models import LabMarker, LabPanel, LabReferenceRange

    markers = {
        (row.code, row.name, row.unit, row.decimals, row.category, row.loinc)
        for row in LabMarker.all_objects.filter(catalog_version=version)
    }
    ranges = {
        (
            row.marker.code,
            row.sex,
            row.age_min_months,
            row.age_max_months,
            row.pregnancy,
            decimal_text(row.low),
            decimal_text(row.high),
            row.label,
            row.source,
        )
        for row in LabReferenceRange.all_objects.filter(catalog_version=version).select_related("marker")
    }
    panels = {(row.code, row.name, tuple(row.markers)) for row in LabPanel.all_objects.filter(catalog_version=version)}
    return markers, ranges, panels


def _from_file(catalog) -> tuple[set, set, set]:
    from ...labs import decimal_text

    markers = {(row.code, row.name, row.unit, row.decimals, row.category, row.loinc) for row in catalog.markers}
    ranges = {
        (
            row.marker,
            row.sex,
            row.age_min_months,
            row.age_max_months,
            row.pregnancy,
            decimal_text(row.low),
            decimal_text(row.high),
            row.label,
            row.source,
        )
        for row in catalog.ranges
    }
    panels = {(row.code, row.name, row.markers) for row in catalog.panels}
    return markers, ranges, panels


class Command(BaseCommand):
    help = "Load a version of the global reference lab catalog (markers, ranges, panels) from a CSV file."

    def create_parser(self, prog_name, subcommand, **kwargs):
        # ``--version`` is the catalog version here, in place of Django's "show the version" option.
        kwargs.setdefault("conflict_handler", "resolve")
        return super().create_parser(prog_name, subcommand, **kwargs)

    def add_arguments(self, parser):
        parser.add_argument("path", type=Path)
        parser.add_argument("--version", dest="catalog_version", required=True, help="The catalog version (v1).")
        parser.add_argument("--confirm", action="store_true", help="Write the catalog (without it, only validate).")

    def handle(self, *args, path: Path, catalog_version: str, confirm: bool, **options):
        from ...labs import CatalogError, check_version, read_catalog
        from ...models import LabMarker, LabPanel, LabReferenceRange
        from ...services import fold

        if not path.is_file():
            raise CommandError("File not found.")
        try:
            version = check_version(catalog_version)
            catalog = read_catalog(read_file(path))
        except CatalogError as error:
            raise CommandError(str(error)) from None
        counts = f"{len(catalog.markers)} markers, {len(catalog.ranges)} ranges and {len(catalog.panels)} panels"
        # The core accepts writes to a global app table only in a system context without organization.
        with command_context(reason="med_records:load_lab_catalog"), transaction.atomic():
            if LabMarker.all_objects.filter(catalog_version=version).exists():
                if _stored(version) != _from_file(catalog):
                    raise CommandError(
                        f"Version {version} is already loaded with another content; load it as a new version."
                    )
                self.stdout.write(f"Version {version} is already loaded; nothing changed.")
                return
            if not confirm:
                self.stdout.write(f"{counts} are valid; nothing was written (use --confirm).")
                return
            created = {}
            for row in catalog.markers:
                marker = LabMarker(
                    code=row.code,
                    name=row.name,
                    unit=row.unit,
                    loinc=row.loinc,
                    category=row.category,
                    decimals=row.decimals,
                    catalog_version=version,
                    search_text=fold(f"{row.code.replace('_', ' ')} {row.name} {row.loinc}")[:320],
                )
                marker.save()
                created[row.code] = marker
            for row in catalog.ranges:
                LabReferenceRange(
                    marker=created[row.marker],
                    sex=row.sex,
                    age_min_months=row.age_min_months,
                    age_max_months=row.age_max_months,
                    pregnancy=row.pregnancy,
                    low=row.low,
                    high=row.high,
                    label=row.label,
                    source=row.source,
                    catalog_version=version,
                ).save()
            for row in catalog.panels:
                LabPanel(code=row.code, name=row.name, markers=list(row.markers), catalog_version=version).save()
        self.stdout.write(f"Version {version} loaded: {counts} created.")
