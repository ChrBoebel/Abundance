"""Build an optional Portuguese and Spanish abstract corpus from the pinned atlas files."""

import re
from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING or __package__:
    from scripts import build_german_supplement as supplement
    from scripts import build_rag_corpus as rag
else:
    import build_german_supplement as supplement
    import build_rag_corpus as rag

# Both languages share many function words. These sets tell them apart. Spanish "o",
# "no", "nos", "dos" and "e" also occur in Portuguese and therefore prove neither.
COMMON = frozenset(
    "de a que se para por como entre sobre no este esta ser sem sin".split()
)
PORTUGUESE_WORDS = frozenset(
    "o os as um uma em na nas do da das ao aos à às pelo pela pelos pelas com não são é foi"
    " foram ou mais seu sua seus suas também isso esse essa num numa quando já há muito".split()
)
SPANISH_WORDS = frozenset(
    "el la los las un una en del al con y es son fue fueron su sus más también lo le"
    " pero según hasta desde muy ha han sido cuando ya hay ante cual".split()
)
# "a", "as" and "for" are also Portuguese or Spanish words.
ENGLISH_WORDS = rag.STOPWORDS - {"a", "as", "for"}
# Galician is close enough to pass sentence by sentence. Neither language has these words.
GALICIAN_WORDS = frozenset("unha unhas coa coas máis dunha nunha tamén aínda".split())
# Frequent words of Catalan, French and Italian, which labels confuse.
OTHER_WORDS = frozenset(
    "els amb dels aquest aquesta és per als le des et du dans est pour aux"
    " il gli della di che nel sono delle dei".split()
)
LETTER, CAPITAL = "a-záéíóúâêôãõàçñü", "A-ZÁÉÍÓÚÂÊÔÃÕÀÇÑ"
DATE = (
    r"(?:\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{1,2}(?: de)? "
    r"(?:ene|jan|feb|fev|mar|abr|may|mai|jun|jul|ago|sep|set|oct|out|nov|dic|dez)[a-zç]*(?: del?)? \d{4})"
)
EXTRA = {
    # Broken UTF-8, question marks inside a word and detached accents.
    "corrupt_characters": (
        rf"Ã[‡ƒ‰Š“”•–—š‚„€]|[{LETTER}][?¿]+[{LETTER}]|[˜¸ˆ¨ı]|´[aeioun]"
    ),
    "retraction_notice": (
        r"\best[ea] (?:art[ií]culo|artigo|trabajo|trabalho) (?:ha sido|fue|foi|está)"
        r" (?:retractado|retirado|retratado|despublicado)"
    ),
    "rights_notice": (
        r"todos (?:los derechos|os direitos) reservados|\blicenciad[oa] (?:bajo|sob)\b"
        r"|\best[ea] (?:obra|art[ií]culo|artigo) (?:está|se distribuye|é distribuíd[oa]) (?:bajo|sob)\b"
        r"|\b(?:derechos de autor|direitos autorais|derechos reservados|direitos reservados):? (?:\(c\) )?\d{4}"
        r"|\baut(?:ores|or|oras|ora) (?:conservan?|mantienen?|retienen?|mant[êé]m|ret[êé]m|det[êé]m|ceden?|cedem)"
        r" (?:(?:los|os|sus|seus) )?(?:derechos|direitos)\b"
    ),
    "truncated": r"\b(?:leer más|ver más|ler mais|leia mais|ver mais)\]?\W*$",
    "page_furniture": (
        r"\bc[óo]mo citar(?:\s*:| este\b| o artigo\b)|\bcitar como\b"
        r"|\b(?:resumen no disponible|resumo não disponível|sin resumen|sem resumo)\b"
        rf"|\b(?:recibido|aceptado|recebido|aceito)(?: el| em)?:? {DATE}"
        # A law can be published on a date, so these words need a colon.
        rf"|\b(?:publicado|aprobado|aprovado|revisado|submetido|enviado)(?: el| em)?: {DATE}"
    ),
}
# "En resumen" and "em resumo" are ordinary phrases, a colon marks a heading.
SECOND_LANGUAGE = re.compile(
    r"\b(?:abstract|summary|résumé|riassunto|zusammenfassung)\b|\b(?:resumen|resumo)\s*:",
    re.I,
)
NOTICE = re.compile(
    rag.NOTICE.pattern + r"|^\W*(?:fe de (?:erratas|errores)|errata\b"
    # "Corrección de" and "Retracción" also open clinical titles.
    r"|(?:correcci[óo]n|corre[çc][ãa]o)(?: d?al?| [àa]o?)?(?: art[ií]culo| artigo|:)"
    r"|(?:retracci[óo]n|retractaci[óo]n|retrata[çc][ãa]o)(?::| del? art[ií]culo| d[eo] artigo)"
    r"|(?:art[ií]culo |artigo )?(?:retractado|retratado|retirado)\b"
    r"|rese[ñn]a\b|resenha\b|carta (?:al|a la|ao|à) edit|pr[óo]logo\b|pref[áa]cio\b|obitu[áa]rio\b"
    r"|(?:presentaci[óo]n|apresenta[çc][ãa]o)(?:$| d\w+ (?:dossi|n[úu]mero|volum))"
    # "Respuesta a la fertilización" is research, a reply to an article is not.
    r"|(?:respuesta|resposta|r[ée]plica|coment[áa]rios?) (?:al?|ao|à|sobre)(?: l[ao]| o)?"
    r" (?:carta|art[ií]culo|artigo|edit|autor))",
    re.I,
)
ABBREVIATIONS = "etc Fig fig Tab Dra Sra Prof aprox núm pág vol cap art inc".split()


