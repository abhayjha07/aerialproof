# Frozen V3 on Indian aerial imagery

14 December 2026 · [Pre-inference lock](evaluation/india/lock.json) · [Results](evaluation/india/results.json) · [Stress tests](evaluation/india/diagnostics.json) · [Source register](evaluation/india/sources.json)

**Keep V3 for local Dutch orthophoto research. Abstain from operational use in India, especially water detection.** Of 88 independently mapped Bhopal water targets, V3 called 76 Grass. Even among the 83 water targets that cleared the Dutch threshold, only ten were correct. AerialProof cannot establish flooding, safety, damage or authenticity from these scores.

## What transferred

Two separate Indian diagnostics use the same frozen graph as the [historical Dutch study](MODEL_V3.md). OAM has visually selected targets and seven geographic groups. UAVPal has independent publisher polygons from one Bhopal survey and no Grass reference class. None of these samples entered model development. The Indian sets are now exposed for diagnosis. Reserve new geography for future claims.

| Measurement | Dutch reference | India · OAM | India · UAVPal |
|---|---:|---:|---:|
| Correct | 2,124/2,263 | 162/196 | 185/274 |
| Accuracy | 93.86% | 82.65% | 67.52% |
| Difference from Dutch | — | −11.20 pp | −26.34 pp |
| Geographic groups | 10 | 7 | 1 |
| Group bootstrap 95% range | 92.46–95.43% | 77.68–92.05% | unavailable |
| Balanced accuracy | 93.83% | 84.07% | 64.84%¹ |
| Macro F1 | .939 | .818 | .690¹ |
| Weighted F1 | .939 | .822 | .712 |
| Mean maximum score | 93.82% | 87.95% | 89.65% |
| ECE | .0108 | .0551 | .2213 |
| Multiclass Brier | .0984 | .2543 | .5321 |
| Negative log likelihood | .1986 | .5044 | 1.0607 |
| Accepted at .60 | 2,166 (95.71%) | 182 (92.86%) | 262 (95.62%) |
| Accepted accuracy | 95.52% | 86.26% | 68.32% |
| Errors scoring ≥.90 | 36 | 7 | 46 |

¹ Bhopal macro averages cover only Building, Road and Water. Four prediction columns and the full probability vector remain in use. All 77 Grass calls are errors on this subset. Performance on actual Bhopal grass is unknown. Differences are descriptive and depend on sampling and class composition. There is no pooled estimate for India.

Bootstrap ranges resample whole geographic groups 5,000 times with replacement, seed 20261214, and recompute patch accuracy. OAM has too few groups for dependable population inference. Some groups contain just one class or one target. A tile bootstrap would exaggerate independence in Bhopal. Adjacent targets can share surrounding context.

### Performance by reference class

| Set | Class | n | Precision | Recall | F1 | Recall change vs Dutch | Accepted | Accepted accuracy |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| OAM | Building | 53 | .831 | .925 | .875 | −3.3 pp | 50/53 | 94.0% |
| OAM | Grass | 59 | .855 | .898 | .876 | −1.6 pp | 55/59 | 94.5% |
| OAM | Road | 27 | .694 | .926 | .794 | +0.25 pp | 27/27 | 92.6% |
| OAM | Water | 57 | .897 | .614 | .729 | −34.4 pp | 50/57 | 66.0% |
| UAVPal | Building | 134 | .963 | .963 | .963 | +0.6 pp | 130/134 | 96.9% |
| UAVPal | Grass | 0 | — | — | — | — | — | — |
| UAVPal | Road | 52 | .898 | .846 | .871 | −7.7 pp | 49/52 | 87.8% |
| UAVPal | Water | 88 | .857 | .136 | .235 | −82.2 pp | 83/88 | 12.0% |

![Count and row-normalized confusion by cohort](evaluation/india/confusion.png)

### Geography and acquisition

The table gives **correct / eligible** per acquisition and class. Dates and sensors are provider reports. The first two entries are in Maharashtra. North-up projected pixel sizes are measured at each source center, rounded here. Acquisition identifiers are suffixes of the full IDs in the [register](evaluation/india/sources.json).

