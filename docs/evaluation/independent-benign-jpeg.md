# Independent benign JPEG evaluation

On four separately sourced aerial JPEGs from four documented flight or scene groups, default policy 1.1.0 escalated **0/4 untouched inputs** and **1/24 benign variants**. The one escalation was an ELA flag after Q80 recompression. All 28 evaluations produced an SRM advisory, and none flagged JPEG trailing data. These are descriptive results for the selected files and edits.

## Cohort and screening

The USGS media records mark all four files public domain. The files are classified as published JPEGs. Two contain readable EXIF, and none has a documented camera-to-file history. The manifest records attribution and SHA-256 per file. The lock records exact asset URLs, group assignments and evidence, candidate exclusions, and configuration digests. Both were frozen before the first benchmark run. [Input manifest](independent-benign-jpeg.v1.manifest.json) · [Cohort lock](independent-benign-jpeg.v1.lock.json)

- **Kīlauea summit, 5184×3456, EXIF present.** N. Deligne, USGS Hawaiian Volcano Observatory. The archive documents the morning helicopter overflight on November 16, 2021. [USGS source](https://www.usgs.gov/media/images/aerial-view-eastern-half-kilauea-summit-caldera)
- **Knik River bridge, 2253×1500, EXIF absent.** USGS Alaska Science Center. Grouped by bridge scene because the capture date and flight ID are unreported. [USGS source](https://www.usgs.gov/media/images/knik-river-bridge-aerial-view)
- **Morro Bay, 4032×3024, EXIF present.** Laura White, USGS Western Ecological Research Center. Grouped by scene and survey because the specific flight is unreported. [USGS source](https://www.usgs.gov/media/images/morro-bay-air)
- **Mount St. Helens crater, 593×600, EXIF absent.** USGS EROS History Project, frame E-575-99BN. Grouped by the post-eruption crater scene. The published filename indicates a resize and the flight ID is unreported. [USGS source](https://www.usgs.gov/media/images/1980-mount-st-helens-wa-post-eruption-crater-aircraft-e-575-99bn)

SHA-256 and the existing EXIF-oriented pHash screen found no matches among the four inputs or against 22 reference JPEGs. The reference set comprised 14 demo images, the landing photo, the tracked adaptive contact sheet, and six reproduced adaptive examples. The minimum pairwise pHash distance within the cohort was 24. The minimum against the reference set was 22, above the existing review cutoff of 6. No shared parent was identified from the available records. This screen can miss crops, substantial re-exports and undocumented parentage. Three groups rely on scene or survey metadata, so the four groups do not establish four independently sampled flights. [Fingerprint implementation](../../cli/evaluation_manifest.py)

Other candidates were excluded for repeated scenes (2018 Kīlauea and circa-1982 Mount St. Helens), unresolved survey overlap (Channel Islands), a multi-picture MPO download (lower Colorado River), the 20 MB acquisition limit (Kennicott Glacier), an unverified original download link (Izembek Lagoon), or a multi-frame mosaic product (NOAA Hurricane Ian). [Frozen exclusions](independent-benign-jpeg.v1.lock.json)

## Flagged / checked

The four numbers on each line are **JPEG trailing data, ELA review flag, SRM advisory, policy escalation**, in that order. ELA counts a warning or critical `ELA_SPLICE_ANOMALY` when spatial analysis ran. SRM counts either advisory, once per file. Escalation counts either manual review or insufficient evidence. Counts below filter the raw report to the four `local_manifest` inputs because its category aggregate also includes the repository's published JPEGs.

- **Untouched** · 0/4, 0/4, 4/4, 0/4
- **Half-size resize + Q95 export** · 0/4, 0/4, 4/4, 0/4
- **Recompress Q60** · 0/4, 0/4, 4/4, 0/4
- **Recompress Q80** · 0/4, 1/4, 4/4, 1/4
- **Recompress Q95** · 0/4, 0/4, 4/4, 0/4
- **Remove header metadata** · 0/4, 0/4, 4/4, 0/4
- **Half-size resize + Q80 recompression** · 0/4, 0/4, 4/4, 0/4

**Published JPEGs** account for all four controls and 24 variants. The variant totals were 0/24, 1/24 (4.2%), 24/24 and 1/24 (4.2%). **Documented camera originals** contribute zero inputs and all rates are unavailable. All four listed checks ran on every evaluated file. Mission and reference-index checks, signed evidence checks, and C2PA trust validation are unavailable in this single-image run. Expected changes to file digests are outside the review counts.

### Paired outcomes by input

Each set of six edits is paired with its own untouched file by input SHA-256. The SRM advisory stayed present and the trailing-data check stayed clear in every pair.

- **Kīlauea** · ELA and escalation stayed clear for all six edits. Four exports added the SRM kurtosis advisory alongside the existing noise-variance advisory. Header stripping removed readable EXIF and kept the same review outcome.
- **Knik River bridge** · ELA and escalation stayed clear for all six edits. Both SRM advisories stayed present. Header stripping returned identical bytes.
- **Morro Bay** · Q80 recompression introduced an ELA warning and manual review. The sole policy trigger was `RG_ELA_SPLICE_RESIDUAL` at the max/median threshold of 4.00 (reported to two decimals). The other five edits kept ELA and escalation clear, including the half-size Q80 edit. Both SRM advisories stayed present. Header stripping removed readable EXIF with no review change.
- **Mount St. Helens** · ELA and escalation stayed clear for all six edits. Both SRM advisories stayed present. Header stripping returned identical bytes.

### Morro Bay ELA follow-up

The investigation used the frozen manifest and policy on `628ee12`. The encoder generated the same Q80 bytes as the first run, with SHA-256 `ee064985326480307f5e8e0a9a1d9fde9ece79ced6a9840ef71fd135e5092742`. ELA decodes each input, recompresses it at Q90, and divides the largest cell maximum error by the median of the 8×8 grid's cell maxima. The ratio describes how concentrated the error is. [Measurement](../../engine/forensics/spatial.py) · [Policy rule](../../engine/policy/evaluator.py)

- **Untouched** · ELA ratio `1.4042552906552723` (maximum `22.0`, median cell maximum `15.666666984558105`). No ELA warning, policy trigger, or review reason. Decision `VERIFIED_FOR_REVIEW`.
- **Q80** · ELA ratio exactly `4.0` (maximum `14.0`, median cell maximum `3.5`). `ELA_SPLICE_ANOMALY` at WARNING fired at the inclusive cutoff. The only policy trigger was `RG_ELA_SPLICE_RESIDUAL`, with reason `ELA block max/median=4.00 >= threshold 4.00`. Decision `MANUAL_REVIEW_REQUIRED`. No hard gate fired.

The Q80 edit lowered the median cell maximum more than the largest error, so the ratio rose even as the largest and mean errors fell. The threshold comparison used the full value. This was a benign example of the documented review rule firing, with no measurement or policy implementation defect found. The UI now calls the filmstrip signal **ELA review** and explains in the findings that ordinary re-encoding can trigger it. The technical details retain the original finding code, score and policy reason. [Reviewer wording](../../web/src/components/ImageFindings.tsx) · [Filmstrip](../../web/src/components/EvidenceFilmstrip.tsx)

The existing synthetic splice (seed 42) scored `15.499999061226873`. The existing curated splice (seeds 42, 43 and 44) scored `4.124999877065424`, `4.249999754130847` and exactly `4.0`. All triggered ELA review. In the curated run, batch shift also escalated all frames. The benign Q80 edit and the curated seed 44 splice have the same ratio. A higher threshold or an exclusive cutoff would remove ELA credit for that splice along with the benign warning. Overall escalation would still be driven by dataset shift in that fixture. These local examples cannot support a threshold change or an accuracy estimate. The trade-off is keeping review sensitivity for the seeded splice while accepting that benign re-encoding can prompt the same review.

Before → after, the ELA flags and overall escalations were identical:

- **Independent benign cohort** · ELA and policy each stayed at **0/4 → 0/4** controls and **1/24 → 1/24** variants. The Q80 group accounted for **1/4 → 1/4** for each measure.
- **Repository benign diagnostic cohort** · ELA and policy each stayed at **0/11 → 0/11** controls and **0/66 → 0/66** variants.
- **Synthetic splice, seed 42** · ELA and policy each stayed at **1/1 → 1/1** injected and **0/11 → 0/11** other frames.
- **Curated splice, seeds 42–44** · ELA stayed at **3/3 → 3/3** injected and **0/33 → 0/33** other frames. Policy stayed at **3/3 → 3/3** injected and **33/33 → 33/33** other frames.

The before/after benign report and per-frame splice measurements matched exactly. SRM advisories and deterministic integrity rules were unchanged. Use the [benchmark command below](#reproduce) for the full benign cohort. For unrounded measurements, pass the `morro-bay.jpg` bytes through `scripts.benchmark_benign_jpeg.variants`, pass `untouched` and `recompress_q80` through `ForensicsEngine.analyze_image(..., register_hash=False)`, and read `spatial_tampering.ela.ela_block_max_to_median_ratio`. Evaluate each report with `PolicyEngine.evaluate_sample` and no mission context. To reproduce the splice comparison, use `MissionRunner.run_mission(enabled_attacks=("splice",), seed=42)` for synthetic inputs and repeat for seeds 42–44 with `real_images_dir=Path("assets/demo_uav")` for curated inputs. Read the same ratio and join against `policy_report.sample_maps` by sample ID.

#### Why all curated comparison frames entered review

In each of the three curated splice runs, the maximum Population Stability Index was `0.2745315169696105` against the `0.25` dataset-audit threshold. The MMD permutation p-value was `1.0`. The policy applied the same `RG_DATASET_SHIFT` result to every frame. It was the sole gate on all 33 comparison frames. The three injected frames also triggered `RG_ELA_SPLICE_RESIDUAL`. Review can independently come from JPEG quantization, near-duplicates, borderline OOD, metadata and vertical-speed findings, label or contributor signals, or image-quality checks such as blur, clipping and low entropy. Model checks can also apply across a mission. Any hard gate keeps the decision at `INSUFFICIENT_EVIDENCE`. [Shift calculation](../../engine/dataset/ood_shift.py) · [Default gates](../../engine/policy/default_policy.yaml) · [Decision precedence](../../engine/policy/evaluator.py)

The signed `FinalReport` records the policy version and digest and a mission-level verdict based on configured scenarios. Per-frame gate attribution comes from the subsequently computed policy report in the API and exported snapshot. The UI uses those recorded gates, shows the shared shift once in Mission Triage, and labels frames with just that gate **Batch review**. Missing or inconsistent attribution on a review decision is marked unknown. The benchmark still counts batch shift once per seed and uses only the ELA gate for splice detector credit. Its policy-escalation counts include shared gates. [Signed export and policy evaluation](../../engine/attacks/pipeline.py) · [Benchmark scorer](../../engine/attacks/benchmark.py) · [Multi-seed aggregation](../../engine/attacks/evaluation.py)

### Comparison with the diagnostic cohort

The same run reproduced the earlier cohort's post-policy-change counts. Its 11 untouched controls had zero flags across all four measures. Among 66 derived variants there were **0/66 trailing-data flags, 0/66 ELA review flags, 9/66 SRM advisories and 0/66 escalations**. The separate USGS cohort had SRM advisories on all four controls, and one Q80 edit introduced an ELA escalation. Header removal changed bytes on two USGS inputs, compared with none of the 11 diagnostic inputs. The earlier **9/66** historical escalations were under the prior, SRM-gating policy. [Diagnostic benchmark and prior policy](benign-jpeg.md)

The cohorts differ in scene, image dimensions and publishing history. The counts do not isolate the effect of any one of those differences. Variants from the same input are correlated, and the small convenience cohort has no defensible sampling frame. Intervals are unavailable. The findings apply to these published files and local edits. They do not estimate population false-positive rates, camera-original behavior, or manipulation-detection accuracy.

## Reproduce

From the repository root with the [Python development environment](../../README.md) installed, acquire the pinned publisher assets. The images and raw output live under ignored `dist/`. The benchmark rejects changed or duplicate inputs.

```sh
eval_dir=dist/evaluation/independent-benign-jpeg-v1
mkdir -p "$eval_dir/images"
cp docs/evaluation/independent-benign-jpeg.v1.manifest.json "$eval_dir/manifest.json"
jq -r '.files[] | [.path, .download_url] | @tsv' docs/evaluation/independent-benign-jpeg.v1.lock.json |
while IFS="$(printf '\t')" read -r path url; do
  curl -fsSL --max-time 40 --max-filesize 20000000 "$url" -o "$eval_dir/$path" || exit 1
done
```

With networking disabled after acquisition, run:

```sh
env -u AERIALPROOF_C2PA_CA .venv/bin/python -m scripts.benchmark_benign_jpeg \
  --manifest "$eval_dir/manifest.json" --out "$eval_dir/report.json"
```

Manifest SHA-256 is `a1e60afbf055756c32c33086fe7910068020b69bd4b4803eeb3ec0faa91b6866`. Policy SHA-256 is `b6977315097c1344a2978d23aa49a5728e77a8ba9777c3c7de4025dbbb6a9922`. Before execution, the manifest, each photo, benchmark source, default forensic settings, policy and encoder/transform settings were checked against the frozen digests. The [lock](independent-benign-jpeg.v1.lock.json) records the SHA-256 of the RFC 8785 canonical forensic settings and of the object with keys `transforms` and `encode_settings`. The settings match the [existing seven transformations](benign-jpeg.md#fixed-transformations-and-counting-rules).

The raw combined report SHA-256 was `15e93fc93a71bb21e5a7124d5ea5069e2753335fb9b13fed0ce1af2fd7794eaf` on macOS 27.2.1 arm64, Python 3.14.3, Pillow 13.0.0, libjpeg-turbo 3.2.0, NumPy 2.5.5, SciPy 1.18.1 and OpenCV 5.1.0.95. It contains 105 rows across both cohorts. Join each row's `source_sha256` to the corresponding `sources` record to separate cohorts and pair variants. The raw JSON includes the runtime and exact file digests. Compare outcomes with the recorded encoder version because the single ELA escalation is near its threshold.

```sh
.venv/bin/python -m pytest -q tests/test_benign_jpeg_benchmark.py \
  tests/test_adaptive_jpeg_benchmark.py tests/test_evaluation_manifest.py \
  tests/test_forensics.py tests/test_policy.py tests/test_release_artifacts.py
.venv/bin/python -B -m scripts.check_release_artifacts
```

All 34 targeted tests passed. Release consistency verified the demo mission and matched the shipped Pyodide archive's digest and 55 engine files.
