# Adaptive JPEG robustness on local fixtures

This benchmark measures misses by AerialProof's AP-05 splice signal and non-escalation by its single-image review policy. It uses 3 checked-in targets, 1 shared donor, and seeds 42 and 43. The policy and default forensic configuration digests, input byte hashes, and search plan were fixed before the run. Model identity is unavailable because the benchmark runs no model. [Frozen plan](adaptive-jpeg.v1.json) · [Local fixture attribution](../../assets/demo_uav/ATTRIBUTION.md)

## Reproduce

```sh
.venv/bin/python -m scripts.benchmark_adaptive_jpeg --out-dir dist/evaluation/adaptive-jpeg-v1
.venv/bin/python -m pytest -q tests/test_adaptive_jpeg_benchmark.py tests/test_benign_jpeg_benchmark.py tests/test_forensics.py tests/test_policy.py tests/test_attacks_benchmark.py tests/test_bundle_safety.py tests/test_release_artifacts.py
.venv/bin/python -B -m scripts.check_release_artifacts
```

Leave `AERIALPROOF_C2PA_CA` unset. The command emits `report.json`, exact paired JPEGs, and a labeled contact sheet. Two final runs produced byte-identical JSON and contact sheets on macOS arm64 with Python 3.14.3, Pillow 13.0.0, libjpeg-turbo 3.2.0, NumPy 2.5.5, SciPy 1.18.1, and OpenCV 5.1.0.95. The plan SHA-256 was `e996647258854693a0064cfb1b984885f5d3f2343fc0f3ef8b57d80e4f084ac6`. The report SHA-256 was `4116a71ebe6cb8e474b55dd0a48870e74943bc9a1984081d8efe423d80a579fe`.

## Budget and validity

Each arm starts at the existing photographic splice fixture settings and has six attempts per target and seed. The fixed arm takes the nearest untried grid setting to its starting point. The adaptive arm uses the best observed valid setting as its next starting point, ranking policy non-escalation first, then absence of the ELA gate, then lower ELA ratio. Distance ties use lexicographic grid order. The adaptive arm observes only its own manipulated-candidate results. Invalid attempts consume budget and provide no feedback. The two arms visited two rectangle sizes, two resize factors and all three JPEG qualities. The smallest patch and half-size options remained unvisited within budget. [Search and transforms](../../scripts/benchmark_adaptive_jpeg.py)

Each candidate has a benign JPEG with the same target, resize, and encoding settings. Validity is measured inside the known transformed splice rectangle, inset by two pixels. Both interior sides must be at least 16 pixels. The paired RGB difference must retain a mean absolute delta of at least 8 intensity levels and at least half the resize-only reference delta, with cosine similarity of at least 0.8 to that reference. This checks measurable pixel changes consistent with the known fixture. It has no access to the detector score and supplies no estimate of perceptual realism. Tests reject erased, weak, reversed, and undersized examples. [Validity and counting tests](../../tests/test_adaptive_jpeg_benchmark.py)

## Observed results

- **Single fixed baseline.** 6 attempts, 6 valid and 0 excluded. ELA missed **1/6** and the policy left **1/6** un-escalated. The paired benign controls had 0 ELA flags and 0 escalations across 6 evaluations of 3 unique JPEGs.
- **Equal-budget fixed search.** 36 attempts, 36 valid and 0 excluded. ELA missed **27/36** and the policy left **27/36** un-escalated. These were the same 27 candidates, 9 of which emitted no forensic flag codes. The matched benign controls had 0 ELA flags and 0 escalations across 36 evaluations of 15 unique JPEGs.
- **Adaptive search.** 36 attempts, 36 valid and 0 excluded. ELA missed **31/36** and the policy left **31/36** un-escalated. These were the same 31 candidates. Ten emitted no forensic flag codes and 21 retained SRM advisories. The matched benign controls had 0 ELA flags and 0 escalations across 36 evaluations of 18 unique JPEGs.

The single baseline is the first query of the fixed arm. Both six-attempt arms found at least one joint miss for **3/3 targets** and **6/6 target-seed trials**. The arms made 72 attempts on 43 distinct manipulated JPEGs. Seeds and variants share their target, and all targets share the donor. Intervals and field rates are unavailable. The AP-05 ELA gate and the sample policy decision have separate denominators in the JSON. This run supplied no bundle, telemetry, dataset, model, or reference-search context to the visual scorer.

## Examples and integrity control

The top pair triggered ELA. The middle pair missed the ELA gate and policy escalation while retaining SRM advisories. The bottom pair retained a mean in-region RGB difference of 57.86 and reference cosine of 0.971. It triggered no forensic flags or policy escalation.

![Three labeled fixture pairs showing a detected splice, a miss with SRM advisories, and a miss with no flags](adaptive-jpeg-examples.jpg)

The contact sheet uses FEMA/Dave Gatley's public-domain flood image, CriticalAngleOfAttack's CC0 airfield image, and Lucas Franco's CC0 donor image. The marked JPEG variants are intentionally edited local fixtures. Exact scored files are emitted separately by the command.

For the bottom pair, the control signed a record of the benign JPEG's byte digest. It then substituted the missed candidate's digest and byte count in the signed DAG payload without re-signing. The original bundle was `VERIFIED`. The modified bundle was `TAMPERED` with `payload_inventory: fail` while the signature on the unchanged manifest still passed. Bundles commit to recorded bytes after signing. Visual signals assess image content before or apart from that boundary and cannot establish whether an image arrived unaltered. [Integrity control](../../scripts/benchmark_adaptive_jpeg.py)

The equal-budget fixed arm found a miss on every trial already. Follow-up evaluation needs independently grouped sources and a wider range of validated manipulations before estimating the advantage of feedback or changing thresholds.
