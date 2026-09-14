"""
Pipeline 1 — port of CustomExport (driver) using geepipe.harmonic / geepipe.landsat.

Output: 5-band GeoTIFF ``<tcX>_p<path>r<row>_<YY>-<YY>`` with bands
    max, min, mean   of the per-scene harmonic fitted values
    rmse             sqrt(sum of squared errors)   (not divided by n — D-HR-2)
    amp              hypot(cos, sin) * 5            (D-HR-1)
clipped to the WRS-2 footprint, plus a CSV of the long band names.
"""

import ee

from geepipe import harmonic, landsat, wrs2
from geepipe.config import pipeline_config, runs_dir
from geepipe.export import export_image, export_table, write_manifest

BAND_TYPES = ["max", "min", "mean", "rmse", "amp"]


def build(path: int, row: int, feature_key: str, period_key: str) -> dict:
    cfg = pipeline_config()["harmonic"]
    tc_band, prefix = cfg["features"][feature_key]
    startdate, enddate = cfg["periods"][period_key]
    exp_bounds, center = wrs2.ee_footprint(path, row)

    # lt5 = HarmonicData.landsat(ic, center, ...); lt7 = ... ; tc = lt5[2].merge(lt7[2])
    per_sensor = {s: landsat.landsat(s, center, p["start"], p["end"], p["cloud_cover_lt"]) for s, p in cfg["sensors"].items()}
    tc = ee.ImageCollection(per_sensor["L5"][2].merge(per_sensor["L7"][2]))
    tc = tc.filterDate(ee.Date(startdate), ee.Date(enddate)).sort("system:time_start").select(tc_band)

    tc_vars = tc.select(tc_band).map(lambda im: harmonic.add_variables(im, startdate))
    fit_and_error, amplitude, coefficients = harmonic.harmonic_regression_fit(cfg["independents"], tc_band, tc_vars, 3)

    maximum = fit_and_error.select("HarmonicFit").max()
    minimum = fit_and_error.select("HarmonicFit").min()
    mean = fit_and_error.select("HarmonicFit").mean()
    rmse = fit_and_error.select("SE").sum().sqrt()
    out = maximum.addBands(ee.Image([minimum, mean, rmse, amplitude])).rename(BAND_TYPES).clip(exp_bounds)

    yy = f"{startdate[2:4]}-{enddate[2:4]}"
    name = f"{prefix}_p{path}r{row}_{yy}"
    return {
        "image": out,
        "region": exp_bounds,
        "tc": tc,
        "coefficients": coefficients,
        "name": name,
        "folder": f"p{path}r{row}",
        "band_names": [f"{name}_{b}" for b in BAND_TYPES],
    }


def run(path: int, row: int, feature_key: str, period_key: str, dest: str = "local", start: bool = False,
        bucket: str | None = None, asset_root: str | None = None, crs: str | None = None, overwrite: bool = False) -> dict:
    built = build(path, row, feature_key, period_key)
    scale = pipeline_config()["harmonic"]["export"]["scale"]
    scenes = built["tc"].aggregate_array("system:index").getInfo()
    if not scenes:
        raise RuntimeError(f"no Landsat scenes survive the filters for p{path}r{row} {period_key}")

    exports = [export_image(built["image"], built["name"], built["region"], scale, dest, folder=built["folder"],
                            bucket=bucket, asset_root=asset_root, crs=crs, start=start, overwrite=overwrite)]
    names_csv = f"{built['name']}_bNames"
    if dest in ("drive", "gcs"):
        names_fc = ee.FeatureCollection([ee.Feature(None, {"bName": n}) for n in built["band_names"]])
        exports.append(export_table(names_fc, names_csv, dest, folder=built["folder"], bucket=bucket, start=start))
    else:
        # The band-name table is known client-side; write it next to the manifest instead of exporting it.
        out = runs_dir() / built["name"] / f"{names_csv}.csv"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("bName\n" + "\n".join(built["band_names"]) + "\n")

    manifest = write_manifest(built["name"], {
        "pipeline": "harmonic (CustomExport)",
        "params": {"path": path, "row": row, "feature": feature_key, "period": period_key, "dest": dest, "crs": crs,
                   **pipeline_config()["harmonic"]},
        "scene_count": len(scenes),
        "scenes": scenes,
        "band_names": built["band_names"],
        "exports": exports,
        "started": start,
    })
    return {"manifest": str(manifest), "scene_count": len(scenes), "name": built["name"], "exports": exports}
