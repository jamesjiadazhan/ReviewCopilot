"""MEDLINE / PubMed (.nbib) reader and writer. Port of Reflib's modules/medline.js (MIT).

Spec: https://www.nlm.nih.gov/bsd/mms/medlineelements.html
Fields beginning with `medline` are non-standard but kept so a record survives a
round trip back to MEDLINE format.
"""

import re

# (reflib field, MEDLINE tag, options)
FIELDS = [
    ("medlinePMID", "PMID", dict(sort=0)),
    ("medlineOwner", "OWN", dict(sort=1)),
    ("medlineStatus", "STAT", dict(sort=2)),
    ("medlineDateRevised", "DR", dict(sort=3)),
    ("medlineISSN", "IS", dict(sort=4, repeat=True, array=True)),
    ("date", "DP", dict(sort=5)),
    ("title", "TI", dict(sort=6, trim_dot=True)),
    ("medlineLocationID", "LID", dict(sort=7, repeat=True, array=True)),
    ("abstract", "AB", dict(sort=8)),
    ("medlineCopyright", "CI", dict(sort=7)),
    ("medlineAuthorsFull", "FAU", dict(sort=10, skip=True, array=True)),
    ("medlineAuthorsShort", "AU", dict(sort=10, skip=True, array=True)),
    ("medlineAuthorsAffiliation", "AD", dict(sort=10, skip=True, array=True)),
    ("medlineAuthorsId", "AUID", dict(sort=10, skip=True, array=True)),
    ("language", "LA", dict(sort=11)),
    ("medlineGrantNumber", "GR", dict(sort=12)),
    ("type", "PT", dict(sort=14, array=True)),
    ("medlineDateElectronicPublication", "DEP", dict(sort=15)),
    ("medlinePlace", "PL", dict(sort=16)),
    ("medlineJournalShort", "TA", dict(sort=17)),
    ("medlineJournalFull", "JT", dict(sort=18)),
    ("medlineNLMID", "JID", dict(sort=19)),
    ("medlineSubset", "SB", dict(sort=20)),
    ("medlineOwnerOtherTerm", "OTO", dict(sort=21)),
    ("keywords", "OT", dict(sort=22, repeat=True, array=True)),
    ("medlineEntrezDate", "EDAT", dict(sort=23)),
    ("medlineDateMesh", "MHDA", dict(sort=24)),
    ("medlinePublicationHistoryStatus", "PHST", dict(sort=25, repeat=True, array=True)),
    ("medlineArticleID", "AID", dict(sort=26, repeat=True, array=True)),
    ("medlineStatusPublication", "PST", dict(sort=27)),
    ("medlineSource", "SO", dict(sort=27)),
    ("notes", "GN", dict(sort=28, repeat=True, array=True)),
    ("isbn", "ISBN", {}), ("volume", "VI", {}), ("medlineVolumeTitle", "VTI", {}), ("pages", "PG", {}),
    ("medlineInvestigatorAffiliation", "IRAD", {}), ("medlineInvestigatorName", "IR", {}),
    ("medlineInvestigatorNameFull", "FIR", {}), ("medlineTitleBook", "BTI", {}),
    ("medlineTitleCollection", "CTI", {}), ("medlineConflictOfInterestStatement", "COIS", {}),
    ("medlineCorporateAuthor", "CN", {}), ("medlineDateCreate", "CRDT", {}),
    ("medlineDateCreated", "DA", {}), ("medlineDateCompleted", "DCOM", {}), ("medlineEdition", "EN", {}),
    ("medlineEditor", "ED", {}), ("medlineEditorFull", "FED", {}), ("medlineGeneSymbol", "GS", {}),
    ("number", "IP", {}), ("medlineManuscriptID", "MID", {}),
    ("medlineMeshTerms", "MH", dict(repeat=True, array=True)), ("medlineReferenceCount", "RF", {}),
    ("medlineAbstractOther", "OAB", {}), ("medlineCopyrightOther", "OCI", {}), ("medlineIDOther", "OID", {}),
    ("medlinePersonalName", "PS", {}), ("medlinePersonalNameFull", "FPS", {}),
    ("medlinePublishingModel", "PUBM", {}), ("medlinePubMedCentralID", "PMC", {}),
    ("medlinePubMedCentralRelease", "PMCR", {}), ("medlineRegistryNumber", "RN", dict(repeat=True, array=True)),
    ("medlineSubstanceName", "NM", {}), ("medlineSecondarySource", "SI", dict(repeat=True, array=True)),
    ("medlineSpaceFlightMission", "SFM", {}), ("medlineTitleTransliterated", "TT", dict(sort=6)),
]
RAW = {raw: (rl, opt) for rl, raw, opt in FIELDS}
OUTPUT = sorted(FIELDS, key=lambda f: f[2].get("sort", 1000))

