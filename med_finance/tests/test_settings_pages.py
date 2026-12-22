"""Configurações › Financeiro (#239): caixas and the price list in the settings area, one form per page.

The routine (the desk) only links to them for who configures; each settings page answers with the
settings menu of the core (the sidebar named "Configuração") and the tabs of the app.
"""

from pathlib import Path

from ..service_api import FinanceService
from .test_views import APP_DIR, assert_safe, client_for, ready, url  # noqa: F401 - ready is a fixture

SETTINGS_MENU = 'id="org-sidebar" aria-label="Configuração"'


def main(html):
    """The page's own content: the header menus above it hold forms of the core."""
    return html.split('id="conteudo"', 1)[1]


def item_of(clinic, code="C1"):
    with clinic.as_user(clinic.a.finance) as actor:
        return next(item for item in FinanceService().price_items(actor=actor, active_only=False) if item.code == code)


def desk_of(clinic):
    with clinic.as_user(clinic.a.admin) as actor:
        (desk,) = FinanceService().managed_desks(actor=actor)
    return desk


def test_the_routine_menu_has_no_configuration():
    routine = (APP_DIR / "templates" / "med_finance" / "_nav.html").read_text(encoding="utf-8")
    assert "settings" not in routine and "price" not in routine
    assert "Preços" not in routine


def test_the_screen_leads_to_the_first_tab(ready):  # noqa: F811
    response = client_for(ready.a.admin).get(url(ready, "settings"))
    assert response.status_code == 302 and response["Location"] == url(ready, "settings_desks")


def test_every_settings_page_has_the_settings_menu_and_the_tabs(ready):  # noqa: F811
    item = item_of(ready)
    desk = desk_of(ready)
    admin, finance = client_for(ready.a.admin), client_for(ready.a.finance)
    pages = [
        (admin, url(ready, "settings_desks"), "desks"),
        (admin, url(ready, "settings_desk", desk.sysid), "desks"),
        (finance, url(ready, "settings_prices"), "prices"),
        (finance, url(ready, "settings_price_new"), "prices"),
        (finance, url(ready, "settings_price", item.sysid), "prices"),
        (finance, url(ready, "settings_price_change", item.sysid), "prices"),
        (finance, url(ready, "settings_price_deactivate", item.sysid), "prices"),
    ]
    for client, address, tab in pages:
        html = assert_safe(client.get(address))
        assert SETTINGS_MENU in html, address
        # Whoever administers is in the area of the section "Medvita" (#460, #475); the finance configures only its own.
        place = "Medvita · Financeiro e notas" if client is admin else "Configuração · Financeiro"
        assert place in html, address
        current = url(ready, f"settings_{tab}")
        assert f'href="{current}" aria-current="page"' in html, address
        # The routine tabs are never drawn on a settings page.
        assert 'aria-label="Financeiro"' not in html and url(ready, "charges") not in main(html), address
    # Who does not manage the access never sees the tab of the desks, which would refuse them.
    assert url(ready, "settings_desks") not in finance.get(url(ready, "settings_prices")).content.decode()
    assert url(ready, "settings_desks") in admin.get(url(ready, "settings_desks")).content.decode()


def test_the_desk_links_to_the_configuration_only_for_who_configures(ready):  # noqa: F811
    for user, target in (
        (ready.a.admin, url(ready, "settings_desks")),
        (ready.a.finance, url(ready, "settings_prices")),
        (ready.a.reception, None),
    ):
        html = assert_safe(client_for(user).get(url(ready, "desk")))
        assert ("Configurar o financeiro" in html) is (target is not None), user.email
        if target:
            assert f'href="{target}"' in html, user.email
        assert url(ready, "settings_price_new") not in html


def test_the_closed_desk_has_one_form_to_open_it(ready):  # noqa: F811
    html = main(assert_safe(client_for(ready.a.reception).get(url(ready, "desk"))))
    opening = html.split("Contas em aberto até hoje", 1)[0]
    assert (
        opening.count('<form method="post"') - opening.count('class="palette-form"')
    ) == 1 and 'name="opening_amount"' in opening
    assert 'name="kind"' not in html and 'name="counted_amount"' not in html


def test_a_new_item_has_its_own_page(ready):  # noqa: F811
    finance = client_for(ready.a.finance)
    listing = assert_safe(finance.get(url(ready, "settings_prices")))
    assert f'href="{url(ready, "settings_price_new")}"' in listing and "Novo item" in listing
    assert 'name="code"' not in listing  # The list draws no form.
    page = main(assert_safe(finance.get(url(ready, "settings_price_new"))))
    assert (
        page.count('<form method="post"') - page.count('class="palette-form"')
    ) == 1 and 'placeholder="curativo"' in page
    assert f'href="{url(ready, "settings_prices")}"' in page  # "Cancelar"
    saved = finance.post(
        url(ready, "settings_price_new"),
        {"code": "retorno", "description": "Retorno", "amount": "150,00", "idempotency_key": "new"},
    )
    assert saved.status_code == 302 and saved["Location"] == url(ready, "settings_prices")
    after = finance.get(saved["Location"]).content.decode()
    assert "Item incluído." in after and "Retorno" in after
    refused = finance.post(
        url(ready, "settings_price_new"),
        {"code": "avulso", "description": "Avulso", "amount": "abc", "idempotency_key": "bad"},
    )
    html = refused.content.decode()
    assert refused.status_code == 400 and 'value="avulso"' in html and 'href="#id_amount"' in html
    assert SETTINGS_MENU in html
    with ready.as_user(ready.a.finance) as actor:
        codes = [item.code for item in FinanceService().price_items(actor=actor, active_only=False)]
    assert "retorno" in codes and "avulso" not in codes


