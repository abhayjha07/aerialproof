# Scene datasets and split policy

## Data actually used

| Role | Collection | Independent units | Building / Grass / Road / Water |
|---|---|---|---|
| Fit | [Shipped development inventory](evaluation/shipped-demo.development.manifest.json) | 11 unique parents, flight IDs unresolved | 3 / 3 / 2 / 3 parents |
| Validation and calibration | Empty for this model | 0 | No thresholds or temperature learned |
| External diagnostic | [NAIP AP-19 v1](evaluation/naip-ap19.v1.manifest.json) | 11 selected US sites | 2 / 3 / 3 / 3 |
| External diagnostic | [FloodNet Challenge ap-fn.v1](evaluation/floodnet-challenge.v1.manifest.json) | 73 photos in one event | 58 / 138 / 63 / 71 patches |
| Future final test | Reserved for unseen sites and flights | No qualifying collection secured yet | Unscored |

Both diagnostic cohorts were external to the frozen fit. Results are now public and inform development. Retire both from final testing, including adjacent tiles, other views of those sites and the rest of the Harvey event. Keep the [older blocked inventory](evaluation/floodnet-supervised-v1.0.manifest.json) separate from the newly acquired challenge subset.

**Development.** See [image credits and individual terms](../assets/demo_uav/ATTRIBUTION.md). The 11 source labels describe demo assignments. Ten views per source plus ten from a second Ontario road crop make 120 correlated training observations. No original FloodNet training was involved in this release.

**NAIP.** US airborne orthoimagery. Use the [source ledger](evaluation/naip-ap19.v1.sources.json) and [AP-19 acquisition, resolution, rights and exclusions](evaluation/ap19-naip-holdout.md). A reviewer selected roofs, marked roads, turf and open lake water. Four of 15 sites were excluded for missing rasters, ambiguity or failing the natural-lake rule. One 64-pixel square per retained site. Selection and manual labeling limit generality.

