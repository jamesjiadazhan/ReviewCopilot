"""Tests for reference import/export and deduplication.

Run:  python -m unittest discover tests      (or: python -m pytest tests)
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from reviewcopilot import references as R  # noqa: E402
from reviewcopilot.references import dedupe as D  # noqa: E402

RIS = """TY  - JOUR
AU  - Asgary, S.
AU  - Keshvari, M.
TI  - Effect of fresh orange juice intake on physiological characteristics in healthy volunteers
JF  - ISRN Nutrition
PY  - 2014///
SP  - 405867
VL  - 2014
DO  - 10.1155/2014/405867
AB  - Background. Impaired endothelial function is a predictor of cardiovascular events.
KW  - orange juice
KW  - endothelial function
ER  -

TY  - CHAP
AU  - Smith, J. A.
TI  - A book chapter about juice
SP  - 123
EP  - 30
PY  - 2010
ER  -
"""

MEDLINE = """PMID- 25006513
OWN - NLM
DP  - 2014
TI  - Effect of fresh orange juice intake on physiological characteristics in
      healthy volunteers.
LID - 10.1155/2014/405867 [doi]
AB  - Background. Impaired endothelial function is a predictor of cardiovascular
      events.
FAU - Asgary, Sedigheh
AU  - Asgary S
FAU - Keshvari, Mahtab
AU  - Keshvari M
LA  - eng
PT  - Journal Article
TA  - ISRN Nutr
JT  - ISRN nutrition
AID - 405867 [pii]
AID - 10.1155/2014/405867 [doi]
"""

BIBTEX = """@article{RN12,
  author = {Asgary, S. and Keshvari, M.},
  title = {Effect of fresh orange juice intake on physiological characteristics in healthy volunteers},
  journal = {ISRN Nutrition},
  year = {2014},
  volume = {2014},
  doi = {10.1155/2014/405867},
  keywords = {orange juice, endothelial function},
  note = {50\\% of {Participants}}
}
@comment{ignored}
"""

ENDNOTE_XML = """<?xml version="1.0" encoding="UTF-8"?><xml><records><record>
<rec-number>7</rec-number><ref-type name="Journal Article">17</ref-type>
<contributors><authors><author><style face="normal">Asgary, S.</style></author>
<author><style face="normal">Keshvari, M.</style></author></authors></contributors>
<titles><title><style face="normal">Effect of fresh orange juice intake on </style><style face="italic">physiological</style><style face="normal"> characteristics in healthy volunteers</style></title>
<secondary-title><style>ISRN Nutrition</style></secondary-title></titles>
<dates><year><style>2014</style></year></dates>
<electronic-resource-num><style>10.1155/2014/405867</style></electronic-resource-num>
<keywords><keyword>orange juice</keyword></keywords>
</record></records></xml>"""

TITLE = "Effect of fresh orange juice intake on physiological characteristics in healthy volunteers"


class TestReading(unittest.TestCase):
    def test_identify(self):
        self.assertEqual(R.identify_format("x.txt", RIS.encode()), "ris")
        self.assertEqual(R.identify_format("x.txt", MEDLINE.encode()), "medline")
        self.assertEqual(R.identify_format("x.bib", b""), "bibtex")
        self.assertEqual(R.identify_format("export.xml", ENDNOTE_XML.encode()), "endnoteXml")
        self.assertEqual(R.identify_format("a.enl", b"SQLite format 3\x00..."), "endnoteEnl")

    def test_ris(self):
        refs = R.read(RIS, "ris")
        self.assertEqual(len(refs), 2)
        a, b = refs
        self.assertEqual(a["title"], TITLE)
        self.assertEqual(a["authors"], ["Asgary, S.", "Keshvari, M."])
        self.assertEqual(a["year"], "2014")            # "2014///" cleaned
        self.assertEqual(a["doi"], "10.1155/2014/405867")
        self.assertEqual(a["keywords"], ["orange juice", "endothelial function"])
        self.assertEqual(b["type"], "bookSection")
        self.assertEqual(b["pages"], "123-130")       # SP/EP joined, then abbreviated range expanded

    def test_medline(self):
        (a,) = R.read(MEDLINE, "medline")
        self.assertEqual(a["title"], TITLE)            # continuation joined, trailing dot removed
        self.assertEqual(a["authors"], ["Asgary, S.", "Keshvari, M."])
        self.assertEqual(a["doi"], "10.1155/2014/405867")  # found among several AID lines
        self.assertEqual(a["journal"], "ISRN nutrition")
        self.assertEqual(a["year"], "2014")
        self.assertEqual(a["accessionNum"], "25006513")

    def test_bibtex(self):
        (a,) = R.read(BIBTEX, "bibtex")
        self.assertEqual(a["recNumber"], "12")
        self.assertEqual(a["authors"], ["Asgary, S.", "Keshvari, M."])
        self.assertEqual(a["keywords"], ["orange juice", "endothelial function"])
        self.assertEqual(a["notes"], "50% of Participants")

    def test_endnote_xml(self):
        (a,) = R.read(ENDNOTE_XML, "endnoteXml")
        self.assertEqual(a["title"], TITLE)            # styled runs concatenated
        self.assertEqual(a["journal"], "ISRN Nutrition")
        self.assertEqual(a["type"], "journalArticle")
        self.assertEqual(a["recNumber"], "7")

    def test_round_trip_every_format(self):
        refs = R.read(RIS, "ris")
        for fmt, f in R.FORMATS.items():
            if not f["write"]:
                continue
            back = R.read(R.write(refs, fmt), fmt)
            self.assertEqual(len(back), 2, fmt)
            self.assertEqual(back[0]["title"], TITLE, fmt)
            self.assertEqual(back[0]["doi"], "10.1155/2014/405867", fmt)
            self.assertEqual(back[0]["year"], "2014", fmt)
            self.assertEqual(back[0]["authors"], ["Asgary, S.", "Keshvari, M."], fmt)


class TestDedupe(unittest.TestCase):
    A = {"title": "Orange juice and inflammation: a randomized trial", "authors": ["Smith, J. A.", "Jones, K."],
         "year": "2014", "pages": "123-130", "doi": "10.1016/j.nut.2014.01.002"}

    def no_doi(self, **kw):
        r = {k: v for k, v in self.A.items() if k != "doi"}
        r.update(kw)
        return r

    def test_rules(self):
        cases = [
            (self.no_doi(title="Orange Juice and Inflammation: A Randomized Trial."), True),
            ({**self.A, "title": "Completely different wording, same paper"}, False),  # same DOI but titles <50% alike
            ({**self.A, "doi": "10.1016/J.NUT.2014.01.002"}, True),
            ({**self.A, "doi": "10.1016/j.nut.2014.09.999"}, False),
            (self.no_doi(year="2015"), False),
            (self.no_doi(authors=["Smith JA", "Jones K"]), True),
            (self.no_doi(title=self.A["title"] + " 2014"), False),
            (self.no_doi(title=""), False),
        ]
        for other, expected in cases:
            base = self.A if "doi" in other else self.no_doi()
            self.assertEqual(D.compare(base, other)[0], expected, other)

    def test_shared_doi_similar_title_is_duplicate(self):
        other = {**self.A, "title": "Orange juice and inflammation - a randomised controlled trial"}
        self.assertEqual(D.compare(self.A, other), (True, "doi"))

    def test_original_sra_doi_rule_available(self):
        other = {**self.A, "title": "Completely different wording, same paper"}
        self.assertTrue(D.compare(self.A, other, {**D.DEFAULTS, "doi_sanity_check": False})[0])

    def test_strict_authors(self):
        other = self.no_doi(authors=["Brown, T.", "Jones, K."])
        self.assertTrue(D.compare(self.no_doi(), other)[0])  # SRA behaviour: lenient author check
        self.assertFalse(D.compare(self.no_doi(), other, {**D.DEFAULTS, "strict_authors": True})[0])

    def test_cross_format_library(self):
        refs = R.read(RIS, "ris") + R.read(MEDLINE, "medline") + R.read(BIBTEX, "bibtex") + R.read(ENDNOTE_XML, "endnoteXml")
        res = D.deduplicate(refs)
        self.assertEqual(res["n_input"], 5)
        self.assertEqual(res["n_unique"], 2)           # the orange-juice paper x4 + the book chapter
        g = res["groups"][0]
        self.assertEqual(g["keep"], 0)                 # first record (import order) is kept
        merged = res["unique"][0]
        self.assertIn("accessionNum", merged)          # filled in from the PubMed duplicate

    def test_keep_separate(self):
        refs = [dict(self.A), dict(self.A), dict(self.A)]
        pairs = D.find_duplicates(refs)
        self.assertEqual(D.deduplicate(refs, pairs=pairs)["n_unique"], 1)
        self.assertEqual(D.deduplicate(refs, pairs=pairs, keep_separate={2})["n_unique"], 2)


if __name__ == "__main__":
    unittest.main()
