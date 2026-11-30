# Prontuário: decisões

## Context

O sigilo médico exige que só a equipe assistencial de um paciente leia o prontuário, enquanto a recepção marca e recebe; uma clínica pode ter prontuário único ou cada profissional o seu. A lei pede guarda de 20 anos e nenhum registro assinado pode mudar.

## Decision

- **ADR-001, o arquivo clínico como unidade de sigilo.** `Archive` é o único contêiner; prontuários, atendimentos, listas, documentos e a trilha derivam dele. Quem lê o arquivo lê tudo dele; a recepção não recebe concessão. Uma clínica com prontuário único usa um arquivo `shared`; profissionais que não compartilham usam arquivos `personal`.
- **ADR-002, retenção por guarda registrada.** A guarda legal é uma função registrada em `med_patients` (`register_retention_guard`), consultada na exclusão e na anonimização do paciente; ela lê os prontuários da organização corrente sem ampliar o acesso.
- **ADR-003, selo no lugar de assinatura digital.** Assinar um atendimento é selá-lo pelo núcleo: o banco recusa qualquer mudança e o resumo SHA-256 cobre o conteúdo, as referências e as seções. O plano base não tem certificado ICP-Brasil nem o nível NGS2 da certificação SBIS; uma app de assinatura assinará o `seal_digest` sem tocar nas tabelas. As referências do atendimento ficam fora de `seal_fields` porque já são imutáveis desde a criação (`immutable_fields`); o resumo as cobre pelo `extra`.
- **ADR-004, exames laboratoriais dentro do prontuário (#185).** Pedido de exames por painel, resultados com faixa de referência e evolução por marcador servem a todas as especialidades e ficam no Medvita Core. Havia duas opções:
  - **(a) dentro do `med_records`.** O catálogo da clínica (marcadores, faixas e painéis próprios) deriva do `Archive`; pedidos e resultados derivam do `PatientChart`. O catálogo de referência (marcadores, faixas e painéis comuns) é global, só leitura, carregado por comando, como a CID-10.
  - **(b) uma app nova `med_labs` (`io.medvita.labs`).** O núcleo não deixa uma tabela derivar do contêiner de outra app. A `med_labs` teria contêiner próprio, e cada leitura exigiria o contêiner dela **e** a leitura do prontuário pelo `RecordsService`: acesso em conjunção, com regra de serviço nova, trilha e selo reimplementados e uma concessão a mais por clínica.

  **Decisão: (a).** Os exames herdam o sigilo por arquivo clínico, a trilha de leitura e o selo sem regra nova; um exame não faz sentido sem o prontuário do paciente, e quem lê o arquivo é quem pede e interpreta os exames. Contra (a): o `med_records` cresce, e a cobrança dos exames não pode ser separada da do prontuário. Se um dia isso for necessário, os exames saem para uma app própria com migração de dados, que é a opção (b) com o custo dela.

## Consequences

- Mudar quem lê um prontuário é conceder ou revogar no arquivo, nunca no prontuário.
- Toda coluna nova revisa `read_fields`, `personal_fields`, `sensitive_fields` e a migration de infraestrutura.
- Os exames seguem o arquivo clínico: quem lê o arquivo lê os pedidos e os resultados dos prontuários dele, a recepção e o financeiro nunca. Pedido emitido e conjunto de resultados confirmado são selados, e a leitura e a impressão entram na trilha. Add-ons decidem por registry de regra quais exames um conselho pode pedir e informam a gestação ativa, sem tabela própria no prontuário.
