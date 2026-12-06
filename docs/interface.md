# Interface: rotina, configuração e formulários

Como as telas da suíte se organizam (epic [#236](https://github.com/alaorneto/medvita-core/issues/236)). A linguagem visual e os componentes são os do núcleo ([interface](https://github.com/alaorneto/skeleton/blob/v0.19.0/docs/ui-design.md)) e do [`DESIGN.md`](../DESIGN.md); as regras conferidas nos templates estão em `docs/development.md` (seção Testes). Este guia diz **onde** cada tela mora e **quantos** formulários ela tem.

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
- Continuam na página, sem formulário de campos: busca e filtro (GET, ou POST de busca para não pôr termo na URL), ações de linha de um clique (`data-reversible` ou confirmação) e os botões de transição (confirmar, chegou, iniciar).
- Exceções, cada uma com motivo em `tests/test_settings_area.py` (`SEVERAL_FORMS`): o editor do atendimento (um fluxo único que salva cada seção e assina), a marcação e a lista de espera (a busca do paciente e a inclusão são dois passos da mesma tela), a conta a receber (itens, pagamento e estorno) e a conta nova (a busca do paciente e a conta).

## 3. A rotina não começa sem a configuração

- Tudo que a rotina exige para funcionar é um passo do assistente "Configuração da clínica", seguido em ordem (equipe, cadastro de pacientes, consultório, profissionais, tipos de atendimento, agendas e horários, prontuário, caixa, preços, contas a pagar).
- Uma tela de rotina sem o pré-requisito diz o que falta (estado vazio), nunca mostra um campo de escolha sem opção. Para quem configura, o estado vazio leva ao passo do assistente ou à página de configuração; para os demais, diz a quem pedir.
