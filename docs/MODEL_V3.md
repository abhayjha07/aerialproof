# V3 experiment record · 14 December 2026

[Licensing](MODEL_LICENSING.md) · [V2 reference](MODEL_COMPARISON.md) · [Training environment](TRAINING.md) · [Full source manifests](evaluation/model-v3/)

## What changed

The [V2 archive checksums](evaluation/model-v3/v2.sha256) cover the local .local-models/v2/run directory and a snapshot of the published evaluation records. The original candidate SHA-256 starts with 8d7efeebc3da and the selected epoch 11 checkpoint with 0b1a5eecc8ce. No experiment writes to that archive. Check it with `(cd .local-models/v2 && shasum -a 256 -c SHA256SUMS)`. The Git-ignored .local-models directory survives dist/ cleanup. It shares the computer's disk and is not an off-device backup.

The older 2,246-patch test set is retired. [V2 diagnostics](evaluation/model-v3/v2-diagnosis.json) use its prior predictions and ground truth to identify failure modes only. Eight context examples were sampled with seed 20261214 in each of four confusion cells. Water-to-grass examples include vegetation over channels and dark green surfaces. Water-to-road examples show crossings and a mix of asphalt and reflective surfaces. Road-to-building examples include uniform pavement, parking-like areas and canopy. Shadows and overhanging trees dominate several road-to-grass examples.

The historical subsets below are post-hoc and overlap. Dark means mean 8-bit grayscale below 70. Low texture means grayscale standard deviation below 10. Green-dominant means average green exceeds both other channels. These proxies cannot identify shadows or vegetation with certainty.

| Historical V2 group | Correct | Comparison |
|---|---:|---|
| Dark road | 4/24 | 614/760 lighter |
| Green-dominant road | 139/233 | 479/551 others |
| Road below 95% mapped purity | 147/183 | 471/601 at higher purity |
| Dark water | 73/90 | 55/124 lighter |
| Low-texture water | 80/119 | 48/95 textured |
| Green-dominant water | 60/105 | 68/109 others |

The dark-surface hypothesis depends on class. Dark water was relatively easy while dark roads were difficult. The partial-coverage road proxy provides little evidence of a width effect, and the purity rule already excludes very narrow carriageways. Water and grass lacked contextual cues at 8 m. Crossings and canopy can make the surface map diverge from visible pixels. Source changes, season, camera, paving material and ground scale co-vary in the older benchmarks. No single cause is identified. All previous labels were preserved.

## New data and partition integrity

[Fixed RD New anchors](../training/sites_v3.py) · [Parent hashes and exclusions](evaluation/model-v3/inventory.json) · [Individual target and context hashes](evaluation/model-v3/manifest.jsonl) · [Subtype counts](evaluation/model-v3/additions.json)

The acquisition adds 324 non-overlapping windows from 36 new town groups in the Netherlands. The parent imagery comes from [PDOK OrthoHR and BGT](MODEL_LICENSING.md). The new development sites sample 2024 and 2025 mosaics. The reserved 2024 test anchors are Middelburg, Vlissingen, Goes, Terneuzen, Zierikzee and Hulst in Zeeland and Maastricht, Roermond, Sittard and Heerlen in Limburg. Assignments precede training. Each anchor has nine fixed offsets. Group names describe sampling areas and are not a count of independent flights. Acquisition years and regions are known. Camera models, individual photographs, flight IDs, weather and true water chemistry are unavailable. All samples still share a national program. No claim of cross-sensor independence follows.

| Role | Town groups | Windows with retained targets | Building | Grass | Road | Water | Total |
|---|---:|---:|---:|---:|---:|---:|---:|
| Train | 40 | 412 | 2,822 | 1,539 | 3,520 | 3,014 | 10,895 |
| Validation | 8 | 87 | 765 | 481 | 740 | 360 | 2,346 |
| Calibration | 8 | 85 | 680 | 433 | 666 | 444 | 2,223 |
| New test | 10 | 82 | 769 | 374 | 784 | 336 | 2,263 |

New sites contributed 4,726 training patches from 178 windows, including 1,621 road and 1,641 water patches. Of those roads, 1,476 were local, 99 regional and 46 motorway carriageways. BGT specifies asphalt for 487, concrete paving stones for 363 and cement concrete for five. 495 lack a specific paving subtype. Water comprised 1,056 mapped watercourse and 585 water-area patches, including 751 with green-dominant pixels. Rivers, lakes, ponds and canals cannot be enumerated separately from these two source types. The 32-example training sheets per class show narrow channels, wakes, boats, changes in apparent water color, tree cover and intersections. They also show possible land-use changes. No subjective relabeling followed inspection.

