"""Build a surface's picture: a classed RGBA COG at the data's full resolution.

Each pixel of the surface's data COG is put into the classes of its palette
(tools/palettes.py: MAP's own colour ramp, lower-inclusive class breaks) and
written as an 8-bit RGBA COG on the same 30 arc-second grid, with internal
overviews, so a map shows the classes from the whole world down to single
pixels. Nodata is transparent. With a mask raster on the same grid, every
pixel the mask has no data for is transparent too: the friction pictures use
their travel-time surface, so the oceans, which the friction surfaces give a
value, do not hide the basemap. Each band's statistics are embedded. The
file is read strip by strip, so memory stays under 1 GB.

    python tools/make_overview.py <data.tif> <out.tif> <palette> [<mask.tif>]
"""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
from pathlib import Path

import numpy as np
import rasterio
import rasterio.shutil
from rasterio.enums import ColorInterp
from rasterio.windows import Window

sys.path.insert(0, str(Path(__file__).resolve().parent))
import palettes  # noqa: E402

STRIP = 1024


class _null:
    def __enter__(self):
        return None

    def __exit__(self, *exc):
        return False


def lut(classes: list[dict]) -> np.ndarray:
    """Class index (1-based; 0 = transparent) to RGBA."""
    table = np.zeros((len(classes) + 1, 4), np.uint8)
    for i, c in enumerate(classes, 1):
        table[i] = (*palettes.hex_rgb(c["color"]), 255)
    return table


def classify(values: np.ndarray, nodata, classes: list[dict]) -> np.ndarray:
    edges = np.array([c["max"] for c in classes[:-1]], dtype="float64")
    if np.issubdtype(values.dtype, np.floating):
        # A float32 pixel equal to an edge must land in the class the edge
        # opens: compare with the edge as the raster stores it (0.02 in
        # float32 is just below 0.02 in float64).
        edges = edges.astype(values.dtype).astype("float64")
    v = values.astype("float64")
    cls = (np.digitize(v, edges, right=False) + 1).astype("uint8")
    bad = ~np.isfinite(v) | (v < 0)
    if nodata is not None:
        bad |= values == nodata
    cls[bad] = 0
    return cls


def build(src: Path, out: Path, palette: str, mask: Path | None = None) -> dict:
    classes = palettes.classes(palette)
    table = lut(classes)
    counts = np.zeros(len(classes) + 1, np.int64)
    sums = np.zeros(4, np.float64)
    sq = np.zeros(4, np.float64)
    mins = np.full(4, 255)
    maxs = np.zeros(4, np.int64)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".tmp-") as tmp:
        plain = Path(tmp) / "plain.tif"
        with rasterio.open(src) as ds, (rasterio.open(mask) if mask else _null()) as mk:
            if mk is not None and (mk.shape != ds.shape or mk.transform != ds.transform):
                raise SystemExit(f"{mask}: not on the grid of {src}")
            profile = dict(driver="GTiff", height=ds.height, width=ds.width, count=4,
                           dtype="uint8", crs=ds.crs, transform=ds.transform,
                           photometric="RGB", alpha="YES", tiled=True, blockxsize=512,
                           blockysize=512, compress="DEFLATE", bigtiff="IF_SAFER")
            with rasterio.open(plain, "w", **profile) as dst:
                dst.colorinterp = [ColorInterp.red, ColorInterp.green, ColorInterp.blue,
                                   ColorInterp.alpha]
                for row in range(0, ds.height, STRIP):
                    w = Window(0, row, ds.width, min(STRIP, ds.height - row))
                    cls = classify(ds.read(1, window=w), ds.nodata, classes)
                    if mk is not None:
                        cls[np.ma.getmaskarray(mk.read(1, window=w, masked=True))] = 0
                    counts += np.bincount(cls.ravel(), minlength=len(classes) + 1)
                    rgba = table[cls].transpose(2, 0, 1)
                    flat = rgba.reshape(4, -1).astype(np.float64)
                    sums += flat.sum(axis=1)
                    sq += (flat ** 2).sum(axis=1)
                    mins = np.minimum(mins, rgba.reshape(4, -1).min(axis=1))
                    maxs = np.maximum(maxs, rgba.reshape(4, -1).max(axis=1))
                    dst.write(rgba, window=w)
                n = ds.width * ds.height
                for i in range(4):
                    mean = sums[i] / n
                    dst.update_tags(i + 1, STATISTICS_MINIMUM=int(mins[i]),
                                    STATISTICS_MAXIMUM=int(maxs[i]),
                                    STATISTICS_MEAN=float(mean),
                                    STATISTICS_STDDEV=float(np.sqrt(max(sq[i] / n - mean ** 2, 0))),
                                    STATISTICS_VALID_PERCENT=100)
        if counts[1:].sum() < 0.01 * counts.sum():
            raise SystemExit(f"{src.name}: under 1% of the picture has data; check the source")
        rasterio.shutil.copy(str(plain), str(out), driver="COG", compress="DEFLATE",
                             overview_resampling="nearest", blocksize=512,
                             bigtiff="IF_SAFER", num_threads="ALL_CPUS")
    with rasterio.open(out) as ds:
        if ds.count != 4 or ds.colorinterp[3] != ColorInterp.alpha \
                or "STATISTICS_MEAN" not in ds.tags(1) or not ds.overviews(1):
            raise SystemExit(f"{out}: the bands, statistics or overviews did not survive the copy")
        b = ds.bounds
        shape = [ds.height, ds.width]
    h = hashlib.md5()
    with out.open("rb") as f:
        while chunk := f.read(1 << 22):
            h.update(chunk)
    return {"size": out.stat().st_size, "md5": h.hexdigest(), "shape": shape,
            "bbox": [b.left, b.bottom, b.right, b.top], "palette": palette,
            "definition": palettes.digest(palette),
            "class_counts": [int(c) for c in counts]}


if __name__ == "__main__":
    if len(sys.argv) not in (4, 5):
        raise SystemExit(__doc__)
    m = Path(sys.argv[4]) if len(sys.argv) == 5 else None
    print(json.dumps(build(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], m), indent=2))
