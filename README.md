# DirectDrop local backend

The supplied page is served unchanged. It redirects YouTube single-video requests to the page's existing third-party SaveFrom link; the Python API intentionally does not download YouTube. SaveFrom is independent, may be unavailable or show advertising, and its policies, security and data handling are outside this project. The page already includes a separate external advertising script: serving the unmodified HTML runs that script, so review it before use.

## Run

Use Python 3.10+, install ffmpeg on your computer, then run in this directory:

```sh
python -m pip install -r requirements.txt
python server.py
```

Open `http://127.0.0.1:8000/`; do not open the HTML as a file. Set `PORT` to change the listening port. The service listens on IPv4 loopback only. Only download public material that you own or have permission to use. No accounts, cookies, authentication, bypass of DRM, or playlist download are implemented.

For TikTok, Instagram and Facebook, the page sends `POST /api/download` with JSON `{ "url": "...", "format": "mp4", "quality": "720" }` (quality: `480`, `720`, `1080`, `best`; format: `mp3` or `mp4`). Successful output is a binary attachment named `directdrop.mp4` or `directdrop.mp3`; errors are JSON. `best` caps known video dimensions at 1080, not a guarantee of resolution. Video format selection favors height, with width fallback for portrait; dimensionless sources may be larger than the requested cap. The quality setting does not apply to MP3.

The server accepts explicit recognized platform hosts and common individual post paths (TikTok user/video and vm/vt short links; Instagram p/reel/reels/tv; Facebook watch, reel, share/v, share/r, user/videos and fb.watch). Query strings and fragments are stripped except Facebook watch's video ID. Other URLs are rejected. Extraction and formats depend on yt-dlp and platform changes; private posts, login requirements, challenges, region restrictions, unavailable formats, and unsupported URL forms can fail. Keep yt-dlp and ffmpeg current. No real platform download was tested in the build environment.

Requests use at most two download slots, a 300-second processing timeout and 150 MiB output limit. Temporary disk usage may be higher, especially when media size is initially unknown. The page buffers the resulting file in browser memory. Browser cancellation does not necessarily stop server processing immediately. Local HTTP, Host, Origin, and Fetch Metadata checks reduce accidental cross-site requests but are not a complete security boundary; local processes are trusted. **Input validation only constrains the initial URL.** Platform redirects, manifests and media hosts can cause yt-dlp/ffmpeg to access arbitrary URLs including internal services or metadata endpoints. DNS rebinding remains possible. Run only in an isolated environment with egress rules blocking private, loopback, link-local and metadata addresses; do not expose the service publicly. No network sandbox or universal SSRF protection is implemented. The unchanged page's third-party script also executes with this page's origin privileges.

Offline checks: `python -m unittest -v test_server.py`. These use mocks rather than platform downloads.
