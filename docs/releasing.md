# Publicação

As quatro apps andam num trem de versão: têm sempre a mesma versão, escrita pela automação nos quatro `manifest.json` e no `theme.json`. A suíte `io.medvita.core`, declarada em `suite.json` na raiz, herda essa versão na publicação do índice assinado (catálogo v3). Ninguém edita a versão nem o `CHANGELOG.md` à mão.

## Como uma versão sai

1. Um PR com o label `release` é aprovado e entra na `main`. O check "Verificação do PR" mostra antes a prévia da versão; a análise do diff acumulado (skill `dev-workflow`) decide se o nível sobe.
2. O workflow **Versão e release** (`.github/workflows/release.yml`) calcula o número, escreve a versão nos manifestos e nas faixas entre as apps (inclusive as da app de referência dos testes, `tests/apps/med_example`, que nunca é publicada), atualiza o `CHANGELOG.md`, cria a tag `v<versão>` e a GitHub Release.
3. O workflow **Publicação dos pacotes** (`.github/workflows/publish.yml`) roda quando **Versão e release** termina com sucesso (`workflow_run`): a release é criada com o `GITHUB_TOKEN`, e um evento dele não dispara outro workflow, então esperar o evento `release` deixava as releases sem pacotes (#49). Ele pega a release final mais nova que ainda não tem `.skapp`, instala o núcleo que a tag fixa no `ci.yml` dela, monta os quatro pacotes da tag, assina com a chave do publicador `katua-tech`, confere cada um (`tools/check_package.py` e `package validate`), monta o índice assinado no formato 3 com `--suite suite.json` (#243) e anexa pacotes, índice, tema e chave pública à release. Sem a chave configurada, o disparo automático só avisa.
4. Uma tag que saiu sem pacotes (a `v0.1.0` e a `v0.2.0`, antes da chave) é publicada à mão, depois de configurada a chave: `gh workflow run publish.yml -f tag=v0.2.0`. A execução manual falha sem a chave.

## O índice da fonte GitHub

A instância instala e atualiza as apps pela fonte GitHub do núcleo (aba "Fontes" de `/platform/updates/`; [guia de implantação](deployment-guide.md#instalar-pela-fonte-github)). O agente lê o anexo `skeleton-index.json` da **release mais recente** e baixa cada pacote da release que a entrada aponta. Por isso a publicação (#171, #243):

- grava o índice como `skeleton-index.json` no formato 3 (`catalog_version: 3`), com o campo `artifact` de cada entrada em `<tag>/<arquivo>` (`--artifact-base`) e a suíte `io.medvita.core` gerada por `--suite suite.json` (versão derivada dos quatro `.skapp`, sem assinatura própria — a assinatura do catálogo a cobre);
- acumula o índice da release mais recente que já tem um (`--previous`), preservando tanto as entradas quanto as suítes já publicadas para o caminho de atualização ver as versões anteriores, e anexa o resultado sempre à release mais recente;
- põe uma pré-release (`v0.4.0-beta.1`) no canal dela (`alpha`, `beta` ou `rc`); a fonte do núcleo lê só `stable`, salvo se o operador escolher outros canais;
- não monta de novo um pacote já publicado: numa tag que já tem os `.skapp`, ela os baixa, valida e indexa, e só anexa o que montou agora. Rodar de novo numa tag não muda nenhum pacote;
- dá ao índice validade de 120 dias e o renova no dia 1 de cada mês (`schedule`), com geração maior e as mesmas entradas e suítes (sem `--suite`, preservadas via `--previous`). Para renovar à mão: `gh workflow run publish.yml` sem tag. O GitHub desliga o agendamento depois de 60 dias sem atividade no repositório: confira que a renovação continua rodando, porque índice vencido bloqueia a fonte.

**Compatibilidade do catálogo v3.** Agentes do núcleo anteriores à `v0.17.0` recusam índices `catalog_version: 3` e marcam a fonte como indisponível (`catalogue_verification_failed`). As instâncias precisam atualizar o agente e o núcleo para `v0.17.0` ou mais novo antes de ler uma release que publica a suíte.

As releases `v0.2.0` e `v0.3.0` saíram com um `index.json` no formato antigo, que o agente não lê; ele fica anexado. A `v0.3.0` ganhou o `skeleton-index.json` com `gh workflow run publish.yml -f tag=v0.3.0`.

## O que o responsável precisa ter feito

- **Release do núcleo.** Os manifestos apontam para o núcleo pela faixa `compatibility.skeleton`, e o CI e a publicação instalam o núcleo da tag de uma release publicada (`SKELETON_REF`, hoje `v0.19.0`). Subir o núcleo segue "Trocar o núcleo" em [desenvolvimento](development.md#ci).
- **Chave do publicador.** Gere com `python -m skeleton.system.packages keygen --private-key katua-tech.pem --public-key katua-tech.pub.pem` numa máquina confiável, fora do Git. Guarde o conteúdo da chave privada no secret `SKAPP_SIGNING_KEY` do repositório e o da chave pública na variável `SKAPP_PUBLIC_KEY`. A chave pública vai também para o trust store das instalações.
- **Permissão do workflow.** Em Settings → Actions → General, permita que o GitHub Actions crie e aprove pull requests, se o workflow de release precisar disso, e confira que `GITHUB_TOKEN` pode escrever conteúdo.

## Como conferir

- `gh run list --workflow release.yml --limit 1` e `gh run list --workflow publish.yml --limit 1` terminam com sucesso.
- A release tem os quatro `.skapp`, o tema e a chave pública, e a release mais recente tem o `skeleton-index.json`.
- `python -m skeleton.system.packages validate-index --trust-store trust.json skeleton-index.json` aceita o índice v3, lista a suíte `io.medvita.core` na versão da release com os quatro membros e cada `artifact` está em `<tag>/<arquivo>`.
- Numa instalação limpa do núcleo (`>= v0.19.0`), com a chave pública no trust store, a suíte "Medvita Core" aparece na seção **Suítes** de `/platform/updates/apps/` e instala as quatro apps num único plano.

## Ensaio

O job `packages` do CI ensaia a publicação a cada PR, com uma chave descartável do próprio job: monta os quatro pacotes da revisão commitada, confere o conteúdo (inclusive a ausência de `suite.json`), valida, inspeciona, extrai, monta o índice v3 com `--suite suite.json`, renova-o com `--previous` e o valida. Nada é publicado.

## Desfazer

Uma versão publicada não é editada. Se um pacote saiu com defeito, corrija numa issue e publique a versão seguinte; para retirar a release, apague os anexos e a release no GitHub e registre o motivo. A tag não é reaproveitada.
