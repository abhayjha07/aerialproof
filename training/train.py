"""Resume the M4 experiment at the last complete epoch. No test data loaded here."""

import argparse
import io
import json
import math
import os
import platform
import random
import re
import resource
import subprocess
import time

import numpy as np
import torch
from PIL import Image, ImageEnhance
from torch import nn
from torch.utils.data import DataLoader, Dataset
from torchvision.models import MobileNet_V3_Small_Weights, mobilenet_v3_small

from cli.scene_metrics import summarize
from training.data import CLASSES, ROOT, SEED, manifest, read, sha, write
from training.sites_v3 import ARMS, EFFICIENT_SHA, MODELS

CONFIG = {
    "seed": SEED,
    "batch": 16,
    "workers": 2,
    "size": 224,
    "mean": [0.485, 0.456, 0.406],
    "std": [0.229, 0.224, 0.225],
    "frozen_epochs": 3,
    "epochs": 13,
    "patience": 3,
    "weight_decay": 0.01,
    "head_lr": 0.001,
    "tune_lr": 0.0002,
    "backbone_lr": 0.00004,
    "classes": list(CLASSES),
    "weights": "IMAGENET1K_V1",
    "weight_sha": "047dcff4addef86ea5bc2eff13c9614dc11f47ab1160d0a71a25e7db994f4e1f",
}


def preprocess(im, rng=None):
    im = im.convert("RGB")
    if rng is not None:
        if rng.random() < 0.5:
            im = im.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        if rng.random() < 0.5:
            im = im.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        im = im.rotate(90 * rng.randrange(4))
        im = ImageEnhance.Brightness(im).enhance(rng.uniform(0.87, 1.13))
        im = ImageEnhance.Contrast(im).enhance(rng.uniform(0.88, 1.12))
        if rng.random() < 0.2:
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=rng.randint(82, 97))
            im = Image.open(io.BytesIO(buf.getvalue())).convert("RGB")
        if rng.random() < 0.2:
            side = rng.randint(50, 63)
            im = im.resize((side, side), Image.Resampling.BILINEAR)
    arr = np.array(im.resize((224, 224), Image.Resampling.BILINEAR), dtype=np.float32)
    arr /= 255
    arr -= np.array(CONFIG["mean"], np.float32)
    arr /= np.array(CONFIG["std"], np.float32)
    return torch.from_numpy(arr.transpose(2, 0, 1).copy())


class Tiles(Dataset):
    def __init__(self, rows, train=False, arm=None):
        self.arm = arm
        self.rows = rows
        self.train = train

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, key):
        epoch, index = key if isinstance(key, tuple) else (0, key)
        row = self.rows[index]
        rng = random.Random(f"{SEED}-{epoch}-{index}") if self.train else None
        if self.arm:
            from training.data_v3 import chip

            im = chip(row, self.arm == "D")
        else:
            im = read(row)
        return preprocess(im, rng), row["label"]


class EpochOrder:
    def __init__(self, n):
        self.n, self.epoch = n, 0

    def __iter__(self):
        order = list(range(self.n))
        random.Random(SEED + self.epoch).shuffle(order)
        return iter((self.epoch, i) for i in order)

    def __len__(self):
        return self.n


def model(pretrained=False, arm=None):
    torch.hub.set_dir(str(ROOT / "torch/hub"))
    if arm == "C":
        from torchvision.models import EfficientNet_B0_Weights, efficientnet_b0

        factory, preset, digest = (
            efficientnet_b0,
            EfficientNet_B0_Weights.IMAGENET1K_V1,
            EFFICIENT_SHA,
        )
    else:
        factory, preset, digest = (
            mobilenet_v3_small,
            MobileNet_V3_Small_Weights.IMAGENET1K_V1,
            CONFIG["weight_sha"],
        )
    weights = preset if pretrained else None
    if pretrained:
        path = ROOT / "torch/hub/checkpoints" / weights.url.split("/")[-1]
        if not path.exists():
            import certifi

            os.environ.setdefault("SSL_CERT_FILE", certifi.where())
            weights.get_state_dict(progress=False, check_hash=True)
        if sha(path.read_bytes()) != digest:
            raise ValueError("Unexpected ImageNet checkpoint")
    net = factory(weights=weights)
    net.classifier[-1] = nn.Linear(net.classifier[-1].in_features, 4)
    return net


