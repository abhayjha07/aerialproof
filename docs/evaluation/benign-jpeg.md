# Benign JPEG benchmark

Protocol `benign-jpeg.v1` measures review signals and decisions on attributed JPEGs and fixed local edits. It uses the default [Python forensics engine](../../engine/forensics/analyzer.py) and [sample policy](../../engine/policy/evaluator.py) with their existing thresholds. The benchmark supplies only single-image inputs and is separate from the AP-19 dashboard and external holdout. [Benchmark command](../../scripts/benchmark_benign_jpeg.py) · [Offline tests](../../tests/test_benign_jpeg_benchmark.py)

The same protocol was run on four separately sourced USGS aerial JPEGs. [Independent benign JPEG evaluation](independent-benign-jpeg.md)

## Reproduce

From the repository root with the Python development environment installed:

```sh
.venv/bin/python -m scripts.benchmark_benign_jpeg --out /tmp/aerialproof-benign-jpeg.json
.venv/bin/python -m pytest -q tests/test_benign_jpeg_benchmark.py tests/test_forensics.py tests/test_policy.py
.venv/bin/python -B -m scripts.check_release_artifacts
```

The JSON records the original and derived SHA-256 values, source and attribution, EXIF availability, exact transforms, forensic and policy settings, counts and paired results. The default run uses the 11 normalized aerial JPEGs in the repo's [attribution table](../../assets/demo_uav/ATTRIBUTION.md) and excludes the three non-aerial OOD fixtures. Keep extra source data and reports out of Git, for example under ignored `dist/evaluation/`.

To add JPEGs you have permission to evaluate, pass `--manifest dist/evaluation/photos.json`. Paths are relative to the manifest directory. The command checks each file's SHA-256 and rejects exact duplicate inputs across both cohorts. A manifest entry looks like this. Fill in the actual digest, credits and permission before running.

```json
{
  "schema_version": 1,
  "photos": [
    {
      "path": "my-photo.jpg",
      "sha256": "<lowercase SHA-256 of the file>",
      "source": "Publication URL or capture record",
      "attribution": "Photographer or rights holder",
      "permission": "License or permission to evaluate",
      "source_category": "documented_camera_original",
      "origin_evidence": "Capture/export record supporting original-camera status"
    }
  ]
}
```

Use `published_jpeg` for a published or normalized copy. The origin category records the supplied evidence. EXIF is reported separately as present when readable tags exist, absent when there are no readable tags, or unreadable on a parsing error. The report records availability without exporting tag contents.

## Fixed transformations and counting rules

- **Untouched** uses the exact input bytes. **Recompression** decodes the source to RGB and exports once at Pillow qualities 60, 80 and 95, with 4:2:0 subsampling, optimization off and progressive encoding off. The encoder keeps stored orientation and carries EXIF, XMP, JPEG comments and RGB ICC data when exposed by Pillow. EXIF declarations are carried unchanged and can become stale when the image is resized.
- **Half-size resize + Q95 export** floors both dimensions to half size, with a one-pixel minimum, using Lanczos. It exports once at Q95 with the same encoder settings. **Half-size resize + Q80 recompression** uses the same resize and a Q80 export. Their matching unresized comparisons are the Q95 and Q80 rows. All transformations were generated locally with Pillow.
- **Header metadata removal** strips pre-scan APP1 (EXIF/XMP), APP13 and COM segments. It preserves the compressed scans, other segments, and any bytes after the JPEG ending. This is a scoped header edit. A source with none of those segments yields identical bytes.
- **Trailing data** counts the parser's `JPEG_TRAILING_BYTES` flag on files with an identified JPEG end marker. **Other forensic review** counts any other WARNING or CRITICAL forensic flag that ran. Per-layer coverage in the JSON identifies skipped analyses. **Policy escalation** counts either `MANUAL_REVIEW_REQUIRED` or `INSUFFICIENT_EVIDENCE`. The JSON preserves the decision, emitted gates and their reasons. Expected digest changes are recorded separately from forensic and policy outcomes.
- **SRM hints** count files with either reported SRM flag when spatial analysis ran, regardless of severity. A file with both flags counts once. Policy 1.1.0 records these flags as INFO and excludes SRM from review decisions, axis penalties and forensic triage scores. The raw metrics, overlays, and ratio thresholds of 6 and 15 and absolute excess kurtosis threshold of 12 are unchanged. [Spatial checks](../../engine/forensics/spatial.py) · [Policy regression tests](../../tests/test_policy.py)
- Reference-index near-duplication, telemetry and flight checks, dataset shift, OOD, label and contributor checks, model audit, bundle, DAG and custody are unavailable in this scope. The C2PA test is a marker check. Leave `AERIALPROOF_C2PA_CA` unset. Every variant is paired to its own untouched control by source SHA-256. An unavailable result on either side stays unavailable in the paired comparison.

