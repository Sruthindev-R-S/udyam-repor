#!/usr/bin/env python3
"""Web server for the OFOE DPR HTML editor and LaTeX-to-PDF compiler.

Serves report_editor.html and provides GET /health and POST /compile-pdf
to compile filled LaTeX source into a PDF using pdflatex.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import tempfile
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

BASE_DIR = Path(__file__).resolve().parent
HTML_FILE = BASE_DIR / "report_editor.html"
HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "8765"))
LATEX_TIMEOUT = int(os.environ.get("LATEX_TIMEOUT", "90"))
MAX_PAYLOAD_BYTES = 2_000_000
MAX_CONCURRENT_COMPILES = max(1, int(os.environ.get("MAX_CONCURRENT_COMPILES", "2")))
COMPILE_SEMAPHORE = threading.Semaphore(MAX_CONCURRENT_COMPILES)


class AppHTTPServer(ThreadingHTTPServer):
    """Threaded HTTP server configured for clean container restarts."""

    daemon_threads = True
    allow_reuse_address = True


def compile_latex_to_pdf(latex_source: str) -> bytes:
    """Compile LaTeX source in a temporary directory using two pdflatex passes."""
    if not shutil.which("pdflatex"):
        raise RuntimeError("pdflatex was not found in PATH.")
    if "\\documentclass" not in latex_source or "\\begin{document}" not in latex_source:
        raise ValueError("Invalid LaTeX document payload.")

    with COMPILE_SEMAPHORE, tempfile.TemporaryDirectory(prefix="dpr_latex_") as tmpdir:
        tmp_path = Path(tmpdir)
        tex_path = tmp_path / "report.tex"
        pdf_path = tmp_path / "report.pdf"
        tex_path.write_text(latex_source, encoding="utf-8")

        cmd = [
            "pdflatex",
            "-no-shell-escape",
            "-interaction=nonstopmode",
            "-halt-on-error",
            "report.tex",
        ]
        for pass_num in (1, 2):
            try:
                proc = subprocess.run(
                    cmd,
                    cwd=tmp_path,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    errors="replace",
                    timeout=LATEX_TIMEOUT,
                )
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError(
                    f"pdflatex timed out on pass {pass_num} after {LATEX_TIMEOUT}s."
                ) from exc

            if proc.returncode != 0:
                tail = "\n".join(proc.stdout.splitlines()[-25:])
                raise RuntimeError(f"pdflatex failed on pass {pass_num}:\n{tail}")

        if not pdf_path.exists():
            raise RuntimeError("pdflatex finished without producing report.pdf.")
        return pdf_path.read_bytes()


class EditorHandler(BaseHTTPRequestHandler):
    """HTTP handler serving the editor HTML and LaTeX PDF compilation endpoint."""

    def _send_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _handle_read(self, *, send_body: bool) -> None:
        path = urlparse(self.path).path

        if path in ("/", "/index.html", "/report_editor.html"):
            if not HTML_FILE.exists():
                self.send_error(HTTPStatus.NOT_FOUND, "report_editor.html not found")
                return
            data = HTML_FILE.read_bytes()
            self.send_response(HTTPStatus.OK)
            self._send_cors_headers()
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if send_body:
                self.wfile.write(data)
            return

        if path == "/health":
            payload = json.dumps({
                "ok": True,
                "pdflatex": bool(shutil.which("pdflatex")),
            }).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self._send_cors_headers()
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            if send_body:
                self.wfile.write(payload)
            return

        if path == "/favicon.ico":
            self.send_response(HTTPStatus.NO_CONTENT)
            self.end_headers()
            return

        self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(HTTPStatus.NO_CONTENT)
        self._send_cors_headers()
        self.end_headers()

    def do_HEAD(self) -> None:  # noqa: N802
        self._handle_read(send_body=False)

    def do_GET(self) -> None:  # noqa: N802
        self._handle_read(send_body=True)

    def do_POST(self) -> None:  # noqa: N802
        if urlparse(self.path).path != "/compile-pdf":
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_text_error(HTTPStatus.BAD_REQUEST, "Invalid Content-Length header")
            return

        if length <= 0 or length > MAX_PAYLOAD_BYTES:
            self._send_text_error(HTTPStatus.BAD_REQUEST, "Invalid request size")
            return

        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception as exc:
            self._send_text_error(HTTPStatus.BAD_REQUEST, f"Invalid JSON: {exc}")
            return

        if not isinstance(body, dict) or not isinstance(body.get("latex"), str):
            self._send_text_error(
                HTTPStatus.BAD_REQUEST, "Expected JSON object with string 'latex'"
            )
            return

        try:
            pdf_bytes = compile_latex_to_pdf(body["latex"])
        except ValueError as exc:
            self._send_text_error(HTTPStatus.BAD_REQUEST, str(exc))
            return
        except Exception as exc:
            self._send_text_error(HTTPStatus.INTERNAL_SERVER_ERROR, str(exc))
            return

        self.send_response(HTTPStatus.OK)
        self._send_cors_headers()
        self.send_header("Content-Type", "application/pdf")
        self.send_header("Content-Disposition", 'attachment; filename="report.pdf"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(pdf_bytes)))
        self.end_headers()
        self.wfile.write(pdf_bytes)

    def _send_text_error(self, status: HTTPStatus, message: str) -> None:
        data = message.encode("utf-8")
        self.send_response(status)
        self._send_cors_headers()
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: object) -> None:
        print(f"[compile_server] {self.address_string()} - {format % args}", flush=True)


def main() -> None:
    def _handle_sigterm(_signum: int, _frame: object) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, _handle_sigterm)
    server = AppHTTPServer((HOST, PORT), EditorHandler)
    print(f"Serving OFOE DPR Editor at http://{HOST}:{PORT}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
