#!/usr/bin/env python3
"""DirectDrop — Social video downloader server."""

import http.server
import json
import os
import subprocess
import tempfile
import urllib.parse

HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", 8000))

MAX_BYTES = 150 * 1024 * 1024  # 150 MiB


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002
        pass  # silence per-request noise

    # ------------------------------------------------------------------ GET --
    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            self._serve_file("index.html", "text/html; charset=utf-8")
        else:
            self.send_response(404)
            self.end_headers()

    def _serve_file(self, name, content_type):
        try:
            with open(name, "rb") as fh:
                data = fh.read()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except FileNotFoundError:
            self.send_response(404)
            self.end_headers()

    # ----------------------------------------------------------------- POST --
    def do_POST(self):
        if self.path == "/api/download":
            self._handle_download()
        else:
            self.send_response(404)
            self.end_headers()

    def _handle_download(self):
        length = int(self.headers.get("Content-Length", 0))
        try:
            body = json.loads(self.rfile.read(length))
        except (json.JSONDecodeError, ValueError):
            self._error(400, "Invalid request body.")
            return

        url = body.get("url", "").strip()
        fmt = body.get("format", "mp4")
        quality = body.get("quality", "best")

        if not url:
            self._error(400, "URL is required.")
            return

        # Build yt-dlp command
        cmd = ["yt-dlp", "--no-playlist", "--no-warnings"]

        if fmt == "mp3":
            cmd += ["-x", "--audio-format", "mp3", "--audio-quality", "0"]
        else:
            height_map = {"1080": 1080, "720": 720, "480": 480}
            h = height_map.get(quality, 1080)
            fmt_str = (
                f"bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]"
                f"/bestvideo[height<={h}]+bestaudio"
                f"/best[height<={h}]"
            )
            cmd += ["-f", fmt_str, "--merge-output-format", "mp4"]

        with tempfile.TemporaryDirectory() as tmpdir:
            out_tmpl = os.path.join(tmpdir, "%(title)s.%(ext)s")
            cmd += ["-o", out_tmpl, url]

            try:
                proc = subprocess.run(
                    cmd, capture_output=True, text=True, timeout=300
                )
            except subprocess.TimeoutExpired:
                self._error(500, "Download timed out.")
                return

            if proc.returncode != 0:
                self._error(
                    500,
                    "Download failed. The video may be unavailable or restricted.",
                )
                return

            files = os.listdir(tmpdir)
            if not files:
                self._error(500, "No file was produced.")
                return

            filepath = os.path.join(tmpdir, files[0])
            size = os.path.getsize(filepath)

            if size > MAX_BYTES:
                self._error(413, "File exceeds the 150 MiB limit.")
                return

            encoded_name = urllib.parse.quote(files[0])
            mime = "audio/mpeg" if fmt == "mp3" else "video/mp4"

            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(size))
            self.send_header(
                "Content-Disposition",
                f"attachment; filename*=UTF-8''{encoded_name}",
            )
            self.end_headers()

            with open(filepath, "rb") as fh:
                while True:
                    chunk = fh.read(65536)
                    if not chunk:
                        break
                    try:
                        self.wfile.write(chunk)
                    except (BrokenPipeError, ConnectionResetError):
                        return

    # --------------------------------------------------------------- helpers --
    def _error(self, code, message):
        body = json.dumps({"error": message}).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    server = http.server.ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"DirectDrop listening on {HOST}:{PORT}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
