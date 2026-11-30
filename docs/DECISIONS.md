# Decision log — Python port of the Earth Engine scripts

Every place the port departs from, interprets, or deliberately preserves something in the
original Earth Engine Code Editor scripts. IDs are cited from code comments and
`config/pipeline.yaml`.

Status key: **Preserved** = reproduced as-is (even if it looks unintended) ·
**Migrated** = forced by the Collection 1 → 2 change · **Substituted** = private input
replaced · **Reconstructed** = original code unavailable, rebuilt from the poster ·
**Verify** = settles once Earth Engine auth works.

Sources:
- `OriginalCodes/HarmonicData.js`, `OriginalCodes/CustomExport`. Upstream's top-level
  `HarmonicData.js` and `CustomExport` had an unresolved merge (each file duplicated after a
  stray `=======`); this fork resolves it (commit "Resolve duplicated merge …"). The logic
  is identical to `OriginalCodes/`, which is what was ported.
- `DisturbanceDetectionAlgorithm`
- `FORESTSAT_2018_Shingo_Obata.pdf` (one-page poster)
- The unmodified upstream clone sits next to this repo as `../GEE`.
- Huang, C. et al. (2010). *An automated approach for reconstructing recent forest
  disturbance history using dense Landsat time series stacks.* RSE 114:183–198.

---

## Collection 2 migration

