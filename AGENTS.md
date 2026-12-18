# Using ReviewCopilot from an AI agent

ReviewCopilot can be driven entirely from the command line or over HTTP, so coding agents (Claude Code, Codex, Cursor, etc.) and scripts can screen articles and estimate costs without the browser.

- **CLI**: `./reviewcopilot.sh <command>` (macOS/Linux) or `reviewcopilot.bat <command>` (Windows), or `python -m reviewcopilot <command>` inside the virtualenv. The first run creates `.venv` and installs the dependencies.
- **Output contract**: every command prints exactly **one JSON document on stdout**; progress messages go to stderr (`--quiet` turns them off). Exit codes: `0` success, `1` API/runtime error, `2` bad arguments, `3` `--max-cost` exceeded (nothing was spent).
- **API keys**: put them in environment variables, never in prompts or files that get committed: `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `DEEPSEEK_API_KEY`, `ZAI_API_KEY`, `MOONSHOT_API_KEY`, `CUSTOM_API_KEY`. `models` reports which ones are set.

## Recommended workflow

```bash
# 1. Discover models (with prices) and frameworks
./reviewcopilot.sh models --provider openai
./reviewcopilot.sh frameworks

# 2. Merge database exports and remove duplicates (any formats), then inspect the result
./reviewcopilot.sh dedupe --input pubmed.nbib embase.ris wos.txt --output records.ris --report duplicates.csv
./reviewcopilot.sh inspect --input records.ris

# 3. Write the eligibility criteria (template -> fill in the <...> placeholders)
./reviewcopilot.sh init-criteria --framework PICOTSS -o criteria.json

# 4. Free estimate (no API calls), then a paid pilot on a random sample
./reviewcopilot.sh estimate --stage ta --input records.csv --criteria criteria.json --provider openai --model gpt-6-luna
./reviewcopilot.sh screen   --stage ta --input records.csv --criteria criteria.json --provider openai --model gpt-6-luna \
    --pilot 30 --target-n 12000 --max-cost 1

# 5. Full run (always set --max-cost as a guard)
./reviewcopilot.sh screen --stage ta --input records.csv --criteria criteria.json --provider openai --model gpt-6-luna --max-cost 20

# 6. Full-text stage on a folder of PDFs (searched recursively)
./reviewcopilot.sh screen --stage ft --pdf-dir ./pdfs --criteria criteria.json --provider openai --model gpt-6-luna --pilot 5

# Optional: a second AI reviewer; conflicts are included, or decided by an arbiter model
./reviewcopilot.sh screen --stage ta --input records.csv --criteria criteria.json --provider openai --model gpt-6-luna \
    --second-provider anthropic --second-model claude-haiku-5-5 --conflict arbiter --arbiter-model gpt-6.1-terra --max-cost 20

# 7. Hand the AI includes back to a reference manager (RIS / EndNote XML / BibTeX / PubMed / CSV)
./reviewcopilot.sh export --run workspace/results/<job_id> --output includes.ris --decision Include

