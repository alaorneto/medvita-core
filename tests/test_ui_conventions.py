"""The interface rules of the core and of AGENTS.md, checked on the templates and CSS of the four apps (#125).

The core checks its own templates (test_ui_vocabulary, test_table_stack, test_template_dates); these
scans do the same for the suite, so a new screen cannot bring back a hand-written badge, a table
that scrolls the page sideways, a fixed date format, a red action painted neutral or a hard colour.
Each rule has a negative case below that makes it fail.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
APPS = ("med_patients", "med_scheduling", "med_records", "med_finance")
TEMPLATES = sorted(path for app in APPS for path in (ROOT / app / "templates").rglob("*.html"))
STYLESHEETS = sorted(path for app in APPS for path in (ROOT / app / "static").rglob("*.css"))

# Shapes the core components own: never written by hand in an app template.
HAND_WRITTEN = {
    "badge": re.compile(r'class="badge\b'),
    "alert": re.compile(r'class="alert\b'),
    "empty-state": re.compile(r'class="empty-state\b'),
    "error-summary": re.compile(r'class="error-summary\b'),
}
FIXED_DATE = re.compile(r"\|\s*(?:date|time)\s*:\s*[\"']")
TABLE_DIV = re.compile(r'<div class="(?P<classes>table-scroll[^"]*)"')
SCROLL_ONLY = re.compile(r"\{#\s*table-scroll only:\s*\S[^#]*#\}\s*$")
CELL = re.compile(r"<td\b[^>]*>")
DESTRUCTIVE = re.compile(
    r'class="btn btn-(?:primary|secondary|ghost)\b[^"]*"[^>]*>\s*(?:\{%\s*translate\s*")?'
    r"(?:Remover|Revogar|Excluir|Desativar|Descartar|Anular|Estornar|Encerrar|Cancelar a|Cancelar o)"
)
HEX = re.compile(r"#[0-9a-fA-F]{3,8}\b")
COMMENT = re.compile(r"/\*.*?\*/", re.S)
FORM = re.compile(r"<form\b(?P<attrs>[^>]*)>(?P<body>.*?)</form>", re.S)


def hand_written(html: str) -> list[str]:
    return [name for name, pattern in HAND_WRITTEN.items() if pattern.search(html)]


def fixed_dates(html: str) -> list[str]:
    return FIXED_DATE.findall(html)


def tables_without_stack(html: str) -> list[str]:
    """Tables that would scroll the page on a phone: neither ``table-stack`` nor a declared reason."""
    found = []
    for match in TABLE_DIV.finditer(html):
        if "table-stack" in match.group("classes").split():
            continue
        if not SCROLL_ONLY.search(html[: match.start()].rstrip()):
            found.append(match.group(0))
    return found


def cells_without_label(html: str) -> list[str]:
    """Cells of a stacked table without ``data-label`` (the label each cell shows on a phone)."""
    missing = []
    for match in TABLE_DIV.finditer(html):
        if "table-stack" not in match.group("classes").split():
            continue
        end = html.find("</table>", match.end())
        missing += [cell for cell in CELL.findall(html[match.end() : end]) if "data-label=" not in cell]
    return missing


def destructive_in_neutral(html: str) -> list[str]:
    return DESTRUCTIVE.findall(html)


def searches_in_the_address(html: str) -> list[str]:
    """Forms that would put a search term in the URL (#147): a ``q`` field in a form that is not POST."""
    return [
        match.group(0)[:80]
        for match in FORM.finditer(html)
        if 'name="q"' in match.group("body") and 'method="post"' not in match.group("attrs")
    ]


def tabs_without_app_css(html: str, app: str) -> bool:
    """A page with tabs that does not load its app's stylesheet, where a tab's icon sits by its label (#144)."""
    page = 'extends "skeleton/web/base.html"' in html
    tabs = any(mark in html for mark in ("link-tabs", "_nav.html", "_patient_header.html"))
    return page and tabs and f"static '{app}/{app}.css'" not in html


GENERIC_ACTION = re.compile(
    r'class="btn btn-[a-z-]+[^"]*"[^>]*>\s*(?:\{%[^%]*%\}\s*)*\{%\s*translate\s*"(Salvar|Incluir|Registrar|Enviar|Configurar)"\s*%\}'
)


def generic_actions(html: str) -> list[str]:
    """Buttons that do not say their result (#160): "Salvar", "Incluir", "Registrar", "Enviar", "Configurar" alone."""
    return GENERIC_ACTION.findall(html)


def browser_validation_off(html: str) -> list[str]:
    """Forms that turn the browser's validation off: the suite follows the core, which never does (#158)."""
    return [match.group(0)[:80] for match in FORM.finditer(html) if "novalidate" in match.group("attrs")]


def hard_colours(css: str) -> list[str]:
    return HEX.findall(COMMENT.sub("", css))


def relative(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


@pytest.mark.parametrize("path", TEMPLATES, ids=relative)
def test_templates_follow_the_interface_rules(path):
    html = path.read_text(encoding="utf-8")
    problems = {
        "componente escrito à mão": hand_written(html),
        "data com formato fixo (use |moment)": fixed_dates(html),
        "tabela sem table-stack nem motivo": tables_without_stack(html),
        "célula sem data-label": cells_without_label(html),
        "ação destrutiva com cor neutra": destructive_in_neutral(html),
        "busca com o termo na URL (use POST)": searches_in_the_address(html),
        "abas sem o CSS da app": tabs_without_app_css(html, relative(path).split("/")[0]),
        "formulário com novalidate (siga o núcleo)": browser_validation_off(html),
        "ação sem verbo de resultado": generic_actions(html),
    }
    assert {rule: found for rule, found in problems.items() if found} == {}


@pytest.mark.parametrize("path", STYLESHEETS, ids=relative)
def test_app_css_uses_only_tokens(path):
    assert hard_colours(path.read_text(encoding="utf-8")) == []


def test_each_rule_catches_what_it_is_for():
    assert hand_written('<span class="badge badge-warning">x</span>') == ["badge"]
    assert hand_written('<div class="alert alert-warning">') == ["alert"]
    assert hand_written('<div class="empty-state">') == ["empty-state"]
    assert hand_written('{{ "pending"|status_badge:label }}') == []
    assert fixed_dates('{{ when|date:"d/m/Y" }} {{ at|time:"H:i" }}') == ['|date:"', '|time:"']
    assert fixed_dates("{{ when|moment:'date' }}") == []
    assert tables_without_stack('<div class="table-scroll"><table></table></div>') != []
    assert tables_without_stack('{# table-scroll only: dense report #}\n<div class="table-scroll"><table>') == []
    assert tables_without_stack('{# table-scroll only: #}<div class="table-scroll"><table>') != []  # A reason is due.
    assert tables_without_stack('<div class="table-scroll table-stack"><table>') == []
    stacked = '<div class="table-scroll table-stack"><table><tr><td>x</td><td data-label="Nome">y</td></tr></table>'
    assert cells_without_label(stacked) == ["<td>"]
    assert destructive_in_neutral('<button class="btn btn-secondary">{% translate "Remover" %}</button>') != []
    assert destructive_in_neutral('<a class="btn btn-danger-outline btn-sm" href="x">Remover</a>') == []
    base = '{% extends "skeleton/web/base.html" %}'
    assert tabs_without_app_css(base + '{% include "med_x/_nav.html" %}', "med_x")
    assert not tabs_without_app_css(base + "{% static 'med_x/med_x.css' %}<nav class=\"link-tabs\">", "med_x")
    assert not tabs_without_app_css('<nav class="link-tabs">', "med_x")  # A partial: its page loads the CSS.
    assert searches_in_the_address('<form method="get"><input name="q"></form>') != []
    assert searches_in_the_address('<form class="filter-bar"><input name="q" type="search"></form>') != []
    assert searches_in_the_address('<form method="post">{% csrf_token %}<input name="q"></form>') == []
    assert browser_validation_off('<form method="post" novalidate><input></form>') != []
    assert browser_validation_off('<form method="post"><input></form>') == []
    assert generic_actions('<button class="btn btn-primary">{% translate "Salvar" %}</button>') == ["Salvar"]
    assert generic_actions('<button class="btn btn-primary">{% med_icon "x" %}{% translate "Incluir" %}</button>') != []
    assert generic_actions('<button class="btn btn-primary">{% translate "Salvar alterações" %}</button>') == []
    assert searches_in_the_address('<form method="get"><select name="status"></select></form>') == []
    assert hard_colours(".x { color: #dc2626; } /* #124 */") == ["#dc2626"]
    assert hard_colours(".x { color: var(--color-fg-danger); } /* issue #124 */") == []


# ------------------------------------------------------------------ narrow screens (#221)


def header_order(html: str) -> list[str]:
    head = html.split("<thead>", 1)[1].split("</thead>", 1)[0]
    return [
        re.sub(r"\{%\s*translate\s*\"([^\"]+)\"\s*%\}", r"\1", cell)
        for cell in re.findall(r"<th[^>]*>(.*?)</th>", head)
    ]


def css_block(css: str, selector: str) -> str:
    """The declarations of the first rule whose selector is exactly ``selector``."""
    match = re.search(re.escape(selector) + r"\s*\{(?P<body>[^}]*)\}", COMMENT.sub("", css))
    return match.group("body") if match else ""


@pytest.mark.parametrize("app", APPS)
def test_a_row_of_tabs_says_there_are_more_past_the_edge(app):
    """At 375 px the tabs of every app show a shadow where a tab is hidden, with or without the theme."""
    css = (ROOT / app / "static" / app / f"{app}.css").read_text(encoding="utf-8")
    tabs = css_block(css, ".link-tabs")
    # The covers scroll with the tabs and the shadows stay at the edges: a shadow only where a tab hides.
    assert tabs.count("no-repeat local") == 2 and tabs.count("no-repeat scroll") == 2
    assert "var(--color-canvas)" in tabs and hard_colours(tabs) == []


def test_the_column_that_matters_comes_before_the_ones_that_can_scroll():
    """At ~800 px the situation of a result and the balance of a charge are never the columns cut off."""
    results = (ROOT / "med_records/templates/med_records/_lab_results_rows.html").read_text(encoding="utf-8")
    assert header_order(results) == ["Marcador", "Resultado", "Situação", "Anterior", "Faixa de referência"]
    entry = (ROOT / "med_records/templates/med_records/lab_results_edit.html").read_text(encoding="utf-8")
    assert header_order(entry) == ["Marcador", "Valor", "Qualitativo ou observação", "Situação", "Faixa de referência"]
    charges = (ROOT / "med_finance/templates/med_finance/_charge_rows.html").read_text(encoding="utf-8")
    assert header_order(charges)[:-1] == ["Paciente", "Vencimento", "Último aviso", "Situação", "Falta pagar"]
    # The balance and "Cobrar" come last (#465): below 1280 px the last notice gives way, so neither is cut off.
    css = (ROOT / "med_finance/static/med_finance/med_finance.css").read_text(encoding="utf-8")
    assert ".charges-table th:nth-child(3), .charges-table td:nth-child(3) { display: none; }" in css
    # Each cell keeps the label it shows on a phone, in the order of the head.
    for html in (results, entry, charges):
        labels = re.findall(r'<t[dh][^>]*data-label="\{% translate "([^"]+)" %\}"', html.split("<tbody>", 1)[1])
        assert labels == [name for name in header_order(html) if "sr-only" not in name]


def test_the_closing_of_the_desk_keeps_whole_words_below_1024_px():
    # The closing is a page of its own since #239.
    desk = (ROOT / "med_finance/templates/med_finance/session_close.html").read_text(encoding="utf-8")
    assert re.search(r"<form [^>]*session_close[^>]*class=\"card mb-6 desk-close\"", desk)
    css = COMMENT.sub("", (ROOT / "med_finance/static/med_finance/med_finance.css").read_text(encoding="utf-8"))
    narrow = css.split("@media (max-width: 63.99rem) {", 1)[1].split("}", 1)[0]
    assert ".desk-close .form-grid" in narrow and "span 6 / span 6" in narrow
    assert "overflow-wrap: normal" in css_block(css, ".desk-close label, .desk-close .form-field-note")


def test_the_setup_steps_are_a_list_at_any_width():
    """At 375 px the steps of the clinic setup come one under the other, never a row that scrolls."""
    page = (ROOT / "med_patients/templates/med_patients/_setup_steps.html").read_text(encoding="utf-8")
    assert '<ol class="setup-steps' in page and "link-tabs" not in page
    css = (ROOT / "med_patients/static/med_patients/med_patients.css").read_text(encoding="utf-8")
    assert "list-style: none" in css_block(css, ".setup-steps")
    assert "flex-wrap: wrap" in css_block(css, ".setup-steps > li")


def test_nothing_new_asks_for_a_script():
    """The jump list of the day, the tabs' shadows and the orders above are markup and CSS only."""
    for path in (
        "med_scheduling/templates/med_scheduling/day.html",
        "med_finance/templates/med_finance/desk.html",
        "med_finance/templates/med_finance/session_close.html",
        "med_finance/templates/med_finance/_charge_rows.html",
        "med_records/templates/med_records/_lab_results_rows.html",
        "med_patients/templates/med_patients/list.html",
    ):
        assert "<script" not in (ROOT / path).read_text(encoding="utf-8"), path
    day = (ROOT / "med_scheduling/templates/med_scheduling/day.html").read_text(encoding="utf-8")
    assert (
        '<a href="#schedule-{{ column.schedule.sysid }}">' in day and 'id="schedule-{{ column.schedule.sysid }}"' in day
    )


# ------------------------------------------------------------------ tabs are sections, buttons are actions (#263)

NAV_TAB = re.compile(r"<a href=\"\{% url '(?P<route>[\w:-]+)'")
PRIMARY_BUTTON = re.compile(r"class=\"btn btn-primary\b[^\"]*\" href=\"\{% url '(?P<route>[\w:-]+)'")


def menu_tabs(nav: str) -> set[str]:
    """The routes a row of tabs (``_nav.html``, ``_settings*_nav.html``) leads to."""
    return set(NAV_TAB.findall(nav))


def actions_in_the_menu(html: str, tabs: set[str]) -> list[str]:
    """Routes of a page's primary buttons that are also a tab: one action offered twice (#263)."""
    return sorted({route for route in PRIMARY_BUTTON.findall(html) if route in tabs})


def test_a_menu_never_repeats_the_action_of_a_button():
    """A tab leads to a section of the work (a list, a board); what a button does is never a tab too.

    "Marcar consulta" is the action of the Dia and the Recepção, so the agenda's menu has no "Marcar".
    """
    navs = sorted(path for app in APPS for path in (ROOT / app / "templates").rglob("_*nav.html"))
    assert navs
    tabs = set().union(*(menu_tabs(path.read_text(encoding="utf-8")) for path in navs))
    assert "med_scheduling:day" in tabs and "med_finance:charges" in tabs
    problems = {
        relative(path): found
        for path in TEMPLATES
        if (found := actions_in_the_menu(path.read_text(encoding="utf-8"), tabs))
    }
    assert problems == {}
    button = '<a class="btn btn-primary" href="{% url \'med_x:book\' organization_id %}">Marcar consulta</a>'
    assert actions_in_the_menu(button, {"med_x:book"}) == ["med_x:book"]
    assert actions_in_the_menu(button.replace("btn-primary", "btn-secondary"), {"med_x:book"}) == []
    assert actions_in_the_menu(button, {"med_x:day"}) == []


CONFIG_BASES = re.compile(
    r'extends "med_[a-z_]+/(setup_step|settings_page|patients_settings_page|settings_schedule|settings_base)\.html"'
)


def test_config_screens_use_the_full_width_of_the_grid():
    """Every screen uses the full width of the grid (DESIGN.md, Layout): no config card is capped (#282)."""
    config = [path for path in TEMPLATES if CONFIG_BASES.search(path.read_text(encoding="utf-8"))]
    assert config
    capped = [relative(path) for path in config if re.search(r'class="card max-w-', path.read_text(encoding="utf-8"))]
    assert capped == []
