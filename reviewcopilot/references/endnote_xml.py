"""EndNote XML (.xml) reader and writer. Port of Reflib's modules/endnoteXml.js (MIT)."""

import io
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

FIELDS = {  # EndNote tag -> reflib field
    "rec-number": "recNumber", "title": "title", "secondary-title": "journal", "auth-address": "address",
    "research-notes": "researchNotes", "pages": "pages", "volume": "volume", "number": "number",
    "isbn": "isbn", "accession-num": "accessionNum", "abstract": "abstract", "label": "label",
    "caption": "caption", "notes": "notes", "custom1": "custom1", "custom2": "custom2", "custom3": "custom3",
    "custom4": "custom4", "custom5": "custom5", "custom6": "custom6", "custom7": "custom7",
    "electronic-resource-num": "doi", "year": "year", "date": "date", "language": "language",
    "remote-database-provider": "databaseProvider", "remote-database-name": "database",
    "access-date": "accessDate", "section": "section", "work-type": "workType", "short-title": "titleShort",
    "orig-pub": "originalPublication", "edition": "edition", "publisher": "publisher", "pub-location": "city",
}

TYPES = [  # (reflib type, EndNote name, EndNote numeric id)
    ("aggregatedDatabase", "Aggregated Database", 55), ("ancientText", "Ancient Text", 51),
    ("artwork", "Artwork", 2), ("audioVisualMaterial", "Audiovisual Material", 3), ("bill", "Bill", 4),
    ("blog", "Blog", 56), ("book", "Book", 6), ("bookSection", "Book Section", 5), ("case", "Case", 7),
    ("catalog", "Catalog", 8), ("chartOrTable", "Chart or Table", 38), ("classicalWork", "Classical Work", 49),
    ("computerProgram", "Computer Program", 9), ("conferencePaper", "Conference Paper", 47),
    ("conferenceProceedings", "Conference Proceedings", 10), ("dataset", "Dataset", 59),
    ("dictionary", "Dictionary", 52), ("editedBook", "Edited Book", 28),
    ("electronicArticle", "Electronic Article", 43), ("electronicBook", "Electronic Book", 44),
    ("electronicBookSection", "Electronic Book Section", 60), ("encyclopedia", "Encyclopedia", 53),
    ("equation", "Equation", 39), ("figure", "Figure", 37), ("filmOrBroadcast", "Film or Broadcast", 21),
    ("generic", "Generic", 13), ("governmentDocument", "Government Document", 46), ("grant", "Grant", 54),
    ("hearing", "Hearing", 14), ("journalArticle", "Journal Article", 17),
    ("legalRuleOrRegulation", "Legal Rule or Regulation", 50), ("magazineArticle", "Magazine Article", 19),
    ("manuscript", "Manuscript", 36), ("map", "Map", 20), ("music", "Music", 61),
    ("newspaperArticle", "Newspaper Article", 23), ("onlineDatabase", "Online Database", 45),
    ("onlineMultimedia", "Online Multimedia", 48), ("pamphlet", "Pamphlet", 24), ("patent", "Patent", 25),
    ("personalCommunication", "Personal Communication", 26), ("report", "Report", 27), ("serial", "Serial", 57),
    ("standard", "Standard", 58), ("statute", "Statute", 31), ("thesis", "Thesis", 32),
    ("unpublished", "Unpublished Work", 34), ("web", "Web Page", 12),
]
BY_ID = {i: rl for rl, _, i in TYPES}
BY_NAME = {name: rl for rl, name, _ in TYPES}
BY_RL = {rl: (name, i) for rl, name, i in TYPES}


def _text(el):
    return "".join(el.itertext()).strip()


