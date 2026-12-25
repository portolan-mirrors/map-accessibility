"""Convert one of MAP's GeoTIFFs to a lossless COG and describe it.

MAP's files are tiled GeoTIFFs (the state records each header): the 2015
cities surface is LZW in 128 px tiles with no overviews, the 2015 friction
surface a 4 GB uncompressed file in 256 px tiles, the 2019 surfaces DEFLATE in
512 px tiles; the five but the cities surface carry overviews of their own. The COG
keeps every pixel, the data type, the grid and the nodata value (the 2015
friction surface declares none, and the COG does not add one). It writes
DEFLATE with the predictor for the data type, 512 px tiles, overviews built
afresh from full resolution with AVERAGE (MAP's own are ignored) and
embedded band statistics (``gdal_translate -stats``, exact). Then every pixel
is read back from both files and compared, strip by strip, before the COG is
accepted.

Needs the GDAL command-line tools (gdalbuildvrt, gdal_translate), 3.8 or newer.

    python tools/convert.py <source.tif> <out.tif>
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import rasterio
from rasterio.windows import Window

STRIP = 2048


def md5_file(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as f:
        while chunk := f.read(1 << 22):
            h.update(chunk)
    return h.hexdigest()


def same_pixels(a_path: Path, b_path: Path) -> None:
    with rasterio.open(a_path) as a, rasterio.open(b_path) as b:
        if (a.width, a.height, a.count) != (b.width, b.height, b.count) \
                or a.transform != b.transform or a.crs != b.crs \
                or a.dtypes != b.dtypes or a.nodata != b.nodata:
            raise SystemExit(f"{b_path}: the grid, type or nodata differs from {a_path}")
        for row in range(0, a.height, STRIP):
            w = Window(0, row, a.width, min(STRIP, a.height - row))
            x, y = a.read(1, window=w), b.read(1, window=w)
            if not np.array_equal(x, y, equal_nan=np.issubdtype(x.dtype, np.floating)):
                raise SystemExit(f"{b_path}: pixels differ from {a_path} in rows {row}+")


def header(ds) -> dict:
    tags = ds.tags(ns="IMAGE_STRUCTURE")
    t = ds.transform
    return {
        "width": ds.width, "height": ds.height,
        "transform": [t.a, t.b, t.c, t.d, t.e, t.f],
        "crs": ds.crs.to_string() if ds.crs else None,
        "data_type": ds.dtypes[0], "nodata": ds.nodata,
        "layout": tags.get("LAYOUT"), "compression": tags.get("COMPRESSION"),
        "block": list(ds.block_shapes[0]), "overviews": ds.overviews(1),
    }


def describe_source(path: Path) -> dict:
    with rasterio.open(path) as ds:
        if ds.count != 1:
            raise SystemExit(f"{path.name}: {ds.count} bands, expected 1")
        return header(ds)


def convert(src: Path, out: Path) -> dict:
    out.parent.mkdir(parents=True, exist_ok=True)
    # A dotfile, so tools/upload_data.py never uploads a leftover.
    tmp = out.with_name(f".{out.name}.part")
    for stale in (tmp, Path(str(tmp) + ".aux.xml")):
        stale.unlink(missing_ok=True)
    with rasterio.open(src) as ds:
        floating = np.issubdtype(np.dtype(ds.dtypes[0]), np.floating)
    # MAP's 2015 friction GeoTIFF carries partial statistics of its own, which
    # gdal_translate would copy instead of computing exact ones. A VRT made by
    # gdalbuildvrt holds the grid, type and nodata but no band metadata.
    vrt = out.with_name(f".{out.name}.vrt")
    subprocess.run(["gdalbuildvrt", "-q", "-overwrite", str(vrt), str(src.resolve())], check=True)
    cmd = ["gdal_translate", "-q", "-of", "COG", "-stats",
           "-co", "COMPRESS=DEFLATE", "-co", f"PREDICTOR={'3' if floating else '2'}",
           "-co", "BLOCKSIZE=512", "-co", "OVERVIEW_RESAMPLING=AVERAGE",
           # Five of MAP's files carry overviews of their own; build new ones
           # from full resolution instead of copying them.
           "-co", "OVERVIEWS=IGNORE_EXISTING",
           "-co", "NUM_THREADS=ALL_CPUS", "-co", "BIGTIFF=IF_SAFER",
           str(vrt), str(tmp)]
    try:
        subprocess.run(cmd, check=True)
    finally:
        vrt.unlink(missing_ok=True)
    aux = Path(str(tmp) + ".aux.xml")
    if aux.exists():
        raise SystemExit(f"{aux}: the statistics went to a sidecar, not into the COG")
    same_pixels(src, tmp)
    with rasterio.open(tmp) as ds:
        h = header(ds)
        tags = ds.tags(1)
    if h["layout"] != "COG" or not h["overviews"]:
        raise SystemExit(f"{tmp}: not a COG with overviews: {h}")
    need = ("STATISTICS_MINIMUM", "STATISTICS_MAXIMUM", "STATISTICS_MEAN",
            "STATISTICS_STDDEV", "STATISTICS_VALID_PERCENT")
    if not all(k in tags for k in need):
        raise SystemExit(f"{tmp}: embedded statistics missing: {sorted(tags)}")
    stats = {k.removeprefix("STATISTICS_").lower(): float(tags[k]) for k in need}
    tmp.replace(out)
    return {"size": out.stat().st_size, "md5": md5_file(out), "header": h, "stats": stats}


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    print(json.dumps(convert(Path(sys.argv[1]), Path(sys.argv[2])), indent=2))
