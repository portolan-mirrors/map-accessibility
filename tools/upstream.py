"""Read MAP's accessibility surfaces: their metadata, the zips and the GeoTIFFs.

MAP lists the six surfaces on its project page
(https://malariaatlas.org/project-resources/accessibility-to-healthcare/),
each as a GeoServer CSW ``DirectDownload`` link that returns a zip built on
request. The zip has no ETag or Last-Modified, and the server answers a Range
request with the whole body, so the only content signal is the zip itself.
Every call here is anonymous.

* ``metadata()``: for each surface, the CSW record and the WCS
  DescribeCoverage document (a few KB each, byte-stable between requests),
  hashed. A changed hash is the weekly change signal tools/sync.py acts on.
* ``page_resources()``: every DirectDownload resource the project page
  links, so a surface MAP adds is reported.
* ``download()``: one zip, streamed to disk, then its GeoTIFF member is
  extracted and hashed (SHA-256). The member's bytes, not the zip (which is
  rebuilt with new timestamps on every request), identify a version.

    python tools/upstream.py            # print the metadata snapshot as JSON
"""
from __future__ import annotations

import hashlib
import http.client
import json
import re
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

GEOSERVER = "https://data.malariaatlas.org/geoserver"
PAGE = "https://malariaatlas.org/project-resources/accessibility-to-healthcare/"
USER_AGENT = "portolan-mirrors-map-accessibility (+https://github.com/portolan-mirrors/map-accessibility)"


def download_url(resource: str) -> str:
    return (f"{GEOSERVER}/ows?service=CSW&version=2.0.1&request=DirectDownload"
            f"&ResourceId=Explorer:{resource}")


def csw_url(resource: str) -> str:
    return (f"{GEOSERVER}/ows?service=CSW&version=2.0.2&request=GetRecordById"
            f"&id=Explorer:{resource}&elementSetName=full")


def wcs_url(resource: str) -> str:
    return (f"{GEOSERVER}/Explorer/wcs?service=WCS&version=2.0.1&request=DescribeCoverage"
            f"&coverageId=Explorer__{resource}")


def wms_style_url(resource: str) -> str:
    return (f"{GEOSERVER}/wms?service=WMS&version=1.1.1&request=GetStyles"
            f"&layers=Explorer:{resource}")


def get(url: str, attempts: int = 5, timeout: int = 120) -> bytes:
    """GET a small document, retrying transient failures with backoff."""
    for attempt in range(1, attempts + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        # IncompleteRead (a dropped chunked response) is an HTTPException,
        # not an OSError.
        except (OSError, http.client.HTTPException) as exc:
            if attempt == attempts:
                raise SystemExit(f"cannot read {url}: {exc}")
            time.sleep(2 ** attempt)
    raise AssertionError("unreachable")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def text_of(xml: bytes, tag: str) -> str | None:
    import html
    m = re.search(rf"<{tag}[^>]*>(.*?)</{tag}>".encode(), xml, re.S)
    if not m:
        return None
    s = re.sub(r"<[^>]+>", " ", html.unescape(m.group(1).decode()))
    return re.sub(r"\s+", " ", s).strip()


def metadata(resources: list[str]) -> dict[str, dict]:
    """Hashes of the CSW record and the WCS description of each surface, plus
    the record's title, one request at a time."""
    out = {}
    for r in resources:
        csw = get(csw_url(r))
        wcs = get(wcs_url(r))
        if b"<csw:Record>" not in csw:
            raise SystemExit(f"{r}: the CSW record is missing; did MAP remove the layer?")
        if b"CoverageDescription" not in wcs:
            raise SystemExit(f"{r}: the WCS description is missing; did MAP remove the layer?")
        out[r] = {"csw_sha256": sha256(csw), "wcs_sha256": sha256(wcs),
                  "title": text_of(csw, "dc:title")}
        time.sleep(1)
    return out


def page_resources() -> list[str]:
    """The DirectDownload resource ids MAP's project page links to."""
    page = get(PAGE).decode("utf-8", "replace")
    ids = re.findall(r"ResourceId=Explorer:([A-Za-z0-9_.\-]+)", page.replace("&amp;", "&"))
    if not ids:
        raise SystemExit(f"{PAGE}: no DirectDownload link found; the page changed")
    return sorted(set(ids))


def tif_member(zf: zipfile.ZipFile) -> zipfile.ZipInfo:
    members = [i for i in zf.infolist() if i.filename.lower().endswith((".tif", ".tiff", ".geotiff"))]
    if len(members) != 1:
        raise SystemExit(f"{zf.filename}: {len(members)} GeoTIFF members, expected 1")
    return members[0]


def download(resource: str, src_dir: Path, extract_dir: Path, attempts: int = 4) -> dict:
    """Fetch one zip, extract its GeoTIFF and describe both."""
    src_dir.mkdir(parents=True, exist_ok=True)
    extract_dir.mkdir(parents=True, exist_ok=True)
    dest = src_dir / f"{resource}.zip"
    tmp = dest.with_suffix(".zip.part")
    for attempt in range(1, attempts + 1):
        try:
            req = urllib.request.Request(download_url(resource),
                                         headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=600) as resp, tmp.open("wb") as out:
                ctype = resp.headers.get("Content-Type", "")
                while chunk := resp.read(1 << 20):
                    out.write(chunk)
            if "zip" not in ctype or not zipfile.is_zipfile(tmp):
                raise OSError(f"{resource}: the response is not a zip ({ctype})")
            tmp.replace(dest)
            break
        # IncompleteRead (a dropped chunked response) is an HTTPException,
        # not an OSError.
        except (OSError, http.client.HTTPException) as exc:
            if attempt == attempts:
                raise SystemExit(f"cannot download {resource}: {exc}")
            time.sleep(30 * attempt)
    return extract(dest, extract_dir)


def extract(zip_path: Path, extract_dir: Path) -> dict:
    """Extract the GeoTIFF member of a downloaded zip and hash it."""
    with zipfile.ZipFile(zip_path) as zf:
        info = tif_member(zf)
        out = extract_dir / Path(info.filename).name
        digest = hashlib.sha256()
        with zf.open(info) as src, out.open("wb") as dst:
            while chunk := src.read(1 << 22):
                digest.update(chunk)
                dst.write(chunk)
    if out.stat().st_size != info.file_size:
        raise SystemExit(f"{out}: extracted {out.stat().st_size} bytes, the zip says {info.file_size}")
    return {"zip_size": zip_path.stat().st_size, "member": info.filename,
            "member_size": info.file_size, "member_crc32": f"{info.CRC:08x}",
            "sha256": digest.hexdigest(), "path": str(out)}


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import palettes
    res = [s["resource"] for s in palettes.config()["surfaces"]]
    json.dump({"metadata": metadata(res), "page": page_resources()}, sys.stdout, indent=2)
    print()
