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
