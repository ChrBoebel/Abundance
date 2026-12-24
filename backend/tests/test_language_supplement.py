"""Check the Portuguese and Spanish supplement with invented abstracts only."""

import json
import sys

import pytest
from test_build_atlas import FILES, source, workspace  # noqa: F401
from test_german_supplement import FOREIGN, eintrag
from test_rag_corpus import index, prose

from abundance_research.adapters.local_corpus import (
    LocalCorpusEvidenceSource,
    is_released,
)
from scripts import build_atlas as atlas
from scripts import build_german_supplement as german
from scripts import build_language_supplement as extra
from scripts import build_rag_corpus as rag

PT, ES = extra.PORTUGUESE, extra.SPANISH
PT_TITLE = "Hortas escolares e alimentação de estudantes"
PT_TEXT = (
    "Este estudo avaliou o efeito de hortas escolares sobre a alimentação de estudantes do ensino "
    "fundamental. Participaram 214 crianças de oito escolas públicas, acompanhadas durante um ano letivo. "
    "Os dados foram coletados por meio de questionários e de entrevistas com professores e famílias. "
    "O consumo diário de hortaliças aumentou de 1,2 para 1,9 porções nas escolas com horta, enquanto nas "
    "demais não houve mudança significativa (p = 0,41). Em resumo, a horta favoreceu escolhas mais "
    "saudáveis, mas o efeito diminuiu após as férias. Conclui-se que a continuidade das atividades é "
    "decisiva e que novas pesquisas devem incluir escolas rurais."
)
ES_TITLE = "Huertos escolares y alimentación de estudiantes"
ES_TEXT = (
    "Este estudio evaluó el efecto de los huertos escolares sobre la alimentación de estudiantes de "
    "educación primaria. Participaron 214 niños de ocho escuelas públicas, a quienes se siguió durante un "
    "curso escolar. Los datos se obtuvieron mediante cuestionarios y entrevistas con docentes y familias. "
    "El consumo diario de verduras aumentó de 1,2 a 1,9 raciones en las escuelas con huerto, mientras que "
    "en las demás no hubo cambios significativos (p = 0,41). En resumen, el huerto favoreció elecciones más "
    "saludables, aunque el efecto disminuyó después de las vacaciones. Se concluye que la continuidad de "
    "las actividades es decisiva y que futuros trabajos deben incluir escuelas rurales."
)
# Structured and noun-heavy prose with ordinals, acronyms and a quoted foreign title.
PT_DENSE = (
    "Objetivo: descrever a prevalência de dor lombar em trabalhadores portuários. Métodos: estudo transversal "
    "com 380 participantes de três terminais fictícios, avaliados por questionário padronizado e exame físico. "
    "Resultados: a prevalência foi de 46,3% (IC95%: 41,2-51,4), maior entre estivadores e em turnos noturnos. "
    "Idade, tempo de serviço e levantamento de carga associaram-se ao desfecho na análise multivariada. O "
    "instrumento foi adaptado de “The back pain questionnaire for workers”, segundo Silva et al. (2011). "
    "Conclusão: programas de ergonomia são necessários, com prioridade para turnos noturnos e funções de carga."
)
ES_DENSE = (
    "Objetivo: describir la prevalencia de dolor lumbar en trabajadores portuarios. Métodos: estudio transversal "
    "con 380 participantes de tres terminales ficticias, evaluados mediante cuestionario estandarizado y examen "
    "físico. Resultados: la prevalencia fue de 46,3% (IC95%: 41,2-51,4), mayor entre estibadores y en turnos "
    "nocturnos. Edad, antigüedad y levantamiento de carga se asociaron con el desenlace en el análisis "
    "multivariado. El instrumento se adaptó de “The back pain questionnaire for workers”, según Silva et al. "
    "(2011). Conclusión: son necesarios programas de ergonomía, con prioridad para turnos nocturnos."
)


@pytest.mark.parametrize(
    ("title", "text", "rules"),
    [
        (PT_TITLE, PT_TEXT, PT),
        (ES_TITLE, ES_TEXT, ES),
        ("Dor lombar em trabalhadores portuários", PT_DENSE, PT),
        ("Dolor lumbar en trabajadores portuarios", ES_DENSE, ES),
        # These openings look like notices but are ordinary research titles.
        ("Resposta de estudantes à alimentação com hortas", PT_TEXT, PT),
        ("Respuesta a la alimentación en huertos escolares", ES_TEXT, ES),
        ("Corrección de la alimentación en escuelas", ES_TEXT, ES),
        ("Apresentação clínica e alimentação de estudantes", PT_TEXT, PT),
    ],
)
def test_natural_abstracts_pass_unchanged(title, text, rules):
    assert rag.clean(text, rules) == (text, set())
    assert rag.defect(title, text, rules) is None


