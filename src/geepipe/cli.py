"""
geepipe — Python port of this repository's Earth Engine Code Editor scripts.

    uv run geepipe qa-table
    uv run geepipe harmonic    --path 17 --row 39 --feature w --period short [--start]
    uv run geepipe disturbance --path 17 --row 38 [--accuracy-points pts.geojson] [--start]
    uv run geepipe fetch       <run> [--wait] [--r2]
    uv run geepipe samples     --path 17 --row 38 --reference-year 2011
    uv run geepipe r2-upload   data/runs/<run>/manifest.json

Without --start, exports are built and the manifest written but nothing is submitted, so a
dry run checks the graph (scene lists and forest statistics are evaluated).

The default --dest local exports to an Earth Engine asset; `fetch` downloads it to
data/runs/<run>/ once the task finishes and, with --r2, uploads the run folder to R2.
"""

import argparse
import json
import logging
from pathlib import Path


def _dest_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--dest", choices=["local", "drive", "gcs", "asset"], default="local",
                   help="local = EE asset then `geepipe fetch` to disk (default); drive = as the original")
    p.add_argument("--bucket", help="GCS bucket for --dest gcs")
    p.add_argument("--asset-root", help="EE asset folder for --dest asset")
    p.add_argument("--crs", help="export CRS; omitted = Earth Engine default, as in the original (D-EX-1)")
    p.add_argument("--snap-treemap", action="store_true",
                   help="export on the TreeMap 2022 grid: EPSG:5070 + its exact crsTransform (D-EX-3)")
    p.add_argument("--config-overlay", type=Path, help="YAML deep-merged over config/pipeline.yaml for this run")
    p.add_argument("--start", action="store_true", help="submit the export tasks")
    p.add_argument("--overwrite", action="store_true", help="replace existing export assets")
    p.add_argument("--project", help="EE Cloud project (default: EE_PROJECT or config)")


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="geepipe", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("qa-table", help="print the C1 code -> C2 bit translations")

    h = sub.add_parser("harmonic", help="CustomExport: harmonic regression statistics raster")
    h.add_argument("--path", type=int)
    h.add_argument("--row", type=int)
    h.add_argument("--feature", choices=["w", "b", "g"])
    h.add_argument("--period", choices=["long", "short"])
    _dest_args(h)

    d = sub.add_parser("disturbance", help="DisturbanceDetectionAlgorithm: last/historical disturbance year")
    d.add_argument("--path", type=int)
    d.add_argument("--row", type=int)
    d.add_argument("--accuracy-points", type=Path, help="GeoJSON FeatureCollection to sample distyear at")
    _dest_args(d)

    s = sub.add_parser("samples", help="draw (or show cached) forest sample points")
    s.add_argument("--path", type=int, required=True)
    s.add_argument("--row", type=int, required=True)
    s.add_argument("--reference-year", type=int, required=True)
    s.add_argument("--project")

    f = sub.add_parser("fetch", help="download a run's finished local exports (and upload to R2)")
    f.add_argument("run", help="run name, i.e. the folder under data/runs/")
    f.add_argument("--wait", action="store_true", help="poll until every export finishes")
    f.add_argument("--poll-seconds", type=int, default=300)
    f.add_argument("--r2", action="store_true", help="upload the run folder to R2 when complete")
    f.add_argument("--delete-assets", action="store_true", help="delete EE assets after download")
    f.add_argument("--project")

    u = sub.add_parser("r2-upload", help="copy a local file under data/ to the R2 mirror")
    u.add_argument("files", nargs="+", type=Path)

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    if args.cmd == "qa-table":
        from geepipe import qa
        for product in qa.C1_CODES:
            print(f"{product}: C1 {qa.C1_CODES[product]}")
            for c in qa.translate(product):
                print(f"    {c.band}[{c.first_bit}:{c.first_bit + c.bit_count}] == {c.value}")
        return

    if args.cmd == "r2-upload":
        from geepipe import data_access
        for f in args.files:
            print(data_access.upload(f))
        return

    if getattr(args, "config_overlay", None):
        import os
        os.environ["GEEPIPE_OVERLAY"] = str(args.config_overlay.resolve())
    from geepipe.config import init_ee, pipeline_config
    init_ee(args.project)
    cfg = pipeline_config()
    crs_transform = None
    if getattr(args, "snap_treemap", False):
        args.crs, crs_transform = cfg["snap_grid"]["crs"], cfg["snap_grid"]["crs_transform"]

    if args.cmd == "harmonic":
        from geepipe import custom_export
        hc = cfg["harmonic"]
        result = custom_export.run(
            args.path or hc["path"], args.row or hc["row"], args.feature or hc["combo"][0], args.period or hc["combo"][1],
            dest=args.dest, start=args.start, bucket=args.bucket, asset_root=args.asset_root, crs=args.crs,
            overwrite=args.overwrite,
        )
    elif args.cmd == "fetch":
        from geepipe import fetch
        result = fetch.fetch(args.run, wait=args.wait, poll_seconds=args.poll_seconds, r2=args.r2,
                             delete_assets=args.delete_assets)
    elif args.cmd == "disturbance":
        import ee

        from geepipe import disturbance
        dc = cfg["disturbance"]
        points = ee.FeatureCollection(json.loads(args.accuracy_points.read_text())) if args.accuracy_points else None
        result = disturbance.run(
            args.path or dc["path"], args.row or dc["row"], dest=args.dest, start=args.start, bucket=args.bucket,
            asset_root=args.asset_root, crs=args.crs, crs_transform=crs_transform, accuracy_points=points,
            overwrite=args.overwrite,
        )
    else:
        from geepipe import forest_samples, wrs2
        region, _ = wrs2.ee_footprint(args.path, args.row)
        forest_samples.draw(args.path, args.row, region, args.reference_year)
        result = {"cache": str(forest_samples.cache_path(args.path, args.row, args.reference_year))}
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