| Site and source | Year | Sensor | Source CRS EPSG | cm/px | Building | Grass | Road | Water |
|---|---|---|---:|---:|---:|---:|---:|---:|
| Mumbai · Lokhandwala Lake b43e1 | 2019 | Parrot Anafi | 32643 | 5.00 | — | — | — | 31/40 |
| Sativali · hot spring 214fb | 2018 | Parrot Anafi | 32643 | 3.00 | 1/1 | — | — | — |
| Varanasi · IIT BHU d6491 | 2017 | DJI Phantom 4 | 32644 | 3.24 | 7/8 | 35/37 | — | — |
| Thiruvananthapuram · Sports Hub 32882 | uncertain² | GoPro HERO4 Black | 32643 | 6.17 | 9/10 | 17/21 | — | — |
| Imphal area · MUES a5537 | 2019 | Phantom 4 Pro | 32646 | 2.83 | 19/20 | 1/1 | 6/8 | 2/2 |
| Imphal area · Thongju a551d | 2020 | Mavic 2 Pro | 32646 | 12.44 | 3/4 | — | 19/19 | — |
| Imphal area · Sekmai a553c | 2019 | Mavic 2 Pro | 32646 | 5.09 | 4/4 | — | — | 2/15 |
| Vansar, Gujarat aee0e | 2024 | DJI Mavic 3 Thermal, RGB channels | 4326 | 2.16 | 2/2 | — | — | — |
| Vijayawada · Singh Nagar 61fe9 | 2024 | Sony A6100 | 3857 | 5.02 × 4.99 | 4/4 | — | — | — |
| Bhopal · UAVPal | 2023 | DJI Phantom 4 | 32643 | 2.17 | 129/134 | — | 44/52 | 12/88 |

² The Sports Hub title says 23 February 2022 and the metadata starts 2 January 2015. Retained for same-image visual interpretation only. No temporal comparison. The three Manipur acquisitions share one conservative geographic group (56/73). Mumbai contributes only lake targets. No inference about Nashik, Pune, Nagpur or statewide performance is warranted.

![Class recall and source-specific results with measured GSD](evaluation/india/transfer.png)

## Why the scores matter

We used ten equal-width maximum-score bins, frequency-weighted absolute accuracy gaps, summed four-class squared error per observation and natural log loss. The archived temperature reduced raw ECE from .1021 to .0551 on OAM and .2734 to .2213 on UAVPal. Scores still overstated accuracy by 5.3 and 22.1 percentage points on average. At .90, 114/121 OAM calls and 137/183 Bhopal calls were correct. Even at .99, Bhopal had 17 errors in 72 retained calls. These curves are descriptive. No local threshold, mapping or temperature was selected.

![Reliability, ten-bin score frequencies and accepted accuracy at successive thresholds](evaluation/india/calibration.png)

### Error review

![Seeded correct examples on the left and largest-score errors on the right, from OAM](evaluation/india/visual-gallery.png)

Squares outline the central target. Titles give reference → prediction and rounded top score, including calls below threshold. A displayed 100% is rounding. Three seeded correct examples per row are paired with up to three highest-score errors. The restricted Bhopal gallery stays under `dist/india/survey-gallery.png`.

- **Water appearance.** Bright rippled Mumbai water (b43e1-12) scored about .99 for Grass. Six turbid Sekmai river targets went to Building, six to Road and one to Grass. In Bhopal, 121370 and 121594 each yielded 16 water-to-grass errors. The same systematic failure can recur many times within a water body. Dark Bhopal water had 9/12 correct versus 3/76 elsewhere. Almost all Bhopal water was low-texture (87/88). The pooled observations cannot isolate reflectance, compression, sensor processing or season.
- **Roofs, roads and shadows.** Flat light roofs sometimes resemble pavement. Four OAM roofs and five Bhopal buildings went to Road. Two OAM roads and five Bhopal roads went to Building. The latter include shaded sections of broad paving in 121483. Thirteen publisher road targets on tiles 121664, 121483, 121274 and 121423 looked like yards, plazas or ambiguous alleys before scoring. They scored 7/13 versus 37/39 for other roads. Removing them as a sensitivity check gives 178/261 overall (68.2%). Primary counts include them. No independent material, building height or shadow labels exist.
- **Vegetation and lighting.** Four OAM Grass targets went to Water. Dark grass was 17/21 correct versus 36/38 elsewhere. Dark means center grayscale mean below 70 and low texture means standard deviation below 10, following the Dutch diagnostics. These are brightness proxies. The two dominant turf sites differ in camera, apparent dryness and illumination. A stadium and a campus cannot represent seasonal grassland.
- **Scale and camera.** The two Mavic 2 Pro sources scored 22/23 in Thongju and 6/19 in Sekmai. Their label mixes differ substantially. Native sampling and effective optical detail also differ. The geographic comparison does not identify an independent country or camera effect.

### Controlled stress tests

Each perturbation affects exactly the same locked examples. Values give correct count and number of changed top classes. The original RGB orthomosaics already use JPEG compression.

| Input | OAM, n = 196 | UAVPal, n = 274 |
|---|---:|---:|
| Original scale | 162 | 185 |
| Re-encode Q60 | 148 · 34 flips | 210 · 52 flips |
| Only central 8 m, 64 px | 130 · 57 flips | 138 · 70 flips |
| Same 16 m at simulated 1 m/px, 16 px | 97 · 114 flips | 207 · 145 flips |