def _count(words: list[str], vocabulary: frozenset[str]) -> int:
    return sum(word in vocabulary for word in words)


def _review(
    mismatch: str, own: frozenset[str], rival: frozenset[str]
) -> Callable[[str], str | None]:
    """Compare a text and each of its sentences with the languages it may hide."""

    def review(text: str) -> str | None:
        words = rag.WORD.findall(text.lower())
        if (
            _count(words, rival) > _count(words, own)
            or _count(words, GALICIAN_WORDS) > 1
        ):
            return mismatch
        for part in rag.SENTENCE.split(text):
            # Names such as "De la Cruz" and "El Salvador" are no foreign sentence.
            words = rag.WORD.findall(part[:1].lower() + part[1:])
            for foreign in (rival, ENGLISH_WORDS, OTHER_WORDS):
                if _count(words, foreign) >= max(3, _count(words, own) + 1):
                    return "mixed_language"
        # Eighty words without a single accent point to a lossy conversion.
        if not re.search("[áéíóúâêôãõàçñ]", text, re.I):
            return "missing_accents"
        return None

    return review


def _language(
    mismatch: str, own: frozenset[str], rival: frozenset[str]
) -> rag.Language:
    return rag.Language(
        mismatch=mismatch,
        stopwords=COMMON | own,
        notice=NOTICE,
        defects=supplement.extend_defects(
            EXTRA,
            SECOND_LANGUAGE,
        ),
        heading=re.compile(
            r"^(?:(?i:resumen|resumo|abstract|summary)"
            rf"(?:\s*[.:\-–—]+\s*|\s+(?=[{CAPITAL}0-9“\"¿]))(?=\S)){{1,2}}"
        ),
        keywords=re.compile(
            r"\s*\b(?:palabras?[ -]claves?|palavras?[ -]chaves?|descriptores|descritores|unitermos"
            r"|key ?words?(?: and phrases)?|index terms)\s*[:：—–-]",
            re.I,
        ),
        glued=re.compile(
            rf"(?<=[{LETTER}]{{3}}[.!?])(?=[{CAPITAL}][{LETTER}]{{2}}"
            r"|(?:El|La|En|Un|Se|Es|Al|O|A|Os|As|Em|Um|No|Na|Ao|É)$)"
        ),
        sentence=supplement.sentence_end(rf"{CAPITAL}“\"«¿¡(\[", ABBREVIATIONS),
        review=_review(mismatch, own, rival),
    )


PORTUGUESE = _language("not_portuguese", PORTUGUESE_WORDS, SPANISH_WORDS)
SPANISH = _language("not_spanish", SPANISH_WORDS, PORTUGUESE_WORDS)
SUPPLEMENT = supplement.Supplement(
    "atlas-pt-es.jsonl",
    (
        ("pt", "portuguese_label", PORTUGUESE),
        ("es", "spanish_label", SPANISH),
    ),
    "atlas-en-de.jsonl",
    "Base",
    "Portuguese and Spanish",
)

if __name__ == "__main__":
    supplement.main(SUPPLEMENT, __doc__)
