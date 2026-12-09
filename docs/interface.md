# Interface: rotina, configuração e formulários

Como as telas da suíte se organizam (epic [#236](https://github.com/alaorneto/medvita-core/issues/236)). A linguagem visual e os componentes são os do núcleo ([interface](https://github.com/alaorneto/skeleton/blob/v0.21.0/docs/ui-design.md)) e do [`DESIGN.md`](../DESIGN.md); as regras conferidas nos templates estão em `docs/development.md` (seção Testes). Este guia diz **onde** cada tela mora, **quantos** formulários ela tem e **quanto tempo** ela pode levar para abrir.

## 1. Rotina e configuração não se misturam

| | Rotina | Configuração |
|---|---|---|
| O que é | O trabalho do dia: marcar, receber, atender, consultar, registrar | Cadastros que mudam raramente e que a rotina usa: consultório, profissionais, salas, tipos de atendimento, agendas e grade, caixas, tabela de preços, arquivos clínicos, modelos da clínica, catálogo de exames, cadastro de pacientes, importação |
| Onde mora | `<app>/…`, no menu da app (`navigation` do manifesto) e nas abas dela (`_nav.html`) | `<app>/settings/…`, aberto pela engrenagem da organização: Configurações › Apps › a app |
| Menu lateral | O da organização (Início e as apps) | O de configuração, do começo ao fim: a página estende `med_patients/templates/med_patients/settings_base.html` |
| Como uma leva à outra | Só por um link explícito, mostrado a quem pode configurar: "Configurar a agenda", com o ícone `configuration`, na barra de ações da página | "Voltar para a organização", do menu de configuração |

Regras:

- O `_nav.html` de uma app nunca leva a uma rota `settings*` (`tests/test_settings_area.py`).
- Aba é seção, botão é ação: as abas (`_nav.html`, `_settings*_nav.html`, abas do paciente) levam a seções do trabalho (quadros e listas); o que um botão de ação faz ("Marcar consulta", "Novo …", "Incluir …", "Alterar cadastro") nunca aparece também como aba, em nenhuma tela. Por isso a agenda médica não tem a aba "Marcar": a marcação é o botão "Marcar consulta" do Dia e da Recepção, os horários livres do quadro e as ações das linhas (#263, `tests/test_ui_conventions.py`).
- Cada app declara **uma** tela no manifesto (`runtime.administration.screens`, `url_name` = `<app>:settings`). O núcleo exige `apps.manage` nessa rota, então ela só leva à primeira aba que a pessoa pode abrir; as abas (`settings/<conceito>/…`) mantêm a autorização própria. É assim que quem gere a agenda sem administrar a organização (a Recepção, por padrão) continua configurando, pelo link explícito da rotina.
- Toda rota de configuração tem nome que começa com `settings` (`settings`, `settings-types`, `settings_prices`…) e responde com o menu de configuração.
- O menu de configuração vem de `settings_base.html`, que liga `settings_area` enquanto o núcleo não o faz sozinho para as telas das apps ([skeleton#1103](https://github.com/alaorneto/skeleton/issues/1103)).

Cada app tem um `settings_page.html` que estende a base e desenha o cabeçalho ("Configuração · <app>") e as abas dos conceitos da app (`link-tabs`): Agenda médica tem Consultório · Profissionais · Salas · Tipos de atendimento · Agendas; Financeiro tem Caixas · Tabela de preços; Prontuário tem Arquivos clínicos · Modelos da clínica · Catálogo de exames; Pacientes tem Cadastro · Importação.

## 2. Uma página, um formulário

- Uma lista mostra os itens e, no cabeçalho, o botão primário "Novo <conceito>" (ícone `plus`), que abre a página do formulário. Nada de formulário de criação sob a lista, nem cartões de formulário um depois do outro.
- Editar tem página própria, aberta pelo nome do item ou por "Editar" na linha. Salvar volta para a lista com a mensagem; "Cancelar" volta sem salvar.
- Formulário recusado devolve a mesma página com status 400 e o erro no campo (`docs/development.md`).
- Todo botão, aba e link de `day-nav` leva ícone antes do rótulo (#277): `{% med_icon "<conceito>" "size-4" %}` quando leva a um conceito, `{% med_action_icon "<ação>" "size-4" %}` quando executa um verbo, sempre o mesmo ícone para o mesmo verbo (lista em `DESIGN.md`, seção Icons). `tests/test_icons.py` reprova o que vier sem.
- Continuam na página, sem formulário de campos: busca e filtro (GET, ou POST de busca para não pôr termo na URL), ações de linha de um clique (`data-reversible` ou confirmação) e os botões de transição (confirmar, chegou, iniciar).
- Exceções, cada uma com motivo em `tests/test_settings_area.py` (`SEVERAL_FORMS`): o editor do atendimento (um fluxo único que salva cada seção e assina), a marcação e a lista de espera (a busca do paciente e a inclusão são dois passos da mesma tela), a conta a receber (itens, pagamento e estorno) e a conta nova (a busca do paciente e a conta).

## 3. A rotina não começa sem a configuração

- Tudo que a rotina exige para funcionar é um passo do assistente "Configuração da clínica", seguido em ordem (equipe, cadastro de pacientes, consultório, profissionais, tipos de atendimento, agendas e horários, prontuário, caixa, preços, contas a pagar).
- Uma tela de rotina sem o pré-requisito diz o que falta (estado vazio), nunca mostra um campo de escolha sem opção. Para quem configura, o estado vazio leva ao passo do assistente ou à página de configuração; para os demais, diz a quem pedir.

## 4. Toda tela abre dentro do orçamento de tempo

O orçamento de tempo das páginas do núcleo ([skeleton#1170](https://github.com/alaorneto/skeleton/issues/1170), [interface do núcleo](https://github.com/alaorneto/skeleton/blob/v0.21.0/docs/ui-design.md#orçamento-de-tempo-das-páginas)) vale para as telas das quatro apps, de rotina e de configuração: cada uma responde no servidor dentro de `SKELETON_REQUEST_BUDGET_MS` (padrão 300 ms). *Tela* é o que a pessoa espera: um `GET` respondido com HTML que não é uma região pedida pelo `site.js`. Regiões, rotas de status, a API, arquivos (`.ics`, impressão em arquivo) e ações `POST` ficam de fora.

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
