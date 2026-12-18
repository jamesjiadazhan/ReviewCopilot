"""Cost estimation: summarize a (pilot) run and project it to a full study."""

import random
import statistics

from . import llm, screening
from .frameworks import resolve_elements

CHARS_PER_TOKEN = 4.0  # rough rule of thumb for English text
# Quick estimates with an arbiter assume it sees this share of records (two-reviewer
# conflict rates on the benchmark reviews were about 2-22%); a pilot measures the real rate.
ASSUMED_CONFLICT_RATE = 0.15
# A second reviewer in "check" mode reads reviewer 1's extraction instead of the article. Its input,
# as a share of reviewer 1's input, measured on the benchmark (GPT-6 Luna, four reviews):
CHECK_INPUT_SHARE = {"ta": 0.7, "ft": 0.15}


def check_input_share(stage):
    return CHECK_INPUT_SHARE.get(stage, 1.0)


def _bootstrap_mean_ci(values, reps=2000, seed=7):
    if not values:
        return 0.0, 0.0
    if len(values) == 1:
        return values[0], values[0]
    rng = random.Random(seed)
    n = len(values)
    means = sorted(sum(rng.choice(values) for _ in range(n)) / n for _ in range(reps))
    return means[int(0.025 * reps)], means[int(0.975 * reps) - 1]


def job_summary(job):
    units = job.units
    n = len(units)
    completed = [u for u in units if not u.get("error")]
    decided = [u for u in completed if u["decision"] in ("Include", "Exclude")]
    n_inc = sum(1 for u in decided if u["decision"] == "Include")
    elapsed = (job.finished or 0) - job.started
    s = {
        "n_records": n,
        "n_ai": sum(1 for u in units if u.get("ai")),
        "n_pre_ai_excluded": sum(1 for u in units if not u.get("ai") and not u.get("error")),
        "n_errors": sum(1 for u in units if u.get("error")),
        "n_include": n_inc,
        "include_rate": (n_inc / len(decided)) if decided else None,
        "input_tokens": job.in_tokens,
        "output_tokens": job.out_tokens,
        "cost": round(job.cost, 6),
        "elapsed_sec": round(elapsed, 1),
        "prices": {"input": job.cfg.input_price, "output": job.cfg.output_price},
    }
    rv = getattr(job, "reviewers", None)
    if rv:
        st = job.review_stats
        both = st["agreed"] + st["conflicts"]
        s["reviewers"] = {
            "primary": job.cfg.model, "second": rv["second"].model, "conflict": rv["conflict"],
            "mode": rv.get("mode", "independent"),
            "arbiter": rv["arbiter"].model if rv.get("arbiter") else None,
            "cost_by_reviewer": {k: round(v, 6) for k, v in job.cost_by_role.items() if k != "arbiter" or rv.get("arbiter")},
            **st, "conflict_rate": (st["conflicts"] / both) if both else None,
        }
    if not completed:
        return s

    # Per-record figures use *total* spend (incl. retries and failed attempts)
    # spread over the completed records, so the projection is not optimistic.
    unit_costs = [u["cost"] for u in completed]
    sum_unit = sum(unit_costs)
    overhead = (job.cost / sum_unit) if sum_unit > 0 else 1.0
    per_rec = job.cost / len(completed)
    lo, hi = _bootstrap_mean_ci(unit_costs)
    s.update({
        "cost_per_record": per_rec,
        "cost_per_record_ci": [lo * overhead, hi * overhead],
        "in_tokens_per_record": job.in_tokens / len(completed),
        "out_tokens_per_record": job.out_tokens / len(completed),
        "sec_per_record": elapsed / len(completed) if elapsed else None,
        "retry_overhead": overhead,
    })
    ai_units = [u for u in completed if u.get("ai")]
    if ai_units:
        s["out_tokens_sd_per_ai_record"] = statistics.pstdev([u["out"] for u in ai_units]) if len(ai_units) > 1 else 0

    if job.pilot:
        target = int(job.settings.get("target_n") or 0)
        if target > 0:
            s["projection"] = project(s, target, job.cfg, job.settings.get("price_overrides"),
                                      multi=bool(rv))
    return s


