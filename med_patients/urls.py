from django.urls import path

from . import views

app_name = "med_patients"
urlpatterns = [
    path("", views.patient_list, name="list"),
    # The same list as the menu entry of who only consults the registry, under "Gestão" (#460).
    path("consult/", views.patient_list, name="consult"),
    path("new/", views.patient_create, name="create"),
    # #378: the search of PatientChoiceField while the person types; only POST, the term never in the URL.
    path("live/patients/", views.live_patients, name="live-patients"),
    path("setup/", views.registry_setup, name="setup"),
    path("setup/team/", views.team_setup, name="setup-team"),
    path("setup/clinic/", views.clinic_setup, name="clinic_setup"),
    # The card of Configurações → Apps (#182): the core guards this entry with apps.manage, the page it
    # leads to keeps its own authorization and the app's activation, so declaring the screen changes no page.
    path("files/<uuid:attachment_id>/", views.attachment_download, name="attachment"),
    # Configurações › Pacientes (#241, docs/interface.md): the core guards ``settings`` with apps.manage
    # (the screen of the manifest), which only leads to a tab; each tab keeps its own authorization.
    path("settings/", views.settings_view, name="settings"),
    path("settings/registry/", views.settings_registry, name="settings-registry"),
    path("settings/imports/", views.imports, name="settings-imports"),
    path("settings/imports/new/", views.import_new, name="settings-import-new"),
    path("settings/imports/model.csv", views.import_model, name="settings-import-model"),
    path("settings/imports/<uuid:batch_id>/", views.import_detail, name="settings-import"),
    path("settings/imports/<uuid:batch_id>/apply/", views.import_apply, name="settings-import-apply"),
    path("settings/imports/<uuid:batch_id>/report.csv", views.import_report, name="settings-import-report"),
    path("<uuid:patient_id>/", views.patient_summary, name="detail"),
    path("<uuid:patient_id>/registration/", views.patient_detail, name="registration"),
    path("<uuid:patient_id>/edit/", views.patient_edit, name="edit"),
    path("<uuid:patient_id>/status/", views.patient_status, name="status"),
    path("<uuid:patient_id>/guardians/", views.patient_guardians, name="guardians"),
    path("<uuid:patient_id>/guardians/new/", views.guardian_new, name="guardian-new"),
    path("<uuid:patient_id>/guardians/<uuid:row_id>/edit/", views.guardian_edit, name="guardian-edit"),
    path("<uuid:patient_id>/guardians/<uuid:row_id>/remove/", views.guardian_remove, name="guardian-remove"),
    path("<uuid:patient_id>/coverages/", views.patient_coverages, name="coverages"),
    path("<uuid:patient_id>/coverages/new/", views.coverage_new, name="coverage-new"),
    path("<uuid:patient_id>/coverages/<uuid:row_id>/edit/", views.coverage_edit, name="coverage-edit"),
    path("<uuid:patient_id>/coverages/<uuid:row_id>/remove/", views.coverage_remove, name="coverage-remove"),
    path("<uuid:patient_id>/consents/", views.patient_consents, name="consents"),
    path("<uuid:patient_id>/consents/new/", views.consent_new, name="consent-new"),
    path("<uuid:patient_id>/consents/<uuid:row_id>/revoke/", views.consent_revoke, name="consent-revoke"),
    path("<uuid:patient_id>/consents/<uuid:row_id>/term/", views.consent_term, name="consent-term"),
    path("<uuid:patient_id>/timeline/", views.patient_timeline, name="timeline"),
    path("<uuid:patient_id>/timeline/entries/", views.patient_timeline_entries, name="timeline-entries"),
    path("<uuid:patient_id>/privacy/", views.patient_privacy, name="privacy"),
    path("<uuid:patient_id>/privacy/report/", views.patient_privacy_report, name="privacy-report"),
    path("<uuid:patient_id>/privacy/restrict/", views.patient_restrict, name="restrict"),
    path("<uuid:patient_id>/privacy/anonymize/", views.patient_anonymize, name="anonymize"),
]
