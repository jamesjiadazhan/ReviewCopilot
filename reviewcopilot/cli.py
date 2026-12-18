"""Command-line interface for ReviewCopilot, designed for scripts and AI agents.

Every command prints exactly one JSON document to stdout (progress goes to
stderr), so the output can be piped into other tools. Exit codes:
  0 success, 1 runtime/API error, 2 bad arguments, 3 --max-cost exceeded.

Run ``reviewcopilot <command> --help`` for details, or see AGENTS.md.
"""

import argparse
import json
import os
import sys
import time

from . import costs, jobs, llm, references, screening
from .references import dedupe as dedupe_mod
from .frameworks import FRAMEWORKS, public_frameworks, resolve_elements

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_OUT = os.path.join(os.environ.get("REVIEWCOPILOT_WORKSPACE", os.path.join(ROOT, "workspace")), "results")


class UsageError(Exception):
    pass


def emit(obj):
    sys.stdout.write(json.dumps(obj, indent=2, ensure_ascii=False, default=str) + "\n")
    sys.stdout.flush()


def info(msg, quiet=False):
    if not quiet:
        sys.stderr.write(msg + "\n")
        sys.stderr.flush()


# ------------------------------------------------------------ arguments

def add_model_args(p):
    g = p.add_argument_group("model")
    g.add_argument("--provider", required=True,
                   choices=sorted(llm.load_catalog()["providers"].keys()))
    g.add_argument("--model", required=True, help="Model ID, e.g. gpt-6-luna, claude-sonnet-5-5")
    g.add_argument("--api-key", help="Prefer the provider's environment variable (see `models`).")
    g.add_argument("--base-url", help="Override the provider's base URL")
    g.add_argument("--effort", default="low", choices=["default", "none", "low", "medium", "high", "xhigh"],
                   help="Reasoning effort. 'none' turns reasoning off, which also lets GPT-6 models use --temperature 0")
    g.add_argument("--temperature", type=float, default=0.0)
    g.add_argument("--max-output-tokens", type=int, default=16000)
    g.add_argument("--service-tier", choices=["default", "flex"], default="default",
                   help="OpenAI only: 'flex' = Batch-API prices (half price), slower responses")
    g.add_argument("--input-price", type=float, help="USD per 1M input tokens (default: catalog)")
    g.add_argument("--output-price", type=float, help="USD per 1M output tokens (default: catalog)")


def add_reviewer_args(p):
    g = p.add_argument_group("second AI reviewer (optional)")
    providers = sorted(llm.load_catalog()["providers"].keys())
    g.add_argument("--second-provider", choices=providers, help="Provider of a second, independent AI reviewer "
                   "(default: same as --provider when --second-model is given)")
    g.add_argument("--second-model", help="Model of the second reviewer (can be the same model: an independent re-run)")
    g.add_argument("--second-effort", choices=["default", "none", "low", "medium", "high", "xhigh"],
                   help="Default: same as --effort")
    g.add_argument("--second-mode", choices=["independent", "check"], default="independent",
                   help="independent: reviewer 2 reads each article itself. check: reviewer 2 sees only the criteria "
                        "and reviewer 1's extracted elements, decision and rationale (cheaper; no article text)")
    g.add_argument("--conflict", choices=["include", "arbiter"], default="include",
                   help="When the two reviewers disagree: include the record, or ask an arbiter model")
    g.add_argument("--arbiter-provider", choices=providers, help="Default: same as --provider")
    g.add_argument("--arbiter-model", help="Model that decides conflicts (with --conflict arbiter)")
    g.add_argument("--arbiter-effort", choices=["default", "none", "low", "medium", "high", "xhigh"],
                   default="medium")
    for who in ("second", "arbiter"):
        g.add_argument(f"--{who}-input-price", type=float, help=f"USD per 1M input tokens for the {who} model (default: catalog)")
        g.add_argument(f"--{who}-output-price", type=float, help=f"USD per 1M output tokens for the {who} model (default: catalog)")


