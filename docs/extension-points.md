# Pontos de extensão

Uma app futura (laudos, lembretes, portal, um pacote de especialidade) se pluga sem alterar as quatro apps, por quatro mecanismos, mais os encaixes de interface do núcleo (seção 5). Ela declara as apps de que depende em `dependencies` do manifesto e importa só o `service_api` delas.

## 1. API de serviços

`PatientService`, `SchedulingService`, `RecordsService` e `FinanceService`, com o contrato do núcleo: métodos keyword-only com `actor`, DTO congelado, `expected_revision` nas alterações e `idempotency_key` nas criações repetíveis. A referência de cada uma está em `docs/service-api.md` do pacote.

## 2. Eventos de domínio do núcleo

As apps publicam pelo `EventService` do núcleo; quem consome registra `register_consumer("<tipo>", "<app>.<nome>", handler)` no `ready()`.

| Tipo | Tabela | Payload |
|---|---|---|
| `med_patients.patient_created`, `patient_updated`, `patient_status_changed` | `med_patients.patient` | `code`, `status`, `registry` |
| `med_patients.consent_changed` | `med_patients.consent` | `patient`, `purpose`, `status` |
| `med_scheduling.appointment_booked`, `_rescheduled`, `_confirmed`, `_arrived`, `_started`, `_completed`, `_no_show`, `_cancelled`, `_modality_changed` | `med_scheduling.appointment` | `code`, `schedule`, `patient`, `appointment_type`, `billing_code`, `starts_at`, `ends_at`, `status`, `mode`, `modality` |
| `med_records.encounter_signed` | `med_records.encounter` | `code`, `chart`, `patient`, `kind`, `occurred_at`, `seal_digest` |
| `med_records.document_issued` | `med_records.clinicaldocument` | `code`, `chart`, `patient`, `kind`, `seal_digest` |
| `med_records.items_consumed` | `med_records.encounterconsumption` | `encounter`, `provider`, `item_ref`, `quantity`, `lot` |
| `med_finance.charge_confirmed`, `charge_paid`, `charge_cancelled` | `med_finance.charge` | `code`, `desk`, `patient`, `status`, `total`, `origin_app`, `origin_key` |
| `med_finance.payment_registered`, `payment_reversed` | `med_finance.payment` | `charge`, `method`, `amount`, `status` |
| `med_finance.receipt_issued`, `receipt_voided` | `med_finance.receipt` | `number`, `charge`, `amount`, `seal_digest` |

Os eventos do financeiro não levam pagador, documento nem descrição. Uma app que emite documento fiscal (Receita Saúde, NFS-e) parte de `payment_registered` e lê o resto por `FinanceService().fiscal_data(actor=..., payment_id=...)`, autorizado pela leitura do caixa. O método exige um ator: o consumidor do evento, que roda sem ator, registra o pendente na própria app, e a leitura acontece numa ação de quem lê o caixa.

Toda chave de payload é um campo do modelo declarado em `read_fields` e em `payload_fields` do tipo, nunca em `personal_fields` nem em `sensitive_fields`. FK sai como o `sysid` em texto.

`mode` da consulta é `booked` (hora marcada) ou `walk_in` (ordem de chegada). Na ordem de chegada a consulta não tem hora: `starts_at` e `ends_at` são os limites do período em que o paciente é atendido. O consumidor que mostra ou agenda algo pela hora da consulta olha `mode` antes.

`modality` é `in_person` (presencial) ou `telehealth` (teleconsulta): a consulta copia a do tipo na marcação e a troca até o início, com o evento `appointment_modality_changed`. Uma app de telemedicina abre a sala pelos eventos de uma consulta `telehealth` e a fecha quando a consulta é cancelada ou volta a ser presencial.

## 3. Registries de regra

Funções exportadas pelo `service_api` da app dona, chamadas no `ready()` da app que se pluga. Todas recusam (`ValueError`) código duplicado ou fora do formato `<app_label>.<nome>`, e só mostram a contribuição de uma app ativa na organização. O que aparece nas telas (abas, painéis, ações, destaques, avisos) vai pelos encaixes de interface (seção 5); os registries de tela antigos estão depreciados (no fim desta seção).

