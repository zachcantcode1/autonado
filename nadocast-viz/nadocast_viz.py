#!/usr/bin/env python3
"""
nadocast-viz  —  dark-map PNG renderer for nadocast GRIB2 probability files.

Usage:
  python nadocast_viz.py --url  <url>        # download & plot
  python nadocast_viz.py --file <local.grib2>
  python nadocast_viz.py --list               # browse server
  python nadocast_viz.py --latest             # grab newest file
"""

import argparse
import os
import re
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

import numpy as np
import requests
import yaml
from bs4 import BeautifulSoup


# ── lazy plot imports ──────────────────────────────────────────────────────────
def _plot_libs():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.colors as mcolors
    import matplotlib.patches as mpatches
    import cartopy.crs as ccrs
    import cartopy.feature as cfeature
    return plt, mcolors, mpatches, ccrs, cfeature


# ── config ─────────────────────────────────────────────────────────────────────
def load_config(path="config.yaml"):
    cfg = {
        "base_url":    "http://data.nadocast.com",
        "output_dir":  "./output",
        "dpi":         150,
        "figure_size": [18, 11],
        "map_extent":  [-107, -80, 28, 43],
        "map": {
            "background_color":  "#0d1117",
            "ocean_color":       "#0d1b2a",
            "land_color":        "#111820",
            "state_line_color":  "#4a5568",
            "state_line_width":  0.8,
            "country_line_color":"#718096",
            "country_line_width":1.2,
            "label_color":       "#e2e8f0",
            "label_fontsize":    9,
            "title_fontsize":    13,
            "title_color":       "#f7fafc",
            "show_counties":     False,
            "county_line_color": "#2d3748",
            "county_line_width": 0.3,
        },
    }
    if os.path.exists(path):
        with open(path) as f:
            user = yaml.safe_load(f) or {}
        for k, v in user.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    return cfg


# ── SPC / nadocast discrete probability palette ────────────────────────────────
#   thresholds in %,  matching the nadocast legend exactly
PROB_LEVELS = [0.0, 2.0, 3.0, 5.0, 10.0, 15.0, 30.0, 45.0, 60.0]
PROB_COLORS = [
    "#00000000",   # < 2 %   transparent
    "#00cc00",     # 2 %
    "#009900",     # 3 %
    "#006400",     # 5 %
    "#8B3A00",     # 10 %
    "#FFD700",     # 15 %
    "#FF0000",     # 30 %
    "#FF00FF",     # 45 %
    "#0000CD",     # 60 %
]
PROB_LABELS = ["2%", "3%", "5%", "10%", "15%", "30%", "45%", "60%"]


def prob_cmap_norm():
    import matplotlib.colors as mcolors
    cmap = mcolors.ListedColormap(PROB_COLORS)
    norm = mcolors.BoundaryNorm(PROB_LEVELS + [200.0], cmap.N)
    return cmap, norm


# ── GRIB reader ────────────────────────────────────────────────────────────────
def read_grib(path: str) -> list[dict]:
    """
    Open a GRIB2 file with cfgrib and return a flat list of 2-D fields.
    Each dict has: name, data (2-D float32), lats, lons, units, valid_time.
    No filtering, no renaming — raw data as cfgrib sees it.
    """
    try:
        import cfgrib
    except ImportError:
        sys.exit("[ERROR] cfgrib not installed: pip install cfgrib xarray")

    try:
        datasets = cfgrib.open_datasets(path)
    except Exception as e:
        sys.exit(f"[ERROR] cfgrib could not open {path}: {e}")

    fields = []
    for ds in datasets:
        # pull lat/lon once per dataset
        lats = ds.coords.get("latitude",  ds.coords.get("lat"))
        lons = ds.coords.get("longitude", ds.coords.get("lon"))
        if lats is None or lons is None:
            continue
        lats = lats.values
        lons = lons.values
        lons = np.where(lons > 180, lons - 360, lons)  # normalise to -180..180

        # valid time
        vt = ds.coords.get("valid_time") or ds.coords.get("time")
        valid_time = ""
        if vt is not None:
            try:
                v = vt.values
                while hasattr(v, "__len__") and len(v) == 1:
                    v = v[0]
                valid_time = str(np.datetime_as_string(v, unit="m")).replace("T", " ") + "Z"
            except Exception:
                pass

        for var in ds.data_vars:
            da = ds[var]
            data = da.values.copy()
            while data.ndim > 2:       # collapse any time/level dims
                data = data[0]
            data = data.astype(np.float32)
            data[~np.isfinite(data)] = np.nan
            data[np.abs(data) > 9e20] = np.nan

            fields.append({
                "name":       var,
                "units":      da.attrs.get("units", ""),
                "data":       data,
                "lats":       lats,
                "lons":       lons,
                "valid_time": valid_time,
            })

    return fields


