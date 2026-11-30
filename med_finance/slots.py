"""The interface slots of the finance screens (#177): the panels other apps put on them through the core.

``med_finance`` declares two slots of the core (``skeleton.system.slots``) in ``ready()``; any app
fills them with ``contribute(SlotContribution(slot="med_finance.<slug>", ...))`` by name only,
without importing this app. The names, kinds and subjects are the public contract of the app
(``docs/service-api.md``): renaming one silently switches its contributions off.

| Slot | Kind | Subject | Where |
|---|---|---|---|
| ``med_finance.charge_panels`` | panel | ``charge_id`` | End of the charge page |
| ``med_finance.receipt_panels`` | panel | ``receipt_id`` | End of the receipt page (never on the printout) |

The subject is only the ``sysid``. The pages already require reading the cash desk (who does not
read it gets 404), so a panel shows only to who reads it; each contribution still authorizes what
it shows through its own app's service. The panels keep the page's own frame next to the panels of
``register_charge_panel`` and ``register_receipt_panel`` (``views._panels``), by ``order``.
"""

from __future__ import annotations

from django.utils.translation import gettext_lazy

from skeleton.system.slots import Slot

CHARGE_PANELS = "med_finance.charge_panels"
RECEIPT_PANELS = "med_finance.receipt_panels"

SLOTS = (
    Slot(
        name=CHARGE_PANELS,
        owner_app="med_finance",
        kind="panel",
        subject=("charge_id",),
        label=gettext_lazy("Painéis da conta"),
        description=gettext_lazy("Painéis no fim da página da conta."),
        audience="member",
        limit=12,
    ),
    Slot(
        name=RECEIPT_PANELS,
        owner_app="med_finance",
        kind="panel",
        subject=("receipt_id",),
        label=gettext_lazy("Painéis do recibo"),
        description=gettext_lazy("Painéis no fim da página do recibo; nunca na impressão."),
        audience="member",
        limit=12,
    ),
)
BY_NAME = {slot.name: slot for slot in SLOTS}


def declare_slots() -> None:
    """Called in ``ready()``: the two slots of the finance screens."""
    from skeleton.system.slots import declare_slot

    for slot in SLOTS:
        declare_slot(slot)
