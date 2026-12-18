"""Title/abstract and full-text screening logic (adapted from the original
AI_title_abstract_screening.py and AI_full_text_screening.py scripts)."""

import csv
import io
import json
import os
import re

from .frameworks import format_criteria, framework_name

DEFAULT_EXCLUSION_KEYWORDS = [
    "editorial", "letter", "guideline", "conference", "proceeding",
    "perspective", "congress", "meeting", "comment",
]

SYSTEM_PROMPT = ("You are an expert systematic reviewer who screens research articles "
                 "against eligibility criteria. You always answer with valid JSON only.")

INCLUSIVE_NOTE = (
    "Note: When evaluating each criterion, consider studies that may not precisely match "
    "every specific detail but are closely aligned with the overall intent and objectives "
    "of the research question. Studies that offer valuable insights or contribute "
    "meaningfully to the broader research context, even if not meeting every exact "
    "criterion, should be considered for inclusion. If unclear or uncertain, include the study."
)

csv.field_size_limit(2**31 - 1)

# pypdf logs a warning for every odd font or xref in real-world PDFs; keep
# only real errors so progress output (and agents reading stderr) stay clean.
import logging  # noqa: E402
logging.getLogger("pypdf").setLevel(logging.ERROR)


# ---------------------------------------------------------------- CSV input

def read_table(raw: bytes, filename: str = ""):
    """Parse an uploaded CSV/TSV into (columns, rows-as-dicts)."""
    text = None
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    sample = text[:20000]
    delimiter = "\t" if filename.lower().endswith((".tsv", ".txt")) or sample.count("\t") > sample.count(",") else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    columns = [c.strip() if c else "" for c in (reader.fieldnames or [])]
    rows = []
    for r in reader:
        rows.append({(k.strip() if k else ""): (v if isinstance(v, str) else "") for k, v in r.items()})
    if not columns:
        raise ValueError("The file has no header row.")
    return columns, rows


def read_records(raw: bytes, filename: str = ""):
    """Read any supported reference file. Returns (format_id, columns, rows, refs).

    CSV/TSV keep their own columns (refs is None). RIS, PubMed, EndNote, BibTeX and
    JSON files become one row per reference with standard columns (title, abstract,
    authors, year, journal, doi, ...); `refs` keeps the full references for export."""
    from . import references
    fmt = references.identify_format(filename, raw)
    if fmt in ("csv", "tsv"):
        columns, rows = read_table(raw, filename if fmt == "csv" else filename + ".tsv")
        return fmt, columns, rows, None
    refs = references.read(raw, fmt)
    if not refs:
        raise ValueError(f"No references found in this {references.FORMATS[fmt]['title']} file.")
    columns, rows = references.refs_to_rows(refs)
    return fmt, columns, rows, refs


def row_to_reference(row, cols):
    """Best-effort reference from a CSV row, for exporting screening results."""
    from . import references
    ref = references.read_table_refs(_rows_to_csv([row]))[0] if row else {}
    if cols.get("title") and row.get(cols["title"]):
        ref["title"] = row[cols["title"]]
    if cols.get("abstract") and row.get(cols["abstract"]):
        ref["abstract"] = row[cols["abstract"]]
    return references.fields.clean(ref)


def _rows_to_csv(rows):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


def guess_columns(columns):
    low = {c.lower(): c for c in columns}

    def pick(*names):
        for n in names:
            if n in low:
                return low[n]
        for n in names:
            for lc, c in low.items():
                if n in lc:
                    return c
        return ""

    return {
        "id": pick("id", "key", "recnumber", "record_id", "recordid", "pmid", "pubmed_id", "accessionnum", "covidence #"),
        "title": pick("title", "ti", "article title"),
        "abstract": pick("abstract", "ab", "abstract note"),
        "human": pick("human_decision", "decision", "screening_decision"),
    }


# ----------------------------------------------------------------- records

def build_ta_records(rows, cols, opts):
    """Return (to_screen, pre_excluded). Each record is a dict with id/title/abstract."""
    keywords = [k.strip().lower() for k in opts.get("exclusion_keywords", []) if k.strip()]
    min_words = int(opts.get("min_abstract_words", 10))
    max_words = int(opts.get("max_abstract_words", 700) or 0)
    to_screen, pre_excluded = [], []
    seen_ids = set()
    for i, row in enumerate(rows):
        rid = str(row.get(cols.get("id") or "", "") or "").strip() or str(i)
        if rid in seen_ids:
            rid = f"{rid}_{i}"
        seen_ids.add(rid)
        rec = {
            "row": i,
            "id": rid,
            "title": str(row.get(cols.get("title") or "", "") or "").strip(),
            "abstract": str(row.get(cols.get("abstract") or "", "") or "").strip(),
        }
        if cols.get("human"):
            rec["human"] = str(row.get(cols["human"], "") or "").strip()
        reason = None
        tl = rec["title"].lower()
        for kw in keywords:
            if kw in tl:
                reason = f"Title keyword '{kw}' (pre-AI title screening)"
                break
        wc = len(rec["abstract"].split())
        if reason is None and wc < min_words:
            reason = f"Empty or very short abstract (<{min_words} words)"
        if reason is None and max_words and wc > max_words:
            reason = f"Lengthy abstract (>{max_words} words)"
        if reason:
            rec["pre_ai_reason"] = reason
            pre_excluded.append(rec)
        else:
            to_screen.append(rec)
    return to_screen, pre_excluded