# ── filename metadata ──────────────────────────────────────────────────────────
def parse_filename(path: str) -> dict:
    """Extract date/run/forecast info from a nadocast filename."""
    name = Path(path).stem
    meta = {}

    m = re.search(r"(\d{8})", name)
    if m:
        meta["date"] = m.group(1)

    m = re.search(r"_t(\d{2})z", name)
    if m:
        meta["run_hour"] = int(m.group(1))

    m = re.search(r"_f(\d+)-(\d+)", name)
    if m:
        meta["f_start"] = int(m.group(1))
        meta["f_end"]   = int(m.group(2))

    m = re.match(r"nadocast_(.+?)_([a-z]+)_([a-z]+)_\d{8}", name)
    if m:
        meta["model"]    = m.group(1).replace("_", " ")
        meta["variable"] = m.group(3)

    if "date" in meta and "run_hour" in meta:
        try:
            init = datetime.strptime(meta["date"] + f"{meta['run_hour']:02d}", "%Y%m%d%H")
            meta["init"] = init
            if "f_start" in meta:
                meta["valid_start"] = init + timedelta(hours=meta["f_start"] - 0.5)
                meta["valid_end"]   = init + timedelta(hours=meta["f_end"]   + 0.5)
        except ValueError:
            pass

    return meta


# ── state label positions ──────────────────────────────────────────────────────
STATE_LABELS = [
    (-86.9,32.7,"AL"),(-111.7,34.3,"AZ"),(-92.4,34.9,"AR"),(-119.4,37.2,"CA"),
    (-105.5,39.0,"CO"),(-72.7,41.6,"CT"),(-75.5,39.0,"DE"),(-81.7,27.8,"FL"),
    (-83.4,32.7,"GA"),(-114.5,44.4,"ID"),(-89.2,40.0,"IL"),(-86.3,40.3,"IN"),
    (-93.5,42.0,"IA"),(-98.4,38.5,"KS"),(-85.3,37.5,"KY"),(-92.5,31.0,"LA"),
    (-69.2,45.2,"ME"),(-76.7,39.0,"MD"),(-71.8,42.2,"MA"),(-84.7,44.3,"MI"),
    (-94.3,46.4,"MN"),(-89.7,32.5,"MS"),(-92.5,38.5,"MO"),(-110.0,47.0,"MT"),
    (-99.9,41.5,"NE"),(-116.8,39.5,"NV"),(-71.6,43.7,"NH"),(-74.7,40.1,"NJ"),
    (-106.1,34.4,"NM"),(-75.5,42.9,"NY"),(-79.4,35.5,"NC"),(-100.5,47.5,"ND"),
    (-82.8,40.4,"OH"),(-97.5,35.5,"OK"),(-120.6,44.0,"OR"),(-77.2,40.9,"PA"),
    (-71.5,41.7,"RI"),(-81.0,33.8,"SC"),(-100.2,44.4,"SD"),(-86.5,35.8,"TN"),
    (-99.3,31.5,"TX"),(-111.5,39.4,"UT"),(-72.7,44.0,"VT"),(-78.5,37.5,"VA"),
    (-120.5,47.4,"WA"),(-80.6,38.6,"WV"),(-89.7,44.2,"WI"),(-107.6,43.0,"WY"),
]


