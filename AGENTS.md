# Instruções para agentes: suíte Medvita Core

## Contrato do núcleo

Tudo que é do núcleo (bases de modelo, `TableSpec`, autorização, contexto, auditoria, exclusão, API de serviços, migrations, testes e rastreabilidade) está no `AGENTS.md` do Skeleton, que vale integralmente aqui e não é repetido: <https://github.com/alaorneto/skeleton/blob/v0.46.0/AGENTS.md>. A referência é a tag da release do núcleo instalada (`SKELETON_REF` em `.github/workflows/ci.yml`), que é a versão mínima de `compatibility.skeleton` dos manifestos e do `suite.json` e é atualizada na mesma mudança que sobe a faixa. A documentação do núcleo (`docs/` do mesmo repositório e da mesma referência) completa o contrato. Em divergência entre este arquivo e o do núcleo, vale o do núcleo.

Este arquivo guarda só o que é comum às quatro apps. O que é de uma app está no `AGENTS.md` dela.

## Ordem de leitura

1. `README.md` e este arquivo.
2. `docs/architecture.md`, `docs/access-model.md`, `docs/extension-points.md` e `docs/compliance.md`.
3. `docs/development.md` antes de rodar qualquer comando.
4. O `AGENTS.md` da app em que vai trabalhar e a `docs/spec.md` dela.

## Fronteiras do repositório

