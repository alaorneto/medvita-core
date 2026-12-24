# API de serviços: Prontuário

Referência de `RecordsService` (`applications.med_records.service_api`). O contrato geral está na [API de serviços do núcleo](https://github.com/alaorneto/skeleton/blob/v0.44.0/docs/service-api.md).

## Visão geral

`RecordsService` dá às outras apps e às superfícies desta app os arquivos clínicos, os prontuários e, nas versões seguintes, os atendimentos e documentos, com a autorização do ator do contexto. Todos os métodos exigem a app ativa (`Unavailable`), contexto de organização e `actor` igual ao do contexto. Comandos rodam num savepoint da transação do chamador. Registro inexistente, de outra organização ou ilegível respondem o mesmo `NotFound`.

## Dependência

`app_id`: `io.medvita.records`. Faixa no manifesto do consumidor: a versão corrente da suíte, `>=0.1.0,<0.2.0` na primeira linha. Importe só o módulo `service_api` desta app.

<!-- BEGIN GENERATED: tools/service_reference.py -->

## Serviços

### `RecordsService`

#### `access_log(*, actor, chart_id, cursor=None, page_size=50, person_id=None, since=None) -> Page[AccessLogEntry]`

Who read clinical content of the chart, newest first.

- **Autorização:** dono do arquivo (o profissional de um arquivo pessoal) ou quem gere o acesso dele (administrador); quem só lê ou escreve o prontuário não lê a trilha, nem a dos pacientes que atendeu (ADR-007, #202).
- **Erros:** NotFound para prontuário ilegível; Forbidden sem gestão de acesso.
- **Efeitos:** nenhum.

#### `access_log_people(*, actor, chart_id) -> tuple[UUID, ...]`

The people with at least one line in the chart's read trail (#464), the last to read first.

- **Autorização:** a de ``access_log``.
- **Erros:** NotFound para prontuário ilegível; Forbidden sem gestão de acesso.
- **Efeitos:** nenhum.

#### `add_addendum(*, actor, encounter_id, text, idempotency_key) -> EncounterInfo`

Start a draft addendum (free text) to a signed encounter; it is signed by ``sign_encounter``.

- **Autorização:** alteração no arquivo do atendimento.
- **Erros:** NotFound; Forbidden; Conflict("not_signed") para atendimento não assinado ou que já é um adendo; InvalidInput para texto vazio ou longo demais.
- **Efeitos:** cria o rascunho do adendo com uma seção de texto livre.

#### `add_allergy(*, actor, chart_id, substance, category='other', reaction='', severity='unknown', noted_on=None, idempotency_key) -> AllergyInfo`

Record an allergy on the chart.

- **Autorização:** alteração no arquivo do prontuário.
- **Erros:** NotFound; Forbidden; InvalidInput com o nome do campo.
- **Efeitos:** grava a alergia (substância e reação são dado de saúde) e o último registro do prontuário. A mesma chave devolve a já gravada.

#### `add_consumption(*, actor, encounter_id, item, expected_revision) -> EncounterInfo`

Record an item consumed in the actor's draft: one an active provider offers the actor.

- **Autorização:** alteração no arquivo; só o autor do rascunho; o provedor oferece o item ao ator.
- **Erros:** NotFound; Forbidden para quem não é o autor; InvalidInput para provedor ou item não oferecido, quantidade fora de 0 a 99999 com até três casas ou lote acima de 40 caracteres; Conflict("signed") ou Conflict("stale_revision").
- **Efeitos:** grava o item e sobe a revisão do atendimento.

#### `add_lab_order_items(*, actor, order_id, panel_code=None, marker_refs=(), exam_codes=(), expected_revision) -> LabOrderInfo`

Add to the actor's lab order draft the markers of a panel, loose markers, TUSS exams, or any of them.

- **Autorização:** alteração no arquivo; só o autor do rascunho; as regras de escopo do pedido.
- **Erros:** NotFound; Forbidden para quem não é o autor; Forbidden("lab_scope") para painel ou marcador fora do escopo (nada é gravado); InvalidInput sem painel, marcador nem exame, para painel desconhecido ou sem marcador disponível, marcador desconhecido, malformado ou desativado, exame da TUSS desconhecido e mais de 100 exames no pedido; Conflict("issued") ou Conflict("stale_revision"). Um exame da TUSS (``exam_codes``, desde 0.13.0, #353) entra com a referência ``t:<código>``, o código como ``marker_code`` e o termo seguido de "(TUSS <código>)" como nome; o escopo o confere pelo código TUSS. Resultado não é lançado por exame da TUSS: segue por marcador.
- **Efeitos:** grava os itens novos no fim do pedido e sobe a revisão do pedido.

#### `add_medication(*, actor, chart_id, name, dose='', route='', frequency='', started_on=None, note='', idempotency_key) -> MedicationInfo`

Record a medication in use on the chart.

- **Autorização:** alteração no arquivo do prontuário.
- **Erros:** NotFound; Forbidden; InvalidInput com o nome do campo.
- **Efeitos:** grava o medicamento (dado de saúde) e o último registro do prontuário. A mesma chave devolve o já gravado.

#### `add_report_template(*, actor, archive_id, name, sections, exam_codes=(), phrases=(), idempotency_key) -> ReportTemplateInfo`

Add a report template to the archive (#358): technique, findings and conclusion with their default text.

- **Autorização:** alteração no arquivo e ser o dono dele ou gerir o acesso dele (quem administra o prontuário); os outros recebem Forbidden.
- **Erros:** NotFound; Forbidden; InvalidInput para nome, texto, código TUSS desconhecido ou frase inválida.
- **Efeitos:** cria a versão 1 do modelo. A mesma chave devolve o mesmo modelo.

#### `allergies(*, actor, chart_id) -> tuple[AllergyInfo, ...]`

The allergies of the chart, active first, severe before the others.

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound para prontuário ilegível.
- **Efeitos:** registra a leitura na trilha do prontuário.

#### `appointment_drafts(*, actor, appointment_id) -> AppointmentDrafts`

How many drafts the appointment has, and the actor's own, for the agenda's screens (#199).

- **Autorização:** leitura da consulta (pela agenda).
- **Erros:** NotFound para consulta inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `archives(*, actor) -> tuple[ArchiveInfo, ...]`

The clinical archives the actor reads, the default first.

- **Autorização:** leitura clínica de cada arquivo (#218): concessão à pessoa, a um grupo ou a um papel dela, ou ser dono de um arquivo pessoal. O papel de administrador da organização e ser dono do arquivo da clínica não abrem o conteúdo clínico.
- **Erros:** nenhum além do contrato.
- **Efeitos:** nenhum.

#### `attach_to_chart(*, actor, chart_id, filename, stream, content_type=None) -> AttachmentInfo`

Attach an exam or external document (PDF, JPEG, PNG, up to 20 MB) to the chart.

- **Autorização:** alteração no arquivo do prontuário.
- **Erros:** NotFound; Forbidden; InvalidInput para tipo ou tamanho recusados.
- **Efeitos:** grava o anexo no armazenamento privado do núcleo e o último registro do prontuário.

#### `attach_to_encounter(*, actor, encounter_id, filename, stream, content_type=None) -> AttachmentInfo`

Attach a file to a draft encounter; the seal covers it once signed.

- **Autorização:** alteração no arquivo do atendimento.
- **Erros:** NotFound; Forbidden; Conflict("signed") para atendimento assinado (anexe ao prontuário); InvalidInput para tipo ou tamanho recusados.
- **Efeitos:** grava o anexo.

#### `attachment_url(*, actor, attachment_id, chart_id=None, encounter_id=None) -> str`

The authorized download address of an attachment of the chart or encounter; recorded in the trail.

- **Autorização:** leitura do arquivo (o download é reautorizado pelo núcleo a cada requisição).
- **Erros:** NotFound para anexo de outro registro, ilegível ou indisponível; InvalidInput sem alvo.
- **Efeitos:** registra o download na trilha do prontuário.

#### `attachments(*, actor, chart_id=None, encounter_id=None) -> tuple[AttachmentInfo, ...]`

The attachments of a chart or of an encounter (exactly one of the two).

- **Autorização:** leitura do arquivo.
- **Erros:** NotFound; InvalidInput sem alvo ou com os dois.
- **Efeitos:** nenhum.

#### `chart(*, actor, chart_id) -> ChartInfo`

One chart, without clinical content.

- **Autorização:** leitura do arquivo.
- **Erros:** NotFound para prontuário inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `chart_summary(*, actor, chart_id) -> ChartSummary`

Active allergies (severe first), medications in use and the five latest encounter headers.

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound para prontuário ilegível.
- **Efeitos:** registra a leitura na trilha do prontuário.

#### `charted_patients(*, actor, patient_ids) -> tuple[UUID, ...]`

Which of up to 200 patients have a chart in an archive the actor reads clinically (#315).

- **Autorização:** leitura clínica de cada arquivo (#218); o paciente não é conferido.
- **Erros:** InvalidInput para mais de 200 identificadores ou identificador inválido.
- **Efeitos:** nenhum.

#### `charts_for_patient(*, actor, patient_id) -> tuple[ChartInfo, ...]`

The charts of a patient in the archives the actor reads.

- **Autorização:** leitura de cada arquivo; o paciente não é conferido (sem arquivo legível, vazio).
- **Erros:** InvalidInput para identificador inválido.
- **Efeitos:** nenhum. Lido uma vez por requisição (#364): a aba e as contribuições das apps perguntam de novo.

#### `confirm_lab_results(*, actor, result_set_id, expected_revision) -> LabResultSetInfo`

Confirm the actor's draft: the set is sealed with its results and the ranges photographed in them.

- **Autorização:** alteração no arquivo; só o autor do rascunho.
- **Erros:** NotFound; Forbidden para quem não é o autor; Conflict("empty") sem resultado; Conflict("superseded") para a correção de um conjunto que outra correção confirmada já substituiu; Conflict("confirmed") ou Conflict("stale_revision").
- **Efeitos:** grava ``confirmed`` e a hora, sela o conjunto com os resultados e publica ``lab_results_confirmed`` com ``code``, ``chart``, ``patient``, ``status``, ``supersedes`` e ``seal_digest`` (nunca marcador, valor nem faixa). Com pedido de outra pessoa, avisa quem pediu (``med_records.lab_results_ready``, #464) só com o código do conjunto.

#### `consumable_items(*, actor, encounter_id) -> tuple[ConsumableOption, ...]`

The items the providers of active apps offer the actor to record in the encounter.

- **Autorização:** leitura do arquivo do atendimento; cada provedor autoriza o que oferece.
- **Erros:** NotFound para atendimento inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `consumption_notice(*, actor, consumption_id) -> ConsumptionNotice`

For the consumer of ``items_consumed`` of an app (#433): the encounter, the professional and the time.

- **Autorização:** só em ``system_context`` (``actor=None``), com o item na organização do contexto.
- **Erros:** Forbidden com um ator; NotFound para item inexistente ou de outra organização.
- **Efeitos:** nenhum.

#### `create_archive(*, actor, name, kind='shared', owner_user_id=None, writer_group_ids=(), writer_user_ids=(), idempotency_key) -> ArchiveInfo`

Create one more clinical archive, written by the groups and people informed.

- **Autorização:** a capacidade ``access.manage`` e ``create`` em med_records.archive.
- **Erros:** Forbidden; InvalidInput para nome ou tipo inválidos, dono que não é membro ativo ou listas longas demais.
- **Efeitos:** cria o arquivo privado (dono ``owner_user_id`` ou o ator) e concede leitura e alteração aos grupos e pessoas. A mesma chave devolve o já criado.

#### `create_lab_marker(*, actor, archive_id, code, name, unit, category='other', decimals=0, loinc='', idempotency_key) -> LabMarkerInfo`

Create a marker of the archive's own catalog (one the reference catalog does not have).

- **Autorização:** alteração no arquivo.
- **Erros:** NotFound para arquivo ilegível; Forbidden sem alteração; InvalidInput para código, nome, unidade, categoria, casas decimais ou LOINC inválidos, e para código já usado no arquivo ou no catálogo de referência.
- **Efeitos:** grava o marcador ativo. A mesma chave devolve o já criado.

#### `create_lab_panel(*, actor, archive_id, code, name, marker_refs, personal=False, idempotency_key) -> LabPanelInfo`

Create a panel of the archive's own catalog, shared in the archive or personal, with ordered markers.

- **Autorização:** alteração no arquivo; os marcadores são do catálogo ou do mesmo arquivo.
- **Erros:** NotFound para arquivo ilegível; Forbidden sem alteração; InvalidInput para código ou nome inválidos, código repetido entre os painéis que o ator vê no arquivo, nenhum ou mais de 60 marcadores, marcador desconhecido, desativado ou repetido.
- **Efeitos:** grava o painel ativo; pessoal, só o autor o vê e altera. A mesma chave devolve o já criado.

#### `create_lab_range(*, actor, archive_id, marker_ref, lab_name, sex='any', age_min_months=None, age_max_months=None, pregnancy='any', low=None, high=None, label='', idempotency_key) -> LabRangeInfo`

Record a reference range of the clinic's laboratory for a catalog or own marker; active, it wins over the catalog's.

- **Autorização:** alteração no arquivo; um marcador próprio só do mesmo arquivo.
- **Erros:** NotFound para arquivo ou marcador ilegíveis; Forbidden sem alteração; InvalidInput para laboratório vazio, sexo, gestação, idades, limites ou rótulo inválidos, nenhum limite, limite inferior acima do superior, gestação no sexo masculino e faixa ativa repetida do mesmo laboratório para o mesmo público.
- **Efeitos:** grava a faixa ativa. A mesma chave devolve a já criada.

#### `create_template(*, actor, name, kind, archive_id=None, specialty='', sections=(), document_kind='', body='', personal=False, idempotency_key) -> TemplateInfo`

Create a template of encounter sections or of a document, shared in the archive or personal.

- **Autorização:** alteração no arquivo (o padrão que o ator altera, sem ``archive_id``).
- **Erros:** NotFound; Forbidden; InvalidInput para nome, tipo, seções ou tipo de documento inválidos.
- **Efeitos:** grava o modelo; pessoal, só o autor o vê e altera. A mesma chave devolve o já criado.

#### `deactivate_report_template(*, actor, template_id, expected_revision) -> ReportTemplateInfo`

Deactivate a clinic's report template (#358): it leaves the editor; the reports keep it.

- **Autorização:** como ``add_report_template``, no arquivo do modelo.
- **Erros:** NotFound; Forbidden; Conflict("not_current"); Conflict("stale_revision").
- **Efeitos:** grava ``is_active`` falso na versão atual.

#### `discard_draft(*, actor, encounter_id, expected_revision) -> None`

Discard the actor's draft encounter with its sections.

- **Autorização:** alteração no arquivo; só o autor do rascunho.
- **Erros:** NotFound; Forbidden; Conflict("signed") para atendimento assinado; Conflict("stale_revision").
- **Efeitos:** exclusão lógica das seções e do atendimento.

#### `discard_lab_order(*, actor, order_id, expected_revision) -> LabOrderInfo`

Discard the actor's lab order draft (#201): it leaves the lists and is never deleted.

- **Autorização:** alteração no arquivo; só o autor do rascunho.
- **Erros:** NotFound; Forbidden para quem não é o autor; Conflict("issued") para pedido emitido; Conflict("discarded") para pedido já descartado; Conflict("stale_revision").
- **Efeitos:** grava a situação; nenhum evento.

#### `discard_report(*, actor, report_id, expected_revision) -> ReportHeader`

Give up the actor's draft report (#360): it keeps its code, out of the lists and the queue.

- **Autorização:** alteração no arquivo; só o autor do rascunho.
- **Erros:** NotFound; Forbidden; Conflict("issued"), Conflict("discarded") ou Conflict("stale_revision").
- **Efeitos:** grava a situação ``discarded``; o pedido de onde ele saiu volta à fila.

#### `document(*, actor, document_id, printing=False) -> DocumentInfo`

One document with its text; the read (or the print, with ``printing``) is recorded in the trail.

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound para documento inexistente, de outra organização ou ilegível.
- **Efeitos:** registra a leitura ou a impressão na trilha do prontuário.

#### `document_allergy_alerts(*, actor, document_id) -> tuple[AllergyInfo, ...]`

The active allergies of the patient whose substance the actor's draft document cites (#198).

- **Autorização:** alteração no arquivo; só o autor do rascunho.
- **Erros:** NotFound; Forbidden para quem não é o autor; Conflict("issued") para documento emitido.
- **Efeitos:** nenhum.

#### `document_header(*, actor, document_id) -> DocumentHeader`

The header of one document, without its text, as ``documents`` gives it (#477).

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound para documento inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum (sem o texto, nada fica na trilha).

#### `document_panels(*, actor, document_id) -> tuple[PanelInfo, ...]`

The panels other apps add to an issued document, in order; only active apps.

- **Autorização:** leitura do arquivo do prontuário; cada painel lê o que mostra pelo serviço da app dele.
- **Erros:** NotFound para documento inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum (a leitura do documento fica na trilha pela página que o abre).

#### `document_pdf_url(*, actor, document_id, pdf_id) -> str`

The authorized download address of an available PDF of the document (#402); recorded in the trail.

- **Autorização:** leitura do arquivo do prontuário (o download é reautorizado pelo núcleo a cada pedido).
- **Erros:** NotFound para PDF de outro documento, ilegível ou ainda não disponível.
- **Efeitos:** registra a impressão na trilha do prontuário.

#### `document_pdfs(*, actor, document_id) -> tuple[PdfInfo, ...]`

The PDFs of a document (#402), newest first (up to 20); a draft has none.

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound para documento inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `documents(*, actor, chart_id) -> tuple[DocumentHeader, ...]`

Headers of the chart's documents, newest first, without their text.

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound para prontuário ilegível.
- **Efeitos:** nenhum.

#### `draft_document(*, actor, chart_id, kind, title='', body=None, encounter_id=None, template_id=None, idempotency_key) -> DocumentInfo`

Start a draft document written by the actor, from the kind's default text or a template.

- **Autorização:** alteração no arquivo do prontuário.
- **Erros:** NotFound; Forbidden; InvalidInput para tipo desconhecido, modelo de outro tipo, atendimento de outro prontuário ou texto longo demais.
- **Efeitos:** cria o rascunho com o código da sequência e atualiza o último registro do prontuário. A mesma chave devolve o mesmo rascunho.

#### `draft_lab_order(*, actor, chart_id, clinical_indication='', encounter_id=None, idempotency_key) -> LabOrderInfo`

Start a lab order draft written by the actor, from the chart or from one of its encounters.

- **Autorização:** alteração no arquivo do prontuário; com ``encounter_id``, leitura do atendimento.
- **Erros:** NotFound para prontuário ou atendimento ilegíveis; Forbidden sem alteração no arquivo; InvalidInput para indicação clínica acima de 2.000 caracteres ou atendimento de outro prontuário.
- **Efeitos:** cria o rascunho com o código da sequência ``med_records.lab_order`` e atualiza o último registro do prontuário. A mesma chave devolve o mesmo rascunho.

#### `draft_lab_results(*, actor, chart_id, collected_on, lab_name='', order_id=None, attachment_id=None, pregnancy=None, idempotency_key) -> LabResultSetInfo`

Start a draft of lab results of one collection, written by the actor, loose or from an issued lab order.

- **Autorização:** alteração no arquivo do prontuário; leitura do cadastro do paciente; o anexo é do prontuário.
- **Erros:** NotFound para prontuário ou paciente ilegíveis; Forbidden sem alteração no arquivo; InvalidInput para data de coleta ausente, futura ou antes do nascimento, laboratório acima de 120 caracteres, gestação fora das opções (ou um trimestre no sexo masculino), pedido desconhecido, de outro prontuário ou em rascunho e anexo que não é do prontuário.
- **Efeitos:** cria o rascunho com o código da sequência ``med_records.lab_results`` e atualiza o último registro do prontuário. A mesma chave devolve o mesmo rascunho.

#### `draft_report(*, actor, chart_id, template_ref, order_id=None, encounter_id=None, idempotency_key) -> ReportInfo`

Start the actor's draft of an exam report (#359), from a template and an issued order or an encounter.

- **Autorização:** alteração no arquivo do prontuário.
- **Erros:** NotFound; Forbidden; InvalidInput para modelo desconhecido ou desativado, pedido em rascunho ou de outro prontuário, atendimento de outro prontuário ou modelo que não lauda exame do pedido.
- **Efeitos:** cria o rascunho com o código da sequência (``L`` e 8 dígitos). A mesma chave devolve o mesmo rascunho.

#### `encounter(*, actor, encounter_id) -> EncounterInfo`

One encounter with its sections and signed addenda; the read is recorded in the trail.

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound para atendimento inexistente, de outra organização ou ilegível.
- **Efeitos:** registra a leitura na trilha do prontuário.

#### `encounter_history(*, actor, chart_id, cursor=None, page_size=50) -> Page[EncounterLine]`

The chart's encounters, newest first, each with its section types and chief complaint.

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound para prontuário ilegível; InvalidInput para cursor ou tamanho inválidos.
- **Efeitos:** registra a leitura do prontuário na trilha (a queixa principal é conteúdo clínico).

#### `encounter_panels(*, actor, encounter_id) -> tuple[PanelInfo, ...]`

The panels other apps add to a signed encounter, in order; only active apps.

- **Autorização:** leitura do arquivo do prontuário; cada painel lê o que mostra pelo serviço da app dele.
- **Erros:** NotFound para atendimento inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum (a leitura do atendimento fica na trilha pela página que o abre).

#### `encounter_pdf_url(*, actor, encounter_id, pdf_id) -> str`

The authorized download address of an available PDF of the encounter (#402); recorded in the trail.

- **Autorização:** leitura do arquivo do prontuário (o download é reautorizado pelo núcleo a cada pedido).
- **Erros:** NotFound para PDF de outro atendimento, ilegível ou ainda não disponível.
- **Efeitos:** registra a impressão na trilha do prontuário.

#### `encounter_pdfs(*, actor, encounter_id) -> tuple[PdfInfo, ...]`

The PDFs of an encounter (#402), newest first (up to 20); a draft has none.

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound para atendimento inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `encounter_timeline(*, actor, chart_id, cursor=None, page_size=20) -> Page[EncounterInfo]`

The chart's encounters with their sections, newest first, a page at a time (#354).

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound para prontuário ilegível; InvalidInput para cursor inválido ou tamanho fora de 1 a 20.
- **Efeitos:** registra na trilha a leitura do prontuário e a de cada atendimento da página, como a página do atendimento.

#### `encounters(*, actor, chart_id, cursor=None, page_size=50) -> Page[EncounterHeader]`

Headers of the chart's encounters, newest first, without clinical content.

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound para prontuário ilegível; InvalidInput para cursor ou tamanho inválidos.
- **Efeitos:** nenhum.

#### `icd10_codes(*, actor, codes) -> tuple[Icd10Info, ...]`

The ICD-10 rows of exactly these codes, in the order asked; a code not in the catalog is left out.

- **Autorização:** qualquer ator da organização com a app ativa (o catálogo é público e global).
- **Erros:** InvalidInput para mais de 50 códigos.
- **Efeitos:** nenhum.

#### `icd10_loaded(*, actor) -> bool`

Whether the ICD-10 catalog is loaded: without it, a diagnosis is typed as code and description (#378).

- **Autorização:** qualquer ator da organização com a app ativa (o catálogo é público e global).
- **Erros:** nenhum.
- **Efeitos:** nenhum.

#### `issue_document(*, actor, document_id, expected_revision, confirmed_allergy_ids=()) -> DocumentInfo`

Issue the actor's draft document: photograph the author, seal it and publish ``document_issued``.

- **Autorização:** alteração no arquivo; só o autor do rascunho.
- **Erros:** NotFound; Forbidden; Conflict("empty") sem texto; Conflict("allergy") quando o título ou o texto cita a substância de uma alergia ativa do paciente (palavra inteira, sem acento nem caixa, #198) que não está em ``confirmed_allergy_ids``: o detalhe leva só os ``sysid`` das alergias, nunca a substância; Conflict("professional_required") sem ficha de profissional com conselho; Conflict("issued") ou Conflict("stale_revision"); Conflict("app_inactive") para um tipo com editor próprio cuja app está desativada (#477); InvalidInput para ``confirmed_allergy_ids`` que não são identificadores.
- **Efeitos:** grava data de emissão, nome, conselho e as alergias citadas que o autor confirmou, sela e publica o evento (sem título, texto nem alergia).

#### `issue_document_pdf(*, actor, document_id, idempotency_key) -> PdfInfo`

Queue the PDF of an issued document (#402), rendered by the core's job.

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound; Conflict("not_issued") para rascunho.
- **Efeitos:** registra a impressão na trilha, grava o documento pendente do núcleo e publica ``med_records.document_pdf_requested`` (código, prontuário e paciente). A mesma chave devolve o mesmo documento, sem publicar de novo.

#### `issue_encounter_pdf(*, actor, encounter_id, idempotency_key) -> PdfInfo`

Queue the PDF of a signed encounter (#402), rendered by the core's job.

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound; Conflict("not_signed") para rascunho.
- **Efeitos:** registra a impressão na trilha e grava o documento pendente do núcleo. A mesma chave devolve o mesmo documento.

#### `issue_lab_order(*, actor, order_id, expected_revision) -> LabOrderInfo`

Issue the actor's lab order: the canonical text becomes an exam request document, issued and sealed.

- **Autorização:** alteração no arquivo; só o autor do rascunho; as regras de escopo do pedido.
- **Erros:** NotFound; Forbidden para quem não é o autor; Forbidden("lab_scope") para item fora do escopo; Conflict("empty") sem exame; Conflict("professional_required") sem ficha de profissional com conselho; Conflict("issued") ou Conflict("stale_revision").
- **Efeitos:** cria e emite o documento (publica ``document_issued``), grava a emissão no pedido, sela o pedido com os itens e publica ``lab_order_issued`` (sem indicação nem marcadores).

#### `issue_report(*, actor, report_id, expected_revision) -> ReportInfo`

Issue the actor's draft report (#359): photograph the executor, seal it and publish ``report_issued``.

- **Autorização:** alteração no arquivo; só o autor do rascunho.
- **Erros:** NotFound; Forbidden; Conflict("empty") com seção obrigatória vazia (a conclusão); Conflict("professional_required") sem ficha de profissional com conselho; Conflict("replaced") quando o laudo que ele retifica já foi retificado por outro; Conflict("issued"), Conflict("discarded") ou Conflict("stale_revision").
- **Efeitos:** grava data de emissão, nome e conselho, sela (o resumo cobre as referências, o modelo, as seções, os valores e as imagens) e publica ``med_records.report_issued`` com código, prontuário, paciente, situação, o laudo substituído e o ``seal_digest``, nunca o texto.

#### `issue_report_pdf(*, actor, report_id, idempotency_key) -> ReportPdfInfo`

Queue the PDF of an issued report for the patient (#362), rendered by the core's job.

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound; Conflict("not_issued") para rascunho.
- **Efeitos:** registra a impressão na trilha e grava o documento pendente do núcleo. A mesma chave devolve o mesmo documento.

#### `lab_evolution(*, actor, chart_id, marker_ref) -> LabEvolution`

The history of one marker (``lab_marker_history``) with its code, name and unit, for the chart page (#189).

- **Autorização:** leitura do arquivo do prontuário; um marcador próprio só do mesmo arquivo.
- **Erros:** NotFound para prontuário ou marcador ilegíveis; InvalidInput para referência malformada.
- **Efeitos:** registra a leitura na trilha do prontuário (``view_lab_results``, alvo o prontuário).

#### `lab_latest_summary(*, actor, chart_id) -> LabSetSummary | None`

How many markers have their newest value out of range (#189, #197), without naming any.

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound para prontuário ilegível.
- **Efeitos:** registra a leitura na trilha do prontuário (``view_lab_results``, alvo o prontuário).

#### `lab_marker_history(*, actor, chart_id, marker_ref) -> tuple[LabPoint, ...]`

The results of one marker in the chart's confirmed sets, oldest collection first.

- **Autorização:** leitura do arquivo do prontuário; um marcador próprio só do mesmo arquivo.
- **Erros:** NotFound para prontuário ou marcador ilegíveis; InvalidInput para referência malformada.
- **Efeitos:** registra a leitura na trilha do prontuário (``view_lab_results``, alvo o prontuário).

#### `lab_markers(*, actor, archive_id, query='', category=None, own_only=False, include_inactive=False) -> tuple[LabMarkerInfo, ...]`

Lab markers usable in the archive: the reference catalog's (current version) and the archive's own.

- **Autorização:** leitura do arquivo.
- **Erros:** NotFound para arquivo ilegível; InvalidInput para busca acima de 100 caracteres ou categoria desconhecida.
- **Efeitos:** nenhum.

#### `lab_order(*, actor, order_id, printing=False) -> LabOrderInfo`

One lab order with its indication, items and, once issued, the document's text.

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound para pedido inexistente, de outra organização ou ilegível.
- **Efeitos:** registra a leitura ou a impressão na trilha do prontuário.

#### `lab_order_results(*, actor, order_id) -> tuple[LabOrderResult, ...]`

Which exams of a lab order already have a result, and in which set (#464).

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound para pedido inexistente, de outra organização ou ilegível.
- **Efeitos:** registra a leitura de cada conjunto na trilha do prontuário (``view_lab_results``).

#### `lab_orders(*, actor, chart_id) -> tuple[LabOrderHeader, ...]`

Headers of the chart's lab orders, newest first, without indication nor items.

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound para prontuário ilegível.
- **Efeitos:** nenhum.

#### `lab_panels(*, actor, archive_id, own_only=False, include_inactive=False) -> tuple[LabPanelInfo, ...]`

Lab panels usable in the archive: the catalog's (current version), the shared own ones and the actor's personal ones.

- **Autorização:** leitura do arquivo; painéis pessoais de outra pessoa nunca aparecem.
- **Erros:** NotFound para arquivo ilegível.
- **Efeitos:** nenhum.

#### `lab_previous_results(*, actor, result_set_id) -> tuple[tuple[str, LabPoint], ...]`

The result each exam of the set had in the collection before it (#464), as ``(marker_ref, point)``.

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound para conjunto inexistente, de outra organização ou ilegível.
- **Efeitos:** registra a leitura na trilha do prontuário (``view_lab_results``, alvo o prontuário).

#### `lab_ranges(*, actor, archive_id, marker_ref=None, own_only=False, include_inactive=False) -> tuple[LabRangeInfo, ...]`

Reference ranges of the archive's laboratory first, then the catalog's, of one marker or of all.

- **Autorização:** leitura do arquivo; um marcador próprio só do mesmo arquivo.
- **Erros:** NotFound para arquivo ou marcador ilegíveis; InvalidInput para referência malformada.
- **Efeitos:** nenhum.

#### `lab_reference_range(*, actor, archive_id, marker_ref, sex, age_months, pregnancy='none', lab_name='') -> LabRangeInfo | None`

The reference range of the marker for one person: the most specific that applies, or None.

- **Autorização:** leitura do arquivo; um marcador próprio só do mesmo arquivo.
- **Erros:** NotFound para arquivo ou marcador ilegíveis; InvalidInput para referência malformada, sexo fora de female, male, intersex e unknown, idade fora de 0 a 1800 meses, gestação fora de none, t1, t2 e t3 (ou de um trimestre no sexo masculino) e laboratório acima de 120 caracteres.
- **Efeitos:** nenhum.

#### `lab_result_set(*, actor, result_set_id) -> LabResultSetInfo`

One lab result set with its photographs, results and, in a draft from an order, the pending markers.

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound para conjunto inexistente, de outra organização ou ilegível.
- **Efeitos:** registra a leitura na trilha do prontuário (``view_lab_results``).

#### `lab_results(*, actor, chart_id) -> tuple[LabResultSetHeader, ...]`

Headers of the chart's lab result sets, newest collection first, without results nor photographs.

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound para prontuário ilegível.
- **Efeitos:** nenhum.

#### `lab_table(*, actor, chart_id, columns=8) -> LabTable`

The chart's results as markers by collection, for the "Exames" tab (#189).

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound para prontuário ilegível; InvalidInput para ``columns`` fora de 1 a 24.
- **Efeitos:** registra a leitura na trilha do prontuário (``view_lab_results``, alvo o prontuário).

#### `loinc_terms(*, actor, codes) -> tuple[LoincTermInfo, ...]`

The LOINC terms of the given codes, in code order; a code the loaded table lacks is left out.

- **Autorização:** qualquer ator da organização com a app ativa (a tabela é pública e global).
- **Erros:** InvalidInput para mais de 200 códigos ou código que não é texto.
- **Efeitos:** nenhum.

#### `managed_archives(*, actor) -> tuple[ArchiveInfo, ...]`

Every clinical archive of the organization, for whom manages who reads them (#218, #219).

- **Autorização:** a capacidade ``access.manage``.
- **Erros:** Forbidden sem a capacidade.
- **Efeitos:** nenhum.

#### `mark_lab_results_seen(*, actor, result_set_id) -> datetime`

Mark a confirmed set as seen by the actor, who ordered the exams (#464); returns when it was seen.

- **Autorização:** leitura do arquivo do prontuário, e ser quem pediu os exames.
- **Erros:** NotFound para conjunto inexistente, de outra organização ou ilegível; Forbidden para quem não pediu os exames; Conflict("not_confirmed") para conjunto em rascunho.
- **Efeitos:** grava a marca, que tira o conjunto dos exames novos do ator.

#### `medications(*, actor, chart_id) -> tuple[MedicationInfo, ...]`

The medications of the chart, in use first.

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound para prontuário ilegível.
- **Efeitos:** registra a leitura na trilha do prontuário.

#### `my_drafts(*, actor, chart_id=None, limit=50) -> tuple[DraftInfo, ...]`

The actor's own drafts (encounters and documents), latest change first; with ``chart_id``, that chart's.

- **Autorização:** leitura do arquivo de cada rascunho, e só os do próprio ator: o rascunho de outro profissional nunca aparece, nem a quem lê o mesmo arquivo.
- **Erros:** NotFound para prontuário ilegível; InvalidInput para ``limit`` fora de 1 a 100.
- **Efeitos:** nenhum (sem conteúdo clínico).

#### `new_lab_results(*, actor) -> NewLabResults`

How many results of the actor's orders wait to be seen (#464), for the home and the tabs.

- **Autorização:** a de ``ordered_lab_results``; sem arquivo que o ator leia, zero.
- **Erros:** nenhum.
- **Efeitos:** nenhum (só contagem, sem exame, valor nem paciente).

#### `open_chart(*, actor, patient_id, archive_id=None, idempotency_key=None) -> ChartInfo`

The chart of the patient in the archive, created on first use (get or create).

- **Autorização:** alteração no arquivo e leitura do paciente.
- **Erros:** NotFound para paciente ou arquivo ilegíveis; Forbidden sem alteração no arquivo; InvalidInput quando o ator altera vários arquivos e nenhum é o padrão.
- **Efeitos:** cria o prontuário uma vez; repetir devolve o mesmo.

#### `ordered_lab_results(*, actor, seen=False, limit=50) -> tuple[OrderedLabResults, ...]`

The results of the exams the actor ordered, "Exames novos" (#464): the ones to see, or the ones seen.

- **Autorização:** leitura do arquivo do prontuário de cada conjunto; sem arquivo, a lista é vazia.
- **Erros:** InvalidInput para ``limit`` fora de 1 a 100.
- **Efeitos:** registra a leitura de cada conjunto na trilha do prontuário dele (``view_lab_results``).

#### `own_open_encounters(*, actor, patient_ids) -> tuple[OpenEncounterInfo, ...]`

Open draft encounters of the actor for up to 20 patients (#394), without reading clinical content.

- **Autorização:** leitura clínica de cada arquivo (#218) e autoria do próprio ator.
- **Erros:** InvalidInput para mais de 20 pacientes ou identificador inválido.
- **Efeitos:** nenhum (sem trilha de leitura).

#### `pending_report_count(*, actor) -> int`

How many reports wait for the actor (#360, the dashboard card): the pending orders of the archives the actor writes and the actor's own drafts.

- **Autorização:** nenhuma além de ser membro; sem arquivo que escreve, zero.
- **Erros:** nenhum.
- **Efeitos:** nenhum.

#### `pending_reports(*, actor, exam_code='', author_id=None, since=None, until=None) -> tuple[PendingReport, ...]`

The reports queue (#360): issued orders with an exam some active template reports and no live report, and the open drafts, oldest first (up to 200).

- **Autorização:** leitura de algum arquivo clínico; sem ela, a fila é vazia.
- **Erros:** InvalidInput para código ou período inválidos.
- **Efeitos:** nenhum.

#### `portal_document_url(*, actor, document_id, pdf_id) -> str`

The portal address of a PDF of an issued document the person reads (#424); recorded in the trail.

- **Autorização:** só no portal, pelo vínculo do paciente com o escopo ``documents``.
- **Erros:** Forbidden fora do portal; NotFound para documento não emitido, substituído, de paciente não ligado e PDF de outro documento ou ainda não disponível.
- **Efeitos:** registra na trilha do prontuário a impressão pela pessoa do portal.

#### `portal_documents(*, actor) -> tuple[PortalDocument, ...]`

The issued documents of the patients the person reads in the portal, newest first, at most 50 (#424).

- **Autorização:** só no portal, pelo vínculo do paciente; nenhuma concessão no prontuário.
- **Erros:** Forbidden fora do portal; NotFound sem acesso externo ativo.
- **Efeitos:** nenhum.

#### `previous_encounter(*, actor, encounter_id) -> EncounterInfo | None`

The last signed encounter of the chart before this one, with its sections (#464); ``None`` for the first.

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound para atendimento inexistente, de outra organização ou ilegível.
- **Efeitos:** registra a leitura do atendimento anterior na trilha do prontuário.

#### `reading(*, actor) -> RecordsReading`

What the records app is to the actor (#218): whether it reads, may ask to read or manages.

- **Autorização:** vínculo ativo do ator.
- **Erros:** nenhum além do contrato.
- **Efeitos:** nenhum.

#### `record_read(*, actor, chart_id, target_app, target_table, target_id, action='read', via='') -> None`

Record in the chart's read trail a read of clinical content of the calling app (#183).

- **Autorização:** leitura do arquivo do prontuário; ``target_app`` é a app do código que chama (pela pilha, como os registries), nunca o próprio prontuário, e está ativa na organização.
- **Erros:** NotFound para prontuário ilegível; Forbidden("foreign_app") para ``target_app`` que não é a app que chama; Unavailable para ``target_app`` inativa; InvalidInput para ``target_table`` que não é tabela da ``target_app`` com TableSpec, ``action`` fora de ``read``, ``print`` e ``export``, ``target_id`` inválido e ``via`` fora do formato de código interno (até 80 caracteres).
- **Efeitos:** grava a linha da trilha (app, tabela, ``sysid``, ação, ``via``, origem da requisição e hora); a mesma pessoa, ação, alvo e origem em menos de 5 minutos gera uma linha só. O prontuário e as linhas recentes dele são lidos uma vez por requisição (#364): vários registros do mesmo prontuário numa página custam essas duas leituras.

#### `rectify_report(*, actor, report_id, reason, idempotency_key) -> ReportInfo`

Start the draft that corrects an issued report (#361), with the reason and a copy of its content.

- **Autorização:** alteração no arquivo do laudo, e ser o autor dele ou administrar o arquivo.
- **Erros:** NotFound; Forbidden; InvalidInput sem motivo ou com motivo longo (500); Conflict("not_issued") para rascunho; Conflict("replaced") para laudo já retificado; Conflict("correction_open") com outra retificação em rascunho.
- **Efeitos:** cria o rascunho com ``replaces`` e um código novo. A mesma chave devolve o mesmo rascunho.

#### `reference_tables(*, actor) -> tuple[ReferenceTableInfo, ...]`

The reference tables that come with the installation: ICD-10, TUSS and LOINC, with release and size.

- **Autorização:** qualquer ator da organização com a app ativa (as tabelas são públicas e globais).
- **Erros:** nenhum.
- **Efeitos:** nenhum.

#### `remove_consumption(*, actor, encounter_id, consumption_id, expected_revision) -> EncounterInfo`

Remove an item recorded in the actor's draft.

- **Autorização:** alteração no arquivo; só o autor do rascunho.
- **Erros:** NotFound; Forbidden; Conflict("signed") ou Conflict("stale_revision").
- **Efeitos:** exclusão lógica do item e nova revisão do atendimento.

#### `remove_lab_order_item(*, actor, order_id, item_id, expected_revision) -> LabOrderInfo`

Remove one marker of the actor's lab order draft.

- **Autorização:** alteração no arquivo; só o autor do rascunho.
- **Erros:** NotFound (inclusive item de outro pedido); Forbidden; Conflict("issued") ou Conflict("stale_revision").
- **Efeitos:** exclusão lógica do item e nova revisão do pedido.

#### `remove_section(*, actor, encounter_id, section_id, expected_revision) -> EncounterInfo`

Remove one section of the actor's draft.

- **Autorização:** alteração no arquivo; só o autor do rascunho.
- **Erros:** NotFound; Forbidden; Conflict("signed") ou Conflict("stale_revision").
- **Efeitos:** exclusão lógica da seção e nova revisão do atendimento.

#### `rename_archive(*, actor, archive_id, name, expected_revision) -> ArchiveInfo`

Rename a clinical archive, with CAS (#219): the page of the archives that exist.

- **Autorização:** a capacidade ``access.manage`` e alteração do arquivo.
- **Erros:** Forbidden; NotFound para arquivo inexistente, de outra organização ou ilegível; InvalidInput para nome vazio ou com mais de 120 caracteres; Conflict("stale_revision").
- **Efeitos:** grava o nome novo (auditado pelo núcleo); o mesmo nome não muda nada.

#### `replace_document(*, actor, document_id, idempotency_key) -> DocumentInfo`

Start a draft that replaces an issued document, with the same kind, title and text.

- **Autorização:** alteração no arquivo do documento, e ser o autor dele ou gerir o acesso do arquivo (#218): um colega que escreve no mesmo arquivo não substitui o documento de outro.
- **Erros:** NotFound; Forbidden; Conflict("not_issued") para documento em rascunho; Conflict("app_inactive") para um tipo com editor próprio cuja app está desativada (#477).
- **Efeitos:** cria o rascunho com ``replaces``. A mesma chave devolve o mesmo rascunho.

#### `report(*, actor, report_id, printing=False) -> ReportInfo`

One exam report with its content (#359); the read (or the print) is recorded in the trail.

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound para laudo inexistente, de outra organização, ilegível ou rascunho de outro.
- **Efeitos:** registra a leitura ou a impressão na trilha do prontuário.

#### `report_panels(*, actor, report_id) -> tuple[PanelInfo, ...]`

The panels other apps add to an issued report (#359), in order; only active apps.

- **Autorização:** leitura do arquivo do prontuário; cada painel lê o que mostra pelo serviço da app dele.
- **Erros:** NotFound para laudo inexistente, ilegível ou rascunho de outro.
- **Efeitos:** nenhum (a leitura do laudo fica na trilha pela página que o abre).

#### `report_pdf_url(*, actor, report_id, pdf_id) -> str`

The authorized download address of an available PDF of the report (#362); recorded in the trail.

- **Autorização:** leitura do arquivo do prontuário (o download é reautorizado pelo núcleo a cada pedido).
- **Erros:** NotFound para PDF de outro laudo, ilegível ou ainda não disponível.
- **Efeitos:** registra a impressão na trilha do prontuário.

#### `report_pdfs(*, actor, report_id) -> tuple[ReportPdfInfo, ...]`

The PDFs of a report (#362), newest first (up to 20).

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound para laudo ilegível ou rascunho de outro.
- **Efeitos:** nenhum.

#### `report_template(*, actor, template_id) -> ReportTemplateInfo`

One version of a clinic's report template (#358).

- **Autorização:** leitura do arquivo clínico do modelo.
- **Erros:** NotFound.
- **Efeitos:** nenhum.

#### `report_templates(*, actor, archive_id, include_inactive=False) -> tuple[ReportTemplateInfo, ...]`

The report templates of an archive (#358): the clinic's (current version) and the active apps'.

- **Autorização:** leitura do arquivo clínico.
- **Erros:** NotFound para arquivo ilegível.
- **Efeitos:** nenhum.

#### `reports(*, actor, chart_id) -> tuple[ReportHeader, ...]`

Headers of the chart's reports (#362), newest first, without content: the issued and the actor's drafts.

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound para prontuário ilegível.
- **Efeitos:** nenhum.

#### `save_section(*, actor, encounter_id, section_type, data=(), text='', position=0, expected_revision) -> EncounterInfo`

Write one section of the actor's draft (the section at ``section_type`` and ``position``).

- **Autorização:** alteração no arquivo; só o autor do rascunho.
- **Erros:** NotFound; Forbidden para quem não é o autor; InvalidInput para tipo desconhecido ou campo inválido (citado pelo nome); Conflict("signed") ou Conflict("stale_revision").
- **Efeitos:** grava a seção, sobe a revisão do atendimento e o último registro do prontuário. Na antropometria (``med_records.anthropometry``, #200), a altura abaixo de 10 é em metros e é gravada em centímetros, e o IMC (``bmi``, uma casa, por ``Decimal``) é calculado aqui e gravado com a seção, que o selo cobre; um ``bmi`` enviado em ``data`` é ignorado.

#### `search_icd10(*, actor, query, limit=20) -> tuple[Icd10Info, ...]`

ICD-10 codes by code prefix (``J45``) or by words and parts of words of the description (``lepto``).

- **Autorização:** qualquer ator da organização com a app ativa (o catálogo é público e global).
- **Erros:** InvalidInput para busca vazia ou longa demais, ou limite fora de 1 a 50.
- **Efeitos:** nenhum.

#### `search_lab_exams(*, actor, query, limit=20) -> tuple[LabExamInfo, ...]`

TUSS laboratory exams by code prefix (``40304``) or by words of the term, without accents nor case.

- **Autorização:** qualquer ator da organização com a app ativa (a tabela é pública e global).
- **Erros:** InvalidInput para busca vazia ou longa demais, ou limite fora de 1 a 50.
- **Efeitos:** nenhum.

#### `search_loinc(*, actor, query, limit=20) -> tuple[LoincTermInfo, ...]`

LOINC terms by code prefix (``2345``, ``2345-7``) or by every word typed, in the code or the names.

- **Autorização:** qualquer ator da organização com a app ativa (a tabela é pública e global).
- **Erros:** InvalidInput para busca vazia ou acima de 100 caracteres, ou limite fora de 1 a 50.
- **Efeitos:** nenhum.

#### `set_lab_result(*, actor, result_set_id, marker_ref, value=None, value_text='', range_choice=None, expected_revision) -> LabResultSetInfo`

Write (or rewrite) the result of one marker in the actor's draft, photographing the reference range.

- **Autorização:** alteração no arquivo; só o autor do rascunho.
- **Erros:** NotFound; Forbidden para quem não é o autor; InvalidInput para valor que não é número com até quatro casas, texto acima de 200 caracteres, marcador desconhecido, malformado ou desativado, faixa que não é do marcador e mais de 100 resultados (a mensagem nunca repete o valor); Conflict("confirmed") ou Conflict("stale_revision").
- **Efeitos:** grava o resultado (ou a exclusão lógica dele) e sobe a revisão do conjunto.

#### `setup(*, actor, mode='shared', name='', member_group_ids=(), idempotency_key) -> tuple[ArchiveInfo, ...]`

Create the first clinical archives of the organization.

- **Autorização:** a capacidade ``access.manage`` e ``create`` em med_records.archive.
- **Erros:** Forbidden; InvalidInput para modo desconhecido, nome inválido, mais de 20 grupos ou nenhum profissional vinculado; Conflict("already_set_up") com arquivos criados por outra chave.
- **Efeitos:** cria os arquivos (privados), dá ao papel ``member`` leitura e alteração da tabela de arquivos e concede leitura e alteração aos grupos. A mesma chave devolve o já criado.

#### `sign_encounter(*, actor, encounter_id, expected_revision) -> EncounterInfo`

Sign the actor's draft: photograph the author, seal it and publish ``encounter_signed``.

- **Autorização:** alteração no arquivo; só o autor do rascunho.
- **Erros:** NotFound; Forbidden; Conflict("empty") sem seção com conteúdo; Conflict("professional_required") sem ficha de profissional com conselho na agenda; Conflict("signed") ou Conflict("stale_revision").
- **Efeitos:** grava nome e conselho do autor, sela o atendimento com as seções e os itens consumidos, publica ``encounter_signed`` e um ``items_consumed`` por item.

#### `start_encounter(*, actor, chart_id, kind=None, occurred_at=None, appointment_id=None, template_id=None, idempotency_key) -> EncounterInfo`

Start a draft encounter written by the actor; with an arrived appointment, start the attendance.

- **Autorização:** alteração no arquivo do prontuário; com ``appointment_id``, leitura da consulta.
- **Erros:** NotFound para prontuário ou consulta ilegíveis; Forbidden sem alteração no arquivo; InvalidInput para tipo desconhecido (o adendo nasce por ``add_addendum``), data futura, consulta de outro paciente ou modelo que não é de atendimento.
- **Efeitos:** cria o rascunho com o código da sequência (e as seções do modelo) e atualiza o último registro do prontuário; com a consulta em "chegou", tenta iniciá-la na agenda (recusa da agenda não impede o rascunho). A mesma chave devolve o mesmo rascunho.

#### `supersede_lab_results(*, actor, result_set_id, idempotency_key) -> LabResultSetInfo`

Start a draft that corrects a confirmed set: the same collection, photographs and results, to change.

- **Autorização:** alteração no arquivo do conjunto.
- **Erros:** NotFound; Forbidden sem alteração no arquivo; Conflict("not_confirmed") para conjunto em rascunho; Conflict("superseded") para conjunto já corrigido (corrija o mais recente).
- **Efeitos:** cria o rascunho com um código novo. A mesma chave devolve o mesmo rascunho.

#### `templates(*, actor, archive_id=None, kind=None, active_only=True) -> tuple[TemplateInfo, ...]`

Templates of the archives the actor reads: the shared ones and the actor's personal ones.

- **Autorização:** leitura do arquivo; modelos pessoais de outra pessoa nunca aparecem.
- **Erros:** InvalidInput para tipo desconhecido ou identificador inválido.
- **Efeitos:** nenhum.

#### `update_allergy(*, actor, allergy_id, changes, expected_revision) -> AllergyInfo`

Change an allergy (its status, for example), with CAS; the audit keeps the history (redacted).

- **Autorização:** alteração no arquivo do prontuário.
- **Erros:** NotFound; Forbidden; InvalidInput com o nome do campo; Conflict("stale_revision").
- **Efeitos:** grava só os campos que mudaram.

#### `update_document(*, actor, document_id, title, body, expected_revision) -> DocumentInfo`

Change the title and text of the actor's draft document, with CAS.

- **Autorização:** alteração no arquivo; só o autor do rascunho.
- **Erros:** NotFound; Forbidden; InvalidInput; Conflict("issued") ou Conflict("stale_revision"); Conflict("app_inactive") para um tipo com editor próprio cuja app está desativada (#477).
- **Efeitos:** grava o que mudou.

#### `update_lab_marker(*, actor, marker_id, changes, expected_revision) -> LabMarkerInfo`

Change an own marker (name, unit, category, decimals, LOINC) or deactivate it (``is_active``), with CAS.

- **Autorização:** alteração no arquivo do marcador.
- **Erros:** NotFound (inclusive marcador do catálogo); Forbidden; InvalidInput para campo desconhecido ou valor inválido; Conflict("stale_revision").
- **Efeitos:** grava só o que mudou.

#### `update_lab_order(*, actor, order_id, clinical_indication, expected_revision) -> LabOrderInfo`

Change the clinical indication of the actor's lab order draft, with CAS.

- **Autorização:** alteração no arquivo; só o autor do rascunho.
- **Erros:** NotFound; Forbidden; InvalidInput para indicação acima de 2.000 caracteres; Conflict("issued") ou Conflict("stale_revision").
- **Efeitos:** grava o que mudou.

#### `update_lab_panel(*, actor, panel_id, changes, expected_revision) -> LabPanelInfo`

Change an own panel (name, ``marker_refs`` in order) or deactivate it (``is_active``), with CAS.

- **Autorização:** alteração no arquivo; painel pessoal, só o autor.
- **Erros:** NotFound (inclusive painel do catálogo e painel pessoal de outra pessoa); Forbidden; InvalidInput para campo desconhecido ou valor inválido; Conflict("stale_revision").
- **Efeitos:** grava só o que mudou.

#### `update_lab_range(*, actor, range_id, changes, expected_revision) -> LabRangeInfo`

Change a range of the clinic's laboratory or deactivate it (``is_active``), with CAS.

- **Autorização:** alteração no arquivo da faixa.
- **Erros:** NotFound (inclusive faixa do catálogo); Forbidden; InvalidInput como em ``create_lab_range`` e para campo desconhecido; Conflict("stale_revision").
- **Efeitos:** grava só o que mudou.

#### `update_medication(*, actor, medication_id, changes, expected_revision) -> MedicationInfo`

Change a medication (suspend or end it, for example), with CAS.

- **Autorização:** alteração no arquivo do prontuário.
- **Erros:** NotFound; Forbidden; InvalidInput com o nome do campo; Conflict("stale_revision").
- **Efeitos:** grava só os campos que mudaram.

#### `update_report(*, actor, report_id, exam_name, sections, values=None, attachment_ids=(), expected_revision) -> ReportInfo`

Change the actor's draft report (#359), with CAS.

- **Autorização:** alteração no arquivo; só o autor do rascunho.
- **Erros:** NotFound; Forbidden; InvalidInput; Conflict("issued"), Conflict("discarded") ou Conflict("stale_revision").
- **Efeitos:** grava o que mudou.

#### `update_report_template(*, actor, template_id, name, sections, exam_codes=(), phrases=(), expected_revision) -> ReportTemplateInfo`

Write the next version of a clinic's report template (#358); the old one does not change.

- **Autorização:** como ``add_report_template``, no arquivo do modelo.
- **Erros:** NotFound; Forbidden; InvalidInput; Conflict("not_current") para uma versão antiga; Conflict("stale_revision").
- **Efeitos:** a versão atual deixa de ser a atual e nasce a seguinte, ativa.

#### `update_template(*, actor, template_id, expected_revision, name=None, specialty=None, sections=None, body=None, active=None) -> TemplateInfo`

Change a template (or deactivate it), with CAS; a personal template only by its author.

- **Autorização:** alteração no arquivo; modelo pessoal, só o autor.
- **Erros:** NotFound (inclusive modelo pessoal de outra pessoa); Forbidden; InvalidInput; Conflict("stale_revision").
- **Efeitos:** grava só o que mudou.

#### `verify_document(*, actor, document_id) -> SealCheck`

Recompute the seal of a document from the stored content.

- **Autorização:** leitura do arquivo do prontuário.
- **Erros:** NotFound para documento inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `verify_encounter(*, actor, encounter_id) -> SealCheck`

Recompute the seal of an encounter from the stored content and its sections.

- **Autorização:** leitura do arquivo do atendimento.
- **Erros:** NotFound para atendimento inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

## DTOs

### `AccessLogEntry`

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `actor_id` | `UUID` |
| `action` | `str` |
| `target_table` | `str` |
| `target_id` | `UUID | None` |
| `at` | `datetime` |
| `origin` | `str` |
| `client_id` | `str` |
| `target_app` | `str` |
| `via` | `str` |
| `target_app_name` | `str` |
| `target_table_label` | `str` |

### `AllergyInfo`

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `chart_id` | `UUID` |
| `substance` | `str` |
| `category` | `str` |
| `reaction` | `str` |
| `severity` | `str` |
| `status` | `str` |
| `noted_on` | `date | None` |
| `revision` | `int` |

### `AppointmentDrafts`

The drafts started from one appointment (#199), without clinical content.

| Campo | Tipo |
|---|---|
| `appointment_id` | `UUID` |
| `count` | `int` |
| `own_id` | `UUID | None` |

### `ArchiveInfo`

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `name` | `str` |
| `kind` | `str` |
| `is_default` | `bool` |
| `revision` | `int` |
| `writable` | `bool` |

### `ChartInfo`

A chart without clinical content: which patient, which archive, when it was last written.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `archive_id` | `UUID` |
| `patient_id` | `UUID` |
| `opened_at` | `datetime` |
| `last_entry_at` | `datetime | None` |
| `revision` | `int` |
| `writable` | `bool` |
| `can_read_access_log` | `bool` |

### `ChartSummary`

What the chart page shows first (clinical content: the read is recorded in the trail).

| Campo | Tipo |
|---|---|
| `chart` | `ChartInfo` |
| `allergies` | `tuple[AllergyInfo, ...]` |
| `medications` | `tuple[MedicationInfo, ...]` |
| `latest` | `tuple[EncounterHeader, ...]` |

### `ConsumableItem`

One item a provider offers to record as consumed: its opaque ``ref``, what the professional reads (``label``) and the unit of the quantity ("un", "ml"). The encounter keeps a photograph.

| Campo | Tipo |
|---|---|
| `ref` | `str` |
| `label` | `Any` |
| `unit` | `str` |

### `ConsumableOption`

An item a provider of an active app offers the actor to record as consumed.

| Campo | Tipo |
|---|---|
| `provider` | `str` |
| `ref` | `str` |
| `label` | `str` |
| `unit` | `str` |

### `ConsumptionInfo`

An item consumed in the encounter, as recorded: a photograph of the provider's offer.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `provider` | `str` |
| `item_ref` | `str` |
| `item_label` | `str` |
| `unit` | `str` |
| `quantity` | `str` |
| `lot` | `str` |

### `ConsumptionInput`

An item to record as consumed: one the provider offers (``provider`` code and ``item_ref``).

| Campo | Tipo |
|---|---|
| `provider` | `str` |
| `item_ref` | `str` |
| `quantity` | `Any` |
| `lot` | `str` |

### `ConsumptionNotice`

What the consumer of ``items_consumed`` of an app needs of the item (#433): where, by whom and when.

| Campo | Tipo |
|---|---|
| `consumption_id` | `UUID` |
| `encounter_id` | `UUID` |
| `appointment_id` | `UUID | None` |
| `professional_id` | `UUID | None` |
| `author_id` | `UUID` |
| `occurred_at` | `datetime` |
| `provider` | `str` |
| `item_ref` | `str` |
| `quantity` | `str` |
| `lot` | `str` |

### `DocumentHeader`

A clinical document without its text: what lists show.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `chart_id` | `UUID` |
| `patient_id` | `UUID` |
| `code` | `str` |
| `kind` | `str` |
| `title` | `str` |
| `issued` | `bool` |
| `issued_at` | `datetime | None` |
| `author_id` | `UUID` |
| `author_name` | `str` |
| `author_council` | `str` |
| `encounter_id` | `UUID | None` |
| `replaces_id` | `UUID | None` |
| `replaced_by_code` | `str` |
| `seal_digest` | `str` |
| `revision` | `int` |
| `allergy_confirmed` | `bool` |

### `DocumentInfo`

A clinical document with its text (clinical content: the read is recorded in the trail).

| Campo | Tipo |
|---|---|
| `header` | `DocumentHeader` |
| `body` | `str` |
| `notice` | `str` |
| `writable` | `bool` |
| `can_replace` | `bool` |

### `DocumentKind`

A kind of clinical document. ``default_body`` may use {{patient_name}}, {{date}}, {{professional_name}}.

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `label` | `Any` |
| `default_body` | `Any` |
| `notice` | `Any` |
| `editor` | `str` |

### `DocumentPanel`

A panel on the page of an issued document, like ``EncounterPanel`` with ``document_id``.

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `label` | `Any` |
| `template` | `str` |
| `url_name` | `str` |
| `order` | `int` |
| `visible` | `Callable[..., bool] | None` |
| `context` | `Callable[..., Mapping[str, Any]] | None` |

### `DraftInfo`

A draft the actor wrote and has not signed or issued, without clinical content.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `kind` | `str` |
| `chart_id` | `UUID` |
| `patient_id` | `UUID` |
| `code` | `str` |
| `subtype` | `str` |
| `title` | `str` |
| `updated_at` | `datetime` |

### `EncounterHeader`

An encounter without clinical content: what lists show.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `chart_id` | `UUID` |
| `patient_id` | `UUID` |
| `code` | `str` |
| `kind` | `str` |
| `occurred_at` | `datetime` |
| `author_id` | `UUID` |
| `author_name` | `str` |
| `author_council` | `str` |
| `appointment_id` | `UUID | None` |
| `amends_id` | `UUID | None` |
| `signed` | `bool` |
| `signed_at` | `datetime | None` |
| `seal_digest` | `str` |
| `revision` | `int` |
| `updated_at` | `datetime | None` |

### `EncounterInfo`

An encounter with its sections (clinical content: every read is recorded in the trail).

| Campo | Tipo |
|---|---|
| `header` | `EncounterHeader` |
| `sections` | `tuple[SectionInfo, ...]` |
| `addenda` | `tuple[EncounterHeader, ...]` |
| `writable` | `bool` |
| `appointment_completed` | `bool` |
| `consumption` | `tuple[ConsumptionInfo, ...]` |

### `EncounterLine`

A line of the chart's history: the header, the types of its sections and the chief complaint.

| Campo | Tipo |
|---|---|
| `header` | `EncounterHeader` |
| `section_types` | `tuple[str, ...]` |
| `reason` | `str` |

### `EncounterPanel`

A panel on the page of a signed encounter, after the records app's own content.

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `label` | `Any` |
| `template` | `str` |
| `url_name` | `str` |
| `order` | `int` |
| `visible` | `Callable[..., bool] | None` |
| `context` | `Callable[..., Mapping[str, Any]] | None` |

### `Icd10Info`

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `description` | `str` |
| `is_category` | `bool` |

### `LabCell`

One result in the table of the chart's exams (#189): the value, the qualitative text and the mark.

| Campo | Tipo |
|---|---|
| `result_set_id` | `UUID` |
| `value` | `str` |
| `value_text` | `str` |
| `unit` | `str` |
| `flag` | `str` |

### `LabEvolution`

The history of one marker with its name and unit (the current version of a catalog marker).

| Campo | Tipo |
|---|---|
| `chart_id` | `UUID` |
| `marker_ref` | `str` |
| `marker_code` | `str` |
| `marker_name` | `str` |
| `unit` | `str` |
| `points` | `tuple[LabPoint, ...]` |

### `LabExamInfo`

A laboratory exam of the TUSS (#353): ``ref`` is ``t:<code>``, what ``add_lab_order_items`` takes.

| Campo | Tipo |
|---|---|
| `ref` | `str` |
| `code` | `str` |
| `term` | `str` |
| `version` | `str` |

### `LabMarkerInfo`

A lab marker: ``ref`` is ``g:<sysid>`` in the reference catalog, ``a:<sysid>`` in the archive's own.

| Campo | Tipo |
|---|---|
| `ref` | `str` |
| `code` | `str` |
| `name` | `str` |
| `unit` | `str` |
| `loinc` | `str` |
| `category` | `str` |
| `decimals` | `int` |
| `origin` | `str` |
| `catalog_version` | `str` |
| `archive_id` | `UUID | None` |
| `is_active` | `bool` |
| `revision` | `int` |

### `LabOrderHeader`

A lab order without its indication nor its items (#187): what lists show.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `chart_id` | `UUID` |
| `patient_id` | `UUID` |
| `code` | `str` |
| `status` | `str` |
| `requested_at` | `datetime` |
| `author_id` | `UUID` |
| `encounter_id` | `UUID | None` |
| `document_id` | `UUID | None` |
| `item_count` | `int` |
| `seal_digest` | `str` |
| `revision` | `int` |

### `LabOrderInfo`

A lab order with its indication and items (clinical content: the read is recorded in the trail).

| Campo | Tipo |
|---|---|
| `header` | `LabOrderHeader` |
| `clinical_indication` | `str` |
| `items` | `tuple[LabOrderItemInfo, ...]` |
| `writable` | `bool` |
| `document` | `DocumentHeader | None` |
| `text` | `str` |

### `LabOrderItemInfo`

One marker of a lab order: the photograph taken when it was added and the panel that brought it.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `marker_ref` | `str` |
| `marker_code` | `str` |
| `marker_name` | `str` |
| `panel_code` | `str` |
| `panel_name` | `str` |
| `position` | `int` |

### `LabPanelInfo`

A lab panel and its ordered ``marker_refs``; an own panel with ``personal`` is only its author's.

| Campo | Tipo |
|---|---|
| `ref` | `str` |
| `code` | `str` |
| `name` | `str` |
| `marker_refs` | `tuple[str, ...]` |
| `origin` | `str` |
| `catalog_version` | `str` |
| `archive_id` | `UUID | None` |
| `personal` | `bool` |
| `is_active` | `bool` |
| `revision` | `int` |

### `LabPoint`

One point of the history of a marker: a result of a confirmed set that no correction replaced.

| Campo | Tipo |
|---|---|
| `result_set_id` | `UUID` |
| `code` | `str` |
| `collected_on` | `date` |
| `value` | `str` |
| `value_text` | `str` |
| `unit` | `str` |
| `flag` | `str` |
| `range_low` | `str` |
| `range_high` | `str` |
| `range_label` | `str` |

### `LabRangeInfo`

A reference range: ``low`` and ``high`` are decimals in canonical text (point), ``""`` when open.

| Campo | Tipo |
|---|---|
| `ref` | `str` |
| `marker_ref` | `str` |
| `sex` | `str` |
| `age_min_months` | `int | None` |
| `age_max_months` | `int | None` |
| `pregnancy` | `str` |
| `low` | `str` |
| `high` | `str` |
| `label` | `str` |
| `source` | `str` |
| `lab_name` | `str` |
| `origin` | `str` |
| `catalog_version` | `str` |
| `archive_id` | `UUID | None` |
| `is_active` | `bool` |
| `revision` | `int` |

### `LabResultInfo`

One result with the range photographed when it was entered (clinical content).

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `marker_ref` | `str` |
| `marker_code` | `str` |
| `marker_name` | `str` |
| `unit` | `str` |
| `value` | `str` |
| `value_text` | `str` |
| `range_ref` | `str` |
| `range_low` | `str` |
| `range_high` | `str` |
| `range_label` | `str` |
| `range_source` | `str` |
| `flag` | `str` |
| `position` | `int` |

### `LabResultSetHeader`

A lab result set without its results nor the photographs (#188): what lists show.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `chart_id` | `UUID` |
| `patient_id` | `UUID` |
| `code` | `str` |
| `status` | `str` |
| `collected_on` | `date` |
| `author_id` | `UUID` |
| `order_id` | `UUID | None` |
| `supersedes_id` | `UUID | None` |
| `superseded_by_code` | `str` |
| `result_count` | `int` |
| `confirmed_at` | `datetime | None` |
| `seal_digest` | `str` |
| `revision` | `int` |

### `LabResultSetInfo`

A lab result set with its photographs and results (clinical content: the read goes to the trail).

| Campo | Tipo |
|---|---|
| `header` | `LabResultSetHeader` |
| `lab_name` | `str` |
| `attachment_id` | `UUID | None` |
| `sex` | `str` |
| `age_months` | `int | None` |
| `pregnancy` | `str` |
| `results` | `tuple[LabResultInfo, ...]` |
| `pending` | `tuple[LabMarkerInfo, ...]` |
| `writable` | `bool` |
| `order_code` | `str` |
| `ordered_by_actor` | `bool` |
| `seen_at` | `datetime | None` |

### `LabScope`

What one rule lets the actor order (#187): marker and panel codes, ``None`` meaning everything.

| Campo | Tipo |
|---|---|
| `markers` | `frozenset[str] | None` |
| `panels` | `frozenset[str] | None` |

### `LabSetSummary`

The newest confirmed value of each marker of the chart, counted (#197).

| Campo | Tipo |
|---|---|
| `result_set_id` | `UUID` |
| `code` | `str` |
| `collected_on` | `date` |
| `result_count` | `int` |
| `out_of_range` | `int` |

### `LabTable`

The chart's results as markers by collection (clinical content: the read goes to the trail).

| Campo | Tipo |
|---|---|
| `chart_id` | `UUID` |
| `columns` | `tuple[LabTableColumn, ...]` |
| `rows` | `tuple[LabTableRow, ...]` |
| `set_count` | `int` |

### `LabTableColumn`

One collection of the table: a confirmed set that no correction replaced.

| Campo | Tipo |
|---|---|
| `result_set_id` | `UUID` |
| `code` | `str` |
| `collected_on` | `date` |
| `set_ids` | `tuple[UUID, ...]` |
| `set_codes` | `tuple[str, ...]` |
| `lab_name` | `str` |

### `LabTableRow`

One marker of the table: a cell per column (``None`` without a result in that set).

| Campo | Tipo |
|---|---|
| `marker_ref` | `str` |
| `marker_code` | `str` |
| `marker_name` | `str` |
| `unit` | `str` |
| `cells` | `tuple[LabCell | None, ...]` |
| `trend` | `str` |
| `latest_flag` | `str` |
| `panel_code` | `str` |
| `panel_name` | `str` |

### `LoincTermInfo`

A LOINC laboratory term (#377): ``name`` is the official name shown next to the code.

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `name` | `str` |
| `long_common_name` | `str` |
| `version` | `str` |

### `MedicationInfo`

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `chart_id` | `UUID` |
| `name` | `str` |
| `dose` | `str` |
| `route` | `str` |
| `frequency` | `str` |
| `started_on` | `date | None` |
| `ended_on` | `date | None` |
| `status` | `str` |
| `note` | `str` |
| `revision` | `int` |

### `OpenEncounterInfo`

Open draft encounter state of the actor for one patient (#394): never carries clinical content.

| Campo | Tipo |
|---|---|
| `patient_id` | `UUID` |
| `state` | `str` |

### `PanelInfo`

A panel another app adds to a signed encounter or an issued document, ready to show.

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `label` | `str` |
| `template` | `str` |
| `url_name` | `str` |
| `order` | `int` |
| `context` | `tuple[tuple[str, str], ...]` |

### `PdfInfo`

A PDF of a signed encounter or of an issued document (#402), rendered by the core's job.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `state` | `str` |
| `page_count` | `int` |
| `created_at` | `datetime` |

### `PendingReport`

An item of the reports queue (#360): an issued order waiting for its report, or an open draft.

| Campo | Tipo |
|---|---|
| `kind` | `str` |
| `sysid` | `UUID` |
| `code` | `str` |
| `chart_id` | `UUID` |
| `patient_id` | `UUID` |
| `exams` | `tuple[str, ...]` |
| `exam_codes` | `tuple[str, ...]` |
| `since` | `datetime` |
| `author_id` | `UUID` |
| `author_name` | `str` |

### `PortalDocument`

An issued clinical document in the portal (#424): what the list shows, never the text.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `patient_id` | `UUID` |
| `code` | `str` |
| `kind` | `str` |
| `kind_label` | `str` |
| `title` | `str` |
| `issued_at` | `datetime | None` |
| `author_name` | `str` |
| `author_council` | `str` |
| `pdf_id` | `UUID | None` |
| `signed` | `bool` |

### `RecordsReading`

What the records app is to a person (#218), for the menu and the entry page only.

| Campo | Tipo |
|---|---|
| `reads` | `bool` |
| `may_read` | `bool` |
| `manages` | `bool` |
| `configured` | `bool` |

### `ReferenceTableInfo`

A reference table that comes with the installation (#377): ``key`` is ``icd10``, ``tuss`` or ``loinc``.

| Campo | Tipo |
|---|---|
| `key` | `str` |
| `version` | `str` |
| `size` | `int` |

### `ReportFieldInfo`

A typed value of an app's report template (#358): the ``SectionField`` with its labels as text.

| Campo | Tipo |
|---|---|
| `name` | `str` |
| `label` | `str` |
| `kind` | `str` |
| `required` | `bool` |
| `unit` | `str` |
| `min` | `str` |
| `max` | `str` |
| `choices` | `tuple[tuple[str, str], ...]` |

### `ReportHeader`

An exam report without its sections nor values (#359): what lists show.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `chart_id` | `UUID` |
| `patient_id` | `UUID` |
| `code` | `str` |
| `status` | `str` |
| `template_name` | `str` |
| `exam_name` | `str` |
| `author_id` | `UUID` |
| `author_name` | `str` |
| `created_at` | `datetime` |
| `issued_at` | `datetime | None` |
| `order_id` | `UUID | None` |
| `replaces_id` | `UUID | None` |
| `replaced_by_code` | `str` |
| `revision` | `int` |
| `seal_digest` | `str` |

### `ReportInfo`

One exam report with its content (#359); reading it is recorded in the trail.

| Campo | Tipo |
|---|---|
| `header` | `ReportHeader` |
| `sections` | `tuple[tuple[str, str, str], ...]` |
| `data` | `tuple[tuple[str, str, str], ...]` |
| `attachments` | `tuple[AttachmentInfo, ...]` |
| `author_council` | `str` |
| `reason` | `str` |
| `replaces_code` | `str` |
| `order_code` | `str` |
| `template_ref` | `str` |
| `template_version` | `int` |
| `fields` | `tuple[ReportFieldInfo, ...]` |
| `values` | `tuple[tuple[str, str], ...]` |
| `phrases` | `tuple[str, ...]` |
| `required_sections` | `tuple[str, ...]` |
| `writable` | `bool` |
| `can_rectify` | `bool` |

### `ReportPdfInfo`

A PDF of an issued report (#362), rendered by the core's job: ``state`` is the core's (``available`` to download).

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `state` | `str` |
| `page_count` | `int` |
| `created_at` | `datetime` |

### `ReportSection`

One text section of an exam report template (#358): technique, findings, conclusion and the like.

| Campo | Tipo |
|---|---|
| `name` | `str` |
| `label` | `Any` |
| `default_text` | `Any` |
| `required` | `bool` |

### `ReportTemplate`

An exam report template an app ships (#358), versioned like the section types.

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `label` | `Any` |
| `sections` | `tuple[ReportSection, ...]` |
| `fields` | `tuple[SectionField, ...]` |
| `exam_codes` | `tuple[str, ...]` |
| `phrases` | `tuple[Any, ...]` |
| `version` | `int` |

### `ReportTemplateInfo`

A report template the editor offers (#358): one of the clinic or one an app ships.

| Campo | Tipo |
|---|---|
| `ref` | `str` |
| `name` | `str` |
| `version` | `int` |
| `source` | `str` |
| `sections` | `tuple[tuple[str, str, str], ...]` |
| `fields` | `tuple[ReportFieldInfo, ...]` |
| `exam_codes` | `tuple[str, ...]` |
| `phrases` | `tuple[str, ...]` |
| `is_active` | `bool` |
| `sysid` | `UUID | None` |
| `archive_id` | `UUID | None` |
| `family` | `UUID | None` |
| `revision` | `int` |

### `SealCheck`

Whether a record is signed and whether its stored content still matches the seal.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `signed` | `bool` |
| `valid` | `bool` |
| `seal_digest` | `str` |
| `signed_at` | `datetime | None` |

### `SectionField`

One structured field of a section type. ``choices`` are ``(code, label)`` pairs.

| Campo | Tipo |
|---|---|
| `name` | `str` |
| `label` | `Any` |
| `kind` | `str` |
| `required` | `bool` |
| `unit` | `str` |
| `min` | `float | None` |
| `max` | `float | None` |
| `choices` | `tuple[tuple[str, Any], ...]` |

### `SectionInfo`

A section with its content; ``data_json`` is the structured data as canonical JSON text.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `section_type` | `str` |
| `type_version` | `int` |
| `position` | `int` |
| `data_json` | `str` |
| `text` | `str` |

### `SectionLine`

One filled field of a section as a person reads it: its label and its value in text, with the unit.

| Campo | Tipo |
|---|---|
| `label` | `str` |
| `value` | `str` |

### `SectionReading`

A section as the page of the encounter shows it: its label, the filled fields in order and the free text.

| Campo | Tipo |
|---|---|
| `label` | `str` |
| `lines` | `tuple[SectionLine, ...]` |
| `text` | `str` |

### `SectionType`

A structured section of an encounter: its fields, version and whether it takes free text.

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `label` | `Any` |
| `fields` | `tuple[SectionField, ...]` |
| `version` | `int` |
| `has_text` | `bool` |

### `TemplateInfo`

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `archive_id` | `UUID` |
| `name` | `str` |
| `specialty` | `str` |
| `kind` | `str` |
| `sections_json` | `str` |
| `document_kind` | `str` |
| `body` | `str` |
| `personal` | `bool` |
| `is_active` | `bool` |
| `revision` | `int` |

### `TemplateSectionInput`

One section of an encounter template: ``data`` are ``(field, value)`` pairs.

| Campo | Tipo |
|---|---|
| `section_type` | `str` |
| `text` | `str` |
| `data` | `tuple[tuple[str, Any], ...]` |

<!-- END GENERATED -->

## Eventos publicados

| Tipo | Quando | Payload |
|---|---|---|
| `med_records.encounter_signed` | `sign_encounter` | `code`, `chart`, `patient`, `kind`, `occurred_at`, `seal_digest` |
| `med_records.document_issued` | `issue_document` | `code`, `chart`, `patient`, `kind`, `seal_digest` |
| `med_records.document_pdf_requested` | `issue_document_pdf`, só no pedido novo (a chave repetida não publica) | `code`, `chart`, `patient` |
| `med_records.items_consumed` | `sign_encounter`, um por item consumido | `encounter`, `provider`, `item_ref`, `quantity`, `lot` |
| `med_records.lab_order_issued` | `issue_lab_order` (depois do `document_issued` do pedido de exame) | `code`, `chart`, `patient`, `document`, `seal_digest` |
| `med_records.lab_results_confirmed` | `confirm_lab_results` | `code`, `chart`, `patient`, `status`, `supersedes` (o `sysid` do conjunto corrigido, vazio no primeiro), `seal_digest` |

Nunca conteúdo clínico, título de documento, indicação clínica, marcador pedido, resultado, faixa nem nome do paciente. O `kind` de `document_issued` é o código registrado do tipo de documento (`<app_label>.<nome>`): `med_records.certificate`, `med_records.simple_prescription` e os outros básicos, ou o de outra app, que assim sabe o que foi emitido sem ler o prontuário.

**Quando o PDF existe (#464).** `document_pdf_requested` diz que o PDF foi pedido, não que ficou pronto: o núcleo o gera depois, num job. Quem só pode agir com o PDF pronto (avisar o paciente, por exemplo) espera por ele num job próprio com limite de tentativas:

1. O consumidor enfileira um job da app com `run_as="actor"`, pelo `enqueue` do próprio `JobType`, com `actor=envelope.actor_id` (quem pediu o PDF), `organization_id=envelope.organization_id` e o `sysid` do documento no payload.
2. O job chama `document_pdfs(actor=actor, document_id=...)`. Com um PDF `available`, age; com `pending` ou `rendering`, lança uma exceção para tentar de novo; só com `failed`, ou com `NotFound` (quem pediu perdeu a leitura do prontuário), termina sem agir.

O job roda como a pessoa porque os PDFs do núcleo só são lidos por quem lê o registro: `document_pdfs` recusa `actor=None`. Quem pede o PDF duas vezes com chaves diferentes publica dois eventos; o consumidor que avisa uma vez só guarda isso pelo documento.

## Pontos de extensão

`register_section_type(SectionType(...))` e `register_document_kind(DocumentKind(...))`, reexportadas por este módulo e chamadas no `ready()` da app que se pluga (código `<app_label>.<nome>` da própria app; uma versão nova de um tipo de seção convive com as antigas).

### Documento com editor próprio

Um tipo de documento com regras que só a app dona conhece (a receita com medicamento de controle especial) declara a tela que o escreve (#477, desde 0.32.0):

```python
register_document_kind(
    DocumentKind("med_prescription.prescription", _("Receita"), editor="med_prescription:document_editor")
)
```

- `editor` é `<app>:<rota>`, sempre uma rota da app do código (`ValueError` fora disso). A rota recebe, por posição, a organização e o `sysid` do documento, e a app encontra o registro dela a partir dele. Sem `editor`, nada muda: o editor de texto comum escreve o tipo.
- A mesma rota recebe um **rascunho** (continuar, revisar e emitir) e um **documento emitido** (substituir). Ela autoriza por si: responde 404 a quem não lê o documento, confere o autor do rascunho e, no emitido, `DocumentInfo.can_replace`. O `GET` nunca grava: a substituição começa num `POST` da tela da app.
- O tipo sai de "Novo documento", de "Outro documento" no atendimento e dos modelos de texto. Quem o oferece é a app, por exemplo no encaixe `med_records.chart_actions`. Um modelo antigo do tipo continua na lista de modelos, para ser desativado, e não é mais oferecido.
- As páginas comuns de editar, emitir e substituir levam ao editor no `GET` e recusam o `POST` com 409, sem gravar. "Meus rascunhos", o prontuário, o atendimento e a página do documento apontam para o editor.
- A app continua a gravar por `draft_document`, `update_document`, `issue_document` e `replace_document`: o editor vale para as telas, não para o código dela.
- Com a app desativada (ou o tipo não registrado por nenhuma app), o rascunho fica só para leitura e `update_document`, `issue_document` e `replace_document` respondem `Conflict("app_inactive")`. O documento emitido continua lido, impresso, em PDF e conferido pelo selo.

`register_encounter_panel(EncounterPanel(code, label, template | url_name, order, visible, context))` e `register_document_panel(DocumentPanel(...))` estão **depreciadas desde 0.4.0 e saem na 0.5.0 (#178): use os [encaixes](#encaixes-do-prontuário) `med_records.encounter_panels` e `med_records.document_panels`.** Até lá, cada uma emite `DeprecationWarning` com o nome do encaixe e converte o DTO na contribuição equivalente: `<code>_encounter` ou `<code>_document` (um código pode ter painel nas duas páginas sem colisão), com o rótulo, a `order` e o `visible` do DTO; o `context(actor=..., encounter_id=...)` antigo roda sem a requisição (sem `context`, o template sai sem valores próprios); o código na página (`data-panel`, `PanelInfo.code`) continua `code`. Um painel de link (`url_name`) vira um painel desenhado por `med_records/templates/med_records/_panel_link.html`: "Abrir", para a rota da app com a organização e o `sysid` por posição, como antes. O template recebe o que o encaixe dá (`organization_id`, `slot`, `contribution`, o `sysid` e o mapeamento do `context`, sem conversão para texto), não mais `panel`. Só o `sysid` chega ao painel, nunca conteúdo clínico: o que ele mostra vem do serviço da app dona. `register_consumable_provider(code, provider)` oferece itens para registrar como consumidos no atendimento: `provider(*, actor)` devolve os `ConsumableItem(ref, label, unit)` que o ator pode escolher (até 200), autorizados pelo serviço da app dona. O atendimento guarda uma fotografia do item, e a assinatura publica `items_consumed` com a referência, nunca a descrição.

`record_read(actor=..., chart_id=..., target_app=..., target_table=..., target_id=..., action="read", via="")` (#183) grava na trilha de leitura do prontuário a leitura de conteúdo clínico da própria app (uma avaliação nutricional, um plano alimentar, o que uma contribuição de encaixe mostra), com a mesma origem e a mesma janela de 5 minutos das leituras do prontuário. A app autoriza a própria leitura e chama em seguida; o método autoriza pela leitura do prontuário (`NotFound` para prontuário ilegível, sem gravar), não devolve conteúdo e não lê nada da app. `target_app` é conferida pela pilha de chamadas, como nos registries: uma app não grava em nome de outra nem do prontuário (`Forbidden("foreign_app")`) e precisa estar ativa (`Unavailable`). `target_table` é uma tabela da própria app com `TableSpec` que autoriza as linhas; `action` é `read`, `print` ou `export`; `via` é um código interno curto (`slot:med_patients.header_highlights`), letras minúsculas, `_`, `:` e `.`, sem dado pessoal. Como as leituras deste serviço, grava mesmo com a organização só para leitura. A trilha mostra o nome da app e o rótulo da tabela (o `verbose_name` do modelo).

**Leitura das seções (#457).** `section_reading(section)` dá a seção que a app já leu (`SectionInfo`, de `encounter` ou `encounter_timeline`) como a página do atendimento a mostra: o rótulo da seção, as linhas preenchidas (`SectionLine(label, value)`, com a unidade, a opção escolhida, o CID-10, sim ou não e a data em dd/mm/aaaa), pela versão com que a seção foi gravada, e o texto livre. `record_kind_label(kind)` dá o rótulo do tipo de atendimento ou de documento. Um tipo que não está mais registrado sai com o próprio código. As duas só formatam: não consultam o banco, não autorizam e não gravam na trilha, o que fica com o método que entregou a seção.

**Catálogo de exames (#186).** `lab_markers`, `lab_panels` e `lab_ranges` dão o catálogo de referência (versão corrente) e o do arquivo clínico, autorizados pela leitura do arquivo; `lab_reference_range` escolhe a faixa de uma pessoa (gestação vence idade, que vence sexo; a faixa ativa do laboratório da clínica vence a do catálogo; regra completa em `docs/spec.md`, seção "Catálogo de exames"). O pedido e o resultado de exames (#187, #188) guardam o `marker_ref` e fotografam nome, unidade e faixa; um add-on que pede ou interpreta exames lê o catálogo por esses métodos, nunca pelas tabelas.

**Pedido de exames (#187).** `draft_lab_order` abre o rascunho do autor (do prontuário ou de um atendimento dele), `update_lab_order` muda a indicação clínica, `add_lab_order_items` acrescenta os marcadores de um painel (`panel_code`) e/ou marcadores avulsos (`marker_refs`), `remove_lab_order_item` tira um, e `issue_lab_order` emite: o texto canônico de `labs.lab_order_text` (itens agrupados por painel, na ordem em que entraram, e a indicação no fim; o mesmo pedido dá o mesmo texto) vira um documento `med_records.exam_request` por `draft_document` e `issue_document`, que publica `document_issued`, aparece entre os documentos e pode ser substituído e assinado como qualquer outro; o pedido grava a referência ao documento, é selado com os itens e publica `lab_order_issued`. `lab_orders` lista os cabeçalhos (sem indicação nem itens) e `lab_order` devolve o pedido, gravando a leitura ou a impressão na trilha (`view_lab_order`, `print_lab_order`).

**Resultados de exames (#188).** `draft_lab_results` abre o rascunho do autor para uma coleta (`collected_on`), avulso ou de um pedido emitido do mesmo prontuário (`order_id`: os marcadores do pedido aparecem em `pending` até receberem valor), com o laboratório (`lab_name`) e, opcionalmente, o laudo já anexado ao prontuário (`attachment_id`). O conjunto fotografa o sexo e a idade em meses na data da coleta, lidos de `PatientService().header` (sem data de nascimento, a idade fica vazia e só faixas sem idade se aplicam), e a gestação. `set_lab_result` grava o resultado de um marcador: `value` decimal (texto com vírgula ou ponto, `Decimal` ou inteiro, nunca `float`, até quatro casas), gravado em texto canônico com ponto, e/ou `value_text` (qualitativo ou observação); sem os dois, o resultado sai do conjunto. A faixa sugerida é a de `lab_reference_range` para as fotografias e o laboratório do conjunto, ou a escolhida em `range_choice` (outra faixa do marcador, `g:`/`a:`, ou `"none"`); os limites, o rótulo e a fonte são **copiados** no resultado, e a marcação (`low`, `normal`, `high`, `unknown`) compara o valor com essa cópia, então uma versão nova do catálogo ou uma faixa nova do laboratório nunca muda um resultado gravado. `confirm_lab_results` recusa o conjunto vazio (`Conflict("empty")`), sela o conjunto com os resultados e publica `lab_results_confirmed`. Confirmado, nada muda por serviço, modelo ou SQL; a correção é `supersede_lab_results`, um rascunho novo com `supersedes` que copia a coleta, as fotografias e os resultados; confirmado, o antigo traz `superseded_by_code` e sai de `lab_marker_history`. `lab_results` dá os cabeçalhos (sem valores, sem trilha); `lab_result_set` e `lab_marker_history` gravam `view_lab_results` na trilha.

**Exames na página do paciente (#189).** `lab_table` dá os resultados do prontuário como marcadores por coleta para a vista "Evolução" dos exames do prontuário: as `columns` (1 a 24) coletas mais recentes entre os conjuntos confirmados que nenhuma correção substituiu, da mais antiga para a mais recente, e uma linha por marcador (um do catálogo junta o mesmo código em todas as versões), por nome, com a célula de cada coluna (`LabCell` ou `None`), a tendência entre os dois últimos valores numéricos de todos os conjuntos (`up`, `down`, `stable` ou vazia) e a marcação do mais recente; `set_count` conta todos os conjuntos em uso. `lab_evolution` é `lab_marker_history` com o código, o nome e a unidade do marcador (a versão corrente de um do catálogo), para a página do gráfico. `lab_latest_summary` conta os resultados do conjunto confirmado mais recente e quantos estão fora da faixa (`low` ou `high`), sem nomear nenhum (`None` sem conjunto confirmado): é o destaque "Fora da faixa" da faixa clínica. Os três autorizam pela leitura do arquivo (`NotFound` para quem não lê) e gravam `view_lab_results` na trilha.

`register_pregnancy_status_provider(code, provider)` informa a gestação ativa: `provider(*, actor, patient_id, on)` autoriza pelo serviço da app que registra e devolve o trimestre na data `on` (`"t1"`, `"t2"`, `"t3"`) ou `None` (sem gestação ativa, ou o ator não lê). Em `draft_lab_results`, a resposta de um provedor de app ativa vence o `pregnancy` informado (o primeiro trimestre pela ordem dos códigos; todos `None` dá `none`); um provedor que falha ou devolve outra coisa é ignorado (no log, o código e o tipo do erro), e sem resposta vale o `pregnancy` informado. No sexo masculino a gestação é sempre `none`. Sem provedor ativo, a página pergunta o trimestre.

`register_document_note(code, provider)` acrescenta uma linha ao documento na emissão (#445): `provider(*, actor, patient_id, kind, encounter_id, issued_at)` decide pelo serviço da app que registra e devolve a linha ou `None`. Em `issue_document` (e na emissão da Prescrição, que usa a mesma), as linhas das apps ativas vão ao fim do texto, depois de uma linha em branco e antes do selo, pela ordem dos códigos, até três e sem repetir: aparecem no PDF e na verificação. A linha é texto da app, nunca dado do paciente: até 300 caracteres, sem quebra nem caractere de controle. Uma linha fora disso, ou um provedor que falha, fica de fora (no log, o código e o tipo do erro) e a emissão segue. É assim que a Telemedicina do Business diz que o documento foi emitido por telemedicina (Resolução CFM 2.314/2022, art. 13).

`register_lab_scope(code, scope)` limita o que um ator pode pedir: `scope(*, actor)` decide pelo serviço da app que registra e devolve `LabScope(markers, panels)`, conjuntos (`frozenset`) de códigos de marcador (do catálogo ou do arquivo) e de painel, `None` para "tudo". Vale em `add_lab_order_items` (o painel e cada marcador) e de novo em `issue_lab_order` (cada item e o painel que o trouxe); fora do escopo, `Forbidden("lab_scope")`, sem gravar nada e sem nomear o exame. Com mais de uma regra de apps ativas, vale a interseção: uma regra só restringe. Uma regra que falha ou devolve outra coisa não deixa pedir nada (falha fechada, no log só o código e o tipo do erro). Sem regra, a única restrição é a do conselho na emissão.

`encounter_panels` e `document_panels` autorizam pela leitura do arquivo (quem não lê recebe `NotFound`, e a página, 404) e listam as contribuições aos encaixes `med_records.encounter_panels` e `med_records.document_panels` com o filtro do núcleo (apps ativas na organização, porta e `visible`), cada uma com os pares que o `context` dela devolve, rodado sem a requisição; um `visible` ou `context` que falha, ou um `context` sem nada a mostrar, deixa só aquele painel de fora e vai para o log pelo código e pelo tipo do erro. Um painel de link de `register_document_panel` sai com `url_name` e `template` vazio, como antes. As páginas não usam esses métodos: rodam os encaixes pelo núcleo.

## Encaixes do prontuário

As telas do prontuário declaram doze encaixes do núcleo ([encaixes de interface](https://github.com/alaorneto/skeleton/blob/v0.44.0/docs/extending.md#encaixes-de-interface), #176) onde o médico decide. Outra app contribui com `contribute(SlotContribution(slot="med_records.<nome>", ...))` no `ready()` dela, só pelo nome do encaixe, sem importar esta app; o núcleo mostra a contribuição só com as duas apps ativas na organização, para quem passa na porta e no `visible`, e roda cada `context` isolado no contexto da requisição. Nome, tipo e sujeito são contrato público desta app: renomear exige depreciação e versão *major*.

| Encaixe | Tipo | Sujeito | Limite | Onde aparece |
|---|---|---|---|---|
| `med_records.clinical_highlights` | `highlight` | `patient_id`, `chart_id` | 6 | Na faixa clínica, depois das alergias, na mesma região: editor e página do atendimento, editor do documento, alergias e medicamentos |
| `med_records.chart_overview` | `panel` | `patient_id`, `chart_id` | 6 | Aba Prontuário, acima da lista de atendimentos (só com prontuário aberto no arquivo escolhido) |
| `med_records.encounter_draft_actions` | `action` | `patient_id`, `chart_id`, `encounter_id` | 6 | Barra de ações do editor do atendimento em rascunho, só para o autor |
| `med_records.work_tabs` | `tab` | `organization_id` | 3 | Abas do Prontuário, entre "Exames novos" e "Modelos" (#464) |
| `med_records.drafts` | `panel` | `organization_id` | 4 | "Meus rascunhos", depois dos rascunhos do prontuário (#464) |
| `med_records.template_tabs` | `tab` | `organization_id` | 3 | Aba "Modelos", vista ao lado de "Atendimentos e documentos" (#464) |
| `med_records.chart_actions` | `action` | `patient_id`, `chart_id` | 4 | Cabeçalho da aba Prontuário, só para quem escreve nele (#464); só links |
| `med_records.encounter_draft_panels` | `panel` | `patient_id`, `chart_id`, `encounter_id` | 6 | Coluna ao lado do editor do atendimento em rascunho, só para o autor (#464) |
| `med_records.sign_review` | `panel` | `encounter_id` | 6 | Conferência antes de assinar, em "Vai junto" (#464) |
| `med_records.encounter_panels` | `panel` | `encounter_id` | 12 | Página do atendimento assinado, por `order` (substitui `register_encounter_panel`) |
| `med_records.document_panels` | `panel` | `document_id` | 12 | Página do documento emitido, por `order` (substitui `register_document_panel`) |
| `med_records.report_panels` | `panel` | `report_id` | 12 | Página do laudo emitido, por `order` (#359): o painel lê o laudo pelo `RecordsService().report`, que devolve `NotFound` ao rascunho de outro |

- **Sujeito:** só `sysid` (`UUID`). As telas já exigem a leitura do prontuário (quem não lê recebe 404, a recepção inclusive), mas a contribuição autoriza o que mostra pelo serviço da própria app (default deny) e grava na trilha a leitura de conteúdo clínico dela por `record_read`. Nenhum dado pessoal ou de saúde vai para URL, título ou log; os links levam a organização e o `sysid`.
- **Destaques** saem com os indicadores do núcleo dentro da faixa clínica ("Paciente e alergias"), depois das alergias, que continuam primeiro e com os tokens de perigo. **Visão do prontuário** e **ações do rascunho** saem com os componentes do núcleo (cartão com o rótulo como título; botão secundário na barra do cabeçalho, link com `method="get"` ou formulário com CSRF com `method="post"`). A rota de uma ação recebe `organization_id`, `patient_id`, `chart_id` e `encounter_id` e reautoriza.
- **Ações do rascunho:** o editor só desenha o encaixe para o autor do rascunho (`EncounterInfo.writable`); outro leitor do arquivo é levado à página do atendimento, que não tem o encaixe, e o atendimento assinado também não.
- **Painéis do atendimento e do documento** ficam na moldura da página (`data-panel` com o nome da contribuição, ou o código do DTO de um registry depreciado), por `order` e depois pelo nome; o template recebe o mapeamento do `context`, `organization_id`, `slot`, `contribution` e o `encounter_id` (ou `document_id`). Rascunho não tem painel.
- **Impressão:** a impressão do atendimento e do documento não leva a faixa nem nenhum encaixe.
- **Falha:** uma contribuição recusada, que lança ou que devolve fora do tipo some sem derrubar a tela; o formulário do editor continua funcionando sem JavaScript.

## Contribuições a outras apps

Registradas no `ready()`: a guarda de retenção `med_records.retention`, o passo de configuração `med_records.archives`, a aba `med_records.chart` (30; os exames são vistas dentro dela desde #464), o painel `med_records.allergies`, a ação `med_records.open_chart_action` e o painel de privacidade `med_records.reads` (#461; com `visible`, nos encaixes `med_patients.tabs`, `med_patients.summary`, `med_patients.actions` e `med_patients.privacy`), a linha `med_records.home_new_exams` do início (`med_patients.home_to_finish`, 20, #464), o destaque `med_records.labs_out_of_range` ("Fora da faixa", 50, #189) no encaixe do próprio prontuário `med_records.clinical_highlights`, a linha do tempo e o relatório do titular `med_records.records` de `med_patients` (com "Exames pedidos" e "Resultados lançados" na linha do tempo e data, código e situação dos pedidos e conjuntos no relatório, #189), as ações `med_records.attend` ("Atender", 10) e `med_records.resume` ("Continuar atendimento", 10, #199) no encaixe `med_scheduling.appointment_actions` (#177), com `visible` pela situação da consulta (chegou ou em atendimento), lida pelo `SchedulingService`, e pelo rascunho do ator para a consulta (`appointment_drafts`: sem ele "Atender", com ele "Continuar atendimento", as duas para a rota `attend`), e o aviso `med_records.open_draft` em `register_completion_warning` da agenda (#199: a situação "há atendimento em rascunho", com o link `appointment_draft` só para o autor).

## API REST

As rotas de `/api/v1/o/<org>/apps/med_records/` estão em `docs/spec.md` (seção "API REST").

## Histórico de versões
| Versão | Mudança |
|---|---|
| 0.1.0 | Primeira versão |
| 0.2.0 | Painéis de outras apps no atendimento assinado e no documento emitido (`register_encounter_panel`, `register_document_panel`, `encounter_panels`, `document_panels`, `PanelInfo`); itens consumidos no atendimento (`register_consumable_provider`, `ConsumableItem`, `consumable_items`, `add_consumption`, `remove_consumption`, `ConsumptionInput`, `ConsumptionInfo`, `ConsumableOption`, `consumption` no fim de `EncounterInfo`, com padrão, e o evento `items_consumed`); entrada e histórico do prontuário (#133): `my_drafts` e `DraftInfo` (os rascunhos do ator), `encounter_history` e `EncounterLine` (tipos de seção e queixa principal de cada atendimento, com a leitura na trilha) |
| 0.4.0 | Leitura de conteúdo clínico de outra app na trilha do prontuário (#183): `record_read`; `target_app`, `via`, `target_app_name` e `target_table_label` no fim de `AccessLogEntry`, com padrão |
| 0.4.0 | Encaixes do prontuário (#176): `med_records.clinical_highlights`, `med_records.chart_overview`, `med_records.encounter_draft_actions`, `med_records.encounter_panels` e `med_records.document_panels`; as páginas do atendimento assinado e do documento emitido desenham os painéis dos encaixes junto com os de `register_encounter_panel` e `register_document_panel` |
| 0.4.0 | Catálogo de exames (#186): `lab_markers`, `lab_panels`, `lab_ranges`, `lab_reference_range`, `create_lab_marker`, `update_lab_marker`, `create_lab_range`, `update_lab_range`, `create_lab_panel`, `update_lab_panel` e os DTOs `LabMarkerInfo`, `LabRangeInfo` e `LabPanelInfo`; marcadores por `marker_ref` opaco (`g:<sysid>` do catálogo de referência, `a:<sysid>` do arquivo) |
| 0.4.0 | Pedido de exames (#187): `draft_lab_order`, `update_lab_order`, `add_lab_order_items`, `remove_lab_order_item`, `issue_lab_order`, `lab_orders`, `lab_order`, os DTOs `LabOrderHeader`, `LabOrderItemInfo`, `LabOrderInfo` e `LabScope`, o registry `register_lab_scope` e o evento `lab_order_issued` |
| 0.4.0 | Resultados de exames (#188): `draft_lab_results`, `set_lab_result`, `confirm_lab_results`, `supersede_lab_results`, `lab_results`, `lab_result_set`, `lab_marker_history`, os DTOs `LabResultSetHeader`, `LabResultInfo`, `LabResultSetInfo` e `LabPoint`, o registry `register_pregnancy_status_provider` e o evento `lab_results_confirmed` |
| 0.4.0 | Exames na página do paciente (#189): `lab_table`, `lab_evolution`, `lab_latest_summary` e os DTOs `LabCell`, `LabTableColumn`, `LabTableRow`, `LabTable`, `LabEvolution` e `LabSetSummary`; a aba `med_records.labs` e o destaque `med_records.labs_out_of_range` |
| 0.5.0 | Rascunho ligado à consulta (#199): `appointment_drafts` e `AppointmentDrafts`; `start_encounter(kind=None)` (o novo padrão) tira o tipo do tipo de atendimento da consulta, e o rascunho já leva `author_name` e `author_council` da ficha do autor; o tipo `assessment` ("Avaliação") em `Encounter.kind`, que `encounter_signed` também pode publicar |
| 0.5.0 | Aviso de alergia na emissão (#198): `document_allergy_alerts`; `issue_document(confirmed_allergy_ids=())`, com padrão, e `Conflict("allergy")`; `allergy_confirmed` no fim de `DocumentHeader`, com padrão |
| 0.5.0 | Revisão e arestas dos exames (#201): `discard_lab_order` e a situação `discarded` do pedido (fora de `lab_orders`); `set_ids`, `set_codes` e `lab_name` no fim de `LabTableColumn` (coletas do mesmo dia numa coluna) e `panel_code` e `panel_name` no fim de `LabTableRow` (o grupo da linha), com padrão |
| 0.5.0 | Trilha de leitura (#202): `can_read_access_log` no fim de `ChartInfo`, com padrão, em `chart`, `charts_for_patient` e `open_chart`; `access_log` passa a aceitar também o dono do arquivo (ADR-007) |
| 0.12.0 | Busca global (#315): `charted_patients`, quais de até 200 pacientes têm prontuário num arquivo que o ator lê clinicamente, sem abrir prontuário nem gravar na trilha; o provedor `med_records.charts` fica em `search.py`, fora do contrato |
| 0.13.0 | Exames da TUSS (#353): `search_lab_exams` (código ou palavras, `LabExamInfo` com `ref` `t:<código>`) e `exam_codes` em `add_lab_order_items` (o item leva o código TUSS e o termo "(TUSS <código>)"; resultado segue por marcador) |; linha do tempo (#354): `encounter_timeline`, os atendimentos com as seções, 20 por página, numa leitura só e com a trilha de cada um; laudos de exame (#356): modelos (`report_templates`, `report_template`, `add_report_template`, `update_report_template` com versão nova, `deactivate_report_template`; registry `register_report_template`), laudo (`draft_report`, `update_report`, `issue_report` com o evento `report_issued`, `discard_report`, `rectify_report`, `report`, `reports`, `report_panels` e o encaixe `med_records.report_panels`), fila (`pending_reports`, `pending_report_count`) e PDF (`issue_report_pdf`, `report_pdfs`, `report_pdf_url`)
| 0.19.0 | PDF do atendimento assinado e do documento emitido (#402): `issue_encounter_pdf`, `encounter_pdfs`, `encounter_pdf_url`, `issue_document_pdf`, `document_pdfs`, `document_pdf_url` e o DTO `PdfInfo`, no formato dos do laudo; os modelos de documento `io.medvita.records.atendimento` e `io.medvita.records.documento` e a política de documentos das tabelas `med_records.encounter` e `med_records.clinicaldocument` (emissão pela leitura) |
| 0.24.0 | Documentos no portal (#424): `portal_documents` e `portal_document_url` (`allow_external`, escopo `documents` do vínculo), o DTO `PortalDocument` (sem o texto), o leitor externo da tabela `med_records.clinicaldocument` (o documento emitido e não substituído de paciente ligado, perguntado a cada download) e a origem `portal` da trilha (`AccessLog.Origin.PORTAL`) |
| 0.25.0 | Equipamentos (#433): `consumption_notice` e `ConsumptionNotice`, só em `system_context`, para o consumidor de `items_consumed`: o atendimento, a consulta, o profissional dela, o autor e a data, nunca o paciente nem o rótulo |
| 0.28.0 | Nota da app no documento emitido (#445): `register_document_note` |
| 0.29.0 | Leitura pronta das seções (#457): `section_reading`, `record_kind_label` e os DTOs `SectionReading` e `SectionLine` |
| 0.4.0 | Depreciados (#178), saem na 0.5.0: `register_encounter_panel` (use `med_records.encounter_panels`) e `register_document_panel` (use `med_records.document_panels`), que viram envelopes do encaixe com `DeprecationWarning`; `encounter_panels` e `document_panels` passam a listar só os encaixes, e o template de um painel não recebe mais `panel` |
| 0.32.0 | Exames que chegaram (#464): `new_lab_results`, `ordered_lab_results`, `mark_lab_results_seen`, `lab_previous_results` e `lab_order_results`, os DTOs `NewLabResults`, `OrderedLabResults` e `LabOrderResult`; `order_code`, `ordered_by_actor` e `seen_at` no fim de `LabResultSetInfo`, com padrão; a notificação `med_records.lab_results_ready` a quem pediu o exame. Rotina: `previous_encounter` (o atendimento assinado anterior), `access_log_people` e os filtros `person_id` e `since` de `access_log`, `updated_at` no fim de `EncounterHeader`, com padrão. Encaixes `med_records.work_tabs`, `med_records.drafts`, `med_records.template_tabs`, `med_records.chart_actions`, `med_records.encounter_draft_panels` e `med_records.sign_review`. Evento `med_records.document_pdf_requested`, para quem espera o PDF do documento. Editor próprio (#477): `editor` no fim de `DocumentKind`, com padrão, `document_header` (o cabeçalho de um documento, sem o texto nem leitura na trilha) e `Conflict("app_inactive")` ao gravar um documento de um tipo com editor cuja app está desativada |
