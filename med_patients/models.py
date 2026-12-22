"""Tables of the patients app (docs/spec.md, "Modelo de dados").

``PatientRegistry`` is the only container (an exposed ``SecuredRecord``); every other table is
derived from it (``TableSpec.access_parent``): reading a child needs ``read`` on the registry,
writing it needs ``update`` on the registry.

The rows that belong to a patient (guardians, coverages, consents) point to it with a hidden
reverse relation (``related_name="+"``): the core does not count them as live references, so
deleting a patient hides them with it (derived access) and restoring the patient brings them back.
Rows of other apps (appointments, charts, charges) keep protecting a live patient.
"""

from __future__ import annotations

from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy

from skeleton.common.models import OrganizationRecord, SecuredRecord


class PatientRegistry(SecuredRecord):
    """The patient registry of the clinic: whoever writes it writes its patients."""

    name = models.CharField(max_length=120)
    is_default = models.BooleanField(default=False)

    class Meta(SecuredRecord.Meta):
        constraints = SecuredRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("organization", "name"),
                condition=Q(deleted_at__isnull=True),
                name="med_patients_registry_live_name",
                violation_error_code="unique",
            ),
            models.UniqueConstraint(
                fields=("organization",),
                condition=Q(is_default=True, deleted_at__isnull=True),
                name="med_patients_one_default_registry",
                violation_error_code="unique",
            ),
        ]
        ordering = ("-is_default", "name", "sysid")

    def __str__(self) -> str:
        return self.name


class Patient(OrganizationRecord):
    """A patient of the organization: a record, never a user."""

    class Sex(models.TextChoices):
        FEMALE = "female", gettext_lazy("Feminino")
        MALE = "male", gettext_lazy("Masculino")
        INTERSEX = "intersex", gettext_lazy("Intersexo")
        UNKNOWN = "unknown", gettext_lazy("Não informado")

    class Status(models.TextChoices):
        ACTIVE = "active", gettext_lazy("Ativo")
        INACTIVE = "inactive", gettext_lazy("Inativo")
        DECEASED = "deceased", gettext_lazy("Falecido")

    class ContactPreference(models.TextChoices):
        PHONE = "phone", gettext_lazy("Telefone")
        WHATSAPP = "whatsapp", gettext_lazy("WhatsApp")
        EMAIL = "email", gettext_lazy("Email")
        NONE = "none", gettext_lazy("Nenhum")

    registry = models.ForeignKey(PatientRegistry, on_delete=models.PROTECT, related_name="patients")
    code = models.CharField(max_length=20)
    full_name = models.CharField(max_length=200)
    social_name = models.CharField(max_length=200, blank=True)
    search_name = models.CharField(max_length=420, blank=True)
    birth_date = models.DateField(null=True, blank=True)
    sex = models.CharField(max_length=12, choices=Sex.choices, default=Sex.UNKNOWN)
    cpf = models.CharField(max_length=11, blank=True)
    national_health_card = models.CharField(max_length=15, blank=True)
    identity_document = models.CharField(max_length=30, blank=True)
    mother_name = models.CharField(max_length=200, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    phone_secondary = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    contact_preference = models.CharField(
        max_length=12, choices=ContactPreference.choices, default=ContactPreference.PHONE
    )
    postal_code = models.CharField(max_length=8, blank=True)
    street = models.CharField(max_length=120, blank=True)
    number = models.CharField(max_length=20, blank=True)
    complement = models.CharField(max_length=60, blank=True)
    district = models.CharField(max_length=80, blank=True)
    city = models.CharField(max_length=80, blank=True)
    state = models.CharField(max_length=2, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ACTIVE)
    deceased_on = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    processing_restricted = models.BooleanField(default=False)
    anonymized_at = models.DateTimeField(null=True, blank=True)
    immutable_fields = ("registry_id", "code")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("organization", "code"), name="med_patients_patient_code", violation_error_code="unique"
            ),
            models.UniqueConstraint(
                fields=("organization", "cpf"),
                condition=Q(deleted_at__isnull=True) & ~Q(cpf=""),
                name="med_patients_patient_live_cpf",
                violation_error_code="unique",
            ),
            models.CheckConstraint(
                condition=Q(sex__in=("female", "male", "intersex", "unknown")), name="med_patients_patient_sex"
            ),
            models.CheckConstraint(
                condition=Q(status__in=("active", "inactive", "deceased")), name="med_patients_patient_status"
            ),
            models.CheckConstraint(
                condition=~Q(status="deceased") | Q(deceased_on__isnull=False),
                name="med_patients_patient_deceased_on",
            ),
            models.CheckConstraint(condition=Q(cpf__regex=r"^([0-9]{11})?$"), name="med_patients_patient_cpf"),
        ]
        indexes = [
            models.Index(fields=("organization", "search_name"), name="med_patients_patient_search"),
            models.Index(fields=("organization", "birth_date"), name="med_patients_patient_birth"),
            models.Index(fields=("organization", "phone"), name="med_patients_patient_phone"),
        ]
        ordering = ("search_name", "sysid")

    def __str__(self) -> str:
        return self.code

    @property
    def display_name(self) -> str:
        return self.social_name or self.full_name