def test_changing_a_price_has_its_own_page(ready):  # noqa: F811
    item = item_of(ready)
    finance = client_for(ready.a.finance)
    page = assert_safe(finance.get(url(ready, "settings_price", item.sysid)))
    change = url(ready, "settings_price_change", item.sysid)
    assert f'href="{change}"' in page and 'name="amount"' not in page
    form = main(assert_safe(finance.get(change)))
    assert (form.count('<form method="post"') - form.count('class="palette-form"')) == 1 and 'name="valid_from"' in form
    today = ready.today()
    saved = finance.post(change, {"amount": "300,00", "valid_from": today.isoformat(), "idempotency_key": "c"})
    assert saved.status_code == 302 and saved["Location"] == url(ready, "settings_price", item.sysid)
    assert "Preço alterado para" in finance.get(saved["Location"]).content.decode()
    refused = finance.post(change, {"amount": "", "valid_from": today.isoformat(), "idempotency_key": "e"})
    assert refused.status_code == 400 and 'href="#id_amount"' in refused.content.decode()
    with ready.as_user(ready.a.reception) as actor:
        assert FinanceService().price_for(actor=actor, code="C1").amount == 30000


def test_renaming_a_desk_has_its_own_page(ready):  # noqa: F811
    desk = desk_of(ready)
    admin = client_for(ready.a.admin)
    listing = assert_safe(admin.get(url(ready, "settings_desks")))
    rename = url(ready, "settings_desk", desk.sysid)
    assert f'href="{rename}"' in listing and 'name="name"' not in listing
    page = main(assert_safe(admin.get(rename)))
    assert (
        page.count('<form method="post"') - page.count('class="palette-form"')
    ) == 1 and f'value="{desk.name}"' in page
    saved = admin.post(rename, {"name": "Caixa principal", "expected_revision": desk.revision})
    assert saved.status_code == 302 and saved["Location"] == url(ready, "settings_desks")
    after = admin.get(saved["Location"]).content.decode()
    assert "Caixa renomeado." in after and "Caixa principal" in after
    empty = admin.post(rename, {"name": "", "expected_revision": desk.revision + 1})
    assert empty.status_code == 400 and 'href="#id_name"' in empty.content.decode()
    # A stale revision changes nothing and says so on the page.
    stale = admin.post(rename, {"name": "Outro nome", "expected_revision": desk.revision})
    assert stale.status_code == 400 and "O registro mudou" in stale.content.decode()
    assert desk_of(ready).name == "Caixa principal"
    for user in (ready.a.reception, ready.a.finance, ready.a.doctor):
        client = client_for(user)
        assert client.get(rename).status_code == 404, user.email
        assert client.post(rename, {"name": "X", "expected_revision": 9}).status_code == 404, user.email
    assert (
        client_for(ready.b.admin).get(url(ready, "settings_desk", desk.sysid, organization=ready.org_b)).status_code
        == 404
    )


def test_moving_cash_and_closing_come_back_with_the_error_on_their_page(ready):  # noqa: F811
    with ready.as_user(ready.a.reception) as actor:
        session = FinanceService().open_session(actor=actor, opening_amount=0, idempotency_key="o")
    client = client_for(ready.a.reception)
    movement = url(ready, "session_movement", session.sysid)
    refused = client.post(movement, {"kind": "supply", "amount": "", "reason": "Troco", "idempotency_key": "m"})
    html = refused.content.decode()
    assert refused.status_code == 400 and 'href="#id_amount"' in html and "Registrar movimento" in html
    saved = client.post(movement, {"kind": "supply", "amount": "10,00", "reason": "Troco", "idempotency_key": "s"})
    assert saved.status_code == 302 and saved["Location"] == url(ready, "desk")
    closing = url(ready, "session_close", session.sysid)
    refused = client.post(closing, {"counted_amount": "", "revision": session.revision})
    html = refused.content.decode()
    assert refused.status_code == 400 and 'class="card mb-6 desk-close"' in html and 'href="#id_counted_amount"' in html
    # A closed session's pages lead to the session, which says so.
    with ready.as_user(ready.a.reception) as actor:
        current = FinanceService().current_session(actor=actor)
        FinanceService().close_session(
            actor=actor, session_id=session.sysid, counted_amount=1000, expected_revision=current.revision
        )
    for address in (movement, closing):
        response = client.get(address)
        assert response.status_code == 302 and response["Location"] == url(ready, "session", session.sysid)


def test_the_app_keeps_no_page_of_the_old_routes():
    names = Path(APP_DIR / "urls.py").read_text(encoding="utf-8")
    for old in ('name="prices"', 'name="price"', 'name="desks"', "screen_desks", "screen_prices"):
        assert old not in names, old
