# Model v2 comparison · 14 December 2026

## Subsequent V3 geographic evaluation

[The Dutch comparison](MODEL_V3.md) evaluated V2 and V3 on the same fresh 2,263 targets. V3 achieved 93.86% versus 81.18% for V2. The V2 test below is a separate, earlier set.

[Indian transfer](INDIA_EVALUATION.md) evaluated frozen V3 alone. The seven-group OAM visual diagnostic reached 162/196 and the one-survey Bhopal diagnostic reached 185/274. Bhopal omits Grass truth. Water recall fell sharply in both. These results cannot rank V2 against V3 in India. Retain V3 for local Dutch research and the existing application registration for historical replay. No geographically diversified candidate was trained or promoted.

**Decision — retain the historical release and keep MobileNetV3-Small experimental.** The candidate improves on both baselines across held-out Dutch towns. Water recall remains weak. The candidate confuses roads with roofs outside this imagery program. Neither classifier should drive emergency response or image authenticity decisions.

[Reproduce training](TRAINING.md) · [Data and annotation rules](DATASETS.md#model-v2--dutch-orthophoto-patches) · [All reported metrics](evaluation/model-v2/comparison.json) · [Test predictions](evaluation/model-v2/decisions.jsonl) · [Selection record](evaluation/model-v2/selection.json)

## Same-sample comparisons

We evaluated three models on identical patches. The original uses the fixed RGB and gradient filter bank at 64 pixels. The statistical baseline standardizes 21 features (RGB means, standard deviations, 10th, 50th and 90th percentiles and mean absolute horizontal and vertical differences), then fits balanced multinomial logistic regression with C=1 on training rows only. The candidate fine-tunes MobileNetV3-Small and uses CPU ONNX inference. Scores below include every retained crop, with no abstention or test tuning.

| Split | Model | Correct | Accuracy | Balanced | Macro F1 | Weighted F1 | Lowest recall |
|---|---|---:|---:|---:|---:|---:|---:|
| Validation | Historical | 498/1,512 | 32.9% | 27.6% | .238 | .281 | 0% |
| Validation | Statistical | 936/1,512 | 61.9% | 64.4% | .610 | .606 | 41.0% |
| Validation | MobileNet | 1,320/1,512 | 87.3% | 86.6% | .865 | .872 | 77.9% |
| Test | Historical | 977/2,246 | 43.5% | 34.2% | .303 | .392 | 1.8% |
| Test | Statistical | 1,069/2,246 | 47.6% | 52.2% | .448 | .474 | 35.5% |
| Test | **MobileNet** | **1,839/2,246** | **81.9%** | **79.1%** | **.774** | **.821** | **59.8%** |

The candidate fell short of the 80% balanced accuracy and .80 macro F1 targets. The gain over the historical system was 38.4 accuracy points and .471 macro F1. Both training data and architecture changed, so this comparison cannot isolate the effect of transfer learning alone.

### Locked test confusion and per-class metrics

Rows are source map labels and columns are predictions. Counts include all 407 errors.

| Truth | Building | Grass | Road | Water | Support | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Building | 742 | 25 | 73 | 27 | 867 | 90.0% | 85.6% | .878 |
| Grass | 2 | 351 | 3 | 25 | 381 | 71.5% | 92.1% | .805 |
| Road | 68 | 53 | 618 | 45 | 784 | 87.5% | 78.8% | .830 |
| Water | 12 | 62 | 12 | 128 | 214 | 56.9% | 59.8% | .583 |

Town accuracy ranged from 73.3% in Tilburg to 89.6% in Helmond. A percentile bootstrap resampling whole towns 5,000 times (seed 20261214) gives a 77.9–85.7% accuracy interval. Paired resampling gives a gain of 33.2–44.7 accuracy points and .399–.555 macro F1 over the original, and 26.6–42.2 points and .258–.396 macro F1 over the statistical model. These are descriptive 95% ranges over eight groups. They omit training-seed variation, uncertain labels and changes to the acquisition program.

![Confusion matrix, class metrics, model comparison, calibration and town performance](evaluation/model-v2/evaluation.png)

### Calibration and abstentions

We minimized negative log likelihood on 1,556 calibration patches with temperature constrained to 0.25–5.0. The fitted temperature was 1.8083. On the calibration partition, we chose the first threshold from .50, .60, .70, .80, .90, .95, .99 reaching 95% accuracy at 50% or greater coverage. The .80 threshold accepted 1,163/1,556 at 96.3% accuracy. The rule returns inconclusive below that cutoff.

| Locked test measure | Raw softmax | Temperature scaled |
|---|---:|---:|
| Mean maximum score | 91.0% | 83.4% |
| ECE, ten equal-width bins | .091 | .022 |
| Brier, sum across classes | .272 | .252 |
| Negative log likelihood | .628 | .496 |

Scaling preserves argmax. At .80 the candidate accepted 1,512/2,246 (67.3%) with 1,424 correct (94.2%), falling below the 95% calibration objective. The remaining 734 were inconclusive. Only 94/214 water cases were accepted and 73 were correct. This means only 34.1% of true water cases received a correct, accepted result. [Class-level acceptance](evaluation/model-v2/acceptance.json) matters alongside the overall rate.

### Transfer outside the Dutch program

| Cohort | Historical accuracy / macro F1 | Statistical | MobileNet |
|---|---|---|---|
| FloodNet | 39/330 · .122 | 237/330 · .641 | 236/330 · .652 |
| NAIP | 6/11 · .525 | 5/11 · .423 | 7/11 · .557 |

These older diagnostic cohorts informed the project and cannot serve as fresh blind tests. On FloodNet, grass recall rose from 1/138 to 114/138. Road recall was only 16/63, with 44 roads called buildings. The statistical model had one more correct prediction than MobileNet. The scaled FloodNet ECE of .129 and 84.6% accuracy at 63.0% coverage show that calibration transferred poorly. All three NAIP roads were called buildings. Eleven NAIP samples cannot support a strong comparison.

![Seeded examples, true map class at left and predicted class below](evaluation/model-v2/examples.png)

Examples are sampled within each map class and outcome using seed 20261214, so their frequencies do not estimate prevalence. Flat roofs and plain asphalt can look similar at this scale. The water row includes a road-like crossing and tree cover. Some disagreements could reflect map-to-image mismatch. No relabeling or removal followed inspection. Cropped and resized [2024 OrthoHR](https://www.pdok.nl/-/nu-hoge-resolutie-luchtfoto-2024-bij-pdok) and BGT labels, Beeldmateriaal Nederland / Kadaster via PDOK, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

## Training and runtime

![Training, validation, class balance and stage timing](evaluation/model-v2/training.png)

Epoch 11 was selected by validation macro F1. Accuracy on augmented training examples continued to rise through epoch 13 while validation macro F1 declined. Only one full seed was run. See [history](evaluation/model-v2/history.json) and [configuration](evaluation/model-v2/config.json).

| Model | Size | CPU warm median | Chrome WASM median |
|---|---:|---:|---:|
| Historical | 2,464 bytes | 0.083 ms | Earlier run measured 0.125 ms mean |
| Statistical | 1,244 bytes fitted arrays only | 0.331 ms with features | No browser export |
| MobileNet | 6,097,605 bytes | 3.15 ms | 6.5 ms |

[Fresh CPU process](evaluation/model-v2/startup.json) on macOS ARM64 with ORT 1.32 and one thread. Session creation after reading bytes took 6.44 ms, first inference 3.40 ms and warm p95 3.63 ms. Peak process RSS rose from 73.2 to 102.4 MiB through inference. Preparing a decoded crop took 0.52 ms median. The statistical model array count excludes Python overhead. The historical CPU timing is from this comparison. Process RSS is not isolated model allocation.

[Chrome 158](evaluation/model-v2/browser.json) initialized the locally routed WASM runtime and session in 258 ms with graph bytes already in memory. Warm p95 was 6.9 ms across 100 stable repeats. All 32 validation tensors matched Python decisions, with maximum absolute logit difference 0.000031. No network download timing, browser peak memory or independent browser pixel preprocessing was measured. PyTorch and ONNX agreed on 3,068/3,068 validation and calibration argmax results. One float32 discrepancy required [higher precision verification](TRAINING.md#recorded-m4-run).

## Next decision

Prioritize independently reviewed water and road examples across cameras, ground resolutions and times of year. Include crossings and canopy as explicit mixed or obscured cases, and compare multi-scale context on development groups. Benchmark over multiple seeds. Reserve a new external UAV flight collection before another selection cycle. The exposed Dutch test set now belongs to the diagnostic record. No EfficientNet or quantization experiment was run. The observed class and domain errors make label review and sensor coverage higher priorities than a larger backbone or a smaller export.
