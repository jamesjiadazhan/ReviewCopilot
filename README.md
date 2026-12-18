# ReviewCopilot

**An AI second reviewer for systematic reviews.** ReviewCopilot screens articles at the title/abstract and full-text stages against your eligibility criteria. For every article it gives a decision and a written rationale. It runs on your own computer and works with Claude, GPT, Gemini, DeepSeek, GLM, Kimi, or a local model.

📄 Published in *Systematic Reviews* (2025): [doi.org/10.1186/s13643-025-02997-8](https://link.springer.com/article/10.1186/s13643-025-02997-8) · MIT License: free for academic and commercial use.

**Contents:**
[Why ReviewCopilot](#why-reviewcopilot) ·
[Quick start](#quick-start) ·
[Using the app](#using-the-app) ·
[Import & deduplicate](#importing-and-deduplicating-references) ·
[Estimating cost](#estimating-cost-with-a-pilot) ·
[Models](#supported-models) ·
[Frameworks](#eligibility-frameworks) ·
[Example dataset](#example-dataset) ·
[Command line & AI agents](#command-line-and-ai-agents) ·
[Validation](#validation) ·
[Original scripts](#original-python-scripts)

---

## Why ReviewCopilot

| | |
|---|---|
| **Human–AI partnership** | The AI screens alongside you, with a reason for every decision; you stay in charge. |
| **Private** | Runs on your computer. Only the article text goes to the AI provider you choose, or nowhere at all with a local model. |
| **Fast** | Screens 1,000+ abstracts in minutes. |
| **Validated** | Tested on 4 published systematic reviews with 6,000+ articles. |
| **Cost you can predict** | A small pilot estimates what the whole review will cost before you commit. |
| **Fits your workflow** | Imports and exports RIS, PubMed, EndNote, BibTeX and CSV, and removes duplicates across databases. |
| **Open** | Plain Python. Read it, change it, run it anywhere. |

## Quick start

You need **Python 3.10+** and an API key from any [supported provider](#supported-models).

```bash
git clone https://github.com/jamesjiadazhan/ReviewCopilot
cd ReviewCopilot
./start.sh          # Windows: start.bat
```

The first run sets up a virtual environment and installs the dependencies. Then the app opens at **http://127.0.0.1:5050**.

To set it up yourself instead, run `pip install -r requirements.txt`, then `python app.py`. Add `--port 8000` or `--no-browser` if you need them.

**Try it in two minutes:** click **Try the example dataset** in **4 · Title/Abstract** or **5 · Full text**. It loads the published Juice review (1,183 records with human decisions, or 85 PDFs) together with its original criteria, so you can run a pilot straight away and see the agreement with the human reviewers.

## Using the app

The tabs follow the screening workflow:

| Tab | What you do |
|---|---|
| **Welcome** | What ReviewCopilot does, the validation results, and how to [cite it](#citation). |
| **1 · Model** | Choose a provider and model, paste your API key, and click **Test connection**. Set the reasoning effort for each stage, optionally choose a different model for full text, a [second AI reviewer](#second-ai-reviewer-optional), or OpenAI **Flex** processing (half price). Prices are pre-filled and editable. |
| **2 · Criteria** | Choose a [framework](#eligibility-frameworks) (PICOS, PICOTSS, PCC…) and write what to include and exclude for each element. |
| **3 · Import & dedupe** | Add the search results from each database (any [format](#supported-file-formats)), remove duplicates, review the groups, then export or send the unique records to screening. |
| **4 · Title/Abstract** | Upload your records in any supported format, use the deduplicated library from step 3, or **try the example dataset**. Confirm the title/abstract columns. Optional: keywords that exclude a record by its title before any AI call (free), and a human-decision column for scoring the AI. |
| **5 · Full text** | Click **Choose folder…** for your PDFs (subfolders included), upload them, or **try the example dataset**. Reference lists are removed automatically to save cost. |
| **Cost estimator** | Run a pilot to estimate the cost of the full review ([details](#estimating-cost-with-a-pilot)). |
| **Runs** | Follow progress, cancel, and download results. |

**What you get:** a CSV with one row per article. It holds what the AI extracted for each framework element (e.g. PICOS), the decision (`Include` / `Exclude`), and the rationale. Download it from the finished run with **Download CSV**, either for all records or for the AI includes or excludes only. Results are saved in `workspace/results/<run-id>/`. Title/abstract results can also be exported as **RIS, EndNote, BibTeX, PubMed or CSV**, with the AI decision added as a label, a keyword and a note. You can then import them into EndNote, Zotero, Rayyan or Covidence.

**Checking the AI against humans:** if your CSV has human decisions, the app reports sensitivity, specificity, PPV, NPV, F1, and the workload saved.

**Recommended settings** (from re-screening the published reviews with GPT-6 Luna; see [Validation](#validation)):

| Stage | Reasoning effort | Temperature | Articles per API call | Parallel calls |
|---|---|---|---|---|
| Title/abstract | **None** | 0 | **2** | **50** |
| Full text | **Medium** | model default | 1 | **50** |

These are the defaults. Each stage has its own reasoning effort in **1 · Model**, and full text can use a different model. Per the [settings benchmark](https://jamesjiadazhan.github.io/ReviewCopilot_Benchmark/settings_benchmark.html):
- **Articles per API call:** one article per call kept as many of the included studies as two per call, and gave about 13% fewer records to read, but cost 28% more. So the default stays at two.
- **Parallel calls:** 50 parallel calls screened the four reviews about 4× faster than 6, with no errors.

**OpenAI Flex processing** (Model tab, *Processing → Flex*) halves the price of GPT-6 Luna, GPT-6.1 Terra and the GPT-5.6 models. Responses are slower, and when Flex capacity is busy the request is retried automatically; those attempts are not billed.

### Second AI reviewer (optional)

Like dual human screening, a second model can screen every record. Switch it on under **1 · Model → Second AI reviewer** and choose what reviewer 2 sees:

| What reviewer 2 sees | What it does | Cost |
|---|---|---|
| **The article** (default) | Reads each title/abstract or PDF itself, like reviewer 1: a fully independent second opinion. | About the same as reviewer 1. |
| **Reviewer 1's work only** | Sees only your criteria and reviewer 1's extracted elements (e.g. PICOS), decision and reason, then makes its own decision. It checks the reasoning, not the article. | About 70% of reviewer 1 at title/abstract and 15% at full text. |

Then choose what happens when the two disagree:

| When the reviewers disagree | What happens | Use it when |
|---|---|---|
| **Include the record** | The record goes on to the next stage. | Missing a study is costly. This is the usual choice at title/abstract. |
| **Ask an arbiter model** | A third model screens only the conflicting records, and its decision is final. | You want fewer extra records to read, at a small extra cost. |

The results CSV gains the columns `Conflict`, `Reviewer_1_Decision`, `Reviewer_2_Decision` and `Reviewer_2_Rationale`, plus `Arbiter_Decision` and `Arbiter_Rationale` when an arbiter is used. The run summary shows the conflict rate and the cost of each reviewer. Pilots measure all of them, so the cost projection includes all of them too.

What the [benchmark](https://jamesjiadazhan.github.io/ReviewCopilot_Benchmark/ai_reviewers_benchmark.html) found, at title/abstract across four published reviews:
- **A different model as reviewer 2 raises recall.** With Claude Haiku 5.5 added (include on conflict), 119 of 123 finally included studies were kept, against 117 for GPT-6 Luna alone. Humans had to read 989 records instead of 752, at about three times the cost.
- **A reviewer 2 that sees only reviewer 1's work did not help.** With GPT-6 Luna checking Luna's extraction, decision and reason (effort none or medium), recall stayed at 117 of 123 at title/abstract and 31 of 41 at full text, while humans had to read 18–30% more records. Used as the final decision-maker, it lost studies. See the [checker benchmark](https://jamesjiadazhan.github.io/ReviewCopilot_Benchmark/check_reviewer_benchmark.html).
- **An arbiter makes screening more precise, not more sensitive.** With two Luna runs and GPT-6.1 Terra as arbiter, recall stayed at 117 of 123. At full text, false positives fell from 15 to 13.

> **Privacy:** API keys are never written to disk. Your browser remembers them only if you tick *Remember keys*.

## Importing and deduplicating references

Searching several databases (PubMed, Embase, Web of Science…) returns many copies of the same paper. In **3 · Import & dedupe**:

1. **Add files.** Add the exports from each database, in any mix of formats. Each file's format is detected automatically. The app also reports how many records it holds, and how many of those have a DOI or an abstract.
2. **Find duplicates.** Records are compared using the rules of the [Systematic Review Accelerator](https://github.com/IEBH/SRA2) (Bond University), applied in this order:
   - records whose numeric year, pages, volume, issue or ISBN differ are **never** merged;
   - records with the same DOI are duplicates;
   - otherwise, records are duplicates if their titles are near-identical and their authors match.

   The first record in each group is kept and filled in from its duplicates (for example, a missing abstract or DOI). Values that differ are listed for review.
3. **Review.** Every group shows the reason it was matched. Tick a record to keep it as a separate study.
4. **Export or screen.** Download the unique records in any format, a CSV report of every duplicate, or click **Screen the unique records**.

Before matching, import cleans author lists, dates and page ranges (e.g. `123-30` → `123-130`), so the same paper exported by different databases still matches.

Two changes from SRA, both on by default:
- **Shared DOIs.** Conference supplements often give every abstract the same DOI, so a shared DOI is not treated as a duplicate when the titles are clearly different.
- **Bug fixes** to the original's author comparison.

A stricter author check is optional. On SRA's 3,082-record test library, deduplication takes about 0.1 s.

### Supported file formats

| Format | Extensions | Import | Export | Typical source |
|---|---|:-:|:-:|---|
| RIS | `.ris` `.txt` | ✓ | ✓ | Embase, Scopus, Web of Science, Ovid, CINAHL, Zotero, Mendeley, Rayyan, Covidence |
| MEDLINE / PubMed | `.nbib` | ✓ | ✓ | PubMed *Save → PubMed format* |
| EndNote XML | `.xml` | ✓ | ✓ | EndNote *File → Export → XML* |
| EndNote library | `.enl` | ✓ | ✓ | Native EndNote library |
| EndNote compressed library | `.enlx` | ✓ | – | EndNote *Compressed Library* |
| BibTeX | `.bib` | ✓ | ✓ | Google Scholar, LaTeX, JabRef |
| CSV / TSV | `.csv` `.tsv` | ✓ | ✓ | Spreadsheets, Rayyan / Covidence exports |
| JSON | `.json` | ✓ | ✓ | Reflib / ReviewCopilot |

The formats follow [Reflib](https://github.com/IEBH/Reflib), SRA's citation library, so a file exported here opens like one exported from SRA. The adapted code is credited in [`reviewcopilot/references/NOTICE.md`](reviewcopilot/references/NOTICE.md).

## Estimating cost with a pilot

1. Choose the model, write the criteria, and load your records and/or PDFs.
2. In **Cost estimator**, set the pilot size (e.g. 30 records or 5 PDFs) and the size of the full study, then click **Run pilot**.
3. ReviewCopilot screens a random sample and measures the real tokens used. It reports:
   - **projected total cost**, with a 95% confidence interval, and the projected run time
   - **expected number of full texts**, from the title/abstract include rate
   - **the same workload priced for every other model**, to compare options
4. **Whole-review estimate** adds both stages together, with a safety margin and an optional number of repeat runs.

A **quick estimate** (no API calls, free) is also available, but a pilot is far more accurate. This is especially true for reasoning models, whose hidden "thinking" tokens are billed as output.

*Example:* in the Juice review, a 25-record pilot cost $0.005. It projected $0.22 for all 1,183 records; the full run cost $0.20.

## Supported models

| Provider | Models | API key variable |
|---|---|---|
| Anthropic | Claude Fable 5.2, Opus 5.5, Sonnet 5.5, Haiku 5.5 | `ANTHROPIC_API_KEY` |
| OpenAI | GPT-6.3 Astra, GPT-6.2 Sol, GPT-6.1 Terra, GPT-6 Luna, GPT-5.6 Sol/Terra/Luna | `OPENAI_API_KEY` |
| Google | Gemini 4 Carbon, Neon, Hydrogen | `GEMINI_API_KEY` |
| DeepSeek | DeepSeek V4 Pro, DeepSeek Flash (V4.1) | `DEEPSEEK_API_KEY` |
| Zhipu / Z.ai | GLM-5.4, GLM-5.3, GLM-5.3-FlashX, GLM-5.3-Flash | `ZAI_API_KEY` |
| Moonshot | Kimi K3.1 Pro, Kimi K3 | `MOONSHOT_API_KEY` |
| Custom | Any OpenAI-compatible endpoint: Ollama (local, free), OpenRouter, Azure, Qwen, vLLM… | `CUSTOM_API_KEY` |

- **A model that isn't listed:** choose **Other model ID…** and type its ID.
- **Mainland-China GLM or Kimi accounts:** change the base URL under **Model → Advanced**.
- **Default list and prices:** edit [`reviewcopilot/models.json`](reviewcopilot/models.json).

Prices were checked on 2026-12-16 against each provider's official pricing page (standard tier). There are two exceptions:
- **DeepSeek:** the prices shown are peak rates; off-peak is half price.
- **Kimi K3:** prices come from third-party trackers and are marked *unverified* in the app.

Providers change prices often, so check them before budgeting.

## Eligibility frameworks

| Framework | Elements | Best for |
|---|---|---|
| **PICOS** (default) | Population, Intervention, Comparison, Outcome, Study design | Intervention reviews |
| PICO | Population, Intervention, Comparison, Outcome | Clinical questions |
| PICOT | PICO + Timing | Follow-up time matters |
| PICOTS | PICO + Timing, Setting | AHRQ-style comparative effectiveness |
| **PICOTSS** | PICO + Timing, Setting, Study design | Full specification |
| PECO / PECOS | Population, Exposure, Comparator, Outcome (+ Study design) | Exposure and observational questions |
| PCC | Population, Concept, Context | Scoping reviews (JBI) |
| SPIDER | Sample, Phenomenon of interest, Design, Evaluation, Research type | Qualitative and mixed methods |
| SPICE | Setting, Perspective, Intervention, Comparison, Evaluation | Services and policy |
| PIRD | Population, Index test, Reference standard, Diagnosis | Diagnostic accuracy |
| PFO | Population, Prognostic factor, Outcome | Prognosis |
| CoCoPop | Condition, Context, Population | Prevalence and incidence |
| ECLIPSE | Expectation, Client group, Location, Impact, Professionals, Service | Health policy |
| **Custom** | Any elements you name | Anything else |

Each element becomes a column in the results.

**Tip:** title/abstract and full-text screening work best with separate criteria. At title/abstract, say what to **keep when a detail isn't reported**. Abstracts often leave out details, such as whether a juice was 100% juice, that only the full text confirms.

## Example dataset

[`Juice.zip`](Juice.zip) contains a complete published review for trying ReviewCopilot end to end. Its question: *what are the effects of 100% orange juice on oxidative stress and inflammation in healthy adults?*

| Stage | Data | Human decisions |
|---|---|---|
| Title/abstract | 1,183 records (CSV) | 85 advanced to full text, 22 finally included |
| Full text | 85 PDFs | 22 included, 63 excluded |

[`examples/`](examples/) holds the original criteria and a script that re-screens the review and scores the AI against the human decisions. See [examples/README.md](examples/README.md).

## Command line and AI agents

Everything the app does is also available as commands that print JSON, so scripts and AI coding agents (Claude Code, Codex, Cursor…) can run reviews:

```bash
./reviewcopilot.sh dedupe --input pubmed.nbib embase.ris wos.txt \
    --output unique.ris --report duplicates.csv                        # merge databases, remove duplicates
./reviewcopilot.sh convert --input unique.ris --output unique.xml      # any format to any format
./reviewcopilot.sh models --provider openai                            # models and prices
./reviewcopilot.sh init-criteria --framework PICOTSS -o criteria.json  # criteria template
./reviewcopilot.sh screen --stage ta --input records.csv --criteria criteria.json \
    --provider openai --model gpt-6-luna --effort none --temperature 0 \
    --pilot 30 --target-n 12000 --max-cost 1                           # paid pilot, capped at $1
./reviewcopilot.sh export --run workspace/results/<run-id> --output includes.ris  # AI includes for EndNote/Zotero
```

On Windows, use `reviewcopilot.bat`. [AGENTS.md](AGENTS.md) lists every command, the output format, the exit codes, and the HTTP API.

## Validation

**Published results** (GPT-4, pooled across the 4 reviews):

| Sensitivity (recall) | Specificity | NPV | PPV (precision) | F1 | Balanced accuracy |
|---|---|---|---|---|---|
| **0.976** | 0.474 | 0.979 | 0.440 | 0.606 | 0.725 |

![Total confusion matrix heatmap](https://github.com/user-attachments/assets/be3e803a-edb1-4112-942e-8c85494b97e4)

**Re-tested with today's models (Dec 2026, GPT-6 Luna, Juice review):**

| Stage | Setting | Included studies kept | Specificity | Cost |
|---|---|---|---|---|
| Title/abstract (1,183 records) | effort none, T = 0 | **22 / 22** | 0.985 | $0.17 |
| Full text (85 PDFs) | effort medium | **20 / 22** | 0.855 | $0.09 |

Use AI screening as a second reviewer, not a replacement. Before relying on a full run, check sensitivity on a pilot that humans have labelled.

## Original Python scripts

The scripts from the paper, [`AI_title_abstract_screening.py`](AI_title_abstract_screening.py) and [`AI_full_text_screening.py`](AI_full_text_screening.py), still work on their own. They use OpenAI models.

<details>
<summary><b>How to run the original scripts</b></summary>

**Title/abstract screening**

1. Unzip `Juice.zip` and open `Juice/title_abstract_screening/AI_PICOS_screening.py`.
2. Add your OpenAI key:
   ```python
   client = OpenAI(api_key="YOUR_KEY")
   ```
3. Point it at the data and run it:
   ```python
   PICO_DR(
       current_directory = "Juice/title_abstract_screening",
       input_file_name = "Juice_human_final.csv",
       output_file_name = "Juice_PICOS_DR.csv",
       batch_size = 2,
       model = "gpt-4.1-mini",
       temperature = 0,
       # titles containing these words are excluded without calling the AI
       exclusion_keywords = ["editorial", "letter", "guideline", "conference", "proceeding",
                             "perspective", "congress", "meeting", "review", "comment",
                             "cases", "case of", "report"],
   )
   ```

**Full-text screening**

1. Open `Juice/full_text_screening/AI_full_text.py` and add your OpenAI key as above.
2. Point it at the PDF folder and run it:
   ```python
   full_text_PICO_DR(
       current_directory = "Juice/full_text_screening/All",
       output_file_name = "Juice_full_text_PICOS_DR.csv",
       model = "gpt-4.1-mini",
       temperature = 0,
   )
   ```

**With your own data:** edit the `PICOS1` criteria in the script and the exclusion keywords, which exclude matching titles without any AI call. To prepare a deduplicated CSV, run `./reviewcopilot.sh dedupe --input <your exports> --output records.csv`, or use the app's **Import & dedupe** tab.

</details>

## Citation

If you use ReviewCopilot, please cite our validation study:

> Zhan J, Suvada K, Xu M, Tian W, Cara KC, Wallace TC, Ali MK. Accelerating the pace and accuracy of systematic reviews using AI: a validation study. *Systematic Reviews*. 2025;15:24. [doi:10.1186/s13643-025-02997-8](https://doi.org/10.1186/s13643-025-02997-8)

```bibtex
@article{zhan2025reviewcopilot,
  author  = {Zhan, Jiada and Suvada, Kara and Xu, Muwu and Tian, Wenya and Cara, Kelly C. and Wallace, Taylor C. and Ali, Mohammed K.},
  title   = {Accelerating the pace and accuracy of systematic reviews using {AI}: a validation study},
  journal = {Systematic Reviews},
  year    = {2025},
  volume  = {15},
  pages   = {24},
  doi     = {10.1186/s13643-025-02997-8}
}
```

GitHub's **Cite this repository** button (from [`CITATION.cff`](CITATION.cff)) gives the same reference in APA or BibTeX. The app's **Welcome** tab also has copy and RIS-download buttons. In your methods, please also report the model, its settings and the AI's agreement with human reviewers.

## License

[MIT](LICENSE) © 2025 James Jiada Zhan
