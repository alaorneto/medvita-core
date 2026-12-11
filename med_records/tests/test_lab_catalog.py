"""The lab catalog (#186): the global reference catalog loaded by command and the archive's own catalog."""

from itertools import count
from pathlib import Path
from uuid import uuid4

import pytest
from django.core.management import CommandError, call_command
from django.db import DatabaseError, connection, transaction

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.testing.applications import open_app
from skeleton.testing.derived import assert_derived_access_contract
from skeleton.testing.service_api import (
    assert_cas_conflict,
    assert_denied_as_not_found,
    assert_rejects_other_actor,
    assert_tenant_isolated,
    assert_unavailable_when_disabled,
    build_service_scenario,
)

from ..models import Archive, ArchiveLabMarker, ArchiveLabPanel, ArchiveLabRange, LabMarker, LabPanel, LabReferenceRange
from ..service_api import RecordsService
from .helpers import prepare

CATALOG = Path(__file__).resolve().parents[1] / "refdata" / "lab_catalog_v1.csv"
YEARS = 12
HEADER = "kind;code;name;unit;decimals;category;loinc;sex;age_min_months;age_max_months;pregnancy;low;high;label;source;markers"


def service():
    return RecordsService()


def load(path=CATALOG, version="v1", *, confirm=True):
    args = [str(path), "--version", version]
    if confirm:
        args.append("--confirm")
    call_command("load_lab_catalog", *args)


def counts():
    return (
        LabMarker.objects.count(),
        LabReferenceRange.objects.count(),
        LabPanel.objects.count(),
    )


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    load()
    return clinic


def archive_of(clinic, side=None):
    side = side or clinic.a
    with clinic.as_user(side.doctor, side.organization) as doctor:
        (archive,) = service().archives(actor=doctor)
    return archive.sysid


def marker_ref(clinic, code, side=None):
    side = side or clinic.a
    archive = archive_of(clinic, side)
    with clinic.as_user(side.doctor, side.organization) as doctor:
        found = service().lab_markers(actor=doctor, archive_id=archive, query=code.replace("_", " "))
    return next(item.ref for item in found if item.code == code)


# ------------------------------------------------------------------------------------ command


def test_the_command_loads_validates_and_never_changes_a_loaded_version(skeleton_db, tmp_path, capsys):
    load(confirm=False)
    assert counts() == (0, 0, 0) and "nothing was written" in capsys.readouterr().out
    load()
    assert counts() == (42, 63, 6) and "42 markers, 63 ranges and 6 panels created" in capsys.readouterr().out
    before = {row.pk: row.revision for row in LabMarker.objects.all()}
    load()
    assert counts() == (42, 63, 6) and "already loaded; nothing changed" in capsys.readouterr().out
    changed = tmp_path / "changed.csv"
    changed.write_text(CATALOG.read_text(encoding="utf-8").replace("Ferritina", "Ferritina sérica"), encoding="utf-8")
    with pytest.raises(CommandError, match="already loaded with another content"):
        load(changed)
    load(changed, "v2")
    assert counts() == (84, 126, 12)
    assert {row.pk: row.revision for row in LabMarker.objects.filter(catalog_version="v1")} == before
    assert LabMarker.objects.get(catalog_version="v1", code="ferritin").name == "Ferritina"
    assert LabMarker.objects.get(catalog_version="v2", code="ferritin").name == "Ferritina sérica"


