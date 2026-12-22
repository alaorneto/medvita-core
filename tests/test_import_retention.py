"""The daily job that forgets the names left out of an import (#463), as the core's queue keeps it.

Here and not in the app: it reads the queue and the registry of the core, which are not a surface of an app.
"""

from applications.med_patients.tests.test_import_jobs import forget, ready, refused_batch
from skeleton.jobs.models import Job
from skeleton.jobs.periodic import all_periodic

__all__ = ["ready"]


def test_the_job_of_the_names_runs_every_day_without_a_payload_or_a_name_in_the_log(ready, caplog):
    (daily,) = (item for item in all_periodic() if item.code == "med_patients.import_forget_names")
    assert daily.per_organization and not daily.payload
    refused_batch(ready)
    with caplog.at_level("DEBUG"):
        forget(ready, 31, "log")
    assert "Davi Exemplo" not in caplog.text and "Bruno" not in caplog.text
    with ready.as_user(ready.a.admin):
        (job,) = Job.objects.filter(job_type=daily.job_type)
        assert job.payload == {}
