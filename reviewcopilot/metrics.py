"""Agreement between AI decisions and human decisions (AI 'Include' = positive)."""


def agreement(rows, human_include_values):
    positives = {str(v).strip().lower() for v in human_include_values}
    tp = fp = tn = fn = 0
    for r in rows:
        ai = r.get("AI_Decision")
        if ai not in ("Include", "Exclude") or "Human_Decision" not in r:
            continue
        human_pos = str(r["Human_Decision"]).strip().lower() in positives
        ai_pos = ai == "Include"
        if ai_pos and human_pos:
            tp += 1
        elif ai_pos and not human_pos:
            fp += 1
        elif not ai_pos and human_pos:
            fn += 1
        else:
            tn += 1

    def div(a, b):
        return a / b if b else None

    n = tp + fp + tn + fn
    sens, ppv = div(tp, tp + fn), div(tp, tp + fp)
    return {
        "n": n, "tp": tp, "fp": fp, "tn": tn, "fn": fn,
        "sensitivity": sens,
        "specificity": div(tn, tn + fp),
        "ppv": ppv,
        "npv": div(tn, tn + fn),
        "accuracy": div(tp + tn, n),
        "f1": div(2 * sens * ppv, sens + ppv) if sens is not None and ppv is not None and (sens + ppv) else None,
        "workload_saved": div(tn + fn, n),
    }
