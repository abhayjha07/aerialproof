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

The local registry uses `.venv/bin/python -m training.registry VERSION patch.png` with baseline, v2 or v3. It checks binary digests, uses the historical 64-pixel area path for the baseline and the training PIL resize followed by the application's normalization for the candidates. Generic direct OpenCV bilinear resizing would introduce different pixels. The registry accepts no arbitrary external graph. The original application still uses its registered fallback. Scene cover scores have no role in C2PA, metadata, forensic or synthetic-image decisions.
