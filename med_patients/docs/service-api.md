# API de serviços: Pacientes

Referência de `PatientService` (`applications.med_patients.service_api`). O contrato geral está na [API de serviços do núcleo](https://github.com/alaorneto/skeleton/blob/v0.45.0/docs/service-api.md).

## Visão geral

`PatientService` dá às outras apps e às superfícies desta app o cadastro de pacientes da organização atual, com a autorização do ator do contexto. Todos os métodos exigem a app ativa (`Unavailable`), contexto de organização aberto pelo chamador e `actor` igual ao ator do contexto (`Forbidden`, código `actor_mismatch`). Comandos rodam num savepoint da transação do chamador: um erro não deixa nada gravado. Paciente inexistente, de outra organização ou ilegível respondem o mesmo `NotFound`.

Para listar pacientes de outra app, use `PatientSummary` (`summary`, `summaries`, `search`): ele não traz contato, documento nem endereço. Para avisar o paciente de um job ou consumidor, use os [métodos de aviso](#avisos-ao-paciente-em-contexto-de-sistema). Para o cabeçalho de uma página do paciente, use `PatientHeader` (`header`) com o template `med_patients/templates/med_patients/_patient_header.html`, que já desenha os destaques e os avisos dos encaixes. `PatientInfo` (`get`) é para a tela do cadastro. Para pôr algo na página do paciente, contribua nos [encaixes](#encaixes-da-página-do-paciente).

## Dependência

`app_id`: `io.medvita.patients`. Faixa no manifesto do consumidor: a versão corrente da suíte, `>=0.1.0,<0.2.0` na primeira linha. Importe só o módulo `service_api` desta app.

<!-- BEGIN GENERATED: tools/service_reference.py -->

## Serviços

### `PatientService`

#### `add_coverage(*, actor, patient_id, data, idempotency_key=None) -> CoverageInfo`

Add a health plan card to a patient; marking it primary unmarks the previous primary one.

- **Autorização:** alteração no cadastro do paciente.
- **Erros:** NotFound; Forbidden se só lê; InvalidInput com o nome do campo; Conflict("processing_restricted", "anonymized").
- **Efeitos:** grava o convênio (e desmarca o principal anterior) na mesma transação; a mesma chave do mesmo ator devolve o já criado.

#### `add_guardian(*, actor, patient_id, data, idempotency_key=None) -> GuardianInfo`

Add a guardian or contact person to a patient.

- **Autorização:** alteração no cadastro do paciente.
- **Erros:** NotFound; Forbidden se só lê; InvalidInput com o nome do campo; Conflict("processing_restricted", "anonymized").
- **Efeitos:** grava o responsável; a mesma chave do mesmo ator devolve o já criado.

#### `anonymization_holds(*, actor, patient_id) -> tuple[RetentionHold, ...]`

``anonymization_vetoes`` with the day each guard stops vetoing (#461), the longest one first.

- **Autorização:** ``manage_access`` no cadastro.
- **Erros:** NotFound para paciente ilegível; Forbidden para quem lê sem gerir o acesso.
- **Efeitos:** nenhum.

#### `anonymization_vetoes(*, actor, patient_id) -> tuple[str, ...]`

The reasons the retention guards give today to refuse anonymizing a patient (empty: none vetoes).

- **Autorização:** ``manage_access`` no cadastro.
- **Erros:** NotFound para paciente ilegível; Forbidden para quem lê sem gerir o acesso.
- **Efeitos:** nenhum.

#### `anonymize(*, actor, patient_id, expected_revision) -> PatientInfo`

Erase the identification of a patient for good, when no retention guard vetoes, with CAS.

- **Autorização:** ``manage_access`` no cadastro.
- **Erros:** NotFound; Forbidden; Conflict("stale_revision", "anonymized"); Conflict("retention", motivo) quando uma guarda veta.
- **Efeitos:** grava o cadastro anonimizado e as exclusões lógicas; nenhum evento de domínio.

#### `apply_import(*, actor, batch_id, expected_revision) -> ImportStatus`

Create the patients of a validated batch, by jobs of 200 rows, with CAS.

- **Autorização:** alteração no cadastro do lote (conferida de novo por cada job).
- **Erros:** NotFound; Forbidden; Conflict("stale_revision"); Conflict("import_state") fora de "validado".
- **Efeitos:** muda a situação para "importando" e enfileira o primeiro job.

#### `birthday_patients(*, actor, month, day=None, year=None, cursor=None, page_size=100) -> Page[UUID]`

The ids of the patients born on ``day`` of ``month`` (the whole month without ``day``) (#301).

- **Autorização:** só em ``system_context`` (``actor=None``): é uma lista para avisos, não uma busca.
- **Erros:** Forbidden com um ator; InvalidInput para mês, dia, ano, cursor ou página inválidos.
- **Efeitos:** nenhum.

#### `consent_purposes(*, actor) -> tuple[ConsentPurposeInfo, ...]`

Consent purposes declared by the apps active in the organization.

- **Autorização:** vínculo ativo do ator.
- **Erros:** nenhum além do contrato.
- **Efeitos:** nenhum.

#### `consents(*, actor, patient_id) -> tuple[ConsentInfo, ...]`

Every consent of a patient, granted and revoked, the most recent first.

- **Autorização:** leitura do cadastro do paciente.
- **Erros:** NotFound para paciente inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `consents_in_portal(*, actor, patient_id) -> tuple[ConsentInfo, ...]`

The consents of a patient the person acts for, the most recent first (#419).

- **Autorização:** só no portal, pelo vínculo do paciente (``register_portal_patients``).
- **Erros:** Forbidden fora do portal; NotFound para paciente não ligado à pessoa.
- **Efeitos:** nenhum.

#### `contact_for(*, actor, patient_id, purpose) -> PatientContact`

Whether a notice of ``purpose`` may go to the patient, and by which channel and contact (#294).

- **Autorização:** leitura do cadastro do paciente; ``actor=None`` em ``system_context`` (um job ou consumidor), com o paciente vivo na organização do contexto.
- **Erros:** NotFound para paciente inexistente, de outra organização ou ilegível; InvalidInput para finalidade não registrada ou de app desativada.
- **Efeitos:** nenhum.

#### `coverage(*, actor, coverage_id) -> CoverageInfo`

One health plan card by its id: the card an appointment was booked by (#450).

- **Autorização:** leitura do cadastro do paciente; ``actor=None`` em ``system_context``.
- **Erros:** NotFound para carteirinha inexistente, removida, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `coverage_names(*, actor, coverage_ids) -> tuple[CoverageName, ...]`

The operator and the plan of up to 200 cards in one read, in the order asked (alaorneto/medvita-core#465).

- **Autorização:** leitura do cadastro de cada paciente.
- **Erros:** InvalidInput para mais de 200 identificadores ou identificador inválido.
- **Efeitos:** nenhum.

#### `coverages(*, actor, patient_id) -> tuple[CoverageInfo, ...]`

Health plan cards of a patient, the primary one first.

- **Autorização:** leitura do cadastro do paciente.
- **Erros:** NotFound para paciente inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `coverages_by_id(*, actor, coverage_ids) -> tuple[CoverageInfo, ...]`

Up to 200 health plan cards by id in one read (#462): the cards the appointments of a day were booked by.

- **Autorização:** leitura do cadastro de cada paciente.
- **Erros:** InvalidInput para mais de 200 identificadores ou identificador inválido.
- **Efeitos:** nenhum.

#### `create(*, actor, data, registry_id=None, idempotency_key=None) -> PatientInfo`

Register a patient in a registry (the default one when not given).

- **Autorização:** alteração (``update``) no cadastro.
- **Erros:** NotFound para cadastro inexistente ou ilegível; Forbidden se só lê o cadastro; InvalidInput com o nome do campo inválido (nunca o valor); Conflict("integrity_conflict") para CPF já cadastrado entre os vivos.
- **Efeitos:** valida tudo, depois tira o código da sequência sem lacunas, grava o paciente e publica ``med_patients.patient_created``. A mesma chave do mesmo ator devolve o paciente já criado.

#### `data_report(*, actor, patient_id) -> PatientDataReport`

Everything the suite keeps about a patient, for the data subject (LGPD art. 18).

- **Autorização:** ``manage_access`` no cadastro (permissão de tabela mais dono ou administrador).
- **Erros:** NotFound para paciente ilegível; Forbidden para quem lê sem gerir o acesso.
- **Efeitos:** registra no log estruturado que o relatório foi gerado (sem nome nem dados).

#### `delete(*, actor, patient_id, expected_revision) -> None`

Delete a patient (tombstone), with CAS; guardians, coverages and consents disappear with it.

- **Autorização:** alteração no cadastro do paciente.
- **Erros:** NotFound; Forbidden; Conflict("stale_revision"); Conflict("retention", motivo) quando uma guarda de retenção registrada veta; Conflict("live_references") quando registros de outras apps ainda apontam para o paciente.
- **Efeitos:** exclusão lógica; os dados continuam no banco e voltam com ``restore``.

#### `find_duplicates(*, actor, cpf='', full_name='', birth_date=None) -> tuple[PatientSummary, ...]`

Live patients that look like the same person: same CPF, or same name and birth date.

- **Autorização:** leitura do cadastro de cada paciente.
- **Erros:** nenhum além do contrato.
- **Efeitos:** nenhum.

#### `get(*, actor, patient_id) -> PatientInfo`

Everything the app keeps about one patient.

- **Autorização:** leitura do cadastro do paciente.
- **Erros:** NotFound para paciente inexistente, de outra organização ou ilegível (a mesma resposta).
- **Efeitos:** nenhum.

#### `grant_consent(*, actor, patient_id, purpose, collected_via, term_version='', evidence_note='', idempotency_key) -> ConsentInfo`

Record a granted consent for a purpose; the digitized term goes as an attachment of it.

- **Autorização:** alteração no cadastro do paciente.
- **Erros:** NotFound; Forbidden se só lê; InvalidInput para finalidade não registrada (ou de app desativada) e forma de coleta desconhecida; Conflict("already_granted") com um consentimento vivo para a mesma finalidade; Conflict("processing_restricted", "anonymized").
- **Efeitos:** grava o consentimento e publica ``med_patients.consent_changed``; a mesma chave do mesmo ator devolve o já criado.

#### `grant_consent_by_patient(*, actor, patient_id, purpose, term_version='') -> ConsentInfo`

Record the consent the patient gave through a link (#300), ``collected_via="link"``.

- **Autorização:** só em ``system_context`` (``actor=None``), com o paciente vivo na organização.
- **Erros:** Forbidden com um ator; NotFound para paciente inexistente ou de outra organização; InvalidInput para finalidade não registrada ou termo longo; Conflict("anonymized", "processing_restricted").
- **Efeitos:** grava o consentimento e publica ``med_patients.consent_changed``.

#### `grant_consent_in_portal(*, actor, patient_id, purpose, term_version='', evidence_note='') -> ConsentInfo`

Record the consent the person accepted in the portal for a linked patient (#419), ``collected_via="portal"``.

- **Autorização:** só no portal, pelo vínculo do paciente.
- **Erros:** Forbidden fora do portal; NotFound para paciente não ligado à pessoa; InvalidInput para finalidade não registrada ou texto longo; Conflict("anonymized", "processing_restricted").
- **Efeitos:** grava o consentimento (e revoga o vivo de outra versão) e publica ``med_patients.consent_changed`` com a pessoa externa como ator.

#### `guardians(*, actor, patient_id) -> tuple[GuardianInfo, ...]`

Guardians and contact people of a patient, in the order they were added.

- **Autorização:** leitura do cadastro do paciente.
- **Erros:** NotFound para paciente inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `has_consent(*, actor, patient_id, purpose) -> bool`

Whether the patient has a live granted consent for the purpose.

- **Autorização:** leitura do cadastro do paciente.
- **Erros:** NotFound para paciente inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `header(*, actor, patient_id) -> PatientHeader`

The header of the patient pages of every app: name, code, age, sex, status and the warnings.

- **Autorização:** leitura do cadastro do paciente.
- **Erros:** NotFound para paciente inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `import_status(*, actor, batch_id) -> ImportStatus`

The state, counts and report of one import.

- **Autorização:** leitura do cadastro do lote.
- **Erros:** NotFound para lote inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `imports(*, actor) -> tuple[ImportStatus, ...]`

The 50 most recent imports the actor reads.

- **Autorização:** leitura do cadastro de cada lote.
- **Erros:** nenhum além do contrato.
- **Efeitos:** nenhum.

#### `lookup(*, actor, query='', status=None, cursor=None, page_size=25) -> PatientLookup`

The registry's search page (#220): ``search`` with what confirms the person on the phone.

- **Autorização:** leitura do cadastro de cada paciente (e dos responsáveis dele, junto).
- **Erros:** como ``search``.
- **Efeitos:** nenhum.

#### `manages_privacy(*, actor, patient_id) -> bool`

Whether the actor opens the privacy page of the patient: who manages the access to the registry (#461).

- **Autorização:** leitura do cadastro do paciente.
- **Erros:** NotFound para paciente inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `map_import(*, actor, batch_id, mapping, expected_revision) -> ImportStatus`

Say which column feeds which patient field, with CAS, and queue the validation of every row.

- **Autorização:** alteração no cadastro do lote.
- **Erros:** NotFound; Forbidden; InvalidInput para coluna inexistente, campo que não é de ``PatientInput``, campo repetido ou ``full_name`` sem coluna; Conflict("stale_revision"); Conflict("import_state") fora de "enviado" ou "validado".
- **Efeitos:** grava o mapeamento e enfileira o job de validação (situação "validando").

#### `notice_candidates(*, actor, patient_ids) -> tuple[UUID, ...]`

Of ``patient_ids``, the patients a notice may consider (#301): alive, active, not restricted.

- **Autorização:** leitura do cadastro; ``actor=None`` em ``system_context``.
- **Erros:** InvalidInput para identificador inválido ou mais de 200.
- **Efeitos:** nenhum.

#### `notice_route(*, actor, patient_id, purpose) -> NoticeRoute`

Whether ``send_notice`` would reach the patient now and by which channel (#462): a page says it before asking.

- **Autorização:** leitura do cadastro do paciente.
- **Erros:** NotFound para paciente ilegível; InvalidInput para finalidade não registrada ou de app desativada.
- **Efeitos:** nenhum. Nunca devolve o contato.

#### `page_actions(*, actor, patient_id) -> tuple[PatientActionInfo, ...]`

What the apps offer to do next with the patient, in order (#461); the first is the main action.

- **Autorização:** leitura do cadastro do paciente; cada ação autoriza o que faz.
- **Erros:** NotFound para paciente inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `page_tabs(*, actor, patient_id) -> tuple[PatientSectionInfo, ...]`

Every tab of the patient page, by use (#136): Resumo first (``order`` 0), the sections of active apps by their ``order`` (the suite's Consultas 20, Prontuário 30, Financeiro 40), then the app's own Cadastro (50); a section of a higher ``order`` comes after it. The other pages of the registration are views inside a tab, never tabs of the row (#149, #461): Linha do tempo in Resumo; Responsáveis, Convênios, Consentimentos and Privacidade in Cadastro. A page of another app renders the same navigation from it (the route of each tab receives ``org`` and ``patient_id``). A section with ``visible`` shows only when it answers ``True`` for the actor and the patient.

- **Autorização:** leitura do cadastro do paciente.
- **Erros:** NotFound para paciente inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `patient_sections(*, actor) -> tuple[PatientSectionInfo, ...]`

Tabs and shortcuts other apps add to the patient page, in order; only active apps.

- **Autorização:** vínculo ativo do ator; cada aba autoriza a própria página.
- **Erros:** nenhum além do contrato.
- **Efeitos:** nenhum.

#### `phones(*, actor, patient_ids) -> tuple[PatientPhone, ...]`

The phone of up to 200 patients, for a list where the clinic calls them (#462), in the order asked.

- **Autorização:** leitura do cadastro de cada paciente.
- **Erros:** InvalidInput para mais de 200 identificadores ou identificador inválido.
- **Efeitos:** nenhum.

#### `portal_guardians(*, actor, patient_id) -> tuple[PortalGuardian, ...]`

In the portal (#423): the guardians of a patient the person acts for, by name, no contact.

- **Autorização:** só no portal, pela ligação da app do portal com o escopo ``act``.
- **Erros:** Forbidden fora do portal; NotFound para paciente que a pessoa não representa.
- **Efeitos:** nenhum.

#### `portal_patients(*, actor, scope='') -> tuple[PatientSummary, ...]`

The patients the external person of the portal acts for: the ones the app that admitted the person linked to the access (``register_portal_patients``), live and in the organization.

- **Autorização:** só no portal, pela ligação da app que admitiu a pessoa.
- **Erros:** Forbidden fora do portal; NotFound sem acesso externo ativo; InvalidInput para escopo desconhecido.
- **Efeitos:** nenhum.

#### `recognize_patient(*, actor, cpf, birth_date) -> UUID | None`

The patient who identified with the CPF and the birth date at a kiosk (#437), or ``None``.

- **Autorização:** só em ``system_context`` (``actor=None``).
- **Erros:** Forbidden com um ator.
- **Efeitos:** nenhum.

#### `recognize_phone(*, actor, phone) -> UUID | None`

The patient whose phone wrote to the clinic (#439), or ``None``.

- **Autorização:** só em ``system_context`` (``actor=None``).
- **Erros:** Forbidden com um ator.
- **Efeitos:** nenhum.

#### `recognize_portal_patient(*, actor, email, birth_date) -> UUID | None`

The patient a self signup to the portal is (#429): the registry's email and birth date, or ``None``.

- **Autorização:** só em ``system_context`` (``actor=None``).
- **Erros:** Forbidden com um ator.
- **Efeitos:** nenhum.

#### `registries(*, actor) -> tuple[RegistryInfo, ...]`

Patient registries the actor reads, the default one first.

- **Autorização:** TablePermission read em med_patients.patientregistry e leitura de cada cadastro.
- **Erros:** Forbidden sem a permissão de tabela; Unavailable com a app desativada.
- **Efeitos:** nenhum.

#### `remove_coverage(*, actor, coverage_id, expected_revision) -> None`

Remove a health plan card (tombstone), with CAS.

- **Autorização:** alteração no cadastro do paciente.
- **Erros:** NotFound; Forbidden; Conflict("stale_revision", "processing_restricted", "anonymized").
- **Efeitos:** exclusão lógica do convênio.

#### `remove_guardian(*, actor, guardian_id, expected_revision) -> None`

Remove a guardian (tombstone), with CAS.

- **Autorização:** alteração no cadastro do paciente.
- **Erros:** NotFound; Forbidden; Conflict("stale_revision", "processing_restricted", "anonymized").
- **Efeitos:** exclusão lógica do responsável.

#### `restore(*, actor, patient_id, expected_revision) -> PatientInfo`

Bring back a deleted patient with the same identifier, code and data, with CAS.

- **Autorização:** alteração no cadastro do paciente (o cadastro precisa estar vivo).
- **Erros:** NotFound para paciente inexistente, vivo-ilegível ou de outra organização; Conflict("stale_revision"); Conflict("integrity_conflict") quando o CPF já voltou a ser de outro paciente vivo.
- **Efeitos:** desfaz a exclusão lógica; responsáveis, convênios e consentimentos voltam junto.

#### `restrict_processing(*, actor, patient_id, restricted, expected_revision) -> PatientInfo`

Restrict (or lift the restriction on) the processing of a patient's data, with CAS.

- **Autorização:** ``manage_access`` no cadastro.
- **Erros:** NotFound; Forbidden; InvalidInput; Conflict("stale_revision", "anonymized").
- **Efeitos:** grava a marcação (auditada pelo núcleo).

#### `revoke_consent(*, actor, consent_id, expected_revision) -> ConsentInfo`

Revoke a granted consent, with CAS; the row stays, with the revocation time.

- **Autorização:** alteração no cadastro do paciente.
- **Erros:** NotFound; Forbidden; Conflict("stale_revision"); Conflict("already_revoked").
- **Efeitos:** grava a revogação e publica ``med_patients.consent_changed``.

#### `revoke_consent_by_patient(*, actor, patient_id, purpose) -> ConsentInfo`

Revoke, through a link the patient opened (#300), the live consent of a purpose.

- **Autorização:** só em ``system_context`` (``actor=None``), com o paciente vivo na organização.
- **Erros:** Forbidden com um ator; NotFound para paciente inexistente ou de outra organização; InvalidInput para finalidade não registrada; Conflict("anonymized"); Conflict("not_granted") sem consentimento vivo para a finalidade.
- **Efeitos:** grava a revogação e publica ``med_patients.consent_changed``.

#### `search(*, actor, query='', status=None, cursor=None, page_size=25) -> Page[PatientSummary]`

Patients the actor reads, by name order, filtered by a free-text query and a status.

- **Autorização:** leitura do cadastro de cada paciente.
- **Erros:** InvalidInput para situação desconhecida, cursor ou tamanho de página inválidos; Forbidden sem a permissão de tabela do cadastro.
- **Efeitos:** nenhum.

#### `send_notice(*, actor, patient_id, purpose, text, idempotency_key) -> NoticeResult`

Queue a utility notice on the preferred channel, rechecking contact and consent on every call (#409).

- **Autorização:** leitura do cadastro como em ``contact_for``, inclusive em contexto de sistema com ``actor=None``. Só finalidades de aviso de utilidade.
- **Erros:** NotFound para paciente ilegível, InvalidInput para finalidade, texto ou chave inválidos, Conflict("idempotency_mismatch") para conteúdo diferente na mesma chave, Unavailable para falha ou ambiguidade do provedor.
- **Efeitos:** enfileira no provedor ativo ou no MailService para e-mail. Nunca devolve o contato.

#### `set_status(*, actor, patient_id, status, expected_revision, deceased_on=None) -> PatientInfo`

Mark a patient active, inactive or deceased (with the date of death), with CAS.

- **Autorização:** alteração no cadastro do paciente.
- **Erros:** NotFound; Forbidden; InvalidInput para situação desconhecida, óbito sem data ou data futura; Conflict("stale_revision", "anonymized").
- **Efeitos:** grava a situação e publica ``med_patients.patient_status_changed``.

#### `setup(*, actor, name, writer_group_ids=(), reader_group_ids=(), idempotency_key) -> RegistryInfo`

Create the organization's default patient registry and share it with groups.

- **Autorização:** a capacidade ``access.manage`` (administrador da organização) e ``create`` em med_patients.patientregistry.
- **Erros:** Forbidden sem a capacidade ou a permissão de tabela; InvalidInput para nome vazio, chave inválida, mais de 20 grupos ou grupo de outra organização; Conflict("already_set_up") quando a organização já tem um cadastro padrão criado com outra chave.
- **Efeitos:** cria o cadastro (privado, dono o ator), dá ao papel ``member`` leitura e alteração da tabela do cadastro, concede leitura e alteração aos grupos de escrita e leitura aos de leitura; tudo na transação do chamador. A mesma chave do mesmo ator devolve o cadastro já criado, sem repetir concessões.

#### `setup_flow(*, actor, current='') -> SetupFlow`

The clinic setup assistant: its steps in order, which one is ``current`` and the first pending (#242).

- **Autorização:** a capacidade ``access.manage`` (administrador da organização).
- **Erros:** Forbidden sem a capacidade.
- **Efeitos:** nenhum.

#### `setup_progress(*, actor) -> SetupProgress`

How many steps of the clinic setup list are done, and the first pending one, in order (#219).

- **Autorização:** a capacidade ``access.manage`` (administrador da organização).
- **Erros:** Forbidden sem a capacidade.
- **Efeitos:** nenhum.

#### `setup_steps(*, actor) -> tuple[SetupStepInfo, ...]`

The steps of the clinic setup list contributed by the active apps, in order, with their state.

- **Autorização:** a capacidade ``access.manage`` (administrador da organização).
- **Erros:** Forbidden sem a capacidade.
- **Efeitos:** nenhum.

#### `start_import(*, actor, stream, registry_id=None, idempotency_key) -> ImportStatus`

Upload a patient CSV into a registry; nothing is created until the batch is mapped and applied.

- **Autorização:** alteração no cadastro (o padrão quando não informado).
- **Erros:** NotFound para cadastro ilegível; Forbidden se só lê; InvalidInput("file") para arquivo acima de 10 MB, com mais de 20.000 linhas, vazio, sem cabeçalho ou que não é CSV (antes de gravar qualquer coisa).
- **Efeitos:** grava o lote (com o texto do arquivo, apagado quando o lote termina) e anexa o arquivo original; a mesma chave do mesmo ator devolve o lote já criado.

#### `summaries(*, actor, patient_ids) -> tuple[PatientSummary, ...]`

Summaries of up to 200 patients, in the order asked; the ones the actor does not read are left out.

- **Autorização:** leitura do cadastro de cada paciente.
- **Erros:** InvalidInput para mais de 200 identificadores ou identificador inválido.
- **Efeitos:** nenhum.

#### `summary(*, actor, patient_id) -> PatientSummary`

Code, display name, birth date and status of one patient.

- **Autorização:** leitura do cadastro do paciente; ``actor=None`` em ``system_context``.
- **Erros:** NotFound para paciente inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `summary_panels(*, actor, patient_id) -> tuple[SummaryPanelInfo, ...]`

The panels of the "Resumo" tab the actor sees, in order; only active apps.

- **Autorização:** leitura do cadastro do paciente; cada painel autoriza o que mostra.
- **Erros:** NotFound para paciente inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `timeline(*, actor, patient_id, cursor=None, page_size=20) -> TimelinePage`

The patient timeline: items of the providers of active apps, newest first.

- **Autorização:** leitura do cadastro do paciente (e a de cada provedor).
- **Erros:** NotFound para paciente inexistente, de outra organização ou ilegível; InvalidInput para cursor ou tamanho de página inválidos.
- **Efeitos:** nenhum.

#### `update(*, actor, patient_id, changes, expected_revision) -> PatientInfo`

Change identification, contact or address fields of a patient, with CAS.

- **Autorização:** alteração no cadastro do paciente.
- **Erros:** NotFound; Forbidden se só lê; InvalidInput com o nome do campo; Conflict ("stale_revision", "processing_restricted", "anonymized", "integrity_conflict").
- **Efeitos:** grava só os campos que mudaram e publica ``med_patients.patient_updated``; sem mudança real, não grava nem publica.

#### `update_coverage(*, actor, coverage_id, data, expected_revision) -> CoverageInfo`

Replace the data of a health plan card, with CAS; marking it primary unmarks the others.

- **Autorização:** alteração no cadastro do paciente.
- **Erros:** NotFound; Forbidden; InvalidInput; Conflict("stale_revision", "processing_restricted", "anonymized").
- **Efeitos:** grava só os campos que mudaram; sem mudança real, não grava.

#### `update_guardian(*, actor, guardian_id, data, expected_revision) -> GuardianInfo`

Replace the data of a guardian, with CAS.

- **Autorização:** alteração no cadastro do paciente.
- **Erros:** NotFound; Forbidden; InvalidInput; Conflict("stale_revision", "processing_restricted", "anonymized").
- **Efeitos:** grava só os campos que mudaram; sem mudança real, não grava.

## DTOs

### `ClinicTimezone`

The zone of the clinic's clock: its IANA ``name`` and where it came from.

| Campo | Tipo |
|---|---|
| `name` | `str` |
| `source` | `str` |
| `provider` | `str` |

### `ConsentInfo`

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `patient_id` | `UUID` |
| `purpose` | `str` |
| `status` | `str` |
| `granted_at` | `datetime` |
| `revoked_at` | `datetime | None` |
| `collected_via` | `str` |
| `term_version` | `str` |
| `evidence_note` | `str` |
| `revision` | `int` |

### `ConsentPurpose`

A purpose of data processing a patient may consent to (beyond care itself).

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `label` | `Any` |
| `description` | `Any` |
| `utility_notices` | `bool` |

### `ConsentPurposeInfo`

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `label` | `str` |
| `description` | `str` |

### `CoverageInfo`

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `patient_id` | `UUID` |
| `insurer_name` | `str` |
| `insurer_code` | `str` |
| `plan_name` | `str` |
| `card_number` | `str` |
| `holder_name` | `str` |
| `valid_until` | `date | None` |
| `is_primary` | `bool` |
| `revision` | `int` |

### `CoverageInput`

| Campo | Tipo |
|---|---|
| `insurer_name` | `str` |
| `card_number` | `str` |
| `insurer_code` | `str` |
| `plan_name` | `str` |
| `holder_name` | `str` |
| `valid_until` | `date | None` |
| `is_primary` | `bool` |

### `CoverageName`

The operator and the plan of a health plan card, for a list; never the card number nor the holder.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `insurer_name` | `str` |
| `plan_name` | `str` |

### `GuardianInfo`

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `patient_id` | `UUID` |
| `name` | `str` |
| `relationship` | `str` |
| `cpf` | `str` |
| `phone` | `str` |
| `email` | `str` |
| `is_legal_representative` | `bool` |
| `is_financial_responsible` | `bool` |
| `notes` | `str` |
| `revision` | `int` |

### `GuardianInput`

| Campo | Tipo |
|---|---|
| `name` | `str` |
| `relationship` | `str` |
| `cpf` | `str` |
| `phone` | `str` |
| `email` | `str` |
| `is_legal_representative` | `bool` |
| `is_financial_responsible` | `bool` |
| `notes` | `str` |

### `ImportRefusal`

A row left out of an import (#463): its number in the file, why, and the name the file gives the person.

| Campo | Tipo |
|---|---|
| `row` | `int` |
| `code` | `str` |
| `name` | `str` |

### `ImportStatus`

A CSV import: the counts and the rows left out, as (row, error code) in ``report`` and with the name in ``refused``; no other cell of the file. ``names_removed`` says the names were taken out, 30 days after the end.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `registry_id` | `UUID` |
| `status` | `str` |
| `filename` | `str` |
| `columns` | `tuple[str, ...]` |
| `mapping` | `tuple[tuple[str, str], ...]` |
| `total_rows` | `int` |
| `valid_rows` | `int` |
| `applied_rows` | `int` |
| `created_rows` | `int` |
| `skipped_rows` | `int` |
| `error_rows` | `int` |
| `report` | `tuple[tuple[int, str], ...]` |
| `error_code` | `str` |
| `revision` | `int` |
| `created_at` | `datetime` |
| `finished_at` | `datetime | None` |
| `refused` | `tuple[ImportRefusal, ...]` |
| `names_removed` | `bool` |

### `NoticeResult`

Outcome of a utility notice request. No address, phone, message or provider response.

| Campo | Tipo |
|---|---|
| `queued` | `bool` |
| `reason` | `str` |
| `duplicate` | `bool` |

### `NoticeRoute`

How a utility notice would go to the patient now (#462): the channel, or why it would not go.

| Campo | Tipo |
|---|---|
| `patient_id` | `UUID` |
| `allowed` | `bool` |
| `reason` | `str` |
| `channel` | `str` |

### `PatientActionInfo`

A button of the patient's header an app contributes (#461); its route receives ``org`` and ``patient_id``.

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `label` | `str` |
| `url_name` | `str` |
| `order` | `int` |
| `icon` | `str` |

### `PatientContact`

How to reach a patient for a notice of one purpose (#294): the minimum, and only when allowed.

| Campo | Tipo |
|---|---|
| `patient_id` | `UUID` |
| `allowed` | `bool` |
| `reason` | `str` |
| `channel` | `str` |
| `phone` | `str` |
| `email` | `str` |
| `first_name` | `str` |

### `PatientDataReport`

| Campo | Tipo |
|---|---|
| `patient` | `PatientInfo` |
| `guardians` | `tuple[GuardianInfo, ...]` |
| `coverages` | `tuple[CoverageInfo, ...]` |
| `consents` | `tuple[ConsentInfo, ...]` |
| `sections` | `tuple[ReportSection, ...]` |
| `generated_at` | `datetime` |

### `PatientHeader`

The one header of the patient in the four apps (#136): who, how old, the status and the warnings.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `code` | `str` |
| `display_name` | `str` |
| `full_name` | `str` |
| `social_name` | `str` |
| `birth_date` | `date | None` |
| `age` | `int | None` |
| `sex` | `str` |
| `status` | `str` |
| `needs_guardian` | `bool` |
| `processing_restricted` | `bool` |
| `anonymized` | `bool` |
| `writable` | `bool` |
| `revision` | `int` |

### `PatientHit`

A patient of the registry's search page (#220): the summary, the last four digits of a phone to confirm the person on the line, and the guardian whose name matched (empty when the patient's own name, CPF, code or phone did).

| Campo | Tipo |
|---|---|
| `patient` | `PatientSummary` |
| `phone_end` | `str` |
| `guardian_name` | `str` |

### `PatientInfo`

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `registry_id` | `UUID` |
| `code` | `str` |
| `full_name` | `str` |
| `social_name` | `str` |
| `display_name` | `str` |
| `birth_date` | `date | None` |
| `sex` | `str` |
| `cpf` | `str` |
| `national_health_card` | `str` |
| `identity_document` | `str` |
| `mother_name` | `str` |
| `phone` | `str` |
| `phone_secondary` | `str` |
| `email` | `str` |
| `contact_preference` | `str` |
| `postal_code` | `str` |
| `street` | `str` |
| `number` | `str` |
| `complement` | `str` |
| `district` | `str` |
| `city` | `str` |
| `state` | `str` |
| `status` | `str` |
| `deceased_on` | `date | None` |
| `notes` | `str` |
| `processing_restricted` | `bool` |
| `anonymized_at` | `datetime | None` |
| `revision` | `int` |
| `updated_at` | `datetime` |
| `writable` | `bool` |
| `needs_guardian` | `bool` |

### `PatientInput`

The fields a person fills in to register a patient; ``full_name`` is the only required one.

| Campo | Tipo |
|---|---|
| `full_name` | `str` |
| `social_name` | `str` |
| `birth_date` | `date | None` |
| `sex` | `str` |
| `cpf` | `str` |
| `national_health_card` | `str` |
| `identity_document` | `str` |
| `mother_name` | `str` |
| `phone` | `str` |
| `phone_secondary` | `str` |
| `email` | `str` |
| `contact_preference` | `str` |
| `postal_code` | `str` |
| `street` | `str` |
| `number` | `str` |
| `complement` | `str` |
| `district` | `str` |
| `city` | `str` |
| `state` | `str` |
| `notes` | `str` |

### `PatientLookup`

What ``lookup`` found: ``kind`` is how the query was read (``"all"``, ``"cpf"``, ``"code"``, ``"phone"``, ``"short_phone"``, digits too few to be the end of a phone, or ``"name"``).

| Campo | Tipo |
|---|---|
| `kind` | `str` |
| `page` | `Page[PatientHit]` |

### `PatientPhone`

The phone the clinic calls a patient on (#462), for the lists of the front desk.

| Campo | Tipo |
|---|---|
| `patient_id` | `UUID` |
| `phone` | `str` |

### `PatientSection`

A tab or shortcut on the patient page; ``url_name`` receives ``organization_id`` and ``patient_id``.

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `label` | `Any` |
| `url_name` | `str` |
| `order` | `int` |
| `visible` | `Callable[..., bool] | None` |
| `icon` | `str` |

### `PatientSectionInfo`

A tab of the patient page; ``icon`` is the concept its icon draws (#144), empty for none.

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `label` | `str` |
| `url_name` | `str` |
| `order` | `int` |
| `icon` | `str` |

### `PatientSummary`

What other apps show of a patient in a list: never contacts, documents or address.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `code` | `str` |
| `display_name` | `str` |
| `birth_date` | `date | None` |
| `status` | `str` |
| `revision` | `int` |
| `processing_restricted` | `bool` |
| `anonymized` | `bool` |

### `PortalGuardian`

A guardian as the portal shows them to who acts for the patient (#423): no contact nor document.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `patient_id` | `UUID` |
| `name` | `str` |
| `relationship` | `str` |
| `is_legal_representative` | `bool` |

### `RegistryInfo`

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `name` | `str` |
| `is_default` | `bool` |
| `revision` | `int` |
| `writable` | `bool` |

### `ReportSection`

One section of the data subject report: a title and (label, value) lines.

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `title` | `str` |
| `lines` | `tuple[tuple[str, str], ...]` |
| `available` | `bool` |

### `RetentionHold`

Why a patient is kept, and until when (#461): what a retention guard returns to veto.

| Campo | Tipo |
|---|---|
| `reason` | `str` |
| `until` | `date | None` |

### `SetupFlow`

The clinic setup assistant seen from one step (#242).

| Campo | Tipo |
|---|---|
| `steps` | `tuple[SetupFlowStep, ...]` |
| `current` | `SetupFlowStep | None` |
| `pending` | `SetupFlowStep | None` |
| `optional` | `tuple[SetupFlowStep, ...]` |

### `SetupFlowStep`

A step of the clinic setup assistant (#242), numbered from 1 in order.

| Campo | Tipo |
|---|---|
| `number` | `int` |
| `code` | `str` |
| `label` | `str` |
| `url_name` | `str` |
| `done` | `bool` |
| `current` | `bool` |
| `unlocked` | `bool` |
| `optional` | `bool` |
| `description` | `str` |

### `SetupProgress`

How far the clinic setup is (#219): ``done`` of ``total`` steps and the first pending one.

| Campo | Tipo |
|---|---|
| `done` | `int` |
| `total` | `int` |
| `next_code` | `str` |
| `next_label` | `str` |
| `next_url_name` | `str` |

### `SetupStep`

A step of the clinic setup list; ``is_done(actor=...)`` says whether it is complete.

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `label` | `Any` |
| `url_name` | `str` |
| `is_done` | `Callable[..., bool]` |
| `order` | `int` |
| `description` | `Any` |

### `SetupStepInfo`

A step of the clinic setup; ``optional`` for the step of an add-on, which nothing waits for (#463).

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `label` | `str` |
| `url_name` | `str` |
| `order` | `int` |
| `done` | `bool` |
| `optional` | `bool` |
| `description` | `str` |

### `SummaryPanel`

A panel of the "Resumo" tab, the first one of the patient page (#136).

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `label` | `Any` |
| `template` | `str` |
| `order` | `int` |
| `visible` | `Callable[..., bool] | None` |
| `context` | `Callable[..., Mapping[str, Any]] | None` |
| `icon` | `str` |

### `SummaryPanelInfo`

A panel of the "Resumo" tab the actor sees: ``template`` is rendered with what ``summary_panel_context`` returns for it, plus ``organization_id`` and ``patient_id``.

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `label` | `str` |
| `template` | `str` |
| `order` | `int` |
| `icon` | `str` |

### `TimelineEntry`

One item of the patient timeline. ``title`` never carries health data ("Consulta realizada").

| Campo | Tipo |
|---|---|
| `at` | `datetime` |
| `source` | `str` |
| `kind` | `str` |
| `title` | `str` |
| `url_name` | `str` |
| `url_args` | `tuple[str, ...]` |

### `TimelinePage`

A page of the timeline; ``unavailable`` lists the providers that failed (their items are missing).

| Campo | Tipo |
|---|---|
| `items` | `tuple[TimelineEntry, ...]` |
| `next_cursor` | `str | None` |
| `unavailable` | `tuple[str, ...]` |

<!-- END GENERATED -->

## Pontos de extensão

Funções reexportadas por este módulo, chamadas no `ready()` da app que se pluga. O código é `<app_label>.<nome>` da própria app chamadora; registrar o mesmo código com outro conteúdo é `ValueError`; a contribuição só aparece com a app dela ativa na organização.

| Função | Para quê |
|---|---|
| `register_consent_purpose(ConsentPurpose(code, label, description, utility_notices=False))` | Finalidade de consentimento. A opção `utility_notices` permite o uso por `send_notice` |
| `register_notice_sender(channel, sender)` | Registra a fila de avisos da app para `phone`, `whatsapp` ou `email` (#409) |
| `register_retention_guard(code, guard)` | Veto à exclusão ou anonimização; `guard(patient_id=...)` devolve `RetentionHold(reason, until)` (desde 0.32.0, #461: `until` é o dia em que deixa de vetar, se nada novo for registrado), o motivo em texto ou `None`, e roda no contexto da organização do chamador. Uma guarda que falha também veta |
| `register_patient_section(PatientSection(code, label, url_name, order, visible, icon))` | **Depreciada desde 0.4.0, sai na 0.5.0 (#178): use o encaixe `med_patients.tabs`.** Ainda acrescenta a aba, como a contribuição `<code>_tab` ao encaixe (rótulo, rota, `order`, `visible` e ícone do DTO; o código na página continua `code`), e emite `DeprecationWarning` com o nome do encaixe. A rota recebe `organization_id` e `patient_id` pelo nome (o check `skeleton.E056` do núcleo confere) |
| `register_summary_panel(SummaryPanel(code, label, template, order, visible, context, icon))` | **Depreciada desde 0.4.0, sai na 0.5.0 (#178): use o encaixe `med_patients.summary`.** Ainda acrescenta o painel à aba Resumo, como a contribuição `<code>_panel` ao encaixe (rótulo, template, `order`, `visible` e ícone do DTO; o `context(actor=..., patient_id=...)` antigo roda sem a requisição, e um painel sem `context` desenha o template sem valores próprios; o código na página continua `code`), e emite `DeprecationWarning` com o nome do encaixe. O template recebe o que o encaixe dá (`organization_id`, `patient_id`, `slot`, `contribution` e o mapeamento), não mais `panel` |
| `register_timeline_provider(code, provider)` | Itens da linha do tempo: `provider(*, actor, patient_id, before, limit)` devolve até `limit` `TimelineEntry` com `at <= before` (ou os mais recentes, com `before=None`), já autorizados; o título nunca leva dado de saúde |
| `register_patient_data_provider(code, provider)` | Seção do relatório do titular: `provider(*, actor, patient_id)` devolve pares (rótulo, valor) |
| `register_setup_step(SetupStep(code, label, url_name, is_done, order, description=""))` | Passo do assistente "Configuração da clínica" (#242): `order` decide a posição, a página `url_name` estende `med_patients/templates/med_patients/setup_step.html` e só abre depois dos passos anteriores (`setup_flow`); o de um add-on é opcional e mostra `description` (#463); `is_done(actor=...)` diz se está concluído |
| `register_portal_patients(code, resolver)` | Os pacientes por quem a pessoa externa do portal age. `resolver(*, actor, access_id)` roda no portal do núcleo e devolve os `sysid` que a app ligou àquele acesso, lidos pelo serviço dela (marcado `allow_external`, que fica indisponível com a app desligada). `portal_patients` só consulta os resolvers da app que admitiu a pessoa (`ExternalAccessInfo.app_label`); um que falha não acrescenta ninguém |
| `register_clinic_timezone(code, provider)` | O fuso do relógio da clínica (#217): `provider(*, actor)` devolve o nome IANA do fuso da clínica, lido pelo serviço da app, ou `None` quando a organização não tem um (a agenda registra o do consultório). Vale o primeiro provedor de app ativa que der um fuso conhecido do servidor; um que falha ou dá nome desconhecido é pulado |

Um provedor que levanta exceção não derruba a página: a falha vai para o log só com o código da contribuição e o tipo do erro, e a linha do tempo lista o provedor em `unavailable`.

**Relógio da clínica (#217).** `clinic_timezone(actor=...)` devolve o `ClinicTimezone` (`name`, o nome IANA; `source`, `"clinic"`, `"organization"` ou `"instance"`; `provider`, o código do provedor quando é da clínica) em que as páginas da suíte mostram as horas: o do primeiro provedor de `register_clinic_timezone`, senão o padrão da organização (`OrganizationSettings.default_timezone` do núcleo), senão o da instância (`SKELETON_DEFAULT_TIMEZONE`, UTC). Não autoriza nada além do vínculo e nunca levanta erro: na falta de um, vale o seguinte. No portal do núcleo (contexto externo) vale o mesmo relógio: a ativação das apps é lida pela organização do contexto e a agenda dá o fuso do consultório padrão (#415). `clinic_page(admin=False, capability=None)` é o `tenant_page` do núcleo com esse fuso ativo durante a view e a renderização da resposta (lido uma vez por requisição); toda página das quatro apps o usa, e a biblioteca de templates `med_clock` dá o filtro `zone_label` ("America/Sao_Paulo, UTC−3") para documento selado e impressão. `clinic_today(actor=...)` é o dia de hoje nesse relógio: a data de negócio (vencimento e pagamento de conta, vigência de preço, coleta de exame, óbito, idade) que os serviços usam dentro e fora de uma página (API REST, evento, tarefa), porque `timezone.localdate()` só é o da clínica enquanto uma `clinic_page` roda. Os DTOs e a API REST continuam em UTC (ADR-004 de [`adr.md`](adr.md)). Num job, num consumidor e num link público a chamada é `clinic_timezone(actor=None)`, no contexto da organização, e dá o fuso do consultório padrão (#473). O provedor recebe então `actor=None`.

**Número com unidade e máscara (#350).** `UnitInput(unit="", prefix="", mask="integer", decimals=0, minimum=None, maximum=None, example="", range_text=None)` é o widget de todo número com formato da suíte (sinais vitais e medidas do prontuário, valores de exame, dias de retorno, minutos da agenda, reais do financeiro): desenha a unidade depois do número ("°C", "min") ou o prefixo antes ("R$") dentro da caixa do campo, como texto que não é digitado nem enviado e que o campo aponta (`aria-describedby`), o exemplo como `placeholder` e o `inputmode` do teclado numérico. As máscaras (`integer`, `decimal`, `money`, `pressure`) e a conferência da faixa ao sair do campo, com a mensagem do servidor (`range_text`; vazio não confere), estão em `static/med_patients/fields.js`, opcional: sem ele a página funciona e o servidor confere tudo. `range_hint(mask, decimals, minimum, maximum)` dá a ajuda do formato ("Com vírgula, até 1 casa decimal, de 30 a 45."). É interface compartilhada, como `clinic_page`: as outras apps o importam daqui, nunca de `fields.py`.

`summary_panel_context(actor=..., patient_id=..., code=...)` devolve o que o painel `code` da aba Resumo mostra: roda, sem a requisição, o `context` da contribuição a `med_patients.summary` cujo código na página é `code`, e devolve `None` quando o painel não existe, a app dele está desligada ou o `context` é recusado, falha, nada tem a mostrar ou não devolve um mapeamento de nomes (nem usa `panel`, `organization_id`, `patient_id`). A página não o usa: ela roda o encaixe pelo núcleo.

## Envio de avisos de utilidade

Use `send_notice` com o ator que lê o paciente ou com `actor=None` no contexto de sistema do job. A finalidade `med_patients.contact` já declara `utility_notices=True`. O texto aceita até 100 mil caracteres. Use uma chave de até 200 caracteres, estável e sem dados pessoais, com o prefixo da app e o identificador da operação.

O serviço reavalia `contact_for` em toda chamada. `NoticeResult.queued` indica aceite pela fila e `duplicate` identifica a repetição. Na recusa, `reason` vem de `NOTICE_REASONS`, que acrescenta `no_sender` aos motivos de contato. O resultado não contém o contato nem o texto. Não há troca automática de canal.

O provedor ativo recebe `sender(*, actor, patient_id, purpose, channel, destination, text, idempotency_key)`. Ele enfileira na transação, devolve `"queued"` ou `"duplicate"` e recusa a chave repetida com outro conteúdo com `Conflict("idempotency_mismatch")`. A chave é opaca e separada por organização, paciente e finalidade. O provedor mantém o registro de idempotência. Na ausência de um provedor de e-mail, o serviço usa `MailService`. Para exemplos e regras de privacidade, consulte a seção “Avisos ao paciente” dos pontos de extensão da suíte.

## Avisos ao paciente, em contexto de sistema

Uma app que avisa o paciente (lembrete, campanha, pesquisa) roda num job ou num consumidor de evento, sem pessoa: `actor=None` dentro de `system_context`, na organização do evento (#293). Para isso há métodos `allow_system` de propósito declarado, nenhum `get` de sistema:

- **`contact_for(actor, patient_id, purpose)`** decide, a cada aviso, se ele pode sair: paciente vivo no cadastro (nem anonimizado nem falecido), tratamento não restrito, consentimento vivo para a finalidade (registrada com `register_consent_purpose`), responsável legal quando é menor e contato do canal preferido. Recusado, os campos de contato vêm vazios e `reason` diz o motivo, um de `CONTACT_REASONS`: `anonymized`, `deceased`, `restricted`, `no_consent`, `guardian_required`, `no_channel`, nessa ordem. Permitido, vem só o contato do canal preferido (o telefone para `phone` e `whatsapp`, o e-mail para `email`) e o primeiro nome. Nunca endereço, documento nem dado clínico.
- **`grant_consent_by_patient` e `revoke_consent_by_patient`** gravam o aceite e a revogação que o paciente fez pelo link de uma mensagem, com `collected_via="link"`. Quem confere o link é o núcleo (links públicos de uso único); a app chama o método depois. A revogação vale já para o `contact_for` seguinte. A equipe nunca grava a forma "link" (`grant_consent` a recusa).
- **`birthday_patients`** e **`notice_candidates`** dão só ids, sem contato: os aniversariantes de um dia ou mês (29 de fevereiro aparece no dia 28 em ano comum) e, de uma lista de ids de outra app, os que um aviso pode considerar. Os dois deixam de fora o anonimizado, o falecido, o inativo e o restrito. A lista de inativos fica na agenda (`SchedulingService.inactive_patients`), que é quem sabe da última consulta.

Os métodos "pelo paciente" e as listas recusam uma pessoa (`Forbidden`), até o administrador: são de tarefas do sistema. `contact_for` e `notice_candidates` aceitam também um ator, com a leitura do cadastro.

## Encaixes do Início (#460)

`home.py` declara três encaixes, todos com o sujeito `organization_id` e audiência `member`, que juntam no Início as linhas e os números de qualquer app, sem que ela importe esta:

| Encaixe | Tipo | Limite | Onde aparece |
|---|---|---|---|
| `med_patients.home_pending` | `panel` | 20 | "Precisa de você": o que o trabalho do dia pede à pessoa |
| `med_patients.home_to_finish` | `panel` | 12 | "Para resolver": o que a pessoa começou e não terminou |
| `med_patients.home_month` | `highlight` | 8 | "Mês até hoje": rótulo, valor e detalhe, sem paciente |

- **Linhas:** o `context` de um painel devolve `{"rows": [...]}` com as linhas do `action-list.html` do núcleo (`title`, `detail`, `icon`, `tone`, `badge` e **uma** `action`), ou `None`. O `template` da contribuição é o próprio `skeleton/web/components/action-list.html`; a lista desenhada é uma só, na ordem das contribuições. Um dado fora dessa forma sai da lista e vai para o log (`med_patients.home_rows_invalid`), sem o conteúdo.
- **Quem vê o quadro:** quem passa no `visible(*, actor, organization_id)` e na porta de alguma contribuição. O `visible` roda com a página; o `context`, na requisição adiada do quadro.
- Ordens publicadas, regras e exemplo: [menu e início](../../docs/extension-points.md#menu-e-início).

`person_greeting(actor=...)` ("Bom dia, Ana"), `clinic_greeting(actor=...)` ("Bom dia") e `day_text(dia)` ("Segunda, 21/12") dão às apps da suíte o texto da saudação no relógio da clínica; `clinic_local(instante, actor=...)` põe um instante nesse relógio fora de uma `clinic_page`, como num quadro do Início, cuja requisição é do núcleo.

## Encaixes da página do paciente

A página do paciente declara seis encaixes do núcleo ([encaixes de interface](https://github.com/alaorneto/skeleton/blob/v0.45.0/docs/extending.md#encaixes-de-interface), #175). Outra app contribui com `contribute(SlotContribution(slot="med_patients.<nome>", ...))` no `ready()` dela, só pelo nome do encaixe, sem importar esta app; o núcleo mostra a contribuição só com as duas apps ativas na organização, para quem passa na porta e no `visible`, e roda cada `context` isolado no contexto da requisição. Nome, tipo e sujeito são contrato público desta app: renomear exige depreciação e versão *major*.

| Encaixe | Tipo | Sujeito | Limite | Onde aparece |
|---|---|---|---|---|
| `med_patients.header_highlights` | `highlight` | `patient_id` | 6 | No cabeçalho único do paciente, depois da idade e da situação, em todas as abas das quatro apps |
| `med_patients.notices` | `notice` | `patient_id` | 6 | Logo abaixo do cabeçalho, antes das abas, em todas as abas |
| `med_patients.summary` | `panel` | `patient_id` | 12 | Aba Resumo, por `order` (substitui `register_summary_panel`) |
| `med_patients.tabs` | `tab` | `patient_id` | 12 | Faixa de abas, por `order` (entre Resumo e Cadastro até 49; acima de 50, depois de Cadastro; substitui `register_patient_section`) |
| `med_patients.actions` | `action` | `patient_id` | 4 | Botões do cabeçalho em Resumo e Linha do tempo, por `order` (#461): o primeiro é a ação principal da página |
| `med_patients.privacy` | `panel` | `patient_id` | 4 | Cadastro › Privacidade, entre a restrição e o relatório do titular (#461) |

- **Sujeito:** só o `sysid` do paciente (`patient_id`, `UUID`). A contribuição autoriza o que mostra pelo serviço da própria app (default deny): um destaque clínico só para quem lê o prontuário, decidido pelo `context` dela. Nenhum dado pessoal ou de saúde vai para URL, título ou log; os links levam a organização e o `sysid`.
- **Destaques e avisos** saem com os componentes do núcleo (indicadores em `<dl>`, aviso `message`), com o tom em texto para leitores de tela.
- **Painéis e abas** ficam na moldura da página (título com ícone, `data-panel`): o template do painel recebe o mapeamento do `context`, `organization_id`, `slot`, `contribution` e `patient_id`; a rota da aba recebe `organization_id` e `patient_id`. Uma aba do encaixe não usa `context` (a faixa das quatro apps é montada por `page_tabs`, sem requisição): use `visible` para escondê-la. Uma ação do cabeçalho segue a mesma regra: é um link para a rota da app, que recebe `organization_id` e `patient_id` e autoriza de novo (`page_actions`). `page_tabs`, `patient_sections` e `summary_panels` listam as contribuições dos encaixes com o mesmo filtro do núcleo (apps ativas, porta e `visible`), pelos serviços públicos.
- **Código na página:** o código de uma aba ou painel de encaixe (`PatientSectionInfo.code`, `SummaryPanelInfo.code`, `data-panel`) é o nome da contribuição; como o núcleo guarda um nome por contribuição, uma app que contribui com aba e painel do mesmo assunto os distingue pelos sufixos `_tab` (em `med_patients.tabs`), `_panel` (em `med_patients.summary`) e `_action` (em `med_patients.actions`), que o código omite: a aba `med_scheduling.appointments_tab` é a aba `med_scheduling.appointments`.
- **Ícone:** a contribuição do núcleo não tem ícone; as da suíte mostram o do conceito delas (#144, mapa `slots.CONTRIBUTION_ICONS` pelo código na página), e a de outra app mostra só o rótulo, salvo a que veio com `icon` por um registry depreciado, que entra no mesmo mapa.
- **Falha:** uma contribuição recusada, que lança ou que devolve fora do tipo some sem derrubar a página.

As contribuições da suíte: painéis Alergias e medicamentos (`med_records.allergies`, 5, só para quem lê um arquivo clínico), Próxima consulta (`med_scheduling.appointments`, 10), Contato (`med_patients.contact`, 15), Últimas consultas (`med_scheduling.history`, 25), Financeiro (`med_finance.balance`, 30, só para quem lê um caixa) e Convênio (`med_patients.coverage`, 40); ações Marcar consulta (`med_scheduling.book_action`, 10, só para quem marca) e Abrir o prontuário (`med_records.open_chart_action`, 20, só para quem lê um arquivo clínico); painel de privacidade Quem leu o prontuário (`med_records.reads`, 10, só para quem lê a trilha); abas Consultas (`med_scheduling.appointments_tab`, 20), Prontuário (`med_records.chart`, 30, só para quem lê um arquivo clínico) e Financeiro (`med_finance.account`, 40, só para quem lê um caixa).

## Eventos publicados

Payload dos eventos de paciente só com `code`, `status` e `registry` (o `sysid` do cadastro, em texto): nunca nome, documento, contato ou endereço.

| Tipo | Quando |
|---|---|
| `med_patients.patient_created` | `create` |
| `med_patients.patient_updated` | `update` com mudança real |
| `med_patients.patient_status_changed` | `set_status` com mudança real |
| `med_patients.consent_changed` | `grant_consent`, `revoke_consent`, `grant_consent_by_patient` e `revoke_consent_by_patient`; payload `patient`, `purpose`, `status` |

## Histórico de versões
| Versão | Mudança |
|---|---|
| 0.1.0 | Primeira versão |
| 0.2.0 | Pacientes da pessoa externa do portal: `register_portal_patients` e `portal_patients` (`allow_external`) |
| 0.2.0 | `anonymization_vetoes`: os motivos das guardas de retenção, antes da tentativa de anonimizar (somente leitura, `manage_access`) |
| 0.2.0 | Aba Resumo e cabeçalho único (#136): `register_summary_panel`, `summary_panels`, `summary_panel_context`, `header` (`PatientHeader`); `page_tabs` por uso, com `summary` (rota `med_patients:detail`) primeiro e `registration` (Cadastro, rota nova `med_patients:registration`) no lugar de `detail` |
| 0.2.0 | Ícones das abas e dos painéis (#144): `icon` no fim de `PatientSection`, `PatientSectionInfo`, `SummaryPanel` e `SummaryPanelInfo`, com padrão vazio (o conceito cujo ícone a aba ou o título mostra) |
| 0.2.0 | Abas do paciente sem esconder nenhuma (#149): `page_tabs` deixa de listar `guardians`, `coverages` e `consents`, que viram subabas de Cadastro nas páginas do próprio cadastro; as rotas continuam as mesmas |
| 0.4.0 | Encaixes da página do paciente (#175): `med_patients.header_highlights`, `med_patients.notices`, `med_patients.summary` e `med_patients.tabs`; `page_tabs`, `patient_sections` e `summary_panels` listam também as contribuições dos encaixes, com os mesmos códigos de antes para as abas e os painéis da suíte |
| 0.4.0 | Depreciados (#178), saem na 0.5.0: `register_patient_section` (use `med_patients.tabs`) e `register_summary_panel` (use `med_patients.summary`), que viram envelopes do encaixe com `DeprecationWarning`; `page_tabs`, `patient_sections`, `summary_panels` e `summary_panel_context` passam a ler só os encaixes, e o template de um painel não recebe mais `panel` |
| 0.5.0 | Busca (#220): `search` acha pelos 4 dígitos finais do telefone e pelo nome do responsável, e `lookup` (`PatientLookup`, `PatientHit`) dá à página do cadastro o final do telefone e o responsável que casou. Relógio da clínica (#217): `register_clinic_timezone`, `clinic_timezone` (`ClinicTimezone`), `clinic_today` e `clinic_page`; as páginas desta app mostram as horas no fuso da clínica |
| 0.10.0 | Avisos ao paciente em contexto de sistema (#293): `contact_for` (`PatientContact`, `CONTACT_REASONS`, #294), `notice_candidates` e `birthday_patients` (#301), `grant_consent_by_patient` e `revoke_consent_by_patient` com a forma de coleta `link` (#300). As contribuições dos registries (`ConsentPurpose` e os demais) passam a ser lidas também em `system_context` |
| 0.13.0 | Número com unidade e máscara (#350): `UnitInput` e `range_hint` |
| 0.20.0 | Avisos de utilidade pelo canal preferido (#409) com `send_notice`, `NoticeResult`, `NOTICE_REASONS`, `ConsentPurpose.utility_notices` e `register_notice_sender` |
| 0.23.0 | Portal e tarefas (#415, #417, #419): `grant_consent_in_portal` e `consents_in_portal` (`allow_external`), com a forma de coleta nova `portal`, que `grant_consent` recusa; `summary` aceita `actor=None` em `system_context`; o relógio da clínica (`clinic_timezone`) dá no portal o fuso do consultório, com a ativação das apps lida pela organização do contexto |
| 0.24.0 | Recorte do portal (#423): `portal_patients(scope="")` e `PORTAL_SCOPES` (`appointments`, `documents`, `receipts` e `act`, agir pelo paciente); o resolvedor de `register_portal_patients` pode devolver `(sysid, escopos)`, e o `sysid` sozinho segue com tudo; `consents_in_portal` e `grant_consent_in_portal` pedem `act`; `portal_guardians` (`PortalGuardian`): os responsáveis do paciente por nome, sem contato, a quem age por ele |
| 0.24.0 | Inscrição pelo portal (#429): `recognize_portal_patient`, só em `system_context`: o único paciente vivo e ativo com o e-mail (sem diferença de maiúsculas) e a data de nascimento, ou `None`, sem dizer por quê |
| 0.26.0 | Totem (#437): `recognize_patient`, só em `system_context`: o único paciente vivo e ativo com o CPF (pontos e traço ignorados) e a data de nascimento, ou `None`, sem dizer por quê |
| 0.29.0 | Faturar o convênio (#450): `coverage` lê uma carteirinha pelo identificador, também com `actor=None` em `system_context` |
| 0.32.0 | Início por perfil (#460): `person_greeting`, `clinic_greeting`, `day_text` e `clinic_local`; os encaixes `med_patients.home_pending`, `med_patients.home_to_finish` e `med_patients.home_month`; a seção de configuração `med_patients.clinic` com as sete áreas dela |
| 0.32.0 | Convênio na exportação do financeiro (#465): `coverage_names` lê a operadora e o plano de até 200 carteirinhas de uma vez, sem o número |
| 0.32.0 | Telas do paciente (#461): encaixes `med_patients.actions` e `med_patients.privacy`; `page_actions` (`PatientActionInfo`), `manages_privacy` e `anonymization_holds` (`RetentionHold`, que uma guarda de retenção pode devolver no lugar do texto). `page_tabs` deixa de listar `timeline` e `privacy`, que viram vistas de Resumo e de Cadastro nas mesmas rotas |
| 0.32.0 | Recepção e remarcação (#462): `phones` (`PatientPhone`) e `coverages_by_id`, em lote, para as listas da agenda; `notice_route` (`NoticeRoute`): se a clínica pode avisar o paciente para uma finalidade, e por qual canal, sem o endereço |
| 0.32.0 | Configuração da clínica (#463): `optional` no fim de `SetupFlow`, `optional` e `description` no fim de `SetupFlowStep` e de `SetupStepInfo` e `description` em `SetupStep`, com padrão: o passo de um add-on não é contado nem bloqueia; `ImportRefusal` e `refused` no fim de `ImportStatus`, com padrão: a linha, o código e o nome de quem ficou de fora da importação, e `names_removed`, quando os nomes já foram apagados (30 dias); `MoneyField`, o campo de reais das telas da suíte |