def build_reviewers(a, require_key=True):
    if not getattr(a, "second_model", None):
        if getattr(a, "conflict", "include") == "arbiter" or getattr(a, "arbiter_model", None):
            raise UsageError("--conflict arbiter / --arbiter-model need a second reviewer (--second-model).")
        return None
    def model(provider, model_id, effort, who):
        provider = provider or a.provider
        m = {"provider": provider, "model": model_id, "effort": effort, "temperature": a.temperature,
             "max_output_tokens": a.max_output_tokens, "api_key": "", "base_url": "",
             "input_price": getattr(a, f"{who}_input_price"), "output_price": getattr(a, f"{who}_output_price")}
        if provider == a.provider:  # same provider: reuse --api-key / --base-url (and Flex where offered)
            m.update(api_key=a.api_key or "", base_url=a.base_url or "")
            cat = next((x for x in llm.load_catalog()["models"] if x["provider"] == provider and x["id"] == model_id), {})
            if getattr(a, "service_tier", "default") == "flex" and "flex_input" in cat:
                m["service_tier"] = "flex"
        return m
    spec = {"second": model(a.second_provider, a.second_model, a.second_effort or a.effort, "second"), "conflict": a.conflict,
            "mode": getattr(a, "second_mode", "independent")}
    if a.conflict == "arbiter":
        if not a.arbiter_model:
            raise UsageError("--conflict arbiter needs --arbiter-model.")
        spec["arbiter"] = model(a.arbiter_provider, a.arbiter_model, a.arbiter_effort, "arbiter")
    try:
        return jobs.reviewers_from_request(spec, require_key=require_key)
    except ValueError as e:
        raise UsageError(str(e))


def reviewer_cost_per_record(est, cfg, rv, stage="ta"):
    """Quick-estimate cost per record for the primary model plus any second reviewer / arbiter."""
    def c(m, share=1.0):
        return (est["in_tokens_per_record"] * share * m.input_price + est["out_tokens_per_record"] * m.output_price) / 1e6
    per = c(cfg)
    if rv:
        per += c(rv["second"], costs.check_input_share(stage) if rv.get("mode") == "check" else 1.0)
        if rv.get("arbiter"):
            per += costs.ASSUMED_CONFLICT_RATE * c(rv["arbiter"])
    return per


def add_criteria_args(p):
    g = p.add_argument_group("criteria")
    g.add_argument("--criteria", help="JSON file from `init-criteria` (framework + criteria per element)")
    g.add_argument("--framework", help="Framework key, e.g. PICOS, PICOTSS, PCC, CUSTOM (overrides the file)")
    g.add_argument("--element", action="append", default=[], help="CUSTOM framework element label (repeatable)")
    g.add_argument("--criterion", action="append", default=[], metavar="ELEMENT=TEXT",
                   help="Criterion for one element, e.g. Population='Adults with T2D' (repeatable)")
    g.add_argument("--additional", help="Additional free-text criteria")
    g.add_argument("--strict", action="store_true", help="Do not lean towards inclusion when unclear")
    g.add_argument("--missing-threshold", type=int, help="Exclude when this many elements are missing (0 = off)")


def add_data_args(p):
    g = p.add_argument_group("data")
    g.add_argument("--stage", required=True, choices=["ta", "ft"], help="ta = title/abstract, ft = full text")
    g.add_argument("--input", help="[ta] records: RIS, PubMed .nbib, EndNote .xml/.enl/.enlx, BibTeX, CSV/TSV or JSON")
    g.add_argument("--id-col"); g.add_argument("--title-col"); g.add_argument("--abstract-col")
    g.add_argument("--human-col", help="[ta] column with human decisions, to compute agreement")
    g.add_argument("--human-include", action="append", default=[],
                   help="[ta] value of --human-col meaning 'include' (repeatable)")
    g.add_argument("--exclude-keywords", help="[ta] comma-separated pre-AI title keywords ('' for none)")
    g.add_argument("--min-words", type=int, default=10)
    g.add_argument("--max-words", type=int, default=700)
    g.add_argument("--batch-size", type=int, default=2)
    g.add_argument("--pdf-dir", help="[ft] folder of PDFs (searched recursively)")
    g.add_argument("--max-chars", type=int, default=150000, help="[ft] max characters per article (0 = no limit)")
    g.add_argument("--keep-references", action="store_true", help="[ft] do not strip the reference list")
    g.add_argument("--workers", type=int, help="parallel API calls (default 50)")


# ------------------------------------------------------------- builders

