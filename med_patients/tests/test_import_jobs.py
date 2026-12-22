"""CSV import end to end: upload, map, validate and apply by jobs, as the actor who started it."""

import io
import json
from datetime import UTC, datetime, time, timedelta
from itertools import count
from unittest import mock

import pytest
from django.db import transaction
from django.test import override_settings
from django.utils import timezone

from skeleton.service_api import Conflict, InvalidInput, NotFound
from skeleton.testing.jobs import run_pending_jobs

from .. import jobs
from ..service_api import PatientService
from .helpers import new_patient, setup_registry


def valid_cpfs():
    """CPFs with valid check digits, generated from a counter."""
    for base in count(100_000_000):
        digits = [int(char) for char in f"{base:09d}"]
        for size in (9, 10):
            total = sum(number * (size + 1 - index) for index, number in enumerate(digits[:size]))
            digits.append((total * 10) % 11 % 10)
        if len(set(digits)) > 1:
            yield "".join(map(str, digits))


@pytest.fixture
def ready(clinic, tmp_path):
    setup_registry(clinic)
    setup_registry(clinic, clinic.b)
    from django.conf import settings

    storage = {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
        "OPTIONS": {"location": str(tmp_path / "files"), "base_url": None},
    }
    with override_settings(STORAGES={**settings.STORAGES, "skeleton_files": storage}):
        yield clinic


def service():
    return PatientService()


def csv_bytes(rows):
    lines = ["Nome;CPF;Nascimento"] + [";".join(row) for row in rows]
    return ("\n".join(lines) + "\n").encode("utf-8")


def start_and_map(clinic, raw, key="imp"):
    with clinic.as_user(clinic.a.reception) as actor:
        batch = service().start_import(actor=actor, stream=io.BytesIO(raw), idempotency_key=key)
        mapping = (("Nome", "full_name"), ("CPF", "cpf"), ("Nascimento", "birth_date"))
        return service().map_import(
            actor=actor, batch_id=batch.sysid, mapping=mapping, expected_revision=batch.revision
        )


def status(clinic, batch_id, user=None):
    with clinic.as_user(user or clinic.a.reception) as actor:
        return service().import_status(actor=actor, batch_id=batch_id)


def test_import_500_rows_with_invalid_and_repeated_cpfs(ready):
    generator = valid_cpfs()
    already = [next(generator) for _ in range(5)]
    for index, cpf in enumerate(already):
        new_patient(ready, full_name=f"Já cadastrado {index}", cpf=cpf)
    rows = []
    for index in range(500):
        if index < 10:
            rows.append((f"Inválido {index}", "11111111111", "1990-01-01"))
        elif index < 15:
            rows.append((f"Repetido {index}", already[index - 10], ""))
        else:
            rows.append((f"Paciente {index}", next(generator), "1985-05-05"))
    batch = start_and_map(ready, csv_bytes(rows))
    assert batch.status == "validating" and batch.total_rows == 500
    run_pending_jobs()
    checked = status(ready, batch.sysid)
    assert (checked.status, checked.valid_rows, checked.skipped_rows, checked.error_rows) == ("validated", 485, 5, 10)
    assert {code for _row, code in checked.report} == {"invalid_cpf", "duplicate_cpf"}
    with ready.as_user(ready.a.reception) as actor:
        service().apply_import(actor=actor, batch_id=batch.sysid, expected_revision=checked.revision)
    run_pending_jobs()
    done = status(ready, batch.sysid)
    assert (done.status, done.created_rows, done.skipped_rows, done.error_rows) == ("completed", 485, 5, 10)
    assert done.applied_rows == 500 and done.finished_at is not None
    with ready.as_user(ready.a.reception) as actor:
        page = service().search(actor=actor, query="paciente", page_size=100)
        assert len(page.items) == 100
    serialized = json.dumps([list(item) for item in done.report])
    assert "Inválido" not in serialized and "11111111111" not in serialized


