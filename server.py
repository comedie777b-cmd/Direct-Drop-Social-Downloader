#!/usr/bin/env python3
"""DirectDrop local-only HTTP service. Requires yt-dlp and ffmpeg for downloads."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parent
PORT = int(os.environ.get('PORT', '8000'))
HOST = os.environ.get('HOST', '127.0.0.1')
MAX_INPUT = 8192
MAX_FILE = 150 * 1024 * 1024
TIMEOUT = 300
SLOTS = threading.BoundedSemaphore(2)
TIKTOK = {'tiktok.com', 'www.tiktok.com', 'm.tiktok.com', 'vm.tiktok.com', 'vt.tiktok.com'}
INSTAGRAM = {'instagram.com', 'www.instagram.com', 'm.instagram.com'}
FACEBOOK = {'facebook.com', 'www.facebook.com', 'm.facebook.com', 'web.facebook.com', 'fb.watch'}
YOUTUBE = {'youtube.com', 'www.youtube.com', 'm.youtube.com', 'music.youtube.com', 'youtu.be', 'www.youtu.be'}


def canonical_url(value):
    if not isinstance(value, str) or len(value) > 2048 or any(ord(c) < 33 or ord(c) == 127 for c in value):
        raise ValueError('Enter a valid public video URL.')
    try:
        u = urlsplit(value)
        host = (u.hostname or '').lower()
        if u.scheme.lower() not in ('http', 'https') or u.username is not None or u.password is not None or u.port is not None or not host or u.netloc.lower() != host:
            raise ValueError
    except ValueError:
        raise ValueError('Enter a valid public video URL without credentials or a port.') from None
    path = u.path
    if host in YOUTUBE:
        raise ValueError('YouTube downloads are handled by the third-party site in the page.')
    if host in TIKTOK:
        if host in {'vm.tiktok.com', 'vt.tiktok.com'}:
            ok = re.fullmatch(r'/[A-Za-z0-9]{4,32}/?', path)
        else:
            ok = re.fullmatch(r'/@[A-Za-z0-9._-]{1,64}/video/[0-9]{5,25}/?', path)
    elif host in INSTAGRAM:
        ok = re.fullmatch(r'/(?:p|reel|reels|tv)/[A-Za-z0-9_-]{3,40}/?', path)
    elif host in FACEBOOK:
        if host == 'fb.watch':
            ok = re.fullmatch(r'/[A-Za-z0-9_-]{3,40}/?', path)
        elif re.fullmatch(r'/watch/?', path):
            ids = parse_qs(u.query, keep_blank_values=True).get('v', [])
            if len(ids) != 1 or not re.fullmatch(r'[0-9]{3,30}', ids[0]):
                raise ValueError('Enter a single public Facebook video URL.')
            return 'https://' + host + '/watch/?v=' + ids[0]
        else:
            ok = (re.fullmatch(r'/reel/[0-9]{3,30}/?', path) or
                  re.fullmatch(r'/share/(?:v|r)/[A-Za-z0-9_-]{3,80}/?', path) or
                  re.fullmatch(r'/[A-Za-z0-9._-]{1,100}/videos/[0-9]{3,30}/?', path))
    else:
        raise ValueError('Unsupported video host.')
    if not ok:
        raise ValueError('Enter a supported single-video URL for this platform.')
    return 'https://' + host + path


def validate_body(data):
    if not isinstance(data, dict):
        raise ValueError('Expected a JSON object.')
    url = canonical_url(data.get('url'))
    fmt = data.get('format')
    quality = data.get('quality', 'best')
    if not isinstance(fmt, str) or not isinstance(quality, str) or fmt not in ('mp3', 'mp4') or quality not in ('best', '480', '720', '1080'):
        raise ValueError('Unsupported format or quality.')
    return url, fmt, quality


def build_command(url, fmt, quality, directory):
    cmd = [sys.executable, '-m', 'yt_dlp', '--ignore-config', '--no-playlist', '--no-cache-dir',
           '--no-warnings', '--no-progress', '--no-simulate', '--no-mtime',
           '--no-overwrites', '--max-filesize', str(MAX_FILE), '--socket-timeout', '20', '--retries', '2',
           '--fragment-retries', '2', '--restrict-filenames', '-o', str(Path(directory) / 'download.%(ext)s')]
    if fmt == 'mp3':
        cmd += ['-f', 'bestaudio/best', '-x', '--audio-format', 'mp3', '--audio-quality', '0']
    else:
        cap = 1080 if quality == 'best' else int(quality)
        # Do not silently select a known larger format; dimensionless formats may be chosen.
        selector = f'bv*[height<={cap}]+ba/b[height<={cap}]/bv*[width<={cap}]+ba/b[width<={cap}]/b[height=?][width=?]'
        cmd += ['-f', selector, '--merge-output-format', 'mp4', '--recode-video', 'mp4']
    return cmd + ['--', url]


def prepare(url, fmt, quality, directory):
    if not shutil.which('ffmpeg'):
        raise RuntimeError('ffmpeg is not installed on the server.')
    try:
        result = subprocess.run(build_command(url, fmt, quality, directory), stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=TIMEOUT, check=False, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise RuntimeError('Download timed out. Please try a shorter public video.') from None
    if result.returncode:
        raise RuntimeError('Download failed. The post may be private, restricted, unsupported, too large, or temporarily unavailable; ensure yt-dlp is installed and up to date.')
    files = list(Path(directory).glob('download.' + fmt))
    if len(files) != 1 or not files[0].is_file():
        raise RuntimeError('The downloader did not produce the requested format.')
    if files[0].stat().st_size > MAX_FILE:
        raise RuntimeError('The output exceeds the 150 MiB limit.')
    return files[0]


class Handler(BaseHTTPRequestHandler):
    server_version = 'DirectDrop/1.0'
    def log_message(self, fmt, *args):
        # Never log supplied video URLs or request lines.
        pass

    def json_error(self, status, message):
        body = json.dumps({'error': message}).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def trusted_browser(self):
        # Reject forged Host and cross-origin requests. A missing Origin is allowed for local CLI clients.
        host = self.headers.get('Host', '').lower()
        allowed = {f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'}
        if self.server.server_port == 80:
            allowed |= {'localhost', '127.0.0.1'}
        if host not in allowed:
            return False
        origin = self.headers.get('Origin')
        if origin is not None and origin.lower() != 'http://' + host:
            return False
        if self.headers.get('Sec-Fetch-Site', '').lower() not in ('', 'same-origin', 'none'):
            return False
        return True

    def do_GET(self):
        if not self.trusted_browser():
            return self.json_error(403, 'Only local same-origin requests are allowed.')
        if urlsplit(self.path).path not in ('/', '/index.html'):
            return self.json_error(404, 'Not found.')
        try:
            body = (ROOT / 'index.html').read_bytes()
        except OSError:
            return self.json_error(500, 'index.html is missing next to server.py.')
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if not self.trusted_browser():
            return self.json_error(403, 'Only local same-origin requests are allowed.')
        if self.path != '/api/download':
            return self.json_error(404, 'Not found.')
        if self.headers.get_content_type() != 'application/json':
            return self.json_error(415, 'Content-Type must be application/json.')
        try:
            raw_length = self.headers.get('Content-Length', '')
            if not raw_length.isascii() or not raw_length.isdigit():
                raise ValueError('A valid Content-Length is required.')
            length = int(raw_length)
            if not 0 < length <= MAX_INPUT:
                raise ValueError('Request body is too large or empty.')
            data = json.loads(self.rfile.read(length))
            url, fmt, quality = validate_body(data)
        except (ValueError, UnicodeError, json.JSONDecodeError) as exc:
            return self.json_error(400, str(exc) or 'Invalid request.')
        if not SLOTS.acquire(blocking=False):
            return self.json_error(503, 'Server is busy. Please try again shortly.')
        try:
            with tempfile.TemporaryDirectory(prefix='directdrop-') as tmp:
                try:
                    output = prepare(url, fmt, quality, tmp)
                except RuntimeError as exc:
                    return self.json_error(502, str(exc))
                self.send_response(200)
                self.send_header('Content-Type', 'video/mp4' if fmt == 'mp4' else 'audio/mpeg')
                self.send_header('Content-Disposition', "attachment; filename*=UTF-8''" + quote('directdrop.' + fmt))
                self.send_header('Content-Length', str(output.stat().st_size))
                self.send_header('Cache-Control', 'no-store')
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.end_headers()
                with output.open('rb') as f:
                    shutil.copyfileobj(f, self.wfile, 1024 * 1024)
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            SLOTS.release()


def main():
    try:
        if not ipaddress.ip_address(HOST).is_loopback or ':' in HOST:
            raise ValueError
    except ValueError:
        raise SystemExit('HOST must be an IPv4 loopback address (default 127.0.0.1).')
    if HOST != '127.0.0.1':
        raise SystemExit('HOST must be 127.0.0.1.')
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f'Open http://127.0.0.1:{server.server_port}/', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
