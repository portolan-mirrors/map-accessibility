#!/usr/bin/env python3
"""The generated tree is complete and agrees with the state.

Run after tools/build_catalog.py (CI builds the tree from the published state
first). Fails when a collection that has items has no items.parquet, when the
parquet lacks a stac-geoparquet column (stac_version, assets, bbox, geometry),
or when the state, the item files, the item links and the parquet rows
disagree. A collection whose data sits at collection level, with no items
(PORTO-CORE-017, rashid PTL-COL-001), needs no index: this catalog has none,
but the test allows it. Also checks every data asset's size and MD5 against
the state, that every render draws the item's picture, and
that state_problems() refuses a stale picture.
"""
import copy
import json
import sys
from pathlib import Path

import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import build_catalog as bc  # noqa: E402
import make_overview  # noqa: E402
import numpy as np  # noqa: E402
import palettes  # noqa: E402
import preflight  # noqa: E402

REQUIRED = {"id", "stac_version", "assets", "bbox", "geometry", "collection", "links"}
failures = []
state = json.loads(bc.STATE_FILE.read_text())
root = json.loads((bc.CATALOG / "catalog.json").read_text())
children = [link["href"] for link in root["links"] if link["rel"] == "child"]
if len(children) != len(bc.collections()):
    failures.append(f"the root has {len(children)} collections, expected {len(bc.collections())}")


def check_render(where: str, render: dict, item: dict, rec: dict) -> None:
    """The render draws the item's picture, and the picture is the one in the state."""
    if render.get("assets") != ["visual"] or "colormap" in render:
        failures.append(f"{where}: the render does not draw the visual asset alone")
    v = item["assets"].get("visual")
    if not v:
        failures.append(f"{where}: no visual asset")
        return
    if (v["file:size"], v["file:checksum"]) != (rec["overview"]["size"],
                                                "d50110" + rec["overview"]["md5"]):
        failures.append(f"{where}: the visual asset differs from the state's picture")
    if v["href"] != f"../overview-{item['id']}.tif":
        failures.append(f"{where}: visual href {v['href']}")
    if len(v.get("map:legend", [])) != len(palettes.classes(item["collection"])):
        failures.append(f"{where}: the picture's legend does not list every class")


for href in children:
    cpath = (bc.CATALOG / href).resolve()
    cdir = cpath.parent
    coll = json.loads(cpath.read_text())
    cid = coll["id"]
    item_files = sorted(p for p in cdir.glob("*/*.json") if p.stem == p.parent.name)
    linked = [(cdir / link["href"]).resolve() for link in coll["links"] if link["rel"] == "item"]
    if not item_files:
        if (cdir / "items.parquet").exists():
            failures.append(f"{cid}: items.parquet without items")
        print(f"ok  {cid}: collection-level data, no items, no index needed")
        continue
    parquet = cdir / "items.parquet"
    if not parquet.exists():
        failures.append(f"{cid}: items.parquet is missing")
        continue
    if coll["assets"].get("items", {}).get("roles") != ["collection-mirror"]:
        failures.append(f"{cid}: no collection-mirror asset for items.parquet")
    table = pq.read_table(parquet)
    missing = REQUIRED - set(table.column_names)
    if missing:
        failures.append(f"{cid}: items.parquet lacks {sorted(missing)}")
    ids = table.column("id").to_pylist()
    if sorted(ids) != sorted(p.stem for p in item_files) or len(set(ids)) != len(ids):
        failures.append(f"{cid}: parquet rows and item files differ")
    if sorted(linked) != sorted(p.resolve() for p in item_files):
        failures.append(f"{cid}: the item links do not resolve to exactly the item files")
    if sorted(ids) != sorted(s["id"] for s in bc.surfaces(cid)):
        failures.append(f"{cid}: the items are not the surfaces tools/surfaces.json lists")
    defaults = [k for k, a in coll["assets"].items() if "default" in a.get("roles", [])]
    visuals = [k for k, a in coll["assets"].items() if "visual" in a.get("roles", [])]
    if len(defaults) != 1 or len(visuals) != 1:
        failures.append(f"{cid}: {len(defaults)} default styles, {len(visuals)} visual assets")
    for p in item_files:
        item = json.loads(p.read_text())
        rec = state["surfaces"][item["id"]]
        a = item["assets"]["data"]
        if (a["file:size"], a["file:checksum"]) != (rec["cog"]["size"], "d50110" + rec["cog"]["md5"]):
            failures.append(f"{cid}: {item['id']} data asset size or checksum differs from the state")
        if a["href"] != f"./{item['id']}.tif":
            failures.append(f"{cid}: {item['id']} data href {a['href']}")
        for name, r in item["properties"]["renders"].items():
            check_render(f"{item['id']}/{name}", r, item, rec)
        if not item["properties"].get("sci:doi") or not item["properties"].get("sci:citation"):
            failures.append(f"{cid}: {item['id']} has no source paper")

# The palettes partition the value range, and the class labels are distinct.
for name in palettes.config()["palettes"]:
    cl = palettes.classes(name)
    if any(a["max"] != b["min"] for a, b in zip(cl, cl[1:])):
        failures.append(f"palette {name}: classes are not contiguous")
    if len({c["label"] for c in cl}) != len(cl) or len({c["color"] for c in cl}) != len(cl):
        failures.append(f"palette {name}: repeated labels or colours")

# Classes are lower-inclusive at the edges as a float32 raster stores them,
# and nodata, negative and NaN pixels are transparent.
for name in palettes.config()["palettes"]:
    cl = palettes.classes(name)
    v = np.array([c["min"] for c in cl] + [-9999, -1, np.nan], np.float32)
    got = make_overview.classify(v, -9999, cl).tolist()
    if got != list(range(1, len(cl) + 1)) + [0, 0, 0]:
        failures.append(f"palette {name}: classify puts the class edges in {got}")

# state_problems refuses a picture drawn from another COG.
bad = copy.deepcopy(state)
first = bc.surfaces()[0]["id"]
bad["surfaces"][first]["overview"]["cog_md5"] = "0" * 32
if not any("picture was drawn from another COG" in p for p in bc.state_problems(bad)):
    failures.append("state_problems accepts a stale picture")

# publish.py's preflight passes on a runner that holds none of the data: the
# pictures and COGs are uploaded by upload_data.py, from the data dir.
found = preflight.problems(bc.CATALOG, bc.STATE_DIR, ROOT / "work" / "no-such-data-dir")
if found:
    failures.append(f"preflight refuses a tree without local data: {found}")

if failures:
    print("\n".join(f"FAIL {f}" for f in failures))
    sys.exit(1)
print(f"OK: {len(children)} collections, items and indexes agree with the state")
