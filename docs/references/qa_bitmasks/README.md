# QA bitmask sources

Collection 1 datasets were removed from Earth Engine on 2024-07-01 and their catalog
pages are gone. The C1 bit layouts here were recovered from the google/earthengine-catalog
repository at commit `457b102^` (the parent of the commit that deleted them):

- `LT05_C01.libsonnet`, `LE07_C01.libsonnet`, `LC08_C01.libsonnet` — `catalog/LANDSAT/templates/`, contain the TOA `BQA` bitmask.
- `LANDSAT_LT05_C01_T1_SR.jsonnet`, `LANDSAT_LC08_C01_T1_SR.jsonnet` — contain the SR `pixel_qa` bitmask.

The C2 `*.json` files are the live STAC entries from
`https://storage.googleapis.com/earthengine-stac/catalog/LANDSAT/<ID>.json`, fetched 2026-09-14.

`../landsat_c1_to_c2_migration_guide.md` is https://developers.google.com/earth-engine/landsat_c1_to_c2
converted to markdown on the same date (the guide itself is at the end of the file, after the site navigation).