def build_model(a, require_key=True):
    data = {"provider": a.provider, "model": a.model, "api_key": a.api_key or "",
            "base_url": a.base_url or "", "effort": a.effort, "temperature": a.temperature,
            "max_output_tokens": a.max_output_tokens, "service_tier": getattr(a, "service_tier", "default")}
    if a.input_price is not None:
        data["input_price"] = a.input_price
    if a.output_price is not None:
        data["output_price"] = a.output_price
    try:
        return llm.ModelConfig.from_request(data, require_key=require_key)
    except ValueError as e:
        raise UsageError(str(e))


def build_criteria(a):
    spec = {}
    if a.criteria:
        with open(a.criteria, encoding="utf-8") as f:
            spec = json.load(f)
    fw = (a.framework or spec.get("framework") or "PICOS")
    fw = "CUSTOM" if fw.upper() == "CUSTOM" else next((k for k in FRAMEWORKS if k.lower() == fw.lower()), fw)
    custom = a.element or spec.get("custom_elements") or []
    try:
        elements = resolve_elements(fw, custom)
    except ValueError as e:
        raise UsageError(str(e))
    crit = dict(spec.get("criteria") or {})
    for item in a.criterion:
        if "=" not in item:
            raise UsageError(f"--criterion must look like ELEMENT=TEXT, got: {item}")
        k, v = item.split("=", 1)
        crit[k.strip()] = v.strip()
    keys = {k for k, _, _ in elements}
    labels = {lab.lower(): k for k, _, lab in elements}
    fixed = {}
    for k, v in crit.items():
        kk = k if k in keys else labels.get(k.lower()) or next((x for x in keys if x.lower() == k.lower()), None)
        if kk is None:
            raise UsageError(f"Unknown element '{k}' for {fw}. Valid: {', '.join(sorted(keys))}")
        fixed[kk] = v
    if not any(str(v).strip() for v in fixed.values()):
        raise UsageError("No criteria given. Use --criteria FILE or --criterion ELEMENT=TEXT.")
    out = {
        "framework": fw, "custom_elements": custom if fw == "CUSTOM" else None, "criteria": fixed,
        "additional_criteria": a.additional if a.additional is not None else spec.get("additional_criteria", ""),
        "inclusive": (not a.strict) if a.strict else spec.get("inclusive", True),
        "missing_threshold": a.missing_threshold if a.missing_threshold is not None else spec.get("missing_threshold", 2),
    }
    return out


def build_data(a, settings):
    if a.stage == "ta":
        if not a.input:
            raise UsageError("--input CSV is required for --stage ta")
        with open(a.input, "rb") as f:
            _fmt, columns, rows, refs = screening.read_records(f.read(), a.input)
        g = screening.guess_columns(columns)
        cols = {"id": a.id_col if a.id_col is not None else g["id"],
                "title": a.title_col or g["title"], "abstract": a.abstract_col or g["abstract"],
                "human": a.human_col or ""}
        for k in ("title", "abstract"):
            if not cols[k] or cols[k] not in columns:
                raise UsageError(f"Could not find the {k} column; pass --{k}-col. Columns: {columns}")
        for k in ("id", "human"):
            if cols[k] and cols[k] not in columns:
                raise UsageError(f"Column '{cols[k]}' not found. Columns: {columns}")
        if a.human_col and not a.human_include:
            raise UsageError("--human-col needs at least one --human-include VALUE")
        kw = screening.DEFAULT_EXCLUSION_KEYWORDS if a.exclude_keywords is None else \
            [k.strip() for k in a.exclude_keywords.split(",") if k.strip()]
        settings.update({"columns": cols, "exclusion_keywords": kw, "min_abstract_words": a.min_words,
                         "max_abstract_words": a.max_words, "batch_size": a.batch_size,
                         "workers": a.workers or 50,
                         "human_include_values": a.human_include or None})
        return {"rows": rows, "cols": cols, "refs": refs}
    if not a.pdf_dir or not os.path.isdir(os.path.expanduser(a.pdf_dir)):
        raise UsageError("--pdf-dir must be an existing folder for --stage ft")
    problems = []
    paths = screening.collect_pdfs(os.path.expanduser(a.pdf_dir), problems)
    if not paths:
        raise UsageError(f"No PDFs found in {a.pdf_dir}. {problems[:1]}")
    settings.update({"max_chars": a.max_chars, "strip_references": not a.keep_references,
                     "workers": a.workers or 50})
    return {"paths": paths}


