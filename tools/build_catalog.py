#!/usr/bin/env python3
"""Generate the whole catalog tree from the sync state.

Reads ``work/state/state.json`` (MAP's metadata hashes, each surface's source
and COG records, the pictures, the thumbnails and the village values, all
written by tools/sync.py) and tools/surfaces.json (the collections, the
surfaces, the papers and MAP's colour ramps). Writes every STAC object, the
stac-geoparquet ``items.parquet`` of each collection, every README.md and
AGENTS.md, and the styles. Nothing under ``catalog/`` is hand-written. Item
JSON and ``items.parquet`` are git-ignored; the rest is tracked.

The build reads no network except with ``--from-published``, which first
replaces the local state with the one the published catalog was built from
(``sync/state.json`` in the bucket). Two builds from one state write the same
bytes.

    python tools/build_catalog.py                    # from work/state/state.json
    python tools/build_catalog.py --from-published   # from the bucket's state
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import palettes  # noqa: E402
from publish import load_config  # noqa: E402
from upstream import PAGE, wms_style_url  # noqa: E402

CATALOG = ROOT / "catalog"
STATE_DIR = ROOT / "work" / "state"
STATE_FILE = STATE_DIR / "state.json"

PUBLIC = load_config()["public_base"].rstrip("/")
HOSTING = "https://source.coop/portolan-mirrors/map-accessibility"
REPO = "https://github.com/portolan-mirrors/map-accessibility"
BROWSER = "https://browser.portolan-sdi.org/#/external/"
CONTACT = "nissim@radiant.earth"
SCHEMA = "https://schemas.portolan-sdi.org/portolan/v0.3.0/schema.json"
EXT = {
    "proj": "https://stac-extensions.github.io/projection/v2.0.0/schema.json",
    "file": "https://stac-extensions.github.io/file/v2.1.0/schema.json",
    "sci": "https://stac-extensions.github.io/scientific/v1.0.0/schema.json",
    "contacts": "https://stac-extensions.github.io/contacts/v1.0.0/schema.json",
    "item_assets": "https://stac-extensions.github.io/item-assets/v1.0.0/schema.json",
    "render": "https://stac-extensions.github.io/render/v2.0.0/schema.json",
}
COG = "image/tiff; application=geotiff; profile=cloud-optimized"
LICENSE = "CC-BY-3.0"
LICENSE_URL = "https://creativecommons.org/licenses/by/3.0/"
LICENSE_TITLE = "Creative Commons Attribution 3.0 Unported (CC BY 3.0)"
POLICY = "https://malariaatlas.org/open-access-policy/"
POLICY_QUOTE = ("Our maps are available to all users under the \u201cCreative Commons "
                "Attribution 3.0 Unported License\u201d and can be downloaded from this site. "
                "We ask that any use of these maps provides the correct citation.")
GEE = "https://developers.google.com/earth-engine/datasets/catalog/"
GEE_IDS = {"weiss2018": ["Oxford_MAP_accessibility_to_cities_2015_v1_0",
                         "Oxford_MAP_friction_surface_2015_v1_0"],
           "weiss2020": ["Oxford_MAP_accessibility_to_healthcare_2019",
                         "Oxford_MAP_friction_surface_2019"]}
ROOT_TITLE = "Malaria Atlas Project: travel time and friction surfaces"
GRID = "30 arc seconds (about 1 km at the equator)"
TOP_STATS = ("minimum", "maximum", "mean", "stddev", "valid_percent")


# ---------------------------------------------------------------- basics

def multihash(md5_hex: str) -> str:
    return "d50110" + md5_hex


def md5_file(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as f:
        while chunk := f.read(1 << 22):
            h.update(chunk)
    return h.hexdigest()


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.rstrip() + "\n")


def dump(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def browser(rel_json: str) -> str:
    return BROWSER + f"{PUBLIC}/{rel_json}".removeprefix("https://")


def nav_links(rel_json: str) -> list[dict]:
    return [
        {"rel": "alternate", "href": browser(rel_json), "type": "text/html",
         "title": "Open in the data browser"},
        {"rel": "vcs", "href": REPO, "type": "text/html", "title": "Source repository"},
        {"rel": "issues", "href": f"{REPO}/issues", "type": "text/html",
         "title": "Report a problem"},
        {"rel": "about", "href": HOSTING, "type": "text/html",
         "title": "Hosting repository on Source Cooperative"},
    ]


def nav_line(rel_json: str) -> str:
    return (f"[Open in data browser]({browser(rel_json)}) · [Source repository]({REPO}) · "
            f"[Report a problem]({REPO}/issues) · [Hosting repository]({HOSTING})")


def doc_links(readme: str, agents: str) -> list[dict]:
    return [
        {"rel": "describedby", "href": "./README.md", "type": "text/markdown", "title": readme},
        {"rel": "agents", "href": "./AGENTS.md", "type": "text/markdown", "title": agents},
    ]


def cfg() -> dict:
    return palettes.config()


def collections() -> list[dict]:
    return cfg()["collections"]


def surfaces(cid: str | None = None) -> list[dict]:
    return [s for s in cfg()["surfaces"] if cid is None or s["collection"] == cid]


def surface(sid: str) -> dict:
    return next(s for s in surfaces() if s["id"] == sid)


def mask_of(s: dict) -> dict | None:
    """The surface whose nodata masks this surface's picture, if any."""
    return next((m for m in surfaces() if m["id"] == s.get("mask")), None)


def paper(s: dict) -> dict:
    return cfg()["papers"][s["paper"]]


def coll_of(cid: str) -> dict:
    return next(c for c in collections() if c["id"] == cid)


def interval(year: int) -> tuple[str, str]:
    return f"{year}-01-01T00:00:00Z", f"{year}-12-31T23:59:59Z"


def data_key(s: dict) -> str:
    return f"{s['collection']}/{s['id']}/{s['id']}.tif"


def overview_key(s: dict) -> str:
    return f"{s['collection']}/overview-{s['id']}.tif"


def unit(s: dict) -> str:
    return cfg()["palettes"][s["collection"]]["unit"]


# ---------------------------------------------------------------- state

