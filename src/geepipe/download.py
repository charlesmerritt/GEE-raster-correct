"""
Pull finished Earth Engine assets to local GeoTIFF / CSV.

Batch exports cannot write to local disk, so ``--dest local`` exports to an asset under
``export.asset_root`` and this module reads the materialized asset back on its native grid
in tiles with ``ee.data.computePixels`` (each request well under the 48 MB response cap).
Reading a finished asset is cheap and does not re-run the pipeline graph.
"""

import csv
import logging
import math
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import ee
import numpy as np
import rasterio
from rasterio.transform import Affine
from rasterio.windows import Window

logger = logging.getLogger(__name__)

NODATA = -9999.0
MAX_RESPONSE_BYTES = 32_000_000


def ensure_folder(asset_root: str) -> None:
    """Create ``asset_root`` (and parents under the project's assets/) if missing."""
    parts = asset_root.split("/")
    base = parts.index("assets") + 1
    for depth in range(base + 1, len(parts) + 1):
        folder = "/".join(parts[:depth])
        try:
            ee.data.getAsset(folder)
        except ee.EEException:
            ee.data.createFolder(folder)
            logger.info("created asset folder %s", folder)


def asset_exists(asset_id: str) -> bool:
    try:
        ee.data.getAsset(asset_id)
        return True
    except ee.EEException:
        return False


def image_to_geotiff(asset_id: str, out_path: Path, workers: int = 8) -> Path:
    """Write an image asset to a float32 GeoTIFF on its native grid; masked pixels -> NODATA."""
    info = ee.data.getAsset(asset_id)
    bands = [b["id"] for b in info["bands"]]
    grid = info["bands"][0]["grid"]
    width, height = grid["dimensions"]["width"], grid["dimensions"]["height"]
    at = grid["affineTransform"]
    crs = grid.get("crsCode") or grid["crsWkt"]
    transform = Affine(at["scaleX"], at.get("shearX", 0), at["translateX"], at.get("shearY", 0), at["scaleY"], at["translateY"])
    tile = max(256, int(math.sqrt(MAX_RESPONSE_BYTES / (8 * len(bands)))))
    image = ee.Image(asset_id).toFloat().unmask(NODATA)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".tif.part")
    windows = [Window(x, y, min(tile, width - x), min(tile, height - y)) for y in range(0, height, tile) for x in range(0, width, tile)]
    logger.info("downloading %s: %dx%d, %d bands, %d tiles -> %s", asset_id, width, height, len(bands), len(windows), out_path)

    lock = threading.Lock()
    with rasterio.open(tmp, "w", driver="GTiff", width=width, height=height, count=len(bands), dtype="float32",
                       crs=crs, transform=transform, nodata=NODATA, compress="deflate", predictor=3, tiled=True,
                       blockxsize=512, blockysize=512, BIGTIFF="IF_SAFER") as dst:
        for i, name in enumerate(bands, start=1):
            dst.set_band_description(i, name)

        def fetch(win: Window) -> None:
            x0, y0 = int(win.col_off), int(win.row_off)
            tx, ty = transform * (x0, y0)
            request = {
                "expression": image,
                "fileFormat": "NUMPY_NDARRAY",
                "grid": {
                    "dimensions": {"width": int(win.width), "height": int(win.height)},
                    "affineTransform": {"scaleX": at["scaleX"], "shearX": at.get("shearX", 0), "translateX": tx,
                                        "shearY": at.get("shearY", 0), "scaleY": at["scaleY"], "translateY": ty},
                    "crsCode": crs,
                },
            }
            arr = ee.data.computePixels(request)
            stack = np.stack([arr[name] for name in bands]).astype("float32")
            with lock:
                dst.write(stack, window=win)

        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(fetch, windows))  # list() re-raises the first failure
    tmp.replace(out_path)
    return out_path


def table_to_csv(asset_id: str, out_path: Path) -> Path:
    """Write a table asset's properties to CSV (geometry dropped, as the original CSV export)."""
    features = ee.FeatureCollection(asset_id).getInfo()["features"]
    columns = sorted({k for f in features for k in f["properties"]})
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["system:index", *columns])
        writer.writeheader()
        for f in features:
            writer.writerow({"system:index": f.get("id"), **f["properties"]})
    return out_path
