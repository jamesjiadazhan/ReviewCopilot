"""Score ReviewCopilot runs on the Juice example review against the human decisions,
side by side with the original published ReviewCopilot outputs in Juice.zip.

    python examples/evaluate_examples.py --results low=workspace/examples/results_low \\
        --results none=workspace/examples/results_none --results medium=workspace/examples/results_medium

Scoring follows the original human_decision_alignment.py: the headline number is the share
of studies humans finally included (Full_text_include) that the AI also included.
"""
import argparse
import csv
import difflib
import glob
import json
import os
import re

csv.field_size_limit(10**9)
ap = argparse.ArgumentParser()
ap.add_argument("--examples", default="workspace/examples", help="folder with the unzipped example datasets")
ap.add_argument("--results", action="append", default=[], metavar="LABEL=DIR",
                help="a folder of ReviewCopilot runs, optionally labelled (repeatable)")
ap.add_argument("--json", help="also write the full report to this file")
args = ap.parse_args()
E = args.examples
RUNS = []
for item in args.results or ["app=workspace/examples/results_low"]:
    label, _, folder = item.partition("=") if "=" in item else (os.path.basename(item.rstrip("/")), "", item)
    RUNS.append((label, folder))


def load(path):
    return list(csv.DictReader(open(path, encoding="utf-8-sig", errors="replace")))


def newest(folder, name, pattern):
    files = sorted(glob.glob(os.path.join(folder, "*", pattern)), key=os.path.getmtime, reverse=True)
    for f in files:
        cfg = json.load(open(os.path.join(os.path.dirname(f), "run_config.json")))
        if cfg["settings"].get("name") == name and cfg.get("status", "done") == "done":
            return f, cfg
    return None, None


def is_inc(r):
    return (r.get("AI_Decision") or r.get("Decision") or "").strip().lower() == "include"


def ta_metrics(rows):
    fi = [r for r in rows if r["Human_Decision"] == "Full_text_include"]
    adv = [r for r in rows if r["Human_Decision"].startswith("Full_text")]
    exc = [r for r in rows if r["Human_Decision"] in ("Title_abstract_exclude", "general_exclude")]
    ai_inc = sum(is_inc(r) for r in rows)
    return {"final": f"{sum(is_inc(r) for r in fi)}/{len(fi)}",
            "final_recall": sum(is_inc(r) for r in fi) / len(fi),
            "sens": sum(is_inc(r) for r in adv) / len(adv) if adv else None,
            "spec": sum(not is_inc(r) for r in exc) / len(exc) if exc else None,
            "ai_includes": ai_inc, "saved": 1 - ai_inc / len(rows),
            "missed": [r["title"][:80] for r in fi if not is_inc(r)]}


def settings_label(cfg):
    m = cfg["model"]
    t = m.get("temperature_sent", m.get("temperature"))
    return f"{m['model']} effort={m.get('effort_sent') or m.get('effort') or '-'} T={'default' if t is None else t}"


def fmt(x, pct=False):
    if x is None:
        return "–"
    return f"{x:.1%}" if pct else f"{x:.3f}"


report = {"title_abstract": {}, "full_text": {}}
TA = {"juice_ta": "Juice/title_abstract_screening/Juice_AI_human_final.csv"}

print("\n=== TITLE/ABSTRACT: AI Include vs human ===")
print(f"{'dataset':15}{'run':10}{'final incl.':>12}{'TA sens':>9}{'TA spec':>9}{'AI incl':>8}{'saved':>8}{'cost':>8}  settings")
for name, orig in TA.items():
    entries = [("original", ta_metrics(load(os.path.join(E, orig))), None, "published run (GPT-4 era, T=0)")]
    for label, folder in RUNS:
        f, cfg = newest(folder, name, "title_abstract_results.csv")
        if f:
            entries.append((label, ta_metrics(load(f)), cfg["summary"]["cost"], settings_label(cfg)))
    for label, m, cost, st in entries:
        print(f"{name:15}{label:10}{m['final']:>12}{fmt(m['sens']):>9}{fmt(m['spec']):>9}{m['ai_includes']:>8}"
              f"{fmt(m['saved'], True):>8}{'' if cost is None else '$%.3f' % cost:>8}  {st}")
    report["title_abstract"][name] = {label: {**m, "cost": cost, "settings": st} for label, m, cost, st in entries}
    print()


# ------------------------------------------------------------- full text
def norm(t):
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", (t or "").lower()).split())


juice_h = load(os.path.join(E, "Juice/full_text_screening/Juice_human_final_full_text.csv"))
juice_titles = {r["title"]: r["Human_Decision"] == "Full_text_include" for r in juice_h}
file_to_title = {}
for r in load(os.path.join(E, "Juice/full_text_screening/Review_Copilot_results_run1/Juice_full_text_PICOS_DR_run1.csv")):
    file_to_title.setdefault(r["file_name"], r["title"])


def juice_truth(r):
    best, score = None, 0
    for cand in (r.get("title", ""), file_to_title.get(r["file_name"], "")):
        if not cand:
            continue
        for h in juice_titles:
            s = difflib.SequenceMatcher(None, norm(cand), norm(h)).ratio()
            if s > score:
                best, score = h, s
    return juice_titles[best] if best and score >= 0.6 else None


def ft_metrics(rows, truth):
    tp = fp = tn = fn = 0
    for r in rows:
        t = truth(r)
        if t is None:
            continue
        ai = is_inc(r)
        tp += t and ai; fn += t and not ai; fp += (not t) and ai; tn += (not t) and not ai
    return {"tp": tp, "fn": fn, "fp": fp, "tn": tn,
            "recall": tp / (tp + fn) if tp + fn else None, "spec": tn / (tn + fp) if tn + fp else None}


FT = {"juice_ft": (juice_truth, ["Juice/full_text_screening/Review_Copilot_results_run1/Juice_full_text_PICOS_DR_run1.csv",
                                 "Juice/full_text_screening/Review_Copilot_results_run2/Juice_full_text_PICOS_DR_run2.csv"])}
print("=== FULL TEXT: AI Include vs human final decision ===")
print(f"{'dataset':15}{'run':10}{'recall':>8}{'spec':>8}{'TP/FN/FP/TN':>14}{'cost':>8}  settings")
for name, (truth, origs) in FT.items():
    entries = [(f"orig. {i}", ft_metrics(load(os.path.join(E, p)), truth), None, "published run (GPT-4 era, T=0)")
               for i, p in enumerate(origs, 1)]
    for label, folder in RUNS:
        f, cfg = newest(folder, name, "full_text_results.csv")
        if f:
            entries.append((label, ft_metrics(load(f), truth), cfg["summary"]["cost"], settings_label(cfg)))
    for label, m, cost, st in entries:
        print(f"{name:15}{label:10}{fmt(m['recall']):>8}{fmt(m['spec']):>8}"
              f"{'%d/%d/%d/%d' % (m['tp'], m['fn'], m['fp'], m['tn']):>14}{'' if cost is None else '$%.3f' % cost:>8}  {st}")
    report["full_text"][name] = {label: {**m, "cost": cost, "settings": st} for label, m, cost, st in entries}
    print()

if args.json:
    json.dump(report, open(args.json, "w"), indent=1)
    print(f"Full report: {args.json}")
