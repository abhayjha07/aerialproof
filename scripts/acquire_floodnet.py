"""Build a fixed evaluation-only subset without downloading the full ZIP."""
import hashlib
import io
import json
import random
import subprocess
import zipfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

from engine.dataset.floodnet import FLOODNET_CLASSES

REV = "c5ea256ffb7832d5ae78cda3f4b812521faf32c5"
URL = f"https://huggingface.co/datasets/torchgeo/floodnet/resolve/{REV}/floodnet.zip"
SIZE = 12835218313
PREFIX = "floodnet/Train/Labeled/Non-Flooded/"
ROOT = Path("dist/floodnet-v1")
SEED = 20261214
SIDE = 256
IDS = (2, 9, 4, 5)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fetch(name, start, size, digest=None):
    path = ROOT / "cache" / name
    if not 0 < size <= 12_000_000:
        raise ValueError("Unexpected range size")
    if not path.exists():
        data = subprocess.check_output([
            "curl", "-fsSL", "--retry", "3", "--max-time", "90", "--max-filesize", str(size),
            "--range", f"{start}-{start+size-1}", URL,
        ])
        if len(data) != size or (digest and sha(data) != digest):
            raise ValueError(f"Unexpected archive range for {name}")
        path.write_bytes(data)
    data = path.read_bytes()
    if len(data) != size or (digest and sha(data) != digest):
        raise ValueError(f"Invalid cached range {name}")
    return data


class Window(io.BytesIO):
    """Expose a small contiguous slice at its original ZIP64 offsets."""

    def __init__(self, data, offset):
        super().__init__(data)
        self.offset = offset

    def tell(self):
        return super().tell() + self.offset

    def seek(self, n, whence=0):
        return super().seek(n if whence else n-self.offset, whence) + self.offset


def candidates(mask):
    if mask.ndim != 2 or mask.max() >= len(FLOODNET_CLASSES):
        raise ValueError("Expected indexed FloodNet mask")
    h, w = mask.shape
    result = defaultdict(list)
    for y in range(0, h-SIDE+1, SIDE):
        for x in range(0, w-SIDE+1, SIDE):
            block = mask[y:y+SIDE, x:x+SIDE]
            label = int(block[SIDE//2, SIDE//2])
            if label in IDS:
                count = int(np.count_nonzero(block == label))
                if count >= SIDE**2 * .95:
                    result[label].append((x, y, count))
    return result


def select(archive):
    rng = random.Random(SEED)
    pool, sizes = {}, {}
    for name in sorted(archive.namelist()):
        if not name.startswith(PREFIX+"mask/") or not name.endswith("_lab.png"):
            continue
        frame = Path(name).stem.split("_")[0]
        with archive.open(name) as stream, Image.open(io.BytesIO(stream.read())) as image:
            sizes[frame] = image.size
            pool[frame] = candidates(np.asarray(image))
    if len(pool) != 347:
        raise ValueError("Unexpected frame inventory")
    # Round-robin over the four labels. No model, RGB values or predictions enter selection.
    selected = {}
    for label in IDS * 20:
        choices = [k for k in pool if k not in selected and pool[k].get(label)]
        if choices:
            frame = rng.choice(choices)
            selected[frame] = {k: rng.sample(v, min(2, len(v))) for k, v in pool[frame].items()}
    return selected, sizes


def main():
    (ROOT/"cache").mkdir(exist_ok=True, parents=True)
    tail = fetch("tail", SIZE-1500000, 1500000, "bfa9b2577e1d7d8113e22f9a03a25ec10cbcde3b026a3302aa946fdad4740249")
    masks = fetch("masks", 0, 6765255, "6f35f55de6e1f5501203af5bde3a99b4698cbf4c7acb97613306daa25d80b475")
    # ZipFile verifies each member CRC. Read the directory once, then use per-thread handles.
    with zipfile.ZipFile(Window(tail, SIZE-len(tail))) as archive:
        archive.fp = io.BytesIO(masks)
        selected, sizes = select(archive)
        members = {k: archive.getinfo(PREFIX+"image/"+k+".jpg") for k in selected}
    print("Selected", len(selected), "frames,", sum(m.compress_size for m in members.values()), "compressed bytes")

    def extract(frame):
        info = members[frame]
        chunk = fetch(frame, info.header_offset, info.compress_size+512)
        with zipfile.ZipFile(Window(tail, SIZE-len(tail))) as reader:
            reader.fp = Window(chunk, info.header_offset)
            raw = reader.read(info.filename)
        rows = []
        with Image.open(io.BytesIO(raw)) as image:
            if image.size != sizes[frame] or image.getexif().get(274, 1) != 1:
                return [], dict(sha256=sha(raw), excluded="ambiguous alignment", size=image.size, mask_size=sizes[frame], orientation=image.getexif().get(274,1))
            gps = bool(image.getexif().get_ifd(34753))
            for label, boxes in selected[frame].items():
                for x, y, count in boxes:
                    path = ROOT/f"{frame}-{x}-{y}.png"
                    image.crop((x, y, x+SIDE, y+SIDE)).convert("RGB").save(path)
                    rows.append(dict(path=path.name, sha256=sha(path.read_bytes()), label=FLOODNET_CLASSES[label],
                                     split="evaluation", group="harvey-2017", parent="floodnet/"+frame,
                                     group_evidence=f"One event, source frame {frame}",
                                     label_evidence=f"{frame}_lab.png ID {label}, {count}/65536 at ({x},{y})"))
        return rows, dict(sha256=sha(raw), gps_present=gps, size=sizes[frame])

    rows, sources = [], {}
    with ThreadPoolExecutor(max_workers=4) as executor:
        for key, (samples, source) in zip(selected, executor.map(extract, selected), strict=True):
            rows.extend(samples)
            sources[key] = source
    record = dict(schema_version=1, dataset="FloodNet Challenge non-flooded patches", version="ap-fn.v1/"+REV,
                  source=URL, license="https://cdla.dev/permissive-1-0/",
                  attribution="Rahnemoonfar et al. (2021), DOI 10.1109/ACCESS.2021.3090981, TorchGeo mirror",
                  exclusions={"non-flooded parents outside seeded selection":347-len(selected),
                              "ambiguous alignment":sum("excluded" in v for v in sources.values())}, samples=rows)
    for key, obj in (("manifest", record), ("parents", sources)):
        (ROOT/f"{key}.json").write_text(json.dumps(obj, indent=2, sort_keys=True)+"\n")
    print(Counter(row["label"] for row in rows), "GPS frames", sum(r.get("gps_present", False) for r in sources.values()))


if __name__ == "__main__":
    main()
