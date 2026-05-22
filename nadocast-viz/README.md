# nadocast-viz

Dark-themed GRIB2 visualizer for [data.nadocast.com](http://data.nadocast.com).  
Produces high-quality PNG maps with US state outlines, labels, and a colorbar.

## Setup (Linux)

```bash
cd nadocast-viz
bash setup.sh
source .venv/bin/activate
```

That's it. The script installs all system libs (ecCodes, GEOS, PROJ) and Python packages.

## Usage

```bash
# See what GRIB files are on the server
python3 nadocast_viz.py --list

# Download & plot the most recent file (all fields)
python3 nadocast_viz.py --latest

# Plot a specific file by URL
python3 nadocast_viz.py --url http://data.nadocast.com/some/file.grib2

# Plot only field 0 from the latest file
python3 nadocast_viz.py --latest --field 0

# Plot a local file you already have
python3 nadocast_viz.py --file /path/to/local.grib2

# Keep the downloaded GRIB instead of auto-deleting it
python3 nadocast_viz.py --latest --keep
```

Output PNGs are saved in `./output/` (configurable in `config.yaml`).

## Configuration

Edit `config.yaml` to change:
- **dpi** — image resolution (150 = good quality, 300 = print quality)
- **map colors** — background, ocean, land, borders, labels
- **map_extent** — zoom to a region instead of full CONUS
- **show_counties** — draw county outlines (slower, needs 10m data download)
- **colormaps** — choose matplotlib colormaps per variable type

## Map appearance

| Element | Default |
|---|---|
| Background | Near-black `#0d1117` |
| State borders | Medium gray, 0.8pt |
| Country borders | Lighter gray, 1.2pt |
| Data overlay | 82% opacity, transparent at low values |
| Labels | Near-white with semi-transparent background |
| Colorbar | Right side, labeled with units |

## Next step: webhook

When you're ready to add webhook delivery, set in `config.yaml`:

```yaml
webhook:
  url: "https://your-webhook-url"
  enabled: true
```

Then we'll wire up the POST call to fire after each image is saved.
