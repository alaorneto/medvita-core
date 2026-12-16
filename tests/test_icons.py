"""One icon per concept and one concept per icon, across the suite and the core (#144)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APPS = ("med_patients", "med_scheduling", "med_records", "med_finance")
TEMPLATES = sorted(path for app in APPS for path in (ROOT / app / "templates").rglob("*.html"))
CONCEPT_TAG = re.compile(r'\{%\s*med_icon\s+"([^"]+)"')
ACTION_TAG = re.compile(r'\{%\s*med_action_icon\s+"([^"]+)"')


def suite():
    from applications.med_patients.templatetags import med_icons

    return med_icons


def core_icons():
    from skeleton.web.icons import ACTION_ICONS, CONCEPT_ICONS

    return CONCEPT_ICONS, ACTION_ICONS


def one_to_one(mapping: dict[str, str]) -> list[str]:
    seen: dict[str, str] = {}
    shared = []
    for concept, icon in mapping.items():
        if icon in seen:
            shared.append(f"{seen[icon]} and {concept} share {icon}")
        seen[icon] = concept
    return shared


def unknown_in_templates(html: str, concepts, actions) -> list[str]:
    return [name for name in CONCEPT_TAG.findall(html) if name not in concepts] + [
        name for name in ACTION_TAG.findall(html) if name not in actions
    ]


def test_each_suite_concept_has_its_own_icon():
    assert one_to_one(suite().MED_CONCEPT_ICONS) == []


def test_the_suite_never_redraws_a_core_concept_or_icon():
    core_concepts, core_actions = core_icons()
    icons = suite()
    assert set(icons.MED_CONCEPT_ICONS) & set(core_concepts) == set()
    core_drawn = set(core_concepts.values()) | set(core_actions)
    assert set(icons.MED_CONCEPT_ICONS.values()) & core_drawn == set()
    assert icons.MED_ACTION_ICONS & core_drawn == set()
    assert set(icons.MED_CONCEPT_ICONS.values()) & icons.MED_ACTION_ICONS == set()
    # The core action icons the suite draws by name are the core's own.
    assert icons.CORE_ACTION_ICONS <= set(core_actions)


def known():
    core_concepts, _core_actions = core_icons()
    icons = suite()
    return set(icons.MED_CONCEPT_ICONS) | set(core_concepts), icons.MED_ACTION_ICONS | icons.CORE_ACTION_ICONS


def test_every_icon_has_its_shapes_and_no_shape_is_unused():
    icons = suite()
    used = set(icons.MED_CONCEPT_ICONS.values()) | icons.MED_ACTION_ICONS
    assert used == set(icons.ICON_SHAPES)
    assert all(icons.icon_markup(name).startswith("<svg aria-hidden") for name in used)
    assert icons.icon_markup("no-such-icon") == ""


def test_templates_name_concepts_the_map_knows():
    concepts, actions = known()
    problems = {}
    for path in TEMPLATES:
        found = unknown_in_templates(path.read_text(encoding="utf-8"), concepts, actions)
        if found:
            problems[path.relative_to(ROOT).as_posix()] = found
    assert problems == {}


def test_each_rule_catches_what_it_is_for():
    assert one_to_one({"a": "x", "b": "x"}) == ["a and b share x"]
    # A template that writes the icon instead of the concept is refused.
    assert unknown_in_templates('{% med_icon "stethoscope" %}', {"professional": "stethoscope"}, set()) == [
        "stethoscope"
    ]
    assert unknown_in_templates('{% med_action_icon "trash" %}', {}, {"download"}) == ["trash"]
    assert unknown_in_templates('{% med_icon "professional" class="size-4" %}', {"professional": "x"}, set()) == []


EMPTY_ROW = re.compile(r'\{%\s*include\s+"skeleton/web/components/empty-row\.html"\s+with\b(.*?)%\}', re.S)
EMPTY_ROW_ICON = re.compile(r'\bicon="([a-z_]+)"\|concept_icon app_icon_markup="\1"\|med_icon_shapes(?=\s|$)')


def empty_rows_off_form(html: str, concepts) -> list[str]:
    """The core's empty rows that do not name one known concept in the suite's form (core#1212)."""
    problems = []
    for match in EMPTY_ROW.finditer(html):
        icon = EMPTY_ROW_ICON.search(match.group(1))
        if icon is None:
            problems.append(re.sub(r"\s+", " ", match.group(1)).strip()[:80])
        elif icon.group(1) not in concepts:
            problems.append(icon.group(1))
    return problems


def test_every_empty_row_draws_the_icon_of_a_known_concept():
    """The core's empty row draws only core icons; a suite concept goes as its geometry (``med_icon_shapes``)."""
    concepts, _actions = known()
    problems = {}
    for path in TEMPLATES:
        found = empty_rows_off_form(path.read_text(encoding="utf-8"), concepts)
        if found:
            problems[path.relative_to(ROOT).as_posix()] = found
    assert problems == {}


def test_the_empty_row_form_catches_what_it_is_for(skeleton_db):
    from django.template import Context, Template

    form = '{% include "skeleton/web/components/empty-row.html" with colspan=2 message="m" icon="X"|concept_icon app_icon_markup="X"|med_icon_shapes %}'
    assert empty_rows_off_form(form.replace("X", "patient"), {"patient"}) == []
    assert empty_rows_off_form(form.replace("X", "nothing"), {"patient"}) == ["nothing"]
    assert empty_rows_off_form(
        form.replace("X", "patient").replace(' app_icon_markup="patient"|med_icon_shapes', ""), {"patient"}
    )
    icons = suite()
    for concept, expected in (("patient", icons.ICON_SHAPES[icons.MED_CONCEPT_ICONS["patient"]]), ("audit", "")):
        assert icons.med_icon_shapes(concept) == expected
        html = Template("{% load skeleton_format med_icons %}" + form.replace("X", concept)).render(Context())
        assert "<svg" in html and (expected in html if expected else "<path" in html)


BUTTON = re.compile(r"<(a|button)\b([^>]*)>(.*?)</\1>", re.S)
NAV_ROW = re.compile(r'<nav class="(?:link-tabs|day-nav)[^"]*"[^>]*>(.*?)</nav>', re.S)
NAV_LINK = re.compile(r"<a\b[^>]*>(.*?)</a>", re.S)
DRAWS_ICON = re.compile(r"\{%\s*med_(?:action_)?icon\s|icon\.html|<svg")


def without_icon(html: str) -> list[str]:
    """The buttons (`.btn`) and the links of tab and day-nav rows that draw no icon before their words."""
    missing = []
    for match in BUTTON.finditer(html):
        classes = re.search(r'class="([^"]*)"', match.group(2))
        names = classes.group(1).split() if classes else []
        if "sr-only" in names or not any(name in {"btn", "nav-link"} or name.startswith("btn-") for name in names):
            continue
        if not DRAWS_ICON.search(match.group(3)):
            missing.append(re.sub(r"\s+", " ", match.group(3)).strip()[:60])
    for row in NAV_ROW.finditer(html):
        missing += [body.strip()[:60] for body in NAV_LINK.findall(row.group(1)) if not DRAWS_ICON.search(body)]
    return missing


def test_every_button_and_tab_draws_an_icon():
    """#277: a button, a tab and a day-nav link show the icon of their concept or action before the words."""
    problems = {}
    for path in TEMPLATES:
        found = without_icon(path.read_text(encoding="utf-8"))
        if found:
            problems[path.relative_to(ROOT).as_posix()] = found
    assert problems == {}


def test_the_icon_rule_catches_a_bare_button():
    assert without_icon('<a class="btn btn-secondary" href="#">{% translate "Cancelar" %}</a>') != []
    assert without_icon('<button type="submit" class="btn">Salvar</button>') != []
    assert without_icon('<nav class="link-tabs"><a href="#">Faixas</a></nav>') != []
    assert without_icon('<nav class="day-nav mb-4"><a href="#">Hoje</a></nav>') != []
    assert without_icon('<a class="btn" href="#">{% med_action_icon "close" "size-4" %}Cancelar</a>') == []
    assert without_icon('<button class="sr-only" tabindex="-1">Salvar</button>') == []
    assert without_icon('<a class="cell-primary" href="#">P000001</a>') == []


def test_icons_held_in_data_name_known_concepts(skeleton_db):
    """Tabs, panels and appointment buttons carry a concept; the views' own maps too.

    The slot contributions have no icon: the suite gives one by page code (#175, #177), and the
    deprecated registries add the icon of their DTO to the same maps (#178).
    """
    from applications.med_patients.slots import CONTRIBUTION_ICONS, TABS, icon_of
    from applications.med_scheduling import views as scheduling_views
    from applications.med_scheduling.interface_slots import ACTION_ICONS
    from skeleton.service_api.inspection import app_slots

    concepts, actions = known()
    held = {f"tab or panel {code}": icon for code, icon in CONTRIBUTION_ICONS.items()}
    held |= {f"action {code}": icon for code, icon in ACTION_ICONS.items()}
    held |= {f"schedule tab {code}": icon for code, icon in scheduling_views.SCHEDULE_TAB_ICONS.items()}
    assert {name: icon for name, icon in held.items() if icon and icon not in concepts} == {}
    for name, (concept, action) in scheduling_views.TRANSITION_ICONS.items():
        assert bool(concept) != bool(action), name
        assert concept in concepts or action in actions, name
    suite = ("med_patients", "med_scheduling", "med_records", "med_finance")
    tabs = [item for found in app_slots().values() for item in found.contributions if item.slot == TABS]
    assert all(icon_of(item) for item in tabs if item.owner_app in suite)


MENU_CONCEPTS = {
    "med_patients": "patient",
    "med_scheduling": "schedule",
    "med_records": "chart",
    "med_finance": "cash_desk",
}
SVG_INNER = re.compile(r"\A<svg [^>]*>(.*)</svg>\n?\Z", re.S)


def test_each_app_menu_draws_the_icon_of_its_concept():
    """The core's menu draws the app's own SVG (#842 of the core); it is the concept's icon (#144)."""
    import json

    icons = suite()
    drawn = {}
    for app in MENU_CONCEPTS:
        manifest = json.loads((ROOT / app / "manifest.json").read_text(encoding="utf-8"))
        for entry in manifest["runtime"]["navigation"]:
            assert "icon" not in entry, app
            inner = SVG_INNER.match((ROOT / app / entry["icon_svg"]).read_text(encoding="utf-8"))
            drawn[app] = inner.group(1) if inner else ""
    assert drawn == {app: icons.ICON_SHAPES[icons.MED_CONCEPT_ICONS[c]] for app, c in MENU_CONCEPTS.items()}


def test_the_core_draws_every_menu_icon(skeleton_db):
    """skeleton.E051 names a menu icon the core refuses (not its stroke format, or another's icon)."""
    from django.core.checks import run_checks

    assert [message.msg for message in run_checks() if message.id == "skeleton.E051"] == []


def test_one_tag_draws_suite_and_core_icons(skeleton_db):
    icons = suite()
    assert icons.med_icon("encounter", "size-4").startswith('<svg aria-hidden="true"')
    assert 'class="size-4"' in icons.med_icon("privacy", "size-4")
    assert "<path" in icons.med_action_icon("trash") and "<path" in icons.med_icon("documents")
    assert icons.med_icon("no-such-concept") == "" and icons.med_icon("") == ""
    assert icons.med_action_icon("cog") == ""  # A core icon outside CORE_ACTION_ICONS is refused.
