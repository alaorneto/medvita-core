# Desenvolvimento

Como preparar o ambiente, rodar os testes e criar migrations das quatro apps. As regras de implementação estão no `AGENTS.md`; este guia é só o procedimento.

## Ambiente

```text
medvita-core/         <- raiz do repositório git; não é pacote Python
  .venv/              <- virtualenv só deste repositório, com o núcleo instalado
  med_patients/  med_scheduling/  med_records/  med_finance/   <- um pacote por app
```

O núcleo entra no virtualenv como pacote instalado, nunca por cópia de código. Ele vem dos wheels anexados a uma release publicada do Skeleton; a tag está em `SKELETON_REF` no `.github/workflows/ci.yml` (hoje `v0.37.0`). Desde a `v0.21.0` o núcleo depende da biblioteca de protocolo (`skeleton-protocol`), que não está no PyPI: o wheel dela vem da mesma release, na versão que o `SHA256SUMS` da release lista (na `v0.37.0`, `skeleton_protocol-0.20.0`). Por isso a instalação pela URL do git (`django-skeleton @ git+…`) não resolve mais:

```bash
uv venv --python 3.14 .venv
release=https://github.com/alaorneto/skeleton/releases/download/v0.37.0
uv pip install --python .venv/Scripts/python.exe "$release/django_skeleton-0.37.0-py3-none-any.whl" "$release/skeleton_protocol-0.20.0-py3-none-any.whl"
uv pip install --python .venv/Scripts/python.exe pytest==9.2.0 pytest-django==4.14.0 pytest-xdist==3.8.0 ruff==0.17.4
```

Num shell POSIX, `SKELETON_REPOSITORY=alaorneto/skeleton SKELETON_REF=v0.37.0 bash tools/install_core.sh` faz o mesmo no Python do `PATH`, conferindo os dois wheels contra o `SHA256SUMS` (é o que o CI usa).

Para ler o código do núcleo, use o que está instalado em `.venv/Lib/site-packages/skeleton/` ou um clone do Skeleton na mesma tag.

## Variáveis

`tools/devenv.py` imprime as variáveis de desenvolvimento, com os caminhos absolutos calculados:

```bash
eval "$(python tools/devenv.py)"
```

No PowerShell: `python tools/devenv.py --powershell | Invoke-Expression`.

| Variável | Valor |
|---|---|
| `DJANGO_SETTINGS_MODULE` | `skeleton.testing.host.settings`: o projeto hospedeiro do núcleo, sem `config/` |
| `SKELETON_DEV_APPS` | os quatro pacotes, na ordem de carga: `med_patients`, `med_scheduling`, `med_records`, `med_finance` |
| `SKELETON_BUNDLED_APPS` | `calendar,ledger`: as apps first-party de que a agenda e o financeiro dependem |
| `SKELETON_TEST_ALLOW_SCHEMA_RESET` | `1`: autoriza recriar o schema do banco de teste |
| `TEST_DATABASE_URL` | banco de teste com a role `skeleton_runtime` (asserções) |
| `TEST_MIGRATION_DATABASE_URL` | o mesmo banco com a role `skeleton_owner` (migrations) |
| `SKELETON_TEST_PG_DUMP` | opcional: caminho do `pg_dump` da mesma versão do servidor |
| `SKELETON_TEST_TEMPLATE_CACHE` | opcional: diretório do cache do template (padrão `var/test-template-cache`); `0` desliga |
| `SKELETON_TEST_SCHEMA_REUSE` | opcional: `0` recria o schema em todo teste, sem reaproveitamento |

As duas URLs têm senha: ficam no ambiente ou num `.env` na raiz, que o Git ignora e que os settings do hospedeiro leem. O script nunca as imprime.

## Banco de teste

O nome do banco termina em `_skeleton_test`, as migrations rodam como `skeleton_owner` e toda asserção roda como `skeleton_runtime`. Para provisionar num PostgreSQL que você administra, a partir do SQL que o núcleo distribui:

