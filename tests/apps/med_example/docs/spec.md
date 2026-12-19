# Exemplo de extensão

App de referência dos testes do repositório. Nunca é publicada.

## Contract

Um quadro (`ExampleBoard`, contêiner) com notas sobre pacientes (`ExampleNote`, derivada). Consome `med_scheduling.appointment_completed` e `med_records.encounter_signed` e grava uma nota por evento. Registra um provedor de linha do tempo, uma finalidade de consentimento, uma guarda de retenção, um provedor de relatório do titular, um passo de configuração, um tipo de seção, um tipo de documento, um provedor de itens consumidos e uma origem de conta. Pelos encaixes, sem os registries de tela depreciados (#178), contribui uma vez em cada encaixe declarado pelas quatro apps (`slots.py`, #179), só pelo nome do encaixe: na página do paciente, a aba e o painel do Resumo (`med_example.notes_tab` e `med_example.notes_panel`, código `med_example.notes` na página), um destaque (`med_example.note_count`, quantas notas, com link) e um aviso (`med_example.keep_notice`, nota marcada para guardar); no prontuário, um destaque da faixa clínica (`med_example.chart_note_count`), um painel da aba Prontuário (`med_example.chart_overview`), uma ação do rascunho do atendimento (`med_example.draft_look`) e os painéis do atendimento assinado (`med_example.signature`) e do documento emitido (`med_example.document`, um link); na agenda, a ação de consulta `med_example.look` (POST, na consulta que chegou); no financeiro, os painéis da conta (`med_example.fiscal`) e do recibo (`med_example.receipt`, um link). Cada `context` ou `visible` autoriza por um serviço: `ExampleService.notes` (leitura do quadro e do paciente) ou o serviço dono do sujeito (`RecordsService.chart`, `verify_encounter`, `verify_document`; `SchedulingService.appointment`; `FinanceService.charge`, `receipt`), sem gravar leitura na trilha; um painel de link recebe do próprio `context` o `sysid` que a rota pede.

Em `ready()`, registra também um provedor de avisos para `whatsapp` e `phone` (#409). O dublê de `notices.py` guarda os avisos só dentro de `capture_notices()` durante o teste, sem tráfego externo. A mesma chave com conteúdo diferente gera conflito.

## Acceptance

- Cada ponto de extensão funciona com a app ativa e some com ela desativada.
- Toda contribuição a um encaixe passa no kit do núcleo (`assert_slot_contract`, os oito passos de `SLOT_CONTRACT_STEPS`) com uma pessoa das organizações A e B; todo encaixe declarado pelas quatro apps tem contribuição da app.
- A aba e a ação, que a página do paciente e a da consulta desenham pelo filtro da suíte (`PatientService.page_tabs`, `SchedulingService.appointment_actions`, que não rodam `context`), cumprem o mesmo contrato nas próprias páginas.