def state_problems(state) -> list[str]:
    """What makes a state unusable for a build or a publish."""
    if not isinstance(state, dict):
        return ["the state is not a JSON object"]
    out = [f"no {k}" for k in ("synced", "metadata", "surfaces", "thumbnails", "village",
                                "recipes") if k not in state]
    if out:
        return out
    for s in surfaces():
        rec = state["surfaces"].get(s["id"])
        if rec is None:
            out.append(f"{s['id']}: no surface record")
            continue
        if s["resource"] not in state["metadata"]:
            out.append(f"{s['id']}: no metadata record for {s['resource']}")
        for k in ("source", "cog", "overview"):
            if k not in rec:
                out.append(f"{s['id']}: no {k} record")
        if out:
            continue
        if rec["cog"].get("source_sha256") != rec["source"]["sha256"]:
            out.append(f"{s['id']}: the COG was converted from another source file")
        ov = rec["overview"]
        if ov.get("cog_md5") != rec["cog"]["md5"]:
            out.append(f"{s['id']}: the picture was drawn from another COG")
        mask = mask_of(s)
        want = state["surfaces"].get(mask["id"], {}).get("cog", {}).get("md5") if mask else None
        if ov.get("mask_md5") != want:
            out.append(f"{s['id']}: the picture was masked with another COG")
        if ov.get("definition") != palettes.digest(s["collection"]):
            out.append(f"{s['id']}: the palette changed since the picture was drawn")
        if s["collection"] == "travel-time":
            v = state["village"].get(s["id"])
            if not v or v.get("cog_md5") != rec["cog"]["md5"]:
                out.append(f"{s['id']}: no village value for the current COG")
    for c in collections():
        md5s = state["recipes"].get(c["id"], {}).get("cog_md5s", {})
        for s in surfaces(c["id"]):
            if md5s.get(s["id"]) != state["surfaces"].get(s["id"], {}).get("cog", {}).get("md5"):
                out.append(f"{s['id']}: the Kathmandu recipe output is for another COG")
    for c in collections():
        th = state["thumbnails"].get(c["id"])
        d = state["surfaces"].get(c["default"], {}).get("overview", {})
        if not th:
            out.append(f"{c['id']}: no thumbnail record")
        elif th.get("overview_md5") != d.get("md5") or th.get("frame") != c["frame"][:3]:
            out.append(f"{c['id']}: the thumbnail was rendered from another picture or frame")
        elif not (CATALOG / c["id"] / "thumbnail.png").exists() \
                or md5_file(CATALOG / c["id"] / "thumbnail.png") != th["md5"]:
            out.append(f"{c['id']}: catalog/{c['id']}/thumbnail.png does not match its record")
    return out


def download_published() -> None:
    url = f"{PUBLIC}/sync/state.json"
    try:
        data = urllib.request.urlopen(url, timeout=120).read()
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"{url}: HTTP {exc.code}") from exc
    found = state_problems(json.loads(data))
    if found:
        raise SystemExit(f"{url} is not a usable state: {found[:5]}")
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_bytes(data)


# ---------------------------------------------------------------- STAC

def grid_bbox(h: dict) -> list[float]:
    a, _, c, _, e, f = h["transform"]
    return [round(c, 9), round(f + e * h["height"], 9), round(c + a * h["width"], 9), round(f, 9)]


def legend(cid: str) -> list[dict]:
    return [{"color": c["color"], "label": c["label"]} for c in palettes.classes(cid)]


def what(s: dict) -> str:
    """One sentence on what a pixel value means."""
    if s["collection"] == "travel-time":
        target = "the nearest city" if s["target"] == "cities" else \
            "the nearest hospital or clinic"
        how = {"fastest": "by the fastest mode MAP's friction surface allows (roads, "
                          "railways, rivers, walking off-road)",
               "motorized": "with access to motorized transport",
               "walking": "on foot only, without motorized transport"}[s["mode"]]
        return f"minutes to travel from the pixel to {target}, {how}"
    how = {"fastest": "by the fastest mode in the pixel",
           "motorized": "with access to motorized transport",
           "walking": "on foot only (roads at 5 km/h, water at 1 km/h)"}[s["mode"]]
    return f"minutes needed to cross one metre of the pixel, {how}"


def colours(cid: str) -> str:
    """Whose colours a collection's pictures use, for the asset texts."""
    return ("MAP's colours" if cid == "travel-time" else
            "plasma colours, in MAP's direction (fast yellow, slow purple)")


def source_layout(src: dict) -> str:
    """MAP's GeoTIFF layout, from its recorded header."""
    ov = src.get("overviews") or []
    ovs = f"overviews at {', '.join(f'1/{f}' for f in ov)}" if ov else "no overviews"
    return f"{src['compression'] or 'uncompressed'} in {src['block'][0]} px tiles with {ovs}"


def render_for(s: dict) -> dict:
    """The render extension (v2.0.0) wants an object colormap keyed by integer
    pixel values, which a classed float surface cannot use. So the item
    renders its picture, which already holds the class colours; the
    classes themselves are the picture's `map:legend`."""
    n = len(palettes.classes(s["collection"]))
    return {"title": f"{s['short']}: {n} classes in {colours(s['collection'])}",
            "assets": ["visual"], "bidx": [1, 2, 3, 4]}


def data_asset(s: dict, rec: dict) -> dict:
    h, st = rec["cog"]["header"], rec["cog"]["stats"]
    src = rec["source"]["header"]
    nd = "no nodata value (every pixel is valid)" if h["nodata"] is None else \
        f"{h['nodata']:g} is nodata"
    return {
        "href": f"./{s['id']}.tif",
        "type": COG,
        "roles": ["data"],
        "title": f"{s['short']} ({unit(s)})",
        "description": (
            f"Values are {what(s)}, {h['data_type']}; {nd}. A lossless COG of MAP's GeoTIFF "
            f"`{rec['source']['member']}` (from the `Explorer:{s['resource']}` zip): every "
            f"pixel is unchanged and was compared after conversion. MAP's file is "
            f"{source_layout(src)}; this copy is DEFLATE in 512 px tiles, with overviews "
            f"at {', '.join(f'1/{f}' for f in h['overviews'])} built from full resolution "
            "with AVERAGE, and embedded statistics."),
        "file:size": rec["cog"]["size"],
        "file:checksum": multihash(rec["cog"]["md5"]),
        "data_type": h["data_type"],
        **({} if h["nodata"] is None else {"nodata": h["nodata"]}),
        "unit": unit(s),
        "statistics": {k: st[k] for k in TOP_STATS},
        "proj:code": h["crs"],
        "proj:shape": [h["height"], h["width"]],
        "proj:transform": h["transform"],
    }