# Publication types: preferred translations first. Types without a Reflib
# equivalent are kept in `medlineTypeSecondary`.
TYPES = [
    ("Blog", "blog"), ("Case Reports", "case"), ("Catalog", "catalog"), ("Chart", "chartOrTable"),
    ("Database", "aggregatedDatabase"), ("Dataset", "dataset"), ("Dictionary", "dictionary"),
    ("Encyclopedia", "encyclopedia"), ("Journal Article", "journalArticle"),
    ("Legal Case", "legalRuleOrRegulation"), ("Letter", "personalCommunication"), ("Manuscript", "manuscript"),
    ("Map", "map"), ("Newspaper Article", "newspaperArticle"), ("Patent", "patent"), ("Preprint", "unpublished"),
    ("Tables", "chartOrTable"), ("Technical Report", "report"), ("unknown", "unknown"),
    ("Unpublished Work", "unpublished"), ("Video-Audio Media", "audioVisualMaterial"), ("Web Archive", "web"),
    ("Address", "personalCommunication"), ("Advertisement", "audioVisualMaterial"), ("Almanac", "book"),
    ("Anecdotes", "blog"), ("Animation", "filmOrBroadcast"), ("Annual Report", "report"),
    ("Aphorisms and Proverbs", "pamphlet"), ("Architectural Drawing", "figure"), ("Autobiography", "book"),
    ("Bibliography", "catalog"), ("Biobibliography", "book"), ("Biography", "book"),
    ("Book Illustrations", "audioVisualMaterial"), ("Book Review", "magazineArticle"), ("Caricature", "artwork"),
    ("Cartoon", "audioVisualMaterial"), ("Catalog, Bookseller", "catalog"), ("Catalog, Commercial", "catalog"),
    ("Catalog, Drug", "catalog"), ("Catalog, Publisher", "catalog"), ("Catalog, Union", "catalog"),
    ("Chronology", "book"), ("Classical Article", "classicalWork"), ("Clinical Conference", "conferenceProceedings"),
    ("Clinical Study", "dataset"), ("Clinical Trial, Phase III", "dataset"), ("Clinical Trial, Phase II", "dataset"),
    ("Clinical Trial, Phase I", "dataset"), ("Clinical Trial, Phase IV", "dataset"),
    ("Clinical Trial Protocol", "dataset"), ("Clinical Trial", "dataset"), ("Clinical Trial, Veterinary", "dataset"),
    ("Consensus Development Conference, NIH", "conferenceProceedings"),
    ("Consensus Development Conference", "conferenceProceedings"),
    ("Corrected and Republished Article", "journalArticle"), ("Dictionary, Chemical", "dictionary"),
    ("Dictionary, Classical", "dictionary"), ("Dictionary, Dental", "dictionary"), ("Dictionary, Medical", "dictionary"),
    ("Dictionary, Pharmaceutic", "dictionary"), ("Dictionary, Polyglot", "dictionary"),
    ("Documentaries and Factual Films", "filmOrBroadcast"), ("Drawing", "audioVisualMaterial"),
    ("Ephemera", "artwork"), ("Eulogy", "personalCommunication"), ("Formulary, Dental", "dataset"),
    ("Formulary, Homeopathic", "dataset"), ("Formulary, Hospital", "dataset"), ("Formulary", "dataset"),
    ("Funeral Sermon", "personalCommunication"), ("Government Publication", "governmentDocument"),
    ("Graphic Novel", "artwork"), ("Historical Article", "ancientText"), ("Incunabula", "ancientText"),
    ("Instructional Film and Video", "filmOrBroadcast"), ("Introductory Journal Article", "journalArticle"),
    ("Legislation", "statute"), ("Manuscript, Medical", "manuscript"), ("Movable Books", "book"),
    ("News", "newspaperArticle"), ("Pharmacopoeia, Homeopathic", "book"), ("Pharmacopoeia", "book"),
    ("Photograph", "audioVisualMaterial"), ("Pictorial Work", "audioVisualMaterial"), ("Poetry", "artwork"),
    ("Portrait", "artwork"), ("Postcard", "audioVisualMaterial"), ("Poster", "audioVisualMaterial"),
    ("Public Service Announcement", "governmentDocument"),
    ("Research Support, N.I.H., Extramural", "grant"), ("Research Support, N.I.H., Intramural", "grant"),
    ("Research Support, Non-U.S. Gov't", "grant"), ("Research Support, U.S. Government", "grant"),
    ("Research Support, U.S. Gov't, Non-P.H.S.", "grant"), ("Research Support, U.S. Gov't, P.H.S.", "grant"),
    ("Resource Guide", "standard"), ("Retracted Publication", "journalArticle"),
    ("Retraction of Publication", "journalArticle"), ("Sermon", "journalArticle"), ("Statistics", "chartOrTable"),
    ("Study Guide", "standard"), ("Terminology", "catalog"), ("Textbook", "book"),
    ("Unedited Footage", "audioVisualMaterial"), ("Webcast", "web"), ("Wit and Humor", "artwork"),
]
RAW_TYPE = {raw: rl for raw, rl in TYPES}
RL_TYPE = {}
for raw, rl in TYPES:
    RL_TYPE.setdefault(rl, raw)

