"""Draw V3 charts from recorded results, with a separately sampled error montage."""

import json
import random

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.ticker import PercentFormatter

from training.data import CLASSES, SEED
from training.data_v3 import chip
from training.plots import BLUE, INK, RUST, SEA, base, pct
from training.sites_v3 import REPORT


def load(name):
    return json.loads((REPORT / f"{name}.json").read_bytes())


def label(axes, titles):
    for i, (ax, name) in enumerate(zip(axes, titles, strict=True)):
        ax.set_title(f"0{i + 1}    {name}", loc="left", weight="bold")


def training():
    lock = load("experiments")
    fig, axes = base(
        "Four controlled transfer experiments",
        f"MobileNetV3-Small A, B and D    /    EfficientNet-B0 C    /    Selected on validation macro F1    /    Winner {lock['winner']}",
    )
    for k, color in zip("ABCD", [BLUE, RUST, INK, SEA], strict=True):
        run = lock["runs"][k]
        for ax, split, key in zip(
            axes,
            ["train", "validation", "validation", "validation", "water", "road"],
            ["log_loss", "log_loss", "accuracy", "macro_f1", "recall", "recall"],
            strict=True,
        ):

            def value(h, split=split, key=key):
                if split in ("water", "road"):
                    return h["validation"]["per_class"][3 if split == "water" else 2][
                        key
                    ]
                return h[split][key]

            y = [value(h) for h in run["history"]]
            x = np.arange(1, len(y) + 1)
            ax.plot(x, y, color=color, label=k, lw=2)
            ax.scatter(
                run["best"],
                y[run["best"] - 1],
                color=color,
                edgecolor="white",
                s=60,
                zorder=5,
            )
    for i, ax in enumerate(axes):
        if i > 1:
            ax.yaxis.set_major_formatter(PercentFormatter(1, 0))
        ax.axvline(3.5, ls="--", color="#95a3ad", lw=1)
        ax.set_xlabel("Epoch")
    axes[0].legend(ncol=2, frameon=False)
    label(
        axes,
        [
            "Online training loss",
            "Validation loss",
            "Validation accuracy",
            "Validation macro F1",
            "Validation water recall",
            "Validation road recall",
        ],
    )
    fig.text(
        0.055,
        0.026,
        "Points mark the chosen epoch within each experiment. Dashed lines show the start of fine-tuning. All curves use the same regional partitions.",
    )
    fig.savefig(REPORT / "training.png", dpi=160)
    plt.close(fig)


def comparison():
    data = load("results")["test"]
    winner = load("experiments")["winner"]
    n = data["v3"]["raw"]["n"]
    fig, axes = base(
        "Generalization to Zeeland and Limburg",
        f"{n:,} new targets    /    10 town groups    /    Same map labels    /    V2 and selected V3 experiment {winner}",
    )
    _, _, c, d, e, f = axes
    for i, (name, color) in enumerate([("v2", BLUE), ("v3", SEA)]):
        result = data[name]
        raw = result["raw"]
        cm = np.array(raw["confusion"])
        fractions = cm / cm.sum(1, keepdims=True)
        ax = axes[i]
        ax.grid(False)
        ax.imshow(fractions, cmap="Blues", aspect="auto", vmin=0, vmax=1)
        for (r, j), v in np.ndenumerate(cm):
            ax.text(
                j,
                r,
                str(v),
                ha="center",
                va="center",
                color="white" if fractions[r, j] > 0.6 else INK,
                weight="bold",
            )
        ax.set_xticks(range(4), CLASSES)
        ax.set_yticks(range(4), CLASSES)
        ax.set_xlabel("Predicted class")
        for panel, metric in [(c, "recall"), (d, "f1")]:
            panel.bar(
                np.arange(4) + (i - 0.5) * 0.35,
                [p[metric] for p in raw["per_class"]],
                0.34,
                color=color,
                label=name.upper(),
            )
        bins = [v for v in result["scaled"]["bins"] if v["count"]]
        e.plot(
            [v["confidence"] for v in bins],
            [v["accuracy"] for v in bins],
            "o-",
            color=color,
            label=name.upper(),
        )
        curve = [v for v in result["scaled"]["thresholds"] if v["count"]]
        f.plot(
            [v["coverage"] for v in curve],
            [v["accuracy"] for v in curve],
            "o-",
            color=color,
            label=name.upper(),
        )
        p = result["policy"]
        if p["accepted"]:
            f.scatter(
                p["coverage"],
                p["accepted_accuracy"],
                s=130,
                marker="*",
                color=color,
                edgecolor=INK,
                zorder=6,
            )
    for ax in (c, d):
        pct(ax)
        ax.set_ylim(0, 1.16)
        ax.set_yticks(np.linspace(0, 1, 6))
        ax.set_xticks(range(4), CLASSES)
        ax.legend(frameon=False, ncol=2, loc="upper center")
    e.plot([0, 1], [0, 1], "--", color=INK)
    for ax in (e, f):
        ax.xaxis.set_major_formatter(PercentFormatter(1, 0))
        ax.yaxis.set_major_formatter(PercentFormatter(1, 0))
        ax.legend(frameon=False)
        ax.set_ylabel("Accuracy")
    e.set_xlabel("Mean scaled top score")
    f.set_xlabel("Coverage")
    label(
        axes,
        [
            "V2 confusion counts",
            "V3 confusion counts",
            "Recall by class",
            "F1 by class",
            "Reliability after scaling",
            "Selective accuracy",
        ],
    )
    fig.text(
        0.055,
        0.018,
        "Rows show map labels. Shading reflects the proportion within each row. Stars mark frozen global operating points. Selective accuracy excludes abstentions.",
    )
    fig.savefig(REPORT / "comparison.png", dpi=160)
    plt.close(fig)


def examples():
    rows = {
        r["path"]: r
        for r in map(json.loads, (REPORT / "manifest.jsonl").read_text().splitlines())
        if r["split"] == "test"
    }
    errors = [
        r
        for r in map(json.loads, (REPORT / "decisions.jsonl").read_text().splitlines())
        if np.argmax(r["v3"]) != r["label"]
    ]
    fig, axes = plt.subplots(4, 6, figsize=(11, 9))
    fig.subplots_adjust(left=0.12, right=0.97, top=0.87, bottom=0.12, hspace=0.48)
    fig.text(0.07, 0.945, "Where V3 disagreed with the map", fontsize=19, weight="bold")
    fig.text(
        0.07,
        0.90,
        "True map class at left   /   V3 prediction below   /   White outline marks the 8 m target inside the 16 m view",
    )
    rng = random.Random(SEED)
    for k in range(4):
        fig.text(0.02, 0.791 - 0.203 * k, CLASSES[k], weight="bold")
        group = [r for r in errors if r["label"] == k]
        rng.shuffle(group)
        for j, ax in enumerate(axes[k]):
            ax.axis("off")
            if j < len(group):
                r = group[j]
                ax.imshow(chip(rows[r["path"]], True))
                ax.add_patch(
                    plt.Rectangle((31.5, 31.5), 64, 64, fill=False, color="white", lw=1)
                )
                ax.text(
                    0.5,
                    -0.18,
                    CLASSES[np.argmax(r["v3"])],
                    ha="center",
                    transform=ax.transAxes,
                    color=RUST,
                )
    fig.text(
        0.02,
        0.035,
        "Cropped OrthoHR 2024 © Beeldmateriaal Nederland / Kadaster via PDOK. BGT labels. CC BY 4.0   •   creativecommons.org/licenses/by/4.0/",
        fontsize=9,
    )
    fig.savefig(REPORT / "errors.png", dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    training()
    comparison()
    examples()
