# Scene classifier evaluation · 14 December 2026

## Model v2 · completed transfer experiment

[Full comparison and charts](MODEL_COMPARISON.md) · [Training and reproduction](TRAINING.md) · [Manifest](evaluation/model-v2/manifest.jsonl) · [Per-sample decisions](evaluation/model-v2/decisions.jsonl) · [Metrics](evaluation/model-v2/comparison.json)

Twenty Dutch town groups supplied training data, five supplied validation and five supplied calibration. Eight geographically separate southern groups from a different year remained locked until selection. The [protocol](https://github.com/abhayjha07/aerialproof/commit/94e66f0), [source inventory](https://github.com/abhayjha07/aerialproof/commit/2808056) and [selected model and calibration settings](https://github.com/abhayjha07/aerialproof/commit/58d3ecb) precede the [score report](https://github.com/abhayjha07/aerialproof/commit/219e56a). No final labels were used for fitting or threshold selection.

On this shared test split, MobileNetV3-Small reached 1,839/2,246 (81.9%, macro F1 .774). The historical graph scored 977/2,246 (43.5%, macro F1 .303). A statistical baseline reached 1,069/2,246 (47.6%, macro F1 .448). Calibration improved reliability while selective performance remained uneven. The candidate remains experimental. The earlier findings below concern the historical system alone.

## Historical frozen baseline study

**Keep as an experimental replay baseline only.** The same graph fits all 120 development views and misses 291 of 330 external patches. No new model was trained, selected or calibrated. These are two different cohorts, so the gap between their scores cannot measure a change in model quality.

[Model card](MODEL_CARD.md) · [Sources and splits](DATASETS.md) · [Frozen protocol](evaluation/scene-study.v1.json) · [FloodNet outputs](evaluation/scene-study/floodnet-challenge.scores.json) · [NAIP outputs](evaluation/scene-study/naip-ap19.scores.json)

## Results

| Cohort | Correct | Accuracy | Balanced | Macro F1 | Weighted F1 | Top 2 | Log loss | Brier | ECE |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| NAIP | 6/11 | 54.5% | 58.3% | .525 | .500 | 72.7% | 4.31 | .953 | .531 |
| FloodNet | 39/330 | 11.8% | 15.2% | .122 | .096 | 37.6% | 10.20 | 1.617 | .787 |

All four training priors tie. Always choosing the first class gives 18.2% on NAIP and 17.6% on FloodNet. Uniform random choices expect 25% accuracy. Uniform scores yield log loss 1.386 and Brier .75. No test majority was used to choose a baseline.

Both matrices use truth in rows, predictions in columns. B and R are the non-flooded building and road classes. Recall gives accuracy within the true class. P, R and F1 are percentages.

| Cohort / truth | B | Grass | R | Water | n | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| FloodNet B |13|22|23|0|58|17.8|22.4|19.8|
| Grass |6|1|18|113|138|3.7|0.7|1.2|
| R |46|2|13|2|63|12.6|20.6|15.7|
| Water |8|2|49|12|71|9.4|16.9|12.1|
| NAIP B |2|0|0|0|2|66.7|100|80|
| Grass |0|0|0|3|3|0|0|0|
| R |1|0|2|0|3|100|66.7|80|
| Water |0|1|0|2|3|40|66.7|50|

![Confusion, precision and recall, sample mix, score distributions, reliability and selective accuracy](evaluation/scene-study/diagnostics.png)

[Metrics](../cli/scene_metrics.py) use mean class recall for balanced accuracy, natural log loss, summed multiclass squared error per observation and ten equal-width bins for frequency-weighted absolute top-score calibration gaps. Empty bins contribute zero. The reported 95% percentile ranges resample whole groups with replacement 5,000 times using seed 20261214. NAIP's 11 sites give 27.3–81.8%. FloodNet has one event, so no geographic interval exists. Resampling 73 photos gives 8.0–16.1% conditional on this event and may understate dependence between flights. Neither convenience sample supports population inference.

## What failed

1. **Fit and export.** [Reference controls](evaluation/scene-study/reference.json) use the original signed inventory and the frozen graph. The mission tensor matched an independent area resize, RGB transpose and single float32 scale exactly for every fit view and parent. Registered argmax recovered 120/120 fit labels and 11/11 parent assignments. BGR gave 81/120 and 8/11, double scaling 30/120 and 2/11, direct registered bilinear 79/120 and 8/11. The training and mission paths agree. A direct caller skipping area resize can differ. There is no evidence supporting a channel or label swap.
2. **Label semantics.** Three flood photographs stand in for grass. A park and flood scene contribute building examples. A road crop increases one parent's weight. Recovering those assignments says little about recognizing cover. The fixed features summarize color and gradients across quadrants. Weak regularization and many correlated views permit extreme margins on very few scenes.
3. **Scale and shift.** Training compresses whole 640 × 480 views into a square. The study applies mission area reduction to 256 × 256 dominant-cover tiles without stretching them through a 640 × 480 canvas. NAIP arrives already reduced. The generic bilinear path scored 12.4% on FloodNet, a difference of two correct calls. Descriptively, averaging per-image RGB means on decoded originals, development roads average (101,100,97) versus (183,183,188) in FloodNet. Grass averages (100,97,98) versus (104,117,79). Scene composition, geography, sensor and processing all change together. These observations cannot isolate their causal contributions.
4. **Errors.** The model called 113/138 grass patches water and repeated that confusion on all three NAIP lawns. Class imbalance alone cannot explain low balanced accuracy. Inspect locally generated examples by filename. Grass 8398-1536-0.png went to Water above .9999, Road 6413-3584-2048.png to Building at .986 and Water 7727-1280-2560.png to Road at .974.
5. **Confidence.** Mean maximum softmax was 89.7% on NAIP and 90.3% on FloodNet. FloodNet errors averaged 91.9% versus 78.8% on correct calls. At ≥.90, accuracy fell to 14/232 (6.0%, 70.3% coverage). Even ≥.99 gave 7.9% at 49.7% coverage. Do not adopt these thresholds. The optional evaluation decision helper can abstain on constant inputs. The benchmark always scores argmax. No independent calibration split exists. A positive global temperature cannot change argmax.

## Paired sensitivity

Same 330 patches and original labels. Changes below are percentage points. Flip rates follow B, Grass, R, Water order. Transformations add no independent observations. Cropping may alter content. Stable errors remain errors.

| Operation | Agreement % | Accuracy change | Mean top score change | Flip rates % |
|---|---:|---:|---:|---|
| Direct bilinear |97.6|+0.6|−0.1|6.9 / 2.2 / 1.6 / 0|
| JPEG Q75 |99.7|0|+0.05|0 / 0 / 0 / 1.4|
| Half size and back |97.9|−1.2|+0.1|8.6 / 0 / 1.6 / 1.4|
| Brightness ×1.15 |87.3|+0.3|+1.8|17.2 / 7.2 / 12.7 / 19.7|
| Contrast ×0.85 |93.6|−1.2|−0.7|12.1 / 3.6 / 3.2 / 9.9|
| Rotate 90° |96.1|+0.3|+0.2|8.6 / 1.4 / 7.9 / 1.4|
| Center 80% |99.1|0|+0.1|3.4 / 0 / 1.6 / 0|
| Gaussian blur radius 1 |98.5|−0.3|+0.1|5.2 / 0 / 1.6 / 1.4|
| PNG |100|0|0|0 / 0 / 0 / 0|

## Separate forensic controls

[Recorded observations](evaluation/scene-study/controls.json) cover 11 demo JPEGs, seven benign derivatives each and a Chrome PNG capture. No ELA splice flag or policy escalation occurred. SRM hints appeared on 5/11 Q60 exports and 2/11 each for half-size Q95 and half-size Q80. No hints appeared on untouched files, Q80 or Q95 alone, metadata removal, +15% contrast Q90 or the screenshot. EXIF was absent throughout, so removal provides no positive metadata control. Edge strength and luma histograms describe content. Contrast export raised median per-image 95th percentile gradient from about 64 to 72. Neither visualization has a manipulation decision rule.

These repeated controls measure advisory frequency, with unknown original editing histories. [Independent benign JPEGs](evaluation/independent-benign-jpeg.md) also produced residual hints. No real-world forgery false-positive rate follows. [Native C2PA tests](../tests/test_c2pa_native.py) separately exercise signed, wrong-trust, edited and unsigned fixtures. Signature validity is independent of scene accuracy.

## Runtime

[CPU](evaluation/scene-study/floodnet-challenge.timing.json) · [First session](evaluation/scene-study/startup.json) · [Browser](evaluation/scene-study/browser.json)

Single-thread ARM64 macOS, ORT 1.32.0. First session after imports and reading model bytes took 1.62 ms in one fresh process. Process peak RSS rose from 191 to 198 MiB through initialization, including the Python stack. A new session in an initialized process took 0.53 ms. Median preparation of decoded pixels took 0.059 ms. Reused inference took 0.080 ms median and 0.083 ms p95 over 200 calls. Batch 32 median was 2.27 ms with numerical parity checked.

Chrome 158 single-thread WASM module and session initialization took 227 ms with local routes and bytes in memory. Mean warm call including wrapper work was 0.125 ms over 200 repeats with zero drift. Identical tensors produced 330/330 matching decisions and maximum absolute logit difference 0.00000692 or less. Browser decode parity and peak browser memory remain unmeasured. Prefer lazy initialization and session reuse. Quantization offers little size benefit for 2,464 bytes.

## Reproduction

Use the repository Python environment and the exact versions and steps 1–2 in [AP-19](evaluation/ap19-naip-holdout.md#reproduce-the-run) to prepare NAIP and recreate the byte-matched frozen graph. Skip acquisition and replay when these artifacts already exist. Run from the repository root. Network access is needed only for missing inputs and dependencies. Cached reports are under dist/scene-study. Browser controls require web dependencies and installed Chrome.

```sh
.venv/bin/python -m scripts.acquire_floodnet
cmp dist/floodnet-v1/manifest.json docs/evaluation/floodnet-challenge.v1.manifest.json
cmp dist/floodnet-v1/parents.json docs/evaluation/floodnet-challenge.v1.parents.json
.venv/bin/python -m scripts.scene_reference
.venv/bin/python -m scripts.scene_study
.venv/bin/python -m scripts.scene_startup
.venv/bin/python -m scripts.scene_study --benchmark --cohort floodnet-challenge
node web/test/scene-runtime.mjs
env -u AERIALPROOF_C2PA_CA .venv/bin/python -m scripts.scene_controls
.venv/bin/python -m pytest -q tests/test_scene_study.py
```

Use --cohort naip-ap19 or --cohort floodnet-challenge for a single cohort. Compare generated scores with the committed JSON before refreshing any figure. With optional matplotlib 3.11.2, run `.venv/bin/python -m scripts.plot_scene_study` to render the committed reports. Timings vary. Preflight or hash mismatches require investigation and a new version for changed inputs. Normal tests need no remote imagery.

## Replacement plan

1. Define whether users need dominant ground cover or multi-object mapping. For the latter, use segmentation with an explicit mixed/unknown policy. For scene labels, annotate consistent ground footprints and retain mixed and out-of-domain examples for rejection testing. Treat flood state as a separate annotation problem.
2. Start with licensed new UAV surveys from many locations, seasons, cameras and altitudes. Supplement with newly reviewed NAIP sites and rights-cleared OpenEarthMap building, road and water masks. Label grass explicitly. Follow the [group reservation](DATASETS.md#leakage-prevention-and-final-reservation). Target hundreds of distinct photos per class across dozens of flight groups as a pilot. Estimate intragroup correlation and size the blind test to a predeclared interval width.
3. Compare a regularized color/texture baseline with MobileNetV3-Small at 160 and 224 pixels. Freeze a licensed pretrained backbone first, then unfreeze late blocks only with validation gains. Try EfficientNet-B0 if the first model misses recall targets. Plan for one 8–16 GB GPU, mixed precision and initial batches of 16–32, subject to profiling. CPU suffices for feature caching and a linear probe on a small pilot. These are planning estimates. No training time, memory or improvement is claimed.
4. Balance sampling by flight and class. Use plausible orientation and photometric augmentation only on fit groups. Choose on validation macro F1, worst-class recall, cross-region consistency and measured latency. Compare multiple seeds. Export to ONNX and require CPU/browser parity from original pixels, memory and cold-start measurements before release.
5. Fit temperature and an abstention rule only on separate calibration groups. Predeclare acceptable selective risk, coverage, subgroup recall and latency with intended users. Evaluate once on the locked external set with paired region bootstrap intervals, reliability, processing controls and failure analysis. Require meaningful gains over the incumbent and simple baselines. Keep the experimental warning if utility or uncertainty remains unacceptable.
