"""Tables, sequences, events and contributions of the records app, registered in ``ready()``."""

from __future__ import annotations

from django.utils.translation import gettext_lazy as _

APP_LABEL = "med_records"
# Exams and external documents attached to a chart or an encounter.
ATTACHMENT_TYPES = ("application/pdf", "image/jpeg", "image/png")
ATTACHMENT_MAX_BYTES = 20 * 1024 * 1024


def _archive_update(record, *, user, values):
    """Generic gateway update of an archive: only its name."""
    for name, value in values.items():
        setattr(record, name, value)
    record.save(update_fields=set(values))


def register_archive_tables() -> None:
    from skeleton.system.record_operations import RecordOperations, register_record_operations
    from skeleton.system.registry import AttachmentPolicy, TableSpec, register

    from .models import Archive, PatientChart

    register(
        TableSpec(
            model=Archive,
            description=_("Arquivos clínicos: quem lê um arquivo lê os prontuários dele."),
            label=_("Arquivos clínicos"),
            scope="organization",
            read_fields=("name", "kind", "is_default", "owner", "visibility"),
            write_fields=("name",),
            sensitive_fields=(),
            expose_api=True,
        )
    )
    register_record_operations("med_records.archive", RecordOperations(update=_archive_update))
    register(
        TableSpec(
            model=PatientChart,
            description=_("Prontuário de um paciente num arquivo clínico; a autorização vem do arquivo."),
            label=_("Prontuários"),
            scope="organization",
            read_fields=("archive", "patient", "opened_at", "last_entry_at"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="archive",
            attachments=AttachmentPolicy(max_bytes=ATTACHMENT_MAX_BYTES, types=ATTACHMENT_TYPES),
        )
    )


def register_contributions() -> None:
    """The retention guard and the setup step offered by the patients app, and who sees the app in the menu."""
    from applications.med_patients.service_api import SetupStep, register_retention_guard, register_setup_step
    from skeleton.system.navigation_visibility import register_navigation_visibility

    from .retention import retention_guard

    register_retention_guard("med_records.retention", retention_guard)
    register_setup_step(SetupStep("med_records.archives", _("Prontuário"), "med_records:setup", _has_archive, order=30))
    register_navigation_visibility(APP_LABEL, menu_visible)


def _has_archive(*, actor) -> bool:
    """The step is done once an archive exists: the administrator who set it up reads no chart (#218)."""
    from .service_api import RecordsService

    return RecordsService().reading(actor=actor).configured


def menu_visible(*, actor) -> bool:
    """Whether "Prontuário" shows in the menu and on the home page (#218): only presentation.

    Who reads a clinical archive, who works in the charts and may ask for one, and who manages the
    access (to set the archives up); the reception and the finance do not see it. The pages keep
    authorizing, so a direct URL answers as before.
    """
    from .service_api import RecordsService

    reading = RecordsService().reading(actor=actor)
    return reading.may_read or reading.manages


def register_clinical_types() -> None:
    """The eight basic section types and the five basic document kinds of the app."""
    from .documents import BASIC_KINDS
    from .extension import register_document_kind, register_section_type
    from .sections import BASIC_TYPES

    for section_type in BASIC_TYPES:
        register_section_type(section_type)
    for kind in BASIC_KINDS:
        register_document_kind(kind)


ENCOUNTER_SEQUENCE = "med_records.encounter"


def register_encounters() -> None:
    from skeleton.sequences.registry import SequenceSpec, register_sequence
    from skeleton.system.registry import AttachmentPolicy, DocumentPolicy, SealPolicy, TableSpec, register

    from .clinical_pdfs import ENCOUNTER_TEMPLATE
    from .models import Encounter, EncounterSection

    register(
        TableSpec(
            model=Encounter,
            description=_("Atendimentos do prontuário: rascunho do autor até a assinatura, que os sela."),
            label=_("Atendimentos"),
            scope="organization",
            read_fields=(
                "chart",
                "patient",
                "code",
                "kind",
                "occurred_at",
                "author",
                "author_name",
                "author_council",
                "appointment",
                "amends",
                "seal_digest",
            ),
            write_fields=(),
            sensitive_fields=(),
            personal_fields=("author_name", "author_council"),
            expose_api=False,
            access_parent="chart",
            attachments=AttachmentPolicy(max_bytes=ATTACHMENT_MAX_BYTES, types=ATTACHMENT_TYPES),
            seal=SealPolicy(attachments="frozen", comments="frozen"),
            # #402: the PDF of the signed encounter, issued by the service from the sealed text.
            documents=DocumentPolicy(templates=(ENCOUNTER_TEMPLATE,), issue_action="read"),
        )
    )
    register(
        TableSpec(
            model=EncounterSection,
            description=_("Seções estruturadas dos atendimentos; o conteúdo é dado de saúde."),
            label=_("Seções de atendimento"),
            scope="organization",
            read_fields=("encounter", "section_type", "type_version", "position", "data", "text"),
            write_fields=(),
            sensitive_fields=("data", "text"),
            expose_api=False,
            access_parent="encounter",
        )
    )
    register_sequence(
        SequenceSpec(key=ENCOUNTER_SEQUENCE, period="none", template="E{number:08d}", owner_app=APP_LABEL)
    )
    from skeleton.events.registry import EventType, register_event_type

    register_event_type(
        EventType(
            code="med_records.encounter_signed",
            table_key="med_records.encounter",
            payload_fields=("code", "chart", "patient", "kind", "occurred_at", "seal_digest"),
            owner_app=APP_LABEL,
        )
    )
    from .models import EncounterConsumption

    register(
        TableSpec(
            model=EncounterConsumption,
            description=_(
                "Itens de outras apps consumidos nos atendimentos (material, medicamento, vacina); "
                "a descrição é dado de saúde."
            ),
            label=_("Itens consumidos"),
            scope="organization",
            read_fields=("encounter", "provider", "item_ref", "item_label", "unit", "quantity", "lot"),
            write_fields=(),
            sensitive_fields=("item_label",),
            expose_api=False,
            access_parent="encounter",
        )
    )
    register_event_type(
        EventType(
            code="med_records.items_consumed",
            table_key="med_records.encounterconsumption",
            payload_fields=("encounter", "provider", "item_ref", "quantity", "lot"),
            owner_app=APP_LABEL,
        )
    )


def register_clinical_lists() -> None:
    from skeleton.system.registry import TableSpec, register

    from .models import Allergy, Medication

    register(
        TableSpec(
            model=Allergy,
            description=_("Alergias e intolerâncias do paciente no prontuário; substância e reação são dado de saúde."),
            label=_("Alergias"),
            scope="organization",
            read_fields=("chart", "substance", "category", "reaction", "severity", "status", "noted_on"),
            write_fields=(),
            sensitive_fields=("substance", "reaction"),
            expose_api=False,
            access_parent="chart",
        )
    )
    register(
        TableSpec(
            model=Medication,
            description=_("Medicamentos em uso do paciente no prontuário; são dado de saúde."),
            label=_("Medicamentos em uso"),
            scope="organization",
            read_fields=(
                "chart",
                "name",
                "dose",
                "route",
                "frequency",
                "started_on",
                "ended_on",
                "status",
                "note",
            ),
            write_fields=(),
            sensitive_fields=("name", "dose", "frequency", "note"),
            expose_api=False,
            access_parent="chart",
        )
    )


def register_icd10() -> None:
    from skeleton.system.registry import TableSpec, register

    from .models import Icd10Code

    register(
        TableSpec(
            model=Icd10Code,
            description=_("Tabela CID-10 de referência, global, carregada pelo operador com load_icd10."),
            label=_("CID-10"),
            scope="global",
            read_fields=("code", "description", "is_category"),
            write_fields=(),
            sensitive_fields=(),
            # The index of migration 0031 (InstallSearchIndex); the deployment check compares them.
            search_fields=("code", "description"),
            expose_api=False,
        )
    )


def register_lab_exams() -> None:
    """The TUSS laboratory exams (#353): global, read by every order, written only by the load."""
    from skeleton.system.registry import TableSpec, register

    from .models import LabExam

    register(
        TableSpec(
            model=LabExam,
            description=_("Exames laboratoriais da TUSS (ANS, tabela 22), globais, carregados na instalação."),
            label=_("Exames da TUSS"),
            scope="global",
            read_fields=("code", "term", "group", "version"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
        )
    )


def register_loinc_terms() -> None:
    """The LOINC laboratory terms (#377): global, read by the catalog pages, written only by ``load_loinc``."""
    from skeleton.system.registry import TableSpec, register

    from .models import LoincTerm

    register(
        TableSpec(
            model=LoincTerm,
            description=_("Termos de laboratório do LOINC (Regenstrief), globais, carregados na instalação."),
            label=_("Termos LOINC"),
            scope="global",
            read_fields=("code", "long_common_name", "short_name", "loinc_class", *LoincTerm.PARTS, "version"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
        )
    )


def register_lab_catalog() -> None:
    """The reference lab catalog (global, loaded by ``load_lab_catalog``) and the archive's own catalog (#186)."""
    from skeleton.system.registry import TableSpec, register

    from .models import ArchiveLabMarker, ArchiveLabPanel, ArchiveLabRange, LabMarker, LabPanel, LabReferenceRange

    range_fields = ("sex", "age_min_months", "age_max_months", "pregnancy", "low", "high", "label")
    register(
        TableSpec(
            model=LabMarker,
            description=_("Marcadores do catálogo de exames de referência, global, carregado com load_lab_catalog."),
            label=_("Marcadores de exames (referência)"),
            scope="global",
            read_fields=("code", "name", "unit", "loinc", "category", "decimals", "catalog_version"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
        )
    )
    register(
        TableSpec(
            model=LabReferenceRange,
            description=_("Faixas de referência do catálogo de exames, por sexo, idade e gestação, com a fonte."),
            label=_("Faixas de referência (catálogo)"),
            scope="global",
            read_fields=("marker", *range_fields, "source", "catalog_version"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
        )
    )
    register(
        TableSpec(
            model=LabPanel,
            description=_("Painéis de exames do catálogo de referência, com os marcadores em ordem."),
            label=_("Painéis de exames (referência)"),
            scope="global",
            read_fields=("code", "name", "markers", "catalog_version"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
        )
    )
    register(
        TableSpec(
            model=ArchiveLabMarker,
            description=_("Marcadores de exames próprios do arquivo clínico."),
            label=_("Marcadores de exames próprios"),
            scope="organization",
            read_fields=("archive", "code", "name", "unit", "loinc", "category", "decimals", "is_active"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="archive",
        )
    )
    register(
        TableSpec(
            model=ArchiveLabRange,
            description=_("Faixas de referência do laboratório da clínica; vencem as do catálogo."),
            label=_("Faixas de referência do laboratório"),
            scope="organization",
            read_fields=("archive", "marker", "archive_marker", "lab_name", *range_fields, "is_active"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="archive",
        )
    )
    register(
        TableSpec(
            model=ArchiveLabPanel,
            description=_("Painéis de exames próprios do arquivo clínico; com autor, são pessoais."),
            label=_("Painéis de exames próprios"),
            scope="organization",
            read_fields=("archive", "code", "name", "markers", "author", "is_active"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="archive",
        )
    )


DOCUMENT_SEQUENCE = "med_records.document"


def register_documents() -> None:
    from skeleton.events.registry import EventType, register_event_type
    from skeleton.sequences.registry import SequenceSpec, register_sequence
    from skeleton.system.registry import DocumentPolicy, SealPolicy, TableSpec, register

    from .clinical_pdfs import DOCUMENT_TEMPLATE
    from .models import ClinicalDocument, EntryTemplate
    from .portal import reads_document

    register(
        TableSpec(
            model=EntryTemplate,
            description=_("Modelos de atendimento e de documento do arquivo clínico; com autor, são pessoais."),
            label=_("Modelos"),
            scope="organization",
            read_fields=(
                "archive",
                "name",
                "specialty",
                "kind",
                "sections",
                "document_kind",
                "body",
                "author",
                "is_active",
            ),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="archive",
        )
    )
    register(
        TableSpec(
            model=ClinicalDocument,
            description=_("Documentos clínicos simples; o texto é dado de saúde e o documento emitido é selado."),
            label=_("Documentos clínicos"),
            scope="organization",
            read_fields=(
                "chart",
                "patient",
                "code",
                "kind",
                "title",
                "body",
                "issued_at",
                "author",
                "author_name",
                "author_council",
                "encounter",
                "replaces",
                "allergy_confirmations",
                "seal_digest",
            ),
            write_fields=(),
            sensitive_fields=("title", "body", "allergy_confirmations"),
            personal_fields=("author_name", "author_council"),
            expose_api=False,
            access_parent="chart",
            seal=SealPolicy(attachments="frozen", comments="frozen"),
            # #402: the PDF of the issued document, issued by the service from the sealed text.
            # #424: the patient downloads it in the portal, by the link the portal app keeps.
            documents=DocumentPolicy(
                templates=(DOCUMENT_TEMPLATE,), issue_action="read", external_reader=reads_document
            ),
        )
    )
    register_sequence(SequenceSpec(key=DOCUMENT_SEQUENCE, period="none", template="D{number:08d}", owner_app=APP_LABEL))
    register_event_type(
        EventType(
            code="med_records.document_issued",
            table_key="med_records.clinicaldocument",
            payload_fields=("code", "chart", "patient", "kind", "seal_digest"),
            owner_app=APP_LABEL,
        )
    )
    # The PDF was asked for and is still being made (#464): who tells the patient waits for it.
    register_event_type(
        EventType(
            code="med_records.document_pdf_requested",
            table_key="med_records.clinicaldocument",
            payload_fields=("code", "chart", "patient"),
            owner_app=APP_LABEL,
        )
    )


LAB_ORDER_SEQUENCE = "med_records.lab_order"


def register_lab_orders() -> None:
    """The lab order and its items (#187): derived from the chart, sealed when issued."""
    from skeleton.events.registry import EventType, register_event_type
    from skeleton.sequences.registry import SequenceSpec, register_sequence
    from skeleton.system.registry import SealPolicy, TableSpec, register

    from .models import LabOrder, LabOrderItem

    register(
        TableSpec(
            model=LabOrder,
            description=_(
                "Pedidos de exames do prontuário: rascunho do autor até a emissão, que gera o documento e sela o "
                "pedido; a indicação clínica é dado de saúde."
            ),
            label=_("Pedidos de exames"),
            scope="organization",
            read_fields=(
                "chart",
                "patient",
                "code",
                "requested_at",
                "author",
                "clinical_indication",
                "encounter",
                "status",
                "document",
                "seal_digest",
            ),
            write_fields=(),
            sensitive_fields=("clinical_indication",),
            expose_api=False,
            access_parent="chart",
            seal=SealPolicy(attachments="frozen", comments="frozen"),
        )
    )
    register(
        TableSpec(
            model=LabOrderItem,
            description=_("Marcadores de cada pedido de exames, fotografados do catálogo; são dado de saúde."),
            label=_("Itens de pedido de exames"),
            scope="organization",
            read_fields=("order", "marker_ref", "marker_code", "marker_name", "panel_code", "panel_name", "position"),
            write_fields=(),
            sensitive_fields=("marker_code", "marker_name", "panel_code", "panel_name"),
            expose_api=False,
            access_parent="order",
        )
    )
    register_sequence(
        SequenceSpec(key=LAB_ORDER_SEQUENCE, period="none", template="X{number:08d}", owner_app=APP_LABEL)
    )
    register_event_type(
        EventType(
            code="med_records.lab_order_issued",
            table_key="med_records.laborder",
            payload_fields=("code", "chart", "patient", "document", "seal_digest"),
            owner_app=APP_LABEL,
        )
    )


LAB_RESULTS_SEQUENCE = "med_records.lab_results"


def register_lab_results() -> None:
    """The lab result sets and their results (#188): derived from the chart, sealed when confirmed."""
    from skeleton.events.registry import EventType, register_event_type
    from skeleton.sequences.registry import SequenceSpec, register_sequence
    from skeleton.system.registry import SealPolicy, TableSpec, register

    from .models import LabResult, LabResultSeen, LabResultSet

    register(
        TableSpec(
            model=LabResultSet,
            description=_(
                "Conjuntos de resultados de exames do prontuário: rascunho do autor até a confirmação, que sela o "
                "conjunto com as faixas de referência usadas; correção é um conjunto novo que substitui o anterior."
            ),
            label=_("Resultados de exames"),
            scope="organization",
            read_fields=(
                "chart",
                "patient",
                "code",
                "author",
                "collected_on",
                "lab_name",
                "order",
                "attachment",
                "sex",
                "age_months",
                "pregnancy",
                "status",
                "source",
                "supersedes",
                "confirmed_at",
                "seal_digest",
            ),
            write_fields=(),
            # The photographs of the patient: sex and age are personal data, pregnancy is health data.
            sensitive_fields=("lab_name", "pregnancy"),
            personal_fields=("sex", "age_months"),
            expose_api=False,
            access_parent="chart",
            seal=SealPolicy(attachments="frozen", comments="frozen"),
        )
    )
    register(
        TableSpec(
            model=LabResult,
            description=_(
                "Cada resultado de um conjunto, com o valor e a faixa de referência fotografada no lançamento; "
                "são dado de saúde."
            ),
            label=_("Resultados de exame"),
            scope="organization",
            read_fields=(
                "result_set",
                "marker_ref",
                "marker_code",
                "marker_name",
                "unit",
                "value",
                "value_text",
                "range_ref",
                "range_low",
                "range_high",
                "range_label",
                "range_source",
                "flag",
                "position",
            ),
            write_fields=(),
            sensitive_fields=(
                "marker_code",
                "marker_name",
                "value",
                "value_text",
                "range_low",
                "range_high",
                "range_label",
                "range_source",
                "flag",
            ),
            expose_api=False,
            access_parent="result_set",
        )
    )
    register(
        TableSpec(
            model=LabResultSeen,
            description=_("Marca de visto de quem pediu o exame num conjunto de resultados: quem viu e quando."),
            label=_("Resultados vistos"),
            scope="organization",
            read_fields=("result_set", "person", "seen_at"),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="result_set",
        )
    )
    register_sequence(
        SequenceSpec(key=LAB_RESULTS_SEQUENCE, period="none", template="R{number:08d}", owner_app=APP_LABEL)
    )
    register_event_type(
        EventType(
            code="med_records.lab_results_confirmed",
            table_key="med_records.labresultset",
            payload_fields=("code", "chart", "patient", "status", "supersedes", "seal_digest"),
            owner_app=APP_LABEL,
        )
    )


LAB_RESULTS_NOTIFICATION = "med_records.lab_results_ready"


def lab_results_link(user, row) -> str | None:
    """The page of the results the notice is about: only the organization and the ``sysid``.

    The core calls it after it re-authorized the person's read of the set, and the page asks for the
    clinical read again (ADR-007).
    """
    from django.urls import reverse

    if not row.target_sysid:
        return None
    return reverse("med_records:lab_results", args=(row.organization_id, row.target_sysid))


def register_notifications() -> None:
    """ "Resultado de exame disponível", to who ordered the exam (#464): the set's code, never exam, value or patient."""
    from skeleton.notifications.registry import NotificationField, NotificationType, register_notification_type

    register_notification_type(
        NotificationType(
            code=LAB_RESULTS_NOTIFICATION,
            label="Resultado de exame disponível",  # A plain string: the core inbox returns it as is.
            payload_fields=("code",),
            target_table_key="med_records.labresultset",
            owner_app=APP_LABEL,
            group_key="lab_results:{target}",
            open_url=lab_results_link,
            description=_("Quando outra pessoa confirma o resultado de um exame que você pediu."),
            fields=(NotificationField("code", _("Código do conjunto de resultados")),),
            title=_("Resultado de exame disponível: {code}"),
            body=_("Um exame que você pediu tem resultado, no conjunto {code}. Ele está em Exames novos."),
        )
    )


def register_access_log() -> None:
    from skeleton.system.registry import TableSpec, register

    from .models import AccessLog

    register(
        TableSpec(
            model=AccessLog,
            description=_("Trilha de leitura do prontuário: quem leu conteúdo clínico, o quê, quando e de onde."),
            label=_("Trilha de leitura"),
            scope="organization",
            read_fields=(
                "chart",
                "actor",
                "action",
                "target_table",
                "target_id",
                "at",
                "origin",
                "client_id",
                "target_app",
                "via",
            ),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="chart",
        )
    )


def register_token_scopes() -> None:
    """The named scope of the read-only REST API (#61); clinical writing has no scope, it stays on the pages."""
    from skeleton.integrations.tokens.scopes import register_token_scope

    from .api_support import SCOPE_READ

    register_token_scope(SCOPE_READ, _("Ler prontuários, atendimentos e documentos pela API"))


REPORT_SEQUENCE = "med_records.report"


def register_reports() -> None:
    """The exam reports (#358, #359, ADR-009): the clinic's templates, the reports, the event and the card."""
    from skeleton.events.registry import EventType, register_event_type
    from skeleton.sequences.registry import SequenceSpec, register_sequence
    from skeleton.system.registry import DocumentPolicy, SealPolicy, TableSpec, register

    from .extension import register_report_template
    from .models import ArchiveReportTemplate, ExamReport
    from .reports import BASIC_TEMPLATE, PDF_TEMPLATE, register_widget

    register(
        TableSpec(
            model=ArchiveReportTemplate,
            description=_(
                "Modelos de laudo do arquivo clínico, uma linha por versão; o laudo guarda a versão que usou."
            ),
            label=_("Modelos de laudo"),
            scope="organization",
            read_fields=(
                "archive",
                "family",
                "version",
                "name",
                "exam_codes",
                "sections",
                "phrases",
                "is_current",
                "is_active",
            ),
            write_fields=(),
            sensitive_fields=(),
            expose_api=False,
            access_parent="archive",
        )
    )
    register(
        TableSpec(
            model=ExamReport,
            description=_(
                "Laudos de exame do prontuário: rascunho do autor até a emissão, que o sela; a correção é um laudo "
                "novo que substitui o emitido. Seções, valores e exame são dado de saúde."
            ),
            label=_("Laudos de exame"),
            scope="organization",
            read_fields=(
                "chart",
                "patient",
                "code",
                "author",
                "status",
                "template_ref",
                "template_version",
                "template_name",
                "exam_name",
                "exam_code",
                "sections",
                "data",
                "attachments",
                "order",
                "encounter",
                "replaces",
                "reason",
                "issued_at",
                "author_name",
                "author_council",
                "seal_digest",
            ),
            write_fields=(),
            sensitive_fields=("exam_name", "exam_code", "sections", "data", "attachments", "reason"),
            personal_fields=("author_name", "author_council"),
            expose_api=False,
            access_parent="chart",
            seal=SealPolicy(attachments="frozen", comments="frozen"),
            # #362: the PDF handed to the patient, issued by the service from the sealed text.
            documents=DocumentPolicy(templates=(PDF_TEMPLATE,), issue_action="read"),
        )
    )
    register_sequence(SequenceSpec(key=REPORT_SEQUENCE, period="none", template="L{number:08d}", owner_app=APP_LABEL))
    register_event_type(
        EventType(
            code="med_records.report_issued",
            table_key="med_records.examreport",
            payload_fields=("code", "chart", "patient", "status", "replaces", "seal_digest"),
            owner_app=APP_LABEL,
        )
    )
    register_report_template(BASIC_TEMPLATE)
    register_widget()


def register_slots() -> None:
    """The six slots of the records screens (#176, #359): clinical strip, chart overview, draft actions and panels."""
    from .slots import declare_slots

    declare_slots()
