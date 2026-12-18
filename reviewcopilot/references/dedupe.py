"""Reference deduplication, adapted from the Systematic Review Accelerator.

Decision rules are a port of `sra-dedupe` (github.com/CREBP/sra-dedupe, MIT) and the
author check of `compare-names` (MIT); the keep-first-and-merge step follows SRA2's
library-dedupe task (github.com/IEBH/SRA2, MIT).

Two records are compared in stages, stopping at the first stage that decides:

1. Either title missing                                  -> not a duplicate
2. year / pages / volume / number / isbn present on both,
   numeric, but different                                -> not a duplicate
3. Both have a DOI                                       -> duplicate if the DOIs match
4. Four-digit years mentioned in the titles differ       -> not a duplicate
5. Both have a clean numeric ISBN/ISSN                   -> duplicate if equal AND titles match
6. Titles match (exact, or Jaro-Winkler >= 0.9 and
   Levenshtein <= 10) AND authors match                  -> duplicate
   otherwise                                             -> not a duplicate

SRA compares every pair. Here candidate pairs are first found with a fast
Levenshtein search (every pair that can pass stage 5 or 6 has lowercase titles within
10 edits) plus pairs sharing a DOI (stage 3), then each candidate gets the full
decision above, so the outcome is the same as an all-pairs comparison.

The first record of each duplicate group (in import order) is kept. It is filled in
with any field only a duplicate has; differing values are listed as conflicts for
review, never silently overwritten.

Differences from the JavaScript originals (bug fixes):
- DOIs are compared case-insensitively (DOIs are case-insensitive by definition).
- In the author check, "initial vs full name" now requires the same first letter, and
  every author pair up to the shorter list is checked (the original stopped after the
  first author that needed a part-by-part comparison).
- Punctuation noise is stripped from the whole author name, not just its first run.

Like the original, the author check is lenient (two names within 9 edits count as the
same person), so the title is usually decisive. `strict_authors=True` (optional, off
by default) additionally requires the first authors' surnames to match.

Extension (on by default, `doi_sanity_check`): conference supplements often give every
abstract in an issue the same DOI, which makes SRA merge unrelated abstracts. A shared
DOI is therefore not treated as a duplicate when the titles are very different
(token-set similarity below 50%), or clearly different (below 80%) with different
first authors.
"""

import re
from collections import Counter, defaultdict

from rapidfuzz import fuzz
from rapidfuzz.distance import JaroWinkler, Levenshtein

from .fields import get_doi

DEFAULTS = {
    "jaro_winkler_min": 0.9,   # natural.JaroWinklerDistance threshold
    "levenshtein_max": 10,     # natural.LevenshteinDistance threshold
    "match_doi": True,         # turn off if DOIs create false positives
    "match_isbn": True,        # turn off for collected works sharing an ISBN
    "strict_authors": False,   # extension: also require the first authors' surnames to match
    "doi_sanity_check": True,  # extension: a shared DOI is not enough when authors AND titles clearly differ
}
MERGE_SKIP = {"recNumber", "duplicateData", "status", "_source", "_index"}

_LOOKS_NUMERIC = re.compile(r"^[0-9.\-]+$")


def get_numeric(val):
    if isinstance(val, (int, float)):
        return int(val)
    if val is None:
        return False
    s = str(val)
    if _LOOKS_NUMERIC.match(s):
        digits = re.sub(r"[^0-9]+", "", s)
        return int(digits) if digits else False
    return False


def compare_title(t1, t2, s=DEFAULTS):
    if not t1 or not t2:
        return False
    if t1 == t2:
        return True
    a, b = t1.lower(), t2.lower()
    return JaroWinkler.similarity(a, b) >= s["jaro_winkler_min"] and Levenshtein.distance(a, b) <= s["levenshtein_max"]


# ------------------------------------------------------------ authors

def _strip_noise(a):
    a = re.sub(r"[^a-z0-9]+", " ", a, flags=re.I)
    return re.sub(r" (the|a) ", " ", a)


def _fuzzy(a, b, tolerance=None):
    if a == b:
        return True
    a2, b2 = _strip_noise(a).lower()[:255], _strip_noise(b).lower()[:255]
    d = Levenshtein.distance(a2, b2)
    return d < 10 if tolerance is None else d <= tolerance