def item_for(s: dict, rec: dict) -> dict:
    bbox = grid_bbox(rec["cog"]["header"])
    w, so, e, n = bbox
    start, end = interval(s["year"])
    p = paper(s)
    props = {
        "title": s["short"],
        "description": f"MAP's {s['map_label'].lower()} ({s['map_year']} release), "
                       f"reference year {s['year']}: {what(s)}. Source paper: "
                       f"[{p['short']}](https://doi.org/{p['doi']}).",
        "datetime": None,
        "start_datetime": start,
        "end_datetime": end,
        "proj:code": rec["cog"]["header"]["crs"],
        "sci:doi": p["doi"],
        "sci:citation": p["citation"],
        "map:resource": f"Explorer:{s['resource']}",
        "map:reference_year": s["year"],
        "map:mode": s["mode"],
        "map:source_sha256": rec["source"]["sha256"],
        "renders": {"classes": render_for(s)},
    }
    if s["collection"] == "travel-time":
        props["map:target"] = s["target"]
    ctitle = coll_of(s["collection"])["title"]
    return {
        "type": "Feature",
        "stac_version": "1.1.0",
        "stac_extensions": [SCHEMA, EXT["proj"], EXT["file"], EXT["sci"], EXT["render"]],
        "id": s["id"],
        "collection": s["collection"],
        "bbox": bbox,
        "geometry": {"type": "Polygon",
                     "coordinates": [[[w, so], [e, so], [e, n], [w, n], [w, so]]]},
        "properties": props,
        "links": [
            {"rel": "root", "href": "../../catalog.json", "type": "application/json",
             "title": ROOT_TITLE},
            {"rel": "parent", "href": "../collection.json", "type": "application/json",
             "title": ctitle},
            {"rel": "collection", "href": "../collection.json", "type": "application/json",
             "title": ctitle},
            {"rel": "license", "href": LICENSE_URL, "type": "text/html",
             "title": LICENSE_TITLE},
            {"rel": "via", "href": PAGE, "type": "text/html",
             "title": "MAP project page: Accessibility to Healthcare (downloads)"},
            {"rel": "cite-as", "href": f"https://doi.org/{p['doi']}", "type": "text/html",
             "title": f"Source paper: {p['short']}"},
        ],
        "assets": {"data": data_asset(s, rec),
                   "visual": overview_asset(s, rec, False, href=f"../overview-{s['id']}.tif",
                                            roles=["visual", "overview"])},
    }


def absolute_links(item: dict, rel_path: str) -> dict:
    """A copy of ``item`` for items.parquet: every href absolute, plus self."""
    base = f"{PUBLIC}/{rel_path}"
    row = dict(item)
    row["assets"] = {k: dict(a, href=urllib.parse.urljoin(base, a["href"]))
                     for k, a in item["assets"].items()}
    row["links"] = [{"rel": "self", "href": base, "type": "application/geo+json"}] + [
        dict(link, href=urllib.parse.urljoin(base, link["href"])) for link in item["links"]]
    return row


def overview_asset(s: dict, rec: dict, default: bool, href: str | None = None,
                   roles: list | None = None) -> dict:
    """The picture of a surface: a collection asset, and (with href and roles)
    the `visual` asset of the surface's own item."""
    ov = rec["overview"]
    h, w = ov["shape"]
    west, south, east, north = ov["bbox"]
    start, end = interval(s["year"])
    n = len(palettes.classes(s["collection"]))
    return {
        "href": href or f"./overview-{s['id']}.tif",
        "type": COG,
        "roles": roles or (["overview", "visual"] if default else ["overview"]),
        "title": f"Picture: {s['short']}, {n} classes",
        "description": (f"The `{s['id']}` data COG classed into {n} classes in "
                        f"{colours(s['collection'])} (see the collection README) and stored as an 8-bit RGBA COG "
                        "on the same 30 arc-second grid, with internal overviews, so it stays "
                        "sharp from the whole world down to single pixels. Nodata is "
                        "transparent" + (f", and so is every pixel `{s['mask']}` has no data for "
                                         "(the oceans), which the data COG gives a "
                                         "value" if s.get("mask") else "") +
                        ". It is a picture of the data: read values from the item's "
                        "data asset. Built by `tools/make_overview.py`."),
        "file:size": ov["size"],
        "file:checksum": multihash(ov["md5"]),
        "start_datetime": start,
        "end_datetime": end,
        "proj:code": "EPSG:4326",
        "proj:shape": [h, w],
        "proj:transform": [(east - west) / w, 0, west, 0, -(north - south) / h, north],
        "bands": [{"name": b, "data_type": "uint8"} for b in ("red", "green", "blue", "alpha")],
        "map:legend": legend(s["collection"]),
    }


def style_for(s: dict) -> dict:
    cid = s["collection"]
    n = len(palettes.classes(cid))
    desc = (f"{s['short']}, from the collection's RGBA picture of `{s['id']}` ({n} classes in "
            f"{colours(cid)}, {unit(s)}; legend in `map:legend`). The picture is at the data's "
            "full 30 arc-second resolution with internal overviews, so the map is sharp at "
            "every zoom. Nodata is transparent. Needs maplibre-cog-protocol for cog:// sources.")
    return {
        "version": 8,
        "name": s["short"],
        "metadata": {"portolan:description": desc, "map:legend": legend(cid)},
        "sources": {
            "basemap": {
                "type": "raster", "tileSize": 256,
                "attribution": "Esri, HERE, Garmin, (c) OpenStreetMap contributors",
                "tiles": ["https://services.arcgisonline.com/ArcGIS/rest/services/Canvas/"
                          "World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}"],
            },
            "map": {
                "type": "raster", "tileSize": 256,
                "url": f"cog://{PUBLIC}/{overview_key(s)}",
                "attribution": f"Malaria Atlas Project, {paper(s)['short']} (CC BY 3.0)",
            },
        },
        "layers": [
            {"id": "basemap", "type": "raster", "source": "basemap"},
            {"id": "map", "type": "raster", "source": "map",
             "paint": {"raster-resampling": "nearest", "raster-opacity": 0.9}},
        ],
    }


def providers() -> list[dict]:
    return [
        {"name": "Malaria Atlas Project (MAP)",
         "roles": ["producer", "licensor"],
         "url": PAGE,
         "description": "Produces the travel-time and friction surfaces (led by Daniel Weiss) "
                        "and serves them from its GeoServer. MAP's page names its "
                        "collaborators: the Institute for Disease Modelling, the University of "
                        "Copenhagen, Google, the Joint Research Centre of the European Union "
                        "and the University of Twente."},
        {"name": "Portolan Mirrors",
         "roles": ["host"],
         "url": HOSTING,
         "email": CONTACT,
         "description": "Converts MAP's GeoTIFFs to lossless COGs and hosts them with the "
                        "STAC items, item index, pictures and documentation."},
    ]


