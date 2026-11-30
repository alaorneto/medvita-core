# API de serviços: Exemplo de extensão

## Visão geral

`ExampleService` grava e lê notas sobre pacientes e cobra pelo financeiro como origem de conta.

## Dependência

`app_id`: `io.medvita.example`. Só para os testes.

## Serviços

### `ExampleService`

`setup`, `notes`, `read_note`, `add_note` e `bill`; as docstrings trazem autorização, erros e efeitos. `notes` lê o paciente por `PatientService.summary` (NotFound para paciente de outra organização ou ilegível), e é por ela que as contribuições aos encaixes autorizam (#179). `read_note` mostra como um add-on grava a leitura do próprio conteúdo clínico na trilha do prontuário (`RecordsService.record_read`).

## DTOs

`NoteInfo`: `sysid`, `patient_id`, `source`, `text`, `keep`.

## Histórico de versões
| Versão | Mudança |
|---|---|
| 0.1.0 | Primeira versão |
