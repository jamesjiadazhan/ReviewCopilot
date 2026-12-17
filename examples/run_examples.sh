#!/usr/bin/env bash
# Re-run the Juice example review (title/abstract + full text) with any model, then compare
# against the human decisions and the original published ReviewCopilot outputs.
#
#   EFFORT=none examples/run_examples.sh openai gpt-6-luna          # both stages
#   EFFORT=medium examples/run_examples.sh openai gpt-6-luna juice_ft  # full text only
#
# Every dataset runs at temperature 0, as in the published results (criteria/<name>.temperature).
# Models that only allow their default temperature (GPT-6, GPT-5.6, current
# Claude) ignore it; run_config.json records "temperature_sent". For a model that is not in the
# catalog, set INPUT_PRICE / OUTPUT_PRICE (USD per 1M tokens), e.g. gpt-4.1-mini: 0.40 / 1.60.
# Reasoning effort: EFFORT=none|low|medium|high|xhigh (default low). Results go to
# workspace/examples/results_<EFFORT>/ unless OUT is set.
# Needs the provider's API key in its environment variable (e.g. OPENAI_API_KEY).
# Costs real money: run `examples/run_examples.sh <provider> <model> --estimate` first.
set -e
cd "$(dirname "$0")/.."
PROVIDER=${1:?provider}; MODEL=${2:?model}; shift 2
ESTIMATE=0
if [ "${1:-}" = "--estimate" ]; then ESTIMATE=1; shift; fi
ALL="juice_ta juice_ft"
SETS=${*:-$ALL}

EX=workspace/examples
EFFORT=${EFFORT:-low}
OUT=${OUT:-$EX/results_$EFFORT}
mkdir -p "$EX" "$OUT"
for z in Juice; do
  [ -d "$EX/$z" ] || unzip -q -o "$z.zip" -x '__MACOSX/*' '*.DS_Store' -d "$EX"
done

data_args() {
  case $1 in
    juice_ta) echo "--input $EX/Juice/title_abstract_screening/Juice_human_final.csv" ;;
    juice_ft) echo "--pdf-dir $EX/Juice/full_text_screening/All" ;;
  esac
}

for name in $SETS; do
  stage=${name##*_}
  kw=(); [ -f "examples/criteria/$name.keywords" ] && kw=(--exclude-keywords "$(cat examples/criteria/$name.keywords)")
  extra=()
  [ -f "examples/criteria/$name.temperature" ] && extra+=(--temperature "$(cat examples/criteria/$name.temperature)")
  [ -n "${INPUT_PRICE:-}" ] && extra+=(--input-price "$INPUT_PRICE")
  [ -n "${OUTPUT_PRICE:-}" ] && extra+=(--output-price "$OUTPUT_PRICE")
  hum=(); [ "$stage" = ta ] && hum=(--human-col Human_Decision --human-include Full_text_include --human-include Full_text_exclude)
  if [ $ESTIMATE = 1 ]; then
    ./reviewcopilot.sh estimate --stage $stage $(data_args $name) --criteria examples/criteria/$name.json "${kw[@]}" "${extra[@]}" \
      --provider "$PROVIDER" --model "$MODEL" --effort "$EFFORT" \
      | python3 -c "import json,sys;d=json.load(sys.stdin);print('$name', d['n_records'], 'records, estimated \$%.3f' % d['selected_model']['cost'])"
    continue
  fi
  echo "Screening $name with $MODEL ..." >&2
  ./reviewcopilot.sh screen --stage $stage $(data_args $name) --criteria examples/criteria/$name.json "${kw[@]}" "${hum[@]}" "${extra[@]}" \
    --provider "$PROVIDER" --model "$MODEL" --effort "$EFFORT" --workers 6 --max-cost 5 --name "$name" --out "$OUT" --quiet > "$OUT/$name.result.json" &
done
wait
[ $ESTIMATE = 1 ] || .venv/bin/python examples/evaluate_examples.py --examples "$EX" --results "$EFFORT=$OUT"
