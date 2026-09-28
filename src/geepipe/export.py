"""Earth Engine export tasks and run manifests.

Destinations:
    local  (default) export to an EE asset under ``export.asset_root``; ``geepipe fetch``
           then writes it to ``data/runs/<run>/`` and optionally uploads to R2
    drive  ``Export.*.toDrive``, as the original scripts
    gcs    ``Export.*.toCloudStorage``
    asset  export to an EE asset only
"""

import json
import logging
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import ee

from geepipe.config import pipeline_config, runs_dir
from geepipe.data_access import repo_root

logger = logging.getLogger(__name__)

DESTS = ("local", "drive", "gcs", "asset")


def _asset_root(asset_root: str | None) -> str:
    return asset_root or pipeline_config()["export"]["asset_root"]


def _prepare_asset(asset_id: str, start: bool, overwrite: bool) -> None:
    from geepipe.download import asset_exists, ensure_folder

    if not start:
        return
    ensure_folder(asset_id.rsplit("/", 1)[0])
    if asset_exists(asset_id):
        if not overwrite:
            raise RuntimeError(f"{asset_id} already exists; pass --overwrite to replace it, or `geepipe fetch` it")
        ee.data.deleteAsset(asset_id)
        logger.info("deleted existing %s", asset_id)


def export_image(image, description: str, region, scale: int, dest: str, folder: str | None = None,
                 bucket: str | None = None, asset_root: str | None = None, crs: str | None = None,
                 crs_transform: list[float] | None = None, start: bool = False, overwrite: bool = False) -> dict:
    """Build (and with ``start`` submit) an image export; returns a manifest record.

    ``crs`` defaults to None, as in the original: Earth Engine then exports composites in
    EPSG:4326 at ``scale`` metres (D-EX-1). ``crs_transform`` replaces ``scale`` with an exact
    affine, e.g. the TreeMap 2022 snap grid (D-EX-3).
    """
    description = description[:100]
    common = {"image": image, "description": description, "region": region}
    if crs_transform:
        if not crs:
            raise ValueError("crs_transform requires crs")
        common["crsTransform"] = list(crs_transform)
    else:
        common["scale"] = scale
    if crs:
        common["crs"] = crs
    record = {"kind": "image", "dest": dest, "description": description, "crs": crs, "crs_transform": crs_transform}
    if dest == "drive":
        task = ee.batch.Export.image.toDrive(folder=folder, fileFormat="GeoTIFF", **common)
        record["folder"] = folder
    elif dest == "gcs":
        if not bucket:
            raise ValueError("--bucket is required for dest=gcs")
        prefix = f"{folder}/{description}" if folder else description
        task = ee.batch.Export.image.toCloudStorage(bucket=bucket, fileNamePrefix=prefix, fileFormat="GeoTIFF", **common)
        record["uri"] = f"gs://{bucket}/{prefix}.tif"
    elif dest in ("local", "asset"):
        asset_id = f"{_asset_root(asset_root)}/{description}"
        _prepare_asset(asset_id, start, overwrite)
        task = ee.batch.Export.image.toAsset(assetId=asset_id, maxPixels=1e10, **common)
        record["asset_id"] = asset_id
    else:
        raise ValueError(f"unknown dest {dest!r}")
    if start:
        task.start()
        logger.info("started %s (%s)", description, task.id)
    record["task_id"] = task.id if start else None
    return record


def export_table(collection, description: str, dest: str, folder: str | None = None, bucket: str | None = None,
                 asset_root: str | None = None, start: bool = False, overwrite: bool = False) -> dict:
    description = description[:100]
    record = {"kind": "table", "dest": dest, "description": description}
    if dest == "gcs":
        prefix = f"{folder}/{description}" if folder else description
        task = ee.batch.Export.table.toCloudStorage(collection=collection, description=description, bucket=bucket,
                                                    fileNamePrefix=prefix, fileFormat="CSV")
        record["uri"] = f"gs://{bucket}/{prefix}.csv"
    elif dest == "drive":
        task = ee.batch.Export.table.toDrive(collection=collection, description=description, folder=folder, fileFormat="CSV")
        record["folder"] = folder
    else:
        asset_id = f"{_asset_root(asset_root)}/{description}"
        _prepare_asset(asset_id, start, overwrite)
        task = ee.batch.Export.table.toAsset(collection=collection, description=description, assetId=asset_id)
        record["asset_id"] = asset_id
    if start:
        task.start()
    record["task_id"] = task.id if start else None
    return record


def _repo_commit() -> str | None:
    try:
        return subprocess.run(["git", "-C", str(repo_root()), "rev-parse", "HEAD"],
                              capture_output=True, text=True, timeout=10, check=False).stdout.strip() or None
    except OSError:
        return None


def write_manifest(run_name: str, payload: dict) -> Path:
    """Record everything needed to rerun or audit: params, scene IDs, stats, exports."""
    out = runs_dir() / run_name / "manifest.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "run": run_name,
        "created_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "earthengine_api": ee.__version__,
        "repo_commit": _repo_commit(),
        **payload,
    }
    out.write_text(json.dumps(payload, indent=2, default=str))
    logger.info("manifest -> %s", out)
    return out
