"""The C2 masks must accept exactly the pixels the original C1 equality codes accepted."""

import json
import re
from itertools import product

import numpy as np
import pytest

from geepipe import qa
from geepipe.data_access import repo_root

REFS = repo_root() / "docs" / "references" / "qa_bitmasks"


def test_decoded_original_codes():
    assert qa.decode(66, qa.C1_LAYOUTS["sr_tm"]) == {
        "fill": 0, "clear": 1, "water": 0, "cloud_shadow": 0, "snow": 0, "cloud": 0, "cloud_conf": 1}
    assert qa.decode(322, qa.C1_LAYOUTS["sr_oli"])["cirrus_conf"] == 1
    for code, sat in zip((672, 676, 680, 684), range(4), strict=True):
        d = qa.decode(code, qa.C1_LAYOUTS["toa_tm"])
        assert d == {"fill": 0, "dropped_pixel": 0, "radsat_count": sat, "cloud": 0,
                     "cloud_conf": 1, "shadow_conf": 1, "snow_conf": 1}
    for code, sat in zip((2720, 2724, 2728, 2732), range(4), strict=True):
        d = qa.decode(code, qa.C1_LAYOUTS["toa_oli"])
        assert d["radsat_count"] == sat and d["cirrus_conf"] == 1 and d["terrain_occlusion"] == 0


@pytest.mark.parametrize("product_key", list(qa.C1_CODES))
def test_translation_is_equivalent_over_every_c1_value(product_key):
    """Enumerate every C1 QA integer, re-encode its fields at their C2 positions, and
    require the C2 mask to agree with ``value in original_codes``."""
    layout = qa.C1_LAYOUTS[product_key]
    width = max(first + count for first, count in layout.values())
    values = np.arange(1 << width)
    original = np.isin(values, qa.C1_CODES[product_key])

    qa_pixel = np.zeros_like(values)
    qa_radsat = np.zeros_like(values)
    for name, (first, count) in layout.items():
        field = (values >> first) & ((1 << count) - 1)
        if name == "radsat_count":
            continue  # no single C2 field; asserted unconstrained below
        band, c2_first, c2_count = qa.C2_FIELDS[name]
        assert c2_count == count, name
        if band == "QA_PIXEL":
            qa_pixel |= field << c2_first
        else:
            qa_radsat |= field << c2_first

    translated = qa.np_mask(qa_pixel, qa_radsat, qa.translate(product_key))
    assert np.array_equal(translated, original)


def test_new_c2_only_flags_do_not_change_the_mask():
    """Dilated cloud (bit 1), L8 cirrus flag (bit 2) and QA_RADSAT band-saturation bits have
    no C1 counterpart in these codes; flipping them must not change the result."""
    base = (1 << 6) | (1 << 8)  # clear, cloud conf low
    for extra, radsat in product((0, 1 << 1, 1 << 2), (0, 0b1111111)):
        assert qa.np_mask(np.array([base | extra]), np.array([radsat]), qa.SR_TM)[0]


def _c2_stac_bits(dataset: str, band: str) -> dict:
    d = json.loads((REFS / f"{dataset}.json").read_text())
    (b,) = [b for b in d["summaries"]["eo:bands"] if b["name"] == band]
    return {p["description"].lower(): (p["first_bit"], p["bit_count"]) for p in b["gee:bitmask"]["bitmask_parts"]}


@pytest.mark.parametrize("dataset", ["LANDSAT_LT05_C02_T1_TOA", "LANDSAT_LE07_C02_T1_TOA", "LANDSAT_LC08_C02_T1_TOA",
                                     "LANDSAT_LT05_C02_T1_L2", "LANDSAT_LE07_C02_T1_L2", "LANDSAT_LC08_C02_T1_L2"])
