"""
nisar_sar_comparison.py -- shared machinery for before/during/after NISAR
L2_GCOV L-band SAR change detection, used by this project's per-event
capability-rehearsal scripts (kaziranga_nisar_proxy.py, samreboi_nisar_
proxy.py, ...). Mirrors the relationship dam_spillage_sar_comparison.py
has to new_juaben_sar_comparison.py for Sentinel-1: one shared run_event()
here, a thin per-event EVENT dict + docstring in each caller.

These are capability rehearsals, the same move as build_amsterdam_swmm.py:
real validation on a place/event that actually has the needed public data,
NOT a claim about Ghana, NOT wired into this project's Ghana risk engine
or the live 3D Flood View. See each caller script's own docstring for why
that specific event was picked.

Data product: NISAR L2_GCOV (geocoded polarimetric covariance), read
directly via h5py. Dataset paths and semantics below are taken from the
official spec (JPL D-102274 Rev B, Nov 2023), not guessed:
  /science/LSAR/GCOV/grids/frequencyA/HHHH   -- real-valued gamma0 power,
      "units unitless" per the spec, i.e. LINEAR power, not dB (consistent
      with this project's other SAR scripts, which also convert from
      linear gamma0 to dB themselves).
  /science/LSAR/GCOV/grids/frequencyA/xCoordinates / yCoordinates
      -- CF-compliant 1D map-projected coordinate arrays, in meters.
  /science/LSAR/GCOV/grids/frequencyA/projection
      -- Int32 scalar EPSG code, also exposed as an `epsg_code` attribute.
  /science/LSAR/GCOV/grids/frequencyA/mask
      -- exists ("GCOV terms mask"), but the spec text available at
      authoring time does not define its value semantics (which byte
      value means valid vs. layover/shadow/invalid). NOT relied on here;
      only _FillValue / non-finite / non-positive power values gate
      validity. Revisit this once a real file can be inspected directly.

Each event's search is narrowed to a `mode_substr` (default "DHDH")
found in the granule's fileID: some tracks offer more than one product
variant per date (seen for Samreboi: both "...2005_SHSH_M..." and
"...4005_DHDH_A..." exist for the same date/path/frame/direction). "DHDH"
is the variant Kaziranga's run confirmed provides frequencyA/HHHH+HVHV;
what "SHSH" actually contains was never checked, so it's deliberately
skipped rather than assumed compatible.

DROP_DB / PERM_WATER_DB / PERM_WATER_PCTL / MIN_BLOB_PX below start as
the exact values dam_spillage_sar_comparison.py validated for Sentinel-1
VV. L-band HH has different backscatter statistics than C-band VV (open
water is still much darker than land, but the absolute dB levels and
useful drop threshold are not necessarily the same) -- these are a
starting point to look at the actual dB histograms with, not a
pre-validated L-band threshold. Expect to retune per event.

Prerequisites before running any caller script
------------------------------------------------
1. A free NASA Earthdata Login account: https://urs.earthdata.nasa.gov/
   (sign up takes a couple of minutes, no approval/contract needed --
   unlike ALOS-2/JAXA, which requires an approved Research Announcement).
2. Set these in the project root .env file (loaded via python-dotenv,
   the same convention backend/*.py already uses -- .env is gitignored,
   credentials never go in source control):
       EARTHDATA_USERNAME=...
       EARTHDATA_PASSWORD=...
   Optionally also set NISAR_CACHE_DIR=... to put downloads somewhere
   other than risk_engine/cache/<cache_dir_name>/ (e.g. a different
   drive with more free space) -- useful since each granule is multiple
   GB (see point 3).
3. ~7 GB of free disk space PER DATE (3 dates per event) and a slow
   afternoon, not a quick check: each NISAR L2_GCOV granule at these
   sites is ~7 GB (dual-pol HH+HV, both frequency A and B, plus metadata
   cubes and calibration layers -- most of which this script never
   reads, since there's no cheap way to fetch only the needed arrays
   over plain HTTPS without an HDF5 build with the ROS3 virtual file
   driver, which is not assumed to be available here). Downloads are
   cached (gitignored either way) so a re-run does not re-download, and
   resume automatically if a connection drops partway through -- NASA's
   Earthdata Cloud distribution redirects to signed S3 URLs, which
   support HTTP Range requests; asf_search's own download() does not
   use them and has no retry, which is why this module has its own
   downloader instead.
"""

from __future__ import annotations

import json
import logging
import os
import time
import warnings
from pathlib import Path