# ── map renderer ───────────────────────────────────────────────────────────────
def render(field: dict, cfg: dict, out_path: str, src_path: str = ""):
    plt, mcolors, mpatches, ccrs, cfeature = _plot_libs()

    mc     = cfg["map"]
    extent = cfg["map_extent"]
    bg     = mc["background_color"]
    lc     = mc["label_color"]

    # ── prepare data ──────────────────────────────────────────────────────────
    data = field["data"].copy()
    lats = field["lats"]
    lons = field["lons"]

    vmax = float(np.nanmax(data[np.isfinite(data)])) if np.any(np.isfinite(data)) else 0
    if vmax == 0:
        print(f"[WARN] '{field['name']}' is all zeros/NaN, skipping.", file=sys.stderr)
        return None

    # scale 0-1 fractional probability → 0-100 %
    if vmax <= 1.01:
        data = data * 100.0

    # build grid
    if lats.ndim == 1 and lons.ndim == 1:
        lon2d, lat2d = np.meshgrid(lons, lats)
    else:
        lon2d, lat2d = lons, lats

    cmap, norm = prob_cmap_norm()

    # ── figure: map fills the entire canvas ───────────────────────────────────
    proj = ccrs.LambertConformal(central_longitude=-96, central_latitude=39)
    fig  = plt.figure(figsize=cfg["figure_size"], facecolor=bg)
    ax   = fig.add_axes([0, 0, 1, 1], projection=proj)   # full bleed
    ax.set_facecolor(bg)
    ax.set_extent(extent, crs=ccrs.PlateCarree())

    # ── land / ocean ──────────────────────────────────────────────────────────
    ax.add_feature(cfeature.NaturalEarthFeature("physical","land","110m",
                   facecolor=mc["land_color"],  edgecolor="none"), zorder=1)
    ax.add_feature(cfeature.NaturalEarthFeature("physical","ocean","110m",
                   facecolor=mc["ocean_color"], edgecolor="none"), zorder=1)
    ax.add_feature(cfeature.NaturalEarthFeature("physical","lakes","110m",
                   facecolor=mc["ocean_color"], edgecolor="none"), zorder=1)

    # ── overlay ───────────────────────────────────────────────────────────────
    ax.contourf(lon2d, lat2d, data,
                levels=PROB_LEVELS + [200.0],
                colors=PROB_COLORS,
                transform=ccrs.PlateCarree(),
                extend="max", zorder=3)

    ax.contour(lon2d, lat2d, data,
               levels=[l for l in PROB_LEVELS if l > 0],
               colors=["white"], linewidths=0.4, alpha=0.45,
               transform=ccrs.PlateCarree(), zorder=4)

    # ── borders ───────────────────────────────────────────────────────────────
    if mc.get("show_counties"):
        ax.add_feature(cfeature.NaturalEarthFeature(
            "cultural","admin_2_counties","10m", facecolor="none",
            edgecolor=mc["county_line_color"], linewidth=mc["county_line_width"]), zorder=5)

    ax.add_feature(cfeature.NaturalEarthFeature(
        "cultural","admin_1_states_provinces_lines","10m", facecolor="none",
        edgecolor=mc["state_line_color"], linewidth=mc["state_line_width"]), zorder=6)

    ax.add_feature(cfeature.NaturalEarthFeature(
        "cultural","admin_0_countries","10m", facecolor="none",
        edgecolor=mc["country_line_color"], linewidth=mc["country_line_width"]), zorder=7)

    # ── state labels ──────────────────────────────────────────────────────────
    for lon_l, lat_l, abbrev in STATE_LABELS:
        if extent[0] < lon_l < extent[1] and extent[2] < lat_l < extent[3]:
            ax.text(lon_l, lat_l, abbrev,
                    transform=ccrs.PlateCarree(),
                    fontsize=mc["label_fontsize"], color=lc,
                    ha="center", va="center", fontweight="bold", zorder=8,
                    bbox=dict(boxstyle="round,pad=0.1", facecolor=bg, alpha=0.5, edgecolor="none"))

    # ── timezone helper ───────────────────────────────────────────────────────
    try:
        from zoneinfo import ZoneInfo
        CT = ZoneInfo("America/Chicago")
    except Exception:
        CT = timezone(timedelta(hours=-5))   # rough CDT fallback

    def to_ct(dt):
        return dt.replace(tzinfo=timezone.utc).astimezone(CT)

    def fmt_ct(dt):
        local = to_ct(dt)
        tz_abbr = local.strftime("%Z")
        return local.strftime(f"%-m/%-d  %-I:%M %p {tz_abbr}")

    # ── title bar (full-width strip at top) ───────────────────────────────────
    fmeta = parse_filename(src_path or out_path)
    var   = fmeta.get("variable", "").upper() or field["name"].upper()
    init  = fmeta.get("init")
    vs    = fmeta.get("valid_start")
    ve    = fmeta.get("valid_end")
    model = fmeta.get("model", "").title()

    bar_h = 0.072
    bar_y = 1.0 - bar_h

    # bar background — near-black, matching Tora Weather brand
    ax.add_patch(mpatches.FancyBboxPatch(
        (0.0, bar_y), 1.0, bar_h,
        boxstyle="square,pad=0",
        facecolor="#080808", alpha=0.93,
        edgecolor="none",
        transform=ax.transAxes, zorder=9, clip_on=False))

    # thin white separator line at bottom of bar
    ax.plot([0.0, 1.0], [bar_y, bar_y],
            transform=ax.transAxes,
            color="#ffffff", linewidth=0.6, alpha=0.25, zorder=10, clip_on=False)

    bar_mid = bar_y + bar_h * 0.52

    # left: TORA WEATHER brand + product
    ax.text(0.012, bar_mid, "TORA WEATHER",
            transform=ax.transAxes, ha="left", va="center",
            color="#ffffff", fontsize=10, fontweight="bold",
            zorder=11, clip_on=False)

    # thin vertical divider after brand
    ax.plot([0.165, 0.165], [bar_y + 0.012, bar_y + bar_h - 0.012],
            transform=ax.transAxes,
            color="#333333", linewidth=0.8, zorder=10, clip_on=False)

    # centre: NADOCAST TORNADO header + run/model below
    ax.text(0.50, bar_mid + 0.014, "NADOCAST  TORNADO",
            transform=ax.transAxes, ha="center", va="center",
            color="#ffffff", fontsize=11, fontweight="bold",
            zorder=11, clip_on=False)

    centre_parts = []
    if init:
        centre_parts.append(fmt_ct(init).upper() + "  RUN")
    if model:
        centre_parts.append(model.upper())
    if centre_parts:
        ax.text(0.50, bar_mid - 0.018, "  ·  ".join(centre_parts),
                transform=ax.transAxes, ha="center", va="center",
                color="#666666", fontsize=7.5, fontweight="normal",
                zorder=11, clip_on=False)

    # right: valid window in CT
    if vs and ve:
        valid_str = f"VALID  {fmt_ct(vs).upper()}  →  {fmt_ct(ve).upper()}"
    elif vs:
        valid_str = f"VALID  {fmt_ct(vs).upper()}"
    elif field["valid_time"]:
        valid_str = f"VALID  {field['valid_time'].upper()}"
    else:
        valid_str = ""

    if valid_str:
        ax.text(0.988, bar_mid, valid_str,
                transform=ax.transAxes, ha="right", va="center",
                color="#e2e8f0", fontsize=8.5, fontweight="bold",
                zorder=11, clip_on=False)

    # ── corner bracket decorations (Tora Weather brand motif) ─────────────────
    blen_x, blen_y = 0.018, 0.030   # bracket arm lengths in axes fraction
    bracket_color  = "#ffffff"
    bracket_lw     = 1.2
    bracket_alpha  = 0.35

    def draw_bracket(cx, cy, flip_x, flip_y):
        sx = 1 if flip_x else -1
        sy = 1 if flip_y else -1
        ax.plot([cx, cx, cx + sx * blen_x],
                [cy + sy * blen_y, cy, cy],
                transform=ax.transAxes,
                color=bracket_color, linewidth=bracket_lw,
                alpha=bracket_alpha, zorder=11, clip_on=False)

    draw_bracket(0.004, bar_y + 0.008, flip_x=True,  flip_y=True)   # top-left
    draw_bracket(0.996, bar_y + 0.008, flip_x=False, flip_y=True)   # top-right
    draw_bracket(0.004, 0.008,          flip_x=True,  flip_y=False)  # bottom-left
    draw_bracket(0.996, 0.008,          flip_x=False, flip_y=False)  # bottom-right

    # ── probability legend (bottom-center, compact) ───────────────────────────
    n     = len(PROB_LABELS)
    box_w = 0.040
    gap   = 0.003
    tw    = n * box_w + (n - 1) * gap
    x0    = 0.50 - tw / 2
    y0    = 0.022
    bh    = 0.038

    pad = 0.014
    ax.add_patch(mpatches.FancyBboxPatch(
        (x0 - pad, y0 - 0.025), tw + pad * 2, bh + 0.048,
        boxstyle="round,pad=0.006",
        facecolor="#080d14", alpha=0.82,
        edgecolor="#1e293b", linewidth=0.7,
        transform=ax.transAxes, zorder=9, clip_on=False))

    ax.text(0.50, y0 + bh + 0.008,
            "Chance of a tornado within 25 miles of a point",
            transform=ax.transAxes, ha="center", va="bottom",
            color="#64748b", fontsize=7, zorder=10, clip_on=False)

    for i, (color, label) in enumerate(zip(PROB_COLORS[1:], PROB_LABELS)):
        x = x0 + i * (box_w + gap)
        ax.add_patch(mpatches.FancyBboxPatch(
            (x, y0), box_w, bh,
            boxstyle="round,pad=0.003",
            linewidth=0.5, edgecolor="#1e293b",
            facecolor=color,
            transform=ax.transAxes, zorder=10, clip_on=False))
        ax.text(x + box_w / 2, y0 - 0.007, label,
                transform=ax.transAxes,
                ha="center", va="top", color="#64748b",
                fontsize=6.5, zorder=10, clip_on=False)

    # ── watermark ─────────────────────────────────────────────────────────────
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%MZ")
    ax.text(0.99, 0.004, f"toraweather.com  ·  data: nadocast.com  ·  {now}",
            transform=ax.transAxes, ha="right", va="bottom",
            color="#333333", fontsize=6, fontweight="bold", zorder=10)

    # ── save ──────────────────────────────────────────────────────────────────
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    fig.savefig(out_path, dpi=cfg["dpi"], bbox_inches=None,
                facecolor=bg, edgecolor="none")
    plt.close(fig)
    print(f"[OK] Saved: {out_path}")
    return out_path