def test_the_birth_date_is_checked_on_the_clinic_s_day_late_in_the_evening(ready):
    """At 22:30 on the clinic's clock the instance's date (UTC) is already tomorrow: the validation
    refuses a birth tomorrow on the clinic's day, as the creation does, and takes today's (#217, #399)."""
    from skeleton.service_api.organizations import OrganizationService

    organizations = OrganizationService()
    with ready.as_user(ready.a.admin) as admin:  # The clinic's clock without a practice: the organization's zone.
        current = organizations.settings(actor=admin)
        organizations.update_settings(
            actor=admin,
            display_name=current.display_name,
            default_language=current.default_language,
            default_timezone="America/Sao_Paulo",
            brand_color=current.brand_color,
            expected_revision=current.revision,
        )
    zone = ready.zone()
    day = datetime.now(zone).date()
    late = datetime.combine(day, time(22, 30), tzinfo=zone)
    tomorrow = (day + timedelta(days=1)).isoformat()
    generator = valid_cpfs()
    rows = [("Nasce amanhã", next(generator), tomorrow), ("Nasceu hoje", next(generator), day.isoformat())]
    with mock.patch("django.utils.timezone.now", return_value=late):
        assert ready.today() == day and late.astimezone(UTC).date() == day + timedelta(days=1)  # The hours of #399.
        batch = start_and_map(ready, csv_bytes(rows))
        run_pending_jobs()
        checked = status(ready, batch.sysid)
        assert (checked.status, checked.valid_rows, checked.error_rows) == ("validated", 1, 1)
        assert [code for _row, code in checked.report] == ["invalid_birth_date"]
        with ready.as_user(ready.a.reception) as actor:
            service().apply_import(actor=actor, batch_id=batch.sysid, expected_revision=checked.revision)
        run_pending_jobs()
        done = status(ready, batch.sysid)
    assert (done.status, done.created_rows, done.error_rows) == ("completed", 1, 1)


def test_running_a_chunk_again_does_not_duplicate(ready):
    generator = valid_cpfs()
    rows = [(f"Pessoa {index}", next(generator), "") for index in range(250)]
    batch = start_and_map(ready, csv_bytes(rows))
    run_pending_jobs()
    with ready.as_user(ready.a.reception) as actor:
        checked = service().import_status(actor=actor, batch_id=batch.sysid)
        service().apply_import(actor=actor, batch_id=batch.sysid, expected_revision=checked.revision)
    run_pending_jobs(limit=1)  # The first chunk of 200 committed; the next job is queued.
    assert status(ready, batch.sysid).applied_rows == 200
    with ready.as_user(ready.a.reception) as actor, transaction.atomic():
        # The first chunk runs again, as a retry after a lost lease would: nothing is duplicated.
        from ..models import ImportBatch

        ImportBatch.objects.filter(pk=batch.sysid).update(applied_rows=0)
        jobs.apply_batch(actor=actor, batch_id=batch.sysid)
    run_pending_jobs()
    done = status(ready, batch.sysid)
    assert done.status == "completed"
    with ready.as_user(ready.a.reception) as actor:
        found = service().search(actor=actor, query="pessoa", page_size=100)
        total, cursor = len(found.items), found.next_cursor
        while cursor:
            found = service().search(actor=actor, query="pessoa", page_size=100, cursor=cursor)
            total, cursor = total + len(found.items), found.next_cursor
    assert total == 250


def test_actor_without_write_access_makes_the_batch_fail(ready):
    batch = start_and_map(ready, csv_bytes([("Fulano", "", "")]))
    from skeleton.service_api.access import AccessService

    with ready.as_user(ready.a.admin) as admin:
        registry = service().registries(actor=admin)[0]
        AccessService().revoke_record_access(
            actor=admin,
            table_key="med_patients.patientregistry",
            record_id=registry.sysid,
            action="update",
            group_id=ready.a.groups["reception"],
        )
    run_pending_jobs()
    failed = status(ready, batch.sysid)
    assert (failed.status, failed.error_code) == ("failed", "forbidden")


