#!/bin/bash
# Run at checkout root. Logs, checkpoints and weights are local.
set -eu
p=dist/v2env/bin/python
mkdir -p dist/v3
for arm in A B D C; do
  "$p" -u -m training.train --arm "$arm" >> "dist/v3/$arm.log" 2>&1
done
"$p" -m training.select_v3
