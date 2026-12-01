"""The allergy warning before issuing a document (#198): a text citing an active allergy needs an explicit confirmation.

The comparison is by whole word, without accents and case; the warning names the substance and the
severity only to the author of the draft, the refusal carries the ``sysid`` of the allergies, never
the substance, and the confirmation is kept in the document, under its seal.
"""

import pytest
from django.test import Client
from django.urls import reverse

from skeleton.service_api import Conflict, Forbidden, NotFound

from ..documents import cited_allergies, cites, folded
from ..models import ClinicalDocument
from ..service_api import RecordsService, document_extra
from .helpers import new_patient, open_chart, prepare

PRESCRIPTION = "med_records.simple_prescription"


@pytest.fixture
def ready(clinic):
    return prepare(clinic)


@pytest.fixture
def chart(ready):
    return open_chart(ready, new_patient(ready, full_name="Roberto Alergia"))


def allergy(ready, chart, substance="Dipirona", severity="severe", key="dipirona"):
    with ready.as_user(ready.a.doctor) as actor:
        return RecordsService().add_allergy(
            actor=actor,
            chart_id=chart.sysid,
            substance=substance,
            category="drug",
            reaction="Anafilaxia",
            severity=severity,
            idempotency_key=key,
        )


def prescription(ready, chart, body, key="rx"):
    with ready.as_user(ready.a.doctor) as actor:
        return RecordsService().draft_document(
            actor=actor, chart_id=chart.sysid, kind=PRESCRIPTION, body=body, idempotency_key=key
        )


def issue(ready, info, confirmed=(), user=None):
    with ready.as_user(user or ready.a.doctor) as actor:
        return RecordsService().issue_document(
            actor=actor,
            document_id=info.header.sysid,
            expected_revision=info.header.revision,
            confirmed_allergy_ids=tuple(confirmed),
        )


def alerts(ready, info, user=None):
    with ready.as_user(user or ready.a.doctor) as actor:
        return RecordsService().document_allergy_alerts(actor=actor, document_id=info.header.sysid)


def stored(ready, info):
    with ready.as_user(ready.a.doctor):
        return ClinicalDocument.objects.get(pk=info.header.sysid)


def doctor_client(ready, user=None):
    client = Client()
    client.force_login(user or ready.a.doctor)
    return client


def issue_url(ready, info, name="document_issue"):
    return reverse(f"med_records:{name}", args=(ready.org_a.pk, info.header.sysid))


# ------------------------------------------------------------------ the comparison (no database)


def test_the_comparison_ignores_accents_and_case_and_takes_whole_words():
    assert folded("Dipirôna SÓDICA") == "dipirona sodica"
    for text in ("Dipirona 500 mg", "DIPIRONA 1 g", "dipirôna, se dor", "Uso: (dipirona)."):
        assert cites(text, "Dipirona"), text
    for text in ("Dipironato 500 mg", "Metamizol", "adipirona", ""):
        assert not cites(text, "Dipirona"), text
    assert cites("Ácido   acetilsalicílico 100 mg", "acido acetilsalicilico")
    assert not cites("Ácido fólico", "Ácido acetilsalicílico")
    assert not cites("Dipirona", "  ")

    class Row:
        def __init__(self, substance):
            self.substance = substance

    rows = [Row("Penicilina"), Row("Dipirona"), Row("Látex")]
    assert [row.substance for row in cited_allergies("Dipirona e luvas de latex", rows)] == ["Dipirona", "Látex"]


# ------------------------------------------------------------------ the service


@pytest.mark.parametrize("text", ["Dipirona 500 mg", "DIPIRONA 500 mg", "dipirôna 500 mg"])
def test_a_cited_allergy_is_warned_and_refused_without_confirmation(ready, chart, text):
    found = allergy(ready, chart)
    info = prescription(ready, chart, f"Uso oral:\n{text}, 6/6 h se dor.")
    (warning,) = alerts(ready, info)
    assert (warning.sysid, warning.substance, warning.severity) == (found.sysid, "Dipirona", "severe")
    with pytest.raises(Conflict) as refused:
        issue(ready, info)
    assert refused.value.code == "allergy"
    assert str(found.sysid) in str(refused.value.detail) and "ipirona" not in str(refused.value.detail)
    # Nothing changed: the draft keeps its text and can still be issued.
    row = stored(ready, info)
    assert row.sealed_at is None and text in row.body and row.allergy_confirmations == []


