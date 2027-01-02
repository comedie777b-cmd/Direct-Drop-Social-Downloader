#!/usr/bin/env python3
"""Minimal read-only DirectDrop HTTP service, local by default or on Render."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
import json
import os
import re

ROOT = Path(__file__).resolve().parent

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
        return self.json_error(404, 'Not found.')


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
