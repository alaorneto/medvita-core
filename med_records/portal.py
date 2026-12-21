"""The issued clinical documents of the portal (#424): which ones the external person reads, and the reader.

The patients are the ones the portal app links to the person with the scope ``documents``
(``PatientService.portal_patients``); a document is handed over only when it is issued (sealed)
and no issued document replaces it. The core asks ``reads_document`` again for every download
(``DocumentPolicy.external_reader``), so a link revoked, a scope removed or a document replaced
closes the download on the next request.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from .models import ClinicalDocument

PORTAL_SCOPE = "documents"


def portal_patient_ids(user: Any) -> frozenset[UUID]:
    """The patients the person reads the documents of; once per request."""
    from applications.med_patients.service_api import PatientService
    from skeleton.service_api import request_memo

    def load() -> frozenset[UUID]:
        return frozenset(item.sysid for item in PatientService().portal_patients(actor=user, scope=PORTAL_SCOPE))

    return request_memo("med_records.portal_patients", getattr(user, "pk", None), load)


def live_documents(patients: frozenset[UUID]) -> Any:
    """The issued documents of these patients that no issued document replaces."""
    replaced = ClinicalDocument.objects.filter(replaces__isnull=False, sealed_at__isnull=False).values("replaces_id")
    return ClinicalDocument.objects.filter(patient_id__in=patients, sealed_at__isnull=False).exclude(pk__in=replaced)


def reads_document(record: Any, user: Any) -> bool:
    """``DocumentPolicy.external_reader`` of the clinical documents: the live document of a linked patient."""
    from skeleton.service_api import Forbidden, NotFound

    try:
        patients = portal_patient_ids(user)
    except (Forbidden, NotFound):
        return False
    return record.patient_id in patients and live_documents(patients).filter(pk=record.pk).exists()