def test_c2_positions_match_catalog(dataset):
    pixel = _c2_stac_bits(dataset, "QA_PIXEL")
    radsat = _c2_stac_bits(dataset, "QA_RADSAT")
    expect = {
        "fill": "fill", "cloud": "cloud", "cloud_shadow": "cloud shadow", "snow": "snow", "clear": "clear",
        "water": "water", "cloud_conf": "cloud confidence", "shadow_conf": "cloud shadow confidence",
    }
    for field, desc in expect.items():
        assert pixel[desc] == qa.C2_FIELDS[field][1:], (dataset, field)
    snow_key = next(k for k in pixel if k.replace(" ", "") == "snow/iceconfidence")
    assert pixel[snow_key] == qa.C2_FIELDS["snow_conf"][1:]
    if "LC08" in dataset:
        assert pixel["cirrus confidence"] == qa.C2_FIELDS["cirrus_conf"][1:]
        occl = next(k for k in radsat if "occlusion" in k)
        assert radsat[occl] == qa.C2_FIELDS["terrain_occlusion"][1:]
    else:
        assert radsat["dropped pixel"] == qa.C2_FIELDS["dropped_pixel"][1:]


def _c1_bits(filename: str, band: str) -> dict:
    """(description -> (first_bit, bit_count)) for ``band`` in a recovered C1 jsonnet file."""
    text = (REFS / filename).read_text()
    start = text.index("bitmask_parts", text.index(f"name: '{band}'"))
    end = text.index("total_bit_count", start)
    parts, depth, current = {}, 0, {}
    # Keys of a bitmask part sit at depth 2 below "bitmask_parts: [" ( [ -> 1, { -> 2 );
    # the nested `values` entries are deeper and must not overwrite them.
    for token in re.finditer(r"[\[\]{}]|description: '([^']+)'|first_bit: (\d+)|bit_count: (\d+)", text[start:end]):
        tok = token.group(0)
        if tok in "[{":
            depth += 1
        elif tok in "]}":
            if depth == 2 and current:
                parts[current["description"].lower()] = (current["first_bit"], current["bit_count"])
                current = {}
            depth -= 1
        elif depth == 2:
            if token.group(1):
                current["description"] = token.group(1)
            elif token.group(2):
                current["first_bit"] = int(token.group(2))
            else:
                current["bit_count"] = int(token.group(3))
    return parts


@pytest.mark.parametrize(("filename", "band", "layout", "names"), [
    ("LANDSAT_LT05_C01_T1_SR.jsonnet", "pixel_qa", "sr_tm",
     {"fill": "fill", "clear": "clear", "water": "water", "cloud_shadow": "cloud shadow", "snow": "snow",
      "cloud": "cloud", "cloud_conf": "cloud confidence"}),
    ("LANDSAT_LC08_C01_T1_SR.jsonnet", "pixel_qa", "sr_oli",
     {"cirrus_conf": "cirrus confidence", "terrain_occlusion": "terrain occlusion", "cloud_conf": "cloud confidence"}),
    ("LT05_C01.libsonnet", "BQA", "toa_tm",
     {"fill": "designated fill", "dropped_pixel": "designated pixel", "radsat_count": "radiometric saturation",
      "cloud": "cloud", "cloud_conf": "cloud confidence", "shadow_conf": "cloud shadow confidence",
      "snow_conf": "snow / ice confidence"}),
    ("LE07_C01.libsonnet", "BQA", "toa_tm", {"dropped_pixel": "designated pixel", "snow_conf": "snow / ice confidence"}),
    ("LC08_C01.libsonnet", "BQA", "toa_oli",
     {"terrain_occlusion": "terrain occlusion", "cirrus_conf": "cirrus confidence", "radsat_count": "radiometric saturation"}),
])
def test_c1_layouts_match_recovered_catalog(filename, band, layout, names):
    parts = _c1_bits(filename, band)
    for field, desc in names.items():
        assert parts[desc] == qa.C1_LAYOUTS[layout][field], (filename, field)