The [V2 sampling rules](DATASETS.md#annotation-rules) apply to new centers, with conservative rejection of any mapped bridge deck plus one metre. Training windows allow up to 8 building, 8 grass, 16 road and 18 water patches. Other splits allow 12 per class. All arms see the same centers. At 12.5 cm per pixel, the 64-pixel square covers 8 m. The wide arm sees 128 pixels (16 m), using edge replication when the parent ends. Context can overlap within a single split. Parent windows never straddle splits. New window origins have a 10 km minimum separation from other partitions and the old test area. V2 training, validation and calibration groups retain their original roles. V2 test pixels never enter development. FloodNet and NAIP remain diagnostic only.

The preparation excluded 35,053 ineligible features and 4,829 nearly constant candidates. It removed 130 center near-duplicates and 184 wide-view near-duplicates. Both views use 64-bit perceptual hashes with distance at most six, plus SHA-256 identity checks. This removed 72 old training, nine old validation and 12 old calibration rows. Counts of features and candidates have different denominators. Differential rejection of low-texture water and narrow roads is a selection bias. All results concern eligible center patches.

## Predeclared comparison

The [four training configurations](../training/train.py) share ImageNet V1 initialization within backbone, one seed (20261214), RGB, 224 × 224 bilinear resize, ImageNet normalization, AdamW, the [V2 schedules and augmentation](TRAINING.md#training-recipe), frozen batch-normalization statistics and a batch size starting at 16. The run keeps a resumable state after each completed epoch and saves each improving checkpoint. Stop after three unimproved epochs once three fine-tuning epochs have run, or after 13 epochs. The validation criterion is macro F1. For ties across experiments, [ranking](../training/select_v3.py) considers balanced accuracy, minimum recall, lower between-town dispersion, water F1, road recall and ECE. Runtime is checked separately before integration.

| Experiment | Change from A |
|---|---|
| A | MobileNetV3-Small on expanded data, weighted cross-entropy as in V2 |
| B | Remove inverse-frequency loss weights, leaving natural sampling unchanged |
| C | EfficientNet-B0 with the same loss and schedule. Unfreeze the last two then three feature stages in place of the last three then six MobileNet blocks |
| D | Same MobileNet and loss with a 16 m field of view around each 8 m target |

A versus V2 measures the expanded pipeline under the original configuration. The exact training sample composition and validation-based checkpoint choice also changed. B tests one imbalance intervention, C changes backbone and associated block layout, and D changes context and resampling simultaneously. A single seed does not measure optimizer variance.

## Reproduction and isolation

Start with the two environments from [V2 training](TRAINING.md). The frozen graph binaries and private checkpoints stay on the training machine. For a source rebuild use the original V2 parent cache plus the new acquisition. For the published cohort, the V3 replay command alone retrieves required RGB windows, verifies digests, and recovers both crop sizes without depending on later revisions to BGT.

```sh
p=dist/v2env/bin/python
"$p" -m training.data_v3 --replay
caffeinate -i bash training/run_v3.sh
bash training/verify_v3.sh
.venv/bin/python -m training.score_v3 --final
"$p" -m training.plots_v3
```

To reproduce original selection from raw map data in an unfrozen working copy, run training.sites_v3 then training.data_v3 without --replay. Run training.inspection and training.coverage_v3 for the sheets and subtype counts with both source caches present. Acquisition is resumable. Map revisions require a separate dataset version. Re-running training on another machine may yield different hashes. Do not replace a published lock with a different run. The verification steps require the authorized, hash-matched V2 archive plus the historical benchmark caches. The frozen graphs cannot be reconstructed from their hashes alone.

After the [Indian evaluation](INDIA_EVALUATION.md), append `--orthophoto-gsd-m 0.125` for verified north-up 128 × 128 RGB V3 inputs. Unknown scale defaults to inconclusive. The local registry uses `.venv/bin/python -m training.registry VERSION patch.png` with baseline, v2 or v3. It checks binary digests, uses the historical 64-pixel area path for the baseline and the training PIL resize followed by the application's normalization for the candidates. Generic direct OpenCV bilinear resizing would introduce different pixels. The registry accepts no arbitrary external graph. The original application still uses its registered fallback. Scene cover scores have no role in C2PA, metadata, forensic or synthetic-image decisions.

## Validation and model choice

[All configurations and histories](evaluation/model-v3/experiments.json) · [Development scores](evaluation/model-v3/development.json) · [Selection and temperature](evaluation/model-v3/selection.json)

The four runs completed 13 epochs each on the Apple M4 with 16 GiB unified memory. Configured batch size stayed at 16. No swap was recorded at the sample times. Peak sampled Metal driver allocation across runs was 1,232 MiB. Epoch time includes validation and monitoring, excluding checkpoint serialization, acquisition and export. The total was 37 min 28 s. All figures below are percentages except F1, ECE and time.

| Run | Best epoch | Duration | Accuracy | Balanced | Macro F1 | Min recall | Water P / R | Road R | Raw ECE | Town accuracy range |
|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---|
| Frozen V2 | 11 | Prior run | 87.3 | 86.6 | .864 | 78.1 | 76.6 / 78.1 | 83.0 | .061 | 84.2–91.4 |
| A · Expanded | 10 | 6m26s | 88.7 | 88.1 | .881 | 81.1 | 84.1 / 81.1 | 85.5 | .040 | 84.9–90.8 |
| B · Unweighted | 10 | 6m31s | 88.9 | 88.1 | .883 | 80.0 | 84.0 / 80.0 | 87.4 | .036 | 85.2–91.3 |
| C · EfficientNet | 13 | 17m33s | 88.8 | 87.2 | .876 | 72.8 | 85.3 / 72.8 | 89.5 | .056 | 79.1–93.0 |
| **D · Wider view** | **10** | **6m58s** | **93.0** | **92.0** | **.924** | **83.6** | **93.2 / 83.6** | **94.5** | **.034** | **89.4–96.6** |

On the same expanded validation partition, A gained .018 macro F1 over V2. B differed from A by about .001. C took over twice as long as A and had lower water recall. D gained .043 over A and had the highest minimum and maximum town accuracy. The larger field of view gave the clearest gain in this experiment. The design cannot separate extra context from the effects of resampling. V3 is D at epoch 10. No other arm was scored on the new test set.

![Training curves and validation metrics](evaluation/model-v3/training.png)

## New geographic test

[Complete scores including both confusion matrices on every cohort](evaluation/model-v3/results.json) · [All raw test logits in manifest order](evaluation/model-v3/decisions.jsonl)

The [reservation](https://github.com/abhayjha07/aerialproof/commit/a874bef), [locked data](https://github.com/abhayjha07/aerialproof/commit/d184f44) and [selection and calibration](https://github.com/abhayjha07/aerialproof/commit/46d492d) preceded final prediction. Every model saw the same 2,263 target centers. V2 used the target alone and D included 4 m around each side. These are region-held-out estimates against map labels, within the Dutch program. They do not establish reliability for other sensors.

| All targets | V2 | V3 |
|---|---:|---:|
| Correct | 1,837 | 2,124 |
| Accuracy | 81.2% | 93.9% |
| Balanced accuracy | 80.4% | 93.8% |
| Macro F1 | .791 | .939 |
| Weighted F1 | .811 | .938 |
| Worst class recall | 65.2% | 91.4% |
| Town accuracy range | 59.1–87.2% | 90.6–98.4% |

Resampling the same ten towns in pairs with replacement 5,000 times (seed 20261214) gives a descriptive 95% percentile interval of +8.6 to +18.9 accuracy points and +.095 to +.228 macro F1. Separate accuracy intervals were 75.2–85.2% and 92.5–95.4%. Grouping accounts for local patch correlation but cannot remove program-wide mapping bias. Adjacent town groups can share acquisition conditions. The evaluation uses one seed, with no independent annotation review.

Rows are mapped classes. Each confusion vector follows Building, Grass, Road, Water order. P, R and F1 below use percentages.

| Class | V2 counts | V3 counts | V2 P / R / F1 | V3 P / R / F1 |
|---|---|---|---|---|
| Building | 700, 31, 30, 8 | 736, 3, 25, 5 | 82.7 / 91.0 / 86.7 | 92.7 / 95.7 / 94.2 |
| Grass | 8, 345, 1, 20 | 7, 342, 16, 9 | 67.9 / 92.2 / 78.2 | 94.5 / 91.4 / 92.9 |
| Road | 121, 42, 573, 48 | 48, 6, 724, 6 | 93.3 / 73.1 / 82.0 | 94.6 / 92.3 / 93.5 |
| Water | 17, 90, 10, 219 | 3, 11, 0, 322 | 74.2 / 65.2 / 69.4 | 94.2 / 95.8 / 95.0 |

V3 made 139 errors. Road-to-building errors fell from 121 to 48 and water-to-grass errors from 90 to 11. Grass recall lost three cases while its precision improved. Zierikzee showed an unusually large improvement from 59.1% to 94.1%, so the paired interval is more informative than just the pooled gain.

![Paired results, reliability and coverage](evaluation/model-v3/comparison.png)

### Calibration and abstention

Temperatures minimize negative log likelihood on calibration groups only. The frozen V2 retained T=1.8083 and .80 cutoff. V3 fitted T=1.6096 and selected .60, the lowest of .50, .60, .70, .80, .90, .95, .99 achieving 95% accepted accuracy and at least half coverage on its 2,223 calibration rows. Calibration coverage was 95.5% with 95.1% accepted accuracy. ECE uses ten equal-width top-score bins. Brier sums squared errors across four classes.

| Test quantity | V2 | V3 |
|---|---:|---:|
| ECE raw → scaled | .115 → .056 | .032 → .011 |
| Brier raw → scaled | .314 → .290 | .101 → .098 |
| NLL raw → scaled | .790 → .567 | .241 → .199 |
| Coverage | 1,620/2,263 (71.6%) | 2,166/2,263 (95.7%) |
| Accuracy among accepted only | 89.6% | 95.5% |
| Inconclusive | 643 | 97 |
| Errors with scaled top score ≥ .90 | 90 | 36 |

| True class | V2 coverage / accepted accuracy | V3 coverage / accepted accuracy |
|---|---|---|
| Building | 77.8% / 96.3% | 97.1% / 97.1% |
| Grass | 82.1% / 96.7% | 92.8% / 93.9% |
| Road | 63.3% / 85.9% | 95.0% / 94.1% |
| Water | 65.2% / 69.4% | 97.3% / 96.9% |

The global V3 cutoff accepted 89.6% of mapped water on calibration versus 95.5% overall. A calibration-only alternative chose the first threshold per predicted class reaching 95% precision on at least 30 calls. Cutoffs .60/.80/.70/.50 raised true water coverage to 90.8% but reduced coverage in the other three classes. The simpler global rule was frozen. On the new test it accepted 327/336 water patches. Of 36 high-score errors, 23 were mapped road cases. No operating point guarantees correctness.

### Historical diagnostics

| Cohort | V2 accuracy / macro F1 | V3 accuracy / macro F1 | V3 scaled ECE |
|---|---|---|---:|
| Retired Dutch test | 1,839/2,246 (81.9%) / .774 | 2,069/2,246 (92.1%) / .898 | .016 |
| FloodNet | 236/330 (71.5%) / .652 | 246/330 (74.5%) / .684 | .144 |
| NAIP | 7/11 (63.6%) / .557 | 10/11 (90.9%) / .914 | .100 |

Retired Dutch contexts came from the original mosaics with byte-identical center pixels. For FloodNet and NAIP only the original benchmark crops were used. Their physical extent does not reproduce the Dutch 16 m input contract. These are cross-domain stress checks. FloodNet roads improved only from 16 to 18 correct out of 63, including 38 confused with buildings. V3 made 34 high-score mistakes there versus 17 for V2. Accepted accuracy fell from 84.6% to 77.6% with increased coverage. This rules out using Dutch calibration as a universal reliability estimate. NAIP has only 11 cases.

![Seeded disagreements on new test patches](evaluation/model-v3/errors.png)

Six disagreements per true class sampled with seed 20261214, without changing labels or counts. Examples show roof and pavement texture ambiguity, overhead trees, water edges and possible structures crossing water. Review wider context and independently annotate ambiguous targets before attributing errors to architecture. The montage shows modified [OrthoHR 2024](https://www.pdok.nl/-/nu-hoge-resolutie-luchtfoto-2024-bij-pdok) from Beeldmateriaal Nederland / Kadaster with BGT map labels, via PDOK under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

## Runtime and decision

[CPU](evaluation/model-v3/startup.json) · [Chrome](evaluation/model-v3/browser.json) · [Artifact checksums](evaluation/model-v3/v3.sha256)

| Measurement on M4 | V2 | V3 |
|---|---:|---:|
| ONNX bytes | 6,097,605 | 6,097,605 |
| Fresh CPU session | 6.44 ms | 5.99 ms |
| Warm CPU median / p95 | 3.15 / 3.63 ms | 2.98 / 3.11 ms |
| Process peak RSS through inference | 102.4 MiB | 101.8 MiB |
| Chrome local WASM initialization | 258 ms | 228 ms |
| Chrome warm median / p95 | 6.5 / 6.9 ms | 5.7 / 5.9 ms |

Same graph family, separate runs. Timing differences cannot establish a speedup. One-thread CPU after imports and reading bytes, and Chrome 158 WASM with local routes, exclude download and image decode. Browser memory was not measured. V3 agreed with PyTorch on all 4,569 validation and calibration classes, maximum logit deviation .0002561. Application normalization agreed on the same examples, maximum difference .0000573. Browser inference on prepared tensors agreed on 32/32 probes with maximum difference .000021 and no drift over 100 repeats. This checks WASM inference separately from browser image decoding.

**Prefer V3 for local Dutch orthophoto research. Keep the application default unchanged.** Use 128 × 128 RGB pixels covering 16 × 16 m at the study resolution, with the middle 8 × 8 m as the label target. The registry checks dimensions, declared scale and graph identity but cannot independently verify geographic scale. Keep V2 available where only 8 m of imagery exists. No public deployment or graph distribution is warranted given unresolved rights and [observed failures on Indian UAV imagery](INDIA_EVALUATION.md). The new test partition is now exposed and must be retired for future model selection.
