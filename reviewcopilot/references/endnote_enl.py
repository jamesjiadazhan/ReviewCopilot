"""EndNote library reader/writer (.enl SQLite database, .enlx zip bundle).
Port of Reflib's modules/endnoteEnl.js and endnoteEnlX.js (MIT).

Writing .enl creates the `refs` table EndNote uses, exactly as Reflib does. EndNote
X9/20+ opens such files, but EndNote XML or RIS remain the most portable way to
hand a library back to EndNote.
"""

import io
import os
import sqlite3
import tempfile
import zipfile

REF_TYPES = ["journalArticle", "book", "thesis", "conferenceProceedings", "personalCommunication",
             "newspaperArticle", "computerProgram", "bookSection", "magazineArticle", "editedBook", "report",
             "map", "audioVisualMaterial", "artwork", "patent", "web", "bill", "case", "hearing", "statute",
             "generic", "catalog", "figure", "chartOrTable", "equation", "filmOrBroadcast", "manuscript",
             "classicalWork", "ancientText", "dictionary", "encyclopedia", "grant", "onlineDatabase",
             "governmentDocument", "legalRuleOrRegulation", "unpublished", "onlineMultimedia", "conferencePaper",
             "electronicArticle", "electronicBook", "aggregatedDatabase", "blog", "serial", "standard",
             "dataset", "music", "pamphlet", "electronicBookSection"]  # index = EndNote reference_type

LINES = {"authors", "keywords", "urls"}  # stored as \r-separated lines
COLUMNS = [  # (SQLite column, reflib field)
    ("author", "authors"), ("year", "year"), ("title", "title"), ("pages", "pages"),
    ("secondary_title", "journal"), ("volume", "volume"), ("number", "number"), ("edition", "edition"),
    ("keywords", "keywords"), ("type_of_work", "workType"), ("date", "date"), ("abstract", "abstract"),
    ("label", "label"), ("url", "urls"), ("notes", "notes"), ("isbn", "isbn"), ("custom_1", "custom1"),
    ("custom_2", "custom2"), ("custom_3", "custom3"), ("custom_4", "custom4"),
    ("accession_number", "accessionNum"), ("short_title", "titleShort"), ("custom_5", "custom5"),
    ("custom_6", "custom6"), ("section", "section"), ("original_publication", "originalPublication"),
    ("author_address", "address"), ("caption", "caption"), ("custom_7", "custom7"),
    ("electronic_resource_number", "doi"), ("name_of_database", "database"),
    ("database_provider", "databaseProvider"), ("research_notes", "researchNotes"), ("language", "language"),
    ("access_date", "accessDate"), ("publisher", "publisher"), ("place_published", "city"),
]

BASE_SQL = (
    'CREATE TABLE refs(id INTEGER PRIMARY KEY AUTOINCREMENT,trash_state INTEGER NOT NULL DEFAULT 0,'
    'text_styles TEXT NOT NULL DEFAULT "",reference_type INTEGER NOT NULL DEFAULT 0,author TEXT NOT NULL DEFAULT "",'
    'year TEXT NOT NULL DEFAULT "",title TEXT NOT NULL DEFAULT "",pages TEXT NOT NULL DEFAULT "",'
    'secondary_title TEXT NOT NULL DEFAULT "",volume TEXT NOT NULL DEFAULT "",number TEXT NOT NULL DEFAULT "",'
    'number_of_volumes TEXT NOT NULL DEFAULT "",secondary_author TEXT NOT NULL DEFAULT "",'
    'place_published TEXT NOT NULL DEFAULT "",publisher TEXT NOT NULL DEFAULT "",'
    'subsidiary_author TEXT NOT NULL DEFAULT "",edition TEXT NOT NULL DEFAULT "",keywords TEXT NOT NULL DEFAULT "",'
    'type_of_work TEXT NOT NULL DEFAULT "",date TEXT NOT NULL DEFAULT "",abstract TEXT NOT NULL DEFAULT "",'
    'label TEXT NOT NULL DEFAULT "",url TEXT NOT NULL DEFAULT "",tertiary_title TEXT NOT NULL DEFAULT "",'
    'tertiary_author TEXT NOT NULL DEFAULT "",notes TEXT NOT NULL DEFAULT "",isbn TEXT NOT NULL DEFAULT "",'
    'custom_1 TEXT NOT NULL DEFAULT "",custom_2 TEXT NOT NULL DEFAULT "",custom_3 TEXT NOT NULL DEFAULT "",'
    'custom_4 TEXT NOT NULL DEFAULT "",alternate_title TEXT NOT NULL DEFAULT "",'
    'accession_number TEXT NOT NULL DEFAULT "",call_number TEXT NOT NULL DEFAULT "",'
    'short_title TEXT NOT NULL DEFAULT "",custom_5 TEXT NOT NULL DEFAULT "",custom_6 TEXT NOT NULL DEFAULT "",'
    'section TEXT NOT NULL DEFAULT "",original_publication TEXT NOT NULL DEFAULT "",'
    'reprint_edition TEXT NOT NULL DEFAULT "",reviewed_item TEXT NOT NULL DEFAULT "",'
    'author_address TEXT NOT NULL DEFAULT "",caption TEXT NOT NULL DEFAULT "",custom_7 TEXT NOT NULL DEFAULT "",'
    'electronic_resource_number TEXT NOT NULL DEFAULT "",translated_author TEXT NOT NULL DEFAULT "",'
    'translated_title TEXT NOT NULL DEFAULT "",name_of_database TEXT NOT NULL DEFAULT "",'
    'database_provider TEXT NOT NULL DEFAULT "",research_notes TEXT NOT NULL DEFAULT "",'
    'language TEXT NOT NULL DEFAULT "",access_date TEXT NOT NULL DEFAULT "",'
    'last_modified_date TEXT NOT NULL DEFAULT "",record_properties TEXT NOT NULL DEFAULT "",'
    'added_to_library INTEGER NOT NULL DEFAULT 0,record_last_updated INTEGER NOT NULL DEFAULT 0,'
    'reserved3 INTEGER NOT NULL DEFAULT 0,fulltext_downloads TEXT NOT NULL DEFAULT "",'
    'read_status TEXT NOT NULL DEFAULT "",rating TEXT NOT NULL DEFAULT "",reserved7 TEXT NOT NULL DEFAULT "",'
    'reserved8 TEXT NOT NULL DEFAULT "",reserved9 TEXT NOT NULL DEFAULT "",reserved10 TEXT NOT NULL DEFAULT "")'
)


