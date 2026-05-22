#!/usr/bin/env python3
"""
Generate a synthetic GRIB2 test file that mimics nadocast output.
Fields are written using known eccodes parameters so cfgrib reads them cleanly.

Writes: output/test_nadocast.grib2
"""

import os
import sys
import numpy as np

try:
    import eccodes
except ImportError:
    print("[ERROR] eccodes not installed. Activate your venv and re-run.")
    sys.exit(1)

os.makedirs("output", exist_ok=True)
OUT = "output/test_nadocast.grib2"

# 0.1-degree CONUS grid
LAT_S, LAT_N = 22.0, 50.0
LON_W, LON_E = 235.0, 295.0   # eccodes wants 0-360 for global grids
DLAT = DLON = 0.1

lats = np.arange(LAT_S, LAT_N + DLAT / 2, DLAT)
lons_360 = np.arange(LON_W, LON_E + DLON / 2, DLON)
lons = lons_360 - 360   # -180..180 for our math
Ni, Nj = len(lons), len(lats)

LON2D, LAT2D = np.meshgrid(lons, lats)


def blob(clat, clon, amp, slat=3.0, slon=4.0):
    return amp * np.exp(
        -(((LAT2D - clat) / slat) ** 2 + ((LON2D - clon) / slon) ** 2)
    )

rng = np.random.default_rng(7)

def tornado_prob():
    f = blob(36.5, -97.5, 58, 2.2, 2.8)   # OK/KS main event
    f += blob(40.0, -89.0, 22, 1.8, 2.2)  # IL secondary
    f += blob(38.0, -95.0, 12, 4.5, 5.5)  # broad slight risk
    f += rng.normal(0, 0.4, f.shape)
    return np.clip(f, 0, 100)

def wind_prob():
    f = blob(35.0, -95.0, 42, 3.8, 4.8)
    f += blob(41.0, -88.0, 18, 2.8, 3.2)
    f += rng.normal(0, 0.6, f.shape)
    return np.clip(f, 0, 60)

def sigtor():
    f = blob(36.5, -97.5, 7.5, 1.8, 2.2)
    f += blob(37.5, -96.0, 3.5, 2.5, 3.0)
    return np.clip(f, 0, 10)


# Map field name → (shortName, units, data_fn)
# We reuse well-known eccodes parameters and stuff our probability data into them.
# cfgrib will read the shortName back as the variable name, which we rename in the title.
FIELDS = [
    {
        "label":     "Tornado Probability",
        "shortName": "tp",          # total precipitation — eccodes knows this one well
        "units":     "%",
        "data_fn":   tornado_prob,
    },
    {
        "label":     "Wind Damage Probability",
        "shortName": "10u",         # 10-m U wind
        "units":     "%",
        "data_fn":   wind_prob,
    },
    {
        "label":     "Significant Tornado Parameter",
        "shortName": "cape",        # CAPE — surface
        "units":     "1",
        "data_fn":   sigtor,
    },
]


def write_field(f_out, fd: dict):
    try:
        h = eccodes.codes_grib_new_from_samples("regular_ll_sfc_grib2")
    except Exception:
        h = eccodes.codes_grib_new_from_samples("regular_ll_pl_grib2")

    eccodes.codes_set(h, "edition", 2)
    eccodes.codes_set(h, "shortName", fd["shortName"])
    eccodes.codes_set(h, "typeOfLevel", "surface")
    eccodes.codes_set(h, "level", 0)
    eccodes.codes_set(h, "centre", 7)

    # grid
    eccodes.codes_set(h, "Ni", Ni)
    eccodes.codes_set(h, "Nj", Nj)
    eccodes.codes_set(h, "latitudeOfFirstGridPointInDegrees",  float(lats[0]))
    eccodes.codes_set(h, "longitudeOfFirstGridPointInDegrees", float(lons_360[0]))
    eccodes.codes_set(h, "latitudeOfLastGridPointInDegrees",   float(lats[-1]))
    eccodes.codes_set(h, "longitudeOfLastGridPointInDegrees",  float(lons_360[-1]))
    eccodes.codes_set(h, "jDirectionIncrementInDegrees", DLAT)
    eccodes.codes_set(h, "iDirectionIncrementInDegrees", DLON)
    eccodes.codes_set(h, "jScansPositively", 1)

    from datetime import date
    eccodes.codes_set(h, "dataDate", int(date.today().strftime("%Y%m%d")))
    eccodes.codes_set(h, "dataTime", 0)

    eccodes.codes_set_values(h, fd["data_fn"]().flatten().astype(float))
    eccodes.codes_write(h, f_out)
    eccodes.codes_release(h)


print(f"Writing {OUT}  ({Ni}×{Nj} grid, {len(FIELDS)} fields)…")
with open(OUT, "wb") as fh:
    for fd in FIELDS:
        try:
            write_field(fh, fd)
            print(f"  ✓  {fd['label']}")
        except Exception as e:
            print(f"  ✗  {fd['label']}: {e}")

print(f"\nDone.  Run:")
print(f"  python3 nadocast_viz.py --file {OUT}")
