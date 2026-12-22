"""Forms of the finance pages: format checks only; the rules live in FinanceService.

Amounts are typed in reais with a comma ("250,00") and converted to centavos with
``skeleton.common.money.parse``; never through a float.
"""

from __future__ import annotations

import re
from typing import Any

from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from applications.med_patients.service_api import MoneyField, PatientChoiceField, UnitInput
from skeleton.web.form_widgets import show_when

from .models import BillPayment, CashMovement, Payment


class Radios(forms.RadioSelect):
    """Radios whose field has an id to link to: the one of the first radio (the error summary uses it, #161)."""

    def id_for_label(self, id_, index=None):
        return super().id_for_label(id_, "0" if index is None else index)


class Boxes(forms.CheckboxSelectMultiple):
    """Checkboxes whose field has an id to link to: the one of the first box (the error summary uses it, #161)."""

    def id_for_label(self, id_, index=None):
        return super().id_for_label(id_, "0" if index is None else index)


def apply_service_errors(form: forms.Form, error: Any, rows: Any = ()) -> None:
    """The errors of the service on the fields; ``items.<n>.<field>`` goes to the field of the n-th row (#158)."""
    for name, messages in error.errors.items():
        target, field = form, name
        if name.startswith("items."):
            _items, index, field = (name.split(".", 2) + ["", ""])[:3]
            if index.isdigit() and int(index) < len(rows):
                target = rows[int(index)]
        field = field if field in target.fields else None
        for message in messages:
            if field is None and target is not form:
                target, field = form, None
            target.add_error(field, message)


class SetupForm(forms.Form):
    desk_name = forms.CharField(
        label=_("Nome do caixa"), max_length=120, required=False, help_text=_("Em branco, fica Caixa da recepção.")
    )
    price_list_name = forms.CharField(
        label=_("Nome da tabela de preços"),
        max_length=120,
        required=False,
        help_text=_("Em branco, fica Tabela particular."),
    )
    writer_groups = forms.MultipleChoiceField(label=_("Grupos que recebem no caixa"), required=False, widget=Boxes)
    reader_groups = forms.MultipleChoiceField(label=_("Grupos que só consultam"), required=False, widget=Boxes)
    price_manager_groups = forms.MultipleChoiceField(
        label=_("Grupos que alteram os preços"), required=False, widget=Boxes
    )

    sections = (
        (_("Caixa e tabela"), (("desk_name", 6), ("price_list_name", 6))),
        (_("Acesso"), (("writer_groups", 12), ("reader_groups", 12), ("price_manager_groups", 12))),
    )

    # The groups of the suite's access profiles each field comes with, checked (#181). Nobody only
    # reads by default: a reader group reads the cash desk too, which is for whoever receives.
    profile_defaults = {
        "writer_groups": ("med_patients.reception", "med_finance.finance"),
        "price_manager_groups": ("med_finance.finance",),
    }

    def __init__(self, *args, groups=(), **kwargs):
        super().__init__(*args, **kwargs)
        choices = [(str(group.sysid), group.name) for group in groups]
        for name in ("writer_groups", "reader_groups", "price_manager_groups"):
            self.fields[name].choices = choices


class OpenSessionForm(forms.Form):
    # The cash left in the drawer for change at opening (#214): not the cash in the drawer later on.
    opening_amount = MoneyField(
        label=_("Fundo de troco"),
        required=False,
        help_text=_("O dinheiro que já está na gaveta."),
    )

    sections = ((None, (("opening_amount", 12),)),)

    def __init__(self, *args: Any, last_closing: str = "", **kwargs: Any) -> None:
        """``last_closing`` says what the last closing counted (#465), beside the field it helps to fill."""
        super().__init__(*args, **kwargs)
        if last_closing:
            field = self.fields["opening_amount"]
            field.help_text = f"{field.help_text} {last_closing}"


