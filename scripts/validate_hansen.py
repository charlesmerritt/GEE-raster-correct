"""Sanity check: last-disturbance year at a stratified sample of Hansen GFC loss pixels
(2008-2015) and stable forest in p17r38.

sampleRegions drops points where no disturbance is detected, so returned rows are detections
only; stable-forest rows that do come back are false positives.
Run: uv run python scripts/validate_hansen.py
"""

import json

import ee

from geepipe import disturbance
from geepipe.config import init_ee, pipeline_config


def main() -> None:
    init_ee()
    built = disturbance.build(17, 38)
    loss = ee.Image(pipeline_config()["forest_samples"]["hansen_asset"]).select("lossyear")
    # Keep stable (0) and loss 2008-2015, inside the 2007-2016 output window with a year of margin.
    strata = loss.updateMask(loss.eq(0).Or(loss.gte(8).And(loss.lte(15)))).rename("lossyear").toInt()
    points = strata.stratifiedSample(numPoints=6, classBand="lossyear", region=built["region"], scale=30,
                                     seed=1, geometries=True, tileScale=4)
    out = built["distyear"].rename("distyear").sampleRegions(collection=points, scale=30, tileScale=16).getInfo()
    rows = [(f["properties"]["lossyear"] and f["properties"]["lossyear"] + 2000, f["properties"]["distyear"])
            for f in out["features"]]
    print(json.dumps({"points": points.size().getInfo(), "detections": rows}))


if __name__ == "__main__":
    main()
