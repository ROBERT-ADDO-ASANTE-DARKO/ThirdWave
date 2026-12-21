"""
dam_spillage_s2_mndwi.py — Sentinel-2 optical (MNDWI) before / during / after
water mapping for the 2023 Akosombo / Lower Volta dam-spillage flood.

Companion to dam_spillage_sar_comparison.py. That script uses Sentinel-1
radar because radar sees through cloud; this one uses Sentinel-2 optical,
which is cloudier but -- when a clear-enough scene exists -- gives a
sharper, speckle-free water map via MNDWI (Modified Normalized Difference
Water Index):

    MNDWI = (Green_B03 - SWIR_B11) / (Green_B03 + SWIR_B11)      water: MNDWI > MNDWI_THR

Covers Akosombo and the 2017/2020 Weija events (see run()). Checked
scene-by-scene: the 2026 Weija spillages have no usable low-cloud
Sentinel-2 scene near their (short, flashy) peaks -- 2026-05-27 itself is
92% cloud -- so radar is the only option for those two.

For Akosombo, the peak and recession windows have near-clear passes, but
the immediate pre-flood period (Aug-Sep 2023) is uniformly ~85-99% cloud
over this AOI -- there is NO usable rainy-season baseline. So the baseline
here is a DRY-SEASON REFERENCE: a near-cloud-free scene from ~9 months
before the flood, representing the Volta's normal (dam-regulated, stable)
extent. Standard practice when no clean pre-event scene exists; the
tradeoff is that seasonal-not-flood differences also show up and should be
read as noise near the margins.

    baseline (dry-season ref)  2022-12-29   ~1%  cloud
    peak                       2023-10-15   ~14% cloud   (6 days into the flood, in the peak window)
    recession                  2023-11-29   ~5%  cloud   (one day off the SAR script's recession date)

Cloud honesty: every scene has SOME cloud. Cloudy / cloud-shadow pixels
(from the L2A SCL band) are masked to NaN, and the cloud-masked fraction
of the AOI is reported per scene (aoi_cloud_masked_pct). Those gaps are
no longer simply excluded, though -- see _sar_fill(): wherever
dam_spillage_sar_comparison.py has already been run for the same event,
its independent Sentinel-1 SAR estimate (cloud-proof, but noisier) is
used to patch the specific pixels MNDWI couldn't see through cloud,
reported per scene as cloud_filled_km2. Only pixels with NO usable scene
from EITHER sensor remain a true LOWER BOUND -- stated in the output's
`note` field, which reports that remaining gap, not the original
(pre-fill) cloud fraction.

Usage
-----
    python3 dam_spillage_s2_mndwi.py
"""

from __future__ import annotations

import json
import logging
import warnings
from pathlib import Path

import numpy as np
from scipy import ndimage
from PIL import Image
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import odc.stac
import pystac_client
import planetary_computer

warnings.filterwarnings("ignore")
logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger(__name__)

HERE = Path(__file__).parent
OUT_DIR = HERE / "data" / "dam_spillage_s2"
SAR_OUT_DIR = HERE / "data" / "dam_spillage_sar"

RES_DEG = 0.00045                    # ~50 m; finer than the SAR grid, to use S2's resolution
MNDWI_THR = 0.0                      # standard MNDWI open-water cutoff
MIN_BLOB_PX = 12                     # optical is cleaner than SAR; small blob filter still helps
SCL_BAD = {0, 1, 3, 8, 9, 10}        # no-data, saturated, cloud shadow, cloud (med/high), thin cirrus

# Kept as module-level defaults so the Akosombo call below (and any external
# importer written before this was generalized) keeps working unchanged.
BBOX = (0.35, 6.00, 0.50, 6.15)      # Mepe / lower Volta reach -- same as the SAR script
SCENES = {
    "baseline": "2022-12-29",   # dry-season reference -- no usable rainy-season pre-flood scene (see docstring)
    "peak": "2023-10-15",
    "recession": "2023-11-29",
}


