"""
Known-forest sample points, replacing the private idf57 (L5/L7) and idf8 (L8) collections.

A seeded stratified random draw of ``n`` TreeMap forest pixels inside the scene footprint,
optionally restricted to pixels with no Hansen GFC loss from 2001 through
max(treemap_year, reference_year), so each point is forest at the IFZ reference date
(D-FS-1..5). The draw is cached as GeoJSON per scene and reference year; a cached file is
reused as-is, so reruns use identical points even if the source assets are revised.
"""

import json
import logging
from pathlib import Path

import ee

from geepipe.config import pipeline_config, runs_dir

logger = logging.getLogger(__name__)


def forest_mask(reference_year: int) -> ee.Image:
    cfg = pipeline_config()["forest_samples"]
    fortyp = ee.Image(cfg["treemap_asset"]).select(cfg["treemap_band"])
    forest = fortyp.mask().gt(0)
    for code in cfg.get("exclude_fortypcd", []):
        forest = forest.And(fortyp.neq(code))
    if cfg["exclude_hansen_loss"]:
        last = max(cfg["treemap_year"], reference_year) - 2000
        loss = ee.Image(cfg["hansen_asset"]).select("lossyear")
        forest = forest.And(loss.eq(0).Or(loss.gt(last)))
    return forest.selfMask().rename("forest").toInt()


def _to_collection(geojson: dict) -> ee.FeatureCollection:
    """Rebuild points from coordinates; getInfo() adds a ``geodesic`` key that the Point
    constructor rejects when the GeoJSON is fed back in."""
    return ee.FeatureCollection([
        ee.Feature(ee.Geometry.Point(f["geometry"]["coordinates"]), f.get("properties") or {})
        for f in geojson["features"]
    ])


def cache_path(path: int, row: int, reference_year: int) -> Path:
    cfg = pipeline_config()["forest_samples"]
    return runs_dir() / "forest_samples" / f"p{path}r{row}_ref{reference_year}_n{cfg['n']}_seed{cfg['seed']}.geojson"


def draw(path: int, row: int, region, reference_year: int) -> ee.FeatureCollection:
    out = cache_path(path, row, reference_year)
    if out.exists():
        logger.info("reusing forest samples %s", out)
        return _to_collection(json.loads(out.read_text()))

    cfg = pipeline_config()["forest_samples"]
    points = forest_mask(reference_year).stratifiedSample(
        numPoints=cfg["n"], classBand="forest", region=region, scale=30,
        seed=cfg["seed"], geometries=True, dropNulls=True, tileScale=4,
    )
    geojson = points.getInfo()
    count = len(geojson["features"])
    if count < cfg["n"]:
        raise RuntimeError(f"only {count} forest samples found in p{path}r{row}; wanted {cfg['n']}")
    geojson["properties"] = {"path": path, "row": row, "reference_year": reference_year, **cfg}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(geojson))
    logger.info("drew %d forest samples -> %s", count, out)
    return _to_collection(geojson)