@pytest.mark.parametrize(
    ("row", "line", "message"),
    [
        ("range;ferritin;;;;;;female;216;;none;200;100;X;Fonte;", 5, "low is above high"),
        ("marker;ferritin;Ferritina;ng/mL;0;iron;;;;;;;;;;", 5, "repeated marker"),
        ("range;ferritin;;;;;;woman;216;;none;10;100;X;Fonte;", 5, "unknown sex"),
    ],
)
def test_an_invalid_file_aborts_everything_with_the_line(skeleton_db, tmp_path, row, line, message):
    broken = tmp_path / "broken.csv"
    lines = [HEADER, "marker;ferritin;Ferritina;ng/mL;0;iron;;;;;;;;;;", "marker;tsh;TSH;µUI/mL;2;thyroid;;;;;;;;;;"]
    lines.append("range;tsh;;;;;;any;216;;any;0.4;4.5;Adulto;Fonte;")
    broken.write_text("\n".join([*lines, row]), encoding="utf-8")
    with pytest.raises(CommandError, match=f"Line {line}: .*{message}"):
        load(broken, "v9")
    assert counts() == (0, 0, 0)
    with pytest.raises(CommandError, match="File not found"):
        load(tmp_path / "missing.csv")
    with pytest.raises(CommandError, match="version"):
        load(CATALOG, "v 1")


def test_global_tables_refuse_writes_outside_the_command(ready):
    row = LabMarker.objects.get(code="ferritin")
    with ready.as_user(ready.a.doctor):
        # The model refuses first (the core's SystemContextRequired, not a public surface for apps).
        for write in (LabMarker(code="x", name="X", unit="u", catalog_version="v1", search_text="x").save, row.save):
            with pytest.raises(Exception) as error:
                write()
            assert type(error.value).__name__ == "SystemContextRequired"
        for sql in (
            "UPDATE med_records_labmarker SET name = 'X', revision = revision + 1 WHERE code = 'ferritin'",
            "UPDATE med_records_labreferencerange SET low = 1, revision = revision + 1",
            "UPDATE med_records_labpanel SET name = 'X', revision = revision + 1",
            "DELETE FROM med_records_labmarker WHERE code = 'ferritin'",
        ):
            with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(sql)
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("UPDATE med_records_labmarker SET name = 'X', revision = revision + 1 WHERE code = 'ferritin'")
    assert LabMarker.objects.get(code="ferritin").name == "Ferritina"
    with ready.as_user(ready.a.doctor) as doctor:
        for call in (
            lambda: service().update_lab_marker(
                actor=doctor, marker_id=row.pk, changes=(("name", "X"),), expected_revision=1
            ),
            lambda: service().update_lab_range(
                actor=doctor,
                range_id=LabReferenceRange.objects.first().pk,
                changes=(("label", "X"),),
                expected_revision=1,
            ),
            lambda: service().update_lab_panel(
                actor=doctor, panel_id=LabPanel.objects.first().pk, changes=(("name", "X"),), expected_revision=1
            ),
        ):
            with pytest.raises(NotFound):
                call()


# ------------------------------------------------------------------------------- range choice


@pytest.mark.parametrize(
    ("code", "sex", "age_months", "pregnancy", "expected"),
    [
        ("ferritin", "female", 30 * YEARS, "none", ("15", "150", "Mulher adulta")),
        ("testosterone_total", "male", 70 * YEARS, "none", ("193", "740", "Homem de 50 anos ou mais")),
        ("testosterone_total", "male", 30 * YEARS, "none", ("249", "836", "Homem de 18 a 49 anos")),
        ("tsh", "female", 28 * YEARS, "t2", ("0.2", "3", "Gestante, 2º trimestre")),
        ("tsh", "intersex", 40 * YEARS, "none", ("0.4", "4.5", "Adulto")),
        ("cholesterol_total", "male", 50 * YEARS, "none", ("", "189", "Desejável (abaixo de 190)")),
        ("hemoglobin", "female", 60, "none", None),
        ("ferritin", "unknown", 30 * YEARS, "none", None),
    ],
)
def test_the_catalog_range_for_a_person(ready, code, sex, age_months, pregnancy, expected):
    ref = marker_ref(ready, code)
    archive = archive_of(ready)
    with ready.as_user(ready.a.doctor) as doctor:
        found = service().lab_reference_range(
            actor=doctor,
            archive_id=archive,
            marker_ref=ref,
            sex=sex,
            age_months=age_months,
            pregnancy=pregnancy,
        )
    assert (None if found is None else (found.low, found.high, found.label)) == expected
    if found is not None:
        assert found.origin == "catalog" and found.marker_ref == ref and found.source and found.catalog_version == "v1"