# ------------------------------------------------------------- commands

def cmd_models(a):
    cat = llm.load_catalog()
    provs = {k: {"label": p["label"], "env_key": p["env_key"], "env_key_set": bool(os.environ.get(p["env_key"])),
                 "base_url": p["base_url"], "pricing_url": p.get("pricing_url", "")}
             for k, p in cat["providers"].items() if not a.provider or k == a.provider}
    models = [m for m in cat["models"] if not a.provider or m["provider"] == a.provider]
    emit({"prices_as_of": cat.get("prices_as_of"), "price_unit": "USD per 1M tokens",
          "providers": provs, "models": models})


def cmd_frameworks(a):
    emit({"frameworks": public_frameworks()})


def cmd_init_criteria(a):
    fw = a.framework
    fw = "CUSTOM" if fw.upper() == "CUSTOM" else next((k for k in FRAMEWORKS if k.lower() == fw.lower()), fw)
    try:
        elements = resolve_elements(fw, a.element)
    except ValueError as e:
        raise UsageError(str(e))
    spec = {"framework": fw, "custom_elements": a.element if fw == "CUSTOM" else None,
            "criteria": {k: f"<Include ... / Exclude ... for {lab}>" for k, _, lab in elements},
            "additional_criteria": "", "inclusive": True, "missing_threshold": 2}
    if a.output:
        with open(a.output, "w", encoding="utf-8") as f:
            json.dump(spec, f, indent=2, ensure_ascii=False)
        emit({"written": os.path.abspath(a.output), **spec})
    else:
        emit(spec)


def cmd_inspect(a):
    with open(a.input, "rb") as f:
        fmt, columns, rows, _refs = screening.read_records(f.read(), a.input)
    g = screening.guess_columns(columns)
    from collections import Counter
    human = None
    if a.human_col or g["human"]:
        col = a.human_col or g["human"]
        human = {"column": col, "values": Counter(str(r.get(col, "")).strip() for r in rows).most_common(30)}
    emit({"file": os.path.abspath(a.input), "format": fmt, "n_rows": len(rows), "columns": columns, "guess": g,
          "human_decisions": human, "first_row": {k: (v[:200] if isinstance(v, str) else v) for k, v in (rows[0] if rows else {}).items()}})


def _settings_and_data(a):
    settings = build_criteria(a)
    data = build_data(a, settings)
    return settings, data


def cmd_estimate(a):
    settings, data = _settings_and_data(a)
    if a.provider and not a.model:
        raise UsageError("--model is required with --provider")
    cfg = build_model(a, require_key=False) if a.provider else None
    rv = build_reviewers(a, require_key=False) if cfg else None
    out_per = a.out_tokens or (400 if a.stage == "ta" else 900)
    est = costs.quick_estimate(a.stage, settings, data, cfg, out_per, a.target_n)
    if cfg:
        per = reviewer_cost_per_record(est, cfg, rv, a.stage)
        est["selected_model"] = {"provider": cfg.provider, "model": cfg.model, "cost_per_record": per,
                                 "cost": per * est["target_n"]}
        if rv:
            est["selected_model"]["reviewers"] = jobs.reviewers_public(rv)
            est["selected_model"]["assumed_conflict_rate"] = costs.ASSUMED_CONFLICT_RATE if rv.get("arbiter") else None
    if cfg and not a.all_models:
        est.pop("by_model", None)
    est["method"] = "quick estimate: ~4 characters per token, fixed output length; no API calls"
    emit(est)


