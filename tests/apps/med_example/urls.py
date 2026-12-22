from django.http import Http404, HttpResponse
from django.urls import path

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


app_name = "med_example"
urlpatterns = [
    path("", notes, name="notes_home"),
    path("boards/<uuid:board_id>/", board_view, name="board"),
    path("patients/<uuid:patient_id>/", notes, name="notes"),
    path("appointments/<uuid:appointment_id>/", notes, name="look"),
    path("patients/<uuid:patient_id>/charts/<uuid:chart_id>/", notes, name="chart_look"),
    path("receipts/<uuid:receipt_id>/", notes, name="receipt_look"),
    path("documents/<uuid:document_id>/", notes, name="document_look"),
    path("patients/<uuid:patient_id>/charts/<uuid:chart_id>/encounters/<uuid:encounter_id>/", notes, name="draft_look"),
]
