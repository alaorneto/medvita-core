# Pacientes

O paciente é um registro da organização, nunca um usuário. Esta app guarda identificação, contatos, responsáveis, convênios e consentimentos, e oferece os pontos de extensão da página do paciente às outras apps. Ela não guarda dado clínico nem financeiro.

## Contract

### Ativação

`med_patients` é instalada globalmente e ativada por organização; instalar o código não concede permissões. A app nasce indisponível e desativada: a plataforma concede a disponibilidade e cada organização ativa a app.

### Landing page da instância

`landings/medvita/` é a landing page do Medvita (`runtime.landing_pages`, `id` `io.medvita.patients.landing.medvita`, #452). É dado estático validado pelo núcleo, sem código da app e sem dado de paciente: os nomes e valores da demonstração são fictícios. Os campos `core`, `business` e `nutri` guardam o código do pacote no catálogo da instância. `tests/test_landing.py` roda `assert_app_landing_pages_valid` e confere a página com o catálogo completo, sem catálogo e com o cadastro fechado. O `README.md` do diretório diz a origem de cada arquivo.

### Tema da instância

Por ser a app que toda instalação da suíte tem, `med_patients` carrega o tema Medvita da instância em `themes/medvita/` (`runtime.instance_themes`, `id` `io.medvita.patients.theme.medvita`). É dado estático validado pelo núcleo, sem código da app: aparece em `/platform/appearance/` como tema da app, o administrador da plataforma o ativa, e a desinstalação da app o tira do catálogo. `tests/test_theme.py` roda `assert_app_themes_valid` e confere que o CSS não fixa token de marca, para a cor de uma clínica continuar vencendo. O `README.md` do diretório diz a origem de cada arquivo.

### Configuração da clínica (#219)

O assistente "Configuração da clínica" (#242) junta os passos que as apps ativas registram (`register_setup_step`), em ordem, e os torna obrigatórios: `setup_flow(actor=..., current=...)` devolve os passos numerados, qual é o atual, o primeiro pendente e se cada um está liberado (todos os anteriores feitos); a página de um passo não liberado leva ao primeiro pendente. Só os passos das quatro apps da suíte são numerados e obrigatórios; os de um add-on vêm em `optional` (#463), sem número, liberados quando os outros terminam. `setup_steps` e `setup_progress` continuam (estado de cada passo; quantos estão feitos). `clinic_setup` (`setup/clinic/`) abre o primeiro passo pendente e, com todos feitos, mostra "Clínica pronta para usar" com o que já dá para fazer ("Marcar a primeira consulta", "Cadastrar paciente", "Importar pacientes"), "Ligue quando quiser" com os passos opcionais, sem ordem, e os passos feitos. O passo Equipe (`setup-team`) lista as funções da clínica com quem está em cada uma; quem administra e também atende entra no grupo Médico ali mesmo ("Eu atendo pacientes", `AccessService.add_group_member`), e "Convidar pessoa" abre o convite do núcleo, que pergunta o grupo. Cada passo é uma página da app dona que estende `setup_step.html` ("Passo N de M", a lista de todos os passos ao lado, um formulário com "Salvar e continuar", "Continuar" e "Voltar ao passo anterior" em `_setup_actions.html`) e, salvo, volta a `clinic_setup`. O quadro `med_patients.clinic_setup` (`register_dashboard_widget`, porta `access.manage`) é o destaque do Início de quem gere o acesso enquanto falta um passo (#460): "Configuração da clínica · passo N de M", "Próximo passo: <passo>" e **Continuar**; com tudo pronto, ele sai. A marca Medvita não é passo, porque o tema é da instância e quem o ativa é o administrador da plataforma: o fim do assistente mostra o lembrete "Ativar a marca Medvita", com o link para a aparência da plataforma, enquanto o nome do produto não é "Medvita".

### Acesso

O único contêiner é o `PatientRegistry` (o cadastro de pacientes da clínica, `SecuredRecord` exposto). Toda outra tabela é derivada dele (`TableSpec.access_parent`): ler um paciente exige `read` no cadastro, criar, alterar, excluir ou restaurar exige `update` nele. Operações de privacidade exigem `manage_access` no cadastro. O modelo completo está em `docs/access-model.md` da raiz do repositório.

O `setup` (só com a capacidade `access.manage`) cria o cadastro padrão, privado e do administrador, dá ao papel `member` leitura e alteração da tabela do cadastro e concede o cadastro aos grupos: escrita (leitura e alteração) e leitura. A página vem com os grupos dos perfis da suíte marcados (#181): Recepção, Profissional de saúde e Médico na escrita, Financeiro e Administrador da clínica na leitura. Pelo gateway genérico do núcleo o cadastro só é renomeado: ele nasce pelo `setup` e não é excluído por lá.

### Modelo de dados

"P" marca os campos em `personal_fields`: legíveis por quem lê o cadastro e `[REDACTED]` na auditoria. Nenhum campo desta app é `sensitive_fields`: não há dado de saúde aqui.

**`PatientRegistry`** (contêiner)

| Campo | Regra |
|---|---|
| `name` | obrigatório, até 120; único por organização entre os vivos |
| `is_default` | no máximo um cadastro padrão vivo por organização |

**`Patient`** (derivada do cadastro)

| Campo | P | Regra |
|---|---|---|
| `registry` | | imutável |
| `code` | | `P` + 6 dígitos da sequência `med_patients.patient`; único na organização; imutável |
| `full_name` | P | obrigatório, até 200 |
| `social_name` | P | quando preenchido, é o nome exibido (`display_name`) |
| `search_name` | P | nome e nome social em minúsculas e sem acento, calculado pelo serviço; fora de `read_fields` |
| `birth_date` | P | não pode ser futura |
| `sex` | P | `female`, `male`, `intersex`, `unknown` |
| `cpf` | P | 11 dígitos com dígitos verificadores válidos; único na organização entre os vivos, quando preenchido |
| `national_health_card` | P | CNS de 15 dígitos, conferido pelo algoritmo oficial |
| `identity_document`, `mother_name` | P | texto livre |
| `phone`, `phone_secondary` | P | dígitos com DDI opcional (`+55...`), de 10 a 13 dígitos |
| `email` | P | email válido |
| `contact_preference` | | `phone`, `whatsapp`, `email`, `none` |
| `postal_code`, `street`, `number`, `complement`, `district`, `city`, `state` | P | CEP de 8 dígitos; UF válida |
| `status` | | `active`, `inactive`, `deceased`; `deceased_on` obrigatório quando `deceased` |
| `notes` | P | observação administrativa, nunca clínica |
| `processing_restricted` | | restrição de tratamento (LGPD) |
| `anonymized_at` | | preenchido só pela anonimização |

**`PatientGuardian`** (derivada do paciente, dois saltos até o cadastro)

| Campo | P | Regra |
|---|---|---|
| `patient` | | imutável |
| `name` | P | obrigatório, até 200 |
| `relationship` | | `mother`, `father`, `legal_guardian`, `spouse`, `child`, `caregiver`, `other` |
| `cpf`, `phone`, `email`, `notes` | P | validados como os do paciente |
| `is_legal_representative`, `is_financial_responsible` | | marcações livres |

Paciente menor de 18 anos (pela data de nascimento) sem responsável vivo marcado como representante legal aparece com `needs_guardian`: é um aviso, não bloqueia o cadastro.

**`PatientCoverage`** (derivada do paciente)

| Campo | P | Regra |
|---|---|---|
| `patient` | | imutável |
| `insurer_name` | | obrigatório, até 120 |
| `insurer_code` | | registro ANS, 6 dígitos |
| `plan_name` | | até 120 |
| `card_number` | P | obrigatório, até 40 |
| `holder_name` | P | titular, até 200 |
| `valid_until` | | validade |
| `is_primary` | | no máximo um principal vivo por paciente; marcar outro desmarca o anterior na mesma transação |

**`Consent`** (derivada do paciente; aceita anexo: o termo digitalizado, em PDF, JPEG ou PNG, até 10 MB)

| Campo | P | Regra |
|---|---|---|
| `patient`, `purpose`, `granted_at` | | imutáveis; a finalidade é um código registrado por uma app ativa |
| `status` | | `granted` ou `revoked`; no máximo um `granted` vivo por paciente e finalidade |
| `revoked_at` | | preenchido na revogação |
| `collected_via` | | `in_person`, `paper`, `digital`, `verbal` |
| `term_version` | | versão do termo apresentado |
| `evidence_note` | P | observação sobre a coleta |

Revogar não apaga: a linha fica com a hora da revogação, e conceder de novo cria outra linha (o histórico é completo). A própria app registra a finalidade `med_patients.contact` ("Contato por telefone, mensagem e email para assuntos do atendimento"); outras apps registram as delas com `register_consent_purpose`. O tratamento para a assistência à saúde em si não depende de consentimento (tem base legal própria): consentimento aqui é para finalidades adicionais.

As linhas que pertencem a um paciente (responsáveis, convênios, consentimentos) não impedem a exclusão lógica dele: a autorização derivada as esconde junto e a restauração do paciente as traz de volta. Registros de outras apps que apontam para o paciente (consultas, prontuários, contas) continuam impedindo a exclusão.

### Avisos de utilidade (#409)

`PatientService.send_notice` permite que uma app solicite um aviso sem receber o telefone ou o e-mail do paciente. A cada pedido, `contact_for` confere a leitura do cadastro, as restrições, o consentimento, o responsável legal e o contato preferido. A finalidade `med_patients.contact` permite avisos de atendimento. Uma finalidade adicional precisa declarar `utility_notices=True`. Marketing fica fora desse serviço.

Somente o provedor ativo do canal escolhido recebe o destino e o texto. O e-mail usa por padrão o `MailService` do núcleo. Sem provedor, o pedido volta com `no_sender`, sem tentar outro canal. O recibo indica se a fila aceitou o pedido, se ele era repetido ou por que foi recusado. A app de entrega guarda o aviso e trata a idempotência. Nenhum texto, link ou contato vai para eventos, auditoria, logs ou payloads de jobs.

### Importação por CSV

O cadastro aceita uma lista de pacientes em CSV (exemplo com dados fictícios em `docs/examples/patients.csv`):

| Regra | Comportamento |
|---|---|
| Arquivo | UTF-8 (com ou sem BOM) ou Windows-1252; separador `,` ou `;`, decidido pela primeira linha; até 10 MB e 20.000 linhas de dados; a primeira linha tem os nomes das colunas, sem repetição |
| Mapeamento | Na tela, cada coluna vai para um campo de `PatientInput` (ou não é importada); `full_name` é obrigatório e cada campo recebe uma coluna só |
| Conferência | Um job valida cada linha com as regras do cadastro e mostra o relatório: linha inválida (`invalid_<campo>`) ou CPF já cadastrado ou repetido no arquivo (`duplicate_cpf`) |
| Aplicação | Jobs de 200 linhas, cada um na própria transação, como quem enviou o arquivo; CPF já cadastrado é pulado, nunca sobrescrito; cada paciente nasce pelo mesmo caminho do cadastro manual (mesma sequência, mesmos eventos) com uma chave derivada do lote e da linha, então repetir um lote não duplica |
| Permissão | Se quem enviou perdeu a escrita no cadastro, o lote termina em `failed` com o código `forbidden` |
| Modelo | "Baixar planilha modelo" (`settings-import-model`) entrega um CSV com as colunas aceitas e uma linha fictícia; um arquivo com esses nomes de coluna já chega com o mapeamento sugerido |
| Dados | O relatório guarda o número da linha, o código e o nome de quem ficou de fora (#463), para a clínica saber quem cadastrar; nenhum outro valor de célula. O nome é dado pessoal: sai redigido na auditoria, só quem lê o cadastro abre o relatório, e a anonimização do paciente o tira dos relatórios. Trinta dias depois do fim da importação (ou da última mudança, na que foi conferida e nunca aplicada), o job diário `med_patients.import_forget_names`, uma transação por organização, tira todos os nomes; a linha e o código ficam, a página diz que os nomes foram apagados, e repetir não muda nada; célula é sempre texto (o relatório baixado neutraliza fórmula com `'`); o texto do arquivo fica no lote só até ele terminar; o arquivo original fica anexo ao lote, com nome fixo, e segue a retenção de anexos do núcleo |

### Direitos do titular

Só quem tem `manage_access` no cadastro (permissão de tabela mais dono ou administrador) vê a página Cadastro › Privacidade (`PatientService.manages_privacy`) e usa estas operações:

| Operação | Comportamento |
|---|---|
| Relatório do titular (`data_report`) | Cadastro, responsáveis, convênios, consentimentos e as seções das apps ativas (`register_patient_data_provider`); página imprimível. Gerar não altera dado: fica registrado só no log estruturado, com o `sysid` do paciente e do ator |
| Restrição de tratamento (`restrict_processing`) | O cadastro continua legível e encontrável, mas nada sobre o paciente muda até a restrição sair |
| Anonimização (`anonymize`) | Só quando nenhuma guarda de retenção veta. O nome vira "Paciente anonimizado <código>", todo campo pessoal é limpo, responsáveis e convênios recebem tombstone, consentimentos perdem a observação, o paciente fica inativo e somente leitura. A auditoria anterior já está redigida. Irreversível: a tela pede o código do paciente |

Com o prontuário dentro do prazo de guarda, a guarda do `med_records` veta a anonimização; a tela explica e oferece só a restrição de tratamento. O aviso vem antes da tentativa (#134): a página pergunta às mesmas guardas por `anonymization_holds` e, com um veto (ou uma guarda que falha), diz o motivo e o dia em que ele pode acabar (#461; sem dia, quando alguma guarda não o informa) e não oferece "Anonimizar cadastro"; `anonymize` pergunta de novo ao gravar, então um envio forjado continua recusado.

### Telas

Revogar um consentimento, remover um responsável ou um convênio e registrar o óbito passam por uma página de confirmação com o alvo e a consequência (#119): os botões da tela são links para a confirmação; a do óbito exige a data antes. Os campos de dado pessoal e a busca não entram no histórico de formulário do navegador (#120). Campos com formato (#159): o placeholder mostra um exemplo (`000.000.000-00`, `000 0000 0000 0000`, `(00) 00000-0000`, `00000-000`, `nome@exemplo.com.br`, `000000` no registro ANS), a ajuda diz o formato e o script opcional põe a máscara (CPF, CNS, CEP, telefone). As mensagens dizem o que corrigir sem repetir o valor: "O CPF tem 11 dígitos; faltam 3.", "Os dígitos verificadores não batem. Confira o número.", "O CNS tem 15 dígitos e começa com 1, 2, 7, 8 ou 9.", "Informe DDD e número, com 10 ou 11 dígitos.", "Use até 200 caracteres.". Nascimento e óbito não oferecem data futura; o CSV da importação mostra os limites (10 MB, 20.000 linhas) na ajuda.

Todas em `/o/<org>/apps/med_patients/`, pelo `PatientService`; paciente inexistente, de outra organização ou ilegível responde 404. Todas rodam no relógio da clínica (`clinic_page`, #217): as horas do consentimento, da linha do tempo e dos painéis de outras apps são as do fuso do consultório (provedor da agenda), senão do padrão da organização, senão da instância, qualquer que seja o fuso de quem lê; os DTOs continuam em UTC.

| Rota | Tela |
|---|---|
| `med_patients:list` | Busca por nome do paciente ou do responsável, CPF, código ou os 4 dígitos finais do telefone (#220), filtro de situação e paginação por cursor (sem contagem: a página do serviço não a traz). Cada linha mostra o final do telefone mascarado (`•••••-4321`) para conferir a pessoa na ligação e, achada pelo responsável, "responsável: <nome>"; com 1 a 3 dígitos a lista diz "Informe ao menos os 4 dígitos finais do telefone.". O termo vai por POST e não entra na URL nem no log; a busca é o filtro de lista do núcleo (`components/search-field.html` com `data-live-search`, #378): a tabela muda enquanto se digita e, sem o script, Enter ou a lupa enviam. A lista é só rotina (#241): no cabeçalho, "Cadastrar paciente" para quem cadastra e, no menu "…" (#461), "Importar de outro sistema" (quem cadastra) e "Configurar o cadastro" (quem tem `access.manage`), os únicos caminhos da rotina para Configurações › Pacientes; quem só consulta não vê nenhum. Enquanto ninguém foi cadastrado, no lugar da tabela a página oferece "Cadastrar" e "Importar lista". Sem cadastro, o estado vazio leva quem tem `access.manage` à configuração da clínica e diz aos demais a quem pedir |
| `med_patients:live-patients` | `live/patients/`, a busca da escolha de paciente das outras telas (#378): o `live_search_response` do núcleo, só POST com CSRF, termo `q` de 2 a 100 caracteres, até 20 opções `{value: sysid, label: nome, detail: "código · nascimento dd/mm/aaaa"}` pela busca do cadastro (`PatientService.search`), sem cache; o termo não vai para URL nem log. O `PatientChoiceField` (exportado pelo `service_api`) é o `LiveChoiceField` sobre ela: o valor enviado só vale quando `PatientService.summaries` o devolve ao ator, então paciente de outra organização ou de quem não lê o cadastro é recusado ("Escolha uma opção da lista.") e nunca desenhado |
| `med_patients:create` | Cadastro novo (`NewPatientForm`, #461): nome, telefone e nascimento à vista e o resto em três partes recolhidas (Documentos e identificação; Outros contatos e endereço; Observações da recepção), abertas quando voltam com algo digitado ou recusado; antes de gravar mostra possíveis duplicatas e pede confirmação. CPF idêntico (#220) bloqueia: a página diz "Este CPF já está cadastrado" e "Mesmo CPF de P00000X" com o link do cadastro, o erro fica no campo CPF e não há "cadastrar mesmo assim" (ADR-005); mesmo nome e nascimento avisam e deixam cadastrar com a confirmação. Aceita `next` da marcação (abaixo) |
| `med_patients:detail` | Onde o paciente abre: a aba Resumo (#136), com o cabeçalho, as abas e os painéis que as apps ativas contribuem no encaixe `med_patients.summary` (#175) e que o ator vê: alergias e medicamentos em uso, primeiro (só para quem lê um arquivo clínico); a próxima consulta, com profissional, tipo, "Cancelar" e "Remarcar"; o contato, com "Alterar contato"; as últimas consultas e as faltas em 12 meses; o que falta pagar; e o convênio principal com a validade ("Vencido" ou "Vence em N dias"). O cabeçalho traz as ações do encaixe `med_patients.actions` ("Marcar consulta", "Abrir o prontuário") e "Alterar cadastro" (#461). Um painel que falha some sozinho; sem painel, a página diz "Nada a resumir para você." Os painéis das outras apps e o convênio são adiados (#311): a primeira resposta traz o cabeçalho, as abas e um quadro "Carregando…" por painel, e cada painel chega numa requisição própria (`web:slot-panel` do núcleo), que confere tudo de novo. Um painel que não carrega mostra o erro do núcleo com "Tentar novamente"; um painel sem nada a mostrar some com o quadro. |
| `med_patients:registration` | Aba Cadastro: o contato primeiro, com "Alterar contato", e os demais dados (#461); "Alterar cadastro" é a ação principal e "Alterar situação" fica no menu "…" |
| `med_patients:status` | Alterar a situação (#461), página própria: um formulário, só para quem altera o cadastro; o óbito pede a data e a confirmação. Salvo, volta à aba Cadastro |
| `med_patients:edit` | Alteração numa página só, com as abas do paciente e o contato primeiro (#461); `?part=contact` põe o cursor no telefone e `back=summary` volta ao Resumo, senão a volta é à aba Cadastro. A revisão vai em campo oculto; conflito mostra a mensagem de CAS |
| `med_patients:guardians`, `:coverages`, `:consents` | Subabas de Cadastro (#149), só a lista (`GET`): o cabeçalho traz, para quem altera o cadastro (paciente não anonimizado), "Incluir responsável", "Incluir convênio" ou "Registrar consentimento", que abrem a página própria (#241). A linha de um responsável ou de um convênio abre a página de alterar (#461). A situação do convênio é "Válido", "Vence em N dias" (nos próximos 30), "Vencido" ou "Sem validade"; consentimento concedido sem termo tem "Anexar o termo" na linha |
| `med_patients:guardian-new`, `:coverage-new`, `:consent-new` | A inclusão, com um formulário só (#241): salvo, volta à lista com a mensagem; "Cancelar" volta sem salvar; recusado, a mesma página com status 400 e o erro no campo. Só para quem altera o cadastro e paciente não anonimizado: para quem só lê, a lista não tem o botão e a página e o envio respondem 404 |
| `med_patients:consent-term` | O termo digitalizado de um consentimento concedido do paciente (#241), em página própria com o campo do arquivo (PDF, JPEG ou PNG); gravado com nome fixo, volta à lista; sem arquivo, 400 com o erro no campo. Consentimento revogado ou de outro paciente, e quem só lê, recebem 404 |
| `med_patients:guardian-edit`, `:coverage-edit` | Editar um responsável ou um convênio (#211), abertos pela linha da lista (#461): o mesmo formulário da inclusão, já preenchido, gravado por `update_guardian` e `update_coverage` com a revisão da linha como CAS. Só para quem altera o cadastro (e paciente não anonimizado): para quem só lê, a linha não abre nada e a página e o envio respondem 404 sem mudar nada. A revisão vista que não é mais a atual volta à página com o aviso de que o cadastro mudou, sem gravar. Convênio incluído ou editado com validade que já passou é gravado e a página avisa que ele aparece como vencido; a marca "Vencido" segue a data. Remover fica nesta página, à esquerda dos botões: exclusão lógica, com confirmação |
| `med_patients:timeline` | Linha do tempo das apps ativas, a segunda vista da aba Resumo (#461); cada entrada diz a app que a registrou. A primeira resposta traz o cabeçalho e as abas; as entradas chegam numa região adiada (#311), de `med_patients:timeline-entries`, que relê o paciente. "Mais antigos" abre a aba na página seguinte |
| `med_patients:timeline-entries` | As entradas de uma página da linha do tempo (#311): só a região quando o `site.js` pede, ou a região dentro do shell, com o caminho de volta, quando aberta sem JavaScript. Paciente inexistente ou ilegível: 404; cursor inválido: 400 |
| `med_patients:settings` | Entrada de Configurações › Pacientes (#241, `docs/interface.md` da raiz), a tela `settings` do manifesto: o núcleo exige `apps.manage` e a rota só redireciona para a primeira aba que a pessoa abre (só `GET`). As abas (Cadastro · Importação) estendem `med_patients/templates/med_patients/patients_settings_page.html`: o menu de configuração do começo ao fim, "Configuração · Pacientes" sobre o título e as abas em `link-tabs`; cada aba mantém a própria autorização |
| `med_patients:settings-registry` | Aba Cadastro (só quem tem `access.manage`; os demais recebem 404): o nome de cada cadastro, quem cadastra e altera e quem só consulta (grupos, pessoas ou papéis das concessões do registro) e o caminho para as concessões de registro do núcleo, onde os grupos mudam. Sem cadastro, o formulário único do `setup` (nome e grupos, os grupos dos perfis marcados); enviado, volta à aba com "Cadastro de pacientes configurado." |
| `med_patients:settings-imports`, `:settings-import-new` | Aba Importação: as importações que a pessoa lê e, para quem cadastra, "Nova importação", que abre a página do envio do CSV (um formulário; quem só lê recebe 404). Enviado, abre o lote |
| `med_patients:settings-import`, `:settings-import-apply`, `:settings-import-report` | O lote: mapeamento das colunas, conferência, aplicação e relatório da importação, com a linha, o nome e o motivo de quem ficou de fora. Conferindo ou importando, a página mostra o andamento (linhas processadas de N, numa barra `<progress>`) e o link "Atualizar"; o JS opcional atualiza a região de andamento sozinho e recarrega a página quando o lote sai dessas etapas (sem `meta refresh`). O botão diz "Importar N pacientes" com as linhas válidas da conferência; o relatório mostra até 200 linhas e diz "Mostrando 200 de N" |
| `med_patients:privacy` | Cadastro › Privacidade (#461), de quem gere o acesso do cadastro: por que e até quando não dá para anonimizar; a restrição de tratamento, com "Desfazer" depois; os painéis do encaixe `med_patients.privacy` ("Quem leu o prontuário"); os dados do relatório do titular e quantos registros de cada app entram nele; e "Anonimizar cadastro" só quando nenhuma guarda veta |
| `med_patients:privacy-report` | O relatório do titular inteiro, numa página para imprimir (#461) |
| `med_patients:restrict` | Só `POST`: restringe o tratamento ou retira a restrição, com a revisão |
| `med_patients:anonymize` | A confirmação (#461): diz o que some e pede o código do paciente (`confirm_word`). Com um veto, explica por quê, até quando e oferece "Restringir o tratamento"; o envio com veto responde 400 sem gravar |
| `med_patients:setup-team` | Passo "Equipe" do assistente (administradores, #242): mostra os grupos de perfil da suíte e quem está em cada um, com links para Pessoas e Grupos das Configurações; fica concluído quando há ao menos um profissional em Médico ou Profissional de saúde |
| `med_patients:setup` | Passo "Cadastro de pacientes" do assistente (administradores, #242); com o cadastro criado mostra o cadastro, sem formulário; enviado, volta ao assistente |
| `med_patients:clinic_setup` | Assistente "Configuração da clínica" (#242), tela `clinic_setup` do manifesto em Configurações › Clínica › Dados da clínica: redireciona ao primeiro passo pendente na ordem obrigatória; concluídos todos os passos, mostra "Clínica pronta para usar", os atalhos para a rotina, os passos feitos e o lembrete "Ativar a marca Medvita" enquanto a instância mostra outra marca (só quem tem `apps.manage` / `access.manage`) |

O formulário do paciente vem em quatro grupos (`fieldset` com `legend`): Contato, Identificação, Endereço e Observações; os nomes dos campos não mudam. CPF, telefones e CEP levam `data-mask`, que o `static/med_patients/med_patients.js` opcional usa só para formatar enquanto se digita; sem JS o formulário funciona igual e o servidor normaliza e valida (o erro cita o campo, nunca o valor).

**Volta à marcação (#130).** A marcação liga para `med_patients:create?next=<caminho da marcação>`. A página só aceita `next` que seja caminho local deste host (`url_has_allowed_host_and_scheme`) começando por `/o/<org>/apps/med_scheduling/book/` da organização corrente, sem `..` (nem codificado), barra invertida ou caractere de controle; qualquer outro valor é ignorado. O `next` aceito vai num campo oculto (também no passo das duplicatas) e, depois de criar, a página redireciona para ele com `patient=<sysid>` acrescentado, preservando os demais parâmetros. Sem `next`, abre o paciente criado, como antes. A URL de volta leva só o `sysid`.

**Cabeçalho do paciente (#136).** Um só nas quatro apps: `PatientService().header(...)` (nome, código, idade, sexo, situação, os avisos de menor sem responsável legal, tratamento restrito e anonimizado, e se o ator altera o cadastro) e o template `med_patients/templates/med_patients/_patient_header.html`, que as abas das outras apps incluem no lugar de montar o próprio; cada aba passa a sua ação principal ("Marcar consulta", "Nova conta") e carrega `med_patients/static/med_patients/med_patients.css` antes da folha da própria app, para as abas e os destaques ficarem iguais em todas (#461). `med_patients/templates/med_patients/_patient_identity.html` é a mesma pessoa numa linha (nome, idade, sexo), para a faixa clínica do prontuário.

**Telas no sistema de design (#321, #324).** A lista de pacientes é uma tabela com paciente (avatar, nome e, abaixo, o código e o responsável), nascimento com a idade, telefone e situação; a linha inteira abre o cadastro e a busca sem resultado oferece "Cadastrar paciente". O cabeçalho do paciente (#461) tem o caminho Pacientes › nome, a situação ao lado do nome e, abaixo, idade, código, sexo e o que a tela mostra; a ação principal é a última, à direita, e com três ou mais secundárias elas vão para o menu "…", que vem antes. A aba Resumo põe numa tela larga as alergias e as consultas na coluna larga e o financeiro e o convênio ao lado, com o contato, que fica na coluna larga para quem não vê o painel clínico (só apresentação: a ordem e o conteúdo continuam de `summary_panels`). As páginas de Cadastro trocam as sub-abas por um controle segmentado (Dados pessoais · Responsáveis · Convênios · Consentimentos · Privacidade) e cada seção dos dados vira um cartão. O formulário de cadastro abre com o breadcrumb e mantém os botões presos ao pé. O assistente "Configuração da clínica" (`setup_step.html`) mostra os passos agrupados por app num painel com o progresso (a etapa atual aberta com os passos dela) e o passo num cartão com "Etapa N · app · passo x de y"; no celular, o painel vira "Ver todos os passos" acima do passo.

**Encaixes da página do paciente (#175).** A página declara seis encaixes do núcleo, que qualquer app preenche só pelo nome (`docs/service-api.md`, seção "Encaixes da página do paciente"): `med_patients.header_highlights` (destaques, até 6 contribuições, dentro do cabeçalho depois da idade e da situação), `med_patients.notices` (avisos, logo abaixo do cabeçalho), `med_patients.summary` (painéis da aba Resumo), `med_patients.tabs` (abas), `med_patients.actions` (botões do cabeçalho em Resumo e Linha do tempo) e `med_patients.privacy` (painéis de Cadastro › Privacidade; #461). Como o cabeçalho é um só, destaques e avisos aparecem em todas as abas das quatro apps; o núcleo os desenha com os próprios componentes (indicador como par rótulo/valor, tom também em texto) e, numa tela estreita, os destaques quebram linha abaixo do nome, sem rolagem lateral. O encaixe recebe só o `sysid` do paciente; cada contribuição autoriza pelo serviço da própria app, some com a app desativada e, se falhar, some sem derrubar a página. Os painéis do Resumo e as abas da suíte são contribuições desses encaixes.

As abas vão por uso (`page_tabs`): Resumo, as abas das outras apps (encaixe `med_patients.tabs`, por `order`: Consultas, Prontuário, Financeiro) e Cadastro. Responsáveis, Convênios, Consentimentos (#149) e Privacidade são vistas de Cadastro, e Linha do tempo é vista de Resumo (#461): a página de cada uma marca a aba dela e mostra a segunda faixa, para que a faixa principal seja a mesma em toda tela e caiba inteira; uma aba de outra app com `order` acima de 50 vem depois de Cadastro, e todas somem com a app desativada. O título da aba do navegador leva o código do paciente, nunca o nome. O termo anexado recebe um nome fixo, porque o nome do arquivo enviado pode trazer o nome da pessoa.

**Formulários e leitura (#162).** Paciente, responsável, convênio e consentimento têm seções com título na grade de 12 colunas (`sections` do formulário): paciente em Contato, Identificação, Endereço e Observações; responsável em Identificação, Vínculo (relação e papéis), Contato e Observações. A aba Cadastro lê o paciente com o mesmo formulário (`value-grid.html` do núcleo): mesmas seções, rótulos e larguras, "—" no vazio, telefones e e-mail como link. Responsáveis mostram CPF e observações; convênios, o registro ANS e o titular; consentimentos, a forma de coleta, a versão do termo e a observação. Desde #375, as observações do paciente, do responsável e da coleta do consentimento são Markdown do dialeto fechado do núcleo, escritas no editor Markdown (`MarkdownTextarea`, `forms.note_text`) só com negrito, itálico e listas (`NOTE_FEATURES`) e lidas com a mesma lista (filtro `markdown` do núcleo; a aba Cadastro usa `render_html`), que escapa o que foi digitado; uma observação antiga, sem Markdown, continua lida com as quebras de linha.

**Busca global (#315, #392, #393).** O provedor `med_patients.patients` põe o grupo "Pacientes" (ordem 10, conceito `med_patients.patient`) na busca do cabeçalho do núcleo para quem lê o cadastro. O termo é lido como na lista de pacientes (`PatientService.lookup`): nome e nome social sem acento, responsável, código (`P123`), CPF e fim do telefone; termo sem palavra ou com poucos dígitos não acha ninguém. O resultado traz `ref` e `concept`, o nome, e no detalhe o código, a situação quando o paciente não está ativo e o que casou além do nome ("telefone final 4321", "responsável: …"); abre a página do paciente. O paciente anonimizado não é achado pelo nome que tinha e some dos acessos recentes. Abrir a página do paciente (`detail`) em `GET` grava o acesso recente, resolvido em lote por `resolve_patients` via `PatientService.summaries` (com `request_memo`). O sinal `med_patients.birthday` anota pacientes vivos não anonimizados com "Aniversário hoje" (tom neutro, peso 10); outras apps (agenda, prontuário, financeiro e add-ons) anotam o conceito `med_patients.patient` sem esta app depender delas.

### API REST

Em `/api/v1/o/<org>/apps/med_patients/`:

| Método e caminho | O que faz | Token |
|---|---|---|
| `GET patients/?q=&status=&cursor=&page_size=` | Busca (`PatientSummary`) | `patients:read` |
| `POST patients/` | Cadastra; `Idempotency-Key` opcional; devolve 201 com `ETag` | `patients:write` |
| `GET patients/<id>/` | Lê (`PatientInfo`), com `ETag` | `patients:read` |
| `PATCH patients/<id>/` | Altera campos de `PatientInput`; exige `If-Match` com a revisão; campo fora da lista é 400 | `patients:write` |
| `GET patients/<id>/guardians/`, `GET patients/<id>/coverages/` | Responsáveis e convênios | `patients:read` |

Toda rota aceita a sessão do navegador e o token de um cliente fora dele (o access token OIDC de um cliente nativo, como o Medvita Desktop, ou um token `skt_`) nos métodos da coluna "Token", com as mesmas respostas, filtros, `ETag`, `If-Match` e `Idempotency-Key` da sessão. O escopo só restringe: o serviço autoriza o papel da pessoa como para a sessão, e um token com o escopo continua sem ver o que o papel não alcança. O token amplo (`openid profile email`) leva todos os escopos; um cliente que o operador limitou (`native_client register --scope`) precisa do escopo da coluna e do escopo de tabela do contêiner que o serviço autoriza (`med_patients.patientregistry:read`, e `:update` para alterar). Sem o escopo, a resposta é 403 `permission_denied` ("O token não tem o escopo exigido."); método fora da coluna é 403 `token_not_allowed`. Cada operação aparece no `/api/v1/openapi.json` só para quem pode chamá-la.

Sem exclusão nem anonimização pela API.

## Acceptance

- Com organizações A e B, ninguém de A obtém paciente de B, nem por UUID conhecido.
- Sem concessão no cadastro, o paciente é invisível; leitura no cadastro lê e não altera; alteração no cadastro altera.
- Com o cadastro excluído, os pacientes somem; sem a permissão de tabela do cadastro, são recusados até ao dono.
- O `setup` é idempotente pela chave, só existe um cadastro padrão por organização e só o administrador o faz.
- Nenhum evento, log ou mensagem de erro leva nome, documento, contato ou endereço; a auditoria mostra esses campos `[REDACTED]`.
- Duas alterações com a mesma revisão: uma vence, a outra recebe `Conflict("stale_revision")`.
- Um CSV de 500 linhas com 10 inválidas e 5 CPFs repetidos cria 485 pacientes; repetir um lote não duplica.
- Anonimizar com uma guarda que veta é recusado; sem guarda, nenhuma busca pelos dados antigos acha o paciente.
