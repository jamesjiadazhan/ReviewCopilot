# Example dataset: Juice

`Juice.zip` in the repository root is one complete, published ReviewCopilot validation review. It covers both screening stages, so you can try the app end to end.

**Review question:** what are the effects of 100% orange juice on markers of oxidative stress and inflammation in generally healthy adults? (PROSPERO CRD42021235438)

| Stage | Input | Size | Human decisions |
|---|---|---|---|
| Title/abstract | `Juice/title_abstract_screening/Juice_human_final.csv` | 1,183 records | 85 advanced to full text; 22 finally included; 1,098 excluded |
| Full text | `Juice/full_text_screening/All/` | 85 PDFs | 22 included; 63 excluded (`Juice/full_text_screening/Juice_human_final_full_text.csv`) |

The zip also contains:
- the original screening scripts, whose PICOS criteria and keyword lists are in `criteria/`
- the original AI outputs, which the scorer compares against
- the review protocol

## Try it in the web app
The quickest way: click **Try the example dataset** in **4 · Title/Abstract** or **5 · Full text**. It loads the records (with human decisions) or the PDFs, plus the original criteria. To set it up by hand instead:

1. Unzip `Juice.zip`.
2. In **1 · Model**, choose a model.
3. In **2 · Criteria**, choose PICOS and paste the criteria from `examples/criteria/juice_ta.json` (title/abstract) or `juice_ft.json` (full text).
4. In **4 · Title/Abstract**, upload `Juice_human_final.csv`. Under "Compare with human decisions", choose `Human_Decision` and tick `Full_text_include` and `Full_text_exclude`.
5. In **5 · Full text**, choose the `full_text_screening/All` folder.
6. Run a pilot from **Cost estimator** first.

## Re-run and score it from the command line
```bash
export OPENAI_API_KEY=...
EFFORT=none   examples/run_examples.sh openai gpt-6-luna juice_ta   # title/abstract
EFFORT=medium examples/run_examples.sh openai gpt-6-luna juice_ft   # full text
examples/run_examples.sh openai gpt-6-luna --estimate               # free cost estimate
```
The zip is unpacked into `workspace/examples/` (git-ignored), and each run is saved in `workspace/examples/results_<effort>/`. The scorer (`examples/evaluate_examples.py`) prints the following, side by side with the original published runs:
- **Title/abstract:** recall of the finally included studies, sensitivity and specificity.
- **Full text:** recall and specificity.

On 2026-12-16, GPT-6 Luna kept all 22 finally included studies at title/abstract (effort `none`, temperature 0, $0.17). At full text it kept 20 of the 22 with specificity 0.855 (effort `medium`, $0.09).
