# Publicação

As quatro apps andam num trem de versão, que é a versão da suíte `io.medvita.core`: o `suite.json` da raiz (o manifesto da suíte, `kind: "suite"`) e os quatro `manifest.json` têm sempre a mesma versão, escrita pela automação neles e no `theme.json`, e o `suite-doctor` do CI reprova a divergência. Ninguém edita a versão nem o `CHANGELOG.md` à mão.

## Como uma versão sai

1. Um PR com o label `release` é aprovado e entra na `main`. O check "Verificação do PR" mostra antes a prévia da versão; a análise do diff acumulado (skill `dev-workflow`) decide se o nível sobe.
2. O workflow **Versão e release** (`.github/workflows/release.yml`) calcula o número, escreve a versão no `suite.json`, nos manifestos e nas faixas entre as apps (inclusive as da app de referência dos testes, `tests/apps/med_example`, que nunca é publicada), atualiza o `CHANGELOG.md`, cria a tag `v<versão>` e a GitHub Release.
3. O workflow **Publicação dos pacotes** (`.github/workflows/publish.yml`) roda quando **Versão e release** termina com sucesso (`workflow_run`): a release é criada com o `GITHUB_TOKEN`, e um evento dele não dispara outro workflow, então esperar o evento `release` deixava as releases sem pacotes (#49). Ele pega a release final criada por último que ainda não tem `.skapp`, instala o núcleo que a tag fixa no `ci.yml` dela (pelos wheels da release do núcleo, com `tools/install_core.sh` do commit do workflow), monta com `package build-suite` os quatro `.skapp` (`<app_id>-<versão>.skapp`) e o pacote da suíte (`io.medvita.core-<versão>.sksuite`, que fixa o digest de cada um), assinados com a chave do publicador `katua-tech`, confere cada pacote (`tools/check_package.py`, `package validate` e `package inspect`), monta o índice assinado com o núcleo de `SKELETON_REF` do próprio `publish.yml`, num ambiente à parte (#257, #265; formato 2 ou 4, conforme `INDEX_SIGNED_SUITES`, abaixo), e anexa pacotes, tema e chave pública à release e o índice à release Latest. Sem a chave configurada, o disparo automático só avisa.
4. Uma tag que saiu sem pacotes (a `v0.1.0` e a `v0.2.0`, antes da chave) é publicada à mão, depois de configurada a chave: `gh workflow run publish.yml -f tag=v0.2.0`. A execução manual falha sem a chave.

## O índice da fonte GitHub

A instância instala e atualiza a suíte pela fonte GitHub do núcleo (aba "Fontes" de `/platform/updates/`; [guia de implantação](deployment-guide.md#instalar-pela-fonte-github)). O agente lê o anexo `skeleton-index.json` da release marcada **Latest** no GitHub (`/releases/latest`) e baixa cada pacote da release que a entrada aponta. Por isso a publicação (#171, #243, #265, #268):

- grava o índice como `skeleton-index.json`, com o campo `artifact` de cada entrada em `<tag>/<arquivo>` (`--artifact-base`). Com `INDEX_SIGNED_SUITES: "yes"` no `publish.yml`, ele sai no formato 4 (`catalog_version: 4`), com a suíte `io.medvita.core` como componente: o `.sksuite`, com assinatura própria, a versão da suíte e o digest de cada membro, que o agente confere antes de baixar os membros. Com `"no"`, o `.sksuite` é montado e anexado à release, mas o índice sai no formato 2, só com as apps;
- acumula o índice da release Latest ou, se ela ainda não tiver um, o mais novo que existe (`--previous`), preservando tanto as entradas quanto as suítes já publicadas para o caminho de atualização ver as versões anteriores, e anexa o resultado sempre à release Latest — numa versão nova, ela mesma; numa versão de manutenção, a mais nova, que continua Latest;
- reassina o índice anterior sem as suítes que não devem continuar nele (`tools/drop_legacy_suites.py`, pela superfície pública de pacotes do núcleo), em toda publicação e renovação: as do formato 3, que o núcleo não republica ao lado de uma assinada, e, com `INDEX_SIGNED_SUITES: "no"`, também as assinadas (`--signed`). As versões continuam no índice como apps; só o cartão de instalá-las como suíte sai. Uma tag anterior ao núcleo v0.21.0 (`suite.json` no primeiro formato, como a ponte `0.8.1`) sai só com as apps;
- monta e valida o índice com o núcleo de `SKELETON_REF` do `publish.yml`, num ambiente separado do núcleo da tag: o índice acumulado tem o formato de agora, que o núcleo de uma tag antiga pode não conhecer;
- põe uma pré-release (`v0.4.0-beta.1`) no canal dela (`alpha`, `beta` ou `rc`); a fonte do núcleo lê só `stable`, salvo se o operador escolher outros canais;
- não monta de novo um pacote já publicado: numa tag que já tem o `.sksuite` e os `.skapp`, ela os baixa, valida e indexa, e só anexa o que montou agora. Rodar de novo numa tag não muda nenhum pacote. Uma tag com `.skapp` e sem o `.sksuite` falha: a suíte fixa o digest de cada membro e não é montada sobre pacotes de outra montagem (retire os anexos e publique de novo);
- dá ao índice validade de 120 dias e o renova no dia 1 de cada mês (`schedule`), com geração maior e as mesmas entradas e suítes (preservadas via `--previous`). Para renovar à mão: `gh workflow run publish.yml` sem tag. O GitHub desliga o agendamento depois de 60 dias sem atividade no repositório: confira que a renovação continua rodando, porque índice vencido bloqueia a fonte.

**Compatibilidade do catálogo v4 (#268, #271).** Agentes anteriores à `0.21.0` não conhecem o formato 4 e marcam a fonte como indisponível (`catalogue_verification_failed`), inclusive para as versões antigas que o índice guarda. O agente se atualiza pelo pacote próprio, independente do núcleo, e o agente `0.21` só move uma app que declara a suíte num plano que leve a suíte (`suite_member`), o que exige o formato 4. Por isso `INDEX_SIGNED_SUITES` está em `"yes"`. O `"no"` (#268) ficou para uma emergência; ele valeu algumas horas, em 2026-12-07, e quebrou a atualização no agente `0.21`.

Trocar o valor muda as publicações seguintes, mas não devolve sozinho uma suíte retirada: a renovação só reassina o índice anterior. Para pôr de volta a suíte da versão mais nova, republique a tag dela (`gh workflow run publish.yml -f tag=v0.9.0`): os pacotes já publicados são baixados e não mudam, e o `.sksuite` volta ao índice. Antes, a `v0.17.0` foi o piso do formato 3 (#243).

As releases `v0.2.0` e `v0.3.0` saíram com um `index.json` no formato antigo, que o agente não lê; ele fica anexado. A `v0.3.0` ganhou o `skeleton-index.json` com `gh workflow run publish.yml -f tag=v0.3.0`.

## Versão de manutenção

Até o núcleo 0.19, o agente subia uma linha minor por vez (0.16 → 0.17 → 0.18 …) e só oferecia um passo quando cada app instalada tinha, nas fontes, uma versão que aceitasse a linha de destino (`apps_incompatible`). Por isso **toda linha minor do núcleo publicada precisava de uma versão do Medvita que a aceitasse**; foi o que faltou com o núcleo 0.17: o Medvita 0.5.x aceita só o 0.16 e o 0.6.0 já exige o 0.18 (#258). Desde o núcleo 0.20, o agente vai direto até o destino sobre a linhagem assinada do núcleo, com as apps compatíveis só no destino: uma linha intermediária sem versão do Medvita (como a 0.20) não prende mais as instâncias. Uma versão de manutenção continua sendo a saída quando a linha de destino não tem versão da suíte que a aceite.

A saída é uma versão de manutenção da linha antiga que alarga a faixa até a linha que faltou:

1. Branch a partir da última tag da linha: `git switch -c release/0.5 v0.5.1 && git push -u origin release/0.5`.
2. Issue `bug` e branch de correção a partir de `release/0.5`: alarga `compatibility.skeleton` e as dependências de bibliotecas do núcleo (`org.skeleton.calendar`, `org.skeleton.ledger`) nos quatro manifestos, no `suite.json` (a partir da linha que o tem no formato do núcleo v0.21.0) e no de `tests/apps/med_example`, põe no `ci.yml` o `SKELETON_REF` da linha nova e corrige o que a suíte apontar.
3. PR contra `release/0.5` com o label `release`. O workflow **Versão e release** roda em `release/**`, cria a `v0.5.2` sem a marca Latest (existe versão maior) e a publicação anexa os pacotes à `v0.5.2` e as entradas deles ao índice da Latest.

Depois, o operador escolhe o destino em "Atualizar até a versão" e usa "Atualizar tudo para X".

## O que o responsável precisa ter feito

- **Release do núcleo.** Os manifestos e o `suite.json` apontam para o núcleo pela faixa `compatibility.skeleton`, e o CI e a publicação instalam o núcleo pelos wheels anexados a uma release publicada (`SKELETON_REF`, hoje `v0.22.0`). Subir o núcleo segue "Trocar o núcleo" em [desenvolvimento](development.md#ci).
- **Chave do publicador.** Gere com `python -m skeleton.system.packages keygen --private-key katua-tech.pem --public-key katua-tech.pub.pem` numa máquina confiável, fora do Git. Guarde o conteúdo da chave privada no secret `SKAPP_SIGNING_KEY` do repositório e o da chave pública na variável `SKAPP_PUBLIC_KEY`. A chave pública vai também para o trust store das instalações. A mesma chave assina os `.skapp`, o `.sksuite` e o índice.
- **Permissão do workflow.** Em Settings → Actions → General, permita que o GitHub Actions crie e aprove pull requests, se o workflow de release precisar disso, e confira que `GITHUB_TOKEN` pode escrever conteúdo.

## Como conferir

- `gh run list --workflow release.yml --limit 1` e `gh run list --workflow publish.yml --limit 1` terminam com sucesso.
- A release tem os quatro `.skapp`, o `io.medvita.core-<versão>.sksuite`, o tema e a chave pública, e a release Latest (`gh api repos/alaorneto/medvita-core/releases/latest --jq .tag_name`) tem o `skeleton-index.json` com as entradas dela.
- `python -m skeleton.system.packages validate-index --trust-store trust.json skeleton-index.json` aceita o índice v4, que lista a suíte `io.medvita.core` na versão da release com o `artifact` do `.sksuite` e os quatro membros, e cada `artifact` está em `<tag>/<arquivo>`. `python -m skeleton.system.packages inspect --trust-store trust.json io.medvita.core-<versão>.sksuite` confere a assinatura da suíte.
- Numa instalação do núcleo `v0.21.0`, com a chave pública no trust store, a suíte "Medvita Core" aparece na seção **Suítes** de `/platform/updates/apps/` e instala as quatro apps num único plano, registrada como suíte.

## Ensaio

O job `packages` do CI ensaia a publicação a cada PR, com uma chave descartável do próprio job: roda o `suite-doctor` na revisão commitada, monta com `build-suite` os quatro `.skapp` e o `.sksuite`, confere o conteúdo de cada pacote (inclusive a ausência de `suite.json`), valida, inspeciona, extrai, monta o índice v4, renova-o com `--previous` e o valida, conferindo que a suíte fixa o digest de cada entrada; depois reassina esse índice sem a suíte (`drop_legacy_suites.py --signed`), renova-o e confere o formato 2 com as mesmas entradas, o caminho de emergência `INDEX_SIGNED_SUITES: "no"` (#268, #271). Nada é publicado. A transição do índice do formato 3 (`tools/drop_legacy_suites.py`) foi ensaiada uma vez, num Linux, contra um índice v3 montado pelo núcleo v0.19.0 ([evidência](testing-evidence.md)).

## Desfazer

Uma versão publicada não é editada. Se um pacote saiu com defeito, corrija numa issue e publique a versão seguinte; para retirar a release, apague os anexos e a release no GitHub e registre o motivo. A tag não é reaproveitada.
