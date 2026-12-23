from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import redirect
from django.urls import path

from applications.med_records.service_api import RecordsService
from skeleton.service_api import Forbidden, NotFound
from skeleton.service_api.search import record_recent_access
from skeleton.web.views import tenant_page

from .service_api import ExampleService


@tenant_page()
def notes(request, organization_id, **target):
    return HttpResponse("notes")


@tenant_page()
def board_view(request, organization_id, board_id):
    try:
        board = ExampleService().board(actor=request.user, board_id=board_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    if request.method == "GET":
        record_recent_access(actor=request.user, concept="med_example.board", ref=board.sysid)
    return HttpResponse(board.name)


@tenant_page()
def protocol(request, organization_id, document_id):
    """The editor of the documents ``med_example.protocol`` (#477): a draft goes on here, an issued one is replaced."""
    records = RecordsService()
    try:
        info = records.document(actor=request.user, document_id=document_id)
        if request.method == "POST":
            with transaction.atomic():
                if info.header.issued:
                    info = records.replace_document(
                        actor=request.user, document_id=document_id, idempotency_key=request.POST["idempotency_key"]
                    )
                    return redirect("med_example:protocol", organization_id, info.header.sysid)
                if not request.POST["body"].startswith("Protocolo"):  # The rule only this app knows.
                    return HttpResponse("rule", status=400)
                info = records.update_document(
                    actor=request.user,
                    document_id=document_id,
                    title=info.header.title,
                    body=request.POST["body"],
                    expected_revision=info.header.revision,
                )
                records.issue_document(
                    actor=request.user, document_id=document_id, expected_revision=info.header.revision
                )
            return redirect("med_records:document", organization_id, document_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    return HttpResponse("protocol")


app_name = "med_example"
urlpatterns = [
    path("", notes, name="notes_home"),
    path("settings/", notes, name="settings"),
    path("boards/<uuid:board_id>/", board_view, name="board"),
    path("patients/<uuid:patient_id>/", notes, name="notes"),
    path("appointments/<uuid:appointment_id>/", notes, name="look"),
    path("patients/<uuid:patient_id>/charts/<uuid:chart_id>/", notes, name="chart_look"),
    path("receipts/<uuid:receipt_id>/", notes, name="receipt_look"),
    path("documents/<uuid:document_id>/", notes, name="document_look"),
    path("documents/<uuid:document_id>/protocol/", protocol, name="protocol"),
    path("patients/<uuid:patient_id>/charts/<uuid:chart_id>/encounters/<uuid:encounter_id>/", notes, name="draft_look"),
]
