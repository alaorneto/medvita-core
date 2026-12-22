"""The price of a kind of appointment, typed on its page and kept by the price list (#463)."""

import re

import pytest

from applications.med_finance.service_api import FinanceService
from applications.med_finance.tests.helpers import add_price, prepare
from applications.med_scheduling import extension
from applications.med_scheduling.extension import TypePricing
from applications.med_scheduling.service_api import SchedulingService, register_type_pricing
from applications.med_scheduling.tests.test_views import client_for, url
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound, Unavailable


@pytest.fixture
def ready(clinic):
    prepare(clinic)
    # The administrator changes the practice and the prices; the reception changes the practice only.
    return clinic


def types_of(clinic, side=None):
    side = side or clinic.a
    with clinic.as_user(side.admin, side.organization) as actor:
        return {kind.name: kind for kind in SchedulingService().appointment_types(actor=actor, active_only=False)}


def items_of(clinic, side=None):
    side = side or clinic.a
    with clinic.as_user(side.finance, side.organization) as actor:
        return {item.code: item for item in FinanceService().price_items(actor=actor, active_only=False)}


def typed(name="Consulta com ultrassom", **values):
    return {
        "type-name": name,
        "type-duration_minutes": "45",
        "type-payment_kind": "private",
        "idempotency_key": "kind",
        **values,
    }


def test_the_price_typed_with_the_kind_creates_its_item_and_the_codes(ready):
    admin, new = client_for(ready.a.admin), url(ready, "settings-type-new")
    page = admin.get(new).content.decode()
    assert 'name="type-price"' in page and "Criar com este nome" in page
    for _ in range(2):  # The same post twice, as a double click sends it, creates one of each.
        response = admin.post(new, typed(**{"type-price": "1.380,50"}))
        assert response.status_code == 302, response.content.decode()
    kind = types_of(ready)["Consulta com ultrassom"]
    assert kind.code == kind.billing_code == "consulta-com-ultrassom"
    item = items_of(ready)[kind.billing_code]
    assert (item.amount, item.description, item.is_active) == (138050, "Consulta com ultrassom", True)
    listed = admin.get(url(ready, "settings-types")).content.decode()
    assert "R$\u00a01.380,50" in listed and "Falta o preço" not in listed and kind.billing_code not in listed


def test_a_kind_without_a_price_is_told_on_the_list(ready, subtests):
    admin = client_for(ready.a.admin)
    assert admin.post(url(ready, "settings-type-new"), typed("Retorno")).status_code == 302
    listed = admin.get(url(ready, "settings-types")).content.decode()
    assert "Sem preço" in listed and "Falta o preço" in listed
    with subtests.test("a courtesy is free and lacks nothing; the health plan charges the patient nothing"):
        for name, kind in (("Avaliação", "courtesy"), ("Plano", "insurance")):
            data = typed(name, **{"type-payment_kind": kind, "type-price": "abc", "idempotency_key": name})
            assert admin.post(url(ready, "settings-type-new"), data).status_code == 302
        listed = admin.get(url(ready, "settings-types")).content.decode()
        assert "Grátis" in listed and listed.count("Falta o preço") == 1
        assert set(items_of(ready)) == set()


def test_a_new_kind_never_takes_the_price_of_another_by_its_name(ready, subtests):
    add_price(ready, "consulta", 25000)
    admin, new = client_for(ready.a.admin), url(ready, "settings-type-new")
    with subtests.test("the item created keeps apart from the one of the same code"):
        assert admin.post(new, typed("Consulta", **{"type-price": "300,00"})).status_code == 302
        kind = types_of(ready)["Consulta"]
        assert kind.billing_code == "consulta-2"
        assert {code: item.amount for code, item in items_of(ready).items()} == {"consulta": 25000, "consulta-2": 30000}
    with subtests.test("an existing item is chosen by name, and keeps its price"):
        data = typed("Retorno", **{"type-price_item": "consulta", "idempotency_key": "r"})
        refused = admin.post(new, {**data, "type-price": "120,00"})
        assert refused.status_code == 400 and "Deixe o preço em branco" in refused.content.decode()
        assert admin.post(new, data).status_code == 302
        assert types_of(ready)["Retorno"].billing_code == "consulta" and items_of(ready)["consulta"].amount == 25000


