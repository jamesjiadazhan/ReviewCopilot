"""Second AI reviewer and arbiter: conflict handling, with a fake model (no API calls).

Run:  python -m unittest discover tests
"""

import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from reviewcopilot import jobs, llm  # noqa: E402

# Each fake model includes the records whose id is in its set; ids 1-6.
DECISIONS = {"m1": {"1", "2", "3"}, "m2": {"1", "4", "5"}, "arb": {"4"}}


PROMPTS = []


def fake_complete(cfg, system, prompt):
    PROMPTS.append((cfg.model, prompt))
    arts = json.loads(re.search(r"```(.*?)```", prompt, re.S).group(1))
    res = {"results": [{"id": a["id"], "Decision": "Include" if a["id"] in DECISIONS[cfg.model] else "Exclude",
                        "Rationale": f"{cfg.model} says so"} for a in arts]}
    return llm.LLMResult("```json\n" + json.dumps(res) + "\n```", 100, 10)


def model(name):
    return {"provider": "custom", "model": name, "base_url": "http://localhost:1/v1",
            "input_price": 1, "output_price": 1}


def run(conflict, mode="independent"):
    rows = [{"id": str(i), "title": f"Title {i}", "abstract": "word " * 60} for i in range(1, 7)]
    data = {"rows": rows, "cols": {"id": "id", "title": "title", "abstract": "abstract", "human": ""}}
    settings = {"framework": "PICOS", "criteria": {"Population": "adults"}, "exclusion_keywords": [],
                "batch_size": 3, "workers": 2, "name": "t"}
    spec = {"second": model("m2"), "mode": mode, "conflict": conflict, "arbiter": model("arb") if conflict == "arbiter" else None}
    job = jobs.Job("ta", llm.ModelConfig.from_request(model("m1")), settings, tempfile.mkdtemp(),
                   jobs.reviewers_from_request(spec))
    with mock.patch.object(llm, "complete", fake_complete), mock.patch.object(jobs.llm, "complete", fake_complete):
        jobs._guard(job, jobs._run_ta, data)
    return job, {r["id"]: r for r in job.rows}


class TestReviewers(unittest.TestCase):
    def test_include_on_conflict(self):
        job, rows = run("include")
        self.assertEqual(job.status, "done")
        # agree include: 1; agree exclude: 6; conflicts: 2, 3 (m1 only) and 4, 5 (m2 only)
        self.assertEqual({i for i, r in rows.items() if r["AI_Decision"] == "Include"}, {"1", "2", "3", "4", "5"})
        self.assertEqual(rows["1"]["Conflict"], "no")
        self.assertEqual(rows["4"]["Conflict"], "yes")
        self.assertEqual((rows["4"]["Reviewer_1_Decision"], rows["4"]["Reviewer_2_Decision"]), ("Exclude", "Include"))
        self.assertEqual(job.review_stats["conflicts"], 4)
        self.assertEqual(job.summary["reviewers"]["conflict_rate"], 4 / 6)

    def test_arbiter_decides_conflicts(self):
        job, rows = run("arbiter")
        # the arbiter includes only 4 among the conflicts 2, 3, 4, 5
        self.assertEqual({i for i, r in rows.items() if r["AI_Decision"] == "Include"}, {"1", "4"})
        self.assertEqual(rows["2"]["Arbiter_Decision"], "Exclude")
        self.assertEqual(rows["1"]["Arbiter_Decision"], "")       # no conflict, arbiter not asked
        self.assertEqual(job.review_stats["arbiter_include"], 1)
        self.assertEqual(job.review_stats["arbiter_exclude"], 3)
        costs = job.summary["reviewers"]["cost_by_reviewer"]
        self.assertGreater(costs["arbiter"], 0)
        self.assertAlmostEqual(sum(costs.values()), job.cost, places=9)

    def test_check_mode_sees_only_reviewer_1(self):
        PROMPTS.clear()
        job, rows = run("include", mode="check")
        self.assertEqual(job.status, "done")
        self.assertEqual({i for i, r in rows.items() if r["AI_Decision"] == "Include"}, {"1", "2", "3", "4", "5"})
        self.assertEqual(job.summary["reviewers"]["mode"], "check")
        checks = [p for m, p in PROMPTS if m == "m2"]
        self.assertTrue(checks)
        for p in checks:
            self.assertNotIn("word word", p)              # no abstract text
            self.assertIn("Reviewer 1 decision", p)
            self.assertIn("m1 says so", p)                # reviewer 1's rationale
        with self.assertRaises(ValueError):
            jobs.reviewers_from_request({"second": model("m2"), "mode": "peek"})

    def test_single_reviewer_unchanged(self):
        self.assertIsNone(jobs.reviewers_from_request(None))
        self.assertIsNone(jobs.reviewers_from_request({"second": {"model": ""}}))
        with self.assertRaises(ValueError):
            jobs.reviewers_from_request({"second": model("m2"), "conflict": "arbiter"})


if __name__ == "__main__":
    unittest.main()
