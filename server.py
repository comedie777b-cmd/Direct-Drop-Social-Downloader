#!/usr/bin/env python3
"""DirectDrop: public, single-video downloads via yt-dlp. Run behind a reverse proxy."""
import http.server, ipaddress, json, os, select, shutil, socket, socketserver, subprocess, sys, tempfile, threading, importlib.util
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
PORT = int(os.environ.get('PORT', '8000'))
MAX_SIZE = 150 * 1024 * 1024
LIMIT = threading.BoundedSemaphore(int(os.environ.get('MAX_JOBS', '2')))
PLATFORMS = {'youtube.com','youtu.be','tiktok.com','facebook.com','fb.watch','instagram.com'}

def public_socket(host, port):
    if port not in (80, 443): raise ValueError('Unsupported port')
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if not infos: raise ValueError('Host not found')
    # Reject all mixed private/public DNS answers; connect to the validated IP directly.
    for info in infos:
        if not ipaddress.ip_address(info[4][0]).is_global: raise ValueError('Non-public address')
    last = None
    for family, typ, proto, _, address in infos:
        s = socket.socket(family, typ, proto); s.settimeout(15)
        try: s.connect(address); s.settimeout(None); return s
        except OSError as e: last=e; s.close()
    raise last or OSError('Host unreachable')

class Proxy(http.server.BaseHTTPRequestHandler):
    protocol_version='HTTP/1.0'
    def log_message(self, *args): pass
    def do_CONNECT(self):
        remote=None
        try:
            u=urlsplit('https://'+self.path)
            if not u.hostname or u.username or u.password: raise ValueError('Invalid host')
            remote=public_socket(u.hostname,u.port or 443)
            self.send_response(200, 'Connection Established'); self.end_headers()
            self.connection.setblocking(False); remote.setblocking(False)
            sockets=[self.connection,remote]
            while True:
                readable,_,exceptional=select.select(sockets,[],sockets,30)
                if exceptional or not readable: break
                for source in readable:
                    try: data=source.recv(65536)
                    except (BlockingIOError, OSError): data=b''
                    if not data: return
                    dest=remote if source is self.connection else self.connection
                    dest.setblocking(True); dest.settimeout(30); dest.sendall(data); dest.setblocking(False)
        except Exception:
            if not remote:
                try: self.send_error(502)
                except Exception: pass
        finally:
            if remote: remote.close()
    def do_GET(self): self.send_error(403, 'Use HTTPS')

class ThreadServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads=True
    allow_reuse_address=True

proxy=ThreadServer(('127.0.0.1',0),Proxy)
threading.Thread(target=proxy.serve_forever,daemon=True).start()
PROXY='http://127.0.0.1:'+str(proxy.server_port)

def valid_url(raw):
    if not isinstance(raw,str) or len(raw)>4096: return False
    try:
        u=urlsplit(raw); host=(u.hostname or '').lower().rstrip('.')
        return (u.scheme=='https' and not u.username and not u.password and u.port in (None,443)
                and any(host==domain or host.endswith('.'+domain) for domain in PLATFORMS))
    except ValueError: return False

def runtime_checks():
    # Report only installation metadata, never submitted URLs, cookies or extractor output.
    def module_exists(name):
        try: return importlib.util.find_spec(name) is not None
        except (ImportError, ValueError): return False
    return {'yt_dlp': module_exists('yt_dlp'), 'yt_dlp_ejs': module_exists('yt_dlp_ejs'),
            'deno': bool(shutil.which('deno')), 'ffmpeg': bool(shutil.which('ffmpeg'))}

