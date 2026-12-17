# ReviewCopilot
**This is the open-source code repository for ReviewCopilot, an AI screener for systematic reviews. No limitation to use and distribute the codes for commerical and academic uses. **

# ** Review Copilot is published in the Systematic Reviews, a peer reviewed journal! (link.springer.com/article/10.1186/s13643-025-02997-8)**


# Welcome to the AI area of Article Screening
## Review Copilot is designed to accelerate systematic reviews by having AI to help you screen articles during the title/abstract and full-text screening stages.

# Why ReviewCopilot?
```
Human-AI Partnership   → AI only works with you whenever needed
Privacy                → Run your data locally 
Speed                  → Process 1000+ abstracts in 30-40 minutes
Validty                → Validated by 4 published sytematic reviews with more than 6000+ articles
Transparency           → All codes are written in Python. Use/change them whenever needed.
```

# Local web app (new)

ReviewCopilot now runs as a web app on your own computer. Your records, PDFs and API keys stay on your machine; the only thing sent out is the text of each article, which goes to the AI provider you pick.

## Start it
```
git clone https://github.com/jamesjiadazhan/ReviewCopilot
cd ReviewCopilot
./start.sh            # macOS / Linux  (Windows: start.bat)
```
On the first run the launcher creates a `.venv` and installs `requirements.txt` (Flask, anthropic, openai, pypdf). Then it opens http://127.0.0.1:5050 in your browser. To set it up yourself instead, run `pip install -r requirements.txt` and then `python app.py` (add `--port 8000` or `--no-browser` if you need them).