```bash
SKELETON_TEST_ADMIN_DATABASE_URL=postgres://postgres:<senha>@127.0.0.1:5432/postgres \
SKELETON_TEST_OWNER_PASSWORD=<senha do owner> SKELETON_TEST_RUNTIME_PASSWORD=<senha do runtime> \
python -m skeleton.testing.database provision --database med_skeleton_test
```

Para rodar em paralelo (`-n N`), provisione também um banco por worker: `med_gw0_skeleton_test` até `med_gw<N-1>_skeleton_test`. A fixture `skeleton_db` do `conftest.py` da raiz escolhe o banco do worker sozinha.

O bootstrap do Skeleton 0.34 instala `pg_trgm` no schema `public`. Use um servidor com os módulos contrib e reprovisione os bancos de teste antigos.

O script `dev_postgres.py` da pasta `tools` de um clone do Skeleton sobe um servidor descartável (sem Docker) com `local_skeleton_test` e um banco por worker (`--workers 8`); `python tools/dev_postgres.py env` mostra as URLs a copiar para o `.env`. Se o PostgreSQL embutido vier sem `pg_trgm`, defina `SKELETON_TEST_POSTGRES_BIN` com o diretório de binários de uma instalação completa antes de criar o servidor descartável.

A fixture usa o cache do template e o reaproveitamento do schema do kit de testes do núcleo (`skeleton.testing.schema`, #369):

- **Cache do template entre execuções.** O `pg_dump` do schema migrado fica em `var/test-template-cache` (ignorado pelo Git). A chave cobre as quatro apps, `tests/apps`, o `conftest.py`, as versões do núcleo, das bibliotecas, do PostgreSQL e do `pg_dump`, as apps instaladas e as variáveis `SKELETON_*`. Editar só testes mantém o cache; editar uma app migra de novo. Sem o template no cache, um worker migra e os outros esperam por ele. `SKELETON_TEST_TEMPLATE_CACHE=0` desliga o cache e qualquer outro valor muda o diretório; no CI, cada job usa um diretório vazio, e por isso migra uma vez.
- **Reaproveitamento do schema entre testes.** Antes de cada teste, o kit apaga como `skeleton_owner` as linhas que o teste anterior gravou, devolve as sequências e confere que nada mais mudou. Uma mudança de estrutura, de linha semeada pelas migrations, um erro ou uma dúvida dá a recriação do schema a partir do template, e um teste que parte de outro template (outro retrato, abaixo) também. `SKELETON_TEST_SCHEMA_REUSE=0` recria o schema em todo teste.

A execução termina com uma linha de quantos schemas foram migrados, lidos do cache, recriados e reaproveitados, e dos motivos de cada recriação. Sem `pg_dump`, ou com `MED_TEST_SCHEMA_TEMPLATE=0`, cada teste migra do zero, como a fixture do núcleo.

Retratos (#252): o primeiro teste de um worker que monta a `clinic`, e depois um fixture simples feito só sobre ela (`ready(clinic)`, depois `chart(ready)`), guarda um `pg_dump` do schema logo depois de cada um e uma cópia do valor. Os testes seguintes do worker que pedem o mesmo fixture partem desse retrato e recebem uma cópia do valor, sem rodar o fixture. Cada teste continua começando exatamente do schema e das linhas do retrato, que é mais um template do kit: o schema é recriado a partir dele, ou reaproveitado quando o teste anterior partiu do mesmo retrato. Entra no retrato só o fixture de escopo de função, sem `yield`, sem `params` e cujo único argumento é o elo anterior, e só quando nada antes dele no teste mexe no banco ou no relógio (`tests/snapshots.py`); o resto roda como sempre. Um `ready` que precisa de estado fora do banco (`override_settings`, `monkeypatch`, arquivos) pede esse fixture ou usa `yield`, e fica fora do retrato. `MED_TEST_SNAPSHOTS=0` desliga os retratos.

## Comandos

Todos a partir da raiz, com o virtualenv e as variáveis carregados.

| Para | Comando |
|---|---|
| Checks do Django e do núcleo | `python tools/system_checks.py`: o `django check --fail-level WARNING` que tolera só o `skeleton.W063` (as apps de `SKELETON_DEV_APPS` declaram a suíte, que só existe numa instalação) |
| Criar migration | `python -m django makemigrations <label>`, depois `python -m django record_infrastructure <label> --write`, depois `migrations.leaves` do manifesto |
| Conferir que não falta migration | `python -m django makemigrations --check --dry-run` |
| Testes de uma app | `python -m pytest med_patients/tests -q` |
| Suíte inteira | `python -m pytest -q -n auto --dist loadfile` (`loadfile` monta o retrato de cada módulo uma vez por worker) |
| Uma fatia da suíte, como no CI | `python -m pytest -q -n 4 --dist loadfile --shard 1/4` |
| Lint | `ruff check .` e `ruff format --check .` |
| Diagnóstico da suíte | `python -m skeleton.system.packages suite-doctor . --git-ref HEAD`: o `suite.json`, a mesma versão e o mesmo publicador nos quatro manifestos, as faixas e o `package doctor` de cada app (só enxerga o que está commitado; sem `--git-ref`, reprova o `.gitattributes` de cada app, que é `export-ignore`). Passa antes de cada commit |
| Diagnóstico de um pacote | `python -m skeleton.system.packages doctor med_patients --git-ref HEAD` |

Se `python -m django <comando>` não achar um comando do núcleo com os settings do hospedeiro, é defeito a relatar, não a contornar copiando um `manage.py`.

## Servidor de desenvolvimento

O hospedeiro dos testes não serve páginas. Para navegar nas apps, use um clone do Skeleton como projeto e carregue os quatro pacotes por `SKELETON_DEV_APPS` (as mesmas variáveis acima, com `DJANGO_SETTINGS_MODULE=config.settings.development` e um `DATABASE_URL` de desenvolvimento), depois `python manage.py migrate` e `python manage.py runserver`. O `SKELETON_DEV_APPS` só vale nos perfis de desenvolvimento e teste.

## Versão

Ninguém edita `version` do `suite.json`, dos manifestos nem o `CHANGELOG.md`: a automação do `dev-workflow` escreve o mesmo número no `suite.json` (a versão da suíte `io.medvita.core`), nos quatro manifestos, no `theme.json` e nas faixas entre as apps (`.github/dev-workflow.toml`, `[[versioning.files]]`), o mesmo que `package suite-version` faria, e o `suite-doctor` confere. O `suite-version` do núcleo recusa uma versão que as faixas entre as apps, presas ao minor corrente, deixariam de aceitar; por isso a automação, que reescreve essas faixas junto, é quem versiona. O trem começa em 0.0.0; a primeira release sai 0.1.0.

## CI

`.github/workflows/ci.yml` roda em todo PR e push na `main`:

| Job | O que faz |
|---|---|
| `lint` | `ruff check .` e `ruff format --check .` |
| `test` | Em Python 3.12 e 3.14, oito fatias cada (`--shard I/8`: arquivos inteiros, equilibrados pelo custo, que juntos são a suíte; `tests/shards.py`). PostgreSQL 16 de serviço com os dados em `tmpfs`; instala os wheels do núcleo e da biblioteca de protocolo anexados à release `SKELETON_REF`, conferidos pelo `SHA256SUMS` (`tools/install_core.sh`); provisiona `ci_skeleton_test` e um banco por worker; na primeira fatia, `tools/system_checks.py` (o `django check --fail-level WARNING`, tolerando só o `W063`) e `makemigrations --check`; `pytest -n 4 --dist loadfile`. Para mudar o número de fatias, mude a lista `shard` e `SHARDS` juntos |
| `packages` | `package suite-doctor . --git-ref HEAD`, validação do tema e ensaio de publicação: `build-suite` (quatro `.skapp` e o `.sksuite`), o índice formato 4 e o mesmo índice reassinado sem a suíte no formato 2, o caminho de emergência `INDEX_SIGNED_SUITES: "no"` ([publicação](releasing.md#ensaio)) |
| `CI` | agregador: falha se qualquer job falhar. É o check que o ruleset da `main` exige, ao lado de "Verificação do PR" |

Trocar o núcleo é uma mudança própria: suba na mesma mudança `SKELETON_REF` no `ci.yml` e no `publish.yml`, a faixa `compatibility.skeleton` dos manifestos e da suíte (quatro apps, `suite.json`, tema Medvita em `med_patients/themes/medvita/theme.json` e `tests/apps/med_example/manifest.json`; piso na versão da tag, teto no minor seguinte), as faixas de `org.skeleton.calendar` e `org.skeleton.ledger`, que acompanham a versão do núcleo, e os links fixados na tag (`AGENTS.md` da raiz, guia de implantação, documentação geral e `docs/service-api.md` de cada app).

## PRs empilhados

Um epic com várias issues pode sair em PRs empilhados: a base de cada PR é a branch do anterior. O GitHub só fecha as issues citadas com `Closes`, `Fixes` ou `Resolves` quando o PR entra na branch padrão, então `.github/workflows/close-stacked-issues.yml` fecha as issues no merge de um PR empilhado, comenta em que PR e branch a entrega entrou e reconcilia o epic pai. `Refs #N` não fecha. O workflow dispara no evento `pull_request` (`closed`), com o código da branch de destino; o GitHub bloqueia `pull_request_target` em repositórios públicos desde 2026-12-02. Como a definição do workflow vem do PR combinado com a sua base, um PR empilhado aberto antes de uma mudança nele só a recebe quando a base a tiver. Num PR de fork o job é pulado, porque o token seria somente leitura.

Mesclar um PR empilhado leva o código só para a branch de base. Para ele chegar à `main`, mescle a pilha de baixo para cima, apagando a branch de cada PR depois do merge (o GitHub então muda a base do PR seguinte para a `main`), ou abra no fim um PR da branch do topo para a `main`.

## Testes

| Fixture (`conftest.py` da raiz) | O que entrega |
|---|---|
| `skeleton_db` | O banco isolado da seção acima, com o schema recém-migrado (ou o retrato da `clinic` e do `ready` do teste) e as asserções na role runtime |
| `clinic` | As organizações A e B com as quatro apps, `skeleton_calendar` e `skeleton_ledger` abertas e ativas; em cada uma, `admin` (dono), `reception`, `doctor` e `finance`, e os grupos dos perfis da suíte com as pessoas neles: Recepção (`reception`), Profissional de saúde (`professionals`) e Médico (`physicians`) com o `doctor`, Financeiro (`finance`) e Administrador da clínica (`clinic_admins`) com o `admin` (`clinic.a.groups["reception"]` etc.). `clinic.as_user(user, organization)` abre o contexto de requisição do ator. Nenhum contêiner: cada app cria os seus pelo próprio `setup` |

Regras:

- Pré-requisito de outra app se cria pelo serviço público dela (um paciente num teste da agenda nasce de `PatientService().create(...)`), nunca por `Model.objects.create` de outra app.
- Testes de leitura dividem um preparo com `subtests`. Nada de `sleep`, porta fixa, arquivo fora de `tmp_path` ou dependência de ordem: a suíte roda em paralelo.
- Toda asserção de isolamento roda na role runtime.
- A interface segue as regras do núcleo ([interface](https://github.com/alaorneto/skeleton/blob/v0.37.0/docs/ui-design.md)) e o `tests/test_ui_conventions.py` as confere nos templates e no CSS das quatro apps (#125): estado por `status_badge` e marcador por `marker` (cada app mapeia o próprio código para um código do núcleo de mesmo tom), lista vazia, aviso e erro pelos componentes, data por `moment`, toda tabela com `table-stack` e `data-label` (a que só rola leva antes `{# table-scroll only: <motivo> #}`), fora de `.card` e com a linha vazia do núcleo no fim do laço, com o ícone do conceito na forma `icon="<conceito>"|concept_icon app_icon_markup="<conceito>"|med_icon_shapes` (o `skeleton.W069` do núcleo reprova a tabela fora do formato, e `tests/test_icons.py` a forma do ícone), ação destrutiva nunca em botão neutro, e CSS das apps só com tokens `--color-*` e `--mv-*`, sem cor fixa. `tests/test_print_styles.py` confere que a impressão esconde só a navegação.
- Toda tela das apps abre dentro do orçamento de 300 ms do núcleo (`docs/interface.md`, seção 4): `tests/test_page_budget.py` percorre as telas com os dados de `tools/demo_data.py` e falha com a pessoa, a rota e o tempo da que passar. `python -m pytest tests/test_page_budget.py -q -s` mostra as mais lentas, para a evidência de um PR que mexe em tela.
- Formulário recusado (#158): a view devolve a mesma página com o formulário ligado ao POST e status 400, nunca mensagem flash com redirecionamento. O erro vai para o campo: `apply_service_errors(form, error)` da app põe cada chave do `InvalidInput` no campo de mesmo nome, e o `SERVICE_KEYS` do `forms.py` da app (ou o `aliases` da chamada) traduz a chave do serviço que tem outro nome no formulário (`duration_minutes` → `duration`, `writer_group_ids` → `writer_groups`, `items.<n>.<campo>` → o campo da linha n da conta). O que não é de um campo vai para o topo (`form.add_error(None, ...)`). A página inclui `form-errors.html` (o resumo com um link por campo) e desenha os campos com o `_fields.html` da app, que leva os grupos de radio e checkbox em `fieldset` e deixa os erros gerais só no resumo. Fica de fora a revisão desatualizada (`stale_revision`), que redireciona de propósito para ninguém salvar por cima do que não viu. Nenhum formulário usa `novalidate`: a suíte segue o núcleo, e o navegador valida obrigatório, tamanho, faixa e data incompleta antes do servidor (`tests/test_ui_conventions.py` reprova).
- Um formulário lógico por `<form>` (#194): como o navegador pede todo campo `required` de um `<form>` antes de qualquer botão dele, um campo obrigatório de outra ação (o arquivo do anexo, por exemplo) vai num `<form>` próprio, fora do formulário principal, como o "Pedir exames" do editor do atendimento. O cliente de teste não aplica o `required` do HTML; `tests/test_form_attributes.py` renderiza uma página de cada template cujo `<form>` tem mais de um botão (e falha se aparecer um template novo assim fora da lista) e reprova o campo obrigatório que divide o `<form>` com campo de outro formulário. Para exercitar uma tela como o navegador, `med_records/tests/browser.py` envia só o `<form>` do botão, com os campos como foram desenhados, e recusa o envio com campo obrigatório vazio.
- Ícones (#144): o template escreve o conceito, nunca o ícone: `{% load med_icons %}{% med_icon "encounter" "size-4" %}` (conceito da suíte ou do núcleo) e `{% med_action_icon "trash" %}` (ação). Para um conceito novo: baixe o SVG do Tabler Icons na tag v3.52.0, extraia só a geometria (`path`, `circle`, `rect`, `line`) para `ICON_SHAPES` e acrescente o par em `MED_CONCEPT_ICONS`; aba, painel e botão de outra app levam o conceito no campo `icon` do registro. `tests/test_icons.py` reprova dois conceitos com o mesmo ícone (também contra o núcleo), ícone sem traçado ou sem uso e template que escreve o nome do ícone. O ícone de cada app no menu do núcleo é `<app>/icons/menu.svg` (`icon_svg` na entrada de `navigation` do manifesto): a mesma geometria do conceito da página de entrada da app em `ICON_SHAPES`, conferida pelo mesmo teste; o núcleo reprova pelo `skeleton.E051` do `django check` o SVG fora do formato de traço dele ou igual ao de outra app. `icon.svg` na raiz é a marca da suíte, declarada em `icon` do `suite.json`; o `suite-doctor` a valida no mesmo formato de traço.
- O código das apps e os testes delas importam do núcleo só as superfícies públicas (o check W019 aponta o resto). `tests/support.py` é a exceção: monta pessoas, organizações e grupos com as funções de provisionamento que o próprio kit do núcleo usa, porque o kit ainda não tem um helper público para isso. Ele não entra em pacote nenhum.
