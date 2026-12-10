# Benign JPEG benchmark

Protocol `benign-jpeg.v1` measures review signals and decisions on attributed JPEGs and fixed local edits. It uses the default [Python forensics engine](../../engine/forensics/analyzer.py) and [sample policy](../../engine/policy/evaluator.py) with their existing thresholds. The benchmark supplies only single-image inputs and is separate from the AP-19 dashboard and external holdout. [Benchmark command](../../scripts/benchmark_benign_jpeg.py) · [Offline tests](../../tests/test_benign_jpeg_benchmark.py)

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
- Reference-index near-duplication, telemetry and flight checks, dataset shift, OOD, label and contributor checks, model audit, bundle, DAG and custody are unavailable in this scope. The C2PA test is a marker check. Leave `AERIALPROOF_C2PA_CA` unset. Every variant is paired to its own untouched control by source SHA-256. An unavailable result on either side stays unavailable in the paired comparison.

## Observed results

Ran on macOS 27.2.1 arm64 with Python 3.14.3, Pillow 13.0.0 with libjpeg-turbo 3.2.0, and OpenCV 5.1.0.95. Policy digest `ad5b28c096132051aa369fcce3f960d5e1d91d789a48b4ff1d9f4ecd98a740d8`. Two local runs produced identical JSON with SHA-256 `89fe1924fa864c273f1a67ae6059694737d8dcea96df08bfa8297f60b7966b34`.

| Source category | Transformation | Trailing flag / checked | Other review flags / checked | Policy escalations / checked | Paired policy introduced / removed |
| --- | --- | ---: | ---: | ---: | ---: |
| Published JPEG | Untouched | 0/11 | 0/11 | 0/11 | Control |
| Published JPEG | Half-size resize + Q95 export | 0/11 | 2/11 | 2/11 | 2 / 0 |
| Published JPEG | Recompress Q60 | 0/11 | 5/11 | 5/11 | 5 / 0 |
| Published JPEG | Recompress Q80 | 0/11 | 0/11 | 0/11 | 0 / 0 |
| Published JPEG | Recompress Q95 | 0/11 | 0/11 | 0/11 | 0 / 0 |
| Published JPEG | Remove header metadata | 0/11 | 0/11 | 0/11 | 0 / 0 |
| Published JPEG | Half-size resize + Q80 recompression | 0/11 | 2/11 | 2/11 | 2 / 0 |
| Documented camera original | No inputs | Unavailable | Unavailable | Unavailable | Unavailable |

There were **11 input JPEGs and 66 derived variants**. Trailing data triggered on **0/77** checked files. The nine review decisions were all manual reviews and all introduced `SRM_NOISE_INCONSISTENCY` and its policy gate `RG_SRM_NOISE_RESIDUAL`. They occurred across six source JPEGs. For example, recompressing `flood_01_nc_107.jpg` at Q60 gave a noise ratio of 6.66 against the unchanged 6.00 threshold. The half-size Q80 edit of `water_02_palm_coast.jpg` reached 15.19, a CRITICAL forensic flag that still produced a manual-review policy decision.

All 11 source JPEGs lacked EXIF, and the metadata-removal operation preserved identical bytes on every source. It supplies no evidence on the effect of removing metadata from EXIF-bearing images. No independently documented camera originals entered this run. Scene and flight independence are unestablished, and repeated variants share the source JPEG. Intervals are **Unavailable**. These descriptive rates apply to the tested files and settings.
