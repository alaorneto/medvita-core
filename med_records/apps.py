from django.apps import AppConfig
from django.utils.translation import gettext_lazy


class MedRecordsConfig(AppConfig):
    name = __package__
    label = "med_records"
    verbose_name = gettext_lazy("Prontuário")
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        from pathlib import Path

        from skeleton.system.app_registry import AppManifest, register_app

        register_app(AppManifest.from_json(Path(self.path) / "manifest.json", app_config=self))
        from . import registration

        registration.register_archive_tables()
        registration.register_contributions()
        registration.register_clinical_types()
        registration.register_encounters()
        registration.register_clinical_lists()
        registration.register_icd10()
        registration.register_lab_catalog()
        registration.register_lab_exams()
        registration.register_loinc_terms()
        registration.register_documents()
        registration.register_lab_orders()
        registration.register_lab_results()
        registration.register_notifications()
        registration.register_reports()
        registration.register_access_log()
        registration.register_token_scopes()
        registration.register_slots()
        from . import home, integration

        integration.register()
        home.register()
        from . import search

        search.register()
        from django.db.models.signals import post_migrate

        from .reference_data import load_after_migrate

        # #353: the ICD-10, the TUSS exams and the marker catalog come with the installation.
        post_migrate.connect(load_after_migrate, sender=self, dispatch_uid="med_records.reference_data")