def test_the_confirmation_issues_and_stays_in_the_sealed_document(ready, chart):
    found = allergy(ready, chart)
    info = prescription(ready, chart, "Dipirona 500 mg")
    issued = issue(ready, info, confirmed=(found.sysid,))
    assert issued.header.issued and issued.header.allergy_confirmed
    row = stored(ready, info)
    assert row.allergy_confirmations == [str(found.sysid)]
    assert document_extra(row)["allergy_confirmations"] == [str(found.sysid)]
    with ready.as_user(ready.a.doctor) as actor:
        assert RecordsService().verify_document(actor=actor, document_id=info.header.sysid).valid


def test_a_confirmation_of_another_allergy_does_not_cover_the_cited_one(ready, chart):
    cited = allergy(ready, chart)
    other = allergy(ready, chart, substance="Penicilina", key="penicilina")
    info = prescription(ready, chart, "Dipirona 500 mg")
    with pytest.raises(Conflict) as refused:
        issue(ready, info, confirmed=(other.sysid,))
    assert str(cited.sysid) in str(refused.value.detail) and str(other.sysid) not in str(refused.value.detail)


def test_a_resolved_allergy_and_a_longer_word_do_not_warn(ready, chart):
    found = allergy(ready, chart)
    other = prescription(ready, chart, "Dipironato 500 mg", key="other")
    assert alerts(ready, other) == ()
    with ready.as_user(ready.a.doctor) as actor:
        RecordsService().update_allergy(
            actor=actor, allergy_id=found.sysid, changes=(("status", "resolved"),), expected_revision=found.revision
        )
    info = prescription(ready, chart, "Dipirona 500 mg")
    assert alerts(ready, info) == ()
    issued = issue(ready, info)
    assert issued.header.issued and not issued.header.allergy_confirmed
    assert "allergy_confirmations" not in document_extra(stored(ready, info))


def test_only_the_author_of_the_draft_sees_the_warning(ready, chart):
    allergy(ready, chart)
    info = prescription(ready, chart, "Dipirona 500 mg")
    for user in (ready.a.reception, ready.a.finance):
        with ready.as_user(user) as actor, pytest.raises((NotFound, Forbidden)):
            RecordsService().document_allergy_alerts(actor=actor, document_id=info.header.sysid)
    with ready.as_user(ready.b.doctor, ready.org_b) as actor, pytest.raises(NotFound):
        RecordsService().document_allergy_alerts(actor=actor, document_id=info.header.sysid)
    issue(ready, info, confirmed=(alerts(ready, info)[0].sysid,))
    with ready.as_user(ready.a.doctor) as actor, pytest.raises(Conflict):
        RecordsService().document_allergy_alerts(actor=actor, document_id=info.header.sysid)


# ------------------------------------------------------------------ the pages, as the browser sends them


def test_review_shows_the_warning_and_issues_only_with_the_box(ready, chart):
    from .browser import submit

    allergy(ready, chart)
    info = prescription(ready, chart, "Dipirona 500 mg")
    client = doctor_client(ready)
    page = client.get(issue_url(ready, info))
    html = page.content.decode()
    assert page.status_code == 200 and "data-allergy-warning" in html
    assert "<strong>Dipirona</strong> · <strong>GRAVE</strong> · Anafilaxia" in html
    assert 'name="confirm_allergy"' in html and "checked" not in html.split('name="confirm_allergy"')[1][:40]
    refused = submit(client, issue_url(ready, info), "Emitir o documento")
    assert refused.status_code == 409
    assert "Marque a confirmação do aviso de alergia" in refused.content.decode()
    assert "data-allergy-warning" in refused.content.decode()
    row = stored(ready, info)
    assert row.sealed_at is None and row.body == "Dipirona 500 mg"
    issued = submit(client, issue_url(ready, info), "Emitir o documento", {"confirm_allergy": "on"})
    assert issued.status_code == 302
    row = stored(ready, info)
    assert row.sealed_at is not None and row.allergy_confirmations
    document = client.get(issue_url(ready, info, "document")).content.decode()
    assert "Emitido depois de o autor confirmar o aviso de alergia do texto." in document


def test_review_without_an_allergy_cited_has_no_warning(ready, chart):
    from .browser import submit

    allergy(ready, chart)
    info = prescription(ready, chart, "Paracetamol 750 mg")
    client = doctor_client(ready)
    assert "data-allergy-warning" not in client.get(issue_url(ready, info)).content.decode()
    assert submit(client, issue_url(ready, info), "Emitir o documento").status_code == 302


def test_who_does_not_write_the_draft_does_not_reach_the_review(ready, chart):
    allergy(ready, chart)
    info = prescription(ready, chart, "Dipirona 500 mg")
    for user in (ready.a.reception, ready.a.finance):
        assert doctor_client(ready, user).get(issue_url(ready, info)).status_code == 404
    other = doctor_client(ready, ready.b.doctor)
    url = reverse("med_records:document_issue", args=(ready.org_b.pk, info.header.sysid))
    assert other.get(url).status_code == 404