# ----------------------------------------------------------------- prompts

def _example(elements, id_key, id_value, extra=None):
    ex = {id_key: id_value}
    if extra:
        ex.update(extra)
    for key, _, label in elements:
        ex[key] = f"<{label.lower()} as reported in the article, or \"\" if not reported>"
    ex["Decision"] = "Include or Exclude"
    ex["Rationale"] = "<one short paragraph comparing each element with the targeted criteria>"
    return ex


TA_STAGE_NOTE = (
    "This is title/abstract screening: abstracts often omit details (e.g., the exact formulation, dose, "
    "setting, or every outcome measured) that are only checked later at full-text review. Exclude an article "
    "only when the title or abstract clearly shows that at least one criterion is NOT met. If a criterion "
    "cannot be confirmed from the abstract because the detail is not reported or is ambiguous, treat it as "
    "uncertain rather than as a failure, and include the article so the full text can be checked."
)


def _decision_rules(elements, opts, stage="ta"):
    n = len(elements)
    missing = int(opts.get("missing_threshold", 2) or 0)
    rules = []
    if missing and n > 2:
        rules.append(f"If {missing} or more of the {n} elements cannot be identified at all (for example, the "
                     f"record is not a research study), exclude the article.")
    if opts.get("inclusive", True):
        if stage == "ta":
            rules.append(TA_STAGE_NOTE)
        rules.append(INCLUSIVE_NOTE)
    return "\n".join(rules)


def ta_prompt(batch, elements, fw_key, criteria, opts):
    fw = framework_name(fw_key, elements)
    keys = ", ".join(f'"{k}"' for k, _, _ in elements)
    articles = [{"id": r["id"], "title": r["title"], "abstract": r["abstract"]} for r in batch]
    example = {"results": [_example(elements, "id", batch[0]["id"])]}
    return f"""Your task is to decide whether each of the following articles should be included or excluded from a systematic review, using the {fw} framework. For each article, first extract each element from the title and abstract, then compare the extracted elements with the targeted criteria. If an element cannot be extracted, use "" as its value.
{_decision_rules(elements, opts)}

Return ONLY a JSON object of the form {{"results": [...]}} with exactly one entry per article, in the same order, each with the keys "id", {keys}, "Decision", and "Rationale". "Decision" must be exactly "Include" or "Exclude". Copy each "id" exactly as given.

Example response format:
{json.dumps(example, indent=1, ensure_ascii=False)}

Articles (JSON, delimited by triple backticks):
```{json.dumps(articles, ensure_ascii=False)}```

Targeted criteria:
{format_criteria(elements, criteria, opts.get("additional_criteria", ""))}
"""


def ft_prompt(file_name, text, elements, fw_key, criteria, opts):
    fw = framework_name(fw_key, elements)
    keys = ", ".join(f'"{k}"' for k, _, _ in elements)
    example = _example(elements, "file_name", file_name, {"title": "<article title>"})
    return f"""Your task is to decide whether the following article should be included or excluded from a systematic review based on its full text, using the {fw} framework. First extract each element from the full text, then compare the extracted elements with the targeted criteria. If an element cannot be extracted, use "" as its value.
{_decision_rules(elements, opts, stage="ft")}

Return ONLY a JSON object with the keys "file_name", "title", {keys}, "Decision", and "Rationale". "Decision" must be exactly "Include" or "Exclude".

Example response format:
{json.dumps(example, indent=1, ensure_ascii=False)}

Article file name: {file_name}
Full text (delimited by triple backticks):
```{text}```

Targeted criteria:
{format_criteria(elements, criteria, opts.get("additional_criteria", ""))}
"""


CHECK_NOTE = (
    "You cannot see the articles themselves. Another reviewer (reviewer 1) has already read each article, "
    "extracted the {fw} elements and made a decision with a rationale. Using ONLY the extracted elements, "
    "reviewer 1's decision and rationale, and the targeted criteria, make your own decision for each article. "
    "Reviewer 1 may have misread a criterion, been too strict or too lenient, or drawn a conclusion that the "
    "extracted elements do not support; check the reasoning against the criteria rather than copying the decision. "
    "An element given as \"\" was not reported in the {source}."
)


