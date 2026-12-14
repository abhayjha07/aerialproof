"""Run in a fresh Python process to measure first CPU session creation on macOS."""
import json
import platform
import resource
from time import perf_counter_ns

from scripts.scene_study import DOCS, NAIP, FrozenClassifier, session_for


def main():
    if platform.system() != "Darwin":
        raise SystemExit("This RSS measurement expects macOS byte units")
    config = FrozenClassifier.model_validate_json((DOCS/"naip-ap19.v1.frozen.json").read_bytes())
    data = (NAIP/"frozen.onnx").read_bytes()
    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    start = perf_counter_ns()
    session = session_for(data, config.model_sha256)
    elapsed = (perf_counter_ns()-start)/1e6
    print(json.dumps(dict(sha256=config.model_sha256, first_session_ms=elapsed,
                          peak_before_bytes=before,
                          peak_after_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                          providers=session.get_providers()), indent=2))


if __name__ == "__main__":
    main()
