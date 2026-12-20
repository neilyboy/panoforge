# PanoForge

PanoForge turns overlapping camera frames into high-resolution 360×180° equirectangular panoramas. It combines a small web UI, JSON-file job storage, Hugin command-line stitching, quality metrics, interactive preview, and an optional direct upload path for panorama-aware display applications.

The project is designed around capture setups such as a DJI Osmo Pocket on a repeatable pan/tilt rig, but the M1 stitching application works with any overlapping JPEG frame set.

## Features

- Multi-file JPEG import with automatic DNG filtering and frame validation
- Automatic multirow Hugin stitching (`pto_gen` → `cpfind` → `cpclean` → `autooptimiser` → `nona` → `enblend`)
- Optional seeded 40-frame sphere strategy for repeatable guided captures
- Exact 2:1 equirectangular JPEG output with Photo Sphere XMP metadata
- Compact browser UI with drag/scroll WebGL preview
- Stitch quality report including control points and orphan frames
- Optional Lumina Display floorplan/room discovery and panorama upload
- Single-container Docker deployment; no database service required

## Quick start

```bash
docker compose up --build
```

Open <http://localhost:8090>. Compose binds to localhost by default because M1 has no authentication. To share the UI on a trusted LAN, explicitly run `PANOFORGE_BIND=0.0.0.0 docker compose up --build` or place it behind an authenticated reverse proxy.

Data, uploads, intermediates, logs, and finished panoramas are stored in the Docker volume mounted at `/data`.

## Development

Backend:

```bash
cd backend
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
pytest -q
uvicorn app.main:app --reload --port 8090
```

Frontend:

```bash
cd frontend
npm ci
npm run dev
```

Vite proxies `/api` to port 8090. `npm run build` produces the production bundle used by the Docker image.

## Capture guidance

For a full spherical indoor panorama, use locked exposure/white balance and a rigid tripod or panoramic head. Keep the camera lens as close as practical to the pan axis to reduce parallax.

The seeded `sphere40` strategy expects exactly 40 usable JPEG frames in this order: five pitch rows (`-67.5°, -33.75°, 0°, +33.75°, +67.5°`), with eight yaw positions per row (`0°` through `315°` in 45° steps). These angles are starting calibration values, not universal optical truth. If capture order or geometry differs, use the automatic strategy.

For best results, use full-resolution JPEG output. PanoForge currently stitches JPEG frames directly; paired DNG files are skipped in M1 and raw conversion is planned for a later milestone.

## Privacy and configuration

PanoForge does not include household-specific hosts, room names, credentials, or provider configuration. Enter LAN service URLs in the browser at runtime. Uploaded frames remain in the configured data volume until the job is deleted.

M1 has no built-in authentication. Run it only on a trusted LAN or behind an authenticated reverse proxy; do not expose the port directly to the internet. Lumina upload targets must resolve to loopback/private LAN addresses by default. If your Lumina instance uses a public hostname you control, explicitly permit it with a comma-separated `PANOFORGE_LUMINA_HOSTS` list.

## License

MIT
