# OFOE Detailed Project Report Editor

Interactive web editor and LaTeX-to-PDF compiler for the One Family One Enterprise (OFOE) Detailed Project Report.

## Files

- `report_editor.html` — Live browser editor, financial calculator, A4 preview, `.tex` exporter, and PDF print/compile UI.
- `compile_server.py` — Python HTTP server serving `report_editor.html`, `GET /health`, and `POST /compile-pdf` (via `pdflatex`).
- `Dockerfile` — Container image with Python 3.12 and the required TeX Live packages for `pdflatex`.
- `render.yaml` — Render Blueprint configuration (`runtime: docker`).

## Deploy on Render

1. Push this repository to GitHub or GitLab.
2. In Render, either:
   - Create a **New Blueprint** from the repository (`render.yaml` configures the Docker web service and `/health` check), or
   - Create a **New Web Service** with **Docker** runtime pointing to this repository.
3. Render builds the `Dockerfile`, injects `PORT`, and starts `python3 compile_server.py`.

### Environment Variables

- `HOST` — Bind address (default: `0.0.0.0`)
- `PORT` — Listening port (default: `8765`, set to `10000` in container/`render.yaml`)
- `LATEX_TIMEOUT` — Per-pass `pdflatex` timeout in seconds (default: `90`)
- `MAX_CONCURRENT_COMPILES` — Max simultaneous `pdflatex` runs (default: `2`)

## Run Locally

Requires Python 3 and `pdflatex` (for server-side LaTeX PDF compilation):

```bash
python3 compile_server.py
```

Open `http://127.0.0.1:8765/` in your browser.
# udyam-repor
