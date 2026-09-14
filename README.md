# GEE-raster-correct

Fork of [ShingObt/GEE](https://github.com/ShingObt/GEE) that adds `geepipe`, a repeatable
Python pipeline implementing the repository's Earth Engine scripts on Landsat Collection 2.
The original scripts stay at the repo root (`CustomExport`, `DisturbanceDetectionAlgorithm`,
`HarmonicData.js`, `OriginalCodes/`); the upstream README is [`README.original.md`](README.original.md).

| Pipeline | Original script | Command | Fidelity |
|---|---|---|---|
| Harmonic regression stats raster | `CustomExport` + `HarmonicData.js` | `geepipe harmonic` | Algorithm 1:1; inputs migrated to Collection 2 |
| Last / historical disturbance year | `DisturbanceDetectionAlgorithm` + private `DiDe2.js` | `geepipe disturbance` | Driver 1:1; IFZ and moving averages **reconstructed** from the FORESTSAT 2018 poster |

Every interpretation, substitution and deliberately preserved quirk is recorded in
[`docs/DECISIONS.md`](docs/DECISIONS.md), including a preliminary check against Hansen
forest loss.

## Setup

```bash
uv sync
uv run earthengine authenticate --auth_mode=localhost   # once; EE project perseus-gee
uv run pytest                                           # EE tests skip without auth
```

R2 uses the same rclone `r2` remote and `artemis-r2` bucket as artemis-model
(`config/data_paths.yaml`, `src/geepipe/data_access.py`). Credentials come from
`~/.config/rclone/rclone.conf` or a gitignored `.env` (see `.env.example`).
This repo's `data/` maps to `r2:artemis-r2/data/gee_raster_correct_data/`.

## Run

```bash
uv run geepipe qa-table                                        # C1 QA codes -> C2 bit conditions
uv run geepipe harmonic --path 17 --row 39 --feature w --period short          # dry run
uv run geepipe harmonic --path 17 --row 39 --feature w --period short --start  # submit
uv run geepipe disturbance --path 17 --row 38 --start
uv run geepipe fetch tcw_p17r39_14-16 --wait --r2              # download, then upload to R2
```

Without `--start` the graph is built and `data/runs/<run>/manifest.json` written (scene IDs,
forest statistics, parameters) but nothing is submitted.

Batch exports cannot write to local disk, so the default `--dest local` exports to an Earth
Engine asset under `projects/perseus-gee/assets/geepipe/`, and `geepipe fetch <run>` reads
the finished asset back in tiles to `data/runs/<run>/*.tif` (float32, nodata −9999, band
names kept). `--r2` uploads the run folder; `--delete-assets` removes the EE copies.
`--dest drive` reproduces the original `Export.image.toDrive`; `--dest gcs` and `--dest asset`
are also available. All parameters live in `config/pipeline.yaml`.

## Layout

```
CustomExport, DisturbanceDetectionAlgorithm, HarmonicData.js, OriginalCodes/   original scripts
config/pipeline.yaml      all original parameters (+ decision refs)
config/data_paths.yaml    WRS-2 source (pinned sha256), R2 mirror mapping
src/geepipe/
  qa.py                   C1 QA codes -> C2 bit masks (derived, exhaustively tested)
  landsat.py              HarmonicData.landsat: filter, mask, SR rescale, WDRVI, tasseled cap
  harmonic.py             harmonicRegressionFit / harmonicRegression
  custom_export.py        CustomExport driver
  ifz.py                  Integrated Forest Z-score (reconstructed)
  movavg.py               backward/forward moving averages (reconstructed)
  forest_samples.py       TreeMap + Hansen stable-forest sample draw (replaces idf57/idf8)
  disturbance.py          DisturbanceDetectionAlgorithm driver
  export.py, fetch.py, download.py   exports, manifests, asset -> GeoTIFF/CSV, R2 upload
  wrs2.py, data_access.py, config.py, cli.py
scripts/validate_hansen.py  smoke test against Hansen GFC loss
tests/                    QA equivalence, NumPy references, EE-vs-NumPy equivalence
docs/references/          recovered C1 bitmask definitions, C2 STAC entries, migration guide
```
