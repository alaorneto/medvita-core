"""Tables of the records app (docs/spec.md, "Modelo de dados").

One container decides access: ``Archive`` (a clinical archive, of the whole clinic or of one
professional). Every other table is derived from it (``TableSpec.access_parent``), directly or
through the patient's chart. Clinical content is in ``sensitive_fields``.
"""

from __future__ import annotations

from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy

from skeleton.common.models import OrganizationRecord, SealableMixin, SecuredRecord, SystemRecord


class Archive(SecuredRecord):
    """A clinical archive: the unit of confidentiality (who reads it reads its charts)."""

    class Kind(models.TextChoices):
        SHARED = "shared", gettext_lazy("Da clínica")
        PERSONAL = "personal", gettext_lazy("De um profissional")

    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.SHARED)
    is_default = models.BooleanField(default=False)
    immutable_fields = ("kind",)

    class Meta(SecuredRecord.Meta):
        constraints = SecuredRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("organization",),
                condition=Q(is_default=True, deleted_at__isnull=True),
                name="med_records_one_default_archive",
                violation_error_code="unique",
            ),
        ]
        ordering = ("-is_default", "name", "sysid")

    def __str__(self) -> str:
        return self.name


class PatientChart(OrganizationRecord):
    """The chart of one patient in one archive."""

    archive = models.ForeignKey(Archive, on_delete=models.PROTECT, related_name="+")
    patient = models.ForeignKey("med_patients.Patient", on_delete=models.PROTECT, related_name="med_records_charts")
    opened_at = models.DateTimeField()
    last_entry_at = models.DateTimeField(null=True, blank=True)
    immutable_fields = ("archive_id", "patient_id", "opened_at")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("archive", "patient"),
                condition=Q(deleted_at__isnull=True),
                name="med_records_one_chart_per_archive",
                violation_error_code="unique",
            ),
        ]
        indexes = [models.Index(fields=("organization", "patient"), name="med_records_chart_patient")]
        ordering = ("opened_at", "sysid")


class Encounter(SealableMixin, OrganizationRecord):
    """One encounter of the chart: a draft only its author changes, sealed when signed.

    A signed encounter never changes; a correction is an addendum (``kind="addendum"``) pointing
    to the original with ``amends``.
    """

    class Kind(models.TextChoices):
        CONSULTATION = "consultation", gettext_lazy("Consulta")
        RETURN = "return", gettext_lazy("Retorno")
        PROCEDURE = "procedure", gettext_lazy("Procedimento")
        # An assessment (nutritional, physiotherapy, psychological…) started from its appointment (#199).
        ASSESSMENT = "assessment", gettext_lazy("Avaliação")
        REMOTE_CONTACT = "remote_contact", gettext_lazy("Contato a distância")
        NOTE = "note", gettext_lazy("Anotação")
        ADDENDUM = "addendum", gettext_lazy("Adendo")

    chart = models.ForeignKey(PatientChart, on_delete=models.PROTECT, related_name="+")
    patient = models.ForeignKey("med_patients.Patient", on_delete=models.PROTECT, related_name="+")
    code = models.CharField(max_length=20)
    kind = models.CharField(max_length=16, choices=Kind.choices, default=Kind.CONSULTATION)
    occurred_at = models.DateTimeField()
    author = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, related_name="+")
    author_name = models.CharField(max_length=200, blank=True)
    author_council = models.CharField(max_length=60, blank=True)
    appointment = models.ForeignKey(
        "med_scheduling.Appointment", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    amends = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    # The references are immutable from creation (immutable_fields); the seal digest covers them
    # through ``seal_extra`` and the seal freezes the columns a draft may still change.
    seal_fields = ("code", "kind", "occurred_at", "author_name", "author_council")
    immutable_fields = ("chart_id", "patient_id", "author_id", "appointment_id", "amends_id")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(fields=("organization", "code"), name="med_records_encounter_code"),
            models.CheckConstraint(
                condition=Q(kind="addendum", amends__isnull=False) | (~Q(kind="addendum") & Q(amends__isnull=True)),
                name="med_records_addendum_amends",
            ),
        ]
        indexes = [models.Index(fields=("chart", "occurred_at"), name="med_records_encounter_chart")]
        ordering = ("-occurred_at", "sysid")


class EncounterSection(OrganizationRecord):
    """A structured section of an encounter; frozen with the encounter's seal."""

    encounter = models.ForeignKey(Encounter, on_delete=models.PROTECT, related_name="+")
    section_type = models.CharField(max_length=80)
    type_version = models.PositiveSmallIntegerField(default=1)
    position = models.PositiveSmallIntegerField(default=0)
    data = models.JSONField(default=dict, blank=True)
    text = models.TextField(blank=True)
    seal_parent = "encounter"
    immutable_fields = ("encounter_id", "section_type")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("encounter", "section_type", "position"),
                condition=Q(deleted_at__isnull=True),
                name="med_records_one_section_per_slot",
                violation_error_code="unique",
            ),
        ]
        ordering = ("position", "section_type", "sysid")


