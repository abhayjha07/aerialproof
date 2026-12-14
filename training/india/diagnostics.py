"""Paired compression probe and unsupported input challenges, never model selection."""

import io
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageOps
from scipy.special import softmax

from training.data import CLASSES, SEED, sha, write
from training.registry import load
from training.registry import predict as local_predict
from training.score_v3 import predict

from . import DOCS, ROOT, read
from .score import chip, verify

PHOTOS = {
    "astronaut.png": "88431cd9653ccd539741b555fb0a46b61558b301d4110412b5bc28b5e3ea6cb5",
    "camera.png": "b0793d2adda0fa6ae899c03989482bff9a42d3d5690fc7e3648f2795d730c23a",
    "coffee.png": "cc02f8ca188b167c775a7101b5d767d1e71792cf762c33d6fa15a4599b5a8de7",
    "rocket.jpg": "c2dd0de7c538df8d111e479619b129464d0269d0ae5fd18ca91d33a7fdfea95c",
}


def probes():
    for name, digest in PHOTOS.items():
        path = ROOT / name
        if not path.exists():
            url = (
                "https://raw.githubusercontent.com/scikit-image/scikit-image/v0.25.2/skimage/data/"
                + name
            )
            subprocess.run(["curl", "-fsSL", "-o", str(path), url], check=True)
        if sha(path.read_bytes()) != digest:
            raise ValueError("Changed probe")
        yield name, ImageOps.fit(Image.open(path).convert("RGB"), (256, 256))
    for name in ("after-home", "after-mission", "after-c2pa", "after-compare"):
        yield (
            name,
            ImageOps.fit(
                Image.open(Path("docs/images") / (name + ".jpg")).convert("RGB"),
                (512, 512),
            ),
        )
    doc = Image.new("RGB", (256, 256), "white")
    draw = ImageDraw.Draw(doc)
    for j in range(10):
        draw.text(
            (12, 18 + j * 21), f"Record {j + 1}   Field check    Complete", fill="black"
        )
    yield "generated document", doc
    yield "constant", Image.new("RGB", (128, 128), "gray")
    rng = np.random.default_rng(SEED)
    for j in range(4):
        yield (
            f"noise {j}",
            Image.fromarray(rng.integers(0, 256, (128, 128, 3), dtype=np.uint8)),
        )


def stress(session, info, name):
    rows = read(ROOT / (name + "-locked.json"))
    y = np.array([r["label"] for r in rows])
    original = np.array(read(ROOT / (name + "-logits.json"))).argmax(1)

    def stats(call):
        return {
            "n": len(call),
            "correct": int((call == y).sum()),
            "flips": int((call != original).sum()),
            "lost": int(((call != y) & (original == y)).sum()),
            "gained": int(((call == y) & (original != y)).sum()),
        }

    def jpeg(im):
        f = io.BytesIO()
        im.save(f, "JPEG", quality=60)
        return Image.open(io.BytesIO(f.getvalue()))

    tests = {
        "jpeg60": jpeg,
        "8m_center_only": lambda im: im.crop((32, 32, 96, 96)),
        "1m_per_pixel": lambda im: im.resize((16, 16), Image.Resampling.BOX),
    }
    result = {}
    for key, change in tests.items():
        z = np.concatenate(
            [
                predict(session, "v3", (change(chip(r)) for r in rows[i : i + 16]))
                for i in range(0, len(rows), 16)
            ]
        )
        conf = softmax(z.astype(float) / info["temperature"], axis=1).max(1)
        result[key] = stats(z.argmax(1)) | {
            "above_90": int((conf >= 0.90).sum()),
            "wrong_at_90": int(((conf >= 0.90) & (z.argmax(1) != y)).sum()),
        }
    return result


def main():
    session, info = load("v3")
    verify(read(DOCS / "lock.json"), info)
    out = {name: stress(session, info, name) for name in ("visual", "survey")}
    out["field_probes"] = {}
    for row in read(ROOT / "fields.json"):
        if row["key"] in {"fields-03", "fields-05", "fields-10"}:
            continue  # black border or visible roof
        result = local_predict(chip(row), "v3", orthophoto_gsd_m=0.125)
        out["field_probes"][row["key"]] = {
            "decision": result["decision"],
            "score": max(result["scores"].values()),
            "sha": row["sha"],
        }
    out["unsupported"] = {}
    for key, im in probes():
        z = predict(session, "v3", [im])[0]
        p = softmax(z / info["temperature"])
        previous = (
            im.width == im.height
            and im.width >= 128
            and np.asarray(im).std(axis=(0, 1)).max() >= 2
        )
        out["unsupported"][key] = {
            "default_after_gate": local_predict(im, "v3")["decision"],
            "raw_rgb": sha(im.tobytes()),
            "call": CLASSES[p.argmax()],
            "score": float(p.max()),
            "accepted_pre_gate": bool(previous and p.max() >= info["threshold"]),
        }
    write(DOCS / "diagnostics.json", out)


if __name__ == "__main__":
    main()
