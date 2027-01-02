#!/usr/bin/env python3
"""DirectDrop HTTP service; local by default, explicitly configured for Render."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parent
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
        # Never use Forwarded or X-Forwarded-* to decide the authority or scheme.
        # Reject duplicate headers rather than accepting a proxy/server parsing mismatch.
        hosts = self.headers.get_all('Host', [])
        origins = self.headers.get_all('Origin', [])
        sites = self.headers.get_all('Sec-Fetch-Site', [])
        if len(hosts) != 1 or len(origins) > 1 or len(sites) > 1:
            return False
        host = hosts[0].lower()
        public_host = getattr(self.server, 'public_host', None)
        if public_host:
            # Render terminates HTTPS upstream; its external default port is 443,
            # unrelated to the internal PORT to which the service listens.
            allowed = {public_host, public_host + ':443'}
            scheme = 'https'
        else:
            port = self.server.server_port
            allowed = {f'127.0.0.1:{port}', f'localhost:{port}'}
            if port == 80:
                allowed |= {'localhost', '127.0.0.1'}
            scheme = 'http'
        if host not in allowed:
            return False
        if origins:
            # Origins use serialized scheme/host/port only, no path/userinfo/query.
            # Accept an explicit default port while comparing equivalent authorities.
            origin = origins[0].lower()
            equivalent = {scheme + '://' + host}
            if public_host:
                equivalent = {'https://' + public_host, 'https://' + public_host + ':443'}
            if origin not in equivalent:
                return False
        # A normal top-level navigation from another site is cross-site. The
        # read-only page may be opened from links; state-changing requests must
        # still be same-origin (or a local/non-browser client without metadata).
        if self.command != 'GET' and sites and sites[0].lower() not in ('', 'same-origin', 'none'):
            return False
        return True

    def do_GET(self):
        if not self.trusted_browser():
            return self.json_error(403, 'Only requests for the configured host and same origin are allowed.')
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
            return self.json_error(403, 'Only requests for the configured host and same origin are allowed.')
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


def configuration(env):
    """Return bind address, port, and public DNS name; reject unsafe configuration."""
    cloud = env.get('RENDER') == 'true'
    try:
        port_text = env.get('PORT', '8000')
        if not port_text.isascii() or not port_text.isdigit():
            raise ValueError
        port = int(port_text)
        if not 1 <= port <= 65535:
            raise ValueError
    except (ValueError, AttributeError):
        raise ValueError('PORT must be an integer from 1 to 65535.') from None
    if not cloud:
        if env.get('HOST', '127.0.0.1') != '127.0.0.1':
            raise ValueError('HOST must be 127.0.0.1 unless RENDER=true.')
        return '127.0.0.1', port, None
    if env.get('HOST', '0.0.0.0') != '0.0.0.0':
        raise ValueError('In Render mode HOST must be 0.0.0.0 or unset.')
    # Explicit operator-provided public hostname, or Render's documented external
    # hostname. Do not derive it from inbound headers. No URLs, ports, wildcards,
    # local names, non-ASCII, IP literals, or malformed DNS labels are accepted.
    hostname = env.get('PUBLIC_HOSTNAME') or env.get('RENDER_EXTERNAL_HOSTNAME') or ''
    hostname = hostname.lower()
    labels = hostname.split('.')
    if (not hostname.isascii() or len(hostname) > 253 or len(labels) < 2 or
        not re.fullmatch(r'[a-z][a-z0-9-]*[a-z0-9]|[a-z]', labels[-1]) or
        any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label) for label in labels) or
        hostname in {'localhost', 'localhost.localdomain'} or hostname.endswith('.localhost') or
        hostname.endswith('.local') or hostname.endswith('.internal')):
        raise ValueError('Render mode requires PUBLIC_HOSTNAME or RENDER_EXTERNAL_HOSTNAME as a valid public DNS hostname (no scheme or port).')
    return '0.0.0.0', port, hostname


def main():
    try:
        host, port, public_host = configuration(os.environ)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    http = ThreadingHTTPServer((host, port), Handler)
    http.public_host = public_host
    if public_host:
        print(f'Listening on {host}:{http.server_port}; public origin https://{public_host}', flush=True)
    else:
        print(f'Open http://127.0.0.1:{http.server_port}/', flush=True)
    try:
        http.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        http.server_close()


if __name__ == '__main__':
    main()
