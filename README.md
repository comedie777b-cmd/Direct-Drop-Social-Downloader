# DirectDrop: public video downloader

A small Python standard-library HTTP server that serves the supplied `index.html` and downloads **one public YouTube, TikTok, Instagram, or Facebook video** at a time through yt-dlp and ffmpeg. Only download material you own or have permission to use. No cookies, account login, DRM circumvention, or playlist downloading are supported. Availability depends on the platform, content, region, and the installed yt-dlp version.

## Run locally

Requires Python 3.10+, ffmpeg, and a supported JavaScript runtime for current YouTube extraction: Node.js 22+ or Deno. Install ffmpeg and Node.js (or Deno) using your operating system’s package manager, then:

```sh
python -m pip install --upgrade -r requirements.txt
node --version  # if using Node.js; alternatively install Deno
python server.py
```

Open http://127.0.0.1:8000/. The default listener is local only. Set `PORT` to change the port. Set `HOST` explicitly to change the bind address; binding beyond loopback exposes this unauthenticated service to the network.

The included frontend sends the selected format and video quality and uses the sanitized title supplied by the server as the download filename. It buffers the finished file in browser memory. Opening the HTML directly will not work; use the server URL above.

## API

`POST /api/download`, content type `application/json`:

```json
{"url":"https://www.youtube.com/watch?v=abcdefghijk", "format":"mp4", "quality":"720"}
```

`format` is `mp4` or `mp3`; optional `quality` is `480`, `720`, `1080`, or `best` (default). Video `best` uses a 1080 short-side cap; other values are short-side caps, not guarantees. Height-limited formats are preferred first; width-limited formats are fallbacks for portrait sources. Unknown dimensions or sources without matching formats may fail. A landscape format with height within the cap or a portrait format with width within the cap may have a longer side above the cap. Quality does not affect MP3, which uses the best available audio and is converted to MP3. MP4 attempts MP4 video/M4A audio first, merges where possible and recodes when necessary. Accepted individual-video URL forms (HTTP and HTTPS):

- YouTube: `youtube.com/watch?v=ID`, `/shorts/ID`, `/live/ID`, `/embed/ID`, and `youtu.be/ID`; IDs have 11 characters. Playlist-only links are rejected.
- TikTok: `tiktok.com/@user/video/ID` (numeric ID), `vm.tiktok.com/code`, and `vt.tiktok.com/code`.
- Instagram: `instagram.com/p/code`, `/reel/code`, `/reels/code`, and `/tv/code`.
- Facebook: `facebook.com/watch/?v=ID`, `/reel/ID`, `/share/v/code`, `/user/videos/ID`, and `fb.watch/code`. Watch and video IDs are numeric.

Only explicit platform hostnames and these paths are accepted; arbitrary subdomains, ports, credentials, and unrelated paths are rejected. Input URLs are reduced to HTTPS canonical video URLs before invoking yt-dlp: query parameters and fragments are discarded except the required YouTube or Facebook watch video ID. Short links may redirect. Formats, quality, and availability are platform-dependent; a public post may still be unavailable or require sign-in. The server does not use cookies or account authentication and does not circumvent DRM or access restrictions.

Success is an attachment (`video/mp4` or `audio/mpeg`) with Content-Length and a sanitized title in Content-Disposition. Errors are JSON `{ "error": "..." }`. Downloads are prepared before streaming; no actual progress updates are provided. Two downloads may run at once; further requests return 503. Preparation is limited to 300 seconds, and output larger than 150 MiB is rejected; yt-dlp also attempts to enforce this before download. Size may be unknown until after downloading or conversion, so temporary disk usage can exceed 150 MiB. Temporary files are deleted when the request finishes or fails; a client disconnect during preparation might not be noticed until streaming begins. The server does not log request URLs.

## Container

From this directory:

```sh
docker build --pull --no-cache -t youtube-local .
docker run --rm -p 127.0.0.1:8000:8000 youtube-local
```

After changes to dependencies or Dockerfile, stop any existing container and rerun both commands above to rebuild and start the new image; restarting an old image does not update it. The image installs ffmpeg and `yt-dlp[default]` (including EJS scripts), and copies Node.js 24 into the Python image. The build checks that Node and both Python packages import; this does not verify a live download. On local installs, the server passes `--js-runtimes node` when Node is on PATH; otherwise yt-dlp can use its default Deno runtime if installed. If extraction reports missing JavaScript runtime or challenge components, install/update the runtime and reinstall requirements, then restart. A 429 means wait before retrying; authentication/bot checks and region restrictions cannot be bypassed by this service.

The container explicitly binds `0.0.0.0` internally so Docker port forwarding works; the command above publishes only to the host loopback interface. Do not expose this unauthenticated service publicly or to untrusted networks. URL validation limits only the initial URL: redirects, platform pages, manifests and embedded media links may cause the downloader to contact arbitrary network addresses. DNS behavior or rebinding and browser-origin/CSRF risks also matter even for a loopback service; a malicious page or local process may attempt to reach it. Treat this as a local convenience tool, not an SSRF, CSRF, or DNS security boundary. Run it in a properly isolated environment with tightly controlled outbound networking that blocks access to internal, local, cloud metadata, and other sensitive addresses, while permitting only needed external services. A container or proxy alone is not a security guarantee. Keep yt-dlp and ffmpeg updated.

Run offline tests with `python -m unittest -v test_server.py`; actual platform access is not required. Upstream formats and availability change, so successful live downloads cannot be guaranteed.