# 8. Re-project a saved pilot to a different study size
./reviewcopilot.sh project --run workspace/results/<job_id> --target-n 20000 --all-models
```

## Commands

| Command | Purpose | Key options |
|---|---|---|
| `models` | Providers, models, prices (USD per 1M tokens), which key env vars are set | `--provider` |
| `frameworks` | All frameworks and their element keys | |
| `init-criteria` | Criteria JSON template | `--framework`, `--element` (for `CUSTOM`, repeatable), `-o` |
| `formats` | Supported reference formats (import/export) | |
| `dedupe` | Merge files from several databases and remove duplicates (Systematic Review Accelerator rules) | `--input FILE...`, `--output`, `--report CSV`, `--no-doi`, `--no-doi-check`, `--no-isbn`, `--strict-authors`, `--jaro-winkler`, `--levenshtein` |
| `convert` | Convert/merge reference files between formats | `--input FILE...`, `--output`, `--format` |
| `inspect` | Detected format, columns, guessed id/title/abstract/human columns, human-decision value counts | `--input`, `--human-col` |
| `estimate` | Quick cost estimate, **no API calls** (≈4 chars/token, assumed output length) | stage/data/criteria options, `--provider --model`, `--target-n`, `--out-tokens`, `--all-models` |
| `screen` | Screen everything, or a random pilot with `--pilot N` | see below |
| `export` | A title/abstract run's records as RIS/EndNote/BibTeX/PubMed/CSV with the AI decision (label, keyword, note) | `--run DIR`, `--output`, `--decision Include|Exclude|all` |
| `project` | Re-project a pilot's measured cost to another study size | `--run DIR`, `--target-n`, `--all-models` |
| `serve` | Start the web app | `--port`, `--no-browser` |

### `screen` options
- **Stage and data:** `--stage ta|ft`.
  - `ta` takes `--input FILE` in any supported format (RIS, PubMed `.nbib`, EndNote `.xml`/`.enl`/`.enlx`, BibTeX, CSV/TSV, JSON), with optional `--id-col`, `--title-col`, `--abstract-col`, `--exclude-keywords "a,b"` (`""` for none), `--min-words`, `--max-words` and `--batch-size`.
  - `ft` takes `--pdf-dir DIR`, with optional `--max-chars` and `--keep-references`.
- **Criteria:** `--criteria FILE`, or `--framework X` with `--criterion Element="text"` (repeatable). Optional: `--additional`, `--strict` (turns off "include when unclear"), `--missing-threshold N`.
- **Model:** `--provider`, `--model`, plus optional `--effort none|low|medium|high|xhigh` (default `low`), `--service-tier flex` (OpenAI Flex: half price, slower; GPT-6 Luna, GPT-6.1 Terra, GPT-5.6 models), `--temperature`, `--base-url`, `--input-price`, `--output-price`, `--max-output-tokens`. GPT-6 and GPT-5.6 models use `--temperature` only with `--effort none`; current Claude models ignore it. `run_config.json` records what was sent (`temperature_sent`, `effort_sent`). Recommended: `--effort none --temperature 0` for title/abstract and `--effort medium` for full text.
- **Second AI reviewer (optional):** `--second-model M` (with `--second-provider`, `--second-effort`, `--second-input-price/--second-output-price` if needed; the provider defaults to `--provider`). `--second-mode independent` (default) has reviewer 2 read each article; `--second-mode check` gives it only the criteria and reviewer 1's extracted elements, decision and rationale (no article text; about 70% of reviewer 1's cost at title/abstract, 15% at full text; in the benchmark it did not raise recall). `--conflict include` (default) includes records the two disagree on. `--conflict arbiter --arbiter-model M` (with `--arbiter-provider` and `--arbiter-effort`, default `medium`) has a third model decide only the conflicts. A reviewer on the same provider reuses `--api-key` and `--base-url`. The results CSV adds `Conflict`, `Reviewer_1_Decision`, `Reviewer_2_Decision`, `Reviewer_2_Rationale` and `Arbiter_*`, and `summary.reviewers` reports the conflicts, the arbiter's decisions and `cost_by_reviewer`. `estimate` and `--max-cost` include the second reviewer, plus the arbiter on an assumed 15% of records.
- **Agreement with humans:** `--human-col COL --human-include VALUE [--human-include VALUE2]`.
- **Run control:** `--workers N` (parallel API calls, default 50), `--pilot N`, `--target-n N`, `--seed`, `--workers`, `--max-retries`, `--max-cost USD`, `--out DIR`, `--name` and `--quiet`.

The result JSON contains:
- **Run identity:** `status`, `job_id` and `results_dir`.
- **`files`:** paths to `*_results.csv`, `*_errors.csv`, `*_usage_per_record.csv` and `run_config.json`.
- **`summary`:**
  - Counts and spend: `n_records`, `n_include`, `include_rate`, `cost`, `cost_per_record` and the token totals.
  - `agreement`: sensitivity, specificity, PPV, NPV, F1 and workload saved, when human decisions were given.
  - `projection` (pilots only): projected cost with a 95% bootstrap CI, time, expected includes, and `by_model`, which re-prices the measured tokens for every catalog model.

Output columns in the results CSV: the identifiers, one column per framework element (what the model extracted), `AI_Decision` (`Include`/`Exclude`/`Error`/`Not screened`), `AI_Rationale`, and for title/abstract `Stage` (`Pre-AI` = excluded by keyword/length rules at no cost) plus `Human_Decision` if given.

### Criteria file format
```json
{
  "framework": "PICOTSS",
  "criteria": {
    "Population": "Include adults ... Exclude ...",
    "Intervention": "...", "Comparison": "...", "Outcome": "...",
    "Timing": "...", "Setting": "...", "Study_design": "..."
  },
  "additional_criteria": "English-language, human studies only",
  "inclusive": true,
  "missing_threshold": 2
}
```
Element keys come from `frameworks` (e.g. PICOS uses `Study_type`, PICOTSS uses `Study_design`). For a custom framework use `"framework": "CUSTOM", "custom_elements": ["Population", "Language", ...]`; keys are the labels with non-alphanumerics replaced by `_`. Leave an element empty to leave it unrestricted.

## HTTP API (when the web app is running)

Start with `./reviewcopilot.sh serve --no-browser` (default `http://127.0.0.1:5050`). All bodies are JSON unless noted.

