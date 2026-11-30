"""
Integrated Forest Z-score — RECONSTRUCTION of the IFZ part of the missing
``users/sobata5632/default:Modeles/DiDe2.js`` (D-IFZ-1..6).

Definition (Huang et al. 2010, "An automated approach for reconstructing recent forest
disturbance history using dense Landsat time series stacks", RSE 114:183-198), as the
poster cites and as the driver script's ``formula`` argument spells out:

    FZ_b  = (b - mean_b) / sd_b            for b in {R, SWIR1, SWIR2}
    IFZ   = sqrt((FZ_R^2 + FZ_SWIR1^2 + FZ_SWIR2^2) / 3)

mean_b and sd_b are statistics of *known forest pixels*. The driver passes, per sensor, a
forest point collection (idf57 / idf8) plus a "sample" date window with a 1% cloud limit,
which is read here as: take one clear reference image in that window and compute the
forest statistics on it (``stats_mode: reference``). Huang et al. compute them per image;
that reading is available as ``stats_mode: per_image``.
"""

import ee

from geepipe.config import pipeline_config
from geepipe.landsat import masked_sr


def _stats_reducer():
    return (ee.Reducer.mean().combine(ee.Reducer.stdDev(), sharedInputs=True)
            .combine(ee.Reducer.count(), sharedInputs=True))


def _roles(sensor: str) -> dict:
    cfg = pipeline_config()
    family = cfg["collections"][sensor]["family"]
    return {k: v for k, v in cfg["band_roles"][family].items() if k in ("R", "SWIR1", "SWIR2")}


def forest_stats(image, samples: ee.FeatureCollection, bands: list[str]) -> ee.Dictionary:
    """Mean and population standard deviation of ``bands`` at the sample points.

    Keys: ``<band>_mean``, ``<band>_stdDev`` and ``<band>_count`` (unmasked sample points,
    D-IFZ-7). Earth Engine's stdDev reducer is the population form; Huang et al. do not
    specify (D-IFZ-4).
    """
    return image.select(bands).reduceRegion(
        reducer=_stats_reducer(), geometry=samples.geometry(), scale=30, maxPixels=1e9, tileScale=4
    )


YEAR_SHIFTS = (0, 1, -1, 2, -2)   # D-IFZ-8: the sample window, then the same months nearby


def _shift_year(iso: str, years: int) -> str:
    y, rest = iso.split("-", 1)
    return f"{int(y) + years}-{rest}"


def reference_image(sensor: str, boundary, sensor_cfg: dict, samples: ee.FeatureCollection | None = None,
                    min_samples: int = 0) -> ee.Image:
    """Least-cloudy masked SR scene in the sample window; ties broken by earliest date (D-IFZ-3).

    With ``min_samples``, only images keeping at least that many unmasked forest points are
    eligible (D-IFZ-7): the least-cloudy one that clears the floor, so a scene whose
    least-cloudy image already clears it picks the same image as without the floor. A window
    with no eligible image moves by whole years, same months, in ``YEAR_SHIFTS`` order
    (D-IFZ-8); the image carries ``reference_window``.
    """
    def keyed(start, end):
        col = masked_sr(sensor, boundary, start, end, sensor_cfg["sample_cloud_cover_lt"])
        return col.map(lambda im: im.set(
            "pick_key", ee.Number(im.get("CLOUD_COVER")).multiply(1e13).add(ee.Number(im.get("system:time_start")))))

    start, end = sensor_cfg["sample_start"], sensor_cfg["sample_end"]
    if not min_samples:
        return ee.Image(keyed(start, end).sort("pick_key").first())
    # Resolved on the client: left lazy, Earth Engine re-evaluates these per-image counts
    # inside every IFZ image of the series and refuses ("Too many concurrent aggregations").
    band = list(_roles(sensor).values())[0]
    for shift in YEAR_SHIFTS:
        window = (_shift_year(start, shift), _shift_year(end, shift))
        col = keyed(*window)
        eligible = col.map(lambda im: im.set("forest_samples", im.select(band).reduceRegion(
            reducer=ee.Reducer.count(), geometry=samples.geometry(), scale=30, maxPixels=1e9, tileScale=4,
        ).get(band))).filter(ee.Filter.gte("forest_samples", min_samples)).sort("pick_key")
        picked = eligible.aggregate_array("system:index").getInfo()
        if picked:
            image = ee.Image(col.filter(ee.Filter.eq("system:index", picked[0])).first())
            return image.set("reference_window", f"{window[0]}..{window[1]}")
    raise RuntimeError(f"{sensor}: no image in {start}..{end} or the same months {YEAR_SHIFTS} years away "
                       f"keeps {min_samples} unmasked forest samples (D-IFZ-7/8)")


def ifz_image(image, stats: ee.Dictionary, roles: dict, formula: str):
    stats = ee.Dictionary(stats)
    fz = {
        role: image.select(band)
        .subtract(ee.Number(stats.get(f"{band}_mean")))
        .divide(ee.Number(stats.get(f"{band}_stdDev")))
        for role, band in roles.items()
    }
    return image.expression(formula, fz).rename("IFZ").set("system:time_start", image.get("system:time_start"))


def ifz_collection(sensor: str, boundary, sensor_cfg: dict, samples: ee.FeatureCollection):
    """IFZ time series for one sensor, plus the reference statistics used (None for per_image)."""
    ifz_cfg = pipeline_config()["disturbance"]["ifz"]
    roles = _roles(sensor)
    bands = list(roles.values())
    series = masked_sr(sensor, boundary, sensor_cfg["start"], sensor_cfg["end"], sensor_cfg["cloud_cover_lt"])

    if ifz_cfg["stats_mode"] == "reference":
        ref = reference_image(sensor, boundary, sensor_cfg, samples, ifz_cfg.get("min_reference_samples", 0))
        stats = forest_stats(ref, samples, bands).set("reference_image", ref.get("system:index"))
        if ifz_cfg.get("min_reference_samples"):
            stats = stats.set("reference_window", ref.get("reference_window"))
        return series.map(lambda im: ifz_image(im, stats, roles, ifz_cfg["formula"])), stats
    if ifz_cfg["stats_mode"] == "per_image":
        return series.map(lambda im: ifz_image(im, forest_stats(im, samples, bands), roles, ifz_cfg["formula"])), None
    raise ValueError(f"unknown ifz.stats_mode {ifz_cfg['stats_mode']!r}")
