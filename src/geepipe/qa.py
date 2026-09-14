"""
Collection 1 QA equality masks, re-expressed as Collection 2 bit conditions.

The original scripts mask with exact equality on Collection 1 QA values:

    SR  (pixel_qa):  L5/L7 ``eq(66)``           L8 ``eq(322)``
    TOA (BQA):       L5/L7 ``eq(672|676|680|684)``  L8 ``eq(2720|2724|2728|2732)``

Collection 1 is gone from Earth Engine, and Collection 2 moved every flag to a new bit.
Following the migration guide's instruction to consult the per-dataset bitmask tables
(see docs/references/qa_bitmasks/), each C1 code is decoded into the flags it fixes, and
each flag is carried to the C2 bit with the same meaning. Flags the C1 code set left
unconstrained stay unconstrained; C2 flags with no C1 counterpart stay unconstrained.

Why not the guide's snippet (``QA_PIXEL & 0b11111 == 0`` for SR, ``& 0b11010`` for
TOA)? It is a generic cloud/shadow mask, not a translation of these scripts' codes: it
does not require low cloud confidence, does not exclude water (SR) and does not constrain
shadow/snow confidence (TOA). Using it would change which pixels survive for reasons
unrelated to the collection change. See docs/DECISIONS.md, D-QA-1..4.

A spec is a tuple of ``Condition(band, first_bit, bit_count, value)``; a pixel passes when
every condition holds. ``C1_LAYOUTS`` and ``C1_CODES`` exist so tests can re-derive the
specs from the original integers rather than trusting the hand translation.
"""

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Condition:
    band: str        # "QA_PIXEL" or "QA_RADSAT"
    first_bit: int
    bit_count: int
    value: int


# ── Collection 1 layouts (field -> (first_bit, bit_count)) ──────────────────────────
# From docs/references/qa_bitmasks/*C01*. Names are normalized to shared semantics so
# the C1->C2 field map below can be one table.
C1_LAYOUTS = {
    "sr_tm": {  # LT05/LE07 C01 T1_SR pixel_qa
        "fill": (0, 1), "clear": (1, 1), "water": (2, 1), "cloud_shadow": (3, 1),
        "snow": (4, 1), "cloud": (5, 1), "cloud_conf": (6, 2),
    },
    "sr_oli": {  # LC08 C01 T1_SR pixel_qa
        "fill": (0, 1), "clear": (1, 1), "water": (2, 1), "cloud_shadow": (3, 1),
        "snow": (4, 1), "cloud": (5, 1), "cloud_conf": (6, 2), "cirrus_conf": (8, 2),
        "terrain_occlusion": (10, 1),
    },
    "toa_tm": {  # LT05/LE07 C01 T1_TOA BQA ("Designated Pixel" is the dropped-pixel flag)
        "fill": (0, 1), "dropped_pixel": (1, 1), "radsat_count": (2, 2), "cloud": (4, 1),
        "cloud_conf": (5, 2), "shadow_conf": (7, 2), "snow_conf": (9, 2),
    },
    "toa_oli": {  # LC08 C01 T1_TOA BQA
        "fill": (0, 1), "terrain_occlusion": (1, 1), "radsat_count": (2, 2), "cloud": (4, 1),
        "cloud_conf": (5, 2), "shadow_conf": (7, 2), "snow_conf": (9, 2), "cirrus_conf": (11, 2),
    },
}

# Original equality codes, by product and sensor family (DisturbanceDetectionAlgorithm,
# CustomExport). A multi-code set is the OR of its members.
C1_CODES = {
    "sr_tm": (66,),
    "sr_oli": (322,),
    "toa_tm": (672, 676, 680, 684),
    "toa_oli": (2720, 2724, 2728, 2732),
}

