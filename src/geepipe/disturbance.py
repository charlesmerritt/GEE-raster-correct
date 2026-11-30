"""
Pipeline 2 — port of DisturbanceDetectionAlgorithm, with the IFZ and moving-average
steps reconstructed from the FORESTSAT 2018 poster (geepipe.ifz, geepipe.movavg).

Outputs, as in the original:
    lastDist-...   single band: year of the most recent detected disturbance
    histDist-...   one band per calendar year with >=1 scene; value = year where disturbed
    SampledAccAssPoints-... (only when accuracy points are supplied)

The tasseled cap series the original also built (``tc``/``tcg``) never reaches an output
(its uses are commented out), so it is not computed here (D-DD-3).
"""

from datetime import date

import ee

from geepipe import forest_samples, ifz, movavg, wrs2
from geepipe.config import overlay_path, pipeline_config
from geepipe.export import export_image, export_table, write_manifest
from geepipe.harmonic import add_variables


def _shift_year(iso: str, years: int) -> str:
    # ee.Date.fromYMD(d.get('year') +/- n, d.get('month'), d.get('day'))
    d = date.fromisoformat(iso)
    return d.replace(year=d.year + years).isoformat()


def build(path: int, row: int, accuracy_points: ee.FeatureCollection | None = None) -> dict:
    cfg = pipeline_config()["disturbance"]
    # Scenes are filtered by the footprint centroid, not the original hardcoded point (D-DD-1).
    exp_bounds, center = wrs2.ee_footprint(path, row)
    filter_start, filter_end = cfg["start"], cfg["end"]
    output_start = _shift_year(filter_start, 3)
    output_end = _shift_year(filter_end, -2)

    # Per-sensor IFZ. Samples are shared by sensors with the same reference year, as idf57
    # was shared by L5 and L7 (D-FS-4).
    ifz_by_sensor, stats_by_sensor, samples_by_year = {}, {}, {}
    for sensor, scfg in cfg["sensors"].items():
        ref_year = int(scfg["sample_start"][:4])
        if ref_year not in samples_by_year:
            samples_by_year[ref_year] = forest_samples.draw(path, row, exp_bounds, ref_year)
        ifz_by_sensor[sensor], stats_by_sensor[sensor] = ifz.ifz_collection(sensor, center, scfg, samples_by_year[ref_year])

    merged = (
        ee.ImageCollection(ifz_by_sensor["L5"].merge(ifz_by_sensor["L7"]).merge(ifz_by_sensor["L8"]))
        .filterDate(ee.Date(filter_start), ee.Date(filter_end))
        .sort("system:time_start")
    )
    merged = merged.map(lambda im: im.rename("IFZ").updateMask(im.lt(cfg["ifz_lt"]))).map(lambda im: add_variables(im, "1984-01-01"))
    detected = detect(merged, output_start, output_end, cfg)

    sampled = None
    if accuracy_points is not None:
        # .sampleRegions(accasspoints, null, 30, distyear.Projection /* undefined */, 4)
        sampled = detected["distyear"].sampleRegions(collection=accuracy_points.filterBounds(exp_bounds), scale=30, tileScale=4)

    return {**detected, "sampled": sampled, "region": exp_bounds, "merged": merged, "stats": stats_by_sensor}


def detect(merged: ee.ImageCollection, output_start: str, output_end: str, cfg: dict) -> dict:
    """IFZ series (band "IFZ", sorted) -> moving averages -> decision rule -> products."""
    mov = movavg.movavg(merged, "IFZ", cfg["avg_range"], cfg["avg_range"], cfg["tol_par"])

    def rule(image):
        year = ee.Number(ee.Date(image.get("system:time_start")).get("year"))
        yearband = ee.Image.constant(year).float()  # band name "constant"
        return (
            image.addBands(yearband)
            .set("system:time_start", image.get("system:time_start"))
            .updateMask(image.select("MeanIFZBackward").lt(cfg["mib_lt"]))
            .updateMask(image.select("MeanIFZForward").gt(cfg["mif_par"]))
            .updateMask(image.select("magnitude").gt(cfg["magnitude_gt"]))
            .updateMask(image.select("tolLimit").lt(image.select("distMedian")))
        )

    dist = mov.filterDate(*cfg["dist_filter"]).map(rule)
    disturbance = dist.select("constant").filterDate(ee.Date(output_start), ee.Date(output_end))
    distyear = disturbance.mosaic()

    ods, ode = int(output_start[:4]), int(output_end[:4])
    annual = ee.ImageCollection(ee.List.sequence(ods, ode).map(
        lambda y: disturbance.filterDate(ee.Date.fromYMD(y, 1, 1), ee.Date.fromYMD(y, 1, 1).advance(1, "year")).mean().set("Year", y)
    ))
    # JS ee.Image([]) is a zero-band image; the Python client rejects an empty list, so
    # build the same thing server-side.
    empty = ee.Image().select([])
    hist = ee.Image(annual.iterate(lambda image, res: ee.Image(res).addBands(image), empty))
    return {"movavg": mov, "distyear": distyear, "hist": hist, "disturbance": disturbance, "ods": ods, "ode": ode,
            "output_start": output_start, "output_end": output_end}


