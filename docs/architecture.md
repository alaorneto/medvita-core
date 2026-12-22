# Arquitetura

A suíte é um repositório com quatro apps do Skeleton. Cada app é um pacote próprio (`.skapp`), com migrations, testes e documentação próprios; as quatro formam a suíte `io.medvita.core` do núcleo (`suite.json` na raiz, `kind: "suite"`), andam num só trem de versão (a da suíte) e são publicadas com o pacote assinado da suíte (`.sksuite`), que fixa o digest de cada `.skapp`. Numa instalação, a suíte é instalada, disponibilizada, ativada, atualizada e removida inteira ([suíte de apps no núcleo](https://github.com/alaorneto/skeleton/blob/v0.42.0/docs/concepts.md#suíte-de-apps)).

## Árvore do repositório

```text
medvita-core/                     <- raiz do repositório git; não é pacote Python
  AGENTS.md  LICENSE  README.md  pyproject.toml  conftest.py  suite.json
  icon.svg                        <- marca da suíte, declarada em `icon` do `suite.json` (ícone de traço)
  .github/                        <- dev-workflow, CI, modelos de issue e PR
  .claude/skills/dev-workflow/    <- cópia instalada pelo bootstrap
  docs/                           <- documentação da suíte
  tools/                          <- scripts de desenvolvimento (nunca empacotados)
  tests/                          <- cenários que cruzam as apps
  med_patients/                   <- pacote; o nome do diretório é o package_name
    AGENTS.md  .gitattributes  LICENSE  manifest.json
    apps.py  registration.py  models.py  policies.py  services.py
    service_api.py  extension.py  slots.py  forms.py  views.py  urls.py  api_urls.py
    migrations/  templates/med_patients/  static/med_patients/
    icons/menu.svg                <- ícone da app no menu do núcleo (`icon_svg` de `navigation`)
    themes/medvita/               <- o tema Medvita da instância (pacote de tema do núcleo)
    landings/medvita/             <- a landing page do Medvita (pacote de landing page do núcleo)
    docs/spec.md  docs/adr.md  docs/service-api.md
    tests/
  med_scheduling/  med_records/  med_finance/      <- mesma forma, sem themes/
```

- O `.gitattributes` que vale no empacotamento é o de cada pacote: `package build --app-root <pacote> --git-ref <rev>` exporta só a subárvore, com as regras dela. `AGENTS.md` e o próprio `.gitattributes` ficam fora do pacote.
- Nenhum arquivo de `config/` nem cópia do núcleo entra no repositório.
- `extension.py` guarda os registries de regra que a app oferece; `service_api.py` os reexporta, porque é o único módulo que outra app pode importar. `slots.py` declara os encaixes de interface das telas da app (na agenda, `interface_slots.py`, porque o `slots.py` dela é a conta dos horários livres) e converte os registries de tela depreciados nas contribuições equivalentes ([pontos de extensão](extension-points.md#encaixes-de-interface)).
- `policies.py` guarda os atalhos de autorização da app, sempre sobre `authorized_queryset` e `require_record_action`.
- **Landing page da instância (#452):** a página que apresenta o Medvita vive em `med_patients/landings/medvita/`, no formato de [landing page do núcleo](https://github.com/alaorneto/skeleton/blob/v0.42.0/docs/landing-pages.md), declarada em `runtime.landing_pages` do `med_patients`. Ela chega com a app e só aparece quando o administrador da plataforma a escolhe. O script dela roda num documento sem origem própria: não lê o cookie nem chama a API. Preço, nome e limite de cada plano vêm do catálogo da instância.
- **Tema da instância:** a marca Medvita (neutros em ardósia e estados nos dois modos, IBM Plex Sans em tudo, logo, logo escuro, ícone, nome do produto e rodapé) vive em `med_patients/themes/medvita/`, no formato do pacote de tema do Skeleton, declarada em `runtime.instance_themes` do manifesto do `med_patients`, a app que toda instalação da suíte tem. Ela chega à instância com a app, nunca se ativa sozinha e sai quando a app é desinstalada. Para mudar a marca, edite o diretório e confira com `python -m django appearance check-package med_patients/themes/medvita`; a versão do `theme.json` acompanha a da suíte. Nenhum template do núcleo é sobrescrito: o núcleo serve o tema pelas rotas `/brand/` e a marca da clínica vence por cima. O `README.md` do diretório diz de onde veio cada arquivo.

## Identidade das apps

| Pacote e label | `app_id` | Nome exibido | `dependencies` |
|---|---|---|---|
| `med_patients` | `io.medvita.patients` | Pacientes | — |
| `med_scheduling` | `io.medvita.scheduling` | Agenda médica | `io.medvita.patients`, `org.skeleton.calendar` |
| `med_records` | `io.medvita.records` | Prontuário | `io.medvita.patients`, `io.medvita.scheduling` |
| `med_finance` | `io.medvita.finance` | Financeiro | `io.medvita.patients`, `io.medvita.scheduling`, `org.skeleton.ledger` |

Comum aos quatro manifestos: `manifest_version: 2`, `kind: "app"`, `publisher: "katua-tech"` (exibido como Katuá Tech), `app_config: "applications.<pacote>.apps.<Classe>Config"`, a mesma `version`, a mesma faixa `compatibility.skeleton`, `lifecycle` com retenção dos dados, manutenção e backup, `runtime.default_enabled: false`, `runtime.documentation_root: "docs"` e `runtime.administration` com a seção "Configuração" e as telas `custom` de organização que levam às páginas de configuração da app (#182; abaixo). As faixas entre as apps da suíte usam a própria versão (`>=0.1.0,<0.2.0` na primeira linha), escritas pela automação. Cada manifesto declara `"suite": "io.medvita.core"`. O manifesto da suíte é o `suite.json` na raiz (#243, #265): `manifest_version: 1`, `kind: "suite"`, `suite_id` `io.medvita.core`, nome `Medvita Core`, a `version` da suíte (a mesma dos quatro manifestos), `publisher` `katua-tech`, a `compatibility` com o núcleo e o Python (que a de cada app cobre), os quatro `app_id`s acima em `members.required` (nenhum opcional) e `documentation_root: "docs"` (esta pasta). Ele vai no `.sksuite`, nunca dentro de um `.skapp`; `package suite-doctor` confere tudo isso.

**Configurações da suíte (#182).** Cada app declara em `runtime.administration.screens` telas `scope: "organization"`, `kind: "custom"` e `organization_admin_only: true`, e o núcleo as mostra como cartões no grupo **Medvita Core**, o da suíte, na área de configuração da organização (`/o/<org>/admin/`) enquanto a suíte está ativa (desde que a suíte é instalada como unidade, no núcleo v0.21.0; as bibliotecas do núcleo e os add-ons ficam no grupo **Apps**), só para quem tem `apps.manage` ([telas nas áreas de configuração do núcleo](https://github.com/alaorneto/skeleton/blob/v0.42.0/docs/application-admin-ui-plan.md); os cartões estão no [guia de implantação](deployment-guide.md#2-administrador-da-clínica), e como um add-on leva os dele, nos [pontos de extensão](extension-points.md#configurações)). O núcleo exige `apps.manage` em toda rota declarada como tela e a dispensa da ativação da app; por isso o `url_name` de cada tela é uma rota de entrada própria (`<app>:screen_<nome>`, em `screens/<nome>/`) que só redireciona para a página que já existe, e a página continua com a autorização e a ativação dela. Declarar a própria página prenderia o consultório e a tabela de preços a quem tem `apps.manage`, e a Recepção e o Financeiro deixariam de usá-las. Conferido por `tests/test_settings_screens.py`.

Ordem de carga em `SKELETON_DEV_APPS` (a de `INSTALLED_APPS`): `med_patients`, `med_scheduling`, `med_records`, `med_finance`. First-party ligadas: `SKELETON_BUNDLED_APPS=calendar,ledger`.

## Dependências

```text
                 med_patients
                 ▲    ▲     ▲
                 │    │     │
   skeleton_calendar  │     │
          ▲           │     │
          │           │     │
     med_scheduling ──┘     │
       ▲        ▲           │
       │        │           │
 med_records   med_finance ─┘──► skeleton_ledger
```

A seta aponta para a app de que se depende. No sentido da seta, uma app chama o `service_api` da outra. No sentido contrário, a app de baixo publica eventos de domínio, oferece registries e declara encaixes nas telas; a de cima consome os eventos, se registra e contribui nos encaixes no `ready()`.

**Bibliotecas do núcleo sem telas de usuário (#247).** `org.skeleton.calendar` e `org.skeleton.ledger` são bibliotecas first-party do núcleo: fornecem tabelas, serviços (`CalendarService` e `LedgerService`), APIs e apenas telas de configuração em **Configurações → Apps**, sem entrada no menu nem páginas de membro. Toda tela que a clínica usa mora nas quatro apps da suíte, e nenhuma app referencia rotas de biblioteca (`tests/test_library_routes.py`):

- **Agendas de atendimento e calendários do núcleo.** Cada agenda (`Schedule`) tem um calendário compartilhado do `skeleton_calendar`, com o mesmo acesso, onde as consultas e os bloqueios aparecem como eventos gerenciados (o tipo e o código, nunca o paciente). As regras de consulta (grade, tipos, hora marcada, ordem de chegada) são da agenda; o calendário é a projeção dela. O calendário de uma agenda é marcado no núcleo como gerenciado pela agenda médica: o serviço do núcleo recusa renomear, compartilhar ou excluir esse calendário (`managed_calendar`), então o acesso dele só muda pela agenda. Baixar o `.ics` (`med_scheduling:calendar-ics`) e gerar o link de assinatura (`med_scheduling:calendar-subscribe`, um por pessoa e calendário) acontecem nas telas da própria agenda médica sobre `CalendarService.export_calendar` e `CalendarService.issue_calendar_link`: a agenda médica nunca guarda nem registra o token do link.
- **Financeiro e livro contábil do núcleo.** Títulos, baixas, lançamentos e demonstrativos contábeis vivem no `skeleton_ledger`. A configuração do livro (livro padrão, trava de período, acesso dos membros e plano de contas) fica em **Configurações → Apps → Livro contábil**; a consulta de lançamentos e demonstrativos (balancete, resultado, fluxo de caixa e razão) mora na seção **Contabilidade** do `med_finance`, somente leitura, sobre `LedgerService`.

## Integração entre as apps

| Mecanismo | Sentido | Exemplos |
|---|---|---|
| API de serviços | da app que depende para a dependência | a agenda lê o paciente com `PatientService().summary(...)`; o prontuário pede o retorno à agenda com `SchedulingService().request_return(...)` (#203) |
| Eventos de domínio do núcleo | da dependência para quem depende | uma app que depende registra um consumidor de `med_scheduling.appointment_completed` no `ready()`; nenhuma app da suíte consome evento hoje, e o exemplo que roda nos testes é `tests/apps/med_example` |
| Registries de regra exportados pelo `service_api` | quem depende se registra na dependência | o prontuário e o financeiro registram guardas de retenção e passos da configuração da clínica no `med_patients`; o financeiro registra a origem de conta da consulta; o prontuário avisa do rascunho aberto antes de concluir a consulta (`register_completion_warning` da agenda, #199) |
| Encaixes de interface do núcleo | qualquer app contribui na tela da dona só pelo nome do encaixe, sem depender dela | a agenda põe a aba "Consultas" na página do paciente; o prontuário e o financeiro põem "Atender" e "Receber" na consulta |
| Perfis de acesso do núcleo | cada app soma as permissões dos próprios contêineres ao perfil de outra, pelo `id` | a agenda dá o `Schedule` à Recepção, perfil oferecido pelo `med_patients` ([modelo de acesso](access-model.md#perfis-da-suíte)) |
| Provedores de busca do núcleo | cada app registra os conceitos dela na busca global do núcleo, sem depender das outras | pacientes, agendas, consultas, prontuários, contas e fornecedores na caixa de busca do cabeçalho, cada um pelo serviço da app dona ([pontos de extensão](extension-points.md#busca-global), #315) |
| FK `PROTECT` por texto | integridade no banco | `Appointment.patient` aponta para `"med_patients.Patient"`; o banco impede excluir paciente com consulta |

Uma FK entre apps nunca é caminho de leitura: o dado da outra app vem do serviço dela, que autoriza.

**Página do paciente.** O paciente abre na aba Resumo, feita dos painéis que as apps contribuem (encaixe `med_patients.summary` do núcleo, #175), cada um lido pelo serviço da app dona com o acesso de quem abre: a recepção não vê alergias, porque o painel do prontuário só aparece para quem lê um arquivo clínico. As abas vêm por uso: Resumo (com a Linha do tempo como segunda vista), Consultas, Prontuário, Financeiro e Cadastro (Dados pessoais, Responsáveis, Convênios, Consentimentos e, para quem gere o acesso, Privacidade); são as mesmas em toda tela do paciente (#461). **Cabeçalho do paciente:** um só para as quatro apps. O DTO é `PatientService().header(...)` (`PatientHeader`: nome, código, idade, sexo, situação, menor sem responsável, tratamento restrito, anonimizado, se o ator altera o cadastro; nunca contato, documento ou endereço) e o template é `med_patients/templates/med_patients/_patient_header.html`, que a aba de cada app inclui com `patient_header`, `tabs`, `header_actions` (os botões: a ação principal com `primary`, sempre a última à direita; a que é rara, com `more`, vai para o menu "…") e, opcional, `header_description`, depois dos dados do paciente; o template desenha também os destaques e os avisos que outras apps contribuem nos encaixes `med_patients.header_highlights` e `med_patients.notices` (#175), só com o `sysid` do paciente. As telas do prontuário em que o médico decide (editor e página do atendimento, editor de documento, alergias e medicamentos) mostram o mesmo DTO numa faixa clínica com as alergias ativas do prontuário (`med_patients/templates/med_patients/_patient_identity.html` dentro de `med_records/templates/med_records/_clinical_strip.html`).

A conta de uma consulta não nasce de evento: ela é criada sob demanda, quando a recepção usa a ação "Receber" e o financeiro chama `FinanceService.charge_for_appointment`, que lê a consulta pelo serviço da agenda e devolve sempre a mesma conta para a mesma consulta.

## Regras comuns de implementação

- **Camadas:** `views.py`/`api_urls.py` → `service_api.py` (contrato, DTOs, autorização) → `services.py` (regras internas) → `models.py`.
- **Bases:** contêiner é `SecuredRecord`; filho é `OrganizationRecord` com `access_parent`; registro definitivo usa `SealableMixin`, e os filhos dele `seal_parent`. Nenhuma tabela `OperationalRecord` (é do núcleo).
- **Relações:** `PROTECT` sempre; a FK do contêiner e a de `seal_parent` em `immutable_fields`. Nunca M2M implícito: tabela de ligação explícita.
- **Dinheiro:** inteiro da menor unidade (`skeleton.common.money`), nunca `float` nem `Decimal` em coluna de valor.
- **Datas:** `DateTimeField` com fuso; DTO e API REST em UTC; só a exibição converte, para o relógio da clínica (#217): toda página das quatro apps é `clinic_page()` do `med_patients` (a agenda pelo `practice_page`), que ativa durante a view e a renderização o fuso do consultório (provedor da agenda em `register_clinic_timezone`), senão o padrão da organização (`OrganizationSettings.default_timezone`), senão o da instância. Vale também para impressões, documentos selados (que dizem o fuso, filtro `zone_label` de `med_clock`), recibos, linha do tempo e painéis de outras apps; o fuso do perfil de quem lê não muda as horas da clínica (ADR-004 do `med_patients`). O calendário do núcleo segue o perfil ou UTC até alaorneto/skeleton#1079.
- **Migrations:** `makemigrations <label>`, depois `record_infrastructure <label> --write`, depois `migrations.leaves` do manifesto. Migration publicada numa release nunca é editada; nenhuma extensão, função, view ou trigger próprios.
- **Texto:** todo texto visível por gettext com msgid em pt-BR; identificadores em inglês; docstrings de `service_method` com `Autorização:`, `Erros:` e `Efeitos:`.
- **Interface:** só as classes de componente do núcleo e o CSS próprio da app; sem `<script>` inline, `style=` ou `on*=`. Título `<tela> · {{ site_name }}`.
- **Testes:** todo método de serviço com o kit `skeleton.testing.service_api`; toda tabela com o checklist do núcleo; tabela derivada com `skeleton.testing.derived`; registro selado com `skeleton.testing.sealing`; PostgreSQL com a role runtime.
- **Versão:** ninguém edita `version` dos manifestos nem o changelog.

## Planos e limites

Cada app é um produto contratável; a ligação entre contratação e ativação é do núcleo (`BillingService.entitlement`), e as apps não reimplementam checagem de contrato. Duas métricas de quota são registradas no `ready()` (`register_quota_metric`):

| Métrica | App | Uso |
|---|---|---|
| `med_scheduling.active_professionals` | agenda | `register_professional` e a reativação chamam `BillingService.check_quota` antes de gravar; acima do limite do plano, o `Conflict("quota_exceeded")` do núcleo passa adiante |
| `med_patients.active_patients` | pacientes | só medida; nenhum limite por número de pacientes |

Com a cobrança da plataforma desligada (`SKELETON_BILLING_ENABLED`, o padrão) nada muda. Preços, planos e limites são dados do catálogo da plataforma, nunca código ([guia de implantação](deployment-guide.md#4-planos-e-limites)).
