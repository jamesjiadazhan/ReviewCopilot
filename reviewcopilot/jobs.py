"""Background screening jobs (title/abstract and full text), including pilot
runs used for cost estimation."""

import csv
import json
import os
import random
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

from . import costs, llm, screening
from .frameworks import resolve_elements

JOBS = {}
_JOBS_LOCK = threading.Lock()


ROLES = ("primary", "second", "arbiter")
REVIEW_MODES = ("independent", "check")


def reviewers_from_request(spec, require_key=True):
    """Optional second AI reviewer and conflict rule.

    spec = {"second": <model object>, "mode": "independent" | "check",
            "conflict": "include" | "arbiter", "arbiter": <model object>}
    mode "independent": reviewer 2 reads the article itself, like reviewer 1.
    mode "check": reviewer 2 sees only the criteria and reviewer 1's extracted elements, decision and
                  rationale (not the article), and makes its own decision from those.
    Returns None (single reviewer) or {"second": ModelConfig, "mode": ..., "conflict": ..., "arbiter": ModelConfig | None}."""
    if not spec or not (spec.get("second") or {}).get("model"):
        return None
    rule = spec.get("conflict") or "include"
    if rule not in ("include", "arbiter"):
        raise ValueError("conflict must be 'include' or 'arbiter'.")
    mode = spec.get("mode") or "independent"
    if mode not in REVIEW_MODES:
        raise ValueError("mode must be 'independent' or 'check'.")
    out = {"second": llm.ModelConfig.from_request(spec["second"], require_key=require_key),
           "mode": mode, "conflict": rule, "arbiter": None}
    if rule == "arbiter":
        if not (spec.get("arbiter") or {}).get("model"):
            raise ValueError("Choose an arbiter model, or include records the reviewers disagree on.")
        out["arbiter"] = llm.ModelConfig.from_request(spec["arbiter"], require_key=require_key)
    return out


def reviewers_public(rv):
    if not rv:
        return None
    return {"second": rv["second"].public(), "mode": rv.get("mode", "independent"), "conflict": rv["conflict"],
            "arbiter": rv["arbiter"].public() if rv.get("arbiter") else None}


class Job:
    def __init__(self, kind, cfg, settings, out_root, reviewers=None):
        self.id = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        self.kind = kind                    # "ta" or "ft"
        self.cfg = cfg                      # llm.ModelConfig
        self.settings = settings
        self.pilot = bool(settings.get("pilot"))
        self.name = settings.get("name") or ("pilot" if self.pilot else "run")
        self.status = "queued"
        self.message = ""
        self.total = 0
        self.done = 0
        self.ai_total = 0
        self.ai_done = 0
        self.rows = []                      # final output rows
        self.units = []                     # per-record usage, for cost stats
        self.errors = []
        self.log = []
        self.in_tokens = 0
        self.out_tokens = 0
        self.cost = 0.0
        self.started = time.time()
        self.finished = None
        self.cancel = threading.Event()
        self.out_dir = os.path.join(out_root, self.id)
        self.lock = threading.Lock()
        self.summary = None
        # Optional second reviewer / arbiter (see reviewers_from_request).
        self.reviewers = reviewers or None
        self.cost_by_role = {r: 0.0 for r in ROLES}
        self.review_stats = {"agreed": 0, "conflicts": 0, "included_on_conflict": 0,
                             "arbiter_include": 0, "arbiter_exclude": 0, "arbiter_failed": 0}

    def cfg_for(self, role):
        if role == "primary" or not self.reviewers:
            return self.cfg
        return self.reviewers[role]

    def model_label(self):
        if not self.reviewers:
            return self.cfg.model
        lab = f"{self.cfg.model} + {self.reviewers['second'].model}"
        if self.reviewers.get("mode") == "check":
            lab += " (checks reviewer 1)"
        if self.reviewers.get("arbiter"):
            lab += f" (arbiter {self.reviewers['arbiter'].model})"
        return lab

    def add_log(self, msg):
        with self.lock:
            self.log.append(f"[{time.strftime('%H:%M:%S')}] {msg}")
            self.log = self.log[-300:]

    def add_usage(self, res, role="primary"):
        c = self.cfg_for(role).cost(res.input_tokens, res.output_tokens)
        with self.lock:
            self.in_tokens += res.input_tokens
            self.out_tokens += res.output_tokens
            self.cost += c
            self.cost_by_role[role] += c
        return c

    def snapshot(self, full=False):
        with self.lock:
            elapsed = (self.finished or time.time()) - self.started
            d = {
                "id": self.id, "kind": self.kind, "pilot": self.pilot, "name": self.name,
                "status": self.status, "message": self.message,
                "total": self.total, "done": self.done,
                "ai_total": self.ai_total, "ai_done": self.ai_done,
                "in_tokens": self.in_tokens, "out_tokens": self.out_tokens,
                "cost": round(self.cost, 6), "elapsed": round(elapsed, 1),
                "model": self.model_label(), "provider": self.cfg.provider,
                "reviewers": reviewers_public(self.reviewers),
                "review_stats": self.review_stats if self.reviewers else None,
                "n_errors": len(self.errors), "log": self.log[-40:],
                "summary": self.summary,
            }
            if full:
                d["rows"] = self.rows
                d["errors"] = self.errors
            return d