def _split_author(a):
    parts = [p for p in re.split(r"\s*[,.\s]\s*", a) if p]
    return [p for p in parts if not re.match(r"^[0-9]+(st|nd|rd|th)$", p)]


def compare_names(a, b):
    """True if two author lists look like the same people (lenient, as in compare-names)."""
    a = a if isinstance(a, list) else [x for x in re.split(r"\s*;\s*", a or "") if x]
    b = b if isinstance(b, list) else [x for x in re.split(r"\s*;\s*", b or "") if x]
    for x, y in zip(a, b):
        if _fuzzy(x, y):
            continue
        xa, ya = _split_author(x), _split_author(y)
        limit = min(len(xa), len(ya))
        matches = 0
        for n in range(limit):
            p, q = xa[n].lower(), ya[n].lower()
            if (p == q or (len(p) == 1 and q[:1] == p) or (len(q) == 1 and p[:1] == q)
                    or (len(p) > 1 and len(q) > 1 and _fuzzy(p, q, 3))):
                matches += 1
        if matches < limit:
            return False
    return True


def _surname(a):
    a = (a or "").strip()
    if "," in a:
        return re.sub(r"[^a-z]", "", a.split(",")[0].lower())
    parts = a.split()
    # "Smith JA" (MEDLINE) -> Smith; "John Smith" -> Smith
    if len(parts) > 1 and parts[-1].isupper() and len(parts[-1]) <= 3:
        return re.sub(r"[^a-z]", "", parts[0].lower())
    return re.sub(r"[^a-z]", "", parts[-1].lower()) if parts else ""


def _same_first_surname(a, b):
    if not a or not b:
        return True  # nothing to compare
    return _surname(a[0]) == _surname(b[0])


# ------------------------------------------------------------ compare

def compare(r1, r2, s=DEFAULTS):
    """Return (is_duplicate, reason) for two references (sra-dedupe `compare`)."""
    if not r1.get("title") or not r2.get("title"):
        return False, "missing title"
    for f in ("year", "pages", "volume", "number", "isbn"):
        if r1.get(f) and r2.get(f):
            n1, n2 = get_numeric(r1[f]), get_numeric(r2[f])
            if n1 is not False and n2 is not False and n1 != n2:
                return False, f
    if s["match_doi"]:
        d1, d2 = get_doi(r1), get_doi(r2)
        if d1 and d2:
            if d1.lower() != d2.lower():
                return False, "doi"
            # Conference supplements often give every abstract the same DOI; SRA would merge them.
            if s.get("doi_sanity_check", True):
                sim = fuzz.token_set_ratio(r1["title"].lower(), r2["title"].lower())
                diff_authors = bool(r1.get("authors") and r2.get("authors")) and \
                    not _same_first_surname(r1["authors"], r2["authors"])
                if sim < 50 or (sim < 80 and diff_authors):
                    return False, "shared DOI, different paper"
            return True, "doi"
    y1 = re.findall(r"\b([0-9]{4})\b", r1["title"])
    y2 = re.findall(r"\b([0-9]{4})\b", r2["title"])
    if (y1 or y2) and len(set(y1) & set(y2)) != max(len(y1), len(y2)):
        return False, "year in title"
    if s["match_isbn"]:
        i1, i2 = get_numeric(r1.get("isbn")), get_numeric(r2.get("isbn"))
        if i1 is not False and i2 is not False:
            if i1 == i2:
                return compare_title(r1["title"], r2["title"], s), "isbn+title"
            return False, "isbn"
    if compare_title(r1["title"], r2["title"], s) and compare_names(r1.get("authors") or [], r2.get("authors") or []):
        if s.get("strict_authors") and not _same_first_surname(r1.get("authors"), r2.get("authors")):
            return False, "first author"
        return True, "title+authors"
    return False, "exhausted"


# ------------------------------------------------------------ candidates