import numpy as np
import requests
from scipy import ndimage
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap

import asf_search as asf
import h5py
from asf_search.download.download import strip_auth_if_aws
from dotenv import load_dotenv
from pyproj import Transformer

warnings.filterwarnings("ignore")
logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger(__name__)

HERE = Path(__file__).parent
load_dotenv(HERE.parent / ".env")

DROP_DB = -3.0
PERM_WATER_DB = -17.0
PERM_WATER_PCTL = 8
MIN_BLOB_PX = 8
AOI_PAD_M = 2000.0  # extra margin kept around EVENT["bbox"] when cropping, meters
MIN_VALID_FRACTION = 0.5  # minimum fraction of non-NaN pixels required in an AOI crop (see _read_gcov_db)
DOWNLOAD_MAX_ATTEMPTS = 8
DOWNLOAD_CHUNK_BYTES = 8 * 1024 * 1024


def _cache_dir(cache_dir_name: str) -> Path:
    if os.environ.get("NISAR_CACHE_DIR"):
        return Path(os.environ["NISAR_CACHE_DIR"])
    return HERE / "cache" / cache_dir_name


def auth_session() -> asf.ASFSession:
    user = os.environ.get("EARTHDATA_USERNAME")
    password = os.environ.get("EARTHDATA_PASSWORD")
    if not user or not password:
        raise RuntimeError(
            "Set EARTHDATA_USERNAME and EARTHDATA_PASSWORD (a free account at "
            "https://urs.earthdata.nasa.gov/ -- no approval needed) before running this script."
        )
    session = asf.ASFSession()
    session.auth_with_creds(user, password)
    return session


def _find_granule(bbox, path: int, frame: int, flight_direction: str, date: str, mode_substr: str | None):
    aoi = (f"POLYGON(({bbox[0]} {bbox[1]}, {bbox[2]} {bbox[1]}, "
           f"{bbox[2]} {bbox[3]}, {bbox[0]} {bbox[3]}, {bbox[0]} {bbox[1]}))")
    results = asf.search(
        platform="NISAR", processingLevel="GCOV", intersectsWith=aoi,
        start=f"{date}T00:00:00Z", end=f"{date}T23:59:59Z",
    )
    matches = [r for r in results
               if r.properties.get("pathNumber") == path
               and r.properties.get("frameNumber") == frame
               and r.properties.get("flightDirection") == flight_direction]
    if mode_substr:
        mode_matches = [r for r in matches if mode_substr in r.properties["fileID"]]
        if mode_matches:
            matches = mode_matches
        else:
            log.warning("  no %s-mode granule for %s (path %d, frame %d, %s) -- "
                        "falling back to whatever matched (variant unverified)",
                        mode_substr, date, path, frame, flight_direction)
    if not matches:
        raise RuntimeError(f"no matching NISAR GCOV granule for {date} (path {path}, frame {frame}, "
                            f"{flight_direction})")
    return matches[0]


