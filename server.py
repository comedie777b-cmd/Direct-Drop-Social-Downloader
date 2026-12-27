"""Local-by-default server for downloading a single public supported video."""
import json
import os
import re
import selectors
import shutil
import subprocess
import sys
import tempfile
import time
import threading
import unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent
MAX_BYTES = 150 * 1024 * 1024
MAX_BODY = 8192
TIMEOUT = 300
SLOTS = threading.BoundedSemaphore(2)
VIDEO_ID = re.compile(r'^[A-Za-z0-9_-]{11}$')
YOUTUBE_HOSTS = {'youtube.com', 'www.youtube.com', 'm.youtube.com', 'music.youtube.com', 'youtu.be', 'www.youtu.be'}
TIKTOK_HOSTS = {'tiktok.com', 'www.tiktok.com', 'm.tiktok.com'}
TIKTOK_SHORT_HOSTS = {'vm.tiktok.com', 'vt.tiktok.com'}
INSTAGRAM_HOSTS = {'instagram.com', 'www.instagram.com', 'm.instagram.com'}
FACEBOOK_HOSTS = {'facebook.com', 'www.facebook.com', 'm.facebook.com', 'web.facebook.com'}
SHORT_CODE = re.compile(r'[A-Za-z0-9_-]+')
NUMERIC_ID = re.compile(r'[0-9]+')
TIKTOK_USER = re.compile(r'[A-Za-z0-9_.]+')
FACEBOOK_USER = re.compile(r'[A-Za-z0-9._-]+')

class ClientError(Exception):
    pass

class DownloadError(Exception):
    pass

def canonical_url(value):
    if not isinstance(value, str) or not value or len(value) > 2048 or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ClientError('Invalid video URL.')
    try:
        u = urlsplit(value)
        if u.scheme.lower() not in ('http', 'https') or not u.netloc or u.username is not None or u.password is not None or u.port is not None:
            raise ValueError
        host = u.hostname
        if not host or u.netloc.lower() != host:
            raise ValueError
        parts = u.path.split('/')
        if host in YOUTUBE_HOSTS:
            if host in ('youtu.be', 'www.youtu.be'):
                if len(parts) != 2:
                    raise ValueError
                video_id = parts[1]
            elif u.path == '/watch':
                values = parse_qs(u.query, keep_blank_values=True).get('v', [])
                if len(values) != 1:
                    raise ValueError
                video_id = values[0]
            elif len(parts) == 3 and parts[1] in ('shorts', 'live', 'embed'):
                video_id = parts[2]
            else:
                raise ValueError
            if not VIDEO_ID.fullmatch(video_id):
                raise ValueError
            return 'https://www.youtube.com/watch?v=' + video_id
        if host in TIKTOK_HOSTS:
            if len(parts) != 4 or not parts[1].startswith('@') or not TIKTOK_USER.fullmatch(parts[1][1:]) or parts[2] != 'video' or not NUMERIC_ID.fullmatch(parts[3]):
                raise ValueError
            return 'https://www.tiktok.com' + u.path
        if host in TIKTOK_SHORT_HOSTS or host == 'fb.watch':
            if len(parts) not in (2, 3) or (len(parts) == 3 and parts[2]) or not SHORT_CODE.fullmatch(parts[1]):
                raise ValueError
            return 'https://' + host + '/' + parts[1] + '/'
        if host in INSTAGRAM_HOSTS:
            if len(parts) not in (3, 4) or (len(parts) == 4 and parts[3]) or parts[1] not in ('p', 'reel', 'reels', 'tv') or not SHORT_CODE.fullmatch(parts[2]):
                raise ValueError
            return 'https://www.instagram.com/' + parts[1] + '/' + parts[2] + '/'
        if host in FACEBOOK_HOSTS:
            if u.path in ('/watch', '/watch/'):
                values = parse_qs(u.query, keep_blank_values=True).get('v', [])
                if len(values) != 1 or not NUMERIC_ID.fullmatch(values[0]):
                    raise ValueError
                return 'https://www.facebook.com/watch/?v=' + values[0]
            path = u.path.rstrip('/')
            if u.path not in (path, path + '/'):
                raise ValueError
            parts = path.split('/')
            if len(parts) == 3 and parts[1] == 'reel' and NUMERIC_ID.fullmatch(parts[2]):
                return 'https://www.facebook.com' + path + '/'
            if len(parts) == 4 and parts[1:3] == ['share', 'v'] and SHORT_CODE.fullmatch(parts[3]):
                return 'https://www.facebook.com' + path + '/'
            if len(parts) == 4 and FACEBOOK_USER.fullmatch(parts[1]) and parts[2] == 'videos' and NUMERIC_ID.fullmatch(parts[3]):
                return 'https://www.facebook.com' + path + '/'
        raise ValueError
    except (ValueError, UnicodeError):
        raise ClientError('Enter a valid single-video YouTube, TikTok, Instagram, or Facebook URL.') from None

