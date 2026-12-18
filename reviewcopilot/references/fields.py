"""Reference field model and import clean-ups.

Field names follow Reflib (https://github.com/IEBH/Reflib, MIT), the citation
library used by the Systematic Review Accelerator (https://github.com/IEBH/SRA2),
so a reference read from any format has the same shape:

    {"type": "journalArticle", "title": ..., "authors": [...], "journal": ...,
     "year": ..., "date": ..., "volume": ..., "number": ..., "pages": ...,
     "doi": ..., "isbn": ..., "abstract": ..., "keywords": [...], "urls": [...], ...}

Array fields are lists of strings; everything else is a string. Multi-line text
inside a field uses "\\r" as the line separator, as Reflib does.
"""

import re
from datetime import datetime

ARRAY_FIELDS = {"authors", "keywords", "urls"}

# Core fields in a sensible output order (CSV/TSV/JSON writers use this order first).
CORE_FIELDS = [
    "recNumber", "type", "title", "authors", "journal", "year", "date", "volume", "number",
    "pages", "doi", "isbn", "abstract", "keywords", "urls", "language", "address", "notes",
    "researchNotes", "label", "caption", "accessionNum", "database", "databaseProvider",
    "accessDate", "section", "workType", "titleShort", "edition", "publisher", "city",
    "originalPublication", "custom1", "custom2", "custom3", "custom4", "custom5", "custom6",
    "custom7",
]

REF_TYPES = [
    "aggregatedDatabase", "ancientText", "artwork", "audioVisualMaterial", "bill", "blog", "book",
    "bookSection", "case", "catalog", "chartOrTable", "classicalWork", "computerProgram",
    "conferencePaper", "conferenceProceedings", "dataset", "dictionary", "editedBook",
    "electronicArticle", "electronicBook", "electronicBookSection", "encyclopedia", "equation",
    "figure", "filmOrBroadcast", "generic", "governmentDocument", "grant", "hearing",
    "journalArticle", "legalRuleOrRegulation", "magazineArticle", "manuscript", "map", "music",
    "newspaperArticle", "onlineDatabase", "onlineMultimedia", "pamphlet", "patent",
    "personalCommunication", "report", "serial", "standard", "statute", "thesis", "unknown",
    "unpublished", "web",
]

DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"<>]+", re.I)


def clean(ref):
    """Drop empty values and normalise array fields."""
    out = {}
    for k, v in ref.items():
        if v is None:
            continue
        if k in ARRAY_FIELDS:
            if isinstance(v, str):
                v = [v]
            v = [str(x).strip() for x in v if str(x).strip()]
            if not v:
                continue
        elif isinstance(v, (list, tuple)):
            v = "\r".join(str(x) for x in v if str(x).strip())
            if not v:
                continue
        elif isinstance(v, str):
            v = v.strip()
            if v == "":
                continue
        out[k] = v
    return out


def get_doi(ref):
    """DOI from the doi field, else from a single URL that contains one (Reflib getRefDoi)."""
    d = ref.get("doi")
    if d:
        m = DOI_RE.search(str(d))
        if m:
            return m.group(0).rstrip(".")
    urls = [u for u in ref.get("urls", []) if DOI_RE.search(u)]
    if len(urls) == 1:
        return DOI_RE.search(urls[0]).group(0).rstrip(".")
    return None


# ---------------------------------------------------------------- fixes
# Reflib applies these on import in SRA2 (`fixes: {authors, dates, pages}`).

def fix_authors(ref):
    """Split a single 'A; B; C' author string into a list."""
    a = ref.get("authors")
    if isinstance(a, list) and len(a) == 1 and ";" in a[0]:
        ref["authors"] = [x.strip() for x in a[0].split(";") if x.strip()]
    elif isinstance(a, str):
        ref["authors"] = [x.strip() for x in re.split(r"\s*;\s*", a) if x.strip()]
    return ref


_DATE_FORMATS = [
    ("%m-%d-%Y", True, True), ("%d/%m/%Y", True, True), ("%d-%m-%Y", True, True),
    ("%Y-%m-%d", True, True), ("%Y/%m/%d", True, True), ("%d %B %y", True, True),
    ("%d %B %Y", True, True), ("%b %Y", True, False), ("%B %Y", True, False), ("%Y", True, False),
]


def fix_dates(ref):
    """Normalise dates to yyyy-mm-dd where possible and fill `year`."""
    date = ref.get("date")
    if date:
        for fmt, has_year, has_day in _DATE_FORMATS:
            try:
                d = datetime.strptime(str(date).strip(), fmt)
            except ValueError:
                continue
            if has_year and not ref.get("year"):
                ref["year"] = d.strftime("%Y")
            ref["date"] = d.strftime("%Y-%m-%d") if has_day else (d.strftime("%b %Y") if "%b" in fmt or "%B" in fmt else d.strftime("%Y"))
            break
    # RIS-style years such as "2014///" or "2014 Mar" -> "2014" (small extension: lets
    # the dedupe year check compare them numerically)
    y = ref.get("year")
    if y and not re.fullmatch(r"\d{4}", str(y).strip()):
        m = re.search(r"\b(1[5-9]\d\d|20\d\d|21\d\d)\b", str(y))
        if m:
            ref["year"] = m.group(1)
    if not ref.get("year") and date:
        m = re.search(r"\b(1[5-9]\d\d|20\d\d|21\d\d)\b", str(date))
        if m:
            ref["year"] = m.group(1)
    return ref


def fix_pages(ref):
    """Expand abbreviated page ranges: '123-30' -> '123-130', '123 -- 130' -> '123-130'."""
    p = re.match(r"^\s*(\d+)\s*--?\s*(\d+)\s*$", str(ref.get("pages") or ""))
    if p:
        left, right = p.group(1), p.group(2)
        if int(right) < int(left):
            right = left[: len(left) - len(right)] + right
        ref["pages"] = f"{int(left)}-{int(right)}"
    return ref


def apply_fixes(ref):
    return fix_pages(fix_dates(fix_authors(ref)))