class MovementForm(forms.Form):
    # No option checked: a supply taken for a withdrawal puts the money the wrong way (#161).
    kind = forms.ChoiceField(
        label=_("Movimento"),
        # Which way the money goes (#465): a supply taken for a withdrawal puts it the wrong way.
        choices=(
            (CashMovement.Kind.SUPPLY.value, _("Suprimento: entra dinheiro na gaveta")),
            (CashMovement.Kind.WITHDRAWAL.value, _("Sangria: sai dinheiro da gaveta")),
        ),
        widget=Radios,
        error_messages={"required": _("Escolha suprimento ou sangria.")},
    )
    amount = MoneyField(label=_("Valor"), min_amount=1)
    reason = forms.CharField(label=_("Motivo"), max_length=200)

    sections = ((None, (("kind", 12), ("amount", 3), ("reason", 9))),)


# The methods the closing checks besides cash, always offered (#214); the service's CHECKED_METHODS.
CHECKED_METHODS = ("pix", "debit_card", "credit_card")


# Where the total of each method is read (#465).
COUNT_FROM = {
    "pix": _("O total do extrato do banco."),
    "debit_card": _("O total da maquininha."),
    "credit_card": _("O total da maquininha."),
}


class CloseSessionForm(forms.Form):
    """The cash counted and, for each other method (#214), the total of the statement or the card machine.

    ``methods`` are the methods other than cash to check: Pix and the cards always, and any other the
    session received. A method left blank is not checked; cash is always counted.
    """

    counted_amount = MoneyField(label=_("Dinheiro contado"), help_text=_("Com o fundo de troco."))
    note = forms.CharField(label=_("Observação"), max_length=300, required=False)

    sections = ((None, (("counted_amount", 3), ("note", 9))),)

    def __init__(self, *args: Any, methods: Any = CHECKED_METHODS, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        labels = dict(Payment.Method.choices)
        self.methods = tuple(method for method in methods if method in labels and method != Payment.Method.CASH)
        for method in self.methods:
            self.fields[f"counted_{method}"] = MoneyField(
                label=labels[method],
                required=False,
                help_text=COUNT_FROM.get(method, _("O total recebido nesta forma.")),
            )
        # The note goes last; the amounts share the rows of the 12-column grid.
        self.fields["note"] = self.fields.pop("note")
        names = ["counted_amount", *(f"counted_{method}" for method in self.methods)]
        spans = {4: [3, 3, 3, 3], 5: [4, 4, 4, 6, 6], 6: [4, 4, 4, 4, 4, 4]}.get(len(names))
        if spans is None:
            spans = [12 // len(names)] * len(names) if 12 % len(names) == 0 else [12] * len(names)
        self.sections = ((None, (*zip(names, spans, strict=True), ("note", 12))),)

    def counted_by_method(self) -> tuple[tuple[str, int], ...]:
        """The amounts informed for the other methods, as the service takes them; blank ones are left out."""
        return tuple(
            (method, self.cleaned_data[f"counted_{method}"])
            for method in self.methods
            if self.cleaned_data.get(f"counted_{method}") is not None
        )


class AppointmentField(forms.ChoiceField):
    """The appointment a new charge bills (#213): any appointment id goes to the service, which decides.

    The list shows the patient's appointments seen and not billed; one billed meanwhile, in another tab,
    comes back from the service with the charge it has, not with "escolha inválida".
    """

    def validate(self, value: Any) -> None:
        import uuid

        forms.Field.validate(self, value)
        if value:
            try:
                uuid.UUID(str(value))
            except ValueError:
                raise ValidationError(_("Escolha uma consulta da lista.")) from None


class ChargeForm(forms.Form):
    """Who pays the charge; its lines are ``TableItemForm`` or ``FreeItemForm`` rows (#132)."""

    payer_name = forms.CharField(
        label=_("Nome"),
        max_length=200,
        required=False,
        help_text=_("Em branco, sai no nome do paciente."),
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
    )
    payer_document = forms.CharField(
        label=_("CPF ou CNPJ"),
        max_length=18,
        required=False,
        help_text=_("Só números; a pontuação entra sozinha."),
        widget=forms.TextInput(
            attrs={
                "inputmode": "numeric",
                "autocomplete": "off",
                "spellcheck": "false",
                "data-mask": "tax-id",
                "placeholder": "000.000.000-00 ou 00.000.000/0000-00",
            }
        ),
    )

    appointment = AppointmentField(
        label=_("Consulta ligada à conta"),
        required=False,
        help_text=_("A consulta realizada que esta conta cobra; em branco, a conta fica sem consulta."),
    )

    sections = (
        (_("Quem paga"), (("payer_name", 8), ("payer_document", 4))),
        (_("Origem"), (("appointment", 12),)),
    )

    def __init__(self, *args: Any, appointments: Any = (), **kwargs: Any) -> None:
        from django.utils import timezone

        super().__init__(*args, **kwargs)
        choices = [("", _("Sem consulta"))]
        for item in appointments:
            local = timezone.localtime(item.starts_at)
            label = f"{item.code} · {local:%d/%m/%Y %H:%M}"
            if item.professional_name:
                label += f" · {item.professional_name}"
            choices.append((str(item.appointment_id), label))
        self.fields["appointment"].choices = choices
        if len(choices) == 1 and not (self.is_bound and self.data.get("appointment")):
            # No appointment to choose: the field leaves the page (and the reading of the charge). One
            # posted stays, so the service says why it does not bill it (billed meanwhile, #213).
            del self.fields["appointment"]
            self.sections = ((_("Quem paga"), (("payer_name", 8), ("payer_document", 4))),)


# The most lines of one charge, as FinanceService.create_charge accepts them.
MAX_ITEMS = 50


class TableItemForm(forms.Form):
    """A line priced by the desk's price list: the code, the quantity and a discount."""

    code = forms.ChoiceField(label=_("Item da tabela de preços"))
    quantity = forms.IntegerField(label=_("Quantidade"), min_value=1, max_value=1000, initial=1)
    discount_amount = MoneyField(label=_("Desconto"), required=False)

    sections = ((None, (("code", 6), ("quantity", 3), ("discount_amount", 3))),)

    def __init__(self, *args: Any, prices: Any = (), **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["code"].choices = [
            ("", "—"),
            *((item.code, f"{item.code} · {item.description}") for item in prices),
        ]


class FreeItemForm(forms.Form):
    """A line typed by hand: what it is, its price, the quantity and a discount."""

    description = forms.CharField(label=_("Descrição"), max_length=200)
    unit_amount = MoneyField(label=_("Valor"))
    quantity = forms.IntegerField(label=_("Quantidade"), min_value=1, max_value=1000, initial=1)
    discount_amount = MoneyField(label=_("Desconto"), required=False)

    sections = ((None, (("description", 12), ("unit_amount", 4), ("quantity", 4), ("discount_amount", 4))),)

    def __init__(self, *args: Any, prices: Any = (), **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)


# The payment methods with an authorization code, and the one paid in installments (#132).
AUTHORIZED_METHODS = (Payment.Method.DEBIT_CARD.value, Payment.Method.CREDIT_CARD.value)
INSTALLMENT_METHODS = (Payment.Method.CREDIT_CARD.value,)


class PaymentForm(forms.Form):
    """Installments and authorization code belong to the cards (#132).

    The app's optional script folds them away for the other methods (and does not send them);
    without it every field shows and the service refuses installments outside the credit card.
    """

    method = forms.ChoiceField(
        label=_("Forma de pagamento"),
        choices=Payment.Method.choices,
        widget=forms.Select(attrs={"data-payment-method": ""}),
    )
    amount = MoneyField(label=_("Valor"), min_amount=1)
    installments = forms.IntegerField(
        label=_("Parcelas"),
        min_value=1,
        max_value=24,
        initial=1,
        required=False,
        help_text=_("Só o cartão de crédito é parcelado."),
        widget=forms.NumberInput(attrs={"data-payment-only": " ".join(INSTALLMENT_METHODS)}),
    )
    authorization_code = forms.CharField(
        label=_("Código de autorização"),
        max_length=40,
        required=False,
        help_text=_("Só nos cartões: o código do comprovante da maquininha."),
        widget=forms.TextInput(
            attrs={"autocomplete": "off", "spellcheck": "false", "data-payment-only": " ".join(AUTHORIZED_METHODS)}
        ),
    )

    # The change (#214): what the patient handed over in cash; the payment is the amount above.
    tendered_amount = MoneyField(
        label=_("Valor entregue"),
        required=False,
        min_amount=1,
        help_text=_("Só no dinheiro, para calcular o troco."),
        widget=forms.TextInput(
            attrs={
                "inputmode": "decimal",
                "autocomplete": "off",
                "placeholder": "0,00",
                "data-payment-only": Payment.Method.CASH.value,
                # The optional script says the change as it is typed (#465); the server calculates it again.
                "data-change-label": _("Troco"),
            }
        ),
    )

    sections = (
        (
            None,
            (
                ("method", 6),
                ("amount", 3),
                ("installments", 3),
                ("tendered_amount", 6),
                ("authorization_code", 6),
            ),
        ),
    )

    def clean_installments(self) -> int:
        # Not sent when the script folds the field away: a single installment.
        return self.cleaned_data.get("installments") or 1


class ChargesFilterForm(forms.Form):
    """The filter of the charges list, in the query string: a wrong date is told on its field, never a 404 (#159)."""

    status = forms.ChoiceField(label=_("Situação"), required=False)
    due_from = forms.DateField(
        label=_("Vencimento de"),
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        error_messages={"invalid": _("Informe uma data válida.")},
    )
    due_to = forms.DateField(
        label=_("Vencimento até"),
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        error_messages={"invalid": _("Informe uma data válida.")},
    )

    def __init__(self, *args: Any, statuses: Any = (), **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["status"].choices = [("", _("Todas")), *statuses]

    def clean(self) -> dict[str, Any]:
        data = super().clean()
        first, last = data.get("due_from"), data.get("due_to")
        if first and last and first > last:
            self.add_error("due_to", _("Use uma data igual ou depois de “Vencimento de”."))
        return data

    def value(self, name: str) -> Any:
        """The value of a field when it is right; a wrong one does not filter."""
        return self.cleaned_data.get(name) if name not in self.errors else None


class ReportPeriodForm(forms.Form):
    """The period of the receipts report (#216), in the query string: two dates, nothing about a patient.

    A wrong date, an end before the start or more than 366 days is told on the field, with status 400.
    """

    start = forms.DateField(
        label=_("De"),
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        error_messages={"invalid": _("Informe uma data válida."), "required": _("Informe o início do período.")},
    )
    end = forms.DateField(
        label=_("Até"),
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        error_messages={"invalid": _("Informe uma data válida."), "required": _("Informe o fim do período.")},
    )

    # The service's REPORT_MAX_DAYS.
    MAX_DAYS = 366

    def clean(self) -> dict[str, Any]:
        data = super().clean()
        first, last = data.get("start"), data.get("end")
        if first and last:
            if last < first:
                self.add_error("end", _("Use uma data igual ou depois de “De”."))
            elif (last - first).days + 1 > self.MAX_DAYS:
                self.add_error("end", _("Use um período de até %(days)s dias.") % {"days": self.MAX_DAYS})
        return data


class AccountStatementForm(ReportPeriodForm):
    """Account and period selector of the ledger account statement (#246)."""

    account = forms.ChoiceField(
        label=_("Conta"),
        error_messages={
            "required": _("Escolha uma conta."),
            "invalid_choice": _("Escolha uma conta do plano de contas."),
        },
    )

    def __init__(self, *args: Any, accounts: Any = (), **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["account"].choices = [
            ("", _("Escolha uma conta")),
            *((str(item.sysid), f"{item.code} · {item.name}") for item in accounts),
        ]
        # Place the account selector before the period fields in the filter bar.
        self.order_fields(["account", "start", "end"])


class ReceiptSearchForm(forms.Form):
    """The search of receipts (#215), sent by POST: the patient's name or CPF never lands in the URL."""

    q = forms.CharField(
        label=_("Número do recibo ou paciente"),
        max_length=100,
        required=False,
        help_text=_("O número, como 2026/000003, ou o nome, o CPF, o código ou o telefone do paciente."),
        widget=forms.TextInput(attrs={"type": "search", "autocomplete": "off", "spellcheck": "false"}),
    )
    issued_from = forms.DateField(
        label=_("Emitido de"),
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        error_messages={"invalid": _("Informe uma data válida.")},
    )
    issued_to = forms.DateField(
        label=_("Emitido até"),
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        error_messages={"invalid": _("Informe uma data válida.")},
    )

    def clean_q(self) -> str:
        return self.cleaned_data["q"].strip()

    def clean(self) -> dict[str, Any]:
        data = super().clean()
        first, last = data.get("issued_from"), data.get("issued_to")
        if first and last and first > last:
            self.add_error("issued_to", _("Use uma data igual ou depois de “Emitido de”."))
        return data


class ReasonForm(forms.Form):
    """The reason of a confirmation, as long as the service takes for that action (#158)."""

    def __init__(self, *args: Any, limit: int = 200, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["reason"] = forms.CharField(
            label=_("Motivo"),
            max_length=limit,
            error_messages={
                "required": _("Informe o motivo."),
                "max_length": _("Use até %(limit)s caracteres.") % {"limit": limit},
            },
        )

    def error(self) -> str:
        """The one message of the refused reason, for the confirmation page."""
        return " ".join(self.errors.get("reason", ()))


class WriteOffForm(forms.Form):
    """What will not be received of a charge and why (#468); it comes with the whole balance."""

    amount = MoneyField(label=_("Valor a baixar"), min_amount=1)
    reason = forms.CharField(
        label=_("Motivo"),
        max_length=200,
        help_text=_("Não escreva dados de saúde."),
        error_messages={"required": _("Informe o motivo."), "max_length": _("Use até 200 caracteres.")},
    )
    sections = ((None, (("amount", 4), ("reason", 8))),)


class PriceForm(forms.Form):
    code = forms.CharField(
        label=_("Código"),
        max_length=40,
        help_text=_("Um nome curto para o item, como curativo. Não muda depois e não se repete na tabela."),
        widget=forms.TextInput(attrs={"spellcheck": "false", "autocapitalize": "none", "placeholder": "curativo"}),
    )
    description = forms.CharField(label=_("Descrição"), max_length=200)
    amount = MoneyField(label=_("Valor"))

    sections = ((None, (("code", 3), ("description", 6), ("amount", 3))),)


class SetupPricesForm(forms.Form):
    """The step "Preços" of the clinic setup (#242): one amount per billing code of the agenda still unpriced.

    ``codes`` are pairs (billing code, name of the appointment type); each becomes a field
    ``price_<n>`` labelled with the type's name. The step asks for all of them: the clinic is
    ready to charge only when every private appointment type has its price.
    """

    def __init__(self, *args: Any, codes: tuple[tuple[str, str], ...] = (), **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.codes = {f"price_{index}": item for index, item in enumerate(codes)}
        for name, (_code, label) in self.codes.items():
            self.fields[name] = MoneyField(
                label=label,
                min_amount=1,
                help_text=_("Em reais, como 250,00."),
            )
        self.sections = ((None, tuple((name, 6) for name in self.codes)),)

    def priced(self) -> tuple[tuple[str, tuple[str, str]], ...]:
        """The field names with their (code, label), in the order shown."""
        return tuple(self.codes.items())


class PriceChangeForm(forms.Form):
    """A new price of an item from a day on (#212); the charges already created keep theirs."""

    amount = MoneyField(label=_("Novo valor"))
    valid_from = forms.DateField(
        label=_("Vale a partir de"),
        help_text=_("As contas criadas antes desta data ficam com o preço que tinham."),
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        error_messages={"invalid": _("Informe uma data válida.")},
    )

    sections = ((None, (("amount", 6), ("valid_from", 6))),)


class PricesAdjustForm(forms.Form):
    """ "Reajustar vários preços" (#463): the percentage that fills the new prices, the day and a row per item.

    ``items`` are the ``PriceItemInfo`` shown. A row has a box, the revision and the new price: the page
    calculates it from the percentage, and it is typed over when the clinic wants another.
    """

    ROUNDING = ((1, _("Sem arredondar")), (100, _("R$ 1,00")), (500, _("R$ 5,00")), (1000, _("R$ 10,00")))

    percent = forms.DecimalField(
        label=_("Aumento"),
        required=False,
        localize=True,
        min_value=-90,
        max_value=500,
        decimal_places=2,
        widget=UnitInput(unit="%", mask="decimal", decimals=2, example="8,00", range_text=""),
        help_text=_("Para baixar os preços, use o sinal de menos."),
    )
    rounding = forms.TypedChoiceField(label=_("Arredondar para"), choices=ROUNDING, coerce=int, initial=500)
    valid_from = PriceChangeForm.base_fields["valid_from"]

    sections = ((None, (("percent", 4), ("rounding", 4), ("valid_from", 4))),)

    def __init__(self, *args: Any, items: tuple[Any, ...] = (), **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["valid_from"].help_text = ""  # The page says above the form that charges do not change.
        self.items = {item.sysid.hex: item for item in items}
        for key, item in self.items.items():
            self.fields[f"on_{key}"] = forms.BooleanField(
                label=_("Reajustar %(item)s") % {"item": item.description}, required=False, initial=True
            )
            self.fields[f"amount_{key}"] = MoneyField(
                label=_("Preço novo de %(item)s") % {"item": item.description},
                required=False,
                help_text="",
                initial=item.amount,
            )
            self.fields[f"revision_{key}"] = forms.IntegerField(
                required=False, initial=item.revision, widget=forms.HiddenInput()
            )

    @property
    def rows(self) -> list[dict[str, Any]]:
        return [
            {
                "item": item,
                "on": self[f"on_{key}"],
                "amount": self[f"amount_{key}"],
                "revision": self[f"revision_{key}"],
            }
            for key, item in self.items.items()
        ]

    def chosen(self) -> list[tuple[Any, int | None, int | None]]:
        """The ticked items with the new amount and the revision the page had."""
        return [
            (item, self.cleaned_data.get(f"amount_{key}"), self.cleaned_data.get(f"revision_{key}"))
            for key, item in self.items.items()
            if self.cleaned_data.get(f"on_{key}")
        ]


class DeskNameForm(forms.Form):
    """The name of a cash desk (#239): its own page in Configurações › Financeiro › Caixas."""

    name = forms.CharField(label=_("Nome do caixa"), max_length=120)

    sections = ((None, (("name", 12),)),)


# ------------------------------------------------------------------------------ accounts payable


def _date_widget() -> forms.DateInput:
    return forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


DATE_ERRORS = {"invalid": _("Informe uma data válida.")}


class PayablesSetupForm(forms.Form):
    """The step "Contas a pagar" of the clinic setup (#230): the Financeiro checked by default."""

    wallet_name = forms.CharField(
        label=_("Nome"), max_length=120, required=False, help_text=_("Em branco, fica Contas a pagar.")
    )
    writer_groups = forms.MultipleChoiceField(label=_("Grupos que lançam e pagam"), required=False, widget=Boxes)
    reader_groups = forms.MultipleChoiceField(label=_("Grupos que só consultam"), required=False, widget=Boxes)

    sections = (
        (_("Contas a pagar"), (("wallet_name", 6),)),
        (_("Acesso"), (("writer_groups", 12), ("reader_groups", 12))),
    )

    # Only the Financeiro: the reception, who works at the desk, does not see the clinic's expenses.
    profile_defaults = {"writer_groups": ("med_finance.finance",)}

    def __init__(self, *args, groups=(), **kwargs):
        super().__init__(*args, **kwargs)
        choices = [(str(group.sysid), group.name) for group in groups]
        for name in ("writer_groups", "reader_groups"):
            self.fields[name].choices = choices


class SupplierForm(forms.Form):
    name = forms.CharField(
        label=_("Nome ou razão social"), max_length=200, widget=forms.TextInput(attrs={"autocomplete": "off"})
    )
    document = forms.CharField(
        label=_("CPF ou CNPJ"),
        max_length=18,
        required=False,
        widget=forms.TextInput(attrs={"inputmode": "numeric", "autocomplete": "off", "spellcheck": "false"}),
    )
    pix_key = forms.CharField(
        label=_("Chave Pix"),
        max_length=140,
        required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off", "spellcheck": "false"}),
    )
    phone = forms.CharField(
        label=_("Telefone"),
        max_length=30,
        required=False,
        widget=forms.TextInput(attrs={"type": "tel", "autocomplete": "off"}),
    )
    email = forms.EmailField(
        label=_("E-mail"),
        max_length=200,
        required=False,
        widget=forms.EmailInput(attrs={"autocomplete": "off", "spellcheck": "false"}),
    )
    note = forms.CharField(
        label=_("Observação"), max_length=300, required=False, widget=forms.TextInput(attrs={"autocomplete": "off"})
    )

    sections = (
        (_("Fornecedor"), (("name", 8), ("document", 4))),
        (_("Contato e pagamento"), (("pix_key", 4), ("phone", 4), ("email", 4), ("note", 12))),
    )


class BillForm(forms.Form):
    """A new bill to pay (#231, #466): how it is paid comes first, and the rest follows the answer.

    Once, in N installments month by month (#232), or every month (a recurrence). The fields of the other
    answers hide (``show_when``) and are ignored. Sent without ``mode``, more than one installment is
    "installments", as before 0.32.0.
    """

    ONCE, INSTALLMENTS, MONTHLY = "once", "installments", "monthly"
    MODES = ((ONCE, _("Uma vez")), (INSTALLMENTS, _("Parcelada")), (MONTHLY, _("Todo mês")))
    # What the amount and the date are, for each answer: the page swaps the labels.
    AMOUNT_LABELS = {ONCE: _("Valor"), INSTALLMENTS: _("Valor total"), MONTHLY: _("Valor de cada conta")}
    DATE_LABELS = {ONCE: _("Vencimento"), INSTALLMENTS: _("Primeiro vencimento"), MONTHLY: _("Primeira conta")}

    mode = forms.ChoiceField(label=_("Como a conta se paga"), choices=MODES, widget=Radios)
    supplier = forms.ChoiceField(label=_("Fornecedor"))
    description = forms.CharField(label=_("Descrição"), max_length=190)
    category = forms.ChoiceField(label=_("Categoria"))
    amount = MoneyField(label=_("Valor"), min_amount=1)
    # Required only for who pays in installments: hidden, the browser does not ask it and ``clean`` ignores it.
    installments = forms.IntegerField(label=_("Número de parcelas"), min_value=1, max_value=120, initial=2)
    day_of_month = forms.IntegerField(
        label=_("Dia do vencimento"),
        min_value=1,
        max_value=31,
        required=False,
        help_text=_("Em branco, o da primeira conta."),
    )
    due_date = forms.DateField(label=_("Vencimento"), widget=_date_widget(), error_messages=DATE_ERRORS)
    interval_months = forms.IntegerField(
        label=_("A cada quantos meses"), min_value=1, max_value=12, required=False, initial=1
    )
    end_date = forms.DateField(
        label=_("Até quando"),
        required=False,
        widget=_date_widget(),
        error_messages=DATE_ERRORS,
        help_text=_("Em branco, sem data para acabar."),
    )
    document_number = forms.CharField(label=_("Número da nota ou do boleto"), max_length=60, required=False)
    issue_date = forms.DateField(
        label=_("Emissão"),
        required=False,
        widget=_date_widget(),
        error_messages=DATE_ERRORS,
        help_text=_("Em branco, hoje."),
    )
    barcode = forms.CharField(
        label=_("Linha digitável"),
        max_length=60,
        required=False,
        widget=forms.TextInput(attrs={"inputmode": "numeric", "autocomplete": "off", "spellcheck": "false"}),
    )
    note = forms.CharField(label=_("Observação"), max_length=300, required=False)

    sections = (
        (None, (("mode", 12),)),
        (_("Conta"), (("supplier", 6), ("category", 6), ("description", 12))),
        (
            _("Valor e vencimento"),
            (
                ("amount", 4),
                ("installments", 4),
                ("day_of_month", 4),
                ("due_date", 4),
                ("interval_months", 4),
                ("end_date", 4),
            ),
        ),
        (_("Documento"), (("document_number", 6), ("issue_date", 6), ("barcode", 12), ("note", 12))),
    )

    def __init__(self, *args: Any, suppliers: Any = (), categories: Any = (), **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["supplier"].choices = [("", _("Escolha o fornecedor")), *suppliers]
        self.fields["category"].choices = [("", _("Escolha a categoria")), *categories]
        controller = self.add_prefix("mode")
        show_when(self.fields["installments"], controller, self.INSTALLMENTS)
        for name in ("day_of_month", "interval_months", "end_date"):
            show_when(self.fields[name], controller, self.MONTHLY)
        for name in ("document_number", "issue_date", "barcode", "note"):
            show_when(self.fields[name], controller, self.ONCE, self.INSTALLMENTS)
        self.shown_mode = self._mode()
        self.fields["amount"].label = self.AMOUNT_LABELS[self.shown_mode]
        self.fields["due_date"].label = self.DATE_LABELS[self.shown_mode]
        if self.is_bound and not self.data.get(controller):
            # The radios come back marked as the bill was understood.
            self.data = self.data.copy()
            self.data[controller] = self.shown_mode

    def _mode(self) -> str:
        """The answer sent or the one the page opens on; without one, what the number of installments says."""
        if not self.is_bound:
            chosen = self.initial.get("mode")
        else:
            chosen = self.data.get(self.add_prefix("mode"))
            count = str(self.data.get(self.add_prefix("installments")) or "")
            if not chosen and count.isdigit() and int(count) > 1:
                return self.INSTALLMENTS
        return chosen if chosen in dict(self.MODES) else self.ONCE

    def clean_barcode(self) -> str:
        return re.sub(r"\D", "", self.cleaned_data["barcode"])

    def clean(self) -> dict[str, Any]:
        data = super().clean()
        mode = data["mode"] = self.shown_mode
        if mode != self.INSTALLMENTS:
            self.errors.pop("installments", None)
            data["installments"] = 1
        if mode == self.MONTHLY:
            for name in ("document_number", "issue_date", "barcode", "note"):
                self.errors.pop(name, None)
            if not data.get("day_of_month") and data.get("due_date") and "day_of_month" not in self.errors:
                data["day_of_month"] = data["due_date"].day
            data["interval_months"] = data.get("interval_months") or 1
        else:
            for name in ("day_of_month", "interval_months", "end_date"):
                self.errors.pop(name, None)
        return data


class BillPaymentForm(forms.Form):
    """A payment of a bill (#231): cash comes out of the open cash desk."""

    method = forms.ChoiceField(label=_("Forma de pagamento"), choices=BillPayment.Method.choices)
    amount = MoneyField(label=_("Valor"), min_amount=1, help_text=_("Até o que falta pagar. Em reais, como 1.250,00."))
    interest_amount = MoneyField(label=_("Juros e multa"), required=False)
    discount_amount = MoneyField(label=_("Desconto"), required=False)
    paid_on = forms.DateField(
        label=_("Pago em"),
        required=False,
        widget=_date_widget(),
        error_messages=DATE_ERRORS,
        help_text=_("Em branco, hoje."),
    )

    sections = ((None, (("method", 4), ("amount", 4), ("paid_on", 4), ("interest_amount", 4), ("discount_amount", 4))),)

    def clean_interest_amount(self) -> int:
        return self.cleaned_data.get("interest_amount") or 0

    def clean_discount_amount(self) -> int:
        return self.cleaned_data.get("discount_amount") or 0


class BillsPaymentForm(forms.Form):
    """How and when the bills marked in the list are paid (#466): asked once for all of them."""

    method = BillPaymentForm.base_fields["method"]
    paid_on = BillPaymentForm.base_fields["paid_on"]

    sections = ((None, (("method", 6), ("paid_on", 6))),)


class BillPaymentRowForm(forms.Form):
    """What is paid of one of the marked bills (#466), in its row; ``revision`` is the bill as it was shown."""

    amount = MoneyField(label=_("Valor pago"), min_amount=1, help_text="")
    interest_amount = MoneyField(label=_("Juros e multa"), required=False, help_text="")
    revision = forms.IntegerField(min_value=1, widget=forms.HiddenInput)

    def clean_interest_amount(self) -> int:
        return self.cleaned_data.get("interest_amount") or 0


class BillsFilterForm(ChargesFilterForm):
    """The filter of the bills list, in the query string: dates, status, category; never a supplier's name."""

    category = forms.ChoiceField(label=_("Categoria"), required=False)

    def __init__(self, *args: Any, categories: Any = (), **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["category"].choices = [("", _("Todas")), *categories]


class RecurrenceAmountForm(forms.Form):
    """The new amount of a bill that repeats (#466): the bills already created keep theirs."""

    amount = MoneyField(label=_("Novo valor"), min_amount=1)


class PatientPickForm(forms.Form):
    """The patient of a new charge (#378): searched on the server as the person types, sent by ``GET``.

    Only the patient's ``sysid`` goes in the address, as the links of the list did; the term goes by
    ``POST`` to the route of the patients app and never into the URL.
    """

    def __init__(self, *args: Any, organization_id: Any, actor: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["patient"] = PatientChoiceField(
            organization_id=organization_id,
            actor=actor,
            help_text=_("Digite o nome, o CPF, o código ou o telefone e escolha na lista."),
        )
