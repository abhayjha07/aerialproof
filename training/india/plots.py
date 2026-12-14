"""Render aggregate graphics and local-only contact sheets from locked results."""

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.ticker import PercentFormatter
from PIL import Image
from scipy.special import softmax

from training.data import CLASSES, SEED
from training.sites_v3 import REPORT

from . import DOCS, ROOT, read

INK = "#152e42"
COLORS = ["#295da8", "#b64819", "#007865"]
plt.rcParams.update(
    {
        "text.color": INK,
        "axes.labelcolor": INK,
        "axes.edgecolor": "#adbfcb",
        "xtick.color": INK,
        "ytick.color": INK,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.titleweight": "bold",
        "axes.titlepad": 12,
        "font.size": 10,
        "axes.titlesize": 12,
        "figure.dpi": 130,
    }
)


def save(fig, name):
    fig.savefig(
        DOCS / (name + ".png"),
        dpi=180,
        bbox_inches="tight",
        pad_inches=0.22,
        facecolor="white",
    )
    plt.close(fig)


def percent(ax):
    ax.set_ylim(0, 1.05)
    ax.yaxis.set_major_formatter(PercentFormatter(1))
    ax.grid(axis="y", alpha=0.18)
    ax.set_axisbelow(True)


def gallery(name, temperature):
    rows = read(ROOT / (name + "-locked.json"))
    p = softmax(np.array(read(ROOT / (name + "-logits.json"))) / temperature, axis=1)
    y = np.array([r["label"] for r in rows])
    predicted = p.argmax(1)
    rng = np.random.default_rng(SEED)
    classes = np.unique(y)
    fig, axes = plt.subplots(
        len(classes), 6, figsize=(12, 2.13 * len(classes)), layout="constrained"
    )
    for k, line in zip(classes, axes, strict=True):
        for j, ax in enumerate(line):
            ax.set_axis_off()
        for side in range(2):
            idx = np.where((y == k) & ((y == predicted) == (side == 0)))[0]
            if side == 0:
                idx = rng.permutation(idx)
            else:
                idx = idx[np.argsort(-p[idx].max(1))]
            for ax, i in zip(line[3 * side : 3 * side + 3], idx[:3], strict=False):
                ax.imshow(Image.open(ROOT / rows[i]["path"]))
                ax.add_patch(
                    plt.Rectangle(
                        (31.5, 31.5), 64, 64, fill=False, edgecolor="#ffe89a", lw=1
                    )
                )
                ax.set_title(
                    f"{CLASSES[k]} → {CLASSES[predicted[i]]}  {p[i].max():.0%}",
                    fontsize=9,
                    pad=5,
                )
                ax.text(
                    0.5,
                    -0.08,
                    rows[i]["key"],
                    ha="center",
                    transform=ax.transAxes,
                    fontsize=8,
                )
    fig.suptitle(
        "Correct calls                                      Highest-scoring errors",
        weight="bold",
    )
    if name == "visual":
        fig.supxlabel(
            "Open Imagery Network contributors   •   CC BY 4.0   •   AerialProof crops and overlays   •   Full credits in sources.json",
            fontsize=9,
        )
    fig.savefig(
        (DOCS if name == "visual" else ROOT) / (name + "-gallery.png"),
        dpi=165,
        bbox_inches="tight",
    )
    plt.close(fig)