def _has_dn_offset(item) -> bool:
    """True if this item's L2A processing baseline is >= 04.00, the point
    ESA started subtracting 1000 (BOA_ADD_OFFSET) from stored reflectance
    DN. Determined from the item's own `s2:processing_baseline` STAC tag,
    NOT the `np.nanmax(band) > 100` heuristic this used to use -- confirmed
    (while fixing the same bug in channel_encroachment_timeseries.py) that
    raw L2A reflectance DN is in the thousands regardless of baseline, so
    that heuristic was true for every scene and wrongly applied the -1000
    correction to pre-04.00 scenes too. For this script specifically, every
    SCENES date used by run() predates baseline 04.00 (Jan 2022) except
    Akosombo's, which already lands >= 04.00 at every phase -- so this was
    a uniform, same-direction bias within each event (not a cross-era jump
    like the time series bug), but still wrong: it shifted the absolute
    MNDWI_THR=0.0 cutoff for every pre-2022 scene."""
    bp = item.properties.get("s2:processing_baseline")
    if not bp:
        return False
    try:
        parts = tuple(int(p) for p in bp.split("."))
    except ValueError:
        return False
    return parts >= (4, 0)


def _pixel_area_km2(bbox, shape_rc) -> float:
    minlon, minlat, maxlon, maxlat = bbox
    rows, cols = shape_rc
    lat0 = (minlat + maxlat) / 2
    dlon_m = (maxlon - minlon) / cols * 111_320.0 * np.cos(np.radians(lat0))
    dlat_m = (maxlat - minlat) / rows * 110_574.0
    return (dlon_m * dlat_m) / 1e6


def _load_scene(catalog, bbox, date: str, search_days: int = 3):
    """MNDWI + validity mask for the clearest S2 L2A scene within
    +/-search_days of `date`, on a common EPSG:4326 grid. Picks by ACTUAL
    cloud/invalid fraction over this specific (small) AOI, not the scene's
    tile-wide eo:cloud_cover -- those can disagree a lot for a small bbox
    (confirmed on WEIJA-DAM-FLOOD-2020-10-11: the lowest-tile-cloud
    candidate was 100% cloud right over this AOI while a higher-tile-cloud
    candidate the same day was clear here)."""
    from datetime import datetime, timedelta
    d = datetime.strptime(date, "%Y-%m-%d")
    lo = (d - timedelta(days=search_days)).strftime("%Y-%m-%d")
    hi = (d + timedelta(days=search_days)).strftime("%Y-%m-%d")
    items = list(catalog.search(
        collections=["sentinel-2-l2a"], bbox=list(bbox), datetime=f"{lo}/{hi}",
    ).item_collection())
    if not items:
        raise RuntimeError(f"no Sentinel-2 scene near {date}")
    items.sort(key=lambda it: it.properties.get("eo:cloud_cover", 100))

    minlon, minlat, maxlon, maxlat = bbox
    best = None
    for item in items[:8]:
        ds = odc.stac.load(
            [item], bands=["B03", "B11", "SCL"], crs="EPSG:4326", resolution=RES_DEG,
            x=(minlon, maxlon), y=(minlat, maxlat), chunks={},
            resampling={"B03": "bilinear", "B11": "bilinear", "SCL": "nearest"},
        ).isel(time=0)

        green = ds["B03"].values.astype(np.float64)
        swir = ds["B11"].values.astype(np.float64)
        scl = ds["SCL"].values

        # Convert raw DN to reflectance; only subtract BOA_ADD_OFFSET's
        # -1000 for scenes that actually have it (see _has_dn_offset).
        offset = 1000.0 if _has_dn_offset(item) else 0.0
        green = (green - offset) / 10000.0
        swir = (swir - offset) / 10000.0

        denom = green + swir
        mndwi = np.where(np.abs(denom) > 1e-6, (green - swir) / denom, np.nan)

        # MNDWI is mathematically bounded to [-1, 1]; anything outside that
        # is a numerical artifact, not real data -- confirmed over the
        # Densu estuary/open-ocean strip near Weija, where SWIR reflectance
        # sits near zero and atmospheric correction (tuned for land, not
        # seawater) goes unstable, producing e.g. MNDWI=2.28 on one scene.
        # Left unfiltered, that got misread as "no water in the baseline,
        # water at peak" over the ocean itself -- a false "new flood" the
        # width of the whole coastline. Treat out-of-range values as
        # invalid, same as a cloud pixel.
        out_of_range = np.abs(mndwi) > 1.0
        bad = np.isin(scl, list(SCL_BAD)) | ~np.isfinite(mndwi) | out_of_range
        mndwi[bad] = np.nan
        cloud_frac = float(bad.mean())
        scene_date = item.properties["datetime"][:10]
        log.info("  %s candidate %s: AOI cloud/invalid %.0f%% (tile-wide %.0f%%)",
                 date, scene_date, cloud_frac * 100, item.properties.get("eo:cloud_cover", -1))
        if best is None or cloud_frac < best[2]:
            best = (mndwi, scene_date, cloud_frac)
        if cloud_frac < 0.05:
            break
    return best