def test_the_clinic_range_wins_and_follows_the_new_catalog_version(ready, tmp_path):
    archive = archive_of(ready)
    ferritin = marker_ref(ready, "ferritin")
    person = {"sex": "female", "age_months": 30 * YEARS, "pregnancy": "none"}
    with ready.as_user(ready.a.doctor) as doctor:
        own = service().create_lab_range(
            actor=doctor,
            archive_id=archive,
            marker_ref=ferritin,
            lab_name="Laboratório Central",
            sex="female",
            age_min_months=18 * YEARS,
            low="20,5",
            high="200",
            label="Mulher adulta",
            idempotency_key="central",
        )
        assert (own.low, own.high, own.origin, own.source) == ("20.5", "200", "archive", "Laboratório Central")
        again = service().create_lab_range(
            actor=doctor, archive_id=archive, marker_ref=ferritin, lab_name="X", low="1", idempotency_key="central"
        )
        assert again.ref == own.ref
        chosen = service().lab_reference_range(actor=doctor, archive_id=archive, marker_ref=ferritin, **person)
        assert chosen.ref == own.ref
        other_lab = service().lab_reference_range(
            actor=doctor, archive_id=archive, marker_ref=ferritin, lab_name="Outro", **person
        )
        assert other_lab.origin == "catalog"
        with pytest.raises(InvalidInput) as error:
            service().create_lab_range(
                actor=doctor,
                archive_id=archive,
                marker_ref=ferritin,
                lab_name="laboratório central",
                sex="female",
                age_min_months=18 * YEARS,
                low="1",
                idempotency_key="repeated",
            )
        assert set(error.value.errors) == {"lab_name"}
    changed = tmp_path / "v2.csv"
    changed.write_text(CATALOG.read_text(encoding="utf-8").replace(";15;150;", ";16;150;"), encoding="utf-8")
    load(changed, "v2")
    current = marker_ref(ready, "ferritin")
    assert current != ferritin
    with ready.as_user(ready.a.doctor) as doctor:
        assert (
            service().lab_reference_range(actor=doctor, archive_id=archive, marker_ref=current, **person).ref == own.ref
        )
        deactivated = assert_cas_conflict(
            lambda: service().update_lab_range(
                actor=doctor, range_id=own.ref[2:], changes=(("is_active", False),), expected_revision=own.revision
            ),
            lambda: service().update_lab_range(
                actor=doctor, range_id=own.ref[2:], changes=(("label", "X"),), expected_revision=own.revision
            ),
        )
        assert not deactivated.is_active
        catalog = service().lab_reference_range(actor=doctor, archive_id=archive, marker_ref=ferritin, **person)
        assert (catalog.low, catalog.catalog_version) == ("16", "v2")
        listed = service().lab_ranges(actor=doctor, archive_id=archive, marker_ref=ferritin, include_inactive=True)
        assert [item.origin for item in listed] == ["archive", "catalog", "catalog"]
        assert listed[0].marker_ref == current


@pytest.mark.parametrize(
    ("values", "field"),
    [
        ({"low": "200", "high": "100"}, "high"),
        ({"low": 1.5}, "low"),
        ({"low": "", "high": ""}, "low"),
        ({"low": "1", "sex": "male", "pregnancy": "t2"}, "pregnancy"),
        ({"low": "1", "sex": "woman"}, "sex"),
        ({"low": "1", "age_min_months": 120, "age_max_months": 60}, "age_max_months"),
        ({"low": "1", "lab_name": " "}, "lab_name"),
    ],
)
def test_an_invalid_clinic_range_is_refused(ready, values, field):
    values = {"lab_name": "Lab", **values}
    archive, ferritin = archive_of(ready), marker_ref(ready, "ferritin")
    with ready.as_user(ready.a.doctor) as doctor, pytest.raises(InvalidInput) as error:
        service().create_lab_range(
            actor=doctor,
            archive_id=archive,
            marker_ref=ferritin,
            idempotency_key="bad",
            **values,
        )
    assert field in error.value.errors
    with ready.as_user(ready.a.doctor) as doctor:
        assert service().lab_ranges(actor=doctor, archive_id=archive, own_only=True, include_inactive=True) == ()


