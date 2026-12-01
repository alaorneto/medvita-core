"""The finance pages pressed as a browser presses them (#212, #213, #215).

Kept outside the app package: the form submitter (med_records/tests/browser.py) belongs to the
records app's tests, which an app's own tests do not import (check E019).
"""

import pytest
from django.test import Client
from django.urls import reverse

from applications.med_finance.service_api import FinanceService
from applications.med_finance.templatetags.med_finance_format import brl
from applications.med_finance.tests.helpers import add_price, prepare
from applications.med_records.tests.browser import submit


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    add_price(clinic, "C1", 25000)
    return clinic


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def url(ready, name, *args, organization=None):
    return reverse(f"med_finance:{name}", args=((organization or ready.org_a).pk, *args))


def page(client, address):
    response = client.get(address)
    assert response.status_code == 200, response.status_code
    return response.content.decode()


def test_the_finance_changes_a_price_from_a_day_on_as_in_the_browser(ready):
    """E1: Consulta from R$ 350,00 to R$ 380,00 from today, on the item's page."""
    from django.utils import timezone

    finance = client_for(ready.a.finance)
    with ready.as_user(ready.a.finance) as actor:
        item = FinanceService().add_price_item(
            actor=actor, code="consulta", description="Consulta médica", amount=35000, idempotency_key="consulta"
        )
    listing = page(finance, url(ready, "prices"))
    assert url(ready, "price", item.sysid) in listing and "Alterar preço" in listing
    assert 'placeholder="consulta"' in listing
    html = page(finance, url(ready, "price", item.sysid))
    assert "Histórico de preços" in html and "Inclusão do item" in html
    today = timezone.localdate()
    done = submit(
        finance,
        url(ready, "price", item.sysid),
        "Alterar preço",
        {"amount": "380,00", "valid_from": today.isoformat()},
    )
    assert done.status_code == 302, done.status_code
    after = page(finance, done["Location"])
    assert brl(38000) in after and brl(35000) in after and "Preço alterado para" in after
    with ready.as_user(ready.a.reception) as actor:
        assert FinanceService().price_for(actor=actor, code="consulta").amount == 38000
    # A date before the latest vigency comes back on its field, nothing recorded.
    refused = finance.post(
        url(ready, "price", item.sysid),
        {"amount": "390,00", "valid_from": "2020-01-01", "idempotency_key": "past"},
    )
    assert refused.status_code == 400
    assert "Use uma data igual ou depois da última vigência" in refused.content.decode()
    negative = finance.post(
        url(ready, "price", item.sysid), {"amount": "-1,00", "valid_from": today.isoformat(), "idempotency_key": "n"}
    )
    assert negative.status_code == 400 and "O valor não pode ser negativo." in negative.content.decode()
    with ready.as_user(ready.a.finance) as actor:
        assert len(FinanceService().price_history(actor=actor, item_id=item.sysid)) == 2


def test_a_deactivated_item_is_reactivated_after_a_confirmation(ready):
    finance = client_for(ready.a.finance)
    with ready.as_user(ready.a.finance) as actor:
        (item,) = FinanceService().price_items(actor=actor)
        FinanceService().update_price_item(
            actor=actor, item_id=item.sysid, changes=(("is_active", False),), expected_revision=item.revision
        )
    listing = page(finance, url(ready, "prices"))
    assert url(ready, "price_reactivate", item.sysid) in listing
    asked = page(finance, url(ready, "price_reactivate", item.sysid))
    assert "Reativar o item" in asked and "volta a entrar em contas novas" in asked
    done = submit(finance, url(ready, "price_reactivate", item.sysid), "Reativar o item")
    assert done.status_code == 302
    assert "Item reativado." in finance.get(done["Location"]).content.decode()
    with ready.as_user(ready.a.reception) as actor:
        assert FinanceService().price_for(actor=actor, code="C1").amount == 25000
    # Active again: nothing left to reactivate.
    assert finance.get(url(ready, "price_reactivate", item.sysid)).status_code == 404
