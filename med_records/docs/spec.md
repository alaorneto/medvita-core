# Prontuário

O registro clínico do consultório: arquivos clínicos, o prontuário de cada paciente, atendimentos com seções estruturadas selados na assinatura, adendos, alergias, medicamentos em uso, CID-10, catálogo, pedido e resultados de exames, modelos, documentos simples, anexos e a trilha de leitura. A app **não** faz assinatura digital ICP-Brasil, receita de controlados, laudo de exame nem telemedicina.

## Contract

### Ativação e dependências

Depende de `io.medvita.patients` (o paciente de cada prontuário) e de `io.medvita.scheduling` (a ficha do profissional que assina e a consulta atendida). Instalada globalmente e ativada por organização, depois das dependências.

### Acesso

Um contêiner (`SecuredRecord` exposto): `Archive`, o arquivo clínico, unidade de sigilo. Todo o resto deriva dele, direto ou pelo prontuário: ler pede `read` no arquivo, escrever pede `update`. A recepção não recebe concessão em arquivo nenhum e por isso não lê conteúdo clínico.

O `setup` (capacidade `access.manage`) tem dois modos:

- `shared`: um arquivo padrão da clínica, privado e do administrador, lido e escrito pelos grupos informados. A página vem com os grupos dos perfis Profissional de saúde e Médico marcados (#181), nunca com a Recepção nem o Financeiro; a organização do prontuário continua sem opção marcada.
- `per_professional`: um arquivo pessoal para cada profissional ativo vinculado a uma pessoa, do qual a pessoa é dona; ninguém mais o lê.

Em ambos, o papel `member` recebe leitura e alteração da tabela de arquivos (quem decide são as concessões por registro). `create_archive` cria outros arquivos (uma especialidade, um profissional novo).

### Modelo de dados

**`Archive`** (contêiner): `name`, `kind` (`shared` ou `personal`, imutável), `is_default` (um por organização).

**`PatientChart`** (derivada do arquivo): `archive` e `patient` (imutáveis; um prontuário vivo por arquivo e paciente), `opened_at`, `last_entry_at` (o último registro clínico, base da guarda legal).

**`Encounter`** (derivada do prontuário, selável): `chart`, `patient`, `code` (`E` + 8 dígitos da sequência `med_records.encounter`), `kind` (consulta, retorno, procedimento, contato a distância, anotação, adendo), `occurred_at` (não futura), `author` (a pessoa), `author_name` e `author_council` (fotografia na assinatura; `personal_fields`), `appointment` (opcional), `amends` (só no adendo). As referências (`chart`, `patient`, `author`, `appointment`, `amends`) são imutáveis desde a criação; o selo congela `code`, `kind`, `occurred_at`, `author_name` e `author_council`, e o resumo cobre também as referências e as seções.

**`EncounterSection`** (derivada do atendimento, três saltos até o arquivo; `seal_parent` do atendimento): `section_type` e `type_version`, `position`, `data` (JSON) e `text`, ambos em `sensitive_fields`. Uma seção viva por tipo e posição.

**`EncounterConsumption`** (derivada do atendimento; `seal_parent` do atendimento): um item de outra app consumido no atendimento, como fotografia da oferta do provedor: `provider` (o código do provedor), `item_ref` (a referência opaca da app dona), `item_label` (em `sensitive_fields`: uma vacina diz por que o paciente veio), `unit`, `quantity` (decimal positivo, até três casas) e `lot`. Nunca FK para a outra app.

**`Allergy`** (derivada do prontuário): `substance` e `reaction` (`sensitive_fields`), `category` (medicamento, alimento, ambiental, outra), `severity` (leve, moderada, grave, não informada), `status` (ativa, resolvida, descartada), `noted_on`.

**`Medication`** (derivada do prontuário): `name`, `dose`, `frequency` e `note` (`sensitive_fields`), `route`, `started_on`, `ended_on` (não antes do início), `status` (em uso, suspenso, encerrado).

**`Icd10Code`** (`SystemRecord` global, não exposta): `code` (único), `description`, `is_category`, `search_text` (normalizado). Sem dado de organização; escrita só pelo comando `load_icd10`.

**`LabMarker`**, **`LabReferenceRange`** e **`LabPanel`** (`SystemRecord` globais, não expostas, #186): o catálogo de exames de referência. `LabMarker`: `code`, `name`, `unit`, `loinc` (vazio quando incerto), `category`, `decimals` (0 a 4), `catalog_version`, `search_text`; um código por versão. `LabReferenceRange`: `marker`, `sex` (`female`, `male`, `any`), `age_min_months` e `age_max_months` (intervalo `[mínimo, máximo)`, vazio é aberto), `pregnancy` (`none`, `t1`, `t2`, `t3`, `any`), `low` e `high` (decimais; ao menos um, `low` não acima de `high`), `label`, `source` (a fonte dos valores), `catalog_version`. `LabPanel`: `code`, `name`, `markers` (códigos da mesma versão, em ordem), `catalog_version`. Sem dado de organização; o guard do banco recusa escrita fora do contexto de sistema sem organização (`writes: "system"`) e toda coluna é imutável: só o comando `load_lab_catalog` grava, e só linhas novas.

**`ArchiveLabMarker`**, **`ArchiveLabRange`** e **`ArchiveLabPanel`** (derivadas do arquivo, #186): o catálogo próprio da clínica. `ArchiveLabMarker`: como o marcador do catálogo, com `is_active`; o código é único no arquivo e não repete um do catálogo de referência. `ArchiveLabRange`: a faixa do laboratório da clínica (`lab_name`), de um marcador do catálogo (`marker`) **ou** próprio (`archive_marker`), com os mesmos seletores e limites e `is_active`. `ArchiveLabPanel`: `code`, `name`, `markers` (referências opacas, em ordem), `author` (preenchido: painel pessoal, só o autor vê e altera) e `is_active`. Nada disso é dado de paciente: nenhuma coluna em `personal_fields` ou `sensitive_fields`.

**`EntryTemplate`** (derivada do arquivo): `name`, `specialty`, `kind` (atendimento ou documento), `sections` (seções validadas pelo tipo), `document_kind` e `body` (para documento), `author` (preenchido: modelo pessoal, só o autor vê e altera), `is_active`.

**`ClinicalDocument`** (derivada do prontuário, selável): `code` (`D` + 8 dígitos da sequência `med_records.document`), `kind` (tipo registrado), `title` e `body` (`sensitive_fields`), `issued_at`, `author`, `author_name` e `author_council` (fotografia na emissão), `encounter` (opcional), `replaces` (documento substituído). O selo congela código, tipo, título, texto, emissão e autor; o resumo cobre as referências.

**`LabOrder`** (derivada do prontuário, selável, #187): `code` (`X` + 8 dígitos da sequência `med_records.lab_order`), `requested_at` (a abertura do rascunho e, emitido, a emissão), `author`, `clinical_indication` (`sensitive_fields`), `encounter` (opcional, do mesmo prontuário), `status` (`draft` ou `issued`) e `document` (o `ClinicalDocument` emitido; o banco exige documento no emitido e nenhum no rascunho). As referências (`chart`, `patient`, `author`, `encounter`) são imutáveis desde a criação; o selo congela código, data, indicação, situação e documento, e o resumo cobre também as referências e os itens.

**`LabOrderItem`** (derivada do pedido; `seal_parent` do pedido): um marcador do pedido, fotografado do catálogo quando entrou: `marker_ref` (a referência opaca `g:`/`a:`), `marker_code` e `marker_name`, `panel_code` e `panel_name` (o painel que o trouxe, vazios no avulso) e `position`; tudo imutável, código e nomes em `sensitive_fields` (o exame pedido diz algo da saúde do paciente). Um marcador vivo por pedido.

**`LabResultSet`** (derivada do prontuário, selável, #188): os resultados de uma coleta. `code` (`R` + 8 dígitos da sequência `med_records.lab_results`), `author`, `collected_on` (data, nunca futura), `lab_name` (`sensitive_fields`), `order` (o `LabOrder` emitido do mesmo prontuário que os resultados atendem, opcional), `attachment` (o `sysid` do anexo do prontuário com o laudo, opcional, conferido pelo serviço), as fotografias tiradas na criação `sex` e `age_months` (`personal_fields`; a idade em meses na data da coleta, vazia sem data de nascimento) e `pregnancy` (`none`, `t1`, `t2`, `t3`; `sensitive_fields`; o banco recusa trimestre no sexo masculino), `status` (`draft` ou `confirmed`, com `confirmed_at` só no confirmado), `source` (`manual`) e `supersedes` (o conjunto confirmado que este corrige). As referências são imutáveis desde a criação; o selo congela as colunas e o resumo cobre também as referências e os resultados.

**`LabResult`** (derivada do conjunto; `seal_parent` do conjunto): `marker_ref` (`g:`/`a:`), `marker_code`, `marker_name` e `unit` fotografados do marcador, `value` (decimal em texto canônico com ponto, vazio no qualitativo), `value_text` (resultado qualitativo ou observação do laudo, até 200), a faixa **copiada** no lançamento: `range_ref` (qual faixa foi usada), `range_low` e `range_high` (texto canônico, vazio é aberto), `range_label`, `range_source` (a fonte da linha do catálogo ou o laboratório da clínica), e `flag` (`low`, `normal`, `high`, `unknown`) e `position`. Tudo menos a referência, a unidade e a posição em `sensitive_fields`. Um resultado vivo por marcador no conjunto; o banco exige valor ou texto.

**`AccessLog`** (derivada do prontuário, nunca muda): `actor`, `action` (leitura do prontuário, de atendimento, de documento, impressão, download de anexo, exportação, leitura e impressão de pedido de exames, leitura de resultados de exames), `target_table`, `target_id`, `at`.

Anexos (PDF, JPEG, PNG, até 20 MB) ficam no armazenamento privado do núcleo, no prontuário (exames e documentos externos) ou num atendimento em rascunho (o selo os cobre depois).

### Prontuário

`open_chart` obtém ou cria o prontuário do paciente: exige alteração no arquivo e leitura do paciente. Sem `archive_id` usa o arquivo padrão que o ator altera, ou o único; com vários e nenhum padrão, pede o arquivo. `chart` e `charts_for_patient` não devolvem conteúdo clínico.

### Atendimentos em rascunho

- `start_encounter` cria um rascunho do ator (alteração no arquivo). Com uma consulta, confere que é do mesmo paciente e, se ela está em "chegou", tenta iniciá-la na agenda; a recusa da agenda não impede o rascunho.
- Só o autor altera ou descarta o rascunho; os outros leitores do arquivo o veem marcado "rascunho, não assinado".
- `save_section` valida pelo tipo de seção, usa a revisão do **atendimento** como CAS (cada seção salva sobe a revisão) e atualiza `last_entry_at` do prontuário. `remove_section` e `discard_draft` são exclusões lógicas; atendimento assinado responde `Conflict("signed")`.
- `encounters` devolve só cabeçalhos; `encounter` devolve o conteúdo e registra a leitura na trilha.
- `encounter_history` (#133) devolve, pela mesma paginação por cursor, cada atendimento com os tipos das seções e a queixa principal da anamnese, cortada em 80 caracteres; como a queixa é conteúdo clínico, grava a leitura do prontuário (`view_chart`) na trilha. O atendimento não tem campo de motivo próprio: sem anamnese com queixa, a lista mostra o tipo da primeira seção.
- `my_drafts` (#133) lista os rascunhos (atendimentos, adendos e documentos) que o **próprio ator** escreveu nos arquivos que ele lê, a última alteração primeiro, sem conteúdo clínico; com `chart_id`, só os daquele prontuário. O rascunho de outro profissional nunca aparece, nem a quem lê o mesmo arquivo.
- O conteúdo das seções sai `[REDACTED]` na auditoria.
- **Itens consumidos.** Uma app dona de catálogo (estoque, vacinas) registra `register_consumable_provider(code, provider)`; `provider(*, actor)` autoriza pelo serviço dela e devolve os `ConsumableItem(ref, label, unit)` que o ator pode escolher. `consumable_items` lista as ofertas das apps ativas para um rascunho (vazio no assinado e sem provedor). `add_consumption` grava um item oferecido ao ator (outro responde `InvalidInput`), com quantidade e lote, usa a revisão do atendimento como CAS e só vale no rascunho do autor; `remove_consumption` é exclusão lógica. O editor mostra a seção "Itens consumidos" só quando há provedor ativo ou item gravado.

### Assinatura, adendo e verificação

- `sign_encounter`: só o autor, com pelo menos uma seção preenchida (`Conflict("empty")`) e uma ficha de profissional com conselho na agenda (`Conflict("professional_required")`). Grava `author_name` e `author_council` da ficha, sela o atendimento (`skeleton.records.sealing.seal_record`, com as referências, as seções e, quando há, os itens consumidos no `extra`) e publica `med_records.encounter_signed` e um `med_records.items_consumed` por item (`encounter`, `provider`, `item_ref`, `quantity`, `lot`: a referência do item, nunca a descrição nem o paciente). Um atendimento sem item tem o mesmo resumo de antes. Com a consulta vinculada em atendimento, tenta concluí-la; a recusa da agenda não desfaz a assinatura e `appointment_completed` diz o que aconteceu.
- Depois de assinado, nada muda: seções, exclusão e anexos novos são recusados pelo serviço e pelo guard do banco. **Não há assinatura digital ICP-Brasil**: o selo é o resumo SHA-256 do conteúdo, que uma app de assinatura poderá assinar. A tela o chama de "Código de verificação" e mostra os 12 primeiros caracteres; o código inteiro está no `title`, no texto para leitor de tela e na impressão (#133).
- `add_addendum`: qualquer profissional que altera o arquivo cria um rascunho `addendum` com texto livre apontando para o original assinado; assina-se pelo mesmo `sign_encounter`. O original nunca muda e lista os adendos assinados.
- `verify_encounter` recalcula o resumo a partir do conteúdo gravado.
- A ação "Atender" (`med_records.attend`) aparece nas consultas em "chegou" e "em atendimento". A rota `attend` só aceita POST com CSRF (#131): ela abre o prontuário, cria o rascunho e inicia a consulta, então um GET responde 405 e não cria nada.

### Alergias, medicamentos e resumo

`allergies` lista as ativas primeiro (as graves antes); `medications`, as em uso primeiro. Alterar a situação é `update_allergy` / `update_medication` com CAS; a auditoria guarda o histórico com o conteúdo redigido. `chart_summary` reúne as alergias ativas, os medicamentos em uso e os cinco últimos cabeçalhos de atendimento. Toda leitura dessas listas grava a trilha.

### Modelos e documentos

- `create_template` grava um modelo de atendimento (seções validadas) ou de documento (texto com marcadores) no arquivo; `personal=True` o deixa só para o autor. `update_template` altera ou desativa (`active=False`), com CAS. `start_encounter(template_id=...)` cria as seções do modelo; `draft_document(template_id=...)` usa o texto dele.
- `draft_document` cria o rascunho com o texto do modelo ou do tipo, trocando os marcadores pelo nome de exibição do paciente, a data no fuso do consultório e o nome do profissional. Só o autor altera (`update_document`).
- `issue_document`: só o autor, com texto e ficha de profissional com conselho; grava a emissão e o autor, sela e publica `med_records.document_issued` (sem título nem texto). Emitido, não muda.
- `replace_document` cria um rascunho com o mesmo conteúdo e `replaces`; emitido o novo, o antigo aparece "substituído por <código>" e continua íntegro (`verify_document`).
- A receita simples traz o aviso de que não serve para medicamentos sujeitos a controle especial.

### CID-10

O repositório não distribui a tabela CID-10. O operador baixa a oficial (DATASUS), converte para um CSV `code;description` e roda `python -m django load_icd10 <arquivo.csv> --confirm` (sem `--confirm`, só valida). O arquivo inteiro é validado antes de gravar (código `^[A-Z][0-9]{2}(\.[0-9])?$`, descrição de 1 a 300 caracteres, sem código repetido), numa transação: uma linha inválida aborta tudo e o erro diz o número da linha. Rodar de novo só atualiza descrições.

`search_icd10` busca por prefixo de código (`J45`) ou pelas palavras da descrição sem acento (`asma`), até 50 resultados, para qualquer ator com a app ativa. Sem catálogo carregado, o formulário de diagnóstico aceita código e descrição digitados (validação só de formato); a seção guarda `code` e `description` como fotografia, nunca uma FK. Limite conhecido: a tabela é global e o núcleo não impede a role runtime de escrevê-la; nenhum serviço, página ou API da app escreve nela, só o comando.

### Catálogo de exames (#186)

Base do pedido e do resultado de exames (#184, decisão no ADR-004). Dois níveis:

- **Catálogo de referência**, global e só leitura, carregado pelo operador com `python -m django load_lab_catalog <arquivo.csv> --version <v> [--confirm]`, como a CID-10: sem `--confirm` só valida; o arquivo inteiro é validado antes de gravar, numa transação, e o erro diz o número da linha (faixa com `low` acima de `high`, marcador, painel ou faixa repetidos, sexo, gestação ou categoria desconhecidos, gestação no sexo masculino, faixa ou painel de marcador fora do arquivo). A mesma versão de novo não muda nada (com outro conteúdo, é recusada); uma versão nova cria linhas novas e nunca altera as antigas. A versão corrente é a carregada por último; os serviços listam só ela. O repositório traz `refdata/lab_catalog_v1.csv`: 42 marcadores mais pedidos, faixas genéricas de adultos com a fonte em cada linha, e os painéis "Hemograma", "Perfil lipídico", "Anemia", "Tireoide", "Rotina de nutrologia" e "Gestante 1º trimestre" (origem, formato e revisão em `refdata/README.md`).
- **Catálogo próprio**, no arquivo clínico: marcadores que o catálogo não tem, faixas do laboratório que a clínica usa e painéis (compartilhados ou pessoais). Quem lê o arquivo lê o catálogo dele; quem escreve no arquivo cadastra e altera; a recepção não lê nada. Nada é excluído: um item sai de uso com `is_active=False`.

Um marcador é referido por `marker_ref` opaco: `g:<sysid de LabMarker>` ou `a:<sysid de ArchiveLabMarker>`. Uma referência `g:` de uma versão antiga vale como o mesmo código na versão corrente (quando a versão corrente ainda o tem), e as faixas do laboratório de um marcador do catálogo valem para o código em qualquer versão. Valores são decimais em texto canônico com ponto (`"0.51"`, `"150"`), nunca `float`; o serviço aceita vírgula na entrada.

**Escolha da faixa** (`lab_reference_range`, regras puras em `labs.py`): entre as faixas que se aplicam à pessoa (sexo, idade em meses no intervalo `[mínimo, máximo)` e gestação), vence a mais específica, nesta ordem: **gestação** (um trimestre vence `none`, que vence `any`), **idade** (o intervalo mais estreito vence o mais largo; limite vazio é aberto) e **sexo** (um sexo vence `any`); empate vai para o menor rótulo. Uma faixa ativa do laboratório da clínica que se aplica vence a do catálogo; com `lab_name`, só as daquele laboratório concorrem (sem nenhuma, vale o catálogo). `intersex` e `unknown` só recebem faixas de qualquer sexo. Sem faixa aplicável, `None` (o catálogo v1 não tem faixas pediátricas).

Serviços: `lab_markers`, `lab_panels`, `lab_ranges`, `lab_reference_range` (leitura do arquivo) e `create_lab_marker`, `create_lab_range`, `create_lab_panel` (alteração no arquivo, com `idempotency_key`) e `update_lab_marker`, `update_lab_range`, `update_lab_panel` (pares de mudança com CAS; o catálogo de referência responde `NotFound`, porque não muda pelo serviço). Contrato em `docs/service-api.md`.

### Pedido de exames (#187)

O profissional monta o pedido escolhendo painéis e marcadores do catálogo, com a indicação clínica, e emite. O documento de texto livre "Pedido de exame" continua existindo; o pedido estruturado é outro caminho para o mesmo tipo de documento.

- **Rascunho.** `draft_lab_order` (alteração no arquivo do prontuário; com `encounter_id`, um atendimento legível do mesmo prontuário) abre o rascunho do autor com o código da sequência; a mesma chave devolve o mesmo. Só o autor altera: `update_lab_order` (indicação clínica, até 2.000 caracteres), `add_lab_order_items` e `remove_lab_order_item`, todos com a revisão do pedido como CAS; outra pessoa que escreve no arquivo recebe `Forbidden`, e o emitido responde `Conflict("issued")`.
- **Itens.** `add_lab_order_items(panel_code=..., marker_refs=(...))` acrescenta os marcadores de um painel, marcadores avulsos ou os dois, no fim do pedido. O painel é procurado pelo código entre os que o ator vê no arquivo: o próprio ativo (o pessoal do ator antes do compartilhado) vence o do catálogo de mesmo código; o do catálogo traz os marcadores da versão corrente. Um marcador próprio desativado, desconhecido ou de outro arquivo é recusado (`InvalidInput`); um que o pedido já tem não se repete; o pedido tem até 100 exames. Cada item fotografa a referência, o código e o nome do marcador e o painel.
- **Regras de quem pede o quê.** Um add-on registra `register_lab_scope(code, scope)`; `scope(*, actor)` devolve `LabScope(markers, panels)` com os códigos permitidos (`None`, tudo). Com mais de uma regra de apps ativas vale a interseção, e uma regra que falha não deixa pedir nada. A regra vale no acréscimo (o painel e cada marcador) e de novo na emissão (cada item e o painel que o trouxe): fora dela, `Forbidden("lab_scope")`, sem gravar nada e sem nomear o exame na mensagem. Sem regra, nada além do conselho na emissão.
- **Emissão.** `issue_lab_order` (só o autor) recusa o pedido vazio (`Conflict("empty")`) e o autor sem ficha de profissional com conselho (`Conflict("professional_required")`), confere as regras e gera o texto canônico de `labs.lab_order_text`: "Paciente", "Solicito:", os itens agrupados sob o nome do painel na ordem em que os painéis entraram, os avulsos por último ("Outros exames" quando há painel antes) e a indicação clínica no fim. O mesmo pedido dá o mesmo texto. O texto vira um documento `med_records.exam_request` pelo fluxo de sempre (`draft_document` troca `{{patient_name}}`, `issue_document` fotografa o autor, sela e publica `document_issued`): ele aparece entre os documentos do prontuário e pode ser substituído e assinado pelo Pro como qualquer outro. Depois o pedido grava `issued`, o documento e a data, é selado com os itens e publica `lab_order_issued` com `code`, `chart`, `patient`, `document` e `seal_digest`, nunca indicação nem marcador. Emitido, nem modelo nem SQL o alteram.
- **Leitura.** `lab_orders` dá os cabeçalhos do prontuário (código, data, situação, quantidade de exames; sem conteúdo clínico, sem trilha); `lab_order` dá a indicação, os itens e, emitido, o cabeçalho e o texto do documento, gravando na trilha `view_lab_order` ou, com `printing`, `print_lab_order`. Quem não lê o arquivo (a recepção, outra organização, o profissional de outro arquivo) recebe `NotFound`.

### Resultados de exames (#188)

O profissional lança os valores de um laudo (em papel ou PDF anexado ao prontuário), avulso ou a partir de um pedido emitido; o sistema sugere a faixa de referência para o sexo, a idade e a gestação do paciente na data da coleta, marca o que está fora e, na confirmação, sela o conjunto com a faixa usada.

- **Conjunto.** `draft_lab_results` (alteração no arquivo do prontuário) abre o rascunho do autor com a data da coleta (não futura, não antes do nascimento), o laboratório, o pedido (emitido e do mesmo prontuário; os marcadores dele ficam pendentes até receberem valor) e o anexo do laudo (um anexo do prontuário). A mesma chave devolve o mesmo rascunho.
- **Fotografias.** O sexo e a idade em meses na data da coleta vêm do cadastro, pelo `PatientService().header`, e a gestação de um provedor `register_pregnancy_status_provider` de app ativa (o primeiro trimestre pela ordem dos códigos; todos sem gestação, `none`). Sem provedor que responda, vale o que o profissional informou (a página pergunta o trimestre quando não há provedor ativo e o sexo não é masculino); no sexo masculino é sempre `none`. Um provedor que falha é ignorado, com o código e o tipo do erro no log. As fotografias não mudam se o cadastro mudar depois.
- **Valores.** `set_lab_result` grava (ou regrava) o resultado de um marcador do catálogo (versão corrente) ou próprio ativo do arquivo: `value` decimal (vírgula ou ponto; nunca `float`; até quatro casas) gravado com ponto e/ou `value_text`; sem os dois, o resultado sai do conjunto (exclusão lógica). Até 100 resultados. Nenhuma mensagem repete o valor digitado.
- **Faixa fotografada.** A faixa é a de `lab_reference_range` para as fotografias e o laboratório do conjunto (a do laboratório da clínica vence a do catálogo), ou a que o profissional escolhe (`range_choice`: outra faixa do mesmo marcador, ou `none`). Os limites, o rótulo e a fonte são copiados no resultado, e a marcação compara o valor com essa cópia, limites inclusive: abaixo `low`, acima `high`, dentro `normal`; sem valor numérico ou sem faixa aplicável, `unknown`. Uma versão nova do catálogo ou uma faixa nova do laboratório não muda resultado gravado (nem o confirmado nem o do rascunho; regravar o valor sugere a faixa de novo).
- **Confirmação.** `confirm_lab_results` (só o autor) recusa o conjunto vazio (`Conflict("empty")`), grava `confirmed`, sela o conjunto com os resultados e publica `lab_results_confirmed` com `code`, `chart`, `patient`, `status`, `supersedes` e `seal_digest`, nunca marcador, valor nem faixa. Confirmado, nem serviço (`Conflict("confirmed")`) nem modelo nem SQL o alteram.
- **Correção.** `supersede_lab_results` (alteração no arquivo) abre um rascunho novo com `supersedes` que copia a coleta, as fotografias e os resultados com as faixas fotografadas; o autor corrige e confirma. Depois disso o conjunto antigo traz `superseded_by_code` e sai da evolução do marcador; um conjunto já corrigido recusa outra correção (`Conflict("superseded")`: corrija o mais recente), e de duas correções em rascunho do mesmo conjunto só a primeira confirma.
- **Leitura.** `lab_results` dá os cabeçalhos do prontuário (código, data da coleta, situação, quantidade e o código da correção; sem valores, sem trilha); `lab_result_set` dá as fotografias, os resultados e os marcadores pendentes, e `lab_marker_history` a evolução de um marcador nos conjuntos confirmados e não corrigidos (um marcador do catálogo junta o mesmo código em todas as versões), ambos gravando `view_lab_results` na trilha. Quem não lê o arquivo (a recepção, outra organização, o profissional de outro arquivo) recebe `NotFound`.

### Exames na página do paciente (#189)

O profissional vê os exames do paciente juntos, numa aba própria da página do paciente, e a evolução de cada marcador num gráfico.

- **Aba "Exames".** Contribuição `med_records.labs` ao encaixe `med_patients.tabs` (ordem 34, logo depois de "Prontuário", com o ícone dos exames), visível só para quem lê algum arquivo clínico e o paciente (a recepção e o Financeiro não a veem, e a página responde 404 a eles). A página `patient_labs` repete o desenho da aba Prontuário (o cabeçalho único do paciente, a faixa de abas de `PatientService().page_tabs` e a escolha do arquivo) e mostra, para quem escreve no arquivo, "Pedir exames" e "Lançar resultados"; depois a tabela "Evolução dos exames" (`lab_table`, as 8 coletas mais recentes): um exame por linha, por nome, com a unidade e o link para o gráfico; uma coluna por coleta, com a data e o código do conjunto (link para ele); o valor com vírgula e, fora da faixa, a palavra "alto" ou "baixo" ao lado, em negrito e nos tokens de perigo (texto além da cor); a última coluna é a tendência entre os dois últimos valores (seta e "Subiu", "Caiu" ou "Estável"). Com mais coletas do que colunas, a página diz que o gráfico tem todas. Por fim, os pedidos e os conjuntos de resultados do prontuário (os mesmos quadros da aba Prontuário). Ler a aba grava `view_lab_results` na trilha.
- **Gráfico (`lab_marker_chart`).** Para um marcador do catálogo ou do arquivo (`/charts/<sysid>/lab-markers/<sysid>/`), pela `lab_evolution`: SVG gerado no servidor por `charts.py` (o primeiro gráfico do Core, genérico: eixo de valores com passos redondos, eixo de datas proporcional ao tempo com rótulos que não se sobrepõem, faixa e pontos) e desenhado por `templates/med_records/_line_chart.html`, sem biblioteca nem script, sem `style=` e sem cor no markup: as cores são classes de `med_records.css` com os tokens do núcleo, então o gráfico segue o modo claro e o escuro (e as cores forçadas). A faixa de referência de cada resultado é sombreada; o ponto fora dela é um quadrado (forma, cor e o título dizem). O SVG tem `role="img"`, título e descrição (quantos valores, de quando a quando, quantos fora da faixa), e cada ponto tem a data e o valor no título. Abaixo, a tabela "Valores" com os mesmos resultados (data, valor, faixa, situação e conjunto), inclusive os qualitativos, que não entram no gráfico. A leitura grava `view_lab_results` na trilha.
- **Destaque "Fora da faixa".** Contribuição `med_records.labs_out_of_range` ao encaixe `med_records.clinical_highlights` (ordem 50): "Fora da faixa: N exames — No último conjunto de resultados", com link para a aba Exames, quando o conjunto confirmado mais recente do prontuário tem resultado `low` ou `high` (`lab_latest_summary`); não nomeia exame nem valor e só aparece para quem lê o prontuário.
- **Segurança.** As duas páginas respondem `Cache-Control: no-store`; o título é "Exames" ou "Evolução do exame" com o código do paciente, sem nome, exame nem valor; as URLs levam só `sysid`.

### Trilha de leitura e anexos

- A auditoria do núcleo só cobre escrita; a leitura de conteúdo clínico (`encounter`, `encounter_history`, `document`, `lab_order`, `lab_result_set`, `lab_marker_history`, `lab_table`, `lab_evolution`, `lab_latest_summary`, `chart_summary`, `allergies`, `medications`, `attachment_url`) grava uma linha em `AccessLog` depois de autorizada, escrita pelo serviço (quem lê só precisa de leitura), com a origem da requisição (`origin`: `web`, `native_client` com o `client_id`, `api_token` ou `other`). A mesma pessoa lendo o mesmo alvo pela mesma origem em menos de 5 minutos gera uma linha só.
- Leituras de outras apps (#183): uma app que depende do prontuário e lê conteúdo clínico próprio (um add-on como o Medvita Nutri, ou a contribuição dele num encaixe do prontuário ou do paciente) grava a leitura pela mesma trilha com `record_read`, depois de autorizar a própria leitura. A linha leva `target_app` (vazio nas leituras do próprio prontuário), a tabela (`target_table`, um `table_key` da app com `TableSpec`), o `sysid`, a ação (`read`, `print` ou `export`), `via` (código interno da origem, como `slot:med_patients.header_highlights`, nunca dado pessoal), a origem da requisição e a hora, com a mesma janela de 5 minutos por pessoa, ação, alvo e origem. O serviço autoriza pela leitura do prontuário (`NotFound` sem gravar), confere `target_app` pela pilha de chamadas como os registries (outra app ou o próprio prontuário: `Forbidden("foreign_app")`) e exige a app ativa. Nenhum conteúdo clínico entra na linha. A página da trilha mostra, abaixo da ação, o rótulo da tabela e o nome da app.
- `access_log` exige a gestão de acesso do arquivo (dono ou administrador): o profissional comum não lê a trilha. A página dá o nome de quem leu pelo filtro `person` do núcleo, com os nomes da página buscados numa consulta (`IdentityService.people`); quem não é mais membro aparece como "Pessoa indisponível", sem o identificador inteiro na tela (#133). A linha não tem caminho de alteração nem de exclusão; o modelo e o guard do banco recusam mudança, inclusive a exclusão lógica (`deleted_at` e `deleted_by` são imutáveis desde #183).
- `attach_to_chart` e `attach_to_encounter` anexam (atendimento assinado: `Conflict("signed")`, anexe ao prontuário); `attachments` lista; `attachment_url` confere que o anexo é do alvo, devolve o endereço reautorizado pelo núcleo a cada download e grava a trilha. Revogada a concessão no arquivo, o endereço para de funcionar.

### Página do paciente

- Aba "Prontuário" (`med_records.chart`, ordem 30), visível só para quem lê algum arquivo clínico (`visible` da contribuição ao encaixe `med_patients.tabs`, #175): a recepção não a vê. A aba usa o cabeçalho do paciente do `med_patients` (`PatientService().header` e `med_patients/templates/med_patients/_patient_header.html`, #136), com o nome do arquivo e as ações "Retomar rascunho" e "Alergias e medicamentos".
- Painel "Alergias e medicamentos" da aba Resumo (`med_records.allergies`, ordem 20, #136, no encaixe `med_patients.summary`, #175): as alergias ativas (graves primeiro, escritas "Alergia grave") e os medicamentos em uso dos prontuários que o ator lê, por `chart_summary` (a leitura vai para a trilha); visível só para quem lê algum arquivo clínico, então a recepção não vê alergias. Sem prontuário, o painel diz que ainda não há e leva à aba.
- Aba "Exames" (`med_records.labs`, ordem 34, #189): ver [Exames na página do paciente](#exames-na-página-do-paciente-189).
- Linha do tempo: "Atendimento registrado", "Documento emitido", "Exames pedidos" (pedido emitido) e "Resultados lançados" (conjunto confirmado), sem tipo de documento, exame, valor nem conteúdo, só do que o ator lê; o link leva só o `sysid`.
- Relatório do titular: data, código e profissional de cada atendimento assinado e documento emitido legível; de cada pedido de exames emitido e conjunto de resultados confirmado, só a data, o código e a situação ("Emitido", "Confirmado", "Corrigido por R…"), sem exame nem valor (#189). O conteúdo clínico integral não entra no relatório automático: a cópia do prontuário é entregue pelo profissional, pela impressão dos registros.

### Tipos de seção e de documento

Cada seção de um atendimento é de um tipo registrado (`register_section_type`): campos estruturados validados por `validate_section` (chave desconhecida, tipo errado, valor fora da faixa, opção fora da lista e dois diagnósticos principais são recusados; decimais viram texto com ponto) e, quando o tipo aceita, texto livre de até 50.000 caracteres. A seção gravada guarda a versão do tipo; o formulário usa a maior.

| Código | Campos estruturados |
|---|---|
| `med_records.anamnesis` | queixa principal, história da doença atual, antecedentes pessoais e familiares, hábitos |
| `med_records.vitals` | pressão sistólica (30–300 mmHg) e diastólica (20–200), frequências cardíaca (20–300 bpm) e respiratória (4–80), temperatura (30–45 °C), saturação (50–100 %), peso (0,3–500 kg), altura (20–260 cm), glicemia (10–1000 mg/dL); o IMC é calculado na exibição, nunca gravado |
| `med_records.physical_exam` | só texto |
| `med_records.assessment` | diagnósticos CID-10 (código, descrição, no máximo um principal) |
| `med_records.plan` | só texto |
| `med_records.evolution` | subjetivo, objetivo, avaliação e plano |
| `med_records.free_text` | só texto |

Tipos de documento básicos (`register_document_kind`): atestado, declaração de comparecimento, receita simples (com o aviso de que não serve para medicamentos sujeitos a controle especial), pedido de exame e encaminhamento. O texto padrão aceita os marcadores `{{patient_name}}`, `{{date}}` e `{{professional_name}}`, trocados por `render_placeholders` sem motor de templates: qualquer outro texto fica literal.

### Guarda legal

O prontuário é guardado por 20 anos depois do último registro (Lei 13.787/2018, constante `RETENTION_YEARS` em `retention.py`). A guarda registrada em `med_patients` (`med_records.retention`) veta excluir ou anonimizar o paciente enquanto houver prontuário com registro nesse prazo; resta a restrição de tratamento. A guarda roda no contexto da organização de quem pediu, sem abrir outro.

### Páginas

Emitir e substituir documento, remover seção do rascunho, marcar uma alergia como resolvida, encerrar um medicamento e desativar um modelo passam por uma página de confirmação (#119); assinar e descartar o atendimento também (#117). O documento impresso tem o timbre, a linha de assinatura e carimbo, a cidade e a data, o código de verificação e o aviso do tipo (#118).

**Faixa clínica (#137).** O editor do atendimento, a página do atendimento, o editor do documento e as alergias e medicamentos abrem com a faixa `med_records/templates/med_records/_clinical_strip.html`: o paciente numa linha (nome, idade e sexo, do `PatientService().header` pelo template `med_patients/templates/med_patients/_patient_identity.html`) e as alergias ativas do prontuário com a gravidade, as graves primeiro. Com alergia, a faixa usa os tokens de perigo (`--color-danger-soft`, `--color-danger-medium`, `--color-fg-danger-strong`) e a grave é escrita "GRAVE", não só pintada; sem alergia ativa, diz "Sem alergias registradas". É uma região só, rotulada "Paciente e alergias" para o leitor de tela, sem região viva, e o nome não se repete no título da página (o `h1` do atendimento é o tipo ou "Rascunho do atendimento"). As quatro telas já exigem a leitura do prontuário: quem não lê o arquivo recebe 404 e não vê a faixa. Depois das alergias, na mesma região, vêm os destaques que outras apps contribuem no encaixe `med_records.clinical_highlights` (#176: gestação, restrição alimentar, meta energética; o próprio prontuário contribui "Fora da faixa", #189), com os indicadores do núcleo e só o `sysid` do paciente e do prontuário; cada contribuição autoriza o que mostra pelo serviço dela, e uma que falha some sem derrubar a tela. A impressão não leva a faixa nem os destaques.

**Encaixes (#176).** Além da faixa, a aba Prontuário desenha o encaixe `med_records.chart_overview` (painéis acima da lista de atendimentos), o editor do atendimento em rascunho desenha `med_records.encounter_draft_actions` na barra do cabeçalho só para o autor do rascunho ("Avaliação nutricional desta consulta"; a rota da app que contribui reautoriza), e as páginas do atendimento assinado e do documento emitido desenham `med_records.encounter_panels` e `med_records.document_panels`, por `order` (os depreciados `register_encounter_panel` e `register_document_panel` contribuem neles até a 0.5.0, #178). Nomes, tipos e sujeitos em `docs/service-api.md`.

Em `/o/<org>/apps/med_records/` (nomes `med_records:<nome>`); toda leitura e escrita passa pelo `RecordsService`. As páginas clínicas respondem `Cache-Control: no-store`; o título nunca leva o nome do paciente; o texto clínico é escapado, com as quebras de linha por CSS.

| Nome | Página |
|---|---|
| `home`, `setup` | Entrada do prontuário (#133): busca de paciente pelo `PatientService` (POST, para o termo nunca ir à URL; o resultado leva à aba "Prontuário"), "Meus rascunhos" (`my_drafts`) e os arquivos clínicos legíveis; quem não lê arquivo nenhum não vê busca nem rascunhos. Configuração inicial (administradores) |
| `patient_section` | Aba "Prontuário" do paciente: escolha do arquivo, abrir prontuário, alergias em destaque, medicamentos, atendimentos (data, tipo e queixa principal ou primeira seção, profissional e situação; 50 por página, "Atendimentos mais antigos" pelo cursor), "Retomar rascunho" quando o ator tem um rascunho naquele prontuário, documentos, pedidos de exames, resultados de exames (código, coleta, quantidade e situação), anexos, novo atendimento, novo documento, novo pedido de exames e "Lançar resultados" |
| `attend` | Entrada pela consulta, só POST (#131): abre o prontuário e retoma (ou inicia) o rascunho da consulta |
| `encounter`, `encounter_print` | Leitura do atendimento: seções, selo ("sem assinatura digital ICP-Brasil"), adendos, anexos; versão de impressão |
| `encounter_edit` | Editor do rascunho, um formulário só (#117): todas as seções (sinais vitais numa grade compacta em telas largas, #133), acrescentar seção, busca de CID-10 com "Usar" (acrescenta o código ao primeiro campo de diagnósticos), itens consumidos e salvar como modelo; abaixo dele, os anexos num `<form>` próprio (`encounter_attach`, #194). Todo botão do editor grava antes, numa transação, as seções que mudaram; se um campo é inválido, nada é gravado e a página volta com o que foi digitado e o erro no campo. Cada seção tem o próprio prefixo (`s0`, `s1`…), sem `id` repetido. Funciona sem JavaScript. Erros por campo (#157): as regras de `sections.py` (faixa, decimal com vírgula, CID-10 por linha, data) valem no formulário de cada seção (`field_errors`), e a recusa do serviço volta no campo da seção que estava gravando; o resumo do topo tem um link por campo ("Sinais vitais · Temperatura (°C): Use um valor entre 30 e 45 °C."). Nenhuma mensagem repete o valor digitado. Um campo obrigatório de seção de extensão (`SectionField.required`) tem `*` e é recusado vazio, sem o `required` do navegador, para os outros botões continuarem gravando. Item consumido e nome do modelo são formulários próprios dentro do editor, sem campo obrigatório, e voltam como foram digitados. O arquivo do anexo é obrigatório e por isso fica fora do `<form>` do editor (#194): dentro dele, o navegador o pedia antes de qualquer botão e nada era gravado. O script opcional `static/med_records/med_records.js` avisa ao sair do editor (de atendimento e de documento) com algo digitado e não salvo, e faz o Enter da busca de CID-10, do item consumido e do nome do modelo apertar o botão da própria barra; sem ele, a ajuda da busca diz que Enter salva o rascunho |
| `encounter_sign` | Confirmação da assinatura (GET: as seções que serão seladas; POST: assina com a revisão lida). "Revisar e assinar" no editor grava o que foi digitado e leva a ela |
| `encounter_attach` | Só POST, só o autor do rascunho (#194): o anexo do atendimento (PDF, JPEG ou PNG), pelo formulário próprio abaixo do editor. Não grava o que foi digitado no rascunho (a página avisa; o script avisa ao sair com algo não salvo). Sem arquivo, o editor volta com status 400, o erro no campo e o rascunho como estava gravado. O nome guardado é `anexo` com a extensão enviada (`exame` no anexo do prontuário, `chart_attach`): o nome do arquivo pode levar o do paciente, e o núcleo só aceita o arquivo com a extensão do conteúdo |
| `encounter_discard` | Confirmação do descarte do rascunho, a partir da zona de perigo do editor |
| `addendum` | Cria o rascunho de um adendo |
| `lists` | Alergias e medicamentos, com inclusão e mudança de situação. Na alergia nova, categoria e gravidade são radios num grupo com legenda, sem opção marcada e obrigatórios: quem não sabe a gravidade marca "Não informada", e "Grave" leva o texto "risco à vida" e o destaque de perigo (#155) |
| `document_edit`, `document`, `document_print`, `document_replace` | Rascunho, leitura, impressão (dados do consultório, código, resumo do selo e o aviso) e substituição do documento |
| `lab_order_new` | Só POST (#187): abre o rascunho de um pedido de exames a partir da aba Prontuário ou, com `encounter`, do botão "Pedir exames" do editor do atendimento (o atendimento fica no pedido) |
| `lab_order_edit` | Rascunho do pedido, só do autor (outro leitor vai para `lab_order`), um formulário só que funciona sem JavaScript: indicação clínica, os exames do pedido agrupados por painel com "Remover", os painéis do arquivo e do catálogo com "Acrescentar painel" e a busca de marcadores avulsos (por POST: o termo nunca vai à URL) com caixas e "Acrescentar marcadores". Todo botão grava antes a indicação; painéis e marcadores fora das regras de `register_lab_scope` não são oferecidos, e uma recusa do serviço volta na página com o motivo, sem nomear o exame |
| `lab_order_issue` | Confirmação da emissão (GET: código e quantidade de exames; POST: emite com a revisão lida); a recusa (pedido vazio, sem conselho, regra) volta na mesma página |
| `lab_order`, `lab_order_print` | Leitura do pedido (situação, exames por painel, indicação, selo, link para o documento) e impressão do documento emitido (timbre, texto, assinatura e carimbo, códigos do pedido e do documento e o resumo do selo); o rascunho não imprime. A leitura e a impressão vão para a trilha |
| `lab_results_new` | Novo conjunto de resultados (#188), só de quem escreve no arquivo: data da coleta, laboratório, pedido emitido do prontuário (`?order=<sysid>` o escolhe, como faz "Lançar resultados" na página do pedido emitido), laudo anexado ao prontuário e, sem provedor de gestação ativo e fora do sexo masculino, o trimestre da gestação. Leva ao editor |
| `lab_results_edit` | Rascunho dos resultados, só do autor (outro leitor vai para `lab_results`): a coleta com as fotografias, uma linha por marcador (os resultados, os pendentes do pedido e os encontrados pela busca, por POST: o termo nunca vai à URL) com o valor (vírgula ou ponto), o qualitativo ou observação, a faixa fotografada e a situação. Todo botão grava antes os valores, tudo ou nada: um valor recusado volta na linha dele com a mensagem do serviço e nada é gravado. Funciona sem JavaScript |
| `lab_results_confirm` | Confirmação (GET: código e quantidade de resultados; POST: confirma com a revisão lida); a recusa volta na mesma página |
| `patient_labs` | Aba "Exames" do paciente (#189): escolha do arquivo, "Pedir exames" e "Lançar resultados" para quem escreve, a tabela dos exames por data de coleta (8 coletas mais recentes, fora da faixa escrito ao lado do valor, tendência), os pedidos e os conjuntos de resultados. Sem prontuário no arquivo, leva à aba Prontuário |
| `lab_marker_chart` | Evolução de um exame no prontuário (#189): gráfico SVG gerado no servidor (faixa sombreada, pontos com data, título e descrição) e a tabela com os mesmos valores; funciona sem JavaScript |
| `lab_results`, `lab_results_supersede` | Leitura do conjunto (situação, coleta e fotografias, link para o laudo e o pedido, resultados com a faixa fotografada, rótulo, fonte e marcação, selo; a leitura vai para a trilha) e confirmação da correção, que abre o rascunho novo |
| `templates` | Modelos do arquivo e pessoais; novo modelo de documento |
| `access_log` | Trilha de leitura (dono do arquivo e administrador) |
| `screen_archives` | Entrada do cartão "Arquivos clínicos" em Configurações → Apps (#182): o núcleo exige `apps.manage` e a rota só redireciona para `setup` (só `GET`) |
| `lab_catalog` | Catálogo de exames do arquivo clínico (#186, `?archive=<sysid>` escolhe o arquivo; sem ele, o primeiro legível): faixas do laboratório, marcadores e painéis próprios, com situação; quem escreve no arquivo tem os formulários "Nova faixa do laboratório" (idades em anos inteiros, limites com vírgula ou ponto), "Novo marcador" e "Novo painel" (os marcadores na ordem da lista). Quem não lê arquivo nenhum recebe 404; o catálogo de referência não muda pela página |
| `screen_lab_catalog` | Entrada do cartão "Catálogo de exames" em Configurações → Apps (#186): como `screen_archives`, só redireciona para `lab_catalog` |

**Formulários e leitura (#162).** Alergia e medicamento têm uma seção cada na grade de 12 colunas. Os sinais vitais seguem a grade do editor: pressões e frequências numa linha (3 cada), temperatura, saturação e glicemia na seguinte (4 cada), peso e altura (6 cada), e o IMC calculado embaixo na leitura. A leitura de cada seção do atendimento repete o cartão do editor: todos os campos do tipo, na ordem e na largura da edição, com "—" no campo vazio. A lista de medicamentos mostra a observação.

### API REST

Em `/api/v1/o/<org>/apps/med_records/`, só leitura (a escrita clínica é só pelas páginas), sempre com `Cache-Control: no-store`:

| Método e caminho | O que faz | Token |
|---|---|---|
| `GET charts/?patient=` | Prontuários do paciente nos arquivos legíveis (`ChartInfo`) | `records:read` |
| `GET charts/<id>/encounters/?cursor=&page_size=` | Cabeçalhos dos atendimentos (`EncounterHeader`, sem conteúdo) | `records:read` |
| `GET encounters/<id>/` | Atendimento com as seções (`EncounterInfo`); grava a trilha | `records:read` |
| `GET documents/<id>/` | Documento com o texto (`DocumentInfo`); grava a trilha | `records:read` |

Toda rota aceita a sessão do navegador e o token de um cliente fora dele (o access token OIDC de um cliente nativo, como o Medvita Desktop, ou um token `skt_`) nos métodos da coluna "Token", com as mesmas respostas, filtros, `ETag`, `If-Match` e `Idempotency-Key` da sessão. O escopo só restringe: o serviço autoriza o papel da pessoa como para a sessão, e um token com o escopo continua sem ver o que o papel não alcança. O token amplo (`openid profile email`) leva todos os escopos; um cliente que o operador limitou (`native_client register --scope`) precisa do escopo da coluna e do escopo de tabela do contêiner que o serviço autoriza (`med_records.archive:read`). Sem o escopo, a resposta é 403 `permission_denied` ("O token não tem o escopo exigido."); método fora da coluna é 403 `token_not_allowed`. Cada operação aparece no `/api/v1/openapi.json` só para quem pode chamá-la.

Com token, só `GET`: `POST`, `PATCH`, `PUT` e `DELETE` são sempre 403 `token_not_allowed`, e não há escopo de escrita. Cada leitura de conteúdo clínico grava na trilha a origem: sessão web, cliente nativo (com o `client_id`), token de API ou outra.

## Acceptance

- A recepção não lê arquivo nem prontuário: `chart` responde `NotFound`, `charts_for_patient` é vazio e `open_chart` é recusado.
- Com dois arquivos pessoais, um profissional não lê o prontuário do outro para o mesmo paciente.
- `open_chart` repetido devolve o mesmo prontuário; a organização B não vê nada da A.
- Com registro clínico recente, anonimizar o paciente é recusado com o motivo da guarda; passados os 20 anos, é aceito.
- Assinado, o atendimento recusa seção nova, exclusão e anexo; `verify_encounter` confirma o selo e acusa conteúdo diferente do selado.
- O evento `encounter_signed` não leva conteúdo clínico.
- Com um provedor, o atendimento registra dois itens e a assinatura os sela e publica `items_consumed` com a referência, sem a descrição; sem provedor a seção não aparece; o atendimento assinado recusa item novo.
- Pelas páginas, o profissional abre o prontuário, inicia um atendimento, salva seções, assina, vê o selo, escreve um adendo, emite e imprime um atestado.
- A recepção recebe 404 em todas as páginas clínicas e não vê a aba "Prontuário".
- Texto com `<script>` digitado numa seção sai escapado na leitura e na impressão.
- O comando carrega o catálogo de exames v1; recarregar não duplica; um arquivo inválido não grava nada e o erro diz a linha; as tabelas globais recusam escrita por serviço, modelo ou SQL fora do comando.
- A faixa escolhida é a mais específica (mulher de 30 anos, homem de 70, gestante no 2º trimestre) e não há faixa para uma criança de 60 meses; a faixa ativa do laboratório da clínica vence a do catálogo.
- Marcador, faixa e painel próprios ficam no arquivo clínico: a recepção e outra organização recebem `NotFound`.
- O pedido pelo painel "Perfil lipídico" traz os seis marcadores do painel; emitido, vira um documento "Pedido de exame" com o texto canônico (o mesmo pedido dá o mesmo texto) e não muda mais por serviço, modelo ou SQL.
- Sem ficha com conselho, a emissão responde `Conflict("professional_required")`; sem exame, `Conflict("empty")`.
- Com uma regra `register_lab_scope` que só libera `glucose_fasting`, pedir `tsh` é recusado com `Forbidden("lab_scope")` no acréscimo e na emissão.
- A recepção, outra organização e o profissional de outro arquivo não leem o pedido; o rascunho de outro autor responde `Forbidden`.
- O evento `lab_order_issued` não leva indicação clínica nem marcadores.
- A ferritina de uma mulher de 30 anos abaixo de 15 ng/mL sai `low` com a faixa do catálogo copiada no resultado; uma versão nova do catálogo com outra faixa não muda o conjunto confirmado.
- Com um provedor de gestação que responde `t2`, a glicemia de jejum de 92 mg/dL usa a faixa de gestante e sai `high`; sem provedor, o trimestre informado faz o mesmo.
- Um marcador sem faixa aplicável (próprio sem faixa, criança, paciente sem data de nascimento) sai `unknown`.
- Confirmado, o conjunto não muda por serviço, modelo ou SQL; a correção é um conjunto novo com `supersedes`, e o antigo sai da evolução.
- Valor não numérico é recusado sem repetir o valor; confirmar o conjunto vazio responde `Conflict("empty")`.
- A recepção, outra organização e o profissional de outro arquivo não leem os resultados; a leitura vai para a trilha; o evento `lab_results_confirmed` não leva marcador, valor nem faixa.
- A aba "Exames" mostra os marcadores por data de coleta com a tendência e o fora da faixa escrito; a recepção e o Financeiro não a veem e recebem 404 na aba e no gráfico, assim como a organização B; com o prontuário desativado, a aba some.
- O gráfico de um marcador é SVG do servidor, sem script nem `style=`, com título, descrição, faixa sombreada, os pontos fora da faixa marcados e a tabela com os mesmos valores.
- A linha do tempo e o relatório do titular não levam exame nem valor; o título das páginas não leva nome, exame nem valor; o destaque "Fora da faixa" só aparece para quem lê o prontuário.
