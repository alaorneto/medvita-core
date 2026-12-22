"""Forms of the patients pages: format only. The rules live in PatientService."""

from __future__ import annotations

from django import forms
from django.utils.translation import gettext_lazy as _

from skeleton.web.markdown_widget import MarkdownTextarea

from .models import Consent, Patient, PatientGuardian
from .validators import STATES

# The formatting of an administrative note (#375): emphasis and lists, nothing else. The pages that show the
# note render it with the same list (`|markdown:"emphasis,lists"`, `NOTE_MARKDOWN`).
NOTE_FEATURES = ("emphasis", "lists")
NOTE_MARKDOWN = ",".join(NOTE_FEATURES)


def note_text(rows: int) -> MarkdownTextarea:
    """The widget of a long administrative note (#375): a textarea the core's Markdown editor enhances."""
    return MarkdownTextarea(attrs={"rows": rows}, features=NOTE_FEATURES)


def _date_input() -> forms.DateInput:
    return forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


# Personal data never goes to the browser's form history: the reception computer is shared (#120).
NUMERIC = {"inputmode": "numeric", "autocomplete": "off", "spellcheck": "false"}
PHONE = {"type": "tel", "inputmode": "tel", "autocomplete": "off"}
EMAIL = {"autocomplete": "off", "spellcheck": "false", "placeholder": "nome@exemplo.com.br"}
# The optional masks of med_patients.js (#134): they only format while typing; the server normalizes and validates.
# The placeholder is an example of the format, never the label (#159).
CPF_MASK = {**NUMERIC, "data-mask": "cpf", "placeholder": "000.000.000-00"}
CNS_MASK = {**NUMERIC, "data-mask": "cns", "placeholder": "000 0000 0000 0000"}
CEP_MASK = {**NUMERIC, "data-mask": "cep", "placeholder": "00000-000"}
PHONE_MASK = {**PHONE, "data-mask": "phone", "placeholder": "(00) 00000-0000"}
DIGITS_HELP = _("Só números; a pontuação entra sozinha.")


class Radios(forms.RadioSelect):
    """Radios whose field has an id to link to: the one of the first radio (the error summary uses it, #161)."""

    def id_for_label(self, id_, index=None):
        return super().id_for_label(id_, "0" if index is None else index)


class Boxes(forms.CheckboxSelectMultiple):
    """Checkboxes whose field has an id to link to: the one of the first box (the error summary uses it, #161)."""

    def id_for_label(self, id_, index=None):
        return super().id_for_label(id_, "0" if index is None else index)


def _not_after_today(form: forms.Form, *names: str) -> None:
    """A date that cannot be in the future: the browser offers nothing after today."""
    from django.utils import timezone

    for name in names:
        form.fields[name].widget.attrs["max"] = timezone.localdate().isoformat()


def keep_private(form: forms.Form, **attrs: dict[str, str]) -> None:
    """Every field of a personal-data form without browser history; the named ones get their keyboard."""
    for name, field in form.fields.items():
        field.widget.attrs.setdefault("autocomplete", "off")
        field.widget.attrs.update(attrs.get(name, {}))


