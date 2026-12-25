# Malaria Atlas Project: travel time and friction surfaces

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/map-accessibility/catalog.json) · [Source repository](https://github.com/portolan-mirrors/map-accessibility) · [Report a problem](https://github.com/portolan-mirrors/map-accessibility/issues) · [Hosting repository](https://source.coop/portolan-mirrors/map-accessibility)

How long it takes to reach the nearest city or health facility from every square kilometre of land, and the friction surfaces those travel times are computed from. This is a Portolan mirror of the six global surfaces the Malaria Atlas Project (MAP) lists on its [Accessibility to Healthcare](https://malariaatlas.org/project-resources/accessibility-to-healthcare/) page, at 30 arc seconds (about 1 km at the equator). MAP serves them as zips built on request by its GeoServer; this catalog holds lossless COGs of the GeoTIFFs inside, with STAC items, stac-geoparquet indexes, pictures, styles and documentation.

## Collections

| Collection | Items | Docs |
|---|---|---|
| [MAP travel time to cities and to healthcare](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/map-accessibility/travel-time/collection.json) | `travel-time-cities-2015`, `travel-time-healthcare-motorized-2019`, `travel-time-healthcare-walking-2019` | [README](travel-time/README.md) · [guide](travel-time/AGENTS.md) |
| [MAP friction surfaces (travel speed)](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/map-accessibility/friction/collection.json) | `friction-2015`, `friction-motorized-2019`, `friction-walking-2019` | [README](friction/README.md) · [guide](friction/AGENTS.md) |

| Surface | MAP's label (release year) | Reference year | Paper |
|---|---|---|---|
| `travel-time-cities-2015` | Travel time to cities (2018) | 2015 | [Weiss et al. (2018)](https://doi.org/10.1038/nature25181) |
| `travel-time-healthcare-motorized-2019` | Motorized travel time to healthcare (2020) | 2019 | [Weiss et al. (2020)](https://doi.org/10.1038/s41591-020-1059-1) |
| `travel-time-healthcare-walking-2019` | Walking-only travel time to healthcare (2020) | 2019 | [Weiss et al. (2020)](https://doi.org/10.1038/s41591-020-1059-1) |
| `friction-2015` | Friction surface (2018) | 2015 | [Weiss et al. (2018)](https://doi.org/10.1038/nature25181) |
| `friction-motorized-2019` | Motorized friction surface (2020) | 2019 | [Weiss et al. (2020)](https://doi.org/10.1038/s41591-020-1059-1) |
| `friction-walking-2019` | Walking-only friction surface (2020) | 2019 | [Weiss et al. (2020)](https://doi.org/10.1038/s41591-020-1059-1) |

MAP's page and file names date the healthcare surfaces 2020, the year of the paper. Their reference year is 2019: MAP's records title the friction surfaces "for a nominal year 2019" and say the facility lists "were extracted in mid-2019". The cities surfaces are "in 2015" (the paper's title) and appeared in 2018.

## Quick start: travel time from one village

[Shimshal](https://en.wikipedia.org/wiki/Shimshal), a village in northern Pakistan (36.4366° N 75.326° E per Wikipedia). Python with `duckdb` and `rasterio`:

```python
import duckdb, rasterio
rows = duckdb.execute("""
    SELECT id, assets.data.href
    FROM read_parquet('https://data.source.coop/portolan-mirrors/map-accessibility/travel-time/items.parquet')
    ORDER BY id""").fetchall()
lon, lat = 75.326, 36.4366  # Shimshal, Village in northern Pakistan
for item_id, href in rows:
    with rasterio.open(href) as ds:
        minutes = float(next(ds.sample([(lon, lat)]))[0])
    print(f"{item_id}: {minutes:,.0f} min")
```

<!-- output -->
```text
travel-time-cities-2015: 432 min
travel-time-healthcare-motorized-2019: 85 min
travel-time-healthcare-walking-2019: 1,045 min
```

## Licence

[Creative Commons Attribution 3.0 Unported (CC BY 3.0)](https://creativecommons.org/licenses/by/3.0/), for every surface in both collections. MAP's [open access policy](https://malariaatlas.org/open-access-policy/) says: "Our maps are available to all users under the “Creative Commons Attribution 3.0 Unported License” and can be downloaded from this site. We ask that any use of these maps provides the correct citation." MAP's GeoServer records and its download page state no licence of their own for these layers. Google Earth Engine, which hosts copies of the same surfaces ([`Oxford_MAP_accessibility_to_cities_2015_v1_0`](https://developers.google.com/earth-engine/datasets/catalog/Oxford_MAP_accessibility_to_cities_2015_v1_0), [`Oxford_MAP_friction_surface_2015_v1_0`](https://developers.google.com/earth-engine/datasets/catalog/Oxford_MAP_friction_surface_2015_v1_0), [`Oxford_MAP_accessibility_to_healthcare_2019`](https://developers.google.com/earth-engine/datasets/catalog/Oxford_MAP_accessibility_to_healthcare_2019), [`Oxford_MAP_friction_surface_2019`](https://developers.google.com/earth-engine/datasets/catalog/Oxford_MAP_friction_surface_2019)), lists each as "licensed under a Creative Commons Attribution 4.0 International License". This mirror copies MAP's files, so it applies MAP's own statement, the older of the two. Credit MAP and cite the paper of each surface.

## Cite

- Weiss, D. J., Nelson, A., Gibson, H. S., Temperley, W., Peedell, S., Lieber, A., Hancher, M., Poyart, E., Belchior, S., Fullman, N., Mappin, B., Dalrymple, U., Rozier, J., Lucas, T. C. D., Howes, R. E., Tusting, L. S., Kang, S. Y., Cameron, E., Bisanzio, D., Battle, K. E., Bhatt, S. & Gething, P. W. (2018). A global map of travel time to cities to assess inequalities in accessibility in 2015. Nature 553, 333-336. https://doi.org/10.1038/nature25181
- Weiss, D. J., Nelson, A., Vargas-Ruiz, C. A., Gligorić, K., Bavadekar, S., Gabrilovich, E., Bertozzi-Villa, A., Rozier, J., Gibson, H. S., Shekel, T., Kamath, C., Lieber, A., Schulman, K., Shao, Y., Qarkaxhija, V., Nandi, A. K., Keddie, S. H., Rumisha, S., Amratia, P., Arambepola, R., Chestnutt, E. G., Millar, J. J., Symons, T. L., Cameron, E., Battle, K. E., Bhatt, S. & Gething, P. W. (2020). Global maps of travel time to healthcare facilities. Nature Medicine 26, 1835-1838. https://doi.org/10.1038/s41591-020-1059-1

## How this mirror stays current

A weekly GitHub Actions job ([sync.yml](https://github.com/portolan-mirrors/map-accessibility/blob/main/.github/workflows/sync.yml)) reads MAP's project page and, for each surface, its GeoServer CSW record and WCS coverage description (13 small requests), and compares their SHA-256 with the state this catalog was built from ([sync/state.json](https://data.source.coop/portolan-mirrors/map-accessibility/sync/state.json)). With no change it stops. A changed record, and once a quarter regardless, makes it download the six zips (about 4.1 GB, one at a time) and hash each GeoTIFF. Only a surface whose GeoTIFF changed is converted again, gets a new picture and is uploaded; then the tree is rebuilt, gated and published. A surface MAP adds to its page is reported in the run summary and left out until `tools/surfaces.json` describes it. `updated` on the catalog and collections is the last rebuild.

## Gaps

- MAP's page also links a generic accessibility mapping script in R; it is code, not data, and is not mirrored.
- MAP publishes no checksums. `map:source_sha256` is computed here from the GeoTIFF inside each zip.

Agents: read [AGENTS.md](AGENTS.md). Data browser and download: [https://source.coop/portolan-mirrors/map-accessibility](https://source.coop/portolan-mirrors/map-accessibility).
