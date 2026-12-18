"""RIS (.ris / .txt) reader and writer. Port of Reflib's modules/ris.js (MIT)."""

import re

# (reflib field, RIS tag, options). sort=False -> read only; repeat -> one line per item; array -> list on read
FIELDS = [
    ("authors", "A1", dict(sort=False, array=True)),
    ("authors", "A2", dict(sort=False, array=True)),
    ("authors", "A3", dict(sort=False, array=True)),
    ("authors", "A4", dict(sort=False, array=True)),
    ("abstract", "AB", {}),
    ("address", "AD", {}),
    ("accessionNum", "AN", {}),
    ("authors", "AU", dict(sort=4, repeat=True, array=True)),
    ("custom1", "C1", {}), ("custom2", "C2", {}), ("custom3", "C3", {}), ("custom4", "C4", {}),
    ("custom5", "C5", {}), ("custom6", "C6", {}), ("custom7", "C7", {}), ("custom8", "C8", {}),
    ("caption", "CA", {}),
    ("fallbackCity", "CY", {}),
    ("date", "DA", {}),
    ("database", "DB", {}),
    ("doi", "DO", {}),
    ("databaseProvider", "DP", {}),
    ("_pageEnd", "EP", dict(sort=6)),
    ("edition", "ET", dict(sort=7)),
    ("number", "IS", dict(sort=8)),
    ("journal", "J1", dict(sort=False)),
    ("journal", "JF", dict(sort=3)),
    ("keywords", "KW", dict(repeat=True, array=True)),
    ("urls", "L1", dict(sort=False, array=True)),
    ("urls", "L2", dict(sort=False, array=True)),
    ("urls", "L3", dict(sort=False, array=True)),
    ("urls", "L4", dict(sort=False, array=True)),
    ("language", "LA", {}),
    ("label", "LB", {}),
    ("urls", "LK", dict(sort=False, array=True)),
    ("notes", "N1", {}),
    ("fallbackAbstract", "N2", {}),
    ("publisher", "PB", {}),
    ("year", "PY", {}),
    ("isbn", "SN", {}),
    ("_pageStart", "SP", dict(sort=5)),
    ("title", "T1", dict(sort=False)),
    ("journal", "T2", dict(sort=False)),
    ("title", "TI", dict(sort=1)),
    ("type", "TY", dict(sort=0)),
    ("urls", "UR", dict(repeat=True, array=True)),
    ("volume", "VL", {}),
    ("date", "Y1", {}),
    ("accessDate", "Y2", {}),
    # non-standard but kept to avoid data loss
    ("recNumber", "ID", {}),
    ("titleShort", "ST", {}),
    ("originalPublication", "OP", {}),
]
RAW = {raw: (rl, opt) for rl, raw, opt in FIELDS}
OUTPUT = sorted([f for f in FIELDS if f[2].get("sort") is not False], key=lambda f: f[2].get("sort", 1000))

# Ref types: high-priority first (used when writing)
TYPES = [
    ("audioVisualMaterial", "ADVS"), ("journalArticle", "JOUR"), ("personalCommunication", "PCOMM"),
    ("filmOrBroadcast", "VIDEO"), ("unknown", "ABST"), ("aggregatedDatabase", "AGGR"),
    ("ancientText", "ANCIENT"), ("artwork", "ART"), ("bill", "BILL"), ("blog", "BLOG"), ("book", "BOOK"),
    ("case", "CASE"), ("bookSection", "CHAP"), ("chartOrTable", "CHART"), ("classicalWork", "CLSWK"),
    ("computerProgram", "COMP"), ("conferenceProceedings", "CONF"), ("conferencePaper", "CPAPER"),
    ("catalog", "CTLG"), ("dataset", "DATA"), ("onlineDatabase", "DBASE"), ("dictionary", "DICT"),
    ("electronicBook", "EBOOK"), ("electronicBookSection", "ECHAP"), ("editedBook", "EDBOOK"),
    ("electronicArticle", "EJOUR"), ("web", "ELEC"), ("encyclopedia", "ENCYC"), ("equation", "EQUA"),
    ("figure", "FIGURE"), ("generic", "GEN"), ("governmentDocument", "GOVDOC"), ("grant", "GRANT"),
    ("hearing", "HEARING"), ("personalCommunication", "ICOMM"), ("newspaperArticle", "INPR"),
    ("journalArticle", "JFULL"), ("legalRuleOrRegulation", "LEGAL"), ("manuscript", "MANSCPT"),
    ("map", "MAP"), ("magazineArticle", "MGZN"), ("filmOrBroadcast", "MPCT"), ("onlineMultimedia", "MULTI"),
    ("music", "MUSIC"), ("newspaperArticle", "NEWS"), ("pamphlet", "PAMP"), ("patent", "PAT"),
    ("report", "RPRT"), ("serial", "SER"), ("audioVisualMaterial", "SLIDE"), ("audioVisualMaterial", "SOUND"),
    ("standard", "STAND"), ("statute", "STAT"), ("thesis", "THES"), ("unpublished", "UNPB"),
]
RAW_TYPE = {raw: rl for rl, raw in TYPES}
RL_TYPE = {}
for rl, raw in TYPES:
    RL_TYPE.setdefault(rl, raw)

