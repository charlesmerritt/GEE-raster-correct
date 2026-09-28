# Dovetailing geepipe with artemis-model's TreeMap raster correction

Investigation, 2026-06-30. Traced against `~/projects/artemis-model` (deck:
`docs/treemap-raster-correction/presentation.html`; code: `pipeline/s1_initial_state/`,
`pipeline/s5_imagery/`) and this repo (`docs/DECISIONS.md`, `src/geepipe/`).

## What each side actually is

**artemis-model** (five north-FL counties: Baker, Columbia, Hamilton, Suwannee, Union)
starts from TreeMap 2022, a 30 m EPSG:5070 imputed FIA plot-id raster. Its correction
workstream found 40% of the AOI is a TreeMap *hole* (LANDFIRE abandoned its
"Recently Logged" flag after 2016, so TreeMap dropped replanted stands). It stratified
holes S1–S5 on 2016/2022/2024 LANDFIRE EVT evidence, classified them with AlphaEarth
embeddings (features capped at year 2022 with a hard raise), returned 75,831 ac, and
validated total area twice (FIA EVALIDator, LCMS).

**geepipe** (this repo) ports the FORESTSAT 2018 harmonic-regression + IFZ
disturbance-detection scripts to Landsat Collection 2, producing per-WRS-2-scene
`lastDist` / `histDist` rasters — a *dated* disturbance history, 1984–2019, per pixel.

The two products are complementary: artemis knows *where* forest went missing but must
*infer* when it was cut; geepipe dates the cut but has no downstream consumer yet.

## Dovetail opportunities, ranked

### 1. `geepipe disturbance` as the harvest-year source for hole rectification (highest value)

The artemis deck's gap list names "LANDFIRE Annual Disturbance 1999–2023" as the
*highest-value missing data* because it would give harvest year directly, "collapsing
most of Phases 2 and 3a into a lookup". That data is not on the drive — but geepipe
produces the equivalent signal today for p17r38/p17r39:

- **Phase 3 (synthesising young stands, not started):** the plan is to take a modal
  neighbour TM_ID as donor, clearcut it in FVS "at the estimated harvest year", and grow
  to 2022. `histDist`/`lastDist` is that estimated harvest year, per pixel, from the
  Landsat record — no LANDFIRE Annual Disturbance download needed.
- **Strata dating:** S2/S3 are defined as "cut 2016–22" only via LANDFIRE vintage
  bracketing. `histDist` can date individual S2/S3 pixels (and check the S1 "cut
  pre-2016" claim), replacing inference with measurement.
- **Independent corroboration of the LANDFIRE-lag finding** (6–9 yr re-recognition lag):
  geepipe's disturbance years vs LANDFIRE's relabelling years is exactly the comparison
  that quantifies the lag artemis currently estimates indirectly.

Known limitation to carry over honestly (DECISIONS.md, preliminary validation): the
reconstruction catches 38% of Hansen loss points with 15/16 within ±1 year — a smoke
test, not an accuracy assessment. Treat per-pixel years as evidence to be aggregated per
patch (median/mode over patch interiors), not as ground truth.

### 2. Grid alignment: export on the TreeMap snap grid, not EPSG:4326

artemis's hard rule (`gee/scripts/gee_utils.py`): never `scale=`; always
`crsTransform` = the exact TreeMap 2022 affine in EPSG:5070, or exports land silently
half a pixel off. geepipe currently exports in EPSG:4326 @ 30 m (D-EX-1, original
behaviour; `--crs` override exists but is affine-less). Before any joint use, geepipe
needs a `--snap-treemap` (or default-when-dovetailed) export mode that sets
`crs=EPSG:5070` + `crsTransform=<TreeMap affine>`. Otherwise every overlay with the S1–S5
strata rasters is misregistered by up to 15 m.

### 3. geepipe outputs as artemis *features*, not just answers

artemis's hole classifier consumes only AlphaEarth embeddings with a
`MAX_FEATURE_YEAR = 2022` guard (born from an AUC-1.000-by-construction failure). Two
geepipe-derived, physically grounded features could enter the same `FeatureSource`
contract (`pipeline/s5_imagery/feature_sources.py` — deliberately narrow, NaN-permitting):

- **years-since-disturbance** (from `histDist`), the quantity the age-referencing hack
  (2018+2022 anchor stacking) currently approximates;
- **harmonic TCW/TCB/TCG** (1984–2016), the original FORESTSAT disturbance signal, as an
  optical counterpart to the embeddings.

These are 2016–2019-era features so they respect the 2022 cap, and they measure
disturbance rather than post-hoc similarity.

### 4. artemis's anchors as geepipe's validation set (reverse direction)

geepipe's `scripts/validate_hansen.py` smoke test is 48 points. artemis's S1 (41,549 ac,
cut pre-2016, regrown) and S2 (cut 2016–22) anchor points are independently derived,
spatially explicit, dated harvests — a far better validation frame for the disturbance
reconstruction (year accuracy per stratum, not just presence). Conversely artemis's
FIA/LCMS reconciliation discipline is the template for validating geepipe products.

### 5. Already-aligned infrastructure (keep it that way)

- Same EE project (`perseus-gee`), same R2 bucket (`artemis-r2`; geepipe's `data/` maps
  to `r2:artemis-r2/data/gee_raster_correct_data/`, and artemis mirrors `/mnt/d` onto the
  same bucket). Decide one convention for where joint outputs live before the first
  cross-project run.
- Same documentation culture (artemis's decision decks ≈ geepipe's `docs/DECISIONS.md`).
- geepipe D-FS-1 already samples forest from the TreeMap 2016 EE asset — the same
  "forest in 2016" definition artemis's S-strata use (Tree lifeform + Recently Logged);
  keeping those definitions word-identical makes cross-references literal.

## Open questions (need verification before building anything)

1. **Scene coverage of the AOI.** The pilot counties span roughly 30.0–30.7°N,
   −82.0 to −83.0°W. p17r38 covers the northern part; whether the full five-county AOI
   fits one or needs 2–3 WRS-2 scenes (p16r38? p17r39?) is unverified — a single
   footprint check against the AOI polygon settles it.
2. **Vintage of the disturbance product vs the 2022 raster.** histDist currently ends
   2019 (D-DD-2 window). Phase 3 wants years up to the 2022 snapshot; extending the
   window on C2 is a parameter change but the D-DD-2 output-window rules were preserved
   from the original — a deliberate decision, not a bug to change silently.
3. **Patch-year aggregation rule** (median of interior pixels? majority?) — must be
   defined before the FVS synthesis consumes it, and recorded in DECISIONS.md.
4. **Where the joint artifacts live** — EE assets, R2 prefixes, and which repo's
   manifest records a cross-project run.

## Smallest first slice (suggestion, not built)

1. Footprint check: AOI polygon vs p17r38/p17r39 (script or manual, one hour).
2. `--snap-treemap` export mode in geepipe export/fetch, with a test pinning the affine
   to artemis's `snap_transform()`.
3. Run `disturbance` over the AOI scene(s) to 2019, upload to
   `r2:artemis-r2/data/...`, and cross-tab histDist year × artemis S-stratum on the
   anchor points — this one table simultaneously dates the strata, validates the
   reconstruction against independent labels, and quantifies the LANDFIRE lag.