class PatientForm(forms.Form):
    full_name = forms.CharField(label=_("Nome completo"), max_length=200)
    social_name = forms.CharField(label=_("Nome social"), max_length=200, required=False)
    birth_date = forms.DateField(label=_("Data de nascimento"), required=False, widget=_date_input())
    sex = forms.ChoiceField(label=_("Sexo"), choices=Patient.Sex.choices, initial=Patient.Sex.UNKNOWN, widget=Radios)
    cpf = forms.CharField(label=_("CPF"), max_length=14, required=False, help_text=DIGITS_HELP)
    national_health_card = forms.CharField(
        label=_("Cartão Nacional de Saúde"),
        max_length=18,
        required=False,
        help_text=_("15 dígitos, no verso do cartão do SUS."),
    )
    identity_document = forms.CharField(label=_("Documento de identidade"), max_length=30, required=False)
    mother_name = forms.CharField(label=_("Nome da mãe"), max_length=200, required=False)
    phone = forms.CharField(label=_("Telefone"), max_length=20, required=False, help_text=DIGITS_HELP)
    phone_secondary = forms.CharField(label=_("Outro telefone"), max_length=20, required=False)
    email = forms.EmailField(
        label=_("E-mail"), required=False, error_messages={"invalid": _("Informe um e-mail como nome@exemplo.com.br.")}
    )
    contact_preference = forms.ChoiceField(
        label=_("Preferência de contato"), choices=Patient.ContactPreference.choices, initial="phone", widget=Radios
    )
    postal_code = forms.CharField(label=_("CEP"), max_length=9, required=False, help_text=DIGITS_HELP)
    street = forms.CharField(label=_("Logradouro"), max_length=120, required=False)
    number = forms.CharField(label=_("Número"), max_length=20, required=False)
    complement = forms.CharField(label=_("Complemento"), max_length=60, required=False)
    district = forms.CharField(label=_("Bairro"), max_length=80, required=False)
    city = forms.CharField(label=_("Cidade"), max_length=80, required=False)
    state = forms.ChoiceField(
        label=_("UF"), choices=[("", "—"), *((code, code) for code in sorted(STATES))], required=False
    )
    notes = forms.CharField(
        label=_("Observações administrativas"),
        required=False,
        widget=note_text(3),
        help_text=_("Nunca registre aqui informação clínica: ela pertence ao prontuário."),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        keep_private(
            self,
            cpf=CPF_MASK,
            national_health_card=CNS_MASK,
            postal_code=CEP_MASK,
            phone=PHONE_MASK,
            phone_secondary=PHONE_MASK,
            email=EMAIL,
        )
        _not_after_today(self, "birth_date")

    # The fieldsets of the page (#134) on the core's 12-column grid (#162): every field in one of them,
    # each row adding up to 12. The reading of the registration uses the same sections. The contact comes
    # first (#461): the phone is what the reception looks for and changes most.
    sections = (
        (_("Contato"), (("phone", 4), ("email", 8), ("phone_secondary", 4), ("contact_preference", 8))),
        (
            _("Identificação"),
            (
                ("full_name", 6),
                ("social_name", 6),
                ("birth_date", 3),
                ("sex", 9),
                ("cpf", 4),
                ("national_health_card", 4),
                ("identity_document", 4),
                ("mother_name", 12),
            ),
        ),
        (
            _("Endereço"),
            (
                ("postal_code", 3),
                ("city", 7),
                ("state", 2),
                ("street", 10),
                ("number", 2),
                ("complement", 5),
                ("district", 7),
            ),
        ),
        (_("Observações"), (("notes", 12),)),
    )


class NewPatientForm(PatientForm):
    """The registration of a new patient (#461): the three data that book an appointment, the rest folded.

    The same fields as ``PatientForm``; the first section is in sight and each of the others opens on demand,
    already open when it came back with something typed or refused in it.
    """

    sections = (
        (_("O essencial"), (("full_name", 12), ("phone", 6), ("birth_date", 6))),
        (
            _("Documentos e identificação"),
            (
                ("cpf", 4),
                ("national_health_card", 4),
                ("identity_document", 4),
                ("social_name", 6),
                ("mother_name", 6),
                ("sex", 12),
            ),
        ),
        (
            _("Outros contatos e endereço"),
            (
                ("email", 8),
                ("phone_secondary", 4),
                ("contact_preference", 12),
                ("postal_code", 3),
                ("city", 7),
                ("state", 2),
                ("street", 10),
                ("number", 2),
                ("complement", 5),
                ("district", 7),
            ),
        ),
        (_("Observações da recepção"), (("notes", 12),)),
    )
    # What each folded section holds, below its title.
    hints = (
        _("CPF, Cartão do SUS, identidade, nome social, nome da mãe e sexo"),
        _("E-mail, segundo telefone, preferência de contato e endereço"),
        _("Nunca escreva informação clínica aqui"),
    )

    def folded(self) -> list[dict[str, object]]:
        """The sections after the first: the group of the core's layout, its hint and whether it comes open."""
        from skeleton.web.form_layout import form_layout

        groups = form_layout(self)[1:]
        return [
            {
                "group": group,
                "hint": hint,
                "open": any(item["bound"].errors or self._typed(item["bound"]) for item in group["fields"]),
            }
            for group, hint in zip(groups, self.hints, strict=True)
        ]

    def _typed(self, bound: forms.BoundField) -> bool:
        """Whether the person filled the field: it was sent with something other than what the page offers."""
        return self.is_bound and str(bound.value() or "").strip() != str(bound.field.initial or "")


class StatusForm(forms.Form):
    status = forms.ChoiceField(label=_("Situação"), choices=Patient.Status.choices, widget=Radios)
    deceased_on = forms.DateField(label=_("Data do óbito"), required=False, widget=_date_input())

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _not_after_today(self, "deceased_on")


class GuardianForm(forms.Form):
    name = forms.CharField(label=_("Nome"), max_length=200)
    relationship = forms.ChoiceField(label=_("Relação"), choices=PatientGuardian.Relationship.choices)
    cpf = forms.CharField(label=_("CPF"), max_length=14, required=False, help_text=DIGITS_HELP)
    phone = forms.CharField(label=_("Telefone"), max_length=20, required=False, help_text=DIGITS_HELP)
    email = forms.EmailField(
        label=_("E-mail"), required=False, error_messages={"invalid": _("Informe um e-mail como nome@exemplo.com.br.")}
    )
    is_legal_representative = forms.BooleanField(label=_("Representante legal"), required=False)
    is_financial_responsible = forms.BooleanField(label=_("Responsável financeiro"), required=False)
    notes = forms.CharField(label=_("Observações"), required=False, widget=note_text(2))

    # The roles sit with the relationship, not between the e-mail and the notes (#162).
    sections = (
        (_("Identificação"), (("name", 8), ("cpf", 4))),
        (
            _("Vínculo"),
            (("relationship", 4), ("is_legal_representative", 4), ("is_financial_responsible", 4)),
        ),
        (_("Contato"), (("phone", 4), ("email", 8))),
        (_("Observações"), (("notes", 12),)),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        keep_private(self, cpf=CPF_MASK, phone=PHONE_MASK, email=EMAIL)


class CoverageForm(forms.Form):
    insurer_name = forms.CharField(label=_("Operadora"), max_length=120)
    # The service keeps the digits: "123.456" is 6 digits, so the typed text may be longer (#159).
    insurer_code = forms.CharField(
        label=_("Registro ANS"),
        max_length=10,
        required=False,
        help_text=_("Os 6 dígitos do registro da operadora, na carteirinha."),
    )
    plan_name = forms.CharField(label=_("Plano"), max_length=120, required=False)
    card_number = forms.CharField(label=_("Número da carteirinha"), max_length=40)
    holder_name = forms.CharField(label=_("Titular"), max_length=200, required=False)
    valid_until = forms.DateField(label=_("Validade"), required=False, widget=_date_input())
    is_primary = forms.BooleanField(label=_("Convênio principal"), required=False)

    sections = (
        (
            _("Convênio"),
            (
                ("insurer_name", 9),
                ("insurer_code", 3),
                ("plan_name", 9),
                ("valid_until", 3),
                ("card_number", 5),
                ("holder_name", 7),
                ("is_primary", 12),
            ),
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        keep_private(self, insurer_code={**NUMERIC, "placeholder": "000000"}, card_number={"spellcheck": "false"})


class ConsentForm(forms.Form):
    purpose = forms.ChoiceField(label=_("Finalidade"))
    # No option checked: how the consent was collected is a fact to tell, never a default (#161).
    collected_via = forms.ChoiceField(
        label=_("Forma de coleta"),
        # "Pelo paciente, por link" is only the patient's own (#300): the staff never records it.
        choices=[choice for choice in Consent.CollectedVia.choices if choice[0] != Consent.CollectedVia.LINK],
        widget=Radios,
        error_messages={"required": _("Escolha a forma de coleta.")},
    )
    term_version = forms.CharField(label=_("Versão do termo"), max_length=40, required=False)
    evidence_note = forms.CharField(label=_("Observação da coleta"), required=False, widget=note_text(2))

    sections = (
        (
            _("Consentimento"),
            (("purpose", 8), ("term_version", 4), ("collected_via", 12), ("evidence_note", 12)),
        ),
    )

    def __init__(self, *args, purposes=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["purpose"].choices = [(purpose.code, purpose.label) for purpose in purposes]


class TermForm(forms.Form):
    term = forms.FileField(
        label=_("Termo digitalizado (PDF, JPEG ou PNG)"),
        widget=forms.ClearableFileInput(attrs={"accept": "application/pdf,image/jpeg,image/png"}),
        error_messages={"required": _("Escolha o arquivo do termo.")},
    )


class SetupForm(forms.Form):
    name = forms.CharField(label=_("Nome do cadastro"), max_length=120, initial=_("Pacientes da clínica"))
    writer_groups = forms.MultipleChoiceField(
        label=_("Grupos que cadastram e alteram pacientes"), required=False, widget=Boxes
    )
    reader_groups = forms.MultipleChoiceField(label=_("Grupos que só consultam"), required=False, widget=Boxes)

    # The groups of the suite's access profiles each field comes with, checked (#181).
    profile_defaults = {
        "writer_groups": ("med_patients.reception", "med_patients.health_professional", "med_patients.physician"),
        "reader_groups": ("med_finance.finance", "med_patients.clinic_admin"),
    }

    def __init__(self, *args, groups=(), **kwargs):
        super().__init__(*args, **kwargs)
        choices = [(str(group.sysid), group.name) for group in groups]
        self.fields["writer_groups"].choices = choices
        self.fields["reader_groups"].choices = choices


# The keys of the service that name a field of a form by another name (#158).
SERVICE_KEYS = {"writer_group_ids": "writer_groups", "reader_group_ids": "reader_groups"}


def apply_service_errors(form: forms.Form, error, aliases: dict[str, str] | None = None) -> None:
    """Put the field errors of an InvalidInput on the form (unknown fields go to the top)."""
    names = {**SERVICE_KEYS, **(aliases or {})}
    for field, texts in error.errors.items():
        field = names.get(field, field)
        target = field if field in form.fields else None
        for text in texts:
            form.add_error(target, text)


class ImportUploadForm(forms.Form):
    file = forms.FileField(
        label=_("Arquivo CSV"),
        help_text=_("UTF-8 ou Windows-1252, separado por vírgula ou ponto e vírgula. Até 10 MB e 20.000 linhas."),
        widget=forms.ClearableFileInput(attrs={"accept": ".csv,text/csv"}),
    )


class ImportMappingForm(forms.Form):
    """One select per column of the file: which patient field it feeds (or none)."""

    def __init__(self, *args, columns=(), mapping=None, fields=(), **kwargs):
        super().__init__(*args, **kwargs)
        choices = [("", _("Não importar")), *fields]
        mapping = mapping or {}
        self.columns = list(columns)
        for index, column in enumerate(self.columns):
            self.fields[f"column_{index}"] = forms.ChoiceField(
                label=column, choices=choices, required=False, initial=mapping.get(column, "")
            )

    def clean(self):
        """What the service refuses, told on the column (#158): a field fed twice, and the full name not fed."""
        data = super().clean()
        chosen: dict[str, list[str]] = {}
        for index in range(len(self.columns)):
            if data.get(f"column_{index}"):
                chosen.setdefault(data[f"column_{index}"], []).append(f"column_{index}")
        for names in chosen.values():
            for name in names[1:]:
                self.add_error(name, _("Este campo já recebe outra coluna. Escolha um campo só para cada coluna."))
        if self.columns and "full_name" not in chosen:
            self.add_error("column_0", _("Escolha a coluna do nome completo."))
        return data

    def mapping(self):
        return tuple(
            (column, self.cleaned_data.get(f"column_{index}") or "")
            for index, column in enumerate(self.columns)
            if self.cleaned_data.get(f"column_{index}")
        )
