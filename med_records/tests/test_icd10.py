"""The global ICD-10 table: loaded by the operator's command, searched by everyone with the app active."""

import pytest
from django.core.management import CommandError, call_command

from skeleton.service_api import InvalidInput

from ..models import Icd10Code
from ..service_api import RecordsService
from .helpers import prepare

SAMPLE = """code;description
J45;Asma
J45.0;Asma predominantemente alérgica
J45.1;Asma não-alérgica
I10;Hipertensão essencial (primária)
E11;Diabetes mellitus não-insulino-dependente
E11.9;Diabetes mellitus não-insulino-dependente - sem complicações
A00;Cólera
A00.0;Cólera devida a Vibrio cholerae 01, biótipo cholerae
A01;Febres tifóide e paratifóide
A01.0;Febre tifóide
B20;Doença pelo HIV resultando em doenças infecciosas e parasitárias
C50;Neoplasia maligna da mama
F32;Episódios depressivos
F32.9;Episódio depressivo não especificado
G43;Enxaqueca
K29;Gastrite e duodenite
M54.5;Dor lombar baixa
N39.0;Infecção do trato urinário de localização não especificada
R51;Cefaléia
Z00.0;Exame médico geral
A27;Leptospirose
A27.0;Leptospirose icterohemorrágica
A27.9;Leptospirose não especificada
"""


@pytest.fixture
def sample(tmp_path):
    path = tmp_path / "cid10.csv"
    path.write_text(SAMPLE, encoding="utf-8")
    return path


def test_load_is_idempotent_and_validated(skeleton_db, sample, tmp_path, capsys):
    call_command("load_icd10", str(sample))
    assert Icd10Code.objects.count() == 0
    call_command("load_icd10", str(sample), "--confirm")
    assert Icd10Code.objects.count() == 23 and "23 created" in capsys.readouterr().out
    call_command("load_icd10", str(sample), "--confirm")
    assert "0 created, 0 updated" in capsys.readouterr().out
    assert Icd10Code.objects.get(code="J45").is_category and not Icd10Code.objects.get(code="J45.0").is_category
    broken = tmp_path / "broken.csv"
    broken.write_text("X99;Outro\nJ4;Errado\n", encoding="utf-8")
    with pytest.raises(CommandError, match="Line 2"):
        call_command("load_icd10", str(broken), "--confirm")
    assert not Icd10Code.objects.filter(code="X99").exists()


def test_search_by_code_and_words(clinic, sample):
    ready = prepare(clinic)
    call_command("load_icd10", str(sample), "--confirm")
    for side, organization in ((ready.a, ready.org_a), (ready.b, ready.org_b)):
        with ready.as_user(side.reception, organization) as actor:
            assert [item.code for item in RecordsService().search_icd10(actor=actor, query="J45")] == [
                "J45",
                "J45.0",
                "J45.1",
            ]
            assert {
                item.code for item in RecordsService().search_icd10(actor=actor, query="asma predominantemente")
            } == {"J45.0"}
            assert RecordsService().search_icd10(actor=actor, query="cefaleia")[0].code == "R51"
    with ready.as_user(ready.a.doctor) as doctor:
        for query, limit in (("", 20), ("asma", 0), ("asma", 51)):
            with pytest.raises(InvalidInput):
                RecordsService().search_icd10(actor=doctor, query=query, limit=limit)


def test_search_by_parts_of_words_stems_and_rank(clinic, sample):
    """Full-text with the word as a prefix and Portuguese stems, plus parts of words anywhere."""
    ready = prepare(clinic)
    call_command("load_icd10", str(sample), "--confirm")

    def codes(query, limit=20):
        return [item.code for item in RecordsService().search_icd10(actor=actor, query=query, limit=limit)]

    with ready.as_user(ready.a.doctor) as actor:
        assert codes("lepto") == ["A27", "A27.0", "A27.9"]
        assert codes("LEPTO") == codes("lepto") == codes("Lépto")
        assert codes("spirose") == ["A27", "A27.0", "A27.9"]
        assert codes("lepto icterohem") == ["A27.0"]
        assert codes("leptospirose não") == ["A27.9"]
        assert codes("diabetico") == ["E11", "E11.9"]
        assert codes("cefaléia") == codes("cefaleia") == ["R51"]
        assert codes("infec urin") == ["N39.0"]
        # The shortest description of the best matches comes first.
        assert codes("asma")[0] == "J45"
        assert codes("depressivo") == ["F32", "F32.9"]
        assert codes("lepto", limit=1) == ["A27"]
        # Operators of the full-text syntax are only text, never a query.
        assert codes("lepto & !asma | (x:*)") == []
        assert codes("asma)") == codes("asma")
        assert codes("zzzz") == []
        assert codes("!!!") == []


def test_search_uses_the_full_text_index(clinic, sample):
    """The vector of the query is the expression of the index of migration 0031, so the index is used."""
    from django.db import connection, transaction

    from ..services import search_icd10_codes

    prepare(clinic)
    call_command("load_icd10", str(sample), "--confirm")
    executed = []

    def record(execute, sql, params, many, context):
        executed.append((sql, params))
        return execute(sql, params, many, context)

    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET LOCAL enable_seqscan = off")
        with connection.execute_wrapper(record):
            assert [row.code for row in search_icd10_codes("lepto", 5)] == ["A27", "A27.0", "A27.9"]
        sql, params = executed[-1]
        cursor.execute("EXPLAIN " + sql, params)
        plan = " ".join(row[0] for row in cursor.fetchall())
    assert "med_records_icd10code_sk_search" in plan
