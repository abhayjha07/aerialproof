# AP-19 NAIP classifier holdout

On December 11, 2026, the pinned demo ONNX model classified **6 of 11 crops correctly (54.5%)**. The crops came from **11 geographically distinct USDA NAIP scenes and quarter-quadrangle parent tiles**, one crop per scene. The cohort consists of manually selected, single-subject orthophoto crops. Flight IDs, independently sampled flight counts, uncertainty intervals, and population-level accuracy remain unavailable. These results are separate from the shipped local fixture benchmark.

## Cohort and approval

USDA's Farm Production and Conservation Business Center, Geospatial Enterprise Operations, publishes the National Agriculture Imagery Program orthophotos and identifies USDA-acquired aerial photography and orthophotography as public domain. The selected 2024–2025 catalog records are from the USDA ImageServer. Each 640×480 RGB JPEG export was locked to one catalog raster. These are exports from orthorectified imagery. [Dataset metadata](https://catalog.data.gov/dataset/national-agriculture-imagery-program-naip-imagery) · [USDA reuse terms](https://www.fpacbc.usda.gov/geospatial-services/customer-services) · [Acquisition service](https://apps.geo.fpac.usda.gov/geo-imagery/rest/services/naip/conus_naip/ImageServer)

The [acquisition record](naip-ap19.v1.sources.json) records 15 candidate sites, catalog queries and export URLs for the 13 retrieved contexts, catalog dates, JPEG hashes, crop boxes, and exclusions. Scene groups were assigned by geographic site and checked against the named NAIP tile and date before preparing the crops. The accepted tiles have 11 distinct catalog dates. Flight identifiers were unavailable. The National Mall is a DC scene whose parent raster is cataloged under Virginia. One reviewer visually assigned the class from each crop and its wider context before model scoring. The labels describe what is visible in the imagery.

- **Building-non-flooded** covers dry arena roofs with visible edges. **Road-non-flooded** covers marked paved traffic lanes with no visible inundation.
- **Grass** covers mowed lawn or field turf. **Water** covers open water in natural lakes.
- Four sites were excluded before preflight. Seattle's Climate Pledge Arena and the Maryland Beltway query returned no visible catalog raster with a quarter-quadrangle ID. Minneapolis's Target Center crop was ambiguous because of its vegetated roof. Lake Mead was excluded under the natural-lake criterion.

The SHA-256 and 64-bit pHash screen used a Hamming distance of at most 6. Before preparing crops, it flagged zero matches across 78 pairs of retrieved contexts and 182 pairs comparing contexts against all 14 shipped demo JPEGs. The minimum distances were 24 and 20, respectively. The approved CLI preflight then found zero matches across 55 pairs of prepared crops and 121 pairs comparing those crops against the 11 verified development parents. The catalog and demo credits showed no known shared source or scene. SHA-256 and pHash can miss changed viewpoints, cropped copies, and some re-encodings. The development inventory provides no complete set of capture-flight identifiers. [Original demo credits](../../assets/demo_uav/ATTRIBUTION.md) · [Overlap code](../../cli/evaluation_manifest.py)

The [holdout manifest](naip-ap19.v1.manifest.json) and [frozen configuration](naip-ap19.v1.frozen.json) were fixed before model scoring. The manifest SHA-256 is `cd2bafc1e575471dbb274317b85e156b521b108a870f7f7fb2c2998c829ddaa2`. The acquisition record SHA-256 is `da67573d09edb711c409a771eb2f640a77bfdc80fdc01559c5fc2b9ea6fc04c2`. The CLI preflight returned approval SHA-256 `f0f9479ac974e4c1ac79909826fc47a896864171f89db1bd7a7b41fe32548efd` with `metrics: null`. The approval binds the scored image digests via the manifest and also binds the frozen model, development inventory, tensor preprocessing and policy. The acquisition record is recorded separately.

