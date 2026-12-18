"""BibTeX (.bib) reader and writer. Port of Reflib's modules/bibtex.js (MIT)."""

import re

# BibTeX field -> (reflib field, how arrays split/join)
FIELDS = {
    "address": "address", "author": "authors", "doi": "doi", "edition": "edition", "editor": "editor",
    "journal": "journal", "note": "notes", "number": "number", "pages": "pages", "booktitle": "title",
    "title": "title", "volume": "volume", "issn": "isbn", "isbn": "isbn", "abstract": "abstract",
    "language": "language", "keywords": "keywords", "url": "urls", "publisher": "publisher",
}
RL_TO_BT = {"address": "address", "authors": "author", "doi": "doi", "edition": "edition", "editor": "editor",
            "journal": "journal", "notes": "note", "number": "number", "pages": "pages", "title": "title",
            "volume": "volume", "isbn": "issn", "abstract": "abstract", "language": "language",
            "keywords": "keywords", "urls": "url", "publisher": "publisher"}
TYPES = [  # (reflib, BibTeX) - first entry per side wins
    ("journalArticle", "article"), ("book", "book"), ("bookSection", "inbook"),
    ("conferencePaper", "conference"), ("conferenceProceedings", "inproceedings"), ("report", "techreport"),
    ("thesis", "phdthesis"), ("unknown", "misc"), ("unpublished", "unpublished"),
    ("journalArticle", "journal article"), ("thesis", "mastersthesis"), ("book", "booklet"),
    ("bookSection", "incollection"), ("report", "manual"), ("conferenceProceedings", "proceedings"),
]
BT_TO_RL, RL_TO_BTTYPE = {}, {}
for rl, bt in TYPES:
    BT_TO_RL.setdefault(bt, rl)
    RL_TO_BTTYPE.setdefault(rl, bt)
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]

_LATEX = [(r"\textbackslash", "\\"), (r"\&", "&"), (r"\%", "%"), (r"\$", "$"), (r"\#", "#"), (r"\_", "_"), (r"\{", "{"), (r"\}", "}"),
          (r"\textendash", "–"), (r"\textemdash", "—"), ("--", "–")]


def unescape(s):
    s = re.sub(r"\\[`'^\"~=.uvHtcdbk]\{?(\w)\}?", lambda m: m.group(1), s)  # strip accents commands: \'{e} -> e
    for a, b in _LATEX:
        s = s.replace(a, b)
    s = s.replace("{", "").replace("}", "")
    return re.sub(r"\s+", " ", s).strip()


_ESC = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_",
        "{": r"\{", "}": r"\}"}


def escape(s):
    return "".join(_ESC.get(c, c) for c in str(s))


def _read_value(text, i):
    """Read a value starting at text[i]; returns (raw_value, new_index)."""
    n = len(text)
    while i < n and text[i].isspace():
        i += 1
    if i >= n:
        return "", i
    if text[i] == "{":
        depth, j = 0, i
        while j < n:
            if text[j] == "\\":
                j += 2
                continue
            if text[j] == "{":
                depth += 1
            elif text[j] == "}":
                depth -= 1
                if depth == 0:
                    return text[i + 1:j], j + 1
            j += 1
        return text[i + 1:], n
    if text[i] == '"':
        depth, j = 0, i + 1
        while j < n:
            if text[j] == "\\":
                j += 2
                continue
            if text[j] == "{":
                depth += 1
            elif text[j] == "}":
                depth -= 1
            elif text[j] == '"' and depth == 0:
                return text[i + 1:j], j + 1
            j += 1
        return text[i + 1:], n
    m = re.match(r"[^,}\s#]+", text[i:])  # bare number or @string macro
    return (m.group(0), i + m.end()) if m else ("", i)


