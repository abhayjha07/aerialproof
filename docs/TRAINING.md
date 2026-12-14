# MobileNetV3-Small transfer experiment

This experiment trains a four-way classifier for dominant cover in small aerial patches. It runs outside the product. The release mission, its labels, signature checks and [historical classifier](MODEL_CARD.md) remain reproducible.

## Environment and commands

Runs from the repository root with Python 3.14.3 on an Apple M4, 16 GiB unified memory, approximately 75 GiB initial free disk and no initial swap. The system interpreter creates a separate environment under ignored dist/. The [pinned packages](../training/requirements-mac.txt) describe macOS ARM64. The product environment and CI do not require PyTorch. Set up web dependencies with npm ci in web/ and install Chrome for the optional browser harness.

```sh
python3 -m venv dist/v2env
P=dist/v2env/bin/python
"$P" -m pip install -r training/requirements-mac.txt
"$P" -m training.check_runtime
"$P" -m training.replay
caffeinate -i "$P" -u -m training.train 2>&1 | tee -a dist/v2/train.log
"$P" -m training.export
node web/test/transfer-runtime.mjs
"$P" -m training.evaluate
```

The comparison command also needs the frozen v1 graph and the older FloodNet and NAIP caches. See the [historical reproduction steps](EVALUATION.md#reproduction) to restore them if missing. Run the pipeline one command at a time and check for errors. Replay uses the released map-derived coordinates and verifies source and crop digests. To independently audit polygon generation, run `"$P" -m training.acquire` then `"$P" -m training.prepare` instead of replay. Initial acquisition uses five threads, HTTP retries and an atomic per-file cache. Only the 456 designated windows are requested. Changing source layers may prevent exact regeneration. Keep the frozen manifest intact and version any new cohort independently.

For a pilot, run `"$P" -m training.prepare --preview` on a partial acquisition and `"$P" -m training.train --pilot`. This isolates two epochs in dist/v2/pilot, temporarily reserving some training towns for smoke validation. It never reads final test pixels. Pilot inventory depends on cache contents. The full run initializes again from the original ImageNet weights.

## Training recipe

- [Torchvision MobileNetV3-Small IMAGENET1K_V1](https://docs.pytorch.org/vision/stable/models/generated/torchvision.models.mobilenet_v3_small.html). Verify the [weight digest](../training/train.py) before loading. Replace the last linear layer with four outputs. Preserve the order Building, Grass, Road, Water throughout. The [Torchvision licensing note](https://github.com/pytorch/vision/blob/main/docs/source/models.rst) distinguishes implementation rights from possible training-data terms. Weights and exports stay local for research. Review rights before redistribution.
- Resize the full RGB patch bilinearly to 224 × 224, divide by 255, normalize by means (0.485, 0.456, 0.406) and standard deviations (0.229, 0.224, 0.225). Preserve the whole footprint instead of the ImageNet preset's center crop. Upsampling does not restore detail.
- Train only with independent horizontal and vertical flips, random quarter turns, brightness ×0.87–1.13, contrast ×0.88–1.12, 20% JPEG Q82–97 and 20% intermediate resize to 50–63 pixels. Seed 20261214 controls initialization, order and per-sample augmentation. Hardware kernels can yield different floating point results.
- Batch 16. Decode and verify individual PNGs on demand. Two persistent loader workers prefetch two batches each. Weighted cross-entropy uses N/(4 × class count). AdamW with weight decay 0.01 and separate stage cosine schedules down to 10% nominal rate. The first three epochs train the classifier at 0.001 with frozen features. The next two unfreeze the final three feature blocks, then six blocks. Fine-tuning starts at 0.0002 for the classifier and 0.00004 for the backbone. Batch normalization statistics stay frozen. Dropout remains active in the classifier during training.
- Select the earliest highest validation macro F1. Stop after three epochs without improvement once at least three fine-tuning epochs have run, or at epoch 13. Training curves use online augmented predictions and report unweighted cross-entropy for comparability. Validation is deterministic and uses the epoch-end checkpoint.

## Resource management and resumption

MPS uses float32 and a cap of 55% of Metal's recommended working set. Use --cpu for a fresh CPU run if needed. On macOS, sample system pressure and swap at epoch boundaries and every 60 steps. Pause under elevated pressure. Halve the batch for the following epoch down to four if sampled driver allocation exceeds 4,608 MiB or swap grows by more than 256 MiB in an epoch. Sampled memory does not capture all transient peaks.

Keep the Mac awake with caffeinate during the command. This prevents idle system sleep while the command runs. Closing the terminal or rebooting can still interrupt it. Reissuing the same command loads dist/v2/run/last.pt, verifies configuration and manifest, restores model, optimizer, best index, next batch size and log, and derives order and scheduling from the epoch. A partially completed epoch restarts. Each improving checkpoint has a separate epoch file. The latest complete state and structured history use atomic replacement. Archive a run before trying new settings.

## Selection and publication

The [export step](../training/export.py) reads only validation and calibration pixels. It verifies raw-logit parity on both partitions, embeds class order in a single-file ONNX opset 17 graph, and writes a hash-bound selection record. The [browser harness](../web/test/transfer-runtime.mjs) compares eight validation tensors per class in local Chrome WASM. The [comparison](../training/evaluate.py) requires these records. It computes baselines and final metrics without modifying model weights or thresholds.

For the recorded run, copy config.json, history.json, selection.json, startup.json, browser.json and comparison.json from dist/v2/run to docs/evaluation/model-v2 only after reviewing the run. Run `"$P" -m training.decisions` to reconstruct the per-example predictions from local logits and verify confusion counts and coverage. Regenerate plots with `"$P" -m training.plots`. Keep other runs separate. The examples montage requires the matching local predictions and crop cache. A different model needs fresh, untouched test groups for a confirmatory comparison.

For a fresh-process CPU benchmark, run `"$P" -m training.startup` on macOS after export. The log goes to dist/v2/run/startup.json. To inspect a matching orthophoto chip locally, run `"$P" -m training.predict path/to/patch.png`. Supply a square 8 m patch of at least 64 × 64 pixels. The tool checks dimensions, detail, digest and output shape but cannot verify physical footprint, geographic origin or sensor type. The output includes logits, temperature-scaled scores and a selective decision. Running it on another domain invalidates the calibration assumptions.

### Recorded M4 run

The initial smoke pilot used 659 fit and 104 temporary validation patches from training towns. The full run started again from the pinned torchvision weights. All 13 epochs completed in 210.56 seconds of measured epoch time (including validation and monitoring, excluding acquisition, setup, checkpoint serialization and export). The best was epoch 11. The patience rule never fired. All batches retained a configured size of 16. Sampled peak Metal driver allocation was 1,119 MiB, process peak RSS about 762 MiB, pressure normal and swap zero. Driver allocation and RSS can share physical memory. No paid services ran.

The initial float32 comparison failed its per-logit tolerance on one of 12,272 values. Rechecking all 3,068 validation and calibration examples with ONNX graph optimizations disabled still produced one exception and no label changes. Maximum optimized vs unoptimized ONNX difference was 0.0000191. The export check records exceptional rows and adjudicates each with the same PyTorch weights in float64, applying the original absolute tolerance 0.0002 and relative tolerance 0.0001 to the higher precision reference. Class decisions must agree across runtimes. This exception procedure was added after seeing the validation discrepancy, before scoring the test set.