def collection_description(c: dict) -> str:
    if c["id"] == "travel-time":
        return ("Global travel time at 30 arc seconds (about 1 km) from the Malaria Atlas "
                "Project: to the nearest city in 2015 ([Weiss et al. 2018]"
                "(https://doi.org/10.1038/nature25181)), and to the nearest hospital or clinic "
                "in 2019, with and without motorized transport ([Weiss et al. 2020]"
                "(https://doi.org/10.1038/s41591-020-1059-1)). Three items, each a lossless "
                "COG in minutes. Read the [agent guide](AGENTS.md) before you query.")
    return ("The Malaria Atlas Project's friction surfaces at 30 arc seconds (about 1 km): the "
            "minutes needed to cross one metre of each pixel, which the travel-time maps "
            "accumulate. One for 2015 ([Weiss et al. 2018](https://doi.org/10.1038/nature25181)) "
            "and a motorized and a walking-only one for 2019 ([Weiss et al. 2020]"
            "(https://doi.org/10.1038/s41591-020-1059-1)). Three items, each a lossless COG. "
            "Read the [agent guide](AGENTS.md) before you query.")


def keywords(c: dict) -> list[str]:
    base = ["accessibility", "Malaria Atlas Project", "MAP", "global", "1 km", "30 arc seconds"]
    if c["id"] == "travel-time":
        return base + ["travel time", "remoteness", "cities", "healthcare", "hospitals",
                       "walking", "motorized transport"]
    return base + ["friction surface", "travel speed", "roads", "cost distance"]


def collection_for(c: dict, state: dict) -> dict:
    cid = c["id"]
    members = surfaces(cid)
    other = next(o for o in collections() if o["id"] != cid)
    assets: dict[str, dict] = {
        "items": {
            "href": "./items.parquet",
            "type": "application/vnd.apache.parquet",
            "roles": ["collection-mirror"],
            "title": "Item index (stac-geoparquet)",
            "description": "The three items of this collection, one row each, with absolute "
                           "hrefs. Query this rather than crawling the item JSON.",
        }
    }
    for s in members:
        assets[f"overview-{s['id']}"] = overview_asset(s, state["surfaces"][s["id"]],
                                                       s["id"] == c["default"])
    for s in members:
        assets[f"style-{s['id']}"] = {
            "href": f"./styles/{s['id']}.json",
            "type": "application/vnd.mapbox.style+json",
            "roles": ["style", "default"] if s["id"] == c["default"] else ["style"],
            "title": f"Map: {s['short']}",
            "description": f"MapLibre style: the picture of `{s['id']}` over a grey basemap, "
                           f"in {colours(cid)}. The legend is in the picture asset's "
                           "`map:legend` and the collection README.",
        }
    th = state["thumbnails"][cid]
    default = next(s for s in members if s["id"] == c["default"])
    assets["thumbnail"] = {
        "href": "./thumbnail.png", "type": "image/png", "roles": ["thumbnail"],
        "title": f"{default['short']} over {c['frame'][3]}",
        "description": "1024 x 683 px PNG: the default picture over Esri's World Light Gray "
                       "canvas in Web Mercator, rendered by `tools/make_thumbnail.py`.",
        "file:size": th["size"], "file:checksum": multihash(th["md5"]),
    }
    years = sorted({s["year"] for s in members})
    links = [
        {"rel": "root", "href": "../catalog.json", "type": "application/json",
         "title": ROOT_TITLE},
        {"rel": "parent", "href": "../catalog.json", "type": "application/json",
         "title": ROOT_TITLE},
        *doc_links("Collection README", "Collection agent guide"),
        {"rel": "license", "href": LICENSE_URL, "type": "text/html", "title": LICENSE_TITLE},
        {"rel": "license", "href": POLICY, "type": "text/html",
         "title": "MAP open access policy (states CC BY 3.0 Unported for MAP's maps)"},
        {"rel": "via", "href": PAGE, "type": "text/html",
         "title": "MAP project page: Accessibility to Healthcare (downloads)"},
        *[{"rel": "cite-as", "href": f"https://doi.org/{p['doi']}", "type": "text/html",
           "title": f"Source paper: {p['short']}"}
          for p in [cfg()["papers"][k] for k in sorted({s["paper"] for s in members})]],
        {"rel": "related", "href": f"../{other['id']}/collection.json",
         "type": "application/json", "title": other["title"]},
        *[{"rel": "item", "href": f"./{s['id']}/{s['id']}.json",
           "type": "application/geo+json", "title": s["short"]} for s in members],
        *nav_links(f"{cid}/collection.json"),
    ]
    return {
        "type": "Collection",
        "stac_version": "1.1.0",
        "stac_extensions": [SCHEMA, EXT["file"], EXT["proj"], EXT["sci"], EXT["contacts"],
                            EXT["item_assets"]],
        "id": cid,
        "title": c["title"],
        "description": collection_description(c),
        "keywords": keywords(c),
        "license": LICENSE,
        "providers": providers(),
        "contacts": [{"name": "Portolan Mirrors", "organization": "Portolan Mirrors",
                      "roles": ["maintainer"], "emails": [{"value": CONTACT}]}],
        "extent": {"spatial": {"bbox": [grid_bbox(state["surfaces"][members[0]["id"]]["cog"]["header"])]},
                   "temporal": {"interval": [[interval(years[0])[0], interval(years[-1])[1]]]}},
        "updated": state["synced"],
        "sci:publications": [{"doi": p["doi"], "citation": p["citation"]}
                             for p in cfg()["papers"].values()],
        "item_assets": {"data": {"type": COG, "roles": ["data"],
                                 "title": f"The surface as a lossless COG ({unit(members[0])})"}},
        "links": links,
        "assets": assets,
    }


# ---------------------------------------------------------------- docs

def village() -> dict:
    return cfg()["village"]


def point_recipe() -> list[str]:
    v = village()
    return [
        "```python",
        "import duckdb, rasterio",
        "rows = duckdb.execute(\"\"\"",
        "    SELECT id, assets.data.href",
        f"    FROM read_parquet('{PUBLIC}/travel-time/items.parquet')",
        "    ORDER BY id\"\"\").fetchall()",
        f"lon, lat = {v['lon']}, {v['lat']}  # {v['name']}, {v['description']}",
        "for item_id, href in rows:",
        "    with rasterio.open(href) as ds:",
        "        minutes = float(next(ds.sample([(lon, lat)]))[0])",
        "    print(f\"{item_id}: {minutes:,.0f} min\")",
        "```",
    ]


def point_output(state: dict) -> list[str]:
    return [f"{sid}: {state['village'][sid]['value']:,.0f} min"
            for sid in sorted(s["id"] for s in surfaces("travel-time"))]