def project(s, target_n, cfg, price_overrides=None, multi=None):
    """Project a summary (per-record figures) to target_n records."""
    per = s.get("cost_per_record", 0.0)
    lo, hi = s.get("cost_per_record_ci", [per, per])
    out = {
        "target_n": target_n,
        "cost": per * target_n,
        "cost_ci": [lo * target_n, hi * target_n],
        "input_tokens": s.get("in_tokens_per_record", 0) * target_n,
        "output_tokens": s.get("out_tokens_per_record", 0) * target_n,
        "time_sec": (s.get("sec_per_record") or 0) * target_n,
    }
    if s.get("include_rate") is not None:
        out["expected_includes"] = s["include_rate"] * target_n
    if multi is None:
        multi = bool(s.get("reviewers"))
    if multi:
        # Tokens come from several models, so re-pricing them as one model would mislead.
        out["by_model"] = []
        out["note"] = "Measured with two AI reviewers (and the arbiter on conflicts); the projection includes all of them."
        return out
    out["by_model"] = compare_models(s.get("in_tokens_per_record", 0),
                                     s.get("out_tokens_per_record", 0), target_n, cfg, price_overrides)
    return out


def compare_models(in_per, out_per, n, current_cfg=None, price_overrides=None):
    """Re-price the measured token usage with every model in the catalog."""
    cat = llm.load_catalog()
    overrides = price_overrides or {}
    rows = []
    for m in cat["models"]:
        key = f"{m['provider']}:{m['id']}"
        pin = overrides.get(key, {}).get("input", m["input"])
        pout = overrides.get(key, {}).get("output", m["output"])
        rows.append({
            "provider": m["provider"], "provider_label": cat["providers"][m["provider"]]["label"],
            "model": m["id"], "label": m["label"], "reasoning": m.get("reasoning", False),
            "input_price": pin, "output_price": pout,
            "cost": (in_per * pin + out_per * pout) * n / 1_000_000,
            "current": bool(current_cfg and current_cfg.provider == m["provider"] and current_cfg.model == m["id"]),
        })
    rows.sort(key=lambda r: r["cost"])
    return rows


def quick_estimate(kind, settings, data, cfg_like, out_tokens_per_record, target_n=None, price_overrides=None):
    """Estimate cost without calling any API: build the real prompts and
    approximate tokens from character counts (~4 characters per token)."""
    elements = resolve_elements(settings["framework"], settings.get("custom_elements"))
    sys_tok = len(screening.SYSTEM_PROMPT) / CHARS_PER_TOKEN
    if kind == "ta":
        to_screen, pre = screening.build_ta_records(data["rows"], data["cols"], settings)
        bs = max(1, int(settings.get("batch_size", 2)))
        in_tok = 0.0
        for i in range(0, len(to_screen), bs):
            batch = to_screen[i:i + bs]
            p = screening.ta_prompt(batch, elements, settings["framework"], settings.get("criteria", {}), settings)
            in_tok += len(p) / CHARS_PER_TOKEN + sys_tok
        n_total = len(data["rows"])
        n_ai = len(to_screen)
        extra = {"n_pre_ai_excluded": len(pre)}
    else:
        in_tok, n_ai, notes = 0.0, 0, 0
        for path in data["paths"]:
            try:
                text, _, _ = screening.prepare_full_text(path, settings)
            except Exception:  # noqa: BLE001
                continue
            p = screening.ft_prompt("x.pdf", text, elements, settings["framework"], settings.get("criteria", {}), settings)
            in_tok += len(p) / CHARS_PER_TOKEN + sys_tok
            n_ai += 1
        n_total = len(data["paths"])
        extra = {}
    out_tok = n_ai * out_tokens_per_record
    in_per = in_tok / n_total if n_total else 0
    out_per = out_tok / n_total if n_total else 0
    n = int(target_n or n_total)
    return {
        "n_records": n_total, "n_ai": n_ai, "target_n": n,
        "in_tokens_per_record": in_per, "out_tokens_per_record": out_per,
        "input_tokens": in_per * n, "output_tokens": out_per * n,
        "by_model": compare_models(in_per, out_per, n, cfg_like, price_overrides),
        **extra,
    }
