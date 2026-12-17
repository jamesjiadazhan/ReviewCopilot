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

from reviewcopilot import costs, jobs, llm, screening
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

UPLOADS = {}  # upload_id -> {"type": "csv"|"pdfs", ...}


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
                    "default_exclusion_keywords": screening.DEFAULT_EXCLUSION_KEYWORDS})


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
    f = request.files.get("file")
    if not f:
        return err("No file uploaded.")
    raw = f.read()
    columns, rows = screening.read_table(raw, f.filename or "")
    uid = uuid.uuid4().hex[:10]
    path = os.path.join(UPLOAD_DIR, uid + "_" + secure_filename(f.filename or "records.csv"))
    with open(path, "wb") as out:
        out.write(raw)
    UPLOADS[uid] = {"type": "csv", "rows": rows, "columns": columns, "filename": f.filename}
    return jsonify({"upload_id": uid, "filename": f.filename, "columns": columns,
                    "n_rows": len(rows), "guess": screening.guess_columns(columns),
                    "preview": rows[:3]})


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
        return {"rows": up["rows"], "cols": cols}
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
    except ValueError as e:
        return err(str(e))
    if settings.get("pilot") and not settings.get("target_n"):
        settings["target_n"] = len(data.get("rows") or data.get("paths") or [])
    job = jobs.start_job(kind, cfg, settings, data, RESULTS_DIR)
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