def test_reference_range_arguments_are_checked(ready):
    archive, ref = archive_of(ready), marker_ref(ready, "tsh")
    with ready.as_user(ready.a.doctor) as doctor:
        for values, field in (
            ({"sex": "other"}, "sex"),
            ({"age_months": -1}, "age_months"),
            ({"age_months": "30"}, "age_months"),
            ({"sex": "male", "pregnancy": "t1"}, "pregnancy"),
            ({"pregnancy": "any"}, "pregnancy"),
        ):
            arguments = {"sex": "female", "age_months": 400, **values}
            with pytest.raises(InvalidInput) as error:
                service().lab_reference_range(actor=doctor, archive_id=archive, marker_ref=ref, **arguments)
            assert field in error.value.errors
        for bad in ("tsh", "g:not-a-uuid", "x:" + str(uuid4())):
            with pytest.raises(InvalidInput):
                service().lab_reference_range(
                    actor=doctor, archive_id=archive, marker_ref=bad, sex="female", age_months=400
                )
        with pytest.raises(NotFound):
            service().lab_reference_range(
                actor=doctor, archive_id=archive, marker_ref=f"g:{uuid4()}", sex="female", age_months=400
            )


# ---------------------------------------------------------------------------- own catalog


def test_own_markers_ranges_and_panels(ready):
    archive, ferritin = archive_of(ready), marker_ref(ready, "ferritin")
    with ready.as_user(ready.a.doctor) as doctor:
        omega = service().create_lab_marker(
            actor=doctor,
            archive_id=archive,
            code="omega3_index",
            name="Índice ômega-3",
            unit="%",
            category="other",
            decimals=1,
            idempotency_key="omega",
        )
        assert omega.ref.startswith("a:") and omega.origin == "archive" and omega.archive_id == archive
        assert (
            service()
            .create_lab_marker(actor=doctor, archive_id=archive, code="x", name="X", unit="u", idempotency_key="omega")
            .ref
            == omega.ref
        )
        for code in ("omega3_index", "ferritin", "Bad"):
            with pytest.raises(InvalidInput) as error:
                service().create_lab_marker(
                    actor=doctor, archive_id=archive, code=code, name="X", unit="u", idempotency_key=code
                )
            assert set(error.value.errors) == {"code"}
        found = service().lab_markers(actor=doctor, archive_id=archive, query="omega")
        assert [item.ref for item in found] == [omega.ref]
        assert len(service().lab_markers(actor=doctor, archive_id=archive)) == 43
        assert {item.code for item in service().lab_markers(actor=doctor, archive_id=archive, category="thyroid")} == {
            "tsh",
            "free_t4",
        }
        with pytest.raises(InvalidInput):
            service().lab_markers(actor=doctor, archive_id=archive, category="bones")
        own_range = service().create_lab_range(
            actor=doctor, archive_id=archive, marker_ref=omega.ref, lab_name="Lab", low="8", idempotency_key="r"
        )
        chosen = service().lab_reference_range(
            actor=doctor, archive_id=archive, marker_ref=omega.ref, sex="male", age_months=500
        )
        assert chosen.ref == own_range.ref and chosen.high == ""
        panel = service().create_lab_panel(
            actor=doctor,
            archive_id=archive,
            code="iron_plus",
            name="Ferro e ômega",
            marker_refs=(ferritin, omega.ref),
            idempotency_key="p",
        )
        assert panel.marker_refs == (ferritin, omega.ref) and not panel.personal
        mine = service().create_lab_panel(
            actor=doctor,
            archive_id=archive,
            code="mine",
            name="Meu painel",
            marker_refs=(omega.ref,),
            personal=True,
            idempotency_key="mine",
        )
        for refs in ((), (ferritin, ferritin), ("g:" + str(uuid4()),)):
            with pytest.raises(InvalidInput):
                service().create_lab_panel(
                    actor=doctor, archive_id=archive, code="bad", name="X", marker_refs=refs, idempotency_key="bad"
                )
        with pytest.raises(InvalidInput):
            service().create_lab_panel(
                actor=doctor, archive_id=archive, code="mine", name="X", marker_refs=(ferritin,), idempotency_key="dup"
            )
        panels = {item.code: item for item in service().lab_panels(actor=doctor, archive_id=archive)}
        assert {"iron_plus", "mine", "lipid_profile", "anemia"} <= set(panels)
        assert len(panels["lipid_profile"].marker_refs) == 6 and panels["lipid_profile"].origin == "catalog"
        deactivated = service().update_lab_marker(
            actor=doctor, marker_id=omega.ref[2:], changes=(("is_active", False),), expected_revision=omega.revision
        )
        assert not deactivated.is_active
        assert service().lab_markers(actor=doctor, archive_id=archive, query="omega") == ()
        assert [item.ref for item in service().lab_markers(actor=doctor, archive_id=archive, own_only=True)] == []
        with pytest.raises(InvalidInput):
            service().update_lab_panel(
                actor=doctor,
                panel_id=panel.ref[2:],
                changes=(("marker_refs", (omega.ref,)),),
                expected_revision=panel.revision,
            )
        with pytest.raises(InvalidInput):
            service().update_lab_marker(
                actor=doctor, marker_id=omega.ref[2:], changes=(("code", "y"),), expected_revision=deactivated.revision
            )
    with ready.as_user(ready.a.admin) as admin:
        codes = {item.code for item in service().lab_panels(actor=admin, archive_id=archive, own_only=True)}
        assert codes == {"iron_plus"}, "a personal panel is only its author's"
        with pytest.raises(NotFound):
            service().update_lab_panel(
                actor=admin, panel_id=mine.ref[2:], changes=(("name", "X"),), expected_revision=mine.revision
            )