def read(text, default_type="unknown"):
    text = text.lstrip("\ufeff")
    refs, i, n = [], 0, len(text)
    while True:
        at = text.find("@", i)
        if at < 0:
            break
        m = re.match(r"@\s*(\w+)\s*([{(])", text[at:])
        if not m:
            i = at + 1
            continue
        etype = m.group(1).lower()
        i = at + m.end()
        if etype in ("comment", "preamble", "string"):
            _, i = _read_value(text, i - 1)  # skip the braced body
            continue
        km = re.match(r"\s*([^,\s}]*)\s*,", text[i:])
        key = ""
        if km:
            key, i = km.group(1), i + km.end()
        raw = {}
        while i < n:
            fm = re.match(r"\s*([\w\-:.]+)\s*=\s*", text[i:])
            if not fm:
                # end of entry
                close = re.match(r"\s*[,]?\s*[})]", text[i:])
                i = i + (close.end() if close else 1)
                break
            fname, i = fm.group(1).lower(), i + fm.end()
            parts = []
            while True:
                v, i = _read_value(text, i)
                parts.append(v)
                cm = re.match(r"\s*#\s*", text[i:])  # string concatenation
                if not cm:
                    break
                i += cm.end()
            val = unescape("".join(parts))
            raw[fname] = (raw[fname] + "\r" + val) if fname in raw and fname not in ("title", "year", "month") else val
            cm = re.match(r"\s*,", text[i:])
            if cm:
                i += cm.end()
        refs.append(_to_ref(etype, key, raw, default_type))
    return refs


def _to_ref(etype, key, raw, default_type):
    ref = {"type": BT_TO_RL.get(etype, default_type)}
    if re.fullmatch(r"\d+", key or ""):
        ref["recNumber"] = key
    elif re.fullmatch(r"RN\d+", key or ""):
        ref["recNumber"] = key[2:]
    elif key:
        ref["key"] = key
    for k, v in raw.items():
        if k in ("year", "month", "type"):
            continue
        rl = FIELDS.get(k)
        if k == "booktitle" and "title" in raw:
            rl = "journal"  # a chapter's book title is closer to a container title than the chapter title
        if not rl:
            ref[k] = v  # preserve unknown keys
            continue
        if rl == "authors":
            ref[rl] = [a.strip() for a in re.split(r"\s+and\s+", v) if a.strip()]
        elif rl == "keywords":
            ref[rl] = [x for x in re.split(r"\s*;\s*" if ";" in v else r"\s*,\s*", v) if x]
        elif rl == "urls":
            ref[rl] = [x for x in re.split(r"\s*[,;]\s+|\s+", v) if x]
        else:
            ref[rl] = v
    if raw.get("year"):
        ref["year"] = raw["year"]
        month = raw.get("month", "")
        mi = MONTHS.index(month[:3].lower()) + 1 if month[:3].lower() in MONTHS else (int(month) if month.isdigit() else None)
        ref["date"] = f"{raw['year']}-{mi:02d}" if mi else raw["year"]
    return ref


def write(refs):
    out = []
    for i, ref in enumerate(refs):
        bt_type = RL_TO_BTTYPE.get(ref.get("type"), "misc")
        key = f"RN{ref['recNumber']}" if ref.get("recNumber") else f"ref{i + 1}"
        lines = [f"@{bt_type}{{{key},"]
        for rl, bt in RL_TO_BT.items():
            v = ref.get(rl)
            if not v:
                continue
            if rl == "authors":
                v = " and ".join(v)
            elif rl == "keywords":
                v = "; ".join(v) if any("," in x for x in v) else ", ".join(v)
            elif rl == "urls":
                v = " ".join(v)
            lines.append(f"    {bt} = {{{escape(v)}}},")
        if ref.get("year"):
            lines.append(f"    year = {{{escape(ref['year'])}}},")
        m = re.match(r"^\d{4}-(\d{2})", str(ref.get("date") or ""))
        if m and 1 <= int(m.group(1)) <= 12:
            lines.append(f"    month = {MONTHS[int(m.group(1)) - 1]},")
        lines[-1] = lines[-1].rstrip(",")
        lines.append("}")
        out.append("\n".join(lines))
    return "\n\n".join(out) + "\n"