class PatientGuardian(OrganizationRecord):
    """A guardian or contact person of a patient: legal representative, financial responsible."""

    class Relationship(models.TextChoices):
        MOTHER = "mother", gettext_lazy("Mãe")
        FATHER = "father", gettext_lazy("Pai")
        LEGAL_GUARDIAN = "legal_guardian", gettext_lazy("Responsável legal")
        SPOUSE = "spouse", gettext_lazy("Cônjuge")
        CHILD = "child", gettext_lazy("Filho ou filha")
        CAREGIVER = "caregiver", gettext_lazy("Cuidador")
        OTHER = "other", gettext_lazy("Outro")

    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=200)
    relationship = models.CharField(max_length=20, choices=Relationship.choices, default=Relationship.OTHER)
    cpf = models.CharField(max_length=11, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    is_legal_representative = models.BooleanField(default=False)
    is_financial_responsible = models.BooleanField(default=False)
    notes = models.TextField(blank=True)
    immutable_fields = ("patient_id",)

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.CheckConstraint(
                condition=Q(
                    relationship__in=("mother", "father", "legal_guardian", "spouse", "child", "caregiver", "other")
                ),
                name="med_patients_guardian_relationship",
            ),
            models.CheckConstraint(condition=Q(cpf__regex=r"^([0-9]{11})?$"), name="med_patients_guardian_cpf"),
        ]
        ordering = ("created_at", "sysid")


class PatientCoverage(OrganizationRecord):
    """A health plan card of a patient; at most one primary live coverage per patient."""

    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="+")
    insurer_name = models.CharField(max_length=120)
    insurer_code = models.CharField(max_length=6, blank=True)
    plan_name = models.CharField(max_length=120, blank=True)
    card_number = models.CharField(max_length=40)
    holder_name = models.CharField(max_length=200, blank=True)
    valid_until = models.DateField(null=True, blank=True)
    is_primary = models.BooleanField(default=False)
    immutable_fields = ("patient_id",)

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("patient",),
                condition=Q(is_primary=True, deleted_at__isnull=True),
                name="med_patients_one_primary_coverage",
                violation_error_code="unique",
            ),
            models.CheckConstraint(
                condition=Q(insurer_code__regex=r"^([0-9]{6})?$"), name="med_patients_coverage_insurer_code"
            ),
        ]
        ordering = ("-is_primary", "insurer_name", "sysid")


class Consent(OrganizationRecord):
    """A consent of a patient for one purpose; revoking keeps the row, granting again adds another."""

    class Status(models.TextChoices):
        GRANTED = "granted", gettext_lazy("Concedido")
        REVOKED = "revoked", gettext_lazy("Revogado")

    class CollectedVia(models.TextChoices):
        IN_PERSON = "in_person", gettext_lazy("Presencial")
        PAPER = "paper", gettext_lazy("Termo em papel")
        DIGITAL = "digital", gettext_lazy("Digital")
        VERBAL = "verbal", gettext_lazy("Verbal")
        # By the patient, through the link of a message (#300): only ``*_consent_by_patient`` writes it.
        LINK = "link", gettext_lazy("Pelo paciente, por link")
        # By the person who acts for the patient, in the portal (#419): only ``grant_consent_in_portal`` writes it.
        PORTAL = "portal", gettext_lazy("Pelo paciente, no portal")

    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="+")
    purpose = models.CharField(max_length=80)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.GRANTED)
    granted_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    collected_via = models.CharField(max_length=12, choices=CollectedVia.choices, default=CollectedVia.IN_PERSON)
    term_version = models.CharField(max_length=40, blank=True)
    evidence_note = models.TextField(blank=True)
    immutable_fields = ("patient_id", "purpose", "granted_at")

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.UniqueConstraint(
                fields=("patient", "purpose"),
                condition=Q(status="granted", deleted_at__isnull=True),
                name="med_patients_one_granted_consent",
                violation_error_code="unique",
            ),
            models.CheckConstraint(condition=Q(status__in=("granted", "revoked")), name="med_patients_consent_status"),
            models.CheckConstraint(
                condition=Q(status="granted", revoked_at__isnull=True) | Q(status="revoked", revoked_at__isnull=False),
                name="med_patients_consent_revoked_at",
            ),
        ]
        ordering = ("-granted_at", "sysid")


class ImportBatch(OrganizationRecord):
    """A CSV import of patients into a registry: uploaded, mapped and validated, then applied by jobs.

    ``content`` holds the decoded file while the jobs need it and is emptied when the batch ends;
    ``report`` keeps, of each row left out, its number, the error code and the name the file gives the
    person (#463; the rows of the batches before it have no name), taken out after 30 days (``jobs.py``).
    """

    class Status(models.TextChoices):
        UPLOADED = "uploaded", gettext_lazy("Enviado")
        VALIDATING = "validating", gettext_lazy("Validando")
        VALIDATED = "validated", gettext_lazy("Validado")
        IMPORTING = "importing", gettext_lazy("Importando")
        COMPLETED = "completed", gettext_lazy("Concluído")
        FAILED = "failed", gettext_lazy("Falhou")

    registry = models.ForeignKey(PatientRegistry, on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.UPLOADED)
    filename = models.CharField(max_length=200)
    encoding = models.CharField(max_length=12)
    delimiter = models.CharField(max_length=1)
    columns = models.JSONField(default=list, blank=True)
    mapping = models.JSONField(default=dict, blank=True)
    content = models.TextField(blank=True)
    total_rows = models.PositiveIntegerField(default=0)
    valid_rows = models.PositiveIntegerField(default=0)
    applied_rows = models.PositiveIntegerField(default=0)
    created_rows = models.PositiveIntegerField(default=0)
    skipped_rows = models.PositiveIntegerField(default=0)
    error_rows = models.PositiveIntegerField(default=0)
    report = models.JSONField(default=list, blank=True)
    error_code = models.CharField(max_length=40, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    immutable_fields = ("registry_id",)

    class Meta(OrganizationRecord.Meta):
        constraints = OrganizationRecord.Meta.constraints + [
            models.CheckConstraint(
                condition=Q(status__in=("uploaded", "validating", "validated", "importing", "completed", "failed")),
                name="med_patients_import_status",
            ),
        ]
        ordering = ("-created_at", "sysid")
