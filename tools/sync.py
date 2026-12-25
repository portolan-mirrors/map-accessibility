#!/usr/bin/env python3
"""Detect changes in MAP's accessibility surfaces and rebuild what they touch.

1. Read the state the catalog was built from: the published
   ``sync/state.json`` (``--from-published``, as CI does) or the local
   ``work/state/state.json``.
2. Read MAP's project page and, per surface, the CSW record and WCS coverage
   description (tools/upstream.py): 13 small requests, one at a time.
3. With no changed metadata hash, no new surface, no stale picture,
   thumbnail or recipe output, and neither ``--full`` nor ``--force``, stop:
   nothing is downloaded or rebuilt.
4. Otherwise download the six zips one at a time (or read them from
   ``--zips DIR``) and hash each GeoTIFF. Only a surface whose GeoTIFF changed
   is converted to a COG again (tools/convert.py) and gets a new picture
   (tools/make_overview.py), village value and recipe output; a thumbnail is
   redrawn when its collection's default picture or frame changed. Then the
   tree is rebuilt (tools/build_catalog.py).

A derivative that is stale while its COG is not on disk (a CI run after a
palette change) is drawn from the published COG, downloaded and checked
against its MD5.

Every zip is also downloaded and hashed when the metadata is unchanged
(``--full``), and whenever the state's ``full_checked`` date is before the
start of the current quarter, so a quarterly check that fails is retried by
the next run until one completes. A completed check records its date; when it
found nothing else, only the state changes and nothing is rebuilt. A run
from ``--zips`` never completes a full check.
``--force`` also reconverts every surface and redraws every derivative.

Writes ``work/sync/summary.json`` and, under GitHub Actions, the step outputs
``changed=true|false`` (the tree was rebuilt) and ``state_changed=true|false``
(the state must be published).

    python tools/sync.py --zips work/src    # first build, from zips already on disk
    python tools/sync.py --from-published   # CI, weekly
    python tools/sync.py --from-published --full
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_catalog as bc  # noqa: E402
import convert  # noqa: E402
import make_overview  # noqa: E402
import make_thumbnail  # noqa: E402
import palettes  # noqa: E402
import upstream  # noqa: E402

WORK = ROOT / "work"
SRC = WORK / "src"
EXTRACT = WORK / "extract"
DATA = WORK / "data"
SUMMARY = WORK / "sync" / "summary.json"


def published_state() -> dict:
    """The state the published catalog was built from; {} before the first publish."""
    url = f"{bc.PUBLIC}/sync/state.json"
    try:
        return json.loads(urllib.request.urlopen(url, timeout=120).read())
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            print(f"{url}: not published yet; starting from an empty state")
            return {}
        raise SystemExit(f"{url}: HTTP {exc.code}") from exc


def fetch(key: str, md5: str) -> Path:
    """A published file under DATA, downloaded once and checked against its MD5."""
    dest = DATA / key
    if dest.exists() and bc.md5_file(dest) == md5:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.part")
    with urllib.request.urlopen(f"{bc.PUBLIC}/{key}", timeout=600) as resp, tmp.open("wb") as out:
        while chunk := resp.read(1 << 22):
            out.write(chunk)
    if bc.md5_file(tmp) != md5:
        raise SystemExit(f"{key}: the published copy does not match the state's MD5")
    tmp.replace(dest)
    return dest


def local_cog(s: dict, rec: dict) -> Path:
    return fetch(bc.data_key(s), rec["cog"]["md5"])


def village_value(path: Path, md5: str) -> dict:
    import rasterio
    v = bc.village()
    with rasterio.open(path) as ds:
        value = float(next(ds.sample([(v["lon"], v["lat"])]))[0])
    return {"value": value, "cog_md5": md5}


def quarter_start(day: dt.date) -> dt.date:
    return dt.date(day.year, 3 * ((day.month - 1) // 3) + 1, 1)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--from-published", action="store_true")
    ap.add_argument("--full", action="store_true", help="hash every zip even if unchanged")
    ap.add_argument("--force", action="store_true", help="reconvert and redraw everything")
    ap.add_argument("--zips", type=Path, help="read the zips from here instead of MAP")
    ap.add_argument("--keep", action="store_true", help="keep zips and extracted GeoTIFFs")
    args = ap.parse_args()

    if args.from_published:
        prev = published_state()
    elif bc.STATE_FILE.exists():
        prev = json.loads(bc.STATE_FILE.read_text())
    else:
        prev = {}
    surfaces = bc.surfaces()
    resources = [s["resource"] for s in surfaces]
    page = upstream.page_resources()
    gone = sorted(set(resources) - set(page))
    if gone:
        raise SystemExit(f"MAP's project page no longer links {gone}; decide whether the "
                         "surfaces go, then edit tools/surfaces.json")
    meta = upstream.metadata(resources)
    state = copy.deepcopy(prev) if prev else {}
    state.setdefault("synced", None)
    state.setdefault("surfaces", {})
    state.setdefault("thumbnails", {})
    state.setdefault("village", {})
    state.setdefault("recipes", {})
    state.pop("friction_box", None)
    state["metadata"] = meta
    state["page"] = page
    meta_changed = sorted(r for r in resources if prev.get("metadata", {}).get(r) != meta[r])
    new = sorted(s["id"] for s in surfaces if s["id"] not in prev.get("surfaces", {}))

    today = dt.datetime.now(dt.timezone.utc).date()
    full_due = prev.get("full_checked", "") < quarter_start(today).isoformat()
    converted: list[str] = []
    checked: list[str] = []
    if args.force or args.full or full_due or meta_changed or new:
        for s in surfaces:
            if args.zips:
                info = upstream.extract(args.zips / f"{s['resource']}.zip", EXTRACT)
            else:
                info = upstream.download(s["resource"], SRC, EXTRACT)
            checked.append(s["id"])
            path = Path(info.pop("path"))
            old = prev.get("surfaces", {}).get(s["id"])
            if old and old["source"]["sha256"] == info["sha256"] and not args.force:
                print(f"{s['id']}: GeoTIFF unchanged ({info['sha256'][:12]})")
            else:
                print(f"{s['id']}: converting {path.name}")
                info["header"] = convert.describe_source(path)
                cog = convert.convert(path, DATA / bc.data_key(s))
                state["surfaces"][s["id"]] = {"source": info,
                                              "cog": dict(cog, source_sha256=info["sha256"])}
                converted.append(s["id"])
            if not args.keep:
                path.unlink(missing_ok=True)
                if not args.zips:
                    (SRC / f"{s['resource']}.zip").unlink(missing_ok=True)

    redrawn, recomputed = [], []
    for s in surfaces:
        rec = state["surfaces"].get(s["id"])
        if rec is None:
            raise SystemExit(f"{s['id']}: no record; run with --full")
        ov = rec.get("overview", {})
        mask = bc.mask_of(s)
        mask_md5 = state["surfaces"][mask["id"]]["cog"]["md5"] if mask else None
        if args.force or s["id"] in converted or ov.get("cog_md5") != rec["cog"]["md5"] \
                or ov.get("mask_md5") != mask_md5 \
                or ov.get("definition") != palettes.digest(s["collection"]):
            mask_path = local_cog(mask, state["surfaces"][mask["id"]]) if mask else None
            ov = make_overview.build(local_cog(s, rec), DATA / bc.overview_key(s), s["collection"],
                                     mask_path)
            rec["overview"] = dict(ov, cog_md5=rec["cog"]["md5"], mask_md5=mask_md5)
            redrawn.append(s["id"])
        if s["collection"] == "travel-time":
            v = state["village"].get(s["id"], {})
            if args.force or v.get("cog_md5") != rec["cog"]["md5"]:
                state["village"][s["id"]] = village_value(local_cog(s, rec), rec["cog"]["md5"])
                recomputed.append(f"village/{s['id']}")
    for c in bc.collections():
        members = sorted(bc.surfaces(c["id"]), key=lambda x: x["id"])
        md5s = {m["id"]: state["surfaces"][m["id"]]["cog"]["md5"] for m in members}
        if args.force or state["recipes"].get(c["id"], {}).get("cog_md5s") != md5s:
            lines = [bc.recipe_line(c["id"], m["id"], str(local_cog(m, state["surfaces"][m["id"]])))
                     for m in members]
            state["recipes"][c["id"]] = {"lines": lines, "cog_md5s": md5s}
            recomputed.append(f"recipe/{c['id']}")

    for c in bc.collections():
        d = next(s for s in surfaces if s["id"] == c["default"])
        ov = state["surfaces"][d["id"]]["overview"]
        th = state["thumbnails"].get(c["id"], {})
        thumb = bc.CATALOG / c["id"] / "thumbnail.png"
        if args.force or th.get("overview_md5") != ov["md5"] or th.get("frame") != c["frame"][:3] \
                or not thumb.exists() or bc.md5_file(thumb) != th.get("md5"):
            picture = fetch(bc.overview_key(d), ov["md5"])
            make_thumbnail.render(picture, thumb, *c["frame"][:3])
            state["thumbnails"][c["id"]] = {"size": thumb.stat().st_size,
                                            "md5": bc.md5_file(thumb),
                                            "overview_md5": ov["md5"], "frame": c["frame"][:3]}
            redrawn.append(f"thumbnail/{c['id']}")

    unmirrored = sorted(set(page) - set(resources))
    # Only a run that downloaded every GeoTIFF from MAP completes a full check:
    # zips kept from an earlier run (--zips) may be out of date.
    if not args.zips and len(checked) == len(surfaces):
        state["full_checked"] = today.isoformat()
    changed = bool(meta_changed or converted or redrawn or recomputed or not prev)
    state_changed = changed or state.get("full_checked") != prev.get("full_checked")
    summary = {"metadata_changed": meta_changed, "new_surfaces": new, "full_due": full_due,
               "checked": checked,
               "converted": converted, "redrawn": redrawn, "recomputed": recomputed,
               "unmirrored_resources": unmirrored, "changed": changed,
               "state_changed": state_changed}
    SUMMARY.parent.mkdir(parents=True, exist_ok=True)
    SUMMARY.write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    bc.STATE_DIR.mkdir(parents=True, exist_ok=True)
    if not changed:
        print("no change upstream; nothing rebuilt")
        keep = dict(prev, full_checked=state["full_checked"]) if state_changed else prev
        bc.STATE_FILE.write_text(json.dumps(keep, indent=1, sort_keys=True) + "\n")
    else:
        state["synced"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        bc.STATE_FILE.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n")
        bc.build()
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            out.write(f"changed={'true' if changed else 'false'}\n")
            out.write(f"state_changed={'true' if state_changed else 'false'}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
