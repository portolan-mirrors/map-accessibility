"""Refuse to publish a catalog tree that is not complete and self-consistent.

tools/publish.py calls ``problems()`` before any upload, dry run included:

* the root is this catalog, and every directory under it is one of its
  children (or ``_assets``), so a collection staged locally but not built is
  not uploaded;
* the state is usable (tools/build_catalog.py ``state_problems``);
* every collection declares and has its ``items.parquet``, one row per item
  JSON, and every item link resolves;
* every local file a collection declares (index, styles, thumbnail) matches
  its declared size and MD5;
* every data COG and picture present under ``data_dir`` matches the MD5 the
  state and the catalog give it. A file that is absent is fine: it was
  published earlier and nothing is uploaded for it.

    python tools/preflight.py      # prints the problems, exits 1 if any
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

MULTIHASH = "d50110"


def md5_multihash(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as f:
        while chunk := f.read(1 << 22):
            h.update(chunk)
    return MULTIHASH + h.hexdigest()


def problems(base: Path, state_dir: Path | None = None, data_dir: Path | None = None) -> list[str]:
    import build_catalog as bc
    import pyarrow.parquet as pq

    out = []
    root_path = base / "catalog.json"
    if not root_path.exists():
        return [f"{root_path} is missing; run tools/build_catalog.py"]
    root = json.loads(root_path.read_text())
    if root.get("id") != "map-accessibility":
        out.append(f"the root catalog is {root.get('id')!r}, not 'map-accessibility'")
    children = [link["href"] for link in root.get("links", []) if link.get("rel") == "child"]
    if not children:
        out.append("the root catalog has no child collection; build the tree first")
    linked = {(base / href).resolve().parent for href in children}
    for d in sorted(p for p in base.iterdir() if p.is_dir() and not p.name.startswith(".")
                    and p.name != "_assets"):
        if d.resolve() not in linked:
            out.append(f"{d.name}/ is not a child of the root; rebuild the tree")
    state = None
    if state_dir is not None:
        state_path = state_dir / "state.json"
        if not state_path.exists():
            out.append(f"{state_path} is missing; run tools/sync.py or "
                       "tools/build_catalog.py --from-published")
        else:
            state = json.loads(state_path.read_text())
            out += [f"state: {p}" for p in bc.state_problems(state)]
    for href in children:
        cpath = (base / href).resolve()
        if not cpath.exists():
            out.append(f"child {href} is missing")
            continue
        cdir = cpath.parent
        coll = json.loads(cpath.read_text())
        cid = coll.get("id")
        assets = coll.get("assets") or {}
        items = [link for link in coll.get("links", []) if link.get("rel") == "item"]
        if not items:
            out.append(f"{cid}: no item links")
        if (assets.get("items") or {}).get("href") != "./items.parquet":
            out.append(f"{cid}: no items asset for ./items.parquet")
        elif not (cdir / "items.parquet").exists():
            out.append(f"{cid}: items.parquet is missing; build the tree first")
        elif pq.read_metadata(cdir / "items.parquet").num_rows != len(items):
            out.append(f"{cid}: items.parquet does not have one row per item link")
        for link in items:
            if not (cdir / link["href"]).exists():
                out.append(f"{cid}: item {link['href']} is missing; build the tree first")
        for key, asset in assets.items():
            href = asset.get("href") if isinstance(asset, dict) else None
            if not isinstance(href, str) or not href.strip():
                out.append(f"{cid}: the {key} asset has no usable href")
                continue
            local = (cdir / href).resolve()
            if not local.exists():
                if key.startswith("overview-") and data_dir is not None:
                    local = data_dir / cid / href.removeprefix("./")
                    if not local.exists():
                        continue
                else:
                    out.append(f"{cid}: {href} is missing")
                    continue
            if asset.get("file:size") is not None and asset["file:size"] != local.stat().st_size:
                out.append(f"{cid}: {href} is {local.stat().st_size} bytes, the collection "
                           f"declares {asset['file:size']}")
            elif asset.get("file:checksum") and asset["file:checksum"] != md5_multihash(local):
                out.append(f"{cid}: {href} does not match its declared file:checksum")
        for png in sorted(cdir.glob("*.png")) + sorted(cdir.glob("*.tif")):
            if not any((cdir / a.get("href", "")).resolve() == png.resolve()
                       for a in assets.values()):
                out.append(f"{cid}: {png.name} is on disk but no asset declares it")
    if state is not None and data_dir is not None and not out:
        for s in bc.surfaces():
            rec = state["surfaces"][s["id"]]
            for key, md5 in ((bc.data_key(s), rec["cog"]["md5"]),
                             (bc.overview_key(s), rec["overview"]["md5"])):
                p = data_dir / key
                if p.exists() and md5_multihash(p) != MULTIHASH + md5:
                    out.append(f"data: {key} does not match the state's MD5; rerun tools/sync.py")
    return out


def main() -> int:
    import publish
    cfg = publish.load_config()
    data = (ROOT / cfg["data_dir"]).resolve() if cfg.get("data_dir") else None
    found = problems(ROOT / "catalog", ROOT / "work" / "state", data)
    for p in found:
        print(f"FAIL {p}")
    if not found:
        print("preflight ok")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
