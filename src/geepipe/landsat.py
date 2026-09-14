"""
Port of ``HarmonicData.landsat`` (OriginalCodes/HarmonicData.js) on Collection 2.

The original returns ``[masked_interest, ndvi, TC]``:

    masked_interest  SR collection, filtered by bounds/date/CLOUD_COVER, bands selected,
                     masked with ``pixel_qa.eq(masknum)``
    ndvi             WDRVI ``(alpha*NIR-R)/(alpha*NIR+R)`` on masked SR, band "NDVI"
    TC               TOA collection, same filters, masked with the BQA code set, then the
                     6x6 tasseled cap matrix applied -> brightness..sixth

Collection 2 changes, each isolated here (docs/DECISIONS.md):
    D-C2-1  C01 -> C02 IDs; SR -> L2
    D-QA-*  equality codes -> bit conditions from geepipe.qa
    D-SR-1  C2 SR DN -> C1 SR units: (DN * 2.75e-5 - 0.2) * 1e4
    D-SR-2  SR_B* renamed back to B*; thermal B6 dropped (unused downstream)
    D-C2-2  CLOUD_COVER thresholds kept verbatim though C2 recomputed the property
"""

import ee

from geepipe import qa
from geepipe.config import pipeline_config

TC_NAMES = ["brightness", "greenness", "wetness", "fourth", "fifth", "sixth"]

SR_OPTICAL = {"tm": ["B1", "B2", "B3", "B4", "B5", "B7"], "oli": ["B1", "B2", "B3", "B4", "B5", "B6", "B7"]}
QA_SPEC = {("sr", "tm"): qa.SR_TM, ("sr", "oli"): qa.SR_OLI, ("toa", "tm"): qa.TOA_TM, ("toa", "oli"): qa.TOA_OLI}


def _filtered(collection_id: str, boundary, start: str, end: str, cloud_cover_lt: float) -> ee.ImageCollection:
    # imgcol.filterBounds(boundary).filterDate(start,end).filterMetadata('CLOUD_COVER','less_than',pct)
    return (
        ee.ImageCollection(collection_id)
        .filterBounds(boundary)
        .filterDate(start, end)
        .filter(ee.Filter.lt("CLOUD_COVER", cloud_cover_lt))
    )


def masked_sr(sensor: str, boundary, start: str, end: str, cloud_cover_lt: float) -> ee.ImageCollection:
    """``masked_interest``: masked SR in C1 units and C1 band names, plus pixel_qa-derived mask."""
    cfg = pipeline_config()["collections"][sensor]
    family = cfg["family"]
    optical = SR_OPTICAL[family]
    spec = QA_SPEC[("sr", family)]

    def prep(image):
        scaled = (
            image.select([f"SR_{b}" for b in optical], optical)
            .multiply(0.0000275).add(-0.2).multiply(10000)
        )
        return (
            scaled.updateMask(qa.ee_mask(image, spec))
            .copyProperties(image, image.propertyNames())
            .set("system:time_start", image.get("system:time_start"))
        )

    return _filtered(cfg["sr"], boundary, start, end, cloud_cover_lt).map(prep)


def wdrvi(masked: ee.ImageCollection, family: str) -> ee.ImageCollection:
    """The original's ``ndvi`` output (actually WDRVI with alpha 0.1)."""
    roles = pipeline_config()["band_roles"][family]
    w = pipeline_config()["wdrvi"]

    def compute(image):
        return (
            image.expression(w["formula"], {"R": image.select(roles["R"]), "NIR": image.select(roles["NIR"]), "alpha": w["alpha"]})
            .set("system:time_start", image.get("system:time_start"))
            .rename("NDVI")
        )

    return masked.map(compute)


def tasseled_cap(sensor: str, boundary, start: str, end: str, cloud_cover_lt: float) -> ee.ImageCollection:
    """``TC``: masked TOA -> 6 tasseled cap components, properties time_start and CLOUD_COVER."""
    cfg = pipeline_config()["collections"][sensor]
    family = cfg["family"]
    tc = pipeline_config()["tasseled_cap"][family]
    ref_bands = tc["toa_bands"]
    spec = QA_SPEC[("toa", family)]
    coefficients = ee.Array(tc["coefficients"])

    def masked(image):
        # image.updateMask(BQA.eq(n1).or(eq(n2)).or(eq(n3)).or(eq(n4)))
        return image.select(ref_bands).updateMask(qa.ee_mask(image, spec)).copyProperties(image, image.propertyNames())

    def components(image):
        image = ee.Image(image)
        array_2d = image.toArray().toArray(1)
        out = (
            ee.Image(coefficients)
            .matrixMultiply(array_2d)
            .arrayProject([0])
            .arrayFlatten([TC_NAMES])
        )
        return (
            out.set("system:time_start", image.get("system:time_start"))
            .set("CLOUD_COVER", image.get("CLOUD_COVER"))
            .rename(TC_NAMES)
        )

    return _filtered(cfg["toa"], boundary, start, end, cloud_cover_lt).map(masked).map(components)


def landsat(sensor: str, boundary, start: str, end: str, cloud_cover_lt: float):
    """``HarmonicData.landsat`` -> (masked_interest, ndvi, TC)."""
    family = pipeline_config()["collections"][sensor]["family"]
    sr = masked_sr(sensor, boundary, start, end, cloud_cover_lt)
    return sr, wdrvi(sr, family), tasseled_cap(sensor, boundary, start, end, cloud_cover_lt)