def edit_data(page, **values):
    revision = re.search(r'name="revision" value="(\d+)"', page).group(1)
    price = re.search(r'name="price_revision" value="(\d+)"', page)
    return {
        "name": "Consulta",
        "duration_minutes": "30",
        "payment_kind": "private",
        "is_active": "on",
        "revision": revision,
        "price_revision": price.group(1) if price else "",
        "idempotency_key": "edit",
        **values,
    }


def test_the_price_changes_on_the_page_of_the_kind(ready, subtests):
    admin = client_for(ready.a.admin)
    admin.post(url(ready, "settings-type-new"), typed("Consulta", **{"type-price": "250,00"}))
    kind = types_of(ready)["Consulta"]
    edit = url(ready, "settings-type", kind.sysid)
    page = admin.get(edit).content.decode()
    assert 'value="250,00"' in page
    data = edit_data(page, price="280,00", price_item=kind.billing_code)
    with subtests.test("from today, with the history of the item"):
        assert admin.post(edit, data).status_code == 302
        item = items_of(ready)[kind.billing_code]
        assert item.amount == 28000 and item.valid_from == ready.today()
    with subtests.test("a page opened before another change saves over nothing"):
        response = admin.post(edit, {**data, "price": "999,00"}, follow=True)
        assert "mudou desde que a página abriu" in response.content.decode()
        assert items_of(ready)[kind.billing_code].amount == 28000
    with subtests.test("only the price moved since: the same answer"):
        page = admin.get(edit).content.decode()
        with ready.as_user(ready.a.finance) as actor:
            item = FinanceService().price_for(actor=actor, code=kind.billing_code)
            FinanceService().update_price_item(
                actor=actor, item_id=item.sysid, changes=(("amount", 31000),), expected_revision=item.revision
            )
        response = admin.post(edit, edit_data(page, price="999,00", price_item=kind.billing_code), follow=True)
        assert "mudou desde que a página abriu" in response.content.decode()
        assert items_of(ready)[kind.billing_code].amount == 31000
    with subtests.test("an emptied price asks what to do, and saves nothing"):
        page = admin.get(edit).content.decode()
        response = admin.post(edit, edit_data(page, price="", price_item=kind.billing_code))
        assert response.status_code == 400 and response.context["form"].errors["price"]
    with subtests.test("an item of its own, apart from the one it shared"):
        page = admin.get(edit).content.decode()
        assert admin.post(edit, edit_data(page, price="90,00", price_item="")).status_code == 302
        moved = types_of(ready)["Consulta"]
        assert moved.billing_code != kind.billing_code and items_of(ready)[moved.billing_code].amount == 9000
        assert items_of(ready)[kind.billing_code].amount == 31000


def test_who_does_not_write_prices_sees_them_and_changes_none(ready, subtests):
    add_price(ready, "C1", 25000)
    with ready.as_user(ready.a.admin) as actor:
        kind = SchedulingService().add_appointment_type(
            actor=actor, code="consulta", name="Consulta", billing_code="C1", idempotency_key="k"
        )
    reception = client_for(ready.a.reception)
    edit = url(ready, "settings-type", kind.sysid)
    page = reception.get(edit).content.decode()
    with subtests.test("the page shows the price without a field for it"):
        assert "R$\u00a0250,00" in page and 'name="price"' not in page
    with subtests.test("one sent along is ignored, and the kind is saved"):
        assert (
            reception.post(edit, edit_data(page, name="Consulta 30", price="1,00", price_item="C1")).status_code == 302
        )
        assert items_of(ready)["C1"].amount == 25000 and "Consulta 30" in types_of(ready)
    with subtests.test("the service refuses the write"), ready.as_user(ready.a.reception) as actor:
        prices = SchedulingService().type_prices(actor=actor)
        assert not prices.writable and [item.amount for item in prices.items] == [25000]
        with pytest.raises(Forbidden):
            SchedulingService().set_type_price(
                actor=actor,
                type_id=kind.sysid,
                amount=100,
                expected_revision=prices.items[0].revision,
                idempotency_key="x",
            )
    with subtests.test("another organization"), ready.as_user(ready.b.admin, ready.org_b) as actor:
        assert SchedulingService().type_prices(actor=actor).items == ()
        with pytest.raises(NotFound):
            SchedulingService().set_type_price(
                actor=actor, type_id=kind.sysid, amount=100, expected_revision=None, idempotency_key="x"
            )


