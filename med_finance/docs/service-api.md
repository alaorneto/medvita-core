# API de serviços: Financeiro

Referência de `FinanceService` (`applications.med_finance.service_api`). O contrato geral está na [API de serviços do núcleo](https://github.com/alaorneto/skeleton/blob/v0.18.0/docs/service-api.md).

## Visão geral

`FinanceService` dá às outras apps e às superfícies desta app os preços, os caixas, as contas, os pagamentos e os recibos da organização atual, com a autorização do ator do contexto. Todos os métodos exigem a app ativa (`Unavailable`), contexto de organização e `actor` igual ao do contexto. Comandos rodam num savepoint da transação do chamador. Registro inexistente, de outra organização ou ilegível respondem o mesmo `NotFound`. Valores são inteiros de centavos.

## Dependência

`app_id`: `io.medvita.finance`. Faixa no manifesto do consumidor: a versão corrente da suíte, `>=0.1.0,<0.2.0` na primeira linha. Importe só o módulo `service_api` desta app.

<!-- BEGIN GENERATED: tools/service_reference.py -->

## Serviços

### `FinanceService`

#### `add_item(*, actor, charge_id, item, expected_revision) -> ChargeDetail`

Add a line to a draft charge, with CAS on the charge.

- **Autorização:** alteração no caixa.
- **Erros:** NotFound; Forbidden; InvalidInput; Conflict("not_draft") ou Conflict("stale_revision").
- **Efeitos:** grava o item e recalcula o total.

#### `add_movement(*, actor, session_id, kind, amount, reason, idempotency_key) -> MovementInfo`

Record a supply or a withdrawal of cash in an open session and post it to the ledger.

- **Autorização:** alteração no caixa.
- **Erros:** NotFound; Forbidden; InvalidInput para tipo, valor ou motivo inválidos; Conflict("session_closed"); Conflict("insufficient_cash") para sangria maior que o dinheiro esperado; Conflict("ledger_rejected") quando o livro recusa (período travado, chave sem conta).
- **Efeitos:** grava o movimento e o lançamento no livro (regra ``med_finance.cash_supply`` ou ``cash_withdrawal``). A mesma chave devolve o já gravado.

#### `add_price_item(*, actor, code, description, amount, price_list_id=None, idempotency_key) -> PriceItemInfo`

Add an item to a price list (the default one when not informed).

- **Autorização:** alteração na tabela de preços.
- **Erros:** NotFound; Forbidden; InvalidInput com o nome do campo; Conflict("duplicate_code") para código que a tabela já tem, ativo ou não, com a mensagem que diz o código.
- **Efeitos:** grava o item. A mesma chave devolve o já gravado.

#### `appointment_billing(*, actor, appointment_id) -> AppointmentBilling`

What "Receber" of the appointment would bill, before billing it (#213).

- **Autorização:** leitura da consulta (a agenda) e de um caixa.
- **Erros:** NotFound para consulta ilegível ou para quem não lê caixa nenhum.
- **Efeitos:** nenhum.

#### `cancel_charge(*, actor, charge_id, reason, expected_revision) -> ChargeDetail`

Cancel a charge without registered payments (reverse them first); its title is cancelled.

- **Autorização:** alteração no caixa.
- **Erros:** NotFound; Forbidden; InvalidInput sem motivo; Conflict("has_payments"), Conflict("cancelled"), Conflict("stale_revision") ou Conflict("ledger_rejected").
- **Efeitos:** grava a situação, o motivo, quando e quem cancelou, cancela o título no livro e publica ``charge_cancelled``.

#### `change_price(*, actor, item_id, amount, valid_from, idempotency_key) -> PriceItemInfo`

Give a price item a new amount from a day on (#212); the price before it keeps its days.

- **Autorização:** alteração na tabela de preços.
- **Erros:** NotFound; Forbidden; InvalidInput para valor negativo ou acima do limite, ou para vigência que não é data ou que vem antes da última vigência do item.
- **Efeitos:** grava a vigência no histórico do item. A mesma chave devolve o item sem gravar de novo.

#### `charge(*, actor, charge_id) -> ChargeDetail`

One charge with its items.

- **Autorização:** leitura do caixa.
- **Erros:** NotFound para conta inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `charge_appointment(*, actor, charge_id) -> ChargeAppointmentInfo | None`

The appointment the charge came from, with its date and professional, or ``None`` (#213).

- **Autorização:** leitura do caixa (e a da agenda para o que vem dela).
- **Erros:** NotFound para conta inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `charge_for_appointment(*, actor, appointment_id, confirm=True, idempotency_key) -> ChargeDetail`

The charge of a private appointment, created on first use from its billing code and the desk's price list.

- **Autorização:** leitura da consulta e do paciente; alteração no caixa padrão.
- **Erros:** NotFound; Forbidden; InvalidInput("not_private") para convênio ou cortesia, InvalidInput para consulta cancelada ou sem preço ativo para o código de cobrança.
- **Efeitos:** os de ``create_charge``.

#### `charge_panels(*, actor, charge_id) -> tuple[PanelInfo, ...]`

The panels other apps add to the charge page, in order; only active apps.

- **Autorização:** leitura do caixa; cada painel lê o que mostra pelo serviço da app dele.
- **Erros:** NotFound para conta inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `charges(*, actor, patient_id=None, status=None, desk_id=None, start=None, end=None, outstanding=False, cursor=None, page_size=50, patient_ids=None, code='') -> Page[ChargeInfo]`

Charges of the desks the actor reads, newest first, by patient, status, desk, due date or balance to receive.

- **Autorização:** leitura de cada caixa.
- **Erros:** InvalidInput para situação, datas, ``outstanding``, pacientes, número, cursor ou tamanho inválidos.
- **Efeitos:** nenhum.

#### `charges_for_origin(*, actor, origin_app, origin_key) -> tuple[ChargeInfo, ...]`

The charge another app created for one of its records (an appointment, for example).

- **Autorização:** leitura do caixa.
- **Erros:** nenhum além do contrato.
- **Efeitos:** nenhum.

#### `close_session(*, actor, session_id, counted_amount, expected_revision, note='', counted_by_method=()) -> SessionInfo`

Close a session with the counted cash and the amounts of the other methods; the differences are recorded.

- **Autorização:** alteração no caixa.
- **Erros:** NotFound; Forbidden para quem só lê o caixa; InvalidInput para valor, observação ou forma inválida, repetida ou em dinheiro em ``counted_by_method``; Conflict("session_closed") ou Conflict("stale_revision").
- **Efeitos:** grava quem fechou, quando, valor contado, esperado e diferença do dinheiro e o esperado e o informado das outras formas; a sessão fechada não recebe pagamento nem movimento.

#### `closing_check(*, actor, session_id, counted_amount, counted_by_method=()) -> ClosingCheck`

What closing the session with these amounts would record, without closing it (#214).

- **Autorização:** leitura do caixa.
- **Erros:** NotFound para sessão ilegível; InvalidInput como em ``close_session``.
- **Efeitos:** nenhum.

#### `confirm_charge(*, actor, charge_id, expected_revision) -> ChargeDetail`

Confirm a draft charge: its items freeze and it becomes a receivable title in the ledger.

- **Autorização:** alteração no caixa (e, pelo livro, alteração na conta, que é a origem do título).
- **Erros:** NotFound; Forbidden; InvalidInput para total zero; Conflict("not_draft"), Conflict("stale_revision") ou Conflict("ledger_rejected").
- **Efeitos:** cria o título, grava a situação "em aberto" e publica ``charge_confirmed``.

#### `create_charge(*, actor, patient_id, items, desk_id=None, due_date=None, payer_name='', payer_document='', appointment_id=None, origin_app='', origin_key='', confirm=True, note='', idempotency_key) -> ChargeDetail`

Create a charge of the patient at a desk; confirmed (the default), it becomes a receivable title.

- **Autorização:** alteração no caixa e leitura do paciente (e da consulta, quando informada).
- **Erros:** NotFound; Forbidden; InvalidInput para itens, valores, pagador, origem não registrada, consulta de outro paciente, cancelada ou com falta, ou total zero ao confirmar; Conflict("appointment_charged") para consulta que já tem conta viva, com a mensagem que diz a conta; Conflict("ledger_rejected").
- **Efeitos:** grava a conta e os itens; ao confirmar, cria o título no livro (sem nome nem documento do paciente, só ``party_ref``) e publica ``charge_confirmed``. A mesma chave devolve a já criada.

#### `current_session(*, actor, desk_id=None) -> SessionInfo | None`

The open session of a cash desk (the default one when not informed), or ``None``.

- **Autorização:** leitura do caixa.
- **Erros:** NotFound para caixa ilegível ou sem caixa padrão.
- **Efeitos:** nenhum.

#### `daily_summary(*, actor, date, desk_id=None) -> DailySummary`

One local day of the desks the actor reads: received by method, reversals, charges created and open.

- **Autorização:** leitura de cada caixa.
- **Erros:** InvalidInput para data inválida; NotFound para caixa ilegível.
- **Efeitos:** nenhum.

#### `desks(*, actor) -> tuple[DeskInfo, ...]`

The cash desks the actor reads, the default first.

- **Autorização:** leitura de cada caixa.
- **Erros:** nenhum além do contrato.
- **Efeitos:** nenhum.

#### `fiscal_data(*, actor, payment_id) -> PaymentFiscalData`

What a fiscal document of the payment needs: issuer, professional, payer, beneficiary and items.

- **Autorização:** leitura do caixa (e a leitura do cadastro do paciente, do consultório e da consulta).
- **Erros:** NotFound para pagamento inexistente, de outra organização ou ilegível, ou paciente ilegível.
- **Efeitos:** nenhum; nada sai em evento.

#### `issue_receipt(*, actor, payment_id, idempotency_key) -> ReceiptInfo`

Issue the receipt of a payment (one per payment), numbered per year without gaps and sealed.

- **Autorização:** alteração no caixa da conta.
- **Erros:** NotFound; Forbidden; Conflict("reversed") para pagamento estornado.
- **Efeitos:** grava o recibo, pede o número depois de validar tudo, sela e publica ``receipt_issued`` (sem nome nem documento). Repetir devolve o mesmo recibo.

#### `managed_desks(*, actor) -> tuple[DeskInfo, ...]`

The cash desks of the organization for whom manages their access (#219), the default first.

- **Autorização:** a capacidade ``access.manage`` e leitura de cada caixa.
- **Erros:** Forbidden sem a capacidade.
- **Efeitos:** nenhum.

#### `open_session(*, actor, desk_id=None, opening_amount=0, idempotency_key) -> SessionInfo`

Open a session of the cash desk with the cash in the drawer.

- **Autorização:** alteração no caixa.
- **Erros:** NotFound; Forbidden; InvalidInput para valor inválido; Conflict("session_already_open").
- **Efeitos:** grava a sessão aberta. A mesma chave devolve a já aberta.

#### `patient_balance(*, actor, patient_id) -> int`

What the patient still owes in the open and partially paid charges the actor reads (centavos).

- **Autorização:** leitura de cada caixa.
- **Erros:** InvalidInput para identificador inválido.
- **Efeitos:** nenhum.

#### `payments(*, actor, charge_id) -> tuple[PaymentInfo, ...]`

The payments of a charge, oldest first.

- **Autorização:** leitura do caixa.
- **Erros:** NotFound para conta ilegível.
- **Efeitos:** nenhum.

#### `price_for(*, actor, code, price_list_id=None) -> PriceItemInfo | None`

The active item of a code (the appointment type's billing code) with its amount today, or ``None``.

- **Autorização:** leitura da tabela de preços.
- **Erros:** NotFound para tabela ilegível ou sem tabela padrão.
- **Efeitos:** nenhum.

#### `price_history(*, actor, item_id) -> tuple[PriceChangeInfo, ...]`

The prices of an item, newest first, down to the amount it was created with (#212).

- **Autorização:** leitura da tabela de preços.
- **Erros:** NotFound para item inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `price_item(*, actor, item_id) -> PriceItemInfo`

One item of a price list, active or not, with the amount in force today and the next change.

- **Autorização:** leitura da tabela de preços.
- **Erros:** NotFound para item inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `price_items(*, actor, price_list_id=None, query='', active_only=True) -> tuple[PriceItemInfo, ...]`

Items of a price list (the default one when not informed), by code, with the amount in force today.

- **Autorização:** leitura da tabela de preços.
- **Erros:** NotFound para tabela ilegível ou sem tabela padrão; InvalidInput para busca longa demais.
- **Efeitos:** nenhum.

#### `price_lists(*, actor) -> tuple[PriceListInfo, ...]`

The price lists the actor reads, the default first.

- **Autorização:** leitura de cada tabela de preços.
- **Erros:** nenhum além do contrato.
- **Efeitos:** nenhum.

#### `receipt(*, actor, receipt_id) -> ReceiptInfo`

One receipt, marked when voided.

- **Autorização:** leitura do caixa.
- **Erros:** NotFound para recibo inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `receipt_panels(*, actor, receipt_id) -> tuple[PanelInfo, ...]`

The panels other apps add to the receipt page, in order; only active apps.

- **Autorização:** leitura do caixa; cada painel lê o que mostra pelo serviço da app dele.
- **Erros:** NotFound para recibo inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `receipts(*, actor, charge_id=None, year=None, cursor=None, page_size=50, number='', patient_ids=None, start=None, end=None) -> Page[ReceiptInfo]`

Receipts of the desks the actor reads, newest first, by charge, year, number, patients or period (#215).

- **Autorização:** leitura de cada caixa.
- **Erros:** InvalidInput para ano, número, pacientes, datas, cursor ou tamanho inválidos.
- **Efeitos:** nenhum.

#### `receipts_report(*, actor, start, end, desk_id=None) -> ReceiptsReport`

The payments received in a period of local days, with gross, reversed and net and their breakdowns (#216).

- **Autorização:** leitura de cada caixa (e da agenda, para o profissional).
- **Erros:** NotFound para quem não lê caixa nenhum ou caixa ilegível; InvalidInput para data inválida, fim antes do início ou período acima de 366 dias.
- **Efeitos:** nenhum.

#### `receivables(*, actor, as_of=None) -> ReceivablesReport`

Open balances of the charges by days overdue: to come, 1–30, 31–60, 61–90 and over 90.

- **Autorização:** leitura de cada caixa.
- **Erros:** InvalidInput para data inválida.
- **Efeitos:** nenhum.

#### `register_payment(*, actor, charge_id, method, amount, expected_revision, idempotency_key, installments=1, authorization_code='', issue_receipt=True, tendered_amount=None) -> PaymentInfo`

Receive a payment of a charge in the open session of its desk and settle the title in the ledger.

- **Autorização:** alteração no caixa da conta.
- **Erros:** NotFound; Forbidden; InvalidInput para forma, valor acima do saldo, parcelas (mais de uma só no crédito), código de autorização inválido, ou valor entregue em forma que não é dinheiro ou menor que o valor; Conflict("not_open") para conta em rascunho, paga ou cancelada; Conflict("no_open_session"); Conflict("stale_revision") com a revisão da conta; Conflict("ledger_rejected").
- **Efeitos:** grava o pagamento, a baixa no livro, o total pago e a situação da conta; publica ``payment_registered`` e, ao quitar, ``charge_paid``; com ``issue_receipt``, emite o recibo na mesma transação. A mesma chave devolve o já registrado.

#### `remove_item(*, actor, charge_id, item_id, expected_revision) -> ChargeDetail`

Remove a line of a draft charge, with CAS on the charge.

- **Autorização:** alteração no caixa.
- **Erros:** NotFound; Forbidden; Conflict("not_draft") ou Conflict("stale_revision").
- **Efeitos:** exclusão lógica do item e novo total.

#### `rename_desk(*, actor, desk_id, name, expected_revision) -> DeskInfo`

Rename a cash desk, with CAS (#219); its book, accounts and access stay as they are.

- **Autorização:** a capacidade ``access.manage`` e alteração do caixa.
- **Erros:** Forbidden; NotFound para caixa inexistente, de outra organização ou ilegível; InvalidInput para nome vazio ou com mais de 120 caracteres; Conflict("stale_revision").
- **Efeitos:** grava o nome novo (auditado pelo núcleo); o mesmo nome não muda nada.

#### `reverse_payment(*, actor, payment_id, reason, expected_revision, void_receipt=False) -> PaymentInfo`

Reverse a payment: the settlement is reversed in the ledger and the charge is open again.

- **Autorização:** alteração no caixa da conta.
- **Erros:** NotFound; Forbidden; InvalidInput sem motivo; Conflict("reversed"), Conflict("receipt_not_voided") com recibo vivo e sem ``void_receipt``, Conflict("stale_revision") com a revisão do pagamento, Conflict("ledger_rejected"). Recusado, nada muda.
- **Efeitos:** grava o estorno (e, com ``void_receipt``, a anulação do recibo, publicando ``receipt_voided``), estorna a baixa, recalcula a conta e publica ``payment_reversed``. Um estorno de sessão já fechada não muda o esperado gravado no fechamento.

#### `session_report(*, actor, session_id) -> SessionReport`

Totals of a session: by payment method, supplies, withdrawals and the expected cash.

- **Autorização:** leitura do caixa.
- **Erros:** NotFound para sessão ilegível.
- **Efeitos:** nenhum.

#### `sessions(*, actor, desk_id=None, start=None, end=None, cursor=None, page_size=50) -> Page[SessionInfo]`

Sessions of a cash desk, newest first.

- **Autorização:** leitura do caixa.
- **Erros:** NotFound; InvalidInput para datas sem fuso, cursor ou tamanho inválidos.
- **Efeitos:** nenhum.

#### `set_fiscal_issuer(*, actor, desk_id, fiscal_issuer, expected_revision) -> DeskInfo`

Say who issues the fiscal document of the desk's payments: "practice" or "professional", with CAS.

- **Autorização:** alteração no caixa.
- **Erros:** NotFound; Forbidden se só lê o caixa; InvalidInput para valor desconhecido; Conflict("stale_revision").
- **Efeitos:** grava a configuração do caixa.

#### `setup(*, actor, desk_name='', price_list_name='', writer_group_ids=(), reader_group_ids=(), price_manager_group_ids=(), idempotency_key) -> DeskInfo`

Create the default price list and cash desk, and prepare the ledger book for them.

- **Autorização:** a capacidade ``access.manage``, ``create`` nas tabelas de preços e de caixas, e a gestão do livro contábil padrão (que é criado se não existir).
- **Erros:** Forbidden; InvalidInput para nome inválido ou mais de 20 grupos; Conflict("already_set_up") com um caixa padrão criado por outra chave; Unavailable com o livro contábil desativado.
- **Efeitos:** cria o livro padrão (se faltar), aplica o plano de serviços, cria as contas e vincula as chaves do financeiro; cria a tabela de preços e o caixa padrão (privados, do ator), dá ao papel ``member`` leitura e alteração das duas tabelas, concede leitura aos grupos de leitura, leitura e alteração do caixa aos de escrita e alteração da tabela de preços aos gestores de preço. A mesma chave devolve o já criado.

#### `unbilled_appointments(*, actor, patient_id=None, start=None, end=None, limit=50) -> tuple[UnbilledAppointment, ...]`

The private appointments seen ("Realizada") with no live charge, newest first (#213).

- **Autorização:** leitura de um caixa e, de cada consulta, a da agenda dela.
- **Erros:** NotFound para quem não lê caixa nenhum; InvalidInput para datas sem fuso ou limite fora de 1 a 200.
- **Efeitos:** nenhum.

#### `update_price_item(*, actor, item_id, changes, expected_revision) -> PriceItemInfo`

Change the description or activity of a price item, with CAS (the code never changes).

- **Autorização:** alteração na tabela de preços.
- **Erros:** NotFound; Forbidden; InvalidInput com o nome do campo; Conflict("stale_revision").
- **Efeitos:** grava só os campos que mudaram; contas já criadas não mudam.

#### `verify_receipt(*, actor, receipt_id) -> bool`

Whether the stored content of the receipt still matches its seal.

- **Autorização:** leitura do caixa.
- **Erros:** NotFound para recibo ilegível.
- **Efeitos:** nenhum.

#### `void_receipt(*, actor, receipt_id, reason, idempotency_key) -> ReceiptInfo`

Void a receipt: it stays intact, marked as voided; the number is never reused.

- **Autorização:** alteração no caixa.
- **Erros:** NotFound; Forbidden; InvalidInput sem motivo.
- **Efeitos:** grava a anulação e publica ``receipt_voided``. Repetir devolve o mesmo recibo anulado.

## DTOs

### `AgingRow`

One bucket of the receivables; ``due_from`` and ``due_to`` (both included, ``None`` = open) are its due dates.

| Campo | Tipo |
|---|---|
| `name` | `str` |
| `amount` | `int` |
| `count` | `int` |
| `due_from` | `date | None` |
| `due_to` | `date | None` |

### `AppointmentBilling`

What "Receber" of an appointment would bill (#213): the item of its billing code and the charge it has.

| Campo | Tipo |
|---|---|
| `appointment` | `ChargeAppointmentInfo` |
| `patient_id` | `UUID` |
| `payment_kind` | `str` |
| `billing_code` | `str` |
| `description` | `str` |
| `amount` | `int | None` |
| `charge_id` | `UUID | None` |
| `charge_code` | `str` |

### `ChargeAppointmentInfo`

The appointment a charge came from, read through the scheduling service as the actor reads it (#213).

| Campo | Tipo |
|---|---|
| `appointment_id` | `UUID` |
| `readable` | `bool` |
| `code` | `str` |
| `starts_at` | `datetime | None` |
| `status` | `str` |
| `professional_id` | `UUID | None` |
| `professional_name` | `str` |
| `professional_council` | `str` |

### `ChargeDetail`

| Campo | Tipo |
|---|---|
| `charge` | `ChargeInfo` |
| `items` | `tuple[ChargeItemInfo, ...]` |
| `writable` | `bool` |

### `ChargeInfo`

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `desk_id` | `UUID` |
| `code` | `str` |
| `patient_id` | `UUID` |
| `payer_name` | `str` |
| `payer_document` | `str` |
| `status` | `str` |
| `total` | `int` |
| `paid_total` | `int` |
| `balance` | `int` |
| `due_date` | `date` |
| `origin_app` | `str` |
| `origin_key` | `str` |
| `appointment_id` | `UUID | None` |
| `ledger_title_id` | `UUID | None` |
| `note` | `str` |
| `confirmed_at` | `datetime | None` |
| `cancelled_at` | `datetime | None` |
| `cancel_reason` | `str` |
| `revision` | `int` |
| `cancelled_by_id` | `UUID | None` |

### `ChargeItemInfo`

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `code` | `str` |
| `description` | `str` |
| `quantity` | `int` |
| `unit_amount` | `int` |
| `discount_amount` | `int` |
| `total` | `int` |

### `ChargeItemInput`

A line to bill: with ``code`` and no ``unit_amount``, the price comes from the desk's price list.

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `description` | `str` |
| `quantity` | `int` |
| `unit_amount` | `int | None` |
| `discount_amount` | `int` |

### `ChargeOrigin`

| Campo | Tipo |
|---|---|
| `app_label` | `str` |
| `label` | `Any` |

### `ChargePanel`

A panel on the charge page, after the app's own content.

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `label` | `Any` |
| `template` | `str` |
| `url_name` | `str` |
| `order` | `int` |
| `visible` | `Callable[..., bool] | None` |
| `context` | `Callable[..., Mapping[str, Any]] | None` |

### `ClosingCheck`

What closing the session would record (#214), before closing it.

| Campo | Tipo |
|---|---|
| `session` | `SessionInfo` |
| `conference` | `tuple[MethodCount, ...]` |
| `open_charges` | `int` |

### `DailySummary`

One local day: ``received`` is the net (payments not reversed), ``gross`` all the payments received that day and ``reversed`` those of them reversed since (#216): gross − reversed = received.

| Campo | Tipo |
|---|---|
| `date` | `date` |
| `by_method` | `tuple[MethodTotal, ...]` |
| `received` | `int` |
| `reversed` | `int` |
| `charges_created` | `int` |
| `charged` | `int` |
| `open_due` | `int` |
| `gross` | `int` |
| `cancelled` | `int` |
| `cancelled_total` | `int` |

### `DeskInfo`

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `name` | `str` |
| `book_id` | `UUID` |
| `price_list_id` | `UUID | None` |
| `is_default` | `bool` |
| `revision` | `int` |
| `writable` | `bool` |
| `fiscal_issuer` | `str` |

### `MethodCount`

One line of the check of a cash session (#214): what the method should have, what was informed, the gap.

| Campo | Tipo |
|---|---|
| `method` | `str` |
| `expected` | `int` |
| `counted` | `int | None` |
| `difference` | `int | None` |

### `MethodTotal`

| Campo | Tipo |
|---|---|
| `method` | `str` |
| `amount` | `int` |
| `count` | `int` |

### `MovementInfo`

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `session_id` | `UUID` |
| `kind` | `str` |
| `amount` | `int` |
| `reason` | `str` |
| `at` | `datetime` |
| `ledger_entry_id` | `UUID | None` |

### `PanelInfo`

A panel another app adds to the charge or the receipt page, ready to show.

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `label` | `str` |
| `template` | `str` |
| `url_name` | `str` |
| `order` | `int` |
| `context` | `tuple[tuple[str, str], ...]` |

### `PaymentFiscalData`

What a fiscal document of one payment needs (Receita Saúde, NFS-e), read through the cash desk.

| Campo | Tipo |
|---|---|
| `payment_id` | `UUID` |
| `charge_id` | `UUID` |
| `charge_code` | `str` |
| `desk_id` | `UUID` |
| `appointment_id` | `UUID | None` |
| `status` | `str` |
| `amount` | `int` |
| `received_at` | `datetime` |
| `method` | `str` |
| `installments` | `int` |
| `issuer_kind` | `str` |
| `issuer_name` | `str` |
| `issuer_document` | `str` |
| `professional_name` | `str` |
| `professional_council` | `str` |
| `professional_tax_id` | `str` |
| `payer_name` | `str` |
| `payer_document` | `str` |
| `beneficiary_name` | `str` |
| `beneficiary_document` | `str` |
| `description` | `str` |
| `receipt_number` | `str` |

### `PaymentInfo`

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `charge_id` | `UUID` |
| `session_id` | `UUID` |
| `method` | `str` |
| `amount` | `int` |
| `received_at` | `datetime` |
| `installments` | `int` |
| `authorization_code` | `str` |
| `received_by_id` | `UUID` |
| `status` | `str` |
| `reversed_at` | `datetime | None` |
| `reverse_reason` | `str` |
| `ledger_settlement_id` | `UUID | None` |
| `revision` | `int` |
| `tendered_amount` | `int | None` |
| `change` | `int` |

### `PriceChangeInfo`

One price of an item in its history (#212); ``valid_from`` ``None`` is the amount it was created with.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `item_id` | `UUID` |
| `amount` | `int` |
| `valid_from` | `date | None` |
| `changed_by_id` | `UUID | None` |
| `recorded_at` | `datetime` |
| `in_force` | `bool` |

### `PriceItemInfo`

An item of a price list with the amount in force today (#212).

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `price_list_id` | `UUID` |
| `code` | `str` |
| `description` | `str` |
| `amount` | `int` |
| `is_active` | `bool` |
| `revision` | `int` |
| `valid_from` | `date | None` |
| `next_amount` | `int | None` |
| `next_valid_from` | `date | None` |

### `PriceListInfo`

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `name` | `str` |
| `currency` | `str` |
| `is_default` | `bool` |
| `revision` | `int` |
| `writable` | `bool` |

### `ReceiptInfo`

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `charge_id` | `UUID` |
| `payment_id` | `UUID` |
| `number` | `str` |
| `issued_at` | `datetime` |
| `amount` | `int` |
| `method` | `str` |
| `payer_name` | `str` |
| `payer_document` | `str` |
| `patient_name` | `str` |
| `description` | `str` |
| `issuer_name` | `str` |
| `issuer_document` | `str` |
| `professional_name` | `str` |
| `professional_council` | `str` |
| `professional_tax_id` | `str` |
| `seal_digest` | `str` |
| `voided` | `bool` |
| `void_reason` | `str` |
| `voided_at` | `datetime | None` |
| `revision` | `int` |
| `issuer_address` | `str` |
| `issuer_phone` | `str` |
| `charge_code` | `str` |
| `charge_total` | `int | None` |
| `balance` | `int | None` |
| `installments` | `int` |
| `appointment_code` | `str` |
| `service_at` | `datetime | None` |
| `patient_id` | `UUID | None` |

### `ReceiptPanel`

A panel on the receipt page, like ``ChargePanel`` with ``receipt_id`` in place of ``charge_id``.

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `label` | `Any` |
| `template` | `str` |
| `url_name` | `str` |
| `order` | `int` |
| `visible` | `Callable[..., bool] | None` |
| `context` | `Callable[..., Mapping[str, Any]] | None` |

### `ReceiptsReport`

The payments received in a period of local days (#216), with the breakdowns of the net.

| Campo | Tipo |
|---|---|
| `start` | `date` |
| `end` | `date` |
| `gross` | `int` |
| `reversed` | `int` |
| `net` | `int` |
| `by_method` | `tuple[MethodTotal, ...]` |
| `by_professional` | `tuple[ReportTotal, ...]` |
| `by_kind` | `tuple[ReportTotal, ...]` |
| `charges_issued` | `int` |
| `charged` | `int` |
| `cancelled` | `int` |
| `cancelled_total` | `int` |
| `lines` | `tuple[ReportLine, ...]` |
| `truncated` | `bool` |

### `ReceivablesReport`

| Campo | Tipo |
|---|---|
| `as_of` | `date` |
| `buckets` | `tuple[AgingRow, ...]` |
| `total` | `int` |

### `ReportLine`

One payment received in the period (#216), with no patient data: the charge's code only.

| Campo | Tipo |
|---|---|
| `payment_id` | `UUID` |
| `received_at` | `datetime` |
| `charge_id` | `UUID` |
| `charge_code` | `str` |
| `method` | `str` |
| `status` | `str` |
| `amount` | `int` |
| `professional` | `str` |
| `kind` | `str` |

### `ReportTotal`

One row of a breakdown of the receipts report (#216): the net received of a professional or a kind.

| Campo | Tipo |
|---|---|
| `key` | `str` |
| `label` | `str` |
| `amount` | `int` |
| `count` | `int` |

### `SessionInfo`

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `desk_id` | `UUID` |
| `opened_by_id` | `UUID` |
| `opened_at` | `datetime` |
| `opening_amount` | `int` |
| `status` | `str` |
| `closed_by_id` | `UUID | None` |
| `closed_at` | `datetime | None` |
| `counted_amount` | `int | None` |
| `expected_amount` | `int | None` |
| `difference` | `int | None` |
| `note` | `str` |
| `revision` | `int` |
| `conference` | `tuple[MethodCount, ...]` |

### `SessionReport`

| Campo | Tipo |
|---|---|
| `session` | `SessionInfo` |
| `by_method` | `tuple[MethodTotal, ...]` |
| `supplies` | `int` |
| `withdrawals` | `int` |
| `expected_cash` | `int` |
| `movements` | `tuple[MovementInfo, ...]` |

### `UnbilledAppointment`

A completed private appointment with no active charge (#213), with the item its charge would have.

| Campo | Tipo |
|---|---|
| `appointment_id` | `UUID` |
| `code` | `str` |
| `patient_id` | `UUID` |
| `starts_at` | `datetime` |
| `professional_name` | `str` |
| `billing_code` | `str` |
| `description` | `str` |
| `amount` | `int | None` |

<!-- END GENERATED -->

## Eventos publicados

| Tipo | Quando | Payload |
|---|---|---|
| `med_finance.charge_confirmed`, `_paid`, `_cancelled` | confirmação, quitação e cancelamento da conta | `code`, `desk`, `patient`, `status`, `total`, `origin_app`, `origin_key` |
| `med_finance.payment_registered`, `_reversed` | `register_payment`, `reverse_payment` | `charge`, `method`, `amount`, `status` |
| `med_finance.receipt_issued`, `_voided` | emissão e anulação do recibo | `number`, `charge`, `amount`, `seal_digest` |

Nunca nome nem documento do paciente ou do pagador.

## Pontos de extensão

`register_charge_origin(ChargeOrigin(app_label, label))`, reexportada por este módulo e chamada no `ready()`: declara uma app que cria contas por `create_charge(origin_app=..., origin_key=...)`; a mesma origem devolve a mesma conta. O financeiro registra a origem `med_scheduling` (a consulta).

`register_charge_panel(ChargePanel(code, label, template | url_name, order, visible, context))` e `register_receipt_panel(ReceiptPanel(...))` estão **depreciadas desde 0.4.0 e saem na 0.5.0 (#178): use os [encaixes](#encaixes-da-conta-e-do-recibo) `med_finance.charge_panels` e `med_finance.receipt_panels`.** Até lá, cada uma emite `DeprecationWarning` com o nome do encaixe e converte o DTO na contribuição equivalente: `<code>_charge` ou `<code>_receipt` (um código pode ter painel nas duas páginas sem colisão), com o rótulo, a `order` e o `visible` do DTO; o `context(actor=..., charge_id=...)` antigo roda sem a requisição (sem `context`, o template sai sem valores próprios); o código na página (`data-panel`, `PanelInfo.code`) continua `code`. O código é `<app_label>.<nome>` da app que registra; código repetido com outro painel ou fora do formato é recusado (`ValueError`). Um painel de link (`url_name`) vira um painel desenhado por `med_finance/templates/med_finance/_panel_link.html`: "Abrir", para a rota da app com a organização e o `sysid` por posição, como antes. O template recebe o que o encaixe dá (`organization_id`, `slot`, `contribution`, o `sysid` e o mapeamento do `context`, sem conversão para texto), não mais `panel`.

`charge_panels` e `receipt_panels` autorizam pela leitura do caixa (quem não lê a conta recebe `NotFound`, e a página, 404) e listam as contribuições aos encaixes com o filtro do núcleo (apps ativas na organização, porta e `visible`), cada uma com os pares que o `context` dela devolve, rodado sem a requisição; um `visible` ou `context` que falha, ou um `context` sem nada a mostrar, deixa só aquele painel de fora e é registrado no log pelo código e pelo tipo do erro. Um painel de link de `register_receipt_panel` ou `register_charge_panel` sai com `url_name` e `template` vazio, como antes. As páginas não usam esses métodos: rodam os encaixes pelo núcleo.

## Encaixes da conta e do recibo

A conta e o recibo declaram dois encaixes do núcleo ([encaixes de interface](https://github.com/alaorneto/skeleton/blob/v0.18.0/docs/extending.md#encaixes-de-interface), #177). Outra app contribui com `contribute(SlotContribution(slot="med_finance.<nome>", ...))` no `ready()` dela, só pelo nome, sem importar esta app. Nome, tipo e sujeito são contrato público desta app: renomear exige depreciação e versão *major*.

| Encaixe | Tipo | Sujeito | Limite | Onde aparece |
|---|---|---|---|---|
| `med_finance.charge_panels` | `panel` | `charge_id` | 12 | Fim da página da conta, por `order` (substitui `register_charge_panel`) |
| `med_finance.receipt_panels` | `panel` | `receipt_id` | 12 | Fim da página do recibo, por `order`; nunca na impressão (substitui `register_receipt_panel`) |

- **Quem vê:** as páginas já exigem a leitura do caixa (quem não lê a conta ou o recibo recebe 404), então o painel só aparece para quem lê o caixa; a contribuição ainda autoriza o que mostra pelo serviço da própria app (default deny), com as duas apps ativas na organização.
- **Moldura:** os painéis dos encaixes ficam na moldura da página (`data-panel` com o nome da contribuição, ou o código do DTO de um registry depreciado), por `order` e depois pelo nome; o template recebe o mapeamento do `context`, `organization_id`, `slot`, `contribution` e o `charge_id` (ou `receipt_id`). Só o `sysid` chega ao painel.
- **Falha:** uma contribuição recusada, que lança ou que devolve fora do tipo some sem derrubar a página.
- `charge_panels` e `receipt_panels` devolvem os painéis dos encaixes (#178).

## Contribuições a outras apps

Registradas no `ready()`: o passo de configuração `med_finance.desk`, a aba `med_finance.account` e o painel `med_finance.balance` (com `visible`, nos encaixes `med_patients.tabs` e `med_patients.summary`), a linha do tempo e o relatório do titular `med_finance.finance` e a guarda `med_finance.retention` de `med_patients`; a ação `med_finance.collect` ("Receber", 20) no encaixe `med_scheduling.appointment_actions` (#177), com `visible` pela situação da consulta (chegou, em atendimento ou realizada), lida pelo `SchedulingService`; as chaves de conta `med_finance.*` e as regras `med_finance.cash_supply` e `cash_withdrawal` do livro.

## API REST

As rotas de `/api/v1/o/<org>/apps/med_finance/` estão em `docs/spec.md` (seção "API REST").

## Histórico de versões
| Versão | Mudança |
|---|---|
| 0.1.0 | Primeira versão |
| 0.2.0 | Painéis de outras apps na conta e no recibo (`register_charge_panel`, `register_receipt_panel`, `charge_panels`, `receipt_panels`, `PanelInfo`); dados fiscais do pagamento (`fiscal_data`, `PaymentFiscalData`) e emitente fiscal do caixa (`set_fiscal_issuer`, `fiscal_issuer` no fim de `DeskInfo`, com padrão) |
| 0.4.0 | Encaixes da conta e do recibo (#177): `med_finance.charge_panels` e `med_finance.receipt_panels`, desenhados junto com os painéis de `register_charge_panel` e `register_receipt_panel`; "Receber" passa a ser a contribuição `med_finance.collect` ao encaixe `med_scheduling.appointment_actions` |
| 0.4.0 | Depreciados (#178), saem na 0.5.0: `register_charge_panel` (use `med_finance.charge_panels`) e `register_receipt_panel` (use `med_finance.receipt_panels`), que viram envelopes do encaixe com `DeprecationWarning`; `charge_panels` e `receipt_panels` passam a listar só os encaixes, e o template de um painel não recebe mais `panel` |
| 0.5.0 | Preço com vigência (#212): `change_price`, `price_item`, `price_history` e `PriceChangeInfo`; `valid_from`, `next_amount` e `next_valid_from` no fim de `PriceItemInfo`, com padrão, e `amount` passa a ser o valor que vale hoje; um `amount` em `update_price_item` vira vigência a partir de hoje; código repetido em `add_price_item` é `Conflict("duplicate_code")` (era `integrity_conflict`) com a mensagem que diz o código |
| 0.5.0 | Conta ligada à consulta (#213): `appointment_billing` (`AppointmentBilling`), `charge_appointment` (`ChargeAppointmentInfo`) e `unbilled_appointments` (`UnbilledAppointment`); `create_charge` recusa a segunda conta viva da consulta com `Conflict("appointment_charged")` e a consulta cancelada ou com falta; `charge_for_appointment` devolve a conta viva da consulta, feita por qualquer caminho, e cria outra, sem a origem, depois de cancelada a primeira |
| 0.5.0 | Recibo completo e buscas (#215): `issuer_address`, `issuer_phone`, `charge_code`, `charge_total`, `balance`, `installments`, `appointment_code`, `service_at` e `patient_id` no fim de `ReceiptInfo`, com padrão (vazios num recibo anterior); o recibo do paciente pagador leva o CPF dele em `payer_document`; `charges(patient_ids=, code=)` e `receipts(number=, patient_ids=, start=, end=)`, com padrão |
| 0.5.0 | Caixa conferido por forma e estorno num passo (#214): `close_session(counted_by_method=)` e `closing_check` (`ClosingCheck`), com `MethodCount` e `conference` no fim de `SessionInfo`; `register_payment(tendered_amount=)`, com `tendered_amount` e `change` no fim de `PaymentInfo`; `reverse_payment(void_receipt=)` anula o recibo vivo com o mesmo motivo na mesma transação; `cancelled_by_id` no fim de `ChargeInfo`. Tudo com padrão: quem chama como antes recebe o mesmo |
| 0.5.0 | Relatório de recebimentos (#216): `receipts_report` (`ReceiptsReport`, `ReportTotal`, `ReportLine`); `gross`, `cancelled` e `cancelled_total` no fim de `DailySummary`, com padrão, e `charges_created` e `charged` deixam de contar as contas canceladas |