def _download_granule(product, session, cache_dir: Path) -> Path:
    """Resumable, retrying download of this granule's primary .h5.

    asf_search's own Product.download()/download_url() do a single
    non-resumable streamed GET with no retry -- fine for small files, but
    these are ~7 GB each, and a connection drop partway through (seen in
    practice on this project: IncompleteRead after ~860 MB of ~6.4 GB)
    would otherwise mean starting over from zero. This instead resumes
    via HTTP Range requests and verifies the final size against the
    metadata search already told us to expect, retrying with backoff on
    any connection error.
    """
    cache_dir.mkdir(parents=True, exist_ok=True)
    file_name = product.properties["fileName"]
    expected_bytes = product.properties["bytes"][file_name]["bytes"]
    url = product.properties["url"]
    h5_path = cache_dir / file_name

    existing = h5_path.stat().st_size if h5_path.exists() else 0
    if existing == expected_bytes:
        log.info("  using cached %s (%.2f GB)", h5_path.name, expected_bytes / 1e9)
        return h5_path
    if existing > expected_bytes:
        log.warning("  cached %s is larger than expected (%d > %d bytes) -- discarding, restarting download",
                    h5_path.name, existing, expected_bytes)
        h5_path.unlink()
        existing = 0

    for attempt in range(1, DOWNLOAD_MAX_ATTEMPTS + 1):
        resume_from = h5_path.stat().st_size if h5_path.exists() else 0
        headers = {"Range": f"bytes={resume_from}-"} if resume_from else {}
        if resume_from:
            log.info("  resuming %s from %.2f/%.2f GB (attempt %d/%d) ...",
                      file_name, resume_from / 1e9, expected_bytes / 1e9, attempt, DOWNLOAD_MAX_ATTEMPTS)
        else:
            log.info("  downloading %s (%.2f GB, attempt %d/%d) ...",
                      file_name, expected_bytes / 1e9, attempt, DOWNLOAD_MAX_ATTEMPTS)
        try:
            with session.get(url, stream=True, headers=headers, timeout=(30, 120),
                              hooks={"response": strip_auth_if_aws}) as r:
                if resume_from and r.status_code == 200:
                    # server ignored our Range request and is sending the whole file again
                    log.warning("  server ignored Range request -- restarting %s from scratch", file_name)
                    resume_from = 0
                r.raise_for_status()
                mode = "ab" if resume_from else "wb"
                with open(h5_path, mode) as f:
                    for chunk in r.iter_content(chunk_size=DOWNLOAD_CHUNK_BYTES):
                        if chunk:
                            f.write(chunk)
        except (requests.exceptions.RequestException, OSError) as e:
            got = h5_path.stat().st_size if h5_path.exists() else 0
            log.warning("  connection dropped at %.2f/%.2f GB (%s) -- will retry",
                        got / 1e9, expected_bytes / 1e9, e)
            time.sleep(min(2 ** attempt, 60))
            continue

        actual = h5_path.stat().st_size if h5_path.exists() else 0
        if actual == expected_bytes:
            log.info("  downloaded %s (%.2f GB)", file_name, actual / 1e9)
            return h5_path
        log.warning("  size mismatch after attempt %d: got %d, expected %d bytes -- retrying",
                    attempt, actual, expected_bytes)

    raise RuntimeError(f"failed to fully download {file_name} after {DOWNLOAD_MAX_ATTEMPTS} attempts "
                        f"(expected {expected_bytes} bytes)")


def _aoi_bounds_in_epsg(epsg: int, bbox) -> tuple[float, float, float, float]:
    """bbox (lon/lat, WGS84) reprojected into the granule's own map grid
    (meters) -- the same CRS xCoordinates/yCoordinates use."""
    transformer = Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
    minlon, minlat, maxlon, maxlat = bbox
    xs, ys = transformer.transform([minlon, minlon, maxlon, maxlon], [minlat, maxlat, minlat, maxlat])
    return min(xs), max(xs), min(ys), max(ys)


def _read_gcov_db(h5_path: Path, bbox, pol: str):
    """Gamma0 in dB, plus x/y map coordinates (meters) and EPSG code, for
    the bbox crop of one NISAR L2_GCOV granule's frequencyA grid.

    Reads only the AOI's rows/columns (a true partial HDF5 read via slice
    indexing) rather than the full grid: a granule here covers a ~240 km
    tile at 10-20m pixel spacing, so grid[pol][()] for the whole thing is
    ~30000x30000 pixels -- 8-9 GiB as float64, enough to hit
    numpy._core._exceptions._ArrayMemoryError on an ordinary machine, and
    wasteful regardless since any one event's AOI is a small fraction of
    that.
    """
    with h5py.File(h5_path, "r") as f:
        grid = f["science/LSAR/GCOV/grids/frequencyA"]
        epsg = int(grid["projection"].attrs.get("epsg_code", grid["projection"][()]))
        x_full = grid["xCoordinates"][()]
        y_full = grid["yCoordinates"][()]

        min_x, max_x, min_y, max_y = _aoi_bounds_in_epsg(epsg, bbox)
        min_x -= AOI_PAD_M; max_x += AOI_PAD_M
        min_y -= AOI_PAD_M; max_y += AOI_PAD_M

        col_idx = np.where((x_full >= min_x) & (x_full <= max_x))[0]
        row_idx = np.where((y_full >= min_y) & (y_full <= max_y))[0]
        if col_idx.size == 0 or row_idx.size == 0:
            raise RuntimeError(f"{h5_path.name}: bbox does not intersect this granule's "
                                f"grid (EPSG:{epsg}) -- check the bbox / path-frame-direction selection")
        row_slice = slice(int(row_idx.min()), int(row_idx.max()) + 1)
        col_slice = slice(int(col_idx.min()), int(col_idx.max()) + 1)

        power = grid[pol][row_slice, col_slice].astype(np.float64)
        fill = grid[pol].attrs.get("_FillValue")
        x = x_full[col_slice]
        y = y_full[row_slice]
        full_shape = (y_full.size, x_full.size)

    db = np.full(power.shape, np.nan, dtype=np.float64)
    good = np.isfinite(power) & (power > 0)
    if fill is not None:
        good &= (power != fill)
    db[good] = 10.0 * np.log10(power[good])
    valid_frac = float(good.mean())
    log.info("  %s -> %s dB, cropped to AOI %dx%d (full grid was %dx%d), EPSG:%d, %.0f%% valid",
             h5_path.name, pol, *power.shape, *full_shape, epsg, valid_frac * 100)
    if valid_frac < MIN_VALID_FRACTION:
        raise RuntimeError(
            f"{h5_path.name}: only {valid_frac:.0%} of the cropped AOI has valid data -- this "
            f"granule's bbox-intersects search result does not mean its actual swath polygon "
            f"covers the AOI (seen for real: Samreboi's path 109/frame 85 passed the bbox-"
            f"intersects check but excluded the town itself). Check the chosen path/frame/"
            f"direction's real footprint polygon (e.g. via asf_search + shapely .contains()) "
            f"before trusting this event's result."
        )
    return db, x, y, epsg


