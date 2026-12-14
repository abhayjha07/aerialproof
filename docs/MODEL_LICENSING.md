# Model and data licensing review

14 December 2026 · Scope covers the local V2 and V3 experiments. This is an engineering assessment of available grants, with unresolved questions for a distributor to review.

**Release decision.** Publish reproducible code, coordinates, derived labels, attributed example montages and measurements. Keep pretrained binaries, fine-tuned checkpoints and exported graphs local. No public download or automatic CDN fetch for the trained classifiers.

## Rights matrix

| Material | Obtain | Use for fitting | Share source material | Share fitted weights |
|---|---|---|---|---|
| Dutch OrthoHR RGB | Public PDOK WMS | Reproduction and adaptation permitted under CC BY 4.0 | Yes, subject to attribution and other conditions | No explicit weight-specific clause. Assess what the artifact contains. |
| BGT topography, including bridge decks | Public [PDOK features](https://api.pdok.nl/kadaster/bgt/ogc/v1/collections) | Rasterization, extraction and adaptation covered by CC BY 4.0 | Yes, including modified annotations with the required notices | Same distinction as imagery |
| ImageNet database | Conditional access for authorized researchers | Database agreement limits use to noncommercial research and education | No general public image redistribution grant established | Agreement addresses database access. No definitive weight grant identified there. |
| Torchvision ImageNet checkpoints | Publicly hosted by PyTorch | Official pretrained interfaces support transfer research. Separate weight terms remain uncertain. | Code and checkpoint rights must be distinguished | Redistribution clearance unresolved, including ONNX conversions |
| AerialProof V2 and V3 artifacts | Locally regenerated from the above inputs | Local experimental use only in this project | Publish metrics, hashes and procedures without binaries | Withhold pending review of weight provenance and intended use |

### Imagery and annotations

The [official 2024 high-resolution release](https://www.pdok.nl/-/nu-hoge-resolutie-luchtfoto-2024-bij-pdok), [2025 5/8 cm RGB record](https://data.overheid.nl/dataset/80812-luchtfoto-beeldmateriaal-2025-5cm---8cm-rgb-open-data) and [BGT catalog](https://data.overheid.nl/dataset/84004-basisregistratie-grootschalige-topografie--bgt-) identify open licenses. [CC BY 4.0 sections 2–4](https://creativecommons.org/licenses/by/4.0/legalcode.en) cover reproduction, adaptation, sharing and applicable database rights. The grant is broad enough to make training copies and derived masks, including commercial uses within the licensed rights. Respect any independent privacy, trademark and other third-party rights. Availability through an endpoint alone would be insufficient evidence.

For the committed Dutch manifests and montage derivatives, retain the following credit, the linked source records, the license link, any supplied notices and disclaimer, and a description of changes. Do not impose additional restrictions on the licensed material or imply endorsement.

> Aerial mosaics © Samenwerkingsverband Beeldmateriaal / Kadaster, OrthoHR 2024 and 2025 via PDOK. BGT © Dutch BGT source authorities / Kadaster via PDOK. [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). AerialProof resampled, cropped and arranged imagery, rasterized and filtered features, and derived labels and measurements.

The [historical evaluation sources](DATASETS.md) use their own terms. FloodNet and NAIP were diagnostic inputs only.

### Initialization and derived weights

Neither experiment downloaded the ImageNet image database. The [ImageNet access agreement](https://image-net.org/accessagreement) governs access to that database. Its restrictions alone do not determine the legal status of learned parameters. Likewise, the PDOK licenses alone cannot establish rights to distribute a third-party backbone.

Torchvision documents [MobileNetV3-Small](https://docs.pytorch.org/vision/stable/models/generated/torchvision.models.mobilenet_v3_small.html) and [EfficientNet-B0](https://docs.pytorch.org/vision/stable/models/generated/torchvision.models.efficientnet_b0.html) and exposes both IMAGENET1K_V1 files. Its [model documentation](https://docs.pytorch.org/vision/stable/models.html) expressly calls out possible additional terms originating from training data. The [Torchvision BSD license](https://github.com/pytorch/vision/blob/main/LICENSE) covers the software. No separate unambiguous redistribution grant for these specific checkpoint files and retained pretrained layers was verified. Some parameters remain frozen through training. Graph conversion alone cannot settle upstream rights. Conversely, this uncertainty does not establish a blanket prohibition.

Before public release, establish the applicable checkpoint grant and rights in project contributions, review any reproduced source material, retain required notices and document the decision. An alternative is to retrain from scratch or start from a backbone with explicit redistribution and downstream-use terms. Such a change requires fresh evaluation. Until then, the [local registry](../training/registry.py) binds the local binaries to their recorded digests. A digest establishes identity only.

## Training software

The [pinned environment](../training/requirements-mac.txt) installs publicly distributed software. The local package metadata and upstream license files distinguish software rights from rights in datasets and outputs. The main packages permit local installation and use. If distributing a runtime, review the exact wheels and bundled components, including native libraries, rather than relying solely on top-level summaries.

| Components | License and redistribution considerations |
|---|---|
| [PyTorch](https://github.com/pytorch/pytorch/blob/main/LICENSE), Torchvision | BSD-style core terms plus bundled third-party notices. Retain notices and disclaimers, respect non-endorsement clauses. |
| [NumPy](https://github.com/numpy/numpy/blob/main/LICENSE.txt), [SciPy](https://github.com/scipy/scipy/blob/main/LICENSE.txt), [scikit-learn](https://github.com/scikit-learn/scikit-learn/blob/main/COPYING), [Shapely](https://github.com/shapely/shapely/blob/main/LICENSE.txt) | BSD-family core licenses. Inspect wheel notices for additional terms, especially linked numerical libraries and GEOS. |
| [ONNX](https://github.com/onnx/onnx/blob/main/LICENSE), [OpenCV](https://github.com/opencv/opencv/blob/4.x/LICENSE) | Apache 2.0 core code. Preserve applicable notices and identify changes when redistributing. |
| [ONNX Runtime](https://github.com/microsoft/onnxruntime/blob/main/LICENSE), [Pillow](https://github.com/python-pillow/Pillow/blob/main/LICENSE) | MIT and MIT-CMU style terms respectively. Retain relevant copyright and permission notices. |

These are source and binary obligations. The project distributes neither the isolated Python environment nor a new model runtime bundle in this phase.

## Indian evaluation material

- **OpenAerialMap.** Imagery © contributors of the Open Imagery Network, via [OpenAerialMap](https://openaerialmap.org/legal/), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The [source register](evaluation/india/sources.json) identifies each provider, original URL, license field and acquisition. AerialProof reprojected, downsampled, cropped, visually labeled and overlaid predictions and target outlines on the [OAM gallery](evaluation/india/visual-gallery.png). Preserve this attribution, the register and modification notice with reuse. No endorsement implied.
- **UAVPal.** Abhisek Maiti, Sander Oude Elberink and George Vosselman, [UAVPal](https://doi.org/10.17026/dans-z55-6gt4), © Faculty ITC, University of Twente, 2023. The release includes [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) in LICENSE.txt (DANS file 121828). Scope here is local noncommercial research. Rasterization, cropping and survey galleries remain local. Share only aggregate measurements, identifiers, hashes and code here. Respect attribution, noncommercial and share-alike obligations for any permitted sharing of adapted material. No commercial clearance, training or weight distribution is inferred.
- **Unsupported-input probes.** The [scikit-image data catalog](https://scikit-image.org/docs/stable/api/skimage.data) documents the astronaut, camera, coffee and rocket photographs. The diagnostic fetches versioned files locally and records scores and hashes only. Other probes use existing project screenshots and generated arrays.

V3 weights and use restrictions remain unchanged. The [Indian study](INDIA_EVALUATION.md) provides no basis to promote a model or authorize commercial distribution.
