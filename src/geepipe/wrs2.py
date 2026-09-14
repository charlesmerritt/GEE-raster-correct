"""
WRS-2 scene footprints from the USGS shapefile (replaces users/sobata5632/WRS2_descending).

The original asset has the same PATH/ROW attribute names as the USGS
``WRS2_descending`` shapefile, so it was very likely an upload of it. See D-WRS-1/2.
"""

import hashlib
import io
import urllib.request
import zipfile
from functools import lru_cache

import geopandas as gpd

from geepipe.data_access import data_paths, repo_root


def shapefile_path():
    cfg = data_paths()["raw"]["wrs2"]
    shp = repo_root() / cfg["shp"]
    if not shp.exists():
        payload = urllib.request.urlopen(cfg["url"], timeout=300).read()
        digest = hashlib.sha256(payload).hexdigest()
        if digest != cfg["sha256"]:
            raise RuntimeError(f"WRS-2 zip sha256 {digest} != pinned {cfg['sha256']}; refusing to use it")
        shp.parent.mkdir(parents=True, exist_ok=True)
        zipfile.ZipFile(io.BytesIO(payload)).extractall(shp.parent)
    return shp


@lru_cache(maxsize=1)
def _table() -> gpd.GeoDataFrame:
    return gpd.read_file(shapefile_path())


def footprint_geojson(path: int, row: int) -> dict:
    """GeoJSON geometry of the descending-node scene for ``path``/``row`` (EPSG:4326)."""
    table = _table()
    hit = table[(table["PATH"] == path) & (table["ROW"] == row)]
    if len(hit) != 1:
        raise ValueError(f"expected one WRS-2 polygon for p{path} r{row}, found {len(hit)}")
    return hit.geometry.iloc[0].__geo_interface__


def ee_footprint(path: int, row: int):
    """``expBounds`` and ``center`` of the original scripts, as Earth Engine geometries.

    Original: ``table.filterMetadata('ROW','equals',row).filterMetadata('PATH','equals',path)``
    then ``shape.geometry()`` and ``shape.geometry().centroid()``. Uploaded shapefile
    tables are planar in Earth Engine, so the polygon is built with ``geodesic=False``
    (D-WRS-2).
    """
    import ee

    geom = ee.Geometry(footprint_geojson(path, row), "EPSG:4326", False)
    # A planar polygon needs an explicit error margin for centroid(); 1 m << a 30 m pixel.
    return geom, geom.centroid(maxError=1)