def cmd_screen(a):
    settings, data = _settings_and_data(a)
    cfg = build_model(a)
    rv = build_reviewers(a)
    n_all = len(data.get("rows") or data.get("paths"))
    if a.pilot:
        settings.update({"pilot": True, "pilot_n": a.pilot, "seed": a.seed,
                         "target_n": a.target_n or n_all})
    # cost guard (uses a quick estimate before spending anything)
    if a.max_cost is not None:
        est = costs.quick_estimate(a.stage, settings, data, cfg, 400 if a.stage == "ta" else 900)
        per = reviewer_cost_per_record(est, cfg, rv, a.stage)
        n = min(a.pilot, n_all) if a.pilot else n_all
        if per * n > a.max_cost:
            emit({"status": "aborted", "reason": "max_cost exceeded",
                  "estimated_cost": per * n, "max_cost": a.max_cost, "records": n})
            return 3
    settings["name"] = a.name or ("pilot" if a.pilot else "run")
    settings["max_retries"] = a.max_retries
    job = jobs.Job(a.stage, cfg, settings, a.out or DEFAULT_OUT, rv)
    jobs.JOBS[job.id] = job
    import threading
    t = threading.Thread(target=jobs._guard, args=(job, jobs._run_ta if a.stage == "ta" else jobs._run_ft, data),
                         daemon=True)
    t.start()
    last = -1
    try:
        while t.is_alive():
            t.join(1.0)
            if job.done != last and not a.quiet:
                last = job.done
                info(f"[{job.status}] {job.done}/{job.total} records  ${job.cost:.4f}  "
                     f"{job.in_tokens:,} in / {job.out_tokens:,} out tokens", a.quiet)
    except KeyboardInterrupt:
        info("Cancelling (Ctrl+C again to force quit)...")
        job.cancel.set()
        t.join()
    while job.status in ("queued", "running"):
        time.sleep(0.1)
    snap = job.snapshot()
    files = sorted(os.listdir(job.out_dir)) if os.path.isdir(job.out_dir) else []
    emit({"status": snap["status"], "message": snap["message"], "job_id": job.id, "stage": a.stage,
          "pilot": bool(a.pilot), "model": cfg.public(), "reviewers": jobs.reviewers_public(rv),
          "results_dir": job.out_dir,
          "files": {f: os.path.join(job.out_dir, f) for f in files}, "summary": snap["summary"]})
    return 0 if snap["status"] == "done" else 1


def cmd_project(a):
    """Re-project a saved pilot (run_config.json) to another study size."""
    path = a.run if a.run.endswith(".json") else os.path.join(a.run, "run_config.json")
    with open(path, encoding="utf-8") as f:
        rc = json.load(f)
    s = rc.get("summary") or {}
    if "cost_per_record" not in s:
        raise UsageError("That run has no completed records to project from.")
    m = rc["model"]
    cfg_like = type("Cfg", (), {"provider": m["provider"], "model": m["model"]})()
    proj = costs.project(s, a.target_n, cfg_like)
    if not a.all_models:
        proj.pop("by_model", None)
    emit({"from_run": os.path.abspath(path), "model": m, "projection": proj})


def _read_inputs(paths, fmt=None):
    refs, files = [], []
    for p in paths:
        with open(p, "rb") as f:
            data = f.read()
        f_fmt = fmt or references.identify_format(p, data)
        got = references.read(data, f_fmt)
        for r in got:
            r["_source"] = os.path.basename(p)
        files.append({"file": os.path.abspath(p), "format": f_fmt, "records": len(got)})
        refs.extend(got)
    return refs, files


def _write_output(refs, path, fmt=None):
    fmt = fmt or references.identify_format(path)
    if not references.FORMATS.get(fmt, {}).get("write"):
        raise UsageError(f"Cannot write {fmt}. Writable formats: " +
                         ", ".join(k for k, v in references.FORMATS.items() if v["write"]))
    clean = [{k: v for k, v in r.items() if not k.startswith("_")} for r in refs]
    with open(path, "wb") as f:
        f.write(references.write(clean, fmt))
    return fmt


def cmd_formats(a):
    emit({"formats": references.public_formats()})


def cmd_convert(a):
    refs, files = _read_inputs(a.input, a.input_format)
    fmt = _write_output(refs, a.output, a.format)
    emit({"status": "done", "inputs": files, "output": os.path.abspath(a.output), "format": fmt, "records": len(refs)})


