"""The Medvita landing page of the instance, shipped with the app (#452): valid for the core and safe to sell from."""

import json
import re
from html import unescape
from pathlib import Path

import pytest

from skeleton.testing.appearance import assert_app_landing_pages_valid, landing_offer, render_app_landing_page

APP_DIR = Path(__file__).resolve().parents[1]
LANDING = APP_DIR / "landings" / "medvita"
START = "/organizations/new/start/"
CORE = landing_offer("core", "Medvita Core", amount=11111, members=5)
BUSINESS = landing_offer("business", "Medvita Business", amount=22222)
NUTRI = landing_offer("nutri", "Nutri", addon=True, amount=3333)


def _page(*offers, signup=True, **values):
    """The page as the core draws it, with the packages of the catalog given here."""
    return render_app_landing_page(
        "med_patients", "medvita", values=values, offers=offers, signup=signup, product_name="Medvita"
    )


def _links(html):
    return {unescape(link) for link in re.findall(r'<a [^>]*href="([^"]*)"', html)}


def test_the_core_accepts_the_landing_page():
    """Format, core range and the ``<app_id>.landing.<slug>`` id (E078)."""
    assert_app_landing_pages_valid("med_patients")


def test_manifest_and_landing_page_agree():
    manifest = json.loads((APP_DIR / "manifest.json").read_text(encoding="utf-8"))
    landing = json.loads((LANDING / "landing.json").read_text(encoding="utf-8"))
    assert manifest["runtime"]["landing_pages"] == [{"path": "landings/medvita", "slug": "medvita"}]
    assert landing["id"] == f"{manifest['app_id']}.landing.medvita"
    assert landing["version"] == manifest["version"]  # The release automation writes both.
    assert landing["compatibility"] == {"skeleton": manifest["compatibility"]["skeleton"]}
    assert landing["publisher"] == manifest["publisher"]
    assert landing["scopes"] == ["platform"]  # It sells Medvita: never the page of a clinic.


def test_the_logo_is_the_one_of_the_theme():
    theme = APP_DIR / "themes" / "medvita" / "images" / "logo-dark.svg"
    assert (LANDING / "img" / "logo-dark.svg").read_bytes() == theme.read_bytes()


def test_core_and_business_are_contracted_with_and_without_nutri():
    links = _links(_page(CORE, BUSINESS, NUTRI))
    for code in ("core", "business"):
        assert f"{START}?bundle={code}" in links
        assert f"{START}?bundle={code}&addons=nutri" in links


def test_the_price_comes_from_the_catalog():
    html = _page(CORE, BUSINESS, NUTRI)
    for amount in ("111,11", "222,22", "33,33"):
        assert amount in html
    without = _page(
        landing_offer("core", "Medvita Core"),
        landing_offer("business", "Medvita Business"),
        landing_offer("nutri", "Nutri", addon=True),
    )
    plans = without[without.index('id="planos"') : without.index('class="faq"')]
    assert "R$" not in plans and "por mês" not in plans and not re.search(r"\d,\d\d", plans)
    assert f"{START}?bundle=core" in _links(without)


def test_without_the_addon_nobody_is_offered_nutri():
    html = _page(CORE, BUSINESS)
    assert not [link for link in _links(html) if "addons=" in link]
    assert "data-nutri-switch" not in html


def test_without_the_packages_the_signup_is_still_one_click_away():
    links = _links(_page())
    assert START in links and not [link for link in links if "bundle=" in link]


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({"whatsapp": "+55 11 90000-0000"}, "https://wa.me/5511900000000"),
        ({"email": "contato@example.org"}, "mailto:contato@example.org"),
        ({}, "/accounts/login/"),
    ],
)
def test_with_the_signup_closed_the_buttons_lead_to_the_contact_or_the_login(values, expected):
    html = _page(CORE, BUSINESS, NUTRI, signup=False, **values)
    links = _links(html)
    assert expected in links and "/accounts/login/" in links
    assert not [link for link in links if link.startswith(START)]
    assert "Contratar o" not in html


def test_every_inner_link_has_a_target():
    html = _page(CORE, BUSINESS, NUTRI)
    ids = set(re.findall(r'\bid="([^"]+)"', html))
    assert {link[1:] for link in _links(html) if link.startswith("#")} <= ids


def _tokens(block):
    return dict(re.findall(r"--([a-z-]+):\s*(#[0-9a-f]{6})\s*;", block))


def _contrast(first, second):
    def luminance(colour):
        channels = [int(colour[index : index + 2], 16) / 255 for index in (1, 3, 5)]
        linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def test_text_passes_aa_in_light_and_dark(subtests):
    css = (LANDING / "css" / "medvita.css").read_text(encoding="utf-8")
    light_block, rest = css.split("@media (prefers-color-scheme: dark)", 1)
    light = _tokens(light_block)
    dark = {**light, **_tokens(rest.split("\n}\n", 1)[0])}
    pairs = [
        ("ink", "ground"),
        ("soft", "ground"),
        ("soft", "card"),
        ("soft", "mist"),
        ("link", "ground"),
        ("identity", "ground"),
        ("identity", "mist"),
        ("on-teal", "teal"),
        ("on-teal-soft", "teal"),
        ("on-teal-soft", "deep"),
        ("blue-ink", "blue-mist"),
        ("done-ink", "done"),
        ("prog-ink", "prog"),
        ("warn-ink", "warn"),
        ("fail-ink", "fail"),
        ("fail-ink", "card"),
    ]
    for scheme, tokens in (("claro", light), ("escuro", dark)):
        for text, background in pairs:
            with subtests.test(scheme=scheme, text=text, background=background):
                assert _contrast(tokens[text], tokens[background]) >= 4.5
        with subtests.test(scheme=scheme, text="branco no botão"):
            assert _contrast("#ffffff", tokens["blue"]) >= 4.5


def test_what_moves_can_be_paused_and_respects_reduced_motion():
    script = (LANDING / "js" / "medvita.js").read_text(encoding="utf-8")
    assert "prefers-reduced-motion: reduce" in script and "data-board-pause" in script
    css = (LANDING / "css" / "medvita.css").read_text(encoding="utf-8")
    assert "@media (prefers-reduced-motion: reduce)" in css