CASES = [
    (lambda t: t[:300] + ".", "too_short"),
    (lambda t: t[:-1], "incomplete_ending"),
    (lambda t: t + " " + t, "repeated_sentence"),
    (lambda t: t + " " + FOREIGN, "mixed_language"),
    (lambda t: t + " Abstract: More text follows.", "second_language"),
    (lambda t: t + " Resumen: Sigue otro texto.", "second_language"),
    (lambda t: t.replace("significativ", "signific??tiv"), "corrupt_characters"),
    (lambda t: t.replace("ó", "Ã³").replace("ç", "Ã§"), "corrupt_characters"),
    (lambda t: t + " © 2024 Editorial Ejemplo.", "rights_notice"),
]


@pytest.mark.parametrize(("change", "reason"), CASES)
@pytest.mark.parametrize(
    ("title", "text", "rules"), [(PT_TITLE, PT_TEXT, PT), (ES_TITLE, ES_TEXT, ES)]
)
def test_shared_defects(title, text, rules, change, reason):
    assert rag.defect(title, change(text), rules) == reason


@pytest.mark.parametrize(
    ("rules", "ending", "reason"),
    [
        (PT, "Todos os direitos reservados.", "rights_notice"),
        (PT, "Os autores mantêm os direitos autorais.", "rights_notice"),
        (PT, "Este artigo está sob licença aberta.", "rights_notice"),
        (PT, "Este artigo foi retratado a pedido dos autores.", "retraction_notice"),
        (PT, "Recebido em: 3 de março de 2021.", "page_furniture"),
        (PT, "Leia mais", "truncated"),
        (PT, "O decreto foi publicado em 3 de março de 2021.", None),
        (PT, "A lei de direitos autorais também foi discutida.", None),
        (ES, "Todos los derechos reservados.", "rights_notice"),
        (ES, "Los autores conservan los derechos de autor.", "rights_notice"),
        (ES, "Esta obra está bajo una licencia abierta.", "rights_notice"),
        (ES, "Este artículo ha sido retractado por la revista.", "retraction_notice"),
        (ES, "Recibido: 03/05/2021.", "page_furniture"),
        (ES, "Cómo citar este artículo.", "page_furniture"),
        (ES, "El decreto fue publicado el 3 de mayo de 2021.", None),
        (ES, "También se discutió la ley de derechos de autor.", None),
    ],
)
def test_local_wording(rules, ending, reason):
    """Rights and dates are defects only where they describe the article itself."""
    title, text = (PT_TITLE, PT_TEXT) if rules is PT else (ES_TITLE, ES_TEXT)
    assert rag.defect(title, f"{text} {ending}", rules) == reason


def test_languages_are_told_apart():
    """The label alone is not trusted, and one foreign sentence is enough."""
    assert rag.defect(ES_TITLE, ES_TEXT, PT) == "not_portuguese"
    assert rag.defect(PT_TITLE, PT_TEXT, ES) == "not_spanish"
    assert rag.defect("A model of schools", prose("schools"), PT) == "not_portuguese"
    assert rag.defect("A model of schools", prose("schools"), ES) == "not_spanish"
    spanish, portuguese = ES_TEXT.split(". ")[3] + ".", PT_TEXT.split(". ")[3] + "."
    assert rag.defect(PT_TITLE, f"{PT_TEXT} {spanish}", PT) == "mixed_language"
    assert rag.defect(ES_TITLE, f"{ES_TEXT} {portuguese}", ES) == "mixed_language"
    galician = (
        "Este estudo analiza o efecto dos hortos escolares na alimentación dos nenos. Os resultados amosan "
        "que o consumo de verduras aumentou máis nas escolas con horto. Unha parte das familias participou "
        "tamén nas actividades do centro. "
    )
    for title, text, rules in ((PT_TITLE, PT_TEXT, PT), (ES_TITLE, ES_TEXT, ES)):
        assert rag.defect(title, galician + text, rules) == rules.mismatch
    names = " Dialoga-se com autores como De la Cruz, El Haddad e Las Casas."
    assert rag.defect(PT_TITLE, PT_TEXT + names, PT) is None
    plain = str.maketrans("áéíóúñ", "aeioun")
    assert rag.defect(ES_TITLE, ES_TEXT.translate(plain), ES) == "missing_accents"