def _split(v):
    return [x.strip() for x in str(v).replace("\r\n", "\r").replace("\n", "\r").split("\r") if x.strip()]


def read_enl(data):
    """`data`: bytes of an .enl (SQLite) file."""
    with tempfile.NamedTemporaryFile(suffix=".enl", delete=False) as f:
        f.write(data)
        path = f.name
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        have = {r[1] for r in con.execute("PRAGMA table_info(refs)")}
        if not have:
            raise ValueError("This .enl file has no 'refs' table (is it an EndNote library?)")
        where = " WHERE trash_state = 0" if "trash_state" in have else ""
        refs = []
        for row in con.execute(f"SELECT * FROM refs{where} ORDER BY id"):
            ref = {"recNumber": str(row["id"])}
            rt = row["reference_type"] if "reference_type" in have else 0
            ref["type"] = REF_TYPES[rt] if isinstance(rt, int) and 0 <= rt < len(REF_TYPES) else "journalArticle"
            for col, rl in COLUMNS:
                if col in have and row[col] not in (None, ""):
                    ref[rl] = _split(row[col]) if rl in LINES else str(row[col])
            refs.append(ref)
        con.close()
        return refs
    finally:
        os.unlink(path)


def read_enlx(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        name = next((n for n in z.namelist() if n.endswith("sdb/sdb.eni")), None) or \
               next((n for n in z.namelist() if n.lower().endswith(".enl")), None)
        if not name:
            raise ValueError('This .enlx file does not contain an "sdb/sdb.eni" database')
        return read_enl(z.read(name))


def write_enl(refs):
    with tempfile.NamedTemporaryFile(suffix=".enl", delete=False) as f:
        path = f.name
    os.unlink(path)
    try:
        con = sqlite3.connect(path)
        con.execute(BASE_SQL)
        cols = ["id", "reference_type"] + [c for c, _ in COLUMNS]
        for i, ref in enumerate(refs):
            rec = ref.get("recNumber")
            vals = [int(rec) if str(rec or "").isdigit() else i + 1,
                    REF_TYPES.index(ref["type"]) if ref.get("type") in REF_TYPES else 0]
            for _, rl in COLUMNS:
                v = ref.get(rl, "")
                vals.append("\r".join(v) if isinstance(v, list) else str(v or ""))
            try:
                con.execute(f"INSERT INTO refs ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", vals)
            except sqlite3.IntegrityError:  # duplicate recNumber -> let SQLite assign one
                con.execute(f"INSERT INTO refs ({','.join(cols[1:])}) VALUES ({','.join('?' * (len(cols) - 1))})",
                            vals[1:])
        con.commit()
        con.close()
        with open(path, "rb") as f:
            return f.read()
    finally:
        if os.path.exists(path):
            os.unlink(path)