def start_job(kind, cfg, settings, data, out_root, reviewers=None):
    job = Job(kind, cfg, settings, out_root, reviewers)
    with _JOBS_LOCK:
        JOBS[job.id] = job
    target = _run_ta if kind == "ta" else _run_ft
    t = threading.Thread(target=_guard, args=(job, target, data), daemon=True)
    t.start()
    return job


def _guard(job, target, data):
    job.status = "running"
    final, message = "done", ""
    try:
        target(job, data)
        if job.cancel.is_set():
            final, message = "cancelled", "Cancelled; partial results were saved."
    except Exception as e:  # noqa: BLE001
        final, message = "error", str(e)
        job.add_log("ERROR: " + str(e))
        traceback.print_exc()
    job.finished = time.time()
    job.status_pending = final
    try:
        _finalize(job)
    except Exception as e:  # noqa: BLE001
        job.add_log("Could not write output files: " + str(e))
        traceback.print_exc()
    # Only report the final status once the summary and files exist, so the
    # UI never sees a finished job without its results.
    with job.lock:
        job.message = message
        job.status = final


# ----------------------------------------------------- title / abstract

def _run_ta(job, data):
    s = job.settings
    rows, cols = data["rows"], data["cols"]
    refs = data.get("refs")  # full references when the upload was RIS/EndNote/PubMed/BibTeX/JSON
    elements = resolve_elements(s["framework"], s.get("custom_elements"))
    job.elements = elements

    if job.pilot:
        n = min(int(s.get("pilot_n", 30)), len(rows))
        rng = random.Random(int(s.get("seed", 2023)))
        idx = sorted(rng.sample(range(len(rows)), n))
        rows = [rows[i] for i in idx]
        if refs:
            refs = [refs[i] for i in idx]
        job.add_log(f"Pilot: random sample of {n} of {len(data['rows'])} records (seed {s.get('seed', 2023)}).")

    to_screen, pre_excluded = screening.build_ta_records(rows, cols, s)
    # Keep each record's full reference so results can be exported as RIS / EndNote / etc.
    job.source_refs = {}
    for rec in to_screen + pre_excluded:
        ref = refs[rec["row"]] if refs else screening.row_to_reference(rows[rec["row"]], cols)
        job.source_refs[rec["id"]] = ref
    job.total = len(rows)
    job.ai_total = len(to_screen)
    job.add_log(f"{len(pre_excluded)} record(s) excluded before AI (title keywords / abstract length); "
                f"{len(to_screen)} sent to {job.model_label()}.")

    results = {}
    for rec in pre_excluded:
        results[rec["id"]] = _ta_row(rec, elements, {"Decision": "Exclude", "Rationale": rec["pre_ai_reason"],
                                                     "_review": _blank_review(job)}, stage="Pre-AI")
        job.units.append({"id": rec["id"], "in": 0, "out": 0, "cost": 0.0, "decision": "Exclude", "ai": False})
    job.done = len(pre_excluded)

    batch_size = max(1, int(s.get("batch_size", 2)))
    batches = [to_screen[i:i + batch_size] for i in range(0, len(to_screen), batch_size)]
    workers = max(1, min(int(s.get("workers", 50)), 100))

    def work(batch):
        return _screen_ta_reviewers(job, batch, elements, s)

    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(work, b) for b in batches]
            for fut in as_completed(futures):
                for rec, out, usage in fut.result():
                    if out.get("_cancelled"):
                        results[rec["id"]] = _ta_row(rec, elements, {"Rationale": "Run was cancelled before this record was screened.",
                                                                     "_review": _blank_review(job)}, stage="Not screened")
                        continue
                    results[rec["id"]] = _ta_row(rec, elements, out, stage="AI" if usage else "Error")
                    job.units.append({"id": rec["id"], "in": usage[0] if usage else 0,
                                      "out": usage[1] if usage else 0,
                                      "cost": usage[2] if usage else 0.0,
                                      "decision": screening.normalize_decision(out.get("Decision")) if usage else "Error",
                                      "ai": bool(usage), "error": not usage})
                    with job.lock:
                        job.done += 1
                        job.ai_done += 1
    finally:
        # keep input order (also runs on error/cancel so partial results are saved)
        job.rows = [results[r["id"]] for r in sorted(pre_excluded + to_screen, key=lambda r: r["row"])
                    if r["id"] in results]


