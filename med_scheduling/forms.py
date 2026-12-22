"""Forms of the scheduling pages: format only. The rules live in SchedulingService."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any
from uuid import UUID

from django import forms
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from applications.med_patients.service_api import MoneyField, PatientChoiceField, UnitInput
from skeleton.web.form_widgets import show_when
from skeleton.web.markdown_widget import MarkdownTextarea

from .models import (
    REGIONAL_COUNCILS,
    Appointment,
    Modality,
    Mode,
    PaymentKind,
    Professional,
    Room,
    ScheduleBlock,
    WaitlistEntry,
)
from .slots import collide

# The formatting of the reception's note (#375): emphasis and lists, the same list the appointment page renders
# (`|markdown:"emphasis,lists"`).
NOTE_FEATURES = ("emphasis", "lists")

# The time zones of Brazil the practice chooses from (#138), as the IANA database names them; the form refuses any
# other. Each label says where it holds and its offset from UTC.
TIMEZONES = (
    ("America/Sao_Paulo", _("Horário de Brasília: Sul, Sudeste, Goiás e Distrito Federal (UTC−3)")),
    ("America/Bahia", _("Bahia (UTC−3)")),
    ("America/Fortaleza", _("Ceará, Maranhão, Piauí, Rio Grande do Norte e Paraíba (UTC−3)")),
    ("America/Recife", _("Pernambuco (UTC−3)")),
    ("America/Maceio", _("Alagoas e Sergipe (UTC−3)")),
    ("America/Araguaina", _("Tocantins (UTC−3)")),
    ("America/Belem", _("Amapá e leste do Pará (UTC−3)")),
    ("America/Santarem", _("Oeste do Pará (UTC−3)")),
    ("America/Noronha", _("Fernando de Noronha (UTC−2)")),
    ("America/Cuiaba", _("Mato Grosso (UTC−4)")),
    ("America/Campo_Grande", _("Mato Grosso do Sul (UTC−4)")),
    ("America/Porto_Velho", _("Rondônia (UTC−4)")),
    ("America/Boa_Vista", _("Roraima (UTC−4)")),
    ("America/Manaus", _("Amazonas (UTC−4)")),
    ("America/Eirunepe", _("Oeste do Amazonas (UTC−5)")),
    ("America/Rio_Branco", _("Acre (UTC−5)")),
)
# The 27 units of the federation by name, with the code the service stores (validators.STATES).
STATE_NAMES = {
    "AC": "Acre",
    "AL": "Alagoas",
    "AP": "Amapá",
    "AM": "Amazonas",
    "BA": "Bahia",
    "CE": "Ceará",
    "DF": "Distrito Federal",
    "ES": "Espírito Santo",
    "GO": "Goiás",
    "MA": "Maranhão",
    "MT": "Mato Grosso",
    "MS": "Mato Grosso do Sul",
    "MG": "Minas Gerais",
    "PA": "Pará",
    "PB": "Paraíba",
    "PR": "Paraná",
    "PE": "Pernambuco",
    "PI": "Piauí",
    "RJ": "Rio de Janeiro",
    "RN": "Rio Grande do Norte",
    "RS": "Rio Grande do Sul",
    "RO": "Rondônia",
    "RR": "Roraima",
    "SC": "Santa Catarina",
    "SP": "São Paulo",
    "SE": "Sergipe",
    "TO": "Tocantins",
}


def _plain(text: str) -> str:
    """The text without accents, to put names in the order of the alphabet ("Pará" before "Paraíba")."""
    return "".join(char for char in unicodedata.normalize("NFKD", text) if not unicodedata.combining(char))


STATE_CHOICES = tuple(
    (code, f"{name} ({code})") for code, name in sorted(STATE_NAMES.items(), key=lambda item: _plain(item[1]))
)


def state_field(label: str) -> forms.ChoiceField:
    """A UF chosen from the 27 (#138); optional, and anything else is refused."""
    return forms.ChoiceField(label=label, choices=(("", "—"), *STATE_CHOICES), required=False)


def timezone_field(**options: Any) -> forms.ChoiceField:
    """The practice's time zone, one of Brazil's (#138); anything else is refused."""
    return forms.ChoiceField(
        label=_("Fuso horário"),
        choices=(("", _("Escolha o fuso horário")), *TIMEZONES),
        help_text=_("As horas da agenda, das consultas e dos bloqueios são as deste fuso."),
        **options,
    )


WEEKDAYS = (
    (0, _("Segunda")),
    (1, _("Terça")),
    (2, _("Quarta")),
    (3, _("Quinta")),
    (4, _("Sexta")),
    (5, _("Sábado")),
    (6, _("Domingo")),
)


def payment_label(kind: str) -> str:
    """The pt-BR name of a way of paying ("Particular", "Convênio", "Cortesia")."""
    return str(dict(PaymentKind.choices).get(kind, kind))


def status_label(status: str) -> str:
    """The pt-BR name of a state of an appointment ("Agendada", "Confirmada"...)."""
    return str(dict(Appointment.Status.choices).get(status, status))


def _date() -> forms.DateInput:
    return forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


def _time() -> forms.TimeInput:
    return forms.TimeInput(attrs={"type": "time"}, format="%H:%M")


class Radios(forms.RadioSelect):
    """Radios whose field has an id to link to: the one of the first radio (the error summary uses it, #161)."""

    def id_for_label(self, id_, index=None):
        return super().id_for_label(id_, "0" if index is None else index)


class Boxes(forms.CheckboxSelectMultiple):
    """Checkboxes whose field has an id to link to: the one of the first box (the error summary uses it)."""

    def id_for_label(self, id_, index=None):
        return super().id_for_label(id_, "0" if index is None else index)


def _empty_line(form: forms.Form, names: tuple[str, ...]) -> bool:
    """Whether a line of periods came with nothing typed and no error, so the script may fold it away (#156).

    A mode left at "hora marcada" is not typed: every line sends it.
    """
    for name in names:
        if form.errors.get(name):
            return False
        value = form[name].value()
        if name.startswith("mode_"):
            if value not in (None, "", Mode.BOOKED.value):
                return False
        elif value not in (None, "", [], ()):
            return False
    return True


class BookForm(forms.Form):
    """Schedule, kind, day and duration; the kinds offered are the ones the chosen schedule takes.

    ``suggested_duration`` carries the duration the page suggested, so the page tells a duration
    somebody typed from a suggestion nobody touched (which follows the kind when the kind changes).
    ``slot`` is the one choice of the page: a free time, or a walk-in period (``walk_in_value``).
    """

    WALK_IN_PREFIX = "walk_in:"

    schedule = forms.ChoiceField(label=_("Agenda"))
    appointment_type = forms.ChoiceField(
        label=_("Tipo de atendimento"),
        error_messages={"invalid_choice": _("Esta agenda não atende este tipo de atendimento. Escolha outro.")},
    )
    day = forms.DateField(label=_("A partir de"), widget=_date())
    # The data-* names are the hooks of the optional script, which does on the page what the
    # "Atualizar horários" button does on the server: an untouched duration follows the kind.
    duration = forms.IntegerField(
        label=_("Duração"),
        min_value=5,
        max_value=480,
        required=False,
        widget=UnitInput(unit="min", minimum=5, maximum=480, example="30", attrs={"data-duration": "typed"}),
        help_text=_("Sugerida pelo tipo de atendimento nesta agenda. Altere se esta consulta precisar de outro tempo."),
    )
    suggested_duration = forms.IntegerField(
        required=False, widget=forms.HiddenInput(attrs={"data-duration": "suggested"})
    )
    slot = forms.CharField(label=_("Horário"), required=False, widget=forms.HiddenInput)
    # data-fit-in-toggle: the optional script shows the time of the fit-in only while this is ticked.
    fit_in = forms.BooleanField(
        label=_("Encaixar fora da grade"),
        required=False,
        widget=forms.CheckboxInput(attrs={"data-fit-in-toggle": ""}),
        help_text=_("Ao ligar, você escolhe a hora. A consulta fica marcada como encaixe."),
    )
    fit_in_time = forms.TimeField(
        label=_("Hora do encaixe"),
        required=False,
        widget=_time(),
        help_text=_("Em branco, o encaixe entra no período de ordem de chegada escolhido acima."),
    )
    arrived = forms.BooleanField(label=_("O paciente já está aqui: registrar a chegada agora"), required=False)
    priority = forms.BooleanField(
        label=_("Atendimento prioritário (Lei 10.048)"),
        required=False,
        help_text=_(
            "Põe o paciente à frente na fila da ordem de chegada. A marca aparece só na fila e na página da consulta."
        ),
    )
    # Not shown: the appointment is paid for as its kind says. Kept for whoever posts it.
    payment_kind = forms.ChoiceField(label=_("Forma de pagamento"), choices=PaymentKind.choices, required=False)
    # The kind's way (first, empty) or a health plan card of the patient valid on the day (#207); the
    # page sets the choices once it knows the patient and the day.
    coverage = forms.ChoiceField(
        label=_("Pagamento"),
        required=False,
        help_text=_("Os convênios do cadastro do paciente válidos no dia da consulta."),
    )
    modality = forms.ChoiceField(
        label=_("Modalidade"),
        choices=[("", _("A do tipo de atendimento")), *Modality.choices],
        required=False,
        initial="",
        widget=Radios,
        help_text=_("Presencial ou teleconsulta. Em branco, a consulta segue o tipo de atendimento."),
    )
    notes = forms.CharField(
        label=_("Observação da recepção"),
        required=False,
        max_length=2000,
        widget=MarkdownTextarea(attrs={"rows": 2}, features=NOTE_FEATURES),
        help_text=_("Fica visível só para quem lê a agenda e nunca sai em notificação."),
    )

    def __init__(self, *args, schedules=(), type_choices=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["schedule"].choices = [(str(item.sysid), item.name) for item in schedules if item.writable]
        self.fields["appointment_type"].choices = list(type_choices)

    @classmethod
    def walk_in_value(cls, starts_at) -> str:
        """The value of ``slot`` that chooses the walk-in period starting at the instant."""
        return f"{cls.WALK_IN_PREFIX}{starts_at.isoformat()}"


class NewPatientForm(forms.Form):
    """The short registration of the booking (#462): the name, and what the person says on the phone."""

    full_name = forms.CharField(label=_("Nome completo"), max_length=200)
    phone = forms.CharField(
        label=_("Telefone"),
        max_length=20,
        required=False,
        widget=forms.TextInput(
            attrs={"type": "tel", "inputmode": "tel", "data-mask": "phone", "placeholder": "(00) 00000-0000"}
        ),
    )
    birth_date = forms.DateField(label=_("Data de nascimento"), required=False, widget=_date())


class RescheduleForm(forms.Form):
    """The new time of an appointment: a choice of the slot picker of ``day`` (a free time or a walk-in period)."""

    day = forms.DateField(label=_("Dia"), widget=_date())
    slot = forms.CharField(label=_("Horário"), required=False, widget=forms.HiddenInput)

    def __init__(self, *args, **kwargs):
        from django.utils import timezone

        super().__init__(*args, **kwargs)
        # A past day is not offered (the pages run on the practice's clock, #159).
        self.fields["day"].widget.attrs["min"] = timezone.localdate().isoformat()


class CancelForm(forms.Form):
    reason = forms.ChoiceField(
        label=_("Motivo do cancelamento"),
        # "Remarcada" is what the system writes when the appointment moves, never a reason to choose (#462).
        choices=[item for item in Appointment.CancelReason.choices if item[0] != Appointment.CancelReason.RESCHEDULED],
        initial=Appointment.CancelReason.PATIENT,
        widget=Radios,
    )
    note = forms.CharField(label=_("Observação"), required=False, max_length=200)


class PracticeForm(forms.Form):
    name = forms.CharField(label=_("Nome do consultório"), max_length=120)
    legal_name = forms.CharField(label=_("Razão social"), max_length=200, required=False)
    # The widgets say their type when they are built: a type added later is a second attribute (#159).
    tax_id = forms.CharField(
        label=_("CPF ou CNPJ"),
        max_length=18,
        required=False,
        help_text=_("Só números; a pontuação entra sozinha."),
        widget=forms.TextInput(
            attrs={
                "inputmode": "numeric",
                "spellcheck": "false",
                "data-mask": "tax-id",
                "placeholder": "000.000.000-00 ou 00.000.000/0000-00",
            }
        ),
    )
    phone = forms.CharField(
        label=_("Telefone"),
        max_length=20,
        required=False,
        help_text=_("Com DDD. Só números; a pontuação entra sozinha."),
        widget=forms.TextInput(
            attrs={"type": "tel", "inputmode": "tel", "data-mask": "phone", "placeholder": "(00) 0000-0000"}
        ),
    )
    email = forms.EmailField(
        label=_("E-mail"),
        required=False,
        error_messages={"invalid": _("Informe um e-mail como nome@exemplo.com.br.")},
        widget=forms.EmailInput(attrs={"spellcheck": "false", "placeholder": "contato@exemplo.com.br"}),
    )
    address = forms.CharField(label=_("Endereço"), max_length=300, required=False)
    city = forms.CharField(label=_("Cidade"), max_length=80, required=False)
    state = state_field(_("UF"))
    timezone = timezone_field()

    # The practice in sections on the 12-column grid (#162); who only reads the settings sees the same.
    sections = (
        (_("Identificação"), (("name", 6), ("legal_name", 6), ("tax_id", 4), ("timezone", 8))),
        (_("Contato"), (("phone", 4), ("email", 8))),
        (_("Endereço"), (("address", 7), ("city", 3), ("state", 2))),
    )


class ProfessionalForm(forms.Form):
    display_name = forms.CharField(label=_("Nome"), max_length=200)
    council = forms.ChoiceField(label=_("Conselho"), choices=Professional.Council.choices)
    council_number = forms.CharField(label=_("Número no conselho"), max_length=20, required=False)
    council_state = state_field(_("UF do conselho"))
    council_region = forms.IntegerField(
        label=_("Região do conselho"),
        min_value=1,
        max_value=99,
        required=False,
        help_text=_("Para CRN, CREFITO, CRP e CRFa, o número da região: 3 em CRN-3. Os demais conselhos usam a UF."),
    )
    specialty = forms.CharField(label=_("Especialidade"), max_length=120, required=False)
    # The RNDS asks for it (#447); never in the browser's form history.
    cns = forms.CharField(
        label=_("CNS"),
        max_length=18,
        required=False,
        help_text=_("Cartão Nacional de Saúde do profissional, 15 dígitos. Só números."),
        widget=forms.TextInput(
            attrs={
                "inputmode": "numeric",
                "autocomplete": "off",
                "spellcheck": "false",
                "placeholder": "000 0000 0000 0000",
            }
        ),
    )
    member = forms.ChoiceField(label=_("Pessoa da organização"), required=False)
    create_schedule = forms.BooleanField(
        label=_("Criar a agenda deste profissional"),
        required=False,
        initial=True,
        help_text=_(
            "A agenda nasce com o nome do profissional e ele como dono, e com o acesso sugerido em Nova agenda: "
            "a Recepção marca; Médico, Profissional de saúde, Financeiro e Administrador da clínica consultam. "
            "A grade, os tipos e o acesso mudam na página dela."
        ),
    )

    sections = (
        (_("Identificação"), (("display_name", 12), ("specialty", 6), ("cns", 6))),
        (_("Conselho"), (("council", 6), ("council_number", 6), ("council_state", 6), ("council_region", 6))),
        (_("Pessoa e agenda"), (("member", 12), ("create_schedule", 12))),
    )

    def __init__(self, *args, members=(), with_schedule=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["member"].choices = [("", "—"), *((str(item.sysid), item.display_name) for item in members)]
        if not with_schedule:
            # Only who manages access creates a schedule: for anyone else the option does not exist.
            del self.fields["create_schedule"]
        council_place_fields(self)


def council_place_fields(form: forms.Form) -> None:
    """Show the UF or the region of the council as the council chosen asks (#210); without script, both show."""
    controller = form.add_prefix("council")
    regional = sorted(REGIONAL_COUNCILS)
    by_state = [code for code in Professional.Council.values if code not in REGIONAL_COUNCILS]
    show_when(form.fields["council_region"], controller, *regional)
    show_when(form.fields["council_state"], controller, *by_state)


class ProfessionalEditForm(forms.Form):
    """A professional that already exists (#211): the person linked never changes, and inactive leaves the lists."""

    display_name = ProfessionalForm.base_fields["display_name"]
    council = ProfessionalForm.base_fields["council"]
    council_number = ProfessionalForm.base_fields["council_number"]
    council_state = ProfessionalForm.base_fields["council_state"]
    council_region = ProfessionalForm.base_fields["council_region"]
    specialty = ProfessionalForm.base_fields["specialty"]
    cns = ProfessionalForm.base_fields["cns"]
    is_active = forms.BooleanField(
        label=_("Ativo"),
        required=False,
        help_text=_(
            "Um profissional inativo sai das listas e não recebe agenda nova. As consultas já marcadas não mudam."
        ),
    )

    sections = (
        (_("Identificação"), (("display_name", 12), ("specialty", 6), ("cns", 6), ("is_active", 12))),
        ProfessionalForm.sections[1],
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        council_place_fields(self)


class RoomForm(forms.Form):
    name = forms.CharField(label=_("Nome"), max_length=80)
    kind = forms.ChoiceField(label=_("Tipo"), choices=Room.Kind.choices, initial=Room.Kind.ROOM, widget=Radios)

    sections = ((_("Sala ou equipamento"), (("name", 12), ("kind", 12))),)


class RoomEditForm(RoomForm):
    """A room that already exists (#211); inactive leaves the choices, and what was booked in it keeps it."""

    is_active = forms.BooleanField(
        label=_("Ativa"),
        required=False,
        help_text=_("Uma sala inativa deixa de ser oferecida. As consultas já marcadas continuam com ela."),
    )

    sections = ((_("Sala ou equipamento"), (("name", 8), ("is_active", 4), ("kind", 12))),)


class TypeForm(forms.Form):
    """A kind of appointment and its price (#463): no code is typed, the service makes it from the name.

    ``prices`` is what ``SchedulingService.type_prices`` answered: without it the form asks no price.
    Who only reads the prices chooses the item and does not type an amount. ``current`` is the kind
    being changed and ``shared`` the names of the other kinds that charge the same item.
    """

    name = forms.CharField(label=_("Nome"), max_length=120)
    duration_minutes = forms.IntegerField(
        label=_("Duração"),
        min_value=5,
        max_value=480,
        initial=30,
        widget=UnitInput(unit="min", minimum=5, maximum=480, example="30"),
    )
    modality = forms.ChoiceField(
        label=_("Modalidade"),
        choices=Modality.choices,
        initial=Modality.IN_PERSON,
        required=False,
        widget=Radios,
        help_text=_("A consulta marcada com este tipo nasce presencial ou por teleconsulta; muda até o início."),
    )
    payment_kind = forms.ChoiceField(
        label=_("Forma de pagamento"),
        choices=(
            (PaymentKind.PRIVATE, _("Particular: o paciente paga na clínica")),
            (PaymentKind.INSURANCE, _("Convênio: não gera conta para o paciente")),
            (PaymentKind.COURTESY, _("Cortesia: sem cobrança")),
        ),
        initial=PaymentKind.PRIVATE,
        widget=Radios,
        help_text=_("A consulta marcada com este tipo nasce com esta forma de pagamento."),
    )
    price = MoneyField(
        label=_("Preço"),
        required=False,
        help_text=_("O preço vale para as próximas contas. As contas já criadas não mudam."),
    )
    price_item = forms.ChoiceField(label=_("Item da tabela de preços"), required=False)
    price_revision = forms.IntegerField(required=False, widget=forms.HiddenInput())
    # No colour (#317): on the screens colour says the state of an appointment, never its type; the
    # type is its name in a neutral pill. The stored colour keeps its default and is not shown.
    requires_room = forms.BooleanField(label=_("Exige sala"), required=False)
    online_booking = forms.BooleanField(
        label=_("Oferecer no agendamento online"),
        required=False,
        help_text=_(
            "O paciente marca este tipo pelo portal, nas agendas publicadas. Tipo que exige sala não é oferecido."
        ),
    )
    discreet = forms.BooleanField(
        label=_("Tipo discreto"),
        required=False,
        help_text=_(
            "O nome do tipo não aparece nas mensagens ao paciente. Use quando ele revela algo da saúde, "
            "como uma especialidade."
        ),
    )

    sections = (
        (_("O que é"), (("name", 8), ("duration_minutes", 4), ("modality", 12))),
        (_("Pagamento"), (("payment_kind", 12), ("price", 4), ("price_item", 8))),
        (_("Regras"), (("requires_room", 12), ("online_booking", 12), ("discreet", 12))),
    )
    PRICE_FIELDS = ("price", "price_item", "price_revision")

    def __init__(self, *args: Any, prices: Any = None, current: Any = None, shared: tuple[str, ...] = (), **kwargs):
        super().__init__(*args, **kwargs)
        self.items = {item.code: item for item in prices.items} if prices is not None else {}
        self.current_item = self.items.get(current.billing_code) if current is not None else None
        if prices is None:
            for name in self.PRICE_FIELDS:
                del self.fields[name]
            return
        item, field = self.current_item, self.fields["price_item"]
        new = _("Criar com este nome") if prices.writable else _("Sem preço por enquanto")
        field.choices = [("", new)] + [(code, f"{row.label} · {reais(row.amount)}") for code, row in self.items.items()]
        field.initial = item.code if item is not None else ""
        if shared:
            field.help_text = _("Este item também vale para: %(names)s. O preço muda em todos.") % {
                "names": ", ".join(shared)
            }
        if prices.writable:
            self.fields["price"].initial = item.amount if item is not None else None
            self.fields["price_revision"].initial = item.revision if item is not None else None
            show_when(self.fields["price"], self.add_prefix("payment_kind"), PaymentKind.PRIVATE)
        else:
            del self.fields["price"], self.fields["price_revision"]
            told = _("Hoje custa %(amount)s.") % {"amount": reais(item.amount)} if item is not None else ""
            who = _("Quem cuida da tabela de preços, no Financeiro, é quem muda o preço.")
            field.help_text = " ".join(str(text) for text in (told, field.help_text, who) if text)
        show_when(field, self.add_prefix("payment_kind"), PaymentKind.PRIVATE)

    def clean_modality(self) -> str:
        # Left out (a page or client from before the field): presencial, or what the kind already has.
        return self.cleaned_data.get("modality") or self.initial.get("modality") or Modality.IN_PERSON

    def clean(self) -> dict[str, Any]:
        """Settle what the price fields ask (``billing_code``, ``amount``); the other choices hide and ignore them."""
        data = super().clean()
        self.billing_code: str | None = None  # None: the kind keeps the one it has.
        self.amount: int | None = None  # None: no price to write.
        if "price_item" not in self.fields:
            return data
        if data.get("payment_kind") != PaymentKind.PRIVATE:
            for name in self.PRICE_FIELDS:
                self.errors.pop(name, None)
            return data
        if self.errors.get("price") or self.errors.get("price_item"):
            return data
        item, now = self.items.get(data.get("price_item") or ""), self.current_item
        typed, asks = data.get("price"), "price" in self.fields
        if item is not None and now is not None and item.code == now.code:
            if asks and typed is None:
                self.add_error("price", _("Informe o preço. Para não cobrar, escolha Cortesia."))
            elif asks and typed != item.amount:
                self.amount = typed
        elif item is not None:
            if typed not in (None, item.amount, now.amount if now is not None else None):
                text = _(
                    "“%(item)s” custa %(amount)s. Deixe o preço em branco para usar este item, ou escolha "
                    "“Criar com este nome”."
                )
                self.add_error("price", text % {"item": item.label, "amount": reais(item.amount)})
            self.billing_code = item.code
        else:
            if now is not None:
                self.billing_code = ""
                if asks and typed is None:
                    self.add_error("price", _("Informe o preço do item novo."))
            self.amount = typed
        return data

    def kind_values(self) -> dict[str, Any]:
        """The fields of the kind itself, without those of the price."""
        values = {name: value for name, value in self.cleaned_data.items() if name not in self.PRICE_FIELDS}
        if self.billing_code is not None:
            values["billing_code"] = self.billing_code
        return values

    def price_expected(self) -> int | None:
        """The revision of the item whose price changes; ``None`` when the item is created."""
        same = self.current_item is not None and self.billing_code is None
        return (self.cleaned_data.get("price_revision") or 1) if same else None


def reais(amount: int) -> str:
    return f"R$\u00a0{MoneyField.shown(amount)}"


class OnlineBookingForm(forms.Form):
    """The online booking of a schedule: what the patient may book and the window the portal offers.

    ``enabled`` keeps what the schedule is: the checklist of the page publishes it or takes it off
    (``publish``). ``kinds`` (``OnlineKind``) are the kinds offered on the portal, for who changes them;
    ``kind_revisions`` is what each one was when the page opened.
    """

    enabled = forms.BooleanField(required=False, widget=forms.HiddenInput())
    kinds = forms.MultipleChoiceField(
        label=_("Tipos de atendimento"),
        required=False,
        widget=Boxes,
        help_text=_("Um tipo ligado aqui aparece em todas as agendas publicadas que o atendem."),
    )
    kind_revisions = forms.CharField(required=False, max_length=12000, widget=forms.HiddenInput())
    min_notice_hours = forms.IntegerField(
        label=_("O paciente marca com antecedência de"),
        min_value=0,
        max_value=720,
        initial=24,
        widget=UnitInput(unit=_("horas"), minimum=0, maximum=720, example="24"),
        help_text=_("O portal não oferece horário antes disso."),
    )
    horizon_days = forms.IntegerField(
        label=_("E no máximo até"),
        min_value=1,
        max_value=365,
        initial=30,
        widget=UnitInput(unit=_("dias"), minimum=1, maximum=365, example="30"),
        help_text=_("Dias à frente; nunca além do horizonte de marcação da agenda."),
    )

    offer_waitlist = forms.BooleanField(
        label=_("Oferecer vagas canceladas à lista de espera"),
        required=False,
        help_text=_(
            "Quando uma consulta desta agenda é cancelada, quem espera recebe a vaga por mensagem e o primeiro "
            "que aceitar fica com ela, sem passar pela recepção."
        ),
    )

    sections = (
        (_("O que o paciente pode marcar"), (("kinds", 12),)),
        (_("Regras"), (("min_notice_hours", 6), ("horizon_days", 6), ("offer_waitlist", 12))),
    )

    def __init__(self, *args: Any, kinds: tuple[Any, ...] = (), **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.offered = {str(kind.sysid): kind for kind in kinds if not kind.requires_room}
        if not self.offered:
            del self.fields["kinds"], self.fields["kind_revisions"]
            self.sections = self.sections[1:]
            return
        self.fields["kinds"].choices = [
            (code, _("%(name)s · %(minutes)s min") % {"name": kind.name, "minutes": kind.minutes})
            for code, kind in self.offered.items()
        ]
        self.fields["kinds"].initial = [code for code, kind in self.offered.items() if kind.published]
        self.fields["kind_revisions"].initial = " ".join(
            f"{code}:{kind.revision}" for code, kind in self.offered.items()
        )

    def switched(self) -> list[tuple[UUID, bool, int]]:
        """The kinds turned on or off, each with the revision the page showed; none when the page sent no kinds."""
        shown = dict(pair.split(":", 1) for pair in self.cleaned_data.get("kind_revisions", "").split() if ":" in pair)
        chosen = set(self.cleaned_data.get("kinds") or ())
        return [
            (kind.sysid, code in chosen, int(shown[code]) if shown[code].isdigit() else 0)
            for code, kind in self.offered.items()
            if code in shown and (code in chosen) != kind.published
        ]


class TypeEditForm(TypeForm):
    """A kind of appointment that already exists."""

    is_active = forms.BooleanField(
        label=_("Ativo"),
        required=False,
        help_text=_("Um tipo inativo deixa de ser oferecido ao marcar. As consultas já marcadas não mudam."),
    )

    sections = (
        (_("O que é"), (("name", 8), ("duration_minutes", 4), ("modality", 12), ("is_active", 12))),
        *TypeForm.sections[1:],
    )


class ScheduleTypesForm(forms.Form):
    """The kinds a schedule takes: every kind of the practice, or the ticked ones with their duration there."""

    ALL, CHOSEN = "all", "chosen"

    scope = forms.ChoiceField(
        label=_("Esta agenda atende"),
        choices=(
            (ALL, _("Todos os tipos de atendimento do consultório")),
            (CHOSEN, _("Só os tipos marcados abaixo")),
        ),
        widget=forms.RadioSelect,
    )

    def __init__(self, *args, kinds=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.kinds = tuple(kinds)
        for kind in self.kinds:
            self.fields[self.on(kind)] = forms.BooleanField(
                label=gettext("Atende %(name)s") % {"name": kind.name}, required=False
            )
            self.fields[self.minutes(kind)] = forms.IntegerField(
                label=gettext("Duração de %(name)s nesta agenda") % {"name": kind.name},
                min_value=5,
                max_value=480,
                required=False,
                widget=UnitInput(unit="min", minimum=5, maximum=480, example="30"),
            )
            self.fields[self.booked(kind)] = forms.BooleanField(
                label=gettext("%(name)s com hora marcada") % {"name": kind.name}, required=False, initial=True
            )
            self.fields[self.walk_in(kind)] = forms.BooleanField(
                label=gettext("%(name)s por ordem de chegada") % {"name": kind.name}, required=False, initial=True
            )

    @staticmethod
    def on(kind) -> str:
        return f"on_{kind.sysid.hex}"

    @staticmethod
    def minutes(kind) -> str:
        return f"minutes_{kind.sysid.hex}"

    @staticmethod
    def booked(kind) -> str:
        return f"booked_{kind.sysid.hex}"

    @staticmethod
    def walk_in(kind) -> str:
        return f"walk_in_{kind.sysid.hex}"

    def rows(self) -> list[dict]:
        return [
            {
                "kind": kind,
                "on": self[self.on(kind)],
                "minutes": self[self.minutes(kind)],
                "booked": self[self.booked(kind)],
                "walk_in": self[self.walk_in(kind)],
            }
            for kind in self.kinds
        ]

    def clean(self):
        data = super().clean()
        if data.get("scope") != self.CHOSEN:
            return data
        ticked = [kind for kind in self.kinds if data.get(self.on(kind))]
        if not ticked:
            self.add_error(None, _("Marque ao menos um tipo de atendimento, ou escolha atender todos."))
        for kind in ticked:
            if not (data.get(self.booked(kind)) or data.get(self.walk_in(kind))):
                self.add_error(
                    self.booked(kind),
                    gettext("Marque como a agenda atende %(name)s: com hora marcada, por ordem de chegada ou os dois.")
                    % {"name": kind.name},
                )
        return data

    def chosen(self) -> list[tuple]:
        """(kind id, own duration or None, booked, walk-in) of each ticked kind; empty when the schedule takes them all."""
        data = self.cleaned_data
        if data["scope"] == self.ALL:
            return []
        return [
            (
                kind.sysid,
                data.get(self.minutes(kind)),
                bool(data.get(self.booked(kind))),
                bool(data.get(self.walk_in(kind))),
            )
            for kind in self.kinds
            if data.get(self.on(kind))
        ]


# The groups of the suite's access profiles a new schedule comes with (#195): the form "Nova agenda" comes
# with them checked, and the schedule created with its professional gets them. One list for both.
SCHEDULE_PROFILE_GROUPS = {
    "writer_groups": ("med_patients.reception",),
    "reader_groups": (
        "med_patients.physician",
        "med_patients.health_professional",
        "med_finance.finance",
        "med_patients.clinic_admin",
    ),
}


class ScheduleForm(forms.Form):
    name = forms.CharField(label=_("Nome da agenda"), max_length=120)
    professional = forms.ChoiceField(label=_("Profissional"), required=False)
    room = forms.ChoiceField(label=_("Sala"), required=False)
    slot_minutes = forms.IntegerField(
        label=_("Duração do horário"),
        min_value=5,
        max_value=60,
        initial=30,
        widget=UnitInput(unit="min", minimum=5, maximum=60, example="30"),
        help_text=_("De quanto em quanto tempo a agenda oferece horário. Muda depois, na aba Grade."),
    )
    writer_groups = forms.MultipleChoiceField(label=_("Grupos que marcam"), required=False, widget=Boxes)
    reader_groups = forms.MultipleChoiceField(label=_("Grupos que só consultam"), required=False, widget=Boxes)

    sections = (
        (_("Agenda"), (("name", 9), ("slot_minutes", 3))),
        (_("De quem é a agenda"), (("professional", 6), ("room", 6))),
        (_("Acesso"), (("writer_groups", 12), ("reader_groups", 12))),
    )

    profile_defaults = SCHEDULE_PROFILE_GROUPS

    def __init__(self, *args, professionals=(), rooms=(), groups=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["professional"].choices = [
            ("", "—"),
            *((str(item.sysid), item.display_name) for item in professionals),
        ]
        self.fields["room"].choices = [("", "—"), *((str(item.sysid), item.name) for item in rooms)]
        group_choices = [(str(group.sysid), group.name) for group in groups]
        self.fields["writer_groups"].choices = group_choices
        self.fields["reader_groups"].choices = group_choices


class SlotForm(forms.Form):
    """The duration of the times a schedule offers (#209), on its tab Grade."""

    slot_minutes = forms.IntegerField(
        label=_("Duração do horário"),
        min_value=5,
        max_value=60,
        widget=UnitInput(unit="min", minimum=5, maximum=60, example="15"),
        help_text=_(
            "A duração do horário define os horários oferecidos: com 15 minutos, 08:00, 08:15, 08:30. "
            "O tipo de atendimento define quanto a consulta ocupa: uma consulta de 45 minutos às 10:00 "
            "ocupa os horários de 10:00 e 10:30. As consultas já marcadas não mudam."
        ),
    )

    sections = ((None, (("slot_minutes", 4),)),)


class ScheduleAccessForm(forms.Form):
    """Who books in a schedule and who only reads it; the schedule and its calendar change together (#195)."""

    writer_groups = forms.MultipleChoiceField(
        label=_("Grupos que marcam"),
        required=False,
        widget=Boxes,
        help_text=_("Leem a agenda, marcam, remarcam e registram a chegada; também mudam a grade e os bloqueios."),
    )
    reader_groups = forms.MultipleChoiceField(
        label=_("Grupos que só consultam"),
        required=False,
        widget=Boxes,
        help_text=_("Veem as consultas e os horários, sem marcar. Um grupo que marca já consulta."),
    )

    sections = ((_("Acesso"), (("writer_groups", 12), ("reader_groups", 12))),)

    def __init__(self, *args, groups=(), **kwargs):
        super().__init__(*args, **kwargs)
        choices = [(str(group.sysid), group.name) for group in groups]
        self.fields["writer_groups"].choices = choices
        self.fields["reader_groups"].choices = choices


def clock(minutes: int) -> str:
    """Minutes of the day as the page shows them; the end of the day is 24:00."""
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _minute(value: time, *, end: bool = False) -> int:
    """Minutes of the day of a typed time; midnight as the end of a period is the end of the day."""
    minutes = value.hour * 60 + value.minute
    return 1440 if end and minutes == 0 else minutes


@dataclass(frozen=True)
class Period:
    """A weekly period as a form read it, in the shape the grid compares (``slots.collide``)."""

    weekday: int
    start_minute: int
    end_minute: int
    valid_from: date
    valid_until: date | None
    kinds: tuple[UUID, ...] = ()
    field: str = ""  # the field of the form the period was typed in
    mode: str = Mode.BOOKED.value
    capacity: int | None = None


class HourLines:
    """Reads a start and end pair of a form as the minutes of a period."""

    def _line(self, data: dict[str, Any], start: str, end: str) -> tuple[int, int] | None:
        """The minutes of a start and end pair; ``None`` (with the error on the field) when it is not a period."""
        first, last = data.get(start), data.get(end)
        if first is None or last is None:
            if (first is None) != (last is None) and not (self.errors.get(start) or self.errors.get(end)):
                self.add_error(start if first is None else end, _("Informe o início e o fim do período."))
            return None
        minutes = (_minute(first), _minute(last, end=True))
        if minutes[0] >= minutes[1]:
            self.add_error(end, _("O fim precisa ser depois do início, no mesmo dia."))
            return None
        return minutes


class PeriodBase(HourLines, forms.Form):
    """What every period of the weekly grid has: its mode, the kinds it takes and when it is valid.

    ``kinds`` are the kinds the schedule takes; ``existing`` the periods the grid already has (but
    the one being changed), against which an overlap is told on the field that caused it.
    ``walk_in_kinds`` and ``booked_kinds`` are the ids of the kinds the schedule takes in each mode.
    """

    # The data-* names are the hooks of the optional script, which folds "Vagas" away in booked time.
    mode = forms.ChoiceField(
        label=_("Modo de atendimento"),
        choices=Mode.choices,
        initial=Mode.BOOKED,
        required=False,  # A form sent without it is of booked time, as every period was before the modes.
        widget=Radios(attrs={"data-period-mode": ""}),
        help_text=_(
            "Com hora marcada, cada paciente tem o seu horário. Por ordem de chegada, os pacientes são "
            "marcados para o período e atendidos na ordem em que chegam."
        ),
    )
    capacity = forms.IntegerField(
        label=_("Vagas"),
        min_value=1,
        max_value=500,
        required=False,
        help_text=_(
            "Só na ordem de chegada: quantos pacientes o período comporta. Em branco, comporta o que couber no tempo dele."
        ),
    )
    kinds = forms.MultipleChoiceField(
        label=_("Tipos de atendimento do período"),
        required=False,
        widget=Boxes,
        help_text=_("Sem nenhum marcado, o período atende todos os tipos que a agenda atende."),
    )
    valid_from = forms.DateField(label=_("Vale a partir de"), widget=_date())
    valid_until = forms.DateField(
        label=_("Vale até"),
        required=False,
        widget=_date(),
        help_text=_("Em branco, o período vale sem data para terminar."),
    )

    def __init__(self, *args, kinds=(), existing=(), booked_kinds=None, walk_in_kinds=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["kinds"].choices = [(str(kind.sysid), kind.name) for kind in kinds]
        self.existing = tuple(existing)
        self._names = {kind.sysid: kind.name for kind in kinds}
        every = set(self._names)
        self._taken = {
            Mode.BOOKED.value: every if booked_kinds is None else set(booked_kinds),
            Mode.WALK_IN.value: every if walk_in_kinds is None else set(walk_in_kinds),
        }

    def _mode(self, data: dict[str, Any]) -> tuple[str, int | None] | None:
        """The mode and the capacity typed; ``None`` (with the error on the field) when they do not go together."""
        if "mode" in self.errors or "capacity" in self.errors:
            return None
        mode, capacity = data.get("mode") or Mode.BOOKED.value, data.get("capacity")
        if mode != Mode.WALK_IN and capacity is not None:
            self.add_error(
                "capacity",
                _("Vagas valem só na ordem de chegada. Apague as vagas, ou troque o modo de atendimento do período."),
            )
            return None
        refused = [self._names[kind] for kind in self._kinds(data) if kind not in self._taken[mode]]
        if refused:
            texts = {
                Mode.WALK_IN.value: gettext("A agenda não atende por ordem de chegada: %(names)s."),
                Mode.BOOKED.value: gettext("A agenda não atende com hora marcada: %(names)s."),
            }
            self.add_error("kinds", texts[mode] % {"names": ", ".join(refused)})
            return None
        return mode, capacity

    def _validity(self, data: dict[str, Any]) -> bool:
        first, last = data.get("valid_from"), data.get("valid_until")
        if first is None:
            return False
        if last is not None and last < first:
            self.add_error("valid_until", _("A validade termina antes de começar."))
            return False
        return True

    def _refuse_overlaps(self, periods: list[Period]) -> None:
        """An overlap with the grid, or between the periods typed, goes to the field of the period."""
        weekdays = dict(WEEKDAYS)
        accepted: list[Any] = list(self.existing)
        for period in periods:
            other = next((item for item in accepted if collide(period, item)), None)
            if other is None:
                accepted.append(period)
                continue
            self.add_error(
                period.field,
                gettext(
                    "%(weekday)s: %(start)s–%(end)s se sobrepõe ao período %(other_start)s–%(other_end)s. "
                    "Ajuste o horário, ou altere o período que já existe."
                )
                % {
                    "weekday": weekdays[period.weekday],
                    "start": clock(period.start_minute),
                    "end": clock(period.end_minute),
                    "other_start": clock(other.start_minute),
                    "other_end": clock(other.end_minute),
                },
            )

    def _kinds(self, data: dict[str, Any]) -> tuple[UUID, ...]:
        return tuple(UUID(value) for value in data.get("kinds", ()))


class PeriodsForm(PeriodBase):
    """New periods of the weekly grid: each hour line becomes a period on every ticked weekday."""

    LINES = (1, 2, 3)

    weekdays = forms.MultipleChoiceField(
        label=_("Dias da semana"),
        choices=WEEKDAYS,
        widget=Boxes,
        error_messages={"required": _("Marque ao menos um dia da semana.")},
    )
    field_order = (
        "weekdays",
        *(f"{name}_{line}" for line in LINES for name in ("start", "end")),
        "mode",
        "capacity",
        "kinds",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for line in self.LINES:
            for name, label in (("start", _("Início do horário %(line)s")), ("end", _("Fim do horário %(line)s"))):
                self.fields[f"{name}_{line}"] = forms.TimeField(
                    label=label % {"line": line}, required=line == 1, widget=_time()
                )
        self.order_fields(self.field_order)

    def lines(self) -> list[dict[str, Any]]:
        """The hour lines for the page: number, the two fields and whether the line came empty."""
        return [
            {
                "number": line,
                "start": self[f"start_{line}"],
                "end": self[f"end_{line}"],
                "empty": _empty_line(self, (f"start_{line}", f"end_{line}")),
            }
            for line in self.LINES
        ]

    def clean(self):
        data = super().clean()
        hours = [(line, self._line(data, f"start_{line}", f"end_{line}")) for line in self.LINES]
        valid = self._validity(data)
        mode = self._mode(data)
        self.periods: list[Period] = []
        if self.errors or not valid or mode is None:
            return data
        self.periods = [
            Period(
                int(weekday),
                minutes[0],
                minutes[1],
                data["valid_from"],
                data["valid_until"],
                self._kinds(data),
                f"start_{line}",
                *mode,
            )
            for weekday in sorted(data["weekdays"], key=int)
            for line, minutes in hours
            if minutes is not None
        ]
        self._refuse_overlaps(self.periods)
        if self.errors:
            self.periods = []
        return data


class SetupScheduleForm(PeriodsForm):
    """The schedule of one professional and its weekly hours, in one step of the clinic setup (#242).

    The schedule is named after the professional and takes every kind of the practice; its access
    is the one the form "Nova agenda" comes with (the reception books).
    """

    professional = forms.ChoiceField(label=_("Profissional"))
    field_order = ("professional", *PeriodsForm.field_order)

    def __init__(self, *args, professionals=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["professional"].choices = [(str(item.sysid), item.display_name) for item in professionals]


class PeriodForm(PeriodBase):
    """One period of the weekly grid that already exists."""

    weekday = forms.TypedChoiceField(label=_("Dia da semana"), choices=WEEKDAYS, coerce=int)
    start = forms.TimeField(label=_("Início"), widget=_time())
    end = forms.TimeField(label=_("Fim"), widget=_time())
    field_order = ("weekday", "start", "end", "mode", "capacity", "kinds")

    def clean(self):
        data = super().clean()
        minutes = self._line(data, "start", "end")
        valid = self._validity(data)
        mode = self._mode(data)
        self.period: Period | None = None
        if self.errors or not valid or minutes is None or mode is None:
            return data
        self.period = Period(
            data["weekday"],
            minutes[0],
            minutes[1],
            data["valid_from"],
            data["valid_until"],
            self._kinds(data),
            "start",
            *mode,
        )
        self._refuse_overlaps([self.period])
        if self.errors:
            self.period = None
        return data


@dataclass(frozen=True)
class DayPeriod:
    """A period of one day as ``DayForm`` read it."""

    start_minute: int
    end_minute: int
    mode: str = Mode.BOOKED.value
    capacity: int | None = None
    kinds: tuple[UUID, ...] = ()


class DayForm(HourLines, forms.Form):
    """The periods of one day, in place of the weekly grid: each line with hours is a period of that day.

    ``lines`` is how many lines the page offers; ``kinds`` and the kinds of each mode mean what
    they mean in ``PeriodBase``. A line without hours is not a period.
    """

    FIELDS = ("start", "end", "mode", "capacity", "kinds")

    def __init__(self, *args, lines=4, kinds=(), booked_kinds=None, walk_in_kinds=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.numbers = tuple(range(1, lines + 1))
        choices = [(str(kind.sysid), kind.name) for kind in kinds]
        self._names = {kind.sysid: kind.name for kind in kinds}
        every = set(self._names)
        self._taken = {
            Mode.BOOKED.value: every if booked_kinds is None else set(booked_kinds),
            Mode.WALK_IN.value: every if walk_in_kinds is None else set(walk_in_kinds),
        }
        for line in self.numbers:
            names = {"line": line}
            self.fields[f"start_{line}"] = forms.TimeField(
                label=_("Início do período %(line)s") % names, required=False, widget=_time()
            )
            self.fields[f"end_{line}"] = forms.TimeField(
                label=_("Fim do período %(line)s") % names, required=False, widget=_time()
            )
            self.fields[f"mode_{line}"] = forms.ChoiceField(
                label=_("Modo de atendimento do período %(line)s") % names,
                choices=Mode.choices,
                initial=Mode.BOOKED,
                required=False,
                widget=Radios(attrs={"data-period-mode": ""}),
            )
            self.fields[f"capacity_{line}"] = forms.IntegerField(
                label=_("Vagas do período %(line)s") % names,
                min_value=1,
                max_value=500,
                required=False,
                help_text=_("Só na ordem de chegada. Em branco, o período comporta o que couber no tempo dele."),
            )
            self.fields[f"kinds_{line}"] = forms.MultipleChoiceField(
                label=_("Tipos de atendimento do período %(line)s") % names,
                choices=choices,
                required=False,
                widget=Boxes,
                help_text=_("Sem nenhum marcado, o período atende todos os tipos que a agenda atende."),
            )

    def lines(self) -> list[dict[str, Any]]:
        """The lines for the page: the number, the five fields and whether the line came with nothing typed."""
        return [
            {
                "number": line,
                **{name: self[f"{name}_{line}"] for name in self.FIELDS},
                "empty": _empty_line(self, tuple(f"{name}_{line}" for name in self.FIELDS)),
            }
            for line in self.numbers
        ]

    def _period(self, data: dict[str, Any], line: int) -> DayPeriod | None:
        """The period of a line; ``None`` when the line has no hours, or has a mistake (told on its field)."""
        minutes = self._line(data, f"start_{line}", f"end_{line}")
        mode = data.get(f"mode_{line}") or Mode.BOOKED.value
        capacity = data.get(f"capacity_{line}")
        kinds = tuple(UUID(value) for value in data.get(f"kinds_{line}", ()))
        if minutes is None:
            typed = capacity is not None or kinds or mode != Mode.BOOKED
            if typed and not (self.errors.get(f"start_{line}") or self.errors.get(f"end_{line}")):
                self.add_error(f"start_{line}", _("Informe o início e o fim do período."))
            return None
        if f"mode_{line}" in self.errors or f"capacity_{line}" in self.errors:
            return None
        if mode != Mode.WALK_IN and capacity is not None:
            self.add_error(
                f"capacity_{line}",
                _("Vagas valem só na ordem de chegada. Apague as vagas, ou troque o modo de atendimento do período."),
            )
            return None
        refused = [self._names[kind] for kind in kinds if kind not in self._taken[mode]]
        if refused:
            texts = {
                Mode.WALK_IN.value: gettext("A agenda não atende por ordem de chegada: %(names)s."),
                Mode.BOOKED.value: gettext("A agenda não atende com hora marcada: %(names)s."),
            }
            self.add_error(f"kinds_{line}", texts[mode] % {"names": ", ".join(refused)})
            return None
        return DayPeriod(minutes[0], minutes[1], mode, capacity, kinds)

    def clean(self):
        data = super().clean()
        found = [(line, self._period(data, line)) for line in self.numbers]
        self.periods: list[DayPeriod] = []
        accepted: list[DayPeriod] = []
        for line, period in found:
            if period is None:
                continue
            other = next(
                (
                    item
                    for item in accepted
                    if item.start_minute < period.end_minute and period.start_minute < item.end_minute
                ),
                None,
            )
            if other is None:
                accepted.append(period)
                continue
            self.add_error(
                f"start_{line}",
                gettext(
                    "%(start)s–%(end)s se sobrepõe ao período %(other_start)s–%(other_end)s. "
                    "Ajuste o horário de um dos dois."
                )
                % {
                    "start": clock(period.start_minute),
                    "end": clock(period.end_minute),
                    "other_start": clock(other.start_minute),
                    "other_end": clock(other.end_minute),
                },
            )
        if not self.errors and not accepted:
            self.add_error(
                "start_1",
                _("Informe ao menos um período. Para fechar o dia inteiro, inclua um bloqueio na página da agenda."),
            )
        if not self.errors:
            self.periods = sorted(accepted, key=lambda item: item.start_minute)
        return data


class DayPickForm(forms.Form):
    """The day whose periods somebody wants to change."""

    date = forms.DateField(label=_("Dia"), widget=_date())


class BlockForm(forms.Form):
    """A block: hours of a day, a whole day or several days, in one schedule or in more (#138, #462).

    ``schedule`` is the one the page came from, ``own`` whether it is the person's own, ``schedules`` the
    ones the person books in; with a single one there is nothing to choose.
    """

    day = forms.DateField(label=_("Do dia"), widget=_date())
    start = forms.TimeField(label=_("Das"), widget=_time(), required=False)
    end_day = forms.DateField(label=_("Até o dia"), widget=_date(), required=False)
    end = forms.TimeField(label=_("Até as"), widget=_time(), required=False)
    scope = forms.ChoiceField(label=_("Agendas"), widget=Radios)
    schedules = forms.MultipleChoiceField(label=_("Quais agendas"), widget=Boxes, required=False)
    # No option checked: the page said "Férias" for every block nobody looked at (#161).
    reason = forms.ChoiceField(
        label=_("Motivo"),
        choices=ScheduleBlock.Reason.choices,
        widget=Radios,
        error_messages={"required": _("Escolha o motivo do bloqueio.")},
    )
    note = forms.CharField(
        label=_("Observação"), max_length=200, required=False, help_text=_("O motivo aparece só para a equipe.")
    )

    def __init__(self, *args, schedule=None, own=False, schedules=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.schedule = schedule
        self.fields["schedules"].choices = [(str(item.sysid), item.name) for item in schedules]
        rows: list[tuple[str, int]] = [("day", 3), ("start", 3), ("end_day", 3), ("end", 3)]
        if len(schedules) < 2:
            del self.fields["scope"], self.fields["schedules"]
        else:
            choices = [("all", gettext("Todas as agendas em que marco (%(count)d)") % {"count": len(schedules)})]
            if schedule is not None:
                only = gettext("Só a minha agenda") if own else gettext("Só %(name)s") % {"name": schedule.name}
                choices.insert(0, ("only", only))
            choices.append(("pick", gettext("Escolher as agendas")))
            self.fields["scope"].choices = choices
            self.fields["scope"].initial = choices[0][0] if schedule is not None else "pick"
            show_when(self.fields["schedules"], self.add_prefix("scope"), "pick")
            rows += [("scope", 12), ("schedules", 12)]
        self.sections = ((_("Quando"), tuple(rows)), (_("Motivo"), (("reason", 12), ("note", 12))))

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean()
        start, end = cleaned.get("start"), cleaned.get("end")
        if "start" not in self.errors and "end" not in self.errors and (start is None) != (end is None):
            self.add_error(
                "end" if end is None else "start",
                gettext("Informe as duas horas, ou deixe as duas em branco para bloquear o dia inteiro."),
            )
        day = cleaned.get("day")
        if day is not None and "end_day" not in self.errors:
            cleaned["end_day"] = cleaned.get("end_day") or day
            if cleaned["end_day"] < day:
                self.add_error("end_day", gettext("O último dia precisa ser o primeiro ou um depois dele."))
        if cleaned.get("scope") == "pick" and not cleaned.get("schedules"):
            self.add_error("schedules", gettext("Escolha ao menos uma agenda."))
        return cleaned

    def schedule_ids(self) -> tuple[UUID, ...]:
        """The schedules chosen; the service checks that the person books in each."""
        scope = self.cleaned_data.get("scope", "all")
        if scope == "only" and self.schedule is not None:
            return (self.schedule.sysid,)
        values = self.cleaned_data["schedules"] if scope == "pick" else self._every
        return tuple(UUID(value) for value in values)

    @property
    def _every(self) -> list[str]:
        if "schedules" not in self.fields:
            return [str(self.schedule.sysid)] if self.schedule is not None else []
        return [value for value, _label in self.fields["schedules"].choices]

    def days(self) -> int:
        return (self.cleaned_data["end_day"] - self.cleaned_data["day"]).days + 1

    def bounds(self, zone) -> tuple[datetime, datetime]:
        """The instants of the block on the practice's clock: whole days without hours; an end at 00:00 is midnight."""
        day, start, last, end = (self.cleaned_data[name] for name in ("day", "start", "end_day", "end"))
        first = datetime.combine(day, start or time(), tzinfo=zone)
        if end is None or end == time():
            return first, datetime.combine(last + timedelta(days=1), time(), tzinfo=zone)
        return first, datetime.combine(last, end, tzinfo=zone)


class RescheduleAskForm(forms.Form):
    """Who reschedules the patients booked in a period that is about to be blocked (#462)."""

    who = forms.ChoiceField(
        label=_("Quem remarca"),
        choices=(
            ("desk", _("Pedir à recepção: os pacientes entram em A remarcar e quem marca nestas agendas é avisado")),
            ("self", _("Remarcar eu mesmo: a lista A remarcar abre assim que você bloquear")),
        ),
        widget=Radios,
    )


class PatientPickForm(forms.Form):
    """The patient of a booking (#378): searched on the server while the person types, sent by ``GET``.

    Only the patient's ``sysid`` goes in the address, as the links of the list did; the term goes by
    ``POST`` to the route of the patients app and never into the URL.
    """

    def __init__(self, *args, organization_id, actor, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["patient"] = PatientChoiceField(
            organization_id=organization_id,
            actor=actor,
            help_text=_("Digite o nome, o CPF, o código ou o telefone e escolha na lista."),
        )


class WaitlistForm(forms.Form):
    """The entry of the waitlist with its patient, searched on the server while the person types (#378)."""

    appointment_type = forms.ChoiceField(label=_("Tipo de atendimento"), required=False)
    # The professional asked for (#206): the entry is offered only in the cancellations of that schedule.
    schedule = forms.ChoiceField(
        label=_("Agenda"),
        required=False,
        help_text=_("Para esperar um profissional: a vaga é oferecida só quando abre na agenda dele."),
    )
    preferred_period = forms.ChoiceField(
        label=_("Período"), choices=WaitlistEntry.Period.choices, initial=WaitlistEntry.Period.ANY, widget=Radios
    )
    earliest_date = forms.DateField(label=_("A partir de"), widget=_date())
    latest_date = forms.DateField(label=_("Até"), required=False, widget=_date())
    priority = forms.ChoiceField(
        label=_("Prioridade"),
        choices=WaitlistEntry.Priority.choices,
        initial=WaitlistEntry.Priority.NORMAL,
        widget=Radios,
    )
    note = forms.CharField(label=_("Observação"), max_length=200, required=False)

    sections = (
        (
            _("Pedido"),
            (
                ("patient", 12),
                ("appointment_type", 6),
                ("schedule", 6),
                ("earliest_date", 6),
                ("latest_date", 6),
                ("preferred_period", 12),
                ("priority", 12),
                ("note", 12),
            ),
        ),
    )

    def __init__(self, *args, types=(), schedules=(), organization_id=None, actor=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields = {
            "patient": PatientChoiceField(organization_id=organization_id, actor=actor, label=_("Paciente")),
            **self.fields,
        }
        self.fields["appointment_type"].choices = [("", "—"), *((str(item.sysid), item.name) for item in types)]
        self.fields["schedule"].choices = [
            ("", gettext("Qualquer agenda")),
            *((str(item.sysid), item.name) for item in schedules),
        ]


class ReturnForm(forms.Form):
    """ "Retorno em N dias" at the conclusion of an appointment (#203); empty days ask for no return."""

    return_days = forms.IntegerField(
        label=_("Retorno em"),
        required=False,
        min_value=1,
        max_value=365,
        help_text=_("Deixe em branco para não pedir retorno. De 1 a 365 dias."),
        widget=UnitInput(unit=_("dias"), minimum=1, maximum=365, example="30"),
    )
    return_type = forms.ChoiceField(label=_("Tipo de atendimento do retorno"), required=False)
    return_note = forms.CharField(
        label=_("Recado para a recepção"),
        max_length=120,
        required=False,
        help_text=_('Só o que a recepção precisa para marcar, como "trazer os exames". Nada do prontuário.'),
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
    )

    sections = ((_("Retorno"), (("return_days", 4), ("return_type", 8), ("return_note", 12))),)

    def __init__(self, *args, types=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["return_type"].choices = [
            ("", gettext("O mesmo desta consulta")),
            *((str(item.sysid), item.name) for item in types),
        ]


class SetupForm(forms.Form):
    practice_name = forms.CharField(label=_("Nome do consultório"), max_length=120)
    timezone = timezone_field(initial="America/Sao_Paulo")
    reader_groups = forms.MultipleChoiceField(
        label=_("Grupos que consultam a configuração"), required=False, widget=Boxes
    )
    manager_groups = forms.MultipleChoiceField(
        label=_("Grupos que gerem a configuração e a lista de espera"), required=False, widget=Boxes
    )

    sections = (
        (_("Consultório"), (("practice_name", 6), ("timezone", 6))),
        (_("Acesso"), (("reader_groups", 12), ("manager_groups", 12))),
    )

    # The groups of the suite's access profiles each field comes with, checked (#181).
    profile_defaults = {
        "reader_groups": (
            "med_patients.health_professional",
            "med_patients.physician",
            "med_finance.finance",
            "med_patients.clinic_admin",
        ),
        "manager_groups": ("med_patients.reception",),
    }

    def __init__(self, *args, groups=(), **kwargs):
        super().__init__(*args, **kwargs)
        choices = [(str(group.sysid), group.name) for group in groups]
        self.fields["reader_groups"].choices = choices
        self.fields["manager_groups"].choices = choices


# The keys of the service whose field has another name in every form of the app (#158).
SERVICE_KEYS = {
    "professional_id": "professional",
    "room_id": "room",
    "appointment_type_id": "appointment_type",
    "duration_minutes": "duration",
    "ends_at": "end",
    "starts_at": "start",
    "start_minute": "start",
    "end_minute": "end",
    "windows": "start_1",
    "writer_group_ids": "writer_groups",
    "reader_group_ids": "reader_groups",
    "manager_group_ids": "manager_groups",
    "amount": "price",
}
# The keys of ``request_return`` on the return fields of the conclusion (#203).
RETURN_KEYS = {"days": "return_days", "note": "return_note", "appointment_type_id": "return_type"}


def apply_service_errors(form: forms.Form, error, aliases: dict[str, str] | None = None) -> None:
    """Put the errors of a service on the fields of the form; ``aliases`` names the field of a service key.

    ``SERVICE_KEYS`` hold for every form; a key whose field the form does not have goes to the top.
    """
    names = {**SERVICE_KEYS, **(aliases or {})}
    for field, texts in error.errors.items():
        field = names.get(field, field)
        target = field if field in form.fields else None
        for text in texts:
            form.add_error(target, text)