class EncounterConsumption(OrganizationRecord):
    """An item another app offers (a material, a medicine, a vaccine) used in the encounter; frozen with its seal.

    The item is a photograph of the provider's offer (``item_ref``, ``item_label``, ``unit``), never
    a key to the other app's tables. ``item_label`` may say why the patient came ("vacina
    antirrábica"): it is sensitive and never leaves in an event; ``item_ref`` is the provider's
    opaque reference, which is what the event carries.
    """

    encounter = models.ForeignKey(Encounter, on_delete=models.PROTECT, related_name="+")
    provider = models.CharField(max_length=81)
    item_ref = models.CharField(max_length=80)
    item_label = models.CharField(max_length=200)
    unit = models.CharField(max_length=20, blank=True)
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    lot = models.CharField(max_length=40, blank=True)
    seal_parent = "encounter"
    immutable_fields = ("encounter_id", "provider", "item_ref", "item_label", "unit")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="med_records_consumption_quantity"),
        ]
        ordering = ("created_at", "sysid")


class Allergy(OrganizationRecord):
    """An allergy or intolerance of the patient, on the chart."""

    class Category(models.TextChoices):
        DRUG = "drug", gettext_lazy("Medicamento")
        FOOD = "food", gettext_lazy("Alimento")
        ENVIRONMENT = "environment", gettext_lazy("Ambiental")
        OTHER = "other", gettext_lazy("Outra")

    class Severity(models.TextChoices):
        MILD = "mild", gettext_lazy("Leve")
        MODERATE = "moderate", gettext_lazy("Moderada")
        SEVERE = "severe", gettext_lazy("Grave")
        UNKNOWN = "unknown", gettext_lazy("Não informada")

    class Status(models.TextChoices):
        ACTIVE = "active", gettext_lazy("Ativa")
        RESOLVED = "resolved", gettext_lazy("Resolvida")
        REFUTED = "refuted", gettext_lazy("Descartada")

    chart = models.ForeignKey(PatientChart, on_delete=models.PROTECT, related_name="+")
    substance = models.CharField(max_length=200)
    category = models.CharField(max_length=12, choices=Category.choices, default=Category.OTHER)
    reaction = models.CharField(max_length=300, blank=True)
    severity = models.CharField(max_length=10, choices=Severity.choices, default=Severity.UNKNOWN)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    noted_on = models.DateField(null=True, blank=True)
    immutable_fields = ("chart_id",)

    class Meta(OrganizationRecord.Meta):
        ordering = ("substance", "sysid")


class Medication(OrganizationRecord):
    """A medication the patient uses, on the chart."""

    class Status(models.TextChoices):
        ACTIVE = "active", gettext_lazy("Em uso")
        SUSPENDED = "suspended", gettext_lazy("Suspenso")
        ENDED = "ended", gettext_lazy("Encerrado")

    chart = models.ForeignKey(PatientChart, on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=200)
    dose = models.CharField(max_length=80, blank=True)
    route = models.CharField(max_length=40, blank=True)
    frequency = models.CharField(max_length=120, blank=True)
    started_on = models.DateField(null=True, blank=True)
    ended_on = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    note = models.CharField(max_length=300, blank=True)
    immutable_fields = ("chart_id",)

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.CheckConstraint(
                condition=Q(ended_on__isnull=True)
                | Q(started_on__isnull=True)
                | Q(ended_on__gte=models.F("started_on")),
                name="med_records_medication_dates",
            ),
        ]
        ordering = ("name", "sysid")


class Icd10Code(SystemRecord):
    """The ICD-10 reference table, global to the platform and written only by ``load_icd10``.

    The repository does not ship the table: the operator loads the official one (DATASUS).
    """

    code = models.CharField(max_length=8, unique=True)
    description = models.CharField(max_length=300)
    is_category = models.BooleanField(default=False)
    search_text = models.CharField(max_length=320, db_index=True)

    class Meta(SystemRecord.Meta):
        ordering = ("code",)


class LabExam(SystemRecord):
    """A laboratory exam of the TUSS (ANS, table 22, group 4.03), global and written only by the load (#353).

    What an order may ask besides the markers of the catalog: the TUSS code and term are what the
    health plans read. ``version`` is the TUSS release (``AAAAMM``) the term came from.
    """

    code = models.CharField(max_length=8, unique=True)
    term = models.CharField(max_length=300)
    group = models.CharField(max_length=5)
    version = models.CharField(max_length=6)
    search_text = models.CharField(max_length=320, db_index=True)

    class Meta(SystemRecord.Meta):
        ordering = ("code",)


