"""The kind of the encounter "Atender" starts, from the appointment's kind (#199; no database)."""

import pytest

from ...services import encounter_kind_for


@pytest.mark.parametrize(
    ("code", "name", "kind"),
    [
        ("consulta", "Consulta", "consultation"),
        ("retorno", "Retorno", "return"),
        ("ret", "Retorno de exames", "return"),
        ("avaliacao_nutricional", "Avaliação nutricional", "assessment"),
        ("nutri", "AVALIAÇÃO NUTRICIONAL", "assessment"),
        ("proc", "Procedimento estético", "procedure"),
        ("tele", "Teleconsulta", "consultation"),
        ("", "", "consultation"),
        ("consulta", "Consulta e retornoterapia", "consultation"),  # A whole word, never a part of one.
    ],
)
def test_the_kind_follows_a_word_of_the_appointment_kind(code, name, kind):
    assert encounter_kind_for(code, name) == kind
