"""Take a durable, content-verified snapshot of the V3 run without moving V2."""

import json
from shutil import copyfile

from training.data import sha
from training.sites_v3 import ARMS, MODELS, REPORT


def checksum(path):
    return sha(path.read_bytes())


def main():
    record = json.loads((REPORT / "selection.json").read_bytes())
    winner = record["arm"]
    folder = MODELS / winner
    if checksum(folder / "candidate.onnx") != record["sha256"]:
        raise ValueError("Export changed")
    if checksum(REPORT / "manifest.jsonl") != record["manifest"]:
        raise ValueError("Cohort changed")
    results = json.loads((REPORT / "results.json").read_bytes())
    if results["identity"] != checksum(REPORT / "selection.json"):
        raise ValueError("Unmatched scores")
    history = json.loads((REPORT / "experiments.json").read_bytes())
    for arm in ARMS:
        run = history["runs"][arm]
        if checksum(MODELS / arm / f"epoch-{run['best']}.pt") != run["checkpoint"]:
            raise ValueError("Checkpoint changed")
    dest = MODELS / "records"
    dest.mkdir(exist_ok=True)
    target = REPORT / "v3.sha256"
    for path in REPORT.iterdir():
        if path == target or not path.is_file():
            continue
        archive = dest / path.name
        if archive.exists() and checksum(path) != checksum(archive):
            raise ValueError("Will not replace an existing snapshot")
        if not archive.exists():
            copyfile(path, archive)
    lines = []
    for group in [*ARMS, "records"]:
        for file in sorted((MODELS / group).iterdir()):
            if file.is_file() and not file.name.startswith("."):
                lines.append(f"{checksum(file)}  {group}/{file.name}\n")
    payload = "".join(lines)
    for output in (target, MODELS / "SHA256SUMS"):
        if output.exists() and output.read_text() != payload:
            raise ValueError("Existing lock differs")
        output.write_text(payload)
    print("Verified", len(lines), "artifacts")


if __name__ == "__main__":
    main()