@pytest.mark.parametrize(
    "title",
    [
        "Fe de erratas: huertos escolares", "Corrección al artículo Huertos escolares",
        "Artículo retractado: huertos", "Retractación: huertos escolares", "Reseña de un libro",
        "Carta al editor", "Respuesta al artículo sobre huertos", "Presentación",
        "Errata: hortas escolares", "Correção: hortas", "Retratação do artigo: hortas",
        "Artigo retratado: hortas", "Resenha de livro", "Carta ao editor", "Apresentação do dossiê",
    ],
)
def test_notices_are_not_articles(title):
    for text, rules in ((PT_TEXT, PT), (ES_TEXT, ES)):
        assert rag.defect(title, text, rules) == "title_notice"


def test_clean_removes_headings_and_keywords():
    raw = "Resumen <jats:p>Medimos la niebla.El lago quedó igual.</jats:p> Palabras clave: niebla, lago"
    text, repairs = rag.clean(raw, ES)
    assert text == "Medimos la niebla. El lago quedó igual."
    assert repairs == {"heading", "markup", "keywords", "sentence_spacing"}
    raw = "RESUMO: Medimos a neblina. Palavras-chave: neblina"
    assert rag.clean(raw, PT)[0] == "Medimos a neblina."
    assert rag.clean("Resumen de datos.", ES)[0] == "Resumen de datos."


def row(number, language, title, text, **changes):
    return source(
        number, "", language=language, title=title, abstract_inverted_index=index(text), **changes
    )


ROWS = (
    [*FILES[0], eintrag(30, "Brücken"), row(51, "es", ES_TITLE, ES_TEXT)],
    [
        *FILES[1],
        row(50, "pt", PT_TITLE, PT_TEXT),
        # A Spanish text with a Portuguese label, and one text under two IDs.
        row(52, "pt", ES_TITLE, ES_TEXT + " Es todo."),
        row(53, "es", "Dolor lumbar", ES_DENSE),
        row(54, "es", "Dolor lumbar en puertos", ES_DENSE),
    ],
    [
        # Same title and year as a German record of the base.
        row(55, "pt", "Ein Modell für Brücken", PT_DENSE + " O modelo foi testado."),
        row(56, "pt", PT_TITLE + " rurais", PT_TEXT + " " + FOREIGN),
        source(12, "harbours", publication_year=1999, type="review"),
    ],
)


def test_build_appends_to_the_unchanged_base(monkeypatch, request, tmp_path, capsys):
    """The combined file starts with the exact base, so its vectors stay valid."""
    monkeypatch.setattr("test_build_atlas.FILES", ROWS)
    data, cache, pins, _ = request.getfixturevalue("workspace")
    atlas.build_catalog(data, cache, pins)
    english, base = data / "rag/atlas.jsonl", data / "rag/atlas-en-de.jsonl"
    atlas.build_abstracts(data, cache, pins, data / "rag-atlas.json")
    german.build(data, cache, pins, english, data / "de.json", combined=base)
    before = {path: path.read_bytes() for path in data.rglob("*") if path.is_file()}

    options = ["--data-dir", data, "--cache-dir", cache, "--pins", pins]
    report, combined = tmp_path / "new.json", data / "rag/atlas-en-de-pt-es.jsonl"
    monkeypatch.setattr(sys, "argv", ["build", *map(str, options), "--dry-run"])
    german.main(extra.SUPPLEMENT, extra.__doc__)
    measured = json.loads(capsys.readouterr().out)
    assert {path for path in data.rglob("*") if path.is_file()} == before.keys()

    options += ["--report", report, "--combined", combined]
    monkeypatch.setattr(sys, "argv", ["build", *map(str, options)])
    german.main(extra.SUPPLEMENT, extra.__doc__)
    assert json.loads(report.read_bytes()) == measured
    output = (data / "rag/atlas-pt-es.jsonl").read_bytes()
    documents = [json.loads(line) for line in output.splitlines()]
    assert [item["id"] for item in documents] == ["W50", "W51"]
    assert [item["text"] for item in documents] == [PT_TEXT, ES_TEXT]
    assert {item["license"] for item in documents} == {"cc-by"}
    assert combined.read_bytes() == before[base] + output
    assert all(path.read_bytes() == content for path, content in before.items())

    assert measured["languages"] == {
        "pt": {"candidates": 4, "rejected": {"mixed_language": 1, "not_portuguese": 1}, "documents": 1},
        "es": {"candidates": 3, "rejected": {}, "documents": 1},
    }
    assert measured["duplicates_removed"] == {"in_base_corpus": 1, "shared_abstract": 2}
    funnel = measured["funnel"]
    assert (funnel["portuguese_label"], funnel["spanish_label"]) == (4, 3)
    # The shared gates count every row once, although two languages are selected.
    assert funnel["input"] == sum(map(len, ROWS))
    assert "escolares" not in report.read_text("utf-8")

    hits = LocalCorpusEvidenceSource(combined).retrieve("huertos escolares verduras")
    assert hits[0].document_id == "W51" and not any(map(is_released, hits))