def class_table(cid: str, state: dict, sid: str) -> list[str]:
    counts = state["surfaces"][sid]["overview"]["class_counts"]
    total = sum(counts[1:])
    what = "Share of land pixels" if surface(sid).get("mask") else "Share of valid pixels"
    rows = [f"| Colour | Class | {what} |", "|---|---|---:|"]
    for c, n in zip(palettes.classes(cid), counts[1:]):
        rows.append(f"| `{c['color']}` | {c['label']} | {100 * n / total:.1f}% |")
    return rows


def stats_table(cid: str, state: dict) -> list[str]:
    u = cfg()["palettes"][cid]["unit"]
    rows = [f"| Item | MAP resource | Reference year | Paper | Minimum | Mean | Maximum ({u}) | "
            "Valid pixels | COG size |", "|---|---|---|---|---:|---:|---:|---:|---:|"]
    for s in surfaces(cid):
        rec = state["surfaces"][s["id"]]
        st = rec["cog"]["stats"]
        fmt = (lambda x: f"{x:,.0f}") if cid == "travel-time" else (lambda x: f"{x:.4g}")
        rows.append(f"| `{s['id']}` | `{s['resource']}` | {s['year']} | "
                    f"[{paper(s)['short']}](https://doi.org/{paper(s)['doi']}) | "
                    f"{fmt(st['minimum'])} | {fmt(st['mean'])} | {fmt(st['maximum'])} | "
                    f"{st['valid_percent']:.2f}% | {rec['cog']['size'] / 1e6:,.0f} MB |")
    return rows


def collection_readme(c: dict, state: dict) -> str:
    cid = c["id"]
    default = c["default"]
    lines = [f"# {c['title']}", "", nav_line(f"{cid}/collection.json"), ""]
    if cid == "travel-time":
        lines += [
            "How long it takes to get somewhere from every square kilometre of land between "
            "85° N and 60° S, as modelled by the Malaria Atlas Project (MAP). Each pixel holds "
            "minutes to the nearest destination by the fastest route through MAP's friction "
            "surface (the [friction](../friction/README.md) collection).",
            "",
            "- `travel-time-cities-2015`: to the nearest city, 2015. MAP: \"a predictive map "
            "showing the estimated time to travel from every point on earth to the nearest (in "
            "time) city\". Earth Engine's [description]"
            f"({GEE}Oxford_MAP_accessibility_to_cities_2015_v1_0) of the same map: \"Densely-"
            "populated areas are defined as contiguous areas with 1,500 or more inhabitants per "
            "square kilometer or a majority of built-up land cover types coincident with a "
            "population center of at least 50,000 inhabitants.\"",
            "- `travel-time-healthcare-motorized-2019` and `travel-time-healthcare-walking-2019`: "
            "to the nearest hospital or clinic, with and without motorized transport. MAP: "
            "\"Travel times were calculated to the nearest geolocated hospital or clinic\", "
            "taken from OpenStreetMap (healthsites.io), Google Maps and published facility "
            "lists for Africa and Australia, \"extracted in mid-2019\" ([Weiss et al. 2020]"
            "(https://doi.org/10.1038/s41591-020-1059-1)).",
        ]
    else:
        lines += [
            "MAP's friction surfaces: the time needed to cross each 30 arc-second pixel, in "
            "minutes per metre. Speed in km/h is 0.06 divided by the value. MAP built them "
            "from roads (OpenStreetMap and Google), railways, rivers, lakes, oceans, slope, "
            "elevation, land cover and national borders: \"every pixel is allocated a nominal "
            "overall speed of travel based on the types occurring within that pixel, with the "
            "fastest travel mode intersecting the pixel being used\" (MAP's record for the 2015 "
            "surface). Use them as the cost layer for your own travel-time model, for example "
            "to a set of destinations MAP did not map.",
            "",
            "- `friction-2015`: the surface behind travel time to cities ([Weiss et al. 2018]"
            "(https://doi.org/10.1038/nature25181)).",
            "- `friction-motorized-2019`: the same method with OSM roads \"extracted in October "
            "2019\" and country speed limits; it is behind motorized travel time to healthcare.",
            "- `friction-walking-2019`: MAP: \"we assumed that all road travel was limited to a "
            "walking speed of five kilometers per hour and all water travel was reduced to the "
            "rate for traversing a wetland or swimming of 1.0 kilometer per hour\" "
            "([Weiss et al. 2020](https://doi.org/10.1038/s41591-020-1059-1)).",
        ]
    lines += [
        "",
        "Measured from the COGs (exact, over valid pixels):",
        "",
        *stats_table(cid, state),
        "",
        "## Quick start",
        "",
    ]
    lines += [
        RECIPE_INTRO[cid],
        "",
        *window_recipe(cid),
        "",
        "<!-- output -->",
        "```text",
        *state["recipes"][cid]["lines"],
        "```",
    ]
    if cid == "travel-time":
        lines += ["", "The catalog README's [quick start](../README.md#quick-start-travel-time-"
                      "from-one-village) reads one village's pixel from each item."]
    n = len(palettes.classes(cid))
    lines += [
        "",
        "## Map",
        "",
        f"Each item has a picture asset and a style: the surface in {n} classes over a grey "
        f"basemap. The default is `{default}`; the thumbnail frames {c['frame'][3]}. "
        f"{palette_note(cid)} " + (
            f"Shares are of the pixels `{default}`'s picture draws (land: where "
            f"`{surface(default)['mask']}` has data; the oceans are left out):"
            if surface(default).get("mask") else f"Shares are of `{default}`'s valid pixels:"),
        "",
        *class_table(cid, state, default),
        "",
        "## Uses",
        "",
        *uses(cid),
        "",
        "## Limitations",
        "",
        *limitations(cid),
        "",
        "## Licence and provenance",
        "",
        f"[{LICENSE_TITLE}]({LICENSE_URL}), per MAP's [open access policy]({POLICY}); see the "
        "[catalog README](../README.md#licence) for the CC BY 4.0 that Google Earth Engine "
        "lists. Cite the paper of each item (its `sci:citation`). The files are MAP's "
        f"GeoServer downloads, listed on the [project page]({PAGE}); `tools/sync.py` checks "
        "them weekly. `map:source_sha256` on each item is the SHA-256 of MAP's GeoTIFF.",
        "",
        "Agents: read [AGENTS.md](AGENTS.md).",
    ]
    return "\n".join(lines)


SSA_FACILITIES = "https://data.source.coop/portolan-mirrors/ssa-health-facilities/catalog.json"