The last two deliberately bypass input eligibility for diagnosis. No acquired low-resolution satellite data is represented here. Compression cost 23 correct OAM calls and recovered nine. It cost 13 and recovered 38 in Bhopal. The opposite directions and substantial label churn rule out treating recompression as a general fix.

### Unsupported inputs and abstention

On four [scikit-image reference photographs](https://scikit-image.org/docs/stable/api/skimage.data), four project screenshots, a generated document, a constant image and four seeded noise arrays, the old local V3 checks would have accepted **10/14**. This includes a coffee photograph scored .985 Building, a document scored .906 Water and all four noise arrays scored above .99 Water. These are convenience probes. A portrait is only a proxy for a selfie. No claim about the prevalence of such errors or detection of genuine satellite content follows.

The [local registry](../training/registry.py) now returns inconclusive without scores for V3 unless the caller declares a north-up orthophoto at 0.125 m/px and provides 128 × 128 RGB with sufficient variation. All 14 unsupported examples defaulted to inconclusive. This only checks the declared input contract. Misdeclared or out-of-taxonomy images can pass. For example, nine separately inspected Sekmai field patches met scale requirements. V3 accepted six as Grass and two as Water, leaving one inconclusive. These fields have no verified four-class labels and contribute **zero** accuracy observations. Do not treat agricultural vegetation as grass by default.

Keep signed missions, historical model replay, forensic inspection and C2PA independent. This gate applies to the local V3 utility only. The browser's registered graph has not been replaced.

## Design and provenance

- **Identity.** Verified 35 V2 and 64 V3 checksums, including checkpoints, exports and archived records. Archived records matched the published evaluation files. Both ONNX graphs carry the same ordered class names. V3 is arm D, epoch 10, SHA-256 `8dbd86d7d5948887f3e66c1e7ee840b4fca5159b88ad0558a773e3a9ff87187a`. The [Dutch selection](evaluation/model-v3/selection.json) binds the checkpoint and manifest. Temperature 1.6096420657975181 and threshold .60 remained fixed. No fitting, label permutation or graph change.
- **Acquisition.** Queried [OpenAerialMap](https://openaerialmap.org/legal/) metadata over 68–97° E, 7–36° N and reviewed titles, bounding boxes, providers, RGB mosaics and terms. The query includes other countries. Only identified Indian sites were included. Download the registered GeoTIFF URLs directly and verify SHA-256. [UAVPal](https://research.utwente.nl/en/datasets/uavpal/) by Maiti, Oude Elberink and Vosselman supplies contemporaneous February 2023 imagery and hand annotations. [Dataset paper](https://research.utwente.nl/files/344301044/UAVPal_A_New_Dataset_for_Semantic_Segmentation_in_Complex_Urban_Landscape_With_Efficient_Multiscale_Segmentation.pdf) · [DANS release](https://doi.org/10.17026/dans-z55-6gt4) · [rights and attribution](MODEL_LICENSING.md#indian-evaluation-material).
- **Metric alignment.** Require north-up georeferencing and uint8 RGB. Transform pixel basis vectors into the local northern UTM zone. Reject coarser than 12.5 cm on either axis. Use the northwest projected bounds plus the recorded metre offsets. Average-resample to a projected 16 × 16 m square at 128 × 128. The truth is the central [32, 96) square on both axes. The Bhopal GeoPackage and every tile must agree with EPSG:32643 and the VRT origins. Pixel size does not certify absolute geolocation or effective optical resolution.
- **Visual set.** One assistant review of the imagery, independent of V3 predictions, with no second annotator. [Nominations and exclusions](../training/india/visual.py) specify local offsets, class and reasons. Select visually dominant roofs, maintained grass, paved carriageways and open water, using the surrounding mosaic for context. Visual review estimates central coverage and cannot certify exact polygon purity. Exclude unclear vegetation, narrow or occluded roads, ambiguous roofs and river edges. A suspected roadway in Vijayawada resolved into railway tracks on close review. All 29 such nominations were excluded. Optical artifacts, unknown turf composition and selection of easy interiors may bias the result.
- **Publisher set.** From 529 tiles, use a seeded round-robin of eligible Water, Road and Building parents, up to 20 new tiles per class, collecting all qualifying centers on each selected tile. This produced 50 unique tiles and 282 initial targets. Use 9 m spacing within a tile and compare geographic coordinates across tiles. Remove conflicts and apply the Dutch 1 m water inset before scoring purity. Rasterize valid polygons on the same 12.5 cm grid. Require center agreement and at least 99% Building, 80% Road or 97% Water. No Car, Tree or background substitution for Grass. Road definitions may include non-carriageway surfaces. Refinement left 278 candidates.
- **Freeze.** Visually inspected contact sheets before scoring. Reject more than 1% near-black context, maximum channel deviation below two, target overlap, identical chip hashes or 64-bit DCT pHash distance ≤6 on center or context against prior retained examples and the V3 Dutch manifest. OAM retained 196/345 and UAVPal 274/278. The lock records exact counts, exclusions and local manifest digests. Seed 20261214. All candidates are diagnostic only.
- **Inference.** The registry uses Pillow bilinear RGB resize to 224, division by 255, ImageNet mean and standard deviation and float32 NCHW, matching the training evaluation transform. The network resize adds no geographic detail. CPU ONNX Runtime 1.32.0 gave the same top class individually and in batches up to 16 for 470/470, maximum absolute logit difference below .000012. See [existing browser and PyTorch parity](MODEL_V3.md). No new browser model was deployed.

## Reproduce locally

Use an authorized copy of the original model archive and a permitted noncommercial research setting. Commands run at repository root with Python 3.14.3 on Apple M4. No training or paid services. The optional geo dependencies stay out of normal CI. The release URLs and bytes may change. A digest or label mismatch stops the study.

```sh
set -e
for v in v2 v3; do
  (cd ".local-models/$v" && shasum -a 256 -c SHA256SUMS)
  for file in ".local-models/$v/records/"*; do
    cmp "$file" "docs/evaluation/model-$v/${file##*/}"
  done
done
python3 -m venv dist/india-env
P=dist/india-env/bin/python
"$P" -m pip install -r training/india/requirements.txt
"$P" -m training.india.bhopal
"$P" -m training.india.prepare
"$P" -m training.india.freeze
"$P" -m training.india.fields
# Existing project environment with app dependencies, SciPy 1.18.1 and ORT 1.32.0
.venv/bin/python -m training.india.score
.venv/bin/python -m training.india.diagnostics
"$P" -m training.india.plots
git diff --exit-code -- docs/evaluation/india
```

Local manifests, exclusions, contact sheets, raw images, logits and the UAVPal gallery stay under ignored `dist/india/`. Each locked row records parent, key, geographic group, diagnostic partition, EPSG, metric center, native pixel dimensions in metres, class index, map purity or null, relative PNG path, SHA-256, two perceptual hashes and quality checks. For a single verified input use `.venv/bin/python -m training.registry v3 patch.png --orthophoto-gsd-m 0.125`. Never substitute that number for unknown scale.

## Decision and next experiment

**No V4 was trained.** Weakness is clear, but the only publisher-labeled site lacks grass and the visual set has road targets in one geographic group. Separate class-supported training, validation, calibration and independent test geographies are unavailable. All reviewed sites are retired for independent evaluation. No new export, latency comparison or forgetting claim is appropriate.

1. Acquire rights-cleared, same-date Indian UAV orthomosaics and independent masks from new watersheds and cities. Include Maharashtra, coastal and inland surveys, repeated seasons, turbid and specular water, shadowed carriageways, crops and other unsupported cover. Use two blinded reviewers, adjudicate disagreements and record class purity and source quality. Keep flight, mosaic, watershed, neighboring sites and repeat visits together. Pre-register sample size using between-site variability and require multiple independent sites per class in each partition.
2. Start with a separate MobileNetV3-Small 16 m candidate, balanced site/class batches and Dutch replay. On the 16 GB M4 start MPS at batch 16, stream crops, watch swap, progressively unfreeze, checkpoint each epoch and stop on validation macro F1. Compare to frozen V3 on identical targets. Test compression augmentation as an ablation. If pure RGB remains ambiguous, evaluate a separately scoped segmentation or multispectral system with matching inputs and labels.
3. Fit calibration and abstention on untouched calibration geography only. Lock before testing on new Indian and Dutch sites. Report per-site water recall, false water calls, class coverage, calibration, worst-region performance and paired geographic uncertainty. Require pre-agreed acceptable water error and Dutch non-inferiority, then repeat export parity, browser latency, memory and licensing review before promotion.

## Verification record

The cached-source replay reproduced the lock, measured JSON and figures byte for byte. With the declared 0.125 m/px scale, the local V3 wrapper preserved all 470 top classes and accepted 182 OAM and 262 UAVPal inputs. The complete development suite passed 203 Python tests including native C2PA, with nine pending deprecation warnings about affine multiplication in the optional spatial tests. All 106 frontend tests passed. TypeScript checking, Vite production build and real Pyodide parity passed. The Python run included the optional geospatial packages and native C2PA SDK. No imagery downloads are required for tests.