def test_an_own_marker_of_another_archive_is_not_found(ready):
    with ready.as_user(ready.a.admin) as admin:
        other = service().create_archive(
            actor=admin, name="Nutrição", writer_user_ids=(ready.a.doctor.pk,), idempotency_key="nutri"
        )
    with ready.as_user(ready.a.doctor) as doctor:
        main = next(item.sysid for item in service().archives(actor=doctor) if item.sysid != other.sysid)
        own = service().create_lab_marker(
            actor=doctor, archive_id=main, code="own", name="Próprio", unit="u", idempotency_key="own"
        )
        with pytest.raises(NotFound):
            service().lab_reference_range(
                actor=doctor, archive_id=other.sysid, marker_ref=own.ref, sex="male", age_months=400
            )
        with pytest.raises(NotFound):
            service().create_lab_range(
                actor=doctor, archive_id=other.sysid, marker_ref=own.ref, lab_name="L", low="1", idempotency_key="x"
            )


# ------------------------------------------------------------------------- service contract


def _own_items(clinic):
    archive = archive_of(clinic)
    with clinic.as_user(clinic.a.doctor) as doctor:
        marker = service().create_lab_marker(
            actor=doctor, archive_id=archive, code="segredo_a", name="Marcador Único A", unit="u", idempotency_key="m"
        )
        lab_range = service().create_lab_range(
            actor=doctor,
            archive_id=archive,
            marker_ref=marker.ref,
            lab_name="Lab Único A",
            low="1",
            idempotency_key="r",
        )
        panel = service().create_lab_panel(
            actor=doctor,
            archive_id=archive,
            code="painel_a",
            name="Painel Único A",
            marker_refs=(marker.ref,),
            idempotency_key="p",
        )
    return archive, marker, lab_range, panel


