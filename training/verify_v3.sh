#!/bin/bash
# Freeze calibration, verify application and browser inference. Never run test scoring here.
set -eu
p=dist/v2env/bin/python
folder=docs/evaluation/model-v3
arm=$("$p" -c 'import json; print(json.load(open("docs/evaluation/model-v3/experiments.json"))["winner"])')
run=.local-models/v3/$arm
"$p" -m training.export --v3
"$p" -m training.startup --v3 "$arm"
node web/test/transfer-runtime.mjs "$run"
cp "$run"/{selection,browser,startup}.json "$folder"/
.venv/bin/python -m training.score_v3