class LoincTerm(SystemRecord):
    """A laboratory term of LOINC (#377), global and written only by ``load_loinc``.

    The fields are LOINC's as the package has them (the license forbids changing them): ``long_common_name``,
    ``short_name`` and ``loinc_class`` from the LOINC Table, and the six parts of the fully-specified name from
    the Brazilian Portuguese linguistic variant (empty when the variant lacks them). ``version`` is the LOINC
    release the row came from. ``display_name`` is the official name shown next to the code.
    """

    PARTS = ("component_pt", "property_pt", "time_aspct_pt", "system_pt", "scale_typ_pt", "method_typ_pt")

    code = models.CharField(max_length=10, unique=True)
    long_common_name = models.CharField(max_length=300)
    short_name = models.CharField(max_length=120, blank=True)
    loinc_class = models.CharField(max_length=40)
    component_pt = models.CharField(max_length=300, blank=True)
    property_pt = models.CharField(max_length=60, blank=True)
    time_aspct_pt = models.CharField(max_length=60, blank=True)
    system_pt = models.CharField(max_length=160, blank=True)
    scale_typ_pt = models.CharField(max_length=30, blank=True)
    method_typ_pt = models.CharField(max_length=200, blank=True)
    version = models.CharField(max_length=10)
    search_text = models.CharField(max_length=320, db_index=True)

    class Meta(SystemRecord.Meta):
        ordering = ("code",)

    @property
    def display_name(self) -> str:
        """The Portuguese fully-specified name (the parts joined by ``:``), or the long common name without it."""
        if not self.component_pt:
            return self.long_common_name
        return ":".join(value for value in (getattr(self, part) for part in self.PARTS) if value)


class LabCategory(models.TextChoices):
    """The group a lab marker is listed under (#186)."""

    GLUCOSE = "glucose", gettext_lazy("Glicemia e insulina")
    LIPIDS = "lipids", gettext_lazy("Lipídios")
    LIVER = "liver", gettext_lazy("Fígado")
    KIDNEY = "kidney", gettext_lazy("Rins")
    BLOOD_COUNT = "blood_count", gettext_lazy("Hemograma")
    IRON = "iron", gettext_lazy("Ferro")
    VITAMINS = "vitamins", gettext_lazy("Vitaminas")
    MINERALS = "minerals", gettext_lazy("Minerais e eletrólitos")
    THYROID = "thyroid", gettext_lazy("Tireoide")
    HORMONES = "hormones", gettext_lazy("Hormônios")
    INFLAMMATION = "inflammation", gettext_lazy("Inflamação")
    PROTEINS = "proteins", gettext_lazy("Proteínas")
    OTHER = "other", gettext_lazy("Outros")


class LabSex(models.TextChoices):
    """Who a reference range is for: one sex or anyone."""

    FEMALE = "female", gettext_lazy("Feminino")
    MALE = "male", gettext_lazy("Masculino")
    ANY = "any", gettext_lazy("Qualquer")


class LabPregnancy(models.TextChoices):
    """The pregnancy a reference range is for: none, one trimester, or any situation."""

    NONE = "none", gettext_lazy("Fora da gestação")
    T1 = "t1", gettext_lazy("Gestação, 1º trimestre")
    T2 = "t2", gettext_lazy("Gestação, 2º trimestre")
    T3 = "t3", gettext_lazy("Gestação, 3º trimestre")
    ANY = "any", gettext_lazy("Qualquer situação")


def _range_constraints(prefix: str) -> list[models.BaseConstraint]:
    return [
        models.CheckConstraint(condition=Q(low__isnull=False) | Q(high__isnull=False), name=f"{prefix}_has_a_limit"),
        models.CheckConstraint(
            condition=Q(low__isnull=True) | Q(high__isnull=True) | Q(low__lte=models.F("high")),
            name=f"{prefix}_low_not_above_high",
        ),
        models.CheckConstraint(
            condition=Q(age_min_months__isnull=True)
            | Q(age_max_months__isnull=True)
            | Q(age_min_months__lt=models.F("age_max_months")),
            name=f"{prefix}_ages",
        ),
        models.CheckConstraint(condition=Q(sex__in=LabSex.values), name=f"{prefix}_sex"),
        models.CheckConstraint(condition=Q(pregnancy__in=LabPregnancy.values), name=f"{prefix}_pregnancy"),
    ]


class LabMarker(SystemRecord):
    """A marker of the reference lab catalog (#186): global, read only, written only by ``load_lab_catalog``.

    A new catalog version creates new rows and never changes the old ones: results keep pointing
    at the row they were entered with.
    """

    code = models.CharField(max_length=40)
    name = models.CharField(max_length=120)
    unit = models.CharField(max_length=20)
    loinc = models.CharField(max_length=10, blank=True)
    category = models.CharField(max_length=16, choices=LabCategory.choices, default=LabCategory.OTHER)
    decimals = models.PositiveSmallIntegerField(default=0)
    catalog_version = models.CharField(max_length=20)
    search_text = models.CharField(max_length=320, db_index=True)
    immutable_fields = ("code", "name", "unit", "loinc", "category", "decimals", "catalog_version", "search_text")

    class Meta(SystemRecord.Meta):
        constraints = SystemRecord.Meta.constraints + [
            models.UniqueConstraint(fields=("catalog_version", "code"), name="med_records_lab_marker_code"),
            models.CheckConstraint(condition=Q(decimals__lte=4), name="med_records_lab_marker_decimals"),
        ]
        ordering = ("catalog_version", "name", "code")