The signed development inventory covers 11 JPEG parents and 120 fit views, 30 per class. It contains zero calibration sources or views. The seed-42 replay consumed only those development inputs and reproduced the exact model identified by the signed registration. The holdout CLI used that existing model with fixed 64×64 RGB, NCHW float32, 1/255 normalization and CPU argmax. It kept external inputs out of model fitting, calibration and threshold selection. The frozen policy digest was verified during preflight. Policy escalation did not enter the score. [Development inventory and replay history](AP-19.md#pinned-model-and-development-inventory) · [Holdout scorer](../../cli/holdout.py)

## Results

Counts are images, with one image and one distinct scene group per observation. The prediction columns for every row are Building-non-flooded, Grass, Road-non-flooded, and Water, in that order.

- **Building-non-flooded:** 2/2 correct across 2 scenes. Confusion row `[2, 0, 0, 0]`.
- **Grass:** 0/3 correct across 3 scenes. Confusion row `[0, 0, 0, 3]`.
- **Road-non-flooded:** 2/3 correct across 3 scenes. Confusion row `[1, 0, 2, 0]`.
- **Water:** 2/3 correct across 3 scenes. Confusion row `[0, 1, 0, 2]`.

All three grass crops were classified as Water. The Dan Ryan Expressway crop was classified as Building-non-flooded, and the Lake Champlain crop as Grass. This is direct evidence of errors on this cohort. The small convenience sample, manually chosen single-subject crops, and orthophoto view limit generalization to UAV footage, mixed scenes, real floods, or other capture conditions. There is no sampled-flight denominator or validated group sampling design. Intervals, calibration metrics, forensic detector metrics, and policy escalation metrics are unavailable for this run. [Machine-readable confusion matrix, denominators, group outcomes and digests](naip-ap19.v1.result.json)

## Reproduce the run

Use the [README Python setup](../../README.md#optional-python-tools) at this revision. The recorded run used `cb5f872b8cb7ef772691f3afc77c3c8d2bb09128` on macOS 27.2.1 arm64 with Python 3.14.3, ONNX Runtime 1.32.0 (CPU), ONNX 1.23.2, Pillow 13.0.0, OpenCV 5.1.0, NumPy 2.5.5 and scikit-learn 1.9.1. Run these commands from the repository root. Keep every acquired or derived image and the regenerated model under the Git-ignored `dist/evaluation/naip-ap19-v1/`.

**1. Acquire the source contexts.** This is the only step that needs network access. It uses the recorded raster locks and JPEG export settings. The service can replace raster IDs or change its renderer. If a response differs, stop and use a preserved matching context JPEG or review and freeze a new cohort. Never replace a recorded digest to make a rerun pass.

```sh
.venv/bin/python - <<'PY'
import hashlib
import json
import subprocess
from pathlib import Path

root = Path('dist/evaluation/naip-ap19-v1/context')
root.mkdir(parents=True, exist_ok=True)
ledger = json.loads(Path('docs/evaluation/naip-ap19.v1.sources.json').read_bytes())
for site in ledger['subjects']:
    if 'export_url' not in site:
        continue
    path = root / site['context_filename']
    raw = path.read_bytes() if path.exists() else subprocess.check_output([
        'curl', '-fsSL', '--retry', '1', '--max-time', '25', '--max-filesize', '1200000',
        site['export_url'],
    ])
    if hashlib.sha256(raw).hexdigest() != site['context_sha256']:
        raise SystemExit(f'Frozen context digest mismatch: {path}')
    path.write_bytes(raw)
PY
```

**2. Check parent overlaps, prepare the frozen crops, and recreate the pinned model.** Run the rest offline. The preparation uses the same Lanczos normalization to 640×480 and area resize to 64×64 as the mission path. The CLI then applies the frozen tensor configuration. If model replay or crop generation produces a different digest, the checks below abort before inference.

```sh
.venv/bin/python - <<'PY'
import hashlib
import io
import itertools
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
from PIL import Image

from api.demo_release import DEMO_ATTACKS, DEMO_MISSION_NAME, RELEASE_SEED
from cli.evaluation_manifest import PHASH_REVIEW_DISTANCE, _fingerprint, hamming_distance
from cli.holdout import FrozenClassifier
from engine.attacks.pipeline import MissionRunner, _load_rgb_640x480
from engine.model_audit.identity import inspect_onnx_model
from engine.policy.loader import load_policy
from scripts.check_ap19_development import PINNED_MODEL_SHA256, _registration
from scripts.check_release_artifacts import check_demo

root = Path('dist/evaluation/naip-ap19-v1')
docs = Path('docs/evaluation')
sources = Path('assets/demo_uav')
demo = Path('web/public/demo')
ledger = json.loads((docs / 'naip-ap19.v1.sources.json').read_bytes())
manifest = json.loads((docs / 'naip-ap19.v1.manifest.json').read_bytes())
config = FrozenClassifier.model_validate_json((docs / 'naip-ap19.v1.frozen.json').read_bytes())
parents = {
    root / 'context' / site['context_filename']: site['context_sha256']
    for site in ledger['subjects'] if 'context_filename' in site
}
references = sorted(sources.glob('*.jpg'))
prints = {path: _fingerprint(path, parents.get(path)) for path in [*parents, *references]}
for left, right in itertools.chain(itertools.combinations(parents, 2), itertools.product(parents, references)):
    left_sha, left_phash = prints[left]
    right_sha, right_phash = prints[right]
    if left_sha == right_sha or hamming_distance(left_phash, right_phash) <= PHASH_REVIEW_DISTANCE:
        raise SystemExit(f'Parent overlap requires review: {left} and {right}')

paths_by_group = {row['group']: row for row in manifest['samples']}
prepared = root / 'prepared'
prepared.mkdir(exist_ok=True)
for site in ledger['subjects']:
    if 'group' not in site:
        continue
    cropped = io.BytesIO()
    with Image.open(root / 'context' / site['context_filename']) as image:
        assert image.format == 'JPEG' and image.size == (640, 480)
        image.convert('RGB').crop(site['crop_xyxy']).save(cropped, format='PNG')
    rgb = cv2.resize(_load_rgb_640x480(cropped.getvalue()), (64, 64), interpolation=cv2.INTER_AREA)
    entry = paths_by_group[site['group']]
    path = prepared / entry['path']
    Image.fromarray(rgb).save(path, format='PNG', compress_level=9)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == entry['sha256'], path

check_demo(demo, sources)
snapshot = json.loads((demo / 'demo_snapshot.json').read_bytes())
expected = _registration(snapshot['dag']['nodes'])['payload']
assert load_policy()[1] == snapshot['policy_digest'] == config.policy_digest
with TemporaryDirectory(prefix='ap19-model-replay-') as tmp:
    replay = MissionRunner(Path(tmp)).run_mission(
        mission_name=DEMO_MISSION_NAME, seed=RELEASE_SEED,
        enabled_attacks=DEMO_ATTACKS, real_images_dir=sources,
    )
    observed = _registration(replay.dag_nodes)['payload']
    for field in ('weights_digest', 'hyperparameters', 'training_corpus_hash'):
        assert observed[field] == expected[field], field
    model = Path(replay.bundle_path).with_name('model_baseline.onnx')
    identity = inspect_onnx_model(model, config.preprocess)
    assert identity.file_sha256 == PINNED_MODEL_SHA256 == config.model_sha256
    assert identity.preprocess_digest == snapshot['model_audit']['identity']['preprocess_digest']
    shutil.copyfile(model, root / 'frozen.onnx')
PY
```

**3. Preflight, review, and score.** Running as a Python module from the checkout root loads the current source. During this run a stale installed console script picked up a different copy of the policy. The module invocation below selected the verified policy and passed preflight. In the recorded run the commands were prefixed with `/usr/bin/sandbox-exec -p '(version 1) (allow default) (deny network-outbound)'` on macOS.

```sh
set -- --holdout-manifest docs/evaluation/naip-ap19.v1.manifest.json \
  --image-root dist/evaluation/naip-ap19-v1/prepared \
  --development-manifest docs/evaluation/shipped-demo.development.manifest.json \
  --development-root assets/demo_uav \
  --model dist/evaluation/naip-ap19-v1/frozen.onnx \
  --frozen-config docs/evaluation/naip-ap19.v1.frozen.json

.venv/bin/python -m cli.aerialproof evaluate "$@" --check-holdout \
  --out dist/evaluation/naip-ap19-v1/preflight.json
# Review the evidence and confirm that approval_sha256 matches the digest below.
.venv/bin/python -m cli.aerialproof evaluate "$@" \
  --approve-holdout f0f9479ac974e4c1ac79909826fc47a896864171f89db1bd7a7b41fe32548efd \
  --out dist/evaluation/naip-ap19-v1/result.json
```

Repreparing the crops and regenerating the pinned model from the local inputs reproduced the result JSON byte for byte. The existing holdout, manifest and release regression tests passed (24 tests). Release consistency verified the shipped bundle with 114 DAG nodes and an absent timestamp anchor, and matched all 55 packaged engine files. Application code and shipped releases were unchanged.

```sh
.venv/bin/python -m pytest -q tests/test_holdout.py tests/test_evaluation_manifest.py tests/test_release_artifacts.py
.venv/bin/python -B -m scripts.check_release_artifacts
```
