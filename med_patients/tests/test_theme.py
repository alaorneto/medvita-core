"""The Medvita theme of the instance, shipped with the app (#65): valid for the core and brand-neutral CSS."""

import json
import re
from pathlib import Path

from skeleton.testing.appearance import assert_app_themes_valid

APP_DIR = Path(__file__).resolve().parents[1]
THEME = APP_DIR / "themes" / "medvita"


def test_the_core_accepts_the_theme():
    """Format, AA contrast of the brand colour, core range and the ``<app_id>.theme.<slug>`` id (E047)."""
    assert_app_themes_valid("med_patients")


def test_manifest_and_theme_agree():
    manifest = json.loads((APP_DIR / "manifest.json").read_text(encoding="utf-8"))
    theme = json.loads((THEME / "theme.json").read_text(encoding="utf-8"))
    assert manifest["runtime"]["instance_themes"] == [{"path": "themes/medvita", "slug": "medvita"}]
    assert theme["id"] == f"{manifest['app_id']}.theme.medvita"
    assert theme["version"] == manifest["version"]  # The release automation writes both.
    assert theme["compatibility"] == {"skeleton": manifest["compatibility"]["skeleton"]}
    assert theme["brand"]["product_name"] == "Medvita"


def test_the_css_leaves_the_brand_colour_to_the_core():
    """The brand tokens come from ``brand_color``; fixing them would hide a clinic's own colour."""
    css = (THEME / "theme.css").read_text(encoding="utf-8")
    declared = set(re.findall(r"(--[a-z0-9-]+)\s*:", css))
    brand = {name for name in declared if re.match(r"--color-(cobalt-|brand|fg-brand|focus)", name)}
    assert brand == set()
    assert all(name.startswith(("--color-", "--shadow-", "--mv-")) for name in declared), sorted(declared)


def _tokens(block: str) -> dict[str, str]:
    return dict(re.findall(r"(--[a-z0-9-]+):\s*(#[0-9a-fA-F]{6})\s*;", block))


def _contrast(first: str, second: str) -> float:
    def luminance(colour: str) -> float:
        channels = [int(colour[index : index + 2], 16) / 255 for index in (1, 3, 5)]
        linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def test_text_and_fills_pass_aa_in_light_and_dark():
    """The pairs the screens use pass WCAG AA in both schemes (#124): white on a danger fill, red and grey text."""
    css = THEME.joinpath("theme.css").read_text(encoding="utf-8")
    light_block, dark_block = css.split("@media (prefers-color-scheme: dark)", 1)
    light = _tokens(light_block)
    dark = {**light, **_tokens(dark_block)}
    for name, tokens in (("claro", light), ("escuro", dark)):
        card = tokens["--color-neutral-primary-soft"]
        pairs = {
            "branco sobre o botão de perigo": ("#ffffff", tokens["--color-danger"]),
            "texto de perigo no cartão": (tokens["--color-fg-danger"], card),
            "texto secundário no fundo": (tokens["--color-body-subtle"], tokens["--color-canvas"]),
            "texto de atenção no fundo de atenção": (tokens["--color-fg-warning"], tokens["--color-warning-soft"]),
        }
        for label, (text, background) in pairs.items():
            assert _contrast(text, background) >= 4.5, (name, label, text, background)


def test_the_body_uses_the_core_ibm_plex_sans():
    """The body font is the core's IBM Plex Sans (#126): the default token, no font file of its own for it."""
    manifest = json.loads(THEME.joinpath("theme.json").read_text(encoding="utf-8"))
    assert manifest["tokens"]["font"] == "default" and manifest["tokens"]["font_family"] == ""
    assert manifest["fonts"] == []  # One family (DESIGN.md): headings are IBM Plex Sans 600 too (#128).
    css = THEME.joinpath("theme.css").read_text(encoding="utf-8")
    assert "Inter" not in css and "Poppins" not in css and "--mv-font-display" not in css


def test_a_data_list_keeps_label_and_value_close():
    """The labels' column of a data list is as wide as its labels, not half the page (#143)."""
    css = THEME.joinpath("theme.css").read_text(encoding="utf-8")
    assert "grid-template-columns: fit-content(14rem) minmax(0, 1fr);" in css


def test_tabs_never_hide_one_another():
    """#149: from 1024 px the row wraps; below, it scrolls with a visible bar and fades where tabs hide."""
    css = (THEME / "theme.css").read_text(encoding="utf-8")
    assert "scrollbar-width: none" not in css and "scrollbar-width: thin" in css
    wide = css.split("@media (min-width: 64rem)", 1)[1].split("}", 2)
    assert "flex-wrap: wrap" in "".join(wide[:2])
    narrow = css.split("@media (max-width: 63.99rem)", 1)[1]
    assert "mask-image" in narrow and "animation-timeline: scroll(self inline)" in narrow
    # The scroll-linked fade is only where the browser has it: elsewhere the end alone fades.
    assert "@supports (animation-timeline: scroll())" in narrow


def test_the_identity_and_progress_tones_follow_the_design_files():
    """The five identity tokens and the fixed "Em andamento" tone, in both schemes (#318, design/medvita.figcraft).

    Identity paints avatars and icon tiles; its text passes AA on its mist. "Em andamento" never follows the brand.
    """
    css = THEME.joinpath("theme.css").read_text(encoding="utf-8")
    light_block, dark_block = css.split("@media (prefers-color-scheme: dark)", 1)
    light = _tokens(light_block)
    dark = {**light, **_tokens(dark_block)}
    assert {key: light[key] for key in light if key.startswith("--mv-identity")} == {
        "--mv-identity": "#035258",
        "--mv-identity-mist": "#e8f3f2",
        "--mv-identity-line": "#c5dedc",
        "--mv-identity-mid": "#2f8f88",
        "--mv-identity-soft": "#7fc4be",
    }
    assert (dark["--mv-identity"], dark["--mv-identity-mist"]) == ("#6cc0b9", "#0c2a2c")
    assert (light["--mv-progress-fill"], light["--mv-progress-text"]) == ("#eff6ff", "#1e40af")
    assert (dark["--mv-progress-fill"], dark["--mv-progress-text"]) == ("#0f1f3d", "#93c5fd")
    assert (light["--color-canvas"], dark["--color-canvas"]) == ("#fafbfd", "#0a0c12")
    for tokens in (light, dark):
        assert _contrast(tokens["--mv-identity"], tokens["--mv-identity-mist"]) >= 4.5
        assert _contrast(tokens["--mv-progress-text"], tokens["--mv-progress-fill"]) >= 4.5
    assert re.search(r"\.badge-brand\s*\{[^}]*var\(--mv-progress-fill\)", css)
