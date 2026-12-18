"""ReviewCopilot local web app.

Run:   python app.py            (then open http://127.0.0.1:5050)
       python app.py --port 8000 --no-browser
"""

import argparse
import os
import threading
import uuid
import webbrowser
from collections import Counter

from flask import Flask, abort, jsonify, request, send_from_directory
from werkzeug.utils import secure_filename

from reviewcopilot import costs, jobs, llm, references, screening
from reviewcopilot.references import dedupe
from reviewcopilot.frameworks import public_frameworks

ROOT = os.path.dirname(os.path.abspath(__file__))
WORKSPACE = os.environ.get("REVIEWCOPILOT_WORKSPACE", os.path.join(ROOT, "workspace"))
UPLOAD_DIR = os.path.join(WORKSPACE, "uploads")
RESULTS_DIR = os.path.join(WORKSPACE, "results")
os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(RESULTS_DIR, exist_ok=True)

app = Flask(__name__, static_folder="static", static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = 4 * 1024 ** 3  # 4 GB of PDFs is plenty
app.config["MAX_FORM_PARTS"] = 200_000           # allow uploading thousands of PDFs at once
app.json.sort_keys = False  # keep CSV column order in API responses

UPLOADS = {}    # upload_id -> {"type": "csv"|"pdfs", ...}
LIBRARIES = {}  # library_id -> imported references for deduplication


def err(msg, code=400):
    return jsonify({"error": msg}), code


@app.errorhandler(Exception)
def handle_any(e):
    from werkzeug.exceptions import HTTPException
    if isinstance(e, HTTPException):
        return err(e.description, e.code)
    if isinstance(e, (ValueError, llm.LLMError)):
        return err(str(e))
    app.logger.exception(e)
    return err(f"{type(e).__name__}: {e}", 500)


@app.get("/")
def index():
    return send_from_directory(os.path.join(ROOT, "static"), "index.html")


# ------------------------------------------------------------- metadata

@app.get("/api/catalog")
def catalog():
    cat = llm.load_catalog()
    providers = {}
    for key, p in cat["providers"].items():
        providers[key] = {**p, "env_key_set": bool(os.environ.get(p["env_key"]))}
    return jsonify({"providers": providers, "models": cat["models"],
                    "prices_as_of": cat.get("prices_as_of", "")})


@app.get("/api/frameworks")
def frameworks():
    return jsonify({"frameworks": public_frameworks(),
                    "default_exclusion_keywords": screening.DEFAULT_EXCLUSION_KEYWORDS,
                    "formats": references.public_formats()})


@app.post("/api/test-connection")
def test_connection():
    cfg = llm.ModelConfig.from_request(request.get_json(force=True))
    cfg.max_output_tokens = max(cfg.max_output_tokens, 2000)
    try:
        res = llm.complete(cfg, "Answer with JSON only.", 'Reply with exactly {"ok": true}')
    except llm.LLMError:
        raise
    except Exception as e:  # noqa: BLE001
        return err(f"Could not reach {cfg.base_url} ({type(e).__name__}: {e}). Check the base URL and your network.")
    return jsonify({"ok": True, "reply": res.text[:200], "input_tokens": res.input_tokens,
                    "output_tokens": res.output_tokens,
                    "cost": cfg.cost(res.input_tokens, res.output_tokens)})


# ---------------------------------------------------------------- uploads

@app.post("/api/upload/csv")
def upload_csv():
    """Records for title/abstract screening: CSV/TSV, RIS, PubMed, EndNote, BibTeX or JSON."""
    f = request.files.get("file")
    if not f:
        return err("No file uploaded.")
    raw = f.read()
    fmt, columns, rows, refs = screening.read_records(raw, f.filename or "")
    uid = uuid.uuid4().hex[:10]
    path = os.path.join(UPLOAD_DIR, uid + "_" + secure_filename(f.filename or "records"))
    with open(path, "wb") as out:
        out.write(raw)
    return jsonify(_register_records(uid, f.filename, fmt, columns, rows, refs))


def _register_records(uid, filename, fmt, columns, rows, refs, format_title=None):
    UPLOADS[uid] = {"type": "csv", "rows": rows, "columns": columns, "filename": filename,
                    "refs": refs, "format": fmt}
    return {"upload_id": uid, "filename": filename, "columns": columns, "n_rows": len(rows),
            "format": fmt, "format_title": format_title or references.FORMATS[fmt]["title"],
            "guess": screening.guess_columns(columns), "preview": rows[:3]}


@app.get("/api/upload/<uid>/values")
def column_values(uid):
    up = UPLOADS.get(uid)
    col = request.args.get("col", "")
    if not up or up["type"] != "csv":
        return err("Unknown upload; please upload the file again.", 404)
    counts = Counter(str(r.get(col, "")).strip() for r in up["rows"])
    return jsonify({"values": [{"value": v, "count": c} for v, c in counts.most_common(50)]})


@app.post("/api/upload/pdfs")
def upload_pdfs():
    files = request.files.getlist("files")
    if not files:
        return err("No PDF files uploaded.")
    uid = uuid.uuid4().hex[:10]
    folder = os.path.join(UPLOAD_DIR, uid)
    os.makedirs(folder, exist_ok=True)
    used = set()
    for f in files:
        name = os.path.basename((f.filename or "").replace("\\", "/"))
        if not name.lower().endswith(".pdf") or name.startswith("._"):
            continue
        safe = secure_filename(name) or (uuid.uuid4().hex + ".pdf")
        base, i = safe[:-4], 2
        while safe.lower() in used:                 # same name in different subfolders
            safe = f"{base}_{i}.pdf"
            i += 1
        used.add(safe.lower())
        f.save(os.path.join(folder, safe))
    paths = screening.collect_pdfs(folder)
    if not paths:
        return err("None of the uploaded files were PDFs.")
    UPLOADS[uid] = {"type": "pdfs", "paths": paths, "folder": folder}
    return jsonify({"upload_id": uid, "n_files": len(paths),
                    "files": [os.path.basename(p) for p in paths][:500]})


def _normalize_path(raw):
    """Accept paths pasted from Finder, Terminal, Explorer or a file:// URL."""
    from urllib.parse import unquote, urlparse
    p = (raw or "").strip().strip('"').strip("'").strip()
    if p.startswith("file://"):
        p = unquote(urlparse(p).path)
        if os.name == "nt" and p.startswith("/") and len(p) > 2 and p[2] == ":":
            p = p[1:]
    if os.name != "nt" and "\\" in p and not os.path.exists(os.path.expanduser(p)):
        import re
        p = re.sub(r"\\(.)", r"\1", p)       # Terminal-escaped: My\ Folder\ \(2021\)
    p = os.path.expanduser(p)
    if os.path.isfile(p):                      # a PDF inside the folder was given
        p = os.path.dirname(p)
    return os.path.abspath(p) if p else ""


@app.post("/api/pdf-folder")
def pdf_folder():
    folder = _normalize_path(request.get_json(force=True).get("path"))
    if not folder:
        return err("Type or choose a folder first.")
    if not os.path.isdir(folder):
        return err(f"Folder not found: {folder}")
    problems = []
    paths = screening.collect_pdfs(folder, problems)
    if not paths:
        if problems:
            return err("Could not read this folder: " + problems[0] + ". On macOS, allow your terminal app under "
                       "System Settings > Privacy & Security > Files and Folders (or Full Disk Access), "
                       "or use 'Upload a whole folder' instead.")
        return err(f"No PDF files found in {folder} (subfolders are searched too).")
    uid = uuid.uuid4().hex[:10]
    UPLOADS[uid] = {"type": "pdfs", "paths": paths, "folder": folder}
    return jsonify({"upload_id": uid, "n_files": len(paths), "folder": folder,
                    "warnings": problems[:5],
                    "files": [os.path.relpath(p, folder) for p in paths][:500]})


# ------------------------------------------------------------ examples
# The published Juice review (Juice.zip) as a ready-made quick test. Unzipped once into the workspace.
EXAMPLES = {
    "juice": {
        "zip": os.path.join(ROOT, "Juice.zip"),
        "title": "Juice: 100% orange juice and markers of oxidative stress / inflammation (PROSPERO CRD42021235438)",
        "ta_file": "Juice/title_abstract_screening/Juice_human_final.csv",
        "ft_dir": "Juice/full_text_screening/All",
        "criteria": {"ta": "examples/criteria/juice_ta.json", "ft": "examples/criteria/juice_ft.json"},
        "keywords": "examples/criteria/juice_ta.keywords",
        "human": {"column": "Human_Decision", "include": ["Full_text_include", "Full_text_exclude"]},
        "note": {"ta": "1,183 records with human decisions: 85 advanced to full text, 22 finally included.",
                 "ft": "85 full-text PDFs: 22 included by the human reviewers."},
    },
}
_EXAMPLE_LOCK = threading.Lock()


def _example_dir(ex):
    """Unzip the example once (skipping macOS metadata) and return the folder that holds it."""
    import zipfile
    dest = os.path.join(WORKSPACE, "examples")
    marker = os.path.join(dest, os.path.basename(ex["zip"]) + ".unpacked")
    with _EXAMPLE_LOCK:
        if not os.path.exists(marker):
            if not os.path.exists(ex["zip"]):
                raise FileNotFoundError(f"Example data not found: {ex['zip']}")
            with zipfile.ZipFile(ex["zip"]) as z:
                for m in z.infolist():
                    n = m.filename
                    if n.startswith("__MACOSX/") or n.endswith(".DS_Store") or "/._" in n or ".." in n.split("/"):
                        continue
                    z.extract(m, dest)
            open(marker, "w").close()
    return dest


@app.get("/api/examples")
def list_examples():
    return jsonify({"examples": [{"id": k, "title": v["title"], "note": v["note"],
                                  "available": os.path.exists(v["zip"])} for k, v in EXAMPLES.items()]})


@app.post("/api/examples/<name>/<stage>")
def load_example(name, stage):
    import json as _json
    ex = EXAMPLES.get(name)
    if not ex or stage not in ("ta", "ft"):
        return err("Unknown example.", 404)
    try:
        dest = _example_dir(ex)
    except Exception as e:  # noqa: BLE001
        return err(f"Could not unpack the example: {e}")
    with open(os.path.join(ROOT, ex["criteria"][stage]), encoding="utf-8") as f:
        criteria = _json.load(f)
    out = {"example": name, "title": ex["title"], "note": ex["note"][stage], "criteria": criteria}
    uid = uuid.uuid4().hex[:10]
    if stage == "ta":
        path = os.path.join(dest, ex["ta_file"])
        with open(path, "rb") as f:
            raw = f.read()
        fmt, columns, rows, refs = screening.read_records(raw, os.path.basename(path))
        out.update(_register_records(uid, os.path.basename(path), fmt, columns, rows, refs))
        kw = os.path.join(ROOT, ex["keywords"])
        out["exclusion_keywords"] = open(kw, encoding="utf-8").read().strip() if os.path.exists(kw) else None
        out["human"] = ex["human"]
    else:
        folder = os.path.join(dest, ex["ft_dir"])
        paths = screening.collect_pdfs(folder)
        UPLOADS[uid] = {"type": "pdfs", "paths": paths, "folder": folder}
        out.update({"upload_id": uid, "n_files": len(paths), "folder": folder,
                    "files": [os.path.relpath(p, folder) for p in paths][:500]})
    return jsonify(out)


@app.post("/api/choose-folder")
def choose_folder():
    """Open the operating system's folder picker (the server runs on this computer)."""
    import platform
    import subprocess
    import sys
    try:
        if platform.system() == "Darwin":
            script = ('POSIX path of (choose folder with prompt "Choose the folder that contains your PDFs")')
            r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=600)
            if r.returncode != 0:
                return jsonify({"path": ""})       # user pressed Cancel
            return jsonify({"path": r.stdout.strip()})
        code = ("import tkinter as tk; from tkinter import filedialog; r=tk.Tk(); r.withdraw(); "
                "r.attributes('-topmost', True); print(filedialog.askdirectory(title='Choose the folder that contains your PDFs'))")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=600)
        return jsonify({"path": r.stdout.strip()})
    except Exception as e:  # noqa: BLE001
        return err(f"Could not open a folder picker here ({e}). Type the path or use 'Upload a whole folder'.")