def uses(cid: str) -> list[str]:
    """Uses MAP or the papers name, and uses the method rules out."""
    p18, p20 = (cfg()["papers"][k] for k in ("weiss2018", "weiss2020"))
    if cid == "travel-time":
        return [
            "- Comparing access between places and groups, the papers' own use: "
            f"[{p18['short']}](https://doi.org/{p18['doi']}) is titled \"A global map of "
            "travel time to cities to assess inequalities in accessibility in 2015\".",
            "- Weighting by population to count people beyond a travel time (aggregate a "
            "population count grid to this grid with a sum first; see the [guide](AGENTS.md)).",
            "- Not for planning one trip, nor for change between 2015 and 2019 (see the "
            "limitations).",
            "- One source of the 2019 healthcare maps' destinations, which MAP's record says "
            "\"augmented\" the OpenStreetMap (healthsites.io) and Google Maps facilities for "
            "Africa, is the sub-Saharan public-sector list of Maina et al. (2019, "
            "[doi:10.1038/s41597-019-0142-2](https://doi.org/10.1038/s41597-019-0142-2)), "
            "mirrored as a Portolan catalog: "
            f"[ssa-health-facilities]({SSA_FACILITIES}).",
        ]
    return [
        "- A cost layer for travel time to destinations of your own: MAP's generic R "
        f"script, linked from its [project page]({PAGE}), computes travel time over a "
        "friction surface with the `gdistance` package. "
        f"[{p20['short']}](https://doi.org/{p20['doi']}) used the 2019 pair for travel time "
        "to hospitals and clinics.",
        "- Not a map of where people travel, nor of observed speeds (see the limitations).",
    ]


def palette_note(cid: str) -> str:
    p = cfg()["palettes"][cid]
    if cid == "travel-time":
        return (f"The colours are MAP's own ramp ({p['source'].split(': ')[1]}), read at each "
                "class's upper edge, from GeoServer's [style document]"
                f"({wms_style_url('2015_accessibility_to_cities_v1.0')}).")
    return (f"MAP's [style]({wms_style_url('2015_friction_surface_v1_Decompressed')}) runs "
            "linearly from yellow to purple over 0 to 0.08 min/m, which paints almost all land "
            "one yellow; the classes here keep its direction, fastest yellow and slowest "
            "purple, in the colours of matplotlib's plasma colormap, reversed. The pictures "
            "leave the oceans transparent (where the matching travel-time item "
            "has no data); the data COGs keep their values.")


def limitations(cid: str) -> list[str]:
    if cid == "travel-time":
        return [
            "- A model of the fastest route, not of observed trips: MAP: \"A critical "
            "assumption of the travel time calculations, however, was that people moved "
            "through the landscape at an optimal speed.\"",
            "- Land only: oceans are nodata (-9999). The grid stops at 85° N "
            "and 60° S.",
            "- No air travel. MAP's record for the 2019 friction: \"we did not consider air "
            "travel in this analysis\".",
            "- The 2015 cities map is int32 whole minutes; the 2019 healthcare maps are float32.",
            "- The two years use different road data and destinations, so a difference "
            "between `cities-2015` and the 2019 maps is not a change over time.",
            "- MAP's records publish no accuracy figures or uncertainty layers for these "
            "surfaces, and this mirror adds none.",
        ]
    return [
        "- Every pixel has a value, the oceans included (0.00316 min/m, about 19 km/h, in the "
        "2015 and motorized surfaces; 0.06 min/m, 1 km/h, in the walking surface). Mask water "
        "yourself if you need land only.",
        "- The 2015 surface declares no nodata value; the 2019 surfaces declare -9999 but no "
        "pixel holds it.",
        "- National borders slow the pixels they cross (MAP: \"national boundaries, which have "
        "the effect of imposing a travel time penalty\").",
        "- Each value (minutes per metre) comes from the nominal speed of the fastest mode in "
        "the pixel (MAP: \"the fastest travel mode intersecting the pixel being used\"), not "
        "from an observed speed.",
        "- MAP's records publish no accuracy figures or uncertainty layers for these "
        "surfaces, and this mirror adds none.",
    ]


BOX = (85.0, 27.5, 85.6, 27.9)  # west, south, east, north: around Kathmandu, Nepal
RECIPE_INTRO = {
    "travel-time": "The share of pixels within an hour of a hospital or clinic in a box around "
                   "Kathmandu, Nepal, on each item (the cities item counts an hour to a city). "
                   "Python with `duckdb` and `rasterio`; the window read fetches only the tiles "
                   "it needs:",
    "friction": "The median travel speed over a box around Kathmandu, Nepal, on each friction "
                "surface. Python with `duckdb`, `numpy` and `rasterio`:",
}
RECIPE_PRINT = {
    "travel-time": "    print(f\"{item_id}: {100 * (v <= 60).sum() / v.count():.1f}% of "
                   "{v.count()} pixels within 1 h\")",
    "friction": "    print(f\"{item_id}: median {0.06 / np.ma.median(v):.1f} km/h over "
                "{v.count()} pixels\")",
}


def window_recipe(cid: str) -> list[str]:
    w, so, e, n = BOX
    return [
        "```python",
        "import duckdb, numpy as np, rasterio",
        "from rasterio.windows import from_bounds",
        "rows = duckdb.execute(\"\"\"",
        "    SELECT id, assets.data.href",
        f"    FROM read_parquet('{PUBLIC}/{cid}/items.parquet')",
        "    ORDER BY id\"\"\").fetchall()",
        f"box = ({w}, {so}, {e}, {n})  # west, south, east, north: around Kathmandu",
        "for item_id, href in rows:",
        "    with rasterio.open(href) as ds:",
        "        v = ds.read(1, window=from_bounds(*box, ds.transform), masked=True)",
        RECIPE_PRINT[cid],
        "```",
    ]


def recipe_line(cid: str, item_id: str, path: str) -> str:
    """What window_recipe prints for one item, computed from a local file the
    same way. tests/test_doc_queries.py runs the published recipe and compares
    its output with these lines."""
    import numpy as np
    import rasterio
    from rasterio.windows import from_bounds
    with rasterio.open(path) as ds:
        v = ds.read(1, window=from_bounds(*BOX, ds.transform), masked=True)
    if cid == "travel-time":
        return f"{item_id}: {100 * (v <= 60).sum() / v.count():.1f}% of {v.count()} pixels within 1 h"
    return f"{item_id}: median {0.06 / np.ma.median(v):.1f} km/h over {v.count()} pixels"