def test_refused_files_and_isolation(ready, subtests):
    with ready.as_user(ready.a.reception) as actor:
        for name, raw in (("not csv", b"\x00\x00\x00"), ("empty", b"Nome\n")):
            with subtests.test(name), pytest.raises(InvalidInput):
                service().start_import(actor=actor, stream=io.BytesIO(raw), idempotency_key=name)
        assert service().imports(actor=actor) == ()
    batch = start_and_map(ready, csv_bytes([("Ana", "", "")]))
    with subtests.test("organization B"), ready.as_user(ready.b.reception, ready.org_b) as actor:
        with pytest.raises(NotFound):
            service().import_status(actor=actor, batch_id=batch.sysid)
    with subtests.test("mapping needs the full name"), ready.as_user(ready.a.reception) as actor:
        current = service().import_status(actor=actor, batch_id=batch.sysid)
        with pytest.raises(Conflict):
            service().map_import(
                actor=actor, batch_id=batch.sysid, mapping=(("CPF", "cpf"),), expected_revision=current.revision
            )


def refused_batch(clinic):
    """One valid row and three left out: a repeated CPF, an invalid date and a row without a name."""
    cpf = next(valid_cpfs())
    new_patient(clinic, full_name="Já Cadastrada", cpf=cpf)
    rows = [
        ("Ana Válida", "", "1990-01-01"),
        ("=Bruno  Repetido", cpf, "1990-01-01"),
        ("Davi Exemplo", "", "31/02/1990"),
        ("", "", "1990-01-01"),
    ]
    batch = start_and_map(clinic, csv_bytes(rows), key="refused")
    run_pending_jobs()
    return batch


def test_the_report_names_who_was_left_out(ready):
    """#463: the page and the CSV say the name in the file, for whoever sent it to correct the spreadsheet."""
    from django.test import Client
    from django.urls import reverse

    from skeleton.service_api.audit import AuditLogService

    batch = refused_batch(ready)
    checked = status(ready, batch.sysid)
    assert [(item.row, item.name) for item in checked.refused] == [
        (3, "=Bruno Repetido"),
        (4, "Davi Exemplo"),
        (5, ""),
    ]
    assert checked.report == tuple((item.row, item.code) for item in checked.refused)
    client = Client()
    client.force_login(ready.a.reception)
    page = client.get(reverse("med_patients:settings-import", args=(ready.org_a.pk, batch.sysid))).content.decode()
    assert "Linhas que não entram" in page and "Davi Exemplo" in page and "Sem nome na linha" in page
    report = reverse("med_patients:settings-import-report", args=(ready.org_a.pk, batch.sysid))
    text = client.get(report).content.decode()
    # A name that starts as a formula goes out as text.
    assert text.splitlines()[0] == "linha,paciente,motivo,código" and "3,'=Bruno Repetido,CPF" in text
    other = Client()
    other.force_login(ready.b.reception)
    assert other.get(report).status_code == 404
    # The audit knows the report changed, never whose names it has.
    with ready.as_user(ready.a.admin) as admin:
        events = AuditLogService().events(actor=admin).items
    assert any("importbatch" in str(event).lower() for event in events) and "Davi Exemplo" not in repr(events)


def test_a_batch_before_the_names_still_shows_its_report(ready):
    from ..models import ImportBatch

    batch = refused_batch(ready)
    with ready.as_user(ready.a.reception):
        row = ImportBatch.objects.get(pk=batch.sysid)
        row.report = [[3, "duplicate_cpf"]]
        row.save(update_fields={"report"})
    (item,) = status(ready, batch.sysid).refused
    assert (item.row, item.code, item.name) == (3, "duplicate_cpf", "")


def test_anonymizing_a_patient_takes_the_name_out_of_the_reports(ready):
    cpf = next(valid_cpfs())
    patient = new_patient(ready, full_name="Bruno Repetido", cpf=cpf)
    rows = [("Bruno Repetido", cpf, "1990-01-01"), ("Davi Exemplo", "", "31/02/1990")]
    batch = start_and_map(ready, csv_bytes(rows), key="anonymized")
    run_pending_jobs()
    assert [item.name for item in status(ready, batch.sysid).refused] == ["Bruno Repetido", "Davi Exemplo"]
    with ready.as_user(ready.a.admin) as admin:
        service().anonymize(actor=admin, patient_id=patient.sysid, expected_revision=patient.revision)
    assert [item.name for item in status(ready, batch.sysid).refused] == ["", "Davi Exemplo"]