def _data_for(kind, settings):
    up = UPLOADS.get(settings.get("upload_id", ""))
    if not up:
        raise ValueError("Please upload your data first (the server may have restarted).")
    if kind == "ta":
        if up["type"] != "csv":
            raise ValueError("Title/abstract screening needs a CSV upload.")
        cols = settings.get("columns") or {}
        if not cols.get("title") or not cols.get("abstract"):
            raise ValueError("Choose the title and abstract columns.")
        return {"rows": up["rows"], "cols": cols, "refs": up.get("refs")}
    if up["type"] != "pdfs":
        raise ValueError("Full-text screening needs PDF files.")
    return {"paths": up["paths"]}


# ------------------------------------------------------------------- jobs

@app.post("/api/jobs")
def create_job():
    body = request.get_json(force=True)
    kind = body.get("kind")
    if kind not in ("ta", "ft"):
        return err("kind must be 'ta' or 'ft'.")
    settings = body.get("settings") or {}
    try:
        data = _data_for(kind, settings)
        cfg = llm.ModelConfig.from_request(body.get("model") or {})
        reviewers = jobs.reviewers_from_request(body.get("reviewers"))
    except ValueError as e:
        return err(str(e))
    if settings.get("pilot") and not settings.get("target_n"):
        settings["target_n"] = len(data.get("rows") or data.get("paths") or [])
    job = jobs.start_job(kind, cfg, settings, data, RESULTS_DIR, reviewers)
    return jsonify({"job_id": job.id})