def collection_agents(c: dict, state: dict) -> str:
    cid = c["id"]
    lines = [f"# {c['title']}: agent guide", "",
             "Read the [catalog agent guide](../AGENTS.md) first: grid, nodata and the item "
             "index are there.", ""]
    for s in surfaces(cid):
        rec = state["surfaces"][s["id"]]
        h = rec["cog"]["header"]
        nd = "no nodata value" if h["nodata"] is None else f"nodata {h['nodata']:g}"
        lines.append(f"- `{s['id']}`: {what(s)}. {h['data_type']}, {nd}. MAP resource "
                     f"`Explorer:{s['resource']}`, reference year {s['year']}, "
                     f"{paper(s)['short']}.")
    if cid == "travel-time":
        v = village()
        lines += [
            "- Units are minutes. Divide by 60 for hours.",
            f"- Point query: the catalog README's [recipe](../README.md#quick-start-travel-time-"
            f"from-one-village) samples one pixel per item at {v['name']}; it prints "
            f"{'; '.join(point_output(state))}.",
            "- To weight by population, aggregate a population count grid (for example "
            "WorldPop) to this 30 arc-second grid with a sum (`gdalwarp -r sum`, rasterio "
            "`Resampling.sum`; convert a density grid to counts first), so the grids share "
            "origin and pixel size. Nearest or average resampling loses most of the people; "
            "check that the total is about the same before and after.",
        ]
    else:
        lines += [
            "- Units are minutes per metre; km/h = 0.06 / value. Do not average friction to "
            "coarsen it for a cost model without thinking: travel time accumulates friction "
            "times distance along the path.",
            "- The oceans are valid pixels (see the README). There is no land mask in this "
            "collection; use the nodata of a travel-time item as one.",
            "- A least-cost-path tool turns these into travel times to your own destinations. "
            "MAP's generic R script, linked from its [project page]"
            f"({PAGE}), uses the `gdistance` package for this; a plain distance tool such as "
            "`gdal_proximity` ignores the cost and is wrong here.",
        ]
    return "\n".join(lines)


def collection_table(state: dict) -> list[str]:
    rows = ["| Collection | Items | Docs |", "|---|---|---|"]
    for c in collections():
        rel = f"{c['id']}/collection.json"
        items = ", ".join(f"`{s['id']}`" for s in surfaces(c["id"]))
        rows.append(f"| [{c['title']}]({browser(rel)}) | {items} | "
                    f"[README]({c['id']}/README.md) · [guide]({c['id']}/AGENTS.md) |")
    return rows


def root_readme(state: dict) -> str:
    v = village()
    lines = [
        f"# {ROOT_TITLE}", "", nav_line("catalog.json"), "",
        "How long it takes to reach the nearest city or health facility from every square "
        "kilometre of land, and the friction surfaces those travel times are computed from. "
        "This is a Portolan mirror of the six global surfaces the Malaria Atlas Project (MAP) "
        f"lists on its [Accessibility to Healthcare]({PAGE}) page, at {GRID}. MAP serves them "
        "as zips built on request by its GeoServer; this catalog holds lossless COGs of the "
        "GeoTIFFs inside, with STAC items, stac-geoparquet indexes, pictures, styles and "
        "documentation.",
        "",
        "## Collections",
        "",
        *collection_table(state),
        "",
        "| Surface | MAP's label (release year) | Reference year | Paper |",
        "|---|---|---|---|",
        *[f"| `{s['id']}` | {s['map_label']} ({s['map_year']}) | {s['year']} | "
          f"[{paper(s)['short']}](https://doi.org/{paper(s)['doi']}) |" for s in surfaces()],
        "",
        "MAP's page and file names date the healthcare surfaces 2020, the year of the paper. "
        "Their reference year is 2019: MAP's records title the friction surfaces \"for a "
        "nominal year 2019\" and say the facility lists \"were extracted in mid-2019\". The "
        "cities surfaces are \"in 2015\" (the paper's title) and appeared in 2018.",
        "",
        "## Quick start: travel time from one village",
        "",
        f"[{v['name']}]({v['source']}), a {v['description'][0].lower() + v['description'][1:]} "
        f"({v['lat']}° N {v['lon']}° E per Wikipedia). Python with `duckdb` and "
        "`rasterio`:",
        "",
        *point_recipe(),
        "",
        "<!-- output -->",
        "```text",
        *point_output(state),
        "```",
        "",
        "## Licence",
        "",
        f"[{LICENSE_TITLE}]({LICENSE_URL}), for every surface in both collections. MAP's "
        f"[open access policy]({POLICY}) says: \"{POLICY_QUOTE}\" MAP's GeoServer records and "
        "its download page state no licence of their own for these layers. Google Earth "
        "Engine, which hosts copies of the same surfaces (" +
        ", ".join(f"[`{g}`]({GEE}{g})" for k in GEE_IDS for g in GEE_IDS[k]) +
        "), lists each as \"licensed under a Creative Commons Attribution 4.0 International "
        "License\". This mirror copies MAP's files, so it applies MAP's own statement, the "
        "older of the two. Credit MAP and cite the paper of each surface.",
        "",
        "## Cite",
        "",
        *[f"- {p['citation']} https://doi.org/{p['doi']}" for p in cfg()["papers"].values()],
        "",
        "## How this mirror stays current",
        "",
        f"A weekly GitHub Actions job ([sync.yml]({REPO}/blob/main/.github/workflows/sync.yml)) "
        "reads MAP's project page and, for each surface, its GeoServer CSW record and WCS "
        "coverage description (13 small requests), and compares their SHA-256 with the state "
        f"this catalog was built from ([sync/state.json]({PUBLIC}/sync/state.json)). With no "
        "change it stops. A changed record, and once a quarter regardless, makes it download "
        "the six zips (about 4.1 GB, one at a time) and hash each GeoTIFF. Only a surface whose "
        "GeoTIFF changed is converted again, gets a new picture and is uploaded; then the tree "
        "is rebuilt, gated and published. A surface MAP adds to its page is reported in the "
        "run summary and left out until `tools/surfaces.json` describes it. `updated` on the "
        "catalog and collections is the last rebuild.",
        "",
        "## Gaps",
        "",
        "- MAP's page also links a generic accessibility mapping script in R; it is code, not "
        "data, and is not mirrored.",
        "- MAP publishes no checksums. `map:source_sha256` is computed here from the GeoTIFF "
        "inside each zip.",
        "",
        f"Agents: read [AGENTS.md](AGENTS.md). Data browser and download: [{HOSTING}]({HOSTING}).",
    ]
    return "\n".join(lines)