def _ta_row(rec, elements, out, stage):
    row = {"id": rec["id"], "title": rec["title"], "abstract": rec["abstract"]}
    for key, _, _ in elements:
        row[key] = out.get(key, "")
    row["AI_Decision"] = (screening.normalize_decision(out.get("Decision")) if stage in ("AI", "Pre-AI")
                          else ("Not screened" if stage == "Not screened" else "Error"))
    row["AI_Rationale"] = out.get("Rationale", "")
    row["Stage"] = stage
    for k, v in (out.get("_review") or {}).items():
        row[k] = v
    if "human" in rec:
        row["Human_Decision"] = rec["human"]
    return row


def _screen_batch(job, batch, elements, s, depth=0, role="primary", prompt_fn=None):
    """Screen one batch. Returns [(record, output_dict, (in,out,cost) | None)].

    Retries up to max_retries times; records the model skipped or mangled are
    retried one at a time (mirrors the original script's shrinking batches)."""
    if job.cancel.is_set():
        return [(r, {"_cancelled": True}, None) for r in batch]
    max_retries = int(s.get("max_retries", 3))
    prompt = (prompt_fn(batch) if prompt_fn
              else screening.ta_prompt(batch, elements, s["framework"], s.get("criteria", {}), s))
    last_err = ""
    for attempt in range(1, max_retries + 1):
        if job.cancel.is_set():
            break
        try:
            res = llm.complete(job.cfg_for(role), screening.SYSTEM_PROMPT, prompt)
            cost = job.add_usage(res, role)
            items = screening.results_list(screening.parse_json_response(res.text))
            by_id = {str(it.get("id", "")).strip(): it for it in items if isinstance(it, dict)}
            if len(batch) == 1 and len(items) == 1 and batch[0]["id"] not in by_id:
                by_id = {batch[0]["id"]: items[0]}
            matched = [r for r in batch if r["id"] in by_id]
            missing = [r for r in batch if r["id"] not in by_id]
            share = len(matched) or 1
            out = [(r, by_id[r["id"]], (res.input_tokens / share, res.output_tokens / share, cost / share))
                   for r in matched]
            if missing:
                job.add_log(f"Model skipped {len(missing)} id(s) in a batch; retrying them individually.")
                for r in missing:
                    out.extend(_screen_batch(job, [r], elements, s, depth + 1, role, prompt_fn) if depth < 2
                               else [(r, {"Rationale": "Model did not return this id."}, None)])
            return out
        except llm.LLMError as e:
            job.cancel.set()
            job.errors.append({"ids": [r["id"] for r in batch], "error": str(e)})
            job.add_log(f"Stopping ({_role_name(job, role)}): {e}")
            raise
        except Exception as e:  # noqa: BLE001
            last_err = f"{type(e).__name__}: {e}"
            job.errors.append({"ids": [r["id"] for r in batch], "attempt": attempt, "error": last_err,
                               **({"reviewer": role} if job.reviewers else {})})
            job.add_log(f"{_role_name(job, role) + ': ' if job.reviewers else ''}Batch of {len(batch)} failed (attempt {attempt}/{max_retries}): {last_err[:200]}")
            time.sleep(min(2 ** attempt, 20))
    if len(batch) > 1 and depth < 2 and not job.cancel.is_set():
        job.add_log(f"Splitting a failing batch of {len(batch)} into single articles.")
        out = []
        for r in batch:
            out.extend(_screen_batch(job, [r], elements, s, depth + 1, role, prompt_fn))
        return out
    if not last_err:
        return [(r, {"_cancelled": True}, None) for r in batch]
    return [(r, {"Rationale": f"Not completed: {last_err}"}, None) for r in batch]


