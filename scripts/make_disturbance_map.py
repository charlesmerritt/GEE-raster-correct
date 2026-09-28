"""Map of the p17/r38 disturbance rasters (2007-2016)."""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import rasterio
from matplotlib.colors import BoundaryNorm, LinearSegmentedColormap
from rasterio.enums import Resampling

RUN = Path("data/runs/disturbance-p17-r38-MovAvgRange3-mif4-tol3")
TAG = "2007-2016-p17-r38-MovAvgRange3-mif4-tol3"
OUT = Path("data/runs/disturbance-p17-r38-MovAvgRange3-mif4-tol3/disturbance_map.png")
YEARS = json.loads((RUN / "manifest.json").read_text())["histDist_band_years"]

INK, MUTED, SURFACE = "#1a1c1e", "#5d6266", "#ffffff"
# Sequential, one hue (blue), light -> dark: year order is magnitude, not identity.
RAMP = LinearSegmentedColormap.from_list("seq_blue", ["#dbe9f6", "#96c0e0", "#4a8fc4", "#1d5c96", "#0b3055"])
GREY = "#e8eaec"  # undisturbed forest/background


def read(path, out_shape=None):
    with rasterio.open(path) as src:
        shape = out_shape or (src.height, src.width)
        arr = src.read(out_shape=(src.count, *shape), resampling=Resampling.nearest)
        nodata = src.nodata
    arr = np.where(arr == nodata, np.nan, arr)
    return arr


DECIM = (6641 // 3, 8641 // 3)
last = read(RUN / f"lastDist-{TAG}.tif", DECIM)[0]
hist = read(RUN / f"histDist-{TAG}.tif", DECIM)

# lastDist: year of most recent detected disturbance, clipped to the exported window.
last_in = np.where((last >= YEARS[0]) & (last <= YEARS[-1]), last, np.nan)
# histDist: one band per year, value = the year where disturbed. Count of disturbed years.
count = np.nansum(np.isfinite(hist) & (hist > 0), axis=0).astype(float)
count[count == 0] = np.nan
# histDist carries zeros outside the scene footprint; lastDist's nodata marks it properly.
count[~np.isfinite(last)] = np.nan
last_in[~np.isfinite(last)] = np.nan

# Per-year disturbed pixel counts, at full resolution, for the timeline.
full = read(RUN / f"histDist-{TAG}.tif")
per_year = [(int(y), int(np.nansum(np.isfinite(full[i]) & (full[i] > 0)))) for i, y in enumerate(YEARS)]
ACRE_PER_PX = (30 * 30) / 4046.86

fig = plt.figure(figsize=(13.5, 7.6), dpi=170, facecolor=SURFACE)
gs = fig.add_gridspec(2, 2, height_ratios=[3.1, 1.0], hspace=0.28, wspace=0.12,
                      left=0.045, right=0.975, top=0.86, bottom=0.09)

fig.text(0.045, 0.955, "Detected forest disturbance, 2007-2016", size=17, color=INK, weight="semibold")
fig.text(0.045, 0.915, "Landsat path 17 / row 38, north Florida - south Georgia  ·  30 m pixels  ·  "
                       "IFZ moving-average detector (range 3, mif 4, tol 3)", size=9.5, color=MUTED)

# --- Panel 1: year of most recent disturbance -----------------------------------------
ax = fig.add_subplot(gs[0, 0])
ax.set_facecolor(GREY)
bounds = np.arange(YEARS[0] - 0.5, YEARS[-1] + 1.5)
im = ax.imshow(last_in, cmap=RAMP, norm=BoundaryNorm(bounds, RAMP.N), interpolation="nearest")
ax.set_title("Most recent disturbance year", size=11.5, color=INK, pad=7, loc="left")
ax.set_xticks([]); ax.set_yticks([])
for s in ax.spines.values():
    s.set_visible(False)
cb = fig.colorbar(im, ax=ax, fraction=0.037, pad=0.015, ticks=YEARS[::2])
cb.ax.tick_params(labelsize=8.5, colors=MUTED, length=0)
cb.outline.set_visible(False)

# --- Panel 2: number of disturbed years ----------------------------------------------
ax2 = fig.add_subplot(gs[0, 1])
ax2.set_facecolor(GREY)
top = int(np.nanmax(count))
cb2 = np.arange(0.5, top + 1.5)
im2 = ax2.imshow(count, cmap=RAMP, norm=BoundaryNorm(cb2, RAMP.N), interpolation="nearest")
ax2.set_title(f"Number of years disturbed (1-{top})", size=11.5, color=INK, pad=7, loc="left")
ax2.set_xticks([]); ax2.set_yticks([])
for s in ax2.spines.values():
    s.set_visible(False)
cbar2 = fig.colorbar(im2, ax=ax2, fraction=0.037, pad=0.015, ticks=range(1, top + 1))
cbar2.ax.tick_params(labelsize=8.5, colors=MUTED, length=0)
cbar2.outline.set_visible(False)

# --- Panel 3: area disturbed per year ------------------------------------------------
ax3 = fig.add_subplot(gs[1, :])
years = [y for y, _ in per_year]
acres = [n * ACRE_PER_PX for _, n in per_year]
bars = ax3.bar(years, acres, width=0.62, color="#1d5c96", linewidth=0)
for b in bars:
    b.set_path_effects([])
ax3.set_title("Area detected as disturbed each year", size=11.5, color=INK, pad=6, loc="left")
ax3.set_xticks(years)
ax3.tick_params(labelsize=9, colors=MUTED, length=0)
ax3.set_ylabel("thousand acres", size=9, color=MUTED)
ax3.yaxis.set_major_formatter(lambda v, _: f"{v/1000:,.0f}")
ax3.grid(axis="y", color="#eef0f2", linewidth=1)
ax3.set_axisbelow(True)
for side in ("top", "right", "left"):
    ax3.spines[side].set_visible(False)
ax3.spines["bottom"].set_color("#d6d9dc")
peak = max(range(len(acres)), key=lambda i: acres[i])
ax3.annotate(f"{acres[peak]/1000:,.0f}k ac", (years[peak], acres[peak]), textcoords="offset points",
             xytext=(0, 5), ha="center", size=9, color=INK)

fig.text(0.045, 0.022, "Grey = no disturbance detected in the window, or outside the scene footprint.",
         size=8.5, color=MUTED)
fig.savefig(OUT, facecolor=SURFACE)
print(OUT, [(y, round(a)) for y, a in zip(years, acres)])
