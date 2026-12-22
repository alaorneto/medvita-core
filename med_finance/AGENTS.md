# med_finance: Financeiro

Regras do núcleo: `AGENTS.md` do Skeleton (link no [`AGENTS.md` da raiz](../AGENTS.md)). Regras da suíte: [`../AGENTS.md`](../AGENTS.md). Este arquivo só traz o que é próprio desta app.

## Propósito e limites

Frente de caixa do consultório: tabela de preços, caixa com abertura e fechamento, conta a receber do paciente, recebimento particular e recibos numerados; e as contas a pagar da clínica (fornecedores, parcelas, recorrência, pagamento pelo banco, cartão da clínica ou caixa, anexos e relatórios). Títulos, baixas, lançamentos e relatórios contábeis ficam no `skeleton_ledger`.

**Não faz:** TISS, NFS-e, repasse, maquininha integrada, cobrança recorrente de paciente, conciliação bancária, pagamento automático de conta (o job diário só lança as contas que se repetem, ADR-009).

## Tabelas

- Contêineres `PriceList` (tabela de preços), `CashDesk` (um caixa) e `PayableWallet` (as contas a pagar; só o Financeiro por padrão, ADR-006).
- Derivadas: `PriceItem` (da tabela); `CashSession`, `Charge` (do caixa); `CashMovement` (da sessão); `ChargeItem`, `Payment`, `Receipt`, `ChargeNotice`, `ChargeWriteOff` (da conta); `ReceiptVoid` (do recibo); `Supplier`, `Bill`, `BillRecurrence` (da carteira); `BillPayment` (da conta a pagar).
- Selada: `Receipt`.
- Pagador, documento e nomes fotografados no recibo são `personal_fields`; do fornecedor, nome, documento, chave Pix, telefone e e-mail.
- A lógica das contas a pagar fica em `payables.py` (`PayablesService`, mesclado no `FinanceService`); as páginas em `views_payables.py`. A consulta contábil somente leitura fica em `accounting.py` (`AccountingService`, mesclado no `FinanceService`); as páginas em `views_accounting.py` (#246). Os CSVs dos relatórios e o ZIP do mês ficam em `month_files.py`, e o job diário das contas que se repetem em `jobs.py` (#466). Cobrar, enviar o recibo, conferir o estorno e as contagens do caixa ficam em `collection.py` (`CollectionService`, mesclado no `FinanceService`; #465).

## Serviços e pontos de extensão

- Oferece `FinanceService`, os registries `register_charge_origin` e `register_bill_origin`, os provedores `register_payment_link`, `register_charge_notices` e `register_payment_consequence` (`extension.py`, #465), as conferências e os arquivos do mês `register_month_checks` e `register_month_files` (#466) e os encaixes da conta, do recibo, das abas e das vistas do paciente (`slots.py`, #177); `register_charge_panel` e `register_receipt_panel` são envelopes depreciados dos encaixes até a 0.5.0 (#178).
- Publica `charge_confirmed`, `charge_paid`, `charge_cancelled`, `charge_written_off`, `charge_write_off_reversed`, `payment_registered`, `payment_reversed`, `receipt_issued`, `receipt_voided`, `bill_created`, `bill_paid`, `bill_cancelled`, `bill_payment_registered` e `bill_payment_reversed`.
- Consome `PatientService`, `SchedulingService` e o `LedgerService` do núcleo. Não consome os eventos da agenda: um consumidor roda em contexto de sistema, onde o núcleo não numera nem lê o título (alaorneto/skeleton#577); a conta da consulta nasce por "Receber" (`charge_for_appointment`).
- `ledger_bridge.py` é o único módulo que chama o livro. O livro autoriza título, baixa e lançamento de regra pelo registro de origem desta app; o caixa guarda as contas do livro de cada forma de pagamento (`payment_accounts`), resolvidas no `setup`.
- Contribui em `integration.py`: origem de conta `med_scheduling`, ação "Receber", aba "Financeiro" (só para quem lê um caixa), linha do tempo, relatório do titular e a guarda de retenção de 5 anos.
- Superfícies: páginas em `views.py` e API REST em `api.py`; nenhuma consulta modelo.
- Busca global (`search.py`, #315, #392, #394): `med_finance.charges` ("Contas", conceito `med_finance.charge`: só pelo número, com o nome do paciente por `PatientService.summaries` e a situação) e `med_finance.suppliers` ("Fornecedores", conceito `med_finance.supplier`: nome ou início do documento, para quem lê a carteira). Ambos emitem `ref` e `concept`, resolvem acessos recentes em lote (`resolve_charges` via `charges_by_id`, `resolve_suppliers` via `suppliers_by_id`) e gravam acesso nas telas `charge_view` e `supplier_view` em `GET`. Sinais de contexto (sempre no dia da clínica e nunca com valor em dinheiro): `med_finance.patient_charges` (`patients_due`: "Conta vencida" 55, "Conta vence hoje" 45, "Conta em aberto" 40), `med_finance.charge_due` ("Vencida há N dia(s)" 55, "Vence hoje" 45) e `med_finance.supplier_due` (`suppliers_due`: "Pagamento vencido" 55, "Pagamento vence hoje" 45).
- As referências do recibo (conta e pagamento) ficam fora de `seal_fields`, porque já são imutáveis; o resumo as cobre pelo `extra` (`receipt_extra`).

## Invariantes do domínio

1. Dinheiro é inteiro em centavos; nunca `float`.
2. Número de recibo não tem lacuna nem é reutilizado; recibo emitido não muda (anulação é outro registro).
3. Todo recebimento, e todo pagamento de conta em dinheiro, pertence a uma sessão de caixa aberta; a conta paga em dinheiro sai do esperado.
4. Todo valor confirmado tem título no livro e todo pagamento tem baixa; estorno é lançamento novo.
5. Nome e documento do paciente e do fornecedor não vão para o livro: o título leva só o `sysid`.
6. O aviso ao paciente leva o número, o valor e o vencimento, nunca o que foi atendido; `ChargeNotice` não guarda texto nem contato.

## Testes e especificação

- Testes: `python -m pytest med_finance/tests -q -n auto` a partir da raiz, com o ambiente de `docs/development.md`.
- Especificação: `docs/spec.md`, decisões em `docs/adr.md` e contrato do serviço em `docs/service-api.md`, todos neste pacote.
