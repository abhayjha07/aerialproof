# AerialProof Project Status

This document summarizes what is **Implemented**, **Experimental**, **Planned**, or **Awaiting verification** in the current repository. See [README.md](../README.md) for quick-start commands, [THREAT_MODEL.md](THREAT_MODEL.md) for security scope and limitations, and [SPEC.md](../SPEC.md) for the Milestone 1 cryptographic baseline.

## Capability Status

| Area | Status | Notes & Evidence |
|---|---|---|
| **Cryptographic core & Phase 1A/1B ledger/bundle hardening** | **Implemented** | Dual SHA-256/BLAKE3, strict RFC 8785 JCS, Ed25519 domain separation (`aerialproof/v1/<context>\0`), `key_manifest.json` delegated actors, canonical `sha256-spki-der-hex` key fingerprints, `.aproof` v2 manifest/ZIP bounds, SQLite WAL `custody_events` v2 binary framing (`1,600`-event 8-writer concurrency test), RFC 6962 proofs/STHs, offline OpenSSL RFC 3161 TSA verification, and Python–TypeScript interop vectors. ([test_provenance.py](../tests/test_provenance.py), [test_anchoring.py](../tests/test_anchoring.py), [test_crypto_interop_vectors.py](../tests/test_crypto_interop_vectors.py)) |
| **Forensics, dataset audit, model audit, policy & benchmark** | **Implemented** | Container/EOI/DQT parser, ELA & SRM noise residuals, patch sharpness/exposure, pHash/dHash + BK-Tree, UAV kinematics, Mahalanobis/k-NN OOD & MMD²/PSI shift, Confident Learning label audit, Beta-Binomial contributor trust, ONNX AST/weight Merkle identity & diff, canary/calibration/perturbation/sensitivity suites, canonical `TrainingCorpusInventory` (`AP-04`), `scoring_version: 2` benchmark attribution (`AP-05`), and bounded FastAPI retention/capacity (`AP-17`). |
| **Frontend workbench (`web/`)** | **Implemented** | React/TypeScript workbench with Hero landing (`Lightfall` WebGL 2 + static CSS fallback), 5-axis mission triage (`API connected` vs. `Static mode` status `AP-07`), recorded vs. on-load DAG vs. session bundle verification separation (`AP-02`), explicit signer trust & unsupported multi-actor profile notice (`AP-03`), CSI split-curtain RGB/ELA/SRM viewer, Provenance DAG & tamper lab, live upload inspector (`useLiveInspection` request/cancellation owner `AP-20`), accurate check attribution (`AP-01`, `AP-11`, `AP-21`), AP-08/AP-09 recovery, and AP-10/AP-18 keyboard/accessibility updates. |
| **Client-side Pyodide engine (`0.27.7`)** | **Experimental / Chrome JPEG path verified** | The production Web Worker ran JPEG analysis with the configured CDN runtime in Chrome. Blocking the runtime loader preserved the native result, and retry completed in a replacement worker. Node WASM parity is covered separately by [the Node harness](../scripts/check_pyodide_parity.py). [Chrome verification](#chrome-pyodide-verification) |
| **C2PA / Content Credentials (`c2pa-python`)** | **Experimental / Native test credentials verified** | The optional SDK verified locally generated signed JPEGs with an explicit test CA. Engine, API, and Chrome results distinguished trusted, untrusted, invalid, and absent credentials. Browser-native/Pyodide checks retain marker-level coverage. [Native SDK verification](#native-c2pa-verification) |
| **Statistical & patch-probing diagnostics** | **Experimental** | ELA, SRM, OOD, contributor-risk, perturbation, and SVD/patch-sensitivity checks produce empirical diagnostic metrics and manual review aids; they do not formally certify authenticity, Sybil resistance, or backdoor absence. |
| **Docker container smoke tests** | **Awaiting verification** | AP-15 is blocked on this host because the Docker client is unavailable. [Container verification record](#ap-15-container-verification) |
| **Hosted GitHub Actions CI** | **Awaiting verification** | The Python, frontend and release commands were exercised on macOS. The hosted jobs and Linux network namespace remain open. [CI verification record](#ci-verification-record) |

## Animated landing and workspace

The landing uses CSS for its aerial-photo pan, blue-violet light, desktop scene pinning, and image-strip color reveal. The hero has a pause control and pauses when out of view. Narrow layouts and reduced-motion mode show all three scenes in normal document flow. The workspace tabs retain their previous focus and arrow-key behavior and use slate blue for Image Forensics, indigo for Provenance, violet for Model Audit, and teal for Benchmark.

The [landing preview images](../web/public/images/landing/) were exported from the shipped snapshot's Original and ELA visuals for `smp-005`, with separate thumbnails cropped from [attributed aerial photos](../assets/demo_uav/ATTRIBUTION.md). The Trace and Verify cards use recorded data from `msn-gw7j7drm`, including its source receipt, preprocessing record, final report, and 114 verified bundle nodes. Refresh those excerpts and the preview images when replacing the shipped sample. A visitor must open the verifier to run a fresh check. [Landing component](../web/src/components/HeroLanding.tsx)

Chrome 158.0.8127.108 verified the production build at 1440×900, 1366×768, and 320×800. It observed idle hero motion, tested the pause control and offscreen pause, and exercised the landing comparison by pointer and keyboard. The landing and standalone workflows fetched no mission snapshot. Opening the sample requested it once. The JPEG digest and both bundle trust states matched the fixtures. At 320px the four accented workspace tabs stayed within the viewport after the Model Audit fingerprints were allowed to wrap. At 1440px and 320px with reduced motion, the scenes stayed in document flow and the tab indicator moved without a transition. Typecheck, 95 Vitest tests, the production build, and release consistency passed. The build reported a 506 kB minified entry chunk (151 kB gzip).

The polish pass used `b1ed06b` as the baseline. At 1366×768 the workflow heading moved from y=837 to y=715, and the sticky spacer shrank from 100 CSS pixels to about 54 per scene. At 320×800 the scroll link moved from below the opening viewport to just below the sample action. The photo pan is slower, the glow is concentrated behind the photo, and the comparison hides a pane's label when that pane is too narrow to contain it. Chrome rechecked the comparison, both hero actions, and heading focus when opening Provenance at both widths with normal and reduced motion.

### Redesigned frontend acceptance

On December 11, 2026, the clean `main` checkout at `95d9c5a66945aee68e4dd871b4fe4cfc8d00db20` was archived into a new temporary directory. The host was macOS 27.2.1 arm64 with Node 26.6.0, npm 11.18.0, Python 3.14.3, Vite 6.4.6 and Vitest 4.1.12. Playwright Core 1.65.2 drove Google Chrome 158.0.8127.108 against the production preview with the local API unavailable.

```sh
acceptance_dir="$(mktemp -d)"
git archive 95d9c5a66945aee68e4dd871b4fe4cfc8d00db20 | tar -x -C "$acceptance_dir"
cd "$acceptance_dir"
(cd web && npm ci --no-audit --no-fund)
python3 -m venv .venv
.venv/bin/python -m pip install -c requirements/constraints.txt .
(cd web && npm run typecheck && npm run test && npm run build)
.venv/bin/python -B -m scripts.check_release_artifacts
(cd web && npm run preview -- --host 127.0.0.1 --port 19249 --strictPort)
```

- **Checks.** Both installs used fresh dependency directories. The checks after setup ran under the macOS `sandbox-exec` profile `(version 1) (allow default) (deny network-outbound)`. Typecheck, 95 Vitest tests across 14 files, the production build, and release consistency passed. The release check verified 114 demo bundle nodes with an absent anchor and matched all 55 packaged Pyodide engine files. Vite reported a 508 kB minified entry chunk (151 kB gzip).
- **Landing and navigation.** At 1366×768 and 320×800 Chrome observed idle hero animation and checked the Inspect → Trace → Verify scenes. The comparison accepted pointer and keyboard input. The hero actions fit in the first viewport. With reduced motion at both widths the hero stayed still and the scenes remained in normal flow. Keyboard entry and tab navigation worked, and no tested screen showed page-wide horizontal overflow.
- **Standalone inspection and verification.** The Ontario interchange JPEG's displayed SHA-256 matched an independent calculation. The shipped bundle passed with **Signer identity unconfirmed** when using its embedded key and **Matched supplied trusted key** when using the sample PEM. The existing invalid-signature fixture with a changed `bundle.sig` digit (SHA-256 `7e3465e3962619a40be8ce9089a4a63675cab29e600501c794644c9b927a4a94`) reported `TAMPERED` and signature verification failed.
- **Sample mission.** The browser requested no mission snapshot during landing, scroll scenes or standalone checks. Opening the mission requested the snapshot once. Triage showed the 40 extra bytes for `smp-002`. Keyboard navigation opened that exact frame, then returned focus to the triage heading. The recorded verdict remained visible through **Not run this session**, **Verifying**, and **Verified this session · Matched**. The current session used browser verification and left signer identity unconfirmed.

The [README screenshot](images/image-forensics.webp) was refreshed from the tested build. The walkthrough found no release blocker requiring an application change. Docker, hosted Linux CI, and independent classifier accuracy remain open.

## Chrome Pyodide verification

On December 10, 2026, Playwright drove installed Google Chrome `158.0.8127.108` in headless mode on macOS arm64. Vite Preview served the production frontend at `http://127.0.0.1:19241/`. In **Inspect image**, the file picker loaded [the attributed JPEG](../assets/demo_uav/flood_01_nc_107.jpg) and displayed native browser results. **Run Full Engine (Pyodide)** loaded the built module worker, Pyodide `0.27.7` and its WASM and packages from jsDelivr, and the engine manifest and ZIP from the preview server. After the Python analysis stage, the result identified its engine as **Python in browser (Pyodide)**. Its displayed SHA-256 matched `shasum` in both runs.

```text
282f11cc2ad36e1fb5215b4bfee6f54b3d7ca38aa018453dad5ebfdc9f390306
```

In a fresh browser context, a Playwright route aborted the first `pyodide.mjs` request with `net::ERR_INTERNET_DISCONNECTED`. The app displayed the load error and the native result stayed visible. After the route was removed, **Retry Pyodide for flood_01_nc_107.jpg** created a new worker, loaded the real CDN runtime and completed for the same file. The captured requests were all GETs. The API health probe failed with connection refused and there was no request to the analysis upload endpoint.

To reproduce from the repository root with project dependencies installed, run:

```sh
shasum -a 256 assets/demo_uav/flood_01_nc_107.jpg
(cd web && npm run typecheck && npm run test && npm run build)
.venv/bin/python -B -m scripts.check_release_artifacts
cd web && npm run preview -- --host 127.0.0.1 --port 19241 --strictPort
```

Open the preview in Chrome, choose **Inspect image**, select the fixture and click **Run Full Engine (Pyodide)**. Open **Metadata and check details** to compare the digest. To reproduce retry with Playwright, create a new context, route `https://cdn.jsdelivr.net/pyodide/v0.27.7/full/pyodide.mjs` to `route.abort('internetdisconnected')`, and repeat the file selection and engine action. Once **Retry Pyodide for flood_01_nc_107.jpg** appears, remove the route with `context.unroute` and click retry without reselecting the file. Check the context's network events for the worker, WASM, local engine ZIP and request methods.

Typecheck, all 81 Vitest tests, the production build and release consistency passed. This browser check covered one JPEG and a loader interruption in Chrome. The [ONNX verification](#chrome-onnx-verification) was performed separately.

## Native C2PA verification

On December 10, 2026, the native integration ran on macOS arm64 with Python 3.14.3, `c2pa-python 0.39.1` and native SDK `0.92.4`. The test creates a JPEG, an ephemeral ES256 leaf and test CA, and an unrelated test CA. It signs with the SDK and creates a known bad fixture by changing one byte in a signed JPEG comment while preserving JPEG decoding. Verification runs after reading with certificate-anchor checks enabled. Remote manifest fetching, OCSP fetching and signing timestamps were disabled or omitted. The anchor is supplied only to the test process through `AERIALPROOF_C2PA_CA`. The fixture generator and its keys stay outside production trust configuration. [SDK API](https://contentauth.github.io/c2pa-python/api/c2pa/c2pa/index.html) · [Integration test](../tests/test_c2pa_native.py)

- **Signed, matching CA.** The SDK returned `Trusted`, with `claimSignature.validated`, `assertion.dataHash.match` and `signingCredential.trusted`. The engine and API returned `validated`. Chrome showed **Validated under the configured trust policy**.
- **Same signed bytes, unrelated CA.** The SDK returned `Valid`, with a valid signature and matching asset binding but `signingCredential.untrusted`. AerialProof kept `present_unvalidated` and displayed that the manifest passed validation but signer trust was not established.
- **Changed JPEG comment, matching CA.** The SDK returned `Invalid` and `assertion.dataHash.mismatch`, even though the signature and credential checks succeeded. The API returned `invalid`. Chrome displayed **Credential check failed** in **Needs review**.
- **Unsigned JPEG.** The SDK reported no manifest. The API returned `absent` and Chrome displayed **No credential found** without a credential-failure flag.

The real API responses were observed in Google Chrome `158.0.8127.108` using the production preview's **Local Python** engine. SHA-256 of the JPEGs from that browser run:

- Signed: `d1be89f3291f06f0f74bd740479abc3d525c6db84340f57f9ce5850bc726d9dc`
- Changed binding: `67eb1cc17c589b8fd73be241b21dcd654464a1c94fb57af97be8b9a856b59155`
- Unsigned: `25e9d53d4320fbb878d5f80dcf7b648f74e462b618ca82b1f60be5feea5c1d21`

Reproduce the engine and local API checks from the repository root. The setup command fetches the optional wheel. The test itself generates and validates fixtures offline, prints the run's SHA-256 values and skips when the optional SDK is absent. Signed fixture digests vary as the keys and manifest identifiers are generated afresh.

```sh
.venv/bin/python -m pip install --no-deps --target /tmp/aerialproof-c2pa-sdk c2pa-python==0.39.1
PYTHONPATH=/tmp/aerialproof-c2pa-sdk .venv/bin/python -m pytest -q -s \
  tests/test_c2pa_native.py tests/test_c2pa_ingest.py tests/test_api.py -k 'c2pa or forensics_upload'
```

This verification establishes trust only to the configured ephemeral CA and confirms the signed manifest binds the fixture's asset bytes. Camera credentials, public trust-list interoperability and revocation checks remain unverified.

## AP-15 container verification

The latest Docker readiness check, on December 11, 2026, started from clean `main` at `ed2c3129715f285ad6ff7038d1c0f72e3f934f8f` on macOS 27.2.1 arm64. `command -v docker` found no client. Both `docker version` and `docker context show` exited 127 with `command not found: docker`. No local daemon socket or configured Docker endpoint was found. The pending tag is `aerialproof:local`. No image build, UID or health check, sample verification, RFC 3161 CLI check, or TSA-configured API upload ran inside Docker. On the host, `.venv/bin/python -B -m scripts.check_release_artifacts` passed and verified the demo's 114 nodes with an absent anchor and matched all 55 packaged Pyodide engine files. AP-15 remains open. Run `docker version` on a local Docker-enabled host or VM and confirm both Client and Server are listed before running the [README container smoke checks](https://github.com/abhayjha07/aerialproof/blob/78dfcd9ff1d9c088a3e8137606df2324399cb4d2/README.md#local-container-smoke-checks).

On December 11, 2026, the clean `main` checkout at `a9c8edde617111123087d03c68dd2cfcaa18b8f8` was checked on macOS 27.2.1 arm64. `command -v docker` found no client and `docker version` exited 127. No socket was found at `/var/run/docker.sock` or the checked Docker Desktop, Colima, and OrbStack paths. Neither `DOCKER_HOST` nor `DOCKER_CONTEXT` was set. No image was built or started. Container UID, OpenSSL, health, sample verification, both RFC 3161 CLI outcomes, and API use of `AERIALPROOF_TSA_CA` remain unverified. The shortest rerun is to use an existing Docker-enabled host, confirm that `docker version` shows both client and server, then run the [README smoke checks](https://github.com/abhayjha07/aerialproof/blob/78dfcd9ff1d9c088a3e8137606df2324399cb4d2/README.md#local-container-smoke-checks) from the checkout.

On December 10, 2026, the host was macOS 27.2.1 on arm64. `command -v docker` found no executable. Both `docker version` and `docker context show` returned `zsh:1: command not found: docker`. The usual local Docker install paths and daemon sockets were absent, so daemon availability could not be verified.

The pending build tag is `aerialproof:local`, using the [Dockerfile's](../Dockerfile) `python:3.11-slim-trixie` base. No image or container platform was observed. The build, default UID, container OpenSSL and health checks, shipped bundle verification, and RFC 3161 CLI and API checks all remain open. The [local container commands](https://github.com/abhayjha07/aerialproof/blob/78dfcd9ff1d9c088a3e8137606df2324399cb4d2/README.md#local-container-smoke-checks) cover the documented build, pinned-key sample verification, offline timestamp verification with and without the test CA, and the API upload using `AERIALPROOF_TSA_CA`.

The README fixture preparation command ran on the host and produced exactly `anchored.aproof`, `public_key.pem`, and `ca.pem`. The host command `.venv/bin/python -B -m scripts.check_release_artifacts` passed. It verified the shipped demo with its key and matched the Pyodide archive digest and 53 engine files.

## CI verification record

The latest readiness check, on December 11, 2026, started from clean `main` at `8153a9074a3a76e840ee9000a30841d7ceb76ec3`. The checkout had no Git remote or remote-tracking refs. GitHub's public commit index returned zero matches for that SHA, the frontend acceptance commit `ed2c312`, and its tested application commit `95d9c5a`. No hosted run URL or job logs were available. A private or unindexed run may exist. [GitHub commit query for the checked-out SHA](https://api.github.com/search/commits?q=8153a9074a3a76e840ee9000a30841d7ceb76ec3)

This macOS 27.2.1 arm64 host had no configured Ubuntu runner, VM, or container runtime. `unshare --net true` exited 127 because `unshare` was unavailable. No Linux dependency setup, outbound-isolation check, matrix entry, interoperability check, or release-consistency job ran in this pass. No new optional skips were observed. The earlier macOS results below were retained without rerunning them. Next, use the Ubuntu 24.04 probe and workflow steps below, or supply the GitHub repository slug and read access to inspect the matching run.

On December 11, 2026, the clean `main` checkout at `a9c8edde617111123087d03c68dd2cfcaa18b8f8` had no Git remotes or remote-tracking refs. GitHub's public commit search for that SHA returned zero matches. There was no known run URL or repository slug to use for log access. A private or unindexed run remains possible. [GitHub commit query](https://api.github.com/search/commits?q=a9c8edde617111123087d03c68dd2cfcaa18b8f8)

No configured Linux runner or local VM was available. On the macOS host, `unshare --net true` exited 127 because `unshare` was unavailable. Both the outer command and inner shell body of each of the three current workflow wrappers passed `bash -n`. Linux dependency setup, outbound isolation, both Python entries (3.11 and 3.14), both Node entries (22.0.0 and 26), and the Python 3.11 shipped-artifact job remain unverified. The workflow, Dockerfile, and Python constraints matched the earlier `34e5728` checkout, whose macOS results are retained below. No new runtime versions or job logs were observed.

On December 10, 2026, the clean checkout was at `34e5728df4290d1063509a199b747a1afbede5d9` on `main`. `git remote -v` returned no remotes. GitHub's public repository-name and exact commit searches both returned zero matches. The repository's hosted location and run URL remain unknown. A private or unindexed run could still exist. No GitHub state was changed.

[The workflow](../.github/workflows/ci.yml) installs dependencies before running the Python 3.11 and 3.14 matrix, Node 22.0.0 and 26 matrix, and Python 3.11 shipped-artifact job through `sudo unshare --net`. All three wrapper blocks passed `bash -n`. This host is macOS 27.2.1 arm64 and had no available Linux runner, VM, or container runtime. The Linux wrapper and all five Linux job instances remain unverified.

With the repository slug and read access, query the exact commit and then inspect its job logs.

```sh
gh run list --repo OWNER/REPO --workflow ci.yml \
  --commit 8153a9074a3a76e840ee9000a30841d7ceb76ec3 \
  --json databaseId,url,headSha,status,conclusion
gh run view RUN_ID --repo OWNER/REPO --json headSha,url,jobs
gh run view RUN_ID --repo OWNER/REPO --log
```

For a local reproduction on Ubuntu 24.04, select each matrix runtime and run the matching dependency setup and offline step from the workflow. First check that the same wrapper removes the default route and that the test process receives a network-unreachable error. The following probe uses a documentation-range IP.

```sh
sudo unshare --net --setgid "$(id -g)" --setuid "$(id -u)" -- \
  env "PATH=$PATH" "HOME=$HOME" bash -eu -c '
    test -z "$(ip route show default)"
    python -c "import errno, socket; s = socket.socket(); s.settimeout(2); assert s.connect_ex((\"192.0.2.1\", 443)) == errno.ENETUNREACH"
  '
```

The macOS fallback ran the workflow commands with Python 3.14.3, OpenSSL 4.0.3 and Node 26.6.0 after dependency setup. It used `/usr/bin/sandbox-exec -p '(version 1) (allow default) (deny network-outbound)'`. A socket probe under that profile was denied with `EPERM`. A separate fresh checkout copy installed the frontend lockfile successfully using `npm ci --offline --no-audit --no-fund`.

- **Python.** The full suite finished with 131 passed and one skip for the optional C2PA SDK. The explicit five-test crypto interoperability run passed. Both ran with outbound access denied.
- **Frontend.** Typecheck, 82 Vitest tests, the explicit six-test crypto interoperability run and production build passed with outbound access denied.
- **Shipped artifacts.** The sample returned `VERIFIED` with the supplied key and `anchor_status: absent`. Release consistency verified the sample and matched all 53 Pyodide engine files with outbound access denied.

## Clean-checkout acceptance

### Local v1 acceptance

On December 11, 2026, the clean `main` checkout at `fed3a88459421d02efbad2ffe832ba457335b06b` was archived to a temporary directory. Setup used a new virtual environment and a new `node_modules`. The host was macOS 27.2.1 arm64 with Python 3.14.3, pip 25.3, pytest 9.2.0, OpenSSL 4.0.3, Node 26.6.0, npm 11.18.0, Vitest 4.1.12 and Vite 6.4.6. Playwright Core 1.65.2 drove Chrome 158.0.8127.108 at 1440×900 and 320×800.

The install steps were:

```sh
acceptance_dir="$(mktemp -d)"
git archive fed3a88459421d02efbad2ffe832ba457335b06b | tar -x -C "$acceptance_dir"
cd "$acceptance_dir"
python3 -m venv .venv
.venv/bin/python -m pip install -c requirements/constraints.txt .
.venv/bin/python -m pip install -c requirements/constraints.txt '.[dev]'
(cd web && npm ci --no-audit --no-fund)
```

The first pip attempt could not resolve the package index inside the workspace sandbox. Both documented installs succeeded with setup access, and `.venv/bin/python -m pip check` reported no broken requirements. After setup the Python and frontend checks below used the macOS profile `(version 1) (allow default) (deny network-outbound)` via `/usr/bin/sandbox-exec -p`. A Node socket probe to the documentation-range address `192.0.2.1:443` failed with `EPERM`. Chrome preview and its separate API scenario used loopback.

```sh
.venv/bin/python -m pytest -v -rs
.venv/bin/python -m pytest -v tests/test_crypto_interop_vectors.py
(cd web && npm run typecheck && npm run test && npm run test -- src/lib/cryptoInterop.test.ts && npm run build)
.venv/bin/python -B -m scripts.check_release_artifacts
(cd web && npm run preview -- --host 127.0.0.1 --port 19241 --strictPort)
```

- **Python.** The full suite finished in 255.73 seconds with 162 passed and one skip. `test_native_signed_jpegs_through_engine_and_api` skipped because the optional `c2pa` SDK was absent from the fresh environment. The explicit five-test Python crypto suite passed. The full run also passed the original-byte ingestion and real ONNX Runtime feed regressions.
- **Frontend and Chrome.** Typecheck, 94 Vitest tests (13 files), the explicit six-test TypeScript crypto suite and the production build passed. At both widths, the [README walkthrough](https://github.com/abhayjha07/aerialproof/blob/78dfcd9ff1d9c088a3e8137606df2324399cb4d2/README.md#90-second-walkthrough) inspected the Ontario interchange JPEG and matched its independently computed SHA-256 `e31c3fcfb26d566b36d90be8d067f14e588fa82b24a5494eab51757408899168`. The sample bundle reported integrity verified and signer identity unconfirmed with its embedded key. Supplying the sample PEM and reloading reported a matched trusted key. The prior acceptance fixture with one changed `bundle.sig` hex digit was rejected as `TAMPERED`. The static mission showed the trailing-JPEG integrity finding on `smp-002` and the frame-specific ELA finding on `smp-005`.
- **Batch review and layout.** A separate loopback API seeded `MissionStore.run_demo_mission(seed=42, enabled_attacks=["splice"], real_images_dir=Path("assets/demo_uav"))` through `create_app(cors_origins=["http://127.0.0.1:19241"])` and served it on `127.0.0.1:8000`. In Chrome, one mission notice covered 12/12 frames. The comparison frame `smp-000` showed Batch review, and `smp-005` showed both batch review and ELA. At both widths, the tested screens stayed within the viewport and wide tables scrolled within their panels.
- **Benchmark.** Opening the tab fetched the shipped multi-seed JSON once. The splice detector reported TP/FP/FN/TN of 3/0/0/33, and policy escalation reported 3/33/0/0. The splice interval and held-out predictive metrics displayed **Unavailable** alongside numeric zero counts. At 320px the benchmark table could be scrolled horizontally within its own panel.
- **CLI and release evidence.** The [sample command](../README.md#optional-python-tools) returned `VERIFIED`, a matched key, 114 nodes, and `anchor_status: absent`. The invalid fixture exited 1 as `TAMPERED`. The [custody example](https://github.com/abhayjha07/aerialproof/blob/78dfcd9ff1d9c088a3e8137606df2324399cb4d2/README.md#retained-custody-checkpoint-walkthrough-disposable-ledger) matched the extended ledger through sequence 2 (exit 0), with `prefix_root_and_genesis_only` identity binding. It rejected the one-event snapshot as `LEDGER_SHORTER_THAN_CHECKPOINT` (exit 1). The two [external trust policy commands](THREAT_MODEL.md#offline-signer-lifecycle-policy) accepted the sample's pinned fingerprint. Adding the same fingerprint to the revocation list returned `UNTRUSTED` (exit 1) while its signature and DAG checks passed.
- **Release consistency.** The verifier matched the signed bundle and exported snapshot for mission `msn-gw7j7drm`, checked the source inventory and frame links, and matched the Pyodide manifest digest and all 55 engine files. The verified DAG contained 14 original-byte receipts and 24 inference records linked to signed preprocessing entries with distinct batch rows for the same `[24, 3, 64, 64]` feed digest. This verifies the signed commitments and links. The shipped archive carries no runtime tensor bytes for independent recomputation.

The tested workflows exposed no release blocker requiring a code or artifact change. Docker smoke tests, local Linux and hosted GitHub Actions verification, and independent classifier accuracy remain open. The source repository has no project-wide license. The owner must decide the reuse terms before presenting the source as open source. [Sample image terms](../assets/demo_uav/ATTRIBUTION.md)

### Earlier clean-checkout run

On December 10, 2026, acceptance started from `0994ac1ff8aca693f6e50b16a161937539a2a42f` on macOS 27.2.1 arm64. A Git archive supplied the isolated tree. The README installs used a new virtual environment and a new `node_modules`, with Python 3.14.3, Node 26.6.0, npm 11.18.0 and Vite 6.4.6. Playwright drove installed Chrome 158.0.8127.108 in headless mode at 1440×900 and 320×800. The production preview used the checked-in sample without a local API server.

```sh
# From the source repository
acceptance_dir="$(mktemp -d)"
git archive 0994ac1 | tar -x -C "$acceptance_dir"
cd "$acceptance_dir"
python3 -m venv .venv
.venv/bin/python -m pip install -c requirements/constraints.txt .
.venv/bin/aerialproof-verify web/public/demo/demo_mission.aproof --pubkey web/public/demo/public_key.pem --json
.venv/bin/python -B -m scripts.check_release_artifacts
(cd web && npm ci && npm run build)
cd web && npm run preview -- --host 127.0.0.1 --port 19241 --strictPort
```

Use the commit containing this record in the archive command to reproduce the fixed layout.

- **Image inspection.** **Inspect image** ran the browser-native engine on [the attributed Ontario interchange JPEG](../assets/demo_uav/urban_01_ontario_interchange.jpg). The displayed digest matched the local SHA-256 `e31c3fcfb26d566b36d90be8d067f14e588fa82b24a5494eab51757408899168`.
- **Bundle verification.** **Load sample bundle** displayed **Bundle integrity verified** with **Signer identity unconfirmed**. Supplying the checked-in PEM and reloading displayed **Matched supplied trusted key** with the same integrity verdict. A disposable ZIP copy with the first hex digit of `bundle.sig` changed was rejected as `TAMPERED` with signature verification failed. The isolated Python CLI also rejected that fixture with exit 1. The shipped sample passed the pinned-key CLI check with 100 nodes and an absent timestamp anchor.
- **Benchmark & Policy.** Chrome made no `evaluation_report.json` request at startup or when the sample mission first opened. Selecting the tab fetched it once and displayed seeds 42, 43 and 44. The splice detector showed TP/FP/FN/TN of 3/0/0/33 and precision, recall and F1 of 1.000. Policy escalation showed 3/33/0/0 and rates of 0.083, 1.000 and 0.154. Counts, displayed rounding and denominators matched the [shipped JSON](../web/public/demo/evaluation_report.json). The splice interval and held-out predictive metrics displayed **Unavailable** alongside numeric zero counts.
- **Layout.** The benchmark caveat and action initially widened the document to 357px at a 320px viewport. After allowing them to wrap, both viewports passed again. At 320px, the document stayed at 320px and wide tables could still be scrolled within their panels.
- **Checks and scope.** Frontend typecheck, 82 Vitest tests and the production build passed after the layout change in the isolated tree. Release consistency passed and matched 53 packaged Pyodide engine files. The acceptance pass deferred ONNX to the [generated-fixture verification](#chrome-onnx-verification). Docker, local Linux and GitHub-hosted CI, and independent external evaluation retain their existing open status.

## Chrome ONNX verification

On December 10, 2026, Playwright drove installed Chrome 158.0.8127.108 in headless mode on macOS arm64 against a Vite 6.4.6 production build from Node 26.6.0. Python 3.14.3 and ONNX 1.23.2 generated the fixtures. The generator reuses the Node parity harness's Add model. It creates two self-contained IR 8, opset 13 models with one float32 NCHW input `[1, 3, 4, 5]`. The only change is the broadcast bias from 0.25 to 0.5. Two generator invocations produced identical bytes and reference digests.

```sh
fixture_dir="$(mktemp -d)"
.venv/bin/python scripts/check_pyodide_parity.py --write-browser-fixtures "$fixture_dir"
(cd web && npm run typecheck && npm run test && npm run build)
.venv/bin/python -m pytest -q tests/test_model_audit.py tests/test_pyodide_parity.py
.venv/bin/python -B -m scripts.check_release_artifacts
cd web && npm run preview -- --host 127.0.0.1 --port 19241 --strictPort
```

Open the preview, enter the workspace through **Explore a sample mission**, then open **File inspection**. Select `empty.onnx` with **Choose file**. Chrome displayed an error asking for a non-empty model. Selecting `changed.onnx` next cleared the error and completed the browser-native structural audit. The UI showed one Add operator and the expected SHA-256 `e154f9f26198d957ccad2634ddb0c48d589e1eab496044ab53962332f17ed962`. The BLAKE3 matched the generator. **ONNX Runtime Web 1.31.1** ran the WASM canary with repeat max Δ 0 and reported three perturbation results.

Select `baseline.onnx` through **Choose Baseline .onnx**, then choose **Deep AST + Weight Merkle (Pyodide)**. The real Pyodide 0.27.7 Web Worker returned the graph AST and weight digests matching the generator's native Python output. Chrome displayed **graph MATCH · weights CHANGED**. ONNX Runtime Web's WASM and the packaged engine ZIP loaded from the preview server. Pyodide's WASM and packages loaded from the configured jsDelivr CDN. The network trace contained only GET requests, including the API health probe, with no model upload or request body.

Frontend typecheck, all 83 Vitest tests, production build, 13 affected Python tests and release consistency passed. This verifies the in-browser paths with a self-contained fixture. The local API workflow was checked separately.

## Local Python server ONNX verification

On December 10, 2026, Chrome 158.0.8127.108 used the production preview on macOS arm64. The loopback API ran Python 3.14.3, ONNX 1.23.2, FastAPI 0.165.2 and Uvicorn 0.56.0. The frontend build used Node 26.6.0 and Vite 6.4.6.

Generate the same three fixtures used in the browser ONNX pass. From the repository root, run:

```sh
fixture_dir="$(mktemp -d)"
.venv/bin/python scripts/check_pyodide_parity.py --write-browser-fixtures "$fixture_dir"
.venv/bin/python -m pytest -q tests/test_api.py tests/test_model_audit.py tests/test_pyodide_parity.py
.venv/bin/python scripts/build_pyodide_assets.py
.venv/bin/python -B -m scripts.check_release_artifacts
(cd web && npm run typecheck && npm run test && npm run build)
```

Start the server and preview in separate terminals from the repository root.

```sh
AERIALPROOF_CORS_ORIGINS=http://127.0.0.1:19241 \
  .venv/bin/uvicorn api.app:create_app --factory --host 127.0.0.1 --port 8000
```

```sh
cd web && npm run preview -- --host 127.0.0.1 --port 19241 --strictPort
```

In Chrome, choose **Inspect image**, open **Analysis engine**, select **Local Python**, and use the file picker. All three uploads were multipart POSTs to `http://127.0.0.1:8000/api/model-audit/upload`. The initial implementation displayed a successful identity for the empty file. After the fix, `empty.onnx` returned HTTP 422 with `INVALID_ONNX` and an actionable error. Selecting `changed.onnx` next cleared the error and displayed **Local Python server**.

Separate uploads of `changed.onnx` and `baseline.onnx` returned HTTP 200. Both API and UI showed SHA-256, BLAKE3, graph AST digest and weight digest matching native Python. The graph digest was identical and the weight digests differed. Native Python's comparison identified `bias` as the sole changed initializer. The server upload handles structural identity for one file at a time. Baseline comparison and canary execution are outside this server upload path.

All 23 affected Python tests, frontend typecheck, 84 Vitest tests, production build and release consistency passed. The Pyodide archive was rebuilt for the shared graph check. Remote upload behavior was covered by the existing opt-in tests.

## Completed Audit Milestones & Open Backlog

### Recently Completed (Phase 1B & Frontend Hardening)
- **Phase 1A & Phase 1B (`ce8fada`, `989ccb5`):** Hardened cryptographic canonicalization, Ed25519 domain separation, `.aproof` v2 bounded ZIP parsing, `custody_events` v2 framing, offline RFC 3161 TSA verification, and C2PA JPEG marker/adapter ingestion.
- **Workbench & Engine Passes (`AP-01` – `AP-18`, `AP-20`, `AP-21`, `AP-22`, `AP-23` CLI):** Separated verdict provenance (`AP-02`), unified canonical signer key fingerprints and trust outcomes (`AP-03`), bound `TrainingCorpusInventory` digests (`AP-04`), attributed benchmark/split behavior (`AP-05`, `AP-06`), fixed Vite/API origins (`AP-07`), guarded async inspection/worker lifecycles (`AP-08`, `AP-09`, `AP-20`), added offline CI/release/container hardening (`AP-12`–`AP-17`), verified browser `npm audit` dependency updates, documented cross-engine forensic parity (`AP-21`), aligned package metadata and status docs (`AP-22`), and added offline CLI custody checkpoint export and verification (`AP-23`: `aerialproof ledger checkpoint` / `verify --checkpoint`, noting that `SignedTreeHead` has no separate `ledger_id` outside signed `FinalReport.mission_id` and verified prefixes cannot detect post-checkpoint tail truncation).

### Open / Planned Backlog
- **`AP-19` — Offline evaluation and dataset expansion (Partially Implemented / Open).** The multi-seed local fixture report remains available in Benchmark & Policy. A separate trial on December 11, 2026 scored 11 USDA NAIP crops across 11 scenes with the pinned model and verified development inventory. The model classified 6/11 correctly, including 0/3 grass crops. Group-based intervals, population-level accuracy, and calibration and detector metrics remain open. The earlier FloodNet cohort still has zero accepted inputs. [NAIP results and reproduction](evaluation/ap19-naip-holdout.md) · [Fixture evaluation code](../engine/attacks/evaluation.py) · [AP-19 protocol and candidate review](evaluation/AP-19.md)
- **Automated external checkpoint retention service (Follow-on to CLI `AP-23`):** Offline CLI checkpoint export and verification are implemented in [checkpoint.py](../engine/provenance/checkpoint.py) and [ledger.py](../cli/ledger.py); automated remote witness/anchoring storage for retained checkpoints remains a planned operational enhancement.
