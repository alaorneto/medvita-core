# med_patients: Pacientes

Regras do núcleo: `AGENTS.md` do Skeleton (link no [`AGENTS.md` da raiz](../AGENTS.md)). Regras da suíte: [`../AGENTS.md`](../AGENTS.md). Este arquivo só traz o que é próprio desta app.

## Propósito e limites

Cadastro do paciente como registro da organização (nunca um usuário): identificação, contatos, responsáveis, convênios, consentimentos LGPD e os pontos de extensão da página do paciente. É a base das outras três apps.

**Não faz:** dado clínico (é do `med_records`), valores e cobrança (`med_finance`), agenda (`med_scheduling`), fusão de cadastros duplicados, portal do paciente.

## Tabelas

- Contêiner `PatientRegistry` (o cadastro da clínica).
- Derivadas: `Patient` (do cadastro), `PatientGuardian`, `PatientCoverage` e `Consent` (do paciente), `ImportBatch` (do cadastro; os nomes do relatório saem 30 dias depois do fim, pelo job `med_patients.import_forget_names`, #463).
- Todo campo de identificação, contato, endereço e observação é `personal_fields`. Nenhum campo é `sensitive_fields`: não há dado de saúde aqui.

## Serviços e pontos de extensão

- Oferece `PatientService`, os encaixes da página do paciente (`slots.py`), os registries `register_timeline_provider`, `register_consent_purpose`, `register_retention_guard`, `register_patient_data_provider`, `register_setup_step`, `register_portal_patients` e `register_clinic_timezone` (`docs/extension-points.md` da raiz), e o relógio da clínica (`clock.py`: `clinic_timezone` e `clinic_page`, que toda página das quatro apps usa, ADR-004); `register_patient_section` e `register_summary_panel` são envelopes depreciados dos encaixes até a 0.5.0 (#178).
- Publica `patient_created`, `patient_updated`, `patient_status_changed` e `consent_changed`.
- Consome só serviços do núcleo.
- Avisos de utilidade (#409) passam por `PatientService.send_notice` e `contact_for` em toda tentativa. O provedor ativo de `register_notice_sender` mantém a idempotência e recebe só o destino do canal escolhido. O padrão de e-mail é o `MailService`. Texto, link e contato ficam fora de logs, eventos, auditoria e payloads de jobs.
- Busca global (`search.py`, #315, #392, #393): o provedor `med_patients.patients` ("Pacientes", conceito `med_patients.patient`) lê o termo como a lista de pacientes (`PatientService.lookup`: nome, nome social, responsável, código, CPF, fim do telefone), devolve `ref` e `concept` em todo resultado e resolve acessos recentes em lote (`resolve_patients`, via `PatientService.summaries`, omitindo pacientes anonimizados, excluídos ou ilegíveis). A tela de resumo do paciente (`detail`, em `GET`) grava o acesso recente. O sinal `med_patients.birthday` marca "Aniversário hoje" (`neutral`, peso 10) para pacientes vivos não anonimizados; outras apps anotam o conceito `med_patients.patient` pelo registro de sinais do núcleo sem `med_patients` depender delas. Termo sem palavra nem dígitos suficientes não acha ninguém.

## Invariantes do domínio

1. O código do paciente (`P` + 6 dígitos) vem da sequência sem lacunas e nunca muda.
2. CPF é opcional e único entre os cadastros vivos da organização.
3. Exclusão e anonimização consultam todas as guardas de retenção; um veto impede a operação.
4. Paciente com tratamento restrito não muda; paciente anonimizado é somente leitura para sempre.
5. Mensagem de erro e log citam o campo, nunca o valor.

## Testes e especificação

- Testes: `python -m pytest med_patients/tests -q -n auto` a partir da raiz, com o ambiente de `docs/development.md`.
- Especificação: `docs/spec.md`, decisões em `docs/adr.md` e contrato do serviço em `docs/service-api.md`, todos neste pacote.
