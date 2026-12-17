# Evidência de testes

Só testes realmente executados, com comando, ambiente e resultado. Serviço indisponível é bloqueio de verificação, nunca aprovação por inferência. Cada epic acrescenta uma seção.

## Epic A: fundação (2026-11-17)

Local: Windows 11, Python 3.14, núcleo instalado do commit `f38c9a0`, PostgreSQL descartável do `dev_postgres.py` de um clone do núcleo, asserções na role runtime.

- `python -m pytest -q -n 4` → 40 passed, 3 subtests passed em 55 s.
- `python -m django check --fail-level WARNING` → sem problemas.
- `package doctor <pacote> --git-ref HEAD` nos quatro → `problems: []`.
- CI do PR alaorneto/medvita-core#50: lint, test (3.12 e 3.14), packages e CI verdes. Prova de reprovação: alaorneto/medvita-core#51 (fechado sem merge), run 44152427229 com `test_ci_must_fail` falhando.

## Epic B: `med_patients` (2026-11-17)

Mesmo ambiente.

- `python -m pytest -q -n 4` → suíte inteira verde (ver o PR do epic para o número final).
- `python -m django check --fail-level WARNING` e `makemigrations --check` → limpos.
- `tools/service_reference.py --check` e `tools/sync_leaves.py --check` → em dia.
- Contrato de tabela derivada do núcleo (`assert_derived_access_contract`) para `Patient`, `PatientGuardian` e `PatientCoverage`.

## Epic C: `med_scheduling` (2026-11-17)

Mesmo ambiente.

- `python -m pytest -q -n 4` → suíte inteira verde (número final no PR do epic).
- Contrato de tabela derivada do núcleo para `Professional`, `Room`, `AppointmentType`, `AvailabilityRule`, `ScheduleBlock` e `WaitlistEntry`; `Appointment` por testes próprios de autorização, isolamento A/B e observação (o preparo do kit não cria paciente).
- `med_scheduling/tests/unit/test_slots.py` e `test_transitions.py` (sem banco); páginas e API em `test_views.py` e `test_api.py`, com varredura de script inline, `style=` e `on*`.
- `python -m django check --fail-level WARNING`, `makemigrations --check`, `tools/service_reference.py --check` e `tools/sync_leaves.py --check` → limpos.

## Epic D: `med_records` (2026-11-17)

Mesmo ambiente.

- `python -m pytest -q -n 4` → suíte inteira verde (número final no PR do epic).
- Contrato de tabela derivada do núcleo, em `tests/test_derived_contracts.py` (a raiz monta o paciente que as tabelas exigem), para `PatientChart`, `Encounter`, `EncounterSection`, `Allergy`, `Medication`, `EntryTemplate`, `ClinicalDocument` e `AccessLog`, e também para `Appointment` da agenda.
- Contrato de selo do núcleo (`assert_sealed_contract`) para `Encounter` (com as seções) e `ClinicalDocument`.
- Validação de seções e troca de marcadores sem banco (`med_records/tests/unit`); páginas e API em `test_views.py` e `test_api.py`, com varredura de script inline, `style=`, `on*`, título sem o nome do paciente e `Cache-Control: no-store`.
- `python -m django check --fail-level WARNING`, `makemigrations --check`, `tools/service_reference.py --check` e `tools/sync_leaves.py --check` → limpos.

## Epic E: `med_finance` (2026-11-17)

Mesmo ambiente.

- `python -m pytest -q -n 4` → suíte inteira verde (número final no PR do epic).
- Contrato de tabela derivada do núcleo, em `tests/test_finance_contracts.py`, para `PriceItem`, `CashSession`, `CashMovement`, `Charge`, `ChargeItem`, `Payment`, `Receipt` e `ReceiptVoid`; contrato de selo para `Receipt`.
- Integração com o livro contábil provada pelos serviços do livro: título por conta, baixa por pagamento com estorno, lançamento por suprimento e sangria, saldo da conta de dinheiro igual ao resumo do dia.
- Valor por extenso sem banco (`med_finance/tests/unit`); páginas e API em `test_views.py`, com varredura de script inline, `style=` e `on*`.
- `python -m django check --fail-level WARNING`, `makemigrations --check`, `tools/service_reference.py --check` e `tools/sync_leaves.py --check` → limpos.

## Epic F: integração (2026-11-17)

- `tests/test_clinic_journey.py`: o dia inteiro da clínica pelos serviços públicos (cadastro, marcação, chegada, atendimento assinado, atestado, conta da consulta, Pix e dinheiro, recibos, fechamento do caixa), seguido da varredura de privacidade: nenhum nome, CPF, telefone, queixa ou alergia do cenário em eventos de domínio, evento do calendário, título do livro, auditoria (redigida) ou logs.
- `tests/test_isolation_matrix.py`: matriz papel × registro, organização B sem nada da A, escrita pelos contêineres, apps desligadas e paciente com registros não excluído.
- `tests/apps/med_example/tests/test_extension_points.py`: cada ponto de extensão das quatro apps usado por uma quinta app sem alterá-las.
- `med_patients/tests/test_clinic_setup.py` e `tests/test_demo_data.py`: a lista de configuração da clínica e o script de demonstração (roda uma vez; recusa fora de desenvolvimento e teste).
- Não rodou: o roteiro manual do guia de implantação num banco limpo, até a primeira consulta marcada; ele depende de um servidor com os pacotes instalados.

## Núcleo v0.3.0 (2026-11-21)

Local: Windows 11, Python 3.14, núcleo instalado da tag `v0.3.0` (commit `ce12e0c`), PostgreSQL descartável do `dev_postgres.py` de um clone do núcleo, asserções na role runtime.

- `python -m django check --fail-level WARNING` → sem problemas; `makemigrations --check --dry-run` → nada pendente.
- `python -m pytest -q -n 4` → 296 passed, 223 subtests passed.
- `package doctor <pacote>` nos quatro, sobre um commit da árvore de trabalho → `problems: []`.
- `tools/sync_leaves.py --check`, `tools/service_reference.py --check`, `ruff check .` e `ruff format --check .` → limpos.
- `/platform/appearance/` resolve (`platform:appearance`) e `appearance show` responde com a marca padrão num banco migrado.

## Núcleo v0.4.0 (2026-11-22)

Local: Windows 11, Python 3.14, virtualenv próprio com o núcleo instalado da tag `v0.4.0` (commit `bda8a10`), PostgreSQL local descartável, asserções na role runtime. A árvore é a ponta da pilha dos epics #73, #74 e #75 (até a #85), só com as referências ao núcleo trocadas.

- `python -m django check --fail-level WARNING` → sem problemas (nenhum uso de superfície não pública); `makemigrations --check --dry-run` → nada pendente.
- `python -m pytest -q -n auto` → 439 passed, 692 subtests passed em 566 s.
- `tools/sync_leaves.py --check`, `tools/service_reference.py --check`, `ruff check .` e `ruff format --check .` → limpos.
- `package doctor <pacote> --git-ref HEAD` nos quatro, sobre o commit desta troca (antes de acrescentar esta linha) → `"ok": true`, `problems: []`.

## Núcleo v0.5.0 (2026-11-23)

Local: Windows 11, Python 3.14, virtualenv próprio com o núcleo instalado da tag `v0.5.0` (commit `2c27873`), PostgreSQL descartável do `dev_postgres.py` de um clone do núcleo, asserções na role runtime. A árvore é a #104 com as referências ao núcleo trocadas (#106).