# ── C1 field -> C2 location (band, first_bit, bit_count) ─────────────────────────────
# From docs/references/qa_bitmasks/*C02*. Same-meaning flags only.
#   C1 SR "cloud_shadow"/"snow"/"cloud" are binary CFMask flags; the C2 bits 4/5/3 are the
#   CFMask flags for the same classes ("high confidence ..."), so they map one-to-one.
#   "radsat_count" (C1 BQA: number of saturated bands, 0..3) has no single C2 field — C2
#   stores one bit per band in QA_RADSAT. It only needs mapping when constrained, and
#   every original TOA code set spans all four counts (tests assert this), so it is not.
C2_FIELDS = {
    "fill": ("QA_PIXEL", 0, 1),
    "cloud": ("QA_PIXEL", 3, 1),
    "cloud_shadow": ("QA_PIXEL", 4, 1),
    "snow": ("QA_PIXEL", 5, 1),
    "clear": ("QA_PIXEL", 6, 1),
    "water": ("QA_PIXEL", 7, 1),
    "cloud_conf": ("QA_PIXEL", 8, 2),
    "shadow_conf": ("QA_PIXEL", 10, 2),
    "snow_conf": ("QA_PIXEL", 12, 2),
    "cirrus_conf": ("QA_PIXEL", 14, 2),
    "dropped_pixel": ("QA_RADSAT", 9, 1),       # TM/ETM+ only
    "terrain_occlusion": ("QA_RADSAT", 11, 1),  # OLI only
}


def decode(code: int, layout: dict) -> dict:
    """Field values a single C1 integer encodes under ``layout``."""
    return {name: (code >> first) & ((1 << count) - 1) for name, (first, count) in layout.items()}


def fixed_fields(codes, layout: dict) -> dict:
    """Fields that take one value across every code in the set (the ones the set constrains).

    A field that varies across the set must vary over *all* its possible values, otherwise
    the OR of equalities is not expressible as independent field conditions and a
    translation to C2 needs a different construction. That case does not occur for these
    scripts; raise rather than silently widen the mask if a future code set triggers it.
    """
    decoded = [decode(c, layout) for c in codes]
    fixed = {}
    for name, (_, count) in layout.items():
        values = {d[name] for d in decoded}
        if len(values) == 1:
            fixed[name] = values.pop()
        elif len(values) != (1 << count) or len(codes) != (1 << count):
            raise ValueError(f"code set {codes} partially constrains field {name!r}: {sorted(values)}")
    return fixed


def translate(product: str) -> tuple[Condition, ...]:
    """Collection 2 conditions equivalent to the original C1 code set for ``product``."""
    fixed = fixed_fields(C1_CODES[product], C1_LAYOUTS[product])
    conditions = []
    for name, value in fixed.items():
        if name == "radsat_count":
            raise ValueError("a constrained saturation count has no C2 per-field equivalent")
        band, first, count = C2_FIELDS[name]
        conditions.append(Condition(band, first, count, value))
    return tuple(sorted(conditions, key=lambda c: (c.band, c.first_bit)))


# Resolved once; printed in docs/DECISIONS.md.
SR_TM = translate("sr_tm")
SR_OLI = translate("sr_oli")
TOA_TM = translate("toa_tm")
TOA_OLI = translate("toa_oli")


def ee_mask(image, spec):
    """Earth Engine mask image (1 = keep) for ``spec`` applied to ``image``'s QA bands."""
    import ee

    mask = ee.Image.constant(1)
    for c in spec:
        field = image.select(c.band).rightShift(c.first_bit).bitwiseAnd((1 << c.bit_count) - 1)
        mask = mask.And(field.eq(c.value))
    return mask


def np_mask(qa_pixel: np.ndarray, qa_radsat: np.ndarray, spec) -> np.ndarray:
    """NumPy twin of `ee_mask`, for tests and local verification."""
    bands = {"QA_PIXEL": np.asarray(qa_pixel), "QA_RADSAT": np.asarray(qa_radsat)}
    keep = np.ones(np.broadcast(bands["QA_PIXEL"], bands["QA_RADSAT"]).shape, dtype=bool)
    for c in spec:
        keep &= ((bands[c.band] >> c.first_bit) & ((1 << c.bit_count) - 1)) == c.value
    return keep
