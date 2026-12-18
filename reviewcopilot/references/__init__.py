"""Reference library import / export and deduplication.

Formats and field model follow Reflib (https://github.com/IEBH/Reflib) and the
deduplication follows sra-dedupe, both from the Systematic Review Accelerator
(https://github.com/IEBH/SRA2) by the Bond University Institute for
Evidence-Based Healthcare (MIT licence). See references/NOTICE.md.

    refs = read_file("pubmed.nbib")                 # -> list of reference dicts
    data = write(refs, "ris")                       # -> bytes
    result = dedupe.deduplicate(refs)               # see dedupe.py
"""

import csv
import io
import json
import os
import re

from . import bibtex, endnote_enl, endnote_xml, medline, ris
from .fields import ARRAY_FIELDS, CORE_FIELDS, apply_fixes, clean

FORMATS = {
    "ris":        {"title": "RIS", "ext": [".ris", ".txt", ".cgi"], "read": True, "write": True,
                   "note": "Universal: Embase, Scopus, Web of Science, Ovid, CINAHL, EndNote, Zotero, Mendeley, Rayyan, Covidence"},
    "medline":    {"title": "MEDLINE / PubMed", "ext": [".nbib", ".medline"], "read": True, "write": True,
                   "note": "PubMed 'Save > PubMed format'"},
    "endnoteXml": {"title": "EndNote XML", "ext": [".xml"], "read": True, "write": True,
                   "note": "EndNote 'File > Export > XML'"},
    "endnoteEnl": {"title": "EndNote library (.enl)", "ext": [".enl"], "read": True, "write": True,
                   "note": "Native EndNote library file"},
    "endnoteEnlX": {"title": "EndNote compressed library (.enlx)", "ext": [".enlx"], "read": True, "write": False,
                    "note": "EndNote 'Compressed Library'"},
    "bibtex":     {"title": "BibTeX", "ext": [".bib", ".bibtex"], "read": True, "write": True,
                   "note": "Google Scholar, LaTeX, Zotero, JabRef"},
    "csv":        {"title": "CSV", "ext": [".csv"], "read": True, "write": True,
                   "note": "Spreadsheet; Rayyan / Covidence / SR-Accelerator exports"},
    "tsv":        {"title": "TSV", "ext": [".tsv", ".tab"], "read": True, "write": True,
                   "note": "Tab-separated spreadsheet"},
    "json":       {"title": "JSON", "ext": [".json"], "read": True, "write": True,
                   "note": "Reflib / ReviewCopilot JSON array"},
}
MIME = {"ris": "application/x-research-info-systems", "medline": "text/plain", "endnoteXml": "application/xml",
        "endnoteEnl": "application/octet-stream", "bibtex": "application/x-bibtex", "csv": "text/csv",
        "tsv": "text/tab-separated-values", "json": "application/json"}


def public_formats():
    return [{"id": k, **v} for k, v in FORMATS.items()]


# ----------------------------------------------------------- detection

def identify_format(filename="", data=b""):
    """Format id from the file extension, falling back to sniffing the content."""
    ext = os.path.splitext(filename or "")[1].lower()
    head = data[:4000] if isinstance(data, (bytes, bytearray)) else str(data)[:4000].encode()
    if head.startswith(b"SQLite format 3"):
        return "endnoteEnl"
    if head.startswith(b"PK\x03\x04"):
        return "endnoteEnlX"
    text = head.decode("utf-8", "ignore").lstrip("﻿ \r\n\t")
    if ext in (".txt", ".xml", ".csv", "") or ext not in {e for f in FORMATS.values() for e in f["ext"]}:
        if re.search(r"^PMID-\s", text, re.M):
            return "medline"
        if re.search(r"^TY  -", text, re.M):
            return "ris"
        if text.startswith("<?xml") or text.startswith("<xml"):
            return "endnoteXml"
        if re.match(r"@\w+\s*[{(]", text):
            return "bibtex"
        if text.startswith("[") or text.startswith("{"):
            return "json"
    for fid, f in FORMATS.items():
        if ext in f["ext"]:
            return fid
    return "csv"


def _decode(data):
    if isinstance(data, str):
        return data
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


# ----------------------------------------------------------- reading

def read(data, fmt, fixes=True):
    """Parse bytes/str in a format into a list of cleaned reference dicts."""
    if fmt == "endnoteEnl":
        refs = endnote_enl.read_enl(data)
    elif fmt == "endnoteEnlX":
        refs = endnote_enl.read_enlx(data)
    elif fmt == "endnoteXml":
        raw = data if isinstance(data, (bytes, bytearray)) else data.encode("utf-8")
        try:
            refs = endnote_xml.read(raw)
        except Exception:  # noqa: BLE001 - strip characters XML forbids and retry
            cleaned = re.sub(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]", b"", bytes(raw))
            refs = endnote_xml.read(cleaned)
    elif fmt == "ris":
        refs = ris.read(_decode(data))
    elif fmt == "medline":
        refs = medline.read(_decode(data))
    elif fmt == "bibtex":
        refs = bibtex.read(_decode(data))
    elif fmt == "json":
        obj = json.loads(_decode(data))
        refs = obj if isinstance(obj, list) else obj.get("references") or obj.get("refs") or []
    elif fmt in ("csv", "tsv"):
        refs = read_table_refs(_decode(data), "\t" if fmt == "tsv" else None)
    else:
        raise ValueError(f"Unsupported format: {fmt}")
    out = []
    for r in refs:
        r = clean(dict(r))
        if fixes:
            r = apply_fixes(r)
        if r:
            out.append(r)
    return out