def _water(mndwi: np.ndarray) -> np.ndarray:
    return np.isfinite(mndwi) & (mndwi > MNDWI_THR)


def _despeckle(mask: np.ndarray) -> np.ndarray:
    labels, n = ndimage.label(mask)
    if not n:
        return mask
    sizes = ndimage.sum(np.ones_like(labels), labels, index=np.arange(1, n + 1))
    keep = [i + 1 for i, s in enumerate(sizes) if s >= MIN_BLOB_PX]
    return np.isin(labels, keep) if keep else np.zeros_like(mask)


def _sar_fill(phase: str, event_id: str, out_shape) -> np.ndarray | None:
    """SAR's own best absolute-water estimate for `phase`, resampled onto
    the MNDWI grid (`out_shape`) -- used to patch pixels Sentinel-2
    couldn't see through cloud. Returns None if dam_spillage_sar_comparison.py
    hasn't been run for this event (opportunistic: events without a SAR
    run keep the old MNDWI-only, cloud-excluded behavior unchanged).

    SAR has no notion of "the unmodified baseline/peak/recession scene",
    only a change-detection delta against its own baseline -- so each
    phase maps to SAR's own best absolute-water read for that date:
      baseline  -> baseline_water
      peak      -> baseline_water | new_at_peak
      recession -> baseline_water | still_flooded
    """
    masks_path = SAR_OUT_DIR / f"{event_id}_sar_masks.npz"
    if not masks_path.exists():
        return None
    d = np.load(masks_path)
    if phase == "baseline":
        sar_mask = d["baseline_water"]
    elif phase == "peak":
        sar_mask = d["baseline_water"] | d["new_at_peak"]
    else:
        sar_mask = d["baseline_water"] | d["still_flooded"]

    # Nearest-neighbor only -- this is a hard boolean mask (same rule
    # backend/routers/flood3d.py's _historical_water_records follows),
    # never bilinear.
    up = Image.fromarray(sar_mask.astype(np.uint8) * 255).resize(
        (out_shape[1], out_shape[0]), Image.Resampling.NEAREST,
    )
    return np.array(up) > 0