class LabReferenceRange(SystemRecord):
    """A reference range of a catalog marker, by sex, age in months ``[min, max)`` and pregnancy (#186).

    ``low`` or ``high`` may be open (``NULL``); ``source`` says where the values come from.
    """

    marker = models.ForeignKey(LabMarker, on_delete=models.PROTECT, related_name="+")
    sex = models.CharField(max_length=8, choices=LabSex.choices, default=LabSex.ANY)
    age_min_months = models.PositiveIntegerField(null=True, blank=True)
    age_max_months = models.PositiveIntegerField(null=True, blank=True)
    pregnancy = models.CharField(max_length=4, choices=LabPregnancy.choices, default=LabPregnancy.ANY)
    low = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    high = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    label = models.CharField(max_length=120, blank=True)
    source = models.CharField(max_length=200)
    catalog_version = models.CharField(max_length=20)
    immutable_fields = (
        "marker_id",
        "sex",
        "age_min_months",
        "age_max_months",
        "pregnancy",
        "low",
        "high",
        "label",
        "source",
        "catalog_version",
    )

    class Meta(SystemRecord.Meta):
        constraints = SystemRecord.Meta.constraints + _range_constraints("med_records_lab_range")
        ordering = ("catalog_version", "marker_id", "sex", "age_min_months", "pregnancy", "sysid")


class LabPanel(SystemRecord):
    """A panel of the reference lab catalog (#186): ``markers`` are the ordered codes of its version."""

    code = models.CharField(max_length=40)
    name = models.CharField(max_length=120)
    markers = models.JSONField(default=list)
    catalog_version = models.CharField(max_length=20)
    immutable_fields = ("code", "name", "markers", "catalog_version")

    class Meta(SystemRecord.Meta):
        constraints = SystemRecord.Meta.constraints + [
            models.UniqueConstraint(fields=("catalog_version", "code"), name="med_records_lab_panel_code"),
        ]
        ordering = ("catalog_version", "name", "code")


class ArchiveLabMarker(OrganizationRecord):
    """A marker of the clinic's own catalog, in a clinical archive (#186)."""

    archive = models.ForeignKey(Archive, on_delete=models.PROTECT, related_name="+")
    code = models.CharField(max_length=40)
    name = models.CharField(max_length=120)
    unit = models.CharField(max_length=20)
    loinc = models.CharField(max_length=10, blank=True)
    category = models.CharField(max_length=16, choices=LabCategory.choices, default=LabCategory.OTHER)
    decimals = models.PositiveSmallIntegerField(default=0)
    search_text = models.CharField(max_length=320)
    is_active = models.BooleanField(default=True)
    immutable_fields = ("archive_id", "code")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("archive", "code"),
                condition=Q(deleted_at__isnull=True),
                name="med_records_archive_lab_marker_code",
                violation_error_code="unique",
            ),
            models.CheckConstraint(condition=Q(decimals__lte=4), name="med_records_archive_lab_marker_decimals"),
        ]
        ordering = ("name", "code", "sysid")


