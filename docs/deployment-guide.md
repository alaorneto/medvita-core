# Guia de implantação

Para o operador da plataforma e para o administrador da clínica. As regras de instalação, atualização e operação do núcleo estão na documentação do Skeleton ([implantação](https://github.com/alaorneto/skeleton/blob/v0.46.0/docs/deployment.md) e [atualizações](https://github.com/alaorneto/skeleton/blob/v0.46.0/docs/updates.md)); este guia só cobre o que é próprio da suíte.

## 1. Operador da plataforma

1. Ligue as bibliotecas first-party de que a suíte depende: `SKELETON_BUNDLED_APPS=calendar,ledger`. Elas fornecem tabelas, serviços e telas de configuração em **Configurações → Apps**; não aparecem no menu nem têm disponibilidade ou ativação próprias.
2. Instale a suíte **Medvita Core** (`io.medvita.core`, com `med_patients`, `med_scheduling`, `med_records` e `med_finance`) de uma só vez pela fonte GitHub do repositório ([abaixo](#instalar-pela-fonte-github)), ou envie o `io.medvita.core-<versão>.sksuite` e os quatro `.skapp` da release na aba "Enviar pacote" de `/platform/updates/apps/` e use os digests juntos em "Instalar" (o plano vira o da suíte). Nos dois casos o agente precisa aprovar o publicador `katua-tech`. A suíte instalada é uma unidade: os quatro membros sobem, atualizam e saem juntos, sempre na mesma versão, e nenhum deles é instalado, atualizado ou retirado sozinho (`suite_member`).
3. Torne a suíte disponível para a organização da clínica em `/platform/suites/io.medvita.core/availability/` (ou `set_app_availability --suite`): a disponibilidade vale para os quatro membros de uma vez, e a tela de cada membro diz "Definida pela suíte". As bibliotecas `calendar` e `ledger` acompanham automaticamente as apps que dependem delas.
4. As tabelas de referência do prontuário vêm com a instalação (#353): ao migrar, o `med_records` carrega o que ainda falta, a partir da pasta `refdata` da app ([origem, versão e licença](../med_records/refdata/README.md)):

   - a **CID-10** do DATASUS (`cid10_datasus.csv`, categorias e subcategorias);
   - os **exames laboratoriais da TUSS** (ANS, tabela 22, grupo 4.03, `tuss_22_laboratorio.csv`), que o pedido de exames oferece ao lado dos marcadores e imprime com o código TUSS;
   - os **termos de laboratório do LOINC** (Regenstrief, versão 2.83, `loinc_laboratorio.csv`, #377), com o nome completo da variante pt-BR, que aparecem ao lado de todo código LOINC e validam o código do marcador próprio;
   - o **catálogo de marcadores** de referência `v1` (`lab_catalog_v1.csv`, #186), com faixas genéricas de adultos, cada uma com a fonte; o laboratório da clínica pode sobrepô-las na página "Catálogo de exames".

   Uma tabela já carregada fica como está: migrar de novo não muda nada. Quem mantém tabelas próprias desliga a carga com `MED_RECORDS_REFERENCE_DATA=off` no ambiente e usa os comandos, que validam o arquivo inteiro antes de gravar, numa transação, e dizem o número da linha de um erro:

   ```bash
   python -m django load_icd10 cid10.csv --confirm                                     # repetir só atualiza descrições
   python -m django load_tuss tuss.csv --version 202611 --confirm                      # repetir só atualiza termos
   python -m django load_loinc loinc.csv --version 2.83 --confirm                      # versão nova cria e atualiza, nunca apaga
   python -m django load_lab_catalog med_records/refdata/lab_catalog_v1.csv --version v1 --confirm
   ```

   Sem `--confirm`, os comandos só validam. Uma TUSS mais nova se carrega por cima (os pedidos já feitos guardam o código e o termo com que foram escritos); uma correção do catálogo de marcadores é uma versão nova (`--version v2`), que cria linhas novas sem alterar as da anterior. Os arquivos são gerados a partir dos oficiais por `tools/refdata_icd10.py`, `tools/refdata_tuss.py` e `tools/refdata_loinc.py` (este com o `Loinc_<versão>.zip` oficial, baixado com a conta gratuita do loinc.org). A página **Configurações › Prontuário › Bases de referência** mostra a versão e o número de registros de cada tabela carregada, e o aviso da licença do LOINC.

   A busca de CID-10 usa texto completo em português e partes de palavras. Para usar o índice trigram nos trechos e tolerar erro de digitação, a extensão `pg_trgm` (o `bootstrap.sql` do núcleo a cria quando o servidor a tem) precisa existir **antes** da migração 0031 do `med_records`, que só cria o índice trigram se a encontrar. Sem ela, a busca continua funcionando, sem tolerância a erro de digitação, e o trecho no meio de uma palavra só é procurado quando a busca indexada não acha nada.

5. Em `/platform/packages/`, crie os pacotes que levam as quatro apps (pacote base e, se quiser, add-ons) e, com a cobrança ligada, dê preço a cada um (seção 4).
6. Ative a marca Medvita: instalar a suíte não ativa o tema. Em `/platform/appearance/`, na tabela "Temas de apps", pré-visualize o tema "Medvita" (da app Pacientes) e clique em "Ativar". Ele troca as cores nos modos claro e escuro, o logo, o ícone, o nome do produto e o rodapé da instância; a marca própria de cada clínica continua valendo nas telas dela. Pelo console: `python manage.py appearance show` mostra o tema ativo. Uma instância que prefere enviar o pacote encontra o `medvita-theme-<versão>.zip` anexado à release. Desinstalar o `med_patients` tira o tema do catálogo e a instância volta ao tema do núcleo (a prévia de desinstalação avisa).

### Instalar pela fonte GitHub

O agente do núcleo lê o índice assinado (`skeleton-index.json`) da release Latest do repositório e baixa dele os pacotes. Desde a versão da suíte para o núcleo `v0.21.0`, o índice está no formato 4: a suíte `io.medvita.core` é um componente com o seu pacote assinado (`.sksuite`), que fixa o digest de cada um dos quatro `.skapp` ([a suíte instalada como unidade](https://github.com/alaorneto/skeleton/blob/v0.46.0/docs/updates.md#apps)). Só o agente `0.21.0` ou mais novo lê o formato 4; um agente anterior marca a fonte como indisponível (`catalogue_verification_failed`) até se atualizar (cartão "Agente de deployment" em "Atualizações da plataforma"). Instalar e atualizar são escolhas na tela, sem baixar nem enviar arquivo, editar arquivo do agente ou reiniciar serviço. Os passos abaixo valem para o núcleo `v0.21.0` em containers ([publicadores confiáveis e repositórios privados](https://github.com/alaorneto/skeleton/blob/v0.46.0/docs/updates.md#instalar-apps-de-outro-publicador)). Para chegar a ele de um núcleo anterior, veja a [seção 15](#15-ao-atualizar-para-o-núcleo-v0210). A suíte não fixa publicador no núcleo: `katua-tech` é só quem assina estes pacotes, e a instância decide se confia nele.

1. **Aprovar o publicador.** Baixe `katua-tech.pub.pem` da release e confira a impressão digital dela com a que o publicador divulga por outro canal (`openssl pkey -pubin -in katua-tech.pub.pem -outform DER | sha256sum`). Em `/platform/updates/`, aba **Publicadores**, informe o id `katua-tech`, cole a chave pública, confira a impressão digital mostrada e confirme. Um publicador cadastrado pela plataforma assina só aplicativos; o núcleo continua vindo do publicador do arquivo do agente. Com `platform_publishers: false` no `agent.json`, a aba fica só para leitura e o publicador entra pelo arquivo, como antes.
2. **Cadastrar a fonte.** Na aba **Fontes**, cadastre o repositório `alaorneto/medvita-core` com o publicador `katua-tech` e o canal `stable`. Se o repositório for privado, marque "Repositório privado" e cole no campo "Token de leitura desta fonte" um token fine-grained do GitHub com acesso só a esse repositório e só **Contents: Read-only**. O campo é só de escrita: o token fica com o agente e nunca volta à tela. Clique em **Verificar agora**.
3. **Instalar a suíte completa.** Em `/platform/updates/apps/`, a seção **Suítes** mostra o cartão **Medvita Core** com os quatro membros (`Pacientes`, `Agenda médica`, `Prontuário` e `Financeiro`). Clique em **Instalar a suíte completa** (ou **Completar a suíte**, se alguma das apps já estiver instalada). O agente baixa primeiro o `.sksuite` e confere a assinatura, o publicador e os digests que ele fixa, depois os quatro pacotes, confere a prévia (publicador `katua-tech`, núcleo compatível, migrations) e aplica tudo num único plano. As apps da suíte que já estavam instaladas avulsas são adotadas por ela. Uma app da suíte nunca é instalada nem atualizada sozinha: fora do plano da suíte, o agente recusa com `suite_member`. Sem a fonte, envie o `.sksuite` e os quatro `.skapp` da release juntos por **Enviar pacote**.
4. **Atualizar.** O agente consulta as fontes a cada 6 horas. Para uma versão nova da suíte no mesmo núcleo, o cartão da suíte mostra **Atualizar a suíte** (o mesmo plano sai de **Atualizar todas as apps**), que move os quatro membros para a versão nova numa operação. Ao subir a linha do núcleo em `/platform/updates/`, o agente confere a compatibilidade de todas as apps instaladas e oferece **Atualizar tudo para X**, levando o núcleo e a suíte inteira na mesma janela de manutenção; sem versão da suíte compatível com o destino, o passo fica bloqueado citando-a.

Mensagens comuns na aba Fontes:
- `publisher_not_approved`: falta o passo 1, ou o publicador foi retirado.
- `github_token_missing`: a fonte é privada e não tem token (passo 2).
- `github_token_rejected` ou `github_release_not_found`: o token foi recusado ou não enxerga o repositório.
- `source_index_missing`: a release mais recente ainda não tem o índice; logo depois de uma publicação, espere o workflow terminar.
- `catalogue_verification_failed`: o índice venceu (o publicador o renova todo mês, [publicação](releasing.md#o-índice-da-fonte-github)) ou está num formato que o agente não conhece (formato 4 antes do agente `0.21.0`).

## 2. Administrador da clínica

1. Ative a suíte **Medvita Core** na organização: os quatro membros ficam ativos numa transação, e desativar a suíte desativa os quatro, com dados e configuração preservados; ligar ou desligar um membro sozinho é recusado. No menu, no painel de apps e nas configurações, as quatro apps aparecem agrupadas sob o nome da suíte. Calendário e livro contábil são bibliotecas do núcleo, sem ativação própria nem entrada no menu. A ativação cria os grupos dos perfis da suíte, já com as permissões de tabela de cada um ([perfis da suíte](access-model.md#perfis-da-suíte)):
   - **Recepção**: cadastra pacientes, marca consultas, recebe no caixa; nunca lê o prontuário.
   - **Profissional de saúde** e **Médico**: atendem e escrevem no prontuário dos arquivos que lhes forem concedidos.
   - **Financeiro**: preços, caixa e relatórios.
   - **Administrador da clínica**: consulta os cadastros; administrar continua sendo do papel de administrador da organização.
2. Na tela de acesso do núcleo (`/o/<org>/access/`), ponha as pessoas nesses grupos. Os grupos dos perfis aparecem como "Oferecido por <app>": o nome, o papel e as permissões deles não se alteram por lá, só as pessoas. Não é preciso criar grupo nenhum à mão. Um add-on ativado soma as tabelas dele a esses grupos e pode trazer grupos próprios, que aparecem do mesmo jeito ([perfis de acesso](extension-points.md#perfis-de-acesso)).
3. Abra o assistente "Configuração da clínica" (em **Configurações → Medvita → Dados da clínica**, `/o/<org>/admin/`, ou direto em `/o/<org>/apps/med_patients/setup/clinic/`) e siga os passos (#242). Eles são obrigatórios e em ordem: cada um é uma página com um formulário e o botão "Salvar e continuar", a trilha no alto mostra o passo atual, e um passo só abre depois dos anteriores (a página de um passo adiantado leva ao primeiro pendente, com aviso). Para ter o lembrete no início da organização, inclua o quadro **Configuração da clínica** no início interno (**Configuração → Página inicial**, bloco de quadro): ele mostra "passo N de M" e "Continuar a configuração" só a quem tem `access.manage`; o início padrão do núcleo não traz quadros de app. Cada página já vem com os grupos dos perfis marcados; confira e envie:
   1. **Equipe**: os grupos dos perfis da suíte e quem está em cada um, com links para Pessoas e Grupos das Configurações; libera os próximos passos quando há ao menos um profissional em Médico ou Profissional de saúde.
   2. **Cadastro de pacientes**: escrito pela Recepção, pelo Profissional de saúde e pelo Médico, lido pelo Financeiro e pelo Administrador da clínica.
   3. **Consultório**: gerido pela Recepção (que também cuida da lista de espera) e lido pelos outros grupos.
   4. **Profissionais**: quem atende, vinculado à pessoa da organização, com conselho e número (só eles assinam atendimentos e documentos). Um por vez; "Continuar" aparece com o primeiro.
   5. **Tipos de atendimento**: o primeiro vem sugerido ("Consulta", 30 minutos). O tipo tem dois códigos: o **código** identifica o tipo na agenda; o **código de cobrança** é o código do item da tabela de preços que a consulta cobra.
   6. **Agendas e horários**: a agenda de cada profissional com a grade semanal, num formulário só. A Recepção escreve; os outros grupos leem.
   7. **Prontuário**: um arquivo da clínica para o Profissional de saúde e o Médico, ou um arquivo por profissional. A organização é escolhida de propósito; nunca marque a Recepção nem o Financeiro.
   8. **Caixa**: o caixa (Recepção e Financeiro recebem) e a tabela de preços (o Financeiro altera); o livro contábil padrão é criado e preparado.
   9. **Preços**: um valor por código de cobrança dos tipos particulares que ainda não têm preço.
   10. **Contas a pagar**: a carteira de contas a pagar da clínica (o Financeiro lança e paga; a Recepção não vê) e as contas de despesas e cartão de crédito da clínica no livro.
   11. **Pronto**: "Clínica pronta para usar", com os atalhos "Marcar a primeira consulta" e "Abrir o caixa".

   O que mudar daí em diante muda em **Configurações → Medvita**, na página de cada assunto. Um add-on pode acrescentar passos ([configurações](extension-points.md#configurações)).
4. Na página de cada agenda (**Agenda médica → Agendas**), cada pessoa baixa o `.ics` ou assina no celular o calendário das agendas que lê ("Assinar no celular": um link por pessoa e calendário, gerado na própria agenda médica).
5. Confira, em **Configurações → Apps → Livro contábil**, o plano de contas, as chaves do financeiro (receita de atendimentos, dinheiro, Pix, cartões, banco, aportes e retiradas) e o acesso dos membros ao livro (quem lê o livro vê a seção **Contabilidade** em **Financeiro → Relatórios**, com lançamentos e demonstrativos).
6. **Marca Medvita.** O fim do assistente lembra a marca enquanto o sistema mostra outra ("Skeleton"). O tema Medvita vale para a instância inteira e é ativado por quem administra a plataforma, em **Plataforma → Aparência**, na tabela "Temas de apps"; o lembrete leva a essa tela e some quando o nome do produto passa a ser Medvita.

Onde fica cada configuração. Com a suíte ativa, a seção **Configurações → Medvita** (`/o/<org>/admin/`) traz um cartão por assunto, só para quem tem `apps.manage` (o administrador da organização ou o gestor de apps): **Dados da clínica** (cadastro de pacientes e o assistente), **Agenda**, **Prontuário** e **Financeiro e notas**. O cartão abre a configuração já dentro da área de configuração, com uma aba por conceito ([interface](interface.md)). Um add-on ativo põe as telas dele nos mesmos assuntos e faz aparecer os que são só dele (**Mensagens e portal**, **Nutrição**, **Equipamentos e estoque**); as bibliotecas do núcleo ficam no grupo **Apps** ([configurações](extension-points.md#configurações)). Desativar a suíte tira a seção inteira (as quatro apps só se ativam e desativam juntas).

| Cartão | App | Abas |
|---|---|---|
| Configuração da clínica | Pacientes | o assistente (`/o/<org>/apps/med_patients/setup/clinic/`) |
| Pacientes | Pacientes | Cadastro · Importação de pacientes (`/o/<org>/apps/med_patients/settings/`) |
| Agenda médica | Agenda médica | Consultório · Profissionais · Salas · Tipos de atendimento · Agendas (grade, tipos, online e acesso de cada uma) (`/o/<org>/apps/med_scheduling/settings/`) |
| Prontuário | Prontuário | Arquivos clínicos · Modelos da clínica · Catálogo de exames (`/o/<org>/apps/med_records/settings/`). O administrador gere o acesso e não lê os prontuários sem concessão (#218) |
| Financeiro | Financeiro | Caixas · Tabela de preços (`/o/<org>/apps/med_finance/settings/`) |

O núcleo exige `apps.manage` só na entrada de cada app; as abas mantêm a autorização própria. Quem configura sem administrar a organização chega a elas pelo link "Configurar …" da rotina: a Recepção à configuração da agenda, o Financeiro à tabela de preços, quem escreve num arquivo clínico ao catálogo de exames e aos modelos da clínica. O menu de cada app só leva ao trabalho do dia.

## 3. O que cada grupo consegue fazer

| Grupo | Pacientes | Agenda | Prontuário | Financeiro |
|---|---|---|---|---|
| Recepção | cadastra e altera | marca, recebe a chegada, gere a lista de espera | nada | abre e fecha o caixa, recebe, emite recibo |
| Profissional de saúde, Médico | cadastra e altera | vê as agendas em que tem acesso | lê e escreve; assina o que escreve | nada |
| Financeiro | lê | vê a configuração | nada | recebe, altera preços, relatórios |
| Administrador da clínica | lê | vê a configuração | nada | nada |
| Administrador da organização | tudo, inclusive privacidade | tudo | tudo, inclusive a trilha de leitura | tudo |

## 4. Planos e limites

Os pacotes, os preços e os limites são dados da plataforma, nunca código ([pacotes](https://github.com/alaorneto/skeleton/blob/v0.46.0/docs/product-instances.md) e [limites da organização](https://github.com/alaorneto/skeleton/blob/v0.46.0/docs/organization-limits.md)). Sugestão de pacotes base, todos com as quatro apps: **Solo** (1 profissional ativo), **Consultório** (até 5) e **Clínica** (até 15), cada um com a franquia de usuários e MB que fizer sentido. O medidor `med_scheduling.active_professionals` conta os profissionais ativos e limita o cadastro e a reativação pelo limite da organização: o padrão da instância, o acréscimo da agenda em `/platform/apps/med_scheduling/availability/` e o ajuste por organização em `/platform/organizations/<id>/limits/`. Sem nenhum desses valores, não há limite. `med_patients.active_patients` só mede.

### Landing page e contratação

Quem abre o endereço da instância sem ter entrado vê a landing page do Medvita, escolhe o Core ou o Business, com ou sem o Nutri, cria a conta e entra (#452). Instalar a suíte não publica nada; o administrador da plataforma faz uma vez:

1. **Pacotes.** Em `/platform/packages/`, crie os pacotes base `core` (as quatro apps do Core) e `business` (as do Core e as do Medvita Business) e o add-on `nutri` (Alimentos e Nutrição clínica), com **Oferecido no cadastro** marcado e, com a cobrança ligada, o preço de cada um. Se os códigos forem outros, informe-os no passo 3.
2. **Cadastro.** Ligue `SKELETON_ORGANIZATION_SIGNUP_ENABLED` (a pessoa cria a clínica) e `SKELETON_PUBLIC_SIGNUP` (quem não tem conta cria uma). Antes de vender em produção, siga o [guia de abertura com cobrança](https://github.com/alaorneto/skeleton/blob/v0.46.0/docs/billing-launch.md).
3. **Página.** Em `/platform/appearance/home/`, no cartão "Modelo da página", escolha "Medvita". Preencha WhatsApp, e-mail, privacidade e termos, confira em "Pré-visualizar" e publique.

A página nunca guarda preço: ela lê o catálogo, com até 30 segundos de atraso, e o cadastro calcula o valor de novo. Um pacote que não existe ou não está à venda perde o botão de contratar. Com o cadastro fechado, os botões levam ao WhatsApp ou ao e-mail informado e, sem os dois, ao login.

## 5. Dados de demonstração

Num ambiente de desenvolvimento, com as quatro apps configuradas numa organização sem pacientes:

```bash
python tools/demo_data.py --org <slug> --as <e-mail de um administrador> --confirm
```

O script cria profissionais, salas, tipos particulares e de convênio, agendas com grade (a do segundo profissional atende por ordem de chegada à tarde), pacientes fictícios, consultas com hora e por ordem de chegada, a fila de hoje quando é dia útil, atendimentos assinados e contas, só pelos serviços públicos. Ele recusa rodar fora dos perfis de desenvolvimento e teste e numa organização que já tenha paciente.

## 6. Ao atualizar uma clínica que já tem agendas

A partir do núcleo `v0.4.0`, o calendário de cada agenda de atendimento é gerenciado pela agenda médica: o serviço do calendário não o renomeia, compartilha nem exclui, e o acesso dele só muda junto com o da agenda. As agendas criadas depois da atualização já nascem assim. Para as que existiam antes, quem gerencia o acesso abre **Configurações → Apps → Agenda médica → Agendas** e usa "Vincular à agenda médica" uma vez; o aviso some quando não há mais nada a vincular, e repetir o passo não muda nada.

## 7. Ao atualizar para o núcleo `v0.6.0`

A partir do núcleo `v0.6.0`, o MFA é exigido em produção do administrador da plataforma (sem como desligar) e, por padrão, de quem tem papel administrativo na organização (`SKELETON_REQUIRE_ADMIN_MFA`, na tela da instância). Até cadastrar o autenticador, essas pessoas só veem as páginas de MFA. Avise o administrador da clínica antes de atualizar. Como a clínica guarda dado de saúde, vale também ligar a política da organização para todos os membros (**Configurações → Segurança**, `mfa_policy=all`); quem perder o autenticador e os códigos de recuperação é atendido pelo administrador da plataforma, que redefine o MFA. As regras estão na autenticação da documentação do [núcleo v0.6.0](https://github.com/alaorneto/skeleton/blob/v0.6.0/docs/authentication-sso.md#mfa-cifrado-e-obrigatório).

## 8. Ao atualizar para o núcleo `v0.8.0`

O agente não pula uma linha minor do núcleo: de `0.6.x` o caminho é `0.6.x → 0.7.0 → 0.8.0`, cada passo com as migrations dele ([atualizações](https://github.com/alaorneto/skeleton/blob/v0.11.1/docs/updates.md)). Instale a suíte compatível com a `v0.8.0` só depois do último passo. A partir da `v0.7.0`, a agenda e o livro contábil do núcleo são bibliotecas first-party instaladas sozinhas com as apps que as exigem, e os avisos (como "Paciente chegou") têm texto de fábrica que a organização pode ligar, desligar e editar em **Configurações → Notificações** ([notificações](https://github.com/alaorneto/skeleton/blob/v0.11.1/docs/notifications.md)).

## 9. Ao atualizar para o núcleo `v0.11.1`

De `0.8.x` o caminho é `0.8.x → 0.9.0 → 0.10.0 → 0.11.0 → 0.11.1`, um passo por vez, cada um com as migrations dele ([atualizações](https://github.com/alaorneto/skeleton/blob/v0.11.1/docs/updates.md)); a `0.11.1` corrige a atualização da `0.11.0` em instalações com dados de fluxos, então não pare na `0.11.0`. Instale a suíte compatível com a `v0.11.1` só depois do último passo: ela traz em cada app a migration `*_record_infrastructure` que o núcleo pede desde a `0.11.0` (proteção de `created_at`/`created_by`), aplicada pelo `migrate` da instalação.

A `v0.11.0` endurece a segurança com padrões novos que valem sem mudança do lado da instalação (envelopes de clientes nativos sem assinatura recusados, entre outros): leia as mudanças incompatíveis no [CHANGELOG do núcleo](https://github.com/alaorneto/skeleton/blob/v0.11.1/CHANGELOG.md) antes de atualizar. A suíte não tem cliente nativo nem consumidor de eventos próprio; a app de referência dos testes passou a dizer o dono de cada consumidor (`owner_app`).

## 10. Ao atualizar para o núcleo `v0.12.0`

De `0.11.x` o próximo passo é a `0.12.0` ([atualizações](https://github.com/alaorneto/skeleton/blob/v0.12.0/docs/updates.md)). Instale a suíte compatível com a `v0.12.0` só depois dele. A quebra da `v0.12.0` é só da operação do agente de deployment: ele roda apenas em containers. Uma instalação com systemd, com o backend Compose do host ou com `agent-install` precisa migrar para os containers do núcleo antes do passo. Num cluster, retire também as variáveis `SKELETON_CLUSTER_URL`, `SKELETON_CLUSTER_DIR`, `SKELETON_CLUSTER_BIND` e `SKELETON_CLUSTER_PORT`: o canal 9443 entre agentes deixou de existir, e a coordenação passou para o PostgreSQL. Leia as mudanças incompatíveis no [CHANGELOG do núcleo](https://github.com/alaorneto/skeleton/blob/v0.12.0/CHANGELOG.md). Para as apps da suíte não há mudança de dados nem de configuração.

## 11. Ao atualizar para o núcleo `v0.15.0`

De `0.12.x` o caminho é `0.12.x → 0.13.0 → 0.14.0 → 0.15.0`, um passo por vez ([atualizações](https://github.com/alaorneto/skeleton/blob/v0.15.0/docs/updates.md)). Instale a suíte compatível com a `v0.15.0` só depois do último passo.

- A quebra da `v0.14.0` é da cobrança: os produtos por app e os termos de preço (`limits`, franquias, trial) foram substituídos por pacotes (pacote base e add-ons, [cobrança](https://github.com/alaorneto/skeleton/blob/v0.15.0/docs/billing.md)). Antes do passo, deixe no máximo um preço ativo por produto e moeda; depois, ponha as quatro apps num pacote, dê preço a ele e atribua-o às organizações. Um limite de profissionais que vinha do plano passa a vir dos limites da organização (seção 4).
- A `v0.14.0` também traz o cadastro de publicadores e do token de cada fonte privada pela plataforma: uma instância que aprovou `katua-tech` no `agent.json` pode deixá-lo lá ou retirá-lo do arquivo e cadastrá-lo na aba **Publicadores** (seção 1).
- Leia as mudanças incompatíveis no [CHANGELOG do núcleo](https://github.com/alaorneto/skeleton/blob/v0.15.0/CHANGELOG.md). Para as apps da suíte não há mudança de dados.
- As telas da suíte passam a mostrar o que os add-ons contribuem pelos encaixes de interface do núcleo. Um add-on que ainda usa os registries de tela antigos (abas, painéis e ações) continua aparecendo até a 0.5.0 da suíte, que os retira ([registries de tela depreciados](extension-points.md#registries-de-tela-depreciados)): confira com o publicador do add-on a versão que contribui pelos encaixes antes de atualizar para a 0.5.0.
- Os perfis da suíte (seção 2) chegam às organizações que já usam as apps na reconciliação que roda depois do `migrate` (ou com `python manage.py reconcile_app_profiles`). Os grupos criados antes à mão não são tocados: um deles com o mesmo nome de um perfil (Recepção, Financeiro) faz o grupo do perfil se chamar "Recepção (app)" ou "Financeiro (app)", e o aviso sai no comando. A clínica pode continuar com os grupos que já tem: as concessões existentes continuam valendo, e um grupo de perfil só abre um registro (cadastro, consultório, agenda, arquivo clínico, caixa) depois de receber a concessão nele.

## 12. Ao atualizar para o núcleo `v0.16.0`

De `0.15.x` o próximo passo é a `0.16.0` ([atualizações](https://github.com/alaorneto/skeleton/blob/v0.16.0/docs/updates.md)), sem mudança incompatível. Instale a suíte compatível com a `v0.16.0` só depois dele. A versão traz o que o teste de uso pediu ao núcleo: concessões de registro escolhidas pelo nome, convites com nome e sem repetição, orientação no primeiro acesso para liberar e ativar as apps, o menu que esconde a entrada de uma app de quem não tem acesso e o calendário no fuso da organização. Para as apps da suíte não há mudança de dados nem de configuração.

## 13. Ao atualizar para o núcleo `v0.17.0` e `v0.18.0`

De `0.16.x`, o agente avança uma linha minor por vez: `0.16.x → 0.17.0 → 0.18.0` ([atualizações](https://github.com/alaorneto/skeleton/blob/v0.18.0/docs/updates.md)).

- **Atualize o agente para `v0.17.0` antes de ler o índice v3.** A partir da release que declara `suite.json` (#243), `skeleton-index.json` sai no formato 3 (`catalog_version: 3`), que agentes anteriores à `v0.17.0` recusam (`catalogue_verification_failed`).
- A partir da `v0.17.0`, o agente confere todas as apps instaladas em cada passo do núcleo e oferece **Atualizar tudo para X** (núcleo + apps compatíveis no mesmo plano), **Atualizar todas as apps** e **Instalar a suíte completa** para `io.medvita.core`.
- A `v0.18.0` acrescenta o assistente de configuração contribuído pelas apps, telas de configuração dentro da área de configurações e contêineres com leitura administrativa fechada sem concessão; para as apps da suíte nesta versão não há mudança de dados nem de configuração.

## 14. Ao atualizar para o núcleo `v0.19.0`

De `0.18.x`, o próximo passo é a `v0.19.0` ([atualizações](https://github.com/alaorneto/skeleton/blob/v0.19.0/docs/updates.md)). A `v0.19.0` retira do menu e das rotas de membro as bibliotecas first-party (`org.skeleton.calendar` e `org.skeleton.ledger`), mantendo nelas apenas as telas de configuração em **Configurações → Apps**. Atualize as quatro apps da suíte junto com o núcleo (**Atualizar tudo para 0.19.0**): a agenda médica passa a oferecer o download `.ics` e a assinatura do calendário nas próprias telas (`#245`), e o financeiro passa a oferecer a consulta somente leitura de lançamentos e demonstrativos na seção **Contabilidade** (`#246`). Não há mudança de dados nem de migrations.

## 15. Ao atualizar para o núcleo `v0.21.0`

A versão da suíte para a `v0.21.0` (a `0.9.0`) exige o núcleo `>=0.21.0,<0.22.0` e declara a suíte em cada app; a `0.8.0` exige `<0.20.0`. A ponte **`0.8.1`** (#267) aceita os núcleos `0.19`, `0.20` e `0.21` e não declara a suíte: é ela que acompanha o núcleo até a `0.21`.

1. **Agente `0.21`.** O índice desta fonte está no formato 4, que só o agente `0.21.0` ou mais novo lê. Confira a versão no cartão "Agente de deployment" em `/platform/updates/` e, se for anterior, atualize-o por ali (ele também se atualiza sozinho, pelo pacote próprio). Com o agente `0.21`, o núcleo vai direto da `0.19.x` à `0.21.0`, sem parar na `0.20` ([passo a passo e a regra de linhas](https://github.com/alaorneto/skeleton/blob/v0.46.0/docs/updates.md#passo-a-passo-e-a-regra-de-linhas)).
2. **Apps na ponte `0.8.1`, ainda no núcleo `0.19`.** Em `/platform/updates/apps/`, em "Atualizações disponíveis", use **Atualizar todas as apps** e confira na coluna "Nova versão" que as quatro vão para a `0.8.1`. Ela é a versão mais nova que aceita o núcleo `0.19`, então a `0.9.0` não entra neste passo.
3. **Núcleo `0.21`.** Em `/platform/updates/`, escolha a `0.21.0` e use **Atualizar só o necessário**, que leva só o núcleo, porque nenhuma app precisa mudar junto.

   Não use **Atualizar tudo para 0.21.0**. Ele escolhe as apps `0.9.0`, que só se movem com a suíte, e o agente recusa com `suite_member` (#271).

   Com as apps ainda na `0.8.0`, a tela do núcleo `0.19` nem mostra **Atualizar só o necessário**. As quatro apps precisam mudar com o núcleo, e o núcleo `0.19` só oferece o botão quando alguma app pode ficar onde está. Por isso o passo 2 vem antes (#273).
4. **Suíte `0.9.0`.** Em `/platform/updates/apps/`, use **Completar a suíte** no cartão **Medvita Core**: o plano leva as quatro à `0.9.0` e registra a suíte, que as adota. Daí em diante a suíte é disponibilizada, ativada, atualizada e removida inteira (seções 1 e 2). Até lá, o check `skeleton.W063` não aparece: as apps da `0.8.1` não declaram a suíte.

Com o agente `0.19` (antes de ele se atualizar), o núcleo sobe uma linha minor por vez e a fonte aparece indisponível; atualize o agente primeiro (passo 1). Não há mudança de dados em nenhum passo. Este caminho foi seguido numa instância com o núcleo `0.19.1`, o agente `0.21` e as apps `0.8.0`, em 2026-12-07.

- **Versões anteriores no índice.** As versões até a `0.8.x` continuam no índice como apps; o cartão "Instalar a suíte completa" delas (formato 3) saiu do índice, porque o núcleo não publica uma suíte sem pacote assinado ao lado de uma assinada ([publicação](releasing.md#o-índice-da-fonte-github)).
- **Páginas dentro do orçamento.** O núcleo mede o tempo de cada página (`SKELETON_REQUEST_BUDGET_MS`, padrão 300 ms) e registra as lentas no log `http.slow_request`; a suíte não chama o agente nem serviço externo ao desenhar páginas.
- Não há mudança de dados das apps da suíte nem migrations novas.

## 16. Ao atualizar para o núcleo `v0.22.0`

A versão da suíte para a `v0.22.0` exige o núcleo `>=0.22.0,<0.23.0`, e a anterior (`0.10.0`) exige `<0.22.0`. Por isso o núcleo e a suíte sobem juntos, num plano só ([a suíte junto com o resto](https://github.com/alaorneto/skeleton/blob/v0.46.0/docs/updates.md#apps)):

1. Em `/platform/updates/`, escolha a `0.22.0` e use **Atualizar tudo para 0.22.0**. O passo do núcleo leva a suíte inteira na versão compatível.
2. Não use **Atualizar só o necessário**: a suíte `0.10.0` não funciona com o núcleo `0.22`, e o passo fica bloqueado citando-a.

O núcleo `0.22` traz as integrações externas das apps (HTTP de saída, segredos, webhooks de entrada, links públicos e e-mail). A suíte ainda não as usa; elas servem às apps do Medvita Business. Uma instância que vá instalar uma app que guarda segredos ou recebe webhooks precisa do keyring `APP_SECRET_ENCRYPTION_KEYS` do núcleo ([implantação do núcleo](https://github.com/alaorneto/skeleton/blob/v0.46.0/docs/deployment.md)). Não há mudança de dados nem migration nova nas apps da suíte.

## 17. Ao atualizar para o núcleo `v0.24.0`

A versão da suíte para a `v0.24.0` exige o núcleo `>=0.24.0,<0.25.0`, e a anterior (`0.11.0`) exige `<0.23.0`. A linha `0.23` do núcleo não tem versão da suíte: o agente vai direto até a `0.24.0` sobre a linhagem assinada do núcleo. Como na [seção 16](#16-ao-atualizar-para-o-núcleo-v0220), o núcleo e a suíte sobem juntos, num plano só: em `/platform/updates/`, escolha a `0.24.0` e use **Atualizar tudo para 0.24.0**. **Atualizar só o necessário** fica bloqueado citando a suíte `0.11.0`.

O núcleo `0.23` trouxe os segredos de app da instância ([integrações externas das apps](https://github.com/alaorneto/skeleton/blob/v0.46.0/docs/extending.md#integrações-externas-das-apps)): uma app declara um segredo comum a todas as organizações, como o segredo de assinatura de um provedor, e o operador da plataforma o grava uma vez em **Plataforma › Aplicativos › app › Segredos da instância**. A suíte não declara nenhum; eles servem às apps do Medvita Business. O núcleo `0.24` grava registros com menos idas ao banco, lê as permissões de tabela uma vez por requisição e acorda o worker de jobs assim que um job é enfileirado: uma operação demorada disparada por uma tela começa sem esperar até um segundo. O worker de jobs passa a abrir uma segunda conexão com o banco, só para esse aviso; some uma conexão por nó na conta de `max_connections` ([alta disponibilidade do núcleo](https://github.com/alaorneto/skeleton/blob/v0.46.0/docs/high-availability.md)). Não há mudança de dados nem migration nova nas apps da suíte.

## 18. Ao atualizar para o núcleo `v0.27.0`

A versão da suíte que sai com o sistema de design de `design/` (#317) exige o núcleo `>=0.27.0,<0.28.0` (#344), e a anterior exige `<0.25.0`. As linhas `0.25` e `0.26` do núcleo não têm versão da suíte: o agente vai direto até a `0.27.0` sobre a linhagem assinada. Como nas seções anteriores, o núcleo e a suíte sobem juntos, num plano só: em `/platform/updates/`, escolha a `0.27.0` e use **Atualizar tudo para 0.27.0**.

O núcleo `0.25` trouxe o casco em duas colunas, a busca como paleta de comandos (`Ctrl K`), os componentes do sistema de design e a central de Ajuda; a biblioteca Agenda passou a se chamar **Calendário** (só o nome, em **Configurações › Apps**). O núcleo `0.26` agrupa as apps do trilho por assunto: a suíte declara **Atendimento** (Agenda médica, Pacientes, Prontuário) e **Gestão** (Financeiro); um assunto com uma app só se junta ao grupo vizinho, então a clínica só vê o título "Gestão" quando outra app de gestão, como as do Medvita Business, está instalada. O núcleo `0.26.1` mantém no trilho a ordem da suíte, com a Agenda médica primeiro ([alaorneto/skeleton#1316](https://github.com/alaorneto/skeleton/issues/1316)), e o `0.27.0` abre às apps a linha do dia que a recepção mostra ([alaorneto/skeleton#1314](https://github.com/alaorneto/skeleton/issues/1314)).

As quatro apps ganham uma migration do índice de listagem das tabelas expostas ([alaorneto/skeleton#1224](https://github.com/alaorneto/skeleton/issues/1224)): ela só cria índices, roda na atualização e não muda dado nenhum.

## 19. Ao atualizar para o núcleo `v0.28.0`

A versão da suíte para a `v0.28.0` exige o núcleo `>=0.28.0,<0.29.0` (#368), e a anterior (`0.12.x`) exige `<0.28.0`. Como nas seções anteriores, o núcleo e a suíte sobem juntos, num plano só: em `/platform/updates/`, escolha a `0.28.0` e use **Atualizar tudo para 0.28.0**. **Atualizar só o necessário** fica bloqueado citando a suíte `0.12.x`.

O núcleo `0.28` organiza a configuração da organização em áreas com abas ([alaorneto/skeleton#1323](https://github.com/alaorneto/skeleton/issues/1323)); as telas de configuração das quatro apps continuam no grupo **Medvita Core**, com os mesmos endereços. A app de Suporte do núcleo, onde a instância a instalou, passa a vir ligada nas organizações que nunca a ligaram nem desligaram, e o administrador da clínica pode desligá-la em **Configuração › Aplicativos** ([alaorneto/skeleton#1327](https://github.com/alaorneto/skeleton/issues/1327)). A Ajuda aparece em todas as telas, com os artigos das apps das organizações da pessoa ([alaorneto/skeleton#1328](https://github.com/alaorneto/skeleton/issues/1328)). Não há mudança de dados nem migration nova nas apps da suíte.

## 20. Ao atualizar para o núcleo `v0.29.0`

A versão da suíte para a `v0.29.0` exige o núcleo `>=0.29.0,<0.30.0` (#383), e a anterior (`0.13.x`) exige `<0.29.0`. Como nas seções anteriores, o núcleo e a suíte sobem juntos, num plano só: em `/platform/updates/`, escolha a `0.29.0` e use **Atualizar tudo para 0.29.0**. **Atualizar só o necessário** fica bloqueado citando a suíte `0.13.x`.

O núcleo `0.29` busca no servidor as opções das listas de escolha longas e filtra as listas enquanto se digita ([alaorneto/skeleton#1348](https://github.com/alaorneto/skeleton/issues/1348)), oferece às apps um campo cifrado com o keyring das apps ([alaorneto/skeleton#1341](https://github.com/alaorneto/skeleton/issues/1341)) e monta uma vez por requisição o queryset autorizado das tabelas ([alaorneto/skeleton#1343](https://github.com/alaorneto/skeleton/issues/1343)). A suíte ainda não usa o campo cifrado, então nenhuma instância precisa de configuração nova por causa dela. Não há mudança de dados nem migration nova nas apps da suíte.

### A suíte nas buscas do núcleo (#378)

A partir da versão da suíte que traz o #378 (no mesmo núcleo `0.29`), a suíte usa essas buscas e apaga as suas: a escolha do paciente (marcação, lista de espera, conta nova), o CID-10 dos diagnósticos e os exames do pedido buscam numa rota de cada app só por `POST`, e os filtros de lista são o campo do núcleo. Os diagnósticos já gravados ficam como estão, inclusive os digitados antes de o catálogo CID-10 ser carregado; sem o catálogo, o diagnóstico continua digitado como código e descrição, uma linha por diagnóstico. Não há configuração nova nem mudança de dados.

## 21. Ao atualizar para o núcleo `v0.31.0`

A versão da suíte para a `v0.31.0` exige o núcleo `>=0.31.0,<0.32.0` (#395), e a anterior (`0.15.x`) exige `<0.30.0`. Como nas seções anteriores, o núcleo e a suíte sobem juntos, num plano só: em `/platform/updates/`, escolha a `0.31.0` e use **Atualizar tudo para 0.31.0**. **Atualizar só o necessário** fica bloqueado citando a suíte `0.15.x`. O núcleo vai direto da `0.29` à `0.31`.

O núcleo `0.30` entrega às apps os bytes do PDF de um documento disponível, conferidos contra o SHA-256 gravado ao selar ([alaorneto/skeleton#1356](https://github.com/alaorneto/skeleton/issues/1356)). O `0.31` grava um PDF derivado de um documento, como o assinado, no mesmo registro e com a leitura do original ([alaorneto/skeleton#1394](https://github.com/alaorneto/skeleton/issues/1394)); a página do documento derivado mostra a etiqueta dele e leva ao original. A migration nova é do núcleo (`sk_documents`). A suíte não usa nada disso; quem usa é a Assinatura digital do Medvita Business. Não há configuração nova, mudança de dados nem migration nova nas apps da suíte.

## 22. Ao atualizar para o núcleo `v0.32.0`

A versão da suíte para a `v0.32.0` exige o núcleo `>=0.32.0,<0.33.0` (#398), e a anterior (`0.16.x`) exige `<0.32.0`. Como nas seções anteriores, o núcleo e a suíte sobem juntos, num plano só: em `/platform/updates/`, escolha a `0.32.0` e use **Atualizar tudo para 0.32.0**. **Atualizar só o necessário** fica bloqueado citando a suíte `0.16.x`.

O núcleo `0.32` só acrescenta ao kit de testes um dublê do motor de PDF, para os testes das apps gerarem documentos sem o WeasyPrint ([alaorneto/skeleton#1397](https://github.com/alaorneto/skeleton/issues/1397)). Nada muda numa instância em funcionamento: não há configuração nova, mudança de dados nem migration nova, no núcleo ou nas apps da suíte.

## 23. Ao atualizar para o núcleo `v0.33.0`

A versão da suíte para a `v0.33.0` exige o núcleo `>=0.33.0,<0.34.0` (#404), e a anterior (`0.17.x`) exige `<0.33.0`. Como nas seções anteriores, o núcleo e a suíte sobem juntos, num plano só: em `/platform/updates/`, escolha a `0.33.0` e use **Atualizar tudo para 0.33.0**. **Atualizar só o necessário** fica bloqueado citando a suíte `0.17.x`.

O núcleo `0.33` traz:

- o link público permanente, com query declarada e documento anexado, para as apps que o declaram ([alaorneto/skeleton#1404](https://github.com/alaorneto/skeleton/issues/1404)). Nenhuma app da suíte o declara; ele serve à verificação do documento assinado do Medvita Business;
- o destaque e os acessos recentes na busca global ([alaorneto/skeleton#1382](https://github.com/alaorneto/skeleton/issues/1382), [#1384](https://github.com/alaorneto/skeleton/issues/1384));
- as imagens nos campos de texto formatado e nos documentos ([alaorneto/skeleton#1371](https://github.com/alaorneto/skeleton/issues/1371)).

O núcleo traz migrations próprias (links públicos, imagens dos documentos e dos anexos, acessos recentes), aplicadas na atualização. As apps da suíte não têm configuração nova, mudança de dados nem migration nova.

## 24. Ao atualizar para o núcleo `v0.34.0`

A suíte 0.20.x exige Skeleton abaixo de 0.34.0. A nova faixa é `>=0.34.0,<0.35.0` (#411). Em `/platform/updates/`, selecione a versão 0.34.0 e atualize o núcleo e a suíte no mesmo plano.

Antes de migrar, confira no banco da instância se `SELECT extnamespace::regnamespace FROM pg_extension WHERE extname = 'pg_trgm'` retorna `public`. Se a extensão estiver ausente, siga o [procedimento do Skeleton](https://github.com/alaorneto/skeleton/blob/v0.46.0/docs/deployment.md) para instalá-la como operador. Reserve uma janela de manutenção e espaço para os índices GIN e o WAL. A criação dos índices pode bloquear escritas.

A atualização aplica as migrations do núcleo. As quatro apps mantêm a busca lexical existente e não exigem migrations novas.

## 25. Ao atualizar para o núcleo `v0.35.0`

A suíte 0.23.x exige Skeleton abaixo de 0.35.0. A nova faixa é `>=0.35.0,<0.36.0` (#430). Em `/platform/updates/`, selecione a versão 0.35.0 e atualize o núcleo e a suíte no mesmo plano.

O núcleo `0.35` traz o portal que as apps do Medvita Business usam: o documento gerado entregue à pessoa externa, o convite por telefone, a inscrição aberta por uma app e o endereço do portal. A suíte aplica uma migration no Prontuário (a origem `portal` dos registros de acesso, #424); as outras apps não têm migrations novas.

## 26. Ao atualizar para o núcleo `v0.36.0`

A suíte 0.24.x exige Skeleton abaixo de 0.36.0. A nova faixa é `>=0.36.0,<0.37.0` (#435). Em `/platform/updates/`, selecione a versão 0.36.0 e atualize o núcleo e a suíte no mesmo plano.

O núcleo `0.36` traz o certificado de cliente na chamada externa de uma app, que a NFS-e nacional do Medvita Business usa. A suíte aplica uma migration na Agenda médica (o bloqueio de sala e equipamento, #432); as outras apps não têm migrations novas.

## 27. Ao atualizar para o núcleo `v0.37.0`

A suíte 0.25.x exige Skeleton abaixo de 0.37.0. A nova faixa é `>=0.37.0,<0.38.0` (#441). Em `/platform/updates/`, selecione a versão 0.37.0 e atualize o núcleo e a suíte no mesmo plano.

O núcleo `0.37` traz o link público que aceita envio de formulário, que a Recepção do Medvita Business usa no totem e no link de chegada. A suíte não tem migrations novas: a chegada informada pelo paciente (#437) e a marcação pelo sistema para o paciente (#439) só acrescentam serviços.

## 28. Ao atualizar para o núcleo `v0.38.0`

A suíte 0.26.x exige Skeleton abaixo de 0.38.0. A nova faixa é `>=0.38.0,<0.39.0` (#443). Em `/platform/updates/`, selecione a versão 0.38.0 e atualize o núcleo e a suíte no mesmo plano.

O núcleo `0.38` deixa uma app emitir o próprio link público pela pessoa do portal, que a Telemedicina do Medvita Business usa na entrada na sala pelo portal. Ele também corrige a página das apps do portal da organização, que respondia com erro quando uma app com portal estava ativa. A suíte não tem migrations novas nem muda serviços.

## 29. Ao atualizar para o núcleo `v0.40.0`

A suíte 0.28.x exige Skeleton abaixo de 0.39.0. A nova faixa é `>=0.40.0,<0.41.0` (#451); nenhuma versão da suíte usa o núcleo `0.39`. Em `/platform/updates/`, selecione a versão 0.40.0 e atualize o núcleo e a suíte no mesmo plano.

O núcleo `0.40` traz as landing pages em pacote e leva o plano escolhido nelas até o cadastro. A suíte passa a trazer a landing page do Medvita, que só aparece depois de publicada ([landing page e contratação](#landing-page-e-contratação)). A suíte não tem migrations novas nem muda serviços.

## 30. Ao atualizar para o núcleo `v0.41.0`

A suíte 0.29.x exige Skeleton abaixo de 0.41.0. A nova faixa é `>=0.41.0,<0.42.0` (#469). Em `/platform/updates/`, selecione a versão 0.41.0 e atualize o núcleo e a suíte no mesmo plano.

O núcleo `0.41` deixa uma app aceitar um corpo maior no webhook que recebe documentos, que a Interoperabilidade do Medvita Business usa para os laudos de laboratório. Se o proxy limita o corpo das requisições, o caminho `/hooks/` precisa aceitar pelo menos 10 MiB. A suíte não tem migrations novas nem muda serviços.

## 31. Ao atualizar para o núcleo `v0.43.0`

As suítes 0.30.x e 0.31.x exigem Skeleton abaixo de 0.42.0. A nova faixa é `>=0.43.0,<0.44.0` (#459). Em `/platform/updates/`, selecione a versão 0.43.0 e atualize o núcleo e a suíte no mesmo plano.

O núcleo `0.42` deixa cada app dizer o que entra no menu, no Início e na Configuração de cada pessoa. A suíte usa isso para mostrar a cada perfil só o que é dele. O menu passa a ser por assunto e na ordem do trabalho de cada pessoa, o **Início** abre com o que ela tem a fazer agora ([#460](https://github.com/alaorneto/medvita-core/issues/460), [início por perfil](interface.md#início-por-perfil)) e as telas de configuração passam do grupo **Medvita Core** para a seção **Medvita**. Quem decide é o acesso que a pessoa já tem: nenhum grupo nem concessão muda, e não há o que reconfigurar. O núcleo tem migrations próprias, aplicadas na atualização, e os endereços de tela que mudaram de lugar continuam respondendo.

O núcleo `0.43` não muda serviços nem tem migrations: ajusta os menus de mais ações e a borda do campo em foco, e atualiza bibliotecas com correções de segurança. Quem está no `0.41` vai direto a ele, sem parar no `0.42`.

## 32. Ao atualizar para o núcleo `v0.44.0`

As suítes 0.32.x a 0.34.x exigem Skeleton abaixo de 0.44.0. A nova faixa é `>=0.44.0,<0.45.0` (#486). Em `/platform/updates/`, selecione a versão 0.44.0 e atualize o núcleo e a suíte no mesmo plano.

O núcleo `0.44` não muda serviços nem tem migrations: traz a [instalação de produção em um nó pelo setup](https://github.com/alaorneto/skeleton/blob/v0.44.0/docs/deployment.md#instalar-em-produção-1520) e corrige o Suporte no `compose.yaml` e os filtros de Tarefas. A suíte não tem migrations novas.

## 33. Ao atualizar para o núcleo `v0.45.0`

A suíte 0.35.x exige Skeleton abaixo de 0.45.0. A nova faixa é `>=0.45.0,<0.46.0` (#488). Em `/platform/updates/`, selecione a versão 0.45.0 e atualize o núcleo e a suíte no mesmo plano.

O núcleo `0.45` não tem migrations: permite [incluir outros nós pela tela](https://github.com/alaorneto/skeleton/blob/v0.45.0/docs/high-availability.md) numa instância instalada pelo setup, com uma só configuração para todos. Quem continua com um nó não precisa mudar nada. A suíte não tem migrations novas.

## 34. Ao atualizar para o núcleo `v0.46.0`

A suíte 0.36.x exige Skeleton abaixo de 0.46.0. A nova faixa é `>=0.46.0,<0.47.0` (#490). Atualize antes o agente para a versão 1.2.0 ou mais nova, que é quem faz as conferências abaixo; depois, em `/platform/updates/`, selecione a versão 0.46.0 e atualize o núcleo e a suíte no mesmo plano.

A partir desta versão cada app diz no manifesto o que a instância precisa ter, e o agente confere antes de começar ([requisitos da instância](https://github.com/alaorneto/skeleton/blob/v0.46.0/docs/extending.md#requisitos-da-instância)). Nesta suíte só **Pacientes** pede algo: o servidor de email (`EMAIL_URL`), recomendado, para os avisos e documentos enviados ao paciente. A falta dele aparece na conferência e não impede a atualização. O núcleo não tem migrations, e a suíte também não.

O agente também confere se o PostgreSQL tem travas suficientes para desfazer a operação. Quem instalou pelos arquivos Compose do Skeleton recria o container do banco com o arquivo da versão nova; em outro PostgreSQL, veja [travas da restauração](https://github.com/alaorneto/skeleton/blob/v0.46.0/docs/deployment.md#travas-da-restauração-1542).