def candidate_pairs(refs, s=DEFAULTS, progress=None):
    """All index pairs (i<j) that could be duplicates: same DOI, or titles within N edits."""
    import numpy as np
    from rapidfuzz import process

    pairs = set()
    if s["match_doi"]:
        by_doi = defaultdict(list)
        for i, r in enumerate(refs):
            d = get_doi(r)
            if d:
                by_doi[d.lower()].append(i)
        for idx in by_doi.values():
            for a in range(len(idx)):
                for b in range(a + 1, len(idx)):
                    pairs.add((idx[a], idx[b]))

    titled = [i for i, r in enumerate(refs) if r.get("title")]
    titles = [refs[i]["title"].lower() for i in titled]
    n = len(titles)
    if n > 1:
        cutoff = int(s["levenshtein_max"])
        chunk = max(1, min(n, 20_000_000 // max(n, 1)))
        for start in range(0, n, chunk):
            block = process.cdist(titles[start:start + chunk], titles, scorer=Levenshtein.distance,
                                  score_cutoff=cutoff, dtype=np.uint8, workers=-1)
            rows, cols = np.nonzero(block <= cutoff)
            for r, c in zip(rows.tolist(), cols.tolist()):
                i, j = titled[start + r], titled[c]
                if i < j:
                    pairs.add((i, j))
            if progress:
                progress(min(start + chunk, n), n)
    return sorted(pairs)


# ------------------------------------------------------------ main entry

def find_duplicates(refs, settings=None, progress=None):
    """Return confirmed duplicate pairs: [(i, j, reason)] with i < j."""
    s = {**DEFAULTS, **(settings or {})}
    found = []
    for i, j in candidate_pairs(refs, s, progress):
        ok, reason = compare(refs[i], refs[j], s)
        if ok:
            found.append((i, j, reason))
    return found


def group(refs, pairs, keep_separate=()):
    """Cluster duplicate pairs; the earliest record in each cluster is kept."""
    keep_separate = set(keep_separate)
    parent = list(range(len(refs)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    used = []
    for i, j, reason in pairs:
        if i in keep_separate or j in keep_separate:
            continue
        a, b = find(i), find(j)
        if a != b:
            parent[max(a, b)] = min(a, b)
        used.append((i, j, reason))
    members = defaultdict(list)
    for i in range(len(refs)):
        members[find(i)].append(i)
    reason_of = {}
    for i, j, reason in used:
        reason_of.setdefault(j, (i, reason))
        reason_of.setdefault(i, (j, reason))
    groups = []
    for root, idx in members.items():
        if len(idx) < 2:
            continue
        keep = min(idx)
        dups = []
        for d in sorted(x for x in idx if x != keep):
            partner, reason = reason_of.get(d, (keep, "linked"))
            dups.append({"index": d, "matched_with": partner, "reason": reason})
        groups.append({"keep": keep, "duplicates": dups})
    groups.sort(key=lambda g: g["keep"])
    return groups


def merge(master, dupe):
    """SRA2 merge: fill fields the master lacks; return conflicting values from the duplicate."""
    conflicts = {}
    for k in set(master) | set(dupe):
        if k in MERGE_SKIP or k.startswith("_"):
            continue
        mv, dv = master.get(k), dupe.get(k)
        if mv and not dv:
            continue
        if dv and not mv:
            master[k] = dv
        elif mv != dv:
            conflicts[k] = dv
    return conflicts


def deduplicate(refs, settings=None, keep_separate=(), pairs=None, progress=None):
    """Full pipeline. Returns a dict with the unique library, groups and a summary."""
    if pairs is None:
        pairs = find_duplicates(refs, settings, progress)
    groups = group(refs, pairs, keep_separate)
    dropped = set()
    merged = {}
    for g in groups:
        master = dict(refs[g["keep"]])
        for d in g["duplicates"]:
            d["conflicts"] = merge(master, refs[d["index"]])
            dropped.add(d["index"])
        merged[g["keep"]] = master
    unique = [merged.get(i, refs[i]) for i in range(len(refs)) if i not in dropped]
    reasons = Counter(d["reason"] for g in groups for d in g["duplicates"])
    return {
        "n_input": len(refs), "n_unique": len(unique), "n_duplicates": len(dropped),
        "by_reason": dict(reasons), "pairs": pairs, "groups": groups, "unique": unique,
        "unique_indices": [i for i in range(len(refs)) if i not in dropped],
    }