def _perm_water_db(db_before: np.ndarray) -> float:
    valid = np.isfinite(db_before)
    if not valid.any():
        return PERM_WATER_DB
    return max(PERM_WATER_DB, float(np.percentile(db_before[valid], PERM_WATER_PCTL)))


def _new_flood_mask(db_before: np.ndarray, db_after: np.ndarray) -> np.ndarray:
    valid = np.isfinite(db_before) & np.isfinite(db_after)
    perm = _perm_water_db(db_before)
    darkened = np.zeros(db_before.shape, dtype=bool)
    darkened[valid] = ((db_after[valid] - db_before[valid]) < DROP_DB) & (db_before[valid] > perm)

    labels, n = ndimage.label(darkened)
    if n:
        sizes = ndimage.sum(np.ones_like(labels), labels, index=np.arange(1, n + 1))
        keep = [i + 1 for i, s in enumerate(sizes) if s >= MIN_BLOB_PX]
        darkened = np.isin(labels, keep) if keep else np.zeros_like(darkened)
    return darkened


def _prewater_mask(db: np.ndarray) -> np.ndarray:
    return np.isfinite(db) & (db <= _perm_water_db(db))


def _pixel_area_km2(x: np.ndarray, y: np.ndarray) -> float:
    dx = abs(float(x[1] - x[0])) if len(x) > 1 else 20.0
    dy = abs(float(y[1] - y[0])) if len(y) > 1 else 20.0
    return (dx * dy) / 1e6