def validate_payload(data):
    if not isinstance(data, dict) or set(data) - {'url', 'format', 'quality'}:
        raise ClientError('Expected url, format, and optional quality.')
    url = canonical_url(data.get('url'))
    fmt = data.get('format')
    quality = data.get('quality', 'best')
    if not isinstance(fmt, str) or fmt not in ('mp4', 'mp3'):
        raise ClientError('Format must be mp4 or mp3.')
    if not isinstance(quality, str) or quality not in ('best', '1080', '720', '480'):
        raise ClientError('Quality must be best, 1080, 720, or 480.')
    return url, fmt, quality

def safe_title(title):
    title = unicodedata.normalize('NFKC', title)
    title = ''.join(c if c.isalnum() or c in ' ._-' else ' ' for c in title)
    title = re.sub(r'\s+', ' ', title).strip(' ._-')
    return title[:100].rstrip(' ._-') or 'youtube-video'

def command(url, fmt, quality, directory):
    executable = shutil.which('yt-dlp')
    base = [executable] if executable else [sys.executable, '-m', 'yt_dlp']
    # Cap the short side at 1080 for best, with the existing landscape paths preferred.
    cap = '1080' if quality == 'best' else quality
    selector = ('bestvideo[height<=' + cap + '][ext=mp4]+bestaudio[ext=m4a]/'
                'best[height<=' + cap + '][ext=mp4]/bestvideo[height<=' + cap + ']+bestaudio/'
                'best[height<=' + cap + ']/'
                'bestvideo[width<=' + cap + '][ext=mp4]+bestaudio[ext=m4a]/'
                'best[width<=' + cap + '][ext=mp4]/bestvideo[width<=' + cap + ']+bestaudio/'
                'best[width<=' + cap + ']') if fmt == 'mp4' else 'bestaudio/best'
    args = base + ['--ignore-config', '--no-playlist', '--no-cache-dir', '--no-progress',
                   '--no-write-info-json', '--no-write-thumbnail', '--no-write-subs', '--no-write-auto-subs',
                   '--max-filesize', str(MAX_BYTES), '--socket-timeout', '20', '--retries', '1',
                   '-f', selector, '-o', str(Path(directory) / '%(title).100B [%(id)s].%(ext)s')]
    if shutil.which('node'):
        args += ['--js-runtimes', 'node']
    if fmt == 'mp4':
        args += ['--merge-output-format', 'mp4', '--recode-video', 'mp4']
    else:
        args += ['-x', '--audio-format', 'mp3', '--audio-quality', '0']
    return args + ['--', url]

# Return only fixed messages, never raw downloader diagnostics containing URLs or paths.
def diagnostic_message(stderr):
    text = stderr.lower()
    if any(x in text for x in ('http error 429', 'too many requests', 'rate limit')):
        return 'The platform is rate limiting requests. Wait and try again later.'
    if any(x in text for x in ('sign in to confirm', 'confirm you’re not a bot', "confirm you're not a bot", 'login required', 'requires authentication', 'authentication required', 'members-only', 'private video')):
        return 'The platform requires sign-in or bot verification, or this video is private. Only public videos are supported.'
    if any(x in text for x in ('not available in your country', 'not available in your region', 'geo restricted', 'geo-restricted', 'geographically restricted')):
        return 'This video is unavailable in the server’s region.'
    if any(x in text for x in ('no supported javascript runtime', 'no supported javascript runtimes', 'no supported js runtime', 'javascript runtime could not be found', 'javascript runtime was not found')):
        return 'A supported JavaScript runtime is missing. Install Node.js 22 or newer or Deno, then restart the service.'
    if any(x in text for x in ('js challenge', 'javascript challenge', 'challenge solving failed', 'challenge solver', 'yt-dlp-ejs', 'yt_dlp_ejs', 'ejs component', 'ejs scripts')):
        return 'YouTube JavaScript challenge components may be missing or outdated. Reinstall yt-dlp with the default extras and a supported JavaScript runtime, then restart.'
    if any(x in text for x in ('requested format is not available', 'requested format not available', 'no video formats found')):
        return 'The selected quality or format is unavailable. Try another quality or update yt-dlp.'
    if any(x in text for x in ('no module named yt_dlp', 'no module named yt-dlp', 'yt-dlp: not found')):
        return 'The downloader is not installed. Install the project requirements and restart the service.'
    return 'Download failed. The video may be unavailable, restricted, too large, or require an updated downloader.'