class ArchiveLabRange(OrganizationRecord):
    """A reference range of the clinic's laboratory (``lab_name``), for a catalog or own marker (#186).

    An active range of the archive wins over the catalog's for the same marker.
    """

    archive = models.ForeignKey(Archive, on_delete=models.PROTECT, related_name="+")
    marker = models.ForeignKey(LabMarker, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    archive_marker = models.ForeignKey(
        ArchiveLabMarker, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    lab_name = models.CharField(max_length=120)
    sex = models.CharField(max_length=8, choices=LabSex.choices, default=LabSex.ANY)
    age_min_months = models.PositiveIntegerField(null=True, blank=True)
    age_max_months = models.PositiveIntegerField(null=True, blank=True)
    pregnancy = models.CharField(max_length=4, choices=LabPregnancy.choices, default=LabPregnancy.ANY)
    low = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    high = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    label = models.CharField(max_length=120, blank=True)
    is_active = models.BooleanField(default=True)
    immutable_fields = ("archive_id", "marker_id", "archive_marker_id")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            *_range_constraints("med_records_archive_lab_range"),
            models.CheckConstraint(
                condition=Q(marker__isnull=False, archive_marker__isnull=True)
                | Q(marker__isnull=True, archive_marker__isnull=False),
                name="med_records_archive_lab_range_one_marker",
            ),
        ]
        ordering = ("lab_name", "sysid")


class ArchiveLabPanel(OrganizationRecord):
    """A panel of the clinic's own catalog: ``markers`` are ordered marker references; with ``author`` it is personal."""

    archive = models.ForeignKey(Archive, on_delete=models.PROTECT, related_name="+")
    code = models.CharField(max_length=40)
    name = models.CharField(max_length=120)
    markers = models.JSONField(default=list)
    author = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    is_active = models.BooleanField(default=True)
    immutable_fields = ("archive_id", "code", "author_id")

    class Meta(OrganizationRecord.Meta):
        ordering = ("name", "code", "sysid")


class EntryTemplate(OrganizationRecord):
    """A template of encounter sections or of a document; with ``author`` it is personal to that person."""

    class Kind(models.TextChoices):
        ENCOUNTER = "encounter", gettext_lazy("Atendimento")
        DOCUMENT = "document", gettext_lazy("Documento")

    archive = models.ForeignKey(Archive, on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=120)
    specialty = models.CharField(max_length=80, blank=True)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    sections = models.JSONField(default=list, blank=True)
    document_kind = models.CharField(max_length=80, blank=True)
    body = models.TextField(blank=True)
    author = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    is_active = models.BooleanField(default=True)
    immutable_fields = ("archive_id", "kind", "author_id")

    class Meta(OrganizationRecord.Meta):
        ordering = ("name", "sysid")


class ClinicalDocument(SealableMixin, OrganizationRecord):
    """A simple clinical document (certificate, prescription, request): a draft until issued, then sealed.

    An issued document never changes; a correction is a new document that ``replaces`` it.
    """

    chart = models.ForeignKey(PatientChart, on_delete=models.PROTECT, related_name="+")
    patient = models.ForeignKey("med_patients.Patient", on_delete=models.PROTECT, related_name="+")
    code = models.CharField(max_length=20)
    kind = models.CharField(max_length=80)
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True)
    issued_at = models.DateTimeField(null=True, blank=True)
    author = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, related_name="+")
    author_name = models.CharField(max_length=200, blank=True)
    author_council = models.CharField(max_length=60, blank=True)
    encounter = models.ForeignKey(Encounter, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    replaces = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    # #198: the ``sysid`` (text) of the active allergies the text cited and the author confirmed on issuing,
    # written once with the issue; the seal digest covers it through the extra when there is one.
    allergy_confirmations = models.JSONField(default=list, blank=True)
    # The references are immutable from creation; the seal digest covers them through the extra.
    seal_fields = ("code", "kind", "title", "body", "issued_at", "author_name", "author_council")
    immutable_fields = ("chart_id", "patient_id", "author_id", "encounter_id", "replaces_id")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(fields=("organization", "code"), name="med_records_document_code"),
        ]
        indexes = [models.Index(fields=("chart", "created_at"), name="med_records_document_chart")]
        ordering = ("-created_at", "sysid")


class LabOrder(SealableMixin, OrganizationRecord):
    """A lab order of the chart (#187): a draft only its author changes, sealed when issued.

    Issuing writes the canonical text into an exam request ``ClinicalDocument`` (``document``),
    issued and sealed by the usual flow, and then seals the order with its items. The clinical
    indication is health data; the event carries only the codes and the seal.
    """

    class Status(models.TextChoices):
        DRAFT = "draft", gettext_lazy("Rascunho")
        ISSUED = "issued", gettext_lazy("Emitido")
        # #201: a draft its author gave up; it keeps its number and its items, out of the lists.
        DISCARDED = "discarded", gettext_lazy("Descartado")

    chart = models.ForeignKey(PatientChart, on_delete=models.PROTECT, related_name="+")
    patient = models.ForeignKey("med_patients.Patient", on_delete=models.PROTECT, related_name="+")
    code = models.CharField(max_length=20)
    requested_at = models.DateTimeField()
    author = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, related_name="+")
    clinical_indication = models.TextField(blank=True)
    encounter = models.ForeignKey(Encounter, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    document = models.ForeignKey(ClinicalDocument, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    # The references are immutable from creation; the seal digest covers them through ``lab_order_extra``.
    seal_fields = ("code", "requested_at", "clinical_indication", "status", "document")
    immutable_fields = ("chart_id", "patient_id", "author_id", "encounter_id")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(fields=("organization", "code"), name="med_records_lab_order_code"),
            models.CheckConstraint(
                condition=Q(status__in=("draft", "discarded"), document__isnull=True)
                | Q(status="issued", document__isnull=False),
                name="med_records_lab_order_document",
            ),
        ]
        indexes = [models.Index(fields=("chart", "requested_at"), name="med_records_lab_order_chart")]
        ordering = ("-requested_at", "sysid")


class LabOrderItem(OrganizationRecord):
    """One marker of a lab order, as a photograph of the catalog (#187); frozen with the order's seal.

    ``marker_ref`` is the opaque reference of the marker (``g:``/``a:``); code and name are what the
    order showed when the item was added. ``panel_code`` and ``panel_name`` say which panel brought it.
    """

    order = models.ForeignKey(LabOrder, on_delete=models.PROTECT, related_name="+")
    marker_ref = models.CharField(max_length=40)
    marker_code = models.CharField(max_length=40)
    marker_name = models.CharField(max_length=120)
    panel_code = models.CharField(max_length=40, blank=True)
    panel_name = models.CharField(max_length=120, blank=True)
    position = models.PositiveSmallIntegerField(default=0)
    seal_parent = "order"
    immutable_fields = ("order_id", "marker_ref", "marker_code", "marker_name", "panel_code", "panel_name", "position")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("order", "marker_ref"),
                condition=Q(deleted_at__isnull=True),
                name="med_records_one_marker_per_order",
                violation_error_code="unique",
            ),
        ]
        ordering = ("position", "sysid")