LINE_RE = re.compile(r"^\s*([A-Z]+?)\s*-\s*(.*)$", re.S)


def read(text, default_type="journalArticle", delimiter="\r", journal="long", reformat_authors=True):
    text = text.lstrip("﻿")
    refs = []
    for chunk in re.split(r"(?:\r\n|\n){2,}", text):
        if chunk.strip():
            ref = parse_ref(chunk, default_type, delimiter, journal, reformat_authors)
            if ref:
                refs.append(ref)
    return refs


def parse_ref(chunk, default_type="journalArticle", delimiter="\r", journal="long", reformat_authors=True):
    ref, last = {}, None
    for line in re.split(r"\r\n|\r|\n", chunk):
        m = LINE_RE.match(line)
        # Continuation lines are indented by 6 spaces
        if not m or line.startswith("      "):
            line = line.strip()
            if line and last:
                rl, opt = last
                if opt.get("array"):
                    ref[rl][-1] += " " + line  # wrapped continuation of the last array entry
                else:
                    ref[rl] += " " + line
            continue
        key, value = m.group(1), m.group(2)
        if key not in RAW:
            last = None
            continue
        rl, opt = RAW[key]
        if opt.get("array"):
            ref.setdefault(rl, []).append(value)
        else:
            ref[rl] = value
        last = (rl, opt)
    if not ref:
        return None
    if isinstance(ref.get("title"), str):
        ref["title"] = re.sub(r"\.$", "", ref["title"])

    # Type: first PT with a known translation; the rest go to medlineTypeSecondary
    raw_types = ref.get("type") or []
    primary = next((t for t in raw_types if RAW_TYPE.get(t)), None)
    secondary = [t for t in raw_types if t != primary]
    if secondary:
        ref["medlineTypeSecondary"] = secondary
    ref["type"] = RAW_TYPE[primary] if primary else default_type

    # Authors: AU (short) preferred, reformatted "Smith JA" -> "Smith, J. A."
    raw_authors = ref.get("medlineAuthorsShort") or ref.get("medlineAuthorsFull")
    if raw_authors:
        if reformat_authors:
            def fmt(a):
                m = re.match(r"^([\w-]+?) (\w+)$", a)
                return f"{m.group(1)}, " + " ".join(f"{i}." for i in m.group(2)) if m else a
            ref["authors"] = [fmt(a) for a in raw_authors]
        else:
            ref["authors"] = list(raw_authors)

    j = (ref.get("medlineJournalFull") or ref.get("medlineJournalShort")) if journal == "long" else \
        (ref.get("medlineJournalShort") or ref.get("medlineJournalFull"))
    if j:
        ref["journal"] = j
    if ref.get("medlineAuthorsAffiliation"):
        ref["address"] = delimiter.join(ref["medlineAuthorsAffiliation"])
    # DOI from AID / LID lines such as "10.1000/xyz [doi]" (all lines are checked)
    for v in (ref.get("medlineArticleID") or []) + (ref.get("medlineLocationID") or []):
        m = re.match(r"^\s*(\S+)\s+\[doi\]", v)
        if m:
            ref["doi"] = m.group(1)
            break
    if ref.get("date"):
        m = re.search(r"(\d{4})\b", ref["date"])
        if m:
            ref["year"] = m.group(1)
    if ref.get("medlinePMID"):
        ref.setdefault("accessionNum", ref["medlinePMID"])
    return ref