## What it does
| Tab | What you do |
|---|---|
| **1 · Model** | Pick a provider and model, paste your API key, and test the connection. Prices are pre-filled and you can edit them. |
| **2 · Criteria** | Pick a framework and write include/exclude criteria for each element. |
| **3 · Title/Abstract** | Upload a CSV, map the ID/title/abstract columns, and set the pre-AI keyword and abstract-length filters, the batch size and the number of parallel calls. |
| **4 · Full text** | Click **Choose folder…** (opens your system's folder dialog), upload a whole folder or individual PDFs, or paste a folder path. Subfolders are included. Reference lists are stripped to save tokens, and you can cap the characters sent per article. |
| **Cost estimator** | Run a **pilot** on a random sample to estimate the cost of the whole review (see below). |
| **Runs** | Track progress, cancel runs, and download results. |

Each run saves its CSVs (results, errors, per-record token usage) and a `run_config.json` with the criteria, model and prices to `workspace/results/<run-id>/`. API keys are never written to disk. They are kept in your browser only if you tick "Remember keys".

If your CSV has a human-decision column, choose it and tick the values that mean "include". The app then reports sensitivity, specificity, PPV, NPV, F1 and workload saved.

## Command line and AI agents
Everything the web app does is also available as commands that print JSON, so scripts and AI coding agents (Claude Code, Codex, Cursor…) can run screening and cost estimates:
```
./reviewcopilot.sh models --provider openai
./reviewcopilot.sh init-criteria --framework PICOTSS -o criteria.json
./reviewcopilot.sh screen --stage ta --input records.csv --criteria criteria.json \
    --provider openai --model gpt-6-luna --pilot 30 --target-n 12000 --max-cost 1
```
See [AGENTS.md](AGENTS.md) for every command, the JSON output, exit codes and the HTTP API.

## Example dataset
`Juice.zip` holds one complete published review for trying the app: 1,183 records with human title/abstract decisions, and 85 full-text PDFs with human full-text decisions. `examples/run_examples.sh openai gpt-6-luna` re-screens it with its original PICOS criteria and scores the results against the human decisions and the original outputs. See [examples/README.md](examples/README.md).

## Supported models
| Provider | Examples | Key env var |
|---|---|---|
| Anthropic | Claude Fable 5.2, Opus 5.5, Sonnet 5.5, Haiku 5.5 | `ANTHROPIC_API_KEY` |
| OpenAI | GPT-6.3 Astra, GPT-6.2 Sol, GPT-6.1 Terra, GPT-6 Luna, GPT-5.6 Sol/Terra/Luna | `OPENAI_API_KEY` |
| Google | Gemini 4 Carbon, Gemini 4 Neon, Gemini 4 Hydrogen | `GEMINI_API_KEY` |
| DeepSeek | DeepSeek V4 Pro, DeepSeek Flash (V4.1) | `DEEPSEEK_API_KEY` |
| Zhipu / Z.ai | GLM-5.4, GLM-5.3, GLM-5.3-FlashX, GLM-5.3-Flash | `ZAI_API_KEY` |
| Moonshot | Kimi K3.1 Pro, Kimi K3 | `MOONSHOT_API_KEY` |
| Custom | Any OpenAI-compatible endpoint: Ollama (local, free), OpenRouter, Azure, Qwen, vLLM… | `CUSTOM_API_KEY` |

Use "Other model ID…" for any model that isn't listed. To change the default list or prices, edit `reviewcopilot/models.json`. For mainland-China GLM or Kimi accounts, change the base URL under Model → Advanced.

> Only current-generation models are listed. Prices were checked on 2026-12-16 against the official pricing pages of Anthropic, OpenAI, Google, DeepSeek and Z.ai, using standard-tier, short-context, uncached rates; DeepSeek prices are its peak rates, and off-peak is half price. Moonshot's pricing table could not be read automatically, so the Kimi K3 prices come from third-party trackers and are marked as unverified in the app. Providers change prices often, so check them before budgeting.

## Frameworks
PICOS (original), PICO, PICOT, **PICOTS** (Timing, Setting), **PICOTSS** (Timing, Setting, Study design), PECO, PECOS, PCC (scoping reviews), SPIDER (qualitative), SPICE, PIRD (diagnostic accuracy), PFO (prognosis), CoCoPop (prevalence), ECLIPSE (health policy), and **Custom** (define your own elements). Each element becomes a column in the output.

## Cost estimation from a pilot
1. Choose the model, write the criteria, and load the full records file (and/or the PDFs).
2. In **Cost estimator**, set the pilot sample size (for example 30 records or 5 PDFs) and the size of the full study, then click **Run pilot**.
3. The app screens a random sample and records the real input and output tokens used for each record, including retries and records dropped by the pre-AI filters at no cost. It reports:
   - the projected total cost with a **95% bootstrap confidence interval**, tokens and run time
   - the title/abstract include rate, which gives the expected number of full texts
   - the same token usage **re-priced for every model** in the catalog, for comparison
4. **Whole-review estimate** adds the two stages together. You can set a safety margin and the number of runs (for example 2 for duplicate AI screening).

**Quick estimate** makes no API calls. It builds the real prompts, counts about 4 characters per token, and assumes a fixed output length. It is useful before you have a key, but a pilot is far more accurate, especially for reasoning models, where hidden "thinking" tokens are billed as output.

# Validation performance (used GPT4, could be much higher now)
- Sensitivity	0.976
- Specificity	0.474
- Pos Pred Value	0.440
- Neg Pred Value	0.979
- Precision	0.440
- Recall	0.976
- F1	0.606
- Prevalence	0.297
- Detection Rate	0.290
- Detection Prevalence	0.660
- Balanced Accuracy	0.725

![Total confusion matrix heatmap](https://github.com/user-attachments/assets/be3e803a-edb1-4112-942e-8c85494b97e4)



# Python scripts (original)

The original scripts `AI_title_abstract_screening.py` and `AI_full_text_screening.py` still work as described below.

# Functions
## Abstract Screening
1. Upload deduplicated CSV file (recommended deduplication website: https://sr-accelerator.com/, to prepare the files for SR accelerator: use Zotero to import all litearture and then export RIS file)
2. Define inclusion and exclusion criteria
3. Get AI reasoned decisions
## Full-Text Analysis
1. Download PDF to your local folder
2. Define inclusion and exclusion criteria
3. Get AI reasoned decisions

# First step: Pull the code and example data from GitHub
- git clone https://github.com/jamesjiadazhan/ReviewCopilot


# Quick start (using our processed data for title abstract screening)

## 1. Find the downloaded folder

## 2. Find the AI title abstract screening script: AI_PICOS_screening.py within Script/Juice/title_abstract_screening folder

## 3. Add your own OpenAI key
```
client = OpenAI(
    # replace with your own API key
    api_key = ""
)
```

## 4. Change the current directory according to where you pull the GitHub folder

```
PICO_DR(
    current_directory = 'ReviewCopilot/Scripts/Juice/test', 
    input_file_name = "Juice_human_final.csv", 
    output_file_name = "Juice_PICOS_DR.csv",
    batch_size = 2, 
    model = "gpt-4.1-mini",
    temperature = 0,
    # these keywords are used to exclude secondary studies based on the title. Use them as a reference when you need to exclude some studies based on the title
    exclusion_keywords = [
    "editorial", "letter", "guideline", "conference",
    "proceeding", "perspective", "congress", "meeting",
    "review", "comment", "cases", "case of", "report"
    ]
    )
```

## 5. That's it. AI is running for you now! 

# Quick start (using our processed data for full text screening)
## 1. Find the downloaded folder

## 2. Find the AI full text screening script: AI_full_text.py within Script/Juice/full_text_screening folder

## 3. Add your own OpenAI key
```
client = OpenAI(
    # replace with your own API key
    api_key = ""
)
```

## 4. Change the current directory according to where you pull the GitHub folder

```
full_text_PICO_DR(
    current_directory = "Juice_full_text/PDFs/All", 
    output_file_name = "Juice_full_text_PICOS_DR.csv",
    model = "GPT4_turbo",
    temperature = 0
    )
```

# Get start by using your data for title abstract screening and full text screening

1. Modify the screening criteria
2. Change your exclusion keywords (these are manual exclusion keywords: whenever they are mentioned in the text in an article, this article is excluded. No AI is used in this process)