def run_event(event: dict, out_dir: Path, cache_dir_name: str,
              polarization: str = "HHHH", mode_substr: str = "DHDH") -> dict:
    """Full before/during/after NISAR L-band SAR change-detection run for
    one event dict (event_id, name, bbox, path, frame, flight_direction,
    baseline/peak/recession dates, optional known_limitation). Writes
    {event_id}_summary.json, {event_id}.png, {event_id}_masks.npz into
    out_dir, and returns the summary dict.

    "baseline"/"peak"/"recession" are algorithm ROLES, not necessarily
    chronological order -- the change-detection math only cares which
    scene is wetter/darker, not which came first. A caller whose flood
    predates NISAR's public archive (no true pre-flood scene exists) can
    assign a later, drier date as "baseline" and an earlier, wetter date
    as "peak"; see samreboi_nisar_proxy.py for a real case of this, with
    its own known_limitation text explaining why.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = _cache_dir(cache_dir_name)
    session = auth_session()

    db, coords = {}, {}
    for phase in ("baseline", "peak", "recession"):
        date = event[phase]
        log.info("%s (%s): searching NISAR GCOV ...", phase, date)
        product = _find_granule(event["bbox"], event["path"], event["frame"],
                                 event["flight_direction"], date, mode_substr)
        h5_path = _download_granule(product, session, cache_dir)
        db[phase], x, y, epsg = _read_gcov_db(h5_path, event["bbox"], polarization)
        coords[phase] = (x, y, epsg)

    # Same path/frame/direction should mean an identical output grid --
    # verify rather than assume, same discipline as this project's other
    # SAR scripts.
    x0, y0, epsg0 = coords["baseline"]
    for phase in ("peak", "recession"):
        x, y, epsg = coords[phase]
        if epsg != epsg0 or x.shape != x0.shape or y.shape != y0.shape \
                or not np.allclose(x, x0) or not np.allclose(y, y0):
            raise RuntimeError(
                f"{phase} grid does not match baseline's (same path/frame/direction was "
                f"expected to guarantee this) -- would need reprojection/resampling before "
                f"comparing, not implemented here."
            )

    px_km2 = _pixel_area_km2(x0, y0)
    log.info("grid %dx%d, pixel ~%.4f km2", *db["baseline"].shape, px_km2)

    new_at_peak = _new_flood_mask(db["baseline"], db["peak"])
    receded = new_at_peak & ~_new_flood_mask(db["baseline"], db["recession"])
    still_flooded = new_at_peak & ~receded
    baseline_water = _prewater_mask(db["baseline"])

    summary = {
        "event_id": event["event_id"], "name": event["name"],
        "bbox": list(event["bbox"]), "epsg": epsg0,
        "scene_dates": {p: event[p] for p in ("baseline", "peak", "recession")},
        "baseline_open_water_km2": round(float(baseline_water.sum()) * px_km2, 2),
        "new_flood_at_peak_km2": round(float(new_at_peak.sum()) * px_km2, 2),
        "receded_by_recession_km2": round(float(receded.sum()) * px_km2, 2),
        "still_flooded_at_recession_km2": round(float(still_flooded.sum()) * px_km2, 2),
        "method": f"NISAR L2_GCOV {polarization} gamma0 change detection: >|{-DROP_DB:.0f}|dB drop "
                  f"baseline->peak, pre-existing water excluded (adaptive: max of {PERM_WATER_DB:.0f} dB and "
                  f"the baseline's {PERM_WATER_PCTL}th percentile), blobs <{MIN_BLOB_PX}px removed. Thresholds "
                  "are carried over from this project's Sentinel-1 (C-band VV) work, not yet retuned for "
                  "L-band HH -- read this run as a first look, not a calibrated result.",
    }
    if "known_limitation" in event:
        summary["known_limitation"] = event["known_limitation"]
    (out_dir / f"{event['event_id']}_summary.json").write_text(json.dumps({"events": [summary]}, indent=2))

    fig, axes = plt.subplots(2, 3, figsize=(15, 9))
    for ax, phase in zip(axes[0], ("baseline", "peak", "recession")):
        d = db[phase]
        ax.imshow(d, cmap="gray", interpolation="nearest",
                   vmin=np.nanpercentile(d, 5), vmax=np.nanpercentile(d, 95))
        ax.set_title(f"{phase}: {event[phase]}  ({polarization} gamma0, dB)")
        ax.set_xticks([]); ax.set_yticks([])
    axes[1][0].imshow(baseline_water, cmap="Blues", interpolation="nearest")
    axes[1][0].set_title(f"baseline open water\n{baseline_water.sum() * px_km2:.1f} km2")
    axes[1][1].imshow(new_at_peak, cmap="Reds", interpolation="nearest")
    axes[1][1].set_title(f"NEW flood at peak (change detection)\n{new_at_peak.sum() * px_km2:.1f} km2")
    rec_map = np.zeros(new_at_peak.shape, dtype=int)
    rec_map[receded] = 1
    rec_map[still_flooded] = 2
    axes[1][2].imshow(rec_map, cmap=ListedColormap(["#f0f0f0", "#27ae60", "#c0392b"]),
                      interpolation="nearest", vmin=0, vmax=2)
    axes[1][2].set_title(f"green = receded by {event['recession']} ({receded.sum() * px_km2:.1f} km2)\n"
                          f"red = still flooded ({still_flooded.sum() * px_km2:.1f} km2)")
    for ax in axes[1]:
        ax.set_xticks([]); ax.set_yticks([])
    fig.suptitle(f"{event['name']} -- NISAR L-band SAR change detection "
                 "(capability rehearsal, not a Ghana result)", fontsize=12)
    fig.tight_layout()
    out_png = out_dir / f"{event['event_id']}.png"
    fig.savefig(out_png, dpi=110)
    plt.close(fig)
    log.info("saved -> %s", out_png)

    np.savez_compressed(
        out_dir / f"{event['event_id']}_masks.npz",
        baseline_water=baseline_water, new_at_peak=new_at_peak, still_flooded=still_flooded,
        x=x0, y=y0, epsg=epsg0,
    )
    log.info("%s: +%.1f km2 new flood at peak (%s), %.1f km2 still flooded by %s, %.1f km2 receded",
              event["event_id"], summary["new_flood_at_peak_km2"], event["peak"],
              summary["still_flooded_at_recession_km2"], event["recession"],
              summary["receded_by_recession_km2"])
    return summary
