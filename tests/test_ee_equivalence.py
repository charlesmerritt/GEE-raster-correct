"""
Run the ported Earth Engine graphs on synthetic constant images and compare one pixel
against tests/reference.py. Skipped without Earth Engine credentials.
"""

from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from tests import reference

pytestmark = pytest.mark.ee
POINT = [-82.0, 31.7]


def _collection(ee, times, values, band):
    images = [
        ee.Image.constant(float(v)).rename(band).float().set("system:time_start", reference.ms(t))
        for t, v in zip(times, values, strict=True)
    ]
    return ee.ImageCollection(images)


def _at_point(ee, image):
    return image.reduceRegion(ee.Reducer.first(), ee.Geometry.Point(POINT), 30).getInfo()


def test_harmonic_regression_fit_matches_numpy(ee_session):
    ee = ee_session
    from geepipe import harmonic

    rng = np.random.default_rng(7)
    epoch = datetime(2014, 1, 1, tzinfo=UTC)
    times = sorted(epoch + timedelta(days=int(d)) for d in rng.choice(3 * 365, size=40, replace=False))
    t_years = np.array([(t - epoch).days / 365.25 for t in times])  # overwritten below with EE's own t
    y = 0.05 + 0.01 * t_years + 0.03 * np.cos(2 * np.pi * t_years) - 0.02 * np.sin(2 * np.pi * t_years) + rng.normal(0, 0.005, 40)

    col = _collection(ee, times, y, "wetness").map(lambda im: harmonic.add_variables(im, "2014-01-01"))
    # Use EE's fractional-year definition for the reference, so only the regression is under test.
    t_ee = np.array(col.aggregate_array("system:time_start").map(
        lambda ms: ee.Date(ms).difference(ee.Date("2014-01-01"), "year")).getInfo())
    t_years[:] = t_ee
    expected = reference.harmonic_stats(t_years, y)

    fit, amplitude, coef = harmonic.harmonic_regression_fit(["constant", "t", "cos", "sin"], "wetness", col, 3)
    stats = (
        fit.select("HarmonicFit").max().rename("max")
        .addBands(fit.select("HarmonicFit").min().rename("min"))
        .addBands(fit.select("HarmonicFit").mean().rename("mean"))
        .addBands(fit.select("SE").sum().sqrt().rename("rmse"))
        .addBands(amplitude.rename("amp"))
        .addBands(coef)
    )
    got = _at_point(ee, stats)
    for k in ("max", "min", "mean", "rmse", "amp"):
        assert got[k] == pytest.approx(expected[k], rel=1e-4, abs=1e-6), k  # float32 bands
    for k, v in expected["coefficients"].items():
        assert got[k] == pytest.approx(v, rel=1e-3, abs=1e-5), k


def test_movavg_and_rule_match_numpy(ee_session):
    ee = ee_session
    from geepipe import disturbance, movavg
    from geepipe.config import pipeline_config

    cfg = pipeline_config()["disturbance"]
    # Forest (IFZ ~1) through mid-2009, clearcut (IFZ ~9) after, one scene every ~40 days.
    times = [datetime(2004, 1, 10, tzinfo=UTC) + timedelta(days=40 * i) for i in range(int(15 * 365 / 40))]
    rng = np.random.default_rng(3)
    ifz = np.array([(1.0 if t < datetime(2009, 6, 1, tzinfo=UTC) else 9.0) + rng.normal(0, 0.3) for t in times])

    col = _collection(ee, times, ifz, "IFZ")
    expected = reference.movavg(times, ifz, cfg["avg_range"], cfg["avg_range"], cfg["tol_par"])

    mov = movavg.movavg(col, "IFZ", cfg["avg_range"], cfg["avg_range"], cfg["tol_par"])
    sample = mov.toBands()
    got = _at_point(ee, sample)
    ids = mov.aggregate_array("system:index").getInfo()  # joins rewrite system:index
    for idx, row in zip(ids, expected, strict=True):
        for band, value in row.items():
            actual = got[f"{idx}_{band}"]
            if np.isnan(value):
                assert actual is None, (idx, band)
            else:
                assert actual == pytest.approx(value, rel=1e-4, abs=1e-4), (idx, band)

    out_start, out_end = datetime(2007, 1, 1, tzinfo=UTC), datetime(2016, 12, 31, tzinfo=UTC)
    detected = disturbance.detect(col, "2007-01-01", "2016-12-31", cfg)
    year = _at_point(ee, detected["distyear"]).get("constant")
    assert year == reference.last_disturbance_year(times, expected, cfg, out_start, out_end)
    assert year == 2009
