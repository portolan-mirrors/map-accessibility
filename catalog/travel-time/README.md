# MAP travel time to cities and to healthcare

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/map-accessibility/travel-time/collection.json) · [Source repository](https://github.com/portolan-mirrors/map-accessibility) · [Report a problem](https://github.com/portolan-mirrors/map-accessibility/issues) · [Hosting repository](https://source.coop/portolan-mirrors/map-accessibility)

How long it takes to get somewhere from every square kilometre of land between 85° N and 60° S, as modelled by the Malaria Atlas Project (MAP). Each pixel holds minutes to the nearest destination by the fastest route through MAP's friction surface (the [friction](../friction/README.md) collection).

- `travel-time-cities-2015`: to the nearest city, 2015. MAP: "a predictive map showing the estimated time to travel from every point on earth to the nearest (in time) city". Earth Engine's [description](https://developers.google.com/earth-engine/datasets/catalog/Oxford_MAP_accessibility_to_cities_2015_v1_0) of the same map: "Densely-populated areas are defined as contiguous areas with 1,500 or more inhabitants per square kilometer or a majority of built-up land cover types coincident with a population center of at least 50,000 inhabitants."
- `travel-time-healthcare-motorized-2019` and `travel-time-healthcare-walking-2019`: to the nearest hospital or clinic, with and without motorized transport. MAP: "Travel times were calculated to the nearest geolocated hospital or clinic", taken from OpenStreetMap (healthsites.io), Google Maps and published facility lists for Africa and Australia, "extracted in mid-2019" ([Weiss et al. 2020](https://doi.org/10.1038/s41591-020-1059-1)).

Measured from the COGs (exact, over valid pixels):

| Item | MAP resource | Reference year | Paper | Minimum | Mean | Maximum (min) | Valid pixels | COG size |
|---|---|---|---|---:|---:|---:|---:|---:|
| `travel-time-cities-2015` | `2015_accessibility_to_cities_v1.0` | 2015 | [Weiss et al. (2018)](https://doi.org/10.1038/nature25181) | 0 | 1,632 | 41,556 | 29.44% | 247 MB |
| `travel-time-healthcare-motorized-2019` | `2020_motorized_travel_time_to_healthcare` | 2019 | [Weiss et al. (2020)](https://doi.org/10.1038/s41591-020-1059-1) | 0 | 829 | 41,504 | 29.44% | 836 MB |
| `travel-time-healthcare-walking-2019` | `2020_walking_only_travel_time_to_healthcare` | 2019 | [Weiss et al. (2020)](https://doi.org/10.1038/s41591-020-1059-1) | 0 | 2,555 | 138,893 | 29.44% | 301 MB |

## Quick start

The share of pixels within an hour of a hospital or clinic in a box around Kathmandu, Nepal, on each item (the cities item counts an hour to a city). Python with `duckdb` and `rasterio`; the window read fetches only the tiles it needs:

```python
import duckdb, numpy as np, rasterio
from rasterio.windows import from_bounds
rows = duckdb.execute("""
    SELECT id, assets.data.href
    FROM read_parquet('https://data.source.coop/portolan-mirrors/map-accessibility/travel-time/items.parquet')
    ORDER BY id""").fetchall()
box = (85.0, 27.5, 85.6, 27.9)  # west, south, east, north: around Kathmandu
for item_id, href in rows:
    with rasterio.open(href) as ds:
        v = ds.read(1, window=from_bounds(*box, ds.transform), masked=True)
    print(f"{item_id}: {100 * (v <= 60).sum() / v.count():.1f}% of {v.count()} pixels within 1 h")
```

<!-- output -->
```text
travel-time-cities-2015: 99.4% of 3456 pixels within 1 h
travel-time-healthcare-motorized-2019: 99.7% of 3456 pixels within 1 h
travel-time-healthcare-walking-2019: 56.2% of 3456 pixels within 1 h
```

The catalog README's [quick start](../README.md#quick-start-travel-time-from-one-village) reads one village's pixel from each item.

## Map

Each item has a picture asset and a style: the surface in 9 classes over a grey basemap. The default is `travel-time-cities-2015`; the thumbnail frames Africa. The colours are MAP's own ramp (a ramp through 0 min #ffffff, 60 #c0f09c, 180 #dba54d, 720 #a11f4a, 1440 #420759, 20160 #00030f), read at each class's upper edge, from GeoServer's [style document](https://data.malariaatlas.org/geoserver/wms?service=WMS&version=1.1.1&request=GetStyles&layers=Explorer:2015_accessibility_to_cities_v1.0). Shares are of `travel-time-cities-2015`'s valid pixels:

| Colour | Class | Share of valid pixels |
|---|---|---:|
| `#effbe6` | under 15 min | 3.0% |
| `#e0f8ce` | 15 min to 30 min | 3.6% |
| `#c0f09c` | 30 min to 1 h | 7.2% |
| `#ceca74` | 1 h to 2 h | 11.0% |
| `#dba54d` | 2 h to 3 h | 7.9% |
| `#c8784c` | 3 h to 6 h | 14.6% |
| `#a11f4a` | 6 h to 12 h | 13.6% |
| `#420759` | 12 h to 1 d | 11.8% |
| `#00030f` | 1 d or more | 27.4% |

## Uses

- Comparing access between places and groups, the papers' own use: [Weiss et al. (2018)](https://doi.org/10.1038/nature25181) is titled "A global map of travel time to cities to assess inequalities in accessibility in 2015".
- Weighting by population to count people beyond a travel time (aggregate a population count grid to this grid with a sum first; see the [guide](AGENTS.md)).
- Not for planning one trip, nor for change between 2015 and 2019 (see the limitations).
- One source of the 2019 healthcare maps' destinations, which MAP's record says "augmented" the OpenStreetMap (healthsites.io) and Google Maps facilities for Africa, is the sub-Saharan public-sector list of Maina et al. (2019, [doi:10.1038/s41597-019-0142-2](https://doi.org/10.1038/s41597-019-0142-2)), mirrored as a Portolan catalog: [ssa-health-facilities](https://data.source.coop/portolan-mirrors/ssa-health-facilities/catalog.json).

## Limitations

- A model of the fastest route, not of observed trips: MAP: "A critical assumption of the travel time calculations, however, was that people moved through the landscape at an optimal speed."
- Land only: oceans are nodata (-9999). The grid stops at 85° N and 60° S.
- No air travel. MAP's record for the 2019 friction: "we did not consider air travel in this analysis".
- The 2015 cities map is int32 whole minutes; the 2019 healthcare maps are float32.
- The two years use different road data and destinations, so a difference between `cities-2015` and the 2019 maps is not a change over time.
- MAP's records publish no accuracy figures or uncertainty layers for these surfaces, and this mirror adds none.

## Licence and provenance

[Creative Commons Attribution 3.0 Unported (CC BY 3.0)](https://creativecommons.org/licenses/by/3.0/), per MAP's [open access policy](https://malariaatlas.org/open-access-policy/); see the [catalog README](../README.md#licence) for the CC BY 4.0 that Google Earth Engine lists. Cite the paper of each item (its `sci:citation`). The files are MAP's GeoServer downloads, listed on the [project page](https://malariaatlas.org/project-resources/accessibility-to-healthcare/); `tools/sync.py` checks them weekly. `map:source_sha256` on each item is the SHA-256 of MAP's GeoTIFF.

Agents: read [AGENTS.md](AGENTS.md).
