"""Submit a rendered page's form as a browser would, for the tests of the editors (#194).

The test client posts whatever dict a test writes, so it never meets the HTML: a ``required`` field of
another form inside the editor's ``<form>`` stopped every button in the browser and no test saw it.
``submit`` reads the ``<form>`` that holds the button, sends only what that form sends (its fields as
rendered, then what the test types) and refuses, as the browser does, when a ``required`` field of it
is empty and the button does not carry ``formnovalidate``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any

FIELD_TAGS = {"input", "select", "textarea"}
NOT_SENT = {"submit", "button", "reset", "image"}


class BlockedByTheBrowser(AssertionError):
    """The browser would not send the form: a required field of it is empty."""


@dataclass
class Control:
    tag: str
    attrs: dict[str, str]
    value: str = ""
    options: list[tuple[str, bool]] = field(default_factory=list)

    @property
    def name(self) -> str:
        return self.attrs.get("name", "")

    @property
    def kind(self) -> str:
        return self.attrs.get("type", "text").lower() if self.tag == "input" else self.tag

    @property
    def required(self) -> bool:
        return "required" in self.attrs and "disabled" not in self.attrs


@dataclass
class Button:
    attrs: dict[str, str]
    text: str = ""


@dataclass
class Form:
    attrs: dict[str, str]
    controls: list[Control] = field(default_factory=list)
    buttons: list[Button] = field(default_factory=list)


class _Parser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.forms: list[Form] = []
        self.current: Form | None = None
        self.control: Control | None = None
        self.button: Button | None = None
        self.option: list[Any] | None = None
        # What a <template> holds is inert, as in the browser: its fields and buttons are not the form's (#352).
        self.template = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key: value or "" for key, value in attrs}
        if tag == "template":
            self.template += 1
            return
        if self.template:
            return
        if tag == "form":
            self.current = Form(values)
            self.forms.append(self.current)
        elif self.current is None:
            return
        elif tag == "button" and values.get("type", "submit") == "submit":
            self.button = Button(values)
            self.current.buttons.append(self.button)
        elif tag == "input" and values.get("type") == "submit":
            self.current.buttons.append(Button(values, values.get("value", "")))
        elif tag in FIELD_TAGS:
            control = Control(tag, values, values.get("value", ""))
            self.current.controls.append(control)
            self.control = control if tag in ("select", "textarea") else None
        elif tag == "option" and self.control is not None:
            self.option = [values.get("value"), "selected" in values, ""]

    def handle_endtag(self, tag: str) -> None:
        if tag == "template":
            self.template = max(self.template - 1, 0)
            return
        if self.template:
            return
        if tag == "form":
            self.current = None
        elif tag == "button":
            self.button = None
        elif tag == "option" and self.option is not None and self.control is not None:
            value = self.option[0] if self.option[0] is not None else self.option[2].strip()
            self.control.options.append((value, self.option[1]))
            self.option = None
        elif tag in ("select", "textarea"):
            self.control = None

    def handle_data(self, data: str) -> None:
        if self.button is not None:
            self.button.text += data
        if self.option is not None:
            self.option[2] += data
        elif self.control is not None and self.control.tag == "textarea":
            self.control.value += data


def forms(html: str) -> list[Form]:
    parser = _Parser()
    parser.feed(html)
    return parser.forms


def _matches(button: Button, wanted: str) -> bool:
    text = " ".join(button.text.split())
    return text == wanted or text.startswith(wanted + " ") or button.attrs.get("value") == wanted


def page_forms(html: str) -> list[Form]:
    """The page's own forms: without the core's header search (#315) or its command palette, on every page."""
    header = {"header-search", "palette-form"}
    return [form for form in forms(html) if not header & set(form.attrs.get("class", "").split())]


def find(html: str, button: str) -> tuple[Form, Button]:
    """The form and the button whose visible text (or value) is ``button``; the first visible one of the page."""
    for form in page_forms(html):
        for candidate in form.buttons:
            if "aria-hidden" not in candidate.attrs and _matches(candidate, button):
                return form, candidate
    raise AssertionError(f"Nenhum botão {button!r} na página.")


def payload(html: str, button: str, typed: dict[str, Any] | None = None) -> tuple[str, dict[str, Any]]:
    """The action and the data the browser sends for ``button``, after typing ``typed`` (name → value)."""
    form, pressed = find(html, button)
    typed = dict(typed or {})
    data: dict[str, Any] = {}
    for control in form.controls:
        if not control.name or control.kind in NOT_SENT or "disabled" in control.attrs:
            continue
        if control.name in typed:
            value = typed[control.name]
        elif control.kind in ("checkbox", "radio"):
            value = (control.attrs.get("value") or "on") if "checked" in control.attrs else None
        elif control.kind == "file":
            value = None
        elif control.tag == "select":
            chosen = [value for value, selected in control.options if selected]
            value = chosen[0] if chosen else (control.options[0][0] if control.options else "")
        else:
            value = control.value
        # A required radio group asks for one of its radios, not for each of them.
        answered = control.kind == "radio" and any(
            other.name == control.name and "checked" in other.attrs for other in form.controls
        )
        if control.required and "formnovalidate" not in pressed.attrs and value in (None, "") and not answered:
            raise BlockedByTheBrowser(f"O navegador pede o campo {control.name!r} antes de enviar.")
        if value is None:
            continue
        if control.name not in data:
            data[control.name] = value
        elif control.name not in typed:
            # Every field of a name goes, as the browser sends them: the ticked boxes of a group, the
            # hidden rows of a table (#201: the ``refs`` of the results editor).
            sent = data[control.name]
            data[control.name] = [*(sent if isinstance(sent, list) else [sent]), value]
    if pressed.attrs.get("name"):
        data[pressed.attrs["name"]] = pressed.attrs.get("value", "")
    action = pressed.attrs.get("formaction") or form.attrs.get("action", "")
    return action, data


def submit(client: Any, url: str, button: str, typed: dict[str, Any] | None = None) -> Any:
    """GET ``url`` and press ``button`` as a browser would, with ``typed`` in the fields."""
    page = client.get(url)
    assert page.status_code == 200, page.status_code
    action, data = payload(page.content.decode(), button, typed)
    return client.post(action or url, data)