def root_agents(state: dict) -> str:
    h = state["surfaces"]["travel-time-cities-2015"]["cog"]["header"]
    w, so, e, n = grid_bbox(h)
    lines = [
        f"# {ROOT_TITLE}: agent guide",
        "",
        "Read a collection's guide for what differs there.",
        "",
        "## Layout",
        "",
        "Two collections, `travel-time` and `friction`, three items each. An item has a "
        "`data` asset, a lossless COG at `<collection>/<item>/<item>.tif`, and a `visual` "
        "asset, its RGBA picture (`<collection>/overview-<item>.tif`, for maps only; the "
        "item's `renders` draws it, and its `map:legend` lists the classes). Each collection "
        "has an `items.parquet` index and lists the pictures again. Every href is under "
        f"`{PUBLIC}/` (CORS `*`, range requests).",
        "",
        "All six items (DuckDB cannot glob over HTTPS, so list the files):",
        "",
        "```sql",
        "SELECT collection, id, \"map:reference_year\" AS year, \"sci:doi\" AS doi,",
        "       assets.data.href AS href",
        "FROM read_parquet([",
        ",\n".join(f"  '{PUBLIC}/{c['id']}/items.parquet'" for c in collections()),
        "])",
        "ORDER BY collection, id;",
        "```",
        "",
        "## Grid and CRS",
        "",
        f"EPSG:4326, {h['width']} x {h['height']} pixels of 1/120 degree, from {w:g} to {e:g} "
        f"longitude and {so:g} to {n:g} latitude, the same grid in all six files. A pixel is "
        "about 0.93 km wide at the equator and narrows with the cosine of latitude. Read "
        "values on this grid: reprojecting resamples them.",
        "",
        "## Values",
        "",
        "- `travel-time` items: minutes to the nearest city or hospital/clinic. The oceans "
        "are nodata -9999. The 2015 cities file is int32, the others float32.",
        "- `friction` items: minutes to cross one metre; km/h = 0.06 / value. Valid "
        "everywhere, oceans included.",
        "- Read with `masked=True` (rasterio) so -9999 never enters a mean.",
        "",
        "## Point and window reads",
        "",
        "A point or window read fetches only the tiles it needs. The [README](README.md) reads "
        "one village's pixel from each travel-time item; each collection README reads a window "
        "around Kathmandu from each of its items.",
        "",
        "## Provenance and sync",
        "",
        f"State: [{PUBLIC}/sync/state.json]({PUBLIC}/sync/state.json) holds the hashes of MAP's "
        "metadata documents, each GeoTIFF's SHA-256 and header, each COG's size, MD5 and "
        "statistics, and the picture records. `file:checksum` is the MD5 of the hosted file "
        "as a multihash. Licence: CC BY 3.0 Unported (see the README for the CC BY 4.0 that "
        "Earth Engine lists).",
    ]
    return "\n".join(lines)


def root_catalog() -> dict:
    return {
        "type": "Catalog",
        "stac_version": "1.1.0",
        "stac_extensions": [SCHEMA],
        "id": "map-accessibility",
        "title": ROOT_TITLE,
        "description": (
            "A Portolan mirror of the Malaria Atlas Project's global accessibility surfaces at "
            "30 arc seconds: travel time to cities (2015) and to healthcare (2019, motorized "
            "and walking-only), and the three friction surfaces behind them. Lossless COGs of "
            f"MAP's GeoTIFFs from its [project page]({PAGE}). Read the [agent guide](AGENTS.md) "
            "before you query."),
        "updated": None,
        "links": [
            {"rel": "root", "href": "./catalog.json", "type": "application/json",
             "title": ROOT_TITLE},
            {"rel": "self", "href": f"{PUBLIC}/catalog.json", "type": "application/json"},
            *doc_links("Catalog README", "Catalog agent guide"),
            *[{"rel": "child", "href": f"./{c['id']}/collection.json",
               "type": "application/json", "title": c["title"]} for c in collections()],
            {"rel": "license", "href": LICENSE_URL, "type": "text/html",
             "title": LICENSE_TITLE},
            {"rel": "via", "href": PAGE, "type": "text/html",
             "title": "MAP project page: Accessibility to Healthcare (downloads)"},
            *nav_links("catalog.json"),
            {"rel": "icon", "href": "./_assets/icon.png", "type": "image/png",
             "title": "MAP's travel-time colours behind a globe outline (not a MAP logo)"},
        ],
    }


# ---------------------------------------------------------------- build

def build(from_published: bool = False) -> None:
    import rustac

    if from_published:
        download_published()
    state = json.loads(STATE_FILE.read_text())
    found = state_problems(state)
    if found:
        raise SystemExit(f"{STATE_FILE}: {found[:5]}; run tools/sync.py")
    for c in collections():
        cid = c["id"]
        cdir = CATALOG / cid
        for sub in cdir.iterdir() if cdir.exists() else []:
            if sub.is_dir() and sub.name != "styles":
                shutil.rmtree(sub)
        for old in (cdir / "styles").glob("*.json") if (cdir / "styles").exists() else []:
            old.unlink()
        coll = collection_for(c, state)
        rows = []
        for s in surfaces(cid):
            sp = cdir / "styles" / f"{s['id']}.json"
            dump(sp, style_for(s))
            coll["assets"][f"style-{s['id']}"].update(
                {"file:size": sp.stat().st_size, "file:checksum": multihash(md5_file(sp))})
            item = item_for(s, state["surfaces"][s["id"]])
            rel = f"{cid}/{s['id']}/{s['id']}.json"
            dump(CATALOG / rel, item)
            rows.append(absolute_links(item, rel))
        item_links = [lk for lk in coll["links"] if lk["rel"] == "item"]
        if len(rows) != len(surfaces(cid)) or len(item_links) != len(rows) or not rows:
            raise SystemExit(f"{cid}: {len(rows)} items, {len(item_links)} item links")
        rows.sort(key=lambda r: r["id"])
        pq = cdir / "items.parquet"
        rustac.write_sync(str(pq), rows)
        coll["assets"]["items"].update({"file:size": pq.stat().st_size,
                                        "file:checksum": multihash(md5_file(pq))})
        dump(cdir / "collection.json", coll)
        write_text(cdir / "README.md", collection_readme(c, state))
        write_text(cdir / "AGENTS.md", collection_agents(c, state))
    root = root_catalog()
    root["updated"] = state["synced"]
    dump(CATALOG / "catalog.json", root)
    write_text(CATALOG / "README.md", root_readme(state))
    write_text(CATALOG / "AGENTS.md", root_agents(state))
    print(f"built {len(collections())} collections from {STATE_FILE.relative_to(ROOT)}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--from-published", action="store_true",
                    help="download the state from the bucket's sync/ folder first")
    args = ap.parse_args()
    build(args.from_published)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
