"""Eligibility-criteria frameworks for systematic and scoping reviews.

Each framework is a list of elements. The AI extracts each element from an
article and compares it with the reviewer's target criteria for that element.
The element ``key`` becomes a column name in the output CSV.
"""

FRAMEWORKS = {
    "PICOS": {
        "name": "PICOS",
        "use": "Intervention reviews (the original ReviewCopilot framework)",
        "elements": [
            ("Population", "P", "Population / participants"),
            ("Intervention", "I", "Intervention"),
            ("Comparison", "C", "Comparator / control"),
            ("Outcome", "O", "Outcomes"),
            ("Study_type", "S", "Study design"),
        ],
    },
    "PICO": {
        "name": "PICO",
        "use": "Clinical questions about interventions",
        "elements": [
            ("Population", "P", "Population / participants"),
            ("Intervention", "I", "Intervention"),
            ("Comparison", "C", "Comparator / control"),
            ("Outcome", "O", "Outcomes"),
        ],
    },
    "PICOT": {
        "name": "PICOT",
        "use": "Intervention questions where follow-up time matters",
        "elements": [
            ("Population", "P", "Population / participants"),
            ("Intervention", "I", "Intervention"),
            ("Comparison", "C", "Comparator / control"),
            ("Outcome", "O", "Outcomes"),
            ("Timing", "T", "Timing / duration of follow-up"),
        ],
    },
    "PICOTS": {
        "name": "PICOTS",
        "use": "AHRQ-style comparative effectiveness reviews (Timing, Setting)",
        "elements": [
            ("Population", "P", "Population / participants"),
            ("Intervention", "I", "Intervention"),
            ("Comparison", "C", "Comparator / control"),
            ("Outcome", "O", "Outcomes"),
            ("Timing", "T", "Timing / duration of follow-up"),
            ("Setting", "S", "Setting (e.g., hospital, community, country)"),
        ],
    },
    "PICOTSS": {
        "name": "PICOTSS",
        "use": "PICO plus Timing, Setting, and Study design",
        "elements": [
            ("Population", "P", "Population / participants"),
            ("Intervention", "I", "Intervention"),
            ("Comparison", "C", "Comparator / control"),
            ("Outcome", "O", "Outcomes"),
            ("Timing", "T", "Timing / duration of follow-up"),
            ("Setting", "S", "Setting (e.g., hospital, community, country)"),
            ("Study_design", "S", "Study design"),
        ],
    },
    "PECO": {
        "name": "PECO",
        "use": "Exposure / environmental / observational questions",
        "elements": [
            ("Population", "P", "Population / participants"),
            ("Exposure", "E", "Exposure"),
            ("Comparator", "C", "Comparator (unexposed / lower exposure)"),
            ("Outcome", "O", "Outcomes"),
        ],
    },
    "PECOS": {
        "name": "PECOS",
        "use": "Exposure questions with study-design restrictions",
        "elements": [
            ("Population", "P", "Population / participants"),
            ("Exposure", "E", "Exposure"),
            ("Comparator", "C", "Comparator (unexposed / lower exposure)"),
            ("Outcome", "O", "Outcomes"),
            ("Study_design", "S", "Study design"),
        ],
    },
    "PCC": {
        "name": "PCC",
        "use": "Scoping reviews (JBI): Population, Concept, Context",
        "elements": [
            ("Population", "P", "Population / participants"),
            ("Concept", "C", "Concept (phenomenon, intervention, or topic)"),
            ("Context", "C", "Context (setting, culture, geography)"),
        ],
    },
    "SPIDER": {
        "name": "SPIDER",
        "use": "Qualitative and mixed-methods evidence",
        "elements": [
            ("Sample", "S", "Sample"),
            ("Phenomenon_of_interest", "PI", "Phenomenon of interest"),
            ("Design", "D", "Design (e.g., interviews, focus groups)"),
            ("Evaluation", "E", "Evaluation (experiences, views, attitudes)"),
            ("Research_type", "R", "Research type (qualitative, quantitative, mixed)"),
        ],
    },
    "SPICE": {
        "name": "SPICE",
        "use": "Service evaluation, health policy, social science",
        "elements": [
            ("Setting", "S", "Setting"),
            ("Perspective", "P", "Perspective (whose viewpoint)"),
            ("Intervention", "I", "Intervention / phenomenon of interest"),
            ("Comparison", "C", "Comparison"),
            ("Evaluation", "E", "Evaluation (how success is measured)"),
        ],
    },
    "PIRD": {
        "name": "PIRD",
        "use": "Diagnostic test accuracy reviews",
        "elements": [
            ("Population", "P", "Population / participants"),
            ("Index_test", "I", "Index test"),
            ("Reference_standard", "R", "Reference standard"),
            ("Diagnosis", "D", "Diagnosis / target condition"),
        ],
    },
    "PFO": {
        "name": "PFO",
        "use": "Prognostic factor reviews",
        "elements": [
            ("Population", "P", "Population / participants"),
            ("Prognostic_factor", "F", "Prognostic factor"),
            ("Outcome", "O", "Outcomes"),
        ],
    },
    "CoCoPop": {
        "name": "CoCoPop",
        "use": "Prevalence and incidence reviews",
        "elements": [
            ("Condition", "Co", "Condition"),
            ("Context", "Co", "Context (setting, geography, time)"),
            ("Population", "Pop", "Population"),
        ],
    },
    "ECLIPSE": {
        "name": "ECLIPSE",
        "use": "Health policy and management questions",
        "elements": [
            ("Expectation", "E", "Expectation (what the information is for)"),
            ("Client_group", "C", "Client group (recipients of the service)"),
            ("Location", "L", "Location"),
            ("Impact", "I", "Impact (what would change)"),
            ("Professionals", "P", "Professionals involved"),
            ("Service", "SE", "Service"),
        ],
    },
}


