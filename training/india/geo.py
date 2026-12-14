"""Metric north-up patch extraction from full-resolution RGB GeoTIFFs."""

import math

import numpy as np
from rasterio import Affine, band
from rasterio.warp import Resampling, reproject, transform, transform_bounds


def grid(src):
    if (
        not src.crs
        or [c.name for c in src.colorinterp[:3]] != ["red", "green", "blue"]
        or set(src.dtypes[:3]) != {"uint8"}
    ):
        raise ValueError("Unreferenced or non-RGB raster")
    t = src.transform
    if t.b or t.d or t.a <= 0 or t.e >= 0:
        raise ValueError("Unexpected orientation")
    x, y = t * (src.width / 2, src.height / 2)
    (lon,), (lat,) = transform(src.crs, 4326, [x], [y])
    if not (68 < lon < 98 and 7 < lat < 36):
        raise ValueError("Outside study bounds")
    utm = 32631 + math.floor(lon / 6)
    xx, yy = transform(src.crs, utm, [x, x + t.a, x], [y, y, y + t.e])
    gsd = [math.hypot(xx[i] - xx[0], yy[i] - yy[0]) for i in (1, 2)]
    if not 0 < min(gsd) <= max(gsd) <= 0.125:
        raise ValueError("Insufficient native detail")
    return utm, transform_bounds(src.crs, utm, *src.bounds), gsd


def window(x, y):
    return Affine(0.125, 0, x - 8, 0, -0.125, y + 8)


def extract(src, crs, affine, h=128, w=128):
    rgb = np.zeros((3, h, w), dtype=np.uint8)
    reproject(
        band(src, [1, 2, 3]),
        rgb,
        dst_crs=crs,
        dst_transform=affine,
        resampling=Resampling.average,
    )
    return rgb.transpose(1, 2, 0)