def run_event(catalog, *, bbox, scenes, event_id, title, out_name, baseline_is_dry_season_ref=True, search_days=3):
    mndwi, dates, cloud = {}, {}, {}
    for phase, date in scenes.items():
        mndwi[phase], dates[phase], cloud[phase] = _load_scene(catalog, bbox, date, search_days=search_days)

    shape_rc = mndwi["baseline"].shape
    px_km2 = _pixel_area_km2(bbox, shape_rc)

    w = {p: _water(mndwi[p]) for p in SCENES}
    valid = {p: np.isfinite(mndwi[p]) for p in SCENES}

    # Hybrid cloud-gap fill: wherever Sentinel-2 was cloud-masked, patch in
    # Sentinel-1 SAR's own (cloud-proof, but noisier) water estimate for
    # that phase -- see _sar_fill(). Only ADDS water inside cloud-masked
    # pixels; a real MNDWI detection is never overridden. Pixels SAR fills
    # also get promoted from "unknown" to "valid", so they count toward
    # new_flood/receded/still_flooded below instead of being silently
    # excluded like every other cloud-masked pixel still is.
    cloud_filled_km2 = {}
    sar_scene_dates = None
    for phase in SCENES:
        cloud_mask = ~valid[phase]
        if not cloud_mask.any():
            continue
        fill = _sar_fill(phase, event_id, w[phase].shape)
        if fill is None:
            continue
        added = cloud_mask & fill & ~w[phase]
        w[phase] = w[phase] | (cloud_mask & fill)
        valid[phase] = valid[phase] | cloud_mask
        cloud_filled_km2[phase] = round(float(added.sum() * px_km2), 2)
        if sar_scene_dates is None:
            d = np.load(SAR_OUT_DIR / f"{event_id}_sar_masks.npz")
            sar_scene_dates = {p: str(d[f"scene_date_{p}"]) for p in ("baseline", "peak", "recession")}

    both_bp = valid["baseline"] & valid["peak"]
    both_pr = valid["peak"] & valid["recession"]

    new_flood = _despeckle(w["peak"] & ~w["baseline"] & both_bp)
    receded = new_flood & both_pr & ~w["recession"]
    still_flooded = new_flood & both_pr & w["recession"]

    baseline_label = "dry-season reference water" if baseline_is_dry_season_ref else "pre-event baseline water"
    remaining_cloud_pct = {p: round(float((~valid[p]).mean()) * 100, 1) for p in SCENES}

    def _per_phase(d, unit):
        return ", ".join(f"{p} +{d[p]:.2f}{unit}" for p in ("baseline", "peak", "recession") if p in d)

    if cloud_filled_km2:
        note = (
            "Cloud gaps in the optical scene are filled from Sentinel-1 SAR change detection "
            f"(dam_spillage_sar/{event_id}_sar_masks.npz, scene dates: "
            f"{', '.join(f'{p} {sar_scene_dates[p]}' for p in ('baseline', 'peak', 'recession'))}) -- "
            f"{_per_phase(cloud_filled_km2, ' km2')} added this way. Remaining cloud gap (no SAR fill "
            f"available there either) is still a LOWER BOUND: "
            f"{', '.join(f'{p} {remaining_cloud_pct[p]:.1f}%' for p in ('baseline', 'peak', 'recession'))} of the AOI."
        )
    else:
        note = (
            f"new_flood is a LOWER BOUND: {cloud['peak']*100:.0f}% of the AOI was cloud-masked "
            "in the peak scene, so flooding under those clouds is not counted. No Sentinel-1 SAR "
            "masks found for this event (run dam_spillage_sar_comparison.py first) to fill the gap."
        )
    summary = {
        "event_id": event_id,
        "sensor": "Sentinel-2 L2A, MNDWI = (B03-B11)/(B03+B11), water > %.2f" % MNDWI_THR,
        "bbox": list(bbox), "resolution_deg": RES_DEG,
        "scene_dates": dates,
        "aoi_cloud_masked_pct": {p: round(cloud[p] * 100, 1) for p in scenes},
        "cloud_filled_km2": cloud_filled_km2,
        "baseline_open_water_km2": round(float(w["baseline"].sum()) * px_km2, 2),
        "new_flood_at_peak_km2": round(float(new_flood.sum()) * px_km2, 2),
        "receded_by_recession_km2": round(float(receded.sum()) * px_km2, 2),
        "still_flooded_at_recession_km2": round(float(still_flooded.sum()) * px_km2, 2),
        "note": note,
    }

    fig, axes = plt.subplots(2, 3, figsize=(15, 9))
    for ax, phase in zip(axes[0], ("baseline", "peak", "recession")):
        im = ax.imshow(mndwi[phase], cmap="BrBG", vmin=-0.6, vmax=0.6, interpolation="nearest")
        ax.set_title(f"{phase}: {dates[phase]}  (MNDWI, {cloud[phase]*100:.0f}% cloud-masked)")
        ax.set_xticks([]); ax.set_yticks([])
    fig.colorbar(im, ax=axes[0].tolist(), fraction=0.02, label="MNDWI (blue-green = water)")

    axes[1][0].imshow(w["baseline"], cmap="Blues", interpolation="nearest")
    axes[1][0].set_title(f"{baseline_label} ({dates['baseline']})\n{w['baseline'].sum() * px_km2:.1f} km2")
    axes[1][1].imshow(new_flood, cmap="Reds", interpolation="nearest")
    axes[1][1].set_title(f"NEW flood at peak (MNDWI)\n{new_flood.sum() * px_km2:.1f} km2  (lower bound)")
    from matplotlib.colors import ListedColormap
    rec_map = np.zeros(new_flood.shape, dtype=int)
    rec_map[receded] = 1
    rec_map[still_flooded] = 2
    axes[1][2].imshow(rec_map, cmap=ListedColormap(["#f0f0f0", "#27ae60", "#c0392b"]),
                      interpolation="nearest", vmin=0, vmax=2)
    axes[1][2].set_title(f"green = receded by {dates['recession']} ({receded.sum() * px_km2:.1f} km2)\n"
                          f"red = still flooded ({still_flooded.sum() * px_km2:.1f} km2)")
    for ax in axes[1]:
        ax.set_xticks([]); ax.set_yticks([])
    fig.suptitle(f"{title}  --  Sentinel-2 MNDWI, before / during / after", fontsize=13)
    fig.tight_layout()
    out_png = OUT_DIR / f"{out_name}_S2_MNDWI.png"
    fig.savefig(out_png, dpi=110)
    plt.close(fig)
    summary_path = OUT_DIR / f"{out_name}_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2))

    # Persist the per-pixel boolean water masks themselves -- run_event()
    # computes real baseline/peak/recession extent (w, above) but had only
    # ever kept the rendered comparison PNG + scalar km2 stats; the masks
    # are what backend/routers/flood3d.py's historical-event mode drapes
    # over GEM-15 terrain for a real (not simulated) 3D view of this event.
    masks_path = OUT_DIR / f"{out_name}_masks.npz"
    np.savez_compressed(
        masks_path,
        water_baseline=w["baseline"], water_peak=w["peak"], water_recession=w["recession"],
        bbox=np.array(bbox, dtype=np.float64), res_deg=np.float64(RES_DEG),
    )
    log.info("saved -> %s", out_png)
    log.info("saved -> %s", summary_path)
    log.info("saved -> %s", masks_path)
    log.info("%s S2: +%.1f km2 new flood at peak (%.0f%% AOI cloud-masked -> lower bound), "
             "%.1f km2 still flooded by %s",
             event_id, summary["new_flood_at_peak_km2"], cloud["peak"] * 100,
             summary["still_flooded_at_recession_km2"], dates["recession"])
    return summary


