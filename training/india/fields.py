"""Out-of-taxonomy agricultural landscape probes, no assigned truths."""

from training.data import sha

from . import DOCS, ROOT, read
from .prepare import collect, review

if __name__ == "__main__":
    src = ROOT / "a553c.tif"
    if sha(src.read_bytes()) != read(DOCS / "sources.json")["a553c"]["sha256"]:
        raise ValueError("Unexpected parent")
    centers = [
        (665, 616),
        (643, 618),
        (627, 614),
        (620, 598),
        (627, 580),
        (654, 566),
        (675, 587),
        (697, 276),
        (717, 273),
        (730, 288),
        (709, 293),
        (723, 266),
    ]
    # Placeholders only for display, never used for accuracy or submitted to freeze.
    samples = list(
        collect("fields", src, "Imphal", [(x, y, None, None) for x, y in centers])
    )
    review("fields", samples)