**FloodNet.** Rahnemoonfar et al., [FloodNet](https://arxiv.org/abs/2012.02951), DOI 10.1109/ACCESS.2021.3090981. Post-Harvey Texas RGB UAV imagery, DJI Mavic Pro. See [challenge definitions](https://github.com/BinaLab/FloodNet-Challenge-EARTHVISION2021), [pinned TorchGeo mirror](https://huggingface.co/datasets/torchgeo/floodnet/tree/c5ea256ffb7832d5ae78cda3f4b812521faf32c5) and its [CDLA Permissive 1.0 terms](https://cdla.dev/permissive-1-0/). Preserve notices and terms when sharing data. This repository includes hashes and measurements only for that cohort.

1. Run the [acquisition script](../scripts/acquire_floodnet.py) as described in [Evaluation](EVALUATION.md). It requests ZIP byte ranges, about 439 MB including directory and masks, checks pinned index and mask hashes and member CRCs, and caches under ignored dist/. No need for the full 12.8 GB archive.
2. Use all 347 masks from Train/Labeled/Non-Flooded as a sampling frame. The publisher's split name has no bearing on this classifier's training. On a top-left anchored, non-overlapping 256 × 256 grid, require complete tiles, the center label and at least 95% agreement with it. Map mask IDs 2, 9, 4 and 5 respectively to Building-non-flooded, Grass, Road-non-flooded and Water. Exclude flooded classes, pools, trees, vehicles, background and other ambiguous content. This measures dominant cover at patch scale.
3. Seed 20261214, sorted inventory, 20 round-robin passes through those IDs. Draw one previously unused eligible frame per turn and up to two patches for **each** qualifying class in it. 267 frames went unselected. Seven of 80 selected failed alignment checks and were excluded without replacement. See [source sizes, exclusions and hashes](evaluation/floodnet-challenge.v1.parents.json). No uniform ground sampling distance assumed. No model outputs entered selection.
4. Keep the remaining 73 in one group. GPS was unavailable, adjacent photos could overlap and geospatial independence within this event cannot be established. Masks may have boundary or annotation errors. This sample estimates neither real class prevalence nor performance across disasters.

## Leakage prevention and final reservation

[Manifest validation](../cli/evaluation_manifest.py) and [preflight](../cli/holdout.py) check identities, groups, supplied footprints, exact digests and perceptual similarity (64-bit pHash distance ≤6). Preflight binds configuration, policy, development inventory and cohort before scoring. No known shared development source. These checks cannot recover missing coordinates or exclude all viewpoint changes.

For a replacement, reserve a separately acquired, access-controlled UAV collection from new regions, dates and operators. Before extracting patches, group overlapping footprints and related flights together, then assign complete groups to fit, validation, calibration or final test. Require source records and rights, independent annotation with adjudication, coverage of all classes in multiple regions and a locked manifest. Keep final labels with a separate evaluator until model, thresholds and analysis are frozen. No present data qualifies as that blind test.

## Other sources screened

| Candidate | Scope and decision |
|---|---|
| [EuroSAT](https://github.com/phelber/eurosat) | European Sentinel-2, 64 × 64 RGB at 10 m. MIT repository and Copernicus source terms. Broad land use, pasture and highway do not cleanly implement this ontology. |
| [UC Merced](https://www.tensorflow.org/datasets/catalog/uc_merced) | Public-domain USGS US aerial RGB, about 0.3 m, 21 scene types. Mixed land uses and unresolved US site overlap. |
| [RESISC45](https://github.com/torchgeo/torchgeo/blob/main/torchgeo/datasets/resisc45.py) and [AID](https://arxiv.org/abs/1608.05167) | International Google Earth scenes, 45 and 30 classes, roughly 0.2–30 and 0.5–8 m. Sensor provenance, redistribution rights and overlap unresolved. Excluded. |
| [OpenEarthMap](https://open-earth-map.org/overview_oem) | Multi-source aerial and satellite masks, 44 countries, 0.25–0.5 m. Check per-source licensing and sites before transfer. Rangeland cannot automatically represent grass. |

No excluded collection was imported or assumed disjoint.

## Model v2 · Dutch orthophoto patches

The reservation described above applied to the historical model. The new [experiment](TRAINING.md) uses a different country and imagery program, with external map annotations and a separately reserved southern test region. Neither prior diagnostic dataset contributed supervised examples.

**Attribution and rights.** RGB mosaics © Samenwerkingsverband Beeldmateriaal / Kadaster via PDOK, [2025 OrthoHR at 5 or 8 cm](https://data.overheid.nl/dataset/80812-luchtfoto-beeldmateriaal-2025-5cm---8cm-rgb-open-data) and [2024 OrthoHR at 8 cm](https://www.pdok.nl/-/nu-hoge-resolutie-luchtfoto-2024-bij-pdok). Map labels from the Dutch [Basisregistratie Grootschalige Topografie](https://data.overheid.nl/dataset/84004-basisregistratie-grootschalige-topografie--bgt-) via [PDOK](https://api.pdok.nl/kadaster/bgt/ogc/v1/collections). Both sources use [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Modifications include resampling, rasterization, patch extraction, class mapping, and montage annotations. Preserve the source credits, license and change notices on reuse.

[Site schedule](../training/acquire.py) · [Frozen parent inventory](evaluation/model-v2/inventory.json) · [Per-crop manifest](evaluation/model-v2/manifest.jsonl) · [Preparation](../training/prepare.py)

Each of 38 town groups contains 12 fixed offsets spanning central and peripheral areas. Each parent is a 256 m square map export at 2,048 pixels per side (12.5 cm per pixel). Coordinates are RD New, EPSG:28992. The physical source photo count, individual camera models and flight line IDs are unavailable for these mosaics. Count map windows, towns and years separately. No independent-sensor claim follows.

| Partition | Geography | Imagery year | Towns | Requested windows |
|---|---|---:|---:|---:|
| Training | West and central | 2025 | 20 | 240 |
| Validation | East | 2025 | 5 | 60 |
| Calibration | North | 2025 | 5 | 60 |
| Locked test | South | 2024 | 8 | 96 |

The schedule was fixed before training. Test regions and year differ from all development regions. Distance checks use the tile origins, with more than 10 km between partitions. Test windows came from the same national program. Geographic and year effects cannot be separated. This is an internal holdout with a separate public annotation source, without third-party custody or blind human adjudication.

### Annotation rules

Each candidate is a 64 × 64 pixel square covering 8 × 8 m. Sample on a one-metre grid. Require a matching center pixel and minimum mapped area as follows.

| Label | Accepted BGT surface | Minimum |
|---|---|---:|
| Building | pand footprint | 99% |
| Grass | begroeidterreindeel, grasland agrarisch or grasland overig | 97% |
| Road | wegdeel, local, regional or motorway carriageway, open or closed paving | 80% |
| Water | waterdeel, waterloop or watervlakte, after a 1 m inset | 97% |

The narrow-road rule permits up to 20% shoulder or adjacent material. Higher thresholds prioritize interior roofs, fields and open water. Remove intersections between competing classes. Exclude generic green space, mixed herbaceous cover, paths, parking, dry ditches, inactive or under-investigation features, invalid geometry, nonzero mapped height levels and objects created in or after the image year. Creation dates reduce temporal mismatch but later geometry revisions, shadows, overhead trees, cars, roof displacement and land-use changes can still cause label noise. No flood-state annotations exist here.

Rank candidates by purity with seeded tie breaking. Cap each class at 12 non-overlapping patches per tile. Skip nearly constant patches (maximum channel standard deviation below two byte levels) and pHash matches at Hamming distance ≤6. Check exact hashes and spatial and source disjointness again before training. Counts in the inventory mix feature-level removals, attempted patch removals and tile/class absence, each named separately. They do not form a common denominator. Training contact sheets are generated locally. Map agreement is a proxy for visible cover and cannot guarantee a clean patch.

[LoveDA](https://github.com/Junjue-Wang/LoveDA), [UAVid](https://uavid.nl/), [DeepGlobe](http://deepglobe.org/) and [SpaceNet](https://spacenet.ai/datasets/) were screened out. Agriculture, low vegetation and broad rangeland cannot substitute for an explicit grass annotation. A building or road inventory alone would introduce source-specific class cues. The Dutch sources provide the four desired map types together. Future testing should include a separately licensed, independently annotated UAV collection.

### Frozen v2 counts

| Partition | Windows with crops | Building | Grass | Road | Water | Total |
|---|---:|---:|---:|---:|---:|---:|
| Training | 234 | 1,964 | 940 | 1,901 | 1,436 | 6,241 |
| Validation | 60 | 470 | 344 | 463 | 235 | 1,512 |
| Calibration | 60 | 491 | 326 | 474 | 265 | 1,556 |
| Final test | 93 | 867 | 381 | 784 | 214 | 2,246 |

447 of 456 windows contributed 11,555 patches. The pipeline excluded 59,898 features before rasterization, 3,440 low-detail candidates and 93 exact or perceptually similar candidates. All retained image digests and perceptual hashes were reproduced from source imagery. Grass came from 84 training windows and stayed below the thousand-patch target to retain the explicit grassland rule. The test water class spans only 24 windows.

Training-only contact sheets (40 patches per class) showed plausible roofs, fields, paved lanes and channels alongside shadows, occlusion, possible bridges and uncertain grassland appearance. The pilot inspection motivated the bank inset before the definitive run. No test errors were removed. Treat the maps as imperfect supervision, particularly where the visible surface can differ from the registered feature.

## Indian transfer diagnostics · 14 December 2026

[Study, geographic breakdown and reproduction](INDIA_EVALUATION.md) · [Source manifest](evaluation/india/sources.json) · [Pre-scoring lock](evaluation/india/lock.json) · [Rights](MODEL_LICENSING.md#indian-evaluation-material)

| Collection | Geographic units | Building / Grass / Road / Water | Label evidence |
|---|---:|---|---|
| OpenAerialMap India | 7 groups, 9 acquisitions | 53 / 59 / 27 / 57 | One visual review of imagery before inference |
| UAVPal | 1 Bhopal survey, 50 tiles | 134 / — / 52 / 88 | Publisher vector masks, center agreement, coverage thresholds and water inset |

Keep these sets separate and diagnostic. The 470 targets are spatially distinct but clustered. Both use 16 m metric views and central 8 m labels. No training, model selection, temperature fitting or independent retesting on these sites. The additional agricultural field probes have no verified class. Original imagery, image chips, survey vectors and individual survey decisions stay local.

### Acquisition screening

- [OpenAerialMap](https://openaerialmap.org/legal/) and the [University of Twente UAVPal release](https://research.utwente.nl/en/datasets/uavpal/) provided downloadable georeferenced RGB and explicit terms. Maharashtra yielded Lokhandwala Lake in Mumbai and Sativali. No qualifying acquisition was verified for Nashik, Pune or Nagpur. Additional inspections included a dry Rajasthan pond, a narrow Kerala bridge and agricultural mosaics. Titles and green color alone do not establish suitable labels.
- [Bhuvan / NRSC portal terms](https://bhuvan.nrsc.gov.in/terms.php) limit use of the displayed imagery. No compliant equivalent product for this study was identified. [Government open-data search](https://data.gov.in/keywords/Property) surfaced survey statistics. [Maharashtra's drone program](https://www.mrsac.gov.in/MRSAC/pages/drone_technology) describes acquisition capacity. Neither established download and research rights to usable survey pairs.
- The [Zenodo Indian multi-terrain collection](https://zenodo.org/records/19349895) uses satellite imagery and broader vegetation categories. [Sen2_LULC on Hugging Face](https://huggingface.co/datasets/Project-AgML/Sen2_LULC) uses 10 m satellite pixels. Neither provided verified compatible four-class targets at the required detail. These leads were screened out before acquisition. No inference of availability or permission for other products follows.
