# MAP friction surfaces (travel speed)

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/map-accessibility/friction/collection.json) · [Source repository](https://github.com/portolan-mirrors/map-accessibility) · [Report a problem](https://github.com/portolan-mirrors/map-accessibility/issues) · [Hosting repository](https://source.coop/portolan-mirrors/map-accessibility)

MAP's friction surfaces: the time needed to cross each 30 arc-second pixel, in minutes per metre. Speed in km/h is 0.06 divided by the value. MAP built them from roads (OpenStreetMap and Google), railways, rivers, lakes, oceans, slope, elevation, land cover and national borders: "every pixel is allocated a nominal overall speed of travel based on the types occurring within that pixel, with the fastest travel mode intersecting the pixel being used" (MAP's record for the 2015 surface). Use them as the cost layer for your own travel-time model, for example to a set of destinations MAP did not map.

- `friction-2015`: the surface behind travel time to cities ([Weiss et al. 2018](https://doi.org/10.1038/nature25181)).
- `friction-motorized-2019`: the same method with OSM roads "extracted in October 2019" and country speed limits; it is behind motorized travel time to healthcare.
- `friction-walking-2019`: MAP: "we assumed that all road travel was limited to a walking speed of five kilometers per hour and all water travel was reduced to the rate for traversing a wetland or swimming of 1.0 kilometer per hour" ([Weiss et al. 2020](https://doi.org/10.1038/s41591-020-1059-1)).

Measured from the COGs (exact, over valid pixels):

| Item | MAP resource | Reference year | Paper | Minimum | Mean | Maximum (min/m) | Valid pixels | COG size |
|---|---|---|---|---:|---:|---:|---:|---:|
| `friction-2015` | `2015_friction_surface_v1_Decompressed` | 2015 | [Weiss et al. (2018)](https://doi.org/10.1038/nature25181) | 0.0005 | 0.008249 | 87.31 | 100.00% | 803 MB |
| `friction-motorized-2019` | `2020_motorized_friction_surface` | 2019 | [Weiss et al. (2020)](https://doi.org/10.1038/s41591-020-1059-1) | 0.0004286 | 0.008052 | 87.31 | 100.00% | 806 MB |
| `friction-walking-2019` | `2020_walking_only_friction_surface` | 2019 | [Weiss et al. (2020)](https://doi.org/10.1038/s41591-020-1059-1) | 0.012 | 0.04908 | 87.31 | 100.00% | 748 MB |

## Quick start

The median travel speed over a box around Kathmandu, Nepal, on each friction surface. Python with `duckdb`, `numpy` and `rasterio`:

```python
import duckdb, numpy as np, rasterio
from rasterio.windows import from_bounds
rows = duckdb.execute("""
    SELECT id, assets.data.href
    FROM read_parquet('https://data.source.coop/portolan-mirrors/map-accessibility/friction/items.parquet')
    ORDER BY id""").fetchall()
box = (85.0, 27.5, 85.6, 27.9)  # west, south, east, north: around Kathmandu
for item_id, href in rows:
    with rasterio.open(href) as ds:
        v = ds.read(1, window=from_bounds(*box, ds.transform), masked=True)
    print(f"{item_id}: median {0.06 / np.ma.median(v):.1f} km/h over {v.count()} pixels")
```

<!-- output -->
```text
friction-2015: median 20.0 km/h over 3456 pixels
friction-motorized-2019: median 30.0 km/h over 3456 pixels
friction-walking-2019: median 5.0 km/h over 3456 pixels
```

## Map

Each item has a picture asset and a style: the surface in 10 classes over a grey basemap. The default is `friction-2015`; the thumbnail frames South and Southeast Asia. MAP's [style](https://data.malariaatlas.org/geoserver/wms?service=WMS&version=1.1.1&request=GetStyles&layers=Explorer:2015_friction_surface_v1_Decompressed) runs linearly from yellow to purple over 0 to 0.08 min/m, which paints almost all land one yellow; the classes here keep its direction, fastest yellow and slowest purple, in the colours of matplotlib's plasma colormap, reversed. The pictures leave the oceans transparent (where the matching travel-time item has no data); the data COGs keep their values. Shares are of the pixels `friction-2015`'s picture draws (land: where `travel-time-cities-2015` has data; the oceans are left out):

| Colour | Class | Share of land pixels |
|---|---|---:|
| `#f0f921` | faster than 80 km/h | 2.3% |
| `#fca636` | 50 to 80 km/h | 0.0% |
| `#f2844b` | 30 to 50 km/h | 1.4% |
| `#e16462` | 15 to 30 km/h | 15.2% |
| `#cc4778` | 4.8 to 15 km/h | 7.1% |
| `#b12a90` | 3 to 4.8 km/h | 33.8% |
| `#8f0da4` | 1.5 to 3 km/h | 32.8% |
| `#6a00a8` | 0.96 to 1.5 km/h | 4.9% |
| `#41049d` | 0.4 to 0.96 km/h | 2.1% |
| `#0d0887` | slower than 0.4 km/h | 0.3% |

## Uses

- A cost layer for travel time to destinations of your own: MAP's generic R script, linked from its [project page](https://malariaatlas.org/project-resources/accessibility-to-healthcare/), computes travel time over a friction surface with the `gdistance` package. [Weiss et al. (2020)](https://doi.org/10.1038/s41591-020-1059-1) used the 2019 pair for travel time to hospitals and clinics.
- Not a map of where people travel, nor of observed speeds (see the limitations).

## Limitations

- Every pixel has a value, the oceans included (0.00316 min/m, about 19 km/h, in the 2015 and motorized surfaces; 0.06 min/m, 1 km/h, in the walking surface). Mask water yourself if you need land only.
- The 2015 surface declares no nodata value; the 2019 surfaces declare -9999 but no pixel holds it.
- National borders slow the pixels they cross (MAP: "national boundaries, which have the effect of imposing a travel time penalty").
- Each value (minutes per metre) comes from the nominal speed of the fastest mode in the pixel (MAP: "the fastest travel mode intersecting the pixel being used"), not from an observed speed.
- MAP's records publish no accuracy figures or uncertainty layers for these surfaces, and this mirror adds none.

## Licence and provenance

[Creative Commons Attribution 3.0 Unported (CC BY 3.0)](https://creativecommons.org/licenses/by/3.0/), per MAP's [open access policy](https://malariaatlas.org/open-access-policy/); see the [catalog README](../README.md#licence) for the CC BY 4.0 that Google Earth Engine lists. Cite the paper of each item (its `sci:citation`). The files are MAP's GeoServer downloads, listed on the [project page](https://malariaatlas.org/project-resources/accessibility-to-healthcare/); `tools/sync.py` checks them weekly. `map:source_sha256` on each item is the SHA-256 of MAP's GeoTIFF.

Agents: read [AGENTS.md](AGENTS.md).