# ------------------------------------------------- second reviewer / arbiter

def _role_name(job, role):
    return {"primary": "Reviewer 1", "second": "Reviewer 2", "arbiter": "Arbiter"}[role] + f" ({job.cfg_for(role).model})"


def _blank_review(job):
    """Per-reviewer columns in a fixed order (empty until filled)."""
    if not job.reviewers:
        return {}
    cols = ["Conflict", "Reviewer_1_Decision", "Reviewer_2_Decision", "Reviewer_2_Rationale"]
    if job.reviewers["conflict"] == "arbiter":
        cols += ["Arbiter_Decision", "Arbiter_Rationale"]
    return {c: "" for c in cols}


def _final(out, usage):
    """'Include' / 'Exclude' from one reviewer, or None if it gave no usable decision."""
    if usage in (None, "cancelled") or out.get("_cancelled"):
        return None
    d = screening.normalize_decision(out.get("Decision", out.get("AI_Decision")))
    return d if d in ("Include", "Exclude") else None


def _sum_usage(*us):
    us = [u for u in us if u and u != "cancelled"]
    if not us:
        return None
    return tuple(sum(u[i] for u in us) for i in range(3))


def _combine(job, rec_key, a, b, arbiter_call):
    """Combine two reviewers' (out, usage) for one record.

    a, b: (out_dict, usage) - out uses 'Decision'/'Rationale' keys.
    arbiter_call: function () -> (out, usage) used only on a conflict when the rule is 'arbiter'.
    Returns (out, usage) with out['_review'] holding the per-reviewer columns."""
    (oa, ua), (ob, ub) = a, b
    da, db = _final(oa, ua), _final(ob, ub)
    review = {**_blank_review(job), "Reviewer_1_Decision": da or "Error", "Reviewer_2_Decision": db or "Error",
              "Reviewer_2_Rationale": ob.get("Rationale", "")}
    usage = _sum_usage(ua, ub)
    base = oa if da else ob
    if da and da == db:
        with job.lock:
            job.review_stats["agreed"] += 1
        return {**base, "_review": {**review, "Conflict": "no"}}, usage
    if da is None and db is None:
        return {**oa, "_review": {**review, "Conflict": ""}}, None
    with job.lock:
        job.review_stats["conflicts"] += 1
    who = "reviewer 1" if da == "Include" else "reviewer 2" if db == "Include" else "neither reviewer"
    if job.reviewers["conflict"] == "arbiter":
        oc, uc = arbiter_call()
        dc = _final(oc, uc)
        usage = _sum_usage(usage, uc)
        review.update({"Arbiter_Decision": dc or "Error", "Arbiter_Rationale": oc.get("Rationale", "")})
        with job.lock:
            job.review_stats["arbiter_" + (dc.lower() if dc else "failed")] += 1
        if dc:
            out = {**base, "Decision": dc,
                   "Rationale": f"Reviewers disagreed ({who} included); the arbiter ({job.reviewers['arbiter'].model}) "
                                f"decided {dc}: {oc.get('Rationale', '')}"}
        else:
            out = {**base, "Decision": "Include",
                   "Rationale": "Reviewers disagreed and the arbiter gave no decision; included so a human checks it."}
    else:
        with job.lock:
            job.review_stats["included_on_conflict"] += 1
        out = {**base, "Decision": "Include",
               "Rationale": f"Reviewers disagreed ({who} included); included so it goes on to the next stage. "
                            f"Reviewer 1: {oa.get('Rationale', '')} | Reviewer 2: {ob.get('Rationale', '')}"}
    return {**out, "_review": {**review, "Conflict": "yes"}}, usage or (0, 0, 0.0)