@app.get("/api/jobs")
def list_jobs():
    return jsonify({"jobs": [j.snapshot() for j in sorted(jobs.JOBS.values(), key=lambda j: -j.started)]})


@app.get("/api/jobs/<jid>")
def get_job(jid):
    job = jobs.JOBS.get(jid) or abort(404, "Unknown job")
    return jsonify(job.snapshot(full=request.args.get("full") == "1"))


@app.post("/api/jobs/<jid>/cancel")
def cancel_job(jid):
    job = jobs.JOBS.get(jid) or abort(404, "Unknown job")
    job.cancel.set()
    job.add_log("Cancel requested; finishing calls already in flight...")
    return jsonify({"ok": True})


@app.get("/api/jobs/<jid>/files")
def job_files(jid):
    folder = os.path.join(RESULTS_DIR, secure_filename(jid))
    if not os.path.isdir(folder):
        return jsonify({"files": [], "folder": folder})
    return jsonify({"files": sorted(os.listdir(folder)), "folder": folder})


@app.get("/api/jobs/<jid>/download/<name>")
def download(jid, name):
    folder = os.path.join(RESULTS_DIR, secure_filename(jid))
    return send_from_directory(folder, secure_filename(name), as_attachment=True)


@app.get("/api/jobs/<jid>/results.csv")
def job_results_csv(jid):
    """The run's results as CSV: identifiers, what the AI extracted for each framework element
    (e.g. PICOS), the decision and the rationale. ?decision=Include|Exclude filters the rows."""
    import csv as _csv
    import io
    folder = os.path.join(RESULTS_DIR, secure_filename(jid))
    name = next((f for f in sorted(os.listdir(folder)) if f.endswith("_results.csv")), None) if os.path.isdir(folder) else None
    if not name:
        return err("No results file for this run yet.", 404)
    decision = request.args.get("decision", "all")
    if decision in ("all", ""):
        return send_from_directory(folder, name, as_attachment=True)
    with open(os.path.join(folder, name), encoding="utf-8-sig", newline="") as f:
        reader = _csv.DictReader(f)
        rows = [r for r in reader if r.get("AI_Decision") == decision]
        cols = reader.fieldnames or []
    buf = io.StringIO()
    w = _csv.DictWriter(buf, fieldnames=cols)
    w.writeheader(); w.writerows(rows)
    from flask import Response
    out = name.replace("_results.csv", f"_results_{secure_filename(decision).lower()}.csv")
    return Response("\ufeff" + buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{out}"'})


@app.get("/api/jobs/<jid>/export")
def export_job(jid):
    """Title/abstract results as a reference file with the AI decision in label/keywords/notes."""
    fmt = request.args.get("format", "ris")
    decision = request.args.get("decision", "all")
    if fmt not in references.FORMATS or not references.FORMATS[fmt]["write"]:
        return err(f"Cannot export to {fmt}.")
    job = jobs.JOBS.get(jid)
    folder = os.path.join(RESULTS_DIR, secure_filename(jid))
    if job and job.kind != "ta":
        return err("Reference export is available for title/abstract runs only.")
    data, n = jobs.export_results(folder, fmt, decision,
                                  rows=job.rows if job else None,
                                  source_refs=getattr(job, "source_refs", None) if job else None)
    name = f"reviewcopilot_{decision.lower()}{references.extension(fmt)}"
    return _send_bytes(data, name, fmt)


def _send_bytes(data, name, fmt):
    from flask import Response
    return Response(data, mimetype=references.MIME.get(fmt, "application/octet-stream"),
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# --------------------------------------------------------- reference library

@app.get("/api/formats")
def formats():
    return jsonify({"formats": references.public_formats()})


@app.post("/api/library/import")
def library_import():
    """Import one or more search-result files (any supported format) into a new or existing library."""
    files = request.files.getlist("files")
    if not files:
        return err("Choose at least one file.")
    lid = request.form.get("library_id") or uuid.uuid4().hex[:10]
    lib = LIBRARIES.setdefault(lid, {"refs": [], "files": [], "pairs": None, "keep_separate": set()})
    for f in files:
        raw = f.read()
        fmt = references.identify_format(f.filename or "", raw)
        try:
            refs = references.read(raw, fmt)
        except Exception as e:  # noqa: BLE001
            return err(f"Could not read {f.filename} as {references.FORMATS[fmt]['title']}: {e}")
        for r in refs:
            r["_source"] = f.filename
        start = len(lib["refs"])
        lib["refs"].extend(refs)
        with_doi = sum(1 for r in refs if references.fields.get_doi(r))
        with_abs = sum(1 for r in refs if r.get("abstract"))
        lib["files"].append({"name": f.filename, "format": fmt, "format_title": references.FORMATS[fmt]["title"],
                             "count": len(refs), "first_index": start,
                             "with_doi": with_doi, "with_abstract": with_abs})
    lib["pairs"] = None  # re-run dedupe after adding files
    lib["keep_separate"] = set()
    return jsonify({"library_id": lid, "files": lib["files"], "n_refs": len(lib["refs"])})


@app.post("/api/library/<lid>/clear")
def library_clear(lid):
    LIBRARIES.pop(lid, None)
    return jsonify({"ok": True})


def _brief(i, r):
    authors = r.get("authors") or []
    return {"index": i, "title": r.get("title", ""), "authors": "; ".join(authors[:3]) + (" et al." if len(authors) > 3 else ""),
            "year": r.get("year", ""), "journal": r.get("journal", ""), "doi": references.fields.get_doi(r) or "",
            "source": r.get("_source", ""), "has_abstract": bool(r.get("abstract"))}


def _dedupe_payload(lib):
    res = dedupe.deduplicate(lib["refs"], pairs=lib["pairs"], keep_separate=lib["keep_separate"])
    lib["result"] = res
    groups = []
    for g in res["groups"]:
        groups.append({"keep": _brief(g["keep"], lib["refs"][g["keep"]]),
                       "duplicates": [{**_brief(d["index"], lib["refs"][d["index"]]), "reason": d["reason"],
                                       "matched_with": d["matched_with"],
                                       "conflicts": {k: ("; ".join(v) if isinstance(v, list) else str(v))[:200]
                                                     for k, v in d["conflicts"].items() if not k.startswith("_")}}
                                      for d in g["duplicates"]]})
    separated = [_brief(i, lib["refs"][i]) for i in sorted(lib["keep_separate"])]
    return {"n_input": res["n_input"], "n_unique": res["n_unique"], "n_duplicates": res["n_duplicates"],
            "by_reason": res["by_reason"], "groups": groups, "kept_separate": separated,
            "settings": lib.get("settings", {})}


@app.post("/api/library/<lid>/dedupe")
def library_dedupe(lid):
    lib = LIBRARIES.get(lid) or abort(404, "Library not found; import the files again.")
    body = request.get_json(silent=True) or {}
    settings = {k: body[k] for k in dedupe.DEFAULTS if k in body}
    for k in ("jaro_winkler_min", "levenshtein_max"):
        if k in settings:
            settings[k] = float(settings[k]) if k == "jaro_winkler_min" else int(settings[k])
    lib["settings"] = {**dedupe.DEFAULTS, **settings}
    lib["pairs"] = dedupe.find_duplicates(lib["refs"], settings)
    lib["keep_separate"] = set()
    return jsonify(_dedupe_payload(lib))


@app.post("/api/library/<lid>/review")
def library_review(lid):
    """Mark records as 'not a duplicate' (or undo) and recompute the groups."""
    lib = LIBRARIES.get(lid) or abort(404, "Library not found")
    if lib["pairs"] is None:
        return err("Find duplicates first.")
    body = request.get_json(force=True)
    lib["keep_separate"] = {int(i) for i in body.get("keep_separate", [])}
    return jsonify(_dedupe_payload(lib))


def _library_unique(lib):
    if lib.get("pairs") is None:
        return [dict(r) for r in lib["refs"]]
    res = dedupe.deduplicate(lib["refs"], pairs=lib["pairs"], keep_separate=lib["keep_separate"])
    return res["unique"]


def _strip_internal(refs):
    return [{k: v for k, v in r.items() if not k.startswith("_")} for r in refs]


@app.get("/api/library/<lid>/export")
def library_export(lid):
    lib = LIBRARIES.get(lid) or abort(404, "Library not found")
    fmt = request.args.get("format", "ris")
    which = request.args.get("which", "unique")
    if which == "report":
        import csv as _csv
        import io as _io
        res = dedupe.deduplicate(lib["refs"], pairs=lib["pairs"] or [], keep_separate=lib["keep_separate"])
        buf = _io.StringIO()
        w = _csv.writer(buf)
        w.writerow(["group", "role", "reason", "matched_with_row", "row", "source_file", "title", "authors", "year",
                    "journal", "doi", "conflicting_fields"])
        for gi, g in enumerate(res["groups"], 1):
            k = lib["refs"][g["keep"]]
            w.writerow([gi, "kept", "", "", g["keep"] + 1, k.get("_source", ""), k.get("title", ""),
                        "; ".join(k.get("authors") or []), k.get("year", ""), k.get("journal", ""),
                        references.fields.get_doi(k) or "", ""])
            for d in g["duplicates"]:
                r = lib["refs"][d["index"]]
                w.writerow([gi, "duplicate", d["reason"], d["matched_with"] + 1, d["index"] + 1, r.get("_source", ""),
                            r.get("title", ""), "; ".join(r.get("authors") or []), r.get("year", ""),
                            r.get("journal", ""), references.fields.get_doi(r) or "",
                            "; ".join(sorted(k2 for k2 in d["conflicts"] if not k2.startswith("_")))])
        return _send_bytes(("\ufeff" + buf.getvalue()).encode("utf-8"), "duplicates_report.csv", "csv")
    if fmt not in references.FORMATS or not references.FORMATS[fmt]["write"]:
        return err(f"Cannot export to {fmt}.")
    refs = _library_unique(lib) if which == "unique" else [dict(r) for r in lib["refs"]]
    return _send_bytes(references.write(_strip_internal(refs), fmt),
                       f"library_{which}{references.extension(fmt)}", fmt)


@app.post("/api/library/<lid>/to-screening")
def library_to_screening(lid):
    """Send the deduplicated library to title/abstract screening."""
    lib = LIBRARIES.get(lid) or abort(404, "Library not found")
    refs = _strip_internal(_library_unique(lib))
    if not refs:
        return err("The library is empty.")
    columns, rows = references.refs_to_rows(refs)
    uid = uuid.uuid4().hex[:10]
    name = "Deduplicated library"
    return jsonify(_register_records(uid, name, "json", columns, rows, refs, format_title="deduplicated"))


# --------------------------------------------------------------- estimates

@app.post("/api/estimate/reproject")
def reproject():
    body = request.get_json(force=True)
    job = jobs.JOBS.get(body.get("job_id", "")) or abort(404, "Unknown job")
    if not job.summary or "cost_per_record" not in job.summary:
        return err("This run has no completed records to project from.")
    target = int(body.get("target_n") or 0)
    if target <= 0:
        return err("Enter the number of records in the full study.")
    return jsonify(costs.project(job.summary, target, job.cfg, body.get("price_overrides")))


@app.post("/api/estimate/quick")
def quick():
    body = request.get_json(force=True)
    kind = body.get("kind")
    settings = body.get("settings") or {}
    try:
        data = _data_for(kind, settings)
    except ValueError as e:
        return err(str(e))
    m = body.get("model") or {}
    cfg_like = type("Cfg", (), {"provider": m.get("provider"), "model": m.get("model")})()
    out_per = float(body.get("out_tokens_per_record") or (400 if kind == "ta" else 900))
    return jsonify(costs.quick_estimate(kind, settings, data, cfg_like, out_per,
                                        body.get("target_n"), body.get("price_overrides")))


def main():
    ap = argparse.ArgumentParser(description="ReviewCopilot local web app")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5050)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    url = f"http://{args.host}:{args.port}"
    print(f"\n  ReviewCopilot is running at {url}\n  Results are saved in {RESULTS_DIR}\n  Press Ctrl+C to stop.\n")
    if not args.no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    app.run(host=args.host, port=args.port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
