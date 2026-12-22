# med_scheduling: Agenda médica

Regras do núcleo: `AGENTS.md` do Skeleton (link no [`AGENTS.md` da raiz](../AGENTS.md)). Regras da suíte: [`../AGENTS.md`](../AGENTS.md). Este arquivo só traz o que é próprio desta app.

## Propósito e limites

Configuração do consultório (profissionais, salas, tipos de atendimento), grade de horários com períodos de hora marcada e de ordem de chegada, bloqueios, consultas com situação, encaixe, fila de chegada, lista de espera e recepção. Projeta as consultas no `skeleton_calendar`.

**Não faz:** dado clínico, valores (só guarda o `billing_code` opaco que o financeiro resolve; o preço digitado na página do tipo é lido e gravado pela app dos preços, por `register_type_pricing`, #463), agendamento online pelo paciente, lembretes. O envio de avisos é de outra app; esta só dá o que eles leem e registra a resposta do paciente (#293).

## Tabelas

- Contêineres `Practice` (o consultório e a configuração) e `Schedule` (a agenda de um profissional, sala ou equipamento).
- Derivadas do consultório: `Professional`, `Room`, `AppointmentType`, `WaitlistEntry`. Da agenda: `AvailabilityRule`, `ScheduleBlock`, `ScheduleAppointmentType`, `Appointment`, `ReturnRequest` (o retorno pedido numa consulta, #203). De `AvailabilityRule`, a dois saltos da agenda: `AvailabilityRuleType`; de `Appointment`, também a dois saltos, `AppointmentMove` (o histórico das remarcações, #206).
- Nome, conselho e CPF do profissional são `personal_fields`; observações da consulta e da lista de espera, o recado e o motivo da dispensa do pedido de retorno e a marca de prioridade da consulta são `sensitive_fields`.

## Serviços e pontos de extensão

- Oferece `SchedulingService`, os encaixes `med_scheduling.appointment_actions` e `med_scheduling.appointment_panels` (`interface_slots.py`; `slots.py` é a conta dos horários livres) e, depreciado até a 0.5.0, `register_appointment_action`, que contribui nele (#178).
- Publica `appointment_booked`, `_rescheduled`, `_confirmed`, `_arrived`, `_arrival_undone`, `_started`, `_completed`, `_no_show`, `_cancelled`, `_modality_changed` e `return_requested`.
- Os métodos `allow_system` (#293) só aceitam `actor=None` dentro de `system_context` (job ou consumidor de outra app); os "pelo paciente" e as listas recusam uma pessoa. Nenhum deles devolve observação, prioridade ou dado clínico.
- Consome `PatientService` e o `CalendarService` do núcleo.
- Contribui para a página do paciente (aba, linha do tempo, relatório do titular) e para a lista de configuração, em `integration.py`.
- Superfícies: páginas em `views.py` e API REST em `api.py`; nenhuma consulta modelo, só os serviços.
- Busca global (`search.py`, #315, #392, #393): `med_scheduling.schedules` ("Agendas", conceito `med_scheduling.schedule`: nome da agenda, nome, especialidade e conselho do profissional) e `med_scheduling.appointments` ("Consultas", conceito `med_scheduling.appointment`: só pelo número, `appointments(code=...)`). Ambos devolvem `ref` e `concept`, resolvem acessos recentes em lote (`resolve_schedules`, `resolve_appointments` via `appointments_by_id`) e gravam acesso nas telas `schedule_view` e `appointment_view` em `GET`. O detalhe da consulta leva a hora no relógio da clínica, o nome do paciente por `PatientService.summaries` (só para quem lê o cadastro) e a situação, nunca as observações. Sinais de contexto: `med_scheduling.patient_day` / `med_scheduling.chart_patient_day` sobre `patients_day` (situação do dia no relógio da clínica, próximos 7 dias ou lista de espera, +3 na própria agenda; nunca tipo, motivo, profissional ou sala) e `med_scheduling.schedule_owner` / `med_scheduling.schedule_day` sobre `schedules_day` ("Sua agenda" e "`<N>` aguardando").
- Configuração em **Configurações › Agenda médica** (`settings/*`, `docs/interface.md` da raiz, #238): consultório, profissionais, salas, tipos de atendimento e agendas (grade, tipos, marcação online e acesso) abrem com o menu de configuração e uma página por formulário. O menu de rotina (`_nav.html`) nunca leva a `settings*`; quem configura sem `apps.manage` chega pelos links explícitos ("Configurar a agenda" / "Configurar as agendas"). Os passos de configuração inicial (`setup/*`) pertencem ao assistente "Configuração da clínica" (#242).

## Invariantes do domínio

1. A situação da consulta só muda pela máquina de `transitions.py`; `completed`, `no_show` e `cancelled` são finais.
2. Duas consultas ativas não se sobrepõem na mesma agenda, salvo encaixe; a marcação trava a agenda.
3. O evento projetado no calendário nunca leva nome, telefone ou observação do paciente.
4. O acesso de uma agenda e o do calendário dela mudam juntos, só por `set_schedule_access`.
5. A observação da recepção só sai no detalhe de uma consulta; nunca em lista, evento, notificação, linha do tempo ou log.
6. A lista de espera é do grupo de gestão do consultório; ninguém é marcado a partir dela sem decisão da recepção. A decisão pode ser tomada uma vez, na agenda: com `offer_waitlist` ligada (desligada por padrão), a vaga cancelada é oferecida a quem espera e o primeiro que aceitar pelo link é marcado (`book_from_waitlist_by_patient`, `booked_via="patient_link"`).
6a. Confirma ou cancela uma consulta quem escreve na agenda, ou o próprio paciente pela mensagem (`confirm_by_patient`, `cancel_by_patient`), que grava a origem `patient_link` em vez de uma pessoa e só vale para o horário que a mensagem mostrou, antes de a consulta começar.
7. A agenda sem linha em `ScheduleAppointmentType` atende todos os tipos ativos; com linhas, só os listados. Toda marcação passa por essa conferência (`_type_duration`), inclusive encaixe, lista de espera e remarcação para outra agenda.
8. A duração de uma marcação é a informada, depois a da agenda para o tipo, depois a do tipo. A consulta guarda a cópia da forma de pagamento e do código de cobrança do tipo: mudar o tipo não muda consulta marcada.
9. Grade e tipos da agenda usam a revisão da agenda como CAS; quem troca um deles dá revisão nova à agenda.
10. O período sem linha em `AvailabilityRuleType` (e sem o `appointment_type` antigo, que só é lido) atende todos os tipos da agenda; com linhas, só os listados. O encaixe dispensa a lista do período, nunca a da agenda.
11. `set_availability` compara a grade com a existente: o período que continua mantém a linha, e os tipos de um período são excluídos antes dele (a rota de acesso passa pelo período vivo). Os tipos dos períodos são lidos em lote.
12. O modo é do período e a marcação o diz (`mode`): hora num período de ordem de chegada, ou o contrário, é `mode_mismatch`. As regras puras estão em `slots.py` (hora marcada), `plan.py` (períodos do dia, sessão, lotação) e `queue.py` (ordem de chamada).
13. A consulta de ordem de chegada não tem hora: `starts_at` e `ends_at` são os limites do período, e agenda mais início do período identificam a sessão. Nenhuma conferência de sobreposição vale dentro da sessão; a lotação (vagas, ou minutos abertos) vale, salvo encaixe; bloqueio nunca é dispensado.
14. O número de chegada é dado só na chegada, com a agenda travada, e nunca é repetido nem reaproveitado na sessão. Toda operação que trava agenda e consulta trava a agenda antes.
15. A marca de prioridade (`is_priority`) só sai em `QueueEntry` e `AppointmentDetail`; nunca em `AppointmentInfo`, evento, notificação, calendário, linha do tempo ou log.
16. A consulta de ordem de chegada não tem evento próprio no calendário: a sessão tem um, "Ordem de chegada · N pacientes", refeito a cada marcação, remarcação e cancelamento.
17. O único JavaScript da app é `static/med_scheduling/med_scheduling.js`, opcional e ligado por `data-*`: nenhuma página depende dele.
18. Toda página é `@practice_page` (nunca `@tenant_page()` direto): é o `clinic_page` do `med_patients`, que ativa o fuso do consultório (o provedor `med_scheduling.practice` desta app, #217), e hora exibida, dia corrente e hora digitada usam esse relógio, não o da preferência de quem lê.
19. O dia alterado são linhas de `AvailabilityRule` com `on_date`; o dia que as tem segue só elas (`slots.windows_on`). A grade semanal é lida e gravada com `on_date` vazio e nunca toca nelas.
20. Trocar os períodos de um dia só move consultas confirmado (`convert_existing`) e com a lista vista (`expected_affected`), conferida com a agenda travada; só se move para a ordem de chegada, e a grade semanal nunca converte: recusa a troca de modo sob consultas vivas (`plan_conflicts`).
21. A agenda médica é a tela do calendário da clínica (#245): o `skeleton_calendar` é uma biblioteca do núcleo e não tem páginas de membro. Baixar o `.ics` (`calendar-ics`) e emitir o link de assinatura (`calendar-subscribe`, só em `POST` com CSRF e `Cache-Control: no-store`) acontecem nas páginas desta app, chamando `CalendarService.export_calendar` e `CalendarService.issue_calendar_link`. A app não guarda nem registra o token do link (o núcleo guarda só o resumo e relê o acesso a cada pedido). `calendar_bridge.py` continua o único módulo que fala com o `skeleton_calendar`, e as regras de consulta valem só para o calendário de uma agenda.
22. O calendário de uma agenda é gerenciado por esta app no núcleo (`source_app`): `create_schedule` o cria marcado e `claim_schedule_calendars` marca os antigos, sem migration de dados. O serviço do núcleo recusa renomear, compartilhar ou excluir um calendário gerenciado (`managed_calendar`), então o acesso dele só muda pela agenda (`set_schedule_access`); todo evento projetado é privado e leva o tipo e o código, a contagem da sessão ou "Bloqueio", nunca o paciente.
23. Bloquear um período com pacientes marcados exige ter mostrado quem são (#462): `block_schedules` confere o `seen_token` com as agendas travadas e recusa com `bookings_changed` quando a lista mudou. Quem fica no bloqueio aparece em A remarcar, nunca some calado.
24. O que outra app sabe de uma linha da Recepção ou da lista de espera chega por `register_row_marks`, uma chamada para a lista inteira, e as ações, por `actions_by_appointment`: nunca uma leitura por linha.
25. "Antes de atender" vem só do encaixe `med_scheduling.turn_highlights`, numa região adiada que só existe quando alguma contribuição é visível para a pessoa. Esta app não importa o prontuário.
26. O aviso ao paciente sai por job (`med_scheduling.reschedule_notice`), que carrega só o identificador da consulta e confere o consentimento em `med_patients` na hora de enviar.

## Testes e especificação

- Testes: `python -m pytest med_scheduling/tests -q -n auto` a partir da raiz, com o ambiente de `docs/development.md`.
- Especificação: `docs/spec.md`, decisões em `docs/adr.md` e contrato do serviço em `docs/service-api.md`, todos neste pacote.