def cmd_dedupe(a):
    refs, files = _read_inputs(a.input, a.input_format)
    settings = {"match_doi": not a.no_doi, "match_isbn": not a.no_isbn, "strict_authors": a.strict_authors,
                "doi_sanity_check": not a.no_doi_check, "jaro_winkler_min": a.jaro_winkler,
                "levenshtein_max": a.levenshtein}
    res = dedupe_mod.deduplicate(refs, settings)
    out = {"status": "done", "inputs": files, "n_input": res["n_input"], "n_unique": res["n_unique"],
           "n_duplicates": res["n_duplicates"], "by_reason": res["by_reason"], "settings": settings}
    if a.output:
        out["output"] = os.path.abspath(a.output)
        out["format"] = _write_output(res["unique"], a.output, a.format)
    if a.report:
        import csv as _csv
        with open(a.report, "w", newline="", encoding="utf-8-sig") as f:
            w = _csv.writer(f)
            w.writerow(["group", "role", "reason", "row", "matched_with_row", "source_file", "title", "authors",
                        "year", "journal", "doi", "conflicting_fields"])
            for gi, g in enumerate(res["groups"], 1):
                for role, idx, reason, partner, conf in [("kept", g["keep"], "", "", {})] + \
                        [("duplicate", d["index"], d["reason"], d["matched_with"] + 1, d["conflicts"]) for d in g["duplicates"]]:
                    r = refs[idx]
                    w.writerow([gi, role, reason, idx + 1, partner, r.get("_source", ""), r.get("title", ""),
                                "; ".join(r.get("authors") or []), r.get("year", ""), r.get("journal", ""),
                                references.fields.get_doi(r) or "", "; ".join(sorted(conf))])
        out["report"] = os.path.abspath(a.report)
    emit(out)


def cmd_export(a):
    """Write a finished title/abstract run's records as a reference file with the AI decision."""
    run = a.run if os.path.isdir(a.run) else os.path.dirname(a.run)
    fmt = a.format or references.identify_format(a.output)
    data, n = jobs.export_results(run, fmt, a.decision)
    with open(a.output, "wb") as f:
        f.write(data)
    emit({"status": "done", "run": os.path.abspath(run), "output": os.path.abspath(a.output), "format": fmt,
          "decision": a.decision, "records": n})


def cmd_serve(a):
    sys.argv = ["app.py", "--host", a.host, "--port", str(a.port)] + (["--no-browser"] if a.no_browser else [])
    sys.path.insert(0, ROOT)
    import app  # noqa: E402
    app.main()


# ----------------------------------------------------------------- main