- A raiz não é pacote Python. Cada app é um diretório com o nome do pacote e o `manifest.json` na raiz dele: `med_patients`, `med_scheduling`, `med_records`, `med_finance` (árvore e identidades em `docs/architecture.md`).
- Dependências entre as apps só no sentido `med_patients` ← `med_scheduling` ← `med_records`, e `med_finance` sobre pacientes e agenda. A agenda usa a biblioteca `org.skeleton.calendar` e o financeiro a biblioteca `org.skeleton.ledger`. Toda dependência está declarada em `dependencies` do manifesto.
- **Bibliotecas do núcleo não têm telas para o usuário (#247):** `org.skeleton.calendar` e `org.skeleton.ledger` entregam tabelas, serviços, APIs e apenas telas de configuração em **Configurações → Apps**; não aparecem no menu nem têm páginas de membro. Toda função de uso diário da clínica fica nas quatro apps da suíte, e nenhuma app faz `reverse` ou `{% url %}` de rotas de biblioteca (`skeleton_calendar:*`, `skeleton_calendar_me:*`, `skeleton_ledger:*` — conferido por `tests/test_library_routes.py`).
- Uma app só importa de outra o `service_api` dela. O sentido contrário ao da dependência é feito por eventos de domínio do núcleo, pelos registries que cada app exporta no `service_api` e pelos encaixes de interface que cada app declara nas telas (`docs/extension-points.md`).
- O que uma app precisa da instância (chaveiro, email, endereço público, segredo da plataforma) vai em `runtime.requirements` do manifesto dela, com o motivo: o agente confere antes de instalar, atualizar ou retirar. Só o que a app não funciona sem é obrigatório; o resto é `recommended` (`tests/test_instance_requirements.py`).
- `tests/` da raiz guarda os cenários que cruzam apps e `tools/` guarda scripts de desenvolvimento; nenhum deles entra num pacote. `suite.json` é o manifesto da suíte (abaixo) e vai só no `.sksuite`, nunca num `.skapp`.

## A suíte `io.medvita.core`

As quatro apps formam uma [suíte do núcleo](https://github.com/alaorneto/skeleton/blob/v0.46.0/docs/concepts.md#suíte-de-apps): `suite.json` na raiz (`kind: "suite"`, versão, publicador, compatibilidade e membros) e `"suite": "io.medvita.core"` no manifesto de cada app ([criar uma suíte](https://github.com/alaorneto/skeleton/blob/v0.46.0/docs/extending.md#criar-uma-suíte-de-apps)). A suíte é instalada, atualizada e removida inteira, e é publicada com o pacote assinado `.sksuite`, que fixa o digest de cada `.skapp`.

- **Uma versão para todas.** O `suite.json` e os quatro manifestos têm sempre a mesma `version`, escrita só pela automação de versão (o mesmo que `package suite-version` faria); nunca edite a versão de uma app sozinha.
- **Mesmo publicador e mesma faixa.** Toda app tem o `publisher` da suíte (`katua-tech`) e uma `compatibility` que cobre a do `suite.json`.
- **Membros obrigatórios.** Os quatro estão em `members.required`. Um membro opcional nunca é exigido por um obrigatório: a suíte se instala sem os opcionais.
- **Agrupamento e ordem no menu:** pelo sistema de design (`DESIGN.md`, `docs/interface.md`), o trilho agrupa aplicativos **por assunto** (**Atendimento**: Agenda médica, Pacientes, Prontuário; **Gestão**: Financeiro — nunca por suíte; planos, suítes e add-ons ficam em **Configurações › Plano e aplicativos**), mantendo a ordem de trabalho definida em `members.required` (Agenda médica, Pacientes, Prontuário, Financeiro; #312). O assunto é o campo `subject` de cada entrada de `runtime.navigation` no manifesto (núcleo 0.26, `alaorneto/skeleton#1276`): `Atendimento` nas três primeiras, `Gestão` no Financeiro. A ativação não depende dessa ordem (o núcleo reordena por dependência).
- **Integração só pela API de serviços**, com a dependência declarada numa faixa que aceite a versão da suíte (aqui, presa ao minor corrente). Estar no mesmo repositório não libera modelos, `services.py`, forms nem views de outra app.
- **Antes de commitar e de publicar**, os testes de todas as apps e `python -m skeleton.system.packages suite-doctor . --git-ref HEAD` passam (`docs/development.md`).

## Regras da suíte

- **Camadas de uma app:** views e API chamam o `service_api.py`; ele autoriza, monta DTOs e chama `services.py`, que trabalha nos modelos. Views nunca consultam modelo.
- **Acesso por contêiner:** cada app tem um ou dois contêineres (`SecuredRecord` exposto); toda outra tabela é derivada do contêiner (`TableSpec.access_parent`). Regra de serviço além do contêiner só restringe (`docs/access-model.md`).
- **Relações entre apps:** FK `PROTECT` por texto (`"med_patients.Patient"`) para integridade; o dado da outra app é lido sempre pelo serviço dela, nunca pela relação.
- **Dinheiro** em inteiros da menor unidade (`skeleton.common.money`). **Datas** com fuso; DTO em UTC.
- **Texto visível** por gettext com msgid em pt-BR; identificadores, modelos, campos e métodos em inglês.
- **Interface (`DESIGN.md`, `docs/interface.md` e os arquivos de `design/`):** sistema em três camadas — Base Skeleton (neutros, cinco tons de estado fixos, paleta categórica, IBM Plex Sans em caixa de frase, componentes e casco), Tema Medvita (12 tokens de cor: 7 de marca + 5 de identidade teal, logo e nome) e Extensão Medvita (trilho por assunto, três níveis de navegação, componentes de domínio). Só as classes de componente do núcleo e o CSS próprio em `static/<label>/<label>.css`; JavaScript só em arquivo estático e opcional (a página funciona sem ele).
- **Orçamento de tempo das páginas:** toda tela das quatro apps, de rotina e de configuração, responde no servidor dentro de `SKELETON_REQUEST_BUDGET_MS` (300 ms), como as do núcleo. O que pode passar disso (outra app lenta, agregação grande, serviço externo) nunca roda na requisição que desenha a página: vai para uma região adiada (`render_fragment`), uma operação acompanhada, uma ação `POST` que dispara um job, ou um job ([orçamento de tempo das páginas](https://github.com/alaorneto/skeleton/blob/v0.46.0/docs/ui-design.md#orçamento-de-tempo-das-páginas), `docs/interface.md`). O check `skeleton.W062` confere as views; `tests/test_page_budget.py` mede as telas com os dados de demonstração. Todo PR que cria ou muda uma tela confere o orçamento.
- **Navegação, formulários e configuração** (`docs/interface.md`): trilho agrupado por assunto (nunca por suíte), três níveis com forma própria (abas sublinhadas, segmentado, chips de filtro), linha clicável com seta no fim, barra fixa de formulário com grupo à direita terminando na ação primária, quatro níveis de confirmação e Desfazer em 8 s (`Ctrl Z`), cinco estados de tela com esqueleto e assistente "Configuração da clínica" em 4 etapas com subetapas. Cadastros estruturais vivem em `<app>/settings/…` (`runtime.administration.screens`), acessíveis por **Configurações** no pé do trilho ou pela aba **Configuração** da área da app para quem tem permissão (`skeleton.W059` segue impedindo que a entrada raiz de `runtime.navigation` aponte para configuração).
- **Leitura uma vez por requisição:** o que um serviço relê a cada chamada na mesma página (o paciente legível, os arquivos clínicos legíveis, o consultório e o fuso dele, as agendas, os caixas, os passos do assistente) passa pelo `request_memo` do núcleo ([API de serviços](https://github.com/alaorneto/skeleton/blob/v0.46.0/docs/service-api.md)), nunca por um memo próprio em atributo de `request` ou em variável de módulo. Guarda só DTOs congelados, tuplas, `frozenset` e primitivos, depois da autorização do próprio serviço; a chave leva os identificadores da leitura e o `pk` do ator quando a função recebe `actor` de fora de um `service_method`. O núcleo separa por organização, ator e tipo de contexto e zera o memo a cada gravação de registro na requisição (#283).
- **Dados pessoais e de saúde:** campo pessoal em `personal_fields`; conteúdo clínico em `sensitive_fields`. Nenhum dado pessoal ou de saúde em payload de evento, snapshot de notificação, título de evento da agenda, log, mensagem de erro, URL ou nome de arquivo: esses levam `sysid`, código e situação.
- **Busca global** (`docs/extension-points.md#busca-global`): toda app registra no `ready()` os conceitos principais dela, os que a pessoa procura pelo nome ou pelo código, como provedores de busca do núcleo (`<app>/search.py`), um por conceito, com `concept`, `ref` em todo resultado e `resolve` em lote para os acessos recentes (#392), além de gravar `record_recent_access` na tela de detalhe em `GET` bem-sucedido (nunca em `HEAD`, lista ou API). Sinais de contexto (`SearchSignal`, #393, #394) autorizam pelo `service_api` da própria app em lote (até 20 `ref` numa consulta, com `request_memo`), seguem a convenção de pesos dos pontos de extensão e nunca carregam conteúdo clínico, tipo/motivo da consulta nem valor em dinheiro. Conceito novo que se procura pelo nome entra na busca na mesma mudança, com a linha na tabela dos pontos de extensão e o teste de quem acha o quê.
- **Retenção:** nada é apagado fisicamente. Exclusão e anonimização de paciente passam pelas guardas de retenção registradas pelas apps (`docs/compliance.md`).
- **Testes** usam a fixture `skeleton_db` do `conftest.py` da raiz e a `clinic` (organizações A/B da clínica); pré-requisito de outra app nasce pelo serviço público dela.

## Rastreabilidade

O skill `dev-workflow` (`.claude/skills/dev-workflow/`, configurado em `.github/dev-workflow.toml`) vale aqui como no núcleo. Próprio deste repositório:

- Issues e PRs têm a seção "Segurança e contrato do AGENTS.md"; o label `security` marca impacto em isolamento, autorização, dados de saúde, auditoria ou segredos.
- As quatro apps andam num só trem de versão, a versão da suíte: a automação escreve o mesmo número no `suite.json` e nos quatro manifestos e prende ao minor corrente as faixas entre elas. Ninguém edita `version` nem o changelog.
- Um PR por epic; cada epic parte da branch do anterior enquanto o anterior não está na `main`.

## Proibido

- Copiar código do núcleo para o repositório, ou importar módulo do núcleo fora das superfícies públicas (o check W019 aponta).
- Abrir `system_context` num serviço de app, usar SQL cru ou relação reversa sem filtro.
- Excluir fisicamente qualquer registro.
- Acrescentar biblioteca de terceiros sem issue própria.
