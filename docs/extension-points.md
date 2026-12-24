# Pontos de extensão

Guia de quem escreve um add-on da suíte (o Medvita Business, uma especialidade como nutrição, laudos, lembretes): onde pôr informação nas telas das quatro apps, como contribuir para elas sem depender da app dona, como somar permissões aos perfis da clínica e onde aparecem as configurações. Nada aqui exige mudar `med_patients`, `med_scheduling`, `med_records` ou `med_finance`. As regras gerais (importar só o `service_api` de outra app, dados pessoais e de saúde fora de URL, log e evento) estão no [`AGENTS.md`](../AGENTS.md) da raiz; o desenho das apps, em [arquitetura](architecture.md).

| Mecanismo | Para quê | A app dona vai em `dependencies`? |
|---|---|---|
| [API de serviços](#api-de-serviços) | Ler e alterar dados das apps da suíte | Sim |
| [Eventos de domínio](#eventos-de-domínio) | Reagir ao que acontece numa app | Sim |
| [Encaixes de interface](#encaixes-de-interface) | Pôr destaques, avisos, painéis, abas e ações nas telas da suíte | Não: a contribuição cita o encaixe só pelo nome |
| [Registries de regra](#registries-de-regra) | Somar regras às apps (tipos de seção, guardas de retenção, origens de conta) | Sim |
| [Perfis de acesso](#perfis-de-acesso) | Dar as permissões das tabelas do add-on aos perfis da clínica | Não: a contribuição cita o perfil só pelo `id` |
| [Configurações](#configurações) | Levar as páginas de configuração do add-on à área de administração | Não |
| [Busca global](#busca-global) | Fazer a busca do cabeçalho achar os conceitos do add-on | Não: o provedor é registrado no núcleo |
| [Leitura clínica na trilha](#leitura-clínica-na-trilha-do-prontuário) | Registrar a leitura do conteúdo clínico do add-on na trilha do prontuário | Sim (`med_records`) |
| [Selo](#selo-como-base-de-assinatura) | Assinar ou conferir registros definitivos | Sim |

O roteiro está em [Como criar um add-on](#como-criar-um-add-on), e a app de referência [`tests/apps/med_example/`](../tests/apps/med_example/) usa os mecanismos e roda nos testes; o exemplo da busca global são os `search.py` das quatro apps.

## API de serviços

`PatientService`, `SchedulingService`, `RecordsService` e `FinanceService`, com o contrato do núcleo: métodos keyword-only com `actor`, DTO congelado, `expected_revision` nas alterações e `idempotency_key` nas criações repetíveis. A referência de cada uma está no `docs/service-api.md` do pacote (por exemplo, [a do prontuário](../med_records/docs/service-api.md)). Uma app só importa de outra o `service_api` (o check `skeleton.E019` recusa o resto e a importação de app que não está em `dependencies`) e, do núcleo, só as superfícies públicas (`skeleton.W019`).

Uma ação de tela que mexe no dado de outra app chama o serviço dela, não um encaixe: o "Pedir retorno" do editor do atendimento (#203) é uma página do prontuário que chama `SchedulingService().request_return(...)` com a consulta do rascunho, os dias, o tipo e o recado à recepção, nunca o texto clínico; um add-on que queira pedir retorno (de uma avaliação nutricional, por exemplo) faz o mesmo, com a agenda em `dependencies`.

## Eventos de domínio

As apps publicam pelo `EventService` do núcleo; quem consome registra `register_consumer("<tipo>", "<app>.<nome>", handler, owner_app="<app>")` no `ready()`.

| Tipo | Tabela | Payload |
|---|---|---|
| `med_patients.patient_created`, `patient_updated`, `patient_status_changed` | `med_patients.patient` | `code`, `status`, `registry` |
| `med_patients.consent_changed` | `med_patients.consent` | `patient`, `purpose`, `status` |
| `med_scheduling.appointment_booked`, `_rescheduled`, `_confirmed`, `_arrived`, `_arrival_undone`, `_started`, `_completed`, `_no_show`, `_cancelled`, `_modality_changed` | `med_scheduling.appointment` | `code`, `schedule`, `patient`, `appointment_type`, `billing_code`, `starts_at`, `ends_at`, `status`, `mode`, `modality`; na versão 2, `_confirmed` acrescenta `confirmed_via` e `_cancelled`, `cancel_reason`, `cancelled_via` e `rescheduled_to` (#297) |
| `med_scheduling.return_requested` | `med_scheduling.returnrequest` | `schedule`, `origin`, `patient`, `appointment_type`, `target_date`, `status` |
| `med_records.encounter_signed` | `med_records.encounter` | `code`, `chart`, `patient`, `kind`, `occurred_at`, `seal_digest` |
| `med_records.document_issued` | `med_records.clinicaldocument` | `code`, `chart`, `patient`, `kind`, `seal_digest` |
| `med_records.document_pdf_requested` | `med_records.clinicaldocument` | `code`, `chart`, `patient`; o PDF foi pedido e ainda não existe: espere por ele num job `run_as="actor"` que lê `document_pdfs` ([como](../med_records/docs/service-api.md#eventos-publicados), #464) |
| `med_records.items_consumed` | `med_records.encounterconsumption` | `encounter`, `provider`, `item_ref`, `quantity`, `lot` |
| `med_records.lab_order_issued` | `med_records.laborder` | `code`, `chart`, `patient`, `document`, `seal_digest` |
| `med_records.lab_results_confirmed` | `med_records.labresultset` | `code`, `chart`, `patient`, `status`, `supersedes`, `seal_digest` |
| `med_records.report_issued` | `med_records.examreport` | `code`, `chart`, `patient`, `status`, `replaces` (o laudo que a retificação corrige, ou vazio), `seal_digest`; nunca o exame nem o texto (#359) |
| `med_finance.charge_confirmed`, `charge_paid`, `charge_cancelled`, `charge_written_off`, `charge_write_off_reversed` | `med_finance.charge` | `code`, `desk`, `patient`, `status`, `total`, `origin_app`, `origin_key` |
| `med_finance.payment_registered`, `payment_reversed` | `med_finance.payment` | `charge`, `method`, `amount`, `status` |
| `med_finance.receipt_issued`, `receipt_voided` | `med_finance.receipt` | `number`, `charge`, `amount`, `seal_digest` |

- Toda chave de payload é um campo do modelo declarado em `read_fields` e em `payload_fields` do tipo, nunca em `personal_fields` nem em `sensitive_fields`. FK sai como o `sysid` em texto.
- `mode` da consulta é `booked` (hora marcada) ou `walk_in` (ordem de chegada): na ordem de chegada, `starts_at` e `ends_at` são os limites do período. Quem mostra ou agenda algo pela hora da consulta olha `mode` antes.
- `modality` é `in_person` ou `telehealth`: a consulta copia a do tipo na marcação e a troca até o início, com `appointment_modality_changed`. Uma app de telemedicina abre a sala pelos eventos de uma consulta `telehealth` e a fecha quando ela é cancelada ou volta a ser presencial.
- Os eventos do financeiro não levam pagador, documento nem descrição. Uma app que emite documento fiscal (Receita Saúde, NFS-e) parte de `payment_registered`, registra o pendente na própria app e lê o resto numa ação de quem lê o caixa, por `FinanceService().fiscal_data(actor=..., payment_id=...)`: o consumidor roda sem ator.
- Consumidores rodam em contexto de sistema e precisam ser idempotentes. Nesse contexto só valem os métodos marcados `allow_system`, com `actor=None`: a numeração e o livro do núcleo (alaorneto/skeleton#577) e, para avisar o paciente (#293), `PatientService.contact_for`, `notice_candidates`, `birthday_patients`, `grant_consent_by_patient` e `revoke_consent_by_patient`, e `SchedulingService.appointment_notice`, `confirm_by_patient`, `cancel_by_patient`, `waitlist_offer_candidates`, `book_from_waitlist_by_patient`, `return_notice` e `inactive_patients`; para a chegada pelo link ou pelo totem de uma app (#437), `PatientService.recognize_patient` e `SchedulingService.check_in_by_patient`; para a conversa do paciente com a clínica (#439), `PatientService.recognize_phone` e `SchedulingService.public_schedules`, `public_slots`, `book_by_patient`, `patient_appointments` e `reschedule_by_patient`; para faturar a consulta de convênio (#450), `appointment_notice` diz a carteirinha (`coverage_id`), `PatientService.coverage` a lê e `FinanceService.create_charge_by_origin` aceita o pagador. Cada um devolve só o que o uso declarado precisa e decide ali o que pode sair (consentimento, restrição, óbito, anonimização); a referência está no `docs/service-api.md` de cada app.

## Encaixes de interface

Um encaixe é um lugar que a app dona reserva nas próprias telas para outras preencherem ([encaixes de interface do núcleo](https://github.com/alaorneto/skeleton/blob/v0.44.0/docs/extending.md#encaixes-de-interface)). O add-on registra no `ready()` uma `SlotContribution` com o nome do encaixe; o núcleo filtra (apps ativas, porta, `visible`), roda cada `context` isolado no contexto da requisição e desenha com os componentes dele. Nome, tipo e sujeito de cada encaixe são contrato público da app dona: renomear exige depreciação e versão *major*.

### Os encaixes da suíte

Todos são `audience="member"` (telas da organização). O sujeito é só `sysid` (`UUID`). A coluna "Nome da contribuição" diz a regra do nome: o núcleo guarda um nome por contribuição em todos os encaixes, e a página do paciente tira do código os sufixos `_tab`, `_panel` e `_action` para que um add-on tenha aba, painel e ação do mesmo assunto.

| Encaixe | Tipo | Sujeito | Limite | Onde aparece | Nome da contribuição | Quem já contribui na suíte |
|---|---|---|---|---|---|---|
| `med_patients.header_highlights` | `highlight` | `patient_id` | 6 | Cabeçalho único do paciente, depois da idade e da situação, em todas as abas das quatro apps | `<app>.<nome>` | — |
| `med_patients.notices` | `notice` | `patient_id` | 6 | Logo abaixo do cabeçalho do paciente, antes das abas, em todas as abas | `<app>.<nome>` | — |
| `med_patients.summary` | `panel` | `patient_id` | 12 | Aba Resumo, por `order` | `<app>.<nome>_panel` (código na página: `<app>.<nome>`) | Alergias e medicamentos (`med_records.allergies`, 5), Próxima consulta (`med_scheduling.appointments`, 10), Contato (`med_patients.contact`, 15), Últimas consultas (`med_scheduling.history`, 25), Financeiro (`med_finance.balance`, 30), Convênio (`med_patients.coverage`, 40) |
| `med_patients.tabs` | `tab` | `patient_id` | 12 | Faixa de abas: Resumo primeiro; `order` até 49 fica antes de Cadastro (50); acima de 50, depois | `<app>.<nome>_tab` (código na página: `<app>.<nome>`) | Consultas (`med_scheduling.appointments_tab`, 20), Prontuário (`med_records.chart`, 30; os exames são vistas dentro dela, #464), Financeiro (`med_finance.account`, 40) |
| `med_patients.actions` | `action` | `patient_id` | 4 | Botões do cabeçalho do paciente em Resumo e Linha do tempo (#461), por `order`: o primeiro é a ação principal, à direita; com três ou mais secundárias, elas vão para o menu "…". É um link (`url_name`, com `organization_id` e `patient_id`); `visible` o esconde, `context` não é usado | `<app>.<nome>_action` (código na página: `<app>.<nome>`) | Marcar consulta (`med_scheduling.book_action`, 10: quem marca em alguma agenda), Abrir o prontuário (`med_records.open_chart_action`, 20: quem lê algum arquivo clínico) |
| `med_patients.privacy` | `panel` | `patient_id` | 4 | Cadastro › Privacidade (#461), entre a restrição e o relatório do titular, por `order`; a página é só de quem gere o acesso ao cadastro, e o `context` autoriza o que mostra | `<app>.<nome>` | Quem leu o prontuário (`med_records.reads`, 10: quem lê a trilha de acesso do prontuário) |
| `med_patients.home_pending` | `panel` | `organization_id` | 20 | Início, "Precisa de você": linhas do que o trabalho do dia pede à pessoa ([menu e início](#menu-e-início)) | `<app>.<nome>` | Fatura do sistema (`med_patients.home_invoice`, 110), Confirmar amanhã (`med_scheduling.home_confirm`, 200), Remarcar (`med_scheduling.home_reschedule`, 210), Vaga aberta (`med_scheduling.home_open_slot`, 230), Contas a pagar (`med_finance.home_bills`, 300), Contas a receber (`med_finance.home_receivables`, 310), Diferença no caixa (`med_finance.home_difference`, 320) |
| `med_patients.home_to_finish` | `panel` | `organization_id` | 12 | Início, "Para resolver": linhas do que a pessoa começou e não terminou | `<app>.<nome>` | Rascunhos e laudos (`med_records.home_to_finish`, 10), Exames novos (`med_records.home_new_exams`, 20: quantos resultados que a pessoa pediu ela ainda não viu, #464) |
| `med_patients.home_month` | `highlight` | `organization_id` | 8 | Início, "Mês até hoje": números do mês, sem paciente | `<app>.<nome>` | Consultas do mês (`med_scheduling.home_month`, 10), Dinheiro do mês (`med_finance.home_month`, 20) |
| `med_records.clinical_highlights` | `highlight` | `patient_id`, `chart_id` | 6 | Faixa clínica, depois das alergias: editor e página do atendimento, editor do documento, alergias e medicamentos; nunca na impressão | `<app>.<nome>` | Fora da faixa (`med_records.labs_out_of_range`, 50: quantos exames têm o valor confirmado mais recente, de qualquer conjunto em uso, fora da faixa (#197), sem nomear exame nem valor) |
| `med_records.chart_overview` | `panel` | `patient_id`, `chart_id` | 6 | Aba Prontuário, acima da lista de atendimentos, com o prontuário aberto no arquivo escolhido | `<app>.<nome>` | — |
| `med_records.encounter_draft_actions` | `action` | `patient_id`, `chart_id`, `encounter_id` | 6 | Barra do editor do atendimento em rascunho, só para o autor | `<app>.<nome>` | — |
| `med_records.work_tabs` | `tab` | `organization_id` | 3 | Abas do Prontuário, entre Exames novos e Modelos (#464): o que mais espera por quem atende, como Renovações. A página da aba inclui `med_records/templates/med_records/_nav.html` e põe só a própria rota; a aba atual é reconhecida pelo endereço | `<app>.<nome>` | — |
| `med_records.drafts` | `panel` | `organization_id` | 4 | Meus rascunhos, depois dos atendimentos e documentos (#464): o que a pessoa começou em outra app e não terminou, como receitas; só os dela, com a ação que continua cada um. `None` quando não há nenhum | `<app>.<nome>` | — |
| `med_records.template_tabs` | `tab` | `organization_id` | 3 | Aba Modelos, vista ao lado de "Atendimentos e documentos" (#464), como Receitas favoritas | `<app>.<nome>` | — |
| `med_records.chart_actions` | `action` | `patient_id`, `chart_id` | 4 | Cabeçalho da aba Prontuário, só para quem escreve nele (#464), depois de "Pedir exames", como Nova receita. É um link (`url_name`, `method="get"`): com mais de duas secundárias, todas vão para o menu "…" | `<app>.<nome>` | — |
| `med_records.encounter_draft_panels` | `panel` | `patient_id`, `chart_id`, `encounter_id` | 6 | Coluna ao lado do editor do atendimento, só para o autor (#464): o que já saiu ou falta sair para o paciente em outra app, como a receita. Não leva `<form>` com campo do rascunho; o link de volta é a rota `med_records:encounter_edit` | `<app>.<nome>` | — |
| `med_records.sign_review` | `panel` | `encounter_id` | 6 | Conferência antes de assinar, em "Vai junto" (#464): o que a app faz quando o atendimento é assinado. Só informa; quem age é a app dona, pelo evento `encounter_signed` | `<app>.<nome>` | — |
| `med_records.encounter_panels` | `panel` | `encounter_id` | 12 | Página do atendimento assinado, por `order` (rascunho não tem; #402: o atendimento tem PDF do núcleo, `issue_encounter_pdf`, que a assinatura ICP-Brasil assina e grava como documento derivado) | `<app>.<nome>` | — |
| `med_records.document_panels` | `panel` | `document_id` | 12 | Página do documento emitido, por `order` (#402: o documento tem PDF do núcleo, `issue_document_pdf`, que a assinatura ICP-Brasil assina e grava como documento derivado) | `<app>.<nome>` | — |
| `med_records.report_panels` | `panel` | `report_id` | 12 | Página do laudo emitido, por `order` (#359; a assinatura ICP-Brasil e o envio ao paciente entram aqui) | `<app>.<nome>` | — |
| `med_scheduling.appointment_panels` | `panel` | `appointment_id` | 4 | Página da consulta, depois dos dados da marcação (#302) | `<app>.<nome>` | — |
| `med_scheduling.appointment_actions` | `action` | `appointment_id` | 6 | Barra da página da consulta (a primeira habilitada é a principal) e linha da consulta no quadro da Recepção, da chegada até realizada | `<app>.<nome>` | Atender (`med_records.attend`, 10: chegou e em atendimento, sem rascunho do ator), Continuar atendimento (`med_records.resume`, 10: o mesmo, com o rascunho do ator, #199), Receber (`med_finance.collect`, 20: da chegada até realizada) |
| `med_scheduling.reception_highlights` | `highlight` | `practice_id` | 1 | Recepção, na linha sob o título, depois das contagens da agenda (#319, #462); sem nada a dizer, devolva `None` | `<app>.<nome>` | A receber hoje (`med_finance.receivable_today`, 10: o saldo das contas do dia nos caixas que o ator lê) |
| `med_scheduling.turn_highlights` | `highlight` | `appointment_id`, `patient_id` | 6 | Início de quem atende, no destaque do paciente da vez, só depois da chegada (#460): tom `neutral` entra na linha de detalhe, outro tom vira etiqueta (até 4). Também no Dia de quem atende e em "Antes de atender" na página da consulta (#462), uma linha por destaque, com `detail` e o link de `href_name`; declare `visible` para que quem não lê o prontuário não veja nem o lugar | `<app>.<nome>` | Alergias e último atendimento (`med_records.turn_chart`, 10), Exames fora da faixa (`med_records.turn_labs`, 20) |
| `med_scheduling.tabs` | `tab` | `organization_id` | 3 | Abas da Agenda, entre Recepção e Lista de espera (#462) | `<app>.<nome>_tab` | — |
| `med_finance.charge_panels` | `panel` | `charge_id` | 12 | Página da conta, logo depois de "Receber" | `<app>.<nome>` | — |
| `med_finance.charge_side_panels` | `panel` | `charge_id` | 6 | Coluna ao lado da conta (#465) | `<app>.<nome>` | — |
| `med_finance.receipt_panels` | `panel` | `receipt_id` | 12 | Coluna ao lado do recibo; nunca na impressão | `<app>.<nome>` | — |
| `med_finance.tabs` | `tab` | `organization_id` | 2 | Abas do Financeiro, entre "Contas a pagar" e "Recibos de pagamento" (#465) | `<app>.<nome>` | — |
| `med_finance.patient_views` | `tab` | `patient_id` | 3 | Segundo nível da aba Financeiro do paciente, depois de "Contas" (#466); some sem contribuição | `<app>.<nome>` | — |

`med_example` contribui uma vez em cada encaixe (a lista está no topo de `tests/apps/med_example/slots.py`). Quem vê a tela já foi filtrado pela app dona: a página do paciente exige ler o paciente; as do prontuário, ler o arquivo clínico (a Recepção recebe 404); a da consulta, ler a agenda; as da conta e do recibo, ler o caixa. O núcleo também lista o encaixe `skeleton.dashboard`, que recebe quadros só por `register_dashboard_widget`. Os detalhes de cada tela (moldura, marcação `data-panel`, falhas) estão no `docs/service-api.md` da app dona, nas seções de encaixes.

### Como contribuir

```python
# <sua_app>/apps.py, em ready()
from django.utils.translation import gettext_lazy as _

from skeleton.system.slots import Highlight, SlotContribution, contribute

from .service_api import NutritionService  # o serviço da própria app, nunca o da dona do encaixe


def weight_highlight(*, request, actor, patient_id):
    # Autoriza pelo serviço da própria app (default deny); NotFound esconde a contribuição.
    last = NutritionService().last_weight(actor=actor, patient_id=patient_id)
    if last is None:
        return None  # nada a mostrar
    return Highlight(
        label=_("Peso"), value=last.kg, unit="kg", href_name="<sua_app>:weights", href_args=("patient_id",)
    )


contribute(
    SlotContribution(
        slot="med_patients.header_highlights",
        name="<sua_app>.weight",
        owner_app="<sua_app>",
        label=_("Peso"),
        order=50,
        context=weight_highlight,
    )
)
```

(`NutritionService` e `last_weight` são ilustrativos.)

- **`context(*, request, actor, **sujeito)`** devolve o dado do tipo: `Highlight` (ou até três), `Notice`, o mapeamento entregue ao `template` de um painel, ou `None`/`True`/`False` numa ação. Ele lê só pelo serviço da própria app, sem efeito colateral, e procura os próprios dados pela chave do sujeito. `None` é "nada a mostrar"; `NotFound`, `Forbidden`, `PermissionDenied` e `Unavailable` escondem sem log; outra exceção esconde e vai para o log do núcleo (`slots.contribution_failed`), sem derrubar a tela.
- **Painéis:** os de `med_patients.summary`, `med_records.encounter_panels`, `med_records.document_panels`, `med_finance.charge_panels` e `med_finance.receipt_panels` também são listados pelos serviços da app dona sem requisição (`summary_panel_context` do `service_api` de pacientes, `RecordsService.encounter_panels` e `document_panels`, `FinanceService.charge_panels` e `receipt_panels`), que chamam o `context` com `request=None`: não dependa da requisição num painel. Os painéis da suíte em `med_patients.summary` são adiados (`deferred=True`, #311): o `context` roda na requisição da região (`web:slot-panel`), sem a página em volta. Por isso cada um lê o paciente primeiro (`PatientService().summary`), e um paciente ilegível responde como um inexistente. `summary`, `header` e `page_tabs` leem a linha do paciente uma vez por requisição ([#372](https://github.com/alaorneto/medvita-core/issues/372)): o `visible` de uma aba ou de um destaque que confere o paciente pelo `summary` não paga outra consulta numa página que já desenhou o cabeçalho. Quem contribui um painel novo nesse encaixe faz o mesmo e pode marcá-lo como adiado; o contrato do encaixe não muda. O template recebe o mapeamento, `organization_id`, `slot`, `contribution` e o `sysid` do sujeito; nunca `panel`.
- **Abas do Financeiro (`med_finance.tabs`, #465):** o sujeito é a própria organização. O `visible` confere que `organization_id` é a organização do contexto (`OrganizationService().current`) antes de decidir pela API da app que contribui, e a página da aba repete a autorização.
- **Vistas do Financeiro do paciente (`med_finance.patient_views`, #466):** o sujeito é o paciente e a rota recebe a organização e o `sysid` dele. "Contas" vem primeiro para quem lê um caixa. A página da vista é da app que contribui: estende o cabeçalho com `med_patients/templates/med_patients/_patient_header.html`, a aba `med_finance.account` como a atual, e inclui `med_finance/templates/med_finance/_patient_views.html` (com `organization_id` e `patient_header` no contexto), que marca a vista pelo endereço. Os pacotes do Medvita Business são o caso de uso.
- **Links:** `href_name` (destaque, aviso) e `url_name` (aba, ação) são rotas da própria app com namespace. A rota de uma aba ou ação recebe `organization_id` e todos os parâmetros do sujeito **pelo nome** (`skeleton.E056` confere), reautoriza e nunca recebe outro dado.
- **Conteúdo clínico:** uma contribuição que mostra conteúdo clínico do add-on grava a leitura na trilha do prontuário ([abaixo](#leitura-clínica-na-trilha-do-prontuário)), com `via="slot:<encaixe>"`.

### Contribuir sem depender

A contribuição cita o encaixe só como texto: o add-on não importa a app dona nem a declara em `dependencies` para contribuir ([contribuir para uma app que pode não estar instalada](https://github.com/alaorneto/skeleton/blob/v0.44.0/docs/extending.md#contribuir-para-uma-app-que-pode-não-estar-instalada)).

- **Dona ausente:** sem nenhuma app instalada que declare o encaixe, a contribuição fica registrada e **inerte** (`skeleton_slots` a marca assim); ela aparece no dia em que a dona for instalada e ativada na organização, sem versão nova do add-on.
- **Dona ou add-on desativado:** na organização em que uma das duas apps não está ativa, a contribuição não aparece.
- **Ler a dona é outra coisa:** quem chama o serviço da app dona no `context` ou no `visible` (ler a situação da consulta, o prontuário, a conta) passa a depender dela e a declara em `dependencies`. Um add-on que só mostra os próprios dados pela chave do sujeito não precisa.
- **Nome errado:** o `skeleton.E056` só confere contribuições a encaixes declarados na instalação. Ligue `SKELETON_SLOTS_STRICT = True` em desenvolvimento e na CI para receber `skeleton.W056` num encaixe digitado errado, e teste com a dona instalada.

### Abas e ações: `visible` e `context`

A porta (`table_key` com `action`, ou `capability`) e o `visible` só escondem; quem decide o que a pessoa vê é o `context`, pelo serviço. Nas abas da página do paciente e nas ações da consulta, a suíte monta a lista sem requisição, e a regra muda:

| Encaixe | O que esconde | O `context` |
|---|---|---|
| `med_patients.tabs` | `visible(*, actor, patient_id)` e a porta | **Ignorado.** A faixa das quatro apps vem de `PatientService.page_tabs`, que não roda `context`: esconda a aba pelo `visible`, autorizando pelo serviço da própria app |
| `med_scheduling.appointment_actions` | `visible(*, actor, appointment_id)` e a porta; a situação em que a ação cabe é o `visible`, lendo a consulta pelo `SchedulingService` | Opcional. As telas o rodam pelo núcleo só quando existe: `False` desenha o botão desabilitado, recusa ou falha tira a ação da tela; `SchedulingService.appointment_actions` lista a ação mesmo assim |
| `med_records.encounter_draft_actions` | `visible`, a porta e o editor, que só desenha o encaixe para o autor | Como no núcleo: `None`/`True` habilita, `False` desabilita, recusa esconde |

Uma ação sai como link com `method="get"` (o padrão do núcleo) ou como formulário com CSRF com `method="post"`.

### Ícones

A contribuição do núcleo não tem ícone. As abas e os painéis da suíte na página do paciente mostram o do conceito deles (`CONTRIBUTION_ICONS` em `med_patients/slots.py`, pelo código na página), e as ações da suíte na consulta, o de `ACTION_ICONS` em `med_scheduling/interface_slots.py`. A contribuição de um add-on sai só com o rótulo, salvo a que ainda vem por um registry de tela depreciado com `icon`, que entra no mesmo mapa até a 0.5.0.

### Diagnosticar e testar

- `python -m django skeleton_slots [--app <label>] [--json]` lista cada encaixe com dono, tipo, sujeito e limite e as contribuições em ordem de desenho, com as inertes marcadas. Não roda `context` nem `visible`.
- Prove cada contribuição com o kit do núcleo, `skeleton.testing.slots.assert_slot_contract` ([testar contribuições em encaixes](https://github.com/alaorneto/skeleton/blob/v0.44.0/docs/testing.md#testar-contribuições-em-encaixes)): checks, quem vê, default deny, apps desativadas, isolamento A/B, `context` que falha e links só com `sysid`. Ele pede uma pessoa que veja a contribuição nas organizações A e B, como a `shared_person` do `clinic` (`tests/support.py`). Como as abas e as ações são montadas pela suíte, prove-as também na página que as desenha, como `test_the_tab_keeps_the_slot_contract_on_the_patient_page` e `test_the_action_keeps_the_slot_contract_on_the_appointment_page` em `tests/apps/med_example/tests/test_extension_points.py`.

## Pé das páginas do paciente

Toda página que o paciente abre, no portal ou por um link público, termina com "Falar com a clínica" (#462): nome, telefone com "Ligar", endereço e "Como chegar". O bloco é um só para todas as apps; não o copie. A view lê o contato pelo serviço e a página inclui o template:

```python
# Portal: actor é a pessoa externa. Link público: actor=None, no system_context que o núcleo abriu.
context["clinics"] = SchedulingService().clinic_contacts(actor=actor)
```

```django
{% include "med_scheduling/_clinic_contact.html" with clinics=clinics %}
```

- **Um ou vários consultórios:** sem `practice_id`, vêm todos os da organização e o bloco lista cada um. Passe `practice_id` quando a página é de uma agenda conhecida.
- **Sem telefone e sem endereço, nada é desenhado**, nem o título: a página inclui o bloco sem condição.
- O bloco usa só classes do núcleo, sem folha de estilo da app, e funciona fora do shell da organização. A app declara a dependência de `io.medvita.scheduling` (`>=0.32.0`).
- O telefone de WhatsApp da clínica não aparece: o sistema não guarda esse número.

## Registries de regra

Funções exportadas pelo `service_api` da app dona, chamadas no `ready()` do add-on, que por isso declara a dona em `dependencies`. Todas recusam (`ValueError`) código duplicado com outro conteúdo ou fora do formato `<app_label>.<nome>` da app que chama, e só valem com a app que registra ativa na organização.

| App dona | Função | Para quê |
|---|---|---|
| `med_patients` | `register_timeline_provider(code, provider)` | Itens na linha do tempo do paciente: `provider(*, actor, patient_id, before, limit)` autoriza e devolve até `limit` `TimelineEntry` com `at <= before`; o título nunca leva dado de saúde |
| `med_patients` | `register_consent_purpose(ConsentPurpose(code, label, description, utility_notices=False))` | Finalidade de consentimento. Só marque `utility_notices=True` para avisos de utilidade |
| `med_patients` | `register_notice_sender(channel, sender)` | [Enfileirar avisos ao paciente](#avisos-ao-paciente) pelo canal preferido, com consentimento (#409) |
| `med_patients` | `register_retention_guard(code, guard)` | Veto à anonimização ou exclusão de paciente; `guard(patient_id=...)` devolve `RetentionHold(reason, until)` (até quando veta, contado do último registro de hoje; #461), o motivo em texto, sem a data, ou `None`; uma guarda que falha também veta |
| `med_patients` | `register_patient_data_provider(code, provider)` | Seção do relatório "dados do titular": `provider(*, actor, patient_id)` devolve pares (rótulo, valor) |
| `med_patients` | `register_setup_step(SetupStep(code, label, url_name, is_done, order, description=""))` | Passo do assistente "Configuração da clínica" ([configurações](#configurações)) |
| `med_patients` | `register_clinic_timezone(code, provider)` | O fuso do relógio da clínica em que as páginas da suíte mostram as horas (#217): `provider(*, actor)` devolve o nome IANA, lido pelo serviço da app, ou `None`; vale o primeiro provedor de app ativa, depois o padrão da organização e o da instância. A agenda registra o do consultório |
| `med_patients` | `register_portal_patients(code, resolver)` | Os pacientes por quem a pessoa externa do portal age: `resolver(*, actor, access_id)` devolve os `sysid` que a app ligou àquele acesso, ou `(sysid, escopos)` de `PORTAL_SCOPES` para só parte do paciente (#423: um acompanhante); cada método do portal pede o seu escopo; só os da app que admitiu a pessoa são consultados, e a agenda marca pelo portal só para eles (`SchedulingService.book_external`); as consultas (`portal_appointments`), os recibos (`FinanceService.portal_receipts`), os documentos emitidos (`RecordsService.portal_documents`, #424) e os consentimentos (`PatientService.grant_consent_in_portal`) do portal partem dos mesmos pacientes (#416, #418, #419) |
| `med_records` | `register_section_type(SectionType(code, label, fields, version, has_text))` | Tipo de seção estruturada do atendimento; `fields` são `SectionField(name, label, kind, required, unit, min, max, choices)` com `kind` em `text`, `long_text`, `integer`, `decimal`, `boolean`, `choice`, `date`, `icd10_list`. Uma `version` nova convive com as antigas: o formulário usa a maior, a seção gravada guarda a dela |
| `med_records` | `register_document_kind(DocumentKind(code, label, default_body, notice, editor=""))` | Tipo de documento clínico; o texto padrão aceita só `{{patient_name}}`, `{{date}}` e `{{professional_name}}`, trocados literalmente. O código é o `kind` que `document_issued` publica. Com `editor` (`<app>:<rota>`, da própria app), só a tela da app escreve, emite e substitui o documento ([editor próprio](../med_records/docs/service-api.md#documento-com-editor-próprio); #477) |
| `med_records` | `register_consumable_provider(code, provider)` | Itens que o atendimento registra como consumidos (estoque, vacinas): `provider(*, actor)` devolve os `ConsumableItem(ref, label, unit)` que o ator pode escolher; a assinatura publica `items_consumed` com a referência, sem a descrição nem o paciente |
| `med_records` | `register_report_template(ReportTemplate(code, label, sections, fields, exam_codes, phrases, version))` | Modelo de laudo de exame de uma especialidade (#358): `sections` são `ReportSection(name, label, default_text, required)`, `fields` os valores tipados (`SectionField` de tipo texto, inteiro, decimal, sim/não, opção ou data), `exam_codes` os códigos TUSS de 8 dígitos que ele lauda; a mesma versão com conteúdo diferente é recusada, e o laudo guarda a versão com que foi escrito |
| `med_records` | `register_lab_scope(code, scope)` | Quem pode pedir quais exames (#187): `scope(*, actor)` decide pelo serviço do add-on (o conselho do ator, o que a clínica liberou) e devolve `LabScope(markers, panels)`, `frozenset` de códigos de marcador e de painel ou `None` (tudo). Vale ao acrescentar itens ao pedido e de novo na emissão, com `Forbidden("lab_scope")` fora dele; com mais de uma regra ativa vale a interseção, e uma regra que falha não deixa pedir nada. Sem regra, só o conselho na ficha restringe |
| `med_records` | `register_pregnancy_status_provider(code, provider)` | A gestação ativa de um paciente para os resultados de exames (#188): `provider(*, actor, patient_id, on)` autoriza pelo serviço do add-on e devolve o trimestre na data da coleta (`"t1"`, `"t2"`, `"t3"`) ou `None`. A resposta é fotografada no conjunto de resultados e escolhe as faixas de gestante; vence o que o profissional informaria, e sem provedor ativo a página pergunta o trimestre. Um provedor que falha é ignorado (vale o informado); no sexo masculino a gestação é sempre `none` |
| `med_records` | `register_document_note(code, provider)` | Uma linha da app no fim do texto do documento emitido, dentro do selo (#445): `provider(*, actor, patient_id, kind, encounter_id, issued_at)` autoriza pelo serviço do add-on e devolve a linha (até 300 caracteres, sem quebra) ou `None`; uma falha fica de fora sem impedir a emissão. A Telemedicina diz "emitido por telemedicina" (CFM 2.314/2022, art. 13) |
| `med_scheduling` | `register_completion_warning(code, provider)` | O que avisar antes de concluir uma consulta (#199): `provider(*, actor, appointment_id)` autoriza pelo serviço do add-on e devolve `CompletionWarning(message, url_name, link_label)` ou `None`; a confirmação de "Concluir a consulta" mostra os avisos e a conclusão continua possível. Só situação, nunca conteúdo clínico: o prontuário avisa do atendimento em rascunho |
| `med_scheduling` | `register_row_marks(code, provider, rows="appointment")` | O que a app sabe das linhas da Recepção ou da lista de espera (`rows="waitlist"`) (#462): `provider(*, actor, ids)` responde por todas as linhas de uma vez, com `{id: RowMark(kind, text, tone, detail)}`, autorizando pelo serviço do add-on. `payment` mantém na lista quem saiu sem pagar, `reminder` diz o que aconteceu com a mensagem ao paciente ("Não entregue", `danger`), `info` é o resto. Nunca conteúdo clínico |
| `med_scheduling` | `register_type_pricing(TypePricing(code, read, save))` | O preço dos tipos de atendimento (#463): `read(*, actor)` devolve `TypePrices(items, writable, taken)` ou `None`, e `save(*, actor, code, label, amount, expected_revision, idempotency_key)` cria o item ou dá a ele um preço novo a partir de hoje, em centavos inteiros. A app dos preços autoriza as duas; quem só lê vê o preço sem o campo. O financeiro registra |
| `med_scheduling` | `register_booking_portal(BookingPortal(code, status))` | Como está o portal em que o paciente marca (#463): `status(*, actor)` devolve `BookingPortalStatus(is_open, url, configure_url_name)` ou `None`. A conferência da marcação online de uma agenda passa a mostrar o portal e o endereço para copiar; sem registro, ela pede para conferir o portal |
| `med_finance` | `register_charge_origin(ChargeOrigin(app_label, label, third_party=False))` | App que cria contas por `FinanceService.create_charge(origin_app=..., origin_key=...)`; a mesma origem devolve a mesma conta. Com `third_party=True` (#450), quem deve é um terceiro (a operadora do convênio), e a conta fica fora de `patient_balance` |
| `med_finance` | `register_bill_origin(BillOrigin(app_label, label))` | App que lança contas a pagar por `FinanceService.create_bill(origin_app=..., origin_key=...)` (o repasse do Medvita Business, por exemplo); a mesma origem devolve as mesmas contas (#231) |
| `med_finance` | `register_payment_link(code, provider)`, `register_charge_notices(code, provider)`, `register_payment_consequence(code, provider)` (#465) | App que gera o link de pagamento, que avisa o paciente sozinha ou que emite um documento sobre o pagamento: o link entra no texto de "Cobrar", os avisos no histórico da conta, e o que acontece com o documento na confirmação do estorno. Só leitura, com a app ativa ([contrato](../med_finance/docs/service-api.md#pontos-de-extensão)) |
| `med_finance` | `register_month_checks(code, provider)`, `register_month_files(code, provider)` (#466) | App que tem algo a conferir antes de o mês ir ao contador (notas por enviar, linhas do banco por conferir) ou um arquivo para ele (o Receita Saúde, as notas): a conferência aparece em Resultado com o link de onde se resolve, e o arquivo entra na lista e no ZIP "Baixar tudo para a contabilidade" ([contrato](../med_finance/docs/service-api.md#pontos-de-extensão)) |
| `med_finance` | `FinanceService.register_online_payment(origin=<app_label>, ...)` | App que recebe por um provedor de pagamento (o Pagamento online do Medvita Business): no job dela, em `system_context`, registra o pagamento confirmado pelo provedor, sem caixa aberto, na conta online do caixa, com a tarifa; só ela o estorna (`reverse_online_payment`). O passo de configuração dela chama `enable_online_payments` nos caixas anteriores à 0.22.0 (#413) |

Um pacote de especialidade registra os próprios tipos de seção (por exemplo, `<app>.ophthalmic_exam` com acuidade visual e pressão intraocular) e de documento; o prontuário os valida e mostra como os básicos.

### Avisos ao paciente

A app que pede um aviso depende apenas de Pacientes. Use uma chave estável por operação, com o prefixo da app e o identificador do registro de origem. O contato fica entre Pacientes e o provedor.

```python
from applications.med_patients.service_api import PatientService

result = PatientService().send_notice(
    actor=actor,
    patient_id=patient_id,
    purpose="med_patients.contact",
    text=notice_text,
    idempotency_key=f"my_app:notice:{record_id}",
)
```

O serviço consulta `contact_for` a cada tentativa, inclusive nas repetições. `result.queued` indica que o provedor aceitou o pedido. Se `result.duplicate` for verdadeiro, a fila já conhecia o aviso. Na recusa, `result.reason` traz um código de `CONTACT_REASONS` ou `no_sender`. O serviço nunca tenta outro canal. A finalidade `med_patients.contact` já permite avisos de atendimento. Finalidades de marketing ficam fora deste fluxo.

A app que entrega os avisos registra sua função em `ready()`. A chave do registry combina o label da app que chama e o canal.

```python
from applications.med_patients.service_api import register_notice_sender

register_notice_sender("whatsapp", queue_notice)
register_notice_sender("phone", queue_notice)
```

- Só participa uma app ativa na organização. Dois provedores ativos para o mesmo canal causam `Unavailable` com o código `ambiguous_notice_sender` antes da entrega de dados. Para `email`, o padrão é o `MailService` do núcleo.
- `queue_notice(*, actor, patient_id, purpose, channel, destination, text, idempotency_key)` recebe apenas o destino do canal escolhido. Preserve o ator e o contexto, inclusive `actor=None` em jobs. Grave o aviso na própria app dentro da transação e entregue depois do commit. Guarde contato e texto como dados pessoais. Nunca os inclua em logs, erros, auditoria, eventos ou payloads de jobs. O job recebe só identificadores.
- O provedor recebe uma chave opaca por organização, paciente, finalidade e chave de origem. Ele garante a idempotência no seu registro, devolve `"queued"` ou `"duplicate"` e levanta `Conflict("idempotency_mismatch")` se a mesma chave trouxer outro conteúdo. A deduplicação vale no provedor que aceitou o aviso, durante a retenção dele. Falhas do provedor viram `Unavailable` com código `notice_sender_failed`.

O dublê em `tests/apps/med_example/notices.py` ilustra o contrato sem enviar mensagens reais.

## Registries de tela depreciados

Os registries de tela que cada app tinha (abas, painéis e ações) estão **depreciados desde a 0.4.0 da suíte e saem na 0.5.0** (#178). Até lá, cada um é um envelope do encaixe que o substitui: converte o DTO antigo na `SlotContribution` equivalente, chama `contribute` e emite `DeprecationWarning` com o nome do encaixe. O add-on que ainda os chama continua aparecendo; o novo contribui direto no encaixe.

| Função depreciada | Use o encaixe | Contribuição gerada |
|---|---|---|
| `register_patient_section(PatientSection(code, label, url_name, order, visible, icon))` | `med_patients.tabs` | `<code>_tab`, com a rota, o `visible` e o ícone do DTO |
| `register_summary_panel(SummaryPanel(code, label, template, order, visible, context, icon))` | `med_patients.summary` | `<code>_panel`; o `context(actor=..., patient_id=...)` antigo roda sem a requisição |
| `register_appointment_action(AppointmentAction(code, label, url_name, statuses, order, icon))` | `med_scheduling.appointment_actions` | `<code>_action`, `POST`, com as `statuses` como `visible` (lidas pelo `SchedulingService`) |
| `register_encounter_panel(EncounterPanel(...))`, `register_document_panel(DocumentPanel(...))` | `med_records.encounter_panels`, `med_records.document_panels` | `<code>_encounter`, `<code>_document`; um painel de link vira um painel com "Abrir" (`med_records/templates/med_records/_panel_link.html`) |
| `register_charge_panel(ChargePanel(...))`, `register_receipt_panel(ReceiptPanel(...))` | `med_finance.charge_panels`, `med_finance.receipt_panels` | `<code>_charge`, `<code>_receipt`; um painel de link vira um painel com "Abrir" (`med_finance/templates/med_finance/_panel_link.html`) |

O que já mudou para quem ainda os usa:

- O template de um painel recebe o que o encaixe dá (`organization_id`, `slot`, `contribution`, o `sysid` e o mapeamento do `context`), não mais `panel`.
- A rota de uma aba ou ação recebe `organization_id` e o `sysid` **pelo nome** (`patient_id`, `appointment_id`), como o núcleo resolve; uma rota que os recebia com outros nomes precisa ser renomeada.
- O código na página (`data-panel`, `PatientSectionInfo.code`, `AppointmentActionInfo.code`) continua o `code` do DTO; ao migrar para o encaixe, ele passa a ser o nome da contribuição (sem `_tab` e `_panel` na página do paciente).
- O `icon` do DTO entra em `CONTRIBUTION_ICONS` ou `ACTION_ICONS`; a contribuição direta não tem ícone ([ícones](#ícones)).

Para migrar, troque a chamada pela `contribute` do encaixe da tabela, com o `visible` e o `context` na assinatura do núcleo (`context(*, request, actor, **sujeito)`), e prove com `assert_slot_contract`. `tests/apps/med_example/tests/test_deprecated_registries.py` mostra a equivalência.

## Perfis de acesso

A suíte declara os perfis da clínica ([perfis da suíte](access-model.md#perfis-da-suíte), [perfis de acesso das apps do núcleo](https://github.com/alaorneto/skeleton/blob/v0.44.0/docs/access-control.md#perfis-de-acesso-das-apps)). Ativadas as apps, o núcleo mantém em cada organização um papel e um grupo geridos por perfil; o administrador só põe e tira pessoas do grupo.

| Perfil (`id`) | Grupo | Oferecido por |
|---|---|---|
| `med_patients.reception` | Recepção | `med_patients` |
| `med_patients.health_professional` | Profissional de saúde | `med_patients` |
| `med_patients.physician` | Médico | `med_patients` |
| `med_patients.clinic_admin` | Administrador da clínica | `med_patients` |
| `med_finance.finance` | Financeiro | `med_finance` |

Um add-on com contêineres próprios não pede ao administrador que monte papéis à mão: ele soma as permissões de tabela deles a esses perfis em `runtime.access_profile_contributions` do manifesto, pelo `id`, e pode oferecer perfis próprios em `runtime.access_profiles` ([perfis de acesso no manifesto do núcleo](https://github.com/alaorneto/skeleton/blob/v0.44.0/docs/extending.md#manifest-ativação-e-superfícies-próprias)). Um add-on de nutrição, por exemplo (nomes ilustrativos):

```json
"access_profiles": [
  {"id": "nutri.nutritionist", "label": "Nutricionista", "description": "Atende e escreve nas fichas de nutrição concedidas.",
   "table_permissions": [{"table_key": "nutri.nutritionfile", "actions": ["read", "update"]}]}
],
"access_profile_contributions": [
  {"profile": "med_patients.health_professional",
   "table_permissions": [{"table_key": "nutri.nutritionfile", "actions": ["read", "update"]}]}
]
```

- **Só permissão de tabela, só das próprias tabelas.** Cada entrada é um `SecuredRecord` exposto da própria app (`skeleton.E057`); capacidade não existe em perfil. Pôr alguém num grupo nunca dá administração.
- **Permissão de tabela não é acesso a registro.** Quem lê cada contêiner continua decidido pelas concessões por registro do `setup` do add-on. Nele, `AccessService().profile_group(actor=..., profile_id=...)` acha o grupo do perfil para vir marcado, como fazem as quatro páginas de `setup` da suíte; o administrador confirma antes de enviar.
- **Contribuir sem depender.** A contribuição a um perfil que nenhuma app instalada oferece fica inerte; o perfil existe na organização só com a app que o oferece ativa, e desativar o add-on retira dos perfis as permissões dele na mesma transação.
- **Conteúdo clínico** nunca vai para Recepção, Financeiro ou Administrador da clínica: contribua com tabela clínica só para Profissional de saúde, Médico ou um perfil próprio. O perfil próprio usa o prefixo `<sua_app>.` e aparece na tela de acesso como "Oferecido por <app>".

`tests/test_access_profiles.py` confere os perfis da suíte; os manifestos de `med_scheduling`, `med_records` e `med_finance` são exemplos de contribuição.

## Busca global

A caixa de busca do cabeçalho do núcleo procura um termo em tudo que a pessoa lê na organização, ordena os resultados dentro de cada grupo pelos sinais de contexto das apps (#393, #394; alaorneto/skeleton#1382) e, aberta sem termo, mostra os acessos recentes da pessoa (#392; alaorneto/skeleton#1384) ([busca global do núcleo](https://github.com/alaorneto/skeleton/blob/v0.44.0/docs/extending.md#busca-global), alaorneto/skeleton#1245). Na suíte, quase tudo que se procura pelo nome ou pelo código é tabela derivada, que a marcação `TableSpec.global_search` não aceita; por isso **toda app da suíte, e todo add-on, registra os conceitos principais dela como provedores de busca** no `ready()`. Cada provedor procura pelo serviço da própria app, com a autorização dela, devolve título, detalhe, endereço da tela, `ref` (`sysid`) e `concept`, e registra `resolve` para os recentes.

| Grupo | Provedor | `concept` | Procura por | Abre | Porta (`table_key`, leitura) |
|---|---|---|---|---|---|
| Pacientes | `med_patients.patients` | `med_patients.patient` | nome, nome social, responsável, código (`P123`), CPF e fim do telefone, como a lista de pacientes (`PatientService.lookup`) | página do paciente | `med_patients.patientregistry` |
| Agendas | `med_scheduling.schedules` | `med_scheduling.schedule` | nome da agenda, nome, especialidade e número do conselho do profissional | página da agenda | `med_scheduling.schedule` |
| Consultas | `med_scheduling.appointments` | `med_scheduling.appointment` | número da consulta (`A123`) | página da consulta | `med_scheduling.schedule` |
| Prontuários | `med_records.charts` | `med_records.chart` | o paciente, como em Pacientes, quando ele tem prontuário num arquivo que a pessoa lê clinicamente | prontuário do paciente | `med_records.archive` |
| Contas | `med_finance.charges` | `med_finance.charge` | número da conta (`C123`) | página da conta | `med_finance.cashdesk` |
| Fornecedores | `med_finance.suppliers` | `med_finance.supplier` | nome, ou início do CNPJ ou CPF | página do fornecedor | `med_finance.payablewallet` |
| Pessoas | `skeleton.people` (do núcleo) | — | nome e email dos membros, para quem vê a lista de membros | o vínculo na área de acesso | capacidade `members.view` |

```python
# <sua_app>/search.py, chamado no ready() da app
from django.urls import reverse
from django.utils.translation import gettext_lazy

from skeleton.system.search_providers import (
    HitBadge,
    ProviderHit,
    ProviderResults,
    SearchProvider,
    SearchSignal,
    Signal,
    register_search_provider,
    register_search_signal,
)
from skeleton.tenancy.context import current_context

CONCEPT = "nutri.plan"


def plan_hit(org, plan):
    return ProviderHit(
        label=plan.title,
        url=reverse("nutri:plan", args=(org, plan.sysid)),
        detail=plan.code,
        ref=plan.sysid,
        concept=CONCEPT,
    )


def search_plans(*, actor, term, limit):
    from .service_api import NutriService

    found = NutriService().find_plans(actor=actor, query=term, limit=limit + 1)
    org = current_context().organization_id
    hits = tuple(plan_hit(org, plan) for plan in found[:limit])
    return ProviderResults(hits=hits, has_more=len(found) > limit)


def resolve_plans(*, actor, refs):
    from .service_api import NutriService

    org = current_context().organization_id
    return {
        plan.sysid: plan_hit(org, plan) for plan in NutriService().plans_by_id(actor=actor, plan_ids=tuple(refs)[:50])
    }


def annotate_patient_plans(*, actor, refs):
    from .service_api import NutriService

    badge = HitBadge(text=gettext_lazy("Plano alimentar ativo"), tone="neutral")
    return {
        patient_id: Signal(badge=badge, weight=15)
        for patient_id in NutriService().patients_with_active_plan(actor=actor, patient_ids=tuple(refs)[:20])
    }


PLANS = SearchProvider(
    name="nutri.plans",
    owner_app="nutri",
    label=gettext_lazy("Planos alimentares"),
    search=search_plans,
    order=70,
    table_key="nutri.nutritionfile",
    action="read",
    concept=CONCEPT,
    resolve=resolve_plans,
)
PATIENT_PLANS = SearchSignal(
    name="nutri.patient_plans",
    owner_app="nutri",
    concept="med_patients.patient",
    providers=("med_patients.patients",),
    annotate=annotate_patient_plans,
    order=80,
    table_key="nutri.nutritionfile",
    action="read",
)


def register():
    register_search_provider(PLANS)
    register_search_signal(PATIENT_PLANS)
```

- **Um provedor por conceito que a pessoa procura pelo nome ou pelo código**, não por tabela: cada um é pelo menos uma consulta por busca. O título é o que a tela da app já mostra (nome, ou o número quando o conceito é achado pelo número); o detalhe confirma o registro (código, situação). `order` põe o grupo na posição: a suíte usa de 10 a 60, e o núcleo põe Pessoas em 900; um add-on usa de 70 em diante.
- **Sempre pelo serviço da app.** O provedor chama o `service_api` da própria app (e o de outra, só no sentido das dependências, como o prontuário chama `PatientService.lookup`), nunca um modelo de outra app. A porta só esconde o grupo: quem decide o que aparece é a autorização do serviço, e as regras da app (leitura clínica por concessão, tratamento restrito) valem como em qualquer tela.
- **Nunca conteúdo clínico nem `sensitive_fields`**: nem no que se procura, nem no título, nem no detalhe. Dado pessoal no título e no detalhe é dado de tela: não vai para log, evento nem URL, e o endereço do resultado leva só `sysid` (o núcleo descarta o endereço que repete o termo).
- **Termo que não diz nada não acha todo mundo.** Se o termo não sobra com nenhuma palavra ou não tem o formato do código procurado, o provedor devolve vazio.
- **Recusa e erro do serviço somem o grupo** (`Forbidden`, `NotFound`): o núcleo trata como "nada a mostrar" e as outras apps continuam. Leia de outra app só o que a pessoa lê: o nome do paciente no detalhe da consulta vem de `PatientService.summaries`, e quem lê a agenda sem ler o cadastro vê a consulta sem o nome.
- **Aparecer no resultado não abre nada.** O prontuário não grava na trilha porque o paciente apareceu na busca; grava quando a pessoa abre a página.
- **Documente e teste na mesma mudança.** O provedor entra na tabela acima, no `docs/spec.md` da app e no `AGENTS.md` dela; o teste mostra o que cada perfil acha e o que nunca acha, como `tests/test_global_search.py`, que também reprova uma app da suíte sem provedor.

### Acessos recentes (#392)

Ao abrir um objeto na tela de detalhe (`GET` bem-sucedido com o objeto legível; nunca em `HEAD`, lista, busca, redirecionamento ou API), a app chama `record_recent_access(actor=request.user, concept="<app>.<conceito>", ref=obj.sysid)` (`skeleton.service_api.search`). O núcleo grava em `on_commit` só `(organização, pessoa, concept, ref, accessed_at)`, sem copiar nome, detalhe nem URL. Quando a pessoa abre a paleta (`Ctrl K`) ou a página de busca sem termo, o núcleo chama `resolve(*, actor, refs)` de cada provedor visível em lote, usando a mesma função de título e detalhe do provedor.

- Quem perdeu acesso, o paciente anonimizado ou excluído e a app desativada somem da lista sem erro.
- O `resolve` passa pelo `request_memo` quando relê paciente, fuso ou arquivos clínicos, e nunca grava na trilha de leitura do prontuário (`AccessLog`).
- A app de referência [`tests/apps/med_example/search.py`](../tests/apps/med_example/search.py) e [`tests/apps/med_example/urls.py`](../tests/apps/med_example/urls.py) mostram um add-on gravando e resolvendo o próprio conceito (`med_example.board`).

### Sinais de contexto (#393, #394)

Um `SearchSignal` anota resultados de um `concept` (inclusive de outra app, sem inverter dependências) devolvendo por `ref` um `Signal(badge=HitBadge(text, tone), weight=0..100)`. O núcleo ordena cada grupo pelo **maior** peso de cada item (nunca a soma), preservando a ordem do provedor em empate, e desenha até duas pílulas (texto até 40 caracteres + um dos cinco tons fixos: `brand`, `warning`, `neutral`, `success`, `danger`). A ordem dos grupos não muda.

**Convenção de pesos da suíte e de add-ons:**

| Faixa | Significado | Exemplos |
|---|---|---|
| 90–100 | Agora (acontecendo ou esperando na clínica) | Em atendimento (95), Aguardando desde 14:10 (90) |
| 70–89 | Hoje e pendência da própria pessoa | Pronto para assinar (85), Consulta hoje às 14:30 (80), Seu atendimento em rascunho (75), Sua agenda (70) |
| 40–69 | Pendência da clínica | 3 aguardando (60), Atendido hoje às 09:10 (60), Conta/Pagamento vencido (55), Faltou hoje (50), Vence hoje (45), Conta em aberto (40) |
| 10–39 | Próximo e informativo | Consulta em 18/12 (30), Na lista de espera (20), Nota de add-on (15), Aniversário hoje (10), Aberto por você hoje (10, do núcleo) |

Quando uma consulta é na agenda do próprio profissional, `med_scheduling` soma `+3` ao peso da situação (até 100) sem mudar o texto.

**Sinais registrados pela suíte:**

| Sinal | Conceito e grupos | Pílula e tom | Peso | Porta (`table_key`, leitura) |
|---|---|---|---|---|
| `med_scheduling.patient_day` / `med_scheduling.chart_patient_day` | `med_patients.patient` em Pacientes; `med_records.chart` em Prontuários | `Em atendimento` (`brand`), `Aguardando desde HH:MM` (`warning`), `Consulta hoje às HH:MM` (`neutral`), `Atendido hoje às HH:MM` (`success`), `Faltou hoje` (`danger`), `Consulta em DD/MM` (`neutral`), `Na lista de espera` (`warning`) | 95 / 90 / 80 / 60 / 50 / 30 / 20 (+3 na própria agenda) | `med_scheduling.schedule` |
| `med_scheduling.schedule_owner` | `med_scheduling.schedule` em Agendas | `Sua agenda` (`neutral`) | 70 | `med_scheduling.schedule` |
| `med_scheduling.schedule_day` | `med_scheduling.schedule` em Agendas | `<N> aguardando` (`warning`) | 60 | `med_scheduling.schedule` |
| `med_patients.birthday` | `med_patients.patient` em Pacientes | `Aniversário hoje` (`neutral`) | 10 | `med_patients.patientregistry` |
| `med_records.own_encounter` / `med_records.own_chart_encounter` | `med_patients.patient` em Pacientes; `med_records.chart` em Prontuários | `Pronto para assinar` (`brand`), `Seu atendimento em rascunho` (`neutral`) — só do próprio ator, com leitura clínica | 85 / 75 | `med_records.archive` |
| `med_finance.patient_charges` | `med_patients.patient` em Pacientes | `Conta vencida` (`danger`), `Conta vence hoje` (`warning`), `Conta em aberto` (`warning`) | 55 / 45 / 40 | `med_finance.cashdesk` |
| `med_finance.charge_due` | `med_finance.charge` em Contas | `Vencida há N dia(s)` (`danger`), `Vence hoje` (`warning`) | 55 / 45 | `med_finance.cashdesk` |
| `med_finance.supplier_due` | `med_finance.supplier` em Fornecedores | `Pagamento vencido` (`danger`), `Pagamento vence hoje` (`warning`) | 55 / 45 | `med_finance.payablewallet` |

- Cada sinal autoriza pelo `service_api` da própria app em lote (até 20 `ref` por chamada, com `request_memo`), nunca em `system_context`. Recusa ou erro tira só a pílula daquele sinal.
- Nunca leve conteúdo clínico (`sensitive_fields`), tipo ou motivo da consulta, nem valor em dinheiro numa pílula. `tests/apps/med_example/search.py` registra `med_example.patient_notes` sobre `med_patients.patient` como exemplo de add-on.

## Menu e início

Um add-on entra no menu e no Início pelos registros do núcleo, na mesma ordem das quatro apps e sem que este repositório o conheça ([#460](https://github.com/alaorneto/medvita-core/issues/460)). Os números abaixo são o contrato: um item novo usa um número livre entre os vizinhos, e mudar um número publicado muda o menu de todas as clínicas. Item e quadro só aparecem com a app ativa na organização.

### Ordem do menu

Declare em `runtime.navigation[]` o `subject` e o `order` da tabela. O menu mostra a cada pessoa o que ela usa, decidido por permissão, nunca pelo nome do papel: `capability` ou `permission` no manifesto, ou um predicado em `register_navigation_visibility("<rota>", visible)` quando a regra depende dos registros da pessoa (a agenda que ela altera, o caixa em que recebe).

| Assunto | Item (`order`) |
|---|---|
| **Atendimento** | Agenda 110 · Recepção 115 · Pacientes 120 · Prontuário 130 · Mensagens de quem atende o balcão 135 · Pré-consulta 140 · Teleconsulta 145 · Nutrição 150 · Alimentos 155 · Mensagens de quem só acompanha 160 |
| **Meu trabalho** | Mensagens de quem atende pacientes 210 · Meu repasse 220 |
| **Balcão** | Financeiro de quem só recebe 310 · Pacotes 320 · Estoque 330 |
| **Financeiro** | Financeiro 410 · Notas e recibos 420 · Pacotes 430 · Repasse 440 · Conciliação 450 |
| **Gestão** | Indicadores 510 · Estoque 520 · Equipamentos 530 · Pacientes de quem só consulta 540 |

Um item com mais de um lugar (Pacientes, Financeiro, Mensagens, Pacotes, Estoque) é uma entrada por lugar, cada uma com a sua rota, que abre a mesma tela, e um predicado que nunca aceita a mesma pessoa em duas: `med_patients:list` e `med_patients:consult`, `med_finance:home` e `med_finance:counter`. `variants` do núcleo não serve a esse caso: ele decide por permissão de tabela, que é igual para todos os membros. Notas e recibos é **uma** entrada, da app que emite a nota.

O número ao lado de um item vem de `register_navigation_count("<rota>", count)`. A suíte registra dois: `med_records:home` (os rascunhos da própria pessoa) e `med_finance:home` (as contas a pagar vencidas ou de hoje, para quem paga). As contagens de uma página dividem 100 ms: conte com uma consulta.

### Quadros do início

Registre um `DashboardWidget` com `region` e `order` desta tabela. A região `now` tem um destaque por pessoa e usa `skeleton/web/components/now-panel.html`; `main` e `side` já vêm num cartão com o título.

| Região | Quadro (`order`) | De quem |
|---|---|---|
| `now` | Agora 10 (`med_scheduling.now`: paciente da vez ou sala de espera) · Próximo passo da configuração 30 (`med_patients.clinic_setup`) | quem atende, quem fica na recepção; quem gere o acesso, enquanto falta um passo |
| `main` | Meu dia 10 (`med_scheduling.my_day`) · Precisa de você 20 (`med_patients.home_pending_box`) · A pagar nos próximos 7 dias 30 (`med_finance.payables_week`) · Hoje na clínica 40 (`med_scheduling.clinic_today`) | quem atende · quem tem linha para ele · quem paga · quem gere |
| `side` | Para resolver 10 (`med_patients.home_to_finish_box`) · Mensagens 15 (livre para o add-on) · Amanhã 20 (`med_scheduling.tomorrow`) · Primeiro horário livre 30 (`med_scheduling.first_free`) · No caixa 40 (`med_finance.cash_today`) · Mês até hoje 50 (`med_patients.home_month_box`) | conforme o acesso de cada app |

Prefira uma **linha** num quadro que já existe a um quadro novo. "Precisa de você" e "Para resolver" juntam as linhas de todas as apps pela ordem da contribuição:

- **`med_patients.home_pending`:** 100 equipe e sistema · 200 confirmar amanhã · 210 remarcar · 220 conversas sem resposta · 230 vaga aberta · 240 pré-consultas · 300 contas · 350 notas fiscais · 400 pacotes e repasse · 500 equipamentos · 600 estoque.
- **`med_patients.home_to_finish`:** 10 rascunhos e laudos · 20 exames novos · 30 renovações · 40 planos alimentares.
- **`med_patients.home_month`:** 10 consultas · 20 dinheiro · 30 pacotes · 40 satisfação.

```python
# <sua_app>/apps.py, em ready()
contribute(
    SlotContribution(
        slot="med_patients.home_pending",
        name="<sua_app>.home_waiting",
        owner_app="<sua_app>",
        label=_("Conversas sem resposta"),
        order=220,
        visible=answers_patients,  # (*, actor, organization_id): para quem é, lido uma vez por requisição
        context=waiting_rows,  # {"rows": [{"title": ..., "detail": ..., "icon": "email", "action": {...}}]} ou None
        template="skeleton/web/components/action-list.html",
    )
)
```

- **`visible` diz para quem é, `context` diz o que há.** O `visible` roda com a página, então lê só o que já fica guardado na requisição (`request_memo`), sem consulta por item; o `context` roda na requisição adiada do quadro. O quadro aparece se alguma contribuição é para a pessoa e diz "Nada precisa de você agora." quando nenhuma tem linha.
- **Uma linha, uma ação.** A ação leva à tela que resolve ou é um `POST` com CSRF para uma rota da própria app, que confere a revisão; nunca pula um passo da tela completa. Sem nome de paciente numa linha que só conta.
- **O destaque do paciente da vez** mostra as duas primeiras ações habilitadas de `med_scheduling.appointment_actions` com `order` abaixo de 20: Atender 10, Chamar 15, Ver evolução 16. As do balcão (Receber 20) ficam de fora. O que o profissional precisa saber entra por `med_scheduling.turn_highlights`: peso anterior e plano que vence, por exemplo. Contribuição com dado do prontuário lê pelo `RecordsService`, que registra a leitura.
- **A saudação** vem de `register_home_heading`, uma por app; a primeira que responde vale: `med_scheduling` 10 (quem atende e a recepção), `med_finance` 20 (quem paga as contas), `med_patients` 30 (os demais). Um add-on não registra a dele.

`tests/test_suite_menu.py` confere os números publicados e o menu de cada perfil, e `tests/test_home.py`, o Início.

## Configurações

As páginas de configuração das apps aparecem na seção **Medvita** da área de configuração da organização (`/o/<org>/admin/`), um cartão por assunto, enquanto a app está ativa e só para quem tem `apps.manage` ([guia de implantação](deployment-guide.md#2-administrador-da-clínica) para os cartões da suíte; [arquitetura](architecture.md#identidade-das-apps) para o desenho). Um add-on leva as dele do mesmo jeito:

- A seção é `med_patients.clinic` e o manifesto dos pacientes a declara com as áreas dela. Uma tela de add-on entra numa área pelo nome, em `settings_area`, sem declarar nada nem depender da app de pacientes no manifesto; área sem tela não aparece:

| Área (`settings_area`) | Cartão | Ordem das telas na área |
|---|---|---|
| `med_patients.clinic_data` | Dados da clínica | Configuração da clínica 5 · Pacientes 10 |
| `med_patients.agenda` | Agenda | Agenda 10 · Painel e totem da recepção 20 |
| `med_patients.records` | Prontuário | Prontuário 10 · Pré-consulta 20 · Assinatura digital 30 · Assistente 40 · Interoperabilidade 50 · Laboratórios 60 |
| `med_patients.finance` | Financeiro e notas | Caixas e preços 10 · Pagamento online 20 · Notas fiscais 30 · Recibos de saúde 40 |
| `med_patients.messages` | Mensagens e portal | Lembretes 10 · Pesquisa 20 · Modelos de mensagem 30 · WhatsApp 40 · Portal 50 · Termos 60 · Teleconsulta 70 |
| `med_patients.nutrition` | Nutrição | Nutrição 10 · Lista do nutricionista 20 · Validação 30 · Alimentos 40 · Quem usa 50 |
| `med_patients.assets` | Equipamentos e estoque | Equipamentos 10 · Estoque 20 |

- As telas de uma área são as abas dela. `med_patients/templates/med_patients/_settings_tabs.html` desenha a linha de abas: inclua-o no `settings_page.html` do add-on com `own_tabs` (o template com os links da própria app, sem `<nav>`) e `own_label`. Quem administra vê as telas da área com as abas da app no lugar da tela atual; quem só configura o que é dele vê as abas da app.
- Declare em `runtime.administration.screens` **uma** tela `scope: "organization"`, `kind: "custom"`, `organization_admin_only: true`, com `section_id`, `settings_area`, `label`, `order` (os da tabela) e `url_name` = `<sua_app>:settings` ([telas nas áreas de configuração do núcleo](https://github.com/alaorneto/skeleton/blob/v0.44.0/docs/application-admin-ui-plan.md)).
- O núcleo exige `apps.manage` na rota declarada como tela; ela só redireciona para a primeira aba. As abas ficam em `settings/<conceito>/…`, com nomes de rota que começam com `settings`, e mantêm a autorização própria: quem configura sem administrar a organização (como a Recepção na agenda e o Financeiro na tabela de preços) chega a elas pelo link explícito "Configurar …" da rotina.
- Cada página de configuração estende um `settings_page.html` do add-on, que estende `med_patients/templates/med_patients/settings_base.html`: o menu lateral fica o de configuração do começo ao fim. Lista com "Novo …" no cabeçalho, criar e editar em página própria, um formulário por página, e nada de configuração no menu de rotina do add-on ([interface](interface.md)).
- Um passo do assistente "Configuração da clínica" (#242) vai por `register_setup_step` ([registries de regra](#registries-de-regra)): `order` decide a posição (equipe 5, pacientes 10, agenda 20–26, prontuário 30, caixa 40, preços 42, contas a pagar 45), `is_done(actor=...)` diz se está concluído. Só os passos das quatro apps da suíte contam e bloqueiam; o de um add-on é opcional (#463), aparece em "Ligue quando quiser" com a frase de `description` e abre quando os outros terminam. A página do passo estende `med_patients/templates/med_patients/setup_step.html` (cabeçalho "Passo N de M" ou "Opcional", a lista dos passos ao lado e `_setup_actions.html`), pede `PatientService.setup_flow(actor=..., current=<código>)`, leva ao `pending` quando o fluxo está `blocked`, mostra o que já existe quando o passo está feito e, salvo o formulário, volta a `med_patients:clinic_setup`, que abre o próximo passo pendente.

`tests/test_settings_screens.py` confere as telas da suíte: a seção Medvita para o administrador, nada para quem não tem `apps.manage` nem para outra organização, e as abas abertas aos leitores delas. `tests/test_settings_area.py` confere o menu de configuração em toda rota `settings…`, os menus de rotina sem rota de configuração e o limite de um formulário com campos por página.

## Leitura clínica na trilha do prontuário

A trilha de leitura do prontuário registra toda leitura de conteúdo clínico ([conformidade](compliance.md#trilha-de-leitura-do-prontuário)). Um add-on com conteúdo clínico próprio (avaliação nutricional, plano alimentar, o que uma contribuição de encaixe mostra) grava a leitura dele na mesma trilha:

```python
RecordsService().record_read(
    actor=actor,
    chart_id=chart_id,
    target_app="<sua_app>",
    target_table="<sua_app>.<tabela>",
    target_id=row.sysid,
    action="read",
    via="slot:med_patients.summary",
)
```

- O add-on autoriza a própria leitura e chama em seguida. O método autoriza pela leitura do prontuário (`NotFound` para prontuário ilegível, sem gravar), não devolve conteúdo e não lê nada do add-on.
- `target_app` é conferida pela pilha de chamadas: só a própria app, ativa (`Forbidden("foreign_app")`, `Unavailable`). `target_table` é tabela dela com `TableSpec`; `action` é `read`, `print` ou `export`; `via` é um código interno curto, sem dado pessoal.
- O prontuário vem do sujeito do encaixe (`chart_id` nos do prontuário) ou de `RecordsService().charts_for_patient(actor=..., patient_id=...)`. A trilha mostra o nome da app e o rótulo da tabela, com a mesma janela de 5 minutos das leituras do prontuário.
- `charts_for_patient`, `chart` e a conferência da trilha em `record_read` são lidos uma vez por requisição ([#364](https://github.com/alaorneto/medvita-core/issues/364)): a contribuição de um add-on pede o prontuário que a página já leu sem pagar outra consulta, e vários `record_read` do mesmo prontuário custam a leitura dele e a das linhas recentes, uma vez. Não guarde `ChartInfo` por conta própria além da requisição.

É contrato de todo add-on que lê conteúdo clínico: a trilha só cobre o que ele grava. `ExampleService.read_note`, em `tests/apps/med_example/service_api.py`, é o exemplo; a referência completa está em [`med_records/docs/service-api.md`](../med_records/docs/service-api.md#pontos-de-extensão).

## Selo como base de assinatura

`Encounter`, `ClinicalDocument` e `Receipt` são selados pelo núcleo; o `seal_digest` sai nos eventos. Uma app de assinatura digital assina esse resumo e o confere com `RecordSealService().verify(...)`, sem tocar nas tabelas das quatro apps. Num painel do atendimento ou do documento, `RecordsService().verify_encounter` e `verify_document` conferem o selo pela leitura do arquivo, sem gravar na trilha.

## Como criar um add-on

1. Crie a app no repositório dela com `skeleton_startapp` e declare em `dependencies` do manifesto as apps da suíte cujo serviço ela chama, com a faixa da versão corrente; as que ela só preenche por encaixe ou perfil não precisam estar lá.
2. Importe das apps da suíte só o `service_api` e do núcleo só as superfícies públicas.
3. No `ready()`, contribua nos encaixes das telas ([encaixes](#encaixes-de-interface)) e chame os registries de regra de que precisar ([registries](#registries-de-regra)), com nomes `<sua_app>.<nome>` (e `_tab`/`_panel` na página do paciente). Não use os registries de tela depreciados.
4. Ponha o item de menu, as linhas do Início e as telas de configuração nos lugares e números publicados ([menu e início](#menu-e-início), [configurações](#configurações)).
5. Esconda abas e ações pelo `visible`, autorize todo `context` pelo serviço da própria app e grave na trilha toda leitura de conteúdo clínico (`record_read`).
6. Registre os conceitos principais do add-on na busca global ([busca global](#busca-global)), um provedor por conceito, pelo serviço da própria app.
7. No manifesto, dê as permissões das suas tabelas aos perfis da suíte (`runtime.access_profile_contributions`) e declare as telas de configuração (`runtime.administration.screens`); no `setup`, marque os grupos dos perfis com `AccessService.profile_group`.
8. Consumidores de evento rodam em contexto de sistema e são idempotentes ([eventos](#eventos-de-domínio)).
9. Teste com a fixture `clinic` e os serviços públicos, prove cada contribuição com `assert_slot_contract` e confira `skeleton_slots` com `SKELETON_SLOTS_STRICT = True`.

A app de referência executável é [`tests/apps/med_example/`](../tests/apps/med_example/): uma contribuição em cada encaixe (`slots.py`), todos os registries de regra, consumidores de `appointment_completed` e `encounter_signed`, a leitura na trilha e a conferência do selo, sem alterar as quatro apps. Os testes dela (`tests/apps/med_example/tests/`) provam cada ponto com a app ativa e desativada, passam cada contribuição no kit do núcleo (`test_extension_points.py`), cobrem os encaixes por tela (`test_patient_slots.py`, `test_records_slots.py`, `test_scheduling_finance_slots.py`), os registries depreciados (`test_deprecated_registries.py`) e a trilha (`test_record_read.py`). Ela entra em `SKELETON_DEV_APPS` nos testes e nunca é empacotada.
