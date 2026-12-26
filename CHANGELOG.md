# Changelog

Todas as mudanças publicadas deste projeto. Este arquivo é escrito pela automação de release; não edite as seções de versão à mão.

## [0.37.0](https://github.com/alaorneto/medvita-core/compare/v0.36.0...v0.37.0) — 2026-12-26

### ⚠ Mudanças incompatíveis

- **suite:** declare what the apps need from the instance (PR [#491](https://github.com/alaorneto/medvita-core/pull/491)) — `!` em 97b1bf5: declare what the apps need from the instance; BREAKING CHANGE em 97b1bf5: Upgrade Skeleton to 0.46.x together with the suite.; `!` em título do PR: declare what the apps need from the instance; label `breaking-change`; a suíte passa a exigir o Skeleton >=0.46.0,<0.47.0; o serviço das apps não muda

### Funcionalidades

- Declarar o que as apps exigem da instância e subir para o Skeleton v0.46.0 ([#490](https://github.com/alaorneto/medvita-core/issues/490)) — PR [#491](https://github.com/alaorneto/medvita-core/pull/491)

## [0.36.0](https://github.com/alaorneto/medvita-core/compare/v0.35.0...v0.36.0) — 2026-12-24

### ⚠ Mudanças incompatíveis

- **deps:** move to Skeleton v0.45.0 (PR [#489](https://github.com/alaorneto/medvita-core/pull/489)) — `!` em 128cf67: move to Skeleton v0.45.0; BREAKING CHANGE em 128cf67: Upgrade Skeleton to 0.45.x together with these apps.; `!` em título do PR: move to Skeleton v0.45.0; label `breaking-change`

### Manutenção

- Subir o núcleo para o Skeleton v0.45.0 ([#488](https://github.com/alaorneto/medvita-core/issues/488)) — PR [#489](https://github.com/alaorneto/medvita-core/pull/489)

## [0.35.0](https://github.com/alaorneto/medvita-core/compare/v0.34.0...v0.35.0) — 2026-12-24

### ⚠ Mudanças incompatíveis

- **deps:** move to Skeleton v0.44.0 (PR [#487](https://github.com/alaorneto/medvita-core/pull/487)) — `!` em 3e07d6c: move to Skeleton v0.44.0; BREAKING CHANGE em 3e07d6c: Upgrade Skeleton to 0.44.x together with these apps.; `!` em título do PR: move to Skeleton v0.44.0; label `breaking-change`; A suíte passa a exigir o Skeleton 0.44 e deixa de instalar ao lado do 0.43

### Correções

- Dar saída à agenda sem horários no passo "Agendas e horários" ([#484](https://github.com/alaorneto/medvita-core/issues/484)) — PR [#485](https://github.com/alaorneto/medvita-core/pull/485)

### Manutenção

- Subir o núcleo para o Skeleton v0.44.0 ([#486](https://github.com/alaorneto/medvita-core/issues/486)) — PR [#487](https://github.com/alaorneto/medvita-core/pull/487)

## [0.34.0](https://github.com/alaorneto/medvita-core/compare/v0.33.1...v0.34.0) — 2026-12-23

### Melhorias

- Deixar mais leves as páginas do atendimento e do prontuário ([#482](https://github.com/alaorneto/medvita-core/issues/482)) — PR [#483](https://github.com/alaorneto/medvita-core/pull/483)

## [0.33.1](https://github.com/alaorneto/medvita-core/compare/v0.33.0...v0.33.1) — 2026-12-23

### Correções

- Remarcar consulta passa do limite de 300 ms com as apps do Business ligadas ([#480](https://github.com/alaorneto/medvita-core/issues/480)) — PR [#481](https://github.com/alaorneto/medvita-core/pull/481)

## [0.33.0](https://github.com/alaorneto/medvita-core/compare/v0.32.0...v0.33.0) — 2026-12-23

### Melhorias

- Reunir as configurações sob Medvita, com a configuração da clínica primeiro e com ícone próprio ([#475](https://github.com/alaorneto/medvita-core/issues/475)) — PR [#476](https://github.com/alaorneto/medvita-core/pull/476)

### Documentação

- Alinhar o DESIGN.md ao Skeleton: ação primária à direita na barra de ações ([#449](https://github.com/alaorneto/medvita-core/issues/449)) — PR [#476](https://github.com/alaorneto/medvita-core/pull/476)
- Adotar a revisão geral de telas como referência no FigCraft (Core, Business e Nutri) ([#455](https://github.com/alaorneto/medvita-core/issues/455)) — PR [#476](https://github.com/alaorneto/medvita-core/pull/476)

### Manutenção

- Conferir a data da guarda no teste de privacidade pelo relógio da clínica ([#479](https://github.com/alaorneto/medvita-core/issues/479)) — PR [#476](https://github.com/alaorneto/medvita-core/pull/476)

## [0.32.0](https://github.com/alaorneto/medvita-core/compare/v0.31.1...v0.32.0) — 2026-12-22

### ⚠ Mudanças incompatíveis

- **suite:** give each profile of the clinic its own menu, home and screens (PR [#478](https://github.com/alaorneto/medvita-core/pull/478)) — `!` em a623d24: move to Skeleton v0.42.0; BREAKING CHANGE em a623d24: Upgrade Skeleton to 0.42.x together with the suite.; `!` em 56955ae: move to Skeleton v0.43.0; BREAKING CHANGE em 56955ae: Upgrade Skeleton to 0.43.x together with these apps.; `!` em título do PR: give each profile of the clinic its own menu, home and screens; label `breaking-change`; A suíte passa a exigir o Skeleton 0.43 e deixa de instalar ao lado do 0.41 e do 0.42; as telas, os menus e o Início mudam por perfil, e a API de serviços e os encaixes só ganham itens.

### Funcionalidades

- Dar a cada perfil da clínica o próprio menu e o próprio Início, e reunir a configuração da clínica ([#460](https://github.com/alaorneto/medvita-core/issues/460)) — PR [#478](https://github.com/alaorneto/medvita-core/pull/478)

### Melhorias

- Achar, cadastrar e entender o paciente em menos telas ([#461](https://github.com/alaorneto/medvita-core/issues/461)) — PR [#478](https://github.com/alaorneto/medvita-core/pull/478)
- Receber, remarcar e bloquear na agenda sem perder ninguém ([#462](https://github.com/alaorneto/medvita-core/issues/462)) — PR [#478](https://github.com/alaorneto/medvita-core/pull/478)
- Configurar a clínica em um só caminho, com abas por assunto ([#463](https://github.com/alaorneto/medvita-core/issues/463)) — PR [#478](https://github.com/alaorneto/medvita-core/pull/478)
- Atender, documentar e ver exames sem sair do atendimento ([#464](https://github.com/alaorneto/medvita-core/issues/464)) — PR [#478](https://github.com/alaorneto/medvita-core/pull/478)
- Receber e cobrar na linha, com caixa e recibos na mesma área ([#465](https://github.com/alaorneto/medvita-core/issues/465)) — PR [#478](https://github.com/alaorneto/medvita-core/pull/478)
- Pagar contas e ler o resultado do mês sem abrir cada conta ([#466](https://github.com/alaorneto/medvita-core/issues/466)) — PR [#478](https://github.com/alaorneto/medvita-core/pull/478)

### Correções

- Impedir que uma receita seja criada ou emitida pelo editor de texto comum ([#477](https://github.com/alaorneto/medvita-core/issues/477)) — PR [#478](https://github.com/alaorneto/medvita-core/pull/478)

### Manutenção

- Subir a suíte para o núcleo com os menus e o Início por perfil ([#459](https://github.com/alaorneto/medvita-core/issues/459)) — PR [#478](https://github.com/alaorneto/medvita-core/pull/478)

## [0.31.1](https://github.com/alaorneto/medvita-core/compare/v0.31.0...v0.31.1) — 2026-12-22

### Correções

- Dar o fuso da clínica aos jobs, consumidores e links públicos ([#473](https://github.com/alaorneto/medvita-core/issues/473)) — PR [#474](https://github.com/alaorneto/medvita-core/pull/474)

## [0.31.0](https://github.com/alaorneto/medvita-core/compare/v0.30.0...v0.31.0) — 2026-12-22

### Melhorias

- Baixar o saldo de uma conta que não será recebido, com motivo ([#468](https://github.com/alaorneto/medvita-core/issues/468)) — PR [#472](https://github.com/alaorneto/medvita-core/pull/472)

## [0.30.0](https://github.com/alaorneto/medvita-core/compare/v0.29.0...v0.30.0) — 2026-12-22

### ⚠ Mudanças incompatíveis

- **deps:** move to Skeleton v0.41.0 (PR [#470](https://github.com/alaorneto/medvita-core/pull/470)) — `!` em 25e10f8: move to Skeleton v0.41.0; BREAKING CHANGE em 25e10f8: Upgrade Skeleton to 0.41.x together with the suite.; `!` em título do PR: move to Skeleton v0.41.0; label `breaking-change`; A suíte passa a exigir o Skeleton 0.41.x; uma instalação no 0.40 precisa atualizar o núcleo no mesmo plano

### Manutenção

- Subir o núcleo para o Skeleton v0.41.0 ([#469](https://github.com/alaorneto/medvita-core/issues/469)) — PR [#470](https://github.com/alaorneto/medvita-core/pull/470)
- Pedir o resumo do caixa pelo dia da clínica no teste de pagamento online ([#471](https://github.com/alaorneto/medvita-core/issues/471)) — PR [#470](https://github.com/alaorneto/medvita-core/pull/470)

## [0.29.0](https://github.com/alaorneto/medvita-core/compare/v0.28.0...v0.29.0) — 2026-12-21

### Funcionalidades

- Guardar o CNS do profissional ([#447](https://github.com/alaorneto/medvita-core/issues/447)) — PR [#448](https://github.com/alaorneto/medvita-core/pull/448)
- Deixar uma app faturar a consulta de convênio sem um ator ([#450](https://github.com/alaorneto/medvita-core/issues/450)) — PR [#454](https://github.com/alaorneto/medvita-core/pull/454)
- Criar a landing page do Medvita com a contratação do Core, do Business e do Nutri ([#452](https://github.com/alaorneto/medvita-core/issues/452)) — PR [#456](https://github.com/alaorneto/medvita-core/pull/456)

### Melhorias

- Dar às apps a leitura pronta das seções do atendimento ([#457](https://github.com/alaorneto/medvita-core/issues/457)) — PR [#458](https://github.com/alaorneto/medvita-core/pull/458)

### Manutenção

- Subir a suíte para o núcleo v0.40.0 ([#451](https://github.com/alaorneto/medvita-core/issues/451)) — PR [#456](https://github.com/alaorneto/medvita-core/pull/456)

## [0.28.0](https://github.com/alaorneto/medvita-core/compare/v0.27.0...v0.28.0) — 2026-12-21

### Funcionalidades

- Deixar uma app acrescentar uma nota ao documento emitido ([#445](https://github.com/alaorneto/medvita-core/issues/445)) — PR [#446](https://github.com/alaorneto/medvita-core/pull/446)

## [0.27.0](https://github.com/alaorneto/medvita-core/compare/v0.26.0...v0.27.0) — 2026-12-21

### ⚠ Mudanças incompatíveis

- **core:** move to Skeleton v0.38.0 (PR [#444](https://github.com/alaorneto/medvita-core/pull/444)) — `!` em cbd0394: move to Skeleton v0.38.0; BREAKING CHANGE em cbd0394: Upgrade Skeleton to 0.38.x together with the suite.; `!` em título do PR: move to Skeleton v0.38.0; label `breaking-change`; The Skeleton range moves to >=0.38.0,<0.39.0 in the suite, the four apps, the theme and the reference app: whoever installs the suite upgrades the core with it. No service, model or migration changes.

### Manutenção

- Mudar para o Skeleton v0.38.0 ([#443](https://github.com/alaorneto/medvita-core/issues/443)) — PR [#444](https://github.com/alaorneto/medvita-core/pull/444)

## [0.26.0](https://github.com/alaorneto/medvita-core/compare/v0.25.0...v0.26.0) — 2026-12-21

### ⚠ Mudanças incompatíveis

- **core:** move to Skeleton v0.37.0 (PR [#442](https://github.com/alaorneto/medvita-core/pull/442)) — `!` em 1bdaf26: move to Skeleton v0.37.0; BREAKING CHANGE em 1bdaf26: Upgrade Skeleton to 0.37.x together with the suite.; `!` em título do PR: move to Skeleton v0.37.0; label `breaking-change`; A faixa do Skeleton passa a >=0.37.0,<0.38.0: quem instala a suíte precisa subir o núcleo junto

### Funcionalidades

- Registrar a chegada pelo paciente identificado, em system_context ([#437](https://github.com/alaorneto/medvita-core/issues/437)) — PR [#438](https://github.com/alaorneto/medvita-core/pull/438)
- Marcar e remarcar pelo sistema para o paciente que escreveu à clínica ([#439](https://github.com/alaorneto/medvita-core/issues/439)) — PR [#440](https://github.com/alaorneto/medvita-core/pull/440)

### Manutenção

- Mudar para o Skeleton v0.37.0 ([#441](https://github.com/alaorneto/medvita-core/issues/441)) — PR [#442](https://github.com/alaorneto/medvita-core/pull/442)

## [0.25.0](https://github.com/alaorneto/medvita-core/compare/v0.24.0...v0.25.0) — 2026-12-21

### ⚠ Mudanças incompatíveis

- **scheduling:** block equipment from the schedule and move to Skeleton v0.36.0 (PR [#436](https://github.com/alaorneto/medvita-core/pull/436)) — `!` em 2f6f333: move to Skeleton v0.36.0; BREAKING CHANGE em 2f6f333: Upgrade Skeleton to 0.36.x together with the suite.; label `breaking-change`; A faixa do Skeleton passa a >=0.36.0,<0.37.0: instalar a suíte exige o núcleo 0.36. A API ganha o bloqueio de sala e equipamento e o aviso do item consumido, só com acréscimos.

### Funcionalidades

- Bloquear uma sala ou equipamento da agenda num período ([#432](https://github.com/alaorneto/medvita-core/issues/432)) — PR [#436](https://github.com/alaorneto/medvita-core/pull/436)

### Melhorias

- Dizer ao consumidor dos itens consumidos o atendimento e o profissional ([#433](https://github.com/alaorneto/medvita-core/issues/433)) — PR [#436](https://github.com/alaorneto/medvita-core/pull/436)

### Manutenção

- Mudar para o Skeleton v0.36.0 ([#435](https://github.com/alaorneto/medvita-core/issues/435)) — PR [#436](https://github.com/alaorneto/medvita-core/pull/436)

## [0.24.0](https://github.com/alaorneto/medvita-core/compare/v0.23.0...v0.24.0) — 2026-12-21

### ⚠ Mudanças incompatíveis

- **portal:** give the patient portal of the Business what it needs, on Skeleton v0.35.0 (PR [#431](https://github.com/alaorneto/medvita-core/pull/431)) — `!` em 7cba530: move to Skeleton v0.35.0; BREAKING CHANGE em 7cba530: Upgrade Skeleton to 0.35.x together with the suite.; `!` em título do PR: give the patient portal of the Business what it needs, on Skeleton v0.35.0; label `breaking-change`; A suíte passa a exigir o Skeleton >=0.35.0,<0.36.0 (quebra para quem fica no 0.34); acrescenta ao portal escopos por paciente, documentos do prontuário, recibo com o paciente, reconhecimento da inscrição e o aviso de consulta marcada no portal; cancelar a conta pela origem.

### Funcionalidades

- Recortar no portal o que a pessoa vê de cada paciente ([#423](https://github.com/alaorneto/medvita-core/issues/423)) — PR [#431](https://github.com/alaorneto/medvita-core/pull/431)
- Listar e entregar no portal os documentos emitidos do paciente ([#424](https://github.com/alaorneto/medvita-core/issues/424)) — PR [#431](https://github.com/alaorneto/medvita-core/pull/431)
- Cancelar pela origem a conta que uma app criou ([#426](https://github.com/alaorneto/medvita-core/issues/426)) — PR [#431](https://github.com/alaorneto/medvita-core/pull/431)

### Melhorias

- Dizer no aviso da consulta se ela foi marcada no portal ([#422](https://github.com/alaorneto/medvita-core/issues/422)) — PR [#431](https://github.com/alaorneto/medvita-core/pull/431)
- Dizer ao consumidor do recibo de quem ele é ([#428](https://github.com/alaorneto/medvita-core/issues/428)) — PR [#431](https://github.com/alaorneto/medvita-core/pull/431)
- Reconhecer o paciente na inscrição do portal ([#429](https://github.com/alaorneto/medvita-core/issues/429)) — PR [#431](https://github.com/alaorneto/medvita-core/pull/431)

### Manutenção

- Ler o saldo do pagamento online num dia que não dependa do fuso da máquina ([#427](https://github.com/alaorneto/medvita-core/issues/427)) — PR [#431](https://github.com/alaorneto/medvita-core/pull/431)
- Atualizar a suíte para o Skeleton 0.35 ([#430](https://github.com/alaorneto/medvita-core/issues/430)) — PR [#431](https://github.com/alaorneto/medvita-core/pull/431)

## [0.23.0](https://github.com/alaorneto/medvita-core/compare/v0.22.0...v0.23.0) — 2026-12-20

### Funcionalidades

- Listar no portal as consultas dos pacientes da pessoa ([#416](https://github.com/alaorneto/medvita-core/issues/416)) — PR [#421](https://github.com/alaorneto/medvita-core/pull/421)
- Criar uma conta por origem registrada fora de uma página ([#417](https://github.com/alaorneto/medvita-core/issues/417)) — PR [#421](https://github.com/alaorneto/medvita-core/pull/421)
- Mostrar no portal os recibos dos pacientes da pessoa ([#418](https://github.com/alaorneto/medvita-core/issues/418)) — PR [#421](https://github.com/alaorneto/medvita-core/pull/421)
- Registrar o consentimento que o paciente aceita no portal ([#419](https://github.com/alaorneto/medvita-core/issues/419)) — PR [#421](https://github.com/alaorneto/medvita-core/pull/421)

### Correções

- Mostrar os horários do portal no relógio da clínica ([#415](https://github.com/alaorneto/medvita-core/issues/415)) — PR [#421](https://github.com/alaorneto/medvita-core/pull/421)

## [0.22.0](https://github.com/alaorneto/medvita-core/compare/v0.21.0...v0.22.0) — 2026-12-20

### Funcionalidades

- Registrar o pagamento online de uma conta por uma app, fora do caixa, com a taxa do provedor ([#413](https://github.com/alaorneto/medvita-core/issues/413)) — PR [#414](https://github.com/alaorneto/medvita-core/pull/414)

## [0.21.0](https://github.com/alaorneto/medvita-core/compare/v0.20.0...v0.21.0) — 2026-12-20

### ⚠ Mudanças incompatíveis

- **core:** move to Skeleton v0.34.0 (PR [#412](https://github.com/alaorneto/medvita-core/pull/412)) — `!` em ae38968: move to Skeleton v0.34.0; BREAKING CHANGE em ae38968: Install pg_trgm in public and upgrade Skeleton to 0.34.x together with the suite.; `!` em título do PR: move to Skeleton v0.34.0; label `breaking-change`; A suíte deixa de aceitar Skeleton 0.33. Instale pg_trgm no schema public e atualize o núcleo e a suíte juntos para usar Skeleton 0.34.x.

### Manutenção

- Atualizar a suíte para o Skeleton 0.34 ([#411](https://github.com/alaorneto/medvita-core/issues/411)) — PR [#412](https://github.com/alaorneto/medvita-core/pull/412)

## [0.20.0](https://github.com/alaorneto/medvita-core/compare/v0.19.0...v0.20.0) — 2026-12-19

### Funcionalidades

- Identificar os resultados da busca e abrir a busca com os acessos recentes da suíte ([#392](https://github.com/alaorneto/medvita-core/issues/392)) — PR [#408](https://github.com/alaorneto/medvita-core/pull/408)
- Destacar na busca o paciente com consulta hoje e o andamento do dia na agenda ([#393](https://github.com/alaorneto/medvita-core/issues/393)) — PR [#408](https://github.com/alaorneto/medvita-core/pull/408)
- Destacar na busca as pendências do financeiro e do prontuário ([#394](https://github.com/alaorneto/medvita-core/issues/394)) — PR [#408](https://github.com/alaorneto/medvita-core/pull/408)
- Avisar o paciente pelo provedor do canal, sem a app conhecer a Mensagens ([#409](https://github.com/alaorneto/medvita-core/issues/409)) — PR [#410](https://github.com/alaorneto/medvita-core/pull/410)

### Manutenção

- Subir o núcleo para a versão com sinais de busca e acessos recentes ([#391](https://github.com/alaorneto/medvita-core/issues/391)) — PR [#408](https://github.com/alaorneto/medvita-core/pull/408)

## [0.19.0](https://github.com/alaorneto/medvita-core/compare/v0.18.0...v0.19.0) — 2026-12-17

### Funcionalidades

- Gerar o PDF do atendimento assinado e do documento emitido ([#402](https://github.com/alaorneto/medvita-core/issues/402)) — PR [#407](https://github.com/alaorneto/medvita-core/pull/407)

## [0.18.0](https://github.com/alaorneto/medvita-core/compare/v0.17.0...v0.18.0) — 2026-12-16

### ⚠ Mudanças incompatíveis

- **core:** move to the core v0.33.0 (PR [#406](https://github.com/alaorneto/medvita-core/pull/406)) — `!` em 0ffd072: move to the core v0.33.0; BREAKING CHANGE em 0ffd072: the suite no longer installs on the core 0.32; upgrade; `!` em título do PR: move to the core v0.33.0; label `breaking-change`; a suíte passa a exigir o núcleo >=0.33.0,<0.34.0 e deixa de instalar no 0.32; nenhuma API, tabela ou tela das apps muda

### Melhorias

- Aplicar o padrão visual aprovado no FigCraft às telas do medvita-core ([#403](https://github.com/alaorneto/medvita-core/issues/403)) — PR [#405](https://github.com/alaorneto/medvita-core/pull/405)

### Correções

- Comparar com o dia da clínica nos jobs, nas recorrências e nos convênios ([#399](https://github.com/alaorneto/medvita-core/issues/399)) — PR [#400](https://github.com/alaorneto/medvita-core/pull/400)

### Manutenção

- Subir o núcleo para a v0.33.0 ([#404](https://github.com/alaorneto/medvita-core/issues/404)) — PR [#406](https://github.com/alaorneto/medvita-core/pull/406)

## [0.17.0](https://github.com/alaorneto/medvita-core/compare/v0.16.0...v0.17.0) — 2026-12-16

### ⚠ Mudanças incompatíveis

- **core:** move to the core v0.32.0 (PR [#401](https://github.com/alaorneto/medvita-core/pull/401)) — `!` em 30b762d: move to the core v0.32.0; BREAKING CHANGE em 30b762d: the suite no longer installs on the core 0.31; upgrade; `!` em título do PR: move to the core v0.32.0; label `breaking-change`; a suíte passa a exigir o núcleo >=0.32.0,<0.33.0 e deixa de instalar no 0.31; nenhuma API, tabela ou tela das apps muda

### Manutenção

- Subir o núcleo para a v0.32.0 ([#398](https://github.com/alaorneto/medvita-core/issues/398)) — PR [#401](https://github.com/alaorneto/medvita-core/pull/401)
- **deps:** Bump anthropics/claude-code-action from 1.0.296 to 1.0.298 (PR [#397](https://github.com/alaorneto/medvita-core/pull/397))

## [0.16.0](https://github.com/alaorneto/medvita-core/compare/v0.15.0...v0.16.0) — 2026-12-16

### ⚠ Mudanças incompatíveis

- **core:** bump the Skeleton core to v0.31.0 (PR [#396](https://github.com/alaorneto/medvita-core/pull/396)) — `!` em d0371b5: bump the Skeleton core to v0.30.0; BREAKING CHANGE em d0371b5: the suite no longer installs on the core 0.29; upgrade; `!` em 4d0cb59: move the core bump to v0.31.0; BREAKING CHANGE em 4d0cb59: the suite now requires the core >=0.31.0,<0.32.0.; `!` em título do PR: bump the Skeleton core to v0.31.0; label `breaking-change`; a suíte passa a exigir o núcleo >=0.31.0,<0.32.0 e deixa de instalar no 0.29; nenhuma API, tabela ou tela das apps muda

### Manutenção

- Subir o núcleo para a v0.31.0 ([#395](https://github.com/alaorneto/medvita-core/issues/395)) — PR [#396](https://github.com/alaorneto/medvita-core/pull/396)

## [0.15.0](https://github.com/alaorneto/medvita-core/compare/v0.14.1...v0.15.0) — 2026-12-15

### Funcionalidades

- Carregar o LOINC de laboratório com o aviso da licença e mostrar as bases de referência ([#377](https://github.com/alaorneto/medvita-core/issues/377)) — PR [#388](https://github.com/alaorneto/medvita-core/pull/388)

### Melhorias

- Desenhar a linha do tempo do prontuário com trilho vertical e um cartão por registro ([#376](https://github.com/alaorneto/medvita-core/issues/376)) — PR [#389](https://github.com/alaorneto/medvita-core/pull/389)
- Trocar as buscas próprias pela busca no servidor e pelo filtro de lista do núcleo ([#378](https://github.com/alaorneto/medvita-core/issues/378)) — PR [#389](https://github.com/alaorneto/medvita-core/pull/389)

### Manutenção

- Usar o cache do template e o reaproveitamento do schema do kit de testes do núcleo ([#369](https://github.com/alaorneto/medvita-core/issues/369)) — PR [#380](https://github.com/alaorneto/medvita-core/pull/380)

## [0.14.1](https://github.com/alaorneto/medvita-core/compare/v0.14.0...v0.14.1) — 2026-12-15

### Correções

- Contar o vencimento do convênio no painel do Resumo pelo dia da clínica ([#386](https://github.com/alaorneto/medvita-core/issues/386)) — PR [#387](https://github.com/alaorneto/medvita-core/pull/387)

## [0.14.0](https://github.com/alaorneto/medvita-core/compare/v0.13.0...v0.14.0) — 2026-12-14

### ⚠ Mudanças incompatíveis

- **core:** bump the Skeleton core to v0.29.0 (PR [#384](https://github.com/alaorneto/medvita-core/pull/384)) — `!` em 25192a3: bump the Skeleton core to v0.29.0; BREAKING CHANGE em 25192a3: the suite requires the core >=0.29.0,<0.30.0. Instances; `!` em título do PR: bump the Skeleton core to v0.29.0; label `breaking-change`; A suíte passa a exigir o núcleo >=0.29.0,<0.30.0; instâncias na 0.28 sobem núcleo e suíte juntos (Atualizar tudo para 0.29.0). Em 0.x a quebra sobe o minor.

### Funcionalidades

- Cadastrar modelos de laudo por tipo de exame ([#358](https://github.com/alaorneto/medvita-core/issues/358)) — PR [#371](https://github.com/alaorneto/medvita-core/pull/371)
- Emitir o laudo do exame com selo e PDF ([#359](https://github.com/alaorneto/medvita-core/issues/359)) — PR [#371](https://github.com/alaorneto/medvita-core/pull/371)
- Acompanhar a fila de laudos pendentes ([#360](https://github.com/alaorneto/medvita-core/issues/360)) — PR [#371](https://github.com/alaorneto/medvita-core/pull/371)
- Retificar o laudo emitido ([#361](https://github.com/alaorneto/medvita-core/issues/361)) — PR [#371](https://github.com/alaorneto/medvita-core/pull/371)
- Mostrar o laudo ao paciente e na página do paciente ([#362](https://github.com/alaorneto/medvita-core/issues/362)) — PR [#371](https://github.com/alaorneto/medvita-core/pull/371)
- **records:** prove the report PDF, read-only access, rectification by another and add-on templates (PR [#382](https://github.com/alaorneto/medvita-core/pull/382)) — parte de [#358](https://github.com/alaorneto/medvita-core/issues/358), [#359](https://github.com/alaorneto/medvita-core/issues/359), [#361](https://github.com/alaorneto/medvita-core/issues/361)

### Melhorias

- Trazer a aba Prontuário a 85 % do orçamento com a suíte sozinha ([#372](https://github.com/alaorneto/medvita-core/issues/372)) — PR [#385](https://github.com/alaorneto/medvita-core/pull/385)
- Usar o editor Markdown nos demais campos de texto longo da suíte ([#375](https://github.com/alaorneto/medvita-core/issues/375)) — PR [#381](https://github.com/alaorneto/medvita-core/pull/381)

### Correções

- Igualar de novo a altura dos cards lado a lado no Resumo do paciente ([#373](https://github.com/alaorneto/medvita-core/issues/373)) — PR [#374](https://github.com/alaorneto/medvita-core/pull/374)

### Documentação

- Decidir o modelo do laudo de exame e registrar a decisão ([#357](https://github.com/alaorneto/medvita-core/issues/357)) — PR [#371](https://github.com/alaorneto/medvita-core/pull/371)

### Manutenção

- Subir o núcleo para a v0.29.0 ([#383](https://github.com/alaorneto/medvita-core/issues/383)) — PR [#384](https://github.com/alaorneto/medvita-core/pull/384)

## [0.13.0](https://github.com/alaorneto/medvita-core/compare/v0.12.0...v0.13.0) — 2026-12-14

### ⚠ Mudanças incompatíveis

- **core:** bump the Skeleton core to v0.28.0 (PR [#370](https://github.com/alaorneto/medvita-core/pull/370)) — `!` em 70d4849: bump the Skeleton core to v0.28.0; BREAKING CHANGE em 70d4849: the suite requires core >=0.28.0,<0.29.0. Update the; `!` em título do PR: bump the Skeleton core to v0.28.0; label `breaking-change`; A suíte passa a exigir o núcleo >=0.28.0,<0.29.0 (requisito mínimo elevado); instâncias no núcleo 0.27 sobem núcleo e suíte juntos. Em 0.x a quebra sobe o minor.

### Funcionalidades

- Buscar CID-10 e pedir exames dentro do editor do atendimento ([#352](https://github.com/alaorneto/medvita-core/issues/352)) — PR [#365](https://github.com/alaorneto/medvita-core/pull/365)
- Mostrar o prontuário do paciente em linha do tempo ([#354](https://github.com/alaorneto/medvita-core/issues/354)) — PR [#365](https://github.com/alaorneto/medvita-core/pull/365)
- Carregar a CID-10 do DATASUS e os exames da TUSS na instalação ([#353](https://github.com/alaorneto/medvita-core/issues/353)) — PR [#366](https://github.com/alaorneto/medvita-core/pull/366)

### Melhorias

- Usar o editor Markdown e o rótulo Observações nos campos de texto do prontuário ([#348](https://github.com/alaorneto/medvita-core/issues/348)) — PR [#365](https://github.com/alaorneto/medvita-core/pull/365)
- Mostrar só os campos preenchidos na consulta e na impressão do atendimento ([#349](https://github.com/alaorneto/medvita-core/issues/349)) — PR [#365](https://github.com/alaorneto/medvita-core/pull/365)
- Pôr máscara e unidade dentro dos campos numéricos ([#350](https://github.com/alaorneto/medvita-core/issues/350)) — PR [#365](https://github.com/alaorneto/medvita-core/pull/365)
- Buscar com a lupa dentro do campo e resultado ao digitar em toda a suíte ([#351](https://github.com/alaorneto/medvita-core/issues/351)) — PR [#365](https://github.com/alaorneto/medvita-core/pull/365)
- Reduzir o custo da aba Prontuário e do registro de leituras na trilha ([#364](https://github.com/alaorneto/medvita-core/issues/364)) — PR [#367](https://github.com/alaorneto/medvita-core/pull/367)

### Correções

- Mostrar as listas vazias da recepção como tabelas com a linha vazia do núcleo ([#355](https://github.com/alaorneto/medvita-core/issues/355)) — PR [#363](https://github.com/alaorneto/medvita-core/pull/363)

### Manutenção

- Subir o núcleo para a v0.28.0 ([#368](https://github.com/alaorneto/medvita-core/issues/368)) — PR [#370](https://github.com/alaorneto/medvita-core/pull/370)

## [0.12.0](https://github.com/alaorneto/medvita-core/compare/v0.11.0...v0.12.0) — 2026-12-14

### ⚠ Mudanças incompatíveis

- **core:** subir o núcleo para a v0.24.0 (PR [#327](https://github.com/alaorneto/medvita-core/pull/327)) — `!` em 37dee9f: bump Skeleton core to v0.24.0; BREAKING CHANGE em 37dee9f: the suite requires the Skeleton core >=0.24.0,<0.25.0. Update; `!` em título do PR: subir o núcleo para a v0.24.0; label `breaking-change`; A suíte passou a exigir o núcleo >=0.24.0,<0.25.0; o #342 sobe de novo, para a 0.27.
- **suite:** apply the Medvita design system on core v0.27.0 (PR [#342](https://github.com/alaorneto/medvita-core/pull/342)) — `!` em d10998c: bump the Skeleton core to v0.26.0; BREAKING CHANGE em d10998c: the suite requires core >=0.26.0,<0.27.0. Update the; `!` em aeacee0: bump the Skeleton core to v0.27.0; BREAKING CHANGE em aeacee0: the suite requires core >=0.27.0,<0.28.0. Update the; `!` em título do PR: apply the Medvita design system on core v0.27.0; label `breaking-change`

### Funcionalidades

- Registrar pacientes, agenda, prontuário e financeiro na busca global do núcleo ([#315](https://github.com/alaorneto/medvita-core/issues/315)) — PR [#331](https://github.com/alaorneto/medvita-core/pull/331)

### Melhorias

- Mover os rascunhos do prontuário para uma aba própria ([#313](https://github.com/alaorneto/medvita-core/issues/313)) — PR [#316](https://github.com/alaorneto/medvita-core/pull/316)
- Ordenar as apps no menu: Agenda médica, Pacientes, Prontuário, Financeiro ([#312](https://github.com/alaorneto/medvita-core/issues/312)) — PR [#314](https://github.com/alaorneto/medvita-core/pull/314)
- Abrir as telas do paciente dentro do orçamento de 300 ms ([#283](https://github.com/alaorneto/medvita-core/issues/283)) — PR [#346](https://github.com/alaorneto/medvita-core/pull/346)
- Montar o quadro do dia e a semana sem consulta por agenda e por dia ([#309](https://github.com/alaorneto/medvita-core/issues/309)) — PR [#346](https://github.com/alaorneto/medvita-core/pull/346)
- Ler em lote os agendamentos das páginas do prontuário ([#310](https://github.com/alaorneto/medvita-core/issues/310)) — PR [#346](https://github.com/alaorneto/medvita-core/pull/346)
- Adiar os painéis de resumo e a linha do tempo do paciente ([#311](https://github.com/alaorneto/medvita-core/issues/311)) — PR [#346](https://github.com/alaorneto/medvita-core/pull/346)
- Tema Medvita nos 12 tokens e DESIGN.md conferido com design/ ([#318](https://github.com/alaorneto/medvita-core/issues/318)) — PR [#342](https://github.com/alaorneto/medvita-core/pull/342)
- Recepção conforme design/: contagens que filtram, tabela única e linha do dia ([#319](https://github.com/alaorneto/medvita-core/issues/319)) — PR [#342](https://github.com/alaorneto/medvita-core/pull/342)
- Agenda do dia e confirmação irreversível conforme design/ ([#320](https://github.com/alaorneto/medvita-core/issues/320)) — PR [#342](https://github.com/alaorneto/medvita-core/pull/342)
- Pacientes conforme design/: lista, resumo, cadastro e formulário ([#321](https://github.com/alaorneto/medvita-core/issues/321)) — PR [#342](https://github.com/alaorneto/medvita-core/pull/342)
- Prontuário e atendimento com ações agrupadas conforme design/ ([#322](https://github.com/alaorneto/medvita-core/issues/322)) — PR [#342](https://github.com/alaorneto/medvita-core/pull/342)
- Financeiro conforme design/: caixa do dia e contas a pagar ([#323](https://github.com/alaorneto/medvita-core/issues/323)) — PR [#342](https://github.com/alaorneto/medvita-core/pull/342)
- Configuração da clínica em etapas e subetapas conforme design/ ([#324](https://github.com/alaorneto/medvita-core/issues/324)) — PR [#342](https://github.com/alaorneto/medvita-core/pull/342)
- Levar as demais telas do Core aos padrões de design/ ([#325](https://github.com/alaorneto/medvita-core/issues/325)) — PR [#342](https://github.com/alaorneto/medvita-core/pull/342)

### Correções

- Lançar o suprimento e a sangria no dia da clínica, não no dia em UTC ([#341](https://github.com/alaorneto/medvita-core/issues/341)) — PR [#343](https://github.com/alaorneto/medvita-core/pull/343)

### Documentação

- Atualizar o DESIGN.md e a documentação do Medvita Core para o sistema de design v6 ([#329](https://github.com/alaorneto/medvita-core/issues/329)) — PR [#330](https://github.com/alaorneto/medvita-core/pull/330)
- Versionar o sistema de design do Medvita como extensão do Skeleton em design/ ([#335](https://github.com/alaorneto/medvita-core/issues/335)) — PR [#336](https://github.com/alaorneto/medvita-core/pull/336)
- Tirar o Medvita Pro da linha de produto ([#292](https://github.com/alaorneto/medvita-core/issues/292)) — PR [#345](https://github.com/alaorneto/medvita-core/pull/345)

### Manutenção

- Subir o núcleo para a v0.24.0 ([#326](https://github.com/alaorneto/medvita-core/issues/326)) — PR [#327](https://github.com/alaorneto/medvita-core/pull/327)
- Trocar o gatilho pull_request_target do workflow de PRs empilhados, bloqueado em repositórios públicos ([#337](https://github.com/alaorneto/medvita-core/issues/337)) — PR [#338](https://github.com/alaorneto/medvita-core/pull/338)
- Atualizar o skill dev-workflow para a 1.3.1 (gatilho do workflow de evidências) ([#339](https://github.com/alaorneto/medvita-core/issues/339)) — PR [#340](https://github.com/alaorneto/medvita-core/pull/340)
- Subir o núcleo para a v0.27.0 ([#344](https://github.com/alaorneto/medvita-core/issues/344)) — PR [#342](https://github.com/alaorneto/medvita-core/pull/342)

## [0.11.0](https://github.com/alaorneto/medvita-core/compare/v0.10.0...v0.11.0) — 2026-12-11

### ⚠ Mudanças incompatíveis

- **core:** bump Skeleton core to v0.22.0 (PR [#306](https://github.com/alaorneto/medvita-core/pull/306)) — `!` em 1801ce5: bump Skeleton core to v0.22.0; BREAKING CHANGE em 1801ce5: the suite requires the Skeleton core >=0.22.0,<0.23.0. Update; `!` em título do PR: bump Skeleton core to v0.22.0; label `breaking-change`; A suíte passa a exigir o núcleo >=0.22.0,<0.23.0 (e as bibliotecas calendar e ledger na mesma linha); quem está no núcleo 0.21 precisa subir o núcleo e a suíte juntos. Nenhuma API de serviço, evento, dado ou migration muda.

### Manutenção

- Subir o núcleo para a v0.22.0 ([#305](https://github.com/alaorneto/medvita-core/issues/305)) — PR [#306](https://github.com/alaorneto/medvita-core/pull/306)

## [0.10.0](https://github.com/alaorneto/medvita-core/compare/v0.9.0...v0.10.0) — 2026-12-09

### Funcionalidades

- Ler o contato do paciente para um aviso, em contexto de sistema ([#294](https://github.com/alaorneto/medvita-core/issues/294)) — PR [#304](https://github.com/alaorneto/medvita-core/pull/304)
- Ler o resumo da consulta para avisar o paciente e marcar tipos discretos ([#295](https://github.com/alaorneto/medvita-core/issues/295)) — PR [#304](https://github.com/alaorneto/medvita-core/pull/304)
- Confirmar e cancelar a consulta pelo paciente ([#296](https://github.com/alaorneto/medvita-core/issues/296)) — PR [#304](https://github.com/alaorneto/medvita-core/pull/304)
- Oferecer a vaga cancelada à lista de espera pelo paciente, quando a agenda permitir ([#298](https://github.com/alaorneto/medvita-core/issues/298)) — PR [#304](https://github.com/alaorneto/medvita-core/pull/304)
- Publicar o pedido de retorno e lê-lo em contexto de sistema ([#299](https://github.com/alaorneto/medvita-core/issues/299)) — PR [#304](https://github.com/alaorneto/medvita-core/pull/304)
- Registrar o aceite e a revogação de consentimento pelo paciente ([#300](https://github.com/alaorneto/medvita-core/issues/300)) — PR [#304](https://github.com/alaorneto/medvita-core/pull/304)
- Listar aniversariantes e pacientes inativos para avisos ([#301](https://github.com/alaorneto/medvita-core/issues/301)) — PR [#304](https://github.com/alaorneto/medvita-core/pull/304)
- Abrir um encaixe de painel na consulta ([#302](https://github.com/alaorneto/medvita-core/issues/302)) — PR [#304](https://github.com/alaorneto/medvita-core/pull/304)

### Melhorias

- Redigir documentos no editor Markdown, em largura total ([#280](https://github.com/alaorneto/medvita-core/issues/280)) — PR [#286](https://github.com/alaorneto/medvita-core/pull/286)
- Buscar CID-10 por partes de palavras com texto completo e trigram ([#284](https://github.com/alaorneto/medvita-core/issues/284)) — PR [#290](https://github.com/alaorneto/medvita-core/pull/290)
- Dar a cada app da suíte um ícone próprio no menu do núcleo ([#279](https://github.com/alaorneto/medvita-core/issues/279)) — PR [#291](https://github.com/alaorneto/medvita-core/pull/291)
- Usar ícones em todos os botões e abas das quatro apps ([#277](https://github.com/alaorneto/medvita-core/issues/277)) — PR [#289](https://github.com/alaorneto/medvita-core/pull/289)
- Publicar o motivo do cancelamento e a nova consulta no evento de cancelamento ([#297](https://github.com/alaorneto/medvita-core/issues/297)) — PR [#304](https://github.com/alaorneto/medvita-core/pull/304)

### Correções

- Publicar o índice sem a suíte assinada enquanto houver agente anterior à 0.21 ([#268](https://github.com/alaorneto/medvita-core/issues/268)) — PR [#269](https://github.com/alaorneto/medvita-core/pull/269)
- Voltar a suíte assinada ao índice: o agente 0.21 exige a suíte para mover as apps ([#271](https://github.com/alaorneto/medvita-core/issues/271)) — PR [#272](https://github.com/alaorneto/medvita-core/pull/272)
- Igualar a altura dos painéis do Resumo do paciente ([#275](https://github.com/alaorneto/medvita-core/issues/275)) — PR [#276](https://github.com/alaorneto/medvita-core/pull/276)
- Usar a largura inteira no cadastro do paciente ([#281](https://github.com/alaorneto/medvita-core/issues/281)) — PR [#285](https://github.com/alaorneto/medvita-core/pull/285)
- Usar a largura inteira nas telas de configuração ([#282](https://github.com/alaorneto/medvita-core/issues/282)) — PR [#287](https://github.com/alaorneto/medvita-core/pull/287)

### Documentação

- Corrigir o caminho da seção 15 do guia: apps para a 0.8.1 antes do núcleo ([#273](https://github.com/alaorneto/medvita-core/issues/273)) — PR [#274](https://github.com/alaorneto/medvita-core/pull/274)

### Manutenção

- Conferir o orçamento de 300 ms nas telas das apps ([#278](https://github.com/alaorneto/medvita-core/issues/278)) — PR [#288](https://github.com/alaorneto/medvita-core/pull/288)
- **deps:** bump anthropics/claude-code-action from 1.0.290 to 1.0.296 (PR [#303](https://github.com/alaorneto/medvita-core/pull/303))

## [0.9.0](https://github.com/alaorneto/medvita-core/compare/v0.8.0...v0.9.0) — 2026-12-07

### ⚠ Mudanças incompatíveis

- **core:** bump Skeleton core to v0.21.0 and publish the suite as a signed .sksuite (PR [#266](https://github.com/alaorneto/medvita-core/pull/266)) — `!` em 86346c0: bump Skeleton core to v0.21.0 and declare the suite manifest; BREAKING CHANGE em 86346c0: the suite requires the Skeleton core >=0.21.0,<0.22.0. Update; `!` em título do PR: bump Skeleton core to v0.21.0 and publish the suite as a signed .sksuite; label `breaking-change`; A suíte passa a exigir o núcleo >=0.21.0,<0.22.0 e o índice com .sksuite (formato 4) só é lido por agente 0.21.0 ou mais novo; suite.json muda para o manifesto de suíte fechado e cada app declara a suíte. Sem mudança de dados ou de API de serviço.

### Correções

- Cartão da agenda espremido no Dia quando o dia não tem horários ([#262](https://github.com/alaorneto/medvita-core/issues/262)) — PR [#264](https://github.com/alaorneto/medvita-core/pull/264)
- Menu de abas repete ação de botão: aba "Marcar" na agenda médica ([#263](https://github.com/alaorneto/medvita-core/issues/263)) — PR [#264](https://github.com/alaorneto/medvita-core/pull/264)

### Manutenção

- Reduzir o CI e a suíte de testes para menos de 10 minutos ([#252](https://github.com/alaorneto/medvita-core/issues/252)) — PR [#254](https://github.com/alaorneto/medvita-core/pull/254)
- Dividir a suíte em oito fatias por Python para o CI ficar abaixo de 10 minutos ([#255](https://github.com/alaorneto/medvita-core/issues/255)) — PR [#256](https://github.com/alaorneto/medvita-core/pull/256)
- Publicar versão de manutenção sem tirar o índice da release Latest ([#257](https://github.com/alaorneto/medvita-core/issues/257)) — PR [#260](https://github.com/alaorneto/medvita-core/pull/260)
- Subir o núcleo para a v0.21.0 e adotar o manifesto de suíte e o .sksuite ([#265](https://github.com/alaorneto/medvita-core/issues/265)) — PR [#266](https://github.com/alaorneto/medvita-core/pull/266)

## [0.8.0](https://github.com/alaorneto/medvita-core/compare/v0.7.0...v0.8.0) — 2026-12-03

### ⚠ Mudanças incompatíveis

- **core:** telas de agenda e contabilidade nas apps e núcleo v0.19.0 (PR [#253](https://github.com/alaorneto/medvita-core/pull/253)) — `!` em 2f72140: bump Skeleton core to v0.19.0 and document library-only contract; BREAKING CHANGE em 2f72140: The suite now requires Skeleton >=0.19.0,<0.20.0 (core libraries org.skeleton.calendar and org.skeleton.ledger no longer expose member pages or menu entries).; `!` em título do PR: telas de agenda e contabilidade nas apps e núcleo v0.19.0; label `breaking-change`; A suíte passa a exigir o núcleo Skeleton >=0.19.0,<0.20.0 (em que org.skeleton.calendar e org.skeleton.ledger não expõem páginas de membro nem entradas de menu); deprecia SchedulingService.calendar_pages/CalendarPages mantendo compatibilidade, adiciona export_calendar e issue_calendar_link em SchedulingService e métodos de leitura contábil em FinanceService.

### Funcionalidades

- Consultar lançamentos e demonstrativos do livro no financeiro ([#246](https://github.com/alaorneto/medvita-core/issues/246)) — PR [#253](https://github.com/alaorneto/medvita-core/pull/253)

### Melhorias

- Baixar o .ics e assinar o calendário nas telas da agenda médica, sem páginas do núcleo ([#245](https://github.com/alaorneto/medvita-core/issues/245)) — PR [#253](https://github.com/alaorneto/medvita-core/pull/253)

### Manutenção

- Documentar que as bibliotecas do núcleo não têm telas e subir o núcleo ([#247](https://github.com/alaorneto/medvita-core/issues/247)) — PR [#253](https://github.com/alaorneto/medvita-core/pull/253)

## [0.7.0](https://github.com/alaorneto/medvita-core/compare/v0.6.0...v0.7.0) — 2026-12-03

### Funcionalidades

- Assistente de configuração da clínica em passos obrigatórios ([#242](https://github.com/alaorneto/medvita-core/issues/242)) — PR [#251](https://github.com/alaorneto/medvita-core/pull/251)

### Melhorias

- Abrir a configuração das apps dentro das Configurações ([#237](https://github.com/alaorneto/medvita-core/issues/237)) — PR [#251](https://github.com/alaorneto/medvita-core/pull/251)
- Levar a configuração da agenda médica para as Configurações, uma página por formulário ([#238](https://github.com/alaorneto/medvita-core/issues/238)) — PR [#251](https://github.com/alaorneto/medvita-core/pull/251)
- Levar caixas e preços para as Configurações e separar abrir, movimentar e fechar o caixa ([#239](https://github.com/alaorneto/medvita-core/issues/239)) — PR [#251](https://github.com/alaorneto/medvita-core/pull/251)
- Levar arquivos clínicos, modelos da clínica e catálogo de exames para as Configurações ([#240](https://github.com/alaorneto/medvita-core/issues/240)) — PR [#251](https://github.com/alaorneto/medvita-core/pull/251)
- Levar cadastro e importação de pacientes para as Configurações e incluir responsáveis, convênios e consentimentos em página própria ([#241](https://github.com/alaorneto/medvita-core/issues/241)) — PR [#251](https://github.com/alaorneto/medvita-core/pull/251)

## [0.6.0](https://github.com/alaorneto/medvita-core/compare/v0.5.1...v0.6.0) — 2026-12-03

### ⚠ Mudanças incompatíveis

- **suite:** declare io.medvita.core suite in v3 catalog and bump core to v0.18.0 (PR [#250](https://github.com/alaorneto/medvita-core/pull/250)) — BREAKING CHANGE em 34cbe74: The suite now requires Skeleton >=0.18.0,<0.19.0 and publishes; `!` em título do PR: declare io.medvita.core suite in v3 catalog and bump core to v0.18.0; label `breaking-change`; A suíte passa a exigir o núcleo Skeleton >=0.18.0,<0.19.0 e publica o índice skeleton-index.json no formato 3 (catalog_version: 3) com a suíte io.medvita.core (suite.json), formato recusado por agentes anteriores à v0.17.0 (catalogue_verification_failed); nenhuma API de serviços ou migration das apps muda.

### Funcionalidades

- Criar a carteira de contas a pagar, as despesas do livro e os fornecedores ([#230](https://github.com/alaorneto/medvita-core/issues/230)) — PR [#244](https://github.com/alaorneto/medvita-core/pull/244)
- Lançar, pagar, estornar e cancelar contas a pagar ([#231](https://github.com/alaorneto/medvita-core/issues/231)) — PR [#244](https://github.com/alaorneto/medvita-core/pull/244)
- Parcelar e repetir contas a pagar ([#232](https://github.com/alaorneto/medvita-core/issues/232)) — PR [#244](https://github.com/alaorneto/medvita-core/pull/244)
- Anexar boleto e nota às contas a pagar ([#233](https://github.com/alaorneto/medvita-core/issues/233)) — PR [#244](https://github.com/alaorneto/medvita-core/pull/244)
- Relatórios de contas a pagar ([#234](https://github.com/alaorneto/medvita-core/issues/234)) — PR [#244](https://github.com/alaorneto/medvita-core/pull/244)
- API REST das contas a pagar ([#235](https://github.com/alaorneto/medvita-core/issues/235)) — PR [#244](https://github.com/alaorneto/medvita-core/pull/244)
- Declarar o Medvita Core como suíte no catálogo v3 e subir o núcleo para v0.18.0 ([#243](https://github.com/alaorneto/medvita-core/issues/243)) — PR [#250](https://github.com/alaorneto/medvita-core/pull/250)

### Melhorias

- Chamar de "Contas a receber" as contas do paciente ([#229](https://github.com/alaorneto/medvita-core/issues/229)) — PR [#244](https://github.com/alaorneto/medvita-core/pull/244)

## [0.5.1](https://github.com/alaorneto/medvita-core/compare/v0.5.0...v0.5.1) — 2026-12-02

### Correções

- Esconder o nome ao lado do logo do tema Medvita também com esquema de cores forçado ([#226](https://github.com/alaorneto/medvita-core/issues/226)) — PR [#227](https://github.com/alaorneto/medvita-core/pull/227)

## [0.5.0](https://github.com/alaorneto/medvita-core/compare/v0.4.0...v0.5.0) — 2026-12-02

### ⚠ Mudanças incompatíveis

- correct the findings of the usability test by profile (PR [#224](https://github.com/alaorneto/medvita-core/pull/224)) — A suíte passa a exigir o núcleo 0.16 (faixa >=0.16.0,<0.17.0); check_in recusa chegada fora do dia da consulta (not_today); o administrador da organização deixa de ler o prontuário sem concessão de registro; CPF repetido passa a ser recusado. O resto é capacidade nova e correção: editor do atendimento que volta a gravar, acesso das agendas, fechamento do caixa por quem o altera, fuso da clínica em todas as apps, exames, retorno, convênio na marcação, preço com vigência, conta ligada à consulta, conferência do caixa e relatório.

### Funcionalidades

- Alertar ao prescrever substância a que o paciente é alérgico ([#198](https://github.com/alaorneto/medvita-core/issues/198)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)
- Criar a seção de antropometria no atendimento (peso, altura, IMC, circunferências) ([#200](https://github.com/alaorneto/medvita-core/issues/200)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)
- Pedir retorno em N dias na conduta e mostrar a fila de retornos à recepção ([#203](https://github.com/alaorneto/medvita-core/issues/203)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)
- Oferecer a vaga cancelada à lista de espera e remarcar trocando de profissional com histórico ([#206](https://github.com/alaorneto/medvita-core/issues/206)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)
- Marcar a consulta pelo convênio do paciente ([#207](https://github.com/alaorneto/medvita-core/issues/207)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)
- Alterar o preço de um item com vigência e reativar item desativado ([#212](https://github.com/alaorneto/medvita-core/issues/212)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)
- Ligar a conta à consulta e mostrar os atendimentos sem conta ([#213](https://github.com/alaorneto/medvita-core/issues/213)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)
- Criar o relatório de recebimentos por período, forma, profissional e tipo, com CSV ([#216](https://github.com/alaorneto/medvita-core/issues/216)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)

### Melhorias

- Ligar o rascunho do atendimento à consulta e avisar ao concluir com rascunho aberto ([#199](https://github.com/alaorneto/medvita-core/issues/199)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)
- Revisar documentos e resultados mostrando o conteúdo, e corrigir arestas do pedido de exames ([#201](https://github.com/alaorneto/medvita-core/issues/201)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)
- Avisar na marcação e na chegada sobre encaixe sobreposto, horário passado e paciente em duas agendas ([#205](https://github.com/alaorneto/medvita-core/issues/205)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)
- Criar a "Minha agenda" do profissional e avisá-lo da chegada do paciente ([#208](https://github.com/alaorneto/medvita-core/issues/208)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)
- Permitir configurar a duração do horário da agenda ([#209](https://github.com/alaorneto/medvita-core/issues/209)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)
- Editar e remover salas, profissionais, responsáveis e convênios ([#211](https://github.com/alaorneto/medvita-core/issues/211)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)
- Conferir o caixa por forma de pagamento e estornar num passo ([#214](https://github.com/alaorneto/medvita-core/issues/214)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)
- Incluir no recibo os dados da clínica e do atendimento, e buscar recibos e contas ([#215](https://github.com/alaorneto/medvita-core/issues/215)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)
- Esconder de cada perfil o que ele não usa e conferir a leitura clínica do administrador ([#218](https://github.com/alaorneto/medvita-core/issues/218)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)
- Facilitar achar a configuração da clínica e fazer os atalhos abrirem o que já existe ([#219](https://github.com/alaorneto/medvita-core/issues/219)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)
- Buscar pacientes pelos 4 dígitos finais e pelo responsável, e avisar CPF repetido ([#220](https://github.com/alaorneto/medvita-core/issues/220)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)
- Indicar a rolagem das abas no celular e não cortar colunas das tabelas ([#221](https://github.com/alaorneto/medvita-core/issues/221)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)

### Correções

- Tirar o anexo do formulário do editor do atendimento, que impede salvar e assinar ([#194](https://github.com/alaorneto/medvita-core/issues/194)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)
- Dar acesso à agenda criada com o profissional e permitir mudar o acesso de uma agenda pela tela ([#195](https://github.com/alaorneto/medvita-core/issues/195)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)
- Deixar o Financeiro fechar o caixa e explicar a quem não pode ([#196](https://github.com/alaorneto/medvita-core/issues/196)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)
- Calcular o alerta "Fora da faixa" pelo último valor de cada exame, não pelo último conjunto ([#197](https://github.com/alaorneto/medvita-core/issues/197)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)
- Mostrar o link da trilha de leitura só a quem pode abri-la e decidir se o profissional vê a trilha dos próprios pacientes ([#202](https://github.com/alaorneto/medvita-core/issues/202)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)
- Atualizar os tipos ao trocar a agenda na marcação, também vindo da lista de espera ([#204](https://github.com/alaorneto/medvita-core/issues/204)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)
- Registrar o conselho regional por região (CRN-3), não por UF ([#210](https://github.com/alaorneto/medvita-core/issues/210)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)
- Mostrar as horas no fuso da clínica em todas as apps ([#217](https://github.com/alaorneto/medvita-core/issues/217)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)

### Manutenção

- Subir o núcleo para a v0.16.0 ([#223](https://github.com/alaorneto/medvita-core/issues/223)) — PR [#224](https://github.com/alaorneto/medvita-core/pull/224)
- **deps:** bump anthropics/claude-code-action from 1.0.286 to 1.0.290 (PR [#225](https://github.com/alaorneto/medvita-core/pull/225))

## [0.4.0](https://github.com/alaorneto/medvita-core/compare/v0.3.0...v0.4.0) — 2026-12-01

### ⚠ Mudanças incompatíveis

- slots, profiles and settings screens for add-ons on core v0.15 (PR [#192](https://github.com/alaorneto/medvita-core/pull/192)) — A suíte passa a exigir o núcleo 0.15 (faixa >=0.15.0,<0.16.0); os registries de tela viram envelopes depreciados dos encaixes, e uma app de terceiros que contribui ação na consulta precisa de rota com organization_id e appointment_id, e um template de painel passa a receber o contexto do encaixe em vez de `panel`. O resto é capacidade nova: encaixes nas telas das quatro apps, perfis de acesso declarados, telas em Configurações › Apps e RecordsService.record_read.
- **records:** lab exams in the chart, ordered by panel, with photographed ranges and trends (PR [#193](https://github.com/alaorneto/medvita-core/pull/193)) — label `breaking-change`

### Funcionalidades

- Declarar os encaixes da página do paciente e desenhá-los no cabeçalho e nas abas ([#175](https://github.com/alaorneto/medvita-core/issues/175)) — PR [#192](https://github.com/alaorneto/medvita-core/pull/192)
- Declarar os encaixes do prontuário: faixa clínica, visão do prontuário, ações do rascunho e painéis ([#176](https://github.com/alaorneto/medvita-core/issues/176)) — PR [#192](https://github.com/alaorneto/medvita-core/pull/192)
- Declarar os encaixes da agenda e do financeiro ([#177](https://github.com/alaorneto/medvita-core/issues/177)) — PR [#192](https://github.com/alaorneto/medvita-core/pull/192)
- Declarar os perfis da suíte e marcar os grupos deles por padrão no setup de cada app ([#181](https://github.com/alaorneto/medvita-core/issues/181)) — PR [#192](https://github.com/alaorneto/medvita-core/pull/192)
- Levar as configurações das quatro apps para as telas de administração do núcleo ([#182](https://github.com/alaorneto/medvita-core/issues/182)) — PR [#192](https://github.com/alaorneto/medvita-core/pull/192)
- Permitir que outra app grave leituras de conteúdo clínico na trilha do prontuário ([#183](https://github.com/alaorneto/medvita-core/issues/183)) — PR [#192](https://github.com/alaorneto/medvita-core/pull/192)
- Criar o catálogo de marcadores, faixas de referência e painéis de exames ([#186](https://github.com/alaorneto/medvita-core/issues/186)) — PR [#193](https://github.com/alaorneto/medvita-core/pull/193)
- Pedir exames por painel e emitir o pedido como documento do prontuário ([#187](https://github.com/alaorneto/medvita-core/issues/187)) — PR [#193](https://github.com/alaorneto/medvita-core/pull/193)
- Lançar resultados de exames com a faixa de referência fotografada ([#188](https://github.com/alaorneto/medvita-core/issues/188)) — PR [#193](https://github.com/alaorneto/medvita-core/pull/193)
- Mostrar os exames na página do paciente com a evolução de cada marcador ([#189](https://github.com/alaorneto/medvita-core/issues/189)) — PR [#193](https://github.com/alaorneto/medvita-core/pull/193)

### Documentação

- Registrar a evidência da fonte GitHub da v0.3.0 ([#190](https://github.com/alaorneto/medvita-core/issues/190)) — PR [#191](https://github.com/alaorneto/medvita-core/pull/191)
- Reescrever os pontos de extensão com os encaixes, os perfis e as telas de configuração ([#180](https://github.com/alaorneto/medvita-core/issues/180)) — PR [#192](https://github.com/alaorneto/medvita-core/pull/192)
- Decidir onde ficam os exames laboratoriais e registrar o ADR ([#185](https://github.com/alaorneto/medvita-core/issues/185)) — PR [#193](https://github.com/alaorneto/medvita-core/pull/193)

### Manutenção

- Publicar o índice que a fonte GitHub do núcleo lê, e renová-lo ([#171](https://github.com/alaorneto/medvita-core/issues/171)) — PR [#172](https://github.com/alaorneto/medvita-core/pull/172)
- Subir o núcleo para a release com encaixes de interface e perfis de apps ([#174](https://github.com/alaorneto/medvita-core/issues/174)) — PR [#192](https://github.com/alaorneto/medvita-core/pull/192)
- Transformar os registries de tela em envelopes depreciados dos encaixes ([#178](https://github.com/alaorneto/medvita-core/issues/178)) — PR [#192](https://github.com/alaorneto/medvita-core/pull/192)
- Levar a app de referência med_example aos encaixes e provar cada um ([#179](https://github.com/alaorneto/medvita-core/issues/179)) — PR [#192](https://github.com/alaorneto/medvita-core/pull/192)

## [0.3.0](https://github.com/alaorneto/medvita-core/compare/v0.2.0...v0.3.0) — 2026-11-30

### ⚠ Mudanças incompatíveis

- **core:** pin the core to the v0.11.1 release (PR [#167](https://github.com/alaorneto/medvita-core/pull/167)) — label `breaking-change`; O piso do núcleo sobe de 0.8 para 0.11.1 nos manifestos e nas faixas do calendar e do ledger; cada app ganha a migration *_record_infrastructure e a app de referência diz o dono de cada consumidor de evento.
- **ui:** forms on the core's grid, read on the same grid, on core v0.12.0 (PR [#170](https://github.com/alaorneto/medvita-core/pull/170)) — `!` em 05fc340: pin the core to the v0.12.0 release; BREAKING CHANGE em 05fc340: the suite needs core 0.12.0, whose deployment agent runs; label `breaking-change`; O piso do núcleo sobe para 0.12.0, cujo agente de deployment só roda em container; a grade, as seções e a leitura espelhada dos formulários e o teste das marcas não mudam rota, DTO nem serviço.

### Melhorias

- Usar a grade de 12 colunas e seções nos formulários e espelhar a edição na leitura ([#162](https://github.com/alaorneto/medvita-core/issues/162)) — PR [#170](https://github.com/alaorneto/medvita-core/pull/170)

### Manutenção

- Subir o núcleo para a release com a grade, os grupos e as marcas dos formulários ([#164](https://github.com/alaorneto/medvita-core/issues/164)) — PR [#167](https://github.com/alaorneto/medvita-core/pull/167)
- Empacotar, assinar e publicar a primeira release ([#49](https://github.com/alaorneto/medvita-core/issues/49)) — PR [#168](https://github.com/alaorneto/medvita-core/pull/168)
- Subir o núcleo para a v0.12.0 ([#169](https://github.com/alaorneto/medvita-core/issues/169)) — PR [#170](https://github.com/alaorneto/medvita-core/pull/170)
- Adaptar as marcas de obrigatório e opcional ao núcleo depois de alaorneto/skeleton#944 ([#163](https://github.com/alaorneto/medvita-core/issues/163)) — PR [#170](https://github.com/alaorneto/medvita-core/pull/170)

## [0.2.0](https://github.com/alaorneto/medvita-core/compare/v0.1.0...v0.2.0) — 2026-11-29

### ⚠ Mudanças incompatíveis

- extension points for Medvita Pro and Medvita Business (PR [#108](https://github.com/alaorneto/medvita-core/pull/108)) — Pontos de extensão novos e aditivos, mas o piso do núcleo sobe de 0.4 para 0.5 nos manifestos: uma instalação no núcleo 0.4 deixa de aceitar a suíte.
- **scheduling:** book from the patient portal on the v0.6.0 core (PR [#110](https://github.com/alaorneto/medvita-core/pull/110)) — Agendamento online aditivo, mas o piso do núcleo sobe de 0.5 para 0.6.
- **ui:** safe clinical editing, whole printouts and confirmed irreversible actions (PR [#139](https://github.com/alaorneto/medvita-core/pull/139)) — Confirmações e correções de interface sem remover rota, mas o piso do núcleo sobe de 0.6 para 0.8, com atualização em passos no guia de implantação.
- **ui:** redesenhos da agenda e do paciente, listas de dados e ícones da suíte (PR [#145](https://github.com/alaorneto/medvita-core/pull/145)) — PatientService.page_tabs muda a saída (a aba detail vira summary e registration, ordens novas) e a rota med_patients:detail passa a abrir o Resumo.
- **ui:** busca de paciente por POST, caixa fechado na conta e abas sem esconder nenhuma (PR [#151](https://github.com/alaorneto/medvita-core/pull/151)) — PatientService.page_tabs deixa de devolver guardians, coverages e consents, e as buscas de paciente das páginas ignoram o q da URL.
- **forms:** forms that keep what was typed, tell each error on its field and say their result (PR [#166](https://github.com/alaorneto/medvita-core/pull/166)) — label `breaking-change`

### Funcionalidades

- Dar modalidade presencial ou teleconsulta ao tipo de atendimento e à consulta ([#98](https://github.com/alaorneto/medvita-core/issues/98)) — PR [#108](https://github.com/alaorneto/medvita-core/pull/108)
- Registrar itens consumidos no atendimento para outras apps ([#101](https://github.com/alaorneto/medvita-core/issues/101)) — PR [#108](https://github.com/alaorneto/medvita-core/pull/108)
- Permitir consultar horários livres e marcar por um ator externo ([#99](https://github.com/alaorneto/medvita-core/issues/99)) — PR [#110](https://github.com/alaorneto/medvita-core/pull/110)
- Mostrar o dia como quadro de horários por profissional ([#135](https://github.com/alaorneto/medvita-core/issues/135)) — PR [#145](https://github.com/alaorneto/medvita-core/pull/145)
- Abrir o paciente pela aba Resumo ([#136](https://github.com/alaorneto/medvita-core/issues/136)) — PR [#145](https://github.com/alaorneto/medvita-core/pull/145)
- Fixar a faixa clínica nas telas em que o médico decide ([#137](https://github.com/alaorneto/medvita-core/issues/137)) — PR [#145](https://github.com/alaorneto/medvita-core/pull/145)

### Melhorias

- Oferecer registry de painéis na conta e no recibo do financeiro ([#96](https://github.com/alaorneto/medvita-core/issues/96)) — PR [#108](https://github.com/alaorneto/medvita-core/pull/108)
- Expor os dados fiscais de um pagamento pelo serviço do financeiro ([#97](https://github.com/alaorneto/medvita-core/issues/97)) — PR [#108](https://github.com/alaorneto/medvita-core/pull/108)
- Oferecer painéis no atendimento e no documento e publicar o tipo do documento emitido ([#100](https://github.com/alaorneto/medvita-core/issues/100)) — PR [#108](https://github.com/alaorneto/medvita-core/pull/108)
- Pedir confirmação nas ações irreversíveis das quatro apps ([#119](https://github.com/alaorneto/medvita-core/issues/119)) — PR [#139](https://github.com/alaorneto/medvita-core/pull/139)
- Ajustar os formulários a dados pessoais, de saúde e financeiros ([#120](https://github.com/alaorneto/medvita-core/issues/120)) — PR [#139](https://github.com/alaorneto/medvita-core/pull/139)
- Dividir a configuração da agenda em subabas ([#138](https://github.com/alaorneto/medvita-core/issues/138)) — PR [#145](https://github.com/alaorneto/medvita-core/pull/145)
- Dar a cada conceito da suíte um ícone próprio ([#144](https://github.com/alaorneto/medvita-core/issues/144)) — PR [#145](https://github.com/alaorneto/medvita-core/pull/145)
- Não oferecer o recebimento com o caixa fechado ([#148](https://github.com/alaorneto/medvita-core/issues/148)) — PR [#151](https://github.com/alaorneto/medvita-core/pull/151)
- Mostrar o formato esperado e dizer o que corrigir nos campos com formato ([#159](https://github.com/alaorneto/medvita-core/issues/159)) — PR [#166](https://github.com/alaorneto/medvita-core/pull/166)
- Dar verbo às ações, uma ação primária por tela e confirmação ao encerrar ou remover ([#160](https://github.com/alaorneto/medvita-core/issues/160)) — PR [#166](https://github.com/alaorneto/medvita-core/pull/166)
- Dar nome acessível aos grupos de escolha e mostrar as opções curtas como radios ([#161](https://github.com/alaorneto/medvita-core/issues/161)) — PR [#166](https://github.com/alaorneto/medvita-core/pull/166)

### Correções

- Acompanhar a versão da suíte nas faixas da app de referência dos testes ([#104](https://github.com/alaorneto/medvita-core/issues/104)) — PR [#105](https://github.com/alaorneto/medvita-core/pull/105)
- Impedir que o editor de atendimento perca texto e assine seções não salvas ([#117](https://github.com/alaorneto/medvita-core/issues/117)) — PR [#139](https://github.com/alaorneto/medvita-core/pull/139)
- Manter timbre, código e avisos na impressão de documentos e recibos ([#118](https://github.com/alaorneto/medvita-core/issues/118)) — PR [#139](https://github.com/alaorneto/medvita-core/pull/139)
- Aproximar rótulo e valor nas listas de dados ([#143](https://github.com/alaorneto/medvita-core/issues/143)) — PR [#145](https://github.com/alaorneto/medvita-core/pull/145)
- Buscar paciente sem pôr o termo na URL ([#147](https://github.com/alaorneto/medvita-core/issues/147)) — PR [#151](https://github.com/alaorneto/medvita-core/pull/151)
- Mostrar todas as abas, com Privacidade sempre à vista ([#149](https://github.com/alaorneto/medvita-core/issues/149)) — PR [#151](https://github.com/alaorneto/medvita-core/pull/151)
- Tirar do histórico do navegador os dados do convênio e do prontuário ([#153](https://github.com/alaorneto/medvita-core/issues/153)) — PR [#166](https://github.com/alaorneto/medvita-core/pull/166)
- Gravar o valor digitado nos campos de dinheiro do financeiro ([#154](https://github.com/alaorneto/medvita-core/issues/154)) — PR [#166](https://github.com/alaorneto/medvita-core/pull/166)
- Não gravar a gravidade da alergia por omissão ([#155](https://github.com/alaorneto/medvita-core/issues/155)) — PR [#166](https://github.com/alaorneto/medvita-core/pull/166)
- Não esconder o período com erro na alteração de um dia da agenda ([#156](https://github.com/alaorneto/medvita-core/issues/156)) — PR [#166](https://github.com/alaorneto/medvita-core/pull/166)
- Mostrar no campo os erros do editor de atendimento e não perder o que foi digitado ([#157](https://github.com/alaorneto/medvita-core/issues/157)) — PR [#166](https://github.com/alaorneto/medvita-core/pull/166)
- Devolver o formulário recusado com o digitado e o erro no campo ([#158](https://github.com/alaorneto/medvita-core/issues/158)) — PR [#166](https://github.com/alaorneto/medvita-core/pull/166)

### Documentação

- Chamar a suíte de Medvita Core na documentação ([#102](https://github.com/alaorneto/medvita-core/issues/102)) — PR [#103](https://github.com/alaorneto/medvita-core/pull/103)

### Manutenção

- Subir o núcleo para a v0.6.0 ([#109](https://github.com/alaorneto/medvita-core/issues/109)) — PR [#110](https://github.com/alaorneto/medvita-core/pull/110)
- Subir o núcleo para a v0.8.0 ([#116](https://github.com/alaorneto/medvita-core/issues/116)) — PR [#139](https://github.com/alaorneto/medvita-core/pull/139)
- **deps:** bump anthropics/claude-code-action from 1.0.281 to 1.0.286 (PR [#146](https://github.com/alaorneto/medvita-core/pull/146))

## [0.1.0](https://github.com/alaorneto/medvita-core/releases/tag/v0.1.0) — 2026-11-22

### ⚠ Mudanças incompatíveis

- bring epics B to F to main (PR [#59](https://github.com/alaorneto/medvita-core/pull/59)) — `med_finance/migrations/0001_initial.py` alterado em «Migrations das apps»; `med_finance/migrations/0002_record_infrastructure.py` alterado em «Migrations das apps»; `med_patients/migrations/0001_initial.py` alterado em «Migrations das apps»; `med_patients/migrations/0002_record_infrastructure.py` alterado em «Migrations das apps»; `med_records/migrations/0001_initial.py` alterado em «Migrations das apps»; `med_records/migrations/0002_record_infrastructure.py` alterado em «Migrations das apps»; `med_scheduling/migrations/0001_initial.py` alterado em «Migrations das apps»; `med_scheduling/migrations/0002_record_infrastructure.py` alterado em «Migrations das apps»
- rename the app identifiers from io.katua.sk.med to io.medvita (PR [#72](https://github.com/alaorneto/medvita-core/pull/72)) — `!` em deef98b: rename the app identifiers from io.katua.sk.med to io.medvita; BREAKING CHANGE em deef98b: the app_id of every app changes. A manifest that depends; `!` em título do PR: rename the app identifiers from io.katua.sk.med to io.medvita; label `breaking-change`; O app_id das quatro apps muda de io.katua.sk.med.<app> para io.medvita.<app>; um manifesto que dependa do id antigo precisa declarar o novo. Nenhuma versão tinha sido publicada com os ids antigos.

### Funcionalidades

- Gerar as quatro apps vazias, o ambiente de desenvolvimento e o trem de versão ([#3](https://github.com/alaorneto/medvita-core/issues/3)) — PR [#50](https://github.com/alaorneto/medvita-core/pull/50)
- Criar o cadastro `PatientRegistry`, a tabela `Patient` e o `setup` ([#8](https://github.com/alaorneto/medvita-core/issues/8)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Implementar o serviço de pacientes: criar, buscar, alterar, situação, excluir e restaurar ([#9](https://github.com/alaorneto/medvita-core/issues/9)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Adicionar responsáveis e convênios do paciente ([#10](https://github.com/alaorneto/medvita-core/issues/10)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Adicionar consentimentos LGPD com finalidades registráveis ([#11](https://github.com/alaorneto/medvita-core/issues/11)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Oferecer os pontos de extensão da página do paciente ([#12](https://github.com/alaorneto/medvita-core/issues/12)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Criar as páginas e a API REST de pacientes ([#13](https://github.com/alaorneto/medvita-core/issues/13)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Importar pacientes por CSV ([#14](https://github.com/alaorneto/medvita-core/issues/14)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Atender os direitos do titular e fechar a documentação de `med_patients` ([#15](https://github.com/alaorneto/medvita-core/issues/15)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Criar consultório, profissionais, salas e tipos de atendimento ([#17](https://github.com/alaorneto/medvita-core/issues/17)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Criar agendas ligadas ao calendário, com grade e bloqueios ([#18](https://github.com/alaorneto/medvita-core/issues/18)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Calcular horários livres ([#19](https://github.com/alaorneto/medvita-core/issues/19)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Marcar, encaixar, remarcar e cancelar consultas com projeção no calendário ([#20](https://github.com/alaorneto/medvita-core/issues/20)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Implementar o fluxo de atendimento da consulta e as ações registráveis ([#21](https://github.com/alaorneto/medvita-core/issues/21)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Adicionar a lista de espera ([#22](https://github.com/alaorneto/medvita-core/issues/22)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Criar as páginas da agenda e integrar com a página do paciente ([#23](https://github.com/alaorneto/medvita-core/issues/23)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Criar a API REST da agenda e fechar a documentação de `med_scheduling` ([#24](https://github.com/alaorneto/medvita-core/issues/24)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Criar arquivo clínico, prontuário do paciente e guarda de retenção ([#26](https://github.com/alaorneto/medvita-core/issues/26)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Registrar tipos de seção e de documento com validação ([#27](https://github.com/alaorneto/medvita-core/issues/27)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Criar o atendimento em rascunho com tabelas seláveis ([#28](https://github.com/alaorneto/medvita-core/issues/28)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Assinar atendimentos por selo, com adendo e verificação ([#29](https://github.com/alaorneto/medvita-core/issues/29)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Adicionar alergias, medicamentos em uso e o resumo do prontuário ([#30](https://github.com/alaorneto/medvita-core/issues/30)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Adicionar o catálogo CID-10 e os diagnósticos ([#31](https://github.com/alaorneto/medvita-core/issues/31)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Adicionar modelos e documentos clínicos simples ([#32](https://github.com/alaorneto/medvita-core/issues/32)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Adicionar anexos, trilha de leitura e integração com a página do paciente ([#33](https://github.com/alaorneto/medvita-core/issues/33)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Criar as páginas do prontuário e a API REST e fechar a documentação de `med_records` ([#34](https://github.com/alaorneto/medvita-core/issues/34)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Criar tabela de preços, caixa e o `setup` com o livro contábil ([#36](https://github.com/alaorneto/medvita-core/issues/36)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Implementar a sessão de caixa com suprimento e sangria ([#37](https://github.com/alaorneto/medvita-core/issues/37)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Implementar a conta do paciente com título no livro ([#38](https://github.com/alaorneto/medvita-core/issues/38)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Registrar pagamentos com baixa no livro e estorno ([#39](https://github.com/alaorneto/medvita-core/issues/39)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Emitir recibos numerados, selados e anuláveis ([#40](https://github.com/alaorneto/medvita-core/issues/40)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Integrar o financeiro com a agenda e com a página do paciente ([#41](https://github.com/alaorneto/medvita-core/issues/41)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Criar as páginas do financeiro e a API REST ([#42](https://github.com/alaorneto/medvita-core/issues/42)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Adicionar relatórios e fechar a documentação de `med_finance` ([#43](https://github.com/alaorneto/medvita-core/issues/43)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Criar a lista de configuração da clínica, o guia de implantação e os dados de demonstração ([#47](https://github.com/alaorneto/medvita-core/issues/47)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Ligar as apps aos planos com medidores de quota ([#48](https://github.com/alaorneto/medvita-core/issues/48)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Aceitar tokens de cliente nativo nas APIs dos apps ([#61](https://github.com/alaorneto/medvita-core/issues/61)) — PR [#68](https://github.com/alaorneto/medvita-core/pull/68)
- Entregar o tema da marca Medvita como tema da instância trazido pela suíte ([#65](https://github.com/alaorneto/medvita-core/issues/65)) — PR [#69](https://github.com/alaorneto/medvita-core/pull/69)
- Dar forma de pagamento ao tipo, escolher os tipos de cada agenda e sugerir a duração ao marcar ([#79](https://github.com/alaorneto/medvita-core/issues/79)) — PR [#92](https://github.com/alaorneto/medvita-core/pull/92)
- Criar a agenda junto com o profissional e listar os calendários na agenda médica ([#85](https://github.com/alaorneto/medvita-core/issues/85)) — PR [#94](https://github.com/alaorneto/medvita-core/pull/94)
- Mostrar o link de assinatura de cada agenda e os calendários compartilhados ([#87](https://github.com/alaorneto/medvita-core/issues/87)) — PR [#94](https://github.com/alaorneto/medvita-core/pull/94)

### Melhorias

- Editar a grade semanal com vários períodos por dia e tipos por período ([#80](https://github.com/alaorneto/medvita-core/issues/80)) — PR [#92](https://github.com/alaorneto/medvita-core/pull/92)

### Correções

- Descontar as consultas ativas dos horários livres e mostrar períodos restritos a um tipo ([#76](https://github.com/alaorneto/medvita-core/issues/76)) — PR [#92](https://github.com/alaorneto/medvita-core/pull/92)
- Manter o encaixe ao remarcar para outra agenda e travar a agenda antes da consulta ([#77](https://github.com/alaorneto/medvita-core/issues/77)) — PR [#92](https://github.com/alaorneto/medvita-core/pull/92)
- Mostrar a cor do tipo de atendimento nas listas de consultas ([#78](https://github.com/alaorneto/medvita-core/issues/78)) — PR [#92](https://github.com/alaorneto/medvita-core/pull/92)

### Documentação

- Escrever o `AGENTS.md` da raiz e das apps e a documentação de arquitetura ([#5](https://github.com/alaorneto/medvita-core/issues/5)) — PR [#50](https://github.com/alaorneto/medvita-core/pull/50)
- Corrigir em docs/architecture.md como a conta do financeiro nasce ([#88](https://github.com/alaorneto/medvita-core/issues/88)) — PR [#91](https://github.com/alaorneto/medvita-core/pull/91)

### Manutenção

- Criar o repositório com licença proprietária e o fluxo `dev-workflow` ([#2](https://github.com/alaorneto/medvita-core/issues/2)) — PR [#50](https://github.com/alaorneto/medvita-core/pull/50)
- Rodar lint, suíte em PostgreSQL com a role runtime e diagnóstico dos pacotes no CI ([#4](https://github.com/alaorneto/medvita-core/issues/4)) — PR [#50](https://github.com/alaorneto/medvita-core/pull/50)
- Criar as fixtures compartilhadas da clínica A/B ([#6](https://github.com/alaorneto/medvita-core/issues/6)) — PR [#50](https://github.com/alaorneto/medvita-core/pull/50)
- Provar a jornada completa da clínica e as matrizes de isolamento ([#45](https://github.com/alaorneto/medvita-core/issues/45)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Provar os pontos de extensão com a app de referência `med_example` ([#46](https://github.com/alaorneto/medvita-core/issues/46)) — PR [#59](https://github.com/alaorneto/medvita-core/pull/59)
- Fechar as issues de PRs mesclados em branches empilhadas ([#58](https://github.com/alaorneto/medvita-core/issues/58)) — PR [#60](https://github.com/alaorneto/medvita-core/pull/60)
- Atualizar o skill dev-workflow para 1.2.1 ([#62](https://github.com/alaorneto/medvita-core/issues/62)) — PR [#63](https://github.com/alaorneto/medvita-core/pull/63)
- Atualizar o SKELETON_REF para o núcleo com a aparência da instância ([#64](https://github.com/alaorneto/medvita-core/issues/64)) — PR [#67](https://github.com/alaorneto/medvita-core/pull/67)
- Trocar os identificadores das apps de io.katua.sk.med para io.medvita ([#70](https://github.com/alaorneto/medvita-core/issues/70)) — PR [#72](https://github.com/alaorneto/medvita-core/pull/72)
- Renomear a suíte e o repositório de sk_med_core para medvita-core ([#71](https://github.com/alaorneto/medvita-core/issues/71)) — PR [#89](https://github.com/alaorneto/medvita-core/pull/89)
- Subir o núcleo para a versão com link de assinatura por calendário ([#86](https://github.com/alaorneto/medvita-core/issues/86)) — PR [#94](https://github.com/alaorneto/medvita-core/pull/94)
- bootstrap repository, license and dev workflow ([475211d](https://github.com/alaorneto/medvita-core/commit/475211d0807af05f1d058e16611cbac173aa41b5)) — parte de [#2](https://github.com/alaorneto/medvita-core/issues/2)
- **deps:** bump anthropics/claude-code-action from 1.0.275 to 1.0.276 (PR [#57](https://github.com/alaorneto/medvita-core/pull/57))