def make_parser():
    p = argparse.ArgumentParser(prog="reviewcopilot", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("models", help="List providers, models and prices (JSON)")
    s.add_argument("--provider"); s.set_defaults(fn=cmd_models)

    s = sub.add_parser("frameworks", help="List eligibility frameworks and their elements (JSON)")
    s.set_defaults(fn=cmd_frameworks)

    s = sub.add_parser("init-criteria", help="Write a criteria JSON template for a framework")
    s.add_argument("--framework", required=True); s.add_argument("--element", action="append", default=[])
    s.add_argument("-o", "--output"); s.set_defaults(fn=cmd_init_criteria)

    s = sub.add_parser("inspect", help="Show a CSV's columns, guessed mappings and human-decision values")
    s.add_argument("--input", required=True); s.add_argument("--human-col"); s.set_defaults(fn=cmd_inspect)

    s = sub.add_parser("estimate", help="Quick cost estimate with no API calls")
    add_data_args(s); add_criteria_args(s)
    s.add_argument("--provider", choices=sorted(llm.load_catalog()["providers"].keys()))
    s.add_argument("--model"); s.add_argument("--api-key"); s.add_argument("--base-url")
    s.add_argument("--effort", default="low"); s.add_argument("--temperature", type=float, default=0.0)
    s.add_argument("--max-output-tokens", type=int, default=16000)
    s.add_argument("--service-tier", choices=["default", "flex"], default="default")
    s.add_argument("--input-price", type=float); s.add_argument("--output-price", type=float)
    s.add_argument("--target-n", type=int, help="Project to this many records/articles")
    s.add_argument("--out-tokens", type=int, help="Assumed output tokens per screened record")
    s.add_argument("--all-models", action="store_true", help="Include the price comparison for every model")
    add_reviewer_args(s)
    s.set_defaults(fn=cmd_estimate)

    s = sub.add_parser("screen", help="Screen records/PDFs (or a random pilot sample with --pilot N)")
    add_data_args(s); add_criteria_args(s); add_model_args(s); add_reviewer_args(s)
    s.add_argument("--pilot", type=int, metavar="N", help="Screen a random sample of N and project the cost")
    s.add_argument("--target-n", type=int, help="[pilot] size of the full study (default: all input records)")
    s.add_argument("--seed", type=int, default=2023)
    s.add_argument("--max-cost", type=float, metavar="USD", help="Abort before starting if the quick estimate exceeds this")
    s.add_argument("--max-retries", type=int, default=3)
    s.add_argument("--out", help=f"Results folder (default {DEFAULT_OUT})")
    s.add_argument("--name"); s.add_argument("--quiet", action="store_true", help="No progress on stderr")
    s.set_defaults(fn=cmd_screen)

    s = sub.add_parser("project", help="Re-project a saved pilot run to a different study size")
    s.add_argument("--run", required=True, help="Results folder of a pilot run (or its run_config.json)")
    s.add_argument("--target-n", type=int, required=True)
    s.add_argument("--all-models", action="store_true"); s.set_defaults(fn=cmd_project)

    s = sub.add_parser("formats", help="List supported reference file formats")
    s.set_defaults(fn=cmd_formats)

    s = sub.add_parser("convert", help="Convert reference files between formats (RIS, PubMed, EndNote, BibTeX, CSV, JSON)")
    s.add_argument("--input", nargs="+", required=True, help="One or more input files (merged)")
    s.add_argument("--output", required=True, help="Output file; format from its extension unless --format")
    s.add_argument("--format", help="Output format id (see `formats`)")
    s.add_argument("--input-format", help="Force the input format instead of detecting it")
    s.set_defaults(fn=cmd_convert)

    s = sub.add_parser("dedupe", help="Merge search results and remove duplicates (Systematic Review Accelerator rules)")
    s.add_argument("--input", nargs="+", required=True, help="One or more files from different databases")
    s.add_argument("--output", help="Write the unique records here (format from extension unless --format)")
    s.add_argument("--format", help="Output format id (see `formats`)")
    s.add_argument("--input-format", help="Force the input format instead of detecting it")
    s.add_argument("--report", help="CSV listing every duplicate group, reason and conflicting fields")
    s.add_argument("--no-doi", action="store_true", help="Do not match on DOI")
    s.add_argument("--no-doi-check", action="store_true", help="Treat every shared DOI as a duplicate (original SRA)")
    s.add_argument("--no-isbn", action="store_true", help="Do not match on ISBN/ISSN")
    s.add_argument("--strict-authors", action="store_true", help="Also require the first authors' surnames to match")
    s.add_argument("--jaro-winkler", type=float, default=0.9, help="Title similarity threshold (default 0.9)")
    s.add_argument("--levenshtein", type=int, default=10, help="Max title edits (default 10)")
    s.set_defaults(fn=cmd_dedupe)

    s = sub.add_parser("export", help="Export a title/abstract run's records (with AI decisions) as RIS, EndNote, BibTeX…")
    s.add_argument("--run", required=True, help="Run folder (from `screen`) or its run_config.json")
    s.add_argument("--output", required=True)
    s.add_argument("--format", help="Output format id (default: from the output extension)")
    s.add_argument("--decision", default="Include", choices=["Include", "Exclude", "all"])
    s.set_defaults(fn=cmd_export)

    s = sub.add_parser("serve", help="Start the web app")
    s.add_argument("--host", default="127.0.0.1"); s.add_argument("--port", type=int, default=5050)
    s.add_argument("--no-browser", action="store_true"); s.set_defaults(fn=cmd_serve)
    return p


def main(argv=None):
    parser = make_parser()
    a = parser.parse_args(argv)
    try:
        rc = a.fn(a)
        return rc or 0
    except UsageError as e:
        emit({"status": "error", "error": str(e), "type": "usage"})
        return 2
    except FileNotFoundError as e:
        emit({"status": "error", "error": str(e), "type": "usage"})
        return 2
    except llm.LLMError as e:
        emit({"status": "error", "error": str(e), "type": "api"})
        return 1
    except Exception as e:  # noqa: BLE001
        emit({"status": "error", "error": f"{type(e).__name__}: {e}", "type": "runtime"})
        return 1


if __name__ == "__main__":
    sys.exit(main())