- `python -m django check --fail-level WARNING` → sem problemas; `makemigrations --check --dry-run` → nada pendente.
- `python -m pytest -q` (em série) → 443 passed, 705 subtests passed, 1 erro de preparo em 1881 s: `test_slots_and_bookings_follow_the_kinds_of_the_period` achou o schema sem `sk_access_role` ao começar; o arquivo `med_scheduling/tests/test_period_kinds.py` rodado de novo → 7 passed, 31 subtests passed.
- Em paralelo (`-n 8`) o banco local recusou a recriação do schema por worker (`pg_namespace_nspname_index`) com o núcleo v0.4.0 e com o v0.5.0 igualmente: é do ambiente local, não da troca. A execução paralela fica com o CI do PR.
- `tools/sync_leaves.py --check`, `tools/service_reference.py --check`, `ruff check .` e `ruff format --check .` → limpos.
- `package doctor <pacote> --git-ref HEAD` nos quatro, sobre o commit da troca (antes desta seção) → `"ok": true`, `problems: []`.

## Núcleo v0.6.0 (2026-11-23)

Local: Windows 11, Python 3.14, virtualenv próprio com o núcleo instalado da tag `v0.6.0` (commit `4975493`), dois PostgreSQL descartáveis do `dev_postgres.py` de um clone do núcleo, um por metade da suíte, asserções na role runtime. A árvore é a `main` com as referências ao núcleo trocadas (#109).

- `python -m django check --fail-level WARNING` → sem problemas; `makemigrations --check --dry-run` → nada pendente.
- `python -m pytest med_scheduling -q -n 4` → 189 passed, 574 subtests passed em 456 s.
- `python -m pytest med_patients med_records med_finance tests -q -n 4` → 271 passed, 138 subtests passed em 500 s. Juntas, as duas cobrem a suíte inteira, sem nenhuma mudança de código.
- O paralelismo funciona com um servidor só para a execução: as falhas de recriação do schema por worker (`pg_namespace_nspname_index`) da troca anterior vinham de outra execução usando o mesmo servidor ao mesmo tempo.
- `package doctor <pacote> --git-ref HEAD` nos quatro, sobre o commit da troca → `"ok": true`, `problems: []`.

## Núcleo v0.8.0 (2026-11-24)

Local: Windows 11, Python 3.14, virtualenv próprio com o núcleo instalado da tag `v0.8.0` (commit `180be43`), um PostgreSQL descartável do `dev_postgres.py` de um clone do núcleo, só desta execução, asserções na role runtime (#116).

- Mudança do núcleo que tocou a suíte: desde a `v0.7.0` a agenda e o livro contábil são bibliotecas first-party com estado derivado (alaorneto/skeleton#792). Os testes deixaram de abri-las e de desligá-las diretamente: elas seguem as apps que dependem delas, e os dois testes que desligavam a biblioteca agora desligam a app e conferem que a biblioteca fecha junto.
- O argumento `NotificationType(templates=...)`, removido na `v0.7.0`, não era usado pela suíte.
- `python -m django check --fail-level WARNING` → sem problemas; `makemigrations --check --dry-run` → nada pendente.
- `python -m pytest -q -n 8` → 467 passed, 712 subtests passed em 716 s.
- `ruff check .` e `ruff format --check .` → limpos.

## Publicação e instalação limpa da v0.2.0 (2026-11-29, #49)

**Publicação.** `gh workflow run publish.yml -f tag=v0.2.0` (run 46314130211, núcleo `v0.8.0`, o que a tag fixa) → sucesso. Anexados à release: os quatro `.skapp`, `index.json`, `medvita-theme-0.2.0.zip` e `katua-tech.pub.pem`. O job validou cada pacote (`tools/check_package.py` e `package validate` com o trust store) e montou o índice assinado. O log da execução foi inspecionado: nenhuma ocorrência de `PRIVATE KEY`. A chave pública anexada é idêntica à variável `SKAPP_PUBLIC_KEY`.

**Ambiente da instalação limpa.** WSL Debian 13, CPython 3.14.4 (python-build-standalone, pelo `uv`; o alvo do lock e do pacote de release do núcleo é `cp314-manylinux_2_28_x86_64`), PostgreSQL 17 num cluster próprio provisionado com o `deploy/postgres/bootstrap.sql` do núcleo, Redis 8 do Debian, perfil `config.settings.production`. O projeto base é o `manage.py`, `config` e `applications` da tag `v0.8.0` do núcleo; o núcleo e o agente vieram dos assets da release `v0.8.0` do núcleo, conferidos pelo `SHA256SUMS` dela, e nunca do PyPI (lá o nome `django-skeleton` é de outro projeto). Backend diretório do agente, com um script de supervisor que reinicia o gunicorn no release pedido.

**Pacotes** (assets da release `v0.2.0`, trust store só com a chave `katua-tech` tirada da variável do repositório):

| Pacote | SHA-256 | Arquivos | `validate` |
|---|---|---|---|
| `med_patients-0.2.0.skapp` | `1224f702a61309d5e45502606cee11fd7a74485e66cecf388bd34e3b93e8e019` | 88 | `trusted: true` |
| `med_scheduling-0.2.0.skapp` | `fbe3cb15cd3fe99989c286882cd1d1a790bd36918411dd3d93a7c35ce0d0a207` | 124 | `trusted: true` |
| `med_records-0.2.0.skapp` | `9326c450cd2ee4ad88adbc3d4fb2b644259e42cff695f0bfde9dc7536e51b96e` | 97 | `trusted: true` |
| `med_finance-0.2.0.skapp` | `86c10b49ccdc990e238f5e74bfdacbc37a8f895aed83c14e731b4a24aee30fc2` | 82 | `trusted: true` |

- `package extract` de cada um num diretório novo: nenhum `AGENTS.md`, `.gitattributes`, `tests/apps/` nem arquivo da raiz; cada pacote leva só os próprios testes.
- `package validate` com outra chave no lugar de `katua-tech` → recusado.

**Instalação** (guias de [deployment](https://github.com/alaorneto/skeleton/blob/v0.8.0/docs/deployment.md) e de [atualização](https://github.com/alaorneto/skeleton/blob/v0.8.0/docs/updates.md) do núcleo `v0.8.0`):

1. Base: `migrate`, `sync_table_catalog` (125 tabelas) e `check_skeleton_schema` (válido) com a role owner; `skeleton-deployment-agent initialize --inventory {"apps":[]} --core-package django-skeleton-0.8.0.skapp` → geração 0, núcleo `installed`.
2. Web e `serve` no ar; `/health/live/` e `/health/ready/` → 200.
3. `upload` dos quatro pacotes (o digest devolvido é o SHA-256 acima), `preview install` com os quatro → plano `install` com os quatro em 0.2.0, publicador `katua-tech`, núcleo 0.8.0, 70 migrations, janela de manutenção.
4. `submit` → a primeira execução terminou `failed` com `worker_release_mismatch`: o script de supervisor do ensaio dependia de `$HOME`, que o agente não repassa aos comandos, e o web não reiniciou no release novo. Corrigido o script, com o daemon parado, `recover <operação> complete` → `state=succeeded`, `stage=ready`, `traffic_released=true`. A falha foi do ensaio, não dos pacotes.
5. `/health/release/` → `{"status": "ok", "generation": 1, "core": {"version": "0.8.0", "origin": "installed", ...}}`; o inventário lista as quatro apps `installed`; manutenção liberada.
6. Organização nova ("Clínica Ensaio") com o dono criado pelo serviço do núcleo; `manage.py set_app_availability <app> --mode all --enable clinica-ensaio` nas quatro, em ordem de dependência → "enabled in 1" em cada uma.
7. Lista de configuração da clínica (`PatientService.setup_steps`, como o dono): `med_patients.registry`, `med_scheduling.practice`, `med_records.archives` e `med_finance.desk`, os quatro pendentes, como deve ser numa organização nova.
8. `check_skeleton_schema` → válido; `check --deploy` → só os avisos W035 (`SKELETON_PUBLIC_URL` vazio) e W049 (prefixo do cache), que são da configuração do ensaio.

Não rodou: a interface no navegador (o perfil de produção exige HTTPS e MFA do administrador) e o backend Compose do agente, que o núcleo diz não ser coberto por um ensaio em diretório.

## Núcleo v0.12.0 e os formulários sobre a grade (2026-11-29, #165)

Local: Windows 11, Python 3.14, virtualenv com o núcleo instalado da tag `v0.12.0`, PostgreSQL descartável do `dev_postgres.py` de um clone do núcleo, asserções na role runtime.

- Só com a subida do núcleo (#169, commit `05fc340`, numa worktree com bancos próprios): `python -m pytest -q -n 8` → 897 passed, 818 subtests passed em 748 s, sem mudança de código das apps.
- `python -m django check --fail-level WARNING` → sem problemas; `makemigrations --check --dry-run` → nada pendente; `package doctor <pacote> --git-ref HEAD` nos quatro → `ok`.
- Com as marcas (#163) e a grade e a leitura (#162): `python -m pytest -q -n 8` → 968 passed, 818 subtests passed em 694 s.
- `tests/test_form_marks.py` falha com a frase "Campos com * são obrigatórios." de volta no `form.html` e com "(opcional)" num grupo obrigatório do `_choices.html` (conferido com a mudança desfeita em seguida).
- `ruff check .` e `ruff format --check .` → limpos.
- Não rodou: o smoke no navegador a 1280 px, num cartão estreito e a 375 px.

## Fonte GitHub da v0.3.0 (2026-11-30, #171)

Depois do merge do #172. O código do agente veio do `deployment_agent` da tag `v0.12.0` do núcleo e rodou num venv do WSL Debian 13 com CPython 3.14 e o núcleo da mesma tag, apontado para o repositório real `alaorneto/medvita-core`.

**Publicação.** `gh workflow run publish.yml -f tag=v0.3.0` (run 46445997945) → sucesso.
- O `skeleton-index.json` foi anexado à v0.3.0 com o publicador `katua-tech`, a geração 1796051091, a validade até 2027-03-30 e as quatro entradas em `v0.3.0/<arquivo>`.
- Os pacotes não foram montados de novo: digest e data de envio continuam os da publicação original.

| Pacote | SHA-256 |
|---|---|
| `med_patients-0.3.0.skapp` | `49b53b6016b86dcb7451ac7e87dd25c09743ad05367061a468cb0286850c18bf` |
| `med_scheduling-0.3.0.skapp` | `71d46133024a84f853c6f4afefcc02117d9502176d39262ca7a0cf1190451a4e` |
| `med_records-0.3.0.skapp` | `a2a75e5f433484857c98cec33522abda2bce5b6c76434e709f8e36eb5728eb75` |
| `med_finance-0.3.0.skapp` | `83a39851b420bbd3eba5a94a67b0b52202ce2708d4e86bd4748e32e3b9b680da` |

- O log da execução não tem nenhuma ocorrência de `PRIVATE KEY`.
- A publicação automática disparada pelo merge (run 46425935949) respondeu "Nenhuma release nova sem pacotes." e não anexou nada.

**Leitura pela fonte.** Foi a mesma sequência do `refresh_sources` e do `fetch_release` do agente.
- `GitHub.latest_release` acha a v0.3.0, e `find_asset` com `download_asset` baixa o índice.
- `validate_catalog` aceita o índice no canal `stable`, com a chave pública anexada à release (`sha256:3faa455e3d554e3d4e60182d2bf82c50d6144a4a5ac6660b27f94f64288c1d99`).
- Para cada entrada:
  - `artifact_reference` dá `('v0.3.0', 'med_<app>-0.3.0.skapp')`;
  - `release_by_tag` com `download_asset` baixa o pacote;
  - o SHA-256 bate com o índice, o `manifest.sig` com a assinatura da entrada, e o id, a versão e o publicador com o manifesto.
- `python -m skeleton.system.packages validate` aceita os quatro pacotes baixados.
- Com `private=True` e um `token_file` 0600, o resultado é o mesmo. Sem o arquivo, o agente recusa com `github_token_missing`. O token foi apagado depois e nunca impresso. O repositório é público, então isso conferiu o envio autenticado, não o acesso a um repositório de fato privado.
- Negativos:
  - publicador fora da lista de confiança → "Publisher is not trusted.";
  - geração mínima acima da publicada → "Release catalog generation rollback.";
  - canal `beta` → 0 entradas.

**Renovação.** `gh workflow run publish.yml` sem tag (run 46446563226) → modo `renew`, sucesso.
- A geração passou a 1796051290, e `validate_catalog` aceita com `minimum_generation=1796051091`, como o agente faz com o índice guardado.
- A validade vai até 2027-03-30, com as mesmas quatro entradas.
- Os digests dos pacotes não mudaram, e o log não tem nenhuma ocorrência de `PRIVATE KEY`.

Não rodou: a instalação pela aba "Fontes" numa instância em containers. Aprovar `katua-tech` ainda exige editar o `agent.json` até alaorneto/skeleton#1042.

## Núcleo v0.21.0 e a suíte como `.sksuite` (2026-12-06, #265)

**Local.** Windows 11, CPython 3.14.7, núcleo v0.21.0 instalado das rodas anexadas à release (`django_skeleton-0.21.0` e `skeleton_protocol-0.20.0`, conferidas pelo `SHA256SUMS`), PostgreSQL descartável do `dev_postgres.py` da tag v0.21.0, variáveis do `tools/devenv.py`.

- `python -m pytest -q -n 8 --dist loadfile` → 2167 passed, 1200 subtests passed em 1034 s.
- Antes das correções, a mesma execução deu 3 falhas: o quadro da suíte no painel, que desde o núcleo v0.21.0 é região adiada (skeleton#1166) e o teste passou a carregar pela rota com `X-Skeleton-Fragment`, e os dois testes de `suite.json`, que ainda esperavam o formato 3 e passaram a validar o manifesto de suíte, o componente assinado do índice v4 e o `tools/drop_legacy_suites.py`.
- `python tools/system_checks.py` → 4 mensagens, 0 reprovando. As quatro são `skeleton.W063`, uma por app (suíte declarada e não instalada), toleradas porque uma suíte só existe no inventário de uma instalação.
- `python -m django makemigrations --check --dry-run` → sem mudanças.
- `package suite-doctor . --git-ref HEAD` → sem problemas. Sem `--git-ref`, aponta o `.gitattributes` de cada app como arquivo privado da árvore de trabalho.
- `ruff check .` e `ruff format --check .` → limpos.
- `tools/install_core.sh v0.21.0` num venv descartável → instala as duas rodas depois do `sha256sum --check --strict`.

**Ensaio da publicação (WSL).** No Windows a verificação de artefato do núcleo exige `O_NOFOLLOW`, que só existe em POSIX; os ensaios rodaram no WSL Debian 13 com CPython 3.13.5, num venv com o núcleo v0.19.0 e outro com o v0.21.0, sobre um clone da branch e uma chave descartável.

- Índice anterior: o núcleo v0.19.0 montou os quatro pacotes da `main` (v0.8.0) e o índice formato 3 com `index --suite suite.json`, como a release atual.
- Com o núcleo v0.21.0, a branch com as versões em 0.9.0 (como a automação escreve):
  - `suite-doctor . --git-ref HEAD` passa; com `med_records` em 0.9.1 ele recusa com `suite_version_mismatch`;
  - `build-suite` gera os quatro `.skapp` e o `io.medvita.core-0.9.0.sksuite`; `check_package.py` e `validate` passam nos quatro e `inspect` no `.sksuite`;
  - `index --previous` com o índice formato 3 como está → recusado ("A suite without its signed package cannot be republished beside a signed one");
  - `drop_legacy_suites.py` → índice reassinado sem as suítes do formato 3; o `index --previous` sobre ele gera o formato 4 com a suíte assinada, a renovação sem artefatos mantém tudo, a transição sobre o índice renovado não grava nada e `validate-index` aceita.
- Passos do job `packages` do `ci.yml` executados como estão no arquivo (menos a instalação do núcleo, feita antes) → todos passaram, inclusive as asserções do índice v4.
- Passo "Pacotes assinados e índice" do `publish.yml` executado como está, em modo `publish`, sobre o índice formato 3 do ensaio:
  - 1ª execução: monta a suíte com `build-suite`, retira a suíte do formato 3 e grava o índice formato 4 com o `.sksuite` em `v0.9.0/`;
  - 2ª execução na mesma tag, com os pacotes já publicados e o índice v4 como anterior: não monta nada, não envia nenhum arquivo e a transição não grava nada.

Não rodou: os workflows no GitHub Actions (rodam no PR), a publicação real e a instalação da suíte por um agente v0.21.0 numa instância em containers.

## Orçamento de 300 ms nas telas das apps (#278, 2026-12-07)

Local: Windows 11, Python 3.14, núcleo v0.21.0 (wheels da release), PostgreSQL descartável do `dev_postgres.py` de um clone do núcleo, asserções na role runtime, nada mais rodando no banco do teste.

- `python -m pytest tests/test_page_budget.py -q -s` → 221 telas medidas (rota × pessoa: recepção, profissional, financeiro e administrador, com os dados de `tools/demo_data.py`). Na primeira rodada, sem lista de exceções, 23 passaram do orçamento, todas páginas do paciente (cabeçalho e abas comuns às quatro apps) ou do caixa e da agenda; as mais lentas foram `med_patients:timeline` (732 ms) e `med_patients:detail` (530 ms). Diagnóstico por forma de SQL: 80 a 155 instruções por página, com o mesmo dado relido na requisição (arquivos clínicos legíveis 12×, permissões de tabela 10–12×, consultório até 19×, estado da configuração da clínica 8×). A correção é a [#283](https://github.com/alaorneto/medvita-core/issues/283).
- Com `KNOWN_OVER` (as rotas acima do orçamento ou a menos de 15% dele em alguma das rodadas) → 1 passed em 5 min 27 s. Numa rodada intermediária, sem `med_finance:desk` na lista, o teste reprovou com `reception med_finance:desk: 307 ms`.
- `python -m pytest tests/test_page_budget.py -q -n 2` → 1 skipped (o tempo só é medido sem `-n`).
- `python -m django check --fail-level WARNING` → sem `skeleton.W062` (só o W063 das apps de desenvolvimento, sem a suíte instalada).

Não rodou: a medição no CI Linux (roda no PR, no passo depois da fatia 1) e o tempo em produção (proxy, Gunicorn e navegador), que é do log `http.slow_request` do núcleo.

## Núcleo v0.24.0 e o formato das tabelas (2026-12-13, #326)

**Local.** Windows 11, CPython 3.14, núcleo v0.24.0 instalado das rodas anexadas à release (`django_skeleton-0.24.0` e `skeleton_protocol-0.20.0`), PostgreSQL descartável do `dev_postgres.py` de um clone do Skeleton, variáveis do `tools/devenv.py`.

- `python tools/system_checks.py` na troca de versão → 58 mensagens, 58 reprovando, todas `skeleton.W069` (formato das tabelas, skeleton#1212): 45 linhas vazias sem `icon=`, 8 laços sem `{% empty %}` e 6 tabelas dentro de `.card`. Depois das correções → 0 mensagens.
- `python -m pytest -q -n 8 --dist loadfile` → 2204 passed, 1 skipped, 1224 subtests, 3 falhas: o teste novo das linhas vazias apontou a da trilha de leitura, que tinha o ícone do núcleo fora da forma da suíte, e um teste da recepção procurava o título da agenda sem a classe `section-heading`. Corrigidos os dois, `tests/test_icons.py`, `med_scheduling/tests/test_booking_warnings.py` e os testes da trilha de leitura → 27 passed, 15 subtests.
- Uma rodada anterior deu 110 falhas `Invalid filter: 'med_icon_shapes'`: os templates foram editados com a suíte já rodando, e os processos tinham carregado o módulo de ícones antes do filtro novo. Não é falha do código.
- `python -m django makemigrations --check --dry-run` → sem mudanças.
- `ruff check .` e `ruff format --check .` → limpos.

Não rodou: o `suite-doctor` e o ensaio de publicação, que rodam no CI do PR; a revisão das telas no navegador depois de as tabelas saírem dos cartões (recepção, fila de chegada, tipos da agenda, valores de exames, evolução do exame e confirmação do fechamento do caixa).

## Busca global: a suíte registra os conceitos dela (2026-12-13, #315)

**Local.** Windows 11, CPython 3.14, núcleo v0.24.0 (`tools/install_core.sh` com `SKELETON_REF=v0.24.0`), sobre a branch de #326; PostgreSQL descartável do `dev_postgres.py` de um clone do núcleo, só para esta rodada.

- `python -m django check --fail-level WARNING` → sem problemas; os sete provedores registrados, na ordem `med_patients.patients`, `med_scheduling.schedules`, `med_scheduling.appointments`, `med_records.charts`, `med_finance.charges`, `med_finance.suppliers` e `skeleton.people`, e `search_provider_problems()` vazio.
- `python -m pytest tests/test_global_search.py -q -n 4` → 10 passed, 39 subtests: o que Recepção, Médico, Financeiro e Administrador acham pelo `SearchService` (nome, CPF, código com e sem zeros, fim do telefone; consulta e conta pelo número; agenda pelo profissional e pelo conselho; fornecedor só para quem lê a carteira; Prontuários só para o médico), termo sem palavra ou com poucos dígitos, organização B, a suíte desativada, paciente anonimizado, a página do núcleo por POST (e o GET com `?q=` não busca) e a convenção de que as quatro apps registram provedor.
- `test_charted_patients_says_who_has_a_chart_the_actor_reads` e `test_appointments_by_number`, mais `tests/test_service_reference.py` → 6 passed.
- Primeira rodada da suíte inteira → 4 falhas. Três vinham da caixa de busca que o núcleo põe no cabeçalho de quem passa pela porta de algum provedor: o `submit` dos testes de editor apertava o "Buscar" do cabeçalho, e um teste da entrada do prontuário procurava `name="q"` na página toda. O auxiliar passou a ignorar o formulário `header-search` do núcleo e o teste olha só os formulários da página. A quarta, em `tests/test_snapshots.py`, era do ambiente: o caminho do `pg_dump` no `.env` local perdeu as barras, e sem modelo cada teste migrava (a rodada levou 3 h).
- `python -m pytest -q -n 8 --dist loadfile` → 2222 passed, 1 skipped, 1270 subtests em 30 min.
- `python -m django makemigrations --check --dry-run` → sem mudanças; `ruff check .` e `ruff format --check .` → limpos.

Não rodou: a busca no navegador (cabeçalho, POST e a URL depois da busca), o `suite-doctor` e o ensaio de publicação, que rodam no CI do PR.

## Telas do paciente e configurações com uma leitura por requisição (2026-12-13, #283)

**Local.** Windows 11, CPython 3.14, núcleo v0.24.0, PostgreSQL descartável do `dev_postgres.py`, dados de `tools/demo_data.py`.

**Tempo.** `python -m pytest tests/test_page_budget.py -q -s` (sem `-n`), já no núcleo v0.24.0 e antes desta mudança → 1 passou, as 223 combinações tela × pessoa abaixo de 80% do orçamento (240 ms), inclusive as 23 rotas de `KNOWN_OVER`: os ganhos do núcleo (alaorneto/skeleton#1220–#1223) já as trouxeram para dentro. Com `KNOWN_OVER` vazia e esta mudança → 1 passou, de novo nenhuma acima de 240 ms.

**Instruções SQL por página**, contadas com `CaptureQueriesContext` numa segunda abertura de cada rota, pelo mesmo percurso do teste de orçamento (teste de diagnóstico temporário, fora do repositório). Antes e depois desta mudança, no núcleo v0.24.0:

| Rota | Pessoa | Antes | Depois |
|---|---|---|---|
| `med_patients:detail` | administrador | 136 | 77 |
| `med_patients:detail` | profissional | 112 | 64 |
| `med_patients:detail` | recepção, financeiro | 97 | 64 |
| `med_patients:timeline` | profissional | 76 | 54 |
| `med_scheduling:setup-schedules` | administrador | 136 | 52 |
| `med_scheduling:setup-professionals` | administrador | 128 | 50 |
| `med_scheduling:setup-types` | administrador | 127 | 49 |
| `med_finance:setup_prices` | administrador | 98 | 51 |
| `med_records:patient_section` | profissional | 69 | 47 |
| Soma das 223 combinações | | 10 503 | 8 912 |

Na ficha do paciente do administrador, das 77 instruções, 32 são `SAVEPOINT`/`RELEASE`: o isolamento de cada contribuição de encaixe que o núcleo resolve (`resolve_slot`), o de cada painel desenhado e o do `visible` de cada aba. As 45 restantes são leituras distintas (antes, 111, com os arquivos clínicos lidos 19 vezes, o consultório 8, os caixas 8 e o paciente 7). O critério de no máximo 40 instruções da issue não foi alcançado: o que sobra é o isolamento por contribuição, do núcleo.

**Suíte.** `python -m pytest -q -n 8 --dist loadfile` → 2208 passaram, 1 skipped, 1232 subtests, 1 falha: a referência gerada da API da agenda, regenerada depois de a rodada começar; `tests/test_service_reference.py` e `tests/test_documentation.py` de novo → 8 passaram. Testes novos: `availabilities` (autorizado, sem leitura, A/B, entrada inválida, app desativada, outro ator) e o negativo do memo (o cabeçalho, o resumo, o consultório e o fuso relidos depois de uma gravação na mesma requisição).

- `python tools/system_checks.py` → 0 mensagens; `makemigrations --check --dry-run` → sem mudanças; `ruff check .` e `ruff format --check .` → limpos.

Não rodou: a ficha de um paciente no navegador com os dados de demonstração; a medição no CI Linux.

## Quadro do dia e semana em lote (2026-12-13, #309)

**Local.** Windows 11, CPython 3.14, núcleo v0.24.0, PostgreSQL descartável do `dev_postgres.py`.

`med_scheduling/tests/test_board_queries.py` conta as instruções SQL da segunda abertura de cada tela, pela recepção:

| Tela | Antes | Depois |
|---|---|---|
| Quadro do dia com 2 agendas | 51 | 35 |
| Quadro do dia com 10 agendas | 115 | 35 |
| Semana com 1 dia ocupado | 91 | 37 |
| Semana com 7 dias ocupados | 97 | 37 |

Antes, cada agenda a mais custava 8 instruções no quadro do dia (`day_plan` e `blocks` por coluna). A semana chamava `day` sete vezes e lia os nomes dos pacientes uma vez por dia ocupado.

- `python -m pytest -q -n 8 --dist loadfile` → 2212 passaram, 1 skipped, 4 falhas, todas do mesmo erro: o retorno aninhado de `days` (um DTO por dia com as agendas) passava do limite de profundidade dos DTOs do núcleo. `days` passou a devolver as `DayAgenda` do intervalo, cada uma com a sua data. Depois disso, `test_walk_in_views.py`, `test_practice.py`, `test_board_queries.py`, `test_board_views.py` e `tests/test_service_reference.py` → 47 passaram.
- `python -m pytest tests/test_page_budget.py -q -s` (sem `-n`) → 1 passou, nenhuma tela acima de 240 ms.
- `python tools/system_checks.py` → 0 mensagens; `makemigrations --check --dry-run` → sem mudanças; `ruff check .` e `ruff format --check .` → limpos.

Não rodou: o quadro do dia e a semana no navegador.

## Consultas do prontuário em lote (2026-12-13, #310)

**Local.** Windows 11, CPython 3.14, núcleo v0.24.0, PostgreSQL descartável do `dev_postgres.py`.

`med_records/tests/test_encounter_origins.py` conta as instruções SQL da segunda abertura da aba do prontuário, pelo médico:

| Aba do prontuário | Antes | Depois |
|---|---|---|
| 2 atendimentos vindos de consultas | 75 | 69 |
| 20 atendimentos vindos de consultas | 129 | 69 |

Antes, cada consulta de origem custava 3 instruções: `appointment` lia a consulta, os remarcados e o pedido de retorno, e a aba só usava o código e o início. Agora `appointments_by_id` lê as consultas da página numa instrução.

- `python -m pytest -q -n 8 --dist loadfile` → 2218 passaram, 1 skipped.
- `python -m pytest tests/test_page_budget.py -q -s` (sem `-n`) → 1 passou, nenhuma tela acima de 240 ms.
- `python tools/system_checks.py` → 0 mensagens; `makemigrations --check --dry-run` → sem mudanças; `ruff check .` e `ruff format --check .` → limpos.

Não rodou: o prontuário no navegador.

## Painéis do resumo e linha do tempo adiados (2026-12-13, #311)

**Local.** Windows 11, CPython 3.14, núcleo v0.24.0, PostgreSQL descartável do `dev_postgres.py`, dados de demonstração (`demo.run`).

Medição temporária, sem commit: a ficha e a linha do tempo do primeiro paciente da demonstração. Instruções SQL da segunda abertura e mediana de 7 aberturas. As regiões adiadas foram medidas pedidas como o `site.js` pede (soma das medianas de 5 pedidos de cada uma).

| Página | Antes: instruções, ms | Depois, primeira resposta: instruções, ms | Depois, regiões: quantas, instruções, ms |
|---|---|---|---|
| Ficha, recepção | 64, 108,7 | 60, 79,1 | 2, 88, 102,4 |
| Ficha, médico | 69, 103,7 | 59, 79,1 | 2, 92, 121,8 |
| Linha do tempo, recepção | 50, 98,2 | 50, 71,7 | 1, 37, 70,2 |
| Linha do tempo, médico | 54, 106,3 | 50, 77,0 | 1, 38, 72,2 |

A primeira resposta fica 25 % a 30 % mais rápida. O trabalho total aumenta, porque cada região é uma requisição com o próprio custo fixo (sessão, contexto, cabeçalho de permissões). Adiar tira os painéis da primeira resposta, mas não reduz o trabalho: é o que a issue previa.

Achado durante o trabalho: pedido pela região, o painel de consultas respondia 200, vazio, para o paciente de outra organização. Antes, a página conferia o paciente antes de rodar os painéis. Agora o `context` de cada painel da suíte lê o paciente primeiro, e paciente inexistente, ilegível ou de outra organização dá 404 em toda região.

- `python -m pytest tests/test_patient_summary.py -q` → 9 passaram, 24 subtests. Dois testes são novos:
  - a primeira resposta tem uma região por painel e nenhum conteúdo dos painéis; a linha do tempo não chama `timeline`; o estado de erro está na página; sem JavaScript, a região abre no shell; cursor inválido;
  - o 404 de paciente de outra organização, inexistente, painel que a pessoa não vê e suíte desligada.
- `python -m pytest -q -n 8 --dist loadfile` → 2222 passaram, 1 skipped, 1 falha: `test_booking_warnings.py` lia o painel de consultas direto na página. Agora o teste pede a região como o `site.js` pede, e o arquivo passou (8 testes).
- `python -m pytest tests/test_page_budget.py -q -s` (sem `-n`) → 1 passou, 227 páginas, nenhuma acima de 240 ms. A rota nova das entradas da linha do tempo entra na varredura.
- `python tools/system_checks.py` → 0 mensagens; `makemigrations --check --dry-run` → sem mudanças; `ruff check .` e `ruff format --check .` → limpos; `tests/test_icons.py` → 13 passaram.

Não rodou: a ficha no navegador, com os painéis chegando depois do cabeçalho.

## Núcleo v0.27.0 (2026-12-14, #344, #317)

**Local.** Windows 11, CPython 3.14, núcleo v0.27.0 instalado das rodas anexadas à release (`django_skeleton-0.27.0` e `skeleton_protocol-0.20.0`), PostgreSQL descartável do `dev_postgres.py`, variáveis do `tools/devenv.py`; mesma branch da seção seguinte. A v0.26.1 trouxe a ordem da suíte no trilho (alaorneto/skeleton#1316) e a v0.27.0 a linha do dia pública (alaorneto/skeleton#1314).

- `python tools/system_checks.py` → 0 mensagens (o `skeleton.W019` de `skeleton.web.day_timeline` saiu).
- `python -m pytest -q -n 6 --dist loadfile` → 2239 passed, 1 skipped, 1303 subtests, nenhuma falha (`tests/test_suite_menu.py` passa).
- `python -m pytest tests/test_page_budget.py -q -s` → 1 passed, 227 páginas, nenhuma mediana acima de 240 ms.
- `python -m django makemigrations --check --dry-run` → sem mudanças. `ruff check .` e `ruff format --check .` → limpos.

Não rodou: o `suite-doctor` e o ensaio de publicação, que rodam no CI do PR; as telas no navegador.

## Núcleo v0.26.0 e o sistema de design nas telas (2026-12-14, #344, #317)

**Local.** Windows 11, CPython 3.14, núcleo v0.26.0 instalado das rodas anexadas à release (`django_skeleton-0.26.0` e `skeleton_protocol-0.20.0`), PostgreSQL descartável do `dev_postgres.py`, variáveis do `tools/devenv.py`; branch do #317 com a do #308 (PR #346) mesclada.

- `python tools/system_checks.py` na troca de versão → 8 `skeleton.W074` (índice de listagem; migrations geradas com `record_infrastructure --write`), 1 `skeleton.W017` (folhas dos manifestos) e o `skeleton.W019` de `skeleton.web.day_timeline`. Depois → só o W019, que depende de alaorneto/skeleton#1314.
- `python -m pytest -q -n 6 --dist loadfile` → 2238 passed, 1 skipped, 1303 subtests, 1 falha: `tests/test_suite_menu.py`, a ordem da suíte no trilho, que o núcleo 0.26.0 perdeu ao agrupar por assunto (alaorneto/skeleton#1316).
- `python -m pytest tests/test_page_budget.py -q -s` → 1 passed, 227 páginas, nenhuma mediana acima de 240 ms.
- `tests/apps/med_example/tests/test_scheduling_finance_slots.py` → 8 passed, 1 falha que a `main` também tem (`test_a_disabled_app_takes_its_action_away`, 403). A coleta padrão não junta `tests/apps/med_example/tests` (o `norecursedirs` exclui `tests/apps`): o CI não roda esses testes, e 35 deles falham na `main`.
- `python -m django makemigrations --check --dry-run` → sem mudanças. `ruff check .` e `ruff format --check .` → limpos.

Não rodou: o `suite-doctor` e o ensaio de publicação, que rodam no CI do PR; as telas no navegador com o núcleo publicado (conferidas antes com o núcleo em preparação).

## Núcleo v0.28.0 (2026-12-14, #368)

**Local.** Windows 11, CPython 3.14, núcleo v0.28.0 instalado das rodas anexadas à release (`django_skeleton-0.28.0` e `skeleton_protocol-0.20.0`), PostgreSQL descartável do `dev_postgres.py`, variáveis do `tools/devenv.py`; branch do #368 sobre a `main` em `ef59feb`.

- `python tools/system_checks.py` → 0 mensagens.
- `python -m pytest -q -n 6 --dist loadfile --deselect tests/test_page_budget.py` → 2313 passed, 1306 subtests, nenhuma falha (44 min).
- `python -m pytest tests/test_page_budget.py -q -s` → 1 passed, 227 páginas; duas medianas acima de 240 ms e abaixo dos 300 ms: o caixa do financeiro (`med_finance:desk`) pela recepção (285,7 ms) e pelo financeiro (278,6 ms).
- `python -m django makemigrations --check --dry-run` → sem mudanças. `ruff check .` e `ruff format --check .` → limpos.

Não rodou: o `suite-doctor` e o ensaio de publicação, que rodam no CI do PR; as telas no navegador.

## Aba Prontuário com menos autorizações montadas (2026-12-14, #372)

**Local.** Linux (contêiner de 4 vCPUs), CPython 3.12, núcleo v0.28.0 instalado das rodas da release (`tools/install_core.sh`), PostgreSQL 16 descartável com `max_locks_per_transaction=2048` (como o CI), variáveis do `tools/devenv.py`; branch sobre a `main` em `8a92983`.

**Onde ia o tempo.** Medição temporária, fora do repositório: os dados de `tools/demo_data.py` e, para o caso pesado, um prontuário com 15 atendimentos (anamnese e diagnóstico), 4 documentos emitidos, 3 pedidos de exame emitidos, uma alergia e um medicamento. Mediana de 15 aberturas depois de duas de aquecimento; instruções SQL e tempo no banco contados por `connection.execute_wrapper` numa abertura; tempo por método de serviço medido por embrulho, sem perfilador, e `cProfile` à parte. Com o médico na aba, antes desta mudança, o banco respondia por ~55 dos 240 ms: o resto era Python, e o maior pedaço era **montar** querysets autorizados, não executá-los. Cada leitura de uma tabela do prontuário por `common.authorized` monta de novo as subconsultas do arquivo (concessões, grupos, papéis): ~3,7 ms para montar e ~1,5 ms para compilar, antes de a consulta rodar. A aba montava 16 por página (45 chamadas de `authorized_queryset`, contando as âncoras), e lia a linha do paciente 3 vezes (cabeçalho, `page_tabs` e o `visible` da aba Exames, pelo `summary`). O administrador, que o núcleo deixa ler sem montar as concessões, abria a mesma aba em ~100 ms.

**Cortes.** A faixa de alertas lê alergias e medicamentos pelos serviços das listas, não pelo `chart_summary`, que também lia os cinco atendimentos mais recentes que a aba descartava. `encounter_timeline` monta uma regra para a página e os adendos, e não lê seções nem adendos de página vazia. `lab_orders` e `lab_results` não montam a regra dos filhos para lista vazia, e as correções reaproveitam a regra dos conjuntos. O `med_patients` lê os campos do cabeçalho uma vez por requisição, compartilhados por `header`, `summary` e `page_tabs`.

| Paciente | Pessoa | Aba | Antes: ms, instruções | Depois: ms, instruções |
|---|---|---|---|---|
| demonstração (1 atendimento) | médico | Prontuário | 240,1, 60 | 180,9, 57 |
| pesado | médico | Prontuário | 248,4, 61 | 203,4, 58 |
| demonstração | médico | Exames | 185,8, 49 | 141,7, 47 |
| pesado | médico | Exames | 182,2, 50 | 155,5, 48 |
| demonstração | administrador | Prontuário | 101,4, 61 | 93,3, 58 |
| pesado | administrador | Prontuário | 126,2, 62 | 92,0, 59 |

No caso pesado, pelo médico: `common.authorized` de 16 para 12 montagens por página (76 → 57 ms somados), `authorized_queryset` de 45 para 35 chamadas, `page_tabs` de 33 para 18 ms, a linha do paciente lida uma vez. A aba Prontuário cai 25 % no paciente da demonstração e 18 % no pesado. O que sobra é a montagem do próprio núcleo (alaorneto/skeleton#1343), o relógio do consultório (`SchedulingService.practice`, ~16 ms, que lê também se o ator altera o consultório) e o `visible` da aba Financeiro (`FinanceService.desks`, ~10 ms), de outras apps.

- `python -m pytest tests/test_page_budget.py -q -s` (sem `-n`) → 1 passou, 233 páginas, nenhuma mediana acima de 240 ms.
- `python -m pytest -q -n 4 --dist loadfile` → 2369 passaram, 1 skipped (o orçamento, que não roda com `-n`), 1307 subtests. A primeira rodada deu 948 erros `out of shared memory` do PostgreSQL local, com o `max_locks_per_transaction` padrão; com o valor do CI, passou inteira. Testes novos: `med_records/tests/test_chart_tab_cost.py` (nenhuma regra montada para itens de pedido e resultados sem pedido nem conjunto, no máximo duas por tabela e doze na página, a linha do paciente lida uma vez; os alertas só com o ativo) e `med_patients/tests/test_page_patient.py` (uma leitura do paciente para o cabeçalho, o resumo e as abas; lido de novo depois de uma gravação; paciente de outra organização recusado nas duas chamadas). Sem a mudança, os dois primeiros falham (4 montagens de `Encounter`, 3 leituras do paciente).
- `python tools/system_checks.py` → 0 mensagens; `makemigrations --check --dry-run` → sem mudanças; `ruff check .` e `ruff format --check .` → limpos.

Não rodou: a medição na máquina Windows do Nutri e o teste de orçamento do Nutri com o add-on ligado e desligado (o critério de 255 ms foi medido aqui, num Linux mais rápido que ela: os 240 ms de antes aqui eram 291 a 299 ms lá); o `suite-doctor` e o ensaio de publicação, que rodam no CI do PR; a aba no navegador.

## Núcleo v0.29.0 (2026-12-14, #383)

**Local.** Linux (container de nuvem, 4 vCPUs), CPython 3.13, núcleo v0.29.0 instalado das rodas anexadas à release por `tools/install_core.sh` (`django_skeleton-0.29.0` e `skeleton_protocol-0.20.0`, conferidas pelo `SHA256SUMS`), PostgreSQL 16 local com `ci_skeleton_test` e um banco por worker; branch do #383 sobre a `main` em `8a92983`.

- `python tools/system_checks.py` → 0 mensagens.
- `python -m django makemigrations --check --dry-run` → sem mudanças.
- `python -m pytest -q -n 4 --dist loadfile --deselect tests/test_page_budget.py` → 2362 passed, 1307 subtests, nenhuma falha (13 min 35 s).
- `python -m pytest tests/test_page_budget.py -q -s` → 1 passed, 233 páginas; nenhuma mediana acima de 80 % dos 300 ms.
- `python -m skeleton.system.packages suite-doctor . --git-ref HEAD` → sem problemas. `appearance check-package` do tema → pacote válido. `build-suite` com chave descartável, `tools/check_package.py` nos quatro `.skapp` (0 problemas), `validate` de cada `.skapp`, `inspect` do `.sksuite` e `index` + `validate-index` do índice formato 4 → sem erro.
- `ruff check .` e `ruff format --check .` → limpos.

Não rodou: o índice reassinado sem a suíte no formato 2 (roda no CI do PR); as telas no navegador.

## Epic #379: buscas do núcleo, linha do tempo e LOINC (2026-12-15, #376, #377, #378)

**Local.** Linux (contêiner da sessão), CPython 3.13, núcleo v0.29.0 instalado das rodas anexadas à release (`django_skeleton-0.29.0` e `skeleton_protocol-0.20.0`), PostgreSQL 16 local, variáveis do `tools/devenv.py`; branch do epic com a `main` em `caac8a6` e o LOINC do #377 mesclados.

- `python tools/system_checks.py` → 0 mensagens.
- `python -m pytest -q -n 6 --dist loadfile --deselect tests/test_page_budget.py` → 2399 passed, 1 skipped, 1311 subtests, nenhuma falha (10 min). O pulado é a comparação do CSV com o pacote oficial do LOINC (`Loinc_2.83.zip`), que não está neste ambiente (`MED_RECORDS_LOINC_PACKAGE`).
- `python -m pytest tests/test_page_budget.py -q -s` → 1 passed, 235 páginas; nenhuma mediana acima de 240 ms.
- `python -m django makemigrations --check --dry-run` → sem mudanças. `ruff check .` e `ruff format --check .` → limpos. `python tools/service_reference.py --check` → em dia.
- `python -m skeleton.system.packages suite-doctor . --git-ref HEAD` → as quatro apps `ok`, nenhum problema.
- Navegador (Chromium pelo Playwright, claro e escuro), sem erro no console, antes da mescla com a `main`: no editor do atendimento, a busca do CID-10 lista códigos do catálogo, escolhe J45.0 e J45.1 pelo teclado, o principal marcado (J45.1) é salvo primeiro e continua marcado quando outro é removido; a busca de exames acha o TSH e o exame entra no pedido ao salvar; na marcação, "mari" acha a paciente pelo nome e "Continuar" abre a marcação com ela escolhida.

Não rodou: o ensaio de publicação, que roda no CI do PR; no navegador, o campo LOINC do "Novo marcador" (coberto pelo teste da rota e do formulário).

## Núcleo v0.31.0 (2026-12-16, #395)

**Local.** Windows 11, CPython 3.14, núcleo v0.31.0 instalado das rodas anexadas à release (`django_skeleton-0.31.0` e `skeleton_protocol-0.20.0`), PostgreSQL local descartável, do script `dev_postgres.py` de um clone do Skeleton, com um banco por worker; branch do #395 sobre a `main` em `6bf370d`.

- `python tools/system_checks.py` → 0 mensagens.
- `python -m django makemigrations --check --dry-run` → sem mudanças.
- `python tools/service_reference.py --check` → em dia.
- `python -m skeleton.system.packages suite-doctor . --git-ref HEAD` → as quatro apps sem problema.
- `python -m pytest -q -n 4 --dist loadfile --deselect tests/test_page_budget.py` → 2399 passed, 1 skipped, 1311 subtests, nenhuma falha (15 min). No núcleo v0.30.0, antes de a mudança passar para a v0.31.0, o resultado foi o mesmo. O pulado é a comparação do CSV com o pacote oficial do LOINC, que não está neste ambiente.
- `ruff check .` e `ruff format --check .` → limpos.

Não rodou: o orçamento das páginas (`tests/test_page_budget.py`), que mede tempo e não deve ser comparado entre máquinas; o empacotamento e o ensaio de publicação, que rodam no CI do PR; as telas no navegador.

## Núcleo v0.32.0 (2026-12-16, #398)

**Local.** Windows 11, CPython 3.14, núcleo v0.32.0 instalado das rodas anexadas à release (`django_skeleton-0.32.0` e `skeleton_protocol-0.20.0`, conferidas contra o `SHA256SUMS`), PostgreSQL local descartável, do script `dev_postgres.py` de um clone do Skeleton, com um banco por worker; branch do #398 sobre a `main` em `30eba42`.

- `python tools/system_checks.py` → 0 mensagens.
- `python -m django makemigrations --check --dry-run` → sem mudanças.
- `python tools/service_reference.py --check` → em dia.
- `python -m skeleton.system.packages suite-doctor . --git-ref HEAD` → as quatro apps sem problema.
- `python -m pytest -q -n 4 --dist loadfile --deselect tests/test_page_budget.py` → 2399 passed, 1 skipped, 1311 subtests, nenhuma falha (15 min), o mesmo resultado do núcleo v0.31.0. O pulado é a comparação do CSV com o pacote oficial do LOINC, que não está neste ambiente.
- `ruff check .` e `ruff format --check .` → limpos.

Não rodou: o orçamento das páginas (`tests/test_page_budget.py`), que mede tempo e não deve ser comparado entre máquinas; o empacotamento e o ensaio de publicação, que rodam no CI do PR; as telas no navegador.

## Núcleo v0.33.0 (2026-12-16, #404)

**Local.** Windows 11, CPython 3.14, núcleo v0.33.0 instalado das rodas anexadas à release (`django_skeleton-0.33.0` e `skeleton_protocol-0.20.0`, conferidas contra o `SHA256SUMS`), PostgreSQL local descartável, do script `dev_postgres.py` de um clone do Skeleton, com um banco por worker; branch do #404 sobre a `main` em `094e4b2`.

- `python tools/system_checks.py` → 0 mensagens.
- `python -m django makemigrations --check --dry-run` → sem mudanças.
- `python tools/service_reference.py --check` → em dia.
- `python -m skeleton.system.packages suite-doctor . --git-ref HEAD` → as quatro apps sem problema.
- `python -m pytest -q -n 4 --dist loadfile --deselect tests/test_page_budget.py` → 2400 passed, 1 skipped, 1315 subtests, 1 falha e 2 erros (16 min). O pulado é a comparação do CSV com o pacote oficial do LOINC, que não está neste ambiente. A falha e os erros vieram de um mesmo erro: a tabela `sk_tenancy_membership` sumiu do schema de um worker no meio de um teste. Os três testes passaram sozinhos, e os três arquivos inteiros passaram em paralelo (`-n 3 --dist loadfile`: 12 passed). O servidor local deste dia teve processos encerrados de fora várias vezes.
- `ruff check .` e `ruff format --check .` → limpos.

Não rodou: o orçamento das páginas (`tests/test_page_budget.py`), que mede tempo e não deve ser comparado entre máquinas; o empacotamento e o ensaio de publicação, que rodam no CI do PR; as telas no navegador.

## Epic #390 — Busca com contexto e acessos recentes (2026-12-17, #391, #392, #393, #394)

**Local.** Windows 11, CPython 3.14, núcleo v0.33.0 instalado das rodas anexadas à release (`django_skeleton-0.33.0` e `skeleton_protocol-0.20.0`), PostgreSQL local descartável (`dev_postgres.py` do Skeleton, com bancos por worker); branch `feat/390-busca-com-contexto-e-acessos-recentes` sobre a `main` em `ea09a09`.

- `python tools/system_checks.py` → `0 mensagem(ns), 0 reprovando.` (sem E070, E075, W019, W059 ou W062).
- `python -m django makemigrations --check --dry-run` → `No changes detected`.
- `python tools/service_reference.py --check` → em dia.
- `ruff check .` e `ruff format --check .` → limpos (`All checks passed!`, `399 files already formatted`).
- `python -m django appearance --skip-checks check-package med_patients/themes/medvita` → `Pacote válido.`
- `python -m pytest tests/test_recent_access.py tests/test_global_search.py tests/test_clinic_clock.py med_patients/tests/test_search_signals.py med_scheduling/tests/test_search_signals.py med_records/tests/test_search_signals.py med_finance/tests/test_search_signals.py -q -n 4 --dist loadfile` → `39 passed, 63 subtests passed` (02:33).
- `python -m pytest tests/test_library_routes.py tests/test_ui_conventions.py tests/test_icons.py -q` → `780 passed` (33 s).
- `python -m pytest tests/test_isolation_matrix.py med_scheduling/tests/test_appointments_by_id.py med_scheduling/tests/test_board_queries.py -q -n 4 --dist loadfile` → todos passaram na rodada (isolamento A/B e consultas da grade; a execução conjunta com `tests/apps/med_example/tests/test_extension_points.py` apresentou apenas as falhas pré-existentes daquele módulo fora do `testpaths` padrão).
- `python -m pytest med_records/tests/test_chart_tab_cost.py -q` → `2 passed` (20 s).
- `python -m pytest tests/test_page_budget.py -q -s` → `1 passed` (64 s), `235 pages (route x person)`, nenhuma mediana acima de 80% de 300 ms (240 ms).
- `python -m skeleton.system.packages suite-doctor . --git-ref HEAD` → executado sobre os commits finais antes do push.

### Revisão do PR #408 em 17/12/2026 (#393 e #394)

Antes da correção, o teste de contagem mediu duas consultas SQL para os sinais da agenda. Os cinco métodos em lote devolveram a ordem da primeira chamada quando os mesmos IDs foram pedidos na ordem inversa na mesma requisição.

Depois da correção, o teste em `tests/test_global_search.py` exige uma consulta de dados para o sinal de pacientes com 1 e 20 IDs, incluindo a lista de espera, e uma consulta compartilhada pelos dois sinais de agenda. Os testes de cada app em `test_search_signals.py` verificam a ordem a cada chamada.

- `python -m pytest -q --tb=short -n 12 --dist loadfile --durations=8` → 2.445 testes e 1.341 subtestes passaram em 9 min 35 s. Dois testes foram pulados. O orçamento de tempo foi medido separadamente. A comparação com o pacote oficial LOINC exige `var/loinc/Loinc_2.83.zip`, ausente no ambiente local.
- `python -m pytest tests/test_page_budget.py -q -s` → 1 teste passou. Foram 243 combinações de rota e perfil, todas abaixo de 240 ms de mediana para um orçamento de 300 ms. Nos quatro perfis, as medianas ficaram entre 55,4 e 96,6 ms na busca e entre 54,9 e 89,7 ms na paleta.
- Chromium com Playwright, PostgreSQL de teste e dados fictícios. Abrir paciente, agenda e consulta mostrou os três recentes em ordem decrescente no `Ctrl K`. Remover um item, limpar e desfazer funcionaram com `Ctrl Z` na paleta e com o botão Desfazer na página sem JavaScript. A busca mostrou a consulta do dia, a chegada, a contagem de quem aguardava, o início do atendimento, o rascunho do médico e o vencimento da conta.
- `ruff check .`, `ruff format --check .`, `python tools/system_checks.py`, `python tools/service_reference.py --check` e `python -m django makemigrations --check --dry-run` passaram. O empacotamento e o ensaio de publicação ficam no job `packages` do CI.
