# Experimental aerial scene classifiers

## V3 · local Dutch orthophoto research only

**Experimental and unsuitable for reliable decisions.** This MobileNetV3-Small uses a north-up 128 × 128 RGB patch at 0.125 m/px and classifies the central 8 m within a 16 m view. Class order is Building, Grass, Road, Water. [Dutch study and model identity](MODEL_V3.md) · [Indian evaluation](INDIA_EVALUATION.md) · [Use restrictions](MODEL_LICENSING.md).

The Dutch test reached 93.86% accuracy. Indian visual targets reached 82.65% and separate publisher-labeled Bhopal targets reached 67.52%. Water recall fell from 95.83% to 61.40% and 13.64%, respectively. Never use these scores for flood mapping, safety, verification or automated action. The Dutch temperature and .60 cutoff do not guarantee accuracy elsewhere.

Local V3 now requires an explicit orthophoto scale declaration. Unsupported dimensions, unknown scale and low-detail inputs yield inconclusive. A declaration cannot establish image provenance, country, land-cover eligibility or genuine resolution. Do not infer a class on unverified inputs. Forensics and C2PA operate independently.

## MobileNetV3-Small · model v2 candidate

**Research use only.** This local candidate is separate from the registered mission graph. [Training](TRAINING.md) · [Independent results](MODEL_COMPARISON.md) · [Data](DATASETS.md) · [Frozen selection](evaluation/model-v2/selection.json)

The candidate predicts dominant mapped cover on a square 8 m orthophoto patch. It uses an ImageNet-initialized MobileNetV3-Small convolutional backbone, a trained classifier and fine-tuned late blocks. Input `images` is float32 [N,3,224,224], RGB, bilinear whole-patch resize with ImageNet channel normalization. Output `logits` is [N,4] in Building, Grass, Road, Water order. These cover labels do not encode flood state. ONNX SHA-256 `8d7efeebc3da616fe48a6fd78442c543f2fb368dd263640c810dc7e513aee8fc`.

On 2,246 held-out Dutch patches, accuracy was 81.9%, balanced accuracy 79.1% and macro F1 .774. Temperature scaling (T=1.8083) improved ECE from .091 to .022. The optional local command returns inconclusive below .80 or on low-detail patches. Its 94.2% accuracy on accepted test cases covers only 67.3% of the test set. Water recall was 59.8% before abstention. Map labels can disagree with visible content. The study does not establish performance on arbitrary uploads, whole scenes, different sensors or disaster imagery.

Do not infer authenticity, disaster severity, property condition or risk to people. Keep human review independent of these scores. Imagery and map attribution appear in the dataset record. The [Torchvision checkpoint terms](https://github.com/pytorch/vision/blob/main/docs/source/models.rst) warrant separate review before distribution. Model weights are local only.

## Historical registered classifier · v1

**Unsuitable for operational decisions.** Retain this graph for replay, integrity checks and evaluation research. Its output cannot establish flooding, damage, safety, ownership or image authenticity. Do not prioritize emergency response or make allegations from these scores.

## Identity and computation

[Signed development history](evaluation/AP-19.md) · [Frozen specification](evaluation/naip-ap19.v1.frozen.json) · [Trainer and mission](../engine/attacks/pipeline.py)

SHA-256 `f2d04d6f2a6a1fc626a128325c90badd5b9538c2cbcec2d9c0f05536b5af4f69`. ONNX, 2,464 bytes, opset 17. Twelve fixed 3 × 3 RGB, color difference, directional gradient and Laplacian filters, ReLU, quadrant average pooling, flatten to 48 features, then a fitted 48 × 4 linear head plus four biases. Training computes features with OpenCV zero padding. Scikit-learn multinomial logistic regression uses C=180, max_iter=1500 and seed 42. The convolution never learns.

Mission images are decoded to RGB and standardized to 640 × 480 with Lanczos as needed. Training burst views and mission frames use OpenCV area reduction to 64 × 64 before registered preprocessing. The registered bilinear resize has no size change at this point. Float32 input `images` has shape [N,3,64,64], RGB scaled once by 1/255, zero means and unit standard deviations. Output `logits` is [N,4] in order Building-non-flooded, Grass, Road-non-flooded, Water. Largest logit wins. No unknown or flooded class. Python runs mission inference. The static demo shows recorded results. The browser benchmark runs WASM separately. Uploaded photos receive image diagnostics.

## Evidence and limits

[Training labels](DATASETS.md) come from filename pools. Three North Carolina flood photos represent Grass, two interchange photos represent Road, two urban images and a flood image represent Building, and three water scenes represent Water. Augmentation balances views at 30 per class while preserving a tiny pool of subjects. Weak labels, framing, geography and acquisition conditions are entangled.

The graph matches all fitted views. [External diagnostics](EVALUATION.md) show 39/330 on FloodNet and 6/11 on NAIP. Mean maximum softmax on FloodNet was 90.3% with 11.8% accuracy. Softmax ranks classes and is uncalibrated. No release threshold, temperature or reliable abstention policy exists. High scores can be wrong. See the [replacement plan](EVALUATION.md#replacement-plan).

Scene classification assigns a cover label. Synthetic detection would assess generator origin. Manipulation detection would require validated evidence of edits. Metadata describes available fields. C2PA checks binding and signatures under a trust policy. Diagnostic maps display pixel properties. Each has a different evidentiary scope. A signed claim alone cannot verify the scene's truth. Missing metadata is inconclusive. Keep these outputs separate.

## Dedicated detector assessment

[UniversalFakeDetect](https://github.com/Yuheng-Li/UniversalFakeDetect) uses frozen CLIP ViT-L/14 features with a linear probe trained on ProGAN examples. Its [unseen-generator results](https://arxiv.org/abs/2302.10174) concern general images. [GenImage](https://github.com/GenImage-Dataset/GenImage) offers cross-generator tests but lacks the required aerial operating distribution. [Remote sensing research](https://www.mdpi.com/2072-4292/16/5/781) also considers different sensors and synthesis conditions. None establishes acceptable false alarms here.

Defer integration. The vision backbone alone would be roughly 1.2 GB at 300 million float32 parameters, an estimate before activations. ONNX export, attention operator support, WASM memory and parity remain untested. Check code, backbone, probe and data rights separately. Require held-out generators and sensors, matched real and generated imagery, ordinary edits and re-encoding controls, false alarms at fixed sensitivity with regional intervals, periodic drift checks and a separately versioned experimental interface. Never pool scores with provenance.

## Rights

The baseline is fitted locally without third-party pretrained weights. Respect [per-image credits](../assets/demo_uav/ATTRIBUTION.md) and [dataset terms](DATASETS.md). No standalone model redistribution grant is assumed. Regenerate only from permitted sources. Avoid publishing private imagery or location information.
