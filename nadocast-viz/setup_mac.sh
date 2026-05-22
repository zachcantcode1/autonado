#!/usr/bin/env bash
# Mac setup for nadocast-viz (uses Homebrew + Python venv)
set -euo pipefail

VENV_DIR="$(pwd)/.venv"

echo "=== nadocast-viz Mac setup ==="

# ── 1. Homebrew system libs ────────────────────────────────────────────────────
echo ""
echo "[1/4] Installing Homebrew packages..."
brew install eccodes geos proj gdal hdf5 netcdf || true
# python 3.11 gives a much cleaner experience than the Xcode 3.9
brew install python@3.11 || true

PYTHON=$(brew --prefix)/bin/python3.11
echo "Using Python: $PYTHON ($($PYTHON --version))"

# ── 2. Virtual environment ─────────────────────────────────────────────────────
echo ""
echo "[2/4] Creating virtual environment at $VENV_DIR ..."
"$PYTHON" -m venv "$VENV_DIR"
source "$VENV_DIR/bin/activate"
pip install --upgrade pip wheel setuptools -q

# ── 3. Python packages ────────────────────────────────────────────────────────
echo ""
echo "[3/4] Installing Python packages (this takes a few minutes)..."
pip install "numpy>=1.24" -q
pip install "matplotlib>=3.7" -q
pip install "cartopy>=0.22" -q
pip install cfgrib xarray requests pyyaml "beautifulsoup4" lxml Pillow eccodes -q

# ── 4. Verify ─────────────────────────────────────────────────────────────────
echo ""
echo "[4/4] Verifying imports..."
python3 -c "
import cfgrib, xarray, numpy, matplotlib, cartopy, requests, yaml, bs4
print('  cfgrib  :', cfgrib.__version__)
print('  xarray  :', xarray.__version__)
print('  cartopy :', cartopy.__version__)
print('  numpy   :', numpy.__version__)
print('  matplotlib:', matplotlib.__version__)
print('  All imports OK.')
"

mkdir -p output

echo ""
echo "=== Done! ==="
echo ""
echo "Activate env:  source .venv/bin/activate"
echo "Generate test data + plot:"
echo "  python3 make_test_grib.py && python3 nadocast_viz.py --file output/test_nadocast.grib2"