## Before and after default policy 1.1.0

This diagnostic cohort motivated the policy change. Both runs used macOS 27.2.1 arm64, Python 3.14.3, Pillow 13.0.0 with libjpeg-turbo 3.2.0, and OpenCV 5.1.0.95. Every original and variant had the same file digest across runs. To reproduce the baseline, run the same command from checkout `8db240b` and count rows whose `forensic_flags` contain either SRM code. The current JSON reports that count directly under `checks.srm_hint`.

| Published JPEG transformation | SRM hints before → after | Trailing-data flags before → after | Policy escalations before → after |
| --- | ---: | ---: | ---: |
| Untouched | 0/11 → 0/11 | 0/11 → 0/11 | 0/11 → 0/11 |
| Half-size resize + Q95 export | 2/11 → 2/11 | 0/11 → 0/11 | 2/11 → 0/11 |
| Recompress Q60 | 5/11 → 5/11 | 0/11 → 0/11 | 5/11 → 0/11 |
| Recompress Q80 | 0/11 → 0/11 | 0/11 → 0/11 | 0/11 → 0/11 |
| Recompress Q95 | 0/11 → 0/11 | 0/11 → 0/11 | 0/11 → 0/11 |
| Remove header metadata | 0/11 → 0/11 | 0/11 → 0/11 | 0/11 → 0/11 |
| Half-size resize + Q80 recompression | 2/11 → 2/11 | 0/11 → 0/11 | 2/11 → 0/11 |
| All 66 derived variants | 9/66 → 9/66 | 0/66 → 0/66 | 9/66 → 0/66 |

All nine baseline escalations were manual reviews caused solely by `RG_SRM_NOISE_RESIDUAL`, across six of the 11 sources. Each was introduced by an edit relative to its untouched control. Under 1.1.0 no edit introduced or removed an escalation. For example, Q60 recompression of `flood_01_nc_107.jpg` still measured 6.66 and the half-size Q80 edit of `water_02_palm_coast.jpg` still measured 15.19. Both now appear as advisory hints.

The baseline policy digest was `ad5b28c096132051aa369fcce3f960d5e1d91d789a48b4ff1d9f4ecd98a740d8` and the rerun matched the previous report SHA-256 `89fe1924fa864c273f1a67ae6059694737d8dcea96df08bfa8297f60b7966b34`. Policy 1.1.0 has digest `b6977315097c1344a2978d23aa49a5728e77a8ba9777c3c7de4025dbbb6a9922` and produced report SHA-256 `dce188cdb76aca39b85e5f89b8adb37b4e7979a64433fcabed61cc1acccc16fb`.

All 11 source JPEGs lacked EXIF, and the metadata-removal operation preserved identical bytes on every source. It supplies no evidence on the effect of removing metadata from EXIF-bearing images. No independently documented camera originals entered this run. Scene and flight independence are unestablished, and repeated variants share the source JPEG. Intervals are **Unavailable**. These descriptive rates apply to the tested files and settings.

## Signed reports and fixture comparison

New mission bundles record SRM advisory codes separately in the signed [ForensicAudit](../../engine/provenance/models.py). Its forensic verdict excludes SRM, and its `ela_score` now records the weighted ELA component. The legacy `prnu_consistent` field records a comparison with the SRM noise-ratio threshold. It provides no sensor identity evidence and has no effect on the decision. The signed FinalReport records the policy version and digest. Detailed sample policy decisions remain in the mission snapshot. The bundle verifier checks the original signed payloads for previous bundles, without rescoring them under the new default. [Signed report generation](../../engine/attacks/pipeline.py) · [Release consistency test](../../tests/test_release_artifacts.py)

The [splice scorer](../../engine/attacks/benchmark.py) now credits only `RG_ELA_SPLICE_RESIDUAL`. In the single-seed synthetic benchmark (42), the splice detector and policy each flagged 1/1 positive and 0/11 negatives before and after. In the three-seed curated benchmark (42, 43, 44), the splice detector flagged 3/3 positives and 0/33 negatives both times. Policy escalation stayed at 3/3 positives and 33/33 negatives because other gates could still fire. The remaining scenario counts, clean escalation totals and deterministic integrity checks were unchanged in both fixture reports. [Shipped multi-seed report](../../web/public/demo/evaluation_report.json)

```sh
.venv/bin/python -m api.export_static_snapshot --output /tmp/aerialproof-srm-demo
.venv/bin/python -m cli.aerialproof evaluate --fixture curated --out /tmp/aerialproof-srm-fixture.json
```

An image with only an SRM hint now needs a reviewer to open the advisory or overlay without a policy prompt. These runs cannot establish how often that happens with genuinely altered images. Independent manipulation-detection performance and threshold calibration remain open.
