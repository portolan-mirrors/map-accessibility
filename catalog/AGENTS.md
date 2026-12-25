# Malaria Atlas Project: travel time and friction surfaces: agent guide

Every claim here is quoted from MAP's metadata or the papers, or measured from the files. Read a collection's guide for what differs there.

## Layout

Two collections, `travel-time` and `friction`, three items each. An item has a `data` asset, a lossless COG at `<collection>/<item>/<item>.tif`, and a `visual` asset, its RGBA picture (`<collection>/overview-<item>.tif`, for maps only; the item's `renders` draws it, and its `map:legend` lists the classes). Each collection has an `items.parquet` index and lists the pictures again. Every href is under `https://data.source.coop/portolan-mirrors/map-accessibility/` (CORS `*`, range requests).

All six items (DuckDB cannot glob over HTTPS, so list the files):

```sql
SELECT collection, id, "map:reference_year" AS year, "sci:doi" AS doi,
       assets.data.href AS href
FROM read_parquet([
  'https://data.source.coop/portolan-mirrors/map-accessibility/travel-time/items.parquet',
  'https://data.source.coop/portolan-mirrors/map-accessibility/friction/items.parquet'
])
ORDER BY collection, id;
```

## Grid and CRS

EPSG:4326, 43200 x 17400 pixels of 1/120 degree, from -180 to 180 longitude and -60 to 85 latitude, the same grid in all six files. A pixel is about 0.93 km wide at the equator and narrows with the cosine of latitude. MAP's travel times already account for that; do not reproject before reading values.

## Values

- `travel-time` items: minutes to the nearest city or hospital/clinic. Oceans and the oceans are nodata -9999. The 2015 cities file is int32, the others float32.
- `friction` items: minutes to cross one metre; km/h = 0.06 / value. Valid everywhere, oceans included.
- Read with `masked=True` (rasterio) so -9999 never enters a mean.

## Point and window reads

A point or window read fetches only the tiles it needs. The [README](README.md) reads one village's pixel from each travel-time item; each collection README reads a window around Kathmandu from each of its items.

## Provenance and sync

State: [https://data.source.coop/portolan-mirrors/map-accessibility/sync/state.json](https://data.source.coop/portolan-mirrors/map-accessibility/sync/state.json) holds the hashes of MAP's metadata documents, each GeoTIFF's SHA-256 and header, each COG's size, MD5 and statistics, and the picture records. `file:checksum` is the MD5 of the hosted file as a multihash. Licence: CC BY 3.0 Unported (see the README for the CC BY 4.0 that Earth Engine lists).
