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
