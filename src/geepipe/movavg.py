"""
Backward/forward moving averages of IFZ — RECONSTRUCTION of ``Foo.movavg`` from the
missing DiDe2.js (D-MA-1..6).

Driver call:
    Foo.movavg(MergeIFZ, 'IFZ', MergeIFZm25, 'IFZ2', avgRange, avgRange, tolpar,
               ['IFZ','MeanIFZBackward','MeanIFZForward','tolLimit','distMedian','magnitude'])

Poster (FORESTSAT 2018) definitions, for scene i at time t_i:
    BMA  mean IFZ over the last 3 years          -> MeanIFZBackward: [t_i - 3y, t_i)
    FMA  mean IFZ over the next 3 years          -> MeanIFZForward:  [t_i, t_i + 3y)
    SD   standard deviation over the last 3 years
    "Median IFZ between scene i+1 and [+3y] is larger than BMA + 3SD"
                                                 -> distMedian: (t_i, t_i + 3y)
                                                 -> tolLimit:   BMA + tolpar * SD
    magnitude (not on the poster)                -> MeanIFZForward - MeanIFZBackward
"""

import ee

OUTPUT_BANDS = ["IFZ", "MeanIFZBackward", "MeanIFZForward", "tolLimit", "distMedian", "magnitude"]


def _nonempty(col: ee.ImageCollection, band: str) -> ee.ImageCollection:
    """Append one fully-masked image so reducers over an empty window yield a masked band
    rather than a zero-band image (masked pixels do not enter mean/median/stdDev)."""
    blank = ee.Image.constant(0).float().rename(band).updateMask(ee.Image.constant(0))
    return col.select(band).merge(ee.ImageCollection([blank]))


def _matches(image, key: str) -> ee.ImageCollection:
    """Joined window for ``key``; an unmatched outer-join row has no list, which means empty."""
    return ee.ImageCollection.fromImages(ee.List(ee.Algorithms.If(image.get(key), image.get(key), ee.List([]))))


def movavg(col: ee.ImageCollection, band: str, back_years: int, fwd_years: int, tol_par: float) -> ee.ImageCollection:
    """Windows are built with joins rather than a filterDate per scene: same membership,
    far less server memory. Calendar-year bounds come from Date.advance, stored per scene."""
    t = "system:time_start"
    keyed = col.map(lambda im: im.set({
        "_t_back": ee.Date(im.get(t)).advance(-back_years, "year").millis(),
        "_t_fwd": ee.Date(im.get(t)).advance(fwd_years, "year").millis(),
    }))
    windows = {
        # back:  t_back <= s < t
        "_back": ee.Filter.And(ee.Filter.lessThanOrEquals(leftField="_t_back", rightField=t),
                               ee.Filter.greaterThan(leftField=t, rightField=t)),
        # fwd:   t <= s < t_fwd
        "_fwd": ee.Filter.And(ee.Filter.lessThanOrEquals(leftField=t, rightField=t),
                              ee.Filter.greaterThan(leftField="_t_fwd", rightField=t)),
        # after: t < s < t_fwd
        "_after": ee.Filter.And(ee.Filter.lessThan(leftField=t, rightField=t),
                                ee.Filter.greaterThan(leftField="_t_fwd", rightField=t)),
    }
    joined = keyed
    for name, window in windows.items():
        # outer=True: a scene with an empty window must be kept (its outputs become masked),
        # not dropped as an inner join would.
        joined = ee.ImageCollection(ee.Join.saveAll(matchesKey=name, outer=True).apply(joined, col.select(band), window))

    def per_scene(image):
        back = _nonempty(_matches(image, "_back"), band)
        fwd = _nonempty(_matches(image, "_fwd"), band)
        after = _nonempty(_matches(image, "_after"), band)

        bma = back.mean()
        sd = back.reduce(ee.Reducer.stdDev())
        fma = fwd.mean()
        return (
            image.select(band)
            .addBands(bma)
            .addBands(fma)
            .addBands(bma.add(sd.multiply(tol_par)))
            .addBands(after.median())
            .addBands(fma.subtract(bma))
            .rename(OUTPUT_BANDS)
            .float()
            .set(t, image.get(t))
        )

    # Joins do not preserve order; mosaic() downstream relies on time order (latest on top).
    return joined.map(per_scene).sort(t)
