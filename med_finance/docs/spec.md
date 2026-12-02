# Financeiro

A frente de caixa do consultório: tabela de preços, conta do paciente, recebimento particular (dinheiro, Pix, cartão, transferência), caixa com abertura e fechamento e recibos numerados. A contabilidade (títulos, baixas, lançamentos, relatórios, contas a pagar) fica no livro contábil do núcleo (`skeleton_ledger`). A app **não** faz TISS, NFS-e, repasse, maquininha integrada nem cobrança recorrente.

## Contract

### Ativação e dependências

Depende de `io.medvita.patients` (o paciente de cada conta), de `io.medvita.scheduling` (a consulta e o emitente do recibo) e de `org.skeleton.ledger` (títulos, baixas e lançamentos). Instalada globalmente e ativada por organização, depois das dependências.

### Acesso

Dois contêineres (`SecuredRecord` expostos):

- `PriceList`: uma tabela de preços; os itens derivam dela.
- `CashDesk`: um caixa, ligado a um livro contábil; sessões, movimentos, contas, pagamentos e recibos derivam dele.

O `setup` (capacidade `access.manage` e gestão do livro padrão) prepara o livro (cria o padrão se faltar, aplica o plano de serviços, cria as contas de Pix, cartões e aportes, vincula as chaves `med_finance.*`), cria a tabela de preços e o caixa padrão, privados e do administrador, dá ao papel `member` leitura e alteração das duas tabelas e concede: leitura do caixa e da tabela aos grupos de leitura, leitura e alteração do caixa aos de escrita, alteração da tabela de preços aos gestores de preço. A página vem com os grupos dos perfis da suíte marcados (#181): Recepção e Financeiro recebem no caixa, o Financeiro altera os preços e nenhum grupo vem só consultando (quem só consulta lê também o caixa).

O livro autoriza títulos, baixas e lançamentos de regra pelo registro de origem (a conta, o movimento): quem trabalha no caixa não precisa de acesso ao livro. O caixa guarda as contas do livro de cada forma de pagamento (`payment_accounts`), resolvidas no `setup` por quem gere o livro.

### Modelo de dados

Valores sempre em inteiros de centavos.

**`PriceList`** (contêiner): `name`, `currency` (`BRL`, imutável), `is_default`.

**`PriceItem`** (derivada da tabela de preços): `code` (único por tabela entre os vivos, ativos ou não; é o `billing_code` dos tipos de atendimento), `description`, `amount` (o valor com que o item foi incluído), `is_active`.

**`PriceChange`** (derivada da tabela de preços, imutável; #212): o histórico de preços de um item: `item`, `amount`, `valid_from` (a data a partir da qual vale), `changed_by`. Nada é apagado: um preço novo é uma linha nova.

**`CashDesk`** (contêiner): `name`, `book` (o livro, imutável), `price_list` (a tabela padrão do caixa), `payment_accounts`, `is_default`, `fiscal_issuer` (`practice`, o padrão, ou `professional`: quem emite o documento fiscal dos pagamentos do caixa).

**`CashSession`** (derivada do caixa): `opened_by`, `opened_at`, `opening_amount` (o fundo de troco; imutáveis), `status` (aberto, fechado; uma sessão aberta por caixa), `closed_by`, `closed_at`, `counted_amount`, `expected_amount`, `difference` (do dinheiro), `note`, e a conferência das outras formas no fechamento (#214): `expected_by_method` (o recebido de cada forma) e `counted_by_method` (o informado, só das formas conferidas). Uma sessão fechada antes da 0.5.0 não tem as duas e lê só a linha do dinheiro.

**`CashMovement`** (derivada da sessão, imutável): `kind` (suprimento ou sangria), `amount`, `reason`, `at`, `ledger_entry` (o lançamento no livro).

**`Charge`** (derivada do caixa): `code` (`C` + 8 dígitos da sequência `med_finance.charge`), `patient`, `payer_name` e `payer_document` (`personal_fields`; vazio = o próprio paciente; CPF ou CNPJ válido), `status` (rascunho, em aberto, parcialmente paga, paga, cancelada), `total`, `paid_total`, `due_date`, `origin_app` e `origin_key` (uma conta por origem), `appointment` (a consulta de origem, só o `sysid`; uma consulta tem no máximo uma conta viva, #213), `ledger_title` (o título no livro), `note`, `confirmed_at`, `cancelled_at`, `cancel_reason`, `cancelled_by` (#214; vazio numa conta cancelada antes da 0.5.0).

**`ChargeItem`** (derivada da conta): `price_item`, `code`, `description`, `quantity`, `unit_amount`, `discount_amount` (até o valor do item), `total`. Muda só com a conta em rascunho.

**`Payment`** (derivada da conta): `session` (a sessão aberta do caixa da conta), `method` (dinheiro, Pix, débito, crédito, transferência, outro), `amount`, `received_at`, `installments` (mais de uma só no crédito), `authorization_code`, `received_by`, `tendered_amount` (o dinheiro entregue, quando houve troco, #214; imutáveis), `status` (registrado, estornado), `reversed_at`, `reverse_reason`, `ledger_settlement` (a baixa no livro).

**`Receipt`** (derivada da conta, selável, um por pagamento): `number` (`<ano>/<6 dígitos>`, sequência `med_finance.receipt` sem lacunas, reiniciada a cada ano), `issued_at`, `amount`, `method`, e as fotografias da emissão: `payer_name` e `payer_document`, `patient_name`, `description` (itens da conta), `issuer_name` e `issuer_document` (o consultório), `professional_name`, `professional_council` e `professional_tax_id` (o profissional da consulta), e `details` (#215, imutável): endereço e telefone da clínica, número, total e saldo da conta depois do pagamento, parcelas, código e data da consulta. Os campos pessoais estão em `personal_fields`.

**`ReceiptVoid`** (derivada do recibo, imutável, uma por recibo): `reason`, `voided_at`, `voided_by`.

### Preços

`price_items` lista os itens (da tabela padrão, sem `price_list_id`) com o valor que vale hoje; `price_for(code)` devolve o item ativo do código, com o valor de hoje, ou `None`. `add_price_item` exige alteração na tabela; código que a tabela já tem, ativo ou não, é `Conflict("duplicate_code")` com a mensagem que diz o código ("Já existe um item com o código consulta."), e a página a mostra no campo do código. `update_price_item` muda descrição ou atividade, com CAS (`is_active` falso desativa e verdadeiro reativa: o código nunca é liberado); o código nunca muda.

**Vigência (#212).** `change_price(item_id, amount, valid_from)` grava um preço novo a partir de uma data, sem apagar o anterior; uma data futura agenda o reajuste. O valor de um item num dia é o da última vigência com `valid_from` naquele dia ou antes (no mesmo dia, vale a registrada por último); sem vigência, o valor de inclusão (`PriceItem.amount`). Uma conta usa o preço que vale no dia em que é criada e o guarda na linha (`ChargeItem.unit_amount`): contas já criadas nunca mudam. Valor negativo e vigência anterior à última do item são `InvalidInput`. Um `amount` em `update_price_item` vira vigência a partir de hoje. `price_item` e `price_history` leem o item e o histórico (o mais novo primeiro, `in_force` no que vale hoje); `PriceItemInfo` traz `valid_from` do valor de hoje e o próximo reajuste agendado (`next_amount`, `next_valid_from`). Os itens anteriores à 0.5.0 não ganham linha no histórico: o valor de inclusão é a primeira vigência.

### Caixa

- `open_session` abre uma sessão do caixa (alteração no caixa); outra aberta é `Conflict("session_already_open")`, também na corrida (restrição única).
- `add_movement` grava suprimento ou sangria e lança no livro pela regra `med_finance.cash_supply` (débito em dinheiro, crédito em aportes e retiradas) ou `cash_withdrawal` (o inverso), autorizada pelo próprio movimento; sangria maior que o dinheiro esperado é `Conflict("insufficient_cash")`; sessão fechada não recebe movimento.
- Dinheiro esperado = fundo de troco (a abertura) + pagamentos em dinheiro não estornados + suprimentos − sangrias. `close_session` grava quem fechou, quando, contado, esperado e diferença; a diferença não impede fechar.
- **Conferência por forma (#214).** O fechamento confere, além do dinheiro contado, o total de cada outra forma no extrato ou na maquininha: Pix e os cartões sempre, e transferência ou outro quando a sessão os recebeu (`close_session(counted_by_method=(("pix", 20000), ...))`). O esperado de cada forma é o que a sessão recebeu nela (pagamentos não estornados); a forma deixada em branco fica "Não conferido". A sessão grava o esperado e o informado de cada forma, e `SessionInfo.conference` dá esperado, informado e diferença de cada uma, o dinheiro primeiro. Forma desconhecida, repetida, o dinheiro entre as outras ou valor inválido são `InvalidInput`, e nada fecha. `closing_check` (leitura do caixa) devolve a mesma conferência e o número de contas do caixa em aberto até hoje, sem fechar. Fecha quem altera o caixa, tenha aberto a sessão ou não (#196, ADR-004): o Financeiro confere e fecha o caixa aberto pela Recepção. Quem só lê o caixa recebe `Forbidden`; a sessão já fechada, `Conflict("session_closed")`.
- `session_report` soma por forma de pagamento, suprimentos, sangrias e o esperado.
- O livro recusando (período travado, chave sem conta) vira `Conflict("ledger_rejected")` e nada fica pela metade.

### Contas

- `create_charge` (alteração no caixa e leitura do paciente) grava a conta com os itens; um item com `code` e sem valor usa o preço que vale hoje no item ativo da tabela do caixa (#212). Com `confirm=True` (padrão) a conta é confirmada na hora.
- Confirmar congela os itens, cria o título a receber no livro (categoria `med_finance.service_revenue`, origem a própria conta, contraparte só por `party_ref` = o `sysid` do paciente, nunca nome nem documento) e publica `charge_confirmed`. Total zero não confirma: cortesia é da agenda (`payment_kind="courtesy"`), não uma conta zerada.
- `origin_app` (uma origem registrada por `register_charge_origin`) e `origin_key` fazem a mesma origem devolver a mesma conta.
- `cancel_charge` exige motivo e nenhum pagamento ativo (estorne antes); grava quando e quem cancelou (#214), cancela o título e publica `charge_cancelled`. A conta cancelada mostra "Cancelada em", "Cancelada por" e o motivo.
- `patient_balance` soma o que o paciente deve nas contas em aberto que o ator lê.
- Eventos `charge_confirmed`, `charge_paid`, `charge_cancelled`: `code`, `desk`, `patient`, `status`, `total`, `origin_app`, `origin_key`.

### Pagamentos

- `register_payment` usa a revisão da **conta** como CAS (dois recebimentos simultâneos: um vence), exige conta em aberto, valor até o saldo e a sessão aberta do caixa da conta (`Conflict("no_open_session")`).
- **Troco (#214).** No dinheiro, `tendered_amount` é o valor entregue: o pagamento, a baixa, o recibo e o dinheiro esperado do caixa são o valor recebido (até o saldo), e `PaymentInfo.change` é o troco. R$ 400,00 entregues numa conta de R$ 350,00 registram R$ 350,00 e troco de R$ 50,00. Valor entregue em outra forma, ou menor que o valor recebido, é `InvalidInput` no campo, e nada é registrado. Baixa o título no livro na conta do caixa daquela forma de pagamento (dinheiro, Pix a compensar, cartões a receber, banco), atualiza o total pago e a situação, publica `payment_registered` e, ao quitar, `charge_paid`; com `issue_receipt`, emite o recibo na mesma transação.
- `reverse_payment` exige motivo e o recibo anulado, estorna a baixa no livro (que volta o saldo do título), reabre a conta (parcialmente paga ou em aberto) e publica `payment_reversed`. O estorno de uma sessão já fechada não muda o esperado gravado no fechamento.
- **Estorno num passo (#214).** Com `void_receipt=True`, `reverse_payment` anula o recibo vivo do pagamento com o mesmo motivo e estorna, na mesma transação: a conta nunca fica "Paga" com o recibo anulado, e a anulação (`receipt_voided`) e o estorno (`payment_reversed`) ficam os dois na trilha. Sem motivo, nada muda.
- Eventos `payment_registered` e `payment_reversed`: `charge`, `method`, `amount`, `status`.

### Recibos

- `register_payment(issue_receipt=True)` ou `issue_receipt` emitem o recibo do pagamento (um só; repetir devolve o mesmo): o número é pedido depois de todas as validações, na mesma transação do selo, e um rollback o devolve; o recibo é selado na emissão (`seal_record`, referências no `extra`) e publica `receipt_issued` (sem nome nem documento).
- `void_receipt` grava a anulação; o recibo continua íntegro (`verify_receipt` válido), aparece como anulado e o número não volta. O pagamento só é estornado com o recibo anulado.
- **O que o recibo traz (#215).** O emitente (razão social e CNPJ ou CPF do consultório) com o endereço e o telefone da clínica, o pagador com o CPF ou CNPJ formatado (o CPF do próprio paciente quando é ele quem paga, sem pagador na conta), o profissional com o conselho e a data do atendimento quando a conta tem consulta (lidos pelo `SchedulingService` como quem recebe os lê), as parcelas do cartão de crédito e, num pagamento parcial, "Pagamento parcial da conta C…, de R$ X; saldo R$ Y". Tudo é fotografado na emissão: o que vai além das colunas fica em `details`, que o selo cobre pelo `extra` só quando existe (os recibos emitidos antes continuam com o mesmo resumo, e a impressão deles mostra o endereço de hoje da clínica, como antes). Mudar o endereço da clínica depois não muda recibo emitido.
- **Segunda via (#215).** A primeira impressão do recibo, por quem o emitiu, na mesma sessão do navegador, é o original; toda outra impressão sai marcada "2ª via", com a data e a hora da reimpressão. Nada é gravado: a marca é da sessão.
- **Um recibo por pagamento (ADR-005).** Quem paga em duas formas recebe dois recibos, cada um com o número dele.
- **Buscas (#215).** A lista de contas busca por paciente (nome, CPF, código ou telefone, pelo `PatientService`) ou pelo número da conta ("C00000004" ou "c4"); a página "Recibos" lista os recibos dos caixas que o ator lê, do mais novo para o mais antigo, e busca pelo número ("2026/000003"), pelo paciente e pelo período de emissão. As duas buscas vão por POST: o termo nunca vai para o endereço, como na busca de pacientes. `charges(patient_ids=, code=)` e `receipts(number=, patient_ids=, start=, end=)` fazem a busca no serviço.
- O recibo não substitui documento fiscal (NFS-e, Receita Saúde).
- A data do recibo, na tela e na impressão, é a do relógio da clínica (#217): um recibo emitido às 01:30 UTC sai com a data do dia anterior num consultório em UTC−3.

### Dados fiscais do pagamento

O financeiro não emite documento fiscal: as apps de Receita Saúde (Medvita Pro) e de NFS-e (Medvita Business) partem de `payment_registered`, cujo payload só tem identificadores, e leem o resto por `fiscal_data(payment_id=...)`, com o recibo emitido ou não.

- **Emitente fiscal do caixa.** `fiscal_issuer` diz quem emite: o consultório (`practice`, o padrão: razão social, ou o nome, e o CPF ou CNPJ do consultório) ou o profissional da consulta (`professional`, para o médico autônomo que recebe direto dentro de uma clínica: nome e CPF dele). Com `professional`, uma conta sem consulta, ou cujo profissional não tem CPF, volta ao consultório; `issuer_kind` diz qual valeu. `set_fiscal_issuer` muda a configuração com CAS, para quem altera o caixa; nada já emitido muda.
- **O que sai.** Valor, data, forma e parcelas do pagamento; emitente; profissional (nome, conselho, CPF); pagador (o da conta ou, sem ele, o paciente, com nome civil e CPF); beneficiário (o paciente atendido); descrição dos itens; o número do recibo vivo, quando há; e a situação do pagamento: um pagamento estornado continua respondendo, marcado `reversed`, para que o documento já emitido seja cancelado.
- **Autorização.** A leitura do caixa, como as outras leituras do financeiro, mais a leitura do cadastro do paciente; o profissional vem da consulta como o ator a lê (quem não lê a agenda recebe o profissional vazio, como no recibo): quem não lê o caixa, ou o pagamento de outra organização, recebe `NotFound`. Nome e CPF saem só no DTO, nunca em evento, log ou URL.

### Agenda e página do paciente

- "Receber" (`med_finance.collect`, ordem 20) aparece nas consultas em "chegou", "em atendimento" e "concluída", na página da consulta e na linha dela no quadro da Recepção: é uma contribuição ao encaixe `med_scheduling.appointment_actions` (#177), cujo `visible` lê a situação pelo `SchedulingService` e mostra a ação só a quem recebe, isto é, altera algum caixa (#218): o profissional não a vê; o envio direto continua autorizado pelo caixa. `charge_for_appointment` cria (ou devolve) a conta da consulta particular com o código de cobrança do tipo de atendimento e o preço da tabela do caixa padrão, origem `med_scheduling`; convênio, cortesia, consulta cancelada ou falta não geram conta. A forma de pagamento da consulta vem do tipo de atendimento (a agenda copia a do tipo na marcação, salvo valor explícito): uma consulta de um tipo de convênio não gera conta mesmo marcada sem dizer a forma de pagamento.
- **Conta ligada à consulta (#213).** A conta guarda só o `sysid` da consulta; a página da conta mostra "Consulta de origem" (o código, com link para a consulta), a data do atendimento e o profissional com o conselho, lidos pelo `SchedulingService` (`charge_appointment`) como o ator os lê: quem lê o caixa mas não a agenda vê só que a conta é de uma consulta que não vê. Uma consulta tem no máximo uma conta viva (não cancelada), em qualquer caixa: `create_charge` com `appointment_id` de consulta que já tem conta é `Conflict("appointment_charged")` com a mensagem que diz a conta ("A consulta A0000005 já tem a conta C00000004."), e `charge_for_appointment` devolve a conta viva, feita por "Receber" ou à mão. Cancelada a conta, a consulta volta a não ter conta e "Receber" cria uma nova, ligada à consulta e sem a origem (que fica com a primeira). A consulta cancelada ou com falta não recebe conta.
- **"Receber" confirma (#213).** O primeiro envio de "Receber" (na consulta, no quadro da Recepção ou em "Gerar a conta") mostra a página de confirmação com o item e o preço de hoje (`appointment_billing`) e não cria nada; "Criar a conta" cria a conta ligada à consulta e a abre com "Conta criada.". A consulta que já tem conta vai direto a ela ("Esta consulta já tem a conta C…"). Sem preço ativo para o código de cobrança, volta com o aviso de incluir ou reativar o item. O "Cancelar" da confirmação volta à página de onde veio (consulta, caixa ou nova conta), pelo nome, nunca por um endereço recebido.
- **Atendimentos realizados sem conta (#213).** `unbilled_appointments` lista as consultas particulares "Realizada" sem conta viva, das agendas que o ator lê, da mais nova para a mais antiga, por paciente e período, com o item e o preço de hoje; canceladas, faltas, convênio e cortesia nunca aparecem, nem as de outra organização. O Caixa mostra as dos últimos 60 dias de todos os pacientes; a Nova conta, depois de escolher o paciente, as dele do último ano, com "Gerar a conta" e o campo "Consulta" (opcional) que liga a conta feita à mão à consulta escolhida.
- **O Financeiro lê a agenda (#213).** O perfil Financeiro lê `Schedule` (contribuição da agenda ao perfil) e a agenda nasce com o grupo Financeiro só consultando (`docs/access-model.md`): vê o dia, as consultas e a origem das contas; marcar, remarcar e cancelar continuam exigindo alteração na agenda.
- **Sem conta automática por evento.** A conta não nasce sozinha na chegada ou na conclusão: o consumidor de eventos do núcleo roda em contexto de sistema, sem ator, e nesse contexto não há como numerar a conta (`SequenceService`) nem ler o título do livro. A recepção usa "Receber"; a lacuna está registrada no núcleo.
- Aba "Financeiro" (`med_finance.account`, ordem 40), visível só para quem lê algum caixa; linha do tempo "Conta emitida" e "Pagamento recebido", sem valores; relatório do titular com contas (código, vencimento, total, situação) e recibos (número, valor).
- Guarda de retenção `med_finance.retention`: veta excluir ou anonimizar o paciente com conta dos últimos 5 anos (guarda fiscal; confirme o prazo com o contador).

### Relatórios

- `daily_summary(date)`: num dia local, o recebido por forma de pagamento, os estornos, as contas emitidas (quantidade e total) e as contas do dia em aberto; os totais em dinheiro batem com o saldo da conta de dinheiro no livro. Desde a #216, o resumo traz "Recebido (bruto)" (`gross`: todos os pagamentos recebidos no dia), "Estornado" (`reversed`: os deles estornados depois) e "Líquido" (`received` = bruto − estornado, que as formas somam), e as contas canceladas à parte (`cancelled`, `cancelled_total`), fora de "Contas emitidas".
- **Recebimentos por período (#216).** `receipts_report(start, end)` soma os pagamentos recebidos num período de dias da clínica (os dois inclusos, no fuso da clínica, #217), de até 366 dias: bruto, estornado e líquido, com o líquido quebrado por forma de pagamento, por profissional e por tipo de atendimento, as contas emitidas no período (sem as canceladas) e as canceladas à parte, e a lista dos pagamentos (até 5.000; os totais contam todos). Um pagamento conta no dia em que foi recebido, e o estorno dele também, como no resumo do dia: o mês soma os resumos dos dias dele. O profissional vem da consulta ligada à conta (#213), lida pelo `SchedulingService` como o ator a lê ("Sem atendimento" para a conta sem consulta; "Consulta de agenda que você não vê" para a de uma agenda que o ator não lê). O tipo de atendimento é o item da tabela de preços das linhas da conta (o código de cobrança do tipo de consulta, #213): um pagamento de conta com vários itens é repartido pelo total de cada linha em centavos inteiros (o resto vai às maiores frações) e as quebras somam o líquido exato; a linha de descrição livre entra em "Item fora da tabela", nunca com o texto digitado. Fim antes do início, período acima de 366 dias ou data inválida são `InvalidInput`; quem não lê caixa nenhum recebe `NotFound`.
- **Quem vê o relatório.** O mesmo acesso do resumo do dia: a leitura de um caixa. Na configuração padrão, a Recepção e o Financeiro, que recebem no caixa, abrem o relatório; a Recepção já via cada dia no resumo do dia e cada pagamento nas contas, e o relatório só soma o que ela já lê. Quem não lê caixa (o profissional de saúde, na configuração padrão) recebe 404.
- `receivables(as_of)`: saldos em aberto por faixa de atraso (a vencer, 1–30, 31–60, 61–90, acima de 90 dias), calculados das contas desta app; cada faixa diz os vencimentos que cobre (`due_from`, `due_to`), que `charges(outstanding=True, start=, end=)` lista; o relatório de vencimentos do livro (`aging`) é o da contabilidade.
- As duas consultas são agregadas no banco: o número de consultas não cresce com o de contas.

### Páginas

Cancelar a conta, estornar um pagamento e anular um recibo pedem o motivo numa página de confirmação; desativar e reativar um item de preço também confirmam (#119, #212). "Estornar" fica na linha de cada pagamento registrado e faz o estorno num passo (#214): a confirmação diz a conta, o paciente, a forma, o valor e o recibo que será anulado com o mesmo motivo. "Cancelar a conta" só aparece numa conta sem pagamento, e a confirmação dela tem "Cancelar a conta" e "Voltar" (#214), nunca dois "Cancelar" de sentidos opostos. "Receber" de uma consulta confirma o item e o preço antes de criar a conta (#213). Fechar o caixa tem dois passos: o primeiro mostra a conferência por forma (esperado, informado e diferença do dinheiro e de cada outra forma), avisa quantas contas do caixa estão em aberto até hoje (com o link para elas) e repete a observação, com "Fechar o caixa" e "Voltar ao caixa"; o segundo fecha (#214). O recebimento em dinheiro tem "Valor entregue" (o script da app o mostra só no dinheiro); com ele, a mensagem diz o valor recebido, o entregue e o troco, e a linha do pagamento na conta repete "entregue, troco". Pagamento, movimento e fechamento recusados voltam com o que foi digitado e o erro no formulário (#120). O recibo impresso tem título, endereço da clínica e a linha de assinatura de quem recebeu (#118).

**Hora da clínica (#217).** Toda página do financeiro roda no relógio da clínica (`clinic_page` do `med_patients`: o fuso do consultório, senão o padrão da organização, senão o da instância), qualquer que seja o fuso da instância ou o de quem lê: "Caixa aberto desde", a abertura e o fechamento da sessão, a hora de cada pagamento, a data do recibo, o dia do resumo diário e o "hoje" dos filtros. Os instantes gravados e os DTOs da API continuam em UTC.

Do recebimento ao recibo (#132): "Receber e emitir recibo" leva direto à página do recibo emitido, cuja ação principal é "Imprimir recibo" (com "Voltar à conta" para um pagamento parcial). Parcelas e código de autorização são dos cartões: o script opcional da app (`static/med_finance/med_finance.js`) esconde e não envia esses campos nas outras formas; sem ele, todos aparecem e o serviço valida como sempre (parcelas só no crédito; sem parcelas informadas, uma). A nova conta escolhe "Item da tabela" ou "Descrição livre" (`segmented`, a escolha em `?mode=`) e aceita vários itens sem JavaScript: "Acrescentar item" devolve a página com uma linha a mais e o que foi digitado, sem criar nada; linhas em branco são ignoradas e ao menos uma é exigida. O caixa lista as contas dele em aberto até hoje (em aberto ou parcialmente pagas, vencimento hoje ou antes), com o link para a lista de contas com o mesmo filtro. A lista de contas filtra por situação (também "A receber", em aberto ou parcial) e por vencimento (de, até), no endereço; um filtro sem resultado diz isso e oferece "Limpar". Uma data inválida no endereço ou "Vencimento de" depois de "Vencimento até" aparece no campo do filtro, com status 400, nunca 404 (#159). As faixas dos recebíveis levam à lista de contas da faixa; o resumo do dia anda para o dia anterior e o seguinte e imprime sem a navegação.

"Receber" pela consulta (`collect`) é um POST com CSRF (#131): um GET responde 405 e não cria conta.

**Encaixes (#177).** A página da conta desenha o encaixe `med_finance.charge_panels` e a do recibo, `med_finance.receipt_panels` (tipo `panel`, sujeito `charge_id` e `receipt_id`), no fim da página, por `order` (os depreciados `register_charge_panel` e `register_receipt_panel` contribuem neles até a 0.5.0, #178); como as páginas exigem a leitura do caixa, o painel só aparece para quem lê o caixa, e uma contribuição que falha some sem derrubar a página. O recibo impresso não leva painel. Nomes, tipos e sujeitos em `docs/service-api.md`.

Em `/o/<org>/apps/med_finance/` (nomes `med_finance:<nome>`); toda leitura e escrita passa pelo `FinanceService`. Valores são digitados em reais com vírgula ("250,00"), convertidos para centavos por `skeleton.common.money.parse` (nunca `float`), e mostrados com o filtro `brl`. "1.500", "1.500,00", "1500" e "R$ 1.500,00" valem R$ 1.500,00: sem vírgula, pontos que agrupam milhares são milhar, e qualquer outro ponto é a vírgula decimal ("1.50" vale R$ 1,50). Mais de duas casas é recusado com o formato ("como 1.250,00"). Pagamento e suprimento ou sangria recusam zero ("Informe um valor maior que zero."); todo valor vai até R$ 1.000.000.000,00, o teto do serviço. Item, preço e abertura do caixa aceitam zero, como o serviço (#154). Nenhuma mensagem da tela fala em centavos; a do serviço só fala quando a API recebe um valor que não é inteiro.

| Nome | Página |
|---|---|
| `desk` | Caixa do dia: abrir com o fundo de troco, o "Fundo de troco" (a abertura; o dinheiro na gaveta agora é o "Dinheiro esperado"), totais por forma de pagamento, suprimento e sangria, fechar com o dinheiro contado e o informado de Pix, cartão de débito e de crédito (#214), contas em aberto até hoje. Os formulários de abrir, movimentar e fechar só aparecem para quem altera o caixa (`DeskInfo.writable`); quem só lê lê que isso é de quem recebe no caixa, a Recepção e o Financeiro na configuração padrão (#196) |
| `session_close` | Só POST, em dois passos (#119): a conferência por forma, o aviso das contas em aberto e a observação (#214), e o fechamento. Quem só lê o caixa recebe 404 nos dois passos, e nada fecha; a sessão já fechada volta à página dela com "Este caixa já foi fechado. Nada foi alterado." |
| `session` | Relatório da sessão (imprimível): abertura, quem abriu e quem fechou (#196), formas de pagamento, movimentos, contado e diferença, e a "Conferência do fechamento" por forma (#214) |
| `charges`, `charge_new`, `charge` | Contas com filtro de situação (e "A receber") e vencimento; nova conta (busca de paciente por POST, sem o termo na URL, #147; item da tabela ou descrição livre, vários itens, pagador); a conta com itens, pagamentos, recibos, receber, estornar, confirmar e cancelar. Com o caixa da conta fechado, a conta não mostra o formulário de recebimento: diz "O caixa está fechado." e, para quem escreve no caixa, oferece "Abrir o caixa" com o fundo de troco, que abre o caixa da conta e volta a ela (#148; o retorno é só o `sysid` da conta, lido pelo serviço) |
| `collect` | Entrada pela consulta ("Receber" e "Gerar a conta", só POST), em dois passos (#213): a confirmação com o item e o preço, e a conta ligada à consulta com "Conta criada."; a consulta com conta vai direto a ela |
| `receipt`, `receipt_print` | Recibo com o valor por extenso, os dados da clínica, do pagador e do atendimento, as parcelas e o saldo de um pagamento parcial (#215), o resumo do selo, o aviso fiscal e "ANULADO" quando for o caso; imprimir (a ação principal; a reimpressão sai "2ª via"); anular |
| `receipts` | Recibos (#215): os mais novos e a busca por número, paciente e período, por POST |
| `prices` | Tabela de preços: itens com o valor de hoje e o reajuste agendado, incluir (o exemplo do código é o de cobrança, `consulta`), "Alterar preço", desativar e reativar; as ações só para quem altera a tabela |
| `price` | Um item (#212): o histórico de preços (vale hoje, agendado, anterior) e, para quem altera a tabela, "Alterar preço" com o valor novo e "Vale a partir de" (hoje, por padrão); o item inativo oferece "Reativar". Quem só lê a tabela lê o histórico, sem as ações, e recebe 404 no envio |
| `price_deactivate`, `price_reactivate` | Desativar e reativar um item, com confirmação; quem só lê a tabela recebe 404 |
| `daily`, `receivables` | Resumo do dia (dia anterior e seguinte, imprimível; "Recebido (bruto)", "Estornado" e "Líquido" e as contas canceladas à parte, #216) e contas a receber por atraso (cada faixa leva às contas dela) |
| `receipts_report`, `receipts_report_csv` | Recebimentos por período (#216): "De" e "Até" no endereço (só datas, nada do paciente; este mês sem período), os atalhos "Este mês" e "Mês passado", bruto, estornado e líquido, as quebras por forma, profissional e tipo de atendimento, as contas emitidas e as canceladas, e os pagamentos do período (data, conta, forma, situação, profissional, tipo, valor; imprimível). "Exportar CSV" baixa as mesmas linhas e totais, separados por ponto e vírgula, com vírgula decimal e UTF-8 com BOM, sem nome nem CPF do paciente (o código da conta identifica a linha), com o nome de arquivo `recebimentos-<início>-a-<fim>.csv`; uma célula que começaria uma fórmula vai com apóstrofo. Período inválido: o erro no campo e status 400, também no CSV |
| `patient_section` | Aba "Financeiro" do paciente: contas e saldo |
| `setup` | Configuração inicial (administradores), só enquanto não há caixa: com o caixa criado, o `GET` leva a `desks`, e o envio repetido é recusado (`Conflict("already_set_up")`), sem segundo caixa (#219). Enviada, volta à lista "Configuração da clínica" com o próximo passo, ou ao caixa quando era o último |
| `desks` | Os caixas e as tabelas de preços que existem (#219): quem recebe e quem só consulta cada caixa (pelas concessões do registro, com o nome do grupo ou da pessoa), a tabela que ele usa, quem altera os preços e "Renomear" (`rename_desk`, com CAS); só quem tem `access.manage` (`managed_desks`), os outros recebem 404; sem caixa, leva a `setup` |
| `screen_desks`, `screen_prices` | Entradas dos cartões "Caixa e livro contábil" e "Tabela de preços" em Configurações → Apps (#182): o núcleo exige `apps.manage` e as rotas só redirecionam para `desks` (#219) e `prices`, que continuam com a autorização delas (só `GET`) |

**Formulários e leitura (#162).** A configuração e o pagador da conta nova têm seções com título; os formulários de cartão (abrir, movimentar e fechar o caixa, receber, item de preço, linhas da conta) têm um grupo sem título na grade de 12 colunas, porque o cartão já os nomeia. A conta lê o pagador e o CPF ou CNPJ dele na seção Pagador, com "—" no vazio; cada pagamento com cartão mostra o código de autorização. A sessão de caixa lê a abertura e o fechamento nos campos dos formulários e mantém o resumo de valores embaixo.

### API REST

Em `/api/v1/o/<org>/apps/med_finance/`, valores em centavos:

| Método e caminho | O que faz | Token |
|---|---|---|
| `GET price-items/?q=` | Itens ativos da tabela padrão | `finance:read` |
| `GET charges/?patient=&status=&cursor=&page_size=` | Contas (`ChargeInfo`) | `finance:read` |
| `POST charges/` | Cria (e confirma, salvo `confirm: false`) uma conta; exige `Idempotency-Key`; campos `patient`, `items` (`code`, `description`, `quantity`, `unit_amount`, `discount_amount`), `payer_name`, `payer_document`, `note` | `finance:write` |
| `GET charges/<id>/` | A conta com os itens, com `ETag` | `finance:read` |
| `GET charges/<id>/payments/`, `POST charges/<id>/payments/` | Pagamentos; receber exige `Idempotency-Key` e `If-Match` com a revisão da conta (`method`, `amount`, `installments`, `authorization_code`) | `finance:read`; `finance:write` |
| `GET receipts/<id>/` | O recibo | `finance:read` |

Toda rota aceita a sessão do navegador e o token de um cliente fora dele (o access token OIDC de um cliente nativo, como o Medvita Desktop, ou um token `skt_`) nos métodos da coluna "Token", com as mesmas respostas, filtros, `ETag`, `If-Match` e `Idempotency-Key` da sessão. O escopo só restringe: o serviço autoriza o papel da pessoa como para a sessão, e um token com o escopo continua sem ver o que o papel não alcança. O token amplo (`openid profile email`) leva todos os escopos; um cliente que o operador limitou (`native_client register --scope`) precisa do escopo da coluna e do escopo de tabela do contêiner que o serviço autoriza (`med_finance.pricelist:read` e `med_finance.cashdesk:read`, e as ações de escrita do caixa para cobrar e receber). Sem o escopo, a resposta é 403 `permission_denied` ("O token não tem o escopo exigido."); método fora da coluna é 403 `token_not_allowed`. Cada operação aparece no `/api/v1/openapi.json` só para quem pode chamá-la.

Campo fora da lista é 400; conta ou recibo sem acesso ou de outra organização é 404.

## Acceptance

- O `setup` prepara o livro com as chaves do financeiro vinculadas, é idempotente pela chave e só o administrador o faz; com o livro desativado, nada é criado.
- A recepção consulta preços e não os altera; a organização B não vê os preços da A.
- A Consulta passa de R$ 350,00 para R$ 380,00 a partir de hoje: a conta criada ontem continua R$ 350,00 e a nova sai R$ 380,00; um reajuste futuro só vale a partir da data; vigência anterior à última é recusada.
- Um item desativado é reativado e volta a entrar em contas novas; incluir o código de outro item diz "Já existe um item com o código consulta." e não grava.
- Valor negativo, fracionário ou em texto é recusado.
- Abrir, suprir, sangrar e fechar conferem o esperado e a diferença; cada movimento tem um lançamento no livro.
- O relatório de recebimentos de um mês bate com a soma dos resumos dos dias, cada quebra soma o líquido, a cancelada fica à parte, o CSV traz as mesmas linhas e totais sem nome nem CPF do paciente, e o período invertido ou acima de 366 dias é recusado; quem não lê o caixa não o abre.
- O fechamento confere cada forma recebida (esperado, informado e diferença), avisa as contas em aberto e repete a observação; R$ 400,00 entregues em dinheiro numa conta de R$ 350,00 registram R$ 350,00 com troco de R$ 50,00, e troco fora do dinheiro é recusado; "Estornar" anula o recibo e estorna num passo, e sem motivo nada muda; a conta cancelada diz quando, quem e por quê.
- O título da conta confirmada não leva nome nem documento do pagador; a mesma origem devolve a mesma conta.
- Pagamento parcial e depois o restante quitam a conta e o título; o estorno reabre os dois.
- Recibos emitidos têm números consecutivos no ano; a anulação mantém o recibo e o número.
- O recibo de conta ligada a consulta traz profissional, conselho e data do atendimento; traz CNPJ ou CPF e endereço da clínica e o CPF formatado do pagador; mostra parcelas e pagamento parcial; a reimpressão sai "2ª via" com a data; mudar o endereço da clínica não muda recibo emitido.
- A busca de contas acha pelo código do paciente e pelo número; a de recibos, pelo número; o termo não vai para o endereço.
- A mesma consulta particular gera uma conta só; convênio não gera conta; a conta recente veta anonimizar o paciente.
- "Receber" pede confirmação, cria a conta ligada à consulta e diz "Conta criada."; a conta mostra a consulta de origem, a data e o profissional; a segunda conta viva da mesma consulta é recusada citando a primeira.
- O Financeiro lê a agenda, não marca, remarca nem cancela, e vê os atendimentos realizados sem conta (sem canceladas, faltas, convênio nem outra organização); "Gerar a conta" cria a conta ligada.
- Pelas páginas, a recepção abre o caixa, cria a conta, recebe em dois meios, imprime o recibo, faz sangria e fecha o caixa com diferença.
- Um pagamento Pix de paciente com CPF devolve emitente, profissional, pagador, beneficiário e descrição por `fiscal_data`; com o caixa do profissional, o emitente é o CPF do profissional; quem não lê o caixa e a organização B recebem `NotFound`; o estorno aparece marcado; o payload dos eventos não ganha dado.
