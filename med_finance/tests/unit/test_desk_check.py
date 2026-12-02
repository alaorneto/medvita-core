"""The check of a cash session by method and the change of a cash payment (#214), without the database."""

from datetime import UTC, datetime

from ...forms import CloseSessionForm, PaymentForm
from ...models import Payment
from ...service_api import MethodCount, _conference, payment_info


def test_the_check_has_cash_first_and_each_method_received_or_informed():
    rows = _conference(25000, 24500, {"credit_card": 40000, "pix": 20000}, {"pix": 20000, "debit_card": 1000})
    assert rows == (
        MethodCount("cash", 25000, 24500, -500),
        MethodCount("pix", 20000, 20000, 0),
        MethodCount("debit_card", 0, 1000, 1000),
        MethodCount("credit_card", 40000, None, None),
    )


def test_a_session_closed_before_the_check_reads_only_its_cash():
    assert _conference(10000, 10000, {}, {}) == (MethodCount("cash", 10000, 10000, 0),)


def test_the_change_is_what_was_handed_over_beyond_the_amount():
    now = datetime.now(UTC)
    paid = Payment(amount=35000, tendered_amount=40000, method="cash", received_at=now, revision=1)
    exact = Payment(amount=35000, method="pix", received_at=now, revision=1)
    assert (payment_info(paid).amount, payment_info(paid).change) == (35000, 5000)
    assert (payment_info(exact).tendered_amount, payment_info(exact).change) == (None, 0)


def test_the_closing_form_asks_each_method_and_leaves_out_the_blank_ones():
    form = CloseSessionForm(
        {"counted_amount": "245,00", "counted_pix": "200,00", "counted_credit_card": ""},
        methods=("pix", "debit_card", "credit_card", "bank_transfer"),
    )
    assert form.is_valid(), form.errors
    assert form.counted_by_method() == (("pix", 20000),)
    assert str(form.fields["counted_pix"].label) == "Pix informado"
    assert [name for name, _span in form.sections[0][1]][-1] == "note"


def test_the_handed_over_cash_folds_away_for_the_other_methods():
    field = PaymentForm().fields["tendered_amount"]
    assert field.widget.attrs["data-payment-only"] == "cash" and not field.required
