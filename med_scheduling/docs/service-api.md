# API de serviços: Agenda médica

Referência de `SchedulingService` (`applications.med_scheduling.service_api`). O contrato geral está na [API de serviços do núcleo](https://github.com/alaorneto/skeleton/blob/v0.42.0/docs/service-api.md).

## Visão geral

`SchedulingService` dá às outras apps e às superfícies desta app o consultório, as agendas, as consultas e a lista de espera da organização atual, com a autorização do ator do contexto. Todos os métodos exigem a app ativa (`Unavailable`), contexto de organização e `actor` igual ao do contexto. Comandos rodam num savepoint da transação do chamador. Registro inexistente, de outra organização ou ilegível respondem o mesmo `NotFound`.

## Dependência

`app_id`: `io.medvita.scheduling`. Faixa no manifesto do consumidor: a versão corrente da suíte, `>=0.1.0,<0.2.0` na primeira linha. Importe só o módulo `service_api` desta app.

<!-- BEGIN GENERATED: tools/service_reference.py -->

## Serviços

### `SchedulingService`

#### `actions_by_appointment(*, actor, appointment_ids) -> tuple[AppointmentActions, ...]`

``appointment_actions`` of up to 200 appointments of a list (#462), in the order asked.

- **Autorização:** leitura de cada agenda (cada ação autoriza a própria página).
- **Erros:** InvalidInput para mais de 200 identificadores ou identificador inválido.
- **Efeitos:** nenhum.

#### `add_appointment_type(*, actor, code='', name, duration_minutes=30, color='blue', billing_code='', requires_room=False, idempotency_key=None, payment_kind='private', modality='in_person', online_booking=False, discreet=False) -> AppointmentTypeInfo`

Add a kind of appointment; the code is unique in the practice.

- **Autorização:** alteração no consultório.
- **Erros:** NotFound; Forbidden; InvalidInput; Conflict("integrity_conflict") para código já usado.
- **Efeitos:** grava o tipo; a mesma chave do mesmo ator devolve o já criado.

#### `add_block(*, actor, schedule_id, starts_at, ends_at, reason='other', note='', idempotency_key=None) -> BlockInfo`

Block a period of a schedule; it shows as busy in the schedule's calendar too.

- **Autorização:** alteração na agenda.
- **Erros:** NotFound; Forbidden; InvalidInput para período sem fuso ou invertido, motivo desconhecido ou observação acima de 200 caracteres.
- **Efeitos:** grava o bloqueio e o projeta no calendário como evento gerenciado ("Bloqueio").

#### `add_room(*, actor, name, kind='room', idempotency_key=None) -> RoomInfo`

Add a room or a piece of equipment.

- **Autorização:** alteração no consultório.
- **Erros:** NotFound; Forbidden; InvalidInput, também para nome de outra sala ativa.
- **Efeitos:** grava a sala; a mesma chave do mesmo ator devolve a já criada.

#### `add_to_waitlist(*, actor, patient_id, earliest_date, appointment_type_id=None, schedule_id=None, preferred_period='any', latest_date=None, priority='normal', note='', idempotency_key) -> WaitlistInfo`

Put a patient on the waitlist of the practice.

- **Autorização:** alteração no consultório e leitura do paciente.
- **Erros:** NotFound (consultório, paciente, tipo ou agenda ilegível); Forbidden se só lê o consultório; InvalidInput para período, prioridade, datas ou observação inválidos; Conflict("patient_inactive", "processing_restricted").
- **Efeitos:** grava a entrada; a mesma chave do mesmo ator devolve a já criada.

#### `agenda_use(*, actor) -> AgendaUse`

What the agenda is to the actor (#460): whether it attends, books at the desk or manages.

- **Autorização:** vínculo ativo do ator; só as agendas que ele lê.
- **Erros:** nenhum além do contrato.
- **Efeitos:** nenhum.

#### `appointment(*, actor, appointment_id) -> AppointmentDetail`

One appointment with its notes, the times of each state and where it was before each reschedule.

- **Autorização:** leitura da agenda.
- **Erros:** NotFound para consulta inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `appointment_actions(*, actor, appointment_id) -> tuple[AppointmentActionInfo, ...]`

Actions of other apps for the current state of an appointment, by order then code.

- **Autorização:** leitura da agenda (cada ação autoriza a própria página).
- **Erros:** NotFound para consulta ilegível.
- **Efeitos:** nenhum.

#### `appointment_notice(*, actor, appointment_id) -> AppointmentNotice`

What a notice to the patient says of an appointment (#295): when, where, with whom.

- **Autorização:** leitura da agenda; ``actor=None`` em ``system_context`` (um job ou consumidor), com a consulta na organização do contexto.
- **Erros:** NotFound para consulta inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `appointment_types(*, actor, active_only=True) -> tuple[AppointmentTypeInfo, ...]`

Kinds of appointment of the practice.

- **Autorização:** leitura do consultório.
- **Erros:** NotFound sem consultório legível.
- **Efeitos:** nenhum.

#### `appointments(*, actor, schedule_id=None, patient_id=None, start=None, end=None, status=None, cursor=None, page_size=50, modality=None, code='') -> Page[AppointmentInfo]`

Appointments of the schedules the actor reads, by start time, filtered.

- **Autorização:** leitura de cada agenda.
- **Erros:** InvalidInput para filtro, número, cursor ou tamanho de página inválidos.
- **Efeitos:** nenhum.

#### `appointments_by_id(*, actor, appointment_ids) -> tuple[AppointmentInfo, ...]`

Up to 50 appointments by id in one read (#310), in the order asked: what ``appointment`` gives in ``appointment`` for each.

- **Autorização:** leitura de cada agenda.
- **Erros:** InvalidInput para mais de 50 identificadores ou identificador inválido.
- **Efeitos:** nenhum.

#### `availabilities(*, actor, schedule_ids) -> tuple[ScheduleAvailabilityInfo, ...]`

The weekly grids of up to 200 schedules in one read (#283), in the order asked.

- **Autorização:** leitura de cada agenda.
- **Erros:** InvalidInput para mais de 200 identificadores ou identificador inválido.
- **Efeitos:** nenhum.

#### `availability(*, actor, schedule_id) -> tuple[AvailabilityRuleInfo, ...]`

The weekly grid of a schedule, by weekday and start.

- **Autorização:** leitura da agenda.
- **Erros:** NotFound para agenda ilegível.
- **Efeitos:** nenhum.

#### `availability_conflicts(*, actor, schedule_id, rules) -> tuple[PlanConflict, ...]`

The appointments from today on that a new weekly grid would leave in a period of the other mode.

- **Autorização:** leitura da agenda.
- **Erros:** NotFound para agenda ilegível; InvalidInput para faixa inválida ou sobreposta.
- **Efeitos:** nenhum.

#### `available_slots(*, actor, schedule_id, start_date, end_date, appointment_type_id=None, duration_minutes=None) -> tuple[Slot, ...]`

Free slots of a schedule between two dates (inclusive, at most 62 days).

- **Autorização:** leitura da agenda.
- **Erros:** NotFound para agenda ou tipo ilegível; InvalidInput para intervalo invertido ou acima de 62 dias, ou duração fora de 5 a 480 minutos.
- **Efeitos:** nenhum.

#### `block_room(*, actor, room_id, starts_at, ends_at=None, reason='other', note='', origin_key='', idempotency_key=None) -> RoomBlockInfo`

Block a room or a piece of equipment from ``starts_at``, until ``ends_at`` or its release (#432).

- **Autorização:** alteração no consultório; ou só o sistema, com ``origin_key``.
- **Erros:** NotFound; Forbidden; InvalidInput para período sem fuso ou invertido, motivo desconhecido, observação acima de 200 caracteres ou origem ausente no sistema.
- **Efeitos:** grava o bloqueio.

#### `block_schedules(*, actor, schedule_ids, starts_at, ends_at, reason, idempotency_key, seen_token, note='', ask_to_reschedule=False) -> BlockedPeriod`

Block one period of up to 20 schedules at once, knowing who is booked in it (#462).

- **Autorização:** alteração em cada agenda; uma recusada não bloqueia nenhuma.
- **Erros:** NotFound; Forbidden; InvalidInput; Conflict("bookings_changed") quando alguém marcou, remarcou ou cancelou no período depois de a pessoa ver a lista.
- **Efeitos:** grava um bloqueio por agenda, projeta cada um no calendário e, se pedido, notifica com a agenda, o período e a contagem, nunca o paciente. A mesma chave devolve os bloqueios já feitos.

#### `blocks(*, actor, schedule_id, start, end) -> tuple[BlockInfo, ...]`

Blocks of a schedule that overlap a window.

- **Autorização:** leitura da agenda.
- **Erros:** NotFound; InvalidInput para janela sem fuso, invertida ou acima de 400 dias.
- **Efeitos:** nenhum.

#### `book(*, actor, schedule_id, patient_id, appointment_type_id, starts_at, duration_minutes=None, fit_in=False, notes='', payment_kind=None, room_id=None, idempotency_key, mode='booked', modality=None, acknowledged=None, coverage_id=None, return_request_id=None) -> AppointmentInfo`

Book an appointment; a fit-in skips the grid and the overlap check, never a block.

- **Autorização:** alteração na agenda e leitura do paciente.
- **Erros:** NotFound (agenda, paciente, tipo ou sala ilegível); Forbidden se só lê a agenda; InvalidInput (horário sem fuso, duração fora de 5 a 480, modo, forma de pagamento, modalidade, observação longa, sala exigida pelo tipo, aviso desconhecido, convênio que não é do paciente ou não vale no dia, pedido de retorno de outro paciente); Conflict("type_not_allowed", "slot_unavailable", "mode_mismatch" para hora num período de ordem de chegada ou o contrário, "session_full", "room_unavailable", "patient_inactive", "processing_restricted", "invalid_transition" para pedido de retorno que já saiu da fila; com ``acknowledged``, "past_time" e "fit_in_overlap").
- **Efeitos:** código da sequência sem lacunas, consulta gravada, evento no calendário e ``med_scheduling.appointment_booked`` publicados; a mesma chave devolve a já marcada.

#### `book_by_patient(*, actor, schedule_id, appointment_type_id, patient_id, starts_at, idempotency_key) -> AppointmentInfo`

Book the slot a patient chose from a conversation with the clinic (#439), as in ``book_external``.

- **Autorização:** só em ``system_context`` (``actor=None``), pela publicação da agenda e do tipo.
- **Erros:** Forbidden com um ator; NotFound para agenda ou tipo não publicado ou chave de outro paciente; InvalidInput para horário sem fuso ou chave inválida; Conflict("slot_unavailable"), Conflict("rate_limited"), Conflict("patient_inactive") para paciente inativo, restrito, anonimizado ou de outra organização.
- **Efeitos:** código da sequência, consulta gravada, evento no calendário e ``med_scheduling.appointment_booked``.

#### `book_external(*, actor, schedule_id, appointment_type_id, patient_id, starts_at, idempotency_key) -> AppointmentInfo`

Book, from the portal, a free slot of a published kind for a patient the person acts for.

- **Autorização:** só no portal, pela publicação da agenda e do tipo e pelo vínculo do paciente; nenhuma concessão na agenda.
- **Erros:** Forbidden fora do portal; NotFound para agenda ou tipo não publicado e paciente não ligado; InvalidInput para horário sem fuso ou chave inválida; Conflict("slot_unavailable"), Conflict("rate_limited") acima de 3 marcações do paciente em 24 horas ou de 30 na agenda em uma hora, Conflict("patient_inactive"), Conflict("processing_restricted").
- **Efeitos:** código da sequência, consulta gravada, evento no calendário e ``med_scheduling.appointment_booked`` com a pessoa externa como ator; a mesma chave devolve a mesma consulta.

#### `book_from_waitlist(*, actor, entry_id, schedule_id, starts_at, expected_revision, idempotency_key, duration_minutes=None, mode='booked', acknowledged=None, coverage_id=None) -> AppointmentInfo`

Book the appointment of a waiting patient and mark the entry booked, in one transaction.

- **Autorização:** alteração no consultório e na agenda.
- **Erros:** NotFound; Forbidden; InvalidInput sem tipo de atendimento na entrada ou com duração fora de 5 a 480 minutos; Conflict("stale_revision", "invalid_transition", "type_not_allowed", "slot_unavailable", "mode_mismatch", "session_full"): com o horário ocupado, a sessão lotada ou o tipo não atendido pela agenda, a entrada continua aguardando.
- **Efeitos:** os de ``book`` e a entrada em "agendado" com a consulta.

#### `book_from_waitlist_by_patient(*, actor, entry_id, schedule_id, starts_at) -> AppointmentInfo`

Book the time a waiting patient accepted from a message (#298); the first to accept takes it.

- **Autorização:** só em ``system_context`` (``actor=None``), com a opção da agenda ligada.
- **Erros:** Forbidden com um ator; NotFound para agenda, entrada ou tipo de outra organização ou que não cabe na agenda; InvalidInput para horário sem fuso ou entrada sem tipo; Conflict("offer_disabled"), Conflict("invalid_transition") para entrada que não aguarda, Conflict("expired") para entrada vencida, Conflict("type_not_allowed"), Conflict("patient_inactive"), Conflict("slot_taken").
- **Efeitos:** código da sequência, consulta gravada e no calendário, a entrada em "agendado", ``med_scheduling.appointment_booked``.

#### `booking_coverages(*, actor, patient_id, day) -> tuple[CoverageChoice, ...]`

The health plan cards a booking of the patient on ``day`` may be paid by (#207), the primary first.

- **Autorização:** leitura do cadastro do paciente.
- **Erros:** NotFound para paciente ilegível; InvalidInput sem data.
- **Efeitos:** nenhum.

#### `calendar_pages(*, actor, calendar_id) -> CalendarPages`

Deprecated (#245): the core calendar has no member pages any more; use ``export_calendar`` and ``issue_calendar_link``.

- **Autorização:** leitura do calendário no núcleo, que é a da agenda no calendário de uma agenda.
- **Erros:** NotFound para calendário inexistente, ilegível ou de outra organização; Unavailable com a agenda do núcleo desativada.
- **Efeitos:** nenhum (emite ``DeprecationWarning``).

#### `calendars(*, actor) -> tuple[CalendarEntry, ...]`

The calendars of the core the actor reads: those of the schedules by name, then the others.

- **Autorização:** cada calendário pela leitura dele no núcleo, e a agenda dele pela leitura da agenda.
- **Erros:** Unavailable com a agenda do núcleo desativada.
- **Efeitos:** nenhum.

#### `cancel(*, actor, appointment_id, reason, expected_revision, note='') -> AppointmentInfo`

Cancel an appointment (scheduled, confirmed or arrived), with CAS.

- **Autorização:** alteração na agenda.
- **Erros:** NotFound; Forbidden; InvalidInput para motivo desconhecido ou observação acima de 200 caracteres; Conflict("stale_revision", "invalid_transition").
- **Efeitos:** grava a situação e o motivo, remove o evento do calendário (o de uma consulta de ordem de chegada é o da sessão, que passa a contar uma a menos e some com a última) e publica ``med_scheduling.appointment_cancelled``. O número de chegada fica com a cancelada.

#### `cancel_by_patient(*, actor, appointment_id, expected_starts_at) -> AppointmentNotice`

Cancel the appointment for the patient, who answered a message (#296).

- **Autorização:** só em ``system_context`` (``actor=None``).
- **Erros:** Forbidden com um ator; NotFound; InvalidInput para horário sem fuso; Conflict("rescheduled", "started"); Conflict("invalid_transition") para consulta já cancelada, com chegada ou encerrada.
- **Efeitos:** grava a situação, o motivo e a origem, tira a consulta do calendário (a de ordem de chegada conta uma a menos na sessão) e publica ``med_scheduling.appointment_cancelled``.

#### `cancel_waitlist_entry(*, actor, entry_id, expected_revision) -> WaitlistInfo`

Take a patient off the waitlist, with CAS.

- **Autorização:** alteração no consultório.
- **Erros:** NotFound; Forbidden; Conflict("stale_revision", "invalid_transition") fora de "aguardando".
- **Efeitos:** grava a situação "cancelado".

#### `check_in(*, actor, appointment_id, expected_revision, priority=False, acknowledged=None) -> AppointmentInfo`

Register that the patient arrived, with CAS, and tell the professional.

- **Autorização:** alteração na agenda.
- **Erros:** NotFound; Forbidden; InvalidInput para prioridade que não seja verdadeiro ou falso ou aviso desconhecido; Conflict("stale_revision", "invalid_transition", "not_today"; com ``acknowledged``, "arrived_elsewhere"), sem dar número.
- **Efeitos:** grava a situação, a hora, o número de chegada e a prioridade, publica ``med_scheduling.appointment_arrived`` e notifica o profissional da agenda (uma vez por consulta; a notificação leva o código, a hora e a situação, nunca o paciente nem a prioridade).

#### `check_in_by_patient(*, actor, appointment_id=None, patient_id=None) -> AppointmentNotice | None`

Register the arrival for the patient, who identified at a link or a kiosk (#437).

- **Autorização:** só em ``system_context`` (``actor=None``): a chegada informada pelo paciente.
- **Erros:** Forbidden com um ator; InvalidInput sem a consulta nem o paciente; NotFound para consulta inexistente ou de outra organização; Conflict("not_today") para consulta de outro dia; Conflict("invalid_transition") para consulta cancelada, em atendimento ou encerrada.
- **Efeitos:** grava a situação, a hora e o número de chegada, publica ``med_scheduling.appointment_arrived`` e notifica o profissional da agenda, como ``check_in``.

#### `claim_schedule_calendars(*, actor) -> int`

Mark in the core, as managed by this app, the calendars of the schedules that are not yet.

- **Autorização:** a capacidade ``access.manage``; cada calendário pela escrita dele no núcleo (o que o ator não escreve fica como está).
- **Erros:** Forbidden sem a capacidade; Conflict("stale_revision") para calendário alterado durante a marcação; Unavailable com a agenda do núcleo desativada.
- **Efeitos:** grava a origem em cada calendário (auditada pelo núcleo), na transação do chamador; devolve quantos calendários marcou.

#### `clear_day_exception(*, actor, schedule_id, date, expected_revision, convert_existing=False, expected_affected=None) -> None`

Make one day of a schedule follow the weekly grid again, with the schedule's revision as CAS.

- **Autorização:** alteração na agenda.
- **Erros:** NotFound; Forbidden; InvalidInput para dia que já passou; Conflict("stale_revision", "plan_conflicts", "plan_changed").
- **Efeitos:** exclui logicamente os períodos do dia (os tipos deles antes), move as consultas confirmadas na lista como em ``set_day_exception`` e dá revisão nova à agenda.

#### `clinic_contacts(*, actor, practice_id=None) -> tuple[ClinicContact, ...]`

How the patient reaches the clinic (#462), for the foot of the pages a patient opens.

- **Autorização:** leitura do consultório; no portal, o acesso externo ativo da pessoa; ou em ``system_context`` (``actor=None``), o de um link público já conferido.
- **Erros:** InvalidInput para um ``practice_id`` que não é identificador; NotFound para o inexistente, de outra organização ou ilegível, e no portal sem acesso externo ativo.
- **Efeitos:** nenhum.

#### `complete(*, actor, appointment_id, expected_revision) -> AppointmentInfo`

Finish an appointment (arrived or in progress), with CAS.

- **Autorização:** alteração na agenda.
- **Erros:** NotFound; Forbidden; Conflict("stale_revision", "invalid_transition").
- **Efeitos:** grava a situação e a hora e publica ``med_scheduling.appointment_completed``.

#### `completion_warnings(*, actor, appointment_id) -> tuple[CompletionWarningInfo, ...]`

What the other apps warn about before the appointment is concluded (#199), by code.

- **Autorização:** leitura da consulta (cada provedor autoriza o próprio aviso).
- **Erros:** NotFound para consulta ilegível.
- **Efeitos:** nenhum.

#### `confirm(*, actor, appointment_id, expected_revision) -> AppointmentInfo`

Confirm a scheduled appointment, with CAS.

- **Autorização:** alteração na agenda.
- **Erros:** NotFound; Forbidden; Conflict("stale_revision", "invalid_transition").
- **Efeitos:** grava a situação, a hora e quem confirmou (``AppointmentDetail.confirmed_by_id``) e publica ``med_scheduling.appointment_confirmed``.

#### `confirm_by_patient(*, actor, appointment_id, expected_starts_at) -> AppointmentNotice`

Confirm the appointment for the patient, who answered a message (#296).

- **Autorização:** só em ``system_context`` (``actor=None``): a resposta do paciente, não de uma pessoa.
- **Erros:** Forbidden com um ator; NotFound; InvalidInput para horário sem fuso; Conflict("rescheduled") quando o horário mudou, "started" quando a consulta já começou, "invalid_transition" para consulta cancelada, com chegada ou encerrada.
- **Efeitos:** grava a situação, a hora e a origem ``patient_link`` e publica ``med_scheduling.appointment_confirmed`` (versão 2, com ``confirmed_via``).

#### `create_schedule(*, actor, name, professional_id=None, room_id=None, slot_minutes=30, writer_group_ids=(), reader_group_ids=(), writer_user_ids=(), idempotency_key) -> ScheduleInfo`

Create the schedule of a professional or room, with its shared calendar and the same access.

- **Autorização:** a capacidade ``access.manage`` e ``create`` em med_scheduling.schedule.
- **Erros:** Forbidden; NotFound para profissional ou sala ilegível; InvalidInput para nome vazio, sem profissional nem sala, intervalo fora de 5 a 120 minutos, mais de 20 grupos ou pessoas; Unavailable com a agenda do núcleo desativada.
- **Efeitos:** cria o calendário compartilhado, a agenda e as concessões nas duas, na transação do chamador; a mesma chave do mesmo ator devolve a agenda já criada.

#### `day(*, actor, date, schedule_ids=None) -> tuple[DayAgenda, ...]`

The appointments and free slots of one local day, for every schedule the actor reads.

- **Autorização:** leitura de cada agenda.
- **Erros:** InvalidInput para data inválida ou mais de 20 agendas.
- **Efeitos:** nenhum.

#### `day_exceptions(*, actor, schedule_id, start_date=None, end_date=None) -> tuple[DayException, ...]`

The days on which a schedule follows periods of their own in place of the weekly grid, by day.

- **Autorização:** leitura da agenda.
- **Erros:** NotFound para agenda ilegível; InvalidInput para data inválida ou intervalo invertido.
- **Efeitos:** nenhum.

#### `day_plan(*, actor, schedule_id, start_date, end_date) -> tuple[PeriodPlan, ...]`

The periods a schedule works between two local dates (inclusive, at most 62 days), with what is taken.

- **Autorização:** leitura da agenda.
- **Erros:** NotFound para agenda ilegível; InvalidInput para intervalo invertido ou acima de 62 dias.
- **Efeitos:** nenhum.

#### `days(*, actor, start_date, end_date, schedule_ids=None) -> tuple[DayAgenda, ...]`

``day`` for every local day between two dates (inclusive, at most 31), read once for all of them (#309).

- **Autorização:** leitura de cada agenda.
- **Erros:** InvalidInput para datas inválidas, intervalo invertido ou acima de 31 dias, ou mais de 20 agendas.
- **Efeitos:** nenhum.

#### `dismiss_return(*, actor, request_id, reason, expected_revision) -> ReturnRequestInfo`

Take a return out of the queue without booking it (#203), with the reason, with CAS.

- **Autorização:** alteração na agenda do pedido.
- **Erros:** NotFound; InvalidInput sem motivo ou com motivo de mais de 200 caracteres; Conflict("stale_revision", "invalid_transition" para pedido que não está aberto).
- **Efeitos:** grava a situação e o motivo; nenhum evento.

#### `export_calendar(*, actor, calendar_id, busy_only=False) -> str`

The calendar as iCalendar (RFC 5545) text (``text/calendar``, UTF-8) (#245).

- **Autorização:** leitura do calendário na organização atual.
- **Erros:** NotFound para calendário inexistente, ilegível ou de outra organização; InvalidInput para ``calendar_id`` inválido ou ``busy_only`` não booleano; Unavailable com a agenda do núcleo desativada.
- **Efeitos:** nenhum.

#### `inactive_patients(*, actor, since, cursor=None, page_size=100) -> Page[UUID]`

The ids of the patients whose last appointment attended was before ``since`` (#301).

- **Autorização:** só em ``system_context`` (``actor=None``): é uma lista para avisos.
- **Erros:** Forbidden com um ator; InvalidInput para data, cursor ou página inválidos.
- **Efeitos:** nenhum.

#### `issue_calendar_link(*, actor, calendar_id) -> CalendarFeedLink`

Issue the actor's own subscription link to one calendar, valid for a year (#245).

- **Autorização:** a própria pessoa autenticada, que lê o calendário; política de MFA do núcleo.
- **Erros:** NotFound para calendário inexistente, ilegível ou de outra organização; Forbidden para conta de serviço, sem MFA exigida pela política ou quando a requisição vem de um token; InvalidInput para ``calendar_id`` inválido; Unavailable com a agenda do núcleo desativada.
- **Efeitos:** grava o token no núcleo (só o digest do segredo) na transação do chamador.

#### `mark_contact(*, actor, appointment_id, outcome, expected_revision) -> AppointmentInfo`

Mark that the patient was told the time has to change, or did not answer (#462), with CAS.

- **Autorização:** alteração na agenda.
- **Erros:** NotFound; Forbidden; InvalidInput para resultado desconhecido; Conflict("stale_revision"; "invalid_transition" para consulta que já chegou, acabou ou foi cancelada).
- **Efeitos:** grava o resultado e a hora (auditados pelo núcleo); nenhum evento.

#### `mark_no_show(*, actor, appointment_id, expected_revision) -> AppointmentInfo`

Mark that the patient did not come, with CAS: after the start time, or after the end of a walk-in period.

- **Autorização:** alteração na agenda.
- **Erros:** NotFound; Forbidden; Conflict("stale_revision", "invalid_transition").
- **Efeitos:** grava a situação, mantém o evento no calendário e publica ``med_scheduling.appointment_no_show``.

#### `my_professional(*, actor) -> ProfessionalInfo | None`

The active professional record linked to the actor, or ``None``.

- **Autorização:** leitura do consultório.
- **Erros:** nenhum além do contrato; sem consultório legível, ``None``.
- **Efeitos:** nenhum.

#### `online_readiness(*, actor, schedule_id) -> OnlineReadiness`

What a patient needs to book in a schedule on the portal, and what is still missing (#463).

- **Autorização:** leitura da agenda; a situação do portal pela app dele (``register_booking_portal``).
- **Erros:** NotFound para agenda inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `open_slot(*, actor, date) -> OpenSlot | None`

The first free time of the day that somebody on the waitlist wants, with how many do (#460).

- **Autorização:** alteração em cada agenda e leitura do consultório.
- **Erros:** InvalidInput para data inválida.
- **Efeitos:** nenhum.

#### `patient_appointments(*, actor, patient_id) -> tuple[AppointmentInfo, ...]`

The future live appointments of a patient (#439), earliest first, at most 20.

- **Autorização:** só em ``system_context`` (``actor=None``).
- **Erros:** Forbidden com um ator; InvalidInput para identificador inválido.
- **Efeitos:** nenhum.

#### `patient_appointments_summary(*, actor, patient_id) -> PatientAppointmentsInfo`

What the patient's summary says of the agenda, on the schedules the actor reads (#461).

- **Autorização:** leitura do paciente e de cada agenda.
- **Erros:** NotFound para paciente inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `patients_day(*, actor, patient_ids, on=None) -> tuple[PatientDayInfo, ...]`

Most relevant scheduling situation on ``on`` (default: clinic's today) for up to 20 patients (#393).

- **Autorização:** leitura de cada agenda (e do consultório para a lista de espera).
- **Erros:** InvalidInput para mais de 20 pacientes, identificador inválido ou data inválida.
- **Efeitos:** nenhum.

#### `period_bookings(*, actor, schedule_ids, starts_at, ends_at) -> PeriodBookings`

Who is booked in a period of up to 20 schedules (#462): what a block of it would leave to reschedule.

- **Autorização:** alteração em cada agenda.
- **Erros:** NotFound; Forbidden; InvalidInput para período sem fuso, invertido ou acima de 400 dias, ou nenhuma ou mais de 20 agendas.
- **Efeitos:** nenhum.

#### `period_counts(*, actor, start_date, end_date) -> PeriodCounts`

How many appointments the days between two local dates have, by what became of them (#460).

- **Autorização:** leitura de cada agenda.
- **Erros:** NotFound sem consultório legível; InvalidInput para datas inválidas, intervalo invertido ou acima de 366 dias.
- **Efeitos:** nenhum.

#### `plan_conflicts(*, actor, schedule_id, date, windows=None) -> tuple[PlanConflict, ...]`

What changing the periods of one day would do to the appointments already booked on it.

- **Autorização:** leitura da agenda.
- **Erros:** NotFound para agenda ilegível; InvalidInput para data ou períodos inválidos.
- **Efeitos:** nenhum.

#### `portal_appointments(*, actor) -> tuple[PortalAppointment, ...]`

The appointments of the patients the person acts for: the future ones and the last 30 days (#416).

- **Autorização:** só no portal, pelo vínculo do paciente; nenhuma concessão na agenda.
- **Erros:** Forbidden fora do portal; NotFound sem acesso externo ativo.
- **Efeitos:** nenhum.

#### `practice(*, actor) -> PracticeInfo`

The default practice of the organization.

- **Autorização:** leitura do consultório.
- **Erros:** NotFound sem consultório configurado ou sem leitura.
- **Efeitos:** nenhum.

#### `professional(*, actor, professional_id) -> ProfessionalInfo`

One professional.

- **Autorização:** leitura do consultório.
- **Erros:** NotFound para profissional inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `professional_pending(*, actor, professional_id) -> ProfessionalPending`

What a professional still has ahead, to be read before deactivating one (#463).

- **Autorização:** leitura do profissional e de cada agenda; o que o ator não lê não é contado.
- **Erros:** NotFound para profissional inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `professionals(*, actor, active_only=True) -> tuple[ProfessionalInfo, ...]`

Professionals of the practice, by name.

- **Autorização:** leitura do consultório.
- **Erros:** NotFound sem consultório legível.
- **Efeitos:** nenhum.

#### `public_schedules(*, actor) -> tuple[PublicSchedule, ...]`

The schedules published for online booking, each with the kinds offered on it.

- **Autorização:** no portal, para a pessoa externa com um paciente ligado pela app do portal; ou em ``system_context`` (``actor=None``).
- **Erros:** Forbidden fora do portal com um ator; NotFound sem acesso externo ativo.
- **Efeitos:** nenhum.

#### `public_slots(*, actor, schedule_id, appointment_type_id, start_date, end_date) -> tuple[Slot, ...]`

Free booked-time slots of a published kind on a published schedule (at most 62 days).

- **Autorização:** no portal, para a pessoa externa com um paciente ligado pela app do portal; ou em ``system_context`` (``actor=None``).
- **Erros:** Forbidden fora do portal com um ator; NotFound para agenda ou tipo não publicado; InvalidInput para intervalo invertido ou acima de 62 dias.
- **Efeitos:** nenhum.

#### `queue(*, actor, schedule_id, date) -> tuple[QueueSession, ...]`

The walk-in sessions of a schedule on one local day, each with its queue.

- **Autorização:** leitura da agenda.
- **Erros:** NotFound para agenda inexistente, de outra organização ou ilegível; InvalidInput para data inválida.
- **Efeitos:** nenhum.

#### `register_professional(*, actor, display_name, council='crm', council_number='', council_state='', specialty='', rqe='', tax_id='', membership_user_id=None, idempotency_key=None, council_region=None, cns='') -> ProfessionalInfo`

Register a professional of the practice, optionally linked to a member of the organization.

- **Autorização:** alteração no consultório.
- **Erros:** NotFound sem consultório; Forbidden se só lê; InvalidInput com o nome do campo ou para pessoa que não é membro ativo; Conflict("integrity_conflict") para pessoa já ligada a outro profissional vivo; Conflict("quota_exceeded") acima do limite de profissionais do plano.
- **Efeitos:** grava o profissional; a mesma chave do mesmo ator devolve o já criado.

#### `release_room_block(*, actor, block_id, ends_at=None) -> RoomBlockInfo`

End a block of a room now, or at ``ends_at`` (#432); a block already ended earlier stays as it is.

- **Autorização:** alteração no consultório; ou só o sistema, a app de origem do bloqueio.
- **Erros:** NotFound; Forbidden; InvalidInput para hora sem fuso.
- **Efeitos:** grava o fim do bloqueio.

#### `remove_block(*, actor, block_id, expected_revision) -> None`

Remove a block of a schedule, with CAS, and its calendar event.

- **Autorização:** alteração na agenda.
- **Erros:** NotFound; Forbidden; Conflict("stale_revision").
- **Efeitos:** exclusão lógica do bloqueio e do evento projetado.

#### `request_return(*, actor, appointment_id, days, appointment_type_id=None, note='', idempotency_key) -> ReturnRequestInfo`

Ask the desk for a return in ``days`` days of an appointment that was attended (#203).

- **Autorização:** alteração na agenda da consulta (o profissional dono dela ou quem marca nela).
- **Erros:** NotFound para consulta ou tipo ilegíveis; Forbidden se só lê a agenda; InvalidInput para dias fora de 1 a 365, recado longo ou tipo inativo; Conflict("not_attended") para consulta que não chegou, "return_requested" com outro pedido aberto da mesma consulta.
- **Efeitos:** grava o pedido e publica ``med_scheduling.return_requested`` (desde 0.10.0, #299), sem notificação. A mesma chave devolve o mesmo pedido.

#### `reschedule(*, actor, appointment_id, starts_at, expected_revision, schedule_id=None, idempotency_key=None, fit_in=None, mode=None, notify_patient=False) -> AppointmentInfo`

Move an appointment to another time (same duration), with CAS; to another schedule, a new one.

- **Autorização:** alteração na agenda atual (e na nova, quando outra).
- **Erros:** NotFound; Forbidden; InvalidInput; Conflict("stale_revision", "invalid_transition", "slot_unavailable", "mode_mismatch", "session_full", "room_unavailable"; "type_not_allowed" quando a agenda de destino não atende o tipo, ou não naquele modo ou período).
- **Efeitos:** atualiza (ou cancela e cria) a consulta e os eventos do calendário (o da consulta ou o da sessão de onde sai e o da sessão aonde chega) e publica ``appointment_rescheduled`` (ou ``appointment_cancelled`` e ``appointment_booked``). Apaga a marca de ``mark_contact`` e, com ``notify_patient``, enfileira o aviso na mesma transação.

#### `reschedule_by_patient(*, actor, appointment_id, patient_id, starts_at, expected_starts_at) -> AppointmentInfo`

Move the patient's appointment to a slot they chose from a conversation (#439), in the same schedule.

- **Autorização:** só em ``system_context`` (``actor=None``), pela publicação da agenda e do tipo.
- **Erros:** Forbidden com um ator; NotFound para consulta de outro paciente ou de outra organização, agenda ou tipo não publicado; InvalidInput para horário sem fuso; Conflict("stale") para consulta já mudada, Conflict("invalid_transition") para consulta que não está agendada nem confirmada ou já começou, Conflict("slot_unavailable").
- **Efeitos:** atualiza a consulta e o evento do calendário e publica ``med_scheduling.appointment_rescheduled``.

#### `rescheduling(*, actor, schedule_id=None, limit=200) -> tuple[RescheduleEntry, ...]`

Everybody who needs another time, the nearest first (#462): the list "A remarcar".

- **Autorização:** alteração em cada agenda.
- **Erros:** InvalidInput para ``limit`` fora de 1 a 200 ou agenda inválida.
- **Efeitos:** nenhum.

#### `return_notice(*, actor, request_id) -> ReturnNotice`

A return asked for, as a notice to the patient needs it (#299): the target date and whether booked.

- **Autorização:** alteração na agenda do pedido; ``actor=None`` em ``system_context``.
- **Erros:** NotFound para pedido inexistente, de outra organização ou de agenda que o ator não altera.
- **Efeitos:** nenhum.

#### `return_request(*, actor, request_id) -> ReturnRequestInfo`

One return request (#203), for who books in its schedule.

- **Autorização:** alteração na agenda do pedido.
- **Erros:** NotFound para pedido inexistente, de outra organização ou de agenda que o ator não altera.
- **Efeitos:** nenhum.

#### `return_requests(*, actor, status='open', origin_id=None, cursor=None, page_size=50) -> Page[ReturnRequestInfo]`

The returns to book (#203): of the schedules the actor books in, the nearest target date first.

- **Autorização:** alteração em cada agenda.
- **Erros:** InvalidInput para situação, cursor ou página inválidos.
- **Efeitos:** nenhum.

#### `room_blocks(*, actor, room_id, open_only=False) -> tuple[RoomBlockInfo, ...]`

The blocks of a room or a piece of equipment, the newest first (#432).

- **Autorização:** leitura do consultório.
- **Erros:** NotFound para sala inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `rooms(*, actor, active_only=True) -> tuple[RoomInfo, ...]`

Rooms and equipment of the practice.

- **Autorização:** leitura do consultório.
- **Erros:** NotFound sem consultório legível.
- **Efeitos:** nenhum.

#### `row_marks(*, actor, rows, ids) -> tuple[RowMarkInfo, ...]`

What the other apps say of the rows of a list of the desk (#462), by provider code.

- **Autorização:** leitura da agenda ou do consultório (cada provedor autoriza o que diz).
- **Erros:** InvalidInput para tipo de linha desconhecido, mais de 200 identificadores ou identificador inválido.
- **Efeitos:** nenhum.

#### `schedule(*, actor, schedule_id) -> ScheduleInfo`

One schedule.

- **Autorização:** leitura da agenda.
- **Erros:** NotFound para agenda inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `schedule_access(*, actor, schedule_id) -> ScheduleAccess`

Who writes and who only reads a schedule (and its calendar), for the page that changes it.

- **Autorização:** a capacidade ``access.manage`` e leitura da agenda.
- **Erros:** Forbidden sem a capacidade; NotFound para agenda inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `schedule_types(*, actor, schedule_id) -> tuple[ScheduleTypeInfo, ...]`

The kinds of appointment a schedule takes, by name, each with the duration it has there.

- **Autorização:** leitura da agenda.
- **Erros:** NotFound para agenda inexistente, de outra organização ou ilegível.
- **Efeitos:** nenhum.

#### `schedules(*, actor, active_only=True) -> tuple[ScheduleInfo, ...]`

Schedules the actor reads, by name.

- **Autorização:** leitura de cada agenda.
- **Erros:** Forbidden sem a permissão de tabela das agendas.
- **Efeitos:** nenhum.

#### `schedules_day(*, actor, schedule_ids, on=None) -> tuple[ScheduleDayInfo, ...]`

Day summary for up to 20 readable schedules (#393): ownership by the actor and waiting count.

- **Autorização:** leitura de cada agenda.
- **Erros:** InvalidInput para mais de 20 agendas, identificador inválido ou data inválida.
- **Efeitos:** nenhum.

#### `set_availability(*, actor, schedule_id, rules, expected_revision) -> tuple[AvailabilityRuleInfo, ...]`

Make the weekly grid of a schedule be ``rules``, with the schedule's revision as CAS.

- **Autorização:** alteração na agenda.
- **Erros:** NotFound; Forbidden; InvalidInput para faixa inválida ou sobreposta, mais de 100 faixas, modo desconhecido, vagas fora de 1 a 500 ou num período de hora marcada, ou tipo novo num período que seja desconhecido, inativo, de outra organização ou que a agenda não atende naquele modo; Conflict("stale_revision"); Conflict("plan_conflicts") quando a grade nova troca o modo de um período com consulta marcada de hoje em diante.
- **Efeitos:** grava as faixas novas, exclui logicamente as que saíram (os tipos delas antes) e acerta os tipos, o modo e as vagas das que ficaram; a agenda ganha uma revisão nova. As consultas já marcadas não mudam.

#### `set_day_exception(*, actor, schedule_id, date, windows, expected_revision, convert_existing=False, expected_affected=None) -> DayException`

Make one day of a schedule follow ``windows`` in place of the weekly grid, with the schedule's revision as CAS.

- **Autorização:** alteração na agenda.
- **Erros:** NotFound; Forbidden; InvalidInput para dia que já passou, nenhum período, períodos sobrepostos ou inválidos, ou tipo que a agenda não atende no modo do período; Conflict("stale_revision"); Conflict("plan_conflicts") quando há consulta que a mudança não comporta (fora dos períodos novos, de ordem de chegada num período que vira hora marcada, ou com chegada registrada) ou que ela moveria sem ``convert_existing``; Conflict("plan_changed") quando as consultas a mover não são as de ``expected_affected``.
- **Efeitos:** grava os períodos do dia (os que ficam mantêm a linha), move as consultas confirmadas na lista, troca o evento de cada uma no calendário pelo da sessão, publica ``appointment_rescheduled`` de cada uma e dá revisão nova à agenda.

#### `set_modality(*, actor, appointment_id, modality, expected_revision) -> AppointmentInfo`

Change where an appointment not yet started is seen ("in_person" or "telehealth"), with CAS.

- **Autorização:** alteração na agenda.
- **Erros:** NotFound; Forbidden; InvalidInput para modalidade desconhecida; Conflict("stale_revision"; "invalid_transition" fora de agendada, confirmada ou aguardando).
- **Efeitos:** grava a modalidade e publica ``med_scheduling.appointment_modality_changed``.

#### `set_online_booking(*, actor, schedule_id, enabled, expected_revision, min_notice_hours=24, horizon_days=30, offer_waitlist=None) -> ScheduleInfo`

Publish a schedule for online booking in the patient portal, or take it off, with CAS.

- **Autorização:** alteração na agenda.
- **Erros:** NotFound; Forbidden; InvalidInput; Conflict("stale_revision").
- **Efeitos:** grava a publicação da agenda.

#### `set_priority(*, actor, appointment_id, priority, expected_revision) -> AppointmentInfo`

Set or take off the legal priority mark of an appointment not yet started, with CAS.

- **Autorização:** alteração na agenda.
- **Erros:** NotFound; Forbidden; InvalidInput para prioridade que não seja verdadeiro ou falso; Conflict("stale_revision"; "invalid_transition" fora de agendada, confirmada ou aguardando).
- **Efeitos:** grava a marca; nenhum evento nem notificação.

#### `set_professional_active(*, actor, professional_id, active, expected_revision) -> ProfessionalInfo`

Deactivate (or reactivate) a professional, with CAS.

- **Autorização:** alteração no consultório.
- **Erros:** NotFound; Forbidden; Conflict("stale_revision"); Conflict("quota_exceeded") ao reativar acima do limite de profissionais do plano.
- **Efeitos:** grava a situação; um profissional inativo some das listas e não recebe agenda nova.

#### `set_room_active(*, actor, room_id, active) -> RoomInfo`

Turn a room or a piece of equipment on or off (#432), as ``update_room`` does with ``is_active``.

- **Autorização:** alteração no consultório; ou o sistema.
- **Erros:** NotFound; Forbidden; InvalidInput para nome de outra sala ativa ao ligar.
- **Efeitos:** grava ``is_active`` quando muda.

#### `set_schedule_access(*, actor, schedule_id, writer_group_ids, reader_group_ids, writer_user_ids=(), expected_revision) -> ScheduleInfo`

Share a schedule and its calendar, together, with exactly these groups and people, with CAS.

- **Autorização:** a capacidade ``access.manage``.
- **Erros:** Forbidden; NotFound; InvalidInput; Conflict("stale_revision").
- **Efeitos:** revoga nas duas o que saiu e concede o que entrou; vale na requisição seguinte.

#### `set_schedule_types(*, actor, schedule_id, types, expected_revision) -> tuple[ScheduleTypeInfo, ...]`

Replace the kinds of appointment a schedule takes, with the schedule's revision as CAS.

- **Autorização:** alteração na agenda.
- **Erros:** NotFound; Forbidden; InvalidInput para tipo desconhecido, inativo ou repetido, duração fora de 5 a 480 minutos ou tipo sem nenhum modo; Conflict("stale_revision").
- **Efeitos:** grava as linhas novas, altera as que mudaram, exclui logicamente as que saíram e dá uma revisão nova à agenda. As consultas já marcadas não mudam.

#### `set_type_price(*, actor, type_id, amount, expected_revision, idempotency_key) -> AppointmentTypeInfo`

Give a kind of appointment its price from today, in integer cents, in the price list (#463).

- **Autorização:** alteração no consultório; a da tabela de preços, pela app que a guarda.
- **Erros:** NotFound; Forbidden para quem só lê os preços; InvalidInput para valor inválido; Unavailable sem app de preços ou sem tabela legível; Conflict("stale_revision") quando o preço mudou desde a leitura.
- **Efeitos:** grava o preço na tabela de preços e, se preciso, o código de cobrança do tipo. O mesmo valor não grava nada; a mesma chave não grava duas vezes.

#### `setup(*, actor, practice_name, timezone='America/Sao_Paulo', reader_group_ids=(), manager_group_ids=(), idempotency_key) -> PracticeInfo`

Create the default practice of the organization and share it with groups.

- **Autorização:** a capacidade ``access.manage`` e ``create`` em med_scheduling.practice.
- **Erros:** Forbidden; InvalidInput para nome vazio, fuso desconhecido, chave inválida ou mais de 20 grupos; Conflict("already_set_up") com um consultório padrão criado por outra chave.
- **Efeitos:** cria o consultório (privado, dono o ator), dá ao papel ``member`` leitura das tabelas do consultório e das agendas, concede leitura aos grupos de leitura e leitura e alteração aos de gestão. A mesma chave do mesmo ator devolve o já criado.

#### `start(*, actor, appointment_id, expected_revision) -> AppointmentInfo`

Start the care of an arrived patient, with CAS.

- **Autorização:** alteração na agenda.
- **Erros:** NotFound; Forbidden; Conflict("stale_revision", "invalid_transition").
- **Efeitos:** grava a situação e a hora e publica ``med_scheduling.appointment_started``.

#### `to_reschedule(*, actor, limit=200) -> tuple[BlockedAppointment, ...]`

The appointments still to happen that a block of their schedule covers, the nearest first (#460).

- **Autorização:** alteração em cada agenda.
- **Erros:** InvalidInput para ``limit`` fora de 1 a 200.
- **Efeitos:** nenhum.

#### `type_prices(*, actor) -> TypePrices | None`

The prices the kinds of appointment charge, by billing code, as the app of the price list tells (#463).

- **Autorização:** leitura do consultório; os preços pela app que os guarda (``register_type_pricing``).
- **Erros:** NotFound sem consultório legível.
- **Efeitos:** nenhum.

#### `undo_check_in(*, actor, appointment_id, expected_revision) -> AppointmentInfo`

Take back an arrival registered by mistake, with CAS, up to ``CHECK_IN_UNDO_MINUTES`` after it.

- **Autorização:** alteração na agenda, como registrar a chegada.
- **Erros:** NotFound; Forbidden; Conflict("stale_revision"; "invalid_transition" fora de aguardando; "undo_expired" depois do prazo).
- **Efeitos:** grava a situação e apaga a hora da chegada (auditado pelo núcleo) e publica ``med_scheduling.appointment_arrival_undone``, sem o paciente nem a prioridade.

#### `update_appointment_type(*, actor, type_id, changes, expected_revision) -> AppointmentTypeInfo`

Change a kind of appointment, with CAS; the code never changes.

- **Autorização:** alteração no consultório.
- **Erros:** NotFound; Forbidden; InvalidInput; Conflict("stale_revision").
- **Efeitos:** grava só os campos que mudaram; consultas já marcadas guardam a cópia do código de cobrança, da forma de pagamento e da modalidade.

#### `update_practice(*, actor, changes, expected_revision) -> PracticeInfo`

Change the establishment data or the time zone of the practice, with CAS.

- **Autorização:** alteração no consultório.
- **Erros:** NotFound; Forbidden; InvalidInput com o nome do campo; Conflict("stale_revision").
- **Efeitos:** grava só os campos que mudaram.

#### `update_professional(*, actor, professional_id, changes, expected_revision) -> ProfessionalInfo`

Change the data of a professional, with CAS; the linked person never changes.

- **Autorização:** alteração no consultório.
- **Erros:** NotFound; Forbidden; InvalidInput; Conflict("stale_revision").
- **Efeitos:** grava só os campos que mudaram.

#### `update_room(*, actor, room_id, changes, expected_revision) -> RoomInfo`

Rename, change the kind or (de)activate a room, with CAS.

- **Autorização:** alteração no consultório.
- **Erros:** NotFound; Forbidden; InvalidInput, também para nome de outra sala ativa; Conflict("stale_revision").
- **Efeitos:** grava só os campos que mudaram.

#### `update_schedule(*, actor, schedule_id, changes, expected_revision) -> ScheduleInfo`

Rename a schedule, change its slot, booking horizon or activity, with CAS.

- **Autorização:** alteração na agenda.
- **Erros:** NotFound; Forbidden; InvalidInput; Conflict("stale_revision").
- **Efeitos:** grava só os campos que mudaram.

#### `waitlist(*, actor, status='waiting', cursor=None, page_size=50) -> Page[WaitlistInfo]`

The waitlist of the practice, high priority first, then the oldest.

- **Autorização:** leitura do consultório.
- **Erros:** NotFound sem consultório; InvalidInput para situação, cursor ou página inválidos.
- **Efeitos:** nenhum.

#### `waitlist_candidates(*, actor, schedule_id, starts_at, ends_at, appointment_type_id=None) -> tuple[WaitlistInfo, ...]`

Waiting patients that fit a free time of a schedule: type, schedule, period and dates.

- **Autorização:** leitura da agenda e do consultório.
- **Erros:** NotFound; InvalidInput para horário sem fuso ou invertido.
- **Efeitos:** nenhum.

#### `waitlist_offer_candidates(*, actor, appointment_id) -> tuple[WaitlistOffer, ...]`

The waiting patients a cancelled time may be offered to (#298), in the order of the list.

- **Autorização:** só em ``system_context`` (``actor=None``).
- **Erros:** Forbidden com um ator; NotFound; Conflict("offer_disabled") com a opção desligada.
- **Efeitos:** nenhum.

## DTOs

### `AgendaUse`

What the agenda is to the actor (#460): who attends, who is at the front desk, who manages.

| Campo | Tipo |
|---|---|
| `professional_id` | `UUID | None` |
| `display_name` | `str` |
| `own_schedule_ids` | `tuple[UUID, ...]` |
| `desk_schedule_ids` | `tuple[UUID, ...]` |
| `front_desk` | `bool` |
| `manages` | `bool` |

### `AppointmentAction`

A button on an appointment; ``url_name`` receives ``organization_id`` and ``appointment_id``.

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `label` | `Any` |
| `url_name` | `str` |
| `statuses` | `tuple[str, ...]` |
| `order` | `int` |
| `icon` | `str` |

### `AppointmentActionInfo`

A button of another app on an appointment; ``icon`` is the concept its icon draws (#144).

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `label` | `str` |
| `url_name` | `str` |
| `order` | `int` |
| `icon` | `str` |
| `method` | `str` |

### `AppointmentActions`

The actions of other apps on one appointment of a list (#462), as ``appointment_actions`` gives them.

| Campo | Tipo |
|---|---|
| `appointment_id` | `UUID` |
| `actions` | `tuple[AppointmentActionInfo, ...]` |

### `AppointmentDetail`

One appointment with the notes, the history of its state and the priority mark (sensitive).

| Campo | Tipo |
|---|---|
| `appointment` | `AppointmentInfo` |
| `notes` | `str` |
| `confirmed_at` | `datetime | None` |
| `arrived_at` | `datetime | None` |
| `started_at` | `datetime | None` |
| `completed_at` | `datetime | None` |
| `cancelled_at` | `datetime | None` |
| `cancel_reason` | `str` |
| `cancel_note` | `str` |
| `writable` | `bool` |
| `is_priority` | `bool` |
| `confirmed_by_id` | `UUID | None` |
| `moves` | `tuple[MoveInfo, ...]` |
| `return_of_id` | `UUID | None` |
| `return_of_code` | `str` |
| `confirmed_via` | `str` |
| `cancelled_via` | `str` |
| `booked_via` | `str` |

### `AppointmentInfo`

An appointment as lists show it: never the notes of the reception nor the priority mark.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `code` | `str` |
| `schedule_id` | `UUID` |
| `patient_id` | `UUID` |
| `appointment_type_id` | `UUID` |
| `professional_id` | `UUID | None` |
| `room_id` | `UUID | None` |
| `starts_at` | `datetime` |
| `ends_at` | `datetime` |
| `status` | `str` |
| `is_fit_in` | `bool` |
| `billing_code` | `str` |
| `payment_kind` | `str` |
| `rescheduled_from_id` | `UUID | None` |
| `revision` | `int` |
| `mode` | `str` |
| `duration_minutes` | `int` |
| `arrival_number` | `int | None` |
| `modality` | `str` |
| `booked_online` | `bool` |
| `arrived_at` | `datetime | None` |
| `coverage_id` | `UUID | None` |

### `AppointmentNotice`

What a notice to the patient says of an appointment (#295): when, where and with whom.

| Campo | Tipo |
|---|---|
| `appointment_id` | `UUID` |
| `patient_id` | `UUID` |
| `code` | `str` |
| `status` | `str` |
| `starts_at` | `datetime` |
| `ends_at` | `datetime` |
| `mode` | `str` |
| `modality` | `str` |
| `schedule_id` | `UUID` |
| `schedule_name` | `str` |
| `professional_name` | `str` |
| `clinic_name` | `str` |
| `clinic_address` | `str` |
| `clinic_city` | `str` |
| `clinic_state` | `str` |
| `clinic_phone` | `str` |
| `timezone` | `str` |
| `type_label` | `str` |
| `confirmed_via` | `str` |
| `payment_kind` | `str` |
| `booked_online` | `bool` |
| `billing_code` | `str` |
| `professional_id` | `UUID | None` |
| `coverage_id` | `UUID | None` |
| `arrival_number` | `int | None` |

### `AppointmentTypeInfo`

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `practice_id` | `UUID` |
| `code` | `str` |
| `name` | `str` |
| `duration_minutes` | `int` |
| `color` | `str` |
| `billing_code` | `str` |
| `requires_room` | `bool` |
| `is_active` | `bool` |
| `revision` | `int` |
| `payment_kind` | `str` |
| `modality` | `str` |
| `online_booking` | `bool` |
| `discreet` | `bool` |

### `AvailabilityRuleInfo`

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `schedule_id` | `UUID` |
| `weekday` | `int` |
| `start_minute` | `int` |
| `end_minute` | `int` |
| `valid_from` | `date` |
| `valid_until` | `date | None` |
| `appointment_type_id` | `UUID | None` |
| `appointment_type_ids` | `tuple[UUID, ...]` |
| `mode` | `str` |
| `capacity` | `int | None` |
| `on_date` | `date | None` |

### `AvailabilityRuleInput`

A weekly window: ``weekday`` 0 (Monday) to 6, minutes of the day in the practice's time zone.

| Campo | Tipo |
|---|---|
| `weekday` | `int` |
| `start_minute` | `int` |
| `end_minute` | `int` |
| `valid_from` | `date` |
| `valid_until` | `date | None` |
| `appointment_type_id` | `UUID | None` |
| `appointment_type_ids` | `tuple[UUID, ...]` |
| `mode` | `str` |
| `capacity` | `int | None` |

### `BlockInfo`

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `schedule_id` | `UUID` |
| `starts_at` | `datetime` |
| `ends_at` | `datetime` |
| `reason` | `str` |
| `note` | `str` |
| `revision` | `int` |
| `created_by_id` | `UUID | None` |
| `created_at` | `datetime | None` |

### `BlockedAppointment`

An appointment still to happen inside a block of its schedule (#460): the patient needs another time.

| Campo | Tipo |
|---|---|
| `appointment` | `AppointmentInfo` |
| `block_id` | `UUID` |
| `block_starts_at` | `datetime` |
| `block_ends_at` | `datetime` |

### `BlockedPeriod`

What ``block_schedules`` did (#462): a block per schedule, how many patients need another time, who was asked.

| Campo | Tipo |
|---|---|
| `blocks` | `tuple[BlockInfo, ...]` |
| `to_reschedule` | `int` |
| `asked` | `bool` |

### `BookingPortal`

The app of the patient portal; ``status(*, actor)`` returns a ``BookingPortalStatus`` or ``None``.

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `status` | `Callable[..., BookingPortalStatus | None]` |

### `BookingPortalStatus`

The patient portal of the clinic (#463): whether patients enter it, where, and who turns it on.

| Campo | Tipo |
|---|---|
| `is_open` | `bool` |
| `url` | `str` |
| `configure_url_name` | `str` |

### `CalendarEntry`

A calendar of the core the actor reads, as the schedules page lists it.

| Campo | Tipo |
|---|---|
| `calendar_id` | `UUID` |
| `name` | `str` |
| `kind` | `str` |
| `is_own` | `bool` |
| `schedule_id` | `UUID | None` |
| `schedule_is_active` | `bool` |
| `is_managed` | `bool` |
| `writable` | `bool` |

### `CalendarFeedLink`

A subscription address to one calendar (#245), shown once and never stored or logged.

| Campo | Tipo |
|---|---|
| `path` | `str` |
| `expires_at` | `datetime` |

### `CalendarPages`

Deprecated (#245): the core calendar has no member pages any more.

| Campo | Tipo |
|---|---|
| `calendar_path` | `str` |
| `subscription_path` | `str` |

### `ClinicContact`

How a patient reaches the clinic (#462): what the practice already prints for them, and nothing else.

| Campo | Tipo |
|---|---|
| `practice_id` | `UUID` |
| `name` | `str` |
| `address` | `str` |
| `city` | `str` |
| `state` | `str` |
| `place` | `str` |
| `phone` | `str` |
| `phone_url` | `str` |
| `map_url` | `str` |

### `CompletionWarning`

What an app warns about before an appointment is concluded (#199): a state, never clinical content.

| Campo | Tipo |
|---|---|
| `message` | `Any` |
| `url_name` | `str` |
| `link_label` | `Any` |

### `CompletionWarningInfo`

A warning of another app before the appointment is concluded (#199); ``code`` is the provider's.

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `message` | `str` |
| `url_name` | `str` |
| `link_label` | `str` |

### `CoverageChoice`

A health plan card of the patient the booking may be paid by (#207); never the card number.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `insurer_name` | `str` |
| `plan_name` | `str` |
| `valid_until` | `date | None` |
| `is_primary` | `bool` |

### `DayAgenda`

A schedule on one day; ``sessions`` are its walk-in sessions, whose appointments are in ``appointments`` too.

| Campo | Tipo |
|---|---|
| `schedule` | `ScheduleInfo` |
| `appointments` | `tuple[AppointmentInfo, ...]` |
| `free` | `tuple[Slot, ...]` |
| `sessions` | `tuple[QueueSession, ...]` |
| `taken` | `tuple[Slot, ...]` |
| `periods` | `tuple[PeriodPlan, ...]` |
| `blocks` | `tuple[BlockInfo, ...]` |
| `day` | `date | None` |

### `DayException`

The periods a schedule follows on one day in place of its weekly grid, by start.

| Campo | Tipo |
|---|---|
| `schedule_id` | `UUID` |
| `date` | `date` |
| `windows` | `tuple[AvailabilityRuleInfo, ...]` |

### `DayWindowInput`

A period of the exception of a day: minutes of that day on the practice's clock.

| Campo | Tipo |
|---|---|
| `start_minute` | `int` |
| `end_minute` | `int` |
| `mode` | `str` |
| `capacity` | `int | None` |
| `appointment_type_ids` | `tuple[UUID, ...]` |

### `MoveInfo`

Where and when an appointment was before one reschedule (#206), and when it was moved.

| Campo | Tipo |
|---|---|
| `from_schedule_id` | `UUID` |
| `from_starts_at` | `datetime` |
| `from_ends_at` | `datetime` |
| `from_mode` | `str` |
| `moved_at` | `datetime` |

### `OnlineKind`

A kind a schedule takes at a booked time, and whether the patient finds it on the portal (#463).

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `name` | `str` |
| `minutes` | `int` |
| `published` | `bool` |
| `requires_room` | `bool` |
| `revision` | `int` |

### `OnlineReadiness`

What a patient needs to book in a schedule (#463): the portal, a kind offered, the schedule published.

| Campo | Tipo |
|---|---|
| `published` | `bool` |
| `kinds` | `tuple[OnlineKind, ...]` |
| `kinds_writable` | `bool` |
| `portal` | `BookingPortalStatus | None` |

### `OpenSlot`

The first free time of a day somebody on the waitlist wants (#460): how many fit it, never who.

| Campo | Tipo |
|---|---|
| `schedule_id` | `UUID` |
| `starts_at` | `datetime` |
| `ends_at` | `datetime` |
| `waiting` | `int` |

### `PatientAppointmentsInfo`

The agenda of one patient in short (#461): the next appointment, the last three and the missed ones of a year.

| Campo | Tipo |
|---|---|
| `upcoming` | `AppointmentInfo | None` |
| `upcoming_writable` | `bool` |
| `recent` | `tuple[AppointmentInfo, ...]` |
| `no_shows` | `int` |

### `PatientDayInfo`

Most relevant scheduling situation for one patient on a clinic day (#393).

| Campo | Tipo |
|---|---|
| `patient_id` | `UUID` |
| `situation` | `str` |
| `at` | `datetime | None` |
| `own_schedule` | `bool` |

### `PeriodBookings`

Who is booked in a period somebody is about to block (#462), nearest first.

| Campo | Tipo |
|---|---|
| `appointments` | `tuple[AppointmentInfo, ...]` |
| `total` | `int` |
| `token` | `str` |

### `PeriodCounts`

The appointments of a period of local days by what became of them (#460); ``booked`` leaves out the cancelled.

| Campo | Tipo |
|---|---|
| `booked` | `int` |
| `completed` | `int` |
| `no_show` | `int` |
| `cancelled` | `int` |

### `PeriodPlan`

A period a schedule works on one day, with how much of it is taken.

| Campo | Tipo |
|---|---|
| `schedule_id` | `UUID` |
| `day` | `date` |
| `start_minute` | `int` |
| `end_minute` | `int` |
| `starts_at` | `datetime` |
| `ends_at` | `datetime` |
| `mode` | `str` |
| `capacity` | `int | None` |
| `appointment_type_ids` | `tuple[UUID, ...]` |
| `taken` | `int` |
| `planned_minutes` | `int` |
| `open_minutes` | `int` |
| `is_full` | `bool` |
| `is_exception` | `bool` |

### `PlanConflict`

An appointment that a change of the periods of its day does not hold as it is.

| Campo | Tipo |
|---|---|
| `appointment` | `AppointmentInfo` |
| `reason` | `str` |
| `blocking` | `bool` |
| `starts_at` | `datetime | None` |
| `ends_at` | `datetime | None` |
| `over_capacity` | `bool` |
| `kind_not_listed` | `bool` |

### `PortalAppointment`

An appointment as the portal shows it to the person who acts for the patient (#416).

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `code` | `str` |
| `patient_id` | `UUID` |
| `schedule_id` | `UUID` |
| `schedule_name` | `str` |
| `professional_name` | `str` |
| `type_name` | `str` |
| `modality` | `str` |
| `starts_at` | `datetime` |
| `ends_at` | `datetime` |
| `status` | `str` |
| `booked_online` | `bool` |

### `PracticeInfo`

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `name` | `str` |
| `legal_name` | `str` |
| `tax_id` | `str` |
| `phone` | `str` |
| `email` | `str` |
| `address` | `str` |
| `city` | `str` |
| `state` | `str` |
| `timezone` | `str` |
| `revision` | `int` |
| `writable` | `bool` |

### `ProfessionalInfo`

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `practice_id` | `UUID` |
| `user_id` | `UUID | None` |
| `display_name` | `str` |
| `council` | `str` |
| `council_number` | `str` |
| `council_state` | `str` |
| `council_label` | `str` |
| `specialty` | `str` |
| `rqe` | `str` |
| `tax_id` | `str` |
| `is_active` | `bool` |
| `revision` | `int` |
| `council_region` | `int | None` |
| `council_needs_region` | `bool` |
| `cns` | `str` |

### `ProfessionalPending`

What deactivating a professional leaves behind (#463): only what the actor reads.

| Campo | Tipo |
|---|---|
| `appointments` | `int` |
| `first_at` | `datetime | None` |
| `first_schedule_id` | `UUID | None` |
| `published` | `tuple[ScheduleInfo, ...]` |

### `PublicSchedule`

A schedule published for online booking, as the patient portal shows it: no member data.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `name` | `str` |
| `professional_name` | `str` |
| `specialty` | `str` |
| `min_notice_hours` | `int` |
| `horizon_days` | `int` |
| `types` | `tuple[PublicType, ...]` |

### `PublicType`

A kind of appointment offered for online booking on a published schedule.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `name` | `str` |
| `duration_minutes` | `int` |
| `modality` | `str` |

### `QueueEntry`

An appointment of a walk-in session as the queue shows it, with the priority mark (sensitive).

| Campo | Tipo |
|---|---|
| `appointment` | `AppointmentInfo` |
| `arrived_at` | `datetime | None` |
| `is_priority` | `bool` |
| `position` | `int | None` |

### `QueueSession`

A walk-in session: a schedule and one of its walk-in periods on a day.

| Campo | Tipo |
|---|---|
| `schedule_id` | `UUID` |
| `day` | `date` |
| `starts_at` | `datetime` |
| `ends_at` | `datetime` |
| `capacity` | `int | None` |
| `taken` | `int` |
| `planned_minutes` | `int` |
| `open_minutes` | `int` |
| `is_full` | `bool` |
| `waiting` | `tuple[QueueEntry, ...]` |
| `expected` | `tuple[QueueEntry, ...]` |
| `in_progress` | `tuple[QueueEntry, ...]` |
| `finished` | `tuple[QueueEntry, ...]` |

### `RescheduleEntry`

An appointment still to happen whose patient needs another time (#462), and whether they were told.

| Campo | Tipo |
|---|---|
| `appointment` | `AppointmentInfo` |
| `reason` | `str` |
| `block` | `BlockInfo | None` |
| `professional_id` | `UUID | None` |
| `contact` | `str` |
| `contacted_at` | `datetime | None` |

### `ReturnNotice`

A return asked for (#299), as a notice to the patient needs it: the target date and whether it is booked.

| Campo | Tipo |
|---|---|
| `request_id` | `UUID` |
| `patient_id` | `UUID` |
| `schedule_id` | `UUID` |
| `origin_id` | `UUID` |
| `appointment_type_id` | `UUID | None` |
| `target_date` | `date` |
| `status` | `str` |
| `booked_appointment_id` | `UUID | None` |
| `has_appointment` | `bool` |

### `ReturnRequestInfo`

A return asked for at an appointment (#203): administrative only, never anything of the record.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `schedule_id` | `UUID` |
| `origin_id` | `UUID` |
| `origin_code` | `str` |
| `origin_starts_at` | `datetime` |
| `patient_id` | `UUID` |
| `appointment_type_id` | `UUID | None` |
| `days` | `int` |
| `target_date` | `date` |
| `note` | `str` |
| `status` | `str` |
| `booked_appointment_id` | `UUID | None` |
| `dismiss_reason` | `str` |
| `revision` | `int` |

### `RoomBlockInfo`

A block of a room or a piece of equipment (#432); ``ends_at`` is ``None`` while it is open.

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `room_id` | `UUID` |
| `starts_at` | `datetime` |
| `ends_at` | `datetime | None` |
| `reason` | `str` |
| `note` | `str` |
| `origin_app` | `str` |
| `origin_key` | `str` |
| `revision` | `int` |

### `RoomInfo`

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `practice_id` | `UUID` |
| `name` | `str` |
| `kind` | `str` |
| `is_active` | `bool` |
| `revision` | `int` |

### `RowMark`

What another app says of one row of the desk (#462), in a few words and never clinical content.

| Campo | Tipo |
|---|---|
| `kind` | `str` |
| `text` | `Any` |
| `tone` | `str` |
| `detail` | `str` |

### `RowMarkInfo`

What another app says of one row of the desk (#462): see ``RowMark``; ``code`` is the provider's.

| Campo | Tipo |
|---|---|
| `row_id` | `UUID` |
| `code` | `str` |
| `kind` | `str` |
| `text` | `str` |
| `tone` | `str` |
| `detail` | `str` |

### `ScheduleAccess`

Who writes and who only reads a schedule and its calendar, as ``set_schedule_access`` left them.

| Campo | Tipo |
|---|---|
| `schedule_id` | `UUID` |
| `writer_group_ids` | `tuple[UUID, ...]` |
| `reader_group_ids` | `tuple[UUID, ...]` |
| `writer_user_ids` | `tuple[UUID, ...]` |
| `revision` | `int` |

### `ScheduleAvailabilityInfo`

The weekly grid of one schedule, for ``availabilities`` (#283).

| Campo | Tipo |
|---|---|
| `schedule_id` | `UUID` |
| `rules` | `tuple[AvailabilityRuleInfo, ...]` |

### `ScheduleDayInfo`

Day summary of one schedule (#393): whether the actor is its professional and how many patients arrived.

| Campo | Tipo |
|---|---|
| `schedule_id` | `UUID` |
| `waiting_count` | `int` |
| `own_schedule` | `bool` |

### `ScheduleInfo`

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `practice_id` | `UUID` |
| `name` | `str` |
| `professional_id` | `UUID | None` |
| `room_id` | `UUID | None` |
| `calendar_id` | `UUID` |
| `slot_minutes` | `int` |
| `booking_horizon_days` | `int` |
| `is_active` | `bool` |
| `revision` | `int` |
| `writable` | `bool` |
| `online_booking` | `bool` |
| `online_min_notice_hours` | `int` |
| `online_horizon_days` | `int` |
| `offer_waitlist` | `bool` |

### `ScheduleTypeInfo`

A kind of appointment as one schedule takes it.

| Campo | Tipo |
|---|---|
| `appointment_type_id` | `UUID` |
| `duration_minutes` | `int` |
| `own_duration` | `int | None` |
| `allow_booked` | `bool` |
| `allow_walk_in` | `bool` |
| `configured` | `bool` |

### `ScheduleTypeInput`

A kind of appointment a schedule takes: its own duration there (``None``: the one of the kind) and the modes.

| Campo | Tipo |
|---|---|
| `appointment_type_id` | `UUID` |
| `duration_minutes` | `int | None` |
| `allow_booked` | `bool` |
| `allow_walk_in` | `bool` |

### `Slot`

A free time; ``appointment_type_ids`` are the kinds its period takes (none: every kind of the schedule).

| Campo | Tipo |
|---|---|
| `starts_at` | `datetime` |
| `ends_at` | `datetime` |
| `schedule_id` | `UUID` |
| `appointment_type_ids` | `tuple[UUID, ...]` |

### `TypePrice`

What an appointment kind charges today, as the app of the prices tells it: cents, never a float.

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `label` | `str` |
| `amount` | `int` |
| `revision` | `int` |
| `scheduled` | `bool` |

### `TypePrices`

The prices the actor reads, and whether the actor changes them.

| Campo | Tipo |
|---|---|
| `items` | `tuple[TypePrice, ...]` |
| `writable` | `bool` |
| `taken` | `tuple[str, ...]` |

### `TypePricing`

The prices of the appointment kinds, given by the app that keeps the price list (#463).

| Campo | Tipo |
|---|---|
| `code` | `str` |
| `read` | `Callable[..., TypePrices | None]` |
| `save` | `Callable[..., None]` |

### `WaitlistInfo`

| Campo | Tipo |
|---|---|
| `sysid` | `UUID` |
| `patient_id` | `UUID` |
| `appointment_type_id` | `UUID | None` |
| `schedule_id` | `UUID | None` |
| `preferred_period` | `str` |
| `earliest_date` | `date` |
| `latest_date` | `date | None` |
| `priority` | `str` |
| `status` | `str` |
| `note` | `str` |
| `booked_appointment_id` | `UUID | None` |
| `created_at` | `datetime` |
| `revision` | `int` |

### `WaitlistOffer`

A waiting patient a cancelled time may be offered to (#298), with the time freed.

| Campo | Tipo |
|---|---|
| `entry_id` | `UUID` |
| `patient_id` | `UUID` |
| `appointment_type_id` | `UUID` |
| `schedule_id` | `UUID` |
| `starts_at` | `datetime` |
| `ends_at` | `datetime` |
| `priority` | `str` |
| `revision` | `int` |

<!-- END GENERATED -->

## Eventos publicados

Payload: `code`, `schedule`, `patient` (o `sysid`, em texto), `appointment_type`, `billing_code`, `starts_at`, `ends_at` (ISO 8601, UTC), `status`, `mode` (`booked` ou `walk_in`) e `modality` (`in_person` ou `telehealth`). Nunca nome do paciente nem observação.

| Tipo | Quando |
|---|---|
| `med_scheduling.appointment_booked` | `book`, e a consulta nova de uma remarcação para outra agenda |
| `med_scheduling.appointment_rescheduled` | `reschedule` na mesma agenda |
| `med_scheduling.appointment_cancelled` | `cancel`, e a consulta antiga de uma remarcação para outra agenda |
| `med_scheduling.appointment_confirmed`, `_arrived`, `_started`, `_completed`, `_no_show` | `confirm`, `check_in`, `start`, `complete`, `mark_no_show` |
| `med_scheduling.appointment_modality_changed` | `set_modality` que troca a modalidade |
| `med_scheduling.appointment_arrival_undone` | `undo_check_in`: a chegada desfeita dentro do prazo (a situação volta a agendada ou confirmada) |
| `med_scheduling.return_requested` | `request_return` (#299); payload `schedule`, `origin`, `patient`, `appointment_type` (os `sysid`, em texto), `target_date` (ISO 8601) e `status`, nunca a nota do profissional |

**Versão 2 (#296, #297).** `appointment_confirmed` sai na versão 2 com `confirmed_via` (`staff` ou `patient_link`), e `appointment_cancelled` com `cancel_reason`, `cancelled_via` e `rescheduled_to` (o `sysid` da consulta nova de uma remarcação para outra agenda, vazio nos outros casos). Os campos são aditivos: um consumidor da versão 1 lê os mesmos campos de antes. Na remarcação para outra agenda, o `appointment_booked` da consulta nova sai antes do `appointment_cancelled` da antiga, que já a cita.

## Avisos ao paciente, em contexto de sistema

Uma app que avisa o paciente roda num job ou num consumidor de evento, sem pessoa: `actor=None` dentro de `system_context`, na organização do evento (#293). Os métodos abaixo aceitam esse ator e recusam uma pessoa (`Forbidden`) quando são "pelo paciente" ou listas; os de leitura aceitam também um ator, com a leitura da agenda. O contato do paciente sai do `PatientService.contact_for`, nunca daqui.

- **`appointment_notice`** (#295): situação, início e fim, modalidade, agenda, profissional e os dados da clínica (nome, endereço, telefone, fuso). Nunca a observação nem dado clínico. Numa sessão por ordem de chegada, `arrival_number` é o número pelo qual o paciente é chamado, depois da chegada (#462). Um tipo de atendimento marcado `discreet` sai com `type_label` vazio, para que o nome ("Psiquiatria") não vá a um WhatsApp.
- **`confirm_by_patient` e `cancel_by_patient`** (#296): a resposta do paciente pelo link da mensagem, que o núcleo já conferiu. `expected_starts_at` é o horário que a mensagem mostrou: se a consulta mudou, `Conflict("rescheduled")`; chegada, em atendimento ou concluída, `Conflict("invalid_transition")`; já começada, `Conflict("started")`. A consulta grava a origem `patient_link` (sem pessoa em `confirmed_by_id`) e a página mostra "pelo paciente, pela mensagem". Confirmar de novo devolve a mesma consulta.
- **`waitlist_offer_candidates` e `book_from_waitlist_by_patient`** (#298): só com a opção da agenda "Oferecer vagas canceladas à lista de espera" (`offer_waitlist`, desligada por padrão, `Conflict("offer_disabled")`), que é a decisão da recepção da invariante 6. A lista vem na ordem da espera; o primeiro aceite marca a consulta (`booked_via="patient_link"`) e a entrada vira marcada, e o seguinte recebe `Conflict("slot_taken")`. Entrada vencida é `Conflict("expired")`; de outra agenda, `NotFound`.
- **`return_notice`** (#299): data-alvo, situação do pedido e se o paciente já tem consulta marcada na agenda depois do pedido.
- **`inactive_patients`** (#301): ids dos pacientes cuja última consulta realizada é anterior a `since` e que não têm consulta por vir, paginados até 100 e filtrados por `PatientService.notice_candidates` (fora anonimizado, falecido e restrito).

## Falar com a clínica, nas páginas do paciente

`clinic_contacts(actor=..., practice_id=None)` (#462) diz como o paciente fala com a clínica e chega a ela, sem depender de uma consulta: serve a um membro, à pessoa externa do portal (basta o acesso ativo, sem paciente ligado) e a um link público (`actor=None` em `system_context`). Devolve uma tupla de `ClinicContact`: o consultório de `practice_id`, ou todos os da organização (o padrão primeiro), para a página listar quando houver mais de um. Traz só o que a clínica já imprime para o paciente (nome, endereço, cidade, estado e telefone), nunca um profissional, o email, o CNPJ nem outra configuração.

- `phone` é o telefone como gravado no consultório (só os dígitos, num número brasileiro) e `phone_url`, o `tel:` pronto para o link; `place` é o endereço com a cidade numa linha.
- `map_url` ("Como chegar") é uma busca no Google Maps por `https://`, montada no servidor só com o nome e o endereço do próprio consultório; vazia sem endereço. Nada vai ao serviço de mapas antes do toque da pessoa. Quem desenha o link por conta própria usa `target="_blank" rel="noopener noreferrer"`, para não enviar o endereço da página do paciente.
- O pé da página já está pronto no include `med_scheduling/templates/med_scheduling/_clinic_contact.html` ([como usar](../../docs/extension-points.md#pé-das-páginas-do-paciente)).

## Pontos de extensão

`register_appointment_action(AppointmentAction(code, label, url_name, statuses, order, icon))` está **depreciada desde 0.4.0 e sai na 0.5.0 (#178): use o [encaixe](#encaixe-da-consulta) `med_scheduling.appointment_actions`.** Até lá, ela emite `DeprecationWarning` com o nome do encaixe e converte o DTO na contribuição equivalente `<code>_action`: um `POST` com o rótulo, a rota e a `order` do DTO, e as `statuses` como `visible` (a situação da consulta lida pelo `SchedulingService`, como "Atender" e "Receber"); o ícone entra em `ACTION_ICONS` e o código na tela (`AppointmentActionInfo.code`) continua `code`. O código é `<app_label>.<nome>` da própria app (`ValueError` fora disso ou para outro DTO com o mesmo código). A rota passa a ser resolvida como a do núcleo, com `organization_id` e `appointment_id` **pelo nome** (o check `skeleton.E056` confere): uma rota que os recebia com outros nomes precisa ser renomeada.

## Encaixe da consulta

A consulta declara um encaixe do núcleo ([encaixes de interface](https://github.com/alaorneto/skeleton/blob/v0.42.0/docs/extending.md#encaixes-de-interface), #177), em `interface_slots.py` (o `slots.py` da app é a conta dos horários livres). Outra app contribui com `contribute(SlotContribution(slot="med_scheduling.appointment_actions", ...))` no `ready()` dela, só pelo nome, sem importar esta app. Nome, tipo e sujeito são contrato público desta app: renomear exige depreciação e versão *major*.

| Encaixe | Tipo | Sujeito | Limite | Onde aparece |
|---|---|---|---|---|
| `med_scheduling.appointment_actions` | `action` | `appointment_id` | 6 | Barra de ações da página da consulta (a primeira habilitada é a ação principal) e linha da consulta no quadro da Recepção, quando ela chegou, está em atendimento ou foi realizada (substitui `register_appointment_action`) |
| `med_scheduling.appointment_panels` | `panel` | `appointment_id` | 4 | Página da consulta, depois dos dados da marcação (#302): a situação de um lembrete ou de uma confirmação, por exemplo. O núcleo desenha cada painel com o template e o `context` da contribuição, que autoriza pelo serviço da própria app; `visible` o esconde |
| `med_scheduling.reception_highlights` | `highlight` | `practice_id` | 1 | Recepção, na linha sob o título, depois das contagens da própria agenda (#319, #462): o primeiro destaque da contribuição, com rótulo e valor curtos (um total, nunca um paciente); recusado, com falha ou sem nada a dizer, some sem derrubar a tela |
| `med_scheduling.turn_highlights` | `highlight` | `appointment_id`, `patient_id` | 6 | O paciente da vez no Início (#460) e no Dia de quem atende, e "Antes de atender" na página da consulta (#462), só depois da chegada: no destaque, `neutral` entra no texto do detalhe e os outros tons viram etiquetas (até 4, com até 40 caracteres); na consulta, cada destaque é uma linha com `detail` e, com `href_name`, "Abrir". Declare `visible`: a página da consulta pergunta por ele, sem rodar o `context`, para não mostrar nem o lugar a quem não lê o prontuário. O que vem do prontuário é lido pelo serviço dele, que grava a leitura na trilha |
| `med_scheduling.tabs` | `tab` | `organization_id` | 3 | Uma aba de outra app em todas as páginas da rotina da agenda, entre Recepção e Lista de espera (#462): as teleconsultas do dia, por exemplo |

- **Situação da consulta:** o encaixe não sabe em que situação cada ação cabe. A contribuição diz isso no `visible(*, actor, appointment_id)`, lendo a consulta pelo `SchedulingService` (a agenda precisa estar em `dependencies` da app que contribui): `False`, `NotFound` ou `Forbidden` escondem a ação. É o que fazem "Atender" (`med_records.attend`, 10: chegou e em atendimento) e "Receber" (`med_finance.collect`, 20: chegou, em atendimento e realizada), ambas `POST`, sem porta, para as mesmas pessoas de antes (quem lê a consulta, com as duas apps ativas).
- **`context`:** opcional, como no núcleo: `None`/`True` habilita e `False` desenha o botão desabilitado; recusado ou com falha, a ação some sem derrubar a tela. A tela só passa o `sysid` e roda o `context` pelo núcleo (`resolve_slot`) apenas quando a contribuição tem um.
- **Desenho:** as telas desenham as ações na moldura delas, por `order` e depois pelo código: `method="post"` vira formulário com CSRF e `method="get"`, link; o ícone das ações da suíte vem de `ACTION_ICONS`, pelo código na tela (a contribuição do núcleo não tem ícone). A rota recebe `organization_id` e `appointment_id` e reautoriza.
- **`appointment_actions`** devolve as contribuições que o ator vê (o mesmo filtro do núcleo: apps ativas, rota, porta e `visible`; sem executar o `context`), com `method` no fim de `AppointmentActionInfo`.

## Avisos antes de concluir

`register_completion_warning(code, provider)` (#199) é um registry de regra: uma app que depende da agenda diz o que a pessoa precisa saber antes de concluir uma consulta. `provider(*, actor, appointment_id)` autoriza pelo serviço da própria app e devolve `CompletionWarning(message, url_name="", link_label="")` ou `None`; `NotFound`, `Forbidden`, `PermissionDenied` e `Unavailable` são "nada a dizer", e outra exceção vai para o log só com o código. O código é `<app_label>.<nome>` da app que registra (`ValueError` fora disso ou para outro provedor com o mesmo código), e só os provedores das apps ativas na organização são consultados. `completion_warnings(appointment_id)` devolve os avisos (`CompletionWarningInfo`, pelo código), e a confirmação de "Concluir a consulta" os mostra antes do botão, que passa a dizer "Concluir mesmo assim": concluir continua possível. A rota de `url_name` recebe `organization_id` e `appointment_id`, como uma ação, e reautoriza. O aviso é uma situação, nunca conteúdo clínico: o prontuário registra `med_records.open_draft` ("há atendimento em rascunho", com o link do rascunho só para o autor).

## O que outra app diz de uma linha da recepção

`register_row_marks(code, provider, rows="appointment")` (#462) é um registry de regra: uma app que depende da agenda diz, em poucas palavras, o que sabe das linhas de uma lista. `provider(*, actor, ids)` recebe todas as linhas de uma vez (até 200, só as que o ator lê), autoriza pelo serviço da própria app e devolve `{id: RowMark(kind, text, tone="neutral", detail="")}`. `rows` é `appointment` (a Recepção) ou `waitlist` (a lista de espera e a oferta da vaga aberta). O tipo diz onde a tela usa a marca: `payment` mantém na Recepção a consulta concluída que ainda deve, com o valor em `detail`, `reminder` é a situação da mensagem enviada ao paciente e `info`, qualquer outra coisa. O texto é curto (até 40 caracteres), nunca conteúdo clínico. O código é `<app_label>.<nome>` da app que registra; só os provedores das apps ativas são consultados, uma recusa é "nada a dizer" e uma falha vai para o log só com o código. O financeiro registra `med_finance.payment`.

## Notificações

`med_scheduling.reschedule_requested` (#462): a quem marca nas agendas de um bloqueio com pacientes, quando quem bloqueia pede à recepção para remarcar. Payload `schedule`, `period` e `count`, nunca um paciente; leva à página A remarcar, que mostra a cada pessoa só o que ela marca.

`med_scheduling.patient_arrived`: à pessoa ligada ao profissional da consulta, na chegada do paciente (`check_in`), uma vez por consulta (`dedupe_key` `arrived:<consulta>`); nada sai quando o profissional não tem pessoa ligada. Payload `code`, `starts_at` (UTC), `time` (a hora no relógio do consultório, `HH:MM`) e `status` (o rótulo da situação); nunca o paciente, a observação nem a prioridade. O texto de fábrica (#208) é "Paciente chegou: consulta {code} das {time}" e "A consulta {code}, das {time}, está com a situação “{status}”.", que a organização pode reescrever com os mesmos marcadores. O alvo é a consulta, tabela derivada sem página genérica no núcleo: `open_url` (`registration.arrival_link`) leva à página da consulta, só com a organização e o `sysid`, depois de o núcleo reautorizar a leitura.

## Contribuições à página do paciente

Registradas no `ready()` para `med_patients`: a aba `med_scheduling.appointments_tab` (código `med_scheduling.appointments` na página) os painéis `med_scheduling.appointments` ("Próxima consulta") e `med_scheduling.history` ("Últimas consultas") e a ação `med_scheduling.book_action` ("Marcar consulta") nos encaixes `med_patients.tabs`, `med_patients.summary` e `med_patients.actions` (#461); pelos pontos de extensão, provider de linha do tempo e de relatório do titular com o mesmo código, o passo de configuração `med_scheduling.practice` e o fuso do relógio da clínica `med_scheduling.practice` (`register_clinic_timezone`, #217: o fuso do consultório que o ator lê, ou `None`).

## API REST

As rotas de `/api/v1/o/<org>/apps/med_scheduling/` estão em `docs/spec.md` (seção "API REST"); cada uma chama um método desta classe.

## Histórico de versões
| Versão | Mudança |
|---|---|
| 0.1.0 | Primeira versão |
| 0.2.0 | Agendamento online pelo portal: `public_schedules`, `public_slots` e `book_external` (`allow_external`), `set_online_booking`, `PublicSchedule`, `PublicType`; `online_booking` (e a janela) no fim de `ScheduleInfo` e `AppointmentTypeInfo`, `booked_online` no fim de `AppointmentInfo`, com padrão. Modalidade presencial ou teleconsulta: `modality` em `AppointmentTypeInfo` e `AppointmentInfo` (no fim, com padrão), em `add_appointment_type`, `book` e no filtro de `appointments`; `set_modality`; `modality` no payload dos eventos e o evento `appointment_modality_changed` |
| 0.2.0 | Desfazer a chegada registrada por engano (#129): `undo_check_in`, com o prazo `CHECK_IN_UNDO_MINUTES` e o conflito `undo_expired`; o evento `appointment_arrival_undone`; `arrived_at` no fim de `AppointmentInfo`, com padrão (a recepção mostra há quanto tempo o paciente espera) |
| 0.2.0 | Ícone das ações de outras apps (#144): `icon` no fim de `AppointmentAction` e `AppointmentActionInfo`, com padrão vazio (o conceito cujo ícone o botão mostra) |
| 0.4.0 | Encaixe da consulta (#177): `med_scheduling.appointment_actions`; `appointment_actions` lista também as contribuições do encaixe; `method` no fim de `AppointmentActionInfo`, com padrão `post` |
| 0.4.0 | Depreciado (#178), sai na 0.5.0: `register_appointment_action` (use `med_scheduling.appointment_actions`), que vira envelope do encaixe com `DeprecationWarning`; `appointment_actions` passa a listar só o encaixe, e a rota de uma ação recebe `organization_id` e `appointment_id` pelo nome |
| 0.5.0 | Avisos (#205): `acknowledged` em `book`, `book_from_waitlist` e `check_in` (padrão `None`, sem avisos) liga os conflitos `past_time`, `fit_in_overlap` e `arrived_elsewhere` (`WARNINGS`), que passam com o código em `acknowledged`; `check_in` recusa a chegada fora do dia da consulta com `not_today`; `confirm` grava quem confirmou, `confirmed_by_id` no fim de `AppointmentDetail`, com padrão |
| 0.5.0 | Remarcação com histórico e vaga oferecida (#206): `MoveInfo` e `moves` no fim de `AppointmentDetail`, com padrão vazio (uma linha por remarcação, levada à consulta nova de uma troca de agenda); `appointment_type_id` opcional em `waitlist_candidates`; a página usa `reschedule(schedule_id=...)` e `add_to_waitlist(schedule_id=...)`, que já existiam |
| 0.5.0 | Retornos a marcar (#203): `request_return`, `return_requests`, `return_request`, `dismiss_return` e `ReturnRequestInfo`; `return_request_id` em `book` (padrão `None`); `return_of_id` e `return_of_code` no fim de `AppointmentDetail`, com padrão |
| 0.5.0 | Avisos antes de concluir (#199): `register_completion_warning`, `CompletionWarning`, `completion_warnings` e `CompletionWarningInfo` |
| 0.5.0 | Aviso de chegada (#208): `time` e `status` no payload de `med_scheduling.patient_arrived`, o texto com o código, a hora e a situação e o link para a consulta; as páginas do dia e da Recepção usam `my_professional` e `schedules` para "Minha agenda", sem método novo |
| 0.5.0 | Convênio na marcação (#207): `booking_coverages` e `CoverageChoice` (os convênios do paciente válidos no dia, lidos de `PatientService.coverages`, sem o número da carteirinha); `coverage_id` em `book` e `book_from_waitlist` (recusado quando não é do paciente ou não vale no dia) e no fim de `AppointmentInfo`, com padrão `None`; a remarcação para outra agenda leva o convênio |
| 0.12.0 | Consultas por id em lote (#310): `appointments_by_id`, até 50 consultas numa leitura, cada uma como `appointment` a dá em `appointment`; inexistente, de outra organização ou ilegível fica de fora do mesmo jeito |
| 0.12.0 | Dia e semana em lote (#309): `periods` (`PeriodPlan`), `blocks` (`BlockInfo`) e `day` no fim de `DayAgenda`, com padrão vazio: os períodos e os bloqueios que `day_plan` e `blocks` dão para o dia, e a data; `days`, o `day` de até 31 dias numa leitura, dia a dia |
| 0.12.0 | Grades em lote (#283): `availabilities` (`ScheduleAvailabilityInfo`), as grades semanais de até 200 agendas numa leitura, sem as que o ator não lê. `practice`, `schedules`, `professionals` e `appointment_types` são lidos uma vez por requisição (`request_memo` do núcleo), zerados por qualquer gravação nela |
| 0.10.0 | Avisos ao paciente em contexto de sistema (#293): `appointment_notice` (`AppointmentNotice`) e `discreet` no tipo de atendimento (#295); `confirm_by_patient` e `cancel_by_patient`, com `confirmed_via`, `cancelled_via` e `booked_via` no fim de `AppointmentDetail` (#296); `appointment_cancelled` e `appointment_confirmed` na versão 2 (#297); `offer_waitlist` na agenda e em `set_online_booking`, `waitlist_offer_candidates` (`WaitlistOffer`) e `book_from_waitlist_by_patient` (#298); o evento `return_requested` e `return_notice` (`ReturnNotice`, #299); `inactive_patients` (#301); o encaixe `med_scheduling.appointment_panels` (#302) |
| 0.12.0 | Busca global (#315): `appointments(code="")`, com padrão, acha a consulta pelo número (`A0000123`, sem diferenciar maiúscula); os provedores `med_scheduling.schedules` e `med_scheduling.appointments` ficam em `search.py`, fora do contrato |
| 0.12.0 | Sistema de design nas telas (#317): o encaixe `med_scheduling.reception_highlights` (#319), um cartão de outra app entre as contagens da Recepção; a Recepção, o Dia e o cancelamento da consulta seguem o desenho novo, sem mudar serviço |
| 0.23.0 | Portal (#415, #416, #417): `portal_appointments` e `PortalAppointment` (`allow_external`); o provedor do relógio da clínica lê no portal o fuso do consultório padrão; `payment_kind` no fim de `AppointmentNotice`, com padrão |
| 0.24.0 | Portal (#422, #423): `booked_online` e `billing_code` no fim de `AppointmentNotice`; `portal_appointments` pede o escopo `appointments` do portal, e `public_schedules`, `public_slots` e `book_external`, o escopo `act` |
| 0.25.0 | Equipamentos (#432, #433): `block_room`, `release_room_block`, `room_blocks`, `set_room_active` e `RoomBlockInfo`; a reserva e a remarcação recusam a sala ou o equipamento bloqueado com `room_unavailable`; `professional_id` no fim de `AppointmentNotice`, com padrão |
| 0.26.0 | Chegada pelo paciente (#437): `check_in_by_patient`, só em `system_context`, pela consulta ou pelo paciente (a consulta do dia que ainda não terminou), com o número, o evento e o aviso de `check_in`; a consulta que já chegou volta sem mudança e, sem consulta no dia, `None` |
| 0.29.0 | CNS do profissional (#447): `cns` em `register_professional` (padrão vazio) e em `update_professional`, conferido pelo dígito (`InvalidInput` no campo `cns`); `cns` no fim de `ProfessionalInfo`, com padrão |
| 0.29.0 | Faturar o convênio (#450): `coverage_id` no fim de `AppointmentNotice`, com padrão: a carteirinha pela qual a consulta foi marcada |
| 0.32.0 | Início por perfil (#460): `agenda_use` (`AgendaUse`), `to_reschedule` (`BlockedAppointment`), `open_slot` (`OpenSlot`) e `period_counts` (`PeriodCounts`); o encaixe `med_scheduling.turn_highlights` |
| 0.32.0 | Resumo do paciente (#461): `patient_appointments_summary` (`PatientAppointmentsInfo`): a próxima consulta, se o ator pode mudá-la, as últimas e as faltas em 12 meses |
| 0.32.0 | Recepção e remarcação (#462): `period_bookings` (`PeriodBookings`) e `block_schedules` (`BlockedPeriod`), o bloqueio que mostra quem está marcado; `rescheduling` (`RescheduleEntry`) e `mark_contact`; `reschedule(notify_patient=False)` com o job `med_scheduling.reschedule_notice`; `actions_by_appointment` (`AppointmentActions`) e `row_marks` (`RowMarkInfo`, `RowMark`, `register_row_marks`), em lote; `period_text`; `created_by_id` e `created_at` no fim de `BlockInfo`, com padrão; o encaixe `med_scheduling.tabs`, e `med_scheduling.turn_highlights` também no Dia e na página da consulta; a notificação `med_scheduling.reschedule_requested` |
| 0.32.0 | Configuração da agenda (#463): `type_prices` e `set_type_price` (`TypePrices`, `TypePrice`) pelo registry `register_type_pricing` (`TypePricing`); `code` passa a ser opcional em `add_appointment_type`: sem ele, o código e, no tipo particular, o código de cobrança saem do nome; `online_readiness` (`OnlineReadiness`, `OnlineKind`) e o registry `register_booking_portal` (`BookingPortal`, `BookingPortalStatus`); `professional_pending` (`ProfessionalPending`) |
| 0.32.0 | Páginas do paciente (#462): `clinic_contacts` (`ClinicContact`), o telefone, o endereço e o "Como chegar" da clínica para membro, portal e link público, com o include `med_scheduling/templates/med_scheduling/_clinic_contact.html`; `arrival_number` no fim de `AppointmentNotice`, com padrão `None` |
