"""A cash movement asks its direction: the page never takes a supply for a withdrawal (#161)."""

import re

from ..service_api import FinanceService
from .test_views import client_for, ready, url  # noqa: F401 - ready is a fixture


def test_the_direction_of_a_movement_is_never_chosen_by_omission(ready):  # noqa: F811
    client = client_for(ready.a.reception)
    with ready.as_user(ready.a.reception) as actor:
        session = FinanceService().open_session(actor=actor, opening_amount=0, idempotency_key="o")
    html = client.get(url(ready, "session_movement", session.sysid)).content.decode()
    assert re.search(r'data-group="kind"[^>]*><legend>Movimento', html)
    assert not re.search(r'name="kind" value="[a-z]+"[^>]*checked', html) and 'for=""' not in html
    refused = client.post(
        url(ready, "session_movement", session.sysid), {"amount": "10,00", "reason": "Troco", "idempotency_key": "m"}
    )
    assert refused.status_code == 400 and "Escolha suprimento ou sangria." in refused.content.decode()