def run():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    catalog = pystac_client.Client.open(
        "https://planetarycomputer.microsoft.com/api/stac/v1",
        modifier=planetary_computer.sign_inplace,
    )
    run_event(
        catalog, bbox=BBOX, scenes=SCENES, event_id="AKOSOMBO-DAM-SPILLAGE-2023-09-15",
        title="Akosombo/Kpong Dam spillage (Lower Volta)", out_name="AKOSOMBO-DAM-SPILLAGE-2023-09-15",
    )
    run_event(
        catalog,
        bbox=(-0.325, 5.518, -0.283, 5.560),  # same downstream floodplain as the SAR script's Weija events
        scenes={"baseline": "2020-01-12", "peak": "2020-10-13", "recession": "2020-11-04"},
        event_id="WEIJA-DAM-FLOOD-2020-10-11",
        title="Weija Dam spillage (Tetegu / Weija Gbawe, Oct 2020)",
        out_name="WEIJA-DAM-FLOOD-2020-10-11",
    )
    run_event(
        catalog,
        bbox=(-0.325, 5.518, -0.283, 5.560),
        # Sustained, undocumented-length event (see dam_spillage_sar_comparison.py's known_limitation note) --
        # candidates are sparser/cloudier here than the day-dated events, so search_days is widened to still
        # land on the real usable scenes (2017-01-27, ~2017-05-01-14, 2017-07-11).
        scenes={"baseline": "2017-01-27", "peak": "2017-05-01", "recession": "2017-07-11"},
        event_id="WEIJA-DAM-FLOOD-2017-03",
        title="Weija Dam spillage (Tetegu / Oblogo, March 2017)",
        out_name="WEIJA-DAM-FLOOD-2017-03",
        baseline_is_dry_season_ref=False,
        search_days=14,
    )


if __name__ == "__main__":
    run()
