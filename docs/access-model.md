# Modelo de acesso

**Regra única:** cada app tem um ou dois contêineres (`SecuredRecord` com `expose_api=True`), e toda outra tabela é **derivada** de um contêiner (`OrganizationRecord`, `expose_api=False`, `TableSpec(access_parent="<fk>")`). Ler um filho exige `read` no contêiner; criar, alterar, excluir ou restaurar um filho exige `update` no contêiner. O acesso ao contêiner é o de qualquer `SecuredRecord`: dono, administrador da organização ou concessão por registro a grupo, papel ou pessoa. A permissão de tabela que vale para um filho é a da tabela do contêiner.

| App | Contêiner | O que representa | Quem costuma receber `read` | Quem costuma receber `update` |
|---|---|---|---|---|
| `med_patients` | `PatientRegistry` | O cadastro de pacientes da clínica | todos os grupos | Recepção, Profissionais |
| `med_scheduling` | `Practice` | O consultório: estabelecimento, profissionais, salas, tipos de atendimento, lista de espera | todos os grupos | administrador e o grupo de gestão (em geral a Recepção, que cuida da lista de espera) |
| `med_scheduling` | `Schedule` | A agenda de um profissional, sala ou equipamento: grade (com os tipos de cada período), bloqueios, tipos atendidos e consultas | Recepção, Profissionais, Financeiro, Administrador da clínica | Recepção, o próprio profissional (dono) |
| `med_records` | `Archive` | Um arquivo clínico: da clínica inteira ou de um profissional | Profissionais do arquivo | Profissionais do arquivo |
| `med_finance` | `CashDesk` | Um caixa (ponto de recebimento) | Recepção, Financeiro | Recepção, Financeiro |
| `med_finance` | `PriceList` | Uma tabela de preços | Recepção, Financeiro, Profissionais | Financeiro |
| `med_finance` | `PayableWallet` | As contas a pagar da clínica: fornecedores, contas, pagamentos e recorrentes (#230) | Financeiro | Financeiro |

## Consequências

- "A recepção agenda, mas não lê evolução" sai sozinho: a Recepção não recebe concessão em nenhum `Archive`.
- Um consultório com dois médicos que não compartilham prontuário usa dois `Archive`, cada um com a própria concessão. Uma clínica com prontuário único usa um.
- O cadastro dos tipos de atendimento é do consultório (`Practice`); quais tipos uma agenda atende, e com que duração, é da agenda (`Schedule`): o médico dono escolhe os da própria agenda sem poder mudar o cadastro.
- Uma tabela pode ser derivada de outra derivada, até o limite de saltos do núcleo: os tipos de um período da grade (`AvailabilityRuleType`) chegam à agenda pelo período. O elo do meio precisa estar vivo; por isso quem exclui o período exclui antes os filhos dele, e quem lê os filhos de vários períodos lê em lote.
- Regras além do contêiner ficam no serviço da app e só restringem: só o autor altera o rascunho de uma evolução; só o autor substitui um documento emitido, ou quem gere o acesso do arquivo e escreve nele (#218). O caixa não tem regra além do contêiner (#196): quem altera o `CashDesk` (Recepção e Financeiro, na configuração padrão) abre, movimenta e fecha a sessão, aberta por quem for; quem só lê o caixa não vê esses formulários, lê na página quem os usa e tem o envio recusado.
- Todo queryset de serviço começa em `authorized_queryset(Modelo, user=actor, action=...)`.
- Operações de privacidade (relatório do titular, restrição de tratamento, anonimização) exigem `manage_access` no `PatientRegistry`: permissão de tabela mais dono ou administrador.
- **Leitura clínica (#218).** O conteúdo do prontuário (`PatientChart` e toda tabela derivada dele) só se abre por concessão: num arquivo da clínica (`shared`), concessão de registro à pessoa, a um grupo ou a um papel dela; num arquivo `personal`, também ao dono, o profissional. O núcleo deixa o papel `organization_admin` ler todo registro, e o arquivo da clínica nasce com o dono em quem rodou o `setup`; nenhum dos dois abre o conteúdo clínico (`med_records.common.clinical_archive_ids`, aplicado por `common.authorized` em toda consulta do prontuário). O administrador continua gerindo o arquivo (concessões, nome, catálogo de exames e modelos, que são configuração do arquivo) e, para ler, concede a si mesmo, o que fica na auditoria do núcleo. O relatório do titular lista data, código e profissional dos registros pela regra do contêiner, sem conteúdo clínico, para sair completo quando o administrador o gera.
- A trilha de leitura de um prontuário exige, além da leitura do `Archive`, ser o dono dele (o profissional de um arquivo `personal`) ou ter `manage_access` nele (administrador). Quem lê ou escreve o arquivo, mesmo tendo atendido o paciente, não a lê; o serviço diz isso à tela (`ChartInfo.can_read_access_log`), que só mostra o link a quem a lê (#202).
- Configuração inicial (`setup` de cada app) exige a capacidade `access.manage`, porque cria contêiner e concede acesso a grupos.
- Cada `setup` dá ao papel `member` a permissão de tabela do contêiner (`AccessService.grant_member_table_access`): quem decide o acesso real são as concessões por registro.
- A página de confirmação de uma ação irreversível (`skeleton.web.confirm.confirmation_step`, #119) acha o alvo pelo mesmo serviço e com o mesmo ator da ação: não abre leitura nova, e o alvo que a pessoa não alcança responde o mesmo 404 no GET da confirmação e no POST.

## Acesso em espelho

A agenda anda com uma tabela de outra app e o acesso das duas tem de coincidir:

| Contêiner | Espelho | Quem iguala |
|---|---|---|
| `Schedule` | o calendário dele no `skeleton_calendar` | `SchedulingService.set_schedule_access` |

Mudar o acesso de um lado só, pela tela genérica de acesso do núcleo, quebra a projeção (consultas que não aparecem no calendário). Use sempre o método da app. Na tela, é a aba "Acesso" da página da agenda (#195), só para quem tem `access.manage`, que chama esse método com a revisão da agenda como CAS.

A agenda nasce com os grupos dos perfis da suíte: o formulário "Nova agenda" os traz marcados (Recepção marca; Médico, Profissional de saúde, Financeiro e Administrador da clínica só consultam), e a agenda criada junto com o profissional, na Configuração da agenda, recebe os mesmos grupos, da mesma lista. O profissional dono sempre marca. As agendas criadas antes da 0.5.0 sem grupos continuam assim até alguém usar a aba "Acesso".

O calendário de uma agenda é **gerenciado** pela agenda médica: o núcleo guarda a app de origem e o caminho da agenda, e o serviço de calendário do núcleo recusa renomear, compartilhar ou excluir esse calendário (`managed_calendar`), deixando a gestão para a agenda médica. `create_schedule` cria o calendário já marcado; as agendas criadas antes do marcador são marcadas por `SchedulingService.claim_schedule_calendars`, passo idempotente de quem tem `access.manage`. O `skeleton_calendar` é biblioteca sem páginas de membro: o download `.ics` e a emissão do link de assinatura acontecem nas páginas da agenda médica (`calendar-ics` e `calendar-subscribe`), sobre `CalendarService.export_calendar` e `CalendarService.issue_calendar_link`.

O link de assinatura de um calendário é emitido pelo serviço do núcleo e segue o mesmo acesso: é um por pessoa e calendário, e a autorização é relida a cada pedido do feed. Quem sai da agenda por `set_schedule_access` deixa de receber os eventos pelo link no pedido seguinte, sem revogar nada à mão; se voltar a ler, o link volta a responder.

A carteira de contas a pagar (`PayableWallet`) segue a mesma regra: o livro autoriza o título a pagar e a baixa pela conta a pagar desta app, e a carteira guarda as contas do livro de onde se paga (banco e cartão de crédito da clínica). Pagar em dinheiro do caixa exige a alteração na carteira e no caixa (ADR-006 do financeiro).

O caixa (`CashDesk`) **não** tem espelho: o livro contábil autoriza títulos, baixas e lançamentos de regra pelo registro de origem do financeiro (a conta, o pagamento, o movimento), e o caixa guarda as contas do livro de cada forma de pagamento, resolvidas no `setup` (ADR-002 do financeiro). A seção **Contabilidade** do financeiro (`med_finance`, #246) exige leitura de um caixa e leitura do livro padrão dele no `skeleton_ledger` (concedida em **Configurações → Apps → Livro contábil**): quem não lê o livro não vê a seção e recebe 404 nas rotas.

A matriz "quem lê o quê" do exemplo abaixo é conferida por `tests/test_isolation_matrix.py`, com as pessoas só nos grupos dos perfis e as quatro páginas de `setup` enviadas como vêm: recepção lê paciente, consulta e conta; profissional lê paciente, consulta, prontuário e atendimento; financeiro lê paciente, consulta e conta e não marca, remarca nem cancela (#213); administrador lê paciente, consulta e conta, e não lê prontuário nem atendimento sem concessão (#218); ninguém da organização B lê nada da A. Os perfis e as permissões deles são conferidos por `tests/test_access_profiles.py`.

## Perfis da suíte

As apps declaram no manifesto os perfis de acesso da clínica ([perfis de acesso das apps do núcleo](https://github.com/alaorneto/skeleton/blob/v0.46.0/docs/access-control.md#perfis-de-acesso-das-apps), #181). Ativadas as apps, o núcleo mantém em cada organização um papel e um grupo **geridos** por perfil, com o nome do perfil: o administrador só põe e tira pessoas dos grupos na tela de acesso (`/o/<org>/access/`) e não altera o papel nem as permissões dele. Cada app soma ao perfil as permissões de tabela dos próprios contêineres (`runtime.access_profile_contributions`), e a reconciliação acompanha a ativação: desativar o prontuário retira dos perfis a permissão do `Archive` na mesma transação, e o grupo e as pessoas ficam para a reativação.

| Perfil (`id`) | Grupo | Oferecido por | `PatientRegistry` | `Practice` | `Schedule` | `Archive` | `CashDesk` | `PriceList` | `PayableWallet` |
|---|---|---|---|---|---|---|---|---|---|
| `med_patients.reception` | Recepção | `med_patients` | lê e altera | lê e altera | lê e altera | — | lê e altera | lê | — |
| `med_patients.health_professional` | Profissional de saúde | `med_patients` | lê e altera | lê | lê e altera | lê e altera | — | lê | — |
| `med_patients.physician` | Médico | `med_patients` | lê e altera | lê | lê e altera | lê e altera | — | lê | — |
| `med_finance.finance` | Financeiro | `med_finance` | lê | lê | lê | — | lê e altera | lê e altera | lê e altera |
| `med_patients.clinic_admin` | Administrador da clínica | `med_patients` | lê | lê | — | — | — | lê | — |

- **Perfil é permissão de tabela, nunca capacidade.** Pôr alguém num grupo de perfil não dá `access.manage` nem nada de administração: administrar continua sendo do papel interno `organization_admin`, inclusive para quem está no grupo Administrador da clínica.
- **Permissão de tabela não é acesso a registro.** Quem lê um cadastro, uma agenda, um arquivo clínico ou um caixa continua sendo decidido pelas concessões por registro do `setup` de cada app e da criação de cada agenda. O `setup` dá também ao papel `member` a permissão de tabela do contêiner, como antes: os perfis não mudam quem já tinha acesso.
- **O Financeiro lê a agenda (#213), só lê.** A contribuição da agenda ao perfil Financeiro dá leitura de `Schedule`, e a agenda nasce com o grupo Financeiro só consultando: o Financeiro vê as consultas realizadas e o que ainda não virou conta, e confere a origem de cada conta. Marcar, remarcar e cancelar exigem alteração na agenda, que ele não tem; é dado administrativo, sem conteúdo clínico.
- **O prontuário nunca vai por perfil para a Recepção, o Financeiro ou o Administrador da clínica.** A separação da recepção continua vindo da ausência de concessão no `Archive`, que o `setup` do prontuário mantém; a do administrador, da leitura clínica acima (#218).

## O que cada perfil vê (#218)

Esconder é só apresentação: cada página e cada método continuam autorizando, e a URL direta responde como antes.

| Item | Quem vê | Quem é recusado pelo serviço |
|---|---|---|
| "Prontuário" no menu e no bloco de aplicativos do início (`register_navigation_visibility` do núcleo, 0.16.0) | quem lê um arquivo clínico, quem está nos grupos Profissional de saúde ou Médico ou é profissional do consultório, e quem tem `access.manage` | — (a página de entrada responde a todos, com a mensagem de cada um) |
| Agenda no menu | quem é profissional do consultório, quem altera alguma agenda e quem tem `access.manage` | — (quem só lê as agendas, como o Financeiro, abre o endereço direto) |
| Pacientes no menu | quem altera um cadastro ou tem `access.manage` (em Atendimento); quem só consulta (em Gestão) | — |
| Financeiro no menu | quem recebe no caixa e não lê a carteira (em Balcão); os demais que leem um caixa ou a carteira, e quem tem `access.manage` (em Financeiro) | — |
| Início: paciente da vez, Meu dia, Amanhã (#460) | o profissional ligado à pessoa, pelas agendas dele | — (o quadro lê só as agendas do ator) |
| Início: sala de espera, confirmar, remarcar, vaga, primeiro horário livre (#460) | quem altera agendas de outros e não é profissional nem administrador, ou está no grupo do perfil Recepção | quem não altera a agenda |
| Início: contas a pagar da semana, contas a receber vencidas, diferença no caixa (#460) | quem altera a carteira e não administra, ou está no grupo do perfil Financeiro | quem não lê a carteira ou o caixa |
| Início: No caixa (#460) | quem recebe num caixa, não lê a carteira e não administra | quem não lê o caixa |
| Início: configuração, Hoje na clínica, Mês até hoje (#460) | quem tem `access.manage`; o Financeiro vê só o dinheiro do mês | quem não tem a capacidade |
| Início: alergias, último atendimento e exames fora da faixa do paciente da vez (#460) | o profissional que lê o arquivo clínico, depois da chegada do paciente; a leitura fica na trilha | quem não lê o arquivo |
| Exames novos: a tela, a linha no início e "Marcar como visto" (#464) | quem lê um arquivo clínico, só os resultados dos pedidos que a própria pessoa fez | quem não pediu o exame não marca como visto; quem não lê o arquivo recebe 404 |
| Página de entrada do prontuário sem arquivo legível | profissional: "Peça a quem administra a clínica acesso a um arquivo clínico."; administrador: o prontuário é restrito, e ele decide quem lê; Recepção e Financeiro: "O prontuário é restrito aos profissionais de saúde." | — |
| "Atender" na consulta | o profissional da agenda da consulta, que escreve num arquivo clínico (consulta de sala sem profissional: quem escreve num arquivo) | quem não escreve no arquivo (`start_encounter`) |
| "Receber" na consulta | quem altera um caixa (Recepção, Financeiro) | quem não altera o caixa (a conta) |
| "Substituir" no documento emitido | o autor, ou quem gere o acesso do arquivo, escrevendo nele | os demais (`replace_document`, 403; a página responde 404) |
| Grupos, recentes e sinais da busca global (#315, #392, #393, #394) | Pacientes (`med_patients.patient`) e sinal de aniversário: quem lê o cadastro; Agendas (`med_scheduling.schedule`), Consultas (`med_scheduling.appointment`) e sinais do dia da agenda/paciente: quem lê a agenda (e "Sua agenda" / peso +3 só para o profissional dono); Prontuários (`med_records.chart`) e sinal de rascunho/pronto para assinar: só quem lê um arquivo clínico (e o sinal só conta atendimentos do próprio ator); Contas (`med_finance.charge`) e sinais de vencimento de contas: quem lê um caixa; Fornecedores (`med_finance.supplier`) e sinal de pagamentos a vencer: quem lê a carteira de contas a pagar. Acessos recentes são estritamente privados de cada membro (nem o administrador vê os de outro membro) | cada provedor, `resolve` e sinal autoriza pelo serviço da app dona, com a mesma autorização das telas; perder a leitura, anonimizar/excluir o paciente ou desativar a app remove o item recente e as pílulas sem erro; Recepção, Financeiro e Administrador da clínica nunca recebem Prontuários nem pílulas do prontuário |

A Recepção gere a configuração da agenda (grade, bloqueios, tipos atendidos) por decisão do passo de configuração da agenda (`Schedule` com alteração para a Recepção), e por isso continua vendo a grade.
- **Os grupos dos perfis vêm marcados no `setup`.** Cada página de configuração abre com os grupos dos perfis marcados (`AccessService.profile_group`), e o administrador confirma ou muda antes de enviar:

| `setup` | Campo | Grupos marcados |
|---|---|---|
| Pacientes | escrita / leitura | Recepção, Profissional de saúde, Médico / Financeiro, Administrador da clínica |
| Agenda médica | gestão / leitura | Recepção / Profissional de saúde, Médico, Financeiro, Administrador da clínica |
| Prontuário | leem e escrevem (prontuário da clínica) | Profissional de saúde, Médico |
| Financeiro | recebem no caixa / só consultam / alteram os preços | Recepção, Financeiro / nenhum / Financeiro |
| Contas a pagar | lançam e pagam / só consultam | Financeiro / nenhum |

Um grupo da organização com o mesmo nome de um perfil (criado à mão antes da 0.15.0 do núcleo) nunca é tomado: o grupo gerido recebe o sufixo " (app)" e o da organização fica como está, com as concessões que já tinha. Um add-on contribui para estes perfis com as tabelas dele, pelo `id` ([pontos de extensão](extension-points.md#perfis-de-acesso)).

## Exemplo: clínica com recepção, dois médicos e financeiro

| Contêiner | Recepção | Dra. Ana | Dr. Bruno | Financeiro |
|---|---|---|---|---|
| Cadastro de pacientes | lê e altera | lê e altera | lê e altera | lê |
| Consultório | lê | lê | lê | lê |
| Agenda da Dra. Ana | lê e altera | dona | lê | lê |
| Agenda do Dr. Bruno | lê e altera | lê | dono | lê |
| Arquivo clínico da Dra. Ana | — | lê e altera | — | — |
| Arquivo clínico do Dr. Bruno | — | — | lê e altera | — |
| Caixa da recepção | lê, altera e fecha | — | — | lê, altera e fecha |
| Contas a pagar | — | — | — | lê, lança e paga |
| Tabela de preços | lê | lê | lê | lê e altera |

Com um prontuário único, os dois médicos dividem um `Archive` e ganham `update` nele pelo grupo Médico (ou Profissional de saúde), que o `setup` do prontuário já traz marcado.

## Clientes fora do navegador

As APIs REST das quatro apps aceitam, além da sessão, o access token OIDC de um cliente nativo (o Medvita Desktop) e os tokens `skt_` do núcleo, nos métodos que cada view declara em `token_methods` (#61). Nada muda nas regras acima: o token age como a pessoa, o serviço autoriza o papel dela pelo contêiner, a MFA de administrador e a separação entre organizações são as da sessão, e um token nunca administra.

| App | Escopo de leitura | Escopo de escrita |
|---|---|---|
| `med_patients` | `patients:read` | `patients:write` |
| `med_scheduling` | `scheduling:read` | `scheduling:write` |
| `med_records` | `records:read` | nenhum: a escrita clínica é só pelas páginas, e a API do prontuário só aceita `GET` com token |
| `med_finance` | `finance:read` | `finance:write` |

O escopo só restringe. Um token sem o escopo da app recebe 403 antes da view; com ele, o serviço ainda exige o papel e o escopo de tabela do contêiner, que o núcleo aplica num ponto só. O token amplo (`openid profile email`) leva todos; um cliente que o operador limitou precisa dos dois, como `records:read` e `med_records.archive:read`. As tabelas e os métodos de cada app estão na seção "API REST" do `docs/spec.md` dela.

Cada leitura de conteúdo clínico grava na trilha do prontuário (`AccessLog`) a origem da requisição: sessão web, cliente nativo com o `client_id` (o identificador do aplicativo registrado pelo operador, nunca uma pessoa ou um segredo), token de API ou outra. As leituras anteriores a esta mudança ficam como sessão web, a única credencial que as apps aceitavam.

## Pessoas externas (portal)

A pessoa externa do portal do núcleo não é membro e não recebe concessão em nenhum contêiner. Ela chega à suíte só por métodos de serviço marcados `allow_external`, que autorizam pela ligação da app do portal, nunca por `authorized_queryset` (que nega no portal):

| App | Método | Autoriza por |
|---|---|---|
| `med_patients` | `portal_patients` | o vínculo que a app que admitiu a pessoa declara por `register_portal_patients` (a pessoa, um filho) |
| `med_scheduling` | `public_schedules`, `public_slots`, `book_external` | a publicação da agenda e do tipo (`online_booking`) e o vínculo do paciente acima |

Todo outro método responde `Forbidden("external_not_allowed")` no portal. A marcação externa trava a agenda como a da recepção, tem limite de taxa por paciente e por agenda, e a auditoria e o evento `appointment_booked` registram a pessoa externa como ator, com `source="http:portal"`. A decisão está no ADR-017 de `med_scheduling/docs/adr.md`; as páginas do portal e o convite são da app do portal (Medvita Business).