def read(data, default_type="journalArticle"):
    """`data` is bytes or str. Streams record by record so very large files stay cheap."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    refs = []
    for _, el in ET.iterparse(io.BytesIO(data), events=("end",)):
        if el.tag != "record":
            continue
        ref = {}
        periodical = None
        for node in el.iter():
            tag = node.tag
            if tag in ("record", "style"):
                continue
            if tag == "author":
                t = _text(node)
                if t:
                    ref.setdefault("authors", []).append(t)
            elif tag == "keyword":
                t = _text(node)
                if t:
                    ref.setdefault("keywords", []).append(t)
            elif tag == "url":
                t = _text(node)
                if t:
                    ref.setdefault("urls", []).append(t)
            elif tag == "ref-type":
                t = _text(node)
                ref["type"] = BY_ID.get(int(t)) if t.isdigit() and int(t) in BY_ID else \
                    BY_NAME.get(node.get("name", ""), default_type)
            elif tag == "full-title" and periodical is None:
                periodical = _text(node) or None
            elif tag == "date" and node.find("date") is not None:
                continue
            elif tag in FIELDS and tag not in ("authors", "keywords", "urls"):
                # only leaf-ish values (skip containers such as <dates>, <titles>)
                if len(node) and all(c.tag != "style" for c in node):
                    continue
                t = _text(node)
                if t:
                    ref[FIELDS[tag]] = t
        if not ref.get("journal") and periodical:
            ref["journal"] = periodical
        ref.setdefault("type", default_type)
        refs.append(ref)
        el.clear()
    return refs


def _w(tag, value):
    return f'<{tag}><style face="normal" font="default" size="100%">{escape(str(value))}</style></{tag}>'


def write(refs, default_type="journalArticle", file_name="ReviewCopilot.enl"):
    out = ['<?xml version="1.0" encoding="UTF-8" ?><xml><records>']
    for i, ref in enumerate(refs):
        name, rid = BY_RL.get(ref.get("type") or default_type, BY_RL[default_type])
        rec = ref.get("recNumber") or str(i + 1)
        parts = [
            "<record>",
            f'<database name="{escape(file_name)}" path="c:\\{escape(file_name)}">{escape(file_name)}</database>',
            f'<source-app name="EndNote" version="20.0">EndNote</source-app>',
            f"<rec-number>{escape(str(rec))}</rec-number>",
            f'<ref-type name="{name}">{rid}</ref-type>',
        ]
        if ref.get("authors"):
            parts.append("<contributors><authors>" + "".join(_w("author", a) for a in ref["authors"]) +
                         "</authors></contributors>")
        parts.append("<titles>" + (_w("title", ref["title"]) if ref.get("title") else "") +
                     (_w("secondary-title", ref["journal"]) if ref.get("journal") else "") +
                     (_w("short-title", ref["titleShort"]) if ref.get("titleShort") else "") + "</titles>")
        if ref.get("journal"):
            parts.append("<periodical>" + _w("full-title", ref["journal"]) + "</periodical>")
        for rl, tag in [
            ("abstract", "abstract"), ("accessDate", "access-date"), ("accessionNum", "accession-num"),
            ("address", "auth-address"), ("caption", "caption"), ("databaseProvider", "remote-database-provider"),
            ("database", "remote-database-name"), ("doi", "electronic-resource-num"), ("edition", "edition"),
            ("isbn", "isbn"), ("label", "label"), ("language", "language"), ("notes", "notes"),
            ("number", "number"), ("originalPublication", "orig-pub"), ("pages", "pages"),
            ("publisher", "publisher"), ("city", "pub-location"),
            ("researchNotes", "research-notes"), ("section", "section"), ("volume", "volume"),
            ("workType", "work-type"), ("custom1", "custom1"), ("custom2", "custom2"), ("custom3", "custom3"),
            ("custom4", "custom4"), ("custom5", "custom5"), ("custom6", "custom6"), ("custom7", "custom7"),
        ]:
            if ref.get(rl):
                parts.append(_w(tag, ref[rl]))
        if ref.get("year") or ref.get("date"):
            d = "<dates>"
            if ref.get("year"):
                d += _w("year", ref["year"])
            if ref.get("date"):
                d += "<pub-dates>" + _w("date", ref["date"]) + "</pub-dates>"
            parts.append(d + "</dates>")
        if ref.get("urls"):
            parts.append("<urls><related-urls>" + "".join(_w("url", u) for u in ref["urls"]) +
                         "</related-urls></urls>")
        if ref.get("keywords"):
            parts.append("<keywords>" + "".join(_w("keyword", k) for k in ref["keywords"]) + "</keywords>")
        parts.append("</record>")
        out.append("".join(parts))
    out.append("</records></xml>")
    return "".join(out)
