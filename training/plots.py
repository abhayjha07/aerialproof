"""Regenerate figures from recorded metrics. Example montage also requires the local cached crops."""

import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.ticker import PercentFormatter

from training.data import CLASSES, DOCS, ROOT, SEED, manifest, read

INK, SEA, RUST, LIGHT, BLUE = "#173347", "#007568", "#bc5126", "#dfe9ed", "#3e68a6"
plt.rcParams.update(
    {
        "font.size": 10,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.edgecolor": LIGHT,
        "text.color": INK,
        "axes.labelcolor": INK,
        "xtick.color": INK,
        "ytick.color": INK,
        "axes.titlepad": 12,
    }
)


def load(name):
    return json.loads((DOCS / f"{name}.json").read_bytes())


def base(title, subtitle):
    fig, axes = plt.subplots(2, 3, figsize=(16, 9))
    fig.subplots_adjust(
        left=0.055, right=0.98, top=0.81, bottom=0.10, wspace=0.34, hspace=0.52
    )
    fig.text(0.055, 0.925, title, fontsize=23, weight="bold")
    fig.text(0.055, 0.88, subtitle, fontsize=12)
    for ax in axes.flat:
        ax.grid(axis="y", color=LIGHT, linewidth=0.7)
        ax.set_axisbelow(True)
    return fig, list(axes.flat)


def pct(ax):
    ax.yaxis.set_major_formatter(PercentFormatter(1, 0))
    ax.set_ylim(0, 1.06)


def training():
    history = load("history")
    selected = load("selection")["epoch"]
    counts = load("inventory")["counts"]
    total = sum(sum(v) for v in counts.values())
    fig, axes = base(
        "Learning across Dutch aerial survey sites",
        f"MobileNetV3-Small    /    {total:,} mapped patches    /    38 town groups    /    Best validation macro F1 at epoch {selected}",
    )
    names = ["Training", "Validation"]
    for ax, key, title in zip(
        axes,
        ("log_loss", "accuracy", "macro_f1"),
        ("01    Cross-entropy (unweighted)", "02    Accuracy", "03    Macro F1"),
        strict=False,
    ):
        for i, group in enumerate(("train", "validation")):
            ax.plot(
                [h["epoch"] for h in history],
                [h[group][key] for h in history],
                "o-",
                ms=4,
                color=[BLUE, SEA][i],
                label=names[i],
            )
        if key != "log_loss":
            ax.yaxis.set_major_formatter(PercentFormatter(1, 0))
        ax.axvline(3.5, color=RUST, ls="--", lw=1.2)
        ax.set_title(title, loc="left", weight="bold")
        ax.set_xlabel("Epoch")
        ax.legend(frameon=False)
    ax = axes[3]
    x = np.arange(4)
    for i, (group, v) in enumerate(counts.items()):
        ax.bar(
            x + (i - 1.5) * 0.2,
            v,
            width=0.19,
            color=[INK, SEA, RUST, BLUE][i],
            label=group.title(),
        )
    ax.set_xticks(x, CLASSES)
    ax.set_title("04    Patches by partition", loc="left", weight="bold")
    ax.legend(ncol=2, frameon=False, fontsize=8)
    ax.set_ylim(0, 1.4 * max(counts["train"]))
    ax = axes[4]
    for k, name in enumerate(CLASSES):
        ax.plot(
            [h["epoch"] for h in history],
            [h["validation"]["per_class"][k]["recall"] for h in history],
            "o-",
            ms=3,
            label=name,
            color=[INK, SEA, RUST, BLUE][k],
        )
    pct(ax)
    ax.set_xlabel("Epoch")
    ax.legend(ncol=2, fontsize=9, frameon=False)
    ax.set_title("05    Validation recall", loc="left", weight="bold")
    ax = axes[5]
    ax.bar(
        [h["epoch"] for h in history],
        [h["seconds"] for h in history],
        color=[BLUE if h["depth"] == 0 else SEA for h in history],
    )
    ax.set_title("06    Seconds per epoch", loc="left", weight="bold")
    ax.set_xlabel("Epoch")
    fig.text(
        0.055,
        0.025,
        "Dashed line marks the start of fine-tuning. Training metrics include augmentation and moving weights. Validation uses fixed weights at epoch end.",
    )
    fig.savefig(DOCS / "training.png", dpi=160)
    plt.close(fig)


