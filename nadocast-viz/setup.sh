#!/usr/bin/env bash
# nadocast-viz setup script
# Tested on Debian/Ubuntu Linux.  Run once as your regular user (not root).
set -euo pipefail

VENV_DIR="$(pwd)/.venv"

echo "=== nadocast-viz setup ==="

# ── 1. System deps (ecCodes C library required by cfgrib) ──────────────────────
echo ""
echo "[1/4] Installing system packages (needs sudo)..."
if command -v apt-get &>/dev/null; then
    sudo apt-get update -qq
    sudo apt-get install -y --no-install-recommends \
        python3 python3-pip python3-venv \
        libeccodes-dev libeccodes-tools \
        libgeos-dev libproj-dev proj-bin proj-data \
        libgdal-dev \
        libhdf5-dev libnetcdf-dev \
        curl wget git
elif command -v dnf &>/dev/null; then
    sudo dnf install -y \
        python3 python3-pip \
        eccodes eccodes-devel \
        geos geos-devel proj proj-devel \
        gdal gdal-devel \
        hdf5-devel netcdf4-devel
else
    echo "[WARN] Unknown package manager — make sure ecCodes + GEOS + PROJ are installed manually."
fi

# ── 2. Python virtual environment ─────────────────────────────────────────────
echo ""
echo "[2/4] Creating Python virtual environment at $VENV_DIR ..."
python3 -m venv "$VENV_DIR"
source "$VENV_DIR/bin/activate"

pip install --upgrade pip wheel setuptools -q

# ── 3. Python packages ────────────────────────────────────────────────────────
echo ""
echo "[3/4] Installing Python packages..."
# Install numpy/matplotlib/cartopy first to avoid build order issues
pip install "numpy>=1.24" "matplotlib>=3.7" -q
pip install "cartopy>=0.22" -q
pip install cfgrib xarray requests pyyaml "beautifulsoup4" lxml Pillow eccodes -q

echo ""
echo "[4/4] Verifying imports..."
python3 -c "
import cfgrib, xarray, numpy, matplotlib, cartopy, requests, yaml, bs4
print('  cfgrib  :', cfgrib.__version__)
print('  xarray  :', xarray.__version__)
print('  cartopy :', cartopy.__version__)
print('  numpy   :', numpy.__version__)
print('  All imports OK.')
"

# ── 4. Output dir ─────────────────────────────────────────────────────────────
mkdir -p output

echo ""
echo "=== Setup complete! ==="
echo ""
echo "Activate the environment:   source .venv/bin/activate"
echo ""
echo "Quick-start commands:"
echo "  python3 nadocast_viz.py --list            # see what files are on the server"
echo "  python3 nadocast_viz.py --latest          # grab + plot the latest file"
echo "  python3 nadocast_viz.py --url <url>       # plot a specific file"
echo "  python3 nadocast_viz.py --file my.grib2   # plot a local file"
echo ""
echo "Output PNGs go to: ./output/"
