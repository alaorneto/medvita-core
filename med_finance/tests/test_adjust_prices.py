"""Reajustar vários preços (#463): several items of the price list from the same day on, all or none."""

from datetime import timedelta

import pytest

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound

from ..service_api import FinanceService, PriceChangeInput
from .helpers import add_price, prepare
from .test_views import client_for, url


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    for code, amount in (("a", 25000), ("b", 12000), ("c", 38000)):
        add_price(clinic, code, amount)
    return clinic


def prices(clinic):
    with clinic.as_user(clinic.a.finance) as actor:
        return {item.code: item for item in FinanceService().price_items(actor=actor)}


def changes_of(items, **amounts):
    return tuple(PriceChangeInput(items[code].sysid, amount, items[code].revision) for code, amount in amounts.items())


def test_several_prices_change_from_the_same_day(ready, subtests):
    service, before, today = FinanceService(), prices(ready), ready.today()

    def change(actor, changes, day=today, key="k"):
        return service.change_prices(actor=actor, changes=changes, valid_from=day, idempotency_key=key)

    with subtests.test("two change and the third stays; the same key writes once"):
        with ready.as_user(ready.a.finance) as actor:
            for _ in range(2):
                saved = change(actor, changes_of(before, a=27000, b=13000))
                assert {item.code: item.amount for item in saved} == {"a": 27000, "b": 13000}
            assert len(service.price_history(actor=actor, item_id=before["a"].sysid)) == 2
        assert {code: item.amount for code, item in prices(ready).items()} == {"a": 27000, "b": 13000, "c": 38000}
    with subtests.test("one revision of before refuses them all"):
        now = prices(ready)
        stale = (*changes_of(now, c=40000), PriceChangeInput(before["a"].sysid, 1, before["a"].revision))
        with ready.as_user(ready.a.finance) as actor, pytest.raises(Conflict) as error:
            change(actor, stale, key="stale")
        assert error.value.code == "stale_revision"
    assert prices(ready)["a"].amount == 27000
    with subtests.test("a day ahead schedules, and a day before it is refused with the name of the item"):
        now = prices(ready)
        with ready.as_user(ready.a.finance) as actor:
            (item,) = change(actor, changes_of(now, c=40000), today + timedelta(days=30), "ahead")
            assert (item.amount, item.next_amount) == (38000, 40000)
            with pytest.raises(InvalidInput) as error:
                change(actor, changes_of({"c": item}, c=41000), today, "early")
        assert error.value.errors["valid_from"][0].startswith("Consulta c: ")
    with subtests.test("what is not a list of items"):
        now = prices(ready)
        with ready.as_user(ready.a.finance) as actor:
            for wrong in ((), "x", changes_of(now, a=1) * 2, changes_of(now, a=-1)):
                with pytest.raises(InvalidInput):
                    change(actor, wrong, key="wrong")
    with subtests.test("who only reads the prices; another organization"):
        items = changes_of(prices(ready), a=1)
        with ready.as_user(ready.a.reception) as actor, pytest.raises(Forbidden):
            change(actor, items, key="reader")
        with ready.as_user(ready.b.finance, ready.org_b) as actor, pytest.raises(NotFound):
            change(actor, items, key="other")
    assert prices(ready)["a"].amount == 27000


def form_data(page, **values):
    fields = page.context["form"]
    data = {"percent": "", "rounding": "500", "valid_from": str(fields["valid_from"].value()), **values}
    for row in fields.rows:
        for name in ("on", "amount", "revision"):
            value = row[name].value()
            if value not in (None, False):
                data.setdefault(row[name].html_name, "on" if value is True else str(value))
    return data


def test_the_page_calculates_shows_and_saves(ready, subtests):
    finance, page_url = client_for(ready.a.finance), url(ready, "settings_prices_adjust")
    assert page_url in finance.get(url(ready, "settings_prices")).content.decode()
    page = finance.get(page_url)
    assert page.status_code == 200 and page.content.decode().count('name="on_') == 3
    with subtests.test("calculated on the server, and nothing is saved yet"):
        calculated = finance.post(page_url, form_data(page, percent="8,5", step="calculate"))
        assert calculated.status_code == 200
        shown = {row["item"].code: row["amount"].value() for row in calculated.context["form"].rows}
        assert shown == {"a": "270,00", "b": "130,00", "c": "410,00"}
        assert prices(ready)["a"].amount == 25000
    with subtests.test("one unticked, one typed over"):
        items = prices(ready)
        data = form_data(calculated, percent="8,5", step="apply", idempotency_key="page")
        del data[f"on_{items['b'].sysid.hex}"]
        data[f"amount_{items['c'].sysid.hex}"] = "400,00"
        saved = finance.post(page_url, data)
        assert saved.status_code == 302 and saved["Location"] == url(ready, "settings_prices")
        assert {code: item.amount for code, item in prices(ready).items()} == {"a": 27000, "b": 12000, "c": 40000}
        assert "2 preços reajustados" in finance.get(saved["Location"]).content.decode()
    with subtests.test("the page of before saves over nothing"):
        data[f"amount_{items['c'].sysid.hex}"] = "1,00"
        stale = finance.post(page_url, {**data, "idempotency_key": "again"})
        assert stale.status_code == 400 and prices(ready)["c"].amount == 40000
    with subtests.test("without a percentage, without a change and without a price it says what to do"):
        fresh = finance.get(page_url)
        assert finance.post(page_url, form_data(fresh, step="calculate")).status_code == 400
        assert "Nenhum preço muda" in finance.post(page_url, form_data(fresh, step="apply")).content.decode()
        blank = {f"amount_{prices(ready)['a'].sysid.hex}": ""}
        refused = finance.post(page_url, form_data(fresh, step="apply", **blank))
        assert refused.status_code == 400 and "desmarque o item" in refused.content.decode()
    with subtests.test("who only reads the prices opens nothing"):
        reception = client_for(ready.a.reception)
        assert reception.get(page_url).status_code == 404 and reception.post(page_url, data).status_code == 404
        assert page_url not in reception.get(url(ready, "settings_prices")).content.decode()