def forget(clinic, days, key, side=None):
    """Run the daily job of one organization ``days`` from now."""
    from skeleton.service_api.jobs import JobService

    side = side or clinic.a
    later = timezone.now() + timedelta(days=days)
    with mock.patch("django.utils.timezone.now", return_value=later):
        with clinic.as_user(side.admin, side.organization) as admin:
            JobService().enqueue(actor=admin, job_type="med_patients.import_forget_names", idempotency_key=key)
        run_pending_jobs()


def apply_all(clinic, batch):
    with clinic.as_user(clinic.a.reception) as actor:
        current = service().import_status(actor=actor, batch_id=batch.sysid)
        service().apply_import(actor=actor, batch_id=batch.sysid, expected_revision=current.revision)
    run_pending_jobs()


@pytest.mark.parametrize("applied", (True, False), ids=("ended", "checked and never applied"))
def test_the_names_leave_the_report_30_days_after_the_end(ready, applied):
    from django.test import Client
    from django.urls import reverse

    batch = refused_batch(ready)
    if applied:
        apply_all(ready, batch)
    before = status(ready, batch.sysid)
    assert (before.finished_at is not None) == applied
    forget(ready, 29, "29")
    kept = status(ready, batch.sysid)
    assert (kept.refused, kept.names_removed, kept.revision) == (before.refused, False, before.revision)
    # The job of another organization leaves this one as it is.
    forget(ready, 31, "other", side=ready.b)
    assert status(ready, batch.sysid) == kept
    forget(ready, 31, "31")
    after = status(ready, batch.sysid)
    assert after.names_removed and [item.name for item in after.refused] == ["", "", ""]
    assert after.report == before.report and (after.error_rows, after.skipped_rows) == (2, 1)
    client = Client()
    client.force_login(ready.a.reception)
    page = client.get(reverse("med_patients:settings-import", args=(ready.org_a.pk, batch.sysid))).content.decode()
    assert "Os nomes foram apagados 30 dias depois" in page and "Davi Exemplo" not in page
    # Run again, it writes nothing.
    forget(ready, 32, "32")
    assert status(ready, batch.sysid) == after


def test_the_job_of_the_names_runs_every_day_without_a_payload_or_a_name_in_the_log(ready, caplog):
    from skeleton.jobs.models import Job
    from skeleton.jobs.periodic import all_periodic

    (daily,) = (item for item in all_periodic() if item.code == "med_patients.import_forget_names")
    assert daily.per_organization and not daily.payload
    refused_batch(ready)
    with caplog.at_level("DEBUG"):
        forget(ready, 31, "log")
    assert "Davi Exemplo" not in caplog.text and "Bruno" not in caplog.text
    with ready.as_user(ready.a.admin):
        (job,) = Job.objects.filter(job_type=daily.job_type)
        assert job.payload == {}


def test_the_model_spreadsheet_is_read_as_it_comes(ready):
    """#463: the file of "Baixar planilha modelo" is accepted, with every column already pointed at its field."""
    from django.core.files.uploadedfile import SimpleUploadedFile
    from django.test import Client
    from django.urls import reverse

    client = Client()
    client.force_login(ready.a.reception)
    new = reverse("med_patients:settings-import-new", args=(ready.org_a.pk,))
    model = reverse("med_patients:settings-import-model", args=(ready.org_a.pk,))
    assert model in client.get(new).content.decode()
    raw = client.get(model).content
    sent = client.post(new, {"file": SimpleUploadedFile("modelo.csv", raw, content_type="text/csv")})
    form = client.get(sent["Location"]).context["form"]
    assert "" not in [form[name].value() for name in form.fields]
    done = client.post(
        sent["Location"], {name: form[name].value() for name in form.fields} | {"revision": 1}, follow=False
    )
    assert done.status_code == 302
    run_pending_jobs()
    with ready.as_user(ready.a.reception) as actor:
        (batch,) = service().imports(actor=actor)
    assert (batch.valid_rows, batch.error_rows, batch.refused) == (1, 0, ())
    for user in (ready.a.finance, ready.b.reception):  # Who only reads the registry, and who is of another clinic.
        client.force_login(user)
        assert client.get(model).status_code == 404
