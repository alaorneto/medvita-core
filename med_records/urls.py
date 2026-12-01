from django.urls import path

from . import views

app_name = "med_records"
urlpatterns = [
    path("", views.home, name="home"),
    path("setup/", views.setup_view, name="setup"),
    # The card of Configurações → Apps (#182): the core guards this entry with apps.manage, the page it
    # leads to keeps its own authorization and the app's activation, so declaring the screen changes no page.
    path("screens/archives/", views.archives_screen, name="screen_archives"),
    path("screens/labs/", views.lab_catalog_screen, name="screen_lab_catalog"),
    path("templates/", views.templates_view, name="templates"),
    path("labs/", views.lab_catalog, name="lab_catalog"),
    path("templates/<uuid:template_id>/deactivate/", views.template_deactivate, name="template_deactivate"),
    path("patients/<uuid:patient_id>/", views.patient_section, name="patient_section"),
    path("patients/<uuid:patient_id>/open/", views.chart_open, name="chart_open"),
    path("patients/<uuid:patient_id>/labs/", views.patient_labs, name="patient_labs"),
    path("charts/<uuid:chart_id>/encounters/new/", views.encounter_new, name="encounter_new"),
    path("charts/<uuid:chart_id>/documents/new/", views.document_new, name="document_new"),
    path("charts/<uuid:chart_id>/lab-orders/new/", views.lab_order_new, name="lab_order_new"),
    path("charts/<uuid:chart_id>/lab-results/new/", views.lab_results_new, name="lab_results_new"),
    path("charts/<uuid:chart_id>/lists/", views.lists_view, name="lists"),
    path("charts/<uuid:chart_id>/lists/<slug:kind>/<uuid:item_id>/end/", views.list_end, name="list_end"),
    path("charts/<uuid:chart_id>/attach/", views.chart_attach, name="chart_attach"),
    path("charts/<uuid:chart_id>/trail/", views.access_log_view, name="access_log"),
    path("charts/<uuid:chart_id>/lab-markers/<uuid:marker_id>/", views.lab_marker_chart, name="lab_marker_chart"),
    path("attachments/<uuid:attachment_id>/", views.attachment_download, name="attachment"),
    path("appointments/<uuid:appointment_id>/attend/", views.attend, name="attend"),
    path("encounters/<uuid:encounter_id>/", views.encounter_view, name="encounter"),
    path("encounters/<uuid:encounter_id>/edit/", views.encounter_edit, name="encounter_edit"),
    path("encounters/<uuid:encounter_id>/sign/", views.encounter_sign, name="encounter_sign"),
    path("encounters/<uuid:encounter_id>/discard/", views.encounter_discard, name="encounter_discard"),
    path(
        "encounters/<uuid:encounter_id>/sections/<uuid:section_id>/remove/",
        views.section_remove,
        name="section_remove",
    ),
    path(
        "encounters/<uuid:encounter_id>/consumption/<uuid:consumption_id>/remove/",
        views.consumption_remove,
        name="consumption_remove",
    ),
    path("encounters/<uuid:encounter_id>/print/", views.encounter_print, name="encounter_print"),
    path("encounters/<uuid:encounter_id>/addendum/", views.addendum, name="addendum"),
    path("documents/<uuid:document_id>/", views.document_view, name="document"),
    path("documents/<uuid:document_id>/edit/", views.document_edit, name="document_edit"),
    path("documents/<uuid:document_id>/print/", views.document_print, name="document_print"),
    path("documents/<uuid:document_id>/issue/", views.document_issue, name="document_issue"),
    path("documents/<uuid:document_id>/replace/", views.document_replace, name="document_replace"),
    path("lab-orders/<uuid:order_id>/", views.lab_order_view, name="lab_order"),
    path("lab-orders/<uuid:order_id>/edit/", views.lab_order_edit, name="lab_order_edit"),
    path("lab-orders/<uuid:order_id>/issue/", views.lab_order_issue, name="lab_order_issue"),
    path("lab-orders/<uuid:order_id>/print/", views.lab_order_print, name="lab_order_print"),
    path("lab-results/<uuid:result_set_id>/", views.lab_results_view, name="lab_results"),
    path("lab-results/<uuid:result_set_id>/edit/", views.lab_results_edit, name="lab_results_edit"),
    path("lab-results/<uuid:result_set_id>/confirm/", views.lab_results_confirm, name="lab_results_confirm"),
    path("lab-results/<uuid:result_set_id>/correct/", views.lab_results_supersede, name="lab_results_supersede"),
]