class LabResultSet(SealableMixin, OrganizationRecord):
    """The results of one collection of the chart (#188): a draft only its author changes, sealed when confirmed.

    ``sex``, ``age_months`` (on the collection day; empty without birth date) and ``pregnancy`` are
    photographs taken when the draft is created, so the range chosen for each result never depends
    on a later change of the registration. ``order`` is the issued lab order the results answer and
    ``attachment`` the chart attachment with the laboratory's report (the ``sysid`` of the core's
    attachment, checked by the service). A confirmed set never changes; a correction is a new set
    with ``supersedes``.
    """

    class Status(models.TextChoices):
        DRAFT = "draft", gettext_lazy("Rascunho")
        CONFIRMED = "confirmed", gettext_lazy("Confirmado")

    class Source(models.TextChoices):
        MANUAL = "manual", gettext_lazy("Lançamento manual")

    class Sex(models.TextChoices):
        FEMALE = "female", gettext_lazy("Feminino")
        MALE = "male", gettext_lazy("Masculino")
        INTERSEX = "intersex", gettext_lazy("Intersexo")
        UNKNOWN = "unknown", gettext_lazy("Não informado")

    class Pregnancy(models.TextChoices):
        NONE = "none", gettext_lazy("Fora da gestação")
        T1 = "t1", gettext_lazy("Gestação, 1º trimestre")
        T2 = "t2", gettext_lazy("Gestação, 2º trimestre")
        T3 = "t3", gettext_lazy("Gestação, 3º trimestre")

    chart = models.ForeignKey(PatientChart, on_delete=models.PROTECT, related_name="+")
    patient = models.ForeignKey("med_patients.Patient", on_delete=models.PROTECT, related_name="+")
    code = models.CharField(max_length=20)
    author = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, related_name="+")
    collected_on = models.DateField()
    lab_name = models.CharField(max_length=120, blank=True)
    order = models.ForeignKey(LabOrder, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    attachment = models.UUIDField(null=True, blank=True)
    sex = models.CharField(max_length=8, choices=Sex.choices)
    age_months = models.PositiveSmallIntegerField(null=True, blank=True)
    pregnancy = models.CharField(max_length=8, choices=Pregnancy.choices, default=Pregnancy.NONE)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.MANUAL)
    supersedes = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    confirmed_at = models.DateTimeField(null=True, blank=True)
    # The references are immutable from creation; the seal digest covers them through ``lab_results_extra``.
    seal_fields = (
        "code",
        "collected_on",
        "lab_name",
        "attachment",
        "sex",
        "age_months",
        "pregnancy",
        "status",
        "source",
        "confirmed_at",
    )
    immutable_fields = ("chart_id", "patient_id", "author_id", "order_id", "supersedes_id")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(fields=("organization", "code"), name="med_records_lab_results_code"),
            models.CheckConstraint(
                condition=Q(status="draft", confirmed_at__isnull=True)
                | Q(status="confirmed", confirmed_at__isnull=False),
                name="med_records_lab_results_confirmed",
            ),
            models.CheckConstraint(
                condition=Q(sex__in=("female", "male", "intersex", "unknown")), name="med_records_lab_results_sex"
            ),
            models.CheckConstraint(
                condition=Q(pregnancy__in=("none", "t1", "t2", "t3")) & (Q(pregnancy="none") | ~Q(sex="male")),
                name="med_records_lab_results_pregnancy",
            ),
            models.CheckConstraint(condition=Q(age_months__lte=1800), name="med_records_lab_results_age"),
        ]
        indexes = [models.Index(fields=("chart", "collected_on"), name="med_records_lab_results_chart")]
        ordering = ("-collected_on", "-created_at", "sysid")