def check_prompt(items, elements, fw_key, criteria, opts, stage="ta"):
    """Second reviewer in 'check' mode: judges reviewer 1's extraction and decision, without the article text.

    items: [{"id": ..., "elements": {key: value}, "decision": ..., "rationale": ...}]"""
    fw = framework_name(fw_key, elements)
    source = "title/abstract" if stage == "ta" else "full text"
    arts = []
    for it in items:
        a = {"id": it["id"]}
        for key, _, label in elements:
            a[label] = it["elements"].get(key, "")
        a["Reviewer 1 decision"] = it.get("decision", "")
        a["Reviewer 1 rationale"] = it.get("rationale", "")
        arts.append(a)
    example = {"results": [{"id": items[0]["id"], "Decision": "Include or Exclude",
                            "Rationale": "<one short paragraph: does the evidence meet each criterion, and do you agree with reviewer 1?>"}]}
    return f"""Your task is to decide whether each of the following articles should be included or excluded from a systematic review at the {source} screening stage, using the {fw} framework.
{CHECK_NOTE.format(fw=fw, source=source)}
{_decision_rules(elements, opts, stage=stage)}

Return ONLY a JSON object of the form {{"results": [...]}} with exactly one entry per article, in the same order, each with the keys "id", "Decision", and "Rationale". "Decision" must be exactly "Include" or "Exclude". Copy each "id" exactly as given.

Example response format:
{json.dumps(example, indent=1, ensure_ascii=False)}

Reviewer 1's extraction and decision for each article (JSON, delimited by triple backticks):
```{json.dumps(arts, ensure_ascii=False)}```

Targeted criteria:
{format_criteria(elements, criteria, opts.get("additional_criteria", ""))}
"""


# ----------------------------------------------------------------- parsing

def parse_json_response(text):
    """Extract a JSON value from a model response (tolerates code fences/prose)."""
    t = (text or "").strip()
    t = re.sub(r"^```(?:json)?\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass
    # fall back to the outermost {...} or [...]
    starts = [i for i in (t.find("{"), t.find("[")) if i >= 0]
    if not starts:
        raise ValueError("No JSON found in the model response.")
    start = min(starts)
    end = max(t.rfind("}"), t.rfind("]"))
    return json.loads(t[start:end + 1])


def normalize_decision(value):
    v = str(value or "").strip().lower()
    if v.startswith("incl"):
        return "Include"
    if v.startswith("excl"):
        return "Exclude"
    return str(value or "").strip() or "Unclear"


def results_list(parsed):
    if isinstance(parsed, dict):
        for k in ("results", "articles", "data", "items"):
            if isinstance(parsed.get(k), list):
                return parsed[k]
        return [parsed]
    if isinstance(parsed, list):
        return parsed
    raise ValueError("Unexpected JSON shape.")


# --------------------------------------------------------------- full text

def _clean_pdf_text(text):
    text = text.replace("\x00", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_pdf_text(path):
    from pypdf import PdfReader
    reader = PdfReader(path)
    parts = []
    for page in reader.pages:
        try:
            parts.append(page.extract_text() or "")
        except Exception:
            parts.append("")
    return _clean_pdf_text("\n".join(parts)), len(reader.pages)


REF_HEADING = re.compile(r"\n\s*(references|bibliography|literature cited|reference list)\s*\n", re.I)


def strip_references(text):
    """Drop the reference list if a heading appears in the last 60% of the text."""
    matches = list(REF_HEADING.finditer(text))
    if matches:
        m = matches[-1]
        if m.start() > 0.4 * len(text):
            return text[:m.start()].rstrip(), True
    return text, False


DUP_PATTERN = re.compile(r"^(.*) \(\d+\)\.pdf$", re.I)


def collect_pdfs(folder, problems=None):
    """All PDFs under a folder (recursive), skipping 'name (1).pdf' duplicates.
    Unreadable subfolders are reported in ``problems`` instead of being skipped silently."""
    found = []

    def onerror(e):
        if problems is not None:
            problems.append(f"{getattr(e, 'filename', '')}: {e.strerror or e}")

    for root, _, files in os.walk(folder, onerror=onerror):
        for f in sorted(files):
            if f.lower().endswith(".pdf") and not f.startswith("._"):
                found.append(os.path.join(root, f))
    seen, unique = set(), []
    # originals first so that "x (1).pdf" is treated as the duplicate
    for path in sorted(found, key=lambda p: (DUP_PATTERN.match(os.path.basename(p)) is not None, p)):
        name = os.path.basename(path)
        m = DUP_PATTERN.match(name)
        base = (m.group(1) + ".pdf") if m else name
        if base.lower() in seen:
            continue
        seen.add(base.lower())
        unique.append(path)
    return unique


def prepare_full_text(path, opts):
    text, pages = extract_pdf_text(path)
    notes = []
    if opts.get("strip_references", True):
        text, stripped = strip_references(text)
        if stripped:
            notes.append("reference list removed")
    max_chars = int(opts.get("max_chars", 0) or 0)
    if max_chars and len(text) > max_chars:
        text = text[:max_chars]
        notes.append(f"truncated to {max_chars:,} characters")
    if len(text.split()) < 50:
        notes.append("little or no extractable text (scanned PDF?)")
    return text, pages, notes