# ── download ───────────────────────────────────────────────────────────────────
def download(url: str, dest: str) -> str:
    print(f"[↓] {url}")
    with requests.get(url, stream=True, timeout=120) as r:
        r.raise_for_status()
        total = int(r.headers.get("content-length", 0))
        done  = 0
        with open(dest, "wb") as f:
            for chunk in r.iter_content(1024 * 256):
                f.write(chunk)
                done += len(chunk)
                if total:
                    print(f"\r    {done/total*100:.1f}%  {done/1e6:.1f}/{total/1e6:.1f} MB",
                          end="", flush=True)
        if total:
            print()
    return dest


# ── server browsing ────────────────────────────────────────────────────────────
def list_files(base_url: str, path: str = "/") -> list[dict]:
    url = base_url.rstrip("/") + path
    try:
        r = requests.get(url, timeout=15)
        r.raise_for_status()
    except requests.RequestException as e:
        print(f"[WARN] {url}: {e}", file=sys.stderr)
        return []
    soup = BeautifulSoup(r.text, "lxml")
    out  = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if href in ("../", "?") or href.startswith("?"):
            continue
        out.append({
            "name":   href.rstrip("/"),
            "url":    urljoin(url, href),
            "is_dir": href.endswith("/"),
        })
    return out


def find_grib_files(base_url: str, max_depth: int = 3) -> list[dict]:
    ext = {".grib", ".grib2", ".grb", ".grb2", ".gb2"}
    found = []
    def crawl(path, depth):
        if depth > max_depth:
            return
        for e in list_files(base_url, path):
            p = urlparse(e["url"]).path
            if e["is_dir"]:
                crawl(p, depth + 1)
            elif Path(e["name"]).suffix.lower() in ext:
                found.append(e)
    crawl("/", 0)
    return found