class LabResult(OrganizationRecord):
    """One result of a set (#188), with the reference range photographed when it was entered.

    ``value`` is the decimal in canonical text (point, never a float), ``value_text`` the qualitative
    result or a note of the report. ``range_low``, ``range_high``, ``range_label`` and ``range_source``
    copy the range used (``range_ref`` says which one it was), so a new catalog version never changes
    a result; ``flag`` compares the value with that copy. Everything but the reference is health data.
    """

    class Flag(models.TextChoices):
        LOW = "low", gettext_lazy("Abaixo da faixa")
        NORMAL = "normal", gettext_lazy("Na faixa")
        HIGH = "high", gettext_lazy("Acima da faixa")
        UNKNOWN = "unknown", gettext_lazy("Sem comparação")

    result_set = models.ForeignKey(LabResultSet, on_delete=models.PROTECT, related_name="+")
    marker_ref = models.CharField(max_length=40)
    marker_code = models.CharField(max_length=40)
    marker_name = models.CharField(max_length=120)
    unit = models.CharField(max_length=20, blank=True)
    value = models.CharField(max_length=24, blank=True)
    value_text = models.CharField(max_length=200, blank=True)
    range_ref = models.CharField(max_length=40, blank=True)
    range_low = models.CharField(max_length=24, blank=True)
    range_high = models.CharField(max_length=24, blank=True)
    range_label = models.CharField(max_length=120, blank=True)
    range_source = models.CharField(max_length=200, blank=True)
    flag = models.CharField(max_length=8, choices=Flag.choices, default=Flag.UNKNOWN)
    position = models.PositiveSmallIntegerField(default=0)
    seal_parent = "result_set"
    immutable_fields = ("result_set_id", "marker_ref", "marker_code", "marker_name", "unit")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("result_set", "marker_ref"),
                condition=Q(deleted_at__isnull=True),
                name="med_records_one_result_per_marker",
                violation_error_code="unique",
            ),
            models.CheckConstraint(
                condition=Q(flag__in=("low", "normal", "high", "unknown")), name="med_records_lab_result_flag"
            ),
            models.CheckConstraint(condition=~Q(value="") | ~Q(value_text=""), name="med_records_lab_result_value"),
        ]
        ordering = ("position", "sysid")


class LabResultSeen(OrganizationRecord):
    """Who saw a confirmed result set, and when (#464): one mark per person, that never changes.

    Only of the person who ordered the exam, about themselves. A correction is a new set, so it
    comes back to "Exames novos" of who ordered it.
    """

    result_set = models.ForeignKey(LabResultSet, on_delete=models.PROTECT, related_name="+")
    person = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, related_name="+")
    seen_at = models.DateTimeField()
    immutable_fields = ("result_set_id", "person_id", "seen_at")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(fields=("result_set", "person"), name="med_records_one_seen_per_person"),
        ]
        ordering = ("-seen_at", "sysid")


class ArchiveReportTemplate(OrganizationRecord):
    """An exam report template of the clinic (#358), one row per version of a ``family``.

    Changing a template writes its next version and leaves the old one as it was: a report keeps the
    reference and the version it was drafted from. ``sections`` are ``{"name", "label", "text"}``
    (the default text), ``exam_codes`` TUSS codes and ``phrases`` the ready sentences. Only the
    newest version of a family is ``is_current``; deactivating it hides the family from the editor.
    """

    archive = models.ForeignKey(Archive, on_delete=models.PROTECT, related_name="+")
    family = models.UUIDField()
    version = models.PositiveSmallIntegerField(default=1)
    name = models.CharField(max_length=120)
    exam_codes = models.JSONField(default=list, blank=True)
    sections = models.JSONField(default=list)
    phrases = models.JSONField(default=list, blank=True)
    is_current = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    immutable_fields = ("archive_id", "family", "version", "name", "exam_codes", "sections", "phrases")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("organization", "family", "version"), name="med_records_report_template_version"
            ),
            models.UniqueConstraint(
                fields=("organization", "family"),
                condition=Q(is_current=True, deleted_at__isnull=True),
                name="med_records_report_template_current",
            ),
        ]
        ordering = ("name", "-version", "sysid")


