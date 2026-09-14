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
    return ee.Reducer.mean().combine(ee.Reducer.stdDev(), sharedInputs=True)


def _roles(sensor: str) -> dict:
    cfg = pipeline_config()
    family = cfg["collections"][sensor]["family"]
    return {k: v for k, v in cfg["band_roles"][family].items() if k in ("R", "SWIR1", "SWIR2")}


def forest_stats(image, samples: ee.FeatureCollection, bands: list[str]) -> ee.Dictionary:
    """Mean and population standard deviation of ``bands`` at the sample points.

    Keys: ``<band>_mean`` and ``<band>_stdDev``. Earth Engine's stdDev reducer is the
    population form; Huang et al. do not specify (D-IFZ-4).
    """
    return image.select(bands).reduceRegion(
        reducer=_stats_reducer(), geometry=samples.geometry(), scale=30, maxPixels=1e9, tileScale=4
    )


def reference_image(sensor: str, boundary, sensor_cfg: dict) -> ee.Image:
    """Least-cloudy masked SR scene in the sample window; ties broken by earliest date (D-IFZ-3)."""
    col = masked_sr(sensor, boundary, sensor_cfg["sample_start"], sensor_cfg["sample_end"], sensor_cfg["sample_cloud_cover_lt"])
    keyed = col.map(
        lambda im: im.set("pick_key", ee.Number(im.get("CLOUD_COVER")).multiply(1e13).add(ee.Number(im.get("system:time_start"))))
    )
    return ee.Image(keyed.sort("pick_key").first())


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
        ref = reference_image(sensor, boundary, sensor_cfg)
        stats = forest_stats(ref, samples, bands).set("reference_image", ref.get("system:index"))
        return series.map(lambda im: ifz_image(im, stats, roles, ifz_cfg["formula"])), stats
    if ifz_cfg["stats_mode"] == "per_image":
        return series.map(lambda im: ifz_image(im, forest_stats(im, samples, bands), roles, ifz_cfg["formula"])), None
    raise ValueError(f"unknown ifz.stats_mode {ifz_cfg['stats_mode']!r}")
