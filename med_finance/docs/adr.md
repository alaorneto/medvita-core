# Financeiro: decisões

## Context

O consultório recebe no balcão (dinheiro, Pix, cartão) e precisa de recibo e de fechamento de caixa; a contabilidade (títulos, baixas, relatórios) já existe no livro contábil do núcleo. Quem recebe não deve precisar gerir o livro.

## Decision

- **ADR-001, frente de caixa sobre o livro.** A app guarda o que é do balcão (preços, contas, pagamentos, sessões, recibos) e lança no livro: a conta confirmada vira título a receber, o pagamento vira baixa, suprimento e sangria viram lançamentos de regra. O livro é a fonte da contabilidade; a app nunca escreve nas tabelas dele.
- **ADR-002, autorização pela origem, sem espelho de acesso.** O livro autoriza títulos, baixas e lançamentos de regra pelo registro de origem desta app, então o acesso ao caixa basta para receber. As contas do livro de cada forma de pagamento ficam no caixa, resolvidas no `setup` por quem gere o livro. Mudar o vínculo de uma chave no livro depois exige refazer essa resolução.
- **ADR-003, recibo selado e anulação por registro.** O recibo é selado na emissão e nunca muda; anular é gravar um `ReceiptVoid`, nunca editar nem excluir. As referências (conta e pagamento) ficam fora de `seal_fields`, porque são imutáveis desde a criação, e o resumo as cobre pelo `extra`.
- **ADR-004, fecha o caixa quem altera o caixa (#196).** A regra antiga deixava fechar só quem abriu a sessão ou quem gere o acesso do caixa; no teste de uso o Financeiro conferiu o caixa aberto pela Recepção e não conseguiu fechá-lo. Conferir e fechar é parte do trabalho de quem recebe e de quem confere, então a alteração no `CashDesk` basta, sem papel novo; o fechamento grava quem fechou (`closed_by`), que pode não ser quem abriu (`opened_by`), e a auditoria guarda o ator. Quem só lê o caixa continua sem fechar. Alternativa descartada: manter a regra e só esconder o bloco, que deixava o Financeiro sem fechar o caixa do dia.
- **ADR-005, um recibo por pagamento (#215).** No teste de uso, quem pagou uma conta em duas formas recebeu dois recibos, e se pediu um recibo da conta. O recibo continua sendo de um pagamento: é ele que tem forma, valor, parcelas, sessão de caixa e baixa no livro, e é ele que se anula para estornar (ADR-003); um recibo da conta teria de ser reemitido a cada pagamento e anulado inteiro para estornar uma parte. O que faltava ao paciente vai no próprio recibo: num pagamento parcial, a conta, o total e o saldo que fica. Alternativa descartada: um recibo da conta emitido na quitação, que deixa sem recibo quem paga uma parte e vai embora.

## Consequences

- Quem altera o caixa recebe e emite recibo sem ler o livro; quem lê o livro vê os títulos e baixas.
- Toda coluna nova revisa `read_fields`, `personal_fields`, `sensitive_fields` e a migration de infraestrutura.