def classify_failure(stderr):
    # Do not log raw extractor output: it may contain video URLs or tokens.
    text = stderr.decode('utf-8', errors='replace').lower()
    if "confirm you’re not a bot" in text or "confirm you're not a bot" in text or 'confirm you are not a bot' in text:
        return 'youtube_bot_verification', 'YouTube requested a bot-verification check. This server cannot complete it.'
    if 'sign in' in text or 'login required' in text or 'authentication' in text or 'confirm your age' in text:
        return 'platform_login_required', 'The platform requested sign-in or account verification for this video.'
    if 'no supported javascript runtime' in text or 'no supported javascript runtimes' in text or 'ejs challenge' in text or 'challenge solving failed' in text:
        return 'youtube_runtime_unavailable', 'YouTube compatibility components are missing or could not run. Check the server logs and redeploy the current Docker build.'
    if 'requested format is not available' in text or 'no video formats found' in text or 'no suitable formats' in text:
        return 'no_matching_format', 'No compatible downloadable format was found for this video.'
    if 'larger than max-filesize' in text or 'file is larger than' in text or 'file is too large' in text:
        return 'file_too_large', 'This video exceeds the download size limit.'
    if 'unsupported url' in text or 'is not a valid url' in text:
        return 'unsupported_link', 'This link is not supported by the installed downloader version.'
    if 'private video' in text or 'video unavailable' in text or 'has been removed' in text or 'not available' in text:
        return 'unavailable', 'The video is private, unavailable, or restricted for this server.'
    if 'timed out' in text or 'timeout' in text:
        return 'network_timeout', 'The platform took too long to respond.'
    if 'proxy' in text or 'connection refused' in text or 'network is unreachable' in text or 'unable to download webpage' in text:
        return 'network_or_proxy', 'The server could not reach the platform or a required media host.'
    if 'no module named yt_dlp' in text:
        return 'missing_downloader', 'The server downloader is not installed correctly.'
    return 'extractor_unknown', 'The server could not retrieve this video. Check the service logs for the failure category.'