def _reads(archive, marker_ref):
    return {
        "lab_markers": lambda actor: service().lab_markers(actor=actor, archive_id=archive),
        "lab_panels": lambda actor: service().lab_panels(actor=actor, archive_id=archive),
        "lab_ranges": lambda actor: service().lab_ranges(actor=actor, archive_id=archive),
        "lab_reference_range": lambda actor: service().lab_reference_range(
            actor=actor, archive_id=archive, marker_ref=marker_ref, sex="male", age_months=400
        ),
        "create_lab_marker": lambda actor: service().create_lab_marker(
            actor=actor, archive_id=archive, code="novo", name="Novo", unit="u", idempotency_key="n"
        ),
        "create_lab_range": lambda actor: service().create_lab_range(
            actor=actor, archive_id=archive, marker_ref=marker_ref, lab_name="Outro", low="2", idempotency_key="n"
        ),
        "create_lab_panel": lambda actor: service().create_lab_panel(
            actor=actor, archive_id=archive, code="novo", name="Novo", marker_refs=(marker_ref,), idempotency_key="n"
        ),
    }


def test_the_reception_and_another_organization_reach_nothing(ready, subtests):
    archive, marker, lab_range, panel = _own_items(ready)
    for name, call in _reads(archive, marker.ref).items():
        with subtests.test(f"{name}: reception"):
            assert_denied_as_not_found(
                ready.caller(call, ready.a.reception),
                missing=ready.caller(lambda actor, n=name: _reads(uuid4(), marker.ref)[n](actor), ready.a.reception),
            )
        with subtests.test(f"{name}: organization B"):
            assert_denied_as_not_found(ready.caller(call, ready.b.doctor, ready.org_b))
    for name, call in (
        (
            "update_lab_marker",
            lambda actor: service().update_lab_marker(
                actor=actor, marker_id=marker.ref[2:], changes=(("name", "X"),), expected_revision=marker.revision
            ),
        ),
        (
            "update_lab_range",
            lambda actor: service().update_lab_range(
                actor=actor, range_id=lab_range.ref[2:], changes=(("label", "X"),), expected_revision=lab_range.revision
            ),
        ),
        (
            "update_lab_panel",
            lambda actor: service().update_lab_panel(
                actor=actor, panel_id=panel.ref[2:], changes=(("name", "X"),), expected_revision=panel.revision
            ),
        ),
    ):
        with subtests.test(f"{name}: reception and B"):
            assert_denied_as_not_found(ready.caller(call, ready.a.reception))
            assert_denied_as_not_found(ready.caller(call, ready.b.doctor, ready.org_b))
    with subtests.test("B sees only its own catalog"):
        archive_b = archive_of(ready, ready.b)
        markers = ("Marcador Único A", "Painel Único A", "Lab Único A", marker.ref, panel.ref, lab_range.ref)
        for call in (
            lambda actor: service().lab_markers(actor=actor, archive_id=archive_b),
            lambda actor: service().lab_panels(actor=actor, archive_id=archive_b),
            lambda actor: service().lab_ranges(actor=actor, archive_id=archive_b),
        ):
            assert_tenant_isolated(ready.caller(call, ready.b.doctor, ready.org_b), foreign=markers)
    with subtests.test("app disabled"):
        for call in _reads(archive, marker.ref).values():
            assert_unavailable_when_disabled(
                ready.caller(call, ready.a.doctor), disabled=lambda: ready.app_disabled("med_records")
            )
    with subtests.test("other actor"), ready.as_user(ready.a.doctor):
        for call in _reads(archive, marker.ref).values():
            assert_rejects_other_actor(lambda c=call: c(ready.a.admin))


def test_a_reader_of_the_archive_reads_but_does_not_write(ready):
    from skeleton.service_api.access import AccessService

    archive, marker, lab_range, _panel = _own_items(ready)
    with ready.as_user(ready.a.admin) as admin:
        AccessService().grant_record_access(
            actor=admin,
            table_key="med_records.archive",
            record_id=archive,
            action="read",
            group_id=ready.a.groups["finance"],
        )
    with ready.as_user(ready.a.finance) as reader:
        assert marker.ref in {item.ref for item in service().lab_markers(actor=reader, archive_id=archive)}
        for name, call in _reads(archive, marker.ref).items():
            if name.startswith("create_"):
                with pytest.raises(Forbidden):
                    call(reader)
        with pytest.raises(Forbidden):
            service().update_lab_range(
                actor=reader,
                range_id=lab_range.ref[2:],
                changes=(("label", "X"),),
                expected_revision=lab_range.revision,
            )