| App dona | Função | Para quê |
|---|---|---|
| `med_patients` | `register_timeline_provider(code, provider)` | Itens na linha do tempo do paciente: `provider(*, actor, patient_id, before, limit)` autoriza e devolve até `limit` `TimelineEntry` com `at <= before` |
| `med_patients` | `register_consent_purpose(ConsentPurpose(code, label, description))` | Finalidade de consentimento LGPD |
| `med_patients` | `register_retention_guard(code, guard)` | Veto à anonimização ou exclusão de paciente; `guard(patient_id=...)` devolve o motivo ou `None` |
| `med_patients` | `register_patient_data_provider(code, provider)` | Seção do relatório "dados do titular" |
| `med_patients` | `register_setup_step(SetupStep(code, label, url_name, is_done, order))` | Passo da lista "Configuração da clínica" |
| `med_patients` | `register_portal_patients(code, resolver)` | Os pacientes por quem a pessoa externa do portal age: `resolver(*, actor, access_id)` roda no portal e devolve os `sysid` que a app ligou àquele acesso; só os resolvers da app que admitiu a pessoa são consultados. A agenda marca pelo portal só para esses pacientes (`SchedulingService.book_external`) |
| `med_records` | `register_section_type(SectionType(code, label, fields, version, has_text))` | Tipo de seção estruturada do atendimento; `fields` são `SectionField(name, label, kind, required, unit, min, max, choices)` com `kind` em `text`, `long_text`, `integer`, `decimal`, `boolean`, `choice`, `date`, `icd10_list`. Uma `version` nova convive com as antigas: o formulário usa a maior, a seção gravada guarda a dela |
| `med_records` | `register_document_kind(DocumentKind(code, label, default_body, notice))` | Tipo de documento clínico; o texto padrão aceita só os marcadores `{{patient_name}}`, `{{date}}` e `{{professional_name}}`, trocados literalmente. O código registrado é o `kind` que `document_issued` publica |
| `med_records` | `register_consumable_provider(code, provider)` | Itens que o atendimento registra como consumidos (estoque, vacinas): `provider(*, actor)` devolve os `ConsumableItem(ref, label, unit)` que o ator pode escolher; o atendimento guarda a fotografia, a assinatura sela e publica `items_consumed` com a referência, sem a descrição nem o paciente |
| `med_finance` | `register_charge_origin(ChargeOrigin(app_label, label))` | App que cria contas por `FinanceService.create_charge(origin_app=..., origin_key=...)`; a mesma origem devolve a mesma conta |

### Registries de tela depreciados (#178)

Desde a 0.4.0, cada registry de tela é um envelope do encaixe que o substitui e sai na 0.5.0: converte o DTO antigo na `SlotContribution` equivalente, chama `contribute` e emite `DeprecationWarning` com o nome do encaixe. O código na página continua o do DTO; o nome da contribuição leva um sufixo por encaixe, para que um código use mais de um lugar sem colidir (os nomes de contribuição são únicos no núcleo). Uma app que ainda os chama continua aparecendo; uma app nova contribui direto no encaixe.

| Função depreciada | Encaixe que a substitui | Contribuição gerada |
|---|---|---|
| `register_patient_section(PatientSection(code, label, url_name, order, visible, icon))` | `med_patients.tabs` | `<code>_tab`, com a rota, o `visible` e o ícone do DTO |
| `register_summary_panel(SummaryPanel(code, label, template, order, visible, context, icon))` | `med_patients.summary` | `<code>_panel`; o `context(actor=..., patient_id=...)` antigo roda sem a requisição |
| `register_appointment_action(AppointmentAction(code, label, url_name, statuses, order, icon))` | `med_scheduling.appointment_actions` | `<code>_action`, `POST`, com as `statuses` como `visible` (lidas pelo `SchedulingService`) |
| `register_encounter_panel(EncounterPanel(...))`, `register_document_panel(DocumentPanel(...))` | `med_records.encounter_panels`, `med_records.document_panels` | `<code>_encounter`, `<code>_document`; um painel de link vira um painel com "Abrir" para a rota (`med_records/templates/med_records/_panel_link.html`) |
| `register_charge_panel(ChargePanel(...))`, `register_receipt_panel(ReceiptPanel(...))` | `med_finance.charge_panels`, `med_finance.receipt_panels` | `<code>_charge`, `<code>_receipt`; um painel de link vira um painel com "Abrir" para a rota (`med_finance/templates/med_finance/_panel_link.html`) |

O ícone de uma aba, painel ou ação de registry depreciado entra no mapa da suíte (`CONTRIBUTION_ICONS` da página do paciente, `ACTION_ICONS` da agenda), porque a contribuição do núcleo não tem ícone. O template de um painel passa a receber o que o encaixe dá (`organization_id`, `slot`, `contribution`, o `sysid` e o mapeamento do `context`), não mais `panel`; a rota de uma aba ou ação recebe `organization_id` e o `sysid` pelo nome, como o núcleo resolve (o check `skeleton.E056` confere). Os detalhes estão no `docs/service-api.md` de cada app.