def _screen_ta_reviewers(job, batch, elements, s):
    first = _screen_batch(job, batch, elements, s, role="primary")
    if not job.reviewers:
        return first
    if job.reviewers.get("mode") == "check":
        second = _check_ta(job, first, elements, s)
    else:
        second = {r["id"]: (o, u) for r, o, u in _screen_batch(job, batch, elements, s, role="second")}
    # Records the two reviewers disagree on, screened together by the arbiter (one call per batch).
    conflicted = [r for r, o, u in first
                  if not o.get("_cancelled") and r["id"] in second
                  and (_final(o, u) or _final(*second[r["id"]])) and _final(o, u) != _final(*second[r["id"]])]
    arb = {}
    if conflicted and job.reviewers["conflict"] == "arbiter" and not job.cancel.is_set():
        arb = {r["id"]: (o, u) for r, o, u in _screen_batch(job, conflicted, elements, s, role="arbiter")}
    out = []
    for rec, oa, ua in first:
        ob_ub = second.get(rec["id"], ({"_cancelled": True}, None))
        if oa.get("_cancelled") or ob_ub[0].get("_cancelled"):
            out.append((rec, {"_cancelled": True}, None))
            continue
        o, u = _combine(job, rec["id"], (oa, ua), ob_ub,
                        lambda rid=rec["id"]: arb.get(rid, ({"Rationale": "Arbiter not run."}, None)))
        out.append((rec, o, u))
    return out


def _check_item(rid, out, elements):
    return {"id": rid, "elements": {k: out.get(k, "") for k, _, _ in elements},
            "decision": screening.normalize_decision(out.get("Decision")), "rationale": out.get("Rationale", "")}


def _check_ta(job, first, elements, s, stage="ta"):
    """Check mode: reviewer 2 judges reviewer 1's extraction + decision (no abstract), one call per batch."""
    usable = [(r, o) for r, o, u in first if _final(o, u)]
    second = {r["id"]: ({"Rationale": "Reviewer 1 gave no decision to check."}, None)
              for r, o, u in first if not _final(o, u)}
    if usable and not job.cancel.is_set():
        prior = {r["id"]: o for r, o in usable}
        fn = lambda b: screening.check_prompt([_check_item(r["id"], prior[r["id"]], elements) for r in b],  # noqa: E731
                                              elements, s["framework"], s.get("criteria", {}), s, stage=stage)
        for r, o, u in _screen_batch(job, [r for r, _ in usable], elements, s, role="second", prompt_fn=fn):
            second[r["id"]] = (o, u)
    return second


# ------------------------------------------------------------ full text