def test():
    data = load("comparison")
    r = data["test"]
    s = r["mobile"]
    fig, axes = base(
        "Independent evaluation   /   2024 southern Netherlands",
        f"{s['n']:,} patches across eight held-out towns    /    Rows use map labels    /    {s['correct']:,} correct on the full split",
    )
    a, b, c, d, e, f = axes
    cm = np.array(s["confusion"])
    a.grid(False)
    a.imshow(cm / cm.sum(1, keepdims=True), vmin=0, vmax=1, cmap="Blues", aspect="auto")
    for (i, j), n in np.ndenumerate(cm):
        a.text(
            j,
            i,
            str(n),
            ha="center",
            va="center",
            color="white" if n / cm[i].sum() > 0.6 else INK,
            weight="bold",
        )
    a.set_xticks(range(4), CLASSES)
    a.set_yticks(range(4), CLASSES)
    a.set_xlabel("Predicted class")
    x = np.arange(4)
    for i, key in enumerate(("precision", "recall")):
        b.bar(
            x + (i - 0.5) * 0.36,
            [v[key] for v in s["per_class"]],
            0.35,
            color=[SEA, BLUE][i],
            label=key.title(),
        )
    pct(b)
    b.set_xticks(x, CLASSES)
    b.legend(frameon=False, loc="upper center", ncol=2, fontsize=9)
    b.set_ylim(0, 1.16)
    b.set_yticks(np.linspace(0, 1, 6))
    for i, key in enumerate(("historical", "statistical", "mobile")):
        vals = [
            data[group][key]["macro_f1"]
            for group in ("validation", "test", "floodnet-challenge", "naip-ap19")
        ]
        c.bar(
            x + (i - 1) * 0.25,
            vals,
            0.24,
            color=[RUST, BLUE, SEA][i],
            label=["Historical", "Statistical", "MobileNet"][i],
        )
    pct(c)
    c.set_xticks(x, ["Validation", "Test", "FloodNet", "NAIP"])
    c.legend(
        ncol=3,
        fontsize=8,
        loc="upper center",
        bbox_to_anchor=(0.5, 1.02),
        frameon=False,
    )
    c.set_ylim(0, 1.16)
    c.set_yticks(np.linspace(0, 1, 6))
    d.plot([0, 1], [0, 1], ls="--", color=INK)
    for k, color, label in [("mobile", RUST, "Raw"), ("scaled", SEA, "Scaled")]:
        bins = [v for v in r[k]["bins"] if v["count"]]
        d.plot(
            [v["confidence"] for v in bins],
            [v["accuracy"] for v in bins],
            "o-",
            color=color,
            label=label,
        )
        thresholds = [v for v in r[k]["thresholds"] if v["count"]]
        e.plot(
            [v["coverage"] for v in thresholds],
            [v["accuracy"] for v in thresholds],
            "o-",
            color=color,
            label=label,
        )
    for ax in (d, e):
        ax.legend(frameon=False)
        ax.xaxis.set_major_formatter(PercentFormatter(1, 0))
        ax.yaxis.set_major_formatter(PercentFormatter(1, 0))
        ax.set_ylabel("Accuracy")
    d.set_xlabel("Mean top score in occupied bin")
    e.set_xlabel("Coverage")
    names = list(s["regions"])
    f.bar(range(8), [s["regions"][n]["accuracy"] for n in names], color=SEA)
    f.set_xticks(
        range(8), [n.title() for n in names], rotation=32, ha="right", fontsize=9
    )
    pct(f)
    for i, (ax, title) in enumerate(
        zip(
            axes,
            [
                "Confusion counts",
                "Precision and recall",
                "Macro F1 by cohort",
                "Reliability",
                "Accuracy vs coverage",
                "Accuracy by town",
            ],
            strict=True,
        )
    ):
        ax.set_title(f"0{i + 1}    {title}", loc="left", weight="bold")
    fig.text(
        0.055,
        0.019,
        "FloodNet and NAIP are prior diagnostic cohorts. Calibration uses northern towns only. The eight test towns share a national imagery program.",
    )
    fig.savefig(DOCS / "evaluation.png", dpi=160)
    plt.close(fig)


def examples():
    if not (ROOT / "run/test.npz").exists():
        return
    rows = [r for r in manifest()[0] if r["split"] == "test"]
    z = np.load(ROOT / "run/test.npz")["mobile"]
    pred = z.argmax(1)
    rng = np.random.default_rng(SEED)
    fig, axes = plt.subplots(4, 6, figsize=(11, 9))
    fig.subplots_adjust(left=0.12, right=0.97, top=0.87, bottom=0.12, hspace=0.48)
    fig.text(0.07, 0.945, "What the classifier saw", fontsize=20, weight="bold")
    fig.text(
        0.07,
        0.90,
        "Map label at left   /   Predicted label below each crop   /   Three matches and three errors sampled per class where available",
    )
    for k in range(4):
        fig.text(0.02, 0.791 - 0.203 * k, CLASSES[k], weight="bold")
        for match in (True, False):
            indices = [
                i
                for i, r in enumerate(rows)
                if r["label"] == k and (pred[i] == k) == match
            ]
            rng.shuffle(indices)
            for j in range(3):
                ax = axes[k, j + (0 if match else 3)]
                ax.axis("off")
                if j < len(indices):
                    i = indices[j]
                    ax.imshow(read(rows[i]))
                    ax.text(
                        0.5,
                        -0.18,
                        CLASSES[pred[i]],
                        transform=ax.transAxes,
                        ha="center",
                        color=SEA if match else RUST,
                        weight="bold",
                    )
    fig.text(
        0.02,
        0.035,
        "Cropped and resized from 2024 OrthoHR. © Beeldmateriaal Nederland / Kadaster via PDOK. BGT map labels. CC BY 4.0   •   creativecommons.org/licenses/by/4.0/",
        fontsize=9,
    )
    fig.savefig(DOCS / "examples.png", dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    training()
    test()
    examples()
