"""Catch "deceptive grounding": evidence that supports the claim's shape but is about a different entity.

Support verifiers judge whether a passage backs a statement; they can pass a
claim about drug X when the passage describes drug Y. This check is cheap: it
lists named entities from the claim that appear nowhere in the cited source,
allowing for the ways a page writes the same name (JWST for James Webb Space
Telescope, CO₂ for CO2). What a missing name means for the verdict depends on
the verifier (see pipeline._citation_check).
"""

import re
import unicodedata

from wordfreq import zipf_frequency

COMMON_ZIPF = 4.0  # roughly: appears at least 10 times per million words
COMPOUND_ZIPF = 3.0  # each part of a hyphenated word, which is rarer alone than in the compound

# "Ozempic", "GPT-4o", "STEP 1", "Windows 11", but not the figure in "HR 1.3", "Android 72.36%" or "EUR 35 million".
_NAME = r"[A-Z][\w'’-]*(?:\s+\d+\b(?![.,]\d|\s?%|\s(?:thousand|million|billion|trillion)\b))?"
_CAPITALIZED_RUN = re.compile(rf"\b{_NAME}(?:\s+(?:(?:of|de|the|and|&)\s+)?{_NAME})*")
_CONNECTORS = frozenset("of de the and &".split())
_NOT_ENTITIES = frozenset(
    "The A An In On At By For From To Of And But Or If As It Its This That These Those There Their They He She We You I "
    "However Also According Although While When Where Which Who What Why How After Before During Since Despite "
    "Without With Under Over Between Among Through Unlike Like Following Because Unless Until Though Thus Therefore "
    "Both Each Every Many Most Some Several Other Another All Any Such Not No Only Even Then Meanwhile Instead Here Today "
    "January February March April May June July August September October November December "
    "Monday Tuesday Wednesday Thursday Friday Saturday Sunday "
    "Consequently Globally Approximately Additionally Furthermore Moreover Nevertheless Nonetheless Conversely Similarly "
    "Notably Typically Roughly Overall Currently Recently Historically Specifically Importantly "
    # Labels on a figure, which the number checks read: a page may write €, or "hazard ratio".
    "USD EUR GBP CI HR RR".split()
)


_EDGE_PUNCT = re.compile(r"^['‘’\"“”]+|(?:['’]s)?['‘’\"“”]*$")  # quotes and possessive 's: "Charles II's" -> "Charles II"


def named_entities(claim: str) -> list[str]:
    found: list[str] = []
    # Where the sentence's first word starts, after any bullet, quote or markdown.
    first_word = next((i for i, ch in enumerate(claim) if ch.isalnum()), 0)
    for m in _CAPITALIZED_RUN.finditer(claim):
        words = [_EDGE_PUNCT.sub("", w) for w in m.group().split()]
        words = [w for w in words if w]
        lead = 0
        while words and (words[0] in _NOT_ENTITIES or words[0] in _CONNECTORS):
            words.pop(0)
            lead += 1
        while words and (words[-1] in _NOT_ENTITIES or words[-1] in _CONNECTORS):
            words.pop()
        while lead and words and words[0].isdigit():  # "In 2022 CDC data": the year isn't part of the name
            words.pop(0)
        if not words or all(w.isdigit() for w in words):
            continue
        # A lone capitalized word at sentence start may just be grammar
        # ("Researchers found..."). Keep it only if it's an uncommon word
        # (Ozempic, Nvidia) or looks like a name (GPT-4o, NASA).
        name = " ".join(words)
        at_start = m.start() <= first_word and lead == 0
        if at_start and len(words) == 1 and not re.search(r"\d|[A-Z].*[A-Z]", name):
            parts = [part for part in name.lower().split("-") if part]  # "Retrieval-augmented": each part is a plain word
            if min(zipf_frequency(part, "en") for part in parts) >= (COMMON_ZIPF if len(parts) == 1 else COMPOUND_ZIPF):
                continue
        found.append(name)
    return list(dict.fromkeys(found))


_SMALL_WORDS = frozenset("of de the and for in on to a an &".split())
_SMALL_WORD = r"(?:(?:of|de|the|and|for|in|on|to|a|an|&)\s+)?"
_PLACES = frozenset("US UK EU UN".split())  # two-letter initials safe to look for; "AI" or "IT" would match too much


def _plain(text: str) -> str:
    """Text as names are compared: CO₂ as CO2, any dash as a space, and possessives dropped, as named_entities drops them."""
    text = re.sub(r"['‘’]s\b", "", unicodedata.normalize("NFKC", text))
    return re.sub(r"[\s\-\u2010-\u2015]+", " ", text)


def _present(entity: str, source_text: str) -> bool:
    page = _plain(source_text)
    return _named_on(_plain(entity).strip(), page, page.lower())


def _named_on(name: str, page: str, lowered: str) -> bool:
    if name.lower() in lowered:
        return True
    words = name.split()
    if len(words) < 2:
        return re.fullmatch(r"[A-Z]{3,6}s?", name) is not None and _spelled_out(name.rstrip("s"), lowered)
    # Accept the head word for multi-word names ("Marie Curie" -> "Curie"). A common one ("Harvard University")
    # passes on most pages, but requiring a rare one cost about a point of macro-F1 on AttributionBench.
    last = words[-1]
    if (len(last) > 3 or (len(last) > 1 and last.isupper())) and re.search(rf"\b{re.escape(last.lower())}\b", lowered):
        return True
    # The page may only abbreviate it: "WHO" for "World Health Organization".
    initials = "".join(w[0] for w in words if w.lower() not in _SMALL_WORDS).upper()
    return (len(initials) > 2 or initials in _PLACES) and re.search(rf"\b{re.escape(initials)}\b", page) is not None


def _spelled_out(acronym: str, lowered: str) -> bool:
    """Whether words in a row start with the acronym's letters: "james webb space telescope" for JWST."""
    return re.search(r"\b" + rf"\s+{_SMALL_WORD}".join(rf"{letter}[a-z]+" for letter in acronym.lower()) + r"\b", lowered) is not None


def missing_entities(claim: str, source_text: str) -> list[str]:
    names = named_entities(claim)
    if not names:
        return []
    page = _plain(source_text)
    lowered = page.lower()
    return [name for name in names if not _named_on(_plain(name).strip(), page, lowered)]
