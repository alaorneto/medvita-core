# Conformidade

> Este documento não é parecer jurídico. Confira o texto oficial antes de afirmar conformidade.

O que o produto faz e o que não faz em relação às normas que se aplicam a um consultório. Cada epic atualiza a seção do que entregou.

## Normas de referência

| Norma | Assunto |
|---|---|
| Resolução CFM 2.299/2021 | Prontuário eletrônico e responsabilidade técnica da plataforma |
| Resolução CFM 2.314/2022 | Telemedicina |
| Lei 13.787/2018 | Digitalização e guarda do prontuário (20 anos a partir do último registro) |
| Lei 13.709/2018 (LGPD) | Tratamento de dados pessoais e de dados pessoais sensíveis (saúde) |
| RDC Anvisa 1.000/2025 | Receituário e controle especial |
| Padrão TISS (ANS) | Troca de informações com operadoras |

## Dados pessoais e de saúde

| Classe | Onde se declara | Efeito | Exemplos |
|---|---|---|---|
| Dado pessoal | `TableSpec.personal_fields` | Legível pela API; `[REDACTED]` na auditoria | nome, CPF, RG, CNS, telefone, email, endereço, nome da mãe, nome de quem ficou fora de uma importação (até 30 dias) |
| Dado sensível (saúde) | `TableSpec.sensitive_fields` | `[REDACTED]` na auditoria; fora de eventos e de DTOs, salvo método que documente | conteúdo das seções da evolução, texto de documento clínico, alergia, medicamento, CID, observações da consulta, recado e motivo da dispensa do pedido de retorno (#203), marca de prioridade na fila, descrição de um item consumido no atendimento |

- Payload de evento, snapshot de notificação e título de evento da agenda nunca levam dado pessoal nem de saúde: levam `sysid`, código comercial e situação.
- **Aviso de chegada (#208).** A notificação que a chegada manda ao profissional da agenda diz o código da consulta, a hora e a situação ("Paciente chegou: consulta A0000002 das 08:00"); não leva nome do paciente, observação nem a marca de prioridade, nem no texto nem no payload. O link é o endereço da consulta (organização e `sysid`), reautorizado pelo núcleo a cada clique: quem deixou de ler a agenda cai na página de conteúdo indisponível. `med_scheduling/tests/test_attendance.py` confere.
- **Aviso de exame (#464).** Quando os resultados de um pedido são confirmados, quem pediu recebe "Resultado de exame disponível", com o código do conjunto de resultados e um link; não leva nome do paciente, exame, valor nem se há algo fora da faixa. Quem confirma os resultados do próprio pedido não recebe. O link é reautorizado a cada clique pela leitura do arquivo clínico. "Visto" (`LabResultSeen`) guarda só quem viu, quando e qual conjunto. `med_records/tests/test_exams_new.py` confere.
- **Calendário externo.** O que sai da suíte para o aplicativo de calendário de uma pessoa (o arquivo `.ics` baixado e o link de assinatura emitidos pela agenda médica sobre o `CalendarService` do núcleo, #245) é só o que a agenda projeta: o tipo e o código da consulta, a contagem de pacientes de um período de ordem de chegada e "Bloqueio". Esses títulos saem para o dono da agenda e para quem marcou; os outros leitores recebem "Ocupado". Nome, documento, telefone, observação e prioridade do paciente não saem para ninguém. O link é pessoal, emitido só por POST com CSRF, exibido uma vez com `Cache-Control: no-store`, vale um ano, é revogado em Tokens de API e para de responder quando a pessoa deixa de ler a agenda; o núcleo guarda só o resumo do token e a app nunca o guarda nem o registra em log (o proxy da instalação tira o caminho do feed dos logs, como pede o guia de implantação do núcleo). O código da consulta num aparelho pessoal só identifica o paciente para quem já lê a agenda.
- **Itens consumidos e dados fiscais.** O evento `items_consumed` leva a referência opaca do item que a app dona escolheu, nunca a descrição (uma vacina diria por que o paciente veio) nem o paciente. Nome e CPF do pagador, do paciente e do profissional para um documento fiscal saem só pelo serviço do financeiro (`fiscal_data`), para quem lê o caixa, nunca em evento.
- **Portal do paciente.** A pessoa externa vê só as agendas publicadas, os nomes dos profissionais e os horários livres, e marca só para os pacientes que a app do portal ligou a ela. A auditoria e o evento `appointment_booked` registram a pessoa como ator, com `source="http:portal"`.
- A marca de prioridade legal da fila (Lei 10.048) permite inferir idade, gestação ou deficiência: é dado sensível, guardada sem o motivo, e sai só na fila e no detalhe da consulta, para quem lê a agenda.
- Nada é apagado fisicamente. Paciente com prontuário não é excluído nem anonimizado antes do fim da guarda; a regra é implementada por guardas de retenção registradas pelas apps.
- A leitura de prontuário é registrada numa trilha própria do `med_records`, que recebe também a de conteúdo clínico dos add-ons ([abaixo](#trilha-de-leitura-do-prontuário)): a auditoria do núcleo só cobre escrita.
- **Contribuições de outras apps nas telas.** Os encaixes de interface (cabeçalho e abas do paciente, faixa clínica, painéis, ações) passam a uma contribuição só o `sysid` do sujeito, e os links dela levam só a organização e esse `sysid`. O que ela mostra é autorizado pelo serviço da app que contribui, nunca pela tela dona; uma contribuição de conteúdo clínico grava a leitura na trilha ([pontos de extensão](extension-points.md#encaixes-de-interface)).
- **Computador compartilhado do balcão.** Os campos de dado pessoal (nome, CPF, CNS, telefone, email, endereço) e as buscas de paciente levam `autocomplete="off"`, para o navegador não guardar no histórico de formulário o que foi digitado de um paciente e oferecer ao próximo; os números abrem o teclado numérico (`inputmode`) e os telefones são `type="tel"` (#120). A regra vale também para o convênio (carteirinha, titular), o pagador da conta e todo campo de texto do prontuário: alergia, medicamento, adendo, documento, modelo e os campos das seções do atendimento (#153). `tests/test_form_attributes.py` lista esses formulários e reprova campo visível sem `autocomplete="off"`; um formulário novo com dado pessoal ou clínico entra na lista na mesma mudança. As buscas de paciente das páginas (marcação, lista de espera, nova conta, lista de pacientes e entrada do prontuário) vão por POST: o termo digitado (nome, CPF ou telefone) nunca entra na URL, no histórico do navegador, no log do servidor nem no `Referer` (#133, #147). A página responde com o resultado; com busca, a página seguinte da lista de pacientes reenvia o termo num formulário. Um `q` na URL é ignorado, e `tests/test_ui_conventions.py` reprova formulário com `name="q"` que não seja POST. Fica de fora a API REST de pacientes (`GET …?q=`), que é para integrações: os logs do proxy devem descartar a query string dela.
- **Busca global, sinais de contexto e acessos recentes (#315, #390, #392, #393, #394).** A caixa de busca do cabeçalho do núcleo envia o termo por POST, como as buscas de paciente das páginas: ele não entra na URL, no histórico, no log do servidor nem no `Referer`, e o núcleo descarta o resultado cujo endereço repita o termo. Cada app procura e anota pelo próprio serviço, com a autorização das telas; resultado e pílula mostram só situação, horário no relógio da clínica, nome e código (do paciente, no máximo o fim do telefone e o responsável que casaram), nunca conteúdo clínico (`sensitive_fields`), tipo ou motivo da consulta, nem valor em dinheiro, e nada do texto das pílulas vai para log ou evento. O grupo Prontuários, a resolução de prontuário recente e o sinal de atendimento em aberto do próprio autor (`med_records.own_encounter`) dizem só que há prontuário ou rascunho do próprio ator num arquivo lido clinicamente, sem ler conteúdo clínico e sem gravar na trilha de leitura (`AccessLog`): a leitura é registrada quando a pessoa abre a página. Os acessos recentes (#392) guardam na tabela do núcleo só `(organização, pessoa, conceito, ref, horário)` — nenhum nome, código, detalhe nem URL — são privados da pessoa (nem o administrador vê os de outro membro) e **não** substituem nem alteram a auditoria ou a trilha de leitura do prontuário: limpar os recentes apenas marca `cleared_at` e deixa auditoria e `AccessLog` intactos. Paciente anonimizado ou excluído e registro cuja leitura foi revogada somem dos recentes na hora da resolução pelo serviço da app.
- **Dados mostrados de novo (#162).** A leitura passou a mostrar dados que já eram coletados e ficavam escondidos: o CPF e as observações do responsável, o registro ANS e o titular do convênio, a forma de coleta, a versão e a observação do consentimento, a observação do medicamento, o tipo de atendimento pedido na lista de espera e o código de autorização do pagamento com cartão. Cada um aparece só na tela que já lia o registro, com a mesma autorização; nenhum vai para URL, título de página, evento ou log.
- **Anonimização vetada.** A página Cadastro › Privacidade consulta as guardas de retenção antes da tentativa (`PatientService.anonymization_holds`) e, havendo veto, mostra o motivo e até quando ele vale no lugar de "Anonimizar cadastro" (#461); `anonymize` consulta de novo ao gravar (#134).
- **Ações irreversíveis.** Cancelar, marcar falta, assinar, emitir, anular, estornar, fechar o caixa, revogar e remover passam por uma página de confirmação com o alvo e a consequência, com a mesma autorização da ação: quem não alcança o alvo recebe o mesmo 404 no GET e no POST (#119).

## O que o produto cobre

### Consentimento

O tratamento de dados para a assistência à saúde em si tem base legal própria (tutela da saúde) e não depende de consentimento. O `med_patients` registra consentimento para finalidades adicionais, declaradas em código pelas apps (por exemplo `med_patients.contact`, contato por telefone, mensagem e email): quem coletou, como (presencial, papel, digital, verbal), a versão do termo e o termo digitalizado anexo. Revogar guarda a linha com a hora; conceder de novo cria outra linha, então o histórico de cada finalidade é completo.

O próprio paciente concede ou revoga pelo link de uma mensagem (#300): a forma de coleta fica "pelo paciente, por link", que a equipe não pode escolher, e a revogação vale já para o aviso seguinte, porque todo aviso pergunta antes ao `contact_for` se pode sair (consentimento vivo, tratamento não restrito, paciente vivo e não anonimizado, responsável legal do menor). O aviso nunca leva o nome de um tipo de atendimento marcado como discreto.

### Direitos do titular

O `med_patients` gera o relatório dos dados de um paciente (cadastro, responsáveis, convênios, consentimentos e as seções que as outras apps declaram), restringe o tratamento e anonimiza o cadastro quando nenhuma guarda de retenção veta. Limites:

- A geração do relatório não altera dado e por isso não entra na auditoria do núcleo: fica só no log estruturado da aplicação, com os identificadores do paciente e de quem gerou.
- O relatório automático não traz o conteúdo clínico integral: a cópia do prontuário é entregue pelo profissional, pela impressão dos registros.
- A anonimização é irreversível e só acontece fora dos prazos de guarda declarados pelas apps.
- O relatório de uma importação guarda o nome de quem ficou de fora, para a clínica saber quem cadastrar ([#463](https://github.com/alaorneto/medvita-core/issues/463)). Só quem lê o cadastro o abre, o nome sai redigido na auditoria e a anonimização de um paciente tira o nome dele dos relatórios. Trinta dias depois do fim da importação, o job diário `med_patients.import_forget_names` tira todos os nomes do relatório; a linha e o motivo ficam, e a página diz que os nomes foram apagados. Uma importação conferida e nunca aplicada conta da última mudança. O job só alcança o relatório: o arquivo enviado segue a retenção de anexos do núcleo, e roda só nas organizações com a app ligada.

### Prontuário assinado

O atendimento assinado é selado: o banco recusa qualquer mudança nele e nas suas seções, e a correção é um adendo também selado. O resumo SHA-256 do selo e a data e o autor da assinatura aparecem no registro. Isso garante integridade e autoria dentro do sistema, **não** a assinatura digital com certificado ICP-Brasil que o CFM exige para dispensar o papel (ver abaixo).

### Quem lê o prontuário

Conferido em #218: o papel de administrador da organização do núcleo lê todo registro, e o arquivo clínico da clínica nasce com o dono em quem o configurou; por isso a administradora, fora dos grupos clínicos, via "Arquivos clínicos que você lê" e lia, de fato, o conteúdo dos prontuários. Agora o prontuário só se abre por concessão (à pessoa, a um grupo ou a um papel; num arquivo pessoal, também ao profissional dono), e nem o papel de administrador nem a posse do arquivo da clínica abrem o conteúdo ([modelo de acesso](access-model.md#consequências)). O administrador gere quem lê; se precisar ler, concede a si mesmo, e a concessão fica na auditoria. Conferido por `tests/test_isolation_matrix.py`.

Limite conhecido: as rotas genéricas de anexo do núcleo (`/o/<org>/tables/<tabela>/<registro>/attachments/<anexo>/download/`) autorizam pelo registro com a regra do núcleo, que deixa o administrador da organização ler. Quem conhece os identificadores do prontuário ou do atendimento e do anexo baixa o arquivo por essa URL; as páginas do prontuário não os mostram a quem não lê. Fechar essa rota pede um recurso do núcleo (uma tabela que o papel de administrador não lê sem concessão).

### Trilha de leitura do prontuário

Toda leitura de conteúdo clínico pelo sistema é registrada (quem, o quê, quando), com uma linha por pessoa e alvo a cada 5 minutos; só o dono do arquivo clínico ou o administrador a consulta, e o administrador só quando lê o arquivo por concessão (#218). O profissional que atendeu não lê a trilha do paciente por isso: quem quer ver a dos próprios pacientes trabalha num arquivo `personal`, de que é dono, ou recebe a gestão de acesso do arquivo, e o link da trilha só aparece a quem a lê (decisão em `med_records/docs/adr.md`, ADR-007, #202). A trilha cobre também os add-ons: uma app com conteúdo clínico próprio (avaliação nutricional, plano alimentar) grava a leitura dele na mesma trilha por `RecordsService().record_read`, autorizada pela leitura do prontuário e só para a própria app, e a linha diz qual app e qual tabela foram lidas, sem o conteúdo. O registro depende de a app chamar o método depois de autorizar a leitura: é contrato de toda app que lê conteúdo clínico ([como o add-on grava](extension-points.md#leitura-clínica-na-trilha-do-prontuário)). A linha não é alterada nem excluída, nem logicamente. Limites: leituras feitas fora do sistema (cópia impressa, acesso direto ao banco por quem administra a infraestrutura) não entram na trilha, e a cópia integral do prontuário para o titular é entregue pelo profissional, não pelo relatório automático.

### Recibos

Os recibos do financeiro são numerados por ano sem lacunas, selados na emissão e anulados por registro, nunca editados. Eles comprovam o pagamento ao paciente, mas **não** substituem documento fiscal: NFS-e e o Receita Saúde ficam fora do plano base.

## O que o produto não cobre

Estes itens ficam fora do Medvita Core. Os que a linha de produto oferece estão no **Medvita Business** (`PRODUCT.md`), que se encaixa nas quatro apps pelos pontos de extensão (`docs/extension-points.md`):

- Assinatura digital ICP-Brasil nem nível de garantia NGS2 do prontuário: os registros definitivos são selados (imutáveis, com resumo SHA-256) e trazem o aviso de ausência de assinatura digital.
- Receita de medicamentos sujeitos a controle especial (SNCR).
- Faturamento TISS, NFS-e e o Receita Saúde.
- Telemedicina.

## Pendências do negócio

- Confirmar com o contador o prazo de guarda dos registros financeiros (o produto veta anonimizar o paciente com conta dos últimos 5 anos).


Fora do software, a resolver pelo responsável:

1. Responsável técnico médico da plataforma e inscrição no CRM (Resolução CFM 2.299/2021).
2. Texto jurídico definitivo da licença proprietária.
3. Prazo de guarda fiscal de contas e recibos, a confirmar com o contador.