def test_own_items_use_cas(ready):
    _archive, marker, _range, panel = _own_items(ready)
    with ready.as_user(ready.a.doctor) as doctor:
        assert_cas_conflict(
            lambda: service().update_lab_marker(
                actor=doctor, marker_id=marker.ref[2:], changes=(("unit", "mg"),), expected_revision=marker.revision
            ),
            lambda: service().update_lab_marker(
                actor=doctor, marker_id=marker.ref[2:], changes=(("unit", "g"),), expected_revision=marker.revision
            ),
        )
        with pytest.raises(Conflict):
            service().update_lab_panel(
                actor=doctor, panel_id=panel.ref[2:], changes=(("name", "Y"),), expected_revision=panel.revision + 5
            )


# ------------------------------------------------------------------------ derived tables


@pytest.mark.parametrize("model", [ArchiveLabMarker, ArchiveLabRange, ArchiveLabPanel])
def test_the_own_catalog_follows_the_archive(skeleton_db, model):
    for label in ("med_patients", "med_scheduling", "med_records", "med_finance"):
        open_app(label)
    scenario = build_service_scenario(model, slug=f"labs-{model._meta.model_name}")
    numbers = count(1)

    def make_archive(*, organization, owner):
        archive = Archive(organization=organization, owner=owner, visibility="private", name=f"Arq {next(numbers)}")
        archive.save()
        return archive

    def make_row(archive):
        values = {"organization": archive.organization, "archive": archive}
        if model is ArchiveLabPanel:
            row = ArchiveLabPanel(code=f"p{next(numbers)}", name="Painel", markers=[f"g:{uuid4()}"], **values)
        else:
            marker = ArchiveLabMarker(code=f"m{next(numbers)}", name="M", unit="u", search_text="m", **values)
            marker.save()
            if model is ArchiveLabMarker:
                return marker
            row = ArchiveLabRange(archive_marker=marker, lab_name="Lab", low=1, **values)
        row.save()
        return row

    assert_derived_access_contract(child_model=model, make_anchor=make_archive, make_child=make_row, scenario=scenario)


# ---------------------------------------------------------------------------------- page


def client_for(user):
    from django.test import Client

    client = Client()
    client.force_login(user)
    return client


def page_url(clinic, name="settings_lab_ranges", organization=None):
    from django.urls import reverse

    return reverse(f"med_records:{name}", args=((organization or clinic.org_a).pk,))


def range_post(archive, marker, **values):
    data = {
        "archive": str(archive),
        "idempotency_key": "page-range",
        "marker": marker,
        "lab_name": "Laboratório Central",
        "sex": "female",
        "pregnancy": "any",
        "age_min_years": "18",
        "age_max_years": "",
        "low": "20,5",
        "high": "200",
        "label": "Mulher adulta",
    }
    data.update(values)
    return data


