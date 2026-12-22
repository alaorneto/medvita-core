# med_records: Prontuário

Regras do núcleo: `AGENTS.md` do Skeleton (link no [`AGENTS.md` da raiz](../AGENTS.md)). Regras da suíte: [`../AGENTS.md`](../AGENTS.md). Este arquivo só traz o que é próprio desta app.

## Propósito e limites

Registro clínico: prontuário do paciente por arquivo clínico, atendimentos com seções estruturadas, assinatura por selo, adendos, alergias, medicamentos em uso, CID-10, modelos, documentos simples, laudos de exame (#356), anexos e trilha de leitura.

**Não faz:** assinatura digital ICP-Brasil, receita de controlados, imagem DICOM e PACS, telemedicina.

## Tabelas

- Contêiner `Archive` (arquivo clínico da clínica ou de um profissional).
- Derivadas: `PatientChart` (do arquivo); `Encounter`, `Allergy`, `Medication`, `ClinicalDocument`, `LabOrder`, `LabResultSet`, `ExamReport` e `AccessLog` (do prontuário); `EncounterSection` (do atendimento); `LabOrderItem` (do pedido de exames); `LabResult` e `LabResultSeen` (do conjunto de resultados; a segunda diz quem viu e quando, #464); `EntryTemplate`, `ArchiveLabMarker`, `ArchiveLabRange`, `ArchiveLabPanel` e `ArchiveReportTemplate` (do arquivo).
- Globais, não expostas, escritas só por comando: `Icd10Code` (`load_icd10`); `LabExam` (`load_tuss`, exames laboratoriais da TUSS, #353); `LoincTerm` (`load_loinc`, termos de laboratório do LOINC com o nome oficial pt-BR, #377; nunca tradução própria, e código LOINC na tela só com o nome do termo); `LabMarker`, `LabReferenceRange` e `LabPanel` (`load_lab_catalog`, versões novas nunca alteram as antigas). A instalação chama esses comandos sozinha depois do `migrate` para a tabela ainda vazia (`reference_data.py`, desligável com `MED_RECORDS_REFERENCE_DATA=off`); só um comando abre o contexto de sistema que o núcleo aceita para tabela global (check E019).
- Seladas: `Encounter` (com `EncounterSection`), `ClinicalDocument`, `LabOrder` (com `LabOrderItem`, #187), `LabResultSet` (com `LabResult`, #188) e `ExamReport` (#359).
- Todo conteúdo clínico é `sensitive_fields`.

## Serviços e pontos de extensão

- Oferece `RecordsService`, os registries `register_section_type`, `register_document_kind`, `register_lab_scope` (regra de quem pede quais exames, só restringe, #187) e `register_pregnancy_status_provider` (gestação ativa para as faixas dos resultados, #188), `register_report_template` (modelos de laudo com valores tipados, #358) e os encaixes de interface de `slots.py` (faixa clínica, visão e ações do prontuário, abas e rascunhos da rotina, ações e painéis do rascunho, conferência da assinatura e painéis do atendimento, do documento e do laudo, #176, #359, #464); `register_encounter_panel` e `register_document_panel` são envelopes depreciados dos encaixes até a 0.5.0 (#178).
- Publica `encounter_signed`, `document_issued`, `lab_order_issued`, `lab_results_confirmed` e `report_issued` (#359), com o `seal_digest`.
- Consome `PatientService`, `SchedulingService` e os serviços de selo, arquivos e eventos do núcleo.
- Contribui para outras apps em `registration.py` e `integration.py`: guarda de retenção, passo de configuração, ação "Atender" nas consultas, aba "Prontuário" (só para quem lê um arquivo; os exames são vistas dentro dela), o destaque "Fora da faixa" na faixa clínica, linha do tempo e relatório do titular.
- Superfícies: páginas em `views.py` (todas `never_cache`) e API REST só de leitura em `api.py`; nenhuma consulta modelo.
- Busca global (`search.py`, #315, #392, #394): `med_records.charts` ("Prontuários", conceito `med_records.chart`) acha o paciente pelo `PatientService.lookup` e mostra só os que têm prontuário num arquivo que o ator lê clinicamente (`charted_patients`, #218), com `ref` (do paciente) e `concept`; `resolve_charts` resolve acessos recentes gravados em `patient_section` (`GET` com prontuário aberto) via `charted_patients` e `PatientService.summaries` (omitindo anonimizados). Os sinais `med_records.own_encounter` e `med_records.own_chart_encounter` (`RecordsService.own_open_encounters`, até 20 pacientes com `request_memo`) marcam "Pronto para assinar" (`brand`, 85) e "Seu atendimento em rascunho" (`neutral`, 75) nos grupos Pacientes e Prontuários, **só** para atendimentos do próprio ator em arquivos lidos clinicamente. Nada de conteúdo clínico na busca nem nas pílulas, e nem aparecer no resultado, nem resolver recente, nem o sinal gravam na trilha (`AccessLog`): abrir a página grava. Recepção, Financeiro e Administrador da clínica nunca recebem o grupo, recentes nem pílulas do prontuário.
- As referências dos registros selados (prontuário, paciente, autor, consulta, adendo) ficam fora de `seal_fields`, porque já são imutáveis; o resumo as cobre pelo `extra` (`seal_extra`, `document_extra`). Não acrescente uma coluna a `seal_fields` e a `immutable_fields` ao mesmo tempo.

## Invariantes do domínio

1. Atendimento, documento ou laudo assinado não muda nem é excluído; correção é adendo, substituição ou retificação.
2. Rascunho só é alterado e descartado pelo autor.
3. Conteúdo clínico nunca aparece em auditoria, evento, notificação, log, linha do tempo ou erro.
4. Toda leitura de conteúdo clínico grava a trilha de leitura.
5. Nada é apagado antes de 20 anos do último registro do prontuário.
6. Título de página, URL, mensagem e nome de arquivo nunca levam o nome do paciente nem conteúdo clínico; o texto clínico é mostrado escapado, nunca com `|safe`.

## Testes e especificação

- Testes: `python -m pytest med_records/tests -q -n auto` a partir da raiz, com o ambiente de `docs/development.md`.
- Especificação: `docs/spec.md`, decisões em `docs/adr.md` e contrato do serviço em `docs/service-api.md`, todos neste pacote.