# Keep at most 64 KiB in memory while continuing to drain the pipe, so an
# unusually noisy subprocess cannot fill disk or block on a full stderr pipe.
STDERR_LIMIT = 64 * 1024
def run_downloader(args):
    proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.PIPE)
    captured = bytearray()
    deadline = time.monotonic() + TIMEOUT
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(proc.stderr, selectors.EVENT_READ)
            while selector.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(args, TIMEOUT)
                for key, _ in selector.select(remaining):
                    chunk = os.read(key.fd, 8192)
                    if not chunk:
                        selector.unregister(key.fileobj)
                    elif len(captured) < STDERR_LIMIT:
                        captured.extend(chunk[:STDERR_LIMIT - len(captured)])
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(args, TIMEOUT)
            returncode = proc.wait(timeout=remaining)
        return returncode, captured.decode('utf-8', errors='replace')
    except BaseException:
        proc.kill()
        proc.wait()
        raise
    finally:
        proc.stderr.close()

def produce(url, fmt, quality, directory):
    try:
        returncode, stderr = run_downloader(command(url, fmt, quality, directory))
    except subprocess.TimeoutExpired:
        raise DownloadError('The download timed out.') from None
    except OSError:
        raise DownloadError('The download service is unavailable.') from None
    if returncode:
        raise DownloadError(diagnostic_message(stderr))
    files = [p for p in Path(directory).iterdir() if p.is_file() and not p.is_symlink() and p.suffix.lower() == '.' + fmt]
    if len(files) != 1:
        raise DownloadError('The downloader did not produce a usable file.')
    path = files[0]
    if path.stat().st_size > MAX_BYTES:
        raise DownloadError('The completed file exceeds the 150 MiB limit.')
    return path

class QuietHTTPServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        # Avoid leaking paths or URLs through uncaught handler tracebacks.
        pass

class Handler(BaseHTTPRequestHandler):
    server_version = 'LocalDownloader'
    sys_version = ''
    def log_message(self, format, *args):
        # Paths and URLs can contain sensitive data; do not log request lines.
        pass
    def error_json(self, code, message):
        body = json.dumps({'error': message}).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        if self.path != '/':
            self.error_json(404, 'Not found.')
            return
        try:
            content = (ROOT / 'index.html').read_bytes()
        except OSError:
            self.error_json(503, 'Frontend is not available.')
            return
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(content)))
        self.end_headers()
        self.wfile.write(content)
    def do_POST(self):
        if self.path != '/api/download':
            self.error_json(404, 'Not found.')
            return
        if self.headers.get('Transfer-Encoding'):
            self.error_json(400, 'Transfer encoding is not supported.')
            self.close_connection = True
            return
        try:
            if self.headers.get_content_type() != 'application/json':
                raise ClientError('Content-Type must be application/json.')
            length = int(self.headers.get('Content-Length', ''))
            if length <= 0 or length > MAX_BODY:
                raise ValueError
            data = json.loads(self.rfile.read(length).decode('utf-8'))
            url, fmt, quality = validate_payload(data)
        except (ValueError, UnicodeError, json.JSONDecodeError, ClientError) as e:
            self.close_connection = True
            self.error_json(400, str(e) if isinstance(e, ClientError) else 'Invalid JSON request.')
            return
        if not SLOTS.acquire(blocking=False):
            self.error_json(503, 'The download service is busy; try again later.')
            return
        try:
            with tempfile.TemporaryDirectory(prefix='youtube-download-') as directory:
                try:
                    path = produce(url, fmt, quality, directory)
                except DownloadError as e:
                    self.error_json(502, str(e))
                    return
                filename = safe_title(path.stem) + '.' + fmt
                # ASCII fallback avoids unsafe Content-Disposition header values.
                ascii_name = filename.encode('ascii', 'ignore').decode().strip(' .') or 'youtube-video.' + fmt
                from urllib.parse import quote
                self.send_response(200)
                self.send_header('Content-Type', 'video/mp4' if fmt == 'mp4' else 'audio/mpeg')
                self.send_header('Content-Disposition', "attachment; filename=\"" + ascii_name + "\"; filename*=UTF-8''" + quote(filename))
                self.send_header('Content-Length', str(path.stat().st_size))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                with path.open('rb') as source:
                    shutil.copyfileobj(source, self.wfile, length=64 * 1024)
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            SLOTS.release()

def main():
    host = os.environ.get('HOST', '127.0.0.1')
    port = int(os.environ.get('PORT', '8000'))
    server = QuietHTTPServer((host, port), Handler)
    print('Listening on http://%s:%s' % (host, server.server_port), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()

if __name__ == '__main__':
    main()
