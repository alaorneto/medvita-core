"""The finance fields show an example and say what to type (#159). No database."""

from ...forms import ChargeForm, ChargesFilterForm, MoneyField, PaymentForm, SetupForm


def test_amounts_show_the_format():
    html = str(PaymentForm()["amount"])
    assert 'placeholder="0,00"' in html
    assert MoneyField().help_text == "Em reais, com vírgula nos centavos."


def test_labels_hold_no_instruction():
    assert ChargeForm()["payer_name"].label == "Pagador"
    assert ChargeForm()["payer_name"].help_text == "Em branco, a conta sai no nome do paciente."
    assert PaymentForm()["installments"].label == "Parcelas"
    assert PaymentForm()["authorization_code"].label == "Código de autorização"
    assert "(opcional)" not in str(ChargeForm()["payer_name"].label)
    assert SetupForm()["desk_name"].help_text == "Em branco, fica Caixa da recepção."


def test_the_filter_tells_a_wrong_date_and_an_inverted_period():
    wrong = ChargesFilterForm({"due_from": "2026-13-01"})
    assert not wrong.is_valid() and wrong.errors["due_from"] == ["Informe uma data válida."]
    inverted = ChargesFilterForm({"due_from": "2026-03-10", "due_to": "2026-03-01"})
    assert not inverted.is_valid() and "Vencimento de" in inverted.errors["due_to"][0]
    assert inverted.value("due_from").isoformat() == "2026-03-10" and inverted.value("due_to") is None