def public_frameworks():
    """JSON-friendly description for the web UI."""
    out = []
    for key, fw in FRAMEWORKS.items():
        out.append({
            "key": key,
            "name": fw["name"],
            "use": fw["use"],
            "elements": [{"key": k, "letter": l, "label": lab} for k, l, lab in fw["elements"]],
        })
    out.append({
        "key": "CUSTOM",
        "name": "Custom",
        "use": "Define your own elements",
        "elements": [],
    })
    return out


def _safe_key(label):
    key = "".join(ch if (ch.isascii() and ch.isalnum()) else "_" for ch in label.strip())
    key = "_".join(p for p in key.split("_") if p)
    return key or "Element"


def resolve_elements(framework_key, custom_elements=None):
    """Return a list of (key, letter, label) for the chosen framework."""
    if framework_key == "CUSTOM":
        elements = []
        seen = set()
        for label in custom_elements or []:
            label = str(label).strip()
            if not label:
                continue
            key = _safe_key(label)
            base, i = key, 2
            while key in seen:
                key = f"{base}_{i}"
                i += 1
            seen.add(key)
            elements.append((key, label[:1].upper(), label))
        if not elements:
            raise ValueError("A custom framework needs at least one element.")
        return elements
    if framework_key not in FRAMEWORKS:
        raise ValueError(f"Unknown framework: {framework_key}")
    return FRAMEWORKS[framework_key]["elements"]


def framework_name(framework_key, elements):
    if framework_key == "CUSTOM":
        return "custom framework (" + ", ".join(lab for _, _, lab in elements) + ")"
    return FRAMEWORKS[framework_key]["name"]


def format_criteria(elements, criteria, additional=""):
    """Turn per-element criteria text into the 'targeted criteria' block."""
    lines = []
    for key, letter, label in elements:
        text = (criteria or {}).get(key, "").strip()
        lines.append(f"- {label} ({letter}): {text if text else 'Any / not restricted.'}")
    if additional and additional.strip():
        lines.append(f"- Additional criteria: {additional.strip()}")
    return "\n".join(lines)