def _run_ft(job, data):
    s = job.settings
    elements = resolve_elements(s["framework"], s.get("custom_elements"))
    job.elements = elements
    paths = list(data["paths"])
    if job.pilot:
        n = min(int(s.get("pilot_n", 5)), len(paths))
        rng = random.Random(int(s.get("seed", 2023)))
        paths = sorted(rng.sample(paths, n))
        job.add_log(f"Pilot: random sample of {n} of {len(data['paths'])} PDFs.")
    job.total = job.ai_total = len(paths)
    workers = max(1, min(int(s.get("workers", 50)), 100))
    max_retries = int(s.get("max_retries", 3))
    results = {}

    def work(path):
        name = os.path.basename(path)
        base = {"file_name": name, "title": ""}
        blank = _blank_review(job)
        if job.cancel.is_set():
            return path, {**base, "AI_Decision": "Not screened", "AI_Rationale": "Run was cancelled before this article was screened."}, "cancelled"
        try:
            text, pages, notes = screening.prepare_full_text(path, s)
        except Exception as e:  # noqa: BLE001
            return path, {**base, "AI_Decision": "Error", "AI_Rationale": f"Could not read PDF: {e}"}, None
        prompt = screening.ft_prompt(name, text, elements, s["framework"], s.get("criteria", {}), s)

        def call(role, prompt=prompt):
            """-> (out dict with Decision/Rationale/title/elements, usage | None | 'cancelled')"""
            last = ""
            for attempt in range(1, max_retries + 1):
                if job.cancel.is_set():
                    break
                try:
                    res = llm.complete(job.cfg_for(role), screening.SYSTEM_PROMPT, prompt)
                    cost = job.add_usage(res, role)
                    items = screening.results_list(screening.parse_json_response(res.text))
                    return (items[0] if items else {}), (res.input_tokens, res.output_tokens, cost)
                except llm.LLMError as e:
                    job.cancel.set()
                    job.add_log(f"Stopping{' (' + _role_name(job, role) + ')' if job.reviewers else ''}: {e}")
                    job.errors.append({"file": name, "error": str(e)})
                    raise
                except Exception as e:  # noqa: BLE001
                    last = f"{type(e).__name__}: {e}"
                    job.errors.append({"file": name, "attempt": attempt, "error": last,
                                       **({"reviewer": role} if job.reviewers else {})})
                    job.add_log(f"{_role_name(job, role) + ': ' if job.reviewers else ''}{name} failed "
                                f"(attempt {attempt}/{max_retries}): {last[:200]}")
                    time.sleep(min(2 ** attempt, 20))
            if not last:
                return {"_cancelled": True}, "cancelled"
            return {"Rationale": f"Not completed: {last}"}, None

        out, usage = call("primary")
        if job.reviewers and usage != "cancelled":
            if job.reviewers.get("mode") == "check":
                if _final(out, usage):
                    ob, ub = call("second", screening.check_prompt(
                        [_check_item(name, out, elements)], elements, s["framework"], s.get("criteria", {}), s, stage="ft"))
                else:
                    ob, ub = {"Rationale": "Reviewer 1 gave no decision to check."}, None
            else:
                ob, ub = call("second")
            if ub == "cancelled":
                out, usage = {"_cancelled": True}, "cancelled"
            else:
                out, usage = _combine(job, name, (out, usage), (ob, ub), lambda: call("arbiter"))
        if usage == "cancelled" or out.get("_cancelled"):
            return path, {**base, "AI_Decision": "Not screened", "AI_Rationale": "Run was cancelled before this article was screened.",
                          **blank, "Text_notes": "; ".join(notes)}, "cancelled"
        if usage is None:
            return path, {**base, "AI_Decision": "Error", "AI_Rationale": out.get("Rationale", "Not completed"),
                          **blank, **(out.get("_review") or {}), "Text_notes": "; ".join(notes)}, None
        row = {"file_name": name, "title": out.get("title", "")}
        for key, _, _ in elements:
            row[key] = out.get(key, "")
        row["AI_Decision"] = screening.normalize_decision(out.get("Decision"))
        row["AI_Rationale"] = out.get("Rationale", "")
        row.update(out.get("_review") or {})
        row["Pages"] = pages
        row["Text_notes"] = "; ".join(notes)
        return path, row, usage

    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(work, p) for p in paths]
            for fut in as_completed(futures):
                path, row, usage = fut.result()
                results[path] = row
                if usage == "cancelled":
                    continue
                job.units.append({"id": row["file_name"], "in": usage[0] if usage else 0,
                                  "out": usage[1] if usage else 0, "cost": usage[2] if usage else 0.0,
                                  "decision": row.get("AI_Decision", ""), "ai": bool(usage),
                                  "error": not usage})
                with job.lock:
                    job.done += 1
                    job.ai_done += 1
                job.add_log(f"{row['file_name']}: {row.get('AI_Decision')}")
    finally:
        job.rows = [results[p] for p in paths if p in results]