def read_file(path, fmt=None, fixes=True):
    with open(path, "rb") as f:
        data = f.read()
    return read(data, fmt or identify_format(path, data), fixes)


# CSV/TSV column -> reflib field (case-insensitive, punctuation-insensitive)
_CSV_ALIASES = {
    "title": ["title", "ti", "articletitle", "documenttitle", "primarytitle"],
    "abstract": ["abstract", "ab", "abstractnote", "summary"],
    "authors": ["authors", "author", "au", "authorfullnames", "authornames"],
    "year": ["year", "py", "publicationyear", "pubyear", "yr"],
    "journal": ["journal", "source", "sourcetitle", "publicationtitle", "secondarytitle", "jo", "jf", "t2", "so"],
    "doi": ["doi", "do", "digitalobjectidentifier"],
    "volume": ["volume", "vl", "vol"],
    "number": ["number", "issue", "is", "no"],
    "pages": ["pages", "page", "pg", "pagerange"],
    "isbn": ["isbn", "issn", "sn", "isbnissn"],
    "keywords": ["keywords", "keyword", "kw", "authorkeywords", "manualtags"],
    "urls": ["url", "urls", "link", "ur"],
    "recNumber": ["key", "id", "recnumber", "recordnumber", "covidence", "refid"],
    "accessionNum": ["pmid", "pubmedid", "accessionnumber", "an"],
    "language": ["language", "la"],
    "type": ["type", "itemtype", "referencetype", "ty"],
    "notes": ["notes", "note", "n1"],
}
_ALIAS_LOOKUP = {a: rl for rl, aliases in _CSV_ALIASES.items() for a in aliases}


def _norm_col(c):
    return re.sub(r"[^a-z0-9]", "", (c or "").lower())


def read_table_refs(text, delimiter=None):
    sample = text[:20000]
    if delimiter is None:
        delimiter = "\t" if sample.count("\t") > sample.count(",") else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    mapping = {}
    for col in reader.fieldnames or []:
        rl = _ALIAS_LOOKUP.get(_norm_col(col))
        if rl and rl not in mapping.values():
            mapping[col] = rl
    refs = []
    for row in reader:
        ref = {}
        for col, val in row.items():
            if col is None or val in (None, ""):
                continue
            rl = mapping.get(col)
            if rl in ARRAY_FIELDS:
                ref[rl] = [x.strip() for x in re.split(r"\s*;\s*|\r?\n", val) if x.strip()]
            elif rl:
                ref[rl] = val
            else:
                ref[col.strip()] = val  # keep every other column (e.g. Human_Decision)
        refs.append(ref)
    return refs


# ----------------------------------------------------------- writing

def write(refs, fmt):
    """Serialise references to bytes in the requested format."""
    if fmt == "ris":
        return ris.write(refs).encode("utf-8")
    if fmt == "medline":
        return medline.write(refs).encode("utf-8")
    if fmt == "endnoteXml":
        return endnote_xml.write(refs).encode("utf-8")
    if fmt == "endnoteEnl":
        return endnote_enl.write_enl(refs)
    if fmt == "bibtex":
        return bibtex.write(refs).encode("utf-8")
    if fmt == "json":
        return json.dumps(refs, indent=1, ensure_ascii=False).encode("utf-8")
    if fmt in ("csv", "tsv"):
        cols, rows = refs_to_rows(refs)
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=cols, delimiter="\t" if fmt == "tsv" else ",", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
        return ("﻿" + buf.getvalue()).encode("utf-8")
    raise ValueError(f"Cannot write format: {fmt}")


def extension(fmt):
    return FORMATS[fmt]["ext"][0]


# ----------------------------------------------------------- tables

def refs_to_rows(refs):
    """Flatten references into table rows (arrays joined with '; ') and a column order."""
    present = set()
    for r in refs:
        present.update(k for k, v in r.items() if not isinstance(v, (dict,)))
    cols = [c for c in CORE_FIELDS if c in present] + sorted(c for c in present if c not in CORE_FIELDS and not c.startswith("_"))
    rows = []
    for r in refs:
        row = {}
        for c in cols:
            v = r.get(c, "")
            row[c] = "; ".join(v) if isinstance(v, list) else ("" if v is None else str(v).replace("\r", "\n"))
        rows.append(row)
    return cols, rows
