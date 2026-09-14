"""
Port of ``harmonicRegressionFit`` and ``harmonicRegression`` (OriginalCodes/HarmonicData.js).

Reproduced as written, including behaviors that look unintended (D-HR-1..4):
  * amplitude = hypot(cos, sin) * 5
  * the ``length`` argument is accepted and ignored
  * ``harmonicRegression``'s "RMSE" is sum_i sqrt((y_i - fit_i)^2 / n) and its "fit" is
    sum_i fit_i / n — a mean of absolute errors scaled by 1/sqrt(n), not an RMSE
"""

import math

import ee


def add_variables(image, epoch: str):
    """CustomExport ``addVariables``: t = fractional years since ``epoch``; constant = 1; float."""
    years = image.date().difference(ee.Date(epoch), "year")
    return image.addBands(ee.Image(years).rename("t")).addBands(ee.Image.constant(1)).float()


def _with_harmonics(imgcol):
    def add(image):
        time_radians = image.select("t").multiply(2 * math.pi)
        return image.addBands(time_radians.cos().rename("cos")).addBands(time_radians.sin().rename("sin"))

    return imgcol.map(add)


def _coefficients(imgs, independents, dependent):
    ind = ee.List(independents)
    trend = imgs.select(ind.add(dependent)).reduce(ee.Reducer.linearRegression(ind.length(), 1))
    coef = trend.select("coefficients").arrayProject([0]).arrayFlatten([ind])
    amplitude = coef.addBands(coef.select("cos").hypot(coef.select("sin")).multiply(5).rename("amplitude")).select("amplitude")
    return coef, amplitude


def harmonic_regression_fit(independents, dependent, imgcol, length=None):
    """Returns ``(FitAndError, amplitude, harmonicTrendCoef)``.

    FitAndError: ImageCollection with bands HarmonicFit, Observation, SE per input image.
    """
    imgs = _with_harmonics(imgcol)
    coef, amplitude = _coefficients(imgs, independents, dependent)
    hifz = imgs.map(lambda image: image.set("system:time_start", ee.Date(image.get("system:time_start"))))

    def fit_and_error(subimage):
        fit = (
            subimage.select(independents)
            .multiply(ee.Image(coef))
            .reduce("sum")
            .rename("fit")
            .set("system:time_start", ee.Date(subimage.get("system:time_start")))
        )
        error = subimage.select(dependent).subtract(fit).pow(2).rename("SE")
        return fit.addBands(subimage.select(dependent)).addBands(error).rename(["HarmonicFit", "Observation", "SE"])

    return hifz.map(fit_and_error), amplitude, coef


def harmonic_regression(independents, dependent, imgcol, length=None):
    """``harmonicRegression`` — single image: fit, RMSE, coefficients, amplitude.

    Not called by either driver script (DisturbanceDetectionAlgorithm's call is commented
    out); ported for completeness.
    """
    imgs = _with_harmonics(imgcol)
    coef, amplitude = _coefficients(imgs, independents, dependent)
    hifz = imgs.map(lambda image: image.set("system:time_start", ee.Date(image.get("system:time_start"))))
    n = hifz.size()

    def fit_and_error(subimage):
        fit = subimage.select(independents).multiply(ee.Image(coef)).reduce("sum").rename("fit")
        error = subimage.select(dependent).subtract(fit).pow(2).divide(n).sqrt().rename("RMSE")
        return fit.divide(n).addBands(error).set("system:time_start", subimage.get("system:time_start"))

    per_image = hifz.map(fit_and_error)
    return (
        per_image.sum()
        .addBands(coef)
        .addBands(amplitude)
        .set("system:time_start", per_image.get("system:time_start"))
    )
