#!/usr/bin/env python3
"""DirectDrop: public, single-video downloads via yt-dlp. Run behind a reverse proxy."""
import concurrent.futures, http.server, ipaddress, json, os, re, select, shutil, socket, socketserver, subprocess, sys, tempfile, threading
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
        if not LIMIT.acquire(blocking=False): return self.error_json(429,'The downloader is busy. Try again shortly.')
        try:
            with tempfile.TemporaryDirectory(prefix='directdrop-') as tmp:
                # Use yt-dlp's native HTTPS downloader through a local public-address-only proxy.
                # Prefer a single file with audio/video; no remote URL is handed to ffmpeg.
                cmd=[sys.executable,'-m','yt_dlp','--ignore-config','--no-playlist','--no-cache-dir','--no-part','--no-progress','--no-warnings','--no-overwrites','--socket-timeout','15','--retries','1','--fragment-retries','1','--max-filesize','150M','--proxy',PROXY,'--downloader','native','--hls-prefer-native','--format','best[protocol=https][ext=mp4][vcodec!=none][acodec!=none]/best[protocol=https][vcodec!=none][acodec!=none]' if kind=='mp4' else 'bestaudio[protocol=https]/best[protocol=https]','--output',str(Path(tmp)/'source.%(ext)s'),'--',url]
                try: result=subprocess.run(cmd,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=180)
                except subprocess.TimeoutExpired: return self.error_json(504,'The video took too long to retrieve. Try another public link.')
                sources=list(Path(tmp).glob('source.*'))
                if result.returncode or len(sources)!=1:
                    return self.error_json(422,'Could not retrieve this video. It may be private, unavailable, too large, blocked by the platform, or require a login.')
                source=sources[0]
                if source.stat().st_size>MAX_SIZE: return self.error_json(413,'This file exceeds the 150 MiB limit.')
                out=Path(tmp)/('download.'+kind)
                if kind=='mp4' and source.suffix.lower()=='.mp4': shutil.move(str(source),str(out))
                else:
                    codec=['-vn','-codec:a','libmp3lame','-b:a','192k'] if kind=='mp3' else ['-c:v','libx264','-preset','veryfast','-c:a','aac','-movflags','+faststart']
                    try: converted=subprocess.run(['ffmpeg','-nostdin','-v','error','-protocol_whitelist','file,pipe','-i',str(source),*codec,'-fs',str(MAX_SIZE+1),'-y',str(out)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=180)
                    except subprocess.TimeoutExpired: return self.error_json(504,'Conversion took too long.')
                    if converted.returncode or not out.exists(): return self.error_json(422,'The retrieved media could not be converted.')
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
    print(f'DirectDrop listening on port {PORT}',flush=True)
    ThreadServer(('0.0.0.0',PORT),App).serve_forever()
