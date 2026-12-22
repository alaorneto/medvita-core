# API de serviços: Financeiro

Referência de `FinanceService` (`applications.med_finance.service_api`). O contrato geral está na [API de serviços do núcleo](https://github.com/alaorneto/skeleton/blob/v0.43.0/docs/service-api.md).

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
- **Efeitos:** grava o movimento e o lançamento no livro (regra ``med_finance.cash_supply`` ou ``cash_withdrawal``), com a data do dia do movimento no relógio da clínica (#341). A mesma chave devolve o já gravado.

#### `add_price_item(*, actor, code, description, amount, price_list_id=None, idempotency_key) -> PriceItemInfo`

Add an item to a price list (the default one when not informed).

- **Autorização:** alteração na tabela de preços.
- **Erros:** NotFound; Forbidden; InvalidInput com o nome do campo; Conflict("duplicate_code") para código que a tabela já tem, ativo ou não, com a mensagem que diz o código.
- **Efeitos:** grava o item. A mesma chave devolve o já gravado.

#### `add_supplier(*, actor, name, document='', pix_key='', phone='', email='', note='', wallet_id=None, idempotency_key) -> SupplierInfo`

Add a supplier (a company or a person) to the wallet (the default one without ``wallet_id``).

- **Autorização:** alteração na carteira.
- **Erros:** NotFound; Forbidden; InvalidInput para nome, CPF ou CNPJ inválido ou já cadastrado na carteira, ou texto longo demais.
- **Efeitos:** grava o fornecedor. A mesma chave devolve o já criado.

#### `appointment_billing(*, actor, appointment_id) -> AppointmentBilling`

What "Receber" of the appointment would bill, before billing it (#213).

- **Autorização:** leitura da consulta (a agenda) e de um caixa.
- **Erros:** NotFound para consulta ilegível ou para quem não lê caixa nenhum.
- **Efeitos:** nenhum.

#### `attach_to_bill(*, actor, bill_id, filename, stream, content_type=None) -> AttachmentInfo`

Attach the boleto or the invoice of a bill: PDF, PNG or JPEG up to 10 MB, checked by the content.

- **Autorização:** alteração na carteira.
- **Erros:** NotFound; Forbidden; InvalidInput para tipo não permitido ou arquivo acima do limite; Conflict("quota_exceeded").
- **Efeitos:** grava o arquivo pelos anexos do núcleo.

#### `bill(*, actor, bill_id) -> BillDetail`

A bill with its payments.

- **Autorização:** leitura da carteira.
- **Erros:** NotFound.
- **Efeitos:** nenhum.

#### `bill_attachment_url(*, actor, bill_id, attachment_id) -> str`

The core's authorized download address of a file of the bill.

- **Autorização:** leitura da carteira.
- **Erros:** NotFound para anexo de outra conta, ilegível, pendente ou em quarentena.
- **Efeitos:** nenhum.

#### `bill_attachments(*, actor, bill_id) -> tuple[AttachmentInfo, ...]`

The files attached to a bill (``AttachmentInfo`` of the core), oldest first.

- **Autorização:** leitura da carteira.
- **Erros:** NotFound.
- **Efeitos:** nenhum.

#### `bill_payments_report(*, actor, start, end) -> BillPaymentsReport`

The bill payments of a period of days (the day paid, both included, up to 366 days), with breakdowns.

- **Autorização:** leitura de cada carteira.
- **Erros:** NotFound para quem não lê carteira nenhuma; InvalidInput para data inválida, fim antes do início ou período acima de 366 dias.
- **Efeitos:** nenhum.

#### `bills(*, actor, status=None, outstanding=False, start=None, end=None, supplier_id=None, category='', series=None, recurrence_id=None, code='', query='', bill_ids=None, cursor=None, page_size=50) -> Page[BillInfo]`

The bills of the wallets the actor reads, by due date (the oldest first).

- **Autorização:** leitura de cada carteira.
- **Erros:** InvalidInput para situação, datas, categoria, número, busca, cursor ou tamanho inválidos.
- **Efeitos:** nenhum.

#### `bills_for_origin(*, actor, origin_app, origin_key) -> tuple[BillInfo, ...]`

The bills another app created for one of its records (a payout, for example).

- **Autorização:** leitura da carteira.
- **Erros:** InvalidInput para origem não registrada.
- **Efeitos:** nenhum.

#### `cancel_bill(*, actor, bill_id, reason, expected_revision) -> BillDetail`

Cancel a bill with no active payment (reverse them first); its title is cancelled in the ledger.

- **Autorização:** alteração na carteira.
- **Erros:** NotFound; Forbidden; InvalidInput sem motivo; Conflict("cancelled") para conta já cancelada, Conflict("has_payments") com pagamento ativo, Conflict("stale_revision"), Conflict("ledger_rejected").
- **Efeitos:** grava quando, quem e por quê, cancela o título e publica ``bill_cancelled``.

#### `cancel_charge(*, actor, charge_id, reason, expected_revision) -> ChargeDetail`

Cancel a charge without registered payments (reverse them first); its title is cancelled.

- **Autorização:** alteração no caixa.
- **Erros:** NotFound; Forbidden; InvalidInput sem motivo; Conflict("has_payments"), Conflict("has_write_offs"), Conflict("cancelled"), Conflict("stale_revision") ou Conflict("ledger_rejected").
- **Efeitos:** grava a situação, o motivo, quando e quem cancelou, cancela o título no livro e publica ``charge_cancelled``.

#### `cancel_charge_by_origin(*, actor, origin_app, origin_key, reason) -> ChargeInfo`

Cancel, for the job or consumer of an app, the charge it created by its origin (#426).

- **Autorização:** só em ``system_context`` (``actor=None``), pela app da origem.
- **Erros:** Forbidden com um ator; NotFound para conta inexistente daquela origem; InvalidInput sem motivo ou para origem não registrada; Conflict("has_payments"), Conflict("has_write_offs"), Conflict("paid") ou Conflict("ledger_rejected").
- **Efeitos:** grava a situação, o motivo e quando, sem pessoa, cancela o título no livro e publica ``charge_cancelled``.

#### `change_price(*, actor, item_id, amount, valid_from, idempotency_key) -> PriceItemInfo`

Give a price item a new amount from a day on (#212); the price before it keeps its days.

- **Autorização:** alteração na tabela de preços.
- **Erros:** NotFound; Forbidden; InvalidInput para valor negativo ou acima do limite, ou para vigência que não é data ou que vem antes da última vigência do item.
- **Efeitos:** grava a vigência no histórico do item. A mesma chave devolve o item sem gravar de novo.

#### `change_prices(*, actor, changes, valid_from, idempotency_key) -> tuple[PriceItemInfo, ...]`

Give several price items a new amount from the same day on (#463), all of them or none.

- **Autorização:** alteração na tabela de preços de cada item.
- **Erros:** NotFound; Forbidden; InvalidInput para lista vazia, repetida ou acima de 300 itens, valor inválido, ou data que não é data ou vem antes da última vigência de um item, com o nome dele; Conflict("stale_revision") quando um item mudou desde a leitura.
- **Efeitos:** grava uma vigência por item. A mesma chave devolve os itens sem gravar de novo.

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

#### `charge_notices(*, actor, charge_ids) -> tuple[ChargeNoticeInfo, ...]`

The notices already sent about up to 50 charges, newest first (#465).

- **Autorização:** leitura de cada caixa.
- **Erros:** InvalidInput para mais de 50 identificadores ou identificador inválido.
- **Efeitos:** nenhum.

#### `charge_panels(*, actor, charge_id) -> tuple[PanelInfo, ...]`

The panels other apps add to the charge page, in order; only active apps.

- **Autorização:** leitura do caixa; cada painel lê o que mostra pelo serviço da app dele.
- **Erros:** NotFound para conta inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `charges(*, actor, patient_id=None, status=None, desk_id=None, start=None, end=None, outstanding=False, cursor=None, page_size=50, patient_ids=None, code='', oldest_due_first=False) -> Page[ChargeInfo]`

Charges of the desks the actor reads, newest first, by patient, status, desk, due date or balance to receive.

- **Autorização:** leitura de cada caixa.
- **Erros:** InvalidInput para situação, datas, ``outstanding``, pacientes, número, cursor ou tamanho inválidos.
- **Efeitos:** nenhum.

#### `charges_by_id(*, actor, charge_ids) -> tuple[ChargeInfo, ...]`

Up to 50 charges by id in one read (#392), in the order asked.

- **Autorização:** leitura de cada caixa.
- **Erros:** InvalidInput para mais de 50 identificadores ou identificador inválido.
- **Efeitos:** nenhum.

#### `charges_for_origin(*, actor, origin_app, origin_key) -> tuple[ChargeInfo, ...]`

The charge another app created for one of its records (an appointment, for example).

- **Autorização:** leitura do caixa.
- **Erros:** nenhum além do contrato.
- **Efeitos:** nenhum.

#### `charges_overview(*, actor) -> ChargesOverview`

What is overdue, what falls due in seven days and what came in this month (#465).

- **Autorização:** leitura de cada caixa.
- **Erros:** nenhum além do contrato.
- **Efeitos:** nenhum.

#### `close_session(*, actor, session_id, counted_amount, expected_revision, note='', counted_by_method=()) -> SessionInfo`

Close a session with the counted cash and the amounts of the other methods; the differences are recorded.

- **Autorização:** alteração no caixa.
- **Erros:** NotFound; Forbidden para quem só lê o caixa; InvalidInput para valor, observação ou forma inválida, repetida ou em dinheiro em ``counted_by_method``; Conflict("session_closed") ou Conflict("stale_revision").
- **Efeitos:** grava quem fechou, quando, valor contado, esperado e diferença do dinheiro e o esperado e o informado das outras formas; a sessão fechada não recebe pagamento nem movimento.

#### `closing_check(*, actor, session_id, counted_amount, counted_by_method=()) -> ClosingCheck`

What closing the session with these amounts would record, without closing it (#214).

- **Autorização:** leitura do caixa e, de cada consulta, a da agenda dela.
- **Erros:** NotFound para sessão ilegível; InvalidInput como em ``close_session``.
- **Efeitos:** nenhum.

#### `confirm_charge(*, actor, charge_id, expected_revision) -> ChargeDetail`

Confirm a draft charge: its items freeze and it becomes a receivable title in the ledger.

- **Autorização:** alteração no caixa (e, pelo livro, alteração na conta, que é a origem do título).
- **Erros:** NotFound; Forbidden; InvalidInput para total zero; Conflict("not_draft"), Conflict("stale_revision") ou Conflict("ledger_rejected").
- **Efeitos:** cria o título, grava a situação "em aberto" e publica ``charge_confirmed``.

#### `create_bill(*, actor, supplier_id, description, category, amount, due_date, idempotency_key, issue_date=None, installments=1, document_number='', barcode='', note='', origin_app='', origin_key='') -> tuple[BillInfo, ...]`

Create a bill of the supplier's wallet, a payable title in the ledger; or N installments of it.

- **Autorização:** alteração na carteira do fornecedor.
- **Erros:** NotFound; Forbidden; InvalidInput para fornecedor inativo, categoria, valor, datas, parcelas, textos ou origem não registrada; Conflict("ledger_rejected").
- **Efeitos:** grava as contas e cria o título a pagar de cada uma no livro (sem nome nem documento do fornecedor, só ``party_ref``); publica ``bill_created`` por conta. A mesma chave devolve as já criadas.

#### `create_charge(*, actor, patient_id, items, desk_id=None, due_date=None, payer_name='', payer_document='', appointment_id=None, origin_app='', origin_key='', confirm=True, note='', idempotency_key) -> ChargeDetail`

Create a charge of the patient at a desk; confirmed (the default), it becomes a receivable title.

- **Autorização:** alteração no caixa e leitura do paciente (e da consulta, quando informada).
- **Erros:** NotFound; Forbidden; InvalidInput para itens, valores, pagador, origem não registrada, consulta de outro paciente, cancelada ou com falta, ou total zero ao confirmar; Conflict("appointment_charged") para consulta que já tem conta viva, com a mensagem que diz a conta; Conflict("ledger_rejected").
- **Efeitos:** grava a conta e os itens; ao confirmar, cria o título no livro (sem nome nem documento do paciente, só ``party_ref``) e publica ``charge_confirmed``. A mesma chave devolve a já criada.

#### `create_charge_by_origin(*, actor, origin_app, origin_key, patient_id, items, appointment_id=None, due_date=None, note='', payer_name='', payer_document='') -> ChargeInfo`

Create, for the job or consumer of an app, a confirmed charge at the default desk (#417).

- **Autorização:** só em ``system_context`` (``actor=None``).
- **Erros:** Forbidden com um ator; NotFound para paciente, consulta ou caixa padrão inexistente; InvalidInput para origem não registrada, chave, itens, valores, pagador, consulta de outro paciente, cancelada, com falta ou de convênio; Conflict("appointment_charged") para consulta com outra conta viva; Conflict("ledger_rejected").
- **Efeitos:** grava a conta e os itens, cria o título no livro e publica ``charge_confirmed``.

#### `create_recurrence(*, actor, supplier_id, description, category, amount, day_of_month, start_date, idempotency_key, interval_months=1, end_date=None, max_occurrences=None) -> RecurrenceInfo`

Create a bill that repeats every ``interval_months`` on ``day_of_month``, from ``start_date``.

- **Autorização:** alteração na carteira do fornecedor.
- **Erros:** NotFound; Forbidden; InvalidInput para fornecedor inativo, categoria, valor, dia, intervalo, datas ou limite; Conflict("ledger_rejected").
- **Efeitos:** grava a recorrência e gera as contas a pagar que vencem até 30 dias. A mesma chave devolve a já criada.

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

#### `day_appointments(*, actor, date) -> tuple[ChargeAppointmentInfo, ...]`

The day's appointments as the origin of a charge says them, in one read (#465).

- **Autorização:** leitura de um caixa e, de cada consulta, a da agenda dela.
- **Erros:** NotFound para quem não lê caixa nenhum.
- **Efeitos:** nenhum.

#### `desks(*, actor) -> tuple[DeskInfo, ...]`

The cash desks the actor reads, the default first.

- **Autorização:** leitura de cada caixa.
- **Erros:** nenhum além do contrato.
- **Efeitos:** nenhum.

#### `enable_online_payments(*, actor, desk_id) -> DeskInfo`

Give a desk its online account (#413), for the desks set up before it; idempotent.

- **Autorização:** alteração do caixa e gestão do livro.
- **Erros:** NotFound; Forbidden; Conflict("ledger_rejected").
- **Efeitos:** cria a conta e as chaves que faltam no livro e grava a conta online no caixa.

#### `enable_write_offs(*, actor, desk_id) -> DeskInfo`

Give a desk the book account of the write-offs (#468), for the desks set up before it; idempotent.

- **Autorização:** alteração do caixa e gestão do livro.
- **Erros:** NotFound; Forbidden; Conflict("ledger_rejected").
- **Efeitos:** cria a conta e a chave que faltam no livro e grava a conta de baixas no caixa.

#### `end_recurrence(*, actor, recurrence_id, expected_revision) -> RecurrenceInfo`

End a recurring bill for good, with CAS (#232); the bills already generated stay.

- **Autorização:** alteração na carteira.
- **Erros:** NotFound; Forbidden; Conflict("ended") para recorrência já encerrada; Conflict("stale_revision").
- **Efeitos:** grava a situação "encerrada".

#### `expense_categories(*, actor) -> tuple[ExpenseCategory, ...]`

The expense categories of the bills: the account keys of the finance app in the ledger.

- **Autorização:** nenhuma além do contrato (a lista é fixa).
- **Erros:** nenhum além do contrato.
- **Efeitos:** nenhum.

#### `finance_use(*, actor) -> FinanceUse`

What the finances are to the actor (#460): whether it receives, pays the bills or manages.

- **Autorização:** vínculo ativo do ator; só os caixas e as carteiras que ele lê.
- **Erros:** nenhum além do contrato.
- **Efeitos:** nenhum.

#### `fiscal_data(*, actor, payment_id) -> PaymentFiscalData`

What a fiscal document of the payment needs: issuer, professional, payer, beneficiary and items.

- **Autorização:** leitura do caixa (e a leitura do cadastro do paciente, do consultório e da consulta).
- **Erros:** NotFound para pagamento inexistente, de outra organização ou ilegível, ou paciente ilegível.
- **Efeitos:** nenhum; nada sai em evento.

#### `generate_recurring_bills(*, actor, until=None) -> tuple[BillInfo, ...]`

Generate the bills of the active recurrences due up to ``until`` (30 days ahead, at most a year).

- **Autorização:** alteração na carteira de cada recorrência (as que o ator só lê ficam de fora).
- **Erros:** InvalidInput para data inválida ou mais de um ano à frente; Conflict("ledger_rejected").
- **Efeitos:** cria as contas a pagar e os títulos, e publica ``bill_created`` por conta.

#### `insured_appointments(*, actor, patient_id=None, start, end=None) -> tuple[InsuredAppointment, ...]`

The completed health plan appointments of a period, by operator and time (#465).

- **Autorização:** leitura de um caixa e, de cada consulta, a da agenda dela.
- **Erros:** NotFound para quem não lê caixa nenhum; InvalidInput para datas sem fuso.
- **Efeitos:** nenhum.

#### `insured_count(*, actor, patient_id=None, start, end=None) -> int`

How many appointments ``insured_appointments`` gives, without reading the operators (#465).

- **Autorização:** leitura de um caixa e, de cada consulta, a da agenda dela.
- **Erros:** os de ``insured_appointments``.
- **Efeitos:** nenhum.

#### `issue_receipt(*, actor, payment_id, idempotency_key) -> ReceiptInfo`

Issue the receipt of a payment (one per payment), numbered per year without gaps and sealed.

- **Autorização:** alteração no caixa da conta.
- **Erros:** NotFound; Forbidden; Conflict("reversed") para pagamento estornado.
- **Efeitos:** grava o recibo, pede o número depois de validar tudo, sela e publica ``receipt_issued`` (sem nome nem documento). Repetir devolve o mesmo recibo.

#### `ledger_account_statement(*, actor, account_id, start, end, cursor=None, page_size=50) -> LedgerAccountStatement`

Ledger statement of one account of the clinic's book in ``[start, end]`` (#246).

- **Autorização:** leitura de um caixa e leitura do livro contábil padrão dele.
- **Erros:** NotFound para conta inexistente, de outro livro ou sem leitura do livro; InvalidInput para período, conta, cursor ou página inválidos; Unavailable com o livro desativado.
- **Efeitos:** nenhum.

#### `ledger_accounts(*, actor) -> tuple[LedgerAccountInfo, ...]`

The chart of accounts of the clinic's default ledger book, by code (#246).

- **Autorização:** leitura de um caixa e leitura do livro contábil padrão dele.
- **Erros:** NotFound sem leitura do caixa ou do livro; Unavailable com o livro desativado.
- **Efeitos:** nenhum.

#### `ledger_book(*, actor) -> LedgerBookInfo`

The clinic's default ledger book, when the actor reads both a cash desk and the book (#246).

- **Autorização:** leitura de um caixa do financeiro e leitura do livro contábil padrão dele.
- **Erros:** NotFound sem caixa configurado ou sem leitura do livro; Unavailable com o livro contábil desativado.
- **Efeitos:** nenhum.

#### `ledger_cash_flow(*, actor, start, end) -> LedgerCashFlow`

Realized and forecast cash flow of the clinic's book in ``[start, end]`` (#246).

- **Autorização:** leitura de um caixa e leitura do livro contábil padrão dele.
- **Erros:** NotFound sem leitura do caixa ou do livro; InvalidInput para período inválido; Unavailable com o livro desativado.
- **Efeitos:** nenhum.

#### `ledger_entries(*, actor, start, end, cursor=None, page_size=50) -> Page[LedgerEntryInfo]`

Sealed entries of the clinic's book in ``[start, end]`` (at most 366 days), by date and number (#246).

- **Autorização:** leitura de um caixa e leitura do livro contábil padrão dele.
- **Erros:** NotFound sem leitura do caixa ou do livro; InvalidInput para período invertido, acima de 366 dias, data, cursor ou página inválidos; Unavailable com o livro desativado.
- **Efeitos:** nenhum.

#### `ledger_entry(*, actor, entry_id) -> LedgerEntryInfo`

One sealed entry of the clinic's book with its lines and reversal reference (#246).

- **Autorização:** leitura de um caixa e leitura do livro contábil padrão dele.
- **Erros:** NotFound para lançamento inexistente, de outro livro, de outra organização ou sem leitura do livro; InvalidInput para ``entry_id`` inválido; Unavailable com o livro desativado.
- **Efeitos:** nenhum.

#### `ledger_income_statement(*, actor, start, end) -> LedgerIncomeStatement`

Income statement (revenues minus expenses) of the clinic's book in ``[start, end]`` (#246).

- **Autorização:** leitura de um caixa e leitura do livro contábil padrão dele.
- **Erros:** NotFound sem leitura do caixa ou do livro; InvalidInput para período inválido; Unavailable com o livro desativado.
- **Efeitos:** nenhum.

#### `ledger_trial_balance(*, actor, start, end) -> LedgerTrialBalance`

Trial balance of the clinic's book in ``[start, end]`` (at most 366 days) (#246).

- **Autorização:** leitura de um caixa e leitura do livro contábil padrão dele.
- **Erros:** NotFound sem leitura do caixa ou do livro; InvalidInput para período inválido; Unavailable com o livro desativado.
- **Efeitos:** nenhum.

#### `managed_desks(*, actor) -> tuple[DeskInfo, ...]`

The cash desks of the organization for whom manages their access (#219), the default first.

- **Autorização:** a capacidade ``access.manage`` e leitura de cada caixa.
- **Erros:** Forbidden sem a capacidade.
- **Efeitos:** nenhum.

#### `month_pending(*, actor, start, end) -> MonthPendingInfo`

What of a period still needs a look before its files go to the accountant (#466).

- **Autorização:** leitura de um caixa e do livro dele; caixas e contas a pagar, os que o ator lê.
- **Erros:** NotFound sem leitura do caixa ou do livro; InvalidInput para período inválido.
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

#### `patients_due(*, actor, patient_ids, on=None) -> tuple[PatientDueInfo, ...]`

Due state of open charges on ``on`` (default: clinic's today) for up to 20 patients (#394).

- **Autorização:** leitura de cada caixa.
- **Erros:** InvalidInput para mais de 20 pacientes, identificador inválido ou data inválida.
- **Efeitos:** nenhum.

#### `pause_recurrence(*, actor, recurrence_id, expected_revision) -> RecurrenceInfo`

Pause a recurring bill so it stops generating new bills until resumed, with CAS (#232).

- **Autorização:** alteração na carteira.
- **Erros:** NotFound; Forbidden; Conflict("ended") para recorrência encerrada; Conflict("stale_revision").
- **Efeitos:** grava a situação "pausada".

#### `pay_bill(*, actor, bill_id, method, amount, expected_revision, idempotency_key, interest_amount=0, discount_amount=0, paid_on=None, desk_id=None) -> BillPaymentInfo`

Pay a bill, all or part of it, and settle its title from the book account of the method.

- **Autorização:** alteração na carteira; no dinheiro, também alteração no caixa.
- **Erros:** NotFound; Forbidden; InvalidInput para forma, valor acima do saldo, juros, desconto maior que o valor ou data no futuro; Conflict("not_open") para conta paga ou cancelada; Conflict("no_open_session") no dinheiro sem caixa aberto; Conflict("insufficient_cash") no dinheiro acima do esperado no caixa; Conflict("stale_revision") com a revisão da conta; Conflict("ledger_rejected"). Recusado, nada muda.
- **Efeitos:** grava o pagamento e a baixa no livro, atualiza o total pago e a situação, publica ``bill_payment_registered`` e, ao quitar, ``bill_paid``. A mesma chave devolve o já registrado.

#### `pay_bills(*, actor, payments, method, idempotency_key, paid_on=None, desk_id=None) -> tuple[BillPaymentInfo, ...]`

Pay up to 50 bills at once, with the same method and day (#466): all of them or none.

- **Autorização:** alteração na carteira de cada conta; no dinheiro, também alteração no caixa.
- **Erros:** InvalidInput sem contas, com mais de 50, com uma repetida ou com um valor recusado (a chave é a do campo e o texto diz o número da conta); os de ``pay_bill``, com o número da conta em ``detail`` dos ``Conflict``. Recusada uma, nenhuma é paga.
- **Efeitos:** os de ``pay_bill`` para cada conta. A mesma chave devolve os pagamentos já registrados.

#### `payables(*, actor, as_of=None) -> PayablesReport`

The balance of the open bills by due date: overdue 90+, 61–90, 31–60, 1–30, due in 7 days and later.

- **Autorização:** leitura de cada carteira.
- **Erros:** InvalidInput para data inválida.
- **Efeitos:** nenhum.

#### `payments(*, actor, charge_id) -> tuple[PaymentInfo, ...]`

The payments of a charge, oldest first.

- **Autorização:** leitura do caixa.
- **Erros:** NotFound para conta ilegível.
- **Efeitos:** nenhum.

#### `pending_recurring_bills(*, actor, until=None) -> int`

How many bills of the active recurrences fall due up to ``until`` (30 days ahead) and were not generated.

- **Autorização:** leitura de cada carteira.
- **Erros:** InvalidInput para data inválida.
- **Efeitos:** nenhum.

#### `period_totals(*, actor, start, end) -> PeriodTotals`

What came in and went out between two local days, both included, up to 366 (#460).

- **Autorização:** leitura de cada caixa e de cada carteira; sem nenhum, o valor é ``None``.
- **Erros:** InvalidInput para data inválida, fim antes do início ou período acima de 366 dias.
- **Efeitos:** nenhum.

#### `plan_installments(*, actor, amount, due_date, installments) -> tuple[PlannedBill, ...]`

The installments ``create_bill`` would post, with their dates and amounts (#466); posts nothing.

- **Autorização:** nenhuma além do contrato (é só o cálculo).
- **Erros:** InvalidInput para valor, vencimento ou número de parcelas inválidos.
- **Efeitos:** nenhum.

#### `plan_recurrence(*, actor, amount, day_of_month, start_date, interval_months=1, end_date=None, max_occurrences=None, count=3) -> tuple[PlannedBill, ...]`

The first ``count`` bills (up to 24) a recurrence with these values would create (#466); posts nothing.

- **Autorização:** nenhuma além do contrato (é só o cálculo).
- **Erros:** InvalidInput para os mesmos valores que ``create_recurrence`` recusa, ou ``count`` inválido.
- **Efeitos:** nenhum.

#### `portal_receipt(*, actor, receipt_id) -> ReceiptInfo`

One receipt of a patient the person acts for (#418), marked when voided.

- **Autorização:** só no portal, pelo vínculo do paciente.
- **Erros:** Forbidden fora do portal; NotFound para recibo inexistente ou de paciente não ligado.
- **Efeitos:** nenhum.

#### `portal_receipts(*, actor) -> tuple[ReceiptInfo, ...]`

The receipts of the patients the person acts for, newest first, at most 50 (#418).

- **Autorização:** só no portal, pelo vínculo do paciente; nenhuma concessão no caixa.
- **Erros:** Forbidden fora do portal; NotFound sem acesso externo ativo.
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

#### `receipt_draft(*, actor, receipt_id) -> NoticeDraft`

What "Enviar o recibo" would send the patient, and whether it can go (#465).

- **Autorização:** alteração no caixa do recibo e leitura do cadastro do paciente.
- **Erros:** NotFound; Forbidden; Conflict("receipt_voided") para recibo anulado.
- **Efeitos:** nenhum.

#### `receipt_notice(*, actor, receipt_id) -> ReceiptNotice`

For the consumer of ``receipt_issued`` of an app (#428): whose the receipt is, to tell the patient.

- **Autorização:** só em ``system_context`` (``actor=None``), com o recibo na organização do contexto.
- **Erros:** Forbidden com um ator; NotFound para recibo inexistente ou de outra organização.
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

#### `receivables(*, actor, as_of=None, ranges=(30, 60, 90)) -> ReceivablesReport`

Open balances of the charges by days overdue: to come, 1–30, 31–60, 61–90 and over 90.

- **Autorização:** leitura de cada caixa.
- **Erros:** InvalidInput para data ou faixas inválidas.
- **Efeitos:** nenhum.

#### `recurrence(*, actor, recurrence_id) -> RecurrenceInfo`

A recurring bill.

- **Autorização:** leitura da carteira.
- **Erros:** NotFound.
- **Efeitos:** nenhum.

#### `recurrences(*, actor, status=None) -> tuple[RecurrenceInfo, ...]`

The recurring bills of the wallets the actor reads, by description, each with its next date.

- **Autorização:** leitura de cada carteira.
- **Erros:** InvalidInput para situação desconhecida.
- **Efeitos:** nenhum.

#### `register_online_payment(*, actor, origin, charge_id, method, amount, paid_at, idempotency_key, installments=1, authorization_code='', fee=0) -> PaymentInfo`

Register a payment an app received online for a charge (#413): no person and no cash session.

- **Autorização:** só em ``system_context`` (``actor=None``).
- **Erros:** Forbidden com um ator; NotFound para conta inexistente ou de outra organização; InvalidInput para origem, forma (Pix, crédito ou débito), valor acima do saldo, parcelas, código de autorização, tarifa igual ou acima do valor, ou data sem fuso; Conflict("not_open"); Conflict("online_not_enabled") sem a conta online no caixa; Conflict("ledger_rejected").
- **Efeitos:** grava o pagamento, a baixa e a tarifa no livro, o total pago e a situação da conta; publica ``payment_registered`` e, ao quitar, ``charge_paid``. A mesma chave da mesma origem devolve o já registrado.

#### `register_payment(*, actor, charge_id, method, amount, expected_revision, idempotency_key, installments=1, authorization_code='', issue_receipt=True, tendered_amount=None) -> PaymentInfo`

Receive a payment of a charge in the open session of its desk and settle the title in the ledger.

- **Autorização:** alteração no caixa da conta.
- **Erros:** NotFound; Forbidden; InvalidInput para forma, valor acima do saldo, parcelas (mais de uma só no crédito), código de autorização inválido, ou valor entregue em forma que não é dinheiro ou menor que o valor; Conflict("not_open") para conta em rascunho, paga ou cancelada; Conflict("no_open_session"); Conflict("stale_revision") com a revisão da conta; Conflict("ledger_rejected").
- **Efeitos:** grava o pagamento, a baixa no livro, o total pago e a situação da conta; publica ``payment_registered`` e, ao quitar, ``charge_paid``; com ``issue_receipt``, emite o recibo na mesma transação. A mesma chave devolve o já registrado.

#### `reminder_draft(*, actor, charge_id) -> NoticeDraft`

What "Cobrar" would send the patient of an open charge, and whether it can go (#465).

- **Autorização:** alteração no caixa da conta e leitura do cadastro do paciente.
- **Erros:** NotFound; Forbidden; Conflict("not_open") sem saldo a receber; Conflict("third_party") para conta que outra pessoa deve (a operadora de um convênio).
- **Efeitos:** nenhum.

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

#### `resume_recurrence(*, actor, recurrence_id, expected_revision) -> RecurrenceInfo`

Resume a paused recurring bill so it generates new bills again, with CAS (#232); none for the pause.

- **Autorização:** alteração na carteira.
- **Erros:** NotFound; Forbidden; Conflict("ended") para recorrência encerrada; Conflict("stale_revision").
- **Efeitos:** grava a situação "ativa".

#### `reversal_check(*, actor, payment_id) -> ReversalCheck`

What reversing this payment does, before ``reverse_payment`` (#465): only what applies to it.

- **Autorização:** alteração no caixa da conta.
- **Erros:** NotFound; Forbidden; Conflict("reversed") para pagamento já estornado.
- **Efeitos:** nenhum.

#### `reverse_bill_payment(*, actor, payment_id, reason, expected_revision) -> BillPaymentInfo`

Reverse a bill payment: the settlement is reversed in the ledger and the bill is open again.

- **Autorização:** alteração na carteira.
- **Erros:** NotFound; Forbidden; InvalidInput sem motivo; Conflict("reversed"), Conflict("stale_revision") com a revisão do pagamento, Conflict("ledger_rejected").
- **Efeitos:** grava o estorno, estorna a baixa, recalcula a conta e publica ``bill_payment_reversed``.

#### `reverse_online_payment(*, actor, origin, payment_id, reason) -> PaymentInfo`

Reverse an online payment its app registered (#413): the provider gave the money back.

- **Autorização:** só em ``system_context`` (``actor=None``), pela app que registrou o pagamento.
- **Erros:** Forbidden com um ator; NotFound para pagamento inexistente, de outra organização, de outra app ou do caixa; InvalidInput sem motivo ou com origem inválida; Conflict("ledger_rejected").
- **Efeitos:** grava o estorno e a anulação do recibo (publicando ``receipt_voided``), estorna a baixa e a tarifa, recalcula a conta e publica ``payment_reversed``.

#### `reverse_payment(*, actor, payment_id, reason, expected_revision, void_receipt=False) -> PaymentInfo`

Reverse a payment: the settlement is reversed in the ledger and the charge is open again.

- **Autorização:** alteração no caixa da conta.
- **Erros:** NotFound; Forbidden; InvalidInput sem motivo; Conflict("reversed"), Conflict("receipt_not_voided") com recibo vivo e sem ``void_receipt``, Conflict("stale_revision") com a revisão do pagamento, Conflict("ledger_rejected"). Recusado, nada muda.
- **Efeitos:** grava o estorno (e, com ``void_receipt``, a anulação do recibo, publicando ``receipt_voided``), estorna a baixa, recalcula a conta e publica ``payment_reversed``. Um estorno de sessão já fechada não muda o esperado gravado no fechamento.

#### `reverse_write_off(*, actor, write_off_id, reason, expected_revision) -> WriteOffInfo`

Reverse a write-off (#468): the charge has the balance again; the write-off stays, marked.

- **Autorização:** alteração no caixa da conta.
- **Erros:** NotFound; Forbidden; InvalidInput sem motivo; Conflict("reversed"); Conflict("stale_revision") com a revisão da baixa; Conflict("ledger_rejected").
- **Efeitos:** grava o estorno, com quem e quando, estorna a baixa no livro, recalcula a conta e publica ``charge_write_off_reversed``.

#### `send_receipt(*, actor, receipt_id, idempotency_key) -> ChargeNoticeInfo`

Send the receipt's number, amount and verification code on the channel the patient prefers (#465).

- **Autorização:** alteração no caixa do recibo e leitura do cadastro do paciente.
- **Erros:** NotFound; Forbidden; Conflict("receipt_voided"); Conflict("cannot_notify"), com o motivo em ``detail``; Unavailable quando o envio falha.
- **Efeitos:** enfileira o aviso e grava que ele saiu, sem o texto nem o contato. A mesma chave devolve o já enviado.

#### `send_reminder(*, actor, charge_id, expected_revision, idempotency_key) -> ChargeNoticeInfo`

Send the reminder of ``reminder_draft`` on the channel the patient prefers (#465).

- **Autorização:** alteração no caixa da conta e leitura do cadastro do paciente.
- **Erros:** NotFound; Forbidden; Conflict("not_open"), Conflict("third_party"), Conflict("stale_revision") com a revisão da conta; Conflict("cannot_notify"), com o motivo em ``detail`` (``NOTICE_REASONS`` ou ``phone``, quando o paciente prefere ligação); Unavailable quando o envio falha.
- **Efeitos:** enfileira o aviso e grava que ele saiu, sem o texto nem o contato. A mesma chave devolve o já enviado, sem enviar de novo.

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

#### `setup_payables(*, actor, wallet_name='', writer_group_ids=(), reader_group_ids=(), idempotency_key) -> WalletInfo`

Create the default accounts payable wallet and prepare the ledger book for it (#230).

- **Autorização:** a capacidade ``access.manage``, ``create`` na tabela de carteiras de contas a pagar e a gestão do livro contábil padrão (que é criado se não existir).
- **Erros:** Forbidden; InvalidInput para nome inválido ou mais de 20 grupos; Conflict("already_set_up") com uma carteira padrão criada por outra chave; Unavailable com o livro contábil desativado.
- **Efeitos:** prepara o livro como o ``setup`` do caixa (idempotente) com o cartão de crédito da clínica e as categorias de despesa; cria a carteira padrão (privada, do ator), dá ao papel ``member`` leitura e alteração da tabela, concede leitura aos grupos de leitura e leitura e alteração aos de escrita. A mesma chave devolve a já criada.

#### `supplier(*, actor, supplier_id) -> SupplierInfo`

A supplier.

- **Autorização:** leitura da carteira.
- **Erros:** NotFound.
- **Efeitos:** nenhum.

#### `suppliers(*, actor, wallet_id=None, active=None, query='') -> tuple[SupplierInfo, ...]`

The suppliers of the wallets the actor reads, by name; ``query`` finds by name or document.

- **Autorização:** leitura da carteira.
- **Erros:** InvalidInput para busca de mais de 100 caracteres.
- **Efeitos:** nenhum.

#### `suppliers_by_id(*, actor, supplier_ids) -> tuple[SupplierInfo, ...]`

Up to 50 suppliers by id in one read (#392), in the order asked.

- **Autorização:** leitura de cada carteira.
- **Erros:** InvalidInput para mais de 50 identificadores ou identificador inválido.
- **Efeitos:** nenhum.

#### `suppliers_due(*, actor, supplier_ids, on=None) -> tuple[SupplierDueInfo, ...]`

Due state of open bills due on or before ``on`` (default: clinic's today) for up to 20 suppliers (#394).

- **Autorização:** leitura de cada carteira.
- **Erros:** InvalidInput para mais de 20 fornecedores, identificador inválido ou data inválida.
- **Efeitos:** nenhum.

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

#### `update_recurrence(*, actor, recurrence_id, changes, expected_revision) -> RecurrenceInfo`

Change the description, amount, day, end or limit of a recurrence, or pause, resume or end it.

- **Autorização:** alteração na carteira.
- **Erros:** NotFound; Forbidden; InvalidInput para campo desconhecido ou valor inválido; Conflict("ended") para recorrência encerrada; Conflict("stale_revision").
- **Efeitos:** grava as mudanças.

#### `update_supplier(*, actor, supplier_id, changes, expected_revision) -> SupplierInfo`

Change a supplier's data or deactivate it (``is_active`` false); a supplier is never deleted.

- **Autorização:** alteração na carteira.
- **Erros:** NotFound; Forbidden; InvalidInput para campo desconhecido ou valor inválido; Conflict("stale_revision").
- **Efeitos:** grava as mudanças; as contas já lançadas não mudam.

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

#### `wallets(*, actor) -> tuple[WalletInfo, ...]`

The accounts payable wallets the actor reads, the default first.

- **Autorização:** leitura de cada carteira; sem a permissão na tabela (as contas a pagar ainda não configuradas), nenhuma.
- **Erros:** nenhum além do contrato.
- **Efeitos:** nenhum.

#### `write_off_charge(*, actor, charge_id, reason, expected_revision, idempotency_key, amount=None) -> WriteOffInfo`

Write off the balance of a charge that will not be received, or ``amount`` of it, with the reason (#468).

- **Autorização:** alteração no caixa da conta.
- **Erros:** NotFound; Forbidden; InvalidInput sem motivo ou para valor acima do saldo; Conflict("not_open") para conta em rascunho, encerrada ou cancelada; Conflict("write_offs_not_enabled") sem a conta de baixas no caixa (``enable_write_offs``); Conflict("stale_revision") com a revisão da conta; Conflict("ledger_rejected").
- **Efeitos:** grava a baixa, com quem e quando, a baixa no livro, o total baixado e a situação da conta; publica ``charge_written_off``. A mesma chave devolve a já registrada.

#### `write_offs(*, actor, charge_id) -> tuple[WriteOffInfo, ...]`

The write-offs of a charge, reversed ones included, oldest first (#468).

- **Autorização:** leitura do caixa.
- **Erros:** NotFound para conta ilegível.
- **Efeitos:** nenhum.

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

### `BillDetail`

A bill with its payments; ``writable`` says the actor pays, reverses and cancels it.

| Campo | Tipo |
|---|---|
| `bill` | `BillInfo` |
| `payments` | `tuple[BillPaymentInfo, ...]` |
| `writable` | `bool` |

### `BillInfo`

A bill of the clinic; ``balance`` is what is left to pay (the principal, without interest).

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `wallet_id` | `UUID` |
| `code` | `str` |
| `supplier_id` | `UUID` |
| `supplier_name` | `str` |
| `description` | `str` |
| `category` | `str` |
| `amount` | `int` |
| `paid_total` | `int` |
| `balance` | `int` |
| `issue_date` | `date` |
| `due_date` | `date` |
| `status` | `str` |
| `document_number` | `str` |
| `barcode` | `str` |
| `series` | `UUID | None` |
| `installment_number` | `int` |
| `installment_count` | `int` |
| `recurrence_id` | `UUID | None` |
| `origin_app` | `str` |
| `origin_key` | `str` |
| `ledger_title` | `UUID | None` |
| `note` | `str` |
| `cancelled_at` | `datetime | None` |
| `cancel_reason` | `str` |
| `cancelled_by_id` | `UUID | None` |
| `revision` | `int` |

### `BillOrigin`

An app that creates bills to pay through ``FinanceService.create_bill(origin_app=...)`` (#231).

| Campo | Tipo |
|---|---|
| `app_label` | `str` |
| `label` | `Any` |

### `BillPaymentInfo`

A payment of a bill; ``outflow`` is what left the account: amount + interest - discount.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `bill_id` | `UUID` |
| `method` | `str` |
| `amount` | `int` |
| `interest_amount` | `int` |
| `discount_amount` | `int` |
| `outflow` | `int` |
| `paid_on` | `date` |
| `paid_at` | `datetime` |
| `session_id` | `UUID | None` |
| `paid_by_id` | `UUID` |
| `status` | `str` |
| `reversed_at` | `datetime | None` |
| `reversed_by_id` | `UUID | None` |
| `reverse_reason` | `str` |
| `revision` | `int` |

### `BillPaymentInput`

What is paid of one bill in ``pay_bills`` (#466): the principal, its interest and discount, and its revision.

| Campo | Tipo |
|---|---|
| `bill_id` | `UUID` |
| `amount` | `int` |
| `expected_revision` | `int` |
| `interest_amount` | `int` |
| `discount_amount` | `int` |

### `BillPaymentLine`

One bill payment of the period: the bill's code, the supplier's name and the amounts.

| Campo | Tipo |
|---|---|
| `payment_id` | `UUID` |
| `paid_on` | `date` |
| `bill_id` | `UUID` |
| `bill_code` | `str` |
| `supplier_name` | `str` |
| `category` | `str` |
| `method` | `str` |
| `status` | `str` |
| `amount` | `int` |
| `interest_amount` | `int` |
| `discount_amount` | `int` |
| `outflow` | `int` |

### `BillPaymentsReport`

The bill payments of a period of days (by the day paid), up to 366 days.

| Campo | Tipo |
|---|---|
| `start` | `date` |
| `end` | `date` |
| `paid` | `int` |
| `interest` | `int` |
| `discount` | `int` |
| `outflow` | `int` |
| `reversed` | `int` |
| `net` | `int` |
| `by_category` | `tuple[PaymentBreakdown, ...]` |
| `by_method` | `tuple[PaymentBreakdown, ...]` |
| `by_supplier` | `tuple[PaymentBreakdown, ...]` |
| `lines` | `tuple[BillPaymentLine, ...]` |
| `more` | `bool` |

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
| `written_off_total` | `int` |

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

### `ChargeNoticeInfo`

A notice sent to the patient about a charge, by a person here or by another app on its own.

| Campo | Tipo |
|---|---|
| `charge_id` | `UUID` |
| `kind` | `str` |
| `channel` | `str` |
| `sent_at` | `datetime` |
| `sent_by_id` | `UUID | None` |
| `label` | `str` |
| `receipt_id` | `UUID | None` |

### `ChargeOrigin`

An app that creates charges through ``FinanceService.create_charge(origin_app=...)``.

| Campo | Tipo |
|---|---|
| `app_label` | `str` |
| `label` | `Any` |
| `third_party` | `bool` |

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

### `ChargesOverview`

The receivables of the desks the actor reads on ``date``: overdue, due in seven days and received this month.

| Campo | Tipo |
|---|---|
| `date` | `date` |
| `overdue_total` | `int` |
| `overdue_count` | `int` |
| `oldest_due` | `date | None` |
| `soon_total` | `int` |
| `soon_count` | `int` |
| `due_today` | `int` |
| `received` | `int` |
| `received_count` | `int` |

### `ClosingCheck`

What closing the session would record (#214), before closing it.

| Campo | Tipo |
|---|---|
| `session` | `SessionInfo` |
| `conference` | `tuple[MethodCount, ...]` |
| `open_charges` | `int` |
| `open_total` | `int` |
| `unbilled` | `tuple[UnbilledAppointment, ...]` |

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
| `open_due_total` | `int` |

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
| `online` | `bool` |
| `write_offs` | `bool` |

### `DueBucket`

One bucket of the bills to pay; ``due_from`` and ``due_to`` (both included, ``None`` = open) are its due dates.

| Campo | Tipo |
|---|---|
| `name` | `str` |
| `amount` | `int` |
| `count` | `int` |
| `due_from` | `date | None` |
| `due_to` | `date | None` |

### `ExpenseCategory`

An expense category of the bills: the account key of the ledger and its label.

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `label` | `str` |

### `FinanceUse`

What the finances are to the actor (#460): who receives at the counter, who pays the bills.

| Campo | Tipo |
|---|---|
| `reads_desk` | `bool` |
| `writes_desk` | `bool` |
| `reads_wallet` | `bool` |
| `writes_wallet` | `bool` |
| `pays` | `bool` |
| `manages` | `bool` |

### `InsuredAppointment`

A completed appointment paid by a health plan: billed to the operator, never a charge here.

| Campo | Tipo |
|---|---|
| `appointment_id` | `UUID` |
| `code` | `str` |
| `starts_at` | `datetime` |
| `insurer_name` | `str` |
| `plan_name` | `str` |
| `professional_name` | `str` |
| `billing_code` | `str` |

### `LedgerAccountInfo`

One account of the chart of accounts of the clinic's book (#246).

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `code` | `str` |
| `name` | `str` |
| `kind` | `str` |
| `parent_id` | `UUID | None` |
| `is_group` | `bool` |
| `is_active` | `bool` |

### `LedgerAccountStatement`

Ledger statement of one account in ``[start, end]``, with opening balance and paginated lines (#246).

| Campo | Tipo |
|---|---|
| `account_id` | `UUID` |
| `start` | `date` |
| `end` | `date` |
| `opening` | `int` |
| `page` | `Page[LedgerStatementLine]` |

### `LedgerBookInfo`

The clinic's default ledger book, as read through ``FinanceService`` (#246).

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `name` | `str` |
| `currency` | `str` |
| `basis` | `str` |
| `locked_until` | `date | None` |

### `LedgerCashFlow`

Realized and forecast cash flow of ``[start, end]`` (#246).

| Campo | Tipo |
|---|---|
| `start` | `date` |
| `end` | `date` |
| `opening` | `int` |
| `realized_in` | `int` |
| `realized_out` | `int` |
| `closing` | `int` |
| `forecast_in` | `int` |
| `forecast_out` | `int` |
| `months` | `tuple[LedgerCashFlowMonth, ...]` |

### `LedgerCashFlowMonth`

One month of the cash flow: realized and forecast inflows and outflows (#246).

| Campo | Tipo |
|---|---|
| `month` | `date` |
| `realized_in` | `int` |
| `realized_out` | `int` |
| `forecast_in` | `int` |
| `forecast_out` | `int` |

### `LedgerEntryInfo`

One sealed entry of the clinic's book, with its lines and reversal link (#246).

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `book_id` | `UUID` |
| `year` | `int` |
| `number` | `int` |
| `date` | `date` |
| `description` | `str` |
| `kind` | `str` |
| `rule` | `str` |
| `source_app` | `str` |
| `source_table` | `str` |
| `source_id` | `UUID | None` |
| `reverses_id` | `UUID | None` |
| `reversed_by_id` | `UUID | None` |
| `total` | `int` |
| `digest` | `str` |
| `lines` | `tuple[LedgerEntryLineInfo, ...]` |

### `LedgerEntryLineInfo`

One debit or credit line of a sealed ledger entry (#246).

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `account_id` | `UUID` |
| `debit` | `int` |
| `credit` | `int` |
| `memo` | `str` |

### `LedgerIncomeStatement`

Revenue, expense and result of ``[start, end]`` (#246).

| Campo | Tipo |
|---|---|
| `start` | `date` |
| `end` | `date` |
| `revenue` | `int` |
| `expense` | `int` |
| `result` | `int` |
| `rows` | `tuple[LedgerReportRow, ...]` |

### `LedgerReportRow`

One account row of a trial balance or income statement (#246).

| Campo | Tipo |
|---|---|
| `account_id` | `UUID` |
| `code` | `str` |
| `name` | `str` |
| `kind` | `str` |
| `parent_id` | `UUID | None` |
| `is_group` | `bool` |
| `opening` | `int` |
| `debit` | `int` |
| `credit` | `int` |
| `closing` | `int` |

### `LedgerStatementLine`

One line of an account statement with the running balance (#246).

| Campo | Tipo |
|---|---|
| `line_id` | `UUID` |
| `entry_id` | `UUID` |
| `date` | `date` |
| `year` | `int` |
| `number` | `int` |
| `description` | `str` |
| `memo` | `str` |
| `debit` | `int` |
| `credit` | `int` |
| `balance` | `int` |

### `LedgerTrialBalance`

Trial balance of ``[start, end]``: every account, totals summing analytic accounts (#246).

| Campo | Tipo |
|---|---|
| `start` | `date` |
| `end` | `date` |
| `rows` | `tuple[LedgerReportRow, ...]` |
| `total_debit` | `int` |
| `total_credit` | `int` |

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

### `MonthCheck`

What still needs a look before the month goes to the accountant (#466), with where it is settled.

| Campo | Tipo |
|---|---|
| `label` | `Any` |
| `url` | `str` |
| `detail` | `Any` |
| `action` | `Any` |

### `MonthFile`

A file of the month for the accountant (#466): on its own, or with the others in one download.

| Campo | Tipo |
|---|---|
| `filename` | `str` |
| `label` | `Any` |
| `read` | `Callable[[], bytes]` |
| `detail` | `Any` |

### `MonthPendingInfo`

What of a period still needs a look before its files go to the accountant (#466).

| Campo | Tipo |
|---|---|
| `open_sessions` | `int` |
| `draft_charges` | `int` |
| `overdue_bills` | `int` |
| `overdue_amount` | `int` |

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

### `NoticeDraft`

What the patient would receive, and whether it can go: ``reason`` is empty or one of ``NOTICE_REASONS``.

| Campo | Tipo |
|---|---|
| `allowed` | `bool` |
| `reason` | `str` |
| `channel` | `str` |
| `phone` | `str` |
| `text` | `str` |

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

### `PatientDueInfo`

Due state of open charges for one patient (#394): never carries money amounts.

| Campo | Tipo |
|---|---|
| `patient_id` | `UUID` |
| `state` | `str` |
| `earliest_due` | `date` |

### `PayablesReport`

The balance of the open bills on a day, by due date: overdue by age, due in 7 days, later.

| Campo | Tipo |
|---|---|
| `as_of` | `date` |
| `buckets` | `tuple[DueBucket, ...]` |
| `total` | `int` |
| `schedule` | `tuple[DueBucket, ...]` |

### `PaymentBreakdown`

One row of a breakdown of the bill payments: a category, a method or a supplier, with the net outflow.

| Campo | Tipo |
|---|---|
| `key` | `str` |
| `label` | `str` |
| `amount` | `int` |
| `count` | `int` |

### `PaymentConsequence`

What reversing a payment does to what an app keeps of it: ``effects``, and ``follow_ups`` left to the person.

| Campo | Tipo |
|---|---|
| `effects` | `tuple[Any, ...]` |
| `follow_ups` | `tuple[Any, ...]` |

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

A payment; an online one (#413) has no ``session_id`` nor ``received_by_id``, and ``origin`` its app.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `charge_id` | `UUID` |
| `session_id` | `UUID | None` |
| `method` | `str` |
| `amount` | `int` |
| `received_at` | `datetime` |
| `installments` | `int` |
| `authorization_code` | `str` |
| `received_by_id` | `UUID | None` |
| `status` | `str` |
| `reversed_at` | `datetime | None` |
| `reverse_reason` | `str` |
| `ledger_settlement_id` | `UUID | None` |
| `revision` | `int` |
| `tendered_amount` | `int | None` |
| `change` | `int` |
| `origin` | `str` |
| `fee` | `int` |

### `PaymentLink`

A live online payment link of a charge: its ``https://`` address and until when it takes a payment.

| Campo | Tipo |
|---|---|
| `url` | `str` |
| `expires_at` | `datetime | None` |

### `PeriodTotals`

What came in and went out in a period of days (#460), net of the reversals.

| Campo | Tipo |
|---|---|
| `start` | `date` |
| `end` | `date` |
| `received` | `int | None` |
| `paid` | `int | None` |

### `PlannedBill`

One bill of a plan, before anything is posted (#466): its number in the plan, due date and amount.

| Campo | Tipo |
|---|---|
| `number` | `int` |
| `due_date` | `date` |
| `amount` | `int` |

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

### `PriceChangeInput`

The new amount of one item for ``change_prices`` (#463), with the revision the page showed.

| Campo | Tipo |
|---|---|
| `item_id` | `UUID` |
| `amount` | `int` |
| `expected_revision` | `int` |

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

### `ReceiptNotice`

What a notice to the patient may say of a receipt (#428): whose it is and its number, never amounts or names.

| Campo | Tipo |
|---|---|
| `receipt_id` | `UUID` |
| `patient_id` | `UUID` |
| `number` | `str` |
| `issued_at` | `datetime` |
| `voided` | `bool` |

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

### `RecurrenceInfo`

A bill that repeats; ``generated`` counts its bills.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `wallet_id` | `UUID` |
| `supplier_id` | `UUID` |
| `supplier_name` | `str` |
| `description` | `str` |
| `category` | `str` |
| `amount` | `int` |
| `day_of_month` | `int` |
| `interval_months` | `int` |
| `start_date` | `date` |
| `end_date` | `date | None` |
| `max_occurrences` | `int | None` |
| `status` | `str` |
| `generated_until` | `date | None` |
| `generated` | `int` |
| `revision` | `int` |
| `next_due` | `date | None` |
| `next_new_due` | `date | None` |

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

### `ReversalCheck`

What reversing the payment does (#465), before it is confirmed; only what applies to this payment.

| Campo | Tipo |
|---|---|
| `payment_id` | `UUID` |
| `charge_id` | `UUID` |
| `charge_code` | `str` |
| `amount` | `int` |
| `method` | `str` |
| `received_at` | `datetime` |
| `receipt_number` | `str` |
| `session_closed_on` | `date | None` |
| `effects` | `tuple[str, ...]` |
| `follow_ups` | `tuple[str, ...]` |

### `SentNotice`

A notice an app already sent of a charge (an automatic step, for example): when, how and what.

| Campo | Tipo |
|---|---|
| `charge_id` | `UUID` |
| `sent_at` | `datetime` |
| `channel` | `str` |
| `label` | `Any` |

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
| `bills_paid_cash` | `int` |

### `SupplierDueInfo`

Due state of open payable bills for one supplier (#394): never carries money amounts.

| Campo | Tipo |
|---|---|
| `supplier_id` | `UUID` |
| `state` | `str` |
| `earliest_due` | `date` |

### `SupplierInfo`

Who the clinic pays; ``name``, ``document``, ``pix_key``, ``phone`` and ``email`` are personal data.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `wallet_id` | `UUID` |
| `name` | `str` |
| `document` | `str` |
| `pix_key` | `str` |
| `phone` | `str` |
| `email` | `str` |
| `note` | `str` |
| `is_active` | `bool` |
| `revision` | `int` |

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

### `WalletInfo`

The accounts payable of the clinic: a container; ``writable`` says the actor creates and pays bills.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `name` | `str` |
| `book_id` | `UUID` |
| `is_default` | `bool` |
| `writable` | `bool` |
| `revision` | `int` |

<!-- END GENERATED -->

## Eventos publicados

| Tipo | Quando | Payload |
|---|---|---|
| `med_finance.charge_confirmed`, `_paid`, `_cancelled`, `_written_off`, `_write_off_reversed` | confirmação, quitação por pagamento, cancelamento, baixa do saldo e estorno da baixa (#468; nunca o motivo) | `code`, `desk`, `patient`, `status`, `total`, `origin_app`, `origin_key` |
| `med_finance.payment_registered`, `_reversed` | `register_payment`, `reverse_payment`, `register_online_payment`, `reverse_online_payment` | `charge`, `method`, `amount`, `status` |
| `med_finance.receipt_issued`, `_voided` | emissão e anulação do recibo | `number`, `charge`, `amount`, `seal_digest` (o paciente, por `receipt_notice`) |
| `med_finance.bill_created`, `_paid`, `_cancelled` | lançamento, quitação e cancelamento da conta a pagar (#231) | `code`, `wallet`, `supplier`, `status`, `amount`, `origin_app`, `origin_key` |
| `med_finance.bill_payment_registered`, `_reversed` | `pay_bill`, `reverse_bill_payment` | `bill`, `method`, `amount`, `status` |

Nunca nome nem documento do paciente, do pagador ou do fornecedor (o fornecedor vai só pelo `sysid`).

## Pontos de extensão

`register_charge_origin(ChargeOrigin(app_label, label))`, reexportada por este módulo e chamada no `ready()`: declara uma app que cria contas por `create_charge(origin_app=..., origin_key=...)`; a mesma origem devolve a mesma conta. O financeiro registra a origem `med_scheduling` (a consulta).

`register_bill_origin(BillOrigin(app_label, label))` (#231), reexportada e chamada no `ready()` como a de cima: declara uma app que lança contas a pagar por `create_bill(origin_app=..., origin_key=...)`; a mesma origem devolve as mesmas contas (as parcelas, se houver). Nenhuma origem vem registrada: é para o repasse e outras despesas que nascem em outra app.

`register_charge_panel(ChargePanel(code, label, template | url_name, order, visible, context))` e `register_receipt_panel(ReceiptPanel(...))` estão **depreciadas desde 0.4.0 e saem na 0.5.0 (#178): use os [encaixes](#encaixes-da-conta-e-do-recibo) `med_finance.charge_panels` e `med_finance.receipt_panels`.** Até lá, cada uma emite `DeprecationWarning` com o nome do encaixe e converte o DTO na contribuição equivalente: `<code>_charge` ou `<code>_receipt` (um código pode ter painel nas duas páginas sem colisão), com o rótulo, a `order` e o `visible` do DTO; o `context(actor=..., charge_id=...)` antigo roda sem a requisição (sem `context`, o template sai sem valores próprios); o código na página (`data-panel`, `PanelInfo.code`) continua `code`. O código é `<app_label>.<nome>` da app que registra; código repetido com outro painel ou fora do formato é recusado (`ValueError`). Um painel de link (`url_name`) vira um painel desenhado por `med_finance/templates/med_finance/_panel_link.html`: "Abrir", para a rota da app com a organização e o `sysid` por posição, como antes. O template recebe o que o encaixe dá (`organization_id`, `slot`, `contribution`, o `sysid` e o mapeamento do `context`, sem conversão para texto), não mais `panel`.

`register_payment_link(code, provider)`, `register_charge_notices(code, provider)` e `register_payment_consequence(code, provider)` (#465), `register_month_checks(code, provider)` e `register_month_files(code, provider)` (#466), reexportadas e chamadas no `ready()` da app dona do dado. `code` é `<app>.<nome>`; o provedor só roda com a app ativa na organização, autoriza pelo serviço dela e lê, sem gravar. O que falha some e vai para o log pelo código e pelo tipo do erro.

| Registro | Provedor | Devolve | Onde aparece |
|---|---|---|---|
| `register_payment_link` | `(*, actor, charge_id)` | `PaymentLink(url, expires_at)` ou `None` | O texto de "Cobrar" |
| `register_charge_notices` | `(*, actor, charge_ids)`, as contas da página de uma vez | `SentNotice(charge_id, sent_at, channel, label)` | O último aviso na lista e o histórico em "Cobrar" |
| `register_payment_consequence` | `(*, actor, payment_id)` | `PaymentConsequence(effects, follow_ups)` ou `None` | A confirmação do estorno: o que acontece e o que falta a pessoa fazer |
| `register_month_checks` (#466) | `(*, actor, start, end)` | Uma lista de `MonthCheck(label, url, detail, action)` | Resultado, "Falta conferir antes de enviar": o que ainda pede conferência no período, sem paciente; roda com a página, então é uma contagem ou duas |
| `register_month_files` (#466) | `(*, actor, start, end)` | Uma lista de `MonthFile(filename, label, read, detail)` | Resultado, os arquivos do mês e o ZIP; `read()` roda só no download e devolve os bytes; o nome é minúsculo, sem espaço e sem dado de pessoa |

`charge_panels` e `receipt_panels` autorizam pela leitura do caixa (quem não lê a conta recebe `NotFound`, e a página, 404) e listam as contribuições aos encaixes com o filtro do núcleo (apps ativas na organização, porta e `visible`), cada uma com os pares que o `context` dela devolve, rodado sem a requisição; um `visible` ou `context` que falha, ou um `context` sem nada a mostrar, deixa só aquele painel de fora e é registrado no log pelo código e pelo tipo do erro. Um painel de link de `register_receipt_panel` ou `register_charge_panel` sai com `url_name` e `template` vazio, como antes. As páginas não usam esses métodos: rodam os encaixes pelo núcleo.

## Encaixes da conta e do recibo

O financeiro declara cinco encaixes do núcleo ([encaixes de interface](https://github.com/alaorneto/skeleton/blob/v0.43.0/docs/extending.md#encaixes-de-interface), #177). Outra app contribui com `contribute(SlotContribution(slot="med_finance.<nome>", ...))` no `ready()` dela, só pelo nome, sem importar esta app. Nome, tipo e sujeito são contrato público desta app: renomear exige depreciação e versão *major*.

| Encaixe | Tipo | Sujeito | Limite | Onde aparece |
|---|---|---|---|---|
| `med_finance.charge_panels` | `panel` | `charge_id` | 12 | Página da conta, logo depois de "Receber" (até a 0.30.0, no fim da página), por `order` (substitui `register_charge_panel`) |
| `med_finance.charge_side_panels` | `panel` | `charge_id` | 6 | Coluna ao lado da conta (#465): o que só informa, como a nota fiscal |
| `med_finance.receipt_panels` | `panel` | `receipt_id` | 12 | Coluna ao lado do recibo, por `order`; nunca na impressão (substitui `register_receipt_panel`) |
| `med_finance.tabs` | `tab` | `organization_id` | 2 | Abas do Financeiro, entre "Contas a pagar" e "Recibos de pagamento" (#465) |
| `med_finance.patient_views` | `tab` | `patient_id` | 3 | Segundo nível da aba Financeiro do paciente, depois de "Contas" (#466); sem contribuição, não aparece. A página da vista desenha o cabeçalho do paciente e inclui `med_finance/templates/med_finance/_patient_views.html` |

- **Quem vê:** as páginas já exigem a leitura do caixa (quem não lê a conta ou o recibo recebe 404), então o painel só aparece para quem lê o caixa; a contribuição ainda autoriza o que mostra pelo serviço da própria app (default deny), com as duas apps ativas na organização.
- **Moldura:** os painéis dos encaixes ficam na moldura da página (`data-panel` com o nome da contribuição, ou o código do DTO de um registry depreciado), por `order` e depois pelo nome; o template recebe o mapeamento do `context`, `organization_id`, `slot`, `contribution` e o `charge_id` (ou `receipt_id`). Só o `sysid` chega ao painel.
- **Falha:** uma contribuição recusada, que lança ou que devolve fora do tipo some sem derrubar a página.
- `charge_panels` e `receipt_panels` devolvem os painéis dos encaixes (#178).

## Contribuições a outras apps

Registradas no `ready()`: os passos de configuração `med_finance.desk` e `med_finance.payables` (#230), a aba `med_finance.account` e o painel `med_finance.balance` (com `visible`, nos encaixes `med_patients.tabs` e `med_patients.summary`), a linha do tempo e o relatório do titular `med_finance.finance` e a guarda `med_finance.retention` de `med_patients`; a ação `med_finance.collect` ("Receber", 20) no encaixe `med_scheduling.appointment_actions` (#177), com `visible` pela situação da consulta (chegou, em atendimento ou realizada), lida pelo `SchedulingService`; as chaves de conta `med_finance.*` (as de despesa `med_finance.expense_*` e `med_finance.company_card` desde a 0.6.0) e as regras `med_finance.cash_supply` e `cash_withdrawal` do livro.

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
| 0.6.0 | Contas a pagar (#228): `setup_payables`, `wallets`, `expense_categories`, `suppliers`, `supplier`, `add_supplier`, `update_supplier`, `create_bill`, `bill`, `bills`, `bills_for_origin`, `cancel_bill`, `pay_bill`, `reverse_bill_payment`, `attach_to_bill`, `bill_attachments`, `bill_attachment_url`, `create_recurrence`, `recurrences`, `recurrence`, `update_recurrence`, `pending_recurring_bills`, `generate_recurring_bills`, `payables` e `bill_payments_report`, com os DTOs deles e o registry `register_bill_origin`; `bills_paid_cash` no fim de `SessionReport`, com padrão, e o dinheiro esperado da sessão desconta as contas pagas em dinheiro |
| 0.12.0 | Sistema de design nas telas (#317): `open_due_total` no fim de `DailySummary`, com padrão (o saldo das contas `open_due`); a contribuição "A receber hoje" (`med_finance.receivable_today`) no encaixe `med_scheduling.reception_highlights`; o Caixa do dia e as Contas a pagar seguem o desenho novo |
| 0.22.0 | Pagamento online (#413): `register_online_payment` e `reverse_online_payment`, só em `system_context`, e `enable_online_payments`; `origin` e `fee` no fim de `PaymentInfo`, com padrão, e `session_id` e `received_by_id` passam a poder ser `None` (no pagamento online); `online` no fim de `DeskInfo`, com padrão |
| 0.23.0 | Portal e tarefas (#417, #418): `create_charge_by_origin`, só em `system_context`, para uma origem de conta registrada; `portal_receipts` e `portal_receipt` (`allow_external`) |
| 0.24.0 | Recorte do portal (#423): `portal_receipts` e `portal_receipt` pedem o escopo `receipts` do portal; `cancel_charge_by_origin` (#426), só em `system_context`, para a origem cancelar a conta que criou; `receipt_notice` (#428), só em `system_context`, para o consumidor de `receipt_issued` saber o paciente |
| 0.29.0 | Faturar o convênio (#450): `payer_name` e `payer_document` em `create_charge_by_origin`, com padrão; `third_party` no fim de `ChargeOrigin`, com padrão `False`: a conta de uma origem de terceiro fica fora de `patient_balance` |
| 0.31.0 | Baixa do saldo que não será recebido (#468): `write_off_charge`, `reverse_write_off`, `write_offs` (`WriteOffInfo`) e `enable_write_offs`; `written_off_total` no fim de `ChargeInfo` e `write_offs` no fim de `DeskInfo`, com padrão; a situação de conta `written_off`; os eventos `charge_written_off` e `charge_write_off_reversed`; `cancel_charge` e `cancel_charge_by_origin` recusam a conta com baixa (`has_write_offs`) |
| 0.32.0 | Início por perfil (#460): `finance_use` (`FinanceUse`) e `period_totals` (`PeriodTotals`: recebido e pago num período, líquidos de estorno) |
| 0.32.0 | Receber, cobrar e conferir (#465): `charges_overview`, `charge_notices`, `reminder_draft`, `send_reminder`, `receipt_draft`, `send_receipt`, `reversal_check`, `day_appointments`, `insured_appointments` e `insured_count`, com os DTOs deles; `open_total` e `unbilled` no fim de `ClosingCheck`, `charges(oldest_due_first=)` e `receivables(ranges=)`, tudo com padrão; os encaixes `med_finance.charge_side_panels` e `med_finance.tabs`; `med_finance.charge_panels` passa a ficar logo depois de "Receber" e `med_finance.receipt_panels`, ao lado do recibo; `register_payment_link`, `register_charge_notices` e `register_payment_consequence` |
| 0.32.0 | Recepção (#462), sem mudar serviço: a marca `med_finance.payment` ("Falta pagar", com o valor) nas consultas da Recepção (`register_row_marks` da agenda); "A receber hoje" some quando não há nada a receber |
| 0.32.0 | Reajustar vários preços (#463): `change_prices` (`PriceChangeInput`), vários itens a partir do mesmo dia, todos ou nenhum. O financeiro registra os preços dos tipos de atendimento em `register_type_pricing` da agenda |
| 0.32.0 | Contas a pagar e relatórios (#466): `pay_bills` (`BillPaymentInput`), `plan_installments` e `plan_recurrence` (`PlannedBill`), `month_pending` (`MonthPendingInfo`); `bills(query=, bill_ids=)`, `schedule` no fim de `PayablesReport` e `next_due` e `next_new_due` no fim de `RecurrenceInfo`, com padrão; uma recorrência passa a ter no máximo uma conta por mês, retomada não cobra a pausa, e o job diário `med_finance.generate_recurring_bills` cria as próximas; o encaixe `med_finance.patient_views`; `register_month_checks` (`MonthCheck`) e `register_month_files` (`MonthFile`) |
