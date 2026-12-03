# Medvita Core

[![CI](https://github.com/alaorneto/medvita-core/actions/workflows/ci.yml/badge.svg)](https://github.com/alaorneto/medvita-core/actions/workflows/ci.yml)

Suíte proprietária de apps para consultórios e pequenas clínicas sobre o [Skeleton](https://github.com/alaorneto/skeleton). O repositório guarda as quatro apps do plano base; cada uma é publicada como um pacote `.skapp` assinado e declarada em [`suite.json`](suite.json) como a suíte `io.medvita.core` no índice assinado (catálogo v3), para instalação e atualização conjuntas pelo fluxo de atualizações do núcleo.

| Pacote e label | `app_id` | Nome exibido | Depende de |
|---|---|---|---|
| `med_patients` | `io.medvita.patients` | Pacientes | — |
| `med_scheduling` | `io.medvita.scheduling` | Agenda médica | Pacientes, biblioteca de agenda do núcleo (`org.skeleton.calendar`) |
| `med_records` | `io.medvita.records` | Prontuário | Pacientes, Agenda médica |
| `med_finance` | `io.medvita.finance` | Financeiro | Pacientes, Agenda médica, biblioteca contábil do núcleo (`org.skeleton.ledger`) |

Agenda (`org.skeleton.calendar`) e livro contábil (`org.skeleton.ledger`) são bibliotecas do núcleo (tabelas, serviços, APIs e telas de configuração em **Configurações → Apps**, sem entrada no menu nem telas de uso diário): toda função usada pela clínica está nas quatro apps da suíte. O núcleo não é copiado para cá: ele vem instalado no ambiente virtual (wheel de uma release ou commit fixo do repositório do Skeleton).

## Como implantar

Veja o [guia de implantação](docs/deployment-guide.md): apps do núcleo, pacotes, CID-10, grupos, o assistente "Configuração da clínica" e os dados de demonstração.

## Como desenvolver

Veja `docs/development.md` (ambiente, variáveis, banco de teste e comandos). As regras para agentes e desenvolvedores estão no `AGENTS.md`.

## Produto e sistema de design

O [`PRODUCT.md`](PRODUCT.md) registra para quem é o produto, o que o diferencia e os compromissos de marca; o [`DESIGN.md`](DESIGN.md) registra o sistema visual (cores nos dois modos, tipografia, estados, tabelas, impressão), que o tema Medvita (`med_patients/themes/medvita/`) aplica sobre os componentes do núcleo.

## Licença

Software proprietário da Katuá Tech. Todos os direitos reservados; veja `LICENSE`.