class ExamReport(SealableMixin, OrganizationRecord):
    """The report of an exam (#359, ADR-009): a draft only its author changes, sealed when issued.

    ``template_ref`` is ``a:<sysid>`` of the clinic's template version or the code of an app's
    template, with its ``template_version`` and name photographed. ``sections`` are
    ``{"name", "label", "text"}``, ``data`` the structured values ``{"name", "label", "value"}``
    already written as the reading shows them, ``attachments`` the ``sysid`` (text) of images of the
    chart. A correction is a new report that ``replaces`` an issued one, with its ``reason`` (#361).
    """

    class Status(models.TextChoices):
        DRAFT = "draft", gettext_lazy("Rascunho")
        ISSUED = "issued", gettext_lazy("Emitido")
        DISCARDED = "discarded", gettext_lazy("Descartado")

    chart = models.ForeignKey(PatientChart, on_delete=models.PROTECT, related_name="+")
    patient = models.ForeignKey("med_patients.Patient", on_delete=models.PROTECT, related_name="+")
    code = models.CharField(max_length=20)
    author = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    template_ref = models.CharField(max_length=80)
    template_version = models.PositiveSmallIntegerField(default=1)
    template_name = models.CharField(max_length=120)
    exam_name = models.CharField(max_length=300, blank=True)
    exam_code = models.CharField(max_length=20, blank=True)
    sections = models.JSONField(default=list)
    data = models.JSONField(default=list, blank=True)
    attachments = models.JSONField(default=list, blank=True)
    order = models.ForeignKey(LabOrder, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    encounter = models.ForeignKey(Encounter, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    replaces = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    reason = models.CharField(max_length=500, blank=True)
    issued_at = models.DateTimeField(null=True, blank=True)
    author_name = models.CharField(max_length=200, blank=True)
    author_council = models.CharField(max_length=60, blank=True)
    # The references and the photograph of the template are immutable from creation; the seal digest covers
    # them, the sections, the values and the images through ``report_extra``.
    seal_fields = ("code", "status", "exam_name", "exam_code", "reason", "issued_at", "author_name", "author_council")
    immutable_fields = (
        "chart_id",
        "patient_id",
        "author_id",
        "order_id",
        "encounter_id",
        "replaces_id",
        "template_ref",
        "template_version",
        "template_name",
    )

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(fields=("organization", "code"), name="med_records_report_code"),
            models.CheckConstraint(
                condition=Q(status__in=("draft", "discarded"), issued_at__isnull=True)
                | Q(status="issued", issued_at__isnull=False),
                name="med_records_report_issued",
            ),
            # One live correction per issued report: a second one is refused (#361).
            models.UniqueConstraint(
                fields=("replaces",),
                condition=Q(replaces__isnull=False, status__in=("draft", "issued"), deleted_at__isnull=True),
                name="med_records_one_correction_per_report",
                violation_error_code="unique",
            ),
        ]
        indexes = [
            models.Index(fields=("chart", "created_at"), name="med_records_report_chart"),
            models.Index(fields=("order",), name="med_records_report_order"),
        ]
        ordering = ("-created_at", "sysid")


class AccessLog(OrganizationRecord):
    """One read of clinical content of a chart (the core audit covers writes only). Never changes."""

    class Action(models.TextChoices):
        VIEW_CHART = "view_chart", gettext_lazy("Leitura do prontuário")
        VIEW_ENCOUNTER = "view_encounter", gettext_lazy("Leitura de atendimento")
        VIEW_DOCUMENT = "view_document", gettext_lazy("Leitura de documento")
        PRINT_DOCUMENT = "print_document", gettext_lazy("Impressão de documento")
        DOWNLOAD_ATTACHMENT = "download_attachment", gettext_lazy("Download de anexo")
        EXPORT = "export", gettext_lazy("Exportação")
        # The lab order (#187): its indication and items are clinical content.
        VIEW_LAB_ORDER = "view_lab_order", gettext_lazy("Leitura de pedido de exames")
        PRINT_LAB_ORDER = "print_lab_order", gettext_lazy("Impressão de pedido de exames")
        # The lab results (#188): one set, or the history of a marker in the chart.
        VIEW_LAB_RESULTS = "view_lab_results", gettext_lazy("Leitura de resultados de exames")
        # The exam report (#359): its sections are clinical content.
        VIEW_REPORT = "view_report", gettext_lazy("Leitura de laudo")
        PRINT_REPORT = "print_report", gettext_lazy("Impressão de laudo")
        # Reads of another app's clinical content, by ``RecordsService.record_read`` (#183), with ``export``.
        READ = "read", gettext_lazy("Leitura")
        PRINT = "print", gettext_lazy("Impressão")

    class Origin(models.TextChoices):
        """Where the read came from, by the credential of the request (#61)."""

        WEB = "web", gettext_lazy("Sessão web")
        NATIVE_CLIENT = "native_client", gettext_lazy("Cliente nativo")
        API_TOKEN = "api_token", gettext_lazy("Token de API")
        OTHER = "other", gettext_lazy("Outra")
        PORTAL = "portal", gettext_lazy("Portal do paciente")

    chart = models.ForeignKey(PatientChart, on_delete=models.PROTECT, related_name="+")
    actor = models.ForeignKey("sk_accounts.User", on_delete=models.PROTECT, related_name="+")
    action = models.CharField(max_length=20, choices=Action.choices)
    target_table = models.CharField(max_length=60, blank=True)
    target_id = models.UUIDField(null=True, blank=True)
    at = models.DateTimeField()
    # Every read before #61 came from a web session: tokens were refused by every view of the app.
    origin = models.CharField(max_length=20, choices=Origin.choices, default=Origin.WEB)
    # The OIDC client of a native client read (2 to 64 characters, never a secret); empty otherwise.
    client_id = models.CharField(max_length=64, blank=True)
    # The app whose clinical content was read (#183): empty for the reads of the records app itself.
    target_app = models.CharField(max_length=60, blank=True)
    # The internal place the read came from in that app (``slot:med_patients.header_highlights``), never personal data.
    via = models.CharField(max_length=80, blank=True)
    immutable_fields = (
        "chart_id",
        "actor_id",
        "action",
        "target_table",
        "target_id",
        "at",
        "origin",
        "client_id",
        "target_app",
        "via",
        # A line of the trail is never deleted either, not even softly (#183): the guard refuses the tombstone.
        "deleted_at",
        "deleted_by",
    )

    class Meta(OrganizationRecord.Meta):
        indexes = [models.Index(fields=("chart", "at"), name="med_records_access_chart")]
        ordering = ("-at", "sysid")