class App(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *args): pass # URLs are not logged
    def headers_extra(self):
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
    def error_json(self, code, message):
        payload=json.dumps({'error':message}).encode(); self.send_response(code); self.headers_extra(); self.send_header('Content-Type','application/json'); self.send_header('Cache-Control','no-store'); self.send_header('Content-Length',str(len(payload))); self.end_headers(); self.wfile.write(payload)
    def do_GET(self):
        if self.path not in ('/','/index.html'): return self.error_json(404,'Not found.')
        data=(ROOT/'index.html').read_bytes(); self.send_response(200); self.headers_extra(); self.send_header('Content-Type','text/html; charset=utf-8'); self.send_header('Content-Length',str(len(data))); self.end_headers(); self.wfile.write(data)
    def do_POST(self):
        if self.path!='/api/download': return self.error_json(404,'Not found.')
        try:
            length=int(self.headers.get('Content-Length','0'))
            if length<1 or length>8192: raise ValueError()
            data=json.loads(self.rfile.read(length)); url=data.get('url'); kind=data.get('format','mp4')
            if not valid_url(url) or kind not in ('mp4','mp3'): raise ValueError()
        except (ValueError,TypeError,AttributeError,json.JSONDecodeError): return self.error_json(400,'Enter a valid HTTPS YouTube, TikTok, Facebook or Instagram link.')
        checks=runtime_checks()
        if not checks['yt_dlp'] or not checks['ffmpeg']:
            return self.error_json(503,'A required server component is missing. Ask the site owner to check the deployment logs.')
        if not LIMIT.acquire(blocking=False): return self.error_json(429,'The downloader is busy. Try again shortly.')
        try:
            with tempfile.TemporaryDirectory(prefix='directdrop-') as tmp:
                # Use separate, native HTTPS downloads via the validating proxy.
                # Try a complete progressive video first, then a local-only merge
                # when the platform offers separate video and audio tracks.
                common=[sys.executable,'-m','yt_dlp','--ignore-config','--no-playlist','--no-cache-dir','--no-part','--no-progress','--no-warnings','--no-overwrites','--socket-timeout','15','--retries','1','--fragment-retries','1','--max-filesize','150M','--proxy',PROXY,'--downloader','native','--hls-prefer-native']
                def retrieve(prefix, selector):
                    pattern=str(Path(tmp)/(prefix+'.%(ext)s'))
                    cmd=common+['--format',selector,'--output',pattern,'--',url]
                    result=subprocess.run(cmd,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=180)
                    files=list(Path(tmp).glob(prefix+'.*'))
                    if result.returncode:
                        return None, classify_failure(result.stderr), result.returncode
                    if len(files)!=1:
                        return None, ('unexpected_output','The server did not produce exactly one media file.'), result.returncode
                    if files[0].stat().st_size > MAX_SIZE:
                        return None, ('file_too_large','This video exceeds the download size limit.'), result.returncode
                    return files[0], None, result.returncode
                def failure(problem, code):
                    category, message = problem
                    print('Download failed: category='+category+'; exit='+str(code),flush=True)
                    return self.error_json(422, message+' (Reference: '+category+')')
                out=Path(tmp)/('download.'+kind)
                try:
                    if kind=='mp3':
                        source, problem, code=retrieve('source','bestaudio[protocol=https]/best[protocol=https][acodec!=none]')
                        if problem: return failure(problem,code)
                        inputs=['-i',str(source)]
                        codec=['-vn','-codec:a','libmp3lame','-b:a','192k']
                    else:
                        source, problem, code=retrieve('source','best[protocol=https][ext=mp4][vcodec!=none][acodec!=none]/best[protocol=https][vcodec!=none][acodec!=none]')
                        if problem and problem[0]=='no_matching_format':
                            video, problem, code=retrieve('video','bestvideo[protocol=https]')
                            if problem: return failure(problem,code)
                            audio, problem, code=retrieve('audio','bestaudio[protocol=https]')
                            if problem: return failure(problem,code)
                            if video.stat().st_size+audio.stat().st_size>MAX_SIZE:
                                return self.error_json(413,'The combined source files exceed the 150 MiB limit.')
                            inputs=['-i',str(video),'-protocol_whitelist','file,pipe','-i',str(audio)]
                            codec=['-map','0:v:0','-map','1:a:0','-c:v','libx264','-preset','veryfast','-c:a','aac','-movflags','+faststart']
                        elif problem: return failure(problem,code)
                        elif source.suffix.lower()=='.mp4':
                            shutil.move(str(source),str(out)); inputs=None
                        else:
                            inputs=['-i',str(source)]
                            codec=['-c:v','libx264','-preset','veryfast','-c:a','aac','-movflags','+faststart']
                    if inputs is not None:
                        # Inputs are local files only; ffmpeg cannot fetch remote media.
                        converted=subprocess.run(['ffmpeg','-nostdin','-v','error','-protocol_whitelist','file,pipe',*inputs,*codec,'-fs',str(MAX_SIZE+1),'-y',str(out)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=180)
                        if converted.returncode or not out.exists(): return self.error_json(422,'The retrieved media could not be converted.')
                except subprocess.TimeoutExpired:
                    return self.error_json(504,'Retrieval or conversion took too long. Try a shorter video.')
                size=out.stat().st_size
                if not size or size>MAX_SIZE: return self.error_json(413,'The output exceeds the 150 MiB limit or is empty.')
                self.send_response(200); self.headers_extra(); self.send_header('Content-Type','audio/mpeg' if kind=='mp3' else 'video/mp4'); self.send_header('Content-Disposition','attachment; filename="download.'+kind+'"'); self.send_header('Content-Length',str(size)); self.send_header('Cache-Control','no-store'); self.end_headers()
                with out.open('rb') as f: shutil.copyfileobj(f,self.wfile,1024*1024)
        except (BrokenPipeError,ConnectionResetError): pass
        except Exception: 
            try: self.error_json(500,'The download could not be completed. Try again later.')
            except (BrokenPipeError,ConnectionResetError): pass
        finally: LIMIT.release()

if __name__=='__main__':
    checks=runtime_checks()
    print('DirectDrop components: '+', '.join(k+'='+('ready' if v else 'missing') for k,v in checks.items()),flush=True)
    if not (checks['deno'] and checks['yt_dlp_ejs']):
        print('YouTube compatibility warning: Deno or yt-dlp-ejs is missing; video formats may be unavailable.',flush=True)
    print(f'DirectDrop listening on port {PORT}',flush=True)
    ThreadServer(('0.0.0.0',PORT),App).serve_forever()
