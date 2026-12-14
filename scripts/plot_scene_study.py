"""Regenerate the documentation chart from scored JSON, with no image downloads."""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.ticker import PercentFormatter
import numpy as np

ROOT = Path("docs/evaluation/scene-study")
INK, TEAL, BRICK, BLUE = "#142e36", "#007c70", "#b6452a", "#38649a"


def main():
    data = json.loads((ROOT/"floodnet-challenge.scores.json").read_bytes())
    other = json.loads((ROOT/"naip-ap19.scores.json").read_bytes())
    scores = data["scores"]
    labels = ["Building", "Grass", "Road", "Water"]
    plt.rcParams.update({"font.size":10, "axes.spines.top":False, "axes.spines.right":False,
                         "axes.edgecolor":"#9db1ba", "axes.labelcolor":INK, "text.color":INK,
                         "xtick.color":INK, "ytick.color":INK, "legend.frameon":False})
    fig, axes = plt.subplots(2,3,figsize=(15,9))
    fig.subplots_adjust(left=.074, right=.97, bottom=.115, top=.82, hspace=.63, wspace=.39)
    fig.text(.065,.94,"AerialProof    /    Frozen scene classifier",fontsize=23,weight="bold")
    fig.text(.066,.892, f"FloodNet Challenge   •   {scores['n']} patches   /   {data['parent_bootstrap']['groups']} drone photos   /   1 event"
             f"                           Accuracy  {scores['accuracy']:.1%}       Mean top softmax  {scores['mean_confidence']:.1%}", fontsize=13)
    a,b,c,d,e,f = axes.flat
    for ax,title in zip(axes.flat,["01   Confusion · patch counts","02   Performance by class",
        "03   True class distribution","04   Top score and correctness","05   Reliability · nonempty bins",
        "06   Selective predictions"]):
        ax.set_title(title,loc="left",pad=14,weight="bold",fontsize=12)
    cm = np.array(scores["confusion"])
    a.imshow(cm,cmap=LinearSegmentedColormap.from_list("teal",["#e9f5f3",TEAL]),aspect="auto",vmin=0)
    for (i,j),v in np.ndenumerate(cm):
        a.text(j,i,str(v),ha="center",va="center",color="white" if v>70 else INK,weight="bold")
    a.set_xticks(range(4),labels)
    a.set_yticks(range(4),labels)
    a.set(xlabel="Predicted",ylabel="Reference")
    x = np.arange(4)
    for k,key in enumerate(["precision","recall"]):
        b.bar(x+.34*(k-.5),[r[key] for r in scores["per_class"]],.34,label=key.title(),color=[BLUE,TEAL][k])
    b.set_xticks(x,labels)
    b.set_ylim(0,.32)
    b.legend(ncols=2)
    for i,study in enumerate([data,other]):
        s = study["scores"]
        bars = c.bar(x+.36*(i-.5),[r["support"]/s["n"] for r in s["per_class"]],.36,
                     color=[TEAL,BLUE][i],label=["FloodNet","NAIP"][i]+f" (n={s['n']})")
        c.bar_label(bars,labels=[r["support"] for r in s["per_class"]],padding=2)
    c.set_xticks(x,labels)
    c.set_ylim(0,.56)
    c.legend(ncols=2,fontsize=9)
    bins = scores["bins"]
    mid = [r["lower"]+.05 for r in bins]
    hit = np.array([r["correct"] for r in bins])
    d.bar(mid,hit,.09,color=TEAL,label="Correct")
    d.bar(mid,np.array([r["count"] for r in bins])-hit,.09,bottom=hit,color=BRICK,label="Incorrect")
    d.set(xlabel="Top softmax",ylabel="Patches",xlim=(0,1))
    d.legend()
    e.plot([0,1],[0,1],"--",color="#80929c",label="Ideal")
    for r in bins:
        if r["count"]:
            e.scatter(r["confidence"],r["accuracy"],s=32+1.1*r["count"],color=TEAL)
    e.set(xlabel="Bin mean softmax",ylabel="Observed accuracy",xlim=(0,1.04),ylim=(0,1.04))
    e.legend()
    for key,color in [("coverage",BLUE),("accuracy",TEAL)]:
        f.plot([r["threshold"] for r in scores["thresholds"]],[r[key] for r in scores["thresholds"]],
               "o-",color=color,label=key.title())
    f.set(xlabel="Minimum top softmax",ylim=(0,1.07))
    f.legend(loc="center left")
    for ax in [b,c,e,f]:
        ax.yaxis.set_major_formatter(PercentFormatter(1,0))
    for ax in [d,e,f]:
        ax.xaxis.set_major_formatter(PercentFormatter(1,0))
    fig.text(.065,.024,"Building and road denote non-flooded mask classes.  Panel 03 labels show counts.  Panel 05 points grow with bin size.  NAIP uses selected scenes.  No calibration fitted.",fontsize=10)
    fig.savefig(ROOT/"diagnostics.png",dpi=180)


if __name__ == "__main__":
    main()