def main():
    out = read(DOCS / "results.json")
    nl = read(REPORT / "results.json")["test"]["v3"]
    cohorts = [nl, out["visual"], out["survey"]]
    titles = ["Dutch reference", "OpenAerialMap", "UAVPal"]
    legend = [
        f"{title}  ·  n = {r['scaled']['n']:,}"
        for title, r in zip(titles, cohorts, strict=True)
    ]
    fig, axes = plt.subplots(1, 3, figsize=(13, 4), layout="constrained")
    for ax, r, title in zip(axes, cohorts, legend, strict=True):
        cm = np.array(r["scaled"]["confusion"])
        totals = cm.sum(1)
        rate = np.divide(
            cm,
            totals[:, None],
            out=np.full(cm.shape, np.nan),
            where=totals[:, None] != 0,
        )
        ax.imshow(rate, cmap="Blues", vmin=0, vmax=1)
        for (i, j), v in np.ndenumerate(rate):
            ax.text(
                j,
                i,
                "—" if np.isnan(v) else f"{cm[i, j]}\n{v:.0%}",
                ha="center",
                va="center",
                color="white" if v > 0.6 else INK,
            )
        ax.set(
            xticks=range(4),
            xticklabels=CLASSES,
            yticks=range(4),
            yticklabels=CLASSES,
            title=title,
            xlabel="Prediction",
        )
    axes[0].set_ylabel("Reference class")
    save(fig, "confusion")
    fig, axes = plt.subplots(1, 3, figsize=(13, 4), layout="constrained")
    for ax, title in zip(
        axes,
        ["Top-score calibration", "Score distribution", "Selective accuracy"],
        strict=True,
    ):
        percent(ax)
        ax.set_xlim(0, 1.02)
        ax.set_title(title, loc="left")
        ax.xaxis.set_major_formatter(PercentFormatter(1))
    axes[0].plot([0, 1], [0, 1], "--", color="#8495a2")
    for i, r in enumerate(cohorts):
        d = r["scaled"]
        bins = [b for b in d["bins"] if b["count"]]
        axes[0].scatter(
            [b["confidence"] for b in bins],
            [b["accuracy"] for b in bins],
            s=[25 + 220 * b["count"] / d["n"] for b in bins],
            color=COLORS[i],
            alpha=0.8,
            edgecolor="white",
        )
        axes[1].bar(
            np.arange(10) / 10 + 0.024 + i * 0.027,
            [b["count"] / d["n"] for b in d["bins"]],
            0.026,
            color=COLORS[i],
        )
        curve = [t for t in d["thresholds"] if t["count"]]
        axes[2].plot(
            [t["coverage"] for t in curve],
            [t["accuracy"] for t in curve],
            "o-",
            label=legend[i],
            color=COLORS[i],
            ms=4,
        )
    axes[0].set(xlabel="Mean score within bin", ylabel="Observed accuracy")
    axes[1].set(xlabel="Maximum score", ylabel="Share of examples")
    axes[2].set(xlabel="Coverage", ylabel="Accepted accuracy")
    fig.legend(loc="outside lower center", ncols=3, frameon=False)
    save(fig, "calibration")
    fig, (a, b) = plt.subplots(1, 2, figsize=(13, 5), layout="constrained")
    for i, r in enumerate(cohorts):
        vals = [p["recall"] for p in r["scaled"]["per_class"]]
        a.bar(
            np.arange(4) + 0.24 * (i - 1),
            [np.nan if x is None else x for x in vals],
            0.23,
            color=COLORS[i],
            label=legend[i],
        )
    percent(a)
    a.set(xticks=range(4), xticklabels=CLASSES, title="Recall by reference class")
    a.text(1.24, 0.02, "N/A", ha="center", fontsize=8)
    src = read(DOCS / "sources.json")
    items = sorted(
        out["visual"]["acquisitions"].items(), key=lambda pair: pair[1]["gsd"][0]
    )
    for j, (key, r) in enumerate(items):
        b.barh(j, r["accuracy"], height=0.48, color=COLORS[1])
        b.text(
            r["accuracy"] + 0.018,
            j,
            f"{r['correct']}/{r['n']}",
            va="center",
            fontsize=9,
        )
    b.set(
        yticks=range(len(items)),
        yticklabels=[
            f"{src[k]['group']}  /  {src[k]['sensor']}  /  {100 * r['gsd'][0]:.1f} cm"
            for k, r in items
        ],
        title="OpenAerialMap accuracy by source",
        xlim=(0, 1.22),
    )
    b.xaxis.set_major_formatter(PercentFormatter(1))
    b.set_xticks(np.arange(6) / 5)
    fig.legend(loc="outside lower center", ncols=3, frameon=False)
    save(fig, "transfer")
    for name in out:
        gallery(name, read(DOCS / "lock.json")["v3"]["temperature"])


if __name__ == "__main__":
    main()