def pressure(device):
    stats = {"peak_rss": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}
    if platform.system() == "Darwin":
        values = subprocess.check_output(
            ["sysctl", "-n", "kern.memorystatus_vm_pressure_level", "vm.swapusage"],
            text=True,
        )
        stats.update(
            pressure=int(values.splitlines()[0]),
            swap_mb=float(re.search(r"used =\s*([0-9.]+)M", values)[1]),
        )
    if device == "mps":
        stats.update(
            driver_mb=round(torch.mps.driver_allocated_memory() / 2**20),
            tensor_mb=round(torch.mps.current_allocated_memory() / 2**20),
        )
    return stats


def guard(device):
    sample = pressure(device)
    while sample.get("pressure", 1) > 1:
        print("Pausing for system memory", sample, flush=True)
        if device == "mps":
            torch.mps.empty_cache()
        time.sleep(30)
        sample = pressure(device)
    return sample


def save(path, payload):
    tmp = path.with_suffix(".part")
    torch.save(payload, tmp)
    tmp.replace(path)


def run(pilot=False, cpu=False, arm=None):
    if arm and (pilot or arm not in ARMS):
        raise ValueError("Unknown experiment")
    out = ROOT / ("pilot" if pilot else "run")
    if arm:
        out = MODELS / arm
    out.mkdir(exist_ok=True, parents=True)
    cfg = CONFIG.copy()
    if arm:
        from training.data_v3 import inventory

        rows, digest = inventory()
        cfg.update(
            arm=arm,
            backbone="efficientnet_b0" if arm == "C" else "mobilenet_v3_small",
            footprint_m=16 if arm == "D" else 8,
            weighted=arm != "B",
        )
        if arm == "C":
            cfg["weight_sha"] = EFFICIENT_SHA
    elif pilot:
        raw = (ROOT / "pilot.json").read_bytes()
        rows, digest = json.loads(raw), sha(raw)
        names = sorted({r["town"] for r in rows})
        for row in rows:
            if row["town"] in names[: max(2, len(names) // 4)]:
                row["split"] = "validation"
        cfg.update(epochs=2, frozen_epochs=1)
    else:
        rows, digest = manifest()
    train, val = ([r for r in rows if r["split"] == s] for s in ("train", "validation"))
    device = "mps" if torch.backends.mps.is_available() and not cpu else "cpu"
    cfg.update(
        manifest=digest, device=device, torch=str(torch.__version__), pilot=pilot
    )
    torch.set_num_threads(3)
    if device == "mps":
        torch.mps.set_per_process_memory_fraction(0.55)
    random.seed(SEED)
    np.random.seed(SEED)
    torch.manual_seed(SEED)
    latest = out / "last.pt"
    net = model(not latest.exists(), arm).to(device)
    opt = torch.optim.AdamW(
        [
            {"params": net.classifier.parameters()},
            {"params": net.features.parameters()},
        ],
        weight_decay=cfg["weight_decay"],
    )
    history, best, batch = [], -1, cfg["batch"]
    if latest.exists():
        state = torch.load(latest, map_location="cpu", weights_only=True)
        if state["config"] != cfg:
            raise ValueError("Experiment changed. Use a separate run directory.")
        net.load_state_dict(state["model"])
        opt.load_state_dict(state["optimizer"])
        history, best, batch = state["history"], state["best"], state["next_batch"]
        if state["done"]:
            print("Already complete")
            return
    write(out / "config.json", cfg)
    counts = np.bincount([r["label"] for r in train], minlength=4)
    if min(counts) == 0:
        raise ValueError("Incomplete training labels")
    weights = torch.tensor(
        len(train) / (4 * counts), dtype=torch.float32, device=device
    )
    if arm == "B":
        weights = None
    order = EpochOrder(len(train))
    loaders = None
    print(device, counts, "validation", len(val), "start", len(history), flush=True)
    for e in range(len(history), cfg["epochs"]):
        before = guard(device)
        start = time.monotonic()
        order.epoch = e
        torch.manual_seed(SEED + e)
        if device == "mps":
            torch.mps.manual_seed(SEED + e)
        if loaders is None:
            loaders = (
                DataLoader(
                    Tiles(train, True, arm),
                    batch_size=batch,
                    sampler=order,
                    num_workers=cfg["workers"],
                    persistent_workers=True,
                    prefetch_factor=2,
                    generator=torch.Generator().manual_seed(SEED),
                ),
                DataLoader(Tiles(val, arm=arm), batch_size=batch, num_workers=0),
            )
        tune = e - cfg["frozen_epochs"]
        depth = 0 if tune < 0 else (3 if tune < 2 else 6)
        if arm == "C" and depth:
            # EfficientNet features are stages, versus individual MobileNet blocks.
            depth = 2 if tune < 2 else 3
        net.features.requires_grad_(False)
        if depth:
            net.features[-depth:].requires_grad_(True)
        phase = e if tune < 0 else tune
        length = (
            cfg["frozen_epochs"] if tune < 0 else cfg["epochs"] - cfg["frozen_epochs"]
        )
        scale = 0.1 + 0.9 * (1 + math.cos(math.pi * phase / length)) / 2
        lr = [
            (cfg["tune_lr"] if depth else cfg["head_lr"]) * scale,
            cfg["backbone_lr"] * scale if depth else 0,
        ]
        for g, rate in zip(opt.param_groups, lr):
            g["lr"] = rate
        net.eval()
        net.classifier.train()  # preserve BN running statistics even when fine-tuning
        scores, labels, monitor = [], [], [before]
        for i, (x, y) in enumerate(loaders[0]):
            opt.zero_grad(set_to_none=True)
            z = net(x.to(device))
            loss = nn.functional.cross_entropy(z, y.to(device), weight=weights)
            loss.backward()
            opt.step()
            scores.append(z.detach())
            labels.append(y)
            if i % 60 == 0:
                monitor.append(guard(device))
        tr = summarize(torch.cat(labels).numpy(), torch.cat(scores).cpu().numpy())
        net.eval()
        with torch.no_grad():
            preds = torch.cat([net(x.to(device)) for x, _ in loaders[1]]).cpu().numpy()
        va = summarize([r["label"] for r in val], preds)
        monitor.append(guard(device))

        def compact(s):
            return {
                key: s[key]
                for key in (
                    "accuracy",
                    "macro_f1",
                    "balanced_accuracy",
                    "log_loss",
                    "ece",
                    "per_class",
                )
            }

        entry = {
            "epoch": e + 1,
            "depth": depth,
            "lr": lr,
            "batch": batch,
            "seconds": time.monotonic() - start,
            "train": compact(tr),
            "validation": compact(va),
            "memory": monitor,
        }
        if arm:
            towns = np.array([r["town"] for r in val])
            correct = preds.argmax(1) == np.array([r["label"] for r in val])
            entry["regions"] = {
                str(t): float(correct[towns == t].mean()) for t in np.unique(towns)
            }
        history.append(entry)
        if best < 0 or va["macro_f1"] > history[best]["validation"]["macro_f1"]:
            best = e
            save(out / f"epoch-{e + 1}.pt", net.state_dict())
        done = e + 1 == cfg["epochs"] or (tune >= 2 and e - best >= cfg["patience"])
        if batch > 4 and (
            max(s.get("driver_mb", 0) for s in monitor) > 4608
            or monitor[-1].get("swap_mb", 0) - before.get("swap_mb", 0) > 256
        ):
            batch //= 2
            loaders = None
        save(
            latest,
            {
                "config": cfg,
                "model": net.state_dict(),
                "optimizer": opt.state_dict(),
                "history": history,
                "best": best,
                "next_batch": batch,
                "done": done,
            },
        )
        write(out / "history.json", history)
        print(
            e + 1,
            round(entry["seconds"], 1),
            tr["accuracy"],
            va["accuracy"],
            va["macro_f1"],
            "best",
            best + 1,
            monitor[-1],
            flush=True,
        )
        if done:
            break


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--pilot", action="store_true")
    parser.add_argument("--cpu", action="store_true")
    parser.add_argument("--arm", choices=ARMS)
    args = parser.parse_args()
    run(args.pilot, args.cpu, args.arm)