def test_the_price_of_a_kind_by_the_service(ready, subtests):
    service = SchedulingService()
    with ready.as_user(ready.a.admin) as actor:
        kind = service.add_appointment_type(actor=actor, name="Avaliação inicial", idempotency_key="a")
        assert (kind.code, kind.billing_code) == ("avaliacao-inicial", "avaliacao-inicial")
        again = service.add_appointment_type(actor=actor, name="Avaliação inicial", idempotency_key="b")
        assert again.code == "avaliacao-inicial-2"

        def save(amount, revision, key="p"):
            return service.set_type_price(
                actor=actor, type_id=kind.sysid, amount=amount, expected_revision=revision, idempotency_key=key
            )

        for wrong in (-1, 10.5, "100", True):
            with subtests.test(amount=wrong), pytest.raises(InvalidInput):
                save(wrong, None)
        save(20000, None)
        save(20000, None)  # Said again, nothing is written.
        with pytest.raises(Conflict):
            save(21000, None, "q")  # The kind has a price by now: who did not see it does not change it.
    item = items_of(ready)["avaliacao-inicial"]
    assert item.amount == 20000 and item.valid_from is None


def test_a_price_already_dated_ahead_is_changed_only_in_the_price_list(ready):
    from datetime import timedelta

    add_price(ready, "C1", 25000)
    later = ready.today() + timedelta(days=10)
    with ready.as_user(ready.a.finance) as actor:
        item = FinanceService().price_for(actor=actor, code="C1")
        FinanceService().change_price(
            actor=actor,
            item_id=item.sysid,
            amount=30000,
            valid_from=later,
            idempotency_key="ahead",
        )
    with ready.as_user(ready.a.admin) as actor:
        kind = SchedulingService().add_appointment_type(
            actor=actor, name="Consulta", billing_code="C1", idempotency_key="k"
        )
        (price,) = SchedulingService().type_prices(actor=actor).items
        assert price.scheduled
        with pytest.raises(InvalidInput) as error:
            SchedulingService().set_type_price(
                actor=actor,
                type_id=kind.sysid,
                amount=26000,
                expected_revision=price.revision,
                idempotency_key="now",
            )
    assert "Tabela de preços" in error.value.errors["amount"][0]


def test_without_an_app_of_prices_the_pages_say_nothing_of_them(ready, monkeypatch):
    monkeypatch.setattr(extension, "TYPE_PRICING", {})
    admin = client_for(ready.a.admin)
    page = admin.get(url(ready, "settings-type-new")).content.decode()
    assert 'name="type-price"' not in page and "Nome e duração bastam" in page
    assert admin.post(url(ready, "settings-type-new"), typed("Consulta")).status_code == 302
    listed = admin.get(url(ready, "settings-types")).content.decode()
    assert "Falta o preço" not in listed and ">Preço<" not in listed
    kind = types_of(ready)["Consulta"]
    with ready.as_user(ready.a.admin) as actor:
        assert SchedulingService().type_prices(actor=actor) is None
        with pytest.raises(Unavailable):
            SchedulingService().set_type_price(
                actor=actor,
                type_id=kind.sysid,
                amount=1,
                expected_revision=None,
                idempotency_key="x",
            )


def test_a_provider_that_fails_or_refuses_leaves_the_page_standing(ready, monkeypatch):
    def broken(**_values):
        raise RuntimeError("provider")

    pricing = TypePricing(code="med_finance.price_list", read=broken, save=broken)
    monkeypatch.setattr(extension, "TYPE_PRICING", {pricing.code: pricing})
    assert client_for(ready.a.admin).get(url(ready, "settings-types")).status_code == 200


def test_the_registries_refuse_what_is_not_of_the_calling_app():
    with pytest.raises(TypeError):
        register_type_pricing("med_finance.price_list")
    with pytest.raises(ValueError, match="must look like"):
        register_type_pricing(TypePricing(code="prices", read=print, save=print))
    with pytest.raises(ValueError, match="already registered"):
        register_type_pricing(TypePricing(code="med_finance.price_list", read=print, save=print))