def run(path: int, row: int, dest: str = "local", start: bool = False, bucket: str | None = None,
        asset_root: str | None = None, crs: str | None = None, crs_transform: list[float] | None = None,
        accuracy_points=None, overwrite: bool = False) -> dict:
    cfg = pipeline_config()["disturbance"]
    built = build(path, row, accuracy_points)
    suffix = f"-p{path}-r{row}-MovAvgRange{cfg['avg_range']}-mif{cfg['mif_par']}-tol{cfg['tol_par']}"
    scale = cfg["export"]["scale"]

    scenes = built["merged"].aggregate_array("system:index").getInfo()
    if not scenes:
        raise RuntimeError(f"no scenes survive the filters for p{path}r{row}")
    stats = {s: (v.getInfo() if v is not None else None) for s, v in built["stats"].items()}
    for sensor, s in stats.items():
        if s is not None and any(val is None for val in s.values()):
            raise RuntimeError(f"{sensor}: forest statistics incomplete (no clear reference scene or no unmasked samples): {s}")
    floor = cfg["ifz"].get("min_reference_samples", 0)
    for sensor, s in stats.items():
        counts = [v for k, v in (s or {}).items() if k.endswith("_count")]
        if s is not None and counts and min(counts) < floor:
            raise RuntimeError(f"{sensor}: only {min(counts)} forest samples unmasked on reference image "
                               f"{s.get('reference_image')}; need {floor} (D-IFZ-7)")
    # Same timestamps as built["disturbance"] (movavg and the rule keep one image per scene),
    # read from the IFZ series so the moving-average graph is not evaluated for metadata.
    years_with_scenes = (
        built["merged"].filterDate(*cfg["dist_filter"]).filterDate(built["output_start"], built["output_end"])
        .aggregate_array("system:time_start").map(lambda t: ee.Date(t).get("year")).distinct().sort().getInfo()
    )

    # Original description hardcodes "1987-2016" for histDist; the real years are used (D-EX-2).
    opts = {"bucket": bucket, "asset_root": asset_root, "start": start, "overwrite": overwrite}
    exports = [
        export_image(built["distyear"], f"lastDist-{built['ods']}-{built['ode']}{suffix}", built["region"], scale, dest, crs=crs, crs_transform=crs_transform, **opts),
        export_image(built["hist"], f"histDist-{built['ods']}-{built['ode']}{suffix}", built["region"], scale, dest, crs=crs, crs_transform=crs_transform, **opts),
    ]
    if built["sampled"] is not None:
        exports.append(export_table(built["sampled"], f"SampledAccAssPoints-{built['ods']}-{built['ode']}{suffix}", dest, **opts))

    # Pre-overlay runs were named without years; overlay runs carry them so windows don't collide.
    name = f"disturbance-{built['ods']}-{built['ode']}{suffix}" if overlay_path() else f"disturbance{suffix}"
    manifest = write_manifest(name, {
        "pipeline": "disturbance (DisturbanceDetectionAlgorithm, IFZ/movavg reconstructed)",
        "config_overlay": str(overlay_path()) if overlay_path() else None,
        "params": {"path": path, "row": row, "dest": dest, "crs": crs, "crs_transform": crs_transform, **cfg,
                   "forest_samples": pipeline_config()["forest_samples"]},
        "scene_count": len(scenes),
        "scenes": scenes,
        "forest_stats": stats,
        # histDist has one band per year in this list, in order (empty years add no band).
        "histDist_band_years": years_with_scenes,
        "exports": exports,
        "started": start,
    })
    return {"manifest": str(manifest), "scene_count": len(scenes), "exports": exports}
