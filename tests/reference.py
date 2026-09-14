"""Plain NumPy statements of what the Earth Engine graphs should compute, per pixel."""

from datetime import UTC, datetime

import numpy as np


def ms(dt: datetime) -> int:
    return int(dt.replace(tzinfo=UTC).timestamp() * 1000)


def harmonic_stats(t_years: np.ndarray, y: np.ndarray) -> dict:
    """CustomExport outputs for one pixel: OLS on [1, t, cos 2πt, sin 2πt] (EE's
    linearRegression reducer is ordinary least squares)."""
    x = np.column_stack([np.ones_like(t_years), t_years, np.cos(2 * np.pi * t_years), np.sin(2 * np.pi * t_years)])
    coef, *_ = np.linalg.lstsq(x, y, rcond=None)
    fit = x @ coef
    se = (y - fit) ** 2
    return {
        "coefficients": dict(zip(["constant", "t", "cos", "sin"], coef, strict=True)),
        "max": fit.max(), "min": fit.min(), "mean": fit.mean(),
        "rmse": np.sqrt(se.sum()),                  # not divided by n (D-HR-2)
        "amp": np.hypot(coef[2], coef[3]) * 5,      # (D-HR-1)
    }


def _add_years(dt: datetime, years: int) -> datetime:
    return dt.replace(year=dt.year + years)


def movavg(times: list[datetime], ifz: np.ndarray, back: int, fwd: int, tol_par: float) -> list[dict]:
    """geepipe.movavg for one pixel. Windows: back [t-3y, t), fwd [t, t+3y), after (t, t+3y)."""
    out = []
    for t, value in zip(times, ifz, strict=True):
        in_back = np.array([_add_years(t, -back) <= s < t for s in times])
        in_fwd = np.array([t <= s < _add_years(t, fwd) for s in times])
        in_after = np.array([t < s < _add_years(t, fwd) for s in times])
        bma = ifz[in_back].mean() if in_back.any() else np.nan
        sd = ifz[in_back].std(ddof=0) if in_back.any() else np.nan  # EE stdDev = population
        fma = ifz[in_fwd].mean()
        out.append({
            "IFZ": value, "MeanIFZBackward": bma, "MeanIFZForward": fma,
            "tolLimit": bma + tol_par * sd,
            "distMedian": np.median(ifz[in_after]) if in_after.any() else np.nan,
            "magnitude": fma - bma,
        })
    return out


def last_disturbance_year(times, rows, cfg, output_start: datetime, output_end: datetime):
    """distyear for one pixel: latest scene year in [output_start, output_end) passing the rule."""
    year = None
    for t, r in zip(times, rows, strict=True):
        passes = (
            r["MeanIFZBackward"] < cfg["mib_lt"] and r["MeanIFZForward"] > cfg["mif_par"]
            and r["magnitude"] > cfg["magnitude_gt"] and r["tolLimit"] < r["distMedian"]
        )
        if passes and output_start <= t < output_end:
            year = t.year
    return year