Um pacote de especialidade registra os próprios tipos de seção (por exemplo, `<app>.ophthalmic_exam` com acuidade visual e pressão intraocular) e de documento; o prontuário os valida e mostra como os básicos, sem mudar nada em `med_records`.

## 4. Selo como base de assinatura

`Encounter`, `ClinicalDocument` e `Receipt` são selados pelo núcleo; o `seal_digest` sai nos eventos. Uma app de assinatura digital assina esse resumo e o confere com `RecordSealService().verify(...)`, sem tocar nas tabelas das quatro apps.

## 5. Encaixes de interface

Lugares que uma app reserva nas próprias telas para outras preencherem ([encaixes do núcleo](https://github.com/alaorneto/skeleton/blob/v0.15.0/docs/extending.md#encaixes-de-interface), desde a 0.15.0). A app que contribui registra `contribute(SlotContribution(slot="<encaixe>", name="<sua_app>.<nome>", ...))` no `ready()`, só pelo nome do encaixe: não importa a app dona nem a declara em `dependencies`, e a contribuição fica inerte enquanto a dona não estiver instalada e ativa. O sujeito é só o `sysid`; o `context` autoriza pelo serviço da própria app e roda isolado (uma falha esconde a contribuição, nunca derruba a página). A tabela fica completa no fim do epic #173.

| Encaixe | Tipo | Sujeito | Onde |
|---|---|---|---|
| `med_patients.header_highlights` | `highlight` | `patient_id` | Cabeçalho único do paciente, depois da idade e da situação, em todas as abas (até 6 contribuições) |
| `med_patients.notices` | `notice` | `patient_id` | Logo abaixo do cabeçalho do paciente, em todas as abas |
| `med_patients.summary` | `panel` | `patient_id` | Aba Resumo: Consultas (10), Alergias e medicamentos (20), Financeiro (30), Convênio (40) |
| `med_patients.tabs` | `tab` | `patient_id` | Faixa de abas: Consultas (20), Prontuário (30), Financeiro (40); as do cadastro ficam em 50 a 55 |
| `med_records.clinical_highlights` | `highlight` | `patient_id`, `chart_id` | Faixa clínica, depois das alergias: editor e página do atendimento, editor do documento, alergias e medicamentos (nunca na impressão) |
| `med_records.chart_overview` | `panel` | `patient_id`, `chart_id` | Aba Prontuário, acima da lista de atendimentos |
| `med_records.encounter_draft_actions` | `action` | `patient_id`, `chart_id`, `encounter_id` | Barra do editor do atendimento em rascunho, só para o autor |
| `med_records.encounter_panels` | `panel` | `encounter_id` | Atendimento assinado (assinatura ICP-Brasil, prescrição): só para quem lê o arquivo, nunca com conteúdo clínico |
| `med_records.document_panels` | `panel` | `document_id` | Documento emitido, como os do atendimento |
| `med_scheduling.appointment_actions` | `action` | `appointment_id` | Barra da página da consulta (a primeira é a ação principal) e linha da consulta no quadro da Recepção, da chegada em diante: Atender (10, chegou e em atendimento), Receber (20, da chegada até realizada). A situação em que a ação cabe é o `visible` dela, lida pelo serviço da agenda |
| `med_finance.charge_panels` | `panel` | `charge_id` | Fim da página da conta (a situação de uma nota fiscal, de um repasse); só para quem lê o caixa |
| `med_finance.receipt_panels` | `panel` | `receipt_id` | Fim da página do recibo (nunca na impressão); só para quem lê o caixa |

As abas da página do paciente e as ações da consulta são desenhadas no quadro da própria página, pelo filtro da suíte (`PatientService.page_tabs`, `SchedulingService.appointment_actions`: apps ativas, portão e `visible`), que não roda `context`: numa aba, o `context` é ignorado e quem esconde é o `visible`; numa ação, as telas rodam o `context` pelo núcleo (uma falha a tira da tela), mas o serviço a lista mesmo assim. Prove uma contribuição com o kit do núcleo (`skeleton.testing.slots.assert_slot_contract`, [testar contribuições em encaixes](https://github.com/alaorneto/skeleton/blob/v0.15.0/docs/testing.md#testar-contribuições-em-encaixes)): ele pede uma pessoa que veja a contribuição nas organizações A e B, como a `shared_person` do `clinic` (`tests/support.py`).

Os detalhes (código na página, sufixos `_tab` e `_panel`, ícones) estão em `med_patients/docs/service-api.md`; os do prontuário, em `med_records/docs/service-api.md`; os da agenda e do financeiro, em `med_scheduling/docs/service-api.md` e `med_finance/docs/service-api.md`. Os registries de tela antigos são envelopes depreciados destes encaixes até a 0.5.0 (seção 3, #178).

## 6. Perfis de acesso

A suíte oferece os perfis da clínica ([modelo de acesso](access-model.md#perfis-da-suíte)): `med_patients.reception` (Recepção), `med_patients.health_professional` (Profissional de saúde), `med_patients.physician` (Médico), `med_patients.clinic_admin` (Administrador da clínica) e `med_finance.finance` (Financeiro). Uma app que tem contêineres próprios dá permissão de tabela sobre eles a esses perfis em `runtime.access_profile_contributions` do manifesto, pelo `id` ([perfis de acesso no manifesto do núcleo](https://github.com/alaorneto/skeleton/blob/v0.15.0/docs/extending.md#manifest-ativação-e-superfícies-próprias)), e pode oferecer perfis próprios em `runtime.access_profiles` com o prefixo `<sua_app>.` (um add-on de nutrição, por exemplo, oferece Nutricionista e contribui para Profissional de saúde). A contribuição só dá permissão de tabela, nunca capacidade, só sobre tabelas da própria app, e fica inerte enquanto a app dona do perfil não estiver ativa. Conteúdo clínico nunca vai para Recepção, Financeiro ou Administrador da clínica. No `setup` da app, `AccessService().profile_group(actor=..., profile_id=...)` acha o grupo do perfil para vir marcado; a concessão por registro continua sendo decidida no `setup`.

## Exemplo: uma app que usa os quatro mecanismos

```python
# med_example/apps.py
class MedExampleConfig(AppConfig):
    name = __package__
    label = "med_example"

    def ready(self):
        from skeleton.events.registry import register_consumer
        from skeleton.system.slots import SlotContribution, contribute

        from applications.med_records.service_api import SectionType, SectionField, register_section_type

        from .handlers import note_signed_encounter

        contribute(
            SlotContribution(
                slot="med_patients.tabs",
                name="med_example.notes_tab",  # Code "med_example.notes" on the page.
                owner_app="med_example",
                label=_("Notas"),
                order=90,
                url_name="med_example:notes",
            )
        )
        register_section_type(
            SectionType("med_example.scale", _("Escala"), (SectionField("score", _("Pontos"), "integer"),), 1)
        )
        register_consumer("med_records.encounter_signed", "med_example.note_signed", note_signed_encounter)
```

A app de referência executável está em [`tests/apps/med_example/`](../tests/apps/med_example/): ela usa **todos** os pontos de extensão (uma contribuição em cada encaixe da seção 5, em `slots.py`: aba com `visible`, painel do resumo, destaque e aviso da página do paciente, destaque da faixa clínica, painel da aba Prontuário, ação do rascunho do atendimento; linha do tempo, finalidade de consentimento, guarda de retenção, relatório do titular, passo de configuração, ação de consulta, tipo de seção, tipo de documento, painéis do atendimento e do documento, provedor de itens consumidos, origem de conta, painéis da conta e do recibo, consumidores de `appointment_completed` e `encounter_signed`, verificação do selo) sem alterar nenhuma das quatro apps, e os testes dela (`tests/apps/med_example/tests/`) provam cada um com a app ativa e desativada; cada contribuição a um encaixe passa no kit do núcleo (`assert_slot_contract`, em `test_extension_points.py`), e a aba e a ação passam pelo mesmo contrato também nas páginas que as desenham. Ela entra em `SKELETON_DEV_APPS` nos testes e nunca é empacotada.

### Como criar um add-on

1. Crie a app no repositório dela, com `skeleton_startapp`, e declare em `dependencies` do manifesto as apps da suíte que ela usa, com a faixa da versão corrente.
2. Importe das apps da suíte só o `service_api` (o check E019 recusa o resto) e do núcleo só as superfícies públicas.
3. No `ready()`, contribua nos encaixes das telas (`contribute`, seção 5) e chame os registries de regra que precisar (seção 3), com códigos `<sua_app>.<nome>`; contribuições só aparecem com a app ativa na organização. Não use os registries de tela depreciados.
4. Dê as permissões de tabela dos seus contêineres aos perfis da suíte por `runtime.access_profile_contributions` (seção 6), em vez de pedir ao administrador que monte papéis à mão.
5. Consumidores de evento rodam em contexto de sistema e precisam ser idempotentes; não há como numerar nem chamar serviços de ator nesse contexto (alaorneto/skeleton#577).
6. Teste com a fixture `clinic` e os serviços públicos, como `tests/apps/med_example/tests/test_extension_points.py`, e prove cada contribuição a encaixe com `assert_slot_contract`: o `context` (ou o `visible`) autoriza pelo serviço e lê o sujeito na organização do contexto, senão o kit reprova a pessoa sem acesso ou a organização B.