| Method & path | Body / query | Returns |
|---|---|---|
| `GET /api/catalog` | – | providers, models, prices |
| `GET /api/frameworks` | – | frameworks, default exclusion keywords |
| `POST /api/test-connection` | model object | tokens + cost of a tiny call |
| `POST /api/upload/csv` | multipart `file` (any supported format) | `upload_id`, detected format, columns, guesses |
| `POST /api/pdf-folder` | `{"path": "/abs/folder"}` | `upload_id`, `n_files` |
| `POST /api/upload/pdfs` | multipart `files` (repeat) | `upload_id`, `n_files` |
| `POST /api/estimate/quick` | `{kind, settings, model, target_n}` | quick estimate |
| `POST /api/jobs` | `{kind: "ta"|"ft", settings, model, reviewers?}` | `job_id` |
| `GET /api/jobs/<id>[?full=1]` | – | status, progress, cost, summary (+ rows) |
| `POST /api/jobs/<id>/cancel` | – | ok |
| `GET /api/jobs/<id>/files`, `/download/<name>` | – | result files |
| `POST /api/estimate/reproject` | `{job_id, target_n}` | new projection |
| `GET /api/formats` | – | supported reference formats |
| `POST /api/library/import` | multipart `files` (repeat), optional `library_id` to add to an existing library | `library_id`, per-file format and counts |
| `POST /api/library/<id>/dedupe` | `{match_doi, doi_sanity_check, match_isbn, strict_authors, jaro_winkler_min, levenshtein_max}` (all optional) | counts, reasons, duplicate groups |
| `POST /api/library/<id>/review` | `{keep_separate: [row indexes]}` | recomputed groups |
| `GET /api/library/<id>/export` | `?which=unique|all|report&format=ris|medline|endnoteXml|endnoteEnl|bibtex|csv|tsv|json` | file |
| `POST /api/library/<id>/to-screening` | – | an `upload_id` ready for title/abstract screening |
| `GET /api/jobs/<id>/results.csv` | `?decision=all|Include|Exclude` | the run's results CSV (framework elements, decision, rationale) |
| `GET /api/examples` | – | bundled example datasets |
| `POST /api/examples/juice/ta` or `/ft` | – | loads the Juice example: an `upload_id` (records or PDFs), its original `criteria`, keywords and human-decision column |
| `GET /api/jobs/<id>/export` | `?format=ris&decision=Include|Exclude|all` | title/abstract results as a reference file |

Optional `reviewers`: `{"second": <model object>, "mode": "independent" | "check", "conflict": "include" | "arbiter", "arbiter": <model object>}`.

The model object is `{"provider": "openai", "model": "gpt-6-luna", "effort": "low", "service_tier": "default"}`, plus `api_key`, `base_url`, `input_price` and `output_price` if you need them. If `api_key` is omitted, the server uses the provider's environment variable.

The `settings` object contains:
- `upload_id`, `framework`, `criteria` and `custom_elements`.
- For title/abstract: `columns` (`{"id","title","abstract","human"}`), `human_include_values`, `exclusion_keywords`, `batch_size` and `workers`.
- For full text: `max_chars` and `strip_references`.
- For a pilot: `pilot: true`, `pilot_n`, `target_n` and `seed`.

## Notes for agents
- Run a pilot before a full run, and always pass `--max-cost`. Reasoning models bill hidden thinking tokens as output, so only a pilot measures their real cost.
- The CLI never prints API keys, and `run_config.json` never contains them.
- Prices come from `reviewcopilot/models.json`. Pass `--input-price`/`--output-price` to override them for one run, or edit the file.
- AI screening is a second reviewer, not a replacement. Report agreement metrics from a human-labelled sample when describing results.