def write(refs, default_type="journalArticle", delimiter="\r"):
    out = []
    for x in refs:
        ref = {"type": default_type, "title": "<NO TITLE>", **x}
        if ref.get("journal") and not ref.get("medlineJournalFull") and not ref.get("medlineJournalShort"):
            ref["medlineJournalFull"] = ref["journal"]
            ref["medlineJournalShort"] = ref["journal"]
        if ref.get("doi") and not any("[doi]" in v for v in (ref.get("medlineArticleID") or [])):
            ref["medlineArticleID"] = list(ref.get("medlineArticleID") or []) + [f"{ref['doi']} [doi]"]
        # DP must carry the year: use the date if it has one, else "year [date]"
        if ref.get("year") and not re.search(r"\d{4}", str(ref.get("date") or "")):
            ref["date"] = f"{ref['year']} {ref['date']}" if ref.get("date") else str(ref["year"])
        if ref.get("accessionNum") and not ref.get("medlinePMID") and str(ref["accessionNum"]).isdigit():
            ref["medlinePMID"] = ref["accessionNum"]
        lines = []
        for rl, raw, opt in OUTPUT:
            v = ref.get(rl)
            if not v:
                continue
            tag = raw.ljust(4) + "- "
            if rl == "type":
                lines.append("PT  - " + RL_TYPE.get(v, RL_TYPE.get(default_type, "Journal Article")))
                lines.extend("PT  - " + t for t in ref.get("medlineTypeSecondary") or [])
            elif rl == "title":
                lines.append("TI  - " + str(v))
                full, short = ref.get("medlineAuthorsFull") or [], ref.get("medlineAuthorsShort") or []
                aff, ids = ref.get("medlineAuthorsAffiliation") or [], ref.get("medlineAuthorsId") or []
                for i, a in enumerate(ref.get("authors") or []):
                    lines.append(f"FAU - {full[i] if i < len(full) else a}")
                    if i < len(short):
                        lines.append(f"AU  - {short[i]}")
                    if i < len(aff):
                        lines.append(f"AD  - {aff[i]}")
                    if i < len(ids):
                        lines.append(f"AUID- {ids[i]}")
            elif opt.get("skip"):
                continue
            elif opt.get("repeat") and isinstance(v, list):
                lines.extend(tag + str(item) for item in v)
            elif isinstance(v, list):
                lines.append(tag + delimiter.join(v))
            else:
                lines.append(tag + str(v))
        out.append("\n".join(lines) + "\n")
    return "\n".join(out)
