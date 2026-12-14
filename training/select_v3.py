"""Lock a single choice by validation only, before calibration and final scoring."""

import json
from statistics import pstdev

from training.data import sha, write
from training.sites_v3 import ARMS, MODELS, REPORT


def rank(row):
    v = row["validation"]
    per = v["per_class"]
    return (
        v["macro_f1"],
        v["balanced_accuracy"],
        min(p["recall"] for p in per),
        -pstdev(row["regions"].values()),
        per[3]["f1"],
        per[2]["recall"],
        -v["ece"],
    )


def choose():
    runs = {}
    for arm in ARMS:
        folder = MODELS / arm
        config = json.loads((folder / "config.json").read_bytes())
        history = json.loads((folder / "history.json").read_bytes())
        best = max(history, key=lambda h: h["validation"]["macro_f1"])
        if (
            config["manifest"] != sha((REPORT / "manifest.jsonl").read_bytes())
            or config["arm"] != arm
        ):
            raise ValueError("Wrong experiment")
        if len(history) != config["epochs"] and not (
            len(history) >= 6 and len(history) - best["epoch"] >= config["patience"]
        ):
            raise ValueError("Incomplete experiment")
        runs[arm] = {
            "config": config,
            "best": best["epoch"],
            "history": history,
            "checkpoint": sha((folder / f"epoch-{best['epoch']}.pt").read_bytes()),
        }
    winner = max(ARMS, key=lambda k: rank(runs[k]["history"][runs[k]["best"] - 1]))
    record = {"winner": winner, "runs": runs}
    target = REPORT / "experiments.json"
    if target.exists() and json.loads(target.read_bytes()) != record:
        raise ValueError("Selection is locked")
    write(target, record)
    print("Selected", winner)


if __name__ == "__main__":
    choose()