def latest_grib(base_url: str) -> dict | None:
    files = find_grib_files(base_url)
    if not files:
        return None
    def score(f):
        m = re.search(r"(\d{8})", f["name"])
        return m.group(1) if m else ""
    return max(files, key=score)


# ── CLI ────────────────────────────────────────────────────────────────────────
def main():
    p = argparse.ArgumentParser()
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--list",   action="store_true")
    g.add_argument("--latest", action="store_true")
    g.add_argument("--url",    metavar="URL")
    g.add_argument("--file",   metavar="PATH")
    p.add_argument("--field",  type=int, default=None, help="field index (default: all)")
    p.add_argument("--out",    metavar="DIR")
    p.add_argument("--config", default="config.yaml")
    p.add_argument("--keep",   action="store_true", help="keep downloaded GRIB")
    args = p.parse_args()

    cfg = load_config(args.config)
    if args.out:
        cfg["output_dir"] = args.out
    base_url = cfg["base_url"]

    if args.list:
        files = find_grib_files(base_url)
        for i, f in enumerate(files):
            print(f"[{i:3d}] {f['url']}")
        print(f"\n{len(files)} file(s)")
        return

    # resolve local path
    tmp = None
    if args.file:
        grib_path = args.file
        src_path  = args.file
    elif args.url:
        fname     = Path(urlparse(args.url).path).name
        dest      = os.path.join(tempfile.gettempdir(), fname)
        grib_path = download(args.url, dest)
        src_path  = fname       # keep original name for metadata
        tmp       = grib_path
    else:
        entry = latest_grib(base_url)
        if not entry:
            sys.exit("[ERROR] No GRIB files found on server.")
        fname     = Path(urlparse(entry["url"]).path).name
        dest      = os.path.join(tempfile.gettempdir(), fname)
        grib_path = download(entry["url"], dest)
        src_path  = fname
        tmp       = grib_path

    # read
    print(f"[~] Reading {grib_path}")
    fields = read_grib(grib_path)
    if not fields:
        sys.exit("[ERROR] No fields found in GRIB file.")

    print(f"[~] {len(fields)} field(s):")
    for i, f in enumerate(fields):
        vmax = float(np.nanmax(f["data"][np.isfinite(f["data"])])) if np.any(np.isfinite(f["data"])) else 0
        print(f"    [{i}] {f['name']:25s}  units={f['units']:6s}  max={vmax:.4f}")

    indices = [args.field] if args.field is not None else list(range(len(fields)))
    stem    = Path(src_path).stem
    saved   = []

    for idx in indices:
        if idx >= len(fields):
            print(f"[WARN] Field {idx} out of range", file=sys.stderr)
            continue
        out = os.path.join(cfg["output_dir"], f"{stem}_f{idx:02d}.png")
        r = render(fields[idx], cfg, out, src_path=src_path)
        if r:
            saved.append(r)

    if tmp and not args.keep:
        os.unlink(tmp)

    print(f"\n[Done] {len(saved)} image(s) in {cfg['output_dir']}/")


if __name__ == "__main__":
    main()