def test_the_page_records_a_range_of_the_clinic_laboratory(ready):
    archive, ferritin = archive_of(ready), marker_ref(ready, "ferritin")
    doctor = client_for(ready.a.doctor)
    listing = doctor.get(page_url(ready))
    assert listing.status_code == 200 and listing["Cache-Control"].startswith("max-age=0")
    html = listing.content.decode()
    new_range = page_url(ready, "settings_lab_range_new")
    assert f'href="{new_range}?archive={archive}"' in html and "Nova faixa" in html and "idempotency_key" not in html
    page = doctor.get(f"{new_range}?archive={archive}")
    assert page.status_code == 200 and "Ferritina (ng/mL)" in page.content.decode()
    refused = doctor.post(new_range, range_post(archive, ferritin, low="300"))
    assert (
        refused.status_code == 400
        and "O limite superior não pode ser menor que o inferior." in refused.content.decode()
    )
    saved = doctor.post(new_range, range_post(archive, ferritin))
    assert saved.status_code == 302 and saved["Location"] == f"{page_url(ready)}?archive={archive}"
    listed = doctor.get(saved["Location"]).content.decode()
    assert "Laboratório Central" in listed and "20,5 – 200 ng/mL" in listed and "A partir de 18 anos" in listed
    with ready.as_user(ready.a.doctor) as actor:
        chosen = service().lab_reference_range(
            actor=actor, archive_id=archive, marker_ref=ferritin, sex="female", age_months=30 * YEARS
        )
    assert (chosen.origin, chosen.low, chosen.age_min_months) == ("archive", "20.5", 216)
    panel = doctor.post(
        page_url(ready, "settings_lab_panel_new"),
        {
            "archive": str(archive),
            "idempotency_key": "page-panel",
            "code": "ferro_basico",
            "name": "Ferro básico",
            "markers": [marker_ref(ready, "iron"), ferritin],
        },
    )
    assert (
        panel.status_code == 302 and panel["Location"] == f"{page_url(ready, 'settings_lab_panels')}?archive={archive}"
    )
    with ready.as_user(ready.a.doctor) as actor:
        (own,) = service().lab_panels(actor=actor, archive_id=archive, own_only=True)
    assert own.marker_refs == (ferritin, marker_ref(ready, "iron")), "the order of the page's list"
    assert "Ferro básico" in doctor.get(panel["Location"]).content.decode()


def test_each_list_of_the_catalog_has_its_own_new_page(ready):
    """#240: Faixas · Marcadores · Painéis, each a list with "Nova …" and a page of one form."""
    archive = archive_of(ready)
    doctor = client_for(ready.a.doctor)
    for listing, new, button in (
        ("settings_lab_ranges", "settings_lab_range_new", "Nova faixa"),
        ("settings_lab_markers", "settings_lab_marker_new", "Novo marcador"),
        ("settings_lab_panels", "settings_lab_panel_new", "Novo painel"),
    ):
        html = doctor.get(page_url(ready, listing)).content.decode()
        assert button in html and f'href="{page_url(ready, new)}?archive={archive}"' in html, listing
        assert "idempotency_key" not in html, listing
        page = doctor.get(page_url(ready, new))
        assert page.status_code == 200 and page.content.decode().count('name="idempotency_key"') == 1, new
        refused = doctor.post(page_url(ready, new), {"archive": str(archive), "idempotency_key": f"empty-{new}"})
        assert refused.status_code == 400 and "errorlist" in refused.content.decode(), new
    marker = doctor.post(
        page_url(ready, "settings_lab_marker_new"),
        {
            "archive": str(archive),
            "idempotency_key": "page-marker",
            "code": "marcador_proprio",
            "name": "Marcador Próprio",
            "unit": "ng/mL",
            "decimals": "1",
            "category": "other",
        },
    )
    assert marker.status_code == 302 and marker["Location"].startswith(page_url(ready, "settings_lab_markers"))
    assert "Marcador Próprio" in doctor.get(marker["Location"]).content.decode()


def test_the_page_is_closed_to_who_does_not_read_the_archive(ready):
    archive, ferritin = archive_of(ready), marker_ref(ready, "ferritin")
    reception = client_for(ready.a.reception)
    for name in (
        "settings_lab_ranges",
        "settings_lab_markers",
        "settings_lab_panels",
        "settings_lab_range_new",
        "settings_lab_marker_new",
        "settings_lab_panel_new",
    ):
        assert reception.get(page_url(ready, name)).status_code == 404, name
    assert reception.post(page_url(ready, "settings_lab_range_new"), range_post(archive, ferritin)).status_code == 404
    assert client_for(ready.b.doctor).get(page_url(ready)).status_code in (403, 404)
    other = client_for(ready.b.doctor).get(page_url(ready, organization=ready.org_b) + f"?archive={archive}")
    assert other.status_code == 200 and str(archive) not in other.content.decode()
    with ready.as_user(ready.a.doctor) as actor:
        assert service().lab_ranges(actor=actor, archive_id=archive, own_only=True) == ()
