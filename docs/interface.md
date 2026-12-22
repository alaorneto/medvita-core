# Interface: navegação, rotina, configuração e formulários

Como as telas do Medvita se organizam sobre a base do núcleo Skeleton, segundo o **sistema de design de `design/`** ([`DESIGN.md`](../DESIGN.md), epic [#317](https://github.com/alaorneto/medvita-core/issues/317), documentação em [#329](https://github.com/alaorneto/medvita-core/issues/329); base em [interface do núcleo](https://github.com/alaorneto/skeleton/blob/v0.42.0/docs/ui-design.md)). As regras conferidas nos templates estão em `docs/development.md` (seção Testes). Este guia diz **onde** cada tela mora, como os três níveis de navegação se estruturam, **quantos** formulários cada página tem e **quanto tempo** ela pode levar para abrir.

## 1. Trilho por assunto, três níveis de navegação e configuração

### Trilho por assunto (nunca por suíte)

O menu lateral agrupa os aplicativos por **assunto de trabalho**, nunca por suíte ou plano (`DESIGN.md`, prancha `E0` e tela `C15`), e cada pessoa vê os itens que usa ([#460](https://github.com/alaorneto/medvita-core/issues/460)). Cada app declara `subject` e `order` na entrada de `runtime.navigation` do manifesto, com os [números publicados](extension-points.md#ordem-do-menu); o núcleo junta um assunto de um item só ao grupo vizinho:

- **Atendimento:** Agenda, Pacientes, Prontuário, Pré-consulta, Nutrição.
- **Meu trabalho:** Mensagens e Meu repasse de quem atende pacientes.
- **Balcão:** Financeiro, Pacotes e Estoque de quem recebe na recepção.
- **Financeiro:** Financeiro, Notas e recibos, Pacotes, Repasse, Conciliação.
- **Gestão:** Indicadores, Estoque, Equipamentos; Pacientes para quem só consulta o cadastro.

O que decide é a permissão da pessoa, nunca o nome do papel ([o que cada perfil vê](access-model.md#o-que-cada-perfil-vê-218)). O mesmo item pode ficar num assunto para uma pessoa e em outro para outra (o Financeiro da recepção fica em Balcão), nunca duas vezes no menu da mesma pessoa. O número ao lado de um item é trabalho pendente: rascunhos para assinar no Prontuário, contas vencidas ou de hoje no Financeiro. Esconder um item não recusa nada: o endereço direto responde como antes.

Aplicativo não contratado não aparece no menu. Planos, suítes e add-ons ficam em **Configurações › Plano e aplicativos** (`C15`), aberto por **Configurações** no pé do trilho. Trocar de clínica ou ir para a administração da plataforma acontece somente no **seletor de contexto** no topo do trilho. No cabeçalho, da esquerda para a direita: busca global (`Ctrl K`) e **Avisos, Tarefas, Ajuda e Conta** (`C21`–`C22`); no celular, o trilho vira gaveta com Avisos, Tarefas e Ajuda abaixo do seletor e alvos mínimos de 44 px (`C23`). Na busca global (#390, #392–#394), resultados carregam até duas pílulas de estado (sempre texto curto de até 40 caracteres acompanhado de um dos cinco tons fixos, nunca só cor) e sobem dentro do próprio grupo pelo maior peso sem alterar a ordem dos grupos; aberta sem termo, a paleta (e a região adiada da página de busca, que funciona sem JavaScript) mostra os acessos recentes da pessoa com "Remover dos recentes" por item, "Limpar recentes" na lista e Desfazer por 8 s (`Ctrl Z`).

### Início por perfil

O Início responde "o que faço agora" com o destaque no topo, a lista do dia no meio e o que pode esperar ao lado (`design/telas/core/00-inicio-por-perfil.jsonl`, [quadros e ordem](extension-points.md#quadros-do-início)):

| Quem | No topo | No meio | Ao lado |
|---|---|---|---|
| Atende pacientes | O paciente da vez (em atendimento, ou o que espera e é chamado primeiro; antes da chegada, o próximo) com até duas ações da consulta | Meu dia, sem repetir o do topo | Para resolver, Amanhã |
| Fica na recepção | Quantos esperam, quantos há mais de 15 min e a próxima chegada prevista | Precisa de você: confirmar amanhã, remarcar, oferecer a vaga | Primeiro horário livre, No caixa |
| Paga as contas | — | Precisa de você (vencidas, de hoje, a receber, diferença no caixa) e A pagar nos próximos 7 dias | Mês até hoje |
| Gere a clínica | O próximo passo da configuração, enquanto falta um | Precisa de você e Hoje na clínica (números por agenda, sem paciente) | Mês até hoje |

Quem é mais de um desses vê os quadros de cada um, uma vez só. O destaque do dia e as listas são adiados (seção 4); a saudação e o próximo passo da configuração vêm com a página. Dado clínico só aparece no destaque de quem atende, depois da chegada do paciente, e a leitura fica na trilha do prontuário.

### Três níveis de navegação (uma forma por nível)

- **Nível 1 — Abas sublinhadas (`link-tabs`):** alternam as páginas de uma área (até 7 abas, excedente em "Mais"):
  - **Agenda médica:** Dia · Recepção · Lista de espera · Retornos · A remarcar · Agendas (`design/telas/core/02-agenda.jsonl`, [#462](https://github.com/alaorneto/medvita-core/issues/462)), com as abas de add-ons depois da Recepção; "Marcar consulta" é o botão das páginas.
  - **Financeiro:** Caixa · Contas a receber · Contas a pagar · Conciliação (do Medvita Business, pelo encaixe `med_finance.tabs`) · Recibos de pagamento · Resultado · Configuração (`C06`, `Core · Financeiro · Contas a pagar`).
  - **Paciente:** Resumo · Consultas · Prontuário · Financeiro · Cadastro (`design/telas/core/01-pacientes.jsonl`, [#461](https://github.com/alaorneto/medvita-core/issues/461)), as mesmas em toda tela do paciente, inclusive ao incluir ou alterar.
- **Nível 2 — Segmentado (`segmented`):** alterna visões dentro de uma aba (substitui `patient-subtabs` em Paciente › Resumo: Resumo · Linha do tempo; em Paciente › Cadastro: Dados pessoais · Responsáveis · Convênios · Consentimentos · Privacidade, esta só para quem gere o acesso ao cadastro; em Caixa: Hoje · Resumo do dia; em Contas a receber: Contas · Por atraso; em Contas a pagar: Contas · Fornecedores · Recorrentes; em Resultado: Resultado · Recebimentos · Pagamentos · Fluxo de caixa; nos exames do Prontuário do paciente: Evolução · Pedidos · Resultados · Laudos).
- **Nível 3 — Chips de filtro (`filter-chips`, 32 px):** filtram a lista ativa (até 4 opções; acima disso, controles de filtro de 36 px na barra de lista).

### Rotina e configuração

| | Rotina | Configuração |
|---|---|---|
| O que é | O trabalho do dia: marcar, receber, atender, consultar, registrar | Cadastros que mudam raramente e que a rotina usa: consultório, profissionais, salas, tipos de atendimento, agendas e grade, caixas, tabela de preços, arquivos clínicos, modelos da clínica, catálogo de exames, cadastro de pacientes, importação |
| Onde mora | `<app>/…`, nos grupos por assunto do trilho e nas abas da área (`_nav.html`) | `<app>/settings/…`, acessível por **Configurações** no pé do trilho (Configurações › Medvita › o assunto) e pela aba **Configuração** da área da app (visível apenas a quem tem permissão de configurar; convergência de rotas/testes em [#317](https://github.com/alaorneto/medvita-core/issues/317)) |
| Menu lateral | O da clínica (Início e apps agrupadas por assunto) | O de configuração (nas telas globais da clínica, como Plano e aplicativos e Configuração da clínica) ou o da clínica quando acessado pela aba da área |

Regras de organização das telas:

- Cada app declara **uma** tela de administração no manifesto (`runtime.administration.screens`, `url_name` = `<app>:settings`), acessível também via Configurações da organização; as sub-rotas (`settings/<conceito>/…`) mantêm autorização própria para que quem gere a agenda sem administrar a organização (como a Recepção) possa configurar o que lhe compete.
- A entrada raiz `runtime.navigation` nunca aponta diretamente para uma rota de configuração (`skeleton.W059`).
- Ações principais ("Marcar consulta", "Cadastrar paciente", "Lançar conta") ficam no canto direito do cabeçalho (ou no canto direito da barra fixa nos formulários, com a primária por último); ações secundárias extras agrupam-se em "Novo" (com atalhos `N`/`D`/`E`, `Core · Prontuário do paciente`) ou "…".

A seção **Medvita** da configuração junta as telas de todas as apps por assunto: Dados da clínica · Agenda · Prontuário · Financeiro e notas · Mensagens e portal · Nutrição · Equipamentos e estoque. Assunto sem app ativa não aparece. Cada assunto abre com uma linha de abas só: as telas das outras apps do assunto e, no lugar da tela atual, os conceitos da app dela ([nomes e ordem](extension-points.md#configurações)).

Cada app organiza sua configuração pelos conceitos próprios: Agenda médica tem Consultório · Profissionais · Salas · Tipos de atendimento · Agendas; Financeiro tem Caixas · Tabela de preços; Prontuário tem Arquivos clínicos · Modelos da clínica · Modelos de laudo · Catálogo de exames · Bases de referência; Pacientes tem Cadastro · Importação.

## 2. Tabelas, formulários e ações

- **Tabelas:** a tabela é o próprio cartão (nunca dentro de `.card`), precedida por barra de lista de 36 px (16 px acima). **A linha inteira abre o registro** (altura de 52 a 60 px, seta `›` no fim; sem links "Abrir"). Botão dentro da linha (`btn-soft`, 32 px) existe apenas para a ação que não é abrir e faz a fila avançar ("Chamar", "Registrar chegada", "Receber"). Listas vazias usam `empty-row.html` com ícone do conceito e o próximo passo.
- **Uma página, um formulário:** uma lista mostra os itens e, no cabeçalho, o botão primário "Novo <conceito>" (ícone `plus`), que abre a página própria de criação; editar abre página própria (ou painel lateral para correção contextual mantendo a lista visível). Formulários usam seções por contexto na grade de 12 colunas (nunca seção de um campo só), coluna lateral de apoio opcional e **barra de ações fixa** com grupo à direita. A ação primária fecha o grupo depois de "Cancelar". O estado do rascunho continua à vista. Todos os botões trazem ícones e nomes acessíveis.
- O cadastro de paciente pede o essencial (nome, telefone e nascimento) e deixa o resto recolhido em três partes, que abrem sozinhas quando voltam com algo digitado ou recusado; alterar é uma página só, com o contato primeiro. Nenhum dos dois tem etapas ([#461](https://github.com/alaorneto/medvita-core/issues/461)).
- A agenda ordena consultas, pausas e vagas por hora. A coluna de horário une os dois limites da pausa. A confirmação de conclusão usa o tom de marca.
- **Número com formato** ([#350](https://github.com/alaorneto/medvita-core/issues/350)): todo número com unidade ou moeda usa o `UnitInput` do `med_patients.service_api` (sinais vitais e medidas do prontuário, valores de exame, faixas do laboratório, dias de retorno, minutos e horas da agenda, reais do financeiro). A unidade ("°C", "mmHg", "min", "dias") ou o prefixo ("R$") fica dentro da caixa e não sai no rótulo; o campo vazio mostra um exemplo ("36,5", "120/80", "0,00"); a ajuda diz o formato e a faixa. A máscara e a conferência da faixa ao sair do campo são do script opcional `med_patients/static/med_patients/fields.js`; o servidor confere tudo. A pressão arterial é um controle só, "120/80", gravado como sistólica e diastólica.
- **Texto longo** ([#348](https://github.com/alaorneto/medvita-core/issues/348), [#375](https://github.com/alaorneto/medvita-core/issues/375)): todo campo de texto de mais de uma linha usa o editor Markdown do núcleo (`MarkdownTextarea`) e a leitura usa o filtro `markdown` com a mesma lista de recursos. O texto clínico do prontuário tem negrito, itálico, sublinhado, título, listas e citação (`med_records.forms.DOCUMENT_TEXT_FEATURES`); as observações administrativas (paciente, responsável, coleta do consentimento, recepção) têm só negrito, itálico e listas (`NOTE_FEATURES`). Ficam em `textarea` simples só as listas de uma linha por item, como as frases prontas do laudo.
- Formulário recusado devolve a mesma página com status 400, mantém o que foi digitado e mostra o erro no campo (`docs/development.md`).
- **Confirmação e reversão em 4 níveis:** ação reversível executa na hora e oferece **Desfazer por 8 segundos** e `Ctrl Z` (`C14`); custosa usa diálogo curto; irreversível usa página de confirmação com faixa âmbar de 4 px ("O que muda, e não se desfaz", `C07`); destruição de dados de terceiros exige digitação da palavra pedida e autenticação recente.
- **Cinco estados de tela:** com dados, vazia de primeiro uso, vazia por filtro (`C12`), carregando em esqueleto e erro com `request_id` (além de Sem acesso e indicador "Ao vivo" / "Sem conexão" em telas vivas como Recepção e Caixa, `C13`).
- Todo botão, aba e link de `day-nav` leva ícone antes do rótulo (#277): `{% med_icon "<conceito>" "size-4" %}` quando leva a um conceito, `{% med_action_icon "<ação>" "size-4" %}` quando executa um verbo, sempre o mesmo ícone para o mesmo verbo (lista em `DESIGN.md`, seção Icons). `tests/test_icons.py` reprova o que vier sem.
- **Linha do tempo do prontuário** ([#354](https://github.com/alaorneto/medvita-core/issues/354), [#376](https://github.com/alaorneto/medvita-core/issues/376)): um trilho só, com três colunas: "Quando" (dia `14 dez` e hora `09:40`, num `<time datetime>` lido antes do cartão), a linha vertical contínua do primeiro ao último marcador, com um marcador de 14 px por registro (cheio no mais recente, vazado nos demais; decorativo, `aria-hidden`), e um cartão por registro. Os meses são rótulos no trilho. Um cartão nunca termina com borda ou divisória: o separador fica só entre duas seções. No celular (< 640 px) o "Quando" sobe para dentro do cartão, acima do título, e o trilho fica com a linha à esquerda. Só template e CSS (`med_records.css`), com os tokens do tema; nenhuma consulta nova.
- **Campos de busca** ([#351](https://github.com/alaorneto/medvita-core/issues/351), [#352](https://github.com/alaorneto/medvita-core/issues/352), [#378](https://github.com/alaorneto/medvita-core/issues/378)): toda busca é um componente do núcleo ([alaorneto/skeleton#1348](https://github.com/alaorneto/skeleton/issues/1348)); nenhuma app guarda campo, script ou rota de busca próprios. Nenhum campo de busca tem botão "Buscar" ao lado: a lupa fica dentro do campo. O termo vai sempre por `POST` com CSRF, nunca para a URL nem para o log. Dois padrões: **filtrar a tabela abaixo** (Pacientes, início do Prontuário, contas a receber e a pagar, recibos, fornecedores): `skeleton/web/components/search-field.html` num `<form method="post" data-live-search="<id da região>">`; o `site.js` do núcleo envia o formulário enquanto se digita (pausa, a partir de dois caracteres ou com o campo vazio) e troca a região pela da página que volta, e mudar um filtro da barra também a atualiza; sem o script, Enter ou a lupa enviam e a página responde como antes. **Escolher num campo** (o paciente na marcação, na lista de espera e na conta nova; o CID-10 dos diagnósticos; os exames do pedido): o `LiveChoiceField` ou o `LiveMultipleChoiceField` do núcleo, cujo combobox busca numa rota da app (`live_search_response`: só `POST`, termo de 2 a 100 caracteres, até 20 opções com rótulo e detalhe) e guarda os escolhidos dentro do campo; ↓ entra na lista, Enter escolhe, Esc volta, Backspace tira o último escolhido. O servidor confere cada valor enviado pelo `resolve` do campo, que pergunta ao serviço da app: um valor fora do que a busca ofereceria ao ator é recusado ("Escolha uma opção da lista."). Sem o script, o campo é um `select` com a escolha atual e as sugestões. As rotas: `med_patients:live-patients` (o `PatientChoiceField` que o `service_api` dos pacientes exporta), `med_records:live_icd10` e `med_records:live_exams` (por prontuário).
- Continuam na página, sem formulário de campos: busca e filtro (GET, ou POST de busca para não pôr termo na URL), ações de linha de um clique (`data-reversible` ou confirmação) e os botões de transição (confirmar, chegou, iniciar).
- Exceções, cada uma com motivo em `tests/test_settings_area.py` (`SEVERAL_FORMS`): o editor do atendimento (um fluxo único que salva cada seção e assina), a marcação e a lista de espera (a busca do paciente e a inclusão são dois passos da mesma tela), a conta a receber (itens, pagamento e estorno) e a conta nova (a busca do paciente e a conta).

## 3. A rotina não começa sem a configuração

- Tudo que a rotina exige para funcionar faz parte do assistente **"Configuração da clínica"** (`Core · Configuração da clínica`, [#324](https://github.com/alaorneto/medvita-core/issues/324)), com **um contador só** ("Passo 3 de 10") e a mesma lista de passos ao lado em todas as páginas, fechada sob "Ver todos os passos" no celular ([#463](https://github.com/alaorneto/medvita-core/issues/463)). A ordem é equipe, pacientes, agenda, prontuário e financeiro. O passo de um add-on não entra na conta: fica em **Ligue quando quiser**, sem ordem, depois que os outros terminam. No fim, a página diz o que já dá para fazer. O assistente é a primeira tela de **Dados da clínica**, a primeira área da seção Medvita: por isso ele e os passos da conta mostram as abas da área (Configuração da clínica · Pacientes), e a configuração dos pacientes continua ao alcance enquanto há passo pendente ([#475](https://github.com/alaorneto/medvita-core/issues/475)). O assistente do núcleo ("Configurar a organização", com um passo "Equipe" próprio) só aparece quando uma app registra passo nele; as da suíte não registram, e por isso a clínica tem um assistente e um passo de equipe.
- Uma tela de rotina sem o pré-requisito diz o que falta (estado vazio), nunca mostra um campo de escolha sem opção. Para quem configura, o estado vazio leva ao passo do assistente ou à página de configuração; para os demais, diz a quem pedir.

## 4. Toda tela abre dentro do orçamento de tempo

O orçamento de tempo das páginas do núcleo ([skeleton#1170](https://github.com/alaorneto/skeleton/issues/1170), [interface do núcleo](https://github.com/alaorneto/skeleton/blob/v0.42.0/docs/ui-design.md#orçamento-de-tempo-das-páginas)) vale para as telas das quatro apps, de rotina e de configuração: cada uma responde no servidor dentro de `SKELETON_REQUEST_BUDGET_MS` (padrão 300 ms). *Tela* é o que a pessoa espera: um `GET` respondido com HTML que não é uma região pedida pelo `site.js`. Regiões, rotas de status, a API, arquivos (`.ics`, impressão em arquivo) e ações `POST` ficam de fora.

O que pode passar disso nunca roda na requisição que desenha a tela:

| O que pode demorar | Onde roda |
|---|---|
| Ler outra app por uma consulta pesada, agregar muitos lançamentos ou atendimentos, para **mostrar** | Região adiada (`{% deferred_region %}` e uma rota que responde com `render_fragment`) |
| Uma operação que a pessoa **inicia** (importar pacientes, exportar, gerar arquivo) | `POST` que dispara um job e volta na hora, acompanhado por `{% operation_status %}` e uma rota de status |
| Trabalho sem ninguém esperando (lembrete, recálculo) | Job do núcleo |

Como é conferido:

- `tests/test_page_budget.py` preenche a organização A com os dados de `tools/demo_data.py` e, como recepção, profissional, financeiro e administrador, abre a página inicial e a configuração de cada app e segue os links delas dentro das quatro apps. Cada tela é medida depois de um aquecimento e, se a mediana passar do orçamento, medida de novo antes de contar; a que continua acima falha o teste com a pessoa, a rota e o tempo. Rode com `-s` para ver as telas mais lentas. O tempo só é medido com a máquina livre: sob `-n` o teste se pula, e o CI o roda sozinho depois da fatia 1 do Python 3.14.
- As telas que já passavam do orçamento quando a medição chegou, ou ficavam a menos de 15% dele, estão em `KNOWN_OVER`, no próprio teste, cada uma com a issue que a traz de volta com folga ([#283](https://github.com/alaorneto/medvita-core/issues/283): as páginas do paciente, o caixa e o dia dele, a conta nova, as agendas, a remarcação e as configurações de profissionais, tipos de atendimento, agendas e contas a pagar). A lista só diminui: uma tela sai dela na mudança que a deixa rápida, e uma tela fora dela que passa do orçamento reprova o PR.
- `skeleton.W062` (`python -m django check`) aponta a view de uma app que chama o agente ou `outbound_http` no caminho de uma página.
- Em produção, a tela acima do orçamento deixa `http.slow_request` no log (rota, tempo, consultas) e conta em `skeleton_http_slow_requests_total`.

Uma tela nova entra na medição quando a página inicial ou a configuração da app leva a ela por um link. Uma tela alcançada só por formulário (`POST` que redireciona) precisa de um link a partir de outra tela, ou entra na lista de partidas do teste.