**D-C2-1 — Dataset IDs (Migrated).** C1 was removed from Earth Engine on 2024-07-01.
`LANDSAT/{LT05,LE07,LC08}/C01/T1_SR` → `.../C02/T1_L2`; `.../C01/T1_TOA` → `.../C02/T1_TOA`,
per the [migration guide](https://developers.google.com/earth-engine/landsat_c1_to_c2)
(archived in `docs/references/`). C2 reprocessing also reassigned some scenes between tiers
and revised geometry/radiometry, so scene lists and values will not match a 2018–2019 C1
run exactly. Each run's manifest records the C2 scene IDs actually used.

**D-C2-2 — `CLOUD_COVER` thresholds (Migrated, kept verbatim).** The property exists in
both collections but was recomputed with C2 CFMask. Thresholds (50, 99, 0.5, 1) are
unchanged. The very strict ones (L8 `< 0.5`, and the `< 1` reference-scene windows) may
select different or no scenes on C2. Runs fail loudly when a window is empty (see D-IFZ-3).
Checked 2026-09-14 for p17r38: every reference window still has qualifying scenes
(L5 `LT05_017038_20110430` CC 0; L7 three scenes at CC 0; L8 `LC08_017038_20140422` CC 0.1),
and L8 `< 0.5` leaves 9 scenes for 2013-05..2018-08, as strict as the original intended.

**D-QA-1 — Masks translated field by field, not replaced by the guide snippet (Migrated).**
The scripts mask with exact equality on C1 QA integers. Each integer was decoded with the
C1 bit layout (recovered from the earthengine-catalog git history,
`docs/references/qa_bitmasks/`). Each constrained flag was then moved to the C2 bit with the
same meaning. The guide's generic `QA_PIXEL & 0b11111 == 0` (SR) / `& 0b11010` (TOA) masks
would drop the low-cloud-confidence and water/shadow/snow-confidence requirements the
originals impose. `tests/test_qa.py` enumerates every C1 QA value and asserts the translated
C2 mask accepts exactly the original code set.

Result (`uv run geepipe qa-table`):

| Product | C1 codes | C2 conditions |
|---|---|---|
| SR TM/ETM+ | `pixel_qa == 66` | fill=0, cloud=0, shadow=0, snow=0, clear=1, water=0, cloud conf=Low |
| SR OLI | `pixel_qa == 322` | same + cirrus conf=Low, `QA_RADSAT` terrain occlusion=0 |
| TOA TM/ETM+ | `BQA ∈ {672,676,680,684}` | fill=0, cloud=0, cloud/shadow/snow conf=Low, `QA_RADSAT` dropped pixel=0 |
| TOA OLI | `BQA ∈ {2720,2724,2728,2732}` | fill=0, cloud=0, cloud/shadow/snow/cirrus conf=Low, `QA_RADSAT` terrain occlusion=0 |

**D-QA-2 — Saturation is unconstrained (Migrated).** The four TOA codes differ only in
the 2-bit "number of saturated bands" field and cover all four values, so the originals
accepted any saturation. C2 has no count field (one bit per band in `QA_RADSAT`), and none
is needed. The code raises if a future code set constrains it.

**D-QA-3 — C2-only flags stay unconstrained (Migrated).** "Dilated cloud" (bit 1), L8 high-
confidence cirrus (bit 2), SR shadow/snow confidence (bits 10–13) and per-band saturation
have no counterpart in the original codes, so they are not tested. For SR, C2's "clear" bit
is defined as "cloud and dilated cloud not set", so dilation is excluded there anyway.

**D-QA-4 — "Designated Pixel" = dropped pixel (Migrated).** The C1 TM/ETM+ BQA bit 1
("Designated Pixel") is the dropped-pixel flag. C2 moved it to `QA_RADSAT` bit 9 ("Dropped
pixel"). Likewise L8 terrain occlusion moved from BQA/pixel_qa to `QA_RADSAT` bit 11.

**D-SR-1 — SR rescaled to C1 units (Migrated).** C1 SR = reflectance × 10⁴ (int); C2 SR
DN × 2.75e-5 − 0.2 = reflectance. The port uses `(DN × 2.75e-5 − 0.2) × 10⁴` as float, so
anything written against C1 magnitudes behaves the same. IFZ z-scores don't depend on this
affine scaling. The WDRVI output would change without it, because C2 has a nonzero offset.

**D-SR-2 — SR band names (Migrated).** `SR_B*` renamed back to `B*` so the original band-role
arguments (`'B3'`, `'B5'`, …) apply unchanged. Thermal `B6` (TM) is dropped: C1's brightness
temperature became C2 surface temperature (`ST_B6`, a different quantity), and neither
script uses it. `pixel_qa` is not carried through; the mask is applied instead.

TOA needs no scaling changes (the guide says C1 and C2 TOA scaling is identical).

## Geometry

**D-WRS-1 — USGS WRS-2 shapefile replaces `users/sobata5632/WRS2_descending`
(Substituted).** It has the same `PATH`/`ROW` attributes, so it is very likely the file
originally uploaded. URL and sha256 are pinned in `config/data_paths.yaml`, and download
refuses a mismatched hash.

**D-WRS-2 — Planar footprint (Substituted).** Shapefile tables uploaded to Earth Engine
have planar edges, so the polygon is built with `geodesic=False`. Earth Engine refuses
`centroid()` on a planar polygon without an error margin, so `centroid(maxError=1)` (1 m) is used.

**D-DD-1 — Scene filter point (Interpreted).** DisturbanceDetectionAlgorithm passes two
geometries to its (missing) `Foo.landsat`: a hardcoded `boundary` point
(−81.8536, 31.5809, inside p17r38) and the scene `center`. The argument order of the missing
function is unknown. The port filters by the scene centroid, as CustomExport does, so the
pipeline generalizes to any path/row. Checked 2026-09-14 on C2 for p17r38: both points select
identical scene sets (L5 482, L7 164, L8 9).

## Harmonic regression (CustomExport) — fully specified, ported 1:1

**D-HR-1 — Amplitude × 5 (Preserved).** `hypot(cos, sin).multiply(5)` ("Scaled by 5 to get it close to 1").

**D-HR-2 — "rmse" is `sqrt(Σ SE)` (Preserved).** Not divided by n. Band name kept.

**D-HR-3 — `length` argument ignored (Preserved).** Accepted, unused, as in the original.

**D-HR-4 — Dates and time axis (Preserved).** `t` = `image.date().difference(startdate,
'year')`; harmonics use `2πt`. `filterDate` end is exclusive, so `2016-12-31` scenes are
dropped. For the `short` period (2014–2016) Landsat 5 contributes nothing (its window ends
2012) and only Landsat 7 SLC-off scenes remain; the port reproduces that. `harmonicRegression`
(non-"Fit") is ported but unused by either driver.

**D-EX-1 — Export CRS (Preserved).** The originals set no `crs`, so Earth Engine writes
composites in EPSG:4326 at 30 m. `--crs` can override (e.g. `EPSG:5070` to match artemis).

**D-EX-3 — TreeMap snap grid (Addition).** `--snap-treemap` exports with `crs=EPSG:5070` and
`crsTransform=[30,0,-2361585,0,-30,3177435]`, TreeMap 2022's exact affine, instead of `scale`.
TreeMap's origin is half a pixel off the round 30 m grid, so `crs` + `scale` alone would land
15 m off. Needed for any pixel overlay with TreeMap or artemis-model rasters.

**D-EX-2 — Export names (Preserved, one fix).** Names follow the originals, except
`histDist` used a hardcoded `1987-2016`; the actual output years are used instead. Drive is
the default destination; `--dest gcs|asset` are additions.

## IFZ — reconstructed (`users/sobata5632/default:Modeles/DiDe2.js` unavailable)

**D-IFZ-1 — Formula.** Huang et al. (2010): `FZ_b = (b − mean_b)/sd_b` over forest pixels,
`IFZ = sqrt(mean(FZ_b²))` for b ∈ {red, SWIR1, SWIR2}. This matches the `formula` argument
the driver passes (`((R**2+SWIR1**2+SWIR2**2)/3)**0.5`) with band roles R=B3/B4, SWIR1=B5/B6,
SWIR2=B7 (TM/OLI). The inputs are masked SR images (the first collection the driver's call
receives is SR).

**D-IFZ-2 — Where forest statistics come from (Interpreted; switchable).** Huang et al.
compute mean/sd per image. The driver instead passes a *sample window* (2011-04-01..08-31
for L5/L7, 2014 for L8) with a 1 % cloud limit, plus a forest point collection. That
signature only makes sense if statistics come from one clear reference scene per sensor, so
the default is `stats_mode: reference`. `per_image` implements the Huang et al. reading.

**D-IFZ-3 — Reference scene choice (Interpreted).** The masked SR scene in the sample window
with the lowest `CLOUD_COVER`, ties broken by earliest date. Runs raise if any statistic is
null (empty window or no unmasked samples); the scene ID is recorded in the manifest.

**D-IFZ-4 — Standard deviation form.** Earth Engine's `stdDev` reducer (population). Huang
et al. don't specify; with ~1000 samples the difference is < 0.1 %.

**D-IFZ-5 — One statistic set per sensor.** L5 and L7 each get statistics from their own
2011 reference scene, drawn from the same point set (as `idf57` was shared). L8 uses its 2014
scene and its own point set (as `idf8`).

**D-IFZ-6 — `IFZ < 30` mask and time variables (Preserved).** From the driver:
`rename('IFZ').updateMask(IFZ.lt(30))`, then `addVariables` with epoch 1984-01-01.

**D-IFZ-7 — Reference image without a clear scene (Addition, overlay).** The 1 % scene cloud
limit on the reference window only holds in p17r39 among Florida's scenes; elsewhere no
April-August image (and in several scenes no image that year) is under 1 %. Widening the
window would mix leaf-off imagery into a leaf-on calibration, so the Florida overlay keeps
each sensor's window and lifts the scene limit (`sample_cloud_cover_lt: 100`): the reference
is the least-cloudy image in the window that keeps at least `ifz.min_reference_samples`
unmasked forest points (D-IFZ-3's order, filtered), and the per-pixel QA mask removes
clouded points from the statistics. Scene `CLOUD_COVER` counts ocean and land alike, so the
least-cloudy image can still lose most forest points. `forest_stats` reports `<band>_count`;
a run with no eligible image fails. A scene whose least-cloudy image clears the floor picks
it as before, so p17r39 is unchanged (its L7 reference keeps 800: SLC-off gaps).

**D-IFZ-8 — Same months, nearest year (Addition, overlay).** Where no image in the sample
window keeps the floor of forest points (Florida: p15r42 L7, p20r39 L8, best 497 and 469),
the window moves by whole years, same months, in the order +1, -1, +2, -2, and the
least-cloudy eligible image there is the reference. Lowering the floor to admit them would
be tuning it to pass; moving the year keeps the leaf-on season. The window used is recorded
as `reference_window` in the manifest's forest statistics. Forest samples stay drawn for the
original reference year (their Hansen loss exclusion runs through 2016, past both shifts).

## Moving averages — reconstructed

Poster rule for scene *i*: disturbed between *i−1* and *i* if (1) BMA < 3, (2) FMA > 3,
(3) median IFZ from scene *i+1* over the next 3 years > BMA + 3·SD. The driver's actual
thresholds are `MeanIFZBackward < 3`, `MeanIFZForward > mifpar (=4)`, `magnitude > 3`,
`tolLimit < distMedian`, and those are what the port applies.

**D-MA-1 — Windows (Reconstructed).** Backward `[t−3y, t)` (excludes the scene); forward
`[t, t+3y)` (includes the scene: it is the first post-disturbance observation); median
window `(t, t+3y)` (from scene *i+1*, per the poster). Calendar years via `Date.advance`.

**D-MA-2 — Empty windows.** A masked result, not an error. A window with no valid
observations yields a masked pixel, so the rule can't fire (early scenes have no 3-year
history, which is why the outputs start 3 years in).

**D-MA-3 — `tolLimit = BMA + tolpar·SD` (Reconstructed).** The driver has
`tolLimit.multiply(3)` commented out, so the multiplier is taken to be inside `tolLimit`
with `tolpar = 3`, matching the poster's "BMA+3SD". SD is the backward-window standard
deviation (poster: "Last 3 years is also computed").

**D-MA-4 — `magnitude = FMA − BMA` (Reconstructed, weakest link).** Not on the poster. The
driver thresholds it at > 3, separately from `MIB < 3` and `MIF > 4`, so it must be something
those don't imply. The forward-minus-backward jump is the most plausible quantity. Change
here first if validation disagrees.

**D-MA-5 — `IFZ2` not used (Reconstructed).** The driver builds `IFZ − 3` masked where
negative and passes it to `movavg`, but its role can't be inferred from the poster or the
outputs. Omitted.

**D-MA-6 — Observed behavior: early detections.** On a synthetic step series (IFZ 1 → 9 in
June 2009) the rule fires from about 1.5 years *before* the break until a few months after,
because the forward window overlaps it. `mosaic()` keeps the latest, so `lastDist` = 2009 is
correct. `histDist` will also mark the preceding year(s). The poster lists "Multiple
detection of disturbance" as a known issue, consistent with this.

**D-DD-2 — Decision rule and products (Preserved).** Year band named `constant` (so
`select('constant')` works), `dist_filter` 1984-06-01..2019-12-31, output window = start+3
years to end−2 years, `mosaic()` for last disturbance, per-year `mean()` stacked via
`iterate`/`addBands` for history. Years without scenes add no band (as in the original); the
manifest lists which year each `histDist` band is.

**D-DD-3 — Tasseled cap not computed in pipeline 2 (Preserved outputs).** The driver builds
`tc`/`tcg` but every use is commented out, so they are skipped.

## Forest samples (replaces private `idf57`, `idf8`)

**D-FS-1 — TreeMap forest pixels.** Forest = TreeMap 2016 has a mapped `FORTYPCD`, excluding
999 "Nonstocked" (FIA forest land without trees, not a forest spectral signature). Asset
`projects/gtac-data-publish/assets/TreeMap/Product_Version/2026-1/TreeMap2016`, which Earth
Engine names as the replacement for the deprecated `USFS/GTAC/TreeMap/v2016` (same bands;
checked 2026-09-14). Loaded as an Image so sampling stays on its native 30 m EPSG:5070 grid.
2016 is the vintage closest to the 2011/2014 reference scenes. In p17r38 the dominant types
are loblolly (161) and slash pine (142).

**D-FS-2 — Stratified random draw, seeded.** `stratifiedSample` of 1000 points, seed
20180101, inside the WRS-2 footprint at 30 m. Sample size isn't recoverable from the
original assets; 1000 gives stable means/SDs.

**D-FS-3 — Stable-forest filter.** Plantation rotations here are 15–25 years, so a stand
mapped as forest in 2016 may have been harvested around 2011. Pixels with any Hansen GFC
loss from 2001 through max(2016, reference year) are excluded, so every sample was forest at
its reference date. Toggle with `exclude_hansen_loss`. Asset `UMD/hansen/global_forest_change_2025_v1_13` (latest in the catalog on 2026-09-14).

**D-FS-4 — Shared by reference year.** L5 and L7 (reference 2011) share one draw; L8
(2014) gets its own, mirroring `idf57`/`idf8`.

**D-FS-5 — Cached for repeatability.** Each draw is saved as GeoJSON under
`data/runs/forest_samples/` and reused as-is, so reruns use identical points even if TreeMap
or Hansen assets are revised. Delete the file to redraw.

**D-DD-5 — Config overlays for extended windows (Addition).** `--config-overlay <yaml>` is
deep-merged over `config/pipeline.yaml` for one run and recorded in its manifest; run
folders then carry the output years. `config/overlays/p17r39-2010-2023.yaml` extends the
original 2004–2018 window to 2007–2025 over p17r39 to date the cuts behind TreeMap 2022
holes. It only lengthens Landsat 8's date range (original cloud filter kept); Landsat 9 is
not added.

## Implementation notes found while running on Earth Engine

**D-MA-7 — Windows built with joins.** A per-scene `filterDate` over 316 scenes exceeded
Earth Engine's interactive memory limit. The windows are now `Join.saveAll` joins on
per-scene calendar bounds (`Date.advance` ±3 years stored as properties). It must be an outer
join, or scenes with an empty window are silently dropped. Output is re-sorted by time,
because `mosaic()` relies on it. `tests/test_ee_equivalence.py` checks every scene against
the NumPy reference.

**D-DD-4 — Empty image seed.** JavaScript `ee.Image([])` is a zero-band image; the Python
client rejects an empty list, so `ee.Image().select([])` is used (same `constant`,
`constant_1`, … band naming, checked).

## Preliminary validation (2026-09-14, p17r38)

`scripts/validate_hansen.py`: 48 stratified points (6 per Hansen loss year 2008–2015, plus 6
stable forest).
- **No false positives:** none of the 6 stable-forest points got a disturbance year.
- **Detection:** 16 of 42 loss points got one (38 %).
- **Year accuracy among detections:** 10/16 exact, 15/16 within ±1 year; the outlier is loss
  2012 → detected 2015.

The poster reports 80 % within ±1 year against visual interpretation. Hansen loss also
includes partial canopy loss that IFZ thresholds may not catch, and the sample is very small.
Treat this as a smoke test of the reconstruction, not an accuracy assessment. Nothing has been
tuned to it.

## Not ported

- Accuracy assessment points (`accasspoints`): private. `--accuracy-points` accepts any
  GeoJSON and reproduces `sampleRegions(..., scale 30, tileScale 4)`.
- `ui.Chart`, `Map.addLayer`, `print`: Code Editor display only.
- `bted_p*r*-points` imports in CustomExport: declared, never used.