# ------------------------------------------------------------- outputs

def _write_csv(path, rows):
    if not rows:
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            f.write("")
        return
    cols = []
    for r in rows:
        for k in r:
            if k not in cols:
                cols.append(k)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)


def _finalize(job):
    os.makedirs(job.out_dir, exist_ok=True)
    s = job.settings
    job.summary = costs.job_summary(job)
    if s.get("human_include_values") and any("Human_Decision" in r for r in job.rows):
        from .metrics import agreement
        job.summary["agreement"] = agreement(job.rows, s["human_include_values"])
    prefix = "pilot_" if job.pilot else ""
    stage = "title_abstract" if job.kind == "ta" else "full_text"
    _write_csv(os.path.join(job.out_dir, f"{prefix}{stage}_results.csv"), job.rows)
    _write_csv(os.path.join(job.out_dir, f"{prefix}{stage}_errors.csv"),
               [{k: (", ".join(v) if isinstance(v, list) else v) for k, v in e.items()} for e in job.errors])
    _write_csv(os.path.join(job.out_dir, f"{prefix}{stage}_usage_per_record.csv"), job.units)
    if getattr(job, "source_refs", None):
        with open(os.path.join(job.out_dir, "source_references.json"), "w", encoding="utf-8") as f:
            json.dump(job.source_refs, f, ensure_ascii=False)
    safe_settings = {k: v for k, v in s.items() if k not in ("api_key",)}
    with open(os.path.join(job.out_dir, "run_config.json"), "w", encoding="utf-8") as f:
        json.dump({"job_id": job.id, "kind": job.kind, "pilot": job.pilot,
                   "status": getattr(job, "status_pending", job.status),
                   "model": job.cfg.public(), "reviewers": reviewers_public(job.reviewers),
                   "settings": safe_settings, "summary": job.summary},
                  f, indent=2, default=str)
    job.add_log(f"Saved results to {job.out_dir}")


# ------------------------------------------------------------- export

def export_results(out_dir, fmt, decision="all", rows=None, source_refs=None):
    """Screening results as a reference file (RIS, EndNote XML, BibTeX, MEDLINE, ...).

    Each reference keeps its original fields and gains the AI decision:
    label = "ReviewCopilot: Include", a keyword "ReviewCopilot: Include", and the
    rationale in research notes (EndNote) / notes (RIS, BibTeX, MEDLINE)."""
    from . import references
    if rows is None:
        path = next((os.path.join(out_dir, f) for f in os.listdir(out_dir) if f.endswith("title_abstract_results.csv")), None)
        if not path:
            raise ValueError("Reference export is available for title/abstract runs only.")
        with open(path, encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
    if source_refs is None:
        p = os.path.join(out_dir, "source_references.json")
        source_refs = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
    out = []
    for row in rows:
        d = row.get("AI_Decision", "")
        if decision not in ("all", "", None) and d != decision:
            continue
        ref = dict(source_refs.get(str(row.get("id")), {}) or {})
        ref.setdefault("title", row.get("title", ""))
        if row.get("abstract") and not ref.get("abstract"):
            ref["abstract"] = row["abstract"]
        tag = f"ReviewCopilot: {d}"
        ref["label"] = tag
        ref["keywords"] = list(ref.get("keywords") or []) + [tag]
        note = f"{tag}. {row.get('AI_Rationale', '')}".strip()
        ref["researchNotes"] = note
        if fmt != "endnoteXml" and fmt != "endnoteEnl":
            ref["notes"] = (ref.get("notes", "") + "\r" + note).strip() if ref.get("notes") else note
        out.append(references.fields.clean(ref))
    return references.write(out, fmt), len(out)