LINE_RE = re.compile(r"^\s*([A-Z0-9]+?)\s+-\s*(.*)$", re.S)
SPLIT_RE = re.compile(r"(?:\r\n|\n)ER\s+-\s*(?:\r\n|\n|$)")


def read(text, default_type="journalArticle", delimiter="\r"):
    text = text.lstrip("﻿")
    refs = []
    for chunk in SPLIT_RE.split(text):
        if not chunk.strip():
            continue
        ref = parse_ref(chunk, default_type, delimiter)
        if ref:
            refs.append(ref)
    return refs


def parse_ref(chunk, default_type="journalArticle", delimiter="\r"):
    ref, last = {}, None
    for line in re.split(r"\r\n|\r|\n", chunk):
        m = LINE_RE.match(line)
        if not m:
            if line.strip() and last:
                rl, opt = last
                if opt.get("array"):
                    ref[rl].append(line)
                else:
                    ref[rl] += delimiter + line
            continue
        key, value = m.group(1), m.group(2)
        if key == "ER":
            continue
        if key not in RAW:
            last = None
            continue
        rl, opt = RAW[key]
        if rl == "type":
            ref["type"] = RAW_TYPE.get(value.strip(), default_type)
        elif opt.get("array"):
            ref.setdefault(rl, [])
            if not isinstance(ref[rl], list):
                ref[rl] = [ref[rl]]
            ref[rl].append(value)
        else:
            ref[rl] = value
        last = (rl, opt)
    if ref.get("_pageStart") or ref.get("_pageEnd"):
        ref["pages"] = "-".join(x for x in (ref.get("_pageStart"), ref.get("_pageEnd")) if x)
    ref.pop("_pageStart", None)
    ref.pop("_pageEnd", None)
    if ref.get("fallbackAbstract") and not ref.get("abstract"):
        ref["abstract"] = ref.pop("fallbackAbstract")
    if ref.get("fallbackCity") and not ref.get("city"):
        ref["city"] = ref.pop("fallbackCity")
    return ref


def write(refs, default_type="journalArticle", delimiter="\r"):
    out = []
    for x in refs:
        ref = {"type": default_type, "title": "<NO TITLE>", **x}
        if ref.get("city") and not ref.get("fallbackCity"):
            ref["fallbackCity"] = ref["city"]
        if x.get("pages"):
            m = re.match(r"^(.+?)(?:-(.+))?$", str(x["pages"]))
            if m:
                ref["_pageStart"], ref["_pageEnd"] = m.group(1), m.group(2)
            ref.pop("pages", None)
        lines = []
        for rl, raw, opt in OUTPUT:
            v = ref.get(rl)
            if not v:
                continue
            if rl == "type":
                lines.append("TY  - " + RL_TYPE.get(v, "JOUR"))
            elif opt.get("repeat") and isinstance(v, list):
                lines.extend(f"{raw}  - {item}" for item in v)
            elif isinstance(v, list):
                lines.append(f"{raw}  - {delimiter.join(v)}")
            else:
                lines.append(f"{raw}  - {v}")
        lines.append("ER  - \n")
        out.append("\n".join(lines))
    return "\n".join(out)

